// A basin coupled in C++: SWAT+, MODFLOW 6 and a plant with a well, a day at a time.
//
//     coupled <folder> <results.csv>
//
// The folder has the two models and the plant's settings: swatplus/ (a SWAT+ project), modflow6/ (with mfsim.nam) and
// plant.txt. check.py makes one, runs this program on it and compares the results with Basin Ledger's. The
// environment names the two models: SWATPLUS_EXCHANGE, swatplus-bmi's SWAT+, and LIBMF6, MODFLOW 6's library.
//
// The day:
//
//     1. The plant runs its 24 hours, and says what it pumps.
//     2. SWAT+ runs its day, with yesterday's exchange between the aquifer and the channel put in the channel.
//     3. MODFLOW 6 runs its day, with SWAT+'s recharge and the plant's pumping. The river's loss is held to what the
//        channel carried.
//     4. MODFLOW 6's exchange with the river is SWAT+'s tomorrow.
//
// So groundwater reaches the channel a day late. If the channel then has less water than it is due to lose, it owes the
// rest and pays the next day: MODFLOW 6 has that water already. Water leaves one model only as it enters another, and
// the program stops if it doesn't.

#include <cmath>
#include <cstdlib>
#include <exception>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include <swatplus_bmi.hxx>

#include "modflow6.hxx"
#include "plant.hxx"
#include "river.hxx"

namespace {

constexpr double kDay = 86400;   // s: SWAT+ and the plant work in m3 s-1, MODFLOW 6 in m3 d-1

// SWAT+'s variables
const char* kFlow = "channel_exit_water_x-section__volume_flow_rate";
const char* kExchange = "channel_water__groundwater_exchange_volume_flow_rate";   // into the channel
const char* kRecharge = "soil_water_sat-zone_top__recharge_volume_flux";          // m s-1

double Sum(const std::vector<double>& values) {
  double sum = 0;
  for (double v : values) sum += v;
  return sum;
}

double Get(bmi::Bmi& model, const char* variable, int object) {
  double value = 0;
  model.GetValueAtIndices(variable, &value, &object, 1);
  return value;
}

// SWAT+ computes in single precision and its wrapper gives doubles. Digits past single precision come from converting
// units, not from SWAT+, so they are dropped, as Basin Ledger drops them.
double FromSwat(swatplus_bmi::SwatPlusBmi& swat, const char* variable, int object) {
  return static_cast<float>(Get(swat, variable, object));
}

std::string Environment(const char* name) {
  const char* value = std::getenv(name);
  if (!value) throw std::runtime_error(std::string("set ") + name);
  return value;
}

// Two sides of a link, m3.
void Same(const char* what, double sent, double received, double tolerance) {
  if (!(std::abs(sent - received) <= tolerance))
    throw std::runtime_error(std::string(what) + ": " + std::to_string(sent) + " m3 sent, " +
                             std::to_string(received) + " m3 received");
}

struct Use { double withdrawal = 0, consumption = 0, returned = 0; };   // m3

// The user's day: its own steps, whatever their length, added up.
Use RunUser(bmi::Bmi& user, double end) {
  Use day;
  while (user.GetCurrentTime() < end - 1e-9 * end) {
    const double start = user.GetCurrentTime();
    user.Update();
    const double seconds = user.GetCurrentTime() - start;
    day.withdrawal += Get(user, Plant::kWithdrawal, 0) * seconds;
    day.consumption += Get(user, Plant::kConsumption, 0) * seconds;
    day.returned += Get(user, Plant::kReturn, 0) * seconds;
  }
  Same("the plant's balance", day.withdrawal, day.consumption + day.returned, 1e-9 * day.withdrawal);
  return day;
}

void Run(const std::filesystem::path& folder, const std::filesystem::path& results) {
  Plant plant;
  plant.Initialize(folder / "plant.txt");
  swatplus_bmi::SwatPlusBmi swat;
  swat.Initialize(folder / "swatplus");
  Modflow6 modflow(Environment("LIBMF6"), folder / "modflow6", "GWF");
  River river(modflow, "RIV");

  // How the models meet: one SWAT+ aquifer over all of MODFLOW 6's cells, one channel along its river cells, and the
  // plant's well, the first in the well package.
  const int aquifer = swat.GetObjectIndex(kRecharge, "aqu001");
  const int channel = swat.GetObjectIndex(kFlow, "cha01");
  const std::vector<double> area = modflow.Values("AREA", "DIS");   // m2

  std::ofstream out(results);
  if (!out) throw std::runtime_error("can't write " + results.string());
  out << std::setprecision(17)
      << "day,flow:cha01,head:pw1,user:plant:withdrawal,user:plant:consumption,user:plant:return,"
         "route:well:pw1:delivered,recharge:sent,recharge:received,exchange:cha01:due,exchange:cha01:applied,"
         "exchange:cha01:owed,exchange:cha01:to_stream,exchange:cha01:stage_lowered_m,groundwater:storage_release,"
         "groundwater:closure_share\n";

  double due = 0;   // m3 for the channel today: yesterday's exchange, less what the channel owes
  double from_aquifer = 0, into_channel = 0, exchanged = 0;   // m3 over the run
  const int days = static_cast<int>(std::lround(modflow.EndTime()));
  for (int day = 0; day < days; ++day) {
    // 1. the plant
    const Use use = RunUser(plant, (day + 1) * kDay);

    // 2. SWAT+, on yesterday's exchange
    double rate = static_cast<float>(due / kDay);
    int at = channel;
    swat.SetValueAtIndices(kExchange, &at, 1, &rate);
    swat.Update();
    const double flow = FromSwat(swat, kFlow, channel);
    const double applied = FromSwat(swat, kExchange, channel) * kDay;       // what the channel really took or gave
    const double owed = due < 0 ? std::max(applied - due, 0.0) : 0;         // a loss it hadn't the water for
    const double recharge = FromSwat(swat, kRecharge, aquifer) * kDay;      // m d-1

    // 3. MODFLOW 6, on SWAT+'s recharge and the plant's pumping
    modflow.PrepareDay();
    const std::vector<int> recharged = modflow.Cells("RCH");
    double* onto = modflow.Pointer("RECHARGE", "RCH");
    double sent = 0;
    for (std::size_t i = 0; i < recharged.size(); ++i) {
      const double volume = recharge * area[recharged[i]];
      onto[i] = volume / area[recharged[i]];
      sent += volume;
    }
    modflow.Pointer("Q", "WEL")[0] = -use.withdrawal;                       // out of the aquifer
    // today's exchange is taken tomorrow, when today's gain won't be there and what is owed will be paid first
    river.StartDay(flow * kDay - applied - owed);
    modflow.SolveDay([&river] { return river.Adjust(); });
    const double to_stream = river.EndDay();

    // what MODFLOW 6 did with what it was sent, and its own budget
    const double received = Sum(modflow.Entries("SIMVALS", "RCH"));
    const double pumped = -modflow.Entries("SIMVALS", "WEL")[0];
    const double storage = Sum(modflow.Values("STRGSS", "STO")) + Sum(modflow.Values("STRGSY", "STO"));
    Same("recharge", sent, received, 1e-6 * std::max(std::abs(sent), 1.0));
    Same("the plant's well", use.withdrawal, pumped, 1e-6 * std::max(use.withdrawal, 1.0));
    double gross = std::abs(storage);
    for (const char* package : {"RCH", "WEL", "RIV"})
      for (double q : modflow.Entries("SIMVALS", package)) gross += std::abs(q);
    const double closure = (received - pumped - to_stream + storage) / std::max(gross, 1.0);
    if (!(std::abs(closure) <= 1e-6)) throw std::runtime_error("MODFLOW 6's budget doesn't close");

    const std::vector<int> well = modflow.Cells("WEL");
    out << day << ',' << flow << ',' << modflow.Pointer("X")[well[0]] << ',' << use.withdrawal << ','
        << use.consumption << ',' << use.returned << ',' << pumped << ',' << sent << ',' << received << ',' << due
        << ',' << applied << ',' << owed << ',' << to_stream << ',' << river.lowered() << ',' << storage << ','
        << closure << '\n';

    // 4. tomorrow's
    due = to_stream - owed;
    from_aquifer += to_stream;
    into_channel += applied;
    exchanged += std::abs(to_stream);
  }
  modflow.Finalize();
  swat.Finalize();

  // Everything MODFLOW 6 gave the channel, or took from it, is in SWAT+ or on its way. SWAT+ works in single precision.
  Same("the exchange over the run", from_aquifer, into_channel + due, 1e-5 * std::max(exchanged, 1.0));
  if (!out.flush()) throw std::runtime_error("can't write " + results.string());
  std::cout << days << " days: " << from_aquifer << " m3 net from the aquifer to the channel, " << into_channel
            << " m3 of it in SWAT+ and " << due << " m3 due tomorrow\n";
}

}  // namespace

int main(int argc, char** argv) {
  if (argc != 3) {
    std::cerr << "coupled <folder> <results.csv>\n";
    return 2;
  }
  try {
    Run(std::filesystem::absolute(argv[1]), std::filesystem::absolute(argv[2]));
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}

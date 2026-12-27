// The MODFLOW 6 river cells (RIV) along one SWAT+ channel, which can't lose more water than the channel has.
//
// MODFLOW 6 takes a river's stage as given: a well beside it can pull any amount of water through the bed, whether or
// not the channel carries it. So on a day the cells would lose more than the channel has, their stages are lowered,
// all by one depth and none below its bed, until the loss fits. A lower stage is what a drying river has. The loss
// depends on the heads and the heads on the loss, so this is done between MODFLOW 6's iterations
// (Modflow6::SolveDay). Basin Ledger does the same for any number of channels (coupling/exchange.py).

#ifndef COUPLED_RIVER_HXX
#define COUPLED_RIVER_HXX

#include <algorithm>
#include <cmath>
#include <string>
#include <vector>

#include "modflow6.hxx"

class River {
 public:
  River(Modflow6& modflow, std::string package) : modflow_(modflow), package_(std::move(package)) {}

  // Before the day's solve: available is what the channel can lose today, m3.
  void StartDay(double available) {
    available_ = std::max(available, 0.0);
    cells_ = modflow_.Cells(package_);
    conductance_ = modflow_.Entries("COND", package_);
    bed_ = modflow_.Entries("RBOT", package_);
    own_stage_ = modflow_.Entries("STAGE", package_);
    SetStages(Lowered(lowered_));   // yesterday's depth, a good first guess at today's
    lowered_ = 0;
  }

  // Between MODFLOW 6's iterations: the stages that suit the heads as they are. True if any moved.
  bool Adjust() {
    head_ = modflow_.Pointer("X");
    lowered_ = 0;
    if (Loss(own_stage_) > available_) {
      double enough = 0, too_little = 0;   // depths: at its bed, every cell loses nothing
      for (std::size_t i = 0; i < bed_.size(); ++i) enough = std::max(enough, own_stage_[i] - bed_[i]);
      for (int i = 0; i < 60; ++i) {
        const double depth = 0.5 * (too_little + enough);
        (Loss(Lowered(depth)) <= available_ ? enough : too_little) = depth;
      }
      lowered_ = enough;
    }
    const std::vector<double> stage = Lowered(lowered_), now = modflow_.Entries("STAGE", package_);
    double most = 0;
    for (std::size_t i = 0; i < stage.size(); ++i) most = std::max(most, std::abs(stage[i] - now[i]));
    if (most <= 1e-3) return false;   // within a millimeter
    SetStages(stage);
    return true;
  }

  // After the solve: the day's net flow from the aquifer into the channel, m3. Puts the river's own stages back.
  double EndDay() {
    double to_channel = 0;
    for (double q : modflow_.Entries("SIMVALS", package_)) to_channel -= q;   // MODFLOW 6's is into the aquifer
    SetStages(own_stage_);
    return to_channel;
  }

  double lowered() const { return lowered_; }   // m, today

 private:
  // What the cells lose to the aquifer at these stages and MODFLOW 6's heads now, less what they gain, m3 a day.
  double Loss(const std::vector<double>& stage) const {
    double loss = 0;
    for (std::size_t i = 0; i < stage.size(); ++i)
      loss += conductance_[i] * (stage[i] - std::max(head_[cells_[i]], bed_[i]));
    return loss;
  }
  std::vector<double> Lowered(double depth) const {
    auto stage = own_stage_;
    if (depth > 0)
      for (std::size_t i = 0; i < stage.size(); ++i) stage[i] = std::max(stage[i] - depth, bed_[i]);
    return stage;
  }
  void SetStages(const std::vector<double>& stage) {
    std::copy(stage.begin(), stage.end(), modflow_.Pointer("STAGE", package_));
  }

  Modflow6& modflow_;
  std::string package_;
  std::vector<int> cells_;
  std::vector<double> conductance_, bed_, own_stage_;
  const double* head_ = nullptr;
  double available_ = 0, lowered_ = 0;
};

#endif

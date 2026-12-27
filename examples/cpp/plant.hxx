// A water user: a BMI model of a plant that pumps, evaporates part of what it pumps and returns the rest. One step is
// an hour. It is Basin Ledger's synthetic user (basinledger.testing) in C++, and its numbers mean nothing physically:
// a daily and a seasonal swing on a mean withdrawal.
//
// Any bmi::Bmi with these variable names can take its place in coupled.cxx.

#ifndef COUPLED_PLANT_HXX
#define COUPLED_PLANT_HXX

#include <algorithm>
#include <cmath>
#include <fstream>
#include <limits>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

#include <bmi.hxx>

class Plant : public bmi::Bmi {
 public:
  static constexpr const char* kWithdrawal = "water_user_water__withdrawal_volume_flux";
  static constexpr const char* kConsumption = "water_user_water__consumption_volume_flux";
  static constexpr const char* kReturn = "water_user_water__return_volume_flux";
  static constexpr const char* kLimit = "water_user_water__withdrawal_volume_flux_limit";

  // config: lines of "withdrawal = 0.0004" (mean, m3 s-1) and "consumed_fraction = 0.7", with # comments
  void Initialize(std::string config) override {
    std::ifstream file(config);
    if (!file) throw std::runtime_error("no water user's file " + config);
    for (std::string line; std::getline(file, line);) {
      line = line.substr(0, line.find('#'));
      const auto equals = line.find('=');
      if (equals == std::string::npos) continue;
      const std::string key = line.substr(0, line.find_first_of(" \t="));
      const double value = std::stod(line.substr(equals + 1));
      if (key == "withdrawal") mean_ = value;
      else if (key == "consumed_fraction") consumed_ = value;
      else throw std::invalid_argument(config + ": unknown setting " + key);
    }
  }

  void Update() override {
    const double pi = 3.141592653589793;
    const double middle = time_ + kStep / 2;   // the step's midpoint sets its rates
    time_ += kStep;
    const double hour = std::fmod(middle / 3600, 24), day = std::fmod(middle / 86400, 365.25);
    const double wanted = mean_ * (1 + 0.2 * std::sin(2 * pi * (hour - 9) / 24)) *
                          (1 + 0.3 * std::sin(2 * pi * (day - 110) / 365.25));
    const double withdrawal = std::min(wanted, values_[kLimit]);
    values_[kWithdrawal] = withdrawal;
    values_[kConsumption] = consumed_ * withdrawal;
    values_[kReturn] = withdrawal - values_[kConsumption];
  }
  void UpdateUntil(double time) override {
    while (time_ + kStep <= time + 1e-9) Update();
  }
  void Finalize() override {}

  std::string GetComponentName() override { return "synthetic plant"; }
  int GetInputItemCount() override { return 1; }
  int GetOutputItemCount() override { return 3; }
  std::vector<std::string> GetInputVarNames() override { return {kLimit}; }
  std::vector<std::string> GetOutputVarNames() override { return {kWithdrawal, kConsumption, kReturn}; }

  int GetVarGrid(std::string name) override { return Value(name), 0; }
  std::string GetVarType(std::string name) override { return Value(name), "double"; }
  std::string GetVarUnits(std::string name) override { return Value(name), "m3 s-1"; }
  int GetVarItemsize(std::string name) override { return Value(name), 8; }
  int GetVarNbytes(std::string name) override { return Value(name), 8; }
  std::string GetVarLocation(std::string name) override { return Value(name), "node"; }

  double GetCurrentTime() override { return time_; }
  double GetStartTime() override { return 0; }
  double GetEndTime() override { return std::numeric_limits<double>::max(); }
  std::string GetTimeUnits() override { return "s"; }
  double GetTimeStep() override { return kStep; }

  void GetValue(std::string name, void* to) override { *static_cast<double*>(to) = Value(name); }
  void* GetValuePtr(std::string name) override { return &Value(name); }
  void GetValueAtIndices(std::string name, void* to, int* at, int count) override {
    for (int i = 0; i < count; ++i) static_cast<double*>(to)[i] = (Only(at[i]), Value(name));
  }
  void SetValue(std::string name, void* from) override {
    if (name != kLimit) throw std::invalid_argument(name + " isn't an input");
    Value(name) = *static_cast<double*>(from);
  }
  void SetValueAtIndices(std::string name, int* at, int count, void* from) override {
    for (int i = 0; i < count; ++i) Only(at[i]), SetValue(name, static_cast<double*>(from) + i);
  }

  // One value of each variable: a scalar grid.
  int GetGridRank(const int grid) override { return Only(grid), 0; }
  int GetGridSize(const int grid) override { return Only(grid), 1; }
  std::string GetGridType(const int grid) override { return Only(grid), "scalar"; }
  int GetGridNodeCount(const int grid) override { return Only(grid), 1; }
  int GetGridEdgeCount(const int grid) override { return Only(grid), 0; }
  int GetGridFaceCount(const int grid) override { return Only(grid), 0; }
  void GetGridShape(const int, int*) override { Scalar(); }
  void GetGridSpacing(const int, double*) override { Scalar(); }
  void GetGridOrigin(const int, double*) override { Scalar(); }
  void GetGridX(const int, double*) override { Scalar(); }
  void GetGridY(const int, double*) override { Scalar(); }
  void GetGridZ(const int, double*) override { Scalar(); }
  void GetGridEdgeNodes(const int, int*) override { Scalar(); }
  void GetGridFaceEdges(const int, int*) override { Scalar(); }
  void GetGridFaceNodes(const int, int*) override { Scalar(); }
  void GetGridNodesPerFace(const int, int*) override { Scalar(); }

 private:
  static constexpr double kStep = 3600;
  double& Value(const std::string& name) {
    const auto found = values_.find(name);
    if (found == values_.end()) throw std::invalid_argument("the plant has no variable " + name);
    return found->second;
  }
  static void Only(int i) {
    if (i != 0) throw std::out_of_range("the plant has one grid, 0, with one value");
  }
  [[noreturn]] static void Scalar() { throw std::logic_error("a scalar grid has none"); }

  double time_ = 0, mean_ = 0.006, consumed_ = 0.7;
  std::map<std::string, double> values_{
      {kWithdrawal, 0}, {kConsumption, 0}, {kReturn, 0}, {kLimit, std::numeric_limits<double>::infinity()}};
};

#endif

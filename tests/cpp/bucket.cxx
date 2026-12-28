// A small C++ BMI model for test_cppbmi.py: three buckets that each lose half their water a day. It has a double, a
// float and an int variable, and raises each kind of exception the bridge tells apart. It can be branched, saved and loaded.

#include <fstream>
#include <stdexcept>
#include <string>
#include <vector>

#include <bmi.hxx>

namespace {

[[noreturn]] void Declined() { throw std::logic_error("not for points"); }

class Bucket : public bmi::Bmi {
  std::vector<double> water_{8, 4, 2};
  std::vector<float> rain_{0, 0, 0};
  int days_ = 0;

  void Check(const std::string& n) const {
    if (n != "water" && n != "rain" && n != "days") throw std::invalid_argument("no variable " + n);
  }
  int Size(const std::string& n) const { return n == "days" ? 1 : 3; }
  void* At(const std::string& n, int i) {
    Check(n);
    if (i < 0 || i >= Size(n)) throw std::out_of_range(n + " has no object " + std::to_string(i));
    if (n == "water") return &water_[i];
    if (n == "rain") return &rain_[i];
    return &days_;
  }
  void Copy(const std::string& n, void* to, const void* from) {
    const int size = GetVarItemsize(n);
    for (int b = 0; b < size; ++b) static_cast<char*>(to)[b] = static_cast<const char*>(from)[b];
  }

 public:
  void Save(const std::string& folder) const {
    std::ofstream out(folder);
    if (!out) throw std::invalid_argument("can't save to " + folder);
    out << days_ << ' ' << water_[0] << ' ' << water_[1] << ' ' << water_[2];
  }
  void Load(const std::string& folder, const std::string& settings) {
    std::ifstream in(folder);
    if (!in || settings != "config") throw std::invalid_argument("can't load " + folder + " with " + settings);
    in >> days_ >> water_[0] >> water_[1] >> water_[2];
  }

  void Initialize(std::string config) override {
    if (config == "bad") throw std::runtime_error("can't start from bad");
  }
  void Update() override {
    for (int i = 0; i < 3; ++i) water_[i] = water_[i] / 2 + rain_[i];
    ++days_;
  }
  void UpdateUntil(double t) override {
    while (days_ < t) Update();
  }
  void Finalize() override {}
  std::string GetComponentName() override { return "bucket"; }
  int GetInputItemCount() override { return 1; }
  int GetOutputItemCount() override { return 3; }
  std::vector<std::string> GetInputVarNames() override { return {"rain"}; }
  std::vector<std::string> GetOutputVarNames() override { return {"water", "rain", "days"}; }
  int GetVarGrid(std::string n) override { Check(n); return n == "days" ? 1 : 0; }
  std::string GetVarType(std::string n) override {
    Check(n);
    return n == "water" ? "double" : n == "rain" ? "float" : "int";
  }
  std::string GetVarUnits(std::string) override { return "m"; }
  int GetVarItemsize(std::string n) override { return n == "water" ? 8 : 4; }
  int GetVarNbytes(std::string n) override { return GetVarItemsize(n) * Size(n); }
  std::string GetVarLocation(std::string) override { return "node"; }
  double GetCurrentTime() override { return days_; }
  double GetStartTime() override { return 0; }
  double GetEndTime() override { return 10; }
  std::string GetTimeUnits() override { return "days since 2010-01-01 00:00:00"; }
  double GetTimeStep() override { return 1; }
  void GetValue(std::string n, void* to) override {
    for (int i = 0; i < Size(n); ++i) Copy(n, static_cast<char*>(to) + i * GetVarItemsize(n), At(n, i));
  }
  void* GetValuePtr(std::string) override { Declined(); }
  void GetValueAtIndices(std::string n, void* to, int* at, int count) override {
    for (int i = 0; i < count; ++i) Copy(n, static_cast<char*>(to) + i * GetVarItemsize(n), At(n, at[i]));
  }
  void SetValue(std::string n, void* from) override {
    for (int i = 0; i < Size(n); ++i) Copy(n, At(n, i), static_cast<char*>(from) + i * GetVarItemsize(n));
  }
  void SetValueAtIndices(std::string n, int* at, int count, void* from) override {
    for (int i = 0; i < count; ++i) Copy(n, At(n, at[i]), static_cast<char*>(from) + i * GetVarItemsize(n));
  }
  int GetGridRank(const int) override { return 2; }
  int GetGridSize(const int g) override { return g ? 1 : 3; }
  std::string GetGridType(const int) override { return "points"; }
  void GetGridShape(const int, int*) override { Declined(); }
  void GetGridSpacing(const int, double*) override { Declined(); }
  void GetGridOrigin(const int, double*) override { Declined(); }
  void GetGridX(const int, double* x) override {
    for (int i = 0; i < 3; ++i) x[i] = 10.5 * i;
  }
  void GetGridY(const int, double*) override { Declined(); }
  void GetGridZ(const int, double*) override { Declined(); }
  int GetGridNodeCount(const int) override { return 3; }
  int GetGridEdgeCount(const int) override { return 0; }
  int GetGridFaceCount(const int) override { return 0; }
  void GetGridEdgeNodes(const int, int*) override { Declined(); }
  void GetGridFaceEdges(const int, int*) override { Declined(); }
  void GetGridFaceNodes(const int, int*) override { Declined(); }
  void GetGridNodesPerFace(const int, int*) override { Declined(); }
};

}  // namespace

extern "C" {
bmi::Bmi* bmi_model_create() { return new Bucket(); }
void bmi_model_destroy(bmi::Bmi* m) { delete m; }
#ifndef NO_NAMES
const char* bmi_model_object_names(bmi::Bmi*, int grid) { return grid == 0 ? "a\nb\nc\n" : grid == 1 ? "all\n" : nullptr; }
const char* bmi_model_grid_name(bmi::Bmi*, int grid) { return grid == 0 ? "bucket" : grid == 1 ? "clock" : nullptr; }
bmi::Bmi* bmi_model_branch(bmi::Bmi* m, const char* run_dir) {
  if (std::string(run_dir) == "taken") throw std::invalid_argument("taken already exists");
  return new Bucket(*static_cast<Bucket*>(m));
}
void bmi_model_save_state(bmi::Bmi* m, const char* folder) { static_cast<Bucket*>(m)->Save(folder); }
void bmi_model_load_state(bmi::Bmi* m, const char* folder, const char* settings) {
  static_cast<Bucket*>(m)->Load(folder, settings);
}
#endif
}

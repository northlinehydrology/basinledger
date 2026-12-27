// MODFLOW 6 from its own shared library (libmf6), loaded at run time.
//
// libmf6 has a Basic Model Interface of C functions, and an extension of it (XMI) that opens up a time step:
//
//     PrepareDay()    MODFLOW 6 reads the day's input
//     Values(...)     the day's recharge, pumping and stages, set over what it read
//     SolveDay(...)   its iterations, with a say between them
//
// A value has to be set between the two calls: PrepareDay reads the model's files over whatever was there before. One
// process holds one libmf6 simulation.

#ifndef COUPLED_MODFLOW6_HXX
#define COUPLED_MODFLOW6_HXX

#include <dlfcn.h>

#include <cmath>
#include <filesystem>
#include <functional>
#include <stdexcept>
#include <string>
#include <vector>

class Modflow6 {
 public:
  // folder: the one with mfsim.nam. model: the groundwater model's name in it.
  Modflow6(const std::string& library, const std::string& folder, std::string model)
      : folder_(std::filesystem::absolute(folder)), model_(std::move(model)) {
    // libmf6 ends the whole program on some errors in its input, this one without a word
    if (!std::filesystem::exists(folder_ / "mfsim.nam"))
      throw std::runtime_error("no MODFLOW 6 simulation (mfsim.nam) in " + folder_.string());
    library_ = dlopen(library.c_str(), RTLD_NOW | RTLD_LOCAL);
    if (!library_) throw std::runtime_error(std::string("MODFLOW 6: ") + dlerror());
    Call("initialize", "");
  }
  // The library stays loaded: a Fortran library isn't made to be unloaded and loaded again.
  ~Modflow6() {
    if (!finalized_) {
      try { Finalize(); } catch (...) {}
    }
  }
  Modflow6(const Modflow6&) = delete;
  Modflow6& operator=(const Modflow6&) = delete;

  void Finalize() {
    finalized_ = true;
    Call("finalize");
  }

  double EndTime() { return Number<double>("get_end_time"); }

  // MODFLOW 6's own memory, to read or to set: good until its next call. package is empty for the model's own
  // variables, such as its heads (X).
  template <class T = double>
  T* Pointer(const std::string& variable, const std::string& package = "") {
    T* values = nullptr;
    Call("get_value_ptr", Address(variable, package).c_str(), static_cast<void*>(&values));
    return values;
  }
  template <class T = double>
  std::vector<T> Values(const std::string& variable, const std::string& package = "") {
    const T* values = Pointer<T>(variable, package);
    return std::vector<T>(values, values + Size(variable, package));
  }
  // One value for each of a package's entries, where MODFLOW 6 has room for more entries than it has.
  std::vector<double> Entries(const std::string& variable, const std::string& package) {
    auto values = Values(variable, package);
    values.resize(*Pointer<int>("NBOUND", package));
    return values;
  }
  // The cell of each of a package's entries, from 0.
  std::vector<int> Cells(const std::string& package) {
    auto cells = Values<int>("NODELIST", package);
    cells.resize(*Pointer<int>("NBOUND", package));
    for (int& cell : cells) --cell;
    return cells;
  }

  void PrepareDay() {
    double day = 1;
    Call("prepare_time_step", &day);
    if (std::abs(Number<double>("get_time_step") - 1) > 1e-12)
      throw std::runtime_error("MODFLOW 6's time step isn't one day");
  }

  // Iterates to convergence. adjust, called after each iteration, may move a boundary to suit the heads as they are,
  // and says whether it did; the day is solved when MODFLOW 6 has converged and nothing moved. MODFLOW 6 can't go past
  // its solver's outer_maximum, so a boundary stops moving at half of it and the rest solve it as it stands.
  void SolveDay(const std::function<bool()>& adjust) {
    int solution = 1;
    int* most = nullptr;
    Call("get_value_ptr", "SLN_1/MXITER", static_cast<void*>(&most));
    Call("prepare_solve", &solution);
    bool moving = true;
    int rounds = 0;
    for (int iteration = 1;; ++iteration) {
      if (iteration > *most) throw std::runtime_error("MODFLOW 6 didn't converge");
      int converged = 0;
      Call("solve", &solution, &converged);
      const double* head = Pointer("X");
      for (int i = 0, n = Size("X"); i < n; ++i)
        if (!std::isfinite(head[i])) throw std::runtime_error("MODFLOW 6's solver broke down: a head isn't a number");
      const bool moved = moving && adjust();
      if (converged && !moved) break;
      if (converged) ++rounds;
      if (rounds >= 30 || iteration >= *most / 2) moving = false;
    }
    Call("finalize_solve", &solution);
    Call("finalize_time_step");
  }

 private:
  // libmf6 looks for files in the current folder, so each call is made in the model's.
  class InFolder {
    std::filesystem::path before_ = std::filesystem::current_path();

   public:
    explicit InFolder(const std::filesystem::path& folder) { std::filesystem::current_path(folder); }
    ~InFolder() {
      std::error_code ignored;
      std::filesystem::current_path(before_, ignored);
    }
  };

  void* Symbol(const char* name) {
    void* symbol = dlsym(library_, name);
    if (!symbol) throw std::runtime_error(std::string("MODFLOW 6's library has no ") + name);
    return symbol;
  }
  template <class... Args>
  void Call(const char* name, Args... args) {
    const auto function = reinterpret_cast<int (*)(Args...)>(Symbol(name));
    InFolder here(folder_);
    if (function(args...) == 0) return;
    std::string message(*static_cast<int*>(Symbol("BMI_LENERRMESSAGE")) + 1, '\0');
    reinterpret_cast<int (*)(char*)>(Symbol("get_last_bmi_error"))(message.data());
    throw std::runtime_error(std::string("MODFLOW 6, ") + name + ": " + message.c_str());
  }
  template <class T>
  T Number(const char* name) {
    T number{};
    Call(name, &number);
    return number;
  }
  std::string Address(const std::string& variable, const std::string& package) const {
    return model_ + "/" + (package.empty() ? "" : package + "/") + variable;
  }
  int Size(const std::string& variable, const std::string& package = "") {
    const std::string address = Address(variable, package);
    int rank = 0, size = 1;
    Call("get_var_rank", address.c_str(), &rank);
    if (rank == 0) return 1;
    std::vector<int> shape(rank);
    Call("get_var_shape", address.c_str(), shape.data());
    for (int n : shape) size *= n;
    return size;
  }

  std::filesystem::path folder_;
  std::string model_;
  void* library_ = nullptr;
  bool finalized_ = false;
};

#endif

// Every BMI function of a C++ model as a C function, so cppbmi.py can call them from Python. It knows bmi.hxx alone,
// nothing of any one model. From swatplus-bmi (cpp/tests/bmi_bridge.cxx).
//
// What a model's library does beyond BMI it does by a function of its own, which is given here with the call.
//
// Each returns 0, or what kind of exception it caught (kThrew and on), with the message in bridge_text(). Text a
// function gives is there too, names one a line.

#include <exception>
#include <stdexcept>
#include <string>
#include <typeinfo>
#include <vector>

#include <bmi.hxx>

namespace {

enum { kOk, kThrew, kInvalidArgument, kOutOfRange, kLogicError };

thread_local std::string text;

template <class F>
int Try(F&& f) {
  try {
    f();
    return kOk;
  } catch (const std::invalid_argument& e) {
    text = e.what();
    return kInvalidArgument;
  } catch (const std::out_of_range& e) {
    text = e.what();
    return kOutOfRange;
  } catch (const std::exception& e) {
    text = e.what();
    return typeid(e) == typeid(std::logic_error) ? kLogicError : kThrew;
  }
}

std::string Lines(const std::vector<std::string>& names) {
  std::string all;
  for (const std::string& n : names) all += n + '\n';
  return all;
}

}  // namespace

#define DO(name) \
  int name(bmi::Bmi* m) { return Try([&] { m->name(); }); }
#define NUMBER(type, name) \
  int name(bmi::Bmi* m, type* out) { return Try([&] { *out = m->name(); }); }
#define TEXT(name) \
  int name(bmi::Bmi* m) { return Try([&] { text = m->name(); }); }
#define NAMES(name) \
  int name(bmi::Bmi* m) { return Try([&] { text = Lines(m->name()); }); }
#define VAR_NUMBER(name) \
  int name(bmi::Bmi* m, const char* var, int* out) { return Try([&] { *out = m->name(var); }); }
#define VAR_TEXT(name) \
  int name(bmi::Bmi* m, const char* var) { return Try([&] { text = m->name(var); }); }
#define GRID_NUMBER(name) \
  int name(bmi::Bmi* m, int grid, int* out) { return Try([&] { *out = m->name(grid); }); }
#define GRID_ARRAY(type, name) \
  int name(bmi::Bmi* m, int grid, type* out) { return Try([&] { m->name(grid, out); }); }

extern "C" {

const char* bridge_text() { return text.c_str(); }

int Initialize(bmi::Bmi* m, const char* config) { return Try([&] { m->Initialize(config); }); }
int UpdateUntil(bmi::Bmi* m, double time) { return Try([&] { m->UpdateUntil(time); }); }
DO(Update)
DO(Finalize)

TEXT(GetComponentName)
NUMBER(int, GetInputItemCount)
NUMBER(int, GetOutputItemCount)
NAMES(GetInputVarNames)
NAMES(GetOutputVarNames)

VAR_NUMBER(GetVarGrid)
VAR_TEXT(GetVarType)
VAR_TEXT(GetVarUnits)
VAR_NUMBER(GetVarItemsize)
VAR_NUMBER(GetVarNbytes)
VAR_TEXT(GetVarLocation)

NUMBER(double, GetCurrentTime)
NUMBER(double, GetStartTime)
NUMBER(double, GetEndTime)
TEXT(GetTimeUnits)
NUMBER(double, GetTimeStep)

int GetValue(bmi::Bmi* m, const char* var, void* dest) { return Try([&] { m->GetValue(var, dest); }); }
int GetValuePtr(bmi::Bmi* m, const char* var, void** out) { return Try([&] { *out = m->GetValuePtr(var); }); }
int GetValueAtIndices(bmi::Bmi* m, const char* var, void* dest, int* inds, int count) {
  return Try([&] { m->GetValueAtIndices(var, dest, inds, count); });
}
int SetValue(bmi::Bmi* m, const char* var, void* src) { return Try([&] { m->SetValue(var, src); }); }
int SetValueAtIndices(bmi::Bmi* m, const char* var, int* inds, int count, void* src) {
  return Try([&] { m->SetValueAtIndices(var, inds, count, src); });
}

GRID_NUMBER(GetGridRank)
GRID_NUMBER(GetGridSize)
int GetGridType(bmi::Bmi* m, int grid) { return Try([&] { text = m->GetGridType(grid); }); }
GRID_ARRAY(int, GetGridShape)
GRID_ARRAY(double, GetGridSpacing)
GRID_ARRAY(double, GetGridOrigin)
GRID_ARRAY(double, GetGridX)
GRID_ARRAY(double, GetGridY)
GRID_ARRAY(double, GetGridZ)
GRID_NUMBER(GetGridNodeCount)
GRID_NUMBER(GetGridEdgeCount)
GRID_NUMBER(GetGridFaceCount)
GRID_ARRAY(int, GetGridEdgeNodes)
GRID_ARRAY(int, GetGridFaceEdges)
GRID_ARRAY(int, GetGridFaceNodes)
GRID_ARRAY(int, GetGridNodesPerFace)

int Branch(bmi::Bmi* m, bmi::Bmi* (*branch)(bmi::Bmi*, const char*), const char* run_dir, bmi::Bmi** out) {
  return Try([&] { *out = branch(m, run_dir); });
}
int SaveState(bmi::Bmi* m, void (*save)(bmi::Bmi*, const char*), const char* folder) {
  return Try([&] { save(m, folder); });
}
int LoadState(bmi::Bmi* m, void (*load)(bmi::Bmi*, const char*, const char*), const char* folder, const char* settings) {
  return Try([&] { load(m, folder, settings); });
}

}  // extern "C"

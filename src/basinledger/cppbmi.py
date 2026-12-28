"""A model wrapped in C++, in the place of its Python wrapper: where a C++ BMI wrapper is tested on a coupled basin.

    basinledger check-cpp basin.toml --swatplus /path/to/libswatplusbmi.so [--days N] [--restart DIR] [--out DIR]

runs the config twice, with SWAT+ through swatplus-bmi's Python wrapper and through its C++ library, and compares the
two runs: every ledger account and series, and SWAT+'s own output files. The two wrappers drive the same SWAT+
executable, so nothing should differ, not in the last bit.

``CppBmi`` is a Python BMI over any library with a C++ BMI 2.0 model in it (CSDMS's ``bmi.hxx``) that exports the two
functions NextGen loads a model by, ``bmi_model_create`` and ``bmi_model_destroy``. ``bmi::Bmi`` is a C++ class, which
Python can't call, so a small bridge (``cpp/bmi_bridge.cxx``) gives each of its functions as a C function. It is
compiled the first time, with ``$CXX`` or ``c++``, and kept in Basin Ledger's cache. It has to be a compiler whose
standard library is the model library's. Not on Windows.

What BMI has no function for, a library gives by functions of its own, with swatplus-bmi's names:

- ``bmi_model_object_names(model, grid)``: a grid's objects, one a line in grid order. Basin Ledger places everything by
  name, so every run needs it;
- ``bmi_model_branch(model, run_dir)`` and ``bmi_model_grid_name(model, grid)``, for ``[exchange] timing = "same_day"``;
- ``bmi_model_save_state(model, folder)`` and ``bmi_model_load_state(model, folder, settings)``, for saving and restarting.

SWAT+ is the one slot that takes a C++ library so far. What its C++ wrapper hasn't got, a run that needs it is refused
for (``refusals``).
"""

from __future__ import annotations

import copy
import ctypes as ct
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from bmipy import Bmi

HERE = Path(__file__).parent / "cpp"
DTYPES = {"double": np.dtype("float64"), "float": np.dtype("float32"), "int": np.dtype("int32")}
RAISED = {1: RuntimeError, 2: ValueError, 3: IndexError, 4: NotImplementedError}   # bmi_bridge.cxx's kinds
SINCE = {"bmi_model_object_names": "swatplus-bmi's has it from 0.29.0"} | dict.fromkeys(   # a library's own functions
    ("bmi_model_grid_name", "bmi_model_branch", "bmi_model_save_state", "bmi_model_load_state"),
    "swatplus-bmi's has it from 0.30.0")
SLOTS = {"swatplus": "SWAT+"}            # the slots that take a C++ library
# the files SWAT+ writes the time of day, the date and its build's date in, and those readings: matched whole, since an
# hour before 10 is written with a space
CLOCKED = {"simulation.out", "exchange.log"}
CLOCK = re.compile(rb"[ \d]\d:[ \d]\d:[ \d]\d|[ \d]\d/[ \d]\d/\d{4}|\d{4}-\d\d-\d\d \d\d:\d\d:\d\d")


def bridge() -> Path:
    """The compiled bridge, made if this source and compiler haven't made it yet."""
    if sys.platform == "win32":
        raise NotImplementedError("a C++ wrapper isn't run from here on Windows")
    cxx = os.environ.get("CXX", "c++")
    if shutil.which(cxx) is None:
        raise FileNotFoundError(f"no C++ compiler ({cxx}): install one, or name it in $CXX")
    said = subprocess.run([cxx, "--version"], capture_output=True, text=True).stdout
    key = hashlib.sha256()
    for part in ((HERE / "bmi_bridge.cxx").read_bytes(), (HERE / "bmi.hxx").read_bytes(), cxx.encode(), said.encode()):
        key.update(part)
    from .config import cache_dir
    folder = cache_dir() / "cpp-bridge" / key.hexdigest()[:16]
    lib = folder / ("bmi_bridge.dylib" if sys.platform == "darwin" else "bmi_bridge.so")
    if not lib.exists():
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:     # whole or not there, with several runs starting
            made = Path(tmp) / lib.name
            r = subprocess.run([cxx, "-std=c++17", "-O2", "-shared", "-fPIC", f"-I{HERE}", str(HERE / "bmi_bridge.cxx"),
                                "-o", str(made)], capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError(f"the C++ bridge didn't compile with {cxx}:\n{r.stderr.strip()[-2000:]}")
            os.replace(made, lib)
    return lib


class CppBmi(Bmi):
    """The model in a C++ library, as a Python BMI. Arrays of any number type are taken and given, as the Python
    wrappers do; the C++ model sees its own. An exception in C++ is raised here with its message: ``ValueError`` for
    ``std::invalid_argument``, ``IndexError`` for ``std::out_of_range``, ``NotImplementedError`` for a plain
    ``std::logic_error`` (a function the model declines), ``RuntimeError`` for the rest."""

    def __init__(self, library: str | Path):
        self.library = Path(library).resolve()
        if not self.library.is_file():
            raise FileNotFoundError(f"no C++ library at {self.library}")
        self._m = None
        self._lib = ct.CDLL(str(self.library))
        missing = [f for f in ("bmi_model_create", "bmi_model_destroy") if not hasattr(self._lib, f)]
        if missing:
            raise ValueError(f"{self.library.name} has no {' or '.join(missing)}: not a C++ BMI model's library, or "
                             "one built without the functions a framework loads it by")
        self._lib.bmi_model_create.restype = ct.c_void_p
        self._lib.bmi_model_destroy.argtypes = [ct.c_void_p]
        self._lib.bmi_model_destroy.restype = None
        self._bridge = ct.CDLL(str(bridge()))
        self._bridge.bridge_text.restype = ct.c_char_p
        self._m = ct.c_void_p(self._lib.bmi_model_create())
        self._of = {}      # variable -> (its type, how many values)

    def __del__(self):
        if getattr(self, "_m", None):
            self._lib.bmi_model_destroy(self._m)
            self._m = None

    # calling C++
    def _call(self, function: str, *args) -> None:
        kind = getattr(self._bridge, function)(self._m, *(a.encode() if isinstance(a, str) else a for a in args))
        if kind:
            raise RAISED[kind](self._bridge.bridge_text().decode())

    def _number(self, function: str, *args, type=ct.c_int):
        out = type()
        self._call(function, *args, ct.byref(out))
        return out.value

    def _text(self, function: str, *args) -> str:
        self._call(function, *args)
        return self._bridge.bridge_text().decode()

    def _grid(self, function: str, grid: int, into: np.ndarray, dtype) -> np.ndarray:
        """A grid function's array. BMI has the caller give one long enough; C++ can't check that it is."""
        a = np.empty(len(into), dtype)
        self._call(function, ct.c_int(grid), _pointer(a))
        into[:] = a
        return into

    def _variable(self, name: str) -> tuple[np.dtype, int]:
        if name not in self._of:
            dtype = DTYPES[self._text("GetVarType", name)]
            self._of[name] = dtype, self._number("GetVarNbytes", name) // dtype.itemsize
        return self._of[name]

    # control
    def initialize(self, config_file):
        self._of = {}
        self._call("Initialize", str(config_file))

    def update(self): self._call("Update")
    def update_until(self, time): self._call("UpdateUntil", ct.c_double(time))
    def finalize(self): self._call("Finalize")

    # information
    def get_component_name(self): return self._text("GetComponentName")
    def get_input_item_count(self): return self._number("GetInputItemCount")
    def get_output_item_count(self): return self._number("GetOutputItemCount")
    def get_input_var_names(self): return tuple(self._text("GetInputVarNames").splitlines())
    def get_output_var_names(self): return tuple(self._text("GetOutputVarNames").splitlines())
    def get_var_grid(self, name): return self._number("GetVarGrid", name)
    def get_var_type(self, name): return self._variable(name)[0].name
    def get_var_units(self, name): return self._text("GetVarUnits", name)
    def get_var_itemsize(self, name): return self._number("GetVarItemsize", name)
    def get_var_nbytes(self, name): return self._number("GetVarNbytes", name)
    def get_var_location(self, name): return self._text("GetVarLocation", name)

    # time
    def get_current_time(self): return self._number("GetCurrentTime", type=ct.c_double)
    def get_start_time(self): return self._number("GetStartTime", type=ct.c_double)
    def get_end_time(self): return self._number("GetEndTime", type=ct.c_double)
    def get_time_units(self): return self._text("GetTimeUnits")
    def get_time_step(self): return self._number("GetTimeStep", type=ct.c_double)

    # values: C++ gets a pointer and no length, so the lengths are checked here
    def get_value(self, name, dest):
        dtype, n = self._variable(name)
        a = np.empty(n, dtype)
        self._call("GetValue", name, _pointer(a))
        dest[:] = a
        return dest

    def get_value_ptr(self, name):
        raise NotImplementedError("get_value_ptr isn't given for a C++ model; use get_value")

    def get_value_at_indices(self, name, dest, inds):
        dtype, n = self._variable(name)
        i = np.ascontiguousarray(np.arange(n)[np.asarray(inds)].ravel(), np.int32)   # numpy's rules for an index
        a = np.empty(i.size, dtype)
        self._call("GetValueAtIndices", name, _pointer(a), _pointer(i), ct.c_int(i.size))
        dest[:] = a
        return dest

    def set_value(self, name, src):
        dtype, n = self._variable(name)
        a = np.ascontiguousarray(src, dtype).ravel()
        if a.size != n:
            raise ValueError(f"{name}: {a.size} values for {n} objects")
        self._call("SetValue", name, _pointer(a))

    def set_value_at_indices(self, name, inds, src):
        dtype, _ = self._variable(name)
        i, a = np.ascontiguousarray(inds, np.int32).ravel(), np.ascontiguousarray(src, dtype).ravel()
        if a.size != i.size:
            raise ValueError(f"{name}: {i.size} indices and {a.size} values")
        self._call("SetValueAtIndices", name, _pointer(i), ct.c_int(i.size), _pointer(a))

    # grids
    def get_grid_rank(self, grid): return self._number("GetGridRank", ct.c_int(grid))
    def get_grid_size(self, grid): return self._number("GetGridSize", ct.c_int(grid))
    def get_grid_type(self, grid): return self._text("GetGridType", ct.c_int(grid))
    def get_grid_shape(self, grid, shape): return self._grid("GetGridShape", grid, shape, np.int32)
    def get_grid_spacing(self, grid, spacing): return self._grid("GetGridSpacing", grid, spacing, np.float64)
    def get_grid_origin(self, grid, origin): return self._grid("GetGridOrigin", grid, origin, np.float64)
    def get_grid_x(self, grid, x): return self._grid("GetGridX", grid, x, np.float64)
    def get_grid_y(self, grid, y): return self._grid("GetGridY", grid, y, np.float64)
    def get_grid_z(self, grid, z): return self._grid("GetGridZ", grid, z, np.float64)
    def get_grid_node_count(self, grid): return self._number("GetGridNodeCount", ct.c_int(grid))
    def get_grid_edge_count(self, grid): return self._number("GetGridEdgeCount", ct.c_int(grid))
    def get_grid_face_count(self, grid): return self._number("GetGridFaceCount", ct.c_int(grid))
    def get_grid_edge_nodes(self, grid, a): return self._grid("GetGridEdgeNodes", grid, a, np.int32)
    def get_grid_face_edges(self, grid, a): return self._grid("GetGridFaceEdges", grid, a, np.int32)
    def get_grid_face_nodes(self, grid, a): return self._grid("GetGridFaceNodes", grid, a, np.int32)
    def get_grid_nodes_per_face(self, grid, a): return self._grid("GetGridNodesPerFace", grid, a, np.int32)

    # not BMI's
    def get_grid_object_names(self, grid: int) -> list[str]:
        """The names of a grid's objects, in grid order, as the Python wrappers give them."""
        return self._of_grid("bmi_model_object_names", grid).splitlines()

    def get_object_index(self, name: str, object_name: str) -> int:
        return self.get_grid_object_names(self.get_var_grid(name)).index(object_name)

    def get_grid_name(self, grid: int) -> str:
        """The model's own name for a grid's kind of object (SWAT+'s cha, hru, aqu, ...)."""
        return self._of_grid("bmi_model_grid_name", grid)

    def branch(self, run_dir) -> "CppBmi":
        """A second model that goes on from this one's state in ``run_dir``, as the Python wrapper's ``branch``."""
        made = ct.c_void_p()
        self._call("Branch", self._own("bmi_model_branch"), str(run_dir), ct.byref(made))
        other = copy.copy(self)
        other._m, other._of = made, {}
        return other

    def save_state(self, path) -> Path:
        self._call("SaveState", self._own("bmi_model_save_state"), str(path))
        return Path(path)

    def load_state(self, path, parameters: str = "saved", settings: str = "config") -> None:
        if parameters != "saved":
            raise NotImplementedError(f"a state loaded with parameters={parameters!r}, which a C++ wrapper doesn't do")
        self._of = {}
        self._call("LoadState", self._own("bmi_model_load_state"), str(path), settings)

    def _own(self, function: str) -> ct.c_void_p:
        """One of the library's own functions, for the bridge to call."""
        if not hasattr(self._lib, function):
            raise NotImplementedError(f"{self.library.name} has no {function}: {SINCE[function]}")
        return ct.cast(getattr(self._lib, function), ct.c_void_p)

    def _of_grid(self, function: str, grid: int) -> str:
        """The text one of them gives for a grid, null where it has none."""
        f = ct.CFUNCTYPE(ct.c_char_p, ct.c_void_p, ct.c_int)(self._own(function).value)
        text = f(self._m, grid)
        if text is None:
            raise IndexError(f"no grid {grid}, or the model isn't running")
        return text.decode()


def _pointer(a: np.ndarray) -> ct.c_void_p:
    return a.ctypes.data_as(ct.c_void_p)


def lacks(library: str | Path, *functions: str) -> list[str]:
    """Which of its own functions a library hasn't got, each with where it comes from. None for one that can't be
    loaded: ``CppBmi`` says what is wrong with it."""
    try:
        lib = ct.CDLL(str(Path(library).resolve()))
    except OSError:
        return []
    return [f"{f}: {SINCE[f]}" for f in functions if not hasattr(lib, f)]


def refusals(cfg, restart=None, restart_parameters: str | None = None) -> list[str]:
    """Why this run can't have SWAT+ from C++: what it asks of SWAT+ that only the Python wrapper does, or that this
    library, an older one, doesn't."""
    if "swatplus" not in cfg.cpp_libraries:
        return []
    if cfg.surface != "swatplus":
        return ["a C++ library for SWAT+, in a run without [swatplus]"]
    library, out = cfg.cpp_libraries["swatplus"], []
    if cfg.weather:
        out.append("[weather] sets SWAT+'s weather as series, which swatplus-bmi's C++ wrapper doesn't do yet")
    if restart is not None and restart_parameters == "own":
        out.append("restart_parameters = 'own' is a warm start, which swatplus-bmi's C++ wrapper doesn't do yet")
    if cfg.exchange and cfg.exchange.get("timing") == "same_day":
        out += [f'[exchange] timing = "same_day" branches SWAT+ for its probe, and {library} has no {x}'
                for x in lacks(library, "bmi_model_branch", "bmi_model_grid_name")]
    if restart is not None:
        out += [f"a restart loads SWAT+'s saved state, and {library} has no {x}"
                for x in lacks(library, "bmi_model_load_state")]
    return out


def _written(path: Path) -> bytes:
    data = path.read_bytes()
    return CLOCK.sub(b"<clock>", data) if path.name in CLOCKED else data


def _same_files(a: Path, b: Path) -> list[str]:
    """How the files in two of SWAT+'s run folders differ, byte for byte but for the clock readings in ``CLOCKED``."""
    fa, fb = ({p.relative_to(d) for p in d.rglob("*") if p.is_file()} for d in (a, b))
    return ([f"in one run only: {p}" for p in sorted(fa ^ fb)]
            + [f"differs: {p}" for p in sorted(fa & fb) if _written(a / p) != _written(b / p)])


def check(config: str | Path, libraries: dict[str, str | Path], days: int | None = None,
          out: str | Path | None = None, restart: str | Path | None = None) -> dict:
    """The config run with the Python wrappers and with ``libraries`` ({slot: C++ library}), and compared.
    ``identical`` is that nothing differs. If the second run stops, as when the ledger finds a flow the model didn't
    take as given, ``stopped`` says why. With ``restart`` both carry on from that saved state, to ``days`` days from the
    first run's start. The runs are in ``out`` (a new temporary folder if not given, removed when
    they are the same), not in the config's own run folder."""
    import time

    from . import config as C
    from .driver import Basin
    from .reproduce import compare_outputs
    libraries = {k: Path(v).resolve() for k, v in libraries.items()}
    cfg = C.load(config)
    cfg.cpp_libraries = libraries
    if bad := refusals(cfg, restart):
        raise NotImplementedError("; ".join(bad))
    folder = Path(out).resolve() if out else Path(tempfile.mkdtemp(prefix="basinledger-cpp-"))
    took = {}
    for name, libs in (("python", {}), ("cpp", libraries)):
        cfg = C.load(config)
        cfg.run_folder, cfg.cpp_libraries = folder, libs
        t = time.monotonic()
        b = Basin(cfg, run=name, days=days, restart=restart)
        try:
            b.run()
            b.write_outputs()
        except Exception as e:
            if name == "python":     # the config's own trouble
                raise
            return {"days": b.day, "identical": False, "stopped": f"{type(e).__name__}: {e}", "folder": str(folder)}
        finally:
            b.finalize()
        took[name], n = time.monotonic() - t, b.day
    res = compare_outputs(folder / "python", folder / "cpp")
    files = _same_files(folder / "python" / "swatplus", folder / "cpp" / "swatplus")
    res |= {"days": n, "files_compared": sum(p.is_file() for p in (folder / "cpp" / "swatplus").rglob("*")), "swat_files": files,
            "seconds": took, "identical": res["bit_identical"] and not files, "folder": str(folder)}
    if res["identical"] and out is None:
        shutil.rmtree(folder)
        res["folder"] = None
    return res


def main(a) -> int:
    from .reproduce import report_lines
    res = check(a.config, {"swatplus": a.swatplus}, a.days, a.out, a.restart)
    if "stopped" in res:
        print(f"with SWAT+ from C++ the run stopped after {res['days']} days, where Python's went on: {res['stopped']}\n"
              f"the runs: {res['folder']}")
        return 1
    print(f"{res['days']} days with SWAT+ from Python ({res['seconds']['python']:.0f} s) and from C++ "
          f"({res['seconds']['cpp']:.0f} s)")
    for ln in report_lines(res):
        print(ln)
    f = res["swat_files"]
    print(f"SWAT+'s files: {res['files_compared']}, " + ("byte for byte the same" if not f else
          f"{len(f)} not the same: " + ", ".join(f[:8]) + (" ..." if len(f) > 8 else "")))
    if res["folder"]:
        print(f"the runs: {res['folder']}")
    return 0 if res["identical"] else 1

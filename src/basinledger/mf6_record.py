"""MODFLOW 6 alone: record what a coupled run feeds MODFLOW 6 each day, and run MODFLOW 6 again from that record
without the surface model, the users or any other link (docs/design/modflow6-record.md). Built Dec 12, 2026 for a
groundwater pre-calibration on a recorded coupled run: a parameter or a structure of the aquifer tested at MODFLOW
6's own cost, about a second a day on a 600,000-cell model, instead of the whole coupled run's.

**Recording** (``[modflow6_record] record = "<folder>"`` on a normal run; ``Recorder``). From the moment MODFLOW 6
starts, every value Basin Ledger writes into libmf6's memory is noted by its address. After each day's solve, so at
the values in effect at convergence (a within-day callback's last word, such as the exchange's stage limit, included),
the recorder reads:

- every address the run's links wrote after the first day was prepared (recharge, wells, river stages and
  conductances, drains, the riparian strips' ET, SFR's inflows, a mover's values, transport's sources), and
- every per-entry input of the simulation's standard boundary packages (RCH, RIV, DRN, GHB, CHD, WEL, EVT and their
  auxiliary variables), so what the model's own files give, time series included, is in the record too,

and keeps each one only on a day it changed, at the record's precision (``precision``, float32 by default; integers as
they are). Each chunk of days (a year) is a compressed npz whose first day holds every variable, so a chunk stands on
its own. Each package's entries (NBOUND and a checksum of NODELIST) are kept the same way, to be checked on replay.
Kept once: the MODFLOW 6 workspace as the run built it (``workspace/``, outputs left out), the start state (every
address the links wrote before the first day, each model's heads, lakes' and multi-aquifer wells' state), the heads at
the start of each chunk (for a replay starting there), the coupled run's own daily budget (``budget.csv``), its
observations' files and end heads (``reference/``), and a manifest: Basin Ledger's and the libraries' versions,
libmf6's checksum, the dates, the model's units (values are kept as libmf6 holds them, in the model's own units), the
precision, and every variable with where it came from.

**Running MODFLOW 6 alone** (``run_alone``; ``basinledger mf6-alone RECORD``): the workspace copied, an optional
``edit(ws)`` applied to it (a parameter or a structure under test), MODFLOW 6 opened with Basin Ledger's own
``Modflow6`` (same library, units, one-day steps), the start state set, and each day, after MODFLOW 6 reads the
day's period data, every recorded input set to its value that day, then ``on_day(mf6, day)`` if given, then the
solve. Over all the record's days or part of them (``days``; ``start`` at a chunk's first day). Returns the heads, the
daily budget (closure checked) and the observations.

**What a replay can't carry** (``CANNOT_CARRY``): the coupled models' answer to a changed aquifer. A stream's flow and
depth, and so the stage the exchange gives a river cell, are the coupled run's; so are SWAT+'s uptake of groundwater
into the soil, the riparian demand SWAT+ left unmet, users' demands capped by their supply or by a drawdown rule, and
the exchange's within-day stage limit (taken at the coupled run's converged stages). With the aquifer as recorded,
the replay is the coupled run (exactly with a float64 record and no within-day callback); with the aquifer changed, it
is the change's first-order effect on the groundwater, the surface held as it was.

**Weekly steps** (``weekly=True``): a surrogate, labelled so wherever it is reported. MODFLOW 6 takes 7-day steps
inside each stress period (a period's remainder one shorter step), each step's inputs the mean of the record's days in
it, so every rate's volume over the step (recharge, pumping, ET demand, a stream's inflow) is the days' exactly. A
head-dependent flow (rivers, drains, ET) is then solved on the week's mean stage, conductance and surface, so the
daily extremes are smoothed: a dry spell's lowest heads and a storm's peaks are approximated, not reproduced.
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import hashlib
import json
import math
import shutil
import tempfile
import warnings
import zlib
from pathlib import Path

import numpy as np

from .folders import MF6, fresh

FORMAT = 1
KIND = "basinledger modflow6 record"
CHUNK_DAYS = 365
WEEK = 7
STRUCTURE = "@STRUCTURE"  # a package's entries: (NBOUND, crc32 of NODELIST[:NBOUND])
# the standard boundary packages' per-entry inputs, read every day whoever set them
PACKAGE_INPUTS = {
    "rch": ("RECHARGE", "AUXVAR"), "riv": ("STAGE", "COND", "RBOT", "AUXVAR"), "drn": ("ELEV", "COND", "AUXVAR"),
    "ghb": ("BHEAD", "COND", "AUXVAR"), "chd": ("HEAD", "AUXVAR"), "wel": ("Q", "AUXVAR"),
    "evt": ("SURFACE", "RATE", "DEPTH", "AUXVAR"),
}
# what MODFLOW 6 carries from day to day, by package type ("" a model's own): a state, never a day's input
STATE = {"": ("X", "XOLD"), "lak": ("XNEWPAK", "XOLDPAK"), "maw": ("HEAD", "XSTO", "XOLDSTO"),
         "uzf": ("UZDPST", "UZTHST", "UZFLST", "UZSPST", "NWAVST", "WATAB", "WATABOLD", "WCNEW", "WCOLD")}
# package types whose state a replay starting inside the record doesn't carry (only heads, lakes and wells are kept)
NOT_CARRIED = {"uzf": "the unsaturated zone's water (UZF)", "csub": "compaction (CSUB)"}
CANNOT_CARRY = (
    ("the surface model's answer to a changed aquifer: a stream's flow and depth, and so the stage the exchange "
     "gives a river cell, are the coupled run's"),
    "SWAT+'s uptake of groundwater into the soil, and the riparian ET demand SWAT+ left unmet, are the coupled run's",
    "users' demands capped by their supply, or cut by a drawdown rule, are what the coupled run pumped",
    "the exchange's within-day stage limit is taken at the coupled run's converged stages, not moved again",
)
WEEKLY_LABEL = ("surrogate: weekly steps from 7-day means of the record (volumes of recharge, pumping and ET demand "
                "kept; daily extremes approximated)")


class RecordRefused(ValueError):
    """A record that can't serve the replay asked for, or a replay that doesn't match its record."""


# ---------- the simulation ----------

def models_of(ws: Path) -> list[tuple[str, str]]:
    """Every model of the simulation in ``ws``: (type, name), both upper case, from mfsim.nam's MODELS block."""
    from .coupling.mover import _blocks
    out = []
    for name, _, lines in _blocks(Path(ws) / "mfsim.nam", Path(ws)):
        if name == "MODELS":
            out += [(w[0].upper().replace("6", ""), w[2].upper()) for w in lines]
    return out


def model_packages(ws: Path) -> list[tuple[str, str]]:
    """Every package the simulation's models' name files list: (type, lower case without its 6; the file)."""
    from .coupling.mover import _blocks
    out = []
    for name, _, lines in _blocks(Path(ws) / "mfsim.nam", Path(ws)):
        if name == "MODELS":
            for w in lines:
                for b, _, plines in _blocks(Path(ws) / w[1].strip("'\""), Path(ws)):
                    if b == "PACKAGES":
                        out += [(q[0].lower().removesuffix("6"), q[1].strip("'\"")) for q in plines]
    return out


def package_types(api, model: str) -> dict[str, str]:
    """Each package of a model with a type (PACKAGE_TYPE), lower case, by its name."""
    out = {}
    for n in api.get_input_var_names():
        parts = n.split("/")
        if len(parts) == 3 and parts[0] == model and parts[2] == "PACKAGE_TYPE":
            out[parts[1]] = str(api.get_value(n)[0]).strip().lower()
    return out


def _is_state(address: str, types: dict[tuple[str, str], str]) -> bool:
    parts = address.split("/")
    if len(parts) == 2:
        return parts[1] in STATE[""]
    if len(parts) == 3:
        return parts[2] in STATE.get(types.get((parts[0], parts[1]), ""), ())
    return False


def _structure(api, model: str, package: str) -> np.ndarray:
    n = int(api.get_value(f"{model}/{package}/NBOUND")[0])
    nodes = np.ascontiguousarray(api.get_value(f"{model}/{package}/NODELIST")[:n], dtype=np.int64)
    return np.array([n, zlib.crc32(nodes.tobytes())], dtype=np.int64)


def _views(first) -> list:
    """A Modflow6 view of each groundwater-flow model of the simulation, the one started first."""
    out = [first]
    for kind, name in models_of(first.ws):
        if kind == "GWF" and name != first.model:
            out.append(first.view(name))
    return out


def budget_row(views) -> dict[str, float]:
    """One step's budget of every groundwater-flow model, m3 over the step (positive into the aquifer): each package's
    net flow, each GWF-GWF exchange's, the storage release (STO), and each model's and the whole's closure share
    (net over gross, gross floored at 1 m3, as the ledger's ``groundwater:closure_share``)."""
    from .coupling.existing import flow_packages
    row: dict[str, float] = {}
    net_all = gross_all = 0.0
    for v in views:
        m = v.model.lower()
        net = gross = 0.0
        for p in flow_packages(v, v.model):
            q = v.simvals(p)
            row[f"{m}/{p.lower()}"] = float(q.sum())
            net += float(q.sum())
            gross += float(np.abs(q).sum())
        for name, _, sign in v.exchanges():
            q = float(v.exchange_flow(name, sign).sum())
            row[f"{m}/{name.lower()}"] = q
            net += q
            gross += abs(q)
        sto = 0.0
        for s in ("STRGSS", "STRGSY"):
            x = v._try(s, v.model, "STO")
            if x is not None:
                sto += float(np.sum(x)) * v.step_days
        row[f"{m}/storage_release"] = sto
        row[f"{m}/gross"] = gross + abs(sto)
        row[f"{m}/closure_share"] = (net + sto) / max(gross + abs(sto), 1.0)
        net_all += net + sto
        gross_all += gross + abs(sto)
    row["closure_share"] = net_all / max(gross_all, 1.0)
    return row


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _versions() -> dict[str, str]:
    from importlib.metadata import PackageNotFoundError, version

    from . import __version__
    out = {"basinledger": __version__}
    for p in ("modflowapi", "xmipy", "flopy", "numpy"):
        try:
            out[p] = version(p)
        except PackageNotFoundError:
            out[p] = "not installed"
    return out


def _obs_outputs(ws: Path) -> list[str]:
    """The files the simulation's observations write (each OBS6 file's continuous FILEOUT), relative to ``ws``."""
    from .coupling.mover import _blocks
    from .coupling.timesteps import _input_files
    out = []
    for f in _input_files(ws):
        for name, words, _ in _blocks(f, ws):
            up = [w.upper() for w in words]
            if name == "CONTINUOUS" and "FILEOUT" in up:
                out.append(words[up.index("FILEOUT") + 1].strip("'\""))
    return out


OUTPUTS = (".hds", ".cbc", ".bud", ".lst", ".ucn", ".grb", ".lake.bin", ".sfr.bin")


def _copy_workspace(src: Path, dst: Path):
    """The simulation's files, its outputs (heads, budgets, listing, observations' files) left out."""
    skip = {Path(p).name.lower() for p in _obs_outputs(src)}
    shutil.copytree(src, dst, ignore=lambda d, names: [n for n in names if n.lower() in skip
                                                         or n.lower().endswith(OUTPUTS)])


def _write_json(path: Path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=1) + "\n")
    tmp.replace(path)


def _save_state(path: Path, state: dict[str, np.ndarray]):
    np.savez_compressed(path, **{k.replace("/", "|"): v for k, v in state.items()})


def _load_state(path: Path) -> dict[str, np.ndarray]:
    with np.load(path) as z:
        return {k.replace("|", "/"): z[k] for k in z.files}


class _Budget:
    """A daily budget written as CSV, its columns those of the first row."""

    def __init__(self, path: Path):
        self.path, self.cols, self.f = path, None, None

    def write(self, day: int, days: float, row: dict):
        if self.cols is None:
            self.cols = list(row)
            self.f = open(self.path, "w", newline="")  # noqa: SIM115  (written a row a day, closed by close)
            self.w = csv.writer(self.f)
            self.w.writerow(["day", "days"] + self.cols)
        self.w.writerow([day, repr(float(days))] + [repr(float(row.get(c, math.nan))) for c in self.cols])

    def close(self):
        if self.f is not None:
            self.f.close()
            self.f = None


def read_budget(path: Path) -> dict[str, np.ndarray]:
    """A budget CSV (the record's or a replay's) as columns."""
    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return {}
    cols = list(zip(*rows[1:])) if len(rows) > 1 else [[] for _ in rows[0]]
    return {h: np.array([float(x) for x in c]) for h, c in zip(rows[0], cols)}


def read_obs(path: Path) -> dict[str, np.ndarray]:
    """An observations' CSV output (time and one column per observation) as columns."""
    with open(path, newline="") as f:
        rows = [r for r in csv.reader(f) if r]
    if not rows:
        return {}
    cols = list(zip(*rows[1:])) if len(rows) > 1 else [[] for _ in rows[0]]
    return {h: np.array([float(x) for x in c]) for h, c in zip(rows[0], cols)}


# ---------- recording ----------

class Recorder:
    """Records a coupled run's MODFLOW 6 inputs (``[modflow6_record]``): attached to the run's ``Modflow6`` (or the
    first of ``Models``) right after it starts, before anything else is written into it."""

    def __init__(self, mf6, folder: str | Path, precision: str = "float32", start: dt.date | None = None,
                 length_units: str | None = None, time_units: str | None = None, source: str | None = None,
                 chunk_days: int = CHUNK_DAYS):
        if precision not in ("float32", "float64"):
            raise ValueError(f"[modflow6_record] precision is \"float32\" or \"float64\"; got {precision!r}")
        self.folder = Path(folder).resolve()
        if self.folder.exists():
            if not (self.folder / "manifest.json").exists() and any(self.folder.iterdir()):
                raise RecordRefused(f"[modflow6_record] record {self.folder} is a folder with other files in it, not a "
                                    "record: name an empty or new folder")
            shutil.rmtree(self.folder)
        self.mf = getattr(mf6, "first", mf6)
        self.api = self.mf.api
        self.folder.mkdir(parents=True)
        (self.folder / "reference").mkdir()
        _copy_workspace(self.mf.ws, self.folder / "workspace")
        self.dtype = np.float32 if precision == "float32" else np.float64
        self.chunk_days = int(chunk_days)
        self.day = 0
        self.started = False
        self.closed = False
        self.before: list[str] = []          # written before the first day: the start state
        self.after: dict[str, None] = {}     # written once the days began: a day's input, in order of first write
        self.state_written: dict[str, int] = {}  # a state written once the days began (a replay can't serve it)
        self.solving = False
        self.moved: list[int] = []           # days a link moved an input inside the solve (a within-day callback)
        self.vars: list[dict] = []
        self.index: dict[str, int] = {}
        self.last: dict[str, np.ndarray] = {}
        self.buf: dict[str, np.ndarray] = {}
        self.chunks: list[str] = []
        self.snapshots: list[int] = []
        self.types: dict[tuple[str, str], str] = {}
        self.package_vars: list[str] = []
        self.budget = _Budget(self.folder / "budget.csv")
        self.views = None
        lib = Path(self.mf.library)
        self.meta = {
            "format": FORMAT, "kind": KIND, "versions": _versions(),
            "libmf6": {"file": lib.name, "sha256": _sha256(lib)},
            "source": source, "start_date": start.isoformat() if start else None,
            "model": self.mf.model, "models": [list(m) for m in models_of(self.mf.ws)],
            "length_units": self.mf.length_units, "time_units": self.mf.time_units,
            "units_stated": {"length_units": length_units, "time_units": time_units},
            "values": "as libmf6 holds them, in the model's own units (nothing converted)",
            "precision": precision, "chunk_days": self.chunk_days, "days": 0, "complete": False,
            "cannot_carry": list(CANNOT_CARRY),
        }
        self._orig = self.api.set_value
        self.api.set_value = self._set_value
        self.mf.hooks = self
        self._write_manifest()

    # libmf6's set_value, noted
    def _set_value(self, name, values):
        if not self.started:
            if name not in self.before:
                self.before.append(name)
        elif _is_state(name, self.types):
            self.state_written.setdefault(name, self.day)
        else:
            if name not in self.after:
                self.after[name] = None
            if self.solving and (not self.moved or self.moved[-1] != self.day):
                self.moved.append(self.day)
        return self._orig(name, values)

    def before_solve(self):
        self.solving = True

    def _state(self) -> dict[str, np.ndarray]:
        """Each model's heads (or concentrations) and the advanced packages' state, as libmf6 holds them."""
        out = {}
        for _, name in models_of(self.mf.ws):
            out[f"{name}/X"] = np.array(self.api.get_value(f"{name}/X"), dtype=np.float64)
            for p, t in package_types(self.api, name).items():
                for v in STATE.get(t, ()) if t in ("lak", "maw") else ():
                    out[f"{name}/{p}/{v}"] = np.array(self.api.get_value(f"{name}/{p}/{v}"))
        return out

    def before_prepare(self):
        """Before MODFLOW 6 prepares a day: on the first, the start state."""
        if self.started:
            return
        self.started = True
        for _, name in models_of(self.mf.ws):
            for p, t in package_types(self.api, name).items():
                self.types[(name, p)] = t
        state = {a: np.array(self.api.get_value(a)) for a in self.before}
        state.update(self._state())
        _save_state(self.folder / "state_000000.npz", state)
        self.snapshots.append(0)
        self.meta["start_state"] = sorted(state)

    def _package_vars(self) -> list[str]:
        out = []
        names = set(self.api.get_input_var_names())
        for (model, p), t in sorted(self.types.items()):
            for v in PACKAGE_INPUTS.get(t, ()):
                a = f"{model}/{p}/{v}"
                if a in names and np.asarray(self.api.get_value(a)).size:
                    out.append(a)
        return out

    def _structure_packages(self, addresses) -> list[tuple[str, str]]:
        names = set(self.api.get_input_var_names()) | set(self.api.get_output_var_names())
        seen = []
        for a in addresses:
            parts = a.split("/")
            if len(parts) == 3 and (parts[0], parts[1]) not in seen and f"{parts[0]}/{parts[1]}/NODELIST" in names:
                seen.append((parts[0], parts[1]))
        return seen

    def _keep(self, address: str, value: np.ndarray, source: str):
        i = self.index.get(address)
        if i is None:
            i = self.index[address] = len(self.vars)
            self.vars.append({"address": address, "dtype": str(value.dtype), "shape": list(value.shape),
                              "first_day": self.day, "source": source})
        last = self.last.get(address)
        if last is None or self.day % self.chunk_days == 0 or not np.array_equal(last, value):
            self.last[address] = value
            self.buf[f"{i}@{self.day}"] = value

    def _read(self, address: str) -> np.ndarray:
        v = np.asarray(self.api.get_value(address))
        return v.astype(self.dtype) if np.issubdtype(v.dtype, np.floating) else v.copy()

    def after_solve(self):
        """After a day's solve: the day's inputs, at the values in effect at convergence, and its budget."""
        self.solving = False
        if self.views is None:
            self.views = _views(self.mf)
            self.package_vars = self._package_vars()
        coupled = [a for a in self.after if a not in self.package_vars]
        for a in self.package_vars:
            self._keep(a, self._read(a), "package")
        for a in coupled:
            self._keep(a, self._read(a), "coupling")
        for model, p in self._structure_packages(self.package_vars + coupled):
            self._keep(f"{model}/{p}/{STRUCTURE}", _structure(self.api, model, p), "structure")
        self.budget.write(self.day, 1.0, budget_row(self.views))
        self.day += 1
        if self.day % self.chunk_days == 0:
            self._flush()
            _save_state(self.folder / f"state_{self.day:06d}.npz", self._state())
            self.snapshots.append(self.day)
            self._write_manifest()

    def _flush(self):
        """The chunk's days to its file (one per chunk, even with nothing in it, so chunk k is inputs_k)."""
        if len(self.chunks) * self.chunk_days >= self.day:
            return
        name = f"inputs_{len(self.chunks):04d}.npz"
        np.savez_compressed(self.folder / name, **self.buf)
        self.chunks.append(name)
        self.buf = {}

    def _write_manifest(self):
        self.meta.update(days=self.day, variables=self.vars, chunks=self.chunks, snapshots=self.snapshots,
                         state_written_in_run=self.state_written, moved_in_solve=self.moved)
        _write_json(self.folder / "manifest.json", self.meta)

    def close(self):
        """The last chunk, the budget, the end heads and the manifest (call before MODFLOW 6 is finalized)."""
        if self.closed:
            return
        self.closed = True
        self.api.set_value = self._orig
        self.mf.hooks = None
        self._flush()
        self.budget.close()
        if self.started:
            _save_state(self.folder / "reference" / "heads_end.npz", self._state())
        self.meta["complete"] = self.started  # closed with every day it ran written
        self._write_manifest()

    def after_finalize(self):
        """The coupled run's observations' files, complete once MODFLOW 6 is finalized."""
        kept = []
        for rel in _obs_outputs(self.mf.ws):
            src = self.mf.ws / rel
            if src.is_file():
                dst = self.folder / "reference" / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                kept.append(rel)
        self.meta["reference_obs"] = kept
        _write_json(self.folder / "manifest.json", self.meta)


# ---------- reading ----------

class Record:
    """A record's manifest, and its values day by day."""

    def __init__(self, folder: str | Path):
        self.folder = Path(folder)
        p = self.folder / "manifest.json"
        if not p.exists():
            raise RecordRefused(f"{self.folder}: no MODFLOW 6 record here (no manifest.json)")
        self.meta = json.loads(p.read_text())
        if self.meta.get("kind") != KIND or self.meta.get("format") != FORMAT:
            raise RecordRefused(f"{self.folder}: not a MODFLOW 6 record of format {FORMAT}")
        if not self.meta.get("complete"):
            warnings.warn(f"{self.folder}: the record's run didn't finish; it holds {self.days} days", stacklevel=2)
        if self.meta.get("state_written_in_run"):
            raise RecordRefused(f"{self.folder}: the run set MODFLOW 6's state during its days "
                                f"({', '.join(sorted(self.meta['state_written_in_run']))}), which a replay can't serve")
        self.vars = self.meta["variables"]
        self.chunk_days = int(self.meta["chunk_days"])

    @property
    def days(self) -> int:
        return int(self.meta["days"])

    @property
    def start_date(self) -> dt.date | None:
        s = self.meta.get("start_date")
        return dt.date.fromisoformat(s) if s else None

    def days_of(self, first: int, last: int):
        """Each day's values in effect from ``first`` to ``last`` (exclusive): (day, {address: array}), the dict the
        same object, updated in place."""
        now: dict[str, np.ndarray] = {}
        k = first // self.chunk_days
        day = first
        while day < last:
            name = f"inputs_{k:04d}.npz"
            if k >= len(self.meta["chunks"]) or self.meta["chunks"][k] != name:
                raise RecordRefused(f"{self.folder}: chunk {name} missing")
            by_day: dict[int, list[tuple[str, np.ndarray]]] = {}
            with np.load(self.folder / name) as z:
                for key in z.files:
                    i, d = key.split("@")
                    by_day.setdefault(int(d), []).append((self.vars[int(i)]["address"], z[key]))
            stop = min(last, (k + 1) * self.chunk_days)
            for d in range(k * self.chunk_days, stop):
                for a, v in by_day.get(d, ()):
                    now[a] = v
                if d >= day:
                    yield d, now
            day = stop
            k += 1

    def state(self, day: int) -> dict[str, np.ndarray]:
        p = self.folder / f"state_{day:06d}.npz"
        if day not in self.meta.get("snapshots", []) or not p.exists():
            raise RecordRefused(f"{self.folder}: a replay starts on a day the record kept the heads for: "
                                f"{', '.join(str(s) for s in self.meta.get('snapshots', []))}; not day {day}")
        return _load_state(p)


# ---------- weekly steps ----------

def weekly_steps(ws: str | Path, time_units: str | None = None) -> list[tuple[int, int]]:
    """The simulation in ``ws`` (one-day steps: a record's workspace) rewritten to 7-day steps inside each stress
    period, a period's remainder of 1 to 6 days a period of its own with one step (every input file's PERIOD blocks
    renumbered to match). Returns each step's (first day, days)."""
    import re

    from .coupling import timesteps as TS
    from .coupling.modflow6 import DAYS
    ws = Path(ws)
    path = TS.tdis_file(ws)
    lines, options, rows = TS._read(path)
    per_day = 1.0 / DAYS[TS._unit(path, options, time_units)]
    out, steps, first_of, nper, day = list(lines), [], {}, 0, 0
    drop_rows = []
    new_rows: dict[int, list[str]] = {}
    for k, (i, perlen, nstp, _) in enumerate(rows, start=1):
        n = round(perlen / per_day)
        if abs(perlen / per_day - n) > 1e-9 or nstp != n:
            raise RecordRefused(f"{path.name}: period {k} isn't one-day steps; weekly steps start from a record's "
                                "workspace")
        first_of[k] = nper + 1
        weeks, rest = divmod(n, WEEK)
        parts = ([(weeks * WEEK, weeks)] if weeks else []) + ([(rest, 1)] if rest else [])
        new_rows[i] = [f"  {d * per_day!r} {s} 1.0" for d, s in parts]
        for d, s in parts:
            nper += 1
            for _ in range(s):
                steps.append((day, d // s))
                day += d // s
        drop_rows.append(i)
    text, block = [], None
    for j, line in enumerate(out):
        words = line.split()
        if words and words[0].upper() == "BEGIN":
            block = words[1].upper() if len(words) > 1 else None
        elif words and words[0].upper() == "END":
            block = None
        elif block == "DIMENSIONS" and words and words[0].upper() == "NPER":
            line = f"  NPER  {nper}"
        if j in new_rows:
            text += new_rows[j]
            continue
        text.append(line)
    path.write_text("# Basin Ledger: weekly steps, a surrogate (mf6_record.weekly_steps)\n" + "\n".join(text) + "\n")
    if nper != len(rows):
        begin = re.compile(r"^(\s*BEGIN\s+PERIOD\s+)(\d+)(.*)$", re.IGNORECASE)
        end = re.compile(r"^(\s*END\s+PERIOD\s+)(\d+)(.*)$", re.IGNORECASE)
        for f, kind in TS._input_files(ws).items():
            if f == path or kind:
                continue
            src = f.read_text().splitlines()
            changed = False
            for j, line in enumerate(src):
                for rx in (begin, end):
                    m = rx.match(line)
                    if m:
                        src[j] = f"{m.group(1)}{first_of[int(m.group(2))]}{m.group(3)}"
                        changed = True
            if changed:
                f.write_text("\n".join(src) + "\n")
    return steps


# ---------- running MODFLOW 6 alone ----------

@dataclasses.dataclass
class Mf6Run:
    """MODFLOW 6 alone on a record: the workspace it ran in (its own output files there), each groundwater-flow
    model's heads at the end (m, per reduced node), the budget of each step (``budget_row``'s columns, m3 over the
    step, with ``day`` and ``days``), each observations' file by its name (columns: ``time`` and one per observation,
    in the model's units), the worst closure share, and what it is and can't carry."""
    workspace: Path
    start_date: dt.date | None
    first_day: int
    days: int
    heads: dict[str, np.ndarray]
    budget: dict[str, np.ndarray]
    obs: dict[str, dict[str, np.ndarray]]
    closure: float
    weekly: bool
    label: str
    cannot_carry: tuple[str, ...] = CANNOT_CARRY


def _apply(api, values: dict[str, np.ndarray], dtypes: dict[str, str]):
    for a, v in values.items():
        api.set_value(a, np.asarray(v, dtype=dtypes.get(a, v.dtype)))


def run_alone(record: str | Path, days: int | None = None, start: int = 0, edit=None, on_day=None,
              folder: str | Path | None = None, weekly: bool = False, library: str | None = None,
              closure_rtol: float = 1e-6) -> Mf6Run:
    """MODFLOW 6 alone on a record (see the module's docstring): ``days`` from day ``start`` (0, or a day the record
    kept the heads for: a chunk's first), all the record's if not given. ``edit(ws)`` changes the workspace's files
    before MODFLOW 6 reads them; ``on_day(mf6, day)`` changes a day's inputs once the record's are set (an input the
    coupling set each day comes from the record, so an edit to its file has no effect: change it here). ``folder``:
    where it runs (a temporary folder if not given; kept). ``weekly``: the surrogate's 7-day steps. Each step's closure
    is held within ``closure_rtol`` of its gross flow."""
    from .coupling.modflow6 import Modflow6, remaining_simulation
    rec = Record(record)
    meta = rec.meta
    days = rec.days - start if days is None else int(days)
    if start < 0 or days < 1 or start + days > rec.days:
        raise RecordRefused(f"days {start} to {start + days} of a record of {rec.days} days")
    ws = fresh(folder if folder is not None else tempfile.mkdtemp(prefix="mf6alone_"), MF6, {"the record": rec.folder})
    shutil.copytree(rec.folder / "workspace", ws, dirs_exist_ok=True)
    stated = meta["units_stated"]
    if start:
        gwt = [n for k, n in models_of(ws) if k != "GWF"]
        if gwt:
            raise RecordRefused(f"a replay starting on day {start} doesn't carry the transport models' state ({gwt})")
        remaining_simulation(ws, ws, start, stated.get("time_units"))
    steps = weekly_steps(ws, stated.get("time_units")) if weekly else None
    if edit is not None:
        edit(ws)
    m = Modflow6(ws, meta["model"], library=library, length_units=stated.get("length_units"),
                 time_units=stated.get("time_units"))
    out_budget = ws / "budget.csv"
    budget = _Budget(out_budget)
    worst = 0.0
    try:
        if _sha256(Path(m.library)) != meta["libmf6"]["sha256"]:
            warnings.warn(f"libmf6 ({m.library}) isn't the one the record was made with ({meta['libmf6']['file']}): the "
                          "replay may differ from the coupled run in the last digits", stacklevel=2)
        if start:
            for t, p in model_packages(ws):
                if t in NOT_CARRIED:
                    raise RecordRefused(f"a replay starting on day {start} doesn't carry {NOT_CARRIED[t]}: "
                                        f"{p}; start on day 0")
        state0 = rec.state(0)
        if start:  # the links' start values, then the heads and package state kept for the day
            snap = rec.state(start)
            state0 = {a: v for a, v in state0.items() if a not in snap and not a.endswith("/X")}
            state0.update(snap)
        _apply(m.api, state0, {})
        dtypes = {v["address"]: "float64" if "float" in v["dtype"] else v["dtype"] for v in rec.vars}
        views = _views(m)
        days_iter = rec.days_of(start, start + days)
        if not weekly:
            for d, now in days_iter:
                m.prepare_day()
                _set_day(m.api, now, dtypes, d)
                if on_day is not None:
                    on_day(m, d)
                m.solve_day()
                row = budget_row(views)
                worst = max(worst, abs(row["closure_share"]))
                budget.write(d, 1.0, row)
            ran = days
        else:
            ran = 0
            for first, n, values in weeks(days_iter, steps, start, days):
                dd = m.prepare_step()
                if abs(dd - n) > 1e-9:
                    raise RecordRefused(f"MODFLOW 6's step from day {first} is {dd} days; expected {n}")
                _set_day(m.api, values, dtypes, first)
                if on_day is not None:
                    on_day(m, first)
                m.solve_day()
                row = budget_row(views)
                worst = max(worst, abs(row["closure_share"]))
                budget.write(first, n, row)
                ran = first + n - start
        heads = {v.model: v.head() for v in views}
    finally:
        budget.close()
        m.finalize()
    if worst > closure_rtol:
        raise RecordRefused(f"MODFLOW 6 alone: a step's budget closes to {worst:.3g} of its gross flow, past "
                            f"{closure_rtol:g}")
    obs = {}
    for rel in _obs_outputs(ws):
        if (ws / rel).is_file():
            obs[rel] = read_obs(ws / rel)
    return Mf6Run(ws, rec.start_date, start, ran, heads, read_budget(out_budget), obs, worst, weekly,
                  WEEKLY_LABEL if weekly else "MODFLOW 6 alone on the record's daily inputs")


def weeks(days_iter, steps: list[tuple[int, int]], start: int, days: int):
    """Each weekly step's inputs from the record's days (``Record.days_of``): (first day, days, values), a real value
    the mean of its days (so a rate's volume over the step is the days' exactly), an integer the step's last day's, a
    package's entries the same every day of it or refused. ``steps``: ``weekly_steps``' (first day from ``start``,
    days), taken while they end within ``days``."""
    for first, n in steps:
        if first + n > days:
            return
        sums: dict[str, np.ndarray] = {}
        last: dict[str, np.ndarray] = {}
        for _ in range(n):
            _, now = next(days_iter)
            for a, v in now.items():
                if a.endswith(STRUCTURE):
                    if a in last and not np.array_equal(last[a], v):
                        raise RecordRefused(f"{a.rsplit('/', 1)[0]}: its entries change inside the week from day "
                                            f"{start + first}")
                    last[a] = v
                elif np.issubdtype(v.dtype, np.floating):
                    sums[a] = sums[a] + v.astype(np.float64) if a in sums else v.astype(np.float64)
                else:
                    last[a] = v
        yield start + first, n, {**last, **{a: x / n for a, x in sums.items()}}


def _set_day(api, now: dict[str, np.ndarray], dtypes, day: int):
    """A day's (or a week's) recorded values set, each package's entries checked against the record's first."""
    for a, v in now.items():
        if a.endswith(STRUCTURE):
            model, p, _ = a.split("/")
            here = _structure(api, model, p)
            if not np.array_equal(here, v):
                raise RecordRefused(f"{model}/{p} on day {day}: {int(here[0])} entries where the record has "
                                    f"{int(v[0])}{' at other cells' if here[0] == v[0] else ''}; an edit that changes "
                                    "a recorded package's entries can't take its recorded values")
    for a, v in now.items():
        if not a.endswith(STRUCTURE):
            api.set_value(a, np.asarray(v, dtype=dtypes.get(a, v.dtype)))


def compare(record: str | Path, run: Mf6Run) -> dict[str, float]:
    """How far a daily replay is from the coupled run it was recorded from: the largest difference of each budget
    column over the days replayed (m3), of each observation (the model's units), and of the end heads (m, when the
    replay ran to the record's end)."""
    rec = Record(record)
    out: dict[str, float] = {}
    ref = read_budget(rec.folder / "budget.csv")
    d0, n = run.first_day, len(run.budget.get("day", []))
    for c, v in run.budget.items():
        if c in ref and c not in ("day", "days"):
            out[f"budget:{c}"] = float(np.max(np.abs(v - ref[c][d0:d0 + n]))) if n else 0.0
    for rel, cols in run.obs.items():
        p = rec.folder / "reference" / rel
        if p.is_file():
            r = read_obs(p)
            for c, v in cols.items():
                if c.lower() != "time" and c in r:
                    k = min(len(v), len(r[c]) - d0)
                    out[f"obs:{rel}:{c}"] = float(np.nanmax(np.abs(v[:k] - r[c][d0:d0 + k]))) if k > 0 else 0.0
    if not run.weekly and run.first_day + run.days == rec.days:
        from .coupling.modflow6 import METERS
        end = _load_state(rec.folder / "reference" / "heads_end.npz")
        f = METERS[rec.meta["length_units"]]
        for model, h in run.heads.items():
            out[f"heads_end:{model}"] = float(np.max(np.abs(h - end[f"{model}/X"] * f))) if len(h) else 0.0
    return out


# ---------- the command line ----------

def load_edit(spec: str):
    """``module:function`` or ``path/to/file.py:function``: an ``edit(ws)`` for ``run_alone``."""
    import importlib
    import importlib.util
    where, sep, name = spec.rpartition(":")
    if not sep or not where or not name:
        raise ValueError(f"--edit {spec!r}: give module:function or file.py:function")
    if where.endswith(".py"):
        path = Path(where).resolve()
        sp = importlib.util.spec_from_file_location(path.stem, path)
        mod = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(mod)
    else:
        mod = importlib.import_module(where)
    return getattr(mod, name)


def cli(a) -> int:
    """``basinledger mf6-alone``: MODFLOW 6 alone on a record; with ``--check``, against the coupled run."""
    run = run_alone(a.record, days=a.days, start=a.start, folder=a.out,
                    edit=load_edit(a.edit) if a.edit else None, weekly=a.weekly)
    print(f"MODFLOW 6 alone ({run.label}): days {run.first_day} to {run.first_day + run.days}, "
          f"worst closure {run.closure:.2e} of the gross flow")
    print(f"workspace: {run.workspace} (budget.csv, the model's own outputs)")
    for c in run.cannot_carry:
        print(f"not carried: {c}")
    if not a.check:
        return 0
    if run.weekly:
        print("--check compares a daily replay with the coupled run; weekly steps are a surrogate")
        return 1
    diff = compare(a.record, run)
    worst = max(diff.values(), default=0.0)
    big = {k: v for k, v in diff.items() if v > a.tolerance}
    print(f"against the coupled run: {len(diff)} budget columns, observations and end heads; largest difference "
          f"{worst:.3g}" + (f"; {len(big)} past {a.tolerance:g}:" if big else f", all within {a.tolerance:g}"))
    for k, v in sorted(big.items(), key=lambda kv: -kv[1])[:20]:
        print(f"  {k}: {v:.3g}")
    return 1 if big else 0

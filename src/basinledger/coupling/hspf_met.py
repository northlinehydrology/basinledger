"""HSPF's weather from the run's one forcing (``[hspf] met``; docs/design/hspf-slot.md, choice 1).

HSPF reads its meteorological series from WDM files, through its UCI's EXT SOURCES block. With ``met`` the slot writes
one of those files from the run's ``[forcing]`` before HSPF starts, and each day holds what every segment and reach read
to the forcing::

    [hspf]
    met_file = "WDM2"                            # the UCI's WDM file (its FILES block) the slot writes, whole
    met = {11 = "forcing:basin",                 # each dataset the UCI reads from it, from a [forcing] place ...
           12 = {file = "weather/et.csv", column = "basin"}}   # ... or, for potential ET, a daily reference ET CSV

**The UCI is the study's own**: its EXT SOURCES entries say which segments and reaches read each dataset, as what, and
in what units. The slot reads them and changes nothing. A dataset's place gives the column its member needs:

==================  =============================  =================================
HSPF member         forcing column                 dataset's values, METR (or ENGL)
==================  =============================  =================================
PREC                precipitation                  mm (in) in the hour
PETINP, POTEV       potential_et                   mm (in) in the hour, or in the day from a daily CSV
GATMP, AIRTMP       temperature                    degC (degF)
DTMPG, DEWTMP       temperature and humidity       dewpoint, degC (degF)
WINMOV, WIND        wind                           km (miles) in the hour
SOLRAD              shortwave                      langleys in the hour
CLOUD               cloud                          tenths
==================  =============================  =================================

The file is written into a copy of the UCI's folder in the run's folder (``hspf/model``), under the name the UCI's FILES
block gives it, by RESPEC's own WDM library (hspf-bmi's ``write_wdm``). Copied beside the study's UCI, it runs the UCI
outside Basin Ledger on the same weather. A saved run keeps the file and a restart runs on it (the WDM library dates
every dataset it makes, so another writing isn't the same file), once the run's forcing is found to give the same
series.

**One forcing.** Once ``met`` is given every weather input the UCI reads comes from it: an entry into one of the members
above from another WDM file is refused. A segment's factors on an input sum to 1 (one dataset, or gages weighted), so
HSPF's rain is the run's rain; potential ET alone takes any factor above zero, a pan or cover coefficient. A rain or
temperature adjustment is a ``[forcing]`` place of its own.

**The check.** hspf-bmi reports each input as each segment and reach read it. Every day its total (or mean) is held to
the forcing's within ``RTOL`` [A], and the run stops on a day that isn't. HSPF's own unit conversions are rounded:
its catalog takes a millimetre as 0.0394 in (0.08% more rain than the dataset's), a reach's degF to degC as 0.555 and a
segment's degC to degF as 1.8 (T + 17.8), 0.022 degC warm. HSPF doesn't keep the cloud cover its land reads, so that
one isn't checked on the land.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import math
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..forcing import daily_reference_et, saturation_vapor_pressure
from ..units import DAY

IN, MILE = 25.4, 1.609344                 # mm, km
LANGLEY_HOUR = 41868.0 / 3600.0           # W m-2 for a langley in the hour (1 cal cm-2 at 4.1868 J, hspf-bmi's calorie)
RTOL = 2e-3                               # [A] a day's total or mean HSPF read, against the forcing's


@dataclass(frozen=True)
class Kind:
    """A weather input: the forcing columns it takes, whether its values are totals over the interval, its dataset's
    values from the forcing's in metric and English units, what a day of it is called, and the least difference that
    counts (in the day's unit)."""
    columns: tuple[str, ...]
    total: bool
    metric: tuple[float, float]           # (factor, offset) from the forcing's unit
    english: tuple[float, float]
    unit: str
    atol: float


KINDS = {
    "precipitation": Kind(("precipitation",), True, (1.0, 0.0), (1 / IN, 0.0), "mm", 1e-3),
    "potential ET": Kind(("potential_et",), True, (1.0, 0.0), (1 / IN, 0.0), "mm", 1e-3),
    "air temperature": Kind(("temperature",), False, (1.0, 0.0), (1.8, 32.0), "degC", 0.025),
    "dewpoint": Kind(("temperature", "humidity"), False, (1.0, 0.0), (1.8, 32.0), "degC", 0.025),
    "wind": Kind(("wind",), True, (3.6, 0.0), (3.6 / MILE, 0.0), "m s-1", 1e-3),
    "solar radiation": Kind(("shortwave",), True, (1 / LANGLEY_HOUR, 0.0), (1 / LANGLEY_HOUR, 0.0), "W m-2", 1e-2),
    "cloud cover": Kind(("cloud",), False, (10.0, 0.0), (10.0, 0.0), "of the sky", 1e-3),
}
MEMBERS = {"PREC": "precipitation", "PETINP": "potential ET", "POTEV": "potential ET", "GATMP": "air temperature",
           "AIRTMP": "air temperature", "DTMPG": "dewpoint", "DEWTMP": "dewpoint", "WINMOV": "wind", "WIND": "wind",
           "SOLRAD": "solar radiation", "CLOUD": "cloud cover"}
GRID = {"PERLND": 0, "IMPLND": 1, "RCHRES": 2}   # hspf-bmi's grids
_P, _I, _R = "land~pervious_surface", "land~impervious_surface", "channel_water_surface"
# hspf-bmi's name for what each kind of operation read into a member. None: HSPF keeps nothing of it
READ = {
    **{(op, m): f"{obj}{tail}" for op, obj in (("PERLND", _P), ("IMPLND", _I)) for m, tail in (
        ("PREC", "_water__precipitation_leq-volume_flux"), ("GATMP", "_air~gage__temperature"),
        ("AIRTMP", "_air__temperature"), ("DTMPG", "_air_water~vapor__dew_point_temperature"),
        ("WINMOV", "_wind__speed"), ("SOLRAD", "_radiation~incoming~shortwave__energy_flux"))},
    ("PERLND", "PETINP"): "land~pervious_water__unadjusted_potential_evapotranspiration_volume_flux",
    ("IMPLND", "PETINP"): "land~impervious_surface_water__unadjusted_potential_evapotranspiration_volume_flux",
    ("PERLND", "CLOUD"): None, ("IMPLND", "CLOUD"): None,
    ("RCHRES", "PREC"): f"{_R}_water__precipitation_leq-volume_flux",
    ("RCHRES", "POTEV"): f"{_R}_water__potential_evaporation_volume_flux",
    ("RCHRES", "GATMP"): f"{_R}_air~gage__temperature", ("RCHRES", "AIRTMP"): f"{_R}_air__temperature",
    ("RCHRES", "DEWTMP"): f"{_R}_air_water~vapor__dew_point_temperature", ("RCHRES", "WIND"): f"{_R}_wind__speed",
    ("RCHRES", "SOLRAD"): f"{_R}_radiation~incoming~shortwave__energy_flux",
    ("RCHRES", "CLOUD"): f"{_R}_sky~cloud-covered__area_fraction",
}


class HspfWeather(ValueError):
    """The UCI's weather and the run's forcing don't agree: an entry the slot can't feed, or a day HSPF read other
    weather than the run's."""


@dataclass
class Entry:
    """An EXT SOURCES line from a WDM file into a weather input."""
    file: str               # WDM1 to WDM4
    dataset: int
    name: str               # the dataset's TSTYPE
    metric: bool
    factor: float
    op: str
    ops: range
    member: str
    line: str


@dataclass
class Met:
    """The datasets to write: each one's name, kind, units and entries."""
    path: str                                           # the WDM file, in the UCI's folder
    datasets: dict[int, tuple[str, str, bool]] = field(default_factory=dict)   # number -> (TSTYPE, kind, metric)
    # (operation, member) -> operation number -> [(dataset, factor)]
    reads: dict[tuple[str, str], dict[int, list[tuple[int, float]]]] = field(default_factory=dict)


def _wdm(name: str) -> str:
    """A UCI's name for a WDM file: WDM is WDM1."""
    return "WDM1" if name.upper() == "WDM" else name.upper()


def entries(lines: list[str]) -> list[Entry]:
    """Every EXT SOURCES line from a WDM file into a weather input of a PERLND, IMPLND or RCHRES."""
    from .hspf import _field, _int, _real, block
    out = []
    for ln in block(lines, "EXT SOURCES"):
        op, member = _field(ln, 44, 49), _field(ln, 66, 71)
        if not _field(ln, 1, 6).upper().startswith("WDM") or (op, member) not in READ:
            continue
        first = int(_field(ln, 50, 53))
        out.append(Entry(_wdm(_field(ln, 1, 6)), int(_field(ln, 7, 10)), _field(ln, 12, 17),
                         _field(ln, 21, 24).upper() == "METR", _real(_field(ln, 29, 38), 1.0), op,
                         range(first, _int(_field(ln, 54, 57), first) + 1), member, " ".join(ln.split())))
    return out


def read_met(uci: Path, met_file: str, met: dict[int, object]) -> Met:
    """The UCI's weather entries against ``met``, refusing what the forcing can't feed or wouldn't reach (every
    problem at once)."""
    from .hspf import _field, _text, block
    lines, bad = _text(uci), []
    name = _wdm(met_file)
    files = {_wdm(_field(ln, 1, 6)): ln[16:].strip() for ln in block(lines, "FILES")
             if ln[:6].strip().upper().startswith("WDM")}
    path = files.get(name, "")
    if not path:
        bad.append(f"met_file {met_file!r}: the UCI's FILES block has no {name} (it has {', '.join(files) or 'none'})")
    elif Path(path).name != path or "\\" in path:
        bad.append(f"met_file {met_file!r} is {path!r} in the FILES block; the slot writes a file in the UCI's folder, "
                   "so give its name alone")
    out, found = Met(path), entries(lines)
    for e in found:
        kind = MEMBERS[e.member]
        if e.file != name:
            bad.append(f"EXT SOURCES {e.line}: {kind} from {e.file}, not the run's forcing ({name}): one forcing per "
                       "study, so every weather input HSPF reads comes from met_file")
            continue
        if e.dataset not in met:
            bad.append(f"EXT SOURCES {e.line}: met has no {e.dataset}")
            continue
        if isinstance(met[e.dataset], dict) and kind != "potential ET":
            bad.append(f"EXT SOURCES {e.line}: met {e.dataset} is a daily reference ET CSV and the UCI reads it as "
                       f"{kind}")
        was = out.datasets.setdefault(e.dataset, (e.name, kind, e.metric))
        if was != (e.name, kind, e.metric):
            bad.append(f"EXT SOURCES {e.line}: dataset {e.dataset} is also read as {was[0]}, {was[1]} in "
                       f"{'METR' if was[2] else 'ENGL'}; a dataset is one series in one unit system")
        if not e.factor > 0:
            bad.append(f"EXT SOURCES {e.line}: its factor is {e.factor:g}; a weather input's is above zero")
        for n in e.ops:
            out.reads.setdefault((e.op, e.member), {}).setdefault(n, []).append((e.dataset, e.factor))
    for (op, member), by in out.reads.items():
        for n, x in by.items():
            total = sum(f for _, f in x)
            if MEMBERS[member] != "potential ET" and abs(total - 1.0) > 1e-5:
                bad.append(f"{op} {n} {member}: its factors sum to {total:g}, so HSPF's {MEMBERS[member]} isn't the "
                           "run's; adjust it in a [forcing] place of its own")
    unread = sorted(set(met) - set(out.datasets))
    if unread and path:
        bad.append(f"met {unread}: no EXT SOURCES entry reads {name}'s dataset{'s' * (len(unread) > 1)} "
                   f"{', '.join(map(str, unread))} as weather")
    weather = {e.line for e in found}
    for ln in block(lines, "EXT SOURCES"):
        if _wdm(_field(ln, 1, 6)) == name and " ".join(ln.split()) not in weather:
            bad.append(f"EXT SOURCES {' '.join(ln.split())}: {name} holds the run's weather alone; keep other series in "
                       "another WDM file")
    for ln in block(lines, "EXT TARGETS"):
        if _wdm(_field(ln, 44, 49)) == name:
            bad.append(f"EXT TARGETS {' '.join(ln.split())}: HSPF would write into {name}, which holds the run's "
                       "weather alone")
    for ln in block(lines, "NETWORK"):
        if (_field(ln, 44, 49), _field(ln, 66, 71)) in READ:
            bad.append(f"NETWORK {' '.join(ln.split())}: weather from another operation, not the run's forcing")
    if bad:
        raise HspfWeather(f"[hspf] {Path(uci).name}: " + "; ".join(bad) + " (docs/design/hspf-slot.md, choice 1)")
    return out


def dewpoint(t_c: np.ndarray, rh: np.ndarray) -> np.ndarray:
    """degC, from the air temperature and relative humidity (percent, capped at 100): Bolton's (1980) saturation vapor
    pressure, as forcing.py uses, inverted."""
    x = np.log(np.minimum(rh, 100.0) / 100.0 * saturation_vapor_pressure(np.asarray(t_c)) / 611.2)
    return 243.5 * x / (17.67 - x)


class Weather:
    """The run's forcing as HSPF's datasets: written before HSPF starts, and each day held to what HSPF read."""

    def __init__(self, met: Met, sources: dict[int, object], hourly, start: dt.date, end: dt.datetime):
        """``hourly``: a place's table by name (the driver's); ``end``: the UCI's END, which the weather must reach,
        since HSPF runs on to it."""
        self.met, self.start = met, start
        self.days = math.ceil((end - dt.datetime.combine(start, dt.time())) / dt.timedelta(days=1))
        self.values: dict[int, np.ndarray] = {}    # the forcing's own, by day: hours, or one value for a daily CSV
        for n, (_, kind, _) in met.datasets.items():
            src = sources[n]
            if isinstance(src, dict):
                self.values[n] = daily_reference_et(src["file"], src["column"], start, self.days)[:, None]
                continue
            table = hourly(src[len("forcing:"):])
            missing = [c for c in KINDS[kind].columns if c not in table.columns]
            if missing:
                raise HspfWeather(f"[hspf] met {n}: the UCI reads it as {kind}, and [forcing] {src[len('forcing:'):]} "
                                  f"({table.path}) has no {' or '.join(missing)} column")
            cols = [table.hours(c, start, self.days) for c in KINDS[kind].columns]
            if kind == "dewpoint" and np.any(cols[1] <= 0):
                raise HspfWeather(f"[hspf] met {n}: {table.path} has a humidity of {cols[1].min():g}%, which has no "
                                  "dewpoint")
            self.values[n] = dewpoint(*cols) if kind == "dewpoint" else cols[0]

    def write(self, folder: Path, hspf: str | Path | None = None, saved: Path | None = None) -> Path:
        """The WDM file, new, in ``folder``; for a restart, the saved run's (``saved``, the folder ``save`` wrote).
        ``hspf``: the stepping build whose WDM writer is used."""
        from hspf_bmi.wdm import Series, write_wdm
        out = folder / self.met.path
        out.unlink(missing_ok=True)
        series, h = [], hashlib.sha256()
        for n, (name, kind, metric) in sorted(self.met.datasets.items()):
            k = KINDS[kind]
            a, b = k.metric if metric else k.english
            v = (self.values[n] * a + b).astype(np.float32)      # as WDM holds it
            step = 86400 // v.shape[1]
            h.update(f"{n} {name} {metric} {step} {v.size} {self.start}\n".encode() + v.astype("<f4").tobytes())
            series.append(Series(n, v.ravel(), dt.datetime.combine(self.start, dt.time()), step, name,
                                 2 if k.total else 1))
        self.file, self.digest = out, h.hexdigest()
        if saved is None:
            write_wdm(out, series, hspf)
            return out
        was = saved / "forcing.sha256"
        if not was.is_file():
            raise HspfWeather(f"[hspf] the saved state in {saved.parent} was run on the UCI's own weather, not on the "
                              "run's forcing (met): HSPF repeats the saved run, so its weather stays the same")
        if was.read_text().strip() != self.digest:
            raise HspfWeather(f"[hspf] the run's forcing isn't the one the state in {saved.parent} was saved with: "
                              "HSPF repeats the saved run, so its weather stays the same")
        shutil.copy2(saved / "forcing.wdm", out)
        return out

    def save(self, folder: Path) -> None:
        """The WDM file as written and its series' digest, for a restart."""
        shutil.copy2(self.file, folder / "forcing.wdm")
        (folder / "forcing.sha256").write_text(self.digest + "\n")

    def expected(self, op: str, member: str, numbers: list[int], d: int) -> np.ndarray:
        """What each operation should have read over day ``d``: mm, or the day's mean in the forcing's unit; NaN where
        the UCI gives it none."""
        by, kind = self.met.reads.get((op, member), {}), KINDS[MEMBERS[member]]
        whole = np.sum if kind.unit == "mm" else np.mean
        return np.array([sum(f * float(whole(self.values[n][d])) for n, f in by[i]) if i in by else np.nan
                         for i in numbers])

    def check(self, get, numbers: dict[str, list[int]], d: int) -> None:
        """Day ``d``: what HSPF read against the forcing. ``get``: hspf-bmi's value by name, the day's mean;
        ``numbers``: each kind of operation's numbers, in hspf-bmi's order. Raises HspfWeather where one is out."""
        bad = []
        for (op, member), name in READ.items():
            if name is None or not numbers.get(op):
                continue
            kind, fed = KINDS[MEMBERS[member]], self.met.reads.get((op, member), {})
            read, want = get(name), self.expected(op, member, numbers[op], d)
            if kind.unit == "mm":
                read = read * DAY * 1000.0
            for n, r, w in zip(numbers[op], read, want):
                if not math.isfinite(r):
                    continue       # the operation doesn't read it (its section is off)
                if n not in fed:
                    # ATEMP and HTRCH make AIRTMP from the gage's
                    if member != "AIRTMP" or n not in self.met.reads.get((op, "GATMP"), {}):
                        bad.append(f"{op} {n} reads {MEMBERS[member]} ({member}) that met doesn't give it")
                    continue
                if abs(r - w) > max(kind.atol, RTOL * abs(w)):
                    bad.append(f"{op} {n} read {r:.6g} {kind.unit} of {MEMBERS[member]} ({member}) and the run's "
                               f"forcing gives {w:.6g}")
        if bad:
            day = self.start + dt.timedelta(days=d)
            raise HspfWeather(f"[hspf] {day}: " + "; ".join(bad[:6]) + (f"; and {len(bad) - 6} more" if len(bad) > 6
                              else "") + ". The usual cause is the entry's transformation: a total takes SAME on the "
                              "dataset's own step, DIV on a shorter one and SUM on a longer one; a temperature takes "
                              "SAME or AVER (docs/design/hspf-slot.md, choice 1)")


def stage(uci: Path, folder: Path) -> Path:
    """A copy of the UCI's folder at ``folder`` for the weather to go in, without the folders hspf-bmi made (runs,
    saved states) or the run's own; the copy's UCI. The marker says the copy is ours to replace."""
    from hspf_bmi.bmi import MARKER
    if folder.exists():
        if not (folder / MARKER).exists():
            raise FileExistsError(f"{folder} exists and Basin Ledger did not make it")
        shutil.rmtree(folder)
    own = folder.parent.resolve()

    def leave(here: str, names: list[str]) -> list[str]:
        return [n for n in names if (p := Path(here) / n).is_dir()
                and (p.resolve() == own or (p / MARKER).exists() or (p / "written.bin").is_file())]

    made = folder.with_name(folder.name + f".{os.getpid()}")   # whole, or not there
    shutil.copytree(uci.parent, made, ignore=leave)
    (made / MARKER).write_text(f"copied from {uci.parent}, its weather from the run's forcing\n")
    made.rename(folder)
    return folder / uci.name

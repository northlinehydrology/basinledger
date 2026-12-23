"""Dated land change on SWAT+'s HRUs: ``[land_change]`` (docs/design/dated-land-change.md).

An HRU's land use changes on a date: the base case's own land history, a campus built in phases, a buildout. The
study gives the schedule; Basin Ledger runs it, checks it and books it. It doesn't decide the land.

**The switch.** On the morning of a row's date, at SWAT+'s pause before the day, Basin Ledger sets the HRU's land use
through swatplus-bmi's ``land_surface__land-use_index``. swatplus-bmi runs SWAT+'s own ``lu_change`` action for it,
the code a scenario decision table would run that day (swatplus-bmi's design, The land use): the plants are rebuilt,
CN2 comes from cntable.lum's row for the new land use, and the water stays where it is. SWAT+ computes the whole day
on the new land use. Nothing goes into SWAT+'s tables but the curve number clones below.

**Calibrated curve numbers survive the change.** SWAT+ applies ``calibration.cal`` once, at start-up, and
``lu_change`` takes CN2 from cntable.lum again, so a ``cn2`` change would be lost at the change. So for each land use
an HRU changes to, Basin Ledger works out the ``cn2`` rows that would have applied to the HRU had it started on that
land use (its own number, its soil's group and texture, the land use's name; the project's own rows and the run's
``cn2`` parameters, in SWAT+'s order) and, where any do, points the change at a clone of the land use in the run's
copy: the same landuse.lum row under a new name, with a cntable.lum row of its own holding the table's curve numbers
with those changes made, in 4-byte reals as SWAT+ makes them (``chg_par``), and clamped to cal_parms.cal's range. So
SWAT+'s own ``cn2_init`` gives the HRU the calibrated CN2 of its new land use and calibration group. An HRU keeps its
starting land use and SWAT+'s own ``calibration.cal`` rows until its first change, so a run with no change dated is
the run without the schedule, byte for byte. Clones are made only where the changes differ from none, and shared by
every change with the same land use and the same rows. The ledger and the outputs name the real land use.

The other HRU parameters (``esco``, ``epco``, ``perco``, ``awc`` and the rest) stay as start-up made them: a changing
HRU is in its first land use's group [A] (Andrew, Dec 22, 2026).

**The ledger**, every day with a schedule:

- ``land:area`` (m2): SWAT+'s HRUs' areas, and ``land:area:<land_use>`` by each HRU's land use that day, paired to it;
  with ``groups``, ``land:area:group:<group>`` too;
- ``land:changed:m2``: the area of HRUs whose land use SWAT+ reports changed today, paired with ``land:scheduled:m2``,
  the area the schedule changes today;
- on a change day, for each HRU changed: ``land_change:<hru>:water_before`` and ``:water_after`` (m3: its soil water by
  layer and its snow, read before and after the set at the same pause), paired exactly; and the mass SWAT+'s
  ``plant_init`` drops and makes, read before and after the set, each summed over the plants as SWAT+ holds them: the
  old plants' whole mass, nitrogen and phosphorus, all of which leave SWAT+'s books (``land_change:<hru>:plants_kg``,
  ``:plants_n_kg``, ``:plants_p_kg``), the new plants' plant.ini start (``:plants_started_kg`` and its N and P), the
  surface residue before less after (``:residue_kg``, ``:residue_n_kg``, ``:residue_p_kg``; reset to the new
  community's ``rsdin``, so they can be negative), and the fresh residue in the soil layers before less after
  (``:soil_residue_kg`` and its N and P; reset to 0, so all of it).

An HRU whose land use moved when no row says so, or that didn't move when one does, stops the run on the day.

**A site's land** (``site:<name>`` rows; docs/design.md, A dated handover of a site's land). A row whose land use is
``site:<name>`` says the HRU's land goes to that SWMM site on the date. It sets nothing: the site's own ``from`` hands
the land over, through the study's ``hru_fr_update`` table, and the driver holds each HRU's drop to the footprint and
books the water. The row must name a site with a ``from``, on that date, for an HRU of its footprint, and once a site
is named every HRU of its footprint has its row. Before ``from`` a dated site's HRUs may change land use (graded, then
handed over); from then their land is split between SWAT+ and the site, and a change there is refused. An undated
site's HRUs (SWMM's from the first day, their share set at start-up) can't change land use.

The pieces: ``Settings`` and ``settings`` (the config's section), ``read_schedule``, ``Project`` (the SWAT+ files it
reads), ``plan`` (the start-up checks and the clones, written into the run's copy) and ``LandChange`` (the day).
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

LAND_USE = "land_surface__land-use_index"          # swatplus-bmi: an HRU's landuse.lum row, settable
AREA = "land_surface__area"                         # m2, swatplus-bmi 0.22.0
SOIL_WATER = "soil_water__depth"                    # m, the profile's water above the wilting point
LAYER_WATER = "soil_layer_water__depth"             # m, by layer (the hly grid)
SNOW = "snowpack__liquid-equivalent_depth"          # m
RESIDUE = "land_surface_residue__mass-per-area_density"        # kg m-2
# what a change drops, kg m-2, each summed over the HRU's plants as SWAT+ holds them at the read (swatplus-bmi's
# design, The land use): the account's name -> the variable
PLANTS = {"plants_kg": "land_vegetation__mass-per-area_density",
          "plants_n_kg": "land_vegetation_nitrogen__mass-per-area_density",
          "plants_p_kg": "land_vegetation_phosphorus__mass-per-area_density"}
RESIDUES = {"residue_kg": RESIDUE,
            "residue_n_kg": "land_surface_residue_nitrogen__mass-per-area_density",
            "residue_p_kg": "land_surface_residue_phosphorus__mass-per-area_density",
            "soil_residue_kg": "soil_residue__mass-per-area_density",
            "soil_residue_n_kg": "soil_residue_nitrogen__mass-per-area_density",
            "soil_residue_p_kg": "soil_residue_phosphorus__mass-per-area_density"}
MASS = {**PLANTS, **RESIDUES}
CLONE = "_c"                                        # a clone's name: <land use>_c<n>, <cntable row>_c<n>


class LandChangeWarning(UserWarning):
    """A dated change SWAT+ will run, but not quite as a study might expect."""


# ---------- the config ----------
@dataclass(frozen=True)
class Settings:
    schedule: tuple[Path, ...]
    groups: Path | None = None


def settings(where: str, base: Path, x) -> Settings:
    """``[land_change]``: ``schedule`` (a CSV, or a list: the base case's, then a scenario's), ``groups`` optional."""
    if not isinstance(x, dict):
        raise ValueError(f"{where}: [land_change] is a table: schedule, and groups (optional)")
    unknown = sorted(set(x) - {"schedule", "groups"})
    if unknown:
        raise ValueError(f"{where}: [land_change] unknown settings {unknown}")
    s = x.get("schedule")
    files = [s] if isinstance(s, str) else s
    if not files or not isinstance(files, list) or not all(isinstance(f, str) for f in files):
        raise ValueError(f"{where}: [land_change] schedule is a CSV (hru,date,land_use) or a list of them")
    g = x.get("groups")
    if g is not None and not isinstance(g, str):
        raise ValueError(f"{where}: [land_change] groups is a CSV (land_use,group)")
    return Settings(tuple(_abs(base, f) for f in files), _abs(base, g) if g else None)


def _abs(base: Path, p: str) -> Path:
    p = Path(p)
    return p if p.is_absolute() else (base / p).resolve()


# ---------- the schedule ----------
@dataclass(frozen=True)
class Row:
    hru: str
    date: dt.date
    land_use: str
    source: str           # file:line, for messages


def read_schedule(files) -> list[Row]:
    """Every row of the schedule files, in date order. Refused: a file without the columns hru, date and land_use; a
    date that isn't YYYY-MM-DD; two rows for one HRU on one date (in one file or across them). A ``site:<name>`` row
    is kept as it is: ``plan`` checks it against the site's ``from`` and footprint."""
    rows, seen, problems = [], {}, []
    for path in files:
        path = Path(path)
        with open(path, newline="") as f:
            r = csv.DictReader(f)
            if not r.fieldnames or {"hru", "date", "land_use"} - set(r.fieldnames):
                raise ValueError(f"{path}: a land change schedule has the columns hru, date and land_use")
            for i, x in enumerate(r, start=2):
                where = f"{path.name}:{i}"
                hru, date, lu = (x.get("hru") or "").strip(), (x.get("date") or "").strip(), \
                    (x.get("land_use") or "").strip()
                try:
                    d = dt.date.fromisoformat(date)
                except ValueError:
                    problems.append(f"{where}: date {date!r} isn't YYYY-MM-DD")
                    continue
                if not hru or not lu:
                    problems.append(f"{where}: a row gives hru, date and land_use")
                    continue
                if (hru, d) in seen:
                    problems.append(f"{where}: {hru} already changes on {d} ({seen[(hru, d)]})")
                    continue
                seen[(hru, d)] = where
                rows.append(Row(hru, d, lu, where))
    if problems:
        raise ValueError("[land_change] schedule:\n- " + "\n- ".join(problems))
    return sorted(rows, key=lambda r: (r.date, r.hru))


def read_groups(path: Path | None) -> dict[str, str]:
    """land_use -> group, from a CSV of land_use,group."""
    if path is None:
        return {}
    with open(path, newline="") as f:
        r = csv.DictReader(f)
        if not r.fieldnames or {"land_use", "group"} - set(r.fieldnames):
            raise ValueError(f"{path}: [land_change] groups has the columns land_use and group")
        out = {}
        for x in r:
            lu, g = x["land_use"].strip(), x["group"].strip()
            if lu in out and out[lu] != g:
                raise ValueError(f"{path}: land use {lu} is in groups {out[lu]} and {g}")
            out[lu] = g
    return out


# ---------- the SWAT+ project ----------
def _cio(project: Path, key: str) -> list[str]:
    for line in (project / "file.cio").read_text().splitlines():
        f = line.split()
        if f[:1] == [key]:
            return f[1:]
    return []


def _table(path: Path) -> tuple[list[str], list[list[str]]]:
    """A SWAT+ table: its header's words and its rows' words (a title line, then the header)."""
    lines = path.read_text().splitlines()
    return lines[1].lower().split(), [ln.split() for ln in lines[2:] if ln.split()]


@dataclass
class Project:
    """What [land_change] reads from a SWAT+ project (the run's copy)."""
    folder: Path
    lum_header: list[str]
    lum: list[list[str]]                  # landuse.lum's rows, in order: row i is land use index i + 1
    cn_header: list[str]
    cntable: dict[str, list[str]]         # cntable.lum's rows by name
    hru_ids: dict[str, int]               # HRU name -> its number (hru-data.hru's id)
    hru_lu: dict[str, str]                # HRU name -> its land use at start-up (lu_mgt)
    hru_soil: dict[str, str]
    hru_surf_stor: dict[str, str]
    soils: dict[str, tuple[str, str]]     # soil -> (hydrologic group, texture)
    autos: dict[str, int]                 # schedule -> its auto operations (management.sch numb_auto)
    ovn: set[str]                         # ovn_table.lum's names
    files: dict[str, str] = field(default_factory=dict)
    tables: dict[str, list[str]] = field(default_factory=dict)  # schedule -> its auto operations' decision tables
    acts: dict[str, int] = field(default_factory=dict)          # lum.dtl: decision table -> its actions

    def counters_fit(self, hru: str, mgt: str) -> bool:
        """Whether the decision table counters SWAT+ gives ``hru`` once, from its first schedule
        (hru_dtbl_actions_init), hold schedule ``mgt``'s auto operations: lu_change doesn't remake them
        (swatplus-bmi's design, item 35)."""
        new = self.tables.get(mgt, [])
        old = self.tables.get(self.col(self.hru_lu[hru], "mgt"), [])
        return len(old) >= len(new) and all(self.acts.get(o, 0) >= self.acts.get(n, 0) for o, n in zip(old, new))

    @property
    def names(self) -> list[str]:
        return [r[0] for r in self.lum]

    def col(self, lu: str, name: str) -> str:
        row = self.lum[self.names.index(lu)]
        return row[self.lum_header.index(name)]


def read_project(folder: str | Path) -> Project:
    folder = Path(folder)
    lum_files = _cio(folder, "lum")    # landuse.lum, management.sch, cntable.lum, cons_practice.lum, ovn_table.lum
    if len(lum_files) < 5 or lum_files[0] == "null":
        raise ValueError(f"{folder}: file.cio has no landuse.lum ([land_change] changes the land uses SWAT+ reads)")
    lum_header, lum = _table(folder / lum_files[0])
    cn_header, cn_rows = _table(folder / lum_files[2])
    hru_file = _cio(folder, "hru")[0]
    h_header, h_rows = _table(folder / hru_file)
    ix = {k: h_header.index(k) for k in ("id", "name", "soil", "lu_mgt", "surf_stor")}
    soil_file = _cio(folder, "soils")[0]
    soils = {}
    lines = (folder / soil_file).read_text().splitlines()
    k = 2
    while k < len(lines):
        w = lines[k].split()
        if not w:
            k += 1
            continue
        name, nly = w[0], int(w[1])
        # by position, as soil_db_read reads it (name, nly, hyd_grp, zmx, anion_excl, crk, texture): headers differ
        # in case and wording between projects, and a texture is its first word
        soils[name] = (w[2], w[6] if len(w) > 6 else "")
        k += 1 + nly
    autos, tables = {}, {}
    if lum_files[1] != "null" and (folder / lum_files[1]).exists():
        sch = (folder / lum_files[1]).read_text().splitlines()[2:]
        k = 0
        while k < len(sch):
            w = sch[k].split()
            if len(w) >= 3 and w[1].isdigit() and w[2].isdigit():
                nops, nauto = int(w[1]), int(w[2])
                autos[w[0]] = nauto
                tables[w[0]] = [sch[k + 1 + a].split()[0] for a in range(nauto) if k + 1 + a < len(sch)]
                k += 1 + nauto + nops
            else:
                k += 1
    acts = {}                           # lum.dtl: decision table -> its actions
    dtl = _cio(folder, "decision_table")
    if dtl and dtl[0] != "null" and (folder / dtl[0]).exists():
        for ln in (folder / dtl[0]).read_text().splitlines()[2:]:
            w = ln.split()
            if len(w) == 4 and all(x.isdigit() for x in w[1:]):
                acts[w[0]] = int(w[3])
    ovn = set()
    if lum_files[4] != "null" and (folder / lum_files[4]).exists():
        ovn = {r[0] for r in _table(folder / lum_files[4])[1]}
    return Project(folder, lum_header, lum, cn_header, {r[0]: r for r in cn_rows},
                   {r[ix["name"]]: int(r[ix["id"]]) for r in h_rows},
                   {r[ix["name"]]: r[ix["lu_mgt"]] for r in h_rows},
                   {r[ix["name"]]: r[ix["soil"]] for r in h_rows},
                   {r[ix["name"]]: r[ix["surf_stor"]] for r in h_rows},
                   soils, autos, ovn,
                   {"landuse": lum_files[0], "cntable": lum_files[2], "hru": hru_file}, tables, acts)


# ---------- the curve number's calibration ----------
@dataclass(frozen=True)
class CalRow:
    """A ``cn2`` row of calibration.cal, as SWAT+ reads it."""
    index: int                      # its place among the file's rows, from 0
    change: str
    value: np.float32
    conditions: tuple[tuple[str, str], ...]
    objects: frozenset[int]         # empty: every HRU
    dated: bool                     # a YEAR or DAY window


def _objects(nums: list[int]) -> frozenset[int]:
    """calibration.cal's object list: a negative number ends a range from the number before it
    (define_unit_elements)."""
    out: set[int] = set()
    for i, n in enumerate(nums):
        if n < 0:
            out.update(range(nums[i - 1], -n + 1))
        else:
            out.add(n)
    return frozenset(out)


def cn2_rows(project: Path) -> list[CalRow]:
    """The ``cn2`` rows of the calibration.cal SWAT+ reads (file.cio's chg line), in order; none without one."""
    chg = _cio(Path(project), "chg")
    if len(chg) < 2 or chg[1] == "null" or not (Path(project) / chg[1]).exists():
        return []
    lines = (Path(project) / chg[1]).read_text().splitlines()
    n = int(lines[1].split()[0])
    out, k = [], 3
    for i in range(n):
        w = lines[k].split()
        nconds = int(w[3])
        year1, year2, day1, day2, ntot = (int(x) for x in w[6:11])
        objs = [int(x) for x in w[11:11 + ntot]]
        conds = []
        for c in lines[k + 1:k + 1 + nconds]:
            f = c.split()
            conds.append((f[0], f[-1]))
        if w[0] == "cn2":
            out.append(CalRow(i, w[1], np.float32(w[2]), tuple(conds), _objects(objs),
                              any((year1, year2, day1, day2))))
        k += 1 + nconds
    return out


def cn2_range(project: Path) -> tuple[np.float32, np.float32]:
    """cal_parms.cal's absolute range for cn2, which ``chg_par`` clamps to."""
    chg = _cio(Path(project), "chg")
    for r in _table(Path(project) / chg[0])[1][1:] if chg and chg[0] != "null" else []:
        if r and r[0] == "cn2":
            return np.float32(r[2]), np.float32(r[3])
    raise ValueError(f"{project}: cal_parms.cal has no cn2 row, which SWAT+ needs to change a curve number")


def chg_par(v: np.float32, change: str, val: np.float32, lo: np.float32, hi: np.float32) -> np.float32:
    """SWAT+'s chg_par.f90 in 4-byte reals."""
    one, hundred = np.float32(1.0), np.float32(100.0)
    if change == "absval":
        x = val
    elif change == "abschg":
        x = np.float32(v + val)
    elif change == "pctchg":
        x = np.float32(np.float32(one + np.float32(val / hundred)) * v)
    elif change == "relchg":
        x = np.float32(np.float32(one + val) * v)
    else:
        raise ValueError(f"calibration.cal: cn2 change {change!r} isn't one SWAT+ makes")
    return np.float32(min(max(x, lo), hi))


CONDITIONS = ("hsg", "texture", "landuse")


def applies(row: CalRow, number: int, hsg: str, texture: str, land_use: str) -> bool:
    """Whether a cn2 row changes an HRU with this number, soil and land use (cal_conditions.f90)."""
    if row.objects and number not in row.objects:
        return False
    own = {"hsg": hsg, "texture": texture, "landuse": land_use}
    return all(own[var] == val for var, val in row.conditions)


def _f32(x: np.float32) -> str:
    """A 4-byte real written so a 4-byte read gives it back exactly."""
    return np.format_float_positional(np.float32(x), unique=True, trim="0")


# ---------- the plan: checks and clones ----------
@dataclass
class Plan:
    rows: list[Row]
    hrus: list[str]                   # the HRUs the schedule changes
    real: list[str]                   # land use index - 1 -> its real name (clones map back)
    target: dict[tuple[str, dt.date], int]   # (hru, date) -> the land use index to set
    start_lu: dict[str, int]          # every HRU's land use index at start-up
    clones: list[dict]                # name, land_use, cntable, cntable_row, cn2 rows, curve numbers
    groups: dict[str, str]
    site_rows: list[Row] = field(default_factory=list)   # site:<name> rows: the land handed over, set by nothing here

    def expected(self, names: list[str], date: dt.date) -> np.ndarray:
        """Each HRU's land use index (in ``names``' order) on ``date``, its rows dated then included."""
        lu = dict(self.start_lu)
        for r in self.rows:
            if r.date <= date:
                lu[r.hru] = self.target[(r.hru, r.date)]
        return np.array([lu[h] for h in names], float)


def plan(swat_dir: Path, s: Settings, other: dict | None = None,
         sites: dict[str, tuple[dt.date | None, dict[str, float]]] | None = None) -> Plan:
    """Read and check the schedule against the run's copy of the SWAT+ project, and write the curve number clones into
    it (landuse.lum and cntable.lum, rows added after the project's own). ``other``: what other parts of the config
    read land use at start-up, by HRU: {why: set of HRUs}; a changing HRU in any is refused. ``sites``: each SWMM
    site's ``from`` (None: the run's first day) and footprint (HRU -> m2), for ``site:<name>`` rows and the land uses
    of a dated site's HRUs before it. Raises ValueError listing every problem; a warning for a change into a scheduled
    land use partway through a year."""
    swat_dir = Path(swat_dir)
    p = read_project(swat_dir)
    every = read_schedule(s.schedule)
    rows = [r for r in every if not r.land_use.startswith("site:")]
    site_rows = [r for r in every if r.land_use.startswith("site:")]
    groups = read_groups(s.groups)
    names = p.names
    problems = _site_problems(site_rows, rows, sites or {})
    for r in site_rows:
        if r.hru not in p.hru_ids:
            problems.append(f"{r.source}: SWAT+ has no HRU {r.hru}")
    for r in rows:
        if r.hru not in p.hru_ids:
            problems.append(f"{r.source}: SWAT+ has no HRU {r.hru}")
        if r.land_use not in names:
            problems.append(f"{r.source}: landuse.lum has no land use {r.land_use}")
    if problems:
        raise ValueError("[land_change]:\n- " + "\n- ".join(problems))
    hrus = sorted({r.hru for r in rows}, key=lambda h: p.hru_ids[h])
    unknown = sorted(set(groups) - set(names))
    if unknown:
        problems.append(f"groups: landuse.lum has no land uses {unknown}")
    started = {p.col(lu, "mgt") for lu in p.hru_lu.values()}   # the schedules some HRU starts with
    for h in hrus:
        if p.hru_surf_stor[h] != "null":
            problems.append(f"HRU {h} has surface storage ({p.hru_surf_stor[h]}: a wetland or paddy), which is the "
                            "HRU's and stays through a land use change")
        for why, on in (other or {}).items():
            if h in on:
                problems.append(f"HRU {h} changes land use, and {why} reads its land use at start-up")
    for h in hrus:
        prev = p.hru_lu[h]
        for r in (r for r in rows if r.hru == h):
            new = r.land_use
            if new == prev:
                problems.append(f"{r.source}: {h} is already {new} on {r.date}")
                continue
            if p.col(prev, "urban") != "null" and p.col(new, "urban") == "null":
                problems.append(f"{r.source}: {h} from urban {prev} to {new}, which isn't urban: SWAT+'s lu_change "
                                "keeps the urban washoff (urb_lu isn't reset)")
            ovn = p.col(new, "ov_mann")
            if ovn != "null" and p.ovn and ovn not in p.ovn:
                problems.append(f"{r.source}: {new}'s ov_mann {ovn} isn't in ovn_table.lum, so lu_change would keep "
                                f"{prev}'s Manning's n without saying so")
            for col, what in (("tile", "tile drains"), ("sep", "septic")):
                if col in p.lum_header and p.col(prev, col) != p.col(new, col):
                    problems.append(f"{r.source}: {h} from {prev} to {new} changes its {what} "
                                    f"({p.col(prev, col)} to {p.col(new, col)}), which lu_change doesn't install "
                                    "or remove")
            mgt = p.col(new, "mgt")
            if mgt != "null" and p.autos.get(mgt, 0) > 0 and mgt not in started:
                problems.append(f"{r.source}: {new}'s schedule {mgt} has auto operations and no HRU starts with it, "
                                "which stock SWAT+ can't run (swatplus-bmi's design, item 30); give an HRU that "
                                "schedule from the start")
            elif mgt != "null" and p.autos.get(mgt, 0) > 0 and not p.counters_fit(h, mgt):
                problems.append(f"{r.source}: {h} starts on {p.col(p.hru_lu[h], 'mgt')}, whose auto operations "
                                f"differ from {new}'s schedule {mgt}: stock SWAT+ sizes an HRU's decision table "
                                "counters once, from its first schedule, and lu_change doesn't remake them "
                                "(swatplus-bmi's design, item 35)")
            if mgt != "null" and (r.date.month, r.date.day) != (1, 1):
                warnings.warn(f"{r.source}: {h} changes to {new}, whose schedule {mgt} restarts at its first "
                              "operation on or after the run's first day of the year: that year's earlier operations "
                              "are skipped", LandChangeWarning, stacklevel=3)
            prev = new
    # the curve numbers: the cn2 rows each changing HRU would take on each land use it changes to
    cal = cn2_rows(swat_dir)
    lo = hi = None
    if cal:
        lo, hi = cn2_range(swat_dir)
    for c in cal:
        bad = [v for v, _ in c.conditions if v not in CONDITIONS]
        touches = [h for h in hrus if not c.objects or p.hru_ids[h] in c.objects]
        if touches and (bad or c.dated):
            why = f"conditions {bad}" if bad else "a YEAR or DAY window"
            problems.append(f"calibration.cal row {c.index + 1} (cn2 {c.change}) has {why} and changes HRUs the "
                            f"schedule changes ({touches[:3]}): a clone of its curve number can't carry it")
    if problems:
        raise ValueError("[land_change]:\n- " + "\n- ".join(problems))
    base = len(names)
    real = list(names)
    clones: list[dict] = []
    by_key: dict[tuple, int] = {}
    target: dict[tuple[str, dt.date], int] = {}
    for r in rows:
        hsg, tex = p.soils.get(p.hru_soil[r.hru], ("", ""))
        on = tuple(c for c in cal if applies(c, p.hru_ids[r.hru], hsg, tex, r.land_use))
        if not on:
            target[(r.hru, r.date)] = names.index(r.land_use) + 1
            continue
        key = (r.land_use, tuple(c.index for c in on))
        if key not in by_key:
            cn_name = p.col(r.land_use, "cn2")
            if cn_name not in p.cntable:
                raise ValueError(f"[land_change]: {r.land_use}'s curve number row {cn_name} isn't in cntable.lum")
            row = p.cntable[cn_name]
            cols = [p.cn_header.index(f"cn_{x}") for x in "abcd"]
            cns = []
            for i in cols:
                v = np.float32(row[i])
                for c in on:
                    v = chg_par(v, c.change, c.value, lo, hi)
                cns.append(v)
            n = len(clones) + 1
            clones.append({"name": f"{r.land_use}{CLONE}{n}", "land_use": r.land_use,
                           "cntable": f"{cn_name}{CLONE}{n}", "cntable_row": cn_name,
                           "cn2_rows": [c.index + 1 for c in on], "cn": [float(v) for v in cns],
                           "_cn": cns})
            by_key[key] = len(clones) - 1
            real.append(r.land_use)
        target[(r.hru, r.date)] = base + by_key[key] + 1
    for c in clones:
        _name_fits(c["name"])
        _name_fits(c["cntable"])
    if clones:
        _write_clones(p, clones)
    plan_ = Plan(rows, hrus, real, target, {h: names.index(lu) + 1 for h, lu in p.hru_lu.items()},
                 [{k: v for k, v in c.items() if not k.startswith("_")} for c in clones], groups, site_rows)
    return plan_


def _site_problems(site_rows: list[Row], rows: list[Row],
                   sites: dict[str, tuple[dt.date | None, dict[str, float]]]) -> list[str]:
    """``site:<name>`` rows against the sites, and land use rows on a dated site's HRUs against its ``from``. A site row
    hands nothing over: the site's own ``from`` does (the study's ``hru_fr_update`` table, held to the footprint by the
    driver). So the row must name a site with a ``from``, on that date, for an HRU of its footprint, and once a site is
    named every HRU of its footprint has its row. A land use row on a dated site's HRU is before ``from``: from then
    the HRU's land is split between SWAT+ and the site, and a change there isn't built."""
    problems = []
    named = {}
    for r in site_rows:
        name = r.land_use[len("site:"):]
        if name not in sites:
            problems.append(f"{r.source}: there is no [[sites]] {name!r}")
            continue
        start, land = sites[name]
        named.setdefault(name, set()).add(r.hru)
        if start is None:
            problems.append(f"{r.source}: site {name} has no from date, so its land is SWMM's from the run's first "
                            "day: a site: row is for a site whose land is handed over on a date")
        elif r.date != start:
            problems.append(f"{r.source}: {r.hru} is handed to site {name} on {r.date}, and the site's from is "
                            f"{start}: they must agree")
        if r.hru not in land:
            problems.append(f"{r.source}: {r.hru} isn't in site {name}'s footprint")
    for name, hrus in named.items():
        missing = sorted(set(sites[name][1]) - hrus)
        if missing:
            problems.append(f"site {name}: the schedule hands {sorted(hrus)} over, and its footprint has "
                            f"{missing} too: give every HRU of the footprint its site: row")
    for r in rows:
        for name, (start, land) in sites.items():
            if start is not None and r.hru in land and r.date >= start:
                problems.append(f"{r.source}: {r.hru} changes to {r.land_use} on {r.date}, on or after site "
                                f"{name}'s from ({start}): from then its land is split between SWAT+ and the site, "
                                "and a land use change there isn't built")
    return problems


def _name_fits(name: str):
    # SWAT+ holds a land use's name in 40 characters, and a decision table's file_pointer (which lu_change copies to
    # the HRU's land_use_mgt_c, printed in lu_change_out.txt) in 25
    if len(name) > 25:
        raise ValueError(f"[land_change]: a curve number clone's name {name!r} is over the 25 characters SWAT+'s "
                         "lu_change keeps; shorten the land use's name")


def _write_clones(p: Project, clones: list[dict]):
    """The clones' rows, added to the run's copy of landuse.lum and cntable.lum."""
    lum_path = p.folder / p.files["landuse"]
    cn_path = p.folder / p.files["cntable"]
    names = p.names
    lum_lines = lum_path.read_text().rstrip("\n").splitlines()
    cn_lines = cn_path.read_text().rstrip("\n").splitlines()
    i_cn = p.lum_header.index("cn2")
    cols = [p.cn_header.index(f"cn_{x}") for x in "abcd"]
    for c in clones:
        row = list(p.lum[names.index(c["land_use"])])
        row[0], row[i_cn] = c["name"], c["cntable"]
        lum_lines.append("  ".join(f"{w:<16}" for w in row).rstrip())
        cn = list(p.cntable[c["cntable_row"]])
        cn[0] = c["cntable"]
        for i, v in zip(cols, c["_cn"]):
            cn[i] = _f32(v)
        cn_lines.append("  ".join(f"{w:<16}" for w in cn).rstrip())
    lum_path.write_text("\n".join(lum_lines) + "\n")
    cn_path.write_text("\n".join(cn_lines) + "\n")


# ---------- the day ----------
class LandChange:
    """The schedule run at SWAT+'s pause each day, and its ledger."""

    def __init__(self, sw, pl: Plan, start: dt.date, days: int, L, restart_day: int = 0, warm_own: bool = False,
                 saved: dict | None = None):
        self.sw, self.plan, self.start = sw, pl, start
        if not sw.has(LAND_USE):
            raise ValueError(f"[land_change] sets each HRU's land use through swatplus-bmi's {LAND_USE}, which the "
                             "installed swatplus-bmi doesn't offer (swatplus-bmi with the land use input, 0.26.0 or later)")
        missing = [v for v in (AREA, SOIL_WATER, LAYER_WATER, SNOW, *MASS.values()) if not sw.has(v)]
        if missing:
            raise ValueError(f"[land_change]: the installed swatplus-bmi offers no {missing}, which the ledger reads")
        self.names = sw.names(LAND_USE)
        self.index = {h: self.names.index(h) for h in pl.hrus}
        end = start + dt.timedelta(days=days)
        problems = [f"{r.source}: {r.date} is outside the run, after its first day {start} and before {end}"
                    for r in pl.rows if not start < r.date < end]
        if problems:
            raise ValueError("[land_change]:\n- " + "\n- ".join(problems))
        first = start + dt.timedelta(days=restart_day)
        if warm_own:
            early = [r for r in pl.rows if r.date < first]
            if early:
                raise ValueError(f"[land_change]: a warm start with this run's parameters from {first}, and the "
                                 f"schedule changes {early[0].hru} on {early[0].date}, before it: a changed HRU keeps "
                                 "the saving run's values (its curve number among them), not this run's")
        if saved is not None and saved.get("clones") != [c["name"] for c in pl.clones]:
            raise ValueError(f"[land_change]: the saved state's curve number clones {saved.get('clones')} aren't "
                             f"this run's {[c['name'] for c in pl.clones]}: a restart runs the same schedule and "
                             "calibration rows")
        self.by_date: dict[dt.date, list[Row]] = {}
        for r in pl.rows:
            self.by_date.setdefault(r.date, []).append(r)
        self.lus = sorted({pl.real[int(i) - 1] for i in pl.start_lu.values()} | {r.land_use for r in pl.rows})
        self.groups = sorted({pl.groups[lu] for lu in self.lus if lu in pl.groups})
        self.prev = pl.expected(self.names, first - dt.timedelta(days=1))
        L.pair("land:area", [f"land:area:{lu}" for lu in self.lus])
        if self.groups:
            L.pair("land:area", [f"land:area:group:{g}" for g in self.groups])
        L.pair("land:changed:m2", "land:scheduled:m2")
        for h in pl.hrus:
            L.pair(f"land_change:{h}:water_before", f"land_change:{h}:water_after", rtol=0.0)

    def state(self) -> dict:
        return {"clones": [c["name"] for c in self.plan.clones]}

    def _water(self, i: int, area: float, layers: np.ndarray, hly: list[str]) -> float:
        """The HRU's soil water by layer and its snow, m3."""
        h = self.names[i]
        lay = float(sum(v for v, n in zip(layers, hly) if n == h or n.startswith(h + ":")))
        return (lay + float(self.sw.get(SNOW)[i])) * area

    def day(self, L, date: dt.date):
        """At the pause before ``date``: SWAT+'s land uses held to the schedule up to yesterday, today's rows set, and
        the day's books."""
        now = self.sw.get(LAND_USE)
        area = self.sw.get(AREA)
        if not np.array_equal(now, self.prev):
            moved = [f"{self.names[i]} ({self._name(self.prev[i])} to {self._name(now[i])})"
                     for i in np.flatnonzero(now != self.prev)][:5]
            raise ValueError(f"[land_change] {date}: SWAT+'s land use moved with no row in the schedule: "
                             f"{', '.join(moved)} (a study's own decision table, or a schedule out of step)")
        rows = self.by_date.get(date, [])
        scheduled = 0.0
        if rows:
            hly = self.sw.names(LAYER_WATER)
            layers0 = self.sw.get(LAYER_WATER).copy()
            snow0 = self.sw.get(SNOW).copy()
            mass0 = {k: self.sw.get(v).copy() for k, v in MASS.items()}
            idx = np.array([self.index[r.hru] for r in rows])
            vals = np.array([self.plan.target[(r.hru, r.date)] for r in rows], float)
            self.sw.set_at(LAND_USE, idx, vals)
            layers1, snow1 = self.sw.get(LAYER_WATER), self.sw.get(SNOW)
            mass1 = {k: self.sw.get(v) for k, v in MASS.items()}
            for r, i in zip(rows, idx):
                a = float(area[i])
                own = [k for k, n in enumerate(hly) if n == r.hru or n.startswith(r.hru + ":")]
                before = (float(layers0[own].sum()) + float(snow0[i])) * a
                after = (float(layers1[own].sum()) + float(snow1[i])) * a
                L.enter(f"land_change:{r.hru}:water_before", before)
                L.enter(f"land_change:{r.hru}:water_after", after)
                for k in PLANTS:          # all of the old plants go; the new start from plant.ini
                    L.enter(f"land_change:{r.hru}:{k}", float(mass0[k][i]) * a)
                    L.enter(f"land_change:{r.hru}:{k.replace('plants', 'plants_started')}", float(mass1[k][i]) * a)
                for k in RESIDUES:        # the surface residue reset to rsdin, the soil layers' to 0
                    L.enter(f"land_change:{r.hru}:{k}", (float(mass0[k][i]) - float(mass1[k][i])) * a)
                scheduled += a
            now = self.sw.get(LAND_USE)
            exp = self.prev.copy()
            exp[idx] = vals
            if not np.array_equal(now, exp):
                bad = [self.names[i] for i in np.flatnonzero(now != exp)][:5]
                raise ValueError(f"[land_change] {date}: SWAT+'s land use isn't the schedule's after the set: {bad}")
        changed = float(area[now != self.prev].sum())
        L.enter("land:changed:m2", changed)
        L.enter("land:scheduled:m2", scheduled)
        L.enter("land:area", float(area.sum()))
        by = {}
        for i, v in enumerate(now):
            lu = self._name(v)
            by[lu] = by.get(lu, 0.0) + float(area[i])
        for lu in self.lus:
            L.enter(f"land:area:{lu}", by.pop(lu, 0.0))
        if by:
            raise ValueError(f"[land_change] {date}: HRUs on land uses neither their start nor the schedule gives: "
                             f"{sorted(by)}")
        for g in self.groups:
            L.enter(f"land:area:group:{g}", sum(L.today(f"land:area:{lu}") for lu in self.lus
                                                if self.plan.groups.get(lu) == g))
        self.prev = now.copy()

    def _name(self, v) -> str:
        i = int(v) - 1
        return self.plan.real[i] if 0 <= i < len(self.plan.real) else f"row {int(v)}"


def write_record(folder: Path, pl: Plan):
    """``land_change.json`` in the run's folder: the schedule's rows and each clone (its real land use, the
    calibration.cal rows it carries and its curve numbers A to D)."""
    (Path(folder) / "land_change.json").write_text(json.dumps({
        "rows": [{"hru": r.hru, "date": r.date.isoformat(), "land_use": r.land_use,
                  "index": pl.target[(r.hru, r.date)]} for r in pl.rows],
        "site_rows": [{"hru": r.hru, "date": r.date.isoformat(), "land_use": r.land_use} for r in pl.site_rows],
        "clones": pl.clones}, indent=1))

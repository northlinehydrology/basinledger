"""Calibration: parameters, observations, the forward model, statistics, and the calibration record.

Built:
- the record and its status (no record, or a status other than "calibrated", means a screening run);
- parameters and observations as tables (CSV);
- simulated values at observations, from a run's series: channel flow and its log by day, heads at named cells,
  base flow (groundwater discharge to the streams) by month, and SWAT+'s ET by calendar year;
- statistics: NSE, KGE, percent bias, a low-flow NSE (on log flows), mean error and RMSE;
- base flow separated from a gage's record (Eckhardt's filter, by month), the observed side of base flow;
- the forward model: run an example and write simulated values at every observation, for PEST++ to read;
- applying a parameter set to a run's copy of the models' files before they start (``apply_parameters``): SWAT+
  through its own ``calibration.cal`` (swatplus-bmi 0.9.0, which refuses changes SWAT+ 62.0.1 wouldn't make as
  asked), MODFLOW 6 as multipliers on package values, everywhere, by layer, by zone or by pilot point (flopy);
- the example's own parameter set, applied on every run (``[calibration] parameters``), with the forward model's
  values in place of any it names;
- PEST++ IES files (``write_pest_files``): the control file, a template for the parameter table and an instruction
  file for the simulated values; the forward model as the model command (``python -m basinledger forward``);
- weights balanced by family (``balance_weights``, ``balanced``), so each family of observations (flow, base flow,
  heads, ET) makes a set share of the objective at the start.

Not built yet (docs/design.md, Calibration):
- water users' parameters (set from the applicant's data in each user's config, not calibrated);
- fetching USGS groundwater levels, matched to MODFLOW 6 cells.

Tables:

    parameters.csv    name, model, target, value, lower, upper, transform
                      model: swatplus | modflow6 | user; transform: none | log; target: what the value changes
                      swatplus: <calibration.cal name>:<change>[:objects=1,2,...][:layers=1-2][:<condition>=<value>]
                        change absval | abschg | pctchg | relchg; conditions hsg, texture, landuse (HRUs only);
                        e.g. cn2:pctchg, awc:absval:layers=1-2, cn2:pctchg:hsg=D
                      modflow6: <package>.<value>:<where>, the value multiplied by the parameter's value
                        a griddata array (npf.k, npf.k22, npf.k33, sto.sy, sto.ss) or a column of a list package (riv.cond,
                        drn.cond, ghb.cond, sfr.rhk, sfr.man); where all | layer=<n> (0-based) | zone=<id>
                        (``[calibration] zones``: a CSV of cells, layer, row, col or layer, icell2d, and zone)
                        | pp=<set>: a griddata array by pilot point, the parameter one point of the set
    pilot_points.csv  name, set, layer, x, y (``[calibration] pilot_points``): each pilot point parameter's
                      location (the grid's world coordinates, its length units). A set's points' values are
                      interpolated over each layer they're on by ordinary kriging (an exponential variogram of
                      ``range``, with ``nugget``), in log10 where the set's parameters are log-transformed, and
                      multiply the array there; a layer without points of the set is unchanged.
    observations.csv  name, kind, object, date, value, weight, source
                      kind and the date it takes:
                        flow       m3 s-1, a day (YYYY-MM-DD); object = channel or hydrofabric id
                        log_flow   ln(m3 s-1), a day; the log of flow at a channel, floored at LOG_FLOW_FLOOR, so
                                   low flows count
                        head       m, a day; object = a named head output
                        base_flow  m3 s-1, a month (YYYY-MM), the month's mean; object = a channel, or ``all``
                                   (groundwater discharge to every coupled stream; base_flow_series)
                        et         mm, a calendar year (YYYY), the year's total; object = ``basin`` (SWAT+'s ET over
                                   its land and lakes; swatplus_et)
                      source: e.g. "USGS 04119055 dv"
"""

from __future__ import annotations

import csv
import tomllib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

STATUSES = ("calibrated", "screening")
SCREENING = "screening"


def model_statuses(record: Path | None, models: list[str]) -> dict[str, str]:
    """Each model's status from an example's record.

    A record gives either one status for the example (top-level ``status``, ``[calibration]``, ``[validation]``)
    or one per model (``[models.<name>]`` with the same keys), e.g. streamflow from NextGen calibrated and MODFLOW 6
    a screening model. A model the record doesn't name is screening. A calibrated model needs its calibration and
    validation statistics.
    """
    if record is None:
        return {m: SCREENING for m in models}
    with open(record, "rb") as f:
        rec = tomllib.load(f)
    per = rec.get("models")
    out = {}
    for m in models:
        entry = per.get(m) if per is not None else rec
        status = (entry or {}).get("status", SCREENING)
        if status not in STATUSES:
            raise ValueError(f"{record}: status must be one of {STATUSES}, not {status!r}")
        if status == "calibrated":
            missing = [k for k in ("calibration", "validation") if k not in entry]
            if missing:
                raise ValueError(f"{record}: a calibrated record needs its {' and '.join(missing)} statistics")
        out[m] = status
    return out


def record_targets(record: Path | None) -> dict[str, str]:
    """What each model in a record was calibrated to (its ``target``), e.g. streamflow at a gage."""
    if record is None:
        return {}
    with open(record, "rb") as f:
        rec = tomllib.load(f)
    return {m: e["target"] for m, e in (rec.get("models") or {}).items() if "target" in e}


def record_status(record: Path | None, models: list[str] | None = None) -> str:
    """'calibrated' only if every model the example runs is calibrated; otherwise a screening run."""
    st = model_statuses(record, models or ["all"])
    return "calibrated" if all(v == "calibrated" for v in st.values()) else SCREENING


@dataclass
class Parameter:
    name: str
    model: str
    target: str
    value: float
    lower: float
    upper: float
    transform: str = "none"

    def __post_init__(self):
        if self.model not in ("swatplus", "modflow6", "user"):
            raise ValueError(f"parameter {self.name}: model must be swatplus, modflow6 or user")
        if not self.lower <= self.value <= self.upper:
            raise ValueError(f"parameter {self.name}: {self.value} outside [{self.lower}, {self.upper}]")


# kind -> (the series it reads, the date's length: a day, a month or a year, and how the days are combined)
KINDS = {"flow": ("flow", 10, None), "log_flow": ("flow", 10, None), "head": ("head", 10, None),
         "base_flow": ("baseflow", 7, "mean"), "et": ("et", 4, "sum")}
LOG_FLOW_FLOOR = 1e-3  # m3 s-1: a day below it counts as it [A]; no flow has no log


@dataclass
class Observation:
    name: str
    kind: str       # one of KINDS (module docstring)
    object: str     # channel (or hydrofabric id) for flow; named head output for head; channel or all; basin
    date: str
    value: float
    weight: float = 1.0
    source: str = ""


def read_parameters(path: Path) -> list[Parameter]:
    with open(path, newline="") as f:
        return [Parameter(r["name"], r["model"], r["target"], float(r["value"]), float(r["lower"]),
                          float(r["upper"]), r.get("transform") or "none") for r in csv.DictReader(f)]


def read_observations(path: Path) -> list[Observation]:
    with open(path, newline="") as f:
        obs = [Observation(r["name"], r["kind"], r["object"], r["date"], float(r["value"]),
                           float(r.get("weight") or 1.0), r.get("source", "")) for r in csv.DictReader(f)]
    for o in obs:
        check_observation(o)
    return obs


def check_observation(o: Observation):
    """A known kind, with a date of the length the kind takes (a day, a month or a year)."""
    if o.kind not in KINDS:
        raise ValueError(f"observation {o.name}: kind must be one of {', '.join(KINDS)}, not {o.kind!r}")
    n = KINDS[o.kind][1]
    form = {10: "YYYY-MM-DD", 7: "YYYY-MM", 4: "YYYY"}[n]
    if len(o.date) != n or not o.date.replace("-", "").isdigit() or o.date.count("-") != {10: 2, 7: 1, 4: 0}[n]:
        raise ValueError(f"observation {o.name}: a {o.kind} observation's date is {form}, not {o.date!r}")


def merged(base: list[Parameter], over: list[Parameter]) -> list[Parameter]:
    """``base`` with ``over``'s values in place of any it names, and ``over``'s others after."""
    names = {p.name for p in over}
    return [p for p in base if p.name not in names] + list(over)


def apply_parameters(model: str, folder: Path, params: list[Parameter], zones: Path | None = None,
                     gwf: str = "gwf", pilot_points: dict | None = None):
    """Write a parameter set into a run's copy of one model's inputs, before it starts (the driver's ``prepare``
    hook): ``swatplus`` into the run's ``calibration.cal``, ``modflow6`` into the packages of model ``gwf``.
    Water users' parameters aren't built."""
    mine = [p for p in params if p.model == model]
    if not mine:
        return
    if model == "swatplus":
        from swatplus_bmi.calibration import write_changes
        write_changes(folder, [swatplus_change(p) for p in mine])
    elif model == "modflow6":
        apply_modflow6(Path(folder), mine, zones, gwf, pilot_points)
    else:
        raise NotImplementedError(f"{model} parameters: set them in the user's config (from the applicant's data); "
                                  "calibrating them isn't built")


def swatplus_change(p: Parameter):
    """A SWAT+ parameter's ``target`` (module docstring) as a calibration.cal row."""
    from swatplus_bmi.calibration import CONDITIONS, Change
    name, *rest = p.target.split(":")
    if not rest or "=" in rest[0]:
        raise ValueError(f"parameter {p.name}: a SWAT+ target is <name>:<change>[:...], not {p.target!r}")
    change, objects, layers, conditions = rest[0], (), (0, 0), []
    for part in rest[1:]:
        key, _, val = part.partition("=")
        if key == "objects":
            objects = tuple(int(i) for i in val.split(","))
        elif key == "layers":
            first, _, last = val.partition("-")
            layers = (int(first), int(last or first))
        elif key in CONDITIONS:
            conditions.append((key, val))
        else:
            raise ValueError(f"parameter {p.name}: {key!r} in {p.target!r}; a SWAT+ target takes objects, layers "
                             f"and the conditions {CONDITIONS}")
    return Change(name, p.value, change, objects, layers, tuple(conditions))


MF6_ARRAYS = {"npf": ("k", "k22", "k33"), "sto": ("sy", "ss")}
MF6_COLUMNS = {"riv": ("cond",), "drn": ("cond",), "ghb": ("cond",), "sfr": ("rhk", "man")}


def read_zones(path: Path, shape: tuple[int, ...]) -> np.ndarray:
    """A zone per cell (-1 where none is given), in the grid's user shape: (nlay, nrow, ncol) or (nlay, ncpl)."""
    z = np.full(shape, -1, dtype=int)
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            cols = ("layer", "row", "col") if len(shape) == 3 else ("layer", "icell2d")
            if any(not (r.get(c) or "").strip() for c in cols):
                raise ValueError(f"{path}: a zone row gives {', '.join(cols)} and zone on this grid")
            z[tuple(int(r[c]) for c in cols)] = int(r["zone"])
    return z


def read_pilot_points(path: Path) -> dict[str, tuple[str, int, float, float]]:
    """Each pilot point: name -> (set, layer, x, y)."""
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    out = {}
    for r in rows:
        if r["name"] in out:
            raise ValueError(f"{path}: pilot point {r['name']!r} is given twice")
        out[r["name"]] = (r["set"], int(r["layer"]), float(r["x"]), float(r["y"]))
    return out


def kriging_weights(px: np.ndarray, py: np.ndarray, x: np.ndarray, y: np.ndarray, range_: float,
                    nugget: float = 0.0) -> np.ndarray:
    """Ordinary kriging weights (len(x), n points) with an exponential covariance, sill 1: C(h) = (1 - nugget)
    exp(-3h / range_), plus the nugget at h = 0. Each row adds to 1; at a point the weights pick it."""
    if range_ <= 0 or not 0 <= nugget < 1:
        raise ValueError("pilot points: range must be above 0 and nugget in [0, 1)")
    n = len(px)
    d = np.hypot(px[:, None] - px[None, :], py[:, None] - py[None, :])
    k = (1.0 - nugget) * np.exp(-3.0 * d / range_) + nugget * np.eye(n)
    a = np.ones((n + 1, n + 1))
    a[:n, :n], a[n, n] = k, 0.0
    h = np.hypot(x[:, None] - px[None, :], y[:, None] - py[None, :])
    b = np.ones((len(x), n + 1))
    b[:, :n] = (1.0 - nugget) * np.exp(-3.0 * h / range_) + nugget * (h == 0.0)
    return np.linalg.solve(a, b.T).T[:, :n]


def _pilot_point_fields(params: list[Parameter], pilot_points: dict | None, shape: tuple[int, ...], grid):
    """Each array the pilot point parameters change (``<package>.<value>``, by set): its multiplier field."""
    pp = [p for p in params if p.target.partition(":")[2].startswith("pp=")]
    if not pp:
        return {}
    if not pilot_points or not pilot_points.get("file"):
        raise ValueError(f"parameter {pp[0].name}: pp=<set> needs [calibration] pilot_points")
    points = read_pilot_points(Path(pilot_points["file"]))
    range_, nugget = float(pilot_points["range"]), float(pilot_points.get("nugget", 0.0))
    groups: dict[tuple[str, str], list[Parameter]] = {}
    for p in pp:
        what, _, where = p.target.partition(":")
        sset = where[3:]
        if p.name not in points:
            raise ValueError(f"parameter {p.name}: not a pilot point in {pilot_points['file']}")
        if points[p.name][0] != sset:
            raise ValueError(f"parameter {p.name}: its target names set {sset!r}, the pilot points {points[p.name][0]!r}")
        groups.setdefault((what, sset), []).append(p)
    xc = np.asarray(grid.xcellcenters, float).reshape(-1)
    yc = np.asarray(grid.ycellcenters, float).reshape(-1)
    fields = {}
    for (what, sset), ps in groups.items():
        logs = {p.transform == "log" for p in ps}
        if len(logs) != 1:
            raise ValueError(f"pilot point set {sset!r}: its parameters are all log-transformed or none")
        log = logs.pop()
        field = np.ones(shape)
        for layer in sorted({points[p.name][1] for p in ps}):
            if not 0 <= layer < shape[0]:
                raise ValueError(f"pilot point set {sset!r}: layer {layer} isn't in the grid's {shape[0]} (from 0)")
            on = [p for p in ps if points[p.name][1] == layer]
            px = np.array([points[p.name][2] for p in on])
            py = np.array([points[p.name][3] for p in on])
            v = np.array([p.value for p in on])
            if log and (v <= 0).any():
                raise ValueError(f"pilot point set {sset!r}: a log-transformed value must be above 0")
            w = kriging_weights(px, py, xc, yc, range_, nugget)
            f = 10.0 ** (w @ np.log10(v)) if log else w @ v
            field[layer] = f.reshape(shape[1:])
        fields.setdefault(what, []).append(field)
    return {what: np.prod(fs, axis=0) for what, fs in fields.items()}


def apply_modflow6(folder: Path, params: list[Parameter], zones: Path | None, gwf: str,
                   pilot_points: dict | None = None):
    """Each parameter's value multiplies a package value (module docstring) where its target says; pilot point
    parameters multiply an array by their kriged field. Only the packages changed are written again, at full
    precision."""
    import flopy

    sim = flopy.mf6.MFSimulation.load(sim_ws=str(folder), verbosity_level=0)
    sim.simulation_data.float_precision, sim.simulation_data.float_characters = 17, 26
    m = sim.get_model(gwf)
    shape = tuple(int(n) for n in m.modelgrid.shape)
    zone = read_zones(zones, shape) if zones else None
    changed = {}
    for what, field in _pilot_point_fields(params, pilot_points, shape, m.modelgrid).items():
        pkg_name, _, value = what.partition(".")
        pkg = m.get_package(pkg_name)
        if pkg is None:
            raise ValueError(f"pilot points on {what}: model {gwf} has no package {pkg_name!r}")
        if value not in MF6_ARRAYS.get(pkg.package_type, ()):
            raise ValueError(f"pilot points on {what}: pilot points multiply a griddata array "
                             f"({', '.join(f'{t}.{v}' for t, vs in MF6_ARRAYS.items() for v in vs)})")
        data = np.array(getattr(pkg, value).array, dtype=float).reshape(shape)
        setattr(pkg, value, data * field)
        changed[pkg_name] = pkg
    for p in params:
        if p.target.partition(":")[2].startswith("pp="):
            continue
        what, _, where = p.target.partition(":")
        pkg_name, _, value = what.partition(".")
        pkg = m.get_package(pkg_name)
        if pkg is None:
            raise ValueError(f"parameter {p.name}: model {gwf} has no package {pkg_name!r}")
        ptype = pkg.package_type
        key, _, arg = (where or "all").partition("=")
        if key == "all":
            mask = np.ones(shape, bool)
        elif key == "layer":
            if not 0 <= int(arg) < shape[0]:
                raise ValueError(f"parameter {p.name}: layer {arg} isn't in the grid's {shape[0]} (from 0)")
            mask = np.zeros(shape, bool)
            mask[int(arg)] = True
        elif key == "zone":
            if zone is None:
                raise ValueError(f"parameter {p.name}: zone={arg} needs [calibration] zones")
            mask = zone == int(arg)
        else:
            raise ValueError(f"parameter {p.name}: where is all, layer=<n> or zone=<id>, not {where!r}")
        if not mask.any():
            raise ValueError(f"parameter {p.name}: {where} has no cells")
        if value in MF6_ARRAYS.get(ptype, ()):
            arr = getattr(pkg, value)
            data = np.array(arr.array, dtype=float).reshape(shape)
            data[mask] *= p.value
            setattr(pkg, value, data)
        elif value in MF6_COLUMNS.get(ptype, ()):
            hit = 0
            blocks = ([pkg.packagedata] if ptype == "sfr" else [pkg.stress_period_data])
            for block in blocks:
                data = block.get_data()
                periods = data if isinstance(data, dict) else {None: data}
                for per, rows in periods.items():
                    if rows is None:
                        continue
                    rows = rows.copy()
                    sel = np.array([isinstance(c, tuple) and bool(mask[c]) for c in rows["cellid"]])
                    rows[value][sel] = rows[value][sel] * p.value
                    hit += int(sel.sum())
                    if per is None:
                        block.set_data(rows)
                    else:
                        block.set_data(rows, key=per)
            if not hit:
                raise ValueError(f"parameter {p.name}: {pkg_name} has no entries in {where or 'all'}")
        else:
            known = MF6_ARRAYS.get(ptype, ()) + MF6_COLUMNS.get(ptype, ())
            raise ValueError(f"parameter {p.name}: {ptype}.{value} isn't a value Basin Ledger multiplies"
                             + (f" ({ptype}: {', '.join(known)})" if known else ""))
        changed[pkg_name] = pkg
    for pkg in changed.values():
        pkg.write()


def simulated(series: dict[str, list[float]], dates: list[str], observations: list[Observation]) -> np.ndarray:
    """The run's value at each observation (module docstring): channel flow (``flow:<object>``) or its log, or head
    (``head:<object>``), on its day; base flow (``baseflow:<object>``, m3 s-1) as the month's mean; ET (``et:<object>``,
    mm a day) as the year's total. A month or a year is only scored whole: every one of its days must be in the run."""
    index = {d: i for i, d in enumerate(dates)}
    spans: dict[str, list[int]] = {}
    for i, d in enumerate(dates):
        spans.setdefault(d[:7], []).append(i)
        spans.setdefault(d[:4], []).append(i)
    out = np.empty(len(observations))
    for j, o in enumerate(observations):
        check_observation(o)
        prefix, _, how = KINDS[o.kind]
        key = f"{prefix}:{o.object}"
        if key not in series:
            where = {"baseflow": "base_flow_series", "et": "swatplus_et"}.get(prefix, "add it under [outputs]")
            raise KeyError(f"observation {o.name}: the run has no {key!r} output ({where})")
        if how is None:
            if o.date not in index:
                raise KeyError(f"observation {o.name}: {o.date} is outside the run")
            v = series[key][index[o.date]]
            out[j] = float(np.log(max(v, LOG_FLOW_FLOOR))) if o.kind == "log_flow" else v
            continue
        idx = spans.get(o.date, [])
        whole = _days_in(o.date)
        if len(idx) != whole:
            raise KeyError(f"observation {o.name}: the run has {len(idx)} of {o.date}'s {whole} days")
        x = np.asarray(series[key], float)[idx]
        out[j] = float(x.mean() if how == "mean" else x.sum())
    return out


def _days_in(period: str) -> int:
    import calendar
    y = int(period[:4])
    if len(period) == 4:
        return 366 if calendar.isleap(y) else 365
    return calendar.monthrange(y, int(period[5:7]))[1]


DAY = 86400.0


def base_flow_series(ledger_rows: dict[str, list[float]], series: dict[str, list[float]] | None = None
                     ) -> dict[str, list[float]]:
    """Each day's groundwater discharge to the streams, m3 s-1, as ``baseflow:<channel>`` and ``baseflow:all``. In a
    two-way run, each coupled channel's net exchange from the ledger (``exchange:<channel>:to_stream``: its rivers or
    SFR reaches, drains and lakes, gains less losses); in a one-way run with ``[rivers]``, the driver's own
    ``baseflow:<channel>`` series (the river package's discharge). Neither: an empty dict."""
    out = {f"baseflow:{k.split(':')[1]}": [v / DAY for v in vals] for k, vals in ledger_rows.items()
           if k.startswith("exchange:") and k.endswith(":to_stream") and k.count(":") == 2}
    if not out and series:
        out = {k: list(v) for k, v in series.items() if k.startswith("baseflow:") and k != "baseflow:all"}
    if out:
        out["baseflow:all"] = np.sum([np.asarray(v, float) for v in out.values()], axis=0).tolist()
    return out


def swatplus_et(folder: str | Path, lakes: bool = True) -> tuple[list[str], list[float]]:
    """SWAT+'s ET each day over its land and lakes, mm, from a run's ``basin_wb_day.txt`` (mm over the land) and
    ``reservoir_day.txt`` (each lake's evaporation, m3), weighted by area: the land's from ``hru.con``, the lakes'
    from ``reservoir.con`` [A: the connection file's area as the lake's surface]. As a satellite estimate sees a basin
    (SSEBop: independent.py). ``lakes`` False, or a project without reservoirs: the land's ET alone. SWAT+ prints
    both files daily once ``print.prt`` asks (``temperature.print_daily(folder, ["basin_wb", "reservoir"])``)."""
    from .balance import _table
    folder = Path(folder)
    head, rows = _table(folder / "basin_wb_day.txt")
    c = {k: head.index(k) for k in ("yr", "mon", "day", "et")}
    dates = [f"{int(r[c['yr']]):04d}-{int(r[c['mon']]):02d}-{int(r[c['day']]):02d}" for r in rows]
    land = np.array([float(r[c["et"]]) for r in rows])
    land_ha = _con_area(folder / "hru.con")
    lake_ha = _con_area(folder / "reservoir.con") if lakes and (folder / "reservoir.con").exists() else 0.0
    if not lake_ha:
        return dates, land.tolist()
    head, rows = _table(folder / "reservoir_day.txt")
    c = {k: head.index(k) for k in ("yr", "mon", "day", "evap")}
    lake_m3 = dict.fromkeys(dates, 0.0)
    for r in rows:
        d = f"{int(r[c['yr']]):04d}-{int(r[c['mon']]):02d}-{int(r[c['day']]):02d}"
        if d not in lake_m3:
            raise ValueError(f"{folder}: reservoir_day.txt has {d}, which basin_wb_day.txt doesn't")
        lake_m3[d] += float(r[c["evap"]])
    lake_mm = np.array([lake_m3[d] for d in dates]) / (lake_ha * 1e4) * 1000.0
    return dates, ((land * land_ha + lake_mm * lake_ha) / (land_ha + lake_ha)).tolist()


def _con_area(path: Path) -> float:
    """The objects' total area in a SWAT+ connection file (ha)."""
    lines = Path(path).read_text().splitlines()
    i = lines[1].split().index("area")
    return sum(float(ln.split()[i]) for ln in lines[2:] if ln.split())


def nse(sim, obs) -> float:
    sim, obs = np.asarray(sim, float), np.asarray(obs, float)
    return float(1 - np.sum((sim - obs) ** 2) / np.sum((obs - obs.mean()) ** 2))


def log_nse(sim, obs, floor: float = 1e-6) -> float:
    """NSE on log flows: weights low flows, where a large user shows."""
    return nse(np.log(np.maximum(sim, floor)), np.log(np.maximum(obs, floor)))


def kge(sim, obs) -> float:
    """Kling-Gupta efficiency (Gupta et al. 2009)."""
    sim, obs = np.asarray(sim, float), np.asarray(obs, float)
    r = np.corrcoef(sim, obs)[0, 1]
    return float(1 - np.sqrt((r - 1) ** 2 + (sim.std() / obs.std() - 1) ** 2 + (sim.mean() / obs.mean() - 1) ** 2))


def pbias(sim, obs) -> float:
    """Percent bias, positive when the model overestimates."""
    sim, obs = np.asarray(sim, float), np.asarray(obs, float)
    return float(100 * np.sum(sim - obs) / np.sum(obs))


def mean_error(sim, obs) -> float:
    return float(np.mean(np.asarray(sim, float) - np.asarray(obs, float)))


def rmse(sim, obs) -> float:
    return float(np.sqrt(np.mean((np.asarray(sim, float) - np.asarray(obs, float)) ** 2)))


def statistics(observations: list[Observation], sim: np.ndarray) -> dict[str, dict[str, float]]:
    """Statistics per site (kind and object): flow gets NSE, log NSE, KGE and percent bias; log flow NSE and mean
    error (in log units); base flow NSE, KGE and percent bias by month; ET mean error (mm), percent bias and, with three
    years or more, the correlation of the years; heads mean error, RMSE and RMSE over the observed range."""
    out = {}
    for key in dict.fromkeys((o.kind, o.object) for o in observations):
        idx = [i for i, o in enumerate(observations) if (o.kind, o.object) == key]
        s = sim[idx]
        o = np.array([observations[i].value for i in idx])
        kind, n = key[0], len(idx)
        if kind == "flow":
            st = {"nse": nse(s, o), "log_nse": log_nse(s, o), "kge": kge(s, o), "pbias": pbias(s, o)}
        elif kind == "log_flow":
            st = {"nse": nse(s, o), "mean_error": mean_error(s, o)}
        elif kind == "base_flow":
            st = {"nse": nse(s, o), "kge": kge(s, o), "pbias": pbias(s, o)}
        elif kind == "et":
            st = {"mean_error": mean_error(s, o), "pbias": pbias(s, o)}
            if n >= 3:
                st["r"] = float(np.corrcoef(s, o)[0, 1])
        else:
            rng = float(o.max() - o.min())
            st = {"mean_error": mean_error(s, o), "rmse": rmse(s, o),
                  "rmse_over_range": rmse(s, o) / rng if rng > 0 else float("nan")}
        out[f"{kind}:{key[1]}"] = {"n": n, **st}
    return out


def balance_weights(weights, residuals, families, shares: dict[str, float], nominal: dict[str, float] | None = None,
                    values=None) -> np.ndarray:
    """Weights scaled so each family of observations makes a set share of the objective (phi, the sum of squared
    weighted residuals) at the starting parameters. Otherwise the family with the most observations decides the fit:
    1,462 days of flow outweigh 24 months of base flow and 151 wells.

    ``weights``, ``residuals`` (simulated less observed, at the start) and ``families`` (each observation's family, or
    None to leave it as it is) are one entry per observation; ``shares``: family -> its share of the objective, adding
    to 1. Observations with no weight keep none.

    ``nominal``: family -> a relative error used in place of the family's residuals at the start, for a family whose
    starting misfit may be small by chance (ET against a satellite estimate, say: its share is then what a miss of that
    size in every observation would weigh). Its residuals are ``nominal`` times the observed ``values``.

    The families scaled by their residuals keep the objective they had together: with phi_f each family's at the start
    and S the sum of their shares, the objective is G = sum(phi_f) / S, and each family is scaled to share_f x G."""
    w = np.asarray(weights, float).copy()
    r = np.asarray(residuals, float)
    fam = np.asarray([f if f is not None else "" for f in families], dtype=object)
    nominal = nominal or {}
    if abs(sum(shares.values()) - 1.0) > 1e-9 or min(shares.values()) <= 0:
        raise ValueError(f"balance_weights: shares are above 0 and add to 1, not {shares}")
    if set(nominal) - set(shares):
        raise ValueError(f"balance_weights: nominal families {sorted(set(nominal) - set(shares))} have no share")
    if nominal and values is None:
        raise ValueError("balance_weights: a nominal error needs the observed values")
    v = None if values is None else np.asarray(values, float)
    phi = {}
    for f in shares:
        on = (fam == f) & (w != 0)
        if not on.any():
            raise ValueError(f"balance_weights: family {f!r} has no weighted observations")
        res = nominal[f] * v[on] if f in nominal else r[on]
        if not np.isfinite(res).all():
            raise ValueError(f"balance_weights: family {f!r} has residuals that aren't numbers")
        phi[f] = float(np.sum((w[on] * res) ** 2))
        if phi[f] == 0:
            raise ValueError(f"balance_weights: family {f!r} fits exactly at the start; give it a nominal error")
    fitted = [f for f in shares if f not in nominal]
    if not fitted:
        raise ValueError("balance_weights: at least one family is scaled by its residuals")
    total = sum(phi[f] for f in fitted) / sum(shares[f] for f in fitted)
    for f in shares:
        on = fam == f
        w[on] *= np.sqrt(shares[f] * total / phi[f])
    return w


def phi_by_family(weights, residuals, families) -> dict[str, float]:
    """The objective's parts (sum of squared weighted residuals) by family."""
    w, r = np.asarray(weights, float), np.asarray(residuals, float)
    out: dict[str, float] = {}
    for f, x in zip(families, (w * r) ** 2):
        if f is not None:
            out[f] = out.get(f, 0.0) + float(x)
    return out


def observation_family(o: Observation) -> str:
    """An observation's family by default: flow and its log together, the others by kind."""
    return "flow" if o.kind in ("flow", "log_flow") else o.kind


def balanced(observations: list[Observation], sim, shares: dict[str, float], nominal: dict[str, float] | None = None,
             family=observation_family) -> list[Observation]:
    """The observations with ``balance_weights``' weights, families by ``family`` (default: flow with log flow, then
    by kind; return None to leave an observation alone), at the simulated values ``sim`` (the forward model's at the
    starting parameters)."""
    import dataclasses
    fam = [family(o) if o.weight else None for o in observations]
    fam = [f if f in shares else None for f in fam]
    w = balance_weights([o.weight for o in observations], np.asarray(sim, float) - [o.value for o in observations],
                        fam, shares, nominal, [o.value for o in observations])
    return [dataclasses.replace(o, weight=float(x)) for o, x in zip(observations, w)]


def write_observations(path: Path, observations: list[Observation]) -> Path:
    """An observations table (module docstring), weights at full precision."""
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "kind", "object", "date", "value", "weight", "source"])
        for o in observations:
            w.writerow([o.name, o.kind, o.object, o.date, repr(o.value), repr(o.weight), o.source])
    return Path(path)


def run_forward_model(config: str | Path, parameters: Path | None, observations: Path, out: Path,
                      run: str = "calibration", run_folder: str | Path | None = None) -> Path:
    """The forward model PEST++ calls: apply a parameter set (the example's own, with these values in place of any
    it names), run the example, and write the simulated value at every observation (name, simulated) to ``out``.
    ``run_folder``: where the run's files go, instead of the example's, so parallel workers don't share one.
    Base flow comes from the ledger or the rivers (``base_flow_series``); ET from SWAT+'s daily files, which the run
    is asked to print when an observation needs them (``swatplus_et``)."""
    from . import config as C
    from .driver import Basin
    from .temperature import print_daily

    cfg = C.load(config)
    if run_folder is not None:
        cfg.run_folder = Path(run_folder).resolve()
    obs = read_observations(observations)
    params = read_parameters(parameters) if parameters else []
    kinds = {o.kind for o in obs}
    if "et" in kinds and cfg.surface != "swatplus":
        raise ValueError(f"{observations}: ET observations need SWAT+ as the surface model")

    def prepare(model, folder):
        if model == "swatplus" and "et" in kinds:
            print_daily(folder, ["basin_wb", "reservoir"])

    b = Basin(cfg, run=run, parameters=params, prepare=prepare)
    try:
        b.run()
        series, dates = dict(b.series), b.dates()
        if "base_flow" in kinds:
            series |= base_flow_series(b.ledger.rows, b.series)
    finally:
        b.finalize()
    if "et" in kinds:
        et_dates, et = swatplus_et(b.folder / "swatplus")
        by_date = dict(zip(et_dates, et))
        series["et:basin"] = [by_date.get(d, float("nan")) for d in dates]
    sim = simulated(series, dates, obs)
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "simulated"])
        for o, s in zip(obs, sim):
            w.writerow([o.name, repr(float(s))])
    return out


PEST_NAME = 200  # PEST++'s longest parameter or observation name


def _pest_name(kind: str, name: str) -> str:
    if not name or len(name) > PEST_NAME or any(c.isspace() for c in name):
        raise ValueError(f"{kind} {name!r}: PEST++ names are 1 to {PEST_NAME} characters with no spaces")
    return name.lower()


def write_pest_files(config: str | Path, parameters: Path, observations: Path, folder: Path, reals: int = 50,
                     iterations: int = 3, python: str | None = None) -> Path:
    """PEST++ IES files for an example, in ``folder``: ``parameters.csv.tpl`` (the parameter table with each value
    a PEST++ marker), ``simulated.csv.ins`` (where each observation's value is in the forward model's output), a copy
    of the observations, and ``basin.pst``, whose model command runs the forward model in the worker's own folder
    (``python -m basinledger forward``). Parameters start at their values in ``parameters``; observations carry their
    weights, grouped by kind and object. ``reals``: the ensemble's size; ``iterations``: IES's iterations
    (NOPTMAX). Returns the control file."""
    import shutil
    import sys

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    params, obs = read_parameters(parameters), read_observations(observations)
    pnames = [_pest_name("parameter", p.name) for p in params]
    onames = [_pest_name("observation", o.name) for o in obs]
    for kind, names in (("parameter", pnames), ("observation", onames)):
        dup = sorted({n for n in names if names.count(n) > 1})
        if dup:
            raise ValueError(f"{kind} names {dup} repeat (PEST++ doesn't tell case apart)")
    for p in params:
        if p.transform not in ("none", "log"):
            raise ValueError(f"parameter {p.name}: transform is none or log, not {p.transform!r}")
        if p.transform == "log" and p.lower <= 0:
            raise ValueError(f"parameter {p.name}: a log parameter's lower bound must be above 0")

    with open(folder / "parameters.csv.tpl", "w", newline="") as f:
        f.write("ptf ~\n")
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["name", "model", "target", "value", "lower", "upper", "transform"])
        for p, n in zip(params, pnames):
            w.writerow([p.name, p.model, p.target, f"~{n:^24}~", p.lower, p.upper, p.transform])
    with open(folder / "simulated.csv.ins", "w") as f:
        f.write("pif ~\nl1\n" + "".join(f"l1 ~,~ !{n}!\n" for n in onames))
    shutil.copyfile(observations, folder / "observations.csv")

    groups = list(dict.fromkeys(p.model for p in params))
    ogroups = [f"{o.kind}_{o.object}".lower() for o in obs]
    py = python or sys.executable
    lines = [
        "pcf",
        "* control data",
        "restart estimation",
        f"{len(params)} {len(obs)} {len(groups)} 0 {len(set(ogroups))}",
        "1 1 single point 1 0 0",
        "10.0 -3.0 0.3 0.03 10",
        "10.0 10.0 0.001",
        "0.1",
        f"{iterations} 0.005 4 4 0.005 4",
        "1 1 1",
        "* parameter groups",
        *[f"{g} relative 0.01 0.0 switch 2.0 parabolic" for g in groups],
        "* parameter data",
        *[f"{n} {p.transform} {'factor' if p.transform == 'log' else 'relative'} {p.value!r} {p.lower!r} "
          f"{p.upper!r} {p.model} 1.0 0.0 1" for p, n in zip(params, pnames)],
        "* observation groups",
        *list(dict.fromkeys(ogroups)),
        "* observation data",
        *[f"{n} {o.value!r} {o.weight!r} {g}" for o, n, g in zip(obs, onames, ogroups)],
        "* model command line",
        f"{py} -m basinledger forward {Path(config).resolve()} parameters.csv observations.csv simulated.csv "
        "--run-folder runs",
        "* model input/output",
        "parameters.csv.tpl parameters.csv",
        "simulated.csv.ins simulated.csv",
        f"++ ies_num_reals({reals})",
    ]
    pst = folder / "basin.pst"
    pst.write_text("\n".join(lines) + "\n")
    return pst


USGS_DAILY = "https://api.waterdata.usgs.gov/ogcapi/v0/collections/daily/items"
CFS_TO_CMS = 0.0283168466


def usgs_daily(site: str, start: str, end: str, cache: Path | None = None) -> list[tuple[str, float, str]]:
    """USGS daily mean discharge (m3 s-1) with its approval status, from the USGS Water Data API's daily values
    (parameter 00060, statistic 00003), cached as CSV: [(date, flow, approval), ...]."""
    import json
    import urllib.request

    if cache and Path(cache).exists():
        with open(cache, newline="") as f:
            return [(r["date"], float(r["flow"]), r["approval"]) for r in csv.DictReader(f)]
    url = (f"{USGS_DAILY}?f=json&monitoring_location_id=USGS-{site}&parameter_code=00060&statistic_id=00003"
           f"&time={start}/{end}&limit=10000")
    rows = []
    while url:
        with urllib.request.urlopen(url, timeout=60) as r:
            page = json.load(r)
        rows += [(f["properties"]["time"][:10], float(f["properties"]["value"]) * CFS_TO_CMS,
                  f["properties"].get("approval_status") or "") for f in page["features"]
                 if f["properties"]["value"] is not None]
        url = next((link["href"] for link in page.get("links", []) if link["rel"] == "next"), None)
    rows.sort()
    if cache:
        Path(cache).parent.mkdir(parents=True, exist_ok=True)
        with open(cache, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["date", "flow", "approval"])
            w.writerows(rows)
    return rows


def recession_ratios(q: np.ndarray, run_days: int = 5) -> np.ndarray:
    """Ratios of successive days' flow on recession days: days in runs of at least ``run_days`` falling days, with
    flow below the median (as nextgen-michigan's scripts/recession.py)."""
    q = np.asarray(q, float)
    falling = np.r_[False, q[1:] < q[:-1]]
    run = np.zeros(len(q), int)
    for i in range(1, len(q)):
        run[i] = run[i - 1] + 1 if falling[i] else 0
    sel = (run >= run_days) & (q < np.median(q))
    return q[1:][sel[1:]] / q[:-1][sel[1:]]


def eckhardt(q: np.ndarray, alpha: float, bfi_max: float = 0.8) -> np.ndarray:
    """Base flow by the Eckhardt (2005) recursive filter. BFImax 0.8 is Eckhardt's value for perennial streams on
    porous aquifers [A]; alpha is the recession constant (here the 90th percentile of the recession ratios)."""
    q = np.asarray(q, float)
    b = np.zeros_like(q)
    b[0] = q[0]
    for i in range(1, len(q)):
        b[i] = min(((1 - bfi_max) * alpha * b[i - 1] + (1 - alpha) * bfi_max * q[i]) / (1 - alpha * bfi_max), q[i])
    return b


def recession_constant(q, quantile: float = 0.9, run_days: int = 5) -> float:
    """A gage's recession constant: the ``quantile`` of its recession ratios (``recession_ratios``)."""
    return float(np.quantile(recession_ratios(q, run_days), quantile))


def monthly_base_flow(dates: list[str], q, alpha: float | None = None, bfi_max: float = 0.8) -> dict[str, float]:
    """A gage's base flow by month, m3 s-1, the observed side of ``base_flow`` observations: Eckhardt's filter over the
    daily record (``dates``, gapless, ISO), with the gage's own recession constant unless ``alpha`` is given, as SWAT
    calibrations have done since Arnold and Allen (1999). Each month whose days are all in the record, as its days'
    mean. The filter also counts a lake's slow release as base flow, so below lakes the target is high by that share."""
    q = np.asarray(q, float)
    if len(dates) != len(q):
        raise ValueError("monthly_base_flow: a flow for every date")
    if np.isnan(q).any():
        raise ValueError("monthly_base_flow: the filter needs a gapless record (fill or cut the gaps first)")
    b = eckhardt(q, recession_constant(q) if alpha is None else alpha, bfi_max)
    months: dict[str, list[float]] = {}
    for d, v in zip(dates, b):
        months.setdefault(d[:7], []).append(float(v))
    return {m: float(np.mean(v)) for m, v in months.items() if len(v) == _days_in(m)}


def fetch_usgs(*args, **kwargs):
    raise NotImplementedError("USGS groundwater level downloads are planned; see docs/design.md")

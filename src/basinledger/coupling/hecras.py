"""HEC-RAS in the run, through hecras-bmi (docs/design/hec-slots.md).

HEC-RAS holds the rivers it models, 1D, 2D or both. One update is one day: hecras-bmi runs HEC's own solver over the
day from the restart file it wrote at the last midnight.

The config::

    [hecras]
    plan = "ras/groundwater/GroundwaterInterac.p01.tmp.hdf"   # the preprocessed plan (with its .b## and .x##)
    engine = "/path/to/hec-ras/7.0.1"                          # HEC's Linux engine; default $HECRAS_ENGINE
    boundaries = {butte = "River: Butte Cr.  Reach: Butte Cr.  RS: 0.4"}   # short names for ras:<name> routes
    outlets = {"Fall River/Lower Reach/9.3" = "outfall:fall"}             # where its water leaves, to a route

**The clock.** The plan's simulation must start on the run's first midnight and reach its last.

**Routes into it.** ``ras:<name>`` is a flow boundary (an upstream, internal or lateral inflow, or a 2D boundary-line
inflow): the day's requests on it (HEC-HMS's outlets, users' returns, a site's outfall) are set as its flow, constant
over the day. HEC-RAS holds the value in cfs in eight characters (the .b##; b_correction), so what it takes is the
request rounded there: booked as ``route:ras:<name>:rounding`` (requested = delivered + rounding), and held to half a
unit in the field's last place and single precision's 2e-6 of the request (``rounding_bound``; ``rounding_excess``
stays zero). What it delivered is HEC-RAS's own volume through the
boundary over the day. A flow boundary no route names keeps the plan's own series: its water is booked as coming
from outside the run (``ras:boundary:<HEC-RAS name>:own``). Withdrawals from HEC-RAS aren't built: it takes a negative
inflow without a cap.

**Outlets.** Each cross section in ``outlets`` hands its day's flow volume (HEC-RAS's cumulative volume over the day)
to its route.

**Its balance.** Booked: what came in through the boundaries, what left through the outlets and the groundwater
interflows, and the storage areas' change; the remainder, the reaches' change in storage, isn't reported by HEC-RAS 1D
through hecras-bmi (``ras:reaches:remainder``, not checked; docs/requests.md).

**Water temperature** (``[hecras.temperature]``; hecras-bmi 0.3 or later; docs/design/hec-slots.md, "Water temperature
through HEC-RAS 1D"). Each day HEC-RAS's water quality engine runs on the day's hydraulics from the last midnight's
state. Its weather is the run's one forcing: each met dataset of the plan's ``.bc##`` gets a ``[forcing]`` place's
hourly temperature, humidity (as vapour pressure), shortwave (less ``shade``, the share trees block [A]), cloud, wind
and pressure, written into the run's copy of the ``.bc##`` before the run starts and read back to check. A route's
water carries its heat: what users, sites and plants state (``route:<route>:heat_m3C``), and water with none at the
boundary's own temperature in the ``.bc##``, its mean over the day [A]; the boundary takes the day's mix, constant over
the day, or keeps its own series where none of its water has a stated temperature. Heat at the door is paired
(``route:ras:<name>:heat_sent`` = ``:heat_taken`` + ``:heat_rounding``, the rounding bounded); each outlet's water
leaves with the day's mean temperature in the cell above it [A]; RAS's own heat is booked as in, out and the
remainder (its change in stored heat and its exchange with the air and bed, not checked). Heat is in m3 C, as routes
carry it. Outputs: each cell's temperature at each day's end (``hecras_temperature.csv``), the engine's sub-daily
output (``hecras_temperature_subdaily.csv``) and each outlet's daily mean (``temperature:ras:<outlet>``).
"""

from __future__ import annotations

import csv
import datetime as dt
import math
import shutil
from pathlib import Path

import numpy as np

from ..units import DAY

FLOW = "boundary_water__volume_flow_rate"                    # m3 s-1 per flow boundary (input and output)
BOUNDARY_VOLUME = "boundary_water__volume_last_update"       # m3 per flow boundary, over the update
XS_VOLUME = "cross_section_water__flow_volume_last_update"   # m3 per cross section, over the update
XS_STAGE = "cross_section_water_surface__elevation"          # m
XS_FLOW = "cross_section_water__volume_flow_rate"            # m3 s-1
SA_VOLUME = "storage_area_water__volume"                     # m3
INTERFLOW = "groundwater_interflow_water__volume_last_update"   # m3, positive into the ground
ROUNDING = 2e-6  # HEC-RAS's single precision: the rounding allowed, relative, beside the .b##'s eight characters


CFS = 0.028316846592  # m3 s-1 in a cubic foot a second, exactly


def b_correction(bmi) -> np.ndarray:
    """What each flow boundary's value, as hecras-bmi sets and reports it, is to be multiplied by for the flow HEC-RAS
    uses, in the order of the flow boundaries' grid.

    HEC-RAS 7.0.1 holds the .b##'s flows in cfs whatever the plan's unit system: Ras.exe writes 1 m3 s-1 as 35.31467
    in an SI plan's .b## (HEC's Nutrient example; the Saline-Raisin study's 0.04296 m3 s-1 dewatering as 1.517118),
    and the engine reads them so (0.042964 written into the Saline plan's .b## gave a lateral inflow of 0.0012166
    m3 s-1 in its results, Dec 11, 2026). hecras-bmi 0.4.0 and earlier write and read them in the plan's units, so in
    an SI plan a flow it sets is taken as cfs, and a boundary's own volume it reports is in cubic feet: both
    35.3147 times off. Until hecras-bmi converts (docs/requests.md, asked for its 0.5), the slot sets flow / this and
    reads volume x this. 1 for a U.S. customary plan, for a 2D boundary line (its series is in the plan HDF, in the
    plan's units) and for a hecras-bmi that converts. A wrong factor can't pass unseen: a routed boundary's water is
    held to its rounding every day (``rounding_excess``), and the run stops."""
    from importlib.metadata import version

    items = bmi._bnd.get("flow", [])   # hecras-bmi's flow boundaries, in their grid's order
    v = tuple(int(x) for x in version("hecras-bmi").split(".")[:2] if x.isdigit())
    if v >= (0, 5):
        return np.ones(len(items))
    return np.array([CFS / bmi.units.flow if bd.b_header else 1.0 for bd in items])


def rounding_bound(q: float, factor: float = 1.0) -> float:
    """The most a day's volume (m3) at a constant ``q`` (m3 s-1) may lose to HEC-RAS's writing it: what its
    eight-character field in the .b## drops, in the plan's units (``factor`` m3 s-1 each; six decimals at most:
    .042964 cfs for 0.0429644 m3 s-1, a relative 1e-5), and single precision (2e-6 of it), over the day."""
    from hecras_bmi.plan import fmt8

    return (abs(float(fmt8(q / factor)) * factor - q) + ROUNDING * abs(q)) * DAY


WQ_TEMP = "channel_water__temperature"                       # deg C per water quality cell, the state at the day's end
WQ_BND_TEMP = "boundary_water__temperature"                  # deg C per temperature boundary (input)
HEAT_ROUNDING = 1e-6  # the temperature's seven digits in the .bc## (5e-8 relative), with room, beside the water's
# each met series of the .bc## from the [forcing] place's column (the .bc holds deg C, mb, W m-2, a fraction, m s-1)
MET_COLUMNS = {"Air Temperature": "temperature", "Humidity": "humidity", "Short Wave": "shortwave",
               "Cloudiness": "cloud", "Wind Speed": "wind", "Barometric Pressure": "pressure"}


def forcing_hours(table, column: str, start: dt.date, n: int) -> np.ndarray:
    """A place's column at the starts of the run's first ``n`` hours, held from its last hour where the forcing ends
    before them (the hour after the run's end, which the water quality engine's last step reaches into)."""
    if column not in table.columns:
        raise KeyError(f"{table.path}: no {column} column; the water temperature's weather comes from the run's "
                       f"forcing (docs/design/hec-slots.md)")
    first = dt.datetime.combine(start, dt.time())
    i = (first - table.times[0]) // dt.timedelta(hours=1)
    v = np.asarray(table.columns[column], float)[max(i, 0):max(i, 0) + n]
    if i < 0 or (first - table.times[0]) % dt.timedelta(hours=1) or v.size < n - 1:
        raise ValueError(f"{table.path}: runs {table.times[0]} to {table.times[-1]}; the water temperature needs "
                         f"every hour from {first} to {first + dt.timedelta(hours=n - 2)}")
    return np.append(v, v[-1]) if v.size < n else v


def met_values(table, start: dt.date, days: int, shade: float) -> dict[str, np.ndarray]:
    """The six met series a dataset of the .bc## reads, at each hour's start from the run's first midnight through
    the hour after its last, in the .bc's units: humidity as vapour pressure in mb (e = RH es(T), es as the forcing
    defines relative humidity: forcing.saturation_vapor_pressure), shortwave less the share shaded [A], pressure in
    mb."""
    from ..forcing import saturation_vapor_pressure

    n = 24 * days + 2
    col = {m: forcing_hours(table, c, start, n) for m, c in MET_COLUMNS.items()}
    t = col["Air Temperature"]
    col["Humidity"] = col["Humidity"] / 100 * saturation_vapor_pressure(t) / 100
    col["Short Wave"] = col["Short Wave"] * (1 - shade)
    col["Barometric Pressure"] = col["Barometric Pressure"] / 100
    return col


def write_met(bc, values: dict[str, dict[str, np.ndarray]]) -> None:
    """Each met dataset's six series in ``bc`` (hecras_bmi.wq.Bc) from ``values[dataset][series]``, hourly from day 0;
    then read back and compared, value by value, with what was meant, to the .bc's seven digits."""
    from hecras_bmi.wq import layout, met_series, value12

    names = layout(bc).met_names
    for name, series in values.items():
        k = names.index(name)
        for m, v in series.items():
            bc.set_series(met_series(bc)[k][m], [(i / 24, float(x)) for i, x in enumerate(v)])
    for name, series in values.items():
        k = names.index(name)
        for m, v in series.items():
            got = met_series(bc)[k][m].pairs(bc.lines)
            want = [(i / 24, value12(float(x))) for i, x in enumerate(v)]
            if len(got) != len(want) or any(abs(a - c) > 1e-8 or b != d for (a, b), (c, d) in zip(got, want)):
                raise AssertionError(f"[hecras.temperature] the .bc's {name}: {m} doesn't read back as the forcing "
                                     "wrote it")


def daily_means(pairs: list[tuple[float, float]], days: int) -> np.ndarray:
    """A .bc## series' (day, value) points, linear between them and held beyond, averaged over each of the run's days:
    the series' exact time mean on each day."""
    d = np.array([p[0] for p in pairs], float)
    v = np.array([p[1] for p in pairs], float)
    out = np.empty(days)
    for k in range(days):
        x = np.concatenate(([k], d[(d > k) & (d < k + 1)], [k + 1]))
        y = np.interp(x, d, v)
        out[k] = float(np.sum((y[1:] + y[:-1]) / 2 * np.diff(x)))
    return out


def _temperature_id(flow_id: str) -> str:
    """A flow boundary's name as hecras-bmi gives it (``River: A  Reach: B  RS: 18697 to 18397``) as its temperature
    boundary's (``A/B/18697 - 18397``)."""
    if not flow_id.startswith("River: ") or "  Reach: " not in flow_id or "  RS: " not in flow_id:
        return flow_id
    river, rest = flow_id[len("River: "):].split("  Reach: ", 1)
    reach, rs = rest.split("  RS: ", 1)
    return f"{river.strip()}/{reach.strip()}/{rs.strip().replace(' to ', ' - ')}"


class RasSlot:
    """HEC-RAS's day in the run: routes in, its outlets onto routes, its balance booked."""

    def __init__(self, cfg: dict, start: dt.date, days: int, folder: Path, hourly=None):
        from hecras_bmi import HecRasBmi

        self.cfg = cfg
        self.start, self.days = start, days
        root = folder / "hecras"
        root.mkdir(parents=True, exist_ok=True)
        toml = root / "hecras.toml"
        text = (f'plan = "{cfg["plan"]}"\nengine = "{cfg["engine"]}"\nrunner = "{cfg.get("runner", "auto")}"\n'
                f'run_dir = "{root / "run"}"\ntime_step = 86400\nthreads = {cfg.get("threads", 1)}\n')
        tcfg = cfg.get("temperature")
        if tcfg is not None:
            text += self._temperature_bc(tcfg, root, start, days, hourly)
        toml.write_text(text)
        self.bmi = b = HecRasBmi()
        b.initialize(str(toml))
        first = dt.datetime.combine(start, dt.time())
        if b.start_datetime != first:
            raise ValueError(f"[hecras] the plan's simulation starts {b.start_datetime}; the run's first midnight is "
                             f"{first} (a model's time 0 is the run's: docs/design/hec-slots.md, decision 9)")
        if b.get_end_time() < days * DAY - 1e-6:
            raise ValueError(f"[hecras] the plan's simulation is {b.get_end_time() / DAY:g} days; the run needs {days}")
        names = b.get_output_var_names()
        self.b_corr = b_correction(b)   # the .b## holds cfs (hecras-bmi below 0.5: see b_correction)
        self.flow_names = b.object_ids(b.get_var_grid(FLOW)) if FLOW in b.get_input_var_names() else []
        unknown = {k: v for k, v in cfg["boundaries"].items() if v not in self.flow_names}
        if unknown:
            raise KeyError(f"[hecras] boundaries {unknown} aren't flow boundaries of the plan; it has "
                           f"{self.flow_names}")
        self.boundary = {f"ras:{k}": self.flow_names.index(v) for k, v in cfg["boundaries"].items()}
        self.sections = b.object_ids(b.get_var_grid(XS_STAGE)) if XS_STAGE in names else []
        bad = sorted(set(cfg["outlets"]) - set(self.sections))
        if bad:
            raise KeyError(f"[hecras] outlets {bad} aren't cross sections of the plan (river/reach/station)")
        self.outlets = {x: (self.sections.index(x), r) for x, r in cfg["outlets"].items()}
        self.has_sa = SA_VOLUME in names
        self.has_interflow = INTERFLOW in names
        self._sa: float | None = None   # the storage areas' volume at the last midnight (NaN before the first day)
        self.routes: set[str] = set()
        self.temperature = tcfg is not None
        if self.temperature:
            self._start_temperature(folder)

    # ---------- water temperature (docs/design/hec-slots.md, "Water temperature through HEC-RAS 1D") ----------
    def _temperature_bc(self, t: dict, root: Path, start: dt.date, days: int, hourly) -> str:
        """The run's copy of the plan's .bc## with the forcing written into every met dataset; the TOML's
        [water_quality] table for it."""
        from hecras_bmi.wq import Bc, layout

        plan = Path(self.cfg["plan"])
        project, num = plan.name.split(".p")[0], plan.name.split(".p")[1][:2]
        src = Path(t["bc"]) if t.get("bc") else plan.parent / f"{project}.bc{num}"
        if not src.exists():
            raise FileNotFoundError(f"[hecras.temperature] no {src.name}: water temperature needs Ras.exe's .bc## for "
                                    "the plan (hecras-bmi-stage), or bc = <its path>")
        bc = Bc.read(src)
        bc.fix()
        if bc.get("SI Units").upper() != "T":
            raise ValueError(f"[hecras.temperature] {src.name} is in U.S. customary units; hecras-bmi's water "
                             "quality takes SI only")
        names = layout(bc).met_names
        given = set(t["met"])
        if given != set(names):
            raise ValueError(f"[hecras.temperature] met gives {sorted(given)}; the .bc's met datasets are {names}: "
                             "every one from the run's one forcing")
        unknown = sorted(set(t.get("shade", {})) - set(names))
        if unknown:
            raise ValueError(f"[hecras.temperature] shade names {unknown}, which aren't met datasets of the .bc "
                             f"({names})")
        if hourly is None:
            raise ValueError("[hecras.temperature] needs the run's [forcing]")
        write_met(bc, {n: met_values(hourly(t["met"][n][len("forcing:"):]), start, days, t.get("shade", {}).get(n, 0.0))
                       for n in names})
        self.bc_path = root / src.name
        bc.write(self.bc_path)
        out = (f'\n[water_quality]\nbc = "{self.bc_path}"\nrunner = "{t.get("runner", "auto")}"\n'
               f'vm = "{t.get("vm", "Windows 11")}"\n')
        for k in ("step",):
            if t.get(k) is not None:
                out += f"{k} = {t[k]}\n"
        for k in ("exe", "kinetics"):
            if t.get(k):
                out += f'{k} = "{t[k]}"\n'
        return out

    def _start_temperature(self, folder: Path):
        """Every flow boundary's temperature boundary and its own series' daily means; the cell above each outlet; the
        output files."""
        from hecras_bmi.wq import Bc

        b = self.bmi
        if WQ_TEMP not in b.get_output_var_names() or WQ_BND_TEMP not in b.get_input_var_names():
            raise ValueError("[hecras.temperature]: the plan's .bc## carries no water temperature")
        self.cells = b.object_ids(b.get_var_grid(WQ_TEMP))
        tb = b.object_ids(b.get_var_grid(WQ_BND_TEMP))
        self.tb_of = {}   # flow boundary index -> temperature boundary index
        missing = []
        for i, n in enumerate(self.flow_names):
            j = _temperature_id(n)
            if j in tb:
                self.tb_of[i] = tb.index(j)
            else:
                missing.append(n)
        if missing:
            raise ValueError(f"[hecras.temperature] flow boundaries {missing} have no water temperature in the .bc## "
                             f"(its temperature boundaries are {tb}): their water would bring no heat")
        from hecras_bmi.wq import layout

        bc = Bc.read(self.bc_path)
        own = {s.label: s for s in bc.series() if s.label.startswith("Water Temperature at: ")}
        # the temperature boundaries in the order of boundary_water__temperature's grid
        self.labels = labels = [f"Water Temperature at: {loc}" for c, loc in layout(bc).boundaries
                                if c == "Water Temperature"]
        self.own_mean = np.array([daily_means([(d, float(v)) for d, v in own[lab].pairs(bc.lines)], self.days)
                                  for lab in labels])    # temperature boundary x day, deg C
        self.outlet_cell = {}
        for x in self.outlets:
            river, reach, st = x.rsplit("/", 2)
            k = [c for c, cid in enumerate(self.cells) if cid.startswith(f"{river}/{reach}/")
                 and cid.rsplit(" - ", 1)[-1] == st]
            if not k:
                raise ValueError(f"[hecras.temperature] outlet {x!r}: no water quality cell ends at it; its water's "
                                 "temperature would be unknown")
            self.outlet_cell[x] = k[0]
        self.day_out: dict[str, float] = {}
        self._lats: dict[str, str | None] = {}
        self.lat_q: dict[str, tuple[str, float]] = {}
        self._daily = open(folder / "hecras_temperature.csv", "w", newline="")
        self._sub = open(folder / "hecras_temperature_subdaily.csv", "w", newline="")
        csv.writer(self._daily).writerow(["date", *self.cells])
        # each sub-daily row is the engine's average over the output interval ending at its time
        csv.writer(self._sub).writerow(["time_end", *self.cells])

    def _set_temperatures(self, L, rt, d: int) -> dict[str, tuple]:
        """Each routed boundary's day: its water's stated heat and the rest at the boundary's own daily mean; the mix
        set as the boundary's temperature, or its own series kept (NaN) where none of the water has one. Returns
        route -> (heat sent, temperature index, the mix or NaN)."""
        b = self.bmi
        idx, val, out = [], [], {}
        for route in sorted(self.routes):
            j = self.tb_of[self.boundary[route]]
            vol = rt.req.get(route, 0.0)
            own = float(self.own_mean[j, d])
            h_s, v_s = L.today(f"route:{route}:heat_m3C"), L.today(f"route:{route}:heat_m3")
            if not (math.isfinite(h_s) and math.isfinite(v_s)):
                raise ValueError(f"day {d}: route {route}: the heat stated for its water is {h_s!r} m3 C for "
                                 f"{v_s!r} m3; HEC-RAS's temperature stops here rather than take it")
            if v_s > vol > 0:   # less sent than the heat was stated for: the heat in proportion
                h_s, v_s = h_s * vol / v_s, vol
            v_s = max(v_s, 0.0) if vol > 0 else 0.0
            h_s = h_s if v_s > 0 else 0.0
            sent = h_s + (vol - v_s) * own
            mix = sent / vol if (vol > 0 and v_s > 0) else math.nan
            idx.append(j)
            val.append(mix)
            out[route] = (sent, j, mix, own)
        if idx:
            b.set_value_at_indices(WQ_BND_TEMP, np.array(idx), np.array(val))
        self._set_laterals(rt, d)
        return out

    def _lateral(self, route: str) -> str | None:
        """The .bc## lateral series a routed boundary's water reaches the water quality engine through, or None for a
        boundary that isn't a lateral (an upstream inflow: the engine takes its flow from the hydraulics)."""
        bd = self.bmi._bnd["flow"][self.boundary[route]]
        if "Lateral" not in (bd.b_header or ""):
            return None
        loc = self.labels[self.tb_of[self.boundary[route]]].split(": ", 1)[1]
        lats = [x.label for x in self.bmi._wq.template.series() if x.label.startswith("Lateral ")
                and x.label.split(": ", 1)[-1] == loc]
        if len(lats) != 1:
            raise ValueError(f"route {route}: a lateral inflow with {len(lats)} lateral series at {loc!r} in the .bc##; "
                             "its water would reach HEC-RAS's hydraulics and not its water temperature")
        return lats[0]

    def _set_laterals(self, rt, d: int):
        """Each routed lateral's day flow into the .bc##'s own lateral series, as HEC-RAS holds it in the .b## (cfs,
        eight characters), in m3 s-1, over the day. The water quality engine takes a lateral's inflow from the .bc##,
        not from the hydraulics (found Dec 11, 2026: the study's dewatering set only in the .b## left the reach's
        temperature within 0.04 C of the baseline, against 2.5 C cooler with it in the .bc##), and hecras-bmi 0.4.0
        writes a flow set through the BMI into the .b## only (docs/requests.md)."""
        from hecras_bmi.plan import fmt8

        tpl = self.bmi._wq.template
        self.lat_q = {}
        for route in sorted(self.routes):
            if route not in self._lats:
                self._lats[route] = self._lateral(route)
            lab = self._lats[route]
            if lab is None:
                continue
            q = rt.req.get(route, 0.0) / DAY
            q = float(fmt8(q / self.field(route))) * self.field(route)   # what the hydraulics take
            s = next(x for x in tpl.series() if x.label == lab)
            tpl.set_series(s, [(d - 1.0, q), (d + 2.0, q)])   # the window [d, d + 1] and its extra step
            self.lat_q[route] = (lab, q)

    def _book_heat(self, L, rt, d: int, took: np.ndarray, out: dict[str, float], mixes: dict[str, tuple]):
        """The day's heat: each routed boundary's pair, every boundary's heat in, each outlet's heat onto its route,
        RAS's in, out and remainder; the day's temperatures to the outputs."""
        from hecras_bmi.wq import Bc

        b = self.bmi
        held = np.asarray(b.get_value_ptr(WQ_BND_TEMP), float)
        window = Bc.read(Path(b.run_dir) / "wq" / f"{b.project}.bc{b.plan}")   # what the engine read today
        series = {s.label: s for s in window.series() if s.label.startswith("Water Temperature at: ")}
        labels = self.labels
        lat = {s.label: s for s in window.series() if s.label.startswith("Lateral ")}
        for route, (lab, q) in self.lat_q.items():   # the engine read the day's flow the hydraulics took
            from hecras_bmi.wq import value12
            pts = {str(v).strip() for _, v in lat[lab].pairs(window.lines)}
            if pts != {value12(q).strip()}:
                raise AssertionError(f"day {d}: route {route}: the engine's .bc## lateral {lab!r} holds {sorted(pts)}, "
                                     f"not today's {q!r} m3 s-1")
        heat_in = 0.0
        for route, (sent, j, mix, own) in sorted(mixes.items()):
            got = float(took[self.boundary[route]])
            t = own if math.isnan(mix) else float(held[j])
            if not math.isnan(mix):   # the engine read the mix the routes made, constant over the day
                pts = {v for _, v in series[labels[j]].pairs(window.lines)}
                if len(pts) != 1 or abs(float(pts.pop()) - t) > 1e-9:
                    raise AssertionError(f"day {d}: route {route}: the engine's .bc## doesn't hold today's mix {t!r} C")
            taken = got * t
            r = f"route:{route}:"
            L.enter(r + "heat_sent", sent)
            L.enter(r + "heat_taken", taken)
            L.enter(r + "heat_rounding", sent - taken)
            want = rt.req.get(route, 0.0)   # the water's rounding at the temperature, and the temperature's 7 digits
            bound = abs(t) * rounding_bound(want / DAY, self.field(route)) + HEAT_ROUNDING * abs(sent) + 1e-3 * max(abs(t), 1.0)
            L.enter(r + "heat_rounding_excess", max(abs(sent - taken) - bound, 0.0))
            heat_in += taken
        routed = {self.boundary[r] for r in self.routes}
        for i, n in enumerate(self.flow_names):
            if i not in routed:   # the plan's own water at its own temperature, from outside the run [A]
                h = float(took[i]) * float(self.own_mean[self.tb_of[i], d])
                L.enter(f"ras:boundary:{n}:own_heat", h)
                heat_in += h
        times, values = b.wq_series()
        day0 = dt.datetime.combine(self.start, dt.time())
        w = csv.writer(self._sub)
        for t, row in zip(times, values):
            when = (day0 + dt.timedelta(seconds=float(t))).isoformat(timespec="minutes")
            w.writerow([when, *map(repr, row.tolist())])
        state = np.asarray(b.get_value_ptr(WQ_TEMP), float)
        csv.writer(self._daily).writerow([str(self.start + dt.timedelta(days=d)), *map(repr, state.tolist())])
        heat_out = 0.0
        for x, (_, route) in self.outlets.items():
            tc = float(np.mean(values[:, self.outlet_cell[x]]))   # the day's mean in the cell above it [A]
            self.day_out[x] = tc
            h = out[x] * tc
            L.enter(f"ras:outlet:{x}:heat", h)
            L.enter(f"route:{route}:heat_m3C", h)
            L.enter(f"route:{route}:heat_m3", out[x])
            heat_out += h
        L.enter("ras:heat:in", heat_in)
        L.enter("ras:heat:out", heat_out)
        L.enter("ras:heat:remainder", heat_in - heat_out)

    def field(self, route: str) -> float:
        """A routed boundary's value in its eight characters is in units of this many m3 s-1: cfs in the .b##, the
        plan's flow unit for a 2D boundary line."""
        bd = self.bmi._bnd["flow"][self.boundary[route]]
        return CFS if bd.b_header else self.bmi.units.flow

    def outlet_temperature(self, section: str) -> float:
        """The day's mean water temperature in the cell above an outlet section, deg C (NaN without temperature)."""
        return self.day_out.get(section, math.nan)

    def check_route(self, route: str) -> int:
        if route not in self.boundary:
            raise KeyError(f"route {route!r}: [hecras] boundaries names {sorted(self.boundary)}; give the flow boundary "
                           "a short name there")
        self.routes.add(route)
        return self.boundary[route]

    def day(self, L, rt, d: int) -> dict[str, float]:
        """Set the day's routes as their boundaries' flows, run HEC-RAS's day, book it; each outlet's volume (m3)."""
        b = self.bmi
        mixes = self._set_temperatures(L, rt, d) if self.temperature else {}
        idx, q = [], []
        for route in sorted(self.routes):
            i = self.boundary[route]
            idx.append(i)
            q.append(rt.req.get(route, 0.0) / DAY / self.b_corr[self.boundary[route]])
        if idx:
            b.set_value_at_indices(FLOW, np.array(idx), np.array(q))
        b.update()
        took = (np.asarray(b.get_value_ptr(BOUNDARY_VOLUME), float) * self.b_corr if self.flow_names
                else np.zeros(0))
        for route in sorted(self.routes):
            r = f"route:{route}:"
            want = rt.req.get(route, 0.0)
            got = float(took[self.boundary[route]])
            L.enter(r + "requested", want)
            L.enter(r + "delivered", got)
            L.enter(r + "rounding", want - got)
            L.enter(r + "rounding_excess", max(abs(want - got) - rounding_bound(want / DAY, self.field(route)) - 1e-3, 0.0))
        routed = {self.boundary[r] for r in self.routes}
        for i, n in enumerate(self.flow_names):
            if i not in routed:  # the plan's own series: water from outside the run
                L.enter(f"ras:boundary:{n}:own", float(took[i]))
        inflow = float(took.sum())

        xs = np.asarray(b.get_value_ptr(XS_VOLUME), float) if self.sections else np.zeros(0)
        out = {}
        for x, (i, route) in self.outlets.items():
            v = float(xs[i])
            L.enter(f"ras:outlet:{x}", v)
            rt.request(route, v)
            out[x] = v
        interflow = float(np.nansum(b.get_value_ptr(INTERFLOW))) if self.has_interflow else 0.0
        sa = float(np.nansum(b.get_value_ptr(SA_VOLUME))) if self.has_sa else 0.0
        dsa = math.nan if (self.has_sa and self._sa is None) else sa - (self._sa or 0.0)
        self._sa = sa
        L.enter("ras:inflow", inflow)
        L.enter("ras:outflow", sum(out.values()))
        L.enter("ras:interflow", interflow)
        L.enter("ras:storage_areas_change", dsa)
        L.enter("ras:reaches:remainder", inflow - sum(out.values()) - interflow - dsa)
        if self.temperature:
            self._book_heat(L, rt, d, took, out, mixes)
        return out

    def stage(self, section: str) -> float:
        return float(self.bmi.get_value_ptr(XS_STAGE)[self.sections.index(section)])

    def flow(self, section: str) -> float:
        return float(self.bmi.get_value_ptr(XS_FLOW)[self.sections.index(section)])

    def declare(self, L):
        for route in sorted(self.routes):
            L.zero(f"route:{route}:rounding_excess", atol=0.0)
            if self.temperature:
                L.pair(f"route:{route}:heat_sent", [f"route:{route}:heat_taken", f"route:{route}:heat_rounding"])
                L.zero(f"route:{route}:heat_rounding_excess", atol=0.0)
        if self.temperature:
            L.pair("ras:heat:in", ["ras:heat:out", "ras:heat:remainder"])

    def finalize(self):
        for f in (getattr(self, "_daily", None), getattr(self, "_sub", None)):
            if f is not None and not f.closed:
                f.close()
        if getattr(self, "bmi", None) is not None:
            self.bmi.finalize()
            self.bmi = None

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
over the day. HEC-RAS holds the value in cfs in eight characters (the .b##, in an SI plan too; hecras-bmi 0.5 converts),
so what it takes is the request rounded there: booked as ``route:ras:<name>:rounding`` (requested = delivered +
rounding), and held to what eight characters in cfs can drop and single precision's 2e-6 of the request
(``rounding_bound``; ``rounding_excess`` stays zero). What it delivered is HEC-RAS's own volume through the
boundary over the day. A flow boundary no route names keeps the plan's own series: its water is booked as coming
from outside the run (``ras:boundary:<HEC-RAS name>:own``).

**Withdrawals** (``[[users]] withdrawal = "ras:<name>"``; hecras-bmi 0.6; docs/design/hec-slots.md, "Withdrawals from
RAS"). A user draws from a lateral inflow as a negative flow, constant over the day, written into the .b## and the
.bc## alike. Neither HEC-RAS nor its water quality engine caps a withdrawal at the river's flow, so the slot does: at
most ``max_share`` (default 0.5 [A]) of yesterday's mean flow at the cross section above the lateral, or that flow
less ``passby_m3s`` (``[hecras] limits``); nothing on the first day, which has no yesterday [A]. What it took is HEC-RAS's own volume through the lateral: requested =
delivered + limited + rounding, and the user's day is scaled by the share delivered, its return held overnight, as
on a SWAT+ intake. One sign per boundary: a lateral users draw from takes no returns. After the day the run stops if
any section's flow over the day (and, with the heat budget, any cell's at any step) ran backwards, or a cell's depth
fell below ``MIN_DEPTH`` [A]: a limit set too loosely. With water temperature the withdrawn water leaves at its
cell's temperature (the engine's own, hecras-bmi 0.6's test 2a), integrated on the engine's steps, onto the route
(``route:ras:<name>:heat_m3C``) and out of RAS's heat (``ras:heat:withdrawn``); a user whose component reads its
intake's temperature gets yesterday's daily mean in that cell [A] (users run before RAS in the day).

**Outlets.** Each cross section in ``outlets`` hands its day's flow volume (HEC-RAS's cumulative volume over the day)
to its route.

**Its balance.** Booked: what came in through the boundaries, what left through the outlets and the groundwater
interflows, and the storage areas' change; the remainder, the reaches' change in storage, isn't reported by HEC-RAS 1D
through hecras-bmi (``ras:reaches:remainder``, not checked; docs/requests.md).

**Water temperature** (``[hecras.temperature]``; hecras-bmi 0.3 or later; docs/design/hec-slots.md, "Water temperature
through HEC-RAS 1D"). Each day HEC-RAS's water quality engine runs on the day's hydraulics from the last midnight's
state. Its weather is the run's one forcing: each met dataset of the plan's ``.bc##`` gets a ``[forcing]`` place's
hourly temperature, humidity (as vapour pressure), shortwave (less ``shade``, the share trees block [A]), cloud, wind
and pressure, written into the run's copy of the ``.bc##`` before the run starts, over the plan's whole simulation as
far as the forcing covers it (so the ``.bc##`` is the same whatever the run's length), and read back to check. A route's
water carries its heat: what users, sites and plants state (``route:<route>:heat_m3C``), and water with none at the
boundary's own temperature in the ``.bc##``, its mean over the day [A]; the boundary takes the day's mix, constant over the
day, or keeps its own series where none of its water has a stated temperature. Heat at the door is paired
(``route:ras:<name>:heat_sent`` = ``:heat_taken`` + ``:heat_rounding``, the rounding bounded). Heat is in m3 C, as
routes carry it. Outputs: each cell's temperature at each day's end (``hecras_temperature.csv``), the engine's
sub-daily output at the ``.bc##``'s output interval (``hecras_temperature_subdaily.csv``) and each outlet's daily mean
(``temperature:ras:<outlet>``).

**RAS's heat budget** (``budget = true``, the default with temperature; hecras-bmi 0.6; docs/design/hec-slots.md,
"RAS's heat split"). The engine writes its output at every step, its heat terms (``q_net`` and its five parts, W m-2)
and its water continuity summary; nothing it computes changes. Each day, from the engine's own numbers on its own
steps: heat in at the upstream end (the summary's inflow times the upstream boundary's temperature, each step) and at
each lateral (its ``.bc##`` flow times its temperature, each step), heat out at each outlet (the cell above it, its
flow times its temperature, each step; onto the outlet's route), the change in stored heat (each cell's volume times
its temperature at the day's ends), the exchange with the air (``q_net`` times each cell's surface area, each step,
over rho c = 4.186e6 J m-3 K-1), the bed (zero: the plan's sediment temperature is off; on is refused, not read yet),
and, under ``Non Conservative`` transport, the heat the engine's water continuity error carries (its error each
step at the reach's volume-weighted temperature [A]; under ``Conservative`` the error changes the temperatures
instead, and none is booked). The residual is what is left, held to a bound set from the Saline-Raisin study's 99 days. The
engine's water is booked too: its cells' volume change against its own inflows, outflows and continuity error. Its
volumes and surface areas are the engine's as hecras-bmi reports them, and the books take what the engine computed
with. ``budget = false`` keeps 0.40's books: boundaries' own heat as the day's water at the series' daily mean, and
each outlet's water at the day's mean temperature in the cell above it [A], with in - out as the remainder.

**The engine's cell length** (``cell_length``; hecras-bmi 0.7). HEC-RAS 7.0.1's water quality engine takes each cell's
length from its cross section's ``ZSTRT`` (a property table's start elevation), not the distance between its cross
sections (hecras-bmi's docs). ``"engine"``, the default, runs HEC-RAS's files as they are, its results byte for byte
HEC-RAS's own; ``"channel"`` has hecras-bmi make the engine take each cell's channel length, in each window's copy of
the plan HDF only. A study chooses; the slot passes it through and books the engine's numbers either way.
"""

from __future__ import annotations

import csv
import datetime as dt
import math
import shutil
from pathlib import Path

import numpy as np

from ..units import DAY

# hecras-bmi's names (0.13.1): a total over the update is the last-update_time_integral_of its rate
FLOW = "boundary_water__volume_flow_rate"                                         # m3 s-1 per flow boundary (in, out)
BOUNDARY_VOLUME = "boundary_water__last-update_time_integral_of_volume_flow_rate"   # m3 per flow boundary
XS_VOLUME = "channel_water_x-section__last-update_time_integral_of_volume_flow_rate"   # m3 per cross section
XS_STAGE = "channel_water_surface__elevation"                                     # m
XS_FLOW = "channel_water_x-section__volume_flow_rate"                             # m3 s-1
SA_VOLUME = "storage-area_water__volume"                                          # m3
# m3 over the update, positive into the ground
INTERFLOW = "groundwater-interflow_water__last-update_time_integral_of_volume_flow_rate"
# HEC-RAS's 2D cells (hecras-bmi 0.11): water added to a cell (carried on the plan's gridded rain), its surface and depth
ADDED = "model_grid_cell_water~added__volume_flow_rate"          # m3 s-1 per 2D cell (input)
# m3 per 2D cell, over the update, as written
ADDED_VOLUME = "model_grid_cell_water~added__last-update_time_integral_of_volume_flow_rate"
# m per 2D cell over the update: the rain alone, the added water left out (hecras-bmi 0.13)
CELL_RAIN = "atmosphere_water__last-update_time_integral_of_precipitation_leq-volume_flux"
CELL_SURFACE = "model_grid_cell_water_surface__elevation"        # m
CELL_DEPTH = "model_grid_cell_water__depth"                      # m
CELL_AREA = "model_grid_cell__area"                              # m2, each 2D cell's plan area
# m3 per flow boundary: an internal 2D line's cells' inflow from the rest of the area over the update
LINE_IN = "internal-line_water~incoming__last-update_time_integral_of_volume_flow_rate"
DRY_HALVINGS = 6   # a day whose internal line ran a cell dry is run again with the line's take halved, at most this
                   # often, then with none (hecras-bmi's DryLineError; docs/design/ras2d-exchange.md)
FLOAT32_HALF_ULP = 2.0 ** -24
MAX_SHARE = 0.5  # a withdrawal's default limit: this share of yesterday's mean flow above its lateral [A]
MIN_DEPTH = 0.01  # m: with a withdrawal, the shallowest a water quality cell may run before the run stops [A]
ROUNDING = 2e-6  # HEC-RAS's single precision: the rounding allowed, relative, beside the .b##'s eight characters
CFS = 0.028316846592  # m3 s-1 in a cubic foot a second, exactly
# what an eight-character field in cfs can drop (hecras-bmi writes the most decimals that fit, six at most): half a
# unit in the sixth decimal below 1 cfs, and at most five parts in a million above it (a negative value's sign takes
# a character)
FIELD_ABS = 5e-7 * CFS
FIELD_REL = 5e-6


def rounding_bound(q: float) -> float:
    """The most a day's volume (m3) at a constant ``q`` (m3 s-1) may lose to HEC-RAS's writing it: what an
    eight-character field in cfs in the .b## can drop (``FIELD_ABS``, ``FIELD_REL``; 681 gpm, 0.0429644 m3 s-1, is
    1.517273 cfs, a relative 3e-7), and single precision (2e-6 of it), over the day. A 2D boundary line's flow is
    single precision in the plan HDF, within the same bound."""
    return (FIELD_ABS + (FIELD_REL + ROUNDING) * abs(q)) * DAY


# HEC-HMS's day volume (its FLOW-CUMULATIVE) against the trapezoid of its own points: HEC-HMS 4.14 integrates its flow
# as a trapezoid (hechms-bmi 0.3 measured them equal within 7e-16 on five models), so the difference, booked as
# ":shape" (decision 1.2), is held to double precision's rounding with room, relative to the day's volume
SHAPE = 1e-9


def trapezoid(t: np.ndarray, v: np.ndarray) -> float:
    """The integral of (t, v) points, linear between them: a series' volume (m3 from m3 s-1 and s)."""
    t, v = np.asarray(t, float), np.asarray(v, float)
    return float(np.sum((v[1:] + v[:-1]) / 2 * np.diff(t)))


def series_rounding_bound(t: np.ndarray, q: np.ndarray) -> float:
    """``rounding_bound`` for a series: what HEC-RAS's writing each point (eight characters in cfs, single precision)
    may drop, integrated as HEC-RAS interpolates the points (m3)."""
    t = np.asarray(t, float)
    return FIELD_ABS * float(t[-1] - t[0]) + (FIELD_REL + ROUNDING) * trapezoid(t, np.abs(np.asarray(q, float)))


def interval_seconds(text: str) -> float:
    """A HEC-RAS interval as the plan HDF writes it (``1HOUR``, ``15MIN``, ``1DAY``, ``30SEC``), in seconds."""
    import re
    m = re.fullmatch(r"\s*(\d+)\s*(SEC|MIN|HOUR|DAY|WEEK)\s*", str(text).upper())
    if not m:
        raise ValueError(f"HEC-RAS interval {text!r} isn't one this reads (n SEC, MIN, HOUR, DAY or WEEK)")
    return int(m.group(1)) * {"SEC": 1, "MIN": 60, "HOUR": 3600, "DAY": 86400, "WEEK": 604800}[m.group(2)]


def mix_points(q: np.ndarray, own: np.ndarray, heat: float, water: float) -> np.ndarray:
    """A boundary's temperature at each point of a series (decision 1.3): the water stated with its heat comes at its
    constant rate (``heat`` m3 C and ``water`` m3 over the day), the rest of the flow ``q`` (m3 s-1) at the boundary's
    own temperature then (``own``, deg C); where the flow is nothing, its own."""
    q, own = np.asarray(q, float), np.asarray(own, float)
    out = own.copy()
    pos = q > 0
    if water <= 0:
        return out
    out[pos] = (heat / DAY + (q[pos] - water / DAY) * own[pos]) / q[pos]
    return out


def step_heat(t0: float, steps: int, q: tuple, temperature: tuple, stated: tuple = (0.0, 0.0)) -> float:
    """Heat through a boundary over a day on the water quality engine's ``steps`` steps from ``t0`` (s), m3 C: at each
    step's middle, the flow (``q``, (times, m3 s-1), linear between points) times the temperature (``temperature``,
    (times, deg C)), times the step. With ``stated`` = (heat m3 C, water m3) the flow's stated part carries that heat at
    its constant rate and the rest the temperature given (the routes' heat sent)."""
    dt = DAY / steps
    mid = t0 + (np.arange(steps) + 0.5) * dt
    qm = np.interp(mid, *q)
    tm = np.interp(mid, *temperature)
    heat, water = stated
    return float(heat + np.sum((qm - water / DAY) * tm) * dt) if water > 0 else float(np.sum(qm * tm) * dt)


WQ_TEMP = "channel_water__temperature"                       # deg C per water quality cell, the state at the day's end
WQ_BND_TEMP = "boundary_water__temperature"                  # deg C per temperature boundary (input)
WQ_VOL = "channel_water__volume"                             # m3 per water quality cell, the engine's, at the day's end
HEAT_ROUNDING = 1e-6  # the temperature's seven digits in the .bc## (5e-8 relative), with room, beside the water's
# each met series of the .bc## from the [forcing] place's column (the .bc holds deg C, mb, W m-2, a fraction, m s-1)
MET_COLUMNS = {"Air Temperature": "temperature", "Humidity": "humidity", "Short Wave": "shortwave",
               "Cloudiness": "cloud", "Wind Speed": "wind", "Barometric Pressure": "pressure"}
# RAS's heat budget (budget = true): the energy budget's heat terms the engine writes, W m-2, positive into the water;
# q_net is the sum of the other five (hecras-bmi 0.6, docs/water-quality.md)
SURFACE = ("q_net", "q_solar0", "q_longwave_down", "q_longwave_up", "q_latent", "q_sensible")
RHO_C = 4.186e6   # J m-3 K-1, water (docs/design/hec-slots.md: heat in m3 C times rho c is joules)
# the residual of RAS's heat budget, at most this share of the day's heat in: twice the largest day's on the
# Saline-Raisin study's 99-day baseline and dewatering runs (3.72e-3 of the day's heat in, Jul 24, 2025, dewatering;
# decision 5.1; docs/design/hec-slots.md, "RAS's heat split")
HEAT_RESIDUAL = 7.5e-3
# the engine's water books: its summary prints each step's volumes to four significant digits at least, and its cells'
# volumes are its binary output's (within 6.6e-5 of the summary's own: hecras-bmi's docs); what that can leave over a
# day, as a share of the water through the reach
WATER_PRINT = 5e-4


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


def met_days(plan: Path, start: dt.date, days: int, tables) -> int:
    """The days of weather written into the .bc##: the plan's whole simulation as far as every met place's forcing
    covers it (held from its last hour past that), and at least the run's days. So the .bc## is the same for every
    run of the plan on the same forcing, whatever its length: a run saved after some days and restarted reads the
    weather the unbroken run read (hecras-bmi's ``load_state`` checks it), and a run's last window reads the
    weather after its end that the engine reaches into, not a value held."""
    import h5py

    with h5py.File(plan, "r") as h:
        v = h["Plan Data/Plan Information"].attrs["Simulation End Time"]
    end = dt.datetime.strptime((v.decode() if isinstance(v, bytes) else v).strip(), "%d%b%Y %H:%M:%S")
    first = dt.datetime.combine(start, dt.time())
    plan_days = math.ceil((end - first) / dt.timedelta(days=1) - 1e-9)
    covered = min(((tb.times[-1] - first) // dt.timedelta(hours=1)) // 24 for tb in tables)   # whole days, + 1 hour
    return max(days, min(plan_days, covered))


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


def series_at(pairs: list[tuple[float, float]], days: np.ndarray) -> np.ndarray:
    """A .bc## series' (day, value) points at ``days``: linear between them and held beyond, as the engine reads it."""
    d = np.array([p[0] for p in pairs], float)
    v = np.array([p[1] for p in pairs], float)
    return np.interp(days, d, v)


def lateral_heat(flow: list[tuple[float, float]], temperature: list[tuple[float, float]], day: int,
                 steps: int) -> tuple[float, float]:
    """A lateral's water (m3) and heat (m3 C) over the run's day ``day`` on the engine's ``steps`` steps: its .bc##
    flow times its .bc## temperature at each step's middle, times the step. The flow series is linear between its
    points, so its water is exact; the heat is the midpoint rule on the steps (to the step squared)."""
    dt = DAY / steps
    mid = day + (np.arange(steps) + 0.5) * dt / DAY
    q = series_at(flow, mid)
    return float(q.sum() * dt), float((q * series_at(temperature, mid)).sum() * dt)


def surface_heat(flux: np.ndarray, area: np.ndarray, dt: float) -> float:
    """Heat through the water's surface, m3 C: a flux (W m-2 at each step and cell, positive into the water) times
    each cell's surface area (m2) at that step, times the step (s), over rho c."""
    return float(np.sum(np.asarray(flux, float) * np.asarray(area, float)) * dt / RHO_C)


def water_error_heat(error: np.ndarray, volume: np.ndarray, temperature: np.ndarray, lag: np.ndarray | None = None,
                     lag_at_cells: float = 0.0) -> float:
    """The heat the engine's water continuity error carries under its Non Conservative transport, m3 C: each step's
    error (m3; the engine's cells gained that much more water than its flows brought) at its cells' temperatures.
    The part of it that is the laterals' lag (``lag``, m3 each step: ``lateral_lag``) is at the lateral's own cells
    (``lag_at_cells``, m3 C); the rest at the reach's volume-weighted temperature that step [A]: the engine reports the
    error for the reach, not by cell. (Under Conservative transport the engine's heat follows its flows and the error
    changes its temperatures instead: none is booked.)"""
    v = np.asarray(volume, float)
    t = (v * np.asarray(temperature, float)).sum(axis=1) / v.sum(axis=1)
    rest = np.asarray(error, float) - (0.0 if lag is None else np.asarray(lag, float))
    return float(np.sum(rest * t)) + float(lag_at_cells)


def lateral_lag(lag: np.ndarray, q_bc: np.ndarray, q_rows: np.ndarray, t_lat: np.ndarray,
                t_cells: np.ndarray) -> tuple[np.ndarray, float, float]:
    """The heat of the .bc##'s lateral water that the engine's laterals didn't carry (docs/design/hec-slots.md, "The
    laterals' lag"). ``lag`` (m3, each step) is the engine's own: the .bc##'s laterals' water less its summary's
    lateral water. The hydraulics' volumes take the .bc##'s water, so what the engine's laterals lack shows in its
    continuity error, in the laterals' cells. Which laterals lag, each ``[step, lateral]``: where the .bc##'s flow
    (``q_bc``, m3 s-1, negative a withdrawal) and the hydraulics' rows the engine reads (``q_rows``) differ, in
    proportion to the difference [A: the rows' ramp is not the engine's in size, only in where and when]; in a step
    where no lateral's rows differ from its .bc## there is no lag, and what the summary shows is its printing.
    ``t_lat`` is each lateral's own temperature and ``t_cells`` its cells' (deg C).

    Returns (the lag each step, m3; its heat as the laterals would have brought it, m3 C: an inflow at its own
    temperature, a withdrawal at its cells'; the same water at its cells' temperature, m3 C). The books take the
    first heat out of the boundaries' heat in (``ras:heat:lateral_lag``, its negative) and the second is the lag's
    part of the water error's heat."""
    q_bc, q_rows = np.asarray(q_bc, float), np.asarray(q_rows, float)
    m = np.abs(q_bc - q_rows)
    m[m <= 1e-5 * np.abs(q_bc) + 1e-9] = 0.0       # the rows' single precision against the .bc##'s digits
    total = m.sum(axis=1)
    on = total > 0
    lag = np.where(on, np.asarray(lag, float), 0.0)
    w = np.divide(m, total[:, None], out=np.zeros_like(m), where=on[:, None]) * lag[:, None]
    tc = np.asarray(t_cells, float)
    carried = np.where(q_bc >= 0, np.asarray(t_lat, float), tc)
    return lag, float(np.sum(w * carried)), float(np.sum(w * tc))


def cells_temperature(volume: np.ndarray, temperature: np.ndarray, cells: list[list[int]]) -> np.ndarray:
    """Each group of cells' volume-weighted temperature at each step, ``[step, group]``, deg C."""
    v, t = np.asarray(volume, float), np.asarray(temperature, float)
    out = np.empty((v.shape[0], len(cells)))
    for j, c in enumerate(cells):
        out[:, j] = (v[:, c] * t[:, c]).sum(axis=1) / v[:, c].sum(axis=1)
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
        self.flow_names = b.object_ids(b.get_var_grid(FLOW)) if FLOW in b.get_input_var_names() else []
        unknown = {k: v for k, v in cfg["boundaries"].items() if v not in self.flow_names}
        if unknown:
            raise KeyError(f"[hecras] boundaries {unknown} aren't flow boundaries of the plan; it has "
                           f"{self.flow_names}")
        self.boundary = {f"ras:{k}": self.flow_names.index(v) for k, v in cfg["boundaries"].items()}
        self.sections = b.object_ids(b.get_var_grid(XS_STAGE)) if XS_STAGE in names else []
        if self.sections and not cfg["outlets"]:
            raise ValueError("[hecras] outlets maps each cross section where RAS's water leaves to a route; the plan "
                             "has cross sections (only a plan of 2D flow areas alone may leave it empty: what leaves "
                             "a 2D area isn't routed, docs/design/ras2d-exchange.md)")
        bad = sorted(set(cfg["outlets"]) - set(self.sections))
        if bad:
            raise KeyError(f"[hecras] outlets {bad} aren't cross sections of the plan (river/reach/station)")
        self.outlets = {x: (self.sections.index(x), r) for x, r in cfg["outlets"].items()}
        self.has_sa = SA_VOLUME in names
        self.has_interflow = INTERFLOW in names
        self._sa: float | None = None   # the storage areas' volume at the last midnight (NaN before the first day)
        self.routes: set[str] = set()   # routes into RAS
        self.cell_routes: dict[str, tuple[np.ndarray, np.ndarray]] = {}   # route -> its 2D cells and their shares
        self.cell_names: set[str] = set()   # the 2D links' routes (the driver names them before checking routes)
        self.withdrawals: set[str] = set()   # routes users draw from (the driver names them before checking routes)
        self.lines: dict[str, int] = {}      # withdrawal route on a 2D area's internal line -> its flow boundary
        self.limits = {f"ras:{k}": v for k, v in cfg.get("limits", {}).items()}
        self.above: dict[str, int] = {}      # withdrawal route -> the cross section above its lateral
        self._above: dict[str, float] = {}   # its mean flow there yesterday, m3 s-1
        self.w_cell: dict[str, int] = {}     # withdrawal route -> its water quality cell (with temperature)
        self.day_w: dict[str, float] = {}    # the day's mean temperature in that cell, deg C
        self.temperature = tcfg is not None
        self.budget = False
        self.folder = folder
        import h5py
        with h5py.File(cfg["plan"], "r") as h:   # the plan's output interval: a series' points must fall on it
            v = h["Plan Data/Plan Information"].attrs["Base Output Interval"]
            self.output_interval = interval_seconds(v.decode() if isinstance(v, bytes) else v)
        self.subdaily: dict[str, list[tuple[str, str]]] = {}   # route -> the HEC-HMS outlets' parts handing it points
        self._sub_csv = None                       # hecras_boundaries_subdaily.csv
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
        tables = {n: hourly(t["met"][n][len("forcing:"):]) for n in names}
        span = met_days(plan, start, days, tables.values())
        write_met(bc, {n: met_values(tables[n], start, span, t.get("shade", {}).get(n, 0.0)) for n in names})
        self.bc_path = root / src.name
        bc.write(self.bc_path)
        out = (f'\n[water_quality]\nbc = "{self.bc_path}"\nrunner = "{t.get("runner", "auto")}"\n'
               f'vm = "{t.get("vm", "Windows 11")}"\n')
        for k in ("step",):
            if t.get(k) is not None:
                out += f"{k} = {t[k]}\n"
        out += f'cell_length = "{t.get("cell_length", "engine")}"\n'   # hecras-bmi 0.7: "engine" or "channel"
        for k in ("exe", "kinetics"):
            if t.get(k):
                out += f'{k} = "{t[k]}"\n'
        if t.get("budget", True):   # RAS's heat budget: output only, the state unchanged (hecras-bmi 0.6)
            out += ("pathways = [" + ", ".join(f'"{p}"' for p in SURFACE) + "]\nsummary = true\n"
                    "output_every_step = true\n")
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
        self.own_pairs = [[(d, float(v)) for d, v in own[lab].pairs(bc.lines)] for lab in labels]
        self.own_mean = np.array([daily_means(pr, self.days) for pr in self.own_pairs])   # boundary x day, deg C
        step = self.cfg["temperature"].get("step") or float(bc.get("Max time step(sec)"))
        self.wq_steps = round(DAY / float(step))   # the engine's steps a day (its fixed step)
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
        # each routed boundary's lateral flow series in the .bc##, which hecras-bmi writes a lateral's flow into (the
        # water quality engine takes a lateral's water from there); None for an upstream inflow
        lats = layout(bc).laterals
        self.lateral: dict[int, str | None] = {}
        for i, n in enumerate(self.flow_names):
            loc = self.labels[self.tb_of[i]].split(": ", 1)[1]
            hits = [x for x in lats if x.split(": ", 1)[1] == loc]
            if len(hits) > 1:
                raise ValueError(f"[hecras.temperature] flow boundary {n!r}: {len(hits)} lateral series at {loc!r} "
                                 "in the .bc##")
            self.lateral[i] = hits[0] if hits else None
        self._daily = open(folder / "hecras_temperature.csv", "w", newline="")
        self._sub = open(folder / "hecras_temperature_subdaily.csv", "w", newline="")
        csv.writer(self._daily).writerow(["date", *self.cells])
        # each sub-daily row is the engine's average over the output interval ending at its time
        csv.writer(self._sub).writerow(["time_end", *self.cells])
        # the .bc##'s output interval, s: the sub-daily rows, also when the engine writes every step for the budget
        self.out_every = round(float(bc.get("Output Interval")) * DAY, 3)
        self.budget = bool(self.cfg["temperature"].get("budget", True))
        if self.budget:
            self._start_budget(folder, bc)

    def _start_budget(self, folder: Path, bc):
        """RAS's heat budget (docs/design/hec-slots.md, "RAS's heat split"): one reach with one upstream end (the
        engine's summary gives the reaches' inflow, not each end's), the bed off, each lateral's own series, the
        state the first day starts from, and the output files."""
        import h5py
        from hecras_bmi.wq import layout

        lay = layout(bc)
        reaches = sorted({(r, rc) for r, rc, _ in lay.face_loc})
        ends = [i for i in range(len(self.flow_names)) if self.lateral[i] is None]
        if len(reaches) != 1 or len(ends) != 1:
            raise ValueError(f"[hecras.temperature] budget: the plan has {len(reaches)} reaches and {len(ends)} flow "
                             "boundaries that aren't lateral inflows; RAS's heat budget is built for one reach with "
                             "one upstream end (the engine's summary gives the reaches' inflow together, not each "
                             "end's). Set budget = false for 0.40's books (docs/design/hec-slots.md)")
        self.upstream = ends[0]
        self.layout = lay
        kinetics = self.cfg["temperature"].get("kinetics")
        src = Path(self.cfg["plan"])
        with h5py.File(src, "r") as h:
            if "Event Conditions/Water Quality" not in h and kinetics:
                src = Path(kinetics)
        with h5py.File(src, "r") as h:
            libs = h.get("Event Conditions/Water Quality/Kinetics Libraries")
            on = []
            for g in (libs.values() if libs is not None else []):
                if "Constituent Questions" in g:
                    for name, value in g["Constituent Questions"][()]:
                        if name.decode().strip() == "Sediment Temperature" and value.decode().strip().lower() == "true":
                            on.append(g.name)
        if on:
            raise NotImplementedError(f"[hecras.temperature] budget: the plan's kinetics have sediment temperature on "
                                      f"({on}); the engine's bed exchange isn't read yet, so it would sit unbooked in "
                                      "the residual. Set budget = false, or see docs/requests.md (hecras-bmi 8)")
        # the engine's transport: Non Conservative carries its water error's heat at the cells' temperatures,
        # Conservative carries heat with its flows only (Saline, 99 days: each closes only its own way)
        method = str(bc.get("Transport Method") or "").strip().lower()
        if method not in ("conservative", "non conservative"):
            raise ValueError(f"[hecras.temperature] budget: the .bc##'s Transport Method is {method!r}; the heat "
                             "split is built for Conservative or Non Conservative")
        self.conservative = method == "conservative"
        series = {s.label: s for s in bc.series()}
        pairs = (lambda lab: [(d, float(v)) for d, v in series[lab].pairs(bc.lines)])
        self.own_lateral = {i: (pairs(self.lateral[i]), pairs(self.labels[self.tb_of[i]]))
                            for i in range(len(self.flow_names)) if self.lateral[i] is not None}
        b = self.bmi
        self._t0 = np.asarray(b.get_value_ptr(WQ_TEMP), float).copy()   # the .bc##'s initial conditions
        self._v0: np.ndarray | None = None   # the engine writes no volume at its first window's start
        self._budget = open(folder / "hecras_heat_budget.csv", "w", newline="")
        self._flux = open(folder / "hecras_heat_flux.csv", "w", newline="")
        self.budget_cols = ["in", "out", "stored_change", "surface", "bed", "water_error", "residual",
                            *(f"surface:{p}" for p in SURFACE[1:]), "water_in", "water_out", "water_error_m3",
                            "water_stored_change", "water_residual", "lateral_lag", "water_lateral_lag"]
        csv.writer(self._budget).writerow(["date", *self.budget_cols])
        csv.writer(self._flux).writerow(["date", *self.cells])   # each cell's q_net, the day's mean, W m-2

    def _set_temperatures(self, L, rt, d: int, sub: dict | None = None) -> dict[str, tuple]:
        """Each routed boundary's day: its water's stated heat and the rest at the boundary's own daily mean; the mix
        set as the boundary's temperature, or its own series kept (NaN) where none of the water has one. Returns
        route -> (heat sent, temperature index, the mix or NaN). A subdaily route mixes at each of its points
        (decision 1.3): ``_set_series_temperature``."""
        b = self.bmi
        idx, val, out = [], [], {}
        sub = sub or {}
        for route in sorted(self.routes):
            if route in sub:
                out[route] = self._set_series_temperature(L, rt, d, route, sub[route])
                continue
            j = self.tb_of[self.boundary[route]]
            vol = rt.req.get(route, 0.0)
            own = float(self.own_mean[j, d])
            h_s, v_s = self._stated(L, rt, d, route)
            sent = h_s + (vol - v_s) * own
            mix = sent / vol if (vol > 0 and v_s > 0) else math.nan
            idx.append(j)
            val.append(mix)
            out[route] = (sent, j, mix, own)
        if idx:
            b.set_value_at_indices(WQ_BND_TEMP, np.array(idx), np.array(val))
        return out

    def _stated(self, L, rt, d: int, route: str) -> tuple[float, float]:
        """The heat stated for a route's water today and the water it is for (m3 C, m3), in proportion where less was
        sent than it was stated for."""
        vol = rt.req.get(route, 0.0)
        h_s, v_s = L.today(f"route:{route}:heat_m3C"), L.today(f"route:{route}:heat_m3")
        if not (math.isfinite(h_s) and math.isfinite(v_s)):
            raise ValueError(f"day {d}: route {route}: the heat stated for its water is {h_s!r} m3 C for "
                             f"{v_s!r} m3; HEC-RAS's temperature stops here rather than take it")
        if v_s > vol > 0:
            h_s, v_s = h_s * vol / v_s, vol
        v_s = max(v_s, 0.0) if vol > 0 else 0.0
        return (h_s if v_s > 0 else 0.0), v_s

    def _own_at(self, j: int, seconds: np.ndarray) -> np.ndarray:
        """Temperature boundary ``j``'s own series (the .bc##'s) at times in seconds since the run's start."""
        pr = self.own_pairs[j]
        return np.interp(np.asarray(seconds, float) / DAY, [a for a, _ in pr], [v for _, v in pr])

    def _set_series_temperature(self, L, rt, d: int, route: str, x: dict) -> dict:
        """A subdaily route's temperature at each of its points (decision 1.3): water stated with its heat at its
        constant rate, the rest at the boundary's own series then, set as a series; where none of its water has a
        stated temperature, the boundary keeps its own series (NaN), as a constant route does."""
        j = self.tb_of[self.boundary[route]]
        h_s, v_s = self._stated(L, rt, d, route)
        t = x["t"]
        own = self._own_at(j, d * DAY + t)
        mix = None
        if v_s > 0:
            mix = mix_points(x["q"], own, h_s, v_s)
            self.bmi.set_series(WQ_BND_TEMP, [j], t, mix)
        return {"series": True, "j": j, "stated": (h_s, v_s), "mix": mix}

    def _book_series_heat(self, L, rt, d: int, route: str, x: dict, info: dict, steps: int) -> float:
        """A subdaily route's heat on the engine's steps: sent (the stated heat at its constant rate, the rest of the
        water at the boundary's own series), meant (the points set, flow times temperature, linear between them)
        and taken (the same from the series HEC-RAS read, its .b## and .bc##). sent = taken + rounding (the points'
        eight characters and the temperature's digits, bounded) + mix (the mix's being linear between the points
        where it is a ratio of linear flows: reported). Returns the heat taken."""
        from hecras_bmi.wq import value12

        b, i, j = self.bmi, self.boundary[route], info["j"]
        t0, t = d * DAY, d * DAY + x["t"]
        pr = self.own_pairs[j]
        own = (np.array([a for a, _ in pr]) * DAY, np.array([v for _, v in pr]))
        sent = step_heat(t0, steps, (t, x["q"]), own, stated=info["stated"])
        meant = step_heat(t0, steps, (t, x["q"]), own if info["mix"] is None else (t, info["mix"]))
        qs, ts = b.boundary_series(FLOW, i), b.boundary_series(WQ_BND_TEMP, j)
        if info["mix"] is not None:   # the engine read the mix set, point for point
            got = np.interp(t, ts.times, ts.values)
            want = np.array([float(value12(float(v))) for v in info["mix"]])
            if np.max(np.abs(got - want)) > 1e-6:
                raise AssertionError(f"day {d}: route {route}: the engine's .bc## doesn't hold today's mixed series")
        taken = step_heat(t0, steps, (qs.times, qs.values), (ts.times, ts.values))
        r = f"route:{route}:"
        L.enter(r + "heat_sent", sent)
        L.enter(r + "heat_taken", taken)
        L.enter(r + "heat_rounding", meant - taken)
        L.enter(r + "heat_mix", sent - meant)
        tmax = float(np.max(np.abs(np.interp(t, *own) if info["mix"] is None else info["mix"])))
        bound = (tmax * series_rounding_bound(x["t"], x["q"]) + HEAT_ROUNDING * abs(sent)
                 + 1e-3 * max(tmax, 1.0))
        L.enter(r + "heat_rounding_excess", max(abs(meant - taken) - bound, 0.0))
        return taken

    def _book_heat(self, L, rt, d: int, took: np.ndarray, out: dict[str, float], mixes: dict[str, tuple],
                   sub: dict | None = None):
        """The day's heat: each routed boundary's pair, every boundary's heat in, each outlet's heat onto its route,
        RAS's in, out and remainder, and with the budget its split; the day's temperatures to the outputs."""
        from hecras_bmi.wq import Bc, value12

        b = self.bmi
        held = np.asarray(b.get_value_ptr(WQ_BND_TEMP), float)
        window = Bc.read(Path(b.run_dir) / "wq" / f"{b.project}.bc{b.plan}")   # what the engine read today
        series = {s.label: s for s in window.series() if s.label.startswith("Water Temperature at: ")}
        labels = self.labels
        lat = {s.label: s for s in window.series() if s.label.startswith("Lateral ")}
        flow = np.asarray(b.get_value_ptr(FLOW), float)
        sub = sub or {}
        for route in sorted(self.routes | self.withdrawals):   # the engine read the day's flow the hydraulics took
            i = self.boundary[route]
            lab = self.lateral[i]
            if lab is None or route in sub:   # a series: hecras-bmi reads its .bc## back against its .b##
                continue
            pts = {str(v).strip() for _, v in lat[lab].pairs(window.lines)}
            if pts != {value12(float(flow[i])).strip()}:
                raise AssertionError(f"day {d}: route {route}: the engine's .bc## lateral {lab!r} holds {sorted(pts)}, "
                                     f"not today's {float(flow[i])!r} m3 s-1")
        times, values = b.wq_series()
        eng = self._engine_day(d, times, values, window) if self.budget else None
        heat_in = 0.0
        for route, info in sorted(mixes.items()):
            if route in sub:
                heat_in += self._book_series_heat(L, rt, d, route, sub[route], info,
                                                  eng["steps"] if eng is not None else self.wq_steps)
                continue
            sent, j, mix, own = info
            got = float(took[self.boundary[route]])
            t = own if math.isnan(mix) else float(held[j])
            if not math.isnan(mix):   # the engine read the mix the routes made, constant over the day
                pts = {v for _, v in series[labels[j]].pairs(window.lines)}
                if len(pts) != 1 or abs(float(pts.pop()) - t) > 1e-9:
                    raise AssertionError(f"day {d}: route {route}: the engine's .bc## doesn't hold today's mix {t!r} C")
            taken = got * t   # the flow constant over the day: exact, with the mix or the own series' daily mean
            r = f"route:{route}:"
            L.enter(r + "heat_sent", sent)
            L.enter(r + "heat_taken", taken)
            L.enter(r + "heat_rounding", sent - taken)
            want = rt.req.get(route, 0.0)   # the water's rounding at the temperature, and the temperature's 7 digits
            bound = abs(t) * rounding_bound(want / DAY) + HEAT_ROUNDING * abs(sent) + 1e-3 * max(abs(t), 1.0)
            L.enter(r + "heat_rounding_excess", max(abs(sent - taken) - bound, 0.0))
            heat_in += taken
        routed = {self.boundary[r] for r in self.routes | self.withdrawals}
        for i, n in enumerate(self.flow_names):
            if i in routed:
                continue
            if eng is None:   # the plan's own water at its own temperature, from outside the run: day mean [A]
                h = float(took[i]) * float(self.own_mean[self.tb_of[i], d])
            elif i == self.upstream:   # each step, the engine's inflow at its upstream boundary's temperature
                h = float(np.sum(eng["summary"]["reach_in"] * eng["upstream"]))
            else:                      # each step, the lateral's .bc## flow at its .bc## temperature
                h = lateral_heat(*self.own_lateral[i], d, eng["steps"])[1]
            L.enter(f"ras:boundary:{n}:own_heat", h)
            heat_in += h
        # the sub-daily rows at the .bc##'s output interval (the engine's every step with the budget: the same values
        # at those times, hecras-bmi's docs)
        at = np.abs(times / self.out_every - np.round(times / self.out_every)) < 1e-6
        day0 = dt.datetime.combine(self.start, dt.time())
        w = csv.writer(self._sub)
        for t, row in zip(times[at], values[at]):
            when = (day0 + dt.timedelta(seconds=float(t))).isoformat(timespec="minutes")
            w.writerow([when, *map(repr, row.tolist())])
        state = np.asarray(b.get_value_ptr(WQ_TEMP), float)
        csv.writer(self._daily).writerow([str(self.start + dt.timedelta(days=d)), *map(repr, state.tolist())])
        heat_out = 0.0
        for x, (_, route) in self.outlets.items():
            c = self.outlet_cell[x]
            tc = float(np.mean(values[at, c]))   # the day's mean in the cell above it, at the output interval
            self.day_out[x] = tc
            if eng is None:
                h = out[x] * tc   # [A]
            else:   # each step, the engine's flow out of the cell above it at the cell's temperature
                h = float(np.sum(eng["flow"][:, c] * values[:, c]) * eng["dt"])
            L.enter(f"ras:outlet:{x}:heat", h)
            L.enter(f"route:{route}:heat_m3C", h)
            L.enter(f"route:{route}:heat_m3", out[x])
            heat_out += h
        withdrawn = 0.0
        for route in sorted(self.withdrawals):   # each step, its flow out at its cell's temperature
            c, q = self.w_cell[route], -float(flow[self.boundary[route]])
            self.day_w[route] = float(np.mean(values[at, c]))
            if eng is None:
                h = q * DAY * self.day_w[route]   # [A]: the day's mean at the output interval
            else:
                h = q * float(np.sum(values[:, c])) * eng["dt"]
            L.enter(f"route:{route}:heat_m3C", h)
            L.enter(f"route:{route}:heat_m3", q * DAY)
            withdrawn += h
        L.enter("ras:heat:withdrawn", withdrawn)
        heat_out += withdrawn
        L.enter("ras:heat:in", heat_in)
        L.enter("ras:heat:out", heat_out)
        L.enter("ras:heat:remainder", heat_in - heat_out)
        if eng is not None:
            self._book_budget(L, d, eng, values, state, heat_in, heat_out)
        return eng

    def _engine_day(self, d: int, times: np.ndarray, values: np.ndarray, window=None) -> dict:
        """The engine's day at every step: its cells' hydraulics and heat terms, its water summary, its upstream
        boundary's temperature and its laterals (``_laterals_day``, from ``window``, the .bc## it read), checked to be
        on the same steps as the temperatures."""
        from hecras_bmi.wq import read_output

        b = self.bmi
        th, hyd = b.wq_hydraulics()
        tp, path = b.wq_pathways()
        ts, summ = b.wq_summary()
        n = len(times)
        if n == 0 or not (np.array_equal(th, times) and np.array_equal(tp, times) and np.array_equal(ts, times)):
            raise AssertionError(f"day {d}: the engine's hydraulics, heat terms and summary aren't on the steps of its "
                                 "temperatures (hecras-bmi output_every_step)")
        steps = np.diff(np.concatenate(([d * DAY], times)))
        if abs(times[-1] - (d + 1) * DAY) > 1e-3 or np.max(np.abs(steps - DAY / n)) > 1e-3:
            raise AssertionError(f"day {d}: the engine's {n} steps don't divide the day evenly")
        # the upstream boundary's temperature as the engine took it, each step: its record in the binary output (the
        # BMI reports the cells')
        day0 = dt.datetime.combine(self.start, dt.time())
        o = read_output(Path(b.run_dir) / "wq" / f"{b.project}.wq{b.plan}", self.layout).cut(
            day0 + dt.timedelta(days=d), day0 + dt.timedelta(days=d + 1))
        us = [k for k in o.boundaries if k.endswith("US Boundary")]
        if len(us) != 1 or not np.array_equal(np.round(o.days * DAY, 3) + (o.start - day0).total_seconds(), times):
            raise AssertionError(f"day {d}: the engine's output has upstream boundaries {us}, or other steps")
        return {"steps": n, "dt": DAY / n, "volume": hyd["volume"], "area": hyd["surface_area"], "flow": hyd["flow"],
                "depth": hyd["depth"], "path": path, "summary": summ,
                "upstream": o.boundaries[us[0]][:, o.names.index("Water Temperature")].astype(float),
                "laterals": None if window is None else self._laterals_day(window, n)}

    def _laterals_day(self, window, n: int) -> dict | None:
        """Each lateral of the .bc## the engine read (``window``) at the end of each of its ``n`` steps: the .bc##'s
        flow and temperature, its flow in the hydraulics' rows the engine reads, and its cells (docs/design/
        hec-slots.md, "The laterals' lag"). Found on Saline (S0, Jul 14 and 31, 2025): the engine takes a lateral
        over more than one cell from the hydraulics' ``Flow Lateral`` rows at the plan's output interval, linear
        between them; one within a single cell (a point lateral too) from the .bc## itself. A window's first row is
        the last of the window before (hecras-bmi's start-row carry), so a lateral whose flow changes at midnight
        reaches the engine over the first output interval, while the hydraulics' volumes take it from the start.
        The ramp starts between the row's value and the .bc##'s (on Jul 31 near the row's, on Jul 14 at 0.3 of the
        way from the .bc##'s): the rows say which laterals lag and when, the engine's summary how much."""
        import h5py
        from hecras_bmi.wq import TS, layout

        lay = layout(window)
        if not lay.laterals:
            return None
        b = self.bmi
        ser = {s.label: s for s in window.series()}
        ends = (np.arange(n) + 1) * (DAY / n)   # s from the window's start
        norm = (lambda x: " ".join(str(x).split()))
        river, reach = lay.face_loc[0][0], lay.face_loc[0][1]   # one reach (the budget refuses more)
        prefix = norm(f"{river} {reach}") + " "
        rs = [f[2] for f in lay.face_loc]
        with h5py.File(Path(b.run_dir) / "wq" / f"{b.project}.p{b.plan}.hdf", "r") as h:
            g = h[TS]
            th = np.asarray(g["Time"][()], float) * DAY
            fl = np.asarray(g["Cross Sections/Flow Lateral"][()], float)
            att = g["Cross Sections/Cross Section Attributes"][()]
        col = {}
        for k, a in enumerate(att):
            key = tuple(norm(a[f].decode() if isinstance(a[f], bytes) else a[f]) for f in ("River", "Reach", "Station"))
            col[key] = k
        try:
            cols = [col[(norm(r), norm(rc), norm(st))] for r, rc, st in lay.face_loc]
        except KeyError as e:
            raise AssertionError(f"the hydraulics' cross sections don't hold the water quality face {e}") from None
        if abs(th[0]) > 1e-3 or th[-1] < DAY - 1e-3:
            raise AssertionError(f"the hydraulics the engine read run {th[0]:g} to {th[-1]:g} s, not the window's day")
        q_bc, q_rows, t_lat, cells = [], [], [], []
        for lab in lay.laterals:
            loc = lab.split(": ", 1)[1]
            where = norm(loc)
            if not where.startswith(prefix):
                raise ValueError(f"the .bc##'s lateral {lab!r} isn't on the reach {river}/{reach}")
            a, _, z = where[len(prefix):].partition(" - ")
            if a not in rs or (z and z not in rs):
                raise ValueError(f"the .bc##'s lateral {lab!r}: no water quality face at {a!r} or {z!r}")
            i0 = rs.index(a)
            i1 = rs.index(z) if z else i0 + 1
            tlab = f"Water Temperature at: {loc}"
            if tlab not in ser:
                raise ValueError(f"the .bc##'s lateral {lab!r} has no {tlab!r}: its water would bring no heat")
            qb = series_at([(x, float(v)) for x, v in ser[lab].pairs(window.lines)], ends / DAY)
            q_bc.append(qb)
            q_rows.append(np.interp(ends, th, fl[:, cols[i0:i1]].sum(axis=1)) if i1 - i0 > 1 else qb)
            t_lat.append(series_at([(x, float(v)) for x, v in ser[tlab].pairs(window.lines)], ends / DAY))
            cells.append([c for c, (u, _) in enumerate(lay.cell_faces) if i0 <= u - 1 < i1])
            if not cells[-1]:
                raise ValueError(f"the .bc##'s lateral {lab!r} lies in no water quality cell")
        return {"labels": list(lay.laterals), "q_bc": np.array(q_bc).T, "q_rows": np.array(q_rows).T,
                "t_lat": np.array(t_lat).T, "cells": cells}

    def _book_budget(self, L, d: int, eng: dict, values: np.ndarray, state: np.ndarray, heat_in: float,
                     heat_out: float):
        """RAS's heat split and the engine's water, each day (docs/design/hec-slots.md, "RAS's heat split")."""
        b = self.bmi
        v1 = np.asarray(b.get_value_ptr(WQ_VOL), float).copy()
        v0, t0 = self._v0, self._t0
        stored = float(np.sum(v1 * state) - np.sum(v0 * t0)) if v0 is not None else math.nan
        surface = {p: surface_heat(eng["path"][p], eng["area"], eng["dt"]) for p in SURFACE}
        bed = 0.0   # sediment temperature off (refused on at start)
        s = eng["summary"]
        lat = eng.get("laterals")
        if lat is not None:   # the laterals' lag: their water the engine's laterals didn't carry, in its error
            t_cells = cells_temperature(eng["volume"], values, lat["cells"])
            gap = lat["q_bc"].sum(axis=1) * eng["dt"] - (s["lateral_in"] - s["lateral_out"])   # the engine's own
            lag, lag_heat, lag_at_cells = lateral_lag(gap, lat["q_bc"], lat["q_rows"], lat["t_lat"], t_cells)
        else:
            lag, lag_heat, lag_at_cells = np.zeros(len(s["error"])), 0.0, 0.0
        werr = 0.0 if self.conservative else water_error_heat(s["error"], eng["volume"], values, lag, lag_at_cells)
        residual = heat_in - heat_out + surface["q_net"] + bed + werr - lag_heat - stored
        L.enter("ras:heat:stored_change", stored)
        L.enter("ras:heat:surface", surface["q_net"])
        for p in SURFACE[1:]:
            L.enter(f"ras:heat:surface:{p}", surface[p])
        # q_net is the sum of its parts to the engine's single precision: 2e-4 W m-2 at every step and cell
        L.enter("ras:heat:surface:rounding_bound", 2e-4 * float(np.sum(eng["area"])) * eng["dt"] / RHO_C)
        L.enter("ras:heat:bed", bed)
        L.enter("ras:heat:water_error", werr)
        L.enter("ras:heat:lateral_lag", -lag_heat)
        L.enter("ras:heat:residual", residual)
        bound = HEAT_RESIDUAL * abs(heat_in)
        L.enter("ras:heat:residual_bound", bound)
        L.enter("ras:heat:residual_excess", max(abs(residual) - bound, 0.0) if math.isfinite(residual) else math.nan)
        w_in = float(np.sum(s["reach_in"]) + np.sum(s["lateral_in"]))
        w_out = float(np.sum(s["reach_out"]) + np.sum(s["lateral_out"]))
        w_err = float(np.sum(s["error"]))
        w_stored = float(v1.sum() - v0.sum()) if v0 is not None else math.nan
        w_res = w_in - w_out + w_err - w_stored
        w_bound = WATER_PRINT * (w_in + w_out + float(np.sum(np.abs(s["error"])))) + 1e-4 * float(
            v1.sum() + (v0.sum() if v0 is not None else 0.0))
        L.enter("ras:wq:water:in", w_in)
        L.enter("ras:wq:water:out", w_out)
        L.enter("ras:wq:water_error", w_err)
        L.enter("ras:wq:water:stored_change", w_stored)
        L.enter("ras:wq:water:residual", w_res)
        L.enter("ras:wq:water:residual_bound", w_bound)
        L.enter("ras:wq:water:residual_excess", max(abs(w_res) - w_bound, 0.0) if math.isfinite(w_res) else math.nan)
        # the lag's water (the summary's, in the steps the rows lag), and as the hydraulics' rows would make it
        # (reported beside it, not used: the engine doesn't take the first row as it stands)
        w_lag = float(np.sum(lag))
        L.enter("ras:wq:lateral_lag", w_lag)
        if lat is not None:
            L.enter("ras:wq:lateral_lag_rows", float(np.sum(lat["q_bc"] - lat["q_rows"]) * eng["dt"]))
        row = [heat_in, heat_out, stored, surface["q_net"], bed, werr, residual, *(surface[p] for p in SURFACE[1:]),
               w_in, w_out, w_err, w_stored, w_res, -lag_heat, w_lag]
        csv.writer(self._budget).writerow([str(self.start + dt.timedelta(days=d)), *map(repr, row)])
        csv.writer(self._flux).writerow([str(self.start + dt.timedelta(days=d)),
                                         *map(repr, np.mean(eng["path"]["q_net"], axis=0).tolist())])
        self._v0, self._t0 = v1, state.copy()

    # ---------- HEC-HMS's hydrograph inside the day (docs/design/hec-slots.md, "HEC-HMS's hydrograph into HEC-RAS") ----------
    def take_subdaily(self, hms):
        """The HEC-HMS outlets whose points over the day go to their boundaries (``[hechms] subdaily``): each a routed
        inflow, not a withdrawal; HEC-HMS's interval a whole number of the plan's output intervals (decision 1.1:
        HEC-HMS's own points go across, unresampled, and the water quality engine reads the boundary's flow from the
        hydraulics' output, so it sees the same hydrograph only if every point is an output)."""
        for e in hms.subdaily:
            for route, _ in hms.parts[e]:   # each route the outlet's water goes to, by its share
                if route in self.withdrawals or route not in self.routes:
                    raise ValueError(f"[hechms] subdaily: outlet {e!r} goes to {route!r}, which users draw from; "
                                     "HEC-HMS's hydrograph goes into an inflow")
                self.subdaily.setdefault(route, []).append((e, route))
        if not self.subdaily:
            return
        k = hms.interval / self.output_interval
        if k < 1 - 1e-9 or abs(k - round(k)) > 1e-9:
            raise ValueError(f"[hechms] subdaily: HEC-HMS's interval is {hms.interval:g} s and the HEC-RAS plan writes "
                             f"its output every {self.output_interval:g} s; HEC-HMS's points go across as they are "
                             "(decision 1.1), and the water quality engine reads a boundary's flow from the hydraulics' "
                             "output, so the plan's output interval must divide HEC-HMS's (set the plan's Base Output "
                             "Interval, or HEC-HMS's control interval)")
        self._sub_csv = open(self.folder / "hecras_boundaries_subdaily.csv", "w", newline="")
        cols = [f"flow:{r}" for r in sorted(self.subdaily)]
        if self.temperature:
            cols += [f"temperature:{r}" for r in sorted(self.subdaily)]
        csv.writer(self._sub_csv).writerow(["date", "time", *cols])

    def _series_day(self, rt, d: int, hms: dict) -> dict[str, dict]:
        """Each subdaily route's series for the day: HEC-HMS's points summed over its outlets, plus the route's other
        water (users' returns, outfalls) at its constant rate; and HEC-HMS's day volumes against the trapezoid of
        their points (``:shape``, decision 1.2)."""
        out = {}
        for route, elements in sorted(self.subdaily.items()):
            pts = [hms[e] for e in elements]
            t = pts[0][0]
            if any(not np.array_equal(p[0], t) for p in pts):
                raise AssertionError(f"day {d}: route {route}: HEC-HMS's outlets {elements} aren't on the same points")
            vol = sum(p[2] for p in pts)
            other = (rt.req.get(route, 0.0) - vol) / DAY   # what else the route carries today, m3 s-1
            q = np.sum([p[1] for p in pts], axis=0) + other
            if np.any(q < 0):
                raise ValueError(f"day {d}: route {route}: HEC-HMS's hydrograph goes below zero ({q.min():g} m3 s-1)")
            out[route] = {"t": t, "q": q, "shape": sum(p[2] - trapezoid(p[0], p[1]) for p in pts),
                          "shape_scale": sum(max(abs(p[2]), trapezoid(p[0], np.abs(p[1]))) for p in pts)}
        return out

    def _book_series(self, L, rt, d: int, sub: dict, took: np.ndarray):
        """A subdaily route's water: requested (the routes' day volumes, HEC-HMS's its own) = delivered (HEC-RAS's
        trapezoid of the points as written) + rounding (the points' eight characters in cfs) + shape (HEC-HMS's
        volume against the trapezoid of its points), each held to its bound; and its points to the output file."""
        for route, x in sorted(sub.items()):
            r = f"route:{route}:"
            want, got = rt.req.get(route, 0.0), float(took[self.boundary[route]])
            rounding = want - x["shape"] - got
            L.enter(r + "requested", want)
            L.enter(r + "delivered", got)
            L.enter(r + "rounding", rounding)
            L.enter(r + "rounding_excess", max(abs(rounding) - series_rounding_bound(x["t"], x["q"]) - 1e-3, 0.0))
            L.enter(r + "shape", x["shape"])
            bound = SHAPE * x["shape_scale"] + 1e-9
            L.enter(r + "shape_bound", bound)
            L.enter(r + "shape_excess", max(abs(x["shape"]) - bound, 0.0))
        b, day0 = self.bmi, dt.datetime.combine(self.start, dt.time()) + dt.timedelta(days=d)
        routes = sorted(sub)
        at = d * DAY + sub[routes[0]]["t"]
        cols = []
        for r in routes:   # the points as HEC-RAS read them
            f = b.boundary_series(FLOW, self.boundary[r])
            cols.append(np.interp(at, f.times, f.values))
        if self.temperature:   # the temperature it took there: the mix written, or its own series
            for r in routes:
                ts = b.boundary_series(WQ_BND_TEMP, self.tb_of[self.boundary[r]])
                cols.append(np.interp(at, ts.times, ts.values))
        w = csv.writer(self._sub_csv)
        for k, t in enumerate(sub[routes[0]]["t"]):
            when = day0 + dt.timedelta(seconds=float(t))
            w.writerow([str(day0.date()), when.isoformat(timespec="minutes"), *(repr(float(c[k])) for c in cols)])

    def outlet_temperature(self, section: str) -> float:
        """The day's mean water temperature in the cell above an outlet section, deg C (NaN without temperature)."""
        return self.day_out.get(section, math.nan)

    def mesh(self):
        """The 2D cells: their names (``<2D area>/<index>``), plan areas (m2), and the water surface and depth at the
        last day's end (m; NaN before the first)."""
        b = self.bmi
        if CELL_SURFACE not in b.get_output_var_names():
            raise ValueError("[hecras] the plan has no 2D flow areas")
        return (b.object_ids(b.get_var_grid(CELL_SURFACE)), np.asarray(b.get_value_ptr(CELL_AREA), float),
                np.asarray(b.get_value_ptr(CELL_SURFACE), float), np.asarray(b.get_value_ptr(CELL_DEPTH), float))

    def add_cells(self, route: str, cells: np.ndarray, shared: np.ndarray) -> None:
        """A route that adds water to 2D cells (``ras:cells:<link>``; docs/design/ras2d-exchange.md): its day's water
        spread over ``cells`` by ``shared`` (areas, m2) [A], each cell's share as water added to it over the day. The
        plan must carry gridded rain on those cells' 2D areas, with no infiltration and no precipitation hydrograph
        there (infiltration would take part of the added water and the run couldn't say how much)."""
        if ADDED not in self.bmi.get_input_var_names():
            raise ValueError(f"route {route!r}: water added to HEC-RAS's 2D cells is carried on the plan's gridded "
                             "rain, and this plan has none (or hecras-bmi is older than 0.11)")
        ids = self.mesh()[0]
        areas = sorted({ids[i].rsplit("/", 1)[0] for i in cells})
        import h5py
        with h5py.File(self.cfg["plan"], "r") as h:
            p = h.get("Event Conditions/Meteorology/Precipitation/2D Flow Areas")
            hy = h.get("Event Conditions/Unsteady/Boundary Conditions/Precipitation Hydrographs")
            for a in areas:
                if p is None or a not in p:
                    raise ValueError(f"route {route!r}: 2D area {a!r} has no gridded rain to carry added water")
                if "Infiltration" in h[f"Geometry/2D Flow Areas/{a}"]:
                    raise ValueError(f"route {route!r}: 2D area {a!r} has infiltration, which would take part of the "
                                     "water added to its cells and drop it (docs/design/ras2d-exchange.md, decision 3)")
                if hy is not None and f"2D: {a}" in hy:
                    raise ValueError(f"route {route!r}: 2D area {a!r} has a precipitation hydrograph as well as "
                                     "gridded rain")
        shared = np.asarray(shared, float)
        self.cell_routes[route] = (np.asarray(cells, int), shared / shared.sum())

    def check_route(self, route: str) -> int:
        if route.startswith("ras:cells:"):
            if route not in self.cell_names:
                raise KeyError(f"route {route!r}: water onto HEC-RAS's 2D cells is a 2D link's gain "
                               "([exchange] links, stage = \"mesh\", gain = \"ras:cells:<link>\")")
            return -1
        if route not in self.boundary:
            raise KeyError(f"route {route!r}: [hecras] boundaries names {sorted(self.boundary)}; give the flow boundary "
                           "a short name there")
        if route in self.withdrawals:
            self._check_withdrawal(route)
        else:
            self.routes.add(route)
        return self.boundary[route]

    def _check_withdrawal(self, route: str):
        """A withdrawal's lateral: a lateral inflow (hecras-bmi refuses a negative flow on any other boundary), the
        cross section above it, and with temperature the one water quality cell it lies in; or a 2D area's internal
        line. Checked once: the router checks a route again each day."""
        if route in self.above or route in self.lines:
            return
        i = self.boundary[route]
        name = self.flow_names[i]
        line = self.bmi.internal_line(i) if hasattr(self.bmi, "internal_line") else None
        if line is not None:   # a 2D area's internal line (hecras-bmi 0.12): its limit on its cells' inflow
            if self.temperature:
                raise ValueError(f"route {route!r}: a withdrawal on a 2D line with water temperature isn't built")
            self.lines[route] = i
            self.limits[route] = self.limits.get(route, {"max_share": MAX_SHARE})
            self._above[route] = 0.0   # no yesterday on the first day: nothing taken, all of it limited [A]
            return
        door = ValueError(f"route {route!r}: {name!r} isn't a lateral inflow; a withdrawal draws from a point or "
                          "uniform lateral (a negative flow at an upstream end or a 2D line draws through the model's "
                          "door)")
        if not name.startswith("River: ") or "  Reach: " not in name or "  RS: " not in name:
            raise door
        river, rest = name[len("River: "):].split("  Reach: ", 1)
        reach, rs = rest.split("  RS: ", 1)
        a, _, b_ = (x.strip() for x in rs.partition(" to "))
        loc = f"{river.strip()}/{reach.strip()}"
        if f"{loc}/{a}" not in self.sections:
            raise ValueError(f"route {route!r}: no cross section {loc}/{a} above its lateral to hold its limit to")
        if self.temperature and self.lateral[i] is None:
            raise door
        top = [x for x in self.sections if x.startswith(loc + "/")]
        if not b_ and top and top[0] == f"{loc}/{a}":   # at the reach's first section: its upstream end [A]
            raise door
        self.above[route] = self.sections.index(f"{loc}/{a}")
        if self.temperature:
            lab = self.lateral[i] or ""
            if b_:
                cells = [c for c, cid in enumerate(self.cells) if cid == f"{loc}/{a} - {b_}"]
            else:
                cells = [c for c, cid in enumerate(self.cells) if cid.startswith(f"{loc}/{a} - ")]
            if len(cells) != 1:
                raise ValueError(f"route {route!r}: its lateral {lab or name!r} doesn't lie in one water quality "
                                 "cell; a withdrawal's heat leaves at its cell's temperature, so it must")
            self.w_cell[route] = cells[0]
        self.limits[route] = self.limits.get(route, {"max_share": MAX_SHARE})
        # no 'yesterday' before the first day (HEC-RAS computes its starting flows in its first run): the first day's
        # limit is zero, all of it booked limited [A]
        self._above[route] = 0.0

    def allowed(self, route: str) -> float:
        """The most a withdrawal may take today, m3: its limit on yesterday's mean flow above its lateral, or for a
        2D area's internal line on yesterday's mean inflow to the line's cells from the rest of the area (the stream's
        flow where the line lies)."""
        q, lim = max(self._above[route], 0.0), self.limits[route]
        if "passby_m3s" in lim:
            return max(q - lim["passby_m3s"], 0.0) * DAY
        return lim["max_share"] * q * DAY

    def intake_temperature(self, route: str) -> float:
        """A withdrawal's water temperature for a user's day, deg C: yesterday's daily mean in its cell [A] (users
        run before RAS), or the cell's starting temperature on the first day."""
        if route in self.day_w:
            return self.day_w[route]
        return float(np.asarray(self.bmi.get_value_ptr(WQ_TEMP), float)[self.w_cell[route]])

    def day(self, L, rt, d: int, hms: dict | None = None) -> dict[str, float]:
        """Set the day's routes as their boundaries' flows, run HEC-RAS's day, book it; each outlet's volume (m3).
        ``hms``: each subdaily HEC-HMS outlet's day (HmsSlot.today), whose points go to its boundary as a series."""
        b = self.bmi
        sub = self._series_day(rt, d, hms or {}) if self.subdaily else {}
        mixes = self._set_temperatures(L, rt, d, sub) if self.temperature else {}
        idx, q = [], []
        for route in sorted(self.routes):
            i = self.boundary[route]
            if route in sub:   # HEC-HMS's points and the route's other water, over this update only
                b.set_series(FLOW, [i], sub[route]["t"], sub[route]["q"])
                continue
            idx.append(i)
            q.append(rt.req.get(route, 0.0) / DAY)
        take = {}
        for route in sorted(self.withdrawals):   # a negative lateral, within its limit
            want, cap = rt.req.get(route, 0.0), self.allowed(route)
            take[route] = (want, min(want, cap), cap)
            idx.append(self.boundary[route])
            q.append(-take[route][1] / DAY)
        if idx:
            b.set_value_at_indices(FLOW, np.array(idx), np.array(q))
        if self.cell_routes:   # each 2D route's day over its cells, by their shares
            add = np.zeros(len(np.asarray(b.get_value_ptr(CELL_AREA))))
            for route, (c, w) in self.cell_routes.items():
                np.add.at(add, c, rt.req.get(route, 0.0) / DAY * w)
            b.set_value(ADDED, add)
        dry = self._update_lines(take)
        took = np.asarray(b.get_value_ptr(BOUNDARY_VOLUME), float) if self.flow_names else np.zeros(0)
        if sub:
            self._book_series(L, rt, d, sub, took)
        for route in sorted(self.routes):
            if route in sub:
                continue
            r = f"route:{route}:"
            want = rt.req.get(route, 0.0)
            got = float(took[self.boundary[route]])
            L.enter(r + "requested", want)
            L.enter(r + "delivered", got)
            L.enter(r + "rounding", want - got)
            L.enter(r + "rounding_excess", max(abs(want - got) - rounding_bound(want / DAY) - 1e-3, 0.0))
        withdrawn = 0.0
        for route, (want, asked, cap) in sorted(take.items()):
            r = f"route:{route}:"
            got = -float(took[self.boundary[route]])   # HEC-RAS's own volume through the lateral, out
            L.enter(r + "requested", want)
            L.enter(r + "delivered", got)
            L.enter(r + "shortfall", want - got)
            L.enter(r + "limited", want - asked)
            L.enter(r + "rounding", asked - got)
            L.enter(r + "rounding_excess", max(abs(asked - got) - rounding_bound(asked / DAY) - 1e-3, 0.0))
            L.enter(r + "allowed", cap)
            L.enter(r + "flow_above", self._above[route])
            if route in self.lines:
                L.enter(r + "dry_cut", dry.get(route, 0.0))
            withdrawn += got
        added = 0.0
        if self.cell_routes:
            vol = np.asarray(b.get_value_ptr(ADDED_VOLUME), float)
            rain = np.asarray(b.get_value_ptr(CELL_RAIN), float) * np.asarray(b.get_value_ptr(CELL_AREA), float)
            for route, (c, _) in sorted(self.cell_routes.items()):
                r = f"route:{route}:"
                want, got = rt.req.get(route, 0.0), float(vol[c].sum())
                # each stamp's value single precision before and after the water was added: at most 2^-23 of the
                # water written as the cells' rain over the day (their rain and the added water), plus a millilitre
                # per cell
                bound = 2 * FLOAT32_HALF_ULP * 2 * (float(rain[c].sum()) + got) + 1e-6 * len(c)
                L.enter(r + "requested", want)
                L.enter(r + "delivered", got)
                L.enter(r + "rounding", want - got)
                L.enter(r + "rounding_excess", max(abs(want - got) - bound, 0.0))
                added += got
            L.enter("ras:cells:added", added)
        routed = {self.boundary[r] for r in self.routes | self.withdrawals}
        for i, n in enumerate(self.flow_names):
            if i not in routed:  # the plan's own series: water from outside the run
                L.enter(f"ras:boundary:{n}:own", float(took[i]))
        inflow = float(took.sum()) + withdrawn + added   # what came in; the withdrawals apart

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
        L.enter("ras:withdrawn", withdrawn)
        L.enter("ras:interflow", interflow)
        L.enter("ras:storage_areas_change", dsa)
        L.enter("ras:reaches:remainder", inflow - sum(out.values()) - withdrawn - interflow - dsa)
        eng = None
        if self.temperature:
            eng = self._book_heat(L, rt, d, took, out, mixes, sub)
        if self.withdrawals:
            self._after_withdrawals(d, xs, eng)
        return out

    def _update_lines(self, take: dict[str, tuple[float, float, float]]) -> dict[str, float]:
        """Run the day. A day in which a withdrawal on a 2D area's internal line ran one of its cells dry is refused by
        hecras-bmi (HEC-RAS would book the dry cell's share as taken; ``DryLineError``, nothing advanced): it runs
        again with that line's take halved, at most ``DRY_HALVINGS`` times, then with none. ``take`` is updated to
        what was asked in the end; returns each line's cut, m3 (booked as limited, so the link owes it)."""
        b = self.bmi
        cut = {r: 0.0 for r in self.lines if r in take}
        if not cut:
            b.update()
            return cut
        from hecras_bmi import DryLineError
        for attempt in range(DRY_HALVINGS + 2):
            try:
                b.update()
                return cut
            except DryLineError as e:
                hit = [r for r in sorted(cut) if self.lines[r] in e.dry and take[r][1] > 0]
                if not hit:
                    raise
                for r in hit:
                    want, asked, cap = take[r]
                    new = asked / 2 if attempt < DRY_HALVINGS else 0.0
                    take[r] = (want, new, cap)
                    cut[r] += asked - new
                    b.set_value_at_indices(FLOW, np.array([self.lines[r]]), np.array([-new / DAY]))
        raise RuntimeError("unreachable: a line with no take can't run dry")

    def _after_withdrawals(self, d: int, xs: np.ndarray, eng: dict | None):
        """Each withdrawal's flow above for tomorrow's limit; the run stopped if the river ran backwards or a cell ran
        nearly dry (a limit set too loosely)."""
        for route, k in self.above.items():
            self._above[route] = float(xs[k]) / DAY   # today's mean flow at the section above
        if self.lines:   # each internal line's cells' inflow today
            inflow = np.asarray(self.bmi.get_value_ptr(LINE_IN), float)
            for route, i in self.lines.items():
                self._above[route] = float(inflow[i]) / DAY
        back = [self.sections[k] for k in np.flatnonzero(xs < 0)]
        if back:
            raise RuntimeError(f"day {d}: with withdrawals on, HEC-RAS's flow over the day ran backwards at {back[:5]}: "
                               "a limit set too loosely ([hecras] limits; docs/design/hec-slots.md)")
        if eng is not None:
            bad = sorted({self.cells[c] for c in np.flatnonzero((eng["flow"] < 0).any(axis=0)
                                                                | (eng["depth"] < MIN_DEPTH).any(axis=0))})
            if bad:
                raise RuntimeError(f"day {d}: with withdrawals on, the water quality engine's flow ran backwards or its "
                                   f"depth fell below {MIN_DEPTH} m in cells {bad[:5]} at some step: a limit set too "
                                   "loosely ([hecras] limits; docs/design/hec-slots.md)")

    def stage(self, section: str) -> float:
        return float(self.bmi.get_value_ptr(XS_STAGE)[self.sections.index(section)])

    def flow(self, section: str) -> float:
        return float(self.bmi.get_value_ptr(XS_FLOW)[self.sections.index(section)])

    def declare(self, L):
        for route in sorted(self.cell_names):   # requested = delivered + rounding is the router's (routes.py)
            L.zero(f"route:{route}:rounding_excess", atol=0.0)
        for route in sorted(self.routes):
            L.zero(f"route:{route}:rounding_excess", atol=0.0)
            series = route in self.subdaily
            if series:
                L.pair(f"route:{route}:requested", [f"route:{route}:delivered", f"route:{route}:rounding",
                                                    f"route:{route}:shape"])
                L.zero(f"route:{route}:shape_excess", atol=0.0)
            if self.temperature:
                L.pair(f"route:{route}:heat_sent", [f"route:{route}:heat_taken", f"route:{route}:heat_rounding"]
                       + ([f"route:{route}:heat_mix"] if series else []))
                L.zero(f"route:{route}:heat_rounding_excess", atol=0.0)
        if self.temperature:
            L.pair("ras:heat:in", ["ras:heat:out", "ras:heat:remainder"])
            if self.budget:
                L.pair("ras:heat:surface", [f"ras:heat:surface:{p}" for p in SURFACE[1:]], rtol=0.0,
                       bound="ras:heat:surface:rounding_bound")
                L.zero("ras:heat:residual_excess", atol=0.0)
                L.zero("ras:wq:water:residual_excess", atol=0.0)

    # ---------- saving and restarting (docs/design/hec-slots.md, "Saving and restarting") ----------
    OUTPUTS = {"_daily": "hecras_temperature.csv", "_sub": "hecras_temperature_subdaily.csv",
               "_budget": "hecras_heat_budget.csv", "_flux": "hecras_heat_flux.csv",
               "_sub_csv": "hecras_boundaries_subdaily.csv"}

    def save_state(self, folder: Path) -> None:
        """Everything the slot carries from one day to the next, into ``folder/hecras``: hecras-bmi's own saved run
        (``save_state``), the slot's values (the storage areas' volume, yesterday's flow above each withdrawal, the
        day's temperatures it gives users and outlets, the heat budget's starting volumes and temperatures) and its
        output files so far, which a restart carries on."""
        out = folder / "hecras"
        out.mkdir(parents=True)
        self.bmi.save_state(out / "bmi")
        arrays = {}
        if getattr(self, "_v0", None) is not None:
            arrays["v0"] = np.asarray(self._v0)
        if getattr(self, "_t0", None) is not None:
            arrays["t0"] = np.asarray(self._t0)
        np.savez(out / "slot.npz", sa=np.array([np.nan if self._sa is None else self._sa]),
                 sa_known=np.array([self._sa is not None]), **arrays)
        import json
        (out / "slot.json").write_text(json.dumps({
            "above": {k: float(v).hex() for k, v in self._above.items()},
            "day_w": {k: float(v).hex() for k, v in self.day_w.items()},
            "day_out": {k: float(v).hex() for k, v in getattr(self, "day_out", {}).items()},
            "outputs": sorted(n for k, n in self.OUTPUTS.items() if getattr(self, k, None) is not None)}))
        for k, n in self.OUTPUTS.items():
            f = getattr(self, k, None)
            if f is not None:
                f.flush()
                shutil.copy2(self.folder / n, out / n)

    def restore(self, folder: Path) -> None:
        """Continue a run saved by ``save_state`` (folder is the saved run's): after the slot is set up and its routes
        checked, before the first day. hecras-bmi checks the model is the one saved; the output files carry on from
        where the saved run's stopped."""
        import json
        src = folder / "hecras"
        if not (src / "slot.json").exists():
            raise ValueError(f"the saved state in {folder} has no HEC-RAS slot: it was saved from a run without "
                             "[hecras]")
        meta = json.loads((src / "slot.json").read_text())
        mine = sorted(n for k, n in self.OUTPUTS.items() if getattr(self, k, None) is not None)
        if meta["outputs"] != mine:
            raise ValueError(f"[hecras]: the saved run wrote {meta['outputs']} and this one writes {mine}; a restart "
                             "takes the saved run's settings (temperature, budget, subdaily)")
        self.bmi.load_state(src / "bmi")
        with np.load(src / "slot.npz") as z:
            self._sa = float(z["sa"][0]) if bool(z["sa_known"][0]) else None
            if "v0" in z.files:
                self._v0 = z["v0"].copy()
            if "t0" in z.files:
                self._t0 = z["t0"].copy()
        self._above.update({k: float.fromhex(v) for k, v in meta["above"].items()})
        self.day_w.update({k: float.fromhex(v) for k, v in meta["day_w"].items()})
        if hasattr(self, "day_out"):
            self.day_out.update({k: float.fromhex(v) for k, v in meta["day_out"].items()})
        for k, n in self.OUTPUTS.items():
            f = getattr(self, k, None)
            if f is not None:
                f.close()
                shutil.copy2(src / n, self.folder / n)
                setattr(self, k, open(self.folder / n, "a", newline=""))

    def finalize(self):
        for f in (getattr(self, k, None) for k in ("_daily", "_sub", "_budget", "_flux", "_sub_csv")):
            if f is not None and not f.closed:
                f.close()
        if getattr(self, "bmi", None) is not None:
            self.bmi.finalize()
            self.bmi = None

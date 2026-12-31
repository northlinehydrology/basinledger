"""HEC-HMS in the run, through hechms-bmi (docs/design/hec-slots.md).

HEC-HMS holds the land: its subbasins, and the reaches, junctions, reservoirs, sources and diversions of its basin
model up to where HEC-RAS's domain starts. One update is one day: hechms-bmi runs HEC's own program over the day from
the state it saved at the last midnight, at the control's own interval.

The config::

    [hechms]
    project = "hms/tifton_user/tifton.hms"   # the study's project; the run takes a copy of its folder
    run = "1970 simulation"                  # its simulation run: basin, met model and control
    hms = "/Applications/HEC-HMS-4.14.app"   # HEC-HMS's install; default $HECHMS_HOME
    rain = {"Gage 38" = "forcing:tifton"}    # every precipitation gage the met model reads, from a [forcing] place
    temperature = {"Thermo" = "forcing:tifton"}  # every air temperature gage it reads (snow, Hamon ET), likewise
    et = {"PET" = {file = "weather/eto.csv", column = "tifton"}}  # every ET gage it reads (Specified ET): daily CSV
    outlets = {"Station I" = "ras:butte"}    # every element with nothing downstream, to a route
    recharge = "offsite:deep"                # its aquifer recharge, where the run has no MODFLOW 6 link for it

**The clock.** The control's start must be the run's first midnight, and its end at or past the run's last.

**The rain** is the run's one forcing. Each gage in ``rain`` gets its place's hourly precipitation as its own series,
written into a DSS file in the run's copy (``basinledger_forcing.dss``) before HEC-HMS starts, so HEC-HMS takes a
storm hour by hour (SWMM's way, swmm.write_rain). Every gage the met model reads must be given; each subbasin reads one
gage (Specified Average). Each day each subbasin's ``PRECIP-INC`` is held to its gage's day total.

**Air temperature** is the run's too. Where the met model reads air temperature from gages (``Air Temperature
Method: Gage``, which temperature-index snow and Hamon ET need), every one it reads is given in ``temperature`` and
gets its place's hourly temperature, written the same way as an instantaneous series at each hour's start, with the
hour after the run's last (held from the last hour where the forcing ends there). HEC-HMS's mean air temperature in
each subbasin is kept in the run's series (``air:hms:<subbasin>``).

**ET** is none, monthly evaporation, Hamon (from that temperature), or read from ET gages (``Specified ET``). Where
the met model reads ET gages, every one it reads is given in ``et`` and gets a daily reference ET series (a CSV of
``date`` and a column per place, mm a day: the layout a user's ``reference_et`` reads, a study's gridMET ETo), each
day's value spread evenly over its hours (``v / 24`` mm in each, period-cumulative, stamped at each hour's end, as
the rain), written the same way. Each day each subbasin's ``ET-POTENTIAL`` (``hms:et:<subbasin>:taken``) is held to
its gage's day (``:set``) times its canopy's crop coefficient (``:crop``), which HEC-HMS applies. The other met inputs (pressure, dew point, wind, radiation) aren't
the run's forcing, so a met model reading them is refused.

**Snow.** A subbasin with temperature-index snow keeps water in its pack: its water equivalent and the liquid water
it holds are among the stores whose change is booked (``hms:stores_change``). The pack closes on its own every day:
its change (from the basin file's bands at the start) is the canopy's throughfall less the liquid water reaching the
ground (``hms:snow:<subbasin>:change`` and ``:in_less_out``). Its water is kept in the run's series
(``snow:hms:<subbasin>``, m).

**Routes.** ``hms:<source>`` puts water in through a source whose flow is read from a gage that it alone reads;
``hms:<diversion>`` takes water through a specified-flow diversion with nothing to divert to (the water leaves HEC-HMS),
its gage read by it alone. The day's request is the gage's flow, constant over the day. A source delivers what was
set (its outflow volume over the day); a diversion takes at most its inflow, and what it took is its inflow less its
outflow. A source or diversion no route names reads its own gage: its water is booked as entering or leaving.

**Outlets.** Each element with nothing downstream hands its day's outflow volume to its route: a ``ras:`` boundary
(HEC-RAS's day takes it the same day), ``outfall:`` or ``offsite:``. Nothing leaves silently. An outlet may go to
several routes by share (``{"J-AUS" = {"ras:d1" = 0.25, "ras:d2" = 0.75}}``, the shares summing to 1), as HEC-RAS
spreads land's inflow over diffuse laterals by drainage area: each route but the last takes its share of the day's
volume and the last what they leave, so the parts are the outlet's water (``hms:outlet:<element>:to:<route>``, paired
with ``hms:outlet:<element>``; ``:split_residual``, the sum's rounding, held to zero). HEC-HMS itself runs as unsplit.
Each part reaches its boundary as any routed water does, taking that boundary's own water temperature where no heat is
stated (HEC-HMS's water has none).

**Its hydrograph inside the day** (``subdaily = ["Station I"]``; hechms-bmi 0.3; docs/design/hec-slots.md, "HEC-HMS's
hydrograph into HEC-RAS"). An outlet listed goes to its ``ras:`` boundary as HEC-HMS's own points over the day (its
``FLOW`` at the control's interval, the day's start and end included, not resampled), not as the day's volume at a
constant rate, so a storm's peak reaches HEC-RAS. An outlet split by shares hands each route HEC-HMS's points times
its share, with its part's volume. The volume requested on the route stays HEC-HMS's own over the day
(``FLOW-CUMULATIVE``); the RAS slot books how it differs from the trapezoid of the points.

**Under MODFLOW 6** (``recharge = "modflow6"``; docs/design/mf6-beside-hec.md). The aquifer recharge goes onto
MODFLOW 6's cells the same day (coupling/recharge.py's ``HmsRecharge``), and groundwater layer 2 is a pass-through:
its outflow to baseflow is booked each day (``hms:gw2:outflow``) and held, over the run, to ``layer2_tolerance`` (1%
[A]) of the recharge (``check_run``), since MODFLOW 6's discharge to the streams is the baseflow it would count
twice (hechms-bmi 0.4.0's OUTFLOW-GW-2). Where an older hechms-bmi doesn't report it, it is booked NaN, a warning
says so, and the check isn't made.

**Checks.** Each junction's outflow equals what flows into it, every day (``hms:junctions:residual``, held to zero).
The land column isn't closed: hechms-bmi doesn't report soil evapotranspiration, the groundwater layers' outflows or
water in transit in transforms, baseflow reservoirs and reaches (docs/requests.md). The terms it reports are booked,
and the remainder is ``hms:land:remainder``, not checked.
"""

from __future__ import annotations

import datetime as dt
import math
import shutil
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..config import outlet_parts
from ..forcing import daily_reference_et
from ..units import DAY

# hechms-bmi's names (0.6.0): a depth over the update is the last-update_time_integral_of its rate
FLOW_IN = "boundary_water__volume_flow_rate"                    # m3 s-1 per flow gage a source reads
DEMAND = "channel_water__diversion_demand_volume_flow_rate"     # m3 s-1 per flow gage a specified diversion reads
VOLUME = "element_water~outgoing__last-update_time_integral_of_volume_flow_rate"   # m3 per element, over the update
RATE = "element_water~outgoing__volume_flow_rate"               # m3 s-1 per element, at the update's end
PRECIP = "atmosphere_water__last-update_time_integral_of_precipitation_leq-volume_flux"   # m per subbasin
RECHARGE = "soil_water_sat-zone_top__last-update_time_integral_of_recharge_volume_flux"   # m per subbasin, leaving it
ET = ("land_vegetation_canopy_water__last-update_time_integral_of_evaporation_volume_flux",
      "land_surface_depression_water__last-update_time_integral_of_evaporation_volume_flux",
      "soil_water__last-update_time_integral_of_evapotranspiration_volume_flux")
STORES = ("land_vegetation_canopy_water__depth", "land_surface_depression_water__depth", "soil_water__depth",
          "groundwater_layer~first_water__depth", "groundwater_layer~second_water__depth",
          "snowpack__liquid-equivalent_depth", "snowpack_water~liquid__depth")   # the pack: frozen, and liquid held
# m per subbasin, over the update
POTENTIAL = "land_surface_water__last-update_time_integral_of_potential_evapotranspiration_volume_flux"
AIR = "atmosphere_bottom_air__last-update_time_average_of_temperature"   # degC per subbasin, the update's mean
SNOWPACK = ("snowpack__liquid-equivalent_depth", "snowpack_water~liquid__depth")   # m per subbasin
# m per subbasin over the update: onto the pack, and the liquid reaching the ground
THROUGHFALL = "land_vegetation_canopy_water__last-update_time_integral_of_throughfall_volume_flux"
DRAINAGE = "land_surface_water__last-update_time_integral_of_rain-and-snowmelt_volume_flux"
# groundwater layer 2's outflow to baseflow (OUTFLOW-GW-2), m per subbasin over the update: held near zero when
# MODFLOW 6 owns the aquifer (layer 2 a pass-through; docs/design/mf6-beside-hec.md, decision 2). hechms-bmi reports
# it from its release with the layers' terms; before, the check is booked NaN and not made.
LAYER2_OUT = "groundwater_layer~second_water~outgoing__last-update_time_integral_of_volume_flux"
RESERVOIR = "reservoir_water__volume"
FORCING_DSS = "basinledger_forcing.dss"
SQ_MILE = 2589988.110336  # m2
KM2 = 1e6


class HmsLayer2Unchecked(UserWarning):
    """HEC-HMS's groundwater layer 2 under MODFLOW 6 with no outflow reported to check its pass-through by."""


@dataclass
class Element:
    kind: str                      # Subbasin, Reach, Junction, Reservoir, Source, Sink, Diversion
    name: str
    downstream: str | None
    area: float = 0.0              # m2, subbasins
    gage: str | None = None        # a source's or diversion's flow gage, when gage-driven
    divert_to: str | None = None   # a diversion's
    snow: float | None = None      # a subbasin's snowpack at the start (temperature-index snow), m over it
    crop: float = 1.0              # a subbasin's canopy's crop coefficient (its potential ET over the met model's)
    upstream: list[str] = field(default_factory=list)


def read_basin(path: Path) -> tuple[dict[str, Element], str]:
    """The basin file's elements, their links and areas (m2), and its unit system."""
    from hechms_bmi.project import blocks, find_block, get_prop

    lines = path.read_text(errors="replace").splitlines()
    units = (get_prop(lines, find_block(lines, "Basin"), "Unit System") or "English").lower()
    area_m2 = KM2 if units == "metric" else SQ_MILE
    out: dict[str, Element] = {}
    for b in blocks(lines):
        if b.kind not in ("Subbasin", "Reach", "Junction", "Reservoir", "Source", "Sink", "Diversion"):
            continue
        e = Element(b.kind, b.name, get_prop(lines, b, "Downstream") or None)
        if b.kind == "Subbasin":
            e.area = float(get_prop(lines, b, "Area") or "nan") * area_m2
            e.snow = _start_pack(lines[b.start + 1: b.end], 0.001 if units == "metric" else 0.0254)
            e.crop = float(get_prop(lines, b, "Crop Coefficient") or 1.0)
        if b.kind in ("Source", "Diversion"):
            method = get_prop(lines, b, "Flow Method") or get_prop(lines, b, "Flow Diverter") or ""
            if method in ("GAGE_FLOW", "Specified"):
                e.gage = get_prop(lines, b, "Flow Gage")
        if b.kind == "Diversion":
            e.divert_to = get_prop(lines, b, "Divert To") or None
        out[b.name] = e
    for e in out.values():
        if e.downstream is not None:
            if e.downstream not in out:
                raise ValueError(f"HEC-HMS element {e.name!r} drains to {e.downstream!r}, which isn't in the basin")
            out[e.downstream].upstream.append(e.name)
    return out, units


def _start_pack(body: list[str], depth_m: float) -> float | None:
    """A subbasin's snowpack at the start from its temperature-index bands: each band's water equivalent and liquid
    water, weighted by its share of the subbasin, m; None without snow."""
    body = [ln.strip() for ln in body]
    if not any(ln.startswith("Begin Snow:") for ln in body):
        return None
    if "Begin Snow: Temperature Index" not in body:
        kind = next(ln for ln in body if ln.startswith("Begin Snow:")).split(":", 1)[1].strip()
        raise ValueError(f"HEC-HMS snow method {kind!r}: temperature-index snow is the one hechms-bmi steps")
    total, band = 0.0, {}
    for ln in body:
        k, _, v = ln.partition(":")
        if k == "Elevation Band":
            band = {}
        elif k in ("Percent of Subbasin", "Snow Water Equivalent", "Liquid Water Content"):
            band[k] = float(v)
        elif k == "End Elevation Band":
            share = band.get("Percent of Subbasin", 0.0) / 100.0
            total += share * (band.get("Snow Water Equivalent", 0.0) + band.get("Liquid Water Content", 0.0))
    return total * depth_m


# the met model's inputs the run's forcing can't give: each must be off
NOT_FORCED = ("Atmospheric Pressure Method", "Dew Point Method", "Wind Speed Method", "Shortwave Radiation Method",
              "Longwave Radiation Method", "Snowmelt Method")
ET_METHODS = ("None", "No Evapotranspiration", "Monthly Evaporation", "Hamon", "Specified ET")   # the run can drive


@dataclass
class Met:
    rain: dict[str, list[str]]           # subbasin -> its precipitation gages
    temperature: dict[str, str]          # subbasin -> its air temperature gage (Air Temperature Method: Gage)
    et: str                              # the ET method
    et_gages: dict[str, str] = field(default_factory=dict)   # subbasin -> its ET gage (Specified ET)


def read_met(path: Path) -> Met:
    """The met model's gages, each subbasin's, and its methods, refusing what the run's forcing can't drive."""
    from hechms_bmi.project import blocks, find_block, get_prop

    lines = path.read_text(errors="replace").splitlines()
    head = find_block(lines, "Meteorology")
    method = get_prop(lines, head, "Precipitation Method") or ""
    if method != "Specified Average":
        raise ValueError(f"the met model's precipitation method is {method!r}; the run's forcing goes into a met "
                         "model where each subbasin reads one gage (Specified Average) (docs/design/hec-slots.md)")
    air = get_prop(lines, head, "Air Temperature Method") or "None"
    if air not in ("None", "Gage"):
        raise ValueError(f"the met model's air temperature method is {air!r}; the run's forcing goes into gages "
                         "(Air Temperature Method: Gage) or none")
    et = get_prop(lines, head, "Evapotranspiration Method") or "None"
    et = next((m for m in ET_METHODS if m.lower() == et.lower()), et)   # HEC-HMS reads the method in any case
    if et not in ET_METHODS:
        raise ValueError(f"the met model's evapotranspiration method is {et!r}; with the run's forcing it is one of "
                         f"{', '.join(ET_METHODS)} (radiation and the other met inputs aren't in the forcing; not "
                         "built)")
    if et == "Hamon" and air != "Gage":
        raise ValueError("the met model computes Hamon ET with no air temperature gage; Hamon takes the run's "
                         "temperature through a gage (Air Temperature Method: Gage)")
    for k in NOT_FORCED:
        v = get_prop(lines, head, k) or "None"
        if v != "None":
            raise ValueError(f"the met model's {k.lower()} is {v!r}; the run's forcing has no such input, so it is "
                             "None (not built)")
    rain, temperature, et_gages = {}, {}, {}
    for b in blocks(lines):
        if b.kind == "Subbasin":
            body = [ln.strip() for ln in lines[b.start + 1: b.end]]
            rain[b.name] = [ln.split(":", 1)[1].strip() for ln in body if ln.startswith("Gage:")]
            if et == "Specified ET":
                e = [ln.split(":", 1)[1].strip() for ln in body if ln.startswith("ET Gage:")]
                if len(e) != 1:
                    raise ValueError(f"the met model's subbasin {b.name!r} names {len(e)} ET gages (Specified ET); "
                                     "one each")
                et_gages[b.name] = e[0]
            t = [ln.split(":", 1)[1].strip() for ln in body if ln.startswith("Temperature Gage Name:")]
            if air == "Gage":
                if len(t) != 1:
                    raise ValueError(f"the met model's subbasin {b.name!r} names {len(t)} air temperature gages; "
                                     "one each")
                temperature[b.name] = t[0]
    return Met(rain, temperature, et, et_gages)


def _label(gage: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in gage).upper()


def write_temperature(prj, gages: dict[str, np.ndarray], start: dt.date, engine) -> None:
    """Each gage's hourly air temperature (degC at each hour's start, the run's hours and the one after) as an
    instantaneous series in the run's copy's FORCING_DSS, the gage pointed there. HEC-HMS takes each hour's mean
    between the stamps at its ends."""
    from hechms_bmi.project import edit_file, hec_minutes

    t0 = dt.datetime.combine(start, dt.time())
    dss = prj.folder / FORCING_DSS
    for g, c in gages.items():
        path = f"/BASINLEDGER/{_label(g)}/TEMPERATURE//1HOUR/FORCING/"
        v = np.asarray(c, np.float64).ravel()
        times = [hec_minutes(t0 + dt.timedelta(hours=i)) for i in range(v.size)]
        engine.write(dss, path, times, [float(x) for x in v], "DEG C", "INST-VAL")
        edit_file(prj.gage_file, "Gage", g, {"Data Source Type": "External DSS", "Filename": FORCING_DSS,
                                             "Pathname": path})


def forcing_temperature(table, start: dt.date, days: int) -> np.ndarray:
    """A place's air temperature at each of the run's hours' starts and at the end of its last (held from its last
    hour where the forcing stops at the run's end), degC: 24 * days + 1 values."""
    t = table.hours("temperature", start, days).ravel()
    end = dt.datetime.combine(start, dt.time()) + dt.timedelta(days=days)
    k = (end - table.times[0]) // dt.timedelta(hours=1)
    after = float(table.columns["temperature"][k]) if k < len(table.times) else float(t[-1])
    return np.append(t, after)


def write_rain(prj, gages: dict[str, np.ndarray], start: dt.date, engine, part: str = "PRECIP-INC") -> None:
    """Each gage's hourly rain (mm in each hour, days x 24) as its own series: period-cumulative, stamped at each hour's
    end, in the run's copy's FORCING_DSS, the gage pointed there. ``part`` "ET-POTENTIAL" for an ET gage's depths."""
    from hechms_bmi.project import edit_file, hec_minutes

    t0 = dt.datetime.combine(start, dt.time())
    dss = prj.folder / FORCING_DSS
    for g, mm in gages.items():
        path = f"/BASINLEDGER/{_label(g)}/{part}//1HOUR/FORCING/"
        v = np.asarray(mm, np.float64).ravel()
        times = [hec_minutes(t0 + dt.timedelta(hours=i + 1)) for i in range(v.size)]
        engine.write(dss, path, times, [float(x) for x in v], "MM", "PER-CUM")
        edit_file(prj.gage_file, "Gage", g, {"Data Source Type": "External DSS", "Filename": FORCING_DSS,
                                             "Pathname": path})


def split_volume(v: float, parts: list[tuple[str, float]]) -> list[float]:
    """An outlet's day volume among its routes: each but the last its share of it, the last what they leave, so the
    parts sum to the volume (to the last bit, but for rounding in the sum, which is booked). One route takes it all."""
    out = [v * w for _, w in parts[:-1]]
    return out + [v - sum(out)]


def et_hours(mm_day: np.ndarray) -> np.ndarray:
    """A daily reference ET (mm a day) spread evenly over each day's hours: ``v / 24`` mm in each, days x 24."""
    v = np.asarray(mm_day, np.float64)
    return np.repeat((v / 24.0)[:, None], 24, axis=1)


def gage_types(prj) -> dict[str, str]:
    """Each gage of the project's gage file, its Gage Type."""
    from hechms_bmi.project import blocks, get_prop

    lines = prj.gage_file.read_text(errors="replace").splitlines() if prj.gage_file.exists() else []
    return {b.name: get_prop(lines, b, "Gage Type") or "" for b in blocks(lines) if b.kind == "Gage"}


def has_warm_start() -> bool:
    """Whether the installed hechms-bmi's ``load_state`` takes ``parameters="own"`` (0.7.0): a warm start that keeps a
    saved state's stores and this run's basin parameters. Read from the signature, not the version."""
    import inspect
    try:
        from hechms_bmi import HecHmsBmi
    except ImportError:
        return False
    return "parameters" in inspect.signature(HecHmsBmi.load_state).parameters


class HmsSlot:
    """HEC-HMS's day in the run: routes in, its outlets onto routes, its checks booked."""

    def __init__(self, cfg: dict, start: dt.date, days: int, folder: Path, hourly, ledger):
        from hechms_bmi import HecHmsBmi
        from hechms_bmi.engine import Engine
        from hechms_bmi.project import Project

        self.cfg, self.start, self.days, self.L = cfg, start, days, ledger
        src = Project.find(cfg["project"])
        root = self.root = folder / "hechms"
        copy = root / "project"
        shutil.copytree(src.folder, copy)
        prj = Project(copy / src.hms.name)
        run = cfg["run"]
        prj.run(run)
        t0, end, minutes = prj.window(run)
        self.interval = 60.0 * minutes   # s, the control's interval: HEC-HMS's points inside the day
        first = dt.datetime.combine(start, dt.time())
        if t0 != first:
            raise ValueError(f"[hechms] the control of run {run!r} starts {t0}; the run's first midnight is {first} "
                             "(a model's time 0 is the run's: docs/design/hec-slots.md, decision 9)")
        if end < first + dt.timedelta(days=days):
            raise ValueError(f"[hechms] the control of run {run!r} ends {end}; the run's {days} days need "
                             f"{first + dt.timedelta(days=days)}")
        self.elements, self.units = read_basin(prj.basin_file(run))

        # outlets: every element with nothing downstream, to a route
        ends = sorted(e.name for e in self.elements.values() if e.downstream is None)
        missing, extra = sorted(set(ends) - set(cfg["outlets"])), sorted(set(cfg["outlets"]) - set(ends))
        if missing or extra:
            raise ValueError(f"[hechms] outlets: elements with nothing downstream are {ends}; "
                             + (f"{missing} aren't given a route" if missing else "")
                             + ("; " if missing and extra else "")
                             + (f"{extra} aren't outlets" if extra else "")
                             + " (nothing leaves HEC-HMS silently: docs/design/hec-slots.md, decision 2)")
        self.outlets = dict(cfg["outlets"])
        self.parts = {e: outlet_parts(v) for e, v in self.outlets.items()}   # outlet -> [(route, share)]
        self.subdaily = list(cfg.get("subdaily") or [])   # outlets whose points over the day go to HEC-RAS
        # (outlet, route) -> (s from the day's start, m3 s-1, m3): each part of a subdaily outlet's day
        self.today: dict[tuple[str, str], tuple[np.ndarray, np.ndarray, float]] = {}

        # the rain and air temperature: every gage the met model's subbasins read, from the run's forcing
        met = read_met(prj.met_file(run))
        self.met = met.rain
        read = sorted({g for gs in self.met.values() for g in gs})
        given = set(cfg["rain"])
        if given != set(read):
            raise ValueError(f"[hechms] rain gives gages {sorted(given)}; the met model's subbasins read {read}: every "
                             "gage from the run's one forcing (docs/design/hec-slots.md, decision 4)")
        several = {s: gs for s, gs in self.met.items() if len(gs) != 1}
        if several:
            raise ValueError(f"[hechms] subbasins {several} read other than one gage; not built")
        self.thermo = met.temperature
        read = sorted(set(self.thermo.values()))
        given = set(cfg.get("temperature") or {})
        if given != set(read):
            raise ValueError(f"[hechms] temperature gives gages {sorted(given)}; the met model's subbasins read "
                             f"{read or 'none'} (Air Temperature Method: {'Gage' if read else 'None'}): every gage "
                             "from the run's one forcing")
        self.et_gage = met.et_gages
        read = sorted(set(self.et_gage.values()))
        given = set(cfg.get("et") or {})
        if given != set(read):
            raise ValueError(f"[hechms] et gives gages {sorted(given)}; the met model's subbasins read "
                             f"{read or 'none'} (Evapotranspiration Method: {met.et}): every ET gage from a daily "
                             "reference ET series")
        types = gage_types(prj)
        wrong = {g: types.get(g) for g in read if (types.get(g) or "").lower() != "evapotranspiration"}
        if wrong:
            raise ValueError(f"[hechms] the met model's ET gages {wrong} aren't of Gage Type Evapotranspiration in "
                             f"{prj.gage_file.name}")
        self.rain_mm = {g: hourly(v[len("forcing:"):]).hours("precipitation", start, days)
                        for g, v in cfg["rain"].items()}
        self.temp_c = {g: forcing_temperature(hourly(v[len("forcing:"):]), start, days)
                       for g, v in (cfg.get("temperature") or {}).items()}
        self.et_mm = {g: et_hours(daily_reference_et(r["file"], r["column"], start, days))
                      for g, r in (cfg.get("et") or {}).items()}
        if self.rain_mm or self.temp_c or self.et_mm:
            eng = Engine(cfg["hms"], cfg.get("runner", "auto"), mounts=[copy], heap=cfg.get("heap", "2g"))
            try:
                write_rain(prj, self.rain_mm, start, eng)
                write_temperature(prj, self.temp_c, start, eng)
                write_rain(prj, self.et_mm, start, eng, part="ET-POTENTIAL")
            finally:
                eng.close()

        # the wrapper, on the run's copy
        toml = root / "hechms.toml"
        toml.write_text(f'project = "{prj.hms}"\nrun = "{run}"\nhms = "{cfg["hms"]}"\n'
                        f'runner = "{cfg.get("runner", "auto")}"\nheap = "{cfg.get("heap", "2g")}"\n'
                        f'run_dir = "{root / "run"}"\ntime_step = 86400\n')
        self.bmi = HecHmsBmi()
        self.bmi.initialize(str(toml))
        b = self.bmi
        self._layer2 = LAYER2_OUT in b.get_output_var_names()
        self.names = b.object_ids(b.get_var_grid(VOLUME))
        self.index = {n: i for i, n in enumerate(self.names)}
        self.subbasins = b.object_ids(b.get_var_grid(PRECIP)) if PRECIP in b.get_output_var_names() else []
        self.area = np.array([self.elements[s].area for s in self.subbasins])
        # the flow gages, by the input that sets them
        self.gages = {v: b.object_ids(b.get_var_grid(v)) for v in (FLOW_IN, DEMAND) if v in b.get_input_var_names()}
        self.routes: dict[str, Element] = {}   # route -> its source or diversion
        # the stores before the first day aren't reported (hechms-bmi: NaN until the first update), so the first
        # day's change and remainder are NaN, and every day's after
        self._stores: float | None = None
        self._reservoirs: float | None = None
        self._pack = {s: self.elements[s].snow for s in self.snowy}   # m, from the basin file's bands at the start

    def out_routes(self) -> list[str]:
        """Every route the outlets go to, in the config's order."""
        return [r for parts in self.parts.values() for r, _ in parts]

    # ---------- routes ----------
    def check_route(self, route: str) -> Element:
        """An ``hms:`` route's element: a gage-driven source or a specified-flow diversion, its gage its own."""
        name = route[len("hms:"):]
        e = self.elements.get(name)
        if e is None or e.kind not in ("Source", "Diversion"):
            raise KeyError(f"route {route!r}: HEC-HMS's basin has no source or diversion {name!r} (the study adds them; "
                           "neither hechms-bmi nor Basin Ledger adds elements)")
        if e.gage is None:
            raise ValueError(f"route {route!r}: {e.kind.lower()} {name!r} isn't read from a flow gage (a source's "
                             "Flow Method GAGE_FLOW, a diversion's Flow Diverter Specified)")
        readers = [x.name for x in self.elements.values() if x.gage == e.gage]
        if len(readers) > 1:
            raise ValueError(f"route {route!r}: gage {e.gage!r} is read by {readers}; a route's gage is its own")
        if e.kind == "Diversion" and e.divert_to:
            raise ValueError(f"route {route!r}: diversion {name!r} diverts to {e.divert_to!r}, so its water stays in "
                             "HEC-HMS; a user's withdrawal takes it out")
        self.routes[route] = e
        return e

    def _input(self, e: Element) -> str:
        """The input that sets an element's gage: a specified diversion's own, a source's the sources'."""
        return DEMAND if e.kind == "Diversion" else FLOW_IN

    def _set_routes(self, rt) -> None:
        """Each route's request on its gage, as a rate constant over the day; every other gage as it stands."""
        b = self.bmi
        rates = {v: np.array(b.get_value_ptr(v), float) for v in self.gages}
        for route, e in self.routes.items():
            v = self._input(e)
            rates[v][self.gages[v].index(e.gage)] = rt.req.get(route, 0.0) / DAY
        for v, x in rates.items():
            b.set_value(v, x)

    # ---------- the day ----------
    def _store_volume(self) -> float:
        b, out = self.bmi, 0.0
        for v in STORES:
            if v in b.get_output_var_names():
                x = np.nan_to_num(np.asarray(b.get_value_ptr(v), float))
                out += float((x * self.area).sum())
        return out

    def _reservoir_volume(self) -> float:
        b = self.bmi
        if RESERVOIR not in b.get_output_var_names():
            return 0.0
        return float(np.nansum(b.get_value_ptr(RESERVOIR)))

    def _inflow(self, vol: np.ndarray, name: str) -> float:
        return float(sum(vol[self.index[u]] for u in self.elements[name].upstream))

    def day(self, L, rt, d: int) -> dict[str, float]:
        """Set the day's routes, run HEC-HMS's day, book it; returns each outlet's volume (m3) for its route."""
        b = self.bmi
        self._set_routes(rt)
        b.update()
        vol = np.asarray(b.get_value_ptr(VOLUME), float)

        for route, e in self.routes.items():
            r = f"route:{route}:"
            want = rt.req.get(route, 0.0)
            got = vol[self.index[e.name]] if e.kind == "Source" else self._inflow(vol, e.name) - vol[self.index[e.name]]
            L.enter(r + "requested", want)
            L.enter(r + "delivered", got)
            L.enter(r + "shortfall", want - got)
        sources = diverted = 0.0
        for e in self.elements.values():
            if e.kind == "Source":
                v = vol[self.index[e.name]]
                sources += v
                if f"hms:{e.name}" not in self.routes:  # its own gage's water, from outside the run
                    L.enter(f"hms:source:{e.name}:own", v)
            elif e.kind == "Diversion" and not e.divert_to:
                v = self._inflow(vol, e.name) - vol[self.index[e.name]]
                diverted += v
                if f"hms:{e.name}" not in self.routes:
                    L.enter(f"hms:diversion:{e.name}:own", v)

        # junctions keep nothing: out = in
        worst = 0.0
        for e in self.elements.values():
            if e.kind == "Junction" and e.upstream:
                inn, out = self._inflow(vol, e.name), vol[self.index[e.name]]
                worst = max(worst, abs(out - inn) - 1e-9 * max(abs(inn), abs(out)))
        L.enter("hms:junctions:residual", max(worst, 0.0))

        # rain: what each subbasin took against its gage's day
        p = np.asarray(b.get_value_ptr(PRECIP), float) if self.subbasins else np.zeros(0)
        for i, s in enumerate(self.subbasins):
            g = self.met[s][0]
            L.enter(f"hms:rain:{s}:set", float(self.rain_mm[g][d].sum()) / 1000.0 * self.area[i])
            L.enter(f"hms:rain:{s}:taken", p[i] * self.area[i])
        rain = float((p * self.area).sum())

        # ET: each subbasin's potential ET against its gage's day, times its canopy's crop coefficient
        if self.et_gage:
            for i, s in enumerate(self.subbasins):
                g = float(self.et_mm[self.et_gage[s]][d].sum()) / 1000.0 * self.area[i]
                L.enter(f"hms:et:{s}:set", g)
                L.enter(f"hms:et:{s}:crop", g * self.elements[s].crop)
                L.enter(f"hms:et:{s}:taken", self._depth(POTENTIAL, s) * self.area[i])

        # each snowpack: its change is what fell through the canopy onto it less the liquid water it let go
        for s in self.snowy:
            a = self.elements[s].area
            now = self.snow(s)
            L.enter(f"hms:snow:{s}:change", (now - self._pack[s]) * a)
            L.enter(f"hms:snow:{s}:in_less_out", (self._depth(THROUGHFALL, s) - self._depth(DRAINAGE, s)) * a)
            self._pack[s] = now

        # the outlets, onto their routes
        out, split = {}, {}
        for e in self.outlets:
            v = float(vol[self.index[e]])
            L.enter(f"hms:outlet:{e}", v)
            split[e] = split_volume(v, self.parts[e])
            for (route, _), part in zip(self.parts[e], split[e]):
                if len(self.parts[e]) > 1:
                    L.enter(f"hms:outlet:{e}:to:{route}", part)
                rt.request(route, part)
            if len(self.parts[e]) > 1:
                L.enter(f"hms:outlet:{e}:split_residual", v - sum(split[e]))
            out[e] = v
        self.today = {}
        for e in self.subdaily:   # each part's points: the outlet's times its share, its volume the part's
            t, q, v = self._points(e, d, out[e])
            for (route, w), part in zip(self.parts[e], split[e]):
                self.today[(e, route)] = (t, q if w == 1.0 else q * w, part)
        # aquifer recharge, leaving HEC-HMS
        rch = 0.0
        if RECHARGE in b.get_output_var_names():
            rch = float((np.nan_to_num(np.asarray(b.get_value_ptr(RECHARGE), float)) * self.area).sum())
        L.enter("hms:recharge", rch)
        if self.cfg.get("recharge") == "modflow6":   # onto MODFLOW 6's cells in its day (recharge.HmsRecharge)
            L.enter("hms:gw2:outflow", self._layer2_outflow())
        elif self.cfg.get("recharge"):
            rt.request(self.cfg["recharge"], rch)
        self.vol = vol   # each element's day, for the stream exchange's water (inflow)
        # the land: what's reported, and the remainder (not checked; docs/design/hec-slots.md, decision 7)
        et = 0.0
        for v in ET:
            if v in b.get_output_var_names():
                et += float((np.nan_to_num(np.asarray(b.get_value_ptr(v), float)) * self.area).sum())
        stores, res = self._store_volume(), self._reservoir_volume()
        ds = math.nan if self._stores is None else stores - self._stores
        dr = math.nan if self._reservoirs is None else res - self._reservoirs
        L.enter("hms:precipitation", rain)
        L.enter("hms:evaporation", et)
        L.enter("hms:stores_change", ds)
        L.enter("hms:reservoirs_change", dr)
        L.enter("hms:sources", sources)
        L.enter("hms:diverted", diverted)
        L.enter("hms:land:remainder", rain + sources - et - rch - diverted - sum(out.values()) - ds - dr)
        self._stores, self._reservoirs = stores, res
        return out

    def _layer2_outflow(self) -> float:
        """Groundwater layer 2's outflow to baseflow over the day, m3 (NaN where hechms-bmi doesn't report it)."""
        b = self.bmi
        if not self._layer2:
            return math.nan
        return float((np.nan_to_num(np.asarray(b.get_value_ptr(LAYER2_OUT), float)) * self.area).sum())

    @property
    def layer2_checked(self) -> bool:
        """Whether hechms-bmi reports layer 2's outflow, so its pass-through is checked."""
        return self._layer2

    def inflow(self, element: str) -> float:
        """What flowed into an element over the day just run, m3 (its upstream elements' outflow volumes)."""
        return self._inflow(self.vol, element)

    def check_run(self, L) -> str | None:
        """Under MODFLOW 6: layer 2's baseflow over the run against ``layer2_tolerance`` of HEC-HMS's recharge. Returns
        what is wrong, or None."""
        if self.cfg.get("recharge") != "modflow6" or not self.layer2_checked:
            return None
        t = L.table()
        out = float(np.nansum(t["hms:gw2:outflow"]))
        rch = float(np.nansum(t["hms:recharge"]))
        tol = float(self.cfg.get("layer2_tolerance", 0.01))
        if out > tol * max(rch, 0.0) + 1.0:
            return (f"HEC-HMS's groundwater layer 2 gave {out:.6g} m3 of baseflow over the run, against "
                    f"{rch:.6g} m3 of recharge to MODFLOW 6 ([hechms] layer2_tolerance {tol:g}): MODFLOW 6's discharge "
                    "to the streams is that baseflow, so it counts twice; set layer 2 to pass its water through "
                    "(docs/design/mf6-beside-hec.md, decision 2)")
        return None

    def _points(self, element: str, d: int, volume: float) -> tuple[np.ndarray, np.ndarray, float]:
        """An outlet's day as HEC-HMS computed it: its ``FLOW`` points at the control's interval (s from the day's
        start, 0 to a day, both ends; m3 s-1) and its volume over the day (m3, ``FLOW-CUMULATIVE``), checked to be the
        day's and the volume the outlet's route was given."""
        s = self.bmi.series(element)
        t = np.asarray(s.times, float) - d * DAY
        q = np.asarray(s.values, float)
        n = round(DAY / self.interval)
        if t.size != n + 1 or np.max(np.abs(t - self.interval * np.arange(n + 1))) > 1e-6:
            raise AssertionError(f"day {d}: HEC-HMS's {element} series isn't the day's {n + 1} points at its "
                                 f"{self.interval:g} s interval")
        if not np.all(np.isfinite(q)):
            raise ValueError(f"day {d}: HEC-HMS wrote missing flows at {element}; its hydrograph can't go to HEC-RAS")
        if s.volume is None or s.volume != volume:
            raise AssertionError(f"day {d}: HEC-HMS's {element} series' volume {s.volume!r} m3 isn't its outflow "
                                 f"volume over the day, {volume!r} m3")
        return np.round(t / self.interval) * self.interval, q, float(s.volume)

    def air(self, subbasin: str) -> float:
        """A subbasin's mean air temperature over the day, degC (NaN where it has none)."""
        b = self.bmi
        if AIR not in b.get_output_var_names():
            return math.nan
        return float(b.get_value_ptr(AIR)[b.object_ids(b.get_var_grid(AIR)).index(subbasin)])

    @property
    def snowy(self) -> list[str]:
        """The subbasins with a snowpack (temperature-index snow)."""
        return [s for s in self.subbasins if self.elements[s].snow is not None]

    def _depth(self, var: str, subbasin: str) -> float:
        b = self.bmi
        return float(b.get_value_ptr(var)[b.object_ids(b.get_var_grid(var)).index(subbasin)])

    def snow(self, subbasin: str) -> float:
        """A subbasin's snowpack at the day's end, the water it holds, frozen and liquid, m over the subbasin."""
        return sum(self._depth(v, subbasin) for v in SNOWPACK)

    def flow(self, element: str) -> float:
        """An element's outflow at the day's end, m3 s-1."""
        return float(self.bmi.get_value_ptr(RATE)[self.index[element]])

    def declare(self, L):
        """The pairs and zeros the slot books every day."""
        for route, e in self.routes.items():
            if e.kind == "Source":
                L.zero(f"route:{route}:shortfall", atol=1e-6)
        L.zero("hms:junctions:residual", atol=1e-6)
        for s in self.subbasins:
            L.pair(f"hms:rain:{s}:set", f"hms:rain:{s}:taken", rtol=1e-9)
            if self.et_gage:
                L.pair(f"hms:et:{s}:crop", f"hms:et:{s}:taken", rtol=1e-9)
        for s in self.snowy:
            L.pair(f"hms:snow:{s}:change", f"hms:snow:{s}:in_less_out", rtol=1e-9)
        if not self.cfg.get("recharge"):
            L.zero("hms:recharge", atol=1e-6)
        for e, parts in self.parts.items():   # an outlet split by shares: its parts are its water
            if len(parts) > 1:
                L.pair(f"hms:outlet:{e}", [f"hms:outlet:{e}:to:{r}" for r, _ in parts], rtol=1e-12)
                L.zero(f"hms:outlet:{e}:split_residual", atol=1e-9)

    # ---------- saving and restarting (docs/design/hec-slots.md, "Saving and restarting") ----------
    def save_state(self, folder: Path) -> None:
        """Everything the slot carries from one day to the next, into ``folder/hechms``: hechms-bmi's own saved run
        (``save_state``) and the slot's values (the stores' and reservoirs' volume and each snowpack at the last
        midnight)."""
        import json
        out = folder / "hechms"
        out.mkdir(parents=True)
        self.bmi.save_state(out / "bmi")
        h = lambda v: None if v is None else float(v).hex()  # noqa: E731
        (out / "slot.json").write_text(json.dumps({"stores": h(self._stores), "reservoirs": h(self._reservoirs),
                                                   "pack": {k: h(v) for k, v in self._pack.items()}}))

    def restore(self, folder: Path, parameters: str = "saved") -> None:
        """Continue a run saved by ``save_state`` (folder is the saved run's): after the slot is set up, before the
        first day. hechms-bmi checks the model is the one saved.

        ``parameters="own"``: a warm start with this run's basin parameters (hechms-bmi 0.7.0). hechms-bmi cuts a
        store that holds more than its capacity here, so the stores' volume the next day is booked against is read
        after the load, not taken from the save: the water cut is no day's. ``hechms/warm_start.json`` in the run's
        folder lists each parameter that differs and the water cut, in mm and m3."""
        import json
        src = folder / "hechms"
        if not (src / "slot.json").exists():
            raise ValueError(f"the saved state in {folder} has no HEC-HMS slot: it was saved from a run without "
                             "[hechms]")
        meta = json.loads((src / "slot.json").read_text())
        if sorted(meta["pack"]) != sorted(self._pack):
            raise ValueError(f"[hechms]: the saved run's snowpacks are {sorted(meta['pack'])}, this run's "
                             f"{sorted(self._pack)}")
        f = lambda v: None if v is None else float.fromhex(v)  # noqa: E731
        self._stores, self._reservoirs = f(meta["stores"]), f(meta["reservoirs"])
        if parameters == "own":
            self.bmi.load_state(src / "bmi", parameters="own")
            self._warm_start()
        else:
            self.bmi.load_state(src / "bmi")
        self._pack = {k: f(v) for k, v in meta["pack"].items()}

    def _warm_start(self) -> None:
        """After a warm start's load: the stores' volume as they now stand, and the report."""
        import json
        saved = self._stores
        if saved is not None:
            self._stores = self._store_volume()
        cut = 0.0 if saved is None else saved - self._stores
        ch = self.bmi.state_changes
        (self.root / "warm_start.json").write_text(json.dumps({**ch, "removed_m3": cut}, indent=1) + "\n")
        if ch["removed"]:
            log = ", ".join(sorted({x["element"] for x in ch["removed"]}))
            warnings.warn(f"[hechms] warm start: stores over their capacity in this run's basin were cut to it, "
                          f"{cut:.6g} m3 in {log} ({self.root / 'warm_start.json'})", stacklevel=2)

    def finalize(self):
        if getattr(self, "bmi", None) is not None:
            self.bmi.finalize()
            self.bmi = None


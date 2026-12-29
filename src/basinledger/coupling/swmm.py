"""A nested site: an EPA SWMM 5 model of a campus (or any site) inside the basin, through epaswmm-bmi.

SWMM steps at its own routing step (seconds to minutes) up to each day's end. Each day the driver books what SWMM
booked, as volumes and masses since the day's start (epaswmm-bmi's ``since-mark_time_integral_of_`` variables), never
rates times a day:

- each outfall's volume goes on a route (``swat:point_source:<name>`` into the channel it drains to the same day,
  ``outfall:<name>`` or ``offsite:<name>``), and its pollutant loads are booked beside it;
- flooded water goes on a route too, unless SWMM ponds it (``ALLOW_PONDING YES``), so it never just leaves;
- infiltration under each subcatchment, and seepage from each storage unit, go to MODFLOW 6's recharge on the cells
  a map gives them, added to the basin's own recharge. A pond that seeps there needs a fixed routing step: with a
  variable step SWMM's own sum of a unit's seepage is short of what left it (epaswmm-bmi docs/swmm-notes.md,
  Storage losses). A conduit's seepage ([LOSSES]) has no cells yet and is refused beside MODFLOW 6;
- SWMM's own water balance is booked term by term, with its own error, so the site closes in the ledger every day.

The config, one ``[[sites]]`` table per site::

    [[sites]]
    name = "campus"
    inp = "site/campus.inp"
    outfalls = {OUT1 = "swat:point_source:campus"}   # every SWMM outfall, each to a route
    flooding = "swat:point_source:campus"            # where flooded water goes (unless SWMM ponds it)
    recharge_map = "maps/campus_recharge.csv"        # subcatchments and storage units -> cells, with area_m2
    # aquifer_leakance = 1e-7                        # s-1 [A]: keep SWMM's aquifers beside MODFLOW 6 (below)
    # aquifer_leakance = {default = 1e-10, map = "maps/leakance.csv"}   # or by subcatchment: object, leakance
    # aquifer_deep = "inp"                           # or: what the .inp's own zones send down, one way (below)
    # springs = {package = "cap", map = "site/springs.csv"}   # a MODFLOW 6 drain package's cells into its nodes (below)
    footprint = "maps/campus_footprint.csv"          # the site's land in SWAT+: HRU, area_m2 (or "outside")
    rain = {RG1 = "forcing:campus"}                  # each rain gage's rain: a [forcing] place, or "swatplus"
    # rain_atol = 0.01                               # mm a day: a place's rain against SWAT+'s on the land
    # area_rtol = 1e-6                               # each subcatchment's mapped area against SWMM's
    species = {nitrate = "NO3"}                      # the SWMM pollutant (MG/L or UG/L) carrying each species
    recharge_concentration = {nitrate = 0.002}       # kg m-3 in its infiltration and seepage [A], with transport
    temperature = 18.0                               # its outfalls' water, C, or 12 monthly values [A]
    withdrawals = {ST1 = 0.3}                        # storage units users may draw from (swmm:<site>:<unit>),
                                                     #   each with its minimum depth, m
    # loads = {NO3 = "no3", TP = {constituent = "solp", share = 0.4}}   # SWMM pollutant -> SWAT+'s point source,
                                                     #   for a constituent no [transport] species carries
    # loads = {TSS = ["sed", {constituent = "sil", share = 0.6}]}     # one pollutant as several constituents
    # from = 2027-04-01                              # its land SWAT+'s until then, SWMM's from then (and SWMM's .inp
                                                     #   starts that day)

    [[sites.watering]]                               # water put on named subcatchments as SWMM's rain is
    name = "lawn"
    subcatchments = ["LAWN"]                         # one depth over them by area; or {A = 0.6, B = 0.4} shares
    file = {file = "water.csv", column = "lawn"}     # date (or time), then m3: water from outside the basin
    hours = [4, 5, 6, 7]                             # a daily file's water over these hours

    [[sites.watering]]                               # no file: the water a route land:campus:town brings (a water
    name = "town"                                    #   system's land_to), over these hours the day after delivery
    subcatchments = ["LAWN"]
    hours = [4, 5, 6, 7]

**Its mass and heat** (docs/design.md, A nested site's mass and heat). Each day each outfall on a
``swat:point_source:`` route adds its SWMM load of each mapped species to the point source's load, so SWAT+ carries it
the same day; flooded water carries none (the point source's stated concentration, or booked as unstated). With
transport, its infiltration and seepage carry ``recharge_concentration`` into MODFLOW 6, and each recharge entry's
concentration is all the mass sent to its cell over all its water, SWAT+'s and the sites'. Its outfalls' water carries
heat at ``temperature`` for the stream temperature, which needs it when the site's water reaches a point source.

**The rain.** Every model in a study runs on the study's one forcing. Each rain gage of the site takes its rain from
``rain``, written into the run's copy of the .inp as the gage's own hourly series (``write_rain``), so SWMM cuts its
runoff steps where the rain changes, as it does for any gage. (Set through the BMI at each hour instead, a dry runoff
step SWMM had already taken past the hour missed the storm's first minutes.)

- ``"forcing:<place>"``: the precipitation column of a ``[forcing]`` place, hourly (forcing.py). Beside SWAT+ each
  day's total must be SWAT+'s rain on the site's land (its footprint's HRUs, area-weighted), within ``rain_atol``
  mm: with several gages, their rain weighted by each gage's subcatchments' area (each gage's own may differ). A
  ``[weather.change]`` to precipitation scales it as it scales SWAT+'s;
- ``"swatplus"``: SWAT+'s own rain on the site's land, spread evenly over each day [A]. Nothing to check against,
  but a day's storm loses its peak, which is what SWMM is for; an hourly place is better where there is one.

With a surface model every gage needs one; without, a site may keep its .inp's rain (then the run's forcing). The
rain set is booked (``site:<name>:rain:set``) and held each day to SWMM's own precipitation, and beside SWAT+ to
SWAT+'s rain on the land (``site:<name>:swat_land:precipitation``), within the bound ``rain_atol`` and ``area_rtol``
give.

**The footprint.** The site's land is SWMM's, so SWAT+ mustn't count it too. ``footprint`` names, for each SWAT+ HRU
the site sits on, the area of it under the site (m2). Basin Ledger then lowers that HRU's share in its routing unit, in
the run's copy, so the routing unit passes on only the part outside the site, and lowers the area of each aquifer
the routing unit recharges by the site's land over it (``swatplus.replace_land``). The HRU itself, its area, its
parameters and its calibration are untouched: per area it computes as it did, and only its routed water shrinks. The
footprint's total must equal SWMM's subcatchments' area (``area_rtol``). ``footprint = "outside"`` says the site's
land isn't in SWAT+'s project (cut out of its delineation, or upstream of an inlet). A site beside a SWAT+ surface
model must say one or the other.

**Water into its nodes.** A route ``swmm:<site>:<node>`` (a user's return, a utility's outfall) sets the node's
external inflow to the day's request over the day; what SWMM took is booked, and what its ramp left on the way at
midnight (routes.py). SWMM reports external inflow for the whole system only. One route alone is all of it. Where
there is more (several routes, the site's springs, the .inp's own [INFLOWS]), what SWMM took of each is its water
less its change of rate times half the routing step that followed the set, the step SWMM ramps a set inflow over
(``RAMP``), and the .inp's own inflows are the rest of SWMM's total (``site:<name>:external_inflow:own``). A fixed
routing step is that step. A variable one is timed by epaswmm-bmi (``inflow_ramp``, from 0.7.0, on Linux and macOS),
asked for a site with springs or [INFLOWS] of its own; without it those are refused with a variable step, as routes
into several nodes are.

**Water on its subcatchments** (``[[sites.watering]]``; docs/design.md, Water put on a site's subcatchments). Each
group's dated volumes (a file: water from outside the basin) go on its subcatchments as a depth, each watered
subcatchment on a gage of its own in the run's copy carrying its gage's rain plus its water, so SWMM takes it as it
takes rain. A group with no file takes the water a route ``land:<site>:<group>`` brings (a water system's
``land_to``), known only during the run: delivered one day, it goes on the next day over the group's ``hours``, set
each hour through epaswmm-bmi's ``subcatchment_water~added__volume_flux`` (0.5.0), which adds it to the rain the
subcatchment's gage gives it from the time it is set. It is booked apart from the rain (``site:<name>:watering``,
each group's ``from_outside`` or ``from_route`` = ``set``, and ``watering:swmm``, what SWMM put on the watered
subcatchments beyond their rain), and ``precipitation`` stays the forcing's rain, which the rain checks compare.

**Its state.** After each day the site's outfall volumes, its flooding and each storage unit's depth are kept for
the rules (``State.site``, e.g. ``"campus:storage:ST1"``) and each storage unit's depth goes to the outputs
(``site:<name>:depth:<storage>``, m).

**Restarts.** A save keeps the site's inputs so far, and a restart replays it through those days before carrying on, so
it continues to the byte (``replay``); SWMM's hotstart file keeps 4-byte state and no LIDs.

**Several sites.** swmm-toolkit holds one model per process, so each site runs in a worker process of its own
(coupling/site_worker.py: ``SwmmSite`` there, ``SiteWorker`` in the driver), all the sites' days side by side. Two
sites' footprints on one HRU must fit within its area.

**Loads into SWAT+ without transport.** ``loads`` maps a SWMM pollutant to a constituent SWAT+ takes on a point source
(``no3``, ``solp``; with swatplus-bmi 0.22.0 the rest of its record: ``sed`` and its size classes, ``orgn``, ``sedp``,
``nh3``, ``no2``, ``chla``, ``cbod``, ``dox``), with the share of its mass that is the constituent [A], or to several as
a list (TSS as sediment and its size classes); each day that share of each outfall's load on a ``swat:point_source:``
route goes into SWAT+ with its water. Each outfall's load is paired with what went on and what didn't; each point
source's constituent with the sites' loads on it, and with what SWAT+'s point source carried. Sediment is booked in
each channel it reaches, its budget as SWAT+ reports it closing every day, never computed. It is for a constituent no
``[transport]`` species carries: where one does, ``species`` passes the site's mass with the transport's, and ``loads``
on that constituent is refused, so no point source's load is set twice.

**A dated handover** (``from``; docs/design.md, A dated handover of a site's land). The site's land is SWAT+'s until
``from``, when the study's own scenario table (``hru_fr_update``) takes it out of the HRUs; the driver holds that drop
to the footprint on the day, books the water SWAT+ held on the land, and starts SWMM, whose .inp starts that day.

**Its own aquifers** (``aquifer_leakance``; docs/design.md, A site's own aquifers). Beside MODFLOW 6 a site may keep
SWMM's aquifers as the shallow zone over MODFLOW 6's: each day each is given MODFLOW 6's water table under it, SWMM
exchanges leakance x (its water table - that head) both ways, and what it booked is the site's recharge on those cells
(negative where water came up). Without ``aquifer_leakance`` they are refused beside MODFLOW 6 (one owner per process).
``aquifer_deep = "inp"`` keeps them too, one way: each zone's deep percolation is the .inp's own rule (its ``DEEP``
expression in [GWF], or its aquifer's lower groundwater loss rate), MODFLOW 6's head is not in it, and what SWMM booked
is the site's recharge on the zone's cells, by area. A zone that sends water up stops the run.
``aquifer_leakance = {default = ..., map = "<a CSV>"}`` gives the leakance subcatchment by subcatchment (``object``,
``leakance``; s-1, 0 or more), and every subcatchment with a groundwater zone the map leaves out takes ``default``
(``read_leakance``). SWMM keeps a groundwater zone, and epaswmm-bmi a leakance, for each subcatchment, so two
subcatchments on one [AQUIFERS] object may differ.
An outfall whose route is ``"recharge"`` sends its water onto its mapped cells too (a creek bed's losses).

**Its springs** (``springs``; docs/design.md, A site's springs). Cells of a MODFLOW 6 drain (DRN) package that the
site maps to its own nodes (``object, layer, row, col``: the SWMM node, then the cell in the form of the other maps,
with ``model`` where several are coupled). Each day's flow out of each mapped cell, as MODFLOW 6 simulated it, is its
node's inflow the next day, and a route's water into the same node is added to it. A mapped cell may stay in the
model under the site's aquifers, where every other drain cell is refused. The driver reads the cells and books the
link (``site:<name>:springs:...``). Here the water is one more inflow rate set before the day (``set_inflows``), so a
restart replays it with the site's other inputs. SWMM takes a node's external inflow under 1e-5 cfs as none
(``NODE_INFLOW_FLOOR``), so a node's springs' water under that waits with the driver until it adds up to more.

What isn't built yet (docs/design.md, "A nested site"): sites under a NextGen replay, and a modelled runoff
temperature.
"""

from __future__ import annotations

import datetime as dt
import warnings
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..mapping import AreaMap, cell_node
from ..units import DAY

DISCHARGE_ROUTES = ("swat:point_source:", "outfall:", "offsite:")
RECHARGE_ROUTE = "recharge"     # an outfall's water onto MODFLOW 6's cells the recharge map gives it
AQUIFER_HEADS = "aquifer_head"   # a restart's saved heads under a site's aquifers (SwmmSite.saved_state)
WATERING_SAVED = "watering:"     # a restart's saved water of each watering group, m3 an hour (SwmmSite.saved_state)


@dataclass
class SiteConfig:
    name: str
    inp: Path
    outfalls: dict[str, str]
    flooding: str | None = None
    recharge_map: Path | None = None
    area_rtol: float | None = 1e-6
    footprint: Path | str | None = None   # a CSV of HRU, area_m2; "outside"; or None (no surface model)
    rain: dict[str, str] = field(default_factory=dict)   # gage -> "swatplus" or "forcing:<place>"
    rain_atol: float = 0.01               # mm a day
    # its mass and heat (docs/design.md, A nested site's mass and heat)
    species: dict[str, str] = field(default_factory=dict)        # Basin Ledger species -> the SWMM pollutant carrying it
    recharge_concentration: dict[str, float] = field(default_factory=dict)  # species -> kg m-3 in its recharge [A]
    temperature: list[float] | None = None  # the outfalls' water, C: 12 monthly values (one given is all months) [A]
    withdrawals: dict[str, float] = field(default_factory=dict)  # storage unit -> minimum depth (m) users draw to
    # pollutant -> (SWAT+ constituent, share), or a list of them for a pollutant passed as several (TSS as sediment
    # and its size classes)
    loads: dict[str, tuple[str, float] | list[tuple[str, float]]] = field(default_factory=dict)
    # ``from``: the day its land is handed from SWAT+ to SWMM and SWMM starts (docs/design.md, A dated handover of a
    # site's land); None: the run's first day
    start: dt.date | None = None
    # its SWMM aquifers beside MODFLOW 6 (docs/design.md, A site's own aquifers): the leakance between each SWMM
    # aquifer and the groundwater under it, s-1 [A]; None: SWMM aquifers are refused beside MODFLOW 6. Given as a
    # table, this is its ``default`` and ``aquifer_leakance_map`` its map
    aquifer_leakance: float | None = None
    # the creek beds: a CSV of cells (the recharge map's form) whose columns are the only ones MODFLOW 6's water can
    # come up from into SWMM's aquifers; elsewhere the exchange runs down only. None: every column, both ways. An
    # ``elevation`` column (m) hangs the zone at each bed (SiteMaps.aquifer_heads)
    aquifer_beds: Path | None = None
    # the zone hung at each cell's ground: a CSV of cells (the recharge map's form) with each column's ground,
    # ``elevation`` (m); there the head counts by its depth under it, against the zone's water under its surface
    # (SiteMaps.aquifer_heads). None: every cell against the zone where SWMM puts it
    aquifer_ground: Path | None = None
    # water put on named subcatchments (docs/design.md, Water put on a site's subcatchments): its groups, each with
    # its subcatchments and its file
    watering: list[WateringConfig] = field(default_factory=list)
    # its springs (docs/design.md, A site's springs): a MODFLOW 6 drain package's cells whose flow enters its nodes
    springs: SpringsConfig | None = None
    # ``aquifer_leakance = {default, map}``: a CSV of ``object`` (a subcatchment with a groundwater zone) and
    # ``leakance`` (s-1, 0 or more); the zones it leaves out take ``aquifer_leakance`` (``read_leakance``). None:
    # ``aquifer_leakance`` under every zone
    aquifer_leakance_map: Path | None = None
    # "inp": its SWMM aquifers beside MODFLOW 6 send down what the .inp's own rule gives (docs/design.md, The .inp's
    # own deep percolation), one way, in place of ``aquifer_leakance``; None: not
    aquifer_deep: str | None = None


@dataclass
class SpringsConfig:
    """``springs``: the drain (DRN) package whose cells the site takes, by its name in every coupled model that has
    it, and the map of its cells onto the site's nodes (``read_springs``)."""
    package: str
    map: Path


@dataclass
class WateringConfig:
    """A ``[[sites.watering]]`` group: water put on some of a site's subcatchments as SWMM's rain is (irrigation,
    reclaimed water, leaks, indoor water that reaches no sewer), from a file of dated volumes (m3), water from outside
    the basin, or with no file from the route ``land:<site>:<name>`` (a water system's ``land_to``) during the run.
    ``subcatchments``: ((name, share), ...); ``by_area``: the group's water is one depth over all of them (each its
    area's part), else each takes its share. ``hours``: 24 weights summing to 1, the hours of the day a daily file's
    water (or a route's day) falls in; None for an hourly file."""
    name: str
    subcatchments: tuple[tuple[str, float], ...]
    by_area: bool
    file: Path | None
    column: str = "m3"
    hours: tuple[float, ...] | None = None


# what swatplus-bmi sets on a point source (point-source_water_<x>__mass_flow_rate, kg s-1), besides its salt model's
# ions: nitrate and soluble P (0.18.0), and the rest of SWAT+'s recall record (0.22.0): sediment and its size classes,
# organic N and P, ammonium, nitrite, chlorophyll a, CBOD and dissolved oxygen
POINT_SOURCE_LOADS = ("no3", "solp", "sed", "orgn", "sedp", "nh3", "no2", "chla", "cbod", "dox",
                      "san", "sil", "cla", "sag", "lag", "grv")
SEDIMENT = ("sed", "san", "sil", "cla", "sag", "lag", "grv")   # sediment and its size classes
SIZE_CLASSES = SEDIMENT[1:]
# the swatplus-bmi release that first sets each
LOADS_SINCE = {**{x: "0.18.0" for x in ("no3", "solp")}, **{x: "0.22.0" for x in POINT_SOURCE_LOADS[2:]}}
# in the recall record, and not a load: SWAT+ 62.0.1 reads a point source's temperature but replaces a channel
# inflow's with one from the air, so a set value would reach nothing (swatplus-bmi docs/design.md)
RECALL_ONLY = ("temp",)


def site_config(path: Path, base: Path, s: dict, resolve, runs: bool = True) -> SiteConfig:
    """A [[sites]] entry. ``resolve(base, p)`` turns a configured path into a full one (config._path). ``runs = False``
    reads one to describe it: its outfalls may be unlinked still, and the composition says which (gaps.py)."""
    known = {"name", "inp", "outfalls", "flooding", "recharge_map", "area_rtol", "area_check", "footprint", "rain",
             "rain_atol", "species", "recharge_concentration", "temperature", "withdrawals", "loads", "from",
             "aquifer_leakance", "aquifer_deep", "aquifer_beds", "aquifer_ground", "watering", "springs"}
    where = f"{path}: site {s.get('name')!r}"
    if not runs:
        s = {"outfalls": {}, **s}
    if set(s) - known:
        raise ValueError(f"{where}: unknown keys {sorted(set(s) - known)}")
    for k in ("name", "inp", "outfalls"):
        if k not in s:
            raise ValueError(f"{where}: needs {k}")
    if not isinstance(s["outfalls"], dict) or (runs and not s["outfalls"]):
        raise ValueError(f"{where}: outfalls is a table of SWMM outfall = route")
    for o, route in list(s["outfalls"].items()) + ([("flooding", s["flooding"])] if "flooding" in s else []):
        if o != "flooding" and route == RECHARGE_ROUTE:
            if not s.get("recharge_map"):
                raise ValueError(f"{where}: outfall {o} goes to MODFLOW 6's recharge, on the cells the site's "
                                 "recharge_map gives it: the site needs a recharge_map")
            continue
        if not isinstance(route, str) or not route.startswith(DISCHARGE_ROUTES):
            raise ValueError(f"{where}: {o} goes to {route!r}; a site's water goes to "
                             f"{', '.join(r + '<name>' for r in DISCHARGE_ROUTES)}, or an outfall's to \"recharge\"")
    rtol = None if s.get("area_check", True) is False else float(s.get("area_rtol", 1e-6))
    fp = s.get("footprint")
    if fp is not None and not isinstance(fp, str):
        raise ValueError(f"{where}: footprint is a CSV of the site's land in SWAT+'s HRUs, or \"outside\"")
    rain = s.get("rain", {})
    if not isinstance(rain, dict) or not all(isinstance(v, str) and (v == "swatplus" or (v.startswith("forcing:") and
                                                                                       len(v) > 8))
                                             for v in rain.values()):
        raise ValueError(f"{where}: rain is a table of SWMM rain gage = \"swatplus\" or \"forcing:<place>\"")
    atol = s.get("rain_atol", 0.01)
    if isinstance(atol, bool) or not isinstance(atol, (int, float)) or not atol >= 0:
        raise ValueError(f"{where}: rain_atol is mm a day, 0 or more; got {atol!r}")
    species = s.get("species", {})
    if not isinstance(species, dict) or not all(isinstance(v, str) and v for v in species.values()):
        raise ValueError(f"{where}: species is a table of Basin Ledger species = \"<SWMM pollutant>\"")
    if len(set(species.values())) != len(species):
        raise ValueError(f"{where}: species gives one SWMM pollutant to two species; each carries its own")
    conc = s.get("recharge_concentration", {})
    if not isinstance(conc, dict) or not all(_number_at_least_0(v) for v in conc.values()):
        raise ValueError(f"{where}: recharge_concentration is a table of species = kg m-3, 0 or more")
    temperature = s.get("temperature")
    if temperature is not None:
        months = [temperature] if _number(temperature) else temperature
        if not isinstance(months, list) or len(months) not in (1, 12) or not all(_number(t) for t in months):
            raise ValueError(f"{where}: temperature is the outfalls' water in C: one value, or 12 monthly values")
        temperature = [float(t) for t in months] * (12 if len(months) == 1 else 1)
    wd = s.get("withdrawals", {})
    if not isinstance(wd, dict) or not all(_number_at_least_0(v) for v in wd.values()):
        raise ValueError(f"{where}: withdrawals is a table of storage unit = its minimum depth (m), 0 or more")
    start = s.get("from")
    if start is not None:
        try:
            start = start if isinstance(start, dt.date) and not isinstance(start, dt.datetime) else \
                dt.date.fromisoformat(start)
        except (TypeError, ValueError):
            raise ValueError(f"{where}: from is the day its land is handed to SWMM, a date (YYYY-MM-DD); got "
                             f"{start!r}") from None
    leak, leak_map = s.get("aquifer_leakance"), None
    if isinstance(leak, dict):   # by subcatchment: a map's, and a default under every zone the map leaves out
        if set(leak) != {"default", "map"}:
            raise ValueError(f"{where}: aquifer_leakance = {{default = <s-1>, map = \"<a CSV: object (a subcatchment "
                             "with a groundwater zone), leakance (s-1)>\"}: the leakance subcatchment by subcatchment"
                             + "".join(f"; it needs {k}" + (", the leakance under every zone the map leaves out"
                                                            if k == "default" else "")
                                       for k in ("default", "map") if k not in leak) + f"; got {leak!r}")
        if not _number_at_least_0(leak["default"]):
            raise ValueError(f"{where}: aquifer_leakance's default is s-1, 0 or more (the leakance under every zone "
                             f"its map leaves out); got {leak['default']!r}")
        if not isinstance(leak["map"], str) or not leak["map"]:
            raise ValueError(f"{where}: aquifer_leakance's map is a CSV of object (a subcatchment with a groundwater "
                             f"zone) and leakance (s-1); got {leak['map']!r}")
        leak, leak_map = leak["default"], resolve(base, leak["map"])
    if leak_map is None and leak is not None and not (_number(leak) and leak > 0):
        raise ValueError(f"{where}: aquifer_leakance is s-1, above 0 (the vertical conductance between each SWMM "
                         f"aquifer and the groundwater under it, per m of head); got {leak!r}")
    deep = s.get("aquifer_deep")
    if deep is not None and deep != "inp":
        raise ValueError(f"{where}: aquifer_deep is \"inp\" (the deep percolation the .inp's own zones compute goes to "
                         f"MODFLOW 6); got {deep!r}")
    if deep is not None and leak is not None:
        raise ValueError(f"{where}: aquifer_deep and aquifer_leakance are two rules for the same water, what passes "
                         "the bottom of its SWMM aquifers; give one")
    beds = s.get("aquifer_beds")
    ground = s.get("aquifer_ground")
    if ground is not None and (leak is None or not isinstance(ground, str)):
        raise ValueError(f"{where}: aquifer_ground is a CSV of cells with each column's ground elevation (m), where "
                         "the site's SWMM aquifers hang; it needs aquifer_leakance")
    if beds is not None and (leak is None or not isinstance(beds, str)):
        raise ValueError(f"{where}: aquifer_beds is a CSV of the cells whose columns are the creek beds, where "
                         "MODFLOW 6's water can come up into the site's SWMM aquifers; it needs aquifer_leakance")
    springs = s.get("springs")
    if springs is not None:
        if not isinstance(springs, dict) or set(springs) != {"package", "map"} or not all(
                isinstance(v, str) and v for v in springs.values()):
            raise ValueError(f"{where}: springs = {{package = \"<a MODFLOW 6 drain package>\", map = \"<a CSV: object "
                             "(the SWMM node), then the cell>\"}: the package's cells whose flow enters the site's "
                             f"nodes; got {springs!r}")
        springs = SpringsConfig(springs["package"], resolve(base, springs["map"]))
    watering = s.get("watering", [])
    if not isinstance(watering, list) or not all(isinstance(w, dict) for w in watering):
        raise ValueError(f"{where}: watering is a list of groups ([[sites.watering]]), each a table with name, "
                         "subcatchments and file")
    watering = [_watering(where, base, resolve, w) for w in watering]
    names = [w.name for w in watering]
    if len(set(names)) != len(names):
        raise ValueError(f"{where}: watering groups {sorted({n for n in names if names.count(n) > 1})} are named "
                         "twice; each group's water is booked under its name")
    return SiteConfig(s["name"], resolve(base, s["inp"]), dict(s["outfalls"]), s.get("flooding"),
                      resolve(base, s["recharge_map"]) if s.get("recharge_map") else None, rtol,
                      fp if fp in (None, "outside") else resolve(base, fp), dict(rain), float(atol),
                      dict(species), {k: float(v) for k, v in conc.items()}, temperature,
                      {k: float(v) for k, v in wd.items()}, _loads(where, s.get("loads", {})), start,
                      None if leak is None else float(leak), resolve(base, beds) if beds else None,
                      resolve(base, ground) if ground else None, watering, springs, leak_map, deep)


def _watering(where: str, base: Path, resolve, w: dict) -> WateringConfig:
    """A ``[[sites.watering]]`` group (docs/design.md, Water put on a site's subcatchments)."""
    known = {"name", "subcatchments", "file", "hours"}
    name = w.get("name")
    at = f"{where} watering {name!r}"
    if set(w) - known:
        raise ValueError(f"{at}: unknown keys {sorted(set(w) - known)}; a group takes name, subcatchments, file and "
                         "hours (a daily file's, or a route's)")
    if not isinstance(name, str) or not name or ":" in name:
        raise ValueError(f"{where}: a watering group needs a name (no colon: its accounts are "
                         f"site:<site>:watering:<name>:...); got {name!r}")
    f = w.get("file")     # none: the water the route land:<site>:<name> brings during the run
    if f is not None:
        f = {"file": f} if isinstance(f, str) else f
        if not isinstance(f, dict) or set(f) - {"file", "column"} or not isinstance(f.get("file"), str) \
                or not isinstance(f.get("column", "m3"), str):
            raise ValueError(f"{at}: file is a CSV (a date or time column, then m3), or {{file, column}} for a column "
                             f"of another name; got {w['file']!r}")
    elif w.get("hours") is None:
        raise ValueError(f"{at}: with no file the group's water is what the route land:<site>:{name} brings each "
                         "day, put on the next day over the group's hours: it needs hours (or give a file of its "
                         "water)")
    subs = w.get("subcatchments")
    if isinstance(subs, str):           # a CSV: subcatchment, and share where the group's water is shared
        import csv
        path = resolve(base, subs)
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        if not rows or "subcatchment" not in rows[0] or set(rows[0]) - {"subcatchment", "share"}:
            raise ValueError(f"{at}: {path} has columns subcatchment, and share where the group's water is shared "
                             "(else by area)")
        try:
            subs = ({r["subcatchment"].strip(): float(r["share"]) for r in rows} if "share" in rows[0]
                    else [r["subcatchment"].strip() for r in rows])
        except ValueError as e:
            raise ValueError(f"{at}: {path}: {e}") from None
        if len(subs) != len(rows):
            raise ValueError(f"{at}: {path} names a subcatchment twice")
    if isinstance(subs, list) and subs and all(isinstance(x, str) and x for x in subs):
        if len(set(subs)) != len(subs):
            raise ValueError(f"{at}: subcatchments names one twice")
        pairs, by_area = tuple((x, 1.0 / len(subs)) for x in subs), True
    elif isinstance(subs, dict) and subs and all(_number(v) and v > 0 for v in subs.values()):
        total = sum(float(v) for v in subs.values())
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"{at}: the subcatchments' shares add up to {total:.9g}; each is its part of the "
                             "group's water, so together 1")
        pairs, by_area = tuple((str(k), float(v) / total) for k, v in subs.items()), False
    else:
        raise ValueError(f"{at}: subcatchments is a list of SWMM subcatchments (the water one depth over them, by "
                         "area), a table of subcatchment = share (summing to 1), or a CSV of them; got "
                         f"{w.get('subcatchments')!r}")
    hours = w.get("hours")
    if hours is not None:
        if isinstance(hours, list) and hours and all(_number(h) and float(h) == int(h) for h in hours):
            weights = {int(h): 1.0 for h in hours}
            if len(weights) != len(hours):
                raise ValueError(f"{at}: hours names an hour twice")
        elif isinstance(hours, dict) and hours and all(_number(v) and v > 0 for v in hours.values()):
            try:
                weights = {int(k): float(v) for k, v in hours.items()}
            except ValueError:
                raise ValueError(f"{at}: hours' keys are hours of the day, 0 to 23; got {sorted(hours)}") from None
        else:
            raise ValueError(f"{at}: hours is a list of hours of the day (0 to 23, the water evenly over them) or a "
                             f"table of hour = weight; got {hours!r}")
        if not all(0 <= h <= 23 for h in weights):
            raise ValueError(f"{at}: hours are 0 to 23 (each the hour from its start, on the run's clock); got "
                             f"{sorted(weights)}")
        total = sum(weights.values())
        hours = tuple(weights.get(h, 0.0) / total for h in range(24))
    if f is None:
        return WateringConfig(name, pairs, by_area, None, hours=hours)
    return WateringConfig(name, pairs, by_area, resolve(base, f["file"]), f.get("column", "m3"), hours)


def watering_volumes(w: WateringConfig, start: dt.date, days: int) -> np.ndarray:
    """A group's water for the run's days, m3 in each hour, (days, 24): from its file's dated volumes, a daily
    file's spread over the group's hours. The file's first column is ``date`` (a day's m3; needs ``hours``) or
    ``time`` (the hour's start on the run's clock, ISO; the hour's m3). Every day (or hour) of the run is needed;
    rows outside it are left alone. A group with no file (its route's water) is zeros, filled in as the run goes."""
    if w.file is None:
        return np.zeros((days, 24))
    import csv
    where = f"watering {w.name!r}: {w.file}"
    with open(w.file, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.reader(f) if any(x.strip() for x in r)]
    if len(rows) < 2:
        raise ValueError(f"{where}: no rows; a date (or time) column, then {w.column}")
    head = [h.strip() for h in rows[0]]
    if head[0] not in ("date", "time"):
        raise ValueError(f"{where}: the first column is date (a day's m3) or time (an hour's), not {head[0]!r}")
    if w.column not in head[1:]:
        raise ValueError(f"{where}: no {w.column} column")
    daily = head[0] == "date"
    if daily and w.hours is None:
        raise ValueError(f"{where}: a daily file's water needs hours, the hours of the day it falls in")
    if not daily and w.hours is not None:
        raise ValueError(f"{where}: an hourly file gives each hour's water; hours is for a daily file")
    j = head.index(w.column)
    got: dict = {}
    for n, r in enumerate(rows[1:], start=2):
        try:
            t = dt.date.fromisoformat(r[0].strip()) if daily else dt.datetime.fromisoformat(r[0].strip())
            v = float(r[j])
        except (ValueError, IndexError) as e:
            raise ValueError(f"{where}, line {n}: {e}") from None
        if not daily and (t.tzinfo is not None or t.minute or t.second or t.microsecond):
            raise ValueError(f"{where}, line {n}: {r[0].strip()}: an hour's start on the run's clock, with no minutes "
                             "and no time zone")
        if not (np.isfinite(v) and v >= 0):
            raise ValueError(f"{where}, line {n}: {v!r} m3; the water is 0 or more")
        if t in got:
            raise ValueError(f"{where}, line {n}: {t} is given twice")
        got[t] = v
    first = dt.datetime.combine(start, dt.time())
    if daily:
        when = [start + dt.timedelta(days=i) for i in range(days)]
    else:
        when = [first + dt.timedelta(hours=i) for i in range(24 * days)]
    missing = [t for t in when if t not in got]
    if missing:
        raise ValueError(f"{where}: no water given for {missing[0]} ({len(missing)} of the run's "
                         f"{'days' if daily else 'hours'} missing); give every {'day' if daily else 'hour'}, 0 where "
                         "there is none")
    v = np.array([got[t] for t in when], float)
    return v[:, None] * np.asarray(w.hours)[None, :] if daily else v.reshape(days, 24)


def _loads(where: str, loads) -> dict[str, tuple[str, float] | list[tuple[str, float]]]:
    """``loads``: SWMM pollutant -> "<constituent>" or {constituent, share}, the share of the pollutant's mass that is
    SWAT+'s constituent (0 to 1, the whole by default) [A]; or a list of them, for one pollutant passed as several
    constituents (TSS as SWAT+'s sediment and its size classes). One pollutant per constituent; the size classes one
    pollutant is passed as take no more than its mass (SWAT+ doesn't make them add up to ``sed``, so ``sed`` itself is
    apart)."""
    if not isinstance(loads, dict):
        raise ValueError(f"{where}: loads is a table of SWMM pollutant = \"<SWAT+ constituent>\" or "
                         "{constituent = ..., share = ...}, or a list of them")
    out = {}
    for p, v in loads.items():
        if isinstance(v, list):
            if not v:
                raise ValueError(f"{where}: loads {p} is an empty list; give each constituent it is passed as")
            out[p] = [_one_load(where, p, w) for w in v]
            if len({x for x, _ in out[p]}) != len(out[p]):
                raise ValueError(f"{where}: loads {p} names a constituent twice: {[x for x, _ in out[p]]}")
            classes = sum(share for x, share in out[p] if x in SIZE_CLASSES)
            if classes > 1.0 + 1e-12:
                raise ValueError(f"{where}: loads {p}: its size classes' shares add up to {classes:g}, more than its "
                                 "mass; each class is a part of the pollutant's mass, so together at most 1")
        else:
            out[p] = _one_load(where, p, v)
    seen: dict[str, str] = {}
    for p, x, _, _ in load_pairs(out):
        if x in seen:
            raise ValueError(f"{where}: loads {seen[x]} and {p} both go to {x}: one SWMM pollutant per constituent")
        seen[x] = p
    return out


def _one_load(where: str, p: str, v) -> tuple[str, float]:
    if isinstance(v, dict):
        if set(v) - {"constituent", "share"} or "constituent" not in v:
            raise ValueError(f"{where}: loads {p} = {{constituent = ..., share = ...}}; got {sorted(v)}")
        x, share = v["constituent"], v.get("share", 1.0)
    else:
        x, share = v, 1.0
    if not isinstance(x, str) or not x:
        raise ValueError(f"{where}: loads {p}: a SWAT+ constituent's name ({', '.join(POINT_SOURCE_LOADS)})")
    if isinstance(share, bool) or not isinstance(share, (int, float)) or not 0.0 < share <= 1.0:
        raise ValueError(f"{where}: loads {p}: share is the part of the pollutant's mass that is {x}, above 0 and "
                         f"at most 1; got {share!r}")
    return x, float(share)


def load_pairs(loads: dict) -> list[tuple[str, str, float, str]]:
    """Each (pollutant, constituent, share, account stem) of a site's ``loads``. The stem names the ledger's accounts
    under the outfall: ``<pollutant>:`` for a pollutant passed as one constituent, ``<pollutant>:<constituent>:`` for
    one in a list."""
    out = []
    for p, v in loads.items():
        if isinstance(v, list):
            out += [(p, x, share, f"{p}:{x}:") for x, share in v]
        else:
            out.append((p, v[0], v[1], f"{p}:"))
    return out


def _number(v) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and np.isfinite(v)


def _number_at_least_0(v) -> bool:
    return _number(v) and v >= 0


def read_footprint(path: Path) -> dict[str, float]:
    """A footprint CSV: columns hru and area_m2, an HRU on several rows summed. Returns HRU -> m2."""
    import csv
    out: dict[str, float] = {}
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or not {"hru", "area_m2"} <= set(rows[0]):
        raise ValueError(f"{path}: a footprint has columns hru and area_m2")
    for r in rows:
        a = float(r["area_m2"])
        if not a > 0:
            raise ValueError(f"{path}: {r['hru']}: area_m2 must be above 0; got {a}")
        out[r["hru"].strip()] = out.get(r["hru"].strip(), 0.0) + a
    return out


# the routing step that followed a node's last set inflow, s: SWMM brings a set inflow in over it (epaswmm-bmi
# from 0.7.0; always with a fixed step, with inflow_ramp with a variable one)
RAMP = "node_water~incoming~external__ramp_duration"
# SWMM takes a node's whole external inflow under 1e-5 cfs as none (routing.c, addExternalInflows: FLOW_TOL); a rate
# set at or under this (m3 s-1, with room for the units' rounding) would enter nothing
NODE_INFLOW_FLOOR = 1.000001e-5 * 0.3048 ** 3


@dataclass
class Springs:
    """A site's springs in a run, the driver's (docs/design.md, A site's springs): its map's cells, the nodes they
    feed, and the water on its way."""
    cells: np.ndarray        # per map row: the cell's MODFLOW 6 node, in the coupled models' one sequence
    slot: np.ndarray         # per map row: its SWMM node, an index into ``nodes``
    nodes: list[str]         # the SWMM nodes the map names, in its order
    index: np.ndarray        # each of those nodes' inflow index in SWMM
    # per node: m3 out of MODFLOW 6's cells on the day just solved, into the node the next, and what a node has
    # waiting since earlier days (under SWMM's least inflow, NODE_INFLOW_FLOOR)
    due: np.ndarray
    rate: float = 0.0        # the rate set on its nodes together on the site's last day, m3 s-1 (the ramp's change)
    put: np.ndarray | None = None   # per node: m3 of ``due`` set on the node today (the rest waits)
    # once the drain package's entries are read: per coupled model with the package, (its view, the mapped cells'
    # entries in the package, each entry's index into ``nodes``, each entry's node in the one sequence)
    parts: list | None = None


def read_springs(path: Path, node_of, nodes: list[str], inflow_index: dict[str, int], site: str) -> Springs:
    """A site's springs map: each row a cell of the drain package and the SWMM node its water enters. Columns
    ``object`` (the SWMM node) and the cell in the form of every map (``mapping.cell_node``: ``layer, row, col`` on
    a DIS grid, ``layer, icell2d`` on a DISV grid, or ``node``, MODFLOW 6's reduced node; ``model`` with several
    models coupled, a row without one the first's). ``node_of``: ``Modflow6.node``, the cell's node in the coupled
    models' one sequence. Refused: a node the site's .inp doesn't have, and a cell on two rows (a cell's water
    enters one node)."""
    import csv
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows or "object" not in rows[0]:
        raise ValueError(f"site {site}: springs map {path} has columns object (the SWMM node a cell's water enters) "
                         "and the cell: layer, row, col (or layer, icell2d, or node), with model where several "
                         "groundwater models are coupled; it gives " + (f"{sorted(rows[0])}" if rows else "no rows"))
    out, seen = [], {}
    for n, r in enumerate(rows, start=2):
        name = (r["object"] or "").strip()
        if name not in nodes:
            raise ValueError(f"site {site}: springs map {path}, line {n}: {name!r} isn't a node of its .inp "
                             f"({len(nodes)} nodes: {', '.join(nodes[:8])}{', ...' if len(nodes) > 8 else ''})")
        cell = cell_node(r, node_of, f"site {site}: springs map {path}, line {n}")
        if cell in seen:
            raise ValueError(f"site {site}: springs map {path}, line {n}: the cell is on line {seen[cell]} too; a "
                             "cell's water enters one node")
        seen[cell] = n
        out.append((int(cell), name))
    used = list(dict.fromkeys(name for _, name in out))
    return Springs(np.array([c for c, _ in out], dtype=int), np.array([used.index(name) for _, name in out], dtype=int),
                   used, np.array([inflow_index[name] for name in used], dtype=int), np.zeros(len(used)))


def read_leakance(path: Path, zones: list[str], subcatchments: list[str], site: str) -> dict[str, float]:
    """A site's leakance map (``aquifer_leakance = {default, map}``): each row a subcatchment with a groundwater
    zone and the leakance under it. Columns ``object`` (the subcatchment, as the recharge map names it) and
    ``leakance`` (s-1, 0 or more; 0: nothing passes its bottom). ``zones``: the subcatchments of the .inp's
    [GROUNDWATER]; ``subcatchments``: all of them. Returns subcatchment -> leakance for the rows given; the rest
    take the default. Refused: no file, a leakance that isn't a number or is under 0, an object that isn't a
    subcatchment with a groundwater zone, and one on two rows."""
    import csv
    where = f"site {site}: aquifer_leakance map {path}"
    if not Path(path).is_file():
        raise FileNotFoundError(f"site {site}: no aquifer_leakance map at {path}")
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        head, rows = reader.fieldnames or [], list(reader)
    if not {"object", "leakance"} <= set(head):
        raise ValueError(f"{where} has columns object (a subcatchment with a groundwater zone) and leakance (s-1); "
                         f"it gives {sorted(head) if head else 'nothing'}")
    out, seen = {}, {}
    for n, r in enumerate(rows, start=2):
        name = (r["object"] or "").strip()
        if name not in zones:
            raise ValueError(f"{where}, line {n}: {name!r} "
                             + ("has no groundwater zone ([GROUNDWATER]) in its .inp" if name in subcatchments
                                else "isn't a subcatchment of its .inp")
                             + f"; a leakance goes under a subcatchment's zone (with a zone: "
                             f"{', '.join(zones[:8])}{f', ... {len(zones)} in all' if len(zones) > 8 else ''})")
        if name in seen:
            raise ValueError(f"{where}, line {n}: {name} is on line {seen[name]} too; a zone has one leakance")
        seen[name] = n
        try:
            v = float(r["leakance"])
        except (TypeError, ValueError):
            v = float("nan")
        if not (np.isfinite(v) and v >= 0):
            raise ValueError(f"{where}, line {n}: {name}'s leakance is s-1, 0 or more; got {r['leakance']!r}")
        out[name] = v
    return out


@dataclass
class SiteDay:
    """One day of a site, m3 (and kg), as SWMM booked it."""
    outfalls: dict[str, float]
    loads: dict[tuple[str, str], float]          # (outfall, pollutant) -> kg (or counts)
    terms: dict[str, float]                       # the site's balance, below
    recharge: np.ndarray = field(default_factory=lambda: np.zeros(0))  # m3 per mapped object
    rain_set: float = 0.0                         # m3 of rain set on the subcatchments, where the run gives it
    withdrawn: dict[str, float] = field(default_factory=dict)  # storage unit -> m3 its users took
    depth: dict[str, float] = field(default_factory=dict)      # each storage unit's depth at the day's end, m
    # water put on its subcatchments (docs/design.md, Water put on a site's subcatchments): each group's m3 as set on
    # SWMM's areas, and what SWMM put on the watered subcatchments beyond the rain set there
    watering: dict[str, float] = field(default_factory=dict)
    watering_swmm: float = 0.0
    # each subcatchment's aquifer water table at the day's end, m (NaN without one), where it has its own aquifers
    aquifer_table: np.ndarray | None = None
    # how far SWMM's precipitation may be off by its own rounding, m3 (``precipitation_rounding``)
    precipitation_rounding: float = 0.0
    # the routing step that followed the day's set inflows, s (``RAMP``); None where epaswmm-bmi doesn't give it or
    # no node's inflow was set
    inflow_ramp: float | None = None


# the site's balance, all m3 for the day: what comes in, and where it goes
INFLOWS = ("precipitation", "dry_weather_inflow", "groundwater_inflow", "rdii_inflow", "external_inflow")
OUTFLOWS = ("evaporation", "infiltration", "exfiltration", "snow_removed", "outflow", "flooding", "withdrawal",
            "storage_change", "between_surface_and_drainage", "swmm_residual")
# with its own aquifers beside MODFLOW 6 the aquifers are the site's, so the groundwater into its nodes is within it,
# "infiltration" is what fell on subcatchments without one (to MODFLOW 6's recharge), and the aquifers' terms join
AQUIFER_TERMS = ("aquifer_evaporation", "deep_percolation", "aquifer_storage_change", "between_aquifer_and_drainage",
                 "aquifer_residual")
AQUIFER_INFLOWS = tuple(t for t in INFLOWS if t != "groundwater_inflow")
AQUIFER_OUTFLOWS = OUTFLOWS + AQUIFER_TERMS


class SiteMaps:
    """What the driver does with a site's fixed facts, in whichever process the site runs: its recharge map onto
    MODFLOW 6's cells, its gages' areas and what rules and outputs read. Needs ``cfg``, ``name``, ``subcatchments``,
    ``storages``, ``gages``, ``outfalls``, ``depth0``, ``_sub_gage`` and ``_area()``."""

    map: AreaMap | None = None
    bed: np.ndarray | None = None     # per MODFLOW 6 node: in a bed's column (aquifer_beds), set by the driver
    bed_elevation: np.ndarray | None = None   # per node: its column's bed elevation, m (NaN where none given)
    ground: np.ndarray | None = None  # per node: its column's ground, m, where the zone hangs (aquifer_ground)
    leakance: np.ndarray | None = None   # per subcatchment: the leakance under its zone, s-1 (NaN without one)
    _row_head: tuple[np.ndarray, np.ndarray] | None = None   # the day's exchange by cell (aquifer_heads)

    @property
    def recharge_outfalls(self) -> list[str]:
        """Its outfalls whose water goes to MODFLOW 6's recharge on their mapped cells (``"recharge"``), in SWMM's
        order: after its subcatchments and storage units in the map and in each day's recharge."""
        return [o for o in self.outfalls if self.cfg.outfalls.get(o) == RECHARGE_ROUTE]

    def map_cells(self, node_of, cell_area: np.ndarray):
        """The recharge map: subcatchments (infiltration) and storage units (seepage) onto MODFLOW 6's cells.
        Each subcatchment's mapped area is held to SWMM's (``area_rtol``); a storage unit's cells share its seepage
        by their areas. The map is scaled to place each object's own volume, never more or less."""
        objects = self.subcatchments + self.storages + self.recharge_outfalls
        if len(set(objects)) != len(objects):
            raise ValueError(f"site {self.name}: a subcatchment, storage unit or outfall onto the recharge share a "
                             "name; the map can't tell them apart")
        amap = AreaMap.from_csv(self.cfg.recharge_map, objects, node_of)
        mapped = amap.mapped_area()
        area = self._area()
        source = np.concatenate([area, mapped[len(self.subcatchments):]])
        amap.check(cell_area, source if self.cfg.area_rtol is not None else None, self.cfg.area_rtol)
        unmapped = [o for o, m in zip(objects, mapped) if m <= 0]
        if unmapped:
            raise ValueError(f"site {self.name}: no cells in the recharge map for {unmapped}")
        self.map = amap.conserving(source)
        self._source = source

    def aquifer_heads(self, table: np.ndarray, wet: np.ndarray) -> np.ndarray:
        """The day's head under each subcatchment (m, NaN where it has no aquifer), from MODFLOW 6's water table on
        each node (``table``) and whether the node, the recharge map's cell, is wet (``wet``); and each map cell's
        own share of the exchange, for ``cell_rates`` (docs/design.md, A site's own aquifers, Each day). A cell
        gives water up only where it is wet and, with ``aquifer_beds``, in a bed's column; elsewhere its head counts
        no higher than the aquifer's bottom, so the exchange there runs down only. Where ``aquifer_beds`` gives a bed's
        elevation, the cell's head counts by its height over that bed, against the zone's water over the invert of the
        node its aquifer drains to: the zone follows the creek's bed, not its outlet's. With ``aquifer_ground``,
        elsewhere the cell's head counts by its depth under its column's ground, against the zone's water under its surface
        ([GROUNDWATER] Esurf): the zone follows the land."""
        m, n = self.map, len(self.subcatchments)
        sub = m.obj < n
        on = sub & np.asarray(self.has_aquifer, bool)[np.where(sub, m.obj, 0)]
        e = np.asarray(table, float)[m.node].copy()
        rows = np.where(sub, m.obj, 0)
        shift = np.zeros(len(e))
        if self.ground is not None:          # the zone hangs at each cell's ground: the head by its depth under it,
            g = self.ground[m.node]          # against the zone's water under its surface
            es = np.asarray(self.aquifer_surface, float)[rows]
            ok = on & np.isfinite(g) & np.isfinite(es)
            shift[ok] = g[ok] - es[ok]
        if self.bed_elevation is not None:   # on a bed with its elevation, the zone hangs at that bed: the head is
            z = self.bed_elevation[m.node]   # taken above the bed, against the zone's water above its own node
            inv = np.asarray(self.aquifer_node_invert, float)[rows]
            ok = on & np.isfinite(z) & np.isfinite(inv)
            shift[ok] = z[ok] - inv[ok]
        e -= shift
        down = ~np.asarray(wet, bool)[m.node]
        if self.bed is not None:
            down |= ~self.bed[m.node]
        bottom = np.asarray(self.aquifer_bottom, float)[rows]
        low = on & down
        e[low] = np.minimum(e[low], bottom[low])
        w = np.bincount(m.obj, weights=np.where(on, m.area, 0.0), minlength=len(m.objects))
        mean = np.bincount(m.obj, weights=np.where(on, e * m.area, 0.0), minlength=len(m.objects))
        mean = np.divide(mean, w, out=np.full(len(w), np.nan), where=w > 0)
        self._row_head = (on, e)
        return np.where(self.has_aquifer, mean[:n], np.nan)

    def cell_rates(self, day: SiteDay, n_cells: int, cell_area: np.ndarray) -> np.ndarray:
        """The day's recharge from the site, m d-1 per cell. Under a subcatchment with an aquifer beside MODFLOW 6
        each cell takes its own part of SWMM's total (``exchange_by_cell``); elsewhere the total goes by area."""
        rate = np.divide(day.recharge, self._source, out=np.zeros_like(day.recharge), where=self._source > 0)
        m = self.map
        per_row = rate[m.obj] * m.area
        if self._row_head is not None and day.aquifer_table is not None:
            on, e = self._row_head
            leakance = np.asarray(self.leakance, float)[np.where(on, m.obj, 0)]   # each row's subcatchment's
            per_row = np.where(on, exchange_by_cell(m.obj, m.area, e, np.asarray(day.aquifer_table, float),
                                                    np.asarray(day.recharge, float), on, leakance),
                              per_row)
        return np.bincount(m.node, weights=per_row, minlength=len(cell_area)) / cell_area

    def gage_area(self) -> dict[str, float]:
        """Each rain gage's subcatchments' area, m2."""
        out = {g: 0.0 for g in self.gages}
        for name, a in zip(self.subcatchments, self._area()):
            out[self._sub_gage[name]] += float(a)
        return out

    def state(self, day: SiteDay | None = None) -> dict[str, float]:
        """What rules and outputs read at the pause after a day: each outfall's and the flooding's volume that day
        (m3; zero before the first) and each storage unit's depth at its end (m)."""
        out = {f"outfall:{o}": (day.outfalls[o] if day else 0.0) for o in self.outfalls}
        out["flooding"] = day.terms["flooding"] if day else 0.0
        depth = day.depth if day else self.depth0
        for st in self.storages:
            out[f"storage:{st}"] = float(depth[st])
        return out


class SwmmSite(SiteMaps):
    """One SWMM model, stepped a day at a time: in a site's worker process (coupling/site_worker.py), or here in a
    test."""

    def __init__(self, cfg: SiteConfig, start: dt.date, days: int, folder: Path, modflow: bool,
                 rain: dict[str, np.ndarray] | None = None, watering: dict[str, np.ndarray] | None = None):
        try:
            from epaswmm_bmi import SwmmBmi
            from epaswmm_bmi.inp import read_sections
        except ImportError as e:
            raise ImportError("a [[sites]] SWMM model needs epaswmm-bmi: pip install 'basinledger[swmm]'") from e
        self.cfg, self.name = cfg, cfg.name
        if not cfg.inp.is_file():
            raise FileNotFoundError(f"site {cfg.name}: no SWMM input at {cfg.inp}")
        sections = self._sections = read_sections(cfg.inp)
        options = {t[0].upper(): t[1].upper() for t in sections.get("OPTIONS", []) if len(t) >= 2}
        self._sub_gage = {t[0]: t[1] for t in sections.get("SUBCATCHMENTS", []) if len(t) >= 2}
        # for water put into its nodes (routes.py, swmm:<site>:<node>): the routing step, whether it varies, and
        # whether the .inp has external inflows of its own
        self.routing_step = _seconds(options.get("ROUTING_STEP", "20"))
        self.wet_step = _seconds(options.get("WET_STEP", "00:05:00"))
        self.variable_step = _variable_step(options)
        self.own_inflows = bool(sections.get("INFLOWS"))
        self.ponding = options.get("ALLOW_PONDING", "NO") == "YES"
        # SWMM keeps node, outfall and storage statistics only from the report's start (stats.c); before it, flooding,
        # seepage and outfall loads would be missing from the ledger
        report = (options.get("REPORT_START_DATE"), options.get("REPORT_START_TIME", "00:00:00"))
        begin = (options.get("START_DATE"), options.get("START_TIME", "00:00:00"))
        if report[0] is not None and begin[0] is not None and _when(*report) > _when(*begin):
            raise ValueError(f"site {cfg.name}: SWMM's report starts {' '.join(report)}, after its start "
                             f"{' '.join(str(x) for x in begin)}; SWMM keeps the statistics the ledger needs only from "
                             "the report's start, so set REPORT_START_DATE and REPORT_START_TIME to the start")
        if not modflow and RECHARGE_ROUTE in cfg.outfalls.values():
            raise ValueError(f"site {cfg.name}: outfalls go to MODFLOW 6's recharge, and MODFLOW 6 isn't coupled")
        self.aquifers = bool(modflow and sections.get("GROUNDWATER"))
        if self.aquifers and cfg.aquifer_leakance is None and cfg.aquifer_deep is None:
            raise ValueError(f"site {cfg.name}: its subcatchments have SWMM aquifers ([GROUNDWATER]) and MODFLOW 6 is "
                             "coupled; one model owns each part of the groundwater (design.md, one owner per process): "
                             "remove them, and the site's infiltration goes to MODFLOW 6, or keep them as the shallow "
                             "zone over MODFLOW 6's with aquifer_leakance or aquifer_deep (design.md, A site's own "
                             "aquifers)")
        if cfg.aquifer_deep is not None and cfg.aquifer_leakance is not None:
            raise ValueError(f"site {cfg.name}: aquifer_deep and aquifer_leakance are two rules for the same water; "
                             "give one")
        if cfg.aquifer_deep is not None and not self.aquifers:
            raise ValueError(f"site {cfg.name}: aquifer_deep sends its SWMM aquifers' deep percolation to MODFLOW 6; "
                             + ("MODFLOW 6 isn't coupled" if not modflow else
                                "its .inp has no aquifers ([GROUNDWATER])"))
        if cfg.aquifer_leakance is not None and not self.aquifers:
            raise ValueError(f"site {cfg.name}: aquifer_leakance is the exchange between its SWMM aquifers and MODFLOW "
                             "6's groundwater; " + ("MODFLOW 6 isn't coupled" if not modflow else
                                                     "its .inp has no aquifers ([GROUNDWATER])"))
        # the leakance a map gives some of its subcatchments' zones (the rest take aquifer_leakance, its default)
        self._leakance_given: dict[str, float] = {}
        if cfg.aquifer_leakance_map is not None:
            self._leakance_given = read_leakance(
                cfg.aquifer_leakance_map, list(dict.fromkeys(t[0] for t in sections.get("GROUNDWATER", []) if t)),
                list(self._sub_gage), cfg.name)
        # what each pond's seepage books, and sends MODFLOW 6, must be what left it (epaswmm-bmi docs/swmm-notes.md,
        # Storage losses): SWMM's own sum per unit adds each step's rate times that step, while the unit's volume
        # loses the mean of the last step's rate and this one's. With a fixed step they are the same, and with no
        # conduit seeping the units' sums are the system's total
        seeping = seeping_storages(sections)
        conduits = seeping_conduits(sections)
        self.units_exact = not conduits and not (seeping and self.variable_step)
        if modflow:
            if seeping and self.variable_step:
                raise ValueError(
                    f"site {cfg.name}: storage units {seeping} seep, and their seepage goes to MODFLOW 6 unit by unit; "
                    f"with a variable routing step (VARIABLE_STEP {options['VARIABLE_STEP']}) SWMM's sum of a unit's "
                    "seepage is short of what left it (each step's rate times that step, while the unit loses the "
                    "mean of the last step's rate and this one's). Set VARIABLE_STEP 0 and a ROUTING_STEP short "
                    "enough that SWMM's flow routing continuity error stays small")
            if conduits:
                raise ValueError(
                    f"site {cfg.name}: conduits {conduits} seep ([LOSSES]), and MODFLOW 6 is coupled; their seepage "
                    "has no cells in the recharge map, so it would leave the ledger as SWMM's error. Set their "
                    "seepage to 0 (Basin Ledger doesn't send a conduit's seepage to MODFLOW 6 yet)")
        run_dir = folder / "sites" / cfg.name
        run_dir.mkdir(parents=True, exist_ok=True)
        inp = cfg.inp.resolve()
        self.rain = {g: np.asarray(r, float) for g, r in (rain or {}).items()}  # gage -> (days, 24) m s-1
        if self.rain:
            unknown = sorted(set(self.rain) - {t[0] for t in sections.get("RAINGAGES", [])})
            if unknown:
                raise ValueError(f"site {cfg.name}: rain names gages {unknown}, which SWMM's .inp doesn't have")
        # water put on named subcatchments, each watered subcatchment on a gage of its own carrying its gage's rain
        # and its water (docs/design.md, Water put on a site's subcatchments)
        self.watering = {g: np.asarray(v, float).copy() for g, v in (watering or {}).items()}
        self._wfactor: dict[str, dict[str, float]] = {}   # watered subcatchment -> {group: m of depth per m3}
        self._watering_gage_names: set[str] = set()
        # the groups whose water a route brings during the run (no file): added to their subcatchments' rain through
        # epaswmm-bmi, hour by hour (_run_day)
        self.route_groups = [w.name for w in cfg.watering if w.file is None]
        self._added: list[str] = []      # the subcatchments opened for it, in the .inp's order
        gages, regage = self._watering_gages(options, days) if cfg.watering else ({}, {})
        if self.rain or sections.get("FILES") or self._added:
            # the run's copy: its rain, files saved into the run's folder, and epaswmm-bmi's copy for the routes'
            # water written beside it, in the run's folder
            inp = run_dir / cfg.inp.name
            write_rain(cfg.inp, inp, self.rain, start, options.get("FLOW_UNITS", "CFS"), saves=run_dir,
                       watering=gages, regage=regage)
        toml = run_dir / "site.toml"
        # JSON strings are TOML basic strings in plain ASCII: any path (an apostrophe, a backslash, a letter outside
        # ASCII) reads back as written, whatever the platform's default encoding
        added = f"added_water = {json.dumps(self._added)}\n" if self._added else ""
        # a variable routing step, and more than one thing may put water in its nodes (its springs, routes, the
        # .inp's own inflows): epaswmm-bmi times the step after each set, which changes nothing until one is set
        if self.variable_step and (cfg.springs is not None or self.own_inflows):
            added += "inflow_ramp = true\n"
        toml.write_text(f"inp = {json.dumps(str(inp))}\nrun_dir = {json.dumps(str(run_dir.resolve()))}\n"
                        "last_update = false\n" + added, encoding="ascii")
        self.bmi = SwmmBmi(last_update=False)
        with warnings.catch_warnings():   # where it can't time the step it says so; the router refuses what needs it
            warnings.filterwarnings("ignore", message="inflow_ramp:")
            self.bmi.initialize(str(toml))
        self.inflow_ramp = RAMP in self.bmi.get_output_var_names()
        try:
            self._check(start, days)
        except BaseException:
            self.finalize()
            raise
        self.map: AreaMap | None = None
        self.depth0 = self._depths()
        self.storage0 = self._storage()   # its initial state's water (a dated handover books it: SWMM's start)
        self._prev = self._cumulative_residuals()
        self.inflows_set: list[dict[int, float]] = []   # each day's node inflow rates as set, for a restart's replay
        self.heads_set: list[np.ndarray] = []           # each day's heads under its aquifers as set, the same
        self.withdrawals_set: list[dict[int, float]] = []  # each day's storage withdrawal rates as set, the same

    def _watering_gages(self, options: dict[str, str], days: int) -> tuple[dict, dict[str, str]]:
        """The watering's gages in the run's copy (docs/design.md, Water put on a site's subcatchments): each watered
        subcatchment's water as a depth (its group's m3 over the group's area, or its share over its own area), and
        for a file's water a gage of its own carrying its gage's rain plus that depth, shared by the subcatchments of
        one gage that take the same water. Returns {new gage: (its subcatchments' gage, (days, 24) m s-1)} and
        {subcatchment: new gage}. A route's water goes on through epaswmm-bmi instead (``_added``, ``_run_day``)."""
        cfg, sections = self.cfg, self._sections
        files = [w.name for w in cfg.watering if w.file is not None]
        if files and not self.rain:
            raise ValueError(f"site {cfg.name}: its watering is written into the gages' series the run sets from its "
                             "one forcing, and the site keeps its .inp's own rain; give every gage rain from the run "
                             "(rain = {<gage> = \"forcing:<place>\"}, or \"swatplus\")")
        if self.route_groups:
            import epaswmm_bmi
            if not hasattr(epaswmm_bmi, "INPUT_ADDED"):
                raise ValueError(f"site {cfg.name}: watering {self.route_groups} take the water their routes bring "
                                 "during the run (land:<site>:<group>), which needs epaswmm-bmi 0.5.0 (water added "
                                 "on a subcatchment during the run); this is "
                                 f"{getattr(epaswmm_bmi, '__version__', 'an older one')}")
            from epaswmm_bmi import added
            if added.WHY_NOT:
                raise ValueError(f"site {cfg.name}: watering {self.route_groups} take the water their routes bring "
                                 f"during the run, and epaswmm-bmi can't add water here: {added.WHY_NOT}")
        if sections.get("TEMPERATURE") and options.get("IGNORE_SNOWMELT", "NO") != "YES":
            raise ValueError(f"site {cfg.name}: its .inp has air temperatures ([TEMPERATURE]), so SWMM would turn a "
                             "gage's water to snow below its dividing temperature (and scale it by the gage's snow "
                             "catch factor); watering on a site with snow isn't built. Set IGNORE_SNOWMELT YES, or "
                             "take [TEMPERATURE] out, if the site has no snow")
        groups = [w.name for w in cfg.watering]
        if set(self.watering) != set(groups) or any(v.shape != (days, 24) for v in self.watering.values()):
            raise ValueError(f"site {cfg.name}: watering for {sorted(self.watering)}, each (days, 24); its groups are "
                             f"{groups}, {days} days")
        rows = {t[0]: t for t in sections.get("SUBCATCHMENTS", []) if len(t) >= 4}
        # each area as SWMM will hold it: the .inp's acres or hectares through SWMM's own conversion (its factors are
        # rounded, so a hectare is 10,000.0043 m2), so the depth puts the group's water on SWMM's land
        from epaswmm_bmi.units import Units
        units = Units(options.get("FLOW_UNITS", "CFS").upper())
        self._warea_inp = {}
        for w in cfg.watering:
            unknown = [s for s, _ in w.subcatchments if s not in rows]
            if unknown:
                raise ValueError(f"site {cfg.name}: watering {w.name!r} names subcatchments {unknown}, which SWMM's "
                                 ".inp doesn't have")
            area = {s: float(units.area(_float_of(rows[s][3]))) for s, _ in w.subcatchments}
            flat = [s for s, a in area.items() if not a > 0]
            if flat:
                raise ValueError(f"site {cfg.name}: watering {w.name!r}: subcatchments {flat} have no area")
            self._warea_inp.update(area)
            total = sum(area.values())
            for s, share in w.subcatchments:
                self._wfactor.setdefault(s, {})[w.name] = 1.0 / total if w.by_area else share / area[s]
        routed = set(self.route_groups)
        self._added = [s for s in rows if s in self._wfactor and routed & set(self._wfactor[s])]
        self._filed = [s for s in rows if s in self._wfactor and set(self._wfactor[s]) - routed]
        taken = {t[0] for t in sections.get("RAINGAGES", []) if t}
        gages, regage, seen = {}, {}, {}
        for s in self._filed:                # the .inp's order
            gage = self._sub_gage[s]
            filed = {g: f for g, f in self._wfactor[s].items() if g not in routed}
            key = (gage, tuple(sorted(filed.items())))
            if key not in seen:
                n = len(seen) + 1
                while f"BLW{n}_{gage}" in taken:
                    n += 1
                name = f"BLW{n}_{gage}"
                taken.add(name)
                rate = self.rain[gage].copy()
                for g, f in sorted(filed.items()):
                    rate = rate + self.watering[g] * f / 3600.0
                gages[name] = (gage, rate)
                seen[key] = name
            regage[s] = seen[key]
        self._watering_gage_names = set(gages)
        return gages, regage

    # ---------- restarts: the site replayed (docs/design.md, A nested site's mass and heat, part 4) ----------
    def set_inflows(self, rates: dict[int, float]):
        """The day's inflow rate (m3 s-1) into each node a route reaches, set before its day and kept."""
        from epaswmm_bmi import INPUT_INFLOW
        for i, q in rates.items():
            self.bmi.set_value_at_indices(INPUT_INFLOW, np.array([i]), np.array([q]))
        self.inflows_set.append(dict(rates))

    def set_withdrawals(self, rates: dict[int, float]):
        """The day's withdrawal rate (m3 s-1) asked of each storage unit a route draws from (its index among the
        storage units), set before its day and kept; SWMM takes it while the unit is above its minimum depth."""
        if rates:
            from epaswmm_bmi import INPUT_WITHDRAWAL
            for k, q in rates.items():
                self.bmi.set_value_at_indices(INPUT_WITHDRAWAL, np.array([k]), np.array([q]))
        self.withdrawals_set.append(dict(rates))

    def set_aquifer_heads(self, heads: np.ndarray):
        """The day's head under each subcatchment (m, NaN where it has no aquifer), MODFLOW 6's at the day's start:
        each SWMM aquifer's deep percolation is then leakance x (its water table - that head), computed by SWMM at
        each runoff step (epaswmm-bmi), with each subcatchment's own leakance. Set before its day and kept."""
        import epaswmm_bmi as eb
        heads = np.asarray(heads, float)
        i = np.flatnonzero(self.has_aquifer)
        if not np.all(np.isfinite(heads[i])):
            raise ValueError(f"site {self.name}: no head under subcatchments "
                             f"{[self.subcatchments[j] for j in i if not np.isfinite(heads[j])]}")
        self.bmi.set_value_at_indices(eb.INPUT_BOTTOM_HEAD, i, heads[i])
        if not self.heads_set:
            self.bmi.set_value_at_indices(eb.INPUT_LEAKANCE, i, self.leakance[i])
        self.heads_set.append(heads.copy())

    def inp_hash(self) -> str:
        return hashlib.sha256(self.cfg.inp.read_bytes()).hexdigest()

    def saved_state(self) -> tuple[dict, dict[str, np.ndarray]]:
        """What a restart needs to replay the site: the .inp's hash, each day's inflows as set (JSON), and each
        gage's hourly rain as set so far (arrays)."""
        days = len(self.inflows_set)
        meta = {"inp_sha256": self.inp_hash(), "days": days,
                "inflows": [[[int(i), float(q)] for i, q in d.items()] for d in self.inflows_set],
                "withdrawals": [[[int(k), float(q)] for k, q in d.items()] for d in self.withdrawals_set]}
        arrays = {g: r[:days] for g, r in self.rain.items()}
        for g, v in self.watering.items():   # each group's water as set, m3 an hour (a restart keeps the warm-up's)
            arrays[WATERING_SAVED + g] = v[:days]
        if self.aquifers and self.cfg.aquifer_leakance is not None:   # with aquifer_deep no head is set
            arrays[AQUIFER_HEADS] = np.array(self.heads_set).reshape(days, len(self.subcatchments))
        return meta, arrays

    def set_route_water(self, day: int, water: dict[str, np.ndarray]):
        """The water the routes brought each group with no file for day ``day`` (0-based), m3 in each of its 24
        hours, set before its day and kept (a restart replays it)."""
        for g, v in water.items():
            if g not in self.route_groups:
                raise ValueError(f"site {self.name}: watering {g!r} isn't a group taking a route's water "
                                 f"({self.route_groups})")
            v = np.asarray(v, float)
            if v.shape != (24,) or not np.all(np.isfinite(v)) or np.any(v < 0):
                raise ValueError(f"site {self.name}: watering {g!r} on day {day}: 24 hours of water, each 0 or "
                                 f"more m3; got {v!r}")
            self.watering[g][day] = v

    def _run_day(self, day: int):
        """SWMM to the end of day ``day``: at once, or with the routes' water, in pieces, each hour's water set on its
        subcatchments as a rate (m s-1, the hour's m3 by each subcatchment's factor) from the hour's start, and SWMM
        stopped wherever it changes, so each hour puts exactly its water on (epaswmm-bmi, added water)."""
        b = self.bmi
        end = min((day + 1) * DAY, b.get_end_time())
        if not self._added:
            b.update_until(end)
            return
        from epaswmm_bmi import INPUT_ADDED
        rates = sum(self.watering[g][day][:, None] * f[None, :] for g, f in self._added_factor.items()) / 3600.0
        h = 0
        while h < 24 and day * DAY + h * 3600.0 < end:
            k = h + 1
            while k < 24 and np.array_equal(rates[k], rates[h]):
                k += 1
            b.set_value_at_indices(INPUT_ADDED, self._added_index, rates[h])
            b.update_until(min(day * DAY + k * 3600.0, end))
            h = k

    def replay(self, meta: dict):
        """Run SWMM through the saved days with their inputs, unbooked, so its state is the unbroken run's: the same
        steps (``_run_day``: update_until each midnight, and each change of a route's water) from the same start with
        the same rain (in the run's copy), inflows and water."""
        if meta["inp_sha256"] != self.inp_hash():
            raise ValueError(f"site {self.name}: its .inp ({self.cfg.inp}) changed since the state was saved; a "
                             "restart replays the site's warm-up, which would be another site's")
        b = self.bmi
        withdrawals = meta.get("withdrawals") or [[] for _ in meta["inflows"]]
        heads = meta.get(AQUIFER_HEADS)
        by_head = self.aquifers and self.cfg.aquifer_leakance is not None
        if by_head and (heads is None or len(heads) != len(meta["inflows"])):
            raise ValueError(f"site {self.name}: the saved state has no heads under its aquifers for its days")
        for day, (rates, wd) in enumerate(zip(meta["inflows"], withdrawals)):
            self.set_inflows({int(i): float(q) for i, q in rates})
            self.set_withdrawals({int(k): float(q) for k, q in wd})
            if by_head:
                self.set_aquifer_heads(heads[day])
            self._run_day(day)
        self._prev = self._cumulative_residuals()
        if self.aquifers:
            self._aq_prev = self._aquifer_totals()

    def _aquifer_totals(self) -> dict[str, float]:
        """SWMM's aquifers since its start, m3 (epaswmm-bmi's continuity), and the water they hold now."""
        a = self.bmi.continuity()["aquifers"]
        return {k: a[k] for k in ("infiltration", "upper_evaporation", "lower_evaporation", "deep_percolation",
                                  "lateral_outflow")} | {"stored": a["final_stored"]}

    def _check(self, start: dt.date, days: int):
        b, cfg = self.bmi, self.cfg
        begin = dt.datetime.combine(start, dt.time())
        if b.start_datetime != begin and cfg.start is not None:
            raise ValueError(f"site {cfg.name}: SWMM starts {b.start_datetime}; its land is handed over {begin} (from) "
                             "and SWMM's model is the site from then: START_DATE and START_TIME must be that day at "
                             "00:00")
        if b.start_datetime != begin:
            raise ValueError(f"site {cfg.name}: SWMM starts {b.start_datetime}; the run starts {begin} (START_DATE "
                             "and START_TIME must be the run's first day at 00:00)")
        if b.get_end_time() < days * DAY - 1e-6:
            raise ValueError(f"site {cfg.name}: SWMM runs {b.get_end_time() / DAY:.6f} days ({b.get_end_time():.0f} s); "
                             f"the run needs {days} ({days * DAY:.0f} s): END_DATE and END_TIME at 00:00 the day after "
                             "the run's last")
        outfalls = b.object_ids(2)
        missing = [o for o in outfalls if o not in cfg.outfalls]
        unknown = [o for o in cfg.outfalls if o not in outfalls]
        if missing:
            raise ValueError(f"site {cfg.name}: SWMM outfalls with no route: {missing} (every outfall's water goes "
                             "somewhere in the ledger)")
        if unknown:
            raise ValueError(f"site {cfg.name}: outfalls {unknown} aren't SWMM outfalls ({outfalls})")
        if cfg.flooding is None and not self.ponding:
            raise ValueError(f"site {cfg.name}: SWMM drops flooded water (ALLOW_PONDING NO); give the site a flooding "
                             "route, or let SWMM pond it")
        self.outfalls = outfalls
        self.pollutants = list(b.pollutants)
        from epaswmm_bmi.inp import pollutant_units
        for sp, pol in cfg.species.items():  # the SWMM pollutant carrying each species, in mass
            if pol not in self.pollutants:
                raise ValueError(f"site {cfg.name}: species {sp} is carried by {pol!r}, which isn't one of SWMM's "
                                 f"pollutants {self.pollutants}")
            units = b.get_var_units(load_total(pol, pollutant_units(self._sections).get(pol, "")))
            if units != "kg":
                raise ValueError(f"site {cfg.name}: species {sp}'s pollutant {pol} is in {units}, not a mass "
                                 "(MG/L or UG/L in [POLLUTANTS])")
        self.subcatchments = b.object_ids(0) if b.get_grid_size(0) else []
        self.storages = b.object_ids(3) if b.get_grid_size(3) else []
        # its .inp's gages: the watering's own gages in the run's copy are the watering's, apart from the rain
        self.gages = [g for g in (b.object_ids(4) if b.get_grid_size(4) else [])
                      if g not in self._watering_gage_names]
        self.nodes = b.object_ids(1)
        from epaswmm_bmi import INPUT_INFLOW
        self.inflow_index = {n: int(b.get_object_index(INPUT_INFLOW, n)) for n in self.nodes}
        units = pollutant_units(self._sections)
        self.pollutant_units = {p: units.get(p, "") for p in self.pollutants}
        if self.rain and set(self.rain) != set(self.gages):
            raise ValueError(f"site {cfg.name}: rain gives gages {sorted(self.rain)}, not all of SWMM's "
                             f"{self.gages}: one forcing, so every gage or none")
        self._gage_area = self.gage_area()
        if self._wfactor:
            self._watering_check()
        self.has_aquifer = np.zeros(len(self.subcatchments), dtype=bool)
        flow_units = {t[0].upper(): t[1].upper() for t in self._sections.get("OPTIONS", [])
                      if len(t) >= 2}.get("FLOW_UNITS", "CFS")
        self.aquifer_bottom = aquifer_bottoms(self._sections, self.subcatchments, flow_units)
        self.aquifer_node_invert = aquifer_node_inverts(self._sections, self.subcatchments, flow_units)
        self.aquifer_surface = aquifer_surfaces(self._sections, self.subcatchments, flow_units)
        if self.aquifers:
            import epaswmm_bmi as eb
            if not hasattr(eb, "INPUT_LEAKANCE"):
                raise ValueError(f"site {cfg.name}: its own aquifers beside MODFLOW 6 need epaswmm-bmi with SWMM's "
                                 "aquifers (0.4.0)")
            if eb.INPUT_LEAKANCE not in b.get_input_var_names():
                from epaswmm_bmi import groundwater
                raise ValueError(f"site {cfg.name}: epaswmm-bmi can't reach SWMM's aquifers here: "
                                 f"{groundwater.WHY_NOT or 'its aquifer variables are not offered'}")
            self.has_aquifer = np.isfinite(self._value(WATER_TABLE))
            self._aq_prev = self._aquifer_totals()
            off = [s for s in self._leakance_given
                   if s not in self.subcatchments or not self.has_aquifer[self.subcatchments.index(s)]]
            if off:
                raise ValueError(f"site {cfg.name}: aquifer_leakance map {cfg.aquifer_leakance_map}: SWMM has no "
                                 f"aquifer under {off}")
            if cfg.aquifer_leakance is not None:
                self.leakance = np.array([self._leakance_given.get(s, cfg.aquifer_leakance) if on else np.nan
                                          for s, on in zip(self.subcatchments, self.has_aquifer)], float)
        if cfg.withdrawals:  # storage units users draw from (routes.py, a swmm: withdrawal)
            from epaswmm_bmi import bmi as eb
            if not hasattr(eb, "INPUT_WITHDRAWAL"):
                raise ValueError(f"site {cfg.name}: withdrawals need epaswmm-bmi with storage withdrawals (0.3.0)")
            unknown = [n for n in cfg.withdrawals if n not in self.storages]
            if unknown:
                raise ValueError(f"site {cfg.name}: withdrawals from {unknown}, which aren't SWMM storage units "
                                 f"({self.storages}); a junction holds almost no water")
            if self.variable_step:
                raise ValueError(f"site {cfg.name}: withdrawals step with SWMM's routing step, which must be fixed "
                                 "(VARIABLE_STEP 0)")
            for n, floor in cfg.withdrawals.items():
                k = b.get_object_index(eb.INPUT_FLOOR, n)
                b.set_value_at_indices(eb.INPUT_FLOOR, np.array([k]), np.array([floor]))

    def _watering_check(self):
        """Once SWMM is open: each watered subcatchment's area as SWMM holds it (its depth was worked out from the
        .inp's), and what each group puts on SWMM's areas per m3 of its water (1 to round-off)."""
        area = self._area()
        idx = {s: i for i, s in enumerate(self.subcatchments)}
        off = [s for s, a in self._warea_inp.items() if abs(area[idx[s]] - a) > 1e-9 * a]
        if off:
            raise ValueError(f"site {self.name}: SWMM holds watered subcatchments {off} at "
                             f"{[float(area[idx[s]]) for s in off]} m2, and its .inp gives "
                             f"{[self._warea_inp[s] for s in off]} m2 by its area column through SWMM's units")
        # a file's water is in SWMM's precipitation on its subcatchments, beyond their rain; a route's is apart
        # (epaswmm-bmi's added water)
        self._watered = np.array([idx[s] for s in self._filed], dtype=np.intp)
        self._watered_rain = [(self._sub_gage[s], float(area[idx[s]])) for s in self._filed]
        self._wset = {g: sum(f[g] * float(area[idx[s]]) for s, f in self._wfactor.items() if g in f)
                      for g in self.watering}
        if self._added:   # each opened subcatchment's index in the input, and its m of depth per m3 of each route's
            from epaswmm_bmi import INPUT_ADDED
            self._added_index = np.array([self.bmi.get_object_index(INPUT_ADDED, s) for s in self._added],
                                         dtype=np.intp)
            self._added_factor = {g: np.array([self._wfactor[s].get(g, 0.0) for s in self._added])
                                  for g in self.route_groups}

    def _area(self) -> np.ndarray:
        if not self.subcatchments:
            return np.zeros(0)
        return self._value("subcatchment__area")

    # ---------- the day ----------
    def _value(self, name: str) -> np.ndarray:
        b = self.bmi
        if name not in b.get_output_var_names():
            return np.zeros(0)
        out = np.empty(b.get_grid_size(b.get_var_grid(name)))
        return b.get_value(name, out)

    def _sum(self, name: str) -> float:
        return float(self._value(name).sum())

    def _cumulative_residuals(self) -> float:
        c = self.bmi.continuity()
        return c["land_surface"]["residual"] + c["drainage_system"]["residual"]

    def advance_day(self, day: int) -> SiteDay:
        """Run SWMM to the end of day ``day`` (0-based) and return the day as SWMM booked it."""
        b = self.bmi
        b.mark()
        storage0 = self._storage()
        self._run_day(day)
        rain_set = sum(float(r[day].sum()) * 3600.0 * self._gage_area[g] for g, r in self.rain.items())
        out = dict(zip(self.outfalls, self._value(since(OUTFALL))))
        loads = {}
        for p in self.pollutants:
            v = self._value(since(load_total(p, self.pollutant_units[p])))
            for o, kg in zip(self.outfalls, v):
                loads[(o, p)] = float(kg)
        infil = self._value(since(SUB + "infiltration_volume_flow_rate")) if self.subcatchments else np.zeros(0)
        exfil = self._value(since(UNIT + "exfiltration_volume_flow_rate")) if self.storages else np.zeros(0)
        # seepage: the units' own sums where they are what left (a fixed step, or no pond seeping, and no conduit
        # seeping; always beside MODFLOW 6, where each unit's sum is what its cells get), so a site books the same
        # with or without MODFLOW 6; otherwise the system's total, what left whatever the step
        exfil_system = self._sum(since(DRAIN + "exfiltration_volume_flow_rate"))
        infil_system = self._sum(since(LAND + "infiltration_volume_flow_rate"))
        # the precipitation as the subcatchments got it: SWMM's system total is one running sum of every subcatchment's
        # every step, so once large it rounds each day's water (1e-5 m3 a day on 300 km2 watered daily), and the
        # forcing's rain is checked against it; the difference is SWMM's own error, in its residual below
        precip_system = self._sum(since(LAND + "precipitation_leq-volume_flow_rate"))
        precip = (float(self._value(since(SUB + "precipitation_leq-volume_flow_rate")).sum()) if self.subcatchments
                  else precip_system)
        rounding = precipitation_rounding(self._sum(SUB + "precipitation_leq-volume_flow_rate"), self.wet_step,
                                          len(self.rain))
        res = self._cumulative_residuals()
        t = {
            "precipitation": precip,
            "dry_weather_inflow": self._sum(since(DRAIN_IN.format("dry-weather"))),
            "groundwater_inflow": self._sum(since(DRAIN_IN.format("groundwater"))),
            "rdii_inflow": self._sum(since(DRAIN_IN.format("rdii"))),
            "external_inflow": self._sum(since(DRAIN_IN.format("external"))),
            "evaporation": self._sum(since(LAND + "evaporation_volume_flow_rate"))
                           + self._sum(since(DRAIN + "evaporation_volume_flow_rate")),
            "infiltration": float(infil.sum()) if self.subcatchments else infil_system,
            "exfiltration": float(exfil.sum()) if self.storages and self.units_exact else exfil_system,
            "snow_removed": self._sum(since(LAND + "snow-removal_volume_flow_rate")),
            "outflow": self._sum(since(DRAIN_OUT)),
            "flooding": self._sum(since(DRAIN + "flooding_volume_flow_rate")),
            "storage_change": self._storage() - storage0,
            # runoff (and LID drains) on SWMM's runoff clock, less what reached the drainage system on its routing
            # clock, less runon between subcatchments: water between the two parts of SWMM at midnight
            "between_surface_and_drainage": (self._sum(since(LAND + "runoff_volume_flow_rate"))
                                             + self._sum(since(LAND + "lid-drain_volume_flow_rate"))
                                             - self._sum(since(LAND + "runon_volume_flow_rate"))
                                             - self._sum(since(DRAIN_IN.format("wet-weather")))),
            "swmm_residual": res - self._prev,
        }
        # the system's own terms where the units' differ, so the site still closes on SWMM's error
        t["swmm_residual"] += ((exfil_system - t["exfiltration"]) + (infil_system - t["infiltration"])
                               + (precip - precip_system))
        self._prev = res
        withdrawn = {}
        if self.cfg.withdrawals:  # what users took from the storage units, out of SWMM's outflow (epaswmm-bmi)
            w = self._value(since(UNIT + "withdrawal_volume_flow_rate"))
            withdrawn = {st: float(v) for st, v in zip(self.storages, w)}
        t["withdrawal"] = sum(withdrawn.values())
        if self.aquifers:  # its aquifers are the site's own: MODFLOW 6 gets their deep percolation, up or down
            infil = self._aquifer_day(t, infil)
        recharge = np.concatenate([infil, exfil, [out[o] for o in self.recharge_outfalls]])
        wset, wswmm = {}, 0.0
        if self._wfactor:   # the watering apart from the rain (docs/design.md, Water put on a site's subcatchments)
            for g, v in self.watering.items():   # as set on SWMM's areas: each hour's depth over each subcatchment
                wset[g] = float(v[day].sum()) * self._wset[g]
            if self._filed:   # a file's water: in SWMM's precipitation on its subcatchments, beyond their rain
                precip = self._value(since(SUB + "precipitation_leq-volume_flow_rate"))
                rain_there = sum(float(self.rain[gage][day].sum()) * 3600.0 * a for gage, a in self._watered_rain)
                wswmm = float(precip[self._watered].sum()) - rain_there
            if self._added:   # a route's: booked apart from the precipitation by epaswmm-bmi
                wswmm += self._sum(since(LAND_ADDED))
            t["watering"] = sum(wset.values())
            # the forcing's rain alone, which the rain checks compare
            t["precipitation"] -= sum(v for g, v in wset.items() if g not in self.route_groups)
        table = (np.asarray(self._value(WATER_TABLE), float)
                 if self.aquifers else None)
        return SiteDay(out, loads, t, recharge, rain_set, withdrawn, self._depths(), wset, wswmm, table, rounding,
                       self._inflow_ramp())

    def _inflow_ramp(self) -> float | None:
        """The routing step that followed the day's set inflows, s, where epaswmm-bmi gives it (``RAMP``): SWMM took
        each inflow set as its rate over the day less its change of rate times half of this."""
        nodes = sorted(self.inflows_set[-1]) if self.inflows_set else []
        if not self.inflow_ramp or not nodes:
            return None
        ramp = self._value(RAMP)[nodes]
        if not np.all(np.isfinite(ramp)) or ramp.min() != ramp.max() or not 0.0 < ramp[0] <= self.routing_step:
            raise AssertionError(f"site {self.name}: the routing step after the day's inflows were set reads "
                                 f"{sorted(set(ramp.tolist()))} s at its nodes; one step, at most its ROUTING_STEP "
                                 f"({self.routing_step} s), is expected")
        return float(ramp[0])

    def _aquifer_day(self, t: dict[str, float], infil: np.ndarray) -> np.ndarray:
        """The day's aquifer terms into ``t`` (AQUIFER_TERMS), and the recharge per subcatchment: the deep percolation
        SWMM booked under each with an aquifer (negative where water came up), the infiltration under the rest.
        "infiltration" becomes the latter's; what SWMM's aquifers took of the former's beside it, the difference to
        their own infiltration, is in "aquifer_residual" with their own error."""
        now = self._aquifer_totals()
        d = {k: now[k] - self._aq_prev[k] for k in now if k != "stored"}
        stored_change = now["stored"] - self._aq_prev["stored"]
        self._aq_prev = now
        deep = self._value(since(DEEP_PERCOLATION))
        on = self.has_aquifer
        if self.cfg.aquifer_deep is not None and np.any(deep[on] < 0):
            up = [self.subcatchments[i] for i in np.flatnonzero(on & (deep < 0))]
            raise ValueError(f"site {self.name}: the .inp's own deep percolation brought water up under "
                             f"{up[:8]}{f', ... {len(up)} in all' if len(up) > 8 else ''}; with aquifer_deep it runs "
                             "down only, since MODFLOW 6's head is not in it (aquifer_leakance exchanges both ways)")
        t["infiltration"] = float(infil[~on].sum())
        t["aquifer_evaporation"] = d["upper_evaporation"] + d["lower_evaporation"]
        t["deep_percolation"] = float(deep.sum())
        t["aquifer_storage_change"] = stored_change
        t["between_aquifer_and_drainage"] = d["lateral_outflow"] - t["groundwater_inflow"]
        own = (d["infiltration"] - t["aquifer_evaporation"] - d["deep_percolation"] - d["lateral_outflow"]
               - stored_change)
        t["aquifer_residual"] = own + (float(infil[on].sum()) - d["infiltration"]) + (d["deep_percolation"]
                                                                                       - t["deep_percolation"])
        return np.where(on, deep, infil)

    def _depths(self) -> dict[str, float]:
        """Each storage unit's depth now, m."""
        if not self.storages:
            return {}
        depth = dict(zip(self.nodes, self._value("node_water__depth")))
        return {st: float(depth[st]) for st in self.storages}

    def facts(self) -> dict:
        """What the driver keeps of the site, which doesn't change over the run (SiteMaps, routes.py, the driver)."""
        return {"outfalls": self.outfalls, "pollutants": self.pollutants, "pollutant_units": self.pollutant_units,
                "subcatchments": self.subcatchments, "storages": self.storages, "gages": self.gages,
                "nodes": self.nodes, "inflow_index": self.inflow_index, "area": self._area(),
                "_sub_gage": self._sub_gage, "routing_step": self.routing_step, "variable_step": self.variable_step,
                "own_inflows": self.own_inflows, "inflow_ramp": self.inflow_ramp, "ponding": self.ponding,
                "units_exact": self.units_exact,
                "depth0": self.depth0, "rain_gages": sorted(self.rain), "storage0": self.storage0,
                "aquifers": self.aquifers, "has_aquifer": self.has_aquifer, "route_groups": self.route_groups,
                "aquifer_bottom": self.aquifer_bottom, "aquifer_node_invert": self.aquifer_node_invert,
                "aquifer_surface": self.aquifer_surface, "leakance": self.leakance}

    def _storage(self) -> float:
        return sum(self._sum(v) for v in STORES)

    def finalize(self):
        self.bmi.finalize()


def file_word(raw: str, section: str | None) -> tuple[list[str], int, str] | None:
    """The file a line of an .inp names: its words, which one is the file, and the comment after them; None where it
    names none. After FILE in [RAINGAGES], [TIMESERIES] and [TEMPERATURE], and the last word in [FILES]. (In
    [EVAPORATION], FILE takes the [TEMPERATURE] file's evaporation and is followed by pan coefficients.)"""
    import shlex
    body, sep, comment = raw.partition(";")
    try:   # not POSIX rules: a backslash is a Windows path's separator, not an escape; SWMM's own quotes stripped
        words = [w[1:-1] if len(w) >= 2 and w[0] == w[-1] == '"' else w for w in shlex.split(body, posix=False)]
    except ValueError:
        return None
    at = None
    if section in ("RAINGAGES", "TIMESERIES", "TEMPERATURE") and "FILE" in [w.upper() for w in words]:
        at = [w.upper() for w in words].index("FILE") + 1
    elif section == "FILES" and len(words) >= 3:
        at = len(words) - 1
    return None if at is None or at >= len(words) else (words, at, sep + comment if sep else "")


def file_line(words: list[str], tail: str) -> str:
    """``file_word``'s words as a line again."""
    return " ".join(f'"{w}"' if " " in w else w for w in words) + tail


def _absolute_files(raw: str, section: str | None, base: Path, saves: Path | None = None) -> str:
    """A line's file name made absolute (the copy is in the run's folder), from ``base`` (the .inp's folder); a file
    SWMM saves ([FILES] SAVE) from ``saves`` if given, so runs of one .inp side by side don't write one file."""
    named = file_word(raw, section)
    if named is None or Path(named[0][named[1]]).is_absolute():
        return raw
    words, at, tail = named
    if section == "FILES" and saves is not None and words[0].upper() == "SAVE":
        base = saves
    words[at] = str((base / words[at]).resolve())
    return file_line(words, tail)


def _variable_step(options: dict[str, str]) -> bool:
    """Whether SWMM routes with a variable step: dynamic wave with VARIABLE_STEP above 0 (dynwave.c,
    dynwave_getRoutingStep); other routing takes the fixed ROUTING_STEP."""
    try:
        courant = float(options.get("VARIABLE_STEP", "0"))
    except ValueError:
        return False
    return options.get("FLOW_ROUTING", "KINWAVE") == "DYNWAVE" and courant > 0.0


def _float_of(token: str) -> float:
    try:
        return float(token)
    except ValueError:
        return 0.0


def seeping_storages(sections: dict[str, list[list[str]]]) -> list[str]:
    """Storage units that seep: a saturated conductivity above 0 after the area relation, surcharge depth and
    evaporation fraction, alone or as Green-Ampt's middle value (node.c, storage_readParams; exfil.c,
    exfil_readStorageParams)."""
    out = []
    for t in sections.get("STORAGE", []):
        if len(t) < 6:
            continue
        n = 6 if t[4].upper() == "TABULAR" else 8          # a curve's name, or three shape coefficients
        rest = t[n + 2:]                                   # after the surcharge depth and evaporation fraction
        ksat = _float_of(rest[0]) if len(rest) == 1 else _float_of(rest[1]) if len(rest) >= 3 else 0.0
        if ksat > 0.0:
            out.append(t[0])
    return out


def seeping_conduits(sections: dict[str, list[list[str]]]) -> list[str]:
    """Conduits with a seepage rate above 0 in [LOSSES] (link.c, conduit_getLossRate)."""
    return [t[0] for t in sections.get("LOSSES", []) if len(t) >= 6 and _float_of(t[5]) > 0.0]


def _when(date: str, time: str = "00:00:00") -> dt.datetime:
    """A SWMM date as SWMM reads it (month/day/year, leading zeros or not, or the month by name: JAN-01-2010) and
    time of day."""
    months = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
    m, d, y = date.replace("-", "/").split("/")
    month = months.index(m[:3].upper()) + 1 if m[:1].isalpha() else int(m)
    return dt.datetime(int(y), month, int(d)) + dt.timedelta(seconds=_seconds(time))


def _seconds(hms: str) -> float:
    """SWMM's step options: HH:MM:SS, or seconds."""
    if ":" in hms:
        parts = [float(x) for x in hms.split(":")]
        while len(parts) < 3:
            parts.append(0.0)
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return float(hms)


def precipitation_rounding(total: float, wet_step: float, gages: int) -> float:
    """How far a day's precipitation, as SWMM reports it, may be off by SWMM's own rounding, m3. SWMM adds each
    runoff step's rain to each subcatchment's running total since the run's start, and a day's rain is the change in
    those totals, so each step can round by half a unit in the last place of the total, and the two ends by as much.
    The steps are at most a day of wet steps plus one more at each change in a gage's hourly rain. ``total`` is the
    totals' sum at the day's end: the bound grows as the run goes on (about 6e-4 m3 a day after eight years on
    Kenney Fort's 1,263 subcatchments)."""
    steps = 86400.0 / wet_step + 24 * max(gages, 1) + 2
    return steps * np.finfo(float).eps * abs(total)


def exchange_by_cell(obj: np.ndarray, area: np.ndarray, head: np.ndarray, table: np.ndarray, total: np.ndarray,
                     on: np.ndarray, leakance: float | np.ndarray) -> np.ndarray:
    """Each map row's share of its subcatchment's exchange with MODFLOW 6, m3 (positive down), adding to SWMM's total
    (``total``, m3 per object). A row whose head (as ``aquifer_heads`` counts it) stands over the aquifer's water
    table at the day's end (``table``) gives water up, leakance x area x that height for the day; a row under it
    takes water, leakance x area x that depth. SWMM's total is the linear sum of the two only while nothing caps it: where it took less down (an
    empty zone) the takers' shares shrink, where less came up (the taper by the surface) the givers' do, so water
    that came up under one cell never funds another's going down beyond what SWMM booked. Rows off ``on`` get 0.
    ``leakance``: one for every row, or each row's own (its subcatchment's)."""
    n = len(total)
    t = np.asarray(table, float)[np.where(on, obj, 0)]
    gap = np.where(on, (t - head) * leakance * DAY, 0.0)   # m: > 0 the row takes water, < 0 it gives
    down = np.bincount(obj, weights=np.where(gap > 0, gap * area, 0.0), minlength=n)
    up = np.bincount(obj, weights=np.where(gap < 0, -gap * area, 0.0), minlength=n)
    q = np.asarray(total, float)[:n]
    # scale the takers (fd) or the givers (fu) so that down x fd - up x fu = q, changing as little as can be: less
    # down than the linear sum shrinks the takers (then, past nothing, more givers); less up shrinks the givers
    fd, fu = np.ones(n), np.ones(n)
    with np.errstate(divide="ignore", invalid="ignore"):
        less_down = q < down - up
        a = less_down & (down > 0) & (q + up >= 0)
        fd = np.where(a, (q + up) / down, fd)
        b = less_down & ~a & (up > 0) & (q <= 0)
        fd, fu = np.where(b, 0.0, fd), np.where(b, -q / up, fu)
        c = ~less_down & (up > 0) & (down - q >= 0)
        fu = np.where(c, (down - q) / up, fu)
        d = ~less_down & ~c & (down > 0) & (q >= 0)
        fu, fd = np.where(d, 0.0, fu), np.where(d, q / down, fd)
    fit = a | b | c | d
    share = np.where(gap > 0, gap * area * fd[obj], gap * area * fu[obj])
    # where no split fits (every row at the table, or the total against every row's way): SWMM's total by area
    w = np.bincount(obj, weights=np.where(on, area, 0.0), minlength=n)
    by_area = np.divide(q, w, out=np.zeros(n), where=w > 0)[obj] * area
    return np.where(on, np.where(fit[obj], share, by_area), 0.0)


def aquifer_bottoms(sections: dict, subcatchments: list[str], flow_units: str) -> np.ndarray:
    """Each subcatchment's aquifer bottom, m (NaN without one): [GROUNDWATER]'s own Ebot where it gives one, else
    its aquifer's in [AQUIFERS]; feet with US flow units."""
    aq = {t[0]: t[10] for t in sections.get("AQUIFERS", []) if len(t) > 10}
    gw = {t[0]: (t[11] if len(t) > 11 and t[11] != "*" else aq.get(t[1])) for t in sections.get("GROUNDWATER", [])
          if len(t) > 1}
    scale = 0.3048 if flow_units in US_UNITS else 1.0
    return np.array([float(gw[s]) * scale if gw.get(s) is not None else np.nan for s in subcatchments])


def aquifer_surfaces(sections: dict, subcatchments: list[str], flow_units: str) -> np.ndarray:
    """Each subcatchment's aquifer's ground surface ([GROUNDWATER] Esurf), m (NaN without one); feet with US flow
    units."""
    es = {t[0]: float(t[3]) for t in sections.get("GROUNDWATER", []) if len(t) > 3}
    scale = 0.3048 if flow_units in US_UNITS else 1.0
    return np.array([es[s] * scale if s in es else np.nan for s in subcatchments])


def aquifer_node_inverts(sections: dict, subcatchments: list[str], flow_units: str) -> np.ndarray:
    """The invert of the node each subcatchment's aquifer drains to ([GROUNDWATER]), m (NaN without one); feet with
    US flow units."""
    invert = {t[0]: float(t[1]) for sec in ("JUNCTIONS", "OUTFALLS", "STORAGE", "DIVIDERS")
              for t in sections.get(sec, []) if len(t) > 1}
    node = {t[0]: t[2] for t in sections.get("GROUNDWATER", []) if len(t) > 2}
    scale = 0.3048 if flow_units in US_UNITS else 1.0
    return np.array([invert[node[s]] * scale if node.get(s) in invert else np.nan for s in subcatchments])


US_UNITS = ("CFS", "GPM", "MGD")      # SWMM's rain is in/hr with these flow units, mm/hr with CMS, LPS, MLD


def write_rain(inp: Path, out: Path, rain: dict[str, np.ndarray], start: dt.date, flow_units: str = "CFS",
               saves: Path | None = None, watering: dict | None = None, regage: dict[str, str] | None = None):
    """A copy of ``inp`` whose gages take ``rain`` (gage -> (days, 24) m s-1 from ``start``): each gage's line
    becomes an hourly intensity series of its own (``BL_<gage>``, in the .inp's rain units), its snow catch factor
    kept; its files made absolute (files SWMM saves into ``saves``, if given); the rest of the file as written,
    bytes outside UTF-8 included. ``watering`` (new gage -> (its subcatchments' gage, (days, 24) m s-1)) adds gages
    after the gage they stand for, each with its series and that gage's snow catch factor, and ``regage``
    (subcatchment -> new gage) puts those subcatchments on them (SwmmSite._watering_gages)."""
    watering, regage = watering or {}, regage or {}
    from epaswmm_bmi.inp import _tokens    # SWMM's names: double-quoted ones kept whole
    per = 3.6e6 / (25.4 if flow_units.upper() in US_UNITS else 1.0)   # m s-1 -> in/hr or mm/hr
    lines = Path(inp).read_text(encoding="utf-8", errors="surrogateescape").splitlines()
    out_lines, section, seen = [], None, set()
    for raw in lines:
        line = raw.split(";", 1)[0].strip()
        if line.startswith("[") and "]" in line:
            section = line[1:line.index("]")].strip().upper()
            out_lines.append(raw)
            continue
        words = _tokens(line)
        raw = _absolute_files(raw, section, Path(inp).resolve().parent, saves)
        if section == "RAINGAGES" and words and words[0] in rain:
            scf = words[3] if len(words) > 3 else "1.0"
            name = f'"{words[0]}"' if " " in words[0] else words[0]
            series_name = f'"BL_{words[0]}"' if " " in words[0] else f"BL_{words[0]}"
            out_lines.append(f"{name} INTENSITY 1:00 {scf} TIMESERIES {series_name}  ; the run's rain (Basin Ledger)")
            for g, (of, _) in watering.items():
                if of == words[0]:
                    out_lines.append(f"{_quoted(g)} INTENSITY 1:00 {scf} TIMESERIES {_quoted('BL_' + g)}  ; the run's "
                                     f"rain on {of}'s watered subcatchments, and their water (Basin Ledger)")
            seen.add(words[0])
            continue
        if section == "SUBCATCHMENTS" and len(words) >= 2 and words[0] in regage:
            out_lines.append(" ".join(_quoted(w) for w in [words[0], regage[words[0]], *words[2:]])
                             + "  ; on the gage with its water (Basin Ledger)")
            continue
        out_lines.append(raw)
    missing = sorted(set(rain) - seen)
    if missing:
        raise ValueError(f"{inp}: no [RAINGAGES] lines for {missing}")
    series = ["", "[TIMESERIES]", ";; the run's rain, hourly (Basin Ledger, coupling/swmm.py write_rain)"]
    first = dt.datetime.combine(start, dt.time())
    for g, r in [*rain.items(), *((g, r) for g, (_, r) in watering.items())]:
        ts = f'"BL_{g}"' if " " in g else f"BL_{g}"
        for i, v in enumerate(np.asarray(r, float).ravel()):
            when = first + dt.timedelta(hours=i)
            series.append(f"{ts} {when:%m/%d/%Y %H:%M} {v * per:.12g}")
        when = first + dt.timedelta(hours=np.asarray(r).size)
        series.append(f"{ts} {when:%m/%d/%Y %H:%M} 0")
    if not rain:
        series = []
    Path(out).write_text("\n".join(out_lines + series) + "\n", encoding="utf-8", errors="surrogateescape")


def _quoted(name: str) -> str:
    """A SWMM name as written in an .inp: double-quoted where it has a space."""
    return f'"{name}"' if " " in name else name


def _slug(name: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# epaswmm-bmi's totals (0.6.0): each a time integral of a rate since the run's start, read since the day's mark
# (``since``, epaswmm-bmi's ``windowed`` with ``SINCE_MARK``)
SUB = "subcatchment_water__time_integral_of_"
UNIT = "storage-unit_water__time_integral_of_"
LAND = "land_surface_water__time_integral_of_"
DRAIN = "drainage-system_water__time_integral_of_"
DRAIN_IN = "drainage-system_water~incoming~{}__time_integral_of_volume_flow_rate"   # dry-weather, rdii, external, ...
DRAIN_OUT = "drainage-system_water~outgoing__time_integral_of_volume_flow_rate"
LAND_ADDED = "land_surface_water~added__time_integral_of_volume_flow_rate"
OUTFALL = "outfall_water__time_integral_of_volume_flow_rate"
DEEP_PERCOLATION = "subcatchment_aquifer_water__time_integral_of_deep_percolation_volume_flow_rate"
WATER_TABLE = "subcatchment_aquifer_sat-zone_top__elevation"
STORES = ("drainage-system_water__volume", "land_surface_water__volume",
          "land_surface_snowpack__liquid-equivalent_volume")


def since(total: str) -> str:
    """A total's name since the last mark (the day's start)."""
    from epaswmm_bmi import SINCE_MARK, windowed
    return windowed(total, SINCE_MARK)


def load_total(pollutant: str, units: str) -> str:
    """A pollutant's load through each outfall since the run's start: kg, or a count for a count pollutant (#/L),
    whose names say number in place of mass (epaswmm-bmi 0.6.0)."""
    quantity = "number" if units.upper() == "#/L" else "mass"
    return f"outfall_water_{_slug(pollutant)}__time_integral_of_{quantity}_flow_rate"

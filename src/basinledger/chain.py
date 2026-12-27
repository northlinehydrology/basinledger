"""Water systems: sources -> distribution -> customers -> sewer, septic, land and consumption -> plant -> outfall.

A system is accounting, not a model (docs/design.md, "Water systems with customers"). Each day it takes its
customers' demand and its users' withdrawals, asks its sources for the production that needs, and places the water in
the hydrologic models through routes:

    demand      = the customer classes' demand + the users' withdrawals from the tap
    asked       = demand / (1 - losses)               from the sources, by share or in priority up to capacity
    produced    = what the sources delivered          known after the models' day
    share       = produced / asked                    every customer, user, loss and return scales by it
    delivered   = share x demand                      the rest unmet
    losses      = produced - delivered                leaks (to the ground) + unaccounted (consumed)
    each class  = sewered + septic + land + consumed   the class's delivered water, by its shares
    sewer       = the classes' sewered + the users' returns (+ inflow and infiltration, if given)

Returns leave the next day: the sewer becomes tomorrow's plant outflow, and the septic water and leaks go to the
ground tomorrow (the delivery is only known after the day, and a return enters the models before it). The plant's
outflow goes to its outfall, less what other systems take from it as a source (``effluent:<system>``, reuse).

A class's water put on the land (``land``, a share, with ``land_to`` on the class): irrigation with the system's
water, a reclaimed-water system's record on a SWMM site's subcatchments and SWAT+'s fields, say. ``land_to`` takes
what a component's takes (below): a ``land:<name>`` route, ``land:<site>:<group>``, ``offsite:<name>``, or a list of
``{route, share}``. The class's water at the day's share delivered is ``land:<class>``; the classes' sum is held
overnight (``held_to_land``) and each route's part leaves the next day (``to_land:<route>``), as a component's land
return does. Refused: ``land`` with no ``land_to``, ``land_to`` with no ``land`` above 0, a route of another kind,
and, with transport, a class with ``land`` (its mass isn't built).

The outfall may be a water user, ``outfall = "user:<name>"``: a wastewater stabilization lagoon, say, that holds the
town's sewage for months and discharges in its permit's windows. The day's plant outflow (yesterday's sewer, as for
any outfall) is that user's inflow: the driver sets its component's ``water_user_inflow_water__volume_flux`` to it
(and the component reports it back as ``water_user_water__inflow_volume_flux``),
steps the user after the plant's release, and the user's return (its discharge) and ground return (its seepage) go
to their routes that same day, its evaporation booked as consumption (users.py; docs/design.md, "A plant's outfall
into a water user"). The user states no withdrawal: it is ``plant:<system>``.

Config (one ``[[utilities]]`` table per system):

    name = "town"
    sources = [{route = "swat:place_of_use:intake", share = 0.7}, {route = "well:pw2", share = 0.3}]
                               # share: a constant, or 12 monthly values; or priority = 1, 2, ... and capacity
                               # (m3 s-1, the last may leave it out); a route, "effluent:<system>", or
                               # "utility:<system>" (wholesale from its tap)
    # shares = "town_shares.csv"   # or dated shares: date, then a column per source's route (its sources then
                               # {route} alone), each row summing to 1 and held until the next date
    losses = 0.10              # share of production
    leaks = {share = 0.5, to = "ground:town_leaks"}   # of the losses, to the ground; the rest unaccounted
    customers = [{name = "homes", demand = "homes.csv", sewered = 0.8, consumed = 0.2},
                 {name = "edge", demand = 0.001, septic = 0.9, septic_to = "ground:edge", consumed = 0.1},
                 {name = "parks", demand = "parks.csv", land = 1.0, land_to = "land:parks"}]
                               # demand: m3 s-1, 12 monthly values (m3 s-1), or a CSV of date and m3 by day
                               # shares summing to 1: sewered, septic (septic_to), land (land_to), consumed (the rest)
    outfall = "swat:point_source:wwtp"   # or "outfall:<name>", or "user:<name>", a user the plant's outflow feeds
    # outfalls = [{route = "swat:point_source:east", share = 0.7, effluent = {nitrate = 0.01}},
    #             {route = "swat:point_source:west", share = 0.3}]   # or the sewer split across plants (B17)
    # with transport (docs/design.md, Mass through the human-system routes), kg m-3 by species:
    effluent = {nitrate = "wwtp_dmr.csv", chloride = "sewer"}  # the plant's outflow: a constant, 12 monthly values,
                               # a CSV (date, then a column per species, each row held to the next), or "sewer"
                               # (the sewer's mass passes through)
    septic_effluent = {nitrate = 0.04, chloride = 0.08}          # what septic water carries to the water table
                               # (the same forms, or "tap", the mixed water's); a class's own wins
    # a source's {route, ..., concentration = {chloride = 0.02}} states its water's [A]

A system's sewer may be split across plants (design 0028, B17): ``outfalls = [{route, share, effluent,
temperature}, ...]`` in place of ``outfall``, each share a constant or 12 monthly values summing to 1, or dated in
``outfall_shares = "file.csv"`` (date, a column per outfall's route, each row summing to 1 and held to the next date).
Yesterday's sewer leaves through each plant at today's share; each plant has its own effluent (its ``effluent``
over the system's, by species) and temperature. Reuse takes from every plant in proportion to its outflow [A]. Under
``utility:<name>:``, ``plant:<route>:outflow`` = ``outfall:<route>`` + ``plant:<route>:reuse`` for each, and the
system's ``plant_outflow``, ``outfall`` and ``reuse`` are their sums. A user can't be one of several outfalls.

A system's demand from a component (design 0028, B3; Andrew's decision 3, Dec 6, 2026: split by job): with
``component = "package.module:Class"`` (and its ``config``, ``forcing``, ``inputs`` and ``variables`` as a user's),
the town's own demand, its losses and where its water goes come from a BMI component stepped each day before the
system plans; the chain keeps its sources and their split, the users on its tap, reuse, sales, the overnight hold,
the shortfall and the routes. It never models demand, and the component never chooses a route. Each day
(``component_day``, volumes in m3) the component gives its production (withdrawal), its classes (indoor, outdoor,
pool, commercial: ``water_user_<class>_water__volume_flux``), its losses (``water_user_loss_water__volume_flux``) and
its returns by destination: ``sewer`` to the plant, ``ground`` to ``ground_to`` (septic water and leaks), ``land`` to
``land_to`` (lawns' water), the rest consumed; ``ground_to`` and ``land_to`` may be ``offsite:<name>``, leaving the
area with no model behind them (a service area outside the models' domain, or a run with none). Either may be a list
of ``{route, share}``, shares summing to 1, each route taking its share of the day's water (a town's lawns on a SWMM
site, ``land:<site>:<group>``, and on SWAT+'s fields). The users on the tap are asked at the component's loss share [A].
The day's share of production delivered scales the component's day as it does a class's; returns to the ground
and the land leave the next day, as septic water does. ``customers_in_record`` (true, or a list of users) gives the
component the in-record users' withdrawal and return, for a campus inside its city's record.

Wholesale between systems (design 0028, B16): a source may be another system's tap, ``utility:<seller>``. The
buyer's day asks the seller for its share of production; the sale joins the seller's demand beside its classes and
users (``sales``, ``sale:<buyer>``), so the seller produces it from its own sources with its own losses [A], and what
the seller delivered of it is what the buyer's source delivered, at the seller's share. Booked at both ends:
``utility:<seller>:sale:<buyer>`` = ``utility:<buyer>:source:utility:<seller>:requested`` and the same delivered.
Buyers plan before their sellers and sellers settle before their buyers (``ordered``); a cycle is refused. With
transport the sale carries the seller's mixed water.

The first form still reads: ``demand`` (m3 s-1) is a class of existing customers, ``sewered`` its sewered share
(the rest consumed), ``infiltration`` water from outside into the sewer (inflow and infiltration).

Inflow and infiltration (design 0028, B18): ``infiltration`` is a constant (m3 s-1), 12 monthly values (m3 s-1, the
same each day of the month), or a dated CSV (``date,m3_s``, each row held until the next date, a day before the first
refused): a series the study states and sources [A], not a constant fitted beside a flat indoor class, with which it
is collinear. It carries no mass [A].

Ledger accounts, all m3 a day, under ``utility:<name>:``; the pairs are in ``declare``. With transport, each
species' mass, kg, under ``utility:<name>:<species>:`` (``mass_release``, ``mass_settle``; pairs in
``declare_mass``): the sources' concentrations mixed by what each delivered, carried by everything the system
delivers, loses and leaks; each class's septic water at its septic effluent concentration; the sewer's mass the tap
water's in the sewered water and the users' returns; the plant's outflow at its effluent concentration the day it
leaves; outdoor use's and unaccounted water's mass dropped, booked as leaving.
"""

from __future__ import annotations

import bisect
import csv
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

from .temperature import stated_temperature
from .units import DAY

# a system's component's names (design 0028, section 3, and S3's SupplySystemBmi; B3)
COMPONENT_CLASSES = ("indoor", "outdoor", "pool", "commercial")
CLASS_VOLUME = "water_user_{}_water__volume_flux"                  # m3 s-1, a class's water delivered by the town
CLASS_UNMET = "water_user_{}_water__unmet_demand_volume_flux"      # m3 s-1, a class's demand the town didn't meet
UNMET = "water_user_water__unmet_demand_volume_flux"
LOSS = "water_user_loss_water__volume_flux"                        # m3 s-1, distribution losses
RETURN_TO = "water_user_water__{}_return_volume_flux"              # m3 s-1, by destination: sewer, ground, land
DESTINATIONS = ("sewer", "ground", "land")
DAY_RATIO = "water_user_water__day_over_mean_ratio"                # 1, the day's demand over its mean [A: name]
CUSTOMER_IN = "water_user_customer_water__{}_volume_flux"          # m3 s-1 inputs: withdrawal, return (in-record users)
CUSTOMER_OUT = ("from_indoor", "uncovered")                         # m3 s-1 outputs, water_user_customer_water__<>_.. [A]
RESTRICTION = "water_user_outdoor_water__restriction_fraction"     # 1 input, the share of outdoor use cut

EFFLUENT = "effluent:"
TAP_OF = "utility:"  # a source that is another system's tap: wholesale (B16)
TAP, SEWER = "tap", "sewer"  # a return at the system's mixed water's concentration; a plant passing its sewer through


class Quality:
    """A stated concentration through time, kg m-3: a constant, 12 monthly values, or dated values from a CSV
    (``date``, then a column per species, each row held until the next date; a day before the first is refused).
    ``keyword``: ``"tap"`` or ``"sewer"``, a concentration the system works out (``None`` for a stated one)."""

    _tables: dict = {}  # a CSV read once: path -> [(date, {column: value})]

    def __init__(self, where: str, species: str, spec, base: Path | None, keywords: tuple[str, ...]):
        self.where, self.keyword, self.monthly, self.dated = where, None, None, None
        if isinstance(spec, str) and spec in keywords:
            self.keyword = spec
        elif isinstance(spec, str):
            path = Path(spec) if Path(spec).is_absolute() or base is None else Path(base) / spec
            if path not in Quality._tables:
                with open(path, newline="") as f:
                    Quality._tables[path] = sorted((dt.date.fromisoformat(r["date"]), r) for r in csv.DictReader(f))
            rows = Quality._tables[path]
            if not rows or species not in rows[0][1]:
                raise ValueError(f"{where}: {path} has no column {species!r}")
            self.dated = ([d for d, _ in rows], [float(r[species]) for _, r in rows])
            if min(self.dated[1]) < 0:
                raise ValueError(f"{where}: {path} has a concentration below zero")
        else:
            self.monthly = _monthly(where, spec)
            if min(self.monthly) < 0:
                raise ValueError(f"{where}: a concentration below zero")

    def on(self, day: dt.date) -> float:
        if self.monthly is not None:
            return self.monthly[day.month - 1]
        dates, values = self.dated
        i = bisect.bisect_right(dates, day) - 1
        if i < 0:
            raise ValueError(f"{self.where}: no concentration on or before {day} (the table starts {dates[0]})")
        return values[i]


def _qualities(where: str, spec, base: Path | None, keywords: tuple[str, ...]) -> dict[str, Quality]:
    if not isinstance(spec, dict):
        raise ValueError(f"{where} is {{<species> = kg m-3, 12 monthly values, a CSV or {' or '.join(keywords)}}}; "
                         f"got {spec!r}")
    return {sp: Quality(f"{where} {sp}", sp, v, base, keywords) for sp, v in spec.items()}


def _monthly(where: str, v) -> list[float]:
    """A constant or 12 monthly values, as 12 values."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return [float(v)] * 12
    if isinstance(v, (list, tuple)) and len(v) == 12:
        return [float(x) for x in v]
    raise ValueError(f"{where}: a constant or 12 monthly values; got {v!r}")


@dataclass
class Source:
    route: str
    share: float | list[float] | None = None   # a constant or 12 monthly values
    priority: int | None = None
    capacity: float | None = None              # m3 s-1, with priority
    concentration: dict = field(default_factory=dict)  # species -> kg m-3 of its water, stated [A]
    fallback: str | None = None   # another source's route: what a flow-by held back of this one is asked of it
    floor: float | dict | None = None  # on a reservoir's intake: a share of its pool (or {m3 = ...}) it never draws below

    @property
    def effluent(self) -> str | None:
        return self.route[len(EFFLUENT):] if self.route.startswith(EFFLUENT) else None

    @property
    def seller(self) -> str | None:
        """The system this source buys from (wholesale, ``utility:<seller>``), or None."""
        return self.route[len(TAP_OF):] if self.route.startswith(TAP_OF) else None


@dataclass
class Customers:
    """A class of customers: its demand and where its water goes."""
    name: str
    demand: list[float] | dict[dt.date, float]  # 12 monthly m3 s-1, or m3 by date
    sewered: float = 1.0
    septic: float = 0.0
    consumed: float = 0.0
    septic_to: str | None = None
    septic_effluent: dict = field(default_factory=dict)  # species -> Quality, over the system's
    land: float = 0.0            # the share put on the land (irrigation with the system's water), through land_to
    land_to: list = field(default_factory=list)  # [(route, share), ...]: each route's part of the class's land water

    def on(self, day: dt.date) -> float:
        """The class's demand on the day, m3."""
        if isinstance(self.demand, dict):
            return self.demand.get(day, 0.0)
        return self.demand[day.month - 1] * DAY


def _customers(system: str, c: dict, base: Path | None) -> Customers:
    where = f"utility {system}: customers {c.get('name')!r}"
    if set(c) - {"name", "demand", "sewered", "septic", "septic_to", "land", "land_to", "consumed",
                 "septic_effluent"} or "name" not in c or "demand" not in c:
        raise ValueError(f"{where}: takes name, demand, sewered, septic, septic_to, land, land_to, consumed and "
                         f"septic_effluent; got {sorted(c)}")
    d = c["demand"]
    if isinstance(d, str):
        path = Path(d) if Path(d).is_absolute() or base is None else Path(base) / d
        with open(path, newline="") as f:
            demand = {dt.date.fromisoformat(r["date"]): float(r["m3"]) for r in csv.DictReader(f)}
    else:
        demand = _monthly(where + " demand", d)
    sewered, septic = float(c.get("sewered", 0.0)), float(c.get("septic", 0.0))
    land = c.get("land", 0.0)
    if isinstance(land, bool) or not isinstance(land, (int, float)):
        raise ValueError(f"{where}: land is a share, 0 to 1; got {land!r}")
    land = float(land)
    consumed = float(c.get("consumed", 1.0 - sewered - septic - land))  # the rest, as before land (x - 0.0 is x)
    if "consumed" not in c and -1e-9 <= consumed < 0:  # the shares stated are 1 to a float's rounding: none consumed
        consumed = 0.0
    if min(sewered, septic, land, consumed) < 0 or abs(sewered + septic + land + consumed - 1.0) > 1e-9:
        raise ValueError(f"{where}: sewered, septic, land and consumed must be shares that add up to 1")
    if septic > 0 and not str(c.get("septic_to", "")).startswith("ground:"):
        raise ValueError(f"{where}: septic water needs septic_to, a ground: route")
    if land > 0 and "land_to" not in c:
        raise ValueError(f"{where}: land water needs land_to, a land: route or offsite:<name>, or a list of "
                         "{route, share}")
    if "land_to" in c and not land > 0:
        raise ValueError(f"{where}: land_to goes with land, the class's share put on the land (above 0); got land = "
                         f"{land!r}")
    land_to = _return_split(f"{system}: customers {c['name']!r}", "land_to", "land:", c["land_to"]) if land > 0 else []
    return Customers(c["name"], demand, sewered, septic, consumed, c.get("septic_to"),
                     _qualities(f"{where} septic_effluent", c.get("septic_effluent", {}), base, (TAP,)),
                     land, land_to)


def _plant_temperature(name: str, c: dict) -> list | None:
    """A utility's stated plant outflow temperature: only for an outfall to a SWAT+ point source or a HEC-RAS boundary,
    where its heat reaches a stream."""
    t = stated_temperature(f"utility {name}: temperature", c.get("temperature"))
    if t is not None and not str(c.get("outfall", "")).startswith(("swat:point_source:", "ras:")):
        raise ValueError(f"utility {name}: temperature is stated for an outfall to {c.get('outfall')!r}; only an "
                         "outfall to a SWAT+ point source or a HEC-RAS boundary (ras:) carries its heat to a stream")
    return t


@dataclass
class Outfall:
    """One of a system's plants, when its sewer is split across several (B17): its route, its share of the sewer (a
    constant or 12 monthly values; None with dated shares), its own effluent over the system's, and its temperature."""
    route: str
    share: float | list[float] | None = None
    effluent: dict = field(default_factory=dict)  # species -> Quality
    temperature: list | None = None


def _outfalls(name: str, c: dict, base: Path | None) -> list[Outfall]:
    if "outfall" in c and "outfalls" in c:
        raise ValueError(f"utility {name}: outfall or outfalls, not both")
    if "outfalls" not in c:
        if "outfall_shares" in c:
            raise ValueError(f"utility {name}: outfall_shares go with outfalls")
        return []
    if "temperature" in c:
        raise ValueError(f"utility {name}: with outfalls, each states its own temperature")
    out = []
    for o in c["outfalls"]:
        if not isinstance(o, dict) or "route" not in o or set(o) - {"route", "share", "effluent", "temperature"}:
            raise ValueError(f"utility {name}: each of outfalls is {{route, share, effluent, temperature}}; got {o!r}")
        r = str(o["route"])
        where = f"utility {name}: outfall {r}"
        if r.startswith(("user:", "utility:", "effluent:")):
            raise ValueError(f"{where}: one of several outfalls goes to a route (a point source, outfall: or "
                             "offsite:), not a user or a system")
        share = o.get("share")
        if share is not None:
            share = _monthly(where + " share", share)
            if min(share) < 0:
                raise ValueError(f"{where}: a share below zero")
        out.append(Outfall(r, share, _qualities(f"{where} effluent", o.get("effluent", {}), base, (SEWER,)),
                           _plant_temperature(name, {"outfall": r, "temperature": o.get("temperature")})))
    if len(out) < 1 or len({o.route for o in out}) != len(out):
        raise ValueError(f"utility {name}: outfalls are one or more distinct routes")
    dated = "outfall_shares" in c
    given = [o.share is not None for o in out]
    if dated and any(given):
        raise ValueError(f"utility {name}: with outfall_shares from a table, outfalls take no share")
    if not dated and not all(given):
        raise ValueError(f"utility {name}: each of outfalls takes a share (or give outfall_shares, a dated table)")
    if not dated:
        for m in range(12):
            total = sum(o.share[m] for o in out)
            if abs(total - 1.0) > 1e-9:
                raise ValueError(f"utility {name}: outfall shares sum to {total}, not 1" + (f" (month {m + 1})" if m else ""))
    return out


COMPONENT_KEYS = {"component", "config", "forcing", "inputs", "variables", "ground_to", "land_to",
                  "customers_in_record"}
DEMAND_KEYS = {"customers", "demand", "sewered", "losses", "leaks", "septic_effluent"}  # the component's job


def _component(name: str, c: dict, base: Path | None) -> dict | None:
    """A system's demand from a component (B3): its spec, with ``config`` made absolute."""
    if "component" not in c:
        extra = sorted((COMPONENT_KEYS - {"component"}) & set(c))
        if extra:
            raise ValueError(f"utility {name}: {extra} go with a component"
                             + (" (a class of customers' land water takes land_to on the class, beside its land "
                                "share)" if "land_to" in extra else ""))
        return None
    clash = sorted(DEMAND_KEYS & set(c))
    if clash:
        raise ValueError(f"utility {name}: with a component, its demand, losses and returns are the component's; "
                         f"{clash} can't be given too")
    spec = {k: c[k] for k in COMPONENT_KEYS if k in c}
    if spec.get("config"):
        p = Path(str(spec["config"]))
        spec["config"] = p if p.is_absolute() or base is None else (Path(base) / p).resolve()
    for k, kind in (("ground_to", "ground:"), ("land_to", "land:")):  # or offsite: (leaving the area, no model)
        if k in spec:
            _return_split(name, k, kind, spec[k])
    rec = spec.get("customers_in_record", False)
    if not isinstance(rec, bool) and not (isinstance(rec, list) and all(isinstance(x, str) for x in rec)):
        raise ValueError(f"utility {name}: customers_in_record is true, false or a list of users; got {rec!r}")
    return spec


def _return_split(name: str, key: str, kind: str, given) -> list[tuple[str, float]]:
    """A component's ``ground_to`` or ``land_to``, or a class of customers' ``land_to``: one route, or a list of
    {route, share} with shares summing to 1 (each route its share of the day's water: a town's lawns on a SWMM site
    and on SWAT+'s fields, say). Each route is a ``<kind>`` route or ``offsite:<name>``. Returns [(route, share),
    ...]."""
    if isinstance(given, str):
        parts = [(given, 1.0)]
    elif isinstance(given, list) and given and all(isinstance(x, dict) for x in given):
        for x in given:
            if set(x) != {"route", "share"} or not isinstance(x["route"], str) or isinstance(x["share"], bool) \
                    or not isinstance(x["share"], (int, float)) or not x["share"] > 0:
                raise ValueError(f"utility {name}: {key} is a route, or a list of {{route, share}} with each share "
                                 f"above 0; got {x!r}")
        parts = [(x["route"], float(x["share"])) for x in given]
        total = sum(sh for _, sh in parts)
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"utility {name}: {key}'s shares add up to {total:.9g}; each is its route's part of the "
                             "day's water, so together 1")
        routes = [r for r, _ in parts]
        if len(set(routes)) != len(routes):
            raise ValueError(f"utility {name}: {key} names a route twice: {routes}")
    else:
        raise ValueError(f"utility {name}: {key} is a {kind} route or offsite:<name>, or a list of {{route, share}}; "
                         f"got {given!r}")
    for r, _ in parts:
        if not r.startswith((kind, "offsite:")):
            raise ValueError(f"utility {name}: {key} is a {kind} route or offsite:<name>; got {r!r}")
    return parts


def _infiltration(name: str, spec, base: Path | None):
    """A system's inflow and infiltration (B18): m3 s-1, 12 monthly values, or a dated CSV (date, m3_s)."""
    where = f"utility {name}: infiltration"
    if isinstance(spec, str):
        path = Path(spec) if Path(spec).is_absolute() or base is None else Path(base) / spec
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        if not rows or set(rows[0]) != {"date", "m3_s"}:
            raise ValueError(f"{where}: {path} has the columns date and m3_s (m3 s-1, held to the next date)")
        out = sorted((dt.date.fromisoformat(r["date"]), float(r["m3_s"])) for r in rows)
        if len({d for d, _ in out}) != len(out):
            raise ValueError(f"{where}: {path} gives a date twice")
        values = [v for _, v in out]
    elif isinstance(spec, bool):
        raise ValueError(f"{where}: m3 s-1, 12 monthly values, or a CSV; got {spec!r}")
    else:
        out = _monthly(where, spec)
        values = out
        out = float(spec) if isinstance(spec, (int, float)) else out
    if min(values) < 0 or not all(v == v and abs(v) != float("inf") for v in values):
        raise ValueError(f"{where}: finite, and not below zero")
    return out


def _dated_shares(name: str, spec, base: Path | None, routes: set[str], what: str) -> list:
    """A table of dated shares (date, then a column per route; each row summing to 1, held to the next date)."""
    path = Path(spec)
    path = path if path.is_absolute() or base is None else Path(base) / path
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    out = sorted((dt.date.fromisoformat(r["date"]), {k: float(v) for k, v in r.items() if k != "date"}) for r in rows)
    if not out:
        raise ValueError(f"utility {name}: {path} has no shares")
    for date, row in out:
        if set(row) != routes:
            raise ValueError(f"utility {name}: the {what}' columns {sorted(row)} aren't its {what} {sorted(routes)}")
        if abs(sum(row.values()) - 1.0) > 1e-9 or min(row.values()) < 0:
            raise ValueError(f"utility {name}: {what} shares on {date} sum to {sum(row.values())}, not 1")
    return out


def _on(name: str, table: list, day: dt.date) -> dict:
    i = bisect.bisect_right([d for d, _ in table], day) - 1
    if i < 0:
        raise ValueError(f"utility {name}: no shares on or before {day} (the table starts {table[0][0]})")
    return table[i][1]


@dataclass
class UtilityChain:
    name: str
    sources: list[Source]
    outfall: str
    losses: float = 0.0
    demand: float = 0.0          # the first form: m3 s-1 of existing customers
    sewered: float = 1.0
    infiltration: float | list = 0.0  # m3 s-1 into the sewer, water from outside: a constant, 12 monthly values, or
                                      # [(date, m3 s-1), ...] each held to the next date (B18)
    customers: list[Customers] = field(default_factory=list)
    leaks: float = 0.0           # share of the losses to the ground
    leaks_to: str | None = None
    shares: list = field(default_factory=list)  # [(date, {route: share}), ...] sorted, each held to the next date
    effluent: dict = field(default_factory=dict)         # species -> Quality: the plant's outflow
    septic_effluent: dict = field(default_factory=dict)  # species -> Quality: septic water at the water table
    temperature: list | None = None  # the plant's outflow, C, 12 months, for the stream temperature (none: the ground's)
    component: dict | None = None    # the system's demand from a component (B3): its spec, ground_to and land_to
    outfalls: list = field(default_factory=list)       # Outfall: the sewer split across plants (B17); one by default
    outfall_shares: list = field(default_factory=list)  # [(date, {route: share}), ...], dated outfall shares
    # the day, between plan and settle
    _withdrawals: float = field(default=0.0, repr=False)
    _returns: float = field(default=0.0, repr=False)          # users' returns to this sewer, scaled (settle)
    _day: dict = field(default_factory=dict, repr=False)
    # held overnight: tomorrow's plant outflow, septic water and leaks; reuse asked of this plant today
    held: dict = field(default_factory=lambda: {"sewer": 0.0, "ground": {}, "kg": {}}, repr=False)
    # each species' mixed concentration on the day last settled (its users' intake), and its plant outflow's today
    concentration: dict = field(default_factory=dict, repr=False)
    _effluent_c: dict = field(default_factory=dict, repr=False)
    _return_parts: list = field(default_factory=list, repr=False)  # users' returns: (m3, {species: kg reported})
    _mass_day: dict = field(default_factory=dict, repr=False)
    _reuse_asked: dict = field(default_factory=dict, repr=False)
    _reuse_given: dict = field(default_factory=dict, repr=False)
    _sales_asked: dict = field(default_factory=dict, repr=False)  # buyer -> m3 it asked of this tap today
    _cday: dict | None = field(default=None, repr=False)  # the component's day (component_day), m3
    component_classes: list = field(default_factory=list, repr=False)  # its classes, set when it starts
    in_record: list = field(default_factory=list, repr=False)  # the users on its tap inside its component's record
    _planned: bool = field(default=False, repr=False)
    # operating rules on its sources (docs/design/flow-by-and-storage.md): the day's caps on source routes (m3 s-1,
    # a flow-by's and a floor's, set by the driver before the plan), and whether it books what they held back
    caps: dict = field(default_factory=dict, repr=False)
    tracked: bool = field(default=False, repr=False)

    def __post_init__(self):
        if not self.outfalls:
            self.outfalls = [Outfall(self.outfall, [1.0] * 12, {}, self.temperature)]
        self.outfall = self.outfalls[0].route
        self._split = {self.outfall: 1.0}
        if self.demand and not any(c.name == "existing" for c in self.customers):
            self.customers.insert(0, Customers("existing", [self.demand] * 12, self.sewered, 0.0,
                                               1.0 - self.sewered))
        if not self.sources:
            raise ValueError(f"utility {self.name}: no sources")
        prio = [s.priority is not None for s in self.sources]
        if any(prio) and not all(prio):
            raise ValueError(f"utility {self.name}: sources take shares or priorities, not both")
        if self.shares:
            if any(prio) or any(s.share is not None for s in self.sources):
                raise ValueError(f"utility {self.name}: with shares from a table, sources take neither a share nor "
                                 "a priority")
            routes = {s.route for s in self.sources}
            for date, row in self.shares:
                if set(row) != routes:
                    raise ValueError(f"utility {self.name}: the shares' columns {sorted(row)} aren't its sources "
                                     f"{sorted(routes)}")
                if abs(sum(row.values()) - 1.0) > 1e-9 or min(row.values()) < 0:
                    raise ValueError(f"utility {self.name}: shares on {date} sum to {sum(row.values())}, not 1")
        elif not any(prio):
            for m in range(12):
                total = sum(_monthly(f"utility {self.name}: {s.route} share", s.share)[m] for s in self.sources)
                if abs(total - 1.0) > 1e-9:
                    raise ValueError(f"utility {self.name}: source shares sum to {total}, not 1"
                                     + (f" (month {m + 1})" if m else ""))
        if not 0 <= self.losses < 1 or not 0 <= self.sewered <= 1 or not 0 <= self.leaks <= 1:
            raise ValueError(f"utility {self.name}: losses must be in [0, 1), sewered and leaks in [0, 1]")
        if self.leaks > 0 and not str(self.leaks_to or "").startswith("ground:"):
            raise ValueError(f"utility {self.name}: leaks need to, a ground: route")
        routes = [s.route for s in self.sources]
        for s in self.sources:
            if s.fallback is not None:
                if s.fallback not in routes or s.fallback == s.route:
                    raise ValueError(f"utility {self.name}: source {s.route}'s fallback {s.fallback!r} isn't another "
                                     f"of its sources ({', '.join(routes)})")
                if s.priority is not None:
                    raise ValueError(f"utility {self.name}: priority sources switch by themselves once a flow-by caps "
                                     f"one; {s.route} takes no fallback")
            if s.floor is not None:
                if not s.route.startswith("swat:place_of_use:"):
                    raise ValueError(f"utility {self.name}: source {s.route}: a floor is on a SWAT+ reservoir's intake "
                                     "(swat:place_of_use:)")
                f = s.floor
                if not ((isinstance(f, (int, float)) and not isinstance(f, bool) and 0 <= f <= 1) or (
                        isinstance(f, dict) and set(f) == {"m3"} and isinstance(f["m3"], (int, float)) and f["m3"] >= 0)):
                    raise ValueError(f"utility {self.name}: source {s.route}: floor is a share of the pool, 0 to 1, or "
                                     f"{{m3 = ...}}; got {f!r}")
        if len(set(routes)) != len(routes) and any(s.fallback or s.floor is not None for s in self.sources):
            raise ValueError(f"utility {self.name}: a route listed twice among sources with a fallback or floor")
        for s in self.sources:
            if s.seller == self.name:
                raise ValueError(f"utility {self.name}: a system can't buy from its own tap")
            if s.effluent == self.name:
                raise ValueError(f"utility {self.name}: a system can't reuse its own effluent")

    @classmethod
    def from_config(cls, c: dict, base: Path | None = None) -> "UtilityChain":
        name = c["name"]
        sources = []
        for s in c["sources"]:
            conc = s.get("concentration", {})
            if not isinstance(conc, dict) or any(isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0
                                                 for v in conc.values()):
                raise ValueError(f"utility {name}: source {s['route']} concentration is {{<species> = kg m-3}}, none "
                                 f"below zero; got {conc!r}")
            conc = {k: float(v) for k, v in conc.items()}
            ops = {"fallback": s.get("fallback"), "floor": s.get("floor")}
            if "priority" in s:
                sources.append(Source(s["route"], None, int(s["priority"]),
                                      float(s["capacity"]) if "capacity" in s else None, conc, **ops))
            elif "share" in s:
                sources.append(Source(s["route"], s["share"] if isinstance(s["share"], list) else float(s["share"]),
                                      concentration=conc, **ops))
            else:
                sources.append(Source(s["route"], concentration=conc, **ops))
        shares = []
        if c.get("shares"):  # a table of dated shares: date, then a column per source's route
            path = Path(c["shares"])
            path = path if path.is_absolute() or base is None else Path(base) / path
            with open(path, newline="") as f:
                rows = list(csv.DictReader(f))
            shares = sorted((dt.date.fromisoformat(r["date"]), {k: float(v) for k, v in r.items() if k != "date"})
                            for r in rows)
            if not shares:
                raise ValueError(f"utility {name}: {path} has no shares")
        component = _component(name, c, base)
        outfalls = _outfalls(name, c, base)
        if "outfall" not in c and not outfalls:
            raise ValueError(f"utility {name}: no outfall (or outfalls)")
        outfall_shares = (_dated_shares(name, c["outfall_shares"], base, {o.route for o in outfalls}, "outfalls")
                          if "outfall_shares" in c else [])
        leaks = c.get("leaks") or {}
        return cls(name=name, sources=sources, outfall=c.get("outfall") or outfalls[0].route,
                   outfalls=outfalls, outfall_shares=outfall_shares, component=component,
                   losses=float(c.get("losses", 0.0)),
                   demand=float(c.get("demand", 0.0)), sewered=float(c.get("sewered", 1.0)),
                   infiltration=_infiltration(name, c.get("infiltration", 0.0), base),
                   customers=[_customers(name, x, base) for x in c.get("customers", [])],
                   leaks=float(leaks.get("share", 0.0)), leaks_to=leaks.get("to"), shares=shares,
                   effluent=_qualities(f"utility {name}: effluent", c.get("effluent", {}), base, (SEWER,)),
                   septic_effluent=_qualities(f"utility {name}: septic_effluent", c.get("septic_effluent", {}), base,
                                              (TAP,)),
                   temperature=_plant_temperature(name, c))

    # ---------- inflow and infiltration (B18) ----------
    @property
    def has_infiltration(self) -> bool:
        v = self.infiltration
        if isinstance(v, (int, float)):
            return v > 0
        return any((x[1] if isinstance(x, tuple) else x) > 0 for x in v)

    def infiltration_on(self, day: dt.date | None) -> float:
        """Inflow and infiltration into the sewer on the day, m3 s-1."""
        v = self.infiltration
        if isinstance(v, (int, float)):
            return float(v)
        if day is None:
            raise ValueError(f"utility {self.name}: infiltration by month or date needs the day")
        if len(v) == 12 and not isinstance(v[0], tuple):
            return float(v[day.month - 1])
        i = bisect.bisect_right([d for d, _ in v], day) - 1
        if i < 0:
            raise ValueError(f"utility {self.name}: no infiltration on or before {day} (the table starts {v[0][0]})")
        return v[i][1]

    # ---------- routes ----------
    def routes(self) -> list[str]:
        """The routes this system places water on (not another system's effluent)."""
        out = [s.route for s in self.sources if s.effluent is None and s.seller is None] + [o.route for o in self.outfalls]
        out += [c.septic_to for c in self.customers if c.septic > 0]
        out += [r for c in self.customers if c.land > 0 for r, _ in c.land_to]
        out += [r for k in ("ground_to", "land_to") if self.component and k in self.component
                for r, _ in self.return_split(k)]
        if self.leaks > 0:
            out.append(self.leaks_to)
        return list(dict.fromkeys(out))

    def return_split(self, key: str) -> list[tuple[str, float]]:
        """The component's ``ground_to`` or ``land_to`` as [(route, share), ...] (one route: its share 1)."""
        return _return_split(self.name, key, "ground:" if key == "ground_to" else "land:", self.component[key])

    # ---------- the day ----------
    def add_user(self, withdrawal: float, returned: float):
        """A user's day on this system: m3 withdrawn from the tap, m3 returned to the sewer (its share delivered,
        ``add_return``, after the day; this argument is kept for the first form's callers and adds to it)."""
        self._withdrawals += withdrawal
        self._returns += returned

    def add_return(self, returned: float, kg: dict | None = None):
        """A user's return to this sewer after the day: its withdrawal's delivered share of what it returned, and the
        mass it reports by species (a species it doesn't report returns at the system's mixed concentration [A])."""
        self._returns += returned
        self._return_parts.append((returned, dict(kg or {})))

    def component_day(self, ledger, cday: dict):
        """The component's day (B3), m3, before the system plans: ``withdrawal`` (its own production), ``gain``,
        ``storage_change``, ``consumption``, ``sewer``, ``ground``, ``land``, ``loss``, ``classes`` {class: m3}, and
        what it reports beside (``unmet`` {class or "": m3}, ``customers`` {name: m3}, ``means`` {name: value}).
        Refused: a return to a destination with no route, a return outside the three, and classes and losses that
        aren't its production."""
        k = f"utility:{self.name}:component:"
        w, back = cday["withdrawal"], cday["sewer"] + cday["ground"] + cday["land"]
        tol = 1e-9 * max(w, cday["consumption"] + back, 1e-12) + 1e-9
        if abs(cday["return"] - back) > tol:
            raise ValueError(f"utility {self.name}: its component returned {cday['return']} m3 and {back} m3 by "
                             "destination (sewer, ground, land); a return elsewhere has no route")
        for dest, key in (("ground", "ground_to"), ("land", "land_to")):
            if cday[dest] > tol and key not in self.component:
                raise ValueError(f"utility {self.name}: its component returned {cday[dest]} m3 to the {dest} and the "
                                 f"system has no {key} route")
        if abs(sum(cday["classes"].values()) + cday["loss"] - w) > tol:
            raise ValueError(f"utility {self.name}: its component's classes ({sum(cday['classes'].values())} m3) and "
                             f"losses ({cday['loss']} m3) aren't its production ({w} m3)")
        self._cday = cday
        # booked as given, never summed: each class's unmet demand is delivered water, the total is production (the
        # class sum over the share losses and treatment keep, the component's own) [A]
        for n, v in cday.get("unmet", {}).items():
            ledger.enter(k + (f"unmet_delivered:{n}" if n else "unmet_production"), v)
        for n, v in cday.get("customers", {}).items():
            ledger.enter(k + f"customers:{n}", v)
        for n, v in cday.get("means", {}).items():
            ledger.enter(k + n, v)

    def plan(self, ledger, day: dt.date, systems: dict | None = None) -> dict[str, float]:
        """Before the models' day: the demand, the production asked, and each source's request (m3). Another system's
        effluent is asked of it here (its ``release`` gives it)."""
        k = f"utility:{self.name}:"
        classes = {c.name: c.on(day) for c in self.customers}
        sales = dict(self._sales_asked)
        if self.component is not None:  # its own production from its component; its users and sales at its loss share
            if self._cday is None:
                raise RuntimeError(f"utility {self.name}: planned before its component's day")
            cd = self._cday
            classes = dict(cd["classes"])
            demand = sum(classes.values()) + self._withdrawals + sum(sales.values())
            share = cd["loss"] / cd["withdrawal"] if cd["withdrawal"] > 0 else 0.0
            asked = cd["withdrawal"] + (self._withdrawals + sum(sales.values())) / (1.0 - share)
            ledger.enter(k + "component:withdrawal", cd["withdrawal"])
            ledger.enter(k + "component:loss", cd["loss"])
            ledger.enter(k + "component:loss_share", share)
        else:
            demand = sum(classes.values()) + self._withdrawals + sum(sales.values())
            asked = demand / (1.0 - self.losses)
        for n, v in classes.items():
            ledger.enter(k + f"demand:{n}", v)
        ledger.enter(k + "users_withdrawal", self._withdrawals)
        if self.sells:
            for n in self.sells:
                ledger.enter(k + f"sale:{n}", sales.get(n, 0.0))
            ledger.enter(k + "sales", sum(sales.values()))
        ledger.enter(k + "demand", demand)
        ledger.enter(k + "asked", asked)
        requests: dict[str, float] = {}
        wanted: dict[str, float] = {}    # each source's request before the day's caps (operating rules)
        fallback: dict[str, float] = {}  # what each source's fallback took on of what its cap held back
        held: dict[str, float] = {}      # what the day's cap held back of each source
        if self.shares:  # the last row dated on or before the day
            i = bisect.bisect_right([d for d, _ in self.shares], day) - 1
            if i < 0:
                raise ValueError(f"utility {self.name}: no source shares on or before {day} (the table starts "
                                 f"{self.shares[0][0]})")
            for route, share in self.shares[i][1].items():
                requests[route] = requests.get(route, 0.0) + asked * share
        elif self.sources[0].priority is None:
            for s in self.sources:
                requests[s.route] = requests.get(s.route, 0.0) + asked * _monthly(s.route, s.share)[day.month - 1]
        else:
            left = asked
            for s in sorted(self.sources, key=lambda s: s.priority):
                want = left if s.capacity is None else min(left, s.capacity * DAY)
                r = min(want, self.caps[s.route] * DAY) if s.route in self.caps else want
                wanted[s.route] = wanted.get(s.route, 0.0) + want
                held[s.route] = held.get(s.route, 0.0) + want - r
                requests[s.route] = requests.get(s.route, 0.0) + r
                left -= r
        if self.sources[0].priority is None:  # by share: a source's cap holds back the rest; its fallback asked for it
            wanted = dict(requests)
            for route in list(requests):
                if route in self.caps and requests[route] > self.caps[route] * DAY:
                    held[route] = requests[route] - self.caps[route] * DAY
                    requests[route] = self.caps[route] * DAY
            for s in self.sources:
                if s.fallback is not None and held.get(s.route, 0.0) > 0:
                    room = (self.caps[s.fallback] * DAY if s.fallback in self.caps else float("inf")) \
                        - requests.get(s.fallback, 0.0)
                    moved = min(held[s.route], max(room, 0.0))
                    requests[s.fallback] = requests.get(s.fallback, 0.0) + moved
                    fallback[s.route] = moved
        if self.tracked:  # what the caps held back of each source, what its fallback took on, and what no source asked
            for s in self.sources:
                ledger.enter(k + f"source:{s.route}:wanted", wanted.get(s.route, 0.0))
                h = held.get(s.route, 0.0)
                ledger.enter(k + f"source:{s.route}:held_back", h)
                if s.fallback is not None:
                    ledger.enter(k + f"source:{s.route}:fallback", fallback.get(s.route, 0.0))
                    ledger.enter(k + f"source:{s.route}:not_moved", h - fallback.get(s.route, 0.0))
            ledger.enter(k + "unasked", max(asked - sum(requests.values()), 0.0))
        for route, v in requests.items():
            ledger.enter(k + f"source:{route}:requested", v)
            src = route[len(EFFLUENT):] if route.startswith(EFFLUENT) else None
            if src is not None:
                systems[src]._reuse_asked[self.name] = v
            seller = route[len(TAP_OF):] if route.startswith(TAP_OF) else None
            if seller is not None:  # wholesale: the seller plans after its buyers (ordered)
                if systems[seller]._planned:
                    raise RuntimeError(f"utility {self.name}: its seller {seller} planned its day first")
                systems[seller]._sales_asked[self.name] = v
        self._day = {"classes": classes, "demand": demand, "asked": asked, "requests": requests, "sales": sales,
                     "date": day, "wanted": wanted}
        self._planned = True
        return {r: v for r, v in requests.items() if not r.startswith((EFFLUENT, TAP_OF))}

    @property
    def several(self) -> bool:
        """Its sewer split across several plants (B17)."""
        return len(self.outfalls) > 1

    def outfall_account(self, route: str) -> str:
        """The account of the water a plant sends to its outfall route: ``outfall``, or with several plants
        ``outfall:<route>`` (under ``utility:<name>:``; its mass under ``utility:<name>:<sp>:`` with ``:kg``)."""
        return f"outfall:{route}" if self.several else "outfall"

    def split(self, day: dt.date | None) -> dict[str, float]:
        """Each plant's share of the sewer on the day."""
        if not self.several:
            return {self.outfall: 1.0}
        if day is None:
            raise ValueError(f"utility {self.name}: the sewer's split across plants needs the day")
        if self.outfall_shares:
            return dict(_on(self.name, self.outfall_shares, day))
        return {o.route: o.share[day.month - 1] for o in self.outfalls}

    def release(self, ledger, day: dt.date | None = None) -> dict[str, float]:
        """At the day's start, after every system's plan: yesterday's sewer is today's plant outflow, less what other
        systems take from it (in proportion to what they asked, up to all of it), to the outfall, or split across
        its plants at the day's shares (each giving reuse in proportion to its outflow [A]); yesterday's septic water
        and leaks to the ground, and yesterday's land water to its routes. Returns the requests (m3)."""
        k = f"utility:{self.name}:"
        out = self.held["sewer"]
        asked = sum(self._reuse_asked.values())
        given = min(asked, out)
        self._reuse_given = {n: (v / asked * given if asked > 0 else 0.0) for n, v in self._reuse_asked.items()}
        for n, v in self._reuse_given.items():
            ledger.enter(k + f"reuse:{n}", v)
        ledger.enter(k + "plant_outflow", out)
        ledger.enter(k + "reuse", given)
        ledger.enter(k + "outfall", out - given)
        self._split = self.split(day)
        requests = {}
        for route, sh in self._split.items():
            if self.several:
                ledger.enter(k + f"plant:{route}:outflow", sh * out)
                ledger.enter(k + f"plant:{route}:reuse", sh * given)
                ledger.enter(k + f"outfall:{route}", sh * (out - given))
            requests[route] = sh * (out - given)
        for route, v in self.held["ground"].items():
            requests[route] = requests.get(route, 0.0) + v
            ledger.enter(k + f"to_ground:{route}", v)
        for route, v in self.held.get("land", {}).items():  # a component's (B3) or a class's water onto the land
            requests[route] = requests.get(route, 0.0) + v
            ledger.enter(k + f"to_land:{route}", v)
        self._reuse_asked = {}
        return requests

    def reuse_given(self, to: str) -> float:
        return self._reuse_given.get(to, 0.0)

    @property
    def sells(self) -> list[str]:
        """The systems buying from this one's tap (set by ``ordered``)."""
        return self.__dict__.get("_buyers", [])

    def sale_delivered(self, to: str) -> float:
        """What this system delivered today of what ``to`` asked of its tap (after ``share``)."""
        if "share" not in self._day:
            raise RuntimeError(f"utility {self.name}: its buyer {to} asked for its share before it had one")
        return self._day["share"] * self._day["sales"].get(to, 0.0)

    def share(self, ledger, systems: dict) -> float:
        """After the models' day: what each source delivered, and the share of production asked that came."""
        k = f"utility:{self.name}:"
        produced = 0.0
        for route, req in self._day["requests"].items():
            src = route[len(EFFLUENT):] if route.startswith(EFFLUENT) else None
            seller = route[len(TAP_OF):] if route.startswith(TAP_OF) else None
            if src is not None:
                got = systems[src].reuse_given(self.name)
            elif seller is not None:  # what the seller delivered of the sale, at its share (it settles first)
                got = systems[seller].sale_delivered(self.name)
            else:  # a route shared with others: this system's part of what it delivered
                asked_r = ledger.today(f"route:{route}:requested")
                got = req * min(ledger.today(f"route:{route}:delivered") / asked_r, 1.0) if asked_r > 0 else 0.0
            ledger.enter(k + f"source:{route}:delivered", got)
            self._day.setdefault("got", {})[route] = got
            produced += got
        asked = self._day["asked"]
        share = min(produced / asked, 1.0) if asked > 0 else 1.0
        ledger.enter(k + "produced", produced)
        ledger.enter(k + "shortfall", asked - produced)
        if self.tracked:  # what the sources asked didn't give (the rest of the shortfall is unasked)
            ledger.enter(k + "sources_short", sum(self._day["requests"].values()) - produced)
        ledger.enter(k + "share", share)
        self._day.update(produced=produced, share=share)
        return share

    def settle(self, ledger):
        """After ``share`` and the users' returns (``add_return``): the day's water by where it went, and tomorrow's
        held returns."""
        k = f"utility:{self.name}:"
        d, s = self._day, self._day["share"]
        delivered = s * d["demand"]
        losses = d["produced"] - delivered
        ledger.enter(k + "delivered", delivered)
        ledger.enter(k + "unmet", d["demand"] - delivered)
        ledger.enter(k + "users_delivered", s * self._withdrawals)
        if self.sells:
            for n in self.sells:
                ledger.enter(k + f"sale:{n}:delivered", s * d["sales"].get(n, 0.0))
            ledger.enter(k + "sales_delivered", s * sum(d["sales"].values()))
        ledger.enter(k + "losses", losses)
        # a component's own losses went where its returns and consumption say (B3); the rest are the users' and
        # sales' share of the losses, unaccounted
        comp_loss = s * self._cday["loss"] if self.component is not None else 0.0
        leaks = self.leaks * losses
        ledger.enter(k + "leaks", leaks)
        ledger.enter(k + "unaccounted", losses - leaks - comp_loss)
        if self.component is not None:
            ledger.enter(k + "component:loss_met", comp_loss)
        sewer, ground, land = 0.0, {}, {}
        consumed = 0.0
        for c in self.customers:
            got = s * d["classes"][c.name]
            ledger.enter(k + f"delivered:{c.name}", got)
            ledger.enter(k + f"sewered:{c.name}", c.sewered * got)
            ledger.enter(k + f"septic:{c.name}", c.septic * got)
            ledger.enter(k + f"consumed:{c.name}", c.consumed * got)
            sewer += c.sewered * got
            consumed += c.consumed * got
            if c.septic > 0:
                ground[c.septic_to] = ground.get(c.septic_to, 0.0) + c.septic * got
            if c.land > 0:  # onto the land tomorrow, each route its share (booked every day, as septic water is)
                ledger.enter(k + f"land:{c.name}", c.land * got)
                for r, sh in c.land_to:
                    land[r] = land.get(r, 0.0) + sh * c.land * got
        if leaks > 0:
            ground[self.leaks_to] = ground.get(self.leaks_to, 0.0) + leaks
        if self.component is not None:  # its day at the share delivered, by where its water went (B3)
            cd, kc = self._cday, k + "component:"
            for n in self.component_classes:
                ledger.enter(k + f"delivered:{n}", s * cd["classes"].get(n, 0.0))
            ledger.enter(kc + "delivered", s * cd["withdrawal"])
            ledger.enter(kc + "sewer", s * cd["sewer"])
            ledger.enter(kc + "ground", s * cd["ground"])
            ledger.enter(kc + "land", s * cd["land"])
            ledger.enter(kc + "consumed", s * cd["consumption"])
            ledger.enter(kc + "storage_less_gain", s * (cd["storage_change"] - cd["gain"]))
            sewer += s * cd["sewer"]
            consumed += s * cd["consumption"]
            if s * cd["ground"] > 0:   # each route its share
                for r, sh in self.return_split("ground_to"):
                    ground[r] = ground.get(r, 0.0) + sh * s * cd["ground"]
            if s * cd["land"] > 0:
                for r, sh in self.return_split("land_to"):
                    land[r] = land.get(r, 0.0) + sh * s * cd["land"]
            self._cday = None
        ledger.enter(k + "consumed", consumed)
        ledger.enter(k + "users_return", self._returns)
        inflow = self.infiltration_on(d["date"]) * DAY if "date" in d else self.infiltration_on(None) * DAY
        ledger.enter(k + "infiltration", inflow)
        sewer += self._returns + inflow
        ledger.enter(k + "sewer", sewer)
        ledger.enter(k + "held_to_ground", sum(ground.values()))
        self.held = {"sewer": sewer, "ground": ground}
        if land:  # (a class's routes every day; a component's on a day it put water on the land)
            ledger.enter(k + "held_to_land", sum(land.values()))
            self.held["land"] = land
        self._withdrawals = self._returns = 0.0
        self._sales_asked = {}
        self._planned = False

    # ---------- mass (with transport) ----------
    def needs(self, users_return: bool) -> dict[str, bool]:
        """What the system's mass needs stated: an effluent concentration if its plant can have an outflow (a
        sewered class, a user returning to its sewer, or inflow and infiltration), a septic one for each class with
        septic water (``(class, needed)``)."""
        plant = users_return or self.has_infiltration or any(c.sewered > 0 for c in self.customers)
        return {"effluent": plant, **{f"septic:{c.name}": c.septic > 0 for c in self.customers}}

    def missing(self, species: list[str], users_return: bool, sources: dict[str, set]) -> list[str]:
        """The concentrations the system's mass needs and doesn't have, by species: ``sources``: route -> the species
        Basin Ledger can work out its water's concentration for (the rest need one stated)."""
        out = []
        need = self.needs(users_return)
        for sp in species:
            if need["effluent"] and sp not in self.effluent:
                lack = [o.route for o in self.outfalls if sp not in o.effluent]
                if lack:
                    out.append(f"effluent {sp}" + (f" (outfalls {lack})" if self.several else ""))
            for c in self.customers:
                if need[f"septic:{c.name}"] and sp not in c.septic_effluent and sp not in self.septic_effluent:
                    out.append(f"septic_effluent {sp} (class {c.name})")
            for s in self.sources:
                if sp not in s.concentration and sp not in sources.get(s.route, set()):
                    out.append(f"source {s.route} concentration {sp}")
        given = set(self.effluent) | set(self.septic_effluent) | {sp for s in self.sources for sp in s.concentration}
        given |= {sp for o in self.outfalls for sp in o.effluent}
        given |= {sp for c in self.customers for sp in c.septic_effluent}
        out += [f"{sorted(given - set(species))}, which aren't transported"] if given - set(species) else []
        return out

    def _septic(self, c: Customers, sp: str) -> Quality:
        return c.septic_effluent.get(sp) or self.septic_effluent[sp]

    def mass_release(self, ledger, day: dt.date, species: list[str], scale: dict | None = None) -> dict:
        """At the day's start, after ``release``: the plant's outflow at today's effluent concentration (or its sewer's
        mass passed through), to the outfall and the systems reusing it in proportion to their water, and yesterday's
        septic water's and leaks' mass to the ground. ``scale``: species -> {"effluent", "septic"} multipliers on the
        stated concentrations (salt's groups). Returns {"outfall": {species: kg}, "ground": {route: {species: kg}}}."""
        k = f"utility:{self.name}:"
        out = ledger.today(k + "plant_outflow")
        out_kg, ground = {}, {}
        self._effluent_c = {}
        self._mass_day = {"held_start": {}, "released": {}}
        given = sum(self._reuse_given.values())
        by_outfall: dict[str, dict[str, float]] = {o.route: {} for o in self.outfalls}
        for sp in species:
            ks = k + f"{sp}:"
            held = self.held.get("kg", {}).get(sp, {"sewer": 0.0, "ground": {}})
            self._mass_day["held_start"][sp] = held["sewer"] + sum(held["ground"].values())
            kg, c = 0.0, 0.0
            for o in self.outfalls:  # each plant at its own effluent (the system's where it states none)
                sh = self._split.get(o.route, 0.0)
                q = o.effluent.get(sp) or self.effluent.get(sp)
                if q is None or q.keyword == SEWER:
                    kg_p = sh * held["sewer"]
                    c_p = kg_p / (sh * out) if sh * out > 0 else 0.0
                else:
                    c_p = q.on(day) * (scale or {}).get(sp, {}).get("effluent", 1.0)
                    kg_p = c_p * sh * out
                kg += kg_p
                c += sh * c_p  # the reuse's water mixed from the plants by their outflow (a plant alone: its own)
                by_outfall[o.route][sp] = kg_p - c_p * sh * given  # its reuse at its own concentration
                if self.several:
                    ledger.enter(ks + f"outfall:{o.route}:kg", by_outfall[o.route][sp])
            self._effluent_c[sp] = c
            reuse = 0.0
            for n, v in self._reuse_given.items():
                ledger.enter(ks + f"reuse:{n}:kg", c * v)
                reuse += c * v
            ledger.enter(ks + "plant_outflow:kg", kg)
            ledger.enter(ks + "plant:added", kg - held["sewer"])
            ledger.enter(ks + "reuse:kg", reuse)
            ledger.enter(ks + "outfall:kg", kg - reuse)
            out_kg[sp] = kg - reuse
            to_ground = 0.0
            for route, m in held["ground"].items():
                ledger.enter(ks + f"to_ground:{route}:kg", m)
                ground.setdefault(route, {})[sp] = m
                to_ground += m
            self._mass_day["released"][sp] = kg + to_ground
        return {"outfall": out_kg, "outfalls": by_outfall, "ground": ground}

    def effluent_concentration(self, sp: str) -> float:
        """Today's plant outflow concentration (``mass_release``), for the systems reusing it."""
        return self._effluent_c.get(sp, 0.0)

    def mass_settle(self, ledger, day: dt.date, species: list[str], c_sources: dict[str, dict[str, float]],
                    scale: dict | None = None):
        """After ``settle``: each species' mass by where the day's water went, and what is held overnight.
        ``c_sources``: route -> species -> its water's concentration today (kg m-3), stated ones already in it."""
        k = f"utility:{self.name}:"
        d, s = self._day, self._day["share"]
        got = d.get("got", {})
        delivered = s * d["demand"]
        losses = d["produced"] - delivered
        leaks = self.leaks * losses
        users = ledger.today(k + "users_delivered")
        sold = s * sum(d.get("sales", {}).values())
        held = {}
        for sp in species:
            ks = k + f"{sp}:"
            produced_kg = 0.0
            for route, v in got.items():
                m = v * c_sources[route][sp]
                ledger.enter(ks + f"source:{route}:kg", m)
                produced_kg += m
            c = produced_kg / d["produced"] if d["produced"] > 0 else 0.0
            self.concentration[sp] = c
            ledger.enter(ks + "produced:kg", produced_kg)
            ledger.enter(ks + "concentration", c)
            ledger.enter(ks + "delivered:kg", c * delivered)
            ledger.enter(ks + "losses:kg", c * losses)
            ledger.enter(ks + "leaks:kg", c * leaks)
            ledger.enter(ks + "unaccounted:kg", c * (losses - leaks))
            sewer, consumed, added, ground = 0.0, 0.0, 0.0, {}
            for cl in self.customers:
                w = s * d["classes"][cl.name]
                ledger.enter(ks + f"delivered:{cl.name}:kg", c * w)
                ledger.enter(ks + f"sewered:{cl.name}:kg", c * cl.sewered * w)
                ledger.enter(ks + f"consumed:{cl.name}:kg", c * cl.consumed * w)
                sep = 0.0
                if cl.septic > 0:
                    q = self._septic(cl, sp)
                    cs = c if q.keyword == TAP else q.on(day) * (scale or {}).get(sp, {}).get("septic", 1.0)
                    sep = cs * cl.septic * w
                    ground[cl.septic_to] = ground.get(cl.septic_to, 0.0) + sep
                ledger.enter(ks + f"septic:{cl.name}:kg", sep)
                ledger.enter(ks + f"septic_tap:{cl.name}:kg", c * cl.septic * w)  # the tap water's in it
                ledger.enter(ks + f"septic_added:{cl.name}", sep - c * cl.septic * w)
                sewer += c * cl.sewered * w
                consumed += c * cl.consumed * w
                added += sep - c * cl.septic * w
            if leaks > 0:
                ground[self.leaks_to] = ground.get(self.leaks_to, 0.0) + c * leaks
            back = sum(kg[sp] if sp in kg else c * v for v, kg in self._return_parts)
            ledger.enter(ks + "users_delivered:kg", c * users)
            if self.sells:
                for n in self.sells:
                    ledger.enter(ks + f"sale:{n}:kg", c * s * d["sales"].get(n, 0.0))
                ledger.enter(ks + "sales:kg", c * sold)
            ledger.enter(ks + "users_return:kg", back)
            ledger.enter(ks + "consumed:kg", consumed)
            sewer += back  # inflow and infiltration, water from outside, carry none [A]
            ledger.enter(ks + "sewer:kg", sewer)
            ledger.enter(ks + "held_to_ground:kg", sum(ground.values()))
            held[sp] = {"sewer": sewer, "ground": ground}
            # the system's closure: what it holds overnight changes by what came in and what left today
            start = self._mass_day.get("held_start", {}).get(sp, 0.0)
            released = self._mass_day.get("released", {}).get(sp, 0.0)
            plant_added = ledger.today(ks + "plant:added")
            gain = produced_kg + back + added + plant_added
            loss = c * users + c * sold + consumed + c * (losses - leaks) + released
            end = sewer + sum(ground.values())
            gross = abs(gain) + abs(loss) + start + end
            ledger.enter(ks + "closure_share", ((end - start) - (gain - loss)) / max(gross, 1e-12))
        self.held["kg"] = held
        self.held["concentration"] = dict(self.concentration)  # a restart's users' intake on its first day
        self._return_parts = []

    def declare_mass(self, ledger, species: list[str]):
        on_land = [c.name for c in self.customers if c.land > 0]
        if on_land:  # (as a component's returns' mass by destination)
            raise NotImplementedError(f"utility {self.name}: customers {on_land} put water on the land (land, "
                                      "land_to), and its mass with transport isn't built")
        k = f"utility:{self.name}:"
        for sp in species:
            ks = k + f"{sp}:"
            routes = list(dict.fromkeys(s.route for s in self.sources))
            ledger.pair(ks + "produced:kg", [ks + f"source:{r}:kg" for r in routes])
            ledger.pair(ks + "produced:kg", [ks + "delivered:kg", ks + "losses:kg"])
            ledger.pair(ks + "delivered:kg", [ks + f"delivered:{c.name}:kg" for c in self.customers]
                        + [ks + "users_delivered:kg"] + ([ks + "sales:kg"] if self.sells else []))
            if self.sells:
                ledger.pair(ks + "sales:kg", [ks + f"sale:{n}:kg" for n in self.sells])
                for n in self.sells:  # the sale's mass is what the buyer's source brought in
                    ledger.pair(ks + f"sale:{n}:kg", f"utility:{n}:{sp}:source:{TAP_OF}{self.name}:kg")
            for c in self.customers:
                ledger.pair(ks + f"delivered:{c.name}:kg", [ks + f"sewered:{c.name}:kg", ks + f"septic_tap:{c.name}:kg",
                                                            ks + f"consumed:{c.name}:kg"])
                ledger.pair(ks + f"septic:{c.name}:kg", [ks + f"septic_tap:{c.name}:kg", ks + f"septic_added:{c.name}"])
            ledger.pair(ks + "losses:kg", [ks + "leaks:kg", ks + "unaccounted:kg"])
            ledger.pair(ks + "plant_outflow:kg", [ks + "outfall:kg", ks + "reuse:kg"])
            if self.several:
                ledger.pair(ks + "outfall:kg", [ks + f"outfall:{o.route}:kg" for o in self.outfalls])
            ledger.zero(ks + "closure_share", atol=1e-12)

    def close_day(self, ledger, day: dt.date | None = None) -> dict[str, float]:
        """One system alone, its sources delivering all they're asked (the first form's day, for tests): plan,
        release, share, settle. Returns the day's requests."""
        day = day or dt.date(2000, 1, 1)
        req = self.plan(ledger, day, {self.name: self})
        for r, v in self.release(ledger, day).items():
            req[r] = req.get(r, 0.0) + v
        for r, v in self._day["requests"].items():
            ledger.enter(f"route:{r}:requested", v)
            ledger.enter(f"route:{r}:delivered", v)
        self.share(ledger, {self.name: self})
        self.settle(ledger)
        return req

    def declare(self, ledger, rtol: float | None = None):
        k = f"utility:{self.name}:"
        ledger.pair(k + "asked", [k + "produced", k + "shortfall"], rtol=rtol)
        if self.tracked:
            ledger.pair(k + "shortfall", [k + "unasked", k + "sources_short"], rtol=rtol)
            for s in self.sources:
                if s.fallback is not None:  # what a fallback took on is part of what its cap held back
                    ledger.pair(k + f"source:{s.route}:held_back", [k + f"source:{s.route}:fallback",
                                                                     k + f"source:{s.route}:not_moved"])
        ledger.pair(k + "produced", [k + f"source:{r}:delivered" for r in dict.fromkeys(s.route for s in self.sources)],
                    rtol=rtol)
        ledger.pair(k + "produced", [k + "delivered", k + "losses"], rtol=rtol)
        sales = [k + "sales"] if self.sells else []
        names = [c.name for c in self.customers] + list(self.component_classes)
        ledger.pair(k + "demand", [k + f"demand:{n}" for n in names] + [k + "users_withdrawal"] + sales)
        ledger.pair(k + "delivered", [k + f"delivered:{n}" for n in names] + [k + "users_delivered"]
                    + ([k + "sales_delivered"] if self.sells else []), rtol=rtol)
        if self.component is not None:  # its day by where its water went, and its classes and losses its production
            kc = k + "component:"
            ledger.pair(kc + "delivered", [kc + "sewer", kc + "ground", kc + "land", kc + "consumed",
                                           kc + "storage_less_gain"], rtol=rtol)
        if self.sells:  # booked at both ends: each sale is what its buyer asked of this tap, and what it got
            ledger.pair(k + "sales", [k + f"sale:{n}" for n in self.sells])
            ledger.pair(k + "sales_delivered", [k + f"sale:{n}:delivered" for n in self.sells], rtol=rtol)
            for n in self.sells:
                ledger.pair(k + f"sale:{n}", f"utility:{n}:source:{TAP_OF}{self.name}:requested")
                ledger.pair(k + f"sale:{n}:delivered", f"utility:{n}:source:{TAP_OF}{self.name}:delivered",
                            rtol=rtol)
        for c in self.customers:
            ledger.pair(k + f"delivered:{c.name}", [k + f"sewered:{c.name}", k + f"septic:{c.name}",
                                                    k + f"consumed:{c.name}"]
                        + ([k + f"land:{c.name}"] if c.land > 0 else []))
        watering = [c for c in self.customers if c.land > 0]
        if watering:  # the classes' land water is what the system holds for the land overnight
            ledger.pair(k + "held_to_land", [k + f"land:{c.name}" for c in watering])
        ledger.pair(k + "losses", [k + "leaks", k + "unaccounted"]
                    + ([k + "component:loss_met"] if self.component is not None else []))
        ledger.pair(k + "plant_outflow", [k + "outfall", k + "reuse"])
        if self.several:  # each plant's outflow to its outfall and reuse; the system's, their sums
            for o in self.outfalls:
                ledger.pair(k + f"plant:{o.route}:outflow", [k + f"outfall:{o.route}", k + f"plant:{o.route}:reuse"])
            ledger.pair(k + "plant_outflow", [k + f"plant:{o.route}:outflow" for o in self.outfalls])
            ledger.pair(k + "outfall", [k + f"outfall:{o.route}" for o in self.outfalls])
            ledger.pair(k + "reuse", [k + f"plant:{o.route}:reuse" for o in self.outfalls])


def ordered(systems: dict[str, "UtilityChain"]) -> dict[str, "UtilityChain"]:
    """The systems with wholesale between them (B16) in the order they settle: every seller before its buyers, the
    config's order otherwise; each seller told its buyers. Refused: a seller that isn't a system, and a cycle of
    sales. ``plan_order`` gives the other way round."""
    for c in systems.values():
        c._buyers = []
    for c in systems.values():
        for s in c.sources:
            if s.seller is None:
                continue
            if s.seller not in systems:
                raise ValueError(f"utility {c.name}: source {s.route}: no utility {s.seller!r}")
            if c.name not in systems[s.seller]._buyers:
                systems[s.seller]._buyers.append(c.name)
    sellers = {n: {s.seller for s in c.sources if s.seller is not None} for n, c in systems.items()}
    out: dict[str, UtilityChain] = {}
    while len(out) < len(systems):
        ready = [n for n in systems if n not in out and sellers[n] <= set(out)]
        if not ready:
            left = sorted(set(systems) - set(out))
            raise ValueError(f"utilities {left}: their wholesale sources make a cycle (each buys, through the others, "
                             "from itself)")
        out[ready[0]] = systems[ready[0]]
    return out


def plan_order(systems: dict[str, "UtilityChain"]) -> list["UtilityChain"]:
    """The order the systems plan their day: every buyer before its sellers (so a seller's demand has its sales),
    the config's order otherwise."""
    buyers = {n: set(c.sells) for n, c in systems.items()}
    out: list[str] = []
    while len(out) < len(systems):
        out.append(next(n for n in systems if n not in out and buyers[n] <= set(out)))
    return [systems[n] for n in out]

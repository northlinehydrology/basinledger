"""Routes: where a day's water goes in the models, and what each model actually took or gave.

A route is a string naming a source or sink:

    well:<name>                   a MODFLOW 6 well (withdrawal)
    wellfield:<name>              several MODFLOW 6 wells by fixed shares ([[wellfields]]; withdrawal): each day's
                                  request split by share, each well booked as its own well: route, the wellfield
                                  booked as their sum (docs/design/wellfields.md)
    swat:place_of_use:<name>      a SWAT+ water allocation place of use, taking from its channel (withdrawal)
    swat:point_source:<name>      a SWAT+ daily point source into its channel (discharge)
    ground:<name>                 water into an aquifer cell, through a WEL entry injecting it (discharge): a septic
                                  drainfield, a system's leaks ([[ground]])
    land:<name>                   water put on SWAT+'s fields, HRUs by weight, some of it running off ([[land]];
                                  swatplus-bmi 0.15.0's irrigation applied from outside)
    land:<site>:<group>           water put on a SWMM site's subcatchments, those of a [[sites.watering]] group with no
                                  file: delivered one day, on the land the next over the group's hours, as rain is
                                  (a water system's land_to; epaswmm-bmi 0.5.0's added water)
    swmm:<site>:<node>            water into a node of a SWMM site (discharge; docs/components-and-links.md, the
                                  SWMM node port): a user's return to a storm sewer, a pond, a channel; or, from a
                                  storage unit the site lists in ``withdrawals``, a user's withdrawal (water reused
                                  from a pond), taken while the unit is above its minimum depth
    hms:<element>                 a HEC-HMS source (discharge) or specified-flow diversion (withdrawal), each read
                                  from a gage of its own (coupling/hechms.py; docs/design/hec-slots.md)
    ras:<name>                    a HEC-RAS flow boundary, by its short name in [hecras] boundaries (discharge:
                                  HEC-HMS's outlets, users' returns, a site's outfall; coupling/hecras.py), or a
                                  lateral a user draws from (withdrawal: a negative flow, within its [hecras] limit)
    outfall:<name>                recorded in the ledger only (discharge)
    none:<user>                   no route: a user with no return (no ``return``; design 0028, B13), whose
                                  return must be nothing every day
    offsite:<name>                water from or to outside the basin, recorded in the ledger only (either way)

(``utility:<name>`` routes go to the utility chain, which then requests these. A system's ``outfall = "user:<name>"``
hands its plant's outflow to a water user, a lagoon say, whose withdrawal is then ``plant:<system>``: neither is a
model's route.)

Each day the driver adds requests (m3), applies them to the models (SWAT+ before its day, MODFLOW 6 after preparing
its day), and reads back what each model did. For every route the ledger gets ``route:<r>:requested`` and
``route:<r>:delivered``; withdrawals from SWAT+ also get ``route:<r>:shortfall`` (what the channel couldn't supply).

A SWMM node takes the day's request as a rate (m3 s-1) set before the site's day, and SWMM ramps a change of rate in
over its next routing step, so a day's volume is the request less half a step times the change (epaswmm-bmi). What
is still on its way at midnight is booked (``route:<r>:carried``, requested = delivered + carried) and held to that
bound, |q - q yesterday| x ROUTING_STEP / 2 (``carried_excess`` stays zero); over a run that ends at a rate of zero
it sums to zero. A site's springs (docs/design.md, A site's springs) are one more source of its nodes' inflow, set
with the routes' and told apart from them the same way.

A withdrawal from a storage unit is asked as a rate the same way, and SWMM takes it while the unit is above its
minimum depth (epaswmm-bmi, a routing step at a time). What it took is delivered, the rest a shortfall
(``requested`` = ``delivered`` + ``shortfall``); the half step SWMM's change of rate takes to come in can make a day's
shortfall less than zero by at most |q - q yesterday| x ROUTING_STEP / 2 (``ramp_excess`` stays zero).
"""

from __future__ import annotations

from collections import defaultdict

import numpy as np

from .coupling import swatplus as S
from .ledger import FLOAT32
from .units import DAY

KINDS = ("well", "wellfield", "swat:place_of_use", "swat:point_source", "ground", "land", "swmm", "hms", "ras",
         "hspf", "outfall", "offsite")
LAND_SOIL = "land_irrigation_water__infiltration_volume_flow_rate"  # m3 s-1 per HRU, set for the next day, read back
LAND_RUNOFF = "land_irrigation_water__runoff_volume_flow_rate"     # m3 s-1 per HRU, the same
LAND_MASS = "land_irrigation_water_{x}__mass_flow_rate"  # kg s-1 per HRU into the top layer, {x} spelled out (swatplus.word)


def kind(route: str) -> tuple[str, str]:
    for k in KINDS:
        if route.startswith(k + ":"):
            return k, route[len(k) + 1:]
    for k in ("utility", "plant", "user", "none"):  # a water system; its plant's outflow; a user a plant's outfall
        # feeds; a user's missing return (B13)
        if route.startswith(k + ":"):
            return k, route[len(k) + 1:]
    raise ValueError(f"unknown route {route!r} (known: {', '.join(KINDS)}, utility)")


class _Replacing:
    """A ledger whose ``enter`` replaces today's entry (Router.read_swat(again=True))."""

    def __init__(self, ledger):
        self._l = ledger

    def enter(self, account, value):
        self._l.replace(account, value)

    def today(self, account, default=0.0):
        return self._l.today(account, default)


class Router:
    def __init__(self, swat: S.Swat, mf6, wells: dict[str, tuple[str, int]], ledger,
                 grounds: dict[str, tuple[str, int]] | None = None, lands: dict | None = None,
                 points: list[str] | None = None):
        self.swat, self.mf6, self.wells, self.ledger = swat, mf6, wells, ledger
        self.grounds = grounds or {}  # returns to the ground: name -> (WEL package, node)
        # water onto the fields: name -> (LandConfig, [(HRU index in SWAT+'s hru grid, weight)])
        self.lands = lands or {}
        self.hrus = swat.names(LAND_SOIL) if self.lands else []
        # a well or ground return over several cells: its route -> [(each cell's own route, weight)]; each cell is
        # an entry of its own above (<name>#1, #2, ...), and the route's request is split among them by weight. A
        # wellfield (wellfield:<name>): its wells' routes by share, each well a route of its own, booked as one
        self.groups: dict[str, list[tuple[str, float]]] = {}
        # each wellfield's well -> its wellfield (wellfield:<name>): the well's water is asked through it only
        self.fields: dict[str, str] = {}
        self.places = swat.names(S.DEMAND) if swat is not None and swat.has(S.DEMAND) else []
        # SWAT+'s point sources Basin Ledger added (``points``, [swatplus] point_sources and the like), in SWAT+'s
        # order, and their places on its grid: only these are set daily; the project's own recall objects (sewer
        # plants from their records) keep their files
        grid = swat.names(S.POINT) if swat is not None and swat.has(S.POINT) else []
        mine = set(grid if points is None else points)
        self.points = [n for n in grid if n in mine]
        self.point_index = [i for i, n in enumerate(grid) if n in mine]
        self.own_points = [n for n in grid if n not in mine]
        self.req: dict[str, float] = defaultdict(float)
        self.used: set[str] = set()
        # MODFLOW 6 at its own steps (round D): wells' requests held over a step, then pumped at the step's mean rate
        self.stepped = False
        # well routes that may pump less than asked (B4): a WEL package with AUTO_FLOW_REDUCE, or a multi-aquifer
        # well (a shut-off, or its rate scaling); their requests pair with what was delivered and the shortfall
        self.reducible: set[str] = set()
        self.held: dict[str, float] = defaultdict(float)
        # SWMM sites by name, once the driver has them; each node route's rate yesterday, m3 s-1
        self.sites: dict | None = None
        # each site's watering groups with no file, which take a route's water (land:<site>:<group>): site -> group
        # names; set by the driver from the config before any route is checked
        self.site_groups: dict[str, dict[str, bool]] = {}
        self.swmm_rate: dict[str, float] = defaultdict(float)
        self.swmm_out: set[str] = set()   # node routes users draw from (withdrawals), not put water into
        self.ras_out: set[str] = set()    # HEC-RAS laterals users draw from, the same
        # the slots with routes of their own the run has ("hms", "ras", "hspf"; set by the driver from the config
        # before any route is checked), and each slot once started (coupling/hechms.py, coupling/hecras.py,
        # coupling/hspf.py), which checks a route's element
        self.hec: set[str] = set()
        self.hms = None
        self.ras = None
        self.hspf = None

    def check(self, route: str, via: str | None = None):
        field = self.fields.get(route)
        if field is not None and via != field:
            raise ValueError(f"route {route!r} is a well of {field}: its water is asked through {field} only, so what "
                             "it pumps is the wellfield's (docs/design/wellfields.md)")
        if kind(route)[0] == "wellfield" and route not in self.groups:
            raise KeyError(f"route {route!r}: no [[wellfields]] named {kind(route)[1]!r}")
        if route in self.groups:  # booked as one route: requested, and delivered over its cells
            if route not in self.used:
                self.used.add(route)
                r = f"route:{route}:"
                if kind(route)[0] == "swat:place_of_use":  # over several channels (B14): each intake its own route
                    for sub, _ in self.groups[route]:
                        self.check(sub)
                    self.ledger.pair(r + "requested", [r + "delivered", r + "shortfall"], rtol=FLOAT32)
                elif kind(route)[0] == "wellfield":  # each well its own route, the wellfield their sum
                    for sub, _ in self.groups[route]:
                        self.check(sub, via=route)
                    if self.stepped:  # what was asked today is pumped at the period's end or held till then
                        self.ledger.pair(r + "requested", [r + "delivered", r + "held_change"])
                    elif self._reduces(route):  # what its wells pumped, and what they couldn't (B4)
                        self.reducible.add(route)
                        self.ledger.pair(r + "requested", [r + "delivered", r + "shortfall"])
                    else:
                        self.ledger.pair(r + "requested", r + "delivered")
                elif kind(route)[0] == "well" and self.stepped:  # its cells' requests held for the period's end
                    self.ledger.pair(r + "requested", [r + "delivered", r + "held_change"])
                elif kind(route)[0] == "well" and not self.stepped and self._reduces(route):
                    self.reducible.add(route)
                    self.ledger.pair(r + "requested", [r + "delivered", r + "shortfall"])
                else:
                    self.ledger.pair(r + "requested", r + "delivered")
            return
        k, name = kind(route)
        if k == "land" and ":" in name:   # onto a SWMM site's subcatchments, a watering group's
            self._site_land(route, name)
            if route not in self.used:
                self.used.add(route)
                self.ledger.pair(f"route:{route}:requested", f"route:{route}:delivered")
            return
        if (k.startswith("swat:") or k == "land") and self.swat is None:
            raise ValueError(f"route {route!r} needs a surface model ([swatplus]); this run has none")
        if k in ("well", "ground") and self.mf6 is None:
            raise ValueError(f"route {route!r} needs a [modflow6] model; this run has none")
        if k == "swmm":
            if name.count(":") != 1 or not all(name.split(":")):
                raise ValueError(f"route {route!r}: a SWMM node is swmm:<site>:<node>")
            if self.sites is not None:
                self._swmm_node(route)
        if k in ("hms", "ras", "hspf"):
            if k not in self.hec:
                section = {"hms": "hechms", "ras": "hecras", "hspf": "hspf"}[k]
                raise ValueError(f"route {route!r} needs a [{section}] model; this run has none")
            if not name:
                raise ValueError(f"route {route!r}: names no element")
            slot = {"hms": self.hms, "ras": self.ras, "hspf": self.hspf}[k]
            if slot is not None:
                slot.check_route(route)
        known = {"well": self.wells, "swat:place_of_use": self.places, "swat:point_source": self.points,
                 "ground": self.grounds, "land": self.lands}.get(k)
        if k == "swat:point_source" and name in self.own_points:
            raise KeyError(f"route {route!r}: {name!r} is the SWAT+ project's own point source (its recall record); "
                           "a route returns water through a point source of [swatplus] point_sources")
        if known is not None and name not in known:
            raise KeyError(f"route {route!r}: no {k} named {name!r}")
        if k in KINDS and route not in self.used:
            self.used.add(route)
            r = f"route:{route}:"
            if k == "swat:place_of_use":
                self.ledger.pair(r + "requested", [r + "delivered", r + "shortfall"], rtol=FLOAT32)
                self.ledger.zero(r + "overdraw")
            elif k == "swat:point_source":
                self.ledger.pair(r + "requested", r + "delivered", rtol=FLOAT32)
            elif k == "well" and self.stepped:  # what was asked today is pumped now or held for the period's end
                self.ledger.pair(r + "requested", [r + "delivered", r + "held_change"])
            elif k == "well" and self._reduces(route):  # what it pumped, and what it couldn't (B4)
                self.reducible.add(route)
                self.ledger.pair(r + "requested", [r + "delivered", r + "shortfall"])
            elif k == "swmm" and route in self.swmm_out:  # what the storage unit gave, and what it couldn't
                self.ledger.pair(r + "requested", [r + "delivered", r + "shortfall"])
                self.ledger.zero(r + "ramp_excess")
            elif k == "swmm":  # what SWMM took today, and what its ramp left on the way at midnight
                self.ledger.pair(r + "requested", [r + "delivered", r + "carried"])
                self.ledger.zero(r + "carried_excess")
            elif k in ("hms", "hspf"):  # a source or a reach inflow delivers all of it (its shortfall held to zero);
                # a diversion or a demand exit what it can
                self.ledger.pair(r + "requested", [r + "delivered", r + "shortfall"])
            elif k == "ras" and route in self.ras_out:  # what it gave: held to its limit, and RAS's rounding
                self.ledger.pair(r + "requested", [r + "delivered", r + "shortfall"])
                self.ledger.pair(r + "shortfall", [r + "limited", r + "rounding"])
                self.ledger.zero(r + "rounding_excess")
            elif k == "ras":  # what HEC-RAS took, and its eight characters' rounding of the rate
                self.ledger.pair(r + "requested", [r + "delivered", r + "rounding"])
            elif k == "land":  # what SWAT+ reports went in: into the soil, and running off
                self.ledger.pair(r + "requested", r + "delivered", rtol=FLOAT32)
                self.ledger.pair(r + "delivered", [r + "into_soil", r + "runoff"])
            else:
                self.ledger.pair(r + "requested", r + "delivered")

    def request(self, route: str, m3: float):
        self.check(route)
        self._add(route, m3)

    def _add(self, route: str, m3: float):
        """A route's request, and its group's (a wellfield's wells, a well's cells) by their shares."""
        self.req[route] += m3
        for sub, w in self.groups.get(route, ()):
            self._add(sub, m3 * w)

    def request_split(self, route: str, per_entry):
        """A route's day split among its entries by the user's own amounts (m3, one an entry of its group, in order;
        design 0028, B7: each well's pumping and each home's septic), not by the route's weights."""
        self.check(route)
        per_entry = np.asarray(per_entry, np.float64)
        subs = self.groups.get(route)
        if subs is None:
            if len(per_entry) != 1:
                raise ValueError(f"route {route!r} is one entry; {len(per_entry)} amounts given")
            self.req[route] += float(per_entry[0])
            return
        if len(per_entry) != len(subs):
            raise ValueError(f"route {route!r} has {len(subs)} entries; {len(per_entry)} amounts given")
        self.req[route] += float(per_entry.sum())
        for (sub, _), v in zip(subs, per_entry):
            self.req[sub] += float(v)

    def land_split(self) -> dict[str, np.ndarray]:
        """Each land route's water today on each of SWAT+'s HRUs (m3), by its weights."""
        out = {}
        for name, (_, rows) in self.lands.items():
            v = np.zeros(len(self.hrus))
            for i, w in rows:
                v[i] += self.req.get(f"land:{name}", 0.0) * w
            out[name] = v
        return out

    def apply_swat(self):
        if self.lands:  # the water onto the fields: into the soil, and running off by each route's share
            soil, off = np.zeros(len(self.hrus)), np.zeros(len(self.hrus))
            for name, v in self.land_split().items():
                share = self.lands[name][0].runoff
                soil += (1.0 - share) * v
                off += share * v
            self.swat.set(LAND_SOIL, soil / DAY)
            self.swat.set(LAND_RUNOFF, off / DAY)
        if self.places:
            d = np.zeros(len(self.places))
            for i, n in enumerate(self.places):
                d[i] = self.req.get(f"swat:place_of_use:{n}", 0.0) / DAY
            self.swat.set(S.DEMAND, d)
        if self.points:
            p = np.zeros(len(self.points))
            for i, n in enumerate(self.points):
                p[i] = self.req.get(f"swat:point_source:{n}", 0.0) / DAY
            if self.own_points:
                self.swat.set_at(S.POINT, self.point_index, p)
            else:
                self.swat.set(S.POINT, p)

    def read_swat(self, again: bool = False):
        """What SWAT+ took and gave on the day just run, into the ledger. ``again``: only what it gave the places of
        use, read again from a day run again (coupling/sameday.py: the run's SWAT+ after its probe), today's entries
        replaced."""
        L = self.ledger
        if again:
            L = _Replacing(L)
        if self.lands and not again:  # what went in, each HRU's shared among the routes on it by what each asked there
            soil, off = self.swat.get(LAND_SOIL) * DAY, self.swat.get(LAND_RUNOFF) * DAY
            split = self.land_split()
            asked_soil = sum((1.0 - self.lands[n][0].runoff) * v for n, v in split.items())
            asked_off = sum(self.lands[n][0].runoff * v for n, v in split.items())
            f_soil = np.divide(soil, asked_soil, out=np.zeros_like(soil), where=asked_soil > 0)
            f_off = np.divide(off, asked_off, out=np.zeros_like(off), where=asked_off > 0)
            for name, v in split.items():
                r = f"land:{name}"
                if r in self.used:
                    share = self.lands[name][0].runoff
                    into, run = float(((1.0 - share) * v * f_soil).sum()), float((share * v * f_off).sum())
                    L.enter(f"route:{r}:requested", self.req.get(r, 0.0))
                    L.enter(f"route:{r}:delivered", into + run)
                    L.enter(f"route:{r}:into_soil", into)
                    L.enter(f"route:{r}:runoff", run)
        if self.places:
            got = self.swat.get(S.WITHDRAWN) * DAY
            for i, n in enumerate(self.places):
                r = f"swat:place_of_use:{n}"
                if r in self.used:
                    want = self.req.get(r, 0.0)
                    L.enter(f"route:{r}:requested", want)
                    L.enter(f"route:{r}:delivered", got[i])
                    L.enter(f"route:{r}:shortfall", max(want - got[i], 0.0))
                    L.enter(f"route:{r}:overdraw", max(got[i] - want * (1 + FLOAT32) - 1e-6, 0.0))
            for route, subs in self.groups.items():  # a place over several channels (B14): its intakes added up
                if route in self.used and route.startswith("swat:place_of_use:"):
                    r = f"route:{route}:"
                    L.enter(r + "requested", self.req.get(route, 0.0))
                    for x in ("delivered", "shortfall"):
                        L.enter(r + x, sum(L.today(f"route:{s}:{x}") for s, _ in subs))
        if self.points and not again:
            got = self.swat.get(S.POINT)[self.point_index] * DAY
            for i, n in enumerate(self.points):
                r = f"swat:point_source:{n}"
                if r in self.used:
                    L.enter(f"route:{r}:requested", self.req.get(r, 0.0))
                    L.enter(f"route:{r}:delivered", got[i])

    def _reduces(self, route: str) -> bool:
        """A well route (or one over several cells) whose wells may pump less than asked: on a WEL package with
        AUTO_FLOW_REDUCE, or a multi-aquifer well [A: a MAW well always may, by a shut-off or its rate scaling]."""
        if self.mf6 is None:
            return False
        subs = [x for x, _ in self.groups.get(route, ())] or [route]
        for x in subs:
            if x in self.groups:  # a wellfield's well over several cells
                if self._reduces(x):
                    return True
                continue
            w = self.wells.get(kind(x)[1])
            if w is None:
                continue
            if self._maw(w[1]) or (hasattr(self.mf6, "flow_reduced") and self.mf6.flow_reduced(w[0])):
                return True
        return False

    def _maw(self, node):
        """A multi-aquifer well's (model view, 0-based number), or None for a WEL well's node."""
        if isinstance(node, tuple) and node[0] == "maw":
            view = self.mf6.view_of(node[2]) if hasattr(self.mf6, "view_of") else self.mf6
            return view, node[1]
        return None

    def apply_wells(self):
        if self.mf6 is None:
            self._entries, self._ground_entries = {}, {}
            return
        wel = {name: v for name, v in self.wells.items() if not self._maw(v[1])}
        self._entries = {**{name: v for name, v in self.wells.items() if self._maw(v[1])}, **self._entry_numbers(wel)}
        self._entries = {name: self._entries[name] for name in self.wells}  # the config's order
        self._ground_entries = self._entry_numbers(self.grounds)
        rates: dict[str, dict[int, float]] = defaultdict(dict)  # package -> entry -> m3 d-1, set once per package
        for name, (pkg, i) in self._ground_entries.items():  # injected: positive into the aquifer
            rates[pkg][i] = self.req.get(f"ground:{name}", 0.0)
        for name, (pkg, i) in self._entries.items():
            q = -self.req.get(f"well:{name}", 0.0)
            maw = self._maw(i)
            if maw:
                maw[0].set_maw_rate(pkg, maw[1], q)
            else:
                rates[pkg].pop(i, None)  # a well at a ground return's entry sets it last, as before
                rates[pkg][i] = q
        for pkg, by in rates.items():
            self.mf6.set_wells(pkg, list(by), list(by.values()))

    def _entry_numbers(self, wells: dict) -> dict:
        """name -> (package, entry) for WEL wells (name -> (package, node)), one read of each package's nodes."""
        out = {}
        by_pkg: dict[str, list[str]] = defaultdict(list)
        for name, (pkg, _) in wells.items():
            by_pkg[pkg].append(name)
        for pkg, names in by_pkg.items():
            for name, i in zip(names, self.mf6.entries(pkg, [wells[n][1] for n in names])):
                out[name] = (pkg, int(i))
        return {name: out[name] for name in wells}

    def read_wells(self):
        got = {}
        sim: dict[str, np.ndarray] = {}  # each package's simulated flows, read once

        def simvals(pkg):
            if pkg not in sim:
                sim[pkg] = self.mf6.simvals(pkg)
            return sim[pkg]
        for name, (pkg, i) in self._ground_entries.items():
            got[f"ground:{name}"] = simvals(pkg)[i]
        for name, (pkg, i) in self._entries.items():
            if not self._maw(i):
                got[f"well:{name}"] = -simvals(pkg)[i]
        for route, subs in self.groups.items():
            if route in self.used and kind(route)[0] in ("well", "ground"):  # (a place's are read_swat's, B14)
                q, v = self.req.get(route, 0.0), float(sum(got[s] for s, _ in subs))
                self.ledger.enter(f"route:{route}:requested", q)
                self.ledger.enter(f"route:{route}:delivered", v)
                if route in self.reducible:
                    self.ledger.enter(f"route:{route}:shortfall", q - v)
        for name, (pkg, i) in self._ground_entries.items():
            r = f"ground:{name}"
            if r in self.used:
                self.ledger.enter(f"route:{r}:requested", self.req.get(r, 0.0))
                self.ledger.enter(f"route:{r}:delivered", simvals(pkg)[i])
        for name, (pkg, i) in self._entries.items():
            r = f"well:{name}"
            if r in self.used:
                self.ledger.enter(f"route:{r}:requested", self.req.get(r, 0.0))
                maw = self._maw(i)
                if maw:  # what it pumped, and where that came from: the aquifer by its connections, and its wellbore
                    v, k = maw
                    got_r = -v.maw_pumped(pkg, k)
                    self.ledger.enter(f"route:{r}:from_aquifer", -float(v.simvals(pkg)[v.maw_connections(pkg, k)].sum()))
                    self.ledger.enter(f"route:{r}:from_wellbore", v.maw_wellbore(pkg, k))
                else:
                    got_r = -simvals(pkg)[i]
                self.ledger.enter(f"route:{r}:delivered", got_r)
                if r in self.reducible:  # what it couldn't pump (B4): AUTO_FLOW_REDUCE, a shut-off
                    self.ledger.enter(f"route:{r}:shortfall", self.req.get(r, 0.0) - got_r)
        for route in self._fields_used():  # each wellfield: the sum of what its wells were asked and pumped
            r = f"route:{route}:"
            q, v = self.req.get(route, 0.0), self._field_sum(route, "delivered")
            self.ledger.enter(r + "requested", q)
            self.ledger.enter(r + "delivered", v)
            if route in self.reducible:
                self.ledger.enter(r + "shortfall", q - v)

    def _fields_used(self) -> list[str]:
        return [g for g in self.groups if g in self.used and kind(g)[0] == "wellfield"]

    def _field_sum(self, route: str, x: str) -> float:
        """A wellfield's account: its wells' today, added up in its order."""
        return float(sum(self.ledger.today(f"route:{s}:{x}") for s, _ in self.groups[route]))

    def hold_wells(self):
        """Each day at MODFLOW 6's own steps: the wells' requests booked and added to the step's. A well over several
        cells holds each cell's entry (<name>#1, ...) and is booked as one route."""
        for name in self.wells:
            r = f"well:{name}"
            q = self.req.get(r, 0.0)
            if r in self.used:
                self.ledger.enter(f"route:{r}:requested", q)
                self.ledger.enter(f"route:{r}:held_change", q)  # the step's end takes it back out (let_go_wells)
            self.held[r] += q
        for route in self._held_groups():
            q = self.req.get(route, 0.0)
            self.ledger.enter(f"route:{route}:requested", q)
            self.ledger.enter(f"route:{route}:held_change", q)
            self.held[route] += q

    def _held_groups(self) -> list[str]:
        """The well routes over several cells, and the wellfields, in use at MODFLOW 6's own steps: wells before
        wellfields, so a wellfield's well over several cells is added up before the wellfield."""
        return ([g for g in self.groups if g in self.used and kind(g)[0] == "well"] +
                [g for g in self.groups if g in self.used and kind(g)[0] == "wellfield"])

    def release_wells(self, days: int):
        """After each of MODFLOW 6's own steps is prepared: each well pumps its period's held volume at the period's
        mean rate (``days``, the period's length)."""
        self._entries = self._entry_numbers(self.wells)
        rates: dict[str, dict[int, float]] = defaultdict(dict)
        for name, (pkg, i) in self._entries.items():
            rates[pkg][i] = -self.held.get(f"well:{name}", 0.0) / days
        for pkg, by in rates.items():
            self.mf6.set_wells(pkg, list(by), list(by.values()))

    def read_step_wells(self):
        """After each of MODFLOW 6's own steps in the period: what each well pumped over it (added up for the day), a
        well over several cells what its cells pumped."""
        sim: dict[str, np.ndarray] = {}
        got = {}
        for name, (pkg, i) in self._entries.items():
            r = f"well:{name}"
            if pkg not in sim:
                sim[pkg] = self.mf6.simvals(pkg)
            got[r] = -sim[pkg][i]
            if r in self.used:
                self.ledger.enter(f"route:{r}:delivered", got[r])
        for route in self._held_groups():  # (a wellfield's well over several cells added up above)
            got[route] = float(sum(got[s] for s, _ in self.groups[route]))
            self.ledger.enter(f"route:{route}:delivered", got[route])

    def let_go_wells(self):
        """At the period's end, after its steps: each well's held volume let go."""
        for name in self.wells:
            r = f"well:{name}"
            if r in self.used:
                self.ledger.enter(f"route:{r}:held_change", -self.held.get(r, 0.0))
        for route in self._held_groups():
            self.ledger.enter(f"route:{route}:held_change", -self.held.get(route, 0.0))
        self.held = defaultdict(float)

    def _site_land(self, route: str, name: str):
        """A route onto a site's watering group (land:<site>:<group>), checked against the config's sites."""
        if name.count(":") != 1 or not all(name.split(":")):
            raise ValueError(f"route {route!r}: water onto a SWMM site's subcatchments is land:<site>:<group>, a "
                             "[[sites.watering]] group of the site")
        site, group = name.split(":")
        groups = self.site_groups.get(site)
        if groups is None:
            raise KeyError(f"route {route!r}: no [[sites]] {site!r}")
        if group not in groups:
            raise KeyError(f"route {route!r}: site {site} has no [[sites.watering]] group {group!r} "
                           f"({sorted(groups) or 'none'})")
        if groups[group]:
            raise ValueError(f"route {route!r}: site {site}'s watering {group!r} takes its water from its file; a "
                             "group a route brings water to has no file")

    def site_land(self, site: str) -> list[str]:
        """The routes in use onto a site's watering groups (land:<site>:<group>)."""
        return sorted(r for r in self.used if r.startswith(f"land:{site}:"))

    # ---------- SWMM nodes ----------
    def _swmm_node(self, route: str) -> tuple:
        """A node route's site and the node's index in SWMM's inflow, checked (from the site's facts: the site may
        run in a worker process, coupling/site_worker.py)."""
        site_name, node = kind(route)[1].split(":")
        site = (self.sites or {}).get(site_name)
        if site is None:
            raise KeyError(f"route {route!r}: no [[sites]] {site_name!r}")
        if node not in site.nodes:
            raise KeyError(f"route {route!r}: site {site_name} has no node {node!r}")
        return site, site.inflow_index[node]

    def check_swmm(self):
        """Once the sites are built: every node route names a site and node, and what SWMM took of each thing that
        puts water into a site's nodes can be told (several of them, or one beside the .inp's own inflows, need the
        routing step after the set: a fixed step, or epaswmm-bmi timing a variable one)."""
        by_site: dict[str, list[str]] = defaultdict(list)
        for r in sorted(self.used):
            if r.startswith("swmm:"):
                site, _ = self._swmm_node(r)
                by_site[site.name].append(r)
        for r in sorted(self.swmm_out & self.used):
            site, _ = self._swmm_node(r)
            node = kind(r)[1].split(":")[1]
            if node not in site.cfg.withdrawals:
                raise ValueError(f"route {r!r}: users draw only from the storage units site {site.name} lists in "
                                 "withdrawals (with each one's minimum depth); it lists "
                                 f"{sorted(site.cfg.withdrawals)}")
        for name, groups in self.site_groups.items():
            routes = self.site_land(name)
            idle = sorted(g for g, filed in groups.items() if not filed and f"land:{name}:{g}" not in routes)
            if idle:
                import warnings
                warnings.warn(f"site {name}: watering {idle} have no file, and no route brings them water "
                              f"(land:{name}:<group>): they stay dry")
            site = self.sites.get(name)
            if routes and site is not None and site.cfg.start is not None:
                raise ValueError(f"site {name}: its land is handed over {site.cfg.start} (from), and routes {routes} "
                                 "put water on its subcatchments: before then it doesn't run; not built")
        for name, routes in by_site.items():
            site = self.sites[name]
            if site.cfg.start is not None:
                raise ValueError(f"site {name}: its land is handed over {site.cfg.start} (from), and routes {routes} "
                                 "put water in or draw from it: before then it doesn't run; not built")
        for name, site in self.sites.items():   # what puts water into its nodes: routes, and its springs
            springs = getattr(site.cfg, "springs", None) is not None
            routes = [r for r in by_site.get(name, []) if r not in self.swmm_out]
            if springs and site.cfg.start is not None:
                raise ValueError(f"site {name}: its land is handed over {site.cfg.start} (from), and its springs put "
                                 "MODFLOW 6's water into its nodes: before then it doesn't run; not built")
            if not routes and not springs:
                continue
            # SWMM reports external inflow for the whole system only. One route, or the springs, alone: all of it.
            # More (several of them, or the .inp's own [INFLOWS] beside): each one's part by the step SWMM ramped
            # its rate over, and the .inp's own inflows the rest (read_swmm)
            if not site.own_inflows and len(routes) + springs == 1:
                continue
            what = " and ".join(([f"routes {routes}"] if routes else []) + (["its springs"] if springs else []))
            if site.variable_step and not site.inflow_ramp:
                if not springs and not site.own_inflows:
                    raise ValueError(f"site {name}: routes {routes} into several nodes need a fixed routing step "
                                     "(VARIABLE_STEP 0): each route's water still on its way is its change of rate "
                                     "times half the step, and SWMM reports external inflow for the whole system only")
                beside = " beside its .inp's own external inflows ([INFLOWS])" if site.own_inflows else ""
                raise ValueError(f"site {name}: {what} put water into its nodes{beside}, and its routing step varies "
                                 "(VARIABLE_STEP). SWMM reports external inflow for the whole system only, so what it "
                                 "took of each is its water less its change of rate times half the routing step after "
                                 "the set, and this epaswmm-bmi doesn't give that step "
                                 "(node_water~incoming~external__ramp_duration with inflow_ramp: epaswmm-bmi after "
                                 "0.6.0, on Linux or macOS, without [REPORT] AVERAGES YES). Install one that does, or "
                                 "use a fixed routing step (VARIABLE_STEP 0)")
            if site.own_inflows:   # the .inp's own inflows: SWMM's external inflow less what was set through here
                k = f"site:{name}:"
                self.ledger.pair(k + "external_inflow", [k + "external_inflow:own"]
                                 + ([k + "springs:received"] if springs else [])
                                 + [f"route:{r}:delivered" for r in routes])

    def apply_swmm(self, site, springs: dict[int, float] | None = None):
        """Before the site's day: each node route's request as its node's inflow rate for the day, and each
        withdrawal's as its storage unit's withdrawal rate (both kept by the site for a restart's replay).
        ``springs``: the rate its springs put into each node today (m3 s-1, by the node's inflow index), added to
        the routes'."""
        rates, out = dict(springs or {}), {}
        for r in self._swmm_routes(site):
            if r in self.swmm_out:
                node = kind(r)[1].split(":")[1]
                k = site.storages.index(node)
                out[k] = out.get(k, 0.0) + self.req.get(r, 0.0) / DAY
                continue
            _, i = self._swmm_node(r)
            rates[i] = rates.get(i, 0.0) + self.req.get(r, 0.0) / DAY
        site.set_inflows(rates)
        site.set_withdrawals(out)

    def read_swmm(self, site, external: float, withdrawn: dict[str, float] | None = None,
                  springs: tuple[float, float] | None = None, ramp: float | None = None) -> float:
        """After the site's day: what each node route delivered. One route: SWMM's external inflow (its system's,
        all of which is the route's). Several: each one's request less its change of rate times half the routing
        step that followed the set, which SWMM ramps a set inflow over (``ramp``, s, as epaswmm-bmi timed it; None:
        the site's fixed routing step); their sum is held to SWMM's external inflow. ``springs``: the water the
        site's springs set on its nodes today (m3) and their rate's change since yesterday (m3 s-1, all its nodes
        together), one more source told apart the same way; returns what SWMM took of it (0 without). Where the
        .inp has external inflows of its own ([INFLOWS]) each source is told that way even alone, and the .inp's
        own inflows are the rest of SWMM's external inflow (``site:<name>:external_inflow:own``)."""
        L = self.ledger
        withdrawn = withdrawn or {}
        for r in [r for r in self._swmm_routes(site) if r in self.swmm_out]:
            want = self.req.get(r, 0.0)
            got = withdrawn.get(kind(r)[1].split(":")[1], 0.0)
            change = want / DAY - self.swmm_rate[r]
            L.enter(f"route:{r}:requested", want)
            L.enter(f"route:{r}:delivered", got)
            L.enter(f"route:{r}:shortfall", want - got)
            L.enter(f"route:{r}:ramp_excess",
                    max(got - want - abs(change) * site.routing_step / 2.0 * (1 + 1e-9) - 1e-9, 0.0))
            self.swmm_rate[r] = want / DAY
        routes = [r for r in self._swmm_routes(site) if r not in self.swmm_out]
        sources = len(routes) + (springs is not None)
        alone = sources == 1 and not site.own_inflows   # all of SWMM's external inflow is the one source's
        half = (site.routing_step if ramp is None else ramp) / 2.0
        total = sprung = 0.0
        if springs is not None:   # alone, all of SWMM's external inflow; otherwise its water less its ramp's
            sprung = external if alone else springs[0] - springs[1] * half
            total += sprung
        for r in routes:
            want = self.req.get(r, 0.0)
            change = want / DAY - self.swmm_rate[r]
            if alone:
                got = external
            else:
                got = want - change * half
            total += got
            carried = want - got
            L.enter(f"route:{r}:requested", want)
            L.enter(f"route:{r}:delivered", got)
            L.enter(f"route:{r}:carried", carried)
            L.enter(f"route:{r}:carried_excess",
                    max(abs(carried) - abs(change) * site.routing_step / 2.0 * (1 + 1e-9), 0.0))
            self.swmm_rate[r] = want / DAY
        if sources and site.own_inflows:   # the .inp's own inflows: the rest of SWMM's external inflow
            self.ledger.enter(f"site:{site.name}:external_inflow:own", external - total)
        elif sources > 1 and abs(total - external) > 1e-6 + 1e-9 * abs(external):
            raise AssertionError(f"site {site.name}: the node routes{' and springs' if springs is not None else ''} "
                                 f"delivered {total!r} m3 and SWMM's external inflow is {external!r} m3")
        return sprung

    def _swmm_routes(self, site) -> list[str]:
        return sorted(r for r in self.used if r.startswith(f"swmm:{site.name}:"))

    def close_day(self):
        for r in self.used:
            if r.startswith(("outfall:", "offsite:")):
                self.ledger.enter(f"route:{r}:requested", self.req.get(r, 0.0))
                self.ledger.enter(f"route:{r}:delivered", self.req.get(r, 0.0))
        self.req = defaultdict(float)

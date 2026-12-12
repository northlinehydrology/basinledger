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
"""

from __future__ import annotations

import datetime as dt
import math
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


class RasSlot:
    """HEC-RAS's day in the run: routes in, its outlets onto routes, its balance booked."""

    def __init__(self, cfg: dict, start: dt.date, days: int, folder: Path):
        from hecras_bmi import HecRasBmi

        self.cfg = cfg
        root = folder / "hecras"
        root.mkdir(parents=True, exist_ok=True)
        toml = root / "hecras.toml"
        toml.write_text(f'plan = "{cfg["plan"]}"\nengine = "{cfg["engine"]}"\nrunner = "{cfg.get("runner", "auto")}"\n'
                        f'run_dir = "{root / "run"}"\ntime_step = 86400\nthreads = {cfg.get("threads", 1)}\n')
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

    def field(self, route: str) -> float:
        """A routed boundary's value in its eight characters is in units of this many m3 s-1: cfs in the .b##, the
        plan's flow unit for a 2D boundary line."""
        bd = self.bmi._bnd["flow"][self.boundary[route]]
        return CFS if bd.b_header else self.bmi.units.flow

    def check_route(self, route: str) -> int:
        if route not in self.boundary:
            raise KeyError(f"route {route!r}: [hecras] boundaries names {sorted(self.boundary)}; give the flow boundary "
                           "a short name there")
        self.routes.add(route)
        return self.boundary[route]

    def day(self, L, rt, d: int) -> dict[str, float]:
        """Set the day's routes as their boundaries' flows, run HEC-RAS's day, book it; each outlet's volume (m3)."""
        b = self.bmi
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
        return out

    def stage(self, section: str) -> float:
        return float(self.bmi.get_value_ptr(XS_STAGE)[self.sections.index(section)])

    def flow(self, section: str) -> float:
        return float(self.bmi.get_value_ptr(XS_FLOW)[self.sections.index(section)])

    def declare(self, L):
        for route in sorted(self.routes):
            L.zero(f"route:{route}:rounding_excess", atol=0.0)

    def finalize(self):
        if getattr(self, "bmi", None) is not None:
            self.bmi.finalize()
            self.bmi = None

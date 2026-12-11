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
over the day. HEC-RAS writes the value in its own units into eight characters (the .b##), so what it takes is the
request rounded there: booked as ``route:ras:<name>:rounding`` (requested = delivered + rounding), and held to a
relative 2e-6 of the request (``rounding_excess`` stays zero). What it delivered is HEC-RAS's own volume through the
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
ROUNDING = 2e-6  # eight characters in the .b##, and HEC-RAS's single precision: the rounding allowed, relative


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
            q.append(rt.req.get(route, 0.0) / DAY)
        if idx:
            b.set_value_at_indices(FLOW, np.array(idx), np.array(q))
        b.update()
        took = np.asarray(b.get_value_ptr(BOUNDARY_VOLUME), float) if self.flow_names else np.zeros(0)
        for route in sorted(self.routes):
            r = f"route:{route}:"
            want = rt.req.get(route, 0.0)
            got = float(took[self.boundary[route]])
            L.enter(r + "requested", want)
            L.enter(r + "delivered", got)
            L.enter(r + "rounding", want - got)
            L.enter(r + "rounding_excess", max(abs(want - got) - ROUNDING * abs(want) - 1e-3, 0.0))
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

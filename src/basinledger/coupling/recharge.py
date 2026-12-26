"""SWAT+ recharge into MODFLOW 6, one day at a time (one-way).

Two sources, chosen by ``[recharge] source``:

- **aquifer** (the default): each SWAT+ aquifer's recharge as a depth rate (``soil_water_sat-zone_top__recharge_volume_flux``, m
  s-1), spread over the cells its map gives it. Every cell under an aquifer takes the same rate.
- **hru**: each HRU's percolation out of the bottom of its soil profile (``soil_water__percolation_volume_flux``, m s-1,
  swatplus-bmi 0.6.0), spread over the cells under that HRU's ground, so recharge follows land cover, soil and slope
  within a catchment. The map is scaled to each HRU's area in SWAT+ (``AreaMap.conserving``), so the volume sent is
  SWAT+'s percolation times its HRU areas, exactly, and nothing is booked ``by_the_map``. SWAT+ 62.0.1 puts the same
  day's percolation into the HRU's aquifer (``hru_hyds.f90``'s recharge hydrograph, summed by ``aqu_1d_control.f90``
  with its delay commented out), so where every HRU recharges an aquifer the total equals the aquifer path's, day by
  day: the driver books SWAT+'s own aquifer recharge beside it (``recharge:swat_aquifers``) and holds them equal.

Both are read through swatplus-bmi after the day, and the cells' rates go into the recharge package for the same day. ``sent`` is the volume leaving SWAT+ (rate x mapped area); after the solve,
``received`` is what MODFLOW 6's recharge package took in. The ledger holds them equal.

``made`` is what the surface model made: rate x each object's own area in it. Where a map's area differs from the
source's, sent differs from made, and the difference is booked as ``recharge:by_the_map``: water the map added
(positive) or couldn't place (negative). The area check (``[recharge] area_rtol``, 1e-6 unless the example turns it
off with ``area_check = false`` and says why) holds it to a tolerance.

**A delay between the soil's bottom and the water table** (``[recharge.delay]``, off unless set; ``RechargeDelay``).
Without it, no time passes between the two: water out of the bottom of SWAT+'s profile is MODFLOW 6's recharge the
same day. With it, each cell's recharge passes through a linear store first, its outflow the store over ``tau``
(days, per cell), solved exactly over the day. Only the surface model's recharge is delayed: groundwater the soil
didn't take (it is at the water table already), a nested site's infiltration and seepage, and a closed depression's
water (``[kettles]``) go straight in [A]. The
store is booked in the ledger (``recharge:delay:released``, ``recharge:delay:store_change``, and
``recharge:delay:in_store`` at the end of each day), so ``recharge:sent`` = released + the store's change, and the
water in transit is in a restart's state. With ``[transport]``, each species' recharge mass goes through a store of its
own beside the water's, emptied at the same rate (``RechargeDelay.step_mass``): the same equation, so the store is
well mixed and what it lets go carries its concentration [A] (docs/design.md, "Mass through the unsaturated zone").

**MODFLOW 6's unsaturated zone on chosen cells** (``[recharge.uzf]``, coupling/uzf.py). A cell with a UZF land entry
takes its recharge as UZF's infiltration instead (``recharge:to_uzf``), and the recharge package (with the delay, if
set) takes the rest (``recharge:to_rch``). ``received`` is then the recharge package's and UZF's flow into the
groundwater together.
"""

from __future__ import annotations

import numpy as np

from ..mapping import AreaMap
from ..units import DAY
from .modflow6 import Modflow6

RECHARGE = "soil_water_sat-zone_top__recharge_volume_flux"
PERCOLATION = "soil_water__percolation_volume_flux"  # per HRU, swatplus-bmi 0.6.0
SOURCES = {"aquifer": RECHARGE, "hru": PERCOLATION}
# HRU path: the percolation sent against SWAT+'s own aquifer recharge, each read as float32 and each area rounded to
# 1e-5 ha in the project's files [A]; on days a few small HRUs carry the recharge, the files' precision
# (swatplus.hru_area_precision) is added as the day's bound
AQUIFER_RTOL = 1e-5


class RechargeDelay:
    """A linear store per cell between the bottom of the soil profile and the water table.

    dS/dt = i - S / tau, with the day's inflow i at a constant rate over the day, solved exactly over one day:

        S1 = S0 e^(-1/tau) + I tau (1 - e^(-1/tau))       (I the day's inflow, m3; tau in days)
        released = S0 + I - S1                             (the day's outflow, m3: the integral of S / tau)

    so the store's water balance closes each day to rounding, and released is never negative when the inflow isn't.
    tau = 0 passes the day's inflow straight through. To a steady annual cycle of inflow the store keeps
    1 / sqrt(1 + (w tau)^2) of the swing and lags it by atan(w tau) / w, w = 2 pi / 365.25 d: 89% and 27.7 d at
    tau = 30 d (docs/design.md, A delay between the soil and the water table).

    A species' mass goes through a store of its own, the same way (``step_mass``): dM/dt = m - M / tau, so what it
    lets go is M / tau, its store's concentration times the water let go: a well-mixed store [A].

    ``tau``: days per cell (reduced node), the configured value times any calibration multiplier. ``store``: m3 per
    cell at the start (a restart's), else empty. ``start``: what the run's first day began with, m3 (carried through
    restarts for the summary). ``mass``: species -> kg per cell at the start (a restart's), else empty;
    ``mass_start``: species -> kg the run began with."""

    def __init__(self, tau: np.ndarray, store: np.ndarray | None = None, start: float | None = None,
                 mass: dict | None = None, mass_start: dict | None = None):
        tau = np.asarray(tau, float)
        if not np.all(np.isfinite(tau)) or np.any(tau < 0):
            raise ValueError("[recharge.delay] tau must be finite and at least 0 days in every cell")
        self.tau = tau
        x = np.divide(1.0, tau, out=np.full_like(tau, np.inf), where=tau > 0)
        self.keep = np.exp(-x)                                           # e^(-1/tau); 0 where tau = 0
        self.take = np.where(tau > 0, -tau * np.expm1(-x), 0.0)          # tau (1 - e^(-1/tau)), each day's inflow kept
        self.store = np.zeros_like(tau) if store is None else np.asarray(store, float).copy()
        if self.store.shape != tau.shape:
            raise ValueError(f"[recharge.delay] a saved store of {self.store.shape[0]} cells; the grid has "
                             f"{tau.shape[0]}")
        self.start = float(np.sum(self.store)) if start is None else float(start)
        self.released = self.change = 0.0
        self.out = np.zeros_like(tau)  # m3 per cell let go on the last day stepped
        self.mass: dict[str, np.ndarray] = {}
        for sp, m in (mass or {}).items():
            m = np.asarray(m, float).copy()
            if m.shape != tau.shape:
                raise ValueError(f"[recharge.delay] a saved {sp} store of {m.shape[0]} cells; the grid has "
                                 f"{tau.shape[0]}")
            self.mass[sp] = m
        self.mass_start = {sp: float(v) for sp, v in (mass_start or {}).items()}
        self.mass_released: dict[str, float] = {}
        self.mass_change: dict[str, float] = {}

    def step(self, inflow: np.ndarray) -> np.ndarray:
        """One day: ``inflow`` m3 per cell in, the store updated, and the m3 per cell released returned."""
        inflow = np.asarray(inflow, float)
        before = self.store
        after = before * self.keep + inflow * self.take
        out = before + inflow - after
        self.store = after
        self.out = out
        self.released = float(np.sum(out))
        self.change = float(np.sum(after) - np.sum(before))
        return out

    def step_mass(self, species: str, inflow: np.ndarray) -> np.ndarray:
        """One day of a species: ``inflow`` kg per cell in with the day's water, its store updated, and the kg per
        cell let go with the water returned. The first call starts an empty store (or a restart's)."""
        inflow = np.asarray(inflow, float)
        before = self.mass.get(species)
        if before is None:
            before = np.zeros_like(self.tau)
            self.mass_start.setdefault(species, 0.0)
        after = before * self.keep + inflow * self.take
        out = before + inflow - after
        self.mass[species] = after
        self.mass_released[species] = float(np.sum(out))
        self.mass_change[species] = float(np.sum(after) - np.sum(before))
        return out

    def mass_in_store(self, species: str) -> float:
        m = self.mass.get(species)
        return 0.0 if m is None else float(np.sum(m))

    def in_store(self) -> float:
        return float(np.sum(self.store))

    def state(self) -> dict:
        return {"store": self.store.copy(), "start": self.start}

    def mass_state(self) -> dict:
        return {"mass": {sp: m.tolist() for sp, m in self.mass.items()}, "mass_start": dict(self.mass_start)}


def delay_tau(spec: dict, n_cells: int, node_of, mapped: np.ndarray, multipliers: dict | None = None) -> np.ndarray:
    """Each cell's tau, days, from ``[recharge.delay]`` (config.py's ``_recharge_delay``): one value for every cell, a
    value per zone (``zones``, a CSV of cells and zone), or a value per cell (``map``, a CSV of cells and tau_days);
    cells as the recharge map gives them (mapping.py). Every cell the recharge map reaches (``mapped``, nodes) needs
    a tau. ``multipliers``: calibration's, ``all`` or a zone's (``zone=<id>``), each multiplying its cells' tau."""
    import csv
    from ..mapping import cell_node
    multipliers = multipliers or {}
    tau = np.full(n_cells, np.nan)
    zone = None
    if spec.get("map") is not None:
        with open(spec["map"], newline="") as f:
            for r in csv.DictReader(f):
                tau[cell_node(r, node_of, "[recharge.delay] map")] = float(r["tau_days"])
    elif spec.get("zones") is not None:
        values = spec["tau_days"]
        zone = np.full(n_cells, None, dtype=object)
        with open(spec["zones"], newline="") as f:
            for r in csv.DictReader(f):
                z = str(r["zone"])
                if z not in values:
                    raise ValueError(f"[recharge.delay] zones: zone {z!r} has no tau_days (zones given: "
                                     f"{sorted(values)})")
                n = cell_node(r, node_of, "[recharge.delay] zones")
                zone[n], tau[n] = z, float(values[z])
        unused = set(values) - {z for z in zone if z is not None}
        if unused:
            raise ValueError(f"[recharge.delay] tau_days for zones {sorted(unused)}, which no cell is in")
    else:
        tau[:] = float(spec["tau_days"])
    for where, m in multipliers.items():
        if where == "all":
            tau = tau * m
        elif where.startswith("zone="):
            if zone is None:
                raise ValueError(f"a recharge delay parameter for {where} needs [recharge.delay] zones")
            z = where.removeprefix("zone=")
            if not np.any(zone == z):
                raise ValueError(f"a recharge delay parameter for {where}: no cells in zone {z!r}")
            tau = np.where(zone == z, tau * m, tau)
        else:
            raise ValueError(f"a recharge delay parameter's target is delay.tau:all or delay.tau:zone=<id>, not "
                             f"delay.tau:{where}")
    missing = np.unique(mapped)[np.isnan(tau[np.unique(mapped)])]
    if len(missing):
        raise ValueError(f"[recharge.delay]: {len(missing)} cells the recharge map reaches have no tau (first, node "
                         f"{int(missing[0])})")
    return np.nan_to_num(tau, nan=0.0)  # cells no recharge reaches: nothing to hold


class RechargeLink:
    def __init__(self, swat, mf6: Modflow6, amap: AreaMap, package: str = "rch", source_area: np.ndarray | None = None,
                 var: str = RECHARGE, delay: RechargeDelay | None = None, uzf=None):
        self.swat, self.mf6, self.map, self.package, self.var = swat, mf6, amap, package, var
        self.source_area = amap.mapped_area() if source_area is None else np.asarray(source_area, float)
        self.delay = delay
        self.uzf = uzf  # [recharge.uzf]: coupling/uzf.py's UzfLink, taking the percolation on its land cells
        self.to_uzf = self.to_rch = 0.0
        self.made = 0.0
        grid = swat.get_var_grid(var)
        self._buf = np.empty(swat.get_grid_size(grid), dtype=np.float32)
        names = swat.get_grid_object_names(grid)
        if list(names) != amap.objects:
            raise ValueError(f"area map objects {amap.objects} differ from SWAT+'s {list(names)}")
        if swat.get_var_units(var) != "m s-1":
            raise ValueError(f"unexpected recharge units {swat.get_var_units(var)}")

    def transfer(self, extra: np.ndarray | None = None) -> float:
        """Read the day's recharge from SWAT+ (after its update) and set it in MODFLOW 6 (after prepare_day).
        Returns the volume sent, m3. ``extra``: m3 per cell added to the cells' recharge, and not in what's returned
        (groundwater SWAT+'s soil didn't take, under ``[groundwater_to_soil] rule = "water_table"``; a nested site's
        infiltration and seepage, coupling/swmm.py); the driver books each as its own sender."""
        self.swat.get_value(self.var, self._buf)
        rate = self._buf.astype(np.float64) * DAY  # m d-1 per aquifer
        self.rate = rate  # kept for the mass that goes with it (coupling/surface_mass.py)
        if not getattr(self, "_checked", False):
            self.check_package()
            self._checked = True
        self.cells = self.map.to_cells(rate, self.mf6.cell_area)  # m d-1 per node, before UZF and the delay
        cells = self._through_delay(self._to_uzf(self.cells))
        if extra is not None:
            cells = cells + np.asarray(extra, float) / self.mf6.cell_area
        self.mf6.set_recharge(self.package, cells)
        self.made = float(np.sum(rate * self.source_area))  # what the surface model made, one day
        return self.map.volume(rate)  # one day

    def _to_uzf(self, cells: np.ndarray) -> np.ndarray:
        """With [recharge.uzf], the cells UZF has land entries on take the day's recharge (m d-1) as UZF's
        infiltration; returned is the rest, for the recharge package. ``to_uzf`` and ``to_rch``: the day's m3 each."""
        if self.uzf is None:
            return cells
        on = self.uzf.on
        self.to_uzf = self.uzf.set_infiltration(np.where(on, cells, 0.0))
        rest = np.where(on, 0.0, cells)
        self.to_rch = float(np.sum(rest * self.mf6.cell_area))
        return rest

    def _through_delay(self, cells: np.ndarray) -> np.ndarray:
        """The day's recharge per cell (m d-1) through the delay's store, if there is one: what it releases."""
        if self.delay is None:
            return cells
        return self.delay.step(cells * self.mf6.cell_area) / self.mf6.cell_area

    def hold(self, extra: np.ndarray | None = None) -> float:
        """At MODFLOW 6's own steps (round D): read the day's recharge and add it to the step's, held until
        ``release``. Returns the volume sent from the surface model, m3, as ``transfer`` does."""
        self.swat.get_value(self.var, self._buf)
        rate = self._buf.astype(np.float64) * DAY
        self.rate = rate
        cells = self._through_delay(self.map.to_cells(rate, self.mf6.cell_area))
        if extra is not None:
            cells = cells + np.asarray(extra, float) / self.mf6.cell_area
        self.held = cells if getattr(self, "held", None) is None else self.held + cells
        self.made = float(np.sum(rate * self.source_area))
        return self.map.volume(rate)

    def release(self, days: int):
        """Set the period's held recharge as its mean rate over the period's ``days``, after each of its steps is
        prepared (a period's first step reads its own input, which this replaces). ``let_go`` empties the hold."""
        if not getattr(self, "_checked", False):
            self.check_package()
            self._checked = True
        self.mf6.set_recharge(self.package, self.held / days)  # set after each of the period's steps is prepared

    def held_volume(self) -> float:
        return 0.0 if getattr(self, "held", None) is None else float(np.sum(self.held * self.mf6.cell_area))

    def let_go(self):
        self.held = None

    def check_package(self):
        """The recharge package Basin Ledger sets must give each cell one entry with no auxiliary multiplier: an
        entry's rate is its cell's rate, so a second entry or a multiplier would change the volume sent."""
        nodes = self.mf6.package_nodes(self.package)
        unmapped = np.setdiff1d(np.unique(self.map.node), nodes)
        nodes = nodes[nodes >= 0]  # array recharge (RCHA) lists inactive columns as node 0
        if len(unmapped):
            raise ValueError(f"{len(unmapped)} mapped cells have no entry in MODFLOW 6's {self.package} package")
        if len(np.unique(nodes)) != len(nodes):
            raise ValueError(f"MODFLOW 6's {self.package} package has {len(nodes) - len(np.unique(nodes))} cells with "
                             "more than one entry; Basin Ledger sets one rate per cell")
        if self.mf6.aux_multiplier(self.package):
            raise ValueError(f"MODFLOW 6's {self.package} package has an auxiliary multiplier; Basin Ledger sets "
                             "the rate itself")

    def received(self) -> float:
        """Volume the recharge package took in on the day just solved, m3, and with [recharge.uzf] UZF's flow into
        the groundwater with it: what MODFLOW 6's groundwater took as recharge."""
        q = float(self.mf6.simvals(self.package).sum())
        return q + self.uzf.to_water_table() if self.uzf is not None else q


class HmsRecharge(RechargeLink):
    """HEC-HMS's aquifer recharge into MODFLOW 6, one day at a time (``[hechms] recharge = "modflow6"``;
    docs/design/mf6-beside-hec.md).

    Each subbasin's ``AQUIFER RECHARGE`` (hechms-bmi's
    ``soil_water_sat-zone_top__last-update_time_integral_of_recharge_volume_flux``, m over the subbasin in the day:
    groundwater layer 2's percolation out of its bottom, which leaves HEC-HMS) is spread over the
    cells its map gives it. The map is scaled to each subbasin's area in HEC-HMS (``AreaMap.conserving``), so what is
    sent is HEC-HMS's recharge, exactly, and nothing is booked ``by_the_map``. HEC-HMS's day runs before MODFLOW 6's,
    so the day's recharge is the same day's. ``[recharge.delay]`` works as with SWAT+; UZF isn't built here."""

    def __init__(self, hms, mf6: Modflow6, amap: AreaMap, package: str = "rch", delay: RechargeDelay | None = None):
        from .hechms import RECHARGE as HMS_RECHARGE
        self.hms, self.mf6, self.map, self.package = hms, mf6, amap, package
        self.var = HMS_RECHARGE
        self.source_area = np.asarray(hms.area, float)
        self.delay = delay
        self.uzf = None
        self.to_uzf = self.to_rch = 0.0
        self.made = 0.0
        if list(amap.objects) != list(hms.subbasins):
            raise ValueError(f"[recharge] map objects {amap.objects} differ from HEC-HMS's subbasins {hms.subbasins}")
        if self.var not in hms.bmi.get_output_var_names():
            raise ValueError(f"hechms-bmi reports no {self.var}: HEC-HMS's recharge can't reach MODFLOW 6")

    def _depth(self) -> np.ndarray:
        """The day's recharge per subbasin, m (NaN, where HEC-HMS wrote none, is none)."""
        return np.nan_to_num(np.asarray(self.hms.bmi.get_value_ptr(self.var), np.float64))

    def transfer(self, extra: np.ndarray | None = None) -> float:
        """Read the day's recharge from HEC-HMS (after its day) and set it in MODFLOW 6 (after prepare_day). Returns
        the volume sent, m3. ``extra``: m3 per cell added, and not in what's returned (as RechargeLink's)."""
        rate = self._depth()  # m d-1 per subbasin: one day
        self.rate = rate
        if not getattr(self, "_checked", False):
            self.check_package()
            self._checked = True
        self.cells = self.map.to_cells(rate, self.mf6.cell_area)
        cells = self._through_delay(self.cells)
        if extra is not None:
            cells = cells + np.asarray(extra, float) / self.mf6.cell_area
        self.mf6.set_recharge(self.package, cells)
        self.made = float(np.sum(rate * self.source_area))
        return self.map.volume(rate)

    def hold(self, extra: np.ndarray | None = None) -> float:
        raise NotImplementedError("HEC-HMS's recharge with [modflow6] steps = \"own\" isn't built")


class HspfRecharge(HmsRecharge):
    """HSPF's inflow to inactive groundwater into MODFLOW 6, one day at a time (``[hspf] recharge = "modflow6"``;
    docs/design/hspf-slot.md, link 1 and choice 3).

    Each pervious segment's IGWI over the day (hspf-bmi's ``groundwater_layer~inactive_water~incoming__volume_flux``
    added up over HSPF's steps by the slot, m over the segment; with DEEPFR 1, all of its inflow to groundwater) is
    spread over the cells its map gives it, the map scaled to each segment's area in the UCI's SCHEMATIC block, so what
    is sent is HSPF's IGWI exactly (``hspf:land:deep``). HSPF's day runs before MODFLOW 6's, so the day's recharge is
    the same day's. ``[recharge.delay]`` works as with SWAT+; UZF isn't built here."""

    def __init__(self, hspf, mf6: Modflow6, amap: AreaMap, package: str = "rch", delay: RechargeDelay | None = None):
        self.hspf, self.mf6, self.map, self.package = hspf, mf6, amap, package
        self.source_area = np.asarray(hspf.p_area, float)
        self.delay = delay
        self.uzf = None
        self.to_uzf = self.to_rch = 0.0
        self.made = 0.0
        names = [str(n) for n in hspf.perlnd]
        if list(amap.objects) != names:
            raise ValueError(f"[recharge] map objects {amap.objects} differ from HSPF's pervious segments {names}")

    def _depth(self) -> np.ndarray:
        """The day's IGWI per pervious segment, m."""
        return np.asarray(self.hspf.day_deep, np.float64)

    def hold(self, extra: np.ndarray | None = None) -> float:
        raise NotImplementedError("HSPF's recharge with [modflow6] steps = \"own\" isn't built")


class SitesRecharge:
    """Recharge from nested SWMM sites alone, for a run with MODFLOW 6 and no surface model (docs/components-and-links.md).

    Basin Ledger sets the whole package it's given, so every entry of that package must be on a site's mapped cell:
    a package of the model's own with entries elsewhere would have them set to zero. A package of the sites' own
    (``[recharge] add = true``, on the sites' cells) is the usual way. ``map`` is every site's map together, for the
    start-up's check that none of the model's own recharge falls on the same cells (coupling/existing.py)."""

    def __init__(self, mf6: Modflow6, package: str):
        self.mf6, self.package = mf6, package
        self.made = 0.0
        self.map: AreaMap | None = None

    def add_site(self, amap: AreaMap):
        if self.map is None:
            self.map = AreaMap(list(amap.objects), amap.obj.copy(), amap.node.copy(), amap.area.copy())
        else:
            m = self.map
            self.map = AreaMap(m.objects + list(amap.objects), np.concatenate([m.obj, amap.obj + len(m.objects)]),
                               np.concatenate([m.node, amap.node]), np.concatenate([m.area, amap.area]))

    def transfer(self, extra: np.ndarray | None = None) -> float:
        """Set the sites' recharge (``extra``, m3 per cell) for the day. Nothing comes from a surface model: returns 0."""
        if not getattr(self, "_checked", False):
            self.check_package()
            self._checked = True
        cells = (np.zeros(len(self.mf6.cell_area)) if extra is None
                 else np.asarray(extra, float) / self.mf6.cell_area)
        self.mf6.set_recharge(self.package, cells)
        return 0.0

    def hold(self, extra: np.ndarray | None = None) -> float:
        cells = (np.zeros(len(self.mf6.cell_area)) if extra is None
                 else np.asarray(extra, float) / self.mf6.cell_area)
        self.held = cells if getattr(self, "held", None) is None else self.held + cells
        return 0.0

    def release(self, days: int):
        if not getattr(self, "_checked", False):
            self.check_package()
            self._checked = True
        self.mf6.set_recharge(self.package, self.held / days)  # set after each of the period's steps is prepared

    def held_volume(self) -> float:
        return 0.0 if getattr(self, "held", None) is None else float(np.sum(self.held * self.mf6.cell_area))

    def let_go(self):
        self.held = None

    def check_package(self):
        nodes = self.mf6.package_nodes(self.package)
        nodes = nodes[nodes >= 0]
        unmapped = np.setdiff1d(np.unique(self.map.node), nodes)
        if len(unmapped):
            raise ValueError(f"{len(unmapped)} of the sites' mapped cells have no entry in MODFLOW 6's {self.package} "
                             "package")
        off = np.setdiff1d(nodes, self.map.node)
        if len(off):
            raise ValueError(f"MODFLOW 6's {self.package} package has {len(off)} entries off the sites' mapped cells, "
                             "which Basin Ledger would set to zero: give the sites a package of their own "
                             "([recharge] add = true)")
        if len(np.unique(nodes)) != len(nodes):
            raise ValueError(f"MODFLOW 6's {self.package} package has cells with more than one entry; Basin Ledger "
                             "sets one rate per cell")
        if self.mf6.aux_multiplier(self.package):
            raise ValueError(f"MODFLOW 6's {self.package} package has an auxiliary multiplier; Basin Ledger sets "
                             "the rate itself")

    def received(self) -> float:
        return float(self.mf6.simvals(self.package).sum())

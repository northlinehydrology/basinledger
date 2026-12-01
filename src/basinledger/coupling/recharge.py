"""SWAT+ recharge into MODFLOW 6, one day at a time (one-way).

Two sources, chosen by ``[recharge] source``:

- **aquifer** (the default): each SWAT+ aquifer's recharge as a depth rate (``soil_water_table__recharge_rate``, m
  s-1), spread over the cells its map gives it. Every cell under an aquifer takes the same rate.
- **hru**: each HRU's percolation out of the bottom of its soil profile (``soil_water__percolation_rate``, m s-1,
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
"""

from __future__ import annotations

import numpy as np

from ..mapping import AreaMap
from ..units import DAY
from .modflow6 import Modflow6

RECHARGE = "soil_water_table__recharge_rate"
PERCOLATION = "soil_water__percolation_rate"  # per HRU, swatplus-bmi 0.6.0
SOURCES = {"aquifer": RECHARGE, "hru": PERCOLATION}
# HRU path: the percolation sent against SWAT+'s own aquifer recharge, each read as float32 and each area rounded to
# 1e-5 ha in the project's files [A]; on days a few small HRUs carry the recharge, the files' precision
# (swatplus.hru_area_precision) is added as the day's bound
AQUIFER_RTOL = 1e-5


class RechargeLink:
    def __init__(self, swat, mf6: Modflow6, amap: AreaMap, package: str = "rch", source_area: np.ndarray | None = None,
                 var: str = RECHARGE):
        self.swat, self.mf6, self.map, self.package, self.var = swat, mf6, amap, package, var
        self.source_area = amap.mapped_area() if source_area is None else np.asarray(source_area, float)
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
        cells = self.map.to_cells(rate, self.mf6.cell_area)
        if extra is not None:
            cells = cells + np.asarray(extra, float) / self.mf6.cell_area
        self.mf6.set_recharge(self.package, cells)
        self.made = float(np.sum(rate * self.source_area))  # what the surface model made, one day
        return self.map.volume(rate)  # one day

    def hold(self, extra: np.ndarray | None = None) -> float:
        """At MODFLOW 6's own steps (round D): read the day's recharge and add it to the step's, held until
        ``release``. Returns the volume sent from the surface model, m3, as ``transfer`` does."""
        self.swat.get_value(self.var, self._buf)
        rate = self._buf.astype(np.float64) * DAY
        self.rate = rate
        cells = self.map.to_cells(rate, self.mf6.cell_area)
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
        """Volume the recharge package took in on the day just solved, m3."""
        return float(self.mf6.simvals(self.package).sum())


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

"""Riparian groundwater ET at stream cells (``[riparian_et]``; docs/design.md, Riparian groundwater ET at stream
cells). Built Nov 29, 2026, for the Virginia study's drought low flows.

A MODFLOW 6 EVT package of Basin Ledger's own, added to the run's copy, with one entry per stream cell the config
declares: its surface the stream bed's top, its extinction depth the config's, both fixed for the run. Each day,
after SWAT+'s day and before MODFLOW 6 solves the same day, its rate in each cell is the riparian strip's share of the
cell times the cell's unmet ET demand: the mean over the cell's HRU pieces, by their ground, of max(0, PET - ET) from
SWAT+'s day just run. MODFLOW 6 multiplies the rate by the cell's area, so the strip never takes more than its own
area times that demand.

``leaf_on`` (optional, added Dec 7, 2026): twelve monthly factors, 0 to 1, that the day's rate is multiplied by. A
dormant HRU leaves most of PET unmet because its plants aren't growing, not because it is short of water, so the
unmet demand alone is largest in winter; the factors keep the strip's take to the months its trees are in leaf.
Without it every month's factor is 1, as before.

The pieces:

- ``read_cells``: the cells file (the cell in the grid's form, ``surface_m``, ``length_m``);
- ``write_package``: the EVT package, written into the run's copy before MODFLOW 6 starts;
- ``strip_shares``: each cell's strip share, ``2 x width x length / cell area``, held to the HRU ground in the cell;
- ``cell_demand``: each cell's unmet demand, from each HRU's;
- ``RiparianET``: the day, SWAT+'s side read and MODFLOW 6's set and read.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..mapping import AreaMap

PET = "land_surface_water__potential_evapotranspiration_volume_flux"  # HRU, m s-1: SWAT+'s pet_day (hwb_d%pet)
ET = "land_surface_water__evapotranspiration_volume_flux"  # HRU, m s-1: ep_day + es_day + canev (hwb_d%et)
DAY = 86400.0
ABOVE_ATOL = 1e-9  # riparian_et:above_demand_share's tolerance: EVT takes at most its rate times the cell's area
PACKAGE = "riparian"


@dataclass
class Cells:
    """The stream cells, in the file's order: each cell 0-based in the grid's form, its stream bed's top (m) and the
    stream's length in it (m)."""
    cells: list[tuple[int, ...]]
    surface: np.ndarray
    length: np.ndarray

    def __len__(self):
        return len(self.cells)


def read_cells(path) -> Cells:
    """The cells file: ``layer, row, col`` (DIS) or ``layer, icell2d`` (DISV), 0-based, then ``surface_m`` and
    ``length_m``. The package is written before MODFLOW 6 starts, so nodes (``node``) aren't taken; a cell given
    twice, a form mixed with the other, and a surface or length that isn't a finite number (a length below 0) are
    refused."""
    where = f"[riparian_et] cells ({path})"
    cells, surface, length = [], [], []
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError(f"{where}: no cells")
    for i, r in enumerate(rows, start=2):
        has = {k for k in ("node", "layer", "row", "col", "icell2d") if (r.get(k) or "").strip()}
        if has == {"layer", "row", "col"}:
            cell = (int(r["layer"]), int(r["row"]), int(r["col"]))
        elif has == {"layer", "icell2d"}:
            cell = (int(r["layer"]), int(r["icell2d"]))
        else:
            raise ValueError(f"{where}, line {i}: gives {sorted(has) or 'no cell'}; give layer, row, col (DIS) or "
                             "layer, icell2d (DISV), 0-based (nodes aren't taken: the package is written before "
                             "MODFLOW 6 starts)")
        try:
            z, length_m = float(r["surface_m"]), float(r["length_m"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"{where}, line {i}: needs surface_m (the stream bed's top, m) and length_m (the "
                             "stream's length in the cell, m)") from None
        if not np.isfinite(z) or not np.isfinite(length_m) or length_m < 0:
            raise ValueError(f"{where}, line {i}: surface_m {z} and length_m {length_m} must be finite, the length "
                             "0 or more")
        cells.append(cell)
        surface.append(z)
        length.append(length_m)
    if len({len(c) for c in cells}) > 1:
        raise ValueError(f"{where}: cells in both DIS and DISV form")
    seen = set()
    for c in cells:
        if c in seen:
            raise ValueError(f"{where}: cell {c} is given twice")
        seen.add(c)
    return Cells(cells, np.array(surface, float), np.array(length, float))


def write_package(ws, model: str, package: str, cells: Cells, depth: float) -> str:
    """The EVT package (``EVT6``) of Basin Ledger's own, written into a run's copy with its line in the model's name
    file: one entry per cell, its surface the cell's ``surface_m``, its rate 0 (set every day) and its extinction depth
    ``depth`` (m). In a model not in metres the driver sets both again each day in the model's units
    (``RiparianET.before_solve``). A package name the model has, and cells in the other grid's form, are refused.
    Returns the start-up's note."""
    from .existing import _model_nam
    ws = Path(ws)
    nam, have, grid = _model_nam(ws, model)
    size = {"dis": 3, "disv": 2, "disu": 1}[grid]
    if package.lower() in have:
        raise ValueError(f"[riparian_et] the model has a package {package!r}; name the one Basin Ledger adds otherwise "
                         "(package)")
    if any(len(c) != size for c in cells.cells):
        raise ValueError(f"[riparian_et] cells must be in {grid.upper()} form "
                         f"({'layer, row, col' if size == 3 else 'layer, icell2d'})")
    f = f"{model.lower()}.{package.lower()}.evt"
    rows = "\n".join("  " + " ".join(str(i + 1) for i in c) + f"  {z:.10g}  0.0  {depth:.10g}"
                     for c, z in zip(cells.cells, cells.surface))
    (ws / f).write_text("# Basin Ledger: riparian groundwater ET at stream cells (coupling/riparian.py); the surface "
                        "is the stream bed's top, the rate set every day\n"
                        f"BEGIN options\nEND options\n\nBEGIN dimensions\n  MAXBOUND  {len(cells)}\nEND dimensions\n\n"
                        f"BEGIN period  1\n{rows}\nEND period  1\n")
    text = nam.read_text().splitlines()
    end = next(i for i, x in enumerate(text) if [w.upper() for w in x.split()[:2]] == ["END", "PACKAGES"])
    nam.write_text("\n".join(text[:end] + [f"  EVT6  {f}  {package.lower()}"] + text[end:]) + "\n")
    return (f"{package.lower()}: riparian groundwater ET Basin Ledger adds to the run's copy, on {len(cells)} stream "
            f"cells, the surface at the stream bed, extinction {depth:g} m, the rate the strip's share of SWAT+'s "
            "unmet demand")


def strip_shares(length: np.ndarray, width: float, cell_area: np.ndarray, ground: np.ndarray
                 ) -> tuple[np.ndarray, np.ndarray]:
    """Each cell's strip share of its area: ``2 x width x length / cell area``, held to the HRU ground in the cell
    over its area (the strip is a part of that ground). Returns the shares and which cells were held to the ground."""
    share = 2.0 * float(width) * np.asarray(length, float) / np.asarray(cell_area, float)
    cap = np.clip(np.asarray(ground, float) / np.asarray(cell_area, float), 0.0, 1.0)
    held = share > cap
    return np.where(held, cap, share), held


def cell_demand(amap: AreaMap, hru_demand: np.ndarray, nodes: np.ndarray, n_cells: int) -> np.ndarray:
    """Each riparian cell's (``nodes``) unmet demand, m d-1: the mean over the cell's HRU pieces of their HRU's
    (``hru_demand``, by ``amap.objects``), weighted by each piece's ground. 0 on a cell with no HRU ground."""
    a = np.asarray(amap.area, float)
    vol = np.bincount(amap.node, weights=a * np.asarray(hru_demand, float)[amap.obj], minlength=n_cells)[nodes]
    ground = np.bincount(amap.node, weights=a, minlength=n_cells)[nodes]
    return np.divide(vol, ground, out=np.zeros(len(nodes)), where=ground > 0)


class RiparianET:
    """The riparian EVT package's day (``[riparian_et]``). SWAT+'s side at start-up; ``attach`` adds MODFLOW 6's once
    the package has its entries (after the first ``prepare_day``). Each day ``before_solve`` sets the rate from SWAT+'s
    day just run, and ``after_solve`` reads what EVT took."""

    def __init__(self, sw, amap: AreaMap, cells: Cells, width: float, depth: float, package: str = PACKAGE,
                 leaf_on=None):
        """``amap``: each HRU's ground in each cell (the recharge map by HRU, as read). ``width``: the strip's width
        on each side of the stream (m); ``depth``: the extinction depth (m); ``leaf_on``: twelve monthly factors, 0
        to 1, on the day's rate (None: 1 every month)."""
        if leaf_on is not None:
            leaf_on = np.asarray(leaf_on, float)
            if leaf_on.shape != (12,) or not np.all((leaf_on >= 0) & (leaf_on <= 1)):
                raise ValueError("[riparian_et] leaf_on is twelve monthly factors, each 0 to 1")
        self.leaf_on = leaf_on
        missing = [v for v in (PET, ET) if not sw.has(v)]
        if missing:
            raise ValueError(f"[riparian_et] needs swatplus-bmi's {', '.join(missing)}")
        if not (np.isfinite(width) and width >= 0):
            raise ValueError("[riparian_et] width_m is a number of metres, 0 or more")
        if not (np.isfinite(depth) and depth > 0):
            raise ValueError("[riparian_et] extinction_depth is a positive number of metres")
        self.sw, self.map, self.cells = sw, amap, cells
        self.width, self.depth, self.package = float(width), float(depth), package
        names = list(sw.names(ET))
        if list(sw.names(PET)) != names:
            raise ValueError("[riparian_et] swatplus-bmi's PET and ET aren't on the same HRUs")
        index = {h: i for i, h in enumerate(names)}
        lost = [h for h in amap.objects if h not in index]
        if lost:
            raise ValueError(f"[riparian_et] HRUs of the map SWAT+ doesn't report ET for: {lost[:5]}")
        self.hru = np.array([index[h] for h in amap.objects], int)  # amap.objects -> swatplus-bmi's HRU order
        self.mf6 = None
        self.notes: list[str] = []
        self.demand = self.taken = 0.0  # the day's, m3

    def attach(self, mf6):
        """MODFLOW 6's side: the cells' nodes (each in the package, in the file's order), the strip's shares and the
        start-up's notes."""
        nodes = np.array([mf6.node(*c) for c in self.cells.cells], int)
        have = mf6.package_nodes(self.package)
        if len(have) != len(nodes) or not np.array_equal(have, nodes):
            raise ValueError(f"[riparian_et] MODFLOW 6's {self.package} package must have one entry per cell of the "
                             f"cells file, in its order, as Basin Ledger writes it into the run's copy ({len(have)} "
                             f"entries, {len(nodes)} cells)")
        self.mf6, self.nodes = mf6, nodes
        n = mf6.nodes
        self.n_cells = n
        self.cell_area = np.asarray(mf6.cell_area, float)[nodes]
        self.ground = np.bincount(self.map.node, weights=np.asarray(self.map.area, float), minlength=n)[nodes]
        self.share, held = strip_shares(self.cells.length, self.width, self.cell_area, self.ground)
        self.strip_area = float(np.sum(self.share * self.cell_area))
        if held.any():
            self.notes.append(f"{int(held.sum())} of {len(nodes)} cells' strips (2 x width_m x length_m) are wider "
                              "than the HRU ground in the cell: each held to that ground")
        bare = int(np.sum(self.ground <= 0))
        if bare:
            self.notes.append(f"{bare} of {len(nodes)} cells have no HRU ground: no demand, no riparian ET")
        top = mf6.node_values("TOP", "DIS")[nodes]
        above = self.cells.surface > top
        if above.any():
            self.notes.append(f"{int(above.sum())} cells have the stream bed above MODFLOW 6's top, by up to "
                              f"{float(np.max((self.cells.surface - top)[above])):.2f} m: is surface_m the bed's "
                              "top, in metres?")
        self.notes.append(f"{len(nodes)} stream cells, the strip {self.strip_area / 1e6:.3g} km2 "
                          f"({self.strip_area / max(float(self.ground.sum()), 1.0):.1%} of their HRU ground)")

    def hru_demand(self) -> np.ndarray:
        """Each HRU's unmet demand from SWAT+'s day just run, m d-1, by ``map.objects``: max(0, PET - ET)."""
        pet = self.sw.get(PET).astype(float) * DAY
        et = self.sw.get(ET).astype(float) * DAY
        return np.clip(pet - et, 0.0, None)[self.hru]

    def leaf_factor(self, month: int | None) -> float:
        """The day's ``leaf_on`` factor (1 without ``leaf_on``); ``month`` 1 to 12 is needed with it."""
        if self.leaf_on is None:
            return 1.0
        if month is None or not 1 <= int(month) <= 12:
            raise ValueError("[riparian_et] leaf_on needs the day's month (1 to 12)")
        return float(self.leaf_on[int(month) - 1])

    def before_solve(self, month: int | None = None) -> float:
        """Set the day's rate, after ``prepare_day`` and before the solve: the strip's share times each cell's unmet
        demand, times the month's ``leaf_on`` factor. The surface and the extinction depth are set with it, in the
        model's units, whatever a period of the file read. Returns the most EVT may take today, m3."""
        rate = (self.share * cell_demand(self.map, self.hru_demand(), self.nodes, self.n_cells)
                * self.leaf_factor(month))  # m d-1 of the cell
        self.mf6.set_entries("SURFACE", self.package, self.cells.surface)
        self.mf6.set_entries("DEPTH", self.package, np.full(len(self.nodes), self.depth))
        self.mf6.set_entries("RATE", self.package, rate)
        self.demand = float(np.sum(rate * self.cell_area))
        return self.demand

    def after_solve(self) -> float:
        """What EVT took out of the aquifer today, m3, positive."""
        self.taken = float(-np.sum(self.mf6.simvals(self.package)))
        return self.taken

    def above_demand_share(self) -> float:
        """The day's take above its demand, over the demand (at least 1 m3): zero, as EVT never takes more."""
        return max(self.taken - self.demand, 0.0) / max(self.demand, 1.0)

    def summary(self) -> dict:
        """The setting and the strip, for ``summary.json`` (the driver adds the run's totals from the ledger)."""
        return {"cells": len(self.cells), "package": self.package, "width_m": self.width,
                "extinction_depth_m": self.depth, "strip_area_m2": getattr(self, "strip_area", float("nan")),
                "leaf_on": None if self.leaf_on is None else [float(x) for x in self.leaf_on]}

"""Dated land maps to a trajectory map and a land change schedule (docs/design/dated-land-change.md, HRUs from the
overlay of the dated maps; Andrew's decision 5, Dec 22, 2026: the helper lives in Basin Ledger).

SWAT+ changes a whole HRU, so every area with its own dated history has to be its own HRU, made in the study's build.
The build's land use raster becomes a **trajectory map**: each cell whose land changes in a way the study counts gets
the code of its trajectory (its sequence of classes on the maps' dates), and every other cell keeps its class on the
map the build starts from. QSWAT+ then makes HRUs as usual, each trajectory code a land use of its own in its lookup,
a copy of the trajectory's first class. After the editor, a study points each trajectory HRU's ``lu_mgt`` back at its
first land use, and the schedule is written from each HRU's trajectory.

Which changes count, the dates and the floor are the study's choices, each with its reason (the Rappahannock: new
developed land, dated at its Annual NLCD maps, a 1 ha floor per landscape unit). A trajectory's cells in a zone (a
landscape unit) below the floor are left at their starting class, as if they didn't change.

    from basinledger import trajectories as T
    traj = T.trajectories({dt.date(2001, 1, 1): nlcd2001, dt.date(2008, 1, 1): nlcd2008, ...},
                          counts=lambda old, new: new in DEVELOPED and old not in DEVELOPED,
                          zones=lsu_raster, floor_cells=11, first_code=1000)
    traj.codes            # the trajectory map: the first map's class, or a trajectory code
    traj.table            # code -> ((date, class), ...): the class from each date on
    T.write_schedule(path, T.schedule(hru_codes, traj.table, land_use))   # hru,date,land_use

Pure numpy: reading and writing rasters is the study's (rasterio, as ``mapping.py``).
"""

from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np


@dataclass
class Trajectories:
    codes: np.ndarray                                   # the trajectory map, the maps' shape
    table: dict[int, tuple[tuple[dt.date, int], ...]]   # code -> ((date, class), ...), the first date's class first
    cells: dict[int, int]                               # code -> its cells
    dropped: int                                        # cells of a counted change left at their class (the floor)


def trajectories(maps: dict[dt.date, np.ndarray], counts: Callable[[int, int], bool] | None = None,
                 zones: np.ndarray | None = None, floor_cells: int = 0, first_code: int = 1000,
                 nodata: int | None = None) -> Trajectories:
    """The trajectory map of dated class maps (all one shape), from the first date's map.

    ``counts(old, new)``: whether a change from class ``old`` to ``new`` between two dates counts (every change when
    None). A cell's trajectory is its class on the first map, then each counted change on the date of the map it first
    shows on; an uncounted change keeps the class it had. ``zones`` (same shape) and ``floor_cells``: in each zone, a
    trajectory with fewer cells than the floor is dropped there. ``nodata`` cells are left alone. Codes are numbered
    from ``first_code`` in order of first appearance, row by row, so the same maps give the same codes."""
    dates = sorted(maps)
    if len(dates) < 2:
        raise ValueError("trajectories: give at least two dated maps")
    first = np.asarray(maps[dates[0]])
    if any(np.asarray(maps[d]).shape != first.shape for d in dates):
        raise ValueError("trajectories: the maps differ in shape")
    if zones is not None and np.asarray(zones).shape != first.shape:
        raise ValueError("trajectories: zones differ in shape from the maps")
    if counts is None:
        counts = lambda old, new: old != new   # noqa: E731
    if first_code <= int(np.nanmax(np.stack([np.asarray(maps[d]) for d in dates]))):
        raise ValueError(f"trajectories: first_code {first_code} isn't above every class in the maps")
    flat = {d: np.asarray(maps[d]).ravel() for d in dates}
    n = first.size
    seqs: list[tuple] = [()] * n
    ok = np.ones(n, bool) if nodata is None else np.all([flat[d] != nodata for d in dates], axis=0)
    memo: dict[tuple, tuple] = {}
    for i in np.flatnonzero(ok):
        key = tuple(int(flat[d][i]) for d in dates)
        if key not in memo:
            cur, seq = key[0], [(dates[0], key[0])]
            for d, c in zip(dates[1:], key[1:]):
                if c != cur and counts(cur, c):
                    seq.append((d, c))
                    cur = c
            memo[key] = tuple(seq) if len(seq) > 1 else ()
        seqs[i] = memo[key]
    z = np.asarray(zones).ravel() if zones is not None else np.zeros(n, int)
    if floor_cells > 0:
        size: dict[tuple, int] = {}
        for i, s in enumerate(seqs):
            if s:
                size[(z[i], s)] = size.get((z[i], s), 0) + 1
        dropped = 0
        for i, s in enumerate(seqs):
            if s and size[(z[i], s)] < floor_cells:
                seqs[i] = ()
                dropped += 1
    else:
        dropped = 0
    codes = first.ravel().copy()
    code_of: dict[tuple, int] = {}
    cells: dict[int, int] = {}
    for i, s in enumerate(seqs):
        if not s:
            continue
        if s not in code_of:
            code_of[s] = first_code + len(code_of)
        c = code_of[s]
        codes[i] = c
        cells[c] = cells.get(c, 0) + 1
    return Trajectories(codes.reshape(first.shape), {c: s for s, c in code_of.items()}, cells, dropped)


def lookup(table: dict[int, tuple], land_use: dict[int, str]) -> dict[int, str]:
    """QSWAT+'s lookup for the trajectory codes: each a land use of its own, a copy of its first class's land use (the
    study adds them to the editor's tables, then points each HRU's ``lu_mgt`` back at the first land use). Named
    ``<first land use>_t<code>``."""
    return {c: f"{land_use[seq[0][1]]}_t{c}" for c, seq in table.items()}


def schedule(hru_codes: dict[str, int], table: dict[int, tuple], land_use: dict[int, str]) -> list[tuple[str, dt.date,
                                                                                                        str]]:
    """The land change schedule: for each HRU on a trajectory code, a row for each dated class after its first,
    (hru, date, land use), with ``land_use`` naming each class's landuse.lum row. HRUs not on a trajectory have none."""
    rows = []
    for hru, c in hru_codes.items():
        if c not in table:
            continue
        for d, cls in table[c][1:]:
            if cls not in land_use:
                raise ValueError(f"trajectory {c}: class {cls} has no land use in the lookup")
            rows.append((hru, d, land_use[cls]))
    return sorted(rows, key=lambda r: (r[1], r[0]))


def write_schedule(path: str | Path, rows) -> Path:
    """``rows`` as a [land_change] schedule CSV: hru,date,land_use."""
    path = Path(path)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["hru", "date", "land_use"])
        for hru, d, lu in rows:
            w.writerow([hru, d.isoformat(), lu])
    return path

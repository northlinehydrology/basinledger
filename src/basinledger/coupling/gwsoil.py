"""Groundwater up into the soil: MODFLOW 6's water to SWAT+'s HRU soil layers (docs/design.md, Groundwater up into the
soil). Built Nov 8-9, 2026 on swatplus-bmi 0.7.0's ``soil_layer_water__groundwater_inflow_volume_flux`` (its name since
0.25.0). Three rules for how much water leaves each cell (``rule = "drain"``, chosen Nov 9, ``"gwflow"``, or
``"water_table"``, Nov 27: a drain at MODFLOW 6's top, which is the profile's bottom, and SWAT+'s layers below the water
table held, docs/design.md, A water-table link) and an optional cap (``cap = "none"``, chosen, or ``"room"``), both
required in a config. The pieces:

- ``cell_shares``: each HRU's share of a cell's mapped ground, which splits a cell's water among the HRUs over it;
- ``to_layers``: water from each (cell, HRU) row into that HRU's layers below the cell's water table, each in
  proportion to its thickness below it (gwflow's split);
- ``drain_elevation``: the bottom of the soil profile under each cell, MODFLOW 6's top less the profile depths of the
  HRUs over it, by their shares, for a drain at the profile's bottom;
- ``hru_table_height``, ``held_layers``: the water table's height above each HRU's profile bottom (MODFLOW 6's heads
  above its top, by the HRU's ground in each cell), and which of its layers are held below it (``water_table``);
- ``top_problems``: MODFLOW 6's top checked against each HRU's land surface less its profile depth (``water_table``);
- ``row_table_height``, ``table_shares``: with each map row's own land surface (a ``land_surface`` file per row), the table
  in each HRU's piece of a cell, and a cell's drain water split among its pieces by their soil below it;
- ``held_overlap``: with ``modflow6_top = "land_surface"`` (docs/design.md, Held layers with MODFLOW 6's top at the land
  surface), MODFLOW 6's storage in the soil band under the HRUs that hold layers, which SWAT+'s held layers store too.

Soil layers are given flat, as the hly grid has them: ``layer_hru`` (each layer's HRU index) and ``layer_bottom``
(each layer's bottom depth below the surface, m).
"""

from __future__ import annotations

import numpy as np

from ..mapping import AreaMap


def cell_shares(amap: AreaMap, n_cells: int) -> np.ndarray:
    """Per map row, its HRU's share of the cell's mapped ground; a cell's shares add to 1."""
    covered = np.bincount(amap.node, weights=amap.area, minlength=n_cells)
    return amap.area / covered[amap.node]


def profile_depth(layer_hru: np.ndarray, layer_bottom: np.ndarray, n_hru: int) -> np.ndarray:
    """Each HRU's profile depth (its deepest layer's bottom), m."""
    out = np.zeros(n_hru)
    np.maximum.at(out, layer_hru, layer_bottom)
    return out


def drain_elevation(amap: AreaMap, top: np.ndarray, depth: np.ndarray, n_cells: int) -> np.ndarray:
    """Per cell, MODFLOW 6's top less the profile depth of the HRUs over it, weighted by their shares of the cell's
    ground; NaN where no HRU is mapped."""
    shares = cell_shares(amap, n_cells)
    d = np.bincount(amap.node, weights=shares * depth[amap.obj], minlength=n_cells)
    out = top - d
    out[np.bincount(amap.node, minlength=n_cells) == 0] = np.nan
    return out


def layer_split(top_depth: np.ndarray, bottom_depth: np.ndarray, water_depth: float) -> np.ndarray:
    """One HRU's layers (tops and bottoms, m below the surface): the share of water each takes when the water table
    is ``water_depth`` below the surface, by its thickness below the water table. All zero with the water table
    below the profile."""
    below = np.clip(bottom_depth - np.maximum(top_depth, water_depth), 0.0, None)
    total = below.sum()
    return below / total if total > 0 else np.zeros_like(below)


def to_layers(row_volume: np.ndarray, row_water_depth: np.ndarray, amap: AreaMap, layer_hru: np.ndarray,
              layer_bottom: np.ndarray) -> tuple[np.ndarray, float]:
    """Volumes (m3) per map row into the HRU's soil layers, each row split at its own cell's depth to water
    (``layer_split``'s rule, for every row at once). Returns m3 per layer, and the volume of rows whose water table is
    below their HRU's profile: that water still left the cell (a drain under a cell is at the deepest profile over
    it, by share), so it goes to the HRU's bottom layer, where it reaches the soil. Vectorized Nov 13, 2026: the loop
    over rows took half of a coupled day on a study basin (2,371 HRUs, 11,400 rows); ``to_layers_loop`` is the
    reference it is tested against."""
    layer_hru = np.asarray(layer_hru)
    layer_bottom = np.asarray(layer_bottom, float)
    row_volume = np.asarray(row_volume, float)
    out = np.zeros(len(layer_bottom))
    nz = np.flatnonzero(row_volume != 0.0)
    if not len(nz):
        return out, 0.0
    # each HRU's layers in their order, as a padded table (HRU x position) of layer indices, -1 past its last
    srt = np.argsort(layer_hru, kind="stable")
    hs = layer_hru[srt]
    _, first, counts = np.unique(hs, return_index=True, return_counts=True)
    rank = np.arange(len(srt)) - np.repeat(first, counts)
    table = np.full((int(layer_hru.max()) + 1, int(counts.max())), -1)
    table[hs, rank] = srt
    tops = np.empty_like(layer_bottom)
    prev = np.concatenate([[0.0], layer_bottom[srt][:-1]])
    tops[srt] = np.where(rank == 0, 0.0, prev)
    lay = table[np.asarray(amap.obj)[nz]]                 # rows x positions
    ok = lay >= 0
    if not ok.any(axis=1).all():
        raise ValueError("a mapped HRU has no soil layers")
    li = np.where(ok, lay, 0)
    wd = np.asarray(row_water_depth, float)[nz][:, None]
    below = np.where(ok, np.clip(layer_bottom[li] - np.maximum(tops[li], wd), 0.0, None), 0.0)
    total = below.sum(axis=1)
    v = row_volume[nz]
    deep = total <= 0
    share = np.divide(below, total[:, None], out=np.zeros_like(below), where=~deep[:, None])
    np.add.at(out, li[ok & ~deep[:, None]], (v[:, None] * share)[ok & ~deep[:, None]])
    if deep.any():  # the water table below the profile: the HRU's bottom layer
        bottom = np.where(ok, layer_bottom[li], -np.inf)
        np.add.at(out, li[deep, np.argmax(bottom[deep], axis=1)], v[deep])
    return out, float(v[deep].sum())


def to_layers_loop(row_volume: np.ndarray, row_water_depth: np.ndarray, amap: AreaMap, layer_hru: np.ndarray,
                   layer_bottom: np.ndarray) -> tuple[np.ndarray, float]:
    """``to_layers`` one row at a time, as built Nov 8-9, 2026: the reference the vectorized one is tested against."""
    layer_hru = np.asarray(layer_hru)
    layer_bottom = np.asarray(layer_bottom, float)
    order = {h: np.flatnonzero(layer_hru == h) for h in np.unique(layer_hru)}
    tops = np.empty_like(layer_bottom)
    for idx in order.values():
        b = layer_bottom[idx]
        tops[idx] = np.concatenate([[0.0], b[:-1]])
    out = np.zeros(len(layer_bottom))
    at_bottom = 0.0
    for v, wd, h in zip(row_volume, row_water_depth, amap.obj):
        if v == 0.0:
            continue
        idx = order[h]
        s = layer_split(tops[idx], layer_bottom[idx], wd)
        if s.sum() == 0:
            out[idx[np.argmax(layer_bottom[idx])]] += v
            at_bottom += float(v)
            continue
        out[idx] += v * s
    return out, at_bottom


def layer_rates(layer_volume: np.ndarray, layer_hru: np.ndarray, hru_area: np.ndarray, day_s: float = 86400.0):
    """m3 per layer over a day -> m s-1 over each layer's HRU area, as swatplus-bmi takes it."""
    return layer_volume / hru_area[np.asarray(layer_hru)] / day_s


def layer_tops(layer_hru: np.ndarray, layer_bottom: np.ndarray) -> np.ndarray:
    """Each layer's top depth (m below the surface): the bottom of the layer above it in the same HRU, 0 for the
    first. Layers are listed HRU by HRU, top down, as the hly grid has them."""
    layer_hru = np.asarray(layer_hru)
    layer_bottom = np.asarray(layer_bottom, float)
    tops = np.concatenate([[0.0], layer_bottom[:-1]])
    first = np.concatenate([[True], layer_hru[1:] != layer_hru[:-1]])
    tops[first] = 0.0
    return tops


def row_table_height(amap: AreaMap, head: np.ndarray, row_bottom: np.ndarray) -> np.ndarray:
    """Per map row, the water table's height (m) above the profile's bottom under it (``row_bottom``, m): its cell's
    head less it. A dry or inactive cell (no finite head below 1e20) counts as far below."""
    h = np.asarray(head, float)[amap.node]
    return np.where(np.isfinite(h) & (np.abs(h) < 1e20), h - np.asarray(row_bottom, float), -1e6)


def hru_table_height(amap: AreaMap, head: np.ndarray, top: np.ndarray, n_hru: int,
                     row_bottom: np.ndarray | None = None) -> np.ndarray:
    """Per HRU, the water table's height (m) above its profile's bottom, MODFLOW 6's top under ``water_table``: each
    cell's head above its top, weighted by the HRU's ground in it (the map before ``conserving``). With
    ``row_bottom`` (a land surface per map row), each piece's own profile bottom in place of its cell's top. Negative
    where the table is below the profile. A dry or inactive cell (no finite head below 1e20) counts as far below. NaN
    for an HRU the map doesn't place."""
    rel = row_table_height(amap, head, np.asarray(top, float)[amap.node] if row_bottom is None else row_bottom)
    w = np.bincount(amap.obj, weights=amap.area, minlength=n_hru)
    s = np.bincount(amap.obj, weights=rel * amap.area, minlength=n_hru)
    return np.divide(s, w, out=np.full(n_hru, np.nan), where=w > 0)


def held_layers(height: np.ndarray, depth: np.ndarray, layer_hru: np.ndarray, layer_top: np.ndarray,
                layer_bottom: np.ndarray, before: np.ndarray | None = None) -> np.ndarray:
    """Which layers are held (1) under each HRU's water table (Andrew's decision 4, Nov 27, 2026): held once the table
    rises above the layer's middle, released once it falls below the layer's bottom, and as before in between (that
    half-layer gap keeps a table sitting mid-layer from flipping it day to day). With no ``before``, held above the
    middle. A layer is held only when every layer below it in the HRU is, so the held zone always runs up from the
    profile's bottom, as swatplus-bmi requires. ``height``: the table above each HRU's profile bottom (m);
    ``depth``: each HRU's profile depth (m)."""
    layer_hru = np.asarray(layer_hru)
    height = np.nan_to_num(np.asarray(height, float), nan=-1e6)
    table = (np.asarray(depth, float) - height)[layer_hru]  # m below the surface
    mid = 0.5 * (np.asarray(layer_top, float) + np.asarray(layer_bottom, float))
    held = table < mid
    if before is not None:
        keep = (table >= mid) & (table <= layer_bottom)
        held = np.where(keep, np.asarray(before) > 0.5, held)
    # from the bottom up: a layer held only if every layer below it in its HRU is
    out = held.copy()
    for i in range(len(out) - 2, -1, -1):
        if layer_hru[i + 1] == layer_hru[i] and not out[i + 1]:
            out[i] = False
    return out.astype(float)


def top_problems(amap: AreaMap, top: np.ndarray, land: np.ndarray, depth: np.ndarray, hrus: list[str],
                 tolerance: float) -> list[str]:
    """``water_table`` needs MODFLOW 6's top at the profile's bottom (Andrew's decision 3, Nov 27, 2026): per HRU, the
    mean of its cells' tops, weighted by its ground in each, against its land surface (hru.con's ``elev``) less its
    profile depth. The HRUs more than ``tolerance`` (m) off, worst first."""
    n = len(hrus)
    w = np.bincount(amap.obj, weights=amap.area, minlength=n)
    mean_top = np.divide(np.bincount(amap.obj, weights=top[amap.node] * amap.area, minlength=n), w,
                         out=np.full(n, np.nan), where=w > 0)
    off = mean_top - (np.asarray(land, float) - np.asarray(depth, float))
    bad = np.flatnonzero(np.abs(np.nan_to_num(off)) > tolerance)
    bad = bad[np.argsort(-np.abs(off[bad]))]
    return [f"{hrus[i]}: MODFLOW 6's top {mean_top[i]:.2f} m, its land surface less its profile "
            f"{land[i] - depth[i]:.2f} m ({off[i]:+.2f} m)" for i in bad]


def read_land_surface(path, node_of, n_cells: int) -> np.ndarray:
    """Each cell's land surface (m) from a CSV: a ``land_m`` column and the cell as a map table gives it (``node``, or
    ``layer, row, col`` on DIS, or ``layer, icell2d`` on DISV; ``mapping.cell_node``). NaN where not given."""
    import csv

    from ..mapping import cell_node
    out = np.full(n_cells, np.nan)
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            out[cell_node(r, node_of, str(path))] = float(r["land_m"])
    return out


def profile_bottom_cells(amap: AreaMap, top: np.ndarray, land: np.ndarray, depth: np.ndarray, n_cells: int,
                         tolerance: float) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Under ``water_table`` with each cell's land surface given: the profile's bottom per cell (its land surface less
    the profile depths of the HRUs over it, by ground share). A cell whose top is that bottom (within ``tolerance``,
    m) is a soil-zone cell; one whose top is its land surface (a stream's or lake's cell, which keeps the DEM top) has
    its drain and table a profile below its top. Returns the bottom per cell (NaN off the map), which cells keep the
    land surface as their top, and the cells that are neither, worst first."""
    shares = cell_shares(amap, n_cells)
    d = np.bincount(amap.node, weights=shares * depth[amap.obj], minlength=n_cells)
    bottom = land - d
    mapped = np.bincount(amap.node, minlength=n_cells) > 0
    bottom[~mapped] = np.nan
    to_bottom, to_land = np.abs(top - bottom), np.abs(top - land)
    at_bottom = (to_bottom <= tolerance) & ~(to_land < to_bottom)  # the nearer of the two, within the tolerance
    at_land = (to_land <= tolerance) & (to_land < to_bottom)
    missing = mapped & ~np.isfinite(land)
    bad = np.flatnonzero(mapped & ~missing & ~at_bottom & ~at_land)
    bad = bad[np.argsort(-np.abs(top[bad] - bottom[bad]))]
    msgs = [f"node {i}: no land surface given" for i in np.flatnonzero(missing)]
    msgs += [f"node {i}: top {top[i]:.2f} m, land surface {land[i]:.2f} m, profile's bottom {bottom[i]:.2f} m"
             for i in bad]
    return bottom, mapped & at_land, msgs


def looks_like_profile_bottom(amap: AreaMap, top: np.ndarray, land: np.ndarray, depth: np.ndarray) -> float:
    """The share of the mapped ground whose HRU's mean top is within half its profile depth of its land surface less
    its profile (hru.con's ``elev``), and nearer that than its land surface: a model built for ``water_table``, which
    the ``drain`` and ``gwflow`` rules would drain a second profile down."""
    n = len(land)
    w = np.bincount(amap.obj, weights=amap.area, minlength=n)
    mean_top = np.divide(np.bincount(amap.obj, weights=top[amap.node] * amap.area, minlength=n), w,
                         out=np.full(n, np.nan), where=w > 0)
    off = np.abs(mean_top - (land - depth))
    near = (off < 0.5 * np.asarray(depth)) & (off < np.abs(mean_top - land))
    return float(w[near & (w > 0)].sum() / w.sum()) if w.sum() > 0 else 0.0


def split_back(rows: np.ndarray, amap: AreaMap, hru_volume: np.ndarray, n_cells: int) -> np.ndarray:
    """Per cell (m3): each HRU's volume (``hru_volume``, m3) spread over the map rows its water came from, by each row's
    part of it (``rows``, m3 per map row). An HRU with nothing from its rows spreads it by its ground."""
    obj = np.asarray(amap.obj)
    n_hru = len(hru_volume)
    tot = np.bincount(obj, weights=rows, minlength=n_hru)
    ground = np.bincount(obj, weights=amap.area, minlength=n_hru)
    share = np.where(tot[obj] > 0, np.divide(rows, tot[obj], out=np.zeros(len(rows)), where=tot[obj] > 0),
                     np.divide(amap.area, ground[obj], out=np.zeros(len(rows)), where=ground[obj] > 0))
    return np.bincount(amap.node, weights=np.asarray(hru_volume, float)[obj] * share, minlength=n_cells)


def table_shares(amap: AreaMap, height: np.ndarray, n_cells: int) -> np.ndarray:
    """Per map row, its share of its cell's drain water with a land surface per map row (docs/design.md, The land
    surface per map row): its ground times the table's height in its soil, ``a_r max(z_r, 0)``, by cell, so no piece
    above its own table gets groundwater (Andrew's A). A cell with no piece below its table splits by ground. With
    every piece of a cell at one height, it is ``cell_shares``."""
    w = np.asarray(amap.area, float) * np.clip(np.asarray(height, float), 0.0, None)
    tot = np.bincount(amap.node, weights=w, minlength=n_cells)[amap.node]
    return np.where(tot > 0, np.divide(w, tot, out=np.zeros_like(w), where=tot > 0), cell_shares(amap, n_cells))


def cell_land(amap: AreaMap, row_land: np.ndarray, n_cells: int) -> np.ndarray:
    """Each cell's land surface (m), its pieces' by their ground; NaN where no row is mapped."""
    w = np.bincount(amap.node, weights=amap.area, minlength=n_cells)
    s = np.bincount(amap.node, weights=np.asarray(row_land, float) * amap.area, minlength=n_cells)
    return np.divide(s, w, out=np.full(n_cells, np.nan), where=w > 0)


def held_room(flags: np.ndarray, water: np.ndarray, saturation: np.ndarray, layer_hru: np.ndarray,
              n_hru: int) -> tuple[np.ndarray, np.ndarray]:
    """Per HRU, the room (m: saturation less water, summed) in its held layers, and whether it has any held."""
    held = np.asarray(flags, float) > 0.5
    room = np.clip(np.asarray(saturation, float) - np.asarray(water, float), 0.0, None)
    return (np.bincount(layer_hru, weights=np.where(held, room, 0.0), minlength=n_hru),
            np.bincount(layer_hru, weights=held.astype(float), minlength=n_hru) > 0)


def room_takes(amap: AreaMap, want: np.ndarray, room: np.ndarray,
               has_held: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per map row, what its piece can take of the drain water ``want`` (m3), and whether that is less: its ground
    times its HRU's held room (``held_room``) where the HRU has held layers, else all of it (under (A) an HRU with no
    held layers takes its inflow as set)."""
    cap = np.asarray(room, float)[amap.obj] * np.asarray(amap.area, float)
    short = np.asarray(has_held, bool)[amap.obj] & (want > cap)
    return np.where(short, cap, want), short


def held_overlap(amap: AreaMap, head: np.ndarray, row_bottom: np.ndarray, depth: np.ndarray, sy: np.ndarray,
                 has_held: np.ndarray) -> float:
    """``modflow6_top = "land_surface"``: MODFLOW 6's storage (m3) in the soil band under the pieces whose HRU holds
    layers, the pore space SWAT+'s held layers store too (docs/design.md, Held layers with MODFLOW 6's top at the land
    surface). Per map row, ``Sy x clip(min(z, D), 0) x a``: the cell's specific yield, the piece's table above its
    profile bottom (``row_bottom``) capped at its profile depth (above the land surface MODFLOW 6 stores by specific
    storage alone, outside SWAT+'s soil), and its ground. A dry cell counts 0."""
    obj = np.asarray(amap.obj)
    z = row_table_height(amap, head, row_bottom)
    band = np.clip(np.minimum(z, np.asarray(depth, float)[obj]), 0.0, None)
    w = np.where(np.asarray(has_held, bool)[obj], np.asarray(sy, float)[amap.node] * np.asarray(amap.area, float), 0.0)
    return float(np.sum(w * band))


def is_per_row(path) -> bool:
    """Whether a ``land_surface`` file gives each map row's land surface (an ``object`` column, as the recharge map
    has) rather than each cell's."""
    import csv
    with open(path, newline="") as f:
        return "object" in (next(csv.reader(f), None) or [])


def read_row_land(path, amap: AreaMap, node_of) -> np.ndarray:
    """Each map row's land surface (m) from a CSV with the recharge map's rows in its order: ``object``, the cell as
    the map gives it, ``land_m``. Every row's object and cell must be the map's row's, and every row needs a land_m.
    The recharge map's own table, with a ``land_m`` column, is such a file."""
    import csv

    from ..mapping import cell_node
    objects, out, nodes = list(amap.objects), [], {}
    n = len(amap.obj)
    with open(path, newline="") as f:
        for i, r in enumerate(csv.DictReader(f)):
            if i >= n:
                raise ValueError(f"{path}: more rows than the recharge map's {n}")
            cell = tuple(r.get(k) for k in ("node", "layer", "row", "col", "icell2d", "model"))
            node = nodes.get(cell)
            if node is None:
                node = nodes[cell] = cell_node(r, node_of, str(path))
            if r.get("object") != objects[amap.obj[i]] or node != amap.node[i]:
                raise ValueError(f"{path}: row {i + 1} ({r.get('object')}, node {node}) isn't the recharge map's "
                                 f"({objects[amap.obj[i]]}, node {amap.node[i]}): the rows must be the map's, in "
                                 "its order")
            v = (r.get("land_m") or "").strip()
            if not v:
                raise ValueError(f"{path}: row {i + 1} has no land_m")
            out.append(float(v))
    if len(out) != n:
        raise ValueError(f"{path}: {len(out)} rows, the recharge map has {n}")
    return np.array(out)


# ---------- a drain per HRU piece (drains = "piece"; docs/design.md, A soil drain per HRU piece) ----------

class PieceDrains:
    """The soil drains of ``drains = "piece"``: one per profile bottom in a cell, the pieces of a cell at exactly
    one bottom sharing it (on a study, about one per piece). Drains are numbered in the map's order, each where its
    first piece is. Per map row: ``drain`` (its drain), ``frac`` (its part of its drain's water: its ground over the
    drain's, or its ``cell_shares`` for a drain that is its whole cell), ``bottom`` (its profile bottom, ``L_r -
    D_h``). Per drain: ``first`` (its first row), ``cell`` (its node), ``share`` (``S_g``, its pieces' shares of the
    cell's HRU ground), ``whole`` (the cell's only drain) and ``elevation`` (``B_r``, or for a whole cell whose
    pieces share one land surface the ``drain`` rule's form, ``L - sum(s_r D_h)``, so its floats are that rule's;
    unclipped)."""

    def __init__(self, node: np.ndarray, obj: np.ndarray, area: np.ndarray, land: np.ndarray, depth: np.ndarray,
                 n_cells: int):
        node, obj = np.asarray(node, int), np.asarray(obj, int)
        area, land, depth = np.asarray(area, float), np.asarray(land, float), np.asarray(depth, float)
        n = len(node)
        shares = cell_shares(AreaMap([], obj, node, area), n_cells)
        self.bottom = land - depth[obj]
        o = np.lexsort((self.bottom, node))
        ns, bs = node[o], self.bottom[o]
        new = np.concatenate([[True], (ns[1:] != ns[:-1]) | (bs[1:] != bs[:-1])]) if n else np.zeros(0, bool)
        gid = np.empty(n, int)
        gid[o] = np.cumsum(new) - 1
        k = int(new.sum())
        first = np.full(k, n)
        np.minimum.at(first, gid, np.arange(n))
        order = np.argsort(first, kind="stable")
        rank = np.empty(k, int)
        rank[order] = np.arange(k)
        self.drain = rank[gid]
        self.first = first[order]
        self.cell = node[self.first]
        self.share = np.bincount(self.drain, weights=shares, minlength=k)
        self.whole = np.bincount(self.cell, minlength=n_cells)[self.cell] == 1
        # a whole cell whose pieces share one land surface too (so one profile depth): the drain rule's form, its
        # floats; any other drain at its pieces' bottom
        lo, hi = np.full(n_cells, np.inf), np.full(n_cells, -np.inf)
        np.minimum.at(lo, node, land)
        np.maximum.at(hi, node, land)
        rule = self.whole & (lo[self.cell] == hi[self.cell])
        d = np.bincount(node, weights=shares * depth[obj], minlength=n_cells)  # drain_elevation's sum
        self.elevation = np.where(rule, land[self.first] - d[self.cell], self.bottom[self.first])
        self.frac = np.where(self.whole[self.drain], shares,
                             np.divide(shares, self.share[self.drain], out=np.zeros(n),
                                       where=self.share[self.drain] > 0))

    def __len__(self):
        return len(self.first)


def hru_profile_depths(sw, objects: list[str]) -> np.ndarray:
    """Each object's (HRU's) profile depth (m), from swatplus-bmi's layers, as the link takes it."""
    index = {h: i for i, h in enumerate(objects)}
    layer_hru = np.array([index[n.split(":")[0]] for n in sw.names(INFLOW)])
    return profile_depth(layer_hru, sw.get(BOTTOM).astype(float), len(objects))


def write_piece_package(ws, model: str, package: str, cells: list[tuple[int, ...]], drains: PieceDrains) -> str:
    """The run's copy of the soil package rewritten for ``drains = "piece"``: in every period block, one entry per
    drain in its order, each a copy of its cell's line (0-based ``cells`` per map row, in the grid's form) with the
    conductance ``C_c x S_g`` (a whole-cell drain's line as it is), and MAXBOUND the number of drains. Each period
    must list every mapped cell once and no other; text through OPEN/CLOSE is written in place; a binary file and a
    conductance that isn't a number (a time series) are refused. Returns the start-up's note."""
    from pathlib import Path

    from .existing import _model_nam
    from .mover import _blocks
    ws = Path(ws)
    where = f'[groundwater_to_soil] drains = "piece": the {package} package'
    nam, _, grid = _model_nam(ws, model)
    f = None
    for name, _, lines in _blocks(nam, ws):
        if name == "PACKAGES":
            for words in lines:
                pname = words[2].lower() if len(words) > 2 else Path(words[1].strip("'\"")).name.lower()
                if pname == package.lower():
                    if words[0].upper() != "DRN6":
                        raise ValueError(f"{where} is a {words[0].upper()}, not a drain (DRN6)")
                    f = ws / words[1].strip("'\"")
    if f is None:
        raise ValueError(f"{where} isn't in model {model}'s name file")
    k = {"dis": 3, "disv": 2, "disu": 1}[grid]
    if any(len(c) != k for c in cells):
        raise ValueError(f"{where}: the map's cells aren't in the {grid.upper()} form")
    cell_of = [tuple(int(i) + 1 for i in cells[r]) for r in drains.first]  # 1-based, as the file has them
    mapped = set(cell_of)
    n = len(drains)

    def words_of(line):
        return line.split("#", 1)[0].split("!", 1)[0].split()

    def entries(lines):
        seen = {}
        for line in lines:
            w = words_of(line)
            if not w:
                continue
            if w[0].upper() == "OPEN/CLOSE":
                if any(x.upper() == "(BINARY)" for x in w):
                    raise ValueError(f"{where} reads a binary period file ({w[1]}); write it as text")
                seen.update(entries((ws / w[1].strip("'\"")).read_text().splitlines()))
                continue
            try:
                cell = tuple(int(x) for x in w[:k])
            except ValueError:
                raise ValueError(f"{where}: an entry {' '.join(w)!r} isn't a {grid.upper()} cell") from None
            if cell not in mapped:
                raise ValueError(f"{where} has an entry at {list(cell)} (1-based), a cell the map doesn't have")
            if cell in seen:
                raise ValueError(f"{where} has two entries at {list(cell)} (1-based); give it one per mapped cell")
            rest = w[k:]
            if len(rest) < 2:
                raise ValueError(f"{where}: the entry {' '.join(w)!r} has no elevation and conductance")
            try:
                float(rest[1])
            except ValueError:
                raise ValueError(f"{where}: the conductance at {list(cell)} is {rest[1]!r}, not a number (a time "
                                 "series is not built with drains per piece)") from None
            seen[cell] = rest
        return seen

    out, block, period = [], None, []
    for line in f.read_text().splitlines():
        w = [x.upper() for x in words_of(line)]
        if w[:1] == ["BEGIN"] and len(w) > 1:
            block = w[1]
            if block == "PERIOD":
                period = []
            out.append(line)
        elif w[:1] == ["END"]:
            if block == "PERIOD":
                seen = entries(period)
                missing = mapped - set(seen)
                if missing:
                    raise ValueError(f"{where} has no entry at {len(missing)} mapped cells (e.g. {sorted(missing)[0]}, "
                                     "1-based) in a period; give every mapped cell one")
                for g in range(n):
                    rest = seen[cell_of[g]]
                    cond = rest[1] if drains.whole[g] else repr(float(rest[1]) * float(drains.share[g]))
                    out.append("  " + " ".join(str(i) for i in cell_of[g]) + "  " + "  ".join([rest[0], cond,
                                                                                               *rest[2:]]))
            block = None
            out.append(line)
        elif block == "PERIOD":
            period.append(line)
        elif block == "DIMENSIONS" and w[:1] == ["MAXBOUND"]:
            out.append(f"  MAXBOUND  {n}")
        else:
            out.append(line)
    f.write_text("\n".join(out) + "\n")
    return (f"{package}: one drain per HRU piece's profile bottom (drains = \"piece\"), {n:,} drains in place of "
            f"{len(mapped):,} cells' entries, written into the run's copy")


# ---------- the link ----------

INFLOW = "soil_layer_water__groundwater_inflow_volume_flux"  # per HRU soil layer, m s-1, set for the next day (0.7.0)
HRU_INFLOW = "soil_water__groundwater_inflow_volume_flux"  # per HRU, m s-1, gwsoilq
BOTTOM = "soil_layer_bottom__depth"                   # m below the surface
WATER = "soil_layer_water__depth"                     # m above the wilting point (st)
SATURATION = "soil_layer_water__saturated_depth"      # m above the wilting point (ul)
# water_table (docs/design.md, A water-table link; swatplus-bmi's hooks)
FLAG = "soil_layer__sat-zone_flag"                    # per HRU soil layer, 1 held below the water table, a state
NOT_TAKEN = "soil_water__rejected_groundwater_inflow_volume_flux"  # per HRU, m s-1: what no layer could take at Hook 1
SATURATION_EXCESS = "land_surface_water__saturation-excess_runoff_volume_flux"  # per HRU, m s-1, part of its runoff
RULES = ("drain", "gwflow", "water_table")
# water_table's MODFLOW 6 top: the profile's bottom (decision 3, as built) or the land surface, the drain rule's layout
# (docs/design.md, Held layers with MODFLOW 6's top at the land surface)
MODFLOW6_TOPS = ("profile_bottom", "land_surface")
CAPS = ("none", "room")
# the soil drains: one per cell at its share-weighted profile bottom (as built), or one per HRU piece's own profile
# bottom (docs/design.md, A soil drain per HRU piece)
DRAINS = ("cell", "piece")
HELD_LATERAL = ("none", "swatplus")
# held_lateral is swatplus-bmi's own option, given to SWAT+ at its start ("none" or "swat"), not a variable
SWATPLUS_BMI_HELD_LATERAL = {"none": "none", "swatplus": "swat"}


def takes_start_file() -> bool:
    """Whether the installed swatplus-bmi takes a TOML start file in place of the project folder (0.17.0, with the
    held soil layers)."""
    import re

    import swatplus_bmi
    m = re.match(r"(\d+)\.(\d+)", getattr(swatplus_bmi, "__version__", "0.0"))
    return m is not None and (int(m.group(1)), int(m.group(2))) >= (0, 17)


DAY = 86400.0


class GroundwaterToSoil:
    """MODFLOW 6's water up into SWAT+'s HRU soil layers, through one MODFLOW 6 package with an entry on every mapped
    cell (``[groundwater_to_soil]``; docs/design.md, Groundwater up into the soil).

    Each day, once MODFLOW 6 has prepared it (``before_solve``), the package is set for the day: ``rule = "drain"``,
    a drain (DRN) whose elevation is the bottom of the soil profile under the cell, MODFLOW 6 computing the outflow
    inside its solve at the conductance in its input [A]; ``rule = "gwflow"``, SWAT+ gwflow's rule, a well (WEL)
    taking specific yield x the water table's height above the profile's bottom x each HRU's ground in the cell, at
    the day's starting heads. With ``cap = "room"`` no cell gives more than the room left (saturation less water, as
    SWAT+ had it at the end of its day) in the layers of its HRUs below its water table, at the day's starting heads:
    the drain's elevation is raised so its outflow at those heads fits (a head that rises during the day takes a
    little more, which SWAT+ sends to the surface), or the well's rate is cut. The drain isn't moved within the solve:
    moving its elevations between outer iterations stopped MODFLOW 6 converging, and aborted it on some runs. With
    ``rule = "water_table"`` the drain is never raised: ``cap = "room"`` cuts its conductance for the day to the room
    in the held layers over the cell, 0 where they are full (``_limit``). After the solve
    (``after_solve``), what left each cell is split among the HRUs over it by their ground and among each HRU's
    layers below the water table, and set in SWAT+ the next day (``before_swat``). What SWAT+ reports went in
    (``received``) is what was due."""

    def __init__(self, sw, amap: AreaMap, hru_area: np.ndarray, rule: str, cap: str, package: str,
                 due: np.ndarray | None = None, held_lateral: str = "none", land: np.ndarray | None = None,
                 top_tolerance: float = 1.0, saved: dict | None = None, n_cells: int | None = None,
                 land_cells: np.ndarray | None = None, ponded: np.ndarray | None = None,
                 land_rows: np.ndarray | None = None, modflow6_top: str = "profile_bottom", drains: str = "cell",
                 saved_pieces: dict | None = None):
        """SWAT+'s side, before either model steps; ``attach`` adds MODFLOW 6's once its package has its entries
        (after the first ``prepare_day``). ``amap``: each HRU's ground in each cell, before ``conserving``.
        ``due``: what a saved run had due for SWAT+'s next day. ``water_table`` only: ``held_lateral``, ``land`` (each
        HRU's land surface, m, hru.con's ``elev``) and ``top_tolerance`` (m) for the start-up check of MODFLOW 6's top,
        ``saved`` (a saved run's flags and the rows its due came from) and ``n_cells`` (MODFLOW 6's nodes).
        ``land_cells``: each cell's land surface (m), ``water_table``'s check cell by cell in place of hru.con's.
        ``land_rows``: each map row's land surface (m, a ``land_surface`` file per row): each piece's own profile bottom
        and table, and each cell's drain at its pieces' mean profile bottom. The check of MODFLOW 6's top is against
        ``land_cells`` when given (``cell_land_surface``: the whole cell's, where a cell is only partly under HRU
        ground), else against the pieces' mean.
        ``ponded``: per HRU, whether it is a paddy or wetland (``swatplus.ponded_hrus``), whose saturation excess
        SWAT+ puts into its ponded water, not its runoff.
        ``modflow6_top`` (``water_table``): ``"profile_bottom"`` (as built) or ``"land_surface"``: MODFLOW 6's top
        at the land surface, the drain at the profile's bottom by share inside layer 1 and its water split as the
        ``drain`` rule's, the layers below the table held as built, and the soil band's overlap reported
        (``overlap``).
        ``drains = "piece"`` (``drain``, or ``water_table`` with ``modflow6_top = "land_surface"``; docs/design.md, A
        soil drain per HRU piece): a drain per profile bottom in each cell, each piece's at its own land surface
        (``land_rows``, required) less its HRU's profile, the package as ``write_piece_package`` writes it into the
        run's copy; each drain's water to its own pieces. ``saved_pieces``: a saved run's per-row totals."""
        if rule not in RULES:
            raise ValueError(f"[groundwater_to_soil] rule must be one of {RULES}")
        if cap not in CAPS:
            raise ValueError(f"[groundwater_to_soil] cap must be one of {CAPS}")
        if not sw.has(INFLOW):
            raise ValueError(f"[groundwater_to_soil] needs swatplus-bmi's {INFLOW} (0.7.0)")
        if modflow6_top not in MODFLOW6_TOPS:
            raise ValueError(f"[groundwater_to_soil] modflow6_top must be one of {MODFLOW6_TOPS}")
        if modflow6_top != "profile_bottom" and rule != "water_table":
            raise ValueError("[groundwater_to_soil] modflow6_top is water_table's")
        self.land_top = modflow6_top == "land_surface"
        if drains not in DRAINS:
            raise ValueError(f"[groundwater_to_soil] drains must be one of {DRAINS}")
        self.drains = drains
        self.pieces = drains == "piece"
        if self.pieces:
            if rule == "gwflow" or (rule == "water_table" and not self.land_top):
                raise ValueError('[groundwater_to_soil] drains = "piece" is the drain rule\'s, and water_table\'s with '
                                 'modflow6_top = "land_surface"')
            if rule == "drain" and cap == "room":
                raise ValueError('[groundwater_to_soil] drains = "piece" with rule = "drain" takes cap = "none": the '
                                 "raised drain per piece isn't built")
            if land_rows is None or land_cells is not None:
                raise ValueError('[groundwater_to_soil] drains = "piece" needs a land_surface file per map row (an '
                                 "object column), and no other land surface")
        if saved is not None and saved.get("drains", "cell") != drains:
            raise ValueError(f'[groundwater_to_soil] the saved run had drains = "{saved.get("drains", "cell")}", this '
                             f'config "{drains}": its due water was split by another rule')
        if self.land_top and not self.pieces and (land_rows is not None or land_cells is not None):
            raise ValueError('[groundwater_to_soil] modflow6_top = "land_surface" takes no land surface file: MODFLOW '
                             "6's top is the land surface")
        if rule == "water_table":
            # cap "room": the drain's conductance cut to the held layers' room each day; "none": every day's excess
            # returned as recharge (docs/design.md, Drain water with nowhere to go)
            if held_lateral not in HELD_LATERAL:
                raise ValueError(f"[groundwater_to_soil] held_lateral must be one of {HELD_LATERAL}")
            missing = [v for v in (FLAG, NOT_TAKEN, SATURATION_EXCESS) if not sw.has(v)]
            if missing:
                raise ValueError(f'[groundwater_to_soil] rule = "water_table" needs swatplus-bmi\'s held soil layers '
                                 f"({', '.join(missing)}): a newer swatplus-bmi")
        self.sw, self.map, self.rule, self.cap, self.package = sw, amap, rule, cap, package
        self.modflow6_top = modflow6_top
        self.overlap = 0.0  # modflow6_top = "land_surface": the soil band's storage in both models today, m3
        self.mf6 = None
        self.hru_area = np.asarray(hru_area, float)
        hrus = list(amap.objects)
        index = {h: i for i, h in enumerate(hrus)}
        names = sw.names(INFLOW)
        self.layer_hru = np.array([index[n.split(":")[0]] for n in names])
        self.bottom = sw.get(BOTTOM).astype(float)
        self.depth = profile_depth(self.layer_hru, self.bottom, len(hrus))
        self.due = np.zeros(len(names)) if due is None else np.asarray(due, float)  # m s-1 per layer, SWAT+'s next day
        self.raised = 0
        self.held_lateral, self.land, self.top_tolerance = held_lateral, land, top_tolerance
        self.land_cells = None if land_cells is None else np.asarray(land_cells, float)
        self.land_rows = None if land_rows is None else np.asarray(land_rows, float)
        if self.land_rows is not None and rule != "water_table" and not self.pieces:
            raise ValueError("[groundwater_to_soil] a land surface per map row is water_table's")
        self.land_source = ("rows and cells" if self.land_rows is not None and self.land_cells is not None else
                            "rows" if self.land_rows is not None else "cells" if self.land_cells is not None else
                            "hru")
        self.row_bottom = None  # each piece's profile bottom (m), with land_rows
        self.ponded = np.zeros(len(hrus), bool) if ponded is None else np.asarray(ponded, bool)
        self.notes = []  # what attach found worth saying (a warning, or the cells keeping the land surface)
        self.n_cells = int(np.max(amap.node)) + 1 if n_cells is None else int(n_cells)
        self.not_taken = 0.0
        self.limited = self.closed = 0  # water_table with cap "room": the cells whose drain was cut, and cut to 0
        self.takes = None  # per map row, what its piece could take of the day's drain water (m3), where it was less
        self.cond_base = self.cond_set = None  # the drain's conductance from the input, and as set for the day
        if self.pieces:  # per map row, the run's totals for the report (outputs/gw_soil_pieces.csv)
            n_rows = len(amap.obj)
            sp = saved_pieces or {}
            self.piece_sent = np.asarray(sp.get("sent", np.zeros(n_rows)), float).copy()
            self.piece_days = np.asarray(sp.get("days", np.zeros(n_rows)), float).copy()
            self.piece_month = np.asarray(sp.get("month", np.zeros((12, n_rows))), float).copy()
            if self.piece_sent.shape != (n_rows,) or self.piece_month.shape != (12, n_rows):
                raise ValueError("[groundwater_to_soil] the saved run's pieces aren't this map's rows")
        if rule == "water_table":
            self.hrus = hrus
            self.top_depth = layer_tops(self.layer_hru, self.bottom)
            saved = saved or {}
            was = saved.get("modflow6_top", "profile_bottom")
            if saved and was != modflow6_top:
                raise ValueError(f'[groundwater_to_soil] the saved run had modflow6_top = "{was}", this config '
                                 f'"{modflow6_top}": its held layers were set against another profile bottom')
            self.flags = None if saved.get("flags") is None else np.asarray(saved["flags"], float)
            self.rows = None if saved.get("rows") is None else np.asarray(saved["rows"], float)
            self.returned = None  # per cell, m3: what SWAT+ didn't take today, recharge in today's solve

    def attach(self, mf6):
        n = mf6.nodes
        self.mf6 = mf6
        self.shares = cell_shares(self.map, n)
        self.top = mf6.node_values("TOP", "DIS")
        nodes = mf6.package_nodes(self.package)
        mapped = np.unique(self.map.node)
        if self.pieces:  # one entry per drain, as write_piece_package wrote the run's copy
            self.drain_set = PieceDrains(self.map.node, self.map.obj, self.map.area, self.land_rows, self.depth, n)
            if len(nodes) != len(self.drain_set) or not np.array_equal(nodes, self.drain_set.cell):
                raise ValueError(f'MODFLOW 6\'s {self.package} package must have one entry per drain of drains = '
                                 f'"piece", in the map\'s order, as Basin Ledger writes it into the run\'s copy '
                                 f"({len(nodes)} entries, {len(self.drain_set)} drains)")
            self.nodes = nodes
            self._attach_pieces(mf6)
            return
        if sorted(nodes.tolist()) != mapped.tolist():
            raise ValueError(f"MODFLOW 6's {self.package} package must have one entry on each mapped cell and no "
                             f"other ({len(nodes)} entries, {len(mapped)} mapped cells)")
        self.nodes = nodes
        if self.rule == "water_table" and self.land_top:
            # MODFLOW 6's top is the land surface: the drain rule's drain, at the profile's bottom by share; each
            # piece's table above its own HRU's profile bottom (docs/design.md, Held layers with MODFLOW 6's top at
            # the land surface). The top isn't checked against the profile's bottom; the drain rule's warning instead
            self.elev0 = drain_elevation(self.map, self.top, self.depth, n)[nodes]
            self.piece_bottom = self.top[self.map.node] - self.depth[self.map.obj]
            self.sy = mf6.node_values("SY", "STO")
            if self.rows is None:
                self.rows = np.zeros(len(self.map.obj))
            self._warn_profile_bottom()
        elif self.rule == "water_table":  # MODFLOW 6's top is the profile's bottom: the drain sits at the top
            need = (f'[groundwater_to_soil] rule = "water_table" needs MODFLOW 6\'s top at the soil profile\'s '
                    f"bottom (its land surface less its profile depth, within top_tolerance = {self.top_tolerance} m)")
            self.bottom_elev = self.top.copy()  # the profile's bottom per cell: the drain's elevation, the table's zero
            pieces = None
            if self.land_rows is not None:  # each piece's own; the cells' land surface their pieces' unless given
                self.row_bottom = self.land_rows - self.depth[self.map.obj]
                pieces = cell_land(self.map, self.land_rows, n)
                if self.land_cells is None:
                    self.land_cells = pieces
            if self.land_cells is not None:  # cell by cell; a stream's or lake's cell may keep its land surface
                self.bottom_elev, kept, bad = profile_bottom_cells(self.map, self.top, self.land_cells, self.depth,
                                                                   n, self.top_tolerance)
                if bad:
                    raise ValueError(f"{need}, or at its land surface (a stream's or lake's cell); {len(bad)} cells "
                                     "are neither: " + "; ".join(bad[:5]))
                if kept.any():
                    self.notes.append(f"{int(kept.sum())} cells keep the land surface as MODFLOW 6's top (streams' "
                                      "and lakes' cells): their drain and water table are a profile below the top, "
                                      "and their soil zone is in both models")
                if pieces is not None:  # the drain at the pieces' mean profile bottom, where their tables start
                    d = np.bincount(self.map.node, weights=self.shares * self.depth[self.map.obj], minlength=n)
                    at_pieces = pieces - d
                    off = np.abs(at_pieces - self.bottom_elev) > self.top_tolerance
                    if off.any():
                        worst = float(np.nanmax(np.abs(at_pieces - self.bottom_elev)[off]))
                        self.notes.append(
                            f"{int(off.sum())} cells' HRU pieces lie off the cell's land surface by more than "
                            f"top_tolerance (cells partly under HRU ground, up to {worst:.1f} m): their drain is at "
                            "their pieces' mean profile bottom, not their top")
                    self.bottom_elev = np.where(np.isfinite(at_pieces), at_pieces, self.bottom_elev)
            elif self.land is not None:  # HRU by HRU, from hru.con's elev
                bad = top_problems(self.map, self.top, self.land, self.depth, self.hrus, self.top_tolerance)
                if bad:
                    raise ValueError(f"{need}; {len(bad)} HRUs are not: " + "; ".join(bad[:5]))
            self.elev0 = self.bottom_elev[nodes].copy()
            if self.rows is None:
                self.rows = np.zeros(len(self.map.obj))
        else:
            self.elev0 = drain_elevation(self.map, self.top, self.depth, n)[nodes]
            self._warn_profile_bottom()
        if self.rule == "gwflow":
            self.sy = mf6.node_values("SY", "STO")
        self.planned = np.zeros(len(nodes))

    def _attach_pieces(self, mf6):
        """``drains = "piece"``: each drain's elevation, clipped to its cell's bottom (layer 1's BOT) where the
        profile's bottom is below it; each piece's own profile bottom for its table (unclipped)."""
        ds, n = self.drain_set, mf6.nodes
        bot = mf6.node_values("BOT", "DIS")[ds.cell]
        self.elev0 = np.maximum(ds.elevation, bot)
        self.clipped = ds.elevation < bot
        if self.clipped.any():
            self.notes.append(f"{int(self.clipped.sum()):,} of {len(ds):,} drains have their profile bottom below "
                              f"their cell's bottom (layer 1's), by up to "
                              f"{float(np.max(bot[self.clipped] - ds.elevation[self.clipped])):.2f} m: each drain at "
                              "its cell's bottom (gw_soil_pieces.csv's clipped)")
        land = cell_land(self.map, self.land_rows, n)
        off = np.abs(land - self.top) > 1.0
        if off.any():
            i = int(np.nanargmax(np.where(off, np.abs(land - self.top), -1.0)))
            self.notes.append(f"{int(off.sum()):,} cells' pieces' mean land surface is more than 1 m off MODFLOW 6's "
                              f"top (up to {land[i] - self.top[i]:+.2f} m, node {i}): the land surface file is for "
                              "this grid, in metres?")
        self.piece_bottom = ds.bottom  # each piece's own, for its table (water_table)
        if self.rule == "water_table":
            self.sy = mf6.node_values("SY", "STO")
            if self.rows is None:
                self.rows = np.zeros(len(self.map.obj))
        self._warn_profile_bottom()
        self.planned = np.zeros(len(ds))

    def _warn_profile_bottom(self):
        """The rules that take MODFLOW 6's top as the land surface: a note when it looks like the profile's bottom."""
        if self.land is not None:
            share = looks_like_profile_bottom(self.map, self.top, self.land, self.depth)
            if share > 0.5:
                what = ('modflow6_top = "land_surface"' if self.land_top else f'rule = "{self.rule}"')
                self.notes.append(
                    f"MODFLOW 6's top looks like the soil profile's bottom under {share:.0%} of the mapped "
                    f"ground (hru.con's elev less the profile), a model built for rule = \"water_table\": "
                    f'{what} puts its soil link a profile below the top, a second profile down')

    # -- SWAT+'s side --
    def due_volume(self) -> float:
        return float(np.sum(self.due * DAY * self.hru_area[self.layer_hru]))

    def before_swat(self) -> float:
        """Set what's due in SWAT+'s layers for its coming day; returns its volume, m3. With ``water_table``, the
        held layers too (from yesterday's heads)."""
        if self.rule == "water_table":
            if self.flags is not None:
                self.sw.set(FLAG, self.flags)
        self.sw.set(INFLOW, self.due)
        return self.due_volume()

    def held_count(self) -> int:
        """The layers held for SWAT+'s coming day."""
        return 0 if getattr(self, "flags", None) is None else int(np.sum(self.flags > 0.5))

    def received(self) -> float:
        """What SWAT+ reports went into its layers on the day just done, m3. With ``water_table``, what no layer could
        take (``not_taken``) is spread back over the cells it came from, for today's recharge (``returned``)."""
        got = float(np.sum(self.sw.get(INFLOW) * DAY * self.hru_area[self.layer_hru]))
        if self.rule == "water_table":
            nt = np.clip(self.sw.get(NOT_TAKEN).astype(float), 0.0, None) * DAY * self.hru_area
            self.not_taken = float(nt.sum())
            rows = self.rows if self.rows is not None else np.zeros(len(self.map.obj))
            self.returned = split_back(rows, self.map, nt, self.n_cells) if self.not_taken > 0 else None
        return got

    def saturation_excess(self) -> tuple[float, float]:
        """What SWAT+'s full profiles spilled at the surface on the day just done (``swr_satexcess``), m3: on most
        HRUs a part of its surface runoff, not on top of it; on a paddy or wetland, into its ponded water. Returns
        the two."""
        v = self.sw.get(SATURATION_EXCESS).astype(float) * DAY * self.hru_area
        return float(v[~self.ponded].sum()), float(v[self.ponded].sum())

    def state(self) -> dict:
        """What a restart needs beyond ``due``: the held layers, and the rows the due came from."""
        if self.rule != "water_table":
            return {"drains": "piece"} if self.pieces else {}
        out = {"flags": None if self.flags is None else self.flags.tolist(),
               "rows": None if self.rows is None else np.asarray(self.rows).tolist()}
        if self.land_top:  # a restart's config must say the same (the flags' bottom)
            out["modflow6_top"] = self.modflow6_top
        if self.pieces:
            out["drains"] = "piece"
        return out

    # -- MODFLOW 6's side --
    def _room_rows(self, head: np.ndarray) -> np.ndarray:
        """Per map row, the room (m3) in its HRU's layers below the cell's water table, at SWAT+'s end of day."""
        room = np.clip(self.sw.get(SATURATION) - self.sw.get(WATER), 0.0, None)
        wd = self.top - head
        out = np.zeros(len(self.map.obj))
        for r, (h, node) in enumerate(zip(self.map.obj, self.map.node)):
            idx = np.flatnonzero(self.layer_hru == h)
            tops = np.concatenate([[0.0], self.bottom[idx][:-1]])
            below = np.clip(self.bottom[idx] - np.maximum(tops, wd[node]), 0.0, None)
            thick = self.bottom[idx] - tops
            out[r] = self.map.area[r] * float(np.sum(room[idx] * np.divide(below, thick, out=np.zeros_like(below),
                                                                              where=thick > 0)))
        return out

    def _cell_cap(self, head: np.ndarray) -> np.ndarray:
        return np.bincount(self.map.node, weights=self._room_rows(head), minlength=self.mf6.nodes)[self.nodes]

    def before_solve(self):
        """Set the package for the day, after ``prepare_day`` and before the solve."""
        mf = self.mf6
        h0 = mf.head()
        self.h0 = h0
        if self.rule in ("drain", "water_table"):  # water_table: a drain at the top, never raised
            elev = self.elev0.copy()
            self.raised = 0
            if self.cap == "room" and self.rule == "drain":
                # the drain raised so it gives no more than the room at the day's starting heads: q = C (h - elev)
                cond = mf.entry_values("COND", self.package)
                cap = self._cell_cap(h0)
                want = h0[self.nodes] - cap / np.where(cond > 0, cond, np.inf)
                elev = np.maximum(self.elev0, want)
                self.raised = int(np.sum(elev > self.elev0))
            mf.set_entries("ELEV", self.package, elev)
            if self.rule == "water_table" and self.cap == "room":
                self._limit_pieces(h0) if self.pieces else self._limit(h0)
            return
        # gwflow: Sy x the water table's height above each HRU's profile bottom x its ground in the cell
        bottom_elev = self.top[self.map.node] - self.depth[self.map.obj]
        row = self.sy[self.map.node] * np.clip(h0[self.map.node] - bottom_elev, 0.0, None) * self.map.area
        if self.cap == "room":
            row = np.minimum(row, self._room_rows(h0))
        self.row_planned = row
        self.planned = np.bincount(self.map.node, weights=row, minlength=mf.nodes)[self.nodes]
        mf.set_entries("Q", self.package, -self.planned)
        return None

    def _limit(self, h0: np.ndarray):
        """``water_table`` with ``cap = "room"``: each cell's drain conductance for the day cut to what its pieces'
        held layers have room for at SWAT+'s pause, at the day's starting heads (docs/design.md, Drain water with
        nowhere to go): 0 where they are all full, the input's where nothing is short. The conductance is the
        input's, taken again where MODFLOW 6 read a new period's."""
        mf, n = self.mf6, self.mf6.nodes
        now = mf.entry_values("COND", self.package)
        self.cond_base = now if self.cond_set is None else np.where(now != self.cond_set, now, self.cond_base)
        mult = mf.entry_multipliers(self.package)
        q = np.zeros(n)
        q[self.nodes] = self.cond_base * mult * np.clip(h0[self.nodes] - self.elev0, 0.0, None)
        share = (table_shares(self.map, row_table_height(self.map, h0, self.row_bottom), n)
                 if self.row_bottom is not None else self.shares)
        want = q[self.map.node] * share
        n_hru = len(self.depth)
        room, has = ((np.zeros(n_hru), np.zeros(n_hru, bool)) if self.flags is None else
                     held_room(self.flags, self.sw.get(WATER), self.sw.get(SATURATION), self.layer_hru, n_hru))
        take, short = room_takes(self.map, want, room, has)
        cut = np.bincount(self.map.node, weights=short.astype(float), minlength=n)[self.nodes] > 0
        got = np.bincount(self.map.node, weights=take, minlength=n)[self.nodes]
        qn = q[self.nodes]
        scale = np.where(cut, np.clip(np.divide(got, qn, out=np.zeros_like(qn), where=qn > 0), 0.0, 1.0), 1.0)
        self.limited, self.closed = int(cut.sum()), int((cut & (scale == 0.0)).sum())
        self.takes = take if self.limited else None
        self.cond_set = np.where(cut, self.cond_base * scale, self.cond_base)
        mf.set_entries("COND", self.package, self.cond_set)

    def _limit_pieces(self, h0: np.ndarray):
        """``_limit`` per drain (``drains = "piece"``): each drain's conductance cut to what its pieces' held layers
        have room for, its water at the day's starting heads split among them as it will be."""
        ds, mf = self.drain_set, self.mf6
        now = mf.entry_values("COND", self.package)
        self.cond_base = now if self.cond_set is None else np.where(now != self.cond_set, now, self.cond_base)
        q = self.cond_base * mf.entry_multipliers(self.package) * np.clip(h0[ds.cell] - self.elev0, 0.0, None)
        want = q[ds.drain] * ds.frac
        n_hru = len(self.depth)
        room, has = ((np.zeros(n_hru), np.zeros(n_hru, bool)) if self.flags is None else
                     held_room(self.flags, self.sw.get(WATER), self.sw.get(SATURATION), self.layer_hru, n_hru))
        take, short = room_takes(self.map, want, room, has)
        k = len(ds)
        cut = np.bincount(ds.drain, weights=short.astype(float), minlength=k) > 0
        got = np.bincount(ds.drain, weights=take, minlength=k)
        scale = np.where(cut, np.clip(np.divide(got, q, out=np.zeros_like(q), where=q > 0), 0.0, 1.0), 1.0)
        self.limited, self.closed = int(cut.sum()), int((cut & (scale == 0.0)).sum())
        self.takes = take if self.limited else None
        self.cond_set = np.where(cut, self.cond_base * scale, self.cond_base)
        mf.set_entries("COND", self.package, self.cond_set)

    def _after_solve_pieces(self) -> tuple[float, float]:
        """``after_solve`` with ``drains = "piece"``: each drain's water to its own pieces, into each HRU's layers at
        the piece's own depth to water (its land surface less its cell's head)."""
        ds = self.drain_set
        out = np.clip(-self.mf6.simvals(self.package), 0.0, None)  # m3 per drain, out of the aquifer
        head = self.mf6.head()
        row = out[ds.drain] * ds.frac
        if self.takes is not None:  # a cut drain's water to its pieces by what each could take
            k = len(ds)
            planned = np.bincount(ds.drain, weights=self.takes, minlength=k)[ds.drain]
            use = (self.cond_set != self.cond_base)[ds.drain] & (planned > 0)
            row = np.where(use, out[ds.drain] * np.divide(self.takes, planned, out=np.zeros_like(planned),
                                                          where=planned > 0), row)
        self.rows, self.row_depth = row, self.land_rows - head[self.map.node]
        if self.rule == "water_table":
            self._land_flags(head, row)
        vol, at_bottom = to_layers(row, self.row_depth, self.map, self.layer_hru, self.bottom)
        self.due = layer_rates(vol, self.layer_hru, self.hru_area, DAY)
        return float(out.sum()), at_bottom

    def tally(self, month: int):
        """``drains = "piece"``: the day's water per map row (``rows``, m3) into the run's totals, by calendar month
        (1-12)."""
        r = np.asarray(self.rows, float)
        self.piece_sent += r
        self.piece_days += r > 0
        self.piece_month[month - 1] += r

    def pieces_state(self) -> dict:
        return {"sent": self.piece_sent, "days": self.piece_days, "month": self.piece_month}

    def write_pieces(self, path, node_cell=None):
        """``outputs/gw_soil_pieces.csv``: per map row its drain, land surface, profile bottom, drain elevation as
        set, whether clipped, and the water it got over the run, its days and by calendar month (m3)."""
        ds = self.drain_set
        objects = list(self.map.objects)
        months = ",".join(f"sent_m3_{m:02d}" for m in range(1, 13))
        with open(path, "w") as f:
            f.write(f"object,node,drain,land_m,profile_bottom_m,drain_m,clipped,sent_m3,days_taking,{months}\n")
            for r in range(len(self.map.obj)):
                g = ds.drain[r]
                f.write(f"{objects[self.map.obj[r]]},{int(self.map.node[r])},{int(g)},{self.land_rows[r]:.6g},"
                        f"{ds.bottom[r]:.6g},{self.elev0[g]:.6g},{int(self.clipped[g])},{self.piece_sent[r]:.6g},"
                        f"{int(self.piece_days[r])}," + ",".join(f"{x:.6g}" for x in self.piece_month[:, r]) + "\n")

    def pieces_summary(self, name: str) -> dict:
        ds = self.drain_set
        bot = self.elev0 - ds.elevation
        return {"drains": len(ds), "entries": len(ds), "cells": int(len(np.unique(ds.cell))),
                "pieces": int(len(self.map.obj)), "clipped": int(self.clipped.sum()),
                "clipped_max_m": float(bot[self.clipped].max()) if self.clipped.any() else 0.0,
                "sent_m3": float(self.piece_sent.sum()), "file": name}

    def after_solve(self) -> tuple[float, float]:
        """What left the cells on the day just solved (m3), split for SWAT+'s next day; returns it and the part that
        went to bottom layers because the water table was below that HRU's profile."""
        if self.pieces:
            return self._after_solve_pieces()
        out = np.clip(-self.mf6.simvals(self.package), 0.0, None)  # m3 per entry, out of the aquifer
        cell = np.zeros(self.mf6.nodes)
        cell[self.nodes] = out
        if self.rule in ("drain", "water_table"):
            row = cell[self.map.node] * self.shares
            head = self.mf6.head()
        else:  # the well's rate as taken (MODFLOW 6 may reduce it in a drying cell), by each row's plan
            planned = np.zeros(self.mf6.nodes)
            planned[self.nodes] = self.planned
            frac = np.divide(cell, planned, out=np.zeros_like(cell), where=planned > 0)
            row = self.row_planned * frac[self.map.node]
            head = self.h0
        self.rows, self.row_depth = row, (self.top - head)[self.map.node]  # for the mass with this water
        if self.rule == "water_table" and self.row_bottom is not None:
            # each piece's own table: the drain's water to the pieces with soil below it, by how much (design.md,
            # The land surface per map row), and each HRU's table its pieces'
            z = row_table_height(self.map, head, self.row_bottom)
            self.rows = row = cell[self.map.node] * table_shares(self.map, z, self.mf6.nodes)
            self.row_depth = self.depth[self.map.obj] - z
            height = hru_table_height(self.map, head, self.bottom_elev, len(self.depth), self.row_bottom)
            self.flags = held_layers(height, self.depth, self.layer_hru, self.top_depth, self.bottom, self.flags)
        elif self.rule == "water_table" and self.land_top:
            pass  # the flags once the drain's water is placed, which their release counts (_land_flags)
        elif self.rule == "water_table":
            # the top is the profile's bottom: the depth to water below the land surface is the HRU's profile less
            # the head's height above the top; the held layers for tomorrow, from today's end-of-day heads
            self.row_depth = self.depth[self.map.obj] - (head - self.bottom_elev)[self.map.node]
            height = hru_table_height(self.map, head, self.bottom_elev, len(self.depth))
            self.flags = held_layers(height, self.depth, self.layer_hru, self.top_depth, self.bottom, self.flags)
        if self.takes is not None:  # a cut drain's water to its pieces by what each could take
            planned = np.bincount(self.map.node, weights=self.takes, minlength=self.mf6.nodes)[self.map.node]
            cut = np.zeros(self.mf6.nodes, bool)
            cut[self.nodes] = self.cond_set != self.cond_base
            use = cut[self.map.node] & (planned > 0)
            row = np.where(use, cell[self.map.node] * np.divide(self.takes, planned, out=np.zeros_like(planned),
                                                                  where=planned > 0), row)
            self.rows = row
        if self.rule == "water_table" and self.land_top:
            self._land_flags(head, row)
        vol, at_bottom = to_layers(row, self.row_depth, self.map, self.layer_hru, self.bottom)
        self.due = layer_rates(vol, self.layer_hru, self.hru_area, DAY)
        return float(out.sum()), at_bottom

    def _land_flags(self, head: np.ndarray, row: np.ndarray):
        """``modflow6_top = "land_surface"``: the held layers for tomorrow from today's end-of-day heads, each piece's
        table above its own HRU's profile bottom; and the soil band's overlap under the HRUs that hold.

        Holding is decision 4's. A held layer stays held while the table, counting the drain water on its way into
        the held layers, is above its bottom (docs/design.md, The release, with the drain water on its way): the
        soil band is in both models, so the drain's draw to fill a held layer lowers MODFLOW 6's head by up to its
        room over Sy, which would otherwise release it, and its water would return as recharge the next day.
        ``row``: the day's drain water per map row (m3)."""
        n_hru = len(self.depth)
        obj, a = self.map.obj, np.asarray(self.map.area, float)
        ground = np.bincount(obj, weights=a, minlength=n_hru)

        def by_hru(z):  # each HRU's table, its pieces' by ground
            return np.divide(np.bincount(obj, weights=z * a, minlength=n_hru), ground, out=np.full(n_hru, np.nan),
                             where=ground > 0)
        z = row_table_height(self.map, head, self.piece_bottom)
        before = self.flags
        flags = held_layers(by_hru(z), self.depth, self.layer_hru, self.top_depth, self.bottom, before)
        if before is not None and np.any(before > 0.5):
            room, has = held_room(before, self.sw.get(WATER), self.sw.get(SATURATION), self.layer_hru, n_hru)
            on_way = np.where(has[obj], np.minimum(row, room[obj] * a), 0.0)  # what Hook 1 can take tomorrow, m3
            sa = self.sy[self.map.node] * a
            zt = z + np.divide(on_way, sa, out=np.zeros_like(on_way), where=sa > 0)
            kept = held_layers(by_hru(zt), self.depth, self.layer_hru, self.top_depth, self.bottom, before)
            # held as decision 4 has it, or held before and kept by the table with the water on its way: both run up
            # from the bottom, and so does their union
            flags = np.maximum(flags, np.where(before > 0.5, kept, 0.0))
        self.flags = flags
        _, has = held_room(flags, np.zeros(len(flags)), np.zeros(len(flags)), self.layer_hru, n_hru)
        self.overlap = held_overlap(self.map, head, self.piece_bottom, self.depth, self.sy, has)

    def mass_split(self, x: np.ndarray) -> np.ndarray:
        """The mass (kg) the day's water just solved carried out of each cell at its concentration ``x`` (kg m-3 per
        node, the transport model's at the end of the day, as its outflow carries it), split among the HRUs' layers as
        the water was (``to_layers``, at the same depths): kg per layer, for SWAT+'s next day."""
        mass, _ = to_layers(self.rows * x[self.map.node], self.row_depth, self.map, self.layer_hru, self.bottom)
        return mass

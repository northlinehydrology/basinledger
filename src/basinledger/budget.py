"""Groundwater budgets by area, every day, from MODFLOW 6's flows in memory (``[budget] areas``; docs/design.md,
"Groundwater budgets by area").

An area is a set of MODFLOW 6 cells. A study names its areas in one or more CSV files, each in one of two forms:

    area, layer, row, col      cells on a structured grid (DIS); area, layer, icell2d on a vertex grid (DISV); or
                               area, node (reduced, 0-based). Without layer (area, row, col or area, icell2d): every
                               layer of that column of cells
    area, channel              SWAT+ channels (chandeg.con's names) and reservoirs (reservoir.con's): the area is
                               the columns of cells under the HRUs that route to them, each column to the area that
                               holds more than half of the HRU ground the recharge map puts in it

A channel area follows each HRU's water through SWAT+'s routing units (``rout_unit.def``, ``.ele``, ``.con``, or the
HRU's own outputs in ``hru.con``), its surface runoff's channels and reservoirs, with each unit's shares; the HRU's
ground in each column is the recharge map's. A column whose ground has no area holding more than half of it is in no
area. ``gage_increments`` builds the channel areas between gages: the channels and reservoirs upstream of each gage,
less those upstream of the gages above it.

Areas don't overlap: a cell in two areas, or a channel in two, is refused.

Each day, each area's budget, m3 for the day, positive into the area's groundwater (``AreaBudget.day``):

- ``recharge``                     recharge packages (RCH), SWAT+'s and the model's own;
- ``storage_sy``, ``storage_ss``   specific yield's and specific storage's release (STO's STRGSY and STRGSS: positive
                                   is water released from storage into the flow);
- ``rivers``                       river and streamflow-routing packages (RIV, SFR) other than a lake's;
- ``drains``                       drains (DRN) other than the soil's;
- ``soil_drains``                  the soil's package (``[groundwater_to_soil] package``);
- ``lakes``                        lakes: LAK packages and the river package of ``[exchange] lakes``;
- ``wells``                        the model's own wells (WEL, MAW entries no route sets);
- ``users_wells``, ``users_ground`` users' wells (``[[wells]]``) and returns to the ground (``[[ground]]``);
- any other package with flows by its type (``ghb``, ``chd``, ``evt``, ``uzf``, ...);
- ``sides``                        the net flow across the area's horizontal faces, from FLOW-JA-FACE (FLOWJA) at
                                   the faces between a cell in the area and one outside it; ``top_bottom`` the same
                                   across vertical faces, for an area that isn't whole columns;
- ``from:<other>``                 of those, the net flow from each other area (``outside``: cells in no area);
- ``closure``                      the sum of the terms (sides and top_bottom included), which MODFLOW 6's own
                                   cells' residuals make up; ``closure_share`` it over the day's gross flow (the sum
                                   of the terms' sizes, at least 1 m3), held to zero within 1e-6 every day, as the
                                   whole model's is.

A face's two FLOWJA values are equal and opposite, so what one area gets across a shared face the other gives:
``from:b`` of area a is ``-from:a`` of area b, exactly.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np

OUTSIDE = "outside"  # cells in no area, in the from:<other> accounts
TERMS = ("recharge", "storage_sy", "storage_ss", "rivers", "drains", "soil_drains", "lakes", "wells", "users_wells",
         "users_ground")
CLOSURE_ATOL = 1e-6  # the closure's share of the day's gross flow, as the whole model's (groundwater:closure_share)
CELL_FORMS = ({"layer", "row", "col"}, {"layer", "icell2d"}, {"node"}, {"row", "col"}, {"icell2d"})


# ---------- the areas ----------

@dataclass
class Areas:
    names: list[str]       # in the order first named
    node: np.ndarray       # per reduced node: index into names, -1 in no area
    channels: dict[str, list[str]]  # a channel area's channels and reservoirs, as named
    notes: list[str]       # for the start-up: what each area is

    def cells(self, name: str) -> np.ndarray:
        return np.flatnonzero(self.node == self.names.index(name))


def _n(k: int, one: str, many: str | None = None) -> str:
    return f"{k:,} {one if k == 1 else many or one + 's'}"


def _check_name(path, name: str) -> str:
    name = name.strip()
    if not name or ":" in name or name == OUTSIDE:
        raise ValueError(f"{path}: area {name!r}: an area's name is not empty, has no ':' and isn't {OUTSIDE!r}")
    return name


def read_rows(path: Path) -> tuple[str, list[dict]]:
    """A file of areas: its form ("cells" or "channels") and its rows."""
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    head = set(rows[0]) if rows else set()
    if "area" not in head:
        raise ValueError(f"{path}: an areas file has an area column, and channel or cell columns")
    if "channel" in head:
        if head & {"layer", "row", "col", "icell2d", "node"}:
            raise ValueError(f"{path}: a file of areas names channels or cells, not both (one file of each)")
        return "channels", rows
    return "cells", rows


def cell_nodes(path, rows: list[dict], mf6) -> dict[str, list[int]]:
    """A cell file's nodes by area. A row without a layer is its column: every layer's active cell there."""
    out: dict[str, list[int]] = defaultdict(list)
    columns = None
    for r in rows:
        name = _check_name(path, r["area"])
        has = {k for k in ("layer", "row", "col", "icell2d", "node") if (r.get(k) or "").strip()}
        if has not in CELL_FORMS:
            raise ValueError(f"{path}: area {name}: a row gives {sorted(has) or 'no cell'}; give layer, row, col "
                             "(DIS), layer, icell2d (DISV) or node, or row, col or icell2d for a column of cells")
        if "layer" in has or has == {"node"}:
            from .mapping import cell_node
            out[name].append(cell_node(r, mf6.node, f"{path}: area {name}"))
            continue
        if columns is None:
            layer, col = mf6.columns()
            columns = defaultdict(list)
            for n, c in enumerate(col):
                columns[int(c)].append(n)
        try:
            cell = (0, int(r["row"]), int(r["col"])) if "row" in has else (0, int(r["icell2d"]))
            if len(cell) != len(mf6.shape) or any(not 0 <= c < s for c, s in zip(cell[1:], mf6.shape[1:])):
                raise ValueError(f"column {cell[1:]} isn't one of this {mf6.grid.upper()} grid's {mf6.shape}")
        except ValueError as e:
            raise ValueError(f"{path}: area {name}: {e}") from None
        c = int(np.ravel_multi_index(cell, mf6.shape)) % int(np.prod(mf6.shape[1:]))
        if not columns.get(c):
            raise ValueError(f"{path}: area {name}: column {cell[1:]} has no active cell")
        out[name].extend(columns[c])
    return out


def channel_names(path, rows: list[dict]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for r in rows:
        ch = (r.get("channel") or "").strip()
        if not ch:
            raise ValueError(f"{path}: area {r['area']}: a row with no channel")
        out[_check_name(path, r["area"])].append(ch)
    return out


def hru_bodies(routing, hrus: list[str]) -> dict[str, dict[str, float]]:
    """Each HRU's surface runoff by channel or reservoir and share, from SWAT+'s routing (``salt.routing``)."""
    h, b, s = routing.land["sur"]
    out: dict[str, dict[str, float]] = defaultdict(dict)
    for i, j, x in zip(h, b, s):
        d = out[hrus[i]]
        d[routing.bodies[j]] = d.get(routing.bodies[j], 0.0) + float(x)
    return out


def channel_columns(bodies: dict[str, dict[str, float]], areas: dict[str, list[str]], objects: list[str],
                    obj: np.ndarray, column: np.ndarray, area: np.ndarray) -> tuple[dict[str, np.ndarray], int]:
    """The columns of each channel area: each column's share of its mapped ground (the recharge map's rows: the HRU
    ``obj``, the ``column`` of its cell, the ``area`` m2) whose HRUs route to an area's channels and reservoirs, by
    their share of the HRU's water; a column goes to the area holding more than half of it. Returns each area's
    columns and how many columns with mapped ground are in no area."""
    owner = {}
    for a, chs in areas.items():
        for c in chs:
            if c in owner:
                raise ValueError(f"[budget] channel {c} is in areas {owner[c]} and {a}; areas don't overlap")
            owner[c] = a
    names = list(areas)
    k = {a: i for i, a in enumerate(names)}
    share = np.zeros((len(objects), len(names)))  # each HRU's water to each area
    for i, h in enumerate(objects):
        for b, x in bodies.get(h, {}).items():
            if b in owner:
                share[i, k[owner[b]]] += x
    cols, inv = np.unique(column, return_inverse=True)
    total = np.bincount(inv, weights=area, minlength=len(cols))
    out, held = {}, np.zeros(len(cols), bool)
    for a, i in k.items():
        w = np.bincount(inv, weights=area * share[obj, i], minlength=len(cols))
        mine = w > 0.5 * total
        held |= mine
        out[a] = cols[mine]
    return out, int((~held & (total > 0)).sum())


def build_areas(paths: list[Path], mf6, swat: Path | None = None, recharge=None) -> Areas:
    """The areas named in ``paths``. ``mf6``: the coupled model (``Modflow6``); for channel areas, ``swat``: the run's
    SWAT+ project and ``recharge``: the recharge map by HRU (``mapping.AreaMap``, its objects SWAT+'s HRUs)."""
    nodes: dict[str, list[int]] = {}
    channels: dict[str, list[str]] = {}
    for p in paths:
        form, rows = read_rows(p)
        got = cell_nodes(p, rows, mf6) if form == "cells" else channel_names(p, rows)
        for a, v in got.items():
            if a in nodes or a in channels:
                raise ValueError(f"[budget] area {a} is named twice ({p}); an area is in one file")
            (nodes if form == "cells" else channels)[a] = v
    notes = []
    if channels:
        if swat is None or recharge is None:
            raise ValueError("[budget] channel areas need SWAT+ and the recharge map by HRU ([recharge] source = "
                             "\"hru\"): an area's cells are its HRUs' ground")
        from .salt import _con, routing
        chans = [r["name"] for r in _con(swat / "chandeg.con")]
        res = [r["name"] for r in _con(swat / "reservoir.con")] if (swat / "reservoir.con").exists() else []
        hrus = [r["name"] for r in _con(swat / "hru.con")]
        known = set(chans) | set(res)
        for a, chs in channels.items():
            missing = sorted(set(chs) - known)
            if missing:
                raise ValueError(f"[budget] area {a}: {missing[:5]} aren't channels or reservoirs of the SWAT+ "
                                 "project (chandeg.con, reservoir.con)")
        bodies = hru_bodies(routing(swat, hrus, chans, res, who="[budget] channel areas"), hrus)
        layer, col = mf6.columns()
        cols, none = channel_columns(bodies, channels, recharge.objects, recharge.obj, col[recharge.node],
                                     recharge.area)
        for a, c in cols.items():
            nodes[a] = list(np.flatnonzero(np.isin(col, c)))
            notes.append(f"area {a}: {_n(len(channels[a]), 'channel or reservoir', 'channels and reservoirs')}, "
                         f"{_n(len(c), 'column')} of cells ({_n(len(nodes[a]), 'cell')}) by the majority of their "
                         "HRU ground")
        if none:
            notes.append(f"{_n(none, 'column')} with HRU ground in no channel area: no area holds more than half "
                         "of it")
    names = list(nodes)
    node = np.full(mf6.nodes, -1, int)
    for i, a in enumerate(names):
        n = np.asarray(nodes[a], int)
        if not len(n):
            raise ValueError(f"[budget] area {a} has no cells")
        twice = node[n] >= 0
        if twice.any():
            raise ValueError(f"[budget] area {a} shares cells with {names[node[n][twice][0]]}; areas don't overlap")
        node[n] = i
        if a not in channels:
            notes.append(f"area {a}: {_n(len(set(n.tolist())), 'cell')}")
    return Areas(names, node, channels, notes)


# ---------- areas between gages ----------

def upstream(routing, body: str) -> set[str]:
    """The channels and reservoirs whose water reaches ``body``, and ``body`` itself."""
    up: dict[int, list[int]] = defaultdict(list)
    for b, downs in enumerate(routing.down):
        for d, share in downs:
            if share > 0:
                up[d].append(b)
    i = routing.bodies.index(body)
    seen, todo = {i}, [i]
    while todo:
        for u in up[todo.pop()]:
            if u not in seen:
                seen.add(u)
                todo.append(u)
    return {routing.bodies[j] for j in seen}


def gage_increments(swat: str | Path, gages: dict[str, str]) -> dict[str, list[str]]:
    """Each gage's increment: the channels and reservoirs upstream of its channel (``gages``: area name -> the
    channel the gage is at the outlet of), less those upstream of the gages above it. In SWAT+'s order
    (chandeg.con, then reservoir.con). An increment with nothing of its own is refused."""
    from .salt import _con, routing
    swat = Path(swat)
    chans = [r["name"] for r in _con(swat / "chandeg.con")]
    res = [r["name"] for r in _con(swat / "reservoir.con")] if (swat / "reservoir.con").exists() else []
    hrus = [r["name"] for r in _con(swat / "hru.con")]
    rt = routing(swat, hrus, chans, res, who="gage increments")
    for g, c in gages.items():
        if c not in rt.bodies:
            raise ValueError(f"gage {g}: {c} isn't a channel or reservoir of the SWAT+ project")
    up = {g: upstream(rt, c) for g, c in gages.items()}
    out = {}
    for g, c in gages.items():
        above = [h for h, d in gages.items() if h != g and d in up[g]]
        if any(gages[h] == c for h in above):
            raise ValueError(f"gages {g} and {[h for h in above if gages[h] == c]} are at one channel, {c}")
        own = up[g] - set().union(*(up[h] for h in above))
        out[g] = [b for b in rt.bodies if b in own]
    return out


def write_channel_areas(path: str | Path, areas: dict[str, list[str]]) -> Path:
    """A file of channel areas (area, channel), for ``[budget] areas``."""
    path = Path(path)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["area", "channel"])
        for a, chs in areas.items():
            for c in chs:
                w.writerow([a, c])
    return path


# ---------- the day's budget ----------

class AreaBudget:
    """Each area's groundwater budget for a day, from the day's flows (module docstring). ``area``: per node, the
    area's index or -1; ``ia``, ``ja``, ``horizontal``: the grid's connections (``Modflow6.connections``)."""

    def __init__(self, names: list[str], area: np.ndarray, ia: np.ndarray, ja: np.ndarray, horizontal: np.ndarray):
        self.names = list(names)
        self.area = np.asarray(area, int)
        k = len(self.names)
        row = np.repeat(np.arange(len(ia) - 1), np.diff(ia))
        a, b = self.area[row], self.area[ja]
        face = (row != ja) & (a >= 0) & (a != b)  # a face between a cell in an area and one not in it
        self._pos = np.flatnonzero(face)
        self._to = a[face]
        self._pair = a[face] * (k + 1) + np.where(b[face] >= 0, b[face], k)  # (area, other or outside)
        self._horizontal = np.asarray(horizontal, bool)[face]
        self.vertical = np.bincount(self._to[~self._horizontal], minlength=k) > 0  # areas with a top or bottom face
        pairs = np.unique(self._pair)
        self.neighbours = [(int(p // (k + 1)), int(p % (k + 1))) for p in pairs]  # (area, other; k is outside)

    def other(self, j: int) -> str:
        return OUTSIDE if j == len(self.names) else self.names[j]

    def by_area(self, nodes: np.ndarray, q: np.ndarray) -> np.ndarray:
        """Flows at nodes, summed by area (nodes below 0, entries not connected to a cell, and cells in no area left
        out)."""
        nodes = np.asarray(nodes, int)
        q = np.asarray(q, float)
        ok = nodes >= 0
        a = self.area[nodes[ok]]
        keep = a >= 0
        return np.bincount(a[keep], weights=q[ok][keep], minlength=len(self.names))

    def day(self, flowja: np.ndarray, terms: dict[str, list[tuple[np.ndarray, np.ndarray]]]) -> dict[str, dict]:
        """``terms``: each term's flows, as (nodes, m3) pieces (a package's entries, storage's nodes). Returns each
        area's accounts for the day, m3, positive into the area."""
        k = len(self.names)
        out = {a: {} for a in self.names}
        net, gross = np.zeros(k), np.zeros(k)
        for t, parts in terms.items():
            s = np.zeros(k)
            for nodes, q in parts:
                s += self.by_area(nodes, q)
            for i, a in enumerate(self.names):
                out[a][t] = float(s[i])
            net += s
            gross += np.abs(s)
        f = flowja[self._pos]
        sides = np.bincount(self._to[self._horizontal], weights=f[self._horizontal], minlength=k)
        tb = np.bincount(self._to[~self._horizontal], weights=f[~self._horizontal], minlength=k)
        pair = np.bincount(self._pair, weights=f, minlength=k * (k + 1))
        for i, a in enumerate(self.names):
            out[a]["sides"] = float(sides[i])
            if self.vertical[i]:
                out[a]["top_bottom"] = float(tb[i])
        for i, j in self.neighbours:
            out[self.names[i]][f"from:{self.other(j)}"] = float(pair[i * (k + 1) + j])
        net += sides + tb
        gross += np.abs(sides) + np.abs(tb)
        for i, a in enumerate(self.names):
            out[a]["closure"] = float(net[i])
            out[a]["closure_share"] = float(net[i] / max(gross[i], 1.0))
        return out

    def residual(self, flowja: np.ndarray, ia: np.ndarray) -> np.ndarray:
        """MODFLOW 6's own residual of each area's cells (FLOWJA at each cell's own position), m3: what each area's
        closure is made of."""
        has = np.flatnonzero(np.diff(ia) > 0)  # a row with no positions (an inactive cell in a grid file's numbering)
        return self.by_area(has, flowja[ia[has]])

"""MODFLOW 6's stream exchange with HEC-HMS and HEC-RAS (``[exchange] links``; docs/design/mf6-beside-hec.md).

MODFLOW 6's river package (RIV) exchanges water with the aquifer at each entry, ``cond (stage - max(head, rbot))``,
positive into the aquifer. Each entry belongs to a **link** by the exchange's map (its ``object``); a link is a stretch
of stream one HEC model owns, and its two routes take the exchange to that model the next day:

    [exchange]
    package = "riv"
    map = "maps/riv_links.csv"     # object, layer, row, col (or node; mapping.py), and for a RAS link's rows, section
    links = {"74006" = {gain = "hms:Gw in", loss = "hms:Gw out"},
             butte = {gain = "ras:gw_in", loss = "ras:gw_out", stage = "ras"}}

- **A gain** (the link's net flow to the stream, ``exchange:<link>:to_stream``, above zero) is requested on its
  ``gain`` route the next day: an HEC-HMS source puts it in over the day, or a HEC-RAS lateral does.
- **A loss** is requested on its ``loss`` route: an HEC-HMS specified-flow diversion with nowhere to divert to takes
  it, at most its inflow, or a HEC-RAS withdrawal lateral, at most its limit (``[hecras] limits``). What it couldn't
  take is **owed** (``exchange:<link>:owed``): MODFLOW 6 has the water already, so it goes into the link's next due,
  and the link's water for the next day's limit is that much less. A gain HEC-RAS took less of (its eight characters'
  rounding) is carried the same way, the other sign. So ``due = applied + shortfall`` each day, and over the run
  MODFLOW 6's exchange = what HEC applied + what is in transit (``Basin.check_link``, as for SWAT+'s channels).
- **The limit** (``[exchange] limit``, on by default): inside MODFLOW 6's solve, a link losing more than its water
  has its stages lowered by one depth until the loss fits (exchange.py's ``limit_to_supply``). A HEC-HMS link's water
  is its diversion's inflow that day (the flow at its outlet before its own loss and without its own gain: its source
  isn't upstream of its diversion); a HEC-RAS link's is its loss lateral's cap for tomorrow (its limit on today's flow
  at the section above it), less today's gain where the gain lateral enters above that section. Either less what the
  link owes.
- **The stage.** Where HEC-HMS owns the stream, the RIV stage is the model's input [A]. On HEC-RAS's reach
  (``stage = "ras"``), each entry's stage is HEC-RAS's water surface at the day's end [A] at the section its map row
  names (``section``, ``River/Reach/Station`` as ``[hecras] outlets`` names sections), never below the entry's bottom,
  set before MODFLOW 6's day.

- **HEC-RAS's 2D flow areas** (``stage = "mesh"``; docs/design/ras2d-exchange.md). A link's river entries lie under
  2D cells, by a mesh map (``mesh``, a CSV of each entry's cell and the 2D cells under it with the area they share;
  ``mesh_overlay`` writes it). Each entry's stage is the area-weighted water surface of the wet cells under it at the
  day's end [A], never below its bottom, and its bottom where none is wet (a dry stream loses nothing). Its gain is
  water added to those cells the next day (``ras:cells:<link>``, hecras-bmi's added water, carried on the plan's
  gridded rain), spread over them by the area they share with the link's entries [A]. Its loss (``loss = "ras:<name>"``,
  ``[hecras] boundaries`` naming one of the 2D area's internal lines, lying on the link's own cells) is a negative flow
  on that line the next day, as a withdrawal lateral's: at most its limit, ``max_share`` of yesterday's inflow to the
  line's cells from the rest of the area (hecras-bmi 0.12's ``internal_line_water__inflow_volume``, the stream's flow
  where the line lies). HEC-RAS 7.0.1 books a dry cell's share of a line's flow as taken though it isn't, so a day that
  runs a line's cell dry is refused and run again with the line's take halved (hecras.py's ``DRY_HALVINGS``); what
  it didn't take is owed, as on 1D. The link's water for the limit is the line's cap for tomorrow less today's gain
  [A], less what it owes. A 2D link with no ``loss`` takes no loss: with the limit its water for a loss is zero, so
  MODFLOW 6's solve holds it to gaining.

Refused: a link's route that a user, a system, a site, HEC-HMS's outlets or another link also uses; a gain on one
model and a loss on the other; an HEC-HMS gain that isn't a source or a loss that isn't a diversion, or a source
upstream of its own diversion; HEC-RAS laterals of one link in different reaches; and HEC-RAS's own groundwater
interflow beside a RAS link (it would count the reach's exchange twice).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..mapping import cell_node

STAGES = ("fixed", "ras", "mesh")
MESH_WET_M = 1e-3   # a 2D cell under this depth is dry for a mesh link's stage [A]


@dataclass
class Link:
    name: str
    gain: str           # route the link's gains go to
    loss: str | None    # route its losses come from (None: a 2D link that takes no loss)
    stage: str = "fixed"
    mesh: str | None = None   # a 2D link's mesh map (stage = "mesh")
    bed_thickness: float = 0.0   # m: RBOT to an HSPF reach's bed (stage = "hspf")

    @property
    def model(self) -> str:
        return self.gain.split(":", 1)[0]


def links_from_config(cfg: dict) -> dict[str, Link]:
    """``[exchange] links`` as checked by config.py: name -> Link."""
    return {n: Link(n, v["gain"], v.get("loss"), v.get("stage", "fixed"), v.get("mesh"),
                    float(v.get("bed_thickness", 0.0))) for n, v in cfg["links"].items()}


def requests(due: dict[str, float], links: dict[str, Link]) -> dict[str, float]:
    """Yesterday's exchange (m3 per link, positive to the stream) as today's requests on the links' routes."""
    out = {}
    for name, v in due.items():
        lk = links[name]
        out[lk.gain] = max(v, 0.0)
        if lk.loss is not None:
            out[lk.loss] = max(-v, 0.0)
    return out


def side(L, due: float, link: Link) -> tuple[float, float]:
    """The HEC side of a link's exchange today: what was applied (m3, positive into the stream: the gain route's
    delivered less the loss route's) and what is carried into its next due, ``applied - due`` (m3): a loss the stream
    couldn't give (positive, owed to the aquifer) or a gain HEC-RAS took less of (negative)."""
    applied = L.today(f"route:{link.gain}:delivered")
    if link.loss is not None:
        applied -= L.today(f"route:{link.loss}:delivered")
    return applied, applied - due


def hms_problems(links: dict[str, Link], elements: dict) -> list[str]:
    """What an HEC-HMS link can't be: its gain not a source, its loss not a diversion, its source upstream of its
    diversion (the diversion's inflow, the link's water for the limit, would carry the link's own gain)."""
    bad = []
    for lk in links.values():
        if lk.model != "hms":
            continue
        g, d = elements.get(lk.gain[4:]), elements.get(lk.loss[4:])
        if g is not None and g.kind != "Source":
            bad.append(f"[exchange] link {lk.name!r}: its gain {lk.gain!r} is a {g.kind.lower()}; a gain goes in "
                       "through a source")
        if d is not None and d.kind != "Diversion":
            bad.append(f"[exchange] link {lk.name!r}: its loss {lk.loss!r} is a {d.kind.lower()}; a loss comes out "
                       "through a specified-flow diversion")
        if g is None or d is None or g.kind != "Source" or d.kind != "Diversion":
            continue
        seen, stack = set(), list(d.upstream)
        while stack:
            e = stack.pop()
            if e in seen:
                continue
            seen.add(e)
            stack.extend(elements[e].upstream)
        if g.name in seen:
            bad.append(f"[exchange] link {lk.name!r}: its source {g.name!r} drains through its diversion {d.name!r}; "
                       "the diversion's inflow is the link's water for the limit, so put the source below it")
    return bad


def lateral_place(boundary: str) -> tuple[str, float, float]:
    """A HEC-RAS lateral's boundary name, ``River: R  Reach: X  RS: a`` or ``... RS: a to b``: its reach
    (``R/X``) and its stations (a, and b or a)."""
    river, rest = boundary[len("River: "):].split("  Reach: ", 1)
    reach, rs = rest.split("  RS: ", 1)
    a, _, b = (x.strip() for x in rs.partition(" to "))
    return f"{river.strip()}/{reach.strip()}", float(a), float(b or a)


def ras_gain_above(gain_boundary: str, above_section: str) -> bool:
    """Whether a link's gain lateral enters above the section its loss lateral's limit is held to (stations fall
    downstream): then today's flow there carries the link's own gain, which comes off for the limit."""
    reach, top, _ = lateral_place(gain_boundary)
    loc, _, station = above_section.rpartition("/")
    return loc == reach and top > float(station)


def read_sections(spec: str, folder: Path, node_of, nodes: np.ndarray, links: dict[str, Link]) -> dict[int, str]:
    """For the RAS links' RIV entries: package entry -> its HEC-RAS section (the map's ``section`` column)."""
    out: dict[int, str] = {}
    ras = {n for n, lk in links.items() if lk.stage == "ras"}
    if not ras:
        return out
    with open(folder / spec, newline="") as f:
        for r in csv.DictReader(f):
            if r["object"] not in ras:
                continue
            sec = (r.get("section") or "").strip()
            if not sec:
                raise ValueError(f"{spec}: link {r['object']!r} takes HEC-RAS's water surface (stage = \"ras\"), so "
                                 "each of its rows names a section (River/Reach/Station)")
            n = cell_node(r, node_of, spec)
            for i in np.flatnonzero(nodes == n):
                out[int(i)] = sec
    return out


def ras_stages(stage: np.ndarray, rbot: np.ndarray, sections: dict[int, str], surface) -> np.ndarray:
    """The river package's stages with each RAS link's entry at HEC-RAS's water surface at its section
    (``surface(section)``, m), never below the entry's bottom."""
    out = np.asarray(stage, float).copy()
    for i, sec in sections.items():
        out[i] = max(float(surface(sec)), float(rbot[i]))
    return out


# ---------------------------------------------------------------- HEC-RAS's 2D flow areas (stage = "mesh")

MESH_COLUMNS = ("object", "cell", "area_m2")


@dataclass
class MeshLink:
    """A 2D link's overlay: each of its river entries' 2D cells and the area each shares with the entry's cell."""
    name: str
    entries: dict[int, tuple[np.ndarray, np.ndarray]]   # package entry -> (2D cell indexes, shared areas m2)

    def cells(self) -> tuple[np.ndarray, np.ndarray]:
        """The link's 2D cells and the area each shares with the link's entries (summed over entries), m2."""
        idx = np.concatenate([c for c, _ in self.entries.values()])
        area = np.concatenate([a for _, a in self.entries.values()])
        u, inv = np.unique(idx, return_inverse=True)
        return u, np.bincount(inv, weights=area)


def mesh_cells(spec: str, folder: Path, link: Link, cell_ids: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """A 2D link's cells and the area each shares with the link's river entries (m2, summed over its rows), from the
    mesh map alone: what HEC-RAS's slot needs for the gain, before MODFLOW 6 has read its first day. ``read_mesh``
    checks the same rows against the river entries."""
    at = {c: k for k, c in enumerate(cell_ids)}
    share: dict[int, float] = {}
    with open(folder / spec, newline="") as f:
        for r in csv.DictReader(f):
            if r["object"] != link.name:
                continue
            c = r["cell"].strip()
            if c not in at:
                raise ValueError(f"{spec}: {c!r} isn't a 2D cell of HEC-RAS's plan (<2D area>/<index>)")
            share[at[c]] = share.get(at[c], 0.0) + float(r["area_m2"])
    if not share:
        raise ValueError(f"{spec}: link {link.name!r} has no rows; its river entries need their 2D cells")
    k = np.array(sorted(share), int)
    return k, np.array([share[i] for i in k], float)


def read_mesh(spec: str, folder: Path, node_of, nodes: np.ndarray, link: Link, cell_ids: list[str]) -> MeshLink:
    """A 2D link's mesh map: rows ``object, layer, row, col`` (or ``node``; mapping.py), ``cell`` (a 2D cell as
    hecras-bmi names it, ``<2D area>/<index>``) and ``area_m2`` (the area the cell shares with the river entry's
    cell, above 0). Each of the link's entries in the river package gets its rows; an entry with none is refused."""
    at = {c: k for k, c in enumerate(cell_ids)}
    entries: dict[int, tuple[list[int], list[float]]] = {}
    with open(folder / spec, newline="") as f:
        rows = list(csv.DictReader(f))
    if rows and not set(MESH_COLUMNS) <= set(rows[0]):
        raise ValueError(f"{spec}: a mesh map has columns {', '.join(MESH_COLUMNS)} and the river cell's "
                         "layer, row, col (or node)")
    for r in rows:
        if r["object"] != link.name:
            continue
        c = r["cell"].strip()
        if c not in at:
            raise ValueError(f"{spec}: {c!r} isn't a 2D cell of HEC-RAS's plan (<2D area>/<index>)")
        a = float(r["area_m2"])
        if not a > 0:
            raise ValueError(f"{spec}: {c!r}'s shared area is {a:g} m2; a row's area is above 0")
        n = cell_node(r, node_of, spec)
        hit = np.flatnonzero(nodes == n)
        if not hit.size:
            raise ValueError(f"{spec}: link {link.name!r}'s row for {c!r} is on a cell with no river entry")
        for i in hit:
            e = entries.setdefault(int(i), ([], []))
            e[0].append(at[c])
            e[1].append(a)
    if not entries:
        raise ValueError(f"{spec}: link {link.name!r} has no rows; its river entries need their 2D cells")
    return MeshLink(link.name, {i: (np.array(c, int), np.array(a, float)) for i, (c, a) in entries.items()})


def mesh_stages(stage: np.ndarray, rbot: np.ndarray, links: list[MeshLink], surface: np.ndarray,
                depth: np.ndarray) -> np.ndarray:
    """The river package's stages with each 2D link's entries at the area-weighted water surface of the wet 2D cells
    under them (depth at least MESH_WET_M) [A], never below the entry's bottom; at its bottom where none is wet."""
    out = np.asarray(stage, float).copy()
    for ml in links:
        for i, (c, a) in ml.entries.items():
            wet = depth[c] >= MESH_WET_M
            if wet.any():
                ws = float(np.sum(surface[c][wet] * a[wet]) / np.sum(a[wet]))
                out[i] = max(ws, float(rbot[i]))
            else:
                out[i] = float(rbot[i])
    return out


def mesh_water(ml: MeshLink, depth: np.ndarray, cell_area: np.ndarray) -> float:
    """The water on a 2D link's cells, m3: each cell's depth times its plan area (for a loss's limit)."""
    c, _ = ml.cells()
    return float(np.sum(np.maximum(depth[c], 0.0) * cell_area[c]))


def mesh_overlay(river_cells: dict[str, list[tuple[tuple[int, ...], object]]], mesh_polygons: list,
                 mesh_ids: list[str], out: Path, min_share: float = 1e-6) -> int:
    """Write a mesh map: for each link, each river cell's shared area with every 2D cell it overlaps (shapely).

    ``river_cells``: link -> [(cellid, polygon)], cellid ``(layer, row, col)`` or ``(node,)`` in MODFLOW 6's
    numbering from 0, as mapping.py reads maps; ``mesh_polygons`` and ``mesh_ids`` the 2D cells
    (hecras-bmi's names). Overlaps under ``min_share`` of the river cell's area are dropped. Returns the rows written.
    """
    from shapely import STRtree

    tree = STRtree(mesh_polygons)
    rows = []
    for link, cells in river_cells.items():
        for cid, poly in cells:
            for k in tree.query(poly, predicate="intersects"):
                a = poly.intersection(mesh_polygons[k]).area
                if a > min_share * poly.area:
                    rows.append((link, *cid, mesh_ids[k], f"{a:.6f}"))
    head = ["object", "layer", "row", "col"] if rows and len(rows[0]) == 6 else ["object", "node"]
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow([*head, "cell", "area_m2"])
        w.writerows(rows)
    return len(rows)

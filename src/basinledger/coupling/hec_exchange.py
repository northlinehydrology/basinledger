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

STAGES = ("fixed", "ras")


@dataclass
class Link:
    name: str
    gain: str           # route the link's gains go to
    loss: str           # route its losses come from
    stage: str = "fixed"

    @property
    def model(self) -> str:
        return self.gain.split(":", 1)[0]


def links_from_config(cfg: dict) -> dict[str, Link]:
    """``[exchange] links`` as checked by config.py: name -> Link."""
    return {n: Link(n, v["gain"], v["loss"], v.get("stage", "fixed")) for n, v in cfg["links"].items()}


def requests(due: dict[str, float], links: dict[str, Link]) -> dict[str, float]:
    """Yesterday's exchange (m3 per link, positive to the stream) as today's requests on the links' routes."""
    out = {}
    for name, v in due.items():
        lk = links[name]
        out[lk.gain] = max(v, 0.0)
        out[lk.loss] = max(-v, 0.0)
    return out


def side(L, due: float, link: Link) -> tuple[float, float]:
    """The HEC side of a link's exchange today: what was applied (m3, positive into the stream: the gain route's
    delivered less the loss route's) and what is carried into its next due, ``applied - due`` (m3): a loss the stream
    couldn't give (positive, owed to the aquifer) or a gain HEC-RAS took less of (negative)."""
    applied = L.today(f"route:{link.gain}:delivered") - L.today(f"route:{link.loss}:delivered")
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

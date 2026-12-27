"""Links by rule: a link's shares worked out at load from a named column and its file, not written by hand.

A study that spreads an outlet over several boundaries has a reason for each share (its drainage area, its length).
Written as numbers the reason is lost, and a changed model means new numbers from a script of the study's own. A rule
keeps the reason in the config:

    outlets = {"J-AUS" = {by = "drainage_area_km2", from = "maps/laterals.csv", over = ["ras:d1", "ras:d2"]}}

``from`` is a CSV with a ``route`` column and the column ``by`` names, a number for each route. Each route in ``over``
takes its number over their sum. ``fixed`` holds the shares that are the study's own judgment, taken first; the rule
splits what they leave:

    fixed = {"ras:top" = {part = 38.6, of = 52.5}}      # or a share, {"ras:top" = 0.735}

``source`` (optional) says in words where the numbers come from. The shares are worked out once, at load, and then are
ordinary shares: checked as written ones are, and used the same. The run's summary keeps each rule, its file's sha256
and the shares it gave (``link_rules``), so a run says what it used.
"""

from __future__ import annotations

import csv
import hashlib
import math
from pathlib import Path

KEYS = {"by", "from", "over", "fixed", "source"}


def is_rule(v) -> bool:
    """A link's value given as a rule: a table with ``by`` (routes all have a colon, so none is called that)."""
    return isinstance(v, dict) and "by" in v


def _number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _column(file: Path, by: str, where: str) -> dict[str, float]:
    """The file's number for each route."""
    if not file.is_file():
        raise ValueError(f"{where}: from: no file {file}")
    with open(file, newline="", encoding="utf-8-sig") as f:
        rows = csv.DictReader(f)
        columns = [c.strip() for c in rows.fieldnames or []]
        rows.fieldnames = columns
        if "route" not in columns or by not in columns:
            raise ValueError(f"{where}: {file} needs the columns route and {by}; it has {', '.join(columns) or 'none'}")
        out = {}
        for r in rows:
            route = (r["route"] or "").strip()
            if not route:
                continue
            if route in out:
                raise ValueError(f"{where}: {file} line {rows.line_num}: route {route!r} is there twice")
            try:
                x = float(r[by])
            except (TypeError, ValueError):
                x = math.nan
            out[route] = x
    return out


def _fixed(v, where: str) -> dict[str, float]:
    if not isinstance(v, dict):
        raise ValueError(f"{where}: fixed maps a route to its share, or to {{part = 38.6, of = 52.5}}; got {v!r}")
    out = {}
    for route, x in v.items():
        if isinstance(x, dict):
            if set(x) != {"part", "of"} or not all(_number(n) for n in x.values()) or not 0 < x["part"] <= x["of"]:
                raise ValueError(f"{where}: fixed {route!r} is {{part, of}}, a part above 0 and no more than the "
                                 f"whole; got {x!r}")
            x = x["part"] / x["of"]
        if not _number(x) or not 0 < x < 1:
            raise ValueError(f"{where}: fixed {route!r} is a share above 0 and below 1 (the rule splits what is left); "
                             f"got {x!r}")
        out[route] = float(x)
    if math.fsum(out.values()) >= 1:
        raise ValueError(f"{where}: the fixed shares sum to {math.fsum(out.values())!r}, leaving nothing for the rule "
                         "to split")
    return out


def resolve(rule: dict, base: Path, where: str) -> tuple[dict[str, float], dict]:
    """A rule's shares, ``{route: share}`` (the fixed ones first, then ``over``'s in order), and its record."""
    if set(rule) - KEYS or not {"by", "from", "over"} <= set(rule):
        raise ValueError(f"{where}: a rule takes by (a column), from (its CSV), over (the routes it splits among), and "
                         f"may take fixed and source; got {sorted(rule)}")
    by, over = rule["by"], rule["over"]
    if not isinstance(by, str) or not by or by == "route" or not isinstance(rule["from"], str):
        raise ValueError(f"{where}: by names a column of the CSV that from names; got by = {by!r}, from = "
                         f"{rule['from']!r}")
    if not isinstance(over, list) or not over or not all(isinstance(r, str) for r in over) or len(set(over)) < len(over):
        raise ValueError(f"{where}: over lists the routes the rule splits among, each once; got {over!r}")
    if not isinstance(rule.get("source", ""), str):
        raise ValueError(f"{where}: source says in words where the numbers come from; got {rule['source']!r}")
    fixed = _fixed(rule.get("fixed", {}), where)
    both = [r for r in over if r in fixed]
    if both:
        raise ValueError(f"{where}: {both} are in fixed and in over; a route's share comes from one of them")
    from .config import _path                     # the config's own reading of a path, which a shared run's copy follows
    file = _path(base, rule["from"]).resolve()
    column = _column(file, by, where)
    missing = [r for r in over if r not in column]
    if missing:
        raise ValueError(f"{where}: {file} has no row for {missing}")
    bad = {r: column[r] for r in over if not (math.isfinite(column[r]) and column[r] > 0)}
    if bad:
        raise ValueError(f"{where}: {file}: {by} is a number above 0 for each route in over; got {bad} (a route that "
                         "takes nothing is left out of over)")
    total = math.fsum(column[r] for r in over)
    left = 1.0 - math.fsum(fixed.values())
    shares = {**fixed, **{r: left * (column[r] / total) for r in over}}
    return shares, {"by": by, "from": str(file), "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
                    "source": rule.get("source"), "fixed": fixed, "values": {r: column[r] for r in over},
                    "shares": shares}

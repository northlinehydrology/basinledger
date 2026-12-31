"""What doesn't line up in a composition (compose.py): the config's names against the places the models' own files hold.

A run refuses these too, each when its model starts and one at a time. Here they are read from the files with no model
started, all at once, as data: ``basinledger links`` prints them and the composition document carries them (``gaps``).

A gap is ``{kind, part, text}`` with, where it has them, ``port`` (the name in question), ``setting`` (the config table
that gives it) and ``near`` (the places in the model's files that are closest to it). Its kind:

    missing     a name the config gives isn't in the model's files
    unlinked    a place every run needs linked has no link
    direction   a link the model can't take at that place: a withdrawal at a reach's upstream end, a source asked to
                give water, an outlet where the river flows on to more of the model
    unread      a model's files couldn't be read, so its names aren't checked (nothing is wrong yet)

What is checked: HEC-RAS's flow boundaries and cross sections, HEC-HMS's outlets, sources, diversions and gages, SWAT+'s
channels and reservoirs, a SWMM site's outfalls, nodes and rain gages, and the MODFLOW 6 packages of [recharge],
[exchange] and the wells. Whether models agree on time, area or datum isn't.
"""

from __future__ import annotations

import difflib

from .config import ExampleConfig

KINDS = ("missing", "unlinked", "direction", "unread")


def _near(name: str, held: list[str], n: int = 3) -> list[str]:
    """The held names closest to one that isn't there: on a HEC-RAS reach by river station, else by spelling."""
    from .compose import _stations
    reach, at = name.split("RS:")[0], _stations(name)
    if at and "RS:" in name:
        same = []
        for h in held:
            if h.split("RS:")[0] == reach and (s := _stations(h)):
                shared = min(max(at), max(s)) - max(min(at), min(s))   # its length on the river both cover; below 0, apart
                same.append((-shared, abs(sum(s) / len(s) - sum(at) / len(at)), h))
        if same:
            return [h for *_, h in sorted(same)[:n]]
    lower = {h.lower(): h for h in held}
    return [lower[x] for x in difflib.get_close_matches(name.lower(), list(lower), n, 0.6)]


class _Gaps:
    def __init__(self, part: dict):
        self.part, self.out = part, []
        self.held = {k["what"]: [x["id"] for x in k["items"]] for k in part["ports"]}

    def add(self, kind: str, text: str, port: str | None = None, setting: str | None = None, near=()):
        self.out.append({"kind": kind, "part": self.part["id"], "text": text,
                         **{k: v for k, v in (("port", port), ("setting", setting), ("near", list(near))) if v}})

    def missing(self, name: str, what: str, setting: str, held: list[str], port: str | None = None):
        if name not in held:
            said = f"{port!r} is {name!r}, which" if port else f"{name!r}"
            self.add("missing", f"{said} isn't one of the {what} in {self.part['label']}'s files", port or name, setting,
                     _near(name, held))

    def unlinked(self):
        for k in self.part["ports"]:
            for x in k["items"] if k["needs_link"] else []:
                if not x.get("linked"):
                    self.add("unlinked", f"{k['what'].removesuffix('s')} {x['id']!r} has no link", x["id"],
                             k["how"].split(":")[0])


def _ends(ls: list[dict], part: str, prefix: str) -> list[tuple[str, bool, str]]:
    """Each name the links use under a route's prefix: (name, whether the model gives the water, the setting)."""
    out = []
    for ln in ls:
        for r, gives in ((ln.get("route"), ln["from"] == part), (ln.get("source"), True), (ln.get("loss"), True)):
            if r is not None and r.startswith(prefix) and (r[len(prefix):], gives, ln["setting"]) not in out:
                out.append((r[len(prefix):], gives, ln["setting"]))
    return out


def _hecras(cfg: ExampleConfig, ls: list[dict], g: _Gaps) -> None:
    ids = [x.get("label", x["id"]) for k in g.part["ports"] if k["what"] == "flow boundaries" for x in k["items"]]
    named, sections = cfg.hecras["boundaries"], g.held.get("cross sections", [])
    for k, v in named.items():
        g.missing(v, "flow boundaries", "[hecras] boundaries", ids, port=k)
    for name, gives, setting in _ends(ls, "hecras", "ras:"):
        if name.startswith("cells:"):
            continue
        if name not in named:
            g.add("missing", f"'ras:{name}' has no flow boundary: [hecras] boundaries gives it none", name, setting,
                  _near(name, list(named)))
        elif gives and named[name] in ids and _upstream_end(named[name], sections):
            g.add("direction", f"water can't be taken at {name!r}: it is the reach's upstream end, not a lateral", name,
                  setting)
    for x in cfg.hecras["outlets"]:
        g.missing(x, "cross sections", "[hecras] outlets", sections)
    ends = {x["id"]: x["end"] for k in g.part["ports"] if k["what"] == "cross sections" for x in k["items"] if "end" in x}
    if ends:   # the geometry says where each reach goes
        away = [x for x, e in ends.items() if e == "open"]
        for x in cfg.hecras["outlets"]:
            if x in sections and x not in away:
                g.add("direction", f"the river doesn't leave the model at {x!r}: "
                      + (f"it flows on into {ends[x]}" if x in ends else "it flows on down its reach"), x,
                      "[hecras] outlets", away[:3])
        for x in away:
            if x not in cfg.hecras["outlets"]:
                g.add("unlinked", f"the river leaves the model at {x!r}, to nowhere", x, "[hecras] outlets")
    elif sections and not cfg.hecras["outlets"]:
        g.add("unlinked", "no cross section is an outlet, so the river's water leaves to nowhere", None,
              "[hecras] outlets")


def _upstream_end(boundary: str, sections: list[str]) -> bool:
    """Whether a 1D boundary is its reach's upstream end, as the HEC-RAS slot tells (coupling/hecras.py)."""
    if not boundary.startswith("River: ") or "  Reach: " not in boundary or "  RS: " not in boundary:
        return False
    river, rest = boundary[len("River: "):].split("  Reach: ", 1)
    reach, rs = rest.split("  RS: ", 1)
    first = next((x for x in sections if x.startswith(f"{river.strip()}/{reach.strip()}/")), None)
    return " to " not in rs and first == f"{river.strip()}/{reach.strip()}/{rs.strip()}"


def _hechms(cfg: ExampleConfig, ls: list[dict], g: _Gaps) -> None:
    h = cfg.hechms
    for e in h["outlets"]:
        g.missing(e, "outlets", "[hechms] outlets", g.held["outlets"])
    for key, what in (("rain", "rain gages"), ("temperature", "air temperature gages"), ("et", "ET gages")):
        for x in h[key]:
            g.missing(x, what, f"[hechms] {key}", g.held.get(what, []))
    into, out = g.held["sources"], g.held["diversions"]
    for name, gives, setting in _ends(ls, "hechms", "hms:"):
        if name in (into if gives else out):
            g.add("direction", f"{name!r} is a {'source, which only takes water in' if gives else 'diversion, which only gives water'}",
                  name, setting, _near(name, out if gives else into))
        else:
            g.missing(name, "diversions read from a gage" if gives else "sources read from a gage", setting,
                      out if gives else into)


def _swatplus(cfg: ExampleConfig, ls: list[dict], g: _Gaps) -> None:
    for pairs, key, prefix in ((cfg.point_sources, "point_sources", "swat:point_source:"),
                               (cfg.places_of_use, "places_of_use", "swat:place_of_use:")):
        for name, place in pairs:
            res = place.startswith("res:")
            what = "reservoirs" if res else "channels"
            if what in g.held or res:
                g.missing(place.removeprefix("res:"), what, f"[swatplus] {key}", g.held.get(what, []), port=name)
        names = [n for n, _ in pairs]
        if key == "places_of_use":
            names += list(cfg.place_groups)  # a place over several channels is a route of its own
        for name, _, setting in _ends(ls, "swatplus", prefix):
            if name not in names:
                g.add("missing", f"'{prefix}{name}' isn't in [swatplus] {key}", name, setting, _near(name, names))


def _modflow6(cfg: ExampleConfig, ls: list[dict], g: _Gaps) -> None:
    by_model = {k["what"].removeprefix("packages of "): [x["id"] for x in k["items"]] for k in g.part["ports"]
                if k["what"].startswith("packages of ")}
    held = [x for xs in by_model.values() for x in xs]
    if cfg.recharge_map and not cfg.recharge_add:
        g.missing(cfg.recharge_package.lower(), "packages", "[recharge] package", held)
    if isinstance(p := (cfg.exchange or {}).get("package"), str) and not (cfg.exchange or {}).get("add"):
        g.missing(p.lower(), "packages", "[exchange] package", held)
    for wells, table in ((cfg.wells, "[[wells]]"), (cfg.ground, "[[ground]]")):
        for w in wells:
            if not w.add:
                g.missing(w.package.lower(), "packages", table, by_model.get(w.model, held) if w.model else held,
                          port=w.name)


def _site(cfg: ExampleConfig, ls: list[dict], g: _Gaps) -> None:
    s = next(s for s in cfg.sites if f"site:{s.name}" == g.part["id"])
    where = f"[[sites]] {s.name}"
    for o in s.outfalls:
        g.missing(o, "outfalls", where, g.held["outfalls"])
    for x in s.rain:
        g.missing(x, "rain gages", where, g.held["rain gages"])
    storage = g.held["storage units"]
    nodes = [*g.held["junctions"], *storage, *g.held["outfalls"], *g.held.get("dividers", [])]
    for name, gives, setting in _ends(ls, g.part["id"], f"swmm:{s.name}:"):
        if gives and name in nodes and name not in storage:
            g.add("direction", f"water can't be taken at {name!r}: only a storage unit holds water to give", name,
                  setting, storage[:3])
        else:
            g.missing(name, "storage units" if gives else "nodes", setting, storage if gives else nodes)


_CHECKS = {"hechms": _hechms, "hecras": _hecras, "swatplus": _swatplus, "modflow6": _modflow6, "swmm": _site}


def find(cfg: ExampleConfig, parts: list[dict], links: list[dict]) -> list[dict]:
    """Every gap in a run, from its parts with their ports read (``compose.describe``) and its links."""
    out = []
    for p in parts:
        if "ports" not in p:
            continue
        g = _Gaps(p)
        if "unread" in p:
            g.add("unread", f"{p['label']}'s names aren't checked: {p['unread']}")
        else:
            _CHECKS[p["model"]](cfg, links, g)
            g.unlinked()
        out += g.out
    return sorted(out, key=lambda x: x["kind"] == "unread")   # what is wrong before what isn't known

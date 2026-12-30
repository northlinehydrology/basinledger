"""A run's composition, read from its config without starting a model: which model does which job, what each model
offers to link, and every link between them.

One document (``describe``) holds it all, as plain data:

- **parts**: the models, water systems and water users in the run. A model says the jobs it does here (``runoff``,
  ``channels``, ``groundwater``, ...) and its **ports**: the named places in its own files that a link may use (a
  HEC-HMS outlet, a HEC-RAS flow boundary, a SWAT+ channel, a MODFLOW 6 package, a SWMM outfall), each marked with
  the parts linked there.
- **links**: each with the parts and ports at its two ends, what it carries (water, stage, weather, power, emissions,
  demand), its share and rule, its timing, and the setting in the config that makes it.
- **rules**: the links given by rule (linkrules.py), with the numbers each gave.

A port's name is the name a route uses for it (``ras:d1`` is the port ``d1`` of ``hecras``), so the config, this
document, an error message and a drawing all call a place the same thing. A picture of the run, a methods table or a
tool that edits links reads this document rather than the config, whose forms are many.

``basinledger links`` prints it as a few lines to read, ``basinledger offers`` prints the ports, and either writes
the whole document with ``--json``. Nothing here starts an engine: HEC-HMS and HEC-RAS needn't be installed
(``config.load(path, engines=False)``). A model whose files can't be read says why (``unread``) and the rest go on.
Whether a run can start is ``basinledger check``'s question, not this one's.
"""

from __future__ import annotations

from pathlib import Path

from . import gaps, positions
from .config import ExampleConfig, load, outlet_parts
from .routes import kind

FORMAT = "basinledger-composition"
VERSION = 1
MODELS = {"swatplus": "SWAT+", "nextgen": "NextGen (replayed)", "hechms": "HEC-HMS", "hecras": "HEC-RAS",
          "modflow6": "MODFLOW 6", "swmm": "EPA SWMM", "grid": "PyPSA", "aermod": "AERMOD",
          "hspf": "HSPF"}
# the jobs of a run, in the order water meets them, and the ones each model does
JOBS = ("runoff", "urban drainage", "channels", "floodplain", "groundwater", "water systems", "water users", "power",
        "air")
DOES = {"swatplus": ("runoff", "channels"), "nextgen": ("runoff", "channels"), "hechms": ("runoff",),
        "hecras": ("channels",), "modflow6": ("groundwater",), "swmm": ("urban drainage",), "grid": ("power",),
        "aermod": ("air",), "hspf": ("runoff", "channels")}
# the route kinds on each model
ON = {"well": "modflow6", "wellfield": "modflow6", "ground": "modflow6", "swat:place_of_use": "swatplus",
      "swat:point_source": "swatplus", "hms": "hechms", "ras": "hecras", "hspf": "hspf"}


def part_of(route: str, cfg: ExampleConfig) -> str | None:
    """The part of the run a route is on, by its id in ``describe``; None for a route that goes nowhere (``none:``)."""
    k, name = kind(route)
    if k == "none" or route == "offsite:none":
        return None
    if k in ON:
        return ON[k]
    if k == "swmm":
        return "site:" + name.split(":", 1)[0]
    if k == "land":   # a site's watering group (land:<site>:<group>), or SWAT+'s fields
        site = name.split(":", 1)[0]
        return f"site:{site}" if ":" in name and site in {s.name for s in cfg.sites} else "swatplus"
    if k == "plant":
        return f"utility:{name}"
    return route      # utility:, user:, outfall:, offsite: name their part


def port_of(route: str, cfg: ExampleConfig) -> str | None:
    """A route's port on its model: the name after the route's kind (after the site, for a SWMM site's node or
    watering group). None for a route to a water system, a user or outside the run, which have no ports."""
    k, name = kind(route)
    if k == "swmm" or (k == "land" and (part_of(route, cfg) or "").startswith("site:")):
        return name.split(":", 1)[1] if ":" in name else None
    return name if k in ON or k == "land" else None


class _Links:
    def __init__(self, cfg: ExampleConfig):
        self.cfg, self.out = cfg, []

    def add(self, a: str | None, b: str | None, what: str, setting: str, carries: str = "water",
            a_port: str | None = None, b_port: str | None = None, **more):
        if a is None or b is None:
            return
        self.out.append({"from": a, "to": b, "carries": carries, "what": what, "setting": setting,
                         **{k: v for k, v in (("from_port", a_port), ("to_port", b_port), *more.items())
                            if v is not None}})

    def to(self, a: str, route: str | None, what: str, setting: str, port: str | None = None, **more):
        """Water sent from a part (from its ``port``) to a route."""
        if route is not None:
            self.add(a, part_of(route, self.cfg), what, setting, a_port=port, b_port=port_of(route, self.cfg), route=route,
                     **more)

    def take(self, b: str, route: str | None, what: str, setting: str, **more):
        """Water a part takes from a route."""
        if route is not None:
            self.add(part_of(route, self.cfg), b, what, setting, a_port=port_of(route, self.cfg), route=route, **more)


def _surface_links(cfg: ExampleConfig, L: _Links) -> None:
    s = cfg.surface
    if s and cfg.has_modflow6 and cfg.recharge_map:
        L.add(s, "modflow6", "recharge", "[recharge]", by=cfg.recharge_source)
    if s and cfg.has_modflow6 and cfg.exchange:
        L.add(s, "modflow6", "stream-aquifer exchange", "[exchange]", two_way=True,
              timing=cfg.exchange.get("timing", "next_day"))
    if s and cfg.has_modflow6 and (cfg.exchange or {}).get("lakes"):
        L.add(s, "modflow6", "lakes at a fixed stage", "[exchange] lakes", two_way=True)
    if s and cfg.rivers:
        L.add(s, "modflow6", "river stage", "[rivers]", carries="stage")
    if cfg.groundwater_to_soil:
        L.add("modflow6", "swatplus", "groundwater into the soil", "[groundwater_to_soil]",
              rule=cfg.groundwater_to_soil["rule"])
    for lk in cfg.lakes:
        L.add("swatplus", "modflow6", f"lake {lk.reservoir}", "[[lakes]]", two_way=True)
    for w in sorted({w for ws in (cfg.irrigation or {}).values() for w, _ in ws}):
        L.add("modflow6", "swatplus", "irrigation", "[irrigation]", route=f"well:{w}", a_port=w)
    if cfg.kettles:
        L.add("swatplus", "modflow6", "closed depressions", "[kettles]")
    if cfg.riparian_et:
        L.add("swatplus", "modflow6", "unmet plant demand at the streams", "[riparian_et]", carries="demand")
    for t in cfg.transfers:
        L.add(part_of(t["from"], cfg), part_of(t["to"], cfg), f"transfer {t['name']}", "[[transfers]]",
              a_port=port_of(t["from"], cfg), b_port=port_of(t["to"], cfg), route=t["to"], source=t["from"])


def _hec_links(cfg: ExampleConfig, L: _Links) -> None:
    h, r = cfg.hechms, cfg.hecras
    if h:
        ruled = {x["element"]: x for x in cfg.link_rules if x["from_model"] == "hechms"}
        for e, v in h["outlets"].items():
            for route, share in outlet_parts(v):
                L.to("hechms", route, f"outlet {e}", "[hechms] outlets", port=e, share=share,
                     timing="inside the day" if e in h["subdaily"] else "the day's volume",
                     by=ruled[e]["by"] if e in ruled and route not in ruled[e]["fixed"] else None)
        if h["recharge"] == "modflow6":
            L.add("hechms", "modflow6", "recharge", "[hechms] recharge")
        else:
            L.to("hechms", h["recharge"], "recharge", "[hechms] recharge")
        for key, what in (("rain", "rain"), ("temperature", "air temperature")):
            for g, place in h[key].items():
                L.add(place, "hechms", f"{what} at {g}", f"[hechms] {key}", carries="weather", b_port=g)
        for g, x in h["et"].items():
            L.add(f"file:{x['file'].name}", "hechms", f"reference ET at {g}", "[hechms] et", carries="weather",
                  b_port=g)
    if r:
        for x, route in r["outlets"].items():
            L.to("hecras", route, f"outflow at {x}", "[hecras] outlets", port=x)
        for d, place in ((r["temperature"] or {}).get("met") or {}).items():
            L.add(place, "hecras", f"weather on the water, {d}", "[hecras.temperature] met", carries="weather")
    for name, v in ((cfg.exchange or {}).get("links") or {}).items():
        on = part_of(v["gain"], cfg)
        L.add("modflow6", on, f"stream-aquifer exchange, {name}", "[exchange] links", route=v["gain"],
              b_port=port_of(v["gain"], cfg), loss=v.get("loss"), two_way="loss" in v or None)
        if v.get("stage") in ("ras", "mesh"):
            L.add("hecras", "modflow6", f"water surface, {name}", "[exchange] links", carries="stage")


def _site_links(cfg: ExampleConfig, L: _Links) -> None:
    for s in cfg.sites:
        me, where = f"site:{s.name}", f"[[sites]] {s.name}"
        for o, route in s.outfalls.items():
            L.to(me, route, f"outfall {o}", where, port=o)
        L.to(me, s.flooding, "flooding", where)
        if s.recharge_map and cfg.has_modflow6:
            L.add(me, "modflow6", "infiltration and seepage", where)
        if s.aquifer_leakance is not None and cfg.has_modflow6:
            by = s.aquifer_leakance_map   # a leakance for each subcatchment's zone, from a map
            L.add(me, "modflow6", "the site's aquifers" + (f", leakance by subcatchment ({Path(by).name})" if by
                                                            else ""), where, two_way=True)
        if s.aquifer_deep is not None and cfg.has_modflow6:
            L.add(me, "modflow6", "the site's aquifers, down by the .inp's own rule", where)
        for g, src in s.rain.items():
            L.add(src, me, f"rain at {g}", where, carries="weather", b_port=g)
        for w in s.watering:
            if w.file is not None:
                L.add(f"file:{Path(w.file).name}", me, f"watering {w.name}", where)


def _routes(v) -> list[tuple[str, float | None]]:
    """A water system's destination: a route, or a list of {route, share}."""
    if v is None:
        return []
    return [(v, None)] if isinstance(v, str) else [(x["route"], x.get("share")) for x in v]


def _number(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _human_links(cfg: ExampleConfig, L: _Links) -> None:
    for x in cfg.utilities:
        me, where = f"utility:{x['name']}", f"[[utilities]] {x['name']}"
        for s in x.get("sources", []):
            r = s["route"]
            if r.startswith("effluent:"):
                L.add("utility:" + r.split(":", 1)[1], me, "reuse", where, route=r, share=_number(s.get("share")))
            else:
                L.take(me, r, "supply", where, share=_number(s.get("share")))
        outs = x.get("outfalls") or ([{"route": x["outfall"]}] if x.get("outfall") else [])
        for o in outs:
            L.to(me, o["route"], "the plant's outfall", where, share=_number(o.get("share")))
        for c in x.get("customers", []):
            L.to(me, c.get("septic_to"), f"septic water, {c['name']}", where)
            for r, share in _routes(c.get("land_to")):
                L.to(me, r, f"water on the land, {c['name']}", where, share=_number(share))
        L.to(me, (x.get("leaks") or {}).get("to"), "leaks", where)
        for key, what in (("ground_to", "septic water and leaks"), ("land_to", "water on lawns")):
            for r, share in _routes(x.get(key)):
                L.to(me, r, what, where, share=_number(share))
    for u in cfg.users:
        me, where = f"user:{u.name}", f"[[users]] {u.name}"
        if not (u.withdrawal or "").startswith(("user:", "plant:")):   # its sender's own link brings that water
            L.take(me, u.withdrawal, "withdrawal", where)
        L.to(me, u.returns, "return", where)
        for d, r in u.parts.items():
            L.to(me, r, f"return, its {d} part", where)
        if u.bus is not None:
            L.add("grid", me, f"electricity at {u.bus}", where, carries="power")
        if u.generator is not None:
            L.add(me, "grid", f"generation, {u.generator}", where, carries="power")
    if cfg.aermod:
        for stack, (who, share) in cfg.aermod["sources"].items():   # a plant user, or a generator of the grid's
            L.add("grid" if who.startswith("generator:") else f"user:{who}", "aermod", f"emissions, {stack}",
                  "[aermod] sources", carries="emissions", share=_number(share),
                  unit=share if isinstance(share, str) else None)
        L.add(cfg.aermod["forcing"], "aermod", "weather", "[aermod] forcing", carries="weather")


def _hspf_links(cfg: ExampleConfig, L: _Links) -> None:
    h = cfg.hspf
    if not h:
        return
    for reach, route in h["outlets"].items():
        L.to("hspf", route, f"outflow of reach {reach}", "[hspf] outlets", port=str(reach))
    L.to("hspf", h["deep"], "inflow to inactive groundwater", "[hspf] deep")
    if h.get("recharge") == "modflow6":
        L.add("hspf", "modflow6", "recharge (inflow to inactive groundwater)", "[hspf] recharge")
    for n, src in h["met"].items():
        daily = isinstance(src, dict)
        L.add(f"file:{src['file'].name}" if daily else src, "hspf",
              f"{'reference ET' if daily else 'weather'}, dataset {n}", "[hspf] met", carries="weather", b_port=str(n))


def links(cfg: ExampleConfig) -> list[dict]:
    """Every link the config makes, in the order of the config's parts."""
    L = _Links(cfg)
    for part in (_surface_links, _hec_links, _hspf_links, _site_links, _human_links):
        part(cfg, L)
    return L.out


def parts(cfg: ExampleConfig) -> list[dict]:
    """The models, water systems and water users in the run, each model with the jobs it does here."""
    out = []

    def model(i, m, files=None, **more):
        out.append({"id": i, "kind": "model", "model": m, "label": MODELS[m], "jobs": list(DOES[m]),
                    **({"files": str(files)} if files else {}), **{k: v for k, v in more.items() if v}})
    if cfg.surface:
        model(cfg.surface, cfg.surface, cfg.swat_project or cfg.nextgen_run)
    if cfg.hechms:
        model("hechms", "hechms", cfg.hechms["project"], run=cfg.hechms["run"])
    if cfg.hecras:
        model("hecras", "hecras", cfg.hecras["plan"], temperature=bool(cfg.hecras["temperature"]))
    if cfg.hspf:
        model("hspf", "hspf", cfg.hspf["uci"])
    if cfg.has_modflow6:
        model("modflow6", "modflow6", cfg.mf6_workspace, builder=cfg.mf6_builder, steps=cfg.mf6_steps,
              transport=sorted(cfg.transport))
    for s in cfg.sites:
        model(f"site:{s.name}", "swmm", s.inp, name=s.name)
    if cfg.grid:
        model("grid", "grid", cfg.grid["network"])
    if cfg.aermod:
        model("aermod", "aermod", cfg.aermod["input"], species=cfg.aermod["species"])
    out += [{"id": f"utility:{x['name']}", "kind": "system", "label": x["name"], "jobs": ["water systems"]}
            for x in cfg.utilities]
    out += [{"id": f"user:{u.name}", "kind": "user", "label": u.name, "jobs": ["water users"],
             "component": u.component} for u in cfg.users]
    return out


# ---------- what each model offers: its ports ----------
def _items(names, used: dict[str, list[str]] | None = None, **columns) -> list[dict]:
    out = []
    for i, n in enumerate(names):
        x = {"id": n, **{k: v[i] for k, v in columns.items() if v[i] is not None}}
        if used and n in used:
            x["linked"] = used[n]
        out.append(x)
    return out


def _port(what: str, how: str, items: list[dict], needs_link: bool = False, unlinked: str = "") -> dict:
    """A kind of port: what a config writes to use one (``how``), whether a run needs every one linked, and what one
    left unlinked does (``unlinked``)."""
    return {"what": what, "how": how, "needs_link": needs_link, **({"unlinked": unlinked} if unlinked else {}),
            "items": items}


def _ports_hechms(cfg: ExampleConfig, used) -> list[dict]:
    from hechms_bmi.project import Project

    from .coupling.hechms import KM2, read_basin, read_met
    h = cfg.hechms
    prj = Project.find(h["project"])
    elements, _ = read_basin(prj.basin_file(h["run"]))
    met = read_met(prj.met_file(h["run"]))
    ends = [e.name for e in elements.values() if e.downstream is None]
    to = {e: [r for r, _ in outlet_parts(v)] for e, v in h["outlets"].items()}
    own = [e for e in elements.values() if e.gage]
    sources = [e.name for e in own if e.kind == "Source"]
    taken = [e.name for e in own if e.kind == "Diversion" and not e.divert_to]
    subs = [e for e in elements.values() if e.kind == "Subbasin"]
    ports = [_port("outlets", "[hechms] outlets: water out, each to a route", _items(ends, to), needs_link=True),
             _port("sources", "hms:<source>: water in", _items(sources, used("hms:")),
                   unlinked="keeps the project's own flow"),
             _port("diversions", "hms:<diversion>: water a user takes", _items(taken, used("hms:")),
                   unlinked="keeps the project's own flow"),
             _port("subbasins", "[recharge] map: recharge onto MODFLOW 6's cells",
                   _items([e.name for e in subs], area_km2=[e.area / KM2 for e in subs]))]
    for what, key, gages in (("rain gages", "rain", {g for gs in met.rain.values() for g in gs}),
                             ("air temperature gages", "temperature", set(met.temperature.values())),
                             ("ET gages", "et", set(met.et_gages.values()))):
        if gages:
            given = {g: [v if isinstance(v, str) else f"file:{v['file'].name}"] for g, v in h[key].items()}
            ports.append(_port(what, f"[hechms] {key}: from the run's forcing", _items(sorted(gages), given),
                               needs_link=True))
    return ports


def _stations(boundary_id: str) -> list[float] | None:
    """A 1D boundary's river stations from its id ("... RS: 18697 to 18547"): one, or a lateral's two ends."""
    import re
    m = re.search(r"RS:\s*([\d.]+)(?:\s+to\s+([\d.]+))?", boundary_id)
    return [float(x) for x in m.groups() if x is not None] if m else None


def _ports_hecras(cfg: ExampleConfig, used) -> list[dict]:
    import h5py
    from hecras_bmi.geometry import cross_sections
    from hecras_bmi.plan import flow_boundaries

    plan = cfg.hecras["plan"]
    project, _, rest = plan.name.partition(".p")
    b = plan.with_name(f"{project}.b{rest[:2]}")
    found = flow_boundaries(b.read_text(errors="replace"), plan)
    short = {v: k for k, v in cfg.hecras["boundaries"].items()}
    by_route = used("ras:")
    # a boundary's port is the name a route gives it ([hecras] boundaries), or its own id while it has none
    ids = [short.get(x.id, x.id) for x in found]
    with h5py.File(plan, "r") as h:
        xs = cross_sections(h, 1.0)
        ends = _river_ends(h, xs.ids) if xs is not None else {}
        g = h.get("Geometry/2D Flow Areas")
        areas = [] if g is None or "Attributes" not in g else [
            n.decode().strip() if isinstance(n, bytes) else str(n) for n in g["Attributes"][()]["Name"]]
    ports = [_port("flow boundaries", "ras:<name>, named in [hecras] boundaries: water in, or out of a lateral",
                   _items(ids, by_route, label=[x.id if x.id in short else None for x in found],
                          lateral=[x.lateral or None for x in found], stations=[_stations(x.id) for x in found]),
                   unlinked="keeps the plan's own flow")]
    if xs is not None:
        out = {x: [r] for x, r in cfg.hecras["outlets"].items()}
        ports.append(_port("cross sections", "[hecras] outlets: where water leaves; [exchange] links: the stage",
                           _items(xs.ids, out, stations=[[float(s)] if _is_number(s) else None for s in xs.station],
                                  end=[ends.get(x) for x in xs.ids])))
    if areas:
        ports.append(_port("2D flow areas", "[exchange] links, stage = \"mesh\"", _items(areas)))
    sets = [v["gain"][len("ras:"):] for v in ((cfg.exchange or {}).get("links") or {}).values()
            if v["gain"].startswith("ras:cells:")]
    if sets:   # named in the config, on the mesh map it gives
        ports.append(_port("mesh cells", "ras:cells:<name>, the cells of [exchange] links' mesh map",
                           _items(sets, by_route)))
    return ports


def _river_ends(h, ids: list[str]) -> dict[str, str]:
    """Each reach's last cross section: ``open`` where the river leaves the model, else the junction it flows into
    ("junction Sutter"), as the geometry's centerlines say. Empty for a geometry that doesn't."""
    g = h.get("Geometry/River Centerlines/Attributes")
    if g is None or "DS Type" not in g.dtype.names:
        return {}

    def said(v) -> str:
        return v.decode(errors="replace").strip() if isinstance(v, bytes) else str(v).strip()
    out = {}
    for r in g[()]:
        mine = [x for x in ids if x.startswith(f"{said(r['River Name'])}/{said(r['Reach Name'])}/")]
        if mine:
            out[mine[-1]] = "open" if said(r["DS Type"]) == "External" else f"{said(r['DS Type']).lower()} {said(r['DS Name'])}"
    return out


def _is_number(x) -> bool:
    try:
        float(x)
    except (TypeError, ValueError):
        return False
    return True


def _ports_swatplus(cfg: ExampleConfig, used) -> list[dict]:
    from .salt import _con
    p = cfg.swat_project
    into, out = used("swat:point_source:"), used("swat:place_of_use:")
    on: dict[str, list[str]] = {}
    for pairs, routes in ((cfg.point_sources, into), (cfg.places_of_use, out)):
        for name, place in pairs:
            on.setdefault(place, []).extend(routes.get(name, []))
    ports = []
    for what, file, how, prefix in (
            ("channels", "chandeg.con", "[swatplus] point_sources and places_of_use; [exchange] map", ""),
            ("reservoirs", "reservoir.con", "[swatplus] point_sources and places_of_use; [[lakes]]", "res:"),
            ("aquifers", "aquifer.con", "[recharge] map", ""), ("HRUs", "hru.con", "[recharge] map, source = \"hru\"",
                                                                "")):
        if (p / file).exists():
            rows = _con(p / file)
            names = [r["name"] for r in rows]
            mine = {n: on[prefix + n] for n in names if on.get(prefix + n)}
            ports.append(_port(what, how, _items(names, mine, area_ha=[r["area"] for r in rows])))
    return ports


def _ports_modflow6(cfg: ExampleConfig, used) -> list[dict]:
    from .coupling.mover import _blocks
    ws = cfg.mf6_workspace
    if ws is None:
        raise ValueError(f"the study's builder ({cfg.mf6_builder}) makes it when a run starts")
    names = cfg.mf6_models or [cfg.mf6_model]
    nams = {w[2].lower(): ws / w[1].strip("'\"") for n, _, lines in _blocks(ws / "mfsim.nam", ws) if n == "MODELS"
            for w in lines}
    ports = []
    for m in names:
        if m.lower() not in nams:
            raise ValueError(f"model {m!r} isn't in mfsim.nam")
        rows = [w for n, _, lines in _blocks(nams[m.lower()], ws) if n == "PACKAGES" for w in lines]
        ids = [w[2].lower() if len(w) > 2 else w[0][:-1].lower() for w in rows]
        ports.append(_port(f"packages of {m}", "[recharge] package, [exchange] package, [[wells]] package",
                           _items(ids, type=[w[0][:-1].lower() for w in rows])))
    if cfg.wells:
        ports.append(_port("wells", "well:<name>: water a user or a system takes",
                           _items([w.name for w in cfg.wells], used("well:"))))
    return ports


def _ports_site(site, used) -> list[dict]:
    from epaswmm_bmi.inp import read_sections
    s = read_sections(site.inp)

    def names(section):
        return [t[0] for t in s.get(section, [])]
    here = used(f"swmm:{site.name}:")
    return [_port("outfalls", "[[sites]] outfalls: water out, each to a route",
                  _items(names("OUTFALLS"), {o: [r] for o, r in site.outfalls.items()}), needs_link=True),
            _port("junctions", f"swmm:{site.name}:<node>: water in", _items(names("JUNCTIONS"), here)),
            _port("storage units", f"swmm:{site.name}:<unit>: water in, or a user's withdrawal",
                  _items(names("STORAGE"), here)),
            _port("subcatchments", "[[sites]] recharge map and footprint; [[sites.watering]]",
                  _items(names("SUBCATCHMENTS"))),
            _port("rain gages", "[[sites]] rain", _items(names("RAINGAGES"), {g: [v] for g, v in site.rain.items()}),
                  needs_link=True),
            *([_port("dividers", f"swmm:{site.name}:<node>: water in", _items(names("DIVIDERS"), here))]
              if s.get("DIVIDERS") else []),
            *([_port("watering groups", f"land:{site.name}:<group>: water onto the site's land ([[sites.watering]])",
                     _items([w.name for w in site.watering], used(f"land:{site.name}:")))] if site.watering else [])]


_READERS = {"hechms": _ports_hechms, "hecras": _ports_hecras, "swatplus": _ports_swatplus,
            "modflow6": _ports_modflow6}


def _with_ports(cfg: ExampleConfig, ps: list[dict], ls: list[dict]) -> None:
    """Each model's ports, read from its files, onto its part; ``unread`` where they can't be."""

    def used(prefix: str) -> dict[str, list[str]]:
        """Each name under a route's prefix, to the parts linked there."""
        out: dict[str, list[str]] = {}
        for ln in ls:
            for r in (ln.get("route"), ln.get("loss"), ln.get("source")):
                if r is not None and r.startswith(prefix):
                    here = part_of(r, cfg)
                    there = ln["to"] if ln["from"] == here else ln["from"]
                    at = out.setdefault(r[len(prefix):], [])
                    if there not in at:
                        at.append(there)
        return out
    for p in ps:
        if p["kind"] != "model" or p["model"] in ("grid", "aermod", "nextgen"):
            continue
        try:
            if p["model"] == "swmm":
                p["ports"] = _ports_site(next(s for s in cfg.sites if f"site:{s.name}" == p["id"]), used)
            else:
                p["ports"] = _READERS[p["model"]](cfg, used)
        except (OSError, ValueError, KeyError, ImportError) as e:
            p |= {"ports": [], "unread": f"{e}".replace(str(Path.home()), "~")}
        if p["model"] == "hecras" and any(x["what"] == "2D flow areas" for x in p["ports"]):
            p["jobs"].append("floodplain")


def describe(cfg: ExampleConfig | str | Path, ports: bool = True) -> dict:
    """A run's composition as plain data, from its config (or the config's path, read without engines).

    A link's ends are ids in ``parts`` or in ``outside`` (outfalls, water from or to outside the basin, weather).
    ``ports=False`` leaves the models' own files unread: the parts, their jobs and the links only."""
    if not isinstance(cfg, ExampleConfig):
        cfg = load(cfg, engines=False)
    ps, ls = parts(cfg), links(cfg)
    if ports:
        _with_ports(cfg, ps, ls)
        positions.add(cfg, ps)
    known = {p["id"] for p in ps}
    outside = []
    for i in dict.fromkeys(e for ln in ls for e in (ln["from"], ln["to"])):
        if i not in known:
            k, name = i.split(":", 1)
            outside.append({"id": i, "kind": k, "label": name})
    from . import __version__
    d = {"format": FORMAT, "version": VERSION, "made_by": {"basinledger": __version__}, "name": cfg.name,
         "description": cfg.description,
         "config": cfg.path.name, "start": cfg.start.isoformat() if cfg.start else None, "days": cfg.days,
         "status": cfg.calibration_status,
         "jobs": [{"job": j, "parts": [p["id"] for p in ps if j in p["jobs"]]} for j in JOBS],
         "parts": ps, "outside": outside, "links": ls, "rules": [dict(r) for r in cfg.link_rules],
         **({"gaps": gaps.find(cfg, ps, ls)} if ports else {}),
         "controls": [{"name": r.get("name", r.get("kind")), "kind": r.get("kind"), "user": r.get("user")}
                      for r in cfg.rules]}
    for x in (*d["parts"], *d["rules"]):   # the same document on any computer: no path says whose it is
        for k in ("files", "from"):
            if k in x:
                x[k] = _portable(x[k], cfg.path.parent)
    d["summary"] = summary(d)
    return d


def _portable(path: str, base: Path) -> str:
    """A path as the document writes it: from the config's folder when under it, from ``~`` when under the home
    folder, else whole."""
    p = Path(path)
    for root, lead in ((base.resolve(), ""), (Path.home(), "~/")):
        if p.is_absolute() and p.is_relative_to(root):
            return lead + p.relative_to(root).as_posix()
    return str(path)


def offers(cfg: ExampleConfig | str | Path) -> list[dict]:
    """What each model in the run offers to link, and which of the run's links use it: the models of ``describe``,
    each with its ports."""
    return [p for p in describe(cfg)["parts"] if "ports" in p]


# ---------- for reading ----------
def _join(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def _count(n: int, what: str) -> str:
    return f"{n} {what if n != 1 else what.removesuffix('s')}"


def summary(d: dict) -> str:
    """The composition in a sentence: "HEC-HMS for the runoff, HEC-RAS for the channels, with 40 water users"."""
    by_id = {p["id"]: p for p in d["parts"]}
    said, out = set(), []
    for j in d["jobs"]:
        for i in j["parts"]:
            p = by_id[i]
            if p["kind"] != "model" or (p["model"], p["label"]) in said:
                continue
            said.add((p["model"], p["label"]))
            n = sum(q["model"] == p["model"] for q in d["parts"] if q["kind"] == "model")
            name = p["label"] if n == 1 else f"{n} {p['label']} sites"
            out.append(f"{name} for the {_join(p['jobs'])}")
    people = [_count(n, w) for w, k in (("water systems", "system"), ("water users", "user"))
              if (n := sum(p["kind"] == k for p in d["parts"]))]
    return ", ".join(out) + (f"{', with ' if out else ''}{_join(people)}" if people else "")


def _name(d: dict, i: str) -> str:
    """A part's name for reading: a model's label, a site, system or user by its own name, outside by its kind."""
    p = next((p for p in d["parts"] if p["id"] == i), None)
    if p is None:
        return i.replace(":", " ", 1)
    return f"site {p['name']}" if p.get("model") == "swmm" else p["label"]


def _pct(x: float) -> str:
    return f"{100 * x:.3g}%"


def _span(names: list[str]) -> str:
    return _join(names) if len(names) <= 3 else f"{names[0]} to {names[-1]} ({len(names)})"


def _bundle(ls: list[dict]) -> str:
    """Links from one port, as a phrase: the shares a study fixed, then the rest by its rule."""
    if len(ls) == 1:
        ln = ls[0]
        at = ln.get("to_port") if ln.get("from_port") else None
        more = [x.replace("_", " ") for x in (f"by {ln['by']}" if "by" in ln else None, ln.get("timing")) if x]
        return ", ".join(([f"to {at}"] if at else []) + more)
    at = [ln.get("to_port") or ln["to"] for ln in ls]
    ruled = [i for i, ln in enumerate(ls) if "by" in ln]
    if ruled:
        fixed = [f"{_pct(ln['share'])} to {a}" for a, ln in zip(at, ls, strict=True) if "by" not in ln]
        rest = f"over {_span([at[i] for i in ruled])} by {ls[ruled[0]]['by']}"
        return "; ".join([*fixed, ("the rest " if fixed else "") + rest])
    return f"over {_span(at)} by written shares"


def text(d: dict) -> str:
    """The composition for reading: the sentence, each job's model, then the links, a port's links on one line."""
    by_id = {p["id"]: p for p in d["parts"]}
    lines = [d["name"], d["summary"], ""]
    w = max(len(j["job"]) for j in d["jobs"]) + 2
    for j in d["jobs"]:
        ps = [by_id[i] for i in j["parts"]]
        if not ps:
            continue
        if ps[0]["kind"] != "model":
            lines.append(f"  {j['job']:<{w}}{len(ps)}")
        for p in ps if ps[0]["kind"] == "model" else []:
            src = Path(p["files"]).name if p.get("files") else (p.get("builder") and f"built by {p['builder']}") or ""
            lines.append(f"  {j['job']:<{w}}{_name(d, p['id']):<12}{src}")
    people = {p["id"] for p in d["parts"] if p["kind"] != "model"}
    between = [ln for ln in d["links"] if ln["carries"] != "weather" and not {ln["from"], ln["to"]} & people]
    if between:
        lines += ["", "Between the models"]
        pairs: dict[tuple, dict[tuple, list[dict]]] = {}
        for ln in between:
            pairs.setdefault((ln["from"], ln["to"], bool(ln.get("two_way"))), {}).setdefault(
                (ln["what"], ln.get("from_port")), []).append(ln)
        for (a, b, both), groups in pairs.items():
            lines.append(f"  {_name(d, a)} {'<->' if both else '->'} {_name(d, b)}")
            for (what, _), ls in groups.items():
                how = _bundle(ls)
                lines.append(f"      {what}{(', ' if how.startswith('by ') else ': ') + how if how else ''}")
    weather = [ln for ln in d["links"] if ln["carries"] == "weather"]
    if weather:
        lines += ["", "Weather"]
        to: dict[str, dict[str, set]] = {}
        for ln in weather:
            to.setdefault(ln["to"], {}).setdefault(ln["what"].split(" at ")[0], set()).add(ln.get("to_port"))
        for b, kinds in to.items():
            said = [k + (f" at {_count(len(at), 'gages')}" if len(at) > 1 else "") for k, at in kinds.items()]
            lines.append(f"  {_name(d, b)}: {', '.join(said)}")
    if people:
        lines += ["", "Water systems and users"]
        rows = []
        for p in d["parts"]:
            if p["kind"] == "model":
                continue
            ends = {"takes": [], "returns": [], "power": [], "air": []}
            for ln in d["links"]:
                at = ln.get("from_port") or ln.get("to_port")
                if ln["carries"] == "water" and ln["to"] == p["id"]:
                    ends["takes"].append(f"{_name(d, ln['from'])}{' ' + at if at else ''}")
                elif ln["carries"] == "water" and ln["from"] == p["id"]:
                    ends["returns"].append(f"{_name(d, ln['to'])}{' ' + at if at else ''}")
                elif ln["carries"] == "power" and p["id"] in (ln["from"], ln["to"]):
                    ends["power"].append(ln["what"])
                elif ln["carries"] == "emissions" and ln["from"] == p["id"]:
                    ends["air"].append(ln["what"].removeprefix("emissions, "))
            more = [x for x in (", ".join(ends["power"]),
                                f"{_count(len(ends['air']), 'stacks')} to AERMOD" if ends["air"] else "") if x]
            rows.append((p["label"], "; ".join(ends["takes"]) or "-", "; ".join(ends["returns"]) or "-",
                         "; ".join(more)))
        head = ("", "takes from", "returns to", "")
        ws = [min(max(len(r[k]) for r in [head, *rows]), 44) + 2 for k in range(3)]
        for r in [head, *rows]:
            lines.append(("  " + "".join(f"{r[k]:<{ws[k]}}" for k in range(3)) + r[3]).rstrip())
    wrong = [x for x in d.get("gaps", []) if x["kind"] != "unread"]
    if wrong:
        lines += ["", f"Doesn't line up ({len(wrong)})"]
        for x in wrong:
            lines.append(f"  {_name(d, x['part'])}: {x['text']}" + (f"  ({x['setting']})" if x.get("setting") else ""))
            if x.get("near"):
                lines.append(f"      nearest: {', '.join(repr(n) for n in x['near'])}")
    unread = [x for x in d.get("gaps", []) if x["kind"] == "unread"]
    if unread:
        lines += ["", "Not checked", *(f"  {x['text']}" for x in unread)]
    for r in d["rules"]:
        lines += ["", f"Rule at {r['element']}: by {r['by']} from {Path(r['from']).name} (sha256 {r['sha256'][:12]})"
                  + (f"; {r['source']}" if r.get("source") else "")]
    return "\n".join(lines)


def offers_text(d: dict, limit: int = 12) -> str:
    """The models' ports for reading: each kind, its items (the first ``limit``) and their links."""
    lines = []
    known = {p["id"] for p in d["parts"]} | {o["id"] for o in d["outside"]}
    for m in (p for p in d["parts"] if "ports" in p):
        lines.append(f"{_name(d, m['id'])}: {_join(m['jobs'])}")
        if "unread" in m:
            lines.append(f"  not read: {m['unread']}")
        for p in m["ports"]:
            n = len(p["items"])
            linked = sum("linked" in x for x in p["items"])
            state = f"{linked} of {n} linked" if linked or p["needs_link"] else f"{n}"
            note = "every one needs a link" if p["needs_link"] else \
                f"one left unlinked {p['unlinked']}" if p.get("unlinked") and linked < n else ""
            lines.append(f"  {p['what']}: {state}" + (f" ({note})" if note else ""))
            lines.append(f"    {p['how']}")
            for x in p["items"][:limit]:
                size = next((f", {x[k]:,.4g} {u}" for k, u in (("area_km2", "km2"), ("area_ha", "ha")) if k in x), "")
                kind_ = f" ({x['type']})" if "type" in x else ""
                to = ", ".join(_name(d, i) if i in known else i for i in x.get("linked", []))
                lines.append(f"    - {x['id']}{kind_}{size}" + (f": {to}" if to else ""))
            if n > limit:
                lines.append(f"    ... {n - limit} more (--json has them all)")
    return "\n".join(lines)

"""A placed user's land: its impervious ground as a nested SWMM site (docs/design.md, "Placing water users", Land).

A record that gives ``impervious`` changes its land: that share of its footprint (roofs, paving) goes to a SWMM site
written from a template, one fully impervious subcatchment draining to a detention pond when the record gives
``detention_m3`` and ``release_m3s``, or straight to its outfall when it doesn't. The rest of the footprint stays what
the surface model had. SWMM without an aquifer has no soil evaporation, so pervious ground handed to it would send
all of its infiltration to MODFLOW 6 as recharge; impervious ground has none to lose.

What the site needs depends on the run's models:

- beside SWAT+, its footprint hands that land from SWAT+'s HRUs to SWMM in the run's copy (``[[sites]] footprint``),
  so it is counted once; on the HRU recharge path, the run's HRU-to-cell map is written again with the site's land
  taken out of the cells under it (``hru_map_without``), so the HRUs' kept land recharges the cells around the site;
- with MODFLOW 6, its recharge map puts the subcatchment and the pond on the footprint's cells (the pond seeps only
  if ``seepage_mm_h`` is given);
- its outfall goes to ``storm_to``: ``stream`` (a SWAT+ point source on the nearest channel, or the user's own
  channel), or any route (``outfall:``, ``offsite:``, ``swmm:``); by default the stream beside SWAT+, else a
  ledger-only outfall.

The pond holds ``detention_m3`` at ``pond_depth_m``; a bottom orifice releases ``release_m3s`` when it is full, and a
weir at its top passes what is more. The numbers in ``SiteDesign`` are SWMM's manual's typical values [A], each a
placeholder a study replaces; the detention and release are a study's to give. Planning-level only: no pipe sizing
or hydraulics of a real site.
"""

from __future__ import annotations

import csv
import datetime as dt
import math
from dataclasses import dataclass, field
from pathlib import Path

from .placement import Context, Placement, PlacementError

G = 9.80665


@dataclass
class SiteDesign:
    """The template's settings [A]: every number a stated assumption (SWMM 5 user's manual, typical values)."""
    flow_length_m: float = 100.0        # overland flow length on the impervious subcatchment; width = area / it
    slope_pct: float = 1.0
    n_imperv: float = 0.012              # Manning's n, smooth asphalt or concrete
    store_imperv_mm: float = 1.27        # depression storage
    pct_zero: float = 25.0               # share of impervious area with no depression storage
    evaporation_mm_d: float | list = 2.5  # constant, or 12 monthly values (ponded water and depression storage)
    pond_depth_m: float = 2.0            # depth to the weir's crest
    freeboard_m: float = 0.5             # pond depth above the crest
    orifice_cd: float = 0.61
    weir_cd: float = 1.84                # SWMM's transverse weir coefficient, SI
    weir_head_m: float = 0.4             # the weir passes the peak inflow at this head
    peak_mm_h: float = 100.0             # the peak runoff rate the weir and channel are sized to pass
    seepage_mm_h: float = 0.0            # the pond's bottom seepage (0: none)
    withdraw_min_depth_m: float | None = None  # the pond's minimum depth for a user drawing from it (a study's)
    routing_step_s: int = 15
    rain: str | None = None              # the gage's rain: "swatplus" (beside SWAT+, the default) or "forcing:<place>"
    temperature: float | list | None = None  # the outfalls' water, C ([[sites]] temperature)
    extra: dict = field(default_factory=dict)  # other [[sites]] keys (species, recharge_concentration)


def _date(d: dt.date) -> str:
    return d.strftime("%m/%d/%Y")


def write_inp(path: Path, name: str, imp_m2: float, detention_m3: float | None, release_m3s: float | None,
              design: SiteDesign, start: dt.date, end: dt.date) -> dict:
    """The site's SWMM input (see the module). Returns the pond's size for the notes."""
    ha = imp_m2 / 1e4
    width = imp_m2 / design.flow_length_m
    ev = design.evaporation_mm_d
    evap = (f"MONTHLY {' '.join(f'{x:g}' for x in ev)}" if isinstance(ev, (list, tuple)) else f"CONSTANT {ev:g}")
    q = imp_m2 * design.peak_mm_h / 1000 / 3600         # the peak inflow, m3 s-1
    chan_w = max(1.0, q / 1.5)                           # an open channel at 1.5 m s-1, 1 m deep [A]
    controls = detention_m3 is not None
    lines = [
        "[TITLE]",
        f"Site {name}: its impervious ground, placed by Basin Ledger (placement.py, land.py).",
        "Planning-level, from a template of stated assumptions [A]; not a design.",
        "",
        "[OPTIONS]",
        "FLOW_UNITS           CMS",
        "INFILTRATION         HORTON",
        "FLOW_ROUTING         DYNWAVE",
        "LINK_OFFSETS         DEPTH",
        "ALLOW_PONDING        NO",
        f"START_DATE           {_date(start)}",
        "START_TIME           00:00:00",
        f"REPORT_START_DATE    {_date(start)}",
        "REPORT_START_TIME    00:00:00",
        f"END_DATE             {_date(end)}",
        "END_TIME             00:00:00",
        "DRY_DAYS             0",
        "REPORT_STEP          01:00:00",
        "WET_STEP             00:01:00",
        "DRY_STEP             01:00:00",
        f"ROUTING_STEP         {design.routing_step_s}",
        "VARIABLE_STEP        0",
        "MIN_SURFAREA         1.167",
        "THREADS              1",
        "",
        "[EVAPORATION]",
        evap,
        "DRY_ONLY         NO",
        "",
        "[RAINGAGES]",
        "RG1 VOLUME 1:00 1.0 TIMESERIES RAIN",
        "",
        "[SUBCATCHMENTS]",
        f"IMP RG1 {'ST1' if controls else 'J1'} {ha:.10f} 100 {width:.3f} {design.slope_pct:g} 0",
        "",
        "[SUBAREAS]",
        f"IMP {design.n_imperv:g} 0.15 {design.store_imperv_mm:g} 5.08 {design.pct_zero:g} OUTLET",
        "",
        "[INFILTRATION]",
        "IMP 76.2 6.35 4 7 0",
        "",
        "[JUNCTIONS]",
        "J1 9.0 1.5 0 0 0",
        "",
        "[OUTFALLS]",
        "OUT1 8.0 FREE NO",
        "",
    ]
    out, xs = {}, []
    if controls:
        h = design.pond_depth_m
        area = detention_m3 / h
        # a bottom orifice releasing release_m3s at full depth: Q = Cd a sqrt(2 g H)
        a = release_m3s / (design.orifice_cd * math.sqrt(2 * G * h))
        d = math.sqrt(4 * a / math.pi)
        weir_l = max(1.0, q / (design.weir_cd * design.weir_head_m ** 1.5))
        ksat = design.seepage_mm_h
        # name, invert, max depth, initial depth, shape, curve, surcharge depth, evaporation factor, and a seepage
        # (Green-Ampt suction head mm, ksat mm h-1, initial deficit) only if given [A]
        lines += [
            "[STORAGE]",
            f"ST1 10.0 {h + design.freeboard_m:g} 0 TABULAR POND 0 1.0" + (f" 101.6 {ksat:g} 0.3" if ksat > 0 else ""),
            "",
            "[CURVES]",
            f"POND Storage 0.0 {area:.3f}",
            f"POND         {h + design.freeboard_m:g} {area:.3f}",
            "",
            "[ORIFICES]",
            f"OR1 ST1 J1 BOTTOM 0 {design.orifice_cd:g} NO 0",
            "",
            "[WEIRS]",
            f"W1 ST1 J1 TRANSVERSE {h:g} {design.weir_cd:g} NO 0 0 NO",
            "",
        ]
        xs = [f"OR1 CIRCULAR {d:.6f} 0 0 0", f"W1 RECT_OPEN 1.0 {weir_l:.3f} 0 0"]
        out = {"pond_m3": detention_m3, "pond_m2": area, "orifice_m": d, "weir_m": weir_l}
    lines += [
        "[CONDUITS]",
        "C1 J1 OUT1 100 0.03 0 0 0 0",
        "",
        "[XSECTIONS]",
        f"C1 RECT_OPEN 1.5 {chan_w:.3f} 0 0 1",
        *xs,
        "",
        "[TIMESERIES]",
        f"RAIN {_date(start)} 00:00 0.0",
        f"RAIN {_date(end)} 00:00 0.0",
        "",
        "[REPORT]",
        "INPUT NO",
        "CONTROLS NO",
        "",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines))
    return out


def hru_map_without(source: str | Path, out: str | Path, ctx: Context, taken: list[tuple[Placement, float]]) -> Path:
    """The run's HRU-to-cell map (object, layer, row/col or icell2d, area_m2) with each placed site's land taken out
    of the cells under it: each row less the HRU's land in that cell times the cell's share under the footprint times
    the share handed to the site, held to the footprint's own HRU areas (placement.footprint). ``taken``:
    (placement, share handed)."""
    from .placement import _row_column
    cut: dict[tuple[str, int], float] = {}
    for p, share in taken:
        fp = p.footprint
        covered: dict[str, float] = {}
        for col, s in fp.cells.items():
            for h, a in ctx.hru_land.get(col, {}).items():
                covered[h] = covered.get(h, 0.0) + a * min(s, 1.0)
        for col, s in fp.cells.items():
            for h, a in ctx.hru_land.get(col, {}).items():
                k = fp.hru_m2[h] / covered[h] if covered[h] else 0.0
                cut[(h, col)] = cut.get((h, col), 0.0) + a * min(s, 1.0) * k * share
    with open(source, newline="") as f:
        rows = list(csv.DictReader(f))
        head = list(rows[0]) if rows else []
    # an HRU's land in a cell can sit on several rows (layers): the cut is spread over them by area
    in_cell: dict[tuple[str, int], float] = {}
    for r in rows:
        k = (r["object"], _row_column(r, ctx.grid))
        in_cell[k] = in_cell.get(k, 0.0) + float(r["area_m2"])
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, head)
        w.writeheader()
        for r in rows:
            k = (r["object"], _row_column(r, ctx.grid))
            a = float(r["area_m2"])
            if k in cut and in_cell[k] > 0:
                a -= cut[k] * a / in_cell[k]
                if a < -1e-6 * in_cell[k]:
                    raise PlacementError(f"{r['object']}: the sites take more of its land in a cell than it has")
            if a > 1e-9:
                w.writerow({**r, "area_m2": f"{a:.6f}"})
    return out


def site(p: Placement, ctx: Context, folder: str | Path, start: dt.date, end: dt.date,
         design: SiteDesign | None = None) -> tuple[dict, list[dict], list[str]]:
    """The record's land as a nested SWMM site, its files written in ``folder``: ``<name>.inp``, beside SWAT+ its
    footprint in SWAT+'s HRUs (the impervious share of each HRU's land under it), with MODFLOW 6 its recharge map.
    ``start``/``end``: the run's first day and the day after its last. Returns the ``[[sites]]`` table, the point
    sources its outfall needs (none, or one), and notes."""
    design = design or SiteDesign()
    r = p.record
    where = f"record {r.name!r}"
    if r.impervious is None:
        raise PlacementError(f"{where}: its land needs an impervious share")
    fp = p.footprint
    if fp is None:
        raise PlacementError(f"{where}: its land needs a footprint (a polygon, an area around a point, or hrus)")
    folder = Path(folder)
    imp = r.impervious
    imp_m2 = fp.area_m2 * imp
    pond = write_inp(folder / f"{r.name}.inp", r.name, imp_m2, r.detention_m3, r.release_m3s, design, start, end)
    sources = []
    storm = r.storm_to or ("stream" if ctx.swatplus else f"outfall:{r.name}_storm")
    if storm == "stream" or storm.startswith("stream:"):
        from .placement import Rules, _snap
        if storm == "stream" and p.channel is not None:
            kind, obj = "channel", p.channel
        else:
            kind, obj, _ = _snap(r, ctx, p.middle, Rules(), "storm outfall", storm, None)
        sources.append({"name": f"{r.name}_storm", kind: obj})
        route = f"swat:point_source:{r.name}_storm"
    else:
        from .placement import _check_route
        _check_route(r, ctx, storm, False, False)
        route = storm
    t = {"name": r.name, "inp": str(folder / f"{r.name}.inp"), "outfalls": {"OUT1": route}, "flooding": route}
    if ctx.swatplus:
        if not fp.hru_m2:
            raise PlacementError(f"{where}: beside SWAT+ its land needs each HRU's land under it: the run's HRU map "
                                 "([recharge] source = \"hru\", or hru_map), or the record's hrus")
        t["footprint"] = str(fp.write_hrus(folder / f"{r.name}_footprint.csv", share=imp))
    rain = design.rain or ("swatplus" if ctx.swatplus else None)
    if rain is None:
        raise PlacementError(f"{where}: without SWAT+, its site's rain comes from the run's forcing: give the land "
                             "settings' rain = \"forcing:<place>\"")
    t["rain"] = {"RG1": rain}
    if ctx.modflow6:
        if not fp.cells:
            raise PlacementError(f"{where}: with MODFLOW 6 its land needs its cells: give a location")
        # the impervious subcatchment's ground (no infiltration, but mapped, as every subcatchment is) and the
        # pond's seepage, each over the footprint's cells by the area under it
        rm = folder / f"{r.name}_recharge.csv"
        with open(rm, "w", newline="") as f:
            w = csv.writer(f)
            cols = ["row", "col"] if ctx.grid.grid_type == "structured" else ["icell2d"]
            w.writerow(["object", "layer", *cols, "area_m2"])
            under = {col: s * ctx.cell_area[col] * ctx.m ** 2 for col, s in fp.cells.items()}
            total = sum(under.values())
            for unit, size in (("IMP", imp_m2), *((("ST1", pond["pond_m2"]),) if pond else ())):
                for col, a in sorted(under.items()):
                    w.writerow([unit, *ctx.cell(int(ctx.top[col]), col), f"{a / total * size:.6f}"])
        t["recharge_map"] = str(rm)
    if r.supply == f"swmm:{r.name}:ST1":  # the user reuses its own pond's water
        if not pond:
            raise PlacementError(f"{where}: it draws from its pond, ST1, and has no detention (detention_m3)")
        if design.withdraw_min_depth_m is None:
            raise PlacementError(f"{where}: it draws from its pond: give the land settings' withdraw_min_depth_m")
        t["withdrawals"] = {"ST1": design.withdraw_min_depth_m}
    if design.temperature is not None:
        t["temperature"] = design.temperature
    t.update(design.extra)
    notes = [f"land: {imp:.0%} of {fp.area_m2:,.0f} m2 impervious, to a SWMM site"
             + (f", handed from SWAT+'s {len(fp.hru_m2)} HRUs; the rest stays SWAT+'s" if ctx.swatplus else "")]
    if pond:
        notes.append(f"detention {pond['pond_m3']:,.0f} m3 over {pond['pond_m2']:,.0f} m2, releasing "
                     f"{r.release_m3s:g} m3 s-1 full (a {pond['orifice_m'] * 1000:.0f} mm orifice) and a "
                     f"{pond['weir_m']:.1f} m weir")
    else:
        notes.append("no detention: the runoff goes straight to the outfall")
    notes.append(f"storm outfall to {route}" + (f" ({sources[0].get('channel') or sources[0].get('reservoir')})"
                                                 if sources else ""))
    return t, sources, notes


@dataclass
class Land:
    """The land of a set's records that change it (placement.scenario_set): the template's settings, the run's
    dates (SWMM starts on the run's first day), the folder the files go in, and the run's HRU-to-cell map
    (``hru_map``, to write again without the sites' land; None where recharge isn't by HRU)."""
    ctx: Context
    folder: Path
    start: dt.date
    end: dt.date
    design: SiteDesign = field(default_factory=SiteDesign)
    hru_map: Path | None = None

    @classmethod
    def for_example(cls, example, folder, ctx: Context, design: SiteDesign | None = None,
                    days: int | None = None) -> "Land":
        """The dates and the HRU map from the example (``days``: the run's, the example's if not given)."""
        from . import config as C
        cfg = C.load(example)
        start, end = run_dates(cfg, days)
        hmap = (C._path(Path(example).resolve().parent, cfg.recharge_map)
                if cfg.recharge_source == "hru" and cfg.recharge_map and not cfg.recharge_map.startswith("all:")
                else None)
        return cls(ctx, Path(folder), start, end, design or SiteDesign(), hmap)

    @classmethod
    def from_toml(cls, path, example, folder, ctx: Context, days: int | None = None) -> "Land":
        """As ``for_example``, with ``SiteDesign``'s keys from a TOML file."""
        import tomllib
        with open(path, "rb") as f:
            t = tomllib.load(f)
        unknown = set(t) - set(SiteDesign.__dataclass_fields__)
        if unknown:
            raise ValueError(f"{path}: unknown keys {sorted(unknown)} (SiteDesign's)")
        return cls.for_example(example, folder, ctx, SiteDesign(**t), days)

    def scenario_parts(self, placements: list[Placement], scenario: str) -> tuple[dict, list[str]]:
        """A scenario's land: its sites, their outfalls' point sources, and the HRU map without their land. One site
        per scenario: several SWMM sites in one run aren't released yet (each needs a process of its own)."""
        if not placements:
            return {}, []
        if len(placements) > 1:
            raise PlacementError(f"scenario {scenario!r}: {len(placements)} records change their land; one SWMM site "
                                 "per run until several sites in a run are released (one per scenario)")
        sites, sources, notes, taken = [], [], [], []
        for p in placements:
            t, src, more = site(p, self.ctx, self.folder, self.start, self.end, self.design)
            sites.append(t)
            sources += src
            notes += [f"{p.name}: {n}" for n in more]
            taken.append((p, p.record.impervious))
        out = {"sites": sites}
        if sources:
            out["point_sources"] = sources
        if self.hru_map is not None and self.ctx.swatplus:
            out["recharge_map"] = str(hru_map_without(self.hru_map, self.folder / f"{scenario}_hru_recharge.csv",
                                                      self.ctx, taken))
        return out, notes


def run_dates(cfg, days: int | None = None) -> tuple[dt.date, dt.date]:
    """The run's first day and the day after its last, from an example's config (``days``: the run's)."""
    start = cfg.start
    if start is None and cfg.swat_project is not None:
        from .coupling.swatplus import _period
        start = _period(Path(cfg.swat_project))[0]
    if start is None:
        raise PlacementError("the run's first day isn't known ([run] start)")
    n = days or cfg.days
    if not n:
        if cfg.swat_project is None:
            raise PlacementError("the run's length isn't known ([run] days)")
        from .coupling.swatplus import _period
        n = (_period(Path(cfg.swat_project))[1] - start).days + 1
    return start, start + dt.timedelta(days=int(n))

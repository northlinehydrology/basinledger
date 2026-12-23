"""Placing water users: any user (a data center, a battery plant, a bottling plant, a subdivision) dropped anywhere in
a basin, programmatically and in bulk (docs/design.md, "Placing water users").

A placement record says where the user is and how it connects: a point or a polygon in any CRS; its component (any
BMI water user) and the component's config file; its phases or an online date, passed to Basin Ledger's phases as
given (what a phase sizes is the component's business); where its water comes from and where it goes; its wells; its
footprint and, if its land changes, the land's impervious share and stormwater settings. Nothing here knows what
kind of user it is.

The placer turns a record into a scenario's tables on whatever models the run has (the run's config says which):

- the user, a ``[[users]]`` table;
- its wells (MODFLOW 6): one ``[[wells]]`` entry over several cells, in active cells under or near the site, in a
  stated layer, spread apart, a stated distance from stream cells, split by stated weights;
- an intake or a stream return (SWAT+): a place of use or a point source on the channel of the stream cell nearest
  the site (or a stated point), or on a named channel or reservoir;
- a return to the ground (MODFLOW 6): a ``[[ground]]`` entry over the footprint's cells;
- reuse: a system of its own whose source is ``effluent:<system>``;
- any other route as written: ``swmm:<site>:<node>`` (a SWMM site's node, either way), ``utility:<system>``,
  ``outfall:``, ``offsite:``, ``well:`` or ``swat:`` routes the run has;
- its footprint: the polygon, or a circle of a stated area around the point [A], its share of each grid cell, and each
  SWAT+ HRU's land under it (from the run's HRU-to-cell map, an HRU's land spread evenly over its part of a cell [A],
  or as the record states it). ``land.py`` turns the footprint into land.

What can't be placed is refused with the reason, and what a record asks of a model the run lacks is refused by the
model's name: wells or a ground return without MODFLOW 6, an intake or a stream return without SWAT+, a SWMM node of a
site the run doesn't have, a channel to snap to without the exchange map. Every choice the placer makes is in the
placement's notes.

Bulk: ``read_table`` reads records from a CSV or GeoJSON, ``place_all`` places every row and collects the refusals,
and ``scenario_set`` writes the placements as a set of scenarios (one per record, per group, or all together), which
``basinledger scenarios`` runs. ``basinledger place`` does the three from the command line.

Needs shapely where there is geometry to work with, and pyproj where a record's CRS isn't the grid's
(``pip install basinledger[gis]``).
"""

from __future__ import annotations

import copy
import csv
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import config as C

ACRE_M2 = 4046.8564224
NAME = re.compile(r"^[a-z][a-z0-9_]*$")


class PlacementError(ValueError):
    """A record that can't be placed, and why."""


# ---------- what the run has ----------

@dataclass
class Context:
    """What placing works with, from the run's config: whether SWAT+ and MODFLOW 6 are coupled, SWAT+'s channels and
    reservoirs, each SWMM site's nodes, the systems; and, with MODFLOW 6, its grid in world coordinates (and their
    CRS, None if records come in the grid's own coordinates), the stream cells and their channels (the exchange map),
    the lakes' cells, each HRU's land in each column (the HRU-to-cell map) and hru.con's stations."""
    grid: object | None = None
    crs: str | None = None
    length_units: str | None = None
    swatplus: bool = False
    channels: set = field(default_factory=set)
    reservoirs: set = field(default_factory=set)
    sites: dict = field(default_factory=dict)       # site -> its nodes
    site_withdrawals: dict = field(default_factory=dict)  # site -> the storage units users may draw from
    systems: set = field(default_factory=set)
    streams: dict = field(default_factory=dict)     # column -> channels
    lakes: set = field(default_factory=set)         # columns under a lake
    hru_land: dict = field(default_factory=dict)    # column -> HRU -> m2
    stations: dict = field(default_factory=dict)    # HRU -> weather station

    def __post_init__(self):
        if self.grid is None:
            return
        from .gridmaps import _ncpl, _polygon, meters_per_unit, top_active
        g = self.grid
        self.m = meters_per_unit(g, self.length_units)              # meters per grid unit
        self.ncpl = _ncpl(g)
        idomain = g.idomain if g.idomain is not None else np.ones((g.nlay, self.ncpl), int)
        self.active = np.asarray(idomain).reshape(g.nlay, -1) > 0   # layer x column
        self.top = top_active(g)
        act = self.active
        self.bottom = np.where(act.any(axis=0), act.shape[0] - 1 - act[::-1].argmax(axis=0), -1)
        self.xc = np.asarray(g.xcellcenters).ravel()
        self.yc = np.asarray(g.ycellcenters).ravel()
        self.cell_area = (np.outer(np.asarray(g.delc), np.asarray(g.delr)).ravel() if g.grid_type == "structured"
                          else np.array([_polygon(g, c).area for c in range(self.ncpl)]))
        cols = sorted(self.streams)
        self._stream_cols = np.array(cols, int)
        self._stream_xy = np.column_stack([self.xc[cols], self.yc[cols]]) if cols else np.zeros((0, 2))

    @property
    def modflow6(self) -> bool:
        return self.grid is not None

    def cell(self, layer: int, column: int) -> list[int]:
        """A cell as Basin Ledger's configs write it: [layer, row, col] (DIS) or [layer, icell2d] (DISV)."""
        if self.grid.grid_type == "structured":
            return [int(layer), int(column // self.grid.ncol), int(column % self.grid.ncol)]
        return [int(layer), int(column)]

    def column_at(self, x: float, y: float) -> int | None:
        """The column whose cell holds a point (grid coordinates), or None outside the grid."""
        import shapely
        from flopy.utils.gridintersect import GridIntersect

        from .gridmaps import _column
        r = GridIntersect(self.grid).intersect(shapely.Point(x, y), geo_dataframe=False)
        return _column(self.grid, r["cellids"][0]) if len(r["cellids"]) else None

    def stream_distance(self, columns) -> np.ndarray:
        """Each column's distance (m) from its center to the nearest stream cell's center."""
        columns = np.atleast_1d(columns)
        if not len(self._stream_cols):
            return np.full(len(columns), np.inf)
        xy = np.column_stack([self.xc[columns], self.yc[columns]])
        out = np.empty(len(columns))
        for i in range(0, len(columns), 512):  # in blocks, so a large candidate set stays small in memory
            d = xy[i:i + 512, None, :] - self._stream_xy[None, :, :]
            out[i:i + 512] = np.sqrt((d ** 2).sum(-1)).min(axis=1)
        return out * self.m

    def nearest_stream(self, x: float, y: float) -> tuple[int, float]:
        """The stream column nearest a point (grid coordinates), and its distance in m."""
        d = np.hypot(self._stream_xy[:, 0] - x, self._stream_xy[:, 1] - y)
        i = int(d.argmin())
        return int(self._stream_cols[i]), float(d[i]) * self.m


def _map_rows(path: Path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def _row_column(r: dict, grid) -> int:
    if (r.get("row") or "").strip():
        return int(r["row"]) * grid.ncol + int(r["col"])
    if (r.get("icell2d") or "").strip():
        return int(r["icell2d"])
    raise ValueError(f"a map row without a cell (row, col or icell2d): {r}")


def inp_nodes(inp: str | Path) -> set[str]:
    """A SWMM input's node names (junctions, storage units, outfalls, dividers)."""
    out, section = set(), None
    for ln in Path(inp).read_text().splitlines():
        s = ln.split(";", 1)[0].strip()
        if not s:
            continue
        if s.startswith("["):
            section = s.upper()
        elif section in ("[JUNCTIONS]", "[STORAGE]", "[OUTFALLS]", "[DIVIDERS]"):
            out.add(s.split()[0])
    return out


def context_from_example(example: str | Path, workspace: str | Path | None = None, crs: str | None = None,
                         hru_map: str | Path | None = None) -> Context:
    """What the example's run has (``Context``). Its MODFLOW 6 grid, if coupled, comes from ``workspace`` (a built
    model's folder), the example's own ``[modflow6] workspace``, or its builder run into a scratch folder for one
    day. ``crs``: the grid's world CRS (e.g. "EPSG:5070"). ``hru_map``: the HRU-to-cell map, where the run's recharge
    isn't by HRU."""
    import datetime as dt
    import tempfile
    cfg = C.load(example)
    base = Path(example).resolve().parent
    ctx = dict(crs=crs, length_units=cfg.mf6_length_units, swatplus=cfg.surface == "swatplus",
               sites={s.name: inp_nodes(s.inp) for s in cfg.sites},
               site_withdrawals={s.name: set(s.withdrawals) for s in cfg.sites},
               systems={u["name"] for u in cfg.utilities})
    if ctx["swatplus"] and cfg.swat_project is not None and Path(cfg.swat_project).exists():
        from .coupling.swatplus import _channels, _reservoirs
        project = Path(cfg.swat_project)
        ctx.update(channels=set(_channels(project)), reservoirs=set(_reservoirs(project)),
                   stations=hru_stations(project))
    if not cfg.has_modflow6:
        return Context(**ctx)
    from .gridmaps import _column, load, stream_entries
    if workspace is None:
        if cfg.mf6_workspace is not None:
            workspace = cfg.mf6_workspace
        else:
            from .driver import _example_function
            workspace = Path(tempfile.mkdtemp(prefix="basinledger-place-"))
            start = cfg.start
            if start is None and cfg.swat_project is not None:
                from .coupling.swatplus import _period
                start = _period(Path(cfg.swat_project))[0]
            _example_function(cfg, cfg.mf6_builder, "build")(workspace, 1, start or dt.date(2000, 1, 1),
                                                             **cfg.mf6_builder_args)
    try:
        _, gwf = load(workspace)
    except ValueError:  # several groundwater models: the example's
        _, gwf = load(workspace, cfg.mf6_model)
    g = gwf.modelgrid
    streams: dict[int, list[str]] = {}
    ex = cfg.exchange or {}
    smap = ex.get("map")
    if isinstance(smap, str) and smap.startswith("all:"):  # every entry of the exchange's package on one channel
        for e in stream_entries(gwf, ex.get("package", "riv"), cfg.mf6_length_units):
            streams.setdefault(_column(g, e.cell[1:]), [smap[4:]])
    elif isinstance(smap, str):
        for r in _map_rows(C._path(base, smap)):
            chs = streams.setdefault(_row_column(r, g), [])
            if r["object"] not in chs:
                chs.append(r["object"])
    lmap = (ex.get("lakes") or {}).get("map")
    lakes = {_row_column(r, g) for r in _map_rows(C._path(base, lmap))} if isinstance(lmap, str) else set()
    land: dict[int, dict[str, float]] = {}
    hmap = C._path(base, str(hru_map)) if hru_map else (
        C._path(base, cfg.recharge_map) if cfg.recharge_source == "hru" and cfg.recharge_map
        and not cfg.recharge_map.startswith("all:") else None)
    if hmap is not None:
        for r in _map_rows(hmap):
            c = land.setdefault(_row_column(r, g), {})
            c[r["object"]] = c.get(r["object"], 0.0) + float(r["area_m2"])
    return Context(grid=g, streams=streams, lakes=lakes, hru_land=land, **ctx)


def hru_stations(project: str | Path) -> dict[str, str]:
    """Each HRU's weather station, from hru.con's wst."""
    lines = (Path(project) / "hru.con").read_text().splitlines()
    head = [h.lower() for h in lines[1].split()]
    out = {}
    for r in (ln.split() for ln in lines[2:]):
        if r:
            h = dict(zip(head, r))
            out[h["name"]] = h["wst"]
    return out


def land_hrus(project: str | Path, crosswalk: str | Path, area: str, land_uses: list[str] | str,
              out: str | Path | None = None) -> list[tuple[str, float]]:
    """A ``land:`` route's HRUs (design 0028, B14): the HRUs of an area (a HUC-12, or any area a crosswalk names) with
    one of the land uses (``hru-data.hru``'s ``lu_mgt``), each weighted by its area (``hru.con``), so a small user's
    water goes on the fields it lies among, not on one HRU. ``crosswalk``: a CSV of ``hru, area`` (each HRU's area:
    the study's, e.g. from its HRUs' centroids in the Watershed Boundary Dataset's HUC-12s). ``out``: a CSV of
    ``hru, weight`` to write, for ``[[land]] hrus``. Refused: an HRU the crosswalk names twice or the project lacks,
    and an area with none of the land uses."""
    from .coupling.swatplus import hru_areas
    from .salt import _hru_data
    uses = {land_uses} if isinstance(land_uses, str) else set(land_uses)
    with open(crosswalk, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or not {"hru", "area"} <= set(rows[0]):
        raise ValueError(f"{crosswalk}: a crosswalk of hru, area")
    by = {}
    for r in rows:
        if r["hru"] in by:
            raise ValueError(f"{crosswalk}: HRU {r['hru']!r} is in it twice")
        by[r["hru"]] = r["area"].strip()
    m2 = hru_areas(project)
    missing = sorted(set(by) - set(m2))
    if missing:
        raise ValueError(f"{crosswalk}: HRUs {missing[:5]} aren't in the SWAT+ project")
    hrus = [h for h in m2 if by.get(h) == str(area)]
    lu = dict(zip(hrus, _hru_data(Path(project), hrus)["landuse"]))
    picked = [h for h in hrus if lu[h] in uses]
    if not picked:
        raise ValueError(f"area {area!r}: none of its {len(hrus)} HRUs is in {sorted(uses)} (its land uses: "
                         f"{sorted(set(lu.values()))[:10]})")
    total = sum(m2[h] for h in picked)
    weights = [(h, m2[h] / total) for h in picked]
    if out is not None:
        with open(out, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["hru", "weight"])
            w.writerows((h, repr(x)) for h, x in weights)
    return weights


# ---------- the record ----------

@dataclass
class Record:
    """One user to place, as a row of the table gives it (see ``record``)."""
    name: str
    geometry: object | None             # shapely, in the record's CRS; None: placed by its routes alone
    crs: str | None
    component: str | None = None
    config: str | None = None
    phases: list | None = None          # Basin Ledger phases, as given
    supply: str = "offsite:supply"
    returns: str = "outfall:none"
    area_m2: float | None = None        # a footprint around a point [A]
    hrus: dict | None = None            # the footprint's land by SWAT+ HRU, m2, as stated
    station: str | None = None
    group: str | None = None
    intake_at: tuple | None = None      # a point (record's CRS) to snap an intake to a channel from
    return_at: tuple | None = None      # the same, for a stream return
    impervious: float | None = None     # land: the footprint's impervious share
    detention_m3: float | None = None   # land: stormwater detention volume
    release_m3s: float | None = None    # land: the detention's release rate, full
    storm_to: str | None = None         # land: where the site's outfall goes ("stream" or a route)
    options: dict = field(default_factory=dict)   # per-row placement rules (RULE_KEYS)
    user: dict = field(default_factory=dict)      # keys put in the [[users]] table (variables, inputs, ...)
    land_uses: list = field(default_factory=list)  # (date, SWAT+ land use): its phases' land_use, on its hrus


RULE_KEYS = {"well_count", "well_layer", "well_setback_m", "well_reach_m", "well_spacing_m", "well_weights",
             "intake_reach_m", "lake_tolerance", "reuse_capacity", "backup"}
ROW_KEYS = {"name", "x", "y", "lon", "lat", "crs", "wkt", "component", "config", "online", "phases", "supply",
            "return", "area_m2", "acres", "hrus", "station", "group", "intake_at", "return_at", "impervious",
            "detention_m3", "release_m3s", "storm_to", "user"}


def _number(v, where) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise PlacementError(f"{where}: {v!r} isn't a number") from None
    if not math.isfinite(x):
        raise PlacementError(f"{where}: {v!r} isn't a finite number")
    return x


def _json(v, where):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            raise PlacementError(f"{where}: {v!r} isn't JSON") from None
    return v


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _point(v, where) -> tuple[float, float]:
    xs = v if isinstance(v, (list, tuple)) else str(v).replace(",", " ").split()
    if len(xs) != 2:
        raise PlacementError(f"{where}: a point is \"x y\"; got {v!r}")
    return _number(xs[0], where), _number(xs[1], where)


def record(row: dict, geometry=None, base: Path | None = None) -> Record:
    """A record from a table's row (strings from a CSV, or values from a GeoJSON feature's properties):

    - ``name``: lower case letters, digits and _, from a letter (it names the user, its wells and routes);
    - where: ``geometry`` (from a GeoJSON feature), ``wkt``, ``x`` and ``y``, or ``lon`` and ``lat``; ``crs`` (default
      EPSG:4326 for lon/lat, else the grid's); none at all for a user placed by its routes alone;
    - ``component`` and ``config`` (the component's config file, relative to the table's folder);
    - when: ``online`` (a date: on from then), or ``phases`` (Basin Ledger's phases, JSON in a CSV); neither: on
      from the run's start. A phase may give ``land_use``, a SWAT+ land use its ``hrus`` change to on the phase's date
      (``[land_change]`` rows; a phase before the user runs gives ``mw = 0`` or ``multiplier = 0``);
    - ``supply``: ``wells``, ``intake``, ``intake:<channel>``, ``intake:res:<reservoir>``, ``reuse:<system>``, or a
      route (``utility:<system>``, ``swmm:<site>:<node>``, ``offsite:<name>``, ...); default ``offsite:supply``;
    - ``return``: ``sewer`` (the supplying system's), ``stream``, ``stream:<channel>``, ``stream:res:<reservoir>``,
      ``ground``, or a route (``outfall:<name>``, ``swmm:<site>:<node>``, ``utility:<system>``, ...); default
      ``outfall:<name>``;
    - footprint: a polygon, or ``area_m2`` (or ``acres``) around a point [A]; ``hrus`` (JSON {hru: m2}) to state its
      land in SWAT+ where the run has no HRU map;
    - ``intake_at``, ``return_at``: a point "x y" (the record's CRS) to snap from instead of the site's middle;
    - land: ``impervious`` (the footprint's impervious share; giving it changes the land), ``detention_m3`` and
      ``release_m3s`` (stormwater detention; none: no controls), ``storm_to`` (``stream`` or a route);
    - ``station``: SWAT+'s weather station for the user (default: the one of the HRU with the most land under it);
    - ``group``: records with the same group go in one scenario (``scenario_set``);
    - a placement rule for this row alone (``RULE_KEYS``); ``user`` (JSON): keys put in the user's table."""
    r = {k: v for k, v in row.items() if not _blank(v)}
    name = str(r.get("name", "")).strip()
    if not NAME.match(name):
        raise PlacementError(f"record {name!r}: a name is lower case letters, digits and _, from a letter")
    where = f"record {name!r}"
    unknown = set(r) - ROW_KEYS - RULE_KEYS
    if unknown:
        raise PlacementError(f"{where}: unknown columns {sorted(unknown)}")
    crs = r.get("crs")
    if geometry is None:
        import shapely
        if "wkt" in r:
            from shapely import wkt as W
            geometry = W.loads(r["wkt"])
        elif "x" in r or "y" in r:
            geometry = shapely.Point(_number(r.get("x"), f"{where} x"), _number(r.get("y"), f"{where} y"))
        elif "lon" in r or "lat" in r:
            geometry = shapely.Point(_number(r.get("lon"), f"{where} lon"), _number(r.get("lat"), f"{where} lat"))
            crs = crs or "EPSG:4326"
    if geometry is not None:
        import shapely
        if geometry.geom_type not in ("Point", "Polygon", "MultiPolygon") or geometry.is_empty:
            raise PlacementError(f"{where}: a location is a point or a polygon; got {geometry.geom_type}")
        if geometry.geom_type != "Point" and not geometry.is_valid:
            raise PlacementError(f"{where}: its polygon isn't valid ({shapely.is_valid_reason(geometry)})")
    phases = None
    if "phases" in r:
        if "online" in r:
            raise PlacementError(f"{where}: phases, or online, not both")
        phases = _json(r["phases"], f"{where} phases")
    elif "online" in r:
        phases = [{"from": str(r["online"])}]
    land_uses = []
    if isinstance(phases, list):
        kept = []
        for p in phases:
            if isinstance(p, dict) and "land_use" in p:
                lu = p["land_use"]
                if not isinstance(lu, str) or not lu.strip() or lu.startswith("site:"):
                    raise PlacementError(f"{where}: a phase's land_use is a SWAT+ land use (landuse.lum's name); "
                                         f"got {lu!r}")
                land_uses.append((p.get("from"), lu.strip()))
                p = {k: v for k, v in p.items() if k != "land_use"}
            kept.append(p)
        phases = kept
    if phases is not None:
        from .phases import parse
        try:
            parsed = parse(where, phases)
        except ValueError as e:
            raise PlacementError(str(e)) from None
        dates = {str(p.get("from")): q.start for p, q in zip(phases, parsed)}
        land_uses = [(dates[str(d)], lu) for d, lu in land_uses]
    area = None
    if "area_m2" in r and "acres" in r:
        raise PlacementError(f"{where}: area_m2 or acres, not both")
    if "area_m2" in r:
        area = _number(r["area_m2"], f"{where} area_m2")
    elif "acres" in r:
        area = _number(r["acres"], f"{where} acres") * ACRE_M2
    if area is not None and area <= 0:
        raise PlacementError(f"{where}: a footprint's area is above 0")
    hrus = _json(r.get("hrus"), f"{where} hrus") if "hrus" in r else None
    if hrus is not None and (not isinstance(hrus, dict) or not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in hrus.values())):
        raise PlacementError(f"{where}: hrus is {{hru: m2}}, each above 0")
    imp = _number(r["impervious"], f"{where} impervious") if "impervious" in r else None
    if imp is not None and not 0 < imp <= 1:
        raise PlacementError(f"{where}: impervious is a share, above 0 and at most 1; got {imp}")
    det = _number(r["detention_m3"], f"{where} detention_m3") if "detention_m3" in r else None
    rel = _number(r["release_m3s"], f"{where} release_m3s") if "release_m3s" in r else None
    if (det is None) != (rel is None) or (det is not None and (det <= 0 or rel <= 0)):
        raise PlacementError(f"{where}: detention_m3 and release_m3s go together, each above 0")
    if (det is not None or "storm_to" in r) and imp is None:
        raise PlacementError(f"{where}: stormwater settings belong to land: give impervious")
    if land_uses and hrus is None:
        raise PlacementError(f"{where}: a phase's land_use changes whole SWAT+ HRUs: give hrus, the HRUs that are the "
                             "footprint's land")
    if land_uses and imp is not None:
        raise PlacementError(f"{where}: land uses by phase, or impervious (a SWMM site from the run's first day), not "
                             "both")
    config = r.get("config")
    if config is not None and base is not None:
        config = str(C._path(base, config))
    options = {k: r[k] for k in RULE_KEYS if k in r}
    if "well_weights" in options:
        options["well_weights"] = _json(options["well_weights"], f"{where} well_weights")
    return Record(name, geometry, crs, r.get("component"), config, phases, str(r.get("supply", "offsite:supply")),
                  str(r.get("return", f"outfall:{name}")), area, hrus, r.get("station"), r.get("group"),
                  _point(r["intake_at"], f"{where} intake_at") if "intake_at" in r else None,
                  _point(r["return_at"], f"{where} return_at") if "return_at" in r else None,
                  imp, det, rel, r.get("storm_to"), options, _json(r.get("user", {}), f"{where} user") or {},
                  land_uses)


def read_table(path: str | Path) -> list[Record]:
    """Records from a CSV (a row each) or a GeoJSON FeatureCollection (a feature each, its geometry and properties;
    a feature with no geometry is placed by its routes alone). A GeoJSON's ``crs`` member, if any, is the default
    CRS; GeoJSON's own is EPSG:4326. Paths in a row are relative to the table's folder."""
    path = Path(path)
    base = path.resolve().parent
    if path.suffix.lower() in (".geojson", ".json"):
        import shapely.geometry as SG
        d = json.loads(path.read_text())
        crs = (d.get("crs") or {}).get("properties", {}).get("name") or "EPSG:4326"
        if crs.startswith("urn:ogc:def:crs:"):
            code = crs.split(":")[-1]
            crs = "EPSG:4326" if code == "CRS84" else f"EPSG:{code}"
        out = []
        for f in d.get("features", []):
            props = dict(f.get("properties") or {})
            props.setdefault("crs", crs)
            out.append(record(props, SG.shape(f["geometry"]) if f.get("geometry") else None, base))
        return out
    with open(path, newline="") as f:
        return [record(r, base=base) for r in csv.DictReader(f)]


# ---------- the placement ----------

@dataclass
class Footprint:
    """The user's ground: its polygon in the grid's coordinates (None without a grid), its area, each column's share
    under it (0-1 of the cell), and each HRU's land under it (m2)."""
    polygon: object | None
    area_m2: float
    cells: dict = field(default_factory=dict)       # column -> share of the cell under it
    hru_m2: dict = field(default_factory=dict)      # HRU -> m2
    stream_cells: list = field(default_factory=list)
    assumed: bool = False                           # a circle of the stated area around a point [A]

    def write_hrus(self, path: str | Path, share: float = 1.0) -> Path:
        """The footprint as ``[[sites]] footprint`` reads it (hru, area_m2), each HRU's land times ``share``."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["hru", "area_m2"])
            for h, a in sorted(self.hru_m2.items()):
                if a * share > 0:
                    w.writerow([h, f"{a * share:.6f}"])
        return path


@dataclass
class Placement:
    """Everything a scenario needs for one record. ``tables`` are the scenario's tables as Basin Ledger's set reads
    them (``users``, ``wells``, ``ground``, ``places_of_use``, ``point_sources``, ``utilities``)."""
    record: Record
    tables: dict
    footprint: Footprint | None
    notes: list = field(default_factory=list)
    well_cells: list = field(default_factory=list)  # (cell, weight)
    channel: str | None = None                      # the channel the intake or stream return is on
    middle: tuple | None = None                     # the site's middle, grid coordinates
    land_rows: list = field(default_factory=list)   # (hru, date, land use): [land_change] rows from its phases

    @property
    def name(self) -> str:
        return self.record.name


DEFAULTS = {"well_count": 1, "well_layer": "top", "well_setback_m": 0.0, "well_reach_m": 1000.0,
            "well_spacing_m": 0.0, "well_weights": None, "intake_reach_m": 2000.0, "lake_tolerance": 0.05,
            "reuse_capacity": None, "backup": None}


@dataclass
class Rules:
    """How the placer places every record (a row's own columns win): the users' component and config file when a row
    gives none, keys put in every user's table (``user``: ``variables``, ``inputs``, ``forcing``, ...), and the
    placement rules (``options``, ``RULE_KEYS``). The defaults are placeholders a study replaces: one well in the top
    active layer, no setback, wells within 1 km of the site, an intake within 2 km, a footprint refused when more
    than 5% of it is on a lake's cells."""
    component: str | None = None
    config: str | Path | None = None
    user: dict = field(default_factory=dict)
    options: dict = field(default_factory=dict)
    well_package: str = "wel_placed"
    ground_package: str = "wel_placed_gw"

    def __post_init__(self):
        for k in ("well_package", "ground_package"):  # MODFLOW 6's package names
            v = getattr(self, k)
            if not re.match(r"^[A-Za-z][A-Za-z0-9_]{0,15}$", v):
                raise ValueError(f"{k} {v!r}: MODFLOW 6 takes a package name of up to 16 letters, digits and _")

    def option(self, r: Record, k: str):
        if k in r.options:
            return r.options[k]
        return self.options.get(k, DEFAULTS[k])


def _needs(r: Record, ctx: Context, model: str, what: str):
    have = {"MODFLOW 6": ctx.modflow6, "SWAT+": ctx.swatplus}[model]
    if not have:
        raise PlacementError(f"record {r.name!r}: {what} needs {model}, and the run has no {model}")


def _to_grid(r: Record, ctx: Context, geom):
    if geom is None:
        return None
    if r.crs and ctx.crs and r.crs != ctx.crs:
        import shapely
        from pyproj import Transformer
        t = Transformer.from_crs(r.crs, ctx.crs, always_xy=True)
        return shapely.transform(geom, lambda xy: np.column_stack(t.transform(xy[:, 0], xy[:, 1])))
    if r.crs and not ctx.crs:
        raise PlacementError(f"record {r.name!r}: given in {r.crs}, and the grid's CRS isn't stated (give crs)")
    return geom


def footprint(r: Record, ctx: Context, rules: Rules) -> Footprint | None:
    """The record's footprint (see the module): None for a point with no area. Without MODFLOW 6's grid, only an
    area (and the HRUs' land, if stated) is known. Refused: outside the model's active area, more than
    ``lake_tolerance`` of it on a lake's cells, or land under it that no HRU covers (a reservoir, a channel, outside
    SWAT+'s project), where the run has an HRU map."""
    where = f"record {r.name!r}"
    if r.geometry is None or not ctx.modflow6:
        if r.hrus is not None:
            return Footprint(None, float(sum(r.hrus.values())), hru_m2=dict(r.hrus))
        if r.area_m2 is not None:
            return Footprint(None, r.area_m2, assumed=r.geometry is None or r.geometry.geom_type == "Point")
        return None
    import shapely
    import shapely.affinity
    from flopy.utils.gridintersect import GridIntersect

    from .gridmaps import _column
    geom = _to_grid(r, ctx, r.geometry)
    m2 = ctx.m ** 2
    assumed = geom.geom_type == "Point"
    if assumed:
        if r.area_m2 is None:
            return None
        geom = geom.buffer(math.sqrt(r.area_m2 / m2 / math.pi), quad_segs=32)
        k = math.sqrt(r.area_m2 / m2 / geom.area)
        geom = shapely.affinity.scale(geom, k, k)  # the stated area exactly
    area = float(geom.area) * m2
    hits = GridIntersect(ctx.grid).intersect(geom, geo_dataframe=False)
    cells: dict[int, float] = {}
    for cellid, a in zip(hits["cellids"], hits["areas"]):
        col = _column(ctx.grid, cellid)
        cells[col] = cells.get(col, 0.0) + float(a)
    inside = sum(cells.values()) * m2
    if inside < 0.99 * area:
        raise PlacementError(f"{where}: {100 * (1 - inside / area):.1f}% of its footprint ({area:,.0f} m2) is "
                             "outside the model grid")
    inactive = sum(a for col, a in cells.items() if ctx.top[col] < 0) * m2
    if inactive > 0.01 * area:
        raise PlacementError(f"{where}: {100 * inactive / area:.1f}% of its footprint is over columns with no "
                             "active cell (outside the model's active area)")
    on_lake = sum(a for col, a in cells.items() if col in ctx.lakes) * m2
    tol = float(rules.option(r, "lake_tolerance"))
    if on_lake > tol * area:
        raise PlacementError(f"{where}: {100 * on_lake / area:.1f}% of its footprint is on a lake's cells (more "
                             f"than {100 * tol:.0f}%): it can't sit on a lake or reservoir")
    shares = {col: a / ctx.cell_area[col] for col, a in cells.items()}
    hru: dict[str, float] = dict(r.hrus) if r.hrus is not None else {}
    if r.hrus is None and ctx.hru_land:
        for col, s in shares.items():
            for h, a in ctx.hru_land.get(col, {}).items():
                hru[h] = hru.get(h, 0.0) + a * min(s, 1.0)
        covered = sum(hru.values())
        if covered < 0.99 * area:
            raise PlacementError(f"{where}: {area - covered:,.0f} of its {area:,.0f} m2 have no SWAT+ HRU under them "
                                 "(a reservoir's water, a channel, or outside SWAT+'s project)")
        k = area / covered  # held to the footprint's area: cells' edges don't follow HRUs
        hru = {h: a * k for h, a in hru.items()}
    return Footprint(geom, area, shares, hru, sorted(col for col in shares if col in ctx.streams), assumed)


def _layer(ctx: Context, column: int, spec) -> int | None:
    if spec == "top":
        return int(ctx.top[column]) if ctx.top[column] >= 0 else None
    if spec == "bottom":
        return int(ctx.bottom[column]) if ctx.bottom[column] >= 0 else None
    k = int(spec)
    return k if 0 <= k < ctx.active.shape[0] and ctx.active[k, column] else None


def well_field(r: Record, ctx: Context, area, middle, rules: Rules) -> tuple[list, list[str]]:
    """The record's wells: ``well_count`` cells active in ``well_layer`` (an index from 0, "top" or "bottom"
    active), whose centers are within ``well_reach_m`` of the site (its footprint, or its point), not a stream or
    lake cell, at least ``well_setback_m`` from a stream cell's center and ``well_spacing_m`` from each other; the
    first nearest the site's middle, each next the farthest from those taken. Rates split by ``well_weights`` (one
    per well), or equally [A]."""
    import shapely
    where = f"record {r.name!r}"
    n = int(rules.option(r, "well_count"))
    if n < 1:
        raise PlacementError(f"{where}: well_count is 1 or more")
    weights = rules.option(r, "well_weights")
    if weights is not None and (not isinstance(weights, list) or len(weights) != n
                                or not all(isinstance(w, (int, float)) and w > 0 for w in weights)):
        raise PlacementError(f"{where}: well_weights is a list of {n} positive numbers, one per well")
    spec = rules.option(r, "well_layer")
    reach = float(rules.option(r, "well_reach_m")) / ctx.m
    setback = float(rules.option(r, "well_setback_m"))
    spacing = float(rules.option(r, "well_spacing_m"))
    zone = area.buffer(reach) if reach > 0 else area
    minx, miny, maxx, maxy = zone.bounds
    box = np.flatnonzero((ctx.xc >= minx) & (ctx.xc <= maxx) & (ctx.yc >= miny) & (ctx.yc <= maxy))
    inside = box[shapely.contains_xy(zone, ctx.xc[box], ctx.yc[box])]
    if not len(inside) and area.geom_type == "Point":  # a point with no reach: its own cell
        col = ctx.column_at(area.x, area.y)
        inside = np.array([col] if col is not None else [], int)
    why = {"inactive in the layer": 0, "a stream or lake cell": 0, "inside the setback": 0}
    cand, layers = [], []
    dist = ctx.stream_distance(inside) if len(inside) else np.zeros(0)
    for col, d in zip(inside, dist):
        k = _layer(ctx, int(col), spec)
        if k is None:
            why["inactive in the layer"] += 1
        elif int(col) in ctx.streams or int(col) in ctx.lakes:
            why["a stream or lake cell"] += 1
        elif d < setback:
            why["inside the setback"] += 1
        else:
            cand.append(int(col))
            layers.append(k)
    if len(cand) < n:
        left = "; ".join(f"{v} {k}" for k, v in why.items() if v)
        cells = f"{len(cand)} cell{'s qualify' if len(cand) != 1 else ' qualifies'} of {len(inside)}"
        raise PlacementError(f"{where}: {n} well{'s' if n > 1 else ''} wanted in layer {spec!r} within "
                             f"{reach * ctx.m:,.0f} m of the site, and {cells}" + (f" ({left})" if left else ""))
    xy = np.column_stack([ctx.xc[cand], ctx.yc[cand]])
    chosen = [int(np.hypot(xy[:, 0] - middle[0], xy[:, 1] - middle[1]).argmin())]
    gap = np.hypot(*(xy - xy[chosen[0]]).T)
    while len(chosen) < n:
        i = int(gap.argmax())
        if gap[i] * ctx.m < spacing or gap[i] <= 0:
            raise PlacementError(f"{where}: only {len(chosen)} wells fit {spacing:,.0f} m apart among the "
                                 f"{len(cand)} cells that qualify")
        chosen.append(i)
        gap = np.minimum(gap, np.hypot(*(xy - xy[i]).T))
    w = [float(x) / sum(weights) for x in weights] if weights else [1.0 / n] * n
    cells = [(ctx.cell(layers[i], cand[i]), w[j]) for j, i in enumerate(chosen)]
    near = ctx.stream_distance(np.array([cand[i] for i in chosen])).min()
    notes = [f"{n} well{'s' if n > 1 else ''} in layer {spec!r} ({', '.join(str(c) for c, _ in cells)}), "
             + ("rates by the stated weights" if weights else "equal rates [A]")
             + (f"; the nearest stream cell {near:,.0f} m from them" if np.isfinite(near) else "")]
    return cells, notes


def _snap(r: Record, ctx: Context, middle, rules: Rules, what: str, spec: str, at) -> tuple[str, str, list[str]]:
    """A channel or reservoir for an intake or a stream return: named, or the channel of the stream cell nearest the
    site's middle (or ``at``), within ``intake_reach_m``."""
    import shapely
    where = f"record {r.name!r}"
    _needs(r, ctx, "SWAT+", f"{what} on a channel")
    named = spec.split(":", 1)[1] if ":" in spec else ""
    if named.startswith("res:"):
        res = named[4:]
        if ctx.reservoirs and res not in ctx.reservoirs:
            raise PlacementError(f"{where}: {what} on reservoir {res!r}, which SWAT+'s project doesn't have")
        return "reservoir", res, [f"{what} on reservoir {res} (named)"]
    if named:
        if ctx.channels and named not in ctx.channels:
            raise PlacementError(f"{where}: {what} on channel {named!r}, which SWAT+'s project doesn't have")
        return "channel", named, [f"{what} on channel {named} (named)"]
    if not ctx.modflow6 or not ctx.streams:
        raise PlacementError(f"{where}: {what} on the nearest channel needs the exchange map's stream cells "
                             "(MODFLOW 6 exchanging with SWAT+'s channels): name the channel")
    if at is not None:
        pt = _to_grid(r, ctx, shapely.Point(*at))
        x, y = pt.x, pt.y
    elif middle is not None:
        x, y = middle
    else:
        raise PlacementError(f"{where}: {what} on the nearest channel needs a location: give one, or name the "
                             "channel")
    col, d = ctx.nearest_stream(x, y)
    reach = float(rules.option(r, "intake_reach_m"))
    if d > reach:
        raise PlacementError(f"{where}: the nearest stream cell is {d:,.0f} m away, beyond intake_reach_m = "
                             f"{reach:,.0f} m: name the channel")
    chs = ctx.streams[col]
    note = f"{what} on channel {chs[0]}, the nearest stream cell's ({d:,.0f} m away)"
    if len(chs) > 1:
        note += f"; the cell also carries {', '.join(chs[1:])}"
    return "channel", chs[0], [note]


def _check_route(r: Record, ctx: Context, route: str, withdrawal: bool, own_site: bool):
    """A route given as written, against the run's models."""
    from .routes import kind
    where = f"record {r.name!r}"
    try:
        k, name = kind(route)
    except ValueError as e:
        raise PlacementError(f"{where}: {e}") from None
    if k in ("well", "ground"):
        _needs(r, ctx, "MODFLOW 6", f"route {route}")
    elif k.startswith("swat:") or k == "land":
        _needs(r, ctx, "SWAT+", f"route {route}")
    elif k == "swmm":
        site, _, node = name.partition(":")
        if site == r.name and own_site:
            if withdrawal and (node != "ST1" or r.detention_m3 is None):
                raise PlacementError(f"{where}: {route}: its own land's site is drawn from at its pond, ST1, which "
                                     "needs detention_m3")
            return  # its own land's site, made with the scenario (land.py)
        if site not in ctx.sites:
            raise PlacementError(f"{where}: route {route}: the run has no SWMM site {site!r}"
                                 + (f" (it has {', '.join(sorted(ctx.sites))})" if ctx.sites else ""))
        if node not in ctx.sites[site]:
            raise PlacementError(f"{where}: route {route}: site {site!r} has no node {node!r}")
        if withdrawal and node not in ctx.site_withdrawals.get(site, set()):
            raise PlacementError(f"{where}: route {route}: users draw only from the storage units a site lists in "
                                 f"withdrawals; {site!r} lists {sorted(ctx.site_withdrawals.get(site, ()))}")
    elif k == "outfall" and withdrawal:
        raise PlacementError(f"{where}: {route} is a return; a withdrawal from outside the basin is offsite:<name>")
    elif k == "utility" and name not in ctx.systems:
        raise PlacementError(f"{where}: route {route}: the run has no water system {name!r}")


def place(r: Record, ctx: Context, rules: Rules | None = None) -> Placement:
    """Place one record (see the module). Raises ``PlacementError`` with the reason if it can't be placed."""
    rules = rules or Rules()
    where = f"record {r.name!r}"
    component = r.component or rules.component
    if not component:
        raise PlacementError(f"{where}: no component (the row's, or the rules')")
    fp = footprint(r, ctx, rules)
    site = _to_grid(r, ctx, r.geometry) if ctx.modflow6 else None
    area = fp.polygon if fp is not None and fp.polygon is not None else site
    middle = (area.centroid.x, area.centroid.y) if area is not None else None
    notes = []
    if fp is not None and fp.assumed:
        notes.append(f"footprint: {fp.area_m2:,.0f} m2" + (" in a circle around the point [A]" if fp.polygon is not None
                                                           else " [A]"))
    if fp is not None and fp.stream_cells:
        notes.append(f"footprint: {len(fp.stream_cells)} stream cell{'s' if len(fp.stream_cells) > 1 else ''} "
                     "under it")
    own_site = r.impervious is not None
    t = {k: [] for k in ("users", "wells", "ground", "places_of_use", "point_sources", "utilities")}
    n = r.name
    wells, channel = [], None

    def own_wells(name):
        nonlocal wells
        _needs(r, ctx, "MODFLOW 6", "wells")
        if area is None:
            raise PlacementError(f"{where}: wells need a location")
        wells, more = well_field(r, ctx, area, middle, rules)
        notes.extend(more)
        t["wells"].append({"name": name, "package": rules.well_package, "add": True,
                           "cells": [[*cell, w] for cell, w in wells]})
        return f"well:{name}"

    def intake(spec):
        nonlocal channel
        kind_, obj, more = _snap(r, ctx, middle, rules, "intake", spec, r.intake_at)
        notes.extend(more)
        channel = obj
        t["places_of_use"].append({"name": f"{n}_intake", kind_: obj})
        return f"swat:place_of_use:{n}_intake"

    s = r.supply
    if s == "wells":
        withdrawal = own_wells(f"{n}_wells")
    elif s == "intake" or s.startswith("intake:"):
        withdrawal = intake(s)
    elif s.startswith("reuse:"):
        system = s.split(":", 1)[1]
        if system not in ctx.systems:
            raise PlacementError(f"{where}: reuse of {system!r}'s effluent: the run has no water system {system!r}")
        cap, backup = rules.option(r, "reuse_capacity"), rules.option(r, "backup")
        if backup is None:
            src = [{"route": f"effluent:{system}", "share": 1.0}] if cap is None else \
                [{"route": f"effluent:{system}", "priority": 1, "capacity": float(cap)}]
        else:
            if cap is None:
                raise PlacementError(f"{where}: a backup to reuse needs reuse_capacity (m3 s-1), where it starts")
            if backup == "wells":
                route = own_wells(f"{n}_wells")
            elif str(backup).startswith("intake"):
                route = intake(str(backup))
            else:
                route = str(backup)
                _check_route(r, ctx, route, True, own_site)
            src = [{"route": f"effluent:{system}", "priority": 1, "capacity": float(cap)},
                   {"route": route, "priority": 2}]
        t["utilities"].append({"name": f"{n}_reuse", "sources": src, "losses": 0.0, "customers": [],
                               "outfall": f"outfall:{n}_reuse"})
        withdrawal = f"utility:{n}_reuse"
        notes.append(f"reuse of {system}'s effluent" + (f" up to {float(cap):g} m3 s-1" if cap is not None else "")
                     + (f", then {backup}" if backup else ""))
    else:
        _check_route(r, ctx, s, True, own_site)
        withdrawal = s
    d = r.returns
    if d == "none":  # consumed only: no return route (design 0028, B13)
        returns = None
    elif d == "sewer":
        if s.startswith("utility:"):
            returns = s
        elif s.startswith("reuse:"):  # back to the sewer of the plant whose effluent it takes
            returns = f"utility:{s.split(':', 1)[1]}"
        else:
            raise PlacementError(f"{where}: a return to the sewer needs a system: supply utility:<system> or "
                                 "reuse:<system>, or return utility:<system>")
    elif d == "stream" or d.startswith("stream:"):
        kind_, obj, more = _snap(r, ctx, middle, rules, "return", d, r.return_at)
        notes.extend(more)
        channel = channel or obj
        t["point_sources"].append({"name": f"{n}_out", kind_: obj})
        returns = f"swat:point_source:{n}_out"
    elif d == "ground":
        _needs(r, ctx, "MODFLOW 6", "a return to the ground")
        if fp is not None and fp.cells:
            cols = sorted(fp.cells)
            weights = [float(fp.cells[c] * ctx.cell_area[c]) for c in cols]
        elif site is not None and site.geom_type == "Point":
            col = ctx.column_at(site.x, site.y)
            if col is None:
                raise PlacementError(f"{where}: its point is outside the model grid")
            cols, weights = [col], [1.0]
        else:
            raise PlacementError(f"{where}: a return to the ground needs a location")
        if any(ctx.top[c] < 0 for c in cols):
            raise PlacementError(f"{where}: a return to the ground over a column with no active cell")
        t["ground"].append({"name": f"{n}_ground", "package": rules.ground_package, "add": True,
                            "cells": [[*ctx.cell(int(ctx.top[c]), c), w] for c, w in zip(cols, weights)]})
        returns = f"ground:{n}_ground"
        notes.append(f"return to the ground over {len(cols)} cell{'s' if len(cols) > 1 else ''}, top active layer, "
                     "by area [A]")
    else:
        _check_route(r, ctx, d, False, own_site)
        returns = d
    if fp is not None and r.impervious is None and not ctx.modflow6 and not ctx.swatplus:
        raise PlacementError(f"{where}: a footprint places wells, a return to the ground and SWAT+'s land, and this "
                             "run has neither MODFLOW 6 nor SWAT+; give impervious to make its land a SWMM site, or "
                             "leave the area out")
    user = {"name": n, "component": component, "withdrawal": withdrawal,
            **({"return": returns} if returns is not None else {})}
    config = r.config or (str(rules.config) if rules.config is not None else None)
    if config is not None:
        user["config"] = config
    station = r.station
    if station is None and ctx.swatplus and fp is not None and fp.hru_m2 and ctx.stations:
        big = max(fp.hru_m2, key=fp.hru_m2.get)
        station = ctx.stations.get(big)
        if station:
            notes.append(f"weather from SWAT+ station {station}, {big}'s (the HRU with the most land under it)")
    if station:
        user["forcing"] = {"source": "swatplus", "station": station}
    if r.phases is not None:
        user["phases"] = copy.deepcopy(r.phases)
    for k, v in {**rules.user, **r.user}.items():
        if k in ("name", "withdrawal", "return", "phases"):
            raise PlacementError(f"{where}: user key {k!r} is the placer's")
        if k == "forcing" and "forcing" in user and k not in r.user:
            continue  # the station found under the site wins over the rules' default
        user[k] = copy.deepcopy(v)
    t["users"].append(user)
    land_rows = []
    if r.land_uses:
        _needs(r, ctx, "SWAT+", "land uses by phase")
        land_rows = [(h, d, lu) for d, lu in r.land_uses for h in sorted(r.hrus)]
        notes.append("land use by phase on its HRUs " + ", ".join(sorted(r.hrus)) + " (each whole HRU): "
                     + ", ".join(f"{lu} from {d}" for d, lu in r.land_uses))
    return Placement(r, {k: v for k, v in t.items() if v}, fp, notes, wells, channel, middle, land_rows)


# ---------- bulk ----------

@dataclass
class Refusal:
    record: str
    reason: str


def place_all(records: list[Record], ctx: Context, rules: Rules | None = None
              ) -> tuple[list[Placement], list[Refusal]]:
    """Every record placed, and the ones refused with their reasons (one bad row doesn't stop the rest)."""
    out, refused, seen = [], [], set()
    for r in records:
        if r.name in seen:
            refused.append(Refusal(r.name, "a second record by this name"))
            continue
        seen.add(r.name)
        try:
            out.append(place(r, ctx, rules))
        except PlacementError as e:
            refused.append(Refusal(r.name, str(e)))
    return out, refused


def overlaps(placements: list[Placement], tolerance_m2: float = 1.0) -> list[tuple[str, str, float]]:
    """Pairs whose footprints overlap by more than ``tolerance_m2`` (m2): two users can't share land in one
    scenario."""
    out = []
    ps = [p for p in placements if p.footprint is not None and p.footprint.polygon is not None]
    for i, a in enumerate(ps):
        for b in ps[i + 1:]:
            if a.footprint.polygon.intersects(b.footprint.polygon):
                m2 = a.footprint.polygon.intersection(b.footprint.polygon).area * (
                    a.footprint.area_m2 / a.footprint.polygon.area)
                if m2 > tolerance_m2:
                    out.append((a.name, b.name, m2))
    return out


def scenario_set(placements: list[Placement], example: str | Path, name: str, *, by: str = "record",
                 description: str = "", warm_up: dict | None = None, run: dict | None = None,
                 compare: dict | None = None, combinations: list[dict] | None = None,
                 folder: str | Path | None = None, base: str | Path | None = None, land=None) -> dict:
    """A set of scenarios (the dict ``basinledger scenarios`` reads as TOML): one scenario per record
    (``by = "record"``), one per group (``by = "group"``; a record with none alone), or one for all (``by = "all"``,
    named ``name``). ``example`` (and ``folder``) are written relative to ``base``, the folder the set's file goes
    in. Records that share land in one scenario are refused. ``land`` (land.Land): the land of the records that
    change it (``impervious`` given), as SWMM sites; such a scenario runs from the run's first day (scenarios.py).
    Records with land uses by phase give a scenario a ``land_change`` schedule, written to
    ``<base>/<name>_land/<scenario>.csv``; it too runs from the run's first day."""
    import os
    base = Path(base).resolve() if base else None

    def rel(p):
        p = Path(p).resolve()
        return (p if base is None else Path(os.path.relpath(p, base))).as_posix()   # POSIX in the file on every OS

    changing = [p.name for p in placements if p.record.impervious is not None]
    if changing and land is None:
        raise ValueError(f"records {changing} change their land (impervious): give scenario_set land settings "
                         "(land.Land)")
    groups: dict[str, list[Placement]] = {}
    for p in placements:
        key = {"record": p.name, "group": p.record.group or p.name, "all": name}.get(by)
        if key is None:
            raise ValueError(f"by is record, group or all; got {by!r}")
        groups.setdefault(key, []).append(p)
    s = {"name": name, "description": description, "example": rel(example)}
    if folder is not None:
        s["folder"] = rel(folder)
    for k, v in (("warm_up", warm_up), ("run", run)):
        if v:
            s[k] = dict(v)
    if compare:
        s["compare"] = copy.deepcopy(compare)
    s["scenario"] = []
    for key, ps in groups.items():
        if not NAME.match(key):
            raise ValueError(f"scenario name {key!r}: lower case letters, digits and _, from a letter")
        clash = overlaps(ps)
        if clash:
            raise ValueError(f"scenario {key!r}: " + "; ".join(f"{a} and {b} share {m2:,.0f} m2" for a, b, m2 in clash))
        sc = {"name": key, "description": "; ".join(
            f"{p.name}: {p.tables['users'][0]['withdrawal']} to {p.tables['users'][0]['return']}" for p in ps)}
        for p in ps:
            for k, v in p.tables.items():
                sc.setdefault(k, []).extend(copy.deepcopy(v))
        if land is not None:
            parts, notes = land.scenario_parts([p for p in ps if p.record.impervious is not None], key)
            for k, v in parts.items():
                if isinstance(v, list):
                    sc.setdefault(k, []).extend(v)
                else:
                    sc[k] = v
            if notes:
                sc["description"] += "; " + "; ".join(notes)
        rows = sorted((r for p in ps for r in p.land_rows), key=lambda r: (r[1], r[0]))
        if rows:
            if base is None:
                raise ValueError(f"scenario {key!r}: records with land uses by phase write a schedule file; give base "
                                 "(the folder the set's file goes in)")
            path = base / f"{name}_land" / f"{key}.csv"
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["hru", "date", "land_use"])
                w.writerows([h, d.isoformat(), lu] for h, d, lu in rows)
            sc["land_change"] = rel(path)
        s["scenario"].append(sc)
    if combinations:
        s["combination"] = [dict(x) for x in combinations]
    return s


def dumps(s: dict) -> str:
    """A scenario set as TOML: top-level keys, [tables], then [[scenario]] with its arrays of tables."""
    from .phases import _toml, _toml_key
    lines = []
    for k, v in s.items():
        if not isinstance(v, (dict, list)) or (isinstance(v, list) and not any(isinstance(x, dict) for x in v)):
            lines.append(f"{_toml_key(k)} = {_toml(v)}")
    for k, v in s.items():
        if isinstance(v, dict):
            lines += ["", f"[{_toml_key(k)}]"] + [f"{_toml_key(a)} = {_toml(b)}" for a, b in v.items()]
    for k in ("scenario", "combination"):
        for sc in s.get(k, []):
            lines += ["", f"[[{k}]]"]
            lines += [f"{_toml_key(a)} = {_toml(b)}" for a, b in sc.items()
                      if not (isinstance(b, list) and b and isinstance(b[0], dict))]
            for a, b in sc.items():
                if isinstance(b, list) and b and isinstance(b[0], dict):
                    for x in b:
                        lines += ["", f"  [[{k}.{_toml_key(a)}]]"] + [f"  {_toml_key(kk)} = {_toml(vv)}"
                                                                     for kk, vv in x.items()]
    return "\n".join(lines) + "\n"


def write_set(s: dict, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(s))
    return path


def report(placements: list[Placement], refused: list[Refusal]) -> str:
    """A table of what was placed and refused, for a person to read."""
    rows = ["| record | supply | return | footprint, m2 | HRUs | wells | channel |", "|---|---|---|---|---|---|---|"]
    for p in placements:
        u = p.tables["users"][0]
        fp = p.footprint
        rows.append(f"| {p.name} | {u['withdrawal']} | {u['return']} | {f'{fp.area_m2:,.0f}' if fp else ''} | "
                    f"{len(fp.hru_m2) if fp else ''} | {len(p.well_cells)} | {p.channel or ''} |")
    out = "\n".join(rows)
    for p in placements:
        if p.notes:
            out += f"\n\n{p.name}:\n" + "\n".join(f"- {n}" for n in p.notes)
    if refused:
        out += "\n\nRefused:\n" + "\n".join(f"- {r.record}: {r.reason}" for r in refused)
    return out + "\n"

"""A block of a finished run's cells, written for Basinworks' block cutaway (Basinworks design 0009).

A block is a box of the MODFLOW 6 model's cells on one saved day: the land, the layers, the heads and the water's flow
through the cells, and, for a coupled run, SWAT+'s soil under each cell, its channels and reservoirs, the basin's water
balance, nitrate in recharge, and daily series from the ledger to play. ``extract`` reads a finished run folder (``mf6/``,
``swatplus/``, ``outputs/``) and its config, and writes the block file Basinworks reads (``block.json`` and
``block.npz``; the contract is Basinworks' ``basinworks/block.py``). It changes nothing in the run.

What comes from the run:

- **Groundwater** (``mf6/``): the grid, the day's heads, specific yield, and the saved face flows (FLOW-JA-FACE) turned
  into specific discharge at each cell centre: the mean of a cell's two opposite faces over the face's saturated area.
  The top face of layer 1 carries the cell's flows through the top (recharge, rivers, drains), so water leaving to a
  river leaves upward. Each cell's flows must balance (the largest residual is reported). The packages' roles come from
  the config: ``[groundwater_to_soil] package`` is the link up into SWAT+'s soil, ``[exchange] drains`` the springs,
  any other DRN package drains outside the surface model; every RIV package is a river. Structured grids with square
  cells only.
- **Who pumps where**: the config's ``[[wells]]``, each named.
- **SWAT+** (``swatplus/``), where the run has it: each cell's soil depth and percolation travel time (soils.sol, the
  HRUs' ground on the cells from ``[recharge] map``), the channels' mean flow, flow-weighted sediment, nitrate and total P
  over the years printed (channel_sd_yr.txt), their mean speed by Manning's equation in SWAT+'s bankfull rectangle
  [A], the network to the outlet (chandeg.con, reservoir.con), the reservoirs as MODFLOW 6 lake cells (``[exchange]
  lakes``), the basin's yearly water balance (basin_wb_yr.txt), the rain at the weather stations over the block, and
  nitrate in recharge by aquifer unit (aquifer_yr.txt through the routing units).
- **Daily series** (``outputs/``): each channel's exchange with the aquifer and each lake's (ledger.csv), the recharge
  handed to MODFLOW 6, and the modeled flow at the channels the run printed (series.csv).

What the modeller gives, in a spec file (TOML), since the run doesn't hold it: the box, the coordinate system, the
geometry (channel lines, the outline of the area the study is about, gages, observation wells), the gage chart's panels
with their observed data, the views to go to and the study's own words. See ``load_spec``.

Nothing is adjusted toward an expectation. Where the run didn't save something, the block doesn't have it, and the
page says so from the spec's notes.
"""

from __future__ import annotations

import json
import math
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

FORMAT = 1


# ------------------------------------------------------------------------------------------------- the spec


@dataclass
class Spec:
    run: Path
    config: Path
    out: Path
    box: tuple[int, int, int, int]          # first row, first column, rows, columns (row 0 is the north edge)
    model: str = "gwf"
    crs: str = ""                           # the grid's coordinate system, for geometry given in lon/lat
    origin: tuple[float, float] | None = None   # the grid's lower-left corner in that system; default from the grid
    geometry: dict = field(default_factory=dict)  # channels, zone, gages, wells: GeoJSON files; local = true for model metres
    min_order: int = 3                      # channels drawn: in the zone, or of this stream order and up
    outlet: str = ""                        # the channel tracers end at
    period: tuple[str, str] | None = None   # the days to play
    panels: list = field(default_factory=list)
    observed: Path | None = None            # observed flows for the panels: a CSV with date and one column per series
    dry: str = ""                           # a column of `observed` marking days to shade
    names: dict = field(default_factory=dict)   # a well's config name -> how the page names it
    title: str = "A block of the run, cut open"
    lead: str = ""
    text: dict = field(default_factory=dict)
    views: list = field(default_factory=list)
    vex: float | None = None
    cut_every: int = 5


def load_spec(path: str | Path) -> Spec:
    """A block spec. Paths are relative to the spec's folder.

        run = "runs/joint"                  # the finished run: mf6/, swatplus/, outputs/
        config = "basin.toml"               # the run's config
        out = "block"                       # the block folder to write
        box = [row0, col0, rows, columns]   # in the model's own rows and columns, row 0 the north edge
        crs = "EPSG:26918"; outlet = "cha1029"; period = ["2013-10-01", "2023-09-30"]
        title = "..."; lead = "..."; vex = 30
        [text]   day, zone, outlet, mean_years, period, soil_note, sed_note, no3_note, tp_note
        [geometry]   channels = "channels.geojson" (lines with "channel", optional "order" and "in_zone"); zone (a polygon);
                     gages (points with "name"); wells (points with "name", optional "label" and "deep"); local = false
        [names]   quarry_x = "the X quarry" (a well's config name, or its name without the trailing number)
        observed = "observed.csv"; dry = "dry_day"
        [[panels]]   title, log, clip, shade_dry, sim = {channel = weight}, obs = {column = weight}
        [[views]]    label, kind ("lake" with lake, or "pumping")
    """
    path = Path(path)
    base = path.parent
    with open(path, "rb") as f:
        s = tomllib.load(f)
    missing = [k for k in ("run", "config", "out", "box") if k not in s]
    if missing:
        raise ValueError(f"{path}: needs {', '.join(missing)}")
    geo = {k: (base / v if k != "local" else v) for k, v in s.get("geometry", {}).items()}
    return Spec(run=base / s["run"], config=base / s["config"], out=base / s["out"], box=tuple(int(x) for x in s["box"]),
                model=s.get("model", "gwf"), crs=s.get("crs", ""), origin=tuple(s["origin"]) if "origin" in s else None,
                geometry=geo, min_order=int(s.get("min_order", 3)), outlet=s.get("outlet", ""),
                period=tuple(s["period"]) if "period" in s else None, panels=s.get("panels", []),
                observed=base / s["observed"] if "observed" in s else None, dry=s.get("dry", ""), names=s.get("names", {}),
                title=s.get("title", Spec.title), lead=s.get("lead", ""), text=s.get("text", {}), views=s.get("views", []),
                vex=s.get("vex"), cut_every=int(s.get("cut_every", 5)))


def _config(path: Path) -> dict:
    """What the block needs from the run's config, with map paths resolved against the config's folder."""
    with open(path, "rb") as f:
        c = tomllib.load(f)
    base = path.parent
    ex = c.get("exchange", {})

    def m(x):
        return base / x if x else None

    return {"soil": c.get("groundwater_to_soil", {}).get("package", ""), "rivers": ex.get("package", "riv"),
            "rivers_map": m(ex.get("map")),
            "drains": (ex.get("drains") or {}).get("package", ""), "drains_map": m((ex.get("drains") or {}).get("map")),
            "lakes": (ex.get("lakes") or {}).get("package", ""), "lakes_map": m((ex.get("lakes") or {}).get("map")),
            "hru_map": m(c.get("recharge", {}).get("map") if str(c.get("recharge", {}).get("map", "")).endswith(".csv") else None),
            "model": c.get("modflow6", {}).get("model", "gwf"), "wells": c.get("wells", [])}


# ------------------------------------------------------------------------------------------------- groundwater


def groundwater(mf6: Path, model: str, box, roles: dict, kstpkper=None) -> dict:
    """The box's cells on one saved day (the last by default): grid, heads, specific yield, specific discharge and
    the flows by role, in m3/s (positive into the aquifer)."""
    import flopy
    from flopy.mf6.utils import get_structured_faceflows

    grb = flopy.mf6.utils.MfGrdFile(str(mf6 / f"{model}.dis.grb"))
    mg = grb.modelgrid
    top, botm = np.asarray(mg.top, float), np.asarray(mg.botm, float)
    nl, nr, nc = botm.shape
    delr, delc = np.asarray(mg.delr, float), np.asarray(mg.delc, float)
    if not (np.allclose(delr, delr[0]) and np.allclose(delc, delr[0])):
        raise ValueError("the block needs square cells of one size")
    dx = float(delr[0])
    idom = np.asarray(mg.idomain).reshape(botm.shape) if mg.idomain is not None else np.ones(botm.shape, int)
    cb = flopy.utils.CellBudgetFile(str(mf6 / f"{model}.cbc"), precision="double")
    kk = kstpkper or cb.get_kstpkper()[-1]
    hds = flopy.utils.HeadFile(str(mf6 / f"{model}.hds"))
    h = hds.get_data(kstpkper=kk)
    sim = flopy.mf6.MFSimulation.load(sim_ws=str(mf6), load_only=["dis", "sto", "riv"], verbosity_level=0)
    gwf = sim.get_model(model)
    sy = np.asarray(gwf.sto.sy.array, float).reshape(nl, nr, nc)
    frf, fff, flf = get_structured_faceflows(cb.get_data(text="FLOW-JA-FACE", kstpkper=kk)[0], grb_file=str(mf6 / f"{model}.dis.grb"))

    def cells(rec):
        a = np.zeros(nl * nr * nc)
        if rec.dtype.names and "node" in rec.dtype.names:
            np.add.at(a, rec["node"] - 1, rec["q"])
        else:
            a += np.asarray(rec, float).reshape(-1)
        return a.reshape(nl, nr, nc)  # m3/day, positive into the aquifer

    def where(rec):
        m = np.zeros(nl * nr * nc, bool)
        m[rec["node"] - 1] = True
        return m.reshape(nl, nr, nc).any(0)

    records = [r for r in cb.recordarray if (int(r["kstp"]) - 1, int(r["kper"]) - 1) == tuple(kk)]
    terms = {}
    for text in ("WEL", "RIV", "RCH", "STO-SS", "STO-SY", "DRN"):
        data = cb.get_data(text=text, kstpkper=kk)
        names = [r["paknam2"].decode().strip().lower() for r in records if r["text"].decode().strip() == text]
        terms[text] = list(zip(names or [""] * len(data), data, strict=False))
    zero = np.zeros((nl, nr, nc))
    pk = {t: sum((cells(d) for _, d in v), zero.copy()) for t, v in terms.items() if t != "DRN"}
    seep, soil, out, out_cells = zero.copy(), zero.copy(), zero.copy(), np.zeros((nr, nc), bool)
    for name, d in terms["DRN"]:
        if name == roles.get("soil"):
            soil += cells(d)
        elif name == roles.get("drains"):
            seep += cells(d)
        else:
            out += cells(d)
            out_cells |= where(d)
    net = np.zeros((nl, nr, nc))
    net[:, :, 1:] += frf[:, :, :-1]
    net -= frf
    net[:, 1:, :] += fff[:, :-1, :]
    net -= fff
    net[1:] += flf[:-1]
    net -= flf
    residual = float(np.abs(net + sum(pk.values()) + seep + soil + out).max())
    act = idom > 0
    hh = np.where(act & (np.abs(h) < 1e20), h, np.nan)
    tops = np.concatenate([top[None], botm[:-1]])
    thk = np.minimum(hh, tops) - botm
    thk = np.where(thk > 0, thk, np.nan)
    bc_top = pk["RCH"][0] + pk["RIV"][0] + seep[0] + soil[0] + out[0]
    left = np.zeros_like(frf)
    left[:, :, 1:] = frf[:, :, :-1]
    north = np.zeros_like(fff)
    north[:, 1:, :] = fff[:, :-1, :]
    above = np.zeros_like(flf)
    above[1:] = flf[:-1]
    above[0] = bc_top
    with np.errstate(all="ignore"):
        qx = (left + frf) / 2 / (dx * thk)
        qy = -(north + fff) / 2 / (dx * thk)
        qz = -(above + flf) / 2 / (dx * dx)
    for a in (qx, qy, qz):
        a[~np.isfinite(thk)] = np.nan
    # the river cells' own water level: the rivers' RIV package's input stage (the lowest where a cell has more than
    # one); a lake's RIV package has its own level, drawn with the lake
    stage = np.full((nr, nc), np.nan)
    for p in gwf.packagelist:
        if p.package_type == "riv" and p.package_name.lower() == roles.get("rivers", "riv"):
            data = p.stress_period_data.get_data(0)
            for r in (data if data is not None else []):
                _, i, j = r["cellid"]
                stage[i, j] = r["stage"] if np.isnan(stage[i, j]) else min(stage[i, j], r["stage"])
    r0, c0, nrb, ncb = box
    if r0 < 0 or c0 < 0 or r0 + nrb > nr or c0 + ncb > nc:
        raise ValueError(f"the box {box} isn't inside the grid's {nr} rows and {nc} columns")
    s2, s3 = (slice(r0, r0 + nrb), slice(c0, c0 + ncb)), (slice(None), slice(r0, r0 + nrb), slice(c0, c0 + ncb))
    d = 86400.0
    f32 = lambda a: np.asarray(a, np.float32)
    return {"dx": dx, "nrow": nr, "ncol": nc, "xoff": float(mg.xoffset or 0.0), "yoff": float(mg.yoffset or 0.0),
            "kstpkper": [int(x) for x in kk], "totim": float(hds.get_times()[hds.get_kstpkper().index(tuple(kk))]),
            "residual_m3d": residual, "stage_all": stage, "arrays": {
                "top": f32(top[s2]), "botm": f32(botm[s3]), "active": act[s3].astype(np.uint8), "head": f32(hh[s3]),
                "sy": f32(sy[s3]), "qx": f32(qx[s3]), "qy": f32(qy[s3]), "qz": f32(qz[s3]),
                "riv": f32(pk["RIV"][s3].sum(0) / d), "rch": f32(pk["RCH"][s3].sum(0) / d), "seep": f32(seep[s3].sum(0) / d),
                "soil": f32(soil[s3].sum(0) / d), "out": f32(out[s3].sum(0) / d), "wel": f32(pk["WEL"][s3] / d),
                "sto": f32((pk["STO-SS"] + pk["STO-SY"])[s3] / d), "out_cells": out_cells[s2].astype(np.uint8),
                "river_stage": f32(stage[s2])}}


# ------------------------------------------------------------------------------------------------- geometry


class _Place:
    """Model metres (from the grid's lower-left corner) and the box's cells, from lon/lat or model metres."""

    def __init__(self, spec: Spec, gw: dict):
        self.dx, self.nr = gw["dx"], gw["nrow"]
        self.r0, self.c0, self.nrb, self.ncb = spec.box
        self.local = bool(spec.geometry.get("local", False))
        self.origin = spec.origin or (gw["xoff"], gw["yoff"])
        self.crs = spec.crs
        self._tr = None

    def xy(self, lon, lat):
        """Lon/lat to model metres."""
        if self._tr is None:
            if not self.crs:
                raise ValueError("geometry in lon/lat needs the grid's crs in the spec")
            from pyproj import Transformer
            self._tr = Transformer.from_crs(4326, self.crs, always_xy=True)
        x, y = self._tr.transform(lon, lat)
        return x - self.origin[0], y - self.origin[1]

    def point(self, p):
        return tuple(p) if self.local else self.xy(*p)

    def cell(self, x, y):
        """Model metres to [column, row] in the box's cells, from its north-west corner."""
        return [round(x / self.dx - self.c0, 2), round(self.nr - y / self.dx - self.r0, 2)]

    def centres(self):
        cx = (self.c0 + np.arange(self.ncb) + 0.5) * self.dx
        cy = (self.nr - (self.r0 + np.arange(self.nrb)) - 0.5) * self.dx
        return np.meshgrid(cx, cy)


def _features(path) -> list[dict]:
    if not path:
        return []
    return json.loads(Path(path).read_text(encoding="utf-8")).get("features", [])


def _lines(geom) -> list:
    if geom["type"] == "LineString":
        return [geom["coordinates"]]
    if geom["type"] == "MultiLineString":
        return geom["coordinates"]
    return []


def _rings(geom) -> list:
    if geom["type"] == "Polygon":
        return geom["coordinates"]
    if geom["type"] == "MultiPolygon":
        return [r for poly in geom["coordinates"] for r in poly]
    return []


def zone_mask(place: _Place, path) -> np.ndarray:
    """The box's cells whose centres are inside the zone's outline (holes and all, by the even-odd rule)."""
    from matplotlib.path import Path as MPath

    X, Y = place.centres()
    pts = np.c_[X.ravel(), Y.ravel()]
    inside = np.zeros(len(pts), bool)
    for f in _features(path):
        for ring in _rings(f["geometry"]):
            inside ^= MPath(np.array([place.point(p) for p in ring])).contains_points(pts)
    return inside.reshape(place.nrb, place.ncb)


# ------------------------------------------------------------------------------------------------- SWAT+


def _table(path: Path, skip: int = 1):
    import pandas as pd

    return pd.read_csv(path, sep=r"\s+", skiprows=skip)


def soils(sw: Path) -> dict:
    """soils.sol: each soil's layers, with SWAT+'s percolation travel time per layer (soil_phys_init.f90): (saturation -
    field capacity) / Ksat, hours; saturation from porosity 1 - bd/2.65, field capacity awc + wilting point (0.4 clay
    bd / 100), both times the layer's thickness."""
    cols = ["dp", "bd", "awc", "soil_k", "carbon", "clay", "silt", "sand", "rock", "alb", "usle_k", "ec", "caco3", "ph"]
    out, lines, i = {}, (sw / "soils.sol").read_text().splitlines(), 2
    while i < len(lines):
        q = lines[i].split()
        if not q or lines[i].startswith(" "):
            i += 1
            continue
        nly = int(q[1])
        layers = [dict(zip(cols, map(float, lines[i + 1 + j].split()), strict=False)) for j in range(nly)]
        top_mm = 0.0
        for lay in layers:
            th = lay["dp"] - top_mm
            ul = (1 - lay["bd"] / 2.65) * th
            fc = (lay["awc"] + 0.4 * lay["clay"] * lay["bd"] / 100) * th
            lay["top"], lay["tt_h"] = top_mm, max(0.0, ul - fc) / lay["soil_k"] if lay["soil_k"] > 0 else float("nan")
            top_mm = lay["dp"]
        out[q[0]] = {"tex": q[6] if len(q) > 6 else "", "hyd": q[2], "dp_tot": float(q[3]), "layers": layers}
        i += 1 + nly
    return out


def manning_speed(q, width, slope, n) -> float:
    """Mean water speed (m/s) at flow q (m3/s) in a rectangle of the width, slope and roughness given, depth solved by
    bisection [A]."""
    if not (q > 0 and width > 0 and slope > 0 and n > 0):
        return float("nan")
    lo, hi = 1e-6, 50.0
    for _ in range(80):
        y = (lo + hi) / 2
        a = width * y
        if a * (a / (width + 2 * y)) ** (2 / 3) * slope ** 0.5 / n > q:
            hi = y
        else:
            lo = y
    return q / (width * (lo + hi) / 2)


def channels_table(sw: Path) -> dict:
    """Each channel's mean outflow and flow-weighted concentrations over the years channel_sd_yr.txt printed, its
    bankfull rectangle and length, and the network (channel -> next channel, through reservoirs)."""
    lines = (sw / "channel_sd_yr.txt").read_text().splitlines()
    h = lines[1].split()
    ix = {k: h.index(k) for k in ("name", "flo_out", "sed_out", "no3_out", "sedp_out", "solp_out", "yr")}
    q, acc, years = {}, {}, set()
    for ln in lines[3:]:
        r = ln.split()
        if len(r) <= max(ix.values()):
            continue
        years.add(r[ix["yr"]])
        q.setdefault(r[ix["name"]], []).append(float(r[ix["flo_out"]]))
        a = acc.setdefault(r[ix["name"]], [0.0, 0.0, 0.0, 0.0])
        vol = float(r[ix["flo_out"]]) * 86400 * 365.25
        a[0] += vol
        a[1] += float(r[ix["sed_out"]])
        a[2] += float(r[ix["no3_out"]])
        a[3] += float(r[ix["sedp_out"]]) + float(r[ix["solp_out"]])
    qmean = {k: float(np.mean(v)) for k, v in q.items()}
    conc = {k: (v[1] * 1e6 / v[0], v[2] * 1e3 / v[0], v[3] * 1e3 / v[0]) for k, v in acc.items() if v[0] > 0}
    hy = {}
    for ln in (sw / "hyd-sed-lte.cha").read_text().splitlines()[2:]:
        r = ln.split()
        if len(r) > 7:
            hy[r[0]] = (float(r[2]), float(r[3]), float(r[4]), float(r[6]), float(r[5]) * 1000)  # width, depth, slope, n, length m
    cl = _table(sw / "channel-lte.cha")
    shape = {nm: hy[hc] for nm, hc in zip(cl["name"], cl["cha_hyd"], strict=True) if hc in hy}
    speed = {nm: manning_speed(qmean[nm], s[0], s[2], s[3]) for nm, s in shape.items() if nm in qmean}
    c = _table(sw / "chandeg.con")
    ids = {int(r.id): r["name"] for _, r in c.iterrows()}
    down = {r["name"]: ids.get(int(r.obj_id)) for _, r in c.iterrows() if r.out_tot > 0 and r.obj_typ == "sdc"}
    res_down, to_res, res_xy = {}, {}, {}
    if (sw / "reservoir.con").is_file():
        rc = _table(sw / "reservoir.con")
        rid = {int(r.id): r["name"] for _, r in rc.iterrows()}
        res_down = {r["name"]: ids.get(int(r.obj_id)) for _, r in rc.iterrows() if r.out_tot > 0 and r.obj_typ == "sdc"}
        to_res = {r["name"]: rid.get(int(r.obj_id)) for _, r in c.iterrows() if r.out_tot > 0 and r.obj_typ == "res"}
        res_xy = {r["name"]: (float(r.lon), float(r.lat)) for _, r in rc.iterrows()}
    ups = {}
    for k, d in down.items():
        ups.setdefault(d, []).append(k)
    for k, r in to_res.items():
        if res_down.get(r):
            ups.setdefault(res_down[r], []).append(k)
    qin = {k: sum(qmean.get(u, 0.0) for u in v) for k, v in ups.items()}
    return {"qmean": qmean, "conc": conc, "shape": shape, "speed": speed, "down": down, "res_down": res_down, "to_res": to_res,
            "res_xy": res_xy, "qin": qin, "years": sorted(years)}


def water_balance(sw: Path) -> dict | None:
    """The basin's yearly SWAT+ water balance (basin_wb_yr.txt), mean of the years printed, mm a year."""
    p = sw / "basin_wb_yr.txt"
    if not p.is_file():
        return None
    lines = p.read_text().splitlines()
    h = lines[1].split()
    rows = [ln.split() for ln in lines[3:] if ln.split()]
    keys = ["precip", "et", "ecanopy", "eplant", "esoil", "pet", "surq_gen", "latq", "perc", "wateryld", "qtile"]
    out = {k: round(float(np.mean([float(r[h.index(k)]) for r in rows])), 1) for k in keys if k in h}
    out["years"] = f"{rows[0][h.index('yr')]}-{rows[-1][h.index('yr')]}"
    return out


def stations(sw: Path, place: _Place):
    """The weather stations (sta*.pcp) some cell of the box has as its nearest, with their model position and daily
    rain: (names, xy, [{date: mm}], each cell's index into them)."""
    import datetime as dt

    names, xy, rain = [], [], []
    for f in sorted(sw.glob("sta*.pcp")):
        lines = f.read_text().splitlines()
        la, lo = map(float, lines[2].split()[2:4])
        x, y = place.xy(lo, la)
        s = {}
        for ln in lines[3:]:
            q = ln.split()
            if len(q) >= 3:
                s[(dt.date(int(q[0]), 1, 1) + dt.timedelta(days=int(q[1]) - 1)).isoformat()] = float(q[2])
        names.append(f.stem)
        xy.append((x, y))
        rain.append(s)
    if not names:
        return [], np.zeros((0, 2)), [], None
    xy = np.array(xy)
    X, Y = place.centres()
    nearest = np.argmin((X.ravel()[:, None] - xy[None, :, 0]) ** 2 + (Y.ravel()[:, None] - xy[None, :, 1]) ** 2, axis=1)
    used = sorted(set(nearest.tolist()))
    index = np.searchsorted(used, nearest).reshape(place.nrb, place.ncb)
    return [names[k] for k in used], xy[used], [rain[k] for k in used], index


def nitrate_in_recharge(sw: Path, hru_cells) -> tuple[dict, dict] | tuple[None, None]:
    """Nitrate-N SWAT+ sent down with recharge, by aquifer unit: no3_rchg (kg/ha) over rchrg (mm), summed over the years
    printed (aquifer_yr.txt), x 100 for mg/L; each HRU reaches its unit through its routing unit (rout_unit.def and .ele,
    rout_unit.con's rhg link). Returns (HRU -> mg/L, statistics)."""
    if not (sw / "aquifer_yr.txt").is_file():
        return None, None
    import pandas as pd

    cols = ["jday", "mon", "day", "yr", "unit", "gis_id", "name", "flo", "dep_wt", "stor", "rchrg", "seep", "revap", "no3_st", "minp", "orgn", "orgp", "no3_rchg", "no3_loss", "no3_lat", "no3_seep", "flo_cha", "flo_res", "flo_ls"]
    aq = pd.read_csv(sw / "aquifer_yr.txt", sep=r"\s+", skiprows=3, names=cols)
    ag = aq.groupby("name")[["rchrg", "no3_rchg", "no3_lat", "minp"]].sum()
    ag = ag[ag.rchrg > 0]
    by_unit = (100 * ag.no3_rchg / ag.rchrg).to_dict()
    aqn = {int(ln.split()[0]): ln.split()[1] for ln in (sw / "aquifer.con").read_text().splitlines()[2:] if ln.split()}
    rtu_aq = {}
    for ln in (sw / "rout_unit.con").read_text().splitlines()[2:]:
        q = ln.split()
        for g in range(13, len(q) - 3, 4):
            if q[g] == "aqu" and q[g + 2] == "rhg":
                rtu_aq[q[1]] = aqn[int(q[g + 1])]
    ele = {int(ln.split()[0]): int(ln.split()[3]) for ln in (sw / "rout_unit.ele").read_text().splitlines()[2:] if ln.split()}
    hc = _table(sw / "hru.con")
    hru_name = dict(zip(hc["id"], hc["name"], strict=True))
    hru_unit = {}
    for ln in (sw / "rout_unit.def").read_text().splitlines()[2:]:
        q = ln.split()
        if len(q) < 4:
            continue
        v = [int(x) for x in q[3:]]
        el = []
        for k, x in enumerate(v):
            if x < 0:
                el.extend(range(v[k - 1] + 1, -x + 1))
            else:
                el.append(x)
        for e in el:
            if e in ele:
                hru_unit[hru_name[ele[e]]] = rtu_aq.get(q[1])
    vals = np.array(list(by_unit.values()))
    hl = float((sw / "aquifer.aqu").read_text().splitlines()[2].split()[15]) if (sw / "aquifer.aqu").is_file() else None
    stats = {"units": len(by_unit), "median": round(float(np.median(vals)), 2), "p10": round(float(np.percentile(vals, 10)), 2),
             "p90": round(float(np.percentile(vals, 90)), 2), "to_streams_kg_ha": round(float(ag.no3_lat.sum()), 3),
             "minp": round(float(ag.minp.sum()), 3), "hl_days": hl}
    return {h: by_unit.get(u) for h, u in hru_unit.items() if u in by_unit}, stats


def _cell_map(path, r0, c0, nrb, ncb):
    import pandas as pd

    m = pd.read_csv(path)
    return m[(m.row >= r0) & (m.row < r0 + nrb) & (m.col >= c0) & (m.col < c0 + ncb)].copy()


def _riv_stages(mf6: Path, package_file: str) -> dict:
    """A RIV-style package file's cells and stages (layer row col stage cond rbot, 1-based), from its text."""
    out = {}
    p = mf6 / package_file
    if not p.is_file():
        return out
    for ln in p.read_text().splitlines():
        q = ln.split()
        if len(q) >= 6 and q[0].isdigit():
            out[(int(q[1]) - 1, int(q[2]) - 1)] = float(q[3])
    return out


# ------------------------------------------------------------------------------------------------- the block


def extract(spec: Spec) -> Path:
    """Write the block folder for a spec; returns it."""
    import pandas as pd

    cfg = _config(spec.config)
    model = spec.model or cfg["model"]
    mf6, sw, outputs = spec.run / "mf6", spec.run / "swatplus", spec.run / "outputs"
    gw = groundwater(mf6, model, spec.box, cfg)
    if gw["residual_m3d"] > 1e-3:
        raise ValueError(f"the saved flows don't balance cell by cell (largest residual {gw['residual_m3d']:.2e} m3/day)")
    a = gw["arrays"]
    place = _Place(spec, gw)
    r0, c0, nrb, ncb = spec.box
    zone = zone_mask(place, spec.geometry.get("zone")) if spec.geometry.get("zone") else np.zeros((nrb, ncb), bool)
    a["zone"] = zone.astype(np.uint8)
    names = {k: v for k, v in spec.names.items()}
    pump_names = []
    for w in cfg["wells"]:
        cell = w.get("cell")
        if not cell or len(cell) != 3:
            continue
        k, rr, cc = cell
        if r0 <= rr < r0 + nrb and c0 <= cc < c0 + ncb:
            raw = w.get("name", "")
            base = raw.rstrip("0123456789").rstrip("_")    # a user's numbered wells: quarry_x_1, quarry_x_2
            pump_names.append({"k": int(k), "r": int(rr - r0), "c": int(cc - c0),
                               "who": names.get(raw) or names.get(base) or base.replace("_", " ")})
    meta = {"format": FORMAT, "dx": gw["dx"], "nlay": int(a["botm"].shape[0]), "cut_every": spec.cut_every, "title": spec.title,
            "lead": spec.lead, "text": spec.text, "views": spec.views, "pump_names": pump_names,
            "source": {"run": str(spec.run), "kstpkper": gw["kstpkper"], "totim": gw["totim"],
                       "cell_balance_residual_m3d": gw["residual_m3d"], "box": list(spec.box)}}
    if spec.vex:
        meta["vex"] = spec.vex
    meta["gages"] = [{"name": f["properties"]["name"], "c": place.cell(*place.point(f["geometry"]["coordinates"]))}
                     for f in _features(spec.geometry.get("gages"))]
    meta["wells"] = [{"name": f["properties"]["name"], "deep": bool(f["properties"].get("deep", False)),
                      **({"label": f["properties"]["label"]} if f["properties"].get("label") else {}),
                      "c": place.cell(*place.point(f["geometry"]["coordinates"]))} for f in _features(spec.geometry.get("wells"))]

    if sw.is_dir() and (sw / "chandeg.con").is_file():
        ch = channels_table(sw)
        # soils under each cell: each HRU's profile, weighted by its ground in the cell; the cell's main HRU's soil and travel time
        if cfg["hru_map"] and cfg["hru_map"].is_file() and (sw / "soils.sol").is_file():
            so = soils(sw)
            hd = _table(sw / "hru-data.hru", 1)
            soil_of = dict(zip(hd["name"], hd["soil"].astype(str), strict=True))
            hm = _cell_map(cfg["hru_map"], r0, c0, nrb, ncb)
            hm["dp"] = hm.object.map(lambda o: so[soil_of[o]]["dp_tot"] / 1000.0 if soil_of.get(o) in so else np.nan)
            hm = hm[hm.dp.notna()]
            hm["w"] = hm.dp * hm.area_m2
            g = hm.groupby(["row", "col"])[["w", "area_m2"]].sum()
            depth = np.full((nrb, ncb), np.nan)
            depth[g.index.get_level_values(0) - r0, g.index.get_level_values(1) - c0] = g.w / g.area_m2
            dom = hm.loc[hm.groupby(["row", "col"]).area_m2.idxmax()]
            used = sorted({soil_of[o] for o in dom.object})
            sidx = {n: k for k, n in enumerate(used)}
            index, hours = np.full((nrb, ncb), np.nan), np.full((nrb, ncb), np.nan)
            for rr, cc, o in zip(dom.row, dom.col, dom.object, strict=True):
                s = soil_of[o]
                index[rr - r0, cc - c0] = sidx[s]
                hours[rr - r0, cc - c0] = sum(lay["tt_h"] for lay in so[s]["layers"])
            a.update(soil_depth=depth.astype(np.float32), soil_index=index.astype(np.float32), soil_hours=hours.astype(np.float32))
            meta["soils"] = [{"name": n, "tex": so[n]["tex"], "hyd": so[n]["hyd"],
                              "layers": [[round(lay["top"] / 1000, 3), round(lay["dp"] / 1000, 3), round(lay["soil_k"], 2),
                                          round(lay["clay"], 1), round(lay["sand"], 1), round(lay["tt_h"], 2)]
                                         for lay in so[n]["layers"]]} for n in used]
            hru_no3, no3_stats = nitrate_in_recharge(sw, None)
            if hru_no3:
                hm["no3"] = hm.object.map(hru_no3)
                hn = hm[hm.no3.notna()].copy()
                hn["wn"] = hn.no3 * hn.area_m2
                gn = hn.groupby(["row", "col"])[["wn", "area_m2"]].sum()
                no3 = np.full((nrb, ncb), np.nan)
                no3[gn.index.get_level_values(0) - r0, gn.index.get_level_values(1) - c0] = gn.wn / gn.area_m2
                a["no3"] = no3.astype(np.float32)
                meta["no3_stats"] = no3_stats | {"box_median": round(float(np.nanmedian(no3)), 2)}
        # which channel each river and drain cell feeds (the largest mean flow where a cell has more than one)
        drawn_ids = set()
        cha = {}
        for key, mp in (("river_channel", cfg["rivers_map"]), ("drain_channel", cfg["drains_map"])):
            if mp and mp.is_file():
                m = _cell_map(mp, r0, c0, nrb, ncb)
                m["q"] = m.object.map(ch["qmean"]).fillna(0)
                cha[key] = m.sort_values("q").groupby(["row", "col"]).tail(1)
                drawn_ids |= set(cha[key].object)
        ids = sorted(drawn_ids)
        ix = {k: i for i, k in enumerate(ids)}
        for key, best in cha.items():
            arr = np.full((nrb, ncb), np.nan)
            arr[best.row.to_numpy() - r0, best.col.to_numpy() - c0] = best.object.map(ix).to_numpy()
            a[key] = arr.astype(np.float32)
        meta["channel_ids"] = ids
        # lakes: the reservoirs' footprints as lake cells at a fixed stage, each matched to its reservoir by location
        lakes, lake = [], np.zeros((nrb, ncb), np.uint8)
        if cfg["lakes_map"] and cfg["lakes_map"].is_file():
            lst = _riv_stages(mf6, f"{model}.{cfg['lakes']}")
            lkm = pd.read_csv(cfg["lakes_map"])
            rres = [(nm, *place.xy(*xy)) for nm, xy in ch["res_xy"].items()] if ch["res_xy"] and spec.crs else []
            hyr = _table(sw / "hydrology.res").set_index("name") if (sw / "hydrology.res").is_file() else None
            for obj, g in lkm.groupby("object"):
                cells = [(int(ra) - r0, int(cb) - c0) for ra, cb in zip(g.row, g.col, strict=True)
                         if r0 <= ra < r0 + nrb and c0 <= cb < c0 + ncb]
                if not cells:
                    continue
                mr, mc = g.row.mean(), g.col.mean()
                best = min(rres, key=lambda t: (place.nr - t[2] / place.dx - mr) ** 2 + (t[1] / place.dx - mc) ** 2) if rres else None
                res = best[0] if best else obj
                off = round(float(np.hypot(place.nr - best[2] / place.dx - mr, best[1] / place.dx - mc)), 1) if best else None
                st = [lst[(int(ra), int(cb))] for ra, cb in zip(g.row, g.col, strict=True) if (int(ra), int(cb)) in lst]
                for ra, cb in cells:
                    lake[ra, cb] = len(lakes) + 1
                lakes.append({"ch": obj, "res": res, "stage": round(float(np.median(st)), 2) if st else None, "cells": len(g),
                              "in_box": len(cells), "off_cells": off,
                              "area_ha": round(float(hyr.loc[res, "area_ps"]), 1) if hyr is not None and res in hyr.index else None,
                              "vol_ps": round(float(hyr.loc[res, "vol_ps"]), 1) if hyr is not None and res in hyr.index else None,
                              "out": ch["res_down"].get(res)})
        if lakes:
            a["lake"] = lake
        meta["lakes"] = lakes
        # channel lines: in the zone, or of the stream order given and up; each part run downstream
        chans = []
        for f in _features(spec.geometry.get("channels")):
            pr = f["properties"]
            cid, order = pr.get("channel"), int(pr.get("order", 1) or 1)
            if cid is None:
                continue
            parts = [[place.cell(*place.point(p)) for p in line] for line in _lines(f["geometry"]) if len(line) > 1]
            in_zone = pr.get("in_zone")
            if in_zone is None:
                in_zone = any(0 <= int(x) < ncb and 0 <= int(y) < nrb and zone[int(y), int(x)] for p in parts for x, y in p)
            if not (in_zone or order >= spec.min_order):
                continue
            parts = [p for p in parts if any(0 <= x <= ncb and 0 <= y <= nrb for x, y in p)]
            if not parts:
                continue
            chans.append({"id": cid, "o": order, "lower": bool(in_zone), "in_zone": bool(in_zone), "parts": parts})
        top = a["top"]

        def elev(x, y):
            i, j = int(x), int(y)
            return float(top[j, i]) if 0 <= i < ncb and 0 <= j < nrb else None

        geo = {c["id"]: c["parts"] for c in chans}

        def near(pt, lines):
            return min(min(math.hypot(pt[0] - q[0], pt[1] - q[1]) for q in ln) for ln in lines)

        out_ch = []
        for c in chans:
            dn = ch["down"].get(c["id"])
            parts = []
            for p in c["parts"]:
                if dn and dn in geo:
                    rev = near(p[0], geo[dn]) < near(p[-1], geo[dn])
                else:
                    e0, e1 = elev(*p[0]), elev(*p[-1])
                    rev = e0 is not None and e1 is not None and e0 < e1
                parts.append(p[::-1] if rev else p)
            conc = ch["conc"].get(c["id"], (float("nan"),) * 3)
            sh = ch["shape"].get(c["id"])
            out_ch.append({"id": c["id"], "o": c["o"], "hy": [sh[0], sh[2], sh[3]] if sh else None, "lower": c["lower"],
                           "in_zone": c["in_zone"], "q": round(ch["qmean"].get(c["id"], float("nan")), 4),
                           "v": round(ch["speed"].get(c["id"], float("nan")), 3), "qi": round(ch["qin"].get(c["id"], 0.0), 4),
                           "sed": round(conc[0], 1), "no3": round(conc[1], 3), "tp": round(conc[2], 3), "p": parts})
        # the network below every drawn channel and river cell, to the outlet: next object, length, speed, reservoir
        net, todo = {}, [c["id"] for c in out_ch] + ids
        while todo:
            k = todo.pop()
            if k in net:
                continue
            r = ch["to_res"].get(k)
            nxt = None if k == spec.outlet else (ch["res_down"].get(r) if r else ch["down"].get(k))
            sh = ch["shape"].get(k)
            net[k] = [nxt, round(sh[4], 1) if sh else float("nan"), round(ch["speed"].get(k, float("nan")), 3), r]
            if nxt:
                todo.append(nxt)
        meta.update(channels=out_ch, net=net, outlet=spec.outlet or None, wb=water_balance(sw))
        # the month of rain before the saved day, at the stations over the block
        _, _, rain, near = stations(sw, place) if spec.crs else ([], np.zeros((0, 2)), [], None)
        day = _saved_day(spec, gw, outputs)
        if day and rain:
            import datetime as dt

            d1 = dt.date.fromisoformat(day)
            month = [(d1 - dt.timedelta(days=k)).isoformat() for k in range(29, -1, -1)]
            vals = [[s.get(d) for s in rain] for d in month]
            meta["rain"] = [{"date": d, "mean": round(float(np.mean([x for x in v if x is not None])), 2),
                             "max": round(float(np.max([x for x in v if x is not None])), 2), "n": len([x for x in v if x is not None])}
                            for d, v in zip(month, vals, strict=True) if any(x is not None for x in v)]
        # daily series to play
        if spec.period and (outputs / "ledger.csv").is_file():
            _daily(spec, meta, a, outputs, out_ch, lakes, net, near, rain, place, ch["years"])
    spec.out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(spec.out / "block.npz", **a)
    (spec.out / "block.json").write_text(json.dumps(_no_nan(meta), separators=(",", ":")) + "\n", encoding="utf-8")
    return spec.out


def _saved_day(spec: Spec, gw: dict, outputs: Path) -> str | None:
    """The saved day as a date: the ledger's day at the heads' time."""
    import pandas as pd

    p = outputs / "ledger.csv"
    if not p.is_file():
        return None
    dates = pd.read_csv(p, usecols=["date"])["date"].tolist()
    k = round(gw["totim"]) - 1
    return dates[k] if 0 <= k < len(dates) else dates[-1]


def _daily(spec, meta, a, outputs, chans, lakes, net, near, rain, place, years):
    import pandas as pd

    days = pd.date_range(*spec.period)
    head = pd.read_csv(outputs / "ledger.csv", nrows=0).columns
    want = [c["id"] for c in chans]
    have = [c for c in want if f"exchange:{c}:to_stream" in head]
    cols = [f"exchange:{c}:{k}" for c in have for k in ("to_stream", "seepage") if f"exchange:{c}:{k}" in head]
    lk = [f"exchange:{lake['ch']}:{k}" for lake in lakes for k in ("lakes", "lake_stage_lowered_m")
          if f"exchange:{lake['ch']}:{k}" in head]
    rch = ["recharge:received"] if "recharge:received" in head else []
    L = pd.read_csv(outputs / "ledger.csv", usecols=["date", *cols, *lk, *rch], parse_dates=["date"]).set_index("date").reindex(days)
    ex = np.stack([(L[f"exchange:{c}:to_stream"].fillna(0) - (L[f"exchange:{c}:seepage"].fillna(0) if f"exchange:{c}:seepage" in L
                                                               else 0)).to_numpy() / 86400.0 for c in have]) if have else np.zeros((0, len(days)))
    a["daily_exchange"] = ex.astype(np.float32)
    daily = {"start": str(days[0].date()), "n": len(days), "channels": have, "panels": [], "dry": []}
    if rain:
        r = np.array([[s.get(str(d.date()), np.nan) for d in days] for s in rain], float)
        a["daily_rain"] = r.astype(np.float32)
        a["daily_station"] = near.astype(np.uint8 if len(rain) < 256 else np.uint16)
    if rch:
        v = L["recharge:received"].to_numpy(float)
        a["daily_recharge_ratio"] = (v / np.nanmean(v)).astype(np.float32)
        daily["recharge_mean"] = float(np.nanmean(v))
    if lakes and lk:
        a["daily_lake_exchange"] = np.stack([L.get(f"exchange:{lake['ch']}:lakes", pd.Series(0.0, index=days)).fillna(0).to_numpy() / 86400.0
                                             for lake in lakes]).astype(np.float32)
        a["daily_lake_lowered"] = np.stack([L.get(f"exchange:{lake['ch']}:lake_stage_lowered_m", pd.Series(0.0, index=days)).fillna(0).to_numpy()
                                            for lake in lakes]).astype(np.float32)
    series = outputs / "series.csv"
    if series.is_file():
        S = pd.read_csv(series, parse_dates=["date"]).set_index("date")
        gq = [c.split(":", 1)[1] for c in S if c.startswith("flow:")]
        if gq:
            G = S[[f"flow:{g}" for g in gq]].reindex(days)
            # each gage channel's flow over its mean across the years the channels' means cover [A]
            M = (S[[f"flow:{g}" for g in gq]].loc[f"{years[0]}-01-01":f"{years[-1]}-12-31"] if years else S[[f"flow:{g}" for g in gq]]).mean()
            a["daily_flow_ratio"] = np.nan_to_num((G / M.to_numpy()).to_numpy().T, nan=1.0).astype(np.float32)
            daily["gage_channels"] = gq
            daily["outlet_gage"] = spec.outlet or None
            gi = {g: k for k, g in enumerate(gq)}
            for c in chans:   # the nearest gage channel downstream
                k, seen = c["id"], set()
                c["g"] = None
                while k and k not in seen:
                    if k in gi:
                        c["g"] = gi[k]
                        break
                    seen.add(k)
                    k = net.get(k, [None])[0]
        obs = pd.read_csv(spec.observed, parse_dates=["date"]).set_index("date").reindex(days) if spec.observed else None
        for p in spec.panels:
            sim = sum(w * S[f"flow:{c}"].reindex(days) for c, w in p.get("sim", {}).items())
            ob = sum(w * obs[c] for c, w in p.get("obs", {}).items()) if obs is not None and p.get("obs") else None
            fl = lambda s: [None if not math.isfinite(v) else round(float(v), 3) for v in s.to_numpy(float)]
            daily["panels"].append({k: p[k] for k in ("title", "log", "clip", "shade_dry") if k in p}
                                   | {"sim": fl(sim), "obs": fl(ob) if ob is not None else [None] * len(days)})
        if obs is not None and spec.dry and spec.dry in obs:
            daily["dry"] = [int(v) if math.isfinite(v) else 0 for v in obs[spec.dry].to_numpy(float)]
    meta["daily"] = daily


def _no_nan(x):
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _no_nan(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_no_nan(v) for v in x]
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating,)):
        return _no_nan(float(x))
    return x

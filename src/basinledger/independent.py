"""Independent checks before calibration, for any basin in the conterminous United States (design.md, "Checks
before calibration"). A calibration fits what it is given; these say whether the build is near the truth before it
does, from estimates made apart from the study's models and data.

- **ET against USGS SSEBop** (Senay and others 2013): the Operational Simplified Surface Energy Balance model's
  annual actual ET from MODIS (about 1 km, 2000 onward) over the basin, beside SWAT+'s ET over its land and lakes
  (``calibration.swatplus_et``), by calendar year. SSEBop is itself a model (satellite land-surface temperature with
  a simplified energy balance); its error against flux towers is of the order of 10-25% on annual totals in humid
  regions, so it is a check, or a loosely weighted target, not the truth [A].
- **Boundary heads against USGS's national water table** (Zell and Sanford 2020, data release
  doi:10.5066/P91LFFN1): the steady-state MODFLOW 6 model of the surficial groundwater system, depth to water on a
  250 m grid calibrated to long-term well levels and to perennial streams and wetlands. Where a model's boundary
  takes outside heads (a general-head boundary toward the regional water table, say), the national water table on
  the same cells, and whether it falls outward from the domain's edge, by side of the basin. A single-layer national
  model ties the water table closely to land surface and is likely too shallow on sandy uplands; well records
  cluster in valleys and many wells are screened deep. Neither is the truth: the check says where they disagree.

Downloads go to a cache folder the caller names and are fetched only when asked (``fetch=True``); without it a missing
file is an error that says what to fetch. Reading the rasters needs the checks extra (``pip install basinledger[checks]``: rasterio, shapely, pyproj).
"""

from __future__ import annotations

import io
import json
import urllib.request
import zipfile
from pathlib import Path

import numpy as np

SSEBOP_URL = ("https://edcintl.cr.usgs.gov/downloads/sciweb1/shared/uswem/web/conus/eta/modis_eta/yearly/downloads/"
              "y{year}.zip")
ZELL2020_ITEM = "https://www.sciencebase.gov/catalog/item/631405c5d34e36012efa3190"  # doi:10.5066/P91LFFN1
ZELL2020_FILE = "Output_CONUS_trans_dtw.zip"  # 918 MB
ZELL2020_DTW = "Output_CONUS_trans_dtw/conus_MF6_SS_Unconfined_250_dtw.tif"
# the national model's projection: the conterminous U.S. Albers on WGS 84, read as NAD83 Albers (EPSG:5070); the two
# datums differ by about a metre [A]
ZELL2020_CRS = "EPSG:5070"


def _download(url: str, to: Path, timeout: int = 600) -> Path:
    to.parent.mkdir(parents=True, exist_ok=True)
    part = to.with_name(to.name + ".part")
    with urllib.request.urlopen(url, timeout=timeout) as r, open(part, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    part.replace(to)
    return to


def _item_files(item: str) -> dict[str, str]:
    """A ScienceBase item's files: name -> download link, as the item lists them now."""
    with urllib.request.urlopen(f"{item}?format=json", timeout=60) as r:
        return {f["name"]: f["url"] for f in json.load(r).get("files", [])}


def _need(path: Path, what: str, fetch: bool, get) -> Path:
    if path.exists():
        return path
    if not fetch:
        raise FileNotFoundError(f"{path}: {what} isn't in the cache; fetch it (fetch=True) or put it there")
    return get()


# ---------- ET: SSEBop ----------

def ssebop_year(year: int, cache: str | Path, fetch: bool = False) -> Path:
    """SSEBop's annual ET for ``year`` (``y<year>.zip``, one GeoTIFF of mm) in ``cache``, from USGS EROS."""
    z = Path(cache) / "ssebop" / f"y{year}.zip"
    return _need(z, f"SSEBop's {year}", fetch, lambda: _download(SSEBOP_URL.format(year=year), z))


def ssebop_basin_mean(year: int, shapes, crs, cache: str | Path, fetch: bool = False) -> tuple[float, list[float]]:
    """SSEBop's annual ET over the basin, mm: the mean of two masks of its pixels, those whose centers are inside
    the basin and those it touches, which bound a share-weighted mean; returns (mean, [centers, touched]).
    ``shapes``: the basin's polygons (shapely), in ``crs`` (anything pyproj reads, e.g. "EPSG:5070")."""
    import rasterio
    from pyproj import Transformer
    from rasterio.mask import mask
    from shapely.ops import transform
    with zipfile.ZipFile(ssebop_year(year, cache, fetch)) as zf:
        data = zf.read(next(n for n in zf.namelist() if n.endswith(".tif")))
    with rasterio.MemoryFile(io.BytesIO(data)) as mf, mf.open() as src:
        to = Transformer.from_crs(crs, src.crs, always_xy=True).transform
        geoms = [transform(to, g) for g in shapes]
        out = []
        for touched in (False, True):
            arr, _ = mask(src, geoms, crop=True, all_touched=touched, filled=False)
            a = np.ma.masked_invalid(arr[0].astype(float))
            if src.nodata is not None:
                a = np.ma.masked_equal(a, src.nodata)
            if a.count() == 0:
                raise ValueError(f"SSEBop {year}: no pixels inside the basin (check the shapes' CRS)")
            out.append(float(a.mean()))
    return float(np.mean(out)), out


def ssebop_series(years, shapes, crs, cache: str | Path, fetch: bool = False, store: str | Path | None = None
                  ) -> dict[int, float]:
    """SSEBop's basin mean by calendar year, mm. ``store``: a JSON file keeping the means computed (by year), so
    each year's raster is read once."""
    have = {}
    if store and Path(store).exists():
        have = {int(k): float(v) for k, v in json.loads(Path(store).read_text()).items()}
    for y in years:
        if y not in have:
            have[y] = ssebop_basin_mean(y, shapes, crs, cache, fetch)[0]
    if store:
        Path(store).parent.mkdir(parents=True, exist_ok=True)
        Path(store).write_text(json.dumps({str(k): have[k] for k in sorted(have)}, indent=1))
    return {y: have[y] for y in years}


def annual(dates: list[str], daily) -> dict[int, float]:
    """Daily values (``dates`` ISO) summed by calendar year, whole years only."""
    import calendar
    tot: dict[int, list[float]] = {}
    for d, v in zip(dates, daily):
        tot.setdefault(int(d[:4]), []).append(float(v))
    return {y: float(sum(v)) for y, v in tot.items() if len(v) == (366 if calendar.isleap(y) else 365)}


def et_check(simulated: dict[int, float], ssebop: dict[int, float]) -> dict:
    """The model's annual ET against SSEBop's over the years both have: each year's difference, the means and their
    difference, and the correlation of the years (with three or more)."""
    years = sorted(set(simulated) & set(ssebop))
    if not years:
        raise ValueError("et_check: no year in both")
    s = np.array([ssebop[y] for y in years])
    m = np.array([simulated[y] for y in years])
    return {"years": {y: {"ssebop_mm": float(ssebop[y]), "model_mm": float(simulated[y]),
                          "difference_pct": float(100 * (simulated[y] / ssebop[y] - 1))} for y in years},
            "mean_ssebop_mm": float(s.mean()), "mean_model_mm": float(m.mean()),
            "mean_difference_pct": float(100 * (m.mean() / s.mean() - 1)),
            "r_annual": float(np.corrcoef(s, m)[0, 1]) if len(years) > 2 else None,
            "source": "USGS SSEBop annual actual ET (Senay and others 2013), " + SSEBOP_URL.format(year="<year>")}


# ---------- the water table: Zell and Sanford (2020) ----------

def zell2020_raster(cache: str | Path, fetch: bool = False) -> Path:
    """The national model's depth to water (m, 250 m), unzipped in ``cache``. The zip (918 MB) is found by name in the
    data release's ScienceBase item, so a moved link is followed."""
    root = Path(cache) / "zell2020"
    tif = root / ZELL2020_DTW

    def get():
        z = root / ZELL2020_FILE
        if not z.exists():
            url = _item_files(ZELL2020_ITEM).get(ZELL2020_FILE)
            if url is None:
                raise FileNotFoundError(f"{ZELL2020_ITEM} no longer lists {ZELL2020_FILE}")
            _download(url, z, timeout=3600)
        with zipfile.ZipFile(z) as zf:
            zf.extract(next(n for n in zf.namelist() if n.endswith(Path(ZELL2020_DTW).name)), root)
        if not tif.exists():
            raise FileNotFoundError(f"{z} has no {ZELL2020_DTW}")
        return tif

    return _need(tif, "Zell and Sanford's depth to water", fetch, get)


def water_table_depth(x0: float, y_top: float, cell: float, nrow: int, ncol: int, crs, cache: str | Path,
                      fetch: bool = False) -> np.ndarray:
    """The national model's depth to water (m) on a regular, unrotated model grid: square cells of ``cell`` (in the
    CRS's units), the top-left corner at (``x0``, ``y_top``), each cell the mean of the 250 m pixels in it (nan where
    none)."""
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, reproject
    out = np.full((nrow, ncol), np.nan)
    with rasterio.open(zell2020_raster(cache, fetch)) as src:
        reproject(rasterio.band(src, 1), out, src_nodata=src.nodata, src_crs=src.crs or ZELL2020_CRS,
                  dst_transform=from_origin(x0, y_top, cell, cell), dst_crs=crs, dst_nodata=np.nan,
                  resampling=Resampling.average)
    return out


SECTORS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def sectors(rows, cols, center: tuple[float, float]) -> np.ndarray:
    """Each cell's side of the basin, one of eight compass sectors around ``center`` (row, col), north up."""
    r, c = np.asarray(rows, float), np.asarray(cols, float)
    ang = (np.degrees(np.arctan2(c - center[1], center[0] - r)) + 360) % 360
    return np.array(SECTORS)[(((ang + 22.5) % 360) // 45).astype(int)]


def boundary_check(water_table: np.ndarray, active: np.ndarray, outside: list[tuple[int, int, float]],
                   edge: list[tuple[int, int]], cell: float) -> dict:
    """A boundary's outside heads against an independent water table, by side of the basin.

    ``water_table``: the independent water table's elevation on the grid (m; land surface less
    ``water_table_depth``); ``active``: the model's active cells (the sides are around their center); ``outside``:
    (row, col, head) where the boundary takes its outside heads (a ring past the divide, say); ``edge``: (row, col),
    the domain's cells the boundary acts on; ``cell``: the cell size.

    For each side: the outside heads less the water table on the same cells (median), and along the edge, the water
    table's drop from each edge cell to its nearest outside cell (median, as a gradient too) and the share of edge
    cells where it falls outward. Falling outward means groundwater leaves on that side by the independent map,
    whatever the outside heads say."""
    rr, cc = np.nonzero(active)
    center = (rr.mean(), cc.mean())
    out = {"sides": {}}
    o = np.array([(r, c) for r, c, _ in outside], int).reshape(-1, 2)
    h = np.array([x for *_, x in outside], float)
    diff = h - water_table[o[:, 0], o[:, 1]] if len(o) else np.array([])
    os_ = sectors(o[:, 0], o[:, 1], center) if len(o) else np.array([])
    e = np.array(edge, int).reshape(-1, 2)
    es = sectors(e[:, 0], e[:, 1], center) if len(e) else np.array([])
    drop, dist = [], []
    for r, c in e:
        d2 = ((o - (r, c)) ** 2).sum(axis=1)
        j = int(np.argmin(d2))
        drop.append(water_table[r, c] - water_table[tuple(o[j])])
        dist.append(max(np.sqrt(d2[j]) * cell, cell))
    drop, dist = np.array(drop), np.array(dist)

    def med(x):
        return float(np.median(x)) if len(x) else None

    for k in SECTORS:
        m = (os_ == k) & np.isfinite(diff)
        n = (es == k) & np.isfinite(drop)
        out["sides"][k] = {"outside_cells": int(m.sum()), "outside_minus_water_table_median_m": med(diff[m]),
                           "edge_cells": int(n.sum()), "drop_edge_to_outside_median_m": med(drop[n]),
                           "outward_gradient_median": med(drop[n] / dist[n]),
                           "share_falling_outward": float((drop[n] > 0).mean()) if n.any() else None}
    f = np.isfinite(diff)
    out["outside_minus_water_table_median_m"] = med(diff[f])
    out["outside_minus_water_table_iqr_m"] = ([float(np.percentile(diff[f], 25)), float(np.percentile(diff[f], 75))]
                                              if f.any() else None)
    out["source"] = "Zell and Sanford (2020), doi:10.5066/P91LFFN1"
    return out

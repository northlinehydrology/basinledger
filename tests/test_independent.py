"""Independent checks before calibration (independent.py): SSEBop's ET and USGS's national water table, on small
rasters made here; downloads only when asked."""

from __future__ import annotations

import zipfile

import numpy as np
import pytest

from basinledger import independent as I


def tif(path, data, x0, y_top, res, crs="EPSG:5070", nodata=-9999.0):
    rasterio = pytest.importorskip("rasterio")
    from rasterio.transform import from_origin
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff", height=data.shape[0], width=data.shape[1], count=1,
                       dtype="float32", crs=crs, transform=from_origin(x0, y_top, res, res), nodata=nodata) as dst:
        dst.write(data.astype("float32"), 1)
    return path


def ssebop_zip(cache, year, data):
    t = tif(cache / "build" / f"y{year}.tif", data, 0.0, 20000.0, 1000.0)
    z = cache / "ssebop" / f"y{year}.zip"
    z.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(t, f"y{year}.tif")
    return z


def test_nothing_is_fetched_unless_asked(tmp_path):
    with pytest.raises(FileNotFoundError, match="fetch=True"):
        I.ssebop_year(2010, tmp_path)
    with pytest.raises(FileNotFoundError, match="fetch=True"):
        I.zell2020_raster(tmp_path)


def test_fetched_when_asked(tmp_path, monkeypatch):
    src = tmp_path / "remote"
    ssebop_zip(src, 2010, np.ones((20, 20)))
    monkeypatch.setattr(I, "SSEBOP_URL", (src / "ssebop").as_uri() + "/y{year}.zip")
    z = I.ssebop_year(2010, tmp_path / "cache", fetch=True)
    assert z == tmp_path / "cache" / "ssebop" / "y2010.zip"
    assert z.read_bytes() == (src / "ssebop" / "y2010.zip").read_bytes()
    # the national water table: found by name in the data release's listing, unzipped into the cache
    dtw = tif(tmp_path / "remote" / "Output_CONUS_trans_dtw" / "conus_MF6_SS_Unconfined_250_dtw.tif",
              np.full((4, 4), 3.0), 0.0, 1000.0, 250.0)
    zz = tmp_path / "remote" / I.ZELL2020_FILE
    with zipfile.ZipFile(zz, "w") as zf:
        zf.write(dtw, I.ZELL2020_DTW)
    monkeypatch.setattr(I, "_item_files", lambda item: {I.ZELL2020_FILE: zz.as_uri()})
    assert I.zell2020_raster(tmp_path / "cache", fetch=True) == tmp_path / "cache" / "zell2020" / I.ZELL2020_DTW
    monkeypatch.setattr(I, "_item_files", lambda item: {})
    with pytest.raises(FileNotFoundError, match="no longer lists"):
        I.zell2020_raster(tmp_path / "other", fetch=True)


def test_ssebop_over_a_basin(tmp_path):
    from shapely.geometry import box
    data = np.tile(np.arange(20.0), (20, 1)) * 10   # 0, 10, ... 190 mm by column
    ssebop_zip(tmp_path, 2011, data)
    # a basin over columns 2-5 and rows 0-3, on pixel edges: centers and touched agree
    basin = [box(2000, 16000, 6000, 20000)]
    mean, both = I.ssebop_basin_mean(2011, basin, "EPSG:5070", tmp_path)
    assert mean == pytest.approx(35.0) and both == pytest.approx([35.0, 35.0])
    # off the edges, touching more pixels than it covers centers: the two bound it
    mean, (centers, touched) = I.ssebop_basin_mean(2011, [box(2400, 16000, 6400, 20000)], "EPSG:5070", tmp_path)
    assert centers == pytest.approx(35.0) and touched == pytest.approx(40.0) and mean == pytest.approx(37.5)
    store = tmp_path / "means.json"
    assert I.ssebop_series([2011], basin, "EPSG:5070", tmp_path, store=store) == {2011: pytest.approx(35.0)}
    (tmp_path / "ssebop" / "y2011.zip").unlink()  # the stored mean is used, the raster not read again
    assert I.ssebop_series([2011], basin, "EPSG:5070", tmp_path, store=store) == {2011: pytest.approx(35.0)}


def test_et_check_and_annual_totals():
    dates = [f"2010-{m:02d}-{d:02d}" for m in range(1, 13) for d in range(1, 32) if (m, d) not in
             {(2, 29), (2, 30), (2, 31), (4, 31), (6, 31), (9, 31), (11, 31)}] + ["2011-01-01"]
    a = I.annual(dates, [2.0] * len(dates))
    assert a == {2010: 730.0}  # 2011 isn't whole
    c = I.et_check({2010: 660.0, 2011: 550.0, 2012: 500.0}, {2010: 600.0, 2011: 500.0, 2013: 1.0})
    assert list(c["years"]) == [2010, 2011] and c["years"][2010]["difference_pct"] == pytest.approx(10.0)
    assert c["mean_difference_pct"] == pytest.approx(10.0) and c["r_annual"] is None
    with pytest.raises(ValueError, match="no year in both"):
        I.et_check({2010: 1.0}, {2011: 1.0})


def test_water_table_on_a_model_grid(tmp_path):
    # 250 m pixels, depth = the pixel's column; a 500 m model cell averages two columns
    dtw = np.tile(np.arange(8.0), (8, 1))
    tif(tmp_path / "zell2020" / I.ZELL2020_DTW, dtw, 0.0, 2000.0, 250.0)
    d = I.water_table_depth(0.0, 2000.0, 500.0, 4, 4, "EPSG:5070", tmp_path)
    assert d.shape == (4, 4) and d[0] == pytest.approx([0.5, 2.5, 4.5, 6.5]) and (d == d[0]).all()


def test_boundary_heads_by_side():
    """A water table rising eastward: it falls outward on the west side, inward on the east, whatever the boundary's
    heads (2 m below it everywhere) say."""
    r, c = np.mgrid[0:21, 0:21]
    wt = 100.0 + 0.5 * c
    active = (r >= 5) & (r <= 15) & (c >= 5) & (c <= 15)
    outside = [(10, 3, wt[10, 3] - 2), (10, 17, wt[10, 17] - 2), (3, 10, wt[3, 10] - 2)]
    edge = [(9, 5), (10, 5), (11, 5), (9, 15), (10, 15), (11, 15), (5, 10)]
    res = I.boundary_check(wt, active, outside, edge, cell=100.0)
    w, e, n = res["sides"]["W"], res["sides"]["E"], res["sides"]["N"]
    assert w["edge_cells"] == 3 and w["share_falling_outward"] == 1.0 and w["drop_edge_to_outside_median_m"] == 1.0
    assert e["share_falling_outward"] == 0.0 and e["outward_gradient_median"] == pytest.approx(-1.0 / (100 * np.sqrt(5)))  # two of three cells off the row
    assert n["share_falling_outward"] == 0.0 and n["drop_edge_to_outside_median_m"] == 0.0
    assert res["outside_minus_water_table_median_m"] == -2.0 and res["sides"]["S"]["edge_cells"] == 0
    assert list(I.sectors([10, 10, 5, 15], [5, 15, 10, 10], (10, 10))) == ["W", "E", "N", "S"]

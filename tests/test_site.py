"""A nested SWMM site (coupling/swmm.py): its checks at start-up, and the synthetic site coupled.

The coupled run (examples/synthetic/site.toml) is 60 days of Osu_1hru, the synthetic aquifer, and a small SWMM campus
whose outfall drains to cha01 as a point source and whose infiltration and pond seepage recharge the cells under it.
The ledger already stops any day a pair differs; the tests check the same transfers again from each model's side:
SWMM run alone, SWAT+'s point source, and MODFLOW 6's recharge.
"""

from __future__ import annotations

import datetime as dt
import shutil
import warnings
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("epaswmm_bmi")

from basinledger import config as C  # noqa: E402
from basinledger.coupling.swmm import SiteConfig, SwmmSite, site_config  # noqa: E402
from conftest import ROOT, RUNS  # noqa: E402

SITE = ROOT / "examples" / "synthetic" / "site.toml"
INP = ROOT / "examples" / "synthetic" / "site" / "campus.inp"
MAP = ROOT / "examples" / "synthetic" / "maps" / "campus_recharge.csv"
START = dt.date(2010, 1, 1)
NCOL = 41
CELL_AREA = np.full(41 * 41, 2500.0)


def node_of(layer, row, col):
    return row * NCOL + col


def site(tmp_path, inp=INP, start=START, days=60, modflow=True, **kw):
    cfg = SiteConfig("campus", inp, kw.pop("outfalls", {"OUT1": "swat:point_source:campus"}),
                     kw.pop("flooding", "swat:point_source:campus"), kw.pop("recharge_map", MAP), **kw)
    return SwmmSite(cfg, start, days, tmp_path, modflow=modflow)


def edited(tmp_path, old, new, name="edited.inp"):
    p = tmp_path / name
    text = INP.read_text()
    assert old in text, old
    p.write_text(text.replace(old, new))
    return p


# ---------- the config ----------
def test_config_reads_sites():
    cfg = C.load(SITE)
    s, = cfg.sites
    assert s.name == "campus" and s.inp == INP and s.recharge_map == MAP
    assert s.outfalls == {"OUT1": "swat:point_source:campus"} and s.area_rtol == 1e-6


@pytest.mark.parametrize("bad, match", [
    ({"outfalls": {}}, "outfalls is a table"),
    ({"outfalls": {"OUT1": "well:pw1"}}, "a site's water goes to"),
    ({"flooding": "swat:place_of_use:x"}, "a site's water goes to"),
    ({"pond": 1}, "unknown keys"),
])
def test_config_refusals(bad, match):
    s = {"name": "campus", "inp": "site/campus.inp", "outfalls": {"OUT1": "outfall:creek"}, **bad}
    with pytest.raises(ValueError, match=match):
        site_config(SITE, SITE.parent, s, C._path)


# ---------- start-up checks, on SWMM alone ----------
def test_site_starts_and_maps(tmp_path):
    s = site(tmp_path)
    try:
        assert s.outfalls == ["OUT1"] and s.subcatchments == ["ROOF", "LAWN", "LOT"] and s.storages == ["ST1"]
        s.map_cells(node_of, CELL_AREA)
        # the map places each subcatchment's own SWMM area, and the pond's seepage by its cells' shares
        np.testing.assert_allclose(s.map.mapped_area()[:3], s._area(), rtol=1e-12)
        np.testing.assert_allclose(s._area(), [1.0e4, 1.5e4, 0.75e4], rtol=1e-6)
    finally:
        s.finalize()


@pytest.mark.parametrize("change, match", [
    ({"start": START + dt.timedelta(days=1)}, "the run starts"),
    ({"days": 61}, "the run needs 61"),
    ({"outfalls": {}}, "outfalls with no route"),
    ({"outfalls": {"OUT1": "outfall:a", "OUT9": "outfall:b"}}, "aren't SWMM outfalls"),
    ({"flooding": None}, "drops flooded water"),
])
def test_site_refusals(tmp_path, change, match):
    with pytest.raises(ValueError, match=match):
        site(tmp_path, **change)


def test_report_must_start_with_the_run(tmp_path):
    inp = edited(tmp_path, "REPORT_START_DATE    01/01/2010", "REPORT_START_DATE    01/05/2010")
    with pytest.raises(ValueError, match="report starts"):
        site(tmp_path, inp=inp)


def test_flooding_needs_no_route_when_swmm_ponds_it(tmp_path):
    inp = edited(tmp_path, "ALLOW_PONDING        NO", "ALLOW_PONDING        YES")
    s = site(tmp_path, inp=inp, flooding=None)
    s.finalize()


def test_one_owner_of_the_groundwater(tmp_path):
    inp = edited(tmp_path, "[JUNCTIONS]", "[AQUIFERS]\nAQ1 0.45 0.10 0.25 12.7 10 0 0.35 4.5 0.254 85 93.5 0.30\n\n"
                 "[GROUNDWATER]\nLAWN AQ1 J2 100 0.0004 1 0 0 0 0 *\n\n[JUNCTIONS]")
    with pytest.raises(ValueError, match="one owner"):
        site(tmp_path, inp=inp, modflow=True)
    site(tmp_path, inp=inp, modflow=False).finalize()        # without MODFLOW 6, SWMM's aquifer is the site's own


def test_map_area_held_to_swmms(tmp_path):
    rows = MAP.read_text().splitlines()
    bad = tmp_path / "map.csv"
    bad.write_text("\n".join(rows[:-2] + rows[-1:]) + "\n")   # LOT loses a cell
    s = site(tmp_path, recharge_map=bad)
    try:
        with pytest.raises(ValueError, match="LOT: mapped area"):
            s.map_cells(node_of, CELL_AREA)
    finally:
        s.finalize()


def test_a_day_closes_and_matches_swmm_alone(tmp_path):
    """The site's days are SWMM's own: each day's outfall volume equals SWMM run alone, mark to midnight."""
    from epaswmm_bmi import SwmmBmi

    s = site(tmp_path / "a")
    days = []
    try:
        s.map_cells(node_of, CELL_AREA)
        for d in range(10):
            days.append(s.advance_day(d))
    finally:
        s.finalize()
    alone = SwmmBmi()
    (tmp_path / "b").mkdir()
    shutil.copy(INP, tmp_path / "b" / "campus.inp")
    alone.initialize(str(tmp_path / "b" / "campus.inp"))
    try:
        out = np.empty(1)
        for d, day in enumerate(days):
            alone.mark()
            alone.update_until((d + 1) * 86400.0)
            alone.get_value("outfall_water__outflow_volume_since_mark", out)
            assert day.outfalls["OUT1"] == out[0]
            t = day.terms
            inflow = sum(t[k] for k in ("precipitation", "dry_weather_inflow", "groundwater_inflow", "rdii_inflow",
                                        "external_inflow"))
            outflow = sum(t[k] for k in ("evaporation", "infiltration", "exfiltration", "snow_removed", "outflow",
                                         "flooding", "storage_change", "between_surface_and_drainage",
                                         "swmm_residual"))
            assert inflow == pytest.approx(outflow, rel=1e-9, abs=1e-9)
            assert t["outflow"] == pytest.approx(day.outfalls["OUT1"], rel=1e-12, abs=1e-12)
        assert sum(d.outfalls["OUT1"] for d in days) > 100.0            # the storm on day 5 reached the outfall
        assert sum(d.loads[("OUT1", "TSS")] for d in days) > 0.0
    finally:
        alone.finalize()


# ---------- the coupled run ----------
@pytest.mark.slow
def test_site_coupled(swatplus):
    from basinledger.driver import Basin

    cfg = C.load(SITE)
    cfg.run_folder = RUNS
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="site")
    try:
        b.run()                                     # the ledger stops any day a pair differs
        rch = b.mf6.simvals("rch").sum()            # the last day's, from MODFLOW 6 itself
    finally:
        b.finalize()
    t = b.ledger.table()
    k = "site:campus:"
    days = b.day
    assert days == 60
    # the outfall's water and the flooded water, requested on the point source and delivered by SWAT+, day by day
    asked = t[k + "outfall:OUT1"] + t[k + "flooding"]
    np.testing.assert_allclose(t["route:swat:point_source:campus:requested"], asked, rtol=1e-12, atol=1e-12)
    np.testing.assert_allclose(t["route:swat:point_source:campus:delivered"], asked, rtol=1e-6, atol=1e-6)
    assert asked.sum() > 100.0
    # recharge: MODFLOW 6 took in Osu_1hru's and the site's, every day
    np.testing.assert_allclose(t["recharge:received"], t["recharge:sent"] + t[k + "recharge:sent"], rtol=1e-9,
                               atol=1e-6)
    assert t["recharge:received"][-1] == pytest.approx(rch, rel=1e-9, abs=1e-9)
    # the site's recharge is SWMM's infiltration and seepage, placed whole
    np.testing.assert_allclose(t[k + "recharge:sent"], t[k + "recharge:made"], rtol=1e-9, atol=1e-9)
    np.testing.assert_allclose(t[k + "recharge:made"], t[k + "infiltration"] + t[k + "exfiltration"], rtol=1e-9,
                               atol=1e-9)
    assert t[k + "recharge:made"].sum() > 0
    # the site's balance closed every day, with SWMM's own error booked as its own account: here mostly its
    # variable step's integration of the pond's seepage on the first day, as the pond drains its starting water
    gross = t[k + "in"] + np.abs(t[k + "storage_change"])
    assert np.all(np.abs(t[k + "swmm_residual"]) <= 0.02 * np.maximum(gross, 1.0))
    assert abs(t[k + "swmm_residual"].sum()) <= 0.001 * t[k + "in"].sum()
    assert np.all(t[k + "outflow_elsewhere"] == pytest.approx(0.0, abs=1e-6))

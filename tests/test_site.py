"""A nested SWMM site (coupling/swmm.py): its checks at start-up, and the synthetic site coupled.

The coupled run (examples/synthetic/site.toml) is 60 days of Osu_1hru, the synthetic aquifer, and a small SWMM campus
whose outfall drains to cha01 as a point source and whose infiltration and pond seepage recharge the cells under it.
The ledger already stops any day a pair differs; the tests check the same transfers again from each model's side:
SWMM run alone, SWAT+'s point source, and MODFLOW 6's recharge.
"""

from __future__ import annotations

import datetime as dt
import shutil
import sys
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


@pytest.mark.parametrize("report", ["1/1/2010\nREPORT_START_TIME    0:00", "JAN-01-2010", "12/31/2009"])
def test_a_report_from_the_start_however_written(tmp_path, report):
    """The report's start compared as a date and time, not as text; one before the run's start SWMM moves to it."""
    inp = edited(tmp_path, "REPORT_START_DATE    01/01/2010\nREPORT_START_TIME    00:00:00",
                 f"REPORT_START_DATE    {report}")
    site(tmp_path, inp=inp).finalize()


def _windows_code_page():
    if sys.platform != "win32":
        return None
    import ctypes

    return ctypes.windll.kernel32.GetACP()


def test_a_run_folder_with_any_name(tmp_path):
    """The site's run file reads back whatever its folder is called (an apostrophe, a space, a letter outside
    ASCII), on any platform's default encoding."""
    folder = tmp_path / "O'Brien study" / "Bärenbach"
    folder.mkdir(parents=True)
    if _windows_code_page() not in (None, 65001):
        # SWMM opens files by the Windows code page, so epaswmm-bmi refuses the name; the site file still read it
        with pytest.raises(ValueError, match="code page.*Bärenbach"):
            site(folder)
        return
    s = site(folder)
    s.finalize()
    assert (folder / "sites" / "campus" / "site.toml").read_bytes().isascii()


def test_files_swmm_saves_go_to_the_run(tmp_path):
    """A [FILES] SAVE goes to the run's folder, so runs of one .inp side by side don't write one file; a file SWMM
    uses stays the .inp's."""
    (tmp_path / "inflows.txt").write_text("")
    inp = edited(tmp_path, "[RAINGAGES]", "[FILES]\nSAVE OUTFLOWS outflows.txt\n\n[RAINGAGES]")
    run = tmp_path / "run"
    run.mkdir()
    s = site(run, inp=inp)
    s.finalize()
    copy = (run / "sites" / "campus" / inp.name).read_text()
    assert f"SAVE OUTFLOWS {(run / 'sites' / 'campus' / 'outflows.txt').resolve()}" in copy
    assert (run / "sites" / "campus" / "outflows.txt").exists() and not (tmp_path / "outflows.txt").exists()


def test_flooding_needs_no_route_when_swmm_ponds_it(tmp_path):
    inp = edited(tmp_path, "ALLOW_PONDING        NO", "ALLOW_PONDING        YES")
    s = site(tmp_path, inp=inp, flooding=None)
    s.finalize()


VARIABLE = ("VARIABLE_STEP        0\n", "VARIABLE_STEP        0.75\n")


def test_seeping_ponds_beside_modflow_need_a_fixed_step(tmp_path):
    """With a variable step SWMM's own sum of a pond's seepage is short of what left it, and beside MODFLOW 6 that sum
    is what the pond's cells get (epaswmm-bmi docs/swmm-notes.md, Storage losses)."""
    inp = edited(tmp_path, *VARIABLE)
    with pytest.raises(ValueError, match=r"storage units \['ST1'\] seep.*VARIABLE_STEP 0\.75"):
        site(tmp_path, inp=inp)
    site(tmp_path, inp=inp, modflow=False).finalize()               # without MODFLOW 6 a variable step is fine
    dry = edited(tmp_path, "ST1 95.0 2.0 0.2 TABULAR SC1 0 1.0 101.6 1.27 0.3", "ST1 95.0 2.0 0.2 TABULAR SC1 0 1.0",
                 name="dry.inp")
    dry.write_text(dry.read_text().replace(*VARIABLE))
    site(tmp_path, inp=dry).finalize()                               # a pond that doesn't seep needs no fixed step
    kinematic = edited(tmp_path, "FLOW_ROUTING         DYNWAVE", "FLOW_ROUTING         KINWAVE", name="kw.inp")
    kinematic.write_text(kinematic.read_text().replace(*VARIABLE))
    site(tmp_path, inp=kinematic).finalize()                         # VARIABLE_STEP is dynamic wave's alone


def test_conduit_seepage_beside_modflow_refused(tmp_path):
    inp = edited(tmp_path, "[CURVES]", "[LOSSES]\nC1 0 0 0 NO 0.5\n\n[CURVES]")
    with pytest.raises(ValueError, match=r"conduits \['C1'\] seep"):
        site(tmp_path, inp=inp)
    site(tmp_path, inp=inp, modflow=False).finalize()
    none = edited(tmp_path, "[CURVES]", "[LOSSES]\nC1 0.5 0.5 0 NO 0\n\n[CURVES]", name="none.inp")
    site(tmp_path, inp=none).finalize()                              # losses at the ends, no seepage


@pytest.mark.parametrize("row,seeps", [
    ("P 95 2 0 TABULAR SC1 0 1.0 101.6 1.27 0.3", True),            # Green-Ampt: suction, Ksat, IMD
    ("P 95 2 0 TABULAR SC1 0 1.0 0.5", True),                       # a Ksat alone
    ("P 95 2 0 TABULAR SC1 0 1.0 101.6 0 0.3", False),
    ("P 95 2 0 TABULAR SC1 0 1.0", False),
    ("P 95 2 0 TABULAR SC1", False),
    ("P 95 2 0 FUNCTIONAL 0 0 400 0 1.0 101.6 1.27 0.3", True),     # three shape coefficients
    ("P 95 2 0 CYLINDRICAL 20 20 0 0 1.0 0.5", True),
    ("P 95 2 0 FUNCTIONAL 0 0 400 0 1.0", False),
])
def test_which_ponds_seep(row, seeps):
    from basinledger.coupling.swmm import seeping_storages
    assert seeping_storages({"STORAGE": [row.split()]}) == (["P"] if seeps else [])


def test_without_modflow_the_site_books_what_left_the_ponds(tmp_path):
    """Without MODFLOW 6, a variable step's pond seepage is the system's term, what left, not the pond's own sum."""
    s = site(tmp_path, inp=edited(tmp_path, *VARIABLE), modflow=False, recharge_map=None)
    try:
        days = [s.advance_day(d) for d in range(10)]
        system = s._sum("drainage-system_water__time_integral_of_exfiltration_volume_flow_rate")
        own = s._sum("storage-unit_water__time_integral_of_exfiltration_volume_flow_rate")
    finally:
        s.finalize()
    booked = sum(d.terms["exfiltration"] for d in days)
    assert booked == pytest.approx(system, rel=1e-12) and own < system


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
            alone.get_value("outfall_water__since-mark_time_integral_of_volume_flow_rate", out)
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


# ---------- the footprint: the site's land handed from SWAT+ to SWMM ----------
def _write(folder, name, text):
    (folder / name).write_text(text)


def _project(folder):
    """A routing unit of two HRUs (6 and 4 ha, shares 0.6 and 0.4), recharging one 20 ha aquifer, and a second
    routing unit holding a whole 5 ha HRU."""
    _write(folder, "hru.con", "hru.con: test\n      id  name  gis_id  area  lat  lon  elev  hru  wst  cst  ovfl  rule  out_tot\n"
           "       1  hru1  1  6.0  0 0 0  1  w  0 0 0  0\n       2  hru2  1  4.0  0 0 0  2  w  0 0 0  0\n"
           "       3  hru3  2  5.0  0 0 0  3  w  0 0 0  0\n")
    _write(folder, "rout_unit.con", "rout_unit.con: test\n      id  name  gis_id  area  lat  lon  elev  rtu  wst  cst  ovfl  "
           "rule  out_tot  obj_typ  obj_id  hyd_typ  frac\n"
           "       1  rtu1  1  10.0  0 0 0  1  w  0 0 0  2  sdc  1  tot  1.0  aqu  1  rhg  1.0\n"
           "       2  rtu2  2  5.0  0 0 0  2  w  0 0 0  2  sdc  1  tot  1.0  aqu  1  rhg  1.0\n")
    _write(folder, "rout_unit.def", "rout_unit.def: test\n      id  name  elem_tot  elements\n       1  rtu1  2  1  -2\n"
           "       2  rtu2  1  3\n")
    _write(folder, "rout_unit.ele", "rout_unit.ele: test\n      id  name  obj_typ  obj_id  frac  dlr\n"
           "       1  hru1  hru  1  0.6  0\n       2  hru2  hru  2  0.4  0\n       3  hru3  hru  3  1  0\n")
    _write(folder, "aquifer.con", "aquifer.con: test\n      id  name  gis_id  area  lat  lon  elev  aqu  wst  cst  ovfl  "
           "rule  out_tot  obj_typ  obj_id  hyd_typ  frac\n       1  aqu1  1  20.0  0 0 0  1  w  0 0 0  1  sdc  1  tot  1.0\n")


def _column(path, name, col):
    from basinledger.coupling.swatplus import _table
    lines, head, k = _table(path)
    for ln in lines[k + 1:]:
        w = ln.split()
        if w and w[1] == name:
            return float(w[head.index(col)])


def test_replace_land_keeps_the_hru_and_lowers_its_share(tmp_path):
    from basinledger.coupling.swatplus import replace_land
    _project(tmp_path)
    kept, taken, notes = replace_land(tmp_path, {"hru1": 3e4, "hru3": 5e4})
    assert kept == pytest.approx({"hru1": 0.5, "hru3": 0.0})
    # SWAT+'s factor frac * unit area / HRU area becomes the kept share: 0.3 * 10 / 6 = 0.5; a whole HRU, 0
    assert _column(tmp_path / "rout_unit.ele", "hru1", "frac") == pytest.approx(0.3, rel=1e-9)
    assert _column(tmp_path / "rout_unit.ele", "hru2", "frac") == pytest.approx(0.4)
    assert _column(tmp_path / "rout_unit.ele", "hru3", "frac") == pytest.approx(0.0, abs=1e-12)
    assert _column(tmp_path / "hru.con", "hru1", "area") == 6.0                # the HRU itself unchanged
    assert taken == pytest.approx({"aqu1": 8e4})
    assert _column(tmp_path / "aquifer.con", "aqu1", "area") == pytest.approx(12.0, rel=1e-9)


@pytest.mark.parametrize("land, match", [
    ({"hru9": 1.0}, "no HRU hru9"),
    ({"hru1": 6.1e4}, "is 60,000.0 m2"),
])
def test_replace_land_refusals(tmp_path, land, match):
    from basinledger.coupling.swatplus import replace_land
    _project(tmp_path)
    with pytest.raises(ValueError, match=match):
        replace_land(tmp_path, land)


def test_replace_land_refuses_hrus_routed_on_their_own(tmp_path):
    from basinledger.coupling.swatplus import replace_land
    _project(tmp_path)
    text = (tmp_path / "hru.con").read_text().replace("1  w  0 0 0  0\n       2", "1  w  0 0 0  1\n       2")
    (tmp_path / "hru.con").write_text(text)
    with pytest.raises(ValueError, match="outflows of its own"):
        replace_land(tmp_path, {"hru1": 1e4})


def test_land_handed_over_leaves_swat_per_area_as_it_was(swatplus, tmp_path):
    """Osu_1hru with 3.25 of its 10 ha handed to a site: a year of SWAT+, per area, as it was every day (the HRU's
    percolation and ET to the byte; the aquifer's recharge per its area to SWAT+'s float32), so only the routed
    volumes shrink."""
    from basinledger.config import swatplus_refdata
    from basinledger.coupling import swatplus as S
    from basinledger.coupling.recharge import PERCOLATION, RECHARGE
    from basinledger.coupling.riparian import ET
    from swatplus_bmi import SwatPlusBmi

    def year(folder):
        m = SwatPlusBmi()
        m.initialize(str(folder))
        try:
            got = {v: [] for v in (PERCOLATION, RECHARGE, ET)}
            for _ in range(365):
                m.update()
                for v in got:
                    got[v].append(m.get_value(v, np.empty(1, np.float32)).copy())
            return {v: np.concatenate(x) for v, x in got.items()}
        finally:
            m.finalize()

    whole, part = tmp_path / "whole", tmp_path / "part"
    shutil.copytree(swatplus_refdata() / "Osu_1hru", whole)
    shutil.copytree(swatplus_refdata() / "Osu_1hru", part)
    kept, taken, _ = S.replace_land(part, {"hru0001": 32500.0})
    assert kept == pytest.approx({"hru0001": 0.675}) and S.aquifer_areas(part)["aqu001"] == pytest.approx(67500.0)
    a, b = year(whole), year(part)
    np.testing.assert_array_equal(a[PERCOLATION], b[PERCOLATION])         # the HRU, to the byte
    np.testing.assert_array_equal(a[ET], b[ET])
    # the aquifer's recharge per its area: 0.675 of the volume over 0.675 of the area, in SWAT+'s 4-byte reals
    np.testing.assert_allclose(a[RECHARGE], b[RECHARGE], rtol=1e-6, atol=0)
    assert a[RECHARGE].sum() > 0 and a[PERCOLATION].sum() > 0


def test_footprint_must_be_stated_beside_swatplus(swatplus):
    from basinledger.driver import Basin
    cfg = C.load(SITE)
    cfg.run_folder = RUNS
    cfg.sites[0].footprint = None
    with pytest.raises(ValueError, match="say where the site's land is"):
        Basin(cfg, run="site-no-footprint")


def test_footprint_area_held_to_swmms(swatplus, tmp_path):
    from basinledger.driver import Basin
    bad = tmp_path / "footprint.csv"
    bad.write_text("hru,area_m2\nhru0001,30000\n")
    cfg = C.load(SITE)
    cfg.run_folder = RUNS
    cfg.sites[0].footprint = bad
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError, match="the same land, so the same area"):
            Basin(cfg, run="site-footprint-area")


def test_land_beside_a_footprint_only_off_it():
    """[[land]] beside the sites' footprints: allowed on HRUs no footprint touches, refused on one that does, naming
    its HRUs and the site whose land they are (a [[land]] entry puts water on whole HRUs)."""
    from basinledger.config import LandConfig
    from basinledger.driver import Basin
    sites = {"campus": {"hru0001": 32500.0, "hru0004": 500.0}, "east": {"hru0004": 800.0}}
    fields = LandConfig("fields", (("hru0002", 0.5), ("hru0003", 0.5)))
    assert Basin.land_under_footprints([fields], sites) == []
    lawns = LandConfig("lawns", (("hru0002", 0.5), ("hru0004", 0.25), ("hru0001", 0.25)))
    (problem,) = Basin.land_under_footprints([fields, lawns], sites)
    assert problem.startswith("[[land]] lawns: HRUs ['hru0001', 'hru0004'] are under the footprint of sites "
                              "campus, east")


def test_land_on_a_footprints_hru_refused(swatplus):
    """Coupled: a [[land]] entry on the campus's HRU is refused at start-up (before it was refused beside any
    footprint)."""
    from basinledger.config import LandConfig
    from basinledger.driver import Basin
    cfg = C.load(SITE)
    cfg.run_folder = RUNS
    cfg.land = [LandConfig("lawns", (("hru0001", 1.0),))]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError, match=r"\[\[land\]\] lawns: HRUs \['hru0001'\] are under the footprint of "
                                             "site campus"):
            Basin(cfg, run="site-land-under-footprint").finalize()


def test_a_pollutants_load_is_named_by_its_units():
    """epaswmm-bmi 0.6.0 names a pollutant's totals by what it measures: a mass (MG/L, UG/L), or a number for a
    count pollutant (#/L); each read since the day's mark."""
    from basinledger.coupling.swmm import load_total, since
    assert load_total("TSS", "MG/L") == "outfall_water_tss__time_integral_of_mass_flow_rate"
    assert load_total("E. coli", "#/L") == "outfall_water_e-coli__time_integral_of_number_flow_rate"
    assert since(load_total("NO3", "ug/l")) == "outfall_water_no3__since-mark_time_integral_of_mass_flow_rate"

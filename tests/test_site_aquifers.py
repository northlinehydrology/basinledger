"""A site keeping its own SWMM aquifers beside MODFLOW 6 (coupling/swmm.py; docs/design.md, A site's own aquifers).

The synthetic campus over the synthetic aquifer, no surface model (examples/synthetic/site_groundwater.toml), with an
aquifer under its lawn. Each day the lawn's aquifer exchanges water with MODFLOW 6 as leakance x (its water table - the
head under it), computed by SWMM; what SWMM booked goes to (or comes from) the lawn's cells through the site's recharge.
The ledger stops any day a pair differs; the tests check the exchange from both models' sides, both ways, and that
a restart replays the heads it was given.
"""

from __future__ import annotations

import dataclasses
import sys
import warnings

import numpy as np
import pytest

pytest.importorskip("epaswmm_bmi")
eb = pytest.importorskip("epaswmm_bmi")
if not hasattr(eb, "INPUT_LEAKANCE"):
    pytest.skip("epaswmm-bmi without SWMM's aquifers", allow_module_level=True)
if sys.platform == "win32":
    pytest.skip("epaswmm-bmi offers SWMM's aquifer hooks on Linux and macOS only", allow_module_level=True)

from basinledger import config as C  # noqa: E402
from basinledger.coupling.swmm import AQUIFER_OUTFLOWS, SiteConfig, SwmmSite  # noqa: E402
from conftest import ROOT, RUNS  # noqa: E402

EX = ROOT / "examples" / "synthetic"
ALONE = EX / "site_groundwater.toml"
INP = EX / "site" / "campus.inp"
MAP = EX / "maps" / "campus_recharge.csv"
LEAKANCE = 1.0e-7     # s-1 [A]
K = "site:campus:"


def with_aquifer(folder, bottom=85.0, table=93.5, surface=100.0):
    """The campus with an aquifer under its lawn (its bottom, starting water table and surface, m)."""
    text = INP.read_text()
    text = text.replace("[JUNCTIONS]", f"[AQUIFERS]\nAQ1 0.45 0.10 0.25 12.7 10 0 0.35 4.5 0 {bottom} {table} 0.30\n\n"
                        f"[GROUNDWATER]\nLAWN AQ1 J2 {surface} 0.0004 1 0 0 0 0 *\n\n[JUNCTIONS]")
    p = folder / "campus_aquifer.inp"
    p.write_text(text)
    return p


def cfg_with(tmp_path, leakance=LEAKANCE, **aquifer):
    cfg = C.load(ALONE)
    cfg.run_folder = RUNS
    cfg.sites = [dataclasses.replace(s, inp=with_aquifer(tmp_path, **aquifer), aquifer_leakance=leakance)
                 for s in cfg.sites]
    return cfg


def basin(cfg, name, days, **kw):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Basin(cfg, run=name, days=days, **kw)


def run(cfg, name, days, **kw):
    b = basin(cfg, name, days, **kw)
    try:
        b.run()
    finally:
        b.finalize()
    return b


def assert_closes(t, held):
    """The site's balance with its aquifers inside it, and its recharge whole on MODFLOW 6's side."""
    out = sum(t[K + x] for x in AQUIFER_OUTFLOWS)
    np.testing.assert_allclose(t[K + "in"], out, rtol=1e-9, atol=1e-6)
    np.testing.assert_allclose(t[K + "recharge:sent"], t[K + "recharge:made"], rtol=1e-9, atol=1e-9)
    # the recharge is the lawn's deep percolation, the other subcatchments' infiltration and the pond's seepage
    np.testing.assert_allclose(t[K + "recharge:made"],
                               t[K + "deep_percolation"] + t[K + "infiltration"] + t[K + "exfiltration"],
                               rtol=1e-9, atol=1e-6)
    np.testing.assert_allclose(t["recharge:received"], t[K + "recharge:sent"], rtol=1e-9, atol=1e-6)
    # SWMM's aquifers close on their own: what's left is SWMM's own integration error, small beside the water they hold
    assert np.all(np.abs(t[K + "aquifer_residual"]) <= 1e-5 * held)
    assert abs(t[K + "aquifer_residual"].sum()) <= 1e-4 * held


def held_by(bottom=85.0, table=93.5, surface=100.0, area=1.5e4):
    """The water the lawn's aquifer holds at the start, m3: saturated below the water table, at its starting moisture
    above it (the [AQUIFERS] line's porosity 0.45 and upper moisture 0.30)."""
    return (0.45 * (table - bottom) + 0.30 * (surface - table)) * area


# ---------- the config ----------
def test_aquifer_leakance_read_and_checked(tmp_path):
    cfg = C.load(ALONE)
    assert cfg.sites[0].aquifer_leakance is None
    raw = ALONE.read_text().replace('recharge_map = "maps/campus_recharge.csv"',
                                    'recharge_map = "maps/campus_recharge.csv"\naquifer_leakance = 2e-7')
    (EX / "_aq.toml").write_text(raw)
    try:
        assert C.load(EX / "_aq.toml").sites[0].aquifer_leakance == 2e-7
        (EX / "_aq.toml").write_text(raw.replace("2e-7", "-1.0"))
        with pytest.raises(ValueError, match="aquifer_leakance is s-1, above 0"):
            C.load(EX / "_aq.toml")
    finally:
        (EX / "_aq.toml").unlink()


def site(tmp_path, inp, modflow=True, leakance=LEAKANCE):
    cfg = SiteConfig("campus", inp, {"OUT1": "outfall:creek"}, "outfall:creek", MAP, aquifer_leakance=leakance)
    return SwmmSite(cfg, dt_start(), 60, tmp_path, modflow=modflow)


def dt_start():
    return C.load(ALONE).start


def test_aquifers_beside_modflow_need_a_leakance(tmp_path):
    with pytest.raises(ValueError, match="aquifer_leakance"):
        site(tmp_path, with_aquifer(tmp_path), leakance=None)


def test_a_leakance_needs_modflow_and_aquifers(tmp_path):
    with pytest.raises(ValueError, match="MODFLOW 6 isn't coupled"):
        site(tmp_path, with_aquifer(tmp_path), modflow=False)
    with pytest.raises(ValueError, match="no aquifers"):
        site(tmp_path, INP)


def test_heads_set_are_what_swmm_exchanges_against(tmp_path):
    """Set alone (no MODFLOW 6 run): the lawn's deep percolation is leakance x (water table - head), down under a
    low head and up under a high one, and the day books it as the lawn's recharge."""
    for head, sign in ((80.0, 1.0), (99.0, -1.0)):
        s = site(tmp_path / str(head), with_aquifer(tmp_path))
        try:
            lawn = s.subcatchments.index("LAWN")
            assert s.has_aquifer.tolist() == [n == "LAWN" for n in s.subcatchments]
            heads = np.where(s.has_aquifer, head, np.nan)
            days = []
            for d in range(3):
                s.set_aquifer_heads(heads)
                days.append(s.advance_day(d))
        finally:
            s.finalize()
        for day in days:
            assert np.sign(day.recharge[lawn]) == sign
            assert day.recharge[lawn] == pytest.approx(day.terms["deep_percolation"], rel=1e-12)
            area = 1.5e4
            rate = day.recharge[lawn] / area / 86400.0
            assert abs(rate) == pytest.approx(LEAKANCE * abs(93.5 - head), rel=0.5)


# ---------- coupled ----------
def test_the_lawns_aquifer_drains_into_modflow(libmf6, tmp_path):
    """SWMM's water table (93.5 m) above MODFLOW 6's head (about 88.5 m): the lawn's aquifer drains down every day,
    and MODFLOW 6 receives it."""
    t = run(cfg_with(tmp_path), "site-aquifer-down", 30).ledger.table()
    assert_closes(t, held_by())
    assert np.all(t[K + "deep_percolation"] > 0)


def test_modflow_feeds_the_lawns_aquifer(libmf6, tmp_path):
    """SWMM's water table (84 m, its aquifer from 80 m) below MODFLOW 6's head: water comes up into the lawn's
    aquifer, taken from MODFLOW 6's cells as negative recharge."""
    t = run(cfg_with(tmp_path, bottom=80.0, table=84.0), "site-aquifer-up", 30).ledger.table()
    assert_closes(t, held_by(bottom=80.0, table=84.0))
    assert np.all(t[K + "deep_percolation"][:5] < 0)
    assert t["recharge:received"][0] < 0


def test_rivers_under_a_sites_aquifers_are_refused(libmf6, tmp_path):
    rows = MAP.read_text().splitlines()
    moved = [rows[0]] + [r if not r.startswith("LAWN,") else f"LAWN,0,{i},0,2500.0"
                         for i, r in enumerate(rows[1:])]
    (tmp_path / "map.csv").write_text("\n".join(moved) + "\n")
    cfg = cfg_with(tmp_path)
    cfg.sites = [dataclasses.replace(s, recharge_map=tmp_path / "map.csv") for s in cfg.sites]
    with pytest.raises(ValueError, match="RIV package riv has 6 cells under its SWMM aquifers"):
        run(cfg, "site-aquifer-river", 2)


def test_a_restart_replays_the_heads(libmf6, tmp_path):
    """Saved on day 10 and restarted: the ledger is the unbroken run's to the byte, SWMM's aquifers included."""
    n = 20
    a = run(cfg_with(tmp_path), "site-aquifer-unbroken", n)
    w = basin(cfg_with(tmp_path), "site-aquifer-warm", n)
    try:
        w.run(10)
        w.save(RUNS / "site-aquifer-state")
    finally:
        w.finalize()
    b = run(cfg_with(tmp_path), "site-aquifer-restarted", n, restart=RUNS / "site-aquifer-state")
    ta, tb = a.ledger.table(), b.ledger.table()
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key


# ---------- an outfall onto MODFLOW 6's recharge (a creek bed's losses as a rated outlet to an outfall) ----------
def test_an_outfall_onto_the_recharge(libmf6, tmp_path):
    """OUT1's water goes to MODFLOW 6 on its mapped cells, with the site's recharge, and on no route."""
    (tmp_path / "map.csv").write_text(MAP.read_text().rstrip("\n") + "\nOUT1,0,14,30,2500.0\nOUT1,0,14,31,2500.0\n")
    cfg = C.load(ALONE)
    cfg.run_folder = RUNS
    cfg.sites = [dataclasses.replace(s, outfalls={"OUT1": "recharge"}, recharge_map=tmp_path / "map.csv")
                 for s in cfg.sites]
    t = run(cfg, "site-outfall-recharge", 30).ledger.table()
    np.testing.assert_allclose(t[K + "recharge:made"],
                               t[K + "infiltration"] + t[K + "exfiltration"] + t[K + "outfall:OUT1"],
                               rtol=1e-9, atol=1e-6)
    np.testing.assert_allclose(t["recharge:received"], t[K + "recharge:sent"], rtol=1e-9, atol=1e-6)
    assert t[K + "outfall:OUT1"].sum() > 100.0
    # the creek's route has the flooded water only
    np.testing.assert_allclose(t["route:outfall:creek:requested"], t[K + "flooding"], rtol=1e-12, atol=1e-12)


def test_an_outfall_onto_the_recharge_needs_a_map_and_modflow(tmp_path):
    from basinledger.coupling.swmm import site_config
    with pytest.raises(ValueError, match="needs a recharge_map"):
        site_config(ALONE, EX, {"name": "c", "inp": "site/campus.inp", "outfalls": {"OUT1": "recharge"},
                                "flooding": "outfall:creek"}, lambda b, p: b / p)
    cfg = SiteConfig("campus", INP, {"OUT1": "recharge"}, "outfall:creek", MAP)
    with pytest.raises(ValueError, match="MODFLOW 6 isn't coupled"):
        SwmmSite(cfg, dt_start(), 60, tmp_path, modflow=False)


def _two_cells(beds=None):
    """A site's maps alone: one subcatchment with an aquifer (bottom 5 m) over two cells of 100 m2."""
    import types
    from basinledger.coupling.swmm import SiteMaps
    from basinledger.mapping import AreaMap
    s = SiteMaps()
    s.cfg = types.SimpleNamespace(aquifer_leakance=LEAKANCE)
    s.subcatchments, s.storages = ["A"], []
    s.has_aquifer, s.aquifer_bottom = np.array([True]), np.array([5.0])
    s.map = AreaMap(["A"], np.array([0, 0]), np.array([0, 1]), np.array([100.0, 100.0]))
    s._source = np.array([200.0])
    s.bed = beds
    return s


L = LEAKANCE * 86400 * 100.0          # m3 a day per m of head on a 100 m2 cell


def test_each_cell_exchanges_by_its_own_head():
    """Uncapped, each cell takes leakance x (the zone's water table - its own head): the cell over the table gives
    water up, the one under it takes it, and the two add to SWMM's total."""
    s = _two_cells()
    assert s.aquifer_heads(np.array([12.0, 8.0]), np.array([True, True]))[0] == pytest.approx(10.0)
    day = types_day(L * 2 * (9.0 - 10.0), table=9.0)     # SWMM's linear total at a table of 9 m
    v = s.cell_rates(day, 2, np.array([100.0, 100.0])) * 100.0
    assert v == pytest.approx([-3 * L, 1 * L])
    assert v.sum() == pytest.approx(day.recharge[0], abs=1e-12)


def test_an_empty_zone_passes_on_only_what_came_up():
    """SWMM took nothing down (its zone empty): the cell under the table takes only what the other gave."""
    s = _two_cells()
    s.aquifer_heads(np.array([12.0, 2.0]), np.array([True, True]))
    v = s.cell_rates(types_day(0.0, table=9.0), 2, np.array([100.0, 100.0])) * 100.0
    assert v == pytest.approx([-3 * L, 3 * L])
    v = s.cell_rates(types_day(-1.0 * L, table=9.0), 2, np.array([100.0, 100.0])) * 100.0
    assert v == pytest.approx([-3 * L, 2 * L])


def test_a_dry_cell_gives_no_water_up():
    """A dry cell's head counts no higher than the aquifer's bottom, so SWMM is given the lower mean, and the dry
    cell's share of the exchange runs down."""
    s = _two_cells()
    heads = s.aquifer_heads(np.array([12.0, 8.0]), np.array([True, False]))
    assert heads[0] == pytest.approx((12.0 + 5.0) / 2)


def test_off_the_beds_the_exchange_runs_down_only():
    s = _two_cells(beds=np.array([True, False]))
    assert s.aquifer_heads(np.array([12.0, 8.0]), np.array([True, True]))[0] == pytest.approx(8.5)
    s = _two_cells(beds=np.array([True, True]))
    assert s.aquifer_heads(np.array([12.0, 8.0]), np.array([True, True]))[0] == pytest.approx(10.0)
    s = _two_cells(beds=np.array([False, True]))   # below the bottom already: no change
    assert s.aquifer_heads(np.array([12.0, 4.0]), np.array([True, True]))[0] == pytest.approx(4.5)


def types_day(recharge, table=None):
    import types
    return types.SimpleNamespace(recharge=np.array([recharge]),
                                 aquifer_table=None if table is None else np.array([table]))


def test_aquifer_beds_need_a_leakance(tmp_path):
    from basinledger.coupling.swmm import site_config
    s = {"name": "campus", "inp": "x.inp", "outfalls": {"OUT1": "outfall:creek"}, "aquifer_beds": "beds.csv"}
    with pytest.raises(ValueError, match="aquifer_beds"):
        site_config(tmp_path / "c.toml", tmp_path, s, lambda b, p: b / p)
    s["aquifer_leakance"] = 1e-7
    assert site_config(tmp_path / "c.toml", tmp_path, s, lambda b, p: b / p).aquifer_beds == tmp_path / "beds.csv"


def test_a_bed_with_its_elevation_hangs_the_zone_there():
    """The zone's node is at 6 m; a bed cell 20 m up the creek, its head 21 m, counts as 1 m over its bed: 7 m."""
    s = _two_cells(beds=np.array([True, False]))
    s.aquifer_node_invert = np.array([6.0])
    s.bed_elevation = np.array([20.0, np.nan])
    assert s.aquifer_heads(np.array([21.0, 4.0]), np.array([True, True]))[0] == pytest.approx((7.0 + 4.0) / 2)


def test_the_zone_hung_at_each_cells_ground():
    """The zone's surface is at 6 m. A cell whose ground is 26 m with its head at 16 m counts 10 m under the zone's
    surface: -4 m, under the bottom (5 m), so its exchange runs down; the other, at the zone's ground, counts as
    it stands."""
    s = _two_cells()
    s.aquifer_surface = np.array([6.0])
    s.ground = np.array([26.0, 6.0])   # each column's ground (aquifer_ground)
    assert s.aquifer_heads(np.array([16.0, 5.5]), np.array([True, True]))[0] == pytest.approx((-4.0 + 5.5) / 2)


def test_the_split_always_adds_to_swmms_total():
    from basinledger.coupling.swmm import exchange_by_cell
    rng = np.random.default_rng(7)
    for _ in range(200):
        n, rows = 4, 30
        obj = rng.integers(0, n, rows)
        area = rng.uniform(1, 100, rows)
        head = rng.uniform(0, 20, rows)
        table = rng.uniform(5, 15, n)
        total = rng.normal(0, 50, n)
        on = rng.random(rows) > 0.1
        v = exchange_by_cell(obj, area, head, table, total, on, LEAKANCE)
        got = np.bincount(obj, weights=v, minlength=n)
        has = np.bincount(obj, weights=on.astype(float), minlength=n) > 0
        assert got[has] == pytest.approx(total[has], rel=1e-12, abs=1e-9)


def test_precipitation_rounding_covers_swmms_running_totals():
    """Kenney Fort's day 2922: 3,614.78 m3 of rain set, SWMM's totals 7.1e-6 m3 less after eight years of rain on
    292 km2 (about 1.8e9 m3 in its running totals). The bound covers it and stays far below a day's rain."""
    from basinledger.coupling.swmm import precipitation_rounding
    b = precipitation_rounding(1.8e9, 60.0, 1)
    assert 7.1e-6 < b < 1e-3
    assert precipitation_rounding(0.0, 60.0, 1) == 0.0

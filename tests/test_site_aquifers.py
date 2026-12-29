"""A site keeping its own SWMM aquifers beside MODFLOW 6 (coupling/swmm.py; docs/design.md, A site's own aquifers).

The synthetic campus over the synthetic aquifer, no surface model (examples/synthetic/site_groundwater.toml), with an
aquifer under its lawn. Each day the lawn's aquifer exchanges water with MODFLOW 6 as leakance x (its water table - the
head under it), computed by SWMM; what SWMM booked goes to (or comes from) the lawn's cells through the site's recharge.
The ledger stops any day a pair differs; the tests check the exchange from both models' sides, both ways, and that
a restart replays the heads it was given. The leakance may be one for the site or one for each subcatchment's zone
(``aquifer_leakance = {default, map}``): the last part has zones under the lawn and the lot.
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


def with_aquifer(folder, bottom=85.0, table=93.5, surface=100.0, zones=(("LAWN", "J2"),)):
    """The campus with an aquifer under its lawn (its bottom, starting water table and surface, m). ``zones``: the
    subcatchments with a groundwater zone, each with the node it drains to, all on the one [AQUIFERS] object."""
    text = INP.read_text()
    rows = "".join(f"{s} AQ1 {node} {surface} 0.0004 1 0 0 0 0 *\n" for s, node in zones)
    text = text.replace("[JUNCTIONS]", f"[AQUIFERS]\nAQ1 0.45 0.10 0.25 12.7 10 0 0.35 4.5 0 {bottom} {table} 0.30\n\n"
                        f"[GROUNDWATER]\n{rows}\n[JUNCTIONS]")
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


def assert_closes(t, held, day=1e-5):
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
    # (``day``: a day's, as a share of it)
    assert np.all(np.abs(t[K + "aquifer_residual"]) <= day * held)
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
    s.leakance = np.array([LEAKANCE])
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


# ---------- the leakance by subcatchment (aquifer_leakance = {default, map}) ----------
TWO = (("LAWN", "J2"), ("LOT", "J3"))   # zones under the lawn and the lot, both on the one [AQUIFERS] object
HELD_TWO = held_by() + held_by(area=0.75e4)


def leakance_map(folder, rows, head="object,leakance"):
    p = folder / "leakance.csv"
    p.write_text(head + "\n" + "".join(r + "\n" for r in rows))
    return p


def site_entry(leakance):
    return {"name": "campus", "inp": "x.inp", "outfalls": {"OUT1": "outfall:creek"}, "aquifer_leakance": leakance}


def test_a_leakance_table_read(tmp_path):
    """The table's map is read from beside the config, as a site's other maps are; a number has no map."""
    from basinledger.coupling.swmm import site_config
    s = site_config(tmp_path / "c.toml", tmp_path, site_entry({"default": 1e-10, "map": "maps/leakance.csv"}),
                    lambda b, p: b / p)
    assert (s.aquifer_leakance, s.aquifer_leakance_map) == (1e-10, tmp_path / "maps" / "leakance.csv")
    s = site_config(tmp_path / "c.toml", tmp_path, site_entry({"default": 0, "map": "k.csv"}), lambda b, p: b / p)
    assert (s.aquifer_leakance, s.aquifer_leakance_map) == (0.0, tmp_path / "k.csv")
    s = site_config(tmp_path / "c.toml", tmp_path, site_entry(1e-7), lambda b, p: b / p)
    assert (s.aquifer_leakance, s.aquifer_leakance_map) == (1e-7, None)
    raw = ALONE.read_text().replace('flooding = "outfall:creek"', 'flooding = "outfall:creek"\n'
                                    'aquifer_leakance = {default = 1e-10, map = "maps/k.csv"}')
    (tmp_path / "c.toml").write_text(raw)
    s = C.load(tmp_path / "c.toml").sites[0]
    assert (s.aquifer_leakance, s.aquifer_leakance_map) == (1e-10, tmp_path / "maps" / "k.csv")


@pytest.mark.parametrize("table, says", [
    ({"map": "k.csv"}, "it needs default, the leakance under every zone the map leaves out"),
    ({"default": 1e-10}, "it needs map"),
    ({"default": 1e-10, "map": "k.csv", "file": "k.csv"}, "aquifer_leakance = {default = <s-1>, map ="),
    ({"default": -1e-10, "map": "k.csv"}, "default is s-1, 0 or more"),
    ({"default": "1e-10", "map": "k.csv"}, "default is s-1, 0 or more"),
    ({"default": True, "map": "k.csv"}, "default is s-1, 0 or more"),
    ({"default": float("nan"), "map": "k.csv"}, "default is s-1, 0 or more"),
    ({"default": 1e-10, "map": 3}, "map is a CSV of object"),
    ({"default": 1e-10, "map": ""}, "map is a CSV of object"),
])
def test_a_leakance_table_refused(tmp_path, table, says):
    from basinledger.coupling.swmm import site_config
    with pytest.raises(ValueError, match=says):
        site_config(tmp_path / "c.toml", tmp_path, site_entry(table), lambda b, p: b / p)


def test_a_number_is_still_above_0(tmp_path):
    """Only a map's rows and its default may be 0; a number for the whole site stays above 0."""
    from basinledger.coupling.swmm import site_config
    for bad in (0, -1e-7, "1e-7", True):
        with pytest.raises(ValueError, match="aquifer_leakance is s-1, above 0"):
            site_config(tmp_path / "c.toml", tmp_path, site_entry(bad), lambda b, p: b / p)


def test_a_leakance_map_read(tmp_path):
    from basinledger.coupling.swmm import read_leakance
    p = leakance_map(tmp_path, ["LOT,4e-7,the outcrop", " LAWN ,0,"], head="object,leakance,note")
    assert read_leakance(p, ["LAWN", "LOT"], ["ROOF", "LAWN", "LOT"], "campus") == {"LOT": 4e-7, "LAWN": 0.0}
    assert read_leakance(leakance_map(tmp_path, []), ["LAWN"], ["LAWN"], "campus") == {}   # every zone the default's


@pytest.mark.parametrize("rows, head, says", [
    (["LOT,-1e-7"], "object,leakance", "line 2: LOT's leakance is s-1, 0 or more; got '-1e-7'"),
    (["LAWN,1e-7", "LOT,tight"], "object,leakance", "line 3: LOT's leakance is s-1, 0 or more; got 'tight'"),
    (["LOT,"], "object,leakance", "line 2: LOT's leakance is s-1, 0 or more; got ''"),
    (["LOT,nan"], "object,leakance", "LOT's leakance is s-1, 0 or more"),
    (["LOT,inf"], "object,leakance", "LOT's leakance is s-1, 0 or more"),
    (["ROOF,1e-7"], "object,leakance", r"line 2: 'ROOF' has no groundwater zone \(\[GROUNDWATER\]\) in its .inp"),
    (["POND,1e-7"], "object,leakance", "line 2: 'POND' isn't a subcatchment of its .inp"),
    (["AQ1,1e-7"], "object,leakance", r"'AQ1' isn't a subcatchment of its .inp.*\(with a zone: LAWN, LOT\)"),
    (["LOT,1e-7", "LAWN,1e-7", "LOT,2e-7"], "object,leakance", "line 4: LOT is on line 2 too; a zone has one leakance"),
    (["LOT,1e-7"], "subcatchment,leakance", "has columns object .* and leakance"),
    (["LOT,1e-7"], "object,k", r"it gives \['k', 'object'\]"),
    ([], "", "it gives nothing"),
])
def test_a_leakance_map_refused(tmp_path, rows, head, says):
    from basinledger.coupling.swmm import read_leakance
    with pytest.raises(ValueError, match=says):
        read_leakance(leakance_map(tmp_path, rows, head), ["LAWN", "LOT"], ["ROOF", "LAWN", "LOT"], "campus")


def test_a_missing_leakance_map_refused(tmp_path):
    from basinledger.coupling.swmm import read_leakance
    with pytest.raises(FileNotFoundError, match="site campus: no aquifer_leakance map at .*nowhere.csv"):
        read_leakance(tmp_path / "nowhere.csv", ["LAWN"], ["LAWN"], "campus")


def zoned(tmp_path, rows=None, default=LEAKANCE, missing=False):
    """The campus alone with zones under its lawn and its lot: a leakance for each from a map, or (no rows) one for
    both."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    inp = with_aquifer(tmp_path, zones=TWO)
    by = None if rows is None else tmp_path / "nowhere.csv" if missing else leakance_map(tmp_path, rows)
    cfg = SiteConfig("campus", inp, {"OUT1": "outfall:creek"}, "outfall:creek", MAP, aquifer_leakance=default,
                     aquifer_leakance_map=by)
    return SwmmSite(cfg, dt_start(), 60, tmp_path, modflow=True)


def test_a_bad_leakance_map_stops_the_site_at_start_up(tmp_path):
    """Read against the site's own .inp when the site starts, before SWMM opens it."""
    with pytest.raises(ValueError, match="'ROOF' has no groundwater zone"):
        zoned(tmp_path, ["ROOF,1e-7"])
    with pytest.raises(ValueError, match=r"'J2' isn't a subcatchment of its .inp.*\(with a zone: LAWN, LOT\)"):
        zoned(tmp_path, ["J2,1e-7"])
    with pytest.raises(ValueError, match="LOT is on line 2 too"):
        zoned(tmp_path, ["LOT,1e-7", "LOT,1e-7"])
    with pytest.raises(ValueError, match="LOT's leakance is s-1, 0 or more"):
        zoned(tmp_path, ["LOT,-1"])
    with pytest.raises(FileNotFoundError, match="no aquifer_leakance map"):
        zoned(tmp_path, [], missing=True)


def days_under(s, head, n=3):
    """A site's first days with ``head`` under every zone: each day's recharge per subcatchment, m3."""
    try:
        out = []
        for d in range(n):
            s.set_aquifer_heads(np.where(s.has_aquifer, head, np.nan))
            out.append(s.advance_day(d).recharge.copy())
    finally:
        s.finalize()
    return np.array(out)


def test_each_zone_exchanges_by_its_own_leakance(tmp_path):
    """Two subcatchments on one [AQUIFERS] object, the same water table and the same head under both: the lot's
    zone, at four times the lawn's leakance, passes four times the water per area, and the lawn's is what it passes
    with that leakance under the whole site. A zone at 0 passes nothing."""
    k = 1.0e-9      # small enough that a day's exchange hardly moves either zone's water table
    for head in (80.0, 99.0):   # down, and up
        s = zoned(tmp_path / f"map{head}", ["LOT,4e-9"], default=k)
        lawn, lot = s.subcatchments.index("LAWN"), s.subcatchments.index("LOT")
        assert s.leakance.tolist() == pytest.approx([np.nan, k, 4 * k], nan_ok=True)
        assert s.facts()["leakance"] is s.leakance
        by_map = days_under(s, head)
        one = days_under(zoned(tmp_path / f"one{head}", default=k), head)
        assert np.array_equal(by_map[:, lawn], one[:, lawn])
        assert np.all(np.sign(by_map[:, [lawn, lot]]) == np.sign(93.5 - head))
        assert by_map[:, lot] / 0.75e4 == pytest.approx(4 * one[:, lot] / 0.75e4, rel=0.01)
        assert by_map[:, lot] / 0.75e4 == pytest.approx(4 * by_map[:, lawn] / 1.5e4, rel=0.02)
        assert by_map[0, lot] / 0.75e4 / 86400.0 == pytest.approx(4 * k * (93.5 - head), rel=0.1)
        tight = days_under(zoned(tmp_path / f"tight{head}", ["LOT,0"], default=k), head)
        assert np.all(tight[:, lot] == 0.0)
        assert np.array_equal(tight[:, lawn], one[:, lawn])


def test_the_split_by_cell_with_a_leakance_for_each_zone():
    """Each row at its subcatchment's leakance: the shares still add to SWMM's totals, one leakance for every row is
    the number's split to the byte, and a zone at 0 (SWMM books nothing there) gets nothing."""
    from basinledger.coupling.swmm import exchange_by_cell
    rng = np.random.default_rng(11)
    for _ in range(200):
        n, rows = 4, 30
        obj = rng.integers(0, n, rows)
        area, head = rng.uniform(1, 100, rows), rng.uniform(0, 20, rows)
        table, total = rng.uniform(5, 15, n), rng.normal(0, 50, n)
        on = rng.random(rows) > 0.1
        k = rng.choice([0.0, 1e-10, 1e-7, 4e-7], n)
        total = np.where(k > 0, total, 0.0)
        v = exchange_by_cell(obj, area, head, table, total, on, k[obj])
        got = np.bincount(obj, weights=v, minlength=n)
        has = np.bincount(obj, weights=on.astype(float), minlength=n) > 0
        assert got[has] == pytest.approx(total[has], rel=1e-12, abs=1e-9)
        assert np.all(v[k[obj] == 0] == 0.0)
        assert np.array_equal(exchange_by_cell(obj, area, head, table, total, on, np.full(rows, LEAKANCE)),
                              exchange_by_cell(obj, area, head, table, total, on, LEAKANCE))


def cfg_zoned(tmp_path, rows=None, default=LEAKANCE):
    """The campus over MODFLOW 6 with zones under its lawn and its lot (``zoned``, coupled)."""
    cfg = C.load(ALONE)
    cfg.run_folder = RUNS
    tmp_path.mkdir(parents=True, exist_ok=True)
    by = None if rows is None else leakance_map(tmp_path, rows)
    cfg.sites = [dataclasses.replace(s, inp=with_aquifer(tmp_path, zones=TWO), aquifer_leakance=default,
                                     aquifer_leakance_map=by) for s in cfg.sites]
    return cfg


def run_by_zone(cfg, name, days):
    """A run's ledger, and each day's recharge under each of the site's subcatchments (m3, as SWMM booked it)."""
    b = basin(cfg, name, days)
    made = []
    try:
        book = b._site_day
        b._site_day = lambda site, d, L, rt: (made.append(np.array(d.recharge, float)), book(site, d, L, rt))[1]
        subcatchments = list(b.sites[0].subcatchments)
        b.run()
    finally:
        b.finalize()
    made = np.array(made)
    return b.ledger.table(), {s: made[:, i] for i, s in enumerate(subcatchments)}


def test_a_table_of_the_number_is_the_number(libmf6, tmp_path):
    """Every zone at the number, from the map or from its default: the run with the number, to the byte."""
    n = 15
    ta, a = run_by_zone(cfg_zoned(tmp_path / "a"), "site-leakance-number", n)
    tb, b = run_by_zone(cfg_zoned(tmp_path / "b", ["LOT,1.0e-7"]), "site-leakance-same", n)
    tc, c = run_by_zone(cfg_zoned(tmp_path / "c", ["LOT,1e-7", "LAWN,1e-7"], default=0.0), "site-leakance-all", n)
    assert_closes(ta, HELD_TWO)
    for t, made in ((tb, b), (tc, c)):
        assert set(t) == set(ta)
        for key in ta:
            assert np.array_equal(ta[key], t[key], equal_nan=True), key
        for s in a:
            assert np.array_equal(a[s], made[s]), s


def test_a_larger_leakance_under_one_zone(libmf6, tmp_path):
    """The lot's zone at four times the lawn's leakance, both draining into MODFLOW 6. On the first day the heads
    under both are the number's run's, so the lawn passes what it did and the lot more; after it the lawn's exchange
    moves only as far as the lot's water moves the head under the lawn. Every pair closes every day."""
    n = 30
    ta, a = run_by_zone(cfg_zoned(tmp_path / "a"), "site-leakance-number-30", n)
    tb, b = run_by_zone(cfg_zoned(tmp_path / "b", ["LOT,4e-7"]), "site-leakance-lot", n)
    assert_closes(ta, HELD_TWO)
    assert_closes(tb, HELD_TWO)
    assert np.all(a["LOT"] > 0) and np.all(a["LAWN"] > 0)
    assert b["LAWN"][0] == a["LAWN"][0]
    assert b["ROOF"][0] == a["ROOF"][0]
    assert 2.0 * a["LOT"][0] < b["LOT"][0] < 4.0 * a["LOT"][0]    # its water table falls faster within the day
    assert b["LOT"][:5].sum() > 2.0 * a["LOT"][:5].sum()
    assert b["LOT"].sum() > a["LOT"].sum()                         # and its zone has less left to give later
    assert b["LAWN"].sum() == pytest.approx(a["LAWN"].sum(), rel=0.02)
    assert not np.array_equal(b["LAWN"], a["LAWN"])                # through MODFLOW 6's head, a little
    np.testing.assert_allclose(tb[K + "deep_percolation"], b["LAWN"] + b["LOT"], rtol=1e-12, atol=1e-9)
    assert tb["recharge:received"].sum() > ta["recharge:received"].sum()


def test_check_lists_a_bad_leakance_map(libmf6, tmp_path):
    """``basinledger check`` starts the site, so the map's refusals are among its problems; a good one has none."""
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        problems, _ = Basin.check(cfg_zoned(tmp_path / "bad", ["ROOF,1e-7"]), run="site-leakance-check")
        assert len(problems) == 1 and "'ROOF' has no groundwater zone" in problems[0]
        assert Basin.check(cfg_zoned(tmp_path / "good", ["LOT,4e-7"]), run="site-leakance-check")[0] == []


def test_a_restart_with_a_leakance_map(libmf6, tmp_path):
    """Saved on day 6 and restarted: the replayed site has each zone's own leakance again, so the ledger is the
    unbroken run's to the byte."""
    n, rows = 12, ["LOT,4e-7"]
    a = run(cfg_zoned(tmp_path / "a", rows), "site-leakance-unbroken", n)
    w = basin(cfg_zoned(tmp_path / "w", rows), "site-leakance-warm", n)
    try:
        w.run(6)
        w.save(RUNS / "site-leakance-state")
    finally:
        w.finalize()
    b = run(cfg_zoned(tmp_path / "w", rows), "site-leakance-restarted", n, restart=RUNS / "site-leakance-state")
    ta, tb = a.ledger.table(), b.ledger.table()
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key


def test_links_say_the_leakance_is_by_subcatchment(tmp_path):
    from basinledger import compose
    d = compose.describe(cfg_zoned(tmp_path, ["LOT,4e-7"]))
    assert "the site's aquifers, leakance by subcatchment (leakance.csv)" in compose.text(d)
    assert "the site's aquifers\n" in compose.text(compose.describe(cfg_zoned(tmp_path))) + "\n"


def test_a_shared_run_takes_the_leakance_map(tmp_path):
    """``basinledger export`` packs the table's map with the run's other maps and names it where it lands."""
    from basinledger import share
    raw = ALONE.read_text()
    for rel in ("site/campus.inp", "maps/campus_recharge.csv", "weather/campus.csv"):
        raw = raw.replace(f'"{rel}"', f'"{(EX / rel).as_posix()}"')
    (tmp_path / "run.toml").write_text(raw.replace(
        'flooding = "outfall:creek"',
        'flooding = "outfall:creek"\naquifer_leakance = {default = 1e-10, map = "maps/k.csv"}'))
    (tmp_path / "maps").mkdir()
    (tmp_path / "maps" / "k.csv").write_text("object,leakance\nLAWN,1e-7\n")
    plan = share.plan(tmp_path / "run.toml")
    assert plan.files[tmp_path / "maps" / "k.csv"] == "data/k.csv"
    assert plan.strings[("sites", 0, "aquifer_leakance", "map")] == "data/k.csv"
    assert not plan.problems


# ---------- the .inp's own deep percolation (aquifer_deep = "inp") ----------
def own_deep_inp(folder, rule="0.6 * FU", zones=(("LAWN", "J2"),), **aquifer):
    """The campus with zones whose deep percolation is the .inp's own DEEP expression."""
    p = with_aquifer(folder, zones=zones, **aquifer)
    rows = "".join(f"{s} DEEP {rule}\n" for s, _ in zones)
    p.write_text(p.read_text().replace("[JUNCTIONS]", f"[GWF]\n{rows}\n[JUNCTIONS]"))
    return p


def cfg_own_deep(tmp_path, **kw):
    cfg = C.load(ALONE)
    cfg.run_folder = RUNS
    tmp_path.mkdir(parents=True, exist_ok=True)
    cfg.sites = [dataclasses.replace(s, inp=own_deep_inp(tmp_path, **kw), aquifer_deep="inp") for s in cfg.sites]
    return cfg


def test_aquifer_deep_read_and_checked(tmp_path):
    from basinledger.coupling.swmm import site_config

    def read(entry):
        return site_config(tmp_path / "c.toml", tmp_path, entry, lambda b, p: b / p)
    raw = {"name": "campus", "inp": "x.inp", "outfalls": {"OUT1": "outfall:creek"}, "aquifer_deep": "inp"}
    s = read(raw)
    assert (s.aquifer_deep, s.aquifer_leakance) == ("inp", None)
    for bad, says in (({"aquifer_deep": 0.6}, 'aquifer_deep is "inp"'),
                      ({"aquifer_leakance": 1e-7}, "two rules for the same water"),
                      ({"aquifer_beds": "beds.csv"}, "it needs aquifer_leakance"),
                      ({"aquifer_ground": "ground.csv"}, "it needs aquifer_leakance")):
        with pytest.raises(ValueError, match=says):
            read({**raw, **bad})


def test_aquifer_deep_needs_modflow_and_aquifers(tmp_path):
    def start(inp, modflow=True):
        cfg = SiteConfig("campus", inp, {"OUT1": "outfall:creek"}, "outfall:creek", MAP, aquifer_deep="inp")
        return SwmmSite(cfg, dt_start(), 60, tmp_path, modflow=modflow)
    with pytest.raises(ValueError, match="MODFLOW 6 isn't coupled"):
        start(own_deep_inp(tmp_path), modflow=False)
    with pytest.raises(ValueError, match="no aquifers"):
        start(INP)


def test_the_inps_own_share_reaches_modflow(libmf6, tmp_path):
    """Every pair closes on the .inp's rule, and it is what SWMM books: a larger share sends more down, none nothing."""
    n = 30
    t = {k: run(cfg_own_deep(tmp_path / f"s{k}", rule=f"{k} * FU"), f"site-own-deep-{k}", n).ledger.table()
         for k in (0.0, 0.3, 0.6)}
    for x in t.values():
        # SWMM's own error is larger on a storm day than under a leakance (FU changes fast as the soil wets): 4.0 m3 of
        # the 86,625 held on the worst day here, 5.2 of the 2,882 sent down in all (docs/design.md)
        assert_closes(x, held_by(), day=1e-4)
        assert abs(x[K + "aquifer_residual"].sum()) <= 5e-3 * max(x[K + "deep_percolation"].sum(), 1.0)
        assert np.all(x[K + "deep_percolation"] >= 0)
    down = {k: x[K + "deep_percolation"].sum() for k, x in t.items()}
    assert down[0.0] == 0.0
    assert 0.0 < down[0.3] < down[0.6]


def test_the_share_goes_to_the_cells_by_area(libmf6, tmp_path):
    b = basin(cfg_own_deep(tmp_path, zones=TWO), "site-own-deep-cells", 10)
    try:
        s, seen = b.sites[0], []
        rates = s.cell_rates
        s.cell_rates = lambda d, n, a: (seen.append((d, rates(d, n, a) * a)), seen[-1][1] / a)[1]
        b.run()
        m = s.map
        assert s.leakance is None and seen
        for d, got in seen:
            by = np.bincount(m.obj, weights=m.area, minlength=len(m.objects))
            want = np.bincount(m.node, weights=np.asarray(d.recharge)[m.obj] * m.area / by[m.obj], minlength=len(got))
            np.testing.assert_allclose(got, want, rtol=1e-9, atol=1e-9)
    finally:
        b.finalize()


def test_a_zone_that_sends_water_up_stops_the_run(libmf6, tmp_path):
    with pytest.raises(ValueError, match="brought water up under .*LAWN"):
        run(cfg_own_deep(tmp_path, rule="0 - 0.01"), "site-own-deep-up", 5)


def test_a_restart_with_the_inps_own_deep(libmf6, tmp_path):
    n = 12
    a = run(cfg_own_deep(tmp_path / "a"), "site-own-deep-unbroken", n)
    w = basin(cfg_own_deep(tmp_path / "w"), "site-own-deep-warm", n)
    try:
        w.run(6)
        w.save(RUNS / "site-own-deep-state")
    finally:
        w.finalize()
    b = run(cfg_own_deep(tmp_path / "w"), "site-own-deep-restarted", n, restart=RUNS / "site-own-deep-state")
    ta, tb = a.ledger.table(), b.ledger.table()
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key

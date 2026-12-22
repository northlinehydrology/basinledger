"""Placing water users (docs/design.md, "Placing water users"): a record to a scenario's user, wells, intakes,
returns and footprint on the synthetic examples, across the runs' model combinations (SWAT+ and MODFLOW 6, MODFLOW 6
alone, a SWMM site alone or over MODFLOW 6, users alone); the refusals, by the model a record asks for; a table to a
set of scenarios that loads and passes the start-up checks; land as a SWMM site in a case run from the first day; and
the capture map on a small steady model."""

from __future__ import annotations

import csv
import json
import subprocess
import sys

import numpy as np
import pytest

pytest.importorskip("shapely")

from basinledger import placement as P  # noqa: E402
from basinledger import scenarios as SC  # noqa: E402
from conftest import ROOT, RUNS  # noqa: E402

EX = ROOT / "examples" / "synthetic"
TOWN = EX / "town.toml"                    # SWAT+ and MODFLOW 6, a water system
BASIN = EX / "basin.toml"                  # SWAT+ and MODFLOW 6 (the large grid)
GROUND = EX / "groundwater.toml"           # MODFLOW 6 alone
SITE = EX / "site_alone.toml"              # a SWMM site alone
SITE_GW = EX / "site_groundwater.toml"     # a SWMM site over MODFLOW 6
ALONE = EX / "users_alone.toml"            # users on ledger-only routes
USER = {"component": "basinledger.testing:SyntheticUser", "config": str(EX / "scenarios" / "dc_b.toml")}


def _row(**kw):
    r = {"name": "u1", "x": "60", "y": "60", "area_m2": "2000", "online": "2010-12-01", "supply": "utility:town",
         "return": "sewer"}
    r.update({k: str(v) for k, v in kw.items()})
    return {k: v for k, v in r.items() if v != "None"}


def _rules(**options):
    return P.Rules(component=USER["component"], config=USER["config"], options=options)


@pytest.fixture(scope="module")
def town_hru_map(tmp_path_factory):
    """Osu_1hru's one HRU spread over the small grid's 100 cells, 1,000 m2 each (its 10 ha)."""
    p = tmp_path_factory.mktemp("maps") / "hru.csv"
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["object", "layer", "row", "col", "area_m2"])
        for r in range(10):
            for c in range(10):
                w.writerow(["hru0001", 0, r, c, 1000.0])
    return p


@pytest.fixture(scope="module")
def ctx(town_hru_map):
    return P.context_from_example(TOWN, hru_map=town_hru_map)


def test_the_context_from_an_example(ctx):
    assert ctx.swatplus and ctx.modflow6 and (ctx.grid.nrow, ctx.grid.ncol) == (10, 10)
    assert sorted(ctx.streams) == [r * 10 for r in range(10)]       # the river down the west edge
    assert all(v == ["cha01"] for v in ctx.streams.values())         # an "all:cha01" exchange map
    assert ctx.stations == {"hru0001": "s35610n127290e"} and "cha01" in ctx.channels
    assert ctx.systems == {"town"}
    assert sum(sum(v.values()) for v in ctx.hru_land.values()) == pytest.approx(1e5)


def test_a_footprint_is_the_stated_area_and_its_land_by_hru(ctx):
    p = P.place(P.record(_row()), ctx, _rules())
    fp = p.footprint
    assert fp.assumed and fp.area_m2 == pytest.approx(2000.0, rel=1e-9)
    assert sum(s * ctx.cell_area[c] for c, s in fp.cells.items()) == pytest.approx(fp.area_m2, rel=1e-9)
    assert fp.hru_m2 == {"hru0001": pytest.approx(fp.area_m2, rel=1e-9)}
    u = p.tables["users"][0]
    assert u["forcing"] == {"source": "swatplus", "station": "s35610n127290e"}
    assert (u["withdrawal"], u["return"]) == ("utility:town", "utility:town")
    assert u["phases"] == [{"from": "2010-12-01"}] and u["component"] == USER["component"]
    # phases pass through as Basin Ledger's: what they size is the component's business
    q = P.place(P.record(_row(online=None, phases=json.dumps([{"from": "2010-12-01", "config": {"withdrawal": 1e-4}},
                                                               {"from": "2011-03-01", "multiplier": 2}]))), ctx,
                _rules())
    assert q.tables["users"][0]["phases"][1] == {"from": "2011-03-01", "multiplier": 2}


def test_wells_spread_past_the_setback_and_split_by_weight(ctx):
    rules = _rules(well_count=3, well_setback_m=70.0, well_spacing_m=60.0, well_weights=[2, 1, 1])
    p = P.place(P.record(_row(supply="wells", **{"return": "outfall:u1"})), ctx, rules)
    w = p.tables["wells"][0]
    assert w["name"] == "u1_wells" and w["add"] and len(w["cells"]) == 3
    assert min(c[2] for c in w["cells"]) >= 3       # 70 m from the river's cell centers at 31.6 m cells
    xy = np.array([[c[2], c[1]] for c in w["cells"]], float) * ctx.grid.delr[0]
    d = np.hypot(*(xy[:, None] - xy[None]).transpose(2, 0, 1)) + np.eye(3) * 1e9
    assert d.min() >= 60.0
    assert [c[3] for c in w["cells"]] == pytest.approx([0.5, 0.25, 0.25])


def test_refusals(ctx):
    def refused(rules=None, **kw):
        with pytest.raises(P.PlacementError) as e:
            P.place(P.record(_row(**kw)), ctx, rules or _rules())
        return str(e.value)

    ledger = {"return": "outfall:u1"}
    assert "200 wells wanted" in refused(_rules(well_count=200), supply="wells", **ledger)
    assert "qualif" in refused(_rules(well_setback_m=1e4), supply="wells", **ledger)
    assert "outside the model grid" in refused(x=5000, y=5000)
    assert "needs a system" in refused(supply="wells", **{"return": "sewer"})
    assert "beyond intake_reach_m" in refused(_rules(intake_reach_m=1.0), supply="intake", x=250, **ledger)
    assert "no water system 'city'" in refused(supply="utility:city")
    assert "no SWMM site 'campus'" in refused(supply="offsite:x", **{"return": "swmm:campus:J3"})
    assert "is a return" in refused(supply="outfall:x")
    assert "no component" in refused(P.Rules())
    assert "which SWAT+'s project doesn't have" in refused(supply="intake:cha99", **ledger)
    lake = P.Context(ctx.grid, streams=ctx.streams, lakes={44, 45, 54, 55}, hru_land=ctx.hru_land, systems={"town"})
    with pytest.raises(P.PlacementError, match="on a lake's cells"):
        P.place(P.record(_row(x=158, y=158)), lake, _rules())
    no_hru = P.Context(ctx.grid, streams=ctx.streams, hru_land={c: v for c, v in ctx.hru_land.items() if c % 10 < 5},
                       systems={"town"})
    with pytest.raises(P.PlacementError, match="no SWAT.* HRU under them"):
        P.place(P.record(_row(x=158, y=158)), no_hru, _rules())
    for bad, msg in ((dict(name="U1"), "lower case"), (dict(impervious=2), "share"), (dict(area_m2="x"), "number"),
                     (dict(online="soon"), "not a date"), (dict(detention_m3=10), "go together"),
                     (dict(detention_m3=10, release_m3s=0.1), "give impervious"), (dict(mw=5), "unknown columns")):
        with pytest.raises(P.PlacementError, match=msg):
            P.record(_row(**bad))


def test_routes_snapped_named_and_passed_through(ctx):
    p = P.place(P.record(_row(supply="intake", **{"return": "stream"})), ctx, _rules())
    assert p.tables["places_of_use"] == [{"name": "u1_intake", "channel": "cha01"}]
    assert p.tables["point_sources"] == [{"name": "u1_out", "channel": "cha01"}]
    u = p.tables["users"][0]
    assert (u["withdrawal"], u["return"]) == ("swat:place_of_use:u1_intake", "swat:point_source:u1_out")
    # snapped from a stated point instead of the site's middle: 250 m out is beyond the reach, the river's edge isn't
    with pytest.raises(P.PlacementError, match="beyond intake_reach_m"):
        P.place(P.record(_row(supply="offsite:x", return_at="300 150", **{"return": "stream"})), ctx,
                _rules(intake_reach_m=100.0))
    p = P.place(P.record(_row(x=300, y=150, area_m2=None, supply="offsite:x", return_at="20 150",
                              **{"return": "stream"})), ctx, _rules(intake_reach_m=100.0))
    assert p.channel == "cha01"
    res = next(iter(ctx.reservoirs), "res1")
    p = P.place(P.record(_row(supply=f"intake:res:{res}", **{"return": "ground"})), ctx, _rules())
    assert p.tables["places_of_use"] == [{"name": "u1_intake", "reservoir": res}]
    g = p.tables["ground"][0]
    assert sum(c[3] for c in g["cells"]) == pytest.approx(p.footprint.area_m2)
    p = P.place(P.record(_row(supply="reuse:town", reuse_capacity=1e-4, backup="wells")), ctx, _rules())
    assert p.tables["utilities"][0]["sources"] == [{"route": "effluent:town", "priority": 1, "capacity": 1e-4},
                                                   {"route": "well:u1_wells", "priority": 2}]
    assert (p.tables["users"][0]["withdrawal"], p.tables["users"][0]["return"]) == ("utility:u1_reuse",
                                                                                    "utility:town")
    # a point with no area: no footprint; its well and ground return at its own cell
    p = P.place(P.record(_row(area_m2=None, supply="wells", **{"return": "ground"})), ctx, _rules(well_reach_m=0))
    assert p.footprint is None and p.tables["ground"][0]["cells"] == [[0, 8, 1, 1.0]]
    assert p.tables["wells"][0]["cells"] == [[0, 8, 1, 1.0]]


def test_a_consumed_only_record_has_no_return(ctx):
    p = P.place(P.record(_row(supply="offsite:x", **{"return": "none"})), ctx, _rules())  # B13
    assert "return" not in p.tables["users"][0]


def test_a_record_in_another_crs(town_hru_map):
    pytest.importorskip("pyproj")
    g = P.context_from_example(TOWN, crs="EPSG:3857", hru_map=town_hru_map)
    from pyproj import Transformer
    lon, lat = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform(60.0, 60.0)
    a = P.place(P.record(_row(x=None, y=None, lon=lon, lat=lat)), g, _rules())
    b = P.place(P.record(_row()), g, _rules())
    assert a.footprint.area_m2 == pytest.approx(b.footprint.area_m2, rel=1e-6)
    assert a.footprint.cells.keys() == b.footprint.cells.keys()
    with pytest.raises(P.PlacementError, match="CRS isn't stated"):
        P.place(P.record(_row(x=None, y=None, lon=lon, lat=lat)), P.context_from_example(TOWN), _rules())


# ---------- the runs' model combinations ----------

def test_modflow6_alone():
    c = P.context_from_example(GROUND)
    assert c.modflow6 and not c.swatplus and not c.sites
    p = P.place(P.record(_row(supply="wells", **{"return": "ground"})), c, _rules(well_count=2))
    assert len(p.tables["wells"][0]["cells"]) == 2 and p.tables["ground"]
    for kw in (dict(supply="intake"), dict(supply="wells", **{"return": "stream:cha01"}),
               dict(supply="swat:place_of_use:x")):
        with pytest.raises(P.PlacementError, match="needs SWAT\\+, and the run has no SWAT\\+"):
            P.place(P.record(_row(**kw)), c, _rules())


def test_a_site_alone():
    c = P.context_from_example(SITE)
    assert not c.modflow6 and not c.swatplus and c.sites["campus"] >= {"J1", "J3", "ST1", "OUT1"}
    p = P.place(P.record(_row(x=None, y=None, area_m2=None, supply="offsite:x", **{"return": "swmm:campus:J3"})),
                c, _rules())
    assert p.tables["users"][0]["return"] == "swmm:campus:J3" and p.footprint is None
    for kw, msg in ((dict(supply="wells"), "needs MODFLOW 6, and the run has no MODFLOW 6"),
                    (dict(supply="offsite:x", **{"return": "ground"}), "needs MODFLOW 6"),
                    (dict(supply="intake"), "needs SWAT\\+"),
                    (dict(supply="offsite:x", **{"return": "swmm:campus:J9"}), "has no node 'J9'"),
                    (dict(supply="offsite:x", **{"return": "swmm:mall:J3"}), "no SWMM site 'mall'")):
        with pytest.raises(P.PlacementError, match=msg):
            P.place(P.record(_row(**kw)), c, _rules())


def test_drawing_from_a_sites_pond():
    c = P.context_from_example(EX / "site_reuse.toml")
    assert c.site_withdrawals == {"campus": {"ST1"}}
    row = dict(x=None, y=None, area_m2=None, supply="swmm:campus:ST1", **{"return": "outfall:u"})
    assert P.place(P.record(_row(**row)), c, _rules()).tables["users"][0]["withdrawal"] == "swmm:campus:ST1"
    with pytest.raises(P.PlacementError, match="draw only from the storage units"):
        P.place(P.record(_row(**{**row, "supply": "swmm:campus:J3"})), c, _rules())


def test_a_site_over_modflow6():
    c = P.context_from_example(SITE_GW)
    assert c.modflow6 and not c.swatplus and "campus" in c.sites
    p = P.place(P.record(_row(x=700, y=700, supply="wells", **{"return": "swmm:campus:J3"})), c, _rules())
    assert p.tables["wells"] and p.tables["users"][0]["return"] == "swmm:campus:J3"
    assert p.footprint.hru_m2 == {}                  # no SWAT+: no HRUs under it


def test_users_alone():
    c = P.context_from_example(ALONE)
    assert not c.modflow6 and not c.swatplus and not c.sites
    p = P.place(P.record(_row(x=None, y=None, area_m2=None, supply="offsite:x", **{"return": "outfall:y"})), c,
                _rules())
    assert list(p.tables) == ["users"]
    with pytest.raises(P.PlacementError, match="needs MODFLOW 6"):
        P.place(P.record(_row(supply="wells")), c, _rules())
    with pytest.raises(P.PlacementError, match="neither MODFLOW 6 nor SWAT"):   # a footprint nothing would use
        P.place(P.record(_row(x=None, y=None, supply="offsite:x", **{"return": "outfall:y"})), c, _rules())


@pytest.mark.parametrize("example,row", [
    (TOWN, dict(supply="wells", **{"return": "stream"})),
    (GROUND, dict(supply="wells", **{"return": "ground"})),
    (SITE, dict(x=None, y=None, area_m2=None, supply="offsite:x", **{"return": "swmm:campus:J3"})),
    (SITE_GW, dict(x=700, y=700, supply="wells", **{"return": "swmm:campus:J3"})),
    (ALONE, dict(x=None, y=None, area_m2=None, supply="offsite:x", **{"return": "outfall:y"})),
], ids=["swatplus-modflow6", "modflow6", "site", "site-modflow6", "users-alone"])
def test_each_combination_passes_the_start_up_checks(libmf6, example, row, tmp_path):
    """A placed record's case passes Basin Ledger's own start-up checks on each kind of run (no day run)."""
    if example in (SITE, SITE_GW):
        pytest.importorskip("epaswmm_bmi")
    if example == TOWN:
        from basinledger.config import swatplus_refdata
        if not (swatplus_refdata() / "Osu_1hru").is_dir():
            pytest.skip("no SWAT+ refdata")
    c = P.context_from_example(example)
    placed, refused = P.place_all([P.record(_row(**row))], c, _rules())
    assert not refused, refused
    s = SC.load_set(P.write_set(P.scenario_set(placed, example, "set", base=tmp_path,
                                               folder=RUNS / f"placement-{example.stem}", warm_up={"days": 10},
                                               run={"days": 20}), tmp_path / "set.toml"))
    # in a process of its own: libmf6 holds one model a process
    code = ("import sys; from basinledger import scenarios as SC; from basinledger.driver import Basin; "
            f"cfg, _ = SC.case_config(SC.load_set({str(s.path)!r}), 'u1'); p, _ = Basin.check(cfg); "
            "print(p); sys.exit(1 if p else 0)")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr[-2000:]


def test_a_vertex_grid(tmp_path, libmf6):
    """On a DISV grid (cells of 79 m refined to 40 m): cells as [layer, icell2d], the footprint's area and its HRU's
    land exact, the river's channel snapped, and the case through the start-up checks."""
    hmap = tmp_path / "hru.csv"
    rows = list(csv.DictReader(open(EX / "maps" / "disv_recharge.csv")))
    with open(hmap, "w", newline="") as f:
        w = csv.DictWriter(f, ["object", "layer", "icell2d", "area_m2"])
        w.writeheader()
        w.writerows({**r, "object": "hru0001"} for r in rows)
    c = P.context_from_example(EX / "disv.toml", hru_map=hmap)
    assert c.grid.grid_type == "vertex" and c.streams and set(sum(c.streams.values(), [])) == {"cha01"}
    x, y = float(np.mean(c.xc)), float(np.mean(c.yc))
    p = P.place(P.record(_row(x=x, y=y, area_m2=3000, supply="wells", **{"return": "stream"})), c,
                _rules(well_count=2))
    assert p.footprint.area_m2 == pytest.approx(3000.0, rel=1e-9)
    assert p.footprint.hru_m2 == {"hru0001": pytest.approx(3000.0, rel=1e-9)}
    assert all(len(cell) == 3 for cell in p.tables["wells"][0]["cells"])      # layer, icell2d, weight
    assert p.tables["point_sources"] == [{"name": "u1_out", "channel": "cha01"}]
    g = P.place(P.record(_row(x=x, y=y, area_m2=3000, supply="offsite:x", **{"return": "ground"})), c, _rules())
    assert sum(cell[2] for cell in g.tables["ground"][0]["cells"]) == pytest.approx(3000.0)
    s = SC.load_set(P.write_set(P.scenario_set([p], EX / "disv.toml", "set", base=tmp_path,
                                               folder=RUNS / "placement-disv", warm_up={"days": 10},
                                               run={"days": 20}), tmp_path / "set.toml"))
    code = ("import sys; from basinledger import scenarios as SC; from basinledger.driver import Basin; "
            f"cfg, _ = SC.case_config(SC.load_set({str(s.path)!r}), 'u1'); p, _ = Basin.check(cfg); "
            "print(p); sys.exit(1 if p else 0)")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr[-2000:]


# ---------- bulk ----------

def _table(tmp_path):
    rows = [_row(name="a", supply="wells", group="g1", **{"return": "stream"}),
            _row(name="b", x=250, y=250, group="g1", online=None,
                 phases=json.dumps([{"from": "2010-11-15"}, {"from": "2011-03-01", "multiplier": 2}])),
            _row(name="c", supply="wells", well_count=500, **{"return": "outfall:c"})]   # refused
    p = tmp_path / "records.csv"
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, keys)
        w.writeheader()
        w.writerows(rows)
    return p


def test_a_table_becomes_a_set_that_loads(ctx, tmp_path):
    placed, refused = P.place_all(P.read_table(_table(tmp_path)), ctx, _rules())
    assert [p.name for p in placed] == ["a", "b"] and [r.record for r in refused] == ["c"]
    for by, n in (("record", 2), ("group", 1), ("all", 1)):
        s = P.scenario_set(placed, TOWN, "users", by=by, base=tmp_path, warm_up={"days": 30}, run={"days": 60})
        loaded = SC.load_set(P.write_set(s, tmp_path / f"{by}.toml"))
        assert len(loaded.scenarios) == n
        for case in loaded.cases:
            SC.case_config(loaded, case)
            assert not SC.from_first_day(loaded, case)
    cfg, _ = SC.case_config(loaded, "users")
    assert {u.name for u in cfg.users} >= {"a", "b"}
    assert P.report(placed, refused).count("\n- ") >= 3


def test_a_geojson_table(ctx, tmp_path):
    f = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[[100, 100], [160, 100], [160, 160],
                                                                             [100, 160], [100, 100]]]},
         "properties": {"name": "poly", "supply": "utility:town", "return": "sewer"}},
        {"type": "Feature", "geometry": None, "properties": {"name": "nowhere", "supply": "offsite:x"}}]}
    (tmp_path / "t.geojson").write_text(json.dumps(f))
    records = P.read_table(tmp_path / "t.geojson")
    assert records[1].geometry is None and records[0].crs == "EPSG:4326"
    for r in records:
        r.crs = None   # the test grid's own coordinates
    placed, refused = P.place_all(records, ctx, _rules())
    assert not refused and placed[0].footprint.area_m2 == pytest.approx(3600.0)


def test_overlapping_records_refused(ctx):
    placed, _ = P.place_all([P.record(_row(name="a")), P.record(_row(name="b", x=70))], ctx, _rules())
    with pytest.raises(ValueError, match="share"):
        P.scenario_set(placed, TOWN, "x", by="all")


def test_the_command_line(town_hru_map, tmp_path, capsys):
    from basinledger.__main__ import main
    out = tmp_path / "placed.toml"
    args = ["place", str(_table(tmp_path)), "--example", str(TOWN), "--hru-map", str(town_hru_map), "--out", str(out),
            "--component", USER["component"], "--config", USER["config"]]
    assert main(args + ["--by", "group", "--warm-up-days", "30", "--days", "60"]) == 0
    text = capsys.readouterr().out
    assert "| a |" in text and "Refused:" in text and "- c:" in text
    assert list(SC.load_set(out).scenarios) == ["g1"]                   # a and b together; c refused
    assert main(args + ["--strict"]) == 1


# ---------- land ----------

@pytest.fixture(scope="module")
def basin_ctx(tmp_path_factory):
    """The large synthetic grid (50 m cells) with Osu_1hru's 10 ha on 40 cells in its middle."""
    p = tmp_path_factory.mktemp("maps") / "hru.csv"
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["object", "layer", "row", "col", "area_m2"])
        for r in range(18, 22):
            for c in range(26, 36):
                w.writerow(["hru0001", 0, r, c, 2500.0])
    return P.context_from_example(BASIN, hru_map=p), p


def test_land_files(basin_ctx, tmp_path):
    import datetime as dt

    from basinledger import land as L
    c, hmap = basin_ctx
    x, y = c.xc[20 * c.grid.ncol + 30], c.yc[20 * c.grid.ncol + 30]
    row = _row(x=x, y=y, area_m2=8000, supply="wells", impervious=0.6, detention_m3=300, release_m3s=0.01,
               **{"return": "stream:cha01"})
    p = P.place(P.record(row), c, _rules())
    t, src, notes = L.site(p, c, tmp_path, dt.date(2010, 1, 1), dt.date(2010, 3, 2))
    assert src == [{"name": "u1_storm", "channel": "cha01"}]
    fp = dict(csv.reader(open(t["footprint"])))
    assert float(fp["hru0001"]) == pytest.approx(0.6 * 8000, rel=1e-6)
    inp = open(t["inp"]).read()
    assert "ST1" in inp and "OR1" in inp and "VARIABLE_STEP        0" in inp
    area = float(next(ln.split()[3] for ln in inp.splitlines() if ln.startswith("POND Storage")))
    assert area * L.SiteDesign().pond_depth_m == pytest.approx(300.0, rel=1e-6)     # the stated detention
    d = float(next(ln.split()[2] for ln in inp.splitlines() if ln.startswith("OR1 CIRCULAR")))
    q = 0.61 * np.pi * d ** 2 / 4 * np.sqrt(2 * 9.80665 * 2.0)
    assert q == pytest.approx(0.01, rel=1e-3)                                       # the stated release, full
    out = L.hru_map_without(hmap, tmp_path / "hru_without.csv", c, [(p, 0.6)])
    before = sum(float(r["area_m2"]) for r in csv.DictReader(open(hmap)))
    after = sum(float(r["area_m2"]) for r in csv.DictReader(open(out)))
    assert before - after == pytest.approx(0.6 * 8000, rel=1e-6)
    with pytest.raises(P.PlacementError, match="name the channel"):  # basin.toml has no exchange map to snap by
        L.site(P.place(P.record(_row(x=x, y=y, area_m2=8000, supply="wells", impervious=0.6,
                                     **{"return": "outfall:u"})), c, _rules()),
               c, tmp_path / "x", dt.date(2010, 1, 1), dt.date(2010, 3, 2))
    q = P.place(P.record(_row(x=x, y=y, area_m2=8000, supply="wells", impervious=0.6, storm_to="stream:cha01",
                              **{"return": "outfall:u"})), c, _rules())
    _, src, off = L.site(q, c, tmp_path / "off", dt.date(2010, 1, 1), dt.date(2010, 3, 2))
    assert "ST1" not in open(tmp_path / "off" / "u1.inp").read() and "no detention" in off[1]
    # reusing its own pond's water: the site lists the pond with the stated minimum depth
    own = P.place(P.record(_row(x=x, y=y, area_m2=8000, supply="swmm:u1:ST1", impervious=0.6, detention_m3=300,
                                release_m3s=0.01, storm_to="stream:cha01", **{"return": "outfall:u"})), c, _rules())
    with pytest.raises(P.PlacementError, match="withdraw_min_depth_m"):
        L.site(own, c, tmp_path / "own", dt.date(2010, 1, 1), dt.date(2010, 3, 2))
    t, _, _ = L.site(own, c, tmp_path / "own", dt.date(2010, 1, 1), dt.date(2010, 3, 2),
                     L.SiteDesign(withdraw_min_depth_m=0.3))
    assert t["withdrawals"] == {"ST1": 0.3}
    with pytest.raises(P.PlacementError, match="needs detention_m3"):
        P.place(P.record(_row(x=x, y=y, area_m2=8000, supply="swmm:u1:ST1", impervious=0.6,
                              **{"return": "outfall:u"})), c, _rules())
    # without SWAT+ a site has no footprint and needs the run's forcing for its rain
    sg = P.context_from_example(SITE_GW)
    r = P.place(P.record(_row(x=700, y=700, supply="offsite:x", impervious=0.5, **{"return": "outfall:u"})), sg,
                _rules())
    with pytest.raises(P.PlacementError, match="forcing"):
        L.site(r, sg, tmp_path / "gw", dt.date(2010, 1, 1), dt.date(2010, 3, 2))
    t, src, _ = L.site(r, sg, tmp_path / "gw", dt.date(2010, 1, 1), dt.date(2010, 3, 2),
                       L.SiteDesign(rain="forcing:campus"))
    assert "footprint" not in t and t["recharge_map"] and t["outfalls"] == {"OUT1": "outfall:u1_storm"} and not src
    with pytest.raises(ValueError, match="land settings"):
        P.scenario_set([r], SITE_GW, "x")


def test_a_land_case_runs_from_the_first_day(swatplus, basin_ctx, tmp_path):
    """A record's land in a set: the case runs from the run's first day with its ground handed to SWMM; the warm-up
    and the baseline are as before; the site's water reaches cha01."""
    pytest.importorskip("epaswmm_bmi")
    from basinledger import attribution as A
    from basinledger import land as L
    c, _ = basin_ctx
    x, y = c.xc[20 * c.grid.ncol + 30], c.yc[20 * c.grid.ncol + 30]
    row = _row(x=x, y=y, area_m2=8000, supply="wells", impervious=0.6, detention_m3=300, release_m3s=0.01,
               online="2010-01-20", **{"return": "stream:cha01"})
    placed, refused = P.place_all([P.record(row)], c, _rules(well_count=2))
    assert not refused
    land = L.Land.for_example(BASIN, tmp_path / "land", c, days=60)
    s = P.scenario_set(placed, BASIN, "land", base=tmp_path, folder=RUNS / "placement-land",
                       warm_up={"days": 20}, run={"days": 60}, land=land)
    path = P.write_set(s, tmp_path / "set.toml")
    loaded = SC.load_set(path)
    assert SC.from_first_day(loaded, "u1") and not SC.from_first_day(loaded, "baseline")
    SC.run_set(path, workers=2, fresh=True, log=lambda m: None)
    cases = {k: A.read_case(loaded.folder / "cases" / k)["ledger"] for k in loaded.cases}
    t, b = cases["u1"], cases["baseline"]
    assert len(t["site:u1:outflow"]) == 60 and np.nansum(t["site:u1:outflow"]) > 0
    assert np.nansum(t["route:swat:point_source:u1_storm:delivered"]) == pytest.approx(
        np.nansum(t["site:u1:outflow"]) + np.nansum(t["site:u1:flooding"]), rel=1e-6)  # float32 point sources
    assert np.nansum(t["site:u1:swat_land:et"][:20]) > 0      # the land is the site's from day 1
    assert "site:u1:outflow" not in b



def test_two_records_with_land_in_one_scenario(swatplus, basin_ctx, tmp_path):
    """Two records with land grouped in one scenario: a site each, each in its own worker, each footprint its own
    impervious land, and both sites' water reaching cha01."""
    pytest.importorskip("epaswmm_bmi")
    from basinledger import attribution as A
    from basinledger import land as L
    c, _ = basin_ctx
    rows = []
    for i, col in ((1, 28), (2, 33)):
        x, y = c.xc[20 * c.grid.ncol + col], c.yc[20 * c.grid.ncol + col]
        rows.append(_row(name=f"u{i}", x=x, y=y, area_m2=4000, supply="wells", impervious=0.6, detention_m3=150,
                         release_m3s=0.005, group="pair", **{"return": "stream:cha01"}))
    placed, refused = P.place_all([P.record(r) for r in rows], c, _rules(well_count=1))
    assert not refused and not P.overlaps(placed)
    land = L.Land.for_example(BASIN, tmp_path / "land", c, days=30)
    s = P.scenario_set(placed, BASIN, "pair", base=tmp_path, folder=RUNS / "placement-pair", by="group",
                       warm_up={"days": 10}, run={"days": 30}, land=land)
    sc = s["scenario"][0]
    assert [x["name"] for x in sc["sites"]] == ["u1", "u2"]
    for x in sc["sites"]:
        assert sum(float(r["area_m2"]) for r in csv.DictReader(open(x["footprint"]))) == pytest.approx(0.6 * 4000,
                                                                                                    rel=1e-6)
    path = P.write_set(s, tmp_path / "set.toml")
    loaded = SC.load_set(path)
    SC.run_set(path, workers=2, fresh=True, log=lambda m: None)
    t = A.read_case(loaded.folder / "cases" / "pair")["ledger"]
    for u in ("u1", "u2"):
        assert np.nansum(t[f"site:{u}:outflow"]) > 0
        assert np.nansum(t[f"route:swat:point_source:{u}_storm:delivered"]) == pytest.approx(
            np.nansum(t[f"site:{u}:outflow"]) + np.nansum(t[f"site:{u}:flooding"]), rel=1e-6)


# ---------- capture map ----------

def _steady(ws):
    flopy = pytest.importorskip("flopy")
    sim = flopy.mf6.MFSimulation(sim_name="cap", sim_ws=str(ws), exe_name="mf6")
    flopy.mf6.ModflowTdis(sim, nper=1, perioddata=[(1.0, 1, 1.0)], time_units="days")
    flopy.mf6.ModflowIms(sim, complexity="simple", outer_dvclose=1e-9, inner_dvclose=1e-10, rcloserecord=1e-6)
    gwf = flopy.mf6.ModflowGwf(sim, modelname="gwf")
    flopy.mf6.ModflowGwfdis(gwf, length_units="meters", nlay=1, nrow=5, ncol=12, delr=100.0, delc=100.0, top=20.0,
                            botm=0.0)
    flopy.mf6.ModflowGwfic(gwf, strt=12.0)
    flopy.mf6.ModflowGwfnpf(gwf, k=10.0, icelltype=0)
    flopy.mf6.ModflowGwfrch(gwf, stress_period_data={0: [((0, r, c), 5e-4) for r in range(5) for c in range(12)]})
    flopy.mf6.ModflowGwfriv(gwf, stress_period_data={0: [((0, r, 0), 10.0, 500.0, 8.0) for r in range(5)]},
                            pname="riv")
    flopy.mf6.ModflowGwfdrn(gwf, stress_period_data={0: [((0, r, 11), 10.0, 500.0) for r in range(5)]},
                            pname="drn")
    flopy.mf6.ModflowGwfoc(gwf)
    sim.write_simulation(silent=True)
    with open(ws / "reaches.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["object", "layer", "row", "col"])
        for r in range(5):
            w.writerow(["west", 0, r, 0])
            w.writerow(["east", 0, r, 11])
    return ws


def test_a_capture_map(libmf6, tmp_path):
    from basinledger.capture_map import capture_map, write
    ws = _steady(tmp_path / "model")
    cells = [(0, 2, 2), (0, 2, 6), (0, 2, 9)]
    res = capture_map(ws, cells, rate=50.0, reaches=ws / "reaches.csv", workers=2, nice=0)
    for s, cl in zip(res.shares, res.closure):
        assert abs(cl) < 1e-6                       # steady: all of the well's water is taken from the boundaries
        assert set(s) == {"west", "east"}
    west = [s["west"] for s in res.shares]
    assert west[0] > west[1] > west[2] and west[0] > 0.5 > west[2]   # the nearer stream gives more
    rows = list(csv.DictReader(open(write(res, tmp_path / "capture.csv"))))
    assert {r["source"] for r in rows} >= {"west", "east", "closure"}


def test_land_uses_by_phase_become_a_scenarios_land_change(ctx, tmp_path):
    """A phase's land_use, on the record's stated HRUs, is a [land_change] row on the phase's date; the phases the
    user gets carry none; the set writes the scenario's schedule, which the case adds to [land_change] and runs from
    the run's first day."""
    import datetime as dt
    phases = [{"from": "2010-12-01", "multiplier": 0, "land_use": "gras_lum"},
              {"from": "2011-06-01", "multiplier": 1, "land_use": "urbn_lum"}]
    row = _row(online=None, phases=json.dumps(phases), hrus=json.dumps({"hru0001": 2000}))
    p = P.place(P.record(row), ctx, _rules())
    assert p.land_rows == [("hru0001", dt.date(2010, 12, 1), "gras_lum"), ("hru0001", dt.date(2011, 6, 1), "urbn_lum")]
    assert [set(x) for x in p.tables["users"][0]["phases"]] == [{"from", "multiplier"}] * 2
    assert any("land use by phase" in n for n in p.notes)
    s = P.scenario_set([p], TOWN, "set", base=tmp_path, warm_up={"days": 10}, run={"days": 20})
    assert s["scenario"][0]["land_change"] == "set_land/u1.csv"
    assert (tmp_path / "set_land" / "u1.csv").read_text().splitlines() == [
        "hru,date,land_use", "hru0001,2010-12-01,gras_lum", "hru0001,2011-06-01,urbn_lum"]
    loaded = SC.load_set(P.write_set(s, tmp_path / "set.toml"))
    assert SC.from_first_day(loaded, "u1")
    cfg, _ = SC.case_config(loaded, "u1")
    assert cfg.land_change.schedule[-1] == (tmp_path / "set_land" / "u1.csv").resolve()
    with pytest.raises(ValueError, match="give base"):
        P.scenario_set([p], TOWN, "set")


@pytest.mark.parametrize("kw, why", [
    (dict(hrus=None), "give hrus"),
    (dict(impervious=0.5), "not both"),
    (dict(phases=json.dumps([{"from": "2010-12-01", "land_use": "site:east"}])), "SWAT\\+ land use"),
])
def test_land_uses_by_phase_refused(ctx, kw, why):
    row = dict(online=None, phases=json.dumps([{"from": "2010-12-01", "land_use": "gras_lum"}]),
               hrus=json.dumps({"hru0001": 2000}))
    row.update(kw)
    with pytest.raises(P.PlacementError, match=why):
        P.place(P.record(_row(**row)), ctx, _rules())


def test_land_uses_by_phase_need_swatplus():
    c = P.context_from_example(GROUND)
    row = _row(online=None, phases=json.dumps([{"from": "2010-12-01", "land_use": "gras_lum"}]),
               hrus=json.dumps({"hru0001": 2000}), supply="offsite:x", **{"return": "outfall:y"})
    with pytest.raises(P.PlacementError, match="needs SWAT\\+"):
        P.place(P.record(row), c, _rules())

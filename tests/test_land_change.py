"""Dated land change on SWAT+'s HRUs (docs/design/dated-land-change.md, coupling/landchange.py).

The schedule and its checks, the curve number clones written into the run's copy, and the day's books, without a
model: the plan reads and writes SWAT+'s files, and the day runs on a stand-in for swatplus-bmi that holds land uses,
areas and water the way SWAT+'s ``lu_change`` does (the water stays, the plants go). The runs through SWAT+ itself are
in test_land_change_run.py.
"""

from __future__ import annotations

import datetime as dt
import json
import importlib.util
import warnings
from pathlib import Path

import numpy as np
import pytest

from basinledger.coupling import landchange as LC
from basinledger.ledger import Ledger

EX = Path(__file__).resolve().parents[1] / "examples" / "synthetic"
_spec = importlib.util.spec_from_file_location("landchange_example", EX / "landchange.py")
X = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(X)


def _refdata():
    from basinledger.config import swatplus_refdata
    if not (swatplus_refdata() / "Osu_1hru").is_dir():
        pytest.skip(f"no SWAT+ refdata at {swatplus_refdata()}: uv run swatplus-bmi build, or set SWATPLUS_REFDATA")


@pytest.fixture
def project(tmp_path):
    _refdata()
    return X.write(tmp_path / "osu")


def schedule(tmp_path, rows, name="changes.csv"):
    path = tmp_path / name
    path.write_text("hru,date,land_use\n" + "".join(f"{h},{d},{lu}\n" for h, d, lu in rows))
    return path


def settings(*files, groups=None):
    return LC.Settings(tuple(files), groups)


# ---------- the config and the schedule ----------
def test_settings():
    s = LC.settings("x", Path("/a"), {"schedule": "land/c.csv", "groups": "g.csv"})
    assert s.schedule == (Path("/a/land/c.csv"),) and s.groups == Path("/a/g.csv")
    assert LC.settings("x", Path("/a"), {"schedule": ["b.csv", "s.csv"]}).schedule == (Path("/a/b.csv"),
                                                                                         Path("/a/s.csv"))
    for bad in ({}, {"schedule": 3}, {"schedule": "a.csv", "extra": 1}, {"schedule": "a.csv", "groups": 2}):
        with pytest.raises(ValueError):
            LC.settings("x", Path("/a"), bad)


def test_the_example_config_loads():
    from basinledger import config as C
    cfg = C.load(EX / "land_change.toml")
    assert cfg.land_change.schedule == ((EX / "land" / "changes.csv").resolve(),)
    assert cfg.land_change.groups == (EX / "land" / "groups.csv").resolve()


def test_schedule_rows_in_date_order_across_files(tmp_path):
    a = schedule(tmp_path, [("hru0002", "2012-01-01", "urld"), ("hru0001", "2011-01-01", "urld")], "a.csv")
    b = schedule(tmp_path, [("hru0001", "2013-04-01", "urhd")], "b.csv")
    rows = LC.read_schedule([a, b])
    assert [(r.hru, r.date.isoformat()) for r in rows] == [("hru0001", "2011-01-01"), ("hru0002", "2012-01-01"),
                                                           ("hru0001", "2013-04-01")]


@pytest.mark.parametrize("rows, why", [
    ([("hru0001", "2011-1-1", "urld")], "YYYY-MM-DD"),
    ([("hru0001", "2011-01-01", "urld"), ("hru0001", "2011-01-01", "urhd")], "already changes"),
    ([("hru0001", "2011-01-01", "")], "gives hru, date and land_use"),
])
def test_schedule_refused(tmp_path, rows, why):
    with pytest.raises(ValueError, match=why):
        LC.read_schedule([schedule(tmp_path, rows)])


def test_a_second_file_cant_change_an_hru_on_the_same_date(tmp_path):
    a = schedule(tmp_path, [("hru0001", "2011-01-01", "urld")], "a.csv")
    b = schedule(tmp_path, [("hru0001", "2011-01-01", "urhd")], "b.csv")
    with pytest.raises(ValueError, match="already changes"):
        LC.read_schedule([a, b])


# ---------- SWAT+'s curve number arithmetic ----------
def test_chg_par_in_four_byte_reals():
    v, lo, hi = np.float32(67.0), np.float32(35.0), np.float32(95.0)
    got = LC.chg_par(v, "pctchg", np.float32(7.714), lo, hi)
    assert got.dtype == np.float32
    assert got == np.float32(np.float32(1 + np.float32(np.float32(7.714) / np.float32(100))) * v)
    assert LC.chg_par(v, "abschg", np.float32(-40.0), lo, hi) == lo            # clamped as SWAT+ clamps
    assert LC.chg_par(v, "absval", np.float32(99.0), lo, hi) == hi
    assert LC.chg_par(v, "relchg", np.float32(0.1), lo, hi) == np.float32(np.float32(1.1) * v)
    with pytest.raises(ValueError):
        LC.chg_par(v, "multiply", np.float32(1), lo, hi)


def test_object_lists_with_ranges():
    assert LC._objects([1, -4, 7]) == {1, 2, 3, 4, 7}
    assert LC._objects([]) == frozenset()


def test_a_clone_value_reads_back_exactly():
    for x in (72.16838, 84.016914, 91.5569, 95.0, 35.0, 60.123456789):
        v = np.float32(x)
        assert np.float32(LC._f32(v)) == v


# ---------- the plan ----------
def test_plan_writes_clones_carrying_the_projects_cn2(project, tmp_path):
    """Osu_1hru's calibration.cal raises every HRU's cn2 by 7.714%: each land use changed to gets a clone whose
    cntable row is the table's, changed as SWAT+ changes cn2 at start-up and clamped to cal_parms.cal's 35-95."""
    sched = schedule(tmp_path, [("hru0001", "2010-02-01", "gras_lum"), ("hru0001", "2010-03-15", "urbn_lum")])
    lum_before = LC.read_project(project).names
    pl = LC.plan(project, settings(sched))
    p = LC.read_project(project)
    n = len(lum_before)
    assert p.names[:n] == lum_before                        # the project's rows stay where they are
    assert p.names[n:] == ["gras_lum_c1", "urbn_lum_c2"]
    assert pl.target[("hru0001", dt.date(2010, 2, 1))] == n + 1
    assert pl.target[("hru0001", dt.date(2010, 3, 15))] == n + 2
    assert pl.real[n:] == ["gras_lum", "urbn_lum"]
    rc = [np.float32(x) for x in p.cntable["rc_strow_g"][1:5]]
    lo, hi = np.float32(35.0), np.float32(95.0)
    want = [LC.chg_par(v, "pctchg", np.float32("7.714000E+00"), lo, hi) for v in rc]
    assert [np.float32(x) for x in p.cntable["rc_strow_g_c1"][1:5]] == want
    assert [float(x) for x in p.cntable["urban_c2"][1:5]] == [95.0] * 4     # 98 x 1.077, clamped
    assert p.col("gras_lum_c1", "cn2") == "rc_strow_g_c1" and p.col("gras_lum_c1", "plnt_com") == "gras_comm"
    assert p.col("urbn_lum_c2", "urban") == "urbn"
    assert p.hru_lu["hru0001"] == "frst_tems_lum"           # the HRU starts on its own land use, unchanged
    assert pl.clones[0]["cn2_rows"] == [1]


def _drop_calibration(project):
    cio = project / "file.cio"
    lines = cio.read_text().splitlines()
    for i, ln in enumerate(lines):
        f = ln.split()
        if f[:1] == ["chg"]:
            f[2] = "null"
            lines[i] = "  ".join(f)
    cio.write_text("\n".join(lines) + "\n")


def test_no_cn2_rows_no_clones(project, tmp_path):
    _drop_calibration(project)
    before = (project / "landuse.lum").read_text()
    pl = LC.plan(project, settings(schedule(tmp_path, [("hru0001", "2010-02-01", "gras_lum")])))
    assert pl.clones == [] and (project / "landuse.lum").read_text() == before
    assert pl.target[("hru0001", dt.date(2010, 2, 1))] == LC.read_project(project).names.index("gras_lum") + 1


def _calibration(project, rows):
    """A calibration.cal of the given (name, change, value, conditions, objects, year1)."""
    lines = ["calibration.cal: test", str(len(rows)),
             " NAME CHG_TYP VAL CONDS LYR1 LYR2 YEAR1 YEAR2 DAY1 DAY2 OBJ_TOT"]
    for name, change, value, conds, objs, year1 in rows:
        lines.append(f"{name} {change} {value} {len(conds)} 0 0 {year1} 0 0 0 {len(objs)} "
                     + " ".join(map(str, objs)))
        lines += [f"{var} = 0 {val}" for var, val in conds]
    (project / "calibration.cal").write_text("\n".join(lines) + "\n")


def test_rows_by_condition_make_their_own_clones(project, tmp_path):
    """A cn2 row by land use applies to the land use changed to, judged by its name: grass gets the grass row and
    the basin-wide row, in calibration.cal's order; urban only the basin-wide one. A row on another HRU, and an esco
    row, don't count."""
    _calibration(project, [("cn2", "pctchg", 5.0, [], [], 0),
                           ("cn2", "abschg", -3.0, [("landuse", "gras_lum")], [], 0),
                           ("cn2", "pctchg", 50.0, [], [2], 0),
                           ("esco", "absval", 0.5, [("landuse", "gras_lum")], [], 0)])
    pl = LC.plan(project, settings(schedule(tmp_path, [("hru0001", "2010-02-01", "gras_lum"),
                                                       ("hru0001", "2010-03-15", "urbn_lum")])))
    assert [c["cn2_rows"] for c in pl.clones] == [[1, 2], [1]]
    p = LC.read_project(project)
    lo, hi = np.float32(35.0), np.float32(95.0)
    v = np.float32(p.cntable["rc_strow_g"][1])
    v = LC.chg_par(LC.chg_par(v, "pctchg", np.float32(5.0), lo, hi), "abschg", np.float32(-3.0), lo, hi)
    assert np.float32(p.cntable["rc_strow_g_c1"][1]) == v


def test_a_hydrologic_group_row_follows_the_hrus_soil(project, tmp_path):
    soil = LC.read_project(project)
    hsg = soil.soils[soil.hru_soil["hru0001"]][0]
    other = {"A": "B", "B": "C", "C": "D", "D": "A"}[hsg]
    _calibration(project, [("cn2", "pctchg", 5.0, [("hsg", other)], [], 0)])
    pl = LC.plan(project, settings(schedule(tmp_path, [("hru0001", "2010-02-01", "gras_lum")])))
    assert pl.clones == []
    _calibration(project, [("cn2", "pctchg", 5.0, [("hsg", hsg)], [], 0)])   # the first plan wrote no clones
    pl = LC.plan(project, settings(schedule(tmp_path, [("hru0001", "2010-02-01", "gras_lum")])))
    assert len(pl.clones) == 1


def test_a_dated_cn2_row_on_a_changing_hru_is_refused(project, tmp_path):
    _calibration(project, [("cn2", "pctchg", 5.0, [], [], 2011)])
    with pytest.raises(ValueError, match="YEAR or DAY window"):
        LC.plan(project, settings(schedule(tmp_path, [("hru0001", "2010-02-01", "gras_lum")])))


def test_a_cn2_row_by_plant_on_a_changing_hru_is_refused(project, tmp_path):
    _calibration(project, [("cn2", "pctchg", 5.0, [("plant", "frst")], [], 0)])
    with pytest.raises(ValueError, match="conditions"):
        LC.plan(project, settings(schedule(tmp_path, [("hru0001", "2010-02-01", "gras_lum")])))


@pytest.mark.parametrize("rows, why", [
    ([("hru0009", "2010-02-01", "gras_lum")], "no HRU hru0009"),
    ([("hru0001", "2010-02-01", "pasture")], "no land use pasture"),
    ([("hru0001", "2010-02-01", "frst_tems_lum")], "already frst_tems_lum"),
    ([("hru0001", "2010-02-01", "urbn_lum"), ("hru0001", "2010-03-01", "gras_lum")], "urban washoff"),
    ([("hru0001", "2010-02-01", "agrl_lum")], "item 30"),
])
def test_plan_refused(project, tmp_path, rows, why):
    with pytest.raises(ValueError, match=why):
        LC.plan(project, settings(schedule(tmp_path, rows)))


def test_a_paddy_hru_is_refused(tmp_path):
    _refdata()
    project = X.write(tmp_path / "osu")
    path = project / "hru-data.hru"
    lines = path.read_text().splitlines()
    head = lines[1].split()
    f = lines[2].split()
    f[head.index("surf_stor")] = "paddy0001"
    lines[2] = "  ".join(f)
    path.write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError, match="surface storage"):
        LC.plan(project, settings(schedule(tmp_path, [("hru0001", "2010-02-01", "gras_lum")])))


def test_features_reading_land_use_at_startup_are_refused_on_a_changing_hru(project, tmp_path):
    with pytest.raises(ValueError, match=r"\[soil_cover\] reads its land use"):
        LC.plan(project, settings(schedule(tmp_path, [("hru0001", "2010-02-01", "gras_lum")])),
                {"[soil_cover]": {"hru0001"}})


# ---------- site: rows (the land handed to a SWMM site on its from) ----------
EAST = {"east": (dt.date(2010, 3, 1), {"hru0001": 32500.0})}


def test_a_site_row_on_its_from_with_a_change_before_it(project, tmp_path):
    """Graded to grass, then handed to the site on its from: the land use row is set, the site row is checked and
    recorded and sets nothing (the study's own table moves the land, the driver holds it to the footprint)."""
    rows = [("hru0001", "2010-02-01", "gras_lum"), ("hru0001", "2010-03-01", "site:east")]
    pl = LC.plan(project, settings(schedule(tmp_path, rows)), {}, EAST)
    assert [(r.hru, r.land_use) for r in pl.rows] == [("hru0001", "gras_lum")]
    assert [(r.hru, r.date, r.land_use) for r in pl.site_rows] == [("hru0001", dt.date(2010, 3, 1), "site:east")]
    assert set(pl.target) == {("hru0001", dt.date(2010, 2, 1))}
    LC.write_record(tmp_path, pl)
    rec = json.loads((tmp_path / "land_change.json").read_text())
    assert rec["site_rows"] == [{"hru": "hru0001", "date": "2010-03-01", "land_use": "site:east"}]


@pytest.mark.parametrize("rows, sites, why", [
    ([("hru0001", "2010-03-01", "site:west")], EAST, "no \\[\\[sites\\]\\] 'west'"),
    ([("hru0001", "2010-03-02", "site:east")], EAST, "must agree"),
    ([("hru0001", "2010-03-01", "site:east")], {"east": (None, {"hru0001": 32500.0})}, "has no from date"),
    ([("hru0001", "2010-03-01", "site:east")], {"east": (dt.date(2010, 3, 1), {"hru0002": 1.0})},
     "isn't in site east's footprint"),
    ([("hru0001", "2010-03-01", "site:east")], {"east": (dt.date(2010, 3, 1), {"hru0001": 1.0, "hru0002": 1.0})},
     "give every HRU of the footprint its site: row"),
    ([("hru0001", "2010-03-01", "site:east"), ("hru0001", "2010-03-15", "gras_lum")], EAST,
     "on or after site east's from"),
    ([("hru0001", "2010-03-01", "gras_lum")], EAST, "on or after site east's from"),
])
def test_site_rows_refused(project, tmp_path, rows, sites, why):
    with pytest.raises(ValueError, match=why):
        LC.plan(project, settings(schedule(tmp_path, rows)), {}, sites)


def test_a_scheduled_land_use_partway_through_a_year_warns(tmp_path):
    """rice140_lum's schedule restarts at its first operation of the year: a change on Jun 1 skips the year's earlier
    ones. Its schedule has auto operations, so the HRU starts on it (item 30)."""
    _refdata()
    project = X.write(tmp_path / "osu", start="rice140_lum")
    rows = [("hru0001", "2010-02-01", "gras_lum"), ("hru0001", "2010-06-01", "rice140_lum")]
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        LC.plan(project, settings(schedule(tmp_path, rows)))
    assert any(issubclass(x.category, LC.LandChangeWarning) and "rice140_rot" in str(x.message) for x in w)


def test_groups_name_land_uses_the_project_has(project, tmp_path):
    g = tmp_path / "groups.csv"
    g.write_text("land_use,group\nnot_a_lum,developed\n")
    with pytest.raises(ValueError, match="not_a_lum"):
        LC.plan(project, settings(schedule(tmp_path, [("hru0001", "2010-02-01", "gras_lum")]), groups=g))


def test_expected_land_uses(project, tmp_path):
    pl = LC.plan(project, settings(schedule(tmp_path, [("hru0001", "2010-02-01", "gras_lum"),
                                                       ("hru0001", "2010-03-15", "urbn_lum")])))
    s0 = pl.start_lu["hru0001"]
    assert pl.expected(["hru0001"], dt.date(2010, 1, 31))[0] == s0
    assert pl.expected(["hru0001"], dt.date(2010, 2, 1))[0] == pl.target[("hru0001", dt.date(2010, 2, 1))]
    assert pl.expected(["hru0001"], dt.date(2011, 1, 1))[0] == pl.target[("hru0001", dt.date(2010, 3, 15))]


# ---------- the day, on a stand-in for swatplus-bmi ----------
class FakeSwat:
    """Three HRUs, two soil layers each. A land use set keeps the water and drops the plants, as lu_change does."""

    def __init__(self, land_uses, area=(30000.0, 20000.0, 50000.0)):
        self.v = {LC.LAND_USE: np.array(land_uses, float), LC.AREA: np.array(area),
                  LC.SOIL_WATER: np.array([0.1, 0.2, 0.15]), LC.LAYER_WATER: np.array([.04, .06, .1, .1, .05, .1]),
                  LC.SNOW: np.array([0.01, 0.0, 0.002])}
        # what a change drops, kg m-2: each mass, its N a hundredth of it and its P a thousandth
        for k, var in LC.MASS.items():
            m = {"plants": [1.5, 30.0, 0.8], "residue": [0.3, 0.5, 0.2], "soil_residue": [0.4, 0.9, 0.1]}[
                k.replace("_n_kg", "").replace("_p_kg", "").replace("_kg", "")]
            self.v[var] = np.array(m) * (0.01 if "_n_" in k else 0.001 if "_p_" in k else 1.0)
        self.grids = {LC.LAYER_WATER: ["hru0001:1", "hru0001:2", "hru0002:1", "hru0002:2", "hru0003:1",
                                       "hru0003:2"]}
        self.sets = []

    def has(self, var):
        return var in self.v

    def names(self, var):
        return self.grids.get(var, ["hru0001", "hru0002", "hru0003"])

    def get(self, var):
        return self.v[var].copy()

    def set_at(self, var, idx, values):
        assert var == LC.LAND_USE
        self.sets.append((list(idx), list(values)))
        for i, x in zip(idx, values):
            if self.v[var][i] != x:
                self.v[var][i] = x
                for k, var in LC.MASS.items():      # plant_init: the community rebuilt
                    if k.startswith("plants"):
                        self.v[var][i] = 0.002          # plant.ini's start
                    elif k.startswith("residue"):
                        self.v[var][i] = 0.05 * (0.042 if "_n_" in k else 0.0042 if "_p_" in k else 1.0)  # rsdin
                    else:
                        self.v[var][i] = 0.0            # the soil layers' residue, reallocated


def _plan(real, start, rows, groups=None):
    """A plan without files: land use index i + 1 is real[i]."""
    rows = [LC.Row(h, dt.date.fromisoformat(d), lu, "t") for h, d, lu in rows]
    target = {(r.hru, r.date): real.index(r.land_use) + 1 for r in rows}
    return LC.Plan(rows, sorted({r.hru for r in rows}), list(real), target,
                   {h: real.index(lu) + 1 for h, lu in start.items()}, [], groups or {})


REAL = ["frst", "past", "urld", "urhd"]
START = {"hru0001": "past", "hru0002": "frst", "hru0003": "frst"}
D0 = dt.date(2010, 1, 1)


def _run(sw, pl, days=10, start=D0):
    L = Ledger()
    lc = LC.LandChange(sw, pl, start, days, L)
    for d in range(days):
        lc.day(L, start + dt.timedelta(days=d))
        L.close_day()
    return L


def test_the_day_sets_on_the_date_and_books_the_land():
    pl = _plan(REAL, START, [("hru0001", "2010-01-04", "urld"), ("hru0002", "2010-01-07", "past")],
               groups={"frst": "forest", "past": "open", "urld": "developed", "urhd": "developed"})
    sw = FakeSwat([2, 1, 1])
    L = _run(sw, pl)
    t = L.table()
    assert sw.sets == [([0], [3.0]), ([1], [2.0])]
    np.testing.assert_array_equal(t["land:area:urld"], [0] * 3 + [30000.0] * 7)
    np.testing.assert_array_equal(t["land:area:past"], [30000.0] * 3 + [0] * 3 + [20000.0] * 4)
    np.testing.assert_array_equal(t["land:area:frst"], [70000.0] * 6 + [50000.0] * 4)
    assert "land:area:urhd" not in t                      # a land use no HRU has in the run has no account
    np.testing.assert_array_equal(t["land:area"], [100000.0] * 10)
    np.testing.assert_array_equal(t["land:area:group:developed"], t["land:area:urld"])
    np.testing.assert_array_equal(t["land:changed:m2"], [0, 0, 0, 30000.0, 0, 0, 20000.0, 0, 0, 0])
    np.testing.assert_array_equal(t["land:scheduled:m2"], t["land:changed:m2"])
    w = t["land_change:hru0001:water_before"]
    assert w[3] == pytest.approx((0.04 + 0.06 + 0.01) * 30000.0) and np.isnan(w[2])
    np.testing.assert_array_equal(w[3], t["land_change:hru0001:water_after"][3])
    assert t["land_change:hru0001:plants_kg"][3] == pytest.approx(1.5 * 30000.0)
    assert t["land_change:hru0001:plants_n_kg"][3] == pytest.approx(0.015 * 30000.0)
    assert t["land_change:hru0001:plants_started_kg"][3] == pytest.approx(0.002 * 30000.0)
    assert t["land_change:hru0002:residue_kg"][6] == pytest.approx((0.5 - 0.05) * 20000.0)
    assert t["land_change:hru0002:residue_p_kg"][6] == pytest.approx((0.0005 - 0.05 * 0.0042) * 20000.0)
    assert t["land_change:hru0002:soil_residue_kg"][6] == pytest.approx(0.9 * 20000.0)
    assert t["land_change:hru0002:soil_residue_n_kg"][6] == pytest.approx(0.009 * 20000.0)


def test_a_land_use_moved_without_a_row_stops_the_run():
    pl = _plan(REAL, START, [("hru0001", "2010-01-04", "urld")])
    sw = FakeSwat([2, 1, 1])
    L = Ledger()
    lc = LC.LandChange(sw, pl, D0, 10, L)
    lc.day(L, D0)
    L.close_day()
    sw.v[LC.LAND_USE][2] = 4.0                     # a study's own table moved hru0003 overnight
    with pytest.raises(ValueError, match="hru0003 .frst to urhd."):
        lc.day(L, D0 + dt.timedelta(days=1))


def test_a_set_swat_didnt_take_stops_the_run():
    pl = _plan(REAL, START, [("hru0001", "2010-01-02", "urld")])
    sw = FakeSwat([2, 1, 1])
    sw.set_at = lambda var, idx, values: None      # nothing changes
    L = Ledger()
    lc = LC.LandChange(sw, pl, D0, 10, L)
    lc.day(L, D0)
    L.close_day()
    with pytest.raises(ValueError, match="isn't the schedule's after the set"):
        lc.day(L, D0 + dt.timedelta(days=1))


def test_water_not_carried_breaks_its_pair():
    pl = _plan(REAL, START, [("hru0001", "2010-01-02", "urld")])
    sw = FakeSwat([2, 1, 1])
    real_set = sw.set_at

    def leaky(var, idx, values):
        real_set(var, idx, values)
        sw.v[LC.SNOW][idx[0]] = 0.0                # the snow lost
    sw.set_at = leaky
    with pytest.raises(AssertionError, match="water_before"):
        _run(sw, pl, days=3)


def test_dates_outside_the_run_are_refused():
    sw = FakeSwat([2, 1, 1])
    for d in ("2010-01-01", "2010-01-11", "2009-06-01"):
        with pytest.raises(ValueError, match="outside the run"):
            LC.LandChange(sw, _plan(REAL, START, [("hru0001", d, "urld")]), D0, 10, Ledger())


def test_a_warm_start_with_own_parameters_after_a_change_is_refused():
    pl = _plan(REAL, START, [("hru0001", "2010-01-04", "urld")])
    with pytest.raises(ValueError, match="warm start"):
        LC.LandChange(FakeSwat([3, 1, 1]), pl, D0, 10, Ledger(), restart_day=5, warm_own=True)
    LC.LandChange(FakeSwat([2, 1, 1]), pl, D0, 10, Ledger(), restart_day=2, warm_own=True)   # before it: runs


def test_a_restart_carries_on_from_the_saved_land():
    """Restarted on day 5, after the change: SWAT+'s loaded land use is the changed one, and the books carry on."""
    pl = _plan(REAL, START, [("hru0001", "2010-01-04", "urld"), ("hru0002", "2010-01-07", "past")])
    sw = FakeSwat([3, 1, 1])
    L = Ledger()
    lc = LC.LandChange(sw, pl, D0, 10, L, restart_day=5, saved={"clones": []})
    for d in range(5, 10):
        lc.day(L, D0 + dt.timedelta(days=d))
        L.close_day()
    assert sw.sets == [([1], [2.0])]


def test_a_restart_with_other_clones_is_refused():
    pl = _plan(REAL, START, [("hru0001", "2010-01-04", "urld")])
    with pytest.raises(ValueError, match="clones"):
        LC.LandChange(FakeSwat([2, 1, 1]), pl, D0, 10, Ledger(), restart_day=2, saved={"clones": ["past_c1"]})


def test_without_the_land_use_input_the_run_is_refused():
    sw = FakeSwat([2, 1, 1])
    del sw.v[LC.LAND_USE]
    with pytest.raises(ValueError, match="doesn't offer"):
        LC.LandChange(sw, _plan(REAL, START, []), D0, 10, Ledger())


def test_an_empty_schedule_sets_nothing():
    sw = FakeSwat([2, 1, 1])
    L = _run(sw, _plan(REAL, START, []))
    assert sw.sets == [] and (L.table()["land:changed:m2"] == 0).all()

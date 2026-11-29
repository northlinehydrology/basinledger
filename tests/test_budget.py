"""Groundwater budgets by area (``[budget] areas``; budget.py; docs/design.md, Groundwater budgets by area): each
area's budget closes every day to the solver's precision, and what one area gets across a shared face the other gives.
First on a small MODFLOW 6 model alone, through libmf6, against its budget file; then the areas from SWAT+'s channels
and between gages, against a stand-in project; then in coupled runs of the synthetic example."""

from __future__ import annotations

import datetime as dt
import warnings

import flopy
import numpy as np
import pytest

from basinledger import budget as B
from basinledger import config as C
from basinledger.coupling.modflow6 import Modflow6
from basinledger.mapping import AreaMap
from conftest import ROOT, RUNS

# --- a small model alone ------------------------------------------------------------------------------------------

NLAY, NROW, NCOL, CELL = 2, 8, 10, 100.0
DAYS = 8
PACKAGES = {"RCH": "recharge", "RIV": "rivers", "DRN": "drains", "GHB": "ghb", "WEL": "wells"}


def two_layers(ws, idomain=None):
    """Two layers, the top one convertible; a river down the west edge, drains in the middle, a general head along
    the east edge's lower layer, two wells; transient, recharge set each day."""
    sim = flopy.mf6.MFSimulation(sim_name="areas", sim_ws=ws, exe_name="mf6")
    flopy.mf6.ModflowTdis(sim, time_units="days", nper=1, perioddata=[(float(DAYS), DAYS, 1.0)])
    flopy.mf6.ModflowIms(sim, complexity="simple", outer_dvclose=1e-9, inner_dvclose=1e-11,
                         rcloserecord=[1e-6, "strict"])
    gwf = flopy.mf6.ModflowGwf(sim, modelname="gwf", save_flows=True)
    flopy.mf6.ModflowGwfdis(gwf, length_units="meters", nlay=NLAY, nrow=NROW, ncol=NCOL, delr=CELL, delc=CELL,
                            top=50.0, botm=[20.0, 0.0], idomain=1 if idomain is None else idomain)
    flopy.mf6.ModflowGwfnpf(gwf, icelltype=[1, 0], k=[10.0, 2.0], k33=[1.0, 0.5])
    flopy.mf6.ModflowGwfsto(gwf, iconvert=[1, 0], sy=0.2, ss=1e-5, transient={0: True})
    flopy.mf6.ModflowGwfic(gwf, strt=44.0)
    flopy.mf6.ModflowGwfrcha(gwf, recharge=0.0, pname="rch")
    flopy.mf6.ModflowGwfriv(gwf, stress_period_data={0: [((0, r, 0), 42.0, 500.0, 40.0) for r in range(NROW)]},
                            pname="riv")
    flopy.mf6.ModflowGwfdrn(gwf, stress_period_data={0: [((0, r, 5), 43.0, 200.0) for r in range(2, 6)]}, pname="drn")
    flopy.mf6.ModflowGwfghb(gwf, stress_period_data={0: [((1, r, NCOL - 1), 46.0, 50.0) for r in range(NROW)]},
                            pname="ghb")
    flopy.mf6.ModflowGwfwel(gwf, stress_period_data={0: [((1, 4, 3), -800.0), ((1, 2, 7), -300.0)]}, pname="wel")
    flopy.mf6.ModflowGwfoc(gwf, budget_filerecord="gwf.cbc", saverecord=[("BUDGET", "ALL")])
    sim.write_simulation(silent=True)


def write(path, head, rows):
    path.write_text("\n".join([",".join(head)] + [",".join(str(x) for x in r) for r in rows]) + "\n")
    return path


def three_areas(tmp):
    """west: the columns of the west half (no layer: every layer); east: the east half's top layer; deep: its bottom
    layer, given as cells. Together every cell, so nothing is outside."""
    west = write(tmp / "west.csv", ["area", "row", "col"], [("west", r, c) for r in range(NROW) for c in range(5)])
    east = write(tmp / "east.csv", ["area", "layer", "row", "col"],
                 [(a, k, r, c) for k, a in ((0, "east"), (1, "deep")) for r in range(NROW) for c in range(5, NCOL)])
    return [west, east]


def run_alone(ws, paths, idomain=None):
    """The model run day by day, each area's budget from memory each day; and MODFLOW 6's own figures."""
    two_layers(ws, idomain)
    mf = Modflow6(ws)
    areas = B.build_areas(paths, mf)
    ia, ja, hz = mf.connections()
    ab = B.AreaBudget(areas.names, areas.node, ia, ja, hz)
    days, residual, totals = [], [], []
    for d in range(DAYS):
        mf.prepare_day()
        mf.set_recharge("rch", np.where(np.arange(mf.nodes) % 3 == 0, 0.004, 0.001) * (1 + np.sin(d)))
        mf.solve_day()
        terms = {"storage_sy": [(np.arange(mf.nodes), mf.get("STRGSY", "GWF", "STO"))],
                 "storage_ss": [(np.arange(mf.nodes), mf.get("STRGSS", "GWF", "STO"))]}
        for p, t in PACKAGES.items():
            terms.setdefault(t, []).append((mf.package_nodes(p), mf.simvals(p)))
        fj = mf.flowja()
        days.append(ab.day(fj, terms))
        residual.append(ab.residual(fj, ia))
        totals.append({t: float(sum(q.sum() for _, q in parts)) for t, parts in terms.items()})
    mf.finalize()
    return areas, ab, days, residual, totals


@pytest.fixture(scope="module")
def alone(libmf6, tmp_path_factory):
    tmp = tmp_path_factory.mktemp("areas")
    return run_alone(RUNS / "budget-alone", three_areas(tmp))


def test_each_areas_budget_closes_every_day_to_the_solvers_precision(alone):
    areas, ab, days, residual, _ = alone
    for d, (day, res) in enumerate(zip(days, residual)):
        for i, a in enumerate(areas.names):
            x = day[a]
            assert abs(x["closure_share"]) < B.CLOSURE_ATOL, (d, a, x)
            # the closure is MODFLOW 6's own residual in the area's cells: every flow is in a term
            assert x["closure"] == pytest.approx(res[i], abs=1e-9 * sum(abs(v) for k, v in x.items()
                                                                       if not k.startswith(("from:", "closure"))))
    # a day with water moving: the terms are not all small
    assert abs(days[-1]["west"]["rivers"]) > 100.0 and abs(days[-1]["east"]["drains"]) > 1.0


def test_shared_faces_are_equal_and_opposite(alone):
    areas, ab, days, _, _ = alone
    pairs = [("west", "east"), ("west", "deep"), ("east", "deep")]
    for day in days:
        for a, b in pairs:
            assert day[a][f"from:{b}"] != 0.0
            assert day[a][f"from:{b}"] == pytest.approx(-day[b][f"from:{a}"], rel=1e-12, abs=1e-9)
        for a in areas.names:
            assert "from:outside" not in day[a]  # the areas cover the grid
            assert sum(v for k, v in day[a].items() if k.startswith("from:")) == pytest.approx(
                day[a]["sides"] + day[a].get("top_bottom", 0.0), rel=1e-12, abs=1e-9)
    # west is whole columns: no top or bottom face; east and deep meet at one
    assert "top_bottom" not in days[0]["west"]
    assert days[0]["east"]["top_bottom"] == pytest.approx(days[0]["east"]["from:deep"], rel=1e-12)
    assert days[0]["deep"]["top_bottom"] == pytest.approx(days[0]["deep"]["from:east"], rel=1e-12)


def test_the_areas_terms_add_up_to_the_models(alone):
    areas, ab, days, _, totals = alone
    for day, tot in zip(days, totals):
        for t, v in tot.items():
            assert sum(day[a][t] for a in areas.names) == pytest.approx(v, rel=1e-12, abs=1e-9)
        assert sum(day[a]["sides"] + day[a].get("top_bottom", 0.0) for a in areas.names) == pytest.approx(
            0.0, abs=1e-9 * max(abs(day["west"]["sides"]), 1.0))
    # where each package is: the river all west's, the drains and the general head all east's or deep's
    last = days[-1]
    assert last["east"]["rivers"] == last["deep"]["rivers"] == 0.0
    assert last["west"]["drains"] == last["west"]["ghb"] == last["east"]["ghb"] == 0.0
    assert last["deep"]["ghb"] > 0.0


def test_the_sides_are_the_budget_files_face_flows(alone):
    """Against MODFLOW 6's budget file, read with flopy, its face flows taken apart as a zone budget by hand does."""
    areas, ab, days, _, _ = alone
    ws = RUNS / "budget-alone"
    cbc = flopy.utils.CellBudgetFile(ws / "gwf.cbc", precision="double")
    grb = ws / "gwf.dis.grb"
    west = np.zeros((NLAY, NROW, NCOL), bool)
    west[:, :, :5] = True
    for d, fja in enumerate(cbc.get_data(text="FLOW-JA-FACE")):
        frf, fff, flf = flopy.mf6.utils.get_structured_faceflows(fja.flatten(), grb_file=str(grb))
        into = (frf[:, :, :-1][~west[:, :, :-1] & west[:, :, 1:]].sum()
                - frf[:, :, :-1][west[:, :, :-1] & ~west[:, :, 1:]].sum())
        assert days[d]["west"]["sides"] == pytest.approx(into, rel=1e-10)
        # and its storage and river in the west columns
        sy = cbc.get_data(text="STO-SY", totim=float(d + 1))[0].reshape(NLAY, NROW, NCOL)
        assert days[d]["west"]["storage_sy"] == pytest.approx(sy[west].sum(), rel=1e-12)
        riv = cbc.get_data(text="RIV", totim=float(d + 1))[0]
        assert days[d]["west"]["rivers"] == pytest.approx(riv["q"].sum(), rel=1e-12)


def test_cells_in_no_area_are_outside(libmf6, tmp_path):
    p = write(tmp_path / "a.csv", ["area", "layer", "row", "col"], [("mid", k, r, c) for k in range(NLAY)
                                                                    for r in range(2, 6) for c in range(3, 7)])
    areas, ab, days, residual, _ = run_alone(RUNS / "budget-outside", [p])
    for day in days:
        x = day["mid"]
        assert set(k for k in x if k.startswith("from:")) == {"from:outside"}
        assert x["from:outside"] == pytest.approx(x["sides"], rel=1e-12)
        assert abs(x["closure_share"]) < B.CLOSURE_ATOL
        assert x["wells"] == pytest.approx(-800.0)  # the well at (1, 4, 3) is in it, the one at (1, 2, 7) isn't


def test_inactive_cells_are_left_out_of_a_column(libmf6, tmp_path):
    idomain = np.ones((NLAY, NROW, NCOL), int)
    idomain[1, 0, 0] = 0
    p = write(tmp_path / "a.csv", ["area", "row", "col"], [("corner", 0, 0), ("corner", 0, 1)])
    areas, ab, days, _, _ = run_alone(RUNS / "budget-idomain", [p], idomain)
    assert len(areas.cells("corner")) == 3
    assert all(abs(d["corner"]["closure_share"]) < B.CLOSURE_ATOL for d in days)


def test_areas_that_dont_hold_are_refused(libmf6, tmp_path):
    ws = RUNS / "budget-refused"
    two_layers(ws)
    mf = Modflow6(ws)
    try:
        a = write(tmp_path / "a.csv", ["area", "row", "col"], [("one", 0, 0)])
        b = write(tmp_path / "b.csv", ["area", "layer", "row", "col"], [("two", 0, 0, 0)])
        with pytest.raises(ValueError, match="shares cells with one; areas don't overlap"):
            B.build_areas([a, b], mf)
        with pytest.raises(ValueError, match="named twice"):
            B.build_areas([a, a], mf)
        for name in ("outside", "a:b", ""):
            bad = write(tmp_path / "bad.csv", ["area", "row", "col"], [(name, 0, 0)])
            with pytest.raises(ValueError, match="an area's name"):
                B.build_areas([bad], mf)
        bad = write(tmp_path / "bad.csv", ["area", "icell2d"], [("x", 3)])
        with pytest.raises(ValueError, match="isn't one of this DIS grid's"):
            B.build_areas([bad], mf)
        bad = write(tmp_path / "bad.csv", ["area", "row"], [("x", 3)])
        with pytest.raises(ValueError, match="a row gives"):
            B.build_areas([bad], mf)
        mixed = write(tmp_path / "mixed.csv", ["area", "channel", "row", "col"], [("x", "cha01", 0, 0)])
        with pytest.raises(ValueError, match="not both"):
            B.build_areas([mixed], mf)
        ch = write(tmp_path / "ch.csv", ["area", "channel"], [("x", "cha01")])
        with pytest.raises(ValueError, match="channel areas need SWAT\\+ and the recharge map by HRU"):
            B.build_areas([ch], mf)
    finally:
        mf.finalize()


# --- areas from SWAT+'s channels, and between gages -----------------------------------------------------------------

HEAD = "{name}: written for Basin Ledger's tests"


def con(path, kind, rows):
    """A .con file: (name, area ha, [(type, id, hydrograph, share), ...])."""
    lines = [HEAD.format(name=path.name),
             f"id name gis_id area lat lon elev {kind} wst cst ovfl rule out_tot obj_typ obj_id hyd_typ frac"]
    for i, (name, area, outs) in enumerate(rows, start=1):
        lines.append(" ".join([str(i), name, str(i), str(area), "0", "0", "0", str(i), "w", "0", "0", "0",
                               str(len(outs))] + [f"{t} {j} {h} {f}" for t, j, h, f in outs]))
    path.write_text("\n".join(lines) + "\n")


def stand_in_project(p):
    """cha1 and cha2 into cha3, cha3 into the reservoir res1, res1 into cha4. Five HRUs in four routing units: hru1
    to cha1, hru2 to cha2, hru3 to res1, hru4 to cha4, and hru5's unit split between cha2 (0.3) and cha4 (0.7)."""
    p.mkdir()
    (p / "file.cio").write_text("file.cio\nconnect hru.con null rout_unit.con null aquifer.con null null "
                                "reservoir.con null null null null chandeg.con\n")
    con(p / "chandeg.con", "lcha", [("cha1", 1, [("sdc", 3, "tot", 1.0)]), ("cha2", 1, [("sdc", 3, "tot", 1.0)]),
                                    ("cha3", 1, [("res", 1, "tot", 1.0)]), ("cha4", 1, [])])
    con(p / "reservoir.con", "res", [("res1", 1, [("sdc", 4, "tot", 1.0)])])
    con(p / "hru.con", "hru", [(f"hru{i}", 10, []) for i in range(1, 6)])
    con(p / "rout_unit.con", "rtu", [("rtu1", 10, [("sdc", 1, "tot", 1.0), ("aqu", 1, "rhg", 1.0)]),
                                     ("rtu2", 10, [("sdc", 2, "tot", 1.0)]),
                                     ("rtu3", 10, [("res", 1, "tot", 1.0)]),
                                     ("rtu4", 20, [("sdc", 4, "tot", 1.0)]),
                                     ("rtu5", 10, [("sdc", 2, "tot", 0.3), ("sdc", 4, "tot", 0.7)])])
    (p / "rout_unit.ele").write_text("rout_unit.ele\nid name obj_typ obj_id frac dlr\n"
                                     + "".join(f"{i} hru{i} hru {i} 1.0 0\n" for i in range(1, 6)))
    (p / "rout_unit.def").write_text("rout_unit.def\nid name elem_tot elements\n1 rtu1 1 1\n2 rtu2 1 2\n"
                                     "3 rtu3 1 3\n4 rtu4 1 4\n5 rtu5 1 5\n")
    return p


def test_a_gages_increment_is_its_upstream_less_the_gages_above(tmp_path):
    p = stand_in_project(tmp_path / "swat")
    inc = B.gage_increments(p, {"low": "cha4", "up": "cha1"})
    assert inc == {"low": ["cha2", "cha3", "cha4", "res1"], "up": ["cha1"]}
    assert B.gage_increments(p, {"mid": "cha3", "low": "cha4"}) == {"mid": ["cha1", "cha2", "cha3"],
                                                                     "low": ["cha4", "res1"]}
    # three gages, one inside the other's increment: low less mid, which is less up
    assert B.gage_increments(p, {"low": "cha4", "mid": "cha3", "up": "cha1"})["low"] == ["cha4", "res1"]
    with pytest.raises(ValueError, match="isn't a channel or reservoir"):
        B.gage_increments(p, {"x": "cha9"})
    with pytest.raises(ValueError, match="at one channel"):
        B.gage_increments(p, {"a": "cha3", "b": "cha3"})
    out = B.write_channel_areas(tmp_path / "areas.csv", inc)
    assert out.read_text().splitlines()[:3] == ["area,channel", "low,cha2", "low,cha3"]


def test_a_column_goes_to_the_area_holding_more_than_half_of_its_hru_ground(tmp_path):
    from basinledger.salt import routing
    p = stand_in_project(tmp_path / "swat")
    hrus = [f"hru{i}" for i in range(1, 6)]
    bodies = B.hru_bodies(routing(p, hrus, ["cha1", "cha2", "cha3", "cha4"], ["res1"], who="[budget]"), hrus)
    assert bodies["hru3"] == {"res1": 1.0}
    assert bodies["hru5"] == pytest.approx({"cha2": 0.3, "cha4": 0.7})
    areas = {"low": ["cha2", "cha3", "cha4", "res1"], "up": ["cha1"]}
    # columns: 0 all hru1; 1 hru1 60, hru2 40; 2 hru1 50, hru2 50; 3 hru5 alone (0.3 to cha2 and 0.7 to cha4, both
    # low's); 4 hru1 40, hru4 30, hru2 30 (up 40%, low 60%); 5 hru1 30, (no HRU) none
    obj = np.array([0, 0, 1, 0, 1, 4, 0, 3, 1, 0])
    col = np.array([0, 1, 1, 2, 2, 3, 4, 4, 4, 5])
    area = np.array([100, 60, 40, 50, 50, 100, 40, 30, 30, 30], float)
    got, none = B.channel_columns(bodies, areas, hrus, obj, col, area)
    np.testing.assert_array_equal(got["up"], [0, 1, 5])
    np.testing.assert_array_equal(got["low"], [3, 4])
    assert none == 1  # column 2, split evenly
    # the reservoir's units are its area's: hru3's ground goes with res1
    got, _ = B.channel_columns(bodies, {"lake": ["res1"]}, hrus, np.array([2, 2, 0]), np.array([7, 8, 8]),
                               np.array([10.0, 6.0, 5.0]))
    np.testing.assert_array_equal(got["lake"], [7, 8])
    with pytest.raises(ValueError, match="channel cha1 is in areas a and b"):
        B.channel_columns(bodies, {"a": ["cha1"], "b": ["cha1", "cha2"]}, hrus, obj, col, area)


def test_channel_areas_on_a_grid(libmf6, tmp_path):
    """The stand-in project over the small model's grid: hru1 under the west half, hru4 the east half, so up is the
    west columns (every layer) and low the east ones."""
    p = stand_in_project(tmp_path / "swat")
    ws = RUNS / "budget-channels"
    two_layers(ws)
    mf = Modflow6(ws)
    try:
        hrus = [f"hru{i}" for i in range(1, 6)]
        obj, node, area = [], [], []
        for r in range(NROW):
            for c in range(NCOL):
                obj.append(0 if c < 5 else 3)
                node.append(mf.node(0, r, c))
                area.append(CELL * CELL)
        amap = AreaMap(hrus, np.array(obj), np.array(node), np.array(area))
        f = B.write_channel_areas(tmp_path / "areas.csv", B.gage_increments(p, {"low": "cha4", "up": "cha1"}))
        areas = B.build_areas([f], mf, p, amap)
        layer, col = mf.columns()
        assert set(col[areas.cells("up")] % NCOL) == set(range(5))
        assert set(col[areas.cells("low")] % NCOL) == set(range(5, NCOL))
        assert len(areas.cells("up")) == NLAY * NROW * 5
        assert any("area up: 1 channel or reservoir, 40 columns of cells (80 cells)" in n for n in areas.notes)
        bad = write(tmp_path / "bad.csv", ["area", "channel"], [("x", "cha7")])
        with pytest.raises(ValueError, match="aren't channels or reservoirs"):
            B.build_areas([bad], mf, p, amap)
    finally:
        mf.finalize()


# --- the config ------------------------------------------------------------------------------------------------------

def test_the_config_takes_areas(tmp_path):
    here = (ROOT / "examples" / "synthetic").as_posix()  # forward slashes: a TOML string takes no backslash
    src = (ROOT / "examples" / "synthetic" / "two_way.toml").read_text().replace(
        'project = "', f'project = "{here}/').replace('builder = "model:build_small"',
                                                      f'builder = "{here}/model.py:build_small"')
    for body, match in (('[budget]\nareas = "a.csv"\n', None), ('[budget]\nareas = ["a.csv", "b.csv"]\n', None),
                        ('[budget]\nareas = "a.csv"\nzones = 1\n', "takes areas"),
                        ('[budget]\nareas = []\n', "a CSV file of areas")):
        path = tmp_path / "x.toml"
        path.write_text(src + body)
        if match:
            with pytest.raises(ValueError, match=match):
                C.load(path)
        else:
            assert [q.name for q in C.load(path).budget_areas] == (["a.csv"] if "b.csv" not in body
                                                                   else ["a.csv", "b.csv"])
    path.write_text('name = "x"\n[swatplus]\nproject = "p"\n[budget]\nareas = "a.csv"\n')
    with pytest.raises(ValueError, match="need \\[modflow6\\]"):
        C.load(path)


# --- coupled: Osu_1hru over the small aquifer -----------------------------------------------------------------------

COUPLED_DAYS = 120


def coupled_config(areas, soil=True):
    from test_gwsoil import TOP
    cfg = C.load(ROOT / "examples" / "synthetic" / "two_way.toml")
    cfg.run_folder = RUNS
    cfg.recharge_source, cfg.recharge_map = "hru", "all:hru0001"
    if soil:  # groundwater up into the soil, by its drain
        cfg.mf6_builder_args = {"top": TOP, "soil": "drn", "drain_elevation": 87.8}
        cfg.groundwater_to_soil = {"rule": "drain", "cap": "none", "package": "soil"}
    cfg.budget_areas = areas
    return cfg


def coupled_run(cfg, name, days=COUPLED_DAYS):
    from basinledger.driver import Basin
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        b = Basin(cfg, run=name, days=days)
        b.run()
    out = {"table": b.ledger.table(), "notes": [str(w.message) for w in caught]}
    b.finalize()
    return out


@pytest.fixture(scope="module")
def halves(swatplus, tmp_path_factory):
    from test_gwsoil import need_gw_soil
    need_gw_soil()
    tmp = tmp_path_factory.mktemp("halves")
    p = write(tmp / "halves.csv", ["area", "row", "col"],
              [("west" if c < 5 else "east", r, c) for r in range(10) for c in range(10)])
    return coupled_run(coupled_config([p]), "budget-halves")


@pytest.mark.slow
def test_coupled_both_halves_close_every_day_and_share_their_side(halves):
    t = halves["table"]
    for a in ("west", "east"):
        assert np.abs(t[f"budget:{a}:closure_share"]).max() < B.CLOSURE_ATOL
    np.testing.assert_allclose(t["budget:west:from:east"], -t["budget:east:from:west"], rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(t["budget:west:sides"], t["budget:west:from:east"], rtol=1e-12, atol=1e-9)
    assert np.abs(t["budget:west:sides"]).max() > 1.0
    # the terms where they are: the river and the coupled drains along the west edge, the users' well in the east,
    # the soil's drain and recharge over both; and together, the whole model's
    assert (t["budget:east:rivers"] == 0).all() and np.abs(t["budget:west:rivers"]).max() > 1.0
    assert (t["budget:west:users_wells"] == 0).all() and t["budget:east:users_wells"].min() < 0
    np.testing.assert_allclose(t["budget:east:users_wells"], -t["user:plant:withdrawal"], rtol=1e-9, atol=1e-9)
    for a in ("west", "east"):
        assert t[f"budget:{a}:soil_drains"].min() < 0 and t[f"budget:{a}:recharge"].max() > 0
    np.testing.assert_allclose(t["budget:west:recharge"] + t["budget:east:recharge"], t["recharge:received"],
                               rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(t["budget:west:soil_drains"] + t["budget:east:soil_drains"], -t["gw_soil:sent"],
                               rtol=1e-12, atol=1e-9)
    release = sum(t[f"budget:{a}:storage_{s}"] for a in ("west", "east") for s in ("sy", "ss"))
    np.testing.assert_allclose(release, t["groundwater:storage_release"], rtol=1e-12, atol=1e-9)
    assert any("[budget] area west: 50 cells" in n for n in halves["notes"])


@pytest.mark.slow
def test_coupled_a_channel_area_is_the_whole_model_under_its_one_hru(swatplus, tmp_path):
    from test_gwsoil import need_gw_soil
    need_gw_soil()
    p = write(tmp_path / "ch.csv", ["area", "channel"], [("basin", "cha01")])
    t = coupled_run(coupled_config([p], soil=False), "budget-channel", days=60)["table"]
    assert np.abs(t["budget:basin:closure_share"]).max() < B.CLOSURE_ATOL
    assert (t["budget:basin:sides"] == 0).all() and "budget:basin:from:outside" not in t
    np.testing.assert_allclose(t["budget:basin:recharge"], t["recharge:received"], rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(t["budget:basin:storage_sy"] + t["budget:basin:storage_ss"],
                               t["groundwater:storage_release"], rtol=1e-12, atol=1e-9)


def test_the_command_line_writes_increments(tmp_path, capsys):
    from basinledger.__main__ import main
    p = stand_in_project(tmp_path / "swat")
    assert main(["increments", str(p), "low=cha4", "up=cha1", "--out", str(tmp_path / "a.csv")]) == 0
    assert "low: 4 channels and reservoirs" in capsys.readouterr().out
    assert (tmp_path / "a.csv").read_text().splitlines() == ["area,channel", "low,cha2", "low,cha3", "low,cha4",
                                                              "low,res1", "up,cha1"]
    with pytest.raises(SystemExit):
        main(["increments", str(p), "cha4", "--out", str(tmp_path / "b.csv")])


@pytest.mark.slow
def test_check_lists_an_areas_problem(swatplus, tmp_path):
    from basinledger.driver import Basin
    p = write(tmp_path / "ch.csv", ["area", "channel"], [("basin", "cha09")])
    problems, notes = Basin.check(coupled_config([p], soil=False))
    assert any(x.startswith("[budget]") and "cha09" in x for x in problems), problems
    ok = write(tmp_path / "ok.csv", ["area", "row", "col"], [("corner", 0, 0)])
    problems, notes = Basin.check(coupled_config([ok], soil=False))
    assert not problems and any("[budget] area corner: 1 cell" in n for n in notes)


def test_areas_dont_change_a_replays_record_of_the_flow():
    """[budget] only reports: a record made without it replays with it."""
    import dataclasses
    from basinledger.replay import identity
    cfg = C.load(ROOT / "examples" / "synthetic" / "two_way.toml")
    assert identity(cfg, [], True, None) == identity(dataclasses.replace(cfg, budget_areas=[ROOT / "a.csv"]), [],
                                                     True, None)

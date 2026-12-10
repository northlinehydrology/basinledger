"""Riparian groundwater ET at stream cells (``[riparian_et]``; docs/design.md, Riparian groundwater ET at stream cells):
an EVT package of Basin Ledger's own on the stream cells, its surface the stream bed's top, its rate each day the
strip's share of the unmet demand SWAT+'s HRUs left, max(0, PET - ET).

The first part needs no models: the cells file, the strip's share, the demand, the package as written, the config and
the takeover's refusals. The second runs the soil link's column (Osu_1hru's one HRU over one MODFLOW 6 cell, the head
driven by a general head boundary; tests/test_water_table.py) with the strip on: identity at share 0, the cap, the
column's closure, and the strip next to the soil drain."""

from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pytest

from basinledger.coupling import riparian as RP
from basinledger.coupling.existing import PackageRole, problems, riparian_problems
from basinledger.mapping import AreaMap


def write(path: Path, text: str) -> Path:
    path.write_text(text)
    return path


# -- the cells file --

def test_the_cells_file_takes_either_grids_cells(tmp_path):
    c = RP.read_cells(write(tmp_path / "a.csv", "layer,row,col,surface_m,length_m\n0,3,4,101.5,200\n0,3,5,101.0,0\n"))
    assert c.cells == [(0, 3, 4), (0, 3, 5)] and len(c) == 2
    np.testing.assert_array_equal(c.surface, [101.5, 101.0])
    np.testing.assert_array_equal(c.length, [200.0, 0.0])
    v = RP.read_cells(write(tmp_path / "b.csv", "layer,icell2d,surface_m,length_m\n0,17,9.5,120\n"))
    assert v.cells == [(0, 17)]


@pytest.mark.parametrize("text, why", [
    ("node,surface_m,length_m\n4,1,1\n", "nodes aren't taken"),
    ("layer,row,col,surface_m,length_m\n0,1,1,5,10\n0,1,1,5,10\n", "twice"),
    ("layer,row,col,length_m\n0,1,1,10\n", "needs surface_m"),
    ("layer,row,col,surface_m,length_m\n0,1,1,5,-1\n", "0 or more"),
    ("layer,row,col,icell2d,surface_m,length_m\n0,1,1,,5,1\n0,,,3,5,1\n", "both DIS and DISV"),
    ("layer,row,col,surface_m,length_m\n", "no cells"),
])
def test_the_cells_file_refuses_what_it_cant_place(tmp_path, text, why):
    with pytest.raises(ValueError, match=why):
        RP.read_cells(write(tmp_path / "c.csv", text))


# -- the strip and the demand --

def test_the_strips_share_is_its_width_on_both_sides_held_to_the_hru_ground():
    area = np.full(3, 40_000.0)  # 200 m cells
    share, held = RP.strip_shares(np.array([200.0, 200.0, 800.0]), 30.0, area, np.array([40_000.0, 4_000.0, 4e4]))
    # 2 x 30 m x 200 m of stream over 40,000 m2 is the study's 0.30; the second cell has 10% of HRU ground, the third
    # a strip wider than the whole cell
    np.testing.assert_allclose(share, [0.30, 0.10, 1.0])
    np.testing.assert_array_equal(held, [False, True, True])
    share0, held0 = RP.strip_shares(np.array([200.0]), 0.0, area[:1], area[:1])
    assert share0[0] == 0.0 and not held0.any()


def test_each_cells_demand_is_its_pieces_by_their_ground():
    # cell 0: HRU a (30 m2) and b (10 m2); cell 1: b alone; cell 2: no HRU ground
    m = AreaMap(["a", "b"], np.array([0, 1, 1]), np.array([0, 0, 1]), np.array([30.0, 10.0, 50.0]))
    d = RP.cell_demand(m, np.array([0.004, 0.002]), np.array([0, 1, 2]), 3)
    np.testing.assert_allclose(d, [(30 * 0.004 + 10 * 0.002) / 40, 0.002, 0.0])


class StandInSwat:
    """swatplus-bmi's HRU PET and ET, m s-1, in its HRU order."""

    def __init__(self, names, pet_mm, et_mm):
        self._names, self.pet, self.et = list(names), np.array(pet_mm) / 86.4e6, np.array(et_mm) / 86.4e6

    def has(self, v):
        return v in (RP.PET, RP.ET)

    def names(self, v):
        return self._names

    def get(self, v):
        return np.asarray(self.pet if v == RP.PET else self.et, np.float32)


class StandInModflow:
    """One-layer, three-cell MODFLOW 6 stand-in: the riparian package on cells 0 and 2, 40,000 m2 each."""

    def __init__(self, package_nodes=(0, 2)):
        self.nodes, self.cell_area = 3, np.full(3, 40_000.0)
        self._pkg = np.array(package_nodes)
        self.set_to = {}
        self.flow = None

    def node(self, *cell):
        return int(cell[-1])

    def package_nodes(self, p):
        return self._pkg

    def node_values(self, var, p):
        return np.full(3, 110.0)

    def set_entries(self, var, p, values):
        self.set_to[var] = np.asarray(values, float)

    def simvals(self, p):
        return self.flow


def stand_in_link(width=30.0):
    # cell 0: HRU a on 30,000 m2 and b on 10,000; cell 2: b alone. The map's objects in another order than SWAT+'s
    m = AreaMap(["b", "a"], np.array([1, 0, 0]), np.array([0, 0, 2]), np.array([30_000.0, 10_000.0, 40_000.0]))
    sw = StandInSwat(["a", "b"], pet_mm=[5.0, 4.0], et_mm=[2.0, 6.0])  # a leaves 3 mm, b none (ET above PET)
    cells = RP.Cells([(0, 0, 0), (0, 0, 2)], np.array([100.0, 101.0]), np.array([200.0, 100.0]))
    link = RP.RiparianET(sw, m, cells, width, 2.5, "riparian")
    mf = StandInModflow()
    link.attach(mf)
    return link, mf


def test_the_days_rate_is_the_strips_share_of_the_unmet_demand_and_never_above_it():
    link, mf = stand_in_link()
    demand = link.before_solve()
    # cell 0: a's 3 mm on three quarters of its ground, b's none; share 2 x 30 x 200 / 40,000; cell 2: b alone, none
    d0 = 0.75 * 0.003
    np.testing.assert_allclose(mf.set_to["RATE"], [0.30 * d0, 0.0], rtol=1e-6)
    np.testing.assert_array_equal(mf.set_to["SURFACE"], [100.0, 101.0])
    np.testing.assert_array_equal(mf.set_to["DEPTH"], [2.5, 2.5])
    assert demand == pytest.approx(0.30 * d0 * 40_000.0, rel=1e-6)
    mf.flow = -mf.set_to["RATE"] * 40_000.0 * np.array([0.6, 0.0])  # the head part way down the extinction depth
    assert link.after_solve() == pytest.approx(0.6 * demand)
    assert link.above_demand_share() == 0.0
    mf.flow = -mf.set_to["RATE"] * 40_000.0 * 1.01  # never from MODFLOW 6: the ledger's zero would stop the run
    link.after_solve()
    assert link.above_demand_share() == pytest.approx(0.01)


def test_share_0_sets_no_et():
    link, mf = stand_in_link(width=0.0)
    assert link.before_solve() == 0.0
    np.testing.assert_array_equal(mf.set_to["RATE"], [0.0, 0.0])


def test_leaf_on_scales_the_days_rate_by_its_month():
    link, mf = stand_in_link()
    full = link.before_solve()
    link.leaf_on = np.array([0.0] * 3 + [0.5] + [1.0] * 6 + [0.5, 0.0])
    assert link.before_solve(1) == 0.0
    np.testing.assert_array_equal(mf.set_to["RATE"], [0.0, 0.0])
    assert link.before_solve(4) == pytest.approx(0.5 * full)
    assert link.before_solve(7) == pytest.approx(full)
    with pytest.raises(ValueError, match="needs the day's month"):
        link.before_solve()


def test_leaf_on_must_be_twelve_factors_0_to_1():
    m = AreaMap(["a"], np.array([0]), np.array([0]), np.array([40_000.0]))
    cells = RP.Cells([(0, 0, 0)], np.array([100.0]), np.array([200.0]))
    for bad in ([1.0] * 11, [1.2] + [1.0] * 11, [-0.1] + [1.0] * 11):
        with pytest.raises(ValueError, match="twelve monthly factors"):
            RP.RiparianET(StandInSwat(["a"], [1.0], [0.0]), m, cells, 30.0, 3.0, "riparian", bad)


def test_the_config_takes_leaf_on(tmp_path):
    from basinledger import config as C
    r = C.load(write(tmp_path / "t.toml", config_text(more="leaf_on = [0, 0, 0, 0.5, 1, 1, 1, 1, 1, 1, 0.5, 0]")))
    assert r.riparian_et["leaf_on"] == [0, 0, 0, 0.5, 1, 1, 1, 1, 1, 1, 0.5, 0]
    for bad in ("leaf_on = [1, 1]", "leaf_on = [2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1]", 'leaf_on = "summer"'):
        with pytest.raises(ValueError, match="twelve monthly factors"):
            C.load(write(tmp_path / "u.toml", config_text(more=bad)))


def test_the_link_refuses_a_package_off_the_cells_file():
    m = AreaMap(["a"], np.array([0]), np.array([0]), np.array([4e4]))
    cells = RP.Cells([(0, 0, 0), (0, 0, 2)], np.array([1.0, 1.0]), np.array([1.0, 1.0]))
    link = RP.RiparianET(StandInSwat(["a"], [1.0], [0.0]), m, cells, 30.0, 3.0)
    with pytest.raises(ValueError, match="one entry per cell of the cells file"):
        link.attach(StandInModflow(package_nodes=(2, 0)))


def test_the_link_notes_cells_without_ground_and_a_bed_above_the_top():
    m = AreaMap(["a"], np.array([0]), np.array([0]), np.array([4e4]))
    cells = RP.Cells([(0, 0, 0), (0, 0, 2)], np.array([100.0, 115.0]), np.array([200.0, 100.0]))
    link = RP.RiparianET(StandInSwat(["a"], [1.0], [0.0]), m, cells, 30.0, 3.0)
    link.attach(StandInModflow())
    text = " ".join(link.notes)
    assert "1 of 2 cells have no HRU ground" in text and "1 cells have the stream bed above MODFLOW 6's top" in text


def test_the_link_needs_swatplus_bmis_pet_and_et():
    class Without(StandInSwat):
        def has(self, v):
            return v == RP.ET
    m = AreaMap(["a"], np.array([0]), np.array([0]), np.array([4e4]))
    cells = RP.Cells([(0, 0, 0)], np.array([1.0]), np.array([1.0]))
    with pytest.raises(ValueError, match="potential_evapotranspiration"):
        RP.RiparianET(Without(["a"], [1.0], [0.0]), m, cells, 30.0, 3.0)


# -- the package and the takeover --

def tiny_model(ws: Path, evt: bool = False) -> Path:
    import flopy
    sim = flopy.mf6.MFSimulation(sim_name="t", sim_ws=ws, exe_name="mf6")
    flopy.mf6.ModflowTdis(sim, time_units="days", nper=1, perioddata=[(1.0, 1, 1.0)])
    flopy.mf6.ModflowIms(sim)
    gwf = flopy.mf6.ModflowGwf(sim, modelname="gwf")
    flopy.mf6.ModflowGwfdis(gwf, length_units="meters", nlay=1, nrow=2, ncol=3, delr=200.0, delc=200.0, top=110.0,
                            botm=80.0)
    flopy.mf6.ModflowGwfnpf(gwf, k=50.0)
    flopy.mf6.ModflowGwfic(gwf, strt=105.0)
    flopy.mf6.ModflowGwfchd(gwf, stress_period_data={0: [((0, 1, 0), 105.0)]}, pname="chd")
    if evt:
        flopy.mf6.ModflowGwfevt(gwf, stress_period_data={0: [((0, 0, 0), 109.0, 0.001, 2.0)]}, pname="evt")
    sim.write_simulation(silent=True)
    return ws


def test_the_package_is_written_into_the_runs_copy(tmp_path):
    ws = tiny_model(tmp_path)
    cells = RP.Cells([(0, 0, 1), (0, 1, 2)], np.array([104.25, 103.5]), np.array([200.0, 150.0]))
    note = RP.write_package(ws, "gwf", "riparian", cells, 3.0)
    assert "2 stream cells" in note
    text = (ws / "gwf.riparian.evt").read_text()
    assert "MAXBOUND  2" in text and "1 1 2  104.25  0.0  3" in text and "1 2 3  103.5  0.0  3" in text
    assert "EVT6  gwf.riparian.evt  riparian" in (ws / "gwf.nam").read_text()
    with pytest.raises(ValueError, match="has a package 'riparian'"):
        RP.write_package(ws, "gwf", "riparian", cells, 3.0)
    with pytest.raises(ValueError, match="DIS form"):
        RP.write_package(ws, "gwf", "rip2", RP.Cells([(0, 4)], np.array([1.0]), np.array([1.0])), 3.0)


def test_the_package_runs_in_modflow_6_and_takes_its_rate_from_memory(tmp_path, libmf6):
    """libmf6 reads the package as written, and the rate, surface and depth set in memory are the ones it solves
    with: the full rate over the cell with the head above the surface, a share of it part way down, none below."""
    from basinledger.coupling.modflow6 import Modflow6
    ws = tiny_model(tmp_path)
    cells = RP.Cells([(0, 0, 0), (0, 0, 1), (0, 0, 2)], np.zeros(3), np.zeros(3))
    RP.write_package(ws, "gwf", "riparian", cells, 3.0)
    mf = Modflow6(ws, "gwf")
    try:
        mf.prepare_day()
        np.testing.assert_array_equal(mf.package_nodes("riparian"), [0, 1, 2])
        # the head stays at 105: surfaces 104 (above it: full), 106.5 (half way down 3 m: half), 109 (below: none)
        mf.set_entries("SURFACE", "riparian", np.array([104.0, 106.5, 109.0]))
        mf.set_entries("DEPTH", "riparian", np.full(3, 3.0))
        mf.set_entries("RATE", "riparian", np.full(3, 1e-9))  # small: the head barely moves
        mf.solve_day()
        q = -mf.simvals("riparian")
        full = 1e-9 * 40_000.0
        assert q[0] == pytest.approx(full, rel=1e-6)
        assert q[1] == pytest.approx(full * (105.0 - 103.5) / 3.0, rel=1e-3)
        assert q[2] == 0.0
    finally:
        mf.finalize()


def role(package, type_, taken=0, entries=4):
    return PackageRole(package, type_, entries, taken, "riparian groundwater ET" if taken else "")


def test_the_soil_links_refusal_of_evt_is_lifted_for_the_riparian_package_alone():
    bad, notes = problems([role("riparian", "evt", taken=4)], groundwater_to_soil=True)
    assert not bad and not notes  # Basin Ledger's package: its rate is the demand SWAT+ left
    bad, _ = problems([role("riparian", "evt", taken=4), role("evt", "evt")], groundwater_to_soil=True)
    assert len(bad) == 1 and bad[0].startswith("evt: EVT takes groundwater ET") and "[riparian_et]" in bad[0]


def test_the_models_own_evt_on_a_riparian_cell_is_refused():
    class Nodes:
        def package_nodes(self, p):
            return {"evt": np.array([5, 6, 7]), "evt_hills": np.array([20, 21])}[p]
    rows = [role("riparian", "evt", taken=2), role("evt", "evt"), role("evt_hills", "evt")]
    bad = riparian_problems(rows, Nodes(), np.array([7, 9]), "riparian")
    assert len(bad) == 1 and bad[0].startswith("evt: the model's own EVT on 1 of [riparian_et]'s cells (node 7")


# -- the config --

CONFIG = """
name = "t"
[swatplus]
project = "p"
[modflow6]
workspace = "mf"
[recharge]
package = "rch"
source = "hru"
map = "all:hru0001"
{extra}
[riparian_et]
cells = "riparian.csv"
width_m = {width}
extinction_depth = {depth}
{more}
"""


def config_text(extra="", more="", width="30", depth="3.0"):
    return CONFIG.format(extra=extra, more=more, width=width, depth=depth)


def test_the_config_takes_riparian_et(tmp_path):
    from basinledger import config as C
    r = C.load(write(tmp_path / "t.toml", config_text(more='package = "Rip"'))).riparian_et
    assert r == {"cells": tmp_path / "riparian.csv", "width_m": 30.0, "extinction_depth": 3.0, "package": "rip",
                 "leaf_on": None}
    assert C.load(write(tmp_path / "u.toml", config_text())).riparian_et["package"] == "riparian"


@pytest.mark.parametrize("settings, why", [
    ({"more": "depth = 2"}, "unknown settings"),
    ({"width": "-1"}, "width_m is a number of metres, 0 or more"),
    ({"depth": "0"}, "extinction_depth is a number of metres, above 0"),
    ({"width": "true"}, "width_m"),
    ({"more": 'package = "has space"'}, "package is a MODFLOW 6 package name"),
    ({"extra": '[replay]\nrecord = "r"'}, "not built with \\[replay\\]"),
])
def test_the_config_refuses_riparian_et_where_it_isnt_built(tmp_path, settings, why):
    from basinledger import config as C
    with pytest.raises(ValueError, match=why):
        C.load(write(tmp_path / "t.toml", config_text(**settings)))


def test_the_config_needs_the_hru_map(tmp_path):
    from basinledger import config as C
    text = config_text().replace('source = "hru"', 'source = "aquifer"')
    with pytest.raises(ValueError, match='source = "hru"'):
        C.load(write(tmp_path / "t.toml", text))


# -- on the soil link's column --

# the column (tests/test_water_table.py): MODFLOW 6's top at the land surface, the drain rule's layout, as the
# Virginia study runs; the stream bed 0.2 m below the profile's bottom, so the strip takes groundwater on days the
# soil drain doesn't, and both on days the head is above the profile's bottom
CELL = 100_000.0 ** 0.5   # examples/synthetic/model.py's COLUMN_CELL
LENGTH = CELL             # the stream across the cell
WIDTH = 30.0              # a side: the strip's share 2 x 30 / 316 = 0.19


def bed():
    from test_water_table import TOP
    return TOP - 0.2


def cells_file(folder: Path, surface: float) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    return write(folder / f"riparian-{surface:.3f}.csv",
                 f"layer,row,col,surface_m,length_m\n0,0,0,{surface},{LENGTH}\n")


def riparian_config(folder: Path, width=WIDTH, depth=1.0, link=True, kind="cycle", surface=None, riparian=True):
    from test_water_table import column_config
    cfg = column_config(kind, link=link, rule="drain", land_top=True)
    if riparian:
        cfg.riparian_et = {"cells": cells_file(folder, bed() if surface is None else surface), "width_m": width,
                           "extinction_depth": depth, "package": "riparian"}
    return cfg


def riparian_run(cfg, name, days=None):
    """The run day by day, with SWAT+'s PET and ET and MODFLOW 6's flows read at each pause."""
    from test_water_table import DAYS

    from basinledger.driver import Basin
    days = DAYS if days is None else days
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, users=False, days=days)
    rec = {k: [] for k in ("pet", "et", "head", "evt", "drain")}
    while b.day < days:
        b.run(1)
        rec["pet"].append(float(b.sw.get(RP.PET)[0]) * RP.DAY)
        rec["et"].append(float(b.sw.get(RP.ET)[0]) * RP.DAY)
        rec["head"].append(float(b.mf6.head()[0]))
        rec["evt"].append(float(-b.mf6.simvals("riparian").sum()) if b.riparian is not None else 0.0)
        rec["drain"].append(float(-b.mf6.simvals("soil").sum()) if b.gw_soil is not None else 0.0)
    b.write_outputs()
    out = {"table": b.ledger.table(), "folder": b.folder, "series": dict(b.series),
           "share": None if b.riparian is None else float(b.riparian.share[0]),
           "area": float(b.mf6.cell_area[0]), **{k: np.array(v) for k, v in rec.items()}}
    b.finalize()
    return out


@pytest.fixture(scope="module")
def runs(swatplus, tmp_path_factory):
    """The column with the soil drain and the strip, the drain alone, and the strip alone."""
    folder = tmp_path_factory.mktemp("riparian")
    return {"both": riparian_run(riparian_config(folder), "riparian-both"),
            "drain": riparian_run(riparian_config(folder, riparian=False), "riparian-drain-alone"),
            "strip": riparian_run(riparian_config(folder, link=False), "riparian-strip-alone")}


@pytest.mark.slow
def test_share_0_is_the_run_without_riparian_et_bit_for_bit(runs, tmp_path):
    zero = riparian_run(riparian_config(tmp_path, width=0.0), "riparian-share-0")
    alone = runs["drain"]
    assert np.all(zero["table"]["riparian_et:demand"] == 0.0) and np.all(zero["evt"] == 0.0)
    np.testing.assert_array_equal(zero["head"], alone["head"])
    np.testing.assert_array_equal(zero["series"]["flow:cha01"], alone["series"]["flow:cha01"])
    np.testing.assert_array_equal(zero["et"], alone["et"])
    shared = [k for k in alone["table"] if k in zero["table"]]
    assert len(shared) > 20
    for k in shared:
        np.testing.assert_array_equal(zero["table"][k], alone["table"][k], err_msg=k)


@pytest.mark.slow
def test_the_strip_never_takes_more_than_the_unmet_demand(runs):
    """Against SWAT+'s own PET and ET, read at each pause: the take is never above the strip's area times
    max(0, PET - ET), and is all of it on days the head is at or above the bed."""
    for r in (runs["both"], runs["strip"]):
        t = r["table"]
        cap = r["share"] * r["area"] * np.clip(r["pet"] - r["et"], 0.0, None)
        np.testing.assert_allclose(t["riparian_et:demand"], cap, rtol=1e-6, atol=1e-9)
        np.testing.assert_allclose(t["riparian_et:taken"], r["evt"], rtol=1e-12)
        assert np.all(r["evt"] <= cap * (1 + 1e-9) + 1e-12)
        assert np.all(t["riparian_et:above_demand_share"] == 0.0)
        assert (cap > 0).sum() > 30 and r["evt"].sum() > 0  # days with demand, and a take
        up = r["head"] >= bed()
        assert up.any() and (~up).any()
        np.testing.assert_allclose(r["evt"][up], cap[up], rtol=1e-6)  # the full rate above the bed
        part = ~up & (cap > 0)
        assert np.all(r["evt"][part] < cap[part])  # part way down the extinction depth


@pytest.mark.slow
def test_nothing_is_taken_below_the_extinction_depth(swatplus, tmp_path):
    from test_water_table import TOP
    # the head held near TOP - 1.0: a bed at TOP - 0.2 with 0.5 m of roots doesn't reach it
    r = riparian_run(riparian_config(tmp_path, kind="below", link=False, depth=0.5), "riparian-below", days=60)
    assert np.all(r["head"] < bed() - 0.5) and r["head"].max() < TOP
    assert r["table"]["riparian_et:demand"].sum() > 0 and np.all(r["evt"] == 0.0)


@pytest.mark.slow
def test_the_column_closes_with_the_riparian_et(runs):
    """MODFLOW 6's side every day (the ledger's closure) and over the run (the whole-basin balance, the riparian ET
    out of the groundwater), with the strip and the soil drain both on."""
    from basinledger.balance import basin_balance
    r = runs["both"]
    t = r["table"]
    assert np.nanmax(np.abs(t["groundwater:closure_share"])) <= 1e-6
    np.testing.assert_array_equal(t["groundwater:boundary:riparian"], 0.0)  # a link's: not water from outside
    b = basin_balance(r["folder"], "cha01")
    assert b["groundwater_et_riparian"] == pytest.approx(t["riparian_et:taken"].sum())
    assert b["groundwater_et_riparian"] > 0
    gross = b["recharge_received"] + b["groundwater_to_soil_sent"] + b["groundwater_et_riparian"]
    assert abs(b["groundwater_residual"]) <= 1e-6 * gross
    assert b["et_total"] == pytest.approx(b["et_land"] + b["groundwater_et_riparian"])
    import json
    s = json.loads((r["folder"] / "outputs" / "summary.json").read_text())["riparian_et"]
    assert s["cells"] == 1 and s["taken_m3"] == pytest.approx(b["groundwater_et_riparian"])
    assert s["strip_area_m2"] == pytest.approx(2 * WIDTH * LENGTH)


@pytest.mark.slow
def test_a_restart_needs_nothing_saved_for_the_strip(swatplus, tmp_path):
    from test_water_table import column_run
    cfg = riparian_config(tmp_path)
    whole = column_run(cfg, "riparian-whole", days=90)
    first = column_run(cfg, "riparian-first", days=90, save_at=45)
    rest = column_run(cfg, "riparian-rest", days=90, restart=first["folder"] / "state")
    assert whole["table"]["riparian_et:taken"][45:].sum() > 0
    for k in ("riparian_et:demand", "riparian_et:taken", "gw_soil:sent", "groundwater:storage_release"):
        np.testing.assert_array_equal(rest["table"][k], whole["table"][k], err_msg=k)
    np.testing.assert_array_equal(rest["series"]["flow:cha01"], whole["series"]["flow:cha01"])
    np.testing.assert_array_equal(rest["heads"], whole["heads"])


@pytest.mark.slow
def test_next_to_the_soil_drain_nothing_is_counted_twice(runs):
    """The overlap (docs/design.md, Next to the soil link): on a cell where the drain sends groundwater up into the
    soil and the strip transpires, both act in the same solve. Each is one of MODFLOW 6's flows, booked once; the
    strip takes only what SWAT+'s ET, with the drain's water in the soil, left of PET; and the strip leaves the drain
    less to send up."""
    both, drain, strip = runs["both"], runs["drain"], runs["strip"]
    t = both["table"]
    same_day = (both["drain"] > 0) & (both["evt"] > 0)
    assert same_day.sum() >= 10
    # each flow MODFLOW 6's own, in its account and no other
    np.testing.assert_allclose(t["gw_soil:sent"], both["drain"], rtol=1e-12)
    np.testing.assert_allclose(t["riparian_et:taken"], both["evt"], rtol=1e-12)
    # the strip's ET, SWAT+'s on its ground plus the groundwater, never above PET on the strip
    strip_area = both["share"] * both["area"]
    assert np.all(both["et"] * strip_area + both["evt"] <= both["pet"] * strip_area * (1 + 1e-6) + 1e-9)
    # the drain's water in the soil is in SWAT+'s ET the next day, so the demand left for the strip is less
    assert both["et"].sum() > strip["et"].sum()
    assert t["riparian_et:demand"].sum() < strip["table"]["riparian_et:demand"].sum()
    # one head, two outflows: the strip leaves the drain less to send up
    assert t["gw_soil:sent"].sum() < drain["table"]["gw_soil:sent"].sum()


@pytest.mark.slow
def test_on_the_small_aquifer_an_areas_budget_has_the_strips_et(swatplus, tmp_path):
    """Osu_1hru over the synthetic 10 x 10 aquifer with its soil drain (tests/test_budget.py's coupled run), the strip
    on the river's ten cells along the west edge: each area's budget has the riparian ET as a term of its own, the
    ledger's, and closes with it."""
    from test_budget import coupled_config, coupled_run
    from test_gwsoil import need_gw_soil

    from basinledger import budget as B
    need_gw_soil()
    areas = write(tmp_path / "halves.csv", "area,row,col\n" + "".join(
        f"{'west' if c < 5 else 'east'},{r},{c}\n" for r in range(10) for c in range(10)))
    cells = write(tmp_path / "riparian.csv", "layer,row,col,surface_m,length_m\n" + "".join(
        f"0,{r},0,87.9,{100_000.0 ** 0.5 / 10}\n" for r in range(10)))
    cfg = coupled_config([areas])
    cfg.riparian_et = {"cells": cells, "width_m": 5.0, "extinction_depth": 2.0, "package": "riparian"}
    t = coupled_run(cfg, "riparian-areas", days=90)["table"]
    assert t["riparian_et:taken"].sum() > 0 and t["gw_soil:sent"].sum() > 0
    np.testing.assert_allclose(t["budget:west:riparian_et"], -t["riparian_et:taken"], rtol=1e-12, atol=1e-12)
    np.testing.assert_array_equal(t["budget:east:riparian_et"], 0.0)
    for a in ("west", "east"):
        assert np.abs(t[f"budget:{a}:closure_share"]).max() < B.CLOSURE_ATOL
    assert np.all(t["riparian_et:taken"] <= t["riparian_et:demand"] * (1 + 1e-9))

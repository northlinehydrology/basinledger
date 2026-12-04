"""Closed depressions (``[kettles]``; coupling/kettles.py): a share of a kettle channel's outflow taken out of SWAT+'s
routing each day and set on the cells under the depression as recharge.

The first part needs no models: the depressions file, the link's placement of what was taken, the floor, its
refusals and the config's. The second is the toy case on the models (needs swatplus-bmi 0.21.0's
``channel_water__outflow_taken_fraction``, skipped otherwise), Osu_1hru's one channel cha01 as one kettle whose
footprint is two cells and half of a third:

- on the synthetic one-way example (its recharge spread over a 4.2 km2 aquifer), at shares 0, 0.5 and 1: every day the
  ledger holds what SWAT+ took to the share of the outflow before the take, what the cells got to what was taken, and
  what MODFLOW 6's recharge received to every sender; over the run the whole basin closes with the water taken out of
  the channel; share 0 is the run without the link, to the bit; share 1 leaves nothing at the outlet and raises the
  heads under the depression; calibration's share replaces the config's;
- on the two-way example (the aquifer also feeds cha01, through the river): without a floor the water goes round,
  aquifer to channel to the ground under the depression, and the head climbs (seen while building this, Dec 4, 2026:
  to the 100 m land surface in two years at share 0.5, past 5,000 m at share 1); with the depression's floor, at share
  0.5, the water table stops at it, the river's loss on its losing days comes from what the take leaves, and the basin
  still closes.
"""

from __future__ import annotations

import csv
import shutil
import warnings
from pathlib import Path

import numpy as np
import pytest

from basinledger import config as C
from basinledger.coupling import kettles as KT
from basinledger.mapping import AreaMap


def write(path: Path, text: str) -> Path:
    path.write_text(text)
    return path


# -- units ------------------------------------------------------------------------------------------------------------

class StandInSwat:
    """swatplus-bmi's channel reads and the share set, for channels ``names``. The day: ``q`` the outflow SWAT+ would
    route with nothing taken (m3 d-1), ``loss`` a groundwater loss after the take."""

    def __init__(self, names, q, loss=None):
        self._names, self.q = list(names), np.asarray(q, float)
        self.loss = np.zeros(len(names)) if loss is None else np.asarray(loss, float)
        self.share = np.zeros(len(names))

    # Swat's helpers
    def has(self, v):
        return v in (KT.SHARE, KT.TAKEN, KT.QOUT, KT.GW_EXCHANGE)

    def names(self, v):
        return list(self._names)

    def get(self, v):
        took = (self.share * self.q).astype(np.float32).astype(float)
        lost = np.minimum(self.loss, self.q - took)
        return {KT.TAKEN: took / 86400, KT.QOUT: (self.q - took - lost) / 86400,
                KT.GW_EXCHANGE: -lost / 86400}[v]

    # the BMI
    def set_value_at_indices(self, v, idx, values):
        assert v == KT.SHARE
        self.share[:] = 0.0
        self.share[idx] = values


def link(shares, q=(100.0, 40.0, 7.0), loss=None, exchange=False):
    sw = StandInSwat(["cha01", "cha02", "cha03"], q, loss)
    deps = [("cha03", "till"), ("cha01", "outwash")]
    # cha03 over cells 0 and 1 (three to one), cha01 over cell 4 alone
    amap = AreaMap(["cha03", "cha01"], np.array([0, 0, 1]), np.array([0, 1, 4]), np.array([750.0, 250.0, 1000.0]))
    return sw, KT.KettleLink(sw, sw, deps, amap, shares, 6, exchange=exchange)


@pytest.mark.parametrize("share", [0.0, 0.5, 1.0])
def test_each_kettle_takes_its_class_share_and_its_cells_get_all_of_it(share):
    sw, k = link({"outwash": share, "till": 1.0})
    k.before_swat()
    np.testing.assert_array_equal(sw.share, [share, 0.0, 1.0])  # cha02 isn't a kettle: nothing set
    taken = k.after_swat()
    assert taken == pytest.approx(share * 100.0 + 7.0, rel=1e-6)
    assert k.due == pytest.approx(taken, rel=1e-6)
    assert k.by_class() == pytest.approx({"outwash": share * 100.0, "till": 7.0}, rel=1e-6)
    cells = k.cells()
    assert cells.sum() == pytest.approx(taken, rel=1e-12)
    np.testing.assert_allclose(cells, [0.75 * 7.0, 0.25 * 7.0, 0, 0, share * 100.0, 0], rtol=1e-6)


def test_the_share_due_counts_a_loss_taken_after_it():
    sw, k = link({"outwash": 0.5, "till": 0.5}, loss=(80.0, 0.0, 1.0), exchange=True)
    k.before_swat()
    taken = k.after_swat()
    assert taken == pytest.approx(0.5 * 107.0, rel=1e-6)
    # the outflow read is after both; the due share is of the outflow before them
    assert k.due == pytest.approx(taken, rel=1e-6)


def test_the_depressions_file(tmp_path):
    p = write(tmp_path / "k.csv", "depression,channel,class,upstream_km2\n17,cha0042,outwash,3.2\n9,cha0007,till,1.1\n")
    got = KT.read_depressions(p)
    assert [d[:2] for d in got] == [("cha0042", "outwash"), ("cha0007", "till")]
    assert all(np.isnan(d[2]) for d in got)  # no floors
    with pytest.raises(ValueError, match="twice"):
        KT.read_depressions(write(tmp_path / "d.csv", "channel,class\ncha1,a\ncha1,b\n"))
    with pytest.raises(ValueError, match="needs columns"):
        KT.read_depressions(write(tmp_path / "e.csv", "channel,kind\ncha1,a\n"))


@pytest.mark.parametrize("shares, deps, why", [
    ({"outwash": 0.5}, [("cha03", "till"), ("cha01", "outwash")], "no share for classes"),
    ({"outwash": 1.5, "till": 0.0}, [("cha03", "till"), ("cha01", "outwash")], "0 to 1"),
    ({"outwash": 0.5, "till": 0.0}, [("cha09", "till"), ("cha01", "outwash")], "not in SWAT"),
])
def test_the_link_refuses(shares, deps, why):
    sw = StandInSwat(["cha01", "cha02", "cha03"], (1.0, 1.0, 1.0))
    amap = AreaMap([c for c, _ in deps], np.array([0, 1]), np.array([0, 1]), np.array([1.0, 1.0]))
    with pytest.raises(ValueError, match=why):
        KT.KettleLink(sw, sw, deps, amap, shares, 4)


def test_a_depression_with_no_cells_is_refused():
    sw = StandInSwat(["cha01", "cha02"], (1.0, 1.0))
    amap = AreaMap(["cha01", "cha02"], np.array([0]), np.array([0]), np.array([1.0]))
    with pytest.raises(ValueError, match="no cells"):
        KT.KettleLink(sw, sw, [("cha01", "a"), ("cha02", "a")], amap, {"a": 1.0}, 4)


def test_without_swatplus_bmi_0_21_it_says_so():
    class Old(StandInSwat):
        def has(self, v):
            return v in (KT.QOUT, KT.GW_EXCHANGE)
    sw = Old(["cha01"], (1.0,))
    with pytest.raises(ValueError, match="0.21.0"):
        KT.KettleLink(sw, sw, [("cha01", "a")], AreaMap(["cha01"], np.array([0]), np.array([0]), np.array([1.0])),
                      {"a": 1.0}, 1)


BASE = """name = "k"
[swatplus]
project = "p"
[modflow6]
builder = "model:build_small"
[recharge]
map = "all:aqu001"
"""


@pytest.mark.parametrize("section, why", [
    ('[kettles]\ndepressions = "k.csv"\nmap = "m.csv"\n', "needs \\['share'\\]"),
    ('[kettles]\ndepressions = "k.csv"\nmap = "m.csv"\nshare = { a = 1.2 }\n', "0 to 1"),
    ('[kettles]\ndepressions = "k.csv"\nmap = "m.csv"\nshare = { a = true }\n', "0 to 1"),
    ('[kettles]\ndepressions = "k.csv"\nmap = "m.csv"\nshare = { a = 1.0 }\nfill = 1\n', "unknown settings"),
    ('[kettles]\ndepressions = "k.csv"\nmap = "m.csv"\nshare = { a = 1.0 }\n[replay]\nrecord = "r"\n',
     "not built with \\[replay\\]"),
])
def test_the_config_refuses(tmp_path, section, why):
    with pytest.raises(ValueError, match=why):
        C.load(write(tmp_path / "basin.toml", BASE + section))


def test_the_config_reads_it(tmp_path):
    cfg = C.load(write(tmp_path / "basin.toml", BASE + '[kettles]\ndepressions = "k.csv"\nmap = "m.csv"\n'
                                                       'share = { outwash = 1, till = 0.25 }\n'))
    assert cfg.kettles == {"depressions": tmp_path / "k.csv", "map": tmp_path / "m.csv",
                           "share": {"outwash": 1.0, "till": 0.25}}


def test_a_kettles_parameter_is_a_calibration_parameter():
    from basinledger.calibration import Parameter
    p = Parameter("kettle_till", "kettles", "till", 0.4, 0.0, 1.0)
    assert p.model == "kettles"


def test_a_depression_at_its_floor_takes_nothing_that_day():
    sw = StandInSwat(["cha01", "cha02", "cha03"], (100.0, 40.0, 7.0))
    deps = [("cha03", "till", 90.0), ("cha01", "outwash", 95.0)]
    amap = AreaMap(["cha03", "cha01"], np.array([0, 0, 1]), np.array([0, 1, 4]), np.array([750.0, 250.0, 1000.0]))
    k = KT.KettleLink(sw, sw, deps, amap, {"outwash": 1.0, "till": 1.0}, 6)
    heads = np.array([89.0, 93.0, 0, 0, 94.0, 0])  # cha03's water table 0.75 x 89 + 0.25 x 93 = 90.0: at its floor
    k.before_swat(heads)
    np.testing.assert_array_equal(sw.share, [1.0, 0.0, 0.0])
    assert k.flooded == 1
    k.after_swat()
    assert k.due == pytest.approx(100.0, rel=1e-6) and k.taken.sum() == pytest.approx(100.0, rel=1e-6)
    heads[0] = -1e30  # a dry cell: the water table is below it
    k.before_swat(heads)
    np.testing.assert_array_equal(sw.share, [1.0, 0.0, 1.0])
    with pytest.raises(ValueError, match="heads"):
        k.before_swat()


def test_the_floor_column(tmp_path):
    p = write(tmp_path / "k.csv", "channel,class,floor_m\ncha1,a,250.5\ncha2,a,\n")
    got = KT.read_depressions(p)
    assert got[0] == ("cha1", "a", 250.5) and np.isnan(got[1][2])
    with pytest.raises(ValueError, match="not a number"):
        KT.read_depressions(write(tmp_path / "b.csv", "channel,class,floor_m\ncha1,a,low\n"))


# -- the toy case on the models ---------------------------------------------------------------------------------------

DAYS = 731
ONE_WAY = [(0, 10, 20, 2500.0), (0, 10, 21, 2500.0), (0, 11, 21, 1250.0)]  # 50 m cells: two and half of one
TWO_WAY = [(0, 2, 6, 1000.0), (0, 2, 7, 1000.0), (0, 3, 7, 500.0)]         # 1,000 m2 cells
FLOOR = 89.5  # m: the two-way aquifer starts at 88.5 under the river's fixed 88.0 stage


def need_outflow_take(swatplus):
    from swatplus_bmi import SwatPlusBmi
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        shutil.copytree(swatplus / "Osu_1hru", f"{d}/p")
        m = SwatPlusBmi()
        m.initialize(f"{d}/p")
        has = KT.SHARE in m.get_input_var_names()
        m.finalize()
    if not has:
        pytest.skip("swatplus-bmi has no channel_water__outflow_taken_fraction (0.21.0)")


def toy_files(folder: Path, footprint, floor=None) -> tuple[Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    deps = write(folder / "kettles.csv", "depression,channel,class,floor_m\n1,cha01,outwash,"
                 + ("" if floor is None else str(floor)) + "\n")
    with open(folder / "kettle_cells.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["object", "layer", "row", "col", "area_m2"])
        for lay, r, c, a in footprint:
            w.writerow(["cha01", lay, r, c, a])
    return deps, folder / "kettle_cells.csv"


def run_toy(share, name, example="basin.toml", kettles=True, days=DAYS, parameters=None, floor=None):
    from basinledger.driver import Basin
    from conftest import ROOT, RUNS
    cfg = C.load(ROOT / "examples" / "synthetic" / example)
    cfg.run_folder = RUNS
    cfg.outputs = dict(cfg.outputs, balance="cha01")
    footprint = ONE_WAY if example == "basin.toml" else TWO_WAY
    if kettles:
        deps, cells = toy_files(RUNS / f"{name}-inputs", footprint, floor)
        cfg.kettles = {"depressions": deps, "map": cells, "share": {"outwash": share}}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days, parameters=parameters)
        b.run()
        b.write_outputs()
    table = b.ledger.table()
    nodes = [b.mf6.node(lay, r, c) for lay, r, c, _ in footprint]
    heads = b.mf6.head()[nodes].copy()
    b.finalize()
    return table, RUNS / name, heads


@pytest.fixture(scope="module")
def toy(swatplus):
    need_outflow_take(swatplus)
    return {s: run_toy(s, f"kettles-{s}") for s in (0.0, 0.5, 1.0)} | {None: run_toy(None, "kettles-none",
                                                                                      kettles=False)}


def flows(run: Path) -> np.ndarray:
    with open(run / "outputs" / "series.csv", newline="") as f:
        return np.array([float(r["flow:cha01"]) for r in csv.DictReader(f)]) * 86400.0


def check_balance(t, run, share=None, today=None):
    """The ledger's pairs again, the share of the outflow before the take, and the whole basin."""
    from basinledger.balance import basin_balance
    taken, sent, due = t["kettles:taken"], t["kettles:sent"], t["kettles:due"]
    assert len(taken) == DAYS and not np.isnan(taken).any()
    np.testing.assert_allclose(taken, due, rtol=1e-6, atol=1e-6)
    np.testing.assert_allclose(sent, taken, rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(t["recharge:received"], t["recharge:sent"] + sent, rtol=1e-9, atol=1e-6)
    np.testing.assert_array_equal(t["kettles:outwash:taken"], taken)
    # the outflow before the take: the outlet's flow, what was taken and the river's loss after it
    loss = np.clip(-t["exchange:cha01:applied"], 0.0, None) if "exchange:cha01:applied" in t else 0.0
    before = flows(run) + taken + loss
    np.testing.assert_allclose(taken, (share if today is None else today) * before, rtol=1e-5, atol=1e-6)
    r = basin_balance(run, "cha01")
    assert r["channels_to_kettles"] == pytest.approx(float(np.sum(taken)), rel=1e-12)
    assert abs(r["groundwater_residual"]) <= 1e-6 * r["recharge_received"]
    assert abs(r["channels_residual"]) <= 0.001 * (r["outflow"] + r["channels_to_kettles"])
    assert r["max_daily_closure_share"] <= 1e-6
    return taken, before


@pytest.mark.slow
@pytest.mark.parametrize("share", [0.0, 0.5, 1.0])
def test_the_take_is_the_share_and_the_basin_closes(toy, share):
    t, run, _ = toy[share]
    taken, before = check_balance(t, run, share)
    if share == 0.0:
        assert (taken == 0).all()
    else:
        assert taken.sum() == pytest.approx(share * before.sum(), rel=1e-5) and taken.sum() > 0
    if share == 1.0:
        assert (flows(run) == 0).all()  # nothing flows on past a closed depression


@pytest.mark.slow
def test_share_zero_is_the_run_without_kettles(toy):
    t0, run0, h0 = toy[0.0]
    tn, runn, hn = toy[None]
    np.testing.assert_array_equal(flows(run0), flows(runn))
    np.testing.assert_array_equal(t0["recharge:received"], tn["recharge:received"])
    np.testing.assert_array_equal(h0, hn)


@pytest.mark.slow
def test_the_water_goes_where_the_depression_is(toy):
    """More of the channel's water into the ground under the footprint: higher heads there, less at the outlet; the
    channel's water is the same whatever the share (nothing feeds back on the one-way example)."""
    (t0, r0, h0), (t5, r5, h5), (t1, r1, h1) = toy[0.0], toy[0.5], toy[1.0]
    assert (h0 < h5).all() and (h5 < h1).all()
    assert flows(r1).sum() < flows(r5).sum() < flows(r0).sum()
    np.testing.assert_allclose(flows(r5) + t5["kettles:taken"], flows(r0), rtol=1e-6, atol=1e-6)


@pytest.mark.slow
def test_calibrations_share_replaces_the_configs(toy):
    from basinledger.calibration import Parameter
    days = 60
    t, _, _ = run_toy(1.0, "kettles-calibrated", days=days,
                      parameters=[Parameter("kettle_outwash", "kettles", "outwash", 0.5, 0.0, 1.0)])
    np.testing.assert_array_equal(t["kettles:taken"], toy[0.5][0]["kettles:taken"][:days])


@pytest.mark.slow
def test_the_floor_ends_the_loop_through_the_river(swatplus):
    """Two-way, share 0.5: the aquifer gains from the depression and feeds the same channel through the river. With
    its floor the depression stops taking once the water table reaches it, and starts again when it falls. On the
    river's losing days the loss comes from what the take left."""
    need_outflow_take(swatplus)
    t, run, heads = run_toy(0.5, "kettles-floor", example="two_way.toml", floor=FLOOR)
    flooded = t["kettles:flooded"]
    assert 0 < flooded.sum() < DAYS
    today = 0.5 * (1.0 - flooded)  # the day's share: 0.5, or 0 where the depression was at its floor
    taken, _ = check_balance(t, run, today=today)
    assert (taken[flooded == 1] == 0).all() and taken.sum() > 0
    # the water table under the depression stays within a day's rise of its floor (without it, the land surface)
    assert heads.mean() < FLOOR + 0.5
    lost = t["exchange:cha01:applied"] < 0
    assert lost.sum() > 10 and taken[lost].sum() > 0  # days with both a take and a loss after it

"""MODFLOW 6's exchange with HEC-RAS's 2D flow areas (docs/design/ras2d-exchange.md).

The mesh map, the stage and the config's refusals run anywhere. The runs need HEC-RAS's Linux engine ($HECRAS_ENGINE,
default ~/repos/hecras-bmi/work/engines/7.0.1), hecras-bmi 0.12 and HEC's Bald Eagle 2D model with its internal lines
staged by examples/hec/build.py (``ras/bald_eagle_2d``, from hecras-bmi's baldeagle-2d-line); without them they skip.

What they hold: each day's gain is the water added to the link's 2D cells the next day (less single precision's
rounding, owed and carried); the river entries sit at the area-weighted surface of the wet cells over them; the link
closes; a run saved and restarted is the unbroken run, byte for byte; a 2D area with infiltration is refused. A losing
creek's loss leaves through its internal line the next day, within its limit, the rest owed; a loss line off the
link's cells or on the area's outer line is refused.
"""

from __future__ import annotations

import filecmp
import os
import warnings
from pathlib import Path

import numpy as np
import pytest

from basinledger import config as C
from basinledger.coupling import hec_exchange as HX
from conftest import ROOT, RUNS

EX = ROOT / "examples" / "hec"
TOML = EX / "bald_eagle_2d_mf6.toml"
RAS_ENGINE = Path(os.environ.get("HECRAS_ENGINE", Path.home() / "repos/hecras-bmi/work/engines/7.0.1"))
STAGED = C.cache_dir() / "hec" / "ras" / "bald_eagle_2d"
MODELS = Path(os.environ.get("HECRAS_BMI_MODELS", Path.home() / "repos/hecras-bmi/work/models"))


# ---------------------------------------------------------------- the mesh map and the stage

def _ml():
    # two river entries: entry 0 under cells 0 and 1, entry 1 under cells 1 and 2
    return HX.MeshLink("creek", {0: (np.array([0, 1]), np.array([30.0, 10.0])),
                                 1: (np.array([1, 2]), np.array([20.0, 40.0]))})


def test_mesh_cells_sum_the_shared_areas():
    c, a = _ml().cells()
    assert list(c) == [0, 1, 2] and list(a) == [30.0, 30.0, 40.0]


def test_mesh_stage_is_the_wet_cells_weighted_surface():
    surface, depth = np.array([101.0, 102.0, 105.0]), np.array([0.5, 0.2, 0.0])
    st = HX.mesh_stages(np.zeros(2), np.array([100.0, 100.0]), [_ml()], surface, depth)
    assert st[0] == pytest.approx((101.0 * 30 + 102.0 * 10) / 40)
    assert st[1] == 102.0                                      # cell 2 is dry: left out
    st = HX.mesh_stages(np.zeros(2), np.array([100.0, 103.0]), [_ml()], surface, depth)
    assert st[1] == 103.0                                      # never below the entry's bottom
    st = HX.mesh_stages(np.zeros(2), np.array([100.0, 99.0]), [_ml()], surface, np.zeros(3))
    assert list(st) == [100.0, 99.0]                           # all dry: the bottom, so it loses nothing


def test_mesh_water_is_depth_times_area():
    assert HX.mesh_water(_ml(), np.array([0.5, 0.2, -0.1]), np.array([10.0, 20.0, 30.0])) == pytest.approx(9.0)


def _map(tmp_path, rows):
    p = tmp_path / "mesh.csv"
    p.write_text("object,layer,row,col,cell,area_m2\n" + "\n".join(rows) + "\n")
    return p.name


def _node_of(layer, row, col):
    return row * 10 + col


def test_read_mesh(tmp_path):
    lk = HX.Link("creek", "ras:cells:creek", None, "mesh", "mesh.csv")
    ids = ["A/0", "A/1", "A/2"]
    spec = _map(tmp_path, ["creek,0,0,1,A/0,30", "creek,0,0,1,A/1,10", "creek,0,0,2,A/2,40", "other,0,0,3,A/0,5"])
    ml = HX.read_mesh(spec, tmp_path, _node_of, np.array([1, 2, 3]), lk, ids)
    assert sorted(ml.entries) == [0, 1]
    assert list(ml.entries[0][0]) == [0, 1] and list(ml.entries[0][1]) == [30.0, 10.0]
    c, a = HX.mesh_cells(spec, tmp_path, lk, ids)                # the slot's view: cells and areas, no entries
    assert list(c) == [0, 1, 2] and list(a) == [30.0, 10.0, 40.0]
    with pytest.raises(ValueError, match="isn't a 2D cell"):
        HX.read_mesh(_map(tmp_path, ["creek,0,0,1,B/0,30"]), tmp_path, _node_of, np.array([1]), lk, ids)
    with pytest.raises(ValueError, match="above 0"):
        HX.read_mesh(_map(tmp_path, ["creek,0,0,1,A/0,0"]), tmp_path, _node_of, np.array([1]), lk, ids)
    with pytest.raises(ValueError, match="no river entry"):
        HX.read_mesh(_map(tmp_path, ["creek,0,0,5,A/0,1"]), tmp_path, _node_of, np.array([1]), lk, ids)
    with pytest.raises(ValueError, match="has no rows"):
        HX.read_mesh(_map(tmp_path, ["other,0,0,1,A/0,1"]), tmp_path, _node_of, np.array([1]), lk, ids)


def test_mesh_overlay_shares_the_areas(tmp_path):
    shapely = pytest.importorskip("shapely")
    mesh = [shapely.box(0, 0, 50, 100), shapely.box(50, 0, 100, 100), shapely.box(100, 0, 200, 100)]
    n = HX.mesh_overlay({"creek": [((0, 0, 0), shapely.box(25, 0, 125, 100))]}, mesh, ["A/0", "A/1", "A/2"],
                        tmp_path / "m.csv")
    assert n == 3
    lk = HX.Link("creek", "ras:cells:creek", None, "mesh", "m.csv")
    ml = HX.read_mesh("m.csv", tmp_path, lambda la, r, c: 0, np.array([0]), lk, ["A/0", "A/1", "A/2"])
    assert dict(zip(*ml.cells())) == {0: 2500.0, 1: 5000.0, 2: 2500.0}


def test_a_link_with_no_loss():
    lk = {"creek": HX.Link("creek", "ras:cells:creek", None, "mesh", "m.csv")}
    assert HX.requests({"creek": 5.0}, lk) == {"ras:cells:creek": 5.0}
    assert HX.requests({"creek": -5.0}, lk) == {"ras:cells:creek": 0.0}

    class L:
        def today(self, k):
            return {"route:ras:cells:creek:delivered": 4.5}[k]

    assert HX.side(L(), 5.0, lk["creek"]) == (4.5, -0.5)


def test_a_day_that_runs_a_line_dry_is_run_again_with_less():
    """hecras-bmi refuses a day whose internal line ran a cell dry (DryLineError, nothing advanced): the slot halves
    that line's take and runs the day again, then none after DRY_HALVINGS; the cut is the line's, booked as limited."""
    hb = pytest.importorskip("hecras_bmi")
    if not hasattr(hb, "DryLineError"):
        pytest.skip("hecras-bmi older than 0.12")
    from basinledger.coupling import hecras as H

    class Bmi:   # dry while the line takes more than 10 m3 s-1
        def __init__(self):
            self.q, self.runs = 0.0, 0

        def set_value_at_indices(self, name, idx, q):
            self.q = float(q[0])

        def update(self):
            self.runs += 1
            if -self.q > 10.0:
                raise hb.DryLineError("dry", {3: [7]})

    slot = H.RasSlot.__new__(H.RasSlot)
    slot.bmi, slot.lines = Bmi(), {"ras:line": 3}
    slot.bmi.q = -40.0
    take = {"ras:line": (50 * H.DAY, 40 * H.DAY, 60 * H.DAY)}
    cut = slot._update_lines(take)
    assert slot.bmi.runs == 3 and slot.bmi.q == -10.0          # 40, 20, then 10 m3 s-1
    assert take["ras:line"][1] == 10 * H.DAY and cut == {"ras:line": 30 * H.DAY}

    slot.bmi, take = Bmi(), {"ras:line": (1e9, 1e9, 1e9)}
    slot.bmi.q = -1e9 / H.DAY
    cut = slot._update_lines(take)
    assert take["ras:line"][1] == 0.0 and cut["ras:line"] == 1e9   # never fits: none, after DRY_HALVINGS
    assert slot.bmi.runs == H.DRY_HALVINGS + 2


# ---------------------------------------------------------------- the config

def test_config(monkeypatch, tmp_path):
    monkeypatch.setenv("HECRAS_ENGINE", str(tmp_path))
    cfg = C.load(TOML)
    assert cfg.exchange["links"] == {"creek": {"gain": "ras:cells:creek", "loss": "ras:creek_line", "stage": "mesh",
                                               "mesh": "maps/riv_mesh.csv"}}
    assert cfg.hecras["outlets"] == {}
    text = TOML.read_text()
    for old, new, match in [
        ('gain = "ras:cells:creek"', 'gain = "ras:cells:other"', "a 2D link's gain is"),
        ('loss = "ras:creek_line"', 'loss = "ras:cells:x"', "a 2D link's loss is a ras: route"),
        ('loss = "ras:creek_line"', 'loss = "hms:x"', "a 2D link's loss is a ras: route"),
        (', mesh = "maps/riv_mesh.csv"', "", "under HEC-RAS's 2D cells is"),
        ('loss = "ras:creek_line", ', "", None),
        ('loss = "ras:creek_line", ', "LIMIT", "needs the limit on"),
    ]:
        p = EX / "_ras2d_test.toml"
        changed = text.replace(old, "" if new == "LIMIT" else new)
        if new == "LIMIT":   # no loss and no limit
            changed = changed.replace("limit = true", "limit = false")
        p.write_text(changed)
        try:
            if match is None:   # a 2D link without a loss is held to gaining
                assert "loss" not in C.load(p).exchange["links"]["creek"]
            else:
                with pytest.raises(ValueError, match=match):
                    C.load(p)
        finally:
            p.unlink()


# ---------------------------------------------------------------- on the engine

def _need():
    if not (RAS_ENGINE / "RasUnsteady").is_file():
        pytest.skip(f"no HEC-RAS Linux engine at {RAS_ENGINE} (set HECRAS_ENGINE)")
    if not (STAGED / "BaldEagleDamBrk.p06.tmp.hdf").is_file():
        pytest.skip(f"Bald Eagle 2D isn't staged in {STAGED} (examples/hec/build.py)")
    from hecras_bmi import bmi
    if not hasattr(bmi, "DryLineError"):
        pytest.skip("hecras-bmi older than 0.12 (no withdrawals on 2D internal lines)")


def _run(name, days, save=None, restart=None, change=None, inspect=None):
    from basinledger.driver import Basin
    os.environ.setdefault("HECRAS_ENGINE", str(RAS_ENGINE))
    cfg = C.load(TOML)
    cfg.run_folder, cfg.days = RUNS, days
    if change is not None:
        change(cfg)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, restart=restart)
    try:
        b.run()
        b.write_outputs()
        if save is not None:
            b.save(save)
        if inspect is not None:
            inspect(b)
    finally:
        b.finalize()
    return b


def _t(b, k):
    return np.asarray(b.ledger.table()[k], float)


@pytest.fixture(scope="module")
def gaining():
    _need()
    seen = {}

    def inspect(b):
        st = b.mf6.get("STAGE", b.mf6.model, "RIV").astype(float)
        _, area, ws, depth = b.ras.mesh()
        ml = b._mesh_links["creek"]
        seen.update(stage=st, want=HX.mesh_stages(st, b.exchange._rbot, [ml], ws, depth), rbot=b.exchange._rbot.copy(),
                    wet=int((depth[ml.cells()[0]] >= HX.MESH_WET_M).sum()))

    b = _run("ras2d-mf6-gain", 2, inspect=inspect)
    return b, seen


@pytest.mark.slow
def test_gain_is_added_to_the_cells_the_next_day(gaining):
    b, _ = gaining
    x = _t(b, "exchange:creek:to_stream")
    assert np.all(x > 0)
    got = _t(b, "route:ras:cells:creek:delivered")
    assert got[0] == 0
    # single precision rounds each stamp's rain: what HEC-RAS wasn't given is owed and carried
    assert np.allclose(got[1:], x[:-1], rtol=1e-5, atol=0.01)
    assert np.all(_t(b, "route:ras:cells:creek:rounding_excess") == 0)
    assert np.allclose(_t(b, "ras:cells:added"), got)
    r = b.link_report()
    assert abs(r["residual_m3"]) < 1e-6 * r["exchanged_m3"]


@pytest.mark.slow
def test_stage_is_the_wet_cells_surface(gaining):
    _, seen = gaining
    assert np.array_equal(seen["stage"], seen["want"])
    assert seen["wet"] > 0 and np.any(seen["stage"] > seen["rbot"])


@pytest.mark.slow
def test_restart_is_the_unbroken_run(gaining):
    a, _ = gaining
    _run("ras2d-mf6-first", 1, save=RUNS / "ras2d-mf6-state")
    b = _run("ras2d-mf6-restarted", 2, restart=RUNS / "ras2d-mf6-state")
    for f in ("ledger.csv", "series.csv"):
        assert filecmp.cmp(a.folder / "outputs" / f, b.folder / "outputs" / f, shallow=False), f


@pytest.fixture(scope="module")
def losing():
    """The aquifer started at 176 m (its upper layer's bottom is 170.9 m; the creek's water surface over its entries
    about 179 m and up), so the creek loses: through its internal line from day 2."""
    _need()

    def change(cfg):
        cfg.mf6_builder_args = {"head": 176.0}

    return _run("ras2d-mf6-loss", 3, change=change)


@pytest.mark.slow
def test_loss_leaves_through_the_line_the_next_day(losing):
    """Each day's loss is asked of the creek's line the next day, at most its limit (half the creek's inflow to the
    line's cell the day before; nothing on the first day): what HEC-RAS took is booked, what it didn't is owed and
    carried, and the link closes."""
    b = losing
    x = _t(b, "exchange:creek:to_stream")
    assert np.all(x < 0)
    r = "route:ras:creek_line:"
    want, got, lim = _t(b, r + "requested"), _t(b, r + "delivered"), _t(b, r + "limited")
    assert want[0] == 0 and np.allclose(want[1:], -x[:-1])
    assert np.all(got >= 0) and np.any(got[1:] > 0)
    assert np.all(got <= _t(b, r + "allowed") * (1 + 1e-6) + 1e-3)
    assert np.allclose(want, got + lim + _t(b, r + "rounding"), atol=1e-6)
    assert np.all(_t(b, r + "rounding_excess") == 0)
    assert np.allclose(_t(b, "exchange:creek:applied"), -got)
    assert np.allclose(_t(b, "ras:withdrawn"), got)
    rep = b.link_report()
    assert abs(rep["residual_m3"]) < 1e-6 * rep["exchanged_m3"]


@pytest.mark.slow
def test_a_loss_line_off_the_links_cells_is_refused():
    _need()

    def change(cfg):
        cfg.hecras["boundaries"] = {"creek_line": "2D: BaldEagleCr BCLine: Channel Line"}

    with pytest.raises(ValueError, match="aren't the link's"):
        _run("ras2d-mf6-offline", 1, change=change)


@pytest.mark.slow
def test_a_loss_on_an_outer_line_is_refused():
    _need()

    def change(cfg):
        cfg.hecras["boundaries"] = {"creek_line": "2D: BaldEagleCr BCLine: Upstream Inflow"}

    with pytest.raises(ValueError, match="isn't a lateral inflow"):
        _run("ras2d-mf6-outer", 1, change=change)


def test_infiltration_refused():
    _need()
    plan = next((MODELS / "baldeagle-2d-line").glob("*.p06.tmp.hdf"), None)   # as staged: with its infiltration
    if plan is None:
        pytest.skip(f"hecras-bmi's baldeagle-2d-line isn't staged in {MODELS}")

    def change(cfg):
        cfg.hecras["plan"] = str(plan)

    with pytest.raises(ValueError, match="has infiltration"):
        _run("ras2d-mf6-infiltration", 1, change=change)

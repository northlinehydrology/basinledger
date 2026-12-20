"""MODFLOW 6's exchange with HEC-RAS's 2D flow areas (docs/design/ras2d-exchange.md).

The mesh map, the stage and the config's refusals run anywhere. The runs need HEC-RAS's Linux engine ($HECRAS_ENGINE,
default ~/repos/hecras-bmi/work/engines/7.0.1), hecras-bmi 0.11 and HEC's Bald Eagle 2D model staged by
examples/hec/build.py (``ras/bald_eagle_2d``); without them they skip.

What they hold: each day's gain is the water added to the link's 2D cells the next day (less single precision's
rounding, owed and carried); the river entries sit at the area-weighted surface of the wet cells over them; the link
closes; a run saved and restarted is the unbroken run, byte for byte; a 2D area with infiltration is refused.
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


# ---------------------------------------------------------------- the config

def test_config(monkeypatch, tmp_path):
    monkeypatch.setenv("HECRAS_ENGINE", str(tmp_path))
    cfg = C.load(TOML)
    assert cfg.exchange["links"] == {"creek": {"gain": "ras:cells:creek", "stage": "mesh", "mesh": "maps/riv_mesh.csv"}}
    assert cfg.hecras["outlets"] == {}
    text = TOML.read_text()
    for old, new, match in [
        ('gain = "ras:cells:creek"', 'gain = "ras:cells:other"', "a 2D link's gain is"),
        ('stage = "mesh",', 'loss = "ras:x", stage = "mesh",', "loss isn't built yet"),
        (', mesh = "maps/riv_mesh.csv"', "", "loss isn't built yet"),
        ("limit = true", "limit = false", "needs the limit on"),
    ]:
        p = EX / "_ras2d_test.toml"
        p.write_text(text.replace(old, new))
        try:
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
    if getattr(bmi, "INPUT_ADDED", None) != "cell_water__added_volume_flow_rate":
        pytest.skip("hecras-bmi older than 0.11 (no added water on 2D cells)")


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


def test_infiltration_refused():
    _need()
    plan = next((MODELS / "baldeagle-2d-rain").glob("*.p06.tmp.hdf"), None)
    if plan is None:
        pytest.skip(f"hecras-bmi's baldeagle-2d-rain isn't staged in {MODELS}")

    def change(cfg):
        cfg.hecras["plan"] = str(plan)

    with pytest.raises(ValueError, match="has infiltration"):
        _run("ras2d-mf6-infiltration", 1, change=change)

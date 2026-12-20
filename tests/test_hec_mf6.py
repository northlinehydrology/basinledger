"""MODFLOW 6 beside HEC-HMS and HEC-RAS (docs/design/mf6-beside-hec.md).

The config's refusals and the links' books on stand-ins run anywhere. The runs need HEC-HMS ($HECHMS_HOME, default
/Applications/HEC-HMS-4.14.app) and HEC's Tifton sample staged by examples/hec/build.py (``tifton_gw``); without them
they skip.

What they hold: HEC-HMS's recharge is what MODFLOW 6's recharge package takes, every day (the run stops otherwise);
a well pumps and a drain field returns to the ground beside HEC-HMS; layer 2's pass-through is booked, and checked once
hechms-bmi reports the layer's outflow; a run saved and restarted is the unbroken run, byte for byte.
"""

from __future__ import annotations

import filecmp
import json
import os
import shutil
import warnings
from pathlib import Path

import numpy as np
import pytest

from basinledger import config as C
from conftest import ROOT, RUNS

EX = ROOT / "examples" / "hec"
HMS_HOME = Path(os.environ.get("HECHMS_HOME", "/Applications/HEC-HMS-4.14.app"))
STAGED = C.cache_dir() / "hec"


def _write(tmp_path: Path, text: str) -> Path:
    shutil.copy(EX / "user.toml", tmp_path / "user.toml")
    (tmp_path / "weather").mkdir(exist_ok=True)
    shutil.copy(EX / "weather" / "tifton.csv", tmp_path / "weather" / "tifton.csv")
    p = tmp_path / "basin.toml"
    p.write_text(text)
    return p


BASE = """name = "hec-mf6-test"
[run]
folder = "runs"
start = 1998-09-03
days = 3

[forcing]
tifton = "weather/tifton.csv"

[hechms]
project = "hms/tifton.hms"
run = "1970 simulation"
hms = "/nowhere/HEC-HMS"
rain = {"Gage 38" = "forcing:tifton"}
outlets = {"Station I" = "outfall:creek"}
recharge = "modflow6"

[modflow6]
workspace = "mf6"

[recharge]
package = "rch"
map = "all:74006"
"""


# ---------- the config, anywhere ----------
def test_config_takes_modflow6_beside_hms(tmp_path):
    cfg = C.load(_write(tmp_path, BASE))
    assert cfg.hechms["recharge"] == "modflow6" and cfg.has_modflow6
    assert cfg.hechms["layer2_tolerance"] == C.LAYER2_TOLERANCE == 0.01
    assert cfg.recharge_map == "all:74006" and cfg.recharge_package == "rch"


def test_config_takes_the_delay(tmp_path):
    cfg = C.load(_write(tmp_path, BASE + "[recharge.delay]\ntau_days = 5\n"))
    assert cfg.recharge_delay == {"tau_days": 5.0}


@pytest.mark.parametrize("change, match", [
    (('[modflow6]\nworkspace = "mf6"\n', ""), "the run has no \\[modflow6\\]"),
    (('map = "all:74006"\n', ""), "needs \\[recharge\\] map"),
    (('map = "all:74006"\n', 'map = "all:74006"\nsource = "hru"\n'), "aren't built beside HEC-HMS"),
    (('recharge = "modflow6"\n', 'recharge = "modflow6"\nlayer2_tolerance = -1\n'), "0 or more"),
    (('[modflow6]\nworkspace = "mf6"\n', '[modflow6]\nworkspace = "mf6"\nsteps = "own"\n'), "steps it daily"),
])
def test_config_refusals(tmp_path, change, match):
    with pytest.raises(ValueError, match=match):
        C.load(_write(tmp_path, BASE.replace(*change)))


@pytest.mark.parametrize("change, match", [
    (('recharge = "modflow6"\n', 'recharge = "offsite:deep"\nlayer2_tolerance = 0.1\n'),
     "goes with recharge = \"modflow6\""),
    (('recharge = "modflow6"\n', 'recharge = "hms:In"\n'), "goes to MODFLOW 6"),
])
def test_config_refusals_of_other_recharge(tmp_path, change, match):
    with pytest.raises(ValueError, match=match):
        C.load(_write(tmp_path, BASE.split("[recharge]")[0].replace(*change)))


def test_recharge_without_hms_recharge_is_still_the_sites(tmp_path):
    text = BASE.replace('recharge = "modflow6"\n', 'recharge = "offsite:deep"\n')
    with pytest.raises(ValueError, match="map a surface model's recharge"):
        C.load(_write(tmp_path, text))


# ---------- the recharge link, on stand-ins ----------
class _Bmi:
    def __init__(self, values: dict[str, np.ndarray]):
        self.values = values

    def get_output_var_names(self):
        return list(self.values)

    def get_value_ptr(self, name):
        return self.values[name]


class _Hms:
    def __init__(self, depth, area, names=("A", "B"), more=None):
        from basinledger.coupling.hechms import RECHARGE
        self.subbasins = list(names)
        self.area = np.asarray(area, float)
        self.bmi = _Bmi({RECHARGE: np.asarray(depth, float), **(more or {})})


class _Mf6:
    def __init__(self, n=4, area=100.0):
        self.cell_area = np.full(n, area)
        self.set = None

    def package_nodes(self, package):
        return np.arange(len(self.cell_area))

    def aux_multiplier(self, package):
        return None

    def set_recharge(self, package, rate):
        self.set = np.asarray(rate, float).copy()


def test_hms_recharge_places_hms_volume_exactly():
    """Two subbasins of 150 and 250 m2 over four cells of 100 m2, the map's areas a little off HEC-HMS's: scaled to
    the subbasins' areas, the cells take each subbasin's depth times its own area, to rounding."""
    from basinledger.coupling.recharge import HmsRecharge
    from basinledger.mapping import AreaMap
    hms = _Hms([0.002, np.nan], [150.0, 250.0])   # NaN: HEC-HMS wrote none, which is none
    m = AreaMap(["A", "B"], np.array([0, 0, 1, 1]), np.array([0, 1, 2, 3]), np.array([80.0, 70.0, 100.0, 99.0]))
    mf = _Mf6()
    link = HmsRecharge(hms, mf, m.conserving(hms.area))
    sent = link.transfer()
    assert sent == pytest.approx(0.002 * 150.0, rel=1e-15) and link.made == pytest.approx(sent, rel=1e-15)
    assert float(np.sum(mf.set * mf.cell_area)) == pytest.approx(sent, rel=1e-15)
    assert mf.set[2] == mf.set[3] == 0.0
    hms.bmi.values[next(iter(hms.bmi.values))] = np.array([0.0, 0.004])
    extra = np.array([0.0, 0.0, 5.0, 0.0])   # m3 a cell from elsewhere, not in what was sent
    sent = link.transfer(extra)
    assert sent == pytest.approx(1.0, rel=1e-15)
    assert float(np.sum(mf.set * mf.cell_area)) == pytest.approx(6.0, rel=1e-15)


def test_hms_recharge_refuses_another_map():
    from basinledger.coupling.recharge import HmsRecharge
    from basinledger.mapping import AreaMap
    m = AreaMap(["A", "C"], np.array([0, 1]), np.array([0, 1]), np.array([100.0, 100.0]))
    with pytest.raises(ValueError, match="differ from HEC-HMS's subbasins"):
        HmsRecharge(_Hms([0.0, 0.0], [100.0, 100.0]), _Mf6(), m)


class _Table:
    def __init__(self, t):
        self.t = t

    def table(self):
        return self.t


def _slot(reports: bool, tol: float = 0.01):
    from basinledger.coupling.hechms import HmsSlot
    s = object.__new__(HmsSlot)
    s.cfg = {"recharge": "modflow6", "layer2_tolerance": tol}
    s._layer2 = reports
    return s


def test_layer2_held_to_its_share_of_the_recharge():
    rch = np.array([1000.0, 2000.0, 1000.0])
    ok = _Table({"hms:gw2:outflow": np.array([10.0, 20.0, 9.0]), "hms:recharge": rch})
    assert _slot(True).check_run(ok) is None
    over = _Table({"hms:gw2:outflow": np.array([10.0, 20.0, 12.0]), "hms:recharge": rch})
    assert "counts twice" in _slot(True).check_run(over)
    assert _slot(True, tol=0.02).check_run(over) is None


def test_layer2_unchecked_until_hechms_bmi_reports_it():
    """Before hechms-bmi reports OUTFLOW-GW-2 the account is NaN and no check is made (the run warns at its start)."""
    nan = _Table({"hms:gw2:outflow": np.full(3, np.nan), "hms:recharge": np.ones(3)})
    s = _slot(False)
    assert not s.layer2_checked and s.check_run(nan) is None


# ---------- the runs (HEC-HMS) ----------
def _need_gw():
    pytest.importorskip("hechms_bmi")
    if not HMS_HOME.exists():
        pytest.skip(f"no HEC-HMS at {HMS_HOME} (set HECHMS_HOME)")
    if not (STAGED / "tifton_gw" / "tifton.hms").exists():
        pytest.skip(f"HEC's samples aren't staged in {STAGED}: uv run python examples/hec/build.py")


def _run(name: str, days: int, path: Path = EX / "hms_mf6.toml", save: Path | None = None,
         restart: Path | None = None, change=None):
    from basinledger.driver import Basin
    os.environ.setdefault("HECHMS_HOME", str(HMS_HOME))
    cfg = C.load(path)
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
    finally:
        b.finalize()
    return b


@pytest.fixture(scope="module")
def hms_mf6():
    _need_gw()
    return _run("hec-hms-mf6", 3)


def _t(b, k):
    return np.asarray(b.ledger.table()[k], float)


@pytest.mark.slow
def test_hms_recharge_is_what_modflow6_takes(hms_mf6):
    """Each day HEC-HMS's recharge (layer 2's percolation times the subbasin's area) is what the map sends and what
    MODFLOW 6's recharge package takes in; the example's layer 1 starts half full, so there is some."""
    b = hms_mf6
    rch = _t(b, "hms:recharge")
    assert np.all(rch > 0)
    assert np.allclose(_t(b, "recharge:made"), rch, rtol=1e-12, atol=0)
    assert np.allclose(_t(b, "recharge:sent"), rch, rtol=1e-12, atol=0)
    assert np.allclose(_t(b, "recharge:received"), rch, rtol=1e-9, atol=1e-6)
    assert np.all(np.abs(_t(b, "groundwater:closure_share")) < 1e-6)


@pytest.mark.slow
def test_wells_and_ground_beside_hms(hms_mf6):
    """The town's well pumps what it asks from the aquifer and its drain field returns to it, beside HEC-HMS's
    routes (the plant on the diversion and the source)."""
    b = hms_mf6
    asked, pumped = _t(b, "route:well:town1:requested"), _t(b, "route:well:town1:delivered")
    assert np.all(asked > 0) and np.allclose(pumped, asked, rtol=1e-9)
    assert np.all(_t(b, "route:ground:septic:delivered") > 0)
    assert np.allclose(_t(b, "route:ground:septic:delivered"), _t(b, "route:ground:septic:requested"), rtol=1e-9)
    assert np.all(_t(b, "route:hms:Dv:delivered") > 0)


@pytest.mark.slow
def test_layer2_booked(hms_mf6):
    """Layer 2's outflow is booked each day (hechms-bmi 0.4.0's OUTFLOW-GW-2) and the example's pass-through holds it
    well under 1% of the recharge (about 3e-5 of it on Tifton)."""
    b = hms_mf6
    out = _t(b, "hms:gw2:outflow")
    assert len(out) == b.days and b.hms.layer2_checked
    assert np.all(out >= 0) and out.sum() > 0               # a linear reservoir never quite empties
    assert out.sum() <= 1e-3 * _t(b, "hms:recharge").sum()


@pytest.mark.slow
def test_hms_mf6_restart_is_the_unbroken_run():
    """Three days unbroken against one, saved, and two more from the saved state, with HEC-HMS and MODFLOW 6: the
    ledger, the series and the summary, byte for byte."""
    _need_gw()
    a = _run("restart-hms-mf6-unbroken", 3)
    _run("restart-hms-mf6-first", 1, save=RUNS / "restart-hms-mf6-state")
    b = _run("restart-hms-mf6-restarted", 3, restart=RUNS / "restart-hms-mf6-state")
    files = sorted(p.name for p in (a.folder / "outputs").glob("*"))
    assert {"ledger.csv", "series.csv", "summary.json"} <= set(files)
    for f in files:
        x, y = a.folder / "outputs" / f, b.folder / "outputs" / f
        if f == "summary.json":
            assert json.loads(x.read_text()) == json.loads(y.read_text())
        else:
            assert filecmp.cmp(x, y, shallow=False), f


@pytest.mark.slow
def test_hms_mf6_restart_with_the_delay():
    """The same with [recharge.delay]: the store is carried over the pause, and recharge:sent = released + change."""
    _need_gw()

    def delay(cfg):
        cfg.recharge_delay = {"tau_days": 3.0}

    a = _run("restart-hms-mf6-delay-unbroken", 3, change=delay)
    _run("restart-hms-mf6-delay-first", 1, save=RUNS / "restart-hms-mf6-delay-state", change=delay)
    b = _run("restart-hms-mf6-delay-restarted", 3, restart=RUNS / "restart-hms-mf6-delay-state", change=delay)
    sent, rel = _t(a, "recharge:sent"), _t(a, "recharge:delay:released")
    assert np.all(rel < sent)   # the store holds some back
    assert filecmp.cmp(a.folder / "outputs" / "ledger.csv", b.folder / "outputs" / "ledger.csv", shallow=False)

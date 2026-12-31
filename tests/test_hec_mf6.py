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
RAS_ENGINE = Path(os.environ.get("HECRAS_ENGINE", Path.home() / "repos/hecras-bmi/work/engines/7.0.1"))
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
         restart: Path | None = None, change=None, inspect=None, **how):
    """Run ``path`` for ``days``; ``inspect(b)`` looks at the models before they're finalized."""
    from basinledger.driver import Basin
    os.environ.setdefault("HECHMS_HOME", str(HMS_HOME))
    os.environ.setdefault("HECRAS_ENGINE", str(RAS_ENGINE))
    cfg = C.load(path)
    cfg.run_folder, cfg.days = RUNS, days
    if change is not None:
        change(cfg)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, restart=restart, **how)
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


def _basin(tmp_path: Path, **numbers):
    """A copy of the example's HEC-HMS project with numbers of its subbasin changed, as a config change."""
    from hechms_bmi.project import Project, edit_file
    shutil.copytree(STAGED / "tifton_gw", tmp_path / "prj")
    prj = Project.find(tmp_path / "prj")
    edit_file(prj.basin_file("1970 simulation"), "Subbasin", "74006",
              {k.replace("_", " "): str(v) for k, v in numbers.items()})

    def change(cfg):
        cfg.hechms["project"] = str(prj.hms)
    return change


@pytest.mark.slow
def test_hms_mf6_warm_start_with_other_parameters(tmp_path):
    """restart_parameters = "own" beside MODFLOW 6. With the saving run's own basin it is the plain restart, byte for
    byte. With a soil too small for the water saved in it, the soil is cut to its capacity, the cut is reported and is
    in no day's books, and none of it leaves as runoff; a plain restart is refused."""
    _need_gw()
    state = RUNS / "warm-hms-mf6-state"
    _run("warm-hms-mf6-first", 1, save=state)
    a = _run("warm-hms-mf6-restarted", 3, restart=state)
    b = _run("warm-hms-mf6-same", 3, restart=state, restart_parameters="own")
    for f in ("ledger.csv", "series.csv"):
        assert filecmp.cmp(a.folder / "outputs" / f, b.folder / "outputs" / f, shallow=False), f
    same = json.loads((b.folder / "hechms" / "warm_start.json").read_text())
    assert same == {"parameters": [], "removed": [], "removed_m3": 0.0}

    small = _basin(tmp_path, Soil_Storage_Capacity=5.0, Soil_Tension_Capacity=4.5)
    with pytest.raises(ValueError, match="basin file differs"):
        _run("warm-hms-mf6-refused", 3, restart=state, change=small)
    c = _run("warm-hms-mf6-small", 3, restart=state, change=small, restart_parameters="own")
    got = json.loads((c.folder / "hechms" / "warm_start.json").read_text())
    assert {x["property"] for x in got["parameters"]} == {"Soil Storage Capacity", "Soil Tension Capacity"}
    (cut,) = got["removed"]
    area = 19.27 * 1609.344 ** 2
    assert cut["here_mm"] == pytest.approx(127.0) and cut["removed_mm"] > 25
    assert got["removed_m3"] == pytest.approx(cut["removed_mm"] / 1000 * area, rel=1e-4)
    # the cut isn't the first day's loss: the stores drain that day about as they do in the plain restart
    assert abs(_t(c, "hms:stores_change")[1] - _t(a, "hms:stores_change")[1]) < 0.05 * got["removed_m3"]
    assert abs(_t(c, "hms:outlet:Station I")[1] - _t(a, "hms:outlet:Station I")[1]) < 0.05 * got["removed_m3"]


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


# ---------- the stream exchange to HEC's routes: config, anywhere ----------
LINKS = """
[exchange]
package = "riv"
map = "maps/riv_links.csv"
links = {"74006" = {gain = "hms:Gw in", loss = "hms:Gw out"}}
"""


def test_config_takes_links(tmp_path):
    cfg = C.load(_write(tmp_path, BASE + LINKS))
    assert cfg.exchange["links"] == {"74006": {"gain": "hms:Gw in", "loss": "hms:Gw out"}}


@pytest.mark.parametrize("change, match", [
    (('gain = "hms:Gw in"', 'gain = "ras:x"'), "both hms:, both ras: or both hspf:"),
    (('gain = "hms:Gw in"', 'gain = "well:x"'), "an hms:, ras: or hspf: route"),
    (('loss = "hms:Gw out"}', 'loss = "hms:Gw out", stage = "ras"}'), "stage is"),
    (('loss = "hms:Gw out"', 'loss = "hms:Gw in"'), "each link's routes are its own"),
    (('map = "maps/riv_links.csv"\n', 'map = "maps/riv_links.csv"\ndrains = {package = "drn", map = "x.csv"}\n'),
     "aren't built beside HEC"),
    (('package = "riv"\nmap = "maps/riv_links.csv"\n', 'package = "riv"\n'), "need map"),
])
def test_links_refusals(tmp_path, change, match):
    with pytest.raises(ValueError, match=match):
        C.load(_write(tmp_path, BASE + LINKS.replace(*change)))


def test_links_need_the_hec_model_named(tmp_path):
    with pytest.raises(ValueError, match="the run has no \\[hecras\\]"):
        C.load(_write(tmp_path, BASE + LINKS.replace('"hms:Gw in"', '"ras:a"').replace('"hms:Gw out"', '"ras:b"')))


def test_links_routes_are_their_own(tmp_path):
    user = '\n[[users]]\nname = "u"\ncomponent = "basinledger.testing:SyntheticUser"\nconfig = "user.toml"\n' \
           'withdrawal = "hms:Gw out"\nreturn = "outfall:x"\n'
    with pytest.raises(ValueError, match="also used by a user"):
        C.load(_write(tmp_path, BASE + LINKS + user))


def test_links_need_hec(tmp_path):
    text = BASE.split("[hechms]")[0] + '[swatplus]\nproject = "x"\n[modflow6]\nworkspace = "mf6"\n' + LINKS
    with pytest.raises(ValueError, match="this run has none"):
        C.load(_write(tmp_path, text))


# ---------- the stream exchange on stand-ins ----------
class _Day:
    def __init__(self, today):
        self.t = today

    def today(self, k, default=0.0):
        return self.t.get(k, default)


def test_requests_put_a_gain_on_the_source_and_a_loss_on_the_diversion():
    from basinledger.coupling import hec_exchange as HX
    links = {"a": HX.Link("a", "hms:In a", "hms:Out a"), "b": HX.Link("b", "ras:in", "ras:out")}
    assert HX.requests({"a": 120.0, "b": -40.0}, links) == {"hms:In a": 120.0, "hms:Out a": 0.0, "ras:in": 0.0,
                                                           "ras:out": 40.0}


def test_side_carries_what_hec_didnt_take():
    """A loss the diversion couldn't take is owed (positive, carried into the next due); a gain HEC-RAS took less of
    (its rounding) is carried the other sign; due = applied + shortfall either way."""
    from basinledger.coupling import hec_exchange as HX
    lk = HX.Link("a", "ras:in", "ras:out")
    applied, carry = HX.side(_Day({"route:ras:out:delivered": 600.0}), -1000.0, lk)
    assert (applied, carry) == (-600.0, 400.0)
    applied, carry = HX.side(_Day({"route:ras:in:delivered": 499.9}), 500.0, lk)
    assert applied == 499.9 and carry == pytest.approx(-0.1) and applied - carry == pytest.approx(500.0)


def test_hms_link_problems():
    from basinledger.coupling import hec_exchange as HX
    from basinledger.coupling.hechms import Element
    el = {"S": Element("Subbasin", "S", "D"), "D": Element("Diversion", "D", "J", gage="g1"),
          "G": Element("Source", "G", "J", gage="g2"), "Up": Element("Source", "Up", "D", gage="g3"),
          "J": Element("Junction", "J", None)}
    for e in el.values():
        if e.downstream:
            el[e.downstream].upstream.append(e.name)
    ok = {"a": HX.Link("a", "hms:G", "hms:D")}
    assert HX.hms_problems(ok, el) == []
    assert "drains through its diversion" in HX.hms_problems({"a": HX.Link("a", "hms:Up", "hms:D")}, el)[0]
    assert "through a source" in HX.hms_problems({"a": HX.Link("a", "hms:D", "hms:D")}, el)[0]


def test_ras_places_and_stages():
    from basinledger.coupling import hec_exchange as HX
    assert HX.lateral_place("River: Fall River  Reach: Lower Reach  RS: 9.3 to 8.1") == ("Fall River/Lower Reach",
                                                                                          9.3, 8.1)
    assert HX.ras_gain_above("River: F  Reach: L  RS: 9.3", "F/L/9.0")
    assert not HX.ras_gain_above("River: F  Reach: L  RS: 8.5", "F/L/9.0")
    assert not HX.ras_gain_above("River: F  Reach: U  RS: 12", "F/L/9.0")   # another reach [A]
    st = HX.ras_stages(np.array([5.0, 5.0, 5.0]), np.array([1.0, 4.0, 1.0]), {0: "x", 1: "y"},
                       {"x": 3.5, "y": 2.0}.__getitem__)
    assert st.tolist() == [3.5, 4.0, 5.0]   # RAS's water surface, never below the bottom; entries not RAS's kept


def test_ras_sections_from_the_map(tmp_path):
    from basinledger.coupling import hec_exchange as HX
    (tmp_path / "m.csv").write_text("object,node,section\nh,0,\nr,1,F/L/9.0\nr,2,F/L/8.0\n")
    links = {"h": HX.Link("h", "hms:a", "hms:b"), "r": HX.Link("r", "ras:a", "ras:b", "ras")}
    secs = HX.read_sections("m.csv", tmp_path, None, np.array([0, 1, 2]), links)
    assert secs == {1: "F/L/9.0", 2: "F/L/8.0"}
    (tmp_path / "m.csv").write_text("object,node,section\nr,1,\n")
    with pytest.raises(ValueError, match="names a section"):
        HX.read_sections("m.csv", tmp_path, None, np.array([0, 1, 2]), links)


# ---------- the stream exchange, run (HEC-HMS) ----------
@pytest.mark.slow
def test_gain_reaches_hms_the_next_day(hms_mf6):
    """The example's creek gains (the water table starts above it): each day's gain is the next day's source inflow,
    whole, and HEC-HMS's outlet carries it; MODFLOW 6's exchange = what HEC-HMS applied + in transit."""
    b = hms_mf6
    x = _t(b, "exchange:74006:to_stream")
    assert np.all(x > 0)
    assert np.allclose(_t(b, "route:hms:Gw in:delivered")[1:], x[:-1], rtol=1e-12, atol=0)
    assert np.all(_t(b, "route:hms:Gw out:delivered") == 0)
    r = b.link_report()
    assert abs(r["residual_m3"]) < 1e-6 * r["exchanged_m3"] and np.isclose(r["in_transit_m3"], x[-1], rtol=1e-12, atol=0)


def _losing(limit: bool):
    def change(cfg):
        cfg.mf6_builder_args = {"strt": 94.5, "bed": 30.0}   # the water table below the creek, its bed leaky
        cfg.exchange = dict(cfg.exchange, limit=limit)
    return change


@pytest.mark.slow
def test_loss_held_to_the_diversions_water():
    """A losing creek with the limit: on the first days its stage is lowered until it loses no more than the
    subbasin's flow into the diversion that day, and the diversion gives it all the next day."""
    _need_gw()
    b = _run("hec-hms-mf6-losing", 3, change=_losing(True))
    x = _t(b, "exchange:74006:to_stream")
    assert np.all(x < 0) and _t(b, "exchange:74006:stage_lowered_m")[0] > 0
    assert np.allclose(_t(b, "exchange:74006:owed"), 0, atol=1e-6)   # HEC-HMS's inflow less outflow: rounding
    assert np.allclose(_t(b, "route:hms:Gw out:delivered")[1:], -x[:-1], rtol=1e-12, atol=1e-6)


@pytest.mark.slow
def test_loss_owed_when_hms_cant_give_it():
    """Without the limit the creek loses more than the diversion's inflow: what it couldn't take is owed and carried
    into the next due (due = applied + shortfall; tomorrow's due = today's exchange + what is owed), and the link
    still closes over the run."""
    _need_gw()
    b = _run("hec-hms-mf6-owed", 4, change=_losing(False))
    due, applied, owed = (_t(b, f"exchange:74006:{k}") for k in ("due", "applied", "owed"))
    x = _t(b, "exchange:74006:to_stream")
    assert owed.max() > 0
    assert np.allclose(due, applied - owed, rtol=1e-12, atol=1e-6)
    assert np.allclose(due[1:], x[:-1] - owed[:-1], rtol=1e-12, atol=1e-6)   # a loss is negative, owed positive
    r = b.link_report()
    assert abs(r["residual_m3"]) < 1.0


@pytest.mark.slow
def test_hms_mf6_restart_carries_what_is_owed():
    """Saved on a day the link owes water, restarted: the unbroken run, byte for byte."""
    _need_gw()
    a = _run("restart-hms-mf6-owed-unbroken", 3, change=_losing(False))
    _run("restart-hms-mf6-owed-first", 2, save=RUNS / "restart-hms-mf6-owed-state", change=_losing(False))
    b = _run("restart-hms-mf6-owed-restarted", 3, restart=RUNS / "restart-hms-mf6-owed-state", change=_losing(False))
    assert _t(a, "exchange:74006:owed")[1] > 0
    for f in ("ledger.csv", "series.csv"):
        assert filecmp.cmp(a.folder / "outputs" / f, b.folder / "outputs" / f, shallow=False), f


# ---------- MODFLOW 6 under HEC-RAS: the Saline River's reach over the synthetic aquifer (saline_mf6.toml) ----------
SALINE_MF6 = EX / "saline_mf6.toml"


def _need_ras():
    pytest.importorskip("hecras_bmi")
    if not RAS_ENGINE.exists():
        pytest.skip(f"no HEC-RAS Linux engine at {RAS_ENGINE} (set HECRAS_ENGINE)")
    if shutil.which("docker") is None:
        pytest.skip("HEC-RAS's Linux engine runs through Docker here, and there is no docker")
    if not (STAGED / "saline" / "p01" / "Saline.p01.tmp.hdf").exists():
        pytest.skip(f"the Saline plan isn't staged in {STAGED}: uv run python examples/hec/saline/build.py")


def _ras_losing(cfg):
    cfg.mf6_builder_args = dict(cfg.mf6_builder_args, strt=94.5, bed=30.0)   # below the river, its bed leaky


def test_saline_mf6_config(monkeypatch, tmp_path):
    monkeypatch.setenv("HECRAS_ENGINE", str(tmp_path))   # any folder: the config only checks one is given
    cfg = C.load(SALINE_MF6)
    assert cfg.exchange["links"] == {"saline": {"gain": "ras:gain", "loss": "ras:loss", "stage": "ras"}}


@pytest.mark.slow
def test_ras_gain_reaches_the_lateral_the_next_day():
    """A gaining river: each day's gain is the next day's flow in HEC-RAS's gain lateral (less the lateral's rounding,
    booked), the loss lateral takes nothing, and the links close. The river entries sit at HEC-RAS's water surface at
    their sections at the day's end (decision 7), never below their bottoms."""
    _need_ras()
    seen = {}

    def inspect(b):
        st = b.mf6.get("STAGE", b.mf6.model, "RIV").astype(float)
        seen["stage"] = np.array([st[i] for i in b._ras_sections])
        seen["ras"] = np.array([max(b.ras.stage(sec), b.exchange._rbot[i]) for i, sec in b._ras_sections.items()])

    b = _run("saline-mf6-gain", 3, path=SALINE_MF6, inspect=inspect)
    x = _t(b, "exchange:saline:to_stream")
    assert np.all(x > 0)
    # HEC-RAS's lateral rounds the flow it's given (to about 1e-3 m3 a day): what it leaves is owed and carried
    assert np.allclose(_t(b, "route:ras:gain:delivered")[1:], x[:-1], rtol=0, atol=0.01)
    assert np.all(_t(b, "route:ras:loss:delivered") == 0)
    assert np.allclose(_t(b, "exchange:saline:owed"), 0, atol=0.01)
    assert np.array_equal(seen["stage"], seen["ras"])
    assert np.ptp(seen["stage"]) > 0.5                         # the reach's own surface, falling downstream
    r = b.link_report()
    assert abs(r["residual_m3"]) < 1e-6 * r["exchanged_m3"]


@pytest.mark.slow
def test_ras_loss_held_to_the_withdrawal_cap():
    """A losing river with the limit: MODFLOW 6's stages are lowered until the loss is about HEC-RAS's cap for the
    next day (half of today's flow above the loss lateral [A]); the loss lateral takes it the next day, up to that cap,
    and what the cap leaves is owed and taken the day after (decision 5's carried water)."""
    _need_ras()
    b = _run("saline-mf6-loss", 4, path=SALINE_MF6, change=_ras_losing)
    x, due = _t(b, "exchange:saline:to_stream"), _t(b, "exchange:saline:due")
    owed, cap = _t(b, "exchange:saline:owed"), _t(b, "route:ras:loss:allowed")
    took = _t(b, "route:ras:loss:delivered")
    assert np.all(x < 0) and np.all(_t(b, "exchange:saline:stage_lowered_m") > 0)
    assert due[0] == 0 and np.allclose(due[1:], x[:-1] - owed[:-1], rtol=1e-12, atol=1e-6)
    assert np.all(took[1:] <= cap[1:] + 0.01)                  # HEC-RAS never takes past its cap
    # the limit works at each outer iteration's heads, and the day's last heads move it a little: within 10% here
    assert np.all(-x[:-1] <= 1.1 * cap[1:])
    assert np.allclose(took, -_t(b, "exchange:saline:applied"), atol=0.01)
    r = b.link_report()
    assert abs(r["residual_m3"]) < 1e-6 * r["exchanged_m3"] and r["owed_m3"] < 0.01 * r["exchanged_m3"]


@pytest.mark.slow
def test_ras_mf6_restart_is_the_unbroken_run():
    """Saved after the first day of a losing river (water owed), restarted: the unbroken run, byte for byte."""
    _need_ras()
    a = _run("restart-saline-mf6-unbroken", 3, path=SALINE_MF6, change=_ras_losing)
    _run("restart-saline-mf6-first", 1, path=SALINE_MF6, save=RUNS / "restart-saline-mf6-state", change=_ras_losing)
    b = _run("restart-saline-mf6-restarted", 3, path=SALINE_MF6, restart=RUNS / "restart-saline-mf6-state",
             change=_ras_losing)
    assert _t(a, "exchange:saline:due")[1] < 0
    for f in ("ledger.csv", "series.csv"):
        assert filecmp.cmp(a.folder / "outputs" / f, b.folder / "outputs" / f, shallow=False), f

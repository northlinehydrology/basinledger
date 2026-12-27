"""MODFLOW 6 beside HSPF (docs/design/hspf-slot.md, links 1 and 2; coupling/hspf.py, coupling/recharge.py).

The config's refusals and the routes' names run anywhere. The UCI's reading and the runs need hspf-bmi's HSPF build
(as tests/test_hspf.py does) and stage TEST10 and TEST10GW with examples/hspf/build.py's own code; without the build
they skip. The runs need MODFLOW 6 too (the aquifer is examples/hspf/aquifer.py's).

What they hold: each day HSPF's IGWI (with DEEPFR 1, all of the pervious segment's inflow to groundwater) is what
MODFLOW 6's recharge package takes in; the creek's gain reaches reach 5 the next day through its inflow entry and
HSPF adds it to the reach's inflow (the links' pair, checked every day, includes the routes); a loss goes out through
reach 5's demand exit, at most what the reach could give, and what it couldn't is owed into the next day; what leaves
through the outlet is the reach's outflow less its demand exit's.
"""

from __future__ import annotations

import importlib.util
import os
import warnings
from pathlib import Path

import numpy as np
import pytest

from basinledger import config as C
from basinledger.coupling import hspf as H
from conftest import ROOT, RUNS
from test_hspf import _build

EX = ROOT / "examples" / "hspf"

BASE = """name = "hspf-mf6-test"
[run]
folder = "runs"
start = 1976-01-01
days = 3

[hspf]
uci = "model/TEST10GW.UCI"
outlets = {5 = "outfall:creek"}
recharge = "modflow6"

[modflow6]
workspace = "mf6"

[recharge]
package = "rch"
map = "all:1"

[exchange]
package = "riv"
map = "all:5"
links = {"5" = {gain = "hspf:5", loss = "hspf:5:2"}}
"""


def _write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "basin.toml"
    p.write_text(text)
    return p


# ---------- the config, anywhere ----------
def test_config_takes_modflow6_beside_hspf(tmp_path):
    cfg = C.load(_write(tmp_path, BASE))
    assert cfg.hspf["recharge"] == "modflow6" and cfg.hspf["deep"] is None and cfg.has_modflow6
    assert cfg.recharge_map == "all:1" and cfg.exchange["links"]["5"] == {"gain": "hspf:5", "loss": "hspf:5:2"}


def test_the_example_loads():
    cfg = C.load(EX / "hspf_mf6.toml")
    assert cfg.hspf["recharge"] == "modflow6" and cfg.mf6_builder == "aquifer:build"


@pytest.mark.parametrize("change, match", [
    (('recharge = "modflow6"', 'recharge = "modflow6"\ndeep = "offsite:deep"'), "recharge.*or to a route.*not both"),
    (('map = "all:1"\n', ""), r"needs \[recharge\] map"),
    (('gain = "hspf:5"', 'gain = "hms:5"'), "both hms:, both ras: or both hspf:"),
    (('loss = "hspf:5:2"}', 'loss = "hspf:5:2", stage = "hspf"}'), "needs bed_thickness"),
    (('loss = "hspf:5:2"}', 'loss = "hspf:5:2", stage = "ras"}'), 'on HSPF\'s reach "hspf"'),
    (('loss = "hspf:5:2"}', 'loss = "hspf:5:2", bed_thickness = 1.0}'), 'bed_thickness goes with stage = "hspf"'),
    (("[modflow6]", "[forcing]\nfarm = \"w.csv\"\n[modflow6]"), r"beside \[forcing\] isn't built"),
    (('workspace = "mf6"', 'workspace = "mf6"\nsteps = "own"'), r'with \[modflow6\] steps = "own" only one-way'),
    (('loss = "hspf:5:2"}}\n', 'loss = "hspf:5:2"}}\n[[users]]\nname = "u"\nwithdrawal = "well:x"\n'
      'return = "hspf:5"\n'), "also used by a user"),
])
def test_config_refusals(tmp_path, change, match):
    with pytest.raises(ValueError, match=match):
        C.load(_write(tmp_path, BASE.replace(*change)))


ALONE = BASE.split("[modflow6]")[0]   # [run] and [hspf]


def test_hspf_settings_refused(tmp_path):
    with pytest.raises(ValueError, match=r'recharge is "modflow6"'):
        C.load(_write(tmp_path, ALONE.replace('recharge = "modflow6"', 'recharge = "rch"')))
    with pytest.raises(ValueError, match=r'recharge = "modflow6" needs a \[modflow6\] model'):
        C.load(_write(tmp_path, ALONE + '[recharge]\npackage = "rch"\nmap = "all:1"\n'))
    with pytest.raises(ValueError, match=r"\[hspf\] beside \[modflow6\] steps it daily"):
        C.load(_write(tmp_path, BASE.split("[exchange]")[0].replace('workspace = "mf6"',
                                                                    'workspace = "mf6"\nsteps = "own"')))


def test_routes_are_a_reach_or_a_demand_exit():
    assert H.parse_route("hspf:5") == (5,)
    assert H.parse_route("hspf:5:2") == (5, 2)
    for bad in ("hspf:", "hspf:five", "hspf:5:2:1", "hspf:5:x"):
        with pytest.raises(ValueError, match="an hspf: route is"):
            H.parse_route(bad)


# ---------- the UCI and the slot, with hspf-bmi's build ----------
@pytest.fixture(scope="module")
def staged(tmp_path_factory):
    pytest.importorskip("hspf_bmi")
    build = _build()
    if build is None:
        pytest.skip("no HSPF build (hspf-bmi build, or set HSPFBMI_HOME)")
    spec = importlib.util.spec_from_file_location("hspf_example_build", EX / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    os.environ.setdefault("HSPFBMI_HOME", str(build))
    dest = mod.stage(tmp_path_factory.mktemp("hspf") / "standard", build)
    mod.coupled(dest)
    return dest


def test_uci_reads_the_routed_entry_and_exit(staged):
    with pytest.raises(H.HspfRefused) as e:
        H.read_uci(staged / "TEST10GW.UCI")
    assert "water into RCHRES IVOL outside SCHEMATIC" in str(e.value)
    assert "its 2 exits" not in str(e.value)   # an outlet: no lines out, so its exits aren't passed on
    uci = H.read_uci(staged / "TEST10GW.UCI", inflows={5}, demands={(5, 2)})
    assert uci.deepfr[1] == 1.0 and uci.nexits[5] == 2


def _slot(staged, tmp_path, uci="TEST10GW.UCI", routes=("hspf:5", "hspf:5:2"), **cfg):
    import datetime as dt

    from basinledger.ledger import Ledger
    c = {"uci": staged / uci, "outlets": {5: "outfall:creek"}, "deep": None, "recharge": "modflow6",
         "reaches": [], **cfg}
    return H.HspfSlot(c, dt.date(1976, 1, 1), 3, tmp_path, Ledger(), routes=routes)


def test_slot_refuses_deepfr_below_one(staged, tmp_path):
    with pytest.raises(H.HspfRefused, match=r"DEEPFR 0\.1, not 1"):
        _slot(staged, tmp_path, uci="TEST10.UCI", routes=())


def test_slot_refuses_what_no_route_sets(staged, tmp_path):
    with pytest.raises(H.HspfRefused, match="water into RCHRES IVOL outside SCHEMATIC"):
        _slot(staged, tmp_path, routes=("hspf:5:2",))
    with pytest.raises(H.HspfRefused, match="exit 2 has a demand"):
        _slot(staged, tmp_path, routes=("hspf:5",))


def test_slot_refuses_a_route_with_nothing_to_set(staged, tmp_path):
    with pytest.raises(H.HspfRefused, match=r"'hspf:4': RCHRES 4 has 0 inflow entries"):
        _slot(staged, tmp_path, routes=("hspf:5", "hspf:5:2", "hspf:4"))


def test_slot_maps_its_routes(staged, tmp_path):
    s = _slot(staged, tmp_path)
    try:
        assert s.inflow_at == {"hspf:5": 0} and s.demand_at == {"hspf:5:2": 0}
        assert s.check_route("hspf:5") == (5,)
        with pytest.raises(KeyError, match="not among the routes"):
            s.check_route("hspf:3")
    finally:
        s.finalize()


# ---------- the runs ----------
def _run(staged, name: str, days: int, inspect=None, links=None, **builder):
    from basinledger.driver import Basin
    cfg = C.load(EX / "hspf_mf6.toml")
    cfg.hspf["uci"] = staged / "TEST10GW.UCI"
    cfg.days = days
    if links is not None:
        cfg.exchange["links"] = links
    cfg.mf6_builder_args = builder
    cfg.run_folder = RUNS
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name)
    try:
        b.run()
        if inspect is not None:
            inspect(b)
    finally:
        b.finalize()
    return b


def _t(b, k):
    return np.asarray(b.ledger.table()[k], float)


@pytest.fixture(scope="module")
def gaining(staged):
    return _run(staged, "hspf-mf6-gaining", 60)


@pytest.fixture(scope="module")
def losing(staged):
    return _run(staged, "hspf-mf6-losing", 60, strt=94.5, bed=30.0)   # the water table below the creek, a leaky bed


@pytest.mark.slow
def test_igwi_is_what_modflow6_takes(gaining):
    deep = _t(gaining, "hspf:land:deep")
    assert deep.sum() > 0
    assert np.array_equal(_t(gaining, "recharge:made"), deep)
    assert np.allclose(_t(gaining, "recharge:received"), deep, rtol=1e-9, atol=1e-6)
    assert np.all(np.abs(_t(gaining, "groundwater:closure_share")) < 1e-6)


@pytest.mark.slow
def test_a_gain_reaches_the_reach_the_next_day(gaining):
    to = _t(gaining, "exchange:5:to_stream")
    got = _t(gaining, "route:hspf:5:delivered")
    assert to[:-1].sum() > 0 and got[0] == 0.0
    assert np.allclose(got[1:], np.maximum(to[:-1], 0.0), rtol=1e-12, atol=0)
    assert np.array_equal(_t(gaining, "hspf:routes:in"), got)
    assert np.all(_t(gaining, "hspf:links:excess") == 0.0)   # HSPF added it to reach 5's IVOL, each day


@pytest.mark.slow
def test_a_loss_goes_out_through_the_demand_exit(losing):
    asked, got = _t(losing, "route:hspf:5:2:requested"), _t(losing, "route:hspf:5:2:delivered")
    assert asked.sum() > 0 and got.sum() > 0
    assert np.all(got <= asked + 1e-9)
    due, applied, short = (_t(losing, f"exchange:5:{k}") for k in ("due", "applied", "shortfall"))
    assert np.allclose(due, applied + short, rtol=1e-9, atol=1e-6)
    assert np.allclose(applied, -got, rtol=1e-12, atol=0)
    # what the demand exit took left HSPF: in the whole of HSPF's books, not through the outlet
    assert np.array_equal(_t(losing, "hspf:routes:out"), got)
    assert np.all(_t(losing, "hspf:links:excess") == 0.0)


@pytest.mark.slow
def test_the_stage_follows_hspf_s_depth(staged, gaining):
    """stage = "hspf": each creek entry's stage is its bottom, the bed's thickness and reach 5's depth at the day's
    end, set before MODFLOW 6's day; the balances still close (the ledger checks them each day)."""
    seen = {}

    def look(b):
        st = b.mf6.get("STAGE", b.mf6.model, "RIV").astype(float)
        rbot = b.exchange._rbot
        seen["stage"], seen["rbot"], seen["depth"] = st, rbot, b.hspf.depth(5)

    links = {"5": {"gain": "hspf:5", "loss": "hspf:5:2", "stage": "hspf", "bed_thickness": 1.0}}
    b = _run(staged, "hspf-mf6-stage", 60, inspect=look, links=links)
    depth = seen["depth"]
    assert 0 < depth < 5
    # the stage set on the last day (MODFLOW 6's limit may lower it where the reach can't give: here it gains)
    assert np.allclose(seen["stage"], seen["rbot"] + 1.0 + depth, rtol=0, atol=1e-9)
    # a stage nearer the bed than the fixed 96 m: the creek gains more than in the fixed-stage run
    assert _t(b, "exchange:5:to_stream").sum() > _t(gaining, "exchange:5:to_stream").sum() > 0


def test_stage_hspf_needs_aux1(staged, tmp_path):
    from basinledger.coupling.hspf import read_uci
    uci = read_uci(staged / "TEST10GW.UCI", inflows={5}, demands={(5, 2)})
    assert uci.aux1[5] == 1 and uci.aux1[1] == 1

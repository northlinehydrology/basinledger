"""A warm start with this run's parameters (``Basin(restart=, restart_parameters="own")``): everything a restart
carries, with SWAT+'s parameters the new run's own (swatplus-bmi's ``load_state(path, parameters="own")``)."""

from __future__ import annotations

import numpy as np
import pytest

from basinledger import config as C
from basinledger.calibration import Parameter
from basinledger.coupling import swatplus as S
from basinledger.driver import Basin
from conftest import ROOT, RUNS

N, K = 400, 200  # days in all, and the day the state is saved after


def config():
    cfg = C.load(ROOT / "examples" / "synthetic" / "two_way.toml")
    cfg.run_folder = RUNS
    return cfg


def par(name, model, target, value):
    return Parameter(name, model, target, value, -1e9, 1e9)


P0 = [par("cn", "swatplus", "cn2:pctchg", -10.0), par("esco", "swatplus", "esco:absval", 0.9),
      par("k", "modflow6", "npf.k:all", 0.8)]
P1 = [par("cn", "swatplus", "cn2:pctchg", 15.0), par("esco", "swatplus", "esco:absval", 0.3),
      par("k", "modflow6", "npf.k:all", 0.8)]


@pytest.fixture(scope="module")
def warm(swatplus):
    if not S.has_warm_start():
        pytest.skip("this swatplus-bmi's load_state takes no parameters='own' (a warm start)")
    out = {}

    def unbroken(tag, params):
        b = Basin(config(), run=f"ws-{tag}", days=N, parameters=params)
        b.run()
        out[tag] = (b.ledger.table(), {k: np.array(v) for k, v in b.series.items()}, b.mf6.head().copy())
        b.finalize()

    unbroken("p0", P0)
    unbroken("p1", P1)
    s = Basin(config(), run="ws-save", days=N, parameters=P0)
    s.run(K)
    s.save(RUNS / "ws-state")
    s.finalize()

    def restarted(tag, params, how):
        b = Basin(config(), run=f"ws-{tag}", days=N, parameters=params, restart=RUNS / "ws-state",
                  restart_parameters=how)
        assert b.day == K
        b.run()
        out[tag] = (b.ledger.table(), {k: np.array(v) for k, v in b.series.items()}, b.mf6.head().copy())
        out[f"{tag}-folder"] = b.folder
        b.finalize()

    restarted("own-p0", P0, "own")
    restarted("own-p1", P1, "own")
    restarted("saved-p1", P1, "saved")
    return out


@pytest.mark.slow
def test_with_the_saving_runs_parameters_it_is_the_unbroken_run(warm):
    ta, sa, ha = warm["p0"]
    tb, sb, hb = warm["own-p0"]
    assert np.array_equal(ha, hb)
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key
    for key in sa:
        assert np.array_equal(sa[key], sb[key]), key


@pytest.mark.slow
def test_a_plain_restart_keeps_the_saved_swatplus_parameters(warm):
    """What the warm start is for: a plain restart with new SWAT+ parameters (MODFLOW 6's the same) runs the saved
    run's, so it carries on the saving run exactly."""
    _, sa, _ = warm["p0"]
    _, sb, _ = warm["saved-p1"]
    for key in sa:
        assert np.array_equal(sa[key], sb[key]), key


@pytest.mark.slow
def test_a_warm_start_runs_this_runs_parameters_from_the_saved_storages(warm):
    """The new cn2 and esco come from this run's start-up and the soil water from the saved state (swatplus-bmi's
    merge report, counted element by element), and the flows move off the saving run's after the load. (Not toward
    the new set's own unbroken run: after day 200 the example's flow is mostly the storages' history.)"""
    import pandas as pd
    _, s0, _ = warm["p0"]
    _, sw, _ = warm["own-p1"]
    q0, qw = (np.asarray(s["flow:cha01"], float) for s in (s0, sw))
    assert np.array_equal(qw[:K], q0[:K])  # the saved run's days, carried in the series
    assert not np.array_equal(qw[K:], q0[K:])

    def report(tag):
        r = pd.read_csv(warm[f"{tag}-folder"] / "swatplus" / "warm_start.csv").set_index("name")
        return r.reindex(["hru_module::cn2", "hru_module::hydrology%esco", "soil_module::soil_profile%sw"]).fillna(0)

    new, same = report("own-p1"), report("own-p0")
    assert new.loc["hru_module::cn2", "own"] > 0 and new.loc["hru_module::cn2", "saved"] == 0
    assert new.loc["hru_module::hydrology%esco", "own"] > 0 and new.loc["hru_module::hydrology%esco", "saved"] == 0
    assert new.loc["soil_module::soil_profile%sw", "saved"] > 0
    assert (same["own"] == 0).all()  # the same parameters: everything from the saved state


def test_own_needs_a_restart_and_the_values_are_checked():
    with pytest.raises(ValueError, match="needs restart="):
        Basin(config(), run="ws-no-restart", days=1, restart_parameters="own")
    with pytest.raises(ValueError, match="'saved' or 'own'"):
        Basin(config(), run="ws-bad", days=1, restart=RUNS / "ws-state", restart_parameters="new")

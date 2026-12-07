"""The percolation's mass through the unsaturated zone: UZT on UZF's cells and a mass store beside the delay's
(``[recharge.uzf]`` and ``[recharge.delay]`` with ``[transport]``; coupling/uzt.py, coupling/recharge.py; docs/design.md,
"Mass through the unsaturated zone: UZT, and the delay's store").

The test aquifer is test_uzf.py's (examples/synthetic/model.py's ``build_uzf``) with nitrate (examples/synthetic/uzt.toml):
SWAT+'s leached nitrate goes with its percolation, through UZT on the seven east columns and as the recharge's
concentration on the three by the river. Every ledger pair is checked by the run itself each day; these tests check
what the pairs can't: the mass arriving later than the water's pressure, UZT's mass in storage following its daily
change, the seam between UZF's cells and the store's, a store with tau = 0 the same as none, restarts bit for bit,
and the refusals.
"""

from __future__ import annotations

import datetime as dt
import functools
import importlib.util
import json
import shutil
import warnings

import numpy as np
import pytest

from basinledger import config as C
from conftest import ROOT, RUNS

EX = ROOT / "examples" / "synthetic"
START = dt.date(2010, 1, 1)
SP = "transport:nitrate:"


@functools.cache
def synthetic():
    spec = importlib.util.spec_from_file_location("synthetic_model", EX / "model.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# --- the setting ----------------------------------------------------------------------------------------------------

def test_config_reads_the_setting():
    cfg = C.load(EX / "uzt.toml")
    assert cfg.recharge_uzf["uzt"] == "uzt" and "nitrate" in cfg.transport
    assert C.load(EX / "uzf.toml").recharge_uzf["uzt"] == "uzt"  # the default, unused without transport


def test_config_refusals(tmp_path):
    p = tmp_path / "x.toml"
    with pytest.raises(ValueError, match="uzt names the UZT package"):
        C._recharge_uzf(p, tmp_path, {"package": "uzf", "uzt": 3}, {"swatplus": {}, "transport": {"nitrate": {}}})
    with pytest.raises(ValueError, match="\\[recharge.uzf\\] with \\[salt\\] isn't built"):
        C._recharge_uzf(p, tmp_path, {"package": "uzf"}, {"swatplus": {}, "salt": {"chloride": {}}})
    with pytest.raises(ValueError, match="\\[recharge.delay\\] with \\[salt\\] isn't built"):
        C._recharge_delay(p, tmp_path, {"tau_days": 30}, {"salt": {"chloride": {}}})
    with pytest.raises(ValueError, match="with \\[transport\\] and \\[replay\\] isn't built"):
        C._recharge_delay(p, tmp_path, {"tau_days": 30}, {"transport": {"nitrate": {}}, "replay": {}})
    # with transport alone, both load
    assert C._recharge_delay(p, tmp_path, {"tau_days": 30}, {"transport": {"nitrate": {}}}) == {"tau_days": 30.0}
    assert C._recharge_uzf(p, tmp_path, {"package": "uzf"}, {"swatplus": {}, "transport": {"nitrate": {}}})


# --- on the models ------------------------------------------------------------------------------------------------

def run(tag, days, cfg=None, restart=None, cut=None, save=None):
    from basinledger.driver import Basin
    cfg = cfg or C.load(EX / "uzt.toml")
    cfg.run_folder = RUNS
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=f"uzt-{tag}", days=days, restart=restart)
        try:
            b.run(cut)
            b.x_end = {sp: t.concentration().copy() for sp, t in b.transport.items()}
            if save:
                b.save(save)
            b.write_outputs()
        finally:
            b.finalize()
    return b


def test_the_mass_closes_every_day_and_arrives_after_the_water(swatplus):
    n = 730
    cfg = C.load(EX / "uzt.toml")
    cfg.mf6_builder_args = dict(cfg.mf6_builder_args, uzt_strt=0.0)  # UZT starts clean: all it passes is SWAT+'s
    b = run("two-years", n, cfg=cfg)
    t = b.ledger.table()
    # what left the soil: UZT's cells' share and the recharge package's
    np.testing.assert_allclose(t[SP + "recharge:to_uzt"] + t[SP + "recharge:to_rch"], t[SP + "recharge:sent"],
                               rtol=1e-12, atol=1e-12)
    assert np.nansum(t[SP + "recharge:to_uzt"]) == pytest.approx(0.7 * np.nansum(t[SP + "recharge:sent"]), rel=1e-9)
    np.testing.assert_allclose(t[SP + "uzt:applied"], t[SP + "recharge:to_uzt"], rtol=1e-12, atol=1e-12)
    # UZT's budget: applied = to the water table + its storage change + rejected + its residual, every day
    np.testing.assert_allclose(t[SP + "uzt:applied"], t[SP + "uzt:to_water_table"] + t[SP + "uzt:storage_change"]
                               + t[SP + "uzt:rejected"] + t[SP + "uzt:residual"], rtol=1e-12, atol=1e-12)
    assert np.all(np.abs(t[SP + "uzt:residual"]) <= t[SP + "uzt:closure_bound"])
    assert np.nanmax(np.abs(t[SP + "uzt:closure_share"])) < 1e-10
    assert np.nansum(t[SP + "uzt:rejected"]) == 0.0  # no water rejected, so no mass
    # the aquifer took the recharge package's mass and UZT's, and nothing else
    np.testing.assert_allclose(t[SP + "recharge:received"], t[SP + "recharge:to_rch"] + t[SP + "uzt:to_water_table"],
                               rtol=1e-9, atol=1e-9)
    # UZT's mass in storage follows its daily change, from the start the summary gives
    s = json.loads((b.folder / "outputs" / "summary.json").read_text())["recharge_uzt"]["nitrate"]
    np.testing.assert_allclose(s["in_storage_start_kg"] + np.cumsum(t[SP + "uzt:storage_change"]),
                               t[SP + "uzt:in_storage"], rtol=1e-10, atol=1e-9)
    assert s["in_storage_start_kg"] == pytest.approx(0.0, abs=1e-9)  # the end less the run's changes
    assert s["applied_kg"] == pytest.approx(s["to_water_table_kg"] + s["storage_change_kg"] + s["rejected_kg"]
                                            + s["residual_kg"], rel=1e-12)
    # the nitrate arrives after the water: UZF passes the pressure on to the water table (the profile's old water
    # goes first), while the nitrate moves with the new water itself, so over two years a much smaller share of the
    # nitrate put in has reached the water table than of the water
    water_share = np.nansum(t["uzf:to_water_table"]) / np.nansum(t["uzf:applied"])
    mass_share = s["to_water_table_kg"] / s["applied_kg"]
    assert mass_share < 0.6 * water_share
    assert np.nansum(t[SP + "recharge:to_uzt"]) > 1000.0  # SWAT+ leached nitrate into UZT


BASIN = [(r, c) for r in range(1, 9) for c in range(2, 9)]
DEEP = [(r, c) for r, c in BASIN if c >= 3]                 # 48 cells: UZF
RING = [(r, c) for r in range(10) for c in range(10) if (r, c) not in BASIN]


def mixed(tag, uzf_cells):
    """uzt.toml with UZF on ``uzf_cells`` and the delay on every other cell (test_uzf.py's mix), from one tau map."""
    folder = RUNS / f"uzt-mix-inputs-{tag}"  # beside the run's own folder, which a run clears
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    synthetic().write_uzf_cells(folder / "uzf_cells.csv", cells=uzf_cells)
    with open(folder / "tau.csv", "w") as f:
        f.write("layer,row,col,tau_days\n")
        for r in range(10):
            for c in range(10):
                f.write(f"0,{r},{c},{20.0 if (r, c) in BASIN else 60.0}\n")
    cfg = C.load(EX / "uzt.toml")
    cfg.mf6_builder_args = dict(cfg.mf6_builder_args, cells=uzf_cells)
    cfg.recharge_uzf = dict(cfg.recharge_uzf, cells=folder / "uzf_cells.csv")
    cfg.recharge_delay = {"map": folder / "tau.csv"}
    return cfg


def test_the_seam_between_uzt_and_the_store_conserves_cell_by_cell(swatplus):
    from basinledger.driver import Basin
    n = 365
    cfg = mixed("ring", DEEP)
    cfg.run_folder = RUNS
    seen = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="uzt-mix-ring", days=n)
        try:
            d, z = b.recharge.delay, b.uzt["nitrate"]
            on = b.recharge.uzf.on
            step_mass, set_inf = d.step_mass, z.set_infiltration

            def watched_store(sp, kg):
                seen.append(("store", np.asarray(kg, float).copy()))
                return step_mass(sp, kg)

            def watched_uzt(c):
                seen.append(("uzt", np.asarray(c, float).copy()))
                return set_inf(c)

            d.step_mass, z.set_infiltration = watched_store, watched_uzt
            b.run()
            b.write_outputs()
            mass = d.mass["nitrate"].copy()
            store = d.store.copy()
        finally:
            b.finalize()
    assert len(seen) == 2 * n
    for kind, a in seen:
        # each cell's mass goes whole one way: UZT's concentrations only on UZF's cells, the store's mass only off them
        if kind == "uzt":
            assert not a[~on].any()
        else:
            assert not a[on].any()
    assert any(k == "uzt" and a[on].any() for k, a in seen) and any(k == "store" and a.any() for k, a in seen)
    t = b.ledger.table()
    np.testing.assert_allclose(t[SP + "recharge:to_uzt"] + t[SP + "recharge:to_rch"], t[SP + "recharge:sent"],
                               rtol=1e-12, atol=1e-12)
    np.testing.assert_allclose(t[SP + "recharge:delay:released"] + t[SP + "recharge:delay:store_change"],
                               t[SP + "recharge:to_rch"], rtol=1e-12, atol=1e-12)
    np.testing.assert_allclose(t[SP + "recharge:received"],
                               t[SP + "recharge:delay:released"] + t[SP + "uzt:to_water_table"], rtol=1e-9, atol=1e-9)
    # the store holds mass where it holds water, on its own cells, and none on UZF's
    assert not mass[on].any() and np.all(mass[:100][~on[:100]] > 0)
    assert np.all(store[:100][~on[:100]] > 0)
    # the run: what left the soil = into the aquifer + what the store and UZT gained + UZT's residual
    s = json.loads((b.folder / "outputs" / "summary.json").read_text())
    u, m = s["recharge_uzt"]["nitrate"], s["recharge_delay"]["mass"]["nitrate"]
    sent = np.nansum(t[SP + "recharge:sent"])
    assert sent == pytest.approx(np.nansum(t[SP + "recharge:received"]) + m["in_store_end_kg"] - m["in_store_start_kg"]
                                 + u["storage_change_kg"] + u["rejected_kg"] + u["residual_kg"], rel=1e-9)
    assert m["in_store_start_kg"] == 0.0 and m["in_store_end_kg"] == pytest.approx(mass.sum(), rel=1e-12)


def test_the_store_is_well_mixed():
    """The mass store is the water's equation, so a store whose water and inflow are at one concentration stays at it
    and lets go at it; mass and water close each day, and tau = 0 passes both through."""
    from basinledger.coupling.recharge import RechargeDelay
    tau = np.array([0.0, 5.0, 30.0, 400.0])
    c = 0.004
    d = RechargeDelay(tau, store=np.array([0.0, 10.0, 50.0, 80.0]), mass={"no3": c * np.array([0.0, 10.0, 50.0, 80.0])})
    rng = np.random.default_rng(3)
    for _ in range(50):
        m3 = rng.uniform(0.0, 2.0, 4)
        s0, k0 = d.store.copy(), d.mass["no3"].copy()
        out = d.step(m3)
        kg = d.step_mass("no3", c * m3)
        np.testing.assert_allclose(kg, c * out, rtol=1e-12, atol=1e-15)
        np.testing.assert_allclose(d.mass["no3"], c * d.store, rtol=1e-12, atol=1e-15)
        assert d.mass_released["no3"] + d.mass_change["no3"] == pytest.approx(float(np.sum(c * m3)), rel=1e-12)
        np.testing.assert_allclose(d.store + out, s0 + m3, rtol=1e-12)
        np.testing.assert_allclose(d.mass["no3"] + kg, k0 + c * m3, rtol=1e-12)
    assert out[0] == m3[0] and kg[0] == c * m3[0] and d.mass["no3"][0] == 0.0  # tau = 0: straight through
    with pytest.raises(ValueError, match="a saved no3 store of 3 cells"):
        RechargeDelay(tau, mass={"no3": np.zeros(3)})


def test_a_store_with_tau_zero_is_no_store(swatplus):
    """[recharge.delay] with tau = 0 passes the day's water and mass straight through: the aquifer's concentrations
    are the run's without the delay."""
    n = 200
    a = run("no-delay", n)
    cfg = C.load(EX / "uzt.toml")
    cfg.recharge_delay = {"tau_days": 0.0}
    b = run("tau-zero", n, cfg=cfg)
    ta, tb = a.ledger.table(), b.ledger.table()
    np.testing.assert_allclose(tb[SP + "recharge:received"], ta[SP + "recharge:received"], rtol=1e-12, atol=1e-15)
    np.testing.assert_allclose(tb[SP + "recharge:delay:released"], tb[SP + "recharge:to_rch"], rtol=1e-12,
                               atol=1e-15)
    assert np.nanmax(np.abs(tb[SP + "recharge:delay:in_store"])) == 0.0
    np.testing.assert_allclose(b.x_end["nitrate"], a.x_end["nitrate"], rtol=1e-12, atol=1e-15)


def test_a_restart_carries_the_mass_bit_for_bit(swatplus):
    n, k = 300, 150
    cfg = lambda: mixed("restart", DEEP)  # noqa: E731
    a = run("unbroken", n, cfg=cfg())
    run("warm", n, cfg=cfg(), cut=k, save=RUNS / "uzt-state")
    saved = json.loads((RUNS / "uzt-state" / "basin.json").read_text())["recharge_delay"]
    assert "nitrate" in saved["mass"]
    b = run("restarted", n, cfg=cfg(), restart=RUNS / "uzt-state")
    ta, tb = a.ledger.table(), b.ledger.table()
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key
    for sp in a.x_end:  # UZT's features' concentrations are X's rows after the cells: carried with them
        assert len(a.x_end[sp]) > 300
        assert np.array_equal(a.x_end[sp], b.x_end[sp])
    sa = json.loads((a.folder / "outputs" / "summary.json").read_text())
    sb = json.loads((b.folder / "outputs" / "summary.json").read_text())
    assert sa["recharge_uzt"] == sb["recharge_uzt"]
    assert sa["recharge_delay"]["mass"]["nitrate"]["in_store_end_kg"] == \
        sb["recharge_delay"]["mass"]["nitrate"]["in_store_end_kg"]


def test_a_transport_model_without_uzt_is_refused(swatplus):
    from basinledger.driver import Basin
    cfg = C.load(EX / "uzt.toml")
    cfg.mf6_builder_args = dict(cfg.mf6_builder_args, uzt=False)
    cfg.run_folder = RUNS
    with warnings.catch_warnings(), pytest.raises(ValueError, match="has no UZT package named 'uzt'"):
        warnings.simplefilter("ignore")
        Basin(cfg, run="uzt-refused", days=30).finalize()
    cfg = C.load(EX / "uzt.toml")
    cfg.recharge_uzf = dict(cfg.recharge_uzf, uzt="uzt2")
    cfg.run_folder = RUNS
    with warnings.catch_warnings(), pytest.raises(ValueError, match="has no UZT package named 'uzt2'"):
        warnings.simplefilter("ignore")
        Basin(cfg, run="uzt-refused", days=30).finalize()


def test_the_steady_start_refused_with_uzt(swatplus):
    from basinledger.driver import Basin
    with pytest.raises(NotImplementedError, match="steady start"):
        Basin.transport_steady_state(C.load(EX / "uzt.toml"), days=10)

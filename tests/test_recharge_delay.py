"""A delay between the soil's bottom and the water table (``[recharge.delay]``, coupling/recharge.py's
``RechargeDelay``): a linear store per cell, released at store / tau, solved exactly over each day.

Units: the store closes its balance every day (released + its change = what came in) and never releases less than
nothing; tau = 0 passes the day straight through; a steady inflow fills it to inflow x tau; to an annual cycle it
keeps 1 / sqrt(1 + (w tau)^2) of the swing and lags it atan(w tau) / w (the figures in the Rappahannock's METHODS.md,
section 12: 89% and 27 d at 30 d, 70% and 46 d at 60 d, 54% and 58 d at 90 d); its state carries on bit for bit;
tau per zone and per cell, calibration's multipliers, and the refusals.

On the models (SWAT+ and MODFLOW 6): every ledger pair closes with the delay on; what left the soil equals what
MODFLOW 6 received plus what the store gained, over the run and every day; the summary gives the store at the start
and end; tau = 0 is the run without the delay; without the section nothing changes; a restart carries the store bit
for bit, and a restart across a change of the setting is refused; MODFLOW 6 at its own steps; a calibration
multiplier.
"""

from __future__ import annotations

import json
import math
import warnings

import numpy as np
import pytest

from basinledger import config as C
from basinledger.coupling.recharge import RechargeDelay, delay_tau
from conftest import ROOT, RUNS

EX = ROOT / "examples" / "synthetic"
YEAR = 365.25
W = 2 * math.pi / YEAR


# --- the store ------------------------------------------------------------------------------------------------------

def test_the_store_closes_every_day_and_never_releases_less_than_nothing():
    rng = np.random.default_rng(3)
    tau = np.array([0.0, 0.5, 1.0, 7.0, 30.0, 90.0, 400.0, 5000.0])
    d = RechargeDelay(tau)
    for _ in range(1000):
        inflow = rng.exponential(10.0, len(tau)) * (rng.random(len(tau)) < 0.4)  # dry days and wet ones
        before = d.store.copy()
        out = d.step(inflow)
        assert np.all(out >= 0) and np.all(d.store >= 0)
        np.testing.assert_allclose(out + (d.store - before), inflow, rtol=0, atol=1e-12 * max(1.0, before.max()))
        assert d.released + d.change == pytest.approx(float(inflow.sum()), rel=0, abs=1e-12 * max(1.0, before.sum()))


def test_tau_zero_passes_the_day_straight_through():
    d = RechargeDelay(np.zeros(3))
    inflow = np.array([1.0, 0.0, 2.5])
    np.testing.assert_array_equal(d.step(inflow), inflow)
    assert d.in_store() == 0.0


def test_a_steady_inflow_fills_the_store_to_inflow_times_tau():
    tau = np.array([5.0, 30.0])
    d = RechargeDelay(tau)
    for _ in range(3000):
        out = d.step(np.array([2.0, 2.0]))
    np.testing.assert_allclose(d.store, 2.0 * tau, rtol=1e-12)
    np.testing.assert_allclose(out, 2.0, rtol=1e-12)


def test_the_exact_solution_over_a_day():
    # one day from S0 with inflow I: S1 = S0 e^(-1/tau) + I tau (1 - e^(-1/tau))
    d = RechargeDelay(np.array([30.0]), store=np.array([100.0]))
    d.step(np.array([3.0]))
    k = math.exp(-1 / 30)
    assert d.store[0] == pytest.approx(100.0 * k + 3.0 * 30.0 * (1 - k), rel=1e-15)
    # an empty store's pulse drains with mean residence tau (a day's inflow arrives half a day in)
    d = RechargeDelay(np.array([30.0]))
    out = [d.step(np.array([1.0 if i == 0 else 0.0]))[0] for i in range(3000)]
    assert sum(out) == pytest.approx(1.0, rel=1e-12)
    assert sum((i + 0.5) * o for i, o in enumerate(out)) == pytest.approx(30.0 + 0.5, abs=0.01)


def annual_response(tau: float, years: int = 30) -> tuple[float, float]:
    """The store driven by a daily inflow with an annual cycle: the share of the swing kept, and the lag in days, by
    least squares on the last ten years' daily output."""
    n = int(years * YEAR)
    t = np.arange(n) + 0.5                                 # each day's middle
    inflow = 1.0 + 0.5 * np.sin(W * t)
    d = RechargeDelay(np.array([tau]))
    out = np.array([d.step(np.array([x]))[0] for x in inflow])
    k = t > (years - 10) * YEAR
    a = np.column_stack([np.ones(k.sum()), np.sin(W * t[k]), np.cos(W * t[k])])
    c, s, co = np.linalg.lstsq(a, out[k], rcond=None)[0]
    return math.hypot(s, co) / 0.5, -math.atan2(co, s) / W


@pytest.mark.parametrize("tau, kept, lag", [(30.0, 0.89, 27), (60.0, 0.70, 46), (90.0, 0.54, 58)])
def test_the_annual_cycle_kept_and_lagged(tau, kept, lag):
    """The Rappahannock's figures (METHODS.md, section 12: 89% and 27 d at tau = 30 d), within their rounding: the
    analytic lags are 27.7, 46.6 and 58.0 d (METHODS gives the first two to the day below)."""
    got_kept, got_lag = annual_response(tau)
    assert got_kept == pytest.approx(1 / math.sqrt(1 + (W * tau) ** 2), abs=2e-4)
    assert got_lag == pytest.approx(math.atan(W * tau) / W, abs=0.05)
    assert round(got_kept, 2) == kept
    assert abs(got_lag - lag) < 1


def test_the_state_carries_on_bit_for_bit():
    rng = np.random.default_rng(7)
    inflow = rng.exponential(1.0, (400, 5))
    tau = np.array([0.0, 3.0, 30.0, 60.0, 900.0])
    a = RechargeDelay(tau)
    whole = [a.step(x) for x in inflow]
    b = RechargeDelay(tau)
    first = [b.step(x) for x in inflow[:150]]
    st = json.loads(json.dumps({"store": b.state()["store"].tolist(), "start": b.state()["start"]}))  # as saved
    c = RechargeDelay(tau, np.asarray(st["store"]), st["start"])
    rest = [c.step(x) for x in inflow[150:]]
    np.testing.assert_array_equal(np.array(whole), np.array(first + rest))
    np.testing.assert_array_equal(a.store, c.store)


def test_tau_refused_negative_or_not_finite():
    for bad in (-1.0, math.inf, math.nan):
        with pytest.raises(ValueError, match="finite and at least 0"):
            RechargeDelay(np.array([1.0, bad]))


# --- tau per cell -------------------------------------------------------------------------------------------------

def node_of(layer, row, col):  # a 1 x 2 x 3 grid
    if not (layer == 0 and 0 <= row < 2 and 0 <= col < 3):
        raise ValueError("off the grid")
    return row * 3 + col


def write(path, header, rows):
    path.write_text(",".join(header) + "\n" + "\n".join(",".join(str(x) for x in r) for r in rows) + "\n")
    return path


def test_tau_everywhere_by_zone_and_by_cell(tmp_path):
    mapped = np.arange(6)
    np.testing.assert_array_equal(delay_tau({"tau_days": 30.0}, 6, node_of, mapped), np.full(6, 30.0))
    zones = write(tmp_path / "z.csv", ["layer", "row", "col", "zone"],
                  [(0, r, c, "upland" if c < 2 else "valley") for r in range(2) for c in range(3)])
    spec = {"zones": zones, "tau_days": {"upland": 60.0, "valley": 10.0}}
    np.testing.assert_array_equal(delay_tau(spec, 6, node_of, mapped), [60, 60, 10, 60, 60, 10])
    # calibration's multipliers: all, then a zone's
    np.testing.assert_array_equal(delay_tau(spec, 6, node_of, mapped, {"all": 0.5, "zone=valley": 3.0}),
                                  [30, 30, 15, 30, 30, 15])
    cells = write(tmp_path / "t.csv", ["node", "tau_days"], [(n, 5.0 * n) for n in range(6)])
    np.testing.assert_array_equal(delay_tau({"map": cells}, 6, node_of, mapped), 5.0 * np.arange(6))


def test_tau_refusals(tmp_path):
    mapped = np.arange(6)
    part = write(tmp_path / "part.csv", ["node", "tau_days"], [(0, 1.0), (1, 2.0)])
    with pytest.raises(ValueError, match="4 cells the recharge map reaches have no tau"):
        delay_tau({"map": part}, 6, node_of, mapped)
    assert delay_tau({"map": part}, 6, node_of, np.array([0, 1, 1]))[5] == 0.0  # cells no recharge reaches
    zones = write(tmp_path / "z.csv", ["node", "zone"], [(n, "a") for n in range(6)])
    with pytest.raises(ValueError, match="zone 'a' has no tau_days"):
        delay_tau({"zones": zones, "tau_days": {"b": 1.0}}, 6, node_of, mapped)
    with pytest.raises(ValueError, match=r"tau_days for zones \['b'\], which no cell is in"):
        delay_tau({"zones": zones, "tau_days": {"a": 1.0, "b": 2.0}}, 6, node_of, mapped)
    with pytest.raises(ValueError, match="needs \\[recharge.delay\\] zones"):
        delay_tau({"tau_days": 1.0}, 6, node_of, mapped, {"zone=a": 2.0})
    with pytest.raises(ValueError, match="no cells in zone 'c'"):
        delay_tau({"zones": zones, "tau_days": {"a": 1.0}}, 6, node_of, mapped, {"zone=c": 2.0})
    with pytest.raises(ValueError, match="delay.tau:all or delay.tau:zone"):
        delay_tau({"tau_days": 1.0}, 6, node_of, mapped, {"layer=0": 2.0})


# --- the config ---------------------------------------------------------------------------------------------------

def load_with(tmp_path, delay: str):
    text = (EX / "basin.toml").read_text()
    text = text.replace('[[wells]]', f'[recharge.delay]\n{delay}\n\n[[wells]]', 1) if delay else text
    p = EX / f"_delay_{tmp_path.name}.toml"  # beside the example, so its relative paths resolve
    p.write_text(text)
    try:
        return C.load(p)
    finally:
        p.unlink()


def test_config_reads_the_delay(tmp_path):
    assert load_with(tmp_path, "").recharge_delay is None  # off unless set
    assert load_with(tmp_path, "tau_days = 30").recharge_delay == {"tau_days": 30.0}
    cfg = load_with(tmp_path, 'zones = "maps/z.csv"\ntau_days = {upland = 60, valley = 10}')
    assert cfg.recharge_delay["tau_days"] == {"upland": 60.0, "valley": 10.0}
    assert cfg.recharge_delay["zones"] == EX / "maps" / "z.csv"
    assert load_with(tmp_path, 'map = "maps/t.csv"').recharge_delay == {"map": EX / "maps" / "t.csv"}


@pytest.mark.parametrize("delay, match", [
    ("tau_days = -1", "at least 0"),
    ('tau_days = "30"', "a number of days"),
    ("tau = 30", "takes tau_days"),
    ('map = "t.csv"\ntau_days = 3', "go without it"),
    ('zones = "z.csv"\ntau_days = 30', "a table of zone = days"),
    ('zones = "z.csv"', "give tau_days"),
])
def test_config_refusals(tmp_path, delay, match):
    with pytest.raises(ValueError, match=match):
        load_with(tmp_path, delay)


def test_with_transport_the_mass_has_a_store_of_its_own():
    """[transport] goes through a store of its own (tests/test_uzt.py); [salt] is refused."""
    cfg = (EX / "transport.toml").read_text()
    assert "[recharge]" in cfg
    p = EX / "_delay_transport.toml"
    p.write_text(cfg.replace("[recharge]", "[recharge.delay]\ntau_days = 30\n\n[recharge]", 1))
    try:
        assert C.load(p).recharge_delay == {"tau_days": 30.0}
    finally:
        p.unlink()
    with pytest.raises(ValueError, match="with \\[salt\\] isn't built"):
        C._recharge_delay(p, EX, {"tau_days": 30}, {"salt": {"chloride": {}}})


# --- on the models ------------------------------------------------------------------------------------------------

def run(name, days, tag, delay=None, restart=None, parameters=None, cut=None, save=None):
    from basinledger.driver import Basin
    cfg = C.load(EX / f"{name}.toml")
    cfg.run_folder = RUNS
    cfg.recharge_delay = delay
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=f"delay-{tag}", days=days, restart=restart, parameters=parameters)
        try:
            b.run(cut)
            b.head_end = b.mf6.head().copy()  # MODFLOW 6's heads, before it's finalized
            if save:
                b.save(save)
            b.write_outputs()
        finally:
            b.finalize()
    return b


def test_the_delay_on_the_models_closes_and_lags(swatplus):
    n = 730
    off = run("basin", n, "off")
    on = run("basin", n, "on30", {"tau_days": 30.0})
    t0, t = off.ledger.table(), on.ledger.table()
    # SWAT+ sends the same water: the link is one-way
    np.testing.assert_array_equal(t["recharge:sent"], t0["recharge:sent"])
    # every day: sent = released + the store's change; MODFLOW 6 received what was released
    np.testing.assert_allclose(t["recharge:delay:released"] + t["recharge:delay:store_change"], t["recharge:sent"],
                               rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(t["recharge:received"], t["recharge:delay:released"], rtol=1e-9, atol=1e-6)
    np.testing.assert_allclose(np.cumsum(t["recharge:delay:store_change"]), t["recharge:delay:in_store"],
                               rtol=1e-9, atol=1e-6)
    # over the run: what left the soil = what MODFLOW 6 took + what's still on its way
    s = json.loads((on.folder / "outputs" / "summary.json").read_text())["recharge_delay"]
    assert s["in_store_start_m3"] == 0.0
    assert s["in_store_end_m3"] == pytest.approx(t["recharge:delay:in_store"][-1], rel=1e-12)
    assert s["sent_m3"] == pytest.approx(s["released_m3"] + s["in_store_end_m3"] - s["in_store_start_m3"], rel=1e-12)
    assert s["tau_days"] == {"min": 30.0, "median": 30.0, "max": 30.0}
    assert np.nansum(t["recharge:received"]) < np.nansum(t0["recharge:received"])  # some still on its way
    # one tau everywhere: the cells' stores add up to one store on the total sent (the store is linear), so the
    # release is the unit store's answer to what SWAT+ sent, day by day
    one = RechargeDelay(np.array([30.0]))
    np.testing.assert_allclose([one.step(np.array([x]))[0] for x in t["recharge:sent"]], t["recharge:delay:released"],
                               rtol=1e-9, atol=1e-6)
    # and later: the water's mean day of arrival comes after its mean day of leaving the soil
    days = np.arange(n)
    sent, got = t["recharge:sent"], t["recharge:received"]
    assert (days * got).sum() / got.sum() > (days * sent).sum() / sent.sum()
    assert "recharge:delay:released" not in t0  # without the section, no store


def test_tau_zero_is_the_run_without_the_delay(swatplus):
    off = run("basin", 365, "off-365")
    z = run("basin", 365, "zero", {"tau_days": 0.0})
    t0, t = off.ledger.table(), z.ledger.table()
    np.testing.assert_allclose(t["recharge:received"], t0["recharge:received"], rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(z.head_end, off.head_end, rtol=0, atol=1e-9)
    assert np.all(t["recharge:delay:in_store"] == 0.0)


def test_a_restart_carries_the_store(swatplus):
    n, k = 500, 200
    delay = {"tau_days": 45.0}
    a = run("basin", n, "unbroken", delay)
    run("basin", n, "warm", delay, cut=k, save=RUNS / "delay-state")
    saved = json.loads((RUNS / "delay-state" / "basin.json").read_text())["recharge_delay"]
    assert sum(saved["store"]) > 0
    b = run("basin", n, "restarted", delay, restart=RUNS / "delay-state")
    ta, tb = a.ledger.table(), b.ledger.table()
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key
    assert np.array_equal(a.head_end, b.head_end)
    sa = json.loads((a.folder / "outputs" / "summary.json").read_text())["recharge_delay"]
    sb = json.loads((b.folder / "outputs" / "summary.json").read_text())["recharge_delay"]
    assert sa == sb
    # a restart across a change of the setting is refused, either way
    from basinledger.driver import Basin
    cfg = C.load(EX / "basin.toml")
    cfg.run_folder = RUNS
    with warnings.catch_warnings(), pytest.raises(ValueError, match="holds recharge in"):
        warnings.simplefilter("ignore")
        Basin(cfg, run="delay-refused", days=n, restart=RUNS / "delay-state").finalize()
    run("basin", n, "warm-off", None, cut=k, save=RUNS / "delay-state-off")
    cfg = C.load(EX / "basin.toml")
    cfg.run_folder = RUNS
    cfg.recharge_delay = delay
    with warnings.catch_warnings(), pytest.raises(ValueError, match="has no delay store"):
        warnings.simplefilter("ignore")
        Basin(cfg, run="delay-refused", days=n, restart=RUNS / "delay-state-off").finalize()


def test_monthly_groundwater_takes_the_stores_release(swatplus):
    m = run("monthly", 90, "monthly", {"tau_days": 30.0})
    t = m.ledger.table()
    np.testing.assert_allclose(t["recharge:sent_to_groundwater"], t["recharge:delay:released"], rtol=1e-12)
    assert np.nansum(t["recharge:received"]) == pytest.approx(np.nansum(t["recharge:delay:released"]), rel=1e-9)
    assert abs(np.nansum(t["recharge:held_change"])) < 1e-6


def test_a_calibration_multiplier_scales_tau(swatplus):
    from basinledger.calibration import Parameter
    p = Parameter("rch_tau", "recharge", "delay.tau:all", 2.0, 0.2, 5.0, "log")
    b = run("basin", 30, "calibrated", {"tau_days": 30.0}, parameters=[p])
    assert np.all(b.recharge.delay.tau[np.unique(b.recharge.map.node)] == 60.0)
    from basinledger.driver import Basin
    cfg = C.load(EX / "basin.toml")
    cfg.run_folder = RUNS
    with pytest.raises(ValueError, match="parameters for recharge"):
        Basin(cfg, run="delay-refused", days=30, parameters=[p]).finalize()


def test_hru_recharge_by_zone(swatplus, tmp_path):
    """HRU by HRU (the Rappahannock's and the Dowagiac's source), tau by zone from a file of cells: the grid's west
    columns at 10 d, the rest at 90 d. Osu_1hru's one HRU covers every cell evenly, so each zone's store answers to
    its share of the cells' area, and MODFLOW 6's recharge in each zone's cells is that store's release."""
    from basinledger.driver import Basin
    from conftest import synthetic_config
    zones = write(tmp_path / "zones.csv", ["layer", "row", "col", "zone"],
                  [(0, r, c, "west" if c < 20 else "east") for r in range(41) for c in range(41)])
    cfg = synthetic_config(recharge_source="hru", recharge_map="all:hru0001",
                           recharge_delay={"zones": zones, "tau_days": {"west": 10.0, "east": 90.0}})
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="delay-hru-zones", users=False, days=365)
    if not b.sw.has("soil_water__percolation_volume_flux"):
        b.finalize()
        pytest.skip("swatplus-bmi has no soil_water__percolation_volume_flux (0.6.0)")
    area = b.mf6.cell_area
    west = np.zeros(len(area), bool)
    west[[b.mf6.node(0, r, c) for r in range(41) for c in range(20)]] = True
    share = area[west].sum() / area.sum()
    w, e = RechargeDelay(np.array([10.0])), RechargeDelay(np.array([90.0]))
    entry_west = west[b.mf6.package_nodes(cfg.recharge_package)]
    try:
        for _ in range(365):
            b.step()
            sent = b.ledger.rows["recharge:sent"][-1]
            want_w, want_e = w.step(np.array([sent * share]))[0], e.step(np.array([sent * (1 - share)]))[0]
            took = b.mf6.simvals(cfg.recharge_package)  # m3 the day just solved, per entry
            assert took[entry_west].sum() == pytest.approx(want_w, rel=1e-9, abs=1e-9)
            assert took[~entry_west].sum() == pytest.approx(want_e, rel=1e-9, abs=1e-9)
        t = b.ledger.table()
    finally:
        b.finalize()
    np.testing.assert_allclose(t["recharge:delay:in_store"][-1], w.in_store() + e.in_store(), rtol=1e-9)
    np.testing.assert_allclose(np.nansum(t["recharge:received"]), np.nansum(t["recharge:delay:released"]), rtol=1e-9)
    np.testing.assert_allclose(t["recharge:made"], t["recharge:swat_aquifers"], rtol=1e-5, atol=1e-9)


@pytest.mark.slow
def test_kettle_water_goes_straight_in_beside_the_delay(swatplus):
    """[kettles] with the delay on: the depressions' water reaches MODFLOW 6 the day it's taken [A], the surface
    model's recharge through the store, and MODFLOW 6 receives the two; every pair and the whole basin close."""
    from basinledger.balance import basin_balance
    from basinledger.driver import Basin
    from test_kettles import DAYS, ONE_WAY, need_outflow_take, toy_files
    need_outflow_take(swatplus)
    name = "delay-kettles"
    cfg = C.load(EX / "basin.toml")
    cfg.run_folder = RUNS
    cfg.outputs = dict(cfg.outputs, balance="cha01")
    deps, cells = toy_files(RUNS / f"{name}-inputs", ONE_WAY)
    cfg.kettles = {"depressions": deps, "map": cells, "share": {"outwash": 0.5}}
    cfg.recharge_delay = {"tau_days": 30.0}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=DAYS)
        try:
            b.run()
            b.write_outputs()
            t = b.ledger.table()
        finally:
            b.finalize()
    taken, sent = t["kettles:taken"], t["kettles:sent"]
    assert np.nansum(taken) > 0
    np.testing.assert_allclose(sent, taken, rtol=1e-12, atol=1e-9)  # not delayed
    np.testing.assert_allclose(t["recharge:sent"], t["recharge:delay:released"] + t["recharge:delay:store_change"],
                               rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(t["recharge:received"], t["recharge:delay:released"] + sent, rtol=1e-9, atol=1e-6)
    assert t["recharge:delay:in_store"][-1] > 0
    r = basin_balance(RUNS / name, "cha01")
    assert r["channels_to_kettles"] == pytest.approx(float(np.sum(taken)), rel=1e-12)
    assert r["recharge_delay_storage_gain"] == pytest.approx(float(t["recharge:delay:in_store"][-1]), rel=1e-9)
    assert abs(r["groundwater_residual"]) <= 1e-6 * r["recharge_received"]
    assert abs(r["channels_residual"]) <= 0.001 * (r["outflow"] + r["channels_to_kettles"])
    assert r["max_daily_closure_share"] <= 1e-6

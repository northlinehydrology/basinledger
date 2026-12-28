"""The exchange on its own day in SWAT+ (``[exchange] timing = "same_day"``, coupling/sameday.py; docs/design.md, "The
exchange on its own day"):
- a toy of the coupling (a chain of channels over an aquifer, MODFLOW 6's day implicit, the stage with today's
  exchange): with the exchange a day late the outlet drops below its pre-storm flow the day after a storm; on its own
  day it doesn't, the storm's loss comes off the storm day, and the water closes both ways;
- the probe: every input mirrored, the exchange the probe's before the day and the run's after MODFLOW 6's, reads
  from the probe until the run's SWAT+ has run, the land checked (``ProbeDiverged``);
- with SWAT+ and MODFLOW 6 (the synthetic two-way example): "next_day" said is the default number for number; with
  "same_day" every day closes, the link closes with nothing in transit but what is owed, the probe's folder goes at the
  end, and a restart is the unbroken run's to the bit;
- the config's refusals."""

from __future__ import annotations

from typing import ClassVar

import numpy as np
import pytest
from conftest import ROOT, RUNS

from basinledger import config as C
from basinledger.coupling.exchange import StageToday, depth_today, network
from basinledger.coupling.sameday import GW_EXCHANGE, ProbeDiverged, SameDay
from basinledger.driver import Basin
from basinledger.ledger import Ledger

DAY = 86400.0


def rating(q, a=0.5):
    """A channel's depth (m) at q (m3 for the day): 0.5 m at 1 m3 s-1, depth ~ flow^0.6."""
    return a * (np.clip(q, 0.0, None) / DAY) ** 0.6


def toy(timing, days=40, cond=2e5, storm=3e5):
    """Three channels in a chain (c1 -> c2 -> c3), each over its own aquifer cell (storage S m3 per m, recharge R m3 a
    day). SWAT+'s day: each channel's runoff and the flow from upstream, with an exchange given it (a loss no more than
    it carries). MODFLOW 6's day: each head implicit in its exchange, cond x (head - stage) to the stream, the stage
    from the depth with today's exchange (``depth_today``, iterated with the heads as the solve's callback does).

    "next_day": SWAT+ is given yesterday's exchange, less what the channel couldn't supply before. "same_day": a probe
    of SWAT+'s day is given the run's exchange of yesterday, MODFLOW 6 takes its stage from it, and the run's day is
    given today's exchange, less what is owed. Returns the exchange each day (m3, per channel), the outlet's flow
    (m3 a day) and the water's residual (m3)."""
    n, S, R = 3, 2e6, 3e4
    rbot = np.array([99.0, 98.0, 97.0])
    base = rbot + 1.0
    net = network(["c1", "c2", "c3"], {"c1": [("c2", 1.0)], "c2": [("c3", 1.0)], "c3": []}, ["c1", "c2", "c3"],
                  np.arange(n))
    h = base + 0.2
    h0 = h.copy()
    due = np.zeros(n)            # next_day: tomorrow's due; same_day: what is owed, negative (the link's in transit)
    probe_due = np.zeros(n)
    runoff_in = out_total = 0.0
    xs, outlet = [], []

    def swat_day(runoff, give):
        flow, applied, up = np.zeros(n), np.zeros(n), 0.0
        for c in range(n):  # upstream first
            q = runoff[c] + up
            applied[c] = give[c] if give[c] >= 0 else -min(-give[c], q)
            flow[c] = q + applied[c]
            up = flow[c]
        return flow, applied

    for t in range(days):
        runoff = np.full(n, 2e4) + (storm if t == 5 else 0.0)
        flow, applied = swat_day(runoff, due if timing == "next_day" else probe_due)
        owed = np.where(due < 0, applied - due, 0.0)   # next_day: a loss SWAT+ couldn't supply, carried

        def heads(stage, h=h):
            return (S * h + R + cond * stage) / (S + cond)    # S (h' - h) = R - X, X = cond (h' - stage)

        depth = rating(flow)
        stage = base + depth
        s = StageToday(base=base, flow=flow, depth=depth, applied=applied)
        for _ in range(200):
            d, _ = depth_today(base, rbot, np.full(n, cond), heads(stage), np.arange(n), np.zeros(n), s, net)
            if np.max(np.abs(base + d - stage)) < 1e-11:
                break
            stage = base + d
        h = heads(stage)
        x = cond * (h - stage)
        if timing == "next_day":
            due = x - owed
        else:
            give = x + due                                      # less what is owed from before
            flow, applied = swat_day(runoff, give)              # the run's day
            due = -np.where(give < 0, applied - give, 0.0)
            probe_due = give
        runoff_in += runoff.sum()
        out_total += flow[-1]
        xs.append(x)
        outlet.append(flow[-1])
    # in: runoff and recharge; out: the outlet's flow, the aquifers' gain and the exchange still in transit
    residual = runoff_in + R * n * days - out_total - S * float(np.sum(h - h0)) - float(np.sum(due))
    return np.array(xs), np.array(outlet), residual


def test_the_day_after_a_storm():
    _, q_next, res_next = toy("next_day")
    x_same, q_same, res_same = toy("same_day")
    before, storm, after = 4, 5, 6
    assert q_next[after] < q_next[before]           # a day late: the storm's loss comes off the day after
    assert q_same[after] > q_same[before]           # on its day: the bank storage returning, no drop
    assert q_same[storm] < q_next[storm]            # and the loss comes off the storm
    assert x_same[storm].sum() < 0                  # the streams lose on the storm day
    for r in (res_next, res_same):                  # the water closes either way
        assert abs(r) < 1e-6 * 3e4 * 3 * 40


def test_with_a_weak_link_the_timings_agree():
    _, q_next, _ = toy("next_day", cond=100.0)
    _, q_same, _ = toy("same_day", cond=100.0)
    assert np.max(np.abs(q_next - q_same)) < 0.01 * np.max(q_next)


def test_on_a_slow_rise_the_timing_moves_the_flow_a_day():
    """No storm, the aquifer filling slowly: the outlet's flow with the exchange on its day is the flow a day late,
    a day earlier; MODFLOW 6's exchange is the same."""
    x_next, q_next, _ = toy("next_day", days=200, storm=0.0)
    x_same, q_same, _ = toy("same_day", days=200, storm=0.0)
    np.testing.assert_allclose(q_same[-20:-1], q_next[-19:], rtol=1e-7)
    np.testing.assert_allclose(x_same[-20:], x_next[-20:], rtol=1e-5)


# ---------- the probe ----------

class FakeSwat:
    """A BMI with SWAT+'s shape: one channel (exchange in, outflow out) and one HRU (percolation, runoff + the land
    input), and a place of use taking from the channel. ``update`` routes: the channel's outflow is its inflow plus
    the exchange, the place of use takes what it asks of it, up to what is there."""

    GRIDS: ClassVar = {"cha": 0, "hru": 1, "pou": 2}
    VARS: ClassVar = {GW_EXCHANGE: "cha", "channel_exit_water_x-section__volume_flow_rate": "cha", "land_in": "hru",
            "soil_water__percolation_volume_flux": "hru", "pou_demand": "pou", "pou_withdrawn": "pou"}

    def __init__(self, land_feedback=False):
        self._grid_ids = dict(self.GRIDS)
        self.v = {k: np.zeros(1) for k in self.VARS}
        self.pending = {}
        self.days = 0
        self.land_feedback = land_feedback   # the HRU takes the place of use's water (SWAT+'s allocation)
        self.branched = None

    def get_var_grid(self, name):
        return self.GRIDS[self.VARS[name]]

    def get_grid_size(self, grid):
        return 1

    def set_value(self, name, src):
        self.pending[name] = np.array(src, float)

    def set_value_at_indices(self, name, inds, src):
        cur = self.pending.get(name, np.zeros(1)).copy()
        cur[inds] = src
        self.pending[name] = cur

    def get_value(self, name, dest):
        dest[:] = self.v[name]
        return dest

    def update(self):
        p, self.pending = self.pending, {}
        x = p.get(GW_EXCHANGE, np.zeros(1))
        land = p.get("land_in", np.zeros(1))
        inflow = 2.0 + land
        out = np.maximum(inflow + x, 0.0)
        take = np.minimum(p.get("pou_demand", np.zeros(1)), out)
        self.v[GW_EXCHANGE] = out - inflow
        self.v["channel_exit_water_x-section__volume_flow_rate"] = out - take
        self.v["pou_withdrawn"] = take
        self.v["soil_water__percolation_volume_flux"] = 0.1 * land + (take if self.land_feedback else 0.0)
        self.days += 1

    def branch(self, folder):
        b = FakeSwat(self.land_feedback)
        b.v = {k: a.copy() for k, a in self.v.items()}
        b.pending = {k: a.copy() for k, a in self.pending.items()}
        b.days = self.days
        self.branched = folder
        return b

    def finalize(self):
        self.done = True


def _day(sd, probe_x, run_x, demand=0.5):
    sd.set_value("land_in", np.array([1.0]))
    sd.set_value("pou_demand", np.array([demand]))
    sd.set_value(GW_EXCHANGE, np.array([probe_x]))
    sd.update()
    probe = {k: sd.get_value(k, np.empty(1)).copy()
             for k in ("soil_water__percolation_volume_flux", "channel_exit_water_x-section__volume_flow_rate",
                       "pou_withdrawn")}
    changed = sd.lead_day(np.array([run_x]))
    run = {k: sd.get_value(k, np.empty(1)).copy() for k in probe}
    return probe, run, changed


def test_the_probe_runs_first_and_the_run_after(tmp_path):
    m = FakeSwat()
    sd = SameDay(m)
    assert not sd.started
    sd.start(tmp_path / "probe")
    probe, run, changed = _day(sd, probe_x=1.0, run_x=-0.5)
    assert probe["channel_exit_water_x-section__volume_flow_rate"][0] == pytest.approx(4.0 - 0.5)   # 2 + 1 + 1, less the take
    assert run["channel_exit_water_x-section__volume_flow_rate"][0] == pytest.approx(2.5 - 0.5)     # 2 + 1 - 0.5
    assert m.v[GW_EXCHANGE][0] == pytest.approx(-0.5)                                     # the run's own
    assert sd._p.v[GW_EXCHANGE][0] == pytest.approx(1.0)                                  # the probe's, a day late
    assert probe["soil_water__percolation_volume_flux"] == run["soil_water__percolation_volume_flux"]  # the land the same
    assert changed == {}                                                                  # (the channel isn't booked)
    assert m.days == sd._p.days == 1
    # between days, reads are the run's
    assert sd.get_value("channel_exit_water_x-section__volume_flow_rate", np.empty(1))[0] == pytest.approx(2.0)


def test_a_place_of_use_short_in_one_is_reported(tmp_path):
    sd = SameDay(FakeSwat())
    sd.start(tmp_path / "probe")
    _, run, changed = _day(sd, probe_x=0.0, run_x=-2.8, demand=0.5)   # the run's channel has 0.2 left for it
    assert run["pou_withdrawn"][0] == pytest.approx(0.2)
    assert changed == {"pou_withdrawn": 1}


def test_the_land_must_be_the_same(tmp_path):
    sd = SameDay(FakeSwat(land_feedback=True))
    sd.start(tmp_path / "probe")
    with pytest.raises(ProbeDiverged, match="soil_water__percolation_volume_flux"):
        _day(sd, probe_x=0.0, run_x=-2.8)


def test_the_run_steps_only_after_its_probe(tmp_path):
    sd = SameDay(FakeSwat())
    with pytest.raises(RuntimeError, match="after its probe"):
        sd.lead_day(np.zeros(1))
    sd.update()                                    # no probe yet: the run's SWAT+ alone
    assert sd._m.days == 1


def test_a_ledger_entry_replaced():
    L = Ledger()
    L.enter("a", 1.0)
    L.replace("a", 3.0)
    assert L.today("a") == 3.0
    with pytest.raises(KeyError):
        L.replace("b", 1.0)


# ---------- the config ----------

def _cfg(timing=None, **rivers):
    cfg = C.load(ROOT / "examples" / "synthetic" / "two_way.toml")
    cfg.rivers = {"package": "riv", "map": "all:cha01", "stage": "surface_depth", "bed_thickness": 1.0,
                  "exchange_in_stage": "today", **rivers}
    if timing is not None:
        cfg.exchange = dict(cfg.exchange, timing=timing)
    return cfg


@pytest.mark.parametrize("change, match", [
    ({"timing": "tomorrow"}, "timing is one of"),
    ({"rivers": {"exchange_in_stage": "yesterday"}}, "needs \\[rivers\\] exchange_in_stage"),
    ({"mf6_steps": "own"}, "MODFLOW 6's day every day"),
    ({"kettles": {"depressions": "x"}}, "doesn't take \\[kettles\\]"),
    ({"salt": {"chloride": {}}}, "doesn't take \\[salt\\]"),
    ({"transport": {"nitrate": {}}}, "doesn't take \\[transport\\]"),
    ({"lakes": [object()]}, "doesn't take \\[\\[lakes\\]\\]"),
    ({"swat_project": None}, "needs SWAT\\+"),
])
def test_the_config_is_checked(change, match):
    change = dict(change)
    cfg = _cfg(change.pop("timing", "same_day"), **change.pop("rivers", {}))
    for k, v in change.items():
        setattr(cfg, k, v)
    with pytest.raises(ValueError, match=match):
        Basin._check_timing(None, cfg)


def test_next_day_is_the_default():
    assert Basin._check_timing(None, _cfg("next_day")) is None
    assert Basin._check_timing(None, _cfg("same_day")) is None


# ---------- with SWAT+ and MODFLOW 6 ----------

def _two_way(run, days, timing=None, bed=1.0, restart=None, save_at=None, restart_parameters="saved"):
    """The synthetic two-way example with the stage from SWAT+'s depth and today's exchange in it: bed 1 m, it gains
    (Osu_1hru's channel is centimeters deep); bed 4 m, its stage is above the heads and it loses."""
    from basinledger.coupling import swatplus as S
    if not S.has_groundwater_exchange():
        pytest.skip("needs swatplus-bmi 0.2.0 (channel depth)")
    cfg = _cfg(timing, bed_thickness=bed)
    cfg.run_folder = RUNS
    b = Basin(cfg, run=run, days=days, restart=restart, restart_parameters=restart_parameters)
    if save_at is not None:
        b.run(save_at - b.day)
        b.save(RUNS / f"{run}-state")
    b.run()
    out = b.ledger.table(), b.link_report(), dict(b.series), b.mf6.head().copy()
    b.finalize()
    return out


def test_next_day_said_is_the_same_run(swatplus):
    a, *_ = _two_way("timing-default", 120)
    b, *_ = _two_way("timing-next-day", 120, timing="next_day")
    assert a.keys() == b.keys()
    for k in a:
        np.testing.assert_array_equal(np.asarray(a[k]), np.asarray(b[k]), err_msg=k)


@pytest.mark.parametrize("bed", [1.0, 4.0])
def test_same_day_in_a_swatplus_run(swatplus, bed):
    """Every day closes (the run stops otherwise); MODFLOW 6's exchange is SWAT+'s applied that day where nothing is
    owed; what a channel couldn't supply it gives the next day; the link closes with only that in transit."""
    days = 365
    t, link, _, _ = _two_way(f"timing-same-{bed:g}", days, timing="same_day", bed=bed)
    x, applied = np.asarray(t["exchange:cha01:to_stream"]), np.asarray(t["exchange:cha01:applied"])
    due, owed = np.asarray(t["exchange:cha01:due"]), np.asarray(t["exchange:cha01:owed"])
    assert abs(link["residual_m3"]) <= 1e-6 * max(link["exchanged_m3"], 1.0) + 1e-3
    assert link["in_transit_m3"] == pytest.approx(-owed[-1])
    np.testing.assert_allclose(due[1:], x[1:] - owed[:-1], rtol=0, atol=1e-6)   # today's, less yesterday's debt
    np.testing.assert_allclose(applied, due + owed, rtol=1e-6, atol=1e-3)       # given, but for what's owed
    if bed > 1.0:
        assert (x < 0).sum() > 100 and owed.max() > 0                            # losing, and short at times
    else:
        assert (x > 0).all()
        np.testing.assert_allclose(applied, x, rtol=1e-6, atol=1e-6)            # a gain is the day's own
    assert not (RUNS / f"timing-same-{bed:g}" / "swatplus_probe").exists()


def test_the_channels_books_are_the_runs_not_its_probes(swatplus):
    """[checks] channel_water closes the run's own channels: the groundwater loss it books is the exchange the run's
    SWAT+ applied that day. The probe's is the day before's, and its storage isn't what a restart starts from."""
    t, *_ = _two_way("timing-books", 60, timing="same_day", bed=4.0)
    applied = np.array([t[k] for k in t if k.startswith("exchange:") and k.endswith(":applied")])
    lost = np.clip(-applied, 0.0, None).sum(axis=0)
    assert lost.max() > 0 and len(np.unique(lost)) > 10
    np.testing.assert_allclose(t["channels:water:groundwater_loss"], lost, rtol=1e-6, atol=1e-6)
    assert not np.any(t["channels:water:channels_off"])


def test_same_day_moves_the_exchange_a_day_earlier(swatplus):
    """A losing reach: with the default timing SWAT+ is handed MODFLOW 6's exchange the next day; with "same_day" on
    its day."""
    t_next, *_ = _two_way("timing-lag-next", 200, timing="next_day", bed=4.0)
    t_same, *_ = _two_way("timing-lag-same", 200, timing="same_day", bed=4.0)
    x, due = np.asarray(t_next["exchange:cha01:to_stream"]), np.asarray(t_next["exchange:cha01:due"])
    owed = np.asarray(t_next["exchange:cha01:owed"])
    np.testing.assert_allclose(due[1:], x[:-1] - owed[:-1], atol=1e-6)         # next_day: yesterday's
    x, due = np.asarray(t_same["exchange:cha01:to_stream"]), np.asarray(t_same["exchange:cha01:due"])
    owed = np.asarray(t_same["exchange:cha01:owed"])
    np.testing.assert_allclose(due[1:], x[1:] - owed[:-1], atol=1e-6)          # same_day: today's


def test_a_restart_is_the_unbroken_run(swatplus):
    n, k = 200, 80
    ta, _, sa, ha = _two_way("timing-unbroken", n, timing="same_day", bed=4.0)
    _two_way("timing-warm", k, timing="same_day", bed=4.0, save_at=k)
    tb, _, sb, hb = _two_way("timing-restarted", n, timing="same_day", bed=4.0, restart=RUNS / "timing-warm-state")
    assert np.array_equal(ha, hb)
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key
    for key in sa:
        assert np.array_equal(sa[key], sb[key], equal_nan=True), key


def test_a_restart_keeps_the_timing(swatplus):
    _two_way("timing-kept", 30, timing="same_day", bed=4.0, save_at=30)
    with pytest.raises(ValueError, match="saved state .* was run with 'same_day'"):
        _two_way("timing-changed", 100, timing="next_day", bed=4.0, restart=RUNS / "timing-kept-state")


def test_a_warm_start_forks_the_probe_from_the_run(swatplus):
    """A warm start with this run's parameters (restart_parameters = "own"): the probe isn't the saved one, whose
    parameters are the saved run's, but a fork of the run's SWAT+ as it starts; the land is the same in both."""
    from basinledger.coupling import swatplus as S
    if not S.has_warm_start():
        pytest.skip("needs a swatplus-bmi with load_state(..., parameters='own')")
    _two_way("timing-own-warm", 40, timing="same_day", bed=4.0, save_at=40)
    t, link, _, _ = _two_way("timing-own", 80, timing="same_day", bed=4.0, restart=RUNS / "timing-own-warm-state",
                             restart_parameters="own")
    assert abs(link["residual_m3"]) <= 1e-6 * max(link["exchanged_m3"], 1.0) + 1e-3

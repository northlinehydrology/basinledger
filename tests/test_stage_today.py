"""The stage with today's exchange in it (``[rivers] exchange_in_stage = "today"``, coupling/exchange.py's
``depth_today`` and ``network``; docs/design.md, "The stage with today's exchange"):
- the depth solved: SWAT+'s own where the exchange is yesterday's, the rating's root otherwise, a channel's upstream
  change carried down, a channel without a rating left at SWAT+'s depth;
- the routing within the day: shares through channels, none through a reservoir, levels from the headwaters;
- a toy of the coupling (a chain of channels over an aquifer, MODFLOW 6's day implicit, the exchange a day late):
  yesterday's exchange in the stage swings day to day after a storm, today's doesn't, and the water closes both ways;
- the config's refusals."""

from __future__ import annotations

import numpy as np
import pytest
from conftest import ROOT

from basinledger import config as C
from basinledger.coupling.exchange import STAGE_TOLERANCE_M, StageToday, depth_today, network
from basinledger.driver import Basin

DAY = 86400.0


def rating(q, a=0.5):
    """A channel's depth (m) at q (m3 for the day): 0.5 m at 1 m3 s-1, depth ~ flow^0.6."""
    return a * (np.clip(q, 0.0, None) / DAY) ** 0.6


def one(head, applied, flow=DAY, cond=5e5, rbot=99.0):
    """One channel, one river entry at base 100 m."""
    base = np.array([rbot + 1.0])
    s = StageToday(base=base, flow=np.array([flow]), depth=np.array([rating(flow)]), applied=np.array([applied]))
    d, ok = depth_today(base, np.array([rbot]), np.array([cond]), np.array([head]), np.array([0]), np.zeros(1), s)
    return d[0], ok[0]


def test_where_todays_exchange_is_yesterdays_the_depth_is_swatplus_own():
    d0 = rating(DAY)
    head = 100.0 + d0 + 0.01           # gaining: X = cond * 0.01 at SWAT+'s own depth
    d, ok = one(head, applied=5e5 * 0.01)
    assert ok and d == pytest.approx(d0, rel=1e-9)


def test_the_depth_is_the_ratings_root():
    for head, applied in ((100.6, -3e4), (100.2, 4e4), (99.5, 0.0)):
        d, _ = one(head, applied)
        x = 5e5 * (head - (100.0 + d))
        assert d == pytest.approx(float(rating(DAY - applied + x)), abs=1e-9)
    # a gain yesterday the channel carries today: with less today, its depth is lower than SWAT+'s
    d, _ = one(100.0 + rating(DAY), applied=4e4)
    assert d < rating(DAY)


def test_a_losing_channel_that_would_dry_takes_no_depth():
    d, ok = one(head=90.0, applied=0.0, flow=1000.0)   # loses cond x 1 m a day at no depth, against 1,000 m3
    assert ok and d == 0.0


def test_a_channel_without_flow_or_depth_keeps_swatplus_depth():
    base = np.array([100.0, 100.0])
    s = StageToday(base=base, flow=np.array([0.0, DAY]), depth=np.array([0.0, 0.0]), applied=np.zeros(2))
    d, ok = depth_today(base, base - 1, np.full(2, 100.0), np.full(2, 101.0), np.array([0, 1]), np.zeros(2), s)
    assert list(ok) == [False, False] and list(d) == [0.0, 0.0]


def test_the_upstream_change_goes_down_the_same_day():
    """a -> b: a's gain yesterday (in b's flow today) swapped for a's exchange today, none: b's depth falls too."""
    net = network(["a", "b"], {"a": [("b", 1.0)], "b": []}, ["a", "b"], np.array([0, 1]))
    base = np.array([100.0, 100.0])
    flow = np.array([DAY, 2 * DAY])
    s = StageToday(base=base, flow=flow, depth=rating(flow), applied=np.array([DAY, 0.0]))
    head = np.array([90.0, 90.0])
    cond = np.full(2, 1e-12)                                          # no exchange today to speak of
    d_alone, _ = depth_today(base, base - 1, cond, head, np.array([0, 1]), np.zeros(2), s)
    d, _ = depth_today(base, base - 1, cond, head, np.array([0, 1]), np.zeros(2), s, net)
    assert d_alone[1] == pytest.approx(float(rating(2 * DAY)), rel=1e-6)   # alone, b keeps its flow
    assert d[0] == pytest.approx(0.0, abs=1e-6)                              # a carried only its gain
    assert d[1] == pytest.approx(float(rating(DAY)), rel=1e-6)               # b loses a's gain with it


def test_the_routing_within_a_day():
    # a -> b -> c; d -> half to c, half to x (not coupled); e -> reservoir r1 -> c
    down = {"a": [("b", 1.0)], "b": [("c", 1.0)], "d": [("c", 0.5), ("x", 0.5)], "x": [], "e": [("r1", 1.0)],
            "r1": [("c", 1.0)], "c": []}
    n = network(["a", "b", "c", "d", "e"], down, ["a", "d", "e", "x", "b", "c"], np.arange(5), {"r1"})
    got = {(int(r), int(c)): float(f) for r, c, f in zip(n.rows, n.cols, n.share)}
    assert got == {(1, 0): 1.0, (2, 0): 1.0, (2, 1): 1.0, (2, 3): 0.5}   # nothing from e through the reservoir
    assert [sorted(c.tolist()) for c, *_ in n.levels] == [[0, 3, 4], [1], [2]]


# ---------- a toy of the coupling: three channels in a chain, each over an aquifer cell ----------

def toy(mode: str, days: int = 40, cond: float = 4e5):
    """Each channel has one river entry over its own aquifer cell (storage 2e6 m2, recharge 3e4 m3 a day), and runoff
    of its own (a storm on day 5). SWAT+'s day: each channel carries its runoff, its upstream's outflow and the
    exchange it was given (yesterday's MODFLOW 6 exchange; a loss no more than it carries, the rest owed), its depth on
    the rating. MODFLOW 6's day: each head implicit in its exchange, cond x (head - stage) to the stream, with the
    stage from SWAT+'s depth (yesterday's exchange in it) or ``depth_today`` iterated with the heads (today's), as
    the solve's callback does. Returns the exchange each day (m3, per channel) and the water's residual (m3)."""
    n, S, R = 3, 2e6, 3e4
    rbot = np.array([99.0, 98.0, 97.0])
    base = rbot + 1.0
    net = network(["c1", "c2", "c3"], {"c1": [("c2", 1.0)], "c2": [("c3", 1.0)], "c3": []}, ["c1", "c2", "c3"],
                  np.arange(n))
    h = base + 0.2
    h0 = h.copy()
    due = np.zeros(n)
    runoff_in = out_total = 0.0
    xs = []
    for t in range(days):
        runoff = np.full(n, 2e4) + (3e5 if t == 5 else 0.0)
        flow, applied = np.zeros(n), np.zeros(n)
        upstream = 0.0
        for c in range(n):  # SWAT+'s day, upstream first: yesterday's exchange into (or out of) each channel
            q = runoff[c] + upstream
            applied[c] = due[c] if due[c] >= 0 else -min(-due[c], q)
            flow[c] = q + applied[c]
            upstream = flow[c]
        owed = np.where(due < 0, applied - due, 0.0)            # a loss SWAT+ couldn't supply, carried
        runoff_in += runoff.sum()
        out_total += flow[-1]
        depth = rating(flow)

        def heads(stage, h=h):
            return (S * h + R + cond * stage) / (S + cond)    # S (h' - h) = R - X, X = cond (h' - stage)

        stage = base + depth
        if mode == "today":
            s = StageToday(base=base, flow=flow, depth=depth, applied=applied)
            for _ in range(200):                                # the solve's outer iterations with the callback
                d, _ = depth_today(base, rbot, np.full(n, cond), heads(stage), np.arange(n), np.zeros(n), s, net)
                new = base + d
                if np.max(np.abs(new - stage)) < 1e-11:
                    break
                stage = new
        h = heads(stage)
        x = cond * (h - stage)                                  # to the stream
        due = x - owed
        xs.append(x)
    # in: runoff and recharge; out: the outlet's flow, the aquifers' gain and the exchange still in transit
    residual = runoff_in + R * n * days - out_total - S * float(np.sum(h - h0)) - float(np.sum(due))
    return np.array(xs), residual


def flips(x):
    dx = np.diff(x.sum(axis=1))
    return int(np.sum(dx[1:] * dx[:-1] < 0))


def test_yesterdays_exchange_in_the_stage_swings_and_todays_does_not():
    x_y, res_y = toy("yesterday")
    x_t, res_t = toy("today")
    after = slice(5, 40)
    assert flips(x_y[after]) >= 20                  # a swing every day after the storm
    assert flips(x_t[after]) <= 2                   # down with the storm, and back
    assert np.abs(np.diff(x_y[6:], axis=0)).sum() > 10 * np.abs(np.diff(x_t[6:], axis=0)).sum()
    for r in (res_y, res_t):                        # the water closes either way
        assert abs(r) < 1e-6 * 3e4 * 3 * 40


def test_with_a_weak_link_the_two_agree():
    x_y, _ = toy("yesterday", cond=100.0)
    x_t, _ = toy("today", cond=100.0)
    assert np.max(np.abs(x_y - x_t)) < 0.01 * np.max(np.abs(x_y))


# ---------- the config ----------

def _cfg(**rivers):
    cfg = C.load(ROOT / "examples" / "synthetic" / "two_way.toml")
    cfg.rivers = {"package": "riv", "map": "all:cha01", "stage": "surface_depth", "bed_thickness": 1.0, **rivers}
    return cfg


@pytest.mark.parametrize("rivers, match", [
    ({"exchange_in_stage": "tomorrow"}, "exchange_in_stage is one of"),
    ({"exchange_in_stage": "today", "rating_exponent": 0}, "rating_exponent is a power"),
    ({"exchange_in_stage": "today", "rating_exponent": 1.5}, "rating_exponent is a power"),
    ({"rating_exponent": 0.5}, "rating_exponent is for exchange_in_stage"),
    ({"exchange_in_stage": "today", "stage": "fixed"}, "needs the stage from SWAT\\+'s depth"),
    ({"exchange_in_stage": "today", "stage_floor": "floor"}, "doesn't take a stage_floor"),
    ({"exchange_in_stage": "today", "package": "riv_other"}, "\\[exchange\\] package is \\[rivers\\] package"),
])
def test_the_config_is_checked(rivers, match):
    with pytest.raises(ValueError, match=match):
        Basin._check_stage_today(None, _cfg(**rivers))


def test_yesterday_is_the_default():
    assert Basin._check_stage_today(None, _cfg()) is False
    assert Basin._check_stage_today(None, _cfg(exchange_in_stage="yesterday")) is False
    assert Basin._check_stage_today(None, _cfg(exchange_in_stage="today", rating_exponent=1)) is True


def _two_way(run, days, **rivers):
    """The synthetic two-way example with the stage from SWAT+'s depth, run for ``days``."""
    from conftest import RUNS

    from basinledger.coupling import swatplus as S
    if not S.has_groundwater_exchange():
        pytest.skip("needs swatplus-bmi 0.2.0 (channel depth)")
    cfg = C.load(ROOT / "examples" / "synthetic" / "two_way.toml")
    cfg.run_folder = RUNS
    cfg.rivers = {"package": "riv", "map": "all:cha01", "stage": "surface_depth", "bed_thickness": 1.0, **rivers}
    b = Basin(cfg, run=run, days=days)
    stages = []
    for _ in range(days):
        b.step()
        stages.append(float(b.mf6.get("STAGE", "GWF", "RIV")[0]))
    rbot = float(b.mf6.get("RBOT", "GWF", "RIV")[0])
    t, link = b.ledger.table(), b.link_report()
    b.finalize()
    return t, link, np.array(stages), rbot


def test_yesterday_said_is_the_same_run(swatplus):
    """``exchange_in_stage = "yesterday"`` is the default: the same ledger, number for number."""
    a, *_ = _two_way("stage-yesterday-default", 120)
    b, *_ = _two_way("stage-yesterday-said", 120, exchange_in_stage="yesterday")
    assert a.keys() == b.keys()
    for k in a:
        np.testing.assert_array_equal(np.asarray(a[k]), np.asarray(b[k]), err_msg=k)


def test_today_in_a_swatplus_run(swatplus):
    """With SWAT+: every day closes (the run stops otherwise), the link conserves, and the stage set is RBOT + the bed
    + the depth solved, less any lowering for the supply, to the stage tolerance (a stage moves only by more)."""
    days = 365
    t, link, st, rbot = _two_way("stage-today", days, exchange_in_stage="today")
    assert abs(link["residual_m3"]) <= 1e-6 * max(link["exchanged_m3"], 1.0)
    d = np.asarray(t["exchange:cha01:stage_depth_m"], dtype=float)
    low = np.nan_to_num(np.asarray(t.get("exchange:cha01:stage_lowered_m", np.zeros(days)), dtype=float))
    assert np.isfinite(d).all() and (d >= 0).all()
    np.testing.assert_allclose(st, rbot + 1.0 + d - low, rtol=0, atol=STAGE_TOLERANCE_M)
    assert (np.asarray(t["exchange:cha01:due"]) != 0).sum() > 100

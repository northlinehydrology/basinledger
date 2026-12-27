"""Intakes at low flow (docs/design/flow-by-and-storage.md): a permit's flow-by, a system switching to its reservoir
down to a floor, a refill pump under its own minimum, and a same-day release from storage for the intake below it.

The rules by construction first (falling flows given by hand), then a run on Osu_1hru with SWAT+: a reservoir, res01,
below its channel, cha01. The town draws from the channel and the reservoir; a pump fills the reservoir from the
channel; a release from the reservoir goes back into the channel the same day. Every day's ledger closes (Basin.step
raises otherwise), and a restart matches bit for bit."""

from __future__ import annotations

import datetime as dt
import importlib.util

import numpy as np
import pytest
from conftest import ROOT, RUNS

from basinledger import rules as R
from basinledger.ledger import Ledger

DAY = 86400.0
INTAKE, FILL = "swat:place_of_use:intake", "swat:place_of_use:fill"


# ---------- the rules by construction ----------

def _state(day, above, memory=None, wanted=None, sent=None, sending=None, date=dt.date(2002, 8, 1)):
    return R.State(day=day, flows={"c": above}, head_at=None, memory=memory if memory is not None else {},
                   flow_above={"c": above}, wanted=wanted or {}, sent=sent or {}, sending=sending or {}, date=date,
                   capacities={"rel": 1.0}, volumes={"res": 5e5}, pools={"res": 1e6})


def _flow_by(st, **kw):
    args = dict(routes=[{"route": INTAKE}], minimum=1.0, channel="c", name="p")
    args.update(kw)
    return R.flow_by(st, **args)


def test_minimum_forms_and_variances():
    aug = dt.date(2002, 8, 15)
    assert R.minimum_on(1.5, aug) == 1.5
    assert R.minimum_on([float(m) for m in range(1, 13)], aug) == 8.0
    assert R.minimum_on({"share": 0.3, "of": 45.0}, aug) == pytest.approx(13.5)
    v = [{"from": "2002-08-30", "to": "2002-12-31", "minimum": 0.3}]
    assert R.minimum_on(1.5, aug, v) == 1.5
    assert R.minimum_on(1.5, dt.date(2002, 8, 30), v) == 0.3   # both days in
    assert R.minimum_on(1.5, dt.date(2002, 12, 31), v) == 0.3
    assert R.minimum_on(1.5, dt.date(2003, 1, 1), v) == 1.5


def test_flow_by_draws_only_the_flow_above_the_minimum_as_the_river_falls():
    mem = {}
    # the first day: nothing to decide from, no cap
    assert _flow_by(_state(0, 5.0, mem)) == {}
    # the river falls 5 -> 4 -> 3 -> 2: the recession forecast carries the last day's rate on
    got = []
    for d, q in enumerate([5.0, 4.0, 3.0, 2.0, 2.0, 2.5], 1):
        got.append(_flow_by(_state(d, q, mem))[f"route:{INTAKE}"]["limit"])
    expect = [5.0 - 1, 4 * 4 / 5 - 1, 3 * 3 / 4 - 1, 2 * 2 / 3 - 1, 2.0 - 1, 2.5 - 1]  # a rise is held flat, never up
    np.testing.assert_allclose(got, expect)
    # persistence: as yesterday
    mem = {}
    _flow_by(_state(1, 5.0, mem), forecast="persistence")
    assert _flow_by(_state(2, 4.0, mem), forecast="persistence")[f"route:{INTAKE}"]["limit"] == 3.0
    # below the minimum, nothing
    assert _flow_by(_state(3, 0.6, {}))[f"route:{INTAKE}"]["limit"] == 0.0
    # a declared drought's variance lowers the minimum on its days
    v = [{"from": dt.date(2002, 8, 1), "to": dt.date(2002, 8, 31), "minimum": 0.25}]
    assert _flow_by(_state(3, 0.6, {}), variances=v)[f"route:{INTAKE}"]["limit"] == pytest.approx(0.35)


def test_a_junior_route_takes_only_after_the_senior_and_above_its_own_minimum():
    routes = [{"route": INTAKE}, {"route": FILL, "minimum": 3.0}]
    # the senior asked 0.5 yesterday: the junior may take what is left above its own, higher minimum
    st = _state(2, 5.0, {}, wanted={f"p:{INTAKE}": 0.5})
    out = _flow_by(st, routes=routes)
    assert out[f"route:{INTAKE}"]["limit"] == 4.0
    assert out[f"route:{FILL}"]["limit"] == pytest.approx(5.0 - 3.0 - 0.5)
    # no wanted yet: the senior's whole allowance is counted
    out = _flow_by(_state(2, 5.0, {}), routes=routes)
    assert out[f"route:{FILL}"]["limit"] == 0.0
    # a junior's minimum below the rule's is the rule's
    out = _flow_by(_state(2, 5.0, {}, wanted={f"p:{INTAKE}": 0.0}), routes=[{"route": INTAKE},
                                                                             {"route": FILL, "minimum": 0.2}])
    assert out[f"route:{FILL}"]["limit"] == 4.0


def test_a_supporting_release_counts_today_and_is_sized_to_the_natural_flow():
    # yesterday 1.2 m3 s-1 above the intake, 0.5 of it the release's: the natural flow was 0.7
    mem = {}
    st = _state(2, 1.2, mem, sent={"rel": 0.5 * DAY}, sending={"rel": 0.6 * DAY})
    out = _flow_by(st, supported_by=["rel"], forecast="persistence")
    assert st.notes["p"]["natural"] == pytest.approx(0.7)
    assert out[f"route:{INTAKE}"]["limit"] == pytest.approx(0.7 + 0.6 - 1.0)  # today's release counted
    # the release: the minimum and the intake's wanted draw, over the natural flow, with a margin
    st.flowby = {"p": {"minimum": 1.0, "wanted": 0.4, "natural": 0.7}}
    assert R.release(st, transfer="rel", support="p", margin=0.1)["transfer:rel"]["rate"] == pytest.approx(0.77)
    st.flowby = {"p": {"minimum": 1.0, "wanted": 0.4, "natural": 2.0}}
    assert R.release(st, transfer="rel", support="p")["transfer:rel"]["rate"] == 0.0
    st.flowby = {"p": {"minimum": 1.0, "wanted": 5.0, "natural": 0.0}}
    assert R.release(st, transfer="rel", support="p")["transfer:rel"]["rate"] == 1.0  # its capacity
    st.flowby = {"p": {"minimum": 1.0, "wanted": 5.0, "natural": 0.0}}
    assert R.release(st, transfer="rel", support="p", reservoir="res", keep=0.45)["transfer:rel"]["rate"] == \
        pytest.approx(5e4 / DAY)  # what the reservoir holds above its keep


def test_the_rules_settings_refused():
    ok = {"routes": [{"route": INTAKE}], "minimum": 1.0}
    R.check("flow_by", ok, "t")
    for bad in ({"routes": [{"route": INTAKE}]}, {**ok, "minimum": -1}, {**ok, "minimum": [1.0] * 11},
                {**ok, "minimum": {"share": 0.3}}, {**ok, "routes": []}, {**ok, "routes": [{"route": "well:w"}]},
                {**ok, "routes": [{"route": INTAKE}, {"route": INTAKE}]}, {**ok, "forecast": "trend"},
                {**ok, "variances": [{"from": "2002-09-01", "to": "2002-08-01", "minimum": 0.1}]},
                {**ok, "variances": [{"from": "2002-08-01", "minimum": 0.1}]}, {**ok, "extra": 1}):
        with pytest.raises(ValueError):
            R.check("flow_by", bad, "t")
    R.check("release", {"transfer": "t", "support": "p", "margin": 0.1, "reservoir": "r", "keep": 0.2}, "t")
    for bad in ({"transfer": "t", "support": "p", "channel": "c"}, {"transfer": "t", "channel": "c"},
                {"transfer": "t", "support": "p", "margin": -0.1}, {"transfer": "t", "channel": "c", "below": 1,
                                                                    "margin": 0.1}):
        with pytest.raises(ValueError):
            R.check("release", bad, "t")


class _Router:
    def __init__(self):
        self.req = {}

    def request(self, route, m3):
        self.req[route] = self.req.get(route, 0.0) + m3


def test_a_same_day_transfer_sends_what_it_takes_and_owes_what_it_couldnt():
    from basinledger.operations import Transfer
    L = Ledger()
    tr = Transfer("rel", "swat:place_of_use:out", "swat:point_source:back", 1.0, timing="same_day")
    tr.declare(L)
    out = "route:swat:place_of_use:out:"
    for rate, gives in ((0.5, 1.0), (0.5, 0.6), (0.2, 1.0), (0.0, 1.0)):  # the intake gives a share of what it asked
        rt = _Router()
        assert tr.sending(rate) == rate * DAY
        tr.before(L, rt, rate)
        asked = rt.req["swat:place_of_use:out"]
        assert rt.req["swat:point_source:back"] == rate * DAY  # into the channel today
        L.enter(out + "requested", asked)
        L.enter(out + "delivered", asked * gives)
        tr.after_surface(L)
        L.close_day()
    t = L.table()
    k = "transfer:rel:"
    np.testing.assert_allclose(t[k + "owed"], [0.0, 0.4 * 0.5 * DAY, 0.0, 0.0], atol=1e-6)
    np.testing.assert_allclose(t[k + "owed_before"], [0.0, 0.0, 0.2 * DAY, 0.0], atol=1e-6)
    np.testing.assert_allclose(t[k + "requested"], [0.5 * DAY, 0.5 * DAY, 0.4 * DAY, 0.0], atol=1e-6)
    # over the days, what went into the channel is what came out of the reservoir, less what is still owed
    assert t[k + "sent"].sum() == pytest.approx(t[k + "delivered"].sum() + tr.owed)


def test_a_system_moves_what_was_held_back_to_its_fallback_down_to_what_the_floor_leaves():
    from basinledger.chain import UtilityChain
    c = UtilityChain.from_config({
        "name": "town", "outfall": "offsite:town",
        "sources": [{"route": "swat:place_of_use:river", "share": 0.8, "fallback": "swat:place_of_use:lake"},
                    {"route": "swat:place_of_use:lake", "share": 0.2, "floor": 0.3}],
        "customers": [{"name": "homes", "demand": 1.0, "consumed": 1.0}]})
    c.tracked = True
    L = Ledger()
    c.declare(L)
    k = "utility:town:"
    day = dt.date(2002, 8, 1)
    for caps, river_gives in (({}, 1.0), ({"swat:place_of_use:river": 0.5}, 1.0),
                              ({"swat:place_of_use:river": 0.5, "swat:place_of_use:lake": 0.4}, 1.0),
                              ({"swat:place_of_use:river": 0.0, "swat:place_of_use:lake": 0.0}, 1.0),
                              ({}, 0.5)):
        c.caps = caps
        req = c.plan(L, day, {"town": c})
        for r, v in req.items():
            if r.startswith("swat:"):
                L.enter(f"route:{r}:requested", v)
                L.enter(f"route:{r}:delivered", v * (river_gives if "river" in r else 1.0))
        c.share(L, {"town": c})
        c.settle(L)
        L.close_day()
    t = L.table()
    river, lake = k + "source:swat:place_of_use:river:", k + "source:swat:place_of_use:lake:"
    # one day each: no cap; the river capped, the lake takes on all of it; the lake capped too, it takes what it can;
    # both shut, nothing asked; the river short on its own (a shortfall, not a hold-back)
    np.testing.assert_allclose(t[river + "requested"] / DAY, [0.8, 0.5, 0.5, 0.0, 0.8])
    np.testing.assert_allclose(t[river + "held_back"] / DAY, [0.0, 0.3, 0.3, 0.8, 0.0])
    np.testing.assert_allclose(t[river + "fallback"] / DAY, [0.0, 0.3, 0.2, 0.0, 0.0])
    np.testing.assert_allclose(t[river + "not_moved"] / DAY, [0.0, 0.0, 0.1, 0.8, 0.0], atol=1e-12)
    np.testing.assert_allclose(t[lake + "requested"] / DAY, [0.2, 0.5, 0.4, 0.0, 0.2])
    np.testing.assert_allclose(t[k + "unasked"] / DAY, [0.0, 0.0, 0.1, 1.0, 0.0], atol=1e-12)
    np.testing.assert_allclose(t[k + "sources_short"] / DAY, [0.0, 0.0, 0.0, 0.0, 0.4])
    np.testing.assert_allclose(t[k + "unmet"] / DAY, [0.0, 0.0, 0.1, 1.0, 0.4], atol=1e-12)


def test_a_reported_user_held_back_reports_unmet():
    from basinledger.users import WaterUser
    p = RUNS / "flow_by_user"
    p.mkdir(parents=True, exist_ok=True)
    (p / "s.csv").write_text("date,withdrawal_m3,consumption_m3,return_m3\n2002-08-01,1000,600,400\n"
                             "2002-08-02,1000,600,400\n")
    (p / "u.toml").write_text('series = "s.csv"\nstart = "2002-08-01"\n')
    from basinledger.generic import ReportedUser
    wu = WaterUser("u", ReportedUser(), str(p / "u.toml"))
    assert "unmet" in wu.var and "limit" in wu.control_vars
    a = wu.advance_day(0)
    assert (a.withdrawal, a.unmet) == pytest.approx((1000.0, 0.0))
    wu.set_controls(limit=250.0 / DAY)
    b = wu.advance_day(1)
    assert (b.withdrawal, b.consumption, b.returned, b.unmet) == pytest.approx((250.0, 150.0, 100.0, 750.0))


# ---------- on Osu_1hru with SWAT+ ----------

DAYS, SAVE = 240, 120
MINIMUM, FILL_MINIMUM, FLOOR, KEEP = 0.003, 0.008, 0.3, 0.2


def _config(tmp, swatplus, *, timing="same_day", support=True):
    """res01 below cha01: the town draws 0.8 of its water from the channel (a permit's minimum, MINIMUM), the rest from
    the reservoir, and what the flow-by holds back from the reservoir, down to its floor; a pump refills the reservoir
    from the channel above its own minimum and below full pool; a release from the reservoir into the channel keeps the
    intake supplied, the same day."""
    from basinledger import config as C
    spec = importlib.util.spec_from_file_location("existing", ROOT / "examples" / "synthetic" / "existing.py")
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)
    cfg = C.load(ROOT / "examples" / "synthetic" / "surface.toml")
    cfg.run_folder = RUNS
    cfg.swat_project = ex.reservoir_project(tmp / "osu_res", swatplus)
    cfg.places_of_use = [("intake", "cha01"), ("fill", "cha01"), ("resout", "res:res01"), ("relout", "res:res01")]
    cfg.point_sources = [("fillin", "res:res01"), ("relin", "cha01")]
    cfg.users = []
    cfg.utilities = [{"name": "town", "outfall": "offsite:town", "sources": [
        {"route": INTAKE, "share": 0.8, "fallback": "swat:place_of_use:resout"},
        {"route": "swat:place_of_use:resout", "share": 0.2, "floor": FLOOR}],
        "customers": [{"name": "homes", "demand": 0.002, "consumed": 1.0}]}]
    cfg.transfers = [{"name": "fill", "from": FILL, "to": "swat:point_source:fillin", "capacity": 0.004},
                     {"name": "support", "from": "swat:place_of_use:relout", "to": "swat:point_source:relin",
                      "capacity": 0.002, "timing": timing}]
    cfg.rules = [{"name": "permit", "kind": "flow_by", "minimum": MINIMUM,
                  "routes": [{"route": INTAKE}, {"route": FILL, "minimum": FILL_MINIMUM}]},
                 {"name": "fill", "kind": "pumped_storage", "transfer": "fill", "channel": "cha01", "above": 0.0,
                  "reservoir": "res01", "below": 1.0}]
    if support:
        cfg.rules.append({"name": "support", "kind": "release", "transfer": "support", "support": "permit",
                          "reservoir": "res01", "keep": KEEP})
    return cfg


@pytest.mark.slow
def test_the_draw_the_switch_the_refill_and_the_release_on_osu(swatplus, tmp_path):
    from basinledger.coupling import lakes as LK
    from basinledger.coupling import swatplus as S
    from basinledger.driver import Basin
    b = Basin(_config(tmp_path, swatplus), run="flowby", days=DAYS)
    q, vol = [], []
    for d in range(DAYS):
        b.step()  # every day's ledger closes, or this raises
        q.append(float(b.sw.get(S.QOUT)[0]))
        vol.append(float(b.sw.get(LK.VOLUME)[0]))
        if d == SAVE - 1:
            b.save(tmp_path / "state")
    b.check_transfers()
    t = b.ledger.table()
    b.finalize()
    q, vol = np.array(q), np.array(vol)
    k, u = "flowby:permit:", "utility:town:"
    tiny = 1e-6 * DAY * 1e-3

    # the draw: never more than the day's allowance; held back on some days, not on others; and what the town
    # wanted of the river is what it drew, what was held back and what the channel couldn't give
    allowed = t[k + f"allowance:{INTAKE}"][1:]
    assert np.isnan(t[k + f"allowance:{INTAKE}"][0])   # the first day: no cap
    assert (t[f"route:{INTAKE}:requested"][1:] <= allowed * (1 + 1e-9) + 1e-9).all()
    held = t[k + f"held_back:{INTAKE}"]
    assert (held > tiny).sum() > 20 and (held <= tiny).sum() > 20
    np.testing.assert_allclose(t[k + f"wanted:{INTAKE}"], t[k + f"drawn:{INTAKE}"] + held + t[k + f"short:{INTAKE}"],
                               rtol=1e-6, atol=1e-3)
    np.testing.assert_allclose(t[k + f"wanted:{INTAKE}"], 0.8 * 0.002 * DAY, rtol=1e-12)
    active = t["rule:permit:active"] == 1
    assert (active == ((held > 1e-9 * 0.8 * 0.002 * DAY) | (t["transfer:fill:held_back"] > 1e-9 * 0.004 * DAY))).all()
    # the allowance is the forecast flow above the intake less the minimum (the release counted today)
    np.testing.assert_allclose(allowed, np.clip(t[k + "forecast"][1:] + t[k + "released"][1:] - MINIMUM * DAY, 0,
                                                None), rtol=1e-9, atol=1e-9)
    # how far the draws took the channel below its minimum: the forecast's error, measured after the day
    left = q * DAY
    above = left + sum(t[f"route:swat:place_of_use:{p}:delivered"] for p in ("intake", "fill"))
    drawn = t[f"route:{INTAKE}:delivered"]
    np.testing.assert_allclose(t[k + f"below_minimum:{INTAKE}"],
                               np.minimum(drawn, np.clip(MINIMUM * DAY - (above - drawn), 0, None)), atol=1e-6)
    np.testing.assert_allclose(t[k + "flow_left"], left, rtol=1e-12)

    # the switch: what the flow-by held back is asked of the reservoir, up to what it holds above its floor
    river, res = u + f"source:{INTAKE}:", u + "source:swat:place_of_use:resout:"
    np.testing.assert_allclose(t[river + "held_back"], held, rtol=1e-12, atol=1e-9)
    room = t[res + "above_floor"]
    np.testing.assert_allclose(room[1:], np.clip(vol[:-1] - FLOOR * 1e4, 0, None), rtol=1e-6, atol=1e-6)
    np.testing.assert_allclose(t[river + "fallback"], np.clip(np.minimum(held, room - 0.2 * 0.002 * DAY), 0, None),
                               rtol=1e-9, atol=1e-6)
    np.testing.assert_allclose(t[res + "requested"], np.minimum(0.2 * 0.002 * DAY + held, np.maximum(room, 0)),
                               rtol=1e-9, atol=1e-6)
    assert (t[river + "fallback"] > tiny).sum() > 20
    assert (t[u + "unasked"] > tiny).sum() > 0   # some days the reservoir is at its floor too
    np.testing.assert_allclose(t[u + "shortfall"], t[u + "unasked"] + t[u + "sources_short"], rtol=1e-6, atol=1e-3)

    # the refill: the pump only on days its own allowance (above its higher minimum, after the town) let it
    fill_allowed = t[k + f"allowance:{FILL}"]
    assert (t["route:" + FILL + ":requested"][1:] <= fill_allowed[1:] * (1 + 1e-9) + 1e-9).all()
    assert (t["transfer:fill:rate"] > 0).sum() > 3
    assert (t["transfer:fill:held_back"] > tiny).sum() > 3
    np.testing.assert_allclose(t["transfer:fill:wanted"], t["transfer:fill:requested"] + t["transfer:fill:held_back"])

    # the release: into the channel the day it leaves the reservoir, never below its keep, owing nothing to speak of
    rel = t["transfer:support:rate"]
    assert (rel > 0).sum() > 20
    np.testing.assert_allclose(t["route:swat:point_source:relin:delivered"], t["transfer:support:sent"], rtol=1e-6,
                               atol=1e-3)
    np.testing.assert_allclose(t["transfer:support:sent"], rel * DAY, rtol=1e-12)
    assert (rel[1:] * DAY <= np.clip(vol[:-1] - KEEP * 1e4, 0, None) * (1 + 1e-6) + 1e-6).all()
    assert t["transfer:support:owed"].max() < 1e-3
    assert rel[0] == 0
    np.testing.assert_allclose(t[k + "released"][1:], rel[1:] * DAY, rtol=1e-12)   # the flow-by counted it today

    # a restart carries the rules' memory, the held and owed water: the same days, bit for bit
    c = Basin(_config(tmp_path / "again", swatplus), run="flowby-restart", days=DAYS, restart=tmp_path / "state")
    c.run()
    tc = c.ledger.table()
    c.finalize()
    for a in [a for a in t if a.startswith(("flowby:", "transfer:", "utility:town:", "route:", "rule:"))]:
        assert np.array_equal(t[a], tc[a], equal_nan=True), a


@pytest.mark.slow
def test_without_the_release_the_reservoir_and_the_town_carry_the_drought(swatplus, tmp_path):
    """The same run with no release: the town is held back more often, and unmet more."""
    from basinledger.driver import Basin
    tables = []
    for support in (True, False):
        b = Basin(_config(tmp_path / str(support), swatplus, support=support), run=f"flowby-{support}", days=DAYS)
        b.run()
        tables.append(b.ledger.table())
        b.finalize()
    held = [np.nansum(t[f"flowby:permit:held_back:{INTAKE}"]) for t in tables]
    assert held[1] > held[0]


@pytest.mark.slow
def test_a_replay_holds_the_recorded_caps(swatplus, tmp_path):
    """A replay record carries each day's caps on the town's sources (the flow-by's and the floor's), and the replay
    plans the town on them: its water and the routes are the recorded run's, bit for bit."""
    import warnings
    from basinledger.driver import Basin
    tables = []
    for name, record in (("flowby-record", True), ("flowby-replay", False)):
        cfg = _config(tmp_path, swatplus, timing="next_day", support=False)
        if record:
            cfg.replay_record, cfg.replay_precision = RUNS / "record-flowby", "float64"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            b = Basin(cfg, run=name, days=SAVE, **({} if record else {"replay": RUNS / "record-flowby"}))
        b.run()
        tables.append(b.ledger.table())
        b.finalize()
    t, r = tables
    assert np.nansum(t[f"utility:town:source:{INTAKE}:fallback"]) > 0
    for a in [a for a in t if a.startswith(("utility:town:", "transfer:", "route:")) and a in r]:
        assert np.array_equal(t[a], r[a], equal_nan=True), a


def test_refused_at_the_start(swatplus, tmp_path):
    from basinledger.driver import Basin

    def refused(change, match):
        cfg = _config(tmp_path / str(abs(hash(match))), swatplus)
        change(cfg)
        with pytest.raises((ValueError, KeyError, NotImplementedError), match=match):
            Basin(cfg, run="flowby-refused", days=2)

    def on_reservoir(cfg):
        cfg.rules[0]["routes"] = [{"route": "swat:place_of_use:resout"}]
    refused(on_reservoir, "takes from a reservoir")

    def unknown(cfg):
        cfg.rules[0]["routes"] = [{"route": "swat:place_of_use:nowhere"}]
    refused(unknown, "isn't a SWAT\\+ place of use")

    def two_parties(cfg):
        cfg.transfers[0]["from"] = INTAKE
    refused(two_parties, "several parties sharing a route")

    def same_day_from_a_channel(cfg):
        cfg.transfers[0]["timing"] = "same_day"
    refused(same_day_from_a_channel, "same_day")

    def support_nothing(cfg):
        cfg.rules[2]["support"] = "nobody"
    refused(support_nothing, "isn't a flow_by rule")

    def twice(cfg):
        cfg.rules.append({"name": "again", "kind": "flow_by", "minimum": 1.0, "routes": [{"route": INTAKE}]})
    refused(twice, "is under flow_by")

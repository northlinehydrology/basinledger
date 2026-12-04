"""Stream temperature during the run (temperature.Stepper; round T1 of the power design, Dec 3, 2026).

The reach heat balance runs each day after MODFLOW 6 from the models' values in memory: the HRUs' runoff, lateral
flow and snowmelt (swatplus-bmi 0.20.0) summed to routing units, the channels' flows, the gages' records and the day's
ledger. ``stream_temperature`` computes the same after the run from SWAT+'s printed files. Both call ``reach_day``.

Parity, without a tolerance on temperature (Dec 3, 2026): the two differ only where SWAT+'s printed files round what
it holds in memory. ``lsunit_wb`` prints mm to 3 decimals (``f12.3``) and ``channel_sd`` 4 significant digits. On a
nearly dry day that matters: on the two-way run's 2010-02-24 the channel takes 5.6e-7 m3/s, the unit's runoff of
0.00048 mm prints as 0.000, and 0.048 m3 of runoff at 3.4 C moves the reach 0.18 C. So the test holds:
1. every input that isn't printed (groundwater, seepage, returns, groundwater's temperature) identical, the air
   temperature lags and the weather to SWAT+'s 4-byte records, and the printed ones within half a unit of the last
   digit printed;
2. with the printed ``lsunit_wb`` and ``channel_sd`` values in place of memory's, the stepper's inputs give the
   after-run temperatures to 1e-5 C (measured: 1.4e-6, from the gage files' decimals against the 4-byte records).
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import math
import warnings
from decimal import Decimal

import numpy as np
import pytest

import basinledger.temperature as T
from basinledger import config as C
from basinledger.driver import Basin
from conftest import ROOT, RUNS

pytestmark = pytest.mark.slow

DAYS = 730
FLOAT32 = 2.0 ** -23


def config(example, **outputs):
    cfg = C.load(ROOT / "examples" / "synthetic" / example)
    cfg.run_folder = RUNS
    cfg.outputs = dict(cfg.outputs, temperature=True, **outputs)
    return cfg


def run(cfg, tag, days=DAYS):
    b = Basin(cfg, run=tag, days=days)
    b.run()
    b.write_outputs()
    out = b.stream_temperature.result(), b.ledger.table(), b.series
    b.finalize()
    return out


def printed(path, cols):
    """{date: {name: {column: the printed text}}} from a SWAT+ daily file."""
    lines = path.read_text().splitlines()
    head = lines[1].split()
    out = {}
    for ln in lines[3:]:
        f = ln.split()
        if not f or not f[0].isdigit():
            continue
        d = dt.date(int(f[3]), 1, 1) + dt.timedelta(days=int(f[0]) - 1)
        out.setdefault(d, {})[f[head.index("name")]] = {c: f[head.index(c)] for c in cols}
    return out


def within_print(got: float, text: str) -> bool:
    """``got`` rounds to the printed number: within half a unit of its last digit (and SWAT+'s 4-byte sums)."""
    d = Decimal(text)
    half = Decimal(1).scaleb(d.as_tuple().exponent) / 2
    return abs(Decimal(got) - d) <= half * Decimal("1.0001") + abs(d) * Decimal("1e-6")


@pytest.fixture(scope="module", params=["two_way.toml", "surface.toml"])
def parity(request, swatplus):
    """The example run with stream temperature on, then the after-run module on its files; ``reach_day``'s inputs
    and temperatures from both, day by day."""
    example = request.param
    tag = "temperature-in-run-" + example.split(".")[0]
    seen = {"in": {}, "after": {}}
    who = ["in"]
    plain = T.reach_day

    def spy(R, coef, d, weather, tave_on, t_gw, lat, flow, lsu_day, gw, seep, returns):
        out = plain(R, coef, d, weather, tave_on, t_gw, lat, flow, lsu_day, gw, seep, returns)
        seen[who[0]][d] = {"weather": weather, "t_gw": dict(t_gw), "flow": flow, "lsu": lsu_day, "gw": dict(gw),
                           "seep": dict(seep), "returns": dict(returns), "lat": lat,
                           "lags": {s: [f(d - dt.timedelta(days=k)) for k in range(10)] for s, f in tave_on.items()},
                           "T": {c: r["t_out"] for c, (r, _) in out.items()},
                           "sources": {c: p for c, (_, p) in out.items()}}
        return out
    mp = pytest.MonkeyPatch()
    mp.setattr(T, "reach_day", spy)
    try:
        inrun, ledger, series = run(config(example), tag)
        who[0] = "after"
        after = T.stream_temperature(RUNS / tag)
    finally:
        mp.undo()
    return {"example": example, "tag": tag, "inrun": inrun, "ledger": ledger, "series": series, "after": after,
            "seen": seen}


def test_same_days_and_channels(parity):
    inrun, after = parity["inrun"], parity["after"]
    assert inrun["dates"] == after["dates"] and inrun["channels"] == after["channels"]
    assert np.isfinite(inrun["temperature"]).all() and inrun["temperature"].shape == (DAYS, len(inrun["channels"]))


def test_inputs_match_the_printed_files(parity):
    """What isn't printed is identical; what is, is within the printed rounding."""
    swat = RUNS / parity["tag"] / "swatplus"
    lsu_txt = printed(swat / "lsunit_wb_day.txt", T.LSU_COLUMNS)
    cha_txt = printed(swat / "channel_sd_day.txt", ["flo_in", "flo_out"])
    seen = parity["seen"]
    for d, x in seen["in"].items():
        a = seen["after"][d]
        def booked(m):  # the ledger's accounts by channel; a channel with no account is 0 in both
            return {c: v for c, v in m.items() if v}
        assert x["t_gw"] == a["t_gw"] and set(x["returns"]) == set(a["returns"])
        assert x["returns"] == a["returns"]  # (m3, m3 C stated, m3 the heat is for), all finite
        assert all(np.isfinite(v).all() for v in x["returns"].values())
        assert booked(x["gw"]) == booked(a["gw"]) and booked(x["seep"]) == booked(a["seep"])
        for st, lags in x["lags"].items():  # the history the stepper keeps, against the gage files
            for g, f in zip(lags, a["lags"][st]):
                assert (g is None) == (f is None) and (g is None or abs(g - f) <= 4 * FLOAT32 * max(abs(f), 1.0))
        for st, w in x["weather"].items():
            for k, v in w.items():
                assert abs(v - a["weather"][st][k]) <= 4 * FLOAT32 * max(abs(a["weather"][st][k]), 1.0), (d, k)
        for u, cols in x["lsu"].items():
            for k, v in cols.items():
                assert within_print(v, lsu_txt[d][u][k]), (d, u, k, v, lsu_txt[d][u][k])
        for c, (q_in, q_out) in x["flow"].items():
            assert within_print(q_in, cha_txt[d][c]["flo_in"]) and within_print(q_out, cha_txt[d][c]["flo_out"])


def _lags_on(d, lags):
    """The captured air temperatures (day ``d`` and the 9 before it) as the lookup ``reach_day`` takes."""
    def on(day):
        k = (d - day).days
        return lags[k] if 0 <= k < len(lags) else None
    return on


def test_in_run_equals_after_run_with_the_printed_values(parity):
    """The stepper's own inputs, with the printed lsunit_wb and channel_sd values in their place, give the after-run
    module's temperatures: every difference between the two is the files' rounding."""
    R = T.reaches(RUNS / parity["tag"] / "swatplus")
    seen = parity["seen"]
    worst = 0.0
    for d, x in seen["in"].items():
        a = seen["after"][d]
        hist = {s: _lags_on(d, v) for s, v in x["lags"].items()}
        r = T.reach_day(R, T.Coefficients(), d, x["weather"], hist, x["t_gw"], x["lat"], a["flow"], a["lsu"], x["gw"],
                        x["seep"], x["returns"])
        for c, (rr, _) in r.items():
            worst = max(worst, abs(rr["t_out"] - a["T"][c]))
    assert worst <= 1e-5


def test_the_difference_is_reported(parity):
    """The raw difference, for the record (two-way: 0.18 C on one nearly dry day, under 0.001 C on 707 of 730 days;
    surface: 0.00045 C at most)."""
    d = np.abs(parity["inrun"]["temperature"] - parity["after"]["temperature"])
    bound = {"two_way.toml": 0.2, "surface.toml": 0.001}[parity["example"]]
    assert d.max() <= bound


def test_heat_closes_in_the_ledger(parity):
    """The reaches' heat terms, booked every day, close (the ledger's pair checked each day; here over the run)."""
    t = parity["ledger"]
    k = "temperature:reaches:"
    np.testing.assert_allclose(t[k + "in_J"] + t[k + "exchanged_J"] + t[k + "floor_J"], t[k + "out_J"], rtol=1e-9)
    assert (t[k + "out_J"] > 0).all()


def test_outputs(parity):
    """temperature.csv holds every channel each day; series.csv the output channels'."""
    tag, inrun, series = parity["tag"], parity["inrun"], parity["series"]
    with open(RUNS / tag / "outputs" / "temperature.csv", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0] == ["date", *inrun["channels"]] and len(rows) == DAYS + 1
    np.testing.assert_allclose(np.array([[float(v) for v in r[1:]] for r in rows[1:]]), inrun["temperature"],
                               atol=5e-5)
    assert series["temperature:cha01"] == list(inrun["temperature"][:, inrun["channels"].index("cha01")])


def test_returns_carry_their_heat(parity):
    """On the surface example the mill returns through a point source with its heat, and the city's treated
    wastewater through another into the same channel with no temperature. The mill's heat is carried whole (before
    Dec 4, 2026 the wastewater's missing heat made the channel's sum NaN and both mixed at the runoff's temperature);
    the wastewater takes the ground's temperature, groundwater's [A]."""
    if parity["example"] != "surface.toml":
        pytest.skip("no point-source returns in this example")
    t = parity["ledger"]
    p = "route:swat:point_source:"
    mill = t[p + "mill_outfall:delivered"]
    wwtp = t[p + "wwtp:delivered"]
    assert (mill > 0).any() and ((mill > 0) & (wwtp > 0)).any()
    # the heat is for all of the mill's water: booked on what it returned, delivered as SWAT+ took it (4-byte reals)
    np.testing.assert_allclose(t[p + "mill_outfall:heat_m3"][mill > 0], mill[mill > 0], rtol=1e-6)
    assert p + "wwtp:heat_m3C" not in t
    seen = parity["seen"]["in"]
    station = T.reaches(RUNS / parity["tag"] / "swatplus").wst["cha01"]
    both = 0
    for i, (d, x) in enumerate(sorted(seen.items())):
        m, w = max(mill[i], 0.0), max(wwtp[i], 0.0)
        v, heat, stated = x["returns"].get("cha01", (0.0, 0.0, 0.0))
        assert v == pytest.approx(m + w, rel=1e-12)
        assert stated == pytest.approx(m, rel=1e-12)
        h = t[p + "mill_outfall:heat_m3C"][i] * m / t[p + "mill_outfall:heat_m3"][i] if m > 0 else 0.0
        assert heat == pytest.approx(h, rel=1e-12)
        if w > 0:
            both += m > 0
            v_ret, t_ret = x["sources"]["cha01"][-1]
            t_ground = x["t_gw"][station]
            assert v_ret * t_ret == pytest.approx(heat + (v - stated) * t_ground, rel=1e-12)
    assert both > 0


def test_restart_carries_temperature(swatplus):
    """A run saved partway and carried on gives the unbroken run's temperatures exactly (the lags' days, yesterday's
    seepage and the rows so far are in the saved state)."""
    n, k = 400, 200
    a, _, _ = run(config("two_way.toml"), "temperature-unbroken", n)
    w = Basin(config("two_way.toml"), run="temperature-warm", days=n)
    w.run(k)
    w.save(RUNS / "temperature-state")
    w.finalize()
    b = Basin(config("two_way.toml"), run="temperature-restarted", days=n, restart=RUNS / "temperature-state")
    b.run()
    r = b.stream_temperature.result()
    b.finalize()
    assert r["dates"] == a["dates"]
    np.testing.assert_array_equal(r["temperature"], a["temperature"])


def test_a_rule_runs_a_user_dry_above_a_temperature(swatplus):
    """``temperature_dry_mode``: the plant runs dry the day after cha01's outflow is warmer than stated, and only
    then. The threshold is the run's median summer temperature, so some days trigger and some don't."""
    cfg = config("two_way.toml")
    base, _, _ = run(cfg, "temperature-rule-base", 365)
    t = base["temperature"][:, base["channels"].index("cha01")]
    above = float(np.median(t[150:240]))
    cfg = config("two_way.toml")
    cfg.rules = [{"name": "warm", "kind": "temperature_dry_mode", "user": "plant", "channel": "cha01",
                  "above": above}]
    got, ledger, _ = run(cfg, "temperature-rule", 365)
    t = got["temperature"][:, got["channels"].index("cha01")]
    active = ledger["rule:warm:active"]
    assert active[0] == 0.0
    np.testing.assert_array_equal(active[1:], (t[:-1] > above).astype(float))
    assert 0 < active.sum() < 365
    # dry: the synthetic user consumes 20% of what it takes, not 70%
    share = ledger["user:plant:consumption"] / ledger["user:plant:withdrawal"]
    np.testing.assert_allclose(share[active == 1], 0.2)
    np.testing.assert_allclose(share[active == 0], 0.7)


def test_a_temperature_rule_needs_stream_temperature(swatplus):
    cfg = C.load(ROOT / "examples" / "synthetic" / "two_way.toml")
    cfg.run_folder = RUNS
    cfg.rules = [{"name": "warm", "kind": "temperature_dry_mode", "user": "plant", "channel": "cha01", "above": 20.0}]
    with pytest.raises(ValueError, match=r"\[outputs\] temperature = true"):
        Basin(cfg, run="temperature-rule-refused", days=2)


def test_a_reach_that_is_not_a_number_stops_the_run(swatplus, monkeypatch):
    """A temperature that isn't a finite number stops the run on its day, naming the reach and the day; it is never
    written, kept for the rules or carried to the next day."""
    plain = T.reach_heat_balance
    calls = {"d": None, "bad": None}

    def poisoned(parts, *a, **k):
        r = plain(parts, *a, **k)
        return {**r, "t_out": math.nan} if calls["d"] == calls["bad"] else r

    def spy_day(R, coef, d, *a, **k):
        calls["d"] = d
        return plain_day(R, coef, d, *a, **k)

    plain_day = T.reach_day
    monkeypatch.setattr(T, "reach_heat_balance", poisoned)
    monkeypatch.setattr(T, "reach_day", spy_day)
    b = Basin(config("two_way.toml"), run="temperature-nan", days=10)
    bad_day = calls["bad"] = b.start + dt.timedelta(days=5)
    try:
        with pytest.raises(ValueError, match=rf"{bad_day}: reach cha\d+: t_out nan isn't a finite number"):
            b.run()
        st = b.stream_temperature
        assert [r[0] for r in st.rows] == [(b.start + dt.timedelta(days=k)).isoformat() for k in range(len(st.rows))]
        assert len(st.rows) == 5 and st.rows[-1][0] < bad_day.isoformat()
        assert all(math.isfinite(v) for v in st.temperature.values())
        assert all(math.isfinite(v) for r in st.rows for v in r[1:])
    finally:
        b.finalize()


def test_the_report_lists_where_the_ground_temperature_decides(parity):
    """temperature_defaulted.csv: the reach-days where returned water with no stated temperature, at the ground's
    [A], is more than half the reach's water. On the surface example the city's wastewater is nearly all of cha01's
    water on dry days (2010-03-14: 181 m3 against 0.06 m3 of runoff); the after-run module reports the same days."""
    if parity["example"] != "surface.toml":
        pytest.skip("no returns without a temperature in this example")
    tag = parity["tag"]
    with open(RUNS / tag / "outputs" / "temperature_defaulted.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows and all(float(r["share"]) > 0.5 and r["channel"] == "cha01" for r in rows)
    by_day = {r["date"]: float(r["share"]) for r in rows}
    assert by_day["2010-03-14"] > 0.99
    after = {r[0] for r in parity["after"]["defaulted"]}
    near = {r["date"] for r in rows if abs(float(r["share"]) - 0.5) > 1e-3}  # away from the line the rounding moves
    assert near <= after
    summary = json.loads((RUNS / tag / "outputs" / "summary.json").read_text())["temperature_defaulted"]
    assert summary["reach_days"] == len(rows) and summary["reaches"] == ["cha01"]
    assert summary["unstated_point_sources"] == ["wwtp"]


def test_a_plant_states_its_outflow_temperature(swatplus):
    """[[utilities]] temperature: the plant's outflow at its month's temperature, booked with its water; nothing is
    left to the ground's temperature, so nothing is reported or warned of."""
    cfg = config("surface.toml")
    months = [9.0, 9.0, 10.0, 12.0, 15.0, 18.0, 20.0, 21.0, 19.0, 16.0, 13.0, 10.0]
    cfg.utilities = [dict(u, temperature=months) for u in cfg.utilities]
    b = Basin(cfg, run="temperature-plant-stated", days=60)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", T.UnstatedReturnTemperature)
            b.run()
        t = b.ledger.table()
        st = b.stream_temperature
        out = t["utility:city:outfall"]
        month = np.array([(b.start + dt.timedelta(days=k)).month for k in range(60)])
        on = out > 0
        assert on.any()
        np.testing.assert_allclose(t["route:swat:point_source:wwtp:heat_m3C"][on],
                                   out[on] * np.array(months)[month[on] - 1], rtol=1e-12)
        np.testing.assert_allclose(t["route:swat:point_source:wwtp:heat_m3"][on], out[on], rtol=1e-12)
        assert st.defaulted == [] and st.unstated == set()
    finally:
        b.finalize()

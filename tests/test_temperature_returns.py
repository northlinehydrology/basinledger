"""Water returned through point sources in the reach heat balance (temperature.py, ``point_returns`` and
``reach_day``; Dec 4, 2026).

A return carries the heat stated for it (a user's ``return_temperature``, a site's ``temperature``); returned water
with none stated (a utility plant's outfall, a user or site without one) takes the ground's temperature, the one
groundwater takes [A] (Andrew, Dec 4, 2026). Before, two returns into one channel with one unstated summed to NaN
heat and both mixed at the runoff's temperature, and a point source shared by stated and unstated water counted the
unstated at 0 C. Anything that isn't a finite number stops the day, naming it."""

from __future__ import annotations

import datetime as dt
import math
import warnings

import pytest

import basinledger.temperature as T

D = dt.date(2011, 7, 15)
ST = "st1"
WEATHER = {ST: {"tmax": 28.0, "tmin": 16.0, "slr": 24.0, "hmd": 0.7, "wnd": 3.0}}
LSU = {"lsu01": {"precip": 6.0, "snofall": 0.0, "snomlt": 0.0, "surq_gen": 2.0, "latq": 1.0}}
GW = 20000.0  # m3 of groundwater into the reach
T_GROUND = 9.0
HOT = {"delivered": 10000.0, "heat_m3C": 300000.0, "heat_m3": 10000.0}  # 10000 m3 at 30 C


def reaches(points=("hot", "none")):
    links = T.Links(channels=["cha01"], down={"cha01": []}, order=["cha01"],
                    land={"cha01": [("lsu01", 1.0, 1.0)]}, points={p: "cha01" for p in points})
    return T.Reaches(links=links, wst={"cha01": ST},
                     geo={"cha01": {"wd": 10.0, "dp": 1.0, "slp": 0.001, "len": 3.0, "mann": 0.05}},
                     area_ha={"cha01": 20000.0}, lsu_area={"lsu01": 1.0e7}, lsu_hrus={"lsu01": [("hru01", 1.0)]},
                     ups_of={"cha01": []}, has_lake={"cha01": False}, files={ST: {}})


def ledger(**accounts):
    """A day's ledger as ``point_returns`` reads it: {point source: {account: value}}."""
    def get(account, default):
        _, _, name, key = account.rsplit(":", 3)
        return accounts.get(name, {}).get(key, default)
    return get


def day(returns, flow=None, t_gw=T_GROUND, **coef):
    v_ret = returns.get("cha01", (0.0, 0.0, 0.0))[0]
    q = (GW + 0.003 * 1.0e7 + v_ret) / 86400 if flow is None else flow
    return T.reach_day(reaches(), T.Coefficients(**coef), D, WEATHER, {ST: lambda d: 22.0}, {ST: t_gw}, {ST: 42.0},
                       {"cha01": (q, q)}, LSU, {"cha01": GW}, {}, returns)["cha01"]


def returns_of(get, warned=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", T.UnstatedReturnTemperature)
        return T.point_returns(reaches().links.points, get, set() if warned is None else warned, D)


def test_two_returns_into_one_channel_one_unstated():
    """The mill-and-wastewater case: the stated return's heat is carried whole, the unstated water at the ground's."""
    got = returns_of(ledger(hot=HOT, none={"delivered": 5000.0}))
    assert got == {"cha01": (15000.0, 300000.0, 10000.0)}
    r, parts = day(got, heat_exchange=False)
    assert parts[-1] == (15000.0, pytest.approx((300000.0 + 5000.0 * T_GROUND) / 15000.0, rel=1e-12))
    # the hot return's heat is in the reach: warmer than with the wastewater alone
    alone, _ = day(returns_of(ledger(none={"delivered": 5000.0})), heat_exchange=False)
    assert r["t_init"] > alone["t_init"] + 0.1


def test_one_return_with_no_temperature_at_the_ground_temperature():
    got = returns_of(ledger(none={"delivered": 5000.0}))
    assert got == {"cha01": (5000.0, 0.0, 0.0)}
    r, parts = day(got, heat_exchange=False)
    assert parts[-1] == (5000.0, T_GROUND)
    without, base = day({}, heat_exchange=False)
    assert r["volume_m3"] == pytest.approx(without["volume_m3"] + 5000.0, rel=1e-12)
    assert r["in_J"] == pytest.approx(without["in_J"] + T.RHO_C * 5000.0 * T_GROUND, rel=1e-12)


def test_a_reach_whose_only_water_has_no_temperature():
    """No other water to mix with (a dry day below a wastewater plant): the reach starts at the ground's."""
    R = reaches(points=("none",))
    R.links.land["cha01"] = []
    q = 5000.0 / 86400
    r, _ = T.reach_day(R, T.Coefficients(heat_exchange=False), D, WEATHER, {ST: lambda d: 22.0}, {ST: T_GROUND},
                       {ST: 42.0}, {"cha01": (q, q)}, {}, {}, {}, {"cha01": (5000.0, 0.0, 0.0)})["cha01"]
    assert r["t_init"] == pytest.approx(T_GROUND, rel=1e-12)


def test_a_point_source_shared_by_stated_and_unstated_water():
    """A user with a temperature and one without (or a site's outfall) on one point source: the heat is for its own
    water only, the rest at the ground's (before, the rest counted at 0 C)."""
    shared = returns_of(ledger(hot={**HOT, "delivered": 15000.0}))
    apart = returns_of(ledger(hot=HOT, none={"delivered": 5000.0}))
    assert shared == apart == {"cha01": (15000.0, 300000.0, 10000.0)}


def test_an_older_ledger_takes_the_heat_as_for_all_the_water():
    got = returns_of(ledger(hot={"delivered": 10000.0, "heat_m3C": 300000.0}))
    assert got == {"cha01": (10000.0, 300000.0, 10000.0)}


def test_the_same_water_in_four_byte_reals():
    """SWAT+ gives back what it took in 4-byte reals: within 1e-6 the heat is for all of it, at its own temperature."""
    got = returns_of(ledger(hot={"delivered": 10000.0 * (1 + 3e-7), "heat_m3C": 300000.0, "heat_m3": 10000.0}))
    v, heat, stated = got["cha01"]
    assert stated == v and heat / v == pytest.approx(30.0, rel=1e-12)


def test_the_unstated_water_is_named_once_per_point_source():
    get = ledger(hot=HOT, none={"delivered": 5000.0})
    warned = set()
    with pytest.warns(T.UnstatedReturnTemperature, match="point source none") as w:
        T.point_returns(reaches().links.points, get, warned, D)
        T.point_returns(reaches().links.points, get, warned, D)
    assert len(w) == 1 and warned == {"none"}


@pytest.mark.parametrize("exchange", [True, False])
def test_heat_closes_with_an_unstated_return(exchange):
    got = returns_of(ledger(hot=HOT, none={"delivered": 5000.0}))
    r, parts = day(got, heat_exchange=exchange)
    assert r["in_J"] == pytest.approx(T.RHO_C * sum(v * t for v, t in parts), rel=1e-12)
    assert r["in_J"] + r["exchanged_J"] + r["floor_J"] == pytest.approx(r["out_J"], rel=1e-12)
    # the returns' heat is the stated heat and the unstated water at the ground's, nothing more
    assert parts[-1][0] * parts[-1][1] == pytest.approx(300000.0 + 5000.0 * T_GROUND, rel=1e-12)


def test_heat_booked_as_nan_is_refused():
    """A user model that reports a NaN temperature: its heat was booked for its water, so it isn't 'unstated'."""
    get = ledger(hot={"delivered": 10000.0, "heat_m3C": math.nan, "heat_m3": 10000.0})
    with pytest.raises(ValueError, match=rf"{D}: point source hot: the heat stated for 10000.0 m3"):
        T.point_returns(reaches().links.points, get, set(), D)


@pytest.mark.parametrize("where", ["flow", "groundwater", "return", "weather"])
def test_an_input_that_is_not_a_number_stops_the_day(where):
    head = rf"{D}: reach cha01: water or weather that isn't a finite number \("
    if where == "flow":
        with pytest.raises(ValueError, match=head + "inflow nan; outflow nan"):
            day({}, flow=math.nan)
    elif where == "groundwater":
        with pytest.raises(ValueError, match=head + "groundwater"):
            day({}, t_gw=math.nan)
    elif where == "return":
        with pytest.raises(ValueError, match=head + "returns"):
            day({"cha01": (5000.0, math.nan, 5000.0)})
    else:
        WEATHER[ST]["wnd"] = math.nan
        try:
            with pytest.raises(ValueError, match=head + "wnd at st1 nan"):
                day({})
        finally:
            WEATHER[ST]["wnd"] = 3.0


def test_groundwater_needs_a_temperature(tmp_path, monkeypatch):
    """A station whose gage files hold no days gives groundwater, and unstated returns, no temperature: refused."""
    monkeypatch.setattr(T, "_weather", lambda swat, s, h: {"days": {}, "lat": 42.0})
    with pytest.raises(ValueError, match=r"station st1: groundwater's temperature is nan \(its gage files hold 0"):
        T._station_files(tmp_path, reaches(), T.Coefficients())
    _, t_gw, _ = T._station_files(tmp_path, reaches(), T.Coefficients(gw_temperature=10.0))
    assert t_gw == {ST: 10.0}

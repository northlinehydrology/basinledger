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

import numpy as np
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


# ---------- stated temperatures (overrides) and the report ----------

def test_a_stated_temperature_is_one_value_or_twelve():
    assert T.stated_temperature("x", None) is None
    assert T.stated_temperature("x", 14) == [14.0] * 12
    months = [9, 9, 10, 12, 15, 18, 20, 21, 19, 16, 13, 10]
    assert T.stated_temperature("x", months) == [float(m) for m in months]
    for bad in ([1, 2], "warm", True, math.nan, 150.0, [10] * 11 + ["x"]):
        with pytest.raises(ValueError, match="x: the returned water's temperature in C"):
            T.stated_temperature("x", bad)


def test_the_report_lists_where_the_default_decides():
    """Reach-days where returned water at the ground's temperature is more than half the reach's water."""
    res = {"cha01": ({"unstated_m3": 181.1, "volume_m3": 181.2}, []),
           "cha02": ({"unstated_m3": 40.0, "volume_m3": 100.0}, []),
           "cha03": ({"unstated_m3": 0.0, "volume_m3": 0.0}, [])}
    rows = T.defaulted("2010-03-14", res)
    assert rows == [["2010-03-14", "cha01", 181.1, 181.2, pytest.approx(181.1 / 181.2)]]
    got = day(returns_of(ledger(none={"delivered": 5.0e6})))[0]
    assert got["unstated_m3"] == 5.0e6 and T.defaulted(D, {"cha01": (got, [])})[0][4] > 0.5
    assert day(returns_of(ledger(hot=HOT)))[0]["unstated_m3"] == 0.0


def _users_alone(tmp_path, **user):
    from basinledger import config as C
    from conftest import ROOT
    cfg = C.load(ROOT / "examples" / "synthetic" / "users_alone.toml")
    cfg.run_folder = tmp_path
    for k, v in user.items():
        setattr(cfg.users[0], k, v)
    return cfg


def test_a_user_states_its_return_temperature(tmp_path):
    """A component that reports no temperature: the config's, by month, booked with the water it is for."""
    from basinledger.driver import Basin
    cfg = _users_alone(tmp_path)
    b = Basin(cfg, run="stated-user", days=40)
    try:
        u, wu = b.users[0]
        wu.var.pop("temperature")  # as a component with none
        u.return_temperature = T.stated_temperature("t", [5.0, 7.0] + [10.0] * 10)
        b.run()
        t = b.ledger.table()
    finally:
        b.finalize()
    ret = t["user:plant:return"]
    heat, water = t["route:outfall:creek:heat_m3C"], t["route:outfall:creek:heat_m3"]
    assert (ret > 0).all()
    np.testing.assert_allclose(water, ret, rtol=1e-12)
    np.testing.assert_allclose(heat, ret * np.array([5.0] * 31 + [7.0] * 9), rtol=1e-12)


def test_a_stated_temperature_beside_a_reported_one_is_refused(tmp_path):
    from basinledger.driver import Basin
    cfg = _users_alone(tmp_path, return_temperature=[12.0] * 12)
    with pytest.raises(ValueError, match="user plant: return_temperature is stated, and its component reports"):
        Basin(cfg, run="stated-twice", days=2)


def test_a_stated_temperature_that_reaches_no_stream_is_refused():
    """A user's return_temperature and a utility's temperature are for water into a SWAT+ point source; on a return to
    a sewer, the ground or a ledger-only outfall they would be booked and never read, so they are refused."""
    from pathlib import Path

    from basinledger.chain import UtilityChain
    from basinledger.config import _return_temperature
    p = Path("basin.toml")
    assert _return_temperature(p, {"name": "mill", "return": "swat:point_source:mill",
                                   "return_temperature": 14.0}) == [14.0] * 12
    assert _return_temperature(p, {"name": "mill", "return": "utility:city"}) is None
    for ret in ("utility:city", "ground:field", "outfall:creek"):
        with pytest.raises(ValueError, match=f"user 'mill' return_temperature: stated for a return to '{ret}'"):
            _return_temperature(p, {"name": "mill", "return": ret, "return_temperature": 14.0})
    city = {"name": "city", "sources": [{"route": "well:pw1", "share": 1.0}], "temperature": 12.0}
    assert UtilityChain.from_config({**city, "outfall": "swat:point_source:wwtp"}, p).temperature == [12.0] * 12
    with pytest.raises(ValueError, match="utility city: temperature is stated for an outfall to 'outfall:river'"):
        UtilityChain.from_config({**city, "outfall": "outfall:river"}, p)

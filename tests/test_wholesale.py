"""Wholesale between water systems (design 0028, B16; chain.py): a source of ``utility:<seller>``. The buyer's day asks
the seller's tap; the sale joins the seller's demand, which its sources produce with its losses; what the seller
delivered of it, at its share, is what the buyer's source delivered. Booked at both ends, every pair closed. A city sells
to a district, which sells on to a village; each buyer's own wells give the rest."""

from __future__ import annotations

import datetime as dt
import warnings

import numpy as np
import pytest

from basinledger import config as C
from basinledger.chain import UtilityChain, ordered, plan_order
from basinledger.ledger import FLOAT32, Ledger
from conftest import ROOT, RUNS

DAY = 86400.0
JAN = dt.date(2010, 1, 15)
SP = ["chloride"]


def systems_(tmp_path=None, mass=False):
    seller = {"name": "city", "outfall": "outfall:city", "losses": 0.1,
              "sources": [{"route": "well:city_wells", "share": 0.5}, {"route": "swat:place_of_use:lake", "share": 0.5}],
              "customers": [{"name": "homes", "demand": 0.004, "sewered": 0.8, "consumed": 0.2}]}
    buyer = {"name": "district", "outfall": "outfall:district", "losses": 0.05,
             "sources": [{"route": "utility:city", "share": 0.6}, {"route": "well:district", "share": 0.4}],
             "customers": [{"name": "homes", "demand": 0.001, "sewered": 1.0}]}
    village = {"name": "village", "outfall": "outfall:village", "losses": 0.0,
            "sources": [{"route": "utility:district", "priority": 1, "capacity": 0.0002}, {"route": "well:village", "priority": 2}],
            "customers": [{"name": "homes", "demand": 0.0005, "sewered": 1.0}]}
    if mass:
        for x in (seller, buyer, village):
            x["effluent"] = {"chloride": "sewer"}
    # the config lists buyers first: the order is the sales', not the file's
    return ordered({x["name"]: UtilityChain.from_config(x, tmp_path) for x in (village, buyer, seller)})


C_ROUTE = {"well:city_wells": 0.02, "swat:place_of_use:lake": 0.06, "well:district": 0.1, "well:village": 0.04}


def day(systems, L, date, delivered=None, mass=False):
    for s in plan_order(systems):
        s.plan(L, date, systems)
    for s in systems.values():
        s.release(L)
        if mass:
            s.mass_release(L, date, SP)
    for s in systems.values():
        for r, v in s._day["requests"].items():
            if r.startswith(("effluent:", "utility:")):
                continue
            L.enter(f"route:{r}:requested", v)
            L.enter(f"route:{r}:delivered", v * (delivered or {}).get(r, 1.0))
    for s in systems.values():
        s.share(L, systems)
    for s in systems.values():
        s.settle(L)
    if mass:
        for s in systems.values():
            cs = {src.route: {"chloride": systems[src.seller].concentration["chloride"] if src.seller
                              else C_ROUTE[src.route]} for src in s.sources}
            s.mass_settle(L, date, SP, cs)
    L.close_day()


def test_the_order_puts_sellers_first_and_a_cycle_is_refused():
    s = systems_()
    assert list(s) == ["city", "district", "village"]
    assert [c.name for c in plan_order(s)] == ["village", "district", "city"]
    assert s["city"].sells == ["district"] and s["district"].sells == ["village"]
    a = {"name": "a", "outfall": "outfall:a", "sources": [{"route": "utility:b", "share": 1.0}],
         "customers": [{"name": "c", "demand": 0.001}]}
    b = dict(a, name="b", sources=[{"route": "utility:a", "share": 1.0}])
    with pytest.raises(ValueError, match="make a cycle"):
        ordered({x["name"]: UtilityChain.from_config(x) for x in (a, b)})
    with pytest.raises(ValueError, match="no utility 'b'"):
        ordered({"a": UtilityChain.from_config(a)})
    with pytest.raises(ValueError, match="its own tap"):
        UtilityChain.from_config(dict(a, sources=[{"route": "utility:a", "share": 1.0}]))


def test_the_sale_is_the_sellers_demand_and_the_buyers_source():
    L = Ledger()
    s = systems_()
    for c in s.values():
        c.declare(L, rtol=FLOAT32)
    day(s, L, JAN)
    t = L.totals()
    village_asked = 0.0005 * DAY
    assert t["utility:village:source:utility:district:requested"] == pytest.approx(0.0002 * DAY)
    district_asked = (0.001 * DAY + 0.0002 * DAY) / 0.95
    assert t["utility:district:sale:village"] == pytest.approx(0.0002 * DAY)
    assert t["utility:district:source:utility:city:requested"] == pytest.approx(0.6 * district_asked)
    assert t["utility:city:sale:district"] == pytest.approx(0.6 * district_asked)
    city_demand = 0.004 * DAY + 0.6 * district_asked
    assert t["utility:city:demand"] == pytest.approx(city_demand)
    assert t["route:well:city_wells:requested"] == pytest.approx(0.5 * city_demand / 0.9)   # the seller's losses on it
    assert t["utility:village:produced"] == pytest.approx(village_asked)
    assert t["utility:village:share"] == 1.0


def test_a_short_seller_scales_its_buyers_source():
    L = Ledger()
    s = systems_()
    for c in s.values():
        c.declare(L, rtol=FLOAT32)
    day(s, L, JAN, delivered={"swat:place_of_use:lake": 0.5})   # the lake gives half: the seller's share 0.75
    t = L.totals()
    share = t["utility:city:share"]
    assert share == pytest.approx(0.75)
    assert t["utility:district:source:utility:city:delivered"] == pytest.approx(
        share * t["utility:city:sale:district"])
    assert t["utility:city:sale:district:delivered"] == pytest.approx(t["utility:district:source:utility:city:delivered"])
    district = 0.6 * share + 0.4   # the buyer's share: its wells in full, the seller's part short
    assert t["utility:district:share"] == pytest.approx(district)
    # and the next buyer down: village's ask of district at district's share
    assert t["utility:village:source:utility:district:delivered"] == pytest.approx(district * 0.0002 * DAY)
    assert t["utility:city:delivered"] == pytest.approx(share * t["utility:city:demand"])


def test_the_sale_carries_the_sellers_water(tmp_path):
    L = Ledger()
    s = systems_(tmp_path, mass=True)
    for c in s.values():
        c.declare(L, rtol=FLOAT32)
        c.declare_mass(L, SP)
    for d in range(3):
        day(s, L, JAN + dt.timedelta(days=d), delivered={"swat:place_of_use:lake": 0.8}, mass=True)
    T = L.table()
    c_rr = T["utility:city:chloride:concentration"]
    np.testing.assert_allclose(T["utility:district:chloride:source:utility:city:kg"],
                               c_rr * T["utility:district:source:utility:city:delivered"], rtol=1e-12)
    for n in s:
        assert np.nanmax(np.abs(T[f"utility:{n}:chloride:closure_share"])) < 1e-12


def test_coupled_on_the_ledger():
    """A run (no hydrologic models: the sources outside the basin) with a campus on the seller's tap: every pair
    the driver declares closes every day."""
    from basinledger.driver import Basin
    cfg = C.load(ROOT / "examples" / "synthetic" / "users_alone.toml")
    cfg.run_folder = RUNS
    cfg.utilities = [
        {"name": "district", "outfall": "outfall:district", "losses": 0.05,
         "sources": [{"route": "utility:city", "share": 0.6}, {"route": "offsite:district_wells", "share": 0.4}],
         "customers": [{"name": "homes", "demand": 0.001, "sewered": 1.0}]},
        {"name": "city", "outfall": "outfall:city", "losses": 0.1,
         "sources": [{"route": "offsite:city_wells", "share": 1.0}],
         "customers": [{"name": "homes", "demand": 0.004, "sewered": 0.8, "consumed": 0.2}]}]
    cfg.users[0].withdrawal = cfg.users[0].returns = "utility:city"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="wholesale")
        try:
            b.run()
        finally:
            b.finalize()
    T = b.ledger.table()
    np.testing.assert_allclose(T["utility:city:demand"],
                               0.004 * DAY + T["utility:city:users_withdrawal"] + T["utility:city:sales"],
                               rtol=1e-12)
    np.testing.assert_allclose(T["utility:district:source:utility:city:delivered"],
                               T["utility:city:sale:district:delivered"], rtol=1e-12)
    np.testing.assert_allclose(T["route:offsite:city_wells:delivered"], T["utility:city:asked"], rtol=1e-12)
    assert (T["utility:district:share"] == 1.0).all()

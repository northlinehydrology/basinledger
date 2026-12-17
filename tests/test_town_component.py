"""A water system's demand from a component (design 0028, B3; chain.py): the town's own demand, losses and returns by
destination from a BMI component stepped each day before the system plans, the chain keeping its sources, users,
sales, reuse, the overnight hold, the shortfall and the routes. On basinledger.testing:SyntheticTown, the stand-in
for SupplySystemBmi with its names:

- its classes, losses and returns are the system's day, every pair closed;
- a user on its tap is asked at the component's loss share, and a short source scales the component's day;
- its ground and land returns leave the next day on their routes;
- a restriction's outdoor cut reaches it as its restriction fraction;
- a campus inside the town's record: the component gets the campus's water, and the town's own production plus the
  campus's withdrawal is the record;
- refusals: a demand given beside it, routes of the wrong kind, a return with no route, no classes, transport,
  in-record users for a component that takes none, a restriction on another class, and replays."""

from __future__ import annotations

import datetime as dt
import warnings

import numpy as np
import pytest

from basinledger import config as C
from basinledger.chain import UtilityChain, ordered
from basinledger.ledger import FLOAT32, Ledger
from conftest import ROOT, RUNS

DAY = 86400.0
EX = ROOT / "examples" / "synthetic"
TOWN = "basinledger.testing:SyntheticTown"
JAN = dt.date(2010, 1, 15)


def cday(**kw):
    d = {"withdrawal": 1000.0, "gain": 0.0, "storage_change": 0.0, "consumption": 150.0, "return": 850.0,
         "sewer": 700.0, "ground": 100.0, "land": 50.0, "loss": 100.0, "classes": {"indoor": 700.0, "outdoor": 200.0}}
    d.update(kw)
    return d


def chain_(**kw):
    c = {"name": "town", "component": TOWN, "outfall": "outfall:plant", "ground_to": "ground:septic",
         "land_to": "land:lawns", "sources": [{"route": "well:a", "share": 1.0}]}
    c.update(kw)
    t = ordered({"town": UtilityChain.from_config(c)})["town"]
    t.component_classes = ["indoor", "outdoor"]
    return t


def test_the_components_day_is_the_systems():
    L = Ledger()
    t = chain_()
    t.declare(L, rtol=FLOAT32)
    systems = {"town": t}
    for date, delivered in ((JAN, 1.0), (JAN + dt.timedelta(1), 0.5)):
        t.add_user(90.0, 0.0)   # a campus on the tap: asked at the town's loss share, 0.1
        t.component_day(L, cday())
        req = t.plan(L, date, systems)
        assert req["well:a"] == pytest.approx(1000.0 + 90.0 / 0.9)
        t.release(L, date)
        L.enter("route:well:a:requested", req["well:a"])
        L.enter("route:well:a:delivered", delivered * req["well:a"])
        t.share(L, systems)
        t.settle(L)
        L.close_day()
    T = L.table()
    k = "utility:town:"
    np.testing.assert_allclose(T[k + "share"], [1.0, 0.5])
    np.testing.assert_allclose(T[k + "delivered:indoor"], [700.0, 350.0])
    np.testing.assert_allclose(T[k + "component:sewer"], [700.0, 350.0])
    np.testing.assert_allclose(T[k + "component:loss_met"], [100.0, 50.0])
    np.testing.assert_allclose(T[k + "unaccounted"], [10.0, 5.0])   # the campus's share of the losses
    assert T[k + "to_ground:ground:septic"][1] == 100.0   # yesterday's, the next day
    assert T[k + "to_land:land:lawns"][1] == 50.0
    assert t.held["ground"] == {"ground:septic": 50.0} and t.held["land"] == {"land:lawns": 25.0}
    assert set(t.routes()) == {"well:a", "outfall:plant", "ground:septic", "land:lawns"}


def test_returns_split_by_share():
    """ground_to and land_to as lists of {route, share}: each route its share of the day's water, the next day."""
    L = Ledger()
    t = chain_(ground_to=[{"route": "ground:septic", "share": 0.75}, {"route": "offsite:septic", "share": 0.25}],
               land_to=[{"route": "land:campus:lawns", "share": 0.6}, {"route": "land:lawns", "share": 0.4}])
    t.declare(L, rtol=FLOAT32)
    systems = {"town": t}
    for date in (JAN, JAN + dt.timedelta(1)):
        t.component_day(L, cday())
        req = t.plan(L, date, systems)
        req.update(t.release(L, date))
        L.enter("route:well:a:requested", req["well:a"])
        L.enter("route:well:a:delivered", req["well:a"])
        t.share(L, systems)
        t.settle(L)
        L.close_day()
    T = L.table()
    k = "utility:town:"
    assert req["land:campus:lawns"] == pytest.approx(30.0) and req["land:lawns"] == pytest.approx(20.0)
    assert req["ground:septic"] == pytest.approx(75.0) and req["offsite:septic"] == pytest.approx(25.0)
    assert T[k + "to_land:land:campus:lawns"][1] == pytest.approx(30.0)
    assert T[k + "to_ground:offsite:septic"][1] == pytest.approx(25.0)
    np.testing.assert_allclose(T[k + "held_to_land"], [50.0, 50.0])
    assert set(t.routes()) == {"well:a", "outfall:plant", "ground:septic", "offsite:septic", "land:campus:lawns",
                               "land:lawns"}


@pytest.mark.parametrize("split, match", [
    ([{"route": "land:a", "share": 0.6}, {"route": "land:b", "share": 0.3}], "shares add up to 0.9"),
    ([{"route": "land:a", "share": 0.5}, {"route": "land:a", "share": 0.5}], "names a route twice"),
    ([{"route": "land:a", "share": 0.0}, {"route": "land:b", "share": 1.0}], "each share above 0"),
    ([{"route": "land:a"}], "each share above 0"),
    ([{"route": "ground:a", "share": 1.0}], "land_to is a land: route"),
    ([], "or a list of"),
])
def test_a_bad_split_is_refused(split, match):
    with pytest.raises(ValueError, match=match):
        chain_(land_to=split)


@pytest.mark.parametrize("day, match", [
    (dict(sewer=600.0), "by destination"),
    (dict(classes={"indoor": 600.0, "outdoor": 200.0}), "aren't its production"),
])
def test_a_component_day_that_doesnt_add_up_is_refused(day, match):
    with pytest.raises(ValueError, match=match):
        chain_().component_day(Ledger(), cday(**day))


def test_a_return_with_no_route_is_refused():
    t = chain_()
    t.component.pop("land_to")
    with pytest.raises(ValueError, match="no land_to route"):
        t.component_day(Ledger(), cday())
    t.component_day(Ledger(), cday(land=0.0, sewer=750.0))   # none that day: no route needed


@pytest.mark.parametrize("change, match", [
    ({"customers": [{"name": "h", "demand": 0.001}]}, "are the component's"),
    ({"losses": 0.1}, "are the component's"),
    ({"ground_to": "outfall:x"}, "ground_to is a ground: route"),
    ({"customers_in_record": "yes"}, "true, false or a list"),
])
def test_bad_component_systems_are_refused(change, match):
    with pytest.raises(ValueError, match=match):
        chain_(**change)
    with pytest.raises(ValueError, match="go with a component"):
        UtilityChain.from_config({"name": "t", "outfall": "outfall:p", "sources": [{"route": "well:a", "share": 1.0}],
                                  "ground_to": "ground:g"})


# ---------- coupled ----------

def alone(tmp_path, town=None, users_in_record=None, **extra):
    """users_alone with the town's component on [forcing]'s campus place and the synthetic user on its tap."""
    cfg = C.load(EX / "users_alone.toml")
    cfg.run_folder = RUNS
    cfg.forcing = {"campus": EX / "weather" / "campus.csv"}
    (tmp_path / "town.toml").write_text("\n".join(f"{k} = {v}" for k, v in (town or {}).items()) + "\n")
    u = {"name": "town", "component": TOWN, "config": str(tmp_path / "town.toml"),
         "forcing": {"source": "forcing", "place": "campus"}, "outfall": "outfall:plant",
         "sources": [{"route": "offsite:wells", "share": 1.0}], **extra}
    if users_in_record is not None:
        u["customers_in_record"] = users_in_record
    cfg.utilities = [u]
    cfg.users[0].withdrawal = cfg.users[0].returns = "utility:town"
    return cfg


def run(cfg, name, days=None):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days)
        try:
            b.run()
        finally:
            b.finalize()
    return b.ledger.table()


def test_coupled_a_town_and_its_campus(tmp_path):
    from basinledger.forcing import Hourly
    T = run(alone(tmp_path, {"base_temperature": 5.0}), "town-component")
    k = "utility:town:"
    t = Hourly(EX / "weather" / "campus.csv").hours("temperature", dt.date(2010, 1, 1), 30).mean(1)  # the day's mean
    outdoor = 0.0001 * np.maximum(t - 5.0, 0.0) * DAY
    np.testing.assert_allclose(T[k + "delivered:outdoor"], outdoor, rtol=1e-9, atol=1e-9)
    np.testing.assert_allclose(T[k + "delivered:indoor"], 0.002 * DAY, rtol=1e-12)
    np.testing.assert_allclose(T[k + "component:withdrawal"], (0.002 * DAY + outdoor) / 0.9, rtol=1e-9)
    np.testing.assert_allclose(T["route:offsite:wells:requested"],
                               T[k + "component:withdrawal"] + T["user:plant:withdrawal"] / 0.9, rtol=1e-9)
    np.testing.assert_allclose(T[k + "sewer"], 0.002 * DAY + T["user:plant:return_due"], rtol=1e-9)
    assert (T[k + "component:day_over_mean_ratio"] >= 1.0).all()


def test_unmet_by_class_and_in_total_kept_apart(tmp_path):
    # each class's unmet demand is delivered water, the total production: booked as given, under different names
    T = run(alone(tmp_path, {"base_temperature": 5.0, "short": 0.1}), "town-short")
    k = "utility:town:component:"
    np.testing.assert_allclose(T[k + "unmet_delivered:indoor"], 0.1 * 0.002 * DAY, rtol=1e-9)
    np.testing.assert_allclose(T[k + "unmet_production"],
                               (T[k + "unmet_delivered:indoor"] + T[k + "unmet_delivered:outdoor"]) / 0.9, rtol=1e-9)
    np.testing.assert_allclose(T["utility:town:delivered:indoor"], 0.9 * 0.002 * DAY, rtol=1e-9)
    assert k + "unmet" not in T


def test_coupled_a_campus_inside_the_towns_record(tmp_path):
    record = 0.006   # the campus takes about 0.0042 m3 s-1 in January, the town the rest
    T = run(alone(tmp_path, {"base_temperature": 5.0, "record": record}, True), "town-in-record")
    k = "utility:town:"
    np.testing.assert_allclose(T[k + "in_record:withdrawal"], T["user:plant:withdrawal"], rtol=1e-12)
    np.testing.assert_allclose(T[k + "component:withdrawal"] + T[k + "in_record:withdrawal"], record * DAY,
                               rtol=1e-9)
    # the campus's water came out of the town's indoor class, none uncovered
    np.testing.assert_allclose(T[k + "delivered:indoor"] + T[k + "component:customers:from_indoor"], 0.002 * DAY,
                               rtol=1e-9)
    assert (T[k + "component:customers:from_indoor"] > 0).all()
    np.testing.assert_allclose(T[k + "component:customers:uncovered"], 0.0, atol=1e-12)


def test_coupled_refusals(tmp_path):
    from basinledger.driver import Basin

    def refused(cfg, match):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with pytest.raises((ValueError, KeyError, NotImplementedError), match=match):
                Basin(cfg, run="town-refused").finalize()
    cfg = alone(tmp_path, users_in_record=["nobody"])
    refused(cfg, "not users on its tap")
    cfg = alone(tmp_path)
    cfg.utilities[0]["component"] = "basinledger.testing:SyntheticUser"
    refused(cfg, "reports none of the classes")
    cfg = alone(tmp_path)
    cfg.transport = {"nitrate": {}}
    refused(cfg, "with transport isn't built|transport")


def test_coupled_a_restrictions_outdoor_cut(swatplus, tmp_path):
    """On the synthetic SWAT+ and MODFLOW 6 run, a restriction whose stage always holds cuts the component's outdoor
    use by half from the second day; its septic water reaches the aquifer the next day; a cut on another class is
    refused."""
    import dataclasses
    from basinledger.driver import Basin
    cfg = C.load(EX / "surface.toml")
    cfg.run_folder = RUNS
    cfg.users = []
    (tmp_path / "town.toml").write_text("base_temperature = -40.0\nseptic = 0.2\n")
    cfg.ground = [C.WellConfig("septic", "wel_ground", (0, 20, 31), True)]
    cfg.utilities = [{"name": "town", "component": TOWN, "config": str(tmp_path / "town.toml"),
                      "ground_to": "ground:septic",
                      "forcing": {"source": "swatplus", "station": "s35610n127290e"}, "outfall": "outfall:plant",
                      "sources": [{"route": "well:pw1", "share": 1.0}]}]
    rule = {"name": "drought", "kind": "restriction", "utility": "town",
            "stages": [{"when": {"channel": "cha01", "below": 1e9}, "cut": {"outdoor": 0.5}}]}
    cfg.rules = [rule]
    T = run(cfg, "town-restricted", days=4)
    np.testing.assert_allclose(T["utility:town:component:restriction"], [0.0, 0.5, 0.5, 0.5])
    np.testing.assert_allclose(T["route:ground:septic:delivered"][1:], T["utility:town:component:ground"][:-1],
                               rtol=1e-9)
    assert (T["route:ground:septic:delivered"][1:] > 0).all()
    full = run(dataclasses.replace(cfg, rules=[]), "town-unrestricted", days=4)
    np.testing.assert_allclose(T["utility:town:delivered:outdoor"][1:], 0.5 * full["utility:town:delivered:outdoor"][1:],
                               rtol=1e-12)
    cfg.rules = [dict(rule, stages=[{"when": {"channel": "cha01", "below": 1e9}, "cut": {"indoor": 0.5}}])]
    with pytest.raises(KeyError, match="cuts its outdoor use only"):
        Basin(cfg, run="town-restricted", days=1).finalize()


def test_a_restart_carries_the_town_on(tmp_path):
    """A restart fast-forwards the town's component through the saved days, its in-record inputs read from the saved
    ledger, and the run goes on to the bit."""
    from basinledger.driver import Basin
    cfg = alone(tmp_path, {"base_temperature": 5.0, "record": 0.006}, True)

    def basin(name, **kw):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return Basin(cfg, run=name, **kw)
    a = basin("town-unbroken")
    a.run()
    ta = a.ledger.table()
    a.finalize()
    w = basin("town-warm")
    w.run(12)
    w.save(tmp_path / "state")
    w.finalize()
    b = basin("town-restarted", restart=tmp_path / "state")
    b.run()
    tb = b.ledger.table()
    b.finalize()
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key

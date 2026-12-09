"""A water system's plant outfall into a water user: a lagoon town (docs/design.md, "A plant's outfall into a water
user"; chain.py, users.py).

On the lagoon town (examples/synthetic/lagoon_town.toml), a town on a well sends its sewer to a stub lagoon
(basinledger.testing:StubLagoon) in place of a stream: the plant's outflow, yesterday's sewer, is the lagoon's inflow
the day it leaves the plant; the lagoon holds it, evaporates some (its consumption), seeps some to the water table
(``ground_return``) and discharges the rest to a SWAT+ point source only in its permit's months.

- the plant's outflow is the lagoon's inflow, all of it taken in, and the ledger's pairs close every day;
- the discharge reaches the point source only in the permit's months, the seepage the aquifer every day;
- the lagoon's own balance closes: inflow = evaporation + discharge + seepage + its gain in storage;
- with transport, the plant's mass is the lagoon's intake, and its discharge and seepage carry what they report;
- a restart carries the lagoon on, to the byte;
- the config's and the start-up's refusals.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import warnings

import numpy as np
import pytest
from conftest import ROOT, RUNS

from basinledger import config as C
from basinledger.config import UserConfig
from basinledger.testing import StubLagoon
from basinledger.users import BalanceError, WaterUser

DAY = 86400.0
DAYS = 400
EXAMPLE = ROOT / "examples" / "synthetic" / "lagoon_town.toml"
LAGOON = ROOT / "examples" / "synthetic" / "lagoon.toml"
PS, GROUND = "swat:point_source:lagoon", "ground:lagoon"


def _users(**lagoon):
    return [UserConfig(name="lagoon", component="basinledger.testing:StubLagoon", config=LAGOON, withdrawal=None,
                       returns=PS, ground_return=GROUND, **lagoon)]


def _town(outfall="user:lagoon"):
    return [{"name": "town", "outfall": outfall, "sources": [{"route": "well:pw2", "share": 1.0}]}]


# ---------- the config ----------
def test_the_example_reads_the_lagoon_as_fed_by_the_plant():
    cfg = C.load(EXAMPLE)
    (u,) = cfg.users
    assert (u.withdrawal, u.returns, u.ground_return) == ("plant:town", PS, GROUND)
    assert cfg.utilities[0]["outfall"] == "user:lagoon"


def test_fed_users_refusals():
    users = _users()
    C.fed_users(_town(), users)
    assert users[0].withdrawal == "plant:town"
    C.fed_users(_town(), users)  # again, at a run's start: the same
    with pytest.raises(ValueError, match="no \\[\\[users\\]\\] 'pond'"):
        C.fed_users(_town("user:pond"), _users())
    with pytest.raises(ValueError, match="takes no withdrawal"):
        C.fed_users(_town(), [UserConfig("lagoon", "x", None, "well:pw1", PS)])
    with pytest.raises(ValueError, match="has no withdrawal"):
        C.fed_users(_town("outfall:town"), _users())
    with pytest.raises(ValueError, match="one system's plant"):
        C.fed_users(_town() + [{"name": "city", "outfall": "user:lagoon"}], _users())
    with pytest.raises(ValueError, match="no phases"):
        C.fed_users(_town(), _users(phases=[object()]))
    with pytest.raises(ValueError, match="not to a water system"):
        C.fed_users(_town(), [UserConfig("lagoon", "x", None, None, "utility:town")])
    with pytest.raises(ValueError, match="no system's outfall feeds it"):
        C.fed_users(_town("outfall:town"), [UserConfig("lagoon", "x", None, "plant:town", PS)])


def test_a_ground_return_is_a_ground_route_apart_from_the_return(tmp_path):
    text = EXAMPLE.read_text()
    for bad in ('"swat:point_source:lagoon"', '"well:pw2"'):
        p = tmp_path / "bad.toml"
        p.write_text(text.replace('ground_return = "ground:lagoon"', f"ground_return = {bad}"))
        with pytest.raises(ValueError, match="ground_return is a ground: route"):
            C.load(p)


# ---------- the user interface ----------
def test_the_stub_lagoon_through_the_user_interface():
    w = WaterUser("lagoon", StubLagoon(), str(LAGOON))
    assert w.inflow_var == "water_user_inflow_water__volume_flux"
    assert w.var["ground_return"] == "water_user_water__ground_return_volume_flux"
    w.inputs[w.inflow_var] = lambda t: 40.0 / DAY
    days = [w.advance_day(d) for d in range(365)]
    for u in days:
        np.testing.assert_allclose(u.inflow, 40.0, rtol=1e-12)
        assert u.withdrawal == 0
        assert 0 <= u.ground_returned <= u.returned
        assert abs(u.imbalance) < 1e-8
    # it held the winter's sewer and discharged in its permit's months
    jan, apr = days[10], days[100]
    assert jan.returned == pytest.approx(jan.ground_returned) and apr.returned > apr.ground_returned


def test_a_ground_return_above_the_return_is_refused():
    class Leaky(StubLagoon):
        def update(self):
            super().update()
            self._v["water_user_water__ground_return_volume_flux"][0] *= 1e3
    w = WaterUser("lagoon", Leaky(), str(LAGOON))
    with pytest.raises(BalanceError, match="ground return"):
        w.advance_day(0)


def test_the_stub_lagoons_mass_closes(tmp_path):
    cfg = tmp_path / "lagoon.toml"
    cfg.write_text(LAGOON.read_text() + 'species = ["nitrate"]\n')
    w = WaterUser("lagoon", StubLagoon(), str(cfg))
    assert w.ground_constituents == {"nitrate": "water_user_ground_return_water_nitrate__mass_flux"}
    w.inputs[w.inflow_var] = lambda t: 40.0 / DAY
    w.inputs["water_user_inflow_water_nitrate__mass_concentration"] = lambda t: 0.02
    out = gnd = 0.0
    for d in range(200):
        u = w.advance_day(d)
        out += u.constituents["nitrate"]
        gnd += u.ground_constituents["nitrate"]
        assert u.ground_constituents["nitrate"] <= u.constituents["nitrate"] + 1e-15
    stored = w.bmi._mass["nitrate"]
    np.testing.assert_allclose(out + stored, 200 * 40.0 * 0.02, rtol=1e-12)
    assert 0 < gnd < out


# ---------- coupled ----------
def _basin(cfg, run, days, **kw):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Basin(cfg, run=run, days=days, **kw)


def _config():
    cfg = C.load(EXAMPLE)
    cfg.run_folder = RUNS
    return cfg


@pytest.fixture(scope="module")
def run(swatplus):
    b = _basin(_config(), "lagoon-town", DAYS)
    b.run()
    t, start = b.ledger.table(), b.start
    b.finalize()
    return t, start


def lag(x):
    return np.r_[0.0, x[:-1]]


def test_the_plants_outflow_is_the_lagoons_inflow(run):
    t, _ = run
    # the run closed every day's pairs, these among them: utility outfall = user inflow = what it took in
    np.testing.assert_array_equal(t["utility:town:outfall"], t["user:lagoon:inflow"])
    np.testing.assert_allclose(t["user:lagoon:inflow_taken"], t["user:lagoon:inflow"], rtol=1e-9)
    assert np.all(t["user:lagoon:withdrawal"] == 0)  # it withdraws from no source
    # yesterday's sewer, the day it leaves the plant (all of it: no reuse)
    np.testing.assert_allclose(t["utility:town:plant_outflow"], lag(t["utility:town:sewer"]), rtol=1e-12)
    assert np.nansum(t["user:lagoon:inflow"]) > 0
    # nothing of the plant goes to a stream of its own: the lagoon's point source carries only the lagoon's discharge
    np.testing.assert_allclose(t[f"route:{PS}:requested"], t[f"user:lagoon:return_to:{PS}"], rtol=1e-12)


def test_the_discharge_in_the_permits_months_and_the_seepage_every_day(run):
    t, start = run
    months = np.array([(start + dt.timedelta(days=d)).month for d in range(DAYS)])
    out = t[f"user:lagoon:return_to:{PS}"]
    seep = t[f"user:lagoon:return_to:{GROUND}"]
    window = np.isin(months, [4, 5, 10, 11])
    assert np.all(out[~window] < 1e-9) and np.nansum(out[window]) > 0
    np.testing.assert_allclose(out + seep, t["user:lagoon:return"], rtol=1e-12)
    assert np.all(seep > 0)
    # each reached its model: SWAT+'s point source (its 4-byte rounding) and MODFLOW 6's WEL entry
    np.testing.assert_allclose(t[f"route:{PS}:delivered"], out, rtol=1e-6, atol=1e-9)
    np.testing.assert_allclose(t[f"route:{GROUND}:delivered"], seep, rtol=1e-9)


def test_the_lagoons_balance(run):
    t, _ = run
    k = "user:lagoon:"
    inflow, evap, ret = (np.nansum(t[k + x]) for x in ("inflow", "consumption", "return"))
    gain_in_storage = np.nansum(t[k + "storage_less_gain"]) + np.nansum(t[k + "gain"])
    np.testing.assert_allclose(inflow, evap + ret + gain_in_storage, rtol=1e-9)
    assert evap > 0
    # it held water over the winter: in January and February it took in more than it let go
    np.testing.assert_array_less(np.nansum(t[k + "return"][:59]), np.nansum(t[k + "inflow"][:59]))


def test_a_restart_carries_the_lagoon_on(swatplus):
    n, k = 160, 100  # the restart falls in April, a permit month: the lagoon's store must carry over exactly
    a = _basin(_config(), "lagoon-unbroken", n)
    a.run()
    ta = a.ledger.table()
    a.finalize()
    w = _basin(_config(), "lagoon-warm", n)
    w.run(k)
    w.save(RUNS / "lagoon-state")
    w.finalize()
    b = _basin(_config(), "lagoon-restarted", n, restart=RUNS / "lagoon-state")
    b.run()
    tb = b.ledger.table()
    b.finalize()
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key


def test_the_plants_mass_through_the_lagoon(swatplus, tmp_path):
    """On the nitrate example, the town's plant's nitrate and phosphorus are the lagoon's intake, and what its
    discharge and seepage report reaches SWAT+'s point source and the aquifer."""
    cfg = C.load(ROOT / "examples" / "synthetic" / "nitrate.toml")
    cfg.run_folder = RUNS
    town = C.load(EXAMPLE)
    cfg.point_sources = [("lagoon", "cha01")]
    cfg.wells = cfg.wells + [w for w in town.wells if w.name == "pw2"]
    cfg.ground = town.ground
    cfg.utilities = [dict(town.utilities[0], effluent={"nitrate": 0.02, "phosphorus": 0.004},
                          septic_effluent={"nitrate": 0.04, "phosphorus": 0.0})]
    lagoon = tmp_path / "lagoon.toml"
    lagoon.write_text(LAGOON.read_text() + 'species = ["nitrate", "phosphorus"]\n')
    cfg.users = cfg.users + [UserConfig("lagoon", "basinledger.testing:StubLagoon", lagoon, None, PS,
                                        ground_return=GROUND)]
    b = _basin(cfg, "lagoon-nitrate", 200)
    b.run()
    t = b.ledger.table()
    b.finalize()
    for sp in ("nitrate", "phosphorus"):
        np.testing.assert_allclose(t[f"user:lagoon:intake:{sp}:kg"], t[f"utility:town:{sp}:outfall:kg"], rtol=1e-9)
        assert np.nansum(t[f"utility:town:{sp}:outfall:kg"]) > 0
        sent = t[f"transport:{sp}:ground:lagoon:sent"] + t[f"transport:{sp}:point_source:lagoon:sent"]
        np.testing.assert_allclose(sent, t[f"user:lagoon:{sp}:kg"], rtol=1e-9, atol=1e-15)
        assert np.nansum(t[f"transport:{sp}:point_source:lagoon:unstated_m3"]) == 0
        assert np.nansum(t[f"transport:{sp}:ground:lagoon:received"]) > 0
        # the lagoon kept some: in > out over the run
        assert np.nansum(t[f"user:lagoon:intake:{sp}:kg"]) > np.nansum(t[f"user:lagoon:{sp}:kg"])


def test_a_component_without_an_inflow_is_refused(swatplus):
    cfg = _config()
    cfg.users[0].component = "basinledger.testing:SyntheticUser"
    cfg.users[0].config = None
    cfg.users[0].ground_return = None
    with pytest.raises(Exception, match="takes no inflow"):
        _basin(cfg, "lagoon-no-inflow", 5)


def test_a_ground_return_needs_the_component_to_report_one(swatplus, tmp_path):
    cfg = _config()
    cfg.users[0].variables = {"ground_return": "water_user_water__no_such_flux"}
    with pytest.raises(Exception, match="no_such_flux"):
        _basin(cfg, "lagoon-no-ground", 5)


def test_the_plants_mass_needs_the_lagoon_to_carry_it(swatplus):
    cfg = C.load(ROOT / "examples" / "synthetic" / "nitrate.toml")
    cfg.run_folder = RUNS
    town = C.load(EXAMPLE)
    cfg.point_sources = [("lagoon", "cha01")]
    cfg.wells = cfg.wells + [w for w in town.wells if w.name == "pw2"]
    cfg.ground = town.ground
    cfg.utilities = [dict(town.utilities[0], effluent={"nitrate": 0.02, "phosphorus": 0.004},
                          septic_effluent={"nitrate": 0.04, "phosphorus": 0.0})]
    # (the seepage's stated concentration answers the ground's own refusal; the plant's mass is still stopped)
    cfg.ground = [dataclasses.replace(g, concentration={"nitrate": 0.01, "phosphorus": 0.0}) for g in town.ground]
    cfg.users = cfg.users + [UserConfig("lagoon", "basinledger.testing:StubLagoon", LAGOON, None, PS,
                                        ground_return=GROUND)]
    with pytest.raises(Exception, match="plant's mass would stop at it"):
        _basin(cfg, "lagoon-no-mass", 5)


def test_waterledger_models_lagoon(swatplus, tmp_path):
    """The real lagoon (waterledger-models' WastewaterLagoonBmi; skipped until the installed package has it), on SWAT+'s
    station's weather: it takes in all the plant sends, withdraws nothing, gains the station's rain, and its
    discharge and seepage reach their models."""
    bmi = pytest.importorskip("waterledger_models.ponds.bmi")
    if not hasattr(bmi, "WastewaterLagoonBmi"):
        pytest.skip("waterledger-models without WastewaterLagoonBmi")
    (tmp_path / "lagoon.yaml").write_text("cells: [2000, 2000]\nstart_date: 2010-01-01\nlatitude: 42.1\n"
                                          "time_step: 86400\nend_time: 63072000\n")
    cfg = _config()
    u = cfg.users[0]
    u.component, u.config = "waterledger_models.ponds.bmi:WastewaterLagoonBmi", tmp_path / "lagoon.yaml"
    u.forcing = {"source": "swatplus", "station": "s35610n127290e"}
    b = _basin(cfg, "lagoon-waterledger", 400)
    b.run()
    t = b.ledger.table()
    b.finalize()
    k = "user:lagoon:"
    np.testing.assert_array_equal(t[k + "inflow_taken"], t["utility:town:outfall"])
    assert np.all(t[k + "withdrawal"] == 0) and np.nansum(t[k + "consumption"]) > 0
    assert np.nansum(t[k + "gain"]) > 0  # SWAT+'s station's rain on its cells (forcing.py)
    np.testing.assert_allclose(t[f"route:{PS}:delivered"], t[k + f"return_to:{PS}"], rtol=1e-6, atol=1e-9)
    np.testing.assert_allclose(t[f"route:{GROUND}:delivered"], t[k + f"return_to:{GROUND}"], rtol=1e-9)
    assert np.nansum(t[k + f"return_to:{PS}"]) > 0 and np.nansum(t[k + f"return_to:{GROUND}"]) > 0

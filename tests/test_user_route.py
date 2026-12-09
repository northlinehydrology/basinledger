"""A ``user:`` route (design 0028, B2): a user's return into another user's inflow, as a water system's outfall
already feeds a lagoon (``outfall = "user:<name>"``). A food plant's wastewater into its own stub lagoon: the plant's
return is the lagoon's inflow the same day, all of it taken in, and with transport its mass is the lagoon's intake.

- the config: the fed user's withdrawal reads ``user:<sender>``; one sender a user, a sender not fed itself;
- users alone: the plant's return = the lagoon's inflow = what it took in, every pair closed;
- coupled with transport: the plant's return's mass is the lagoon's intake, and its seepage and discharge carry
  what they report.
"""

from __future__ import annotations

import dataclasses
import warnings

import numpy as np
import pytest
from conftest import ROOT, RUNS

from basinledger import config as C
from basinledger.config import UserConfig

EX = ROOT / "examples" / "synthetic"
LAGOON = EX / "lagoon.toml"


def _run(cfg, name, days=30):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days)
    try:
        b.run()
        return b.ledger.table()
    finally:
        b.finalize()


def _lagoon(returns="outfall:lagoon", ground=None, config=LAGOON):
    return UserConfig("lagoon", "basinledger.testing:StubLagoon", config, None, returns, ground_return=ground)


def test_the_config(tmp_path):
    users = [UserConfig("mill", "x", None, "offsite:a", "user:lagoon"), _lagoon()]
    C.fed_users([], users)
    assert users[1].withdrawal == "user:mill"
    with pytest.raises(ValueError, match="one sender to a user"):
        C.fed_users([{"name": "town", "outfall": "user:lagoon"}],
                    [UserConfig("mill", "x", None, "offsite:a", "user:lagoon"), _lagoon()])
    with pytest.raises(ValueError, match="no \\[\\[users\\]\\] 'pond'"):
        C.fed_users([], [UserConfig("mill", "x", None, "offsite:a", "user:pond")])
    with pytest.raises(ValueError, match="returns to the models"):
        C.fed_users([], [UserConfig("mill", "x", None, "offsite:a", "user:lagoon"), _lagoon("user:pond"),
                         UserConfig("pond", "x", None, None, "outfall:x")])
    with pytest.raises(ValueError, match="that user doesn't return to it"):
        C.fed_users([], [UserConfig("pond", "x", None, "user:mill", "outfall:x")])


def test_a_users_return_is_another_users_inflow(tmp_path):
    cfg = C.load(EX / "users_alone.toml")
    cfg.run_folder = RUNS
    cfg.users = [dataclasses.replace(cfg.users[0], name="mill", returns="user:lagoon"), _lagoon()]
    t = _run(cfg, "user-route")
    np.testing.assert_allclose(t["user:lagoon:inflow"], t["user:mill:return"], rtol=1e-12)
    np.testing.assert_allclose(t["user:lagoon:inflow_taken"], t["user:lagoon:inflow"], rtol=1e-12)
    assert np.nansum(t["user:lagoon:inflow"]) > 0
    assert not [k for k in t if k.startswith("route:user:")]


@pytest.mark.slow
def test_the_mass_through_a_users_lagoon(swatplus, tmp_path):
    cfg = C.load(EX / "transport.toml")
    cfg.run_folder = RUNS
    town = C.load(EX / "lagoon_town.toml")
    cfg.ground = town.ground
    lagoon = tmp_path / "lagoon.toml"
    lagoon.write_text(LAGOON.read_text().replace("discharge_months = [4, 5, 10, 11]", "discharge_months = [1, 2]")
                      + 'species = ["chloride"]\n')
    plant = cfg.users[0]
    plant.returns = "user:lagoon"
    cfg.users = [plant, _lagoon("outfall:lagoon", "ground:lagoon", lagoon)]
    t = _run(cfg, "user-route-mass", 40)
    np.testing.assert_allclose(t["user:lagoon:intake:chloride:kg"], t["user:plant:chloride:kg"], rtol=1e-12)
    assert np.nansum(t["user:lagoon:intake:chloride:kg"]) > 0
    np.testing.assert_allclose(t["transport:chloride:ground:lagoon:sent"], t["user:lagoon:chloride:kg_to:ground:lagoon"],
                               rtol=1e-12, atol=1e-15)

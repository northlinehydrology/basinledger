"""Water users' parameters in calibration (design 0028, B8): model ``user``, target ``<user>:<setting>`` or
``utility:<system>:<setting>``, a multiplier on that setting, put into a copy of the component's config (or the
system's own table) before it starts.

- the targets read, and refused: a name the run doesn't have, no setting, a setting given twice;
- a setting multiplied: a number, a list's numbers, a customer class by its name; a string or a missing key refused;
- a run: the synthetic user's withdrawal doubled, and a town component's indoor use, every pair closed.
"""

from __future__ import annotations

import dataclasses
import warnings

import numpy as np
import pytest
from conftest import ROOT, RUNS
from test_town_component import alone

from basinledger import config as C
from basinledger.calibration import Parameter, calibrated_config, calibrated_system, user_parameters
from basinledger.units import DAY

EX = ROOT / "examples" / "synthetic"


def P(target, value=2.0, name=None):
    return Parameter(name or target.replace(":", "_"), "user", target, value, 0.1, 10.0)


def test_the_targets():
    got = user_parameters([P("plant:withdrawal"), P("utility:town:customers.homes.demand", 1.5),
                           Parameter("k", "modflow6", "npf.k:all", 1.0, 0.1, 10.0)], ["plant"], ["town"])
    assert got == {"plant": [(("withdrawal",), 2.0, "plant_withdrawal")],
                   "utility:town": [(("customers", "homes", "demand"), 1.5, "utility_town_customers.homes.demand")]}
    with pytest.raises(ValueError, match="no \\[\\[users\\]\\] 'mill'"):
        user_parameters([P("mill:withdrawal")], ["plant"], [])
    with pytest.raises(ValueError, match="no \\[\\[utilities\\]\\] 'city'"):
        user_parameters([P("utility:city:losses")], ["plant"], ["town"])
    with pytest.raises(ValueError, match="<user>:<setting>"):
        user_parameters([P("plant")], ["plant"], [])
    with pytest.raises(ValueError, match="also parameter"):
        user_parameters([P("plant:withdrawal", name="a"), P("plant:withdrawal", name="b")], ["plant"], [])


def test_a_setting_multiplied(tmp_path):
    town = {"name": "town", "losses": 0.1,
            "customers": [{"name": "homes", "demand": [1.0] * 12, "sewered": 0.8, "consumed": 0.2},
                          {"name": "shops", "demand": 0.5}]}
    ch = user_parameters([P("utility:town:customers.homes.demand", 1.5), P("utility:town:losses", 0.5)], [], ["town"])
    out = calibrated_system(ch["utility:town"], town)
    assert out["customers"][0]["demand"] == [1.5] * 12 and out["losses"] == 0.05
    assert out["customers"][1]["demand"] == 0.5 and town["customers"][0]["demand"] == [1.0] * 12  # a copy
    for target, match in (("utility:town:customers.pool.demand", "no table named 'pool'"),
                          ("utility:town:leaks", "has no leaks"), ("utility:town:name", "a number or a list")):
        with pytest.raises(ValueError, match=match):
            calibrated_system(user_parameters([P(target)], [], ["town"])["utility:town"], town)
    cfg = tmp_path / "u.toml"
    cfg.write_text('withdrawal = 0.006\nseries = "u.toml"\n[classes]\nindoor = 2.0\n')
    path = calibrated_config(user_parameters([P("plant:classes.indoor", 3.0)], ["plant"], [])["plant"], cfg,
                             tmp_path / "out", "user plant")
    import tomllib
    got = tomllib.loads(path.read_text())
    assert got["classes"] == {"indoor": 6.0} and got["withdrawal"] == 0.006
    assert got["series"] == str(cfg.resolve())  # a relative path, made absolute against the original's folder


def _run(cfg, name, params, days=5):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days, parameters=params)
    try:
        b.run()
        return b.ledger.table(), b.folder
    finally:
        b.finalize()


def test_a_users_withdrawal_calibrated(tmp_path):
    cfg = C.load(EX / "users_alone.toml")
    cfg.run_folder = RUNS
    base, _ = _run(cfg, "user-params-base", [])
    cfg = C.load(EX / "users_alone.toml")
    cfg.run_folder = RUNS
    t, folder = _run(cfg, "user-params", [P("plant:withdrawal", 2.0)])
    np.testing.assert_allclose(t["user:plant:withdrawal"], 2.0 * np.asarray(base["user:plant:withdrawal"]),
                               rtol=1e-12)
    assert (folder / "users" / "plant" / "calibrated.toml").exists()


def test_a_town_components_setting_calibrated(tmp_path):
    t, folder = _run(alone(tmp_path, {"base_temperature": 5.0, "indoor": 0.002}), "town-params",
                     [P("utility:town:indoor", 1.5)], days=None)
    np.testing.assert_allclose(t["utility:town:delivered:indoor"], 1.5 * 0.002 * DAY, rtol=1e-12)
    assert (folder / "utilities" / "town" / "calibrated.toml").exists()


def test_a_component_setting_it_lacks_is_refused(tmp_path):
    cfg = C.load(EX / "users_alone.toml")
    cfg.run_folder = RUNS
    cfg.users = [dataclasses.replace(cfg.users[0], config=None)]
    with pytest.raises(ValueError, match="no config file"):
        _run(cfg, "user-params-none", [P("plant:withdrawal")])

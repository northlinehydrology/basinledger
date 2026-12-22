"""A constrained user's standalone pass (design 0028, decision 2; B20): a user (or a system's component) whose config
says ``mode = "constrained"`` and gives no ``model_totals`` is first run on its own in free mode over the run's own
forcing, its withdrawal added up by its record's periods (whole periods only), and starts from its config with those
totals, so a run needs nothing precomputed.

- a user: its model totals are its free run's months, the partial last month left out, and the coupled run starts
  from the written config;
- by year, and a config that gives its totals, or isn't constrained, left as it is;
- a town's component (B3) the same way; one reporting its outdoor water
  (``water_user_outdoor_water__withdrawal_volume_flux``) gets ``model_outdoor_totals`` beside, its free run's sums,
  and one that doesn't gets nothing more.
"""

from __future__ import annotations

import dataclasses
import tomllib
import warnings

import numpy as np
import pytest
from conftest import ROOT, RUNS
from test_town_component import alone

from basinledger import config as C
from basinledger.testing import SyntheticTown

EX = ROOT / "examples" / "synthetic"


def _run(cfg, name, days):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days)
    try:
        b.run()
        return b.ledger.table(), b.folder
    finally:
        b.finalize()


def _user(tmp_path, extra, name="plant.toml"):
    p = tmp_path / name
    p.write_text((EX / "user.toml").read_text() + extra)
    cfg = C.load(EX / "users_alone.toml")
    cfg.run_folder = RUNS
    cfg.users = [dataclasses.replace(cfg.users[0], config=p)]
    return cfg


def test_a_constrained_users_totals(tmp_path):
    t, folder = _run(_user(tmp_path, 'mode = "constrained"\n'), "standalone-pass", 70)  # Jan, Feb and part of March
    got = tomllib.loads((folder / "users" / "plant" / "constrained.toml").read_text())
    assert got["mode"] == "constrained" and set(got["model_totals"]) == {"2010-01", "2010-02"}
    w = np.asarray(t["user:plant:withdrawal"])  # the synthetic user runs alike in every mode
    np.testing.assert_allclose(got["model_totals"]["2010-01"], w[:31].sum(), rtol=1e-12)
    np.testing.assert_allclose(got["model_totals"]["2010-02"], w[31:59].sum(), rtol=1e-12)
    free = tomllib.loads((folder / "users" / "plant" / "standalone.toml").read_text())
    assert free["mode"] == "free" and "model_totals" not in free


@pytest.mark.parametrize("extra, written", [('mode = "constrained"\nrecord_granularity = "year"\n', {}),
                                            ('mode = "constrained"\nmodel_totals = {"2010-01" = 1.0}\n', None),
                                            ('mode = "free"\n', None)])
def test_what_is_written(tmp_path, extra, written):
    _, folder = _run(_user(tmp_path, extra), "standalone-pass-cases", 40)
    path = folder / "users" / "plant" / "constrained.toml"
    if written is None:
        assert not path.exists()
    else:  # 40 days of 2010: no whole year
        assert tomllib.loads(path.read_text())["model_totals"] == written


def test_a_constrained_town(tmp_path):
    t, folder = _run(alone(tmp_path, {"base_temperature": 5.0, "mode": '"constrained"'}), "standalone-town", 31)
    got = tomllib.loads((folder / "users" / "utility_town" / "constrained.toml").read_text())
    np.testing.assert_allclose(got["model_totals"]["2010-01"], np.sum(t["utility:town:component:withdrawal"]),
                               rtol=1e-12)
    assert "model_outdoor_totals" not in got  # SyntheticTown reports no outdoor withdrawal


OUTDOOR = "water_user_outdoor_water__withdrawal_volume_flux"


class OutdoorTown(SyntheticTown):
    """SyntheticTown with its outdoor water in production terms (its delivered outdoor over 1 - loss_share)."""

    def __init__(self):
        super().__init__()
        self._outputs[OUTDOOR] = "m3 s-1"

    def update(self):
        super().update()
        self._v[OUTDOOR][0] = self._v["water_user_outdoor_water__volume_flux"][0] / (1.0 - self.p["loss_share"])


def test_a_constrained_towns_outdoor_totals(tmp_path):
    cfg = alone(tmp_path, {"base_temperature": 5.0, "mode": '"constrained"'},
                component="test_standalone_pass:OutdoorTown")
    t, folder = _run(cfg, "standalone-town-outdoor", 45)  # Jan and part of Feb (the campus's
    # weather has 60 days)
    got = tomllib.loads((folder / "users" / "utility_town" / "constrained.toml").read_text())
    assert set(got["model_totals"]) == set(got["model_outdoor_totals"]) == {"2010-01"}
    w = np.asarray(t["utility:town:component:withdrawal"])  # the coupled run is its free run: nothing limits it
    out = np.asarray(t["utility:town:delivered:outdoor"]) / 0.9  # all delivered, grossed by the loss share
    assert out[:31].sum() > 0
    np.testing.assert_allclose(got["model_totals"]["2010-01"], w[:31].sum(), rtol=1e-12)
    np.testing.assert_allclose(got["model_outdoor_totals"]["2010-01"], out[:31].sum(), rtol=1e-9)
    free = tomllib.loads((folder / "users" / "utility_town" / "standalone.toml").read_text())
    assert free["mode"] == "free" and "model_outdoor_totals" not in free


@pytest.mark.slow
def test_waterledger_models_supply_system(tmp_path):
    """waterledger-models' SupplySystemBmi (S3), constrained on a synthetic monthly record, its weather [forcing]'s
    campus place (temperature and precipitation; the rest not given, NaN): the pass writes both totals, the component
    accepts them, and its January production in the coupled run is the record's."""
    s = pytest.importorskip("waterledger_models.users.supply_system")
    if not hasattr(s, "OUTDOOR_W"):
        pytest.skip("needs SupplySystemBmi with water_user_outdoor_water__withdrawal_volume_flux")
    (tmp_path / "record.csv").write_text("date,withdrawal_m3\n2010-01,30000\n2010-02,28000\n")
    (tmp_path / "town.toml").write_text('start_date = 2010-01-01\nmode = "constrained"\n'
                                        f'record = "{(tmp_path / "record.csv").as_posix()}"\n'
                                        'record_granularity = "month"\npeople = 1000\nsewered_share = 0.9\n'
                                        'latitude = 42.0\nelevation_m = 250\n')
    cfg = C.load(EX / "users_alone.toml")
    cfg.run_folder = RUNS
    cfg.forcing = {"campus": EX / "weather" / "campus.csv"}
    unmeasured = ("atmosphere_bottom_air_water~vapor__relative_saturation",
                  "land_surface_radiation~incoming~shortwave__energy_flux",
                  "atmosphere_bottom_air_flow__reference_height_speed",
                  "atmosphere_bottom_air__reference_evapotranspiration_volume_flux")
    cfg.utilities = [{"name": "town", "component": "waterledger_models.users.supply_system:SupplySystemBmi",
                      "config": str(tmp_path / "town.toml"), "forcing": {"source": "forcing", "place": "campus"},
                      "inputs": dict.fromkeys(unmeasured, float("nan")), "outfall": "outfall:plant",
                      "ground_to": "offsite:septic", "land_to": "offsite:lawns",
                      "sources": [{"route": "offsite:wells", "share": 1.0}]}]
    t, folder = _run(cfg, "standalone-supply-system", 45)
    got = tomllib.loads((folder / "users" / "utility_town" / "constrained.toml").read_text())
    assert set(got["model_totals"]) == set(got["model_outdoor_totals"]) == {"2010-01"}
    assert got["model_totals"]["2010-01"] > 0 and 0 <= got["model_outdoor_totals"]["2010-01"] <= \
        got["model_totals"]["2010-01"]
    np.testing.assert_allclose(np.sum(t["utility:town:component:withdrawal"][:31]), 30000.0, rtol=1e-9)

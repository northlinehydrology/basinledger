"""Ground and land returns that leave the area: ``offsite:<name>`` for a system's ``ground_to`` and ``land_to`` (B3) and
a user's ``ground_return`` and ``land_return`` (B1), in any run, booked as leaving, with no model behind it (a service
area outside the models' domain, or a run with none). A ground: or land: route still needs its model.

- a town's component with no models: its septic water and leaks, and its lawns' water, leave offsite the next day,
  every pair closed; ground: in the same run refused;
- a user with no models: its ground and land parts leave offsite the same day, with their mass, every pair closed;
- the keys read.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from conftest import ROOT, RUNS
from test_returns_by_destination import _run
from test_town_component import alone

from basinledger import config as C
from basinledger import chain as CH

EX = ROOT / "examples" / "synthetic"


def test_the_keys_read():
    spec = CH._component("town", {"component": "x:Y", "ground_to": "offsite:septic", "land_to": "offsite:lawns"}, None)
    assert spec["ground_to"] == "offsite:septic" and spec["land_to"] == "offsite:lawns"
    with pytest.raises(ValueError, match="ground_to is a ground: route or offsite"):
        CH._component("town", {"component": "x:Y", "ground_to": "outfall:x"}, None)
    for d in ("ground", "land"):
        assert C._return_part(None, {"name": "mill", "return": "outfall:x", f"{d}_return": "offsite:y"}, d) == \
            "offsite:y"


def test_a_towns_septic_and_lawns_offsite(tmp_path):
    town = {"base_temperature": 5.0, "septic": 0.3, "leaks": 0.5, "to_land": 0.4}
    cfg = alone(tmp_path, town, ground_to="offsite:septic", land_to="offsite:lawns")
    t = _run(cfg, "offsite-town", days=30)
    k = "utility:town:"
    ground, land = np.asarray(t[k + "component:ground"]), np.asarray(t[k + "component:land"])
    assert (ground > 0).all() and (land > 0).any()
    # held overnight, then leaving: the route takes what the system sends it, and nothing reaches a model
    np.testing.assert_allclose(t[k + "to_ground:offsite:septic"][1:], ground[:-1], rtol=1e-12)
    np.testing.assert_allclose(np.nan_to_num(t[k + "to_land:offsite:lawns"][1:]), land[:-1], rtol=1e-12)  # (a day
    # with none books none)
    for r, back in (("offsite:septic", ground), ("offsite:lawns", land)):
        np.testing.assert_allclose(t[f"route:{r}:requested"], t[f"route:{r}:delivered"], rtol=0)
        np.testing.assert_allclose(t[f"route:{r}:delivered"][1:], back[:-1], rtol=1e-12)
    cfg = alone(tmp_path, town, ground_to="ground:septic")
    with pytest.raises(ValueError, match="needs a \\[modflow6\\] model"):
        _run(cfg, "offsite-town-ground", days=2)


def test_a_users_ground_and_land_parts_offsite(tmp_path):
    p = tmp_path / "parts.toml"
    p.write_text((EX / "user.toml").read_text() + "\nparts = {ground = 0.25, land = 0.15}\n")
    cfg = C.load(EX / "users_alone.toml")
    cfg.run_folder = RUNS
    cfg.users = [dataclasses.replace(cfg.users[0], config=p, ground_return="offsite:x",
                                     land_return="offsite:fields")]
    t = _run(cfg, "offsite-user", days=20)
    k = "user:plant:"
    r, kg = np.asarray(t[k + "return"]), np.asarray(t[k + "dissolved_solids:kg"])
    for route, share in (("offsite:x", 0.25), ("offsite:fields", 0.15), ("outfall:creek", 0.6)):
        np.testing.assert_allclose(t[k + f"return_to:{route}"], share * r, rtol=1e-12)  # the same day, no hold
        np.testing.assert_allclose(t[f"route:{route}:delivered"], share * r, rtol=1e-12)
        np.testing.assert_allclose(t[k + f"dissolved_solids:kg_to:{route}"], share * kg, rtol=1e-12)

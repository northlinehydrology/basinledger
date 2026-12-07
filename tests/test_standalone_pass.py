"""A constrained user's standalone pass (design 0028, decision 2; B20): a user (or a system's component) whose config
says ``mode = "constrained"`` and gives no ``model_totals`` is first run on its own in free mode over the run's own
forcing, its withdrawal added up by its record's periods (whole periods only), and starts from its config with those
totals, so a run needs nothing precomputed.

- a user: its model totals are its free run's months, the partial last month left out, and the coupled run starts
  from the written config;
- by year, and a config that gives its totals, or isn't constrained, left as it is;
- a town's component (B3) the same way.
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

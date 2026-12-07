"""Delivered water back to the user (design 0028, B4): a component that takes
``water_user_water__delivered_volume_flux`` gets what its source delivered yesterday, the day's mean rate (NaN on the
run's first day), so a user that keeps state (a tank, a deficit) carries what it actually got. A well on a WEL
package with AUTO_FLOW_REDUCE pumps less than asked: its route books the shortfall
(``requested = delivered + shortfall``), and the user gets its withdrawal at the share pumped.

- users alone, offsite: what it withdrew is what was delivered, given back the next day;
- a well that pumps less (the synthetic small aquifer's thin convertible top layer, Newton, AUTO_FLOW_REDUCE): the
  shortfall booked and paired, the user given its share, every pair closed.
"""

from __future__ import annotations

import dataclasses
import math
import warnings

import numpy as np
from conftest import ROOT, RUNS

from basinledger import config as C
from basinledger.units import DAY

EX = ROOT / "examples" / "synthetic"


def _user_toml(tmp_path, extra=""):
    p = tmp_path / "user.toml"
    p.write_text((EX / "user.toml").read_text() + "delivered_input = true\n" + extra)
    return p


def _run(cfg, name, days):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days)
    try:
        b.run()
        seen = dict(b.users[0][1].bmi.delivered_seen)
        return b.ledger.table(), seen
    finally:
        b.finalize()


def _given_back(t, seen, user, days):
    """The component saw NaN on day 0, and each later day the day before's delivered water as a rate."""
    assert math.isnan(seen[0])
    back = np.asarray(t[f"user:{user}:delivered_back"])
    for d in range(1, days):
        np.testing.assert_allclose(seen[d], back[d - 1] / DAY, rtol=1e-12)


def test_what_was_withdrawn_comes_back(tmp_path):
    cfg = C.load(EX / "users_alone.toml")
    cfg.run_folder = RUNS
    cfg.users = [dataclasses.replace(cfg.users[0], config=_user_toml(tmp_path))]
    t, seen = _run(cfg, "delivered-back", 5)
    np.testing.assert_allclose(t["user:plant:delivered_back"], t["user:plant:withdrawal"], rtol=1e-15)
    _given_back(t, seen, "plant", 5)


def test_a_well_that_pumps_less(libmf6, tmp_path):
    cfg = C.load(EX / "groundwater.toml")
    cfg.run_folder = RUNS
    cfg.mf6_builder = "model:build_small"
    cfg.mf6_builder_args = dict(top=90.0, upper=88.2, newton=True, strt=88.6, auto_flow_reduce=0.5)
    cfg.wells = [dataclasses.replace(cfg.wells[0], cell=(0, 5, 6))]  # the small aquifer's well, in the top layer
    cfg.rules, cfg.outputs = [], {}
    cfg.users = [dataclasses.replace(cfg.users[0], config=_user_toml(tmp_path))]
    days = 6
    t, seen = _run(cfg, "delivered-back-well", days)
    r = "route:well:pw1:"
    asked, got, short = (np.asarray(t[r + x]) for x in ("requested", "delivered", "shortfall"))
    assert (short > 0.01 * asked).all() and (got > 0).all()  # it pumps less, and something
    np.testing.assert_allclose(asked, got + short, rtol=1e-12)
    w = np.asarray(t["user:plant:withdrawal"])
    np.testing.assert_allclose(t["user:plant:delivered_back"], w * got / asked, rtol=1e-12)
    _given_back(t, seen, "plant", days)

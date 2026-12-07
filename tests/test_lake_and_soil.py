"""More in the rules' state and the users' forcing (design 0028, B6): a coupled lake's stage and an HRU's soil (water
and temperature) at the end of yesterday, for rules (``State.stage``, ``State.soil_water``,
``State.soil_temperature``) and as a user's inputs (``soil``); and the ``lake_level`` rule, which runs a transfer to
hold a lake's level in a band, in a season, unless a downstream channel is low.

- lake_level by construction: the band kept between days, the season, a veto, the rate within the capacity, the
  settings refused;
- coupled (the synthetic foreign model's pond on Osu_1hru's reservoir, LAK active): the rule's stage is the lake's
  start-of-day stage, and the transfer runs at its rate;
- a user given its field's soil: each day the component sees SWAT+'s soil at the end of yesterday.
"""

from __future__ import annotations

import datetime as dt
import warnings

import numpy as np
import pytest
from conftest import ROOT, RUNS

from basinledger import config as C
from basinledger import rules as R
from basinledger.config import UserConfig

EX = ROOT / "examples" / "synthetic"


def _state(day, stage, memory, flow=1.0, date=dt.date(2010, 7, 1)):
    return R.State(day=day, flows={"cha01": flow}, head_at=None, memory=memory, capacities={"aug": 0.01},
                   stages={"res01": stage}, date=date)


def test_lake_level_by_construction():
    m = {}
    kw = dict(transfer="aug", lake="res01", on_below=10.0, off_above=10.5)
    rate = lambda st, **x: R.lake_level(st, **{**kw, **x})["transfer:aug"]["rate"]  # noqa: E731
    assert R.lake_level(_state(0, 9.0, m), **kw) == {}                     # nothing read before the first day
    assert rate(_state(1, 10.2, m)) == 0.0                                 # in the band, off: stays off
    assert rate(_state(2, 9.9, m)) == 0.01                                 # below: on, at the capacity
    assert rate(_state(3, 10.3, m)) == 0.01                                # in the band, on: stays on
    assert rate(_state(4, 10.5, m)) == 0.0                                 # back at off_above: off
    assert rate(_state(5, 9.0, m), rate=0.004) == 0.004                    # a rate below the capacity
    assert rate(_state(6, 9.0, m), rate=0.1) == 0.01                       # and never above it
    assert rate(_state(7, 9.0, m, date=dt.date(2010, 1, 5)), season=["05-01", "09-30"]) == 0.0
    assert rate(_state(8, 9.0, m, date=dt.date(2010, 1, 5)), season=["11-01", "02-28"]) == 0.01  # over the new year
    assert rate(_state(9, 9.0, m, flow=0.001), vetoes=[{"channel": "cha01", "below": 0.002}]) == 0.0
    with pytest.raises(ValueError, match="off_above"):
        R.check("lake_level", {**kw, "off_above": 9.0}, "rule aug")
    with pytest.raises(ValueError, match="takes transfer, lake and on_below"):
        R.check("lake_level", {"transfer": "aug", "lake": "res01"}, "rule aug")
    with pytest.raises(ValueError, match="a veto is"):
        R.check("lake_level", {**kw, "vetoes": [{"channel": "cha01"}]}, "rule aug")
    with pytest.raises(KeyError, match="no lake 'res02'"):
        R.lake_level(_state(1, 9.0, {}), **{**kw, "lake": "res02"})


def test_a_lake_level_rule_coupled(swatplus):
    from test_lakes import with_the_pond

    from basinledger.driver import Basin
    cfg = with_the_pond("active", swatplus)
    cfg.places_of_use = list(cfg.places_of_use) + [("lift", "cha01")]
    cfg.point_sources = list(cfg.point_sources) + [("into_pond", "res:res01")]
    cfg.transfers = [{"name": "aug", "from": "swat:place_of_use:lift", "to": "swat:point_source:into_pond",
                      "capacity": 0.0005}]
    cfg.rules = list(cfg.rules) + [{"name": "hold the pond", "kind": "lake_level", "transfer": "aug",
                                    "lake": "res01", "on_below": 1e4, "rate": 0.0002}]  # always below: always on
    seen = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="lake-level-rule", days=20)
        state = b._state
        b._state = lambda: (s := state(), seen.append(dict(s.stages)))[0]
        try:
            b.run()
            t = b.ledger.table()
        finally:
            b.finalize()
    stage = np.asarray(t["lake:res01:stage_m"])
    np.testing.assert_allclose([s["res01"] for s in seen[1:]], stage[1:], rtol=1e-12)  # the day's start
    rate = np.asarray(t["transfer:aug:rate"])  # m3 s-1, the rule's
    assert rate[0] == 0.0
    np.testing.assert_allclose(rate[1:], 0.0002, rtol=1e-12)


def test_a_users_fields_soil(swatplus, tmp_path):
    from basinledger.driver import Basin
    from basinledger.users import SOIL_FC, SOIL_TEMPERATURE, SOIL_WATER
    user = tmp_path / "farm.toml"
    user.write_text((EX / "small_user.toml").read_text() + "soil_input = true\n")
    cfg = C.load(EX / "surface.toml")
    cfg.run_folder = RUNS
    cfg.rules, cfg.utilities = [], []
    cfg.users = [UserConfig(name="farm", component="basinledger.testing:SyntheticUser", config=user,
                            withdrawal="offsite:farm", returns="outfall:farm", soil={"hrus": ["hru0001"]})]
    days, read = 15, []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="soil-inputs", days=days)
        day = b._user_day

        def spy(L, rt, u, wu, d, month):  # SWAT+'s own soil as the user steps: yesterday's end
            sw = b.sw
            fc = sum(v for n, v in zip(sw.names(SOIL_FC), sw.get(SOIL_FC)) if n.startswith("hru0001:"))
            top = dict(zip(sw.names(SOIL_TEMPERATURE), sw.get(SOIL_TEMPERATURE)))["hru0001:1"]
            read.append((dict(zip(sw.names(SOIL_WATER), sw.get(SOIL_WATER)))["hru0001"], fc, top))
            return day(L, rt, u, wu, d, month)
        b._user_day = spy
        try:
            b.run()
            seen = b.users[0][1].bmi.soil_seen
        finally:
            b.finalize()
    np.testing.assert_allclose([seen[d] for d in range(days)], read, rtol=1e-12)
    water = np.array([x[0] for x in read])
    assert water.std() > 0 and (water > 0).all() and read[0][1] > 0  # it changes, and is the HRU's

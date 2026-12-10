"""Small users spread over the channels they draw on (design 0028, B14): a place of use over several channels by
weight, ``{name, channels = [{channel, weight}, ...]}``, is an intake ``<name>_<i>`` on each channel and its route a
group of them, its request split by the weights and its water what they delivered together; and ``land_hrus``, a
``land:`` route's HRUs from an area (a HUC-12) and land uses, weighted by area.

- the config: the intakes and weights, and the refusals;
- a run: a plant short on a spread intake (Osu_1hru has one channel, so both intakes are on it, the first senior):
  each intake asked its weight's share, the route's water theirs added up, the user's day scaled by it;
- the HRU list: Ames_sub1's HRUs in an area with a land use, by area.
"""

from __future__ import annotations

import csv

import numpy as np
import pytest
from conftest import ROOT, RUNS
from test_intakes import _reported

from basinledger import config as C
from basinledger.config import UserConfig
from basinledger.coupling import swatplus as S
from basinledger.placement import land_hrus

EX = ROOT / "examples" / "synthetic"


def test_the_config(tmp_path):
    got = C._places_of_use(tmp_path, [{"name": "mill", "channel": "cha01"},
                                      {"name": "farms", "channels": [{"channel": "cha01", "weight": 3},
                                                                     {"channel": "cha02", "weight": 1}]}])
    assert got == {"places_of_use": [("mill", "cha01"), ("farms_1", "cha01"), ("farms_2", "cha02")],
                   "place_groups": {"farms": (("farms_1", 0.75), ("farms_2", 0.25))}}
    with pytest.raises(ValueError, match="weights above 0"):
        C._places_of_use(tmp_path, [{"name": "farms", "channels": [{"channel": "cha01", "weight": 0}]}])
    with pytest.raises(ValueError, match="named twice"):
        C._places_of_use(tmp_path, [{"name": "farms_1", "channel": "cha01"},
                                    {"name": "farms", "channels": [{"channel": "cha01", "weight": 1}]}])


def test_a_user_on_a_spread_intake(swatplus, tmp_path):
    if not S.places_of_use_fixed():
        pytest.skip("needs swatplus-bmi 0.14.0 or later (SWAT+'s place-of-use fix)")
    from basinledger.driver import Basin
    cfg = C.load(EX / "surface.toml")
    cfg.run_folder = RUNS
    spread = C._places_of_use(tmp_path, [{"name": "farms", "channels": [{"channel": "cha01", "weight": 3},
                                                                       {"channel": "cha01", "weight": 1}]}])
    cfg.places_of_use, cfg.place_groups = spread["places_of_use"], spread["place_groups"]
    cfg.point_sources, cfg.utilities, cfg.rules = [("farms_outfall", "cha01")], [], []
    start = S._period(cfg.swat_project)[0]
    cfg.users = [UserConfig(name="farms", component="basinledger.generic:ReportedUser",
                            config=_reported(tmp_path, "farms", start, 0.004, 0.05),
                            withdrawal="swat:place_of_use:farms", returns="swat:point_source:farms_outfall")]
    b = Basin(cfg, run="spread-intake", days=120)
    try:
        b.run()
        t = b.ledger.table()
    finally:
        b.finalize()
    r, k = "route:swat:place_of_use:farms", "user:farms:"
    asked = np.asarray(t[r + ":requested"])
    np.testing.assert_allclose(t[r + "_1:requested"], 0.75 * asked, rtol=1e-12)
    np.testing.assert_allclose(t[r + "_2:requested"], 0.25 * asked, rtol=1e-12)
    for x in ("delivered", "shortfall"):
        np.testing.assert_allclose(t[f"{r}:{x}"], np.asarray(t[f"{r}_1:{x}"]) + t[f"{r}_2:{x}"], rtol=1e-12)
    share = np.asarray(t[k + "delivered_share"])
    assert (share < 0.99).sum() > 5 and (share > 0.999).sum() > 5  # short days, and not
    np.testing.assert_allclose(t[k + "delivered"], t[r + ":delivered"], rtol=1e-6, atol=1e-9)


def test_a_land_routes_hrus_from_an_area(swatplus, tmp_path):
    walk = tmp_path / "hru_huc12.csv"
    with open(walk, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["hru", "area"])
        w.writerows((f"hru{i:04d}", "area_a" if i <= 6 else "area_b") for i in range(1, 13))
    out = tmp_path / "farms_hrus.csv"
    got = land_hrus(swatplus / "Ames_sub1", walk, "area_a", ["cosy_lum"], out)
    assert [h for h, _ in got] == ["hru0001", "hru0003", "hru0004", "hru0005", "hru0006"]  # hru0002 is corn
    np.testing.assert_allclose([x for _, x in got], 0.2, rtol=1e-12)  # Ames_sub1's HRUs are all 1.005 ha
    land = C._land(tmp_path / "basin.toml", {"name": "farms", "hrus": str(out)})
    assert [h for h, _ in land.hrus] == [h for h, _ in got]
    with pytest.raises(ValueError, match="none of its 6 HRUs"):
        land_hrus(swatplus / "Ames_sub1", walk, "area_b", "mntill_corn_lum")

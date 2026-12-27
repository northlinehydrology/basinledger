"""A water system with customers, coupled (chain.py; docs/design.md, "Water systems with customers").

On the synthetic example, a town draws from an intake on Osu_1hru's channel first (up to 0.003 m3 s-1, often more
than the channel gives) and then from the well pw1:
- its homes' demand changes by month, 70% to the sewer;
- its edge is on septic, 90% to a drainfield;
- half its losses leak to the ground;
- a data center on the town returns 20% of what it gets to the sewer;
- a second system cools with the town's plant effluent.

Each day the system's day scales by the share of production its sources delivered, and its returns leave the next
day. Septic water and leaks go into the aquifer through ``ground:`` routes, and the plant sends yesterday's sewer
less what the reuse took. Every pair closes, and MODFLOW 6's budget closes with the ground returns.

A record-driven class's water put on the land (``land``, ``land_to``): a reuse system on an intake that is often
short, its daily record put on SWAT+'s fields (``land:<name>``, ``[[land]]``) and offsite by share, the next day.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest
from conftest import ROOT, RUNS

from basinledger import config as C
from basinledger.config import UserConfig
from basinledger.coupling import swatplus as S
from basinledger.driver import Basin

pytestmark = pytest.mark.slow

DAY = 86400.0
DAYS = 240


@pytest.fixture(scope="module")
def run(swatplus, tmp_path_factory):
    tmp = tmp_path_factory.mktemp("systems")
    cfg = C.load(ROOT / "examples" / "synthetic" / "surface.toml")
    cfg.run_folder = RUNS
    cfg.places_of_use = [("town_intake", "cha01")]
    cfg.point_sources = [("wwtp", "cha01")]
    cfg.rules = []
    cfg.ground = [C.WellConfig("edge", "wel_ground", (0, 20, 31), True),
                  C.WellConfig("mains", "wel_ground", (0, 12, 20), True)]
    cfg.utilities = [
        {"name": "town", "outfall": "swat:point_source:wwtp", "losses": 0.1,
         "leaks": {"share": 0.5, "to": "ground:mains"},
         "sources": [{"route": "swat:place_of_use:town_intake", "priority": 1, "capacity": 0.003},
                     {"route": "well:pw1", "priority": 2}],
         "customers": [{"name": "homes", "demand": [0.0015] * 4 + [0.0025] * 5 + [0.0015] * 3,
                        "sewered": 0.7, "consumed": 0.3},
                       {"name": "edge", "demand": 0.0004, "septic": 0.9, "septic_to": "ground:edge",
                        "consumed": 0.1}]},
        {"name": "cooling", "outfall": "outfall:cooling", "sources": [{"route": "effluent:town", "share": 1.0}],
         "customers": [{"name": "towers", "demand": 0.0003, "consumed": 1.0}]}]
    start = S._period(cfg.swat_project)[0]
    w = 0.001 * DAY
    rows = ["date,withdrawal_m3,consumption_m3,return_m3"]
    rows += [f"{start + dt.timedelta(days=d)},{w},{0.8 * w},{0.2 * w}" for d in range(DAYS)]
    (tmp / "dc.csv").write_text("\n".join(rows) + "\n")
    (tmp / "dc.toml").write_text(f'series = "dc.csv"\nstart = "{start}"\n')
    cfg.users = [UserConfig(name="dc", component="basinledger.generic:ReportedUser", config=tmp / "dc.toml",
                            withdrawal="utility:town", returns="utility:town")]
    b = Basin(cfg, run="systems-town", days=DAYS)
    b.run()
    t = b.ledger.table()
    b.finalize()
    return t


def lag(x):
    return np.r_[0.0, x[:-1]]


def test_the_sources_in_priority_and_the_share(run):
    t = run
    k = "utility:town:"
    intake, well = (k + "source:swat:place_of_use:town_intake:", k + "source:well:pw1:")
    np.testing.assert_allclose(t[intake + "requested"], np.minimum(t[k + "asked"], 0.003 * DAY), rtol=1e-12)
    np.testing.assert_allclose(t[well + "requested"], t[k + "asked"] - t[intake + "requested"], rtol=1e-9, atol=1e-9)
    share = t[k + "share"]
    assert (share < 0.99).sum() > 20 and (share > 0.999).sum() > 5  # days the channel fell short, and not
    np.testing.assert_allclose(t[k + "produced"], t[intake + "delivered"] + t[well + "delivered"], rtol=1e-9)
    np.testing.assert_allclose(t[k + "delivered"], share * t[k + "demand"], rtol=1e-9)
    # the homes' demand by month: April's and May's
    month = np.array([(dt.date(2010, 1, 1) + dt.timedelta(days=d)).month for d in range(DAYS)])
    np.testing.assert_allclose(t[k + "demand:homes"][month == 4], 0.0015 * DAY, rtol=1e-12)
    np.testing.assert_allclose(t[k + "demand:homes"][month == 5], 0.0025 * DAY, rtol=1e-12)


def test_returns_leave_the_next_day(run):
    t = run
    k = "utility:town:"
    np.testing.assert_allclose(t["route:ground:edge:delivered"], lag(t[k + "septic:edge"]), rtol=1e-9, atol=1e-9)
    np.testing.assert_allclose(t["route:ground:mains:delivered"], lag(t[k + "leaks"]), rtol=1e-9, atol=1e-9)
    np.testing.assert_allclose(t[k + "plant_outflow"], lag(t[k + "sewer"]), rtol=1e-12)
    np.testing.assert_allclose(t["route:swat:point_source:wwtp:delivered"], t[k + "outfall"], rtol=1e-6, atol=1e-6)
    np.testing.assert_allclose(t[k + "sewer"], 0.7 * t[k + "delivered:homes"] + t[k + "users_return"], rtol=1e-9)
    assert np.abs(t["groundwater:closure_share"]).max() < 1e-6


def test_the_data_center_on_the_town(run):
    t = run
    share = t["utility:town:share"]
    np.testing.assert_allclose(t["user:dc:delivered"], share * 0.001 * DAY, rtol=1e-9)
    np.testing.assert_allclose(t["user:dc:return_due"], 0.2 * t["user:dc:delivered"], rtol=1e-9)
    np.testing.assert_allclose(t["utility:town:users_return"], t["user:dc:return_due"], rtol=1e-12)
    np.testing.assert_allclose(t["utility:town:users_delivered"], t["user:dc:delivered"], rtol=1e-9)


def test_the_reuse_takes_the_plants_effluent(run):
    t = run
    want = 0.0003 * DAY
    out = t["utility:town:plant_outflow"]
    np.testing.assert_allclose(t["utility:town:reuse:cooling"], np.minimum(want, out), rtol=1e-12)
    np.testing.assert_allclose(t["utility:cooling:produced"], np.minimum(want, out), rtol=1e-12)
    np.testing.assert_allclose(t["utility:town:outfall"], out - t["utility:town:reuse"], rtol=1e-12)
    # short only when the town's plant sends less than it asks (none on the first day)
    np.testing.assert_allclose(t["utility:cooling:share"], np.minimum(out / want, 1.0), rtol=1e-12)
    assert t["utility:cooling:share"][0] == 0.0 and (t["utility:cooling:share"] == 1.0).sum() > 100


# ---------- a class's water put on the land (customers' land and land_to) ----------

@pytest.fixture(scope="module")
def watered(swatplus, tmp_path_factory):
    """A reuse system whose record is a daily CSV, drawn from an intake on Osu_1hru's channel that often gives less
    than asked: 10% to its sewer, 80% on the land (three quarters on SWAT+'s fields, a quarter of it running off, and
    one quarter on parks outside the models), the rest consumed. Osu_1hru made upland (land_fixtures)."""
    from land_fixtures import upland
    tmp = tmp_path_factory.mktemp("systems-land")
    days = 60
    cfg = C.load(ROOT / "examples" / "synthetic" / "surface.toml")
    cfg.run_folder = RUNS
    cfg.swat_project = upland(cfg.swat_project, tmp / "Osu_1hru_upland")
    cfg.places_of_use = [("reuse_intake", "cha01")]
    cfg.point_sources, cfg.rules, cfg.users = [], [], []
    cfg.land = [C.LandConfig("fields", (("hru0001", 1.0),), 0.25, {})]
    start = S._period(cfg.swat_project)[0]
    record = np.array([250.0 + 40.0 * (d % 5) if d % 9 else 0.0 for d in range(days)])   # m3 a day; some days none
    (tmp / "reuse.csv").write_text("date,m3\n" + "".join(f"{start + dt.timedelta(days=d)},{v!r}\n"
                                                         for d, v in enumerate(record.tolist())))
    cfg.utilities = [
        {"name": "city_reuse", "outfall": "outfall:city_reuse_sewer",
         "sources": [{"route": "swat:place_of_use:reuse_intake", "share": 1.0}],
         "customers": [{"name": "reclaimed", "demand": str(tmp / "reuse.csv"), "sewered": 0.1, "land": 0.8,
                        "land_to": [{"route": "land:fields", "share": 0.75},
                                    {"route": "offsite:parks", "share": 0.25}]}]}]
    b = Basin(cfg, run="systems-land", days=days)
    b.run()   # (every pair closed every day, or the day raised)
    t = b.ledger.table()
    held = dict(b.utilities["city_reuse"].held["land"])
    b.finalize()
    return t, record, held


def test_a_classs_land_water_reaches_swatplus_fields_the_next_day(watered):
    t, record, held = watered
    k, r = "utility:city_reuse:", "route:land:fields:"
    share = t[k + "share"]
    assert (share < 1.0).any() and (share == 1.0).any()   # the intake fell short on some days
    np.testing.assert_allclose(t[k + "delivered:reclaimed"], share * record, rtol=1e-12)
    land = t[k + "land:reclaimed"]
    np.testing.assert_allclose(land, 0.8 * share * record, rtol=1e-12)   # a short day: the day's share
    np.testing.assert_allclose(t[k + "sewered:reclaimed"] + t[k + "septic:reclaimed"] + land
                               + t[k + "consumed:reclaimed"], t[k + "delivered:reclaimed"], rtol=1e-12)
    np.testing.assert_allclose(t[k + "held_to_land"], land, rtol=1e-12)
    # across the link, the next day: on SWAT+'s fields, all of it, into the soil and running off; and offsite
    np.testing.assert_allclose(t[k + "to_land:land:fields"][1:], 0.75 * land[:-1], rtol=1e-12)
    np.testing.assert_allclose(t[r + "requested"], lag(0.75 * land), rtol=1e-12, atol=1e-12)
    np.testing.assert_allclose(t[r + "delivered"], t[r + "requested"], rtol=1e-6)   # SWAT+ took all of it
    np.testing.assert_allclose(t[r + "into_soil"] + t[r + "runoff"], t[r + "delivered"], rtol=1e-9, atol=1e-9)
    np.testing.assert_allclose(t[r + "runoff"], 0.25 * t[r + "delivered"], rtol=1e-6, atol=1e-9)
    np.testing.assert_allclose(t["route:offsite:parks:delivered"], lag(0.25 * land), rtol=1e-12, atol=1e-12)
    assert np.nansum(t[r + "delivered"]) > 0 and (record == 0.0).any()
    # over the run: the class's land water reached its routes or is held for tomorrow
    reached = np.nansum(t[r + "requested"]) + np.nansum(t["route:offsite:parks:requested"])
    assert reached + sum(held.values()) == pytest.approx(land.sum(), rel=1e-12)
    assert np.abs(t["groundwater:closure_share"]).max() < 1e-6


def test_a_classs_land_water_with_transport_is_refused(swatplus):
    """Its mass isn't built (as a component's returns' mass isn't): refused at start-up, naming the classes."""
    cfg = C.load(ROOT / "examples" / "synthetic" / "transport.toml")
    cfg.run_folder = RUNS
    cfg.utilities = [{"name": "city_reuse", "outfall": "outfall:city_reuse_sewer",
                      "sources": [{"route": "offsite:plant", "share": 1.0}],
                      "customers": [{"name": "reclaimed", "demand": 0.001, "land": 1.0,
                                     "land_to": "offsite:parks"}]}]
    with pytest.raises(NotImplementedError, match=r"customers \['reclaimed'\] put water on the land .*mass with "
                                                  "transport isn't built"):
        Basin(cfg, run="systems-land-transport", days=2).finalize()

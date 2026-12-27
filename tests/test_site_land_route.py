"""Water a route puts on a SWMM site's subcatchments (docs/design.md, Water put on a site's subcatchments, "From a
route"): a water system's ``land_to = "land:<site>:<group>"`` onto a ``[[sites.watering]]`` group with no file, on
examples/synthetic/site_land_route.toml (the synthetic town's lawn water on the campus's LAWN), through epaswmm-bmi's
added water (0.5.0).

- The system's land water of one day is the route's the next, all of it set on SWMM's areas over the group's hours
  and all of it what SWMM put on LAWN beyond its rain; the site's balance closes with it as its watering, and the
  rain checks compare the forcing's rain alone.
- It is the run a file of the same daily volumes gives: the same water on the same hours, so SWMM's precipitation,
  infiltration, outflow and residual are the file run's to round-off; only where SWMM's runoff clock stops differs
  (at the run's hours, with the route), so a day's evaporation and storage move across midnight by a few minutes'
  worth, their sum the same.
- Split by share (``land_to = [{route, share}, ...]``), the site's route takes its share and the rest goes on its own
  route.
- A restart continues to the byte, replaying the warm-up's water.
- The refusals: a route onto a group with a file, an unknown group or site, a group with no file and no hours, a
  user's water there, and a dated site.
- A record-driven class's land water (``customers`` with ``land`` and ``land_to``) reaches the group as the
  component's does: the same record gives the same site to the byte; a short day puts on the day's share; split by
  share beside the class's other shares; a restart to the byte; its refusals.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import shutil
import sys
import warnings

import numpy as np
import pytest

pytest.importorskip("epaswmm_bmi")
if not hasattr(pytest.importorskip("epaswmm_bmi"), "INPUT_ADDED"):
    pytest.skip("needs epaswmm-bmi 0.5.0 (water added on a subcatchment during the run)", allow_module_level=True)
if sys.platform == "win32":
    pytest.skip("epaswmm-bmi adds water on a subcatchment on Linux and macOS only", allow_module_level=True)

from basinledger import config as C  # noqa: E402
from basinledger.coupling.swmm import WateringConfig  # noqa: E402
from conftest import ROOT, RUNS  # noqa: E402

EX = ROOT / "examples" / "synthetic"
K = "site:campus:"
R = "land:campus:lawns"
START = dt.date(2010, 1, 1)
DAYS = 20


def load(example="site_land_route.toml"):
    cfg = C.load(EX / example)
    cfg.run_folder = RUNS
    return cfg


def basin(cfg, name, **kw):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Basin(cfg, run=name, **kw)


def run(cfg, name, days=DAYS):
    b = basin(cfg, name, days=days)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            b.run()
        return b.ledger.table()
    finally:
        b.finalize()


@pytest.fixture(scope="module")
def routed():
    return run(load(), "site-land-route")


# ---------- the water, and the site's balance ----------
def test_the_systems_land_water_lands_the_next_day(routed):
    t = routed
    land = np.asarray(t["utility:town:component:land"])
    assert (land > 0).all()
    # held overnight, then the route's: requested, delivered and set on SWMM's areas, all of it
    np.testing.assert_allclose(t[f"route:{R}:requested"][1:], land[:-1], rtol=1e-12)
    assert t[f"route:{R}:requested"][0] == 0.0
    np.testing.assert_allclose(t[K + "watering:lawns:from_route"], t[f"route:{R}:requested"], rtol=0)
    np.testing.assert_allclose(t[K + "watering:lawns:set"], t[K + "watering:lawns:from_route"], rtol=1e-12, atol=0)
    np.testing.assert_allclose(t[f"route:{R}:delivered"], t[K + "watering:lawns:set"], rtol=0)
    # what SWMM put on LAWN beyond its rain (epaswmm-bmi's added water), and the site's balance with it
    np.testing.assert_allclose(t[K + "watering:swmm"], t[K + "watering"], rtol=1e-9, atol=1e-9)
    np.testing.assert_allclose(t[K + "rain:set"], t[K + "precipitation"], rtol=1e-9, atol=1e-6)
    inflows = ("precipitation", "watering", "dry_weather_inflow", "groundwater_inflow", "rdii_inflow",
               "external_inflow")
    np.testing.assert_allclose(t[K + "in"], sum(t[K + x] for x in inflows), rtol=1e-12, atol=0)


def test_it_is_the_run_a_file_of_the_same_water_gives(routed, tmp_path):
    """The same daily volumes from a file on the same hours: SWMM's water to round-off (see the module's note)."""
    t = routed
    f = tmp_path / "lawns.csv"
    f.write_text("date,m3\n" + "".join(f"{START + dt.timedelta(days=i)},{float(v)!r}\n"
                                       for i, v in enumerate(t[f"route:{R}:requested"])))
    cfg = load()
    cfg.utilities[0]["land_to"] = "offsite:lawns"   # the town's water leaves; the file brings the same
    s = cfg.sites[0]
    cfg.sites = [dataclasses.replace(s, watering=[dataclasses.replace(s.watering[0], file=f)])]
    t2 = run(cfg, "site-land-route-as-a-file")
    np.testing.assert_array_equal(t[K + "watering"], t2[K + "watering"])
    for x in ("precipitation", "watering:swmm", "infiltration", "outflow", "outfall:OUT1", "swmm_residual"):
        np.testing.assert_allclose(t[K + x], t2[K + x], rtol=1e-9, atol=1e-9, err_msg=x)
    both = t[K + "evaporation"] + t[K + "storage_change"]
    np.testing.assert_allclose(both, t2[K + "evaporation"] + t2[K + "storage_change"], rtol=1e-9, atol=1e-9)
    assert t[K + "evaporation"].sum() == pytest.approx(t2[K + "evaporation"].sum(), rel=1e-3)


def test_land_to_split_between_the_site_and_elsewhere():
    """land_to as {route, share}s (the study's form): each route its share of yesterday's land water, the site's on
    its group, the rest leaving; the system's held land water is their sum."""
    cfg = load()
    cfg.utilities[0]["land_to"] = [{"route": R, "share": 0.536}, {"route": "offsite:lawns", "share": 0.464}]
    t = run(cfg, "site-land-route-split", days=10)
    land = np.asarray(t["utility:town:component:land"])
    np.testing.assert_allclose(t[f"route:{R}:requested"][1:], 0.536 * land[:-1], rtol=1e-12)
    np.testing.assert_allclose(t["route:offsite:lawns:requested"][1:], 0.464 * land[:-1], rtol=1e-12)
    np.testing.assert_allclose(t["utility:town:held_to_land"], land, rtol=1e-12)
    np.testing.assert_allclose(t[K + "watering:lawns:set"], t[f"route:{R}:requested"], rtol=1e-12, atol=0)
    np.testing.assert_allclose(t[K + "watering:swmm"], t[K + "watering"], rtol=1e-9, atol=1e-9)


def test_a_restart_continues_to_the_byte():
    """Saved after a warm-up and carried on, the site is the unbroken run's, every account to the byte: the restart
    replays the warm-up's water as it was set, hour by hour."""
    n, k = 16, 7
    ta = run(load(), "site-land-route-unbroken", days=n)
    w = basin(load(), "site-land-route-warm", days=n)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        w.run(k)
    w.save(RUNS / "site-land-route-state")
    w.finalize()
    b = basin(load(), "site-land-route-restarted", days=n, restart=RUNS / "site-land-route-state")
    try:
        assert b.day == k
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            b.run()
        tb = b.ledger.table()
    finally:
        b.finalize()
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key


# ---------- a record-driven class's land water (customers' land and land_to) ----------
def recorded(tmp_path, volumes, source="offsite:wells", more=(), **cls):
    """The example with the town's component replaced by a reuse system whose one class is a daily record, put on
    the campus's lawns."""
    f = tmp_path / "reuse.csv"
    f.write_text("date,m3\n" + "".join(f"{START + dt.timedelta(days=i)},{float(v)!r}\n"
                                       for i, v in enumerate(volumes)))
    c = {"name": "reclaimed", "demand": str(f), "sewered": 0.0, "land": 1.0, "land_to": R}
    c.update(cls)
    cfg = load()
    cfg.utilities = [*more, {"name": "city_reuse", "sources": [{"route": source, "share": 1.0}],
                             "outfall": "offsite:city_reuse_sewer", "customers": [c]}]
    return cfg


def short(tmp_path):
    """A reuse system on a city's plant effluent, its record above what the plant has on some days (and on the
    first, when the plant has none yet): 80% on the land, split between the campus's lawns and parks elsewhere,
    10% to its own sewer, the rest consumed."""
    city = {"name": "city", "sources": [{"route": "offsite:wells", "share": 1.0}], "outfall": "offsite:river",
            "customers": [{"name": "homes", "demand": 0.002, "sewered": 1.0}]}   # 172.8 m3 a day to its plant
    volumes = [120.0 + 15.0 * (i % 7) for i in range(DAYS)]                      # 120 to 210 m3 a day
    return recorded(tmp_path, volumes, "effluent:city", [city], sewered=0.1, land=0.8,
                    land_to=[{"route": R, "share": 0.536}, {"route": "offsite:parks", "share": 0.464}]), volumes


def test_a_record_driven_classs_land_water_is_the_components_at_the_site(routed, tmp_path):
    """The component's land water as a class's daily record: held overnight under the same terms, on the same
    route, and the site is the component run's to the byte."""
    land = np.asarray(routed["utility:town:component:land"])
    t = run(recorded(tmp_path, land), "site-land-route-recorded")
    k = "utility:city_reuse:"
    np.testing.assert_array_equal(t[k + "land:reclaimed"], land)
    np.testing.assert_array_equal(t[k + "held_to_land"], land)
    np.testing.assert_array_equal(t[k + "consumed"], 0.0)
    np.testing.assert_array_equal(t[k + f"to_land:{R}"][1:], land[:-1])
    np.testing.assert_array_equal(t[f"route:{R}:requested"][1:], land[:-1])
    np.testing.assert_array_equal(t[K + "watering:lawns:from_route"], t[f"route:{R}:requested"])
    np.testing.assert_array_equal(t[f"route:{R}:delivered"], t[K + "watering:lawns:set"])
    np.testing.assert_allclose(t[K + "watering:swmm"], t[K + "watering"], rtol=1e-9, atol=1e-9)
    theirs = [key for key in routed if key.startswith((K, f"route:{R}:"))]
    assert theirs and {key for key in t if key.startswith((K, f"route:{R}:"))} == set(theirs)
    for key in theirs:
        assert np.array_equal(routed[key], t[key], equal_nan=True), key


def test_a_short_day_puts_on_the_days_share_split_beside_the_other_shares(tmp_path):
    cfg, volumes = short(tmp_path)
    t = run(cfg, "site-land-route-short")
    k = "utility:city_reuse:"
    share, got = np.asarray(t[k + "share"]), np.asarray(t[k + "delivered:reclaimed"])
    assert share[0] == 0.0 and (share[1:] < 1.0).any() and (share[1:] == 1.0).any()
    np.testing.assert_allclose(got, share * volumes, rtol=1e-12)
    np.testing.assert_allclose(got[1:], np.minimum(volumes[1:], 0.002 * 86400.0), rtol=1e-12)   # what the plant had
    land = np.asarray(t[k + "land:reclaimed"])
    np.testing.assert_allclose(land, 0.8 * got, rtol=1e-12)
    np.testing.assert_allclose(t[k + "sewered:reclaimed"] + t[k + "septic:reclaimed"] + land
                               + t[k + "consumed:reclaimed"], got, rtol=1e-12)
    np.testing.assert_allclose(t[k + "held_to_land"], land, rtol=1e-12)
    # across the link, the next day: the site's share on its group, all of it set on SWMM's areas; the rest leaving
    np.testing.assert_allclose(t[f"route:{R}:requested"][1:], 0.536 * land[:-1], rtol=1e-12)
    np.testing.assert_allclose(t["route:offsite:parks:requested"][1:], 0.464 * land[:-1], rtol=1e-12)
    assert t[f"route:{R}:requested"][0] == 0.0 and t[f"route:{R}:requested"][1] == 0.0   # none delivered on day 0
    np.testing.assert_array_equal(t[K + "watering:lawns:from_route"], t[f"route:{R}:requested"])
    np.testing.assert_allclose(t[K + "watering:lawns:set"], t[K + "watering:lawns:from_route"], rtol=1e-12, atol=0)
    np.testing.assert_array_equal(t[f"route:{R}:delivered"], t[K + "watering:lawns:set"])
    np.testing.assert_array_equal(t["route:offsite:parks:delivered"], t["route:offsite:parks:requested"])
    np.testing.assert_allclose(t[K + "watering:swmm"], t[K + "watering"], rtol=1e-9, atol=1e-9)
    # over the run: the class's land water is on the two routes or still held for tomorrow
    sent = np.nansum(t[f"route:{R}:delivered"]) + np.nansum(t["route:offsite:parks:delivered"])
    assert sent + land[-1] == pytest.approx(land.sum(), rel=1e-12)


def test_a_record_driven_restart_continues_to_the_byte(tmp_path):
    n, k = 16, 7
    cfg, _ = short(tmp_path)
    ta = run(cfg, "site-land-route-short-unbroken", days=n)
    w = basin(cfg, "site-land-route-short-warm", days=n)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        w.run(k)
    w.save(RUNS / "site-land-route-short-state")
    assert sum(w.utilities["city_reuse"].held["land"].values()) > 0   # the water on its way is in the state
    w.finalize()
    b = basin(cfg, "site-land-route-short-restarted", days=n, restart=RUNS / "site-land-route-short-state")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            b.run()
        tb = b.ledger.table()
    finally:
        b.finalize()
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key


def test_a_record_driven_classs_refusals(tmp_path):
    volumes = [100.0] * 5
    refused(recorded(tmp_path, volumes, land_to="land:campus:garden"),
            r"site campus has no \[\[sites.watering\]\] group 'garden'", KeyError)
    refused(recorded(tmp_path, volumes, land_to="land:fields"), r"needs a surface model \(\[swatplus\]\)")


# ---------- refusals ----------
def refused(cfg, match, error=ValueError):
    with pytest.raises(error, match=match):
        basin(cfg, "site-land-route-refused", days=5).finalize()


def test_refusals(tmp_path):
    lawn = tmp_path / "lawn.csv"
    lawn.write_text("date,m3\n" + "".join(f"{START + dt.timedelta(days=i)},1.0\n" for i in range(10)))
    # a route onto a group with a file, an unknown group, an unknown site
    cfg = load()
    cfg.sites = [dataclasses.replace(cfg.sites[0], watering=[dataclasses.replace(cfg.sites[0].watering[0],
                                                                                   file=lawn)])]
    refused(cfg, "takes its water from its file")
    cfg = load()
    cfg.utilities[0]["land_to"] = "land:campus:garden"
    refused(cfg, r"site campus has no \[\[sites.watering\]\] group 'garden'", KeyError)
    cfg = load()
    cfg.utilities[0]["land_to"] = "land:yard:lawns"
    refused(cfg, r"no \[\[sites\]\] 'yard'", KeyError)
    cfg = load()
    cfg.utilities[0]["land_to"] = "land:campus:lawns:x"
    refused(cfg, "land:<site>:<group>")
    # a user's water onto the site isn't built
    cfg = load()
    cfg.users = [C.UserConfig(name="mill", component="basinledger.testing:SyntheticUser",
                              config=EX / "small_user.toml", withdrawal="offsite:x", returns=R)]
    refused(cfg, "a user's water there isn't built")
    # a dated site (its land handed over on a date) doesn't run before then
    inp = tmp_path / "campus.inp"
    inp.write_text((EX / "site" / "campus.inp").read_text().replace("START_DATE           01/01/2010",
                                                                    "START_DATE           01/04/2010"))
    cfg = load()
    cfg.sites = [dataclasses.replace(cfg.sites[0], inp=inp, start=START + dt.timedelta(days=3))]
    refused(cfg, "put water on its subcatchments: before then it doesn't run")


def test_a_group_no_route_reaches_is_warned_of():
    cfg = load()
    cfg.utilities[0]["land_to"] = "offsite:lawns"
    with pytest.warns(UserWarning, match=r"watering \['lawns'\] have no file, and no route brings them water"):
        from basinledger.driver import Basin
        Basin(cfg, run="site-land-route-idle", days=2).finalize()


def test_the_config_form(tmp_path):
    """No file: the group needs hours (its route's day is spread over them)."""
    from basinledger.coupling.swmm import site_config
    s = {"name": "campus", "inp": "campus.inp", "outfalls": {"OUT1": "outfall:creek"},
         "watering": [{"name": "lawns", "subcatchments": ["LAWN"], "hours": [4, 5, 6, 7]}]}
    w = site_config(tmp_path / "x.toml", tmp_path, s, lambda base, p: base / p).watering[0]
    assert w == WateringConfig("lawns", (("LAWN", 1.0),), True, None, hours=(0.0,) * 4 + (0.25,) * 4 + (0.0,) * 16)
    s["watering"] = [{"name": "lawns", "subcatchments": ["LAWN"]}]
    with pytest.raises(ValueError, match="with no file the group's water is what the route land:<site>:lawns brings"):
        site_config(tmp_path / "x.toml", tmp_path, s, lambda base, p: base / p)


def test_the_example():
    """examples/synthetic/site_land_route.toml runs and closes."""
    t = run(load(), "site-land-route-example", days=10)
    assert t[K + "watering"].sum() > 0
    shutil.rmtree(RUNS / "site-land-route-example", ignore_errors=True)

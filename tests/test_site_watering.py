"""Water put on a SWMM site's subcatchments (docs/design.md, Water put on a site's subcatchments): lawn watering,
reclaimed water, leaks and unsewered indoor water from a file of dated volumes, onto named subcatchments as SWMM's
rain is, on the synthetic campus.

- Each group's water is what its file gives (water from outside the basin), set on SWMM's areas, and SWMM puts all of
  it on the watered subcatchments, every day; the site's balance closes with it as an inflow of its own, and the rain
  checks compare the forcing's rain alone.
- With water, the site's rain and its rain checks are what they are without it, and the water goes where water goes
  (infiltration, evaporation, the outfall); a group whose file gives none leaves the site as it is without one, to
  the byte. Beside SWAT+ and MODFLOW 6 the rain is still held to SWAT+'s.
- A restart continues to the byte, keeping the warm-up's water on the warm-up's days.
- The refusals: an unknown subcatchment, the config's own mistakes, a site keeping its .inp's rain or with snow, and
  a user's water onto a group (a water system's land_to is built: tests/test_site_land_route.py).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import shutil
import warnings
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("epaswmm_bmi")

from basinledger import config as C  # noqa: E402
from basinledger.coupling.swmm import WateringConfig, watering_volumes  # noqa: E402
from conftest import ROOT, RUNS  # noqa: E402

EX = ROOT / "examples" / "synthetic"
K = "site:campus:"
START = dt.date(2010, 1, 1)
DAYS = 30


def lawn_file(path: Path, days: int = 60, m3: float = 45.0) -> Path:
    """The lawn's water, a day's m3: ``m3`` a day, none every fifth day."""
    with open(path, "w") as f:
        f.write("date,m3\n")
        for i in range(days):
            f.write(f"{START + dt.timedelta(days=i)},{0.0 if i % 5 == 4 else m3}\n")
    return path


def reuse_file(path: Path, days: int = 60) -> Path:
    """Reclaimed water by the hour, in a column of its own: 12.5 m3 in each of 21:00 and 22:00."""
    with open(path, "w") as f:
        f.write("time,reuse,other\n")
        for h in range(24 * days):
            t = dt.datetime.combine(START, dt.time()) + dt.timedelta(hours=h)
            f.write(f"{t:%Y-%m-%dT%H:%M},{12.5 if t.hour in (21, 22) else 0.0},1\n")
    return path


def groups(tmp_path):
    """Two groups: the lawn's water one depth over LAWN, at dawn; reclaimed water shared by LAWN and LOT."""
    return [WateringConfig("lawn", (("LAWN", 1.0),), True, lawn_file(tmp_path / "lawn.csv"),
                           hours=(0.0,) * 4 + (0.25,) * 4 + (0.0,) * 16),
            WateringConfig("reuse", (("LAWN", 0.25), ("LOT", 0.75)), False, reuse_file(tmp_path / "water.csv"),
                           column="reuse")]


def load(example="site_alone.toml", watering=None):
    cfg = C.load(EX / example)
    cfg.run_folder = RUNS
    if watering is not None:
        cfg.sites = [dataclasses.replace(cfg.sites[0], watering=watering)]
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
        return b.ledger.table(), b.folder
    finally:
        b.finalize()


@pytest.fixture(scope="module")
def watered(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("watering")
    return run(load(watering=groups(tmp)), "site-watered"), tmp


@pytest.fixture(scope="module")
def dry():
    return run(load(), "site-not-watered")[0]


# ---------- the config ----------
def test_the_config_form(tmp_path):
    """The TOML a study writes: [[sites.watering]] under its site, read into the groups the run takes."""
    lawn_file(tmp_path / "lawn.csv")
    reuse_file(tmp_path / "water.csv")
    (tmp_path / "lot.csv").write_text("subcatchment,share\nLAWN,0.25\nLOT,0.75\n")
    text = (EX / "site_alone.toml").read_text()
    text = text.replace('"site/campus.inp"', f'"{(EX / "site" / "campus.inp").as_posix()}"')
    text = text.replace('"weather/campus.csv"', f'"{(EX / "weather" / "campus.csv").as_posix()}"')
    text = text.replace("[forcing]", """[[sites.watering]]
name = "lawn"
subcatchments = ["LAWN"]
file = "lawn.csv"
hours = [4, 5, 6, 7]

[[sites.watering]]
name = "reuse"
subcatchments = "lot.csv"
file = {file = "water.csv", column = "reuse"}

[forcing]""")
    (tmp_path / "w.toml").write_text(text)
    s = C.load(tmp_path / "w.toml").sites[0]
    assert [w.name for w in s.watering] == ["lawn", "reuse"]
    lawn, reuse = s.watering
    assert lawn.by_area and lawn.subcatchments == (("LAWN", 1.0),) and lawn.file == tmp_path / "lawn.csv"
    assert lawn.hours == (0.0,) * 4 + (0.25,) * 4 + (0.0,) * 16
    assert not reuse.by_area and reuse.subcatchments == (("LAWN", 0.25), ("LOT", 0.75)) and reuse.column == "reuse"
    v = watering_volumes(lawn, START, 10)
    assert v.shape == (10, 24) and v[0, 4:8].tolist() == [11.25] * 4 and v[4].sum() == 0 and v[:, :4].sum() == 0
    h = watering_volumes(reuse, START, 10)
    assert h.shape == (10, 24) and h.sum() == 250.0 and h[3, 21] == 12.5


# ---------- the water, and the site's balance ----------
def test_each_groups_water_lands_and_conserves(watered):
    """Every day: each group's file water is what was set on SWMM's areas, and all of it is what SWMM put on the
    watered subcatchments beyond their rain (the run holds the pairs; here, the totals and a few days)."""
    (t, folder), tmp = watered
    lawn = np.array([0.0 if i % 5 == 4 else 45.0 for i in range(DAYS)])
    np.testing.assert_array_equal(t[K + "watering:lawn:from_outside"], lawn)
    np.testing.assert_array_equal(t[K + "watering:reuse:from_outside"], np.full(DAYS, 25.0))
    for g in ("lawn", "reuse"):
        np.testing.assert_allclose(t[K + f"watering:{g}:set"], t[K + f"watering:{g}:from_outside"], rtol=1e-12,
                                   atol=0)
    np.testing.assert_allclose(t[K + "watering"], lawn + 25.0, rtol=1e-12, atol=0)
    np.testing.assert_allclose(t[K + "watering:swmm"], t[K + "watering"], rtol=1e-9, atol=1e-9)
    np.testing.assert_allclose(t[K + "rain:set"], t[K + "precipitation"], rtol=1e-9, atol=1e-6)
    inflows = ("precipitation", "watering", "dry_weather_inflow", "groundwater_inflow", "rdii_inflow",
               "external_inflow")
    np.testing.assert_allclose(t[K + "in"], sum(t[K + x] for x in inflows), rtol=1e-12, atol=0)
    # the run's copy: each watered subcatchment on a gage of its own, the rest on RG1
    from epaswmm_bmi.inp import read_sections
    sections = read_sections(folder / "sites" / "campus" / "campus.inp")
    gage = {t[0]: t[1] for t in sections["SUBCATCHMENTS"]}
    assert gage["ROOF"] == "RG1" and gage["LAWN"].startswith("BLW") and gage["LOT"].startswith("BLW")
    assert gage["LAWN"] != gage["LOT"]
    assert {t[0] for t in sections["RAINGAGES"]} == {"RG1", gage["LAWN"], gage["LOT"]}


def test_the_swmm_side_is_checked_to_swmms_rounding(tmp_path):
    """SWMM's watering is its precipitation on the watered subcatchments less their rain, a day's change in running
    totals that round as the run goes on: the pair allows the rain check's rounding bound, not 1e-6 m3 alone (the
    Little River study's day 4,800: 0 set, -1.7e-6 m3 from SWMM)."""
    b = basin(load(watering=groups(tmp_path)), "site-watered-pairs", days=2)
    try:
        bounds = {(a, recs): bound for a, recs, _, bound in b.ledger.pairs}
        assert bounds[(K + "watering", (K + "watering:swmm",))] == K + "precipitation:rounding"
        assert bounds[(K + "rain:set", (K + "precipitation",))] == K + "precipitation:rounding"
    finally:
        b.finalize()
    from basinledger.ledger import Ledger
    for swmm, rounding, ok in ((-1.7e-6, 1e-3, True), (-1.7e-6, 0.0, False), (-2e-3, 1e-3, False)):
        L = Ledger()
        L.pair("w", "w:swmm", bound="r")
        L.enter("w", 0.0), L.enter("w:swmm", swmm), L.enter("r", rounding)
        if ok:
            L.close_day()
        else:
            with pytest.raises(AssertionError):
                L.close_day()


def test_with_and_without(watered, dry):
    """The rain, and its checks, are the same with water and without; the water goes where water goes."""
    (t, _), _ = watered
    w = t[K + "watering"]
    np.testing.assert_allclose(t[K + "precipitation"], dry[K + "precipitation"], rtol=1e-9, atol=1e-6)
    np.testing.assert_array_equal(t[K + "rain:set"], dry[K + "rain:set"])
    assert K + "watering" not in dry and not any("watering" in k for k in dry)
    # the water's difference to the site, where it went: infiltration (most of it), evaporation, the outfall, storage
    outs = ("evaporation", "infiltration", "exfiltration", "outflow", "flooding", "storage_change",
            "between_surface_and_drainage", "swmm_residual")
    gone = sum(t[K + x] - dry[K + x] for x in outs)
    np.testing.assert_allclose(gone.sum(), w.sum(), rtol=1e-9)
    assert (t[K + "infiltration"] - dry[K + "infiltration"]).sum() > 0.5 * w.sum()
    assert (t[K + "evaporation"] - dry[K + "evaporation"]).sum() > 0


def test_a_group_with_no_water_leaves_the_site_as_it_is(tmp_path, dry):
    """A group whose file gives none puts LAWN on a gage of its own with RG1's rain: SWMM does what it did, to the
    byte."""
    none = [WateringConfig("lawn", (("LAWN", 1.0),), True, lawn_file(tmp_path / "none.csv", m3=0.0),
                           hours=(1.0 / 24,) * 24)]
    t, _ = run(load(watering=none), "site-watered-none")
    for k in dry:
        assert np.array_equal(t[k], dry[k], equal_nan=True), k
    assert t[K + "watering"].sum() == 0.0


def test_beside_swatplus_and_modflow6(tmp_path, swatplus):
    """Beside SWAT+ and MODFLOW 6 the site's rain is still held to SWAT+'s on its land every day (the run's pair), the
    water reaches MODFLOW 6's recharge with the rest of the site's infiltration, and the site closes."""
    cfg = load("site.toml", watering=groups(tmp_path))
    t, _ = run(cfg, "site-watered-coupled", days=20)
    dry_, _ = run(load("site.toml"), "site-not-watered-coupled", days=20)
    np.testing.assert_allclose(t[K + "rain:set"], t[K + "swat_land:precipitation"], rtol=1e-6,
                               atol=float(np.max(t[K + "rain:bound"])) + 1e-6)
    assert t[K + "watering"].sum() == pytest.approx(20 * 25.0 + 45.0 * 16, rel=1e-12)
    assert (t[K + "recharge:sent"] - dry_[K + "recharge:sent"]).sum() > 0.5 * t[K + "watering"].sum()
    np.testing.assert_allclose(t[K + "precipitation"], dry_[K + "precipitation"], rtol=1e-9, atol=1e-6)


# ---------- restarts ----------
def test_a_restart_continues_to_the_byte(tmp_path):
    """Saved after a warm-up and carried on, the watered site is the unbroken run's, every account to the byte; a
    restart whose file changed keeps the warm-up's water on the warm-up's days."""
    n, k = 24, 9
    g = groups(tmp_path)
    ta, _ = run(load(watering=g), "site-watered-unbroken", days=n)
    w = basin(load(watering=g), "site-watered-warm", days=n)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        w.run(k)
    w.save(RUNS / "site-watered-state")
    w.finalize()
    # the file changed on the warm-up's days: the restart replays what the warm-up was given
    changed = tmp_path / "changed"
    changed.mkdir()
    lawn = lawn_file(changed / "lawn.csv", m3=90.0)
    text = lawn.read_text().splitlines()
    lawn.write_text("\n".join(text[:1 + k] + (tmp_path / "lawn.csv").read_text().splitlines()[1 + k:]) + "\n")
    g2 = [dataclasses.replace(g[0], file=lawn), g[1]]
    b = basin(load(watering=g2), "site-watered-restarted", days=n, restart=RUNS / "site-watered-state")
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
    # a restart without the warm-up's groups is refused
    with pytest.raises(ValueError, match="saved state's watering groups"):
        basin(load(watering=g[:1]), "site-watered-regrouped", days=n, restart=RUNS / "site-watered-state").finalize()


# ---------- refusals ----------
def refused(cfg, match):
    with pytest.raises(ValueError, match=match):
        basin(cfg, "site-watered-refused", days=5).finalize()


def test_refusals_at_start_up(tmp_path):
    lawn = lawn_file(tmp_path / "lawn.csv")
    every = (1.0 / 24,) * 24
    refused(load(watering=[WateringConfig("lawn", (("GARDEN", 1.0),), True, lawn, hours=every)]),
            r"watering 'lawn' names subcatchments \['GARDEN'\], which SWMM's .inp doesn't have")
    # the site keeping its .inp's own rain (no surface model, no rain from the run)
    cfg = load(watering=[WateringConfig("lawn", (("LAWN", 1.0),), True, lawn, hours=every)])
    cfg.sites = [dataclasses.replace(cfg.sites[0], rain={})]
    refused(cfg, "keeps its .inp's own rain")
    # snow: an .inp with air temperatures
    inp = tmp_path / "campus.inp"
    inp.write_text((EX / "site" / "campus.inp").read_text().replace(
        "[EVAPORATION]", "[TEMPERATURE]\nTIMESERIES TS1\n\n[EVAPORATION]"))
    cfg = load(watering=[WateringConfig("lawn", (("LAWN", 1.0),), True, lawn, hours=every)])
    cfg.sites = [dataclasses.replace(cfg.sites[0], inp=inp)]
    refused(cfg, "watering on a site with snow isn't built")
    # the file: a day missing, a daily file without hours, an hourly file with them, water below zero
    short = tmp_path / "short.csv"
    short.write_text("\n".join(lawn.read_text().splitlines()[:4]) + "\n")
    refused(load(watering=[WateringConfig("lawn", (("LAWN", 1.0),), True, short, hours=every)]),
            "no water given for 2010-01-04")
    refused(load(watering=[WateringConfig("lawn", (("LAWN", 1.0),), True, lawn)]), "needs hours")
    hourly = reuse_file(tmp_path / "water.csv")
    refused(load(watering=[WateringConfig("w", (("LAWN", 1.0),), True, hourly, column="reuse", hours=every)]),
            "hours is for a daily file")
    neg = tmp_path / "neg.csv"
    neg.write_text(lawn.read_text().replace("45.0", "-1.0", 1))
    refused(load(watering=[WateringConfig("lawn", (("LAWN", 1.0),), True, neg, hours=every)]), "0 or more")


def test_water_from_a_users_route_is_refused():
    """A user's water onto a site's subcatchments (land:<site>:<group>) isn't built (its return is held overnight
    with its mass for SWAT+'s fields); a water system's land_to is (tests/test_site_land_route.py)."""
    cfg = load()
    cfg.users = [C.UserConfig(name="town", component="basinledger.testing:SyntheticUser",
                              config=EX / "small_user.toml", withdrawal="offsite:x", returns="land:campus:lawn")]
    refused(cfg, "a user's water there isn't built")


@pytest.mark.parametrize("group, match", [
    ({"subcatchments": ["LAWN"], "file": "w.csv", "hours": [4]}, "needs a name"),
    ({"name": "a:b", "subcatchments": ["LAWN"], "file": "w.csv"}, "no colon"),
    ({"name": "lawn", "subcatchments": ["LAWN"]}, "with no file the group's water is what the route"),
    ({"name": "lawn", "subcatchments": ["LAWN"], "file": "w.csv", "depth": 1}, "unknown keys"),
    ({"name": "lawn", "subcatchments": {"LAWN": 0.5, "LOT": 0.4}, "file": "w.csv"}, "add up to 0.9"),
    ({"name": "lawn", "subcatchments": ["LAWN", "LAWN"], "file": "w.csv"}, "names one twice"),
    ({"name": "lawn", "subcatchments": [], "file": "w.csv"}, "subcatchments is a list"),
    ({"name": "lawn", "subcatchments": ["LAWN"], "file": "w.csv", "hours": [4, 24]}, "hours are 0 to 23"),
    ({"name": "lawn", "subcatchments": ["LAWN"], "file": "w.csv", "hours": [4, 4]}, "names an hour twice"),
])
def test_refusals_in_the_config(tmp_path, group, match):
    from basinledger.coupling.swmm import site_config
    s = {"name": "campus", "inp": "campus.inp", "outfalls": {"OUT1": "outfall:creek"}, "watering": [group]}
    with pytest.raises(ValueError, match=match):
        site_config(tmp_path / "x.toml", tmp_path, s, lambda base, p: base / p)
    two = {**s, "watering": [{"name": "a", "subcatchments": ["LAWN"], "file": "w.csv"}] * 2}
    with pytest.raises(ValueError, match="named twice"):
        site_config(tmp_path / "x.toml", tmp_path, two, lambda base, p: base / p)


def test_the_example(tmp_path):
    """examples/synthetic/site_watering.toml runs and closes."""
    cfg = C.load(EX / "site_watering.toml")
    cfg.run_folder = RUNS
    t, _ = run(cfg, "site-watering-example", days=20)
    assert t[K + "watering"].sum() > 0
    shutil.rmtree(RUNS / "site-watering-example", ignore_errors=True)

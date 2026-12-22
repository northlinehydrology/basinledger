"""The run's one forcing (docs/components-and-links.md, round C): a SWMM site's rain from a [forcing] place or from
SWAT+'s rain on its land, and a user's weather from a [forcing] place in a run without a surface model.

- An hourly place is read whole, every hour in order, and refused otherwise.
- The rain is written into the run's copy of the .inp as each gage's hourly series (in the .inp's rain units, its
  snow catch factor and its other files kept), and SWMM takes all of it: the rain set equals SWMM's precipitation
  every day.
- Beside SWAT+, the place's daily rain is held to SWAT+'s on the site's land at start-up (refused where it isn't) and
  every day after; a scenario's change to precipitation reaches SWMM too; SWAT+'s own rain spread over the day is
  the other source, stated as an assumption.
- With a surface model, a site keeping its .inp's own rain is refused; without one, it may.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
import warnings
from pathlib import Path

import numpy as np
import pytest

from basinledger import config as C
from basinledger import weather as W
from basinledger.forcing import TEMPERATURE, Hourly
from conftest import ROOT, RUNS

EX = ROOT / "examples" / "synthetic"
CAMPUS = EX / "weather" / "campus.csv"
AREA = 32500.0                        # the campus's three subcatchments, m2


def load(name, **changes):
    cfg = C.load(EX / f"{name}.toml")
    cfg.run_folder = RUNS
    for k, v in changes.items():
        setattr(cfg, k, v)
    return cfg


def run(cfg, name, record=False):
    from basinledger.driver import Basin
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        b = Basin(cfg, run=name)
        try:
            b.run()
        finally:
            b.finalize()
    return (b, [str(w.message) for w in caught]) if record else b


def place(tmp_path, change=None):
    """A copy of the campus's hourly forcing, with ``change(rows)`` applied to its rows."""
    lines = CAMPUS.read_text().splitlines()
    if change:
        lines = [lines[0]] + change(lines[1:])
    p = tmp_path / "campus.csv"
    p.write_text("\n".join(lines) + "\n")
    return p


# ---------- an hourly place ----------
def test_an_hourly_place_is_read_whole():
    h = Hourly(CAMPUS)
    rain = h.hours("precipitation", dt.date(2010, 1, 1), 60)
    assert rain.shape == (60, 24) and set(h.columns) == {"precipitation", "temperature"}
    osu = W.gage_records(C.swatplus_refdata() / "Osu_1hru", "Imsilpcp.pcp")
    np.testing.assert_allclose(rain.sum(axis=1), osu.between(dt.date(2010, 1, 1), dt.date(2010, 3, 1)).values[:, 0],
                               atol=1e-9)
    with pytest.raises(ValueError, match="needs every hour"):
        h.hours("precipitation", dt.date(2010, 1, 2), 60)


@pytest.mark.parametrize("text, match", [
    ("time,rain\n2010-01-01T00:00,1\n", "columns"),
    ("date,precipitation\n2010-01-01T00:00,1\n", "first column is time"),
    ("time,precipitation\n2010-01-01T00:00,1\n2010-01-01T02:00,1\n", "every hour"),
    ("time,precipitation\n2010-01-01T00:00,-1\n", "can't be negative"),
    ("time,precipitation\n2010-01-01T00:00,nan\n", "non-finite"),
    ("", "no header"),
    ("time,precipitation\n", "a header and no hours"),
    ("time,precipitation\n2010-01-01T00:00-05:00,1\n", "line 2: .* has a time zone"),
    ("time,precipitation\n2010-01-01T00:00Z,1\n", "has a time zone"),
    ("time,precipitation,precipitation\n2010-01-01T00:00,1,2\n", "precipitation given more than once"),
    ("time,precipitation,temperature\n2010-01-01T00:00,1\n", "line 2: 2 values for 3 columns"),
    ("time,precipitation\n2010-01-01T00:00,1\n1/1/2010 01:00,1\n", "line 3"),
    ("time,precipitation\n2010-01-01T00:00,1\n2010-01-01T01:00,dry\n", "line 3"),
    ("time,precipitation\n2010-03-14T01:00,1\n2010-03-14T03:00,1\n", "2010-03-14 01:00:00 is followed by"),
])
def test_an_hourly_place_refused(tmp_path, text, match):
    p = tmp_path / "x.csv"
    p.write_text(text)
    with pytest.raises(ValueError, match=match) as e:
        Hourly(p)
    assert str(p) in str(e.value)                       # every refusal names the file


def test_an_hourly_place_saved_by_excel(tmp_path):
    """Excel's "CSV UTF-8" starts with a byte-order mark and ends lines with CRLF; blank lines are skipped."""
    p = tmp_path / "x.csv"
    p.write_bytes("\ufefftime,precipitation\r\n2010-01-01T00:00,1\r\n2010-01-01T01:00,2\r\n,\r\n".encode("utf-8"))
    h = Hourly(p)
    np.testing.assert_array_equal(h.columns["precipitation"], [1.0, 2.0])


@pytest.mark.parametrize("old, new, match", [
    ('"forcing:campus"', '"forcing:nowhere"', "no \\[forcing\\] place 'nowhere'"),
    ('"forcing:campus"', '"rain.csv"', "rain is a table"),
    ('rain = {', 'rain_atol = -1\nrain = {', "rain_atol"),
])
def test_site_rain_config_refused(tmp_path, old, new, match):
    text = (EX / "site_alone.toml").read_text()
    assert old in text
    text = text.replace(old, new, 1).replace('"site/campus.inp"', f'"{(EX / "site" / "campus.inp").as_posix()}"')
    text = text.replace('"weather/campus.csv"', f'"{CAMPUS.as_posix()}"')
    p = tmp_path / "x.toml"
    p.write_text(text)
    with pytest.raises(ValueError, match=match):
        C.load(p)


# ---------- the rain in SWMM's own input ----------
def test_write_rain_gives_each_gage_its_series(tmp_path):
    from basinledger.coupling.swmm import write_rain
    inp = tmp_path / "in.inp"
    text = (EX / "site" / "campus.inp").read_text()
    inp.write_text(text.replace("RG1 INTENSITY 0:15 1.0 TIMESERIES TS1", "RG1 INTENSITY 0:15 0.9 TIMESERIES TS1")
                   .replace("[TIMESERIES]", "[TEMPERATURE]\nFILE climate.dat\n\n[TIMESERIES]"))
    rates = np.zeros((2, 24))
    rates[1, 6] = 2.0 / 1000 / 3600          # 2 mm in the hour
    out = tmp_path / "run" / "in.inp"
    out.parent.mkdir()
    write_rain(inp, out, {"RG1": rates}, dt.date(2010, 1, 1), "CMS")
    written = out.read_text()
    assert "RG1 INTENSITY 1:00 0.9 TIMESERIES BL_RG1" in written      # the snow catch factor kept
    assert "BL_RG1 01/02/2010 06:00 2" in written and "BL_RG1 01/03/2010 00:00 0" in written
    assert f"FILE {tmp_path / 'climate.dat'}" in written                # a relative file made absolute
    write_rain(inp, out, {"RG1": rates}, dt.date(2010, 1, 1), "CFS")
    assert f"BL_RG1 01/02/2010 06:00 {2 / 25.4:.12g}" in out.read_text()   # in/hr with US flow units


def test_write_rain_keeps_the_rest_of_the_file(tmp_path):
    """Tabs, CRLF and a byte outside UTF-8 survive the copy, and SWMM opens it; [EVAPORATION]'s FILE (followed by pan
    coefficients, not a file) is left as written. (SWMM 5.2 doesn't take quoted names with spaces: ERROR 209.)"""
    pytest.importorskip("epaswmm_bmi")
    from basinledger.coupling.swmm import write_rain
    from epaswmm_bmi import SwmmBmi
    text = (EX / "site" / "campus.inp").read_text()
    text = text.replace("RG1 INTENSITY 0:15 1.0 TIMESERIES TS1", "RG1\tINTENSITY\t0:15\t0.9\tTIMESERIES\tTS1")
    inp = tmp_path / "in.inp"
    inp.write_bytes(text.replace("\n", "\r\n").encode() + b"; Gr\xfcn, written in Latin-1\r\n")
    rates = np.zeros((60, 24))
    rates[2, 6] = 2.0 / 1000 / 3600
    out = tmp_path / "run" / "in.inp"
    out.parent.mkdir()
    write_rain(inp, out, {"RG1": rates}, dt.date(2010, 1, 1), "CMS")
    written = out.read_bytes()
    assert b"RG1 INTENSITY 1:00 0.9 TIMESERIES BL_RG1" in written and b"Gr\xfcn" in written
    toml = tmp_path / "run" / "x.toml"
    toml.write_text(f"inp = {json.dumps(str(out))}\nrun_dir = {json.dumps(str(out.parent))}\n")
    b = SwmmBmi()
    try:
        b.initialize(str(toml))
    finally:
        b.finalize()
    evap = tmp_path / "evap.inp"
    evap.write_text(text.replace("CONSTANT         1.0", "FILE 0.7 0.7 0.7 0.7 0.7 0.7 0.7 0.7 0.7 0.7 0.7 0.7"))
    write_rain(evap, out, {"RG1": rates}, dt.date(2010, 1, 1), "CMS")
    assert "\nFILE 0.7 0.7 0.7 0.7 0.7 0.7 0.7 0.7 0.7 0.7 0.7 0.7\n" in out.read_text()


@pytest.mark.parametrize("given", [
    str(Path("data") / "rain.dat"),             # the OS's own separator: a backslash on Windows
    '"my data/rain.dat"',                       # a quoted name with a space
])
def test_a_relative_file_is_made_absolute(tmp_path, given):
    from basinledger.coupling.swmm import _absolute_files
    line = f"RG2 VOLUME 1:00 1.0 FILE {given} RG2 MM ; a comment"
    out = _absolute_files(line, "RAINGAGES", tmp_path)
    name = given.strip('"')
    want = str((tmp_path / name).resolve())
    assert (f'"{want}"' if " " in want else want) in out
    assert out.endswith("; a comment") and out.startswith("RG2 VOLUME 1:00 1.0 FILE ")
    assert _absolute_files(f"RG2 VOLUME 1:00 1.0 FILE {want} RG2 MM", "RAINGAGES", tmp_path).count(want) == 1


def test_site_alone_takes_all_the_rain():
    pytest.importorskip("epaswmm_bmi")
    b = run(load("site_alone"), "forcing-site-alone")
    t = b.ledger.table()
    k = "site:campus:"
    hourly = Hourly(CAMPUS).hours("precipitation", dt.date(2010, 1, 1), 60).sum(axis=1)
    area = b.sites[0].gage_area()["RG1"]                  # SWMM's own, 32,500 m2 to its unit conversions
    assert area == pytest.approx(AREA, rel=1e-6)
    np.testing.assert_allclose(t[k + "rain:set"], hourly / 1000 * area, rtol=1e-12)
    np.testing.assert_allclose(t[k + "precipitation"], t[k + "rain:set"], rtol=1e-9, atol=1e-9)
    assert t[k + "precipitation"].sum() == pytest.approx(137.0 / 1000 * AREA)


def test_site_alone_may_keep_its_own_rain():
    pytest.importorskip("epaswmm_bmi")
    cfg = load("site_alone")
    cfg.sites[0].rain = {}
    b = run(cfg, "forcing-site-own-rain")
    t = b.ledger.table()
    assert "site:campus:rain:set" not in t
    assert t["site:campus:precipitation"][4] > 0 and t["site:campus:precipitation"][:4].sum() == 0  # the .inp's storm


# ---------- beside SWAT+ ----------
@pytest.mark.slow
def test_beside_swatplus_the_same_rain(swatplus):
    pytest.importorskip("epaswmm_bmi")
    b = run(load("site"), "forcing-site")
    t = b.ledger.table()
    k = "site:campus:"
    np.testing.assert_allclose(t[k + "swat_land:precipitation"], t[k + "rain:set"], rtol=1e-6, atol=1e-3)
    assert t[k + "swat_land:precipitation"].sum() == pytest.approx(137.0 / 1000 * AREA, rel=1e-6)


@pytest.mark.slow
def test_swatplus_rain_spread_over_the_day(swatplus):
    pytest.importorskip("epaswmm_bmi")
    cfg = load("site")
    cfg.sites[0].rain = {"RG1": "swatplus"}
    b, notes = run(cfg, "forcing-site-swat-rain", record=True)
    assert any("spread evenly over each day [A]" in n for n in notes)
    t = b.ledger.table()
    k = "site:campus:"
    np.testing.assert_allclose(t[k + "precipitation"], t[k + "swat_land:precipitation"], rtol=1e-6, atol=1e-6)


@pytest.mark.slow
def test_a_scenarios_change_reaches_swmm(swatplus):
    pytest.importorskip("epaswmm_bmi")
    cfg = load("site", weather={"change": {"precipitation": 1.2}})
    b = run(cfg, "forcing-site-wetter")
    t = b.ledger.table()
    k = "site:campus:"
    assert t[k + "precipitation"].sum() == pytest.approx(1.2 * 137.0 / 1000 * AREA, rel=1e-6)
    np.testing.assert_allclose(t[k + "swat_land:precipitation"], t[k + "rain:set"], rtol=1e-6, atol=1e-3)


@pytest.mark.slow
def test_a_place_that_isnt_swats_rain_is_refused(swatplus, tmp_path):
    pytest.importorskip("epaswmm_bmi")
    from basinledger.driver import Basin

    def wetter_jan_20(rows):  # 8 mm on Jan 20 in SWAT+'s gage; the place gets 1 mm more at noon
        return [r.replace("2010-01-20T12:00,0,", "2010-01-20T12:00,1,") for r in rows]

    cfg = load("site", forcing={"campus": place(tmp_path, wetter_jan_20)})
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError, match=r"9.000 mm on 2010-01-20, and SWAT\+ 8.000 mm"):
            Basin(cfg, run="forcing-site-mismatch")


def two_gages(tmp_path, lot_at_8):
    """site.toml with LOT (0.75 of the campus's 3.25 ha) on a gage of its own, RG2: RG1's place 0.6 mm wetter at
    08:00 on Jan 20, RG2's ``lot_at_8`` mm then (2 in the campus's record)."""
    inp = tmp_path / "campus.inp"
    inp.write_text((EX / "site" / "campus.inp").read_text()
                   .replace("RG1 INTENSITY 0:15 1.0 TIMESERIES TS1", "RG1 INTENSITY 0:15 1.0 TIMESERIES TS1\n"
                                                                     "RG2 INTENSITY 0:15 1.0 TIMESERIES TS1")
                   .replace("LOT  RG1 ST1", "LOT  RG2 ST1"))
    (tmp_path / "wet").mkdir()
    (tmp_path / "dry").mkdir()
    wet = place(tmp_path / "wet", lambda rows: [r.replace("2010-01-20T08:00,2,", "2010-01-20T08:00,2.6,")
                                                for r in rows])
    dry = place(tmp_path / "dry", lambda rows: [r.replace("2010-01-20T08:00,2,", f"2010-01-20T08:00,{lot_at_8},")
                                                for r in rows])
    cfg = load("site", forcing={"campus": CAMPUS, "wet": wet, "dry": dry})
    cfg.sites[0].inp = inp
    cfg.sites[0].rain = {"RG1": "forcing:wet", "RG2": "forcing:dry"}
    return cfg


@pytest.mark.slow
def test_several_gages_weighted_by_their_area(swatplus, tmp_path):
    """Several gages: their rain weighted by each one's subcatchments' area is SWAT+'s on the land, each day, though
    each gage's own differs (by 0.6 and -2 mm on Jan 20: 2.5 ha x 0.6 = 0.75 ha x 2); the run's daily pair holds."""
    pytest.importorskip("epaswmm_bmi")
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(two_gages(tmp_path, 0), run="forcing-site-two-gages", days=21)
        try:
            b.run()
        finally:
            b.finalize()
    t = b.ledger.table()
    k = "site:campus:"
    np.testing.assert_allclose(t[k + "swat_land:precipitation"], t[k + "rain:set"], rtol=1e-6, atol=1e-3)
    assert t[k + "rain:set"][19] == pytest.approx(8.0 / 1000 * AREA, rel=1e-6)


@pytest.mark.slow
def test_several_gages_off_swats_rain_refused(swatplus, tmp_path):
    pytest.importorskip("epaswmm_bmi")
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError, match=r"its gages' rain weighted by their subcatchments' area is 8.231 mm on "
                                             r"2010-01-20, and SWAT\+ 8.000 mm on the site's land \(1 days differ by "
                                             r"more than rain_atol 0.01 mm; that day the gages had, in mm: RG1 8.600, "
                                             r"RG2 7.000\)"):
            Basin(two_gages(tmp_path, 1), run="forcing-site-two-gages-off")


@pytest.mark.slow
def test_a_site_keeping_its_own_rain_beside_swatplus_is_refused(swatplus):
    pytest.importorskip("epaswmm_bmi")
    from basinledger.driver import Basin
    cfg = load("site")
    cfg.sites[0].rain = {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError, match="would keep the .inp's own rain"):
            Basin(cfg, run="forcing-site-own-rain-swat")


def test_land_precipitation_refusals(swatplus, tmp_path):
    proj = tmp_path / "osu"
    shutil.copytree(swatplus / "Osu_1hru", proj)
    first, last = dt.date(2010, 1, 1), dt.date(2010, 1, 31)
    mm = W.land_precipitation(proj, None, {"hru0001": 1000.0}, first, last)
    assert mm.sum() == pytest.approx(W.gage_records(proj, "Imsilpcp.pcp").between(first, last).values.sum())
    with pytest.raises(KeyError, match="no HRUs"):
        W.land_precipitation(proj, None, {"hru0009": 1.0}, first, last)
    lines = (proj / "codes.bsn").read_text().splitlines()
    head, row = lines[1].split(), lines[2].split()
    row[head.index("lapse")] = "1"
    lines[2] = "  ".join(row)
    (proj / "codes.bsn").write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError, match="lapse"):
        W.land_precipitation(proj, None, {"hru0001": 1000.0}, first, last)


# ---------- users' weather without a surface model ----------
class WeatherUser:
    """The synthetic user with an air temperature input, which it keeps."""

    def __new__(cls):
        from basinledger.testing import SyntheticUser

        class _User(SyntheticUser):
            seen: list = []

            def __init__(self):
                super().__init__()
                self._inputs[TEMPERATURE] = "degC"
                self._v[TEMPERATURE] = np.zeros(1)

            def set_value(self, name, src):
                super().set_value(name, src)
                if name == TEMPERATURE:
                    _User.seen.append(float(np.asarray(src).ravel()[0]))

        WeatherUser.cls = _User
        return _User()


def test_a_user_takes_a_places_weather():
    cfg = load("users_alone", forcing={"campus": CAMPUS})
    cfg.users[0].component = "test_run_forcing:WeatherUser"
    cfg.users[0].forcing = {"source": "forcing", "place": "campus"}
    run(cfg, "forcing-user")
    seen = np.array(WeatherUser.cls.seen)
    temperature = Hourly(CAMPUS).hours("temperature", dt.date(2010, 1, 1), 30).ravel()
    assert len(seen) >= 24 * 30
    np.testing.assert_allclose(seen[:24 * 30], temperature)


def test_a_place_without_the_weather_a_user_takes_is_refused(tmp_path):
    """A component's weather input missing from the place would run on its own default, silently: refused, unless the
    user's inputs give a constant."""
    from basinledger.driver import Basin
    from basinledger.forcing import TEMPERATURE
    rain = tmp_path / "rain.csv"
    rows = [f"{(dt.datetime(2010, 1, 1) + dt.timedelta(hours=h)).isoformat()},0" for h in range(24 * 40)]
    rain.write_text("time,precipitation\n" + "\n".join(rows) + "\n")
    cfg = load("users_alone", forcing={"campus": rain})
    cfg.users[0].component = "test_run_forcing:WeatherUser"
    cfg.users[0].forcing = {"source": "forcing", "place": "campus"}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError, match="takes temperature, and \\[forcing\\] place 'campus' \\(rain.csv\\) "
                                             "has no temperature column"):
            Basin(cfg, run="forcing-no-temperature").finalize()
        cfg.users[0].inputs = {TEMPERATURE: 12.0}
        Basin(cfg, run="forcing-constant-temperature").finalize()


def test_a_user_with_a_surface_model_takes_its_weather(tmp_path):
    p = tmp_path / "x.toml"
    p.write_text(f"""name = "x"
[swatplus]
project = "{{swatplus_refdata}}/Osu_1hru"
[forcing]
campus = "{CAMPUS.as_posix()}"
[[users]]
name = "plant"
component = "basinledger.testing:SyntheticUser"
withdrawal = "offsite:supply"
return = "outfall:creek"
forcing = {{source = "forcing", place = "campus"}}
""")
    with pytest.raises(ValueError, match="takes its weather from it"):
        C.load(p)


def test_a_user_takes_a_places_rain():
    """A place's precipitation, mm in the hour, as a user's rate, m s-1."""
    from basinledger.forcing import PRECIPITATION, hourly_inputs
    h = Hourly(CAMPUS)
    f = hourly_inputs(h, dt.datetime(2010, 1, 1))
    rain = h.hours("precipitation", dt.date(2010, 1, 1), 2)
    for k in range(48):
        assert f[PRECIPITATION](3600.0 * k + 60.0) == pytest.approx(rain.reshape(-1)[k] / 3600.0 / 1000.0)


def test_hourly_weather_from_swatplus_days_follows_the_sun():
    """A day's hours from its daily maximum and minimum: the minimum at sunrise, the maximum at 14:00 solar time, each
    joined on a half cosine to its neighbours; the vapor pressure held, so the dew point doesn't swing."""
    from basinledger.forcing import diurnal_temperature, saturation_vapor_pressure, sunrise_solar_h
    june, dec = dt.date(2010, 6, 21), dt.date(2010, 12, 21)
    assert sunrise_solar_h(0.0, june) == pytest.approx(6.0, abs=1e-9)                   # the equator: 12 h days
    assert sunrise_solar_h(43.0, june) < 4.7 < 7.3 < sunrise_solar_h(43.0, dec)        # Michigan: about 4.5 and 7.5
    assert sunrise_solar_h(80.0, june) == 0.0 and sunrise_solar_h(80.0, dec) == 12.0   # no night, no day
    sr = 5.0
    f = lambda h: diurnal_temperature(h, 10.0, 30.0, 28.0, 12.0, sr, sr)  # noqa: E731
    assert f(sr) == pytest.approx(10.0) and f(14.0) == pytest.approx(30.0)
    assert f(sr - 1e-9) == pytest.approx(10.0) and f(24 + sr - 1e-9) == pytest.approx(12.0)   # joined to the neighbours
    assert f(0.0) == pytest.approx(10.0 + 18.0 * 0.5 * (1 + np.cos(np.pi * 10 / 15)))
    hours = np.arange(0.5, 24, 1.0)
    t = np.array([f(h) for h in hours])
    assert t.argmax() in (13, 14) and t.argmin() in (4, 5) and (np.diff(t[5:14]) > 0).all()
    e = 0.6 * saturation_vapor_pressure(20.0)                     # held through the day
    rh = np.minimum(100 * e / saturation_vapor_pressure(t), 100)
    dew = 243.5 * np.log(e / 611.2) / (17.67 - np.log(e / 611.2))
    assert rh.argmin() == t.argmax() and rh.max() > 90 > 40 > rh.min()
    assert 11.5 < dew < 12.5                                      # one dew point all day


def test_swatplus_users_need_the_runs_clock(swatplus, tmp_path):
    from basinledger.forcing import HUMIDITY, TEMPERATURE, swatplus_inputs
    proj = swatplus / "Osu_1hru"
    f = swatplus_inputs(proj, "s35610n127290e", dt.datetime(2010, 6, 1), 9)
    assert HUMIDITY not in f                                      # generated by SWAT+ there
    day = [f[TEMPERATURE](3600.0 * (24 * 3 + h)) for h in range(24)]
    # 127.29 E on UTC+9: the sun's clock is 0.5 h behind the run's, so the warmest hour is about 14:30
    assert int(np.argmax(day)) in (13, 14, 15) and int(np.argmin(day)) in (4, 5, 6)

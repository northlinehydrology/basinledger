"""Reference ET as a user's input (design 0028, B0's remaining piece; forcing.reference_et): a daily CSV the study
states, its pack's gridMET ETo in mm a day, set on the component as the day's mean rate (m s-1) all day, with any
source of the user's weather or alone. Refused where the component takes none, where a constant gives it too, where
a day of the run is missing, and beside a scenario's change to the weather SWAT+ makes its PET from."""

from __future__ import annotations

import datetime as dt
import warnings

import numpy as np
import pytest

from basinledger import config as C
from basinledger.forcing import REFERENCE_ET, reference_et
from conftest import ROOT, RUNS

EX = ROOT / "examples" / "synthetic"
START = dt.datetime(2010, 1, 1)


def eto_csv(tmp_path, days=40, column="sta1", skip=None, value=None):
    rows = ["date,sta1,sta2"]
    for d in range(days):
        if d == skip:
            continue
        v = value if value is not None else 1.0 + 4.0 * d / days   # mm a day
        rows.append(f"{(START + dt.timedelta(days=d)).date()},{v},{2 * v}")
    p = tmp_path / "eto.csv"
    p.write_text("\n".join(rows) + "\n")
    return p


class EtUser:
    """The synthetic user with a reference ET input, which it keeps."""

    def __new__(cls):
        from basinledger.testing import SyntheticUser

        class _User(SyntheticUser):
            seen: list = []

            def __init__(self):
                super().__init__()
                self._inputs[REFERENCE_ET] = "m s-1"
                self._v[REFERENCE_ET] = np.zeros(1)

            def set_value(self, name, src):
                super().set_value(name, src)
                if name == REFERENCE_ET:
                    _User.seen.append(float(np.asarray(src).ravel()[0]))

        EtUser.cls = _User
        return _User()


def alone(et, **forcing):
    cfg = C.load(EX / "users_alone.toml")
    cfg.run_folder = RUNS
    cfg.users[0].component = "test_reference_et:EtUser"
    cfg.users[0].forcing = {"reference_et": {"file": et, "column": "sta1"}, **forcing}
    return cfg


def run(cfg, name):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name)
        try:
            b.run()
        finally:
            b.finalize()
    return b


def test_the_days_value_is_the_rate_all_day(tmp_path):
    f = reference_et(eto_csv(tmp_path), "sta2", START, 40)
    for d in (0, 7, 39):
        mm = 2 * (1.0 + 4.0 * d / 40)
        for hour in (0, 11, 23):
            assert f(86400.0 * d + 3600.0 * hour) == pytest.approx(mm / 86_400_000.0)


@pytest.mark.parametrize("kw, column, match", [
    ({"skip": 5}, "sta1", "no reference ET for 2010-01-06"),
    ({"days": 10}, "sta1", "no reference ET for 2010-01-11 and 29 more"),
    ({}, "sta9", "no column 'sta9'"),
    ({"value": -1.0}, "sta1", "not below zero"),
])
def test_a_series_that_cant_serve_the_run_is_refused(tmp_path, kw, column, match):
    with pytest.raises(ValueError, match=match):
        reference_et(eto_csv(tmp_path, **kw), column, START, 40)


def test_the_config_takes_a_file_or_a_file_and_column(tmp_path):
    base = tmp_path
    u = {"name": "u", "forcing": {"source": "swatplus", "station": "sta035", "reference_et": "eto.csv"}}
    f = C._user_forcing(tmp_path / "x.toml", base, u)
    assert f["reference_et"] == {"file": (base / "eto.csv").resolve(), "column": "sta035"}
    u["forcing"]["reference_et"] = {"file": "eto.csv", "column": "cell_12"}
    assert C._user_forcing(tmp_path / "x.toml", base, u)["reference_et"]["column"] == "cell_12"
    for bad, match in (({"reference_et": "eto.csv"}, "needs its column"),
                       ({"reference_et": {"file": "eto.csv", "col": "a"}}, "is a daily CSV"),
                       ({"station": "sta035"}, "no source")):
        with pytest.raises(ValueError, match=match):
            C._user_forcing(tmp_path / "x.toml", base, {"name": "u", "forcing": bad})


def test_a_user_takes_the_files_reference_et(tmp_path):
    run(alone(eto_csv(tmp_path)), "reference-et")
    seen = np.array(EtUser.cls.seen)
    want = np.repeat([(1.0 + 4.0 * d / 40) / 86_400_000.0 for d in range(30)], 24)   # hourly steps, 30 days
    np.testing.assert_allclose(seen[:24 * 30], want, rtol=1e-15)


def test_with_a_places_weather_too(tmp_path):
    cfg = alone(eto_csv(tmp_path), source="forcing", place="campus")
    cfg.forcing = {"campus": EX / "weather" / "campus.csv"}
    run(cfg, "reference-et-place")
    assert len(EtUser.cls.seen) >= 24 * 30


def test_refusals_in_a_run(tmp_path):
    from basinledger.driver import Basin
    et = eto_csv(tmp_path)
    cfg = alone(et)
    cfg.users[0].component = "basinledger.testing:SyntheticUser"
    with pytest.raises(ValueError, match="takes no reference ET"):
        Basin(cfg, run="reference-et-refused").finalize()
    cfg = alone(et)
    cfg.users[0].inputs = {REFERENCE_ET: 3e-8}
    with pytest.raises(ValueError, match="given twice"):
        Basin(cfg, run="reference-et-refused").finalize()


def test_beside_a_swatplus_station(swatplus, tmp_path):
    """The station's weather and the file's reference ET together (its column the station's by default); a
    scenario's change to the weather SWAT+ makes its PET from is refused, a change to precipitation alone isn't."""
    from basinledger.driver import Basin
    station = "s35610n127290e"
    et = tmp_path / "eto.csv"
    et.write_text("date," + station + "\n" + "\n".join(f"{(START + dt.timedelta(days=d)).date()},{0.5 + 0.1 * d}"
                                                       for d in range(400)) + "\n")
    cfg = C.load(EX / "surface.toml")
    cfg.run_folder = RUNS
    cfg.rules = []
    cfg.users = [u for u in cfg.users if u.name == "mill"]
    cfg.users[0].component = "test_reference_et:EtUser"
    cfg.users[0].forcing = C._user_forcing(tmp_path / "x.toml", tmp_path, {
        "name": "mill", "forcing": {"source": "swatplus", "station": station, "reference_et": "eto.csv"}})
    b = Basin(cfg, run="reference-et-swat", days=3)
    try:
        assert set(b.users[0][1].inputs) == {REFERENCE_ET}   # the synthetic user takes no station weather
        b.run()
    finally:
        b.finalize()
    np.testing.assert_allclose(EtUser.cls.seen[:72], np.repeat([0.5, 0.6, 0.7], 24) / 86_400_000.0, rtol=1e-15)
    cfg.weather = {"change": {"precipitation": 1.1}}
    Basin(cfg, run="reference-et-swat", days=1).finalize()
    cfg.weather = {"change": {"temperature": 2.0, "precipitation": 1.1}}
    with pytest.raises(ValueError, match=r"\['temperature'\]"):
        Basin(cfg, run="reference-et-swat", days=1).finalize()


# ---------- a daily component's weather (design 0028: SupplySystemBmi steps a day) ----------

def test_a_daily_component_takes_the_days_weather(swatplus):
    """The day's mean temperature (the station's mean of its maximum and minimum), its maximum and minimum, and the
    rest as the day's means, at any time in the day; not the hourly curve's 00:00 near the minimum."""
    from basinledger import weather as W
    from basinledger.forcing import (HUMIDITY, PRECIPITATION, TEMPERATURE, TEMPERATURE_MAX, TEMPERATURE_MIN, daily,
                                     swatplus_inputs)
    proj = swatplus / "Osu_1hru"
    hourly = swatplus_inputs(proj, "s35610n127290e", START, 9)   # Korea: UTC+9
    takes = {TEMPERATURE, TEMPERATURE_MAX, TEMPERATURE_MIN, HUMIDITY, PRECIPITATION}
    f = daily(hourly, takes)
    first = START.date()
    tmax = W.gage_records(proj, "Imsiltmp.tmp", 0).between(first, first + dt.timedelta(4)).values[:, 0]
    tmin = W.gage_records(proj, "Imsiltmp.tmp", 1).between(first, first + dt.timedelta(4)).values[:, 0]
    pcp = W.gage_records(proj, "Imsilpcp.pcp").between(first, first + dt.timedelta(4)).values[:, 0]
    for d in range(5):
        for t in (86400.0 * d, 86400.0 * d + 50_000.0):
            assert f[TEMPERATURE](t) == pytest.approx(0.5 * (tmax[d] + tmin[d]), abs=1e-12)
            assert f[TEMPERATURE_MAX](t) == pytest.approx(tmax[d], abs=1e-12)
            assert f[TEMPERATURE_MIN](t) == pytest.approx(tmin[d], abs=1e-12)
            assert f[PRECIPITATION](t) == pytest.approx(pcp[d] / 86400.0 / 1000.0)   # m s-1
    assert hourly[TEMPERATURE](0.0) < f[TEMPERATURE](0.0)   # the hourly curve's midnight is below the day's mean


class DailyWeatherUser:
    """The synthetic user stepping a day, taking temperature and its daily maximum and minimum."""

    def __new__(cls):
        from basinledger.forcing import TEMPERATURE, TEMPERATURE_MAX, TEMPERATURE_MIN
        from basinledger.testing import SyntheticUser

        class _User(SyntheticUser):
            seen: list = []

            def __init__(self):
                super().__init__()
                for v in (TEMPERATURE, TEMPERATURE_MAX, TEMPERATURE_MIN):
                    self._inputs[v] = "degC"
                    self._v[v] = np.zeros(1)

            def initialize(self, config_file=None):
                super().initialize(config_file)
                self._dt = 86400.0

            def update(self):
                _User.seen.append(tuple(float(self._v[v][0]) for v in (TEMPERATURE, TEMPERATURE_MAX, TEMPERATURE_MIN)))
                super().update()

        DailyWeatherUser.cls = _User
        return _User()


def test_a_daily_component_in_a_run_takes_a_places_day():
    from basinledger.forcing import Hourly
    cfg = C.load(EX / "users_alone.toml")
    cfg.run_folder = RUNS
    cfg.forcing = {"campus": EX / "weather" / "campus.csv"}
    cfg.users[0].component = "test_reference_et:DailyWeatherUser"
    cfg.users[0].forcing = {"source": "forcing", "place": "campus"}
    run(cfg, "daily-weather")
    seen = np.array(DailyWeatherUser.cls.seen)
    h = Hourly(EX / "weather" / "campus.csv").hours("temperature", START.date(), 30)
    np.testing.assert_allclose(seen[:30], np.column_stack([h.mean(1), h.max(1), h.min(1)]), rtol=1e-12)

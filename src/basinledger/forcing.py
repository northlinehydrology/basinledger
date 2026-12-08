"""Hourly weather for water users, from the same forcing the surface model uses.

A user component's weather inputs are set before each of its steps from a forcing source, by CSDMS standard name:

    atmosphere_bottom_air__temperature                        degC     from 2 m air temperature
    atmosphere_bottom_air_water_vapor__relative_saturation    percent  from 2 m specific humidity, temperature and
                                                                       surface pressure

Sources:
- ``nextgen``: an NGIAB run's ``forcings/forcings.nc`` (NWM retrospective or AORC, per catchment, hourly, stamped in
  UTC), the catchment named in the user's config. Its stamps are moved to the run's clock ([run] utc_offset), and
  temperature and humidity, values at the stamp [A], are averaged over each hour: the hour from t to t + 1 h has the
  mean of the values at t and t + 1 h.
- ``swatplus``: a SWAT+ weather station's daily files (``<station>.tmp``, ``.hmd``) in the run's project, made
  hourly on the sun's clock at the station (its longitude, from the file's header, and [run] utc_offset): air
  temperature rises on a half cosine from the day's minimum at sunrise to its maximum at 14:00 solar time [A], and
  falls on a half cosine to the next day's minimum at the next sunrise (Goudriaan and van Laar 1994), with sunrise
  from the station's latitude and the day of the year. The air's vapor pressure is held through the day, at the day's
  relative humidity over saturation at the day's mean temperature (e = hmd es((tmax + tmin) / 2), as the studies make
  hmd), and each hour's relative humidity is e over saturation at the hour's temperature (capped at 100%): the dew
  point stays put while the air warms and cools, as it does, rather than swinging with the temperature.

- ``forcing``: a place in the run's ``[forcing]`` table, an hourly CSV (``Hourly``), for a run without a surface
  model: the run's one forcing, which its SWMM sites' rain comes from too.

Relative humidity is the ratio of vapor pressure, e = q p / (0.622 + 0.378 q), to saturation vapor pressure over
water, es = 611.2 exp(17.67 T / (T + 243.5)) Pa with T in degC (Bolton 1980), capped at 100%.

**The run's hourly forcing** (``[forcing]``; docs/components-and-links.md, round C). One CSV per place::

    [forcing]
    campus = "weather/campus_hourly.csv"

    time,precipitation,temperature,humidity
    2010-01-01T00:00,0.0,-1.2,85.0          # the hour's start on the run's clock; mm in the hour, degC, percent

Any of the three columns; every hour, in order, from the run's first midnight to its last. A SWMM site's gage takes
the precipitation (``[[sites]] rain = {RG1 = "forcing:campus"}``) and a user in a run without a surface model the
temperature and humidity (``forcing = {source = "forcing", place = "campus"}``). Beside SWAT+ the place's daily totals
are held to SWAT+'s rain on the site's land (driver ``_site_rain``), so both models have the same water.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np

TEMPERATURE = "atmosphere_bottom_air__temperature"
HUMIDITY = "atmosphere_bottom_air_water_vapor__relative_saturation"


def relative_humidity(q: np.ndarray, p_pa: np.ndarray, t_c: np.ndarray) -> np.ndarray:
    e = q * p_pa / (0.622 + 0.378 * q)
    es = 611.2 * np.exp(17.67 * t_c / (t_c + 243.5))
    return np.minimum(100.0 * e / es, 100.0)


class HourlySeries:
    """Values at hourly times (seconds since the Unix epoch, UTC); value(t) is the hour containing t. ``run_start`` is on
    the run's clock, ``utc_offset`` hours from UTC. ``instant``: the values are at their stamps (a temperature), so the
    hour from t to t + 1 h takes the mean of the values at t and t + 1 h; otherwise each value is its hour's (from its
    stamp)."""

    def __init__(self, epoch_s: np.ndarray, values: np.ndarray, run_start: dt.datetime, utc_offset: int = 0,
                 instant: bool = False):
        self.t0 = float(epoch_s[0])
        if np.any(np.diff(epoch_s) != 3600):
            raise ValueError("forcing must be hourly")
        v = np.asarray(values, dtype=float)
        self.v = 0.5 * (v[:-1] + v[1:]) if instant else v
        start_utc = (run_start - dt.timedelta(hours=utc_offset)).replace(tzinfo=dt.timezone.utc)
        self.offset = start_utc.timestamp() - self.t0

    def __call__(self, t_run_s: float) -> float:
        i = int((t_run_s + self.offset) // 3600)
        if not 0 <= i < len(self.v):
            raise IndexError(f"forcing has no hour for {t_run_s} s after the run start")
        return float(self.v[i])


def nextgen_inputs(run_folder: Path, catchment: str, run_start: dt.datetime,
                   utc_offset: int) -> dict[str, HourlySeries]:
    """Hourly temperature and humidity for one catchment of an NGIAB run, as user inputs. ``run_start`` is on the run's
    clock, ``utc_offset`` hours from UTC; the forcing's stamps are UTC."""
    import netCDF4

    with netCDF4.Dataset(Path(run_folder) / "forcings" / "forcings.nc") as d:
        ids = [str(i) for i in d["ids"][:]]
        if catchment not in ids:
            raise KeyError(f"no forcing for {catchment!r} (catchments: {', '.join(ids)})")
        k = ids.index(catchment)
        t = np.asarray(d["Time"][k, :], dtype=float)
        tk = np.asarray(d["TMP_2maboveground"][k, :], dtype=float)
        q = np.asarray(d["SPFH_2maboveground"][k, :], dtype=float)
        p = np.asarray(d["PRES_surface"][k, :], dtype=float)
    tc = tk - 273.15
    return {TEMPERATURE: HourlySeries(t, tc, run_start, utc_offset, instant=True),
            HUMIDITY: HourlySeries(t, relative_humidity(q, p, tc), run_start, utc_offset, instant=True)}


def saturation_vapor_pressure(t_c):
    """Pa over water (Bolton 1980), as relative_humidity uses."""
    return 611.2 * np.exp(17.67 * np.asarray(t_c, dtype=float) / (np.asarray(t_c, dtype=float) + 243.5))


T_MAX_SOLAR_H = 14.0   # the day's maximum temperature, hours of solar time [A] (Goudriaan and van Laar 1994)


def sunrise_solar_h(lat_deg: float, day: dt.date) -> float:
    """Sunrise in hours of local solar time at a latitude on a day: the sun's declination (Cooper 1969) and the hour
    angle where its centre crosses the horizon, held to 0-12 h where the sun doesn't set or rise."""
    doy = day.timetuple().tm_yday
    decl = np.radians(23.45) * np.sin(2 * np.pi * (284 + doy) / 365.0)
    x = -np.tan(np.radians(lat_deg)) * np.tan(decl)
    return 12.0 - np.degrees(np.arccos(np.clip(x, -1.0, 1.0))) / 15.0


def diurnal_temperature(hour_solar: float, tmin: float, tmax: float, tmax_before: float, tmin_after: float,
                        sunrise: float, sunrise_after: float) -> float:
    """The air temperature at a solar hour of a day (-12 to 36): from the day before's maximum down to the day's minimum
    at sunrise, up to its maximum at T_MAX_SOLAR_H, and down to the next day's minimum at the next sunrise, each on a
    half cosine (Goudriaan and van Laar 1994)."""
    h, peak = hour_solar, T_MAX_SOLAR_H
    if h < sunrise:      # falling from the day before's maximum
        return tmin + (tmax_before - tmin) * 0.5 * (1 + np.cos(np.pi * (h + 24 - peak) / (24 + sunrise - peak)))
    if h <= peak:        # rising to the day's maximum
        return tmin + (tmax - tmin) * 0.5 * (1 - np.cos(np.pi * (h - sunrise) / (peak - sunrise)))
    return tmin_after + (tmax - tmin_after) * 0.5 * (1 + np.cos(np.pi * (h - peak) / (24 + sunrise_after - peak)))


class DailyToHourly:
    """An hourly function of seconds since the run start from daily values keyed by date (the run's days). ``hourly``
    is given the day, its neighbours' records (the day's own where the station has none) and the hour on the run's
    clock at the middle of the hour asked for."""

    def __init__(self, days: dict, run_start: dt.datetime, hourly):
        self.days, self.start, self.hourly = days, run_start, hourly

    def __call__(self, t_run_s: float) -> float:
        when = self.start + dt.timedelta(seconds=t_run_s)
        day = when.date()
        rec = self.days.get(day)
        if rec is None:
            raise IndexError(f"the station has no day for {day}")
        one = dt.timedelta(days=1)
        hour = (when - dt.datetime.combine(day, dt.time())).total_seconds() / 3600.0
        return float(self.hourly(day, self.days.get(day - one, rec), rec, self.days.get(day + one, rec),
                                 int(hour) + 0.5))


def swatplus_inputs(project: Path, station: str, run_start: dt.datetime, utc_offset: int,
                    weather: dict | None = None) -> dict[str, DailyToHourly]:
    """Hourly temperature and humidity for a user from a SWAT+ station's daily files, as ``weather-sta.cli`` names
    them, with the days a ``[weather]`` series replaced (``weather``: what ``weather.apply`` returned), so the user
    has SWAT+'s weather. Where SWAT+ generates a variable (``sim``), there is no series: humidity is then left out,
    and the user needs it as a constant input. The files' days are the run's, ``utc_offset`` hours from UTC; the
    hours are placed on the sun's clock at the station (the module docstring)."""
    project = Path(project)
    lines = (project / "weather-sta.cli").read_text().splitlines()
    head = lines[1].split()
    row = next((ln.split() for ln in lines[2:] if ln.split() and ln.split()[0] == station), None)
    if row is None:
        raise KeyError(f"no weather station {station!r} in weather-sta.cli")
    files = dict(zip(head, row))

    def read(kind):
        name = files.get(kind, "sim")
        if name in ("sim", "null"):
            return None
        out = {}
        for ln in (project / name).read_text().splitlines()[3:]:
            f = ln.split()
            if f:
                out[dt.date(int(f[0]), 1, 1) + dt.timedelta(days=int(f[1]) - 1)] = [float(x) for x in f[2:]]
        for key, col in {"tmp": (("temperature_max", 0), ("temperature_min", 1)), "hmd": (("humidity", 0),)}[kind]:
            s = (weather or {}).get(key, {}).get("series")
            if s is not None and name in s.gages:
                k = s.gages.index(name)
                for day, v in zip(s.dates(), s.values[:, k]):
                    out[day][col] = float(v)
        return out

    tmp, hmd = read("tmp"), read("hmd")
    if tmp is None:
        raise ValueError(f"station {station!r}: SWAT+ generates its temperature; a user needs a measured series")
    lat, lon = (float(x) for x in (project / files["tmp"]).read_text().splitlines()[2].split()[2:4])
    to_solar = lon / 15.0 - utc_offset            # hours from the run's clock to the sun's at the station

    def temperature(day, before, rec, after, hour):
        one = dt.timedelta(days=1)
        return diurnal_temperature(hour + to_solar, rec[1], rec[0], before[0], after[1],
                                   sunrise_solar_h(lat, day), sunrise_solar_h(lat, day + one))

    out = {TEMPERATURE: DailyToHourly(tmp, run_start, temperature)}
    if hmd is not None:
        def humidity(day, before, rec, after, hour):
            if day not in hmd:
                raise IndexError(f"the station has no humidity for {day}")
            e = hmd[day][0] * saturation_vapor_pressure(0.5 * (rec[0] + rec[1]))
            return min(100.0 * e / saturation_vapor_pressure(temperature(day, before, rec, after, hour)), 100.0)

        out[HUMIDITY] = DailyToHourly(tmp, run_start, humidity)
    return out


class Hourly:
    """A place's hourly forcing (``[forcing]``): a ``time`` column (the hour's start, ISO, on the run's clock), then
    any of ``precipitation`` (mm in the hour), ``temperature`` (degC) and ``humidity`` (percent), every hour in
    order."""

    COLUMNS = ("precipitation", "temperature", "humidity")

    def __init__(self, path: Path):
        import csv
        self.path = Path(path)
        with open(self.path, newline="", encoding="utf-8-sig") as f:    # -sig: Excel's "CSV UTF-8" starts with a BOM
            rows = [r for r in csv.reader(f) if any(x.strip() for x in r)]
        if len(rows) < 2:
            raise ValueError(f"{self.path}: {'no header' if not rows else 'a header and no hours'}; an hourly forcing "
                             "has a time column and a row for every hour")
        head = [h.strip() for h in rows[0]]
        if head[0] != "time":
            raise ValueError(f"{self.path}: the first column is time (the hour's start), not {head[0]!r}")
        unknown = [h for h in head[1:] if h not in self.COLUMNS]
        if unknown or not head[1:]:
            raise ValueError(f"{self.path}: columns {unknown or 'none'}; an hourly forcing has any of "
                             f"{', '.join(self.COLUMNS)}")
        repeated = sorted({h for h in head[1:] if head[1:].count(h) > 1})
        if repeated:
            raise ValueError(f"{self.path}: column {', '.join(repeated)} given more than once")
        self.times, values = [], []
        for n, r in enumerate(rows[1:], start=2):
            if len(r) != len(head):
                raise ValueError(f"{self.path}, line {n}: {len(r)} values for {len(head)} columns")
            try:
                t = dt.datetime.fromisoformat(r[0].strip())
                values.append([float(x) for x in r[1:]])
            except ValueError as e:
                raise ValueError(f"{self.path}, line {n}: {e}") from None
            if t.tzinfo is not None:   # the run's clock has no zone: a zone would shift every hour silently
                raise ValueError(f"{self.path}, line {n}: {r[0].strip()} has a time zone; give times on the run's "
                                 "clock, without an offset")
            self.times.append(t)
        if any((b - a) != dt.timedelta(hours=1) for a, b in zip(self.times, self.times[1:])):
            k = next(i for i, (a, b) in enumerate(zip(self.times, self.times[1:])) if b - a != dt.timedelta(hours=1))
            raise ValueError(f"{self.path}: the times must be every hour, in order; {self.times[k]} is followed by "
                             f"{self.times[k + 1]} (line {k + 3})")
        values = np.array(values, dtype=float)
        if not np.all(np.isfinite(values)):
            raise ValueError(f"{self.path}: missing or non-finite values")
        self.columns = {h: values[:, i] for i, h in enumerate(head[1:])}
        if "precipitation" in self.columns and np.any(self.columns["precipitation"] < 0):
            raise ValueError(f"{self.path}: precipitation can't be negative")

    def hours(self, column: str, start: dt.date, days: int) -> np.ndarray:
        """A column's values for the run's days, (days, 24)."""
        if column not in self.columns:
            raise KeyError(f"{self.path}: no {column} column")
        first = dt.datetime.combine(start, dt.time())
        i = (first - self.times[0]) // dt.timedelta(hours=1) if self.times else -1
        if i < 0 or (first - self.times[0]) % dt.timedelta(hours=1) or i + 24 * days > len(self.times):
            end = first + dt.timedelta(days=days)
            raise ValueError(f"{self.path}: runs {self.times[0]} to {self.times[-1]}; the run needs every hour from "
                             f"{first} to {end - dt.timedelta(hours=1)}")
        return self.columns[column][i:i + 24 * days].reshape(days, 24)

    def series(self, column: str, run_start: dt.datetime) -> HourlySeries:
        epoch = np.array([t.replace(tzinfo=dt.timezone.utc).timestamp() for t in self.times])
        return HourlySeries(epoch, self.columns[column], run_start)


def hourly_inputs(table: Hourly, run_start: dt.datetime) -> dict[str, HourlySeries]:
    """Hourly temperature and humidity for a user from a ``[forcing]`` place, where it has them."""
    out = {}
    for column, name in (("temperature", TEMPERATURE), ("humidity", HUMIDITY)):
        if column in table.columns:
            out[name] = table.series(column, run_start)
    return out

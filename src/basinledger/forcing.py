"""Hourly weather for water users, from the same forcing the surface model uses.

A user component's weather inputs are set before each of its steps from a forcing source, by CSDMS standard name:

    atmosphere_bottom_air__temperature                        degC     from 2 m air temperature
    atmosphere_bottom_air_water~vapor__relative_saturation    percent  from 2 m specific humidity, temperature and
                                                                       surface pressure

and, from a SWAT+ station or a ``[forcing]`` place, what a pond's or a lagoon's energy and water balance takes
(waterledger-models' CoolingPondBmi, TailingsPondBmi, WastewaterLagoonBmi):

    atmosphere_water__precipitation_leq-volume_flux           m s-1    rain on it
    land_surface_radiation~incoming~shortwave__energy_flux    W m-2    a SWAT+ station's solar radiation
    atmosphere_bottom_air_flow__reference_height_speed        m s-1    a SWAT+ station's wind (SWAT+'s, at its own
                                                                       height: set the component's wind height)

These are the CSDMS Standard Names the BMI wrappers share (swatplus-bmi, hecras-bmi, hechms-bmi), which
waterledger-models takes from 3.37.0: a component lists only them among its inputs, and the driver sets only the
inputs a component lists. Precipitation is m s-1, as in every wrapper; waterledger-models turns it into its own
mm s-1 inside.

and, where the user's forcing names one (``reference_et``), reference evapotranspiration, which lawns, turf and herds
work from (design 0028, section 3, B0):

    atmosphere_bottom_air__reference_evapotranspiration_volume_flux   m s-1   a daily series, the day's mean rate all
                                                                               day [A]; design 0028's name [A: name]

from a daily CSV (``date``, then a column per station, cell or place, mm a day): a study's pack's gridMET ETo (the ASCE
grass reference), or any daily reference ET the study states. It goes with any source (a SWAT+ station, a NextGen
catchment, a ``[forcing]`` place), or alone. Set, it wins over the component's own estimate from the other variables.
SWAT+'s own PET isn't passed: SWAT+ computes it in its day, after the users' (left open).

A component whose step is a day (a town's supply system) takes each of these as the day's mean, not the value at
its step's start (00:00, near the day's minimum temperature), and, where it takes them, the day's maximum and minimum
temperature, ``atmosphere_bottom_air__diurnal_max_of_temperature`` and ``__diurnal_min_of_temperature`` (degC; a SWAT+
station's own, the hourly series' extremes otherwise): ``daily``.

Surface pressure isn't passed (the components' default is sea level's): CoolingWaterBmi takes it, and a pressure
from the station's elevation would change every existing data center's run.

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
  Precipitation, solar radiation and wind are the day's mean rate all day, so a component's day gets SWAT+'s day's
  total at any time step [A] (no diurnal shape: a sub-daily component sees sun at night and rain spread over the
  day). A variable SWAT+ generates (``sim``) has no series and is left out.

- ``forcing``: a place in the run's ``[forcing]`` table, an hourly CSV (``Hourly``), for a run without a surface
  model: the run's one forcing, which its SWMM sites' rain comes from too.

Relative humidity is the ratio of vapor pressure, e = q p / (0.622 + 0.378 q), to saturation vapor pressure over
water, es = 611.2 exp(17.67 T / (T + 243.5)) Pa with T in degC (Bolton 1980), capped at 100%.

**The run's hourly forcing** (``[forcing]``; docs/components-and-links.md, round C). One CSV per place::

    [forcing]
    campus = "weather/campus_hourly.csv"

    time,precipitation,temperature,humidity
    2010-01-01T00:00,0.0,-1.2,85.0          # the hour's start on the run's clock; mm in the hour, degC, percent

Any of the three columns; every hour, in order, from the run's first midnight to its last. HEC-RAS's water
temperature also reads ``shortwave`` (W m-2), ``cloud`` (fraction), ``wind`` (m s-1) and ``pressure`` (Pa), with the
temperature and humidity, for each met dataset of its plan (coupling/hecras.py). HSPF reads any of them its UCI does,
and ``potential_et`` (mm in the hour; coupling/hspf_met.py). A SWMM site's gage takes
the precipitation (``[[sites]] rain = {RG1 = "forcing:campus"}``) and a user in a run without a surface model the
temperature, humidity and precipitation (``forcing = {source = "forcing", place = "campus"}``). Beside SWAT+ the place's daily totals
are held to SWAT+'s rain on the site's land (driver ``_site_rain``), so both models have the same water.
"""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import numpy as np

TEMPERATURE = "atmosphere_bottom_air__temperature"
HUMIDITY = "atmosphere_bottom_air_water~vapor__relative_saturation"
PRECIPITATION = "atmosphere_water__precipitation_leq-volume_flux"           # m s-1
SHORTWAVE = "land_surface_radiation~incoming~shortwave__energy_flux"        # W m-2
WIND = "atmosphere_bottom_air_flow__reference_height_speed"                 # m s-1
REFERENCE_ET = "atmosphere_bottom_air__reference_evapotranspiration_volume_flux"  # m s-1 [A: name], design 0028
TEMPERATURE_MAX = "atmosphere_bottom_air__diurnal_max_of_temperature"       # degC, a daily component's (design 0028)
TEMPERATURE_MIN = "atmosphere_bottom_air__diurnal_min_of_temperature"       # degC
MM_PER_M = 1000.0


class DayMean:
    """A daily component's input: the mean of the hourly series over the day its step starts in (24 hours, each
    read at its start), so a daily step sees the day, not its first hour."""

    def __init__(self, hourly, how=np.mean):
        self.hourly, self.how = hourly, how

    def __call__(self, t_run_s: float) -> float:
        start = np.floor(t_run_s / 86400.0 + 1e-9) * 86400.0
        return float(self.how([self.hourly(start + 3600.0 * h) for h in range(24)]))


class StationDay:
    """A daily component's input from a station's own day (``of`` its record), the day its step starts in."""

    def __init__(self, series: "DailyToHourly", of):
        self.series, self.of = series, of

    def __call__(self, t_run_s: float) -> float:
        start = np.floor(t_run_s / 86400.0 + 1e-9) * 86400.0
        day = (self.series.start + dt.timedelta(seconds=start)).date()
        rec = self.series.days.get(day)
        if rec is None:
            raise IndexError(f"the station has no day for {day}")
        return float(self.of(rec))


def daily(series: dict, takes: set) -> dict:
    """The hourly inputs as a daily component takes them: each the day's mean, and, where it takes them, the day's
    maximum and minimum temperature. A SWAT+ station's temperature is its own day: the mean of its maximum and
    minimum, and those two (the hourly curve on the sun's clock blends in the neighbouring days, so its run day's
    hours keep neither); an hourly place's or catchment's are its hours' mean and extremes."""
    out = {k: DayMean(f) for k, f in series.items()}
    t = series.get(TEMPERATURE)
    if t is not None:
        own = getattr(t, "day", None)
        if own:
            out[TEMPERATURE] = StationDay(t, own["mean"])
        if TEMPERATURE_MAX in takes:
            out[TEMPERATURE_MAX] = StationDay(t, own["max"]) if own else DayMean(t, np.max)
        if TEMPERATURE_MIN in takes:
            out[TEMPERATURE_MIN] = StationDay(t, own["min"]) if own else DayMean(t, np.min)
    return out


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
    clock at the middle of the hour asked for. ``day``, where given, is the station's own day for a daily component
    (``{"mean"|"max"|"min": record -> value}``, read by ``daily``)."""

    def __init__(self, days: dict, run_start: dt.datetime, hourly, day: dict | None = None):
        self.days, self.start, self.hourly, self.day = days, run_start, hourly, day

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
    """Hourly weather for a user from a SWAT+ station's daily files, as ``weather-sta.cli`` names them, with the
    days a ``[weather]`` series replaced (``weather``: what ``weather.apply`` returned), so the user has SWAT+'s
    weather (the module docstring). Where SWAT+ generates a variable (``sim``), there is no series: it is then left
    out, and the user needs it as a constant input or runs on its component's default. The files' days are the run's,
    ``utc_offset`` hours from UTC; temperature and humidity are placed on the sun's clock at the station."""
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
        for key, col in {"tmp": (("temperature_max", 0), ("temperature_min", 1)), "hmd": (("humidity", 0),),
                         "pcp": (("precipitation", 0),), "slr": (("solar", 0),), "wnd": (("wind", 0),)}[kind]:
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

    out = {TEMPERATURE: DailyToHourly(tmp, run_start, temperature,
                                      day={"mean": lambda r: 0.5 * (r[0] + r[1]), "max": lambda r: r[0],
                                           "min": lambda r: r[1]})}
    if hmd is not None:
        def humidity(day, before, rec, after, hour):
            if day not in hmd:
                raise IndexError(f"the station has no humidity for {day}")
            e = hmd[day][0] * saturation_vapor_pressure(0.5 * (rec[0] + rec[1]))
            return min(100.0 * e / saturation_vapor_pressure(temperature(day, before, rec, after, hour)), 100.0)

        out[HUMIDITY] = DailyToHourly(tmp, run_start, humidity)
    # (kind, variable, factor, divisor): precipitation mm a day -> mm s-1 -> m s-1, divided last so that
    # waterledger-models' mm s-1 inside (m s-1 times 1000) is the rate it had before, where floating point allows
    for kind, name, factor, div in (("pcp", PRECIPITATION, 1.0 / 86400.0, MM_PER_M),
                                    ("slr", SHORTWAVE, 1e6 / 86400.0, 1.0),       # MJ m-2 a day -> W m-2
                                    ("wnd", WIND, 1.0, 1.0)):                     # m s-1
        days = read(kind)
        if days is not None:
            out[name] = DailyToHourly(days, run_start,
                                      lambda day, before, rec, after, hour, f=factor, q=div: max(rec[0], 0.0) * f / q)
    return out


def reference_et(path: Path, column: str, run_start: dt.datetime, days: int) -> DailyToHourly:
    """A user's reference ET from a daily CSV (``date``, then a column per station, cell or place; mm a day, as
    gridMET's ETo), as its rate, m s-1, the day's mean all day [A]. Every day of the run must be in it."""
    days_ = read_daily_et(path, column, run_start.date(), days)
    return DailyToHourly(days_, run_start,
                         lambda day, before, rec, after, hour: rec[0] / 86_400_000.0)  # mm a day -> m s-1


def daily_reference_et(path: Path, column: str, start: dt.date, days: int) -> np.ndarray:
    """A column of a daily reference ET CSV (as ``reference_et`` reads it) over the run's days, mm a day, as the file
    holds them (each value parsed once, nothing rounded)."""
    rows = read_daily_et(path, column, start, days)
    return np.array([rows[start + dt.timedelta(days=i)][0] for i in range(days)], dtype=np.float64)


def read_daily_et(path: Path, column: str, first: dt.date, days: int) -> dict[dt.date, list[float]]:
    """Every day of a daily reference ET CSV's column (``date``, then a column per station, cell or place; mm a day),
    each ``[value]``, checked finite and not below zero, with every one of the run's days in it."""
    import csv
    path = Path(path)
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f)]
    if not rows or "date" not in rows[0]:
        raise ValueError(f"{path}: reference ET is a CSV with a date column, then a column per station (mm a day)")
    if column not in rows[0]:
        raise ValueError(f"{path}: no column {column!r} for reference ET (columns: "
                         f"{', '.join(k for k in rows[0] if k != 'date')})")
    days_ = {}
    for n, r in enumerate(rows, start=2):
        try:
            d, v = dt.date.fromisoformat(r["date"].strip()), float(r[column])
        except (ValueError, AttributeError) as e:
            raise ValueError(f"{path}, line {n}: {e}") from None
        if not np.isfinite(v) or v < 0:
            raise ValueError(f"{path}, line {n}: reference ET {v} on {d}; mm a day, finite and not below zero")
        days_[d] = [v]
    missing = [first + dt.timedelta(days=i) for i in range(days) if first + dt.timedelta(days=i) not in days_]
    if missing:
        raise ValueError(f"{path}: column {column!r} has no reference ET for {missing[0]}"
                         + (f" and {len(missing) - 1} more of the run's days" if len(missing) > 1 else ""))
    return days_


class Hourly:
    """A place's hourly forcing (``[forcing]``): a ``time`` column (the hour's start, ISO, on the run's clock), then
    any of ``precipitation`` (mm in the hour), ``temperature`` (degC) and ``humidity`` (percent), and, for a river's
    energy budget (HEC-RAS's water temperature), ``shortwave`` (W m-2 at the surface), ``cloud`` (fraction, 0 to 1),
    ``wind`` (m s-1) and ``pressure`` (Pa), and ``potential_et`` (mm in the hour) for HSPF, every hour in order."""

    COLUMNS = ("precipitation", "temperature", "humidity", "shortwave", "cloud", "wind", "pressure", "potential_et")
    # the least and most each column may hold (one forcing, read the same way by every model that takes it)
    LIMITS = {"shortwave": (0.0, math.inf), "cloud": (0.0, 1.0), "wind": (0.0, math.inf), "pressure": (1e4, 1.2e5),
              "potential_et": (0.0, math.inf)}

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
        for c, (lo, hi) in self.LIMITS.items():
            v = self.columns.get(c)
            if v is not None and (np.any(v < lo) or np.any(v > hi)):
                raise ValueError(f"{self.path}: {c} runs {v.min():g} to {v.max():g}; it is "
                                 + {"shortwave": "W m-2, not negative",
                                    "cloud": "a fraction, 0 to 1", "wind": "m s-1, not negative",
                                    "pressure": "Pa, 10,000 to 120,000",
                                    "potential_et": "mm in the hour, not negative"}[c])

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
    """Hourly temperature, humidity and precipitation (mm in the hour, as m s-1) for a user from a ``[forcing]``
    place, where it has them."""
    out = {}
    for column, name in (("temperature", TEMPERATURE), ("humidity", HUMIDITY)):
        if column in table.columns:
            out[name] = table.series(column, run_start)
    if "precipitation" in table.columns:
        rain = table.series("precipitation", run_start)
        rain.v = np.asarray(rain.v, dtype=float) / 3600.0 / MM_PER_M   # mm in the hour -> mm s-1 -> m s-1
        out[PRECIPITATION] = rain
    return out

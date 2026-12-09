"""Hourly weather for water users, from the same forcing the surface model uses.

A user component's weather inputs are set before each of its steps from a forcing source, by CSDMS standard name:

    atmosphere_bottom_air__temperature                        degC     from 2 m air temperature
    atmosphere_bottom_air_water_vapor__relative_saturation    percent  from 2 m specific humidity, temperature and
                                                                       surface pressure

and, from a SWAT+ station or a ``[forcing]`` place, what a pond's or a lagoon's energy and water balance takes
(waterledger-models' CoolingPondBmi, TailingsPondBmi, WastewaterLagoonBmi):

    atmosphere_water__liquid_equivalent_precipitation_rate    mm s-1   rain on it
    land_surface_radiation~incoming~shortwave__energy_flux    W m-2    a SWAT+ station's solar radiation
    atmosphere_bottom_air_flow__speed                         m s-1    a SWAT+ station's wind (SWAT+'s, at its own
                                                                       height: set the component's wind height)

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
temperature, ``atmosphere_bottom_air__max_of_temperature`` and ``__min_of_temperature`` (degC; a SWAT+ station's
own, the hourly series' extremes otherwise): ``daily``.

Surface pressure isn't passed (the components' default is sea level's): CoolingWaterBmi takes it, and a pressure
from the station's elevation would change every existing data center's run.

Sources:
- ``nextgen``: an NGIAB run's ``forcings/forcings.nc`` (NWM retrospective or AORC, per catchment, hourly), the
  catchment named in the user's config.
- ``swatplus``: a SWAT+ weather station's daily files (``<station>.tmp``, ``.hmd``, ``.pcp``, ``.slr``, ``.wnd``)
  in the run's project, made hourly [A]: air temperature on a cosine between the day's minimum at 03:00 and maximum
  at 15:00 (so the day's mean is SWAT+'s), relative humidity the day's value all day (SWAT+ keeps it as a fraction;
  here in percent). Precipitation, solar radiation and wind are the day's mean rate all day, so a component's day
  gets SWAT+'s day's total at any time step [A] (no diurnal shape: a sub-daily component sees sun at night and rain
  spread over the day). A variable SWAT+ generates (``sim``) has no series and is left out.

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
temperature, humidity and precipitation (``forcing = {source = "forcing", place = "campus"}``). Beside SWAT+ the place's daily totals
are held to SWAT+'s rain on the site's land (driver ``_site_rain``), so both models have the same water.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np

TEMPERATURE = "atmosphere_bottom_air__temperature"
HUMIDITY = "atmosphere_bottom_air_water_vapor__relative_saturation"
PRECIPITATION = "atmosphere_water__liquid_equivalent_precipitation_rate"  # mm s-1
SHORTWAVE = "land_surface_radiation~incoming~shortwave__energy_flux"     # W m-2
WIND = "atmosphere_bottom_air_flow__speed"                                # m s-1
REFERENCE_ET = "atmosphere_bottom_air__reference_evapotranspiration_volume_flux"  # m s-1 [A: name], design 0028
TEMPERATURE_MAX = "atmosphere_bottom_air__max_of_temperature"             # degC, a daily component's (design 0028)
TEMPERATURE_MIN = "atmosphere_bottom_air__min_of_temperature"             # degC


class DayMean:
    """A daily component's input: the mean of the hourly series over the day its step starts in (24 hours, each
    read at its start), so a daily step sees the day, not its first hour."""

    def __init__(self, hourly, how=np.mean):
        self.hourly, self.how = hourly, how

    def __call__(self, t_run_s: float) -> float:
        start = np.floor(t_run_s / 86400.0 + 1e-9) * 86400.0
        return float(self.how([self.hourly(start + 3600.0 * h) for h in range(24)]))


def daily(series: dict, takes: set) -> dict:
    """The hourly inputs as a daily component takes them: each the day's mean (the temperature's the station's mean
    of its maximum and minimum, which the cosine keeps), and, where it takes them, the day's maximum and minimum
    temperature from the same hours (a SWAT+ station's own, which the cosine reaches at 15:00 and 03:00)."""
    out = {k: DayMean(f) for k, f in series.items()}
    if TEMPERATURE in series:
        if TEMPERATURE_MAX in takes:
            out[TEMPERATURE_MAX] = DayMean(series[TEMPERATURE], np.max)
        if TEMPERATURE_MIN in takes:
            out[TEMPERATURE_MIN] = DayMean(series[TEMPERATURE], np.min)
    return out


def relative_humidity(q: np.ndarray, p_pa: np.ndarray, t_c: np.ndarray) -> np.ndarray:
    e = q * p_pa / (0.622 + 0.378 * q)
    es = 611.2 * np.exp(17.67 * t_c / (t_c + 243.5))
    return np.minimum(100.0 * e / es, 100.0)


class HourlySeries:
    """Values at hourly times (seconds since the Unix epoch, UTC); value(t) is the hour containing t."""

    def __init__(self, epoch_s: np.ndarray, values: np.ndarray, run_start: dt.datetime):
        self.t0 = float(epoch_s[0])
        if np.any(np.diff(epoch_s) != 3600):
            raise ValueError("forcing must be hourly")
        self.v = values
        self.offset = run_start.replace(tzinfo=dt.timezone.utc).timestamp() - self.t0

    def __call__(self, t_run_s: float) -> float:
        i = int((t_run_s + self.offset) // 3600)
        if not 0 <= i < len(self.v):
            raise IndexError(f"forcing has no hour for {t_run_s} s after the run start")
        return float(self.v[i])


def nextgen_inputs(run_folder: Path, catchment: str, run_start: dt.datetime) -> dict[str, HourlySeries]:
    """Hourly temperature and humidity for one catchment of an NGIAB run, as user inputs."""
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
    return {TEMPERATURE: HourlySeries(t, tc, run_start),
            HUMIDITY: HourlySeries(t, relative_humidity(q, p, tc), run_start)}


class DailyToHourly:
    """An hourly function of seconds since the run start from daily values keyed by date."""

    def __init__(self, days: dict, run_start: dt.datetime, hourly):
        self.days, self.start, self.hourly = days, run_start, hourly

    def __call__(self, t_run_s: float) -> float:
        when = self.start + dt.timedelta(seconds=t_run_s)
        rec = self.days.get(when.date())
        if rec is None:
            raise IndexError(f"the station has no day for {when.date()}")
        return float(self.hourly(rec, when.hour + when.minute / 60.0))


def swatplus_inputs(project: Path, station: str, run_start: dt.datetime,
                    weather: dict | None = None) -> dict[str, DailyToHourly]:
    """Hourly weather for a user from a SWAT+ station's daily files, as ``weather-sta.cli`` names them, with the
    days a ``[weather]`` series replaced (``weather``: what ``weather.apply`` returned), so the user has SWAT+'s
    weather (the module docstring). Where SWAT+ generates a variable (``sim``), there is no series: it is then left
    out, and the user needs it as a constant input or runs on its component's default."""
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

    def temperature(r, hour):
        mean, amp = 0.5 * (r[0] + r[1]), 0.5 * (r[0] - r[1])
        return mean + amp * np.cos(2 * np.pi * (hour - 15.0) / 24.0)

    out = {TEMPERATURE: DailyToHourly(tmp, run_start, temperature)}
    if hmd is not None:
        out[HUMIDITY] = DailyToHourly(hmd, run_start, lambda r, hour: min(100.0 * r[0], 100.0))
    for kind, name, factor in (("pcp", PRECIPITATION, 1.0 / 86400.0),   # mm a day -> mm s-1
                               ("slr", SHORTWAVE, 1e6 / 86400.0),       # MJ m-2 a day -> W m-2
                               ("wnd", WIND, 1.0)):                     # m s-1
        days = read(kind)
        if days is not None:
            out[name] = DailyToHourly(days, run_start, lambda r, hour, f=factor: max(r[0], 0.0) * f)
    return out


def reference_et(path: Path, column: str, run_start: dt.datetime, days: int) -> DailyToHourly:
    """A user's reference ET from a daily CSV (``date``, then a column per station, cell or place; mm a day, as
    gridMET's ETo), as its rate, m s-1, the day's mean all day [A]. Every day of the run must be in it."""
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
    first = run_start.date()
    missing = [first + dt.timedelta(days=i) for i in range(days) if first + dt.timedelta(days=i) not in days_]
    if missing:
        raise ValueError(f"{path}: column {column!r} has no reference ET for {missing[0]}"
                         + (f" and {len(missing) - 1} more of the run's days" if len(missing) > 1 else ""))
    return DailyToHourly(days_, run_start, lambda r, hour: r[0] / 86_400_000.0)  # mm a day -> m s-1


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
    """Hourly temperature, humidity and precipitation (mm in the hour, as mm s-1) for a user from a ``[forcing]``
    place, where it has them."""
    out = {}
    for column, name in (("temperature", TEMPERATURE), ("humidity", HUMIDITY)):
        if column in table.columns:
            out[name] = table.series(column, run_start)
    if "precipitation" in table.columns:
        rain = table.series("precipitation", run_start)
        rain.v = np.asarray(rain.v, dtype=float) / 3600.0
        out[PRECIPITATION] = rain
    return out

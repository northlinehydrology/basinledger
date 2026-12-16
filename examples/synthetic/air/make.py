"""Writes the synthetic AERMOD case for ``grid_air.toml`` (the [aermod] slot, coupling/aermod.py): AERMET's surface
and profile files from the synthetic campus's own hourly forcing (``weather/campus.csv``, so AERMOD and the run have
one weather), AERMOD's input (two stacks of the thermal plant, a fence ring and a basin grid of receptors, NOx with
gas dry and wet deposition), the receptor table, and ``diesel.inp`` for ``grid_air_diesel.toml``: the same case with
a stack for each of the campus's emergency diesel units (three generators and a fire pump) in place of the plant's. For the engine's tests only: the places and numbers mean nothing.

The weather AERMET needs and the forcing doesn't have (wind, humidity, pressure, cloud, mixing height) is made up
here: a steady southwesterly turning through the days, a diurnal wind speed, half cloud. The deposition parameters
are those of EPA's gas deposition test case (testgas.inp, benzene, after Wesely et al. 2002), not NOx's: they
exercise the coupling. Needs aermod-bmi's AERMET (``aermod-bmi build --aermet``).

    uv run python examples/synthetic/air/make.py
"""

from __future__ import annotations

import csv
import datetime as dt
import shutil
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
FORCING = HERE.parent / "weather" / "campus.csv"
START, DAYS = dt.date(2010, 1, 1), 16         # the grid example's 15 days, and one to spare
UTC_OFFSET = -5                               # the run's clock is local standard time
CELL = 500.0                                  # the basin grid's spacing, m: a receptor at each cell's centre
HALF = 5000.0                                 # the grid covers -HALF to HALF in x and y
FENCE = 300.0                                 # the fence: a square ring this far from the stacks
STACKS = {"STK1": (-40.0, 0.0), "STK2": (40.0, 0.0)}   # x, y, m
# height (m), exit temperature (K), exit velocity (m s-1), diameter (m) [A]
STACK = (60.0, 400.0, 20.0, 5.0)
# the emergency diesels' stacks, one a unit (grid_diesel.toml's schedule units), x, y in m; and their height (m), exit
# temperature (K), exit velocity (m s-1) and diameter (m) [A]
DIESEL_STACKS = {"G01": (-30.0, -60.0), "G02": (0.0, -60.0), "G03": (30.0, -60.0), "FP1": (60.0, 60.0)}
DIESEL_STACK = (15.0, 750.0, 40.0, 0.5)
GASDEPOS = "0.08962  1.04E-5  2.51E4  557.0"  # testgas.inp's: Da (cm2 s-1), Dw (cm2 s-1), rcl (s m-1), Henry (Pa m3 mol-1)


def weather():
    with open(FORCING, newline="") as f:
        rows = list(csv.DictReader(f))
    first = dt.datetime.combine(START, dt.time())
    rows = [r for r in rows if first <= dt.datetime.fromisoformat(r["time"]) < first + dt.timedelta(days=DAYS)]
    if len(rows) != 24 * DAYS:
        raise ValueError(f"{FORCING} has {len(rows)} of the {24 * DAYS} hours")
    start = np.array([np.datetime64(r["time"]) for r in rows], "datetime64[s]")
    n = len(rows)
    k = np.arange(n)
    hour = k % 24
    sun = np.clip(np.sin(np.pi * (hour - 7) / 10.0), 0, None)   # daylight, 07:00 to 17:00
    mixing = np.where(sun > 0, 100.0 + 900.0 * sun, np.nan)       # convective hours; AERMET makes the rest
    return {
        # the hour's end, UTC: the forcing's row is the hour that starts at its time, on local standard time
        "time": start + np.timedelta64(1, "h") - np.timedelta64(UTC_OFFSET, "h"),
        "air_temperature": np.array([float(r["temperature"]) for r in rows]) + 273.15,
        "precipitation": np.array([float(r["precipitation"]) for r in rows]),
        "wind_speed": 3.0 + 1.5 * np.sin(np.pi * (hour - 9) / 12.0).clip(0, None),
        "wind_direction": np.mod(225.0 + 90.0 * np.sin(2 * np.pi * k / (24 * 5.0)), 360.0),
        "relative_humidity": 75.0 - 15.0 * np.sin(np.pi * (hour - 6) / 12.0).clip(0, None),
        "surface_air_pressure": np.full(n, 98500.0),
        "cloud_cover": np.full(n, 0.5),
        "mixing_height": mixing,
    }


def aermet(folder: Path):
    from aermod_bmi.aermet import Site, Surface, run_aermet, write_inputs

    with tempfile.TemporaryDirectory() as tmp:
        site = Site(latitude=40.0, longitude=-83.0, elevation=280.0, utc_offset=UTC_OFFSET)
        surface = Surface.from_land_use({"cultivated": 0.7, "deciduous_forest": 0.2, "urban": 0.1})
        inputs = write_inputs(weather(), site, surface, Path(tmp), name="campus")
        result = run_aermet(inputs)
        shutil.copy(result.sfc, folder / "campus.sfc")
        shutil.copy(result.pfl, folder / "campus.pfl")


def receptors():
    """(x, y, area_m2, subbasin, fence): the fence ring, then the basin's cells."""
    out = []
    ring = np.arange(-FENCE, FENCE + 1e-9, 100.0)
    seen = set()
    for x, y in [(x, -FENCE) for x in ring] + [(FENCE, y) for y in ring] + [(x, FENCE) for x in ring[::-1]] + \
            [(-FENCE, y) for y in ring[::-1]]:
        if (x, y) not in seen:
            seen.add((x, y))
            out.append((x, y, 0.0, "", 1))
    centres = np.arange(-HALF + CELL / 2, HALF, CELL)
    for y in centres:
        for x in centres:
            out.append((float(x), float(y), CELL * CELL, "north" if y > 0 else "south", 0))
    return out


def inp(rows, stacks=STACKS, stack=STACK,
        title="Basin Ledger synthetic thermal plant: NOx from two stacks (tests only)") -> str:
    h, t, v, d = stack
    lines = ["CO STARTING",
             f"   TITLEONE  {title}",
             "   MODELOPT  CONC  DDEP  WDEP  FLAT  ALPHA",
             "   AVERTIME  1",
             "   POLLUTID  NOX",
             "   GDSEASON  1  1  2  3  3  3  3  3  4  4  5  1",
             "   GDLANUSE  36*4",
             "   RUNORNOT  RUN",
             "CO FINISHED",
             "SO STARTING"]
    for s, (x, y) in stacks.items():
        lines.append(f"   LOCATION  {s}  POINT  {x:.1f}  {y:.1f}  0.0")
    for s in stacks:   # the emission rate here is AERMOD's until the run sets each hour's
        lines.append(f"   SRCPARAM  {s}  1.0  {h:.1f}  {t:.1f}  {v:.1f}  {d:.1f}")
        lines.append(f"   GASDEPOS  {s}  {GASDEPOS}")
    lines += ["   SRCGROUP  ALL", "SO FINISHED", "RE STARTING"]
    lines += [f"   DISCCART  {x:.1f}  {y:.1f}" for x, y, *_ in rows]
    lines += ["RE FINISHED",
              "ME STARTING",
              "   SURFFILE  campus.sfc",
              "   PROFFILE  campus.pfl",
              "   SURFDATA  99999  2010",
              "   UAIRDATA  99999  2010",
              "   PROFBASE  280.0",
              "ME FINISHED",
              "OU STARTING",
              "   RECTABLE  ALLAVE  FIRST",
              "   MAXTABLE  ALLAVE  10",
              "OU FINISHED"]
    return "\n".join(lines) + "\n"


def diesel_inp(rows) -> str:
    return inp(rows, DIESEL_STACKS, DIESEL_STACK,
               "Basin Ledger synthetic emergency diesels: NOx from a stack a unit (tests only)")


def main():
    rows = receptors()
    with open(HERE / "receptors.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["x", "y", "area_m2", "subbasin", "fence"])
        for x, y, a, s, fence in rows:
            w.writerow([f"{x:.1f}", f"{y:.1f}", f"{a:.1f}", s, fence])
    (HERE / "nox.inp").write_text(inp(rows))
    (HERE / "diesel.inp").write_text(diesel_inp(rows))
    aermet(HERE)
    print(HERE)


if __name__ == "__main__":
    main()

"""Writes what ``hms_ras_gas.toml`` and ``hms_ras_air.toml`` need beside HEC's staged samples: AERMOD in the same run
as HEC-HMS and HEC-RAS, with a campus's on-site gas plant (waterledger-models' GasPlantBmi under ``[grid] onsite``) or
its emergency diesels (a scheduled plant) as its sources. For the engine's tests only: the places and numbers mean
nothing.

- ``onsite.nc`` and ``onsite.toml``: the synthetic grid (examples/synthetic/grid/build_network.py) on the HEC runs'
  clock, from Sep 3, 1998 for 5 days, with a 100 MW on-site gas unit at London (``London Gas``, cheap so it runs) [A];
- ``meshed.nc`` and ``meshed.toml``: the same grid without it, for the diesels;
- ``tifton.sfc`` and ``tifton.pfl``: AERMET's surface and profile files from the run's own forcing
  (``weather/tifton.csv``, its rain), with made-up temperature, wind, humidity, pressure, cloud and mixing heights, as
  examples/synthetic/air/make.py makes them; the slot checks the rain against the forcing hour by hour;
- ``gas.inp`` and ``receptors.csv``: examples/synthetic/air's two stacks, fence ring and basin grid on these weather
  files, the stacks now the on-site plant's;
- ``diesel.inp``: the synthetic diesels' stacks, one a unit (examples/synthetic/air/make.py's ``diesel_inp``), on the
  same receptors and weather.

Needs pypsa (Basin Ledger's grid extra) and aermod-bmi's AERMET (``aermod-bmi build --aermet``).

    uv run python examples/hec/air/make.py
"""

from __future__ import annotations

import csv
import datetime as dt
import importlib.util
import shutil
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
EXAMPLES = HERE.parent.parent
FORCING = HERE.parent / "weather" / "tifton.csv"
START, DAYS = dt.date(1998, 9, 3), 3          # the HEC runs' days (the forcing has 72 hours)
NETWORK_DAYS = 5                              # the grid's snapshots, longer than the run
UTC_OFFSET = -5                               # the run's clock is local standard time
ONSITE = {"bus": "London", "carrier": "gas", "p_nom": 100.0, "efficiency": 0.5, "marginal_cost": 1.0}   # [A]


def _module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def weather():
    """AERMET's hourly inputs: the forcing's rain, and the rest made up as the synthetic example's."""
    with open(FORCING, newline="") as f:
        rows = list(csv.DictReader(f))
    if len(rows) != 24 * DAYS:
        raise ValueError(f"{FORCING} has {len(rows)} of the {24 * DAYS} hours")
    start = np.array([np.datetime64(r["time"]) for r in rows], "datetime64[s]")
    n = len(rows)
    k = np.arange(n)
    hour = k % 24
    sun = np.clip(np.sin(np.pi * (hour - 7) / 10.0), 0, None)
    return {
        "time": start + np.timedelta64(1, "h") - np.timedelta64(UTC_OFFSET, "h"),
        "air_temperature": 273.15 + 24.0 + 6.0 * np.sin(np.pi * (hour - 9) / 12.0),
        "precipitation": np.array([float(r["precipitation"]) for r in rows]),
        "wind_speed": 3.0 + 1.5 * np.sin(np.pi * (hour - 9) / 12.0).clip(0, None),
        "wind_direction": np.mod(225.0 + 90.0 * np.sin(2 * np.pi * k / (24 * 5.0)), 360.0),
        "relative_humidity": 80.0 - 20.0 * np.sin(np.pi * (hour - 6) / 12.0).clip(0, None),
        "surface_air_pressure": np.full(n, 100500.0),
        "cloud_cover": np.full(n, 0.5),
        "mixing_height": np.where(sun > 0, 100.0 + 1200.0 * sun, np.nan),
    }


def aermet():
    from aermod_bmi.aermet import Site, Surface, run_aermet, write_inputs

    with tempfile.TemporaryDirectory() as tmp:
        site = Site(latitude=31.5, longitude=-83.5, elevation=110.0, utc_offset=UTC_OFFSET)
        surface = Surface.from_land_use({"cultivated": 0.7, "deciduous_forest": 0.2, "urban": 0.1})
        result = run_aermet(write_inputs(weather(), site, surface, Path(tmp), name="tifton"))
        shutil.copy(result.sfc, HERE / "tifton.sfc")
        shutil.copy(result.pfl, HERE / "tifton.pfl")


def main():
    grid = _module(EXAMPLES / "synthetic" / "grid" / "build_network.py", "build_network")
    n = grid.build(days=NETWORK_DAYS, start=START.isoformat())
    n.export_to_netcdf(HERE / "meshed.nc")
    (HERE / "meshed.toml").write_text((EXAMPLES / "synthetic" / "grid" / "meshed.toml").read_text()
                                      .replace("for the synthetic grid", "for hms_ras_air.toml: the synthetic grid"))
    n.add("Generator", "London Gas", **ONSITE)
    n.export_to_netcdf(HERE / "onsite.nc")
    (HERE / "onsite.toml").write_text(
        "# pypsa-bmi's config for hms_ras_gas.toml: the synthetic grid with an on-site gas unit at London "
        "(air/make.py)\n"
        + (EXAMPLES / "synthetic" / "grid" / "meshed.toml").read_text().split("\n", 1)[1]
        .replace('network = "meshed.nc"', 'network = "onsite.nc"'))
    shutil.copy(EXAMPLES / "synthetic" / "air" / "receptors.csv", HERE / "receptors.csv")
    (HERE / "gas.inp").write_text((EXAMPLES / "synthetic" / "air" / "nox.inp").read_text()
                                  .replace("synthetic thermal plant", "on-site gas plant")
                                  .replace("campus.sfc", "tifton.sfc").replace("campus.pfl", "tifton.pfl")
                                  .replace("  2010", "  1998").replace("PROFBASE  280.0", "PROFBASE  110.0"))
    air = _module(EXAMPLES / "synthetic" / "air" / "make.py", "air_make")
    (HERE / "diesel.inp").write_text(air.diesel_inp(air.receptors()).replace("campus.sfc", "tifton.sfc")
                                     .replace("campus.pfl", "tifton.pfl").replace("  2010", "  1998")
                                     .replace("PROFBASE  280.0", "PROFBASE  110.0"))
    aermet()
    print(HERE)


if __name__ == "__main__":
    main()

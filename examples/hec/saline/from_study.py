"""The Saline example's weather and upstream water temperature, from the Saline-Raisin study's hourly forcing.

    uv run python examples/hec/saline/from_study.py <study>/data/ras/forcing/2025-06-24_2025-10-01/hourly.csv

The study (ras/forcing.py) spreads gridMET's daily values for one cell over the reach (-83.81, 42.16) to hours [A]:
air temperature on a cosine from the day's minimum at 05:00 to its maximum at 15:00; the day's vapour pressure all
day; the day's shortwave on the clear-sky shape; cloud cover from shortwave against clear sky (inverted
Kasten-Czeplak); the day's mean wind; a standard atmosphere's pressure at 230 m. Its upstream water temperature is a
Mohseni et al. (1998) logistic in air temperature, fitted on USGS readings at Austin Rd [A].

Writes, beside this script:
- ``../weather/saline.csv``: the run's [forcing] place, in Basin Ledger's columns (temperature degC, humidity
  percent, shortwave W m-2, cloud fraction, wind m s-1, pressure Pa). Humidity is the study's vapour pressure over
  saturation at the hour's temperature, by Basin Ledger's saturation formula (forcing.saturation_vapor_pressure), so
  the slot turns it back into the same vapour pressure.
- ``upstream_temperature.csv``: the study's upstream water temperature, hourly (build.py writes it into the plan's
  .bc at the top of the reach and on the diffuse laterals, as the study did).
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

from basinledger.forcing import saturation_vapor_pressure

HERE = Path(__file__).resolve().parent


def main(hourly: Path) -> None:
    with open(hourly, newline="") as f:
        rows = list(csv.DictReader(f))
    with open(HERE.parent / "weather" / "saline.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["time", "temperature", "humidity", "shortwave", "cloud", "wind", "pressure"])
        for r in rows:
            t = float(r["air_c"])
            rh = 100.0 * float(r["vp_mb"]) * 100.0 / float(saturation_vapor_pressure(t))
            w.writerow([r["time"].replace(" ", "T"), r["air_c"], repr(rh), r["sw_wm2"], r["cloud"], r["wind_ms"],
                        repr(float(r["pressure_mb"]) * 100.0)])
    with open(HERE / "upstream_temperature.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["time", "temperature"])
        for r in rows:
            w.writerow([r["time"].replace(" ", "T"), r["t_upstream_c"]])


if __name__ == "__main__":
    main(Path(sys.argv[1]))

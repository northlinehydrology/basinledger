"""Writes campus.csv, the synthetic campus's hourly forcing ([forcing] campus in site*.toml), from Osu_1hru's own
records, so the campus and SWAT+ have the same weather: each day's rain is Osu_1hru's gage (Imsilpcp.pcp), falling
from 06:00 to 12:00 in shares 1, 2, 3, 3, 2, 1 of 12; the temperature is a cosine between the day's minimum at 03:00
and maximum at 15:00 (Imsiltmp.tmp), as forcing.swatplus_inputs makes it. For the engine's tests only.

    uv run python examples/synthetic/weather/campus.py
"""

import csv
import datetime as dt
from pathlib import Path

import numpy as np

from basinledger import weather as W
from basinledger.config import swatplus_refdata

START, DAYS = dt.date(2010, 1, 1), 60
SHARES = np.array([0, 0, 0, 0, 0, 0, 1, 2, 3, 3, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]) / 12.0


def main():
    project = swatplus_refdata() / "Osu_1hru"
    last = START + dt.timedelta(days=DAYS - 1)
    rain = W.gage_records(project, "Imsilpcp.pcp").between(START, last).values[:, 0]
    tmax = W.gage_records(project, "Imsiltmp.tmp", 0).between(START, last).values[:, 0]
    tmin = W.gage_records(project, "Imsiltmp.tmp", 1).between(START, last).values[:, 0]
    out = Path(__file__).with_name("campus.csv")
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["time", "precipitation", "temperature"])
        for d in range(DAYS):
            day = dt.datetime.combine(START + dt.timedelta(days=d), dt.time())
            mean, amp = 0.5 * (tmax[d] + tmin[d]), 0.5 * (tmax[d] - tmin[d])
            for h in range(24):
                t = mean + amp * np.cos(2 * np.pi * (h - 15.0) / 24.0)
                w.writerow([(day + dt.timedelta(hours=h)).isoformat(timespec="minutes"),
                            f"{rain[d] * SHARES[h]:.10g}", f"{t:.4f}"])
    print(out)


if __name__ == "__main__":
    main()

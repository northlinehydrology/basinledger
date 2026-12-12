"""The Saline HEC-HMS example's inputs, from the Saline-Raisin study's HEC-HMS model (its hms/ and data/hms/).

    uv run python examples/hec/saline/hms_from_study.py <study>

The study's HEC-HMS model (hms/project, the proof round) covers the Upper Saline to Platt Rd. The example keeps only
the part above HEC-RAS's upstream end, so HEC-HMS ends where HEC-RAS starts: its headwater subbasin HW, as the study
calibrated it (loss, transform, baseflow, canopy, snow), with its area cut from 52.5 km2 (to J-Austin) to HEC-RAS's
top's 38.6 km2 (``model_info.json``'s ``da_top``, 14.9 sq mi) [A]. Its Clark parameters stay the whole subbasin's
[A]. The part of HW below RAS's top stays in HEC-RAS's own diffuse laterals, as the study spreads Austin Rd's flow.

Writes, beside this script:
- ``hms/HW.basin``: the study's HW block, its area cut and nothing downstream (HW is the outlet).
- ``hms/spinup.csv``: HW's daily gridMET precipitation (mm), air temperature (C) and reference ET (mm) from the
  study's ``data/hms/forcing_subbasins.csv``, Jan 1, 2021 to Jun 23, 2025: build.py spins HEC-HMS up on them.
- ``hms/monthly_et.csv``: HW's mean reference ET for each month over the study's forcing (2013 on), mm a month. The
  Basin Ledger slot drives HEC-HMS from the run's one forcing, which has no ET column, so the met model takes
  Monthly Evaporation from these where the study reads its ET gages [A].
- ``../weather/saline_hw.csv``: the run's [forcing] place for HW, Jun 24 to Oct 2, 2025: each day's precipitation
  spread evenly over its hours and its mean temperature held all day, as the study writes its gages [A].
"""

from __future__ import annotations

import calendar
import csv
import json
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPIN, START, END = date(2021, 1, 1), date(2025, 6, 24), date(2025, 10, 2)


def block(lines: list[str], kind: str, name: str) -> list[str]:
    i = lines.index(f"{kind}: {name}")
    j = next(k for k in range(i, len(lines)) if lines[k] == "End:")
    return lines[i:j + 1]


def main(study: Path) -> None:
    info = json.loads((study / "ras" / "model" / "model_info.json").read_text())
    area = info["da_top"] * 2.589988110336   # sq mi to km2
    basin = (study / "hms" / "project" / "Upper_Saline.basin").read_text().splitlines()
    hw = block(basin, "Subbasin", "HW")
    out = []
    for ln in hw:
        key = ln.strip().split(":", 1)[0]
        if key == "Area":
            ln = f"     Area: {area:.4f}"
        elif key == "Downstream":
            continue
        out.append(ln)
    head = ["Basin: Saline HW", "     Description: The Saline-Raisin study's headwater subbasin HW, cut at HEC-RAS's "
            "upstream end (Basin Ledger examples/hec/saline)", "     Version: 4.14", "     Filepath Separator: \\",
            "     Unit System: Metric", "     Missing Flow To Zero: No", "     Enable Flow Ratio: No",
            "     Compute Local Flow At Junctions: No", "     Unregulated Output Required: No", "",
            "     Enable Sediment Routing: No", "End:", ""]
    (HERE / "hms" / "HW.basin").write_text("\n".join(head + out) + "\n")

    with open(study / "data" / "hms" / "forcing_subbasins.csv", newline="") as f:
        rows = [(date.fromisoformat(r["date"]), float(r["HW_pr"]), float(r["HW_tavg"]), float(r["HW_pet"]))
                for r in csv.DictReader(f)]
    with open(HERE / "hms" / "spinup.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["date", "precipitation", "temperature", "et"])
        for d, p, t, e in rows:
            if SPIN <= d < START:
                w.writerow([d.isoformat(), f"{p:.4f}", f"{t:.4f}", f"{e:.4f}"])
    month = defaultdict(list)
    for d, _, _, e in rows:
        month[(d.year, d.month)].append(e)
    full = {k: v for k, v in month.items() if len(v) == calendar.monthrange(*k)[1]}
    with open(HERE / "hms" / "monthly_et.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["month", "et_mm"])
        for m in range(1, 13):
            totals = [sum(v) for (y, mm), v in full.items() if mm == m]
            w.writerow([m, f"{sum(totals) / len(totals):.2f}"])
    with open(HERE.parent / "weather" / "saline_hw.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["time", "precipitation", "temperature"])
        for d, p, t, _ in rows:
            if START <= d <= END:
                for h in range(24 if d < END else 1):
                    w.writerow([(datetime.combine(d, datetime.min.time()) + timedelta(hours=h)).isoformat(
                        timespec="minutes"), f"{p / 24:.6f}", f"{t:.4f}"])


if __name__ == "__main__":
    main(Path(sys.argv[1]))

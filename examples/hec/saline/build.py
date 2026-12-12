"""Stage the Saline-Raisin study's HEC-RAS baseline for Basin Ledger, into the cache ({cache}/hec/saline), outside
git.

    uv run python examples/hec/saline/build.py

The model (``model/``) is the Saline-Raisin study's round 2 baseline, as its ``ras/build_project.py`` wrote it: 1D
HEC-RAS 7.0.1 in SI units, 127 lidar-cut cross sections over 18.9 km of the Saline River from above the campus outfall
to Maple Rd (USGS 04176400), Jun 24 to Oct 1, 2025, with water temperature by HEC-RAS's energy budget
(``TemperatureEnergyBudget``). Its flows are USGS daily flows at Austin Rd and Maple Rd spread by drainage area [A];
the campus sanitary and dewatering laterals carry no flow in this plan (Basin Ledger's users fill them). See the
study's ``ras/README.md`` for every [A].

Windows HEC-RAS runs the plan once (``Ras.exe -c``, natively or in the Parallels VM: hecras-bmi-stage) to
preprocess it and write the water quality input (``.bc01``); it is then staged (``hecras_bmi.stage``) with the
study's boundary water temperatures written into the ``.bc01`` [A]:

- the top of the reach and the diffuse laterals: the study's upstream estimate (``upstream_temperature.csv``, a
  Mohseni logistic in air temperature);
- the Saline WWTP's lateral: 21 C; the campus sanitary lateral: 20 C; the dewatering lateral: 11 C.

The weather in the ``.bc01`` is left as Ras.exe writes it from the ``.w01``: Basin Ledger writes the run's forcing
over it at each run's start. About two minutes in the VM.
"""

from __future__ import annotations

import csv
import datetime as dt
import os
import shutil
import sys
from pathlib import Path

from basinledger.config import cache_dir

HERE = Path(__file__).resolve().parent
CONSTANT = {"18397 - 18247": 20.0, "18247 - 18097": 11.0, "4747 - 4597": 21.0}   # campus, dewatering, WWTP [A]


def series(keys: list[str]) -> dict:
    with open(HERE / "upstream_temperature.csv", newline="") as f:
        up = [(dt.datetime.fromisoformat(r["time"]), float(r["temperature"])) for r in csv.DictReader(f)]
    out = {}
    for k in keys:
        if not k.startswith("Water Temperature at: "):
            continue
        span = " - ".join(p.split()[-1] for p in k.split(" at: ", 1)[1].split(" - "))
        v = CONSTANT.get(span)
        out[k] = up if v is None else [(up[0][0], v), (up[-1][0], v)]
    return out


def main(out: Path) -> Path:
    from hecras_bmi.stage import compute, series_keys, stage
    from hecras_bmi.wq import Bc
    from hecras_bmi.windows import WindowsHost

    work = out / "windows"
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(HERE / "model", work)
    runner = os.environ.get("HECRAS_WINDOWS_RUNNER", "parallels" if sys.platform == "darwin" else "native")
    compute(work, "Saline", ["01"], host=WindowsHost(runner, os.environ.get("HECRAS_VM", "Windows 11"),
                                                      guest_dir=r"C:\hecras-bmi-ras"))
    s = stage(work, "Saline", "01", out / "p01", series=series(series_keys(Bc.read(work / "Saline.bc01"))),
              overwrite=True)
    return s.plan


if __name__ == "__main__":
    print(main(cache_dir() / "hec" / "saline"))

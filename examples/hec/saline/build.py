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

    uv run python examples/hec/saline/build.py --end 2025-07-01

stages the same plan ending earlier into ``{cache}/hec/saline_until_20250701``: the whole plan's staged folder, its
``Simulation Date`` cut and nothing else changed, run again in Ras.exe (from the whole plan's preprocessed geometry,
so the plan HDF keeps its ``Geometry Time``, which hecras-bmi's ``load_state`` compares). The restart tests save a
run on it and continue on the whole plan (a later end, which ``load_state`` allows). Stage the whole plan first.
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


def main(out: Path, end: dt.date | None = None) -> Path:
    from hecras_bmi.stage import compute, series_keys, stage
    from hecras_bmi.wq import Bc
    from hecras_bmi.windows import WindowsHost

    work = out / "windows"
    if work.exists():
        shutil.rmtree(work)
    whole = out.parent / "saline" / "windows"
    if end is not None and not (whole / "Saline.g01.hdf").exists():
        raise FileNotFoundError(f"stage the whole plan first ({whole.parent}): the plan ending earlier takes its "
                                "preprocessed geometry, so its plan HDF differs from the whole plan's only in the end")
    if end is None:
        shutil.copytree(HERE / "model", work)
    else:   # the whole plan's folder as Ras.exe left it, its geometry preprocessed (the same Geometry Time)
        shutil.copytree(whole, work)
    if end is not None:   # the same plan, its simulation cut at an earlier midnight
        plan = work / "Saline.p01"
        text = plan.read_bytes()   # as bytes: Ras.exe reads the plan's CRLF lines, and nothing else may change
        old = b"Simulation Date=24JUN2025,0000,01OCT2025,0000"
        if text.count(old) != 1:
            raise ValueError(f"{plan}: no {old!r} to cut")
        cut = f"Simulation Date=24JUN2025,0000,{end.strftime('%d%b%Y').upper()},0000"
        plan.write_bytes(text.replace(old, cut.encode()))
    runner = os.environ.get("HECRAS_WINDOWS_RUNNER", "parallels" if sys.platform == "darwin" else "native")
    compute(work, "Saline", ["01"], host=WindowsHost(runner, os.environ.get("HECRAS_VM", "Windows 11"),
                                                      guest_dir=r"C:\hecras-bmi-ras"))
    s = stage(work, "Saline", "01", out / "p01", series=series(series_keys(Bc.read(work / "Saline.bc01"))),
              overwrite=True)
    return s.plan


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--end":
        e = dt.date.fromisoformat(sys.argv[2])
        print(main(cache_dir() / "hec" / f"saline_until_{e:%Y%m%d}", e))
    else:
        print(main(cache_dir() / "hec" / "saline"))

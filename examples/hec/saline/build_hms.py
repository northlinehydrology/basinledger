"""Stage the Saline HEC-HMS example's project for Basin Ledger, into the cache ({cache}/hec/saline_hms), outside git.

    HECHMS_HOME=<HEC-HMS 4.14> uv run python examples/hec/saline/build_hms.py

The project is the Saline-Raisin study's headwater subbasin HW, cut at HEC-RAS's upstream end (``hms/``, written by
``hms_from_study.py``): soil moisture accounting, Clark, linear-reservoir baseflow, simple canopy and surface,
temperature-index snow, as the study calibrated them; precipitation and air temperature from gages (``P-HW`` and
``T-HW``, which a run's [hechms] points at its forcing); Monthly Evaporation from the study's mean reference ET [A].
HEC-HMS runs hourly.

HEC-HMS spins up from Jan 1, 2021 on the study's daily gridMET values for HW (``hms/spinup.csv``; each day's
precipitation spread evenly over its hours and its mean temperature held all day, as the study writes its gages
[A]), and saves its state at midnight on Jun 24, 2025 (``basinStates/spinup.state``). The staged run then starts
from that state, Jun 24 to Oct 2, 2025: the Basin Ledger runs' window. About half a minute.

    uv run python examples/hec/saline/build_hms.py --end 2025-07-01

copies the staged project with the run's control ending earlier, into ``{cache}/hec/saline_hms_until_20250701``
(a copy, not a second spin-up: HEC-HMS stamps the basin and met files with the time it computed, and hechms-bmi's
``load_state`` compares them): the restart tests save a run on it and continue on the whole control (a later end,
which ``load_state`` allows).
"""

from __future__ import annotations

import csv
import datetime as dt
import os
import shutil
from pathlib import Path

from basinledger.config import cache_dir

HERE = Path(__file__).resolve().parent
NAME, RUN, SPIN = "saline_hw", "Saline HW", dt.datetime(2021, 1, 1)
START, END = dt.datetime(2025, 6, 24), dt.datetime(2025, 10, 2)


def met(et: list[float]) -> str:
    pan = "".join(f"     Pan Evaporation: {v:.2f}\n" for v in et)
    coef = "     Evapotranspiration Coefficient: 1.0\n" * 12
    return (f"""Meteorology: HW
     Description: The Saline-Raisin study's gridMET for HW: precipitation and air temperature from gages, the
     Version: 4.14
     Unit System: Metric
     Set Missing Data to Default: No
     Precipitation Method: Specified Average
     Air Temperature Method: Gage
     Atmospheric Pressure Method: None
     Dew Point Method: None
     Wind Speed Method: None
     Shortwave Radiation Method: None
     Longwave Radiation Method: None
     Snowmelt Method: None
     Evapotranspiration Method: Monthly Evaporation
     Use Basin Model: Saline HW
End:

Precip Method Parameters: Specified Average
End:

Evapotranspiration Method Parameters: Monthly Evaporation
End:

Air Temperature Method Parameters: Gage
End:

Subbasin: HW
     Gage: P-HW

     Begin Et: Monthly Evaporation
{pan}{coef}     End Et:

     Begin Air Temperature: Gage
     Lapse Rate Method: None
     End Lapse Rate Method:
     Temperature Gage Name: T-HW
     End Air Temperature:
End:
""").replace("from gages, the\n", "from gages, the study's mean reference ET by month\n")


def gage(name: str, kind: str, path: str) -> str:
    return (f"Gage: {name}\n     Gage: {name}\n     Gage Type: {kind}\n     Reference Height Units: Feet\n"
            f"     Reference Height: 32808\n     Data Source Type: External DSS\n     Filename: spinup.dss\n"
            f"     Pathname: {path}\nEnd:\n\n")


def main(out: Path, hms: Path) -> Path:
    from hechms_bmi.engine import Engine
    from hechms_bmi.project import Project, hec_minutes, hms_date

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / f"{NAME}.hms").write_text(f"""Project: {NAME}
     Description: The Saline-Raisin study's HEC-HMS headwater subbasin, cut at HEC-RAS's upstream end
     Version: 4.14
     Filepath Separator: \\
     DSS File Name: {NAME}.dss
End:

Precipitation: HW
     Filename: HW.met
End:

Basin: Saline HW
     Filename: HW.basin
End:

Control: Saline HW
     FileName: Saline_HW.control
End:
""")
    shutil.copy2(HERE / "hms" / "HW.basin", out / "HW.basin")
    with open(HERE / "hms" / "monthly_et.csv", newline="") as f:
        et = [float(r["et_mm"]) for r in csv.DictReader(f)]
    (out / "HW.met").write_text(met(et))
    p, t = "/GRIDMET/HW/PRECIP-INC//1HOUR/FORCING/", "/GRIDMET/HW/TEMPERATURE//1HOUR/FORCING/"
    (out / f"{NAME}.gage").write_text(f"Gage Manager: {NAME}\n     Gage Manager: {NAME}\n     Version: 4.14\n"
                                      "     Filepath Separator: \\\nEnd:\n\n"
                                      + gage("P-HW", "Precipitation", p) + gage("T-HW", "Temperature", t))
    (out / "Saline_HW.control").write_text(
        f"Control: Saline HW\n     Version: 4.14\n     Start Date: {hms_date(SPIN)}\n     Start Time: 00:00\n"
        f"     End Date: {hms_date(START)}\n     End Time: 00:00\n     Time Interval: 60\nEnd:\n")
    (out / f"{NAME}.run").write_text(
        f"Run: {RUN}\n     Log File: run.log\n     DSS File: results.dss\n     Is Save Spatial Results: No\n"
        "     Basin: Saline HW\n     Precip: HW\n     Control: Saline HW\n     Save State Type: None\n"
        "     Time-Series Output: Save All\nEnd:\n")
    prj = Project(out / f"{NAME}.hms")

    # the spin-up's forcing: day D's values on the hours ending 01:00 to 24:00 of D (the study's layout)
    with open(HERE / "hms" / "spinup.csv", newline="") as f:
        days = [(dt.datetime.fromisoformat(r["date"]), float(r["precipitation"]), float(r["temperature"]))
                for r in csv.DictReader(f)]
    hours = [hec_minutes(d + dt.timedelta(hours=h)) for d, _, _ in days for h in range(1, 25)]
    with Engine(hms, mounts=[out]) as eng:
        eng.write(out / "spinup.dss", p, hours, [x / 24 for _, x, _ in days for _ in range(24)], "MM", "PER-CUM")
        eng.write(out / "spinup.dss", t, [hec_minutes(SPIN)] + hours,
                  [days[0][2]] + [x for _, _, x in days for _ in range(24)], "DEG C", "INST-VAL")
        prj.set_states(RUN, None, "spinup", START)
        eng.compute(prj.hms, RUN)
    state = prj.state_file("spinup")
    if not state.exists():
        raise RuntimeError(f"HEC-HMS saved no state: see {out / 'run.log'}")
    prj.repair_state("spinup")
    prj.set_window(RUN, START, END)
    prj.set_states(RUN, "spinup", None, None)
    (out / "results.dss").unlink(missing_ok=True)
    return prj.hms


if __name__ == "__main__":
    import sys

    if len(sys.argv) == 3 and sys.argv[1] == "--end":
        from hechms_bmi.project import Project

        e = dt.datetime.fromisoformat(sys.argv[2])
        whole, out = cache_dir() / "hec" / "saline_hms", cache_dir() / "hec" / f"saline_hms_until_{e:%Y%m%d}"
        if not (whole / f"{NAME}.hms").exists():
            raise FileNotFoundError(f"stage the whole project first ({whole})")
        if out.exists():
            shutil.rmtree(out)
        shutil.copytree(whole, out)
        prj = Project(out / f"{NAME}.hms")
        prj.set_window(RUN, START, e)
        print(prj.hms)
    else:
        print(main(cache_dir() / "hec" / "saline_hms", Path(os.environ["HECHMS_HOME"])))

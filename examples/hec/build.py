"""Stage HEC's samples for the HEC examples into the cache ({cache}/hec), outside git.

    uv run python examples/hec/build.py

HEC's samples aren't in this repository (HEC's terms): they come from the wrappers' own staging,
``$HECHMS_SAMPLES`` (HEC-HMS's samples.zip unpacked; default ~/repos/hechms-bmi/work/samples/samples) and
``$HECRAS_BMI_MODELS`` (HEC-RAS examples preprocessed by hecras-bmi's tools/stage_model.py; default
~/repos/hecras-bmi/work/models). Writing HEC-HMS's DSS files needs HEC-HMS (``$HECHMS_HOME``).

What it builds, as a study would build its own models before a run (Basin Ledger adds no elements):

- ``hec/tifton_user``: HEC's Tifton project, its control moved to Sep 3 to 6, 1998 (the days of HEC-RAS's
  groundwater example), with a source ``In`` and a specified-flow diversion ``Dv`` added at its outlet, each read from
  a gage of its own (hechms-bmi's own test layout). Their gages read zeros from ``users.dss`` until a route sets them.
- ``hec/tifton_snow``: HEC's Tifton project with temperature-index snow in two elevation bands, air temperature from
  a gage and Hamon ET, its control moved to Jan 5 to 11, 1998, the way hechms-bmi's own snow sample is built
  (hechms-bmi's scripts/snow_sample.py; HEC-HMS 4.14's spellings in its docs/hechms-notes.md). The temperature gage
  ``Thermo`` points nowhere until a run writes the run's own temperature into it.
- ``hec/tifton_et``: HEC's Tifton project reading ET from an ET gage (``Specified ET``, a crop coefficient of 1.2 on
  its canopy, as a study's gridMET reference ET is read), its control moved to Sep 3 to 6, 1998. The gage ``PET``
  reads the project's own series in ``et.dss``: ``weather/tifton_eto.csv``'s daily values spread evenly over each
  day's hours, so the project run natively is the run the example links (tests/test_hec.py).
- ``hec/tifton_gw``: ``tifton_user`` over a month (Sep 3 to Oct 3, 1998) for MODFLOW 6 under it
  (docs/design/mf6-beside-hec.md): groundwater layer 2 a pass-through (its storage small, its percolation large, its
  routing coefficient and baseflow such that it gives none), layer 1 half full at the start so water reaches the
  aquifer on the first days, and the stream exchange's pair at the subbasin's outlet, a source ``Gw in`` and a
  specified-flow diversion ``Gw out`` (the subbasin drains through it), each read from a gage of its own.
- ``hec/ras/groundwater``: HEC-RAS's groundwater interflow example (Fall River and Butte Creek), preprocessed.
- ``hec/ras/bald_eagle_2d``: HEC's Bald Eagle Creek 2D model with gridded rain (plan 06 with three internal lines,
  hecras-bmi's ``baldeagle-2d-line``, 18,066 cells, Sep 9 to 14, 2018), its 2D area's infiltration taken out so water
  added to its cells all stays (docs/design/ras2d-exchange.md). Its line ``Creek Line`` lies inside channel cell 13336,
  in the example's stretch, for the creek's loss. The rain is read from the plan HDF, so the DSS file isn't copied.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import shutil
from pathlib import Path

from basinledger.config import cache_dir

RUN = "1970 simulation"
START, DAYS = dt.datetime(1998, 9, 3), 3

SOURCE_AND_DIVERSION = """Source: In
     Canvas X: 245000
     Canvas Y: 3507000
     Downstream: Station I
     Flow Method: GAGE_FLOW
     Flow Gage: In gage
     End Flow Method:
End:

Diversion: Dv
     Canvas X: 244000
     Canvas Y: 3508000
     Downstream: Station I
     Flow Diverter: Specified
     Flow Gage: Dv gage
     End Flow Diverter:
End:

"""
GAGES = """
Gage: In gage
     Gage: In gage
     Gage Type: Flow
     Data Source Type: External DSS
     Filename: users.dss
     Pathname: /USERS/IN/FLOW//1HOUR/OBS/
End:

Gage: Dv gage
     Gage: Dv gage
     Gage Type: Flow
     Data Source Type: External DSS
     Filename: users.dss
     Pathname: /USERS/DV/FLOW//1HOUR/OBS/
End:
"""


def tifton_user(samples: Path, hms: Path, out: Path) -> Path:
    from hechms_bmi.engine import Engine
    from hechms_bmi.project import Project, edit_file, hec_minutes

    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(samples / "tifton", out)
    prj = Project.find(out)
    (prj.folder / prj.run(RUN)["DSS File"]).unlink(missing_ok=True)
    prj.set_window(RUN, START, START + dt.timedelta(days=DAYS))
    basin = prj.basin_file(RUN)
    text = basin.read_text()
    i = text.index("Basin Layer Properties:")
    basin.write_text(text[:i] + SOURCE_AND_DIVERSION + text[i:])
    edit_file(basin, "Subbasin", "74006", {"Downstream": "Dv"})
    prj.gage_file.write_text(prj.gage_file.read_text() + GAGES)
    hours = [hec_minutes(START - dt.timedelta(days=1)) + 60 * k for k in range(24 * (DAYS + 3))]
    with Engine(hms, mounts=[out]) as eng:
        for path in ("/USERS/IN/FLOW//1HOUR/OBS/", "/USERS/DV/FLOW//1HOUR/OBS/"):
            eng.write(out / "users.dss", path, hours, [0.0] * len(hours), "CFS", "INST-VAL")
    return prj.hms


GW_DAYS = 30
# layer 2 passes its water through (docs/design/mf6-beside-hec.md, decision 2) [A]: inches, in/hr, hours, cfs.
# HEC-HMS 4.14's limits: percolation 19.68 in/hr, routing coefficient 10000 h. About 1 in of storage doesn't throttle
# layer 1's percolation (0.01 in takes 3% off it) and passes 99.997% through (hechms-bmi 0.4.0's findings on Tifton).
PASS_THROUGH = {"Initial Gw1 Storage Percent": "50", "Initial Gw2 Storage Percent": "0",
                "Groundwater 2 Storage Capacity": "1", "Groundwater 2 Maximum Percolation": "19.68",
                "Groundwater 2 Routing Coefficient": "10000", "GW-2 Initial Baseflow": "0"}
EXCHANGE_PAIR = """Source: Gw in
     Canvas X: 246000
     Canvas Y: 3507000
     Downstream: Station I
     Flow Method: GAGE_FLOW
     Flow Gage: Gw in gage
     End Flow Method:
End:

Diversion: Gw out
     Canvas X: 243000
     Canvas Y: 3509000
     Downstream: Dv
     Flow Diverter: Specified
     Flow Gage: Gw out gage
     End Flow Diverter:
End:

"""
EXCHANGE_GAGES = """
Gage: Gw in gage
     Gage: Gw in gage
     Gage Type: Flow
     Data Source Type: External DSS
     Filename: users.dss
     Pathname: /USERS/GW IN/FLOW//1HOUR/OBS/
End:

Gage: Gw out gage
     Gage: Gw out gage
     Gage Type: Flow
     Data Source Type: External DSS
     Filename: users.dss
     Pathname: /USERS/GW OUT/FLOW//1HOUR/OBS/
End:
"""


def tifton_gw(samples: Path, hms: Path, out: Path) -> Path:
    """``tifton_user`` over GW_DAYS with layer 2 a pass-through and the exchange's source and diversion."""
    from hechms_bmi.engine import Engine
    from hechms_bmi.project import Project, edit_file, hec_minutes

    tifton_user(samples, hms, out)
    prj = Project.find(out)
    prj.set_window(RUN, START, START + dt.timedelta(days=GW_DAYS))
    basin = prj.basin_file(RUN)
    text = basin.read_text()
    i = text.index("Basin Layer Properties:")
    basin.write_text(text[:i] + EXCHANGE_PAIR + text[i:])
    edit_file(basin, "Subbasin", "74006", {"Downstream": "Gw out", **PASS_THROUGH})
    prj.gage_file.write_text(prj.gage_file.read_text() + EXCHANGE_GAGES)
    hours = [hec_minutes(START - dt.timedelta(days=1)) + 60 * k for k in range(24 * (GW_DAYS + 3))]
    with Engine(hms, mounts=[out]) as eng:
        for path in ("/USERS/IN/FLOW//1HOUR/OBS/", "/USERS/DV/FLOW//1HOUR/OBS/", "/USERS/GW IN/FLOW//1HOUR/OBS/",
                     "/USERS/GW OUT/FLOW//1HOUR/OBS/"):
            eng.write(out / "users.dss", path, hours, [0.0] * len(hours), "CFS", "INST-VAL")
    return prj.hms


SNOW_START, SNOW_DAYS = dt.datetime(1998, 1, 5), 6

# temperature-index snow on the subbasin (basin model), two elevation bands; English units (F, in, ft)
SNOW = """     Begin Snow: Temperature Index
     Base Temperature: 32
     Snow vs Rain Temperature: 34
     Dry Melt Rain Rate Limit: 0.1
     Cold Content ATI Snow Rate Limit: 0.2
     Cold Content ATI Decay Factor: 0.5
     Melt Rate ATI Decay Factor: 0.98
     Liquid Water Holding Capacity: 4
     Ground Melt Method: Fixed Value
     Ground Melt Rate: 0.0
     Dry Melt Rate Method: Fixed Value
     Dry Melt Rate: 0.08
     Wet Melt Method: Fixed Value
     Rain Melt Rate: 0.12
     Lapse Rate: 0
     Elevation Band: Band 1
     Band Elevation: 300
     Percent of Subbasin: 60
     Snow Water Equivalent: 0
     Initial Cold Content: 0
     Liquid Water Content: 0
     Cold Content ATI: 32
     Melt Rate ATI: 0
     End Elevation Band:
     Elevation Band: Band 2
     Band Elevation: 500
     Percent of Subbasin: 40
     Snow Water Equivalent: 0.5
     Initial Cold Content: 0
     Liquid Water Content: 0
     Cold Content ATI: 32
     Melt Rate ATI: 0
     End Elevation Band:
     End Snow:

"""
THERMO = """
Gage: Thermo
     Gage: Thermo
     Gage Type: Temperature
     Reference Height Units: Feet
     Reference Height: 32808
     Data Source Type: External DSS
     Filename: basinledger_forcing.dss
     Pathname: /BASINLEDGER/THERMO/TEMPERATURE//1HOUR/FORCING/
End:
"""
AIR_TEMPERATURE = """
     Begin Air Temperature: Gage
     Lapse Rate Method: None
     End Lapse Rate Method:
     Temperature Gage Name: Thermo
     End Air Temperature:
"""


def tifton_snow(samples: Path, out: Path) -> Path:
    """Tifton with snow, a temperature gage and Hamon ET (hechms-bmi's snow sample's spellings), on a winter week."""
    from hechms_bmi.project import Project, edit_file

    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(samples / "tifton", out)
    prj = Project.find(out)
    (prj.folder / prj.run(RUN)["DSS File"]).unlink(missing_ok=True)
    prj.set_window(RUN, SNOW_START, SNOW_START + dt.timedelta(days=SNOW_DAYS))
    prj.gage_file.write_text(prj.gage_file.read_text() + THERMO)
    basin = prj.basin_file(RUN)
    basin.write_text(basin.read_text().replace("     Surface: Simple", SNOW + "     Surface: Simple", 1))
    edit_file(basin, "Subbasin", "74006", {"Latitude Degrees": "31.5", "Longitude Degrees": "-83.6"})  # for Hamon
    met = prj.met_file(RUN)
    m = met.read_text().replace("     Air Temperature Method: None", "     Air Temperature Method: Gage", 1)
    m = re.sub(r"(?m)^     Evapotranspiration Method: .*$", "     Evapotranspiration Method: Hamon", m, count=1)
    m = re.sub(r"Evapotranspiration Method Parameters: .*\n(?:.*\n)*?End:\n",
               "Evapotranspiration Method Parameters: Hamon\nHamon Coefficient: 0.0065\nEnd:\n\n"
               "Air Temperature Method Parameters: Gage\nEnd:\n", m, count=1)
    m = re.sub(r"     Begin Et: .*\n(?:.*\n)*?     End Et:\n",
               "     Begin ET: Hamon\n     Hamon Coefficient: 0.0065\n     End ET:\n" + AIR_TEMPERATURE, m, count=1)
    met.write_text(m)
    return prj.hms


PET = """
Gage: PET
     Gage: PET
     Gage Type: Evapotranspiration
     Reference Height Units: Feet
     Reference Height: 32808
     Data Source Type: External DSS
     Filename: et.dss
     Pathname: /NATIVE/PET/ET-POTENTIAL//1HOUR/OBS/
End:
"""


def tifton_et(samples: Path, hms: Path, out: Path) -> Path:
    """Tifton with ET from an ET gage (Specified ET) and a crop coefficient of 1.2, on Sep 3 to 6, 1998; its gage's
    series written here from weather/tifton_eto.csv, independently of the slot (each day's mm / 24 in each hour)."""
    import csv

    from hechms_bmi.engine import Engine
    from hechms_bmi.project import Project, edit_file, hec_minutes

    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(samples / "tifton", out)
    prj = Project.find(out)
    (prj.folder / prj.run(RUN)["DSS File"]).unlink(missing_ok=True)
    prj.set_window(RUN, START, START + dt.timedelta(days=DAYS))
    prj.gage_file.write_text(prj.gage_file.read_text() + PET)
    edit_file(prj.basin_file(RUN), "Subbasin", "74006", {"Crop Coefficient": "1.2"})
    met = prj.met_file(RUN)
    m = re.sub(r"(?m)^     Evapotranspiration Method: .*$", "     Evapotranspiration Method: Specified ET",
               met.read_text(), count=1)
    m = re.sub(r"Evapotranspiration Method Parameters: .*\n(?:.*\n)*?End:\n",
               "Evapotranspiration Method Parameters: Specified ET\nEnd:\n", m, count=1)
    m = re.sub(r"     Begin Et: .*\n(?:.*\n)*?     End Et:\n",
               "     Begin ET: Specified ET\n     ET Gage: PET\n     End ET:\n", m, count=1)
    met.write_text(m.replace("Set Missing Data to Default: Yes", "Set Missing Data to Default: No", 1))
    with open(Path(__file__).with_name("weather") / "tifton_eto.csv", newline="") as f:
        days = [(dt.date.fromisoformat(r["date"]), float(r["tifton"])) for r in csv.DictReader(f)]
    t0 = dt.datetime.combine(days[0][0], dt.time())
    times = [hec_minutes(t0 + dt.timedelta(hours=h)) for h in range(1, 24 * len(days) + 1)]
    with Engine(hms, mounts=[out]) as eng:
        eng.write(out / "et.dss", "/NATIVE/PET/ET-POTENTIAL//1HOUR/OBS/", times,
                  [v / 24 for _, v in days for _ in range(24)], "MM", "PER-CUM")
    return prj.hms


def ras_groundwater(models: Path, out: Path) -> Path:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(models / "groundwater", out)
    return next(out.glob("*.p01.tmp.hdf"))


def ras_bald_eagle_2d(models: Path, out: Path) -> Path:
    import h5py

    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(models / "baldeagle-2d-line", out, ignore=shutil.ignore_patterns("Precipitation"))
    plan = next(out.glob("*.p06.tmp.hdf"))
    with h5py.File(plan, "r+") as h:
        for a in h["Geometry/2D Flow Areas"]:
            g = h[f"Geometry/2D Flow Areas/{a}"]
            if isinstance(g, h5py.Group) and "Infiltration" in g:
                del g["Infiltration"]
    return plan


def main():
    home = Path.home()
    samples = Path(os.environ.get("HECHMS_SAMPLES", home / "repos/hechms-bmi/work/samples/samples"))
    models = Path(os.environ.get("HECRAS_BMI_MODELS", home / "repos/hecras-bmi/work/models"))
    hms = Path(os.environ.get("HECHMS_HOME", "/Applications/HEC-HMS-4.14.app"))
    root = cache_dir() / "hec"
    print(tifton_user(samples, hms, root / "tifton_user"))
    print(tifton_snow(samples, root / "tifton_snow"))
    print(tifton_et(samples, hms, root / "tifton_et"))
    print(tifton_gw(samples, hms, root / "tifton_gw"))
    print(ras_groundwater(models, root / "ras" / "groundwater"))
    print(ras_bald_eagle_2d(models, root / "ras" / "bald_eagle_2d"))


if __name__ == "__main__":
    main()

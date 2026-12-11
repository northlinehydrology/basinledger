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
- ``hec/ras/groundwater``: HEC-RAS's groundwater interflow example (Fall River and Butte Creek), preprocessed.
"""

from __future__ import annotations

import datetime as dt
import os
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


def ras_groundwater(models: Path, out: Path) -> Path:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(models / "groundwater", out)
    return next(out.glob("*.p01.tmp.hdf"))


def main():
    home = Path.home()
    samples = Path(os.environ.get("HECHMS_SAMPLES", home / "repos/hechms-bmi/work/samples/samples"))
    models = Path(os.environ.get("HECRAS_BMI_MODELS", home / "repos/hecras-bmi/work/models"))
    hms = Path(os.environ.get("HECHMS_HOME", "/Applications/HEC-HMS-4.14.app"))
    root = cache_dir() / "hec"
    print(tifton_user(samples, hms, root / "tifton_user"))
    print(ras_groundwater(models, root / "ras" / "groundwater"))


if __name__ == "__main__":
    main()

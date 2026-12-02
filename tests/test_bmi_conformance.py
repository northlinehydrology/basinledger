"""CSDMS's BMI conformance tests (bmi-tester, stages 1 to 3) on the BMI components Basin Ledger couples in Python.

Each component's own tests check its numbers; these check its interface, the contract Basin Ledger's drivers rely on
(names, units, grids, time, values in and out), before any coupled run. bmi-tester runs through pytest directly, as
its ``bmi-test`` command doesn't load its own fixtures under current pytest.

Covered: the synthetic water user, Water Ledger's ``CoolingWaterBmi``, and epaswmm-bmi's ``SwmmBmi`` (a nested site).
Not here: swatplus-bmi, which needs a SWAT+ build and is held to its own suite, and the NextGen replay, which needs a
finished NGIAB run. For ``SwmmBmi``, three tests are left out: bmi-tester 0.5.10 doesn't know BMI 2.0's ``points``
grid type, which SWMM's object grids are (``test_get_grid_type`` checks against a list without it, and
``test_grid_x`` and ``test_grid_y`` size their arrays only for unstructured and rectilinear grids).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import ROOT

bmi_tester = pytest.importorskip("bmi_tester")
TESTS = Path(bmi_tester.__file__).parent / "_tests"
POINTS = ("test_get_grid_type", "test_grid_x", "test_grid_y")

COMPONENTS = {
    "synthetic-user": ("basinledger.testing:SyntheticUser", ROOT / "examples" / "synthetic" / "user.toml",
                       "user.toml", (), None),
    "cooling-water": ("waterledger_models.datacenter.bmi:CoolingWaterBmi", None, "cooling.yaml", (),
                      "waterledger_models.datacenter.bmi"),
    "swmm-site": ("epaswmm_bmi:SwmmBmi", ROOT / "examples" / "synthetic" / "site" / "campus.inp", "campus.inp",
                  POINTS, "epaswmm_bmi"),
}


@pytest.mark.parametrize("which", list(COMPONENTS))
def test_conformance(which, tmp_path):
    cls, source, name, left_out, needs = COMPONENTS[which]
    if needs:
        pytest.importorskip(needs)
    if source is None:
        (tmp_path / name).write_text("design: towers\nit_capacity_mw: 100\n")
    else:
        shutil.copy(source, tmp_path / name)
    env = dict(os.environ, BMITEST_CLASS=cls, BMITEST_INPUT_FILE=name, BMI_VERSION_STRING="2.0")
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--confcutdir={TESTS}",
           f"--rootdir={TESTS}", *(str(TESTS / s) for s in ("stage_1", "stage_2", "stage_3"))]
    if left_out:
        cmd[4:4] = ["-k", " and ".join(f"not {t}" for t in left_out)]
    r = subprocess.run(cmd, cwd=tmp_path, env=env, capture_output=True, text=True)
    last = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr
    assert r.returncode == 0, f"{cls}: {last}\n{r.stdout[-3000:]}"
    assert " passed" in last and "failed" not in last and "error" not in last, last

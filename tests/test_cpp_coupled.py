"""examples/cpp, SWAT+, MODFLOW 6 and a water user coupled in one C++ program, against Basin Ledger on the same inputs:
the models' answers the same to the bit; a change of one part in 10^9 in the plant's pumping noticed; what is missing
named.

``BASINLEDGER_CPP_COUPLED`` names the program built (examples/cpp/README.md; .github/workflows/test.yml has the steps)."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DAYS = 365

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def program():
    path = os.environ.get("BASINLEDGER_CPP_COUPLED")
    if not path:
        pytest.skip("BASINLEDGER_CPP_COUPLED isn't set: the C++ coupled example isn't built")
    return Path(path).resolve()


@pytest.fixture(scope="module")
def check():
    spec = importlib.util.spec_from_file_location("cpp_example_check", ROOT / "examples" / "cpp" / "check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def runs(program, check, tmp_path_factory):
    folder = tmp_path_factory.mktemp("coupled")
    return folder, check.run(program, folder, DAYS)


def run_program(program, folder, results, **env):
    from swatplus_bmi.bmi import find_executable

    from basinledger.coupling.modflow6 import find_library
    env = os.environ | {"SWATPLUS_EXCHANGE": str(find_executable()), "LIBMF6": str(find_library())} | env
    return subprocess.run([program, folder, results], env=env, capture_output=True, text=True, timeout=600)


def test_the_same_answer_as_basin_ledger(runs, check):
    folder, found = runs
    assert {name: c for name, c in found.items() if not c["ok"]} == {}
    assert all(c["days"] == DAYS for c in found.values())
    # the year has what the coupling is for: a river that gains and loses, and a loss held to the channel's water
    ours = check.read(folder / "cpp" / "results.csv")
    exchange = ours["exchange:cha01:to_stream"]
    assert exchange.min() < 0 < exchange.max()
    assert (ours["exchange:cha01:stage_lowered_m"] > 0).any() and (ours["exchange:cha01:owed"] > 0).any()


def test_a_small_change_is_noticed(runs, program, check, tmp_path):
    folder, _ = runs
    shutil.copytree(folder / "cpp", tmp_path / "cpp")
    plant = tmp_path / "cpp" / "plant.txt"
    text = plant.read_text()
    assert "withdrawal = 0.0004 " in text
    plant.write_text(text.replace("withdrawal = 0.0004 ", "withdrawal = 0.0004000000004 "))
    r = run_program(program, tmp_path / "cpp", tmp_path / "results.csv")
    assert r.returncode == 0, r.stderr
    found = check.compare(tmp_path / "results.csv", folder / "basinledger" / "base" / "outputs")
    assert not found["user:plant:withdrawal"]["ok"] and not found["head:pw1"]["ok"]


def test_what_is_missing_is_named(runs, program, tmp_path):
    folder, _ = runs
    shutil.copytree(folder / "cpp", tmp_path / "cpp")
    (tmp_path / "cpp" / "modflow6" / "mfsim.nam").unlink()
    r = run_program(program, tmp_path / "cpp", tmp_path / "results.csv")
    assert r.returncode == 1 and "mfsim.nam" in r.stderr
    r = run_program(program, folder / "cpp", tmp_path / "none" / "results.csv")
    assert r.returncode == 1 and "can't write" in r.stderr
    r = run_program(program, folder / "cpp", tmp_path / "results.csv", LIBMF6=str(tmp_path / "libmf6.so"))
    assert r.returncode == 1 and "libmf6.so" in r.stderr

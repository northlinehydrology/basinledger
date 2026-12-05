"""Shared fixtures. Tests that need SWAT+ or libmf6 skip with a message saying how to get them."""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SYNTHETIC = ROOT / "examples" / "synthetic" / "basin.toml"
RUNS = ROOT / "tests" / "runs"


@pytest.fixture(scope="session")
def libmf6():
    from basinledger.coupling.modflow6 import find_library
    try:
        return find_library()
    except FileNotFoundError as e:
        pytest.skip(str(e))


@pytest.fixture(scope="session")
def swatplus(libmf6):
    from basinledger.config import swatplus_refdata
    from swatplus_bmi.bmi import find_executable
    try:
        find_executable()
    except FileNotFoundError:
        pytest.skip("SWAT+ with the exchange mode not built: uv run swatplus-bmi build --jobs 2")
    if not (swatplus_refdata() / "Osu_1hru").is_dir():
        pytest.skip(f"no SWAT+ refdata at {swatplus_refdata()}: uv run swatplus-bmi build, or set SWATPLUS_REFDATA")
    return swatplus_refdata()


def synthetic_config(**changes):
    """The synthetic example's config, with its run folder under tests/runs."""
    from basinledger import config as C
    cfg = C.load(SYNTHETIC)
    cfg.run_folder = RUNS
    for k, v in changes.items():
        setattr(cfg, k, v)
    return cfg


@pytest.fixture(scope="session")
def swatplus_022(swatplus, tmp_path_factory):
    """SWAT+ through a swatplus-bmi that sets the rest of a point source's record and reads each HRU's area
    (0.22.0); skipped, saying so, with an older one."""
    import shutil

    from basinledger.coupling.swatplus import add_point_sources
    from swatplus_bmi import SwatPlusBmi
    run = tmp_path_factory.mktemp("swatplus-catalog") / "Osu_1hru"
    shutil.copytree(swatplus / "Osu_1hru", run)
    add_point_sources(run, [("ps", "cha01")])   # a point source's variables are there only with one
    m = SwatPlusBmi()
    m.initialize(str(run))
    try:
        names = set(m.get_output_var_names()) | set(m.get_input_var_names())
    finally:
        m.finalize()
    if not {"point_source_water_sed__mass_flow_rate", "land_surface__area"} <= names:
        pytest.skip("needs swatplus-bmi 0.22.0 (a point source's sediment and the rest of its record, an HRU's area "
                    "now): a local build of its point-source-loads branch, until it is released")
    return swatplus

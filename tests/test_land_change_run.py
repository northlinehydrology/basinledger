"""Dated land change through SWAT+ itself (docs/design/dated-land-change.md): the synthetic example land_change.toml.

Osu_1hru's one HRU, upland and forest at the start, becomes grass on Feb 1, 2010 (day 31) and urban on Mar 15 (day
73), each set on its morning through swatplus-bmi's land use input, which runs SWAT+'s own ``lu_change``. The tests:
the run closes every pair on every day, the change days among them; the water on the HRU is the same before and after
each set; the area moves by land use and group exactly on the dates; a schedule with no rows reproduces the run without
[land_change] byte for byte; the calibrated curve number is carried into the new land use; a restart after a change is
the unbroken run.

They need a swatplus-bmi with ``land_surface__land-use_index`` (after 0.25.0) and its SWAT+ build; they skip without.
"""

from __future__ import annotations

import dataclasses
import filecmp
import importlib.util
import warnings
from pathlib import Path

import numpy as np
import pytest

from basinledger import config as C
from basinledger.coupling import landchange as LC
from basinledger.driver import Basin
from conftest import RUNS

EX = Path(__file__).resolve().parents[1] / "examples" / "synthetic"
_spec = importlib.util.spec_from_file_location("landchange_example", EX / "landchange.py")
X = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(X)

GRASS, URBAN = 31, 73           # the days of the changes, from 0 (2010-02-01, 2010-03-15)
DAYS = 90
SMX = "land_surface_water__runoff_curve_number_max_retention_depth"


@pytest.fixture(scope="module")
def land(swatplus, tmp_path_factory):
    from swatplus_bmi import SwatPlusBmi
    if not hasattr(SwatPlusBmi, "land_uses"):
        pytest.skip("needs a swatplus-bmi with the land use input (land_surface__land-use_index, after 0.25.0)")
    return X.write(tmp_path_factory.mktemp("landchange") / "Osu_1hru_landchange")


def load(project, **changes):
    cfg = C.load(EX / "land_change.toml")
    cfg.run_folder = RUNS
    cfg.swat_project = project
    for k, v in changes.items():
        setattr(cfg, k, v)
    return cfg


def run(cfg, name, days=DAYS, **kw):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days, **kw)
    try:
        b.run()
        return b.ledger.table(), b.series, b.folder
    finally:
        b.finalize()


def test_the_land_changes_on_its_dates_and_every_pair_closes(land):
    t, _, folder = run(load(land), "lc-run")
    area = 100000.0
    np.testing.assert_array_equal(t["land:area:frst_tems_lum"], [area] * GRASS + [0.0] * (DAYS - GRASS))
    np.testing.assert_array_equal(t["land:area:gras_lum"],
                                  [0.0] * GRASS + [area] * (URBAN - GRASS) + [0.0] * (DAYS - URBAN))
    np.testing.assert_array_equal(t["land:area:urbn_lum"], [0.0] * URBAN + [area] * (DAYS - URBAN))
    np.testing.assert_array_equal(t["land:area:group:developed"], t["land:area:urbn_lum"])
    changed = np.zeros(DAYS)
    changed[[GRASS, URBAN]] = area
    np.testing.assert_array_equal(t["land:changed:m2"], changed)
    for d in (GRASS, URBAN):
        before, after = t["land_change:hru0001:water_before"][d], t["land_change:hru0001:water_after"][d]
        assert before > 0 and before == after
    # Osu's plant.ini starts every community bare (bm_init 0, not growing), so no standing mass leaves in winter;
    # plant_init resets the surface residue to the new community's rsdin, 10,000 kg/ha
    assert t["land_change:hru0001:biomass_kg"][GRASS] == 0.0 and t["land_change:hru0001:biomass_kg"][URBAN] == 0.0
    assert np.isfinite(t["land_change:hru0001:residue_kg"][GRASS]) and t["land_change:hru0001:residue_kg"][GRASS] != 0.0
    record = (folder / "land_change.json").read_text()
    assert "gras_lum_c1" in record and "urbn_lum_c2" in record
    lines = [ln.split() for ln in (folder / "swatplus" / "lu_change_out.txt").read_text().splitlines()
             if "LU_CHANGE" in ln]
    assert [(int(r[1]), int(r[2]), int(r[3]), r[5], r[6]) for r in lines] == [
        (2010, 2, 1, "frst_tems_lum", "gras_lum_c1"), (2010, 3, 15, "gras_lum_c1", "urbn_lum_c2")]


SKIP = {"exchange.log", "exchange.err", "console.txt", "simulation.out", "lu_change_out.txt", "files_out.out"}


def test_no_change_dated_is_the_run_without_land_change(land, tmp_path):
    """A schedule with no rows: SWAT+'s outputs byte for byte and the series the same as the run without
    [land_change]; the land's books show nothing moving."""
    empty = tmp_path / "empty.csv"
    empty.write_text("hru,date,land_use\n")
    cfg = load(land)
    t, s, folder = run(dataclasses.replace(cfg, land_change=LC.Settings((empty,), cfg.land_change.groups)), "lc-empty")
    t0, s0, folder0 = run(dataclasses.replace(cfg, land_change=None), "lc-none")
    assert (t["land:changed:m2"] == 0).all() and (t["land:area:frst_tems_lum"] == 100000.0).all()
    for k in s0:
        assert np.array_equal(s[k], s0[k], equal_nan=True), k
    for k in t0:
        assert np.array_equal(t[k], t0[k], equal_nan=True), k
    a, b = folder / "swatplus", folder0 / "swatplus"
    names = sorted(p.name for p in b.iterdir() if p.is_file() and p.name not in SKIP)
    _, diff, missing = filecmp.cmpfiles(a, b, names, shallow=False)
    assert diff == [] and missing == []


def test_the_calibrated_curve_number_is_carried_into_the_new_land_use(land, tmp_path):
    """After the change to grass, the HRU's retention (S_max, from CN2) is what a project starting on grass gives with
    the same calibration.cal (+7.714% cn2 at start-up), and not what the table's uncalibrated row gives."""
    from swatplus_bmi import SwatPlusBmi
    cfg = load(land)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="lc-smx", days=DAYS)
    try:
        b.run(GRASS + 1)
        smx_clone = float(b.sw.get(SMX)[0])
    finally:
        b.finalize()
    grass = X.write(tmp_path / "grass", start="gras_lum")
    m = SwatPlusBmi()
    m.initialize(str(grass))
    smx_start = float(m.get_value(SMX, np.empty(1, np.float32))[0])
    m.finalize()
    assert smx_clone == smx_start
    plain = X.write(tmp_path / "plain")
    m = SwatPlusBmi()
    m.initialize(str(plain))
    m.update_until(GRASS)
    m.set_value(LC.LAND_USE, np.array([m.land_uses().index("gras_lum") + 1.0]))
    smx_lost = float(m.get_value(SMX, np.empty(1, np.float32))[0])
    m.finalize()
    assert smx_lost != smx_clone


def test_a_restart_after_a_change_is_the_unbroken_run(land):
    cfg = load(land)
    ta, sa, _ = run(cfg, "lc-unbroken")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        w = Basin(cfg, run="lc-warm", days=DAYS)
        w.run(50)
        w.save(RUNS / "lc-state")
        w.finalize()
        b = Basin(cfg, run="lc-restarted", days=DAYS, restart=RUNS / "lc-state")
    try:
        assert b.day == 50
        b.run()
        tb, sb = b.ledger.table(), b.series
    finally:
        b.finalize()
    assert set(ta) == set(tb)
    for k in ta:
        assert np.array_equal(ta[k], tb[k], equal_nan=True), k
    for k in sa:
        assert np.array_equal(sa[k], sb[k]), k


def test_a_warm_start_with_own_parameters_after_a_change_is_refused(land):
    cfg = load(land)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        w = Basin(cfg, run="lc-warm-own", days=DAYS)
        w.run(40)
        w.save(RUNS / "lc-state-own")
        w.finalize()
        with pytest.raises(ValueError, match="warm start"):
            Basin(cfg, run="lc-own", days=DAYS, restart=RUNS / "lc-state-own", restart_parameters="own")

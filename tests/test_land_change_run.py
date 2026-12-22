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
import datetime as dt
import json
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
    # Osu's plant.ini starts every community bare (bm_init 0, not growing), so no plants leave in winter or start;
    # plant_init resets the surface residue to the new community's rsdin (10,000 kg/ha, N 0.42 rsdin / 10) and the
    # soil layers' to 0
    k = "land_change:hru0001:"
    for d in (GRASS, URBAN):
        for m in ("plants_kg", "plants_n_kg", "plants_p_kg", "plants_started_kg"):
            assert t[k + m][d] == 0.0
        for m in ("soil_residue_kg", "soil_residue_n_kg", "soil_residue_p_kg"):
            assert t[k + m][d] >= 0.0
    # a month after a bare start no residue has reached the soil layers (swatplus-bmi's tests read it after four
    # years of rice)
    assert t[k + "soil_residue_kg"][GRASS] == 0.0
    # urbn_lum has no plant community: plant_init only sets the plant count to 0, so the surface residue stays
    for m in ("residue_kg", "residue_n_kg", "residue_p_kg"):
        assert t[k + m][URBAN] == 0.0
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


# ---------- a site's land: graded, then handed to SWMM on the site's from (the design's test 14) ----------
_hspec = importlib.util.spec_from_file_location("handover_for_land_change", EX / "handover.py")
H = importlib.util.module_from_spec(_hspec)
_hspec.loader.exec_module(H)
GRADED = 19                        # 2010-01-20: hru0001, forest, to grass before the east campus's from (day 31)
HANDED = (H.DATE - dt.date(2010, 1, 1)).days


def test_land_graded_then_handed_to_a_site_on_its_from(swatplus, tmp_path):
    """The handover example (campus_handover.toml), upland forest, with a schedule: hru0001 changes to grass on Jan 20,
    set through SWAT+'s lu_change, and its east campus land is handed over on the site's from (Feb 1) by the study's own
    hru_fr_update, which the site: row names. Every pair closes over 40 days: the land use's area, the water carried
    across the set, the HRU's drop held to the footprint and the water handed with it."""
    pytest.importorskip("epaswmm_bmi")
    from swatplus_bmi import SwatPlusBmi
    if not hasattr(SwatPlusBmi, "land_uses"):
        pytest.skip("needs a swatplus-bmi with the land use input (land_surface__land-use_index)")
    project = X.upland(H.write(tmp_path / "Osu_1hru_handover"))       # upland forest, as land_change.toml's
    sched = tmp_path / "changes.csv"
    sched.write_text(f"hru,date,land_use\nhru0001,{dt.date(2010, 1, 1) + dt.timedelta(GRADED)},gras_lum\n"
                     f"hru0001,{H.DATE},site:east\n")
    cfg = C.load(EX / "campus_handover.toml")
    cfg.run_folder = RUNS
    cfg.swat_project = project
    cfg.land_change = LC.Settings((sched,), None)
    t, _, folder = run(cfg, "lc-site", days=40)
    whole, kept = H.HRU_M2, H.HRU_M2 - H.LAND_M2
    gras = t["land:area:gras_lum"]
    assert np.all(gras[:GRADED] == 0.0)
    np.testing.assert_allclose(gras[GRADED:HANDED], whole, rtol=1e-6)
    np.testing.assert_allclose(gras[HANDED:], kept, rtol=1e-6)        # what stays SWAT+'s is grass
    np.testing.assert_array_equal(t["land:area"], gras + t["land:area:frst_tems_lum"])
    assert t["land:changed:m2"][GRADED] > 0 and t["land:changed:m2"][HANDED] == 0.0
    np.testing.assert_allclose(t["swat:hru:hru0001:area_handed"][HANDED], H.LAND_M2, rtol=1e-6)
    before, after = (t[f"land_change:hru0001:water_{k}"][GRADED] for k in ("before", "after"))
    assert before > 0 and before == after
    record = json.loads((folder / "land_change.json").read_text())
    assert record["site_rows"] == [{"hru": "hru0001", "date": H.DATE.isoformat(), "land_use": "site:east"}]


# ---------- the split alone, and the signs of a change over a year (the design's tests 1 and 7) ----------
YEAR = 365
WB = ("hru_wb:surq_gen", "hru_wb:perc", "hru_wb:et", "hru_wb:esoil", "hru_wb:pet", "hru_wb:latq", "hru_wb:sw_final",
      "hru_wb:lagsurf", "hru_ls:sedyld")


def _year(project, name, schedule=None):
    """365 days of the land change example on ``project``, each HRU's daily reads ({read: (days, HRUs)})."""
    cfg = load(project, land_change=LC.Settings((schedule,), None) if schedule else None)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=YEAR)
    out = {v: [] for v in WB}
    try:
        for _ in range(YEAR):
            b.step()
            for v in WB:
                out[v].append(b.sw.get(v).astype(np.float64))
        names = list(b.sw.names(WB[0]))
    finally:
        b.finalize()
    return {v: np.array(x) for v, x in out.items()}, names


@pytest.mark.slow
def test_the_split_alone_changes_only_what_rides_on_the_time_of_concentration(swatplus, tmp_path):
    """Osu_1hru's 10 ha HRU against three of 3, 2 and 5 ha with the same land (the design's H1-H3): per area, the
    water each holds and passes on is the one HRU's to the last place, and what SWAT+ works out from an HRU's area
    (its time of concentration: the surface lag and MUSLE's peak, so sediment) differs. The difference is reported:
    what a trajectory build's extra HRUs cost before any change."""
    one, _ = _year(X.write(tmp_path / "one"), "lc-split-one")
    three, names = _year(X.split(tmp_path / "three"), "lc-split-three")
    assert names == ["hru0001", "hru0002", "hru0003"]
    for v in ("hru_wb:perc", "hru_wb:et", "hru_wb:latq", "hru_wb:sw_final"):
        for k in range(3):
            np.testing.assert_array_equal(three[v][:, k], one[v][:, 0], err_msg=v)
    report = {v: {"one_10ha": float(one[v][:, 0].sum()),
                  **{f"{h}_{a:g}ha": float(three[v][:, k].sum()) for k, (h, a) in enumerate(zip(names, X.SPLIT_HA))}}
              for v in ("hru_wb:surq_gen", "hru_wb:lagsurf", "hru_ls:sedyld")}
    print("\nthe split alone, 2010:", json.dumps(report, indent=1))
    (RUNS / "land_change_split.json").write_text(json.dumps(report, indent=1))
    assert any(three["hru_ls:sedyld"][:, k].sum() != one["hru_ls:sedyld"][:, 0].sum() for k in range(3))


@pytest.mark.slow
def test_the_signs_of_forest_to_urban(swatplus, tmp_path):
    """The design's test 7, its signs predicted before the run: the example's forest built on (grass from Feb 1,
    urbn_lum from Mar 15) sends more of its water off as surface runoff, less down as percolation and less sediment
    off over the rest of 2010 than the forest kept; all three hold. ET was predicted down too, and it goes up: SWAT+
    62.0.1's soil evaporation follows the cover (plants and residue) and the soil's water, not an urban land use's
    impervious share, which enters only its curve number. So the bare urban land evaporates at PET (346 of 347 mm),
    more than the forest's soil evaporation under 10 t/ha of residue (323 mm; it doesn't grow: plant.ini starts it bare
    and not growing), and more than a growing forest's ET (157 mm with 50 t/ha and LAI 2 at the start)."""
    kept, _ = _year(X.write(tmp_path / "kept"), "lc-sign-kept")
    built, _ = _year(X.write(tmp_path / "built"), "lc-sign-built", EX / "land" / "changes.csv")
    after = slice(URBAN, YEAR)
    s = {v: (kept[v][after, 0].sum(), built[v][after, 0].sum()) for v in WB if v != "hru_wb:lagsurf"}
    print("\nforest kept, then built, Mar 15 to Dec 31 2010 (mm; sediment t/ha):",
          {k: (round(a, 3), round(b, 3)) for k, (a, b) in s.items()})
    for v in WB:
        np.testing.assert_array_equal(built[v][:GRASS], kept[v][:GRASS])        # the same until the first change
    assert s["hru_wb:surq_gen"][1] > s["hru_wb:surq_gen"][0]
    assert s["hru_wb:perc"][1] < s["hru_wb:perc"][0]
    assert s["hru_ls:sedyld"][1] < s["hru_ls:sedyld"][0]
    # ET: all soil evaporation on the urban land, at PET
    np.testing.assert_array_equal(built["hru_wb:esoil"][after, 0], built["hru_wb:et"][after, 0])
    assert s["hru_wb:et"][1] > 0.99 * s["hru_wb:pet"][1] and s["hru_wb:et"][1] > s["hru_wb:et"][0]

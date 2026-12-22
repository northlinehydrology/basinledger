"""A site's land handed from SWAT+ to SWMM on a date (docs/design.md, A dated handover of a site's land).

The study's SWAT+ takes the land out of its HRUs on the day with its own scenario table (``hru_fr_update``); Basin
Ledger holds each HRU's drop in area to the footprint on that day, books the water SWAT+ held on the land and what SWMM
starts with, and runs the site from that day. The example is campus_handover.toml: the east campus's 3.25 ha of
Osu_1hru's one HRU, SWAT+'s until Feb 1, 2010 (day 31) and SWMM's from then.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import shutil
import importlib.util
import sys
import warnings
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("epaswmm_bmi")

from basinledger import config as C  # noqa: E402
from basinledger.coupling import swatplus as S  # noqa: E402
from basinledger.coupling.swmm import site_config  # noqa: E402
from basinledger.driver import Basin  # noqa: E402
from conftest import RUNS  # noqa: E402

EX = Path(__file__).resolve().parents[1] / "examples" / "synthetic"
# loaded by its path, not by putting examples/synthetic on sys.path: that folder has its own model.py, which would
# shadow other examples' modules of the same name for the rest of the session (Plaster Creek's model.py)
_spec = importlib.util.spec_from_file_location("handover", EX / "handover.py")
H = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(H)

HANDOVER = (H.DATE - dt.date(2010, 1, 1)).days   # day 31, from 0


@pytest.fixture(scope="module")
def project(swatplus_022, tmp_path_factory):
    return H.write(tmp_path_factory.mktemp("handover") / "Osu_1hru_handover")


def load(project, **changes):
    cfg = C.load(EX / "campus_handover.toml")
    cfg.run_folder = RUNS
    cfg.swat_project = project
    for k, v in changes.items():
        setattr(cfg, k, v)
    return cfg


def basin(cfg, name, days, **kw):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Basin(cfg, run=name, days=days, **kw)


def run(cfg, name, days, **kw):
    b = basin(cfg, name, days, **kw)
    try:
        b.run()
    finally:
        b.finalize()
    return b


def reads(cfg, name, days, names):
    """SWAT+'s values after each day: {variable: (days, objects)}."""
    b = basin(cfg, name, days)
    out = {v: [] for v in names}
    try:
        for _ in range(days):
            b.step()
            for v in names:
                out[v].append(b.sw.get(v).astype(np.float64))
    finally:
        b.finalize()
    return {v: np.array(x) for v, x in out.items()}


# ---------- the config ----------
def test_from_read():
    base = {"name": "c", "inp": "c.inp", "outfalls": {"O": "outfall:x"}}
    resolve = lambda b, p: Path(p)  # noqa: E731
    assert site_config(Path("x.toml"), Path("."), base, resolve).start is None
    assert site_config(Path("x.toml"), Path("."), {**base, "from": "2027-04-01"}, resolve).start == dt.date(2027, 4, 1)
    assert site_config(Path("x.toml"), Path("."), {**base, "from": dt.date(2027, 4, 1)}, resolve).start == \
        dt.date(2027, 4, 1)
    for bad in ("April 2027", 2027, dt.datetime(2027, 4, 1, 6)):
        with pytest.raises(ValueError, match="from is the day its land is handed to SWMM, a date"):
            site_config(Path("x.toml"), Path("."), {**base, "from": bad}, resolve)


# ---------- the study's scenario table, checked at start-up ----------
def test_a_project_with_no_scenario_table_is_refused(swatplus, tmp_path):
    p = tmp_path / "Osu_1hru"
    shutil.copytree(swatplus / "Osu_1hru", p)
    assert S.handover_problems(p, {"hru0001": 32500.0}) == [
        "sites handed over on a date need the study's SWAT+ to take their land out of HRUs hru0001 on that day: a "
        "scenario decision table (file.cio's decision_table, scen_lu.dtl) with hru_fr_update, listed in scen_dtl.upd; "
        "the project has none"]


def test_the_table_must_lower_the_hrus_area(swatplus, tmp_path):
    p = H.write(tmp_path / "p", land_m2=0.0)          # an hru_fr_update that leaves the area as it was
    assert S.handover_problems(p, {"hru0001": 32500.0}) == [
        "no hru_fr_update in the project's scenario tables lowers hru0001's area (its basin fraction in ls_unit.ele): "
        "the study's SWAT+ must take the site's land out on the handover day"]
    assert S.handover_problems(H.write(tmp_path / "q"), {"hru0001": 32500.0}) == []


def _shares(p: Path, before: str, after: str):
    """The HRU's routing unit element as a share (frac below 1) before and after the handover."""
    for name, frac in (("rout_unit.ele", before), ("rout_unit_handover.ele", after)):
        lines = (p / name).read_text().splitlines()
        f = lines[2].split()
        f[4] = frac
        lines[2] = "  ".join(f)
        (p / name).write_text("\n".join(lines) + "\n")


def test_an_element_taking_a_share_must_fall_with_the_area(swatplus, tmp_path):
    """frac x unit area / HRU area doesn't fall with the HRU's area: left as it was, SWAT+ would route the land's
    water after SWMM has it."""
    p = H.write(tmp_path / "p")
    _shares(p, "0.5", "0.5")
    (msg,) = S.handover_problems(p, {"hru0001": 32500.0})
    assert "hru0001's element 1 takes a share of its output (frac 0.5), which doesn't fall with its area: with its " \
           "basin fraction 1 -> 0.675 it must be 0.3375, not 0.5" in msg
    _shares(p, "0.5", "0.3375")
    assert S.handover_problems(p, {"hru0001": 32500.0}) == []
    _shares(p, "1", "0.675")
    (msg,) = S.handover_problems(p, {"hru0001": 32500.0})
    assert "takes its whole output in rout_unit.ele (frac 1) and 0.675 after the handover; keep it whole" in msg


# ---------- refused at start-up ----------
def test_refused_at_start_up(project):
    cfg = load(project)
    cfg.sites[0] = dataclasses.replace(cfg.sites[0], start=dt.date(2010, 1, 1))
    with pytest.raises(ValueError, match=r"site east: from 2010-01-01 is on or before the run's first day 2010-01-01: "
                                         r"a site whose land is SWMM's from the start leaves from out"):
        run(cfg, "handover-refused", 2)
    cfg = load(project)
    cfg.sites[0] = dataclasses.replace(cfg.sites[0], inp=EX / "site" / "campus_east.inp")
    with pytest.raises(ValueError, match=r"site east: SWMM starts 2010-01-01 00:00:00; its land is handed over "
                                         r"2010-02-01 00:00:00 \(from\)"):
        run(cfg, "handover-refused", 2)
    with pytest.raises(ValueError, match=r"hand their land over on a date, and \[recharge\] source = \"hru\""):
        run(load(project, recharge_source="hru"), "handover-refused", 2)


def test_refused_without_swatplus_bmis_area(project, monkeypatch):
    has = S.Swat.has
    monkeypatch.setattr(S.Swat, "has", lambda self, v: False if v == S.LAND_AREA else has(self, v))
    with pytest.raises(ValueError, match=r"sites east hand their land over on a date: the driver holds SWAT\+'s "
                                         r"change of each HRU's area to it, read through land_surface__area "
                                         r"\(swatplus-bmi 0.22.0 or later\)"):
        run(load(project), "handover-refused", 2)


def test_a_handover_on_another_day_stops_the_run(swatplus_022, tmp_path):
    """SWAT+'s table a day late: on the site's day the HRU hasn't dropped, so the land would be both models'."""
    late = H.write(tmp_path / "late", date=H.DATE + dt.timedelta(days=1))
    with pytest.raises(AssertionError, match=rf"day {HANDOVER}: swat:hru:hru0001:area_handed=0.0 "
                                             r"site:east:handover:hru0001:m2=32500.0"):
        run(load(late), "handover-late", HANDOVER + 3)
    early = H.write(tmp_path / "early", date=H.DATE - dt.timedelta(days=1))
    with pytest.raises(AssertionError, match=rf"day {HANDOVER - 1}: swat:hru:hru0001:area_handed=32500"):
        run(load(early), "handover-early", HANDOVER + 3)


# ---------- the handover, on its day ----------
def test_the_handover_closes_on_its_day(project, tmp_path):
    """Before the day the land is SWAT+'s and the site doesn't run; on it SWAT+'s HRU drops by the footprint, the
    water it held on the land is booked and SWMM starts; after it the site runs, its sediment and nitrate into SWAT+.
    Every pair closes every day."""
    days = HANDOVER + 10
    t = run(load(project), "handover", days).ledger.table()
    k = "site:east:handover:"
    day = np.arange(days) == HANDOVER
    np.testing.assert_allclose(t["swat:hru:hru0001:area_handed"], np.where(day, 32500.0, 0.0), rtol=0, atol=0.02)
    np.testing.assert_array_equal(t[k + "hru0001:m2"][day], [32500.0])
    for term in ("swat_storage", "swmm_storage", "not_carried", "soil_water", "snow", "lag_surface", "lag_lateral",
                 "lag_saturation_excess", "wetland"):
        assert np.isnan(t[k + term][~day]).all() and np.isfinite(t[k + term][day]).all(), term
    terms = sum(t[k + x][day] for x in ("soil_water", "snow", "lag_surface", "lag_lateral",
                                        "lag_saturation_excess", "wetland"))
    np.testing.assert_allclose(t[k + "swat_storage"][day], terms, rtol=1e-12)
    np.testing.assert_allclose(t[k + "not_carried"][day], t[k + "swat_storage"][day] - t[k + "swmm_storage"][day],
                               rtol=1e-12)
    # sign, as predicted: the land held water in SWAT+, and the dry campus starts with less
    assert t[k + "soil_water"][day][0] > 100.0 and t[k + "not_carried"][day][0] > 0
    # the site: nothing before its day, its own balance and loads from it
    for a in ("site:east:precipitation", "site:east:outfall:OUT1", "site:east:swat_land:precipitation",
              "site:east:outfall:OUT1:TSS:kg"):
        assert np.isnan(t[a][:HANDOVER]).all() and np.isfinite(t[a][HANDOVER:]).all(), a
    np.testing.assert_allclose(t["point_source:east:sed:received:kg"][:HANDOVER], 0.0, atol=0)
    assert t["point_source:east:sed:received:kg"][HANDOVER:].sum() > 0


def test_swatplus_is_the_same_land_before_and_less_of_it_after(project, swatplus_022, tmp_path):
    """Against the same project with no site and no handover: SWAT+'s channel identical to the byte before the day;
    the HRU per area (percolation, soil water) identical every day, before and after, since the scenario table
    changes the area only (less of the same land); and the water booked at the handover is the HRU's own soil water
    on the land at the end of the day before."""
    plain = tmp_path / "plain"
    shutil.copytree(swatplus_022 / "Osu_1hru", plain)
    S.records_every_year(plain)
    days = HANDOVER + 5
    names = ("channel_exit_water_x-section__volume_flow_rate", "soil_water__percolation_volume_flux",
             "soil_water__depth", S.LAND_AREA)
    base = reads(load(plain, sites=[]), "handover-base", days, names)
    moved = reads(load(project), "handover-moved", days, names)
    np.testing.assert_array_equal(moved[names[0]][:HANDOVER], base[names[0]][:HANDOVER])
    assert not np.array_equal(moved[names[0]][HANDOVER:], base[names[0]][HANDOVER:])
    for v in names[1:3]:
        np.testing.assert_array_equal(moved[v], base[v], err_msg=v)
    # the area read after day 30 is already day 31's: SWAT+'s scenario tables run before the pause that ends the day
    # before (swatplus-bmi docs/design.md)
    np.testing.assert_array_equal(base[S.LAND_AREA][:, 0], 100000.0)
    np.testing.assert_allclose(moved[S.LAND_AREA][HANDOVER - 1:, 0], 67500.0, rtol=1e-7)
    np.testing.assert_array_equal(moved[S.LAND_AREA][:HANDOVER - 1, 0], 100000.0)
    t = run(load(project), "handover-water", HANDOVER + 1).ledger.table()
    np.testing.assert_allclose(t["site:east:handover:soil_water"][HANDOVER],
                               base["soil_water__depth"][HANDOVER - 1, 0] * 32500.0, rtol=1e-12)


# ---------- restarts ----------
@pytest.mark.parametrize("k", [HANDOVER - 6, HANDOVER, HANDOVER + 4])
def test_a_restart_across_the_handover_continues_to_the_byte(project, k):
    """Saved before the handover, on its day (the save's last day the day before) and after it: the restarted run's
    ledger and series are the unbroken run's to the byte (SWAT+'s areas from its state, the day before's from the
    save, the site replayed from its own first day)."""
    n = HANDOVER + 8
    a = run(load(project), f"handover-unbroken-{k}", n)
    w = basin(load(project), f"handover-warm-{k}", n)
    try:
        w.run(k)
        w.save(RUNS / f"handover-state-{k}")
    finally:
        w.finalize()
    b = run(load(project), f"handover-restarted-{k}", n, restart=RUNS / f"handover-state-{k}")
    ta, tb = a.ledger.table(), b.ledger.table()
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key
    for key in a.series:
        assert np.array_equal(np.asarray(a.series[key], float), np.asarray(b.series[key], float), equal_nan=True), key

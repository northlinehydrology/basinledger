"""Dated land change on Ames_sub1 (docs/design/dated-land-change.md, Test plan 7, 9, 13 and 15).

Ames_sub1 has 12 HRUs of crops with management schedules: 11 start as ``cosy_lum`` (corn and soybean, ``mgt_01``,
with an auto irrigation operation), hru0002 as ``mntill_corn_lum`` (``mgt_08``, corn planted on Apr 28). The runs go
through Basin Ledger's ``[land_change]`` beside the synthetic MODFLOW 6 model, each HRU recharging its own band of
rows (as tests/test_hru_recharge.py's), from 1975 into 1976.

- 15, schedules: a change on Jan 1 into a scheduled land use runs that year's operations (corn planted on the same
  day as hru0002's); a change on Jun 1 warns at start-up and skips that year's earlier operations (no corn in 1976);
  a change into a land use whose schedule has auto operations no HRU starts with is refused (item 30).
- 7, signs, predicted before the run: crops to urban (``urld_lum``) on Jan 1 send more of the HRU's water off as
  surface runoff and less up as evapotranspiration over the year; the other HRUs' outputs are the run's without the
  change. Ames_sub1 prints no percolation (its irrigated fields' ET takes it all), so percolation's sign is checked on
  Osu_1hru (test_land_change_run.py).
- 9, ``tconc`` kept: the HRU built on Jan 1 against the same project whose HRU is urban from the first day, 1976's
  surface runoff, its lag and sediment compared and reported (``lu_change`` keeps the HRU's time of concentration).
- 13, cost: about 1,000 changes in a year against none, the time per change reported.

They need a swatplus-bmi with the land use input and its mass reads; they skip without. Marked slow: each is a run of
one or two years.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import shutil
import time
import warnings

import numpy as np
import pytest

from basinledger.coupling import landchange as LC
from conftest import RUNS, synthetic_config

pytestmark = pytest.mark.slow

START = dt.date(1975, 1, 1)
JAN1 = dt.date(1976, 1, 1)
JUN1 = dt.date(1976, 6, 1)
YEAR2 = (dt.date(1977, 1, 1) - START).days      # through the end of 1976
BAND = 3                                         # rows of the grid per HRU
MASS = "land_vegetation__above-ground_mass-per-area_density"
READS = ("hru_wb:surq_gen", "hru_wb:et", "hru_wb:lagsurf", "hru_ls:sedyld", MASS)


def _need(swatplus):
    from swatplus_bmi import SwatPlusBmi
    if not hasattr(SwatPlusBmi, "land_uses"):
        pytest.skip("needs a swatplus-bmi with the land use input (land_surface__land-use_index)")
    return swatplus


@pytest.fixture(scope="module")
def ames(swatplus, tmp_path_factory):
    """Ames_sub1's files and the HRU map: each of its 12 HRUs on its own band of rows."""
    _need(swatplus)
    folder = tmp_path_factory.mktemp("ames-lc")
    proj = folder / "Ames_sub1"
    shutil.copytree(swatplus / "Ames_sub1", proj)
    names = [ln.split()[1] for ln in (proj / "hru.con").read_text().splitlines()[2:] if ln.split()]
    hmap = folder / "hru_cells.csv"
    with open(hmap, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["object", "layer", "row", "col", "area_m2"])
        for i, h in enumerate(names):
            for r in range(BAND * i, BAND * (i + 1)):
                for c in range(41):
                    w.writerow([h, 0, r, c, 2500.0])
    return proj, hmap, names


def _project(ames, folder, start_lu=None):
    """A copy of Ames_sub1, with HRUs started on other land uses ({hru: land use})."""
    proj, _, _ = ames
    out = folder / "Ames_sub1"
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(proj, out)
    if start_lu:
        p = out / "hru-data.hru"
        lines = p.read_text().splitlines()
        head = lines[1].split()
        for k, ln in enumerate(lines[2:], start=2):
            f = ln.split()
            if f and f[1] in start_lu:
                f[head.index("lu_mgt")] = start_lu[f[1]]
                lines[k] = "  ".join(f)
        p.write_text("\n".join(lines) + "\n")
    return out


def _schedule(folder, rows):
    path = folder / "changes.csv"
    path.write_text("hru,date,land_use\n" + "".join(f"{h},{d.isoformat()},{lu}\n" for h, d, lu in rows))
    return path


def _run(ames, folder, name, rows=(), days=YEAR2, start_lu=None, reads=READS):
    """Each day's reads per HRU ({read: (days, HRUs)}), the ledger's table and the time the days took."""
    from basinledger.driver import Basin
    proj = _project(ames, folder, start_lu)
    cfg = synthetic_config(swat_project=proj, recharge_source="hru", recharge_map=str(ames[1]), area_rtol=None)
    cfg.land_change = LC.Settings((_schedule(folder, rows),), None) if rows else None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, users=False, days=days)
    out = {v: [] for v in reads}
    try:
        t0 = time.perf_counter()
        for _ in range(days):
            b.step()
            for v in reads:
                out[v].append(b.sw.get(v).astype(np.float64))
        took = time.perf_counter() - t0
        table = b.ledger.table()
        names = list(b.sw.names(MASS))
        out_file = b.swat.run_dir / "lu_change_out.txt"
    finally:
        b.finalize()
    lu_out = out_file.read_text() if rows else ""          # SWAT+ flushes it at the end
    return {v: np.array(x) for v, x in out.items()}, table, names, took, lu_out


def _day(d: dt.date) -> int:
    return (d - START).days


# ---------- 15: schedules ----------
def test_item_30_is_refused_on_ames(ames, tmp_path):
    """cosy_lum2's schedule mgt_01A has an auto operation and no HRU starts with it: stock SWAT+ can't run it."""
    proj = _project(ames, tmp_path)
    with pytest.raises(ValueError, match="item 30"):
        LC.plan(proj, LC.Settings((_schedule(tmp_path, [("hru0003", JAN1, "cosy_lum2")]),), None))


def test_item_31_is_refused_on_ames(ames, tmp_path):
    """hru0002 starts on mgt_08, with no auto operations, so SWAT+ gives it no decision table counters; cosy_lum's
    mgt_01 has one, which the other HRUs start with."""
    proj = _project(ames, tmp_path)
    with pytest.raises(ValueError, match="item 35"):
        LC.plan(proj, LC.Settings((_schedule(tmp_path, [("hru0002", JAN1, "cosy_lum")]),), None))


def test_a_mid_year_change_into_a_schedule_warns(ames, tmp_path):
    proj = _project(ames, tmp_path)
    with pytest.warns(LC.LandChangeWarning, match="mgt_08"):
        LC.plan(proj, LC.Settings((_schedule(tmp_path, [("hru0005", JUN1, "mntill_corn_lum")]),), None))


def test_a_change_on_jan_1_starts_the_schedule_and_one_on_jun_1_skips_its_earlier_operations(ames, tmp_path):
    """mgt_08 is a four-year rotation of corn. A change starts the schedule at its first year: hru0003, changed on
    Jan 1 1976, plants on Apr 28 (the first year's date) while hru0002, in its second year, plants on May 3."""
    rows = [("hru0003", JAN1, "mntill_corn_lum"), ("hru0005", JUN1, "mntill_corn_lum")]
    r, t, names, _, lu_out = _run(ames, tmp_path, "lc-ames-sched", rows)
    m = r[MASS]
    i2, i3, i5 = (names.index(h) for h in ("hru0002", "hru0003", "hru0005"))
    year = slice(_day(JAN1), YEAR2)
    first = lambda col: _day(JAN1) + int(np.argmax(m[year, col] > 0))            # noqa: E731
    assert np.any(m[year, i2] > 0) and np.any(m[year, i3] > 0)
    # mass shows the day after planting: hru0003 on its first year's Apr 28, hru0002 on its second year's May 3
    assert first(i3) == _day(dt.date(1976, 4, 28)) + 1 and first(i2) == _day(dt.date(1976, 5, 3)) + 1
    # hru0005 changed after mgt_08's planting: no corn in 1976, while hru0002's grows
    july = slice(_day(dt.date(1976, 7, 1)), _day(dt.date(1976, 8, 1)))
    assert np.all(m[july, i5] == 0.0) and np.all(m[july, i2] > 0.0)
    assert lu_out.count("LU_CHANGE") == 2
    np.testing.assert_array_equal(t["land:changed:m2"][[_day(JAN1), _day(JUN1)]] > 0, [True, True])


# ---------- 7: signs ----------
def test_crops_to_urban_send_more_off_as_runoff_and_less_up_as_et(ames, tmp_path):
    rows = [("hru0004", JAN1, "urld_lum")]
    base, _, names, _, _ = _run(ames, tmp_path / "base", "lc-ames-base")
    built, _, _, _, _ = _run(ames, tmp_path / "built", "lc-ames-built", rows)
    i = names.index("hru0004")
    year = slice(_day(JAN1), YEAR2)
    before = slice(0, _day(JAN1))
    for v in READS:                     # the same until the change
        np.testing.assert_array_equal(built[v][before], base[v][before])
    q0, q1 = base["hru_wb:surq_gen"][year, i].sum(), built["hru_wb:surq_gen"][year, i].sum()
    e0, e1 = base["hru_wb:et"][year, i].sum(), built["hru_wb:et"][year, i].sum()
    print(f"\nhru0004 in 1976, crops then urld_lum: surface runoff {q0:.1f} -> {q1:.1f} mm, ET {e0:.1f} -> {e1:.1f} mm,"
          f" sediment {base['hru_ls:sedyld'][year, i].sum():.3f} -> {built['hru_ls:sedyld'][year, i].sum():.3f} t/ha")
    assert q1 > q0 and e1 < e0
    others = [k for k in range(len(names)) if k != i]
    for v in READS:                     # a set on one HRU changes only that HRU
        np.testing.assert_array_equal(built[v][:, others], base[v][:, others])


# ---------- 9: tconc kept ----------
def test_built_on_a_date_against_built_from_the_start(ames, tmp_path):
    """lu_change keeps the HRU's time of concentration (tconc, from its first land use's Manning's n and slope), so an
    HRU built on Jan 1 differs from one urban from the start by that and by its 1975 history: the difference in
    1976's surface runoff, its lag and sediment is reported, the figure decision 6 rests on."""
    changed, _, names, _, _ = _run(ames, tmp_path / "changed", "lc-ames-changed", [("hru0004", JAN1, "urld_lum")])
    start, _, _, _, _ = _run(ames, tmp_path / "start", "lc-ames-start", start_lu={"hru0004": "urld_lum"})
    i = names.index("hru0004")
    year = slice(_day(JAN1), YEAR2)
    report = {}
    for v in ("hru_wb:surq_gen", "hru_wb:lagsurf", "hru_ls:sedyld"):
        a, b = changed[v][year, i].sum(), start[v][year, i].sum()
        report[v] = {"changed_on_jan_1": a, "urban_from_the_start": b,
                     "difference_pct": 100 * (a - b) / b if b else None}
    print("\nhru0004, 1976:", json.dumps(report, indent=1))
    (RUNS / "land_change_tconc_ames.json").write_text(json.dumps(report, indent=1))
    assert all(np.isfinite(x["changed_on_jan_1"]) and np.isfinite(x["urban_from_the_start"]) for x in report.values())


# ---------- 13: cost ----------
def test_the_cost_of_a_thousand_changes(ames, tmp_path):
    """Every HRU alternates between its own land use and pasture (past_lum: a plant community with no schedule, so no
    HRU's decision table counters stand in the way, and not urban, so it can change back) every fourth day of 1975: 12 x 91 = 1,092 changes, against the same year with none."""
    days = 365
    _, _, names, none_s, _ = _run(ames, tmp_path / "none", "lc-ames-none", days=days, reads=())
    own = {h: ("mntill_corn_lum" if h == "hru0002" else "cosy_lum") for h in names}
    other = {h: "past_lum" for h in names}
    # every fourth day from Jan 5: the other land use, then back to its own, each row a change
    rows = [(h, START + dt.timedelta(days=d), other[h] if (d // 4) % 2 else own[h])
            for d in range(4, days, 4) for h in names]
    n = len(rows)
    _, t, _, many_s, lu_out = _run(ames, tmp_path / "many", "lc-ames-many", rows, days=days, reads=())
    assert lu_out.count("LU_CHANGE") == n
    per = (many_s - none_s) / n
    print(f"\n{n} changes in a year of Ames_sub1: {many_s:.1f} s against {none_s:.1f} s with none, "
          f"{1e3 * per:.2f} ms a change")
    (RUNS / "land_change_cost_ames.json").write_text(json.dumps(
        {"changes": n, "seconds_with": many_s, "seconds_without": none_s, "seconds_per_change": per}, indent=1))
    assert per < 0.05

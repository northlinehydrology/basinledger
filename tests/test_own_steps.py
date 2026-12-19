"""MODFLOW 6 at its own steps (docs/components-and-links.md, section 7, round D).

A monthly model under daily SWAT+: each day the recharge and the pumping are booked and held, and at the month's end
MODFLOW 6 takes the month's volumes as the month's mean rates and solves the month. The ledger's pairs close every
day with what's held as its own account; over a run that ends at a step's end, MODFLOW 6 received exactly what was
sent, the same water as the run cut into days. Heads differ, as they should: a month's step isn't 30 days' steps.
"""

from __future__ import annotations

import math
import warnings

import numpy as np
import pytest

from basinledger import config as C
from basinledger.coupling.timesteps import own_steps
from conftest import ROOT, RUNS

EX = ROOT / "examples" / "synthetic"


def tdis(tmp_path, rows, options=""):
    (tmp_path / "mfsim.nam").write_text("BEGIN timing\n  TDIS6  sim.tdis\nEND timing\n")
    body = "\n".join(f"  {p} {n} {m}" for p, n, m in rows)
    (tmp_path / "sim.tdis").write_text(f"BEGIN options\n  TIME_UNITS days\n{options}END options\n"
                                       f"BEGIN dimensions\n  NPER {len(rows)}\nEND dimensions\n"
                                       f"BEGIN perioddata\n{body}\nEND perioddata\n")
    return tmp_path


# ---------- the steps ----------
def test_periods_read(tmp_path):
    """Links exchange at the periods; inside one, MODFLOW 6's own steps, however many and however they grow."""
    ws = tdis(tmp_path, [(1.0, 1, 1.0), (31.0, 5, 1.2), (28.0, 1, 1.0), (30.0, 3, 1.0)])
    periods, notes = own_steps(ws)
    assert periods == [1, 31, 28, 30]
    assert "4 stress periods of 1 to 31 days over 90 days (10 time steps of its own)" in notes[0] and len(notes) == 1
    assert "Basin Ledger" not in (ws / "sim.tdis").read_text()       # whole days: TDIS untouched


def test_fractional_months_end_on_days(tmp_path):
    ws = tdis(tmp_path, [(30.4375, 1, 1.0)] * 4)
    steps, notes = own_steps(ws)
    assert steps == [30, 31, 30, 31] and sum(steps) == round(4 * 30.4375)
    assert "period ends moved" in notes[1]
    assert own_steps(ws)[0] == steps                                  # the rewritten file reads the same


@pytest.mark.parametrize("rows, options, match", [
    ([(0.25, 1, 1.0)], "", "too short to keep a whole day"),
    ([(30.0, 1, 1.0)], "  ATS6  FILEIN sim.ats\n", "adaptive time stepping"),
])
def test_steps_refused(tmp_path, rows, options, match):
    with pytest.raises(ValueError, match=match):
        own_steps(tdis(tmp_path, rows, options))


# ---------- the config ----------
BASE = """name = "x"
[run]
start = 2010-01-01
days = 30
[modflow6]
builder = "model:build"
steps = "own"
"""


@pytest.mark.parametrize("extra, match", [
    ("[[rules]]\nname = \"low\"\nkind = \"drawdown_limit\"\nuser = \"p\"\ncell = [0, 1, 1]\nhead_min = 1.0\n",
     "rules_on_step_heads = true"),
    ("rules_on_step_heads = 1\n", "must be true or false"),
])
def test_config_refusals(tmp_path, extra, match):
    p = tmp_path / "x.toml"
    p.write_text(BASE + extra)
    with pytest.raises(ValueError, match=match):
        C.load(p)


@pytest.mark.parametrize("old, new, match", [
    ('steps = "own"', 'step = "own"', r"\[modflow6\] unknown settings \['step'\]"),
    ("days = 30", "days = 30\nday = 31", r"\[run\] unknown settings \['day'\]"),
    ("days = 30", "days = 1.5", "whole number of days"),
    ("days = 30", "days = 0", "whole number of days"),
    ("days = 30", "days = true", "whole number of days"),
])
def test_misspelt_or_wrong_settings_refused(tmp_path, old, new, match):
    """A misspelt [run] or [modflow6] setting was ignored (step = "own" ran daily), and days = 1.5 cut to 1."""
    p = tmp_path / "x.toml"
    p.write_text(BASE.replace(old, new))
    with pytest.raises(ValueError, match=match):
        C.load(p)


def test_feedback_links_stay_daily(tmp_path):
    p = tmp_path / "x.toml"
    p.write_text(BASE + "[swatplus]\nproject = \"x\"\n[exchange]\npackage = \"riv\"\n")
    with pytest.raises(ValueError, match="exchange with MODFLOW 6 every day"):
        C.load(p)
    p.write_text(BASE.replace('steps = "own"\n', 'steps = "daily"\nrules_on_step_heads = true\n'))
    with pytest.raises(ValueError, match="is for steps"):
        C.load(p)


# ---------- monthly MODFLOW 6 under daily SWAT+ ----------
def run(name, days=90):
    from basinledger.driver import Basin
    cfg = C.load(EX / f"{name}.toml")
    cfg.run_folder = RUNS
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=f"own-{name}", days=days)
        try:
            b.run()
        finally:
            b.finalize()
    return b


def test_monthly_under_daily(swatplus):
    m = run("monthly")
    d = run("basin")
    tm, td = m.ledger.table(), d.ledger.table()
    assert m.mf6_steps == [31, 28, 31]
    # SWAT+ is the same each day: one-way links don't reach back into it
    np.testing.assert_array_equal(tm["recharge:sent"], td["recharge:sent"])
    # MODFLOW 6 solved on each month's last day, and took that month's water
    solved = np.nonzero(~np.isnan(tm["groundwater:storage_release"]))[0]
    assert solved.tolist() == [30, 58, 89]
    starts = [0, 31, 59, 90]
    for k, end in enumerate(solved):
        month = slice(starts[k], starts[k + 1])
        assert np.nansum(tm["recharge:received"][month]) == pytest.approx(np.sum(tm["recharge:sent"][month]),
                                                                           rel=1e-9, abs=1e-6)
        assert np.nansum(tm["route:well:pw1:delivered"][month]) == pytest.approx(
            np.sum(tm["route:well:pw1:requested"][month]), rel=1e-9)
    # over the run, the same water as the daily run, and nothing left held
    assert np.nansum(tm["recharge:received"]) == pytest.approx(np.nansum(td["recharge:received"]), rel=1e-9, abs=1e-6)
    assert np.nansum(tm["route:well:pw1:delivered"]) == pytest.approx(np.nansum(td["route:well:pw1:delivered"]),
                                                                       rel=1e-9)
    assert abs(np.nansum(tm["recharge:held_change"])) < 1e-6
    assert abs(np.nansum(tm["route:well:pw1:held_change"])) < 1e-6
    # held water grows through a month and is let go at its end
    held = np.cumsum(np.nan_to_num(tm["route:well:pw1:held_change"]))
    assert held[29] > 0 and held[30] == pytest.approx(0.0, abs=1e-6)
    # MODFLOW 6's budget closed on every step it solved
    assert np.all(np.abs(tm["groundwater:closure_share"][solved]) < 1e-6)
    # heads at the step's end, none between; and not the daily run's (a month isn't 30 one-day steps)
    h = np.array(m.series["head:pw1"])
    assert np.isnan(h).sum() == 87 and not any(math.isnan(x) for x in h[solved])


def test_monthly_save_refused(swatplus):
    from basinledger.driver import Basin
    cfg = C.load(EX / "monthly.toml")
    cfg.run_folder = RUNS
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="own-save", days=31)
    try:
        b.run()
        with pytest.raises(NotImplementedError, match="steps"):
            b.save(RUNS / "own-save-state")
    finally:
        b.finalize()


# ---------- a SWMM site over a monthly MODFLOW 6 ----------
def test_site_over_monthly_groundwater(libmf6):
    """The site's recharge is held each day and taken at each month's end; the site itself doesn't change."""
    pytest.importorskip("epaswmm_bmi")
    from basinledger.driver import Basin

    def go(name, **changes):
        cfg = C.load(EX / f"{name}.toml")
        cfg.run_folder = RUNS
        for k, v in changes.items():
            setattr(cfg, k, v)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            b = Basin(cfg, run=f"own-{name}-{len(changes)}")
            try:
                b.run()
            finally:
                b.finalize()
        return b

    daily = go("site_groundwater")
    monthly = go("site_groundwater", mf6_steps="own", mf6_builder_args={"recharge": False, "monthly": True})
    assert monthly.mf6_steps == [31, 28, 1]                  # 60 days: January, February, a day of March
    td, tm = daily.ledger.table(), monthly.ledger.table()
    own = [k for k in td if k.startswith("site:campus:") and ":recharge:" not in k]
    for k in own:
        np.testing.assert_array_equal(td[k], tm[k], err_msg=k)
    sent = tm["site:campus:recharge:sent"]
    np.testing.assert_array_equal(sent, td["site:campus:recharge:sent"])
    for month in (slice(0, 31), slice(31, 59), slice(59, 60)):
        assert np.nansum(tm["recharge:received"][month]) == pytest.approx(np.sum(sent[month]), rel=1e-9, abs=1e-6)
    assert np.nansum(tm["recharge:received"]) == pytest.approx(np.nansum(td["recharge:received"]), rel=1e-9)
    assert abs(np.nansum(tm["recharge:held_change"])) < 1e-6


@pytest.mark.parametrize("days, match", [
    (45, r"45 days end inside stress period 2 \(days 32-59\)"),
    (61, r"61 days end after its last stress period \(day 60\)"),
])
def test_a_run_ends_on_a_periods_end(libmf6, tmp_path, days, match):
    """Links exchange at period ends, so a run that ends inside a period (water left held) or past the model's last
    period is refused at start-up."""
    pytest.importorskip("epaswmm_bmi")
    import shutil
    from basinledger.driver import Basin
    cfg = C.load(EX / "site_groundwater.toml")
    cfg.run_folder = RUNS
    cfg.mf6_steps, cfg.mf6_builder_args = "own", {"recharge": False, "monthly": True}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="own-built-60")                  # the builder makes January, February and a day of March
        b.finalize()
    ws = tmp_path / "mf6"
    shutil.copytree(b.folder / "mf6", ws)
    cfg.mf6_builder, cfg.mf6_workspace, cfg.recharge_add = None, ws, False
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError, match=match):
            Basin(cfg, run=f"own-ends-{days}", days=days).finalize()


# ---------- a well over several cells at its own steps ----------
def test_a_well_over_several_cells_pumps_at_own_steps(libmf6):
    """A well over several cells (``cells``) holds each cell's request at MODFLOW 6's own steps and pumps it at the
    period's end, as a well at one cell does: before, its cells were never held, so it pumped nothing and its route
    booked nothing. Over a run that ends at a period's end it pumps what the daily run pumps, cell by cell."""
    import dataclasses
    from basinledger.driver import Basin

    def go(steps):
        cfg = C.load(EX / "groundwater.toml")
        cfg.run_folder = RUNS
        cfg.rules, cfg.outputs = [], {}
        cfg.mf6_steps = steps
        cfg.mf6_builder_args = {"monthly": steps == "own"}
        cfg.wells = [dataclasses.replace(cfg.wells[0], package="wel_spread", add=True, cell=None,
                                         cells=(((0, 20, 28), 0.75), ((0, 22, 28), 0.25)))]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            b = Basin(cfg, run=f"own-cells-{steps}", days=59)
            try:
                b.run()
                return b.ledger.table(), b.mf6.simvals("wel_spread")
            finally:
                b.finalize()

    daily, _ = go("daily")
    own, rates = go("own")
    r = "route:well:pw1:"
    asked = np.asarray(own[r + "requested"])
    np.testing.assert_array_equal(asked, daily[r + "requested"])
    assert np.nansum(own[r + "delivered"]) == pytest.approx(np.sum(asked), rel=1e-12)
    assert np.nansum(own[r + "delivered"]) == pytest.approx(np.sum(daily[r + "delivered"]), rel=1e-12)
    assert abs(np.nansum(own[r + "held_change"])) < 1e-9 * np.sum(asked)
    assert rates[0] == pytest.approx(3 * rates[1], rel=1e-12) and rates[0] < 0  # February's rates, by the weights

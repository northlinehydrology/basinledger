"""MODFLOW 6 alone on a record of a coupled run's daily inputs (``[modflow6_record]``, mf6_record.py).

- faithfulness: from a float64 record, MODFLOW 6 alone is the coupled run bit for bit, every day's heads, every
  package's budget and every observation, on the examples whose links set MODFLOW 6's inputs before the solve (one-way
  recharge and wells, SFR, UZF, the groundwater without a surface model, the soil drain and the riparian strip);
  where a within-day callback moves a boundary inside the solve (the exchange's stage limit), bit for bit up to the
  first day it does, and within the solver's closure after;
- from a float32 record (the default), to float32's rounding of the inputs; only what changes is kept;
- the budget closes every day, and on every weekly step;
- part of the days, and a replay from a chunk's first day, are the coupled run's days bit for bit; a start between
  chunks, and one past what the record carries (UZF's water), are refused;
- an edit to the workspace (the aquifer's conductivity) changes the heads; an edit that moves a recorded package's
  entries is refused; ``on_day`` changes a recorded input;
- weekly steps (a surrogate): every input's volume over a week is its days' (recharge, pumping and the riparian
  strip's ET demand by MODFLOW 6's own flows); the TDIS rewrite keeps the stress periods and renumbers their blocks;
- the config, the command line, and the refusals.
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path

import numpy as np
import pytest
from conftest import ROOT

from basinledger import mf6_record as R

EX = ROOT / "examples" / "synthetic"
DAYS = 60
OBS = """BEGIN options
END options

BEGIN continuous FILEOUT gwf.obs.head.csv
  pw1 HEAD 1 6 7
  corner HEAD 1 1 1
  middle HEAD 1 5 5
END continuous
"""


def add_obs(kind, ws):
    """Head observations in the run's model (OBS6), so the record keeps the coupled run's observations' file."""
    if kind != "modflow6":
        return
    ws = Path(ws)
    (ws / "gwf.obs").write_text(OBS)
    nam = ws / "gwf.nam"
    lines = nam.read_text().splitlines()
    i = next(i for i, ln in enumerate(lines) if ln.strip().upper().startswith("END PACKAGES"))
    lines.insert(i, "  OBS6  gwf.obs  obs")
    nam.write_text("\n".join(lines) + "\n")


def record(cfg, folder: Path, name: str, days: int = DAYS, precision: str = "float64", chunk_days: int = 365,
           obs: bool = True, restart: Path | None = None) -> dict:
    """The coupled run with ``[modflow6_record]``, its heads after each day kept."""
    from basinledger.driver import Basin
    cfg.run_folder = folder / "runs"
    cfg.mf6_record = folder / name
    cfg.mf6_record_precision = precision
    cfg.mf6_record_chunk_days = chunk_days
    heads = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days, prepare=add_obs if obs else None, restart=restart)
        try:
            while b.day < days:
                b.step()
                heads.append(b.mf6.head().copy())
        finally:
            b.finalize()
    return {"record": folder / name, "heads": np.array(heads), "folder": folder}


def example(name: str):
    from basinledger import config as C
    return C.load(EX / name)


def alone(rec: dict, tag: str = "alone", **kw) -> tuple[R.Mf6Run, np.ndarray]:
    """MODFLOW 6 alone, with the heads at the start of each day it ran kept (``on_day``)."""
    starts = []
    user = kw.pop("on_day", None)

    def on_day(m, d):
        starts.append(m.head().copy())
        if user is not None:
            user(m, d)
    run = R.run_alone(rec["record"], folder=rec["folder"] / tag, on_day=on_day, **kw)
    return run, np.array(starts)


def reference_budget(rec: dict) -> dict[str, np.ndarray]:
    return R.read_budget(rec["record"] / "budget.csv")


def assert_bit_for_bit(rec, run, starts, first=0):
    """The replay's days are the coupled run's: each day's starting heads, the end heads, the budget, the obs."""
    n = run.days
    ref = reference_budget(rec)
    for c, v in run.budget.items():
        np.testing.assert_array_equal(v, ref[c][first:first + n], err_msg=c)
    if first:
        np.testing.assert_array_equal(starts[0], rec["heads"][first - 1])
    np.testing.assert_array_equal(starts[1:], rec["heads"][first:first + n - 1])
    np.testing.assert_array_equal(run.heads["GWF"], rec["heads"][first + n - 1])
    ref_obs = R.read_obs(rec["record"] / "reference" / "gwf.obs.head.csv")
    for c, v in run.obs["gwf.obs.head.csv"].items():
        if c != "time":
            np.testing.assert_array_equal(v, ref_obs[c][first:first + n], err_msg=c)


# ---------- faithfulness ----------

EXACT = ["basin.toml", "sfr.toml", "uzf.toml", "groundwater.toml"]


@pytest.fixture(scope="module")
def exact(swatplus, tmp_path_factory):
    folder = tmp_path_factory.mktemp("mf6-record-exact")
    return {name: record(example(name), folder, name.removesuffix(".toml")) for name in EXACT}


@pytest.mark.parametrize("name", EXACT)
def test_a_float64_replay_is_the_coupled_run_bit_for_bit(exact, name):
    rec = exact[name]
    meta = json.loads((rec["record"] / "manifest.json").read_text())
    assert meta["complete"] and meta["days"] == DAYS and meta["moved_in_solve"] == []
    run, starts = alone(rec)
    assert run.days == DAYS and not run.weekly
    assert_bit_for_bit(rec, run, starts)
    assert all(v == 0.0 for v in R.compare(rec["record"], run).values())
    assert run.closure < 1e-6


CALLBACK = ["two_way.toml", "nitrate.toml"]


@pytest.fixture(scope="module")
def moved(swatplus, tmp_path_factory):
    folder = tmp_path_factory.mktemp("mf6-record-moved")
    out = {name: record(example(name), folder, name.removesuffix(".toml")) for name in CALLBACK}
    from test_riparian import (
        riparian_config,  # the soil drain and the riparian strip, on the soil link's column
    )
    out["riparian"] = record(riparian_config(folder / "cells"), folder, "riparian", obs=False)
    return out


@pytest.mark.parametrize("name", CALLBACK + ["riparian"])
def test_the_replay_is_exact_until_a_callback_moves_a_boundary_and_within_the_closure_after(moved, name):
    rec = moved[name]
    meta = json.loads((rec["record"] / "manifest.json").read_text())
    first = meta["moved_in_solve"][0] if meta["moved_in_solve"] else DAYS
    if name in CALLBACK:  # the exchange's stage limit moves the stages inside the solve on some days
        assert first < DAYS
    else:  # the soil drain and the strip are set before the solve: bit for bit throughout
        assert first == DAYS
    run, starts = alone(rec)
    ref = reference_budget(rec)
    for c, v in run.budget.items():
        np.testing.assert_array_equal(v[:first], ref[c][:first], err_msg=c)
        if c.endswith(("closure_share",)) or c in ("day", "days"):
            continue
        scale = np.maximum(ref["gwf/gross"], 1.0)
        assert np.max(np.abs(v - ref[c]) / scale) < 1e-6, c
    np.testing.assert_array_equal(starts[1:first], rec["heads"][: first - 1])
    assert np.max(np.abs(starts[1:] - rec["heads"][:-1])) < 1e-6
    assert np.max(np.abs(run.heads["GWF"] - rec["heads"][-1])) < 1e-6
    assert run.closure < 1e-6


def test_the_record_keeps_what_the_links_set_and_the_packages_inputs(moved):
    meta = json.loads((moved["riparian"]["record"] / "manifest.json").read_text())
    src = {v["address"]: v["source"] for v in meta["variables"]}
    for a in ("GWF/RIPARIAN/RATE", "GWF/RIPARIAN/SURFACE", "GWF/RIPARIAN/DEPTH"):
        assert src[a] == "package"
    assert src["GWF/SOIL/COND"] == "package" and src["GWF/SOIL/@STRUCTURE"] == "structure"
    two = json.loads((moved["two_way.toml"]["record"] / "manifest.json").read_text())
    assert {v["address"] for v in two["variables"]} >= {"GWF/RCH/RECHARGE", "GWF/RIV/STAGE", "GWF/WEL/Q"}
    assert two["start_state"] == ["GWF/X"] and two["reference_obs"] == ["gwf.obs.head.csv"]
    assert two["precision"] == "float64" and two["length_units"] == "meters" and two["time_units"] == "days"
    assert two["start_date"] and two["versions"]["basinledger"] and len(two["libmf6"]["sha256"]) == 64
    assert len(two["cannot_carry"]) == len(R.CANNOT_CARRY)


# ---------- precision and size ----------

def test_a_float32_record_replays_to_float32s_rounding_and_keeps_only_what_changes(exact, swatplus, tmp_path):
    rec = record(example("basin.toml"), tmp_path, "basin32", precision="float32")
    meta = json.loads((rec["record"] / "manifest.json").read_text())
    assert meta["precision"] == "float32"
    assert all(v["dtype"] == "float32" for v in meta["variables"] if v["source"] != "structure")
    run, starts = alone(rec)
    gross = np.maximum(reference_budget(rec)["gwf/gross"], 1.0)
    for c, v in run.budget.items():
        if c not in ("day", "days") and not c.endswith("closure_share"):
            assert np.max(np.abs(v - reference_budget(rec)[c]) / gross) < 1e-5, c
    assert np.max(np.abs(starts[1:] - rec["heads"][:-1])) < 1e-4
    size = lambda r: sum(f.stat().st_size for f in r.glob("inputs_*.npz"))
    assert size(rec["record"]) < size(exact["basin.toml"]["record"])
    with np.load(rec["record"] / "inputs_0000.npz") as z:
        index = {v["address"]: i for i, v in enumerate(meta["variables"])}
        kept = [k for k in z.files if k.startswith(f"{index['GWF/RIV/RBOT']}@")]
    assert kept == [f"{index['GWF/RIV/RBOT']}@0"]  # the river bottom never changes: kept once


# ---------- part of the days ----------

@pytest.fixture(scope="module")
def chunked(swatplus, tmp_path_factory):
    folder = tmp_path_factory.mktemp("mf6-record-chunked")
    return {"basin": record(example("basin.toml"), folder, "basin", chunk_days=20),
            "uzf": record(example("uzf.toml"), folder, "uzf", days=30, chunk_days=20, obs=False)}


def test_part_of_the_days_and_a_start_at_a_chunk_are_the_coupled_runs_days(chunked):
    rec = chunked["basin"]
    meta = json.loads((rec["record"] / "manifest.json").read_text())
    assert meta["snapshots"] == [0, 20, 40, 60] and len(meta["chunks"]) == 3
    run, starts = alone(rec, "first10", days=10)
    assert run.days == 10
    assert_bit_for_bit(rec, run, starts)
    run, starts = alone(rec, "from20", start=20, days=25)
    assert run.first_day == 20 and run.days == 25
    assert_bit_for_bit(rec, run, starts, first=20)
    run, _ = alone(rec, "to-end", start=40)
    assert run.days == 20 and R.compare(rec["record"], run)["heads_end:GWF"] == 0.0


def test_a_start_between_chunks_or_past_what_the_record_carries_is_refused(chunked):
    with pytest.raises(R.RecordRefused, match="kept the heads for: 0, 20, 40, 60; not day 10"):
        R.run_alone(chunked["basin"]["record"], start=10, folder=chunked["basin"]["folder"] / "x")
    with pytest.raises(R.RecordRefused, match="days 50 to 70 of a record of 60 days"):
        R.run_alone(chunked["basin"]["record"], start=50, days=20, folder=chunked["basin"]["folder"] / "x")
    with pytest.raises(R.RecordRefused, match="unsaturated zone's water"):
        R.run_alone(chunked["uzf"]["record"], start=20, folder=chunked["uzf"]["folder"] / "x")


def test_a_restarted_run_records_from_its_restart(swatplus, tmp_path):
    import datetime as dt

    from basinledger.driver import Basin
    cfg = example("basin.toml")
    cfg.run_folder = tmp_path / "runs"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="warm", days=40, prepare=add_obs)
        try:
            b.run(15)
            b.save(tmp_path / "state")
            start = b.start
        finally:
            b.finalize()
    rec = record(example("basin.toml"), tmp_path, "restarted", days=40, restart=tmp_path / "state")
    meta = json.loads((rec["record"] / "manifest.json").read_text())
    assert meta["days"] == 25 and meta["start_date"] == (start + dt.timedelta(days=15)).isoformat()
    run, starts = alone(rec)
    assert_bit_for_bit(rec, run, starts)


# ---------- changing the aquifer ----------

def k_doubled(ws):
    """The aquifer's conductivity doubled, in the workspace's NPF file."""
    import re
    npf = ws / "gwf.npf"
    text, n = re.subn(r"(\bk\s+CONSTANT\s+)(\S+)", lambda m: f"{m.group(1)}{2 * float(m.group(2))!r}",
                      npf.read_text())
    assert n == 1
    npf.write_text(text)


def test_an_edit_changes_the_aquifer_and_one_that_moves_a_recorded_package_is_refused(exact):
    rec = exact["basin.toml"]

    run, _ = alone(rec, "k", edit=k_doubled)
    assert np.max(np.abs(run.heads["GWF"] - rec["heads"][-1])) > 1e-3 and run.closure < 1e-6

    def well_moved(ws):  # a column over
        import re
        wel = ws / "gwf.wel"
        text, n = re.subn(r"(?m)^(\s+\d+\s+\d+\s+)(\d+)(\s)", lambda m: f"{m.group(1)}{int(m.group(2)) + 1}{m.group(3)}",
                          wel.read_text())
        assert n == 1
        wel.write_text(text)
    with pytest.raises(R.RecordRefused, match="GWF/WEL on day 0: 1 entries where the record has 1 at other cells"):
        alone(rec, "moved", edit=well_moved)


def test_on_day_changes_a_recorded_input(exact):
    rec = exact["basin.toml"]

    def no_pumping(m, d):
        m.set_entries("Q", "wel", np.zeros(m.nbound("wel")))
    run, _ = alone(rec, "no-pumping", on_day=no_pumping)
    assert np.all(run.budget["gwf/wel"] == 0.0) and np.any(reference_budget(rec)["gwf/wel"] != 0.0)
    assert np.all(run.heads["GWF"] >= rec["heads"][-1] - 1e-12) and run.closure < 1e-6


# ---------- weekly steps, a surrogate ----------

def test_the_weekly_rewrite_keeps_the_stress_periods(tmp_path):
    ws = tmp_path
    (ws / "mfsim.nam").write_text("BEGIN timing\n  TDIS6  sim.tdis\nEND timing\nBEGIN models\n  gwf6  gwf.nam  gwf\n"
                                  "END models\n")
    (ws / "sim.tdis").write_text("BEGIN options\n  TIME_UNITS days\nEND options\nBEGIN dimensions\n  NPER 3\n"
                                 "END dimensions\nBEGIN perioddata\n  10.0 10 1.0\n  14.0 14 1.0\n  3.0 3 1.0\n"
                                 "END perioddata\n")
    (ws / "gwf.nam").write_text("BEGIN packages\n  WEL6  gwf.wel  wel\nEND packages\n")
    (ws / "gwf.wel").write_text("BEGIN period 1\n 1 1 1 -1.0\nEND period 1\nBEGIN period 2\n 1 1 1 -2.0\n"
                                "END period 2\nBEGIN period 3\n 1 1 1 -3.0\nEND period 3\n")
    steps = R.weekly_steps(ws)
    assert steps == [(0, 7), (7, 3), (10, 7), (17, 7), (24, 3)]
    tdis = (ws / "sim.tdis").read_text()
    assert "NPER  4" in tdis and "7.0 1 1.0" in tdis and "3.0 1 1.0" in tdis and "14.0 2 1.0" in tdis
    wel = (ws / "gwf.wel").read_text()
    assert "BEGIN period 1\n" in wel and "BEGIN period 3\n" in wel and "BEGIN period 4\n" in wel
    assert "END period 3\n" in wel and "BEGIN period 2\n" not in wel


def test_weekly_steps_keep_every_inputs_volume(moved):
    for name in ("nitrate.toml", "riparian"):
        rec = R.Record(moved[name]["record"])
        days = rec.days
        daily: dict[str, np.ndarray] = {}
        for _, now in rec.days_of(0, days):
            for a, v in now.items():
                if np.issubdtype(v.dtype, np.floating):
                    daily[a] = daily.get(a, 0.0) + v.astype(np.float64)
        steps = [(0, 7)] * (days // 7) + ([(0, days % 7)] if days % 7 else [])
        steps = [(sum(n for _, n in steps[:i]), n) for i, (_, n) in enumerate(steps)]
        weekly: dict[str, np.ndarray] = {}
        for _, n, values in R.weeks(rec.days_of(0, days), steps, 0, days):
            for a, v in values.items():
                if np.issubdtype(v.dtype, np.floating):
                    weekly[a] = weekly.get(a, 0.0) + v * n
        assert set(weekly) == set(daily)
        for a, total in daily.items():
            np.testing.assert_allclose(weekly[a], total, rtol=1e-12, atol=1e-300, err_msg=f"{name} {a}")


def test_weekly_steps_keep_recharge_pumping_and_et_demand_and_close(moved):
    for name, flows in (("nitrate.toml", ("gwf/rch", "gwf/wel")), ("riparian", ())):
        rec = moved[name]
        daily, _ = alone(rec, "daily")
        week = R.run_alone(rec["record"], folder=rec["folder"] / "weekly", weekly=True)
        assert week.weekly and "surrogate" in week.label and week.days == DAYS
        assert set(week.budget["days"]) <= {7.0, 4.0} and week.budget["days"].sum() == DAYS
        assert week.closure < 1e-6 and daily.closure < 1e-6
        for c in flows:
            assert daily.budget[c].sum() != 0.0
            assert week.budget[c].sum() == pytest.approx(daily.budget[c].sum(), rel=1e-12), (name, c)
        # the strip's ET: its demand (RATE, per area) the days' over each week; its flow depends on the heads
        if name == "riparian":
            assert np.abs(week.budget["gwf/riparian"]).sum() > 0.0


# ---------- the config, the command line, refusals ----------

def test_the_config_takes_a_record(tmp_path):
    from basinledger import config as C
    text = (EX / "two_way.toml").read_text()
    p = tmp_path / "t.toml"
    p.write_text(text + '\n[modflow6_record]\nrecord = "rec"\nprecision = "float64"\nchunk_days = 30\n')
    cfg = C.load(p)
    assert cfg.mf6_record == tmp_path / "rec" and cfg.mf6_record_precision == "float64"
    assert cfg.mf6_record_chunk_days == 30
    for bad, why in (('record = "r"\nprecision = "half"', "precision"), ('precision = "float32"', "takes record"),
                     ('record = "r"\nchunk_days = 0', "chunk_days"), ('record = "r"\nevery = 2', "takes record")):
        p.write_text(text + f"\n[modflow6_record]\n{bad}\n")
        with pytest.raises(ValueError, match=why):
            C.load(p)
    p.write_text((EX / "monthly.toml").read_text().replace("../../runs", (tmp_path / "runs").as_posix())
                 + '\n[modflow6_record]\nrecord = "r"\n')
    with pytest.raises(ValueError, match=r"\[modflow6_record\] exchange with MODFLOW 6 every day"):
        C.load(p)


def test_a_recording_refuses_a_folder_that_isnt_a_record_and_a_replay_one_that_set_state(exact, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "notes.txt").write_text("mine")
    with pytest.raises(R.RecordRefused, match="not a record"):
        R.Recorder(None, other)  # refused before MODFLOW 6 is touched
    with pytest.raises(R.RecordRefused, match="no MODFLOW 6 record here"):
        R.Record(other)
    import shutil
    copy = tmp_path / "copy"
    shutil.copytree(exact["basin.toml"]["record"], copy)
    meta = json.loads((copy / "manifest.json").read_text())
    meta["state_written_in_run"] = {"GWF/UZF/WATAB": 3}
    (copy / "manifest.json").write_text(json.dumps(meta))
    with pytest.raises(R.RecordRefused, match="set MODFLOW 6's state during its days"):
        R.Record(copy)


def test_the_command_line_runs_modflow_6_alone_and_checks_it(exact, tmp_path, capsys):
    from basinledger.__main__ import main
    rec = exact["basin.toml"]["record"]
    assert main(["mf6-alone", str(rec), "--check", "--out", str(tmp_path / "a")]) == 0
    out = capsys.readouterr().out
    assert "largest difference 0" in out and "not carried:" in out
    assert (tmp_path / "a" / "budget.csv").exists()
    edit = tmp_path / "edit.py"
    edit.write_text("import re\n\n\ndef k(ws):\n    p = ws / 'gwf.npf'\n"
                    "    p.write_text(re.sub(r'(k\\s+CONSTANT\\s+)(\\S+)', r'\\g<1>40.0', p.read_text()))\n")
    assert main(["mf6-alone", str(rec), "--check", "--days", "20", "--edit", f"{edit}:k",
                 "--out", str(tmp_path / "b")]) == 1
    assert main(["mf6-alone", str(rec), "--weekly", "--out", str(tmp_path / "c")]) == 0
    assert "surrogate" in capsys.readouterr().out

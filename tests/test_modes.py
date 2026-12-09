"""Modes in a run's identity (design 0028, B11): each user's mode (replay, constrained or free, its component's
``get_mode``) is kept with the run, in summary.json, and a case set against a baseline that runs a user it shares
in another mode is refused, so a difference is never a change of mode."""

from __future__ import annotations

import dataclasses
import json
import warnings

import pytest
from conftest import ROOT, RUNS

from basinledger import config as C
from basinledger.attribution import BASELINE, modes_differ

EX = ROOT / "examples" / "synthetic"


def _run(tmp_path, name, mode):
    from basinledger.driver import Basin
    (tmp_path / f"{name}.toml").write_text((EX / "user.toml").read_text() + f'mode = "{mode}"\n')
    cfg = C.load(EX / "users_alone.toml")
    cfg.run_folder = RUNS
    cfg.users = [dataclasses.replace(cfg.users[0], config=tmp_path / f"{name}.toml")]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=3)
    try:
        b.run()
        out = b.write_outputs()
    finally:
        b.finalize()
    return json.loads((out / "summary.json").read_text())


def test_the_modes_kept_with_the_run(tmp_path):
    assert _run(tmp_path, "modes-free", "free")["modes"] == {"plant": "free"}
    assert _run(tmp_path, "modes-replay", "replay")["modes"] == {"plant": "replay"}


def test_a_case_in_another_mode_is_refused():
    def case(modes):
        return {"summary": {"modes": modes}}
    modes_differ({BASELINE: case({"plant": "free"}), "drought": case({"plant": "free", "new": "free"})})
    modes_differ({BASELINE: case({"plant": "free"}), "old": {"summary": {}}})  # a run from before modes were kept
    modes_differ({BASELINE: case({"plant": "free"}), "replayed": case({"plant": None})})  # no mode given
    with pytest.raises(ValueError, match="case drought: user plant runs 'constrained', the baseline 'free'"):
        modes_differ({BASELINE: case({"plant": "free"}), "drought": case({"plant": "constrained"})})

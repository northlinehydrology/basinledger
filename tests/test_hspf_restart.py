"""Saving and restarting a run with HSPF (docs/design/hspf-slot.md, choice 9; coupling/hspf.py).

Needs hspf-bmi's HSPF build, as tests/test_hspf.py does, and MODFLOW 6 for the coupled run; without the build it
skips. What it holds: three days unbroken against one day, saved, and two more from the saved state give the same
ledger, series and summary, byte for byte, for HSPF alone and over MODFLOW 6; and HSPF's own files in the restarted
run are the unbroken run's, byte for byte (hspf-bmi's load repeats the saved run word for word).
"""

from __future__ import annotations

import filecmp
import json
import warnings
from pathlib import Path

import pytest

from basinledger import config as C
from conftest import ROOT, RUNS
from test_hspf_mf6 import staged  # noqa: F401  (the fixture: TEST10 and TEST10GW staged)

EX = ROOT / "examples" / "hspf"


def _run(staged, toml: str, uci: str, name: str, days: int, save: Path | None = None,  # noqa: F811
         restart: Path | None = None):
    from basinledger.driver import Basin
    cfg = C.load(EX / toml)
    cfg.hspf["uci"] = staged / uci
    cfg.run_folder, cfg.days = RUNS, days
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, restart=restart)
    try:
        b.run()
        b.write_outputs()
        if save is not None:
            b.save(save)
    finally:
        b.finalize()
    return b


def _same_outputs(a, b):
    files = sorted(p.name for p in (a.folder / "outputs").glob("*"))
    assert {"ledger.csv", "series.csv", "summary.json"} <= set(files)
    for f in files:
        x, y = a.folder / "outputs" / f, b.folder / "outputs" / f
        if f == "summary.json":
            assert json.loads(x.read_text()) == json.loads(y.read_text())
        else:
            assert filecmp.cmp(x, y, shallow=False), f


@pytest.mark.slow
@pytest.mark.parametrize("toml, uci", [("hspf_alone.toml", "TEST10.UCI"), ("hspf_mf6.toml", "TEST10GW.UCI")])
def test_restart_is_the_unbroken_run(staged, toml, uci):  # noqa: F811
    tag = toml.removesuffix(".toml").replace("_", "-")
    a = _run(staged, toml, uci, f"restart-{tag}-unbroken", 3)
    _run(staged, toml, uci, f"restart-{tag}-first", 1, save=RUNS / f"restart-{tag}-state")
    b = _run(staged, toml, uci, f"restart-{tag}-restarted", 3, restart=RUNS / f"restart-{tag}-state")
    _same_outputs(a, b)
    run_a, run_b = a.folder / "hspf" / "run", b.folder / "hspf" / "run"
    written = sorted(p.name for p in run_a.iterdir() if p.suffix.lower() in (".out", ".ech", ".p94", ".p95", ".d66"))
    assert written
    for f in written:   # HSPF's own files: finalize lets it run on to END in both
        assert filecmp.cmp(run_a / f, run_b / f, shallow=False), f


def test_restart_needs_the_same_slots(staged, tmp_path):  # noqa: F811
    """A state saved without the slot doesn't restart a run with it."""
    _run(staged, "hspf_alone.toml", "TEST10.UCI", "restart-slots-first", 1, save=tmp_path / "state")
    meta = json.loads((tmp_path / "state" / "basin.json").read_text())
    assert meta.pop("hspf") is True
    (tmp_path / "state" / "basin.json").write_text(json.dumps(meta))
    with pytest.raises(Exception, match=r"was run without \[hspf\] and this run has it"):
        _run(staged, "hspf_alone.toml", "TEST10.UCI", "restart-slots-other", 2, restart=tmp_path / "state")

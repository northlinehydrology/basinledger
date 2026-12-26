"""What Basin Ledger deletes: only folders it made (folders.py).

A run's folder, a saved state's and MODFLOW 6's alone are made anew each time, so one named by mistake must be refused
before anything in it is touched. Every case is in its own temporary folder."""

from __future__ import annotations

import shutil

import numpy as np
import pytest

from basinledger import config as C
from basinledger import folders as F
from basinledger.driver import Basin
from conftest import ROOT


def surface(folder):
    cfg = C.load(ROOT / "examples" / "synthetic" / "surface.toml")
    cfg.run_folder = folder
    return cfg


def files(folder):
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.fixture
def mine(tmp_path):
    (tmp_path / "study" / "base").mkdir(parents=True)
    (tmp_path / "study" / "base" / "notes.txt").write_text("mine")
    return tmp_path / "study"


# ---------- the rule ----------

@pytest.mark.parametrize("kind", [F.RUN, F.STATE, F.MF6])
def test_a_folder_it_didnt_make_is_refused(mine, kind):
    with pytest.raises(FileExistsError, match="Basin Ledger didn't make it"):
        F.fresh(mine / "base", kind)
    assert (mine / "base" / "notes.txt").read_text() == "mine"


def test_a_new_an_empty_and_its_own_folder_are_made_anew(tmp_path):
    for _ in range(2):
        F.fresh(tmp_path / "a" / "b", F.RUN)
        assert [p.name for p in (tmp_path / "a" / "b").iterdir()] == [F.RUN]
        (tmp_path / "a" / "b" / "left over").touch()
    (tmp_path / "empty").mkdir()
    F.fresh(tmp_path / "empty", F.STATE)


def test_a_run_folder_isnt_taken_for_a_state_or_a_state_for_a_run(tmp_path):
    F.fresh(tmp_path / "run", F.RUN)
    F.fresh(tmp_path / "state", F.STATE)
    with pytest.raises(FileExistsError):
        F.fresh(tmp_path / "run", F.STATE)
    with pytest.raises(FileExistsError):
        F.fresh(tmp_path / "state", F.RUN)


@pytest.mark.parametrize("kind, left", [
    (F.RUN, ["swatplus/exchange.err"]), (F.RUN, ["outputs/summary.json"]), (F.RUN, ["mf6/mfsim.nam", "mf6/mfsim.lst"]),
    (F.STATE, ["basin.json"]), (F.STATE, ["surface/state.bin"])])
def test_folders_of_earlier_releases_are_known(tmp_path, kind, left):
    for f in left:
        (tmp_path / "old" / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "old" / f).touch()
    F.fresh(tmp_path / "old", kind)
    assert files(tmp_path / "old").keys() == {F.Path(kind)}


def test_a_folder_that_holds_an_input_is_refused(tmp_path):
    F.fresh(tmp_path / "run", F.RUN)
    (tmp_path / "run" / "state").mkdir()
    with pytest.raises(ValueError, match="holds the saved state"):
        F.fresh(tmp_path / "run", F.RUN, {"the saved state": tmp_path / "run" / "state", "a file not given": None})
    assert (tmp_path / "run" / "state").exists()


# ---------- where it is used ----------

def test_a_capture_maps_scratch_folder_is_kept(mine, monkeypatch):
    """Only the runs made in it are removed."""
    from basinledger import capture_map as M
    (mine / "model").mkdir()
    (mine / "model" / "mfsim.nam").touch()
    monkeypatch.setattr(M, "_packages", lambda *a: (None, F.Path("gwf.nam")))
    monkeypatch.setattr(M, "_add_well", lambda *a: None)

    class Pool:
        def __init__(self, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def map(self, f, jobs): return [{} for _ in jobs]

    monkeypatch.setattr("concurrent.futures.ProcessPoolExecutor", Pool)
    before = files(mine)
    M.capture_map(mine / "model", [(0, 0, 0)], rate=1.0, scratch=mine)
    assert files(mine) == before and not (mine / "run00000").exists()


def test_a_restarts_copy_replaces_no_other_simulation(mine):
    from basinledger.coupling.modflow6 import remaining_simulation
    (mine / "sim").mkdir()
    with pytest.raises(FileExistsError, match="Basin Ledger didn't make it"):
        remaining_simulation(mine / "sim", mine / "base", 5)
    with pytest.raises(ValueError, match="the simulation it copies"):
        remaining_simulation(mine / "sim", mine, 5)
    assert (mine / "base" / "notes.txt").exists() and (mine / "sim").exists()


def test_a_run_folder_with_other_files_is_refused(mine, swatplus):
    with pytest.raises(FileExistsError, match="Basin Ledger didn't make it"):
        Basin(surface(mine), run="base", days=5)
    assert files(mine) == {F.Path("base/notes.txt"): b"mine"}


def test_a_run_folder_that_holds_the_project_is_refused(tmp_path, swatplus):
    cfg = surface(tmp_path)
    shutil.copytree(cfg.swat_project, tmp_path / "base" / "TxtInOut")
    cfg.swat_project = tmp_path / "base" / "TxtInOut"
    before = files(tmp_path)
    with pytest.raises(ValueError, match="holds the SWAT. project"):
        Basin(cfg, run="base", days=5)
    assert files(tmp_path) == before


def test_saves_and_restarts(mine, swatplus):
    runs = mine.parent / "runs"
    b = Basin(surface(runs), run="base", days=6)
    try:
        b.run(3)
        for folder in (mine / "base", b.folder):         # the user's folder, and the run's own while it runs
            with pytest.raises(FileExistsError, match="Basin Ledger didn't make it|run's folder"):
                b.save(folder)
        assert (mine / "base" / "notes.txt").exists()
        b.save(b.folder / "state")
        b.save(b.folder / "state")                       # its own: replaced
        b.run()
        ledger = b.ledger.table()
    finally:
        b.finalize()
    state = files(runs / "base" / "state")
    with pytest.raises(ValueError, match="holds the saved state"):
        Basin(surface(runs), run="base", days=6, restart=runs / "base" / "state")
    assert files(runs / "base" / "state") == state
    r = Basin(surface(runs), run="again", days=6, restart=runs / "base" / "state")   # another run's name
    try:
        r.run()
        assert all(np.array_equal(v, ledger[k], equal_nan=True) for k, v in r.ledger.table().items())
    finally:
        r.finalize()
    Basin(surface(runs), run="base", days=2).finalize()  # a run's own folder is still replaced

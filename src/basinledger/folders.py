"""Folders Basin Ledger makes anew: a run's, a saved state's, MODFLOW 6's own.

Each is removed before it is written again, so only a folder Basin Ledger made is: it carries a marker file named for
what it holds (``RUN``, ``STATE``, ``MF6``), written first, so a run that failed or was stopped can be started again.
Folders of releases before the marker are known by what those releases left in them (``BEFORE``). Any other folder with
something in it is refused, and so is one that holds a file the run reads, with nothing in either touched."""

from __future__ import annotations

import shutil
from pathlib import Path

RUN, STATE, MF6 = ".basinledger-run", ".basinledger-state", ".basinledger-mf6"

# what a folder made before the marker holds: every file of one of these
BEFORE = {
    RUN: (("swatplus/exchange.err",), ("outputs/summary.json",), ("mf6/mfsim.nam", "mf6/mfsim.lst")),
    STATE: (("basin.json",), ("surface/state.bin",)),
}


def fresh(folder: str | Path, kind: str, reads: dict[str, str | Path | None] | None = None) -> Path:
    """``folder``, empty but for its marker ``kind``. ``reads``: what the run reads, by name (None: not given); a
    folder that is or holds one of them is refused."""
    folder = Path(folder)
    here = folder.resolve()
    for name, p in (reads or {}).items():
        if p is not None and Path(p).resolve().is_relative_to(here):
            raise ValueError(f"{folder} is made anew, and it is or holds {name} ({p}): keep that somewhere else, or "
                             "give the run another name or folder")
    if folder.exists():
        if not folder.is_dir() or (any(folder.iterdir()) and not _ours(folder, kind)):
            raise FileExistsError(f"{folder} exists and Basin Ledger didn't make it as this kind of folder, so it isn't "
                                  "replaced: give another folder, or remove it yourself")
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    (folder / kind).write_text("made by Basin Ledger, which removes this folder and makes it anew\n")
    return folder


def _ours(folder: Path, kind: str) -> bool:
    return (folder / kind).exists() or any(all((folder / f).exists() for f in left) for left in BEFORE.get(kind, ()))


def run_reads(cfg, **more) -> dict[str, str | Path | None]:
    """The files and folders a run of ``cfg`` reads, for ``fresh``; ``more``: others, by name."""
    return {"the config": cfg.path, "the SWAT+ project": cfg.swat_project, "MODFLOW 6's workspace": cfg.mf6_workspace,
            "the NextGen run": cfg.nextgen_run, "the calibration's parameters": cfg.calibration_parameters,
            "the calibration's record": cfg.calibration_record, "the calibration's zones": cfg.calibration_zones,
            **{"the " + k.replace("_", " "): v for k, v in more.items()}}

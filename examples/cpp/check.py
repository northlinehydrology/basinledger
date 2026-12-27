"""The C++ coupled program against Basin Ledger, on the synthetic two-way example (examples/synthetic/two_way.toml).

    cmake -S examples/cpp -B build/cpp-example -DSWATPLUS_BMI=<a checkout of swatplus-bmi>
    cmake --build build/cpp-example
    uv run python examples/cpp/check.py build/cpp-example/coupled

Writes the program's folder with the inputs Basin Ledger gives its own run, runs the program and Basin Ledger, and
compares every column of the program's results with Basin Ledger's series and ledger. They should be the same to the
bit, but for the totals over many cells (``SUMS``). Exits with 1 if they aren't. ``--days`` shortens the run;
``--folder`` keeps both runs there.
"""

from __future__ import annotations

import argparse
import csv
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from basinledger import config as C
from basinledger.coupling import swatplus as S
from basinledger.coupling.modflow6 import find_library
from basinledger.driver import Basin

SYNTHETIC = Path(__file__).resolve().parents[1] / "synthetic"
# Totals over the 100 cells, which numpy adds in another order: the same to about 15 digits. They are only reported;
# neither model takes them. The closure is what is left of MODFLOW 6's budget as a share of its flow, compared as it is.
SUMS = {"recharge:sent", "recharge:received", "groundwater:storage_release", "groundwater:closure_share"}
TOLERANCE = 1e-12


def write_inputs(folder: Path, cfg, basin):
    """The program's folder: SWAT+ with its aquifers passing their recharge on and its channels losing nothing to
    nowhere, since MODFLOW 6 has the groundwater, as Basin Ledger sets a two-way run; MODFLOW 6's model, from the
    example's builder; and the plant's settings."""
    shutil.copytree(cfg.swat_project, folder / "swatplus")
    S.aquifer_pass_through(folder / "swatplus")
    S.no_transmission_loss(folder / "swatplus")
    sys.path.insert(0, str(SYNTHETIC))
    try:
        from model import build_small
    finally:
        sys.path.remove(str(SYNTHETIC))
    build_small(folder / "modflow6", basin.days, basin.start)
    shutil.copy(SYNTHETIC / "small_user.toml", folder / "plant.txt")


def read(path: Path) -> dict[str, np.ndarray]:
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    return {k: np.array([float(r[k]) for r in rows]) for k in rows[0] if k != "date"}


def compare(results: Path, outputs: Path) -> dict[str, dict]:
    """Each of the program's columns beside Basin Ledger's: the days whose 64 bits are the same, and the largest
    difference, as a share of the column's largest value (the closure's: as it is); ``ok`` says whether that will do."""
    ours = read(results)
    theirs = read(outputs / "ledger.csv") | read(outputs / "series.csv")
    out = {}
    for name, a in ours.items():
        b = theirs[name]
        if len(a) != len(b):
            raise SystemExit(f"{len(a)} days from the program and {len(b)} from Basin Ledger")
        scale = 1.0 if name == "groundwater:closure_share" else max(np.abs(b).max(), 1e-300)
        same, largest = int((a == b).sum()), float(np.abs(a - b).max() / scale)
        out[name] = {"same": same, "days": len(a), "largest": largest,
                     "ok": largest <= TOLERANCE if name in SUMS else same == len(a), "range": (float(b.min()), float(b.max()))}
    return out


def run(program: Path, folder: Path, days: int | None = None) -> dict[str, dict]:
    """Both runs, in ``folder``, and their comparison."""
    cfg = C.load(SYNTHETIC / "two_way.toml")
    cfg.run_folder = folder / "basinledger"
    basin = Basin(cfg, days=days)
    try:
        write_inputs(folder / "cpp", cfg, basin)
        basin.run()
        outputs = basin.write_outputs()
    finally:
        basin.finalize()
    from swatplus_bmi.bmi import find_executable
    env = os.environ | {"SWATPLUS_EXCHANGE": str(find_executable()), "LIBMF6": str(find_library())}
    subprocess.run([Path(program).resolve(), folder / "cpp", folder / "cpp" / "results.csv"], env=env, check=True)
    return compare(folder / "cpp" / "results.csv", outputs)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("program", type=Path)
    p.add_argument("--days", type=int)
    p.add_argument("--folder", type=Path, help="a new folder for the two runs, kept")
    a = p.parse_args()
    if a.folder:
        a.folder.mkdir(parents=True)
        found = run(a.program, a.folder.resolve(), a.days)
    else:
        with tempfile.TemporaryDirectory() as folder:
            found = run(a.program, Path(folder), a.days)
    print(f"{'':34}{'days the same to the bit':>25}{'largest difference':>20}   Basin Ledger's range")
    for name, c in found.items():
        print(f"{name:34}{c['same']:>17} of {c['days']:<5}{c['largest']:>20.1e}   {c['range'][0]:.6g} to {c['range'][1]:.6g}")
    bad = [name for name, c in found.items() if not c["ok"]]
    print(f"differ: {', '.join(bad)}" if bad else f"the same to the bit; the cells' totals within {TOLERANCE:g}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

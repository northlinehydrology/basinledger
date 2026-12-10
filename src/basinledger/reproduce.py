"""Does a new version reproduce a run? (testing.md, tier 6: reproduction between versions)

A run of a study (or any example) made with one version of the tools is run again with another, from the same
inputs into its own folder, and the two runs' ``outputs/series.csv`` and ``outputs/ledger.csv`` are compared column
by column: whether every value is the same to the bit, and the largest difference where one isn't.

    python -m basinledger compare OLD_RUN NEW_RUN [--json out.json]

``OLD_RUN`` and ``NEW_RUN`` are run folders (each holding ``outputs/``) or outputs folders. Exit code 0 when every
column of both files is bit for bit the same, 1 otherwise. The values are compared as the bits of the floats they parse to
(the driver writes every value with ``repr``, which round-trips); a column in one run and not the other, or a
different number of days, is a difference too.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np

FILES = ("series.csv", "ledger.csv")


def _outputs(folder: Path) -> Path:
    folder = Path(folder)
    return folder / "outputs" if (folder / "outputs").is_dir() else folder


def _read(path: Path) -> tuple[list[str], dict[str, np.ndarray]]:
    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    head, body = rows[0], rows[1:]
    cols = {}
    for j, c in enumerate(head):
        if c in ("day", "date"):
            continue
        try:
            cols[c] = np.array([float(r[j]) for r in body])
        except ValueError:
            continue  # not a number column
    return [r[head.index("date")] for r in body] if "date" in head else [], cols


def compare_file(a: Path, b: Path) -> dict:
    """One file of two runs, column by column."""
    da, ca = _read(a)
    db, cb = _read(b)
    common = [c for c in ca if c in cb]
    same_days = len(da) == len(db) and da == db
    diff, differing = {}, []
    for c in common:
        x, y = ca[c], cb[c]
        if len(x) != len(y):
            differing.append(c)
            continue
        if not np.array_equal(x.view(np.int64), y.view(np.int64)):
            differing.append(c)
            d = np.abs(x - y)
            d[np.isnan(x) != np.isnan(y)] = np.inf  # a number in one run and none in the other
            diff[c] = float(np.nanmax(d)) if not np.isnan(d).all() else 0.0
    worst = max(diff.items(), key=lambda kv: kv[1] if np.isfinite(kv[1]) else -1, default=(None, 0.0))
    only = sorted(set(ca) ^ set(cb))
    return {"days": [len(da), len(db)], "same_dates": same_days, "columns": len(common),
            "columns_only_in_one": only, "columns_differing": len(differing),
            "bit_identical": same_days and not differing and not only,
            "largest_difference": {"column": worst[0], "value": worst[1]}}


def compare_outputs(old: str | Path, new: str | Path, files=FILES) -> dict:
    """Two runs' outputs (``FILES``) compared; ``bit_identical`` only if every file is."""
    res = {"old": str(old), "new": str(new), "files": {}}
    for f in files:
        res["files"][f] = compare_file(_outputs(old) / f, _outputs(new) / f)
    res["bit_identical"] = all(r["bit_identical"] for r in res["files"].values())
    return res


def report_lines(res: dict) -> list[str]:
    out = []
    for f, r in res["files"].items():
        s = (f"{f}: {r['days'][0]} and {r['days'][1]} days, {r['columns']} columns, "
             + ("bit for bit the same" if r["bit_identical"] else
                f"{r['columns_differing']} differing, largest {r['largest_difference']['value']:.3g} "
                f"({r['largest_difference']['column']})"))
        if r["columns_only_in_one"]:
            s += f"; in one run only: {', '.join(r['columns_only_in_one'])}"
        if not r["same_dates"]:
            s += "; the dates differ"
        out.append(s)
    return out


def main(old, new, out=None) -> int:
    res = compare_outputs(old, new)
    for ln in report_lines(res):
        print(ln)
    if out:
        Path(out).write_text(json.dumps(res, indent=1))
    return 0 if res["bit_identical"] else 1

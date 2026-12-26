"""Shared runs across machines (docs/design/shared-runs.md): make a set of .bl files here, and compare the ones made
elsewhere. .github/workflows/shared.yml makes them on Linux, macOS and Windows, and each compares all three.

    uv run python tools/share_check.py make shared/linux
    uv run python tools/share_check.py check shared        # every .bl under it; fails if one differs
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from basinledger import share

SYN = Path(__file__).resolve().parents[1] / "examples" / "synthetic"
# each engine and link once: SWAT+ alone, with MODFLOW 6 one way and both, a SWMM site, users, transport, salt, a grid
RUNS = ["surface", "basin", "two_way", "groundwater", "site_user", "site", "transport", "salt", "campuses", "monthly",
        "grid"]
DAYS = 30
LIMIT = 1e-6     # tighter than verify's own tolerance: small models, which agreed within 6.5e-8 (Dec 26, 2026)


def make(folder: Path) -> int:
    folder.mkdir(parents=True, exist_ok=True)
    for r in RUNS:
        m = share.export(SYN / f"{r}.toml", folder / f"{r}{share.SUFFIX}", proof_days=DAYS)
        print(f"{r}: {m['bytes'] / 1e6:.1f} MB, {m['proof']['days']} days", flush=True)
    return 0


def check(folder: Path) -> int:
    rows, bad = [], 0
    files = sorted(folder.rglob(f"*{share.SUFFIX}"))
    if not files:
        raise SystemExit(f"no {share.SUFFIX} files under {folder}")
    for f in files:
        with tempfile.TemporaryDirectory() as tmp:
            try:
                share.open_(f, Path(tmp) / "run", with_code=True)      # the examples' own code, from this repository
                v = share.verify(Path(tmp) / "run", tolerance=LIMIT)
            except Exception as e:  # noqa: BLE001  # every file is tried, and the failure is a row of the table
                rows.append((f.stem, f.parent.name, f"failed: {type(e).__name__}: {str(e)[:200]}", "", ""))
                bad += 1
                continue
        bad += v["result"] == "differs"
        g = v["largest"]
        only = sum(d["rounding"] for d in v["differ"])
        rows.append((f.stem, v["made_on"], v["result"], f"{g['share']:.1e}" if g["column"] else "",
                     "; ".join(filter(None, [g["column"], f"{only} columns by rounding only" if only else ""]))))
        for d in v["differ"][:8] if v["result"] == "differs" else []:
            print(f"  {f.stem} from {v['made_on']}: {d['column']}: {d['share']:.2e} of {d['size']}", flush=True)
    lines = [f"### Shared runs, compared on {share.platform.system()} {share.platform.machine()}", "",
             "| run | made on | result | largest difference | in |", "|---|---|---|---|---|",
             *("| " + " | ".join(str(c).replace("|", "/").replace("\n", " ") for c in r) + " |" for r in rows)]
    print("\n".join(lines))
    if out := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(out, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    return 1 if bad else 0


if __name__ == "__main__":
    what, where = sys.argv[1:]
    sys.exit({"make": make, "check": check}[what](Path(where)))

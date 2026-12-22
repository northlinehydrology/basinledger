"""Osu_1hru made upland and starting as forest: the SWAT+ project land_change.toml runs on (docs/design/
dated-land-change.md). Its schedule, land/changes.csv, clears the forest to grass on Feb 1, 2010 and builds on it
(urbn_lum) on Mar 15, 2010; land/groups.csv puts the three land uses in groups.

Osu_1hru's one HRU is a rice paddy, whose surface storage is the HRU's and stays through a land use change, so here it
has none (``surf_stor`` null) and starts as ``frst_tems_lum``, as swatplus-bmi's tests make it upland. The project's
own calibration.cal raises every HRU's cn2 by 7.714%, which [land_change] carries through each change with curve
number clones.

    uv run python examples/synthetic/landchange.py      # writes runs/swatplus-projects/Osu_1hru_landchange
"""

from __future__ import annotations

import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1] / "runs" / "swatplus-projects" / "Osu_1hru_landchange"
START = "frst_tems_lum"


def write(dest: Path = PROJECT, start: str = START) -> Path:
    """The project at ``dest``: Osu_1hru from SWAT+'s refdata, upland, its HRU starting as ``start``."""
    from basinledger.config import swatplus_refdata
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(swatplus_refdata() / "Osu_1hru", dest)
    return upland(dest, start)


def upland(dest: Path, start: str = START) -> Path:
    """An Osu_1hru project at ``dest`` made upland in place: its HRU starts as ``start``, with no paddy."""
    dest = Path(dest)
    path = dest / "hru-data.hru"
    lines = path.read_text().splitlines()
    head = lines[1].split()
    f = lines[2].split()
    f[head.index("lu_mgt")] = start
    f[head.index("surf_stor")] = "null"
    lines[2] = "  ".join(f"{w:>18}" for w in f)
    path.write_text("\n".join(lines) + "\n")
    return dest


if __name__ == "__main__":
    print(write())

"""Osu_1hru made upland and starting as forest: the SWAT+ project land_change.toml runs on (docs/design/
dated-land-change.md). Its schedule, land/changes.csv, clears the forest to grass on Feb 1, 2010 and builds on it
(urbn_lum) on Mar 15, 2010; land/groups.csv puts the three land uses in groups.

Osu_1hru's one HRU is a rice paddy, whose surface storage is the HRU's and stays through a land use change, so here it
has none (``surf_stor`` null) and starts as ``frst_tems_lum``, as swatplus-bmi's tests make it upland. The project's
own calibration.cal raises every HRU's cn2 by 7.714%, which [land_change] carries through each change with curve
number clones. ``split`` writes the same land as three HRUs of 3, 2 and 5 ha (the design's test 1).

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


SPLIT_HA = (3.0, 2.0, 5.0)    # the design's H1, H2 and H3 (docs/design/dated-land-change.md, Test plan)


def split(dest: Path, areas_ha=SPLIT_HA, start: str = START) -> Path:
    """Osu_1hru, upland, with its one 10 ha HRU split into HRUs of ``areas_ha`` (adding to 10): the same soil, slope,
    land use and weather in its one landscape and routing unit, each HRU's whole output to the unit. What changes is
    each HRU's area, from which SWAT+ takes its time of concentration (``time_conc_init``)."""
    if abs(sum(areas_ha) - 10.0) > 1e-9:
        raise ValueError(f"the HRUs' areas add to Osu_1hru's 10 ha; got {sum(areas_ha)}")
    dest = write(dest, start)
    n = len(areas_ha)
    ids = range(1, n + 1)

    def rows(name, make):
        lines = (dest / name).read_text().splitlines()
        f = lines[2].split()
        (dest / name).write_text("\n".join(lines[:2] + ["  ".join(make(f.copy(), i)) for i in ids]) + "\n")

    def con(f, i):
        f[0], f[1], f[2], f[3], f[7] = str(i), f"hru{i:04d}", str(i), f"{areas_ha[i - 1]:g}", str(i)
        return f

    def data(f, i):
        f[0], f[1] = str(i), f"hru{i:04d}"
        return [f"{w:>18}" for w in f]

    def lsu(f, i):
        frac = f"{areas_ha[i - 1] / 10.0:.9g}"
        f[0], f[1], f[3], f[4], f[5] = str(i), f"hru{i:04d}", str(i), frac, frac
        return f

    def rtu(f, i):
        f[0], f[1], f[3] = str(i), f"hru{i:04d}", str(i)
        return f

    rows("hru.con", con)
    rows("hru-data.hru", data)
    rows("ls_unit.ele", lsu)
    rows("rout_unit.ele", rtu)
    for name, col in (("ls_unit.def", 3), ("rout_unit.def", 2)):
        lines = (dest / name).read_text().splitlines()
        k = next(k for k, ln in enumerate(lines) if ln.split()[:1] == ["1"] and len(ln.split()) > 2)
        f = lines[k].split()
        f[col], f[col + 1:] = (str(n), ["1"]) if n == 1 else ("2", ["1", f"-{n}"])  # the list's count: 1 to n
        lines[k] = "  ".join(f)
        (dest / name).write_text("\n".join(lines) + "\n")
    lines = (dest / "object.cnt").read_text().splitlines()
    head, f = lines[1].split(), lines[2].split()
    f[head.index("obj")] = str(int(f[head.index("obj")]) + n - 1)
    f[head.index("hru")] = str(n)
    lines[2] = "  ".join(f)
    (dest / "object.cnt").write_text("\n".join(lines) + "\n")
    return dest


if __name__ == "__main__":
    print(write())

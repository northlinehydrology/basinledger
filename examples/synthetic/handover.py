"""Osu_1hru with the east campus's land taken out of its one HRU on a date, by SWAT+'s own scenario decision table:
the SWAT+ project campus_handover.toml runs on (docs/design.md, A dated handover of a site's land).

A study's SWAT+ changes its own land: ``lu_change`` for the land use (pre-development, construction, built out) and
``hru_fr_update`` for the area handed to the site, both on dates through ``scen_lu.dtl`` and ``scen_dtl.upd``. Here
one table, on Feb 1, 2010, lowers hru0001's basin fraction from 1 to 0.675, so the 3.25 ha under the campus leave SWAT+
that morning. Its routing unit element takes the HRU's whole output (frac 1), so it follows the area.

    uv run python examples/synthetic/handover.py      # writes runs/swatplus-projects/Osu_1hru_handover
"""

from __future__ import annotations

import datetime as dt
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1] / "runs" / "swatplus-projects" / "Osu_1hru_handover"
DATE = dt.date(2010, 2, 1)
LAND_M2 = 32500.0           # maps/campus_footprint.csv: the east campus on hru0001
HRU_M2 = 100000.0           # hru0001, Osu_1hru's one 10 ha HRU


def write(dest: Path = PROJECT, date: dt.date = DATE, land_m2: float = LAND_M2) -> Path:
    """The project at ``dest``: Osu_1hru from SWAT+'s refdata and a scenario table taking ``land_m2`` out of hru0001 on
    ``date``."""
    from basinledger.config import swatplus_refdata
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(swatplus_refdata() / "Osu_1hru", dest)
    lsu = (dest / "ls_unit.ele").read_text().splitlines()
    f = lsu[2].split()
    f[4] = f"{(HRU_M2 - land_m2) / HRU_M2:.9g}"                  # bsn_frac: the HRU's share of the landscape
    lsu[2] = "  ".join(f)
    (dest / "ls_unit_handover.ele").write_text("\n".join(lsu) + "\n")
    (dest / "rout_unit_handover.ele").write_text((dest / "rout_unit.ele").read_text())   # frac 1: the whole output
    (dest / "scen_lu.dtl").write_text(
        "scen_lu.dtl: the east campus's land handed to SWMM (Basin Ledger's synthetic example)\n1\n\n"
        " NAME CONDS ALTS ACTS\n handover 2 1 1\n"
        " VAR OBJ OB_NUM LIM_VAR LIM_OP LIM_CONST ALT1\n"
        f" year_cal hru 0 null - {date.year} =\n"
        f" jday hru 0 null - {date.timetuple().tm_yday} =\n"
        " ACT_TYP OBJ OBJ_NUM NAME OPTION CONST CONST2 FP OUTCOMES\n"
        " hru_fr_update hru 0 handover ls_unit_handover.ele 0 1 rout_unit_handover.ele y\n\n")
    (dest / "scen_dtl.upd").write_text("scen_dtl.upd: the east campus's handover\n1\nMAX_HITS TYP DTBL\n"
                                       "1 lu_change handover\n")
    cio = (dest / "file.cio").read_text().splitlines()
    for i, line in enumerate(cio):
        f = line.split()
        if f and f[0] == "decision_table":
            f[3] = "scen_lu.dtl"
            cio[i] = "  ".join(f)
    (dest / "file.cio").write_text("\n".join(cio) + "\n")
    return dest


if __name__ == "__main__":
    print(write())

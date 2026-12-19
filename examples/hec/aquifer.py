"""A synthetic aquifer under HEC's Tifton subbasin, for MODFLOW 6 beside HEC-HMS (hms_mf6.toml;
docs/design/mf6-beside-hec.md). The numbers mean nothing: they give the links an aquifer to work on.

Ten by ten cells covering the subbasin's 19.27 square miles exactly, two layers (an upper one that can go dry, a
confined lower one), a creek across the middle row in the upper layer, its stage fixed in the input (where HEC-HMS owns
the stream, decision 7), a recharge array on every cell (HEC-HMS's recharge, set by Basin Ledger each day). Wells and
returns to the ground are added by the run ([[wells]] and [[ground]] add = true). Nothing else leaves: the aquifer
drains to the creek alone, so the creek gains while the water table stands above it and loses where a well draws it
below."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import flopy

SUBBASIN_M2 = 19.27 * 2589988.110336        # HEC-HMS's subbasin 74006
N = 10
CELL = (SUBBASIN_M2 / N ** 2) ** 0.5         # m: the cells cover the subbasin exactly
TOP, BOTTOMS = 100.0, [85.0, 50.0]           # m
CREEK_ROW = 5
CREEK_STAGE = 96.0                           # m [A]: the creek's water surface
CREEK_BOTTOM = 94.0                          # m [A]
# conductance per cell: bed K 0.5 m/d x width 8 m x the cell's length / bed thickness 1 m [A]
CREEK_COND = 0.5 * 8.0 * CELL / 1.0


def build(workspace: str | Path, days: int, start: dt.date, strt: float = 97.0, bed: float = 1.0,
          datum: float = 0.0) -> Path:
    """``strt``: the starting head everywhere, m (above the creek's stage, so the creek starts gaining; below it, it
    loses). ``bed``: the creek's conductance times this (a bed that leaks more, for the limit's tests). ``datum``: m
    added to every elevation, ``strt`` included (saline_mf6.toml sets the creek's stage under HEC-RAS's Saline River,
    about 246 m, with 150.3)."""
    ws = Path(workspace)
    sim = flopy.mf6.MFSimulation(sim_name="tifton_aquifer", sim_ws=ws, exe_name="mf6")
    flopy.mf6.ModflowTdis(sim, time_units="days", start_date_time=start.isoformat(), nper=1,
                          perioddata=[(float(days), days, 1.0)])
    # the residual in m3 d-1 on cells of half a square kilometer: 0.01 is far inside the run's closure check
    flopy.mf6.ModflowIms(sim, complexity="moderate", outer_dvclose=1e-6, inner_dvclose=1e-8,
                         rcloserecord=[1e-2, "strict"])
    gwf = flopy.mf6.ModflowGwf(sim, modelname="gwf", save_flows=True)
    flopy.mf6.ModflowGwfdis(gwf, length_units="meters", nlay=2, nrow=N, ncol=N, delr=CELL, delc=CELL,
                            top=TOP + datum, botm=[b + datum for b in BOTTOMS])
    flopy.mf6.ModflowGwfnpf(gwf, icelltype=[1, 0], k=[8.0, 3.0])
    flopy.mf6.ModflowGwfsto(gwf, iconvert=[1, 0], sy=0.15, ss=1e-5, transient={0: True})
    flopy.mf6.ModflowGwfic(gwf, strt=strt + datum)
    flopy.mf6.ModflowGwfrcha(gwf, recharge=0.0, pname="rch")
    flopy.mf6.ModflowGwfriv(gwf, stress_period_data={0: [((0, CREEK_ROW, c), CREEK_STAGE + datum, CREEK_COND * bed,
                                                          CREEK_BOTTOM + datum) for c in range(N)]}, pname="riv")
    flopy.mf6.ModflowGwfoc(gwf, budget_filerecord="gwf.cbc", head_filerecord="gwf.hds",
                           saverecord=[("HEAD", "ALL"), ("BUDGET", "ALL")], printrecord=[("BUDGET", "LAST")])
    sim.write_simulation(silent=True)
    return ws


def write_maps(folder: str | Path) -> None:
    """maps/riv_links.csv: each creek cell to the subbasin's exchange link; maps/riv_ras_links.csv: each to the
    Saline River's link and a section of HEC-RAS's reach (the study's own maps, written by hand here)."""
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    rows = ["object,layer,row,col"] + [f"74006,0,{CREEK_ROW},{c}" for c in range(N)]
    (out / "riv_links.csv").write_text("\n".join(rows) + "\n")
    # saline_mf6.toml: the creek cells under HEC-RAS's Saline River, each at a section of the reach, upstream first
    rows = ["object,layer,row,col,section"] + [f"saline,0,{CREEK_ROW},{c},Saline River/Campus-Maple/{18847 - 150 * c}"
                                                 for c in range(N)]
    (out / "riv_ras_links.csv").write_text("\n".join(rows) + "\n")


if __name__ == "__main__":
    write_maps(Path(__file__).with_name("maps"))

"""A synthetic aquifer under TEST10's pervious segment, for MODFLOW 6 beside HSPF (hspf_mf6.toml;
docs/design/hspf-slot.md). The numbers mean nothing: they give the links an aquifer to work on.

Ten by ten cells covering PERLND 1's 6,000 acres exactly, two layers (an upper one that can go dry, a confined lower
one), a creek across the middle row in the upper layer under reach 5, its stage fixed in the input [A] (or set each day
from HSPF's reach depth, with the link's stage = "hspf"), and a recharge array on every cell (HSPF's IGWI, set by Basin Ledger each day).
Nothing else leaves: the aquifer drains to the creek alone, so the creek gains while the water table stands above it
and loses where it falls below."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import flopy

ACRE = 4046.8564224
PERLND_M2 = 6000.0 * ACRE                    # TEST10's PERLND 1, its SCHEMATIC area factor
N = 10
CELL = (PERLND_M2 / N ** 2) ** 0.5           # m: the cells cover the segment exactly
TOP, BOTTOMS = 100.0, [85.0, 50.0]           # m
CREEK_ROW = 5
CREEK_STAGE = 96.0                           # m [A]: the creek's water surface
CREEK_BOTTOM = 94.0                          # m [A]
# conductance per cell: bed K 0.5 m/d x width 8 m x the cell's length / bed thickness 1 m [A]
CREEK_COND = 0.5 * 8.0 * CELL / 1.0


def build(workspace: str | Path, days: int, start: dt.date, strt: float = 97.0, bed: float = 1.0) -> Path:
    """``strt``: the starting head everywhere, m (above the creek's stage, so the creek starts gaining; below it, it
    loses). ``bed``: the creek's conductance times this (a bed that leaks more, for the limit's tests)."""
    ws = Path(workspace)
    sim = flopy.mf6.MFSimulation(sim_name="test10_aquifer", sim_ws=ws, exe_name="mf6")
    flopy.mf6.ModflowTdis(sim, time_units="days", start_date_time=start.isoformat(), nper=1,
                          perioddata=[(float(days), days, 1.0)])
    flopy.mf6.ModflowIms(sim, complexity="moderate", outer_dvclose=1e-6, inner_dvclose=1e-8,
                         rcloserecord=[1e-2, "strict"])
    gwf = flopy.mf6.ModflowGwf(sim, modelname="gwf", save_flows=True)
    flopy.mf6.ModflowGwfdis(gwf, length_units="meters", nlay=2, nrow=N, ncol=N, delr=CELL, delc=CELL, top=TOP,
                            botm=BOTTOMS)
    flopy.mf6.ModflowGwfnpf(gwf, icelltype=[1, 0], k=[8.0, 3.0])
    flopy.mf6.ModflowGwfsto(gwf, iconvert=[1, 0], sy=0.15, ss=1e-5, transient={0: True})
    flopy.mf6.ModflowGwfic(gwf, strt=strt)
    flopy.mf6.ModflowGwfrcha(gwf, recharge=0.0, pname="rch")
    flopy.mf6.ModflowGwfriv(gwf, stress_period_data={0: [((0, CREEK_ROW, c), CREEK_STAGE, CREEK_COND * bed,
                                                          CREEK_BOTTOM) for c in range(N)]}, pname="riv")
    flopy.mf6.ModflowGwfoc(gwf, budget_filerecord="gwf.cbc", head_filerecord="gwf.hds",
                           saverecord=[("HEAD", "ALL"), ("BUDGET", "ALL")], printrecord=[("BUDGET", "LAST")])
    sim.write_simulation(silent=True)
    return ws


def write_maps(folder: str | Path) -> None:
    """maps/riv_links.csv: each creek cell to reach 5's exchange link."""
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    rows = ["object,layer,row,col"] + [f"5,0,{CREEK_ROW},{c}" for c in range(N)]
    (out / "riv_links.csv").write_text("\n".join(rows) + "\n")


if __name__ == "__main__":
    write_maps(Path(__file__).with_name("maps"))

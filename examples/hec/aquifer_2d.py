"""A synthetic aquifer under a stretch of HEC's Bald Eagle Creek 2D model, for MODFLOW 6's exchange with HEC-RAS's
2D cells (bald_eagle_2d_mf6.toml; docs/design/ras2d-exchange.md). The numbers mean nothing: they give the link an
aquifer to work on.

Twenty by twenty cells of 100 m (x 610500 to 612500, y 97000 to 99000 in the model's coordinates, metres), two
layers (an upper one that can go dry, a confined lower one), the creek's river entries on the cells its thalweg
crosses (the lowest 2D cell in each band across the valley), each entry's bottom 1 m under the lowest 2D cell over it. Nothing else leaves: the aquifer drains to the
creek alone.

    uv run python examples/hec/aquifer_2d.py     # maps/ from the staged plan ({cache}/hec/ras/bald_eagle_2d)

writes the maps the run reads: ``bald_eagle_ground.csv`` (each cell's lowest 2D ground, m), ``riv_mesh_links.csv``
(the creek's entries for the exchange) and ``riv_mesh.csv`` (each entry's 2D cells and the area each shares with it,
hec_exchange.mesh_overlay).
"""

from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

import flopy
import numpy as np

N, CELL = 20, 100.0                      # m
X0, Y0 = 610500.0, 97000.0               # lower left, the model's coordinates (m)
DEPTH, BOTTOMS = 30.0, 60.0              # m: the upper layer's thickness under the top, the lower one's bottom under it
COND = 0.5 * 10.0 * CELL / 1.0           # m2 d-1: bed K 0.5 m/d x width 10 m x the cell's length / bed 1 m [A]
MAPS = Path(__file__).with_name("maps")


def _read(name: str) -> list[dict]:
    with open(MAPS / name, newline="") as f:
        return list(csv.DictReader(f))


def build(workspace: str | Path, days: int, start: dt.date, head: float = 200.0, bed: float = 1.0) -> Path:
    """``head``: the starting head everywhere, m. The plan is a dam break: its flood stands up to 197.6 m over the
    creek's cells on Sep 9 and 10, 2018, so at 200 m the creek gains; lower, it loses. ``bed``: the creek's
    conductance times this."""
    ground = np.zeros((N, N))
    for r in _read("bald_eagle_ground.csv"):
        ground[int(r["row"]), int(r["col"])] = float(r["ground_m"])
    top = max(ground.max(), head) + 10.0
    riv = [((0, int(r["row"]), int(r["col"])), float(r["rbot_m"]) + 1.0, COND * bed, float(r["rbot_m"]))
           for r in _read("riv_mesh_links.csv")]
    ws = Path(workspace)
    sim = flopy.mf6.MFSimulation(sim_name="bald_eagle_aquifer", sim_ws=ws, exe_name="mf6")
    flopy.mf6.ModflowTdis(sim, time_units="days", start_date_time=start.isoformat(), nper=1,
                          perioddata=[(float(days), days, 1.0)])
    flopy.mf6.ModflowIms(sim, complexity="moderate", outer_dvclose=1e-6, inner_dvclose=1e-8,
                         rcloserecord=[1e-2, "strict"])
    gwf = flopy.mf6.ModflowGwf(sim, modelname="gwf", save_flows=True)
    flopy.mf6.ModflowGwfdis(gwf, length_units="meters", nlay=2, nrow=N, ncol=N, delr=CELL, delc=CELL,
                            xorigin=X0, yorigin=Y0, top=top, botm=[top - DEPTH - 20.0, top - DEPTH - 20.0 - BOTTOMS])
    flopy.mf6.ModflowGwfnpf(gwf, icelltype=[1, 0], k=[8.0, 3.0])
    flopy.mf6.ModflowGwfsto(gwf, iconvert=[1, 0], sy=0.15, ss=1e-5, transient={0: True})
    flopy.mf6.ModflowGwfic(gwf, strt=head)
    flopy.mf6.ModflowGwfriv(gwf, stress_period_data={0: riv}, pname="riv")
    flopy.mf6.ModflowGwfoc(gwf, budget_filerecord="gwf.cbc", head_filerecord="gwf.hds",
                           saverecord=[("HEAD", "ALL"), ("BUDGET", "ALL")], printrecord=[("BUDGET", "LAST")])
    sim.write_simulation(silent=True)
    return ws


def write_maps(plan: Path, folder: Path = MAPS) -> None:
    """From the staged plan's 2D cells: each aquifer cell's lowest ground, the creek's entries (the cells holding a
    the lowest 2D cell in each band across the valley), and the mesh map."""
    import h5py
    from hecras_bmi import geometry as G
    from shapely import Polygon, box

    from basinledger.coupling.hec_exchange import mesh_overlay

    with h5py.File(plan, "r") as h:
        me = G.mesh(h, 0.3048)        # the plan is in feet
    ids = [f"{a}/{i}" for a, n in zip(me.areas, me.cell_count) for i in range(n)]
    x, y, z = me.cell_x, me.cell_y, me.cell_min_elevation
    inside = (x > X0) & (x < X0 + N * CELL) & (y > Y0) & (y < Y0 + N * CELL)
    k = np.flatnonzero(inside)
    col = ((x[k] - X0) // CELL).astype(int)
    row = (N - 1 - (y[k] - Y0) // CELL).astype(int)          # MODFLOW 6's rows from the top (north)
    ground = np.full((N, N), np.nan)
    for i, r, c in zip(k, row, col):
        ground[r, c] = z[i] if np.isnan(ground[r, c]) else min(ground[r, c], z[i])
    for r, c in zip(*np.nonzero(np.isnan(ground))):   # no 2D cell centre inside: the nearest one's
        cx, cy = X0 + (c + 0.5) * CELL, Y0 + (N - r - 0.5) * CELL
        ground[r, c] = z[np.argmin(np.hypot(x - cx, y - cy))]
    # the creek: the lowest 2D cell in each 100 m band across the valley, whose axis runs from the channel's low
    # points near (609981, 95631) to (613715, 99670)
    u = np.array([3734.0, 4039.0]) / np.hypot(3734.0, 4039.0)
    band = ((x[k] * u[0] + y[k] * u[1]) // 100.0).astype(int)
    thal = [k[band == b][np.argmin(z[k][band == b])] for b in np.unique(band)]
    cells = sorted({(int(N - 1 - (y[i] - Y0) // CELL), int((x[i] - X0) // CELL)) for i in thal})
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "bald_eagle_ground.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["row", "col", "ground_m"])
        w.writerows((r, c, f"{ground[r, c]:.3f}") for r in range(N) for c in range(N))
    with open(folder / "riv_mesh_links.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["object", "layer", "row", "col", "rbot_m"])
        w.writerows(("creek", 0, r, c, f"{ground[r, c] - 1.0:.3f}") for r, c in cells)
    polys = [Polygon(np.column_stack([me.node_x[fn], me.node_y[fn]])) for fn in me.face_nodes]

    def cell_box(r, c):
        return box(X0 + c * CELL, Y0 + (N - 1 - r) * CELL, X0 + (c + 1) * CELL, Y0 + (N - r) * CELL)

    mesh_overlay({"creek": [((0, r, c), cell_box(r, c)) for r, c in cells]}, polys, ids, folder / "riv_mesh.csv")


if __name__ == "__main__":
    from basinledger.config import cache_dir

    write_maps(cache_dir() / "hec" / "ras" / "bald_eagle_2d" / "BaldEagleDamBrk.p06.tmp.hdf")

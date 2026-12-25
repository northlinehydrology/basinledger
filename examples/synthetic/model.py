"""The synthetic example's MODFLOW 6 model: a small aquifer drained by a river, with one pumping well.

One layer, 41 x 41 cells of 50 m (about 4.2 km2), 100 m thick. Transmissivity is held constant (ICELLTYPE 0) and
storage uses a specific yield of 0.15 below the top, a common simplification for a water-table aquifer that stays far
from drying. A river runs along the west edge (stage 88 m). Other edges are no-flow. Recharge and the well's rate are
zero in the files; the driver sets them every day.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import flopy

NROW = NCOL = 41
CELL = 50.0
RIVER_STAGE = 88.0
WELL = (0, 20, 28)


EAST_COLS = 4  # the columns of ``gwf_east``, the second model east of the grid (``build``'s ``east``)


def build(workspace: str | Path, days: int, start: dt.date, recharge: bool = True, monthly: bool = False,
          transport: dict | None = None, drains: dict | None = None, east: dict | None = None,
          riv: bool = False, ghb: bool = False) -> Path:
    """``recharge=False``: no recharge package of the model's own (site_groundwater.toml, whose site recharges
    through a package Basin Ledger adds). ``monthly=True``: one stress period of one step per calendar month, the
    last cut at the run's end (monthly.toml, MODFLOW 6 at its own steps). ``transport``: species ->
    ``add_transport`` settings, a transport model per species with recharge and the river as its sources (a site's
    mass into the aquifer, tests/test_site_mass.py). ``drains``: package name -> entries ``[layer, row, col,
    elevation (m), conductance (m2 d-1)]``, a drain (DRN) package of that name, or with ``riv`` a river (RIV) or
    with ``ghb`` a general head (GHB) package on the same entries (a site's springs and what they refuse,
    site_springs.toml, tests/test_site_springs.py). ``east``: a second groundwater model, ``gwf_east``, 41 x 4 cells
    of the same aquifer east of the grid, joined to its east column by a GWF-GWF exchange and solved with it; its
    value is that model's own ``drains`` (several groundwater models under a site's springs)."""
    ws = Path(workspace)
    sim = flopy.mf6.MFSimulation(sim_name="synthetic", sim_ws=ws, exe_name="mf6")
    periods = [(float(days), days, 1.0)]
    if monthly:
        periods, d = [], start
        end = start + dt.timedelta(days=days)
        while d < end:
            nxt = min(dt.date(d.year + d.month // 12, d.month % 12 + 1, 1), end)
            periods.append((float((nxt - d).days), 1, 1.0))
            d = nxt
    flopy.mf6.ModflowTdis(sim, time_units="days", start_date_time=start.isoformat(),
                          nper=len(periods), perioddata=periods)
    ims = flopy.mf6.ModflowIms(sim, complexity="simple", outer_dvclose=1e-8, inner_dvclose=1e-10,
                               rcloserecord=[1e-8, "strict"])
    gwf = flopy.mf6.ModflowGwf(sim, modelname="gwf", save_flows=True)
    flopy.mf6.ModflowGwfdis(gwf, length_units="meters", nlay=1, nrow=NROW, ncol=NCOL, delr=CELL, delc=CELL,
                            top=100.0, botm=0.0)
    flopy.mf6.ModflowGwfnpf(gwf, icelltype=0, k=5.0)
    flopy.mf6.ModflowGwfsto(gwf, iconvert=1, sy=0.15, ss=1e-5, transient={0: True})
    flopy.mf6.ModflowGwfic(gwf, strt=RIVER_STAGE + 0.5)
    if recharge:
        flopy.mf6.ModflowGwfrcha(gwf, recharge=0.0, pname="rch")
    flopy.mf6.ModflowGwfwel(gwf, stress_period_data={0: [(WELL, 0.0)]}, pname="wel")
    # conductance: K (1 m/d) x width (5 m) x length (50 m) / bed thickness (1 m)
    flopy.mf6.ModflowGwfriv(gwf, stress_period_data={0: [((0, r, 0), RIVER_STAGE, 250.0, RIVER_STAGE - 3.0)
                                                         for r in range(NROW)]}, pname="riv")
    _drains(gwf, drains, riv, ghb)
    flopy.mf6.ModflowGwfoc(gwf, budget_filerecord="gwf.cbc", head_filerecord="gwf.hds",
                           saverecord=[("HEAD", "ALL"), ("BUDGET", "ALL")], printrecord=[("BUDGET", "ALL")])
    if transport:
        from basinledger.coupling.transport import add_transport
        for species, settings in transport.items():
            add_transport(sim, gwf, species, sources=[("rch", species), ("riv", species)], **settings)
    if east is not None:
        other = flopy.mf6.ModflowGwf(sim, modelname="gwf_east", save_flows=True)
        flopy.mf6.ModflowGwfdis(other, length_units="meters", nlay=1, nrow=NROW, ncol=EAST_COLS, delr=CELL, delc=CELL,
                                top=100.0, botm=0.0, xorigin=NCOL * CELL)
        flopy.mf6.ModflowGwfnpf(other, icelltype=0, k=5.0)
        flopy.mf6.ModflowGwfsto(other, iconvert=1, sy=0.15, ss=1e-5, transient={0: True})
        flopy.mf6.ModflowGwfic(other, strt=RIVER_STAGE + 0.5)
        _drains(other, east, False, False)
        flopy.mf6.ModflowGwfoc(other, budget_filerecord="gwf_east.cbc", saverecord=[("BUDGET", "ALL")])
        # each row's east cell of gwf to the west cell of gwf_east: half a cell each way, the cell's face 50 m x 100 m
        flopy.mf6.ModflowGwfgwf(sim, exgtype="GWF6-GWF6", exgmnamea="gwf", exgmnameb="gwf_east", nexg=NROW,
                                exchangedata=[((0, r, NCOL - 1), (0, r, 0), 1, CELL / 2, CELL / 2, CELL * 100.0)
                                              for r in range(NROW)], filename="gwf_gwf_east.gwfgwf")
        sim.register_solution_package(ims, ["gwf", "gwf_east"])
    sim.write_simulation(silent=True)
    return ws


def _drains(gwf, drains: dict | None, riv: bool, ghb: bool):
    """``build``'s ``drains``: each name's entries as a drain package of a file of its own, or as a river (its stage
    the elevation, its bottom 1 m below) or a general head (its head the elevation)."""
    for name, entries in (drains or {}).items():
        cells = [((int(k), int(r), int(c)), float(z), float(cond)) for k, r, c, z, cond in entries]
        file = f"{gwf.name}.{name}"
        if riv:
            flopy.mf6.ModflowGwfriv(gwf, stress_period_data={0: [(x, z, cond, z - 1.0) for x, z, cond in cells]},
                                    pname=name, filename=file + ".riv")
        elif ghb:
            flopy.mf6.ModflowGwfghb(gwf, stress_period_data={0: cells}, pname=name, filename=file + ".ghb")
        else:
            flopy.mf6.ModflowGwfdrn(gwf, stress_period_data={0: cells}, pname=name, filename=file + ".drn")


SMALL_CELL = 1000.0 ** 0.5  # m: 10 x 10 cells of 1,000 m2 make 10 ha, the area of Osu_1hru's aquifer
SMALL_WELL = (0, 5, 6)
LAKE_CELLS = [(0, 4, 8), (0, 4, 9), (0, 5, 8), (0, 5, 9)]  # a small lake east of the well
LAKE_DEPTH = 2.0         # m [A]: the lake's bottom (RBOT) below its surface
LAKE_CONDUCTANCE = 10.0  # m2 d-1 per cell [A]


def build_small(workspace: str | Path, days: int, start: dt.date, drain_elevation: float | None = None,
                transport: dict | None = None, top: float = 100.0, soil: str | None = None,
                soil_conductance: float = 10.0, lake_stage: float | None = None,
                weathering: dict | None = None, stream_sources: bool = False, upper: float | None = None,
                newton: bool = False, strt: float = RIVER_STAGE, evt: dict | None = None,
                auto_flow_reduce: float | None = None) -> Path:
    """A 10 ha aquifer under Osu_1hru for the two-way exchange: 10 x 10 cells, the river along the west edge.
    Thinner and less permeable than the large grid so the river can lose water when the well pumps hard.
    ``drain_elevation``: seepage cells (a drain) along the second column at that elevation, for the coupled drains'
    tests. ``transport``: species -> ``add_transport`` settings (porosity, dispersivity, strt, sorption, decay), a
    transport model per species with recharge and the river as its sources; ``stream_side = true`` adds the mass
    sources on the river's, drains' and lake's cells the stream side puts a loss's mass back through. ``top`` and ``soil``: land surface (m) and a
    package named "soil" on every cell for groundwater up into the soil, a drain ("drn", conductance
    ``soil_conductance`` m2 d-1 [A], elevation set by Basin Ledger each day) or a well ("wel", gwflow's rule).
    ``lake_stage``: a lake on LAKE_CELLS at that fixed surface (m), a RIV package named "lakes", for the coupled
    lakes' tests. ``weathering``: species -> kg per m3 of aquifer a year, a mass source in every cell of its transport
    model (salt.add_weathering) [A]. ``stream_sources``: each transport model's source for the river's losses, for
    [salt] (salt.add_stream_sources). ``upper``: a second layer below a thin convertible top one whose bottom is at
    that elevation (m), so the top layer is dry where the water table is below it (the river then in the second
    layer); ``newton``: the Newton-Raphson
    formulation, which keeps dry cells active with no water (as the Virginia study's model has them), for weathering's
    tests in dry cells. ``strt``: the starting head (m), the river's stage unless given. ``evt``: the model's own
    groundwater ET, an EVT package named "evt" on every cell, ``{surface = m, rate = m d-1, depth = m}`` [A], for
    the tests of ET leaving solutes in the aquifer. ``auto_flow_reduce``: the well package's AUTO_FLOW_REDUCE (a
    fraction of the cell's thickness), so its well pumps less as the head nears the top layer's bottom (with
    ``upper``), for delivered water given back (design 0028, B4)."""
    ws = Path(workspace)
    sim = flopy.mf6.MFSimulation(sim_name="synthetic_small", sim_ws=ws, exe_name="mf6")
    flopy.mf6.ModflowTdis(sim, time_units="days", start_date_time=start.isoformat(),
                          nper=1, perioddata=[(float(days), days, 1.0)])
    flopy.mf6.ModflowIms(sim, complexity="simple", outer_dvclose=1e-8, inner_dvclose=1e-10,
                         rcloserecord=[1e-8, "strict"], **({"linear_acceleration": "bicgstab"} if newton else {}))
    gwf = flopy.mf6.ModflowGwf(sim, modelname="gwf", save_flows=True, **({"newtonoptions": "newton"} if newton else {}))
    nlay = 1 if upper is None else 2
    flopy.mf6.ModflowGwfdis(gwf, length_units="meters", nlay=nlay, nrow=10, ncol=10, delr=SMALL_CELL,
                            delc=SMALL_CELL, top=top, botm=70.0 if upper is None else [upper, 70.0])
    flopy.mf6.ModflowGwfnpf(gwf, icelltype=0 if upper is None else [1, 0], k=2.0)
    flopy.mf6.ModflowGwfsto(gwf, iconvert=1, sy=0.15, ss=1e-5, transient={0: True})
    flopy.mf6.ModflowGwfic(gwf, strt=strt)
    flopy.mf6.ModflowGwfrcha(gwf, recharge=0.0, pname="rch")
    flopy.mf6.ModflowGwfwel(gwf, stress_period_data={0: [(SMALL_WELL, 0.0)]}, pname="wel",
                            **({"auto_flow_reduce": auto_flow_reduce} if auto_flow_reduce is not None else {}))
    river = 0 if upper is None else 1  # below a top layer that's dry at the river's stage
    flopy.mf6.ModflowGwfriv(gwf, stress_period_data={0: [((river, r, 0), RIVER_STAGE, 20.0, RIVER_STAGE - 2.0)
                                                         for r in range(10)]}, pname="riv")
    if drain_elevation is not None:
        flopy.mf6.ModflowGwfdrn(gwf, stress_period_data={0: [((0, r, 1), drain_elevation, 5.0) for r in range(10)]},
                                pname="drn")
    if lake_stage is not None:
        flopy.mf6.ModflowGwfriv(gwf, stress_period_data={0: [(x, lake_stage, LAKE_CONDUCTANCE, lake_stage - LAKE_DEPTH)
                                                             for x in LAKE_CELLS]}, pname="lakes",
                                filename="gwf.lakes.riv")
    cells = [(0, r, c) for r in range(10) for c in range(10)]
    if evt is not None:
        flopy.mf6.ModflowGwfevt(gwf, stress_period_data={0: [(x, evt["surface"], evt["rate"], evt["depth"])
                                                             for x in cells]}, pname="evt", filename="gwf.evt")
    if soil == "drn":
        flopy.mf6.ModflowGwfdrn(gwf, stress_period_data={0: [(x, top, soil_conductance) for x in cells]}, pname="soil",
                                filename="gwf.soil.drn")
    elif soil == "wel":
        flopy.mf6.ModflowGwfwel(gwf, stress_period_data={0: [(x, 0.0) for x in cells]}, pname="soil",
                                filename="gwf.soil.wel")
    flopy.mf6.ModflowGwfoc(gwf, budget_filerecord="gwf.cbc", head_filerecord="gwf.hds",
                           saverecord=[("HEAD", "ALL"), ("BUDGET", "ALL")], printrecord=[("BUDGET", "ALL")])
    if transport:
        from basinledger.coupling.transport import add_transport
        from basinledger.salt import add_stream_sources, add_weathering
        for species, settings in transport.items():
            settings = dict(settings)
            if settings.pop("stream_side", False):  # mass sources on the river's cells (stage 2)
                settings["stream_mass"] = (["riv"] + (["drn"] if drain_elevation is not None else [])
                                           + (["lakes"] if lake_stage is not None else []))
            gwt = add_transport(sim, gwf, species, sources=[("rch", species), ("riv", species)], **settings)
            if (weathering or {}).get(species):
                add_weathering(gwt, weathering[species])
            if stream_sources:
                add_stream_sources(gwt, gwf, ["riv"] + (["lakes"] if lake_stage is not None else []))
    sim.write_simulation(silent=True)
    return ws


COLUMN_CELL = 100_000.0 ** 0.5  # m: one cell of 10 ha, Osu_1hru's HRU


def build_column(workspace: str | Path, days: int, start: dt.date, top: float, stages: list[float],
                 conductance: float = 1e5, river_conductance: float = 1.0, soil_conductance: float = 1e4,
                 thickness: float = 20.0, stages_from: str | dt.date | None = None) -> Path:
    """One cell under Osu_1hru's one HRU, for the water-table link's single-column tests: ``top`` is the soil
    profile's bottom (the HRU's land surface less its profile depth), a drain named "soil" on it at ``top``
    (conductance ``soil_conductance`` m2 d-1 [A]), and the head driven by a general head boundary whose stage
    follows ``stages`` (m, one per day, linear between them; conductance m2 d-1 [A]). A river at the cell, at the
    first stage with a small conductance, for the two-way exchange the link needs; recharge and a well as the
    driver sets them. ``stages_from``: the date of ``stages[0]``, so a model built for a restart's days takes up the
    series on its own first day (the run's start unless given)."""
    ws = Path(workspace)
    river_stage = stages[0]  # the series' first stage, a restart's model too
    if stages_from is not None:
        stages = stages[(start - dt.date.fromisoformat(str(stages_from))).days:]
    sim = flopy.mf6.MFSimulation(sim_name="column", sim_ws=ws, exe_name="mf6")
    flopy.mf6.ModflowTdis(sim, time_units="days", start_date_time=start.isoformat(),
                          nper=1, perioddata=[(float(days), days, 1.0)])
    # one cell, flows of thousands of m3 a day at heads near 350 m: closed to 1e-6 m and 1e-4 m3 d-1 [A]
    flopy.mf6.ModflowIms(sim, complexity="simple", outer_dvclose=1e-6, inner_dvclose=1e-8,
                         rcloserecord=[1e-4, "strict"])
    gwf = flopy.mf6.ModflowGwf(sim, modelname="gwf", save_flows=True)
    flopy.mf6.ModflowGwfdis(gwf, length_units="meters", nlay=1, nrow=1, ncol=1, delr=COLUMN_CELL,
                            delc=COLUMN_CELL, top=top, botm=top - thickness)
    flopy.mf6.ModflowGwfnpf(gwf, icelltype=0, k=2.0)
    flopy.mf6.ModflowGwfsto(gwf, iconvert=1, sy=0.15, ss=1e-5, transient={0: True})
    flopy.mf6.ModflowGwfic(gwf, strt=stages[0])
    flopy.mf6.ModflowGwfrcha(gwf, recharge=0.0, pname="rch")
    flopy.mf6.ModflowGwfwel(gwf, stress_period_data={0: [((0, 0, 0), 0.0)]}, pname="wel")
    flopy.mf6.ModflowGwfriv(gwf, stress_period_data={0: [((0, 0, 0), river_stage, river_conductance,
                                                          top - thickness + 1.0)]}, pname="riv")
    ghb = flopy.mf6.ModflowGwfghb(gwf, stress_period_data={0: [((0, 0, 0), "stage", conductance)]}, pname="ghb",
                                  filename="gwf.ghb")
    ghb.ts.initialize(filename="gwf.ghb.ts", time_series_namerecord="stage", interpolation_methodrecord="linear",
                      timeseries=[(float(d), float(v)) for d, v in enumerate(stages)]
                      + [(float(days), float(stages[-1]))] * (len(stages) <= days))
    flopy.mf6.ModflowGwfdrn(gwf, stress_period_data={0: [((0, 0, 0), top, soil_conductance)]}, pname="soil",
                            filename="gwf.soil.drn")
    flopy.mf6.ModflowGwfoc(gwf, budget_filerecord="gwf.cbc", head_filerecord="gwf.hds",
                           saverecord=[("HEAD", "ALL"), ("BUDGET", "ALL")], printrecord=[("BUDGET", "ALL")])
    sim.write_simulation(silent=True)
    return ws


SFR_WIDTH = 2.0      # m [A]
SFR_SLOPE = 0.001    # [A]
SFR_BED_K = 20.0 / (SFR_WIDTH * SMALL_CELL)  # m d-1 [A]: with a 1 m bed, a reach conducts as a RIV entry, 20 m2 d-1


def build_small_sfr(workspace: str | Path, days: int, start: dt.date, unit_conversion: float | None = 86400.0,
                    time_conversion: float | None = None, storage: bool = False, split: int | None = None,
                    lake_stage: float | None = None) -> Path:
    """``build_small`` with the river as a streamflow routing (SFR) package: a reach in each west-edge cell, a chain
    from north to south, the streambed top falling from 88.0 m at SFR_SLOPE, and each reach's bed conductance the RIV
    entries' (20 m2 d-1). Its inflow is set by Basin Ledger each day. Built by ``coupling.sfr`` from the channel's
    line down the west column. For the coupling's refusals, a package the helper won't make, built by hand:
    ``unit_conversion`` and ``time_conversion`` (Manning's constant; None leaves MODFLOW 6's default), ``storage``
    (kinematic-wave routing) and ``split`` (the chain cut above that reach, so the channel has two top reaches).
    ``lake_stage``: the lake of ``build_small``."""
    build_small(workspace, days, start, lake_stage=lake_stage)
    sim = flopy.mf6.MFSimulation.load(sim_ws=str(workspace), verbosity_level=0)
    gwf = sim.get_model("gwf")
    gwf.remove_package("riv")
    if unit_conversion == 86400.0 and time_conversion is None and not storage and split is None:
        import shapely

        from basinledger.coupling.sfr import add_sfr, channel_reaches
        line = shapely.LineString([(SMALL_CELL / 2, SMALL_SIDE), (SMALL_CELL / 2, 0.0)])  # north to south
        reaches = channel_reaches(gwf.modelgrid, {"cha01": line})
        add_sfr(gwf, reaches, top=[88.0 - SFR_SLOPE * (r.distance - SMALL_CELL / 2) for r in reaches],
                width=SFR_WIDTH, thickness=1.0, k=SFR_BED_K, manning=0.035)
        sim.write_simulation(silent=True)
        return Path(workspace)
    n = 10
    down = {r: r + 1 for r in range(n - 1) if r + 1 != split}
    up = {d: u for u, d in down.items()}
    conn = [[r] + ([up[r]] if r in up else []) + ([-down[r]] if r in down else []) for r in range(n)]
    pd = [(r, (0, r, 0), SMALL_CELL, SFR_WIDTH, SFR_SLOPE, 88.0 - SFR_SLOPE * SMALL_CELL * r, 1.0, SFR_BED_K, 0.035,
           len(conn[r]) - 1, 1.0, 0) for r in range(n)]
    opts = {k: v for k, v in (("unit_conversion", unit_conversion), ("time_conversion", time_conversion))
            if v is not None}
    flopy.mf6.ModflowGwfsfr(gwf, pname="sfr", nreaches=n, packagedata=pd, connectiondata=conn,
                            perioddata={0: [(0, "inflow", 0.0)]}, storage=storage or None, **opts)
    sim.write_simulation(silent=True)
    return Path(workspace)


SMALL_SIDE = 10 * SMALL_CELL  # m: the small aquifer's side


def small_disv_grid(refine: bool = True) -> list[dict]:
    """The small aquifer as a vertex grid, cells in icell2d order: each a dict with ``icell2d``, ``x``, ``y`` (center),
    ``side`` (m), ``west`` (on the west edge, where the river is) and ``vertices`` (clockwise, (x, y)).

    ``refine``: 4 x 4 cells of 79 m with the 2 x 2 block east of center (rows 1-2, columns 2-3, row 0 at the top)
    split into 40 m cells, 28 cells in all, a two-level quadtree; a large cell beside two small ones lists the
    vertex mid-edge, so MODFLOW 6 connects it to both. Without, 10 x 10 cells of 31.6 m, the cells of ``build_small``
    numbered row by row (icell2d = row * 10 + col)."""
    n, coarse = (8, 2) if refine else (10, 1)   # fine lattice steps per side, a large cell's side in steps
    step = SMALL_SIDE / n
    split = {(1, 2), (1, 3), (2, 2), (2, 3)} if refine else set()
    boxes = []  # (i, j, size) in lattice steps, i east from the west edge, j south from the north edge
    for r in range(n // coarse):
        for c in range(n // coarse):
            if (r, c) in split:
                boxes += [(c * 2 + a, r * 2 + b, 1) for b in (0, 1) for a in (0, 1)]
            else:
                boxes.append((c * coarse, r * coarse, coarse))
    corners = {(i + a * s, j + b * s) for i, j, s in boxes for a in (0, 1) for b in (0, 1)}
    cells = []
    for k, (i, j, s) in enumerate(boxes):
        ring = ([(i + t, j) for t in range(s)] + [(i + s, j + t) for t in range(s)] +
                [(i + s - t, j + s) for t in range(s)] + [(i, j + s - t) for t in range(s)])
        ring = [p for p in ring if p in corners]  # clockwise from the north-west corner
        cells.append(dict(icell2d=k, x=(i + s / 2) * step, y=SMALL_SIDE - (j + s / 2) * step, side=s * step,
                          west=i == 0, vertices=[(a * step, SMALL_SIDE - b * step) for a, b in ring]))
    return cells


def small_disv_well(refine: bool = True) -> tuple[int, int]:
    """(layer, icell2d) of the pumping well: a small cell of the refined block, or ``SMALL_WELL``'s cell."""
    cells = small_disv_grid(refine)
    if not refine:
        return (0, SMALL_WELL[1] * 10 + SMALL_WELL[2])
    small = [c for c in cells if c["side"] < SMALL_SIDE / 4]
    near = min(small, key=lambda c: (c["x"] - 0.6 * SMALL_SIDE) ** 2 + (c["y"] - 0.5 * SMALL_SIDE) ** 2)
    return (0, near["icell2d"])


def build_small_disv(workspace: str | Path, days: int, start: dt.date, refine: bool = True,
                     transport: dict | None = None, weathering: dict | None = None,
                     stream_sources: bool = False, upper: float | None = None, newton: bool = False,
                     strt: float = RIVER_STAGE, auto_flow_reduce: float | None = None,
                     wells: list | None = None) -> Path:
    """``build_small`` on a vertex grid (DISV, ``small_disv_grid``), for the coupling's tests on refined grids: the
    same aquifer, area, river stage and bottom, the river's conductance per metre of river (20 m2 d-1 per 31.6 m
    cell) and the well in ``small_disv_well``. With ``refine = False`` it is ``build_small``'s grid cell for cell.
    ``transport``, ``weathering`` and ``stream_sources`` as in ``build_small``; ``upper``, ``newton``, ``strt`` and
    ``auto_flow_reduce`` too (a thin convertible top layer whose well pumps less as it dries, the river in the second
    layer). ``wells``: the WEL package's cells ([layer, icell2d], each), in place of ``small_disv_well``."""
    ws = Path(workspace)
    cells = small_disv_grid(refine)
    points = sorted({v for c in cells for v in c["vertices"]})
    index = {v: k for k, v in enumerate(points)}
    sim = flopy.mf6.MFSimulation(sim_name="synthetic_disv", sim_ws=ws, exe_name="mf6")
    flopy.mf6.ModflowTdis(sim, time_units="days", start_date_time=start.isoformat(),
                          nper=1, perioddata=[(float(days), days, 1.0)])
    flopy.mf6.ModflowIms(sim, complexity="simple", outer_dvclose=1e-8, inner_dvclose=1e-10,
                         rcloserecord=[1e-8, "strict"], **({"linear_acceleration": "bicgstab"} if newton else {}))
    gwf = flopy.mf6.ModflowGwf(sim, modelname="gwf", save_flows=True, **({"newtonoptions": "newton"} if newton else {}))
    nlay = 1 if upper is None else 2
    flopy.mf6.ModflowGwfdisv(gwf, length_units="meters", nlay=nlay, ncpl=len(cells), nvert=len(points),
                             vertices=[[k, x, y] for k, (x, y) in enumerate(points)],
                             cell2d=[[c["icell2d"], c["x"], c["y"], len(c["vertices"])] +
                                     [index[v] for v in c["vertices"]] for c in cells],
                             top=100.0, botm=70.0 if upper is None else [upper, 70.0])
    flopy.mf6.ModflowGwfnpf(gwf, icelltype=0 if upper is None else [1, 0], k=2.0)
    flopy.mf6.ModflowGwfsto(gwf, iconvert=1, sy=0.15, ss=1e-5, transient={0: True})
    flopy.mf6.ModflowGwfic(gwf, strt=strt)
    flopy.mf6.ModflowGwfrcha(gwf, recharge=0.0, pname="rch")
    flopy.mf6.ModflowGwfwel(gwf, stress_period_data={0: [(tuple(x), 0.0) for x in wells or [small_disv_well(refine)]]},
                            pname="wel", **({"auto_flow_reduce": auto_flow_reduce} if auto_flow_reduce is not None
                                            else {}))
    river = 0 if upper is None else 1  # below a top layer that's dry at the river's stage
    flopy.mf6.ModflowGwfriv(gwf, stress_period_data={0: [((river, c["icell2d"]), RIVER_STAGE,
                                                          20.0 * c["side"] / SMALL_CELL, RIVER_STAGE - 2.0)
                                                         for c in cells if c["west"]]}, pname="riv")
    flopy.mf6.ModflowGwfoc(gwf, budget_filerecord="gwf.cbc", head_filerecord="gwf.hds",
                           saverecord=[("HEAD", "ALL"), ("BUDGET", "ALL")], printrecord=[("BUDGET", "ALL")])
    if transport:
        from basinledger.coupling.transport import add_transport
        from basinledger.salt import add_stream_sources, add_weathering
        for species, settings in transport.items():
            settings = dict(settings)
            if settings.pop("stream_side", False):  # mass sources on the river's cells (stage 2)
                settings["stream_mass"] = ["riv"]
            gwt = add_transport(sim, gwf, species, sources=[("rch", species), ("riv", species)], **settings)
            if (weathering or {}).get(species):
                add_weathering(gwt, weathering[species])
            if stream_sources:
                add_stream_sources(gwt, gwf, ["riv"])
    sim.write_simulation(silent=True)
    return ws


def write_small_disv_maps(folder: str | Path, refine: bool = True):
    """The maps the DISV example reads (``maps/disv_recharge.csv``, ``maps/disv_river.csv``), in the vertex grid's
    form (object, layer, icell2d, ...): every cell's whole area to Osu_1hru's aquifer, and the river cells to its
    channel."""
    import csv
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cells = small_disv_grid(refine)
    with open(folder / "disv_recharge.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["object", "layer", "icell2d", "area_m2"])
        for c in cells:
            w.writerow(["aqu001", 0, c["icell2d"], repr(c["side"] ** 2)])
    with open(folder / "disv_river.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["object", "layer", "icell2d"])
        for c in cells:
            if c["west"]:
                w.writerow(["cha01", 0, c["icell2d"]])


# The unsaturated zone through UZF (uzf.toml, tests/test_uzf.py): Osu_1hru's 10 ha over three layers, the river in
# layer 2 holding the water table there, about 6 m below the land; UZF on the east columns, chained from layer 1 down
UZF_TOP, UZF_BOTM = 100.0, [97.0, 85.0, 40.0]
UZF_STAGE = 93.0          # m: the river's stage, in layer 2 (85-97 m)
UZF_COLUMNS = range(3, 10)  # columns with UZF; the three by the river take plain recharge
# Brooks-Corey properties of a sand [A] (Rawls, Brakensiek and Saxton, 1982, as the Dowagiac's check): residual and
# saturated water content, the saturated vertical conductivity (m d-1) and the exponent 3 + 2 / lambda
UZF_THTR, UZF_THTS, UZF_VKS, UZF_EPS = 0.020, 0.417, 0.5, 3.0 + 2.0 / 0.592
UZF_THTI = 0.13           # starting water content [A]: about what 0.1-0.3 m a year keeps at this VKS, so the
                          #   profile drains from the first day
UZF_SURFDEP = 0.5         # m [A]


def build_uzf(workspace: str | Path, days: int, start: dt.date, et: bool = False, seepage: bool = False,
              confined: list[int] | None = None, sy: float | None = None, chain: bool = True,
              columns: list[int] | None = None, steady: bool = False, mover: bool = False,
              ntrailwaves: int = 7, nwavesets: int = 200, cells: list[tuple[int, int]] | None = None,
              transport: dict | None = None, uzt: bool = True, uzt_on: str = "uzf",
              uzt_strt: float | None = None) -> Path:
    """A 10 x 10 aquifer of 1,000 m2 cells under Osu_1hru, three layers (top 100 m; bottoms 97, 85 and 40 m), the river
    along the west column in layer 2 at 93 m, so the water table sits in layer 2, about 6 m below the land. UZF has a
    land cell in layer 1 on each cell of ``columns`` (``UZF_COLUMNS`` unless given; or on ``cells``, (row, col) pairs,
    for a choice cell by cell), chained (IVERTCON) to UZF cells
    below it in layers 2 and 3 (``chain=False``: layer 1 alone); every column has a recharge package entry (RCHA), as
    Basin Ledger needs for the water that goes straight in. Storage is convertible in every layer with specific yield
    thts - thtr, transmissivity fixed (ICELLTYPE 0), as the Dowagiac's model has it. UZF's ET and seepage are off, and
    its infiltration is zero in the file: Basin Ledger sets it each day.

    For the start-up's refusals: ``et`` (SIMULATE_ET with UNSAT_ETWC), ``seepage`` (SIMULATE_GWSEEP), ``confined``
    (layers, 0-based, with confined storage: ICONVERT 0), ``sy`` (every layer's specific yield, against UZF's thts -
    thtr), ``steady`` (a steady first period), ``mover`` (UZF's MOVER option, with a mover package).

    ``transport``: species -> ``add_transport`` settings (``stream_side`` puts mass sources on the river's cells), a
    transport model per species with recharge and the river as its sources and, unless ``uzt`` is false, a UZT package
    (``uzt``) on ``uzt_on``'s flow package, one feature per UZF cell, starting at ``uzt_strt`` (the species' strt
    unless given) [A]."""
    ws = Path(workspace)
    sim = flopy.mf6.MFSimulation(sim_name="synthetic_uzf", sim_ws=ws, exe_name="mf6")
    periods = [(1.0, 1, 1.0), (float(days), days, 1.0)] if steady else [(float(days), days, 1.0)]
    flopy.mf6.ModflowTdis(sim, time_units="days", start_date_time=start.isoformat(), nper=len(periods),
                          perioddata=periods)
    flopy.mf6.ModflowIms(sim, complexity="complex", outer_dvclose=1e-8, inner_dvclose=1e-10, outer_maximum=200,
                         rcloserecord=[1e-8, "strict"])
    gwf = flopy.mf6.ModflowGwf(sim, modelname="gwf", save_flows=True)
    flopy.mf6.ModflowGwfdis(gwf, length_units="meters", nlay=3, nrow=10, ncol=10, delr=SMALL_CELL, delc=SMALL_CELL,
                            top=UZF_TOP, botm=UZF_BOTM)
    flopy.mf6.ModflowGwfnpf(gwf, icelltype=0, k=2.0, k33=0.5)
    iconvert = [0 if k in (confined or []) else 1 for k in range(3)]
    flopy.mf6.ModflowGwfsto(gwf, iconvert=iconvert, sy=UZF_THTS - UZF_THTR if sy is None else sy, ss=1e-5,
                            **({"steady_state": {0: True}, "transient": {1: True}} if steady else
                               {"transient": {0: True}}))
    flopy.mf6.ModflowGwfic(gwf, strt=UZF_STAGE + 0.5)
    flopy.mf6.ModflowGwfrcha(gwf, recharge=0.0, pname="rch")
    flopy.mf6.ModflowGwfriv(gwf, stress_period_data={0: [((1, r, 0), UZF_STAGE, 20.0, UZF_STAGE - 2.0)
                                                         for r in range(10)]}, pname="riv", mover=mover)
    layers = 3 if chain else 1
    data, period, i = [], [], 0
    for r, c in uzf_cells(columns, cells):
        for k in range(layers):
            below = i + 1 if k < layers - 1 else -1
            data.append((i, (k, r, c), int(k == 0), below, UZF_SURFDEP, UZF_VKS, UZF_THTR, UZF_THTS, UZF_THTI,
                         UZF_EPS))
            period.append((i, 0.0, 0.0, 0.5, 0.1, 0.0, 0.0, 0.0))  # FINF 0; PET 0, extinction depth and water
            i += 1                                                  # content for ET's options (off unless et)
    options = {}
    if et:
        options.update(simulate_et=True, unsat_etwc=True)
    if seepage:
        options["simulate_gwseep"] = True
    if mover:
        options["mover"] = True
    flopy.mf6.ModflowGwfuzf(gwf, pname="uzf", nuzfcells=i, ntrailwaves=ntrailwaves, nwavesets=nwavesets,
                            packagedata=data, perioddata={0: period}, **options)
    if mover:  # a mover that moves nothing: UZF's rejected water to the river would be its own route
        flopy.mf6.ModflowGwfmvr(gwf, maxmvr=1, maxpackages=2, packages=[("uzf",), ("riv",)],
                                perioddata={0: []})
    flopy.mf6.ModflowGwfoc(gwf, budget_filerecord="gwf.cbc", head_filerecord="gwf.hds",
                           saverecord=[("HEAD", "ALL"), ("BUDGET", "ALL")], printrecord=[("BUDGET", "ALL")])
    if transport:
        from basinledger.coupling.transport import add_transport
        for species, settings in transport.items():
            settings = dict(settings)
            if settings.pop("stream_side", False):  # mass sources on the river's cells (stage 2)
                settings["stream_mass"] = ["riv"]
            gwt = add_transport(sim, gwf, species, sources=[("rch", species), ("riv", species)], **settings)
            if uzt:  # the percolation's mass through UZF's cells; its infiltration concentration is Basin Ledger's
                flopy.mf6.ModflowGwtuzt(gwt, pname="uzt", filename=f"gwt_{species}.uzt", flow_package_name=uzt_on,
                                        packagedata=[(j, float(settings.get("strt", 0.0) if uzt_strt is None
                                                            else uzt_strt)) for j in range(i)],
                                        uztperioddata={0: [(j, "INFILTRATION", 0.0) for j in range(i)]})
    sim.write_simulation(silent=True)
    return ws


def uzf_cells(columns: list[int] | None = None, cells: list[tuple[int, int]] | None = None) -> list[tuple[int, int]]:
    """The (row, col) cells given UZF: ``cells`` if given, else every row of ``columns`` (``UZF_COLUMNS``)."""
    if cells is not None:
        return [(int(r), int(c)) for r, c in cells]
    return [(r, c) for r in range(10) for c in (UZF_COLUMNS if columns is None else columns)]


def write_uzf_cells(path: str | Path, columns: list[int] | None = None, cells: list[tuple[int, int]] | None = None):
    """``maps/uzf_cells.csv``: the cells given UZF (layer 1 of each), as uzf.toml's [recharge.uzf] cells reads them;
    the same choice build_uzf is given, so a study's switch of cells between UZF and the recharge package is this file
    and the model's UZF package, written from one list."""
    import csv
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["layer", "row", "col"])
        for r, c in uzf_cells(columns, cells):
            w.writerow([0, r, c])

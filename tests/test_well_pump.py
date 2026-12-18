"""The electricity to lift a well's water (``[[wells]] pump``; grid.py, Pumping; asked Dec 18, 2026 by the Little River
study's Taylor campus on new Hosston wells): rho g Q H / efficiency each day, Q the water asked of the well, H the
land surface over its cell less the cell's head at the day's start plus the discharge head, into the named demand
user's load at its bus, evenly over the 24 hours.

A small three-layer MODFLOW 6 model of its own (``pumpmodel.py``, written here), in metres or in feet, a well Basin
Ledger adds in its bottom layer, and the synthetic grid (PyPSA's ac_dc_meshed example) with the synthetic campus at
London; libmf6 and pypsa-bmi only, no SWAT+."""

from __future__ import annotations

import dataclasses
import shutil
import textwrap
import warnings

import numpy as np
import pytest
from conftest import ROOT

from basinledger import config as C
from basinledger.grid import J_PER_MWH, RHO

pytest.importorskip("pypsa_bmi")
SYNTHETIC = ROOT / "examples" / "synthetic"
NETWORK = SYNTHETIC / "grid" / "meshed.toml"
DAYS = 4
G = 9.80665
TOP, HEAD, DISCHARGE, EFFICIENCY = 100.0, 60.0, 5.0, 0.65   # m, m, m, wire to water [A]
WELL = (2, 1, 1)
FOOT = 0.3048

MODEL = '''
import flopy

FOOT = 0.3048


def build(workspace, days, start, units="meters", head=60.0, top=100.0, layer1=True):
    """Three confined layers of 3 x 3 cells of 100 m, the surface at ``top`` m, starting at ``head`` m everywhere and
    held there at a corner of the bottom layer (a constant head); ``layer1`` false leaves the well's column without
    its top cell (IDOMAIN 0)."""
    f = 1.0 / FOOT if units == "feet" else 1.0
    sim = flopy.mf6.MFSimulation(sim_name="pump", sim_ws=str(workspace), exe_name="mf6")
    flopy.mf6.ModflowTdis(sim, time_units="days", start_date_time=start.isoformat(), nper=1,
                          perioddata=[(float(days), days, 1.0)])
    flopy.mf6.ModflowIms(sim, complexity="simple", outer_dvclose=1e-8, inner_dvclose=1e-10,
                         rcloserecord=[1e-6, "strict"])
    gwf = flopy.mf6.ModflowGwf(sim, modelname="gwf", save_flows=True)
    idomain = [[[1] * 3 for _ in range(3)] for _ in range(3)]
    if not layer1:
        idomain[0][1][1] = 0
    flopy.mf6.ModflowGwfdis(gwf, length_units=units, nlay=3, nrow=3, ncol=3, delr=100.0 * f, delc=100.0 * f,
                            top=top * f, botm=[80.0 * f, 40.0 * f, 0.0], idomain=idomain)
    flopy.mf6.ModflowGwfnpf(gwf, icelltype=0, k=10.0 * f)
    flopy.mf6.ModflowGwfsto(gwf, iconvert=0, ss=1e-4 / f, transient={0: True})
    flopy.mf6.ModflowGwfic(gwf, strt=head * f)
    flopy.mf6.ModflowGwfchd(gwf, stress_period_data={0: [((2, 0, 0), head * f)]}, pname="chd")
    flopy.mf6.ModflowGwfoc(gwf, head_filerecord="gwf.hds", saverecord=[("HEAD", "ALL")])
    sim.write_simulation(silent=True)
    return workspace
'''


def write(tmp_path, units="meters", head=HEAD, layer1=True, pump=None, utility=False,
          extra_users="", name="pump") -> C.ExampleConfig:
    (tmp_path / "pumpmodel.py").write_text(MODEL)
    pump = pump if pump is not None else (f'{{user = "campus", efficiency = {EFFICIENCY}, '
                                          f'discharge_head_m = {DISCHARGE}}}')
    pump_line = f"pump = {pump}" if pump else ""
    supply = 'withdrawal = "utility:wsc"' if utility else 'withdrawal = "well:hosston"'
    systems = textwrap.dedent("""
        [[utilities]]
        name = "wsc"
        outfall = "outfall:plant"
        losses = 0.1
        sources = [{route = "well:hosston", share = 1.0}]
        customers = [{name = "homes", demand = 0.002, sewered = 0.8, consumed = 0.2}]
        """) if utility else ""
    (tmp_path / f"{name}.toml").write_text(textwrap.dedent(f"""\
        name = "{name}"
        [run]
        folder = "run"
        start = 2010-01-01
        days = {DAYS}

        [modflow6]
        builder = "pumpmodel:build"
        model = "gwf"
        builder_args = {{units = "{units}", head = {head}, layer1 = {str(layer1).lower()}}}

        [[wells]]
        name = "hosston"
        package = "wel_new"
        cell = [{WELL[0]}, {WELL[1]}, {WELL[2]}]
        add = true
        {pump_line}

        [grid]
        network = "{NETWORK.as_posix()}"
        basin_buses = []

        [[users]]
        name = "campus"
        component = "basinledger.testing:SyntheticUser"
        config = "{(SYNTHETIC / 'user.toml').as_posix()}"
        {supply}
        return = "outfall:creek"
        bus = "London"
        {extra_users}
        [outputs]
        heads = [{{name = "hosston", cell = [{WELL[0]}, {WELL[1]}, {WELL[2]}]}}]
        """) + systems)
    cfg = C.load(tmp_path / f"{name}.toml")
    cfg.run_folder = tmp_path / "runs"
    return cfg


def run(cfg, name="pump"):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=DAYS)
    try:
        b.run()
        out = b.write_outputs()
        t = {k: np.asarray(v, float) for k, v in b.ledger.table().items()}
        return b, t, out
    finally:
        b.finalize()


def energy(q, lift, efficiency=EFFICIENCY):
    return RHO * G * q * lift / efficiency / J_PER_MWH


# ---------- the lift's energy ----------
def heads_at_start(out, units_head=HEAD):
    """Each day's head in the well's cell at its start: the starting head, then each day's end head before it."""
    import csv
    with open(out / "series.csv", newline="") as f:
        ends = [float(r["head:hosston"]) for r in csv.DictReader(f)]
    return np.array([units_head] + ends[:-1]), np.array(ends)


@pytest.fixture(scope="module")
def pumped(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("pump")
    yield run(write(tmp))
    shutil.rmtree(tmp, ignore_errors=True)


def test_the_energy_is_rho_g_q_h_over_efficiency_exactly(pumped):
    """H = the surface (layer 1's top) - the cell's head at the day's start + the discharge head; on the first day
    the starting head, 60 m, so H is 45 m to the bit."""
    _, t, out = pumped
    q = t["route:well:hosston:requested"]
    assert (q > 0).all()
    start, end = heads_at_start(out)
    assert end[-1] < HEAD - 1e-6   # the well draws its cell down: the lift is yesterday's end head's
    lift = TOP - start + DISCHARGE
    assert lift[0] == TOP - HEAD + DISCHARGE == 45.0
    np.testing.assert_array_equal(t["grid:pumping:well:hosston:lift_m"], lift)
    np.testing.assert_array_equal(t["grid:pumping:well:hosston"], energy(q, lift))
    assert t["grid:pumping:well:hosston"][0] == RHO * G * q[0] * 45.0 / EFFICIENCY / J_PER_MWH
    np.testing.assert_array_equal(t["grid:pumping:well:hosston:water"], q)
    np.testing.assert_array_equal(t["grid:pumping:user:campus"], t["grid:pumping:well:hosston"])


def test_the_energy_and_heat_balances_close_with_a_pumping_well(pumped):
    """The run stops on a pair that doesn't close; these are the ones pumping joins. The campus's heat tie stays on its
    own electricity (all of it heat [A]); its load at London is that and its pumping."""
    b, t, _ = pumped
    supply = t["grid:generation"] + t["grid:unserved"] + t["grid:storage:discharging"]
    demand = t["grid:load:network"] + t["grid:load:users"] + t["grid:losses"] + t["grid:storage:charging"]
    np.testing.assert_allclose(supply, demand, rtol=1e-9, atol=1e-6)
    np.testing.assert_allclose(t["grid:load:users"], t["heat:campus:electricity"] + t["grid:pumping:user:campus"],
                               rtol=1e-12)
    np.testing.assert_allclose(t["heat:campus:electricity"], t["heat:campus:unsplit"], rtol=0)
    np.testing.assert_allclose(t["heat:campus:electricity"], t["user:campus:MWh"], rtol=0)  # not the pumping
    assert ("grid:load:users", ("heat:campus:electricity", "grid:pumping:user:campus")) in \
        [(a, r) for a, r, *_ in b.ledger.pairs]


def test_the_pumping_is_in_the_campus_load_evenly_over_the_day(tmp_path, monkeypatch):
    from basinledger.grid import GridSlot
    seen = []
    window = GridSlot.window

    def wrapped(self, d, uses, L, pumping=None):
        out = window(self, d, uses, L, pumping)
        london = self.ids["bus"].index("London")
        seen.append(self.bmi.get_value_ptr("bus_electric_load__added_power").reshape(-1, 24)[london]
                    - uses["campus"].hourly["power"])
        return out
    monkeypatch.setattr(GridSlot, "window", wrapped)
    _, t, _ = run(write(tmp_path))
    for d, x in enumerate(seen):
        np.testing.assert_allclose(x, t["grid:pumping:user:campus"][d] / 24.0, rtol=0, atol=1e-12)  # MW


def test_a_feet_model_lifts_in_metres(tmp_path, pumped):
    """The same model in feet (DIS LENGTH_UNITS feet; the Trinity GAM's units): its top and heads are read in metres,
    so the lift is in metres against its own heads (to the precision of its text files: flopy writes 60 m / 0.3048 to
    about 1e-12 of it, 2e-10 m), and the energy is the metre model's to the solvers' closure."""
    _, t, out = run(write(tmp_path, units="feet"))
    _, tm, _ = pumped
    start, _ = heads_at_start(out)   # the head output, in metres
    lift = t["grid:pumping:well:hosston:lift_m"]
    assert abs(lift[0] - 45.0) < 1e-9
    np.testing.assert_allclose(lift[1:], TOP - start[1:] + DISCHARGE, rtol=0, atol=1e-9)
    np.testing.assert_allclose(lift, tm["grid:pumping:well:hosston:lift_m"], rtol=0, atol=1e-6)
    np.testing.assert_allclose(t["grid:pumping:well:hosston"], energy(t["route:well:hosston:requested"], lift),
                               rtol=1e-12)
    np.testing.assert_allclose(t["grid:pumping:well:hosston"], tm["grid:pumping:well:hosston"], rtol=1e-7)
    np.testing.assert_allclose(t["route:well:hosston:requested"], tm["route:well:hosston:requested"], rtol=1e-12)
    np.testing.assert_allclose(t["grid:pumping:well:hosston"], tm["grid:pumping:well:hosston"], rtol=1e-8)


def test_the_surface_is_the_uppermost_active_cells_top_or_surface_m(tmp_path):
    """Without layer 1 over the well, the surface is layer 2's top (layer 1's bottom, 80 m); surface_m overrides it."""
    _, t, out = run(write(tmp_path, layer1=False))
    start, _ = heads_at_start(out)
    np.testing.assert_allclose(t["grid:pumping:well:hosston:lift_m"], 80.0 - start + DISCHARGE, rtol=1e-12)
    pump = f'{{user = "campus", efficiency = {EFFICIENCY}, surface_m = 150.0}}'
    (tmp_path / "s").mkdir()
    _, t, out = run(write(tmp_path / "s", pump=pump))
    start, _ = heads_at_start(out)
    np.testing.assert_allclose(t["grid:pumping:well:hosston:lift_m"], 150.0 - start, rtol=1e-12)


# ---------- through a water system ----------
def test_a_utility_routed_wells_energy_lands_on_the_named_user(tmp_path):
    """The campus on a water system whose one source is the pumped well: the systems plan before the grid's window,
    so the day's pumping is all the system asked of the well that day (the town's homes and its losses too), in the
    campus's load."""
    b, t, out = run(write(tmp_path, utility=True))
    assert b._plan_early
    q = t["route:well:hosston:requested"]
    np.testing.assert_allclose(q, t["utility:wsc:asked"], rtol=1e-12)
    assert (q > t["user:campus:withdrawal"]).all()   # the homes' water and the losses too
    np.testing.assert_array_equal(t["grid:pumping:well:hosston:water"], q)
    start, _ = heads_at_start(out)
    np.testing.assert_array_equal(t["grid:pumping:user:campus"], energy(q, TOP - start + DISCHARGE))
    np.testing.assert_allclose(t["grid:load:users"], t["heat:campus:electricity"] + t["grid:pumping:user:campus"],
                               rtol=1e-12)


def test_a_restart_continues_to_the_byte(tmp_path):
    """The day's pumping is from the day's requests and the heads a restart sets back: nothing of its own to save."""
    from test_grid import assert_restart_matches
    a, _ = assert_restart_matches(write(tmp_path, utility=True), "pump-restart", n=6, k=3)
    assert (np.asarray(a.ledger.table()["grid:pumping:user:campus"]) > 0).all()


def test_without_the_opt_in_nothing_is_booked_for_pumping(tmp_path):
    b, t, _ = run(write(tmp_path, pump="", utility=True))
    assert not b._plan_early and not b._pumps
    assert not any(k.startswith("grid:pumping") for k in t)
    np.testing.assert_allclose(t["grid:load:users"], t["heat:campus:electricity"], rtol=1e-12)


# ---------- an on-site plant serving the campus serves its pumping too ----------
def test_an_onsite_plant_serves_the_pumping_with_the_campus(tmp_path):
    from test_onsite_serves import onsite_network, plant_toml
    cfg = write(tmp_path)
    onsite = C.UserConfig(name="onsite", component="basinledger.testing:SyntheticPlant", config=plant_toml(tmp_path),
                          withdrawal="offsite:utility", returns="outfall:sewer", generator="London Gas",
                          serves={"user": "campus", "export": False})
    cfg = dataclasses.replace(cfg, grid={"network": onsite_network(tmp_path), "basin_buses": [],
                                         "onsite": ["London Gas"]}, users=[*cfg.users, onsite])
    _, t, _ = run(cfg, "pump-onsite")
    load = t["heat:campus:electricity"] + t["grid:pumping:user:campus"]
    np.testing.assert_allclose(t["grid:onsite:campus:load"], load, rtol=1e-12)
    np.testing.assert_allclose(t["grid:onsite:onsite:served"] + t["grid:onsite:campus:from_grid"], load, rtol=1e-12)
    # the unit (60 MW, more than the campus and its pumping) serves all of it while it's up: the first days
    np.testing.assert_allclose(t["grid:onsite:onsite:served"][:3], load[:3], rtol=1e-12)
    assert (t["grid:pumping:user:campus"] > 0).all()


# ---------- refused ----------
def test_a_flowing_well_is_refused_not_clamped(tmp_path):
    with pytest.raises(ValueError, match="a flowing well is refused, not clamped"):
        run(write(tmp_path, head=110.0, pump=f'{{user = "campus", efficiency = {EFFICIENCY}}}'))


@pytest.mark.parametrize(("pump", "says"), [
    ('{user = "campus"}', "pump is {user"),
    ('{user = "campus", efficiency = 0.0}', "efficiency is wire to water"),
    ('{user = "campus", efficiency = 1.2}', "efficiency is wire to water"),
    ('{user = "campus", efficiency = 0.6, discharge_head_m = -1.0}', "discharge_head_m is m above"),
    ('{user = "campus", efficiency = 0.6, head = 3}', "pump is {user"),
    ('{user = "nobody", efficiency = 0.6}', "user 'nobody' isn't a user of the run"),
])
def test_a_pump_that_cant_be_is_refused(tmp_path, pump, says):
    with pytest.raises(ValueError, match=says.replace("{", r"\{").replace("(", r"\(")):
        write(tmp_path, pump=pump)


def test_a_pump_without_a_grid_or_on_a_non_demand_user_is_refused(tmp_path):
    cfg = write(tmp_path)
    text = (tmp_path / "pump.toml").read_text()
    head, _, rest = text.partition("[grid]")
    (tmp_path / "nogrid.toml").write_text(head + rest[rest.index("[[users]]"):].replace('bus = "London"', ""))
    with pytest.raises(ValueError, match=r"which needs a \[grid\]"):
        C.load(tmp_path / "nogrid.toml")
    plant = dataclasses.replace(cfg.users[0], bus=None, generator="Frankfurt Gas")
    assert any("isn't a demand user with a bus" in p for p in C.pump_problems(dataclasses.replace(cfg, users=[plant])))


def test_a_pump_on_a_multi_aquifer_well_is_refused(tmp_path):
    with pytest.raises(ValueError, match="pump on a multi-aquifer well isn't built"):
        C._well(tmp_path, {"name": "m", "package": "maw", "well": 1, "pump": {"user": "campus", "efficiency": 0.6}})


def test_a_plant_user_on_a_pumped_well_is_refused(tmp_path):
    from basinledger.driver import Basin
    cfg = write(tmp_path)
    plant = C.UserConfig(name="plant", component="basinledger.testing:SyntheticPlant",
                         config=SYNTHETIC / "grid" / "plant.toml", withdrawal="well:hosston",
                         returns="outfall:river", generator="Frankfurt Gas")
    cfg = dataclasses.replace(cfg, users=[*cfg.users, plant], grid={**cfg.grid, "basin_buses": ["Frankfurt"],
                                                                      "without_water": ["Frankfurt Wind"]})
    with pytest.raises(Exception, match="a plant user steps after the grid's window"), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        Basin(cfg, run="pump-plant", days=DAYS)

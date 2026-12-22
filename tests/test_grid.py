"""The grid slot ([grid], grid.py; docs/power-and-grid.md, round P3): the maps refused or listed at start-up, the
network's energy balance and its ties to the users' electricity and the plants' heat and water, each day; fuel and
CO2 by generator and carrier; derating reaching the grid a day late; restarts to the byte.

Most run the synthetic grid with no hydrologic model (``examples/synthetic/grid_alone.toml``: PyPSA's ac_dc_meshed
example, a campus at London, the synthetic plant at Frankfurt Gas), which needs pypsa-bmi only. The plant on
Osu_1hru's channel needs SWAT+ and libmf6. An opt-in test runs waterledger-models' ThermalPlantBmi when it is
installed (it isn't released yet: design 0026)."""

from __future__ import annotations

import csv
import dataclasses
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

from basinledger import config as C
from basinledger.grid import RHO, CP, J_PER_MWH
from basinledger.testing import SyntheticPlant
from conftest import ROOT, RUNS

pytest.importorskip("pypsa_bmi")
SYNTHETIC = ROOT / "examples" / "synthetic"
sys.path.insert(0, str(SYNTHETIC / "grid"))
import build_network  # noqa: E402

DAYS = 15
CAMPUS_MW = 50.0          # user.toml's power
GAS_CO2 = 0.24            # t per MWh of fuel, the example's carrier
P_NOM = 4229.640525       # Frankfurt Gas, as the network fixed it


def config(name="grid_alone.toml", **changes) -> C.ExampleConfig:
    cfg = C.load(SYNTHETIC / name)
    cfg.run_folder = RUNS
    for k, v in changes.items():
        setattr(cfg, k, v)
    return cfg


def with_users(cfg, **by_name) -> C.ExampleConfig:
    """The config with each named user's fields changed."""
    users = [dataclasses.replace(u, **by_name[u.name]) if u.name in by_name else u for u in cfg.users]
    return dataclasses.replace(cfg, users=users)


def run(cfg, run_name, days=DAYS, restart=None):
    from basinledger.driver import Basin
    b = Basin(cfg, run=run_name, days=days, restart=restart)
    try:
        b.run()
        out = b.write_outputs()
    finally:
        b.finalize()
    return b, out


@pytest.fixture(scope="module")
def alone():
    return run(config(), "grid-alone")


def table(b):
    return {k: np.asarray(v, float) for k, v in b.ledger.table().items()}


# ---------- the energy balance and its ties ----------
def test_the_networks_energy_balance_closes_every_day(alone):
    b, _ = alone
    t = table(b)
    supply = t["grid:generation"] + t["grid:unserved"] + t["grid:storage:discharging"]
    demand = t["grid:load:network"] + t["grid:load:users"] + t["grid:losses"] + t["grid:storage:charging"]
    assert np.allclose(supply, demand, rtol=1e-9, atol=1e-6)
    assert np.allclose(t["grid:generation"], t["grid:generation:basin"] + t["grid:generation:outside"], rtol=1e-12)
    for w in b.grid.bmi.windows:  # pypsa-bmi's own balance over the same windows
        assert abs(w["residual"]) < 1e-6
    assert t["grid:unserved"].sum() > 0 and b.grid.unserved_days  # the example sheds: reported, never smoothed


def test_the_users_electricity_is_the_grids_added_load(alone):
    b, _ = alone
    t = table(b)
    assert np.allclose(t["grid:load:users"], t["user:campus:MWh"], rtol=1e-12)
    assert np.allclose(t["grid:load:users"], CAMPUS_MW * 24, rtol=1e-12)
    assert np.array_equal(t["heat:campus:electricity"], t["heat:campus:unsplit"])  # the synthetic user doesn't split it


def test_the_campus_load_is_served_or_shed(alone):
    """Predicted before the build: the lines are lossless and the network has no storage, so the campus's load
    raises generation plus unserved energy by exactly its MWh, every day."""
    b, _ = alone
    nocampus = SYNTHETIC / "grid" / "user_off.toml"
    try:
        nocampus.write_text("withdrawal = 0.006\nconsumed_fraction = 0.7\npower = 0.0\n")
        cfg = with_users(config(), campus={"config": nocampus})
        b0, _ = run(cfg, "grid-alone-no-campus")
    finally:
        nocampus.unlink(missing_ok=True)
    t, t0 = table(b), table(b0)
    assert np.all(t["grid:losses"] == 0)
    gained = (t["grid:generation"] + t["grid:unserved"]) - (t0["grid:generation"] + t0["grid:unserved"])
    assert np.allclose(gained, CAMPUS_MW * 24, rtol=1e-6)
    assert t["grid:generation"].sum() >= t0["grid:generation"].sum()


def test_a_plants_electricity_is_its_dispatch_less_what_it_couldnt_make(alone):
    b, _ = alone
    t = table(b)
    disp = t["grid:plant:plant:generation"]
    made = t["heat:plant:electricity"]
    short = t["grid:plant:plant:curtailed"] + t["grid:plant:plant:derated"]
    assert np.allclose(disp, made + short, rtol=1e-12)
    assert np.allclose(t["grid:not_made"], short, rtol=1e-12)
    hourly = np.array(b.grid.dispatch["plant"])
    assert np.allclose(hourly.sum(axis=1), disp, rtol=1e-12)
    # the grid's generation is the electricity made by carrier, and what the plant couldn't make
    by_carrier = t["grid:electricity:gas"] + t["grid:electricity:wind"]
    assert np.allclose(t["grid:generation"], by_carrier + t["grid:not_made"], rtol=1e-9)


def test_derating_reaches_the_grid_a_day_late(alone):
    """Predicted: the plant's availability falls to 0.6 on day 8; the grid dispatches it in full that day (the
    one-day lag), so what it can't make is booked as derated; from day 9 its dispatch stays within 0.6 of its
    capacity, nothing is left unmade, and the shortfall moves to generation elsewhere or unserved energy."""
    b, _ = alone
    t = table(b)
    hourly = np.array(b.grid.dispatch["plant"])
    assert t["grid:plant:plant:derated"][:8].sum() == 0
    assert t["grid:plant:plant:derated"][8] > 0
    assert hourly[8].max() > 0.6 * P_NOM
    assert np.all(hourly[9:] <= 0.6 * P_NOM * (1 + 1e-9))
    assert np.all(t["grid:not_made"][9:] == 0)
    assert t["grid:plant:plant:generation"][9:].mean() < t["grid:plant:plant:generation"][:8].mean()
    assert t["grid:unserved"][9:].mean() > t["grid:unserved"][:8].mean()


def test_a_plants_heat_closes_and_ties_to_its_water(alone):
    b, _ = alone
    t = table(b)
    k = "heat:plant:"
    parts = sum(t[k + x] for x in ("electricity", "sensible_to_water", "latent_to_water", "to_air", "stack"))
    assert np.allclose(t[k + "fuel"], parts, rtol=1e-12)
    # latent heat is the water it evaporated at L(T), T = 20 C (the plant's intake): inside the 0-40 C band
    evap = t["user:plant:consumption"]  # the synthetic plant consumes only by evaporation
    l20 = (2.501 - 0.002361 * 20.0) * 1e6
    assert np.allclose(t[k + "latent_to_water"], evap * RHO * l20 / J_PER_MWH, rtol=1e-9)
    assert np.all(np.abs(t[k + "latent_to_water"] - t[k + "latent_of_evaporation"]) <= t[k + "latent_bound"] + 1e-12)
    # sensible heat is the heat its return carries above the intake, on the return's route
    heat = t["route:outfall:river:heat_m3C"]
    vol = t["route:outfall:river:requested"]
    assert np.allclose(vol, t["user:plant:return"], rtol=1e-12)
    assert np.allclose(t[k + "sensible_to_water"], RHO * CP * (heat - vol * 20.0) / J_PER_MWH, rtol=1e-9)
    assert np.all(t[k + "sensible_to_storage"] == 0)


def test_the_plants_water_books_on_its_routes(alone):
    b, _ = alone
    t = table(b)
    assert np.allclose(t["route:offsite:river:requested"], t["user:plant:withdrawal"], rtol=1e-12)
    assert np.allclose(t["route:outfall:river:requested"], t["user:plant:return"], rtol=1e-12)
    assert np.all(t["user:plant:withdrawal"][t["grid:plant:plant:generation"] > 0] > 0)
    w = t["user:plant:withdrawal"]
    assert np.allclose(w, t["user:plant:consumption"] + t["user:plant:return"], rtol=1e-12)


def test_fuel_and_co2_by_generator_tie_to_the_carriers(alone):
    """Fuel is the network's dispatch over each generator's efficiency, or a mapped plant's own fuel; fuel =
    electricity + rejected heat by carrier; CO2 = fuel x the carrier's factor. The per-generator file sums to the
    ledger's carriers."""
    b, out = alone
    t = table(b)
    rows = list(csv.DictReader(open(out / "grid_generators.csv")))
    assert len(rows) == DAYS * len(b.grid.ids["generator"])
    eff = dict(zip(b.grid.ids["generator"], b.grid.efficiency[0]))
    for c in ("gas", "wind"):
        for d in range(DAYS):
            sel = [r for r in rows if r["carrier"] == c and int(r["day"]) == d]
            assert sum(float(r["fuel_MWh"]) for r in sel) == pytest.approx(t[f"grid:fuel:{c}"][d], rel=1e-12)
            assert sum(float(r["electricity_MWh"]) for r in sel) == pytest.approx(t[f"grid:electricity:{c}"][d],
                                                                                 rel=1e-12)
    assert np.allclose(t["grid:fuel:gas"], t["grid:electricity:gas"] + t["grid:rejected:gas"], rtol=1e-12)
    assert np.allclose(t["grid:co2:gas"], t["grid:fuel:gas"] * GAS_CO2, rtol=1e-12)
    assert "grid:co2:wind" not in t
    for r in rows:
        f = float(r["fuel_MWh"])
        assert float(r["fuel_mmbtu"]) == pytest.approx(f * 3.412142, rel=1e-12)
        if r["plant_user"]:
            assert f == pytest.approx(t["heat:plant:fuel"][int(r["day"])], rel=1e-12)
        else:
            assert f == pytest.approx(float(r["dispatched_MWh"]) / eff[r["generator"]], rel=1e-9)


def test_a_cooling_model_that_evaporates_against_its_heat_is_stopped(tmp_path):
    """The latent tie bites: a plant reporting twice the latent heat its evaporation can carry stops the run."""
    cfg = with_users(config(), plant={"component": "test_grid:TwiceTheLatent"})
    with pytest.raises(AssertionError, match="latent"):
        run(cfg, "grid-alone-latent", days=2)


class TwiceTheLatent(SyntheticPlant):
    def update(self):
        super().update()
        v = self._v
        extra = v["water_user__latent_heat_to_water_power"][0]
        v["water_user__latent_heat_to_water_power"][0] += extra
        v["water_user__heat_to_air_power"][0] -= extra


# ---------- restarts ----------
def network(tmp: Path, name: str, **kw) -> Path:
    """A test network beside a pypsa-bmi config, built like the example's."""
    nc = tmp / f"{name}.nc"
    build_network.build(days=build_network.DAYS, **kw).export_to_netcdf(nc)
    toml = tmp / f"{name}.toml"
    toml.write_text(f'network = "{nc.name}"\n[solver_options]\noutput_flag = false\nthreads = 1\n')
    return toml


def assert_restart_matches(cfg, tag, n=12, k=5):
    from basinledger.driver import Basin
    a, out_a = run(cfg, f"{tag}-unbroken", days=n)
    w = Basin(cfg, run=f"{tag}-warm", days=n)
    try:
        w.run(k)
        w.save(RUNS / f"{tag}-state")
    finally:
        w.finalize()
    b, out_b = run(cfg, f"{tag}-restarted", days=n, restart=RUNS / f"{tag}-state")
    ta, tb = a.ledger.table(), b.ledger.table()
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key
    assert (out_a / "ledger.csv").read_bytes() == (out_b / "ledger.csv").read_bytes()
    assert (out_a / "grid_generators.csv").read_bytes() == (out_b / "grid_generators.csv").read_bytes()
    return a, b


def test_a_restart_continues_to_the_byte():
    a, _ = assert_restart_matches(config(), "grid-alone")
    assert table(a)["grid:plant:plant:derated"][8] > 0  # the plant's availability crossed the pause


def test_a_restart_carries_the_storages_state_of_charge(tmp_path):
    cfg = config(grid={"network": network(tmp_path, "storage", example="storage_hvdc"), "basin_buses": ["0"],
                       "without_water": ["Wind 0"]})
    cfg = with_users(cfg, campus={"bus": "1"}, plant={"generator": "Gas 0", "config": tmp_path / "gas0.toml"})
    (tmp_path / "gas0.toml").write_text("capacity_mw = 350.0\nefficiency = 0.358007\nlatent_share = 0.0001\n")
    a, _ = assert_restart_matches(cfg, "grid-storage")
    t = table(a)
    assert t["grid:storage:charging"].sum() > 0 and t["grid:storage:discharging"].sum() > 0


def test_a_restart_on_another_network_is_refused(tmp_path):
    """The network's state is pypsa-bmi's own (get_state, set_state), which refuses a state of another network."""
    from basinledger.driver import Basin
    w = Basin(config(), run="grid-other-warm", days=6)
    try:
        w.run(2)
        w.save(RUNS / "grid-other-state")
    finally:
        w.finalize()
    assert (RUNS / "grid-other-state" / "grid_network.json").exists()
    n = build_network.build(days=build_network.DAYS)
    n.add("Generator", "London Gas", bus="London", carrier="gas", p_nom=100.0, efficiency=0.5, marginal_cost=1.0)
    n.export_to_netcdf(tmp_path / "more.nc")
    (tmp_path / "more.toml").write_text('network = "more.nc"\n[solver_options]\noutput_flag = false\nthreads = 1\n')
    other = config(grid={**config().grid, "network": tmp_path / "more.toml"})
    with pytest.raises(ValueError, match="another network or config"):
        Basin(other, run="grid-other-restarted", days=6, restart=RUNS / "grid-other-state")


def test_a_restart_carries_unit_status(tmp_path):
    cfg = config(grid={"network": network(tmp_path, "uc", committable=("Frankfurt Gas", "Norway Gas")),
                       "basin_buses": ["Frankfurt"], "without_water": ["Frankfurt Wind"]})
    assert_restart_matches(cfg, "grid-uc")


# ---------- start-up refusals ----------
def problems(cfg) -> list[str]:
    from basinledger.driver import Basin
    found, _ = Basin.check(cfg)
    return found


def test_every_basin_generator_unmapped_is_listed():
    cfg = config(grid={"network": SYNTHETIC / "grid" / "meshed.toml", "basin_buses": ["Frankfurt", "Norway"],
                       "without_water": []})
    found = problems(cfg)
    for g in ("Frankfurt Wind", "Norway Wind", "Norway Gas"):
        assert any(f"generator {g!r}" in p and "isn't mapped to a plant user" in p for p in found), (g, found)
    assert not any("'Frankfurt Gas'" in p and "isn't mapped" in p for p in found)


@pytest.mark.parametrize(("change", "says"), [
    ({"campus": {"bus": "Atlantis"}}, "bus 'Atlantis' isn't a bus of the network"),
    ({"plant": {"generator": "Atlantis Gas"}}, "generator 'Atlantis Gas' isn't a generator of the network"),
    ({"plant": {"generator": "Norway Gas"}}, "is at bus Norway, not one of [grid] basin_buses"),
    ({"campus": {"bus": None}}, "user campus: reports electricity"),
    ({"plant": {"component": "basinledger.testing:SyntheticUser", "config": None}},
     "a plant takes its generation as an input"),
    ({"campus": {"bus": None, "generator": "Frankfurt Gas", "component": "basinledger.testing:SyntheticPlant",
                 "config": SYNTHETIC / "grid" / "plant.toml"}}, "is already mapped to campus"),
])
def test_a_map_that_cant_be_is_refused_by_name(change, says):
    found = problems(with_users(config(), **change))
    assert any(says in p for p in found), found


def test_the_network_must_be_on_the_runs_clock(tmp_path):
    other = network(tmp_path, "late", start="2010-01-02")
    found = problems(config(grid={**config().grid, "network": other}))
    assert any("the network's first snapshot is 2010-01-02 00:00:00" in p for p in found), found
    short = tmp_path / "w12.toml"
    short.write_text(f'network = "{(SYNTHETIC / "grid" / "meshed.nc").as_posix()}"\nwindow_hours = 12\n')  # TOML: no backslashes
    found = problems(config(grid={**config().grid, "network": short}))
    assert any("window_hours is 12" in p for p in found), found
    from basinledger.driver import Basin
    with pytest.raises(ValueError, match="cover 60 days; the run needs 61"):
        Basin(config(), run="grid-too-long", days=61)


def test_without_water_is_checked():
    found = problems(config(grid={**config().grid, "without_water": ["Frankfurt Wind", "Frankfurt Gas", "Elsewhere"]}))
    assert any("without_water 'Elsewhere' isn't a generator" in p for p in found), found
    assert any("without_water 'Frankfurt Gas' is mapped to plant user plant" in p for p in found), found


def test_the_config_refuses_a_map_without_a_grid(tmp_path):
    text = (SYNTHETIC / "grid_alone.toml").read_text()
    head, _, rest = text.partition("[grid]")
    users = rest[rest.index("[[users]]"):]
    p = SYNTHETIC / "_no_grid.toml"
    try:
        p.write_text(head + users)
        with pytest.raises(ValueError, match=r"name a bus or a generator, which needs a \[grid\]"):
            C.load(p)
        p.write_text(text.replace('basin_buses = ["Frankfurt"]\n', ""))
        with pytest.raises(ValueError, match="basin_buses names the buses inside the basin"):
            C.load(p)
        p.write_text(text.replace('without_water = ["Frankfurt Wind"]', 'without_water = ["Frankfurt Wind"]\n'
                                  'buses = ["London"]'))
        with pytest.raises(ValueError, match=r"\[grid\] takes network"):
            C.load(p)
    finally:
        p.unlink(missing_ok=True)


def test_a_run_without_users_leaves_the_grid_out():
    from basinledger.driver import Basin
    with pytest.warns(Warning, match=r"\[grid\] is left out of a run without its water users"):
        b = Basin(config(), run="grid-no-users", users=False, days=2)
    try:
        assert b.grid is None
        b.run()
    finally:
        b.finalize()


# ---------- with SWAT+ ----------
@pytest.mark.slow
def test_a_plant_on_swatplus_takes_and_returns_its_water_on_the_reach(swatplus):
    """The plant's intake is a SWAT+ place of use and its return a point source on Osu_1hru's channel: each day's
    request is its withdrawal; its return leaves the next day scaled by what the intake delivered, with its heat; a
    day the channel was short is listed in the summary."""
    b, out = run(config("grid.toml"), "grid-swatplus")
    t = table(b)
    intake, outfall = "route:swat:place_of_use:plant_intake:", "route:swat:point_source:plant_outfall:"
    assert np.allclose(t[intake + "requested"], t["user:plant:withdrawal"], rtol=1e-12)
    assert np.allclose(t[intake + "requested"], t[intake + "delivered"] + t[intake + "shortfall"], rtol=1e-6)
    share = t["user:plant:delivered_share"]
    sent = t[outfall + "requested"][1:]
    assert np.allclose(sent, (t["user:plant:return"] * share)[:-1], rtol=1e-9)
    with_heat = t[outfall + "heat_m3"][1:] > 0
    assert np.allclose((t[outfall + "heat_m3C"][1:] / t[outfall + "heat_m3"][1:])[with_heat], 26.0, rtol=1e-12)
    import json
    short = json.loads((out / "summary.json").read_text())["grid"]["plants_short_of_water_days"]
    assert short.get("plant") == [int(i) for i in np.flatnonzero(t["user:plant:unmet"] > 0)]


@pytest.mark.slow
def test_a_plant_short_of_water_makes_its_share_and_every_tie_closes(swatplus):
    """Predicted: on a day Osu_1hru's channel can't give the plant all it asks, the plant's day scales by the share
    delivered, its electricity, fuel and heat with its water (as any user's day does), and the rest of its dispatch is
    booked as water_short, part of not_made, so the grid's generation still closes on what was made. Its water per
    MWh stays what its own outputs give, and its latent and sensible heat stay tied to the water it got."""
    b, _ = run(config("grid.toml"), "grid-swatplus-short")
    t = table(b)
    f = t["user:plant:delivered_share"]
    short = np.flatnonzero(f < 0.99)             # SWAT+'s float32 leaves a full day's share at 1 to about 1e-7
    full = np.flatnonzero((f > 1 - 1e-6) & (t["heat:plant:electricity"] > 0))
    assert len(short) >= 2 and len(full) >= 2   # the channel runs short on some days and not others
    assert (f[short] < 0.01).any() and ((f[short] > 0.1) & (f[short] < 0.9)).any()  # nearly none, and part
    g, k = "grid:plant:plant:", "heat:plant:"
    made, ws = t[k + "electricity"], t[g + "water_short"]
    # what the plant made and what it lacked water for add up to its dispatch less what it couldn't make anyway
    assert np.allclose(t[g + "generation"], made + ws + t[g + "curtailed"] + t[g + "derated"] + t[g + "unserved"],
                       rtol=1e-12)
    assert np.all(ws[full] <= 1e-6 * made[full]) and np.all(ws[short] > 0)
    assert np.allclose(made[short], (f * (made + ws))[short], rtol=1e-9)
    # the grid's generation is what was made by carrier plus all that wasn't
    assert np.allclose(t["grid:generation"], t["grid:electricity:gas"] + t["grid:electricity:wind"]
                       + t["grid:not_made"], rtol=1e-9)
    assert np.allclose(t["grid:not_made"], ws + t[g + "derated"] + t[g + "curtailed"] + t[g + "unserved"],
                       rtol=1e-12)
    # water per MWh made is the plant's own, short day or not
    per = t["user:plant:consumption_met"][made > 0] / made[made > 0]
    assert np.allclose(per, per[0], rtol=1e-9)
    # heat closes on the fuel, latent heat on the water evaporated, sensible heat on the return the reach gets next day
    parts = sum(t[k + x] for x in ("electricity", "sensible_to_water", "latent_to_water", "to_air", "stack"))
    assert np.allclose(t[k + "fuel"], parts, rtol=1e-12)
    l20 = (2.501 - 0.002361 * 20.0) * 1e6
    assert np.allclose(t[k + "latent_to_water"], t["user:plant:consumption_met"] * RHO * l20 / J_PER_MWH, rtol=1e-9)
    out = "route:swat:point_source:plant_outfall:"
    heat, vol = np.nan_to_num(t[out + "heat_m3C"][1:]), t[out + "requested"][1:]
    assert np.allclose(t[k + "sensible_to_water"][:-1], RHO * CP * (heat - vol * 20.0) / J_PER_MWH, rtol=1e-9,
                       atol=1e-15)


@pytest.mark.slow
def test_a_restart_on_swatplus_continues_to_the_byte(swatplus):
    assert_restart_matches(config("grid.toml"), "grid-swatplus", n=10, k=4)


# ---------- the real plants: GasPlantBmi (released) and ThermalPlantBmi (where installed) ----------
GAS_INPUTS = {"atmosphere_bottom_air__temperature": 25.0,                    # [A] a warm, humid hour, every hour
              "atmosphere_bottom_air_water~vapor__relative_saturation": 60.0}


@pytest.mark.skipif(importlib.util.find_spec("waterledger_models.gas") is None,
                    reason="waterledger-models without GasPlantBmi (3.25.0 has it)")
def test_on_site_gas_is_a_gas_plant_user_at_the_campus_bus(tmp_path):
    """On-site gas (docs/power-and-grid.md, Gas): a generator at the campus's bus, mapped to waterledger-models'
    GasPlantBmi as a plant user. Its fuel is the plant's own, booked once: the per-generator file and the carrier's
    total take it, and the network's efficiency is used for no generator that has a plant user. Stepping GasPlantBmi
    alone through the same hours gives the same fuel and water: Basin Ledger passes them through."""
    pytest.importorskip("yaml")
    from waterledger_models.gas.bmi import GasPlantBmi
    n = build_network.build(days=build_network.DAYS)
    n.add("Generator", "London Gas", bus="London", carrier="gas", p_nom=100.0, efficiency=0.5, marginal_cost=1.0)
    nc = tmp_path / "onsite.nc"
    n.export_to_netcdf(nc)
    (tmp_path / "onsite.toml").write_text(f'network = "{nc.name}"\n[solver_options]\noutput_flag = false\n'
                                          'threads = 1\n')
    (tmp_path / "gas.yaml").write_text("technology: cc\ndesign: towers\nunits: 2\nunit_mw: 50\n"
                                       "time_step: 3600\nend_time: 31536000\n")
    onsite = C.UserConfig(name="onsite", component="waterledger_models.gas.bmi:GasPlantBmi",
                          config=tmp_path / "gas.yaml", withdrawal="offsite:utility", returns="outfall:sewer",
                          inputs=dict(GAS_INPUTS), generator="London Gas")
    cfg = config(grid={"network": tmp_path / "onsite.toml", "basin_buses": ["Frankfurt", "London"],
                       "without_water": ["Frankfurt Wind"]})
    cfg = dataclasses.replace(cfg, users=[*cfg.users, onsite])
    b, out = run(cfg, "grid-onsite-gas", days=4)
    t = table(b)
    k = "heat:onsite:"
    assert t[k + "electricity"].sum() > 0 and t["user:onsite:withdrawal"].sum() > 0
    assert np.allclose(t[k + "fuel"], t[k + "electricity"] + t[k + "unsplit"], rtol=1e-12)
    assert np.allclose(t["grid:plant:onsite:generation"], t[k + "electricity"] + t["grid:plant:onsite:unserved"],
                       rtol=1e-12)
    rows = [r for r in csv.DictReader(open(out / "grid_generators.csv")) if r["generator"] == "London Gas"]
    assert [r["plant_user"] for r in rows] == ["onsite"] * 4
    assert np.allclose([float(r["fuel_MWh"]) for r in rows], t[k + "fuel"], rtol=1e-12)
    assert not np.allclose([float(r["fuel_MWh"]) for r in rows],
                           [float(r["dispatched_MWh"]) / 0.5 for r in rows], rtol=1e-3)  # not the network's
    # GasPlantBmi alone, through the hours the grid dispatched it
    g = GasPlantBmi()
    g.initialize(str(tmp_path / "gas.yaml"))
    for name, v in GAS_INPUTS.items():
        g.set_value(name, np.array([v]))
    fuel, water = np.zeros(4), np.zeros(4)
    buf = np.zeros(1)
    for d, day in enumerate(b.grid.dispatch["onsite"]):
        for mw in day:
            g.set_value("power_plant__electric_power_demand", np.array([mw]))
            g.update()
            fuel[d] += g.get_value("water_user__fuel_power", buf)[0] / 1.0
            water[d] += g.get_value("water_user_water__withdrawal_volume_flux", buf)[0] * 3600.0
    assert np.allclose(t[k + "fuel"], fuel, rtol=1e-12)
    assert np.allclose(t["user:onsite:withdrawal"], water, rtol=1e-12)


# ---------- the real plant, where it is installed ----------
@pytest.mark.skipif(importlib.util.find_spec("waterledger_models.thermal") is None,
                    reason="waterledger-models' ThermalPlantBmi isn't installed (unreleased: design 0026)")
def test_thermal_plant_bmi_plugs_in(tmp_path):
    """ThermalPlantBmi (waterledger-models, design 0026) as the plant, through the same maps and ties."""
    pytest.importorskip("yaml")
    (tmp_path / "plant.yaml").write_text(
        f"technology: cc\nfuel: gas\ncooling: tower\ncapacity_mw: {P_NOM}\ntime_step: 3600\nend_time: 31536000\n")
    cfg = with_users(config(), plant={"component": "waterledger_models.thermal.bmi:ThermalPlantBmi",
                                      "config": tmp_path / "plant.yaml"})
    b, _ = run(cfg, "grid-thermal", days=3)
    t = table(b)
    assert t["heat:plant:fuel"].sum() > t["heat:plant:electricity"].sum() > 0
    assert t["heat:plant:latent_to_water"].sum() > 0 and t["user:plant:withdrawal"].sum() > 0


# ---------- a campus's condensate on its own route, its heat tie closed (Saline-Raisin, Dec 14) ----------
def test_a_campus_with_its_condensate_apart_closes_the_heat_tie(tmp_path):
    """CoolingWaterBmi with returns = {condensate: stream} (waterledger-models 3.33): its condensate to a stormwater
    outlet at its own temperature, its staff water to the sanitary outfall. The grid's sensible tie, on the whole
    return's heat above the intake, closes every day; the two routes carry the return's heat between them, the
    condensate's at CONDENSATE_C."""
    bmi = pytest.importorskip("waterledger_models.datacenter.bmi")
    if not hasattr(bmi, "RETURN_KINDS"):
        pytest.skip("waterledger-models without returns by destination (3.33)")
    from waterledger_models.datacenter import physics
    (tmp_path / "weather.csv").write_text("time,temperature,humidity,shortwave,cloud,wind,pressure\n" + "".join(
        f"2010-01-{1 + h // 24:02d}T{h % 24:02d}:00,{24 + 4 * np.sin(h / 4):.3f},75.0,0.0,0.5,3.0,98000.0\n"
        for h in range(24 * 4)))
    (tmp_path / "campus.yaml").write_text("design: dry\nit_capacity_mw: 100\nreturns: {condensate: stream}\n")
    (tmp_path / "run.toml").write_text(f"""name = "campus-condensate-apart"
[run]
folder = "run"
start = 2010-01-01
days = 3
[forcing]
campus = "weather.csv"
[grid]
network = "{(SYNTHETIC / 'grid' / 'meshed.toml').as_posix()}"
basin_buses = []
[[users]]
name = "campus"
component = "waterledger_models.datacenter.bmi:CoolingWaterBmi"
config = "campus.yaml"
withdrawal = "offsite:wells"
return = "outfall:sanitary"
stream_return = "outfall:stormwater"
forcing = {{source = "forcing", place = "campus"}}
variables = {{withdrawal = "data_center_cooling_water__withdrawal_volume_flux", consumption = "data_center_cooling_water__consumption_volume_flux", return = "data_center_cooling_water__return_volume_flux", gain = "data_center_cooling_water__condensate_volume_flux", power = "data_center__electric_power"}}
constituents = {{}}
bus = "London"
""")
    b, _ = run(C.load(tmp_path / "run.toml"), "grid-campus-condensate", days=3)
    t = table(b)
    k, s, r = "heat:campus:", "route:outfall:stormwater:", "route:outfall:sanitary:"
    np.testing.assert_allclose(t[k + "sensible_to_water"], t[k + "sensible_of_return"], rtol=1e-9, atol=1e-9)
    cond = t["user:campus:return_to:outfall:stormwater"]
    assert np.all(cond > 0)
    np.testing.assert_allclose(t[s + "heat_m3C"], physics.CONDENSATE_C * cond, rtol=1e-12)
    # the whole return's heat above the intake (15 C), from the two routes, is the component's sensible heat
    above = t[s + "heat_m3C"] + t[r + "heat_m3C"] - physics.INTAKE_C * t["user:campus:return"]
    np.testing.assert_allclose(above * 1000 * 4186 / 3.6e9, t[k + "sensible_to_water"], rtol=1e-9)

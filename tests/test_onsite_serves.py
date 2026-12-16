"""An on-site plant serving its campus first (``serves``; docs/power-and-grid.md, On-site plants serving their
campus): each hour its generator serves the campus's MW up to its capacity that hour, the grid serves the rest, and
the unit sells nothing to the grid unless ``export``. Its fuel and air are its own, from the MW it served, so AERMOD
carries them as any plant user's.

On the synthetic grid (grid_alone.toml) with an on-site unit at London, the campus's bus (``London Gas``, dear, so the
grid's dispatch alone would rarely run it), and the synthetic plant as its plant user [A]."""

from __future__ import annotations

import dataclasses
import shutil

import numpy as np
import pytest

from basinledger import config as C
from conftest import RUNS
from test_grid import SYNTHETIC, assert_restart_matches, build_network, run, table

pytest.importorskip("pypsa_bmi")

DAYS = 8
CAMPUS_MW = 50.0          # the synthetic campus (user.toml)
UNIT_MW = 60.0            # the on-site unit's p_nom [A]: more than the campus, so it serves all of it while it's up
DERATED_FROM, SHARE = 3, 0.5   # the plant's own availability from day 3, so it serves half its rating from day 4


def onsite_network(tmp_path, marginal_cost=500.0) -> object:
    n = build_network.build(days=build_network.DAYS)
    n.add("Generator", "London Gas", bus="London", carrier="gas", p_nom=UNIT_MW, efficiency=0.4,
          marginal_cost=marginal_cost)
    nc = tmp_path / "onsite.nc"
    n.export_to_netcdf(nc)
    toml = tmp_path / "onsite.toml"
    toml.write_text(f'network = "{nc.name}"\n[solver_options]\noutput_flag = false\nthreads = 1\n')
    return toml


def plant_toml(tmp_path, air=False):
    p = tmp_path / "onsite_plant.toml"
    p.write_text(f"capacity_mw = {UNIT_MW}\nefficiency = 0.4\nlatent_share = 0.00002\ncycles = 4\n"
                 f"blowdown_rise = 6.0\nderated_from_day = {DERATED_FROM}\nderated_share = {SHARE}\n"
                 + ("nox_kg_per_mwh_fuel = 0.1\nco2_kg_per_mwh_fuel = 200.0\n" if air else ""))
    return p


def config(tmp_path, serves="campus", marginal_cost=500.0, component="basinledger.testing:SyntheticPlant", air=False,
           name="grid_alone.toml", london_in_basin=True):
    cfg = C.load(SYNTHETIC / name)
    cfg.run_folder = RUNS
    grid = {**cfg.grid, "network": onsite_network(tmp_path, marginal_cost),
            "basin_buses": [*cfg.grid["basin_buses"], *(["London"] if london_in_basin else [])],
            "onsite": ["London Gas"]}
    onsite = C.UserConfig(name="onsite", component=component, config=plant_toml(tmp_path, air),
                          withdrawal="offsite:utility", returns="outfall:sewer", generator="London Gas",
                          serves=({"user": serves, "export": False} if isinstance(serves, str) else serves))
    return dataclasses.replace(cfg, grid=grid, users=[*cfg.users, onsite])


def _capture(mp):
    """Each window's load added at London (the campus's residual) and the on-site plant's served MW."""
    from basinledger.grid import GridSlot
    seen = {"residual": [], "served": []}
    window = GridSlot.window

    def wrapped(self, d, uses, L):
        out = window(self, d, uses, L)
        london = self.ids["bus"].index("London")
        seen["residual"].append(self.bmi.get_value_ptr("bus_electric_load__added_power").reshape(-1, 24)[london].copy())
        seen["served"].append(self._served["onsite"].copy())
        return out
    mp.setattr(GridSlot, "window", wrapped)
    return seen


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    seen = _capture(mp)
    try:
        b, out = run(config(tmp_path_factory.mktemp("serves")), "grid-onsite-serves", days=DAYS)
    finally:
        mp.undo()
    yield b, out, seen
    shutil.rmtree(RUNS / "grid-onsite-serves", ignore_errors=True)


def test_the_campus_is_served_by_its_plant_then_the_grid_every_hour(served):
    b, _, seen = served
    t = table(b)
    for d in range(DAYS):
        s, r = seen["served"][d], seen["residual"][d]
        assert np.allclose(s + r, CAMPUS_MW, rtol=0, atol=1e-9)              # every hour: plant + grid = campus
        cap = UNIT_MW * (SHARE if d > DERATED_FROM else 1.0)
        assert np.allclose(s, min(CAMPUS_MW, cap), rtol=0, atol=1e-9)
    assert np.allclose(t["grid:onsite:onsite:served"], [x.sum() for x in seen["served"]], rtol=1e-12)
    assert np.allclose(t["grid:onsite:campus:from_grid"], [x.sum() for x in seen["residual"]], rtol=1e-12)
    assert np.allclose(t["heat:campus:electricity"],
                       t["grid:onsite:onsite:served"] + t["grid:onsite:campus:from_grid"], rtol=1e-12)


def test_it_sells_nothing_to_the_grid_and_its_generation_is_what_it_served(served):
    b, _, _ = served
    t = table(b)
    assert np.all(t["grid:onsite:onsite:exported"] == 0)
    assert np.allclose(t["grid:plant:onsite:generation"], t["grid:onsite:onsite:served"], rtol=1e-12)
    assert np.allclose(b.grid.dispatch["onsite"], np.array(b.grid.dispatch["onsite"]).clip(0, CAMPUS_MW))


def test_the_energy_closes_every_day(served):
    """The run stops on any pair that doesn't close: these are what the grid's balance and the plant's books say."""
    b, _, _ = served
    t = table(b)
    assert np.allclose(t["grid:load:users"], t["heat:campus:electricity"], rtol=1e-12)   # the campus's own, gross
    assert np.allclose(t["heat:onsite:fuel"], t["heat:onsite:electricity"] + t["heat:onsite:sensible_to_water"]
                       + t["heat:onsite:latent_to_water"] + t["heat:onsite:to_air"] + t["heat:onsite:stack"], rtol=1e-9)
    assert t["heat:onsite:fuel"].sum() > 0


def test_without_serves_a_dear_unit_leaves_the_campus_on_the_grid(tmp_path):
    """The reason for the option: dispatched by price, the dear on-site unit leaves most of the campus on the grid."""
    b, _ = run(config(tmp_path, serves=None), "grid-onsite-priced", days=3)
    try:
        t = table(b)
        assert t["grid:plant:onsite:generation"].sum() < 0.5 * 3 * 24 * CAMPUS_MW   # well short of the campus
        assert not any(k.startswith("grid:onsite:") for k in t)
    finally:
        shutil.rmtree(RUNS / "grid-onsite-priced", ignore_errors=True)


def test_with_export_it_offers_only_whats_spare(tmp_path):
    """A cheap unit with export: it serves the campus first, and the grid may take the rest of its capacity."""
    b, _ = run(config(tmp_path, serves={"user": "campus", "export": True}, marginal_cost=0.0), "grid-onsite-export",
               days=3)
    try:
        t = table(b)
        assert np.allclose(t["grid:onsite:onsite:served"], 24 * CAMPUS_MW, rtol=1e-12)
        assert np.all(t["grid:onsite:onsite:exported"] > 0)
        assert np.all(t["grid:onsite:onsite:exported"] <= 24 * (UNIT_MW - CAMPUS_MW) + 1e-6)
        assert np.allclose(t["grid:plant:onsite:generation"],
                           t["grid:onsite:onsite:served"] + t["grid:onsite:onsite:exported"], rtol=1e-12)
    finally:
        shutil.rmtree(RUNS / "grid-onsite-export", ignore_errors=True)


def test_a_restart_carries_a_plant_serving_its_campus(tmp_path):
    assert_restart_matches(config(tmp_path), "grid-onsite-serves-restart", n=8, k=4)


@pytest.mark.parametrize("change, says", [
    ({"serves": {"user": "plant", "export": False}}, "'plant', which isn't a demand user"),
    ({"serves": {"user": "nobody", "export": False}}, "'nobody', which isn't a demand user"),
])
def test_a_plant_serving_something_else_is_refused(tmp_path, change, says):
    from basinledger.driver import Basin
    cfg = config(tmp_path)
    cfg = dataclasses.replace(cfg, users=[dataclasses.replace(u, **change) if u.name == "onsite" else u
                                          for u in cfg.users])
    with pytest.raises(ValueError, match=says):
        Basin(cfg, run="grid-onsite-refused", days=1).finalize()


def test_a_campus_at_another_bus_is_refused(tmp_path):
    from basinledger.driver import Basin
    cfg = config(tmp_path)
    cfg = dataclasses.replace(cfg, users=[dataclasses.replace(u, bus="Manchester") if u.name == "campus" else u
                                          for u in cfg.users])
    with pytest.raises(ValueError, match="serves a campus at its own bus"):
        Basin(cfg, run="grid-onsite-refused", days=1).finalize()


@pytest.mark.parametrize("u, says", [
    ({"name": "p", "generator": "G", "serves": 3}, "serves is a demand user's name"),
    ({"name": "p", "generator": "G", "serves": {"user": "c", "sell": True}}, "serves is a demand user's name"),
    ({"name": "p", "generator": "G", "serves": {"user": "c", "export": "yes"}}, "serves is a demand user's name"),
    ({"name": "p", "bus": "B", "serves": "c"}, "needs the on-site unit it runs"),
    ({"name": "p", "generator": "G", "serves": "p"}, "not itself"),
])
def test_serves_config_refusals(tmp_path, u, says):
    with pytest.raises(ValueError, match=says):
        C._serves(tmp_path / "x.toml", u)


def test_serves_config_forms(tmp_path):
    assert C._serves(tmp_path / "x.toml", {"name": "p", "generator": "G"}) is None
    assert C._serves(tmp_path / "x.toml", {"name": "p", "generator": "G", "serves": "c"}) == {"user": "c",
                                                                                               "export": False}
    assert C._serves(tmp_path / "x.toml", {"name": "p", "generator": "G",
                                           "serves": {"user": "c", "export": True}}) == {"user": "c", "export": True}


def _aermod_built() -> bool:
    try:
        import aermod_bmi  # noqa: F401
        from aermod_bmi.bmi import find_executable
        find_executable()
    except Exception:  # noqa: BLE001
        return False
    return True


@pytest.mark.skipif(not _aermod_built(), reason="no aermod-bmi with AERMOD built (aermod-bmi build)")
def test_aermod_carries_what_the_plant_serving_its_campus_booked(tmp_path):
    """grid_air.toml with the on-site plant (reporting its NOx) serving the campus: one stack its, the other the grid
    plant's. AERMOD emits what both booked each day, and the on-site plant's is its fuel for the MW it served."""
    cfg = config(tmp_path, component="basinledger.testing:SyntheticPlantWithAir", air=True, name="grid_air.toml")
    cfg = dataclasses.replace(cfg, aermod={**cfg.aermod, "sources": {"STK1": ("onsite", 1.0), "STK2": ("plant", 1.0)}})
    b, out = run(cfg, "grid-onsite-air", days=4)
    try:
        t = table(b)
        assert np.all(t["air:nox:booked"] > 0)
        assert np.allclose(t["air:nox:emitted"], t["air:nox:booked"], rtol=1e-9, atol=0)
        import csv
        rows = [r for r in csv.DictReader(open(out / "grid_generators.csv")) if r["generator"] == "London Gas"]
        assert np.allclose([float(r["nox_t"]) for r in rows], t["heat:onsite:fuel"] * 0.1 / 1000.0, rtol=1e-9)
        assert np.allclose(t["grid:plant:onsite:generation"], t["grid:onsite:onsite:served"], rtol=1e-12)
    finally:
        shutil.rmtree(RUNS / "grid-onsite-air", ignore_errors=True)


def test_an_onsite_unit_may_sit_at_a_bus_outside_the_basin(tmp_path):
    """A campus's own unit is the basin's wherever the network puts its bus (the Saline study's CTs at a regional SE
    Michigan bus): with London not a basin bus, it still runs, serves the campus, and its generation is the basin's."""
    b, out = run(config(tmp_path, london_in_basin=False), "grid-onsite-outside", days=3)
    try:
        t = table(b)
        assert "London" not in b.grid.basin
        assert np.allclose(t["grid:onsite:onsite:served"], 24 * CAMPUS_MW, rtol=1e-12)
        import csv
        rows = list(csv.DictReader(open(out / "grid_generators.csv")))
        basin = {r["generator"] for r in rows if r["basin"] == "1"}
        assert basin == {"London Gas", "Frankfurt Gas", "Frankfurt Wind"}   # its own unit, and Frankfurt's
        own = np.array([sum(float(r["electricity_MWh"]) for r in rows if r["day"] == str(d) and r["basin"] == "1")
                        for d in range(3)])
        assert np.allclose(t["grid:generation:basin"], own, rtol=1e-9)
        assert np.all(t["grid:generation:basin"] >= t["grid:plant:onsite:generation"])
    finally:
        shutil.rmtree(RUNS / "grid-onsite-outside", ignore_errors=True)


def test_a_mapped_unit_outside_the_basin_and_not_onsite_is_still_refused(tmp_path):
    from basinledger.driver import Basin
    cfg = config(tmp_path, london_in_basin=False)
    cfg = dataclasses.replace(cfg, grid={**cfg.grid, "onsite": []})
    with pytest.raises(ValueError, match="not one of \\[grid\\] basin_buses"):
        Basin(cfg, run="grid-onsite-refused", days=1).finalize()

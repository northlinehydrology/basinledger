"""Plants at links and fuel buses (Route 1, round 2): a sector network in PyPSA-USA's layout, where gas plants are
links from a state's gas bus to their electric bus (convert_generators_2_links). A plant user maps to such a link as
to a generator; the grid's balance is the electric buses'; each gas bus is booked as ``fuel:<bus>:`` and closes; a
campus's on-site gas plant draws on the same gas bus as the grid's plants and the heating. Runs the synthetic grid
alone (pypsa-bmi with stores and link ports, 0.2)."""
from __future__ import annotations

import csv
import dataclasses

import numpy as np
import pytest

from basinledger import config as C
from test_grid import assert_restart_matches, build_network, config, run, table

pypsa_bmi = pytest.importorskip("pypsa_bmi")
if not hasattr(pypsa_bmi.bmi, "link_ports"):
    pytest.skip("pypsa-bmi without stores and link ports (0.2)", allow_module_level=True)

DAYS = 7
GAS = build_network


def gas_network(tmp, onsite=True):
    nc = tmp / "gas.nc"
    GAS.add_gas(GAS.build(days=GAS.DAYS), onsite=onsite).export_to_netcdf(nc)
    toml = tmp / "gas.toml"
    toml.write_text(f'network = "{nc.name}"\n[solver_options]\noutput_flag = false\nthreads = 1\n')
    return toml


def gas_config(tmp, onsite=True):
    cfg = config(grid={"network": gas_network(tmp, onsite), "basin_buses": ["Frankfurt", "London"],
                       "without_water": ["Frankfurt Wind"]})
    if onsite:
        (tmp / "onsite.toml").write_text(f"capacity_mw = {GAS.ONSITE['p_nom']}\nefficiency = {GAS.ONSITE['efficiency']}\n"
                                         "latent_share = 0.00002\ncycles = 4\nblowdown_rise = 6.0\n")
        plant = next(u for u in cfg.users if u.name == "plant")
        onsite_user = dataclasses.replace(plant, name="onsite", config=tmp / "onsite.toml", generator="London Gas")
        cfg = dataclasses.replace(cfg, users=[*cfg.users, onsite_user])
    return cfg


def kept(cfg, name, days=DAYS):
    """Run, and keep what the network solved before it is finalized: link flows by port and loads (hour x object),
    and pypsa-bmi's balance at each carrier's buses by window."""
    from basinledger.driver import Basin
    b = Basin(cfg, run=name, days=days)
    try:
        b.run()
        out = b.write_outputs()
        n = b.grid.bmi.network
        net = {"p": {k: n.links_t[f"p{k}"].iloc[:24 * days].copy() for k in (0, 1, 2)},
               "loads": n.loads_t.p_set.iloc[:24 * days].copy(), "carriers": list(b.grid.bmi.carrier_windows)}
    finally:
        b.finalize()
    return b, out, net


@pytest.fixture(scope="module")
def gas(tmp_path_factory):
    return kept(gas_config(tmp_path_factory.mktemp("gas")), "grid-gas")


def daily(series):
    return series.to_numpy().reshape(DAYS, 24).sum(axis=1)


def test_the_electric_balance_closes_and_leaves_gas_out(gas):
    b, _, net = gas
    t = table(b)
    supply = t["grid:generation"] + t["grid:unserved"] + t["grid:storage:discharging"] + t["grid:links:in"]
    demand = (t["grid:load:network"] + t["grid:load:users"] + t["grid:losses"] + t["grid:storage:charging"]
              + t["grid:links:out"])
    assert np.allclose(supply, demand, rtol=1e-9, atol=1e-6)
    # pypsa-bmi's own balance at the electric buses, day by day
    for d, w in enumerate(net["carriers"]):
        el = {k: w["AC"][k] + w["DC"][k] for k in w["AC"]}
        assert t["grid:load:network"][d] + t["grid:load:users"][d] == pytest.approx(el["load"], rel=1e-9)
        assert t["grid:unserved"][d] == pytest.approx(el["unserved"], rel=1e-9, abs=1e-6)
    # the heating is the gas bus's load, not the grid's
    assert np.allclose(t["fuel:DE gas:load"], daily(net["loads"]["DE gas heating"]), rtol=1e-12)
    assert np.allclose(t["fuel:UK gas:load"], daily(net["loads"]["UK gas heating"]), rtol=1e-12)


def test_a_plant_at_a_link_is_dispatched_from_its_electric_port(gas):
    b, out, net = gas
    p = net["p"]
    for user, link in (("plant", "Frankfurt Gas"), ("onsite", "London Gas")):
        made = -p[1][link].to_numpy().reshape(DAYS, 24)
        assert np.allclose(np.array(b.grid.dispatch[user]), made, atol=1e-9)
    rows = [r for r in csv.DictReader(open(out / "grid_generators.csv")) if r["generator"] == "London Gas"]
    assert [r["plant_user"] for r in rows] == ["onsite"] * DAYS and {r["carrier"] for r in rows} == {"onsite gas"}
    assert {r["bus"] for r in rows} == {"London"}
    # CO2 at the link's CO2 port, over the plant user's own fuel
    t = table(b)
    for r in rows:
        assert float(r["co2_t"]) == pytest.approx(float(r["fuel_MWh"]) * GAS.CO2_PER_MWH_GAS, rel=1e-12)
    assert np.allclose(t["heat:onsite:fuel"], [float(r["fuel_MWh"]) for r in rows], rtol=1e-12)


def test_every_gas_bus_closes_and_the_campus_draws_on_it(gas):
    b, _, net = gas
    t = table(b)
    p = net["p"]
    for f, cs in b.grid.fuel_links.items():
        k = f"fuel:{f}:"
        sup = t[k + "generation"] + t[k + "unserved"] + t[k + "stores:discharging"] + sum(t[k + "in:" + c] for c in cs)
        dem = t[k + "load"] + t[k + "stores:charging"] + sum(t[k + "out:" + c] for c in cs)
        assert np.allclose(sup, dem, rtol=1e-9, atol=1e-6), f
    # what the plants burn is what they take from the gas bus
    assert np.allclose(t["fuel:DE gas:out:gas"], daily(p[0]["Frankfurt Gas"]), rtol=1e-12)
    assert np.allclose(t["fuel:UK gas:out:onsite gas"], daily(p[0]["London Gas"]), rtol=1e-12)
    assert t["fuel:UK gas:out:onsite gas"].sum() > 0
    # production and storage as PyPSA-USA lays them out: production comes in, storage gives on the cold day
    assert np.all(t["fuel:DE gas:in:gas production"] > 0)
    cold = 1
    assert t["fuel:UK gas:in:gas storage"][cold] > t["fuel:UK gas:in:gas storage"][0]


def test_the_campus_plant_takes_gas_from_the_rest(tmp_path, gas):
    """Without the on-site plant the same network's gas goes elsewhere: the grid's plants or the heating get what
    the campus burned, or the gas bus has more left. The with-and-without comparison is round 3's; this only shows
    the competition is there."""
    b = gas[0]
    w = table(b)
    bo, _ = run(gas_config(tmp_path, onsite=False), "grid-gas-no-onsite", days=DAYS)
    wo = table(bo)
    assert "fuel:UK gas:out:onsite gas" not in wo
    burned = w["fuel:UK gas:out:onsite gas"].sum()

    def total(t, part):
        return sum(v.sum() for k, v in t.items() if k.startswith("fuel:UK gas:" + part) and k != "fuel:UK gas:out:onsite gas")
    # where the campus's gas came from: more brought in, less taken out by the rest, or more gone short
    elsewhere = (total(w, "in:") - total(wo, "in:")) - (total(w, "out:") - total(wo, "out:")) \
        + (total(w, "unserved") - total(wo, "unserved")) + (total(w, "stores:dis") - total(wo, "stores:dis")) \
        - (total(w, "stores:charging") - total(wo, "stores:charging"))
    assert np.allclose(w["fuel:UK gas:load"], wo["fuel:UK gas:load"])     # the heating is the same
    assert burned > 0 and elsewhere == pytest.approx(burned, rel=1e-6)


def test_a_restart_on_the_gas_network_continues_to_the_byte(tmp_path):
    assert_restart_matches(gas_config(tmp_path), "grid-gas", n=6, k=2)


def test_a_user_on_a_gas_bus_is_refused(tmp_path):
    cfg = gas_config(tmp_path, onsite=False)
    users = [dataclasses.replace(u, bus="DE gas") if u.name == "campus" else u for u in cfg.users]
    with pytest.raises(ValueError, match="a gas bus"):
        run(dataclasses.replace(cfg, users=users), "grid-gas-bad", days=1)


def test_the_config_takes_the_carriers(tmp_path):
    toml = tmp_path / "c.toml"
    toml.write_text('[run]\nfolder = "r"\nstart = 2010-01-01\ndays = 1\n[grid]\nnetwork = "n.toml"\nbasin_buses = []\n'
                    'fuel_carriers = ["gas", "H2"]\nelectric_carriers = ["AC"]\n')
    g = C._grid(toml, tmp_path, {"grid": {"network": "n.toml", "basin_buses": [], "fuel_carriers": ["gas", "H2"],
                                          "electric_carriers": ["AC"]}}, [])
    assert g["fuel_carriers"] == ["gas", "H2"] and g["electric_carriers"] == ["AC"]

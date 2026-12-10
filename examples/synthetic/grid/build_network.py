"""The synthetic grid: PyPSA's own public example network ``ac_dc_meshed``, made fit for rolling-window dispatch and
put on the synthetic run's clock (``grid.toml``). For the engine's tests only: the places and numbers mean nothing.

    uv run python examples/synthetic/grid/build_network.py      # writes meshed.nc beside this file

The steps are pypsa-bmi's own test networks' (its ``tests/networks.py``), the way a study builds its network outside
Basin Ledger:

1. drop the CO2 cap (a global constraint over the whole horizon would apply to every window);
2. snapshot weightings to 1;
3. solve the example's own capacity expansion once and fix the capacities found;
4. tile its 10 hours of load and wind to ``DAYS`` x 24 hourly snapshots from the run's first day (Osu_1hru's
   2010-01-01), with a fixed factor per day on load and wind (``DAY_LOAD``, ``DAY_WIND``) so that days differ.

PyPSA (MIT license, https://github.com/PyPSA/PyPSA) ships the example; ``pypsa.examples`` fetches it once to its cache.
Every number not from the example is set here and labelled [A].
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pypsa

HERE = Path(__file__).resolve().parent
START = "2010-01-01"   # the synthetic run's first day (Osu_1hru's time.sim)
DAYS = 60              # longer than any test runs
SOLVER_OPTIONS = {"output_flag": False, "threads": 1}
# [A] day-to-day factors, so the tiled days differ (pypsa-bmi's test networks' own)
DAY_LOAD = (1.00, 0.90, 1.15, 0.95, 1.05, 0.85, 1.10)
DAY_WIND = (1.00, 0.30, 1.40, 0.70, 1.20, 0.10, 0.90)


def build(days: int = DAYS, start: str = START, example: str = "ac_dc_meshed",
          committable: tuple[str, ...] = ()) -> pypsa.Network:
    """``example``: ``ac_dc_meshed`` (no storage) or ``storage_hvdc`` (storage units, for the tests' restarts).
    ``committable``: generators put under unit commitment [A] (minimum load 30 %, up and down at least 5 h, ramp
    limits of half their capacity an hour, on long enough before the start to stop at once), for the tests' restarts
    carrying unit status."""
    for name in ("pypsa", "linopy", "highspy"):
        logging.getLogger(name).setLevel(logging.ERROR)
    n = getattr(pypsa.examples, example)()
    n.remove("GlobalConstraint", n.global_constraints.index)
    n.snapshot_weightings.loc[:, :] = 1.0
    if not n.storage_units.empty:
        n.storage_units["cyclic_state_of_charge"] = False
    status, _ = n.optimize(solver_name="highs", solver_options=SOLVER_OPTIONS, include_objective_constant=False)
    if status != "ok":
        raise RuntimeError(f"the example's capacity expansion didn't solve: {status}")
    n.optimize.fix_optimal_capacities()
    n.model.solver_model = None
    old = n.snapshots
    k = len(old)
    new = pd.date_range(start, periods=24 * days, freq="h")
    pos = np.arange(len(new)) % k
    day = np.arange(len(new)) // 24
    load_f = np.array(DAY_LOAD)[day % len(DAY_LOAD)][:, None]
    wind_f = np.array(DAY_WIND)[day % len(DAY_WIND)][:, None]
    series = {}
    for c in n.components:
        for attr, df in list(c.dynamic.items()):
            if df.empty:
                continue
            if attr in ("p", "q", "p0", "p1", "q0", "q1", "state_of_charge", "p_store", "p_dispatch", "spill",
                        "marginal_price", "status", "start_up", "shut_down", "v_ang", "mu_upper", "mu_lower", "e"):
                c.dynamic[attr] = df.iloc[:0, :0]   # the expansion's results, not inputs
                continue
            v = df.to_numpy()[pos]
            if (c.name, attr) == ("Load", "p_set"):
                v = v * load_f
            elif (c.name, attr) == ("Generator", "p_max_pu"):
                v = np.clip(v * wind_f, 0.0, 1.0)
            series[(c.name, attr)] = pd.DataFrame(v, index=new, columns=df.columns)
    n.set_snapshots(new)
    for (comp, attr), df in series.items():
        n.c[comp].dynamic[attr] = df
    for g in committable:
        n.generators.loc[g, ["committable", "p_min_pu", "min_up_time", "min_down_time", "up_time_before",
                             "ramp_limit_up", "ramp_limit_down"]] = [True, 0.3, 5, 5, 5, 0.5, 0.5]
    return n


# [A] A gas sector in PyPSA-USA's layout (its build_natural_gas.py and add_sectors.py), for the tests of plants at links
# and fuel buses: a gas bus per region, production as a link from a production bus whose store counts the gas drawn,
# a pipeline, underground storage on its own bus with injection and withdrawal links, heating load on the gas buses,
# and gas plants as links from their gas bus to their electric bus whose second port sends CO2 to a CO2 bus. Every
# number is set here, and none comes from data.
GAS_PRODUCTION = {"DE": 14000.0, "UK": 2500.0}   # MW of gas
GAS_PRICE = {"DE": 1.5, "UK": 2.0}               # a MWh of gas drawn
GAS_HEATING = {"DE": 3000.0, "UK": 2000.0}       # MW of gas
GAS_HEATING_DAY = (1.0, 2.5, 1.2, 1.0, 0.9, 1.0, 1.1)   # by day of the week, like DAY_LOAD: the second day is cold
GAS_PIPELINE = (3000.0, 0.99)                    # MW and efficiency, DE to UK
GAS_STORAGE = {"e_nom": 100_000.0, "e_initial": 60_000.0, "e_min_pu": 0.2, "standing_loss": 1e-5,
               "charge": 1000.0, "discharge": 2500.0}   # UK, MWh and MW
CO2_PER_MWH_GAS = 0.24                           # t a MWh of gas, the example's gas carrier
ONSITE = {"bus": "London", "p_nom": 300.0, "efficiency": 0.5}   # MW of electricity: a campus's own gas plant


def add_gas(n: pypsa.Network, onsite: bool = True) -> pypsa.Network:
    """The network with a gas sector in PyPSA-USA's layout (see the numbers above). Frankfurt Gas becomes a link from
    the DE gas bus; ``onsite`` adds a campus's gas plant at London ("London Gas", carrier "onsite gas") on the UK gas
    bus, so it competes with Frankfurt's plant and the heating for gas."""
    for c in ("gas production", "gas storage", "gas pipeline", "co2", "onsite gas"):
        if c not in n.carriers.index:
            n.add("Carrier", c)
    n.add("Bus", "co2 atmosphere", carrier="co2")
    n.add("Store", "co2 atmosphere", bus="co2 atmosphere", carrier="co2", e_nom=1e12)
    day = np.arange(len(n.snapshots)) // 24
    where = {"DE": "Frankfurt", "UK": "Manchester"}
    for r, el in where.items():
        x, y = n.buses.loc[el, ["x", "y"]]
        n.add("Bus", f"{r} gas", carrier="gas", x=x, y=y)
        n.add("Bus", f"{r} gas production", carrier="gas production", x=x, y=y)
        n.add("Store", f"{r} gas production", bus=f"{r} gas production", carrier="gas production", e_nom=1e12,
              e_min_pu=-1.0, e_max_pu=0.0)
        n.add("Link", f"{r} gas production", bus0=f"{r} gas production", bus1=f"{r} gas", carrier="gas production",
              p_nom=GAS_PRODUCTION[r], marginal_cost=GAS_PRICE[r])
        heat = GAS_HEATING[r] * np.array(GAS_HEATING_DAY)[day % len(GAS_HEATING_DAY)]
        n.add("Load", f"{r} gas heating", bus=f"{r} gas", carrier="gas", p_set=pd.Series(heat, index=n.snapshots))
    n.add("Link", "DE UK pipeline", bus0="DE gas", bus1="UK gas", carrier="gas pipeline", p_nom=GAS_PIPELINE[0],
          efficiency=GAS_PIPELINE[1])
    g = GAS_STORAGE
    n.add("Bus", "UK gas storage", carrier="gas storage")
    n.add("Store", "UK gas storage", bus="UK gas storage", carrier="gas storage", e_nom=g["e_nom"],
          e_initial=g["e_initial"], e_min_pu=g["e_min_pu"], standing_loss=g["standing_loss"])
    n.add("Link", "UK charge gas storage", bus0="UK gas", bus1="UK gas storage", carrier="gas storage",
          p_nom=g["charge"])
    n.add("Link", "UK discharge gas storage", bus0="UK gas storage", bus1="UK gas", carrier="gas storage",
          p_nom=g["discharge"])
    plants = {"Frankfurt Gas": "DE", "Manchester Gas": "UK", "Norway Gas": "DE"}
    for name, r in plants.items():
        row = n.generators.loc[name]
        if row.p_nom > 0:   # as convert_generators_2_links: rated on the gas it takes
            n.add("Link", f"{name} link", bus0=f"{r} gas", bus1=row.bus, bus2="co2 atmosphere", carrier="gas",
                  p_nom=row.p_nom / row.efficiency, efficiency=row.efficiency, efficiency2=CO2_PER_MWH_GAS)
        n.remove("Generator", name)
    keep = {f"{x} link": x for x in plants}                              # the plant keeps its name
    n.links.index = n.links.index.map(lambda x: keep.get(x, x))   # (map keeps the index's name)
    n.carriers.loc["gas", "co2_emissions"] = 0.0    # its CO2 goes to the CO2 bus
    if onsite:
        o = ONSITE
        n.add("Link", "London Gas", bus0="UK gas", bus1=o["bus"], bus2="co2 atmosphere", carrier="onsite gas",
              p_nom=o["p_nom"] / o["efficiency"], efficiency=o["efficiency"], efficiency2=CO2_PER_MWH_GAS,
              marginal_cost=0.5)
    return n


if __name__ == "__main__":
    # python build_network.py [out.nc]: the electric network (meshed.nc); with --gas, its gas sector and the campus's
    # on-site gas plant too (gas.nc, for grid_gas.toml and scenarios/campus_gas.toml)
    gas = "--gas" in sys.argv
    args = [a for a in sys.argv[1:] if a != "--gas"]
    out = Path(args[0]) if args else HERE / ("gas.nc" if gas else "meshed.nc")
    (add_gas(build()) if gas else build()).export_to_netcdf(out)
    print(out)

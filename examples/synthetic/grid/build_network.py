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


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "meshed.nc"
    build().export_to_netcdf(out)
    print(out)

# Round 2 (Route 1): plants at links, the campus's gas, gas booked by state

Working note for the branch `gas-links` (off `grid-air`, PR #85). Remove it before the PR.

## Scope, fixed Dec 9, 2026

- A plant user may map to a pypsa-bmi Link as well as a Generator. PyPSA-USA's gas plants are links from
  "{ST} gas" to the electric bus, with bus2 the CO2 bus. Read power as -p1, fuel as p0 and CO2 as -p2.
- The campus's on-site gas plant is its own link from its state's gas bus to the campus's electric bus.
- Gas booked by state, every day, from pypsa-bmi's `carrier_balance["gas"]` and the link flows: drawn (production
  links' p0), unserved (shedding at the gas buses) and storage drawn.
- Tests on pypsa-bmi's `tests/networks.py` `gas_sector` (pypsa-bmi main b28064c).
- Out of scope: freeze-off data, heating from the study's own weather, a campus lateral, and the with/without
  comparison (round 3).

## Where the generator-only assumption lives (src/basinledger/grid.py, as of df22974)

- `__init__`, about lines 200-250: `gens = self.ids["generator"]`; `gen_bus`, `carrier`, `co2`, `rates` and
  `efficiency` from `n.generators`; `basin_generators`; the rule that a basin generator must be mapped or listed
  under `without_water`.
- `_add_plant` (about line 283): `u.generator` must be in `gens`; `index` is the generator's row.
- About line 440: dispatch read from `generator__electric_power` times `n.generators.sign`.
- `close_day`, `write_generators` (about line 577) and restart (about line 637): per-generator arrays.

## Proposed approach (not built)

Make a "plant unit" list: every generator, plus every link whose bus1 is an electric bus (AC or DC) and whose
bus0 has a fuel carrier (gas). Give each unit its bus, carrier, efficiency (the link's) and rates. Read its
dispatch from `generator__electric_power`, or for a link from `link_bus1__active_power_flow` negated, and its fuel
from p0, not dispatch / efficiency. A user maps with `generator = "..."` for either kind (or a new `link = "..."`;
decide). Keep the per-generator outputs' column names stable for networks without plant links.

Gas by state: buses with carrier "gas" are grouped by the name's state prefix ("{ST} gas"). Book these each day:

- `gas:drawn:<ST>`: the production links' p0, links from "{ST} gas production";
- `gas:unserved:<ST>`: `bus__unserved_power` at "{ST} gas";
- `gas:storage:<ST>`: storage links' net flow.

Before building, check these on a real PyPSA-USA sector network.

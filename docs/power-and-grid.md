# Power and the grid: PyPSA, thermal plants and the water models (proposed Dec 3, 2026)

Status: round P3, the grid slot, built (Dec 5, 2026; "3. Basin Ledger: a grid slot", As built), released in 0.33.0. T1 is
released in 0.30.0, P1 is `pypsa-bmi` 0.1.1, and P2 (`ThermalPlantBmi`) waits on the model 1.18 runs. P4 to P6 are
proposed. Decisions are marked **[decide]**; assumptions are marked [A].

## The aim

Link water and power both ways at basin scale, in the same run as SWAT+, MODFLOW 6 and SWMM:

- **Users to the grid.** A campus's hourly electricity becomes load at a point on the grid.
- **Grid to plants.** Dispatch with transmission limits decides which plants in the basin run, and how hard.
- **Plants to water.** Each running plant withdraws, consumes and returns water, with heat, to a reach, a well or a
  sewer.
- **Water to plants.** Warm or low water derates plants, and that changes the next dispatch.

Later, the same run checks a joint water–power optimization, which works as an outer loop (see below).

Three pieces make this:
- `pypsa-bmi`, a faithful wrapper of a PyPSA network;
- a thermal plant water user;
- a grid slot in Basin Ledger.

The models stay whole, and the links live in the driver (principles 4 and 8).

## What exists

- **Users report electricity.** The water-user interface has `water_user__electric_power` (MW), and the ledger sums
  it to MWh each day (`users.py`, design.md).
- **A tier-1 grid component.** waterledger-models has one (Water Ledger design 0008): hourly MW in, power-plant
  water out, as a BMI. It uses balancing-authority average and marginal factors, with no network.
- **Gas plants as a water user type** (Water Ledger design 0014).
- **Stream temperature** is a reach heat balance with users' returns carrying their heat (`temperature.py`). It runs
  **after** a coupled run, from SWAT+'s printed outputs.
- **SWMM sites** carry a stated outfall temperature (0.27.0). A runoff-temperature component is designed, not built.
- **Slots and a fixed day order** (`components-and-links.md`).

## 1. `pypsa-bmi`: a faithful wrapper

This is its own public repository, a peer of swatplus-bmi and epaswmm-bmi. The name was free on PyPI on Dec 3, 2026,
and a search of GitHub found no BMI for PyPSA.

PyPSA is a framework, not a fixed model, and it optimizes a window of hours at once rather than stepping. So the
wrapper is a **rolling-window dispatch component**: each `update()` solves the next window of a network built
elsewhere.

**Initialize.**
- A PyPSA network file (netCDF) whose capacities are fixed: no expansion inside the window.
- A config: window length (default 24 hourly snapshots), look-ahead overlap (default 24 h) [A], and solver (HiGHS by
  default, open).
- Load shedding as high-cost generators at every bus, so every window solves. Unserved energy is an output and is
  never hidden.

**Update.**
- Solve the window's snapshots with `n.optimize(snapshots=...)`, keep the first 24 hours, and discard the look-ahead.
- Carry the storage state of charge, and unit status where unit commitment is on, into the next window.
- One step is one window. Time units are hours.

**Variables.** Window arrays are entity × hour, on rank-2 grids (entity index × hour of the window), decided Dec 4, 2026. The
alternative is hourly steps that solve when a new window starts, which would need the window's inputs before its
first hour anyway.

| Variable | Direction | Units | Shape |
|---|---|---|---|
| `bus_electric_load__added_power` | in | MW | bus × hour: load on top of the network's own (campuses) |
| `generator__available_capacity_fraction` | in | 1 | generator × hour: multiplies the generator's `p_max_pu` (derating) |
| `line__capacity_fraction` | in, optional | 1 | line × hour |
| `generator__electric_power` | out | MW | generator × hour |
| `bus__unserved_power` | out | MW | bus × hour |
| `line__active_power_flow` | out | MW | line × hour |
| `storage__state_of_charge` | out | MWh | storage × hour |
| `bus__marginal_price` | out | $ MWh-1 | bus × hour |

Generators, buses and lines are also exposed as points grids with coordinates (lines at their midpoints), so maps can
be checked.

**Checks.**
- Every window's energy balance closes: generation + unserved = load + losses + storage charging, to solver
  tolerance. A test holds it.
- bmi-tester passes.
- Tests use PyPSA's own public example networks. CI runs on Linux, macOS and Windows.

The wrapper knows nothing about water.

## 2. A thermal plant water user

This goes in waterledger-models, extending design 0014's gas plant type to the thermal fleet:
- types: steam (coal, nuclear, gas-fired steam), combined cycle, combustion turbines, engines;
- cooling: once-through, recirculating towers, ponds, dry.

It is a water user like any other: withdrawal + gain = consumption + return + d(storage)/dt, every step. It adds one
thing: **its generation is set from outside.**

| Variable | Direction | Units |
|---|---|---|
| `power_plant__electric_power` | in | MW, hourly, set from the grid's dispatch |
| `power_plant_intake_water__volume_flow_rate` | in | m3 s-1, the reach's flow at the intake |
| `power_plant_intake_water__temperature` | in | degC |
| air temperature, humidity | in | from the run's forcing |
| withdrawal, consumption, return, return temperature | out | the water-user roles |
| `power_plant__available_capacity_fraction` | out | 1, for the next window |

**Heat.** Heat rejected to cooling is generation × (1/efficiency − 1), less the share lost up the stack [A].
- Once-through cooling puts it into the return as a temperature rise.
- Towers evaporate most of it.
- Dry cooling sends it to the air and takes a capacity penalty on hot days.

**Derating.** Available capacity falls with intake temperature and with low flow (van Vliet and others 2012; Miara
and others 2017; the curves design 0008 part 3 uses). It also falls with a permit limit on discharge temperature [A].
A curtailment is reported as its own output and never folded into "available".

**One set of factors.** The plant's per-MWh water at design conditions must match the factors the tier-1 grid
component uses, so tier 1 and tier 2 agree when the network doesn't bind and the water isn't warm. A test holds it.

**Energy balance.** Every step, the plant's fuel heat equals its electricity plus heat to water (sensible and latent),
heat to air and stack losses. Its evaporation and return heat match those terms (see the heat ledger). A test holds
it.

**Plants outside the basin** are dispatched by the network but not linked to water. Their water is booked at the
tier-1 factors to `offsite:` [A], so the run still says where the water for its power went.

## 3. Basin Ledger: a grid slot

A fifth slot, holding zero or one network:

| Slot | Models | Config block |
|---|---|---|
| grid | a PyPSA network through `pypsa-bmi` | `[grid]` |

**Maps** (in config, checked at start-up):
- each demand user to a bus (`bus = "..."`);
- each plant user to a generator (`generator = "..."`), its intake (a SWAT+ place of use, a MODFLOW 6 well, a utility)
  and its return (a SWAT+ point source, a SWMM node, `outfall:`);
- every basin generator in the network not mapped to a plant user is listed by `basinledger check`, so a plant inside
  the basin can't run without its water.

**Day order with a grid:**
1. rules;
2. **demand users** (campuses and other users). Their hourly electricity is kept for the day, not only its sum;
3. **grid**: the day's window, with the demand users' hourly power at their buses and each plant's availability from
   yesterday's water;
4. **dispatched users** (plants), with generation set from the grid's output;
5. utilities;
6. yesterday's exchange as routes;
7. sites;
8. the surface model;
9. MODFLOW 6;
10. **stream temperature, moved into the day** (below);
11. outputs;
12. the ledger's checks.

Users now step in two passes, demand then dispatched. A user is dispatched when it maps to a generator.

**The lag.** Derating uses yesterday's reach flow and temperature: an explicit one-day lag [A]. In a warming spell it
overstates a plant's availability for a day. Iterating within the day (solve, plants, temperature, derate, solve
again), the way MODFLOW 6's XMI loop settles the exchange, is added only if a test shows the lag changes a finding.
Predict the direction first.

**Stream temperature in the loop (decided by Andrew, Dec 3, 2026: move it into the day now, as round T1, before
the grid slot).** Today `temperature.py` runs after the run and reads SWAT+'s printed `channel_sd_day` and
`lsunit_wb`. Derating from water temperature needs it each day from values in memory.

Why not derate from air temperature first: air temperature can't tell a cold, groundwater-fed reach from a warm, slow
one. That difference is the study's core case, so air-only derating would be wrong exactly where it matters, and it
would be thrown away later.

What T1 takes:
- **swatplus-bmi, a minor release.** Three read-only HRU outputs from SWAT+'s daily HRU water balance (`hwb_d`):
  surface runoff (`surq_gen`), lateral flow (`latq`) and snowmelt (`snomlt`). These are the terms the heat balance now
  reads from `lsunit_wb`, and they sit beside the percolation and ET the wrapper already reads. Channel inflow and
  outflow and the weather records are already exposed. The wrapper stays faithful.
- **Basin Ledger.**
  - A daily stepper around the existing `reach_heat_balance`, run after MODFLOW 6 each day. It keeps the 2-, 5- and
    10-day air temperature history `ch_temp`'s lags need, and takes the routing units' membership from the project
    files at start-up, as now.
  - The groundwater exchange comes from the day's ledger in memory.
- **A parity test.** An existing coupled run gives the same daily reach temperatures in the day as the after-run
  module, to rounding.
- **Temperature for rules.** Reach temperature becomes state that rules can read. A rule can then cut a user's
  surface withdrawal, or switch it to dry mode, when a reach passes a temperature standard. This is useful in studies
  with no grid.

The lag stays one day: day d's temperature, computed after SWAT+ and MODFLOW 6 step day d, derates plants on day
d + 1.

**The ledger.** Plant water is booked like any user's: the withdrawal route, and the return route with its heat
(`route:<p>:heat_m3C`). Electricity gets its own family, `grid:`, in MWh each day:
- generation inside and outside the basin;
- load (the network's own plus the users');
- losses;
- storage charging and discharging;
- unserved energy.

They close daily, as water does. A day with unserved energy is reported, never smoothed.

**The heat ledger.** Water and power meet in rejected heat, so heat gets a third family, `heat:`. It is kept in
thermal MWh each day, the same unit as `grid:`, and closes daily like the other two.

For each plant:

  fuel heat in = electricity + sensible heat to water + latent heat to water + heat to air + stack and other losses

For each campus and other demand user:

  electricity in = sensible heat to water + latent heat to water + heat to air

All of a campus's electricity is taken to leave as heat [A]. Fuel heat uses higher heating value, the basis EIA
reports heat rates on [A].

Tests hold three ties between the families:
- **Latent heat matches the water.** Latent heat equals the evaporated volume × water density × latent heat of
  vaporization at the water's temperature (about 2.45 MJ kg-1 at 20 C). A cooling model can't evaporate more water
  than its heat can drive, or less.
- **Sensible heat matches the reach.** Sensible heat to water equals water density × specific heat × the return's
  heat above intake temperature (`route:<p>:heat_m3C` − return volume × intake temperature). It is the same heat the
  reach heat balance receives as a source.
- **Electricity matches the grid.** A plant's electricity in `heat:` equals its generation in `grid:`.

Plants outside the basin book their heat at tier-1 factors to `offsite:`, as their water does.

What the ledger gives a study:
- the basin's daily electricity, heat to water, heat to air and evaporation together;
- water per MWh of campus load at both ends, the campus and the plants that power it.

Fuel heat is also where gas enters. A gas plant's fuel heat divided by heating value is the gas it burns, and that is
what a pipeline cap limits.

**One forcing.** The network's own weather inputs must come from the study's forcing, not PyPSA-USA's defaults:
- background load;
- solar and wind availability (PyPSA-USA builds these with atlite from ERA5 **[check]**);
- thermal derating.

So the renewable profiles are rebuilt for the study's years, and background load is matched to them **[check how]**.

### As built (round P3, Dec 5, 2026, `grid-slot`)

Basin Ledger stays the coupler (Andrew, Dec 5, 2026): it maps, orders the steps, routes the water, and books and
checks the ledger. Plant physics (heat rates, rejected heat and its split into evaporation and return, derates, NOx
water) is the plant user components' (`GasPlantBmi`, `ThermalPlantBmi`), and the grid's is PyPSA's through
`pypsa-bmi`. The ties below only convert units to check what the components report; they change no number.

**Install.** `basinledger[grid]` adds `pypsa-bmi>=0.1.2` (and PyPSA, linopy, HiGHS); 0.1.2's `get_state` and
`set_state` carry restarts, so pypsa-bmi 0.1.2 is released before the Basin Ledger release that has the slot. Without the extra a `[grid]` is
refused naming it. Without a `[grid]` every run is as before: the reference runs are identical to the byte.

**Config** (`grid.py`, `config.py`):

```toml
[grid]
network = "grid/meshed.toml"        # pypsa-bmi's config (window_hours = 24) or a network file
basin_buses = ["Frankfurt"]         # required: the buses inside the basin (an empty list if none is)
without_water = ["Frankfurt Wind"]  # basin generators that use no water [A]

[[users]]                           # a demand user: its hourly electricity is load at its bus
bus = "London"
[[users]]                           # a plant user: its generation is the grid's dispatch of its generator
generator = "Frankfurt Gas"
```

**Maps, checked at start-up** (each refusal names what's wrong; `basinledger check` lists them all):
- the network starts on the run's first day at 00:00, covers the run, and keeps 24 hours a window;
- a demand user's bus exists and the user reports electricity; a user reporting electricity with no bus or
  generator is refused, so no electricity leaves the grid's books;
- a plant user's generator exists, is mapped once, sits at a basin bus, and the component takes a dispatch and
  reports what it made and the fuel it burned; it steps an hour or a whole fraction of one;
- every generator at a basin bus is mapped to a plant user or listed in `without_water`, and nothing listed there is
  mapped.

**One plant interface for both plant models.** Required: the dispatch input (`power_plant__electric_power`,
ThermalPlantBmi's, or `power_plant__electric_power_demand`, GasPlantBmi's), `power_plant__electric_power_output`
and `water_user__fuel_power`. Optional: what it couldn't make (`..._curtailed_...`, `..._derated_...`,
`power_plant__unserved_electric_power`), `power_plant__available_capacity_fraction`, the split of its rejected heat
(sensible, latent, to air, stack; all or none), its evaporation and an intake temperature. A plant's
`water_user__electric_power` is its auxiliary load, served from its own output, booked as `user:<p>:MWh` and not as
grid load. Any name maps under the user's `variables`.

**The day** (`Basin._day_users`, the driver's one change to the day's order): demand users first, their hourly
electricity kept (`WaterUser.track`); the grid's window with that at their buses and each plant's availability; the
plants with their generation set hour by hour from the dispatch; then the rest of the day as before; at its end,
once each intake's share is known, the plants' electricity, fuel and heat booked (`GridSlot.close_day`). The
driver's step changed in two lines, so later changes to the day's order rebase cleanly.

**The ledger.** MWh each day, thermal MWh for fuel and heat:
- `grid:supply` = `grid:generation` + `grid:unserved` + `grid:storage:discharging` = `grid:load:network` +
  `grid:load:users` + `grid:losses` + `grid:storage:charging`, to 1e-6 (the solver's);
- `grid:generation` = `grid:generation:basin` + `:outside`;
- `grid:load:users` = each demand user's `heat:<u>:electricity` (its own MWh);
- `grid:plant:<p>:generation` (dispatched) = `heat:<p>:electricity` (made) + `grid:plant:<p>:curtailed`, `:derated`,
  `:unserved` (what the plant couldn't make) + `:water_short` (what its intake's water couldn't carry); their sum over
  plants is `grid:not_made`, and `grid:generation` = the electricity made by carrier +
  `grid:not_made`;
- `heat:<p>:fuel` = electricity + `sensible_to_water` + `latent_to_water` + `to_air` + `stack`, or + `unsplit` (fuel
  less electricity) for a plant that doesn't split it (GasPlantBmi); a demand user's `heat:<u>:electricity` = its
  sensible + latent + to air, or `unsplit` (all of it leaves as heat [A]);
- the ties to the water: `latent_to_water` = the evaporated volume × 1000 × L(T), within L's range over 0 to 40 C
  (`latent_of_evaporation`, `latent_bound`) [A]; `sensible_to_water` = 1000 × 4186 × the return's heat above its
  intake (`sensible_of_return`), the same water and temperature the return route books as `route:<r>:heat_m3C`; a
  component holding water (a pond) keeps the rest (`sensible_to_storage`), reported, not checked [A];
- fuel by carrier: `grid:fuel:<c>` = `grid:electricity:<c>` + `grid:rejected:<c>`, and `grid:co2:<c>` = fuel × the
  carrier's `co2_emissions` where it has one. A mapped plant's fuel is its own (booked once: the network's efficiency
  isn't used for it); any other generator's is its dispatch over the network's efficiency, plain accounting on the
  network's own heating-value basis [A]. `outputs/grid_generators.csv` gives each generator's day (dispatched,
  electricity, fuel in MWh and MMBtu, CO2 and each other species booked, tonnes), for a study to route fuel to
  pipelines and supply basins and its air to a dispersion model;
- the air by carrier (design 0029 in waterledger, decision 2's study path; Dec 9, 2026): `grid:<species>:<c>`, tonnes,
  each generator's fuel × its rate, summed by carrier. CO2's rate is the carrier's `co2_emissions`, as before. The
  rest come from `[grid] emission_rates`, a CSV of `generator` or `carrier`, `species` and `kg_per_mwh_fuel`, a
  generator's row over its carrier's (`grid.read_rates`). A study builds it from its sources: eGRID's plant emissions
  over their heat input for the network's real plants, AP-42 by technology for the rest [A]. A plant user that reports
  its own emissions (waterledger-models' `GasPlantBmi`: `water_user_<species>__emission_rate`, kg s-1) is booked from
  them, scaled with its water as its fuel is, in place of its generator's rate. So an on-site plant and the grid plants
  a campus would otherwise draw on each carry their own air in the same run. Without a table or a plant's own, only CO2
  is booked, as before. A pause saved before a species was booked carries on with it (its days are the saved fuel ×
  the rate), unless a plant user reports that species itself.

The plant's water books on its routes as any user's: its withdrawal on its intake route, its return, with its heat,
on its return route (held overnight and scaled by the share delivered on a SWAT+ intake).

**Restarts** carry the network's hours PyPSA reads before the next window (storage state of charge, unit status and
dispatch, as many hours as the longest minimum up or down time), the plants' hourly dispatch (to replay them to the
pause) and their availability, and each generator's days. The network's part is pypsa-bmi's own `get_state` and
`set_state` (pypsa-bmi 0.1.2; `grid_network.json` in the saved folder), which refuses a state of another network or
config; Basin Ledger doesn't reach into the wrapper.

**Choices made where the note left them open or said [decide]:**
- `basin_buses` names the basin's buses (required); a generator there with no water use is listed in
  `without_water` [A], not guessed from its carrier.
- A plant's availability for day d is its own `available` output hour by hour on day d − 1; 1 on the first day and
  for a plant that reports none. P4 derates it from the reach in `GridSlot.availability`.
- What a plant couldn't make of a dispatch the grid set a day earlier is booked as its own account, not re-solved
  (the lag is explicit): `grid:not_made`, and the summary's `not_made_MWh`.
- A plant whose intake falls short (a SWAT+ intake, a water system, a site's pond) has its whole day scaled by the
  share delivered, its electricity, fuel and heat with its water, as any user's day is (`_user_share`), through its
  own outputs (Dec 5, 2026: "mass and energy balance is king"). The rest of its dispatch is booked as
  `grid:plant:<p>:water_short`, part of `grid:not_made`, so the grid's generation closes on what was made. Scaling
  was chosen over asking the component again with a water limit: the share is known only after the surface model's
  day, and running a plant's day twice would need its state rewound, which not every component offers. The plants'
  booking waits for the day's end (`GridSlot.close_day`) for it. The summary lists the days
  (`plants_short_of_water_days`). P4 limits the plant by yesterday's reach flow before the day.
- A run without its users (`users=False`) leaves the grid out, with a note: its links are all through users.
- Plants outside the basin are booked with their fuel at the network's efficiency; their water at tier-1 factors to
  `offsite:` (open, below) isn't built.
- `[grid]` with `[replay]`, or with MODFLOW 6 at its own steps and a restart, is refused.

**Predicted before the build, and checked** (`tests/test_grid.py`):
- a campus's load raises generation plus unserved energy by exactly its MWh each day on a lossless network with no
  storage (held to 1e-6);
- a plant derated on day 8 is dispatched in full that day and books what it couldn't make; from day 9 its dispatch
  stays within its availability, the shortfall goes to other plants or unserved energy, and nothing more is left
  unmade (held);
- fuel for an unmapped generator is its dispatch over its efficiency, and for a mapped one the plant's own (held,
  with GasPlantBmi stepped alone through the same hours giving the same fuel and water).

**Example.** `examples/synthetic/grid_alone.toml` (no hydrologic model) and `grid.toml` (on Osu_1hru, the plant
taking from its channel and returning its blowdown to it): PyPSA's `ac_dc_meshed` example network, its capacities
fixed and its 10 hours tiled to 60 days from 2010-01-01 (`grid/build_network.py`, written to `grid/meshed.nc`), a
campus at London and a plant (`SyntheticPlant`, a stand-in with ThermalPlantBmi's names) at Frankfurt Gas.

**Tests** (`tests/test_grid.py`): the energy balance and every tie each day; the campus's load served or shed;
derating a day late; the plant's water on its routes, alone and on SWAT+; fuel and CO2 by generator and carrier;
the latent tie stopping a plant that reports twice its latent heat; restarts to the byte with storage
(`storage_hvdc`) and with unit commitment, and on SWAT+; each refusal; on-site gas as the released `GasPlantBmi` at
the campus's bus; `ThermalPlantBmi` where it is installed (it passes against the `thermal-plant-user` branch).

**Not built:** P4's derating from reach flow and temperature (only its hook), plants outside the basin booked to
`offsite:`, water-aware dispatch, gas networks and pipeline limits.

### Scheduled plants (Dec 15, 2026)

Asked by the Saline-Raisin study (Round 4), whose campus's only air source in the basin is its emergency diesels: 14
generators and a diesel fire pump (EGLE PTI0000135). They never run on price. They run in their tests, at most weekly
in daylight, and in a load-shed scenario when the grid can't serve the campus. So their hours are a schedule the study
gives [A], not the grid's dispatch.

**Config** (`schedule.py`, `config.py`): a user with a bus (and no generator) and a `schedule`:

```toml
[[users]]
name = "diesels"
component = "waterledger_models.diesel.bmi:EmergencyDieselBmi"
config = "diesel.toml"
withdrawal = "offsite:none"          # the engines take no water
bus = "London"                       # what they make nets from this bus's load

[users.schedule]                     # on the run's clock; hour h is the hour starting at h:00 [A]
units = {G01 = 2.0, G02 = 2.0, FP1 = {mw = 0.3, input = "fire_pump__shaft_power_demand", part = "fire_pump"}}
weekly = [
    {weekday = "tue", hour = 10, hours = 1, units = ["G01"]},
    {weekday = "tue", hour = 11, hours = 1, units = ["G02"], every = 2, first = 2010-01-05},
    {weekday = "wed", hour = 9, hours = 1, units = ["FP1"], load = 0.5},
]
events = [{date = 2010-01-08, hour = 13, hours = 4, units = "all"}]
```

- `units`: each unit's MW when it runs [A], on the plant's dispatch input by default, or on another input (a fire
  pump's shaft power) with `part`, the prefix of the outputs that carry that unit's own emissions
  (`<part>_<species>__emission_rate`); `input` and `part` go together.
- `weekly`: a window every `every` weeks (default 1) from `first` (a date on that weekday; default the first on or
  after the run's start), at `hour` for `hours`. `events`: a window on a `date`. A window's `units` is a list or
  `"all"`, and `load` (default 1) is the share of each unit's MW it runs at. A unit in two windows in one hour runs
  once, at the larger load. A window may run past midnight.
- Refused: a schedule with no windows, a unit named twice or not in `units`, an hour outside 0 to 23, a load outside
  (0, 1], a user with a schedule and no bus or with a generator, a bus that isn't electric, an input the component
  doesn't take or holds constant, a unit on another input whose component lacks its `part`'s emissions, and a
  scheduled plant drawing on an intake whose share is known only after the day (a SWAT+ intake): its electricity is
  netted before the day's water is known.

**The day.** A scheduled plant steps before the window, as the demand users do, its inputs set hour by hour from the
schedule. What it makes comes off its bus's load, so the grid serves less in those hours. It reports the same
interface as a plant user (the dispatch input, `power_plant__electric_power_output`, `water_user__fuel_power`; what
it couldn't make, its heat split and its emissions optional).

**The ledger.** Without a scheduled plant every account is as before. With one:
- `grid:load:users:gross` = each demand user's `heat:<u>:electricity`, and = `grid:load:users` + each scheduled
  plant's `heat:<s>:electricity`;
- `grid:scheduled:<s>:asked` = `heat:<s>:electricity` + `grid:scheduled:<s>:not_made` (asked beyond a unit's rating);
- `heat:<s>:fuel` = electricity + `unsplit`, or + its split, as a plant's; its water ties as a plant's;
- `grid:scheduled:<s>:<species>`, tonnes, from its own `water_user_<species>__emission_rate`, kept by the hour.

`outputs/grid_scheduled.csv` gives each scheduled plant's day (asked, electricity and fuel in MWh, fuel in MMBtu, each
species in tonnes). The summary adds `scheduled` and `scheduled_MWh`. Restarts carry its days.

**For AERMOD** (docs/design/aermod-slot.md, unit sources): each unit is its own stack. Each hour a unit's emission is
its share of its group's MW (the units on one input) times the group's emission: the plant's total less its parts for
the units on its dispatch input, the part's own for the others. A day where a unit-mapped plant emits with no unit
running, or asked beyond its rating (so the shares aren't known), is refused.

**Predicted before the build, and checked** (`tests/test_scheduled.py`):
- the scheduled hours run and no others (to the hour, past midnight and with overlaps);
- the bus's load is less by the diesels' MW in those hours, and the same in every other hour as the run without them;
- the energy closes each day (asked, made, not made, fuel, heat);
- the units' shares add to the plant's emissions each hour, and the fire pump's are its own;
- AERMOD's emitted equals the plant's booked tonnes each day, a stack a unit;
- a run without a schedule is unchanged, and a restart carries the scheduled plant to the byte.

The examples are `examples/synthetic/grid_diesel.toml`, `grid_air_diesel.toml` (with AERMOD) and
`examples/hec/hms_ras_air.toml` (AERMOD beside HEC-HMS and HEC-RAS, the diesels at the campus's bus). The synthetic
diesels (`basinledger.testing:SyntheticDiesel`) carry `EmergencyDieselBmi`'s names (waterledger-models 3.34.0 and
later); the real component runs in the same test where it is installed.

## With each water model

| Model | What links to power | Route or port |
|---|---|---|
| SWAT+ | a plant's or campus's surface intake, capped by the channel's flow | `swat:place_of_use:<n>` |
| SWAT+ | returns, with heat, into the reach | `swat:point_source:<n>` |
| SWAT+ | reach flow and temperature at each intake, for derating | read; temperature from the in-loop heat balance |
| MODFLOW 6 | plants and campuses on wells, with drawdown and stream depletion | `well:<n>` |
| MODFLOW 6 | groundwater's temperature in the reach heat balance (stated [A], as now) | read |
| MODFLOW 6 | infiltration from a site or plant pond into cells | recharge link |
| SWMM | the campus footprint, and an on-site plant on it, as a nested site: roofs, pads, ponds, infiltration to MODFLOW 6 | `[[sites]]` |
| SWMM | blowdown and campus returns into a sewer node, on to the treatment plant | `swmm:<site>:<node>` (round B) |
| SWMM | the outfalls' heat: stated now; the runoff-temperature component later | `route:<p>:heat_m3C` |

Nothing flows from SWMM to the grid. A SWMM site's pumps use too little power to matter [A]. Flooding at grid assets
is out of scope: no vulnerability analysis of real infrastructure.

**The case this is for.** A campus on wells beside a cold stream draws the aquifer down. Its electricity runs a plant
on the same river. In a hot, low week:
- the campus's water and power peak together;
- the plant's intake warms and its return adds heat;
- the plant derates;
- dispatch shifts to plants outside the basin, which moves water use out of the basin while the campus's own use
  stays.

Every term in that chain is booked, and each model computes only what it was built for.

## Gas

- **On-site gas** is a generator at the campus's bus, dispatched like any other, and a plant user for its water. In a
  sector network it is a link from its state's gas bus instead (below).
- **Gas competition** (Route 1, round 2; Dec 10, 2026): a sector network in PyPSA-USA's layout, through pypsa-bmi 0.2
  (stores and link ports). PyPSA-USA's gas plants are links from the state's gas bus ("{ST} gas") to their electric
  bus, with a second port sending CO2 to a CO2 bus (`convert_generators_2_links`). Basin Ledger's plant units are
  every generator at an electric bus and every link from a fuel bus to an electric one; a plant user maps to either
  with `generator = "..."`. A link's electricity is what it delivers to its electric bus (`-p1`) and its fuel what
  it takes from the gas bus (`p0`), as PyPSA has them, not the dispatch over an efficiency; its CO2 is its CO2 port's
  rate (`efficiency2`, t per MWh of gas) where the second bus is a CO2 bus, or its fuel carrier's `co2_emissions`; its
  availability goes to pypsa-bmi's `link__capacity_fraction`. A campus's own gas plant is a link from the same gas bus
  as the grid's plants and the heating, so on a cold day the network decides who gets the gas, and the plant user's
  fuel is booked on that bus.
  - `[grid] electric_carriers` (default `["AC", "DC"]`) and `fuel_carriers` (default `["gas"]`) say which buses are
    which by their carrier. In a sector network the `grid:` balance is the electric buses' alone: stores at electric
    buses count with storage, a link wholly between electric buses (a converter) loses what it carries as lines do, and
    any other link that isn't a plant moves electricity to or from another carrier (`grid:links:in`,
    `grid:links:out`). A user's electricity goes on an electric bus; a gas bus is refused.
  - Each fuel bus is booked as `fuel:<bus>:`, its own MWh each day, and closes: generation + unserved + stores
    discharging + what links bring in = load (heating) + stores charging + what links take out, the links by their
    carrier (`in:gas production`, `in:gas pipeline`, `in:gas storage`, `out:gas` for the grid's plants, `out:onsite
    gas` for a campus plant given its own carrier, ...). Unserved gas is the network's shedding at the gas bus.
  - The synthetic network's gas sector (`examples/synthetic/grid/build_network.py`, `add_gas`; every number [A]) and
    `tests/test_grid_gas.py`: the electric and gas balances close every day; a plant at a link is dispatched from its
    electric port; its CO2 is its fuel at the port's rate; the campus's plant draws on the UK gas bus (5,250 to 14,400
    MWh a day, all it can on the cold day, when storage gives 55,000 MWh and the grid sheds 15,000 MWh of
    electricity); without it, the gas it burned stays with the bus's other uses, MWh for MWh; restarts are byte for
    byte (stores carried by pypsa-bmi).
  - **The campus's externality** (round 3, Dec 10, 2026) is a set of scenarios of water users (docs/design.md,
    Scenarios of water users). The baseline is the grid as it is. A case adds the campus: its load at its bus and,
    for on-site power, its plant user at its own unit. That unit is listed under `[grid] onsite`, which holds it at
    zero in any run with no plant user on it, so the baseline has no campus plant running for the grid. The set's
    tables compare each case with the baseline. `grid.csv` covers every `grid:` and `fuel:` account. `generators.csv`
    covers each unit's electricity, fuel, CO2 and other species, with the campus's own units marked. `externality.csv`
    and the `tables.md` section split the change in two:
    - the campus's own units;
    - the rest of the grid, as plants run more or less because the campus is there.
    They also list the lines that moved: the users' load, electricity and gas not served, storage drawn, and what
    each fuel bus's links brought in and took out. The grid's plant users' water (the basin's thermal plants) is in
    the use table in every case.
    The parts close (`tests/test_campus_gas.py`):
    - own plus the rest is every unit;
    - the own units' fuel is what their gas bus sent them;
    - the rest's gas plants' fuel is what the gas buses sent their links, to the plant users' own heat rates;
    - every unit's electricity is the grid's generation change.
    In the synthetic set (`scenarios/campus_gas.toml`, every number [A]), the 300 MW on-site plant runs well above
    the 50 MW campus, because it is cheap to dispatch. It sells to the grid, so the rest of the grid burns less gas
    and sheds less electricity, and its own gas comes mostly through the pipeline from the DE gas bus. On the grid
    alone, the same campus adds electricity the grid doesn't serve. Those numbers mean nothing outside the test. A
    study's onsite plant would carry its real dispatch cost, and its own limits once tier 1b sets them.
  - **On-site plants serving their campus** (Dec 16, 2026, asked by the Saline-Raisin study's S4: the campus on its
    own simple-cycle turbines, the grid as backup). Dispatched by price, a dear on-site unit runs only when it beats
    imports, so the campus stays mostly on the grid (`tests/test_onsite_serves.py`: the synthetic 60 MW unit at 500
    a MWh made 968 of the campus's 3,600 MWh over three days). A plant user with `serves = "<campus>"` (or
    `{user = "<campus>", export = true}`) serves that demand user's MW first instead, waterledger design 0014's
    resources plus residual rule (`waterledger_models.supply.scenario.Gas.firm_mw` in the packages):
    - each hour it serves min(campus MW, its capacity that hour), its capacity being the generator's `p_nom` times its
      `p_max_pu` times the plant's own availability (its derating, an air rule's cap);
    - the grid sees only the residual at the bus, and everything while the unit is out;
    - without `export` (the default) the unit is out of the grid's dispatch, so it sells nothing; with it, only its
      spare capacity that hour is offered to the dispatch;
    - its plant user is given what it served (plus any export) as its dispatch, so its fuel, heat, water and species
      are booked from that and `[aermod]` sources on it work as on any plant user.
    The unit must be a generator (not a plant link) at the campus's own bus with a fixed `p_nom`, and the campus a
    demand user. A unit under `[grid] onsite` that a plant user runs is the basin's wherever the network's bus is
    (the study's CTs sit at a regional SE Michigan bus with dozens of other units outside the basin), so it needn't be
    a basin bus: its generation is booked as the basin's (`grid:generation:basin`, `basin` in `grid_generators.csv`)
    and the bus's other units stay outside. New accounts close every day: `heat:<campus>:electricity` = `grid:onsite:<campus>:from_grid` + each
    serving plant's `grid:onsite:<plant>:served`, and `grid:plant:<plant>:generation` = `served` + `exported`;
    `grid:load:users` stays the users' gross load. A run without `serves` is unchanged.
  - Not yet: freeze-offs from EIA daily production as link availability, heating from the study's own weather, a
    campus lateral.
- **Pipeline limits** are a cap on fuel to the gas generators at a bus, per window [A], from tier 0 and 1 data.
- **A gas network model** (pandapipes in Python, GasModels.jl in Julia) comes only when a study needs one.
- **Pipeline construction and hydrostatic test water** is a scheduled user, booked like any other.

## Three ways to run the dispatch

1. **Cost-only dispatch** (the default): the grid is run as operators run it. This answers "what would happen?"
2. **Water-aware dispatch** (a scenario): the window's problem gets water constraints. Examples: a cap on heat to
   a reach per day, or a minimum flow below an intake. PyPSA builds its problem in linopy, which takes added variables
   and constraints, so this stays inside the wrapper's window as an option the study turns on **[decide]**. The
   question it answers: "what would it cost if operators had to respect this?"
3. **Joint water–power optimization** (an outer loop):
   - **Decision variables:** campus cooling design, supply (grid share, on-site gas share, PPA), and location among
     candidate buses and reaches, beside dispatch and, for planning, what gets built.
   - **Objective:** cost plus water terms, or a trade-off curve between them.
   - **Limits:** reach temperature caps, minimum flows, drawdown at named cells.
   - **Method:** solved on surrogates fit from coupled runs. Each candidate plan then runs through the full coupled
     model. If it breaks a limit, the surrogates are refit and the loop runs again.

   The coupled run is the check. Nothing is adjusted toward the optimizer's answer.

Results from 2 and 3 are prescriptive: what a coordinated choice could achieve, not what operators will do. Every
output says so. Prior work on water-constrained power models (NREL's ReEDS with regional water limits, and the wider
water-energy literature) is reviewed in `prior-art.md` before any claim of novelty **[check]**.

## Networks, public examples and studies

- **Basin studies** use PyPSA-USA's synthetic nodal network (`tamu`), clustered fine around the basin and coarse
  outside it. Each is built once per study with PyPSA-USA's own workflow, the way a SWAT+ or MODFLOW 6 model is
  built outside Basin Ledger.
  - PyPSA-USA v1.0.0 (MIT) also offers ReEDS zonal networks (`reeds`) for capacity expansion.
  - Its generators are real EIA plants from PUDL.
- **Tests and examples** in this repository use PyPSA's public example networks and a synthetic basin.
- **Real networks and their results stay in study repositories.** Public outputs from a study may name public plants
  (Andrew, Dec 4-5, 2026: anything public is fine). Critical energy infrastructure information (CEII) and anything
  under a nondisclosure agreement stay out.

## Rounds

| Round | What | Where |
|---|---|---|
| T1 | stream temperature in the day: swatplus-bmi's three HRU outputs, the daily stepper, the parity test, temperature for rules | swatplus-bmi, Basin Ledger |
| P1 | `pypsa-bmi` 0.1: the wrapper, energy-balance tests, bmi-tester, CI, an example | new repo |
| P2 | the thermal plant water user: an energy balance that closes each step, with factors matched to the tier-1 grid component | waterledger-models |
| P3 | the grid slot: maps, two-pass users, the `grid:` and `heat:` accounts and their ties (released in 0.33.0, Dec 5, 2026) | Basin Ledger |
| P4 | derating from reach temperature and flow, with a one-day lag | Basin Ledger |
| P5 | the first study: the Rappahannock in PJM, on a `tamu` build clustered around it | study repo |
| P6 | water-aware dispatch, then joint optimization | wrapper option, then study |

P1 and P2 don't depend on each other, so P2 can go first. Before each round, predict the sign of its effect on the
study's targets.

## Decisions for Andrew

Decided:

- Stream temperature moves into the day now, as round T1 (Dec 3, 2026; see the grid slot).
- The thermal plant type lives in waterledger-models (Dec 3, 2026; built as round P2, waterledger design 0026).
- The mass and energy balance wins over published power plant water factors (Dec 3-4, 2026). Values come from the
  balance on EIA fleet heat rates. Macknick and others' ranges stay as a reference check that never changes a number.
- Window variables are entity × hour arrays on rank-2 grids (Dec 4, 2026).
- Window and look-ahead defaults are 24 h and 24 h, configurable (Dec 4, 2026).
- The name is `pypsa-bmi` (Dec 4, 2026).

Open:

- Plants outside the basin booked at tier-1 factors to `offsite:`.
- Water-aware dispatch as a wrapper option, or kept in Basin Ledger.
- Where once-through cooling's downstream evaporation is booked in a coupled run: at the plant or in the reach heat
  balance, never both (with P4).

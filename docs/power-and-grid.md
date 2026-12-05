# Power and the grid: PyPSA, thermal plants and the water models (proposed Dec 3, 2026)

Status: proposed. Nothing here is built. Decisions are marked **[decide]**; assumptions are marked [A].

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

Gas is not in the first build.
- **On-site gas** is a generator at the campus's bus, dispatched like any other, and a plant user for its water.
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
| P3 | the grid slot: maps, two-pass users, the `grid:` and `heat:` accounts and their ties | Basin Ledger |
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

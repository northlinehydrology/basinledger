# Basin Ledger: design

Basin Ledger is the study engine behind Northline's water studies. It couples watershed, groundwater and water-user
models through BMI and steps them together one day at a time. It is a sibling of
[Water Ledger](https://waterledger.org). Water Ledger accounts for one campus's water: what it withdraws, consumes and
returns, from public data, as a calculator. Basin Ledger accounts for a whole basin's water. It balances daily
quantity and quality across the coupled models, so a study can say where a large user's water comes from, where it goes,
and what changes in the streams and the aquifer.

Status (Dec 30, 2026, release 0.65.0). Built and tested on synthetic examples:

- the water-user interface, with a user's other outputs (power, time, heat not removed) booked each day;
- routes through SWAT+ and MODFLOW 6, and the utility chain;
- feedback rules;
- the one-way and two-way SWAT+–MODFLOW 6 couplings, conserving water across every link (Conservation across links):
  recharge on each aquifer's own area, water from outside as its own account, the exchange limited by what a channel
  carries, a loss it couldn't supply owed and carried and the link checked over the run, drains' seepage to the
  streams, and the coupling's settings checked at start-up;
- recharge through MODFLOW 6's unsaturated zone (UZF) on the cells a study chooses, the delay's store on the rest,
  and the percolation's mass through UZT and the delay's mass store (The unsaturated zone through MODFLOW 6's UZF;
  Mass through the unsaturated zone);
- recharge HRU by HRU, each HRU's percolation on the cells under its ground and held to SWAT+'s own aquifer recharge;
- groundwater up into the soil where the water table rises into it, by a drain at the profile's bottom or SWAT+
  gwflow's rule (swatplus-bmi 0.7.0; the drain chosen), and its recirculation, gross and net recharge (Recirculation);
- a floor under a river stage set from SWAT+'s depth, cell by cell (The MODFLOW 6 coupling, Stage floor);
- SWAT+'s channels' own books, each channel's day closed (SWAT+'s channels' own books), and the channel surface
  passed through to swatplus-bmi;
- the exchange into SWAT+'s channels on its own day, through a probe of SWAT+'s day (The exchange on its own day);
- a start consistent with the coupling (`Basin.spin_up`), and warnings for a start that can drift;
- the soil cover SWAT+'s soil evaporation sees, on the HRUs a study names: a tree's leaves and residue, not its wood
  (Soil cover for soil evaporation; swatplus-bmi's soil cover);
- a water-table link: SWAT+'s layers below MODFLOW 6's table held saturated, filled from a drain at the profile's
  bottom, cut each day to the held layers' room (`cap = "room"`), the rest returned as recharge (A water-table link
  between MODFLOW 6 and SWAT+'s soils; swatplus-bmi 0.17.0), and the same held layers on a model whose top stays at
  the land surface, with the soil band's overlap reported (Held layers with MODFLOW 6's top at the land surface), and
  a soil drain per HRU piece at its own profile bottom, each piece's water reported (A soil drain per HRU piece);
- swatplus-bmi's fix for SWAT+'s daily Muskingum routing, passed through when a study sets it (The routing fix
  passed through to swatplus-bmi; swatplus-bmi 0.18.0);
- the whole-basin balance, the capture of pumping, and depletion against Glover and Balmer (1954);
- a groundwater budget by area every day, from MODFLOW 6's flows in memory, for areas named as cells or SWAT+
  channels, and the increments between gages (Groundwater budgets by area);
- riparian groundwater ET at stream cells, the strip's share of the unmet demand SWAT+'s HRUs leave, beside the
  groundwater-to-soil link (Riparian groundwater ET at stream cells);
- closed depressions (kettles): a share of each kettle channel's outflow recharging MODFLOW 6 under the depression,
  set by class and open to calibration (Closed depressions (kettles));
- intakes on any channel or reservoir, several to one served senior first, a user returning only the share its intake
  delivered, the next day, and SWAT+'s own irrigation from its channels and reservoirs booked by source
  (swatplus-bmi 0.14.0; Irrigation from surface water), and users' returns to the ground, into an aquifer cell;
- water systems with customers (towns as systems): customers by class, sources by share or priority with reuse,
  shortfall and next-day returns (Water systems with customers);
- scenarios from a shared warm-up, and restarts;
- stream temperature as a reach heat balance, during the run each day from the models' values in memory, rules
  reading it; returns at their stated temperatures, returned water with none at the ground's [A], and the reach-days
  where that default is most of a reach's water reported (Stream temperature during the run);
- water quality: groundwater transport (MODFLOW 6 GWT) with each species' mass in the ledger, and users' intake
  concentrations from the aquifer; nitrate and soluble phosphorus across every SWAT+-MODFLOW 6 link with decay and
  sorption (Water quality across links, stage 2; a user's returned loads still to come); dispersion with or without
  XT3D's cross terms;
- salt through land, aquifer and streams, and its replay from a recorded flow run (Replay), for calibration;
- weather written into SWAT+'s gage records from a run's first day, from a series or a scenario's change
  (`[weather]`, swatplus-bmi 0.7.0);
- MODFLOW 6 on a structured grid (DIS) or a vertex grid (DISV, such as a quadtree refined around a site), with maps,
  wells, head outputs and rules naming cells in the grid's own form;
- an existing MODFLOW 6 model taken as given (Extending an existing MODFLOW 6 model), also tested on two published
  USGS models (Pleasant Lake, Wisconsin; the Kalamazoo River basin, Michigan);
- lakes: at a fixed stage through their outlet channels, or a MODFLOW 6 LAK lake on its SWAT+ reservoir
  (swatplus-bmi 0.11.0); and irrigation pumped from MODFLOW 6's wells (swatplus-bmi 0.11.0);
- the ledger, the command line (with `basinledger check`, every problem the start-up finds), and calibration:
  records, statistics, the forward model, parameters written into SWAT+'s `calibration.cal` and MODFLOW 6's
  packages, and PEST++ IES files (Calibration);
- nested EPA SWMM 5 sites through epaswmm-bmi 0.4, several in a run, each in a worker process of its own (Several
  sites, each in a process of its own), its land handed from SWAT+, its outfalls on routes into channels,
  its infiltration and seepage to MODFLOW 6 or its own aquifers beside it (A site's own aquifers), and water into
  its nodes on routes (A nested site: EPA SWMM 5;
  docs/components-and-links.md, round B); its outfalls' loads into SWAT+'s point sources, its recharge's mass into
  MODFLOW 6's transport, its outfalls' heat at a stated temperature, and restarts that replay it (A nested site's
  mass and heat), and its outfalls' nitrate and soluble phosphorus into SWAT+'s point sources without transport
  (Outfall loads into SWAT+'s point sources without transport); users drawing from its storage units; water from a
  file of dated volumes, or from a water system's `land_to` route during the run (epaswmm-bmi 0.5), put on named
  subcatchments as SWMM's rain is (Water put on a site's subcatchments);
- placing water users from a table on whatever models the run has, a footprint's land as a SWMM site, and a capture
  map (Placing water users); a block of a finished run for the cutaway (A block of a run for the cutaway);
- any model alone or with others: the surface model optional, a run giving its own clock, MODFLOW 6 at its own stress
  periods under daily SWAT+, the run's one hourly forcing by place, and the run's clock stated against UTC
  (docs/components-and-links.md, rounds A, C, D, The run's clock).

The first real example is built too: Plaster Creek, Michigan, on a calibrated NextGen model replayed daily. A
study's coupled SWAT+ and MODFLOW 6 model, kept in its own repository, runs every function (testing.md, tier 5).

Not built yet: water quality's second stage (through SWAT+'s streams), the SWAT+ hydrofabric builder and AORC
forcing. Each section says which parts are built.

## Principles

1. **A general engine, with places as examples.** Nothing in `basinledger` is tied to a place. A location is an
   example: one config file that wires real models for one basin and its water users, a script that fetches its public
   data, and a short write-up. An example is also a study's starting point. A public example shows the engine working.
   A client study is a private example built the same way, kept outside this repository. The engine's own tests run on
   a small synthetic example.
2. **Water users are pluggable.** A water user is a BMI component behind one common interface. Data center cooling
   (`CoolingWaterBmi`, from `waterledger-models`) is the first. Mines, battery and EV plants, chip fabs, food processing
   and hydrogen will follow in `waterledger-models`. Each one plugs into the same driver, utility chain and couplings
   with no engine changes. No user type is special-cased.
3. **Every transfer balances, and tests hold it to that.** Each volume or mass that crosses between models is entered
   in the ledger twice, as sent and as received. A day where the two differ stops the run. Each model's own budget
   must close too.
4. **Models stay whole.** Each model runs as its developers ship it. SWAT+ runs through
   [swatplus-bmi](https://github.com/northlinehydrology/swatplus-bmi)
   ([doi:10.5281/zenodo.23963201](https://doi.org/10.5281/zenodo.23963201)), whose output is byte-for-byte identical
   to stock SWAT+. MODFLOW 6 runs through USGS's own shared library. Couplings set fluxes between days; they don't edit
   model code.
5. **Packages first.** Water-user physics lives in `waterledger-models`, SWAT+ access in `swatplus-bmi`. Basin Ledger
   holds only the coupling, the accounting and the rules. Changes those packages need are written as requests
   (`docs/requests.md`).
6. **Calibrated models, or a screening run.** Using Basin Ledger depends on calibrated models. Every example carries
   its calibration and validation record. An example without calibrated models is labelled a screening run, never a
   study result (see Calibration).
7. **NextGen geography throughout.** SWAT+ projects are built on the NextGen hydrofabric, and everything the engine
   reports is keyed to hydrofabric ids, so results compare with the National Water Model (see NextGen geography).
8. **The links, not the models (Andrew, Nov 11, 2026).** Basin Ledger builds and checks the links between models
   and never builds the models themselves. A link's part is in: its map (which HRU's water reaches which cell, which
   reach belongs to which channel), the settings the coupling depends on, a helper that builds what the link needs
   (`mapping.py`'s HRU map, `coupling/sfr.py`'s reaches), and its checks at start-up (`basinledger check`). A model's
   own content is out: grids, hydrostratigraphy, DEM sampling, streambed elevations, bed properties, SWAT+ projects
   and calibration choices belong to the study or to tools made for them (QSWAT+, flopy, SFRmaker). Where a helper
   needs a model's numbers, they come in from the study, and a helper refuses what it can't use rather than fixing
   it. Each new link (a reservoir, a lake, the grid) gets its map, its helper and its checks, and no more.

## Layout

```
src/basinledger/
  config.py            an example's TOML config: models, maps, wells, users, routes
  driver.py            Basin: steps every model one day at a time and keeps the ledger
  ledger.py            daily accounts, paired as sent and received, checked every day
  users.py             the water-user interface: roles, units, hourly-to-daily integration, the user's balance
  mapping.py           area maps between SWAT+ objects (catchments, aquifers, HRUs) and MODFLOW 6 cells
  gridmaps.py          maps on a MODFLOW 6 grid Basin Ledger didn't write, from geometry (HRUs, channel lines)
  units.py             unit factors to the ledger's SI units
  coupling/
    modflow6.py        MODFLOW 6 through libmf6 (modflowapi): prepare, set, solve, read, restart
    swatplus.py        SWAT+ project edits (places of use, point sources, pass-through aquifers), reads and sets
    recharge.py        SWAT+ aquifer recharge -> MODFLOW 6 recharge
    exchange.py        MODFLOW 6 river exchange <-> SWAT+ channels (two-way)
    existing.py        what Basin Ledger takes over in a MODFLOW 6 model, and what it leaves as the model's
    nextgen.py         a finished NextGen (NGIAB) run as the surface model, replayed daily
  forcing.py           hourly weather for users from the surface model's forcing
  routes.py            where a day's water goes: wells, SWAT+ places of use and point sources, outfalls
  chain.py             the utility chain: production, losses, sources, sewer, outfall
  rules.py             feedback rules: curtailment, dry mode, drawdown limits, and study-defined rules
  calibration.py       records, parameter and observation tables, statistics, the forward model (PEST++ stubbed)
  __main__.py          the command line: run, status
  hydrofabric.py       SWAT+ projects and maps from the NextGen hydrofabric, results keyed to its ids (stub)
  testing.py           a synthetic water user for the tests
examples/
  synthetic/           SWAT+'s Osu_1hru + small MODFLOW 6 models + synthetic users (the tests use it)
    basin.toml         one-way: recharge and a pumping user
    surface.toml       a river user, a utility with a well and a plant outfall, three rules
    two_way.toml       the stream-aquifer exchange, over an aquifer of Osu_1hru's own area
    model.py  user.toml  mill.toml  small_user.toml  fetch.py  notebook.py  README.md
  plaster-creek/       Plaster Creek (Kent County, Michigan): calibrated NextGen streamflow, an assumed campus
  <place>/             any example:
    basin.toml         the config
    fetch.py           public data and observations into a cache (outside git)
    README.md          the write-up
    maps/              catchment, aquifer and HRU to cell areas; flowpath to cell lengths (CSV)
    calibration/       record.toml (status, periods, statistics), parameters.csv, observations.csv
tests/                 unit tests, and the one-way coupling run on the synthetic example
docs/
  design.md            this note
  prior-art.md         earlier SWAT/SWAT+ and MODFLOW couplings
  components-and-links.md   models with or without a surface model: the run's clock, slots, ports and links (round A built)
  requests.md          changes asked of waterledger-models and swatplus-bmi
```

Each example folder holds:

- `basin.toml`, the config;
- `fetch.py`, which downloads its public data into a cache folder (outside git) and builds or places the model files;
- `README.md`, a short write-up: the basin, the models and their versions, calibration status, what the example shows;
- `maps/`, the maps between the hydrofabric and the MODFLOW 6 grid (see NextGen geography);
- `calibration/`, its calibration and validation record (see Calibration). Without one, the example is a screening
  run;
- optionally a builder module for its MODFLOW 6 model and a notebook.

## Surface models: SWAT+ or NextGen

An example names one surface model: `[swatplus]` or `[nextgen]`.

- **SWAT+, live.** swatplus-bmi pauses SWAT+ between days, so the driver sets withdrawals and returns for each day
  and reads the result the same day. Everything with feedback needs this: surface routes, the two-way exchange, and
  rules whose actions change the flow they read.
- **NextGen, replayed.** ngen runs every catchment over the whole period and t-route routes afterward, so a NextGen
  run can't be paused between days. Basin Ledger reads a finished NGIAB run (`coupling/nextgen.py`): daily means of
  t-route's hourly flow and depth per flowpath, each flowpath's nexus from the hydrofabric subset, and the run's
  forcing for users. The run appears to the driver through the same BMI calls as SWAT+, so outputs, rules, utility
  chains and the ledger work unchanged. Objects are hydrofabric flowpaths, so every result is keyed to NextGen ids.
- **What a replay can't do.**
  - There is no feedback: users in Basin Ledger don't change NextGen's flows. That's exact for a user whose water
    comes from and goes outside the basin. Users that take from or return to a stream must be inside the NextGen run,
    as nextgen-michigan's WaterUsers component is.
  - There are no surface routes and no two-way exchange.
  - MODFLOW 6 needs the run to output CFE's percolation (`SOIL_TO_GW_FLUX`). The Plaster Creek example reruns
    NextGen with it. MODFLOW 6 then runs one-way under the replay: recharge in, and river stages from t-route's
    depth. Its base flow is reported beside NextGen's flows and doesn't change them.

  The driver refuses each of these with a message.
- **Why both.** NextGen is the calibrated streamflow model where one exists, on the frame the National Water Model
  uses. SWAT+ is the model for water quality and for feedback. Where a study needs both, the plan is SWAT+ built on
  the same hydrofabric (NextGen geography), calibrated to the same gages, with NextGen's calibrated flow as a check.

## The models and how each is driven

| Model | Access | Step | What Basin Ledger reads and sets |
|---|---|---|---|
| SWAT+ 62.0.1 | `swatplus-bmi` (BMI 2.0, SWAT+ in its own process, commands over standard input and output) | 1 day | reads channel flow and storage, aquifer storage, depth to water, aquifer outflow and recharge; sets point source flow and water allocation demand for the next day |
| MODFLOW 6 (6.8.2 tested) | `libmf6` through BMI/XMI, from Python with USGS `modflowapi` (in process) | 1 day (one TDIS step) | sets recharge (RCH `RECHARGE`) and well rates (WEL `Q`) between prepare and solve; reads simulated flows (`SIMVALS`), heads (`X`) |
| NextGen (NGIAB v2.1.0 runs) | a finished run's t-route output, replayed (`coupling/nextgen.py`) | 1 day (means of hourly values) | reads flow and depth per flowpath; nothing is set |
| Water users | BMI components from `waterledger-models` (in process) | the component's own (hourly for `CoolingWaterBmi`) | sets weather inputs and limits; reads withdrawal, consumption, return, gain, constituents, temperature, power |

**The day.** For day *d* the driver:

1. runs the feedback rules on yesterday's state (SWAT+ channel flow, MODFLOW 6 heads) and sets each user's controls
   for today;
2. steps each water user through the day (24 hourly steps) and integrates its volumes;
3. routes each user's withdrawal and return, directly or through its utility chain, along with yesterday's
   stream-aquifer exchange;
4. sets today's SWAT+ demands and point sources, runs SWAT+ for day *d* (`update()`), and reads back what it withdrew
   and received. Values read at the pause are day *d*'s;
5. prepares MODFLOW 6's step for day *d*, sets day *d*'s recharge from SWAT+ and the day's well pumping, solves, and
   reads back the wells and the river exchange;
6. enters both sides of every transfer in the ledger, checks them, and records the day's flows and heads.

**Outputs.** `python -m basinledger run basin.toml` (or `Basin.write_outputs()`) writes three files:

- `ledger.csv`: every account, every day;
- `series.csv`: channel flows and heads at named cells;
- `summary.json`: the calibration status, totals, and water still in transit at the end.

**A SWAT+ detail.** SWAT+ 62.0.1 keeps one point of diversion per channel (`sd_ch%wallo_pod`), so several places of
use on one channel share one row in `point_of_diver.wro`, which lists them all. SWAT+ holds its values as 4-byte reals,
so transfers into and out of SWAT+ agree to a relative 1e-6 in the ledger. Transfers between the 8-byte models agree
to 1e-9.

**A MODFLOW 6 detail.** MODFLOW 6.5 and later keep a package's input in named arrays (`RCH/RECHARGE`, `WEL/Q`) and
copy them into `BOUND` when the step is prepared. A value written to `BOUND`, as in the examples in Hughes et al.
(2022), is overwritten before the solve. Basin Ledger sets the named arrays, after `prepare_time_step` and before
`do_time_step`. List packages are filled only when a period is read, so entries are found after the first prepare.
The step length is known only after prepare, so the one-day check happens then. libmf6 holds one simulation per
process. Runs can follow one another in a process but can't overlap, so scenarios run in separate processes.

## Water users

A water user is any BMI component that reports its water through these roles. A component that uses other names is
mapped role by role in the example's config (`variables = {withdrawal = "...", gain = "..."}`). Nothing in the engine
knows what kind of user it is.

| Role | Common variable name | Units | Required |
|---|---|---|---|
| withdrawal | `water_user_water__withdrawal_volume_flux` | m3 s-1 | yes |
| gain | `water_user_water__gain_volume_flux` | m3 s-1 | no: water entering by other ways (condensate from air, ore moisture, water made in a process) |
| consumption | `water_user_water__consumption_volume_flux` | m3 s-1 | yes, if any: evaporated, or leaving in product or waste |
| return | `water_user_water__return_volume_flux` | m3 s-1 | yes, if any: discharged to a sewer or an outfall |
| storage | `water_user_water__volume` | m3 | no: water held on site (ponds, tailings) |
| temperature | `water_user_return_water__temperature` | degC | no |
| constituents | `water_user_return_water_<name>__mass_flux` | kg s-1 | no: one per constituent, in the return |
| power | `water_user__electric_power` | MW | no: facility electricity, for the power side of a trade-off |
| limit (input) | `water_user_water__withdrawal_volume_flux_limit` | m3 s-1 | no: a cap a feedback rule sets; infinity means none |
| returns by destination | `water_user_water__<dest>_return_volume_flux`, `<dest>` one of `sewer`, `stream`, `ground`, `land` | m3 s-1 | no: the part of the return going there (a pond's or lagoon's seepage to the ground, a food plant's sewer), sent to the user's `<dest>_return` route; each part, and their sum, between 0 and the return |
| part constituents | `water_user_<dest>_return_water_<name>__mass_flux` | kg s-1 | with a routed part and constituents: the part of each in it |
| inflow | `water_user_water__inflow_volume_flux` | m3 s-1 | for a user a water system's outfall feeds: what it received from the plant, apart from any withdrawal (a lagoon withdraws nothing) |
| inflow (input) | `water_user_inflow_water__volume_flux` | m3 s-1 | the plant's outflow, set by Basin Ledger (`variables.inflow_input` maps another name) |
| inflow concentration (input) | `water_user_inflow_water_<name>__mass_concentration` | kg m-3 | with transport: the plant's effluent's |
| delivered (input) | `water_user_water__delivered_volume_flux` | m3 s-1 | no: what its source delivered yesterday, the day's mean; NaN on the run's first day (B4; `variables.delivered_input` maps another name) |

**Reference ET for a user** (design 0028, B0; Dec 6, 2026). Lawns, turf and herds work from reference ET. A user's
`forcing` may name a daily CSV of it, `reference_et = "weather/eto.csv"` (a `date` column, then a column per station,
cell or place, mm a day: a study's pack's gridMET ETo, the ASCE grass reference), or `{file, column}`; the column is
the user's station, catchment or place by default. It goes with any weather source, or alone. Basin Ledger sets it on
`atmosphere_bottom_air__reference_evapotranspiration_volume_flux` (m s-1, design 0028's name [A: name]) as the day's
mean rate all day [A], and, set, it wins over a component's own estimate from the other weather. Refused: a component
that takes none, a constant input giving it too, a run day missing from the file, and `[weather.change]` to
temperature, solar radiation, humidity or wind (the file's ET wouldn't follow the scenario's weather; a change to
precipitation alone is accepted). SWAT+'s own PET isn't passed: SWAT+ computes it in its day, after the users'.

**A daily component's weather** (design 0028, B0; Dec 6, 2026: a town's supply system steps a day). A component whose
time step is a day takes each weather input as the day's mean (24 hours, each at its start) instead of the value at
its step's start, 00:00, which on a SWAT+ station's hourly curve is near the day's minimum. The mean temperature is
then the station's mean of its maximum and minimum; where the component takes them, it also gets the day's maximum
and minimum, `atmosphere_bottom_air__diurnal_max_of_temperature` and `__min_of_temperature` (degC: a station's own; an hourly
place's or catchment's extremes). Humidity, precipitation, solar radiation and wind are the day's means; reference
ET, when set, is the file's day. An hourly component is as before.

Units are converted on reading (`units.py`): m3 d-1, L s-1, kW and kg d-1 are accepted, and anything else is
refused. Names follow the [CSDMS Standard Names](https://csdms.colorado.edu/wiki/CSDMS_Standard_Names) pattern.

**The user's balance.** Every step, withdrawal + inflow + gain = consumption + return + change in storage (inflow
only for a user a plant's outfall feeds). The interface checks
it on each step, to a relative 1e-9, and refuses a component that doesn't close. `CoolingWaterBmi` closes with its
condensate mapped as a gain.

**Hourly to daily.** The hydrologic models step daily, and users usually step hourly. `WaterUser.advance_day(d)` steps
the component from wherever it is to the end of day *d*, setting its inputs before each step (hourly weather from the
shared forcing, limits from the rules). After each step it reads the rates, which describe the step just ended, and
multiplies by the step length:

- volumes (m3) are summed: the daily models get the day's total, or the day's mean rate as total / 86,400 s;
- constituent masses (kg) are summed. The day's concentration in the return is mass / return volume, never a mean of
  hourly concentrations;
- return temperature is flow-weighted: the sum of return volume × temperature, over the return volume (a heat
  balance);
- electricity is summed to MWh.

A component with a daily or other step works the same way. The driver only asks it to reach the end of the day.

**Routing.** Each user's config names where its withdrawal comes from and where its return goes:

- `well:<name>`: pumped from a MODFLOW 6 well;
- `wellfield:<name>`: pumped from several MODFLOW 6 wells by fixed shares (`[[wellfields]]`; Dec 19, 2026): a
  water system reporting one total over its wells. Each well is booked as its own `well:` route, the wellfield as
  their sum (docs/design/wellfields.md);
- `swat:place_of_use:<name>`: a SWAT+ water allocation demand, taken the same day from its channel, or from its
  reservoir (`{name, reservoir = "res30"}`, Nov 25, 2026). A channel's is taken from its outflow after routing. A
  reservoir's is taken from its storage after the day's inflow and before its release. What the source couldn't
  supply is entered as a shortfall. The places of use are added to the run's copy of the project from the config
  (`[swatplus] places_of_use`). Several on one channel or reservoir share its point of diversion, and SWAT+ serves
  them in the config's order, so the first listed is the senior: it takes what it asks, and the next takes what it
  asks of the rest. Places of use on more than one channel or reservoir need swatplus-bmi 0.14.0 or later. SWAT+
  62.0.1's wallo_withdraw.f90 gives a place of use on any point of diversion but the first another's demand or none,
  which 0.14.0 patches, and an older swatplus-bmi is refused them at start-up (Nov 25, 2026).

  **Over several channels** (design 0028, B14; Dec 6, 2026): `{name, channels = [{channel, weight}, ...]}` is an
  intake on each channel, `<name>_1`, `<name>_2`, ... in the order given (each served as any other on its channel),
  and the route `swat:place_of_use:<name>` a group of them, as a well over several cells: its request split by the
  weights (normalized), and its `requested`, `delivered` and `shortfall` the intakes' added up (`requested =
  delivered + shortfall`). So a small user (livestock, small irrigation) draws on the streams it lies along, not all
  on one outlet. Not built [A]: such a place with transport or salt (its water's mixed concentration), a transfer
  taking from one, and one in a scenario.

  A user drawing from one only learns what it got after SWAT+'s day, but its return enters SWAT+ before that day. So
  its day scales by the share delivered: consumption, gain, storage, and the return with its loads and heat, as a
  withdrawal limit scales a day. Its return is then held overnight and leaves the next day (Andrew, Nov 25, 2026).
  The ledger books `user:<name>:delivered`, `:unmet`, `:delivered_share`, `:return_due`, `:return_sent` and
  `:return_held`, and closes two pairs every day: what it asked = delivered + unmet, and delivered = consumption met
  + return due + storage less gain met. So no user returns water its intake never delivered. Before this, the
  Virginia study's Lake Pelham intake got 8,697 m3 of the 870,385 it asked, and its plant still returned 829,326 m3.
  A return held on the run's last day stays in `:return_held`. A restart carries it. A user on a utility, or drawing
  from a well, returns as before;
- `swat:point_source:<name>`: a SWAT+ daily point source into its channel (`[swatplus] point_sources`);
- `ground:<name>`: a return into an aquifer cell (`[[ground]]`; Nov 25, 2026), for septic drainfields, a system's
  leaks and, later, land application.
  - Basin Ledger adds a WEL entry at the cell, in a package of its own (`wel_ground`), injecting the return the same
    day. MODFLOW 6 delivers it exactly, and its budget, and so the groundwater closure, take it in. The ledger pairs
    requested and delivered. The whole-basin balance books it as `returns_to_ground`, and the capture analysis as
    `from_returns`.
  - A house pumping its own well and returning to a drainfield near it is two entries in different cells: the
    well's withdrawal and the field's injection, each counted once.
  - Chosen over a return into an HRU's soil: a drainfield is below the root zone, so its water belongs to the aquifer
    cell, and swatplus-bmi sets no soil water. The cell's layer is the study's to give (the top active layer, as a
    rule).
  - With transport and salt (0.17.0), a return carries a concentration on its WEL entry (Mass through the
    human-system routes).
  - Over several cells (`cells = [[layer, row, col, weight], ...]` or a CSV; `[[wells]]` too; Nov 25, 2026): the
    route's request splits by weight into a WEL entry per cell, and its delivered is their sum. This serves a
    town's septic water and leaks across its service area, and domestic wells grouped by HUC-12. With transport
    (0.17.0) a well over several cells takes each cell's concentration by what it gave;
  - Set at once (design 0028, B12; Dec 6, 2026): each day the router reads a WEL package's nodes once, writes its
    `Q` once with every well's and ground return's rate, and reads its simulated flows once, so a day costs the
    entries, not their square. Writing the whole array for each entry ran tens of thousands of home-well cells at
    minutes a day. The rates are the same, and the runs unchanged to the bit;
- `outfall:<name>`: a return entered in the ledger only;
- no route (design 0028, B13): a user that returns nothing (livestock, a reported irrigator) leaves `return` out,
  in place of a dummy `outfall:<name>_none`; it reads as `none:<name>`, and a return on any day is refused (it
  needs a route). Placement's `return = "none"` writes such a user;
- `utility:<name>`: the utility chain.

**Returns by destination** (design 0028, B1). A user may send the parts of its return its component reports by
destination to their own routes: `sewer_return` (a `utility:` route), `stream_return` (a `swat:point_source:`, an
`outfall:` or a HEC-RAS lateral, `ras:<name>`), `ground_return` (a `ground:` route) and `land_return` (a `land:` route), each apart from `return` and
from the others. The rest goes to `return`; a part its component reports with no route stays in the rest. A part its
component doesn't report is refused, and so is a part without its share of each constituent the return reports (its
mass couldn't be split). Each route gets `user:<n>:return_to:<route>` and `user:<n>:<sp>:kg_to:<route>`, and
`return` (or, held, `return_sent`) = the sum of the `return_to`. Where the user's return is held overnight (a user on
an intake, a water system or a site's storage, or putting water on the land), its parts are held with it at the share
delivered and leave the next day together; a user on a system returning to its sewer is held whole once it has a
part, since the parts leave before the system's share is known. A part's heat is the return's mean temperature by its
volume [A], unless its component reports the part's own (`water_user_<dest>_return_water__temperature`, or mapped,
`variables.<dest>_temperature`): then that part's route carries its water at its own temperature, held overnight at
the share as its water is, and the return's route carries the rest of the return's heat, so the routes carry the
return's heat once and the grid's sensible tie, on the whole return, is unchanged (Dec 14, 2026, for the Saline-Raisin
campus: its condensate at 15 C to a stormwater outlet's lateral, its staff water to the sanitary outfall's). With no
part reporting its own temperature every route is at the mean, as before, to the bit. A land part is held as a return to the land is, and carries what its component reports in it, or its water at
the `[[land]]` entry's or its source's concentration [A]; a user has one land route. `[salt]` reads a point source's
part (`kg_to`), so a user returning there and to the ground is no longer refused. Each route gets `requested` and
`delivered` accounts in the ledger, paired every day.

**Ground and land returns that leave the area** (design 0028; Dec 6, 2026, asked for Little River's standalone chain
check). A user's `ground_return` and `land_return`, a system component's `ground_to` and `land_to`, and a class of
customers' `land_to` may be
`offsite:<name>` as well as a `ground:` or `land:` route, as `outfall` and sources already may. The water (and, with
transport, its mass: `kg_to:<route>`, a system's `to_ground:<route>:kg`) is booked as leaving the area and needs no
model, so a run with none (users and systems alone) takes a town's septic water, leaks and lawns' water. A `ground:` or
`land:` route still needs its model. In a coupled run, water sent offsite never reaches the aquifer or the land: it is
for a service area outside the models' domain, or a run with no models. A land part offsite isn't held as one onto
the land is [A].

**A `user:` route** (design 0028, B2). A user's `return` may be `user:<name>`: that user takes it in as its inflow,
as a system's `outfall = "user:<name>"` feeds a lagoon (A plant's outfall into a water user). The fed user states no
withdrawal; it reads `user:<sender>`, and steps after the users and the plants' release, on what its sender sent
that day (its return, or held, what it sends today). One sender a user (a plant or a user), and a fed user returns to
the models. The sender books `user:<s>:return_to:user:<n>` and `user:<s>:<sp>:kg_to:user:<n>`, paired with the fed
user's `inflow` and, with transport, its `intake:<sp>:kg`; the fed user's intake concentration is what the sender's
water carried that day (none on a day it sent nothing [A]), and a sender reporting no carried species is refused. A
replay of a user fed by another user with transport is refused. Asked for a food plant's wastewater into its own
lagoon.

**Delivered water back to the user** (design 0028, B4). A well pumps less than asked where its package lets it: a
WEL package with `AUTO_FLOW_REDUCE` as the head nears a cell's bottom, a multi-aquifer well by a shut-off or its rate
scaling. Such a well route books what it couldn't pump, `route:well:<name>:shortfall`, and pairs `requested =
delivered + shortfall`; any other well route still pairs `requested = delivered` exactly. A component that takes
`water_user_water__delivered_volume_flux` gets what its source delivered yesterday, the day's mean rate (NaN on the
run's first day, for all of it), so a user that keeps state (a tank, a deficit) carries what it actually got. The day's
value is booked `user:<n>:delivered_back`: a user scaled by delivery (an intake, a system, a storage unit, the land)
gets its delivered water; a user on a reducing well its withdrawal at the share its route pumped; any other its
withdrawal [A]. The user's own day isn't scaled: what it returned that day stands, and the route's shortfall says how
much of it the aquifer never gave. At MODFLOW 6's own steps a well's water is held to the period's end, so the user
gets its withdrawal [A]. A user with wells as arrays gets the scalar at its route's share, not each well's [A].

**Wells as arrays** (design 0028, B7). A user whose component holds its wells as arrays, one value a well on a grid
of points (waterledger-models' `HomeWellsBmi`, a group of homes each on its own well), reports each well's
withdrawal (`water_user_well_water__withdrawal_volume_flux`) and, for its homes' septic,
`water_user_well_water__ground_return_volume_flux`. Its `points` CSV gives each well's cell, one of its withdrawal's
`[[wells]]` cells, and its home's septic cell, one of its ground route's cells (its `return` or `ground_return`),
in the component's order or by the component's `well_ids()` (an `id` column). Each day Basin Ledger:
- sets `water_user_well_water__head` to each well's cell's head at the day's start (MODFLOW 6's latest), read once
  a day for all of them, and, with transport, `water_user_intake_water_<sp>__mass_concentration` to each well's
  cell's concentration, as arrays;
- sums each well's withdrawal and each home's septic onto its own cell's WEL entry (`Router.request_split`), so the
  package is set once a day (B12), not split by the route's weights; the arrays must sum to the user's withdrawal
  and to its water on the ground route, or the day is refused;
- books its intake's mass as each well's water at its own cell's concentration, and the counts it reports
  (`water_user_wells__short_count`, `__dry_count`, `__over_standard_count`) as `user:<n>:wells:<count>`, the day's
  mean.
A septic route's water all takes the route's concentration, so the mass splits with the water. Where the user's
return is held overnight (outdoor water onto the land), each home's septic is held at the share delivered and set
on its cell the next day. A restart carries the component by its own state (`get_state`, `set_state`), since its
wells' past heads aren't kept; a component without them is refused. A replay running one again is refused.
Asked Dec 6 for the Rappahannock study's homes.

**The utility chain** (`chain.py`, built in its first form) is accounting, not a model:

- **source:** the utility's withdrawal, split among its wells, intakes, and sources outside the basin;
- **distribution losses;**
- **users:** every water user, plus the system's existing demand, as a daily series;
- **sewer:** with inflow and infiltration;
- **wastewater plant;**
- **outfall:** a SWAT+ point source, with loads and temperature.

Each link is a ledger pair. A user on municipal supply is routed `utility:<system>`, and the chain places the water.
A user with its own wells or intake is routed directly.

**Water systems with customers (designed and built Nov 25, 2026, for the Virginia study's towns; `chain.py`, `tests/test_chain.py`, `tests/test_systems.py`).** Andrew's principle:
Basin Ledger is the link between the natural and human systems, so every water use goes through it, because a
scenario changes users. A town is one system: its sources, its customers, and where their water goes. A new
customer, a data center, adds to the system's demand and is drawn from the same sources. The `[[utilities]]` table
grows, and an old config means what it did (its `demand` a class of existing customers, `sewered` its sewered
share, the rest consumed).

- **Customers** (`customers = [{name, demand, sewered, septic, septic_to, land, land_to, consumed}]`). A class's
  demand is a constant (m3 s-1), 12 monthly values (m3 s-1, the same each day of the month) or a daily CSV (date,
  m3). Its water splits four ways, summing to 1:
  - `sewered`, to the plant;
  - `septic`, to the ground through `septic_to` (a `ground:` route);
  - `land`, onto the land through `land_to` (below);
  - `consumed`, outdoor use: the rest where it isn't stated. A rest within 1e-9 below zero (0.9 and 0.1 leave
    -2.8e-17 in floats) is none.

  Users on the system (`utility:<name>`) add their withdrawal to the demand, and their return goes to the sewer.
- **A class's water put on the land** (`land`, `land_to`; built Dec 27, 2026; `tests/test_chain.py`,
  `tests/test_site_land_route.py`, `tests/test_systems.py`). A record-driven class can irrigate: a reclaimed-water
  system whose record is a daily CSV, on a SWMM site's named subcatchments and on SWAT+'s fields, in place of
  booking that water as consumed.

  ```toml
  [[utilities]]
  name = "city_reuse"
  sources = [{route = "effluent:city", share = 1.0}]
  outfall = "offsite:city_reuse_sewer"
  customers = [
    {name = "reclaimed", demand = "reuse.csv", sewered = 0.0, land = 1.0, land_to = "land:the_site:city_reuse"},
  ]
  ```

  - `land` is the class's share (0 to 1, default 0). `land_to` sits on the class beside it, as `septic_to` sits
    beside `septic`, and takes what a component system's `land_to` takes: a `land:<name>` route (SWAT+'s fields,
    `[[land]]`), `land:<site>:<group>` (a SWMM site's `[[sites.watering]]` group with no file), `offsite:<name>`, or
    a list of `{route, share}` with shares summing to 1. `land_to` means one thing on both paths: where the water
    put on the land goes. It sits with whatever states the land water: the class's `land` share here, the
    component's land return on a component system (which has no classes). Classes may name different routes, or
    the same one.
  - Booked and delivered as a component's land return is. Under `utility:<name>:`, the class's water at the day's
    share delivered is `land:<class>`, in the class's pair (`delivered:<class>` = `sewered:` + `septic:` + `land:` +
    `consumed:<class>`); the classes' sum is `held_to_land`, held overnight; the next day each route's part is
    `to_land:<route>` and the route's request (`route:<route>:requested` and `delivered`), so a site's watering
    group and SWAT+'s `[[land]]` take it as they take a component's. A short day puts on the day's share. A class
    with `land` books its routes every day, a zero on a day with none, as a class's septic water is booked.
  - A restart carries the water held (`basin.json`, the system's held `land`), and its ledger is the unbroken
    run's to the byte.
  - A system with no `land` share books the accounts, pairs and values it did before, to the bit.
  - Refused: `land` with no `land_to`; `land_to` with no `land` above zero; a `land_to` route that isn't `land:` or
    `offsite:`, a list whose shares don't sum to 1 or that names a route twice; shares that don't sum to 1;
    `land_to` on a system with no component (it goes on the class); `customers` beside `component`, as before; and
    with transport, a class with `land`: its mass isn't built, as a component's returns' mass isn't [A].
- **Losses.** `losses` is a share of production. `leaks = {share, to}` sends that share of the losses to the ground,
  and the rest is unaccounted water, booked as consumed.
- **Sources.** Either shares (a constant, or 12 monthly values that sum to 1 each month), so a reported history
  reproduces, or `priority` and `capacity` (m3 s-1): the first source up to its capacity, then the next. Shares
  can also come from a dated table (`shares = "file.csv"`: a date, then a column per source's route, each row
  summing to 1 and held until the next date; Nov 25, 2026). A system whose split changes over the years uses it:
  Culpeper's wells start in 2015, Lake Mooney's plant in 2018, and Motts Run's river and reservoir split moves
  year to year. A day before the table's first date is refused. Shares and
  priorities don't mix within a system. Production asked = demand / (1 - losses). A source can be any withdrawal
  route (`swat:place_of_use:`, `well:`, `offsite:`, an import), or `effluent:<system>`, another system's treated
  plant outflow, taken before it reaches its outfall (reuse: a data center supplied from a town's plant).
- **A system's demand from a component** (design 0028, B3; Andrew's decision 3, Dec 6, 2026: split by job). With
  `component = "package.module:Class"` (and `config`, `forcing`, `inputs` and `variables`, as a user's), the town's
  own demand, losses and returns come from a BMI component stepped through each day before the systems plan; the
  chain keeps its sources and their split, the users on its tap, sales, reuse, the overnight hold, the shortfall and
  the routes. The chain never models demand, and the component never chooses a route. `customers`, `demand`,
  `sewered`, `losses`, `leaks` and `septic_effluent` are the component's job, and refused beside it. The chain reads
  the component's production (`withdrawal`), its classes (`water_user_<class>_water__volume_flux`, class indoor,
  outdoor, pool or commercial), its losses (`water_user_loss_water__volume_flux`), its returns by destination
  (`water_user_water__<dest>_return_volume_flux`: `sewer` to the plant, `ground` to `ground_to`, a `ground:` route for
  septic water and leaks, `land` to `land_to`, a `land:` route for lawns; either may be `offsite:<name>`, leaving the
  area, under Returns by destination, or a list of `{route, share}` with shares summing to 1, each route its share of
  the day's water: a town's lawns on a SWMM site, `land:<site>:<group>`, and on SWAT+'s fields, each booked on its own
  route, Dec 17, 2026), its consumption, and what it reports
  beside (each class's unmet demand, in delivered water, as `component:unmet_delivered:<class>`, and its total unmet demand, in production, as `component:unmet_production`: booked as given and never added together; `water_user_water__day_over_mean_ratio`). Under
  `utility:<name>:component:`: its `withdrawal` and `loss` asked, and at the day's share delivered its `delivered` =
  `sewer` + `ground` + `land` + `consumed` + `storage_less_gain`; its classes are the system's `demand:<class>` and
  `delivered:<class>`, and its losses delivered (`loss_met`) join the system's `losses` beside the users' share.
  The users on its tap are asked at its loss share of the day [A]. Its ground and land returns leave the next day.
  A return to a destination with no route, a return elsewhere, and classes and losses that aren't its production
  are refused on the day. A restriction rule's `cut = {outdoor = ...}` reaches it as
  `water_user_outdoor_water__restriction_fraction` (another class is refused). **A campus inside its city's record**:
  `customers_in_record = true` (every user on its tap) or a list of users sets
  `water_user_customer_water__withdrawal_volume_flux` and `__return_volume_flux` on the component each day, their
  sums over those users, and books its `from_indoor` and `uncovered` (`water_user_customer_water__<>_volume_flux`
  [A]); the component's production plus their withdrawal is then its record. A restart fast-forwards it with the
  saved ledger's inputs. Not built: its mass with transport (refused), replays (refused), and a component's
  constrained mode's totals from a run of its own (B20: until then the study writes them into its config).
  `basinledger.testing:SyntheticTown` stands in for waterledger-models' SupplySystemBmi with its names.
- **Wholesale** (design 0028, B16; asked Dec 6, 2026, for the Little River study). A source may be another
  system's tap, `utility:<seller>`, by share or in priority like any other. The buyer's day asks the seller for its part of production; the sale joins the seller's demand beside its
  classes and users (`utility:<seller>:sales`, `:sale:<buyer>`), so the seller produces it from its own sources with
  its own losses [A] (a master meter at the seller's tap). What the seller delivered of it, at the seller's share, is
  what the buyer's source delivered, and a short seller makes a short buyer. Booked at both ends and paired:
  `utility:<seller>:sale:<buyer>` = `utility:<buyer>:source:utility:<seller>:requested`, and the same for delivered.
  Buyers plan their day before their sellers and sellers settle before their buyers, whatever the config's order
  (`chain.ordered`); a system buying from itself, or a cycle of sales, is refused. With transport the sale carries the
  seller's mixed water of the day (`utility:<seller>:<sp>:sale:<buyer>:kg` = the buyer's source's kg). Before this, a
  study took sales off the seller's record and bought from `offsite:`, which left the seller's wells under-pumping
  by its sales.
- **A sewer split across plants** (design 0028, B17; asked Dec 6, 2026, for the Little River study).
  `outfalls = [{route, share, effluent, temperature}, ...]` in place of `outfall`: each share a constant or 12
  monthly values summing to 1, or dated in `outfall_shares = "file.csv"` (date, a column per outfall's route, each row
  summing to 1 and held to the next date). Yesterday's sewer leaves through each plant at the day's share, each at
  its own effluent (its `effluent` over the system's, by species) and its own temperature (stated per outfall, only
  for a SWAT+ point source). Reuse takes from every plant in proportion to its outflow, at its own concentration
  [A], so the reusing system gets the plants' water mixed by their outflow. Booked under `utility:<name>:`:
  `plant:<route>:outflow` = `outfall:<route>` + `plant:<route>:reuse` for each plant, and the system's
  `plant_outflow`, `outfall` and `reuse` are their sums (with transport, `<sp>:outfall:<route>:kg` sums to
  `<sp>:outfall:kg`). A point source's load and the salt take each plant's own. A user (`user:<name>`) can't be one
  of several outfalls. Several systems into one plant already sum on the plant's route; before this a shared
  sewershed went to its largest plant, the totals right and each plant's share wrong.
- **Shortfall.** What the sources delivered is known only after the models' day. So the system's day scales by
  production delivered / asked:
  - each class and user gets that share, and the rest is unmet;
  - losses, sewer, septic and consumption scale with it;
  - a user on the system scales as a user on a short intake does (0.13.0).

  A priority system can't make up a short source the same day; the shortfall is booked.
- **Returns leave the next day,** as a short intake's do (Andrew's choice for 0.13.0): the plant's outflow, septic
  water and leaks are held overnight. So yesterday's sewer is today's plant outflow, less what other systems take
  from it as reuse, which is known at the day's start. The plant's inflow beyond the customers' sewered water
  (inflow and infiltration) stays out by default, since the models already carry it. `infiltration` (m3 s-1) still
  adds it as water from outside where a study wants it: a constant, 12 monthly values, or a dated CSV (`date,m3_s`,
  each row held to the next date) (design 0028, B18; asked Dec 6, 2026, for the Little River study, whose plants run
  lower in summer than their towns' water use explains). It is a series the study states with its source [A], not a
  constant fitted beside a flat indoor class: the two are collinear, and the fit gives the constant what is the
  class's. It carries no mass [A]. The process version, groundwater into sewers from MODFLOW 6 drains (B5) and
  rain-derived inflow from a sewershed model, is for later.
- **Ledger** (`utility:<name>:`), every day, closing:
  - production asked and delivered by source, and the share;
  - each class's demand, delivered, sewered, septic and consumed;
  - losses as leaks and unaccounted;
  - the sewer, the plant's outflow, its reuse and its outfall, and what is held overnight.

  Pairs: production = delivered + losses; delivered = the classes' and users' delivered; each class's delivered =
  sewered + septic + consumed; losses = leaks + unaccounted; and the plant's outflow = outfall + reuse. A restart
  carries what is held.
- **Constituents** (0.17.0): the sources' concentrations mixed by what each delivered, each class's returns at a
  stated concentration or the mixed water's (Mass through the human-system routes).
- **Into a water user** (Dec 5, 2026): `outfall = "user:<name>"` hands the plant's outflow to a water user's
  component, a lagoon that holds it for months, in place of a stream (A plant's outfall into a water user).
- **Not built:** a short source made up by the next in priority the same day; a plant's own consumption.

**Feedback rules** (`rules.py`) run at the pause before each day, on yesterday's state:

- **curtailment:** cap a user's withdrawal after low flow in a channel;
- **dry mode:** run a user dry after low flow;
- **drawdown limit:** cap a user's withdrawal after a low head in a cell.

A study can add its own rule as a function in its example folder. When rules disagree, the strictest control wins.
The ledger records each rule's decision every day. A rule asking a user for a control the component doesn't take is
refused when the run starts.

## A nested site: EPA SWMM 5 (first step built Nov 30, 2026; released in 0.25.0)

A campus, or any site, modeled in SWMM at its own time step inside the basin's day, through
[epaswmm-bmi](https://github.com/northlinehydrology/epaswmm-bmi) (`coupling/swmm.py`, `[[sites]]`). epaswmm-bmi's own
note on the coupling is `docs/basinledger-coupling.md` there.

- **The day.** After the users and the utility chains, before the surface model, each site marks the day's start and
  runs to midnight (`update_until`, SWMM's last routing step cut to land on it). The driver books what SWMM booked,
  volumes and masses since the mark, never a rate times a day: SWMM integrates its drainage volumes as trapezoids and
  its outfall loads as rectangles, and epaswmm-bmi passes both on as SWMM summed them.
- **Where its water goes.** Each outfall's volume is requested on its route, a SWAT+ point source on the channel it
  drains to (delivered the same day), or `outfall:` or `offsite:`; its loads are booked beside it
  (`site:<name>:outfall:<o>:<pollutant>:kg`). Flooded water goes on a route too, unless SWMM ponds it. All of SWMM's
  outflow must leave through the outfalls the config routes (`site:<name>:outflow_elsewhere` must be zero).
- **Recharge.** Infiltration under each subcatchment and seepage from each storage unit go to MODFLOW 6's recharge on
  the cells a map gives them, added to the basin's recharge on those cells. Each subcatchment's mapped area is held to
  SWMM's (`area_rtol`), and the map places each object's own volume (`AreaMap.conserving`); the ledger pairs
  `recharge:received` with every sender. A SWMM aquifer (`[GROUNDWATER]`) under a coupled MODFLOW 6 is refused: one
  owner per process. Infiltration is the upper bound on recharge, since SWMM without an aquifer has no soil
  evaporation (epaswmm-bmi's `docs/groundwater-hooks.md` has the way to the better link).
- **A fixed routing step for seeping ponds (Andrew, Dec 2, 2026; released in 0.26.0).** SWMM computes a storage unit's seepage rate once
  a step and sums it per unit as that rate times the step (node.c), while dynamic wave's volume update takes the mean
  of the last step's rate and this one's (dynwave.c), as the system's terms do (routing.c). With a variable step the
  unit's own sum is short of what left: in the synthetic campus, 59.16 m3 by the pond's sum against 61.15 m3 by the
  system's term over 60 days. A site whose ponds seep to MODFLOW 6 must route with a fixed step (`VARIABLE_STEP 0`),
  refused at start-up otherwise; then each pond's sum is what left it and what its cells get, for every pond. Fixed
  steps of 30, 15 and 5 s all give the pond 59.2 m3, so the variable step's extra 2 m3 came from its step-to-step
  swings, not the physics. The synthetic campus routes at a fixed 15 s (SWMM's routing error 0.000%). A conduit's
  seepage (`[LOSSES]`) is refused beside MODFLOW 6 until it has cells. Without MODFLOW 6 any step is allowed, and
  where a unit's sum isn't what left (a variable step with a seeping pond, or a seeping conduit) the site books the
  system's term.
- **Water drawn from a storage unit (Dec 2, 2026).** A user may draw from a storage unit the site lists in
  `withdrawals` (each with its minimum depth): `swmm:<site>:<unit>` as its withdrawal, taken by SWMM a routing step at
  a time while the unit is above its minimum, never more than it holds (epaswmm-bmi's storage withdrawals). What it
  gave is the route's `delivered` and the site's `withdrawal`, the rest a `shortfall`; the user's day is scaled by
  the share and its return held overnight, as on a SWAT+ intake (components-and-links.md, round B as built).
- **The site's own balance**, each day: precipitation, dry-weather, groundwater, RDII and external inflow, against
  evaporation, infiltration, seepage, snow removed, outflow, flooding, withdrawals, the change in storage, the water between
  SWMM's runoff and routing clocks at midnight, and SWMM's own continuity error (`site:<name>:swmm_residual`). The pair
  closes by construction; SWMM's error is what it is, recorded, not corrected.
- **The footprint (built Dec 1, 2026).** The site's land is SWMM's, so SWAT+ mustn't count it too. A study names,
  for each SWAT+ HRU the site sits on, the area of it under the site (`footprint`, a CSV of hru and area_m2), or says
  the land is outside SWAT+'s project (`footprint = "outside"`: cut out of its delineation, or above an inlet). With
  SWAT+ as the surface model a site must say one or the other. Basin Ledger then hands the land over in the run's copy
  (`swatplus.replace_land`):
  - each HRU keeps its area, parameters and calibration, so SWAT+ computes it per area as before. Its routing unit
    adds up its output times `frac x unit area / HRU area` (`ru_control.f90`), so the HRU's share (`rout_unit.ele`
    frac) is set to make that factor the part outside the site;
  - each aquifer the routing unit recharges loses the land routed to it (`aquifer.con` area), so its recharge falls
    by the site's percolation and is spread over the ground still feeding it. Where the unit is one HRU its recharge
    per area stays as before; where the unit has several, it becomes the rest of the unit's average, as it should;
  - shrinking the HRU's own area was tried and refused: SWAT+ takes an HRU's channel length from its area
    (`time_conc_init.f90`, `0.5 x sqrt(area / 2)`), so a smaller HRU also drains faster, and is no longer less of the
    same land;
  - the footprint's total is held to SWMM's subcatchments' area (`area_rtol`), and on the HRU recharge path each HRU's
    source area is its routed part, so the study's map must leave the site's ground out;
  - what the land does in SWAT+'s terms is booked beside what SWMM does with it, for comparison
    (`site:<name>:swat_land:percolation` and `:et`, m3): SWAT+ still computes it, and routes none of it.

  Checked on Osu_1hru with 3.25 of its 10 ha handed over, a year of SWAT+: the HRU's percolation and ET identical to the
  byte every day, the aquifer's recharge per area within SWAT+'s float32, the channel's inflow 0.70 of the whole on
  every day with flow, while rain on the channel itself, rightly, doesn't scale. Checked on a project with real
  routing units (`tests/test_footprint_projects.py`, any SWAT+ project named by `BASINLEDGER_SWATPLUS_PROJECT`; run
  on a 2,371-HRU, 35-unit project, two headwater units of 54 and 69 HRUs, half of one HRU, a whole one and 30% of a
  third handed over, a year): every HRU identical to the byte; each aquifer's recharge lower by the site's
  percolation, and each unit's channel inflow lower by the site's runoff, lateral and tile flow and the aquifer's
  lower outflow, every day, to SWAT+'s float32; every other aquifer, and every channel not downstream, identical to
  the byte. Refused for now with a footprint:
  `[groundwater_to_soil]`, `[irrigation]`, `[riparian_et]` and the whole-basin and recirculation outputs, which read
  whole HRUs; a `[[land]]` entry on an HRU under a footprint (it puts water on whole HRUs; refused naming the HRUs
  and the sites, Dec 17, 2026: beside a footprint `[[land]]` is allowed on the HRUs no footprint touches, and a site's
  own lawns are its `[[sites.watering]]`); and HRUs routed other than through a routing unit.
- **Checks at start-up:** SWMM starts on the run's first day at 00:00 and runs long enough; every outfall has a route
  and every routed outfall exists; flooded water has a route or ponds; the map's areas match; the mapped cells are in
  the recharge package; the footprint's area matches SWMM's.
- **Not built yet:**
  - the footprint under a NextGen replay (the footprint's share of its catchment's output taken off afterward: an
    approximation, undecided);
  - sites under a NextGen replay;
  - a site's outfall into another site's node (below).

### Several sites, each in a process of its own (designed and built Dec 2, 2026, for the Little River study; ported to 0.28.0 Dec 3; released in 0.29.0)

A study of a corridor has a SWMM model per campus, several on one creek, at every scenario level. swmm-toolkit holds
one model per process (its solver's state is the library's globals), so each `[[sites]]` entry runs in a worker
process of its own (`coupling/site_worker.py`), with epaswmm-bmi inside it, and the driver exchanges with each worker
every day.

- **One path for one site or many.** Every site runs in a worker, a run with one site too, so there's one way a site
  runs and the golden references test it. A site's numbers cross the process boundary as float64 pickles, exactly:
  a run with one site gives the same ledger and series as 0.28.0's in-process site, to the byte (`tests/golden`).
- **What the worker holds.** epaswmm-bmi's model and the code that reads it (`SwmmSite`), nothing of MODFLOW 6's or
  SWAT+'s. The driver keeps a stand-in (`SiteWorker`) with the site's fixed facts and everything that needs the other
  models: the recharge map onto MODFLOW 6's cells, the rain's bound against SWAT+'s, the routes.
- **What crosses**, at start-up: in, the site's config, the run's start, length and folder, whether MODFLOW 6 is
  coupled, and each gage's hourly rain for the whole run (written into the run's copy of the .inp, as before); out,
  the site's fixed facts (outfalls, pollutants and their units, subcatchments and their areas, storage units, gages,
  nodes and their inflow indices, the routing step, whether it varies, the .inp's own inflows, ponding) and the
  storage depths at the start. Each day: in, the day, each node route's inflow rate and each storage unit's withdrawal rate;
  out, the day as SWMM booked it (`SiteDay`: outfall volumes, loads, the balance terms, infiltration and seepage per
  object, the rain set, what users took from each storage unit) and each storage unit's depth at midnight. At a save:
  out, what a restart needs to replay the site (its .inp's hash, each day's inflows and withdrawals as set, the rain so
  far); at a restart: in, that, replayed in the worker before the first day, so the site carries on to the byte. At
  the end: finalize, SWMM's report and output written as before.
- **The day.** Each node route's rate and each withdrawal's are worked out in the driver, then every site is sent its day at once and the
  answers are read back in the config's order: the sites run side by side (a run with five campuses takes about the
  time of the slowest on five cores), and the ledger is booked in the same order whichever finishes first. No site's
  day depends on another's: a site's water leaves on routes to SWAT+, MODFLOW 6's recharge and the ledger, none into
  another site's nodes the same day; a user drawing from a site's pond takes what it gave the same day, its return
  held overnight, as with one site.
- **Starting the worker.** `subprocess` runs `python -P -m basinledger.coupling.site_worker` with the driver's own
  interpreter and the driver's own basinledger first on `PYTHONPATH` (the same code however the driver found it,
  nothing imported from the working folder), not `multiprocessing`: a fresh interpreter on every platform (Windows has no fork, macOS spawns), no
  re-import of the study's own script (multiprocessing's spawn runs an unguarded `__main__` again in each worker, which
  would start the study again), and allowed inside a scenario's case, which already runs in a process of its own. The
  messages go over the worker's stdin and stdout as length-prefixed pickles. The worker moves its stdout aside first
  (fd 1 onto stderr, `SetStdHandle` on Windows through the C runtime's `dup2`), so nothing SWMM's library prints can
  get into the messages; its stderr goes to `sites/<name>/worker.log` in the run's folder.
- **Failure.** A refusal at start-up or a SWMM error mid-run, raised in the worker, comes back as the same exception
  with the same message, raised in the driver at the call that made it: start-up collects a site's refusals with the
  rest (`basinledger check` lists them), and a run stops on the day with SWMM's own error. A worker that dies without a
  word (a crash in the library, killed from outside) stops the run with the site's name, the day, its exit code and
  the end of its log. A warning in the worker is raised again in the driver.
- **No orphan processes.** `Basin.finalize` finalizes every worker, one failing not keeping the rest open: it asks for
  SWMM's finalize, waits, and kills a worker that doesn't answer. A worker still alive when the driver's process exits
  is killed (`atexit`), and a worker exits by itself when its stdin closes, so one whose driver was killed outright
  doesn't outlive it.
- **Several sites in one basin.**
  - names are unique, and each site's run folder is `sites/<name>`;
  - two sites' footprints may share an HRU, but their land on it can't add up to more than its area (refused at
    start-up, naming the sites), and the HRU's share is lowered by both;
  - two sites' recharge maps may share cells, their recharge added, as the basin's is to a site's;
  - two sites' outfalls may go to one point source, their water and loads added; each site's balance is its own
    (`site:<name>:in`), and the basin's closes on all of them;
  - MODFLOW 6 at daily steps or at its own (`[modflow6] steps = "own"`) takes every site's recharge on its cells,
    held to the step's end in the second case, as for one site.
- **Not here:** a site's outfall into another site's node (each site's day runs at once, so the second would need
  the first's water the same day: a route that waits a day, or an order among sites; neither asked for yet).
- **Tested** (`tests/test_sites.py`; the example `examples/synthetic/campuses.toml`, two campuses on Osu_1hru's
  cha01): the golden references of the five one-site examples (a user drawing from the pond among them), identical to
  0.28.0's to the byte through the worker; the one-site examples and the two campuses restarting as the unbroken run,
  to the byte (`tests/test_restart.py`);
  two campuses on one channel through a point source each, on one point source together, and on two channels (a
  copy of Osu_1hru with a second channel below cha01), each site's balance and every link closing every day; a site
  beside another books what it books alone, to the byte; two sites over MODFLOW 6 daily, at its own monthly steps,
  and alone; footprints beyond an HRU's area refused; a refusal and an error in a worker raised in the driver as
  themselves; a worker killed mid-run stopping the run with its exit code; a worker exiting when its driver is gone.

## NextGen geography

To be usable with NextGen, Basin Ledger adopts NextGen's geography. The spatial frame for every real example is
NOAA's NextGen hydrofabric
([v2.2](https://lynker-spatial.s3-us-west-2.amazonaws.com/hydrofabric/index.html)). It has three kinds of object:

- catchments (`cat-`);
- flowpaths (`wb-`), one per catchment;
- nexuses (`nex-`), where flowpaths join.

Each example pins the hydrofabric version it was built on.

**SWAT+ on the hydrofabric.** A SWAT+ project for an example is built from the hydrofabric, not delineated anew:

- **Subbasins:** one per catchment. SWAT+'s routing units and aquifers follow, one of each per catchment.
- **Channels:** one per flowpath, connected as the hydrofabric's flowpath-nexus-flowpath network connects them. Channel
  geometry starts from the hydrofabric's flowpath attributes (length, slope, bankfull width and depth).
- **HRUs:** split within each catchment by land cover (NLCD), soils (gSSURGO) and slope, as SWAT+'s tools do. Each HRU
  keeps its catchment's id.
- **Nexus output:** each nexus's flow is the outflow of the channels draining to it, read every day through
  swatplus-bmi and reported under the nexus id.
- **The builder** (`hydrofabric.py`, planned) writes SWAT+'s connection and object files from the hydrofabric
  GeoPackage and a lookup table (`swat_ids.csv`) of SWAT+ object name against hydrofabric id. SWAT+'s usual tools
  (QSWAT+, SWAT+ Editor) delineate their own watersheds, so this builder is new work. Weather and parameters still go
  through SWAT+'s own input files.

**MODFLOW 6 to and from catchments.** MODFLOW 6 keeps its own grid, which usually reaches past the basin to its own
boundaries. Maps tie the grid to the hydrofabric. They are made in GIS (flopy's `GridIntersect` on the hydrofabric
layers), written to `examples/<place>/maps/` as CSV, and named in the example's config. Coupling code never sees
geometry, and nothing is hard-coded.

| Map | Rows | Used for |
|---|---|---|
| `catchment_cells.csv` | catchment (or SWAT+ aquifer, or HRU), cell, area_m2 | recharge in; drawdown and storage out |
| `flowpath_cells.csv` | flowpath, cell, length_m | stream-aquifer exchange (base flow) out, and in for losing reaches |
| wells in `basin.toml` | name, cell (or MAW connections) | pumping in; heads at wells out |

**Cells (built Nov 10, 2026).** A cell is named in the grid's own form, 0-based as flopy numbers it: `layer, row, col`
on a structured grid (DIS), `layer, icell2d` on a vertex grid (DISV). A map's columns say which (`object, layer, row,
col, ...` or `object, layer, icell2d, ...`), or give MODFLOW 6's reduced `node`; wells, head outputs and drawdown rules
take `[layer, row, col]` or `[layer, icell2d]`. The coupling reads the grid from MODFLOW 6's discretization (its shape
has three numbers for DIS, two for DISV) and turns a cell into its reduced node (`Modflow6.node`), refusing a cell in
the other grid's form, outside the grid or inactive, so a map made for one grid can't be read silently on another.
Before this, a column past the grid's edge wrapped to the next row's cells. Everything after the node (recharge, the
exchange, drains, groundwater into the soil, transport) was already by node, so it runs unchanged on either grid.
A vertex grid lets a study refine its cells around a site and its streams (a quadtree from 200 m to 25 m, say) without
a structured grid's long thin cells. An unstructured grid (DISU) isn't supported: its maps could give nodes, but its
wells and heads have no cell form yet.

The test (`tests/test_disv.py`) runs the two-way synthetic example on a vertex grid of 28 cells, 79 m refined to 40 m
around the well, with the recharge and river maps, the well, the head output and a drawdown rule all by icell2d and
chloride carried: MODFLOW 6's budget closes every day to 1e-7 of the gross flow and matches the ledger to 1e-12, and
the transport's mass closes. The same aquifer as a uniform DISV grid, cell for cell the structured one, gives the
structured run's ledger to 1e-7 relative: MODFLOW 6 reads a vertex grid's coordinates to about ten digits, so its cell
areas differ from the structured grid's by about 4e-10.

- **Recharge in.** Each catchment's recharge from SWAT+ spreads over cells by area of overlap, from its aquifer or,
  with `[recharge] source = "hru"`, from each HRU on the cells under its ground. Volume is kept exactly (built:
  `mapping.py`, `coupling/recharge.py`).
- **Base flow out.** Each day, MODFLOW 6's stream-aquifer exchange (RIV or SFR `SIMVALS`) is summed per flowpath
  through the length map. That gives groundwater discharge to each flowpath, reported under its `wb-` id. In two-way
  mode this is what enters SWAT+'s channel (see The MODFLOW 6 coupling).
- **Well effects out.**
  - Streamflow depletion per flowpath is the difference in base flow between a run with the user and one without.
  - Drawdown per catchment is the area-weighted mean and the maximum over the catchment's cells. Drawdown at named
    cells (utility wells, sentinel wells) is reported by cell.
  - Each is keyed to the flowpath or catchment id.
- **Back to catchments.** The same area map runs in reverse: a catchment's value is the sum of cell values × overlap
  area, over the overlap area. Cells outside every catchment are reported together as "outside the basin", so the
  grid's water still balances.
- **Checks.** Every map is checked when the run starts:
  - no cell may be covered by more than its area;
  - each catchment's mapped area must match its hydrofabric area within the example's tolerance (`area_rtol`);
  - each flowpath's mapped length must match its hydrofabric length within the same tolerance.

**Keyed to hydrofabric ids.** Everything the engine reports is keyed to hydrofabric ids:

- ledger accounts (`recharge:cat-…`, `baseflow:wb-…`);
- daily output tables, with an id column;
- figures.

Streamflow at a nexus or flowpath then compares directly with the National Water Model's retrospective and
operational output for the same id. Water users are points and are reported by name, with the catchment they sit in.
The utility chain places their water by source.

**The synthetic example** has no hydrofabric. Osu_1hru's objects keep their SWAT+ names, and its map is
`all:aqu001`. The engine treats a hydrofabric id and a SWAT+ name the same way, as an object name in a map, so
nothing in the code depends on which kind it is.

**ngen.** NextGen's own framework runs one model per catchment. SWAT+ and MODFLOW 6 each solve their whole domain at
once, so Basin Ledger uses NextGen's geography, not its runtime. Because results are keyed to nexus ids, a Basin Ledger
result can be handed to ngen at a nexus, as an upstream inflow.

### Outfall loads into SWAT+'s point sources without transport (designed and built Dec 2, 2026; ported to 0.28.0 Dec 3; released in 0.29.0)

A site's outfalls carry SWMM's pollutants (runoff quality, construction sediment). Where an outfall drains to a SWAT+
point source, the loads a study maps go into SWAT+ with the water, the same day. 0.27.0 passes a site's mass into a
point source through a `[transport]` species (`species`, A nested site's mass and heat); `loads` is for a run with no
transport species on the constituent, such as a SWAT+ daily and MODFLOW 6 monthly study, where transport isn't
built.

- **What SWAT+ takes.** swatplus-bmi 0.18.0 sets a point source's day's load for nitrate (`no3`) and soluble
  phosphorus (`solp`), `point-source_water_<x>__mass_flow_rate` in kg s-1, and for the salt ions of SWAT+'s salt
  model. swatplus-bmi 0.22.0 (Dec 5, 2026) sets the rest of the recall record the same way: sediment (`sed`) and its
  size classes (`san`, `sil`, `cla`, `sag`, `lag`, `grv`), organic N and P (`orgn`, `sedp`), ammonium (`nh3`),
  nitrite (`no2`), chlorophyll a (`chla`), CBOD (`cbod`) and dissolved oxygen (`dox`), all in kg s-1. SWAT+ doesn't
  make the size classes add up to `sed`; each is the column as set. The record's temperature isn't a load: SWAT+
  62.0.1 replaces a channel inflow's temperature with one from the air, so it's refused, and the site's heat goes
  with its stated `temperature`. Salt ions go through salt.py's own point-source accounting and aren't built for
  sites yet.
- **The mapping**, per site, a declared choice: `loads = {<SWMM pollutant> = "<constituent>"}`, or
  `{constituent = "solp", share = 0.4}` where only part of the pollutant's mass is the constituent (phosphorus
  dissolved, nitrogen as N in nitrate modeled as NO3) [A]. SWAT+'s no3 is nitrate as N and its solp phosphorus as P,
  so `share` says how the pollutant's mass becomes the constituent's. One pollutant can go to several constituents as
  a list, `TSS = ["sed", {constituent = "sil", share = 0.6}, {constituent = "cla", share = 0.3}]`: SWMM carries one
  TSS, and SWAT+ wants the sediment and its size classes. Each constituent still takes one pollutant, and the size
  classes from one pollutant take at most its mass together (more would make sediment); `sed` is apart from them.
- **The ledger**, every day:
  - `site:<n>:outfall:<o>:<p>:kg`, SWMM's load (as before), is paired with what went on: `...:<p>:passed:kg` (to
    SWAT+'s constituent) and `...:<p>:not_passed:kg` (the rest of a share; the whole load of an outfall on an
    `outfall:` or `offsite:` route, booked as leaving);
  - a pollutant passed as a list has accounts for each constituent, `...:<p>:<x>:passed:kg` and
    `...:<p>:<x>:not_passed:kg`, each pair summing to the pollutant's whole load;
  - each point source and constituent: `point_source:<ps>:<x>:from_sites:kg` is paired with the sum of the sites'
    `passed` accounts on it and with `point_source:<ps>:<x>:set:kg` (what Basin Ledger set, as kg s-1 for the
    day), and `set` with `point_source:<ps>:<x>:received:kg`, SWAT+'s recall object's mass that day read back
    (`point-source_water_<x>__mass_flow_rate` after the day; SWAT+'s 4-byte reals, so `FLOAT32`).
- **Beside `[transport]`, never twice.** A point source's load of a constituent is set once a day. Where a transport
  species carries the constituent into SWAT+'s point sources, its loads are set from every sender's mass, a site's
  through `species`; `loads` on that constituent is refused at start-up, naming the species to map the pollutant to
  instead. `loads` on a constituent no species carries (soluble P beside transport's nitrate) runs beside it.
- **Refused at start-up:** a mapped pollutant SWMM's .inp doesn't have; a constituent SWAT+ doesn't take, or that the
  installed swatplus-bmi doesn't offer (naming the release that does); the record's temperature; a pollutant in
  counts (`#/L`); two pollutants on one constituent at one site; a share outside (0, 1]; a list naming a constituent
  twice, empty, or with size classes over the pollutant's mass; loads at a site with no outfall on a SWAT+ point
  source; loads in a run without SWAT+; loads on a constituent a transport species carries.
- **Other routes onto a point source.** A user's return and a water system's outfall reach a point source's load only
  through a `[transport]` species (its MODFLOW 6 transport's species, `no3` and `solp`); sediment, organic N and P and
  the rest aren't species MODFLOW 6 carries, so those routes stay as they were. A user's or system's sediment would
  need a `loads` of its own, as a site's: not asked for yet.
- **Sediment's ledger (Dec 5, 2026; closed with swatplus-bmi 0.22.0's budget).** The sites' sediment is booked as it
  passes (each outfall, each point source, what SWAT+'s recall object carried), and then in each channel it reaches,
  from the channel's sediment budget as SWAT+ reports it (swatplus-bmi's `channel_water_sed__*`, from `ch_sed_bud`
  and the channel's and floodplain's stored sediment; kg s-1 over the day, booked in kg):

  | Account (`channel:<c>:sed:`) | What SWAT+ reports |
  |---|---|
  | `in:kg` | the day's inflow (the sites' with the land's and the upstream channels') |
  | `bank_erosion:kg` | the bank's erosion |
  | `floodplain_deposition:kg`, `bed_deposition:kg` | deposited on the floodplain, and the bed load of the bank's erosion |
  | `out:kg` | the outflow, after the outflow share and a groundwater loss |
  | `seepage:kg` | what SWAT+'s transmission loss took from the channel's storage |
  | `outflow_taken:kg`, `groundwater_loss:kg` | what the outflow share and a groundwater loss took (the reported exchange, negative out of the channel, with its sign turned) |
  | `storage:kg`, `storage_change:kg` | stored in the channel and its floodplain at the day's end, and its change since the day before |
  | `bed_erosion_reported:kg` | the bed's erosion, beside the balance: SWAT+ 62.0.1 reports it and never adds it to the water |

  Pairs every day: `entered:kg` = `in` + `bank_erosion`, and `entered:kg` = `storage_change` + the six that left, to
  SWAT+'s 4-byte reals (a bound of their last places on the storage's two days). Nothing is computed: the storage's
  change is SWAT+'s storage today less yesterday's (its start, or a restart's saved day). Only `sed` has a budget;
  the size classes passed are booked at the outfall and the point source. A point source on a reservoir isn't
  booked this way.
- **Tested** (`tests/test_site_loads.py`): every refusal; the east campus's nitrate and 40% of its phosphorus into its
  point source on cha01 for 40 days, each outfall's load, each link and SWAT+'s carried mass closing every day; two
  campuses' nitrate on one point source; the water identical to the byte with and without loads; loads on transport's
  constituent refused, and soluble P passed beside transport's nitrate, both closing.
  Since Dec 5: every field of the rest of the record across two 30-day runs of the east campus's three pollutants
  (TSS as sediment and every size class, nitrate as ammonium and nitrite, phosphorus as organic P and N; TSS as
  chlorophyll a, CBOD and dissolved oxygen), each share passed, set and read back from SWAT+'s recall object the same
  day; cha01's sediment in higher than a run without loads by exactly what the point source carried, every day, to
  SWAT+'s 4-byte reals; the new refusals, and each field and the channel reads refused by name without them.
- **Flooded water** carries no loads into SWAT+: epaswmm-bmi gives no mass with it. Its mass is in SWMM's own quality
  balance (the report), not the ledger.

## A nested site's mass and heat (asked Dec 2, 2026; designed before the build; parts 1, 2, 4 and part 3's stated temperature built Dec 2, released in 0.27.0)

Andrew (Dec 2): the site's loads and heat must reach the streams, and its scenarios branch from a warm-up. Until now
a site's outfall loads were only booked, its water reached a point source with no heat (the stream temperature read
NaN there), and with transport on its recharge took SWAT+'s concentration on the cells it shares, with no mass booked
for it. Three pieces, built in this order.

**1. Recharge mass.** MODFLOW 6's transport takes one concentration per recharge entry, applied to the entry's whole
rate. That concentration was SWAT+'s mass over SWAT+'s water, so a site's water on the same cells carried SWAT+'s
concentration unbooked (and none where SWAT+ sent no water). Now each entry's concentration is the mass of everything
sent to its cell over all its water: SWAT+'s and each site's. A site's infiltration and pond seepage carry a stated
concentration per transported species, ``[[sites]] recharge_concentration = {nitrate = 0.002}`` (kg m-3) [A], required
for every transported species when the site recharges MODFLOW 6 with transport on, and booked
(``transport:<sp>:site:<name>:recharge:sent``). SWMM carries pollutants on its surface and in its nodes but none in
infiltration, so for infiltration a stated value is the honest one; for pond seepage SWMM's own storage concentration
is better, once epaswmm-bmi reads node quality (not offered yet). Salt with a site isn't built and is refused.

**2. Outfall loads into SWAT+.** ``[[sites]] species = {nitrate = "NO3"}`` names, for each Basin Ledger species, the
SWMM pollutant that carries it (in mass units, MG/L or UG/L; #/L is refused). Each day each outfall on a
``swat:point_source:`` route adds its SWMM load and water to that point source's reported mass (``_point_add``, as a
user's return or a system's outfall), so SWAT+'s point source load carries it the same day. Water with no load
(flooding, or a species the site doesn't map) falls to the point source's stated concentration
(``[transport.<sp>] point_sources``) or is booked as ``unstated_m3``, as for any other water; start-up warns when a
site's point source takes a species from neither.

**3. Heat.** SWMM has no water temperature.

- *Now, stated [A]:* ``[[sites]] temperature`` (C) for the outfalls' water, a constant or a monthly list of 12, and
  each day's heat on a point source route is volume times it (``route:<p>:heat_m3C``), as a user's
  ``return_temperature``, with the water it is for (``route:<p>:heat_m3``). The stream heat balance then mixes it.
  Without it a site's water into a point source has no stated temperature and takes the ground's, groundwater's [A]
  (Stream temperature during the run, Returned water with no stated temperature).
- *Next, a runoff-temperature component (designed, not built):* summer runoff off pavement into a cold stream is the
  thermal question a campus raises, and a constant can't show a storm's first flush of warm water. A component beside
  SWMM, hourly on the run's one forcing: a surface energy balance per land cover (pavement, roof, turf) for the
  surface's temperature between storms, and the runoff's heat picked up from it during a storm, as the University of
  Minnesota's paved-surface runoff model does (Herb and others 2009, Runoff temperature model for paved surfaces,
  J. Hydrologic Engineering 14(10):1146-1155; authors to check) and its tool for sites with drainage networks and
  ponds, MINUHET (St. Anthony Falls Laboratory Reports 526 and 530). Each subcatchment's runoff temperature mixes by
  volume through SWMM's nodes to the outfalls, and a pond is a well-mixed heat balance (MINUHET found wet ponds add
  heat over a season but lower the peak). Its checks: the heat closes (in, exchanged, out, stored), and asphalt runoff
  cools through a storm as measured (Thompson and others 2008, JAWRA 44(5):1325-1336). It needs the forcing's solar
  radiation, wind and dew point, which ``[forcing]`` places don't carry yet.

**4. Restarts: the site replayed.** A run with a site is refused a save or a restart today. SWMM's hotstart file
(``swmm_hotstart``) isn't a restart to the byte: it writes node depths, link flows and qualities as 4-byte floats, and
leaves out LID units' state and the last step's (hotstart.c, ``saveRouting``, ``saveRunoff``), so a restarted run
would only be close to the unbroken one. A campus SWMM model is cheap (the synthetic campus's 60 days at 15 s take
about a second), so the restart replays the site instead: the save keeps the site's daily inputs so far (each gage's
hourly rain as set, each node's inflow as set) and a hash of its .inp, and the restarted run runs SWMM from its own
start through the saved days with those inputs, unbooked, then carries on. The state is then exactly the unbroken
run's, LIDs included. A site whose .inp changed since the save is refused (its warm-up would be another site's).
Checks: saved at day N and restarted, the site's accounts and the basin's are the unbroken run's to the byte, as for
SWAT+ and MODFLOW 6 (``test_restart``).

## A dated handover of a site's land (asked Dec 5, 2026, for the Little River study; designed before the build; released in 0.33.0)

Andrew (Dec 5): runoff and its sediment and nutrients matter in most studies, even where the land change is small. The
Little River study puts data center campuses and solar arrays on Brushy Creek, before and after buildout, with
construction sediment. Until now a site's land was SWMM's from the run's first day (The footprint). A campus that is
pasture for three years, graded bare for one and built after needs its land to be SWAT+'s until the built-out day and
SWMM's from it. Basin Ledger stays a coupler: the land use change and its erosion (pre, construction as bare and
graded, built out) are the study's SWAT+ input (`lu_change` and `hru_fr_update` in its scenario decision tables) and
the study's SWMM model. Basin Ledger hands the land over on the date and books what moves with it.

### The setting

```toml
[[sites]]
name = "campus"
from = "2027-04-01"          # the day the land is SWMM's: SWAT+'s before it, the site's from it
footprint = "maps/campus_footprint.csv"
```

Without `from` nothing changes: the land is SWMM's from the run's first day, handed over in the run's copy as before.

### The options

- **A. Basin Ledger lowers the HRU's routed share on the date** (the footprint's `replace_land`, at run time). The
  HRU keeps its area and its calibration, as the footprint does now. It needs a setter for a routing unit element's
  share in swatplus-bmi, which there isn't, and a mid-run change to an aquifer's area, which SWAT+ holds as storage
  per area (a smaller area would lose water). Not possible now.
- **B. SWAT+'s own scenario table moves the land, Basin Ledger checks and books it (chosen).** The study's
  `scen_lu.dtl` takes the site's land out of its HRUs on the date with `hru_fr_update`, which reads new
  `ls_unit.ele` and `rout_unit.ele` files and sets each HRU's area from its basin fraction (`hru_fr_change.f90`). It
  runs with the day's other scenario tables before the command loop, so SWAT+ computes the whole day on the new
  area, and swatplus-bmi's saved states carry it. Shrinking an HRU at startup was refused because SWAT+ takes its
  channel length from its area (`time_conc_init.f90`); `hru_fr_change` doesn't run that again, so at run time the
  rest of the HRU drains as the whole did: less of the same land. swatplus-bmi 0.22.0 reads each HRU's area as SWAT+
  holds it (`land_surface__area`), so Basin Ledger can hold the change to the footprint on the day.
- **C. Basin Ledger writes the scenario table into the run's copy.** Self-contained, but Basin Ledger would be
  changing SWAT+'s land, and its table would collide with the study's own `scen_lu.dtl` (the land use changes the
  study schedules in the same file). Refused.

### What Basin Ledger does (option B)

- **Before `from`** the SWMM site doesn't run and its footprint isn't handed over in the run's copy (no
  `replace_land`): SWAT+ routes the whole HRU. SWMM's .inp starts on `from` at 00:00 (its initial state is the
  built-out site's), and the site's rain is the run's forcing from that day.
- **The change, checked at start-up.** Each footprint HRU's `rout_unit.ele` elements in every `hru_fr_update` file
  pair of the project's `scen_lu.dtl` must route the HRU's new area: an element that takes the HRU's whole output
  (`frac` 1 or more) stays so, and one that takes a share (`frac` below 1, a factor `frac x unit area / HRU area` in
  `ru_control.f90`, which doesn't fall with the HRU's area) must fall with the basin fraction. Otherwise SWAT+ would
  route the land's water after the handover too, and SWMM's on top: refused, with the share it needs.
- **The change, checked on the day.** Before each of SWAT+'s days the driver reads every HRU's area. On a site's
  `from` day each footprint HRU's area must have dropped since the day before by the land the sites hand over that
  day (`swat:hru:<h>:area_handed` paired with each site's `site:<n>:handover:<h>:m2`, within the files' 4-byte
  precision of the HRU's area). An area change a day early or late, or by another amount, stops the run with the
  dates and areas.
- **What SWAT+ held on the land.** SWAT+ keeps an HRU's water as depths, so when its area drops, the water on the land
  leaves SWAT+'s books. Basin Ledger books it from SWAT+'s values, never computing it: the soil water and the snow
  (`soil_water__depth`, `snowpack__liquid-equivalent_depth`), the surface runoff, lateral flow and saturation excess
  in SWAT+'s lag stores and a wetland's water (`hru_wb:lagsurf`, `laglatq`, `lagsatex`, `wet_stor`), each times the
  land handed, at the pause before the day (`site:<n>:handover:swat_storage`, paired with the terms). SWMM starts
  with its own storage (`site:<n>:handover:swmm_storage`, the .inp's initial state), and what neither model carries
  on is booked as its own account (`site:<n>:handover:not_carried`, the first less the second), as SWMM's own error
  is. Canopy storage isn't offered by swatplus-bmi and isn't booked.
- **Mass on the land.** SWAT+'s soil nitrate, phosphorus and organic matter on the land go with the area too. They
  aren't offered by swatplus-bmi (only the day's fluxes are), so the ledger can't book them; listed for swatplus-bmi.
  From `from` the site's loads go on its outfalls (Outfall loads).
- **Closing on the day.** The day's rain on the land is SWMM's alone: SWAT+ computes the day on the new area, and
  the site runs from 00:00. `site:<n>:swat_land:*` (what SWAT+ computes per area on the land, for comparison) is booked
  from `from`.
- **Restarts.** SWAT+'s saved state carries its areas. Basin Ledger saves the areas the last day ran on, so a
  restart on the handover day still sees the drop, and replays the site from `from` through its saved days.
- **Refused for now:** `from` on or before the run's first day (leave it out); `[recharge] source = "hru"` with a
  dated site (each HRU's recharge map would need its before and after rows); water into the site's nodes or drawn
  from its storage units (`swmm:` routes); swatplus-bmi before 0.22.0; a site placed from a table with an online date
  (placement.py still hands its land over from the first day).

### Sign, predicted before the build

From `from` SWAT+'s routed water from the HRU falls by the land's share, the aquifer's recharge with it, and the
site's outfalls add SWMM's runoff from the built land: the channel's storm peaks up, its base flow down over time. On
the handover day SWAT+'s storage drops by the land's water (`swat_storage` above 0), and a SWMM campus starting dry
holds next to none, so `not_carried` is about `swat_storage`.

### As built (Dec 5, 2026), against the prediction

On the example (`campus_handover.toml`, 3.25 of Osu_1hru's 10 ha handed over on Feb 1, 2010, day 31): the HRU's area
dropped by 32,500 m2 on day 31 and on no other day; SWAT+ held 692 m3 on the land (692.2 of soil water, 0.0014 in its
lag stores, no snow) and SWMM's campus started with 81 m3 in its pond (0.2 m deep), so 611 m3 are booked as not
carried on, the sign predicted. Against the same project with no site and no table, SWAT+'s channel is identical to the byte
before the day, and the HRU per area (percolation, soil water) identical every day before and after: less of the same
land. swatplus-bmi reads the new area after the day before: its scenario tables run before the pause that ends that
day, which is why the driver reads the areas at the pause before each day.

### Tests (`tests/test_site_handover.py`, 12)

`from` read and refused; the study's table checked (none, one that doesn't lower the HRU, an element taking a share
that doesn't fall with the area, an element turned from whole to a share); refused at start-up (`from` on the first
day, SWMM starting on another day, HRU-by-HRU recharge, swatplus-bmi without the area); a table a day late or a day
early stops the run on the day; the handover closing on its day, every pair every day, the site's accounts only from
it; SWAT+ the same land before and less of it after, the water booked the HRU's own soil water times the land;
restarts saved six days before, on the day (the save's last day the one before) and four days after, every ledger
column and series the unbroken run's to the byte.

## A site's own aquifers (asked Dec 9, 2026, for the Little River study; built Dec 9, released in 0.35.0)

Andrew (Dec 9): "Aquifers should be from modflow ... so we can do two zones like swat+ and modflow." Little River's
SWMM models of upper Brushy Creek sit on the Edwards outcrop. Their creeks gain from the Edwards in places and lose to
it in others, and the Edwards' heads stand within a meter or two of the beds. So SWMM can't hand all its infiltration
to MODFLOW 6 and lose its own groundwater flow to the creeks, as a site does (A nested site). It can't keep its own
aquifers and ignore MODFLOW 6's heads either. Two zones, as SWAT+ and MODFLOW 6 already are: SWMM's aquifers are the
shallow zone at the beds (soil, its ET and its lateral flow to the creek nodes), and MODFLOW 6 is the aquifer under
them. They exchange through each SWMM aquifer's bottom, both ways.

### The setting

```toml
[[sites]]
name = "ih35"
inp = "ih35.inp"                   # with [AQUIFERS] and [GROUNDWATER]
recharge_map = "maps/ih35.csv"     # subcatchments (and storage units, and outfalls onto the recharge) -> cells
aquifer_leakance = 1e-7            # s-1 [A]: the vertical conductance between SWMM's aquifers and MODFLOW 6's, per
                                   #   m of head; or by subcatchment, {default = 1e-10, map = "<a CSV>"} (The
                                   #   leakance by subcatchment, below)
aquifer_beds = "maps/ih35_beds.csv"  # optional: the creek beds' cells; MODFLOW 6's water comes up only in their
                                   #   columns, and the exchange runs down elsewhere; an elevation column (m) hangs
                                   #   the zone at each bed: the head over the bed against the zone's water over
                                   #   its node's invert
aquifer_ground = "maps/ih35_ground.csv"  # optional: each column's ground (elevation, m); off the beds the zone hangs
                                   #   there: the head by its depth under it, against the zone's water under its
                                   #   surface
outfalls = {OUT = "swat:point_source:brushy", RX01 = "recharge"}   # a creek bed's losses onto its cells
```

Without `aquifer_leakance` or `aquifer_deep` (The .inp's own deep percolation, below), a site's SWMM aquifers beside
MODFLOW 6 are refused (one owner per process).

### Each day

1. **Heads in.** Before SWMM's day, each subcatchment with an aquifer is given MODFLOW 6's water table under it, from
   the start of the day: on its recharge map's cells, overlap-weighted. A cell's water table is its head where it is
   wet; otherwise the head of the first wet cell below it in its column; otherwise the column's bottom [A].
   MODFLOW 6 gives a dry cell HDRY, or with Newton a head at or below its bottom. A cell counts no higher than the
   aquifer's bottom where it can't give water up: where the recharge map's cell is dry, and, with `aquifer_beds`,
   outside the beds' columns.
2. **SWMM exchanges.** Through epaswmm-bmi (0.4.0, docs/swmm-notes.md there, Aquifers), each SWMM aquifer's deep
   percolation becomes leakance x (its water table - that head), computed by SWMM at every runoff step. Within the
   day it follows SWMM's own water table, and MODFLOW 6's head is held. Downward flux is capped at what the lower zone
   holds. Upward flux tapers to nothing 0.15 m below the surface [A], where SWMM's thin upper zone makes water.
3. **Water out.** The deep percolation SWMM booked under each subcatchment goes to that subcatchment's cells as the
   site's recharge, negative where water came up, so MODFLOW 6 gives it. Each cell takes its own part, split at
   the aquifer's water table at the day's end: a cell over it gives water up, leakance x its area x that height; a
   cell under it takes water, leakance x its area x that depth. Uncapped, the parts add to SWMM's total. Where SWMM
   took less down (its zone empty) the takers' parts shrink; where less came up (the taper by the surface) the
   givers' do. So water that came up under one cell funds another's going down only as far as SWMM booked it. Subcatchments without an aquifer still send their infiltration.
   The site's `recharge:made` pairs with `recharge:sent` and the recharge package's `received`, as before.

   Spread by area alone (to Basin Ledger 0.52), a subcatchment over many cells took its upward water from all of
   them. Little River's Kenney Fort site (Dec 17, 2026) has subcatchments of 36 to 52 cells with 30 m of relief,
   and SWMM's aquifers near the creeks' elevations. There the lowest Trinity cells under a subcatchment drained dry
   over seven years. RCHA (no FIXED_CELL) keeps an entry on its top cell under Newton, so the dry cells kept giving
   water and MODFLOW 6 stopped converging on day 2855. A first fix added leakance x (the mean head - the cell's
   own) to each cell's area share; with the zone hung at each cell's ground it charged the beds for the hills' pull
   whenever SWMM's zone was empty, and beds dried there too (day 1910).
4. **Rivers and drains.** A site's aquifers drain their ground to the site's own nodes, so MODFLOW 6 can't drain the
   same ground too. RIV, DRN and GHB cells under a site's aquifers are refused once the packages' entries are read
   (on the first day). The study takes them out of its model where the creeks are SWMM's. A drain cell the site maps
   to one of its own nodes is its spring and stays (A site's springs, below).

### The .inp's own deep percolation (built Dec 29, 2026, for the Little River study)

A leakance passes water at a rate set by the height of the zone's water table, so a thin zone passes nearly the same
rate in a wet year as in a dry one. Where the ground under the zone takes a share of whatever drains through the soil,
that is the wrong shape. SWMM can already say it: a `DEEP` expression in the .inp's `[GWF]`, with `FU` the soil's
percolation into the zone.

```
[GWF]
S101  DEEP  0.6 * FU
```

```toml
aquifer_deep = "inp"               # in place of aquifer_leakance
```

The .inp's own rule then sets each zone's deep percolation: its `DEEP` expression, or without one its aquifer's lower
groundwater loss rate, as SWMM alone would compute it. Basin Ledger gives SWMM no head and no leakance. What SWMM booked
under each zone is the site's recharge on that zone's cells, by area, and the pairs are the ones above.

It runs one way. MODFLOW 6's head is not in the rule, so a zone that sends water up stops the run with its name.
MODFLOW 6's water reaches the site's creeks through its springs (A site's springs), whose cells may lie under the zones,
since nothing else brings their water up. `aquifer_beds` and `aquifer_ground` place MODFLOW 6's head against the zone and
are refused with it, as is `aquifer_leakance`: two rules for the same water. A restart replays the site without heads.

SWMM's own integration error is larger with `FU` in the rule than with a leakance, since the percolation changes fast as
the soil wets. It is booked every day as `aquifer_residual`, as before. On the synthetic campus it is 0.2% of the
water sent down at a share of 0.6. In the Little River study, set there by a test runner, it was 27 mm over 2011-2025
against 1,177 mm sent down, and 4.4 mm in its worst year.

### The leakance by subcatchment (asked and built Dec 27, 2026)

One leakance doesn't fit a site that lies on two kinds of ground. A study's site has its shallow zones on a tight
base west of a gage and on a losing outcrop east of it. `aquifer_leakance` may be a table:

```toml
aquifer_leakance = {default = 1e-10, map = "maps/ih35_leakance.csv"}
```

The map is a CSV, read from beside the config as the site's other maps are:

```
object,leakance
S101,5e-10
S102,0
```

- `object`: a subcatchment with a groundwater zone ([GROUNDWATER]), by the name the recharge map gives it;
- `leakance`: s-1 [A], 0 or more. At 0 nothing passes the zone's bottom, up or down;
- `default`: s-1 [A], 0 or more, the leakance under every subcatchment with a zone that the map leaves out.

A plain number is as before: one leakance under every zone, above 0. A table that gives every zone one value gives
that number's run, to the byte.

The leakance is each subcatchment's, not each [AQUIFERS] object's. SWMM keeps a groundwater zone for every
subcatchment in [GROUNDWATER], with its own water table and moisture. An [AQUIFERS] object is only the soil
properties several zones share. epaswmm-bmi sets the head and the leakance subcatchment by subcatchment, each as that
zone's own deep percolation. So two subcatchments on one [AQUIFERS] object may have different leakances, and the
exchange under each is exact.

Each day's steps are the same. SWMM computes each zone's exchange with its own leakance (step 2), and each cell's
part of it is its subcatchment's leakance x the cell's area x its head's height over or under the zone's water table
(step 3). What SWMM booked under a subcatchment is what goes onto that subcatchment's cells, as before, so the site's
accounts and pairs are the same and close every day.

Refused when the config is read: a table without `default` or without `map`, or with another key; a `default` that
isn't a number of 0 or more. Refused when the site starts, before SWMM opens its .inp (`basinledger check` lists
them): no file at `map`; a file without the two columns; a leakance that isn't a number or is under 0; an object
that isn't a subcatchment of the .inp, or is one with no groundwater zone; an object on two rows.

`basinledger links` says "the site's aquifers, leakance by subcatchment (<the map's file>)". `basinledger export`
packs the map with the run's other maps.

On the synthetic campus with zones under its lawn and its lot (one [AQUIFERS] object), both draining into MODFLOW 6:
with the lot's zone at 4e-7 s-1 and the lawn's at 1e-7, on the first day the lot sent 1,211 m3 down, against 329 m3
at 1e-7, and the lawn sent what it did at 1e-7, to the byte. Over 30 days the lot sent 9,387 m3 against 6,766 m3: its
zone drains sooner, and on the last day it sent 28 m3 against 120 m3.

### The site's balance

The aquifers are inside the site. `groundwater_inflow` (aquifers to nodes) leaves the site's inflows, `infiltration`
is what fell on subcatchments without an aquifer, and five terms join the outflows:

- `aquifer_evaporation`: upper and lower zone ET;
- `deep_percolation`: signed, to MODFLOW 6;
- `aquifer_storage_change`;
- `between_aquifer_and_drainage`: SWMM's aquifer outflow, the mean of each runoff step's old and new flow, less what
  routing received on its own clock;
- `aquifer_residual`: SWMM's groundwater integration error, plus any infiltration on the aquifer subcatchments the
  aquifers didn't book.

On the synthetic campus over 30 days the residual stayed within 3e-6 of the aquifer's water each day: 0.09 m3 a day
draining down, 0.2 to 0.45 m3 a day filling from below.

### An outfall onto the recharge

`outfalls = {RX01 = "recharge"}`. The outfall's water goes to MODFLOW 6 on the cells the recharge map gives it, with
the site's recharge, and onto no route. It is for a creek bed's losses on a losing reach: a rated outlet from the
reach's upstream node to its own outfall (Little River's `bed_sink()`), whose water is the bed's seepage. With
transport it carries `recharge_concentration`, as the rest of the site's recharge does.

### Restarts

Each day's heads are kept with the site's other inputs. A save writes them beside its rain (`site_<name>.npz`,
`aquifer_head`), and a restart replays them, so the restarted run's ledger is the unbroken run's, to the byte.

### Not built

The exchange is explicit at a day: SWMM takes MODFLOW 6's head from the day's start. With leakances that fill or
drain SWMM's thin aquifers within a day, the exchange can overshoot. A leakance that changes over the run isn't
built: each zone has one for the whole run.

### Tests (`tests/test_site_aquifers.py`, 53)

- config and refusals;
- the exchange against the heads set, down and up;
- coupled to MODFLOW 6 both ways, closing to round-off with MODFLOW 6's received recharge;
- rivers under the aquifers refused;
- a restart to the byte;
- an outfall onto the recharge;
- each cell's part of the exchange, the beds and the ground;
- the leakance by subcatchment: the table and each of its refusals, the map and each of its refusals (read alone,
  when the site starts, and through `basinledger check`); two zones on one [AQUIFERS] object under the same head, one
  at four times the other's leakance and one at 0; each cell's part adding to SWMM's totals with a leakance per zone;
  coupled, a table of the number against the number to the byte, a larger leakance under one zone closing every
  day, and a restart to the byte; `links` and `export`.

## A site's springs (asked Dec 25, 2026, for the Little River study; built Dec 25)

### Why

Little River's Edwards model has a drain package at land surface, `cap` (conductance 1e5 ft2 d-1). Under the SWMM
site it passes 0.194 m3 s-1. About six cells near Round Rock carry most of it: the Edwards' springs. The site keeps
its own aquifers, so every drain cell under them was refused (A site's own aquifers, item 4). The study would have
had to take the springs out of its model. The exchange through the aquifers' bottoms can't carry them: its leakance
(5e-10 s-1) is about 1,300 times less conductive than the drains. The springs' water belongs in the site's creeks at
the nodes where it comes out.

### The setting

```toml
[[sites]]
name = "ih35"
springs = {package = "cap", map = "maps/ih35_springs.csv"}
```

`package` is a drain (DRN) package's name, in every coupled model that has it. The map has a row per cell:

```
object,layer,row,col
J12,1,208,341
J12,1,208,342
J31,1,215,350
```

`object` is the SWMM node the cell's water enters. Any node of the site's .inp can take it. The cell is written as in
the other maps (`mapping.cell_node`): `layer,row,col`, or `layer,icell2d` on a vertex grid, or MODFLOW 6's own `node`.
All count from 0. With several models coupled a `model` column names each row's model. A row without one is the first
model's. The node's column is `object` because `node` in every map is MODFLOW 6's. The drains' map of `[exchange]`
names its channels in `object` the same way.

The package's other cells stay the model's and are booked as `groundwater:boundary:<package>`. The package must be a
DRN: a drain only gives water up, so a node's inflow is never negative.

A site without aquifers of its own can have springs too. Nothing under such a site is refused. The link is the same,
and it gives a SWMM creek its base flow from MODFLOW 6's drain cells.

### Each day

1. **MODFLOW 6 solves the day** with the drain package as the model has it. Basin Ledger sets nothing in it.
2. **The cells' flow is read** after the solve: the package's simulated rates (SIMVALS) at the mapped cells' entries,
   as `[exchange] drains` reads its cells. Each cell's water is summed onto its node.
3. **The next day it enters the nodes.** Before the site's day each node's water is set as a constant inflow over the
   day through the site's one inflow call (`set_inflows`). A route's water into the same node is added to it. The site
   runs before MODFLOW 6 in a day, so the lag is one day. The drains to SWAT+'s channels have the same lag.

SWMM ramps a change of inflow over its next routing step, so half that step of each day's change of rate is on its
way at midnight (routes.py). The springs alone are SWMM's whole external inflow. Beside node routes, or the .inp's
own `[INFLOWS]`, each source's part is its water less its own ramp (next section).

SWMM takes a node's whole external inflow under 1e-5 cfs (2.83e-7 m3 s-1, 0.024 m3 a day) as none
(`addExternalInflows`, `FLOW_TOL`). A node's springs' water under that would be set and never enter. It waits with
the driver and is set on the day it has added up to more. It stays in `in_transit_change` until then. As first
built, a trickle that small stopped the run on `carried_excess`.

### Beside the .inp's own inflows, and a variable routing step (asked Dec 25 for Little River's site; built Dec 25)

Little River's site has three sewer plants in its .inp's `[INFLOWS]`, each a monthly step series at a junction, and
routes with a variable step (`ROUTING_STEP 15`, `VARIABLE_STEP 0.75`). As first built the springs were refused there.
SWMM books the .inp's own inflows and the inflows set through its API in one total, its external inflow, and
swmm-toolkit has no other.

**What SWMM took of an inflow set** is known without that total. A rate set before a routing step of length h is
the node's inflow at that step's end, and SWMM books the mean of each step's old and new rates. So over the day it
takes in `rate x day - (rate - yesterday's rate) x h / 2`. That is the formula node routes already used beside each
other, with `ROUTING_STEP` for h. It is exact where h is the step SWMM took.

- **A fixed step:** h is `ROUTING_STEP`. Nothing new is needed, on any epaswmm-bmi.
- **A variable step:** SWMM picks h from the flow at the day's start, inside its stride, and reports no step.
  epaswmm-bmi 0.7.0 and later times it (`inflow_ramp`): it takes the first routing step after a set alone, reads SWMM's
  clock before and after, and strides on (`node_water~incoming~external__ramp_duration`; its docs/swmm-notes.md, The
  step a set inflow ramps over). The routing steps are the ones a single stride takes. A site with springs or
  `[INFLOWS]` of its own and a variable step is opened that way. Nothing changes until an inflow is set at one of
  its nodes. Beside water put on by a route (`[[sites.watering]]` without a file) SWMM is stepped the same to the
  bit. Without it SWMM's runoff clock now ends each day at midnight, where a runoff step could cross it before.

So, per site and day:

- the springs' `received` is their water set less their change of rate times h / 2;
- each node route's `delivered` is its request less its change of rate times h / 2;
- the .inp's own inflows are the rest of SWMM's external inflow, `site:<name>:external_inflow:own`.

`site:<name>:external_inflow` is still SWMM's total, in the site's balance where it was, so no other term of a run
changes. The ledger holds `external_inflow = external_inflow:own + springs:received + each route's delivered` every
day. `carried_excess` is still held to half of `ROUTING_STEP` times the change of rate: no step is longer.

The .inp's own part has no measurement of its own, since SWMM gives one total. What stands behind it:

- The same formula, with nothing in the .inp's `[INFLOWS]`, is held to SWMM's external inflow every day (springs
  beside a route, 1e-6 m3 + 1e-9). With a variable step, on the test campus, `ROUTING_STEP` in the timed step's
  place is off by more than 1e-4 m3 on a day.
- On the campus with two plants' monthly series (one at a spring's junction, one not), `external_inflow:own` is the
  series' water to 1e-9 on every day the rates hold, under a fixed step, under Little River's options, and under a
  Courant factor of 0.1, where the first step of a day is under 14 s. The test takes that water from the series,
  not from the springs.
- epaswmm-bmi's own tests hold SWMM's external inflow to the rates set less their changes times half the timed step,
  to 1e-9, through its campus's storms.

A series' change of rate enters over the last minute of its month and the next day's first step (SWMM reads a series
at a step's start and books it at its end), so `external_inflow:own` on those two days is between the two months'
water.

Where the step can't be timed (an epaswmm-bmi up to 0.6.0, Windows, an .inp with `[REPORT] AVERAGES YES`), a site
with a variable step and more than one thing in its external inflow is refused at start-up and says so. The springs
alone, with no `[INFLOWS]`, still run there: all of SWMM's external inflow is theirs.

Several node routes with a variable step, in a site with no springs and no `[INFLOWS]`, are refused as before. The
site is built before its routes are known, and it asks for the timing only where its own settings call for it.

### The ledger

Per site, m3 a day:

| account | what |
| --- | --- |
| `site:<name>:springs:sent` | out of MODFLOW 6's mapped cells today |
| `site:<name>:springs:sent:<model>` | each model's part, with several models coupled |
| `site:<name>:springs:due` | set on the nodes today: yesterday's `sent`, and a node's water that waited |
| `site:<name>:springs:received` | what SWMM took in at the nodes today |
| `site:<name>:springs:carried` | what SWMM's ramp left on its way at midnight |
| `site:<name>:springs:carried_excess` | `carried` beyond half a routing step of the change of rate; zero |
| `site:<name>:springs:in_transit_change` | the change in the water waiting for the next day, or longer at a node under SWMM's least inflow |
| `site:<name>:external_inflow:own` | where the .inp has `[INFLOWS]`: SWMM's external inflow less what was set through Basin Ledger |

Held every day: `sent = due + in_transit_change`; `due = received + carried`; `carried_excess = 0`; with several
models `sent` is the sum of the models' parts; where the .inp has `[INFLOWS]`, `external_inflow = external_inflow:own
+ received + the node routes' delivered`. `received` is inside the site's `external_inflow`, so the site's own
balance has it. On MODFLOW 6's side the mapped entries leave `groundwater:boundary:<package>`. The package's row in the
takeover table reads "site <name>'s springs, into its SWMM nodes".

At the run's end the last day's flow has not reached the nodes. `check_springs` holds, per site, what left the cells
to what SWMM took in plus what is on its way (the last day's flow and the ramps' `carried`). It raises `LinkNotClosed`
otherwise, as `check_link` does for the stream exchange. `summary.json` has `in_transit_springs` (m3 per site) and
`springs` (each site's `springs_report`).

### Springs and the site's aquifers

A cell's head gives water up one way. Where a site's aquifers take MODFLOW 6's water up through their bottoms, a
spring on the same cell would give the same head's water up twice, so it is refused at start-up:

- with `aquifer_beds`, a spring cell in a bed's column: take the column out of the beds or the cell out of the springs;
- without `aquifer_beds`, any spring cell under the site's aquifers, since every column under them can give water up:
  give the site `aquifer_beds`.

Off the beds the exchange still runs down only. A spring cell there takes the zone's deep percolation as recharge and
gives water to its node through the drain. Each is booked on its own link.

### Restarts

A save keeps each node's water on its way and the rate the ramp starts from (`basin.json`, the site's `springs`). The
site's saved inputs already hold every day's inflows. A restart sets the saved water on the nodes on its first day.
Its ledger is the unbroken run's to the byte. A state saved without springs can't start a run with them. A state
saved with them can't start a run without.

### Refused

At start-up, unless noted:

- `springs` that isn't `{package, map}`, two non-empty strings;
- a run without `[modflow6]`, or with `[modflow6] steps = "own"`;
- a package no coupled model has, or one that isn't a DRN;
- a map without an `object` column, a node the .inp doesn't have, a cell on two rows, a `model` that isn't coupled;
- a cell in two sites' springs;
- a mapped cell with no entry in the package (on the first day, when its entries are read; `basinledger check`
  lists it);
- a spring cell where the site's aquifers take water up (above);
- any other DRN cell, and every RIV and GHB cell, under the site's aquifers (on the first day, as before);
- a mapped entry another link sets or reads (`[exchange] drains`, `[groundwater_to_soil]`'s package);
- a site with `from` (a dated handover): before then it doesn't run;
- a variable routing step with more than the springs in SWMM's external inflow (node routes, the .inp's own
  `[INFLOWS]`), where epaswmm-bmi doesn't time the step (above);
- `[transport]`: see Not built;
- the package's entries changing after the first day (that day).

### Not built

- **Mass.** With `[transport]` the cells' water leaves MODFLOW 6 with its mass. epaswmm-bmi sets a node's inflow as
  water only, so the mass would have nowhere to go. Springs with `[transport]` are refused. Salt with a site is
  refused already.
- **Stream temperature** needs nothing. SWMM carries no heat. The site's outfalls keep the `temperature` the site
  states [A] for all their water, the springs' included.
- **MODFLOW 6 at its own steps** (`steps = "own"`): a step's flow would be several days' inflow.
- **A dated handover** (`from`).
- **A package whose entries change** between stress periods.

### Tests (`tests/test_site_springs.py`, 45)

On `examples/synthetic/site_springs.toml`: the campus with an aquifer under its lawn and a drain package of four
cells. Three are its springs.

- the setting and the map, read and refused;
- what MODFLOW 6's budget file says left each mapped cell is what the link sent, and the fourth cell stays the model's;
- the water at the nodes a day later, each cell's at its own node;
- what was set is what SWMM took in plus half a routing step of the change of rate;
- the run's end, with the water on its way, and `summary.json`;
- a restart to the byte, and a saved state with or without springs refused the other way;
- a site without aquifers; springs beside a user's return to a node; a variable routing step;
- beside two plants' monthly series in the .inp's `[INFLOWS]` (one at a spring's junction), under a fixed step,
  Little River's options and a Courant factor of 0.1: the .inp's own inflows are the series' water, the springs'
  link closes as it does alone, a restart is the unbroken run to the byte, and the site without its springs books
  the same plants' water; with a user's return as well; springs and a return with a variable step against SWMM's
  own total; a variable step that isn't timed;
- a trickle under SWMM's least inflow waiting at its node, and a restart on a day it waits;
- each refusal;
- with SWAT+ as well (`site.toml`): the springs' water through the campus's outfall into SWAT+'s channel, and with
  stream temperature on;
- two groundwater models: the package in the second alone, and in both.

## Water put on a site's subcatchments (asked Dec 14, 2026, for the Little River study; built Dec 14)

### Why

Little River's SWMM models (`swmm/upper_brushy.py`, `swmm/users_swmm.py` in the study) put each town's water on its
land: the houses' outdoor water on their lawns at dawn, skipped after rain; reclaimed water on the sites the utilities
name; non-residential landscape water; and real leaks and indoor water that reaches no sewer under all the yards.
The study did it by adding the water into those subcatchments' rain gage series (`rsta230_rr`, `_rry`, `_rrn`,
`_cpr`). In a coupled run that can't stand: Basin Ledger sets every gage from the run's one forcing and refuses rain
that differs from SWAT+'s (round C), and routes reach SWMM only at nodes (`swmm:<site>:<node>`). Nothing on main put
water on a subcatchment: `land:` routes go to SWAT+'s HRUs, and a site's only inputs were its gages' rain, its nodes'
inflow, its storage units' withdrawals and its aquifers' heads.

### The setting

```toml
[[sites]]
name = "upper_brushy"
inp = "swmm/upper_brushy.inp"
rain = {G230 = "forcing:rsta230", G231 = "forcing:rsta231"}
# ...

[[sites.watering]]                          # one group: its subcatchments and its water
name = "rr_lawn"                            # booked as site:<site>:watering:rr_lawn:...
subcatchments = ["W0412", "W0413"]          # one depth over all of them, by area
file = {file = "water/towns.csv", column = "rr_lawn"}   # date, then m3 a day (or the column m3)
hours = [4, 5, 6, 7]                        # a daily file's water, evenly over these hours of the run's clock

[[sites.watering]]
name = "rr_reuse"
subcatchments = {R0101 = 0.6, R0102 = 0.4}  # each its share of the group's water (summing to 1)
file = "water/rr_reuse_hourly.csv"          # time (the hour's start), then m3 in that hour: no hours
```

- `subcatchments`: a list (the group's water one depth over them, each taking its area's part), a table of
  subcatchment = share (summing to 1 within 1e-6), or a CSV with a `subcatchment` column and, for shares, a `share`
  column.
- `file`: a CSV whose first column is `date` (a day's m3, spread by `hours`) or `time` (the hour's start on the run's
  clock, ISO, no zone; the hour's m3), then the group's column (`m3` by default; `{file, column}` names another, so one
  file can carry every group). Every day (or hour) of the site's days must be there; rows outside them are left alone.
  A day with no water is a 0.
- `hours`: a list of hours (0 to 23, each the hour from its start), the water evenly over them, or a table of
  hour = weight (normalized). A daily file needs it; an hourly file refuses it.
- A subcatchment may be in several groups (a lawn takes its town's lawn water and its yard water): its water is theirs
  added.

The study keeps its own rules for the volumes: the towns' monthly totals, `dry_days` skipping mornings after rain,
the parts' areas. Basin Ledger takes the dated volumes as given.

### How SWMM takes it

Each watered subcatchment goes onto a rain gage of its own in the run's copy of the .inp (`BLW<n>_<gage>`, after its
gage's line, with its gage's snow catch factor). Its series is its gage's rain from the run's forcing, hour by hour,
plus its water as a depth rate: the group's m3 over the group's area (by area), or its share over its own area,
summed over its groups. Subcatchments of one gage that take the same water share one such gage. The rest of the file,
the other subcatchments and the gages' own lines are as before (`write_rain`).

So SWMM has the water as rain on that subcatchment: on its pervious and impervious parts and its LIDs as rain is, held
in depression storage, evaporated, infiltrated by its own infiltration model and run off by its own routing, and SWMM
cuts its runoff steps where the series changes, as it does for any gage. The depth uses each area as SWMM holds it
(the .inp's hectares or acres through SWMM's own factors; a hectare is 10,000.0043 m2 there), checked against SWMM's
areas once it opens (to 1e-9).

Why this and not epaswmm-bmi's inputs (0.4.0), each tried on the campus with 3 mm an hour on LAWN from 04:00 to 08:00:

- **The gage's rain set through the BMI each hour** loses water: SWMM's dry runoff steps run on past the hour, so the
  first set hour of each day took 82.9 of its 97.5 m3 (the runoff clock 9 minutes ahead at 04:00, its dry steps 15
  minutes long). It is the loss that took the rain off the BMI in round C. A schedule of hours marked in the gage's
  own series doesn't help: the hour set through the BMI is still missed.
- **An outfall routed onto the subcatchment** (SWMM 5.2's runon from an outfall, fed through the node inflow) put 678
  of 720 m3 on LAWN and booked the other 42 m3 (5.8%) as SWMM's own continuity error, so it isn't exact either, and
  runon isn't rain on the subcatchment.
- **A gage series in the .inp** put 720.0003 of 720.0003 m3 on LAWN, infiltrated 612 and ran off 100, as rain would.

The cost: the water must be known when the site starts, since SWMM reads its series then. A file is. A water
system's delivery is known only during the run, and goes on through epaswmm-bmi 0.5.0's added water instead (From a
route, below).

### The ledger

Each group, each day, under `site:<site>:watering:<group>:`:

- `from_outside`: the file's m3 for the day, water from outside the basin;
- `set`: what was written, as each hour's depth over each of its subcatchments' SWMM areas;
- `from_outside` = `set`, paired (1e-9).

For the site:

- `site:<site>:watering` = the groups' `set`: an inflow of its own in the site's balance (`site:<site>:in`);
- `site:<site>:watering:swmm`: what SWMM put on the watered subcatchments beyond the rain set there (their
  precipitation since the day's mark, less their gages' rain on their areas), paired with `watering`: all of it landed
  where it was put. Its precipitation rounds as the rain's does, so the pair allows `precipitation:rounding` (since
  0.54.1: Little River's day 4,800 read 1.7e-6 m3 from SWMM on 0 m3 set);
- `site:<site>:precipitation` is SWMM's precipitation less the watering, so it stays the forcing's rain alone, and the
  rain checks compare it as before: `rain:set` = `precipitation` within `precipitation:rounding`, and beside SWAT+
  `rain:set` = SWAT+'s rain on the land within `rain:bound`. SWMM's precipitation is the day's change in running
  totals since the run's start, so `precipitation:rounding` grows with them: (a day of wet steps + 24 per gage + 2)
  x machine epsilon x the totals' sum (Kenney Fort's day 2922, after eight years: 7.1e-6 m3 off on 3,615 m3). Together: SWMM's precipitation = the rain set + the water set, every day.

A site without groups books as before, to the byte (no new accounts). On the campus alone, 30 days, two groups and
1,830 m3 put on: each group's `set` equal to its file, `watering:swmm` within 1.2e-10 m3 of it on every day, the
site's balance closing every day. Against the same run without water, the rain and the rain checks are identical,
and the water went 63% to infiltration, 19% out the outfall, 8.5% to the pond's seepage, 8% to evaporation and 0.7%
into storage.

### Restarts

A save keeps each group's water as set, m3 an hour, beside the rain (`site_<name>.npz`, `watering:<group>`). A restart
writes the run's copy with the warm-up's water on the warm-up's days and the file's after (a scenario's change starts
at the restart, as with the rain), and replays the site through it, so the restarted run is the unbroken run's to the
byte. A restart whose groups differ from the warm-up's is refused.

### Refused

- A subcatchment the .inp doesn't have, or one without area.
- A site keeping its .inp's own rain (no `rain`): the water is written into the gages the run sets.
- A site whose .inp has air temperatures (`[TEMPERATURE]`, without `IGNORE_SNOWMELT YES`): below its dividing
  temperature SWMM turns a gage's water to snow and scales it by the snow catch factor, and irrigation isn't snow.
  Not built [A]; a winter study's site would need the water added after SWMM's snow split (epaswmm-bmi, below).
- The config's own mistakes: a group without a name or with a colon in it, two groups of one name, shares not summing
  to 1, a subcatchment or an hour named twice, hours outside 0 to 23, a daily file without hours, an hourly file with
  them, a day or hour missing, water below zero.

### From a route (built Dec 17, 2026, on epaswmm-bmi 0.5.0)

A group with no file takes the water a route brings during the run: `land:<site>:<group>`, which a water system's
`land_to` names as it names a `land:` route on SWAT+'s HRUs: a component system's, or a class of customers' (`land`
and `land_to` on the class: Water systems with customers, A class's water put on the land).

```toml
[[utilities]]
name = "cedar_park"
# ... a component (B3) whose land return is its lawns' water
land_to = "land:kenney_fort:cedar_park"

[[sites]]
name = "kenney_fort"
# ...

[[sites.watering]]                 # no file: the route's water
name = "cedar_park"
subcatchments = "watering/cedar_park.csv"
hours = [4, 5, 6, 7]               # needed: the route's day over these hours
```

- **When.** The system holds its land water overnight, as it holds its septic water (chain.py), and releases it the
  next day as the route's request, before the sites' day. The driver spreads the day's request over the group's
  `hours` and sends it to the site's worker with the day.
- **How SWMM takes it.** epaswmm-bmi 0.5.0 opens the group's subcatchments for `subcatchment_water~added__volume_flux`
  (`added_water` in the site's TOML): each goes on a hidden gage of its own whose rain is its own gage's plus the
  water, so SWMM takes it as rain, on its parts and its LIDs, from the time it is set (epaswmm-bmi docs/swmm-notes.md,
  Water added on a subcatchment). The site steps the day in pieces (`SwmmSite._run_day`): at each hour where the
  water changes it sets each subcatchment's rate (the hour's m3 by the subcatchment's factor, as a file's depth is)
  and runs SWMM to the next change, then to midnight. The run's copy of the .inp is always written, so epaswmm-bmi's
  own copy goes in the run's folder.
- **The ledger.** The route books `requested` and `delivered` (= the group's `set`), paired; the group books
  `from_route` (the route's day) = `set` in place of `from_outside`. `watering:swmm` adds SWMM's added water
  (`land_surface_water~added__since-mark_time_integral_of_volume_flow_rate`), which epaswmm-bmi books apart from the precipitation, so
  `precipitation` needs nothing taken out for a route's group and stays the forcing's rain; `watering`, `rain:set`
  and the rain checks are as for a file.
- **Restarts.** The water set is kept with the file groups' (`watering:<group>`) and replayed with the same pieces,
  so a restart continues to the byte.
- **Exactness.** On the campus with the synthetic town's lawn water on LAWN (`examples/synthetic/site_land_route.toml`,
  20 days, 421 m3), the route's run is the run a file of the same daily volumes gives: precipitation, infiltration,
  outflow, the outfall and SWMM's residual to 3e-11 m3 a day, `watering:swmm` within 3e-11 of `watering`. What
  differs is where SWMM's runoff clock stops: with added water it stops at every piece's end, midnight included,
  where a file's run lets a dry runoff step (15 minutes on the campus) run past midnight. So a day's evaporation and
  storage change move across midnight by up to 0.12 m3 (their sum the file run's to 1e-11, the 20 days' evaporation
  within 0.01%).
- **Refused:** a route onto a group with a file, an unknown group or site; a group with no file and no `hours`; a
  user's return or land return onto a group (a user's land water is held overnight with its mass for SWAT+'s fields,
  not built for a site; it can return to its system); a route onto a dated site (`from`), as for node routes; a site
  with snow, as for a file; epaswmm-bmi before 0.5.0. A group no route reaches is warned of (it stays dry).

### Tests (`tests/test_site_watering.py`, 18; `tests/test_site_land_route.py`, 12)

- the config form, read from TOML (a list, a CSV of shares, a daily file with hours, an hourly file's column);
- each group's water lands and conserves every day; the site closes with it; the run's copy puts the watered
  subcatchments on their own gages;
- with and without: the rain and its checks the same, the water's difference in the site's outflows equal to the water;
  a group with no water leaves the site as it is to the byte;
- beside SWAT+ and MODFLOW 6: the rain still held to SWAT+'s, the water in MODFLOW 6's recharge;
- a restart to the byte, keeping the warm-up's water when the file changed; other groups refused;
- the refusals above, a user's water onto a group among them;
- the example `examples/synthetic/site_watering.toml`;
- from a route: the system's land water of one day on the group the next, set, landed and closing; the run a file of
  the same water gives (above); `land_to` split between the site and elsewhere by share; a restart to the byte; its
  refusals and the idle group's warning; the example
  `examples/synthetic/site_land_route.toml`;
- from a record-driven class (`land`, `land_to`): the component's land water as a class's daily record leaves the
  site the component run's to the byte; a short day puts on the day's share, split by share beside the class's
  other shares; a restart to the byte; its refusals.

## Forcing: AORC

All models use one weather source. Built now: a user can take its hourly weather from a NextGen run's own forcing
(`forcing.py`, `forcing = {source = "nextgen", catchment = "cat-…"}`). That is temperature, and relative humidity from
specific humidity, temperature and pressure (Bolton 1980), for the user's catchment. So the campus and NextGen see the
same hours. For SWAT+ examples, NOAA's Analysis of Record for Calibration (AORC) is the natural pick: hourly, about
1 km, 1979 onward, the forcing NextGen and the National Water Model are calibrated with, and open on AWS. It is
chosen for this engine on its own merits, independently of Water Ledger's weather (ERA5).

- SWAT+ gets daily precipitation, minimum and maximum temperature, solar radiation, humidity and wind, aggregated from
  AORC over each catchment, through `[weather]` (below).
- Water users get hourly air temperature and relative humidity (from AORC's specific humidity, temperature and
  pressure) at their site, through the `inputs` hook.
- MODFLOW 6 needs weather only if an example uses its ET or unsaturated zone packages.

**Weather into SWAT+ (built Nov 8, 2026; `[weather]`, `weather.py`).** swatplus-bmi writes a series into a
gage's daily records ahead of the day SWAT+ reads them (`set_weather`, 0.6), and into a run's files before it starts
(`project.write_weather`, 0.7.0). The run is then the one a weather file with
those values would give: SWAT+ makes the mean temperature, PET, heat units and stream temperature's air lag from it,
as it always does. Basin Ledger's side:

- **Series.** A CSV per variable (precipitation, maximum and minimum temperature, solar radiation, humidity, wind): a
  date column, then one column per gage, named as the gage's file in the project, in the file's units (mm/day, degC,
  MJ m-2 day-1, a fraction, m s-1). SWAT+ reads a day's weather before the pause that comes before it, and
  precipitation a day earlier still, so a run's first day (two for precipitation) can't be set through the BMI.
  For a fresh run the driver writes those days into the run's copy of the gage files before SWAT+ starts (decided
  Nov 9, 2026), then sets the rest after it starts, to the run's end, so the run is the series from its first day.
  It stops the run on a day past the series' end rather than leave SWAT+ on its files (decided Nov 9, 2026: a
  silent fallback to the files would mix two sources in one run).
- **Changes** (`[weather.change]`): a factor for precipitation, solar radiation, humidity (capped at 1) and wind, a
  shift for both temperatures, each one value or 12 monthly values (the delta-change method). A change applies to
  the series, or to the project's own records where no series is given, so a wetter or warmer case needs no files.
- **Scenarios.** A case from a saved warm-up keeps the warm-up's records up to its restart and writes its own from
  the first day it can (`run_case(..., change=...)` editing `cfg.weather`). A case with the warm-up's weather matches
  the unbroken run bit for bit.
- **Water users** on a SWAT+ station's weather (`forcing = {source = "swatplus"}`) read the series where it replaced
  the files, so the campus and SWAT+ see the same days, made hourly on the sun's clock at the station
  (components-and-links.md, "The run's clock"). Beside temperature and humidity, a user whose component takes
  them gets the station's precipitation (m s-1), solar radiation (W m-2) and wind (m s-1), each the day's mean rate
  all day (Dec 5, 2026, for the lagoon towns and the ponds, whose water and energy balances lean on rain, sun and
  wind) [A]. SWAT+'s wind is at its own measurement height, so a pond's `wind_height_m` should say so. A `[forcing]`
  place gives a user its precipitation too. Surface pressure isn't passed: CoolingWaterBmi takes it, and a pressure
  from a station's elevation would change every existing data center's run.
- **Gridded data to gages** (`from_grid`): each gage takes its nearest cell, or the area-weighted mean of the cells
  nearest the HRUs whose station reads it (`hru_points`, from `hru.con` and `weather-sta.cli`). Fetching ERA5, AORC
  or a climate model's output belongs in a study; Basin Ledger takes the daily grid.

Limits, all SWAT+'s or swatplus-bmi's:
- A case from a warm-up takes its own weather from the day after its first (two days after, for precipitation):
  SWAT+ has read those days, and the saved state holds the warm-up's. The summary gives each variable's first and
  last day of weather.
- Only inside each gage file's period (SWAT+ generates the days outside it) and only for daily gages; missing days
  (-99) in a changed record are refused, since SWAT+ generates them.
- Gages are per file, not per HRU. A series changes a gage's values, not which gage a station uses, so finer weather
  needs more gages in the project's files (one per grid cell, say), with stations and HRUs pointing at them. Editing
  a project's stations isn't built: it is the project builder's job (the hydrofabric builder, or QSWAT+).
- Not built: weather from a model stepped with the basin (a component setting each day's record a day or two
  ahead through `set_value`).

## The MODFLOW 6 coupling

Prior work is summarized in `docs/prior-art.md`. Every published SWAT or SWAT+ coupling with MODFLOW compiles
MODFLOW-NWT into one executable, or uses SWAT+'s own gwflow module. The only SWAT+ to MODFLOW 6 coupling in Python
we found is a 2026 conference abstract (Nikiel and Żurek), with no code. Basin Ledger's coupling differs in four
ways:

- the two models stay separate programs, each unmodified;
- they exchange water through standard interfaces;
- every exchange is checked by a ledger;
- the coupling is general over places and water users.

**One-way: recharge and wells (built).**

- After SWAT+'s day, the driver reads each aquifer's recharge (`soil_water_sat-zone_top__recharge_volume_flux`, m s-1), or each
  HRU's percolation (Recharge from HRUs, below).
- The area map spreads it over cells. A cell's rate is the sum over the objects covering it of rate × overlap area,
  divided by the cell's area. Volume is kept exactly.
- The rate goes into MODFLOW 6's recharge package for the same day.
- Users' well withdrawals are summed per well and set in the well package.
- In the ledger, recharge sent (rate × mapped area) equals recharge received (RCH `SIMVALS`), and well pumping
  requested equals pumped, every day.

In one-way mode SWAT+ keeps its own aquifer and baseflow, and MODFLOW 6 is a reading of what the same recharge does to
heads and to stream leakage. Each model keeps its own calibration. This is enough to show drawdown at a utility's wells
and when depletion reaches a stream. It is not enough to change the streamflow SWAT+ reports.

**Recharge from HRUs (built Nov 8, 2026; `[recharge] source = "hru"`).** SWAT+'s aquifer is lumped per subbasin, so
mapping aquifers to cells spreads recharge evenly within each subbasin: a cell under row crops on outwash takes the
same rate as one under forest on till. Bailey et al. (2025) map HRU recharge to cells by area. Basin Ledger does the
same with swatplus-bmi 0.6.0's `soil_water__percolation_volume_flux`: each HRU's percolation out of the bottom of its soil
profile, the day just done.

- **The map** gives each HRU's ground in each cell (object, cell, area_m2; the cell as layer, row, col or layer,
  icell2d), from HRU polygons (flopy's GridIntersect) or, where HRUs are raster classes on a structured grid, from their
  pixels (`mapping.pixel_rows`, which splits each pixel exactly among the cells it overlaps and takes a pixel shared by
  several HRUs in their shares).
- **Volume.** Each HRU's rows are scaled to add to its area in SWAT+ (`hru.con`; `AreaMap.conserving`), so a cell
  takes each HRU's percolation by its share of that HRU's ground, and the volume sent is percolation times HRU area,
  exactly. The map places water; it never adds or loses any, so `recharge:by_the_map` is zero. The area check
  (`area_rtol`) compares the map's ground with SWAT+'s areas before scaling.
- **Against SWAT+'s aquifers.** SWAT+ 62.0.1 puts the same day's percolation into the HRU's aquifer: the HRU's
  recharge hydrograph is percolation times its area (`hru_hyds.f90`), and the aquifer takes the sum of what reaches
  it (`aqu_1d_control.f90`; the recharge delay is commented out in 62.0.1). Where every HRU recharges an aquifer, the
  two paths carry the same water each day, so the driver books SWAT+'s own aquifer recharge
  (`recharge:swat_aquifers`) and holds `recharge:made` to it (1e-5, for float32 reads and areas rounded to 1e-5 ha).
  A project whose HRUs send recharge elsewhere would fail that pair, and should say so. A project with no aquifers
  has nothing to hold it to.
- **What it changes.** Where the water lands within a catchment, not how much.
- **An unsaturated zone between the soil profile and the water table:** SWAT+ 62.0.1 has none, with its delay
  commented out. A one-parameter delay in the handoff is below; MODFLOW 6's UZF on chosen cells is its own section
  ("The unsaturated zone through MODFLOW 6's UZF"). Water back up from the water table into the soil is below that.

**A delay between the soil and the water table (approved by Andrew Nov 30, 2026, for the Virginia study; released in 0.32.0;
`[recharge.delay]`, `coupling/recharge.py`'s `RechargeDelay`).** Without it, water out of the bottom of SWAT+'s
profile is MODFLOW 6's recharge the same day, so no travel time passes between the profile and the water table
(14.5 m below it under the Rappahannock's cross-section cell; median depth to water 11.7 m there, 7.4 m over the
Dowagiac's domain and 10.8 m under its kettle uplands). Mass is conserved, but the recharge pulse reaches the table
undamped, and a calibration can push specific yield up to damp it instead, which would bias well drawdown. SWAT-MODFLOW
uses an exponential delay; GSFLOW, MODFLOW's UZF. The Rappahannock chose the delay (one parameter, no cost to MODFLOW
6's solve) over UZF (longer runs, solver risk, three or four new parameters a zone): its METHODS.md, section 12, "No
unsaturated zone below the soil profile".

- **The store.** Each cell's recharge passes through a linear store first: dS/dt = i - S / tau, the day's inflow at a
  constant rate over the day, solved exactly over the day (S1 = S0 e^(-1/tau) + I tau (1 - e^(-1/tau)); released =
  S0 + I - S1). Released is never negative when the inflow isn't, and tau = 0 passes the day straight through. A
  store per cell rather than per HRU piece: a linear store's pieces with one tau add up to one store, so it is the
  same water, and tau belongs to the ground under the cell (its depth to water), not to the HRU above it.
- **What it does.** To an annual cycle of recharge the store keeps 1 / sqrt(1 + (w tau)^2) of the swing at the water
  table and lags it atan(w tau) / w (w = 2 pi / 365.25 d): 89% and 27.7 d at tau = 30 d, 70% and 46.6 d at 60 d,
  54% and 58.0 d at 90 d (tested; METHODS.md gives the first two lags to the day below). Volumes are kept; timing
  moves by weeks.
- **Tau.** Days, per cell: one value (`tau_days = 30`), a value per zone (`tau_days = {upland = 60, valley = 15}` with
  `zones`, a CSV of cells and zone), or a value per cell (`map`, a CSV of cells and tau_days, e.g. scaled to the
  thickness above the water table). Cells as the recharge map gives them (layer, row, col; layer, icell2d; or node).
  Every cell the recharge map reaches needs one. Tau is an assumption [A] until calibrated: a study states its source
  (groundwater ages, a thickness scaling, the seasonal amplitude of heads).
- **Calibration.** A parameter of model `recharge`, target `delay.tau:all` or `delay.tau:zone=<id>`, multiplies the
  configured tau (log transform is the natural one); the driver sets it as the run starts.
- **What goes through it.** The surface model's recharge only. Groundwater the soil didn't take
  (`[groundwater_to_soil] rule = "water_table"`) is at the water table already, and a nested site's infiltration and
  seepage go straight in [A: a site's footprint is small, and a basin study's tau isn't the site's], as does a
  closed depression's water (`[kettles]`, `kettles:sent`) [A: ponded water under a kettle drains through a floor that
  is often near the water table, and a basin-wide tau isn't its travel time; a study that needs one delays it in its
  own design].
- **The ledger.** `recharge:sent` (what left the soil) = `recharge:delay:released` + `recharge:delay:store_change`,
  every day, and `recharge:received` is paired with the release in place of `recharge:sent`. `recharge:delay:in_store`
  is the store at each day's end, a state (not summed). The summary's `recharge_delay` gives tau's range over the
  mapped cells, the store at the run's start and end, and the run's sent and released; the basin balance carries
  `recharge_delay_storage_gain`. With MODFLOW 6 at its own steps, the release is what is held for the step.
- **Restarts.** The store is in the saved state (`basin.json`, `recharge_delay`, each cell's m3 and what the run
  started with), and a restart carries on bit for bit. A restart from a warm-up run without the delay, or the other
  way round, is refused: the water in transit would appear or vanish.
- **Default off.** Without `[recharge.delay]` the link is as before, to the byte (every golden reference unchanged).
- **Mass in a store of its own** (since Dec 7, 2026; "Mass through the unsaturated zone" below). With
  `[transport]`, each species' recharge mass goes through a store beside the water's, emptied at the same rate, so
  the store is well mixed [A]. That is fair where the unsaturated zone is thin, as the Dowagiac uses it (under 3 m). A
  solute's travel time through a thick one is not the water's: a pressure signal crosses in weeks to months,
  dissolved nitrate moves with the water itself, about water content x thickness / recharge (decades at 10 m and 100
  mm a year), which is what UZF with UZT is for. `[salt]` with the delay stays refused.
- **Starting.** The store starts empty, so a cold start's first months take less recharge than SWAT+ sends; a warm-up
  of a few tau (or a year) fills it. A restart from a warm-up run with the delay carries the store over.

To turn it on, a study adds to its example's config:

```toml
[recharge.delay]
tau_days = 30                      # [A]: one value for every cell; or
# zones = "maps/delay_zones.csv"   #   layer,row,col,zone (or layer,icell2d,zone; or node,zone)
# tau_days = {upland = 60, valley = 15}
# map = "maps/delay_tau.csv"       #   layer,row,col,tau_days: a value per cell (no tau_days then)
```

and, to calibrate it, a row in its parameters table: `rch_tau,recharge,delay.tau:all,1.0,0.2,5.0,log`. Its warm-up
is run again with the delay on (a restart from one without it is refused).

**Groundwater up into the soil (built Nov 8–9, 2026, on swatplus-bmi 0.7.0;
`[groundwater_to_soil]`, `coupling/gwsoil.py`).** Recharge HRU by HRU sends water down. Where MODFLOW 6's water table
rises into an HRU's soil profile (wetlands, low ground beside streams, outwash with a shallow water table), water
should also come back up, so the soil and its plants can use it and a saturated profile sheds it as runoff. On
glacial-drift basins this is likely the larger effect: a shallow water table supplies wetland ET through the summer,
and one-way recharge can't represent it.

swatplus-bmi's `gw-soil` branch adds `soil_layer_water__groundwater_inflow_volume_flux`: per HRU soil layer, m s-1 over the
HRU's area, set for the next day, at least zero, and refused in a project that runs SWAT+'s own gwflow. SWAT+ adds it
to the layers where gwflow puts its own (`gwflow_soil`, before the day's infiltration and percolation) and counts it
in `gwsoilq` (`hru_wb`, `basin_wb`). Then SWAT+ moves it as any soil water: to the plants, out as lateral flow, down
as percolation, or to the surface where the profile can't hold it. Read back after the day, it is what went in. The
same branch reads each layer as SWAT+ keeps it (bottom depth, water, saturation, field capacity), which sizes and
places the transfer.

```toml
[groundwater_to_soil]
rule = "drain"        # chosen Nov 9, 2026; or "gwflow". Required, no default
cap = "none"          # chosen Nov 9, 2026; or "room". Required, no default
package = "soil"      # a DRN (drain) or WEL (gwflow) package with one entry on each mapped cell
```

It needs SWAT+, MODFLOW 6, the HRU map (`[recharge] source = "hru"`) and the two-way `[exchange]`, so SWAT+'s
aquifers pass recharge through and groundwater is MODFLOW 6's alone. The rule and the cap have no default: they are
choices with consequences (below), so a config states them; the examples use the ones chosen, `drain` and `none`.

- **The water table under each HRU.** The HRU map gives each HRU's ground in each cell. Depth to water is MODFLOW 6's
  top less its head, so the depth and the head come from one model. A layer is below the water table where its
  bottom is deeper than that.
- **How much leaves a cell** (`rule`):
  - `drain`: a drain at the bottom of the soil profile under the cell (MODFLOW 6's top less the profile depths of the
    HRUs over it, by their shares of the cell), at the conductance in the package's input [A]. MODFLOW 6 computes the
    outflow inside its solve, at the heads as they converge, and books it in its budget.
  - `gwflow`: SWAT+ gwflow's rule. Each day, specific yield × the water table's height above each HRU's profile
    bottom × that HRU's ground in the cell, at the day's starting heads, taken by a well.
- **The cap** (`cap = "room"`): no cell gives more than the room left (saturation less water, as SWAT+ had it at the
  end of its day) in its HRUs' layers below the water table. For `gwflow` the well's rate is cut. For `drain` the
  drain's elevation is raised before the solve so its outflow at the day's starting heads fits. A head that rises
  during the day takes a little more, which SWAT+ sends to the surface. Raising the elevation between MODFLOW 6's
  outer iterations, as the exchange's supply limit moves stages, was tried first: the elevations crept by fractions
  of a millimetre each iteration, MODFLOW 6 stopped converging, and on some runs it aborted.
- **Into the layers.** What left a cell is split among the HRUs over it by their ground, and each HRU's part among
  its layers below the cell's water table by their thickness below it (gwflow's split). Water from a cell whose
  water table is below one HRU's profile (the drain sits at the cells' share-weighted profile bottom) goes to that
  HRU's bottom layer, and the ledger says how much (`gw_soil:to_bottom_layer`). The next day it goes to SWAT+.
- **Ledger.** `gw_soil:sent` (out of MODFLOW 6 today, the soil package's budget), `gw_soil:due` (into SWAT+ the next
  day, the same water) and `gw_soil:received` (what SWAT+ reports went in), with `due` = `received` checked every
  day to SWAT+'s 4-byte reals. The last day's water is in transit (`in_transit_gw_soil` in the summary) and is saved
  with a state, so a restart carries it. The soil package is a coupled link, not a boundary. The whole-basin balance
  counts it on both sides: out of MODFLOW 6, and into SWAT+'s land budget as `gwsoilq`. Capture
  (`analysis.capture`) has a `from_soil` part: pumping can draw the water table out of the soil.

Tested on Osu_1hru over the small aquifer with its land surface 0.5 m above the starting water table (the profile is
0.75 m), for a year, with each rule and each cap:
- what leaves the cells, by MODFLOW 6's budget, is what SWAT+'s layers receive the next day;
- the whole basin closes, and SWAT+'s printed `gwsoilq` matches what was received;
- the cap holds water back under both rules;
- a restart carries what is due, and matches the unbroken run bit for bit;
- a water table below every profile moves nothing, and the run matches the one without the link bit for bit.

What each choice does, and what was chosen. Decided Nov 9, 2026 (Andrew): `rule = "drain"` and `cap = "none"`. The
examples use them; the config still requires both, and `gwflow` and `room` stay as options. The drain departs from
SWAT+ gwflow's published rule (Bailey et al. 2020, `docs/prior-art.md`), which takes the whole saturated thickness
inside the profile each day by specific yield; the drain's conductance is a new parameter [A], calibrated with the
rest. With no cap, water the profile can't hold runs off at the surface.
1. **The rule.**
   - `drain`: head-dependent and implicit in MODFLOW 6's solve, so it is stable at a daily step. Its one parameter,
     the conductance, decides how fast the water table is held at the profile's bottom: high, and the cell can't rise
     above it; low, and water stays in MODFLOW 6 and reaches the streams instead. It is calibrated with the rest
     [A]. On the test, a year moved 71,300 m3 from 10 ha at a conductance of 10 m2 d-1 per cell.
   - `gwflow`: no new parameter, and what SWAT+ users know. It is explicit, though: it takes the whole saturated
     thickness inside the profile every day, at the day's starting heads, so a cell's head can swing between days.
     On the test it moved 89,300 m3, and its first day took 3,750 m3, the storage above the profile's bottom
     that had built up before the link.
2. **The cap.** `none` lets SWAT+ decide: what the profile can't hold runs off at the surface (saturation-excess
   runoff, the process at seeps and wetlands). `room` leaves that water in MODFLOW 6, where it reaches the streams as
   base flow, later. Both close the balance; they differ in timing and path. On the test the cap cut a year's water
   by about a quarter (drain) and four tenths (gwflow).
3. **Lag.** The water reaches SWAT+ the next day, as the stream exchange's does. Same-day would need SWAT+ to run
   after MODFLOW 6, which the day's order (SWAT+ first, its recharge into MODFLOW 6) doesn't allow.
4. **Cycling.** Water that comes up and percolates back down returns to MODFLOW 6 as recharge the same day (SWAT+
   adds it before percolation). The ledger shows both directions, gross: net changes the heads, gross is what a
   wetland's ET draws on.

Not built: a check at start-up that the flow model has no EVT or UZF package (SWAT+'s soil now takes ET from
groundwater, and a second ET would count it twice); an example should leave them out.

**Recirculation: gross and net recharge (built Nov 27, 2026, for the Virginia study; bookkeeping only).** With
groundwater up into the soil, part of what MODFLOW 6 sends up percolates again, the same day or later, and is counted
again as recharge. In the Rappahannock about 60% does: about 282 mm a year of gross percolation against 165-180 mm
net. Recharge alone, then, overstates what the land gives the aquifer. Nothing here changes a flow.
- **The whole basin** (`balance.basin_balance`): `recharge_gross` (what MODFLOW 6 received from the land),
  `groundwater_to_soil` (what it sent up, its soil package's budget), `recharge_net` (the difference) and
  `recirculation_share` (sent up over gross). The run's `summary.json` gives the same from the ledger
  (`recirculation`) when the link is on. Every existing key and ledger account is unchanged.
- **By HRU group** (`[outputs] recirculation = true`, `balance.recirculation(run, groups)`). The driver reads each
  HRU's day from SWAT+ after it runs (`hru_wb`: percolation, `gwsoilq`, plant and soil ET, lateral and tile flow,
  saturation excess, with precipitation, irrigation, ET and runoff for reference), sums them over the run in m3
  (`balance.HruWater`, carried by a restart), and writes `outputs/recirculation_hru.csv`. SWAT+'s average-annual
  HRU file can't serve: it is written at the end of `time.sim`'s period, which a coupled run rarely reaches, and a
  daily HRU print is gigabytes for thousands of HRUs. The reads need SWAT+'s daily records from the first year
  (`records_every_year`, which changes what SWAT+ prints, not what it simulates). `recirculation` groups the HRUs by
  land use (each HRU's `lu_mgt`), one by one, or by a dict, and gives each group and the basin its percolation,
  groundwater to soil and net recharge, in m3 and mm a year.
- **Where the water that came up went** is an estimate [A]. SWAT+ mixes a layer's water, so it can't say which drop
  percolated. The split takes the soil's water as well mixed: over the run, the water that came up leaves the soil
  in the proportions all the soil's water left it, by percolation, ET (plant and soil), lateral and tile flow, and
  saturation excess. The four parts add up to what came up. Saturation excess is only what SWAT+ records as `satex`,
  which SWAT+ 62.0.1 does only with its own gwflow on (`swr_satexcess.f90`); otherwise what a full profile sheds is
  in its surface runoff with the rain's, and that part reads 0. An exact split would need a tracer carried through
  SWAT+'s soil.
- Tested (`tests/test_recirculation.py`, Osu_1hru over the small aquifer with its water table in the soil, as the
  link's own tests): net = gross - groundwater to soil, and the summary agrees with the ledger; the HRU's sums agree
  with the ledger's (`gw_soil:received`, `recharge:made`) to 4-byte reads; the split adds up to what came up; the
  ledger is the same to the bit with the table on and off; a restart carries the sums exactly; without the link the
  recharge is all net. Without the table, the ledger is the same bit for bit as 0.18.0's, with the link on and off.
  On that test (a paddy whose water table is held in its profile), more comes up than goes down: 711 mm against 696
  mm, so net recharge is slightly negative; about 68% of what came up went back down, 32% to ET.

**Two-way: stream-aquifer exchange (built with RIV, and with SFR since Nov 11, 2026; `coupling/exchange.py`,
`examples/synthetic/two_way.toml` and `sfr.toml`).** MODFLOW 6 computes the exchange between streams and the aquifer,
through a river (RIV) or a streamflow routing (SFR) package, and that exchange replaces SWAT+'s aquifer return flow.

- **No double counting.** SWAT+'s aquifer must stop returning water once MODFLOW 6 does.
  - This is done in the run's copy of the SWAT+ inputs, not in SWAT+'s code. SWAT+ 62.0.1 returns flow when the depth
    to water is at or above `flo_min` (m) and allows revap above `revap_min`, so both are set to a depth the water
    table can't reach (−1e6 m), and `rchg_dp` is zero. SWAT+'s aquifer then only receives recharge and holds it.
  - The ledger holds SWAT+'s aquifer outflow (`aquifer_water~outgoing__volume_flow_rate`) at zero every day.
  - A test checks that SWAT+'s aquifer storage grows by exactly the recharge sent to MODFLOW 6.
  - Recharge is counted once, in MODFLOW 6.
- **Per channel, net.** The exchange on day *d* is summed per SWAT+ channel through the channel map (`all:<channel>`,
  or a CSV of RIV cells by channel). The driver adds one point source (`gw_<channel>`) and one place of use
  (`seep_<channel>`) per coupled channel to the run's copy of the project.
- **Into SWAT+.** Since swatplus-bmi 0.2.0, the day's net exchange is set directly as the channel's groundwater
  exchange (`channel_water__groundwater_exchange_volume_flow_rate`) on day *d*+1. A gain joins the channel's inflow before
  routing. A loss comes out of the day's outflow, no more than is there, and counts as SWAT+'s channel seepage, so
  SWAT+'s channel balance closes. The ledger enters what SWAT+ reports it actually exchanged.
  - Before 0.2.0, the exchange went through one point source and one water allocation place of use per channel.
  - A negative point source would not work: SWAT+ 62.0.1 records it in full even when the channel can't supply it.
- **Limited by supply (built Nov 6, 2026; `[exchange] limit`, on by default).** A channel's net exchange (its
  river cells' gains and losses, its drains' seepage and its lakes' exchange) can't take more than the channel has
  without today's exchange, which won't be there tomorrow when this one is taken. The limit works inside MODFLOW 6's
  solve: after each outer iteration, a channel taking more than that at the heads as they are has its stages
  lowered by one depth, no entry below its bottom (`limit_to_supply`), and the day is done when the solve has
  converged and no stage moves more than `limit_tolerance` (1 mm by default). The ledger records the depth
  (`exchange:<channel>:stage_lowered_m`). The stages move for at most half the solver's `outer_maximum` or 30 rounds
  after convergence; the rest of the day solves them as they stand (0.10.1). Each day's search starts from yesterday's
  lowered stages (`limit_warm_start`, on by default from 0.10.1), saved with a restart: the depths are lowered from
  the day's own stages either way, so only the number of outer iterations changes (a 1,157-channel study basin's
  summer days went from 35-54 to 7-13).
  Two earlier forms failed on a study basin: a limit set before the solve, at the day's starting heads (wells and
  drains beside a river pull its heads down during the day), and a limit that counted the channel's own gain from
  the day before, so it lost on alternate days what it had gained.
- **Shortfalls.** What the channel still can't supply is entered in the ledger: water MODFLOW 6 took from a stream
  that, in SWAT+, wasn't there. Most of what remains is the one-day lag. Over 120 days on a 600 km2 glacial-drift
  basin the shortfall is
  16.3 million m3 without the limit (35% of the exchange) and 0.2 million m3 with it (0.7%); the run takes about
  twice as long. In the synthetic two-way example it is 186 m3 over three years without the limit and 76 m3 with
  it, of about 61,000 m3. Each day starts from its own stages, so a restarted run matches.
- **Through SFR (built Nov 11, 2026; `[exchange] package` an SFR package).** SFR computes each reach's stage from its
  flow by Manning's equation and its leakage at that stage, inside MODFLOW 6's solve, and a reach can't lose more than
  it carries. So it replaces both RIV's fixed stage and the stage-lowering limit, and suits headwater drains that go
  dry.
  - Each day, a coupled channel's water without today's exchange (what the limit uses) goes in as the inflow of the
    channel's top reach (`exchange:<channel>:sfr_inflow`). The reaches below carry it, less what they lose and plus
    what the aquifer gives. The channel's net exchange goes to SWAT+ the next day, as with RIV.
  - SFR's outflow from a channel's last reach isn't entered anywhere: SWAT+ routes the channel's water on, and is
    the only model routing water between channels. SFR's reaches therefore connect only within a channel. A reach
    flowing into a reach of another channel, or one not coupled, is refused at start-up (cut that connection when
    building the model from the SWAT+ channels), as is a channel with more than one top reach.
  - Also refused: diversions and the mover where it doesn't line up (water SWAT+ doesn't see; below, "the mover in
    the line-up rule"), SFR's storage option (kinematic-wave routing:
    water held in the reaches from day to day, which a restart would need), `[exchange] limit = false`, `[rivers]` on
    the SFR package, and transport with an SFR exchange (MODFLOW 6's SFT package, not built).
  - Manning's constant must be for the model's units: `UNIT_CONVERSION 86400` (or `TIME_CONVERSION 86400`) for meters
    and days, 1.486 × 86,400 for feet and days (to a thousandth: the 1.486 written for feet is 1.4859). MODFLOW 6's
    default, 1, is for meters and seconds; on it, a reach of the synthetic example a few centimeters deep came out
    eight meters deep. It is refused.
  - Maps give each reach's cell, or its 0-based number (`object, reach`), since several reaches can share a cell.
  - **Built from the channels (Nov 11, 2026; `coupling/sfr.py`).** `channel_reaches` cuts each SWAT+ channel's line,
    drawn downstream, into reaches on a structured or vertex grid (flopy's GridIntersect; a line back into a cell
    makes a second reach there), in order downstream. `add_sfr` writes the package the exchange takes: reaches
    chained within each channel only, Manning's constant for meters and days, no inflow of its own. `write_reach_map`
    writes the map. The streambed top, width, thickness, conductivity, roughness and layer are the study's [A],
    given per reach, per channel or once. Slopes come from the tops; a streambed rising downstream is refused (a DEM
    shows culverts, ponds and bridges, and correcting them is the study's), a flat one needs `min_slope` [A]. USGS's
    SFRmaker builds SFR from hydrography on structured grids, with DEM sampling and smoothing; a package from it, or
    from anywhere, is checked the same way at start-up. The synthetic example's package is built with the helper.
  - Without storage, SFR keeps no state between days, so a restarted run matches the unbroken one bit for bit
    (tested).
  - In the synthetic example (`sfr.toml`: `two_way.toml` with the river as ten SFR reaches of the RIV entries' bed
    conductance), the reach gains on 1,074 days and loses on 22 in three years, never more than its inflow; the
    shortfall from the one-day lag is 6 m3 of about 62,000 m3 exchanged.
- **Lakes at a fixed stage (built Nov 13, 2026; `[exchange] lakes`, `examples/synthetic/lakes.toml` and
  `lakes_sfr.toml`).** On a glacial-drift study basin the lakes are SWAT+
  reservoirs, each between a flowpath's channel and the next channel down, but MODFLOW 6 had none: the aquifer was
  asked to supply the lakes' water, and lake cells drained only through seepage drains. swatplus-bmi had no reservoir
  exchange variable then, so a lake couples through a channel, as the drains do. (swatplus-bmi 0.11.0 has one: a
  MODFLOW 6 LAK lake coupled to its SWAT+ reservoir is `[[lakes]]`, below.)

  ```toml
  [exchange]
  lakes = {package = "lakes", map = "maps/lakes.csv"}   # a RIV package; object, layer, row, col (or layer, icell2d)
  ```

  - The package is a RIV package of the lakes' own. Its entries are lake cells at a fixed stage, the lake's surface,
    set by the study in the package's input [A], with the lakebed's bottom and conductance [A]. Basin Ledger changes a
    stage only through the supply limit below, and puts it back after the day, as for the rivers.
  - The map gives each lake cell its outlet channel (the channel the reservoir flows into), which must be one of the
    exchange's coupled channels (the rivers' or the drains'); the lakes may use only some of them.
  - The lakes' net exchange per channel (positive to the stream) joins that channel's exchange the next day, as the
    drains' seepage does, and is booked as `exchange:<channel>:lakes`, the lakes' part of `to_stream`. It is in
    `due`, `applied` and `shortfall` with the rest. The package's coupled entries are a link, not a boundary flow.
  - **Supply.** A lake can't take more from its channel than the channel has (the `available` of the limit and of
    SFR's inflow). With a RIV exchange the limit works on the river and lake entries together: a channel taking more
    than it has has its river and lake stages lowered by one depth (the drains' seepage still adds to what is
    available). With SFR, which has no limit of its own here, the lakes get one: only their stages are lowered,
    against `available`. It doesn't count SFR's own reach losses from the same channel, so where both take water
    from one channel the excess over `available` is a shortfall, booked in the ledger. That should be rare: a lake's
    outlet channel carries the lake's outflow. The ledger records the depth as
    `exchange:<channel>:lake_stage_lowered_m` (with RIV, the same as `stage_lowered_m`).
  - Refused at start-up: a package that isn't RIV, the exchange's own package or the drains', `[rivers]` setting its
    stages, a mapped channel the exchange doesn't couple, and transport with lakes (their losses would need their own
    concentrations; not built).
  - In the synthetic example (`two_way.toml` with a four-cell lake east of the well at 88.5 m, lakebed 2 m deep, 10
    m2 d-1 per cell [A]), over three years the lake gains on 741 days and loses on 355 with RIV (4,900 m3 to the
    stream, 3,000 m3 from it), and 570 and 526 with SFR. The limit lowers the lake on 87 days with RIV and 224 with
    SFR. The shortfall, the one-day lag, is 518 m3 with RIV and 248 m3 with SFR, of about 65,000 m3 exchanged; no
    day's lake and reaches together took more than the channel had under SFR. A lake of zero conductance gives the
    run without lakes bit for bit, and restarts match the unbroken run bit for bit.
- **Stage.** With `[rivers] stage = "surface_depth"`, MODFLOW 6's river stage on day *d* is the river bottom plus
  the bed thickness plus SWAT+'s channel depth for day *d* (`channel_water__depth`, on SWAT+'s rating curve,
  swatplus-bmi 0.2.0). Otherwise it is fixed in the input. Under a NextGen replay the same setting uses t-route's
  depth.
  That depth carries yesterday's exchange; `exchange_in_stage = "today"` puts today's in it instead (see "The stage
  with today's exchange").
- **Stage floor** (built Nov 27, 2026, for the Virginia study; opt-in, off by default). A river whose bottom was
  set below a surveyed water surface sits that far below it when SWAT+'s channel is shallow. In the Rappahannock
  build the main stems' bottom is the DEM's water surface less 2 m (1 m of channel, 1 m of bed), and SWAT+'s
  low-flow depth on those 100-190 m wide stems is about 0.4 m, so their stage was about 0.6 m below the surveyed
  surface: an extra drain through the lower basin. With `stage_floor = "<column>"`, a column of the rivers' map
  gives each cell's floor (m, the model's datum; blank for none), and the day's stage is the larger of the floor and
  bottom + bed thickness + depth, cell by cell.
  - It needs a stage set from the depth (`surface_depth` or `nextgen_depth`) and a map file (not `all:`), and the
    column; a value that isn't a finite number is refused. Cells no channel sets keep their own stage.
  - The exchange's supply limit still lowers a floored stage when the channel can't supply the loss, so a dry
    channel doesn't leak water it doesn't have. The floor is the stage before the limit.
  - Logged: a start note gives how many cells have a floor and how many of those floors are above the bed's top;
    the ledger counts the cells held at their floor each day (`rivers:stage_floor:cells`) and the raise summed over
    them (`rivers:stage_floor:raise_m`, m); `outputs/stage_floor.csv` lists each floored cell with its channel, its
    floor, the days held at it and the raise summed over those days (m days).
  - Tested (`tests/test_stage_floor.py`, the synthetic two-way example's river): a floor below every day's stage
    gives the run without it bit for bit (the new counts aside); a floor above it holds on the cells that have it and
    not elsewhere, as the ledger and the CSV say; the whole basin closes over two years with half the river floored;
    bad settings are refused. Without `stage_floor` the ledger is the same bit for bit as 0.18.0's, with and without
    a stage from the depth.
- **Timing.** The exchange is explicit with a one-day lag. Volume is conserved (ledger pairs): each day's exchange is
  due in SWAT+ the next day, and the last day's is reported as in transit. Timing shifts by a day, which is small
  against the time scales of groundwater response. Iterating within the day by branching SWAT+
  is possible but costs a SWAT+ day per iteration. It will be tried if the lag matters for an example's question.
- **Mapping.** Channels map to cells by length (`object, layer, row, col, length_m`, or `object, layer, icell2d,
  length_m` on a vertex grid), or to SFR reaches by number (`object, reach`). Conductance comes from the MODFLOW 6
  model, not from the map.

**Wells.** A utility's wells are MODFLOW 6 wells named in the config, each by cell. A well screened over several layers
will use the MAW package. The chain splits a utility's groundwater withdrawal among its wells by share or by capacity.
A drawdown-limit rule reads the head at a well's cell or at a sentinel cell.

## Balances: quantity and quality

The ledger enters, every day, each transfer as sent and as received, plus each component's own balance terms.

- **Held now, by tests on the synthetic example:**
  - recharge sent = received, against SWAT+'s printed aquifer recharge and MODFLOW 6's budget file;
  - every route: requested = delivered (+ shortfall for SWAT+ withdrawals), and never more delivered than asked;
  - the channel's outflow changes, the same day, by what the users' routes put in and took out;
  - the utility chain: production = delivery + losses = the sum of its sources; sewer = outfall;
  - each user's withdrawal + gain = consumption + return, every hour and every day;
  - two-way: SWAT+'s aquifer returns nothing and stores exactly its recharge; each day's river exchange arrives in
    SWAT+ the next day, whole, with any shortfall reported;
  - MODFLOW 6's budget (storage, recharge, wells, river) closes every day to 1e-7 of the gross flow;
  - restarts: a run saved and carried on matches the unbroken run bit for bit.
- **Quality.** Constituents are masses (kg), never concentrations, across every transfer:
  - a user's return carries its loads (dissolved solids concentrated by evaporation, a cooling tower's blowdown) to the
    outfall;
  - the outfall becomes a SWAT+ point source with those loads;
  - temperature is carried as heat (volume × temperature) and becomes a temperature only at the receiving water.
  - Built: intake concentrations as an input to user components
    (`water_user_intake_water_<species>__mass_concentration`), set each day from the aquifer at a user's well, and a
    return's heat booked at its point source (`route:<point source>:heat_m3C`). Nitrate and soluble P cross every
    SWAT+-MODFLOW 6 link with their mass (Water quality across links, stage 2). Still needed: a return's loads to its
    point source (swatplus-bmi has `point-source_water_<sp>__mass_flow_rate`; the routing isn't built).
- **Whole basin.** For each example, a basin-wide check closes over the run:
  - precipitation = evapotranspiration + streamflow out + change in soil, aquifer and channel storage + net user
    consumption + transfers out of the basin;
  - the same for each constituent's mass, from SWAT+'s and MODFLOW 6's own budgets plus the ledger.

## Conservation across links (Andrew, Nov 6, 2026; written before the fixes)

The models must never fight. Water may enter from outside (a supply, recharge where no surface model runs, a fixed
head), but every crossing of a model boundary is an account in the ledger, and no link makes or loses water. Sent =
received is necessary, not sufficient: the first coupled run of a study basin (600 km2 of glacial drift) balanced
every pair and still had four leaks, each of which the pairs hid:

| Leak | Size in that run | Why the pairs passed |
|---|---|---|
| Recharge mapped onto more area than the surface model makes it on (lakes in the catchments; a catchment outside SWAT+ given the mean rate) | 28 million m3, 9% of recharge | "sent" was figured on the mapped area, not SWAT+'s |
| Losing reaches taking water the channel didn't have (headwater channels left nearly dry once SWAT+'s aquifers pass recharge through) | 84 million m3, 30% of recharge | booked as a shortfall, while MODFLOW 6 kept the water |
| A starting state not consistent with the coupling (a steady state solved with every reach able to lose) | 49 million m3 of storage drained | storage is inside MODFLOW 6's budget, not a link |
| River cells outside the coupled channels at a fixed stage | an unlimited source or sink | not mapped, so not in the ledger |
| The one-day lag on losing reaches, after the limit (a loss set against today's flow, taken from tomorrow's, smaller) | Dowagiac study, WY2014-2025: 548 million m3, 9.7% of what was due, about 6% of the recharge MODFLOW 6 took | booked as a shortfall each day (due = applied + shortfall), while MODFLOW 6 kept the water |

Rules, each to be built and tested:

1. **One owner per process.** Each flux is computed by one model. The other models' copy of it is switched off or
   masked: set through BMI each day to the owner's value or to zero (swatplus-bmi's settable inputs, as the soil
   temperature in a study's soil hold). SWAT+'s aquifer return flow, revap and deep recharge are MODFLOW 6's once it is
   coupled; channel transmission loss is the river exchange's. Masking through BMI is preferred to editing inputs,
   because a later input (`calibration.cal`) can undo an edit.
2. **Recharge conserves the surface model's volume (built Nov 6, 2026).** A recharge map's area per object equals the
   object's area in the source model: the area check is on by default (`area_rtol`, 1e-6), and an example that maps
   more or less on purpose turns it off and says why. What the surface model made is booked beside what was sent;
   the difference (`recharge:by_the_map`) is water the map added or couldn't place.
3. **Water from outside is its own account (built Nov 6, 2026).** Each day, every MODFLOW 6 package's flow on entries
   no link carries (fixed or general heads, drains and rivers not coupled, recharge packages Basin Ledger doesn't
   set, wells not in the config) is booked as `groundwater:boundary:<package>`, positive into the aquifer. The
   release from storage (STRGSS + STRGSY) is `groundwater:storage_release`, and the model's closure against the
   day's gross flow (`groundwater:closure_share`) must be within 1e-6 every day.
4. **An exchange is limited by what the giver has (built Nov 6, 2026).** A losing reach can't take more than its
   channel carries that day. The day's river stage is lowered, smoothly, until the predicted loss at the day's
   starting heads fits the channel's flow. What still can't be supplied after the solve stays a shortfall, and should
   be small (see The MODFLOW 6 coupling).
   **A shortfall is owed, and the link is checked over the run (built Dec 8, 2026).** MODFLOW 6 already has the
   water of a loss SWAT+ couldn't supply, so the channel owes it (`exchange:<c>:owed`): it is carried into the
   channel's next due, and the channel's water for the next day's limit (or SFR's inflow) is that much less. The
   channel pays it from its flow, or gets that much less of a gain. Settling it within the day was weighed and set
   aside: SWAT+ supplies today's loss from tomorrow's flow, so a same-day settlement means running a day of one model
   twice (SWAT+'s next day from a saved state, or MODFLOW 6's day again once SWAT+ has said what it could supply), at
   about twice the cost of every day, and each model's state restored daily; the carry costs nothing and moves water
   by a day, as the lag already does. On the run's last day `Basin.check_link` holds the link over the whole run:
   MODFLOW 6's exchange with the coupled channels = what SWAT+ applied + what is in transit (to 1 m3 plus SWAT+'s
   rounding), and no debt piles up: what the channels still owe at the end beyond each one's largest day's loss no
   more than `[exchange] owed_tolerance` (default 1%) of the water the link exchanged. A channel that lost on its last
   day of flow and has been dry since owes that day's loss, which the next flow pays: the lag's own transit, however
   short the run (on the 15-day references it is up to 40% of the exchange). With the supply limit (or SFR) a
   channel's next loss is cut by what it owes, so its debt can't pass that (the synthetic two-way example, three
   years: never by more than 0.73 m3); without it, a reach that loses more than it carries piles one up (24.5 m3
   beyond, on 33 days). A run that fails raises `LinkNotClosed`, naming the channels that owe most beyond a day; the
   command line writes the outputs first. `summary.json` reports it as `exchange_link`. A daily shortfall is now booked again each day
   its debt is carried, so the sum of `exchange:<c>:shortfall` over a run is no longer the water lost: the owed at
   the end and the link's residual are.
5. **Seepage reaches the streams (built Nov 6, 2026).** Drains (seepage at land surface) are coupled to channels
   like the rivers' gains (`[exchange] drains`): their discharge joins the channel's exchange the next day and is
   booked as `exchange:<channel>:seepage`. Without it a drain is a boundary flow, water leaving the basin. Lakes at
   a fixed stage are coupled the same way, through their outlet channels (`[exchange] lakes`, Nov 13, 2026), and
   booked as `exchange:<channel>:lakes`.
6. **The start is consistent with the coupling (built Nov 6, 2026).** `Basin.spin_up` runs the first year again and
   again, SWAT+ from its own start and MODFLOW 6 from the heads the last cycle ended with, until the year's net
   release from storage is within a tolerance of its recharge; `Basin(..., heads=...)` starts the run there. The
   ledger's `groundwater:storage_release` shows any drift that remains.
7. **Each model is checked for the settings coupling needs, at start-up (built Nov 6, 2026).** Below; a run with a
   wrong setting stops before its first day. A start that can drift (soils starting empty, a warm-up whose soils
   haven't settled) is a warning, not a stop (Nov 7, 2026).
8. **The whole basin closes** (see Balances), from each model's own budget plus the ledger.

Settings the coupling needs, checked when a run starts:

- **SWAT+, two-way:** aquifers pass recharge through (no return flow, revap or deep recharge), and nothing in
  `calibration.cal` turns them back on (`flo_min`, `revap_min`, `rchg_dp`, `chk`); channel transmission loss (`k`
  in `hyd-sed-lte.cha`) is zero. SWAT+ 62.0.1 (`ch_rtmusk.f90`) takes that loss out of the channel, records it as
  `seep` and sends it nowhere, so in two-way mode it would leave the basin unbooked; Basin Ledger sets it to zero
  in the run's copy, as it does the aquifers (`no_transmission_loss`). Osu_1hru's channels had it on, so the
  synthetic two-way example lost water this way until Nov 6, 2026. Daily time step (`time.sim` step 0).
- **MODFLOW 6:** a one-day time step; a recharge package Basin Ledger sets has one entry per cell and no auxiliary
  multiplier (an entry's rate is its cell's rate); river and drain entries a map couples are one per cell; packages
  not coupled are reported as boundary flows.
- **Water users (Water Ledger's models):** to be listed with the first coupled user in a real example.

Warnings, not stops (built Nov 7, 2026). A run starts anyway, but its first years may drift:

- **SWAT+ soils that start empty.** `sw_frac` is 0 in `soil_plant.ini` for the HRUs that use it. Basin Ledger warns
  at start-up (`start_warnings`, a `StartWarning`). A restart doesn't warn, since its soils come from the saved
  state.
- **A warm-up whose soils haven't settled.** `scenarios.warm_up` writes `warm_up.json` beside the saved state. It
  holds the basin's soil water change over the warm-up's last year (all of it, if shorter) as a share of that
  time's precipitation, from SWAT+'s `basin_wb_day` (`balance.soil_water_trend`). Above 12% it warns [A]. In
  settled runs of a study basin, weather alone moves a year by up to 10.4%. Its one-year warm-up from empty soils
  moved 15%, and the synthetic example's 200 days moved 30%.

This is a coarse screen. It catches a warm-up still filling from empty, but not a slow drift of a few millimetres a
year. That shows only when the same years run again.

A study basin's model is the case behind both checks. Its 20-year base case wetted for decades: mean soil water rose from 210 to
470 mm, and flow at the gage rose with it. Stock SWAT+ 62.0.1 alone does the same, and swatplus-bmi with nothing set
matches it byte for byte, so the cause is the setup, not the tools. The project's soils start empty, and its
parameters were calibrated over the two years after a one-year warm-up, while the soils were still filling. With
those parameters the soils settle far above field capacity, and the gage's flow settles at about twice what was
observed. The fix is the study's: settle the soils before calibrating, then calibrate.

**Checked before a run (built Nov 11, 2026; `basinledger check basin.toml`, `Basin.check`).** A run stops at its
first problem, and some problems show only on the first day, once MODFLOW 6 has read its packages. `check` starts
the models as a run would, has MODFLOW 6 read its first day, builds every link and lists every problem it finds,
without solving a day: SWAT+'s settings, parameters for models not run, the recharge map and its areas, the wells',
head outputs' and rules' cells, the routes, users and rules, the exchange and its maps (SFR's checks included), the
rivers, groundwater into the soil and transport. A part with a problem is listed and left out, and what depends on it
isn't listed again (a user on a well whose cell is wrong); a problem that leaves a model unable to start ends the
check there. The start-up's warnings come back as notes. A study runs it after each change to a model or a map,
before a calibration's runs. The checks are the run's own code, so a check and a run can't disagree. Since Nov 13,
2026 `check` takes the run's start-up hooks (`prepare`, `parameters`, `wrap_surface`, `heads`; the builder's
arguments are in the config), so a study checks what it runs. Before, a study whose prepare hook rewrites SWAT+'s
`calibration.cal` was told that the project's stored file turned `flo_min` back on.

## SWAT+'s channels' own books (asked Dec 6, 2026, from the Rappahannock study; Andrew: "It is paramount"; released in 0.35.0)

**Why.** The pairs check what crosses between models; MODFLOW 6's closure checks its own budget every day. Nothing
checked SWAT+'s channels. In the Rappahannock study every pair closed while its channels took in about 2 million m3
in one August 2002 storm above Fredericksburg that no link had sent them, a quarter of the storm at the gauge
(`virginia-basin-study/rappahannock/calibration/gw_fit_review_2026-12-03.md`, "The channels make water on the first
storm day"). Traced the same day: it is rain on the channels. SWAT+ 62.0.1's `sd_channel_sediment3` adds rain on
each channel's surface (`chl x chw`) to its inflow after `sd_channel_control3` has set the inflow it reports
(`ch_in_d`, `flo_in`), so a day closed from the printed file shows the rain as water from nowhere. With the rain
counted, the days that "made" water close like the dry days (all 1,183 channels, Aug 28: -1,820,406 m3 without it,
1,920,827 m3 of rain, 47 mm on 4,088 ha of channel). The rain is still a question for the study: SWAT+'s HRUs cover
the channels' surface too, so rain on about 1% of the basin is counted twice, and the channel's copy reaches the
gauge whole. That is the model's choice, not the coupler's; the books make it visible
(`channels:water:rain`).

**What it checks.** Each SWAT+ channel, each day, from what swatplus-bmi reports of it (`channels.py`):

    inflow + rain = outflow + evaporation + transmission loss + groundwater loss + outflow taken + diversions
                    + irrigation + gain in storage (channel and floodplain)

| Term | swatplus-bmi (`channel_water__...`) | SWAT+ 62.0.1 |
|---|---|---|
| inflow | `volume_inflow_rate` | `ch_in_d`: upstream objects, land, aquifers, point sources, transfers, a groundwater gain |
| rain | `channel_sd:precip` (m3, the daily record) | `ch_wat_d%precip`, added in `sd_channel_sediment3` on a day with inflow |
| outflow | `volume_outflow_rate` | `ch_out_d`, after everything below |
| evaporation | `channel_sd:evap` (m3, the daily record) | `ch_wat_d%evap` (`ch_rtmusk`) |
| transmission loss | `transmission_loss_volume_flow_rate` (asked) | `ch_rtmusk`'s `trans_loss` (zero in two-way runs) |
| groundwater loss | `groundwater_volume_exchange_rate`, its negative | `exch_channel`: a set loss after routing |
| outflow taken | `outflow_taken_volume_rate` | `exch_channel`: a set share (`[kettles]`) |
| diversions | `diversion_volume_flow_rate` (asked) | `wallo_withdraw`: places of use, Basin Ledger's and the project's |
| irrigation | `irrigation_withdrawal_volume_flow_rate` | `irrigate` actions, from the channel's storage |
| storage | `volume` + `floodplain_volume` (asked) | `ch_stor` + `fp_stor` at the day's end |

Nothing is computed but the storage's gain (today's end less yesterday's, as sediment's books do) and the
groundwater loss: the reported exchange is the gain less what was taken, Basin Ledger sets a channel a gain or a
loss on a day, and the gain is in the inflow. Floodplain wetlands aren't in the storage: 62.0.1's routing moves no
water into or out of them. SWAT+ makes its daily `channel_sd` records only after `print.prt`'s `nyskip` years, so
with the books on the driver sets `nyskip` to 0 in the run's copy, as salt, transport and the recirculation's reads
do; it changes only what SWAT+ prints.

**Tolerance.** A channel's day closes if what it made (out + storage gain - in) is within 1e-3 m3 + 2,048 of float32's
unit roundoff (2^-24), 1.22e-4, of its gross (every term's size and both storages') [A]. SWAT+ keeps 4-byte reals and
routes a day in substeps (with Muskingum, `det / detmax + 1`, more on a short reach), updating storage and outflow in
each, so its rounding grows with a substep count Basin Ledger doesn't read; a bound of a few roundoffs can't hold. The
first default, 1e-5, stopped the Rappahannock on its second day (1997-10-03) on rounding: cha0169 made 0.26 m3,
1.47e-5 of its gross 17,681 (247 roundoffs), and cha0237 -1.98e-5 of 158 (332). 2,048 gives those six times room and
still stops a leak of 0.01% of a channel's day; the channels' doubled rain was 4% of a main stem's storm day (about
670,000 roundoffs). A message gives each channel's share in roundoffs and the tolerance in roundoffs, so rounding and
a leak read differently. Checked on the Rappahannock, WY1998-2003 (1,183 channels, 2,191 days, `channel_surface =
"land"`, Muskingum with the routing fix): the worst channel-day was +2.83e-5 / -2.87e-5 of its gross, about 480
roundoffs, a quarter of the tolerance; 1e-5 would have flagged a channel on 1,535 of the 2,191 days (never more than
three a day). The network's day closed to 3.9e-7 of its gross at worst. The full run, WY1998-2025 (28 years), has the
same worst: 2.88e-5 of cha0237's gross 2,050 m3 on 2014-03-25 (0 m3 made, about 480 roundoffs), with no rain or
evaporation on the channels.

**On by default.** `[checks] channel_water = "stop"`: the day a channel doesn't close stops the run after booking the
day, with a `ChannelWaterError` (an `AssertionError`, as the ledger's) naming the date, the run's day, how many
channels are off and what they made, and the five largest with every term. `"warn"` books it and goes on with a
`ChannelWaterWarning`; `"off"` must be said, and says at start-up that nothing inside SWAT+'s routing is caught. A
swatplus-bmi that doesn't report the whole day is a start-up warning (a `ChannelWaterWarning`, not a
`StartWarning`) naming what it lacks (`docs/requests.md`,
swatplus-bmi request 10), and the run goes on without the books until it does. A NaN in a channel's day is refused.

**Booked.** The network's day in the ledger (`channels:water:<term>` summed over the channels, `storage`,
`storage_gain`, `made`, `made_gross`, `closure_share` (made over the gross), `channels_off`, `worst_made`,
`worst_share`); each channel's own day isn't (a study basin has over 1,000 channels). Each channel's run totals,
its worst day and its days off go to `outputs/channel_water.csv`, and the run's to `summary.json`
(`channel_water`). Restarts carry the totals; the storage the first day starts from is what SWAT+ holds then.

**Tests** (`tests/test_channels.py`): a stand-in reports a three-channel chain routed with every term in 4-byte
reals; it closes every day, floodplain included. Rain left out of the reported inflow (the Rappahannock case), water
made or lost in a reach, an unreported diversion and a NaN are each caught, naming the channel, day and amount; warn
mode books and goes on; 4-byte rounding passes and a 1e-4 gap doesn't; a missing variable is named; a restart's totals
match the unbroken run's; `[checks]` is on by default and checked.

## Water quality across links (Andrew, Nov 6, 2026; written before the build)

The coupling's real benefit is that chemistry follows the water through every link, as volume does now. A campus's
intake is the aquifer's own water at its well, and its return goes into the stream's own water quality, not into
an analysis after the run. Andrew: "we do need to do the work to get the real benefit of the coupling."

**Constituents, to start:**
- chloride: conservative, and road salt is Michigan's main source;
- dissolved solids: the sum of SWAT+'s eight salt ions, conservative as a total;
- phosphorus: sorbs in the aquifer, by a linear isotherm [A];
- nitrate: later, since SWAT+ carries it by default.

**Each link, with its mass in the ledger as sent and received:**

| Link | From | To | Needs |
|---|---|---|---|
| recharge's mass | SWAT+'s leached mass per aquifer (salt module `perc_*`; soluble P leached) | MODFLOW 6 GWT: the recharge package's concentration (SSM) | swatplus-bmi: recharge mass fluxes readable |
| the aquifer to the streams | GWT: discharge times the cell's concentration (river and drain cells) | SWAT+'s channel, with the gain | swatplus-bmi: a gain's mass settable |
| the streams to the aquifer | SWAT+'s channel concentration | GWT: the river package's concentration | swatplus-bmi: channel concentrations readable |
| a well | GWT: removed at the cell's concentration | the user's intake concentration, set each day | built in Basin Ledger |
| a return | the user's returned mass | SWAT+'s point source loads (salt recall loads; soluble P) | swatplus-bmi: point-source loads settable (listed already) |

**MODFLOW 6:**
- a groundwater transport model (GWT) on the flow model's grid, linked by a GWF-GWT exchange;
- packages: advection; dispersion [A]; mobile storage with porosity [A] and, for phosphorus, sorption [A]; sources
  and sinks (SSM) reading each boundary's concentration from an auxiliary variable Basin Ledger sets each day;
- Basin Ledger reads the concentration (GWT's X) at the wells and the river and drain cells.

**Starting concentrations:** a steady-state transport solution under the run's mean recharge concentrations. It is
checked against public well samples (Water Quality Portal) and the streams' late-summer chemistry, which is mostly
groundwater. Transport settles over decades, not the year a flow warm-up takes, so the steady state is the start.

**Stages, each with its tests before the next:**
1. GWT in Basin Ledger with stated recharge concentrations [A]: the mass ledger; the well's intake from GWT; tests
   that mass closes every day, that a steady state with uniform recharge concentration gives that concentration
   everywhere, and a one-dimensional transport case against Ogata and Banks (1961).
2. The streams' side through swatplus-bmi (recharge mass readable, a gain's mass and point-source loads settable,
   channel concentrations readable): requested of the swatplus-bmi session once stage 1 shows which variables are
   needed. Until then the return's concentration change is worked out after the run (`analysis.concentration_change`).

**Stage 1, built (Nov 6, 2026).** `coupling/transport.py`, `[transport.<species>]` in an example's config, and
`examples/synthetic/transport.toml`.
- **Building:** `add_transport(sim, gwf, species, porosity, dispersivity, sorption, strt, sources)` in an example's
  builder adds `gwt_<species>` with its own IMS, the GWF6-GWT6 exchange and MST, ADV (TVD by default), DSP
  (transverse dispersivities a tenth and a hundredth of the longitudinal [A]), IC, SSM and OC. Each source package
  is given its auxiliary variable if it lacks it.
- **Each day:** after MODFLOW 6 prepares the day, the recharge's concentration and that of the coupled rivers'
  losses are set, both stated [A]. They are set on the transport model's copy of the flow package's auxiliary values
  (`GWT_<NAME>/FMI-FT<n>/AUXVAR`): set on the flow package itself after prepare they do nothing, and before it they
  act a day late. The solve with the supply limit's callback now solves the transport solutions after the flow's
  (it had solved only the flow's).
- **Intake:** after the solve, the concentration at each configured well becomes the next day's
  `water_user_intake_water_<species>__mass_concentration` of each user withdrawing from it. The users run before
  MODFLOW 6 each day, so the intake lags the aquifer by a day, as the exchange does; the mass that lag moves is the
  difference between `transport:<sp>:well:<w>:withdrawn` and the users' `intake:<sp>:kg` (0.03% over two years on
  the synthetic run). A user on a well through a utility chain isn't given the intake yet.
- **Ledger (kg):** recharge as sent (stated concentration × the volume sent) and received (the transport model's
  intake of it); each well's mass withdrawn and its concentration; each coupled channel's mass to the stream (gains
  and drains) and from it (losses, as sent and received); boundaries not coupled, by package, and GWT's own (CNC,
  SRC); release from mobile and sorbed storage (MST's rates); and `transport:<sp>:closure_share`, held to 1e-6 of
  the day's gross mass flow every day (it closes to about 1e-12). Inflow carries the auxiliary value, outflow the
  cell's concentration at the end of the day, as MODFLOW 6's implicit step has it.
- **Refused at start-up:** a transport model with no `[transport]` section, a recharge or coupled river package
  that isn't an AUX source in SSM, a coupled exchange with no stated stream concentration, a constant intake the
  aquifer would replace, SSM's AUXMIXED and file sources (but for Basin Ledger's zero-concentration files for EVT,
  below), and decay (not yet in the ledger; built in stage 2).
- **Restarts** save and restore each species' concentrations with the heads, bit for bit.
- **Not yet:** the steady-state start (the tests start from a stated concentration), concentrations at the river and
  drain cells reported per channel for stage 2, and the stage 2 links below (all built in stage 2, Nov 22).

**What stage 2 needs of swatplus-bmi** (SWAT+ 62.0.1's own variables; names to be settled there):
- recharge mass per aquifer, readable: each salt ion's `obcs(icmd)%hin(1)%salt(m)` (kg a day, kept as
  `asaltb_d(iaq)%salt(m)%rchrg`; chloride is the sixth of the eight ions), soluble P `ob(icmd)%hin%solp`, nitrate
  `ob(icmd)%hin%no3`;
- a gain's mass, settable with the gain's water: the channel's `obcs(icmd)%trans%salt(m)`, which
  `sd_channel_control3` adds to the inflow's constituents as it adds `ob(icmd)%trans` to its water, and
  `ob(icmd)%trans%solp`;
- a loss's mass taken with the loss: `exch_channel` takes the water but not the salts (`hcs2%salt`), and the mass
  taken should be readable;
- channel concentrations, readable: `ch_water(ich)%salt(m) / ch_stor(ich)%flo` (or `chsalt_d(ich)%salt(m)%conc`, mg/L
  at the end of the day) and `ch_stor(ich)%solp / ch_stor(ich)%flo`;
- point-source loads, settable: the recall's `rec_salt(irec)%hd_salt(day, yr)%salt(m)` (copied to
  `obcs(icmd)%hd(1)%salt(m)` by `recall_salt`) and `recall(irec)%hd(day, yr)%solp`;
- the aquifer's salt passed through as its water is: with return flow off, `asaltb_d(iaq)%salt(m)%saltgw` stays zero
  but `cs_aqu(iaq)%salt(m)` keeps the recharge's mass, a store the ledger would have to hold. SWAT+'s aquifer P
  outflow is the recharge volume times a fixed concentration (`aqu_d%minp = hin%flo * aqu_dat%minp`), not mass
  carried from recharge.
3. In each study, SWAT+'s salt module set up (rain chemistry, fertilizer, road salt), and starting concentrations
   from public samples.

**Stage 2 in swatplus-bmi, and what SWAT+ can't carry (Nov 6, 2026).** The SWAT+ BMI session built swatplus-bmi
0.5.0 on its branch `chem-050`, not yet merged or released. For each species (the eight salt ions, nitrate and
soluble P) it has:
- `channel_water_<sp>__mass_concentration`, the day's outflow, kg m-3;
- `channel_water_<sp>__groundwater_exchange_mass_flow_rate`, kg s-1, set after the day's gain and read back as the mass
  in or out. A loss now takes the outflow's nitrate, P and salt at its concentration, counted as seepage;
- `soil_water_sat-zone_top_<sp>__recharge_mass_flow_rate`, kg s-1;
- `point-source_water_<sp>__mass_flow_rate`, kg s-1, daily recalls.

But stock SWAT+ 62.0.1's salt module can't run in a project with aquifers or point sources: it stops at start-up or
on day 1 (soil arrays left unallocated without a pesticide, a double allocation for aquifers, `salt_recall.rec`
never read). So the salt ions, chloride and dissolved solids, can't come from SWAT+ in a coupled project. Basin
Ledger carries them in the streams itself, as it carries stream temperature:
- the surface's load, from a stated or measured concentration on runoff, including road salt [A];
- the aquifer's discharge at GWT's concentration;
- users' returns;
- mixed and routed reach by reach, the mass closed in the ledger.

Nitrate and soluble P can go through SWAT+ once 0.5.0 is released. Two more findings from that session:
- SWAT+'s aquifer P outflow is the day's recharge volume times `minp`, not the return flow, and recharge P isn't
  kept (its design.md, item 11).
- In 0.4.0, a groundwater gain in a project with any constituent on (a pesticide included) hangs SWAT+, because the
  transfer's constituent arrays are never allocated; fixed in 0.5.0.

**Stage 2, built (Nov 22, 2026): nitrate and soluble P through every link.** `coupling/surface_mass.py`, on
swatplus-bmi 0.13.1 as released (no new variable was needed), `[transport.<species>] surface/recharge/stream`, and
`examples/synthetic/nitrate.toml` (both species, HRU recharge, rivers that gain and lose, drains, the soil link, a
well). Phosphorus and nitrate take the same wiring; P sorbs (linear, Kd [A], by zone if given), nitrate decays (first
order [A]).
- **Recharge, HRU by HRU.** Each HRU's mass leached below its profile on the day just done, read through
  swatplus-bmi's generated reads of SWAT+'s own daily records: nitrate `hru_pw:percn` (`percn(j)`, the bottom
  layer's percolate in nut_nlch.f90, which hru_hyds.f90 also puts in the HRU's recharge hydrograph, `hd(2)%no3`) and
  soluble P `hru_ls:lchlabp` (`hls_d%lchlabp`, nut_solp.f90). Both kg ha-1. The mass goes over the cells by the same
  conserving map as the water, so a cell's recharge concentration is the mix of the mass and water its HRUs send it.
  Ledger: `recharge:made` (SWAT+'s leached mass) = `recharge:sent` (on cells with water) + `recharge:no_water` (a
  recharge package can't carry mass without water; zero on the synthetic run), sent = received; nitrate's made is
  held to SWAT+'s own aquifer recharge mass (`soil_water_sat-zone_top_nitrate-as-nitrogen__recharge_mass_flow_rate`) every day, as the water is.
  With `[recharge] source = "aquifer"` nitrate's mass is per aquifer, every cell under it at one concentration, and a
  warning says so (`AquiferRechargeMass`). Soluble P has no aquifer path: SWAT+ 62.0.1 leaves leached P out of the
  recharge hydrograph (it leaves the model in SWAT+ alone), so it needs HRU recharge and is refused otherwise.
- **The reads are NaN in print.prt's skipped years** (swatplus-bmi's `out_made`: SWAT+ makes its daily records only
  after `nyskip`). A run with a species SWAT+ carries sets nyskip to 0 in the run's copy
  (`swatplus.records_every_year`): only what SWAT+ prints and sums changes, not what it simulates.
- **The aquifer to the streams.** A coupled channel's rivers' gains and drains discharge at their cells' concentrations
  (GWT's outflow). Where the channel's net water for tomorrow is a gain, the gain's mass set in SWAT+ tomorrow
  (`channel_water_<sp>__groundwater_exchange_mass_flow_rate`, with the water) is that discharge less what the channel's
  losing entries took the same day at SWAT+'s outflow concentration for the day just run, not below zero: SWAT+ gets
  the net, as it gets the net water.
- **The streams to the aquifer.** swatplus-bmi takes a loss's mass itself, at the day's outflow concentration
  (`exch_channel`: `rto * ht2%no3`), and refuses a mass set with a loss. The loss's water is solved in MODFLOW 6 the
  day before SWAT+ applies it, so a concentration set on the river's auxiliary that day can't be what SWAT+ later
  takes, and the link wouldn't close. So the loss's water enters at no concentration, and the next day, once SWAT+
  has applied the exchange, what it reports it received (negative where its loss took mass) is set against what the
  aquifer sent the channel the day before; the difference goes into the aquifer through a mass source on the
  channel's cells (GWT SRC, `src_<package>`, added by `add_transport(..., stream_mass=[...])` on the rivers' and
  drains' cells, entry for entry), on the entries that lost water, by the volume each lost (on those that
  discharged, by their mass, if none lost). Ledger per channel: `stream:<c>:due` (what the aquifer sent yesterday)
  = `in_swat` (what SWAT+ reports it kept) + `returned` (back into the aquifer), and returned = `returned_received`
  (GWT's mass source), every day, exactly. The loss's mass reaches its cells a day after its water [A], the
  exchange's own lag; a loss that takes the whole of a day's outflow takes all its mass. The channel's outflow
  concentration is booked (`stream:<c>:concentration`).
- **Lakes at a fixed stage** (`[exchange] lakes`): with the stream side a lake is its outlet channel's, as its water
  is: its gains carry the cells' concentrations into the channel, its losses the channel's mass back, through the
  lake package's own mass sources. Still refused with a stated stream concentration (stage 1's refusal).
- **Into the soil.** The soil link's water leaves each cell at the cell's concentration (GWT's outflow), is split among
  the HRUs' layers as the water is (`GroundwaterToSoil.mass_split`, the same rows and depths), and is set in SWAT+
  the next day with the water (`soil_layer_water_<sp>__groundwater_inflow_mass_flow_rate`). Ledger: `gw_soil:sent` (GWT)
  = `split`, and `due` = `received` (SWAT+'s read-back).
- **SWAT+'s aquifers.** In two-way mode they pass recharge through. Their nitrate leaves only with return flow and
  seepage (`conc_no3 * flo`), both off, so the recharge nitrate stays in their store as the water does. Their soluble
  P didn't: SWAT+ 62.0.1 sends the channels `aqu_d%minp = hin%flo * aqu_dat%minp / 1000` (`hd(1)%solp`,
  aqu_1d_control.f90) whether or not water flows, so with `sol_p` above zero (aquifer.aqu) P reached the channels with
  no water, in every two-way run so far, transport or not. `aquifer_pass_through` now sets `sol_p` to 0, and a
  project or `calibration.cal` (`minp_init`) that sets it is refused. The ledger holds both outflows at zero every day
  with the stream side on (`swatplus:aquifer_no3_outflow`, `swatplus:aquifer_solp_outflow`, from `aquifer:no3_lat`
  and `aquifer:minp`). Groundwater P therefore comes only from MODFLOW 6's GWT, and no SWAT+ aquifer P path runs beside
  it.
- **Decay** (`add_transport(..., decay=, decay_sorbed=)`, MST first order, d-1 [A]): booked as `transport:<sp>:decay`
  (MODFLOW 6's RATEDCY and RATEDCYS), and the closure includes it. Zero-order decay is refused. Tested: the decay
  booked is the rate times the day's end dissolved and sorbed mass, and the day closes.
- **Sorption** (linear, MST): the sorbed store's release is booked on its own (`sorbed_release`, RATESRB) inside the
  storage release. Tested on steady flow: the change in what the cells hold dissolved (porosity x volume x C) and
  sorbed (bulk density x Kd x volume x C) is the storage release, and the sorbed part the sorbed release, every day.
  With transient flow MODFLOW 6 moves the mobile store's volume with the flow model's storage, so there the closure is
  what's checked.
- **The steady-state start** (`Basin.transport_steady_state(cfg, days, heads)`): a coupled run, its flows between
  cells and its inflows' water and mass per cell averaged over it (`Transport.track`), and each cell's concentration
  at steady state under them: c = mass in / (water in + decay coefficient), the decay coefficient the rate times the
  cell's dissolved and sorbed capacity. Advection, mixing and decay, no dispersion [A], solved by sweeps from the
  highest head down. With SWAT+'s mass the start is under the run's own flow-weighted mean recharge concentration.
  Tested: uniform recharge gives its concentration everywhere, and with decay it is the transport model's own answer
  after 22 turnovers (upstream advection, no dispersion), to 1e-6. Start a run from it with `Basin(...,
  concentrations=...)`. Checking it against public well samples is the study's.
- **The transport solve's residual criterion** is 1e-8 kg d-1 (1e-10 in stage 1): at 1e-10 round-off held the
  residual above it for good on Plaster Creek's 13,215 cells (day 47) and on the synthetic grid with sorption.
- **What it costs** (Nov 22, on a machine running a 10-core calibration beside it, load 15-20 on 14 cores, so read
  these as upper bounds). The synthetic run (100 cells, one HRU, one channel; 730 days, best of two): 4.9 ms a day
  without transport, 9.1 with nitrate, 9.0 with soluble P, 12.6 with both; there the added time is Basin Ledger's
  bookkeeping and the BMI reads (about 2 ms per species a day: the budget's 60-odd reads of MODFLOW 6's memory, the
  day's concentrations and mass sources, SWAT+'s reads and sets), not the solve. Plaster Creek's screening
  groundwater model (13,215 active cells in 3 layers, NextGen replayed, stage 1's stated concentrations; 365 days):
  50 ms a day without transport, 272 with nitrate (decay), 251 with soluble P (sorption), 449 with both: about 200
  ms per species a day, all but 1.3 ms of it in MODFLOW 6's transport solve (TVD advection, the solver's settings in
  `add_transport`). Sorption costs no more than decay. On a large basin each species is a second groundwater solve
  a day; the solver's settings (`ims`) and the advection scheme are the levers.
- **Land sources of nitrate and phosphorus** (asked by the Virginia study, built Dec 2, 2026; released in 0.28.0). Salt has land
  sources; the nutrients had none, and SWAT+ in the study's project has no septic systems, so rural septic nitrogen
  and phosphorus had no path. `[transport.<species>] sources` takes salt's form (`name`, `rate` in kg per m2 of the
  HRU a year as a number, by HRU, by land use with `by = "landuse"`, or by calendar year; `timing` uniform or 12
  monthly weights; `group`; `outside_routes`), with `multipliers = {group = factor}` and calibration parameters of
  model `transport`, target `<species>:<group>`. Needs `recharge = "swatplus"` and HRU recharge. Each HRU's mass is
  held below the root zone until the HRU recharges; on a day it sends water to the aquifer all it holds goes into
  its recharge mass beside SWAT+'s leached mass, mapped to the cells with the water [A]. Nothing is lost on dry days
  and nothing reaches the aquifer without water. It doesn't pass through SWAT+'s soil, so no plant uptake or soil
  denitrification acts on it: a rate is what reaches the water table (CAST's septic load delivered, say). Ledger:
  `transport:<sp>:land:source:<name>`, `land:sources` = `land:to_recharge` + `land:held_change`, `land:held`, and
  `recharge:due` = `recharge:made` (SWAT+'s) + `land:to_recharge` = `recharge:sent` + `recharge:no_water`, every day;
  nitrate's made is still held to SWAT+'s own aquifer recharge mass. A source in group `septic` beside septic water on
  ground: routes needs `outside_routes = true`, as salt's does. Restarts carry the held store. Tests
  (`tests/test_land_sources.py`): the held store closes and releases only with recharge; the config's refusals; on
  the synthetic nitrate example a uniform source enters whole, every pair holds, the aquifer receives it, a
  calibration multiplier scales it, and a restart is the unbroken run.
- **Not in stage 2:** a user's return loads to SWAT+'s point sources (built in 0.17.0 with the water systems'
  outfalls: Mass through the human-system routes); nitrate or P in irrigation pumped from wells (its mass leaves the aquifer with the
  well and isn't put on the HRU: swatplus-bmi has no way to set it); SFR, several groundwater models and
  multi-aquifer wells with transport (refused, as in stage 1); SWAT+'s reservoirs coupled to MODFLOW 6's lakes
  (`[[lakes]]`: LAK's exchange with the aquifer is booked as a boundary, its mass not carried to the reservoir); the salt ions (SWAT+'s salt module can't run with aquifers, above).

### Evapotranspiration leaves solutes in the aquifer (asked by the Virginia study, built Dec 2, 2026; released in 0.28.0)

MODFLOW 6's GWT takes water out through any boundary at the cell's concentration unless SSM says otherwise, so ET from
groundwater (EVT) removed solutes: in the Rappahannock's 90-day salt smoke run the riparian strips' EVT took 154 t of
chloride, 32% of what recharge brought, and 1,044 t of weathering's ions. ET removes water, not salt; the chloride
mass balance's evapoconcentration rests on it.

- **By default every EVT package of the flow model** (a builder's, an existing model's, Basin Ledger's own) leaves
  every transport species behind. At start-up, in the run's copy, each transport model's SSM gets a zero
  concentration for each EVT package with MODFLOW 6's MIXED condition: an SPC file of zeros
  (`<gwt model>.<package>.et.spc`, an array file for `READASARRAYS`) and `<package> SPC6 FILEIN <file> MIXED` in its
  FILEINPUT block (`existing.add_et_leaves_mass`). Outflow then leaves at the lesser of the cell's concentration and
  zero: the water goes, the mass stays and concentrates. An SPC file rather than AUXMIXED on an auxiliary of EVT's,
  because it leaves the flow model's files as they are: a builder's hand-written EVT needn't be rewritten, and a
  replay record's identity is the same with it or without (records made before it replay with it).
- **A species can opt out**: `[transport.<species>] et_takes_mass = true` keeps MODFLOW 6's rule, EVT taking the
  cell's concentration (nitrate taken up by riparian trees is a fair reading [A]).
- **An EVT package SSM already lists** (a builder's own AUX or mixed source) is left as it is, with a note.
- **The budget.** `Transport` reads the SPC files back (they must be Basin Ledger's and all zeros, checked on the first
  day) and books each EVT entry's outflow at min(cell, 0) kg m-3, so `transport:<sp>:boundary:<evt>` is zero and the
  closure holds as before. AUXMIXED and other SPC files stay refused.
- **The steady-state start** (`Transport.steady_state`) counts ET's water as leaving with no mass: c = mass in /
  (water in - ET's water + decay coefficient). A cell whose ET takes all its inflow has no steady state and keeps its
  concentration. Tested against the transport model's own long run, as the decay case is.
- **Tests** (`tests/test_et_mass.py`): the files for list and array EVT; on the synthetic salt example with EVT on every
  cell over 180 days, EVT takes water and no mass, every transport and salt account closes, the aquifer holds more by
  about what the opt-out's EVT took (the rest leaves with the river's gains at the higher concentration), and a float64
  record replays bit for bit.

## Stream temperature: a reach heat balance (built Nov 6, 2026)

SWAT+ 62.0.1's `ch_temp.f90` can't give a stream temperature that responds to groundwater: no aquifer routine fills
the groundwater term it reads (`hdsep%flo_gwsw`), so aquifer return flow and a gain set through swatplus-bmi both mix
in at the transfer hydrograph's temperature, and it mixes HRU water yields in mm with flows in m3/s. Andrew's choice
(Nov 6): a small Basin Ledger component, `temperature.py`, run after a coupled run.

- **Each reach, each day, upstream first:** the water entering is mixed by volume, each source at its temperature
  [A]: upstream reaches at theirs; lakes at `5 + 0.75 x` air temperature (SWAT+'s value for an inflow that isn't a
  channel); runoff, lateral flow and snowmelt at `ch_temp`'s lagged air temperatures; groundwater from MODFLOW 6
  (the ledger's applied exchange, where positive) at a stated temperature, by default the station's mean annual air
  temperature over the run.
- **Heat exchange with the air** over the reach's travel time, by `ch_temp`'s equilibrium-temperature method
  (Edinger and others 1974) and coefficients [A], with a Manning velocity at the day's inflow [A] (Andrew, Dec 12,
  2026). `ch_temp` takes it at the Fuller and Peck peak rate, a sediment step's number that passes the water through
  too soon and damps the reach's change, most on small streams; `Coefficients.travel_flow = "peak"` keeps that.
- **Energy closes:** `reach_heat_balance` returns the heat the sources bring, the heat exchanged (surface flux x
  the parcel's surface x travel time) and the heat leaving, plus what the 0.001 C floor adds (ice isn't modelled);
  `tests/test_temperature.py` holds them equal.
- **Dew point:** `tave - (100 - RH%) / 5` (Lawrence 2005). SWAT+'s `tave - (1 - rhum) / 5` takes RH as a fraction;
  `ch_temp`'s coefficients were set with it, which is one reason the coefficients need checking against measured
  temperature in each example.
- An example asks for it with `[outputs] temperature = true`. Since Dec 3, 2026 it runs **during the run** (below);
  SWAT+ still prints `lsunit_wb` and `channel_sd` daily in the run's copy, so `stream_temperature(run)` can check it
  after the run.
- **The routing is read from the connection files by id** (`chandeg.con`, `reservoir.con`, `recall.con`, `rout_unit.*`,
  `hru.con`, through `salt.routing`), so channel and routing unit names of any width work. Each landscape unit's
  surface and lateral water reaches the channels its HRUs route to, weighted by their share of its area [A]. Until Dec
  2, 2026 (fixed in 0.28.0) the names were built (`cha{id:03d}`, `"rtu" + name[3:]`), which fit only 3-digit projects.

### Stream temperature during the run (round T1, Andrew, Dec 3, 2026; released in 0.30.0)

The power design (round T1) needs a reach's temperature each day, to derate a thermal plant the next day, and rules
need it to cut a user or run it dry above a temperature standard. Air temperature can't stand in: it can't tell a
cold, groundwater-fed reach from a warm, slow one. So the heat balance moved into the day.

- **One day, two callers.** `reach_day` is every reach's heat balance for one day, upstream first.
  `stream_temperature(run)` calls it after the run from SWAT+'s printed files and `ledger.csv`; `Stepper` calls it
  during the run from the models' values in memory. The physics and its assumptions are the ones above, unchanged.
- **When.** After SWAT+ and MODFLOW 6 (and the utilities' and land's end of day), before the outputs (the day's
  order, components-and-links.md). Day *d*'s temperature is what rules read before day *d* + 1: the same one-day lag
  as flow and heads.
- **What it reads.**
  - The land's water: each HRU's surface runoff, lateral flow and snowmelt (swatplus-bmi 0.20.0's
    `land_surface_water__runoff_volume_flux`, `soil_water__lateral_flow_volume_flux`, `snowpack__melt_volume_flux`) and its precipitation
    and snowfall (the generated reads `hru_wb:precip`, `hru_wb:snofall`), summed to the routing units by each HRU's
    share of the unit's area (`ls_unit.ele`'s `sub_frac`) over the unit's area (`ls_unit.def`). That is how SWAT+
    builds `lsunit_wb` (`lsu_output.f90`).
  - The channels' inflow and outflow (`channel_entrance_water_x-section__volume_flow_rate`, `__volume_outflow_rate`).
  - The day's weather from the gages' records through swatplus-bmi, so a run with `[weather]` series is heated with
    the weather SWAT+ ran on. The after-run module reads the gage files, which hold a `[weather]` series' first days
    only, so it heats such a run with the project's own weather after them; groundwater's default temperature still
    comes from the files [A].
  - From the day's ledger: groundwater into each channel (`exchange:<c>:applied`), yesterday's drain seepage
    (`exchange:<c>:seepage`) and users' returns through point sources with their heat.
- **At start-up**, from the project's files, as before: the routing, the routing units' HRUs and shares, each
  station's gage files. From the gage files it takes the days before the run, so `ch_temp`'s 2-, 5- and 10-day air
  temperature lags have their days on the first days of a run, and groundwater's default temperature, the station's
  mean over its files' days [A]. After that it keeps the lags' days itself. A restart carries them, yesterday's
  seepage and the temperatures so far.
- **Heat closes in the ledger.** Each day the reaches' heat terms, summed, are booked as `temperature:reaches:in_J`,
  `:exchanged_J`, `:floor_J` and `:out_J` (J relative to 0 C) and paired: in + exchanged + floor = out. The stepper
  also refuses a day on which any one reach's terms don't close.
- **Outputs.** `temperature.csv` (every channel, each day, C) and `temperature:<c>` in `series.csv` for the output
  channels; `temperature_defaulted.csv`, the reach-days where returned water at the ground's
  temperature is more than half the reach's water (Returned water with no stated temperature, below).
- **Rules.** `State.temperatures` holds yesterday's outflow temperature of each channel; `state.temperature(c, rule)`
  reads it. Built in: `temperature_dry_mode` (user, channel, above, C) and `temperature_curtailment` (user, channel,
  above, limit). A temperature rule in a run without `[outputs] temperature = true` is refused at start-up.
- **Parity** (`tests/test_temperature_in_run.py`, 730 days of the synthetic two-way run and of the surface run with
  users' returns). The two differ only where SWAT+'s printed files round what it holds: `lsunit_wb` prints mm to 3
  decimals and `channel_sd` 4 significant digits. Two-way: under 0.001 C on 707 of 730 days, mean 0.0005 C, at most
  0.18 C on 2010-02-24, a nearly dry day (the channel takes 5.6e-7 m3/s; the unit's 0.00048 mm of runoff prints as 0.000, and
  its 0.048 m3 at 3.4 C is most of the reach's water). Surface: at most 0.00045 C (0.00035 C before returned water with
  no stated temperature took the ground's, Dec 4). The test holds, with no tolerance on the temperature itself: every
  input that isn't printed identical, the printed ones within half a unit of the last digit printed, and the stepper's
  inputs with the printed values put in their place giving the after-run temperatures to 1e-5 C (measured 1.4e-6 C, from
  the gage files' decimals against SWAT+'s 4-byte records). The values in memory are the more precise ones. Refactoring
  `stream_temperature` onto `reach_day` left its result on the two-way run bit for bit what it was.
- **Where SWAT+ and `lsunit_wb` differ.** SWAT+ 62.0.1's `lsu_output.f90` takes the element number as the HRU's
  number (`hwb_d(ihru)` with `ihru = lsu_out(ilsu)%num(ielem)`), not the element's `obj_typ_no`. The stepper (and
  `stream_temperature`) take the HRU each element names. They agree wherever element *i* is HRU *i*, as SWAT+'s editor
  writes `ls_unit.ele`; a hand-built project that numbers them otherwise gets a different `lsunit_wb` from SWAT+.
- **Returned water with no stated temperature** (found Dec 3, 2026; fixed Dec 4, Andrew: "Fix the nan bug first").
  - *Cause.* Heat was booked by point source (`route:<p>:heat_m3C`), and only for a return with a stated temperature
    (a user's `return_temperature`, a site's `temperature`); a utility plant's outfall, a user without one and a site
    without one book none. Reading a day's returns, a point source with no heat booked read NaN, and the channel's
    summed heat with it. `reach_day` then put the whole return, the stated part too, at the runoff's temperature [A]:
    the reach's temperature stayed finite, but the stated heat was dropped. On the surface example that was every day
    the city's plant discharged beside the mill: the mill's heat went missing. A second case gave no NaN at all: a
    point source carrying both stated and unstated water (two users, or a user and a site, on one route) had heat for
    part of its volume over all of it, so the unstated water counted at 0 C. One return with no temperature, or a
    site's outfall with none, alone in its channel, mixed at the runoff's temperature [A] (finite, not NaN).
    Groundwater always had a temperature (stated, or the station's mean air temperature), except at a station whose
    gage files hold no days, where its mean was NaN and the reach's would have been too.
  - *Now.* Each heat booking also books the water it is for (`route:<p>:heat_m3`), so a point source's stated and
    unstated water are told apart (`point_returns`; a ledger without `heat_m3`, from before, takes the heat as for all
    of it). Stated water carries its heat. Water with none stated takes the ground's temperature, the one groundwater
    takes (`Coefficients.gw_temperature`, or the station's mean air temperature) [A] (Andrew, Dec 4, 2026). Each point
    source with such water is named once in a warning (`UnstatedReturnTemperature`, carried in the saved state).
  - *Why the ground's.* A first try gave it the reach's temperature, the mix of the reach's other water, so it added
    no heat. That fails where it matters: below a wastewater plant the effluent is most of the reach's water, and the
    reach's temperature is the effluent's. On the surface example on 2010-03-14 cha01 took 181 m3 of the city's
    wastewater and 0.06 m3 of runoff; the rule gave the wastewater the runoff's 3.3 C during the run, and after it,
    where the printed runoff rounds to 0, yesterday's 5.1 C (0.10 C apart; 72 of 730 days over 0.001 C). Water that
    has run through buried mains, sewers and a plant sits near the ground's temperature; treated wastewater in a
    northern winter is near 8 to 12 C, not a near-freezing stream's. The ground's is stable and needs no other water.
    It misses effluent's seasonal swing (warmer in summer); a long-lagged air temperature floored at the ground's
    would follow it, with more [A]. Stating the plant's or user's temperature is the fix where it matters.
  - *Overrides* (Andrew, Dec 4: "option 2 with overrides and the report"). Any return can state its own temperature,
    C, one value or 12 monthly: a user `return_temperature` (for a component that reports none; beside one that does,
    refused at start-up), a site `temperature` (its SWMM outfalls' water and its flooding), a utility `temperature`
    (its plant's outflow). Each books its heat with the water it is for. A user's or a utility's is refused where its
    water reaches no stream (a return or outfall that isn't a SWAT+ point source: a sewer's water leaves at its
    plant's temperature). A wastewater plant should state its effluent's temperature: monthly operating records
    usually hold it.
  - *The report.* Each run with stream temperature writes `temperature_defaulted.csv`: the reach-days where returned
    water at the ground's temperature is more than half the reach's water, with the share; `summary.json`'s
    `temperature_defaulted` counts them and names the reaches and the point sources with unstated water. These are
    where the default decides the answer. The surface example's city states none: cha01 is listed on 599 of 730 days
    (2010-03-14 at 0.9997).
  - *A possible later change, option 3 (not built; Andrew, Dec 4: "Make a note though incase we have to move to 3 once
    we see how this all works for real").* For a wastewater plant's outflow with no stated temperature: the air
    temperature lagged by weeks (a 30- to 60-day mean, as a sewer and plant damp and delay the season), floored at the
    ground's. Effluent follows the season, warmer in summer, but never falls toward a winter stream's. The case it
    answers is 2010-03-14 on the surface example: 181 m3 of wastewater and 0.06 m3 of runoff in cha01, where whatever
    the effluent's temperature is, the reach's is. Decide after real studies. The trigger: measured effluent
    temperatures (plant operating records, discharge monitoring reports) that differ from the ground's by more than a
    set amount, say 3 C, in winter months, or that swing through the year more than the ground's allows, at plants
    whose reaches the report lists. Until then the ground's temperature stands, with the report showing where it
    matters.
  - *Nothing that isn't a number is carried.* `reach_day` refuses, naming the reach and the day, any source volume or
    temperature, flow or weather value, outflow temperature or heat term that isn't finite (`max()` and `min()` pass
    a NaN by silently: a NaN inflow gave a finite, meaningless temperature). Heat booked as NaN for water (a user
    model's NaN temperature) is refused by point source, and groundwater's temperature at a station with no days to
    average is refused at start-up. The stepper keeps nothing from a refused day: no row, no temperature for the
    rules, no carried state. Tested in `tests/test_temperature_returns.py` and
    `test_a_reach_that_is_not_a_number_stops_the_run`.

## Salt: chloride and weathering's ions through land, aquifer and streams (designed and built Nov 22, 2026)

For the Virginia study (the Rappahannock above Fredericksburg), which calibrates chloride and specific conductance at
many sites. Sources there: road salt (winter, on roads and developed land; in the stream fast through runoff and
slowly through groundwater, a legacy of decades: Kelly and others 2008, Kaushal and others 2005), weathering in
groundwater by geology, sewer plants and atmospheric deposition. SWAT+ 62.0.1's salt module can't run with aquifers
or point sources (Water quality across links, above), so Basin Ledger carries chloride itself, as it carries stream
temperature, and MODFLOW 6's GWT carries it in the aquifer (stage 1). Unlike the temperature, the balance runs inside
the coupled run, each day: the recharge's concentration comes from the land the same day, and the streams' losses
carry the streams' concentration into the aquifer, so neither can wait for the run's end.

Chloride is a conservative mass (kg): no reactions, no plant uptake, no sorption [A]. It is `salt.py`, asked for with
`[salt.<species>]` beside `[transport.<species>]`. Any number of conservative species run together, each with its
own GWT model, balance, ledger and closure, sharing the day's SWAT+ reads.

**Two species for the Virginia study (Andrew, Nov 22).** Late-summer low-flow conductance in the Rappahannock follows
geology: Blue Ridge about 79 uS/cm (lower quartile 60), Piedmont 103 (81), diabase 88 (80), hornfels 107 (91), the
Culpeper basin's sedimentary rock 467 (372). That background is Ca, Mg, HCO3 and SO4 from weathering, not chloride.
So weathering's ions are a second species (`[salt.weathering]`, their mass as one total, no rain or road salt), with
GWT's weathering source by zone, and conductance is a linear combination of the species (4, below). Chloride's own
weathering source stays available but is expected near zero.

**1. Land: a well-mixed store per HRU.** Each day, after SWAT+'s day:

- **Inputs.** Atmospheric deposition, a concentration in precipitation times the HRU's precipitation (snow included)
  [A]; road salt (below); land sources (below); and groundwater up into the soil, yesterday's water from each cell
  at the cell's concentration, split among the HRUs over it exactly as the water is (`gwsoil.after_solve`'s rows).
- **Road salt,** one of three ways [A]. A rate (kg per m2 of road a day) times the HRU's road area (a share, a number
  or a table by HRU) on snow or ice days: SWAT+'s snowfall of at least `snowfall_mm`, or precipitation of at least
  `precipitation_mm` with the HRU's minimum temperature at or below `tmin_c`. A series of dated rates (a DOT's
  records, say). Or, the study's form, an annual amount per m2 of the HRU by calendar year (`hru, year, kg_m2`; the
  USGS 1 km grid of Bock and others 2018, whose years are calendar years, 1992-2019), spread over that calendar
  year's snow and ice days in proportion to each day's precipitation (`spread = "precipitation"`; `"equal"` the
  option). A winter's two halves come from two calendar years' amounts: December's salt from the year it falls in,
  January's from the next. Precipitation weighting is chosen because salt applied per storm scales with the storm's
  accumulation and length; spread equally, a trace day would take as much as a blizzard. To spread a year's amount
  whole, its days must be known before it starts, so they come from the weather SWAT+ reads, not from its daily
  output: the HRU's station's `.pcp` and `.tmp` records, a day's snowfall being its precipitation at a mean
  temperature at or below the HRU's `fall_tmp` (`snow.sno`, as SWAT+ divides it without elevation bands). A year
  with no snow or ice day takes its amount equally over its frost days (minimum at or below `tmin_c`); with none
  either it isn't applied, with a warning. Years after the table's last take each HRU's mean of its last
  `repeat_last` years, and before its first the mean of its first `repeat_first` [A]; without them such a year is
  refused. (An `hru, kg_m2` table times a `factor` table by year is the other form.) The calendar for 33,525 HRUs
  over 28 years takes 8 s at start-up and reading the 24 MB table 1 s.
- **Land sources,** each named, with its own ledger line (`land:source:<name>`), into the soil store [A]: an amount
  in kg per m2 of the HRU a year, as a number, a table by HRU (`hru, kg_m2_yr`), by SWAT+ land use (`landuse,
  kg_m2_yr` with `by = "landuse"`), or by calendar year (`hru, year, kg_m2`, the form the study's potash, livestock
  and septic estimates come in, with `repeat_last` and `repeat_first`). Its timing: `uniform` (septic effluent, a
  constant input), 12 monthly weights, or `fertilizer`: the year's amount on the HRU's first fertilizer day of the
  calendar year, read through swatplus-bmi (`hru_nb`'s `fertn` and `fertp`, kg/ha applied that day), or on 31
  December if SWAT+ applied none that year; potash goes on with the year's first fertilizer. Rural low-flow chloride
  in the Rappahannock is 6-8 mg/L, several times rain concentrated by evapotranspiration (about 1-2 mg/L), which is
  why these sources are needed.
- **Multipliers.** Each input's mass belongs to a group (`precipitation`, `road_salt`, `point_sources` for the stated
  concentrations, and each land source's `group`, its name unless given), and `multipliers = {group = factor}`
  scales it where it enters, so the ledger books the scaled mass. A calibration fits them as parameters of model
  `salt`, target `<species>:<group>` (the study's four: road salt, agricultural, septic, sewer plants), set at
  start-up over the config's.
- **Outputs** leave in proportion to water at the store's concentration: the water SWAT+ sends to the stream that day
  (surface runoff, lateral flow and tile flow: `hru_wb`'s `surq_gen`, `latq`, `qtile`) and percolation
  (`soil_water__percolation_volume_flux`, the recharge link's own variable, so the mass and the water are read alike).
- **The store's water** is the profile's water at the end of the day, the wilting point's included (chloride is
  dissolved in all of it) [A], plus the water SWAT+ holds back in its surface and lateral lags and an HRU wetland
  (`sw_final`, `wpmm` summed, `lagsurf`, `laglatq`, `wet_stor`). The concentration is the day's mass (yesterday's,
  plus the inputs) over that water plus the day's outflows: an implicit, fully mixed step, so the mass closes by
  construction and evapotranspiration concentrates it (the chloride mass balance's evapoconcentration).
- **Why SWAT+'s printed columns, read through BMI.** swatplus-bmi reads every column of `hru_wb` (and `hru_pw`,
  `channel_sd`) for the day just done, as SWAT+ prints it, without printing (its "every printed daily column"); the
  temperature's after-the-run reading of the files can't serve a balance that the aquifer needs the same day. The run's
  copy of `print.prt` starts printing at year 0, since the records are made only after `nyskip`'s years.
- **A surface store, optional** (`surface_store = true`; off by default; on in the synthetic example as the way a
  snowy basin runs, and for Virginia). One store per HRU
  mutes the winter flush: road salt is diluted into the profile's 200 to 400 mm of water before any reaches the
  stream. With it, deposition and road salt land on a surface store (the snowpack and the road), well mixed with the
  snowpack's water; each day the share of it that leaves as liquid (rain plus melt over that plus the snowpack left)
  is released, and of that the share that ran off (`surq_cont` over rain plus melt) goes to the stream that day and
  the rest into the soil store [A]. Surface runoff then carries the surface's mass and the soil store gives only
  lateral flow, tile flow and percolation. Land sources go to the soil store either way. INCA-Cl (Jin and others 2011, to check) keeps a fast and a slow store the
  same way.

**2. Groundwater.** The existing GWT species (`coupling/transport.py`), its recharge concentration each day the land's:
each HRU's percolation mass placed on the cells under its ground by the same conserving map as its water, so a cell
under two HRUs takes their flow-weighted mean, and the mass sent is the land's exactly (the recharge map needs
`source = "hru"`). Weathering: a mass source per cell by geologic zone (GWT's SRC package, `salt.add_weathering`,
kg per m3 of aquifer a year) [A], chosen over a background recharge concentration because weathering adds solute
with the water's time in the rock, which a source in the aquifer's volume carries and a recharge concentration
doesn't: a recharge background would put as much into a wet year's recharge as a dry year's, and none into slow, old
groundwater. For chloride it is usually small (crystalline Piedmont and Blue Ridge rock holds little chloride); the
major ions that weathering does add are the second species, `[salt.weathering]`, with their own source by zone. The
rate is per m3 of saturated aquifer: the builder writes each cell's rate at full saturation, and each day Basin Ledger
sets each entry to that times its cell's saturated share at the start of the day [A] (MODFLOW 6's NPF saturation at
the end of the day before, kept in the salt state for restarts; on a run's first day, from the starting heads:
`(min(h, top) - bot) / (top - bot)` in a convertible cell, 1 in a confined one). A dry cell weathers nothing. The
static rate put the full source into the Virginia study's dry layer-1 cells (24,842 of 111,897 dry at its steady
start, kept active with no water by Newton) and the weathering solve diverged on day 0 (Nov 22, 2026). The share is
the day before's because the flow is solved after the transport's sources are set, the same one-day lag as the
streams' losses. Wells as built (the user's intake follows the aquifer at its well).

**3. Streams: a mass balance by water body, upstream first.** Each SWAT+ channel and reservoir is a well-mixed store
(kg), in the order `chandeg.con` and `reservoir.con` route them:

- **In:** the upstream bodies' outflow mass, by their routing fractions; the land's runoff, lateral and tile mass
  through the routing units (`rout_unit.def`, `.ele`, `.con`; each HRU's mass in full, split as SWAT+ splits its
  water); rain on the channel or reservoir at the precipitation's concentration; point sources, a direct user's
  returned mass where its component reports the species, the rest of the point source's water at a stated
  concentration [A] (a sewer plant's effluent, say); and the groundwater's gains (rivers, drains and lakes at a fixed
  stage), each at its cell's concentration from GWT, arriving with their water the next day.
- **Out,** at the mixed concentration over SWAT+'s end-of-day volume plus the outflows: the outflow downstream (or
  out of the basin at the outlet), withdrawals (SWAT+ places of use), a reservoir's own seepage, and the water the
  aquifer took the day before through the channel's rivers and lakes (which SWAT+ takes from the channel today, the
  exchange's one-day lag). Evaporation takes no mass.
- **The losses' mass crosses the next day, exactly.** MODFLOW 6 takes a losing reach's water on day d, before the
  stream's day d+1 is known; SWAT+ takes that water from the channel on day d+1. A concentration set on the river
  package on day d (the channel's that day) would put mass into the aquifer that the channel must give up on day
  d+1 at whatever concentration it has then: in the synthetic run, where a pumped well makes the river lose most of
  its flow, the channel was short of that mass by 46% of the losses' mass. So the water enters the aquifer with no
  chloride (the river's and lakes' auxiliary set to zero), and its mass, each entry's water at its channel's mixed
  concentration on day d+1, enters the same cells on day d+1 through a GWT mass source with one entry per river and
  lake entry (`salt.add_stream_sources`, `stream_losses`, built by the example's builder). The stream gives up and
  the aquifer takes the same mass the same day; the aquifer's cells get it a day after the water, the same lag the
  gains have the other way. A lake at a fixed stage takes its outlet channel's concentration [A].
- A dry body keeps its mass until water returns. Conservative, no reactions.

**4. Conductance.** Specific conductance (uS/cm) = a constant + each species' slope x its mixed concentration (mg/L),
fitted per study [A] (`[salt.conductance] base, slopes = {chloride, weathering}`; chloride alone gave r2 0.87 on
Mountain Run). An output only (`conductance_us_cm:<channel>`), never fed back.

**5. Ledger and checks (kg).** Every source, store, link (sent and received) and outflow, as basin totals:
`salt:<sp>:land:*` (precipitation, road salt, each source, from groundwater, to streams, recharge, storage), `salt:<sp>:streams:*`
(from land, precipitation, point sources, gains, losses, withdrawn, outlet, reservoir seepage, storage),
`salt:<sp>:aquifer:from_streams` (the stream-loss source), the links in transit overnight (`transit:gains`,
`transit:soil`; `transit:losses_m3`, the lost water whose mass follows), and GWT's own accounts
(`transport:<sp>:*`, whose recharge sent is now the land's mass, and whose leakage carries none).
Held every day:
- the land's and the streams' closure, each a share of the day's gross mass, within 1e-9;
- land to streams sent = received, recharge sent = GWT's received (the existing pair), the streams' losses = the
  stream-loss source's mass, the soil link's mass out of GWT = the HRUs' share of it;
- the whole system: land + streams + in transit + the aquifer (from GWT's storage release) change by the sources
  (deposition, road salt, land sources, point sources, GWT's boundaries and weathering) less the sinks (the outlet, withdrawals,
  wells, reservoir seepage), within 1e-6 of the day's gross mass flow, as water is held.

Per channel, each species' concentration (`<species>_mg_l:<channel>`) and the conductance are series in
`series.csv` for `[outputs] channels`.

**Not built,** each refused at start-up: reservoirs coupled to LAK lakes (`[[lakes]]`), irrigation from wells
(`[irrigation]`), several groundwater models, an SFR exchange (needs SFT), NextGen, a MODFLOW 6 model not in meters
and days, SWAT+ water allocation other than Basin Ledger's places of use, and routing to anything but channels,
reservoirs and routing units (runon to HRUs). Not refused but not built: a user's intake concentration from a
channel (its withdrawal leaves the stream at the stream's concentration, booked as withdrawn; the user isn't told
it).

## Replay: the salt again from a recorded flow run (designed and built Nov 22, 2026)

A salt calibration changes only salt: input multipliers, sources, weathering rates, porosity, dispersivity, starting
concentrations. None of them changes the flow: MODFLOW 6 solves flow before transport and never reads it back, and
salt sends nothing to SWAT+ (Salt, above). So the flow side of a long, heavy run can be recorded once and the salt run
again from the record as often as a calibration needs, cheaply and in parallel, without SWAT+ or MODFLOW 6's flow
model. `replay.py` does it. (Its counterpart for the flow, MODFLOW 6 alone on a record of what a coupled run fed it
each day, is docs/design/modflow6-record.md.)

**Recording.** A normal run with `[replay] record = "<folder>"` saves, after each day, what transport and the salt
balances read from the flow side, and nothing else:

| What | Per day | Why |
|---|---|---|
| MODFLOW 6's face flows (FLOWJA) | the upper triangle, one value per connection; the lower is its negative, checked every day | GWT's advection, and which cells rewet |
| each cell's saturation (NPF SAT) | one per cell | GWT's water volume, dispersion's dry cells, weathering's share |
| specific discharge (NPF SPDIS) | three per cell, unless `specific_discharge = false` | dispersion's tensor (its only use) |
| storage (STO STRGSS + STRGSY) | their sum, one per cell (both in float64) | GWT's old water volume reads only the sum |
| the cells MODFLOW 6 made dry | their numbers | GWT inactivates a cell at HDRY |
| every flow package's flow by entry | SIMVALS (and SIMTOMVR with a mover); each package's entry count and a CRC of its cells, checked in a replay | GWT's sources and sinks: recharge, the coupled rivers, drains and lakes, the soil link, wells, the model's own |
| SWAT+'s day as salt reads it | the `hru_wb` columns, `hru_pw:tmn`, percolation, channel and reservoir volume, outflow, rain and seepage, point sources, withdrawals, fertilizer | the land's and the streams' balances, and the road salt's day rule |
| the soil link's plan by map row | gwflow's rule only | the soil link's split |
| ledger lines and controls | `recharge:sent`, every `user:` line, each user's controls | the salt's point sources, a stated recharge concentration, the users run again |
| the flow, base flow and head series | | outputs and observations |

Once: the run's identity (below), the flow model's memory before the first day, the starting heads, the recharge
and soil maps, the exchange's entries by channel, the users and what they take in, and the SWAT+ files the salt reads
at start-up (routing, HRU data, snow, the stations' precipitation and temperature records). A restarted run carries
on the record it was saved from (the run's identity checked, its flow model's files rebuilt for the record's whole
period and compared), so a long record can be made in pieces.

**Storage.** Each array of a chunk of days (about 256 MB raw) is XORed with the day before, its bytes shuffled (each
value's first bytes together), and compressed with zlib. MODFLOW 6's values are float32 by default, float64 with
`precision = "float64"` (bit for bit), or float32 with `mantissa_bits` fewer than its 23 [A]; SWAT+'s are float32 as
SWAT+ holds them, so exact. Compressors were compared on the Rappahannock's flows: lzma, bz2 and a bit shuffle gave
nothing over zlib on shuffled bytes (within 2%); without the XOR, the face flows and specific discharge took
about 24% more.

Measured on the Virginia study's Rappahannock grid (3 layers, 335,691 active cells, Newton, upstream advection; 8
transient days under recharge varied each day and cell, MODFLOW 6 only), bytes per active cell per simulated day:

| precision | with specific discharge | without | 11 years (4,018 days) |
|---|---|---|---|
| float32 (default) | 20.0 | 12.1 | 27.0 GB / 16.3 GB |
| float32, 16-bit mantissa (within 7.6e-6) | 14.1 | 8.6 | 19.0 GB / 11.6 GB |
| float32, 12-bit mantissa (within 1.2e-4) | 10.5 | 6.5 | 14.1 GB / 8.7 GB |
| float64 | 46 | | 62 GB |

Of float32's 20.0: face flows 6.9, specific discharge 7.9, storage about 3.1, recharge 1.1, saturation 0.7, the
seepage drains 0.2. SWAT+'s part is an estimate, not measured [A]: 16 float32 columns for 33,525 HRUs are 2.1 MB a
day raw, 8.6 GB over 11 years at most, likely 3 to 4.5 GB compressed (MODFLOW 6's float32 flows compressed 1.9
times). MODFLOW 6's own budget file at daily resolution would be about 80 GB (estimated for this grid). A study on this disk records with the
16-bit mantissa, or without specific discharge if it runs without dispersion: 15 to 23 GB. Reading back costs 44 ms a
day on this grid; recording, about 0.5 s a day (the compression).

**Replaying** (`Basin(cfg, replay="<folder>")`, `basinledger run --replay`, `basinledger forward --replay` for
PEST++). The run's MODFLOW 6 simulation is built as the recorded run's was, its flow model's input checked against
the record's, and the flow model left in it, unsolved: each day, once MODFLOW 6 has prepared the day, the flow
model's memory is set from the record (face flows, saturation, specific discharge, storage, dry cells, every
package's SIMVALS), and only the transport solutions are solved. The transport models read those arrays through the
GWF-GWT exchange exactly as in the coupled run. The flow model's output control and observations are left out of
the replay's copy.

Two other ways were looked at and set aside (MODFLOW 6 6.8.2's source):

- **A transport-only simulation reading a budget file (FMI).** The whole daily budget file is the size problem. A
  file of one time step is reused for every step (`advance_bfr`), and the arrays could then be set through the API;
  but reusing sets `IFLOWSUPDATED` to 0, so DSP's coefficients would never be recomputed. Writing the file as the
  replay goes, or streaming it through a pipe, fails: the reader rewinds and peeks ahead. And a file is read as the
  step is prepared, so the transport model would take the day's flows for its dry cells and dispersion where the
  coupled run takes the day before's (below): not the same run.
- **The transport models' FMI arrays set directly.** With the GWF-GWT exchange they are the flow model's own memory,
  so setting the flow model's is the same thing, with the flow model's own checks and package structure kept.

**Bit for bit.** In the coupled run the transport model prepares its day before the flow is solved: it inactivates
dry cells and works out dispersion from the flow model's memory as the day before left it (HDRY heads, saturation,
specific discharge, face flows), and solves with the day's. A replay sets the day's arrays after MODFLOW 6 prepares
the day, so the same holds; before its first day it sets the memory the record holds for the day before (or the
start). So a replay from a float64 record reproduces the coupled run's concentrations, masses and ledger lines bit
for bit, every day (`test_float64_replay_is_the_full_run_bit_for_bit`, 365 days of the synthetic salt example, both
species, every salt, transport and user line). From float32, concentrations agree to 3e-9 relative on the synthetic
example and 1.1e-7 on the Rappahannock grid (the test's tolerance is 1e-6: float32 keeps each flow within 6e-8, and
transport is linear in the flows); masses to 1e-6 of each account's largest day. Every account closes every day in a
replay as in a run: the transport's mass budget is the solved equation's, so float32 flows don't open it.

**A float32 or fewer-bit record and the ledger's pairs (Dec 2, 2026; released in 0.28.0).** Some of the ledger's pairs set a mass the
coupled side worked out against the mass the transport model took in on MODFLOW 6's flows: recharge (the land's
percolation mass against GWT's received) and each return to the ground (the route's mass against what its WEL entries
carried). In a run the flows are MODFLOW 6's own and the pairs hold to 1e-9; in a replay they are the record's,
rounded, so a 16-bit record stopped the Virginia study's replay on day 1 (a return to the ground: 1.8723406 kg sent,
1.8723381 received, 1.3e-6 apart). A replay from a rounded record now books what the rounding can move, each day:
`transport:<sp>:recharge:record_precision` and `transport:<sp>:ground:<g>:precision`, twice the record's relative
bound (`Precision.rel`: 2^-24 at float32, plus 2^-(bits+1) with fewer mantissa bits, since a value is rounded twice)
times the mass the entries carried, and each pair holds within it on top of 1e-9. The whole system's salt closure
takes the recharge's difference out as its own line, `salt:<sp>:aquifer:record_rounding` (the land's mass less what
the aquifer received), so it still closes to 1e-6 of the day's gross. A run, and a replay from a float64 record,
book neither: the float64 replay stays the run bit for bit. Tested on the synthetic salt example (120 days) and the
coupled town's routes (60 days) from 16-bit records: every pair within its bound (the 1e-9 would have refused both),
every account closed, concentrations and masses within 1e-4 of the full run.

**Speed.** On the Rappahannock grid (one species, upstream advection, 6 days, the machine loaded by a calibration on
10 of its 14 cores), MODFLOW 6's flow took 4.1 to 4.2 s a day:

| dispersion | full run (MODFLOW 6: flow + transport) | replay |
|---|---|---|
| XT3D (MODFLOW 6's default) | 7.68 s | 3.64 s |
| XT3D off (`add_transport(xt3d=False)`) | 4.52 s | 0.37 s |
| none (`dispersivity=None`) | 4.39 s | 0.24 s |

The full run also steps SWAT+ (33,525 HRUs), which a replay doesn't, so a replay without XT3D is 12 to 18 times
cheaper than the coupled day before SWAT+ is counted. With XT3D, half of MODFLOW 6's time is the transport models'
formulate and budget, and a replay saves only the flow's half. On the synthetic salt example (one HRU, 100 cells, two
species) a day takes 17.7 ms coupled and 6.9 ms replayed.

Transport's convergence on this grid (the study's coupled model timed over 10 days, Nov 22): TVD for nitrate and soluble P
didn't reach `outer_dvclose` 1e-9 kg m-3 in 50 outer iterations on day 2; upstream with XT3D took 12.4 s a day,
without XT3D 5.75, with no DSP 5.08 (flow alone 3.9). `add_transport`'s default `outer_dvclose`, 1e-10 kg m-3, is
1e-7 mg/L, absolute: far below any lab's reporting limit and far tighter, relative to the species, for a trace
species than for chloride. Recommended, not yet changed [A]: a closure relative to the species' concentrations
(about 1e-6 of the largest starting or source concentration, 5e-8 kg m-3 for chloride at 50 mg/L, 5e-9 for nitrate
at 5 mg/L), keeping `rcloserecord` strict, since the mass closure checked every day follows the residual, not the
concentration change; and upstream advection without XT3D on coarse grids, where upstream's numerical dispersion
(about half a 200 m cell) is as large as the physical one [A].

**What may change, and what is refused.** The run's identity is hashed when it is recorded and compared in a
replay (`identity`, `gwf_inputs`):

- the config's flow side: every field but `[salt]`, `[transport]`, `[outputs]`, `[replay]`, the run's folder and
  length, and the builder's arguments (which are checked through the files the builder writes);
- every file it names, by content: the SWAT+ project, maps, users' configs, weather series, zones, pilot points, the
  builder's module;
- the parameters of every model but salt's;
- whether the users run, and the starting heads;
- MODFLOW 6's flow model's inputs: the simulation's options and time, the flow model's name file and every package
  file (with what they read), its solution's settings, any GWF-GWF exchange, comments left out. The transport models,
  their solutions and their exchanges are left out, so they may change.

So a replay may change `[salt.<species>]` (multipliers, sources, road salt, point sources, starting stores), salt's
calibration parameters, `[transport.<species>]` (a stated concentration), and the transport models: porosity,
sorption, dispersivity, XT3D, advection scheme, solver, starting concentrations, weathering rates; and it may add a
species. Refused: anything in the list above that differs; more days than the record holds; `heads` and
`wrap_surface`; a record of another format; a day on which a flow package's entries aren't where they were; a
transport model with dispersion from a record without specific discharge; a transport model correcting for the
flow's imbalance (FMI's FLOW_IMBALANCE_CORRECTION, which reads FLOWJA's diagonal) unless the record has it. A record
is refused for several groundwater models, a NextGen surface, and an exchange other than one RIV package (SFR,
several parts).

**Users.** A user who takes in the aquifer's water through a configured well is run again in a replay, with the
recorded controls: its intake follows the replayed aquifer, so its returned chloride does too. Its water is checked
against the record every day (to 1e-12) and a difference stops the replay: that user's water depends on what it
takes in, so changing the salt would change the flow. A user with forcing who takes in the aquifer's water isn't
built. Every other user's lines are the record's.

**Restarts.** A replay saves its concentrations, salt state, ledger and series (`save`) and restarts from them bit
for bit. A replay can also restart from a full run's saved state, and is then the unbroken full run: the flow
model's memory before the restart day comes from the record, where a restarted full run starts its transport from
the flow model's initial memory (a full run's own restart differs from its unbroken run there, by its first day's
dispersion). Weathering's saturation is in the salt state (Salt), so both carry it.

**What a study config needs.** To record: `[replay] record = "<folder>"` (and `mantissa_bits = 16` or
`specific_discharge = false` on a big grid) on the run whose flow is to be reused, run with `basinledger run`; it
must start from day 0 (a restart carries on its record), with `[salt]` or not (the SWAT+ columns salt reads are
printed and recorded either way). `forward` and `Basin.spin_up` never record. To replay: the same config, with only
the salt side changed, `basinledger forward basin.toml salt_parameters.csv observations.csv out.csv --replay <folder>
--run-folder <worker>` for each PEST++ worker (observations of kind `chloride_mg_l`, `weathering_mg_l` or
`conductance_us_cm` at an output channel, and the recorded flow and heads), or `Basin(cfg, replay=folder)`.

[A], in one place: float32 flows (or fewer mantissa bits) stand in for MODFLOW 6's float64; the SWAT+ files the salt
reads are the run's at its start; a user who doesn't take in the aquifer's water returns what it reported in the
recorded run; MODFLOW 6's flow model is prepared each day in a replay but not solved, and nothing it would write is
kept; SWAT+'s part of a record's size is estimated.

**Not built: a nutrient replay.** Nitrate and soluble P do feed back into SWAT+ (the stream and soil sides of the
nitrate-transport branch), so SWAT+ can't be replayed for them. What could be replayed is MODFLOW 6's flow: SWAT+
live, MODFLOW 6's flow from the record, its transport solved. It would take: (1) the record's flow side as now, plus
what MODFLOW 6 sends SWAT+ each day (each channel's exchange, the soil link by layer, the lakes' leakage), set in
SWAT+ from the record in place of the solved flow's; (2) SWAT+'s water checked against the record every day
(percolation by HRU, channel flows): nutrient parameters can change the water through plant growth (nutrient stress
limits growth, so leaf area, evapotranspiration and soil water), and a replay that changes the water must stop, or
run with SWAT+'s nutrient stress off; (3) the nitrate branch's surface-mass links driven from the replayed flows. It
saves only MODFLOW 6's flow solve (3.9 to 4.2 s a day on the Rappahannock grid; SWAT+ and the transport remain),
against salt's nearly all. Not before the nitrate branch is merged.

## Mass through the human-system routes (designed and built Nov 25, 2026, for the Virginia study's water quality; 0.17.0)

Basin Ledger 0.16.0 moves the water of the basin's existing water-use system: water systems with customers, returns
to the ground over service areas, wells over many cells. None of that water carried mass: `ground:` routes and
`cells = [...]` routes were refused with transport and salt, and a system's water carried no constituent. The
Virginia study's water quality stage (nitrate, soluble P and chloride, calibrated at several sites) needs the mass to
move with the water through every one of these routes before its calibration, so that a town's septic chloride,
a plant's phosphorus and a well field's nitrate are where the water is. Andrew approved the work on Nov 25, 2026.
Three parts: mass on the new routes, constituents through water systems, and no double count with salt's land
sources.

**1. Mass on the new routes (GWT, and salt with it).**

- **A return to the ground carries a concentration into its cells,** on the WEL entry that injects its water (the
  plan the `ground:` bullet above stated). Each transport species gets an auxiliary column on the ground package,
  named after the species, and the package is an AUX source in each transport model's SSM. With `add = true` (the
  default) Basin Ledger writes both: the auxiliary columns in the WEL file it adds, and a `<package> AUX <species>`
  line in each transport model's SSM SOURCES block in the run's copy (`existing.add_ssm_sources`). With `add = false`
  the package must already be an AUX source in every transport model, or the start-up refuses it.
  - Each day, after MODFLOW 6 prepares it, each ground entry's concentration is set on the transport model's copy of
    the package's auxiliary values (as recharge's is): the route's mass for the day over its water. A route over
    several cells gives every cell the same concentration, so its mass splits by the same weights as its water,
    the same day.
  - Chosen over a GWT mass source (SRC) on the cells: on the WEL entry the mass goes only with water MODFLOW 6
    delivers, so a return can't put mass into a cell without its water. A route given mass and no water books it
    (`ground:<name>:no_water`), as recharge does; none is expected, since a route's mass is always a
    concentration times its water.
  - Ledger (kg): `transport:<sp>:ground:<name>:due` = `sent` (the concentration times the water, set on the entries)
    + `no_water`, and `sent` = `received` (the transport model's budget on those entries), every day. The budget
    books the ground entries as coupled, not as a boundary.
- **What a route's mass is.** The sum of what is sent to it: a water system's septic water and leaks (part 2), and
  a user's return. A user's return carries what its component reports for the species
  (`water_user_return_water_<species>__mass_flux`); a user that reports nothing for it (a ReportedUser) carries the
  `[[ground]]` entry's stated `concentration = {<species> = kg m-3}` [A]. A route that a non-reporting user sends
  water to with no stated concentration for a transported species is refused at start-up: Basin Ledger doesn't
  guess what a drainfield or a quarry's recharge basin carries.
- **A well over several cells takes each cell's concentration, weighted by what each cell gave.** Each cell's entry
  is in the transport budget (`well:<name>#i:withdrawn`), and the route's `well:<name>:withdrawn` is their sum; its
  `concentration` is that mass over the water the cells gave (`route:well:<name>:delivered`). A user taking in the
  aquifer's water from such a well is given that concentration for the next day (on a run's first day, the cells'
  concentrations by the route's weights). One-cell wells are as before.
- **Salt.** A salted species' ground returns enter the aquifer the same way (its inflows are salt.py's, and the
  ground entries' concentrations are set beside them). In the salt balance's whole-system closure the returns' mass
  is a source from outside the land, streams and aquifer, as a point source's mass is, since what the water systems
  and users withdrew already leaves it as a sink (wells, places of use): `salt:<sp>:aquifer:from_ground`. The water
  systems' own mass closes in their own accounts (part 2), so together the two close the basin.

**2. Constituents through water systems.** A system's water carries its sources' concentrations, mixed by what each
delivered, to its customers; each class's returns carry a stated concentration, or the mixed water's.

- **Which species.** Every transport species (`[transport.<sp>]`): the SWAT+-carried nitrate and soluble P, the
  salted species, and stage 1's stated ones. Concentrations are kg m-3 (= g L-1; mg/L / 1000).
- **The sources' concentrations, for the day just run** (known once the models' day is done, as the delivery is):
  - `well:<w>`: the aquifer's, as the transport budget took it out (over several cells, weighted by what each
    gave);
  - `swat:place_of_use:<p>`: for a salted species, the mixed concentration of the channel or reservoir it draws
    from (salt.py's water bodies, which take the withdrawal out at it); for nitrate and soluble P, SWAT+'s outflow
    concentration of its channel that day (`channel_water_<x>__mass_concentration`) [A], since what SWAT+'s
    withdrawal takes isn't readable; a reservoir's nitrate and P aren't readable through swatplus-bmi, so a
    reservoir intake needs a stated concentration for them; a stage 1 species takes its stated stream
    concentration;
  - `effluent:<system>`: the other system's plant outflow concentration that day;
  - any other (`offsite:`, an import): a stated concentration, required;
  - `concentration = {<species> = kg m-3}` on a source states it [A], over any of the above.
  Mixed: the system's concentration = the sources' mass over the water they delivered (`utility:<s>:<sp>:
  concentration`). Everything the system delivers, loses and leaks that day carries it.
- **The returns, by class:**
  - **sewered:** to the plant. The plant's outflow carries its effluent concentration, `effluent = {<species> =
    value}` on the system [A]: a constant, 12 monthly values, or a CSV of dated values (`date`, then a column per
    species; each row held until the next, a day before the first refused), so a plant's DMR quality by month
    reproduces. `"sewer"` passes the sewer's mass through (a plant that removes nothing: chloride, a water plant's
    backwash). The sewer's mass is the tap water's in the classes' sewered water, plus the users' returns at what
    they report (the tap water's where they report nothing [A]); inflow and infiltration, water from outside,
    carry none [A]. What the plant changes is booked (`plant:added`,
    negative where it removes). The outflow's mass leaves the next day with its water, at the effluent
    concentration of the day it leaves: to the outfall, and to the systems reusing it.
  - **septic:** to the ground through its `septic_to` route, at `septic_effluent = {<species> = value}` (on the
    system, or on a class, which wins) [A]: what reaches the water table below the drainfield, after the tank and the
    soil under it (most soluble P sorbs there; nitrate and chloride mostly pass). The same forms, and `"tap"` for
    the mixed water's. What use adds (`septic_added:<class>`) is booked. It leaves the next day with its water.
  - **leaks:** the mixed source water, to the ground the next day.
  - **consumed** (outdoor use) and unaccounted losses: **the mass is dropped, booked as leaving** (`consumed:kg`,
    `unaccounted:kg`). Chosen over leaving it on the land because the water itself leaves the model: Basin Ledger
    books outdoor use as consumed and puts no water on any HRU, so the mass would land where the model has no
    water carrying it; and swatplus-bmi has no way to add nitrate or P to an HRU's soil (the gap irrigation from
    wells has). For chloride, the mass that leaves is the tap water's on the outdoor share (about 10-15% of a
    town's production at a few tens of mg/L), small beside septic and road salt; a study that wants it on the land
    adds it as a land source.
  - Required: `effluent` for each species if the plant can have an outflow (a sewered class, a user returning to
    it, or inflow and infiltration), and `septic_effluent` if a class has septic water. Missing ones are refused at
    start-up, by system and species; a species that isn't transported is refused (a typo).
- **The users on a system.** Each takes the system's concentration of the day before as its intake
  (`water_user_intake_water_<sp>__mass_concentration`), if its component takes one, the one-day lag the wells'
  intakes have.
- **The outfall.** A plant outflow to `swat:point_source:<p>` carries its mass into the stream:
  - for a salted species, salt.py's water bodies take it (the system reports its mass for the point source, as a
    direct user does; the rest of the point source's water at the stated `point_sources` concentration);
  - for nitrate and soluble P, Basin Ledger sets SWAT+'s point source load before SWAT+'s day
    (`point-source_water_<x>__mass_flow_rate`): the systems' outfall mass, plus the direct users' reported mass,
    plus `[transport.<sp>] point_sources = {<p> = kg m-3}` [A] times the rest of the point source's water (the
    salt balance's rule). Water no one reports and no concentration is stated for carries none, as before 0.17.0,
    and is booked (`transport:<sp>:point_source:<p>:unstated_m3`) with a warning at start-up. Booked:
    `transport:<sp>:point_source:<p>:sent` (kg). This is the "user's return loads to SWAT+'s point sources" stage
    2 left out.
  - to `outfall:` or `offsite:`: booked as leaving.
- **Timing,** as the water's. Day d's sources' mass is known after the models' day; the classes' returns are made
  then and held overnight: septic and leaks with their mass, the sewer with its mass. Day d+1's start releases the
  plant's outflow at that day's effluent concentration, and the ground returns, before SWAT+ (the point sources'
  loads) and MODFLOW 6 (the ground entries' concentrations). A restart carries the held mass with the water.
- **Ledger** (kg, `utility:<s>:<sp>:`), every day: `source:<route>:kg` and `produced:kg`; `concentration`;
  `delivered:kg`, `losses:kg`, `leaks:kg`, `unaccounted:kg`; by class `delivered:<c>:kg`, `sewered:<c>:kg`,
  `septic:<c>:kg`, `septic_tap:<c>:kg`, `septic_added:<c>`, `consumed:<c>:kg`; `users_delivered:kg`,
  `users_return:kg`; `sewer:kg` and
  `held_to_ground:kg` (held); at the release, `plant_outflow:kg`, `plant:added`, `outfall:kg`, `reuse:kg`,
  `reuse:<n>:kg` and `to_ground:<route>:kg`. Pairs: produced = the sources'; produced = delivered + losses;
  delivered = the classes' + the users'; each class's delivered = sewered + the tap water in its septic water +
  consumed, and its septic = that tap water + what use added;
  losses = leaks + unaccounted; plant outflow = outfall + reuse. And the system's closure: what it holds overnight
  changes by the sources' mass, the users' returns and what use and the plant add, less what it delivers to users,
  drops (consumed, unaccounted) and releases (to the ground, the plant's outflow), `closure_share` within 1e-12.
  Across the links: the ground routes' due = what the systems and users sent them, and each point source's mass =
  its systems', users' and stated parts.

**3. No double count with salt's land sources.** Salt's land sources can carry septic chloride by HRU (the study's
septic estimates by HRU, group `septic`). Where a town's septic water now reaches the aquifer through `ground:`
routes with its own chloride, the same homes' chloride would be counted twice. **The rule: septic water that reaches
the ground through a route carries its own mass; a land source in group `septic` carries only the septic systems no
route carries.** Basin Ledger can't see which homes a land source covers, so a salted species with both a land
source in group `septic` and septic water on a route (a system's septic class, or a user's return to the ground) is
refused unless that land source says `outside_routes = true`: the study states it built the source without the
routes' customers. The routed septic concentrations of a salted species scale by the same `septic` multiplier, and
the plants' stated effluent concentrations by `point_sources` (`"tap"` and `"sewer"` aren't scaled), so a calibration's
two multipliers scale every septic and sewer plant source alike. For nitrate and soluble P the same rule holds against
SWAT+'s own septic systems: a project with septic in `landuse.lum` and septic water on a route carrying them is
refused.

**4. Reported irrigation applied on the land model's fields (designed Nov 25, 2026, approved by Andrew the same day;
built Nov 26 on swatplus-bmi 0.15.0, its request 9; 0.18.0).** The Virginia study's irrigators are golf courses, a turf farm, a nursery and a
school's fields. They report monthly withdrawals to DEQ, from channels, ponds and wells, and today the study counts
that water as consumed at the source. It should land on the HRUs it irrigates, so that SWAT+ makes its ET,
percolation and runoff, and carries the nutrients and salt in it. Unreported farm irrigation, from USGS's monthly
HUC-12 estimates, takes the same path.

- **A route onto the land: `land:<name>`** (`[[land]] name, hrus = [{hru, weight}, ...]` or a CSV of `hru, weight`,
  weights normalized; `runoff = 0.0`, the share of the water that runs off the field [A]). An irrigator is a user
  like any other, a ReportedUser from its DEQ months:
  - its withdrawal is any withdrawal route: `well:` (over several cells for HUC-12 groups of farm wells),
    `swat:place_of_use:` on a channel or a reservoir (a pond SWAT+ models as one), or a water system's tap;
  - its return goes to `land:<name>`, and its consumption is the application's loss (spray evaporation and drift)
    [A].

  Nothing in the engine is irrigation-specific: the route is a place water goes, as `ground:` is. A system's
  class sends its water there too (`land` and `land_to` on the class, Dec 27, 2026: Water systems with customers):
  the water only, so with transport it is refused until its mass is built. Outdoor use booked as consumed still
  drops its mass (part 2).

  A land route's HRUs from an area and land uses (design 0028, B14): `placement.land_hrus(project, crosswalk, area,
  land_uses, out)` picks the HRUs a crosswalk (`hru, area`: the study's, such as each HRU's HUC-12 from its centroid
  in the Watershed Boundary Dataset) puts in the area, with one of the land uses (`hru-data.hru`'s `lu_mgt`), weights
  them by their areas (`hru.con`) and writes `hru, weight` for `[[land]] hrus`. An HRU the crosswalk names twice or
  the project lacks, and an area with none of the land uses, are refused.
- **Applied the day after it is withdrawn, as a return is held.** The water a place of use delivers is known only
  after SWAT+'s day, and a well's water's concentration only after MODFLOW 6's, but SWAT+ applies irrigation inside
  its HRUs' day, before either is known. So day d's delivered water, and its mass, go on the HRUs on day d+1, split
  by weight. The route then closes exactly for water and mass. For monthly reported volumes the lag is immaterial.
  Andrew chose same-day irrigation for SWAT+'s own decision tables (Irrigation from surface water above), but there
  SWAT+ takes the water itself; here Basin Ledger moves it, and a same-day split couldn't close.
- **What SWAT+ is asked to do (request 9).** Add each HRU's water to its day's irrigation: to the soil (`irrig(j)%
  applied`) and to surface runoff (`irrig(j)%runoff`) by the route's runoff share, after the HRU's management
  operations, so a decision table's own irrigation that day adds rather than overwrites; and add its nitrate and
  soluble P to the top soil layer the same day. SWAT+ 62.0.1 has no way in: its water allocation's delivery to HRUs
  (`wallo_pou_deliv`, case `irr`) reads an HRU index it never sets, an `irrigate` action applies a constant depth
  from its decision table, and upland irrigation's nitrate is never added to the soil (only a paddy's, in
  wetland_control.f90). swatplus-bmi 0.14.0's settable variables are point sources, places of use, the exchanges,
  the soil link's water and mass by layer, and the weather; the soil link's variables are groundwater from below,
  not water on the field, so they aren't borrowed.
- **Mass.** The whole withdrawal's mass goes on the land: its consumption is evaporation and carries none. It is the
  user's reported return mass if its component reports one (scaled by the share delivered); else the `[[land]]`
  entry's stated `concentration` [A]; else its source's water's as part 2 works it out (a well's cells by what they
  gave, a channel's or a reservoir's for salt, SWAT+'s channel outflow for nitrate and P, a water system's mix),
  times the water delivered. A source with none of these (a reservoir intake's nitrate and P) is refused at
  start-up. The mass is fixed at the day's end (`user:<u>:land:<sp>:kg_held`, its `concentration` beside it) and
  goes on with the water the next day. It all goes into the top layer, the runoff's share too [A]: swatplus-bmi
  0.15.0 puts set mass there and refuses mass without water into the soil, so `runoff` stays below 1. Nitrate and soluble P go through
  request 9's mass variables. A salted species goes into the HRUs' soil stores in salt.py (`salt:<sp>:land:
  irrigation`), an input from outside the land like a land source, while its withdrawal leaves the streams or the
  aquifer as a sink, so the whole-system closure holds as with the ground returns.
- **Booked:** `route:land:<name>:requested` (what was set) = `:delivered` (swatplus-bmi's read-back of what went
  in, an HRU's shared among the routes on it by what each set) = `:into_soil` + `:runoff`; the held water and mass
  overnight (`user:<u>:return_held`, `land_held` in a restart); `transport:<sp>:land:<name>:sent` = `:received`
  (SWAT+'s read-back) for nitrate and P; `salt:<sp>:land:source:irrigation` for a salted species. In the whole-basin
  balance the water into the soil is in SWAT+'s `irr`, and the runoff share, which SWAT+ prints in its runoff
  (`surq_cont`) rather than `irr`, is a land input of its own (`irrigation_runoff_from_routes`).
- **What 0.15.0 does with it, documented there and not changed:** on a day with rain, SWAT+ 62.0.1 takes an
  irrigation's runoff out of the rain's infiltration (`precip_eff - surfq`), so the runoff adds water to the HRU only
  by what exceeds that; a sprinkler's `runoff` is best left at 0.
- **Refused:** a route's HRU that SWAT+ doesn't have; a wetland or paddy HRU (`surf_stor` in `hru-data.hru`: SWAT+
  puts its irrigation into the ponded water); weights not positive, `runoff` outside [0, 1); the same HRU irrigated
  by `[irrigation]` (wells pumped for SWAT+'s decision tables) and a `land:` route at once, since the two would mix
  two rules for one field's water; a land user drawing from anything but a well, an intake or a water system; and
  a swatplus-bmi before 0.15.0.
- **In a replay** the water is the record's; the mass is worked out again from the replay's own concentrations and
  goes to salt's land stores, and a `[[land]]` entry's stated concentration may change. A user taking in the aquifer's
  or a system's water and putting it on the land is refused there.
- **Tested** (tests/test_land.py), on Osu_1hru made upland:
  - a golf course on an intake (its delivery short on some days) and a farm on a well over two cells;
  - each day's delivered water lands the next day, split into the soil and the runoff, all of it taken;
  - the mass is what the stream and the aquifer gave up, reaching salt's land the next day, with every closure
    held;
  - nitrate and soluble P reach the top layer as set;
  - a restart and a float64 replay are bit for bit.

**5. In a replay (built Nov 25, 2026; the study's salt calibration runs by replay).**
- **The record** holds each day's route lines (`route:<r>:requested`, `:delivered`, `:shortfall`) beside the users',
  and which routes the run used. The water systems are accounting, so the replay runs them again from those lines:
  their water comes out the same, and their mass is worked out from the replay's own concentrations.
- **The replay's MODFLOW 6 copy** gets the same ground packages, wells over several cells, auxiliaries and SSM
  sources as the run's (`driver.add_route_wells`, shared by both).
- **Run again:** the users taking in a well's water (over several cells too) or a water system's. A user on a system
  returning its water anywhere but the sewer (held overnight) is refused there.
- **What only moves mass may change in a replay:** a return to the ground's stated concentration, a system's
  `effluent`, `septic_effluent` and its sources' `concentration`, as well as salt's settings and multipliers. These
  are left out of the record's identity. The routes' septic and plant masses follow the septic and point_sources
  multipliers.
- **A restart** carries the systems' held water and mass.
- **A record made before 0.17.0** holds no route lines, so it is refused for a config with these routes.
- **Tested** (tests/test_replay_routes.py):
  - a float64 record replays the town's water and mass, the ground routes, the salt and the transport bit for bit;
  - a float32 record replays them to its rounding;
  - a changed septic concentration and multiplier scale the routed septic mass, and every account closes;
  - a replay restarted is the unbroken replay.

**Not built, refused at start-up:** a place of use's concentration
under NextGen, or a reservoir intake's nitrate or P, with none stated. A
system's concentrations are mixed daily; the water in its mains is not a store.

**Tests** (tests/test_ground_mass.py, tests/test_chain.py, tests/test_systems_mass.py): a drainfield's chloride over
three cells, each cell's share of the mass its weight, the transport model's mass closing every day; a well over two
cells withdrawing each cell's concentration by what it gave; the salt balance's whole system closing with ground
returns; a system mixing an intake and a well, its classes' septic and sewered returns at their stated
concentrations, its leaks at the mix, the plant's DMR-like monthly effluent reaching the point source (chloride
through salt, nitrate through SWAT+'s load), every pair and the closure every day; the double count refused, and
allowed with `outside_routes = true`.

## Calibration

Using Basin Ledger depends on calibrated models. Calibration is part of every example, not something a study adds
later. `calibration.py` has:

- the record and its status;
- parameter and observation tables;
- simulated values at observations;
- the statistics;
- a forward model that runs the driver (`python -m basinledger forward`);
- parameters written into a run's copy of the models' files (built Nov 11, 2026);
- PEST++ IES files (built Nov 11, 2026).

Pilot points and USGS groundwater level downloads are still to build. This section is the whole design.

**Parameters (built Nov 11, 2026).** The engine exposes each model's adjustable parameters as one named list, with
bounds (`parameters.csv`: name, model, target, value, lower, upper, transform). They are written into the run's copy
of each model's files before it starts (`apply_parameters`, through the driver's `prepare` step): the example's own
set (`[calibration] parameters`, the calibrated values every run uses), with a calibration's values in place of any
it names.

- **SWAT+:** through its own `calibration.cal`, read once before the first day (swatplus-bmi 0.9.0). A target is
  `<name>:<change>`, with optional objects, soil layers and an HRU's soil group, texture or land use, e.g.
  `cn2:pctchg`, `awc:absval:layers=1-2`, `cn2:pctchg:hsg=D`. The rows go after the project's own. swatplus-bmi
  refuses a change SWAT+ 62.0.1 reads but wouldn't make as asked (its audit of every parameter in the editor's
  `cal_parms.cal`: 91 made, 50 refused, 22 with no code, 111 not checked), so a calibration can't move a parameter
  that moves nothing. A run with changed parameters is an ordinary run.
- **MODFLOW 6:** each value multiplies a package value as built, everywhere, in one layer or in one zone
  (`[calibration] zones`: a CSV of cells and zones, such as a study's hydrostratigraphic units): `npf.k`, `npf.k22`,
  `npf.k33`, `sto.sy`, `sto.ss`, and the columns `riv.cond`, `drn.cond`, `ghb.cond`, `sfr.rhk` and `sfr.man`. Only
  the packages changed are written again, with flopy, at full precision, so a multiplier of one gives the plain run
  bit for bit (tested). Recharge isn't one: Basin Ledger sets it each day from the surface model.
- **MODFLOW 6 by pilot point** (built Nov 15, 2026): a parameter targeting `<package>.<array>:pp=<set>` is one pilot
  point, its location a row of `[calibration] pilot_points`' file (`name, set, layer, x, y`, in the grid's world
  coordinates). A set's values are interpolated over each layer they're on by ordinary kriging, an exponential
  covariance of the given `range` with an optional `nugget` (`calibration.kriging_weights`), in log10 where the
  set's parameters are log-transformed, and the field multiplies the array there; a layer without points is
  unchanged. Written in numpy rather than with pyEMU: the system is small and solved once per layer, and Basin
  Ledger writes its own PEST++ files, where each point is an ordinary parameter row. Tested: the weights honour
  each point and add to 1, far from all points they give the points' declustered mean; on the small model each
  point's value lands at its cell and the field is the kriged one.
- **Water users** (design 0028, B8; Dec 6, 2026): a parameter of model `user` multiplies one setting. Its target is
  `<user>:<setting>`, a key of the user's component config, or `utility:<system>:<setting>`, a key of a system's
  component config (B3) or, for a system without one, of its own `[[utilities]]` table. A setting is dotted into the
  config's tables (`classes.indoor.per_capita`); a step into a list of tables picks the one whose `name` it is
  (`customers.homes.demand`). A number is multiplied, or each number of a list (12 monthly values) [A]; a string, a
  flag or a key the config lacks is refused, as are a name the run doesn't have and a setting given twice. The
  changed config is written to the run's `users/<name>/calibrated.<ext>` (`utilities/<system>/` for a system's), in
  its own format with relative paths made absolute, and the component starts from it; a phased user's phases build
  on it, and a phase setting the same key is refused. Indoor use, an outdoor application ratio, a pond's seepage and
  a system's losses are the first targets. A user set from an applicant's data stays out of the list. A replay
  rerunning a user starts it from the same copy, and the parameters are part of the run's identity.
- A parameter for a model the example doesn't run is refused.
- A restart writes the parameters into the new run's files again (MODFLOW 6's; SWAT+'s saved state already has
  them), and matches the unbroken run bit for bit (tested).

**Observations.** `observations.csv` has a kind per row, each scored on its own time step (built Nov 16, 2026,
from a study's stage scripts):

- `flow` and `log_flow` by day at a channel. The log (floored at 0.001 m3 s-1 [A]) lets low flows count, where a
  large user shows;
- `head` by day at a named head output;
- `base_flow` by month (`YYYY-MM`), the month's mean groundwater discharge to one coupled channel or to `all` of
  them: in a two-way run each channel's net exchange from the ledger (rivers or SFR, drains and lakes), in a one-way
  run the river package's discharge (`base_flow_series`). The observed side is the gage's base flow by Eckhardt's
  filter (BFImax 0.8 [A]) with its own recession constant (`monthly_base_flow`). The filter counts a lake's slow
  release as base flow, so below lakes the target is high by that share;
- `et` by calendar year (`YYYY`), SWAT+'s ET over its land and lakes by area (`swatplus_et`; the forward model asks
  SWAT+ to print `basin_wb` and `reservoir` daily), against an independent estimate such as SSEBop (Checks before
  calibration).

A month or a year is scored only when all its days are in the run. Statistics follow the kind: NSE, KGE and percent
bias for flow and base flow, NSE on the logs, ET's mean error, percent bias and the years' correlation.

**Weights balanced by family** (built Nov 16, 2026). Left to their counts, the most numerous observations decide the
fit: a study's 1,462 days of flow outweighed its 24 months of base flow and 151 wells. `balance_weights` scales each
family's weights (flow with its log, base flow, heads, ET, or families of a study's own) so that it makes a set share
of the objective at the starting parameters, keeping the objective those families had together and the weights'
proportions within each family. A family whose starting misfit may be small by chance (ET against a satellite
estimate) can be weighted by a nominal error instead: its share is then what a miss of that size in every
observation would weigh (a study: a 10% miss in every year, a tenth of the objective). Unweighted observations stay
unweighted. `balanced` does it on an observation table from the forward model's values at the start, and
`write_observations` writes the table back for `write_pest_files`.

An example's `fetch.py` loads them into its cache, with their source and retrieval date:

- **USGS streamflow:** daily values from the National Water Information System. Each gage is matched to its
  hydrofabric flowpath or nexus through the hydrofabric's gage crosswalk.
- **USGS groundwater levels:** each well is matched to a MODFLOW 6 cell, with the layer taken from its screened depth.
  State records (in Michigan, Wellogic static water levels) are added where USGS has few wells, weighted for their
  lower quality.
- **Where a question needs them:** water quality from the Water Quality Portal, and base flow separated from gage
  records.

**Checks before calibration** (built Nov 16, 2026; `independent.py`, for any basin in the conterminous United
States). A calibration fits what it is given, so a build is checked first against estimates made apart from the
study's models and data:

- **ET against USGS SSEBop** (Senay and others 2013): annual actual ET from MODIS, about 1 km, over the basin (the
  mean of the pixels with centers inside and of those it touches, which bound a share-weighted mean), beside SWAT+'s
  ET over its land and lakes (`calibration.swatplus_et`, `annual`, `et_check`). SSEBop is itself a model, with an
  error of the order of 10-25% on annual totals in humid regions [A]: a check, or an `et` observation weighted
  loosely, not the truth. In a study it showed what the gage doesn't see: precipitation less SSEBop's ET left 320 mm
  a year against the gage's 188, the water a basin closed at its divide had no way to lose.
- **Boundary heads against USGS's national water table** (Zell and Sanford 2020, doi:10.5066/P91LFFN1): depth to water
  from a steady-state MODFLOW 6 model of the surficial aquifer, 250 m, averaged onto the model grid
  (`water_table_depth`). `boundary_check` compares a boundary's outside heads with it on the same cells, and reads
  whether the water table falls outward from the domain's edge, by side of the basin: falling outward means
  groundwater leaves on that side by the independent map. Neither is the truth (the national model ties the water
  table closely to land surface; well records cluster in valleys and many wells are screened deep); the check says
  where they disagree, for a sensitivity run.

The downloads (SSEBop's yearly files from USGS EROS; the national model's 918 MB depth-to-water archive, found by
name in its ScienceBase listing) go to a cache folder the caller names, and only when asked (`fetch=True`).
Reading them needs the `checks` extra (rasterio, pyproj, shapely). Tested on small rasters made in the tests.

**How models are calibrated.**

- **One-way coupling:** each model is calibrated on its own:
  - SWAT+ against streamflow, with low flows weighted, since low flows are where a large user shows;
  - MODFLOW 6 against heads and base flow, with SWAT+'s calibrated recharge as its input.
- **Feedback** (two-way exchange, curtailment, drawdown limits): the models are calibrated jointly.
  - The individual calibrations give the prior.
  - [PEST++ IES](https://github.com/usgs/pestpp) runs Basin Ledger's driver as the forward model,
    `python -m basinledger forward basin.toml parameters.csv observations.csv simulated.csv --run-folder runs`
    (`calibration.run_forward_model`). It applies the parameter set, runs every model in the worker's own folder,
    and writes the simulated value at every observation for PEST++ to read.
  - `calibration.write_pest_files(basin.toml, parameters.csv, observations.csv, folder)` writes the control file
    (`basin.pst`), a template of the parameter table and the instructions for the simulated values (built Nov 11,
    2026). Parameters start at their table values within their bounds, log-transformed where the table says;
    observations keep their weights, grouped by kind and site; `ies_num_reals` sets the ensemble. The files are
    checked against each other in the tests; PEST++ itself isn't run there.
  - Since Nov 16, 2026 the control file starts with the wide-prior settings a study's joint calibration needed
    (`IES_OPTIONS`): lambda tests on 12 realizations spread over the ensemble's objective (`ies_subset_how
    phi_based`), and automatic adaptive localization (`ies_autoadaloc`). With 42 realizations, 26 parameters and 6,841
    observations, random subsets of 10% judged improving steps bad against the whole ensemble's mean twice, and
    without localization the ensemble's spurious correlations drove every upgraded realization onto one extreme
    point. `options` changes or removes them.
  - **The pick** (`validate_member`): an iteration's median-parameter realization (`median_member`, the
    realization closest to the ensemble's median parameters, each scaled by its spread, in log10 where
    log-transformed), run by the forward model over the example's whole period and scored by period
    (`statistics_by_period`, e.g. calibration and validation years; a calibration may run only its own years). A
    real member, not the median vector, whose values were never run together.
  - **Restarts** (`restart`): a stopped run carried on from an iteration's ensembles, no runs repeated unless the
    model changed since (`rerun`), from a lambda sized to the objective: 100 times PEST++'s own first lambda,
    10^floor(log10(mean phi / 2n)) [A] (the study's restart from PEST++'s own collapsed; 100 times held), with the
    wide-prior settings. `restart_files` makes the files for a control file written elsewhere (pyEMU's) and returns
    the options to set.
  - PEST++ writes a log-transformed parameter at its bound as 10^log10(x), which can land a hair past it (surlag
    0.049999999 against SWAT+'s 0.05). `read_parameters` puts a value within 1e-6 of a bound on it
    (`on_bounds`); further out is refused.
  - **Reading the ensemble after each iteration** (`diagnose`, `basinledger diagnose MASTER CASE parameters.csv`):
    each parameter's median, its shares of realizations at each bound and its spread against the prior's (in log10
    where log-transformed); flagged when half the realizations sit at one bound (pinned) or the spread fell below a
    tenth of the prior's (collapsed) [A: both thresholds], and the ensemble as collapsed when every spread did. A
    study's lesson: pinned parameters and a collapsed spread are first a sign of a build or structure error (a basin
    closed at its divide could only lose water as ET, and its fit pushed four parameters to bounds), and only then of
    a range to widen. The command exits with 1 when the last iteration has a flag, so it can stop a script.
  - The adjustable parameters are those the feedback touches: streambed conductance, aquifer hydraulic conductivity
    and specific yield near streams, and SWAT+'s percolation and channel parameters.
  - IES gives an ensemble, so results can carry its spread.
- **Shared machines:** calibration runs are parallel, and are held to the cores that are free.

**The order, for an example with SWAT+ and MODFLOW 6** (Andrew, November 5, 2026; Plaster Creek first; a guide with
the reasons and the functions for each step, from a study that ran it: calibration-guide.md):

1. **SWAT+ alone,** against streamflow: land, soil and channel parameters. SWAT+'s own aquifer parameters (alpha_bf,
   delay) are a stand-in that the coupled run replaces.
2. **MODFLOW 6 alone,** one-way under SWAT+'s recharge, against heads and separated base flow: streambed
   conductance, specific yield and storage, and K multipliers.
3. **Linked both ways,** with MODFLOW 6 supplying base flow. A joint PEST++ IES pass on the parameters the feedback
   touches, against low flows, heads and base flow together.

Recharge comes from SWAT+, because SWAT+ carries water quality. Where a calibrated NextGen run exists, it is a
comparison, a check on the National Water Model's frame, not the source of recharge. Until an example's SWAT+
project exists, stage 2 may be prepared against NextGen's recharge, flagged as an interim forcing.

**The record.** Each example keeps `calibration/` beside its config, named in `basin.toml` as
`[calibration] record = "calibration/record.toml"`. A record gives a status per model (`[models.nextgen]`,
`[models.modflow6]`, ...) with what it was calibrated to (`target`). An example is calibrated only if every hydrologic
model it runs is. Water users' settings come from assumptions or applicant data and are reported as such, never as
calibrated. The record holds:

- `record.toml`:
  - status (`calibrated` or `screening`) and the date;
  - the calibration and validation periods;
  - model versions and the hydrofabric version;
  - what was calibrated (separately or jointly) and the objective;
  - statistics by site, for calibration and validation. For streamflow: NSE, KGE, percent bias and a low-flow
    statistic. For heads: mean error, RMSE and RMSE over the range of observed heads. Each is judged against
    published criteria (Moriasi et al., 2015).
- `parameters.csv`: the final values, or the ensemble.
- `observations.csv`: every site used (id, source, period, weight) and the hydrofabric id or cell it was matched to.

**Screening runs.** An example with no record, or with a record whose status isn't `calibrated`, is a screening run.
The driver reports its status (`Basin.status`), and every table and figure it writes carries it. A screening run can
show how the engine and the scenarios work. It is never a study result. The synthetic example is a screening run.

## Scenarios from a shared warm-up

A study runs a baseline and several scenarios (no user; the user as proposed; with curtailment; dry cooling; another
source). All of them start from one warm-up:

- **SWAT+:** `branch()` copies the paused SWAT+ process with fork (Mac, Linux), and `save_state()` writes it to a
  folder (any platform). Both are exact (swatplus-bmi's tests).
- **MODFLOW 6:** its state is its heads, plus the storages of advanced packages (MAW, UZF; SFR with its storage
  option, which the exchange refuses) if used. SFR without storage holds no water from day to day.
  At the end of the warm-up the driver saves heads (`X`), and each lake's stage (LAK `XNEWPAK`) and multi-aquifer
  well's head and wellbore storage head (MAW `HEAD`, `XSTO`) beside them, set back before the first day (built Nov
  15, 2026: a model's own pond and an idle farm well restart to the last digit, 1.47 m off without; a coupled UZF's
  waves, built Dec 6, below; CSUB and a UZF left as the model's still start from their files, and the start-up says
  so). Each scenario starts a new MODFLOW 6 simulation covering
  only the days left: the example's builder is called for them, or a copied model is cut to them
  (`remaining_simulation`, `timesteps.remaining_days`, built Nov 14, 2026): its steps rewritten to days first, the
  periods already over left out, the one the restart falls in shortened, every input file's period blocks renumbered
  (the block in effect that day becoming period 1), and its time series and time-array series moved back by the
  days run. The files are changed as text, so nothing else in them is rewritten or rounded. The saved heads are then
  put straight into memory after initialize, not into the IC file, which would round them. Restarted runs match the
  unbroken run bit for bit (built and tested, a copied model of monthly periods included). Advanced packages (MAW,
  LAK, and UZF through `[recharge.uzf]`) have their own state saved; SFR with storage would need its own.
- **Water users:** a component's state, if any, is saved through `get_state`/`set_state` where the component offers
  them (CSDMS bmi PR #112). `CoolingWaterBmi` keeps no state between hours.
- **Weather:** SWAT+'s gage records are part of its state, so a case keeps the warm-up's weather up to its restart
  and writes its own (`[weather]`) from the first day SWAT+ hasn't read.
- **Driver:** the ledger, the series, the rules' memory and the exchange due are saved with the rest
  (`Basin.save`, `Basin(..., restart=...)`, `--save-at`/`--restart` on the command line). The users are stepped
  forward to the restart day, which reproduces a deterministic component exactly.

Scenarios then run in parallel, each in its own process. `branch()` (fork) isn't used by the driver yet, because
libmf6 lives in the driver's process. A branch would need MODFLOW 6 restarted from heads in the child process.

## Scenarios across an ensemble (built Nov 16, 2026; released in 0.36.0)

A calibration by PEST++ IES ends with an ensemble of parameter sets that fit the data about equally well. A study's
answer (how much a well takes from a reach in summer) is then given across it, as paired differences
(`ensemble.py`, from a study's uncertainty script): every realization runs its own warm-up with its parameters
(`scenarios.warm_up(..., parameters=)`), then every case from it, and each case's metrics are taken less the base
case's of the same realization. Errors the two runs share (the forcing, the structure, most of the parameters'
error) mostly cancel in the change, so the change is far better constrained than the flow itself: in the study, the
summer flow spread 2.3 to 5.7 times the well's depletion across the same 24 realizations, while the depletion's 5-95%
range was 4.0-5.5% of the flow.

- `members_from_ensemble(<case>.<i>.par.csv, parameters.csv)`: each realization as a parameter set;
- `run_ensemble(cfg, members, cases, warm_days, metrics, folder, workers)`: `cases` maps a name to a `Case` (users
  or not, and a change to a copy of the config), the base first; `metrics(case, run_folder)` returns a case's
  numbers from its outputs. Each realization runs in its own process (libmf6 lives in the process that runs it), its
  record written as it finishes and read instead of run again, its run folders deleted once measured;
- `paired_summary(records)`: each change's median, 5-95% range, min and max, the share of realizations agreeing with
  the median's sign, and the base metric's own spread beside it.

What it leaves out: the structure and the forcing, which every realization shares, and an ensemble that converged,
which understates the spread (`calibration.diagnose` says whether it collapsed).

## Scenarios of water users, and what each one does to the basin (designed and built Nov 25, 2026, for the Virginia study)

Basin Ledger exists to model and investigate the basin-scale effects of individual and multiple water users. The
Virginia study (the Rappahannock above Fredericksburg) has the basin's existing water use as 25 systems and about 80
users. Its scenarios add the proposed data centers to that system: Culpeper's technology zone, Remington and
Wilderness Crossing, each in phases. It reports each campus's effect and their combined effect. The warm-up scenarios
above change the weather. These change users. Andrew asked for them on Nov 25, 2026.

**A scenario is a set of changes to users, on top of the existing system.** The baseline is the example as it is:
its users, systems and rules. A scenario says what it adds and changes. A set of scenarios is one TOML file beside
the example (`scenarios.py`, `basinledger scenarios <file>`):

    name = "data-centers"
    example = "basin.toml"                 # the existing system, the baseline
    # folder = "../runs/data-centers"      # default: the example's run folder, then the set's name

    [warm_up]
    days = 5479                            # the cases carry on from the end of these days
    users = true                           # the existing users run in the warm-up (default)

    [run]
    days = 0                               # the run's days in all, warm-up included (0: the example's)
    workers = 4                            # cases at once, each in its own process
    nice = 10                              # each worker's niceness (default 10; POSIX, not Windows)
    checkpoint_days = 365                  # a case saves its state this often; a stopped case resumes there (0: never)

    [compare]
    channels = ["cha045", "cha112"]        # flow out of these channels
    heads = [{name = "tz_well", cell = [0, 120, 88]}]
    # from = "2027-01-01"                  # the period compared (default: the warm-up's end to the run's end)
    # to = "2045-12-31"
    low_flow = {days = 7, return_period = 10, year_start = "04-01"}   # the default: 7Q10, climatic years from April 1
    exceedance = [0.10, 0.50, 0.90, 0.95, 0.99]                       # flow duration points (the default)
    units = "SI"                           # or "US": cfs, ft, million gallons

    [[scenario]]
    name = "culpeper"
    description = "The technology zone's campuses, on the town's system"

      [[scenario.users]]                   # added: a [[users]] table as in the example
      name = "culpeper_tz1"
      component = "waterledger_models.datacenter.bmi:CoolingWaterBmi"
      config = "users/culpeper_tz1.yaml"
      withdrawal = "utility:culpeper"      # a customer of an existing system
      return = "utility:culpeper"
      forcing = {source = "swatplus", station = "sta012"}
      phases = [{from = "2027-01-01", mw = 60}, {from = "2030-01-01", mw = 300}]

      [[scenario.scale]]                   # an existing user or system, scaled
      utility = "culpeper"                 # or user = "<name>"
      multiplier = 1.15                    # from the scenario's start; or from = "<date>"; or phases = [...]
      # customers = ["homes"]              # a system's classes only (default: all of them)

    [[scenario]]
    name = "remington"
    remove = ["user:old_quarry"]           # an existing user or system, scaled to zero from the scenario's start

      [[scenario.users]]                   # a user with its own source
      name = "remington_dc"
      withdrawal = "well:rem1"
      ...

      [[scenario.wells]]                   # its well: a [[wells]] table, added to every case's model
      name = "rem1"
      cell = [0, 64, 40]
      add = true

      [[scenario.utilities]]               # a system's sources changed: the keys given replace the example's
      name = "fauquier"
      sources = [{route = "swat:place_of_use:rem_intake", priority = 1, capacity = 0.05}, {route = "well:rem1", priority = 2}]

    [[combination]]                        # the scenarios together, compared with each alone
    name = "all"
    scenarios = ["culpeper", "remington", "wilderness"]

What a scenario may hold:

- `users`: users added, `[[users]]` tables (their paths relative to the set's file). A user is a customer of a
  system (`utility:<name>`) or has its own source: a well, an intake on a channel or reservoir
  (`swat:place_of_use:<name>`), or reuse (a system of its own whose source is `effluent:<system>`).
- `wells`, `ground`, `places_of_use`, `point_sources`: the models' new parts, as in the example. A restart carries on
  the same models, so these are added to every case and to the warm-up, at zero where a case doesn't use them. The
  baseline has them too, and nothing reaches them.
- `utilities`: a name the example doesn't have adds a system. A name it has changes that system: the keys given
  replace its own (`sources`, `shares`, `losses`, `leaks`, `customers`, `outfall`). New `sources` drop a dated
  `shares` table unless the scenario gives one. A change of shares or priority is a change of `sources`.
- `scale`: `{user = ... or utility = ..., multiplier}`, from the scenario's start, from `from`, or by `phases`. A
  user's water, mass and power scale (below). A system's customers' demand scales, all classes or the ones named.
  Its users scale only when they are named themselves.
- `remove`: `"user:<name>"` or `"utility:<name>"`, scaled to zero from the scenario's start. A user is kept and
  stepped, not deleted, so whatever it held overnight at the warm-up's end still leaves the next day, and the ledger
  closes. A system removed keeps its sources and plant, which carry yesterday's water out and then sit at zero. Its
  users must be removed with it, or the start refuses.
- `rules`: `[[rules]]` tables added (a curtailment on a new user).

A combination's changes are its scenarios' together. Two scenarios that change the same user or system in the
combination are refused, as is a name added twice.

**Phased growth.** A user's size follows a dated schedule:

    phases = [{from = "2027-01-01", mw = 60}, {from = "2030-01-01", mw = 300, config = {design = "hybrid"}}]

Each phase starts on its date and lasts until the next. Before the first, the user is off. A phase may give:

- `mw`: the IT capacity, CoolingWaterBmi's `it_capacity_mw`;
- `config`: any keys of the component's config for the phase (`mw = 60` is `config = {it_capacity_mw = 60}`);
- `multiplier`: a factor on everything the user takes, returns and uses (default 1).

A phase without `mw` or `config` keeps the config before it. CoolingWaterBmi takes its capacity only at initialize,
and its interface isn't Basin Ledger's to change. So a phased user is one component per distinct config, each built
from the user's config file with the phase's keys put in (written to the run's `users/<name>/`, in the file's own
format). They are all stepped together from the run's start, with the same weather, and each is dropped once its last
phase has passed. Every phase is therefore exactly the component at that size, whatever state or calendar it keeps.
The active phase gets the limits and dry mode from the rules; the others run without them, and no one reads them.
The user is routed as one user, and its accounts are one user's. A schedule of multipliers alone uses one component
built from the file as given. A ReportedUser grows that way. A multiplier is put on each step, before the day's
sum, so a power of two scales the day to the bit, and any other to the sum's rounding (1e-15).

The multiplier scales the outputs whose units are a volume, a volume flux, a mass flux or a power. A temperature isn't
scaled, and neither is a running total of time (CoolingWaterBmi's hours with heat not removed), which counts the
active phase's hours. A withdrawal limit reaches the component divided by the multiplier, so the limit binds on what
the user takes. The user's balance holds step by step, since every term of it is multiplied together. A
`scale` on a user with phases of its own multiplies the two schedules.

**Modes.** Each user's mode (design 0028, decision 2: replay, constrained or free), as its component's `get_mode`
gives it, is kept with the run in summary.json (`modes`; a system's component under `utility:<name>`). A case whose
mode for a user it shares with the baseline differs from the baseline's is refused at the comparison (B11), so a
difference is never a change of mode. A user with no mode given (a component without `get_mode`, or one the case
replays from the base's record) and a run from before modes were kept are taken as they are [A].

**A constrained user's standalone pass** (design 0028, B20; Dec 6, 2026). In `constrained` mode a component scales
its model's day by the record's period total over the model's own, and the model's comes from a run of the component
alone on the study's weather. So a user (or a system's component, B3) whose config says `mode = "constrained"` and
gives no `model_totals` is first run on its own at start-up, in free mode, from the run's start for the run's days,
with the weather and constant inputs Basin Ledger sets on it and nothing else (no limit, restriction, in-record
customers or delivered water, as waterledger-models' `standalone_totals`). Its withdrawal is added up by its record's
periods (`record_granularity`: day, month or year [A: month]), whole periods only [A], and the config is written again
with `model_totals` (`users/<name>/constrained.<ext>`; the free copy beside it, `standalone.<ext>`) for the user to
start from. A run needs nothing precomputed, and one forcing drives both passes. A component that reports its outdoor
water (`water_user_outdoor_water__withdrawal_volume_flux`, m3 s-1 in production terms) has it added up by the same
periods beside, `model_outdoor_totals`, for a constrained mode that puts a period's difference from the record on
outdoor water first (Andrew, Dec 7, 2026); one that doesn't is written nothing more. Given `model_totals` are used as
they are. A phased user without them is refused, and a replay doesn't run the pass: it needs the totals in the config [A].

**What is compared.** Every case is the baseline with the changes, run from one warm-up through the same weather.
Over the compared period, each case against the baseline:

- **Flow** at each channel in `[compare]`: the daily change, and the change in these statistics. The mean. The
  flow exceeded 10, 50, 90, 95 and 99% of days, from the flow duration curve. The lowest 7-day mean flow in the
  period. The mean of each climatic year's lowest 7-day mean, and the 7Q10: the lowest 7-day mean expected once in
  10 years, by log-Pearson type III on the complete climatic years' minima (USGS practice; the frequency factor by
  Wilson and Hilferty's approximation, the skew the sample's), with the number of years beside it. A 7Q10 from fewer
  than 10 years extrapolates, and the table says how many it had; below 3 it is left out. If a year's minimum is zero,
  log-Pearson can't be fitted, so the empirical quantile (Weibull plotting positions) is given instead, marked. Each
  case's flow duration curve is a table of its own.
- **Heads** at each cell in `[compare]`: the daily change; the change in the mean; the largest drawdown and its
  date; the change on the last day.
- **Capture** of the case's extra pumping (`analysis.capture`, every well's pumping, a system's included): from
  storage, streams, the boundary, recharge, the soil and returns to the ground, and the residual, which is zero.
- **Use:** each user the case adds or changes, its withdrawal, delivery, shortfall, consumption and return, and its
  energy, as totals and mean rates. Each system's production by source, its unmet demand and its outfall: how a new
  customer's water is found and where its wastewater goes.

**Do effects add up?** Each scenario runs alone, and each combination runs its scenarios together. For any
statistic m, a case's effect is E(case) = m(case) - m(baseline). A combination's interaction is

    I = E(together) - (E(first alone) + E(second alone) + ...)

It is zero when the users don't affect each other: their cones of depression don't overlap, a shared source doesn't
run short, a stream doesn't go dry, a rule doesn't fire. The table gives each scenario's effect, their sum, the
effect together, and I, both as a value and as a share of the effect together. For the daily flow and heads it also
gives the share of the combination's daily change that isn't the sum of the parts (the sum of |I| over the sum of
|E|) and the largest |I| on a day. The users' own water adds exactly when nothing feeds back on them (no rule, and no
limited source), and the test holds it to the last bit.

**The runner.** `basinledger scenarios data-centers.toml [--workers 4] [--cases culpeper,all] [--fresh]
[--tables]` runs the
warm-up once, then the baseline, each scenario and each combination, in parallel processes (spawned, one case per
process, since libmf6 and SWAT+ hold one model a process), each at the worker's niceness. Then it writes the tables.
It is restartable. The warm-up and each case record a fingerprint when done: the example's file, its parameter file,
the set's model parts and comparison points, and the case's own changes and the contents of its users' config files.
A case whose fingerprint matches is not run again. A case stopped part way resumes from its last checkpoint. Adding a
scenario runs only the new scenario. Adding a well or a head to compare changes every case's models, so everything
runs again, and the runner says why. `--fresh` runs everything. A model file the example reads that changes under
the same names isn't seen: use `--fresh`. `--tables` writes the tables again from the cases already run. One case's
failure doesn't stop the others. It is listed in `status.json`, and the runner exits with an error after the
tables.

The set's folder holds `warm_up/` (its run and `state/`), `cases/<case>/` (each run's outputs), `checkpoints/` and
`tables/`:

- `flow.csv`, `flow_duration.csv`, `heads.csv`, `capture.csv`, `use.csv`, `systems.csv`, `interaction.csv`: one row
  per case and point (or user, or system), the baseline's value, the case's and the change, in the units named in
  each column's header.
- `daily_flow.csv`, `daily_heads.csv`: each day, the baseline and each case's change.
- `tables.md`: the main tables, rounded, for a paper; a screening example says so at the top.

**Operating rules for systems and reservoirs (designed and built Nov 25, 2026; Andrew approved adding them that
day).** The study's scenarios also need the basin's operations:

- **Pumped storage.** Motts Run Reservoir (res28) and Lake Mooney (res26) are filled from the river. Hunting Run
  (res27) pumps from the Rapidan at high flow and releases back at low flow, so the intake downstream can keep
  pumping. The refill isn't reported, so the study now pumps each month's draw from the river [A].
- **Drought restrictions** on the systems.

These are rules (`rules.py`) acting on two new things: transfers, and a system's customer classes.

**A transfer** moves water from a withdrawal route to a return route, at the rate the rules set each day (0 when no
rule acts). It is accounting, as a system is:

    [swatplus]
    places_of_use = [{name = "hunting_pump", channel = "cha40"}, {name = "hunting_out", reservoir = "res27"}]
    point_sources = [{name = "hunting_in", reservoir = "res27"}, {name = "hunting_back", channel = "cha40"}]

    [[transfers]]
    name = "hunting_fill"
    from = "swat:place_of_use:hunting_pump"   # a SWAT+ intake on a channel or a reservoir
    to = "swat:point_source:hunting_in"       # a point source into a reservoir or a channel (or outfall:, offsite:)
    capacity = 0.6                            # m3 s-1, the pump's

A point source may now go into a reservoir (`{name, reservoir}`): SWAT+'s recall object is routed to it, and the
reservoir takes it with its other inflow. A transfer's withdrawal is known only after SWAT+'s day, and a point
source is set before it. So the water delivered today goes into `to` tomorrow, as an intake user's return does. It
is held overnight and carried by a restart. A transfer on a shared intake gets its part of what the intake delivered.
A transfer may also take from a well (`from = "well:<name>"`, design 0028, B9; Dec 6, 2026): a lake augmentation
well pumping groundwater into the lake's reservoir, at the rate a `lake_level` rule sets. What the well pumped is
known after MODFLOW 6's day and goes into `to` the next day, held overnight the same way; a well on a package that
pumps less than asked (B4) delivers less, and the transfer books the shortfall. So the loop through the lake and the
aquifer (lake water drawn back round by the well) is the coupled models'. Not built [A]: a well transfer with
transport or salt (its water's mass into the lake), and one with MODFLOW 6 at its own steps.
The ledger books, under `transfer:<name>:`:

- `requested` = `delivered` + `shortfall`;
- `delivered` = `sent` + `held_gain` (what went in today is yesterday's delivery).

Each route's own pairs hold as before.

**A transfer's mass (built Nov 25, 2026, the same night, for the study's water quality runs).** A transfer's water
carries the intake's concentration of each species salt or SWAT+ carries. The concentrations come from the systems'
sources (Mass through the human-system routes, part 2):

- for chloride and weathering's ions, salt's channel or reservoir, which takes the withdrawal out at that
  concentration;
- for nitrate and soluble P, SWAT+'s outflow concentration of the channel [A];
- a reservoir's nitrate and P aren't readable through swatplus-bmi, so a release from one states them
  (`concentration = {<species> = kg m-3}` on the transfer [A], which may also state any other species). The start-up
  refuses a transfer without them.

The mass is held overnight with the water and goes in with it the next day:

- into salt's water body at the point source, reported as a system's outfall is;
- or as SWAT+'s point source load (`point-source_water_<x>__mass_flow_rate`), with the systems' and the users';
- or, to `outfall:` or `offsite:`, it leaves.

A transfer's water is its part of what SWAT+ withdrew, not capped at what it asked, so salt's water body loses
exactly the mass the transfer carries. Booked under `transfer:<name>:<species>:`: `concentration`, and
`delivered:kg` = `sent:kg` + `held_gain:kg`. A restart carries the held mass.

A replay record holds the transfers' water lines, what the rules did. A replay enters them again and works out
their mass from the replay's concentrations. The record also holds each day's restriction cuts, and the replay puts
them on the systems' classes before it plans them again. A record made before this is refused for a config with
transfers or restrictions: make a new one. A transfer's stated concentration is part of the flow's identity, so a
replay can't change it.

**The rules,** each read at the pause from yesterday's flows and the reservoirs' volumes:

    [[rules]]
    kind = "pumped_storage"
    transfer = "hunting_fill"
    channel = "cha40"                 # the river pumped
    above = 2.0                       # m3 s-1: only the flow above this is pumped
    reservoir = "res27"
    below = 1.0                       # fill up to this share of the reservoir's normal pool
    # pool = 1.2e6                    # m3; default SWAT+'s principal spillway volume (hydrology.res vol_ps, ha-m)

    [[rules]]
    kind = "release"
    transfer = "hunting_release"      # from the reservoir's intake to a point source on the channel
    channel = "cha52"                 # the channel kept up (the downstream intake's)
    below = 1.0                       # m3 s-1: release up to its deficit below this
    reservoir = "res27"
    keep = 0.3                        # never below this share of the pool (optional)

    [[rules]]
    kind = "restriction"
    utility = "culpeper"
    stages = [{when = {channel = "cha12", below = 1.5}, cut = {outdoor = 0.5}},
              {when = {reservoir = "res30", below = 0.6}, cut = {outdoor = 1.0, indoor = 0.1}}]

- **`pumped_storage`** sets the rate when the river is above `above` and the reservoir below `below` x pool. The
  rate is the smallest of the capacity, the river's flow above the threshold, and the room left to the target
  volume over a day.
- **`release`** sets the rate when the channel is below `below`. The rate is the smallest of the capacity, the
  channel's deficit, and what the reservoir holds above `keep` x pool over a day.

  Both read the river as the flow above the intakes on it (since Dec 11, 2026): the channel's outflow yesterday plus
  what its places of use took, so a pump doesn't see its own draw as the river falling.

  The released water reaches the channel the day after it leaves the reservoir, so the release answers the day
  before yesterday's low flow.
- **`restriction`** cuts a system's customer classes by share. Each day the last stage whose trigger held yesterday
  applies: a channel's flow below a threshold, or a reservoir below a share of its pool. A class asks for its demand
  times (1 - cut). The ledger books it as a restriction, not a shortfall, under `utility:<name>:`:
  - `wanted:<class>` = `demand:<class>` + `restricted:<class>`;
  - `restricted`, the day's total.

  `unmet` stays what the sources didn't deliver. A user on the system isn't cut: its withdrawal is its component's,
  and curtailment and dry mode act on it. The stages have no hysteresis yet: a stage ends the day after its trigger
  stops.

- **`lake_level`** (design 0028, B6; Dec 6, 2026) holds a coupled lake's level, as a lake augmentation well's permit
  does (asked for the Dowagiac study's augmented lakes): it runs a transfer (a well into the lake, B9) once the
  lake's stage falls below `on_below` (m), and keeps it on until the stage is back at `off_above` (m, default
  `on_below`): a band, kept between days in the rules' memory. Optional: `rate` (m3 s-1, default the transfer's
  capacity, never above it), a `season` (`["MM-DD", "MM-DD"]`, both days in; it may run over the new year) and
  `vetoes` (`[{channel, below}]`: no pumping the day after any of those channels' flow was below its threshold).
  The stage is the lake's at the end of yesterday, its reservoir's volume on LAK's curve (`[[lakes]]`); a reservoir
  without a LAK lake has no stage, and is refused [A].

**Intakes at low flow (designed and built Dec 11, 2026, for the Rappahannock study's Motts Run intake;
docs/design/flow-by-and-storage.md).** Three rules for water drawn from rivers and storage, each booked daily and
held by the ledger's pairs:

    [[rules]]
    kind = "flow_by"                  # a permit's minimum instream flow
    name = "motts_run"
    minimum = 0.7                     # m3 s-1; or 12 monthly values; or {share = 0.3, of = <mean annual flow>}
    routes = [{route = "swat:place_of_use:motts_intake"},                        # senior first
              {route = "swat:place_of_use:motts_fill", minimum = 2.0}]         # a junior's own, higher minimum
    # forecast = "recession"          # or "persistence"
    # variances = [{from = "2002-08-01", to = "2002-10-31", minimum = 0.3}]    # a declared drought's

    [[utilities.sources]]             # a system's source the flow-by holds back moves to its fallback
    route = "swat:place_of_use:motts_intake"
    share = 0.8
    fallback = "swat:place_of_use:motts_res"
    [[utilities.sources]]
    route = "swat:place_of_use:motts_res"
    share = 0.2
    floor = 0.3                       # never below 0.3 x pool (or {m3 = ...})

    [[rules]]
    kind = "release"                  # storage released for the intake below, sized to its shortfall
    transfer = "hunting_support"      # with timing = "same_day" on the transfer
    support = "motts_run"
    margin = 0.1
    reservoir = "res27"
    keep = 0.2

- **`flow_by`** caps each route at the forecast flow above the intake less the minimum, and a junior route at what
  is left after the senior's draw and above its own minimum. The forecast is made at the pause from yesterday's flow
  (recession by default: the last day's fall carried on, never a rise). The cap acts on whatever draws through the
  route: a system's source, a transfer, or a user that takes a withdrawal limit (a `ReportedUser` now reports what
  it couldn't draw as unmet). One party per route. Booked under `flowby:<name>:`: `wanted:<route>` = `drawn` +
  `held_back` + `short`; the day's `forecast`, `minimum`, `allowance`; and `below_minimum`, how far the draws took
  the channel under its minimum because the forecast was wrong. `rule:<name>:active` is a day something was held
  back.
- **A source's `fallback` and `floor`.** What the flow-by holds back of a share source is asked of its fallback, up
  to what the fallback's own cap allows; a reservoir intake's floor caps it at what the reservoir held above the
  floor at the end of yesterday, over a day. Booked under `utility:<name>:source:<route>:`: `wanted`, `held_back`
  = `fallback` + `not_moved`, and `above_floor`; `unasked` (what no source could be asked) + `sources_short` =
  `shortfall`.
- **`release` with `support`** sizes the release to the flow-by's need: (1 + `margin`) x (minimum + the senior's
  wanted draw - the natural flow), the natural flow being the flow above the intake less yesterday's release; the
  flow-by counts today's release in its forecast. With `timing = "same_day"` the transfer's water goes into the
  channel the day it is set, taken from the reservoir's intake that day; what the intake couldn't give is owed and
  asked again the next day (`requested` = `sent` + `owed_before`; `requested` = `delivered` + `owed`). A run ending
  with more owed than its largest day's send plus 1% (`owed_tolerance`) of what it sent is refused. Not with
  transport or salt, nor from a well.

Restarts carry the rules' memory, what is held and owed, bit for bit; a replay record holds the sources' caps (an
older record is refused for a config with them). Not built: off-stream storage outside SWAT+, several parties on
one route, a flow-by on a well. Tested in `tests/test_flow_by.py` on Osu_1hru with a reservoir below its channel.

What a rule reads (B6) adds, for a study's own rules: `state.stage(lake, rule)`, a `[[lakes]]` lake's stage;
`state.soil_water(hru, rule)`, an HRU's soil water above the wilting point (m, the profile); and
`state.soil_temperature(hru, rule, layer=1)` (C), all at the end of yesterday, read from SWAT+ once a day. A user's
component may take its fields' soil as inputs: `soil = {hrus = [...]}` (weighted alike) or `{land = "<name>"}` (a
`[[land]]` entry's HRUs and weights) sets `soil_water__depth` (m above the wilting point), its field capacity
`soil_water__field_capacity_depth` (m, the same) and `soil_top_layer__temperature` (C) [A: names], each the
weighted mean at the end of yesterday, for a land application window (no spraying on frozen or saturated ground). A
user with soil inputs isn't rerun in a replay [A].

When several rules set one transfer's rate, the smallest wins. When several cut one class, the largest cut wins. A
scenario may add transfers (`[[scenario.transfers]]`) and rules. Their intakes and point sources go into every case,
as wells do.

**What the study supplies.** Each campus as a user: its CoolingWaterBmi config (design, plant, parameters), its
phases from the tracker records (date and MW), its weather station, and its source and return: the system it joins,
or its own well, intake or reuse. Wells and intakes need their cells and channels. The channels and cells to report.
The warm-up's length. The compared period's dates, which are on the run's calendar: a build-out in 2027 to 2035 run on
past weather sets the phases on the past dates that stand for those years.

Built and tested on the synthetic example (`tests/test_user_scenarios.py`). A phased user matches the component
built at each phase's size, every day, to the bit. One user added alone and with a second, and together, with the
interaction. Every case's ledger closes every day, and the capture's residual is zero. The runner skips what is done
and resumes what isn't. The operating rules are tested by construction and on Osu_1hru with a reservoir below its
channel. A pump fills the reservoir at high flow, and its inflow is the channel's and the pump's. A release keeps
the channel up at low flow, never below its keep. A town's outdoor and indoor use is cut in two stages, booked apart
from a shortfall. A restart matches, bit for bit.

## Placing water users (asked Dec 2, 2026; designed and built Dec 2)

Andrew (Dec 2): "do we have the tools to 'drop a data center' somewhere. We will want to do this programmatically
since there will be lots of them." A study's scenarios may place dozens to hundreds of users: one campus moved across
many locations, or new ones placed by a siting rule. Placing is mechanics, for any water user type (a data center, a
battery plant, a bottling plant, a subdivision) on whatever models the run has. What kind of user it is lives in its
component and the component's config; which users go where, and every number that sizes them, live in a study's
tables.

**What existed.** Everything a placed user runs on: users with dated phases; wells over several cells; returns to the
ground; intakes and point sources; water systems, with reuse from `effluent:<system>`; nodes of a SWMM site
(`swmm:<site>:<node>`); the scenario runner; a nested SWMM site whose footprint hands HRU land from SWAT+ to SWMM.
What was missing was the step from "a user here" to those tables: the cells, the channel, the HRUs' land, and a
reason when it can't be done.

**The record** (`placement.record`, a row of a CSV or a GeoJSON feature): a name; a point or a polygon in any CRS, or
none for a user placed by its routes alone; its `component` and `config`; `online` or `phases` (Basin Ledger's
phases, passed as given: what a phase sizes is the component's business); `supply` (`wells`, `intake`,
`intake:<channel>`, `intake:res:<reservoir>`, `reuse:<system>`, or any route); `return` (`sewer`, `stream`,
`stream:<channel>`, `ground`, or any route); a footprint (the polygon, or `area_m2` around a point, or `hrus` stated);
`intake_at`, `return_at`; land (`impervious`, `detention_m3`, `release_m3s`, `storm_to`); `station`; `group`; and any
placement rule for that row alone. The table's columns are Basin Ledger's; nothing in them is a user type's.

**Fits the run's models** (`placement.Context`, from the run's config): wells and a return to the ground need MODFLOW
6; an intake, a stream return and a footprint's HRUs need SWAT+; a `swmm:<site>:<node>` route needs that site and node;
snapping to the nearest channel needs the exchange map's stream cells. A record asking for a model the run lacks is
refused by the model's name, before any case is written, and Basin Ledger's start-up refuses the same again. Tested on
the synthetic runs: SWAT+ with MODFLOW 6, MODFLOW 6 alone, a SWMM site alone, a site over MODFLOW 6, and users on
ledger-only routes.

**Placing** (`placement.place`):

- *Footprint:* the polygon, or a circle of `area_m2` around a point [A]. Each column's share under it comes from
  flopy's GridIntersect, and each HRU's land under it is the HRU's land in each cell times the cell's share, taking an
  HRU's land as spread evenly over its part of a cell [A], held to the footprint's area. The error is in the
  footprint's edge cells only. A record may state its HRUs' land instead (`hrus`).
- *Wells:* `well_count` cells active in `well_layer` (an index, or the top or bottom active layer), with centers under
  the footprint or within `well_reach_m` of the site, not a stream or lake cell, at least `well_setback_m` from a
  stream cell's center and `well_spacing_m` from each other. The first is nearest the site's middle, and each next the
  farthest from those already taken, so the field spreads over what qualifies. Rates split by `well_weights`, or
  equally [A]. One `[[wells]]` entry over the cells, so the user's route is one `well:<name>`.
- *Intake and stream return:* the channel of the stream cell nearest the site's middle (or `intake_at`, `return_at`),
  within `intake_reach_m`, or the channel or reservoir named. The exchange map is the geometry: what the coupled run
  uses, so a snapped channel is one the run exchanges with.
- *Reuse:* a system of its own (`<name>_reuse`) whose source is `effluent:<system>`, up to `reuse_capacity`, then its
  own wells, an intake or a route as `backup`; `sewer` returns to the plant it takes from.
- *Ground:* a `[[ground]]` entry over the footprint's cells (or the point's cell), top active layer, by area.
- *Weather:* the station of the HRU with the most land under the footprint, unless the record names one.
- *A pond's water:* `swmm:<site>:<unit>` as the supply draws from a storage unit a site lists in `withdrawals`, or
  `swmm:<name>:ST1` from the record's own land's pond (with `detention_m3` and the land settings'
  `withdraw_min_depth_m`).

**Refused, with the reason:** too few cells for the wells (and how many failed which test); a footprint more than 1%
outside the grid or over inactive columns; more than `lake_tolerance` of it on a lake's cells; land under it that no
HRU covers (a reservoir's water, a channel, outside SWAT+'s project); no stream within reach; a sewer return with no
system; a route to a system, site or node the run doesn't have; two users sharing land in one scenario. `place_all`
returns the refusals beside the placements, so one bad row doesn't stop the rest. The rules' defaults (one well, the
top layer, no setback, 1 km, 2 km, 5%) are placeholders a study replaces.

**Bulk** (`read_table`, `place_all`, `scenario_set`, `write_set`; `basinledger place`): one scenario per record, per
`group`, or all in one, with the set's warm-up, run and comparison points, written as TOML the runner reads.

**Land: two options weighed.**

- *(a) A nested SWMM site per user* from a template, with the existing footprint hand-off. Runoff from roofs and paving
  at SWMM's minutes, detention explicit, outfall loads and heat already carried into SWAT+'s point sources, restarts
  built, and no new SWAT+ objects: the HRUs keep their calibration to the byte. It works with or without SWAT+.
- *(b) A dated land-use change on SWAT+'s HRUs* (`lu_change` in a decision table). SWAT+ changes a whole HRU, so a
  footprint on part of several HRUs needs each split in the run's copy: new HRUs in hru.con, hru-data.hru, the routing
  and landscape units, object.cnt and the recharge map, and calibration parameters set by HRU range would miss the new
  ones silently. Daily curve numbers can't show what detention does within a storm. It needs SWAT+.

**Chosen: (a), with only the impervious share handed to SWMM** [A] (`land.py`). SWMM without an aquifer has no soil
evaporation, so pervious ground handed to it would send all its infiltration to MODFLOW 6 as recharge, an upper bound
well above what grass or woods recharge. Impervious ground has none to lose. The template is one fully impervious
subcatchment, to a detention pond when the record gives `detention_m3` and `release_m3s` (the pond holds the volume at
`pond_depth_m`; a bottom orifice releases the rate when full; a weir passes what is more), straight to its outfall
when it doesn't. The rest of the footprint stays what the surface model had. The template's numbers (`SiteDesign`)
are SWMM's manual's typical values [A]; the detention and release are a study's. Beside SWAT+ the run's HRU map is
written again with the site's land taken out of the cells under it, so the HRUs' kept land recharges the cells around
the site. Without SWAT+, the site has no footprint and its rain comes from the run's forcing (`rain`).

**Limits of the land, as built.**

1. *No conversion on a date.* SWAT+'s saved state is its whole memory, the routing shares a footprint sets included,
   and a site not in the warm-up's state can't join a restart. So a scenario with `sites` runs from the run's first
   day (`scenarios.from_first_day`), its land in place from that day, at the cost of the warm-up's days again. A
   conversion on a date needs an HRU's routing share (`rout_unit.ele` frac) settable through swatplus-bmi's BMI, which
   Basin Ledger would set from the site's online date, and the site started on that date.
2. *Several sites in one scenario (Dec 3, with several SWMM sites in a run):* a scenario's records with land become a
   site each, each in a worker process, the HRU map written once without all their land. Footprints that overlap are
   refused by `scenario_set`, and land on one HRU beyond its area by the driver, naming the sites.
3. *The footprint's refusals stand:* `[groundwater_to_soil]`, `[irrigation]`, `[riparian_et]`, and the
   whole-basin and recirculation outputs read whole HRUs; `[[land]]` on an HRU under a footprint (on other HRUs it is
   allowed since Dec 17, 2026). Salt with a site is refused.

**A capture map** (`capture_map.py`, `basinledger capture`): for candidate well cells on a steady model, one well
pumping a stated rate is added to a copy, the model solved, and each head-dependent boundary's flow compared with the
run without it; at steady state the shares sum to 1 less the solver's closure. Stream entries (RIV, DRN, SFR, GHB)
group by the exchange map's channel; CHD, EVT, lakes and others by package. One solve per process, in parallel at a
niceness. A boundary that switches (a drain going dry) makes it nonlinear, so the map is for that rate; a small rate
gives the marginal map (Leake and others 2010; Barlow and Leake 2012).

**Tests** (`tests/test_placement.py`): a footprint's area and its HRUs' land; wells past a setback, apart, by weight;
every refusal; intakes, stream returns (from a stated point too), ground and reuse with a backup; a record in another
CRS lands on the same cells; each model combination's refusals by name, and a placed case passing Basin Ledger's own
start-up checks on each (a process each); a CSV with a refused row and a GeoJSON become sets that load; the land files
(the pond holds the stated volume, the orifice releases the stated rate, the HRU map loses exactly the site's land; a
site over MODFLOW 6 without SWAT+); a land case run from the first day, its site's water delivered to cha01 and SWAT+'s
land under it booked, not routed; a capture map whose shares sum to 1 and favor the nearer stream.

## Soil cover for soil evaporation: a process substitution (designed and built Nov 27, 2026, for the Virginia study)

Approved by Andrew on Nov 27, 2026. It is the first substitution built into Basin Ledger. The Clam study's soil hold under
snow (a study's `wrap_surface`, swatplus-bmi's settable soil temperature) was the pattern.

**Why.** SWAT+ 62.0.1's `et_act.f90` takes an HRU's soil cover as all its above-ground biomass plus its residue
(`pl_mass%ab_gr_com%m + pl_mass%rsd_tot%m`, kg/ha). Its potential soil evaporation is PET x exp(-5e-5 x (cover + 0.1)),
before the cap that keeps soil and plant ET within PET. A forest's wood counts as cover: 50 t/ha shades the soil to
nothing, so its soil hardly evaporates all year. A dormant grass, with LAI 0 and little residue, evaporates near PET in
winter. In the Rappahannock joint calibration, the observed forest-minus-open ET contrast was +93 mm a year and the
model gave +16, with the forest's ET parameters pinned at their bounds (the Virginia study's SWAT+ issue 5).

**The rule** (`[soil_cover]`, `coupling/soilcover.py`):

    [soil_cover]
    rule = "leaves"
    land_uses = ["frsd_lum", "frse_lum", "frst_lum", "wetw_lum"]   # and/or hrus = ["hru00001", ...]

- SWAT+ has no marker for a tree, so the config names the tree HRUs, directly or by land use. Each of the
  Rappahannock's forest land uses has a one-plant community (frsd, frse, frst, wetw).
- On those HRUs, before each day, Basin Ledger sets the cover. `"leaves"`: the leaf mass plus the residue, no wood.
  `"swat"`: the above-ground mass plus the residue, SWAT+'s own cover set back, a check that gives the same run.
- swatplus-bmi's settable `soil_surface_cover__mass-per-area_density` replaces `et_act`'s `cover` for that HRU for
  that day only. Every other HRU is left to SWAT+.
- Off without the section, so a run without it is unchanged.
- Unknown HRUs and land uses are refused. So is a swatplus-bmi without the soil cover.

**What it changes, and what it doesn't.**
- Only soil evaporation sees the set cover. SWAT+'s albedo and its erosion (`albedo.f90`, `ero_cfactor.f90`) compute
  their own cover, so a forest's wood still shapes them.
- Under snow (0.5 mm or more), SWAT+ takes half of PET whatever the cover.
- No new science goes into SWAT+: swatplus-bmi only lets the cover be read and set (Andrew's rule that it stays a
  wrapper). The rule lives in Basin Ledger and is stated in the config.

**When the masses are read, and how they are summed.** At the pause before the day, so they are the end of the
previous day. They are summed as SWAT+ sums them, in kg/ha and 4-byte reals, so `"swat"` is SWAT+'s cover to the bit
(a float64 sum in kg m-2 can round a tie the other way). On a run's first day SWAT+'s own cover is the residue alone,
since `pl_community` sums the plants' masses after `et_act`; the masses read before that day agree. `et_act` uses the
same masses unless the HRU's decision-table actions run earlier that day: a management schedule's auto operations,
with any fertilizer they schedule (`hru_control.f90`: `actions` before `et_act`). Scheduled operations
(`mgt_operatn`), growth and the year-end cut come after `et_act`.
- An HRU with no management schedule has no such actions. That is every Rappahannock forest land use (`mgt = null`
  in `landuse.lum`), so its cover is the same day's, exactly.
- On an HRU with auto operations, the cover is a day behind on the days they change the masses. Asking SWAT+ for the
  same day's masses would mean a pause for each HRU, inside its day. With 33,525 HRUs that costs too much, and it
  isn't needed for forests.

**Tested** (`tests/test_soil_cover.py`), on the synthetic example's HRU made a forest (Osu_1hru's `frst_tems_lum`,
growing from the start, its paddy and management schedule taken away):
- the section and its refusals; the HRUs named by name and land use; the wrapper on a stand-in;
- off: the surface model isn't wrapped. Two years of the synthetic and two-way examples give ledgers identical to
  0.18.0's;
- `"swat"`: the same run as off, to the bit, every day;
- `"leaves"`: the forest's ET rises and the whole basin still closes.

## Soil held above freezing under snow: a state set (asked Dec 8, 2026, for the Dowagiac study; released in 0.35.0)

**Why.** SWAT+ 62.0.1 lets soil layers freeze hard under snow. It halves the snow's insulation (`stmp_solt.f90`), so
a layer follows the air. A layer at or below 0 C neither percolates (`tmp <= 0.` in `swr_percmicro.f90`) nor takes
runoff as a thawed soil does (`sq_dailycn.f90`). In the Dowagiac study, layer 2 averaged -3 C in January and
February. SWAT+ stays stock, so the hold is applied through swatplus-bmi's settable soil temperature (its README,
"Setting a state"), as an option a study chooses.

**The rule** (`[soil_hold]`, `coupling/soilhold.py`):

    [soil_hold]
    temperature_c = 0.1   # [A] above 0: SWAT+ counts a layer at 0 C as frozen
    snow_m = 0.010        # [A] snow water (m) over which an HRU's layers are held: 10 mm

Each day, last before SWAT+'s `update()`:
- read each HRU's snow (`snowpack__liquid-equivalent_depth`, m of water);
- only on days some HRU's snow is over `snow_m`, read the layers' temperatures (`soil_layer__temperature`, grid
  objects `<hru>:<layer>`). The exchange sends each value read in its own write, so reading ~12,000 layers every day
  would cost more than SWAT+'s day;
- set the layers at or below `temperature_c`, in HRUs with snow over `snow_m`, to `temperature_c`, and only those
  (`set_value_at_indices`). Setting the others to the values read would replace the temperatures SWAT+ computes today.

Both values are assumptions [A]: 0.1 C as the smallest step above SWAT+'s frozen, and 10 mm of snow water as lasting
snow (roughly 5-10 cm of snow). Both default as shown. Off without the section, so a run without it is unchanged:
nothing is read or set.

**At or below, not colder than.** The values read are the end of yesterday; the value set replaces the one SWAT+
computes at the start of today. A layer held yesterday ends the day at the hold temperature. A rule that holds only
layers colder than it lets that layer go the next day, and SWAT+ cools it below 0 for the whole day: held layers
freeze every other day. The Clam study's `forward()` and swatplus-bmi's README example have that defect. SWAT+ keeps
temperatures in 4-byte reals, so a layer set to 0.1 reads back as 0.10000000149, above 0.1. The rule compares with the
hold temperature as SWAT+ stores it, so a held layer stays held while its HRU's snow lasts. No state is kept between
days, so a restart holds the same layers.

On the synthetic example (Osu_1hru, 2010-2023; snow over 10 mm on 69 days, 414 layer-days), the layer-days frozen at
the day's end under snow:

| rule | frozen layer-days | layer 2's mean under snow |
|---|---|---|
| off | 336 | -7.02 C |
| colder than 0.1 (the Clam's, swatplus-bmi's README) | 121 | -0.34 C |
| at or below 0.1, as stored (this rule) | 3 | +0.11 C |

**What it changes, and what it doesn't.**
- It overrides SWAT+'s empirical soil temperature, a lag toward the air and the soil's annual mean. No heat is
  accounted for: it isn't an energy balance. A study that uses it states the rule and why.
- SWAT+ itself stays stock. With nothing set, SWAT+ computes soil temperature as it always does.
- A held layer that SWAT+ would have warmed above 0.1 today is set back to 0.1 that day: the cost of deciding from
  yesterday's values.
- The layers that newly freeze on a day are held from the next day.
- Water users and rules on SWAT+'s soil temperature read the end of yesterday, at the start of the day, before the hold
  sets anything. They see yesterday's held value; the hold doesn't change what they read.

**Reports.** `soil_hold:held_layers` (the layers set each day) and `soil_hold:snowy_hrus` (the HRUs with snow over
`snow_m`; on days with none the temperatures aren't read) in `ledger.csv`. `summary.json`'s `soil_hold`: the two
settings, `held_layer_days`, `days_held` and `days_read`.

**Tested** (`tests/test_soil_hold.py`):
- the section, its defaults and its refusals (a hold temperature at or below 0, negative snow, a value not a number,
  an unknown setting);
- on a stand-in: only the cold layers under snow are set, a layer held yesterday (read back as a 4-byte real) is held
  again, and on a day without snow over the threshold the temperatures aren't read;
- on SWAT+, the synthetic example through its first snowy winter (snow over 10 mm from Dec 29, 2010):
  - off: no hold, and no hold in the ledger or the summary;
  - with a threshold no snow reaches: only the snow is read, nothing is set, and the ledger is off's to the bit;
  - on: the temperatures are read on the snowy days only; each day's set is the layers at or below the hold
    temperature, all at 0.1; they end the day at 0.1; a held layer stays held while the snow lasts; on the first held
    day the other layers end at SWAT+'s own; and every account matches off's before that day.

## The plant-ET curve number: SWAT2012's ICN = 1 on SWAT+ (approved by Andrew Dec 13, 2026, for the Rappahannock study)

**Why.** The Rappahannock's coupled run splits runoff and base flow wrongly by season: storms on dry summer soil
make too much runoff, wet-season storms too little, and that water leaves later as fall and winter base flow. SWAT+'s
daily curve number follows the profile's water (theory eq. 2:1.1.6), so a summer storm's first millimetres wet the
profile and the curve number rises within the day's water. The soil-moisture tests (`cn3_swf`, AWC) didn't fix it.
SWAT2012 had a second method for this, the curve number from plant ET (`ICN = 1`, Kannan et al. 2008), and SWAT+
dropped it: codes.bsn's `cn` is "not used" in 61.0.2, 62.0.1 and main. SWAT+ stays stock, so the method runs in
Basin Ledger and sets swatplus-bmi's daily curve number, as an option a study chooses.

**The rule** (`[plant_et_cn]`, `coupling/plantcn.py`), from SWAT2012's source (rev 681 and rev 692, identical in
these lines; github.com/swat-model/swat2012, tag `rev.692`) and checked against the theory document (Neitsch et al.
2011, pp. 105-106):

    [plant_et_cn]
    cncoef = 1.0     # [A] SWAT2012's default (readbsn.f 662); its documented range 0.5 to 2
    # initial = 0.9  # S at the start, a share of S_max (curno.f 94; theory p. 105)
    # cap = 1.0      # S held to cap x S_max after each update (ICN = 2's smxco bound); none by default

- At the end of each HRU's day (`subbasin.f` 283-284):
  `S = S_prev + E0 exp(-cncoef S_prev / S_max) - P + Q_surf + Q_tile + Q_lat + W_perc`. `E0` is the day's potential
  ET, `P` the water reaching the soil surface (SWAT2012's `precipday` after `snom.f` and `canopyint.f` and with
  `ovrlnd` added: rain and melt less canopy interception, plus run-on), `Q_surf` the surface runoff reaching the
  channel that day (`qday`, after the surface lag), and the three subsurface flows tile, lateral and percolation out
  of the profile's bottom (`qtile`, `latq`, `sepbtm`), all mm; `S_max` is the CN1 retention (`smx`). The theory
  document's eq. 2:1.1.9 has `E0`, `R_day` and `Q_surf` only. The source adds the three subsurface flows, and the
  source is followed.
- ICN = 1 has no upper bound on S. Only ICN = 2 holds S to `smxco x smx` (`subbasin.f` 288), so a long dry spell can
  take S past S_max, and a wet day can take it below zero. `cap` is ICN = 2's bound, offered and off by default.
- The day's curve number (`dailycn.f` 80, 83-84, 86; theory eqs. 2:1.1.10-11): `r = max(3, S)`; on frozen soil
  (layer 2 at or below 0 C) `r = S_max (1 - exp(-cn_froz r))`; `r = max(3, r)`; `CN = 25400 / (r + 254)`. `cn_froz`
  is the run's own, from SWAT+'s `parameters.bsn` (0.000862 when unset, as SWAT+'s `basin_prm_default.f90` 37 and
  SWAT2012's `readbsn.f` 668). SWAT2012 holds S to 3 mm before the frozen step and again after it; SWAT+'s own
  `sq_dailycn.f90` only after. The rule is SWAT2012's.
- When an HRU's CN2 changes (a planting, harvest or tillage, or a warm start with new parameters), S keeps its share
  of S_max: `S = S / S_max_old x S_max_new` (`curno.f` 96).

**On SWAT+, each day.**
- Before SWAT+'s day, last after `[soil_hold]`: S_max read
  (`land_surface_water__runoff_curve_number_max_retention_depth`, m), S rescaled if it changed; layer 2's
  temperature read (`soil_layer__temperature`, the HRUs' layer 2 only); the curve number set for every HRU
  (`land_surface_water__runoff_curve_number`). Layers `[soil_hold]` sets above 0 today count as thawed, since SWAT+
  uses the held value. A set is for that day only, and replaces SWAT+'s own frozen-soil step too, so the rule
  applies it.
- swatplus-bmi (0.24.0, its exchange patch 0008) puts the set value in place of SWAT+'s, after `sq_dailycn` and
  before `sq_volq`; SWAT+ splits the day's water reaching the soil with it into surface runoff and infiltration, as
  always. It refuses a set under Green-Ampt, which computes the curve number again in each step.
- After SWAT+'s day: S_max read again (an operation today), then S carried to the day's end from SWAT+'s day: PET
  (`hru_wb:pet`), the water reaching the soil (`land_surface_water__effective_precipitation_volume_flux`, m s-1: SWAT+'s
  `precip_eff`, kept where `surface` takes it), surface runoff to the channel (`hru_wb:surq_gen`, SWAT+'s `qday`
  after the surface lag, not `surq_cont`, the runoff generated), tile, lateral and percolation (`hru_wb:qtile`,
  `hru_wb:latq`, `hru_wb:perc`). The `hru_wb` reads are SWAT+'s daily records, so print.prt's `nyskip` is set to 0
  (`records_every_year`) and a NaN read is refused. The gage's precipitation (`hru_wb:precip`) is the wrong term:
  snowfall, melt and the canopy's catch aren't in it.

**Where it differs from SWAT2012, and why.**
- Frozen is layer 2 at the end of yesterday: the rule sets the curve number before SWAT+'s day, and SWAT+'s soil
  temperature for today is computed inside it (`stmp_solt`, before `surface`). SWAT2012 used today's. A day that
  freezes or thaws is a day late.
- SWAT+ runs `mgt_operatn` before `surface`, SWAT2012 `operatn` after. A curve number change on an operation day
  reaches S the same way in both (rescaled, then updated with the new S_max), but the day's curve number was set from
  yesterday's S_max.
- SWAT2012 kept `cncoef` per subbasin (`cncoef_sub`); here one value per study.
- An HRU with one soil layer has no layer 2 to read through swatplus-bmi and is never frozen here [A].
- A wetland or paddy HRU (`surf_stor` > 0) doesn't run `surface`, so the set isn't taken and its water reads NaN:
  its S is kept as it was that day (`plant_et_cn:surface_not_run` counts them).

**Water.** The rule moves no water: SWAT+ splits the water reaching the soil (`precip_eff`) into runoff (`surfq`) and
infiltration (`inflpcp = precip_eff - surfq`), and only the split's curve number changes. S is an index, not a store.
The test runs the synthetic example with the option on and closes each HRU's day from SWAT+'s own records.

**Restarts.** S and the S_max it was last scaled to are saved (`basin.json`'s `plant_et_cn`). A restart from a state
saved without the option starts S at `initial x S_max`, with a `plantcn.StartNote`. A warm start with new
parameters rescales S to the new S_max.

**Reports.** `plant_et_cn:frozen_hrus`, `plant_et_cn:cn_mean` (the HRUs' mean curve number set) and
`plant_et_cn:surface_not_run` each day in `ledger.csv`; `summary.json`'s `plant_et_cn`: the settings, `cn_froz`, the
HRUs, the mean curve number, the frozen and surface-not-run HRU-days and S at the end (min, mean, max).

**Off** (no section): nothing is read or set, and the run is unchanged.

**On the synthetic example's HRU as an upland forest** (Osu_1hru's paddy taken off, as the soil-cover tests do;
2010-01-01 to 2011-02-04, 400 days, 1556 mm of rain, 1546 mm reaching the soil), against off:

| | off (SWAT+'s soil moisture) | on (cncoef 1) |
|---|---|---|
| curve number, min / mean / max | 61.3 / 72.1 / 98.8 | 63.7 / 84.4 / 98.8 |
| surface runoff generated (mm) | 770.7 | 835.5 |
| percolation (mm) | 442.9 | 379.0 |
| ET (mm) | 183.6 | 183.5 |
| largest HRU balance residual (mm) | 0.335 | 0.335 |

S_max is 160.6 mm. S ran from -179 mm (the monsoon, the curve number at its 98.8 ceiling) to 152 mm, and layer 2 was
frozen on 51 days (Dec 16 to Feb 4). This HRU's monsoon makes the rule raise the runoff; on the Rappahannock the
question is the season, not the total. The balance residual is SWAT+'s canopy storage, which the reads don't carry,
and is the same on and off.

**Tested** (`tests/test_plant_et_cn.py`):
- the rule's functions against numbers worked by hand from SWAT2012's lines; the section, its defaults and refusals;
  the run's `cn_froz` from `parameters.bsn`;
- on SWAT+ (skipped on a swatplus-bmi without the settable curve number):
  - off: no rule, nothing in the ledger or summary, and the rule's variables never read or set;
  - on, the upland HRU: SWAT+ takes the curve number set each day (its printed `cn`); the curve number and S follow
    SWAT2012's lines written out from SWAT+'s own day, frozen days included; the water is `precip_eff`, not the gage's;
    the runoff changes and each HRU's balance closes as off's does; the reports;
  - a restart is the unbroken run bit for bit, and one from a state saved without the option starts S again with a
    note;
  - the paddy: the water reads NaN, S is kept, and every account is off's to the bit.

Kannan, N., Santhi, C., Williams, J.R., Arnold, J.G., 2008. Development of a continuous soil moisture accounting
procedure for curve number methodology and its behaviour with different evapotranspiration methods. Hydrological
Processes 22, 2114-2121. doi:10.1002/hyp.6811. Neitsch, S.L., Arnold, J.G., Kiniry, J.R., Williams, J.R., 2011. Soil
and Water Assessment Tool Theoretical Documentation, Version 2009. TWRI Technical Report 406.

## The stage with today's exchange (asked Dec 8, 2026, from the Dowagiac study's coupled test J; built, released in 0.35.0)

**Why.** With `[rivers] stage = "surface_depth"`, day *d*'s stage is the river bottom, plus the bed, plus SWAT+'s
depth for day *d*. That depth is on SWAT+'s rating at the day's outflow, and the outflow includes the exchange applied
that day, which is yesterday's. A reach that gained yesterday is deeper today, so it loses. Tomorrow it is shallower,
so it gains. Where the bed conducts well and a little flow moves the depth a lot, each day overshoots the last. A
channel downstream also carries its upstream channels' lagged exchange. In the Dowagiac study's test J (WY2014-15):
- the domain's exchange changed direction on 658 of 728 days;
- after the Oct 2, 2014 storm it ran -72.9, +62, -3.3, +40 m3/s on consecutive days;
- Sumnerville's flow zig-zagged;
- the zig-zag grew with the riverbed conductance.

**The rule** (`coupling/exchange.py`, `depth_today` and `network`):

    [rivers]
    stage = "surface_depth"
    exchange_in_stage = "today"   # default "yesterday": the stage as before
    rating_exponent = 0.6         # [A] depth ~ flow^0.6

Inside MODFLOW 6's day, after each converged outer iteration (the supply limit's callback), each coupled channel's
depth is solved from

    d = d_S (q / Q_S)^b,   q = Q_S - A + X(d) + U

- `d_S`, `Q_S`: SWAT+'s depth and flow for the day.
- `A`: the exchange applied today (yesterday's).
- `X(d)`: the channel's exchange at the current heads, with its river stage at bottom + bed + `d`. Its lakes and
  seepage count at their own stages.
- `U`: the change carried down the same day from upstream channels. Each one sends its `X - A`, split by SWAT+'s
  routing shares. Shares pass through channels and stop at reservoirs [A].
- `b`: `rating_exponent`, 0.6 [A], a wide channel under Manning.

The solve is bisection, channel by channel, level by level from the headwaters. A channel with no flow or depth on the
day keeps SWAT+'s depth. The supply limit then lowers from these stages, as before.

**Why this one.** It sets the stage the channel would have with today's exchange in it, which is what a river does. It
uses the shape of SWAT+'s own rating near the day's point and costs only MODFLOW 6 iterations. The others:
- Iterating SWAT+ and MODFLOW 6 within the day would be exact. But SWAT+ can't rerun a day through the BMI, and each
  iteration would cost a SWAT+ day.
- Relaxing the stage (a weighted mean of yesterday's and today's) damps the swing. But it adds a lag no river has, and
  its weight is a tuning knob.
- The supply limit, already on in test J, only lowers stages where a channel can't supply its loss. Most of the
  zig-zag is elsewhere.

**Water.** The water handed across is unchanged: today's exchange is due in SWAT+ tomorrow, and the link closes as
before. Only the stage moves. Where today's exchange equals yesterday's, the stage is SWAT+'s.

**What remains.**
- The exchange is still a day late. A storm day's loss is taken the next day, from less flow, so one kick after a
  storm remains (Sumnerville, Oct 3, 2014, below).
- The rating is a local power law through SWAT+'s point, not SWAT+'s own table.
- MODFLOW 6 iterates until stages and heads agree: about twice the outer iterations in test J.

**Test J** (the first 730 days of a WY2014-2025 run with `exchange_in_stage = "today"`, against test J as run; one
core, beside the Rappahannock runs). Observed flows weren't at hand, so NSE isn't given here.

| | yesterday | today |
|---|---|---|
| domain exchange, days it changes direction (of 728) | 658 | 250 |
| domain exchange, Oct 2-7, 2014 (m3/s, to the streams) | -72.9, +62.0, -3.3, +40.0, 4.5, 32.1 | -42.6, +25.2, 18.6, 20.6, 20.1, 20.6 |
| channels' exchange, days it changes direction (median) | 189 | 95 |
| Sumnerville (cha1222) flow, days it changes direction | 642 | 463 |
| Sumnerville flow, mean of the second difference over the mean | 0.264 | 0.140 |
| Sumnerville flow, Oct 2-7, 2014 (m3/s) | 20.28, 2.93, 12.10, 4.56, 8.52, 5.85 | 20.17, 4.29, 9.81, 7.08, 7.12, 6.96 |
| mean exchange to the streams (m3/s) | 24.29 | 24.56 |
| MODFLOW 6 outer iterations a day (mean) | 13.2 | 25.6 |

Every day closed in both runs. The link's residual was 2.4 m3 over test J's two years, and 8.3 m3 over the twelve with
"today".

**Reports.** `exchange:<c>:stage_depth_m`, each channel's depth solved, in `ledger.csv`.

**Limits (yet).** SWAT+ only. One RIV exchange package, the same as `[rivers]`'s. One groundwater model. No
`stage_floor`. Each is refused at the start.

**Tested** (`tests/test_stage_today.py`):
- the depth solved: SWAT+'s own where the exchange is yesterday's; the rating's root otherwise; a channel that would
  dry gets no depth; a channel without a rating keeps SWAT+'s; an upstream change goes down the same day;
- the routing within the day: shares through channels, none through a reservoir, levels from the headwaters;
- a toy of the coupling, a chain of three channels over an aquifer with a storm: with yesterday's exchange the stage
  turns on 30 days, with today's on 2; the water closes both ways; with a weak link the two agree;
- on SWAT+, the synthetic two-way example: "yesterday" said is the run without the key, number for number; "today"
  closes the link and sets the stage it reports;
- the refusals.

## The exchange on its own day (asked Dec 9, 2026, from the Dowagiac study's coupled test M; built, released in 0.35.0)

**Why.** MODFLOW 6 runs each day after SWAT+ and takes its stage from SWAT+'s day. So the stream-aquifer exchange it
computes for day *t* reaches SWAT+'s channels on day *t+1*. On a storm day the stage is high and the streams lose to
bank storage, but SWAT+ is handed that loss the next day, after the storm has passed. The gage then drops below its
pre-storm flow the day after a storm. In the Dowagiac study's test M (WY2014-15, `[rivers] exchange_in_stage =
"today"`, the 1-day recharge store):
- the domain's exchange was -5.0 m3/s on Oct 2, 2014, against 16.2 the day before;
- SWAT+ applied 0.9 m3/s of exchange on Oct 3;
- Sumnerville (cha1222) ran 21.2, 5.5, 9.3 m3/s on Oct 2-4, against the gage's 13.3, 18.5, 18.0.

The bank storage is physical and returns over the following days. Only its timing is the coupling's. "The stage with
today's exchange" (above) set MODFLOW 6's stage as if the day's exchange were in the channel. The water still went
across a day late.

**The rule** (`coupling/sameday.py`, `SameDay`):

    [exchange]
    timing = "same_day"           # default "next_day": as before

    [rivers]
    stage = "surface_depth"
    exchange_in_stage = "today"   # needed with "same_day"

SWAT+'s day runs twice, in two processes that start from the same state:
1. **The probe.** A fork of the run's SWAT+, made once at the run's first pause (swatplus-bmi's `branch`, run in
   `swatplus_probe/`), runs day *t* first. It gets every input the run sets that day, in the same order. Its exchange
   is the run's of the day before, so it is the model the next-day timing would have run. MODFLOW 6 takes its day from
   the probe: the recharge, the water returned to the soil, the irrigation, and each channel's flow and depth. With
   `exchange_in_stage = "today"` the exchange the probe carried is swapped for today's inside the solve, so the stage
   is the channel's with the day's own exchange in it. The supply limit's water is the probe's flow without the
   exchange it carried, less what the channel owes.
2. **The run's SWAT+.** After MODFLOW 6's day, the run's SWAT+ runs day *t* with the same inputs and MODFLOW 6's
   exchange for day *t*, less what each channel owes. Its day is the run's: the flows, the exchange applied, the
   ledger. The probe gets that exchange the next day.

Only the exchange differs between the two days. So everything SWAT+ computes on its land (HRUs, soil layers,
aquifers, landscape units, weather) is the same to the bit in both, and MODFLOW 6 took the run's own recharge. That is
checked every day. Every land value the driver read from the probe is read again from the run's SWAT+, and the run
stops with `ProbeDiverged`, naming the variable, if one differs. That would mean something the channels carry reaches
the land, such as SWAT+'s own irrigation from a channel. The water SWAT+ gave a place of use from a channel can differ
(the channel carries another exchange), so the driver books the run's (`Router.read_swat(again=True)`). The channels' own books (`[checks] channel_water`) close the run's
channels, after its day. Through 0.62.0 they closed the probe's.

**Why this one.** The run's SWAT+ takes MODFLOW 6's exchange on the day MODFLOW 6 computed it, from that day's flow,
which is what a river does. MODFLOW 6's stage is the depth with that exchange in it, so the two models agree on the
day to the rating's accuracy. Stock SWAT+ can't stop inside its day, so the exchange can't go in before its routing
any other way. The other candidates:
- *Setting the channel's input on the same SWAT+ day* needs MODFLOW 6's exchange before SWAT+'s day. MODFLOW 6 needs
  SWAT+'s day for its stage and recharge. Without a probe that is a forecast of the storm.
- *Re-stepping the run's SWAT+ day after MODFLOW 6* is the same physics. But swatplus-bmi rewinds a day only by a
  saved state or a branch, and both copy the run folder (500 MB at the end of test M) every day. The probe is forked
  once, and kept in step by running it.
- *Picard iteration within the day* needs the same rewind once per iteration. With today's exchange in the stage,
  one pass already agrees to the rating's accuracy (the toy below).
- *A split of the loss* (taking part of the storm-day loss from later days) moves water by rule rather than by
  physics. It can't take a loss from the storm itself, so the storm peak stays too high.

**Water.** The link closes every day. MODFLOW 6's exchange for the day is SWAT+'s applied that day, except a loss a
channel couldn't supply (`exchange:<c>:owed`), which it gives the next day. Nothing else is in transit, so the
link's report and check are the same (`in_transit_m3` is what is owed, negative). `exchange:<c>:due` is today's
exchange less yesterday's debt.

**Cost.** SWAT+'s day twice, one process after the other (one core), and its memory twice. One copy of the run folder
at the start, the probe's own outputs while it runs, and the probe's folder removed when the run ends. A restart saves
the probe's state beside the run's (`surface_probe/`), so a restarted run is the unbroken run's to the bit. A restart
across a change of timing is refused. What a channel carries over the pause means another thing in each. A warm
start with this run's parameters (`restart_parameters = "own"`) forks the probe from the run's SWAT+ as it starts,
since the saved probe has the saved run's parameters.

**Limits (yet).** SWAT+ only, with its exchange set directly (swatplus-bmi 0.2.0). Needs `[rivers] exchange_in_stage
= "today"` and MODFLOW 6's day every day. Not with `[kettles]`, `[[lakes]]`, `[salt]` or `[transport]`: they read
the channels' or reservoirs' day before the run's SWAT+ has run it. Each is refused at the start.

**Test M** (WY2014-15, `dowagiac_t_m.toml` with `timing = "same_day"`, one core, beside the Rappahannock runs):

| WY2014-15 | next_day (test M as run) | same_day |
|---|---|---|
| Sumnerville (cha1222, 04101800) NSE / log NSE | 0.21 / 0.11 | 0.29 / 0.38 |
| M-51 (cha0848, 04101535) NSE / log NSE | 0.23 / 0.24 | 0.28 / 0.42 |
| the same from Jan 1, 2014, Sumnerville | 0.19 / 0.24 | 0.27 / 0.32 |
| the same from Jan 1, 2014, M-51 | 0.24 / 0.37 | 0.29 / 0.44 |
| domain exchange, Oct 1-5, 2014 (m3/s, to the streams) | 16.2, -5.0, 16.4, 19.5, 22.3 | 16.2, -4.8, 15.1, 18.6, 22.1 |
| applied in SWAT+, Oct 1-5, 2014 (m3/s) | 16.4, 13.8, 0.9, 16.1, 20.2 | 16.2, -4.7, 14.9, 18.5, 22.1 |
| Sumnerville, Oct 1-5, 2014 (m3/s; gage 5.7, 5.8, 13.3, 18.5, 18.0) | 5.9, 21.2, 5.5, 9.3, 7.4 | 5.8, 17.6, 8.9, 9.4, 7.7 |
| Sumnerville, June 22-25, 2014 (m3/s; gage 8.9, 11.4, 25.3, 30.6) | 7.8, 20.8, 9.3, 11.5 | 7.8, 18.9, 13.0, 12.0 |
| Sumnerville flow, days it changes direction | 407 | 269 |
| mean exchange to the streams (m3/s) | 23.27 | 23.21 |
| what the channels owe at the end / at most (m3) | 213,944 / 574,254 | 78,276 / 147,370 |
| link residual over the two years (m3) | 0.79 | 0.98 |
| MODFLOW 6 outer iterations a day (mean) | 12.9 | 12.8 |
| run time, one core (min) | 52.0 | 52.3 |

NSE and log NSE on daily flow, observed from the study's daily_discharge pack; log NSE is log(Q + eps), eps a
hundredth of the gage's mean flow (the study's CALIBRATION.md). Test M's log NSE as written in the study (0.29, 0.35)
was computed otherwise; both columns here are scored the same way. Every day closed in both runs. SWAT+'s day twice
cost no more time here: MODFLOW 6's day is most of it. The day after a storm no longer drops below the day before it.
SWAT+'s storm peak still comes a day before the gage's (its routing; the study's calibration), so most of the storm's
error left is timing.

**Tested** (`tests/test_same_day.py`):
- a toy of the coupling, a chain of three channels over an aquifer with a storm and the stage with today's exchange.
  A day late, the outlet falls below its pre-storm flow the day after the storm; on its own day it doesn't, and the
  storm's loss comes off the storm. The water closes both ways. With a weak link the two agree. On a slow rise the
  same-day flow is the next-day flow a day earlier;
- the probe, on a fake SWAT+: inputs to both, the exchange to the probe before the day and the run's after, reads
  from the probe until the run's SWAT+ has run; a place of use short in one reported; the land checked;
- on SWAT+, the synthetic two-way example: "next_day" said is the run without the key, number for number. With
  "same_day", gaining (bed 1 m) and losing (bed 4 m), every day closes, the link closes, the due is the day's own
  exchange less yesterday's debt, and the probe's folder is removed. A restart is the unbroken run to the bit, a
  restart across the timing is refused, and a warm start with new parameters runs on a fresh probe;
- the refusals.

## A water-table link between MODFLOW 6 and SWAT+'s soils (proposed Nov 27, 2026; all eight decisions taken, Nov 27; built, released in 0.20.0)

Requested by Andrew on Nov 27, 2026, from the Rappahannock's joint calibration. This is a design note only: no code
until he agrees it. swatplus-bmi's side is being written in its own session, and this note will take it in when it
arrives.

### Why: what the Rappahannock shows

The best realization of the joint calibration's second iteration shows three things:
- **The fifth of the basin with the most groundwater to soil (WY2014, per HRU).** 360 mm a year comes up into its
  soil and 502 mm percolates back down. Its soils sit at field capacity (0.39 of saturation) the day before each of
  the 10 largest storms.
- **Storm runoff.** Surface runoff is 3% of storm rain basin-wide, where the observations put quick flow near 55%.
  The groundwater-fed fifth gives only 27% of that 3%. SWAT+'s saturation overflow (`swr_satexcess`) never fires,
  and storm water leaves as lateral flow (221 mm a year).
- **1997-2025 budget.** Of 165 mm a year of recharge, 110 comes back up into the soil through the SOIL drain. Net
  recharge is about 55 mm a year. What doesn't percolate again feeds ET, which is about 85 mm a year too high.

The link adds water to the soil, but nothing keeps the layers below the water table saturated, and SWAT+ drains
them. In SWAT+ 62.0.1:
- **Percolation drains everything above field capacity.** Each day `swr_percmain` adds water to the layers and
  drains each layer's water above field capacity (`swr_percmicro`: `sepday = (st - fc)(1 - exp(-24/TT))`, plus
  lateral flow). It does this whatever the water table, so a layer below the table returns to field capacity in a
  few days. Its water goes down and becomes recharge again, or goes out sideways as lateral flow.
- **Saturation overflow only spills what percolation leaves.** `swr_satexcess` spills only water above saturation
  (`ul`) that remains after percolation. A drained profile never has any.
- **Today's groundwater arrives after the day's runoff.** The day's curve number comes from the profile's water at
  the start of `surface` (`sq_dailycn`: retention from `soil%sw`, reaching CN3 at `sumfc + cn3_swf (sumul - sumfc)`
  in `curno`). Groundwater set through swatplus-bmi goes into the layers inside `swr_percmain`, after runoff. So
  yesterday's groundwater never raises the day's curve number unless it is still in the soil a day later.
- **What a full profile spills is lumped in with rain runoff.** SWAT+ books saturation overflow as `satexq` only
  with its own gwflow on (`gw_soil_flag`). Otherwise it goes into `surfq` with the rain's runoff.

### What the link should do

Where the water table is in an HRU's profile:
- the layers below it are groundwater: saturated, and they don't drain;
- water percolating down to the table crosses it as recharge;
- rain on a profile whose lower layers are full has less room, so the curve number rises and what the profile can't
  hold spills (`swr_satexcess`);
- as the table falls, the water it leaves in those layers drains as recharge.

The saturated areas then come from MODFLOW 6's heads, placed by the simulated water table, not by an index.

### swatplus-bmi's side (its note of Nov 27, 2026: `swatplus-bmi-water-table-hold-design`)

swatplus-bmi's session proposes one variable and two hooks:
- **The variable: `soil_layer__sat-zone_flag`.** One flag per HRU layer, 1 or 0. It is set at the pause after
  day d and holds from day d+1 until set again. Which layers are below the table is Basin Ledger's rule.
- **Hook 1: the hold before runoff.** In `hru_control`, after `et_act` and before `surface`, each held layer's water
  is raised to saturation (`ul`) and `soil%sw` is recomputed, so the day's curve number sees the wet profile. The
  water added is counted in `gwsoilq`.
- **Hook 2: the table is the bottom of the profile for the day.** In `swr_percmain`'s layer loop, water percolating
  into the first held layer goes to `sepbtm`: SWAT+'s own recharge path, read as now. Held layers neither percolate
  nor give lateral flow. What the unsaturated layers above can't pass on or hold, `swr_satexcess` moves up, and
  what is still left leaves as `surfq`: saturation-excess runoff.
- **Release.** A cleared flag lets SWAT+ drain the layer through `sepbtm`, the recharge Basin Ledger already sends to
  MODFLOW 6.

It rejects lighter options:
- **Setting `st` alone.** The held layers drain into each other, and the loop comes back a day later.
- **Closing the bottom (`perco_lim` = 0).** Water reaching the table can't cross it, so MODFLOW 6 never gets the
  recharge.

An earlier draft of this note had a third light option: a percolation floor keeping each layer's water from
draining. It fails the same way: water percolating down to a held layer was pushed back up rather than recharging.
Hook 2 is the better boundary, and this note takes it.

### Where the water comes from: the one change Basin Ledger asks of Hook 1

As swatplus-bmi proposes it, Hook 1 tops the held layers up to saturation whatever water MODFLOW 6 has, and MODFLOW 6
would pay the top-up afterwards, as a withdrawal from the HRU's cells on the same day. That closes the water, but it
puts the soil zone's pores in two stores at once:
- MODFLOW 6's specific yield above the profile's bottom, where its top is the land surface;
- SWAT+'s held layers.

A rising table would be counted twice: once as MODFLOW 6's head rising into the soil zone, and again as the top-up
taken from it. Filling a layer would drop the head by about the layer's thickness (at a specific yield near the
soil's drainable porosity), the flag would clear, the release would raise the head again, and the flag would flap.

**Proposed instead: the soil zone is SWAT+'s, and the water comes up through MODFLOW 6's drain.**
1. **MODFLOW 6's top is the profile's bottom.** Where the link is on, the top of MODFLOW 6's top layer is the land
   surface less the profile depth: the cell's HRUs' profiles, weighted by their ground in it, as the drain's
   elevation is today.
   - The water between the profile's bottom and the surface is stored once, in SWAT+'s layers.
   - The Rappahannock's `mf6/build_mf6.py` would set the top this way. It is a model-building choice, and the link
     checks it at start-up.
2. **Up: today's drain, implicit in MODFLOW 6's solve.** The drain sits at the profile's bottom, a conductance [A], as
   `rule = "drain"` now. Its water is due in SWAT+ the next day, as now.
3. **Hook 1 fills the held layers from that water, not from nowhere.** At Hook 1's place (before `surface`), the
   groundwater set for the day goes into the held layers first, from the bottom up to saturation. Any rest goes as
   today's inflow does. A held layer the water doesn't fill stays below saturation: held means it doesn't drain, not
   that it is full. This is `exch_hru_gwsoil` moved to Hook 1's place and pointed at the held layers.
4. **Down: Hook 2, unchanged.** What crosses the table is SWAT+'s recharge, mapped to MODFLOW 6's cells HRU by HRU as
   now. A released layer drains the same way.
5. **The flag: from MODFLOW 6's head at the end of the day.** With the top at the profile's bottom, a head above it is
   the groundwater's pressure into the soil: the table's height in the profile.
   - A layer is held when the table, weighted by the HRU's ground over its cells, is above the layer's middle.
   - It is released when the table falls below the layer's bottom.
   - That half-layer gap [A] keeps a table that sits mid-layer from flipping the flag day to day.
   - An HRU over cells with different heads takes the weighted table. A flag is per layer, so partial saturation
     within an HRU is only as fine as its layers.

Stability:
- Water moves up only through the implicit drain, solved at MODFLOW 6's converging heads, and down only as recharge.
  Neither is an explicit withdrawal sized from yesterday's head.
- The flag moves no water. It changes which water may drain, with the half-layer gap against flapping.
- The drain's elevation stays fixed through the solve: moving it between outer iterations broke convergence when
  `cap = "room"` was tried.

Groundwater-fed ET:
- The day's ET from a held layer is refilled by the next day's drain water. The ET shows as groundwater into the soil
  a day later, not the same day.
- Unlike the unconditional top-up, a soil whose water table can't supply its ET dries.

swatplus-bmi's session agrees it can be built this way, and that the double store is real. Settled between the two
sessions on Nov 27, 2026, pending Andrew's decision 2:
- **Hook 2 fills before it recharges.** Held now means "doesn't drain", not "full", so a held layer can have room
  left. Water percolating into the first held layer fills the held layers to saturation first, and only the rest
  becomes `sepbtm`, recharge. MODFLOW 6 gets recharge once the held zone is full, as the soil zone is SWAT+'s.
- **Hook 1's rule, applied by swatplus-bmi at the hook.** It can't be done at the pause, because the day's ET and
  lateral inflow change the room before the hook.
  - Basin Ledger sets the per-layer inflow as now.
  - At Hook 1 the HRU's total fills the held layers bottom up to saturation.
  - The rest goes to the unheld layers in proportion to what was set on them. If nothing was set there, it goes to
    the lowest unheld layer.
  - If there is none, the rest isn't taken. Basin Ledger then returns it to MODFLOW 6 the next day as recharge on the
    cells it came from, booked `gw_soil:not_taken`.
  - Reading the inflow back gives what went into each layer, which the ledger books.
  - A held layer above an unheld one is refused. Basin Ledger's flags always run up from the bottom.
- **A released layer drains for days.** That water arrives as recharge, which is correct, not a leak.
- **Saturation excess, read-only:** `land_surface_water__saturation-excess_runoff_volume_flux` (HRU, m s-1). It is what leaves
  the top of the profile in `swr_satexcess` whatever `gw_soil_flag`, already part of SWAT+'s surface runoff (or a
  wetland's inflow). The ledger books it as a part of runoff, not on top of it.
- **Moving the inflow is a behaviour change for every run that uses it.** At Hook 1 the groundwater raises `soil%sw`
  before the curve number is set, so runoff changes in every coupled run with groundwater up into the soil, today's
  `drain` and `gwflow` rules included, the Rappahannock's runs too. swatplus-bmi would move it rather than keep two
  places. It stays stock when nothing is set, and the nitrate and P hooks don't depend on the timing. Basin Ledger's
  tests that hold today's rules bit for bit would then hold them to a new baseline. Decision 8 below.

### The questions

- **What swatplus-bmi must expose:**
  - the flag;
  - Hook 2;
  - Hook 1 as the place where the day's groundwater goes into the held layers, with `soil%sw` recomputed;
  - read-only, each HRU's saturation-excess runoff whatever `gw_soil_flag`, so the ledger can book it (today it is in
    `surfq` with the rain's);
  - already there: each layer's bottom depth, water, saturation and field capacity.
- **Where in the day.** The flag is set at the pause before day d, from day d-1's heads. The drain's water from day
  d-1 goes into the held layers at Hook 1 on day d, before canopy, snow and the curve number. Everything lags by a
  day, as every exchange in the link does. No mid-day pause is needed.
- **Storage counted once.** The soil zone is SWAT+'s, and MODFLOW 6 starts at the profile's bottom. The drain moves
  water up from MODFLOW 6 and recharge moves it down. Neither store holds the other's water.
- **A table mid-layer.** The flag's half-layer gap. The layer's water above field capacity still drains until the
  table passes its middle.
- **HRUs over cells with different heads.** The drain stays per cell and splits among the cell's HRUs by ground, as
  today. The flag takes the HRU's ground-weighted table.
- **Stability.** As above: implicit up, recharge down, a flag that moves no water, a gap against flapping.
- **Ledger and closure.** Kept from today:
  - `gw_soil:sent` = `gw_soil:due` = `gw_soil:received`;
  - recharge HRU by HRU, with `recharge:made` held to SWAT+'s aquifers;
  - MODFLOW 6's budget.

  New:
  - `soil:saturation_excess`, booked as runoff in the whole-basin balance;
  - `gw_soil:held_layers`, the count of held layers each day: a report.

  Tests:
  - a single column (one HRU on one cell), its head raised and lowered:
    - the held layers fill from the drain and hold;
    - nothing percolates or flows sideways out of them;
    - water crossing the table is recharge;
    - rain on a full profile spills what the profile couldn't take;
    - a released layer drains as recharge;
    - the soil and MODFLOW 6's storage together close every day;
    - the flag doesn't flap with a table held mid-layer;
  - no held layers gives today's `drain` run on its new baseline (decision 8: the inflow at Hook 1);
  - the `drain` and `gwflow` rules are unchanged;
  - a restart carries the flags and what is due;
  - the whole basin closes, with recirculation reported;
  - on the Rappahannock, before and after:
    - the groundwater-fed fifth's gross up and down;
    - recirculation;
    - storm quick flow;
    - the soil's state before the largest storms;
    - ET.
- **SWAT+'s own gwflow (Bailey et al. 2020).**
  - Its soil transfer (`gwflow_soil`) adds water to the layers below the table, by specific yield times the saturated
    thickness. That is the `rule = "gwflow"` Basin Ledger already offers, and it doesn't hold the layers saturated
    either.
  - Its saturation excess (`gwflow_satexcess`) is a different process. Groundwater above the land surface goes
    straight to a channel by specific yield, without passing through the soil, and only in cells linked to a channel.
  - Here, that water comes up through the drain and spills through `swr_satexcess`. The ledger books it as soil
    saturation excess.
  - Projects running gwflow are refused, as the groundwater-into-soil inflow already is.
- **SWAT-VSA (Easton et al. 2008).** SWAT-VSA keeps SWAT's curve number machinery but redefines HRUs by topographic
  wetness classes. Each class gets its own effective soil storage, so the wettest classes saturate and run off first:
  variable source areas placed by topography, without a groundwater model.
  - This link places them by MODFLOW 6's simulated water table, on the HRUs SWAT+ already has.
  - Runoff from a held profile is the curve number's, raised by the fuller profile, plus what the profile spills. It
    is not all the rain on the saturated share.
  - A paper could compare the two on the same basin: storm quick-flow share, where and how often the soil saturates,
    base flow, and ET.
  - Caveat: SWAT+'s curve number answers to the whole profile's water (`soil%sw`), so a full lower profile under a dry
    topsoil still raises it.
  - If quick flow still falls short, the next step would be a change to SWAT+'s runoff, which the pure-wrapper rule
    doesn't allow. That would be Andrew's call.
  - This summary of SWAT-VSA is from memory of the paper and should be checked against it before it's cited.

### For Andrew to decide

1. **Is Hook 2 still a pure wrapper?** It adds no process: SWAT+'s recharge path starts at the table instead of at
   the profile's bottom, a boundary condition. But it is the first hook that changes the structure of SWAT+'s
   percolation loop rather than replacing a value. Both sessions think it is the right boundary.
2. **Where the held layers' water comes from.**
   - From MODFLOW 6's drain, with the soil zone SWAT+'s (proposed here).
   - Or swatplus-bmi's top-up to saturation, paid by MODFLOW 6 the same day, with the soil zone in both models.
3. **MODFLOW 6's top at the profile's bottom.** Proposed, and needed by choice 2's first option. The Rappahannock's
   build would change.
4. **The flag's rule.** Held above the layer's middle, released below its bottom (proposed), or another gap.
5. **Lateral flow from held layers.** None, so MODFLOW 6 carries it (proposed by both sessions), or SWAT+'s own.
6. **A new rule, `rule = "water_table"`,** beside `drain` and `gwflow` (proposed), or a change to `drain`.
7. **ET from held layers.**
   - The plants can draw on saturated layers within the root zone, and the Rappahannock's ET is already about 85 mm a
     year high. A hold could raise it. This is a risk to measure on the first run.
   - Under this note's choice 2, a soil whose table can't supply its ET dries. That bounds it.
8. **When the groundwater goes in, for every run.** Today it goes in after the day's runoff, so it raises the next
   day's curve number. At Hook 1 it would go in before, and raise the same day's.
   - Move it for every run, the current rules included (swatplus-bmi's preference: one place, and closer to what
     happens). Runoff in today's groundwater-to-soil runs changes.
   - Or keep today's place for HRUs with no held layers, so the current rules stay bit for bit, at the cost of two
     places in SWAT+.

**Andrew's decisions (Nov 27, 2026, relayed from the Virginia study session).** All eight are settled:
- **1: Hook 2 is within the pure-wrapper rule,** as a boundary hook. It differs from the per-HRU mid-day pause
  rejected as too slow: the hooks run inside SWAT+'s own loop on flags set at the daily pause, so no control returns
  to Python during the day.
- **2: the held layers are filled from MODFLOW 6's drain,** and the soil zone is SWAT+'s alone (the first option).
- **3: MODFLOW 6's top is the profile's bottom.** The study's build sets it (the Rappahannock's `mf6/build_mf6.py`),
  and the link checks it at start-up.
- **4: the flag's rule as proposed:** held when the table is above the layer's middle, released when it falls below
  the layer's bottom.
- **5: lateral flow from held layers is an option,** `held_lateral = "none"` (the default: MODFLOW 6's drains carry
  it) or `"swatplus"` (SWAT+'s own lateral flow from the held layers, for a region with perched water over a
  restrictive layer), chosen per study.
- **6: a new rule, `rule = "water_table"`,** beside `drain` and `gwflow`. `drain` stays as it is.
- **7: ET from held layers is measured on the first run,** bounded by the drain: a soil whose table can't supply its
  ET dries.
- **8: the groundwater inflow moves to Hook 1 for every run, in a new version** of swatplus-bmi and Basin Ledger.
  Runoff in today's groundwater-to-soil runs (`drain` and `gwflow`, the Rappahannock's included) changes, and Basin
  Ledger's tests that hold them bit for bit move to the new baseline in that version.

### After the first column runs: drain water the held layers can't take (Andrew, Nov 27, 2026)

The soil drain at the profile's bottom gives C (h - top) every day the head is above the top, whatever room the held
layers have. Run against swatplus-bmi's first hook build, the agreed Hook 1 put what the held layers couldn't take into
the lowest unheld layer. With the table mid-profile those layers filled with groundwater and `swr_satexcess` ran it off.
In the column (a stiff drain, the table 0.35 m down), that was 37 mm a day of drain water and 31 mm a day of runoff.
With every layer held, the same water wasn't taken and went back to MODFLOW 6. A mid-profile table sent its excess to
the stream, and a high one sent it back to the aquifer.

**Andrew chose (A):** drain water beyond the held layers' room is never put above the table.
- In an HRU with any held layer, it isn't taken. It goes back to MODFLOW 6 as recharge on the cells it came from
  (`gw_soil:not_taken` = `gw_soil:returned`), as in the all-held case.
- An HRU with no held layers takes its inflow per layer as set, as agreed.
- Groundwater reaches the surface only through a land-surface relief drain, where the study's model has one and the
  head rises above the land.
- The layers above the table get rain and SWAT+'s own redistribution, never groundwater.
- This is a change to swatplus-bmi's Hook 1, asked for the same day.

### Basin Ledger's side, as built (Nov 27, 2026)

`[groundwater_to_soil] rule = "water_table"`, `cap = "none"`, a DRN `package`, and settings of its own:
- `held_lateral`: `"none"`, the default, or `"swatplus"`;
- `top_tolerance`: m, 1.0 by default;
- `land_surface`: a CSV with each cell's `land_m` and the cell as a map table gives it.

The pieces are in `coupling/gwsoil.py`:
- **The drain sits at the profile's bottom,** and is never raised.
  - With `land_surface`, each cell's profile bottom is its land surface less its HRUs' profile depths by ground
    share (`profile_bottom_cells`).
  - A cell whose top is that bottom has its drain at its top.
  - A cell that keeps its land surface as its top (a lake's or stream's cell) has its drain and table a profile below
    its top. A start-up note counts these cells, since their soil zone is in both models.
  - Any other cell, or a mapped cell with no land surface, is refused, worst first.
  - Without the file, each HRU's mean top is checked against hru.con's `elev` less its profile (`top_problems`).
- **The flags.** After each solve, each HRU's table is its cells' heads above their profile bottoms, weighted by its
  ground in each (`hru_table_height`; a dry cell counts as far below). The flags follow decision 4 with the previous
  day's flags for the gap, held from the bottom up (`held_layers`). They are set at the next pause.
- **The inflow** is set per layer as today (`to_layers`, at the depth to water below the land surface).
  swatplus-bmi's Hook 1 places it: held layers first, bottom up; under (A), nothing above the table.
- **What no layer took** (`soil_water__rejected_groundwater_inflow_volume_flux`, per HRU) is spread back over the cells
  its water came from, by each map row's part of it (`split_back`). It is added to that day's recharge, the same day
  SWAT+ couldn't take it.
- **`held_lateral`** is swatplus-bmi's option, given at its start. Basin Ledger writes a TOML start file in the run
  folder (`project`, `held_lateral = "none"` or `"swat"`) and initializes SWAT+ from it (swatplus-bmi 0.17.0).
  Saved states carry it.
- **The `drain` and `gwflow` rules** warn at start-up when MODFLOW 6's top looks like the profile's bottom under
  most of the mapped ground (`looks_like_profile_bottom`, from hru.con's `elev`): a model built for `water_table`,
  where they would put the soil link a second profile down.
- **The ledger:**
  - `gw_soil:due` = `gw_soil:received` + `gw_soil:not_taken` (to float32);
  - `gw_soil:not_taken` = `gw_soil:returned`;
  - `recharge:received` = `recharge:sent` + `gw_soil:returned`;
  - reports: `gw_soil:held_layers` (the layers held each day), `soil:saturation_excess` (m3, part of SWAT+'s
    surface runoff, which SWAT+ prints after its surface lag) and `soil:saturation_excess_to_ponds` (m3, a paddy's or
    wetland's, which SWAT+'s `swr_satexcess` puts into the ponded water instead).
- **The balance and the summary.** The whole-basin balance reports `groundwater_to_soil_not_taken`,
  `runoff_saturation_excess` and `saturation_excess_to_ponds`, all already inside its other terms, and
  `summary.json` gets a `water_table` block.
- **A restart** carries the flags and the rows the due water came from, beside the due.
- **Refused for now:** with `[transport]`, `[salt]` or a `[replay]` record (the returned water's mass isn't
  carried), and with a swatplus-bmi without the flag, the not-taken read or the saturation-excess read.

swatplus-bmi's interface (its branch `claude/water-table-hold`, 0.17.0, not released):
- `soil_layer__sat-zone_flag`: hly, a state, saved;
- `soil_water__rejected_groundwater_inflow_volume_flux`: hru, m s-1, read-only;
- `land_surface_water__saturation-excess_runoff_volume_flux`: hru, m s-1, read-only;
- the start file's `held_lateral`.

It also notes:
- the layer just above the table percolates as SWAT+'s bottom layer does (times `perco_lim`);
- ET and tile flow from held layers stay SWAT+'s own;
- plant uptake after Hook 1 can leave a held layer slightly below saturation at the pause;
- nitrate and P set with the inflow stay on the layers they were set on (transport is refused here).

Its per-day cost on a copy of the Rappahannock's 33,525-HRU project was 0.146 s with 67,050 layers held, against
0.133 s with none.

Tests are in `tests/test_water_table.py`:
- **Without models:**
  - the flag's rule and its gap, held from the bottom up;
  - the weighted table;
  - the top checks, per HRU and per cell (a lake's cell kept), and the warning for `drain`;
  - the land surface file;
  - the return's placement;
  - the link's day against stand-ins;
  - the config.
- **On one HRU over one MODFLOW 6 cell** (`examples/synthetic/model.py`'s `build_column`, the head driven by a GHB),
  Osu_1hru's HRU made a forest with no management. As it ships it is an irrigated rice paddy, whose saturation excess
  and seepage pass through its ponded water:
  - the held layers fill from the drain and hold;
  - every layer held, then rain spills as saturation excess, and what isn't taken returns as recharge;
  - a table mid-profile with a stiff drain spills nothing on a dry day, and its excess returns as recharge (A);
  - a released layer drains as recharge;
  - the column closes: MODFLOW 6's side and the link to round-off, and SWAT+'s land every day with the runoff
    before its surface lag, so the run's residual is what the lag holds at the end;
  - on the paddy as it ships, the saturation excess is booked to its pond;
  - a table held mid-layer doesn't flap;
  - a table below the profile gives the run without the link, bit for bit;
  - a restart is bit for bit;
  - `held_lateral = "swatplus"` gives more lateral flow.

  These skip without swatplus-bmi's hooks.
- **Against swatplus-bmi's first hook build (4c103a2):** all passed but the mid-profile test, which waited for Hook
  1's change under (A). An apparent gain after a release was the paddy's ponded water, which the first column's
  balance left out (found by swatplus-bmi's session).
- **Against its build for (A) (e7909b2, 0.17.0, not released):** all 25 water-table tests pass, and the whole suite
  passes with the inflow moved before runoff for every run (610 passed): no other test moved past its tolerance.

### The land surface per map row (asked by the Virginia study, approved by Andrew, Nov 27, 2026)

**What the Rappahannock's first coupled run showed** (WY2011-2014, iteration 2's best parameters, swatplus-bmi
e7909b2, MODFLOW 6's top at the profile's bottom):
- The ledger closes: 1.0095e9 m3 due = 0.9120e9 received + 0.0974e9 not taken.
- 171 lake cells keep the DEM top.
- Held layers are rare: 1,178 a day on average, of about 145,000.
- Saturation excess was 0.9e6 m3 in four years (0.06 mm a year). Storm runoff, the soil's fullness before storms and
  ET were the drain rule's.

There are two causes:
- **The profiles.** They are 3 m deep with a bottom layer of about 1.45 m, so the table must rise above 2.3 m before
  anything is held. The study is splitting thick layers and keeping the 3 m saprolite under forest only.
- **The scale.** Each HRU's table is its cells' heads against each cell's mean land surface. The ground that
  saturates (valley bottoms, the strips along streams) lies metres below a 200 m cell's mean, so it looks metres
  drier than it is.

**The option: a `land_surface` file per map row.** Each map row (an HRU's piece of a cell) gets its own land surface,
`L_r`: a CSV with the recharge map's rows in its order (`object`, the cell as the map gives it, `land_m`). It can be
the recharge map's own table, with a `land_m` column. The study writes it from the 10 m DEM over each piece
(`build/maps/hru_land.csv`, 1,025,254 rows: median +0.09 m against the cell's mean, IQR -2.0 to +2.3 m, 5th
percentile -7.6 m).
- **Each piece's profile bottom** is `B_r = L_r - D_h`, where `D_h` is its HRU's profile depth.
- **The table in each piece** is `z_r = h_c - B_r` above that bottom, where `h_c` is its cell's head. Its depth to
  water is `L_r - h_c`, which sets the row's inflow on its layers (`to_layers`, as now).
- **Each HRU's table** is its pieces' `z_r`, weighted by their ground. The flags follow decision 4, as now.
- **The cell's profile bottom** is `E_c`, its pieces' `B_r` weighted by their shares of its ground. That is the cell's
  land surface (its pieces' mean `L_r`) less its HRUs' profiles by share: `profile_bottom_cells` as now. MODFLOW 6's
  top is checked against it, and a lake's or stream's cell can keep its land surface as before.
- **The per-row column replaces the per-cell file,** so the cells' land surface and the pieces' can't disagree.
  `land_surface` takes a per-cell CSV (as built) or a per-row one, told apart by its `object` column.
- **The drain stays per cell, at `E_c`.** It is MODFLOW 6's top, the same package and conductance.

**The drain's water among the pieces: a change this needs, to keep (A).**
- Today a cell's drain water is split among its pieces by ground. That works because every piece has the same table.
- Per row, a piece can be above its table while its cell's drain flows: a hillside piece in a cell whose valley
  bottom is wet. Its share by ground would go to its bottom layer (`to_layers`' path for a table below the profile).
  - If its HRU has no held layers, the water goes in above that piece's table, which (A) rules out.
  - If its HRU has held layers, the water fills them or is returned.
- **Proposed: split by each piece's soil below its table,** `a_r * max(z_r, 0)`. This is gwflow's split within a row
  (by thickness below the table) carried across a cell's pieces.
  - Because `E_c` is the pieces' mean bottom by ground, `sum(a_r * z_r) = A_c * (h_c - E_c)`. A cell whose drain flows
    always has a piece with `z_r > 0`. If rounding ever left none, the split falls back to ground.
  - Where a cell's pieces have the same bottom (the same land and profile), it is today's split exactly.
  - This is [A]: the split could also be by ground among the pieces with `z_r > 0`. The proposed one sends most to
    the lowest pieces, where the table is highest in the soil.

**Does it conserve water?** Yes. Nothing moves that isn't booked today:
- Each cell's split adds to 1, so its whole drain outflow is due in SWAT+ the next day, as now.
- `gw_soil:due` = `received` + `not_taken`, and `not_taken` = `returned`, spread back over the rows it came from
  (`split_back`), recharge the same day, as now.
- The flags move no water. A piece held while its cell's head is between its bottom and `E_c` gets no drain water. Its
  held layers fill from rain and don't drain, so their water leaves by ET, lateral flow (with `held_lateral`) or
  saturation excess, all in SWAT+'s own balance. MODFLOW 6 gets less recharge from that HRU, which is the point.
- Tests:
  - a day against stand-ins, with pieces of one cell at different land surfaces, closes;
  - the split sends nothing to a piece above its table;
  - with every piece at its cell's land surface and equal profiles, a run is the per-cell run bit for bit.

**Against (A):**
- With the split above, no piece above its own table gets drain water.
- Within an HRU, swatplus-bmi's Hook 1 fills its held layers (from the HRU's weighted table) and returns the rest.
- An HRU with no held layers takes the inflow per layer as set: below its wet pieces' tables, but above its own
  weighted table. That is today's case of a table in the bottom layer below its middle, now possible a little higher.
  SWAT+'s single column per HRU can't keep a wet piece's water apart from a dry one's. It percolates back down, as
  recirculation.

**What it doesn't fix, and what it adds:**
- **The HRU's resolution.** Flags are per HRU, so this helps as far as the HRUs separate low ground. An HRU spread
  over valley bottoms and hillsides averages them. HRUs split by landscape position (riparian, valley bottom) take it
  fully.
- **A second pore store under low pieces.** Where a cell's head is between a piece's bottom `B_r` and `E_c`, the
  piece's soil below the table is also below MODFLOW 6's top. That space is counted twice: in MODFLOW 6 as aquifer
  storage, and in SWAT+ as held soil.
  - It isn't a mass error: every m3 is in one ledger.
  - Held means "doesn't drain", not "full", and the drain at `E_c` gives those layers nothing. So they absorb rain that
    would run off saturated ground, and the table doesn't feed their ET.
  - On those pieces it understates saturation excess and groundwater ET, while it cuts their recharge correctly.
  - The overlap is at most `E_c - B_r` high, the piece's depth below its cell's mean for equal profiles. This is the
    lake cells' double store (as built), now on low ground.
- **Not built: a drain per piece.** One DRN entry per map row at `B_r` (the cell's conductance by ground share) would
  give low pieces their groundwater inside MODFLOW 6's solve, even with the head below the cell's top, and the split
  would come out of the solve.
  - It changes each cell's discharge: the drain at the lowest piece pulls the head lower (the valley bottom's
    seepage).
  - It needs the study's DRN package with an entry per row, and the attach check changes.
  - What the held layers can't take still returns as recharge the same day, a loop the solve can't see.
  - This is Andrew's to decide, and not part of this option.

**Cells only partly under HRU ground (after the Rappahannock's first per-row run, Nov 27, 2026).**
- The first run stopped at the top check: 2,035 cells were neither at the profile's bottom nor at the land surface.
  - Example: node 22208, top 994.62 m, its pieces' mean land 1062.22 m.
  - These are mostly cells on the Blue Ridge divide. Their pieces cover only the inside part of the cell, while
    MODFLOW 6's top is the whole cell's 3DEP mean less the profile.
- **The study's proposal:**
  - a per-cell file beside the per-row one (`cell_land_surface`), for the top check and the cell's drain;
  - each piece's own `land_m` for its table and the split.
- **It conserves,** as before: the split still adds to 1, and the not-taken water is still returned.
- **But a drain at the whole cell's top breaks (A) on exactly these cells.**
  - The pieces' mean bottom `E_p` is no longer the drain's elevation `E_c`, so `sum(a_r * z_r) = A_c * (h_c - E_p)`,
    not `A_c * (h_c - E_c)`.
  - On node 22208 the drain at 994.62 m gives water whenever the head is above it. Every piece's bottom is about
    1,059 m, so no piece is wet.
  - The split then falls back to ground, and that water goes into the bottom layers of soils some 60 m above the
    table.
- **As built:**
  - `cell_land_surface` is taken for the top check, and for which cells keep their land surface (lakes, streams).
  - The tables, the split and **each cell's drain** use the pieces: the drain sits at the pieces' mean profile
    bottom, `E_p`.
  - Where a cell is wholly under HRUs, `E_p` is the cell's top within the tolerance, as before.
  - Where it is partly under them, the drain sits above or below the top. Nothing comes up until the head reaches
    the pieces' soil. A start-up note counts these cells and gives the largest offset.
  - Without `cell_land_surface`, the cells' land surface is their pieces' mean, as before.
- MODFLOW 6's top stays the whole cell's (the study's choice, right for MODFLOW 6). On a divide cell the head reaches
  the drain only above the top, where MODFLOW 6 stores by specific storage alone. That is the grid's limit there, not
  a loss.

**As built (Nov 27, 2026):**
- `coupling/gwsoil.py`:
  - each row's bottom, the HRUs' tables and the split from it;
  - `profile_bottom_cells` taking the cells' land surface as their pieces' mean.
- `driver.py`: a `land_surface` file with an `object` column is read per row (`is_per_row`, `read_row_land`).
  - Each row's object and cell must be the recharge map's row's, in its order, and each needs a `land_m`.
  - The study's 1,025,254 rows read in 1.3 s.
  - `summary.json`'s `water_table` block says which land surface the run took (`"rows"`, `"cells"` or `"hru"`).
- The ledger, the restart state and the refusals don't change. The land surface is read at the start, not saved.
- Tests (`tests/test_water_table.py`, 7 more, 32 in all, passing against swatplus-bmi e7909b2):
  - each piece's table and its HRU's;
  - the split, and its fallback;
  - the cells' land from their pieces, and the file per row (by cell or node, the map's own table too, and its
    refusals);
  - a hollow held while its cell is below its top, then taking all the drain's water with none to the rise, and
    closing;
  - pieces at their cells' land surface give the per-cell link bit for bit;
  - the refusals and the config;
  - on the column, a file per row through the driver gives the run without it, to round-off.

### Drain water with nowhere to go, and recirculation counted once (asked by the Virginia study, approved by Andrew, Nov 27, 2026)

**What the Rappahannock's run with the land surfaces showed** (per-row and cell land surfaces, swatplus-bmi e7909b2,
WY2011-2014, iteration 2's best):
- It closes. But of 1.574e9 m3 sent up, 0.866e9 m3 wasn't taken: about 52 mm a year over the basin.
- The held layers of the valley-bottom pieces are full. The drain still gives `C (h - E)` every day, and that water
  goes back as recharge the same day: a loop that moves nothing.
- The recirculation share rose from 0.556 (the per-cell link) to 0.618, while the water that really entered the soil
  fell from 86 to 61 mm a year. Returned water was counted once as water up and again as recharge.

**1. The drain limited to the held layers' room: `cap = "room"` with `water_table`.** Before each solve, cell by
cell:
- `q_c = C_c x max(h0_c - E_c, 0)`: what the drain would give at the day's starting heads (its conductance times
  its auxiliary multiplier, as MODFLOW 6 takes it).
- Each piece's part of it, `w_r = q_c x s_r`, by the split as built at those heads.
- What the piece can take, `t_r`:
  - if its HRU has held layers, `min(w_r, a_r x R_h)`, where `R_h` is the room in the HRU's held layers (saturation
    less water, m, summed over them) at SWAT+'s pause;
  - else `w_r`. Under (A) an HRU with no held layers takes its inflow as set.
- The drain's conductance for the day is `C_c x sum(t_r) / q_c` (unchanged where `q_c` is 0). After the solve its
  water goes to the pieces by `t_r` (by the split as built where every `t_r` is 0).

What it does:
- A cell whose pieces are all full gets conductance 0, and nothing is drawn from MODFLOW 6.
- It opens again by itself as soon as ET, plant uptake or a falling table make room. A cell with no held layers isn't
  limited.
- The room is read at the pause after day d. The solve's water goes in at Hook 1 of day d+1, after that day's ET, so
  the room there is at least what was read.
- On a fixed table the drain settles at the day before's ET, and the held layers stay about a day's ET below
  saturation.

Why this rule, and not the on/off rule or a threshold:
- **On/off** (0 when full, open again on any room) flaps on a steady table with ET.
  - One day's ET of room opens the whole drain.
  - The held layers take that ET and return the rest, and the drain closes again.
  - That is every other day: half the loop left, and half the table's water for ET lost.
- **A threshold on not_taken / due** adds a parameter and flaps around it the same way.
- **Scaling by the share of pieces with room** fixes the mixed cell, but not a full piece's ET.
- **Scaling by the room** is the on/off rule with its threshold at the room itself:
  - no parameter, and nothing to flap;
  - 0 when full, and the full conductance when the room is more than the drain gives.

How it fits:
- It is the drain rule's `cap = "room"` (no cell gives more than its soils can take), applied to the held layers'
  room and to the conductance, not by raising the drain.
- The drain stays at the table's zero, the elevation the flags are measured from. It is set once a day, so MODFLOW
  6 stays implicit within the day, and the lag is the usual one day.
- **What isn't taken now** is only:
  - the head's rise during the day;
  - a held set that changes with the day's heads (a newly held layer's room counts from the next day);
  - float32 room.
  It still returns as recharge under (A).
- **The conductance** is the package's input, taken again where MODFLOW 6 reads a new period's (an entry that differs
  from what was set the day before).
- **Restart.** Nothing new is carried: the room is SWAT+'s saved state, the flags are already carried, and the
  conductance is the input.
- The ledger and its identities don't change. The flows do.
- **`cap` has no default for any rule.** `"room"` is the one recommended with `water_table`. `"none"` is the link as
  built before, every day's excess returned. It is kept for comparison and for (A)'s return path.
- **Reports:**
  - `gw_soil:drains_limited`: the cells whose conductance was cut that day;
  - `gw_soil:drains_closed`: the cells cut to 0.
  - `summary.json`'s `water_table` block gives both, summed over the run as cell-days, and the cap.

**2. Recirculation counted once.**
- The returned water isn't recharge from the soil, and it never came up into the soil. The whole-basin balance and
  `summary.json`'s `recirculation` block take it out of both and book it apart:
  - `recharge_gross` = recharge received less `gw_soil:returned`;
  - `groundwater_to_soil` = sent less `gw_soil:returned`, which is what went into the soil, up to what is in transit
    at the start and the end;
  - `recharge_net` is unchanged;
  - the share is the two's;
  - `recharge_returned` (balance) and `returned_not_taken` (summary) are the returned water.
- **Per HRU** (`[outputs] recirculation`), SWAT+'s percolation and `gwsoilq` never held it:
  - the returned water goes straight into MODFLOW 6's recharge;
  - `gwsoilq` is what Hook 1 put in.
  `recirculation_hru.csv` gets the not-taken water per HRU as a column of its own, `groundwater_not_taken`.
  `balance.recirculation` reports it beside the others (m3 and mm a year), in none of them.
- Without `water_table`, nothing is returned and every number is as before.
- Bookkeeping only: no flow changes.

**As built (Nov 27, 2026):**
- **`coupling/gwsoil.py`:**
  - `held_room` and `room_takes`;
  - `GroundwaterToSoil._limit` before each solve: the conductance and the plan per row;
  - after the solve, a cut cell's water goes to its pieces by the plan.
  - `Models.entry_multipliers` serves several groundwater models.
- **`config.py`** takes `cap = "room"` with `water_table`.
- **`driver.py`:**
  - books `gw_soil:drains_limited` and `gw_soil:drains_closed`;
  - `summary.json`'s `water_table` block gives the cap and both counts as cell-days;
  - the `recirculation` block takes the returned water out and gives it as `returned_not_taken`.
- **`balance.py`:**
  - `recharge_returned`, and gross recharge and groundwater to soil without it;
  - `HruWater` sums swatplus-bmi's not-taken rate per HRU into `recirculation_hru.csv`'s `groundwater_not_taken`;
  - `recirculation` reports it, reading 0 from a file without the column.
- **On the column** (150 days, the stage raised above the surface and lowered again):
  - not taken: 557,924 m3 with `cap = "none"`, 1,081 m3 with `"room"`;
  - taken by the soil: 22,753 m3 and 22,324 m3;
  - the stream within 1%.
  - With the table held mid-profile, it was 658,560 m3 not taken against 14, with the same water taken and the same
    stream to 1e-3. Once the held layers are full the drain stays shut every day: no flapping.
- **On a rising table** the drain opens every other day. A layer newly held at the day's end counts its room from the
  next day: it fills, then the drain is shut until the next layer is held. What the soil takes is within 2% of the
  run without the cap.
- **Tests** (`tests/test_water_table.py`, 8 more):
  - without models:
    - the held room and each piece's take;
    - a full profile shuts the drain, ET's room opens it to that room, a new period's conductance is taken, and room
      for more gives the input's conductance bit for bit;
    - a mixed cell cut to its pieces' room, its water to the piece with room;
  - on the column:
    - a full profile draws nothing from MODFLOW 6 and draws again when ET makes room;
    - the ledger closes;
    - a steady full table stays shut without flapping, with the soil's water and the stream as without the cap;
    - a restart is bit for bit;
    - the recirculation without the returned water, in the balance, the summary and per HRU.

## Held layers with MODFLOW 6's top at the land surface (approved by Andrew Nov 28, 2026, for the Virginia study; built, released in 0.21.0)

An option of the water-table link, opt-in. It holds SWAT+'s layers below MODFLOW 6's water table, as the link does,
on a model whose top stays at the land surface, as the `drain` rule's does. Decision 3 isn't needed.

### Why

- **The profile-bottom top made the Rappahannock's solve stiff.** With MODFLOW 6's top at the profile's bottom
  (decision 3), a head that rises into the soil is above the cell's top. There the cell is confined and stores by
  specific storage alone, almost nothing. The land-surface relief drain sits about 3 m above the top. 7 of 14
  calibration runs failed with MODFLOW 6 not converging within 500 outer iterations, and runs were slower.
- **So on Nov 28, 2026 Andrew turned the link off for the current calibration.** It runs `rule = "drain"`,
  `cap = "none"`, on a model whose top is the land surface.
- **That leaves the loop the link was for.** SWAT–MODFLOW-style couplings let SWAT+ drain groundwater straight back out
  of the soil. In an earlier posterior, 110 of 165 mm a year of recharge came back up (A water-table link, Why).
- **The simpler fix:** keep the `drain` rule's layout and solve, and hold the layers below the table with the same
  hooks. Water that comes up then doesn't percolate back down.
- **Expected effect: small at present.** The Rappahannock's tables mostly sit below its profiles. The calibration
  doesn't use this option. It may be tried on posterior realizations later. Andrew will discuss it with Zach Easton
  (SWAT-VSA) on Dec 2, 2026.

### The setting

`[groundwater_to_soil] rule = "water_table"`, `modflow6_top = "land_surface"`.
- `modflow6_top` is `"profile_bottom"` (the default, the link as built) or `"land_surface"`.
- Without the setting nothing changes. `drain`, `gwflow` and `water_table` runs are bit for bit, and their
  `basin.json`, `summary.json` and ledger columns are as before. The whole-basin balance gains two report keys,
  0 without the setting.
- It is a setting of the water-table link, not a new rule, because everything SWAT+ does is the link's: the flags,
  both hooks, (A), `held_lateral`, the saturation-excess read and the refusals. Only MODFLOW 6's side changes, the
  geometry the `drain` rule already has.
- `top_tolerance`, `land_surface` and `cell_land_surface` describe the profile-bottom layout and are refused with
  `"land_surface"`, so none is silently ignored.

### What changes, against the link as built

- **MODFLOW 6's top is the land surface.**
  - The start-up check of the top against the profile's bottom (`top_problems`, `profile_bottom_cells`) is not made
    under this setting, and only under it.
  - The `drain` rule's warning is made instead: when the top looks like the profile's bottom under most of the
    mapped ground (`looks_like_profile_bottom`), the drain would sit a second profile down.
- **The drain is the `drain` rule's.**
  - Each cell's drain is at its top less the profile depths of the HRUs over it, by their shares of its ground
    (`drain_elevation`). That is the share-weighted profile bottom, inside layer 1. It uses the same package and
    conductance.
  - It is never raised.
  - With `cap = "none"` it gives `C (h - E)` whenever the head is above it.
- **The table is each piece's.**
  - A map row's table is its cell's head above its HRU's own profile bottom under that cell: `z_r = h_c - (T_c - D_h)`,
    where `T_c` is MODFLOW 6's top (the land surface) and `D_h` the HRU's profile depth.
  - Each HRU's table is its pieces', weighted by their ground (`hru_table_height`, per row).
  - The flags follow decision 4 as built: held above the layer's middle, released below its bottom, from the bottom
    up. The one change is to the release, which counts the drain water on its way into the held layers (below, The
    release).
  - With one profile depth per cell, `z_r = h_c - E_c`, the head above the drain.
- **The drain's water goes where the `drain` rule puts it.**
  - It is split among a cell's HRUs by ground (`cell_shares`).
  - Within each HRU it goes into the layers below the table at the depth `T_c - h_c` (`to_layers`).
  - Hook 1 then places it as built: the held layers first, bottom up. Under (A), what they can't take isn't put above
    the table and returns to MODFLOW 6 as recharge the same day (`gw_soil:not_taken` = `gw_soil:returned`).
  - An HRU with no held layers takes its inflow as set, as under `drain`.
- **`cap`** is the water-table link's, not the `drain` rule's.
  - `"room"` cuts each cell's conductance for the day to the held layers' room over it, at the drain's elevation, and
    doesn't raise the drain (`_limit`). Cells with no held layers aren't cut.
  - So a run of this setting with no layers held is the `drain` rule's run with `cap = "none"`, whatever its `cap`.
    The `drain` rule's `cap = "room"` (the drain raised to the room below the table) isn't reproduced.
  - `"none"` returns every day's excess. It is the one to compare with the calibration's `drain` runs.

### What doesn't change

- swatplus-bmi: no change. The flag, Hook 1 under (A), Hook 2, `held_lateral` and the reads are 0.18.0's.
- The ledger's identities:
  - `gw_soil:due` = `received` + `not_taken`;
  - `not_taken` = `returned`;
  - `recharge:received` = `recharge:sent` + `returned`;
  - MODFLOW 6's budget.
- The reports: `gw_soil:held_layers`, `soil:saturation_excess`, `soil:saturation_excess_to_ponds`, and with
  `cap = "room"` `gw_soil:drains_limited` and `gw_soil:drains_closed`.
- **Recirculation is counted once,** as built. The returned water is taken out of gross recharge and groundwater to
  soil alike, in the balance, the summary's `recirculation` block and each HRU's sums, and the share is the two's.
- The refusals: with `[transport]`, `[salt]` or a `[replay]` record, and with a swatplus-bmi without the hooks.

### The solve

- **The drain works against the aquifer's own storage.** It sits in layer 1, below the cell's top, where a
  convertible cell stores by specific yield. A head rising into the soil band is unconfined, as under today's `drain`
  rule.
- This is the layout the calibration already solves with `drain`. The setting adds no new MODFLOW 6 stress: the drain
  is set once a day at a fixed elevation, as under `drain`. With `cap = "room"` its conductance is cut once a day,
  before the solve, as built.
- A head above the land surface is confined above the top, as under `drain`, and reaches the surface only through
  the study's relief drain.

### The overlap: the soil band in both models

- **Mass is conserved.** Every m3 crosses between the models through a booked flow, and each m3 is in one model's
  store at a time.
- **But the soil band's pore space is in both models,** as it already is with `drain`.
  - MODFLOW 6 stores water between the profile's bottom and its top by specific yield.
  - SWAT+'s layers store water in the same band.
  - Under `drain` SWAT+ drains its layers back to field capacity, so the overlap passes in a few days.
  - Held, SWAT+ keeps its held layers and MODFLOW 6 keeps its head in the band. The band can then hold water twice:
    MODFLOW 6's `Sy (h - B)` and SWAT+'s held layers up to saturation.
- **What that does.**
  - Raising the table through the band takes MODFLOW 6's specific yield and also the water the drain sends to fill
    the held layers, so a rising table rises more slowly than either model alone would make it.
  - As the table falls, both stores give their water back: MODFLOW 6's to its drains and streams, SWAT+'s released
    layers as recharge.
  - It doesn't make water, but it can overstate the band's storage by up to the held layers' saturation.
- **How it is booked: `gw_soil:overlap`, m3, a report in no pair, each day after MODFLOW 6's solve.**
  - It is computed per map row whose HRU has a held layer at the day's end (the flags from the day's heads, which
    SWAT+ holds the next day): `Sy_c x clip(min(z_r, D_h), 0) x a_r`. Here `Sy_c` is the cell's specific yield (STO),
    `z_r` the piece's table above its profile bottom, and `a_r` its ground.
  - Above the land surface MODFLOW 6 stores by specific storage alone, outside SWAT+'s soil, so the height is capped
    at the profile.
  - A dry cell counts 0.
  - On a cell wholly under one HRU, it is the cell's `Sy x max(h - B, 0) x area`, up to the top.
- **It is a state, not a flow, so it isn't summed.**
  - `summary.json`'s `water_table` block gives the setting and `overlap_mean_m3`, `overlap_max_m3` and
    `overlap_last_m3`.
  - The whole-basin balance gives `soil_zone_overlap_mean` and `soil_zone_overlap_max` (0 without the account).
- The pieces whose HRU holds nothing are left out. Their SWAT+ layers drain as under `drain`, and that overlap is the
  `drain` rule's own, not this setting's.

### The release, with the drain water on its way (found on the column and approved by Andrew, Nov 28, 2026)

**What a column whose head the drain can move showed.** The general head boundary was made weak (500 or 2,000 m2 d-1,
against the drain's 1e4), so the drain moves the head, and the table was held in the profile. With `cap = "room"`,
held layers flapped: a layer was released and held again within three days, 2 to 6 times in 150 days, and on one run
every day for a week.
1. A layer is held. With `"room"` the drain opens to fill its room.
2. That draw comes out of MODFLOW 6 and lowers its head by about the room over Sy. Osu's layer 5 has 0.04 m of room
   above field capacity at a specific yield of 0.15, so about 0.27 m, more than the half-layer gap of 0.075 m. The
   head falls below the layer's bottom, and it is released.
3. The next day its water arrives at a layer no longer held, and under (A) it returns as recharge. The head comes
   back up, and the layer is held again.

The water never enters the soil. The drain's own draw for a held layer releases that layer. This is the soil band in
both models again: filling SWAT+'s layer takes MODFLOW 6's water out of the same band. With `cap = "none"` the drain
draws every day, so the head stays steady, and nothing flapped.

**The rule.**
- Holding is as built: a layer is held once the table rises above its middle.
- A held layer stays held while the table, counting the drain water on its way into the held layers, is above its
  bottom.
  - Per piece, that water is the day's drain water to it, up to its HRU's held room at SWAT+'s pause times its
    ground: what Hook 1 can put into the held layers the next day.
  - It is added to the piece's table as height in MODFLOW 6, its volume over `Sy_c a_r`.
  - The HRU's table is then its pieces' by ground, as before, and decision 4's release is applied to it.
- The water added back is at most the held layers' room over Sy, the drop the filling causes, so the rule cancels the
  drain's effect on its own flag and nothing else. A table falling for any other reason (MODFLOW 6's boundaries and
  streams, ET, pumping) still releases the layer at its bottom.
- It moves no water. It changes only when a layer is released, under `modflow6_top = "land_surface"` alone.
- It applies to release only. Applied to holding too, it held a layer before the table reached it, and the layer took
  longer to fill.
- A restart carries nothing new. The room is SWAT+'s saved state, and the rows the due water came from are already
  saved.

**On the column.** With the rule, the `"room"` cases have no flaps, and every other water-table test is unchanged. On
the same probe, the link as built (MODFLOW 6's top at the profile's bottom, decision 3) flaps much more with `"room"`:
29 to 279 times in 150 days, against 0 to 3 with `"none"`. Above the top there is almost no storage, so every draw the
room lets through moves the head far. That link isn't changed here. It is the study's to weigh, since a flag that flaps
changes the drain's conductance cell by cell from day to day.

### Restarts

- The link's saved state carries the flags and the rows the due water came from, as built.
- Under this setting it also carries `modflow6_top`.
- A restart whose config says otherwise is refused, because the flags were set from heads measured against another
  bottom. A saved water-table state without the key was `"profile_bottom"`.

### Not part of this option

- **A land surface per map row.** Its pieces' own bottoms below the cell's top would need their own drain split
  (`table_shares`), and it would no longer be the `drain` rule's run. It is refused for now, and could follow if the
  study wants it. (It followed on Nov 28 as a drain per piece, `drains = "piece"`: A soil drain per HRU piece.)
- **The per-piece split by soil below the table.** A shallow-profile piece in a cell whose drain flows gets its
  share in its bottom layer, as under `drain`. If its HRU holds layers, Hook 1 fills them or returns the water.

### Tests (`tests/test_water_table.py`)

- **Without models:**
  - the drain at the share-weighted profile bottom, the table per piece, the flags, the split and the return,
    against stand-ins;
  - with nothing held, the day is the `drain` rule's to the bit;
  - the overlap: held pieces only, capped at the profile, a dry cell nothing;
  - the top check relaxed under the setting only;
  - `cap = "room"` cut at the drain's elevation;
  - a held layer kept while the drain water on its way would put the table above its bottom, and released when even
    that leaves it below;
  - the setting carried in a restart's state and a mismatch refused;
  - the config and its refusals.
- **On the column** (Osu_1hru's forest HRU on one cell, MODFLOW 6's top at its land surface, the head raised by the
  GHB and lowered again):
  - the held layers fill and hold, and every layer held gives no lateral flow;
  - water crossing the table is recharge, and SWAT+'s percolation is MODFLOW 6's;
  - a full profile spills as saturation excess;
  - a released layer drains as recharge;
  - the recirculation is below the `drain` rule's on the same column;
  - SWAT+'s soil and MODFLOW 6's storage close every day;
  - the overlap is reported each day and matches `Sy x min(max(h - B, 0), D) x area` from the heads and the flags;
  - a table in the bottom layer below its middle (the drain flowing, nothing held) gives the `drain` run bit for bit;
  - a restart is bit for bit;
  - a head the drain can move (a weak boundary, the table held mid-layer and mid-profile) doesn't flap, with either
    `cap`.

## A soil drain per HRU piece (asked by Andrew Nov 28, 2026, for the Virginia study; designed before the build; built, released in 0.22.0)

An option of the soil link, opt-in: each HRU's piece of a MODFLOW 6 cell (a map row) gets its own drain, at its own
profile bottom, in place of one drain per cell at the share-weighted profile bottom. For `rule = "drain"`, and for
`rule = "water_table"` with `modflow6_top = "land_surface"`.

### Why

- **The Rappahannock's low flows are too high.** The base run at the starting values carries about 20 mm a year too
  much base flow on low-flow days at Fredericksburg (Q10 13.9 against 7.2 m3/s observed). Screening found two errors
  at once, and this is the second; the first, storm and wet-season flow missing (about 110 mm a year), is being
  screened with parameters.
- **The cause is the scale.** A 200 m cell's land surface is a mean. Its floodplain pieces lie 1-3 m below it, so the
  cell's one drain, at its share-weighted profile bottom, sits 1-3 m below where their roots are. Groundwater rarely
  reaches riparian roots, and nothing takes water near the streams in dry months.
- **The size fits.** Riparian groundwater ET in the literature is 25-50 mm a year.
- **With a drain per piece,** a low piece takes groundwater as soon as the head passes its own profile bottom, and
  SWAT+ can transpire it.
- The study's per-row land surface is already written: `build/maps/hru_land.csv`, 1,025,254 pieces over 104,564
  cells, about 10 a cell (The land surface per map row).

### The setting

```toml
[groundwater_to_soil]
rule = "drain"                           # or "water_table" with modflow6_top = "land_surface"
cap = "none"
package = "soil"
drains = "piece"                         # default "cell": one drain per cell, as built
land_surface = "build/maps/hru_land.csv" # each map row's land surface (object, the cell, land_m), the map's order
```

- `drains` is `"cell"` (the default, the link as built) or `"piece"`. `land_surface` must be given with `"piece"`,
  and per row (an `object` column, the recharge map's rows in its order: `read_row_land`, as built). A per-cell file
  is refused: the setting is about the pieces.
- Without the setting nothing changes: `drain`, `gwflow` and `water_table` (in both top modes) are bit for bit, and
  `basin.json`, `summary.json` and the ledger's columns are as before.
- Refused with `"piece"`, each with its reason:
  - `rule = "gwflow"`: a well, not a drain;
  - `rule = "water_table"` with `modflow6_top = "profile_bottom"`: there MODFLOW 6's top is the cell's profile bottom,
    and the per-row land surface already gives each piece its table, the drain staying per cell (The land surface per
    map row);
  - `rule = "drain"` with `cap = "room"`: the raised drain per piece is not built (the study runs `"none"`);
  - `[transport]`, `[salt]` and a `[replay]` record: not built yet (the mass through each drain);
  - a recharge map that isn't a CSV of cells in the grid's form (`all:`, or `node` columns), and several MODFLOW 6
    models coupled: the drains are written into the run's copy before MODFLOW 6 starts, cell by cell.

### The drains

- **One drain per profile bottom in a cell.**
  - A piece's profile bottom is `B_r = L_r - D_h`: its own land surface less its HRU's profile depth.
  - The pieces of a cell at exactly one `B_r` share a drain. On the study that is rare: about one drain per piece.
  - A drain that is a whole cell (every piece of the cell at one bottom) keeps the input's line as it is. Where its
    pieces also share one land surface (so one profile depth), its elevation is in the `drain` rule's form,
    `L - sum(s_r D_h)`, the same floats; pieces at one bottom from different land surfaces and depths are at that
    bottom. So a run whose pieces are each at their cell's land surface, with one profile depth per cell, is the
    `drain` run bit for bit.
- **Conductance:** the cell's input conductance (the study's `SOIL_LEAKANCE` x cell area) times the drain's share of
  the cell's HRU ground, `C_c x S_g`, where `S_g` is the sum of its pieces' `cell_shares`. The cell's drains add to
  its conductance. A cell with conductance 0 (the study's stream and lake cells) has drains of 0.
- **Written into the run's copy, before MODFLOW 6 starts.** The model's soil package keeps one entry per mapped
  cell, as today, and the study's model doesn't change. Basin Ledger rewrites the package in the run's copy:
  - one entry per drain, in the map's order (each drain where its first piece is);
  - each a copy of its cell's line (elevation, auxiliaries, boundname), with the conductance `C_c x S_g`;
  - every period block the same way, and `MAXBOUND` the number of drains.
  - Each period must list every mapped cell once and no other cell. Text read through `OPEN/CLOSE` is written in
    place. A binary file and a conductance that isn't a number (a time series) are refused.
  - A start-up note says how many drains replaced how many cells' entries.
  - At the first day the package's entries are checked against the drains the map gives: same cells, same order.
- **Elevation, set each day as now:** `B_r`, never raised.
- **A profile bottom below the cell's bottom (layer 1's `BOT`) is clipped to it** (Andrew agreed, Nov 28, 2026).
  - MODFLOW 6's head in a layer-1 cell can't stand below its bottom, so a drain below it would draw at heads the cell
    can't have.
  - Refusing would stop the study: about 1-2% of its pieces have land within 3 m of layer 1's bottom, and some lie
    below it (steep cells, where a piece's DEM mean is far from the cell's).
  - The start-up note gives the count and the deepest clip. The summary and the per-row file say which.
  - The table and the split use the piece's own `B_r`, unclipped.
- **A piece's land surface off MODFLOW 6's top** is noted at start-up when a cell's pieces' mean is more than 1 m off
  it (the count and the worst), so a file in the wrong units or for another grid is seen. It isn't refused: a cell
  partly under HRU ground has its pieces' mean off its top.

### The flows

- **Each drain's flow is MODFLOW 6's,** from its budget (`SIMVALS`), the day's outflow as now.
- **It goes to its own pieces,** by their ground within the drain (`s_r / S_g`; a whole-cell drain by `cell_shares`,
  the `drain` rule's expression).
- **Into each HRU's layers at the piece's own depth to water,** `L_r - h_c` (`to_layers`). So a low piece's water
  goes into the layers below its own table. Where its table is below its profile (the head above its clipped drain,
  below its bottom), the water goes to its HRU's bottom layer, `to_layers`' path as now, counted in
  `gw_soil:to_bottom_layer`.
- **Under `water_table` (`modflow6_top = "land_surface"`):**
  - each piece's table is above its own `B_r`, not `T_c - D_h`;
  - the flags, holding and the release with the drain water on its way are as built, on those tables;
  - the overlap is per piece, on `B_r`, as built;
  - `cap = "room"` cuts each drain's conductance, not each cell's, to what its pieces' held layers have room for,
    and its water goes to its pieces by what each could take (`_limit`, per drain).
- **What it does to the sum.** Per cell, `sum(C s_r max(h - B_r, 0)) >= C max(h - E_c, 0)` at the same head: the
  pieces' drains take at least what the cell's drain would, and more when the head is between the lowest and the
  share-weighted bottom. That is the point (the low pieces take water in dry months), and it also raises the water
  sent up at every head near the profile, so the recirculation rises. The study's calibration weighs it.

### The ledger

- Unchanged: `gw_soil:sent` (MODFLOW 6's soil package), `due` and `received`, with `due` = `received` every day
  under `drain`, and `received` + `not_taken` under `water_table`. The whole-basin balance is unchanged.
- **The per-row report: `outputs/gw_soil_pieces.csv`,** one line per map row:
  - `object`, `node`, `drain` (its entry in the soil package, 0-based), `land_m`, `profile_bottom_m`, `drain_m` (as
    set, after a clip), `clipped` (0 or 1);
  - `sent_m3`, the water it got over the run, `days_taking`, the days it got any, and `sent_m3_01` ... `sent_m3_12`,
    by calendar month, so a study can show what riparian pieces take in dry months.
  - The rows add to `gw_soil:sent`, to round-off.
  - On the study it is about 1 million lines (about 100 MB).
- **`summary.json`** gains a `pieces` block: `drains`, `entries`, `cells`, `pieces`, `clipped`, `clipped_max_m`,
  and the file's name.

### Restarts

- The pieces' totals are saved with the run's state (`gw_soil_pieces.npz`) and carried on, so the report covers the
  whole run.
- The link's saved state carries `drains = "piece"`. A restart whose config says otherwise is refused: the due water
  was split by another rule. A saved state without the key was `"cell"`.
- The drains themselves aren't saved: the run's copy is rewritten from the model and the map at each start.

### The solve

- MODFLOW 6's DRN takes several entries on a cell. Each is linear above its elevation, as one drain is, so the cell's
  outflow is piecewise linear with more, smaller kinks.
- On the study the package grows from about 105,000 entries to about 1 million. MODFLOW 6 fills them each outer
  iteration, so a solve costs a little more, and Basin Ledger's daily work on the rows is as now (its arrays are
  already per row).
- Convergence is watched on the test models. The study's runs are the test that counts.

### Tests (`tests/test_pieces.py`)

- **Without models:**
  - the drains of a cell: pieces at one bottom share one, a whole cell keeps the `drain` rule's drain, conductance by
    share;
  - the package rewritten: one entry per drain, every period, `MAXBOUND`, OPEN/CLOSE, the refusals;
  - a bottom below layer 1 clipped and counted;
  - the flows to their pieces, adding up to each drain's;
  - the config and its refusals.
- **On the column** (Osu_1hru's HRU on one cell, MODFLOW 6's top at the land surface, the head raised slowly by the
  GHB), with two pieces of the HRU at different land surfaces:
  - the low piece takes water first, the high one only once the head passes its bottom;
  - each piece's flow is its drain's in MODFLOW 6's budget, and they add up to `gw_soil:sent`;
  - the ledger and the basin close every day;
  - with both pieces at the cell's land surface, the run is the `drain` run bit for bit;
  - the same under `water_table` with `modflow6_top = "land_surface"`;
  - a restart is bit for bit and carries the pieces' totals.

## A warm start with new parameters (prototype for the Virginia study's calibration trial, Nov 29, 2026; released in 0.35.0)

**Why.** A restart puts SWAT+'s whole saved state back, its parameters with it: SWAT+ keeps both in the same arrays.
A calibration therefore can't restart its realizations from a shared state, and each one starts SWAT+ fresh and runs
warm-up years nobody scores (the Rappahannock's joint calibration: water years 2011-2013 of 2011-2023). swatplus-bmi's
`load_state(path, parameters="own")` (its PR 22, docs/warm-start.md there; in 0.20.0) keeps a saved state's
storages and this run's parameters, by a three-way merge against the two runs' own start-ups.

**The setting.** `Basin(cfg, ..., restart=folder, restart_parameters="own")` (`--restart-parameters own` on the
command line; `"saved"`, the default, is the restart as before). Everything is carried on as in a restart (the
ledger, the series, the rules' memory, the exchange due, the users stepped forward, MODFLOW 6's heads and package
state) except SWAT+'s parameters: SWAT+ starts on the run's own copy, with its `[[parameter]]` changes and `prepare`'s
file edits, and swatplus-bmi merges the saved state into it.

- MODFLOW 6 needs nothing new: a restart already builds (or cuts) the model for the days left with this run's
  parameters written into its files, and sets only the saved heads. So MODFLOW 6's parameters are this run's in
  either restart.
- The run's copy of SWAT+ must start on the saved run's first day (`time.sim`): swatplus-bmi runs forward to the saved
  day without computing it and refuses a state its `time.sim` reaches on another date.
- What Basin Ledger saves of its own (the exchange due, the drain's due, what was held) is state, not parameters, and
  is carried as in a restart. Values set into SWAT+ for the next day before the save are in the saved state, and
  swatplus-bmi keeps them (they differ from the saving run's start-up).
- Refused without `restart=`, with another value, or with a swatplus-bmi whose `load_state` takes no `parameters`
  (`coupling/swatplus.has_warm_start`, read from the signature, so an unreleased build is found).

What it changes about a run is swatplus-bmi's to state (its docs/warm-start.md, "What it changes about SWAT+'s
behavior"): the storages come from one parameter set's history and the parameters from another's.

**Tested** (`tests/test_warm_start.py`, on the synthetic two-way example, 400 days saved after 200): with the saving
run's own parameters it is the unbroken run to the bit (ledger, series, heads); a plain restart with new SWAT+
parameters carries on the saving run's exactly (why the warm start is needed); with new `cn2` and `esco` the flows
after the load are the new set's, the days before the saved run's, and swatplus-bmi's merge report is in the run;
the refusals.

## The routing fix passed through to swatplus-bmi (approved by Andrew Nov 27, 2026, for the Virginia study; built)

**Why.** With `rte_cha` 1 on a daily step, SWAT+ 62.0.1's `ch_rtmusk.f90` resets the stability substeps that
`sd_hydsed_init.f90` computed. Each day becomes one Muskingum step with a substep's coefficients, so every reach delays
about 0.6 day whatever its K. swatplus-bmi 0.18.0 fixes it when a run asks (`routing_fix = "muskingum_daily"` in its
start file; its `patches/62.0.1/0004`). The fix is swatplus-bmi's, as a wrapper's bug fix; Basin Ledger only passes the
setting on.

**The setting.** `[swatplus] routing_fix = "muskingum_daily"` (or `"none"`), checked on read, refused before
swatplus-bmi 0.18.0.
- Set, Basin Ledger writes it into swatplus-bmi's start file (`swatplus-bmi.toml` in the run folder): the project,
  then `held_lateral` when the water-table link is on, then `routing_fix`.
- Unset, nothing changes. A run without the water-table link starts SWAT+ from its project folder, as before, and the
  link's start file is the same bytes. `summary.json` gives the setting when it is set.

**Restarts.** swatplus-bmi's saved state carries the setting, and a load takes it whatever the start file says: a state
saved with the fix goes on fixed, and one saved before 0.18.0 (or without the fix) goes on as stock. So Basin Ledger
saves the setting in `basin.json` and refuses a restart whose config says otherwise. A `basin.json` without it was
saved unset, which is `"none"`.

**Tested** (`tests/test_routing_fix.py`): the setting and its refusals; the start file's lines and their order, and the
water-table link's file as it was; on the synthetic example with Muskingum routing, the key reaching the start file and
SWAT+ routing cha01 differently (a year's daily outflow, its centroid 5 days earlier), and no start file unset; refused
before 0.18.0; a restart refused against another setting either way, and with the same one matching the unbroken run
to the bit. How the fix routes is swatplus-bmi's to test (its `tests/test_routing_fix.py`).

## The channel surface passed through to swatplus-bmi (approved by Andrew Dec 6, 2026, for the Virginia study; built, released in 0.35.0)

**Why.** SWAT+ 62.0.1 puts rain and evaporation on each channel's bankfull width times its length, and its HRUs tile
the whole routing unit, so the channels' footprint is counted twice: as land, and again as channel, whose rain reaches
the outlet whole. On the Rappahannock (about 1% of the basin in channel surface) that rain was 1.92 million m3 on
2002-08-28, a dry spell's storm, more than the day's simulated outflow at the outlet. swatplus-bmi's patch 0006 puts
neither on the channel when a run asks (`channel_surface = "land"` in its start file); the footprint's rain and
evaporation are then the land's alone. The fix is swatplus-bmi's; Basin Ledger only passes the setting on.

**The setting.** `[swatplus] channel_surface = "land"` (or `"swat"`, stock), checked on read, refused on a
swatplus-bmi without the patch (0.23.0 and later, or a checkout whose start file reads it). Unset is stock and changes
nothing: no start file unless another option wants one. Set, it goes in swatplus-bmi's start file after
`routing_fix`, and `summary.json` gives it. Whether coupled runs should default to `"land"` is Andrew's to decide;
for now each study sets it.

**Restarts.** As the routing fix: swatplus-bmi's saved state carries the setting and a load takes it, so Basin Ledger
saves it in `basin.json` and refuses a restart whose config says otherwise. A `basin.json` without it was saved unset,
which is `"swat"`.

**The channel books.** With `"land"` the channels' rain and evaporation are 0 and each day still closes; with stock
the books count the rain as an inflow (SWAT+'s Channels' own books, above).

**Tested** (`tests/test_channel_surface.py`): the setting and its refusals; its place in the start file; on the
synthetic example, `"land"` in the start file and `summary.json`, the channels' rain booked under stock and none with
`"land"`, every day closing both ways, and no start file unset; refused without the patch; a restart refused against
another setting either way, and with the same one matching the unbroken run to the bit.

## Groundwater budgets by area (asked Nov 29, 2026, for the Virginia study; built, released in 0.23.0)

**Why.** The Rappahannock's open question is that recharge and the drought low-flow floor move together. Where an
increment between gages gets its groundwater, and where it goes, was answered by hand: a zone budget from a budget
file MODFLOW 6 saved only on the run's last day. A budget by area every day, on every run, answers it for every day
and every run, and closes the way the rest of the ledger does.

**The setting.** `[budget] areas = "areas.csv"`, or a list of files; one groundwater model (several coupled together,
or a model with a GWF-GWF exchange, are refused: the exchange's flow into the cells isn't in an area's budget yet).
Each file names areas in one of two forms (`budget.py`):

- cells: `area, layer, row, col` (DIS), `area, layer, icell2d` (DISV) or `area, node`; without `layer`
  (`area, row, col` or `area, icell2d`), every active layer of that column;
- channels: `area, channel`, SWAT+'s channels and reservoirs by name. The area is the columns of cells under the HRUs
  that route to them. Each HRU's surface runoff is followed through its routing units (`rout_unit.def`, `.ele`,
  `.con`, or its own outputs in `hru.con`) to its channels and reservoirs, with the units' shares (salt's reader of
  SWAT+'s routing). Each column's HRU ground is the recharge map's (by HRU; the map as read, not scaled to SWAT+'s
  areas). A column goes to the area that holds more than half of its ground, with every layer under it. A column no
  area holds more than half of is in none (counted at start-up).

Areas don't overlap: a cell in two areas, or a channel in two, is refused. A name is not empty, has no `:` and isn't
`outside`.

**Areas between gages.** `budget.gage_increments(project, {area: channel})` (or `basinledger increments PROJECT
AREA=CHANNEL ... --out areas.csv`) gives each gage's increment: the channels and reservoirs upstream of the gage's
channel, itself included, less those upstream of the gages above it. Upstream follows chandeg.con's and
reservoir.con's outflows, so a reservoir and the channels above it are in the increment they drain to, and so are the
routing units that drain to the reservoir.

**The budget.** Each day after the solve, from MODFLOW 6's memory, m3 for the day, positive into the area's
groundwater, as `budget:<area>:<term>`:

| Term | From |
|---|---|
| `recharge` | RCH packages' SIMVALS: SWAT+'s recharge and the model's own |
| `storage_sy`, `storage_ss` | STO's STRGSY and STRGSS per cell: water released from storage, positive |
| `rivers` | RIV and SFR packages, other than a lake's |
| `drains` | DRN packages other than the soil's: the exchange's seepage and the model's own drains |
| `soil_drains` | the `[groundwater_to_soil]` package |
| `lakes` | LAK packages, `[[lakes]]`' packages and `[exchange] lakes`' river package |
| `wells`, `users_wells`, `users_ground` | WEL and MAW entries: the model's own, users' wells (`[[wells]]`), returns to the ground (`[[ground]]`) |
| any other | by package type (`ghb`, `chd`, `evt`, `uzf`, ...) |
| `sides` | FLOWJA at each horizontal face between a cell in the area and one not in it (IHC > 0) |
| `top_bottom` | the same at vertical faces, for an area that isn't whole columns |
| `from:<other>` | of those faces, the net from each other area, or `outside` (cells in no area) |
| `closure`, `closure_share` | the terms' sum; it over the sum of their sizes, at least 1 m3 |

FLOWJA is FLOW-JA-FACE in memory, so no budget file is needed. At a cell's own position it holds the cell's residual,
and at each other position the flow across the face into the cell. A face's two values are equal and opposite, so the
faces inside an area cancel and its closure is the sum of its cells' residuals: MODFLOW 6's own, to the solver's
precision. `closure_share` is held to zero within 1e-6 every day, as the whole model's is, and a day it isn't stops
the run. A term that left a package out would show here. What one area gets across a shared face, the other gives:
`from:b` of area a is `-from:a` of b.

The areas are built at start-up (`basinledger check` lists each one's cells and any problem under `[budget]`), and
each package's term on the first day, once MODFLOW 6 has its entries. The budget keeps no state of its own, so a
restart needs nothing saved. A replay (`--replay`) doesn't solve the flow, so it has no budgets.

**Checked on the Rappahannock (Nov 29, 2026).** On the base run's last day (Sep 30, 2023), from its budget file (the
code's own `AreaBudget` on the file's FLOW-JA-FACE and package records, the areas by `build_areas` from the run's SWAT+
project and the recharge map; nothing rerun):

- the hand-built lower area's 360 channels give the hand budget to its digits: rivers -2.421 m3/s, soil drains
  -0.759, drains -0.105, users' wells -0.132, specific yield +2.311, recharge +0.887, specific storage +0.054, sides
  +0.108. Two small terms the hand table left out close it: returns to the ground +0.037 and lakes +0.021. The
  closure is -2e-10 of the gross flow, MODFLOW 6's own residual in those cells;
- `gage_increments` gives cha1029 less cha0295 and cha0783 404 bodies: the 360, 6 reservoirs (res26, 27, 28, 30, 32,
  33) and the 38 channels above them. The hand list stopped at the reservoirs. With them the area has 33,419 columns
  in place of 29,810, and its day is rivers -2.616, soil drains -0.899, specific yield +2.671, recharge +0.953 and
  sides +0.012 m3/s (closure -2e-10).

**Tested** (`tests/test_budget.py`): on a two-layer model alone, through libmf6, with three areas covering the grid
(the west columns; the east's top layer; its bottom layer), each area's budget closes every day and its closure is
MODFLOW 6's own residual in its cells; each shared face is equal and opposite; the areas' terms add up to the model's;
the sides and storage are the budget file's (read with flopy, as a zone budget by hand reads it); cells in no area are
`outside`; a column leaves inactive cells out; overlaps, bad names and forms refused. Channel areas against a stand-in
SWAT+ project: a gage's increment through a reservoir, three gages nested, the majority rule (a split unit, a column
split evenly in none, a reservoir's units its area's), and channel areas on the grid. The config and the command line.
In coupled runs of the synthetic example (Osu_1hru over the small aquifer, the soil's drain and a user's well): two
halves close every day and share their side; the river is the west's and the well the east's; their recharge, soil
drains and storage add up to the ledger's; a channel area under the one HRU is the whole model. `check` lists an
area's problem.

## Riparian groundwater ET at stream cells (asked Nov 29, 2026, for the Virginia study; designed before the build; built, released in 0.24.0)

### Why

- **The drought floor is too high.** On Fredericksburg's driest 20% of days (WY2014-2023, mostly July to November)
  the Rappahannock gives 14.1 m3/s against 7.0 observed. Nearly all of it is groundwater released from storage.
- **The gap is the size of riparian groundwater ET.** 7.1 m3/s is 0.15 mm a day over the domain. Riparian
  groundwater ET in the literature is 25-50 mm a year (Rutledge and Mesko 1996; Sanford and others 2012).
- **Nothing in the coupled model takes it.** Coupling turns off SWAT+'s revap, and MODFLOW 6 has no groundwater ET
  near the streams. The soil link (`[groundwater_to_soil]`) puts groundwater in the soil only where the head reaches
  the profile's bottom. Under a 200 m cell's mean land surface, that is rare at the streams.
- **The scale.** The study's EVT tests put the ET surface at the cell's mean land surface. There the water table is
  below the roots, and EVT took 17 mm a year. A riparian strip's roots are near the stream's water, so its surface
  is the stream bed, and only the strip's share of the cell transpires.
- **Why it matters for this study.** It asks whether data center wells deplete streams, and drought low flow is
  where pumping shows most.

### The setting

```toml
[riparian_et]
cells = "riparian.csv"     # the stream cells: the cell (layer, row, col | layer, icell2d | node), surface_m, length_m
width_m = 30.0             # the strip's width on each side of the stream, m [A]
extinction_depth = 3.0     # m below the surface, where the strip's ET stops [A]
# package = "riparian"     # the EVT package Basin Ledger adds to the run's copy (default "riparian")
# leaf_on = [0, 0, 0, 0.5, 1, 1, 1, 1, 1, 1, 0.5, 0]   # twelve monthly factors on the day's rate, January first
```

- `surface_m`: the stream bed's top in the cell, m. The study gives it, as its riparian test does (the RIV bottom
  plus its bed thickness). Basin Ledger doesn't know a bed's thickness, so it doesn't derive the surface.
- `length_m`: the stream's length in the cell, m.
- The strip's share of the cell is `2 x width_m x length_m / cell area`. It is held to the HRU ground in the cell:
  the strip is a part of that ground. A start-up note counts the cells held to it.
- Needs SWAT+, MODFLOW 6 and `[recharge] source = "hru"` (each HRU's ground in each cell).
- Refused for now:
  - with several groundwater models coupled;
  - with `[transport]`, `[salt]` or a `[replay]` record. EVT takes water and leaves its mass behind, and the
    transport side isn't built.

### What it does

Each day, after SWAT+'s day and before MODFLOW 6's solve of the same day:

1. **Each HRU's unmet demand:** `d_h = max(0, PET_h - ET_h)`, from SWAT+'s day just run, m a day. It is what the
   HRU's plants, soil and canopy wanted and didn't get. SWAT+'s own gwflow takes groundwater ET from the same
   quantity (`etremain = pet_day - etday` in `hru_control`, used by `gwflow_gwet`).
2. **Each stream cell's demand:** the mean of `d_h` over its HRU pieces, weighted by each piece's ground (the
   recharge map's rows, as read). A cell with no HRU ground has none.
3. **The day's maximum rate:** EVT's `RATE` in the cell is the strip's share times that demand. MODFLOW 6 multiplies
   it by the cell's area, so the most the strip can take in a day is its own area times the demand.
4. **The solve.** MODFLOW 6's EVT, implicit in the solve: the full rate with the head at or above the surface, falling
   linearly to nothing at `extinction_depth` below it. The surface and the extinction depth are fixed for the run.
5. **After the solve:** what EVT took is booked.

The strip is taken to be the cell's HRUs in proportion to their ground in it [A]. The strip's ET is then SWAT+'s ET
on that ground plus EVT's groundwater, and that is never above PET. Per HRU, the groundwater ET over its pieces is
never above its unmet demand times its ground.

Same day, no lag: SWAT+ runs day d before MODFLOW 6 does, so day d's demand sets day d's rate. A restart needs
nothing saved: the rate comes from the day being run, and the package is written into the run's copy at every
start.

### Next to the soil link, and what can't be counted twice

Today `coupling/existing.py` refuses EVT with `[groundwater_to_soil]`. The model's own EVT has a rate of its own, which
doesn't know what SWAT+'s plants already took. With the link they draw groundwater from the soil as well, so the two
together can exceed PET.

The riparian package's rate is the demand SWAT+ left. So the refusal is lifted for it alone:
- **The model's own EVT stays refused with the link**, as now.
- **The model's own EVT on a riparian cell is refused** with or without the link: the cell would have two ET rules.
- Off those cells, without the link, the model's own EVT stays a note, as now.

**The overlap: a stream cell where the drain sends groundwater up into the soil, and the strip transpires.** Both
act, on the same cell, in the same solve. Nothing is cut or switched off. What makes this safe:
- **The water.** The soil drain's outflow and EVT's are two boundary flows out of the cell, each taken once in
  MODFLOW 6's budget. The drain's goes to SWAT+'s soil the next day (`gw_soil:sent`); EVT's leaves the basin as ET
  (`riparian_et:taken`). The groundwater closure has both.
- **The demand.** The drain's water is in SWAT+'s soil the next day, and what SWAT+'s plants take of it is in that
  day's ET. That lowers the unmet demand EVT may take that day. A plant's demand is met once: from the soil,
  including groundwater the drain sent up, and only then from the water table under the strip.
- **The head.** Both outflows lower the same head, inside the same solve. A strip that transpires leaves less for
  the drain.

Rejected:
- **Turning EVT off where the drain flows.** That would take riparian ET away where the water table is shallowest.
- **Taking the drain's water off the demand the same day.** It is in SWAT+'s soil only the next day. By then
  SWAT+'s ET has it, so taking it off again would count it twice the other way.

The test runs the soil link's column with the strip on. Both flow on the same days, the strip never takes more than
the unmet demand, each flow is MODFLOW 6's once, the column closes, and the drain sends up less than without the
strip.

### The ledger

New accounts, m3 a day:
- `riparian_et:demand`: the strip's share times the unmet demand, over the riparian cells. The most EVT may take.
- `riparian_et:taken`: what EVT took out of the aquifer, positive.
- `riparian_et:above_demand_share`: `max(0, taken - demand) / max(demand, 1 m3)`, held to zero within 1e-9 every
  day. MODFLOW 6's EVT never takes more than the rate times the area, so a day above it stops the run.

The package is a link's, so `groundwater:boundary:riparian` is zero. Its flow is in MODFLOW 6's closure
(`groundwater:closure_share`, to 1e-6, as now). Elsewhere:
- **An area's budget** (`[budget] areas`) gets the term `riparian_et`.
- **The whole-basin balance** reports `groundwater_et_riparian`, out of the groundwater in its residual, and
  `et_total` (SWAT+'s ET on the land plus it).
- **`summary.json`** gets a `riparian_et` block: the cells, the strip's area, the demand and the take over the run.

### swatplus-bmi's side

Nothing new is needed. swatplus-bmi already exposes both (0.13.1 and 0.18.0, from SWAT+ 62.0.1's `hru_control`):
- `land_surface_water__potential_evapotranspiration_volume_flux`: HRU, m s-1, read-only. SWAT+'s `pet_day` (after the HRU's
  `pet_co`), from `hwb_d%pet`.
- `land_surface_water__evapotranspiration_volume_flux`: HRU, m s-1, read-only. `hwb_d%et = ep_day + es_day + canev`:
  transpiration, soil evaporation (with a ponded HRU's water) and canopy evaporation.

Both are the day just run, read at the pause, so they are day d's when MODFLOW 6 solves day d. Caveats, none of them
gaps in the interface:
- They are SWAT+'s 4-byte reals, in mm a day.
- PET is SWAT+'s reference PET, not the riparian canopy's. `PET - ET` on a sparse or dormant canopy is demand the
  strip's trees may not have. It is the same quantity SWAT+'s gwflow uses. The width and the extinction depth are
  where a study fits the take.
- The strip is part of an HRU, so its ET in SWAT+ is the HRU's. A strip with its own vegetation would need its own
  HRUs, which is the project's choice, not swatplus-bmi's.

### For Andrew to decide

1. **The width is calibrated.** It is one number for the basin. A calibration parameter for it is the next step
   (a `riparian_et` parameter on `width_m`), not part of this build.
2. **The demand is PET - ET as SWAT+ computes it** (above). Another demand, such as reference ET by month as in the
   study's test, would be a setting to add. `leaf_on` (below) shapes it by month.

### Leaf on (added Dec 7, 2026, for the Rappahannock study; released in 0.35.0)

**Why.** A dormant HRU leaves most of PET unmet because its plants aren't growing, not because it is short of water,
so `PET - ET` alone is largest in winter: the Rappahannock's drain-cell test took 68% of the strip's water November
to April, when riparian trees are bare.

**The setting.** `leaf_on`, optional: twelve numbers, January first, each 0 to 1. The day's rate is the strip's
share times each cell's unmet demand times its month's factor. Without it every factor is 1, and the run is as
before. Checked on read (twelve numbers, each 0 to 1) and again by the link.

**What it changes.** Only the rate set on the package, so `riparian_et:demand` (the most EVT may take) is scaled with
it and the take is still held to it; the ledger's terms and checks are the same. `summary.json`'s `riparian_et`
block gives the factors (`null` without them). The month is the model day's, from the run's start and its day count,
so a restart takes the right month.

**Tests.** A stand-in link's rate at factor 0, 0.5 and 1 against its rate without `leaf_on`, and refused without the
day's month; the link and the config refuse eleven factors, one above 1 and one below 0, and the config a string.

### As built (Nov 29, 2026)

`coupling/riparian.py` (the cells file, the package, the strip's shares, the demand, the day), `[riparian_et]` in
`config.py`, the driver's day and takeover, `existing.riparian_problems`, the balance, `capture` and the summary.
The package's flow is in the ledger as planned. The surface and the extinction depth are set in memory each day with
the rate, in the model's units, so a model not in metres takes them right too.

### Tests (`tests/test_riparian.py`, 36 passing)

Without models: the cells file in each grid form and what it refuses; the strip's share and its hold to the HRU
ground; the demand from stand-in PET and ET (negative demand clipped, the ground weighting, the map's HRUs in another
order than swatplus-bmi's, a cell with no ground); the rate, surface and depth set; the package as written, and
refused under a name the model has or in the other grid's form; the config and its refusals; the takeover's
refusals (the model's EVT with the link, the model's EVT on a riparian cell, the riparian package with the link
accepted).

Through libmf6, on a small model alone: the package as written runs, and the rate, surface and depth set in memory
are what MODFLOW 6 solves with (the full rate with the head above the surface, half of it half way down, none
below).

On the soil link's column (Osu_1hru's one HRU over one MODFLOW 6 cell, the head driven by a general head boundary;
MODFLOW 6's top at the land surface and `rule = "drain"`, as the study runs; the bed 0.2 m below the profile's
bottom, the strip's share 0.19):
- **identity at share 0:** with `width_m = 0`, the run is the run without `[riparian_et]`, bit for bit: heads,
  SWAT+'s ET and flow, and every ledger account the two share;
- **the cap:** every day the demand is the strip's area times SWAT+'s own PET - ET (read at the pause), the take is
  never above it, all of it with the head above the bed, less part way down, and nothing with the head below the
  extinction depth (142 days of 150 with demand; 366 m3 taken);
- **mass balance:** MODFLOW 6's closure every day, `groundwater:boundary:riparian` zero, and the whole-basin
  balance's groundwater residual with the riparian ET in it within 1e-6 of the gross flow;
- **with the soil link:** on 91 days both the drain and the strip flow. Each is its own MODFLOW 6 flow in its own
  account. The strip's SWAT+ ET plus its groundwater ET is never above its PET. With the link, SWAT+'s ET is higher
  and the strip's demand lower than without it. The drain sends up less with the strip on (532,022 m3 against
  532,047);
- **a restart** halfway is the unbroken run bit for bit.

On Osu_1hru over the synthetic 10 x 10 aquifer with its soil drain, the strip on the river's ten cells: each area's
budget has the strip's ET as its own term (`riparian_et`), the ledger's, and closes with it.

Not tested here: a one-cell grid's `[budget] areas` fails (the grid has no connections). That was there before this
build, and the area test runs on the 10 x 10 aquifer instead.

## The unsaturated zone through MODFLOW 6's UZF (asked Dec 6, 2026, for the Dowagiac study; built Dec 6, released in 0.34.0)

### Why

- **The Dowagiac's water table is deep.** By area 13% of its domain is within 3 m of the land and 59% within 12 m
  (dowagiac-basin-study, MF6_BUILD.md, "The unsaturated zone"). Its check of SWAT+'s own daily percolation through
  1-D UZF columns found the recharge delay (`[recharge.delay]`) good to about 3 m and wrong below 6 m: UZF moves the
  spring percolation peak to the summer and autumn at 6 m and to any month at 12-22 m, which no fixed linear store
  follows (the kinematic wave travels faster when it is wetter).
- **Nitrate decides it.** Andrew chose UZF, with UZT for transport, on Dec 6: the water, and the nitrate in it, takes
  about 5-18 years through 6-22 m of outwash and till; a store fitted to the pressure wave would bring nitrate years
  early. UZT is the next step, built on this link.
- **Basin Ledger refused UZF until now** (`coupling/existing.py`): a UZF package left as the model's takes
  infiltration of its own, which is recharge again.

### The setting

```toml
[recharge]
source = "hru"
package = "rch"                    # recharge on the cells without UZF, and the water that goes straight in
map = "maps/hru_cells.csv"

[recharge.uzf]
package = "uzf"                    # the model's UZF package, in the run's copy
cells = "maps/uzf_cells.csv"       # optional: the cells with UZF (layer,row,col | layer,icell2d | node)
sy_tolerance = 1e-6                # optional: how far SY may differ from thts - thtr in a UZF cell
closure_rtol = 1e-6                # optional: UZF's own budget, held to this share of its day's water
```

- **Which cells.** A cell whose node has a UZF land entry (LANDFLAG 1) takes its share of SWAT+'s percolation as
  UZF's infiltration (FINF); every other mapped cell takes it as recharge, through `[recharge.delay]` if that is set.
  So the choice is made per cell, where the study builds UZF (for the Dowagiac: where the water table is deeper than
  about 3 m). `cells` writes the choice in the study's TOML, and the start-up holds the model's land cells equal to
  it, naming the cells that differ either way. Without it, the model's land cells are the choice, and the start-up
  says how many.
- **The mix is the Dowagiac's plan** (Andrew, Dec 6): UZF on the cells whose water table is deeper than 3 m in the
  basin and the South Branch Paw Paw's gage basin, the delay on every other cell, a ring of about 7,400 cells around
  the basin among them (dowagiac-basin-study, MF6_BUILD.md, "The ring kept, on the store"). Each cell's recharge goes
  whole one way or the other; the groundwater below joins them, and its lateral flow across the seam is MODFLOW 6's
  own. **Switching cells** (the study's check with the ring on UZF) is the cells file and the model's UZF package,
  written from one list (the example's `write_uzf_cells` and `build_uzf(cells=...)`); `[recharge.delay]` may give a
  tau on every cell, UZF's too, where it is unused, so the delay's map stays as it is.
- **The recharge package stays.** It must still have an entry on every mapped cell, UZF's too: the water that goes
  straight to the water table (groundwater the soil didn't take, a site's infiltration, a closed depression's water)
  goes in through it, as before. On a UZF cell the surface model's part is zero.

### What it does each day

- **Infiltration.** After SWAT+'s day, each cell's percolation (m d-1, through the HRU-to-cell map, as for recharge)
  is set on its land entry's FINF in MODFLOW 6's input memory (`__INPUT__/<model>/<uzf>/FINF`), which UZF copies into
  its cells when the solve starts. The rest of the cells go to the recharge package as before. Nothing else in UZF is
  set: its cells' properties, chains and waves are the model's.
- **Below layer 1.** A land cell may be chained (IVERTCON) to UZF cells below it, so the unsaturated zone continues
  into layers 2 and 3 where the water table is there. MODFLOW 6 passes the water down the chain inside its solve and
  puts it into the groundwater at the cell where the water table is.
- **What UZF does with it.** Into storage in its waves, down to the water table (UZF's flow into the groundwater,
  booked in MODFLOW 6's budget as UZF-GWRCH), or rejected where the cell can't take it (infiltration faster than
  VKS, or the water table at the land).

### The checks at start-up (refused, all listed at once)

- **Storage where the water table can sit.** Every UZF cell's node has convertible storage (STO ICONVERT 1), and its
  specific yield equals the cell's thts - thtr (within `sy_tolerance`). UZF places the water table by specific
  yield, so over a layer with confined storage the chain goes wrong: in the Dowagiac's one-column test it emptied
  its whole profile on the first day and gave nothing after (118 m3 on day 1 against 8.2 of infiltration;
  `scripts/uzf_chain_column.py`); in the synthetic aquifer, layer 2 confined, it gives the groundwater nothing at
  all and the infiltration piles up in UZF's storage (`tests/test_uzf.py`). The two are one parameter: a study calibrates them together. NPF's ICELLTYPE may
  stay 0 (transmissivity fixed), as the Dowagiac keeps it.
- **ET is SWAT+'s.** UZF's own ET (SIMULATE_ET, UNSAT_ETWC, UNSAT_ETAE, LINEAR_GWET, SQUARE_GWET) is off:
  SWAT+'s plants take the soil's water, and riparian or groundwater ET has links of its own.
- **No seepage through UZF** (SIMULATE_GWSEEP off). Groundwater at the land goes through the seepage drains to
  SWAT+'s channels, or up into the soil (`[groundwater_to_soil]`); UZF's seepage would have nowhere stated to go.
- **No mover, no area multiplier.** The rejected water stays in UZF's budget (below), and a land cell's area is its
  cell's, so the infiltration set is the volume taken.
- **One land entry per node, and every land entry on the recharge map.** Basin Ledger sets every land cell's
  infiltration; a land cell SWAT+'s map doesn't reach would get none.
- **Transient throughout.** UZF's waves start at the first transient period, and a steady period resets them.
- **Not built yet, refused by name:** UZF with `[salt]`, with `[replay]`, at MODFLOW 6's own steps, and with several
  groundwater models coupled. With `[transport]`, UZT carries the mass (since Dec 7, 2026; "Mass through the
  unsaturated zone" below).

### The ledger

| Account | What |
|---|---|
| `recharge:to_uzf` | SWAT+'s percolation on UZF's cells, set as infiltration |
| `recharge:to_rch` | the rest of it, to the recharge package (through the delay if set) |
| `uzf:applied` | what UZF took as infiltration (its APPLIEDINF) |
| `uzf:to_water_table` | what UZF put into the groundwater (its flow into MODFLOW 6's cells) |
| `uzf:storage_change` | the change in UZF's water (its STORAGE term), positive a gain |
| `uzf:rejected` | infiltration UZF couldn't take, out of the coupled models (below) |
| `uzf:residual`, `uzf:closure_bound` | UZF's own budget: applied less the three above, and the tolerance it is held to |
| `uzf:in_storage` | UZF's water at the day's end, a state (not summed) |

Every day: `recharge:sent` = `recharge:to_uzf` + `recharge:to_rch`; `recharge:to_uzf` = `uzf:applied`; and
`uzf:applied` = `uzf:to_water_table` + `uzf:storage_change` + `uzf:rejected`, within `closure_rtol` of the larger of
UZF's gross flow that day and the water it holds, floored at 1 m3 (UZF's own budget closes to about 1e-7 of its infiltration, not to the bit: its storage is the water
content averaged over the thickness, its recharge the waves' arrivals; on a dry day with nothing applied the
residual is a few 1e-5 m3 of a profile's water, so gross flow alone is too small a scale). `recharge:received` is what MODFLOW 6's
groundwater took as recharge, the recharge package's and UZF's flow into the cells together, so the groundwater's
budget and the balance count it once; `uzf:to_water_table` is one of its senders. With `[recharge.delay]`, the delay
takes `recharge:to_rch` in place of `recharge:sent`.

**Rejected infiltration** is reported, not lost: `uzf:rejected` leaves the coupled models, the summary gives its
total and its share of the infiltration, and the basin balance carries it on the link's side. Where the water table
is deep enough for UZF it should be near zero; a study that sees more has UZF on cells it shouldn't, or VKS too low.
Sending it to SWAT+'s channels as runoff would need a map from cells to channels, which isn't built.

The summary's `recharge_uzf` gives the cells (land and chained), the run's infiltration, flow to the water table,
rejected water and residual, UZF's water at the start and end, and the day with the largest closure share. The basin
balance carries `uzf_storage_gain`, `uzf_rejected` and `uzf_residual`.

### Restarts

UZF's state is its waves: each cell's wave depths, water contents, fluxes and their count (UZDPST, UZTHST, UZFLST,
UZSPST, NWAVST), its water table at the last step's end (WATAB, WATABOLD) and its water content (WCNEW, WCOLD).
Saved in `uzf.npz` beside the heads, the wave arrays kept only as far as the most waves any cell holds (full they are
cells x NWAVESETS x NTRAILWAVES: 1.6 GB on the Dowagiac's grid). MODFLOW 6 resets the waves at its first period, so
a restart puts them back after the first day is prepared and before it is solved. Tested bit for bit against the
unbroken run, MODFLOW 6 alone and coupled to SWAT+; started cold instead, the flow to the water table over the days
after differs by more than 1%. A restart across a change of the setting is refused either way, and so is a saved
state whose cells or shapes don't match the model.

### Tests

`tests/test_uzf.py`, on the synthetic three-layer aquifer (`examples/synthetic/model.py`'s `build_uzf`, the water
table in layer 2 about 6 m down, UZF land cells in layer 1 chained into layers 2 and 3 on seven of ten columns;
`examples/synthetic/uzf.toml` couples it to Osu_1hru): the setting read and its refusals (unknown keys, transport,
own steps, cells listed twice); every start-up check refusing on a model built to fail it (ET, seepage and mover
together; confined storage under a chained cell; SY against thts - thtr; the cells against the model's land cells and
the recharge map; a package that isn't UZF; a steady period; a model with UZF and no link); the chain putting the
water into layer 2, the run's infiltration = flow to the water table + storage kept + the residuals, to 1e-12;
layer 2 confined giving the groundwater nothing; restarts bit for bit, alone and coupled, and refused on a changed
setting or a mismatched state; `[recharge.delay]` on the other cells only; the mix as the Dowagiac plans it, UZF on
48 basin cells and the store on a 44-cell ring and the basin's column nearest the river, a year, every cell's share each day
read back from both sides (UZF's infiltration from MODFLOW 6's memory, the store's from the link) and going whole
one way, the run's recharge = into the groundwater + both stores + UZF's residual, the store holding water on every
store cell beside UZF's and none on UZF's; the ring switched to UZF from the cells file and the model's UZF package
alone, the same tau map, the soil's water the same to 1e-12 and only its route below changed; and coupled for two
years, every ledger pair closed every day, UZF's water at the end
equal to its start plus its storage changes, and the water arriving months after it infiltrates. On the example over
730 days: 49,514 m3 infiltrated, 33,317 to the water table, 16,197 kept, a residual of 0.0015 m3.

### What comes next: UZT

Built next, in "Mass through the unsaturated zone: UZT, and the delay's store" below.

## Mass through the unsaturated zone: UZT, and the delay's store (asked Dec 7, 2026, for the Dowagiac study; built Dec 7, released in 0.34.0)

### Why

- **Nitrate is why the Dowagiac has UZF** (Andrew, Dec 6: "the transport is key here"). Its water, and the nitrate
  in it, takes about 5-18 years through 6-22 m of outwash and till; UZF without transport times the water and drops
  the mass. UZT, MODFLOW 6's transport through UZF, carries the mass down the same waves.
- **The mix needs the other half too.** The Dowagiac puts UZF only where the water table is deeper than 3 m and
  `[recharge.delay]`'s linear store on the rest, the ring included. The store refused transport until now, so a
  nitrate run with the mix couldn't start. Under 3 m the water takes months, not years, and a well-mixed store is a
  fair stand-in for its mass [A].

### The setting

Nothing new to write for the delay: `[recharge.delay]` with `[transport.<species>]` is no longer refused. For UZF,
each species' transport model needs a UZT package on the UZF package, and `[recharge.uzf]` names it if it isn't
`uzt`:

```toml
[recharge.uzf]
package = "uzf"
cells = "maps/uzf_cells.csv"
uzt = "uzt"                        # optional: the UZT package's name in each species' transport model
```

A UZT package (MODFLOW 6's `UZT6`) in `gwt_<species>`, with FLOW_PACKAGE_NAME the UZF package, one feature per UZF
cell, each feature's starting concentration the study's [A]. Its INFILTRATION concentrations are Basin Ledger's to
set: zero in the file. No mover, and no UZET (UZF's ET is off).

### What it does each day

The day's recharge mass per cell is worked out as it was (SWAT+'s leached mass over its percolation, HRU by HRU, or
the stated concentration), on SWAT+'s water before it is split. Then, cell by cell, the mass goes the way its water
went:

- **A UZF cell:** the cell's concentration is set as its land feature's infiltration concentration (UZT's
  CONCINFL), so UZT takes SWAT+'s mass with the infiltration: into its storage, down the chain, and to the water table
  with UZF's flow into the groundwater, at the concentration of the water arriving there. Rejected infiltration leaves
  at the infiltration's concentration, as its water does.
- **A cell on the delay's store:** the mass goes into a store of its own beside the water's, emptied at the same rate:
  dM/dt = m - M / tau, solved exactly over the day as the water is. The water's store and its mass's are the same
  linear equation, so the store is well mixed: what it lets go carries its concentration, M / S [A], and it holds
  mass only where it holds water. tau = 0 passes the day's mass through, as it does the water.
- **The recharge package's entries** take the concentration of all their water: what the store let go (or the
  day's recharge, without the delay) and a site's recharge, with each one's mass. A UZF cell's entry carries only a
  site's water and mass.

Only `[transport]` species are built. `[salt]` with UZF or the delay stays refused, by name: its land and stream
terms would need the same routing, not yet done. Soluble phosphorus through UZT is conservative: UZT has no sorption
or decay, so its sorption starts at the water table [A]. A study states that.

### The checks at start-up

Refused, all listed at once: no UZT package of that name in a species' transport model; a UZT on another flow
package; a UZT whose feature count isn't UZF's cells'; a UZT with a mover; a transport model not in meters; `[salt]`
with UZF or the delay; and, as before, `[replay]` with either.

### The ledger

| Account | What |
|---|---|
| `transport:<sp>:recharge:to_uzt` | the mass sent with UZF's infiltration (its cells' concentration times their water) |
| `transport:<sp>:recharge:to_rch` | the rest, to the recharge package (through the store if set) |
| `transport:<sp>:uzt:applied` | the mass UZT took with UZF's infiltration (CONCINFL x APPLIEDINF) |
| `transport:<sp>:uzt:to_water_table` | the mass UZT put into the aquifer's cells (its SIMVALS) |
| `transport:<sp>:uzt:storage_change` | the change in UZT's mass (less its STORAGE term), positive a gain |
| `transport:<sp>:uzt:rejected` | the mass with the rejected infiltration (CONCINFL x REJINF), out of the models |
| `transport:<sp>:uzt:residual`, `:closure_bound` | UZT's own budget, and the tolerance it is held to |
| `transport:<sp>:uzt:in_storage` | UZT's mass at the day's end: each feature's concentration x UZF's water above thtr there |
| `transport:<sp>:recharge:delay:released` | what the store let go with its water |
| `transport:<sp>:recharge:delay:store_change`, `:in_store` | its change, and its mass at the day's end |

Every day: `recharge:sent` = `to_uzt` + `to_rch`; `to_uzt` = `uzt:applied`; `uzt:applied` = `uzt:to_water_table` +
`uzt:storage_change` + `uzt:rejected` within the closure bound (the share UZF's has, of the larger of the day's gross
mass and the mass held); `to_rch` = `delay:released` + `delay:store_change`. `recharge:received`, the transport
model's mass in by recharge, is the recharge package's and UZT's together, so the aquifer's mass budget counts UZT's
once; its senders are `delay:released` (or `to_rch`), `uzt:to_water_table` and each site's. UZT's mass in storage is
its features' concentrations times UZF's water above residual content: its day-to-day change matches UZT's storage
term to rounding (checked on the synthetic aquifer, Dec 7).

### Restarts

UZT's concentrations are rows of the transport model's solution (X, after the cells), so the saved concentrations
carry them. The delay's mass stores are saved with its water's. Tested bit for bit.

### Tests

`tests/test_uzt.py`, on `build_uzf` with nitrate (SWAT+'s leached nitrate, Osu_1hru): every pair closed every day; UZT's
mass in storage equal to its start plus its changes; the nitrate reaching the water table later than the water's
pressure does; the seam, UZF beside the store, each cell's mass going whole one way; tau = 0 on the store the same as
no store; restarts bit for bit; and each refusal.

## Closed depressions (kettles) (asked Dec 4, 2026, for the Dowagiac study; released in 0.31.0)

### Why

- **The Dowagiac's kettles.** About 3,500 closed depressions in glacial outwash drain 43% of the study's domain
  (dowagiac-basin-study, QSWAT_BUILD.md). Most floors sit 3 m or more above the water table, so the runoff that ponds
  in them can only soak in or evaporate: focused recharge.
- **The DEM keeps them.** Andrew decided on Dec 4 not to fill or burn the DEM: breach only under embankments, keep
  the kettles, and give each dry kettle with at least 1 km2 upstream an outlet of its own, so its catchment ends in its
  own SWAT+ channel (511 on the breached DEM). Whether a kettle acts filled or closed is then set in the coupled run,
  and calibration tests it against the gages' storm peaks and recessions.
- **SWAT+'s connection files can't do it here.** Routing a kettle channel's outflow to an aquifer object in
  `chandeg.con` would put the water in SWAT+'s aquifer. Under `[recharge] source = "hru"` the driver holds each HRU's
  percolation equal to SWAT+'s aquifer recharge, so the routed water would break that pair; and under `source =
  "aquifer"` it would be spread over the whole aquifer's cells, not set at the kettle.

### The setting

```toml
[kettles]
depressions = "kettles.csv"            # channel, class, floor_m (optional); other columns kept by the study, not read
map = "kettle_cells.csv"               # object (the channel), layer, row, col | layer, icell2d | node, area_m2
share = { outwash = 1.0, till = 0.5 }  # each class's share of its channels' outflow taken into the ground, 0 to 1
```

- `depressions`: one row per depression, with the SWAT+ channel its catchment ends in, its class, and optionally its
  floor elevation (`floor_m`, m, MODFLOW 6's datum; blank for none).
- `map`: each depression's footprint on MODFLOW 6's cells, in the form of a `[recharge]` map, the channel as the
  object. The areas place the water; they don't scale it: each channel's take is spread over its rows by their share
  of its mapped area, so the cells get exactly what was taken.
- `share`: by class. 0 behaves as filled (all of it flows on), 1 as closed (all of it soaks in).
- Needs SWAT+ with swatplus-bmi 0.21.0, MODFLOW 6 and `[recharge]` (the water goes into its package, as a site's
  infiltration does). Steps daily or at MODFLOW 6's own steps (held with the recharge).
- Refused for now: with `[transport]`, `[salt]` or a replay record. The take carries the outflow's share of its
  nitrate, phosphorus and salt out of SWAT+ (swatplus-bmi reads it as `channel_water_<sp>__outflow_taken_mass_flow_rate`),
  but nothing puts that mass into the recharge's yet.

### How it works

- **SWAT+'s side** (swatplus-bmi 0.21.0, `channel_water__outflow_taken_fraction`). Before SWAT+'s day the driver sets
  each kettle channel's share for that day. In `sd_channel_control3`, after routing and water allocation, the share
  comes off the day's outflow with the same share of its sediment, nutrients and salt; a groundwater loss set the same
  day comes from what is left. SWAT+ counts the take in the channel's seepage, so its printed channel balance closes.
  It uses the hook the groundwater loss already has; no new hook in SWAT+. A share of 0 every day is stock SWAT+.
- **The same day into MODFLOW 6.** After SWAT+'s day the driver reads what was taken
  (`channel_water__outflow_taken_volume_flow_rate`), spreads it over the depression's cells by area and adds it to the
  recharge set that day, as a site's infiltration is (`RechargeLink.transfer(extra)`).
- **The floor.** Recharge has no limit on head. A depression the water table has reached would go on taking water,
  and where the aquifer feeds the same channel (through a river or drains) the water goes round and the head climbs
  without end: on the synthetic two-way example, to the 100 m land surface in two years at share 0.5, past 5,000 m at
  share 1. With `floor_m`, a depression whose water table, yesterday's head under its footprint by area, is at or
  above its floor takes nothing that day; it is wet, a pond, and its water flows on [A]. A dry cell under it counts as
  below the floor.
- **Calibration.** A parameter with model `kettles` and target a class sets that class's share over the config's
  (`[calibration] parameters`, and PEST++'s values through the forward model). Bounds within 0-1.

### Ledger

| Account | What |
|---|---|
| `kettles:due` | each kettle channel's share times its outflow before the take (the outflow read, what was taken and a groundwater loss after it) |
| `kettles:taken` | what SWAT+ took, read after its day (float32) |
| `kettles:<class>:taken` | the same by class |
| `kettles:sent` | what was set on the depressions' cells |
| `kettles:flooded` | depressions at their floor that day, taking nothing (with floors) |

Pairs: `kettles:due` = `kettles:taken` (SWAT+'s float32), `kettles:taken` = `kettles:sent` (1e-9), and `kettles:sent`
is a sender in `recharge:received` (or in `recharge:sent_to_groundwater` at MODFLOW 6's own steps). The whole-basin
balance (balance.py) takes the water out of the channels as `channels_to_kettles`.

### Assumptions and limits [A]

- One number per class stands for the depression's whole fate. Ponding, evaporation from the pond, the time water
  takes to soak in and the spill when it fills aren't modelled: the water taken is recharge the same day. The
  unsaturated zone below the soil (median 10.8 m under the land draining first into a closed depression) passes it
  straight to the water table, as the rest of the recharge link does.
- The share applies to the channel's outflow, so the kettle channel's own routing (its storage, evaporation and
  seepage) is SWAT+'s, ahead of the depression.
- Only depressions with an outlet of their own are taken. Kettles under the outlet threshold (less than 1 km2
  upstream in the Dowagiac's build) stay inside larger catchments as the filled DEM routes them.
- The floor switches a whole depression on a one-day lag; a depression near its floor can switch day to day.

### How a study sets it up

1. In the QSWAT+ build, put an outlet point at each kettle to take (the Dowagiac: each dry kettle with at least
   1 km2 upstream, `kettle_outlets_breach.gpkg`), so each one's catchment ends in its own channel.
2. After the build, match each outlet to the channel QSWAT+ gave it (the channel whose downstream end is the outlet)
   and write `kettles.csv`: channel, class, the depression's floor (its lowest DEM cell, m, in MODFLOW 6's datum)
   and any columns the study keeps (depression id, upstream km2).
3. Intersect each depression's polygon with MODFLOW 6's top-layer cells and write `kettle_cells.csv` (object = the
   channel, the cell, area_m2), as for a `[recharge]` map. The cells must be in the recharge package.
4. Add `[kettles]` with a share per class; for calibration, a row per class in the parameters table:
   `kettle_<class>,kettles,<class>,<start>,0,1,none`.
5. Look at `kettles:taken` by class and `kettles:flooded` in the ledger, and `channels_to_kettles` in the balance.

### Tests (`tests/test_kettles.py`, 26)

Without models: the depressions file (floors, refusals); each class's share set on its channels and none on others;
what was taken spread over each depression's cells by area, all of it; the share due with a loss after the take; a
depression at its floor takes nothing, a dry cell counts as below it; the link's refusals (a class with no share, a
share outside 0-1, a channel SWAT+ doesn't have, a depression with no cells, swatplus-bmi before 0.21.0) and the
config's.

On the models, Osu_1hru's one channel cha01 as one kettle over two cells and half of a third:
- the synthetic one-way example at shares 0, 0.5 and 1: the ledger's pairs every day, the take the share of the
  outflow before it, the whole basin closing with `channels_to_kettles`; share 0 the run without `[kettles]` bit for
  bit (flows, recharge, heads); share 1 nothing at the outlet; heads under the depression rising with the share;
  the outlet short by exactly what was taken; calibration's share in place of the config's;
- the two-way example at share 0.5 with a floor 1 m above the starting head: the depression at its floor on some days
  and not others, the water table held within half a metre of the floor, the river's loss on its losing days after
  the take, and the basin closing.

swatplus-bmi's side has its own tests (`tests/test_outflow_taken.py` there): shares 0, 0.5 and 1 against a run with
nothing set, 0 every day stock to the byte, the loss after the share, nutrients and salt with the share and apart from
the exchange, one day only, saved and loaded, refusals, and the bounds-checked build.

## A plant's outfall into a water user: lagoon towns (asked Dec 5, 2026, for the Dowagiac study; built, released in 0.35.0)

### Why

Three of the Dowagiac domain's towns (Decatur, Marcellus, Eau Claire) treat their sewage in wastewater stabilization
lagoons: ponds that hold a town's sewer for months, lose some to evaporation and some through their beds, and
discharge in their permit's windows, spring and fall. A `[[utilities]]` system's outfall put its plant's outflow in the
stream the next day, so a lagoon town's wastewater reached the stream in summer, when the real lagoon holds it, and
none of its seepage reached the water table. Andrew's rule holds: the lagoon's physics is a waterledger-models BMI
component (session `lagoon-model`); Basin Ledger keeps the routes, the step order, the ledger and its checks.

### The setting

```toml
[[utilities]]
name = "decatur"
sources = [{route = "well:decatur_pw1", share = 0.5}, {route = "well:decatur_pw2", share = 0.5}]
losses = 0.12
customers = [{name = "town", demand = "decatur_demand.csv", sewered = 0.85, consumed = 0.15}]
outfall = "user:decatur_lagoon"          # the plant's outflow into the lagoon, not a stream

[[users]]
name = "decatur_lagoon"
component = "waterledger_models.ponds:WastewaterLagoonBmi"
config = "users/decatur_lagoon.yaml"
return = "swat:point_source:decatur_lagoon"   # its discharge
ground_return = "ground:decatur_lagoon"       # its seepage, to the water table under it
                                              # no withdrawal: the plant's outfall feeds it
```

- **The user.** It states no `withdrawal`: the system whose `outfall` names it feeds it, and its withdrawal reads
  `plant:<system>` (`config.fed_users`, checked at load and again at a run's start, after scenarios). One system per
  user; a user that states a withdrawal, has phases, or returns to a sewer is refused, and so is a user with no
  withdrawal that no outfall feeds.
- **Its component** (waterledger-models' `WastewaterLagoonBmi`; names agreed with session `lagoon-model`, Dec 5)
  takes `water_user_inflow_water__volume_flux` (or maps one, `variables.inflow_input`) and reports what it received,
  `water_user_water__inflow_volume_flux` (role `inflow`), apart from its withdrawal (0: it draws on no source). As
  any user it reports gain (rain on it), consumption (evaporation), return (discharge and seepage together) and
  storage; and, for the second return, `water_user_water__ground_return_volume_flux` (the seepage), between 0 and
  the return every step. Its balance: inflow + withdrawal + gain = consumption + return + change in storage.
- **Two returns.** `ground_return` is a `ground:` route apart from `return`. The return route gets the return less the
  ground return; the ground route the ground return. Any user can have one, a mill's tailings pond or a cooling pond
  (waterledger-models' ponds already report both), and, with returns by destination (B1), a user whose return is
  held overnight.

### How it works

1. At the day's start the system releases yesterday's sewer as today's plant outflow, less reuse (unchanged). To a
   user, it is booked as the user's inflow (`user:<name>:inflow`) and not put on any model's route.
2. The user is then stepped through the day with that inflow as its rate (the day's volume / 86,400 s, all day), after
   every system's release and its mass, and before SWAT+'s day. Its discharge goes to its point source and its
   seepage to its `ground:` entry the same day, as any user's return does.
3. Its evaporation is its consumption; what it holds is its storage, carried by the component.

So a lagoon town's sewer is held overnight at the plant (as every outfall's is) and then for as long as the lagoon
holds it. In a run without users (a warm-up's, `users = False`) the systems still run and the plant's outflow is
booked as the user's inflow only, leaving the basin as an `outfall:` does. Restarts: the inflow is read from the ledger by day, so a restart's fast-forward feeds the lagoon what the
warm-up did and it reaches the same state (to the byte, `tests/test_lagoon.py`).

### The ledger

- `utility:<s>:outfall` = `user:<n>:inflow` (what the plant sent) = `user:<n>:inflow_taken` (what the component
  reports it received), every day;
- the user's own pair: withdrawal = consumption + return + `storage_less_gain_inflow` (storage change less gain less
  inflow taken). A user no plant feeds whose component reports an inflow must report none
  (`user:<n>:inflow_taken` held at zero);
- with a ground return: `user:<n>:return` = `user:<n>:return_to:<return route>` + `user:<n>:return_to:<ground route>`,
  and each route's requested = delivered;
- the whole-basin balance takes the discharge in `returns_to_streams` and the seepage in `returns_to_ground` (the
  routes' deliveries); the lagoon's evaporation and storage are the user's, outside the models' budgets.

### Mass

With transport, the plant's mass passes through. The user takes in the plant's effluent concentration
(`water_user_inflow_water_<sp>__mass_concentration`, set from the plant's outflow each day and read by day on a
restart), and `utility:<s>:<sp>:outfall:kg` = `user:<n>:intake:<sp>:kg` (its inflow taken times that
concentration) every day. What its returns carry; what the lagoon transforms or stores stays the component's is what the
component reports: the return's mass (`water_user_return_water_<sp>__mass_flux`), the ground return's part of it
(`water_user_ground_return_water_<sp>__mass_flux`) to the aquifer, and the rest to SWAT+'s point source load. A
component that takes no intake concentration or reports no return mass for a carried species is refused (the plant's
mass would stop at it), and so is a ground return without its part of each reported constituent.

### Not built (refused)

- (built with B1: `[salt]` with a user returning to a point source and the ground, which reads the point source's
  part; a replay of a run with a user a plant feeds, which with transport runs it again on the replay's effluent
  after the plants release, its water checked against the record's, and with returns by destination, from their
  lines. Still refused in a replay: a user run again, on the aquifer's or a system's water, with parts held
  overnight)
- one lagoon fed by several systems' plants; a stated plant `temperature` (the lagoon's discharge leaves at the
  component's temperature, or the user's `return_temperature`);
- the lagoon's longwave and surface pressure from the run. Its weather is the SWAT+ station's (`forcing = {source =
  "swatplus", station = ...}`): temperature, humidity, precipitation, solar radiation and wind (Forcing: AORC). What
  SWAT+ generates (`sim`) isn't passed, and WastewaterLagoonBmi then falls back: shortwave from FAO-56's
  extraterrestrial radiation (its config needs the lagoon's `latitude`), wind 3 m/s, and no rain, which overstates
  the lagoon's net loss by the rain on its cells (some 0.9 m a year in southwest Michigan). Longwave comes from
  Brutsaert's clear sky with a cloud factor, pressure is sea level's [A].

### Tests (`tests/test_lagoon.py`, 15)

Without models: the example's lagoon read as fed by its plant, and `fed_users`' refusals; a ground return that isn't
a `ground:` route apart from the return; the stub lagoon (`basinledger.testing:StubLagoon`, until waterledger-models'
lagoon lands) through the user interface, its ground return within its return and its mass closing; a ground return
above the return refused.

On the models, the lagoon town (`examples/synthetic/lagoon_town.toml`, Osu_1hru over the small aquifer, 400 days):
the plant's outflow is the lagoon's inflow and all of it is taken in; the discharge reaches the point source only in
the permit's months and the seepage the aquifer every day, each as its model took it; the lagoon's balance; a restart
in April matches the unbroken run to the byte. On the nitrate example with the same town: the plant's nitrate and
phosphorus are the lagoon's intake, the discharge's and seepage's reported mass reach SWAT+'s point source and the
aquifer, and the lagoon keeps the rest. The start-up's refusals: a component with no inflow, a ground return the
component doesn't report, and a lagoon that can't carry the plant's mass. And with waterledger-models'
WastewaterLagoonBmi in place of the stub (skipped until the installed package has it; run Dec 5 against its branch
`wastewater-lagoon`, c1b5ea7): all the plant sends taken in, nothing withdrawn, the station's rain gained, and its
discharge and seepage delivered.

## Extending an existing MODFLOW 6 model (decided Nov 14, 2026; first step built)

**Decided (Andrew).** Basin Ledger gets a second way in: take a MODFLOW 6 model someone already has (a consultant's,
a utility's, USGS's, EGLE's), leave it as it is, and couple SWAT+ to it. SWAT+ supplies the land surface (snow, plants,
crops, soils, runoff, percolation, ET) and keeps the streams, where the in-stream questions are: phosphorus, nitrogen,
sediment and water temperature, through SWAT+'s quality routines. The first way in, where a study builds both models
(the Clam, Plaster Creek), stays and must keep working as well as it does.

**Why.** Groundwater work outside academia is done in MODFLOW; consultants rarely use SWAT. A calibrated MODFLOW model
usually already exists for any basin worth a large study, and a reviewer can open it. Extending that model answers
land-use, climate, water-quality and new-user questions without a second groundwater model to defend, and the review
question becomes what the coupling changed. Pitch: bring your MODFLOW 6 model; Basin Ledger adds SWAT+'s land surface
and in-stream water quality, and a ledger that proves every handoff conserves water.

**What exists.** `[modflow6] workspace` already copies an existing simulation into the run, and the driver couples
whatever packages a config names. The maps, the exchange and the checks were built and tested on simulations the
studies' own builders wrote (one daily stress period, our package names).

**Decisions, with what each needs.** Andrew's answers (Nov 14, 2026) are in italics after each.

- **The model as given.** Its grid (DIS or DISV), packages, stress periods, K, storage and boundaries are left
  untouched. Basin Ledger adds or replaces only what it couples: recharge (a recharge package it owns), the
  stream and lake exchange on the model's own RIV, DRN or SFR entries, and users' wells. Anything else in the model
  (its GHB, CHD, its wells, EVT) stays the model's, and the ledger books it as water from or to outside the coupled
  models, as it does now. A start-up check lists what Basin Ledger took over and what it left. *Yes.*
- **Maps on their grid.** HRUs to cells and SWAT+ channels to the model's stream entries, built from the model's grid
  and its package cell lists, with the area and length checks the studies' maps have. Stream entries no SWAT+ channel
  reaches are reported, not guessed. *Yes.*
- **One owner per water body.** SWAT+ owns the stream water and its quality. The model's RIV or SFR becomes the
  exchange face: its stage set each day from SWAT+'s channel, its flux returned to that channel. An SFR package that
  routes flow has its routing driven or switched off, so a river is never carried twice. Lakes follow the same rule.
  *Probably; Andrew wants to understand it better first.* To work through before building: what SWAT+ owning the
  stream means for a model whose SFR was calibrated as the river (its streambed conductance, its routed flows at
  gages), what "driven" routing looks like in MODFLOW 6's SFR, and a worked example on a published model.
- **Stress periods.** Consultant models often have monthly, seasonal or steady periods. Two modes, chosen per study:
  rewrite the model's time discretization to daily steps (the coupling as built), or keep its periods and pass SWAT+'s
  fluxes summed over each period. The ledger checks either. Restarts across several stress periods (built Nov 14,
  2026, under Restarts) became required. *Daily: Basin Ledger rewrites the model's time discretization to daily steps (built Nov 14,
  2026, below). Keeping the model's own periods stays an idea to think about, not built.*
- **MODFLOW 6 only.** Models in MODFLOW-2005 or NWT come in through USGS's converter (mf5to6) first; Basin Ledger
  doesn't read them. *MODFLOW 6 only, for now.*
- **Their calibration stands.** Groundwater parameters stay fixed by default; calibration covers SWAT+ and the coupling
  terms (streambed and lakebed conductance, the soil link). A study may free groundwater parameters, and says so.
  *Yes, but recalibrating the groundwater model may be needed once SWAT+ supplies its recharge: a setting in the
  config (groundwater parameters fixed, or free with their priors), not a code path.*
- **Solutes across the link.** Nitrate and chloride in the aquifer through the model's GWT (or one Basin Ledger adds),
  passed as loads into SWAT+'s channels with the water (Water quality across links). *Yes: groundwater carries
  nitrate and chloride to streams, and the in-stream questions need those loads.*
- **Confidentiality.** A client's model runs locally; nothing from it goes into public outputs or Water Ledger.
  *Yes.* Outputs, maps and ledgers from a client's model stay in the study's private folder; examples and tests use
  only published models.

**Open questions, answered (design pass, Nov 14, 2026).** Checked on MODFLOW 6.8.2 through modflowapi 1.0.1, on a
two-layer test model with a lake, a multi-aquifer well and three SFR reaches; `tests/test_existing_api.py` keeps
each answer as a test, so a new MODFLOW 6 that changes one fails there first.

1. **Can a coupler set LAK, MAW and SFR inputs each step?** Yes, all of them, between `prepare_time_step` and the
   solve, the same way the driver sets RCH and WEL now.
   - LAK: `RAINFALL` and `EVAPORATION` (m d-1 over the lake's surface), `RUNOFF`, `INFLOW` and `WITHDRAWAL` (m3 d-1),
     per lake. Each reaches the lake's budget that day (rainfall 0.01 m d-1 on a 4 ha lake books 400 m3 d-1) and
     the stage (`XNEWPAK`; `STAGE` is the input stage of a constant-stage lake) responds. So a lake can be coupled as
     its own package: SWAT+'s rain, evaporation and runoff in, the lake's stage and outflow from MODFLOW 6.
   - MAW: `RATE` per well. MODFLOW 6 splits it among the well's connections by their heads (`SIMVALS`, per
     connection) and reports what it pumped (`RATESIM`; less than `RATE` if a shut-off or reduction length is set).
     The connections add to the rate less the change in water held in the wellbore (0.02 of 200 m3 on the test day),
     so the ledger's pair for a MAW well is rate = connections + wellbore storage, read from MODFLOW 6. A utility
     well screened across layers can be a MAW well.
   - SFR: `INFLOW`, `RUNOFF`, `RAIN` and `EVAP` per reach (`INFLOW` is what the SFR exchange sets now), and also the
     reach's status (`IBOUNDPAK`: 1 active, 0 inactive, −1 simple), its specified stage (`SSTAGE`) and each reach's
     upstream fraction (`USTRF`).
   - What the API doesn't allow: adding or removing entries, or changing which reaches connect (`IA`, `JA`). A
     package's size and topology are fixed when it is read.
   - One caution: MODFLOW 6 reads a package's period block at the start of a stress period. A value set from Python
     lasts until the next block the model has for that package, so the coupler sets its values every day, after
     `prepare_time_step`, as it does now.
2. **How SFR computes flow, and whether a reach stores water.**
   - Without the `STORAGE` option (MODFLOW 6's default, and what most published models use), a reach holds no water
     from one step to the next. Within each outer iteration SFR goes downstream reach by reach: a reach's inflow
     (its upstream reaches' outflow times its upstream fraction, plus `INFLOW`, `RUNOFF` and `RAIN`), less `EVAP` and
     its leakage to the aquifer (or plus its gain), is its outflow. Its depth comes from that flow by Manning's
     equation, and its leakage from that depth and the cell's head. A reach can't lose more than reaches it. Each
     step is a steady routing of that step's water.
   - With `STORAGE` (kinematic-wave routing, MODFLOW 6.5 and later), reaches hold water between steps, and a
     restart would need it saved. The exchange refuses it now and still would.
   - **Driving the routing** means three things MODFLOW 6 supports, each tried on the test model:
     - *inflows set*: each SWAT+ channel's water goes in as its top reach's `INFLOW` (what the exchange does now);
     - *connections cut at run time*: a reach's `USTRF` set to 0 takes nothing from its upstream reaches, and their
       outflow is booked as SFR's external outflow. SFR's budget still closes (0.00% on the test), and the model's
       files are untouched. The cut is per reach, though, not per connection: at a confluence where a reach takes
       water from two channels, both are cut;
     - *simple status*: a reach with status simple takes its stage as given (`SSTAGE`, set each day) and no longer
       computes it from flow. It still routes the water it has, and its leakage is held to its inflow (stage 18 m
       over a 15 m head with 100 m3 d-1 in: it lost 100 m3 d-1 and its stage dropped to the streambed top). That is
       RIV with the supply limit built in.
   - **Switching the routing off** means the water SFR routes isn't counted anywhere outside SFR: what leaves a
     channel's last reach goes to SFR's external outflow, and SWAT+ is the model that carries the river on. The
     exchange (each reach's leakage or gain) is what crosses to SWAT+.
3. **One owner per water body, for a model whose SFR was calibrated as the river.** *Andrew's leaning (Nov 14,
   2026), not final: "probably it's A and B"* (worked out below the options). In the model as calibrated, SFR is the river: its reaches carry the flow the modeler set at
   the network's upstream ends (and runoff, often from a soil-water-balance model), each reach's stage comes from that
   flow and the reach's width, slope and roughness, and its streambed conductance was calibrated so heads and the
   routed flows at gages (often low flows, or base flow separated from them) match. Coupling SWAT+ takes over the
   flow at the top of each channel and the recharge. What stays the model's is the streambed: its conductance,
   elevation and geometry. The options:
   - **A. SWAT+ owns the water; SFR active within each channel** (the exchange as built, extended to a foreign
     SFR). Each channel's water goes in at its top reach, SFR routes it down that channel's reaches with its own
     Manning's equation and bed, and connections between channels are cut at run time (`USTRF` = 0), so SWAT+ alone
     carries water from one channel to the next. Keeps the calibrated bed and the model's own stage-flow relation.
     Gage flows come from SWAT+, which must be calibrated to them; SFR's routed flows aren't a result any more.
     Costs: a confluence cut by `USTRF` also cuts the reach's own channel where the two networks disagree; such
     reaches are reported; rewriting those connections in the run's copy of the package (the model's own files
     untouched) is the way around it, not built. Inflows the modeler set at upstream ends, and SFR's own runoff, are replaced
     by SWAT+'s and listed by the start-up check.
   - **B. SWAT+ owns the water; SFR as a fixed-stage face** (status simple). Each reach's stage is set each day from
     SWAT+'s channel depth (its own rating curve) over the reach's streambed top, and its channel's water goes in at
     the top reach so the leakage stays within the flow. No cuts needed beyond those of A, and the stage follows the
     model that carries the water. Gives up SFR's calibrated width, slope and roughness (the stage-flow relation);
     the streambed conductance stays. Closest to how RIV is coupled now.
   - **C. MODFLOW 6 owns the water; SWAT+ supplies it.** SWAT+'s runoff and lateral flow go into SFR's reaches as
     `RUNOFF`, the upstream inflows as `INFLOW`, and SFR routes the river as calibrated. Keeps the model's routed
     flows at gages. But SWAT+'s channels no longer carry the water, so its in-stream phosphorus, nitrogen, sediment
     and temperature routines have nothing to work on, which was the reason for the second way in. Listed so the
     trade is plain, not as a candidate.
   - What A and B share, and what a reviewer should be told: the model's bed stays calibrated; the recharge and the
     water in the streams change, because SWAT+ supplies them now; the groundwater calibration may need revisiting
     (the setting for groundwater parameters fixed or free, above). A RIV or DRN model has no routing to give up, so
     A and B only matter for SFR. Lakes follow the same choice: LAK active with SWAT+'s rain, evaporation and runoff
     set each day (point 1), or the lake as SWAT+'s reservoir with LAK's stage set and its routing (outlets) off.
   - **Decided (Andrew, Nov 14, 2026): A and B, B chosen per study and applied per channel.** Built as below.
   - **The leaning, A and B, worked out.** Extending an existing model is one use of Basin Ledger and a test of its
     design; building both models (the Clam's path) may be the main one. So the choice is made for both paths at once:
     - **A is the main option in both.** It is the structure the exchange already has when Basin Ledger builds SFR
       from SWAT+'s channel lines (`channel_reaches`, `coupling/sfr.py`): each channel its own run of reaches, SWAT+
       carrying water from one channel to the next. Nothing changes in the build-both path.
     - **For an existing model, the networks are made to line up** by building SWAT+ on the model's SFR network: its
       stream lines burned into the DEM, and a SWAT+ outlet at every SFR confluence. That is the study's work, in
       QSWAT+ or its own scripts (principle 8); Basin Ledger lists the confluences and where they are
       (`gridmaps.sfr_confluences`). With the networks lined up, every connection between channels runs from one
       channel's last reach to another's top reach, so setting the top reaches' upstream fraction to 0 cuts exactly
       the water SWAT+ carries, and the per-reach cut at a confluence (point 2) is no longer a problem.
     - **One line-up rule for both paths, checked at start-up** (`sfr_problems`, built): each SFR reach maps to one channel
       (or none, and stays the model's); each channel's reaches form one connected path from one top reach; every
       confluence falls on a channel boundary, which means a connection between two channels goes from the first's
       last reach to the second's top reach, and no reach inside a channel takes water from another channel or from
       a reach no channel has. A coupled channel flowing into a reach no channel has is refused too: SFR would carry
       SWAT+'s water on. A mismatch is refused, by reach and channel name. A package Basin Ledger built from channel
       lines has no connections between channels and passes as it does now.
     - **B for what can't be lined up** (built). Chosen per study, applied per channel. `[exchange] sfr = "route"`
       (A everywhere; a mismatch is refused, the default), `"route_or_stage"` (A where a channel lines up, B for a
       channel that doesn't, each named), or `"stage"` (B everywhere). Per channel rather than per reach, because A
       routes a channel's water down all of its reaches, and a channel half routed and half at a fixed stage would
       have a stage that jumps between reaches. B still takes the channel's water at its top reach (a reach at a fixed
       stage still routes what reaches it and loses no more), so it needs the same cuts as A, and a channel that can't
       be cut at its boundaries can't run as B either. The start-up check lists each coupled channel with A or B and,
       for B, the line-up problem that put it there.
     - **How B runs** (`StreamExchange.set_inflow`): each of the channel's reaches takes status simple, its stage
       its streambed top (`STRTOP`) plus SWAT+'s channel depth for the day just run (`channel_water__depth`, booked
       as `exchange:<channel>:sfr_depth_m`). Its water goes in at its entries, the reaches nothing in the channel
       flows into and the reaches cut from water coming from outside it (a confluence inside the channel), each by
       the share of the channel's reach length from it down to the next entry. Each reach still routes what reaches
       it and loses no more. The connections into the channel are cut wherever they fall. Still refused under B: a
       coupled channel flowing into a reach no channel has, and the package settings (units, storage, diversions,
       the mover). A loss that, split this way, comes to more than SWAT+'s channel has the next day is the
       exchange's shortfall, booked as with A and RIV.
4. **The test model.** No USGS-published MODFLOW 6 model of a Michigan basin turned up (searches of USGS data
   releases and ScienceBase, Nov 14, 2026). Candidates, none downloaded:
   - **Kalamazoo River basin (HUC8), Michigan**: the steady MODFLOW-NWT inset model cut from USGS's Lake Michigan
     Basin regional model (Feinstein and others, SIR 2018–5038, doi:10.3133/sir20185038; files doi:10.5066/F76D5R5V,
     edited versions doi:10.5066/P9HS83JL, which also has Boardman-Charlevoix). A Michigan glacial basin of the right
     kind, but it would come in through mf5to6, and being steady it has no storage properties: daily steps need
     specific yield and storage added, which is the study's choice, not Basin Ledger's.
   - **Wisconsin Central Sands**: MODFLOW 6 inset models around lakes on glacial outwash, transient 2012–2018
     (Fienen, Haserodt and Leaf, doi:10.5066/P9BVFSGJ; report SIR 2022–5046). Native MODFLOW 6, transient, with lakes
     and streams, built by another hand (modflow-setup); the closest to what a consultant would bring. From
     published descriptions only (the release's metadata names no packages, and its full metadata and the report
     didn't load): Leaf and Fienen's modflow-setup paper (Frontiers in Earth Science, 2022,
     doi:10.3389/feart.2022.903965) describes the Pleasant Lake inset with LAK (lake extent, bathymetry, lakebed
     leakance zones), SFR from SFRmaker, the mover (MVR) keeping SFR's flow continuous across the inset's boundary,
     recharge from SWB and irrigation wells. Its first period is steady and the rest are monthly. The refined inset is
     a second GWF model in the same simulation, joined to its parent by a GWF-GWF exchange solved in the same matrix.
     Basin Ledger couples one GWF model per simulation and refuses the mover, so this model needs both before it can
     be coupled whole. That is a reason to choose it as the test (consultants use insets and the mover too), or to
     start with the intermediate inset alone, as a single GWF model. The archive's files still need checking.
   - **CONUS surficial models** (Zell and Sanford, doi:10.5066/P91LFFN1): 75 steady, one-layer MODFLOW 6 models, one
     covering the Lower Peninsula; streams as drains. A real foreign MODFLOW 6 grid over Michigan for the maps, too
     simple for the exchange.
   - **Michigan Hydrologic Framework** (EGLE, MSU and USGS): a platform hosting Michigan groundwater models and
     inset extraction. If Andrew has access, it may hold the Michigan MODFLOW 6 model the search didn't find.
   *Chosen (Andrew, Nov 14, 2026): the best one first, more than one likely.* The first is the Central Sands
   **Pleasant Lake model** (16 MB; `examples/central-sands`, `tests/test_central_sands.py`). The second, *yes
   (Andrew)*, is the **Kalamazoo model** through mf5to6, as the Michigan example (below). What Pleasant Lake holds, from its files:
   - **Two groundwater models in one simulation.** A parent (5 layers, 100 × 100, CHD edges, 244 irrigation wells,
     551 SFR reaches) and an LGR inset of 20 m cells around the lake (5 layers, 100 × 120, 25 SFR reaches, one lake
     of 1,382 connections with no outlets), joined by a GWF-GWF exchange with ghost nodes.
   - **The mover**, in that exchange, carrying the inset's two outlet reaches into the parent's SFR.
   - **Recharge from SWB in both models, Newton, and a steady first day** followed by 84 monthly periods of five
     steps growing by 1.2.
   - **Meters and days**, on a structured grid in Wisconsin Transverse Mercator.

   What Basin Ledger does with it already: reads it as given; lists both models' packages; and solves its steady
   first day. It puts both SFR networks through the line-up rule with SFRmaker's lines (`line_id`, NHD flowlines) as
   SWAT+'s channels, and they line up: 2 lines in the inset, 48 in the parent with 21 connections cut at channel
   boundaries, and no channel problems. So SWAT+ built on the same flowlines would route every channel (A), which
   supports building SWAT+ on a model's own stream network. It lists the parent's 10 confluences. And the mover can
   be cut at run time: its factor (`MVR/VALUE`) set to 0 through the API sends the inset's outlet water out of SFR
   (1,167 and 2,493 m3 d-1 on the first day) instead of into the parent, as a cut upstream fraction does.

   What it needs before a coupled run, in order:
   1. Daily steps (built, below): its 85 periods become 2,558 days, its steady first day still a steady day.
   2. The mover allowed where it only joins coupled reaches, cut each day like the line-up rule's connections
      (built, below): on the parent's side its two moves land on top reaches and are cut; on the inset's they take
      coupled streams to another model, refused until both models are coupled (3).
   3. Several groundwater models in one simulation: each with its own maps, recharge and exchange, and the
      GWF-GWF exchange's flow inside the ledger's groundwater, not a boundary. *First step built (below): one model
      of such a simulation coupled, the exchange booked as a boundary. Coupling them together is proposed below, for
      Andrew to decide.*
   4. The lake coupled, as streams are (below, "Lakes").
   5. The parent's irrigation wells, MODFLOW first (below, "Large users and irrigation").

**The Kalamazoo model, converted (Nov 14, 2026; `examples/kalamazoo`, `tests/test_kalamazoo.py`).** USGS's
Kalamazoo inset of the Lake Michigan Basin model (doi:10.5066/F76D5R5V), downloaded by hand (ScienceBase puts a
captcha in front of files over 1 GB) and converted with mf5to6 from the MODFLOW 6.8.2 release in 13 seconds. The
converter needed a copy of the name file with Unix line endings and without MNWI (MNW2's reporting), whose output
files it can't open; the model's input is untouched. What it holds:

- 8 layers × 730 × 1,230 cells of 500 ft, 7.2 million cells, one steady period with no storage package;
- SFR of 20,010 reaches, RIV (52,969 entries), DRN (29,897), GHB (137,100, its regional boundaries), fixed heads
  from IBOUND (28,424), recharge as arrays, and 710 multi-node wells (MNW2) as MAW;
- **feet and days.** The converted DIS says `LENGTH_UNITS UNDEFINED`, its reference file says feet (UTM zone 16 in
  feet, origin there and not in the DIS), and SFR's Manning's constant is for feet (1.486 × 86,400).

What it needs, in order:

1. **Units (decided, Andrew, Nov 14, 2026: convert at each link; built, below).** Basin Ledger took meters. Most
   consultants' models in the US are in feet, so this matters beyond this model. Of the two ways, Basin Ledger
   converting at each link (SWAT+'s m3 and m to the model's ft3 and ft as they cross, the ledger in m3 throughout)
   was chosen over the study rescaling the model to meters: it keeps the second way in's promise, the model as
   given, and its reviewers' numbers with it. Its DIS leaves the length units undefined, so a study states them
   (`[modflow6] length_units = "feet"`); its SFR's Manning's constant passes the check for feet.
2. **Storage** for daily steps: specific yield and specific storage, which a steady model never needed. They are the
   study's [A], and calibration may free them (the setting for groundwater parameters fixed or free). Built
   (Nov 15, 2026, `existing.add_storage`): `[modflow6] storage = {sy = ..., ss = ...}` gives a model with no storage
   package one of Basin Ledger's own in the run's copy (ICONVERT, 1 unless given, SY, and SS given per meter and
   written in the model's length units, read from its DIS options or the config's), transient from the first period;
   `storage = {}` makes a model's own steady periods transient, its own values kept (values given beside its own are
   refused). Without it, a model with steady days is noted: MODFLOW 6 solves those days without storage, each the
   day's steady state. Tested on the synthetic model handed over steady both ways, coupled 75 days, and on
   Kalamazoo's files (text only: its name file and the STO added, SS per foot).
3. **Its size.** A day of 7.2 million cells is minutes of solve, a year days. A study would cut an inset around its
   question, as USGS cut this one from the regional model.
4. **MAW wells** as users' wells (built Nov 15, 2026): a `[[wells]]` entry names a multi-aquifer well by its number
   in a MAW package (`well = 3`, in place of `cell`). Each day the user's withdrawal is the well's `RATE`; MODFLOW 6
   splits it among the well's connections by their heads, and what it pumped (`RATESIM`, less than asked only with
   a shut-off) is what was delivered, booked with where it came from: the aquifer by the connections
   (`route:well:<name>:from_aquifer`) and the wellbore's water (`from_wellbore`, MAW's `QSTO`), which add to it to
   MAW's own solve (a few parts in a million). The well's connections are Basin Ledger's in the start-up check;
   `well` naming a package that isn't MAW, a number it doesn't have, or a well given both a cell and a number is
   refused; transport with a MAW well isn't built. Tested on the synthetic foreign model with a farm well screened
   through both layers, pumped by a second plant for 75 days (`tests/test_existing.py`).

**Lakes: the stream precedent (decided, Andrew, Nov 14, 2026).** SWAT+ owns a lake's water and quality, as a
reservoir, and MODFLOW 6's LAK is the face it exchanges through, as SFR is for a stream. Two forms, as for channels,
chosen per study and applied per lake:

- **A, LAK active within the day.** Each day the lake starts from SWAT+'s stage (`XOLDPAK`, set after
  `prepare_time_step`), takes SWAT+'s inflow, rain and evaporation for the day, and MODFLOW 6 solves its stage and
  leakage within the day on the lake's own bathymetry and lakebed leakance, as the model's builder calibrated them.
  Its outlets are cut (an outlet into SFR is a connection between water bodies, which SWAT+ routes), and its net
  exchange goes to SWAT+'s reservoir the next day. What LAK's stage did within the day isn't kept: tomorrow starts
  from SWAT+'s stage again, so the lake's water is held once, in SWAT+.
- **B, LAK at a fixed stage.** Status constant, its stage SWAT+'s each day. LAK computes the leakage at that stage,
  and the loss is limited to what the reservoir holds, as RIV's is.
- **Checked through the API** (MODFLOW 6.8.2, `tests/test_existing_api.py`): both work. A lake at constant status
  takes the stage given and leaks at it, and an active lake restarted from a given stage each day takes its
  inflows and leaks within the day from there.
- **Built** (`coupling/lakes.py`, `[[lakes]]`: reservoir, package, lake, form; swatplus-bmi 0.11.0, request 6).
  SWAT+ 62.0.1 keeps a reservoir's volume and area, not its level, so the stage is LAK's own at SWAT+'s volume:
  from the lake's table if it has one, else from its connections as MODFLOW 6 computes a lake's volume
  (`lak_calculate_vol` in 6.8.2: each connection's surface area, smoothed at its top, times the depth over its
  bottom, from `TELEV`, `BELEV` and `SAREA` in memory), inverted by bisection. Over a day the change in that volume
  is MODFLOW 6's own lake storage (`QSTO`) to 1e-9, on the test model and on Pleasant Lake's 1,382 connections
  (`tests/test_central_sands_lake.py`). Each day: yesterday's leakage is set on the reservoir before
  SWAT+'s day; after it, the reservoir's day is read (volume, inflow, outflow, precipitation, evaporation, its own
  seepage, and the exchange as SWAT+ took it); the lake's own rainfall, evaporation, runoff, inflow and withdrawal
  are set to 0, then A sets it active from the stage of the day's starting volume with the day's inflow and
  precipitation as `RUNOFF` and its outflow, evaporation and seepage as `WITHDRAWAL` (m3, so no area enters), and B
  sets it constant at the stage of the day's ending volume. After the solve the lake's leakage (its connections'
  `SIMVALS`, positive into the aquifer) is the reservoir's exchange the next day. The ledger books
  `lake:<reservoir>:due` against `applied` (what SWAT+ took) plus `shortfall` (a loss the reservoir couldn't
  supply), and `to_aquifer`, `stage_m`, `volume` and, for A, LAK's own `mf6_end_stage_m`, which isn't kept. A
  coupled lake's outlets are cut each day (a specified outlet's `OUTRATE` and a weir's or Manning's `OUTWIDTH` set
  to 0 after the day is prepared), since SWAT+ routes the reservoir's release, and the ledger checks nothing left
  through them (`lake:<reservoir>:outlet_flow`, zero). The start-up check lists the lake's connections as Basin
  Ledger's, and refuses an outlet bringing another lake's water into a coupled lake unless that lake is coupled too
  (water SWAT+'s reservoir doesn't see), a reservoir whose own seepage (`k` in hydrology.res) isn't 0, which would
  leak twice, and a package that isn't LAK or a lake it doesn't have. A restart carries the leakage due. Tested on the synthetic model with a pond
  in its top layer's inactive ring (its bed on the bottom layer) and Osu_1hru with a reservoir below its channel,
  both forms, 75 days: the pond, below the aquifer's heads, gains 130 m3 a day falling to 79 as it fills, each
  day's gain reaches the reservoir the next day, and the ledger closes. Pleasant Lake, a seepage lake with no
  outlets, is the first study test; it needs its two models coupled together first. Because SWAT+ represents such
  a lake as a reservoir or a wetland, the study's SWAT+ build decides which object it is; a wetland isn't built.

**Large users and irrigation, MODFLOW first (Andrew, Nov 14, 2026).** Basin Ledger exists to answer what a large
water user does to a basin. On the second way in, groundwater is the model's, so pumping is too: every groundwater
withdrawal, a data center's, a city's or a farm's, comes out of MODFLOW 6's wells, and SWAT+ never pumps its own
aquifer.

- **Large users** already work this way: a user's withdrawal from a well is set on that well's entry in MODFLOW 6
  (taken over by the start-up check), and its return goes where its route says. A new user's well is an entry the
  model must have; adding wells to a model that lacks them is still to build.
- **Irrigation.** SWAT+ decides when and how much a field is irrigated (its decision tables, from the weather and the
  soil), and MODFLOW 6 pumps it. The irrigate action takes its water from an outside source in SWAT+, and Basin
  Ledger pumps the same volume that day from the wells the study maps to that field's HRUs. So the demand responds
  to climate and land-use scenarios, the water is pumped once, from the model that owns groundwater, and it lands on
  SWAT+'s fields, where its return flow and its losses are SWAT+'s.
- **Built** (`coupling/irrigation.py`, `[irrigation] wells`; swatplus-bmi 0.11.0 reads each HRU's irrigation,
  request 7). After SWAT+'s day, the water the day's irrigation put on each mapped HRU (what reached the soil and
  what ran off; an application's losses never enter SWAT+'s balance) is requested from the HRU's wells in their
  shares, and MODFLOW 6 pumps it that day. The ledger books `irrigation:pumped` against the wells' shares, and each
  well's request against what MODFLOW 6 delivered, as for a user's well (a well can serve both). Irrigation on HRUs
  not mapped stays water from outside (`irrigation:from_outside`). The start-up reads each HRU's sources from its
  land use's schedule and decision tables (hru.con, hru-data.hru, landuse.lum, management.sch, lum.dtl): only an
  outside source is pumped (`irrigate` from `null`, `irr_demand` from `unlim`, a scheduled `irrm`); a mapped HRU
  that irrigates from a SWAT+ channel, reservoir or aquifer, or through water allocation (its source unknown here),
  is refused, since that water already comes out of SWAT+. Tested on the synthetic model through Osu_1hru's first
  irrigated days: 60 mm on the 10 ha paddy on 8 May, 6,000 m3, pumped that day from two added wells 60:40, the
  ledger closing every day.
- **Keeping a model's own pumping** (its calibrated irrigation rates, as Pleasant Lake's 244 wells have from SWB) is
  the other way: the wells stay the model's, as the start-up check lists them, and SWAT+ doesn't irrigate those
  fields. It reproduces the model as calibrated, but the water pumped never reaches SWAT+'s fields, and a scenario
  can't change the demand. It suits a first run against the model's own calibration, not the large-user questions.
- **Refused now** (built, `swatplus.aquifer_withdrawals`, in two-way mode): a decision table a schedule uses that
  irrigates from SWAT+'s aquifer, and a water allocation point of diversion from an aquifer. In two-way mode
  SWAT+'s aquifer only holds the recharge it passed to MODFLOW 6, so water drawn from it would be pumped twice.
  Irrigation from a channel or a reservoir is surface water and stays SWAT+'s.

**Irrigation from surface water (designed Nov 24, 2026; way chosen by Andrew the same day; built Nov 25).** The aim: a
field that SWAT+ irrigates takes its water out of the stream or reservoir it is drawn from, as `[irrigation] wells`
takes it out of MODFLOW 6. The ledger has to close, and no water may be counted twice against SWAT+'s own irrigation
accounting.

**Chosen: SWAT+'s own irrigation from a channel or reservoir, booked by Basin Ledger.** A decision table's `irrigate`
action from `cha` (or `sdc`) or `res` (actions.f90) runs the same day. It takes the demand out of the channel's
storage (`ch_stor`) or the reservoir, all or nothing: if the source holds less, the field gets none that day. So
SWAT+ moves the water, and in low flow a dry channel gives nothing. Basin Ledger only has to see it. Today it can't:

- swatplus-bmi reads the irrigation that reached the soil and ran off (request 7), not what left the source;
- the application's loss (the demand less those two, `(1 - eff)` of what isn't runoff) leaves SWAT+ with no account;
- `channel_sd_day` has no column for the withdrawal, so the whole-basin channel balance puts it in its residual;
- with `[irrigation]` on, the driver books it as `irrigation:from_outside`, which is wrong today.

There is also a SWAT+ 62.0.1 bug, found by the swatplus-bmi session on Nov 24, 2026. A channel's `irrigate` lowers
`ch_stor`, but routing (ch_rtmusk.f90) starts from `tot_stor`, carried from the day before, and overwrites `ch_stor`
from it. So the field gets the water and the channel never loses it. Reservoirs do lose theirs. Andrew chose to patch
it in swatplus-bmi 0.14.0 (actions.f90 and wet_irrp.f90, drafted upstream). Basin Ledger therefore needs 0.14.0 for
channel irrigation. On an older swatplus-bmi, channel irrigation is water from outside the basin.

So it waits on a read-only swatplus-bmi variable set (docs/requests.md, request 8; in swatplus-bmi 0.14.0 as
`channel_water__irrigation_withdrawal_volume_flow_rate`, `reservoir_water__irrigation_withdrawal_volume_flow_rate`
and `land_irrigation_water__withdrawal_volume_flow_rate`). By channel and by reservoir, the
day's water SWAT+'s irrigate actions took; by HRU, what its irrigation took from a SWAT+ water body. SWAT+ doesn't
keep either one tagged with its source (`irrig(j)%demand` is the action's demand, whatever the source). So
swatplus-bmi's patch adds them up where actions.f90 removes the water: a diagnostic, with no change to what SWAT+
does.

**Built (Nov 25, 2026, on swatplus-bmi 0.14.0; `coupling/irrigation.py`, `NativeIrrigation`).** Basin Ledger:

- **needs no config.** The HRUs whose decision tables irrigate from a channel or reservoir, and the water bodies they
  name, are read from the project (`irrigation.native`). `[irrigation] wells` still refuses those HRUs, so a field's
  water comes from one source.
- **books each day**, over the HRUs, `irrigation:native:withdrawn` (what they took),
  `irrigation:native:from_channels` and `:from_reservoirs` (what the water bodies gave), `:applied` (what reached
  the soil and ran off, on the HRUs that took water that day) and `:loss`. It also books `irrigation:channel:<c>`
  and `irrigation:reservoir:<r>` for each water body the tables name. Two pairs close each day, to float32: what
  was taken = what the channels and reservoirs gave, and what was taken = applied + loss. `:excess` (more applied
  than taken) must be zero. With `[irrigation] wells`, `irrigation:from_outside` leaves out the HRUs that took
  from a SWAT+ water body that day.
- **in the whole-basin balance** (`balance.py`), the channels' and lakes' outflow side gains
  `irrigation_from_streams` and `irrigation_from_lakes`, so their residual closes, and `irrigation_loss` is
  reported. The land keeps SWAT+'s `irr` (only `irrig%applied`, hru_control.f90). Of it, what the streams and lakes
  gave less the loss is the basin's own water; the rest came from outside or MODFLOW 6's wells. Water taken from a
  channel after that channel has routed its day shows in its storage the next day. The balance sums over the run,
  so only the run's last day can be off by that day's withdrawal.
- **at start-up**, a project with channel or reservoir irrigation on an older swatplus-bmi gets a warning that it isn't
  booked. The warning becomes a refusal where `[outputs] balance` is asked for.
- **not checked yet:** the constituents. `irrig(j)%water` is `rto * ch_stor`, nitrate and phosphorus included.
  Whether SWAT+ puts them on the field, and how that meets the stream transport's mass, needs checking before a
  study runs transport with channel irrigation.

**Not chosen.**

- An outside source in SWAT+ with a Basin Ledger place of use paying it back the next day. It needs no swatplus-bmi
  change, but the stream pays a day late, and in low flow the field gets water the stream never had.
- Water allocation's `irr` place of use (wallo_start_day, wallo_pou_deliv). It doesn't work in 62.0.1:
  wallo_pou_deliv tests `irrig(j)` before setting `j` and indexes its loop by `ihru`, not `ird`, and wallo_start_day
  sums the demand with `hru(ihru)%area_ha`.

Water allocation's places of use, Basin Ledger's intakes, have their own SWAT+ bug, found the same day. wallo_withdraw.f90
reads a place's demand as `pou(ipou)%pod(ipod)%duty`, where `ipou` is the place's position in its point of
diversion's list and `ipod` is the point of diversion's number. So it delivers nothing, or a stray value, to a place
of use on any channel but the first, and on a shared channel each place gets another's demand (request 5, now
confirmed). The chosen way doesn't go through water allocation.

**Tested** (`tests/test_irrigation_surface.py`). Osu_1hru's paddy table is switched to irrigate 1 mm (100 m3)
from its channel with sprinkler_med (efficiency 0.85), and the channel's storage coefficient is halved so it keeps
some water. It is coupled both ways on the synthetic example for three years, with the whole-basin balance.

- Thirteen actions found water, 100 m3 each.
- The channel gave what the HRU took every day, and what reached the soil was 85% of it.
- SWAT+'s land budget's irrigation was that 85% (1,105 m3), with none from outside.
- The channels closed to -113 m3 against 611,000 m3 of outflow. Without the irrigation term they would be off by
  about 1,190 m3.

swatplus-bmi 0.14.0's own tests cover:

- the channel's outflow and storage against a run without irrigation;
- a day the channel is short, which gives nothing;
- a reservoir as the source.

**Built (Nov 14, 2026): the start-up check and maps on the model's own grid.**

- **What is taken over** (`coupling/existing.py`; `Basin.takeover`, `basinledger check`). On the first day, once
  MODFLOW 6's packages have their entries, each package with flows is listed with how many of its entries a link
  sets, and which link: recharge from SWAT+ (every entry of `[recharge] package`), the stream exchange (the entries
  of `[exchange] package` the map gives a channel), seepage (its drains), groundwater up into the soil, and users'
  wells. The rest of each package is the model's, booked each day as `groundwater:boundary:<package>`, as before.
  The recharge Basin Ledger sets goes into the model's own recharge package, named in the config, so its calibrated
  recharge is replaced rather than added to; a model without one gets a recharge package of Basin Ledger's own on
  the map's cells with `[recharge] add = true` (built Nov 14, 2026). A user's well is an entry the model has (a city well already in it), or, with `add = true`, a
  well Basin Ledger adds in a WEL package of its own (built Nov 14, 2026; below, "wells the model doesn't have").
- **What would count water twice is refused:** another recharge package left as the model's where it recharges ground
  SWAT+'s recharge covers (on each cell, its own share beyond what SWAT+'s map leaves; 0.8.1), a UZF package (its own
  infiltration), and EVT with groundwater up into the soil. Noted, not refused: EVT otherwise (groundwater ET stays
  the model's), and SFR or LAK left as the model's while SWAT+'s channels are coupled (the same river carried by
  both models, if they stand for the same streams).
- **Maps on the model's grid** (`gridmaps.py`). `hru_map` places each HRU or aquifer polygon on the grid's columns by
  area, on each column's top active layer (inactive cells are common in such models), and reports ground outside the
  grid, over columns with no active cell, and slivers under 0.001 m2 (rounding along cell edges on a rotated grid).
  `stream_entries` reads a package's entries: an SFR package's reaches, or the distinct cells of a RIV or DRN
  package over all its stress periods. `channel_map` gives each entry to the channel whose line runs furthest
  through its cell. An entry no line crosses is reported and left as the model's; a study may set `reach_m`, a
  distance within which a line reaches an entry, and those are reported apart. A cell two channels cross goes to the
  longer and is reported. The length check compares each channel's line inside the model's active area with its
  length through the cells it was given, and, for SFR, with its reaches' own lengths. Both write the CSVs the coupling
  reads, in the grid's own cell form.
- **Tested on a synthetic model in someone else's style** (`examples/synthetic/existing.py`, `existing.toml`): a
  12 × 12 two-layer grid, rotated 15° at UTM-like coordinates, the top layer's outer ring inactive (10 ha active,
  Osu_1hru's aquifer), monthly stress periods of daily steps, its own recharge, a creek with a tributary no channel
  reaches, tile drains, a general-head and a fixed-head boundary, two city wells and riparian ET. Basin Ledger takes
  over the recharge, 10 of the creek's 12 entries and one city well. Coupled both ways for 75 days, the ledger closes
  every day across three stress periods, and DISV gives DIS's heads to 1e-6 m. With a month of one step, or of
  five growing, the run rewrites the time discretization to daily steps first and gives the same run (below,
  "daily steps").
- **The SFR line-up rule** (`sfr_problems`, the same in both paths): connections between channels are allowed from
  one channel's last reach into another's top reach, or from the model's own reaches into a top reach, and are cut
  each day by setting that top reach's upstream fraction to 0. Nothing new enters the ledger: the cut water leaves
  SFR as its external outflow, and SWAT+ carries it. Refused, by reach and channel: a confluence inside a
  channel, a channel leaving SFR from any reach but its last, a coupled channel flowing into a reach no channel has,
  and a channel that isn't one chain. A package built from SWAT+'s channel lines has nothing to cut and runs as
  before. `gridmaps.sfr_confluences` lists the reaches more than one reach flows into, with their cells and places,
  for the outlets a study puts in SWAT+. Tested on a hand-built network with a tributary (`tests/test_sfr_lineup.py`):
  lined up, each channel's reaches carry only that channel's water.
- **B, a fixed stage from SWAT+'s depth** (`[exchange] sfr = "route"`, the default, `"route_or_stage"` or
  `"stage"`): as described under point 3. Tested by hand on the tributary network (a channel with a confluence inside
  it runs as B, its water in at its top and at the confluence by length; every channel at a stage loses no more than
  went in), and coupled on Osu_1hru for a year: the ledger closes, each reach's stage is its streambed top plus
  SWAT+'s depth (or its top, where it lost all it had), and no day's loss is more than the channel's inflow.

**Built (Nov 14, 2026): a model in its own units, converted at each link** (Andrew: "Let's build that option").

- **The model stays as given.** Its units are DIS's `LENGTH_UNITS` (feet, meters or centimeters) and TDIS's
  `TIME_UNITS` (seconds, minutes, hours or days). Where either is undefined, as in Kalamazoo's conversion, the
  study states it (`[modflow6] length_units`, `time_units`) and a run that doesn't is refused at start-up. A unit
  stated otherwise than the model's own is refused, and so are years (a day isn't a whole step of them).
- **One place converts** (`Modflow6.get` and `set`, coupling/modflow6.py). Every link reads and sets MODFLOW 6's
  memory through them, so each value crosses in meters, cubic meters, days and kilograms whatever the model holds:
  recharge (m d-1), the stream exchange's stages, bottoms, conductances and fluxes on RIV, DRN and SFR (A and B
  alike), users' wells, groundwater up into the soil, the cell areas the recharge map is checked against, heads,
  every package's flow and storage booked in the ledger, and a transport model's concentrations, its sources' and
  its mass budget (concentrations as kg per the model's volume unit). Each variable converts by its dimension, a
  (length, time) pair (`DIMENSION`); one name meaning two things (EVT's rate, a depth rate, and MAW's, a flow) is
  told apart by package type. Integers (counts, nodes, status) are never converted. In a model not in meters and
  days, a real value of a dimension not listed is refused rather than passed through; in meters and days nothing
  is converted, so models Basin Ledger builds run exactly as before. Simulated time and the one-day step are
  checked in days.
- **Maps** (`gridmaps.py`): the grid's world coordinates are in its length units, so a grid in feet takes polygons
  and lines projected to a CRS in feet; areas and lengths come out in square meters and meters, by the grid's
  `LENGTH_UNITS` or the `length_units` a study gives where it is undefined.
- **The start-up check reports it.** `basinledger check` prints the model's units and every factor (lengths ×
  0.3048, areas × 0.0929, flows × 0.0283 to m3 d-1, conductances, depth rates, concentrations), with which units
  were stated in the config; a run in other units than meters and days starts with the same line as a warning.
  `Basin.check(..., units=[])` returns it.
- **What isn't converted, because it is the model's:** its solver settings (IMS's closure criteria and the
  backtracking limits of its moderate and complex settings are absolute, in its units, and its builder set them),
  the files MODFLOW 6 writes (heads and budgets in its units), and SFR's Manning's constant (checked for its units,
  above). MODFLOW 6 calibration parameters multiply the model's values, so they carry no units.
- **Tested on twins** (`tests/test_units.py`): the same model in meters and days and in feet and days, feet and
  seconds, or centimeters and hours, every length, area, rate, conductance and tolerance converted, so MODFLOW 6
  solves one problem. MODFLOW 6 alone (recharge, a well and stages set; heads, every package's flows and storage
  read), SFR routed and at SWAT+'s stage, solute mass with sorption, maps on DIS and DISV, and a restart's remaining
  simulation all give the meters twin's values to 1e-6. The synthetic foreign model coupled to Osu_1hru for 75 days
  in feet and days, and in feet and seconds left undefined and stated in the config, gives its meters twin's ledger
  to 1e-6 and closes across each converted link (recharge received = made, each well delivered = requested, the
  model's own well read back at its rate). The twins take IMS's simple settings, with the residual criterion a
  tenth as tight in seconds: the solver can't reach 1e-8 m3 d-1 when it is 4e-12 ft3 s-1.
- **Waiting until a study needs them** (Kalamazoo's points 2 to 4): storage for daily steps, an inset of a model
  too large to run, and MAW wells as users' wells.

**Built (Nov 14, 2026): daily steps, each stress period kept** (Andrew: yes to building it next).

- **Only TDIS changes, in the run's copy** (`coupling/timesteps.py`, `daily_steps`). Each stress period keeps its
  place and length and is cut into one-day steps, its growth factor 1. The number and order of periods are
  unchanged, so every package's period blocks, time series, observations and output control apply to the same
  periods as before. Each rewritten row keeps the original after it (`was ...`), which MODFLOW 6 reads past, and
  the folder a study handed over is never touched. A model in daily steps already is left as it is; Basin Ledger's
  own builders write daily steps, so its own models are unchanged.
- **Periods that aren't whole days** (30.4375-day months, 36 hours) end on the nearest day, each end measured from
  the simulation's start so nothing builds up: no end moves more than 12 hours, and the start-up says how many moved
  and how far. A period too short to keep a whole day of its own is refused. Time units are the model's, or stated
  in `[modflow6] time_units` where TDIS leaves them undefined, as for the conversion.
- **Adaptive time stepping** (ATS6) is commented out: every step is a day.
- **Steady periods** are cut into days like the others: each day is solved without storage, with that day's
  recharge and exchange. A long steady period becomes many steady days; a study that wants it as a start instead
  runs it apart and starts from its heads.
- **Output control** keeps its words: `ALL`, `FIRST` and `LAST` mean what they did, `STEPS` and `FREQUENCY` count
  the new daily steps, and a model that saved every step now writes every day (Pleasant Lake: 2,558 days of heads
  and budgets instead of 421 steps).
- **The calendar.** MODFLOW 6's first day is the run's first day. Where TDIS has a `START_DATE_TIME` that differs
  from SWAT+'s start, the start-up says so and by how many days, since monthly periods carry their dates' inputs.
- **The start-up reports it.** `basinledger check`, and a run's first warnings, say what was rewritten: the periods,
  the days, the steps they had and whether they grew.
- **Restarts across stress periods** (`timesteps.remaining_days`, under Restarts above): a copied model's days left
  from any day, its periods renumbered and its time series moved back.
- **Tested** (`tests/test_timesteps.py`, `tests/test_existing.py`): on TDIS files alone, monthly periods of one
  step and of five growing by 1.2, daily steps left untouched, 365.25-day years in equal months, a model in hours,
  undefined, stated and years' units, ATS, the start date, a one-period restart, and Pleasant Lake's 85 periods (its
  2,558 days, each period its own length). With libmf6, the synthetic foreign model in five growing steps a month,
  rewritten, gives its daily twin's heads to the last digit for 59 days. Coupled to Osu_1hru for 75 days, the same
  model gives the daily model's ledger to 1e-12; handed over as a folder dated two years after the run, the check
  rewrites its steps, notes the 730 days, and leaves the folder as it was.

**Built (Nov 14, 2026): the mover in the line-up rule** (Pleasant Lake's second need).

- **Read from its files** (`coupling/mover.py`). libmf6 holds each mover's types and values (`<model>/MVR` for a
  model's own, `GWF-GWF_<n>/MVR` for an exchange's) but not which entries a move joins, so Basin Ledger reads the
  mover's file: a model's own from its name file's `MVR6`, an exchange's from the exchange's options; with or without
  `MODELNAMES`; each period block in effect until the next, as MODFLOW 6 reads them.
- **A move is a connection to the rule.** A move from one of the coupled SFR package's reaches to another, or into
  one of its reaches from another SFR package or another model's (taken as the model's own reaches), is checked
  as SFR's connections are: allowed from a channel's last reach (or the model's own) into a channel's top reach, a
  channel problem anywhere else (B runs it). Allowed moves are cut each day after the day's period data are read,
  their value set to move nothing: 0 for FACTOR and UPTO, 10^30 for EXCESS and THRESHOLD. The water stays with the
  provider, down its own connections or out of SFR as its external outflow, which SFR's budget books; SWAT+
  carries it on, as for a cut connection.
- **Refused by name**, with the mover and the period block's move: a move within a channel (not built); from a
  coupled reach to a reach no channel has, to another package or to another model (SWAT+ routes the channel's
  water); and into a channel from a lake's outlet or a well (water SWAT+'s channel doesn't see: a lake's outlet
  water isn't groundwater, so it would come into SWAT+'s channel from outside both models; kept refused, Nov 15,
  2026: no model in hand needs it. A lake SWAT+ has a reservoir for is coupled with `[lakes]`, its outlets cut;
  otherwise the move is left out of the run's copy, the outlet's water leaving the model). Moves among the model's own entries stay the model's: a drain's water moved into the model's own
  reaches is the model's boundary flow, as before.
- **A drain's move into a coupled channel** (built Nov 15, 2026) is cut each day and the drain's water is that
  channel's the next day, as the exchange's drains' seepage is (`exchange:<channel>:drains_moved`, part of
  `to_stream`; the drain's entry Basin Ledger's in the takeover): it leaves the aquifer either way, and SWAT+ carries
  the channel's water. A drain the exchange's drains map to another channel is refused.
- **Pleasant Lake:** the exchange's two moves carry the inset's outlet reaches into two of the parent's top reaches.
  Coupling the parent, they line up and are cut; coupling the inset, they take its coupled streams to the parent and
  are refused, until both models are coupled together (need 3).
- **Tested** (`tests/test_mover.py`, `tests/test_central_sands.py`): the line-up network with its tributary joined
  through the mover instead of SFR's connections. Lined up, the move is cut and the main stem carries only its own
  water while the tributary's leaves SFR at its last reach; the model's own tributary moved into a top reach is cut
  and keeps its inflow; each of the four types is cut each day across period blocks; a move into the middle of a
  channel is refused for A and runs as B; and the refusals and the drain's move into the model's own reaches. On
  Pleasant Lake, the mover read from the exchange's file and cut through it.

**Built (Nov 14, 2026): restarts across stress periods** (What's next, 4).

- **The days left, as text** (`timesteps.remaining_days`, called by `remaining_simulation` on the run's copy after
  its steps are rewritten to days). TDIS keeps the periods not yet over, the one the restart day falls in shortened
  to its days left. Every input file the simulation reads (each model's packages, each exchange, and the movers,
  observations, time series and time-array series their options read) has its PERIOD blocks renumbered: blocks from
  that period on move down, the last block before it becomes period 1 where that period has none of its own (its
  data are in effect that day), and earlier blocks are left out. Time series and time-array series move back by the
  days run, so each value falls on the same day. Nothing else in the files changes.
- **Tested:** renumbering for each place a restart can fall (`tests/test_timesteps.py`), time series and
  time-array series moved, and the synthetic foreign model cut at February 10th (19 and 16 days left, its packages
  renumbered, flopy reading the result). MODFLOW 6 alone, the model in five growing steps a month with a city
  well on a time series, restarted at day 40 from the unbroken run's heads, gives the unbroken run's heads and well
  rate every day to the last digit. Coupled to Osu_1hru, handed over as a folder and saved on February 10th, the
  restarted run's ledger and heads are the unbroken run's to the last digit (`tests/test_existing.py`).
- **Still to save:** the state of packages that hold water from day to day beyond MAW, LAK and a coupled UZF (SFR
  with storage, CSUB); a model with them restarts with their files' starting state, and the restart says so for each
  such package.

**Built (Nov 14, 2026): one model of a simulation with several.** A simulation can hold more than one groundwater
model, joined by GWF-GWF exchanges and solved together (an LGR inset and its parent, or neighbors). Basin Ledger
couples one (`[modflow6] model`). What crosses its GWF-GWF exchanges to the others is now booked as water from or to
outside, `groundwater:boundary:gwf-gwf_<n>` (`Modflow6.exchanges` and `exchange_flow`, from libmf6's SIMVALS, positive
into the exchange's first model), so the coupled model's daily closure holds; before, a coupled run of such a model
would have stopped on its closure. The start-up check notes each exchange and the model on its other side. Tested
on the synthetic foreign model with a neighbor east of it (`neighbor=True`), coupled 75 days: the ledger closes
every day and the exchange brings the regional water in (`tests/test_existing.py`).

**Built (Nov 15, 2026), on the config recommended and chosen by Andrew: several groundwater models coupled
together** (Pleasant Lake's need 3). libmf6 already solves every model of a simulation together; Basin Ledger now
couples more than one of them.

- **The config.** `[modflow6] models = ["kzoo", "kzoo_east"]` (the first is the one libmf6 is started for; `model`
  and `models` together are refused). Maps stay one file each, with a `model` column naming each row's model (a row
  without one is the first model's); a well takes `model` beside its `cell`, as do a lake, the exchange
  (`[exchange] model`) and a head output. The other way, a `[modflow6.<model>]` table per model with its own maps,
  repeats more and checks less (the area check needs every model's cells at once); Andrew kept the list (Nov 15).
- **The cells in one sequence** (`modflow6.Models`): each model has a view through the one libmf6 (`Modflow6.view`:
  its own grid and packages, the simulation's time and units), and their cells are numbered one model after the
  other. A map, the recharge link and the wells take a cell of any of them without knowing there are several: a
  package named in several models (the recharge package, `rch_swb` in each) is one package whose entries are each
  model's in turn. Models in different length units are refused (the conversion is one per run).
- **Recharge.** One map over every model; each HRU's or aquifer's area is checked against all its cells at once, so an
  overlap where an inset's parent cells aren't inactive is caught. The ledger adds each model's share
  (`recharge:received:<model>`).
- **The ledger.** Each model's own accounts under `<model>/` (`groundwater:boundary:kzoo_east/chd_regional`), its
  storage and its closure (`groundwater:<model>:closure_share`), checked every day with the whole's. A GWF-GWF
  exchange between two coupled models is booked once, inside the groundwater (`groundwater:exchange:gwf-gwf_<n>`,
  positive into its first model), and cancels in the whole's closure; one to a model not coupled stays a boundary,
  as before. The start-up check lists each model's packages as `<model>/<package>` and notes each exchange.
- **Streams in several models.** An exchange map whose rows name more than one model runs the streams through each
  model's package (`exchange.StreamExchanges`): one exchange per model, the day's inflow, supply limit and exchange
  asked of each and put together by channel. A channel through RIV may be in several models (built Jan 2, 2027;
  below); through SFR it is in one, or it is refused. The SFR line-up rule takes the other models' maps (`sfr_problems(..., others)`): a coupled
  reach giving water through the mover to another model's coupled reach lines up as a connection between channels
  does, from its channel's last reach into the other's top reach, and is cut; into the same channel there it is a
  move within a channel, refused. On Pleasant Lake, each model's SFR to its own lines with a SWAT+ outlet where the
  inset meets its parent: the mover from the inset's two outlet reaches into the parent's top reaches lines up on both
  sides and is cut; the lines as SFRmaker numbered them, the same line on both sides of the edge, are refused as a
  move within a channel (`tests/test_central_sands.py`).
- **A channel in several models** (built Jan 2, 2027; `docs/design/cross-model-channels.md`). A refined inset on a real
  stream network has channels crossing its edge. Through a river package such a channel's exchange is the sum over
  its models, and it has one limit: after each outer iteration, one depth is found for the channel from its river and
  lake entries in every model, at their own heads, with every model's drains' seepage added to what it has, and its
  stages are lowered by it in all of them (`exchange.supply_limit`). So a model cut in two gives the whole model's
  answer, a gain on one side pays for a loss on the other, and the channel's water is counted once. The models must
  be in one MODFLOW 6 solution, as models joined by a GWF-GWF exchange are. Models that share no channel keep a limit
  each. The ledger books each model's part, `exchange:<channel>:to_stream:<model>`, paired with the channel's total.
  Through SFR it is refused: SFR would have to pass the channel's water from one model to the other inside the
  solve. `[rivers] exchange_in_stage = "today"` still takes one model's exchange.
- **Drains and lakes at a fixed stage** (built Nov 15, 2026): each model's own (`[exchange] drains` or `lakes`, a
  package named alike in each), mapped by the map's rows (`exchange.part_map`). With a river package their channel's
  reaches may be in another model, and a model may have drains or lakes and no river package (Jan 2, 2027); with
  SFR, a drain or lake whose channel's reaches are in another model is refused.
- **Wells on both sides of an edge.** A `[[wellfields]]` entry takes wells in several models, each `[[wells]]` entry
  naming its own. One `[[wells]]` or `[[ground]]` entry's `cells` are in one model.
- **One model's links.** A lake, the head outputs and an exchange in one model name their model (`[exchange]
  model`).
- **Across the models** (built Nov 15, 2026): `[recharge] add` adds a package in each model the map has cells in;
  `[rivers]` sets the stage of each model's river package of that name on its mapped cells; groundwater up into the
  soil takes the soil package in each model with mapped cells, set and read across them (`Models.node_values`,
  `entry_values`, `set_entries`; `Models.set` without a model refuses a package that's in several). Transport is
  refused with several models: it needs a transport model per groundwater model and species, the exchanges between
  them and a mass budget per model.
- **Restarts** save every model's heads and set them back.
- **Tested** (`tests/test_models.py`) on the synthetic foreign model and its neighbor, both coupled: Osu_1hru's
  10 ha aquifer recharging 64 of kzoo's top cells and 36 of its neighbor's through one map (each model's share as the
  map's, 36:64, every day), a second plant on a well added in the neighbor, the exchange between them inside the
  groundwater, each model's closure and the whole's holding over 75 days; a restart continuing the unbroken run to
  the last digit; the models' cells in one sequence; the settings read and refused.
  With streams in both models, MODFLOW 6 alone: the synthetic creek in kzoo and a losing river in its neighbor, one
  exchange through both, the supply limit holding the neighbor's river to the water its channel carries; with each
  model's tile drains and the neighbor's lake, each model's seepage and lake flow back to its own channel. Coupled
  with SWAT+: a recharge package added in both models (75 days), both river stages from SWAT+'s depth (30 days), and
  groundwater up into the soil from both (75 days), every closure holding.
- **Next for Pleasant Lake:** the study's SWAT+ build, with an outlet where the inset meets its parent and the lake as
  a reservoir.

**Built (Nov 14, 2026): wells the model doesn't have** (a new large user's, the question Basin Ledger exists for).
A `[[wells]]` entry with `add = true` is a well the model lacks: Basin Ledger writes a WEL package of its own, named
by the well's `package`, into the run's copy (`existing.add_wells`), one entry per such well at its cell with a rate
of 0 in the file, and lists it in the model's name file; the users' routes set its rate every day, as for the
model's own wells. The package is all Basin Ledger's in the start-up check's table, and the check notes each well
added. Refused: a package name the model already has (a well added never mixes with the model's own entries), a cell
in the wrong form for the grid, and two added wells at one cell of a package. The folder handed over is untouched; a
restart re-keys the added package with the rest. Tested on the synthetic foreign model (`tests/test_existing.py`): a
second plant drawing from a well added in the bottom layer, coupled 75 days, gets what it asked for every day and the
ledger closes; the refusals. MAW wells as users' wells are built too (Kalamazoo's point 4, above).

The same for recharge: `[recharge] add = true` gives a model without a recharge package one of Basin Ledger's own
(`existing.add_recharge`), an RCH list package named by `[recharge] package` with one entry per cell of the recharge
map (a CSV of cells), its rates set every day from SWAT+. A model that has a recharge package of its own is refused
at the takeover, as before (recharge would be counted twice); a map given as `all:` or by nodes is refused (it names
no cells to put the package on). Tested on the synthetic foreign model with its recharge taken out of its name file:
the check lists the package as Basin Ledger's, and coupled 75 days the recharge received is the recharge made and
the ledger closes.

**Plan.** A design pass on the open questions (done above); then the start-up check and maps on a foreign grid, tested
on the synthetic foreign model and then a published model; then stress periods and restarts; then solutes. Each a
minor release with tests.

## A block of a run for the cutaway (asked Dec 2, 2026, for Basinworks' block cutaway; built)

*Andrew, Dec 2, 2026: integrate the visualization work, definitely the cutaway; then, build the extractor.*

Basinworks' block cutaway (its design 0009) draws a box of a coupled run's cells cut open along a line: the land, the
layers and the water table on the cut's face, and dots moving at the water's own speed. It reads a **block file**
(`block.json` and `block.npz`, its contract in Basinworks' `block.py`). Reading a run is Basin Ledger's business, so the
extractor is here: `basinledger block <spec.toml>` (`block.py`). It changes nothing in the run.

**From the run.**
- *Groundwater:* the grid, the saved day's heads (the last by default), specific yield, and specific discharge at each
  cell centre from the saved face flows. That is the mean of a cell's two opposite faces over the face's saturated
  area. The top face of layer 1 carries the flows through the top, so water leaving to a river leaves upward. Each
  cell's flows must balance, and the largest residual is written into the block (`source`). An extraction stops above
  1e-3 m3/day.
- *Package roles from the config:* `[groundwater_to_soil] package` is the link up into SWAT+'s soil and `[exchange]
  drains` the springs. Any other DRN package is a drain outside the surface model. Every RIV package is a river, and
  the river stage is the exchange's river package's input stage.
- *Wells:* the `[[wells]]`, named. A user's numbered wells share a name.
- *SWAT+:* each cell's soil depth and percolation travel time from soils.sol and the HRUs' ground on the cells. The
  channels' mean flow, flow-weighted sediment, nitrate and total P over the years channel_sd_yr.txt printed, and their
  mean speed by Manning's equation in SWAT+'s bankfull rectangle [A]. The network to the outlet; the reservoirs as
  lake cells, each matched to its reservoir by location (the distance is kept as `off_cells`). The basin's yearly
  water balance, and nitrate in recharge by aquifer unit through the routing units. Each cell's nearest weather
  station, and those stations' rain.
- *Daily, from the ledger:* each drawn channel's and each lake's exchange with the aquifer, the recharge handed to
  MODFLOW 6, and the printed gage channels' flow over their mean across the channel years [A].

**From the modeller,** in the spec: what the run doesn't hold. That is the box, the grid's coordinate system, the
geometry (channel lines, the outline of the area the study is about, gages, observation wells: GeoJSON, in lon/lat or
model metres), display names for wells, the gage chart's panels as sums of channels and of observed columns, the views
to go to, and the study's words.

**Checked against the sketch (Dec 2, 2026).** The Nov 30 sketch's Rappahannock block was written once by the sketch's
own scripts and once by this extractor from the base run and its config. The data the page draws came out identical:
- every groundwater and soil array, the cuts, budgets, pumped cells and rates;
- all 434 channels with their lines and numbers;
- the lakes, and the 421 drawn channels' daily exchange.

The page's static drawing at the default view was identical pixel for pixel, except the rain strip's reworded title.
The differences are the station set (123 stations that some cell has as its nearest, against the sketch's lon/lat
rectangle of 132), rounding in the daily ratios (2e-6 relative), and names: the extractor trims trailing spaces and
takes display names from the spec. The run's data never leaves the modeller's machine.

**Tests** (`tests/test_block.py`, with libmf6). A small three-layer model run through libmf6:
- every cell's flows balance;
- with no other boundary, the block's flows through the top, its wells and its storage add to nothing;
- the package roles follow the config;
- the vertical flux under the river follows the river's exchange;
- a box names its wells in its own cells;
- the command line writes a block.

SWAT+'s small parsers are checked against values worked by hand (Manning's speed, a soil's travel time).

## Examples and private studies

- **Synthetic** (`examples/synthetic`, built): SWAT+'s bundled Osu_1hru project (10 ha, 2010–2023), with three
  configs. In `basin.toml` its recharge rate is spread over a 41 × 41 MODFLOW 6 grid of 50 m cells with a river along
  one edge, and a synthetic user pumps one well. `surface.toml` adds a river user, a utility and rules. `two_way.toml`
  couples Osu_1hru both ways with a 10 ha aquifer. It exists for the tests and the notebook. Its places and numbers
  mean nothing.
- **Plaster Creek** (`examples/plaster-creek`, built): Plaster Creek above USGS 04119055 in Kent County, Michigan.
  - **Built:**
    - nextgen-michigan's calibrated NextGen run (16 catchments, hydrofabric v2.2, two-stage calibration), replayed;
    - an assumed 300 MW campus on utility water from outside the basin, stepped by `CoolingWaterBmi` on the run's own
      forcing.
  - **Calibration status:** streamflow at the gage is calibrated, and the record carries both nextgen-michigan's
    published fit and Basin Ledger's recomputation of it. A test checks the two agree with the record. Low flow is
    approximate (7-day lows 8–18% below observed in 2020–2022), and the calibration is for the gage, not the ungaged
    headwaters.
  - **Groundwater (built, screening):** a MODFLOW 6 model under the calibrated surface, from public data
    (`examples/plaster-creek/groundwater`).
    - 250 m cells, 3 layers after SIR 2010-5109's scheme, K by mapped glacial unit and bedrock subcrop.
    - Recharge is CFE's daily percolation from a NextGen rerun.
    - River stages follow t-route's depth (`[rivers]`), and base flow is reported per flowpath.
    - The fit: heads have an RMSE of 7.9 m against Wellogic; mean base flow is within 4% of the gage's separation, but
      too steady.
  - **The demo** (`docs/plaster-creek-demo.md`): the campus on its own well against utility water, by year type;
    Glover against MODFLOW 6; one-at-a-time ranges; the utility's capacity.
  - **Next:**
    - fit the groundwater with PEST++ IES;
    - extend the forcing to include 2012;
    - replay nextgen-michigan's scenario runs;
    - SWAT+ on the same catchments for water quality.
  - **The groundwater model's starting point:** USGS's regional Lake Michigan Basin model (Feinstein et al., 2010) is
    SEAWAT-2000/MODFLOW-2000, 20 layers with about 1.5 km inner cells. The MODFLOW-NWT inset models derived from it
    are archived (doi:10.5066/F76D5R5V). Either can be converted to MODFLOW 6 with flopy and refined around the basin.
    The model's own files for 2010 weren't found in a data release; this needs checking with USGS.
  - **Calibration data for what's next:** Michigan well records for groundwater, and the Plaster Creek TMDL record
    (E. coli, sediment and biota) for water quality. Until those models are calibrated, they are screening.
- **Studies** live in their own repositories, one per basin, never here. A client study is private. A study:
  - depends on `basinledger` at a pinned version;
  - follows the example layout (`basin.toml`, `fetch.py`, `maps/`, `calibration/`, a write-up), with client data in
    its own folders under the client's confidentiality terms;
  - runs the same engine, so a result can be reproduced from its config and its data.

  Anything a study needs from the engine is added here first, generally, with a test on the synthetic example.
  Nothing from a client study comes back into this repository or into Water Ledger.

## What's next

Done on the synthetic examples (Nov 4, 2026):

- the command line and outputs;
- the utility chain;
- the rules;
- surface routes;
- the two-way RIV exchange;
- MODFLOW 6 restarts;
- the calibration module's structure.

Done for 0.2.0 (Nov 5 to 7, 2026), each tested on the synthetic examples, and all but transport run on a study's
coupled model:

- `CoolingWaterBmi`'s limit and dry-mode inputs (waterledger-models 3.11), with the rules on a real cooling user;
- intake concentrations on users, and a return's heat at its point source;
- stage from SWAT+'s channel depth (swatplus-bmi 0.2.0);
- conservation across links, the whole-basin balance, capture, stream temperature, groundwater transport;
- scenarios from one saved warm-up (`scenarios.py`; a study runs its cases in parallel processes), with the warm-up's
  soil check.

Done for 0.3.0 (Nov 8, 2026): recharge HRU by HRU on swatplus-bmi 0.6.0's HRU percolation (Recharge from HRUs), tested
on Osu_1hru and Ames_sub1 and run on a study's coupled model.

Done for 0.4.0 (Nov 9, 2026), on swatplus-bmi 0.7.0: weather into SWAT+'s gage records from a run's first day (Weather
into SWAT+), and groundwater up into the soil, with the drain and no cap chosen (Groundwater up into the soil). Not
built: the start-up check refusing EVT or UZF alongside groundwater into the soil.

Done for 0.5.0 (Nov 10, 2026): MODFLOW 6 vertex grids (DISV), cells as layer, icell2d throughout (Cells,
under NextGen geography), for a study's quadtree grid refined around its site.

Done for 0.6.0 (Nov 11, 2026): the two-way exchange through SFR (Two-way: stream-aquifer exchange);
calibration parameters written into SWAT+'s and MODFLOW 6's files, and PEST++ IES files (Calibration).

Done for 0.7.0 (Nov 11, 2026): SFR reaches built from SWAT+'s channel lines (Through SFR), and
`basinledger check` (Conservation across links, checked at start-up).

Done for 0.8.0 (Nov 15, 2026): extending an existing MODFLOW 6 model (the second way in, next item 7 below): the
start-up's takeover, maps onto a grid Basin Ledger didn't write, a model's own units and stress periods, the SFR
line-up rule and the mover, restarts of a model with several stress periods, wells and recharge and storage added
to the run's copy, MAW wells, several models coupled together, LAK lakes on SWAT+'s reservoirs and irrigation from
wells (swatplus-bmi 0.11.0); and lakes at a fixed stage through their outlet channels, check's start-up hooks and the
recharge precision bound, what the Clam basin study ran on.

Built Dec 1, 2026, on the `universal-driver` branch and held from merging until it makes sense against the
Rappahannock study: the surface model optional, the run's own clock, and runs of MODFLOW 6 with users, SWMM alone or
over MODFLOW 6, and users alone (`components-and-links.md`, round A). Rounds B (water into SWMM) and C (rules on
model inputs, the study's forcing into SWMM and users) aren't built. Round D's first case is built on the same
branch: MODFLOW 6 at its own steps (monthly, say) under daily SWAT+, its one-way links exchanging at its steps.

Next:

1. Water quality's stage 2: loads through SWAT+'s streams, on swatplus-bmi 0.5.0's species variables (Water quality
   across links).
2. Point source loads (asked of swatplus-bmi).
3. Two-way refinements: leaks and infiltration in the chain exchanged with MODFLOW 6; SFT for transport with an SFR
   exchange.
4. Restarts for MODFLOW 6 models with several stress periods (built Nov 14, 2026), and the advanced packages' own
   state, LAK's and MAW's (built Nov 15), a coupled UZF's waves (built Dec 6; CSUB's still to save).
5. MODFLOW 6 parameters by pilot point (built Nov 15, 2026: ordinary kriging in numpy, Calibration); USGS groundwater
   levels as observations.
6. AORC forcing for SWAT+ and the users; the SWAT+ project builder on the hydrofabric, with outputs at every nexus.
7. Extending an existing MODFLOW 6 model (decided Nov 14, 2026; the section above): the start-up check and maps on a
   model Basin Ledger didn't write, then stress periods and restarts, then solutes.
8. Plaster Creek, in the calibration order above:
   - the SWAT+ project on the hydrofabric, which blocks stage 1;
   - stage 2 prepared on NextGen's recharge as an interim forcing;
   - extend NextGen's forcing to include the 2012 drought;
   - add existing pumping once it can be placed;
   - SWAT+ on the same catchments for water quality.

## References

- Bailey, R.T., Abbas, S., Arnold, J.G., White, M.J., 2025. SWAT+MODFLOW: a new hydrologic model for simulating
  surface–subsurface flow in managed watersheds. Geosci. Model Dev. 18, 5681–5697.
  https://doi.org/10.5194/gmd-18-5681-2025
- Feinstein, D.T., Hunt, R.J., Reeves, H.W., 2010. Regional groundwater-flow model of the Lake Michigan Basin in
  support of Great Lakes Basin water availability and use studies. USGS SIR 2010-5109.
  https://pubs.usgs.gov/sir/2010/5109/
- Hughes, J.D., Russcher, M.J., Langevin, C.D., Morway, E.D., McDonald, R.R., 2022. The MODFLOW Application Programming
  Interface for simulation control and software interoperability. Environ. Model. Softw. 148, 105257.
  https://doi.org/10.1016/j.envsoft.2021.105257
- Bolton, D., 1980. The computation of equivalent potential temperature. Mon. Weather Rev. 108, 1046–1053.
  https://doi.org/10.1175/1520-0493(1980)108<1046:TCOEPT>2.0.CO;2
- Moriasi, D.N., Gitau, M.W., Pai, N., Daggupati, P., 2015. Hydrologic and water quality models: performance measures
  and evaluation criteria. Trans. ASABE 58(6), 1763–1785. https://doi.org/10.13031/trans.58.10715
- Rutledge, A.T., Mesko, T.O., 1996. Estimated hydrologic characteristics of shallow aquifer systems in the Valley
  and Ridge, the Blue Ridge, and the Piedmont physiographic provinces based on analysis of streamflow recession and
  base flow. USGS Professional Paper 1422-B.
- Sanford, W.E., Nelms, D.L., Pope, J.P., Selnick, D.L., 2012. Quantifying components of the hydrologic cycle in
  Virginia using chemical hydrograph separation and multiple regression analysis. USGS SIR 2011-5198.
- Sommerlot, A., 2026. swatplus-bmi: run SWAT+ one day at a time through BMI. Zenodo.
  https://doi.org/10.5281/zenodo.23963201
- Other couplings: `docs/prior-art.md`.

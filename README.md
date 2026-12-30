# Basin Ledger

[![PyPI](https://img.shields.io/pypi/v/basinledger)](https://pypi.org/project/basinledger/)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.23967791.svg)](https://doi.org/10.5281/zenodo.23967791)
[![test](https://github.com/northlinehydrology/basinledger/actions/workflows/test.yml/badge.svg)](https://github.com/northlinehydrology/basinledger/actions/workflows/test.yml)
[![nightly](https://github.com/northlinehydrology/basinledger/actions/workflows/nightly.yml/badge.svg)](https://github.com/northlinehydrology/basinledger/actions/workflows/nightly.yml)

A basin's water, quantity and quality, balanced per time step across coupled models.

The code was written with AI assistance (Claude, by Anthropic), designed and directed by Andrew Sommerlot. See
[AI use](#ai-use).

Basin Ledger couples a watershed model, a groundwater model and the models of large water users through BMI, and
steps them together one day at a time with one Python driver:

- **SWAT+** through [swatplus-bmi](https://github.com/northlinehydrology/swatplus-bmi)
  ([doi:10.5281/zenodo.23963201](https://doi.org/10.5281/zenodo.23963201)), which runs stock SWAT+ 62.0.1 under
  outside control;
- **NextGen**, as finished NextGen In A Box runs replayed daily, with results keyed to hydrofabric ids;
- **MODFLOW 6** through its own BMI/XMI (`libmf6`), from Python with USGS's
  [modflowapi](https://github.com/MODFLOW-ORG/modflowapi);
- **water users** as BMI components from
  [waterledger-models](https://github.com/northlinehydrology/waterledger), starting with data center cooling
  (`CoolingWaterBmi`);
- **nested sites**: an EPA SWMM 5 model of a campus or any site, through
  [epaswmm-bmi](https://github.com/northlinehydrology/epaswmm-bmi)
  ([doi:10.5281/zenodo.24705699](https://doi.org/10.5281/zenodo.24705699)), stepped at its own minutes to each day's end.

Every volume and mass that moves between models is entered in a ledger twice, as sent and as received. A day where
they differ stops the run. Basin Ledger is a sibling of [Water Ledger](https://waterledger.org). Water Ledger
estimates one campus's water from public data. Basin Ledger follows that water through a basin's streams and aquifers.

**Status: early (0.64.0).** Built and tested:

- the water-user interface, with controls a rule can set (a withdrawal limit, dry mode), and a user's other outputs
  (power, time, heat not removed) booked each day;
- routes: MODFLOW 6 wells, SWAT+ water allocation intakes (on any channel or reservoir, several to one served senior
  first, with swatplus-bmi 0.14.0; a user drawing from one returns only what it got, the next day) and point sources,
  outfalls, returns to the ground (an aquifer cell: septic drainfields, leaks), water from and to outside the basin;
- water systems (towns as systems): sources by share or priority (reuse of a plant's effluent among them), customers
  by class with daily or monthly demand, losses and leaks, sewer, septic, water put on the land (`land` and
  `land_to` on a class: SWAT+'s fields, a SWMM site's subcatchments) and consumption, the plant's outfall, a
  shortfall scaling the day and returns the next day;
- feedback rules: curtailment, dry mode, drawdown limit, and dry mode or a cap above a reach temperature;
- SWAT+ recharge into MODFLOW 6 (one-way), per aquifer or HRU by HRU (each HRU's percolation on the cells under its
  ground, from swatplus-bmi 0.6.0), optionally through a delay between the soil and the water table (a linear store
  per cell, tau in days by cell or zone, calibratable; `[recharge.delay]`, off unless set) or MODFLOW 6's unsaturated zone (UZF)
  on the cells a study chooses, the delay on the rest, with the percolation's mass through UZT (`[recharge.uzf]`),
  and the two-way stream-aquifer exchange through MODFLOW 6's river, drain or
  streamflow routing (SFR) packages, with SFR's reaches built from SWAT+'s channel lines, and lakes at a fixed stage
  coupled through their outlet channels; a loss SWAT+ couldn't supply the next day owed and carried to the
  channel's next days, and the link held to close over the run (`Basin.check_link`); a floor under a river stage set from SWAT+'s depth, cell by cell from a
  column of the rivers' map (`[rivers] stage_floor`), for main stems whose bottom sits below the surveyed surface;
  that stage with today's exchange in it rather than yesterday's (`[rivers] exchange_in_stage = "today"`), so a
  well-connected river doesn't swing between gaining and losing day to day; and the exchange into SWAT+'s channels
  on its own day rather than the next (`[exchange] timing = "same_day"`: SWAT+'s day run twice, a probe for MODFLOW
  6 first), so a storm's loss to bank storage comes off the storm and not the day after;
- SWAT+'s channels' own books (`[checks] channel_water`, on by default, swatplus-bmi 0.23.0): each channel's day
  closed from what swatplus-bmi reports of it, rain, evaporation, transmission loss, diversions and floodplain storage
  included, to SWAT+'s float32 rounding, a day that doesn't close stopping the run; and SWAT+'s rain and evaporation
  on a channel's footprint left to the land (`[swatplus] channel_surface = "land"`, opt-in);
- a household well group's wells as arrays (waterledger-models' HomeWellsBmi): each well's cell's head and
  concentration in, each well's withdrawal and septic return to its own cells, the short, dry and over-standard
  wells counted; a plant's outfall into a water user (a lagoon town), returns by destination, wholesale between
  systems, a sewer split across plants, inflow and infiltration, and users' parameters in calibration (design 0028);
- a warm start with SWAT+'s parameters the run's own (`restart_parameters = "own"`), for calibration from a
  warmed-up state;
- MODFLOW 6 on a structured grid (DIS) or a vertex grid (DISV, such as a quadtree refined around a site): maps, wells,
  head outputs and rules name cells as `layer, row, col` or `layer, icell2d`; every solve checked for non-finite
  heads, a run stopping at the first with the day, the iteration and the solver settings that usually fix it;
- an existing MODFLOW 6 model taken as given (docs/design.md, "Extending an existing MODFLOW 6 model"): what Basin
  Ledger takes over listed at start-up, maps onto its grid, its own units and stress periods, an SFR network a study
  brought lined up with SWAT+'s channels and its mover cut, users' wells added or on its MAW wells, storage for a
  model handed over steady, several of a simulation's models coupled together, LAK lakes on SWAT+'s reservoirs and
  irrigation pumped from its wells (both swatplus-bmi 0.11.0), and SWAT+'s own irrigation from its channels and
  reservoirs booked by source, the whole-basin balance closing with it (swatplus-bmi 0.14.0);
- groundwater up into SWAT+'s soil layers where MODFLOW 6's water table rises into the profile, by a drain at the
  profile's bottom (chosen) or SWAT+ gwflow's rule, with or without a cap at the layers' room (none chosen;
  swatplus-bmi 0.7.0), and its recirculation: gross and net recharge in the balance and the summary, and each HRU's
  water over the run split by land use or HRU (`[outputs] recirculation`, `balance.recirculation`);
- the soil cover SWAT+'s soil evaporation sees, on the HRUs a study names by HRU or land use: a tree's leaves and
  residue, not its wood (`[soil_cover] rule = "leaves"`; swatplus-bmi 0.16.0);
- land use changing on dated phases (`[land_change]`; docs/design/dated-land-change.md): a base case's own land
  history, a campus built in phases, a buildout. Each change runs SWAT+'s own `lu_change` through swatplus-bmi's
  settable land use, a study's calibrated `cn2` is carried into the new land use by curve number clones in the run's
  copy, the water on the HRU is held equal before and after, and the area by land use is in the ledger every day; a
  helper makes the trajectory map and the schedule from dated land maps (`trajectories.py`);
- soil layers held above freezing under lasting snow, which SWAT+ 62.0.1 lets freeze hard (`[soil_hold]`, through
  swatplus-bmi's settable soil temperature; SWAT+ stays stock);
- SWAT2012's plant-ET curve number (ICN = 1), which SWAT+ dropped: each HRU's curve number set each day from a
  retention that rises with potential ET and falls with the water reaching the soil, taken from SWAT2012's source
  (`[plant_et_cn]`, through swatplus-bmi 0.24.0's settable daily curve number; SWAT+ stays stock);
- a water-table link (`rule = "water_table"`, built Nov 27, 2026, on swatplus-bmi 0.17.0's held soil layers): SWAT+'s
  layers below MODFLOW 6's water table held, filled from a drain at the profile's bottom (MODFLOW 6's top, checked per
  cell or per HRU), rain on a full profile spilling as saturation excess, and drain water the held layers can't take
  returned as recharge, or with `cap = "room"` the drain cut each day to the held layers' room; optionally each HRU's
  piece of a cell with its own land surface, its own table (a `land_surface` file per map row); or, with
  `modflow6_top = "land_surface"`, the same held layers on a model whose top stays at the land surface, the `drain`
  rule's layout and drain, with the soil band's storage in both models reported each day (`gw_soil:overlap`);
- a soil drain per HRU piece (`drains = "piece"`, opt-in, on `rule = "drain"` or the water-table link at the land
  surface): each HRU's piece of a cell its own drain at its own land surface less its profile, the soil package
  rewritten in the run's copy, each drain's water to its own piece, and each piece's water reported
  (`outputs/gw_soil_pieces.csv`);
- a groundwater budget by area every day, from MODFLOW 6's flows in memory (no budget file): areas named as cells or
  as SWAT+ channels and reservoirs (the columns under their HRUs, by majority), and the increments between gages; for
  each area its recharge, storage (specific yield and specific storage), rivers, drains, soil drains, lakes, wells and
  users' wells, and the flow across its sides from FLOW-JA-FACE, from each neighbouring area, each area closing every
  day (`[budget] areas`, `basinledger increments`);
- riparian groundwater ET at stream cells (`[riparian_et]`, opt-in): an EVT package of Basin Ledger's own on the
  stream cells, its surface the stream bed's top, its daily rate the riparian strip's share of the unmet demand
  SWAT+'s HRUs left (max(0, PET - ET)), beside the groundwater-to-soil link without counting a plant's demand twice;
- closed depressions (`[kettles]`, opt-in; swatplus-bmi 0.21.0): a share of each kettle channel's outflow taken out of
  SWAT+'s routing each day and set as recharge on the MODFLOW 6 cells under the depression, the share set per class
  (0 behaves as filled, 1 as closed) and open to calibration, and a depression whose water table reaches its floor
  taking nothing that day;
- swatplus-bmi's fix for SWAT+'s daily Muskingum routing passed through (`[swatplus] routing_fix =
  "muskingum_daily"`; swatplus-bmi 0.18.0), off unless set;
- conservation across every link: recharge kept on each aquifer's own area, water from outside the models booked as
  its own account, a channel's loss limited to what it carries, and the coupling's settings checked at start-up;
- a start consistent with the coupling (`Basin.spin_up`), and warnings for a start whose soils can drift;
- the whole-basin balance, the capture of pumping (from storage, the streams and the boundary), and depletion against
  Glover and Balmer (1954);
- scenarios from a shared warm-up, and restarts from a saved day that match unbroken runs bit for bit;
- scenarios of water users on the existing system. Users are added, scaled or removed, and a
  system's sources changed, and a user grows in dated phases. The runner reports each scenario's and all
  together's effect on flow, low flows (7Q10) and the flow duration curve, heads, capture and water, and whether
  the effects add up. It runs the cases in parallel processes and is restartable (`basinledger scenarios`);
- operating rules for systems and reservoirs: pumped storage, releases and staged drought restrictions,
  with transfers from an intake to a point source, now into a reservoir too; a permit's flow-by on an intake, a
  system switching to its reservoir down to a floor, and a release sized to the intake's shortfall, the same day;
- weather written into SWAT+'s gage records from a run's first day (swatplus-bmi 0.7.0): a
  series per gage from a CSV, gridded data mapped to gages, and a scenario's change (wetter, drier, warmer; monthly
  factors and shifts);
- stream temperature as a reach heat balance, with groundwater inflow and users' returns at their own temperatures
  (returned water with none stated at the ground's temperature [A]; a user, site or utility can state its own, and
  each run lists the reach-days where the default is most of a reach's water), computed during the run each day from
  the models' values in memory (swatplus-bmi 0.20.0), so rules can read it; a value that isn't a number stops the run;
- groundwater transport (MODFLOW 6 GWT): each species' mass in the ledger every day, and a user's intake
  concentration from the aquifer at its well; nitrate and soluble phosphorus carried with the water through every
  link between SWAT+ and MODFLOW 6 (SWAT+'s leached mass into the aquifer HRU by HRU, the aquifer's concentration
  back to the channels with gains, drains and the soil link, the channel's own with its losses), first-order decay
  (denitrification) and linear sorption (phosphorus) in the ledger, a steady-state start
  (`Basin.transport_steady_state`), and dispersion with or without XT3D's cross terms, or none
  (`add_transport(..., xt3d=False)`); evapotranspiration from groundwater (EVT) leaves the solute behind unless a
  species sets `et_takes_mass = true`; land sources for nitrate and P (septic, say) into each HRU's recharge
  (`[transport.<species>] sources`);
- salt (`[salt.<species>]`): conservative species (chloride, weathering's ions) through every water path of a
  coupled run, each day, each one's mass closed: a store per HRU (deposition, road salt by rate or by an annual
  amount per calendar year over its snow and ice days, land sources such as septic and potash by HRU, land use or
  year, groundwater up into the soil; out with runoff, lateral flow and percolation), the recharge's mass placed on
  the cells as its water is, GWT in the aquifer with weathering by zone, and a mass balance for every channel and
  reservoir upstream first; input groups scaled by multipliers a calibration can fit; specific conductance as a
  linear combination of the species, for scoring;
- mass through the human-system routes: returns to the ground (septic water, leaks) and wells over several cells
  carry their concentrations; a water system's sources mixed by what each delivered and each class's returns at a
  stated septic or plant effluent concentration (a DMR's months); the plants' and users' loads on SWAT+'s point
  sources for nitrate and soluble P; septic counted once beside salt's land sources; all of it in a replay;
- reported irrigation on SWAT+'s fields (`land:` routes; swatplus-bmi 0.15.0): an irrigator's water put
  on its HRUs by weight the day after it is withdrawn, with its mass (nitrate and soluble P into the top layer,
  chloride into salt's land);
- replay (`[replay] record`, `--replay`): a coupled run's flow side recorded once, compactly, and the salt run again
  from it as often as a calibration needs, with MODFLOW 6's flow model left unsolved and no SWAT+: bit for bit from a
  float64 record, to float32's rounding from the default; anything that would change the flow refused;
- MODFLOW 6 alone on a record (`[modflow6_record] record`, `basinledger mf6-alone`): what a coupled run fed MODFLOW 6
  each day recorded at convergence, and MODFLOW 6 run again from it without the surface model or the users, after an
  edit to its workspace (a parameter or a structure under test): the coupled run bit for bit from a float64 record
  where no within-day callback moves a boundary, within the solver's closure where one does; the surface model's
  answer to a changed aquifer held as recorded, and said so; weekly steps from 7-day means as a labelled surrogate
  that keeps every input's volume (docs/design/modflow6-record.md);
- NextGen as the surface model: a finished NGIAB run replayed daily, with users on its own hourly forcing;
- MODFLOW 6 recharge from NextGen (CFE's percolation), used as interim recharge in the Plaster Creek example;
- the ledger and the command line, with `check`: every problem an example's start-up finds, without running a day
  (with a run's start-up hooks);
- a run as one file, for someone else to open, run and change (`basinledger export`, `open`, `verify`): every model's
  files in their own format, the maps, weather and water users, written only once the copy gives the original's first
  days to the bit; and a run moved to other weather, every model at once (`basinledger weather`;
  [docs/design/shared-runs.md](docs/design/shared-runs.md));
- a run's composition read from its config, with no model started: which model does which job and every link between
  them (`basinledger links`), what each model's own files offer to link and what is still open (`basinledger offers`),
  the names that don't line up with those files, and links given by a rule from a table
  ([docs/components-and-links.md](docs/components-and-links.md));
- independent checks before calibration, for any U.S. basin: SWAT+'s annual ET against USGS SSEBop, and a
  boundary's outside heads against USGS's national water table (Zell and Sanford 2020), downloads cached and fetched
  only when asked (`independent.py`, `pip install basinledger[checks]`);
- scenarios across a calibration's ensemble, as paired differences: each realization's own warm-up and cases, and
  each change's spread across the ensemble beside the spread of the flow itself (`ensemble.py`);
- calibration records per model. An example is a screening run unless every model it runs is calibrated;
- water put on a SWMM site's subcatchments (`[[sites.watering]]`): a file's dated volumes (lawn watering, reclaimed
  water, leaks, indoor water that reaches no sewer) on named subcatchments as SWMM's rain is, each on a gage of its own
  carrying its gage's rain plus its water, booked apart from the forcing's rain so the rain checks still compare the
  rain alone; or, for a group with no file, a water system's `land_to` onto it (`land:<site>:<group>`; a
  component's land return, or a class of customers' `land` share), put on the day after delivery through
  epaswmm-bmi 0.5's added water (Linux and macOS);
- a SWMM site's own aquifers beside MODFLOW 6 (`[[sites]] aquifer_leakance`, epaswmm-bmi 0.4, Linux and macOS):
  MODFLOW 6's water table under each subcatchment's aquifer, their exchange cell by cell (each cell's head against
  SWMM's water table, placed by `aquifer_beds` and `aquifer_ground`) as the site's recharge, one leakance for the
  site or one for each subcatchment's zone (`aquifer_leakance = {default = ..., map = "<a CSV>"}`) or the .inp's own rule, one way (`aquifer_deep = "inp"`), and an outfall
  onto MODFLOW 6's recharge;
- a SWMM site's springs (`[[sites]] springs`): cells of a MODFLOW 6 drain package mapped to the site's own nodes,
  each day's flow out of each cell entering its node the next day, the only drain cells allowed under a site's own
  aquifers;
- a nested SWMM site (`[[sites]]`, `basinledger[swmm]`): each outfall's water on a route into its channel the same day
  (its loads booked beside it), flooded water on a route, infiltration and pond seepage into MODFLOW 6's recharge on
  the cells under them, and SWMM's own balance booked term by term, its error as its own account. Every outfall must
  have a route, and the site's area in the map is held to SWMM's. Ponds that seep to MODFLOW 6 need a fixed routing
  step, so each pond's seepage is what left it (with a variable step SWMM's own sum per pond is short). Its outfalls'
  loads go into SWAT+'s point sources (`species`), its recharge carries a stated concentration into MODFLOW 6's
  transport (`recharge_concentration`) and its outfalls' water a stated temperature (`temperature`). The site's land is handed from SWAT+ to SWMM in the
  run's copy (`footprint`): the HRUs under it keep their area and calibration, and their routing units pass on only
  the part outside the site, so no land is counted twice. The site's rain is the run's one forcing (`rain`): an
  hourly `[forcing]` place, or SWAT+'s rain on its land, written into the run's copy of its .inp and held each day to
  SWMM's precipitation and to SWAT+'s. Water goes into its nodes on a route (`swmm:<site>:<node>`: a user's return,
  a utility's outfall), booked as SWMM took it with what its ramp left on the way at midnight; users draw from the
  storage units it lists (`withdrawals`, each down to a minimum depth; epaswmm-bmi 0.3.0), and rules read its
  outfalls, flooding and storage depths. Several sites run in one basin, each in a worker process of its own, and
  a site's nitrate and soluble phosphorus go into SWAT+'s point sources without transport too (`loads`), and, with
  swatplus-bmi 0.22.0, the rest of the point source's record: sediment and its size classes, organic N and P,
  ammonium, nitrite, chlorophyll a, CBOD and dissolved oxygen, one SWMM pollutant as several (TSS as sediment and its
  size classes), and the sediment's channel closing its budget as SWAT+ reports it (in, the bank's erosion, deposition,
  out, seepage, storage) every day. A site's land can be handed over on a date (`from`): SWAT+'s until then,
  the study's own scenario table taking it out of the HRUs that morning, held to the footprint on the day, the water
  SWAT+ held on it booked, and SWMM run from then (swatplus-bmi 0.22.0; docs/design.md, A dated handover of a site's
  land). CSDMS's
  BMI conformance tests (bmi-tester) run on the Python components Basin Ledger couples: the synthetic user,
  `CoolingWaterBmi` and `SwmmBmi`;
- the grid slot (`[grid]`, `basinledger[grid]`; docs/power-and-grid.md, round P3; released in 0.33.0): a PyPSA network
  through pypsa-bmi, dispatched a day at a time between the users who use its electricity (a campus at a bus) and the
  plants that make it (a plant user at a generator: waterledger-models' `GasPlantBmi` or `ThermalPlantBmi`). The
  network's energy balance, each plant's fuel and heat and each user's electricity close every day and tie to the
  water each plant takes, evaporates and returns; fuel, CO2 and the other species of `[grid] emission_rates` or a plant's
  own (NOx, SO2, ...) by carrier and by generator; in a sector network in PyPSA-USA's layout, gas plants (and a
  campus's own) as links from the state's gas bus, each gas bus booked and closed every day; a campus's externality
  as a set of scenarios, its own units against what the rest of the grid and its gas did because it was there
  (`[grid] onsite` keeps its plant off in the baseline, and `serves` has it serve its campus first, the grid carrying
  the rest); scheduled plants, a campus's emergency diesels run on the
  study's test schedule and netted from their bus's load (waterledger-models' `EmergencyDieselBmi`); a well's pumping
  in its user's load at the bus (`[[wells]] pump`, the lift from MODFLOW 6's head); restarts to the byte;
- AERMOD in the run (`[aermod]`; docs/design/aermod-slot.md): aermod-bmi steps AERMOD's hours each day on the plant
  users' hourly emissions (a scheduled plant's a stack a unit) and on grid generators' (their fuel at the network's
  rates, as Monroe's coal units on a MISO network), books what it was given against what the grid booked and the deposition onto the basin
  by subbasin, checks its weather against the run's forcing, and gives the fence's highest hour to a rule
  (`air_quality`) that holds a plant the next day;
- HEC-HMS and HEC-RAS (`[hechms]`, `[hecras]`, `basinledger[hechms,hecras]`; docs/design/hec-slots.md): HEC's
  programs stepped a day at a time through hechms-bmi and hecras-bmi, on the run's one forcing (HMS's ET gages from
  a daily reference ET series, `[hechms] et`), HMS's outlets and
  users' returns sent to RAS's flow boundaries and RAS's outlets onto routes, users' withdrawals from its laterals
  held to a share of the river's flow (or a passby) and their heat leaving at the cell's temperature, an HMS outlet's
  own hydrograph inside the day handed to RAS where asked (`[hechms] subdaily`), every link booked and closed; water
  temperature through HEC-RAS 1D (`[hecras.temperature]`, hecras-bmi 0.10 or later): the energy budget's weather
  written from the run's forcing, each route's water at its stated temperature (a sewer plant, dewatering, a cooling
  return), the cells' temperatures daily and sub-daily, the heat at RAS's door paired and closed every day, and RAS's
  own heat split each day into its change in storage, its exchange with the air and the heat its engine's water
  error carries, from the engine's own steps, the residual held to a bound (hecras-bmi 0.6); saved and restarted
  to the byte (hecras-bmi 0.10, hechms-bmi 0.3), and continued on a plan or control ending later;
- HSPF in the surface model's place (`[hspf]`, `basinledger[hspf]`; docs/design/hspf-slot.md): a study's UCI run
  through hspf-bmi a day at a time, its files HSPF's unbroken run's to the byte; each segment's column, each reach and
  the links between them booked and closed every day within HSPF's 4-byte rounding, the outlets and
  the inflow to inactive groundwater onto routes. MODFLOW 6 beside it: HSPF's percolation onto MODFLOW 6's cells the
  same day (`[hspf] recharge = "modflow6"`), the stream exchange and water users on its reaches through `hspf:` routes,
  and river stage from a reach's depth; saved and restarted to the byte. Its weather is the UCI's own or the run's
  `[forcing]`, written into a WDM file and held each day to what every segment and reach read (`met`). MODFLOW 6's heads don't feed back into HSPF's
  land;
- MODFLOW 6 beside HEC-HMS and HEC-RAS (docs/design/mf6-beside-hec.md): HEC-HMS's aquifer recharge onto MODFLOW 6's
  cells the same day (`[hechms] recharge = "modflow6"`), its groundwater layer 2 a pass-through whose baseflow is held
  to a tolerance (hechms-bmi 0.4); the stream exchange through HEC's routes (`[exchange] links`): a gain into an HMS
  source or RAS lateral and a loss from an HMS diversion or RAS withdrawal lateral the next day, the loss held with
  `limit` to the water there, what HEC can't give or take owed and carried, and RIV stage from HEC-RAS's water surface
  per section; wells and well users beside the HEC slots; saved and restarted to the byte;
- any of these models alone or with the others, the surface model optional (`[run] start` and `days` give the
  run's clock without one; `[run] utc_offset` states its days against UTC, and NextGen's hours and SWAT+'s days made
  hourly are put on it): MODFLOW 6 with users, a SWMM site alone or over MODFLOW 6, users alone (their weather
  from a `[forcing]` place). A study can be
  built piece by piece, each stage a run that works, and a one-way link leaves the model upstream of it unchanged
  ([docs/components-and-links.md](docs/components-and-links.md));
- placing water users from a table (`basinledger place`): any user's wells, intakes, returns and footprint on
  whatever models the run has, refusals by reason or by the model missing, a footprint's impervious land as a SWMM
  site from a template, and a capture map of wells' water by stream reach (`basinledger capture`); and a block of a
  finished run for Basinworks' cutaway (`basinledger block`);
- MODFLOW 6 at its own steps (monthly, say) under daily SWAT+ (`[modflow6] steps = "own"`): recharge and pumping held
  each day and handed over at the step's end, the ledger closing every day;
- calibration parameters written into a run's copy of the models' files: SWAT+ through its own `calibration.cal`
  (swatplus-bmi 0.9.0), MODFLOW 6 as multipliers on package values everywhere, by layer or by zone; and PEST++ IES
  files with Basin Ledger's forward model as the model command, scoring daily flow and its log, heads, monthly base
  flow (the gage's by Eckhardt's filter against groundwater discharge to the streams) and SWAT+'s annual ET, with
  weights balanced so each family makes a set share of the objective; PEST++ IES's ensembles read for the pick (the
  median-parameter member run over the whole period), for a restart from an iteration, and after each iteration for
  parameters pinned at a bound and spreads that collapsed;

Examples:

- **synthetic:** SWAT+'s Osu_1hru with small MODFLOW 6 models, for the tests; `site.toml` adds a small SWMM campus;
  `groundwater.toml`, `site_alone.toml`, `site_groundwater.toml`, `site_user.toml` (a user returning into the
  campus's drainage, and a rule reading the campus), `campuses.toml` (two campuses on one channel) and `users_alone.toml` run without a surface model;
  `campus_handover.toml` hands a campus's land from SWAT+ to SWMM mid-run and passes its sediment;
  `wellfield.toml` puts a town on three wells by fixed shares, one running dry, on a vertex grid;
- **[HEC](examples/hec/):** HEC-HMS and HEC-RAS on HEC's own example projects, alone, together and over MODFLOW 6;
- **[HSPF](examples/hspf/):** RESPEC's standard test model TEST10;
- **[Plaster Creek](examples/plaster-creek/), Michigan:** the worked example below;
- **[Michigan cold-stream screen](examples/michigan-cold-streams/):** a script that scores Michigan's gaged basins for
  a cold-stream study from public data. A worked example on the Dowagiac River, a groundwater-fed trout stream in
  southwest Michigan, is planned.

Still to come ([docs/design.md](docs/design.md)):

- SWAT+ built on the NextGen hydrofabric, for water quality on the same catchments;
- power and the grid, after the grid slot: derating plants from reach flow and temperature (P4), plants outside
  the basin booked to `offsite:`, water-aware dispatch ([docs/power-and-grid.md](docs/power-and-grid.md));
- AORC forcing;
- USGS groundwater levels as observations;
- a placed footprint's land converted on its online date (a `[[sites]]` entry can hand its land over on a date now;
  `basinledger place` still puts it in place from the run's first day);
- for nested SWMM sites: sites under a NextGen replay, a site's outfall into another site's node, the outfalls' runoff temperature modelled rather than stated (designed: docs/design.md, A nested site's mass and heat), and pond seepage at SWMM's own pond concentration.

## How it works

```mermaid
flowchart LR
  U["water users (BMI)<br/>hourly: withdrawal, consumption,<br/>return, loads, power"] -- "day's volumes" --> D
  D["driver<br/>one day at a time"] -- "update()" --> S["SWAT+<br/>(swatplus-bmi)"]
  S -- "aquifer recharge, m/s" --> D
  D -- "recharge by cell, well rates<br/>(set between prepare and solve)" --> M["MODFLOW 6<br/>(libmf6, modflowapi)"]
  M -- "simulated flows, heads" --> D
  D --> L[("ledger<br/>sent = received,<br/>every day")]
```

A NextGen run takes SWAT+'s place as a replay. It gives calibrated flows on NextGen geography, but without feedback
(see [docs/design.md](docs/design.md#surface-models-swat-or-nextgen)).

Places are examples, not code. Each example (`examples/<place>/`) is one config file that wires real models for one
basin and its users, plus a script that fetches its public data and a short write-up. The engine knows nothing about
any place or any kind of water user.

## Worked example: Plaster Creek

![Plaster Creek at the gage, with and without a campus well](https://raw.githubusercontent.com/northlinehydrology/basinledger/main/docs/figures/plaster-demo-hydrograph.png)

An assumed 300 MW campus on its own well cuts Plaster Creek's 7-day low flow at USGS 04119055 by 43 L/s (27%) in the
driest year of the run. MODFLOW 6 takes 63% of the pumping from the streams in the last year. Glover's method, with
nextgen-michigan's screening settings, gives 89%. On utility water from Lake Michigan the creek sees nothing.

- **Calibrated:** streamflow at the gage (NextGen, KGE 0.87 in calibration and 0.81 in validation, from
  [nextgen-michigan](https://github.com/northlinehydrology/nextgen-michigan)).
- **Not calibrated:** the MODFLOW 6 model (heads RMSE 7.9 m over 55 wells; base flow too steady at low flow), the
  campus, which is an assumption, and water quality, which isn't run yet.

```bash
uv sync --group gis --group examples
uv run python examples/plaster-creek/fetch.py                     # checks for the NextGen run; says how to build it
uv run --group gis python examples/plaster-creek/groundwater/fetch.py
uv run --group gis python -W ignore examples/plaster-creek/groundwater/prepare.py
uv run --group gis --group examples python -W ignore examples/plaster-creek/demo.py
```

The NextGen run comes from nextgen-michigan (Docker, a few hours). Results are in
[docs/plaster-creek-demo.md](docs/plaster-creek-demo.md).

Open problems:

- fitting the groundwater model to heads and base flow, starting with streambed conductance, which moves the answer
  most;
- a longer forcing record that includes the 2012 drought;
- stream temperature from the change in groundwater inflow (the heat balance is built, not yet run here);
- water quality through SWAT+ on the same catchments, against the Plaster Creek TMDL;
- existing high-capacity wells, and more kinds of water users.

## Install

Needs Python 3.11 or later. Mac, Linux and Windows are tested on every pull request.

```bash
pip install "basinledger[users,nextgen]"      # or: uv add "basinledger[users,nextgen]"
```

On Windows x86-64, Linux x86-64 (glibc 2.34 or later: Ubuntu 22.04, RHEL 9 and newer) and macOS 15 or later on Apple
silicon, that's all (0.10.0). Both models come with it, nothing to compile or fetch:

- **SWAT+**, built with the exchange mode, inside swatplus-bmi's wheel (swatplus-bmi 0.20.0 or later);
- **MODFLOW 6's shared library** (`libmf6`), USGS's release unchanged (6.8.2), inside Basin Ledger's own wheel
  (`basinledger/_lib/`, with a note on its source and license).

The extras:

- **`users`:** the water-user models from `waterledger-models` (`CoolingWaterBmi`);
- **`nextgen`:** netCDF4, for reading NextGen runs;
- **`gis`:** shapely, for building SFR's reaches from channel lines (`coupling/sfr.py`);
- **`swmm`:** epaswmm-bmi (0.7 or later), for nested SWMM sites (`[[sites]]`);
- **`grid`:** pypsa-bmi (0.3 or later), for the grid slot (`[grid]`): a PyPSA network dispatched a day at a time.
- **`aermod`:** aermod-bmi (0.3 or later), for AERMOD in the run (`[aermod]`), with its AERMOD and AERMET builds
  (`aermod-bmi build --aermet`, gfortran).
- **`hechms`, `hecras`:** hechms-bmi (0.6 or later) and hecras-bmi (0.13.3 or later), for the HEC slots, with HEC's
  own programs (HEC-HMS; HEC-RAS's Linux engine, and its water quality engine on Windows or in a Parallels VM).
- **`hspf`:** hspf-bmi (0.6 or later), for HSPF in the run (`[hspf]`), with its HSPF build (`hspf-bmi build`,
  gfortran).

Elsewhere (macOS 14 or older, an Intel Mac, Linux on ARM or with an older glibc), pip installs the packages without
the models, and they come separately, once:

- **SWAT+:** `swatplus-bmi build` fetches SWAT+ 62.0.1, patches it and builds it, in a few minutes. It needs gfortran
  (on macOS, Homebrew's `gcc`; on Windows, MSYS2's, as swatplus-bmi's README says).
- **libmf6:** USGS's release through flopy's `get-modflow`, installed with Basin Ledger. Basin Ledger looks for it in
  its own wheel, then where `:flopy` puts it, or at `$LIBMF6` first:

  ```bash
  get-modflow :flopy --repo modflow6 --subset mf6,libmf6.dylib     # libmf6.so on Linux; mf6.exe,libmf6.dll on Windows
  ```

On Windows, write paths in a config with forward slashes or as TOML literal strings (`project = 'D:\models\clam'`): in
double quotes a backslash starts an escape. A Windows PC on ARM runs the x86-64 builds of SWAT+ and libmf6 under
emulation, so its Python must be x86-64 too (`uv python install cpython-3.12-windows-x86_64-none`), and then the
x86-64 wheels come with it.

From a source checkout, for development and the tests, with [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/northlinehydrology/basinledger && cd basinledger
uv sync
uv run python examples/synthetic/fetch.py --get     # builds SWAT+ (swatplus-bmi build) and fetches libmf6 (get-modflow)
uv run pytest                                       # half an hour to an hour; -m "not slow" about 10 minutes
uv run --group examples marimo edit examples/synthetic/notebook.py
```

Continuous testing:

- **On every pull request, and every push to main:** CI runs the whole suite on Ubuntu, macOS and Windows
  (`.github/workflows/test.yml`). The reference runs compare to the byte only on the builds they were recorded with, so
  in CI they skip, but each reference's recorded package versions are held to uv.lock's there
  (`test_references_on_the_locked_packages`). Each system also makes 11 shared runs and opens the other systems'
  (`shared.yml`).
- **Before a release:** every reference compared on the machine it was recorded on, where a skip fails:
  `BASINLEDGER_REFERENCES=strict SWATPLUS_EXCHANGE=<the SWAT+ build> uv run pytest tests/test_golden.py`
  (tests/golden.py says which build).
- **Every night** (`nightly.yml`): every one of those checks again on uv.lock's packages; the suite on Ubuntu, macOS and
  Windows against the newest releases of swatplus-bmi, waterledger-models, flopy and MODFLOW 6; and a canary on the
  unreleased main of swatplus-bmi, epaswmm-bmi, pypsa-bmi and waterledger-models, which doesn't fail the run.

## Use

```bash
uv run python -m basinledger run examples/synthetic/surface.toml              # writes ledger.csv, series.csv, summary.json
uv run python -m basinledger run examples/synthetic/surface.toml --baseline   # the same without its water users
uv run python -m basinledger run examples/synthetic/two_way.toml --save-at 365 --save runs/warm
uv run python -m basinledger run examples/synthetic/two_way.toml --restart runs/warm --run scenario
uv run python -m basinledger status examples/synthetic/surface.toml           # calibrated, or a screening run
uv run python -m basinledger check examples/synthetic/sfr.toml                # every problem the start-up finds
uv run python -m basinledger links examples/synthetic/site.toml               # which model does which job, and every link
uv run python -m basinledger offers examples/synthetic/site.toml              # what each model offers to link
uv run python -m basinledger forward basin.toml parameters.csv observations.csv simulated.csv --run-folder runs
uv run python -m basinledger diagnose master basin parameters.csv   # PEST++ IES's ensembles: pinned, collapsed
uv run python -m basinledger compare runs/old runs/new               # two runs' outputs, bit for bit
uv run python -m basinledger check-cpp basin.toml --swatplus libswatplusbmi.so   # SWAT+ from its C++ wrapper: the same run?
uv run python -m basinledger run examples/synthetic/salt.toml --replay runs/flow-record   # the salt alone, from a record
uv run python -m basinledger mf6-alone runs/mf6-record --edit study.py:k --check   # MODFLOW 6 alone, from a record
uv run python -m basinledger increments TxtInOut lower=cha1029 upper=cha0295 --out areas.csv  # areas between gages
uv run python -m basinledger block block.toml      # a block of a finished run for Basinworks' cutaway (block.py)
```

**Sharing a run** ([docs/design/shared-runs.md](docs/design/shared-runs.md)):

```bash
uv run python -m basinledger export basin.toml               # one file: models, maps, weather, users; its copy proved
uv run python -m basinledger open basin.bl                   # unpacked into a folder and checked; runs nothing
uv run python -m basinledger verify basin                    # its first days here, against the ones it came with
uv run python -m basinledger weather basin/run.toml          # every place the run's weather comes in
uv run python -m basinledger weather basin/run.toml --use era5 --out basin/run_era5.toml   # all of it changed at once
```

The models stay in their own formats inside, and the programs (HEC-HMS, SWAT+ and the rest) aren't included.

With `[budget] areas = "areas.csv"` in the config, the ledger gets each area's groundwater budget every day,
`budget:<area>:<term>` in m3 (docs/design.md, Groundwater budgets by area).

A run with `[replay] record = "runs/flow-record"` in its config records its flow side; `--replay` (on `run` and
`forward`) then runs only the salt from it, with the salt's settings and parameters changed and nothing else
(docs/design.md, Replay).

A run with `[modflow6_record] record = "runs/mf6-record"` records what it feeds MODFLOW 6 each day; `mf6-alone` (or
`mf6_record.run_alone`) then runs MODFLOW 6 alone from it, after `--edit`'s function has changed the workspace,
returning heads, budgets and observations. The surface model's answer to a changed aquifer (a stream's stage, the
soil's uptake, supply-capped pumping) stays as recorded; `--weekly` is a surrogate on 7-day means
(docs/design/modflow6-record.md).

`forward` is the forward model PEST++ runs. `calibration.write_pest_files(basin.toml, parameters.csv,
observations.csv, folder)` writes the control file, the template and the instructions that call it. How to calibrate
coupled SWAT+ and MODFLOW 6 in stages (SWAT+ alone, then MODFLOW 6 under SWAT+'s recharge, then both jointly), why,
and the checks before and after: [docs/calibration-guide.md](docs/calibration-guide.md).

Or from Python:

```python
from basinledger.driver import Basin

b = Basin.from_config("examples/synthetic/basin.toml", run="pumping")
b.run()                       # every day of the SWAT+ project; the ledger checks each day
print(b.ledger.totals())      # m3 (and kg, MWh) per account for the whole run
b.finalize()
```

An example's config (abridged; the full schema is in `src/basinledger/config.py`):

```toml
[swatplus]
project = "{swatplus_refdata}/Osu_1hru"
# routing_fix = "muskingum_daily"  # optional: swatplus-bmi's fix for SWAT+'s daily Muskingum (rte_cha 1); off unset

[modflow6]
builder = "model:build"        # model.py writes the MODFLOW 6 simulation for the run's days

[recharge]
map = "all:aqu001"             # SWAT+ aquifers to MODFLOW 6 cells by area, or a CSV map

# [recharge.delay]             # optional: a linear store per cell between the soil and the water table,
# tau_days = 30                #   released at store / tau (or tau by zone or by cell; docs/design.md)

[[wells]]
name = "pw1"
cell = [0, 20, 28]             # layer, row, col; on a vertex grid (DISV), layer, icell2d

[[utilities]]
name = "city"
sources = [{route = "well:pw1", share = 1.0}]
losses = 0.10
outfall = "swat:point_source:wwtp"

[[users]]
name = "plant"
component = "basinledger.testing:SyntheticUser"   # or waterledger_models.datacenter.bmi:CoolingWaterBmi
withdrawal = "utility:city"
return = "utility:city"

[[rules]]
name = "plant well limit"
kind = "drawdown_limit"
user = "plant"
cell = [0, 20, 28]
head_min = 88.3
limit = 0.002

[[rules]]                      # needs [outputs] temperature = true: the reach heat balance during the run
name = "plant dry when warm"
kind = "temperature_dry_mode"  # or temperature_curtailment, with limit (m3 s-1)
user = "plant"
channel = "cha01"
above = 24.0                   # C, yesterday's outflow temperature

[weather]                      # optional: series written into SWAT+'s gage records, a CSV per variable
precipitation = "weather/pcp.csv"
change = {temperature = 2.0}   # a scenario's change, on the series or the project's own records

[groundwater_to_soil]          # optional: MODFLOW 6's water up into SWAT+'s soil layers (needs [recharge] source =
rule = "drain"                 #   "hru" and [exchange]); rule ("drain", "gwflow" or "water_table") and cap ("none"
cap = "none"                   #   or "room"; with water_table, "room" cuts the drain to the held layers' room) have
                               #   no default
package = "soil"               # a DRN package with one entry on each mapped cell
# held_lateral = "none"        # water_table only: "none" or "swatplus" (lateral flow from held layers); how far
# top_tolerance = 1.0          #   (m) MODFLOW 6's top may sit from the profile's bottom; each cell's land surface
# land_surface = "land.csv"    #   (land_m, and the cell as a map table gives it), else hru.con's elev per HRU;
                               #   or per map row (object and cell as [recharge] map has them, in its order),
# cell_land_surface = "cells.csv"  #   with each cell's whole land surface for the top check (partly covered cells)
# modflow6_top = "profile_bottom"  # water_table only: or "land_surface" (the drain rule's layout, no top check,
                               #   none of the three above)
# drains = "cell"              # or "piece": a drain per HRU piece at its own profile bottom (drain, or water_table
                               #   at the land surface), with land_surface per map row; the package keeps one entry
                               #   per cell, Basin Ledger writes the pieces' into the run's copy

[budget]                       # optional: each area's groundwater budget every day, in the ledger
areas = "areas.csv"            #   area, channel (SWAT+'s channels and reservoirs) or area, layer, row, col (cells;
                               #   area, row, col a column); or a list of files

[riparian_et]                  # optional: groundwater ET at stream cells (EVT, Basin Ledger's own package)
cells = "riparian.csv"         #   layer, row, col (or layer, icell2d), surface_m (the stream bed's top), length_m
width_m = 30.0                 #   the strip a side: its share 2 x width_m x length_m / cell area, held to HRU ground
extinction_depth = 3.0         #   m below the bed; the rate each day the share x max(0, PET - ET) of SWAT+'s HRUs
# leaf_on = [0, 0, 0, 0.5, 1, 1, 1, 1, 1, 1, 0.5, 0]   # optional: twelve monthly factors, 0 to 1, on that rate

[kettles]                      # optional: closed depressions whose inflow recharges MODFLOW 6 under them
depressions = "kettles.csv"    #   channel (the SWAT+ channel the depression's catchment ends in), class, floor_m
map = "kettle_cells.csv"       #   the footprints: object (the channel), the cell as a [recharge] map, area_m2
share = { outwash = 1.0, till = 0.5 }  # the share of each class's outflow taken into the ground, 0 to 1

[soil_cover]                   # optional: the soil cover SWAT+'s soil evaporation sees on the HRUs named
rule = "leaves"                #   "leaves" (leaves + residue) or "swat" (SWAT+'s own, set back: a check)
land_uses = ["frst_lum"]       #   and/or hrus = ["hru0001"]

[land_change]                  # optional: HRUs' land use changed on dates, through SWAT+'s own lu_change
schedule = "land/changes.csv"  #   hru,date,land_use (or a list: the base case's, then a scenario's); set on the
groups = "land/groups.csv"     #   date's morning. groups (optional): land_use,group, the area by group too.
                               #   Calibrated cn2 carried by curve number clones (land_change.json lists them).
                               #   A row's land_use may be site:<name>: the land handed to that [[sites]] on its from

[soil_hold]                    # optional: soil layers held above freezing under snow, each day before SWAT+'s
temperature_c = 0.1            #   a layer at or below this [A], in an HRU with more snow water than snow_m [A],
snow_m = 0.010                 #   is set to it; temperatures read only on days with such snow. Defaults as shown

[plant_et_cn]                  # optional: SWAT2012's plant-ET curve number (ICN = 1), set each day for every HRU
cncoef = 1.0                   #   [A] SWAT2012's default; initial = 0.9 (S's start, a share of S_max); cap, S held
                               #   to cap x S_max (ICN = 2's bound), none by default
```

A scenario changes the weather from a shared warm-up:

```python
from basinledger import config as C
from basinledger.scenarios import run_case, warm_up

cfg = C.load("examples/synthetic/basin.toml")
state = warm_up(cfg, 365)
dry = run_case(cfg, state, "dry", change=lambda c: setattr(c, "weather", {"change": {"precipitation": 0.8}}))
dry.finalize()
```

Scenarios of water users are a TOML file beside the example: each scenario's users and changes, run alone and
together, and compared with the baseline in tables for a paper (`examples/synthetic/scenarios/data_centers.toml`;
docs/design.md, "Scenarios of water users"):

```bash
basinledger scenarios examples/synthetic/scenarios/data_centers.toml --workers 2
```

Water users can be placed from a table (CSV or GeoJSON: a point or a polygon in any CRS, the user's component, its
online date or phases, supply and return, footprint) into a set of scenarios, on whatever models the run has: the
placer puts wells in active cells near the site, snaps an intake or outfall to the nearest stream cell's channel,
works out the SWAT+ HRUs' land under the footprint, and refuses what can't be placed, with the reason. A footprint's
impervious land can go to a nested SWMM site from a template, with or without detention. A record's phases may give
a SWAT+ `land_use` for its stated HRUs, which the scenario set writes as a `[land_change]` schedule (a scenario's
`land_change` key: schedule files added to the example's). `basinledger capture` maps,
for candidate well cells on a steady model, the share of a well's water each stream reach gives (docs/design.md,
"Placing water users"):

```bash
basinledger place users.csv --example basin.toml --crs EPSG:5070 --component my.module:UserBmi --out placed.toml
basinledger capture steady_model/ cells.csv --rate 1000 --reaches maps/rivers.csv --workers 8 --out capture.csv
```

![Drawdown in the synthetic example](https://raw.githubusercontent.com/northlinehydrology/basinledger/main/docs/figures/synthetic-drawdown.png)

*The synthetic example: SWAT+'s Osu_1hru recharge drives a small MODFLOW 6 aquifer, and a synthetic user pumps one
well. Drawdown is the difference from the same run without the user.*

## Water users

Any BMI component that reports its withdrawal, consumption and return can be a water user. Its gain, storage,
constituent loads, return temperature and electricity are optional. A component that uses its own variable names is
mapped role by role in the config. The engine checks each user's balance every step:
withdrawal + gain = consumption + return + change in storage. It then integrates the hourly rates into the daily
volumes the hydrologic models take. A user drawing from a SWAT+ intake that falls short uses only the share it got,
and returns that share the next day. See [docs/design.md](docs/design.md#water-users).

## What the tests check

| What | How |
|---|---|
| Hourly to daily | daily volumes equal hourly rates integrated by hand; masses summed, temperature flow-weighted |
| A user's balance | closes every hour; a component that loses water is refused |
| Any component plugs in | a renamed component with other units, and `CoolingWaterBmi`, mapped by role |
| Area maps | volume kept exactly; over-covered cells and mismatched areas refused |
| Vertex grids | maps, wells, heads and rules by `layer, icell2d`; a cell in the other grid's form, outside the grid or inactive refused; a refined grid's budget closes every day and matches the ledger, with transport's mass closing; a uniform DISV grid gives the structured grid's run |
| MODFLOW 6 control | values set between prepare and solve are the ones MODFLOW 6 uses; daily steps enforced; a solve that returns non-finite heads stops the run at once |
| Recharge | sent = received every day, against MODFLOW 6's budget file and SWAT+'s own printed recharge |
| Recharge by HRU | pixels split exactly among cells; each HRU's percolation × its SWAT+ area reaches its own cells and no other, every day; the total equals SWAT+'s own aquifer recharge every day |
| Recharge delay | the store closes every day and never releases less than nothing; a steady inflow fills it to inflow × tau; an annual cycle kept and lagged as 1 / sqrt(1 + (ωτ)²) and atan(ωτ) / ω (89% and 27.7 d at 30 d); on the models, sent = released + the store's change every day and MODFLOW 6 takes the release, each zone's cells their own store's; tau = 0 is the run without it; a restart bit for bit; MODFLOW 6 at its own steps; a calibration multiplier |
| Wells | pumped = requested = the user's withdrawal, every day |
| Wellfields | a user's day split among its wells by share; each well's pairs and the wellfield's (their sum) close every day, one well running dry; MODFLOW 6's own WEL flows; each well counted once in the budget; DIS, DISV, own steps, restarts to the byte |
| MODFLOW 6's budget | closes every day to 1e-7 of the gross flow, with and without pumping |
| Physics | pumping draws down most at the well, and depletes the river by less than it pumps, more over time |
| Surface routes | SWAT+ takes what was asked (or reports the shortfall); the channel's flow changes the same day by what the users put in and took out |
| Intakes | several on one channel, through the file's second point of diversion: the senior gets its demand or the day's outflow, the junior its demand of the rest; the route pairs close, nothing overdrawn, and the channel loses exactly what they took. On a reservoir, its daily balance closes with what they took. A short intake's user returns its delivered share the next day, never more than it got |
| Returns to the ground | a house pumping its well and returning 80% to a drainfield: the field gets exactly the return each day, MODFLOW 6's budget closes, and against the same house returning offsite, the capture analysis puts the difference in the returns with no residual |
| Water systems | a town drawing from an intake up to its capacity, then a well: customers by month, septic and leaks to the ground, a data center on it, and a second system reusing its plant's effluent; each day scaled by the share its sources delivered, returns the next day, every pair closing |
| Irrigation from streams | SWAT+'s own irrigation from its channel: what the channel gave = what the HRU took = what reached the field + the loss, every day; the whole-basin balance's channels close with it |
| Utility chain | production = delivery + losses = the sum of its sources; sewer = plant outfall |
| Rules | act on exactly the days after the trigger; a curtailed user takes nothing; dry mode uses less water and more electricity |
| Two-way exchange | SWAT+'s aquifer returns nothing and stores exactly its recharge; each day's river exchange reaches SWAT+ the next day, whole; a loss SWAT+ couldn't supply is owed, carried and paid, and the link closes over the run; a debt piling up fails the run |
| SFR from channel lines | reaches in order downstream with the line's length kept, on structured and vertex grids; chained within each channel; the package the exchange takes; a streambed rising downstream, a flat one and other units refused |
| Checked before a run | a good example has no problems; several mistakes are each listed, and what depends on them isn't; a run still stops at the first; a run's start-up hooks (prepare, parameters, wrapper, heads) are checked with it |
| Lakes at a fixed stage | the lake gains and loses; MODFLOW 6's lake term is the ledger's every day and reaches SWAT+ the next day in its outlet channel's exchange; the whole basin closes; no more taken than the channel has, with RIV and with SFR; refusals at start-up; a lake that exchanges nothing leaves the plain run bit for bit; restarts bit for bit |
| Through SFR | a channel's water in at its top reach; no reach loses more than it carries; MODFLOW 6's budget closes and its SFR term is the exchange; reaches between channels, other units and storage refused; restarts bit for bit |
| Groundwater transport | each species' mass closes every day; EVT takes water and no mass (unless a species opts out), and the aquifer keeps it; uniform recharge concentration reaches every cell at steady state; a column matches Ogata and Banks (1961) within 1% of C0; a well's user takes in the aquifer's concentration a day later |
| Nitrate and phosphorus across links | with SWAT+ two-way, mass closes every day with decay and with sorption; a land source (septic) held until its HRU recharges, then entering whole with the recharge; the sorbed store's change is the ledger's sorbed release; each link's mass as sent and received, every day: recharge is SWAT+'s leached mass (and, for nitrate, its own aquifer recharge mass), placed on the cells its water goes to in the same shares; a gain's mass arrives in the channel; a loss takes the channel's own concentration and its mass reaches the aquifer; the soil link's mass is what left the cells; SWAT+'s aquifers send no nitrate or P; the steady start matches the transport model's own long run; restarts bit for bit |
| Conservation across links | recharge keeps the surface model's volume; a channel never loses more than it carries; water from outside and the release from storage booked; wrong coupling settings refused at start-up |
| The whole basin | SWAT+'s land, channel and lake budgets, the links and MODFLOW 6's close together over a run |
| The grid slot | the network's energy balance closes every day; the users' electricity is the grid's added load; a plant's dispatch is what it made plus what it couldn't; its fuel closes on its heat, its latent heat on the water it evaporated and its sensible heat on its return's; a campus's load is served or shed MWh for MWh; derating reaches the grid a day late; fuel by generator sums to the carriers'; restarts to the byte with storage and unit commitment |
| Capture | a well's pumping equals the extra release from storage, the water the streams lose and the extra boundary inflow, every day |
| Depletion | MODFLOW 6 through the coupling within 2% of Glover and Balmer (1954) for a well beside a straight river |
| Water temperature through HEC-RAS | the study's baseline through daily windows matches hecras-bmi's unbroken run within the daily windows' floor as measured (0.007 C with HEC-RAS's own cell lengths, 0.009 C with the channel's); the weather written from the forcing reads back value for value; a route's heat sent = taken by RAS + rounding within its bound, at the stated temperature; RAS's heat in - out + surface + the engine's water error's heat - the change in stored heat = the residual, within its bound, every day; the budget's output leaves every temperature bit-identical; a cooler return cools the reach below; HEC-HMS's hourly points reach RAS as HEC-HMS computed them (requested = delivered + rounding + shape, each within its bound; the heat mixed at each point, sent = taken + rounding + mix) and HEC-HMS runs the same with the link daily; a saved run restarted is the unbroken run byte for byte, every output file (the baseline, a return, an intake, HEC-HMS's hours into RAS; either cell length; and continued on a plan and control ending later); missing weather or a boundary without a temperature refused |
| MODFLOW 6 beside HEC | HEC-HMS's recharge = what MODFLOW 6's cells receive every day; layer 2's baseflow under 1% of the recharge; each day's gain reaches HEC's source or lateral the next day; HEC-RAS's loss held to its withdrawal cap, what it can't take owed and taken later; MODFLOW 6's exchange = what HEC applied + what is owed; RIV stage = HEC-RAS's water surface; a restart is the unbroken run, byte for byte |
| HSPF alone | HSPF's files through the slot are hspf-bmi's unbroken run's, byte for byte (RESPEC's TEST10, a year hourly); each segment's column, each reach, the links between them and the whole of HSPF close every day within their 4-byte rounding bounds; the outlet's day's mean is the one HSPF's own plot file prints; a UCI the slot would book wrongly refused |
| HSPF's weather from the run's forcing | every weather input each segment and reach reads is the forcing's each day within 0.2% (HSPF's own rounded unit conversions; TEST10, all seven inputs, metric and English datasets); a wrong transformation, or weather 1% other, stops the run |
| Stream temperature | each reach's heat balance closes, and the reaches' heat in the ledger every day; a return mixes at its own temperature, and returned water with none stated enters at the ground's temperature; a temperature, heat or input that isn't a finite number stops the day, naming the reach; during the run equals the after-run module to the printed files' rounding; a rule runs a user dry the day after its reach is warmer than stated; restarts carry it |
| Salt | for each of two species, the land's store, every water body and the whole system (with GWT's storage) close every day; conductance from both species; each calendar year's road salt and each source's amount applied whole, on its days; multipliers scale an input group's mass; land to streams, recharge to GWT, the streams' losses to the aquifer's source and the soil link sent = received; the precipitation's concentration (raised by evapotranspiration, as the chloride mass balance has it) and a uniform inflow concentration reached at steady state; recharge mass placed on the cells as the water is; a pulse of road salt arrives in the stream and the rest stays in the land and the aquifer, the difference from a run without it adding to the pulse every day; gains reach the stream the next day; lakes at a fixed stage carry it; restarts bit for bit |
| Replay | from a float64 record, the coupled run's concentrations, salt, transport and user lines bit for bit every day (dry cells too); from float32, within 1e-6; from 16 bits, every pair within the record's booked precision and every account closed; a salt multiplier changes only the salt; porosity and weathering may change; a SWAT+ or MODFLOW 6 parameter, the flow model's files, the users, starting heads or too many days refused; restarts bit for bit, from a replay's state or a full run's; a recording run restarted carries its record on day for day; the forward model replays |
| MODFLOW 6 alone | from a float64 record, every day's heads, budget and observations bit for bit on the examples whose links set MODFLOW 6's inputs before the solve (one-way, SFR, UZF, no surface model, the soil drain and riparian strip); where the exchange's stage limit moves stages inside the solve, bit for bit to the first such day and within 1e-6 m after; float32 within 1e-4 m; part of the days and a start at a chunk bit for bit; a start between chunks or past UZF's state refused; an edit changes the heads, one that moves a recorded package's entries is refused; weekly steps keep every input's volume and close every step |
| Weather | a series equal to the files' records gives the files' run bit for bit; a run's first days are written into its files, other columns kept; a change reaches SWAT+'s records from the run's first day; a case from a warm-up takes its own weather from the first day that can be set; users read the series; a series that ends early stops the run |
| Groundwater into the soil | for each rule and cap, what leaves MODFLOW 6's cells is what SWAT+'s layers receive the next day; the whole basin closes; a restart carries what is due; a water table below every profile changes nothing, bit for bit |
| Recirculation | net recharge is gross less what came up; the groups add up and the split follows the soil's water; each HRU's sums agree with the ledger; the ledger is the same to the bit with the table on; a restart carries the sums |
| Stage floor | a floor that never binds gives the same run to the bit; a floor above the stage holds cell by cell as the ledger and the CSV say; the basin closes; bad settings refused |
| Soil cover | SWAT+'s own cover set back gives the same run to the bit; leaves and residue on a forest raise soil evaporation and the water balance still closes; HRUs by name and land use; refused without swatplus-bmi 0.16.0 |
| Water-table link | layers held below the table from the bottom up and released below their bottom; the drain fills them, rain on a full profile spills as saturation excess, and what the held layers can't take goes back as recharge, never above the table; with `cap = "room"` a full profile draws nothing from MODFLOW 6 and room opens the drain again, without flapping; each piece of a cell on its own land surface; recirculation counted once; the basin closes; a restart bit for bit |
| Water-table link, top at the land surface | the drain at the share-weighted profile bottom and each piece's table; held layers fill and hold, every layer held gives no lateral flow, a full profile spills, a released layer drains as recharge; soil and MODFLOW 6's storage close every day; the overlap each day matches Sy x the table in the band x the ground; recirculation below the `drain` rule's; nothing held is the `drain` run bit for bit; a head the drain can move doesn't flap, with either cap; a restart bit for bit; the top check made only without the setting |
| Soil drain per HRU piece | pieces at one profile bottom share a drain and a whole cell keeps the `drain` rule's; the soil package rewritten in the run's copy, every period, and what it can't carry refused; a bottom below layer 1 clipped and counted; the low piece takes water first and the high one once the head passes its bottom; each piece's water is its drain's in MODFLOW 6's budget and they add to what was sent; the column closes every day; pieces at the cell's land surface are the run as built bit for bit (`drain` and `water_table`); a restart bit for bit with the pieces' totals |
| Budgets by area | on a two-layer model alone and in coupled runs: each area's budget closes every day, its closure MODFLOW 6's own residual in its cells; a shared face's flow is equal and opposite in the two areas; the areas' terms add up to the model's; the sides are the budget file's face flows; cells in no area are outside; a column of cells, inactive cells left out; overlaps, bad names and forms refused. Channel areas: a column to the area holding more than half of its HRU ground, through routing units and reservoirs; a gage's increment its upstream less the gages above it |
| Riparian ET | share 0 is the run without it, bit for bit; the take never above the strip's area times SWAT+'s PET - ET, all of it with the head above the bed, none below the extinction depth; libmf6 solves with the rate, surface and depth set in memory; beside the soil drain both flow on the same days, each booked once, the drain sending less up; the column and the whole basin close; an area's budget has it as its own term; a restart bit for bit; the model's own EVT refused on a riparian cell or with the link |
| Closed depressions | the share taken is the share of the outflow before it, every day, and the depression's cells get all of it in MODFLOW 6's recharge the same day; share 0 is the run without the link, bit for bit; share 1 leaves nothing at the outlet; the heads under the depression rise with the share; the whole basin closes with the water taken out of the channels; with a river loss on the same channel, the loss comes from what the take leaves; a depression at its floor takes nothing; calibration's share replaces the config's |
| Routing fix | the setting reaches swatplus-bmi's start file and SWAT+ routes a Muskingum channel differently; unset, no start file; refused before swatplus-bmi 0.18.0; a restart against another setting refused, with the same one bit for bit |
| Restarts and scenarios | saved after a warm-up and carried on, runs match unbroken runs bit for bit; a case with no change matches the baseline; across an ensemble, each realization in its own process from its own warm-up, a case with no change a paired change of zero, records read instead of run again |
| Start-up warnings | soils that start empty, and a warm-up whose soils haven't settled, are warned of, not stopped |
| Reproduction | two runs' series and ledger compared bit for bit, each difference measured (a sign of zero, a value for none, columns and days); the driver run twice reproduces itself |
| A C++ wrapper | seven synthetic examples with SWAT+ from its C++ wrapper and from Python, series, ledger and SWAT+'s files the same to the bit; an error of one part in ten million noticed; the exchange on its own day, and a restart from either wrapper's saved state, the same to the bit; what the C++ wrapper lacks refused |
| Independent checks | SSEBop's mean over a basin bounded by the pixels it covers and touches, kept once computed; a water table averaged onto a model grid; outward and inward sides found; nothing downloaded unless asked, and fetched into the cache when asked |
| Command line, calibration | outputs and status written; statistics on known values; the forward model writes simulated values at observations, flow by day and its log, base flow by month from the ledger and ET by year from SWAT+'s daily files, a month or year scored only whole; balanced weights give each family its share and keep the objective; the median member picked on log scales where log-transformed and run over the whole period; a restart's files and options; values a hair past a bound put on it; an ensemble's pinned parameters and collapsed spreads named, by iteration |
| Calibration parameters | SWAT+ changes reach the run's `calibration.cal` after the project's own rows, and changes SWAT+ wouldn't make are refused; MODFLOW 6 multipliers everywhere, by layer and by zone, on arrays and list packages (SFR's bed included); a zero change and a multiplier of one give the plain coupled run bit for bit; restarts with parameters match; PEST++ files' template, instructions and control data agree |

## Prior work

Earlier SWAT and SWAT+ couplings with MODFLOW either compile MODFLOW-NWT into one program (SWAT-MODFLOW,
SWAT+MODFLOW) or use SWAT+'s own gwflow module. See [docs/prior-art.md](docs/prior-art.md).

## Citing

Cite the archived software, [doi:10.5281/zenodo.23967791](https://doi.org/10.5281/zenodo.23967791) (all versions;
0.1.0 is [doi:10.5281/zenodo.23967792](https://doi.org/10.5281/zenodo.23967792)), and, where SWAT+ is used,
swatplus-bmi ([doi:10.5281/zenodo.23963201](https://doi.org/10.5281/zenodo.23963201)). Details in
[CITATION.cff](CITATION.cff).

## AI use

Basin Ledger was designed and directed by Andrew Sommerlot and built with an AI coding assistant (Claude, by
Anthropic), which wrote most of the code, tests and documentation under his direction and review.

## Contact

Basin Ledger is built by Northline Hydrology. To work on an example or an open problem, write to Andrew Sommerlot at
andrew@northlinehydrology.com or open an issue.

## License

BSD 3-Clause ([LICENSE](LICENSE)). SWAT+ is under the GNU LGPL 2.1 and runs as its own process through swatplus-bmi.
MODFLOW 6 is public domain (USGS). `bmi.hxx`, used to test C++ wrappers, is CSDMS's, under the MIT license
([LICENSES/bmi-cxx.md](LICENSES/bmi-cxx.md)).

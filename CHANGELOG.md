# Changelog

## Unreleased

- **A channel may be in several coupled groundwater models** (`[modflow6] models`; docs/design/cross-model-channels.md).
  A channel crossing the edge of a refined inset was refused. With a river (RIV) package its exchange is now the sum
  over its models, and it has one limit: one depth lowers its stages in every model until the loss over all of them
  fits what it has, so its water is never counted twice. No setting; the maps' `model` column says it. A model cut in
  two at the same cell size gives the whole model's heads and ledger to solver precision, on days the limit holds too.
  - New account, for such channels only: `exchange:<channel>:to_stream:<model>`, each model's part, paired with
    `exchange:<channel>:to_stream`.
  - A drain or a lake at a fixed stage may belong to a channel whose river entries are in another model, and a model
    may have drains or lakes and no river package.
  - Refused: a channel split between models through SFR, or a drain or lake there whose channel is in another model;
    models sharing a channel that MODFLOW 6 doesn't solve together; `[rivers] exchange_in_stage = "today"` with
    several models, as before.
  - **Fixed:** with rivers in two or more models, rows of the drains' or lakes' map in a further model, or in a model
    without the package, were dropped without a word. The first are coupled now and the second refused.
  - Runs without such a channel are unchanged to the last digit.
- **HEC-HMS takes a warm start with this run's parameters** (`restart_parameters = "own"`, `--restart-parameters own`;
  docs/design/hec-slots.md, Saving and restarting). SWAT+ had it since 0.35.0. A calibration's members, each with its
  own basin file, can start from one saved state beside MODFLOW 6. A store over its new capacity is cut to it, the water
  is reported in `hechms/warm_start.json`, and it is in no day's books. Needs hechms-bmi 0.7.0; a plain restart
  works with 0.6 as before.

## 0.65.0 (2026-12-30)

- **HSPF on the run's forcing** (`[hspf] met` and `met_file`; docs/design/hspf-slot.md, The forcing and choice 1;
  `examples/hspf/hspf_forcing.toml`). The slot writes the WDM file a UCI reads its weather from, from the run's
  `[forcing]`, into the run's own copy of the model, and each day holds what every segment and reach read to the forcing
  within 0.2% [A]; the run stops on a day that isn't. The UCI isn't changed: its EXT SOURCES entries say what each
  dataset is. Precipitation, potential ET, air temperature, dewpoint, wind, solar radiation and cloud cover.
  - `[forcing]` takes a `potential_et` column (mm in the hour), read by HSPF alone. A daily reference ET CSV works too.
  - Refused: `[forcing]` beside `[hspf]` without `met`; weather from another WDM file or operation; a segment's factors
    on an input that don't sum to 1 (but potential ET's); a forcing that stops before the UCI's END; a restart on other
    weather than the saved run's.
  - `basinledger.reweather` moves such a run to new weather with the rest.
- **HSPF is updated once a day** (`[hspf]`; docs/design/hspf-slot.md, choice 6). hspf-bmi 0.6 gives each flux as its
  mean over the day's steps, so the slot no longer pauses HSPF at every step and adds the day up itself. Every
  account is the same within 64-bit rounding; the rounding bounds (`hspf:*:rounding`) are wider, since the
  stores inside the day are bounded rather than read. RESPEC's TEST10 takes about two thirds of the time it did.
  - Needs hspf-bmi 0.6 (the `hspf` extra), and HSPF built again: `hspf-bmi build`. A run with `[hspf]` saved by an
    earlier version doesn't restart.

## 0.64.0 (2026-12-29)

- **A site's own deep percolation to MODFLOW 6** (`[[sites]] aquifer_deep = "inp"`; docs/design.md, The .inp's own deep
  percolation). A SWMM site keeping its aquifers beside MODFLOW 6 can send down what its .inp says, a `DEEP` expression
  in `[GWF]` such as `0.6 * FU` (a share of the soil's percolation), in place of `aquifer_leakance`. One way: MODFLOW 6's
  head is not in it, and a zone that sends water up stops the run. A site without the setting runs as before.

## 0.63.0 (2026-12-28)

- **`check-cpp` runs the exchange on its own day, and SWAT+ from C++ can be saved and restarted.** `[exchange] timing =
  "same_day"` runs with SWAT+ through its C++ library: the probe is a branch of the C++ model, its land checked against
  the run's every day as before. `check-cpp --restart DIR` carries both runs on from a saved state. From Python, a
  `Basin` whose config names a C++ library (`cfg.cpp_libraries`) can be saved and restarted, and a state saved with
  either wrapper restarts with the other (docs/testing.md). Needs the library from swatplus-bmi 0.30.0; an older one is
  refused before the run starts, naming the function it lacks.
- **Fixed: with same-day exchange, `[checks] channel_water` closed the probe's channels and not the run's** (since
  0.35.0). It runs after the run's own SWAT+ day now. The `channels:water:*` ledger columns, `channel_water.csv` and
  the summary's `channel_water` change in runs with `timing = "same_day"`; flows, heads and the exchange don't. A
  same-day restart could stop on its first day with a `ChannelWaterError`, because the check started from the run's
  storage and closed the probe's day. That is fixed too.

## 0.62.0 (2026-12-27)

- **A class of customers' water put on the land** (`customers = [{..., land = 1.0, land_to = "land:<site>:<group>"}]`;
  docs/design.md, Water systems with customers, A class's water put on the land). A record-driven water system's
  class splits four ways: `sewered`, `septic`, `land` and `consumed`, which is still the rest. A reuse system whose
  record is a daily CSV can irrigate a SWMM site's named subcatchments and SWAT+'s fields; before, only a component
  system could put water on the land, and a record-driven class's irrigation was booked as consumed. A system with
  no `land` share books the accounts, pairs and values it did, to the bit.
  - `land` is the class's share (0 to 1, default 0). `land_to` goes on the class beside it, as `septic_to` sits
    beside `septic`, and takes what a component system's `land_to` takes: `land:<name>` (SWAT+'s fields, `[[land]]`),
    `land:<site>:<group>` (a SWMM site's `[[sites.watering]]` group with no file), `offsite:<name>`, or a list of
    `{route, share}` with shares summing to 1.
  - The ledger, under `utility:<name>:`: `land:<class>` (the class's land water at the day's share delivered) in the
    class's pair, `delivered:<class>` = `sewered:` + `septic:` + `land:` + `consumed:<class>`; `held_to_land`, paired
    with the classes' `land:<class>`; the next day `to_land:<route>` for each route, which is the route's request
    (`route:<route>:requested`, `delivered`). The names and the one-day hold are a component's land return's, so a
    site's watering group and SWAT+'s `[[land]]` take the water the same way: the component's land water given as a
    class's daily record leaves the site identical to the byte (tests/test_site_land_route.py).
  - A short day puts on the day's share. A restart carries the water held (`basin.json`), its ledger the unbroken
    run's to the byte.
  - Refused: `land` with no `land_to`; `land_to` with no `land` above zero; a `land_to` route that isn't `land:` or
    `offsite:`; shares that don't sum to 1; `land_to` on a system with no component (it goes on the class);
    `customers` beside `component`, as before; with transport, a class with `land` (its mass isn't built, as a
    component's returns' mass isn't).
  - A class's unstated `consumed` within 1e-9 below zero is read as none: `sewered = 0.9` with `land = 0.1` (or
    `septic = 0.1`) leaves -2.8e-17 in floats and was refused as shares beyond 1.
  - A class's `land_to` routes are links in a run's description (`basinledger links`, `compose.py`).
- **A coupled basin in C++** (`examples/cpp`): SWAT+, MODFLOW 6 and a water user coupled two ways in one C++ program, an
  example for anyone coupling C++ BMI models. `check.py` compares it with Basin Ledger on the same inputs: the flow, the
  head, the stream-aquifer exchange and the water user are the same to the bit over the example's 14 years.
- **A site's leakance by subcatchment** (`[[sites]] aquifer_leakance = {default = 1e-10, map = "maps/leakance.csv"}`;
  docs/design.md, A site's own aquifers, The leakance by subcatchment; asked Dec 27, 2026, for a site on two kinds of
  ground). The leakance between a site's SWMM aquifers and MODFLOW 6 may differ from one subcatchment's groundwater
  zone to the next. The map's rows are `object` (a subcatchment with a groundwater zone, by the name the recharge map
  gives it) and `leakance` (s-1 [A], 0 or more; at 0 nothing passes the zone's bottom). Every zone the map leaves out
  takes `default` (s-1 [A], 0 or more). SWMM computes each zone's exchange as its own leakance x (its water table -
  MODFLOW 6's head under it), and each cell's part of it takes its subcatchment's leakance. The leakance is each
  subcatchment's, not each [AQUIFERS] object's: SWMM keeps a zone for every subcatchment, so two on one object may
  differ. A plain number is as before, one leakance above 0 under every zone, and every example's ledger and series
  are identical to the byte. A table that gives every zone one value gives that number's run to the byte.
  - Refused: a table without `default` or `map`, or with another key; a `default` or a row's leakance that isn't a
    number or is under 0; no file at `map`, or one without the two columns; an object that isn't a subcatchment of
    the .inp, or is one with no groundwater zone; an object on two rows.
  - On the synthetic campus with zones under its lawn and its lot, both draining into MODFLOW 6, the lot's at 4e-7
    s-1 and the lawn's at 1e-7: on the first day the lot sent 1,211 m3 down against 329 m3 at 1e-7, and the lawn what
    it sent at 1e-7. Over 30 days the lot sent 9,387 m3 against 6,766 m3. Every pair closed every day.

## 0.61.0 (2026-12-27)

- **A model's C++ wrapper tested in a coupled run** (`cppbmi.py`; docs/testing.md). `basinledger check-cpp <config>
  --swatplus <library>` runs a config with SWAT+ through swatplus-bmi's Python wrapper and again through its C++ library,
  and says whether the two are the same to the bit: every ledger account and series, and SWAT+'s own files. `CppBmi`
  puts any C++ BMI model that a framework can load at run time in Python's hands. It needs a C++ compiler, on macOS or
  Linux, and swatplus-bmi 0.29.0 or later's C++ library. Nothing changes for a run that doesn't ask for it.
- **HSPF beside MODFLOW 6 and users, saved and restarted.** `[modflow6]`, `[exchange]` and `[recharge]` run beside
  `[hspf]` now, and so do saves and restarts; 0.59.0 refused them. The nine choices behind it are in
  docs/design/hspf-slot.md.
- **MODFLOW 6's creek stage from HSPF's reach depth** (docs/design/hspf-slot.md, link 2). An exchange link on an HSPF
  reach with `stage = "hspf"` and `bed_thickness` (m [A]) sets each of its river entries' stage to RBOT plus the bed's
  thickness plus the reach's depth at the day's end, before MODFLOW 6's day; the reach needs AUX1FG 1.
- **Users on HSPF's reaches** (link 4): a user drawing from a demand exit is held to the share it gave and returns the
  rest of what it got, less what it consumed, through a reach's inflow entry; tested on TEST10GW.
- **Saving and restarting a run with HSPF** (docs/design/hspf-slot.md, choice 9). The slot saves hspf-bmi's own saved
  run and the reaches' inflow over the last day, and a restart loads them; a restarted run gives the unbroken run's
  ledger, series and summary, and HSPF's own files, byte for byte, alone and over MODFLOW 6. A state saved without
  `[hspf]` doesn't restart a run with it, nor one saved with it a run without.
- **MODFLOW 6 beside HSPF** (docs/design/hspf-slot.md, links 1 and 2; `examples/hspf/hspf_mf6.toml`). `[hspf]
  recharge = "modflow6"` puts each pervious segment's IGWI onto MODFLOW 6's cells by `[recharge] map`, scaled to the
  segments' areas, the same day; every segment's DEEPFR must be 1, so HSPF has no baseflow beside MODFLOW 6's
  (choice 3). `[exchange] links` take `hspf:` routes: a gain goes into a reach through its EXT SOURCES inflow entry
  (`hspf:<reach>`) and a loss out through a demand exit (`hspf:<reach>:<exit>`) the next day, each set through
  hspf-bmi as a rate over the day. A demand exit gives at most what the reach holds, and the rest is owed as on
  HEC-HMS's links; the link's water for the limit is its reach's inflow less its own gain [A]. A reach passes on its
  outflow less its demand exits' water, and the links' daily pair includes what the routes put in. Every inflow entry
  and demand exit a UCI has must be a route's. `basinledger links` shows HSPF's recharge and exchange. On TEST10GW
  over a synthetic aquifer, a year gaining: 4.08e6 m3 of IGWI onto the aquifer and 2.06e6 m3 of baseflow back into
  reach 5, every pair closing each day.

## 0.60.0 (2026-12-27)

- The `swmm` extra needs epaswmm-bmi 0.7 or later, which times the routing step a set inflow ramps over, and the
  `hecras` extra hecras-bmi 0.13.3 or later. No existing run's results change.
- **A site's springs** (`[[sites]] springs = {package = "cap", map = "maps/springs.csv"}`; docs/design.md, A site's
  springs; asked Dec 25, 2026, for the Little River study). Cells of a MODFLOW 6 drain (DRN) package that a SWMM site
  maps to its own nodes stay in the model under the site's aquifers. Each day's flow out of each mapped cell, as
  MODFLOW 6 simulated it, is its node's inflow the next day. A route's water into the same node is added to it. The
  one-day lag is the drains-to-channels link's. Without the setting nothing changes: every example's ledger and
  series are identical to the byte.
  - The map's rows are `object` (the SWMM node the cell's water enters), then the cell as the other maps write it
    (`layer,row,col`; `layer,icell2d`; or MODFLOW 6's `node`), and `model` with several groundwater models coupled.
    The package may be in one coupled model or several. Its unmapped cells stay the model's.
  - A site without aquifers of its own can have springs too.
  - The ledger, per site, every day: `site:<name>:springs:sent` (out of MODFLOW 6's cells) paired with `due` (set on
    the nodes today, yesterday's `sent`) and `in_transit_change`; `due` paired with `received` (what SWMM took in) and
    `carried` (what SWMM's ramp left on its way, half a routing step of the change of rate); `carried_excess` held to
    zero; with several models `sent` paired with each model's `sent:<model>`. At the run's end what left the cells is
    held to what SWMM took in plus what is on its way (`check_springs`), and `summary.json` has `in_transit_springs`
    and `springs`. The mapped entries leave `groundwater:boundary:<package>`.
  - A restart carries the water on its way (`basin.json`, the site's `springs`). Its ledger is the unbroken run's
    to the byte.
  - Refused: a package that isn't a DRN or that no coupled model has; a node the .inp doesn't have; a cell on two
    rows or in two sites' springs; a mapped cell with no entry in the package (on the first day, and listed by
    `basinledger check`); a spring cell where the site's aquifers take MODFLOW 6's water up (in a column of
    `aquifer_beds`, or anywhere under its aquifers without `aquifer_beds`); a mapped entry another link has
    (`[exchange] drains`, the soil link's package); a site with `from`; `[modflow6] steps = "own"`; a restart from
    a state saved without the springs. RIV and GHB cells and unmapped DRN cells under a site's aquifers are refused
    as before.
  - Beside the .inp's own `[INFLOWS]` and node routes (asked Dec 25, 2026, for Little River's site, whose .inp has
    three sewer plants' monthly series and a variable routing step). SWMM reports one external inflow. What it took
    of each inflow set is the water set less its change of rate times half the routing step that followed the set,
    the step SWMM ramps a set inflow over. The springs' `received` and each node route's `delivered` are booked
    that way. The .inp's own inflows are the rest, in the new `site:<name>:external_inflow:own`. The ledger
    holds `external_inflow = external_inflow:own + springs:received + the routes' delivered` every day.
    `site:<name>:external_inflow` is still SWMM's total, so no other term changes.
    - With a fixed routing step the ramp is `ROUTING_STEP`, on any epaswmm-bmi.
    - With a variable step epaswmm-bmi times it (`node_water~incoming~external__ramp_duration` with `inflow_ramp`:
      from 0.7.0, on Linux and macOS, not with `[REPORT] AVERAGES YES`). A site with springs or `[INFLOWS]` and a
      variable step is opened that way. Its routing steps are the ones SWMM takes alone. Nothing changes until an
      inflow is set at one of its nodes. From then on SWMM's runoff step ends at midnight each day where it could
      cross it before, except beside water a route puts on the site's land, where SWMM is stepped the same to the
      bit. Where the step isn't timed the run is refused at start-up and says so.
    - Springs beside node routes with a variable step run the same way. So does a node route beside the .inp's
      own `[INFLOWS]`. Both were refused before. Several node routes with a variable step and neither springs nor
      `[INFLOWS]` are still refused.
    - On the synthetic campus with two plants' monthly series, one at a spring's junction: `external_inflow:own` is
      the series' water to 1e-9 on every day the rates hold, under a fixed step, under Little River's options
      (`ROUTING_STEP 15`, `LENGTHENING_STEP 15`, `VARIABLE_STEP 0.75`) and under a Courant factor of 0.1.
  - A node's springs' water under SWMM's least inflow (1e-5 cfs, 0.024 m3 a day: SWMM takes less as none) waits and
    is set on the day it has added up to more. Before, such a trickle stopped the run on `carried_excess`.
  - Not built: the cells' mass. Springs with `[transport]` are refused, because epaswmm-bmi sets a node's inflow as
    water only. Stream temperature runs with springs: the site's outfalls keep the temperature the site states.
  - `examples/synthetic/site_springs.toml`; `model.py`'s `build` takes `drains` (a DRN package's entries) and `east`
    (a second groundwater model beside the grid).

## 0.59.0 (2026-12-26)

- **A run as one file** (`share.py`; docs/design/shared-runs.md). `basinledger export <config>` puts everything a run
  reads into one `.bl` file (a zip): the config with its comments and with paths inside the folder, each
  model's files in their own format, maps, weather, water users and a manifest with every file's SHA-256. A MODFLOW 6
  model a study's code builds goes in as built, for the run's whole period. The first days of the original and of the
  copy are run, and the file is written only if they are the same to the bit. `basinledger open` unpacks and checks one
  and runs nothing; the run's own Python stays in the file without `--with-code`. `basinledger verify` runs the first
  days here and compares them with the sender's: the same to the bit, within 1e-4 of each column's largest value [A]
  (another platform's arithmetic, with columns that are zero but for rounding set aside), or different. Programs aren't
  included; their versions are named. Linux, macOS and Windows each open the others' files on every pull request, and
  agree within 1e-7 on the synthetic examples.
- **A run moved to other weather** (`reweather.py`). `basinledger weather <config>` lists every place weather comes
  into a run, with its days and means. `--use <folder>` says what they would be on the weather in a folder, and with
  `--out <new.toml>` it writes a second config on that weather, for every model or for none. The new config has no
  calibration record.
- `tomlkit` is a new dependency: it rewrites a config with its comments kept.
- Fixed: Basin Ledger deleted folders it hadn't made (`folders.py`). A run removed whatever was in its folder
  (`[run] folder` and the run's name), `save` whatever was in the folder it was given, and a run restarted under the
  same name from a state saved in its own folder removed that state before reading it. A folder is now replaced only if
  Basin Ledger made it as that kind of folder: it carries `.basinledger-run`, `.basinledger-state` or
  `.basinledger-mf6`, and run folders and states of earlier releases are known by their contents. Any other folder with
  something in it is refused, and so is one that holds a file the run reads (the config, the SWAT+ project, MODFLOW 6's
  workspace, the saved state, a replay's record), with nothing touched. The same holds for `run_alone`'s folder and
  `remaining_simulation`'s copy; one kept from an earlier release has to be removed by hand once.
- Fixed: `capture_map` given a `scratch` folder removed all of it at the end. It removes only the runs it made there.
- **HSPF alone** (`[hspf]`, `coupling/hspf.py`, the `hspf` extra: hspf-bmi 0.4.0; docs/design/hspf-slot.md). A study's
  UCI runs through hspf-bmi in a copy of its folder, in the surface model's place. hspf-bmi's fluxes are means over
  HSPF's last step, so the slot pauses HSPF at each of its steps (the ingroup's INDELT) and adds the day up; HSPF's
  files are its unbroken run's, byte for byte (RESPEC's TEST10, a year hourly). HSPF reads its own met series.
  - The ledger, every day: each PERLND's and IMPLND's column (stores change by SUPY less outflow, IGWI and ET), each
    reach (volume changes by IVOL and PRSUPY less VOLEV and ROVOL), the links between them (what the reaches took in
    is what the land's lines and the reaches above gave; reaches fed by one reach's several exits checked together)
    and the whole of HSPF, each within a bound of HSPF's 4-byte rounding [A]: 2^-22 of the land's stores and water a
    step, 2^-21 of a reach's. On TEST10 the worst day used 0.17 of its bound. What the MASS-LINK factors lose (HSPF
    reads 0.0833333 as a 4-byte real) is booked: 4.5 m3 of the year's 1.08e7 m3.
  - Each reach whose water goes to no other reach goes onto its `outfall:` or `offsite:` route (`outlets`, every one
    named), IGWI onto `deep` (required where a PERLND's DEEPFR is above zero), and each outlet's and listed reach's
    mean outflow to the series (`flow:hspf:<reach>`).
  - A reach's outflow is HSPF's ROVOL over each step, so each term of a reach's balance is HSPF's own. Reach 5's
    day's mean is within 4.5e-7 of what HSPF's own plot file prints for it, and reach 1's within 4.4e-7.
  - Refused at start-up: a UCI starting off the run's first midnight or ending before its last, more than one
    ingroup, water linked in NETWORK or EXT SOURCES, HYDR-IRRIG, a reach passing some exits on and letting others
    leave, a MASS-LINK factor that isn't a unit conversion, a segment whose water reaches no reach, HSPF's IHM ET
    option (VLE 2 or 3) on a step shorter than a day; beside `[hspf]`, the other surface models, `[modflow6]`,
    `[forcing]`, `[sites]`, `[exchange]`, `[recharge]` and `[aermod]`; saves and restarts.
  - Its links to MODFLOW 6 and users are proposed in the design note with nine decisions for Andrew, and requests to
    hspf-bmi in docs/requests.md. Example: `examples/hspf/` (`build.py` stages TEST10 from hspf-bmi's build).
  - `basinledger links` names HSPF for the runoff and channels, with its outlets and its `deep` route as links.
- **Links given by rule** (`linkrules.py`; docs/components-and-links.md, "Links by rule"). A `[hechms] outlets` entry
  may name its rule in place of its shares: `{by = "drainage_area_km2", from = "laterals.csv", over = ["ras:d1",
  "ras:d2"], fixed = {"ras:top" = {part = 38.6, of = 52.5}}}`. The shares come from the CSV's column at load, after any
  the study fixes itself, and are then checked and used as written ones are. The run's summary keeps each rule, its
  file's sha256, the values read and the shares they gave (`link_rules`). Written shares work as before.
- **A run's composition, from its config** (`compose.py`; docs/components-and-links.md, "A run's composition").
  `basinledger links <config>` says which model does which job (runoff, urban drainage, channels, floodplain,
  groundwater, power, air), then every link between the models, water systems and users. `basinledger offers <config>`
  reads each model's own files and lists its ports: the named places a link may use, with what is linked at each and
  what is still open. Either writes one document with `--json <file>` (`basinledger-composition`, version 1): parts
  with their jobs and ports, what is outside the run, links with the port at each end, and the rules. A port's name is
  the name a route uses for it. The document names the config by its file name and other files from the config's
  folder or from `~`, so it reads the same on any computer. Nothing starts a model.
- **What doesn't line up in a composition** (`gaps.py`). `basinledger links` now holds the config's names against the
  models' own files and lists every one that isn't there, all at once and with no model started: HEC-RAS flow
  boundaries and cross sections, HEC-HMS outlets, sources, diversions and gages, SWAT+ channels and reservoirs, a SWMM
  site's outfalls, nodes and rain gages, MODFLOW 6 packages. Each comes with the nearest names the files do hold (by
  river station on a HEC-RAS reach). It also lists places left without a link, withdrawals where the model can't
  give water, and HEC-RAS outlets that aren't where the river leaves the model (the geometry says which reaches end at
  a junction). The composition document carries them as `gaps`. A model whose files a builder makes at start-up is
  listed as not checked.
- **Where a composition's places are** (`positions.py`). In the composition document, HEC-RAS, HEC-HMS and SWAT+ parts
  carry a `map` in the coordinates their files hold: HEC-RAS's river by reach with its boundaries and cross sections,
  HEC-HMS's elements, SWAT+'s channels, reservoirs and point sources, and what drains to what. `crs` is given only
  where a file says longitude and latitude. HEC-RAS geometries and HEC-HMS canvases name no system, and none is guessed.
- **`config.load(path, engines=False)`** reads a config with `[hechms]` or `[hecras]` on a machine without HEC-HMS or
  HEC-RAS, to describe it, and a SWMM site with no outfalls linked yet. Running one still needs them, and `load(path)`
  still says so.
- **An `hms:<diversion>` route sets hechms-bmi's own input for a specified diversion.** hechms-bmi 0.6.0 moves the
  flow a specified diversion asks for from `boundary_water__volume_flow_rate` to
  `channel_water__diversion_demand_volume_flow_rate`, on a grid of its own, and the route sets that input. A source's
  route still sets `boundary_water__volume_flow_rate`. The ledger is unchanged: a diversion's take is still its inflow
  less its outflow. The hechms-bmi pin moves to 0.6.0.

## 0.58.0 (2026-12-23)

- **[land_change] refuses a schedule an HRU's decision table counters don't hold** (item 35): stock SWAT+ sizes an
  HRU's counters for auto operations once, from its first schedule, so an HRU that started without auto operations
  can't change into a schedule with them. **soils.sol is read by position**, as SWAT+ reads it, so a project whose
  headers are in capitals (Ames_sub1) runs.
- **Dated land change on SWAT+'s HRUs** (`[land_change]`, `coupling/landchange.py`; docs/design/dated-land-change.md,
  decided Dec 22, 2026). A schedule of `hru,date,land_use` rows (one file or several) sets each HRU's land use on the
  date's morning through swatplus-bmi's `land_surface__land-use_index`, which runs SWAT+'s own `lu_change`: the plants
  are rebuilt, CN2 comes from cntable.lum, the water stays. Needs a swatplus-bmi with the land use input (0.26.0
  and later); without one, a run with `[land_change]` is refused at start-up. Without the section nothing changes. The swatplus-bmi pin moves to 0.26.0.
  - A study's calibrated `cn2` is carried into each land use an HRU changes to: the `cn2` rows of calibration.cal
    that would apply to the HRU on that land use (by object, hydrologic group, texture and land use name) are made on
    a clone of the land use's cntable row in the run's copy, in 4-byte reals as SWAT+'s `chg_par` makes them and
    clamped to cal_parms.cal's range. One clone per land use and set of rows, named `<land use>_c<n>`; none where no
    row applies. An HRU starts on its own land use with SWAT+'s own calibration.cal, so a schedule with no rows gives
    SWAT+'s outputs byte for byte. The other HRU parameters stay as start-up made them [A].
  - The ledger, every day: `land:area` paired with `land:area:<land use>` and `land:area:group:<group>`;
    `land:changed:m2` paired with `land:scheduled:m2`; on a change day each HRU's soil water and snow before and after
    the set (m3) paired exactly, and the mass SWAT+'s `plant_init` drops and makes (kg) booked: the old plants' whole
    mass, N and P, the new plants' plant.ini start, and the surface and soil-layer residue, N and P, before less
    after. On the synthetic example, forest to grass in winter, no plants go and the forest's residue in the soil
    layers does; grass to urban (no plant community) keeps the surface residue. A land use that moved with no row,
    or a set SWAT+ didn't take, stops the run.
  - Refused at start-up, listed at once: unknown HRUs or land uses, dates outside the run or on its first day, two
    rows for an HRU on one date, a row to the HRU's own land use, urban to non-urban, an
    `ov_mann` not in ovn_table.lum, a change in tile drains or septic, a land use whose schedule has auto operations
    no HRU starts with, wetland and paddy HRUs, HRUs `[soil_cover]`, `[irrigation]`, a site's footprint or a salt
    source by land use reads at start-up (a dated site's HRUs may change before its `from`), a dated or plant-conditioned `cn2` row on a changing HRU, a warm start with
    own parameters after a change, and a restart with other clones. Warned: a change into a scheduled land use on a
    date other than Jan 1.
  - A `site:<name>` row names a `[[sites]]` handover in the schedule: on the site's `from`, for an HRU of its
    footprint, every footprint HRU with its row. It sets nothing; the site's handover moves the land as before.
    Refused: a site without `from`, another date, an HRU outside the footprint, a footprint HRU without its row, and a
    land use row on a dated site's HRU on or after its `from`.
  - A scenario's `land_change` (a schedule file or a list) adds its rows after the example's `[land_change]` files.
    Its curve number clones add rows to landuse.lum, which a saved SWAT+ state can't carry, so such a case runs from
    the run's first day, as a case with sites does.
  - Placement: a record's phase may give `land_use`, a SWAT+ land use its stated `hrus` change to on the phase's
    date, each whole HRU. `scenario_set` writes the rows to `<base>/<set>_land/<scenario>.csv` as the scenario's
    `land_change`. Refused: land uses by phase without `hrus`, with `impervious`, a `site:` land use, and on a run
    without SWAT+.
- **Trajectory maps and schedules from dated land maps** (`trajectories.py`): the trajectory map QSWAT+ makes HRUs
  from (counted changes only, a floor in cells per zone), the lookup naming each trajectory's land use, and the
  `[land_change]` schedule from each HRU's trajectory.

## 0.57.0 (2026-12-22)

- **The wrappers' CSDMS Standard Names** (docs/design/bmi-names-round.md in the northline repo, Dec 21, 2026). The
  pins move to the releases that took them: swatplus-bmi 0.25.0, epaswmm-bmi 0.6.0, hechms-bmi 0.5.0, hecras-bmi
  0.13.1, pypsa-bmi 0.3.0, aermod-bmi 0.3.0 and waterledger-models 3.37.0, and every name Basin Ledger reads or sets
  is theirs. SWAT+'s species and point-source loads are spelled out as swatplus-bmi spells them
  (`coupling.swatplus.word`, `point_load`); SWMM's totals since the mark are read through epaswmm-bmi's `windowed`
  (`coupling.swmm.since`), and a pollutant's load is named by its units (`number` for `#/L`, `mass` otherwise;
  `coupling.swmm.load_total`); HEC-HMS's aquifer recharge is its recharge total, and HEC-RAS's precipitation total is
  rain alone, so the added-water route's rounding bound takes the cells' rain and the added water, as before;
  pypsa-bmi's link ports at a CO2 bus are NaN and out of the losses, and the lines' losses skip them. Basin Ledger's
  own weather for users takes the shared names: humidity
  `atmosphere_bottom_air_water~vapor__relative_saturation`, precipitation
  `atmosphere_water__precipitation_leq-volume_flux`, now in m s-1 as every wrapper gives it (waterledger-models
  turns it into mm s-1 inside, once). A study's `[[users]] inputs` and scripts that name the old weather names move
  with it. A test holds every weather name sent to a waterledger-models user to that user's input names and units.
  No number changes: every reference run is byte-identical.

## 0.56.0 (2026-12-21)

- **The stream exchange onto HEC-RAS's 2D cells** (`[exchange] links`, `stage = "mesh"`; docs/design/ras2d-exchange.md;
  asked Dec 20, 2026 for the Saline-Raisin study). A link whose river entries lie under a 2D flow area names a mesh
  map (`mesh`: each entry's 2D cells and the area each shares with it; `hec_exchange.mesh_overlay` writes it). Each
  entry's stage is the area-weighted water surface of the wet cells over it at the day's end [A], never below its
  bottom, its bottom where none is wet. Its gain is water added to those cells the next day, spread by shared area
  [A], booked on its own route `ras:cells:<link>` (requested = delivered + single precision's rounding, owed and
  carried), through hecras-bmi 0.11's added water on 2D cells (carried on the plan's gridded rain; needs gridded
  rain on the area). Its loss (`loss = "ras:<name>"`, Andrew's choice L1) leaves through an internal line of the
  2D area on the link's own cells the next day, as a negative flow (hecras-bmi 0.12): at most half the line's cells'
  inflow from the rest of the area the day before [A], nothing on the first day; a day that runs the line's cell dry
  is refused by hecras-bmi and run again with the take halved (at most six times, then none), the cut booked as
  limited (`route:<loss>:dry_cut`) and owed. Without a loss the limit holds a 2D link to gaining. Refused: no gridded
  rain, infiltration or a precipitation hydrograph on the linked area, a 2D cell shared by two links, a loss line off
  the link's cells or on the area's outer line, no loss and the limit off. A plan of 2D areas alone takes `[hecras] outlets = {}` (what leaves a
  2D area isn't routed). New example `examples/hec/bald_eagle_2d_mf6.toml` (Bald Eagle 2D, plan 06 with internal lines
  (hecras-bmi's baldeagle-2d-line), staged without infiltration by examples/hec/build.py).

- **The check of a site's watering allows SWMM's rounding** (released for 0.54 as 0.54.1; asked Dec 20, 2026 by the
  Little River study, whose 2011-2025 run stopped on day 4,800 with `site:kenney_fort:watering` 0 m3 and
  `watering:swmm` -1.7e-6 m3). SWMM's side is its precipitation on the watered subcatchments less their rain, a day's
  change in running totals since the run's start, so it rounds as the rain check's does: the pair `watering` =
  `watering:swmm` now carries the bound `precipitation:rounding`, as `rain:set` = `precipitation` already did. No
  number changes.

- **Wellfields: one withdrawal over several wells by fixed shares** (`[[wellfields]]`, route `wellfield:<name>`;
  docs/design/wellfields.md; asked Dec 19, 2026 by the Saline-Raisin study, whose town water systems report one
  total over 2 to 8 wells each). `wells = {"well:<a>" = 0.4, ...}` names `[[wells]]` entries and their shares, under
  the HEC-HMS outlets' rule, now one function (`config.route_shares`): above 0, summing to 1 within `SHARES_SUM`,
  each route once; the run divides them by their sum. Each day a user's (or a water system's source's) request is
  split by share; each well is booked as its own `well:` route (`requested = delivered + shortfall` where it may pump
  less: AUTO_FLOW_REDUCE, a multi-aquifer well), and the wellfield as their sum
  (`route:wellfield:<n>:requested = delivered + shortfall`), so the groundwater budget's pumping counts each well
  once. A well that can't pump its share leaves it unmet. A user taking its delivered water back is given the
  wellfield's share. Daily and at MODFLOW 6's own steps (`held_change`), on DIS and DISV, with added wells and wells
  over several cells; restarts to the byte. A well is in one wellfield at most and asked for its water only through
  it. Not with `[transport]`, `[salt]` or `[replay]` yet. New example `examples/synthetic/wellfield.toml` (three
  wells on the refined DISV grid, one running dry); `build_small_disv` takes a convertible top layer, Newton,
  AUTO_FLOW_REDUCE and the WEL package's cells, writing the same files as before at their defaults. Runs without
  wellfields are byte-identical to 0.55.0.
- **Fixed: a well over several cells at MODFLOW 6's own steps pumped nothing.** Its cells' requests weren't held, so
  at `[modflow6] steps = "own"` a well with `cells` pumped nothing and its route booked nothing, and the user's water
  left the ledger without a pair failing. Each cell is now held and pumped at the period's end, and the route books
  `requested = delivered + held_change` as a one-cell well does; two months at own steps pump what the daily run
  pumps, cell by cell. Runs at own steps on one-cell wells are byte-identical.

## 0.55.0 (2026-12-20)

- **MODFLOW 6 beside HEC-HMS and HEC-RAS** (docs/design/mf6-beside-hec.md; asked Dec 18, 2026 by the Saline-Raisin
  study, to give its well users an aquifer before calibration). `[modflow6]` is no longer refused beside `[hechms]` or
  `[hecras]`; it steps daily, after both HEC models. `[hechms] recharge = "modflow6"` puts HEC-HMS's aquifer recharge
  (groundwater layer 2's percolation, which leaves HEC-HMS) onto MODFLOW 6's cells the same day, by `[recharge] map`
  (subbasins to cells) scaled to the subbasins' areas so the map places and never adds; `hms:recharge` =
  `recharge:made` = `recharge:sent` = `recharge:received` every day, and `[recharge.delay]` works as under SWAT+.
  Layer 2 is a pass-through under MODFLOW 6: its outflow to baseflow is booked (`hms:gw2:outflow`) and held over the
  run to `[hechms] layer2_tolerance` (1% [A]) of the recharge, from hechms-bmi 0.4.0's `OUTFLOW-GW-2` (now pinned,
  `hechms-bmi>=0.4`); the example's pass-through (storage 1 in, percolation 19.68 in/hr, routing 10000 h) sends about
  3e-5 of it to baseflow. Wells, `[[ground]]` returns and well users run beside the HEC slots as in any
  run with MODFLOW 6. Saving and restarting with HEC-HMS and MODFLOW 6 is the unbroken run, byte for byte. A site's
  `recharge_map` beside HEC-HMS's recharge, UZF and `steps = "own"` are refused (not built). Runs without
  `[modflow6]` are unchanged. New example `examples/hec/hms_mf6.toml`.
- **The stream exchange with HEC's routes** (`[exchange] links`; docs/design/mf6-beside-hec.md, decisions 1 and 4 to
  8). Each link pairs MODFLOW 6's RIV entries (by `[exchange] map`, as under SWAT+) with two routes: a gain (an `hms:`
  source or a `ras:` lateral) and a loss (an `hms:` diversion or a `ras:` withdrawal lateral). What the aquifer gives
  the stream one day enters the gain the next; what it takes leaves by the loss the next. With `limit`, MODFLOW 6's
  solve lowers the link's stages until the loss is no more than the water there: a HEC-HMS diversion's inflow that day,
  or HEC-RAS's withdrawal cap less the link's gain where it enters above, less what is owed. What HEC can't give or
  take is owed and carried (`exchange:<link>:owed`); MODFLOW 6's exchange = what HEC applied + what is owed, every
  day, and the run fails if more than `owed_tolerance` (1%) is still owed at the end. RIV stage is fixed in the model
  where HEC-HMS owns the stream (`stage = "fixed"`), and HEC-RAS's water surface at the day's end per section on RAS's
  reach (`stage = "ras"`, the map's `section` column) [A]. Refused: a source upstream of its own diversion, gain and
  loss on different RAS reaches, RAS groundwater interflow beside a RAS link, a link's route shared with a user,
  utility, outlet or site, and SFR, drains, lakes, same-day timing and several models beside HEC (not built). The
  example's creek gains from the aquifer and HEC-HMS carries it to the outlet the next day. New example
  `examples/hec/saline_mf6.toml`: MODFLOW 6 under HEC-RAS's Saline reach (flow only), its exchange through two laterals.

## 0.54.0 (2026-12-18)

- **The electricity to lift a well's water** (`[[wells]] pump = {user, efficiency, discharge_head_m, surface_m}`;
  src/basinledger/grid.py, Pumping; asked Dec 18, 2026 by the Little River study, whose Taylor campus is supplied from
  new Hosston wells). Each day, energy = rho g Q H / efficiency (rho 1000 kg m-3, g 9.80665 m s-2), into the named
  demand user's load at its bus, the same MW each of the day's 24 hours, before the grid dispatches the day: its
  on-site plant serves it first where one `serves` the campus, the grid the rest. Q: the water asked of the well that
  day (`route:well:<w>:requested`), since the grid dispatches before MODFLOW 6 solves the day; what a reducing well
  doesn't pump keeps its MWh [A]. H: the land surface over the well's cell (the top of the uppermost active cell in
  its column, or `surface_m`) less the cell's head at the day's start (yesterday's end, the starting head on the first
  day), plus `discharge_head_m` (default 0 m); in metres whatever the model's length unit. The cell's head stands for
  the pumping level [A]: well losses and the drawdown inside the cell aren't in it. A well over several cells lifts
  each cell's weight of Q from that cell. Efficiency is wire to water, above 0 and at most 1 [A], stated by the study.
  A negative lift (a flowing well) on a day the well is asked for water stops the run; a dry cell too. New accounts:
  `grid:pumping:well:<w>` (MWh), `:water` (m3, paired with the route's request), `:lift_m`, and
  `grid:pumping:user:<u>`, their sum; `grid:load:users` = the users' electricity + their pumping, and a served
  campus's `grid:onsite:<c>:load` = its electricity + its pumping = from the grid + served. The campus's heat tie stays
  on its own electricity. Where a pumped well is a water system's source, the systems plan their day before the grid's
  window rather than after the plant users step; a plant user on a water system is then refused, as are a plant user,
  a transfer or SWAT+'s irrigation drawing on a pumped well. Runs without `pump` are byte-identical to 0.53.0.

## 0.53.0 (2026-12-18)

- **A water system's lawn water on a SWMM site's subcatchments** (docs/design.md, Water put on a site's
  subcatchments, "From a route"; asked Dec 14, 2026 by the Little River study, whose towns water lawns on the Kenney
  Fort site). A `[[sites.watering]]` group with no file (and its `hours`) takes the water the route
  `land:<site>:<group>` brings, which a water system's `land_to` names: held overnight, as the system's land water
  is, it goes on the group's subcatchments the next day over its hours, set each hour through epaswmm-bmi 0.5.0's
  `subcatchment_water__added_volume_flux`, so SWMM takes it as rain from the time it is set. Booked as the group's
  watering (`from_route` = `set`, `route:<r>:requested` = `delivered`), so the site's balance and its rain checks
  are as for a file's water; restarts replay it to the byte. On the campus it is the run a file of the same water
  gives to 3e-11 m3 a day, except that SWMM's runoff clock now stops at midnight, moving up to 0.12 m3 of a day's
  evaporation across it. A user's water onto a group, a route onto a dated site and a site with snow are refused.
  Needs epaswmm-bmi 0.5.0, on Linux and macOS; sites without such a group run as before. New example
  `examples/synthetic/site_land_route.toml`.
- **A water system's `ground_to` and `land_to` split by share** (docs/design.md, B3): either may be a list of
  `{route, share}`, shares summing to 1, each route taking its share of the day's water the next day and booked on
  its own (`to_land:<route>`, `route:<r>:requested`), so a town's lawns can be partly on a SWMM site
  (`land:<site>:<group>`) and partly on SWAT+'s fields. One route, as before, is unchanged.
- **`[[land]]` beside a site's footprint** (docs/design.md, A nested site): allowed where none of a `[[land]]`
  entry's HRUs is under any site's footprint; an entry on such an HRU is refused naming its HRUs and the sites (it
  puts water on whole HRUs, part of which is the site's land). Before, any `[[land]]` was refused beside a footprint.
- **A site's rain against SWAT+'s, area-weighted over its gages** (docs/components-and-links.md, round C): beside
  SWAT+, a site with several gages is held at start-up to SWAT+'s rain on its land by its gages' rain weighted by
  each gage's subcatchments' area in the .inp, within `rain_atol`, not each gage alone, so gages on places across
  the site may each differ from the land's mean. The refusal names the day, the weighted and SWAT+'s mm and each
  gage's. One gage is checked and refused as before. The daily `rain:set` = `swat_land:precipitation` pair is
  unchanged (it was already the area-weighted total).
- **A site's aquifers exchange with MODFLOW 6 cell by cell** (docs/design.md, A nested site, daily step 3; asked
  Dec 17, 2026 by the Little River study's Kenney Fort site over the Edwards and the Trinity). Each cell under a
  subcatchment with a SWMM aquifer takes leakance x area x (the aquifer's water table at the day's end - the cell's
  head), and only the side SWMM capped is scaled, so the parts add to SWMM's total: fewer takers' where the zone ran
  empty, fewer givers' where the taper by the surface held water down; a subcatchment with neither is split by area.
  A dry cell counts no higher than the aquifer's bottom, so it gives nothing up. Two new cell files place each cell
  against its zone: `aquifer_beds` (cells, optionally with an elevation, where MODFLOW 6's water may come up; a cell's
  head counts by its height over its bed against the zone's water over its node's invert) and `aquifer_ground`
  (each column's ground; off the beds a cell's head counts by its depth under the ground against the zone's water
  under its surface). Before, the exchange was spread by area, and the Kenney Fort run stopped on days 152, 484, 1910
  and 2855 as thin Trinity cells dried under it. Without the files each cell's head counts as it is; sites without
  aquifers are unchanged.
- **A site's precipitation as its subcatchments got it.** SWMM's system rainfall is one running sum and rounds each
  day's water once large; the site now books the subcatchments' sum and puts the system total's rounding in SWMM's
  residual. The golden references move by up to 7e-12 m3 (eight site examples).
- **A site's rain pair allows for SWMM's own rounding**: `precipitation:rounding`, (a day of wet steps + 24 per gage +
  2) x machine epsilon x the subcatchments' running totals, the bound on the daily `rain:set` = `precipitation`
  pair (about 6e-4 m3 a day on a 292 km2 site by year eight).
- **Sites over several coupled MODFLOW 6 models**: the heads under a site, and the check of river, drain and GHB cells
  under its aquifers, read every model, not the first alone. A site's recharge cells under an array recharge package
  without FIXED_CELL are checked by column at start-up and cell by cell once the period is read.
- SWMM's run too short: the refusal now gives both lengths to the second.

## 0.52.0 (2026-12-16)

- **On-site plants serving their campus first** (docs/power-and-grid.md, Gas, "On-site plants serving their campus";
  asked Dec 16, 2026 by the Saline-Raisin study for S4, the campus on its own simple-cycle gas turbines with the grid
  as backup). A plant user with `serves = "<campus>"` serves that demand user's MW each hour up to its capacity that
  hour (the generator's `p_nom` and `p_max_pu`, and the plant's availability); the grid carries the residual, and all
  of it while the unit is out. The unit sells nothing to the grid unless `serves = {user = "...", export = true}`,
  which offers only its spare capacity. Its plant user is given what it served as its dispatch, so its fuel, water and
  species (and an `[aermod]` source on it) follow. New daily pairs: the campus's electricity is its plants' served MWh
  plus what it drew from the grid, and the plant's generation is served plus exported. A campus's own unit
  (under `[grid] onsite`, run by a plant user) may sit at a bus that isn't a basin bus, and its generation is the
  basin's; any other plant user is still refused there. Runs without `serves` or such a unit are unchanged.

## 0.51.0 (2026-12-16)

- **AERMOD: grid generators as sources** (docs/design/aermod-slot.md, "Grid generators as sources"; decision 3's
  deferred part, asked Dec 15, 2026 by the Saline-Raisin study, whose base question is on-site against off-site
  power). An `[aermod.sources]` entry may be `{generator = "...", share = ...}`, a generator of `[grid]`'s network that
  no plant user is mapped to: each hour it emits its fuel that hour (its dispatch over the network's efficiency) at its
  rate in `[grid] emission_rates` [A], the same arithmetic the grid books its tonnes with, and `air:<sp>:emitted` is
  paired with the plant users' and generators' booked tonnes together. So a campus on grid power can carry its air at
  the grid's plants (Monroe's coal units on the study's MISO network, `tests/test_aermod_monroe.py`) beside a campus
  with its own plant. Plant-user sources and every run without a generator source are unchanged.
- **AERMOD with on-site gas beside HEC-HMS and HEC-RAS**: `examples/hec/hms_ras_gas.toml` (GasPlantBmi under `[grid]
  onsite` as AERMOD's source, its blowdown to HEC-RAS) and its test; every pair closes.

- **A scheduled plant user** (docs/power-and-grid.md, Scheduled plants; asked Dec 15, 2026 by the Saline-Raisin
  study for the campus's 14 emergency generators and diesel fire pump, EGLE PTI0000135). A user with a bus and a
  `[users.schedule]` (units and their MW, weekly windows and dated events [A]) runs on that schedule, not by dispatch:
  what it makes nets from its bus's load (`grid:load:users:gross` = `grid:load:users` + its electricity), and its
  electricity, fuel, heat and emissions are booked as a plant's (`grid:scheduled:<s>:asked` = made + `not_made`,
  tonnes by species), kept by the hour and by unit, written to `grid_scheduled.csv` and carried by restarts. Built for
  waterledger-models' `EmergencyDieselBmi` (3.34.0). Every run without a schedule is unchanged.
- **AERMOD: a stack a unit of a scheduled plant** (docs/design/aermod-slot.md, Unit sources): `{user = "...", unit =
  "..."}`, each unit's share of its group's MW each hour; AERMOD's emitted pairs with the plant's booked tonnes. With
  `examples/hec/hms_ras_air.toml`, the diesels' stacks beside HEC-HMS and HEC-RAS, and its test.

## 0.50.0 (2026-12-15)

- **HEC-RAS's heat split counted a lateral's lag twice** (docs/design/hec-slots.md, "The laterals' lag"; found by
  the Saline-Raisin study, whose 99-day S0 and S1 stopped on Jul 31, 2025, a storm's first day, with
  `ras:heat:residual_excess` 845 and 823). HEC-RAS 7.0.1's water quality engine takes a lateral over several cells
  from the hydraulics' rows, and a window's first row is the window before's last, so a lateral that steps up at
  midnight reaches the engine over the first output interval while the hydraulics' volumes take it at once; what the
  lateral lacks is the engine's continuity error, filled at the cells' temperature. The heat in counted the
  lateral's whole water at its own temperature and the water error's heat counted the lag again. Now
  `ras:heat:lateral_lag` takes the lag's heat out (an inflow at its own temperature, a withdrawal at its cells'): its
  water is the engine's summary's (`ras:wq:lateral_lag`: the `.bc##`'s lateral water less the summary's), shared
  among the laterals whose hydraulics' rows differ from their `.bc##` (`ras:wq:lateral_lag_rows`, reported); and the
  error's lag part is at those laterals' own cells. Jul 31's residual: 40,199 m3 C (0.766% of the heat in) to -637
  (-0.012%). The model's inputs and state are unchanged; `hecras_heat_budget.csv` gains two
  columns at its end. `HEAT_RESIDUAL` is unchanged. Tests: a rising lateral on a box under both transports, the
  lag's terms, and the laterals as the engine takes them.

- **Fixed: `[rivers]` stopped on a river package with MAXBOUND past its entries** (found by the Little River
  study, Dec 14, 2026: the Edwards GAM's river package says MAXBOUND 4,117 for its 853 rivers). MODFLOW 6 holds a
  package's arrays at MAXBOUND's length; `[rivers]` read RBOT and STAGE at that length and matched them against
  the map's entries, so the first day failed with an IndexError. It now reads each entry's values (as the exchange
  already did) and sets the stages entry by entry. The several-models rivers test runs with 5 spare slots too
  (`existing.build(spare_bounds=...)`).

- **Changed: stream temperature's travel time at the day's inflow** (`Coefficients.travel_flow`, default `"day"`;
  Andrew, Dec 12, 2026, on a reviewer's point; #113). `reach_heat_balance` took each reach's travel time from a
  Manning velocity at the Fuller and Peck peak rate, as SWAT+'s `ch_temp` does; that rate is up to 3.7 times the
  day's flow on a 1 km2 headwater (1.7x at 100 km2, 1.3x at 1,000 km2), so water passed through too soon and a
  reach's temperature moved too little toward the equilibrium. It now takes the day's inflow; `travel_flow =
  "peak"` keeps SWAT+'s basis (`pk_rto`). Stream temperatures change, most on headwater reaches, and so can when
  `temperature_dry_mode` and `temperature_curtailment` act: results from this module need rerunning. The
  reference runs are unchanged (none of their examples computes stream temperature).

## 0.49.0 (2026-12-15)

- **A return's part to a HEC-RAS lateral, at its own temperature** (design 0028, B1; docs/design.md, Returns by
  destination; asked Dec 14, 2026, for the Saline-Raisin study: Andrew's decision that the campus's air-handler
  condensate goes back through the site's stormwater path, basin 2C's outlet, and its staff water through the
  sanitary Outfall 001, two laterals). `stream_return` may now be `ras:<lateral>` as well as a SWAT+ point source or
  an `outfall:`. A part whose component reports its own temperature (`water_user_<dest>_return_water__temperature`,
  or `variables.<dest>_temperature`) carries its water at it on its route, held overnight at the share delivered as its
  water is; the return's route carries the rest of the return's heat. The routes together carry the return's heat
  once, so the grid's sensible tie (the whole return above the intake) is unchanged. waterledger-models 3.33's
  `CoolingWaterBmi` reports such parts with `returns = {condensate: stream}`. Without a part temperature every route
  is at the return's mean, as before, to the bit. Tests: a `ras:` stream part read and the other parts' routes still
  refused; a part's heat through the user interface; a part at its own heat the same day and held overnight, the
  routes together the return's heat; a restart to the bit; and, with waterledger-models 3.33, a dry campus at a
  `[grid]` bus with its condensate on its own route, its heat tie closed every day.
- **waterledger-models 3.33.0 is the floor** (`users` extra and the dev group; was 3.32.0): 3.33.0's `CoolingWaterBmi` reports
  its return by destination (`returns`), each part at its own temperature (waterledger #66).

## 0.48.0 (2026-12-14)

- **A HEC-HMS outlet split among routes by shares** (`[hechms] outlets = {"J-AUS" = {"ras:d1" = 0.25, "ras:d2" =
  0.75}}`; docs/design/hec-slots.md, "An outlet split by shares"; asked by the Saline-Raisin study, whose HEC-RAS plan
  spreads the land's inflow over 16 diffuse laterals by drainage area). Shares above 0, summing to 1 within 1e-9;
  with `subdaily`, every route a `ras:` boundary. Each route but the last takes the day's volume times its share and
  the last what they leave, so the parts are the outlet's water (`hms:outlet:<e>:to:<route>`, paired;
  `:split_residual` held to zero); with `subdaily` each route gets HEC-HMS's points times its share. Each part takes
  its boundary's own water temperature where no heat is stated. HEC-HMS runs as unsplit (tested: its outlet to the
  bit, the parts sum to the unsplit route's water bit for bit, a restart byte for byte; `saline_hms_split.toml`).

## 0.47.0 (2026-12-14)

- **waterledger-models 3.32.0 is the floor** (`users` extra and the dev group; was 3.11). 3.32.0 closes the campus
  heat tie at a grid bus: 3.31.0's `water_user__sensible_heat_to_water_power` counted only the cooling's blowdown,
  while Basin Ledger's grid ties it to the whole return's heat above the intake (staff water and condensate
  included), so a CoolingWaterBmi user at a `[grid]` bus stopped on day 0 in every design (found by the
  Saline-Raisin study's linked run; waterledger #64). With the floor, a study can't pair this release with 3.31.0.
- **HEC-HMS's ET gages from a daily reference ET series** (`[hechms] et`; docs/design/hec-slots.md, "ET gages"; asked
  by the Saline-Raisin study, whose met model reads gridMET reference ET through Specified ET gages and which 0.45.0
  refused at load). A met model with `Evapotranspiration Method: Specified ET` is now taken: every ET gage its
  subbasins read is given in `et`, each from a daily CSV in the layout a user's `reference_et` reads (`date`, a
  column per place, mm a day): `{file, column}`, or the file alone for the column named as the gage. Each day's value
  goes into the gage as `v / 24` mm in each hour (period-cumulative, at each hour's end), as a study writes its own
  gages from a daily series. Refused: a gage the met model reads and `et` doesn't give (or the other way), a
  subbasin with other than one ET gage, an ET gage not of type Evapotranspiration, a run day missing from the CSV,
  and `forcing:<place>` (a `[forcing]` place has no reference ET column). Booked each day: each subbasin's gage day
  (`hms:et:<subbasin>:set`), times its canopy's crop coefficient (`:crop`), paired with HEC-HMS's potential ET
  (`:taken`). On the new example (`examples/hec/hms_et.toml`, staged by `examples/hec/build.py`), the series HEC-HMS
  reads and the outlet's flow at each day's end are HEC-HMS's own unbroken native run's to the bit, and a save and
  restart is the unbroken run byte for byte (tests/test_hec.py). `forcing.daily_reference_et` reads a reference ET
  column as the file holds it; users' `reference_et` reads through the same code, unchanged.

## 0.46.0 (2026-12-14)

- **Water put on a site's subcatchments** (`[[sites.watering]]`, `coupling/swmm.py`; docs/design.md, Water put on a
  site's subcatchments; asked Dec 14, 2026, for the Little River study's towns' lawns, reclaimed water, leaks and
  unsewered indoor water). A group names some of a site's subcatchments (one depth over them by area, or each its
  share) and a file of its dated volumes, m3: a day's, over the group's `hours`, or an hour's. Each watered
  subcatchment goes onto a gage of its own in the run's copy of the .inp, carrying its gage's rain from the run's
  forcing plus its water as a depth on SWMM's own area, so SWMM ponds, evaporates, infiltrates and runs it off as it
  does rain there. Booked each day: each group's `from_outside` (the file's water, from outside the basin) = its
  `set`; the site's `watering`, an inflow of its own in its balance, = `watering:swmm`, what SWMM put on the watered
  subcatchments beyond their rain; and `precipitation` stays the forcing's rain, so `rain:set` and the rain beside
  SWAT+ are compared as before. A site without groups books as before, to the byte. A restart keeps the warm-up's
  water. Refused: an unknown subcatchment, a site keeping its .inp's own rain, a site with snow ([TEMPERATURE]), and
  water from a user's or water system's delivery (`land:<site>:<group>`), which needs epaswmm-bmi to put water on a
  subcatchment during the run exactly: its gage rain set through the BMI lost 15% of the first watered hour and an
  outfall's runon 5.8% of the water on the synthetic campus (docs/requests.md, epaswmm-bmi 1). Example
  `examples/synthetic/site_watering.toml`; tests `tests/test_site_watering.py`.

- **Fixed: streams in several groundwater models stopped on the first day** (found by the Little River study's first
  coupled run, Dec 14, 2026). Since `[rivers] exchange_in_stage` (b6352c5) the driver calls the exchange's
  `limit(available, today)`; `StreamExchanges`, the exchange over several models, still took one argument,
  so any run with an exchange map naming more than one model failed with a TypeError. It now takes `today`
  and refuses `exchange_in_stage = "today"` with several models (one model's stages, not yet split by model).
  The test calls it as the driver does.
- **Fixed: a river stage at its bottom in a model in feet** (the same run, the Trinity's rivers). The supply limit
  lowers a stage to the river's bottom in meters; converted back to feet it came out a roundoff under the bottom, and
  MODFLOW 6 stopped (RIVER STAGE IS LESS THAN RIVER BOTTOM). `Modflow6.set` now holds a stage that is under its
  bottom only by roundoff (1e-9 of the bottom) at the bottom; a stage truly under it still goes to MODFLOW 6.
- **Fixed: a package left as the model's whose entries grow** (the same run: the Northern Trinity GAM adds wells
  in later stress periods). The groundwater accounts kept each package's first-day mask of coupled entries, and a
  well package that grew stopped the run with an IndexError. The new entries are the model's too, booked with the
  rest; a package a link sets must keep its first day's entries, and says so if it doesn't.
- **Fixed: the SWAT+ project's own point sources were turned off** (the same study: its 13 sewer plants, 1.35
  m3/s, vanished from the coupled run). The router set every recall object's flow through the BMI each day, zero
  where no route named it, overwriting the project's records; and adding point sources replaced the project's
  recall.con and recall.rec. Now only the point sources Basin Ledger adds are set (by index), the project's own keep
  their records and come first in the files, a route can't name one, and a name Basin Ledger adds can't repeat
  one. `tests/test_own_point_sources.py`.

## 0.45.0 (2026-12-13)

- **SWAT2012's plant-ET curve number on SWAT+** (`[plant_et_cn]`, `coupling/plantcn.py`; docs/design.md, The
  plant-ET curve number; approved by Andrew Dec 13, 2026, for the Rappahannock study's seasonal runoff and base flow
  split). Off by default. With the section, every HRU's curve number is set each day through swatplus-bmi's settable
  daily curve number from SWAT2012's ICN = 1 retention, taken from its source (rev 681 and 692, identical):
  `S = S_prev + E0 exp(-cncoef S_prev / S_max) - P + Q_surf + Q_tile + Q_lat + W_perc` at each day's end
  (`subbasin.f` 283-284; the theory document's eq. 2:1.1.9 has the first three terms only), the day's curve number
  `25400 / (r + 254)` with `r` held to 3 mm and the frozen-soil adjustment with the run's `cn_froz` (`dailycn.f`
  80-86), S starting at 0.9 S_max (`curno.f` 94) and keeping its share of S_max when CN2 changes (`curno.f` 96).
  `cncoef` 1.0 [A] by default; `initial` (0.9) and `cap` (ICN = 2's bound, none by default) are settings. ICN = 1
  has no upper bound on S, as in SWAT2012. S is saved with a run; a restart from a state saved without the option
  starts S again, with a note. Frozen soil is layer 2 at the end of yesterday (SWAT2012 used today's). The rule moves
  no water: it sets the curve number SWAT+ splits the water reaching the soil with, and each HRU's balance closes as
  off's does (tested). A wetland or paddy HRU, where SWAT+ doesn't run `surface`, keeps its S. Needs swatplus-bmi
  0.24.0's settable curve number, S_max and effective precipitation: the floor is now swatplus-bmi 0.24.0, and the
  reference runs are recorded again on it. `[soil_hold]`'s `SoilHold` now keeps the day's held layers (`layers`).

## 0.44.0 (2026-12-12)

- **MODFLOW 6 alone on a coupled run's record** (`[modflow6_record]`, `basinledger mf6-alone`, `mf6_record.py`;
  docs/design/modflow6-record.md; asked by the Rappahannock study for a MODFLOW-only pre-calibration, Dec 12, 2026).
  A coupled run records what it feeds MODFLOW 6 each day, at the values in effect at convergence (a within-day
  callback's last word included): every address a link writes into libmf6, and every per-entry input of the standard
  boundary packages, each kept only on a day it changed, at float32 (default) or float64, in compressed chunks of a
  year that each stand on their own; with the workspace as built, the start state, the heads at each chunk's start,
  the coupled run's daily budget, observations and end heads, and a manifest (versions, libmf6's checksum, dates,
  units, every variable's source, the days a callback moved an input). `run_alone` (and `mf6-alone`) runs MODFLOW 6
  alone from it over all or part of the days, after an `edit(ws)` of the workspace, with `on_day` for a recorded
  input; it returns the heads, each day's budget (closure held within 1e-6) and the observations, and names what it
  can't carry: the surface model's answer to a changed aquifer (a stream's depth and so its stage, the soil's uptake,
  the riparian demand, supply-capped pumping). From a float64 record it is the coupled run bit for bit on the examples
  whose links set inputs before the solve, and within the solver's closure after the exchange's stage limit first
  moves a stage inside a solve; `--check` compares any record. `weekly=True` (`--weekly`) is a surrogate, labelled so:
  7-day steps inside each stress period from the record's means, every input's volume kept (recharge, pumping, ET
  demand), daily extremes approximated. `Modflow6` gains `hooks` (told before a day is prepared, before the solve,
  after it) and `library`.
- **Saving and restarting with HEC-HMS and HEC-RAS** (docs/design/hec-slots.md, "Saving and restarting"; Andrew's
  decisions 3.1 to 3.3, Dec 12, 2026). `Basin.save` and `restart=` take `[hechms]` and `[hecras]`: each wrapper's own
  saved run (hecras-bmi 0.10 and hechms-bmi 0.3 `save_state`), what each slot carries between days (kept exactly), and
  the HEC-RAS output files, carried on. A restart is Basin Ledger's unbroken run byte for byte: tested on Saline's
  baseline, dewatering, intake and HEC-HMS's hours into RAS, with either cell length, and continued on a plan and
  control ending later. Refused: a restart with other HEC slots than the saved run's, or settings that write other
  files.
- **The `.bc##`'s weather over the plan's whole simulation**, as far as the forcing covers it, not only the run's days:
  the `.bc##` is the same whatever the run's length (hecras-bmi's `load_state` compares it). A run shorter than its
  plan now reads the forcing's weather where the water quality engine reaches past its last window, not a held value;
  the Saline examples run their plan's 99 days and are unchanged.
- `examples/hec/saline/build.py --end` and `build_hms.py --end`: Saline's plan and HEC-HMS control ending earlier,
  for the restart tests.

## 0.43.0 (2026-12-12)

- **HEC-HMS's hydrograph into HEC-RAS** (`[hechms] subdaily = ["<outlet>"]`; docs/design/hec-slots.md, "HEC-HMS's
  hydrograph into HEC-RAS"; Andrew's decisions 1.1 to 1.3, Dec 12, 2026). An outlet listed hands its `ras:` boundary
  HEC-HMS's own `FLOW` points over the day (the control's interval, unresampled; hechms-bmi 0.3 `series`) through
  hecras-bmi 0.10's `set_series`, instead of the day's volume at a constant rate. A run whose plan's output interval
  doesn't divide HEC-HMS's is refused, as is an outlet into a boundary users draw from. The route books requested =
  delivered (HEC-RAS's trapezoid of the points) + rounding (the `.b##`'s eight characters, bounded) + shape (HEC-HMS's
  volume less the trapezoid of its points, bounded at 1e-9 of the day's volume; HEC-HMS is never rescaled). Heat
  stated on the route is mixed at each point, the rest of the water at the boundary's own temperature then; with none
  stated the boundary keeps its own series. Heat is booked on the engine's steps: sent = taken + rounding (bounded)
  + mix (the mix's being linear between points, reported). Points go to `hecras_boundaries_subdaily.csv`.
- **`[hecras.temperature] cell_length`** (`"engine"`, the default, or `"channel"`; hecras-bmi 0.7 and later; Andrew's
  decision, Dec 12, 2026): HEC-RAS 7.0.1's own cell length (its cross sections' `ZSTRT`) byte-matched by default,
  each cell's channel length as an opt in. The Saline examples set `"channel"`, the study's choice. On Saline's
  baseline it cuts the water quality engine's water error from at most 14.9% of a day's water in to 0.82%, and the
  heat split's residual from 3.67e-3 of a day's heat in to 2.35e-3; Maple Rd's daily mean temperature moves by -0.97 to
  +0.81 C.
- Floors: hecras-bmi 0.10 and hechms-bmi 0.3.
- Examples `examples/hec/saline_hms.toml` and `saline_hms_dewatering.toml`: the Saline-Raisin study's headwater
  subbasin HW in HEC-HMS, cut at HEC-RAS's upstream end (its area cut to 38.6 km2 [A]; Monthly Evaporation from the
  study's mean reference ET [A]; spun up from 2021 by `saline/build_hms.py`), its hourly outflow into the top of the
  reach. Over 99 days against the daily path: HEC-HMS's outflow bit-identical, `:shape` at most 7.3e-12 m3 a day; in
  the Jul 30 to Aug 1 storm the top's hours run 0.080 to 0.176 m3 s-1 against a constant 0.099 on Jul 30, day peaks
  0.026 m3 s-1 higher at Austin Rd and within 0.018 at Maple Rd; temperatures within 0.29 C hourly and 0.045 C as
  daily means.

## 0.42.0 (2026-12-12)

- **Withdrawals from HEC-RAS** (`[[users]] withdrawal = "ras:<name>"`; docs/design/hec-slots.md, "Withdrawals from
  RAS"; Andrew's decisions 2.1 and 2.2, Dec 12, 2026). A user draws from a point or uniform lateral as a negative
  flow, constant over the day (hecras-bmi 0.6.0 writes it into the `.b##` and the `.bc##`). Neither HEC-RAS nor its
  water quality engine caps it, so the slot does: at most `max_share` (default 0.5 [A]) of yesterday's mean flow at
  the section above the lateral, or that flow less `passby_m3s` (`[hecras] limits`); nothing on the first day, which
  has no yesterday [A] (docs/requests.md hecras-bmi 12). `route:ras:<name>:requested` = delivered + shortfall, the
  shortfall = limited + RAS's rounding of the rate (held to its bound); delivered is HEC-RAS's own volume through the
  lateral. The user's day is scaled by the share delivered and its return held overnight, as on a SWAT+ intake;
  `ras:withdrawn` is booked beside `ras:outflow`. With water temperature the water leaves at its cell's temperature
  on the engine's steps (`route:ras:<name>:heat_m3C`, `ras:heat:withdrawn`, part of `ras:heat:out`), and a component
  that reads its intake's temperature gets yesterday's daily mean in that cell [A]. Refused: an upstream end or a 2D
  line, a lateral water also goes into, a lateral over more than one water quality cell. After each day the run
  stops if a section's flow ran backwards, or a cell's flow ran backwards or its depth fell below 0.01 m [A] at any
  step. Series `withdrawal:ras:<name>` and `temperature:ras:<name>`.
- Example `examples/hec/saline_intake.toml`: a made-up 0.043 m3 s-1 intake on Saline's campus lateral [A]. Over 99
  days it delivers 93% of its ask (the limit binds on 38 days, the user scaled to 75% at the least); Maple Rd's water
  falls by 99.2% of what was taken (the rest in the reach's storage); 7.23e6 m3 C leaves with the water, and the heat
  split's residual stays at most 3.61e-3 of a day's heat in (the baseline's 3.67e-3). Maple Rd's daily mean moves by
  0.1 C at most.

## 0.41.0 (2026-12-12)

- **RAS's heat split** (`[hecras.temperature] budget = true`, the default; docs/design/hec-slots.md, "RAS's heat
  split"; Andrew's decisions 5.1 to 5.3, Dec 12, 2026). On hecras-bmi 0.6.0 the water quality engine writes its
  output at every step, its energy budget's heat terms and its water continuity summary (all output only). Each day
  the slot books, from the engine's own steps, in m3 C: the upstream end's heat (the summary's inflow at its
  boundary's temperature), each unrouted lateral's (its `.bc##` flow at its temperature), each outlet's (the flow out
  of the cell above it at that cell's temperature), all replacing 0.40's day volume times daily mean [A]; the change
  in stored heat (`ras:heat:stored_change`; NaN on the first day, whose start volume the engine doesn't write); the
  exchange with the air (`ras:heat:surface`, `q_net`, and its five parts, paired with it within single precision);
  the bed (zero: a plan with sediment temperature on is refused with the budget, docs/requests.md hecras-bmi 8); the
  heat the engine's water continuity error carries under `Non Conservative` transport (`ras:heat:water_error`, at the
  reach's volume-weighted temperature [A]; none under `Conservative`); and the residual (`ras:heat:residual` = in -
  out + surface + bed + water error - stored), held to 7.5e-3 of the day's heat in [A], twice Saline's largest day.
  The engine's own water is booked and closed against its cells' volumes (`ras:wq:water:*`). Outputs
  `hecras_heat_budget.csv` and `hecras_heat_flux.csv`; `hecras_temperature_subdaily.csv` keeps the `.bc##`'s output
  interval. `budget = false` keeps 0.40's books. One reach with one upstream end only (others are refused with the
  budget). The `hecras` extra needs hecras-bmi 0.6 or later; 0.6.0 is locked.
- **Found building it.** The design's sign for the surface term was wrong (heat through the surface is a gain:
  residual = in - out + surface - stored). The residual left after storage and surface (6.5% of a day's heat in on
  Saline's first days) was the engine's water continuity error carried at its cells' temperatures by its
  non-conservative transport; with that heat booked it falls to at most 3.7e-3. **HEC-RAS 7.0.1's water quality
  engine takes each cell's length as its cross section's `ZSTRT`** (found by hecras-bmi 0.6.0; an engine defect, open,
  Andrew's call; nothing works around it): its volumes and surface areas, and so its stored heat and surface
  exchange, are scaled by `ZSTRT` over the reach length (1.39 to 4.40 on Saline), its continuity error is up to 15%
  of a day's water, and its volumes don't close the hydraulics' `ras:reaches:remainder`. The books take the engine's
  numbers as hecras-bmi reports them; a corrected length would flow through with no change here.
- **On Saline, 99 days.** Baseline and dewatering: every hourly temperature, end state and outlet series
  bit-identical to 0.40.1's; the residual at most 3.67e-3 and 3.72e-3 of a day's heat in (median 7.2e-4 and 7.5e-4);
  heat in and out 5.6e-5 and 1.4e-4 above 0.40's books over the run; the surface a 1.75e7 m3 C gain (10% of heat
  in). With `Conservative` transport (decision 5.2's comparison run) the residual is at most 3.66e-3 without the
  water error's heat, and the temperatures differ from the study's `Non Conservative` by up to 2.78 C in an hour and
  1.65 C in a day's mean at Maple Rd (0.12 C mean over every hour and cell): the engine's water error goes into heat
  under one and temperature under the other. The study's `Non Conservative` stays.
- docs/requests.md: hecras-bmi 6 and 7 done in 0.6.0, 1 in part (the water quality engine's water, not the
  hydraulics'); new: 8 (the bed with sediment temperature on), 9 (the upstream boundary's temperature through the
  BMI; read from the binary output meanwhile), 10 (each upstream end's inflow, for several reaches), 11 (the `ZSTRT`
  cell length).

## 0.40.1 (2026-12-12)

- **The HEC-RAS slot on hecras-bmi 0.5.0** (released Dec 12, 2026), which converts the `.b##`'s flows at the file
  (cfs, in an SI plan too) and writes a lateral's flow into the water quality engine's `.bc##` itself (docs/requests.md
  4 and 5, done). The slot's own workarounds are gone: the cfs correction (`b_correction`), and its writing laterals
  into the `.bc##` through hecras-bmi's internals (`_set_laterals`). It keeps its checks: each routed lateral's day
  flow is checked in the engine's window `.bc##` against the flow hecras-bmi reports, and heat and water are held to
  their rounding every day (`rounding_bound` now holds what an eight-character cfs field can drop, tested against
  hecras-bmi's own field over flows of either sign). The `hecras` extra needs hecras-bmi 0.5 or later; 0.5.0 is
  locked. Results are unchanged: the Saline-Raisin baseline and dewatering, 99 days each, are bit-identical to
  0.40.0's at every hour and cell, and their ledgers agree to 2e-9 (docs/design/hec-slots.md).

## 0.40.0 (2026-12-12)

- **Water temperature through HEC-RAS 1D** (`[hecras.temperature]`; docs/design/hec-slots.md, designed and built Dec
  11): hecras-bmi runs HEC's water quality engine on each day's hydraulics. The energy budget's six met series per
  dataset are written hourly into the run's copy of the plan's `.bc##` from the run's one forcing, read back and
  checked; `[forcing]` takes four new columns for it (`shortwave` W m-2, `cloud` fraction, `wind` m s-1, `pressure`
  Pa), and `shade` takes a share of shortwave off per dataset [A]. A missing column or met dataset is refused, not
  filled. Each `ras:` route's water carries its stated heat (users' `return_temperature`, a site's `temperature`, a
  utility plant's `temperature`, now allowed on `ras:` routes; water with none stated at the boundary's own `.bc`
  series, its daily mean [A]), set as the boundary's temperature for the day; heat sent = taken + rounding, held to
  its bound, every day, and the engine's own `.bc` checked for the mix. RAS's heat in, out (each outlet's water at
  the day's mean temperature in the cell above it, onto its route) and remainder (storage and exchange with air and
  bed, not checked) are booked. Outputs: `hecras_temperature.csv` (each cell's state at each day's end),
  `hecras_temperature_subdaily.csv` (the engine's output interval, from `wq_series`) and `temperature:ras:<outlet>`.
  The `hecras` extra needs hecras-bmi 0.3 or later.
- **HEC-RAS's `.b##` holds flows in cfs in an SI plan** (found Dec 11): hecras-bmi 0.4.0 and earlier set and read them
  in the plan's units, 35.3147 times off in an SI plan. The slot corrects both for hecras-bmi below 0.5 (asked of
  hecras-bmi, docs/requests.md). U.S. customary plans (every earlier example) are unchanged. A routed boundary's
  rounding is now held to what its eight characters actually drop, with single precision's 2e-6.
- **HEC-RAS's water quality engine takes a lateral's inflow from the `.bc##`** (found Dec 11), not from the
  hydraulics, and hecras-bmi 0.4.0 writes a flow set through the BMI into the `.b##` only. The slot writes each
  routed lateral's day flow into the `.bc##` too and checks the engine's window for it (asked of hecras-bmi).
- Example `examples/hec/saline_baseline.toml` and `saline_dewatering.toml`: the Saline-Raisin study's HEC-RAS model
  (BSD-3), its weather as a `[forcing]` place, and its construction dewatering as a `ReportedUser` at 11 C.
## 0.39.1 (2026-12-11)

- `uv.lock` has hechms-bmi 0.2.3 (was 0.2.0) and hecras-bmi 0.4.0 (was 0.1.1). hechms-bmi 0.2.1 moves long series
  through a binary file (no stalled writes, no JVM out of memory on long reads), 0.2.2 adds `Engine.read(arrays=True)`
  and 0.2.3 accepts a state set back to its NaN before the first update; hecras-bmi 0.2.0 to 0.4.0 add 1D water
  temperature, each window's sub-daily series (`wq_series`, `keep_wq`) and `hecras-bmi-stage`. The `hechms` and
  `hecras` extras' minimums stay 0.2 and 0.1.1: the slots use nothing new yet. The HEC examples and tests run
  unchanged on the new versions.

## 0.39.0 (2026-12-11)

- **Intakes at low flow** (docs/design/flow-by-and-storage.md; for the Rappahannock study's Motts Run intake): a
  `flow_by` rule caps the routes under a permit at the forecast flow above the intake less a minimum (constant,
  monthly or a share of mean annual flow; junior routes after the senior and above their own minimum; dated
  variances); a system source's `fallback` takes what was held back and a reservoir intake's `floor` caps it; a
  `release` with `support` sizes a reservoir's release to the intake's shortfall, sent the same day
  (`timing = "same_day"` on the transfer, what the reservoir couldn't give owed and asked again). Every rule is booked
  daily and closed by the ledger's pairs; restarts match bit for bit. `ReportedUser` reports unmet demand when
  limited.
- `pumped_storage` and `release` read the flow above the intakes on their channel (outflow plus what the places of
  use took), not the outflow after their own draw. Runs with a pump or a release on the same channel as its intake
  change.

## 0.38.0 (2026-12-11)

- **AERMOD in the run** (`[aermod]`; docs/design/aermod-slot.md, the minimal path; waterledger design 0029, tier 3):
  aermod-bmi 0.2 steps AERMOD's 24 hours each day after the grid, on the plant users' hourly emissions (the grid
  slot now keeps them by the hour), every AERMOD source mapped to a plant user by shares. The air balance each day:
  what AERMOD was given paired with what the grid booked, deposition onto the basin by subbasin from a receptor table,
  and never more than was emitted. AERMOD's surface file is checked against the run's `[forcing]` hour by hour (one
  weather). The fence's daily highest hour is a series, and a new rule, `air_quality`, holds a plant's availability
  the day after the fence was over a threshold. Stepped AERMOD gives the concentrations AERMOD alone gives on the same
  hourly emissions. Not yet: deposition into SWAT+, several pollutants, restarts. Example
  `examples/synthetic/grid_air.toml`.

- **HEC-HMS's snow and air temperature from the run's forcing** (`[hechms] temperature`; hechms-bmi 0.2 or later;
  docs/design/hec-slots.md, Dec 11). A met model reading air temperature from gages gets the run's hourly temperature
  in each, as it gets the rain, so temperature-index snow and Hamon ET run on the study's one weather; ET gages and
  met inputs the forcing has no column for are refused. A subbasin's snowpack (water equivalent and liquid water) is
  in its stores, and the pack closes every day on its own (`hms:snow:<subbasin>:change` = throughfall less the
  liquid water reaching the ground). Outputs `air:hms:<subbasin>`, `snow:hms:<subbasin>`. Example
  `examples/hec/hms_snow.toml`.

## 0.37.0 (2026-12-11)

- The HEC slots, a minimal path for review (docs/design/hec-slots.md): HEC-HMS through hechms-bmi (`[hechms]`,
  extra `hechms`) and HEC-RAS through hecras-bmi 0.1.1 or later (`[hecras]`, extra `hecras`), each a day at a
  time, in the surface model's place. Routes `hms:<source or diversion>` and `ras:<flow boundary>`; HEC-HMS's
  outlets onto routes, into HEC-RAS the same day; the run's forcing written hourly into HEC-HMS's gages; HEC-RAS's
  rounding booked and bounded. Not yet: MODFLOW 6 beside them, withdrawals from HEC-RAS, restarts. Example
  `examples/hec/` from HEC's samples.

- **A campus's externality on the grid and its gas** (`[grid] onsite`; docs/power-and-grid.md, Gas; waterledger
  design 0029, Route 1 round 3, Dec 10, 2026). A set of scenarios on an example with a `[grid]` now sets each case
  against the baseline on the grid as well as the water. With `tables/grid.csv`, every `grid:` and `fuel:` account
  is compared. With `tables/generators.csv`, each unit's electricity, fuel and emissions are compared, and a unit run by
  a plant user the case adds is marked `own`. `tables/externality.csv` and a section of `tables.md` split the change
  in two: what the campus's own units made, burned and emitted, and what the rest of the grid did differently
  because the campus was there. They also give the lines that moved: the users' load, electricity and gas not
  served, storage drawn, and what each fuel bus's links brought in and took out. The grid's plant users' water is in
  the use table in every case. Units listed under `[grid] onsite` run only when a plant user maps to them; otherwise
  they are held at zero, so the baseline doesn't run the campus's plant for the grid. A plant user that a case adds
  after the warm-up starts at the pause, where before it was refused. `examples/synthetic/grid_gas.toml`,
  `scenarios/campus_gas.toml` and `grid/gas.nc` (`build_network.py --gas`); `tests/test_campus_gas.py`.

- **Gas plants at links, and gas booked by its bus** (`[grid] electric_carriers`, `fuel_carriers`;
  docs/power-and-grid.md, Gas; waterledger design 0029, Route 1 round 2, Dec 10, 2026). A sector network in
  PyPSA-USA's layout runs through pypsa-bmi 0.2 (stores and link ports): gas plants are links from a state's gas bus
  to their electric bus, and a plant user maps to one with `generator = "..."` as to a generator. Its electricity,
  fuel and CO2 are read from the link's ports; its availability goes to `link__capacity_fraction`. A campus's own
  gas plant is a link on the same gas bus as the grid's plants and the heating, so they compete for its gas. The
  `grid:` balance is the electric buses' (`grid:links:in` and `out` for other carriers), and each fuel bus is booked
  as `fuel:<bus>:` (in and out by link carrier, load, unserved, stores) and closes every day. A network without fuel
  buses books as before. The `grid` extra needs pypsa-bmi 0.2 (released Dec 10, 2026).
  `examples/synthetic/grid/build_network.py` `add_gas`, `tests/test_grid_gas.py`.

- **The grid's air** (`[grid] emission_rates`; docs/power-and-grid.md; waterledger design 0029, decision 2's study path,
  Dec 9, 2026). Each generator's emissions by species, booked by carrier each day as `grid:<species>:<carrier>`
  (tonnes) and per generator in `grid_generators.csv` (`<species>_t`), so on-site generation and the grid plants a
  campus would draw on carry their own air in the same run. Rates are kg per MWh of fuel, by generator or by carrier
  (`grid.read_rates`), and a study builds them from its sources (eGRID's plants, AP-42). A plant user that reports its
  own emissions (waterledger-models' `GasPlantBmi`, `water_user_<species>__emission_rate`) is booked from them, scaled
  with its water as its fuel is. Without a table or a plant's own, nothing changes: CO2 is the carrier's as before,
  and the synthetic grid's ledger and generator file are the same to the byte. A pause saved before a species was
  booked carries on with it, its days rebuilt from the saved fuel, unless a plant user reports that species itself.
  `basinledger.testing.SyntheticPlantWithAir` stands in for a plant with its own air.

- `uv.lock` has waterledger-models 3.31.0 (was 3.25.0), the first release with HomeWellsBmi (wells as arrays),
  WastewaterLagoonBmi and ThermalPlantBmi, so CI runs their tests instead of skipping them. The `users` extra's
  minimum stays 3.11. Every reference is unchanged, compared strictly.

## 0.36.0 (2026-12-10)

- Observations of more kinds, for the forward model, the statistics and the PEST++ files: `log_flow` by day,
  `base_flow` by month (groundwater discharge to one coupled channel or all of them, from the ledger or the rivers;
  `base_flow_series`) and `et` by calendar year (SWAT+'s ET over its land and lakes, `swatplus_et`; the forward model
  asks SWAT+ for the daily files). A month or year is scored only whole. The gage's side of base flow by month:
  `monthly_base_flow` (Eckhardt's filter with the gage's recession constant, `recession_constant`).
- Weights balanced by family (`balance_weights`, on an observation table `balanced`, written back by
  `write_observations`): each family (flow with its log, base flow, heads, ET, or a study's own) makes a set share of
  the objective at the start, the objective kept; a family can be weighted by a nominal error instead of its starting
  misfit.
- PEST++ IES's ensembles: `read_ensemble`, `median_member` (on log10 where log-transformed), `validate_member` (the
  pick run over the whole period and scored by period, `statistics_by_period`), `restart` (from an iteration, a
  lambda 100 times PEST++'s own, `restart_files` for control files written elsewhere). `write_pest_files` now starts
  with lambda tests on a subset spread over the objective and automatic adaptive localization (`IES_OPTIONS`;
  `options` changes them). `read_parameters` puts a value PEST++ wrote a hair past a bound on it (`on_bounds`).
- `basinledger diagnose MASTER CASE parameters.csv` (`calibration.diagnose`): each IES iteration's parameters pinned
  at a bound, spreads collapsed against the prior's, and an ensemble collapsed onto one point, with the objective's
  spread; exit code 1 when the last iteration has any.
- Scenarios across an ensemble as paired differences (`ensemble.py`: `members_from_ensemble`, `run_ensemble`,
  `paired_summary`): every realization's own warm-up and cases, in its own process, each case less the base case of
  the same realization. `scenarios.warm_up` and `run_case` take a parameter set.
- Independent checks before calibration for any U.S. basin (`independent.py`, extra `checks`): annual ET against USGS
  SSEBop (`ssebop_basin_mean`, `ssebop_series`, `et_check`), and a boundary's outside heads against USGS's national
  water table, Zell and Sanford 2020 (`water_table_depth`, `boundary_check`), by side of the basin. Downloads go to a
  cache and are fetched only when asked.
- Reproduction between versions, a seventh testing tier: `basinledger compare OLD NEW` (`reproduce.py`) compares two
  runs' `series.csv` and `ledger.csv` column by column, bit for bit, with exit code 1 on any difference.
- docs/calibration-guide.md: calibrating coupled SWAT+ and MODFLOW 6 in stages (SWAT+ alone, MODFLOW 6 one way under
  SWAT+'s recharge, then jointly), why, the checks before calibrating and the functions for each step.

## 0.35.0 (2026-12-09)

- `[riparian_et] leaf_on` (docs/design.md, "Leaf on"; added Dec 7, 2026, for the Rappahannock study): twelve monthly
  factors, 0 to 1, January first, on the strip's daily rate, since a dormant HRU's unmet demand (PET - ET) is largest
  in winter, when riparian trees are bare (the Rappahannock's drain-cell test took 68% of its water November-April).
  Unset, every factor is 1 and a run is unchanged. `summary.json`'s `riparian_et` block gives the factors.
- `[swatplus] channel_surface` (`"swat"`, stock, or `"land"`), passed to swatplus-bmi's start file as `routing_fix` is
  (docs/design.md, "The channel surface passed through to swatplus-bmi"): `"land"` puts no rain or evaporation on
  SWAT+'s channels, whose footprint the HRUs already count (swatplus-bmi's patch 0006). Unset changes nothing; refused
  on a swatplus-bmi without it; kept in a saved state, and a restart that says otherwise is refused.
- SWAT+'s channels' own books (`[checks] channel_water`, on by default; `channels.py`; docs/design.md, "SWAT+'s
  channels' own books"): each channel's day closes from what swatplus-bmi reports of it, inflow + rain = outflow +
  evaporation + transmission loss + groundwater loss + outflow taken + diversions + irrigation + the gain in channel
  and floodplain storage, to 1e-3 m3 + 2,048 float32 roundoffs (1.22e-4) of the channel's gross [A], since SWAT+ rounds
  each routing substep in 4-byte reals (1e-5 stopped the Rappahannock on rounding). A day that doesn't close stops the run
  (`ChannelWaterError`), naming the date, the channels and what each made; `"warn"` books it and goes on; `"off"` is
  said and warned. The network's day is in the ledger (`channels:water:*`), each channel's run in
  `outputs/channel_water.csv`. Rain and evaporation come from SWAT+'s daily channel record (`channel_sd:precip`,
  `channel_sd:evap`), so with the books on `print.prt`'s `nyskip` is set to 0 in the run's copy (only what SWAT+
  prints changes). Needs three swatplus-bmi reads (SWAT+'s own transmission loss, floodplain storage, diversions:
  docs/requests.md, swatplus-bmi request 10; released in swatplus-bmi 0.23.0, now the floor); without them (an older
  swatplus-bmi installed by hand) a run warns at start-up, naming them, and keeps no channel books. Found by the Rappahannock study: water its channels
  took in that no link sent, which is SWAT+'s rain on the channels, added after the inflow it reports.

- `examples/synthetic/lagoon_town.toml` states `[run] utc_offset = 9`, as the other Osu_1hru examples do: since 0.34.0
  a user on SWAT+'s station's hourly weather needs it, so `test_waterledger_models_lagoon` stopped at start-up on a
  waterledger-models with WastewaterLagoonBmi (not yet on PyPI, so CI skipped it).
- **The exchange on its own day** (`[exchange] timing = "same_day"`; docs/design.md, "The exchange on its own day";
  asked Dec 9, 2026, from the Dowagiac study's coupled test M). MODFLOW 6's exchange for a day reached SWAT+'s
  channels the next day, so a storm's loss to bank storage came off the day after the storm: in test M Sumnerville ran
  21.2, 5.5, 9.3 m3/s on Oct 2-4, 2014 against the gage's 13.3, 18.5, 18.0. With "same_day" SWAT+'s day runs twice. A
  probe (a fork of the run's SWAT+ made once at the start, given the exchange a day late) runs first, and MODFLOW 6
  takes its day from it, with the stage holding the day's own exchange (`[rivers] exchange_in_stage = "today"`,
  needed). Then the run's SWAT+ runs the day with MODFLOW 6's exchange for it, less what each channel owes. SWAT+'s
  land is checked to be the same in both every day (`ProbeDiverged` otherwise), and a place of use's water from a
  channel is booked from the run's day. The link closes every day: only a loss a channel couldn't supply is in
  transit, given the next day. A restart saves the probe too, so it matches the unbroken run to the bit. A restart
  across a change of timing is refused. Costs SWAT+'s day twice and its memory twice. Refused with `[kettles]`,
  `[[lakes]]`, `[salt]`, `[transport]` and MODFLOW 6's own steps. The default, "next_day", is as before. In test M
  (WY2014-15, one core) Sumnerville went from NSE 0.21 to 0.29 and log NSE 0.11 to 0.38, M-51 from 0.23 to 0.28 and
  0.24 to 0.42; Oct 2-4, 2014 ran 17.6, 8.9, 9.4 m3/s; every day closed and the run took 52 minutes, as before.
  `tests/test_same_day.py`.

- **A site's own aquifers beside MODFLOW 6** (`[[sites]] aquifer_leakance`; docs/design.md, "A site's own aquifers";
  asked Dec 9, 2026, for the Little River study). A SWMM site may keep its aquifers ([GROUNDWATER]) as the shallow
  zone over MODFLOW 6, as SWAT+'s soil sits over it, instead of handing MODFLOW 6 all its infiltration. Each day each
  subcatchment's aquifer is given MODFLOW 6's water table under it (on its recharge map's cells). SWMM computes the
  exchange as leakance x (its water table - that head) at every runoff step, both ways, through epaswmm-bmi 0.4.0's
  aquifer inputs. What it booked goes to the cells as the site's recharge, negative where water came up. The site's
  balance takes the aquifers in (`aquifer_evaporation`, `deep_percolation`, `aquifer_storage_change`,
  `between_aquifer_and_drainage`, `aquifer_residual`). RIV, DRN and GHB cells under a site's aquifers are refused, and
  a restart replays the heads to the byte. Linux and macOS only, as epaswmm-bmi's aquifer hooks are: on Windows a site
  with aquifers is refused at start-up, and the tests skip.
- **An outfall onto MODFLOW 6's recharge** (`outfalls = {RX01 = "recharge"}`). Its water goes to the cells the site's
  recharge map gives it, with the site's recharge: a creek bed's losses on a losing reach, as a rated outlet to its
  own outfall.
- **A warm start with new parameters** (`Basin(..., restart=folder, restart_parameters="own")`, `--restart-parameters
  own`; docs/design.md, A warm start with new parameters). A restart with SWAT+'s parameters this run's own, through
  swatplus-bmi's `load_state(path, parameters="own")` (its PR 22, in 0.20.0); everything else carried on as in a
  restart. A prototype for the Virginia study's calibration trial; `"saved"`, the default, is the restart as before.

- **The stage with today's exchange** (`[rivers] exchange_in_stage = "today"`, `rating_exponent`; docs/design.md, "The
  stage with today's exchange"; asked Dec 8, 2026, from the Dowagiac study's coupled test J). With the stage set from
  SWAT+'s depth, that depth carries yesterday's exchange, so a reach that lost yesterday gains today and loses again
  tomorrow: in test J (WY2014-15) the domain's exchange turned on 658 of 728 days, and after the Oct 2, 2014 storm it
  ran -72.9, +62, -3.3, +40 m3/s on consecutive days. With "today", each channel's depth is found inside MODFLOW 6's
  day, after each converged outer iteration: its flow with the exchange it carried, its own and its upstream
  channels' by SWAT+'s routing within the day (none through a reservoir [A]), swapped for today's at the heads then,
  on SWAT+'s rating through the day's own depth and flow (depth ~ flow^0.6 [A]). Then the supply limit lowers from
  those stages, as before. Where today's exchange is yesterday's the stage is the same; the water handed across is
  unchanged (still a day late, and closing). The default, "yesterday", is the old stage. Each channel's depth is
  `exchange:<c>:stage_depth_m` in the ledger. One RIV exchange package, the [rivers] package, one groundwater model,
  and no `stage_floor` (yet). In test J with "today": the exchange turned on 250 of 728 days; after the storm it ran
  -42.6, +25.2, 18.6, 20.6 m3/s; Sumnerville's flow is half as rough; every day closed. MODFLOW 6 took about twice
  the outer iterations. `tests/test_stage_today.py`.

- A water system's plant outfall into a water user (docs/design.md, "A plant's outfall into a water user"; asked Dec
  5, 2026, for the Dowagiac study's lagoon towns): `outfall = "user:<name>"` hands the day's plant outflow (yesterday's
  sewer) to that user's component (`water_user_inflow_water__volume_flux`), in place of a stream. The user states no
  withdrawal (it reads `plant:<system>`) and steps after the plants' release; its component reports what it received
  as a new role, `inflow` (`water_user_water__inflow_volume_flux`), apart from its withdrawal, and the user's balance
  takes it in. `utility:<s>:outfall` = `user:<n>:inflow` = `user:<n>:inflow_taken` every day, and a restart feeds it
  the warm-up's inflow from the ledger. With transport the plant's mass is its intake
  (`water_user_inflow_water_<sp>__mass_concentration`; `utility:<s>:<sp>:outfall:kg` = `user:<n>:intake:<sp>:kg`),
  and a component that can't carry it is refused. Names agreed with waterledger-models' WastewaterLagoonBmi.
- A user's second return, to the ground (`ground_return = "ground:<name>"`): the part of its return its component
  reports as `water_user_water__ground_return_volume_flux` (a lagoon's or pond's seepage), with its mass
  (`water_user_ground_return_water_<sp>__mass_flux`); the rest goes to `return`. Booked as
  `user:<n>:return_to:<route>`. A user whose return is held overnight, `[salt]` on a point source, and replays with
  returns by destination (B1, below).
- `basinledger.testing:StubLagoon` and `examples/synthetic/lagoon_town.toml`: a stand-in lagoon until
  waterledger-models' lands.
- Users' weather from a SWAT+ station adds precipitation (`atmosphere_water__liquid_equivalent_precipitation_rate`,
  mm s-1), solar radiation (`land_surface_radiation~incoming~shortwave__energy_flux`, W m-2) and wind
  (`atmosphere_bottom_air_flow__speed`, m s-1), each the day's mean rate all day, for a component that takes them
  (the ponds and the lagoon); a `[forcing]` place adds precipitation. CoolingWaterBmi takes none of them, so a data
  center's run is unchanged; LakeCoolingBmi now gets the station's wind where it ran on its configured one.

- Reference ET as a user's input (design 0028, B0's remaining piece; docs/design.md, Water users): a user's
  `forcing` takes `reference_et`, a daily CSV (date, then a column per station, cell or place, mm a day: a study's
  pack's gridMET ETo) or `{file, column}`, with any weather source or alone, set on
  `atmosphere_bottom_air__reference_evapotranspiration_volume_flux` (m s-1) as the day's mean rate all day. Refused
  for a component that takes none, beside a constant input of it, with a run day missing, and beside a
  `[weather.change]` to temperature, solar radiation, humidity or wind. Tests `tests/test_reference_et.py`.
- Wholesale between water systems (design 0028, B16; docs/design.md, Water systems with customers): a source of
  `utility:<seller>` buys from another system's tap, by share or priority. The sale joins the seller's demand
  (`utility:<seller>:sales`, `:sale:<buyer>`), produced from its sources with its losses, and the buyer's source
  delivers what the seller delivered of it at the seller's share; both ends are paired, requested and delivered, and
  with transport the sale carries the seller's mixed water. Buyers plan before sellers and sellers settle first,
  whatever the config's order; a cycle of sales and a system buying from itself are refused. Was refused ("a source
  can't be another utility"). Tests `tests/test_wholesale.py`.
- A system's sewer split across plants (design 0028, B17; docs/design.md, Water systems with customers):
  `outfalls = [{route, share, effluent, temperature}, ...]` in place of `outfall`, shares constant, 12 monthly or
  dated (`outfall_shares`, a CSV). Each plant takes its share of yesterday's sewer at its own effluent and
  temperature; reuse takes from each in proportion to its outflow; `plant:<route>:outflow` = `outfall:<route>` +
  `plant:<route>:reuse`, summing to the system's. Point sources' loads and the salt read each plant's own. Scenarios
  may change a system's outfall to outfalls and back. Tests `tests/test_sewer_split.py`.
- A daily component's weather (design 0028, B0): a user whose component steps a day takes each weather input as the
  day's mean, not the 00:00 value (on a SWAT+ station's hourly curve, near the minimum), and, where it takes them, the day's
  maximum and minimum temperature (`atmosphere_bottom_air__max_of_temperature`, `__min_of_temperature`). Hourly
  components are unchanged. Tests in `tests/test_reference_et.py`.
- Inflow and infiltration by month or date (design 0028, B18; docs/design.md, Water systems with customers): a
  system's `infiltration` takes 12 monthly values (m3 s-1) or a dated CSV (`date,m3_s`, held to the next date) beside
  a constant. Tests `tests/test_infiltration.py`.
- A package's well entries set in one call (design 0028, B12): the router reads each WEL package's nodes once a day,
  writes its `Q` once (`Modflow6.set_wells`, `Models.set_wells`) and reads its simulated flows once, so a day costs
  the entries rather than their square; runs unchanged to the bit. Tests `tests/test_wells_at_once.py`.
- A `user:` route (design 0028, B2; docs/design.md, Routes): a user's `return = "user:<name>"` is that user's inflow
  the same day, as a system's outfall already feeds a lagoon; the fed user's withdrawal reads `user:<sender>`, one
  sender a user. Booked and paired at both ends (`return_to:user:<n>` = `inflow`), and with transport the sender's
  mass is the fed user's intake. Tests `tests/test_user_route.py`.
- A user with no return needs no route (design 0028, B13; docs/design.md, Routes): `return` left out (or
  placement's `return = "none"`) for a consumed-only user, in place of a dummy outfall; it reads as `none:<name>`,
  books no route, and a day with a return is refused. Tests `tests/test_no_return.py`.
- Wells as arrays (design 0028, B7; docs/design.md, Routes): a user whose component reports each well's withdrawal
  (`water_user_well_water__withdrawal_volume_flux`, one value a well; waterledger-models' HomeWellsBmi) gets each
  day each well's cell's head (`water_user_well_water__head`) and, with transport, its concentration, as arrays;
  each well's withdrawal and each home's septic (`water_user_well_water__ground_return_volume_flux`) go to their own
  cells' WEL entries, one set per package; the counts of wells short, dry and over a standard are booked. A user's
  `points` CSV gives the cells, in the component's order or by its well ids. A restart carries it by its
  `get_state`/`set_state`. `basinledger.testing:SyntheticHomeWells`. Tests `tests/test_well_points.py`, with one on
  the real component.
- Returns by destination (design 0028, B1; docs/design.md, Routes): beside `ground_return`, a user's `sewer_return`
  (`utility:`), `stream_return` (a point source or an outfall) and `land_return` (`land:`) send the parts of its
  return its component reports (`water_user_water__<dest>_return_volume_flux`), each with its mass
  (`water_user_<dest>_return_water_<sp>__mass_flux`), to their routes; the rest goes to `return`. Booked as
  `user:<n>:return_to:<route>` and `user:<n>:<sp>:kg_to:<route>`. Three refusals lifted: a ground return on a user
  whose return is held overnight (its parts held with it at the share delivered); `[salt]` at a point source a user
  with a ground return sends to (the salt reads the point source's part); a replay with a user a plant's outfall
  feeds (with transport, run again on the replay's effluent). `SyntheticUser` takes `parts`. Tests
  `tests/test_returns_by_destination.py`.
- A water system's demand from a component (design 0028, B3; docs/design.md, Water systems with customers):
  `[[utilities]] component` (with `config`, `forcing`, `inputs`, `variables`) steps a town's component each day
  before the systems plan; its classes, losses and returns by destination (sewer to the plant, ground to `ground_to`,
  land to `land_to`, the rest consumed) are the system's day, scaled by the share its sources delivered, while the
  chain keeps sources, users, sales, reuse, the hold and the routes. Users on its tap are asked at its loss share.
  A restriction's outdoor cut sets its `water_user_outdoor_water__restriction_fraction`; `customers_in_record` gives
  it the in-record users' withdrawal and return. Its unmet demand is booked as given, never added together: each
  class's in delivered water (`component:unmet_delivered:<class>`), its total in production
  (`component:unmet_production`). Transport and replays with one are refused.
  `basinledger.testing:SyntheticTown` stands in for SupplySystemBmi. Tests `tests/test_town_component.py`.
- A constrained user's standalone pass adds up its outdoor water too (design 0028, B20; docs/design.md, Scenarios of
  water users): a component reporting `water_user_outdoor_water__withdrawal_volume_flux` (m3 s-1, production terms)
  has it summed by the same whole record periods into `model_outdoor_totals`, written beside `model_totals` in
  `constrained.<ext>`, for a constrained mode that puts the difference from the record on outdoor water first; one
  that doesn't report it is written nothing more. `SyntheticUser` and `SyntheticTown` take `model_outdoor_totals`.
  Tests `tests/test_standalone_pass.py`, with one on waterledger-models' `SupplySystemBmi` where it is importable.
- Ground and land returns that leave the area (design 0028; docs/design.md, Returns by destination), asked for Little
  River's standalone chain check: a system component's `ground_to` and `land_to`, and a user's `ground_return` and
  `land_return`, may be `offsite:<name>`, booked as leaving (with its mass where transport runs) in any run, coupled
  or not, with no model behind it. A `ground:` or `land:` route still needs its model; in a coupled run offsite water
  never reaches the aquifer. Tests `tests/test_offsite_returns.py`.
- A constrained user's standalone pass (design 0028, B20; docs/design.md, Scenarios of water users): a user or a
  system's component whose config says `mode = "constrained"` with no `model_totals` is run alone in free mode over
  the run's own forcing at start-up, its withdrawal added up by whole record periods (`record_granularity`, default
  month), and starts from its config with those `model_totals` (`users/<name>/constrained.<ext>`). Refused: a phased
  user without totals, and a replay rerunning one. `SyntheticUser` and `SyntheticTown` take `mode` and
  `model_totals`. Tests `tests/test_standalone_pass.py`.
- A transfer from a well (design 0028, B9; docs/design.md, Operating rules): `[[transfers]] from = "well:<name>"`,
  a lake augmentation well into a reservoir's point source at the rate a rule sets (`lake_level`, B6); what it pumped
  (after MODFLOW 6's day) goes into `to` the next day, held overnight. Refused for now: with transport or salt, and
  with MODFLOW 6 at its own steps. Tests `tests/test_well_transfer.py`.
- More in the rules' state and the users' forcing (design 0028, B6; docs/design.md, Operating rules): `State.stage`
  (a `[[lakes]]` lake's stage at the end of yesterday, `LakeLink.stages`), `State.soil_water` and
  `State.soil_temperature` (an HRU's, from SWAT+, read once a day), and `State.date`. A `lake_level` rule runs a
  transfer to hold a lake's level in a band (`on_below`, `off_above`), with an optional rate, season and downstream
  vetoes. A user's `soil = {hrus = [...]}` or `{land = "<name>"}` sets `soil_water__depth`,
  `soil_water__field_capacity_depth` and `soil_top_layer__temperature` on its component, the weighted mean at the
  end of yesterday; such a user isn't rerun in a replay. Tests `tests/test_lake_and_soil.py`.
- Small users spread over the channels they draw on (design 0028, B14; docs/design.md, Routes; asked for the
  Rappahannock study's farm users): a place of use `{name, channels = [{channel, weight}, ...]}` is an intake
  `<name>_<i>` on each channel and its route a group, its request split by weight and its `requested`, `delivered`
  and `shortfall` the intakes' added up (`ExampleConfig.place_groups`). Refused for now: with transport or salt, as a
  transfer's source. `placement.land_hrus`: a `land:` route's HRUs from an area's crosswalk (a HUC-12) and land uses,
  weighted by area, written as `hru, weight`. Tests `tests/test_spread_intakes.py`.
- Water users' parameters in calibration (design 0028, B8; docs/design.md, Calibration): model `user`, target
  `<user>:<setting>` or `utility:<system>:<setting>`, a multiplier on a number (or each number of a list) in the
  user's or system's component config, or in a system's own `[[utilities]]` table (a customer class by its name,
  `customers.homes.demand`), written to the run's `users/<name>/calibrated.<ext>` before it starts. Refused: an
  unknown name, a target with no setting, a setting given twice or missing, a string or flag, a phase setting the
  same key. Until now such a parameter was accepted and did nothing. Tests `tests/test_user_parameters.py`.
- Delivered water back to the user (design 0028, B4; docs/design.md, Water users): a well route on a WEL package
  with `AUTO_FLOW_REDUCE`, or a multi-aquifer well, books `route:well:<name>:shortfall` and pairs `requested =
  delivered + shortfall` (any other well still pairs exactly); a component taking
  `water_user_water__delivered_volume_flux` (or `variables.delivered_input`) gets yesterday's delivered water, the
  day's mean (NaN on the first day), booked `user:<n>:delivered_back`: the delivered share for a user scaled by
  delivery, the pumped share on a reducing well, else its withdrawal. `Modflow6.flow_reduced`; the synthetic small
  aquifer's builder takes `auto_flow_reduce`; `SyntheticUser` takes `delivered_input = true`. Tests
  `tests/test_delivered_back.py`.
- Modes in a run's identity (design 0028, B11; docs/design.md, Scenarios of water users): each user's mode (replay,
  constrained or free, as its component's `get_mode` gives it; `utility:<name>` for a system's component) is kept in
  summary.json (`modes`). A case compared with a baseline that runs a user they share in another mode is refused, so
  a difference is never a change of mode; a user with no mode given, and a run from before modes were kept, are
  taken as they are. Tests `tests/test_modes.py`.

- **Soil held above freezing under snow** (`[soil_hold] temperature_c, snow_m`; docs/design.md, "Soil held above
  freezing under snow"; asked Dec 8, 2026, for the Dowagiac study). SWAT+ 62.0.1 lets soil layers freeze hard under
  snow (Dowagiac's layer 2 averaged -3 C in January-February), and a frozen layer neither percolates nor infiltrates.
  With the section, each day before SWAT+'s, Basin Ledger reads each HRU's snow and, only on days some HRU has more
  than `snow_m` of snow water (0.010 m [A]), the soil layers' temperatures; it sets the layers at or below
  `temperature_c` (0.1 C [A]) in those HRUs to it, through swatplus-bmi's settable soil temperature, and no others.
  A held layer stays held while the snow lasts: SWAT+ gives 0.1 back as 0.10000000149, and a rule on "colder than
  0.1" (the Clam's, swatplus-bmi's README example) lets it freeze every other day. On the synthetic example,
  2010-2023, the layer-days frozen under snow are 336 off, 121 with that rule and 3 with this one. It overrides
  SWAT+'s empirical soil temperature, with no heat accounted for; SWAT+ stays stock. Reported as
  `soil_hold:held_layers` and `soil_hold:snowy_hrus` in the ledger and `soil_hold` in `summary.json`. Off without
  the section: nothing is read or set, and runs are unchanged. `tests/test_soil_hold.py`.

## 0.34.0 (2026-12-08)

- **A losing reach's loss SWAT+ couldn't supply is owed, not left with the aquifer** (asked Dec 8, 2026, from the
  Dowagiac study's structure gates; docs/design.md, rule 4). MODFLOW 6 takes a channel's loss today, limited to
  today's flow, and SWAT+ supplies it tomorrow from tomorrow's flow; when that was smaller, the rest was booked as
  `exchange:<c>:shortfall` and MODFLOW 6 kept water no channel gave: on the Dowagiac study's uncalibrated
  calibration run (WY2014-2025) 548 million m3, 9.7% of what was due, on 1,282 channels; the Rappahannock study's
  "link shortfall in dry months". Now the unsupplied loss is owed (`exchange:<c>:owed`): carried into the channel's
  next due, and taken off the channel's water for the next day's supply limit (or SFR's inflow). The channel pays it
  from its flow, or gets that much less of a gain. On the run's last day `Basin.check_link` holds the link over the
  run: MODFLOW 6's exchange = SWAT+'s applied + in transit, and no debt piling up: what is owed at the end beyond
  each channel's largest day's loss (the lag's own transit: a reach that lost on its last day of flow) no more than
  `[exchange] owed_tolerance` (default 0.01) of the water the link exchanged. A run that fails raises
  `LinkNotClosed` (the command line writes the outputs first), and `summary.json` reports `exchange_link`. In the synthetic two-way
  example (three years, the limit on) the link missed by 76 m3 of 322 m3 of losses; it now closes to 1e-4 m3, and
  nothing is owed at the end. **Results change** wherever a reach was short: less loss to the aquifer the day after
  a short day, and less gain in SWAT+ until the debt is paid. The sum of `exchange:<c>:shortfall` over a run is no
  longer water lost (a debt carried is booked again each day it is short); the owed at the end is. A restart from a
  state saved before this change carries its earlier shortfalls into the check's residual. The ten references with
  a stream exchange are recorded again.

- **The run's clock** (Andrew, Dec 7, 2026: time matters only to get the physical world right; a coupled run's days
  are the calibration observations' days; docs/components-and-links.md, "The run's clock"). `[run] utc_offset` states
  the run's days in hours from UTC (-5 for a Michigan gage's local standard time); required with `[nextgen]` and for a
  user on SWAT+'s weather. **NextGen**: t-route's and CFE's hours, which are UTC, were added up into UTC days (in
  Michigan, from about 6 pm to 6 pm by the sun); they are now cut at the run's midnights, the hours before the first
  and a short last day left out. Users on NextGen's forcing took each UTC stamp as the run's hour and a value at the
  stamp as its hour's; they now take the stamps on the run's clock and each hour's mean of its two stamps. **SWAT+'s
  days to hours**: the temperature was a cosine with its minimum at 03:00 and maximum at 15:00 on the run's clock, and
  the relative humidity the day's all day, so the dew point rose and fell with the temperature (an afternoon wet bulb
  about 3-4 C high at 30/18 C and 65%); now the minimum is at sunrise and the maximum at 14:00 solar time at the
  station [A], on half cosines to the neighbouring days (Goudriaan and van Laar 1994), and the vapor pressure is held
  through the day. A user's hourly water on SWAT+'s weather changes: lower afternoon wet bulbs and fewer evaporating
  hours for hybrid and assist designs. **Components with a calendar**: a user whose time units name a start other than
  the run's first midnight is refused. The Plaster Creek examples state `utc_offset = -5`.

- The unsaturated zone through MODFLOW 6's UZF (docs/design.md, "The unsaturated zone through MODFLOW 6's UZF"; asked
  Dec 6, 2026, for the Dowagiac study; `coupling/uzf.py`): `[recharge.uzf]` names the model's UZF package, and on the
  cells with a UZF land entry SWAT+'s daily percolation, through the HRU-to-cell map, is set as UZF's infiltration
  (FINF) in place of recharge. The rest of the cells take recharge as before, through `[recharge.delay]` if it is set,
  so UZF and the delay mix cell by cell; `cells` writes the choice in the study's TOML and the start-up holds the model
  to it. Land cells may be chained (IVERTCON) to UZF cells below them, so the water table can sit in any layer. Refused
  at start-up, all listed at once: UZF's own ET, seepage, mover or area multiplier; a UZF cell without convertible
  storage, or with SY not equal to thts - thtr (`sy_tolerance`); a land cell off the recharge map, a UZFAREA not the
  cell's area, two land entries on one node; a steady period; and, not built yet, transport or salt (UZT is next), a
  replay, MODFLOW 6's own steps and several groundwater models. Booked as `recharge:to_uzf`, `recharge:to_rch`,
  `uzf:applied`, `:to_water_table`, `:storage_change`, `:rejected`, `:residual` and `:in_storage`; UZF's budget closes
  every day within `closure_rtol` (1e-6) of the larger of its gross flow and its water. Rejected infiltration is
  reported (the summary's `recharge_uzf`, the balance's `uzf_rejected`), not yet sent anywhere. Restarts carry the waves
  (`uzf.npz`), bit for bit, and refuse a change of the setting. A UZF package not named in `[recharge.uzf]` is still
  refused. Off unless set: without the section every run is as before.
- The mix of UZF and the delay as the Dowagiac plans it (Andrew, Dec 6, 2026): tested with UZF in a basin beside a
  ring of cells on `[recharge.delay]`'s store, each cell's recharge checked every day to go whole to one side of the
  seam, and with the ring switched to UZF from the cells file and the model's UZF package alone (a tau map may cover
  UZF's cells, unused there). The synthetic example's `build_uzf` and `write_uzf_cells` take the cells one by one.
- The percolation's mass through the unsaturated zone (docs/design.md, "Mass through the unsaturated zone: UZT, and
  the delay's store"; asked Dec 7, 2026, for the Dowagiac study's nitrate; `coupling/uzt.py`): `[recharge.uzf]` and
  `[recharge.delay]` now take `[transport]`. On UZF's cells each day's concentration of SWAT+'s recharge (its leached
  mass over its percolation, or the stated concentration) is set as UZT's infiltration concentration, so MODFLOW 6's
  UZT carries the mass down UZF's waves to the water table; each species' transport model needs a UZT package on the
  UZF package (`uzt` names it, `uzt` by default). On the delay's cells each species' mass goes through a store of its
  own beside the water's, emptied at the same rate, so the store is well mixed [A]; the recharge package's entries
  take the concentration of all their water. Booked as `transport:<sp>:recharge:to_uzt`, `:to_rch`,
  `transport:<sp>:uzt:applied`, `:to_water_table`, `:storage_change`, `:rejected`, `:residual`, `:in_storage` and
  `transport:<sp>:recharge:delay:released`, `:store_change`, `:in_store`; UZT's budget closes every day within
  `closure_rtol`, and `recharge:received` is the recharge package's and UZT's mass together. The summary gives each
  species' `recharge_uzt` and `recharge_delay`'s `mass`. Restarts carry UZT's concentrations (rows of the transport
  model's solution) and the mass stores, bit for bit. Refused at start-up: no UZT of that name, one on another flow
  package, a feature count not UZF's, a mover, a model not in meters; and `[salt]` with UZF or the delay, a replay with
  the delay and transport, and the transport's steady start with either. UZT has no sorption or decay, so soluble
  phosphorus is conservative above the water table [A]. The synthetic example `uzt.toml` (`build_uzf`'s `transport`).

## 0.33.0 (2026-12-05)

- The grid slot (`[grid]`, `basinledger[grid]`; docs/power-and-grid.md, round P3, approved by Andrew Dec 5, 2026, for
  the Little River study; `grid.py`): a PyPSA network dispatched a day at a time through pypsa-bmi (0.1.2 or later,
  for its `get_state` and `set_state`, which restarts use). Demand
  users at buses (`bus = "..."`) put their hourly electricity on the grid; plant users at generators
  (`generator = "..."`) take their generation from its dispatch, through one interface that waterledger-models'
  `GasPlantBmi` (on-site gas at a campus's bus) and `ThermalPlantBmi` (the existing fleet, unreleased) both fit. The
  maps are checked at start-up, and every generator at a basin bus must be mapped to a plant user or listed as using
  no water. Users step in two passes around the grid's window. The `grid:` accounts close the network's energy
  balance each day (generation + unserved + storage discharging = load + losses + storage charging) and tie it to
  the users' electricity and the plants' electricity made; the `heat:` accounts close each plant's fuel and each
  demand user's electricity on their heat, with latent heat tied to the water evaporated and sensible heat to the
  return's heat above its intake. Fuel and CO2 by carrier in the ledger, and by generator in
  `outputs/grid_generators.csv`: a mapped plant's own fuel, booked once; any other generator's at the network's
  efficiency. A plant's availability reaches the grid a day late; what it couldn't make of the dispatch is booked
  (`grid:not_made`), never smoothed. A plant whose intake falls short makes the share of its dispatch its water
  carried: its day scales by the share delivered, electricity, fuel and heat with its water, and the rest is
  `grid:plant:<p>:water_short`. Restarts carry the network's storage and unit status, to the byte. Off unless
  set: without `[grid]` every run is as before. Example `examples/synthetic/grid_alone.toml` and `grid.toml` (PyPSA's
  `ac_dc_meshed` on the synthetic run's clock); tests `tests/test_grid.py`. Restarts carry the network through
  pypsa-bmi's own `get_state` and `set_state`.
- The dev lock takes waterledger-models 3.25.0 (GasPlantBmi), pypsa-bmi 0.1.2 and swatplus-bmi 0.22.0. swatplus-bmi
  0.21.0 still runs everything that existed before; the new loads and the handover need 0.22.0 and are refused by name
  without it.
- docs/power-and-grid.md: public outputs may name public plants; CEII and anything under an NDA stay out.
- A site's loads onto the rest of SWAT+'s point-source record (docs/design.md, "Outfall loads into SWAT+'s point
  sources without transport"; swatplus-bmi 0.22.0): `[[sites]] loads` maps a SWMM pollutant to `sed`,
  the size classes `san`, `sil`, `cla`, `sag`, `lag`, `grv`, `orgn`, `sedp`, `nh3`, `no2`, `chla`, `cbod` and `dox`
  as it did to `no3` and `solp`, each outfall's load paired with what went on and what didn't, and each point
  source's constituent with the sites' loads and what SWAT+ carried, the same day. One pollutant can be passed as
  several constituents, a list (`TSS = ["sed", {constituent = "sil", share = 0.6}]`), its accounts named
  `outfall:<o>:<p>:<x>:`; the size classes from one pollutant take at most its mass. A point source's temperature is
  refused as no load (SWAT+ 62.0.1 replaces it); a constituent the installed swatplus-bmi doesn't set is refused
  with the release that does. Users' and systems' returns reach a point source only through a `[transport]`
  species, which the new fields aren't, so they're unchanged.
- Sediment's ledger line: each channel the sites' sediment reaches books its sediment budget as SWAT+ reports it
  (swatplus-bmi 0.22.0's `channel_water_sed__*`), never computed, and closes every day: what entered
  (`channel:<c>:sed:in:kg`, `:bank_erosion:kg`) paired with the gain in storage (`:storage_change:kg`, from
  `:storage:kg`) and what left (`:floodplain_deposition:kg`, `:bed_deposition:kg`, `:out:kg`, `:seepage:kg`,
  `:outflow_taken:kg`, `:groundwater_loss:kg`), to SWAT+'s 4-byte reals. The bed's erosion is booked beside
  (`:bed_erosion_reported:kg`): SWAT+ 62.0.1 reports it but never adds it to the water.
- A site's land handed from SWAT+ to SWMM on a date (`[[sites]] from`; docs/design.md, "A dated handover of a site's
  land"; swatplus-bmi 0.22.0's `land_surface__area`): SWAT+'s land until then, the study's own scenario table
  (`hru_fr_update`) taking it out of the HRUs that morning, checked at start-up in the table's files and on the day
  (each footprint HRU's drop paired with the land the sites hand over, `swat:hru:<h>:area_handed`). The water SWAT+
  held on the land is booked from its values (`site:<n>:handover:swat_storage`: soil water, snow, its lag stores, a
  wetland's water), with SWMM's start (`:swmm_storage`) and what neither carries on (`:not_carried`). The site runs
  from its day (its .inp starting then) and restarts carry it. Refused with HRU-by-HRU recharge, routes into the
  site, and `from` on the run's first day. Example `campus_handover.toml` (`handover.py` writes its project).
  Without `from` every run is as before.

## 0.32.0 (2026-12-04)

- A delay between the soil and the water table (docs/design.md, "A delay between the soil and the water table";
  approved by Andrew Nov 30, 2026, for the Virginia study): `[recharge.delay]` passes the surface model's recharge
  through a linear store per cell before MODFLOW 6, released at store / tau and solved exactly over each day. Tau in
  days, one value, per zone (`zones`) or per cell (`map`), and calibration multiplies it (model `recharge`, target
  `delay.tau:all` or `delay.tau:zone=<id>`). The store is booked (`recharge:delay:released`, `:store_change`,
  `:in_store`; the summary's `recharge_delay`; the balance's `recharge_delay_storage_gain`) and carried by restarts,
  which refuse a change of the setting. Off unless set: without the section every run is as before. Refused with
  `[transport]` or `[salt]`: a solute's travel time is its own design.

## 0.31.0 (2026-12-04)

- Closed depressions (`[kettles]`; docs/design.md, "Closed depressions (kettles)"; `coupling/kettles.py`): a share of
  each kettle channel's outflow taken out of SWAT+'s routing each day and set as recharge on the MODFLOW 6 cells under
  the depression the same day, the share by class (0 behaves as filled, 1 as closed) and open to calibration (model
  `kettles`, target the class). A depression whose water table reaches its floor (`floor_m`) takes nothing that day,
  so a channel the aquifer also feeds can't send its water round without end. Booked as `kettles:due`, `:taken`,
  `:sent` and `:flooded`, `kettles:sent` a sender in `recharge:received`; the whole-basin balance takes
  `channels_to_kettles` out of the channels. Refused with transport, salt and replays for now. For the Dowagiac
  study's 511 kettle outlets.
- swatplus-bmi 0.21.0 required (from 0.20.0): the kettles set `channel_water__outflow_taken_fraction`.

## 0.30.0 (2026-12-04)

- Stream temperature during the run (docs/design.md, "Stream temperature during the run"; round T1): with
  `[outputs] temperature = true` the reach heat balance runs each day after MODFLOW 6, from the models' values in
  memory rather than SWAT+'s printed files, so rules can read it. Each reach's heat terms are booked and paired in the
  ledger (`temperature:reaches:{in,exchanged,floor,out}_J`), each output channel gets a `temperature:<c>` series,
  `temperature.csv` is written, and restarts carry it. `temperature.reach_day` is the one day of every reach, shared by
  the stepper and the after-run `stream_temperature(run)`; over 730 days the two agree to the printed files' rounding.
  New rules `temperature_dry_mode` and `temperature_curtailment` act on a user the day after a channel's outflow was
  warmer than `above` (C); a study's own rule reads `state.temperature(channel, rule)`.
- swatplus-bmi 0.20.0 required (from 0.18.0): the stepper reads its HRU runoff, lateral flow and snowmelt. The
  darwin-arm64 references were recorded again on its build, every column identical to the byte.
- Returned water with no stated temperature at the ground's temperature [A] (docs/design.md, "Returned water with no
  stated temperature"). Until now heat was booked by point source and only for returns with a stated temperature, so
  a channel with a stated and an unstated return (the surface example's mill beside the city's plant) read NaN heat
  and both mixed at the runoff's temperature, dropping the stated heat; a point source carrying both counted the
  unstated water at 0 C. Each heat booking now books the water it is for (`route:<p>:heat_m3`, a new ledger column in
  the 17 references whose returns book heat; every other column unchanged), the stated heat is kept whole, and the rest
  enters at the temperature groundwater takes. Each point source with unstated water is named once
  (`UnstatedReturnTemperature`).
- Stated return temperatures, one value or 12 monthly (C): a user's `return_temperature`, for a component that
  reports none (beside one that does, refused); a utility's `temperature`, its plant's outflow; and a site's
  `temperature`, as before. Each is refused where its water reaches no stream (a user returning to anything but a
  SWAT+ point source, a plant whose outfall isn't one). Wastewater plants should state theirs.
- The report of where the default decides: each run with stream temperature writes `temperature_defaulted.csv`, the
  reach-days where returned water at the ground's temperature is more than half the reach's water, with the share,
  and `summary.json`'s `temperature_defaulted` counts them and names the reaches and point sources. On the surface
  example, cha01 on 599 of 730 days, the city stating no temperature. A possible later change, effluent at a
  weeks-lagged air temperature floored at the ground's, is written down with its trigger (docs/ideas.md, 10).
- Nothing that isn't a number is carried: a source, flow, weather value, outflow temperature or heat term that isn't
  finite stops the day, naming the reach and the date (Python's `max()` had passed a NaN inflow by as a finite
  temperature); NaN heat booked for water, and a station with no days to average for groundwater's temperature, are
  refused.
- Docs: the power and grid design note (docs/power-and-grid.md, proposed, nothing built): PyPSA through a pypsa-bmi
  rolling-window dispatch wrapper, a thermal plant as a water user, a grid slot with two-pass users, and a heat ledger
  tying grid electricity, rejected heat and evaporation (#61). Prior art (docs/prior-art.md): SWATGenX, a SWAT+ fork
  calling MODFLOW 6, and how Basin Ledger differs; Basin Ledger's row brought up to date; Bailey et al. 2025 cited by
  its GMD publication (#14).

## 0.29.0 (2026-12-03)

- Several SWMM sites in a run (docs/design.md, "Several sites, each in a process of its own"): each `[[sites]]` entry
  runs in a worker process of its own (`coupling/site_worker.py`), since swmm-toolkit holds one model per process.
  Each day the driver sends every site its day, node inflows and storage withdrawals at once and books their answers
  in the config's order, so the sites run side by side. A site in a worker gives the same numbers as 0.28.0's
  in-process site, to the byte (the golden references of the five site examples), and a site beside others books
  what it books alone. A save asks each worker for what its site's replay needs, and a restart replays each site in
  its worker, so a run with several sites restarts as the unbroken run, to the byte. A refusal or a SWMM error in a
  worker is raised in the driver as itself; a worker that dies stops the run with the site, the day, its exit code and
  the end of its log (`sites/<name>/worker.log`); workers are finalized with the run, killed at exit if still alive,
  and exit by themselves when the driver is gone. Two sites' footprints on one HRU beyond its area are refused at
  start-up, naming both. New example `campuses.toml`: two campuses on Osu_1hru's cha01.
- Outfall loads into SWAT+'s point sources without transport (docs/design.md, "Outfall loads into SWAT+'s point
  sources without transport"): `[[sites]] loads` maps a SWMM pollutant to `no3` or `solp`, with the share of its mass
  that is the constituent [A], for a run where no `[transport]` species carries it (a SWAT+ daily and MODFLOW 6
  monthly study). Each day that share of each outfall's load on a point source is set with its water; each outfall's
  load is paired with what went on and what didn't, and each point source's constituent with the sites' loads and
  with what SWAT+ carried. Loads on a constituent a transport species carries are refused, naming the species to map
  the pollutant to, so a point source's load is never set twice. Sediment and organic N and P are refused by name
  (swatplus-bmi can't set them). The `campuses.toml` east campus passes its nitrate and 40% of its phosphorus.
- Placing water users: a scenario's records with land now become a SWMM site each (`land.Land.scenario_parts`), each in
  its own worker process, where 0.28.0 refused more than one. Overlapping footprints are still refused by
  `scenario_set`, and land on one HRU beyond its area by the driver.

## 0.28.0 (2026-12-03)

- Placing water users (docs/design.md, Placing water users; `placement.py`, `land.py`, `capture_map.py`): any user
  dropped anywhere in a basin, programmatically and in bulk, on whatever models the run has. A record (a point or
  polygon in any CRS, or none; its component and config; an online date or Basin Ledger's phases; supply `wells`,
  `intake`, `reuse:<system>` or any route; return `sewer`, `stream`, `ground` or any route; a footprint) becomes the
  scenario's user, its well field (active cells near the site, in a stated layer, spread apart, past a setback from
  stream cells, split by stated weights), its intake or stream return on the nearest stream cell's channel, its return
  to the ground, a reuse system on `effluent:<system>`, and each SWAT+ HRU's land under its footprint. What can't be
  placed is refused with the reason, and what a record asks of a model the run lacks (wells without MODFLOW 6, an
  intake without SWAT+, a SWMM node the run doesn't have) by the model's name. `read_table`, `place_all` and
  `scenario_set` turn a CSV or GeoJSON into a set of scenarios; `basinledger place` does it from the command line with
  a report. Needs `basinledger[gis]` (shapely, and pyproj for a CRS other than the grid's).
- A placed user's land as a nested SWMM site: the footprint's impervious share, from a template with a detention pond
  of a stated volume and release rate, or none; the rest left to the surface model; beside SWAT+, the land handed over
  by the `[[sites]] footprint` and the run's HRU map written again without it. A scenario may now add `sites` (and a
  `recharge_map`); such a case runs from the run's first day, not the warm-up's state, since SWAT+'s saved state holds
  the routing a footprint changes and a restart carries the warm-up's sites only. The land is in place from that day:
  a conversion on a date isn't built.
- A user drawing from a SWMM site's storage unit (`swmm:<site>:<unit>` as a withdrawal; `[[sites]] withdrawals =
  {<unit> = <minimum depth, m>}`): water held in a pond reused on site. SWMM takes the day's rate a routing step at a
  time while the unit is above its minimum depth, never more than it holds (epaswmm-bmi's storage withdrawals, not
  yet released); the route books requested = delivered + shortfall, the site its `withdrawal` among its outflows, and
  the user's day is scaled by the share it got, its return held overnight. Alone, over MODFLOW 6 and beside SWAT+;
  restarts replay it. A withdrawal from a junction, from a unit water is also put into, or with a variable routing
  step is refused. Example `site_reuse.toml`.
- A placed record may draw from a storage unit a site lists in `withdrawals`, or from its own land's pond
  (`swmm:<name>:ST1`, with `detention_m3` and the land settings' `withdraw_min_depth_m`).
- `basinledger capture`: a capture map on a steady MODFLOW 6 model, for candidate well cells, each well's water by
  stream reach (the exchange map's channels) and other boundary, one solve per cell in its own process.
- `basinledger block <spec.toml>`: a block of a finished run's cells for Basinworks' block cutaway (docs/design.md, A
  block of a run for the cutaway). From the run: the saved day's grid, heads and specific discharge from the face
  flows (each cell's balance checked), the flows through the top by the config's package roles, the named wells, and
  for a coupled run SWAT+'s soil, channels, reservoirs, water balance, nitrate in recharge and the ledger's daily
  series. From the spec: the box, the geometry, the gage panels, the views and the study's words. On the Nov 30
  sketch's Rappahannock block the page's data came out identical, apart from the stations used and rounding.
- Stream temperature and the basin balance read SWAT+'s connections by id, for names of any width. `temperature.py`
  built each channel's name as `cha{id:03d}` and its routing unit as `"rtu" + name[3:]`, and `balance.py`'s channel
  inflow used the same `03d` names; a project with other widths (the Virginia study's `cha0075`, `rtu00010`) lost its
  upstream and land inflows, so most reaches sat at equilibrium with the air (Fredericksburg 7.3 C against 11.8-12.9
  at the gages above it). The synthetic example's `cha01` (routing unit `rtu001`) never got its land's water either.
  Now `chandeg.con`, `reservoir.con`, `recall.con`, `rout_unit.con` (with `.def` and `.ele`, nested units included)
  and `hru.con` are read by the salt balance's routing reader (`salt.routing`): a body's downstream objects and shares
  by id, each landscape unit's surface and lateral water to the channels as its HRUs route it (weighted by their share
  of the unit's area [A]; exact where they share one routing, as SWAT+'s editor writes them), and each point source's
  channel. A routing SWAT+ can't express in those terms (runon to HRUs, a unit sending water to an aquifer's surface)
  is now refused with the salt balance's message rather than ignored. `tests/test_temperature_names.py`.
- Evapotranspiration from groundwater leaves solutes in the aquifer. MODFLOW 6's GWT took EVT's water out at the
  cell's concentration, so ET removed chloride and weathering's ions (the Rappahannock's 90-day smoke run: 154 t of
  chloride, a third of what recharge brought). Now every EVT package of the flow model gets a zero concentration with
  the MIXED condition in each transport model's SSM (an SPC file of zeros in the run's copy; the flow model's files
  untouched, so replay records stay valid), and the transport budget books its outflow at min(cell, 0). A species can
  keep MODFLOW 6's rule with `[transport.<species>] et_takes_mass = true` (nitrate taken up by riparian trees). This
  changes every transport run with an EVT package, nitrate and phosphorus included. `tests/test_et_mass.py`; the
  synthetic builder takes `evt = {surface, rate, depth}`.
- A replay from a float32 or fewer-bit record no longer stops on the pairs whose mass rides on the recorded flows.
  Recharge's and each return to the ground's sent and received were held to 1e-9, which the record's rounding
  breaks (the Virginia study's 16-bit record stopped on day 1 at a return to the ground, 1.3e-6 apart). The replay
  now books what the rounding can move (`transport:<sp>:recharge:record_precision`, `ground:<g>:precision`: twice the
  record's relative bound, `Precision.rel`, times the mass carried) and the pairs hold within it; the whole system's
  salt closure takes the recharge's difference out as `salt:<sp>:aquifer:record_rounding`. A run and a float64 replay
  book neither and are unchanged (bit for bit). Tests replay the synthetic salt example and the coupled town from
  16-bit records.
- Land sources for nitrate and soluble phosphorus (`[transport.<species>] sources`, `multipliers`; calibration model
  `transport`, target `<species>:<group>`): salt's land-source forms, for mass SWAT+ has no path for (rural septic N
  and P where the project has no septic systems). Each HRU's mass is held below the roots until it recharges, then
  goes into its recharge beside SWAT+'s leached mass, with its own ledger lines (`land:source:<name>`,
  `land:to_recharge`, `land:held`, `recharge:due`) closed every day. `salt.source_rates` is shared by both.
  `tests/test_land_sources.py`.

- epaswmm-bmi 0.3.0 is required (`>=0.3` in the `swmm` extra and the dev group): a user drawing from a SWMM storage
  unit needs it, and its rate is capped so the ramp-out never takes water the unit doesn't hold. The site examples'
  references were recorded again on it, every number identical to 0.2.0's, and `site_reuse` (a user drawing from
  the campus's pond) is a reference run too. Placing on a vertex grid is tested (`test_a_vertex_grid`).

## 0.27.0 (2026-12-02)

- A nested site's mass and heat (docs/design.md, A nested site's mass and heat). `[[sites]] species` maps Basin
  Ledger species to SWMM pollutants, and each day the outfalls' loads go into SWAT+'s point sources with their water.
  With transport, a site recharging MODFLOW 6 states `recharge_concentration` [A], and each recharge entry's
  concentration is now all the mass sent to its cell over all its water: before, a site's water on SWAT+'s cells
  took SWAT+'s concentration with no mass booked, and the transport's recharge pair would have failed. `temperature`
  [A] gives its outfalls' water heat for the stream temperature, required when the site's water reaches a point
  source and stream temperature is an output (before, the reach's temperature was NaN that day). Salt with a site is
  refused. The synthetic `build` takes `transport` too.
- Restarts with a nested SWMM site. The save keeps the site's inputs so far (each gage's rain and each node's inflow as
  set, the routes' last rates, the rules' view of it, its .inp's hash), and the restart replays the site through
  those days before carrying on, so it continues to the byte (`test_a_site_restarts_as_the_unbroken_run`: beside
  SWAT+ and MODFLOW 6, with a user's water into a node, and alone). SWMM's hotstart file isn't used: it keeps node
  and link state as 4-byte floats and no LID state. A site whose .inp changed since the save is refused.

## 0.26.0 (2026-12-02)

- A site whose ponds seep to MODFLOW 6 needs a fixed routing step (`VARIABLE_STEP 0`), refused at start-up otherwise.
  With a variable step SWMM's own sum of a pond's seepage is short of what left it (the unit sums each step's rate
  times that step; its volume loses the mean of the last step's rate and this one's), so MODFLOW 6 got less than
  left and the gap was booked as SWMM's error: 59.16 against 61.15 m3 over the synthetic campus's 60 days. A
  conduit's seepage (`[LOSSES]`) is refused beside MODFLOW 6, since it has no cells. Without MODFLOW 6 any step is
  allowed, and the site books the system's term where a unit's sum isn't what left. `VARIABLE_STEP` now counts only
  under dynamic wave, as in SWMM. The synthetic campus routes at a fixed 15 s; the site examples' references are
  re-recorded.
- A release compares every reference run: with `BASINLEDGER_REFERENCES=strict` a skipped reference fails, and on every
  push each reference's recorded package versions must be ones uv.lock pins. 0.25.0's site references were recorded on
  epaswmm-bmi 0.1.0 and skipped once 0.2.0 was locked; the old campus on 0.2.0 reproduces them to the byte.

## 0.25.0 (2026-12-02)

- Nested sites: an EPA SWMM 5 model of a campus or any site, through epaswmm-bmi (`[[sites]]`, `coupling/swmm.py`,
  `basinledger[swmm]`). Each day it runs to midnight at its own steps. Its outfalls' water goes on routes into their
  channels the same day, with their loads booked, and flooded water too. Its infiltration and pond seepage go to MODFLOW
  6's recharge on the cells under them, added to the basin's. Its own balance is booked term by term, with SWMM's error
  as its own account. Start-up refuses an outfall without a route, flooded water with nowhere to go, a map whose areas
  differ from SWMM's, and a SWMM aquifer under a coupled MODFLOW 6. The synthetic example's `site.toml` couples a small
  campus to Osu_1hru and the synthetic aquifer. The footprint isn't taken out of the surface model yet.
- A site's footprint (`[[sites]] footprint`, a CSV of SWAT+ HRUs and the area of each under the site, or "outside"):
  the land is handed from SWAT+ to SWMM in the run's copy. Each HRU keeps its area, parameters and calibration; its
  routing share (`rout_unit.ele`) and its aquifer's area (`aquifer.con`) are lowered by the site's land, so SWAT+
  computes the same per area and routes only the land outside the site. With SWAT+ as the surface model a site must
  state its footprint. `site.toml`'s campus now sits on 3.25 of Osu_1hru's 10 ha. The land's percolation and ET in
  SWAT+'s terms are booked beside SWMM's (`site:<name>:swat_land:*`). Tested on a project with real routing units
  too (`tests/test_footprint_projects.py`, set `BASINLEDGER_SWATPLUS_PROJECT` to a SWAT+ TxtInOut): every HRU as
  before to the byte, and each aquifer's recharge and each unit's channel inflow lower by exactly the site's water,
  every day.
- Water into a SWMM site's nodes (docs/components-and-links.md, round B): a route `swmm:<site>:<node>` (a user's
  return, a utility's outfall) sets the node's inflow for the day and books what SWMM took and what its ramp left on
  the way at midnight (`carried`, held to half a routing step times the change of rate). Several routes into one site
  need a fixed routing step; the .inp's own external inflows beside routes are refused. Rules read a site's outfall
  volumes, flooding and storage depths (`State.site`), and storage depths go to the outputs. New example
  `site_user.toml`.
- The run's one forcing (docs/components-and-links.md, round C). `[forcing]` gives hourly weather by place (a CSV of
  time, precipitation, temperature, humidity). A SWMM site's gages take their rain from a place or from SWAT+'s rain on
  the site's land (`[[sites]] rain`), written into the run's copy of the .inp as hourly series; beside SWAT+ the
  place's daily rain is held to SWAT+'s on the land (`rain_atol`), a scenario's change to precipitation reaches SWMM
  too, and a site keeping the .inp's own rain is refused. The rain set is booked (`site:<n>:rain:set`) and held each
  day to SWMM's precipitation and to SWAT+'s (`site:<n>:swat_land:precipitation`). A user in a run without a surface
  model takes temperature and humidity from a place (`forcing = {source = "forcing", place = ...}`). The synthetic
  campus now takes Osu_1hru's rain, hourly (`examples/synthetic/weather/campus.csv`), in place of its .inp's storm.
- `recharge:received` is now paired with every sender (the surface model and each site), declared after the sites.
- The surface model is optional (docs/components-and-links.md, round A). A run gives its own clock (`[run] start`
  and `days`) and can be MODFLOW 6 with users, a SWMM site alone, a site over MODFLOW 6 (its recharge through a
  package Basin Ledger adds on the site's cells), or users alone on ledger-only routes. With a surface model,
  `[run] start` is optional and must agree with it. A route, rule or section that needs a model the run doesn't have
  is refused by name at start-up. Without a surface model, MODFLOW 6's own recharge and UZF are the model's, booked as
  water from outside, and recharge the sites' recharge also covers is refused. Every synthetic example's ledger and
  series are identical to before, and the site's own accounts are identical alone, over MODFLOW 6 and beside SWAT+
  (`tests/test_components.py`). New synthetic examples: `groundwater.toml`, `site_alone.toml`,
  `site_groundwater.toml`, `users_alone.toml`.
- MODFLOW 6 at its own steps (`[modflow6] steps = "own"`; docs/components-and-links.md, round D): a monthly or
  seasonal model runs as it was built, under daily SWAT+. Its recharge and wells are held each day and set as the
  step's mean rates at the step's end, with what's held booked so every pair closes daily. Over 90 days the synthetic
  monthly model (`monthly.toml`) takes the same recharge and pumping as the daily run. Links that feed back each day
  are refused at own steps, and rules reading heads must say they accept heads held from the last step. The default
  stays `"daily"`, and every existing example is byte-identical. Links exchange at MODFLOW 6's stress periods, and
  MODFLOW 6 takes its own steps inside each, growing steps and several coupled models (LGR) included. Pleasant Lake, a
  published USGS model, runs as given this way with heads identical to the byte to MODFLOW 6 alone
  (`examples/central-sands/pleasant.toml`).
- `[modflow6] closure_rtol` (default 1e-6): how closely MODFLOW 6's budget must close each day or step, for a model
  taken as given that closes to its own solver's settings, set by an example that says why.
- Reference runs (`tests/golden.py`, `tests/test_golden.py`): every synthetic example's ledger and series for 15 days
  (the monthly one 90), identical to the byte to the reference for the platform (`tests/golden/darwin-arm64/`). Each
  reference carries the fingerprint of what its example depends on (the libmf6 and SWAT+ binaries' hashes, the
  computing packages' versions), and the test skips, naming what differs, on other builds. The references of the
  examples on 0.24.0 were recorded on 0.24.0 itself, before the surface model became optional, and this branch
  matches them.
- CSDMS's BMI conformance tests run on the Python components Basin Ledger couples (`tests/test_bmi_conformance.py`):
  the synthetic user, `CoolingWaterBmi` and `SwmmBmi`.
- Hardening before release, each with a test:
  - A SWMM site needs epaswmm-bmi 0.2. It refuses a negative inflow and, on Windows, a run folder outside ASCII,
    which SWMM opens by the system code page (0.1 gave SWMM's `ERROR 305: cannot open report file`).
  - At `[modflow6] steps = "own"`, a run must end on a stress period's end. One ending inside a period left its
    water held, and one past the last period stopped short; both are refused at start-up with the periods' ends.
  - A user's temperature or humidity input that a `[forcing]` place lacks is refused, unless the user's inputs give
    a constant. It ran on the component's own default without a word.
  - The hourly forcing CSV: refusals name the file and line (empty, header only, a time with a zone, a repeated
    column, a short row, an unreadable time or value, the first gap). A CSV saved by Excel (byte-order mark, CRLF,
    blank lines) is read.
  - SWMM sites: the report start is compared as a date and time, not as text. `[EVAPORATION] FILE` is left as
    written. Files SWMM saves go to the run's folder, so runs of one .inp side by side don't share them. A FILE name
    keeps a Windows path's backslashes, bytes outside UTF-8 survive the run's copy, and `site.toml` reads back for
    any path.
  - Misspelt `[run]` and `[modflow6]` settings are refused (`step = "own"` ran daily), and `[run] days` is a whole
    number of 1 or more.
  - `Basin.finalize` finalizes every model on its own, then raises the first error. A user's failing finalize left
    the SWMM site open, and the next run in the process was refused.

## 0.24.0 (2026-11-29)

- **Riparian groundwater ET at stream cells** (`[riparian_et]`, opt-in; asked Nov 29, 2026, for the Virginia study's
  drought low flows; docs/design.md, Riparian groundwater ET at stream cells).
  - An EVT package of Basin Ledger's own, written into the run's copy, on the stream cells a CSV names (the cell,
    `surface_m` the stream bed's top, `length_m` the stream's length in the cell), with the config's
    `extinction_depth`.
  - Each day its rate is the riparian strip's share of the cell (`2 x width_m x length_m / cell area`, held to the
    HRU ground in the cell) times the cell's unmet demand: max(0, PET - ET) from SWAT+'s day just run
    (swatplus-bmi's HRU PET and ET), by each HRU piece's ground. Same day, no lag; a restart needs nothing saved.
  - Allowed with `[groundwater_to_soil]`: on a stream cell both the soil drain and the strip act in the same solve,
    each one of MODFLOW 6's flows, and the strip takes only what SWAT+'s ET, with the drain's water in the soil, left
    of PET. The model's own EVT stays refused with the link, and is refused on a riparian cell.
  - Ledger: `riparian_et:demand`, `riparian_et:taken` (m3) and `riparian_et:above_demand_share`, held to zero
    within 1e-9 every day; the package's flow in MODFLOW 6's closure. An area's budget gets `riparian_et`; the
    whole-basin balance `groundwater_et_riparian` (in the groundwater residual) and `et_total`; `capture` a
    `from_riparian_et` part; `summary.json` a `riparian_et` block.
  - Refused for now: several coupled groundwater models, `[transport]`, `[salt]` and a `[replay]` record.

## 0.23.0 (2026-11-29)

- **Groundwater budgets by area, every day** (`[budget] areas`, opt-in; asked Nov 29, 2026, for the Virginia study;
  docs/design.md, Groundwater budgets by area).
  - Areas are named in CSV files as MODFLOW 6 cells (`area, layer, row, col`; `area, row, col` for a column; DISV's
    `layer, icell2d`; `node`) or as SWAT+ channels and reservoirs (`area, channel`): the columns under the HRUs that
    route to them, through the routing units, each column to the area holding more than half of its HRU ground in
    the recharge map.
  - `budget.gage_increments` and `basinledger increments` write the areas between gages: the channels and reservoirs
    upstream of each gage, less those upstream of the gages above it.
  - Each day, from MODFLOW 6's flows in memory (no budget file), each area's recharge, storage (specific yield and
    specific storage apart), rivers, drains, soil drains, lakes, wells, users' wells and returns to the ground, any
    other package by its type, and the flow across its sides from FLOW-JA-FACE, by neighbouring area: ledger accounts
    `budget:<area>:<term>`, m3.
  - Each area's budget closes every day (`closure_share` held to 1e-6, as the whole model's), its closure MODFLOW 6's
    own residual in its cells. What one area gets across a shared face the other gives.
  - Refused: overlapping areas, several coupled models, a GWF-GWF exchange, and channel areas without SWAT+ and the
    recharge map by HRU.
  - `Modflow6` reads the grid's connections (`connections`), FLOWJA (`flowja`) and each node's layer and column
    (`columns`).

## 0.22.0 (2026-11-28)

- **A soil drain per HRU piece** (`[groundwater_to_soil] drains = "piece"`, opt-in; asked by Andrew Nov 28, 2026, for
  the Rappahannock's low-flow floor; docs/design.md, A soil drain per HRU piece).
  - Each HRU's piece of a MODFLOW 6 cell (a map row) gets its own drain at its own profile bottom, its land surface
    (`land_surface`, a file per map row, required) less its HRU's profile depth, in place of one drain per cell at
    the share-weighted bottom. Pieces of a cell at one bottom share a drain.
  - For `rule = "drain"` (`cap = "none"`) and for `rule = "water_table"` with `modflow6_top = "land_surface"`.
    Refused with `gwflow`, the profile-bottom top, the drain rule's `cap = "room"`, `[transport]`, `[salt]`, a
    `[replay]` record, an `all:` or node-form map and several MODFLOW 6 models.
  - The model's soil package keeps one entry per cell. Basin Ledger rewrites it in the run's copy, one entry per
    drain in every period, the conductance the cell's times the drain's share of its HRU ground.
  - A profile bottom below its cell's bottom (layer 1's) is clipped to it, counted at start-up and in the report.
  - Each drain's water goes to its own pieces, and into its HRU's layers at the piece's own depth to water.
  - The ledger is unchanged. `outputs/gw_soil_pieces.csv` gives each piece's water over the run, its days and by
    calendar month; `summary.json` a `pieces` block. A restart carries the totals and refuses another `drains`.
  - Without the setting nothing changes. With every piece of a cell at one land surface and profile, the run is the
    link's as built, bit for bit.
- **A one-cell MODFLOW 6 grid's cells are found by their layer, row and column.** MODFLOW 6 allocates its reduced
  numbering to one entry there even with no cell removed, and `Modflow6.node` called the cell inactive.

## 0.21.0 (2026-11-28)

- **Held layers with MODFLOW 6's top at the land surface** (`[groundwater_to_soil] rule = "water_table"`,
  `modflow6_top = "land_surface"`, opt-in; approved by Andrew Nov 28, 2026, for the Virginia study; docs/design.md,
  Held layers with MODFLOW 6's top at the land surface).
  - The `drain` rule's layout: MODFLOW 6's top stays at the land surface, and the drain sits at the share-weighted
    profile bottom inside layer 1, its water split as `drain` splits it.
  - SWAT+'s layers below the table are held with the link's flags, hooks and (A), as built, so water that comes up
    doesn't percolate back down. A full profile spills as saturation excess.
  - The start-up check of the top against the profile's bottom is made only without the setting. `top_tolerance`
    and the land surface files are refused with it.
  - The soil band's pore space is in both models. MODFLOW 6's storage in it under held layers is reported each day
    as `gw_soil:overlap` (m3), and in `summary.json`'s `water_table` block (mean, max, last) and the balance's
    `soil_zone_overlap_mean` and `_max`.
  - A held layer stays held while the table, counting the drain water on its way into the held layers, is above its
    bottom. Without it, with `cap = "room"` the drain's draw to fill a newly held layer released that layer, and its
    water came back as recharge (docs/design.md, The release, with the drain water on its way). Holding is unchanged.
  - The default, `"profile_bottom"`, is the link as built: `drain`, `gwflow` and `water_table` runs are unchanged.
    A restart carries the setting and refuses another.
- **Known, unchanged:** with MODFLOW 6's top at the profile's bottom (the water-table link as released in 0.20.0) and
  `cap = "room"`, held layers can flap where the drain can move the head (a weak boundary): above the top there is
  almost no storage, so the drain's draw for a held layer's room moves the head past the layer's bottom. Found on a
  column, not on a basin (docs/design.md, The release, with the drain water on its way). `cap = "none"` doesn't.

## 0.20.0 (2026-11-28)

- **A water-table link** (`[groundwater_to_soil] rule = "water_table"`; docs/design.md, A water-table link between
  MODFLOW 6 and SWAT+'s soils). Andrew's design of Nov 27. It needs swatplus-bmi 0.17.0's held soil layers and is
  refused without them.
  - SWAT+'s layers below MODFLOW 6's water table are held: they don't drain, and they fill from a drain at the
    profile's bottom.
  - The study's model sets MODFLOW 6's top at the profile's bottom. The link checks it at start-up, per cell from a
    `land_surface` CSV (a lake's or stream's cell may keep its land surface as its top) or per HRU from hru.con
    (`top_tolerance`).
  - A layer is held when the table is above its middle and released below its bottom, from the bottom up.
  - Drain water the held layers can't take is never put above the table (Andrew's choice A). It goes back to
    MODFLOW 6 as recharge on its cells the same day (`gw_soil:not_taken`, `gw_soil:returned`).
  - Saturation excess is booked as part of runoff (`soil:saturation_excess`).
  - `held_lateral = "none"` (default) or `"swatplus"`, given to swatplus-bmi in a start file.
  - The `drain` and `gwflow` rules warn on a model built for it.
  - A `land_surface` file per map row (asked by the Virginia study, approved by Andrew, Nov 27). Each map row (an
    HRU's piece of a cell) takes its own land surface (`object`, cell, `land_m`, the recharge map's rows in its
    order, checked row by row), so valley bottoms within a cell have their own table. Each HRU's table is its
    pieces' by ground. The drain stays per cell, and its water goes to the pieces with soil below the table, by how
    much (docs/design.md, The land surface per map row). `cell_land_surface` (per cell) beside it checks
    MODFLOW 6's top against the whole cell where a cell is only partly under HRU ground. The drain stays at the
    pieces' mean profile bottom, so (A) holds there too.
  - `cap = "room"` with `water_table` (asked by the Virginia study, approved by Andrew, Nov 27). Each day, each
    cell's drain conductance is cut to the room in its pieces' held layers at SWAT+'s pause: 0 where they are full,
    the input's where nothing is short. This ends the loop where full held layers returned the drain's water as
    recharge every day. `cap = "none"` keeps every day's excess returned. Reported as `gw_soil:drains_limited` and
    `gw_soil:drains_closed` (docs/design.md, Drain water with nowhere to go).
  - The recirculation counts only water that entered the soil. The returned water is taken out of gross recharge and
    groundwater to soil and booked apart:
    - `recharge_returned` in the balance;
    - `returned_not_taken` in `summary.json`'s `recirculation` block;
    - `groundwater_not_taken` per HRU in `recirculation_hru.csv` and `balance.recirculation`.
  - swatplus-bmi 0.17.0 moves the groundwater inflow before runoff for every run, so the `drain` and `gwflow` rules'
    numbers change with it.
  - Not yet with transport, salt or a replay record. Tested in `tests/test_water_table.py`, whose SWAT+ tests skip
    without the hooks.
- **swatplus-bmi's routing fix passed through** (`[swatplus] routing_fix = "muskingum_daily"`; docs/design.md, The
  routing fix passed through to swatplus-bmi). Approved by Andrew on Nov 27, 2026, for the Virginia study.
  - SWAT+ 62.0.1's daily Muskingum routing (`rte_cha` 1) resets its stability substeps, so every reach delays about
    0.6 day whatever its K. swatplus-bmi 0.18.0 fixes it when its start file asks; Basin Ledger writes the key there.
  - Unset (the default), nothing changes: a run without `[groundwater_to_soil] rule = "water_table"` still starts
    SWAT+ from its project, and the water-table link's start file is as it was. `"none"` routes as stock too.
  - A restart keeps the setting it was saved with (swatplus-bmi's state carries it; a state saved before 0.18.0
    routes as stock), so a restart whose config says otherwise is refused. `summary.json` gives the setting.
  - Refused before swatplus-bmi 0.18.0. Tested in `tests/test_routing_fix.py`.
- **swatplus-bmi 0.18.0 required** (`>=0.18.0`, from 0.14.0) **and locked.** The routing fix needs it and the
  water-table link 0.17.0, and CI only tests the locked version, so the floor is the version tested. Build SWAT+ again
  with it (`uv run swatplus-bmi build`).

## 0.19.0 (2026-11-27)

- **A floor under the river stage** (`[rivers] stage_floor = "<column>"`; docs/design.md, The MODFLOW 6 coupling,
  Stage floor). Opt-in, off by default. With the stage set each day from the surface model's depth, a column of the
  rivers' map gives each cell's floor (a surveyed water surface, for one), and the stage is the larger of the floor
  and bottom + bed thickness + depth. For main stems whose bottom sits below the surveyed surface by more than
  SWAT+'s low-flow depth. The ledger counts the cells held at their floor each day and their raise;
  `outputs/stage_floor.csv` lists them cell by cell. Without it a run is unchanged, bit for bit. Tested in
  `tests/test_stage_floor.py`.
- **Recirculation: gross and net recharge** (docs/design.md, Recirculation). Bookkeeping only: no flow changes, and
  no existing ledger account or balance key changes. With groundwater up into the soil, part of the recharge is water
  that came up and percolated again.
  - The whole-basin balance gives `recharge_gross`, `groundwater_to_soil`, `recharge_net` and
    `recirculation_share`, and the run's `summary.json` gives a `recirculation` block when the link is on.
  - `[outputs] recirculation = true` sums each HRU's water over the run from SWAT+'s day
    (`outputs/recirculation_hru.csv`). `balance.recirculation(run, groups)` splits it by land use, HRU or any
    grouping: percolation, groundwater to soil and net, in m3 and mm a year. It also gives where the water that came
    up went (percolation, ET, lateral flow, saturation excess), estimated by taking the soil's water as well mixed.
  - Tested in `tests/test_recirculation.py`.
- **The soil cover SWAT+'s soil evaporation sees** (`[soil_cover] rule, land_uses and/or hrus`; docs/design.md, "Soil
  cover for soil evaporation"). Approved by Andrew on Nov 27, 2026, for the Virginia study.
  - SWAT+ counts a forest's wood as soil cover, so its soil hardly evaporates. On the HRUs a study names as trees,
    directly or by land use, `rule = "leaves"` sets the cover before each day to the leaf mass plus the residue.
  - `rule = "swat"` sets back SWAT+'s own cover, a check that gives the same run to the bit.
  - Only soil evaporation sees it: SWAT+'s albedo and erosion keep their own cover.
  - The masses are the previous day's end. They are the same as `et_act`'s unless decision-table actions change them
    that day, which an HRU with no management schedule never has.
  - Off without the section; a run without it is unchanged, ledger for ledger.
  - Needs swatplus-bmi's soil cover (`soil_surface_cover__mass-per-area_density`). Tested in
    `tests/test_soil_cover.py`.
- **swatplus-bmi 0.16.0 locked.** The soil cover needs it and is refused before it; the minimum stays 0.14.0. Tested
  with swatplus-bmi 0.16.0.

## 0.18.0 (2026-11-26)

- **Water onto SWAT+'s fields: the `land:` route** (`[[land]] name, hrus = [{hru, weight}, ...]` or a CSV, `runoff`,
  `concentration`; docs/design.md, "Mass through the human-system routes", part 4). It needs swatplus-bmi 0.15.0's
  irrigation applied from outside. A reported irrigator (a golf course, a turf farm, a nursery, a HUC-12's estimated
  farm irrigation) withdraws through a well (over several cells too), an intake or a water system, and its return
  goes on its HRUs by weight. Its consumption is the application's loss.
  - **The next day.** The water delivered on day d is applied on day d+1, held overnight as an intake's return is,
    so water and mass close exactly. It is split between the soil and runoff (`runoff`, a share [A]), and SWAT+'s
    read-back books what went in.
  - **Its mass.** The whole withdrawal's mass goes on the land: the user's reported mass, a stated concentration,
    or its source's water's (a well's cells, salt's channel or reservoir, SWAT+'s channel outflow, a system's mix).
    Nitrate and soluble P go into the top layer through swatplus-bmi. Chloride and weathering's ions go into salt's
    land stores, as a source from outside (`land:source:irrigation`). It works in a replay too.
  - **Balance.** The whole-basin balance takes the runoff share as a land input, since SWAT+ prints it in its
    runoff, not `irr`.
  - **Refused:** paddy and wetland HRUs, HRUs also irrigated from wells for SWAT+'s decision tables
    (`[irrigation]`), `runoff` of 1 or more, a source whose concentration isn't known, and swatplus-bmi before
    0.15.0.
  - Tested in `tests/test_land.py`. Tested with swatplus-bmi 0.15.0.

## 0.17.1 (2026-11-26)

0.17.0 was tagged but never published: its tests failed on Windows. 0.17.1 is 0.17.0 with these fixes, and the first
release of it.

- The scenario tests wrote Windows paths into TOML strings, where the backslashes read as escapes. They now write POSIX
  paths.
- The scenario runner's workers set their niceness only where the platform has `os.nice` (POSIX). On Windows they run
  at the runner's priority.

## 0.17.0 (2026-11-25, not published)

Mass through the human-system routes, for the Virginia study's water quality (docs/design.md, "Mass through the
human-system routes"). Before this, returns to the ground and routes over several cells were refused with transport
and salt, and a water system's water carried no constituent.

- **Returns to the ground carry mass.** A `ground:` route's concentration goes on its WEL entries, as an auxiliary
  per transport species, and the package is an AUX source in each transport model's SSM. Basin Ledger writes both
  into the run's copy (`add = true`); with `add = false` the package must already be one, or the start-up refuses
  it. A route over several cells gives each cell the same concentration, so its mass splits by the weights its
  water does, the same day.
  - A user's return carries its reported mass, or `[[ground]] concentration = {<species> = kg m-3}` [A] where it
    reports none. A user that reports none with none stated is refused.
  - Booked: `transport:<sp>:ground:<name>:due` = `sent` + `no_water`, and `sent` = `received`, every day.
  - With salt, the returns' mass enters the whole-system closure from outside (`salt:<sp>:aquifer:from_ground`).
- **A well over several cells takes each cell's concentration by what it gave** (`well:<name>#i:withdrawn`, and
  the route's `withdrawn` and `concentration`); its users' intake follows it a day later.
- **Constituents through water systems.** Every transport species, mixed from the sources by what each delivered:
  - sources: a well's water as the transport model took it out; a place of use's as salt's channel or reservoir
    held it, or SWAT+'s channel outflow concentration for nitrate and soluble P; another plant's effluent; or
    `concentration = {...}` stated on the source (required for imports and, for nitrate and P, reservoir intakes);
  - each class's septic water at `septic_effluent` (on the system or the class), leaks at the mixed water's, the
    sewer the tap water's plus the users' reported returns, and the plant's outflow at `effluent`, the day it
    leaves: a constant, 12 monthly values, a dated CSV (a DMR's months), `"sewer"` (passed through) or `"tap"`;
  - outdoor use's and unaccounted water's mass dropped, booked as leaving (the water leaves the model too);
  - the users on a system take in its concentration a day later;
  - each system's mass booked by source, class and return (`utility:<s>:<sp>:`), its pairs and closure every day,
    held overnight with the water and carried by a restart.
- **The plants' and users' loads reach SWAT+'s point sources** for nitrate and soluble P
  (`point_source_water_<x>__mass_flow_rate`), with `[transport.<sp>] point_sources = {<p> = kg m-3}` [A] for
  water no one reports. Water with neither carries none, as before, booked as `unstated_m3` with a warning. For a
  salted species the systems report their outfall's mass at the point source, as direct users do.
- **Septic counted once.** A salted species with a land source in group `septic` and septic water on `ground:`
  routes is refused, unless the land source says `outside_routes = true` (it covers only the homes no route
  carries). The routes' stated septic concentrations scale by the `septic` multiplier (now always a group) and the
  plants' by `point_sources`. For nitrate and P, SWAT+'s own septic systems (`landuse.lum`) with routed septic are
  refused.
- **Replays with the new routes.** A record now holds the routes' daily lines and the routes used. A replay rebuilds
  the same ground packages and wells over several cells, and runs the water systems again from the record (their
  mass from the replay's own concentrations). It also runs again the users taking in a well's or a system's water.
  - Stated concentrations, effluent and septic effluent may change in a replay, as salt's settings may. A float64
    record replays the routes' mass bit for bit (`tests/test_replay_routes.py`).
  - A record made before 0.17.0 is refused for a config with these routes.
- **Fixed:** salt's point source counted a held return (a user on an intake or a system) by the water it reported
  that day, not the water it sent (`return_sent`). So the stated concentration took the wrong share of the point
  source's water (`tests/test_salt.py`).
- Tested in `tests/test_ground_mass.py`, `tests/test_chain.py` and `tests/test_systems_mass.py`.
- Designed, not built: reported irrigation applied on SWAT+'s fields through a `land:` route, the day after it is
  withdrawn, with its mass. It waits on swatplus-bmi's settable irrigation (docs/requests.md, item 9).

Scenarios of water users and operating rules for systems and reservoirs, for the study's data centers and its
reservoirs (docs/design.md, "Scenarios of water users" and "Operating rules for systems and reservoirs"):

- Operating rules for systems and reservoirs (`operations.py`, `rules.py`; docs/design.md, "Operating rules for
  systems and reservoirs"), for the Virginia study's pumped storage (Motts Run, Lake Mooney, Hunting Run) and its
  drought restrictions. Andrew approved adding them on Nov 25, 2026.
  - **Transfers** (`[[transfers]]`: name, from a SWAT+ intake, to a point source, outfall or offsite, capacity).
    Water moves at the rate the rules set, 0 when none does. What the intake delivered goes in the next day, held
    overnight and carried by a restart, with `requested` = `delivered` + `shortfall` and `delivered` = `sent` +
    `held_gain`.
  - A point source may now go into a reservoir (`point_sources = [{name, reservoir}]`), so a pump can fill one.
  - **`pumped_storage`:** pump the river's flow above a threshold into a reservoir below a share of its pool. The
    pool is SWAT+'s principal spillway volume unless given.
  - **`release`:** release a channel's deficit below a threshold, keeping a share of the pool.
  - **`restriction`:** staged cuts on a system's customer classes, triggered by a channel's flow or a reservoir's
    share of pool. Booked as `wanted:<class>` = `demand:<class>` + `restricted:<class>`, apart from a shortfall.
  - The smallest rate and the largest cut win. Scenarios may add transfers (`[[scenario.transfers]]`).
  - **Their mass.** A transfer carries the intake's concentration of each species salt or SWAT+ carries: salt's
    channel or reservoir, SWAT+'s channel outflow for nitrate and soluble P, or `concentration` stated on the
    transfer. A reservoir's nitrate and P must be stated. The mass goes in the next day with the water: into salt's
    water body, or as SWAT+'s point source load. A replay record holds the transfers' water and the restrictions'
    cuts, and a replay reproduces them, the transfers' mass from its own salt.
  - Tested in `tests/test_user_scenarios.py`:
    - the rules by construction;
    - Osu_1hru with a reservoir: a pump fills it at high flow (its inflow is the channel's and the pump's), a
      release keeps the channel up at low flow, and a town's outdoor and indoor use is cut in two stages;
    - a restart, bit for bit;
    - chloride and weathering through a pump and a release, salt's water bodies losing and gaining exactly the
      transfers' mass and closing every day; a replay of it, with a town under a restriction, bit for bit;
    - nitrate and soluble P as the point sources' loads, the reservoir's stated and refused unstated, and a restart.

- Scenarios of water users on the existing system, and what each user does to the basin (`scenarios.py`,
  `phases.py`, `attribution.py`; docs/design.md, "Scenarios of water users"). Andrew asked for them on Nov 25,
  2026, for the Virginia study's data centers.
  - **A set of scenarios** is one TOML file beside the example: its warm-up, its run, the points compared, and
    `[[scenario]]` tables of changes on top of the example. A scenario adds users (a customer of a system, or with
    its own well, intake or reuse) with their wells, returns to the ground, intakes and point sources. It changes a
    system's keys (its sources: shares or priority), adds systems and rules, and scales or removes existing users and
    systems. `[[combination]]` runs scenarios together.
  - **Phased growth:** `phases = [{from = "2027-01-01", mw = 60}, {from = "2030-01-01", mw = 300}]` on any user.
    The user is off before the first phase. A phase gives `mw` (CoolingWaterBmi's `it_capacity_mw`), `config` (any
    of the component's keys) or `multiplier`. Each distinct config is its own component, stepped together from the
    run's start, so each phase is exactly the component at that size. CoolingWaterBmi is unchanged.
  - **What is compared**, each case against the baseline over the compared period:
    - flow at the channels named: daily, mean, the flow duration curve, the lowest 7-day mean, the climatic years'
      7-day minima and the 7Q10 (log-Pearson III);
    - heads at the cells named;
    - the capture of the extra pumping;
    - each changed user's and system's water.
  - **The interaction** of a combination is its effect less the sum of its scenarios' effects alone, for every
    statistic and each day.
  - **The runner,** `basinledger scenarios set.toml [--workers N] [--cases A,B] [--fresh] [--tables]`, runs the
    warm-up once, then every case in parallel processes at a niceness. It skips what is done from the same inputs
    and resumes a stopped case from its checkpoint. It writes CSV tables and `tables.md` for a paper (SI or US
    units).
  - `[[users]]` takes `phases`, and `scenarios.warm_up` takes `users`.
  - The synthetic town (`examples/synthetic/town.toml`) and its set (`examples/synthetic/scenarios/`).
  - Tested in `tests/test_user_scenarios.py`:
    - a phased user is the component at each size, to the bit (CoolingWaterBmi at 60 and 300 MW, under a limit
      too);
    - two data centers alone and together: their own water adds exactly, the interaction is the effect together
      less the parts', and the capture's residual is zero;
    - the town grows onto a new well without the plant;
    - a rerun does nothing, and a stopped case resumes to the same ledger, bit for bit.

## 0.16.0 (2026-11-25)

- A water system's source shares from a dated table: `shares = "file.csv"`, with a date and then a column per
  source's route. Each row sums to 1 and holds until the next date, and the sources are then given as `{route}`
  alone. So a history whose split changes over the years reproduces by source: in the Virginia study, Culpeper's
  wells start in 2015, Lake Mooney's plant in 2018, and Motts Run's river and reservoir split moves year to year.
  - A day before the table's first date is refused, as are rows that don't sum to 1, and columns that aren't the
    system's sources.
  - Tested in `tests/test_chain.py`.
- Wells and returns to the ground over several cells. `[[wells]]` and `[[ground]]` take
  `cells = [[layer, row, col, weight], ...]` (`[layer, icell2d, weight]` on a vertex grid), or a CSV of those
  columns, in place of `cell`. This serves a town's septic water and leaks across its service area, and
  self-supplied domestic wells grouped by HUC-12 (the Virginia study's 4,000 cells).
  - The weights are normalized. Each day the route's request splits by weight into a WEL entry per cell
    (`<name>#1`, `#2`, ...). Its delivered is their sum, and the pairs and the closure are as before.
  - Not built with transport, salt or a replay record.
  - Tested in `tests/test_ground.py`: a house's pumping over two cells and its drainfield over three. Each cell
    gets its weight's share every day.

## 0.15.0 (2026-11-25)

- Water systems with customers: a town is one system (`[[utilities]]`, `chain.py`; docs/design.md, "Water systems
  with customers"). A new customer, such as a data center, adds to its demand and is drawn from the same sources.
  - **Customers** by class (`customers = [{name, demand, sewered, septic, septic_to, consumed}]`). Demand is a
    constant, 12 monthly values or a daily CSV. Each class's water goes to the sewer, to the ground through a
    `ground:` route (septic), or is consumed (outdoor use).
  - **Losses**, with a share of them leaking to the ground (`leaks = {share, to}`).
  - **Sources** by share (constant or monthly) or by priority up to a capacity, including `effluent:<system>`,
    another system's treated plant outflow (reuse).
  - **Shortfall:** each day scales by the share of production its sources delivered, for customers, users,
    losses and returns. A user on the system scales with it.
  - **Returns leave the next day,** as a short intake's do. The plant sends yesterday's sewer less what reuse
    takes, and septic water and leaks go to the ground. A restart carries what is held.
  - Every class, source and return is booked, with pairs closing every day.
  - The first form of `[[utilities]]` still reads, but its plant outflow is now a day later. `tests/test_surface.py`
    checks the synthetic city that way.
  - Tested in `tests/test_chain.py` (by construction) and `tests/test_systems.py` (coupled on the synthetic
    example). The coupled test runs a town on an intake and a well, with homes by month, septic, leaks, a data
    center, and a second system reusing its effluent.

## 0.14.0 (2026-11-25)

- Returns to the ground: a route `ground:<name>` puts a user's return into an aquifer cell (`[[ground]]` with a name
  and a cell), for septic drainfields, a water system's leaks and, later, land application.
  - Basin Ledger adds a WEL entry at the cell in a package of its own (`wel_ground`, or `add = false` for an entry
    the model has) and injects the return the same day. MODFLOW 6's budget and the groundwater closure take it in.
  - The ledger pairs it requested against delivered. The whole-basin balance books `returns_to_ground`, and the
    capture analysis `from_returns`.
  - It goes into an aquifer cell, not an HRU's soil: a drainfield is below the root zone, and swatplus-bmi sets no
    soil water.
  - Refused with transport or salt for now: what a return carries would need its concentration on the WEL entry.
  - Tested on the synthetic example (`tests/test_ground.py`): a house pumping its own well and returning 80% to a
    drainfield three cells away, against the same house returning offsite.

## 0.13.0 (2026-11-25)

- A user drawing from a SWAT+ intake returns only what its intake delivered. Before, a ReportedUser whose intake
  fell short still sent its full return. The Virginia study's Lake Pelham intake got 8,697 m3 of 870,385, and its
  plant returned 829,326, water from nowhere, with every pair closing.
  - A return enters SWAT+ before its day, and a delivery is only known after it. So such a user's day now scales
    by the share delivered (consumption, gain, storage, and the return with its loads and heat), and its return
    leaves the next day (Andrew's choice, Nov 25, 2026). **This changes the timing of these users' returns.**
  - The ledger books `user:<name>:delivered`, `:unmet`, `:delivered_share`, `:return_due`, `:return_sent` and
    `:return_held`. It closes what was asked = delivered + unmet, and delivered = consumption met + return due +
    storage less gain met, every day.
  - A restart carries the return held overnight.
  - Users on a utility, or drawing from wells, are unchanged.
- Places of use on a reservoir: `[swatplus] places_of_use = [{name, reservoir = "res30"}]` writes a point of
  diversion of type `res`. SWAT+ takes the water from the reservoir's storage after the day's inflow and before its
  release. Several users share one, senior first, as on a channel. Salt takes the reservoir's concentration.
  Tested on Osu_1hru with a reservoir: the reservoir's daily balance (its volume, inflow, precipitation, release,
  evaporation and seepage, read through swatplus-bmi) closes with exactly what the intakes took. SWAT+ 62.0.1's
  reservoir path needed no patch beyond 0.14.0's place-of-use fix.
- Tests (`tests/test_intakes.py`): a plant asking more than its channel carries, the reservoir intakes, and the
  config and project files. `tests/test_surface.py`'s mill now returns the next day.

## 0.12.0 (2026-11-25)

- swatplus-bmi 0.14.0 is now the minimum: places of use on any channel, a channel's irrigation taken out of the
  channel, and its irrigation withdrawal reads.
- SWAT+'s own irrigation from its channels and reservoirs, booked (docs/design.md, "Irrigation from surface water";
  `coupling/irrigation.py`, `NativeIrrigation`; swatplus-bmi 0.14.0). Where a project's decision tables irrigate
  from a channel or reservoir, the driver reads each day what each water body gave and what each HRU took, and books
  those amounts, what reached the field and the application's loss. Two pairs close each day.
  - The whole-basin balance's channels and lakes gain `irrigation_from_streams` and `irrigation_from_lakes`, and the
    balance reports `irrigation_loss`.
  - With `[irrigation] wells`, `irrigation:from_outside` no longer counts water SWAT+ took from its own channels and
    reservoirs. That was wrong before.
  - On an older swatplus-bmi, such a project is warned that the irrigation isn't booked, or refused where
    `[outputs] balance` is asked for. SWAT+ 62.0.1 never took a channel's irrigation out of the channel, and
    swatplus-bmi 0.14.0 patches that.
  - Tested on Osu_1hru's paddy irrigating from its channel, coupled both ways for three years. The ledger's pairs
    closed every day, and the channels closed in the whole-basin balance with the 1,300 m3 they gave.
- From 0.10.2: places of use on more than one channel, several to a channel served senior first. These need
  swatplus-bmi 0.14.0, and an older one is refused them (`tests/test_intakes.py`).

## 0.11.0 (2026-11-23)

- Groundwater transport, stage 2 (docs/design.md, Water quality across links): nitrate and soluble phosphorus travel
  with the water through every link between SWAT+ and MODFLOW 6, each link's mass in the ledger as sent and received
  and every day's mass closing (`coupling/surface_mass.py`; `[transport.<species>] surface = "no3"` or `"solp"`,
  `recharge = "swatplus"`, `stream = "swatplus"`; `examples/synthetic/nitrate.toml`):
  - recharge carries SWAT+'s own leached mass HRU by HRU (`hru_pw:percn`, `hru_ls:lchlabp`, swatplus-bmi's reads of
    SWAT+'s daily records), on the cells the HRU's water goes to, in the same shares; nitrate's is held to SWAT+'s own
    aquifer recharge mass every day. Per aquifer only with `[recharge] source = "aquifer"`, with a warning; refused
    for soluble P, which SWAT+ 62.0.1 leaves out of the aquifer's recharge;
  - the aquifer's discharge to a channel (rivers' gains, drains) carries its cells' concentrations into SWAT+ the next
    day with the gain; a loss takes SWAT+'s own outflow concentration, and its mass reaches the loss cells the day
    after its water, through a mass source on the cells (`add_transport(..., stream_mass=[...])`), with whatever SWAT+
    didn't keep of the aquifer's discharge, so the link closes exactly;
  - the soil link's water carries its cells' concentrations into SWAT+'s soil layers, split as the water is;
  - lakes at a fixed stage (`[exchange] lakes`) are their outlet channel's, as their water is (still refused with a
    stated stream concentration);
  - SWAT+ makes its daily records from the first year in a run's copy (`print.prt` nyskip 0) when a species is
    carried, since those reads are NaN in skipped years.
- First-order decay in the transport model (`add_transport(..., decay=, decay_sorbed=)`, d-1 [A], denitrification for
  nitrate), no longer refused: the mass decayed is booked (`transport:<sp>:decay`) and the day still closes. Linear
  sorption's release from the sorbed store is booked on its own (`sorbed_release`); Kd may be given by zone.
- `Basin.transport_steady_state`: each species' steady state under a run's mean flows and inflows (advection, mixing
  and decay; dispersion left out [A]), to start a run from (`Basin(..., concentrations=...)`).
- Fixed: SWAT+'s aquifers sent their channels soluble P in two-way mode: SWAT+ 62.0.1 sends the day's recharge volume
  times the aquifer's `sol_p` with no water when return flow is off. `aquifer_pass_through` sets `sol_p` to 0, and
  a project or calibration that sets it is refused.
- The transport solve's residual criterion is 1e-8 kg d-1 (was 1e-10): at 1e-10 round-off held the residual above it
  on Plaster Creek's 13,215 cells (day 47) and on the synthetic grid with sorption. The ledger's closure check is
  unchanged.
- Every MODFLOW 6 solve is checked for non-finite heads, after each outer iteration of a day with a coupling's callback
  and after a day solved whole, and stops at the first, naming the day and iteration (`Modflow6._check_finite`). A
  linear solver that breaks down can return NaN for every head and still report the iteration as converged: in a
  Rappahannock calibration, COMPLEXITY MODERATE's modified ILU (RELAXATION_FACTOR 0.97) did so for 16 of 40 prior
  realizations, and the NaN surfaced only a day later, in the groundwater-to-soil link. The message names the IMS
  settings that usually solve it (RELAXATION_FACTOR 0, or COMPLEXITY COMPLEX).
- Replay (`replay.py`, `[replay] record`, `Basin(cfg, replay=folder)`, `--replay` on `run` and `forward`;
  docs/design.md "Replay"): a coupled run records, each day, what transport and the salt balances read from the flow
  side (MODFLOW 6's face flows, saturation, specific discharge, storage, dry cells and every package's flows by
  entry; SWAT+'s columns the salt reads; the users' lines and controls), and a replay runs only the transport models
  and the salt from it, with MODFLOW 6's flow model in the simulation but unsolved, its memory set from the record
  each day. From a float64 record the coupled run is reproduced bit for bit; from float32 (the default) to 1.1e-7.
  Salt settings, salt parameters, porosity, dispersion, weathering, advection and solver may change; anything that
  would change the flow is refused (the config's flow side, the files it names and the flow model's input, hashed).
  Users who take in the aquifer's water are run again, their water checked against the record. Record size on the
  Virginia study's Rappahannock grid (335,691 cells): 20.0 bytes per cell-day in float32, 14.1 with
  `mantissa_bits = 16`, 12.1 and 8.6 with `specific_discharge = false`; 11.6 to 27 GB for 11 years, against about
  80 GB for MODFLOW 6's daily budget file. A replayed day there: 3.64 s with XT3D, 0.37 s without, 0.24 s with no
  dispersion, against 7.68, 4.52 and 4.39 s for MODFLOW 6's flow and transport, before SWAT+.
- `add_transport(xt3d=False)` turns XT3D off; `dispersivity=None` with no diffusion leaves DSP out (on the Virginia
  grid XT3D was most of the transport's time).
- Observations of salt: kinds `<species>_mg_l` and `conductance_us_cm` at an output channel.
- Weathering by each cell's water: `[salt]` scales each weathering entry (`salt.add_weathering`, written at full
  saturation) every day by its cell's saturated share at the start of the day (MODFLOW 6's saturation at the end of
  the day before; on the first day from the starting heads, `salt.start_saturation`), so a dry cell weathers nothing
  and a partly saturated one in proportion. The static rate put the full source into the Virginia study's dry
  layer-1 cells and its weathering solve diverged on day 0. The saturation is saved with the salt state, so a
  restart carries it. `build_small` takes `upper` (a thin convertible top layer), `newton` and `strt` for the test.
- Salt (`salt.py`, `[salt.<species>]`, docs/design.md "Salt"): chloride carried through every water path of a coupled
  SWAT+ / MODFLOW 6 run, each day, as a conservative mass, since SWAT+ 62.0.1's salt module can't run with aquifers
  or point sources. A well-mixed store per HRU (deposition in precipitation, road salt on snow and ice days or a
  stated series, groundwater up into the soil; out with runoff, lateral and tile flow and percolation, read through
  swatplus-bmi's printed daily columns), optionally behind a snowpack and road store that sends its melt's chloride
  to the stream fast; GWT's recharge concentration each cell's share of the HRUs' percolation mass, placed by the
  recharge map; weathering as a GWT mass source by zone (`salt.add_weathering`); and a mass balance for every SWAT+
  channel and reservoir, upstream first, through SWAT+'s routing units (the land, rain, point sources at a user's
  returned mass or a stated concentration, the aquifer's gains a day after GWT gives them, withdrawals, seepage and
  the outlet). The streams' losses enter the aquifer with no chloride and their mass follows the next day, at the
  channel's mixed concentration, through a GWT source on the river and lake cells (`salt.add_stream_sources`), so
  the stream gives up and the aquifer takes the same mass: setting the channel's concentration on the river package
  instead left the channel short of 46% of the losses' mass the next day in the synthetic run. The land, the streams
  and the whole system (with GWT's storage) close every day, to about 1e-12. Specific conductance from chloride by a
  study's relation, per output channel (`series.csv`). Lakes at a fixed stage (`[exchange] lakes`) now take
  transport when salt carries the species (a lake loses at its outlet channel's concentration). Refused at start-up:
  `[[lakes]]` (LAK), `[irrigation]`, SFR, several groundwater models, NextGen, a model not in meters and days.
  Example `examples/synthetic/salt.toml`; its builder (`build_small`) takes `weathering` and `stream_sources`.
  Cost on the synthetic example: 2.2-2.7 ms a simulated day on 8.4-8.6 ms (one HRU); the land and stream kernels
  take 5 ms a day at the Virginia study's size (33,525 HRUs, 1,192 channels and reservoirs), before the BMI reads.
- Salt runs any number of conservative species together, each with its own GWT model, ledger and closure, sharing
  the day's SWAT+ reads: weathering's ions (`[salt.weathering]`, no rain or road salt, from GWT's weathering source
  by zone) beside chloride. Specific conductance is a constant plus each species' slope times its mg/L
  (`[salt.conductance] base, slopes`), replacing chloride's own `conductance`.
- Land sources (`sources = [{name, rate, by, timing, group}]`): kg per m2 of the HRU a year as a number, by HRU, by
  SWAT+ land use or by calendar year (`hru, year, kg_m2`), timed evenly, by 12 monthly weights or on the HRU's first
  fertilizer day of each year (swatplus-bmi's `hru_nb:fertn`, `fertp`), each with its own ledger line.
- Road salt by an annual amount per calendar year (`road_salt = {annual = "hru, year, kg_m2" CSV}`, the USGS grid's
  form), spread over that year's snow and ice days, worked out at start-up from the stations' weather records, in
  proportion to each day's precipitation (or equally); years outside the table take the mean of its last or first
  N years (`repeat_last`, `repeat_first`).
- Multipliers on each input group's mass (`multipliers`; calibration parameters of model `salt`, target
  `<species>:<group>`), applied where the mass enters, so the ledger books the scaled mass.
- A point source's water from a user that doesn't report the species takes the stated concentration (it had counted
  as carrying none). The synthetic example runs with the surface store on. Cost on it with two species and the land
  sources: 15 ms a simulated day.

## 0.10.1 (2026-11-22)

- A map from pixels reads in seconds: `AreaMap.from_csv` finds each object by name in a table and each distinct cell's
  node once (a 1,025,254-row HRU map took 173 s, most of it in list lookups), as does the soil link's layer index.
- The supply limit bisects all its channels together (`exchange.limit_to_supply`): the same depths as one channel at a
  time, to 1e-12 m (tested against 0.10.0's loop), at a seventh of the cost on 1,157 channels.
- Fixed: a day whose boundary a coupling kept moving (the supply limit) could run past the solver's `outer_maximum`,
  where MODFLOW 6 fails with a segmentation fault (0.10.0 did on the synthetic example's 25 at a tight stage
  tolerance), or end on a moved boundary it hadn't solved, which the ledger refuses. The boundary now moves for at most
  half of `outer_maximum` (read from MODFLOW 6) or 30 rounds after convergence, and the rest of the day solves it as
  it stands; a day that still doesn't converge stops with an error naming `outer_maximum`.
- `[exchange] limit_tolerance` (m, default 0.001 as before): the supply limit's stages agree with the heads once none
  moves more than this in an outer iteration. On a 1,157-channel basin the stages chased the heads for 43 outer
  iterations a day at 1 mm; at 1 cm it took 11, with gage flows within 1e-4 of 1 mm's, but one reservoir's lake lost
  60% more over Jan-Sep 1991 (a lake's conductance is large), so check channels and lakes, not only gages, before
  loosening it.
- `[exchange] limit_warm_start` (default on): each day's supply limit starts its search from yesterday's lowered
  stages. The answer is the same (the limit works from the day's own stages and puts a start that is too low back
  up; tested), found in fewer outer iterations: on the same basin at 1 mm, 12.9 a day instead of 53.6 (35-54 in
  summer), with gage flows within 2e-5 and that lake within 1% of the cold start's. Where each channel's search starts
  is saved with a restart (`limit_lowered` in basin.json), so restarts still match the unbroken run bit for bit.

## 0.10.0 (2026-11-16)

- `pip install basinledger` brings both models on Windows x86-64, Linux x86-64 (glibc 2.34 or later) and macOS 15 or
  later on Apple silicon: Basin Ledger's wheel for each carries USGS's libmf6 (MODFLOW 6 6.8.2, unchanged, with a note
  on its source and license), and swatplus-bmi 0.13.1, now the minimum, carries SWAT+. Each platform wheel is built
  and run installed alone before it's published (`hatch_build.py`, `tools/lib_tag.py`, `tools/check_wheel.py`).
  libmf6 is found in the wheel after a given path and `$LIBMF6`, before `get-modflow`'s folder. Elsewhere, both come
  separately, as before.

## 0.9.1 (2026-11-16)

- Windows: tested on every push (windows-latest; SWAT+ built with MSYS2's gfortran by `swatplus-bmi build`, which needs
  swatplus-bmi 0.12.0, now the minimum). libmf6 is found where `get-modflow` puts it there (`%LOCALAPPDATA%\flopy\bin`), and the
  example's fetch asks it for `mf6.exe`.

## 0.9.0 (2026-11-15)

- Several coupled models, more links: drains and lakes at a fixed stage with streams in several models, each model's
  on its own channels (`exchange.part_map`); `[recharge] add` in each model the map has cells in; `[rivers]` setting
  each model's river stages; groundwater up into the soil from each model's soil package (`Models.node_values`,
  `entry_values`, `set_entries`). `Models.set` without a model refuses a package that's in several. Transport stays
  refused with several models.
- A drain's move into a coupled channel's reach is cut each day and the drain's water is that channel's
  (`exchange:<channel>:drains_moved`, part of `to_stream`), in place of refusing it. A lake's outlet or a well moving
  water into a channel stays refused.
- Restarts carry the advanced packages' state: lakes' stages (LAK) and multi-aquifer wells' heads and wellbore
  storage (MAW), saved beside the heads (`packages.npz`). UZF and CSUB still start from their files, as noted.
- MODFLOW 6 parameters by pilot point: `<package>.<array>:pp=<set>`, the points' locations in `[calibration]
  pilot_points`' file, their values kriged over each layer (ordinary kriging, exponential covariance;
  `calibration.kriging_weights`), in log10 for log-transformed sets. Each point is a parameter row, so the PEST++
  files take them as they are.
- A failed start-up finalizes the models it started.

## 0.8.1 (2026-11-15)

- A recharge package left as the model's is refused only where it recharges ground SWAT+'s recharge also covers: on
  each cell, the package's own share (its auxiliary multiplier, or 1) beyond what SWAT+'s recharge map leaves of the
  cell, by more than 0.1% of the cell, is recharged twice (`existing.recharge_cover`). Off SWAT+'s recharge, or
  standing for the rest of a cell SWAT+ covers in part, it is the model's, booked as water from outside, and noted.
  0.8.0 refused any such package, which stopped the Clam study's recharge below its gage.

## 0.8.0 (2026-11-15)

Needs swatplus-bmi 0.11.0 (reservoirs and HRU irrigation).

- Groundwater up into the soil splits each day's water among HRUs and layers for all map rows at once (`gwsoil.to_layers`, vectorized; the row-by-row version stays as `to_layers_loop`, the reference it is tested against to 1e-12). On a study basin (2,371 HRUs, 11,400 rows) the loop was half of a coupled day; a year went from 103 s to 68 s with the same results.

- The daily pair of percolation sent and SWAT+'s own aquifer recharge (recharge by HRU) is bounded by the precision the project's files give each HRU's area and share (`hru.con`, `rout_unit.ele`), added to its tolerance each day (`recharge:precision`; a ledger pair's `bound`). On a study basin with groundwater up into the soil, a frozen day's 4.76 m3 of recharge, carried by a few small HRUs whose shares are written to 7 decimals, missed the fixed 1e-5 by 9e-5 m3 and stopped the run.

- `Basin.check` takes the run's start-up hooks (`prepare`, `parameters`, `wrap_surface`, `heads`), so a study checks
  what it runs: a prepare hook that rewrites SWAT+'s `calibration.cal` is checked on the file it writes, not on the
  project's stored one.
- Lakes at a fixed stage coupled to channels (`[exchange] lakes = {package, map}`): a RIV package of the lakes' own,
  each lake cell mapped to its outlet channel, one of the exchange's coupled channels. The lakes' net exchange joins
  that channel's the next day (`exchange:<channel>:lakes`), and the package's coupled entries aren't a boundary
  flow. A lake takes no more than its channel has: with RIV the supply limit lowers a channel's river and lake
  stages together; with SFR the lakes have a limit of their own, and a combined excess is a booked shortfall
  (`exchange:<channel>:lake_stage_lowered_m`). Refused at start-up: a package that isn't RIV, the exchange's or the
  drains' package, `[rivers]` on it, a channel the exchange doesn't couple, and transport with lakes. The synthetic
  examples `lakes.toml` and `lakes_sfr.toml`; restarts match the unbroken run bit for bit.

The second way in begins: an existing MODFLOW 6 model, taken as given (docs/design.md, "Extending an existing
MODFLOW 6 model").

- The design pass on its open questions: LAK's rain, evaporation, runoff, inflow and withdrawal, MAW's rate and SFR's
  inflows, status, stage and upstream fractions can all be set each step through libmf6 (kept as tests,
  `tests/test_existing_api.py`); how SFR routes and what driving it means; three options for who owns the water of a
  model whose SFR was calibrated as the river (not decided); candidate published models for the test.
- What Basin Ledger takes over in MODFLOW 6 (`coupling/existing.py`): at start-up each package with flows is listed
  with the entries a link sets and the rest, the model's, booked as water from or to outside the coupled models.
  `basinledger check` prints the list, and `Basin.check(..., takeover=[])` returns it. A second recharge package
  left as the model's, a UZF package, and an EVT package with groundwater up into the soil are refused: each would
  count water twice. An EVT, SFR or LAK package left as the model's is noted.
- Maps on a grid Basin Ledger didn't write (`gridmaps.py`, the `gis` extra): HRUs or aquifers to cells by area on
  each column's top active layer, with ground outside the grid, over inactive columns or in slivers reported; SWAT+
  channels to a RIV, DRN or SFR package's entries by length, with entries no channel reaches reported (or reached
  within a distance the study sets), shared cells reported, and each channel's length checked. DIS and DISV grids,
  rotated and georeferenced.
- The SFR line-up rule, the same for a package Basin Ledger built and one a study brought: a connection between
  channels is allowed from a channel's last reach into another's top reach (or from the model's own reaches into a
  top reach) and is cut each day (the top reach's upstream fraction set to 0), so SWAT+ alone carries water between
  channels. A confluence inside a channel is refused by name; `gridmaps.sfr_confluences` lists where SWAT+ needs an
  outlet. Packages built from channel lines are unchanged.
- Who owns a calibrated SFR's water (Andrew): A, SFR routing within each channel and SWAT+ between, in both paths;
  and B, a fixed stage from SWAT+'s channel depth, for channels that can't be lined up. `[exchange] sfr = "route"`
  (the default: a channel that doesn't line up is refused), `"route_or_stage"` or `"stage"`, chosen per study and
  applied per channel. A channel at a fixed stage takes status simple, its stage its streambed top plus SWAT+'s
  depth (`exchange:<channel>:sfr_depth_m`), and its water in at its entries by reach length. The start-up check
  lists which channels run as A and which as B, and why.
- The first published test model: Pleasant Lake, Wisconsin Central Sands (USGS, doi:10.5066/P9BVFSGJ;
  `examples/central-sands/fetch.py`, 16 MB, into the cache). Read as given, its packages listed
  (`existing.inventory`), its SFR networks lined up with SFRmaker's own lines as SWAT+'s channels (they line up;
  `gridmaps.sfr_aux`), its confluences listed and its mover cut at run time; what stops a coupled run is refused by
  name. Its tests skip until it is fetched.
- The second published test model: the Kalamazoo River basin, Michigan (USGS, doi:10.5066/F76D5R5V), its MODFLOW-NWT
  inset converted to MODFLOW 6 by mf5to6 (`examples/kalamazoo/fetch.py`, from a model.zip downloaded by hand). Feet
  and days, steady with no storage, 7.2 million cells, SFR, RIV, DRN, GHB, IBOUND heads and MNW2 wells as MAW.
  Its tests read the converted files and skip until it is fetched.
- Lakes follow the stream precedent (Andrew): SWAT+'s reservoir owns the water, MODFLOW 6's LAK is the face, active
  within the day from SWAT+'s stage (A) or at a fixed stage (B). Both checked through the API; not built until
  swatplus-bmi exposes reservoirs (docs/requests.md, 6).
- Large users and irrigation, MODFLOW first (Andrew): groundwater withdrawals come out of MODFLOW 6's wells. In
  two-way mode a SWAT+ project that irrigates or allocates water from its own aquifer is refused
  (`swatplus.aquifer_withdrawals`): that aquifer only holds what it passed to MODFLOW 6. Irrigation pumped from the
  model's wells needs swatplus-bmi to report HRU irrigation (docs/requests.md, 7).
- A MODFLOW 6 model in its own units, converted at each link (Andrew's choice over rescaling the model): feet,
  meters or centimeters, and seconds, minutes, hours or days, from DIS and TDIS, or stated in `[modflow6]
  length_units` and `time_units` where the model leaves them undefined (as mf5to6 does); a run that doesn't state
  them, or states them otherwise than the model, is refused. `Modflow6.get` and `set` convert every value a link
  reads or sets by its dimension (recharge, stream exchange stages, conductances and flows on RIV, DRN and SFR,
  wells, the soil link, heads, every package's flow and storage, transport concentrations and mass), so the ledger
  stays in cubic meters; a real value of unknown dimension is refused, and a model in meters and days converts
  nothing. Maps on a grid in feet come out in square meters and meters. SFR's Manning's constant is checked for the
  model's units. `basinledger check` prints the units and their factors (`Basin.check(..., units=[])`). Twins in
  feet, seconds and centimeters give their meters twin's values and, coupled to SWAT+, its ledger.
- A model's own stress periods in daily steps: a run rewrites the TDIS of its copy so every step is one day and
  every period is kept (`coupling/timesteps.py`, `daily_steps`): monthly or seasonal periods of one step, or of
  steps growing by a factor, run daily with each period's input as given. Periods that aren't whole days end
  on the nearest day (at most 12 hours off, reported); a period shorter than that is refused; adaptive time stepping
  is left out. The start-up says what was rewritten, and notes a TDIS start date that isn't the run's. A one-period
  model of longer steps now restarts. The synthetic foreign model in five growing steps a month gives its daily
  twin's run.
- The mover in the SFR line-up rule: movers read from their files (`coupling/mover.py`, a model's own or an
  exchange's), each move between SFR reaches checked as a connection and, lined up, cut each day (its value set to
  move nothing, for each type). A move within a channel, out of a coupled channel to anything but another channel's
  top reach, or into a channel from a drain, lake or well is refused by name; moves among the model's own entries
  stay the model's. Pleasant Lake's exchange mover lines up on the parent's side.
- Restarts of a copied MODFLOW 6 model with several stress periods (`timesteps.remaining_days`): the periods over
  left out, the current one shortened, every input file's period blocks renumbered and its time series moved back,
  all as text. Restarted runs of the synthetic foreign model, alone and coupled, match the unbroken run bit for bit.
- One groundwater model of a simulation with several coupled: what crosses its GWF-GWF exchanges to the others is
  booked as water from or to outside (`groundwater:boundary:gwf-gwf_<n>`), so its daily closure holds, and the
  start-up check notes each exchange. The synthetic foreign model takes a neighbor (`neighbor=True`). Coupling
  several models together is proposed in the design, not built.
- Wells the model doesn't have: `[[wells]] add = true` puts a user's well in a WEL package Basin Ledger adds to the
  run's copy (`existing.add_wells`), its rate set every day; a package name the model has, a cell in the wrong form
  and two added wells at one cell are refused.
- A recharge package for a model without one: `[recharge] add = true` adds an RCH package of Basin Ledger's own on
  the recharge map's cells to the run's copy (`existing.add_recharge`).
- Storage for a model handed over steady (`[modflow6] storage`, `existing.add_storage`): a model with no storage
  package gets one of Basin Ledger's own in the run's copy (SY, and SS per meter in the model's units), transient;
  `storage = {}` makes a model's own steady periods transient. A steady model without it is noted.
- Multi-aquifer wells as users' wells: `[[wells]] well = <n>` names a MAW well by its number in place of a cell;
  its rate is set each day and what it pumped delivered, booked from the aquifer (its connections) and from the
  wellbore (`QSTO`).
- Several groundwater models coupled together (`[modflow6] models`, `modflow6.Models`; the config chosen by Andrew,
  Nov 15): each model a view through the one libmf6, their cells in one sequence, so one recharge
  map (with a `model` column) and the wells take cells of any; each model's accounts, storage and closure in the
  ledger, and a GWF-GWF exchange between coupled models booked inside the groundwater. The stream exchange, a lake
  and head outputs name their model; transport, rivers, the soil link and an added recharge package are refused
  with several models.
- Streams in several coupled models (`exchange.StreamExchanges`): an exchange map whose rows name more than one model
  runs each model's channels through its own package, and the SFR line-up rule lines up the mover between models
  (a coupled channel's last reach into another model's coupled top reach) and cuts it. Pleasant Lake's inset and
  parent line up with an outlet at the inset's edge.
- Lakes (`coupling/lakes.py`, `[[lakes]]`; needs swatplus-bmi 0.11.0): a SWAT+ reservoir holds a MODFLOW 6 lake's
  water and LAK is its face to the aquifer, as SFR is a stream's. Each day the lake is set from the reservoir, A
  active within the day from the reservoir's starting volume with its day's water in and out, or B at a fixed stage,
  and its leakage is the reservoir's groundwater exchange the next day (`lake:<reservoir>:due`, `applied`,
  `shortfall`, `to_aquifer`). The stage is LAK's own at SWAT+'s volume: its table, or its connections as MODFLOW 6
  computes a lake's volume, inverted. A coupled lake's outlets are cut each day (SWAT+ routes its release) and
  checked; an outlet from a lake not coupled into a coupled one, and a reservoir with its own seepage on, are
  refused.
- Irrigation pumped from MODFLOW 6's wells (`coupling/irrigation.py`, `[irrigation] wells`; needs swatplus-bmi
  0.11.0, `land_irrigation_water__volume_flow_rate`): each day the water SWAT+'s irrigation put on each mapped HRU is
  pumped that day from the `[[wells]]` the map names, in their shares (`irrigation:pumped`,
  `irrigation:well:<name>`); irrigation on HRUs not mapped stays water from outside (`irrigation:from_outside`).
  Each HRU's irrigation sources are read from its land use's schedule and decision tables, and a mapped HRU that
  irrigates from a SWAT+ channel, reservoir or aquifer, or through water allocation, is refused.
- A synthetic model in someone else's style (`examples/synthetic/existing.py`, `existing.toml`): a rotated two-layer
  grid with inactive cells, monthly stress periods of daily steps, its own recharge, creek, tile drains, regional
  boundaries, city wells and riparian ET. Coupled both ways, the ledger closes every day across the periods, on DIS
  and DISV alike. It can be written in other units (`length_units`, `time_units`, and `state_units=False`
  to leave them undefined), as twins for the unit conversion.

## 0.7.0 (2026-11-11)

SFR's reaches built from SWAT+'s channel lines, and `basinledger check`. Needs swatplus-bmi 0.9.0, as 0.6.0
did.

- SFR reaches for the exchange, built from SWAT+'s channel lines (`coupling/sfr.py`): `channel_reaches` cuts each
  channel's line into reaches on a structured or vertex grid, in order downstream; `add_sfr` writes the package the
  exchange takes (reaches chained within each channel only, Manning's constant for meters and days); and
  `write_reach_map` writes the `object, reach` map. The streambed's numbers come from the study; a streambed rising
  downstream is refused, a flat one needs `min_slope`. Needs shapely: the new `gis` extra. The synthetic SFR example
  is built with it.
- `basinledger check basin.toml` (`Basin.check`): starts the models, has MODFLOW 6 read its first day, builds every
  link, and lists every problem the start-up finds, without running a day; exits with 1 if there are any. A rule's
  cell is now checked at start-up rather than on the first day it's read.
- The design note's principles: Basin Ledger builds and checks the links between models, never the models.

## 0.6.0 (2026-11-11)

The two-way exchange through SFR, and calibration parameters with PEST++ IES files. Needs swatplus-bmi 0.9.0, as
0.5.1 did.

- The two-way exchange through MODFLOW 6's streamflow routing package (`[exchange] package` an SFR package): each
  coupled channel's water goes in at its top reach, SFR computes the stages (Manning's equation) and the leakage
  inside the solve, so a reach can't lose more than it carries, and the channel's net exchange goes to SWAT+ the next
  day, as with RIV (`exchange:<channel>:sfr_inflow`). SWAT+ stays the only model routing between channels: reaches
  connected across channels, a channel with more than one top reach, diversions, the mover, SFR's storage option and
  a Manning's constant for other units than meters and days are refused at start-up, as are `limit = false`,
  `[rivers]` on the SFR package and transport with an SFR exchange. Maps can give reaches by number (`object,
  reach`). The synthetic example `sfr.toml`; restarts match the unbroken run bit for bit.
- Calibration parameters written into a run's copy of the models' files before they start
  (`calibration.apply_parameters`): SWAT+ through its own `calibration.cal` (swatplus-bmi 0.9.0, which refuses
  changes SWAT+ 62.0.1 wouldn't make as asked), with targets like `cn2:pctchg` or `awc:absval:layers=1-2`; MODFLOW 6
  as multipliers on `npf.k`, `npf.k22`, `npf.k33`, `sto.sy`, `sto.ss`, `riv.cond`, `drn.cond`, `ghb.cond`, `sfr.rhk`
  and `sfr.man`, everywhere, by layer or by zone (`[calibration] zones`). The example's own set (`[calibration]
  parameters`) is applied on every run, with a calibration's values in place of any it names; `Basin(...,
  parameters=...)`. Water users' parameters, and parameters for a model the example doesn't run, are refused.
- PEST++ IES files (`calibration.write_pest_files`): the control file, a template of the parameter table and the
  instructions for the simulated values, with `python -m basinledger forward` (new) as the model command, each
  worker running in its own folder (`--run-folder`).

## 0.5.1 (2026-11-11)

Needs swatplus-bmi 0.9.0. Its exchange protocol changed in 0.8.0, so a SWAT+ built by an earlier swatplus-bmi has to
be built again (`uv run swatplus-bmi build --jobs 2`). No changes to what Basin Ledger computes.

- swatplus-bmi 0.9.0 required (0.7.0 before); the full suite passes on it unchanged.
- A SWAT+ built by another swatplus-bmi: the protocol error now says to build it again.

## 0.5.0 (2026-11-10)

MODFLOW 6 vertex grids. Needs swatplus-bmi 0.7.0, as 0.4.0 did.

- MODFLOW 6 vertex grids (DISV): maps (`object, layer, icell2d, ...`), wells, head outputs and drawdown rules
  (`[layer, icell2d]`) name a vertex grid's cells, next to a structured grid's `layer, row, col`; existing configs are
  unchanged. `Modflow6.node` reads the grid from MODFLOW 6's discretization and refuses a cell in the other grid's
  form, outside the grid (a column past the edge used to wrap to the next row) or inactive; a config's cells must be
  two or three integers. `add_transport` copies a DISV grid. The synthetic example runs on a refined DISV grid
  (`examples/synthetic/disv.toml`, `model.build_small_disv`), and the Plaster Creek geometry helpers write icell2d
  maps from a vertex grid.

## 0.4.0 (2026-11-09)

Weather from a run's first day, and groundwater up into the soil. Needs swatplus-bmi 0.7.0; a SWAT+ built with an
earlier swatplus-bmi has to be built again (`uv run swatplus-bmi build --jobs 2`).

- Weather into SWAT+'s gage records (`[weather]`, `weather.py`; swatplus-bmi's `set_weather`, and 0.7.0's
  `project.write_weather`): a series per gage from a CSV per variable (precipitation, temperatures, solar radiation,
  humidity, wind), and a scenario's change (`[weather.change]`: factors and temperature shifts, one value or 12
  monthly) on the series or the project's own records. A fresh run's first day (two for precipitation), which SWAT+
  reads before it first pauses, is written into the run's copy of the gage files before it starts, and the rest set
  through the BMI, so the run is the series from its first day; after a restart, the series is set from the first day
  SWAT+ hasn't read, so a case from a warm-up takes its own weather a day later (two for precipitation). A series that
  ends before the run stops it, rather than falling back to the files (decided Nov 9, 2026, as was writing the first
  days). Water users on a SWAT+ station's weather read the series. `from_grid` maps gridded daily values to gages, by
  nearest cell or by the cells under each gage's HRUs.
- Groundwater up into the soil (`[groundwater_to_soil]`, `coupling/gwsoil.py`; swatplus-bmi 0.7.0's
  `soil_layer_water__groundwater_inflow_rate`): where MODFLOW 6's water table rises into an HRU's soil profile, water
  leaves the cell by a drain at the profile's bottom (`rule = "drain"`) or by SWAT+ gwflow's rule (`rule = "gwflow"`),
  optionally no more than the layers' room (`cap = "room"`), and goes into the HRUs' layers below the water table the
  next day. The rule and the cap have no default; the examples use `drain` and `none`, chosen Nov 9, 2026 (the drain
  departs from gwflow's published rule; its conductance is calibrated [A]). Booked as `gw_soil:sent`, `due` and
  `received`; the whole-basin balance and the capture of pumping count it.

## 0.3.0 (2026-11-08)

Recharge HRU by HRU. Needs swatplus-bmi 0.6.1, whose `finalize` waits for a branched run's SWAT+ to exit, so its
summary files, which the whole-basin balance reads, are written before it returns. A SWAT+ built with a
swatplus-bmi before 0.6 has to be built again (`uv run swatplus-bmi build --jobs 2`): 0.6's exchange protocol is 4.

- Recharge HRU by HRU (`[recharge] source = "hru"`): each HRU's percolation out of its soil profile (swatplus-bmi
  0.6.0's `soil_water__percolation_rate`) on the cells under its ground, in place of one rate per aquifer. Each HRU's
  map rows are scaled to its area in SWAT+ (`AreaMap.conserving`), so the volume sent is percolation times HRU area,
  exactly, and the driver holds it to SWAT+'s own aquifer recharge every day (`recharge:swat_aquifers`). The aquifer
  path stays the default.
- `mapping.pixel_rows`: raster HRUs (land cover, soil and slope classes) on a structured grid, each pixel split
  exactly among the cells it overlaps.
- A SWAT+ project with no channels runs (Ames_sub1), and the empty-soil warning reads `soil_plant.ini` headers in
  capitals.

## 0.2.0 (2026-11-07)

Conservation across every link, the checks that hold a coupled run to it, stream temperature and groundwater
transport. Needs swatplus-bmi 0.2 and, for water users, waterledger-models 3.11.

Conservation across links (docs/design.md):
- Recharge keeps the surface model's volume: the area check is on by default (1e-6), and what a map adds or can't
  place is booked as `recharge:by_the_map`.
- Water from outside the models is its own account: each MODFLOW 6 package's flow on entries no link carries
  (`groundwater:boundary:<package>`) and the release from storage (`groundwater:storage_release`).
- The two-way exchange goes through swatplus-bmi 0.2.0's channel groundwater exchange, with river stage from SWAT+'s
  channel depth (`stage = "surface_depth"`), and is limited by supply inside MODFLOW 6's solve: a channel never loses
  more than it carries that day. On by default.
- Drains coupled to channels (`[exchange] drains`): seepage reaches the streams the next day, booked as
  `exchange:<channel>:seepage`.
- The coupling's settings are checked at start-up (SWAT+ on a daily step, two-way aquifers passing recharge through,
  no channel transmission loss, MODFLOW 6's recharge package one entry per cell), and a wrong one stops the run.
- `Basin.spin_up`: a start consistent with the coupling, cycling the first year until the year's release from
  storage is within a tolerance of its recharge.
- Warnings, not stops, for a start that can drift: soils that start empty (`StartWarning`), and a warm-up whose soils
  are still changing by more than 12% of its last year's precipitation (`warm_up.json`).

Checks and analysis:
- `balance.basin_balance`: SWAT+'s land, channel and lake budgets, the links and MODFLOW 6's close together over a
  run; `balance.soil_water_trend`.
- `analysis.capture`: a case's extra pumping as the extra release from storage, the water the streams lose and the
  extra boundary inflow, every day; `analysis.concentration_change` at low flow.
- `analytic`: Glover and Balmer (1954) stream depletion, by superposition, and Ogata and Banks (1961) for a column.
- Scenarios from a shared warm-up (`scenarios.warm_up`, `scenarios.run_case`): a case with no change matches the
  unbroken run bit for bit.
- A study can wrap the surface model (`wrap_surface`) to hold or replace a value through BMI each day.

Stream temperature and water quality:
- Stream temperature as a reach heat balance (`temperature.py`): inflows mixed by volume, groundwater discharge at a
  stated temperature, drains' seepage at the runoff's temperature, and SWAT+'s equilibrium exchange with the air
  integrated exactly. A user's return carries its heat (`route:<point source>:heat_m3C`).
- Groundwater transport (`[transport.<species>]`, `coupling/transport.py`): a MODFLOW 6 GWT model per species, its
  mass in the ledger every day and its closure held to 1e-6; restarts carry the concentrations.
- A user's intake concentration (`water_user_intake_water_<species>__mass_concentration`) is the aquifer's at its
  well, the day before.

Water users:
- Users run on SWAT+'s weather: hourly air temperature from a station's daily minimum and maximum, and its humidity.
- A user's other outputs are booked each day: a power integrated to MWh, an amount of time as the day's increase in a
  running total, anything else as the day's mean.
- `generic.py`: a user from a reported daily series (withdrawal, consumption, return, provenance).
- A user's input names are read after the component is initialized, as BMI intends.

SWAT+ and MODFLOW 6:
- Point sources can be added to a SWAT+ project that has none.
- Print settings are edited with `use_obj_labels` on, since SWAT+ 62.0.1 otherwise reads object rows by position.
- `Modflow6.solve_day` with a callback now solves every solution, not only the first, so a transport model is solved.

NextGen:
- MODFLOW 6 under a NextGen replay: recharge from CFE's percolation per catchment, river stage from t-route's depth
  (`[rivers]`), base flow per flowpath.
- Area maps run in reverse (cells to catchments) and list cells outside the basin.

Calibration: USGS daily values from the Water Data API, recession ratios and the Eckhardt base flow filter.

Examples: Plaster Creek's groundwater model (MODFLOW 6 from public data) and demo, the campus on its own well against
utility water; the Michigan cold-stream screen; the synthetic transport and intake examples.

## 0.1.0 (2026-11-04)

First release.

- A daily driver for coupled models through BMI, with a ledger that enters every transfer as sent and as received
  and stops a run on any day they differ.
- Surface models: SWAT+ live through swatplus-bmi, or a finished NextGen (NGIAB) run replayed daily.
- MODFLOW 6 through libmf6 and modflowapi: SWAT+ recharge in, wells, and the two-way stream-aquifer exchange through
  the river package, with SWAT+'s aquifer passing recharge through.
- The water-user interface: any BMI component reporting withdrawal, consumption and return (and optionally gain,
  storage, loads, return temperature, electricity), integrated from hourly to daily, its balance checked every step.
  CoolingWaterBmi plugs in by role.
- Routes (wells, SWAT+ intakes and point sources, outfalls, offsite), utility chains, and feedback rules
  (curtailment, dry mode, drawdown limit).
- Restarts from a saved day, matching unbroken runs bit for bit.
- Calibration records per model, statistics, and a forward model; applying parameters and PEST++ are planned.
- Examples: synthetic (Osu_1hru with small MODFLOW 6 models) and Plaster Creek, Michigan (calibrated NextGen
  streamflow).

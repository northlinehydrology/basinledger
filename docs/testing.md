# Testing Basin Ledger (written Nov 6, 2026, before the tests it plans)

Basin Ledger is only useful if its couplings move water, heat and mass between models without making or losing any,
and without the models fighting. Andrew: "It is extremely important that basinledger WORKS." This note says how the
tests show that, what they cover now, and what is still missing. A study's coupled model found the gaps: its
first coupled run passed every ledger pair and still made or lost water at four links (design.md, "Conservation
across links").

## What a test has to show

1. **Nothing is made or lost at a link.** Every crossing of a model boundary is booked as sent and received, and the
   two agree. Water from outside (a supply, a fixed head, recharge where no surface model runs) is its own account.
2. **Each model's own budget closes**, and the ledger agrees with it.
3. **The coupled answer is right where an independent answer exists**: an analytic solution, a closed energy or mass
   balance, a model run alone.
4. **The models run as their developers ship them**, with only the settings coupling needs, checked at start-up.
5. **Every function works on a real basin**, not only on the synthetic one, with the effects going the way physics
   says they must.
6. **A result doesn't change unless something meant to change it did.**

## Tiers

| Tier | What | Where | When |
|---|---|---|---|
| 0. Units | pure functions: maps, the ledger, the supply limit, the heat balance, the chain, rules, statistics | `tests/`, no models | every pull request (CI) |
| 1. The run is a test | invariants the ledger checks every day of every run, which stop the run when broken (below) | the driver | every run, any example |
| 2. Synthetic integration | each function on the synthetic example (Osu_1hru and small MODFLOW 6 models), end to end | `tests/`, marked `slow` | every pull request (CI) and nightly |
| 2a. Identical to the reference | every synthetic example's ledger and series, 15 days, identical to the byte to the reference recorded for this platform and these builds (`tests/golden.py`); a change meant to leave the numbers alone passes it as it stands, and one meant to move them records the references again in a commit of its own | `tests/test_golden.py`, `tests/golden/<platform>/`, marked `slow` | every pull request where the builds match the references' (they skip, naming what differs, elsewhere) |
| 3. Independent answers | the coupled result against an analytic solution or another closed budget | `tests/` | CI |
| 4. Faithfulness and settings | each model unchanged but for the coupling's settings; wrong settings refused; a start that can drift warned of | `tests/` (and swatplus-bmi's own suite) | CI |
| 5. Real basins | every function on a real coupled model: a scenario matrix from a shared warm-up, each run closing, the effects in the right direction, the numbers recorded | the study's own repository, not here | on demand, after a change to the engine |
| 6. Regression | tier 5's recorded summary compared with the last accepted one, with tolerances | the study repo | on demand |
| 7. Reproduction between versions | a run made with one version of the tools (Basin Ledger, swatplus-bmi, SWAT+, MODFLOW 6) made again with another: `series.csv` and `ledger.csv` the same to the bit, or each difference measured (`basinledger compare`) | the study repo, with Basin Ledger's tool | after every upgrade |

Tier 5 lives in the study, not in Basin Ledger, because the models are the study's (Basin Ledger is a tool, not a
study). Its results are screening runs: the study's calibration stopped short of its targets, so it tests the engine,
not the basin.

## Tier 7: reproduction between versions

A new version of a tool should change a study's numbers only where it means to. Tier 6 compares summaries within
tolerances; tier 7 asks more: one short case of the study (a warm-up and a scenario, or a try run of the coupled
models) is run again with the new versions into its own folder, from the same inputs, and the two runs' `series.csv`
and `ledger.csv` are compared column by column (`reproduce.compare_outputs`, `basinledger compare OLD NEW`, exit code
1 on any difference). The driver writes every value with `repr`, so the comparison is of the floats' bits: a sign
of zero counts. Where a release means to change a result, the check names the columns that moved and by how much,
and the release notes say why. A study's Nov 15 upgrade (swatplus-bmi 0.10.0 to 0.11.0) was checked this way, its
base and campus cases the same to the bit. The tool's own test runs the synthetic example twice: bit for bit.

## A model's C++ wrapper, tested in a coupled run

A BMI wrapper written in C++ is tested here in the place of its Python one, so it meets a whole coupled basin: every
variable the links read and set, day after day, with MODFLOW 6 and water users answering. `basinledger check-cpp
basin.toml --swatplus LIBRARY [--days N]
[--restart DIR]` (`cppbmi.py`) runs the config twice, with SWAT+ through swatplus-bmi's Python
wrapper and through its C++ library (`libswatplusbmi`). Both drive the same SWAT+ executable, so the two runs should be
the same to the bit: `series.csv`, `ledger.csv`, and each file SWAT+ wrote, but for the time of day in two of them. It
exits with 1 if anything differs, or if the C++ run stops where Python's didn't.

- **What it takes.** A C++ compiler, on macOS or Linux, and the library built from the swatplus-bmi whose SWAT+ is
  installed: the library refuses an executable built from other sources. The study's config isn't changed, and both runs
  go in a folder of their own.
- **How small an error it finds.** One part in 10^7 on the exchange set into the channels shows in the ledger. SWAT+'s
  printed files, with four digits or so, don't show it. One part in 1000 stops the run: the ledger's pairs don't agree.
- **Same-day exchange and restarts.** With `[exchange] timing = "same_day"` the probe is a branch of the C++ model.
  `--restart DIR` carries both runs on from a state a run saved (`basinledger run --save`). A state saved with either
  wrapper restarts with the other. These need the library from swatplus-bmi 0.30.0.
- **What it can't run yet.** `[weather]`, and a warm start with the run's own parameters (`restart_parameters = "own"`):
  swatplus-bmi's C++ wrapper has neither. Such a run is refused before it starts, as is one that needs a function an
  older library hasn't got.
- **Another model's wrapper.** `CppBmi` takes any library that exports `bmi_model_create`, `bmi_model_destroy` and, for
  objects by name, `bmi_model_object_names`. Branches and saved states take four more (`cppbmi.py` lists them). SWAT+'s
  is the one C++ wrapper so far, and `[swatplus]` the one slot that takes one.

`tests/test_cppbmi.py` holds seven synthetic examples to it on every pull request, with the two-way one on the same day
and restarted.

## A coupled basin with no Python in it

[examples/cpp](../examples/cpp/README.md) is SWAT+, MODFLOW 6 and a water user coupled two ways in one C++ program, on
the synthetic two-way example. `examples/cpp/check.py` runs it and Basin Ledger on the same inputs. Over the example's
14 years (5,113 days) the channel's flow, the well's head, the stream-aquifer exchange, what the channel owes and the
plant's water are the same to the bit; totals over the model's 100 cells, added in another order, agree to about 15
digits. `tests/test_cpp_coupled.py` holds a year of it to that on every pull request. It is the same
method written a second time, so a slip in either program shows as a difference. A fault in the method itself would be in
both.

## Tier 1: what every run checks

- every ledger pair (sent = received), each day, to its tolerance: recharge (and, HRU by HRU, the percolation sent
  against SWAT+'s own aquifer recharge); routes (requested = delivered +
  shortfall); the exchange (due = applied + shortfall, the shortfall owed and carried into the next day's due);
  each user's balance (withdrawal + gain = consumption +
  return + storage change); the utility chain;
- accounts that must stay zero: SWAT+'s aquifer outflow in two-way mode;
- over the run, on its last day (`Basin.check_link`, `tests/test_link_check.py`): the stream exchange's link, MODFLOW
  6's exchange with the coupled channels = what SWAT+ applied + what is in transit, and what the channels still owe
  the aquifer beyond each one's largest day's loss no more than `[exchange] owed_tolerance` (1%) of the water the
  link exchanged; a run that fails raises `LinkNotClosed`;
- MODFLOW 6's closure against the day's gross flow, to 1e-6 (`groundwater:closure_share`);
- with transport, each species' mass: recharge's as sent and received, each coupled channel's losses as sent and
  received, and the closure against the day's gross mass flow, to 1e-6 (`transport:<species>:closure_share`);
- recharge mapped on each aquifer's own area (`area_rtol`, 1e-6 unless an example turns it off and says why), and
  what the map added or couldn't place booked as `recharge:by_the_map`;
- start-up: every transport model configured, its recharge and coupled rivers AUX sources in SSM, no decay;
- start-up: SWAT+ on a daily step; in two-way mode its aquifers passing recharge through, nothing in
  `calibration.cal` turning them back on, no channel transmission loss; MODFLOW 6's recharge package one entry per
  cell, no multiplier.

## Coverage now, and the gaps

| Function | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| recharge, one-way | yes | yes | yes | MODFLOW 6 budget | pass-through storage | study |
| recharge HRU by HRU | yes (pixel overlay, conserving map) | yes (made = SWAT+'s aquifer recharge) | yes (Osu_1hru; Ames_sub1's 12 HRUs, placement) | MODFLOW 6 budget | SWAT+'s aquifer recharge | study |
| recharge delay (`[recharge.delay]`) | yes (exact daily solution, closure, steady fill, annual swing and lag, tau by zone and cell, multipliers, refusals) | yes (sent = released + store change; received = released) | yes (Osu_1hru by aquifer and HRU by zone, restarts, monthly steps) | MODFLOW 6 budget, the store applied offline | yes (refused with transport or salt, and across a restart's change of setting) | |
| unsaturated zone (`[recharge.uzf]`) | yes (every start-up refusal on a model built to fail it; the chain into layer 2; layer 2 confined gives nothing; restarts alone) | yes (sent = to UZF + to recharge; to UZF = applied; applied = to the water table + storage change + rejected within closure; received = recharge's + UZF's) | yes (Osu_1hru over a three-layer aquifer, two years; restarts bit for bit; the delay on the other cells; UZF in the basin beside a ring on the store, each cell's share checked on both sides of the seam every day, and the ring switched to UZF) | MODFLOW 6 budget (UZF's own to ~1e-7) | yes (steady periods, transport, a replay and own steps refused; a restart's change of setting) | |
| unsaturated zone's mass (`[recharge.uzf]` UZT, `[recharge.delay]` with transport) | yes (the store well mixed: a store and inflow at one concentration stay at it; tau = 0 passes through) | yes (sent = to UZT + to recharge; to UZT = applied; UZT's applied = to the water table + storage change + rejected within closure; to recharge = the store's released + change; received = recharge's + UZT's) | yes (nitrate over Osu_1hru and the three-layer aquifer, two years; the nitrate arriving after the water; UZT beside the store, each cell's mass going one way; tau = 0 the same as no store; restarts bit for bit) | MODFLOW 6 budget (UZT's own to ~1e-15) | yes (no UZT, a wrong name, salt, a replay with the delay, the steady start) | |
| two-way exchange, supply limit, drains | yes | yes | yes | MODFLOW 6 budget | settings | study |
| groundwater up into the soil | yes (cell to HRU to layer split, drain elevation) | yes (sent, due, received) | yes (Osu_1hru, each rule and cap, restarts) | MODFLOW 6 budget, SWAT+'s gwsoilq | the config names a rule and a cap | |
| calibration parameters and PEST++ files | yes (targets, multipliers by where, by pilot point (kriging weights; each point's value at its cell, the field as kriged), refusals, file agreement; observation kinds and their dates, log flow's floor, base flow from the ledger or the rivers, ET over land and lakes, a month or year only whole, Eckhardt by month; weights balanced by family: each its share, the objective kept, a study's rule for ET by a nominal error reproduced, refusals; on_bounds; the median member, linear and log; a restart's files, options and NOPTMAX, with and without a rerun; the ensemble's pinned parameters and collapsed spreads by iteration, and the command's exit code) | | yes (a zero change and a multiplier of one = the plain run; restarts; the forward model's base flow and a year of ET; the median member run and scored by period) | | parameters for a model not run refused | |
| SFR reaches from channel lines | yes (both grids, order, lengths, refusals) | | yes (the synthetic SFR example is built with it) | | | |
| `basinledger check` | yes (several problems listed, knock-ons not; a run's start-up hooks) | | | | yes (exit codes) | |
| two-way exchange through SFR | yes (inflow at the top reach, refusals, map rows by reach) | yes | yes (Osu_1hru, three years; restarts) | MODFLOW 6 budget | no reach loses more than it carries | |
| lakes at a fixed stage | yes (refused packages, the map onto some channels) | yes (in the exchange's pairs) | yes (Osu_1hru with RIV and SFR, three years; restarts; zero conductance = no lakes) | MODFLOW 6 budget, the whole basin | no more taken than the channel has; refusals at start-up | |
| vertex grids (DISV) | yes (cells to nodes, forms refused, map rows) | yes | yes (refined two-way with a rule and transport; uniform DISV = DIS) | MODFLOW 6 budget | | |
| an existing MODFLOW 6 model: what is taken over, maps on its grid | yes (roles, refusals; HRU and channel maps on a rotated DIS and DISV grid with inactive cells, unreached entries, length checks, SFR reaches; LAK, MAW and SFR inputs set through the API) | yes (the model's boundaries booked from or to outside) | yes (Osu_1hru on a foreign model across monthly stress periods; DISV = DIS) | MODFLOW 6 budget | yes (a second recharge package refused; the check's list) | |
| SFR line-up rule, and B at a fixed stage | yes (lined up and cut, a confluence inside a channel, the model's own tributary, not one chain, confluences listed; B's entries, stages and loss held to inflow) | | yes (B on Osu_1hru, a year) | SFR's own flows | yes (modes refused where they don't apply) | |
| a published model as given (Pleasant Lake, once fetched) | | yes (read, both models listed, line-up with its own lines, confluences, the exchange's mover read and cut, first day solved) | | | yes (the inset's streams moved to the parent refused by name; its 85 monthly periods rewritten to daily steps) | |
| a published NWT model converted (Kalamazoo, once fetched) | yes (packages, feet and days, steady, sizes, its Manning's constant for feet, from the converted files) | | | | | |
| a model in its own units, converted at each link | yes (units read, stated where undefined, conflicts, years and unknown dimensions refused; twins in feet, seconds, centimeters and hours: MODFLOW 6 alone, SFR routed and at a stage, solute mass, maps on DIS and DISV, a restart's simulation) | yes (recharge, wells and the model's own well across each converted link) | yes (the synthetic foreign model coupled 75 days in feet and days, and in feet and seconds stated in the config: the meters twin's ledger to 1e-6) | MODFLOW 6 budget | yes (the check's units line; unstated units a problem) | |
| a model's stress periods in daily steps | yes (TDIS rewritten: monthly and growing steps, whole-day ends with nothing building up, hours, units undefined or stated, ATS left out, too-short periods refused, start date, a one-period restart, Pleasant Lake's 85 periods; MODFLOW 6 alone gives the daily twin's heads) | | yes (the synthetic foreign model in five growing steps a month coupled 75 days: the daily model's ledger) | MODFLOW 6 budget | yes (the check's notes: what was rewritten, a start date not the run's) | |
| the mover in the SFR line-up rule | yes (movers read from model and exchange files, period blocks; a move between channels and from the model's own reaches cut, each of four types each day; a move into a channel's middle refused for A and run as B; within a channel, out to the model's own reaches or a drain's into a channel refused) | yes (the cut water leaves SFR as its external outflow) | | MODFLOW 6's SFR budget | yes (each refusal names the mover and its move) | |
| restarts with a model's own lake and MAW well | | | yes (the synthetic foreign model's pond and an idle farm well restarted at day 30 of 60: lake stage, well head, heads and ledger bit for bit; 1.47 m off without the saved state) | | | |
| restarts across stress periods | yes (period blocks renumbered wherever the restart falls; time series and time-array series moved back; the synthetic foreign model cut in its second month; MODFLOW 6 alone with a well on a time series = the unbroken run, bit for bit) | | yes (the synthetic foreign model handed over as a folder, saved on February 10th and restarted: the unbroken run's ledger and heads, bit for bit) | | | |
| one groundwater model of a simulation with several | | yes (the GWF-GWF exchange booked as from or to outside) | yes (the synthetic foreign model with a neighbor, coupled 75 days: the closure holds every day) | MODFLOW 6 budget | yes (the check's note on each exchange) | |
| wells and recharge the model doesn't have (`add = true`) | yes (the settings read, a value not true or false refused) | yes (the added well delivers what its user asks; the added recharge receives what SWAT+ made) | yes (a second plant on an added well, and a model without recharge, coupled 75 days: the ledger closes) | MODFLOW 6 budget | yes (the check's notes and table; a name the model has, a wrong cell form, and a recharge package added beside the model's own refused) | |
| storage for a model handed over steady (`[modflow6] storage`) | yes (a STO added, SS per foot; a model's own steady periods made transient; Kalamazoo's files) | | yes (the synthetic model handed over without storage, coupled 75 days with and without it: the ledger closes) | MODFLOW 6 budget | yes (missing or out-of-range values, values beside the model's own, undefined units refused; a steady model noted) | |
| multi-aquifer wells as users' wells (`well = <n>`) | yes (the settings read and refused) | yes (what it pumped is what was asked; connections and wellbore add to it) | yes (a farm well through both layers, 75 days: the ledger closes) | MAW's own budget | yes (a package that isn't MAW refused; its connections Basin Ledger's) | |
| several groundwater models coupled together (`[modflow6] models`) | yes (cells in one sequence, a cell by its model, a package in both; the settings read and refused; streams in both models with the supply limit; each model's drains and lake back to its own channel; Pleasant Lake's inset and parent lined up through the mover) | yes (each model's recharge share as the map's; the exchange between them inside the groundwater) | yes (the synthetic model and its neighbor both coupled 75 days: each model's closure and the whole's; a restart to the last digit; a recharge package added in both; river stages from SWAT+'s depth in both; groundwater up into the soil from both) | MODFLOW 6 budget per model | yes (both models' packages listed; a model not in the simulation refused) | |
| one channel in several models (`tests/test_cross_model_channels.py`) | yes (a model cut in two against the whole one, MODFLOW 6 alone, 30 days of plenty, little and no water: heads, each channel's exchange, seepage, lake flow and depth lowered the same to solver precision; a model with drains and no river package) | yes (each model's part adds to the channel's exchange; no day's loss over the models more than the channel has) | yes (the cut model on Osu_1hru, 200 days: the whole model's ledger, 80 of them at the limit; a restart to the last digit; an inset refined 3 to 1 with the channel in and out of it; a wellfield on both sides of the edge) | the whole model | yes (a channel split through SFR, models solved apart, and drain rows in a model without the package refused; each shared channel noted) | |
| lakes (`[[lakes]]`, forms A and B) | yes (the lake's volume at a stage is MODFLOW 6's own storage over a day, and inverts; MODFLOW 6's smoothing; a table read; a reservoir's own seepage read) | yes (each day's leakage reaches the reservoir the next day, as SWAT+ took it) | yes (a pond on the synthetic model and Osu_1hru with a reservoir, both forms, 75 days: the ledger closes) | MODFLOW 6's lake storage (QSTO) | yes (a wrong form, reservoir, package or lake number, outlets, and the reservoir's own seepage refused; LAK listed as Basin Ledger's) | |
| irrigation pumped from wells (`[irrigation]`) | yes (each HRU's sources from its schedule and tables, the map and its shares read) | yes (the paddy's irrigation pumped from its wells in their shares, each well delivering what it's asked) | yes (Osu_1hru's first irrigated days on the synthetic model: the ledger closes) | MODFLOW 6 budget | yes (an HRU irrigating from a channel, an unknown HRU or well refused; unmapped irrigation noted) | |
| closed depressions (`[kettles]`) | yes (the depressions file and floors read and refused, shares by class, the cells taking exactly what was taken, the water table under a footprint with dry cells, config refusals) | yes (`kettles:due` = `:taken` = `:sent`, `kettles:sent` in `recharge:received`) | yes (Osu_1hru one-way at shares 0, 0.5 and 1 and none: 0 identical to no kettles, the outflow short by what was taken, the basin balance closing; two-way at 0.5 with a floor, the depression switched off as the water table reaches it; calibration setting a class's share) | MODFLOW 6 budget | swatplus-bmi's own suite (0 every day byte for byte with stock) | |
| boundary flows, storage, closure | | yes | yes | | | study |
| wells and capture of pumping | | yes | yes (G1, two-way and one-way) | Glover and Balmer (G2) | | study |
| water users (CoolingWaterBmi) on SWAT+'s weather | yes | yes | yes (G7) | user balance | | study |
| a nested SWMM site (`[[sites]]`) | yes (config and start-up refusals, the map held to SWMM's areas, a day against SWMM run alone) | yes (outfalls and flooding on their routes, recharge received from every sender, the site's own balance, no outflow but through routed outfalls) | yes (the synthetic campus, 60 days) | SWAT+'s point source, MODFLOW 6's recharge, SWMM alone | yes (one owner of the groundwater) | |
| a site's footprint in SWAT+ (`[[sites]] footprint`) | yes (routing shares and aquifer areas rewritten, a whole HRU, refusals) | yes (the footprint held to SWMM's area) | yes (Osu_1hru with 3.25 of 10 ha handed over, a year; and `test_footprint_projects.py` on any SWAT+ project with routing units, named by `BASINLEDGER_SWATPLUS_PROJECT`, skipped without one: two headwater units, a year) | SWAT+ per area as before: every HRU to the byte; each aquifer's recharge and each unit's channel inflow lower by the site's water every day, to float32; the rest of the basin to the byte | yes (an unstated footprint, HRUs routed on their own) | |
| water into a SWMM site's nodes (`swmm:<site>:<node>`) and its state for rules | yes (a route's syntax, a missing node, a withdrawal, the .inp's own inflows, several routes on a variable step refused; unknown site state) | yes (requested = delivered + carried, delivered SWMM's own, carried within half a step times the change) | yes (`site_user.toml`, 40 days: a user's return to J3 until Jan 25; a fixed step's exact half step summing to zero; two routes closing on SWMM's total; a rule acting the day after the outfall ran high) | SWMM's own external inflow | yes (start-up refusals) | |
| the run's one forcing (`[forcing]`, `[[sites]] rain`) | yes (an hourly place read whole and refused otherwise; the rain written as each gage's series in the .inp's units, its snow catch factor and files kept) | yes (the rain set held to SWMM's precipitation, and to SWAT+'s on the site's land within `rain_atol`, every day) | yes (the campus alone and beside SWAT+, on an hourly place, on SWAT+'s own rain, 1.2 times wetter; a user's hourly temperature) | SWMM's own precipitation; SWAT+'s gages as it read them | yes (a place that isn't SWAT+'s rain, the .inp's rain beside SWAT+, lapse, a user's place beside a surface model) | |
| runs without a surface model (`[run] start`; MODFLOW 6 with users, SWMM alone or over MODFLOW 6, users alone) | yes (config, route and rule refusals by the model they need) | yes (the site's recharge received whole; MODFLOW 6's closure; the model's own recharge left as its own) | yes (every synthetic example identical to before; four new examples) | the site alone, over MODFLOW 6 and beside SWAT+, identical | yes (recharge on the model's own package, or recharged twice) | |
| MODFLOW 6 at its own steps (`[modflow6] steps = "own"`) | yes (periods read from TDIS, months ending on whole days, refusals) | yes (what's held booked, every pair closing daily; MODFLOW 6's budget on each step) | yes (a monthly model under daily SWAT+, 90 days; Pleasant Lake as given, LGR, growing steps) | the daily run's recharge and pumping, month by month; Pleasant Lake's heads identical to MODFLOW 6 alone | yes (feedback links, rules on held heads) | |
| the components' BMI (bmi-tester, stages 1 to 3) | yes (the synthetic user, CoolingWaterBmi, SwmmBmi) | | | | | |
| return water to a stream, and its loads | yes (G6) | yes | yes (G6, G7) | | | study |
| rules | yes | | yes (one-way) | | | study |
| utility chain | yes | yes | yes | | | |
| restarts | | | yes (bit for bit) | | | |
| weather into SWAT+'s records | yes (series, changes, grid to gages) | | yes (Osu_1hru: the files' run from their own records, first days in the run's files, changes read back from the first day, cases from a warm-up) | | | |
| scenarios from a shared warm-up | | | yes (G5) | | | study |
| independent checks (SSEBop, the national water table) | yes (small rasters: a basin's mean bounded by centers and touched pixels, the stored means, a water table averaged onto a grid, sides that fall outward or inward, fetches only when asked) | | | the estimates themselves | | study |
| scenarios across an ensemble, paired | yes (the summary; members from an ensemble, put on bounds) | | yes (two realizations in two processes: a case with no change a change of zero, the well's positive, records read back) | | | study |
| stream temperature | yes (energy closes; a return at its stated temperature, returned water with none at the ground's; a value that isn't a finite number refused, naming the reach and the day; a stated return temperature beside a reported one refused) | yes (the reaches' heat paired every day; each return's heat booked with its water) | yes (G4; during the run on the two-way and surface examples, 730 days; restarts; temperature rules; the reach-days where the ground's temperature decides) | energy; the after-run module on the printed files (to their rounding) | | study |
| whole-basin balance | | | yes (G3) | | | study |
| NextGen replay | yes | yes | yes | | | Plaster Creek |
| groundwater transport: mass ledger, intake from a well | yes (builder, Ogata and Banks) | yes | yes (coupled two-way, restarts) | Ogata and Banks; uniform steady state | start-up checks | |

Built Nov 6, 2026 (G1 to G7; G7, water users on SWAT+'s weather, was found while building G6). What they turned up:
- SWAT+ 62.0.1 reads `print.prt`'s object rows by position unless `use_obj_labels` is on, and Osu_1hru's rows are out
  of the reader's order: Basin Ledger now switches labels on when it edits the print settings.
- Osu_1hru irrigates and has a point source into its channel, both water from outside, now in the balance.
- `ch_temp`'s single explicit heat-exchange step overshoots the equilibrium temperature on a long reach (Osu_1hru's
  channel reached 90 C); the heat balance integrates it exactly.
- MODFLOW 6 through the coupling's wrapper matches Glover and Balmer within 0.5% of the pumping from day 10.

Built Nov 6, 2026, for water quality's stage 1 (`tests/test_transport.py`; design.md, "Water quality across links"):
- mass closes every day to about 1e-12 of the gross mass flow, with recharge, a well, a river that gains and loses,
  drains and linear sorption, through the supply limit's solve path and `do_time_step`;
- a steady flow under recharge at one concentration, starting from none, ends at that concentration in every cell
  (to 1e-8) after 22 turnovers;
- a 501 m column with the first cell held at C0 (v = 0.5 m/d, D = 5 m2/d, daily steps, TVD) is within 0.42% of C0
  of Ogata and Banks (1961) at every cell at 100, 200 and 300 days; held to 1%;
- on the synthetic two-way run (`examples/synthetic/transport.toml`) the user's intake on each day is the aquifer's
  at its well the day before, its returned mass is that intake, and the well's mass differs from it by the lag
  (0.03% over two years); a restart carries the concentrations bit for bit.

The supply limit's search (0.10.1, `tests/test_exchange.py`): the channels bisected together give 0.10.0's
one-by-one depths to 1e-12 m; a looser `limit_tolerance` takes no more outer iterations and one no stage can meet
ends each day solved at the round cap; starting from yesterday's lowered stages finds the cold start's depths (to
10 times a 1e-6 m tolerance, every day of 120) in fewer iterations, and a start 10 m too low is put back up; a
restart saved on a day with stages lowered matches the unbroken run bit for bit, and one that forgets where the
search starts doesn't.

What it turned up:
- `Modflow6.solve_day` with a callback (the supply limit's path) prepared, solved and finalized only the first
  solution, so a transport model was never solved there: it now solves every solution after the flow's.
- MODFLOW 6 copies a flow package's auxiliary values into the transport model (`FMI-FT<n>/AUXVAR`) when it prepares
  the step: a concentration set on the flow package afterwards does nothing, and one set on its input before acts a
  day late. Basin Ledger sets the transport model's copy.
- The driver read a user's input names before the component was initialized; they are now read after, as BMI
  intends (a component's inputs can depend on its config).

The gaps as planned on Nov 6, each now built with its test (the coverage table above):

- **G1. Capture of pumping.** In two-way mode the pumping must equal what it takes from storage, from the streams
  (less discharge and more leakage) and across the boundary: `analysis.capture` from a pair of runs, with and without
  the user, and a test that the parts add up.
- **G2. Depletion against Glover and Balmer (1954).** A synthetic aquifer built to match the analytic case (uniform,
  one straight stream with little streambed resistance, far boundaries); MODFLOW 6's depletion through Basin Ledger
  within a stated tolerance of `analytic.glover_depletion`.
- **G3. The whole basin closes.** `balance.basin_balance` (from a study's code) in Basin Ledger: SWAT+'s land,
  lake and channel budgets, the links and MODFLOW 6's budget; tested on the synthetic two-way run.
- **G4. Stream temperature on a run.** The reach heat balance on a synthetic run's outputs (energy closing over the
  run) and, on a study's coupled model, the change with and without a well.
- **G5. Scenarios from a shared warm-up.** One warm-up saved, cases run from it; a test that a case with no change
  matches the unbroken baseline, and that cases differ only after the warm-up.
- **G6. What the return water carries.** A user's constituents and heat reach the receiving reach's ledger as
  masses, and `analysis.concentration_change` gives the percent change at low flow; tested on the synthetic surface
  example.
- **Outfalls:** an `outfall:` route is booked in the ledger only and never reaches SWAT+. A return meant for a stream
  goes through `swat:point_source`. Documented in the routes; a real example that uses `outfall:` for a stream return
  is wrong.

## Tier 5 on a study basin

A study's coupled model (a 600 km2 glacial-drift basin) runs, from one warm-up year at its calibrated parameters:

| Case | What it adds |
|---|---|
| base | nothing |
| well | a high-capacity well (920 gal/min, all of it leaving the basin) |
| campus | a data center on that well (CoolingWaterBmi), its blowdown back to the well's reach |
| rules | the campus, curtailed when the cold-transitional reach's flow is low, with a drawdown limit at the well |

Each run must close (tier 1); and across the runs:
- the well's pumping equals its capture (G1) within 1%;
- depletion is zero upstream of the well's catchment's outflow and positive at it and below, in the dry months;
- the campus consumes what it evaporates, and its return raises dissolved solids at the receiving reach;
- the rules act on the days they should, and take less water than the campus without them;
- summer stream temperature at the trout reaches with the well is no lower than without it (less groundwater);
- the whole basin closes (G3) in every case.

The summary (`functional.json`) is recorded, and later runs are compared with it (tier 6).

### Tier 5, first results (Nov 6, 2026)

19 checks, all passing on the second run (the study keeps the numbers). The first run failed six, each a defect here, fixed with a test:

- point sources couldn't be added to a SWAT+ project with none (`_no_recalls_yet`);
- the whole-basin balance counted a losing channel's loss as water from elsewhere, and left out lake and channel
  storage: off by 5% of the outflow, now 0.09%;
- the heat balance left a user's return out of the mix: a return now carries its heat
  (`route:<point source>:heat_m3C`);
- (the study's own) a rule threshold that never bound.

A study can wrap the surface model (`Basin(..., wrap_surface=...)`), as one does for a soil hold through the
scenarios; tested on the synthetic example.

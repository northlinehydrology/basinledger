# Components and links: any model alone or with others (proposed Dec 1, 2026)

Status: direction agreed (Andrew, Dec 1, 2026). Rounds A (a universal driver with the surface model optional), B
(water into SWMM nodes), C (the run's one forcing) and D's first case (MODFLOW 6 at its own steps, one-way links) are
built (each "as built", below) and released in 0.25.0 (Andrew, Dec 2: a study runs on its pinned version, so a release
doesn't wait for one). Build the combinations that make sense for a study, not every subset for
its own sake (Which combinations, below). The SWMM site (`[[sites]]`, design.md) is built to today's structure and carries
over; only how it registers changes.

## The aim

A study picks the models it needs and Basin Ledger links them:

- SWAT+ (or a NextGen replay), MODFLOW 6, water users (Water Ledger's components from `waterledger-models`, or any
  component behind the water-user interface) and SWMM sites, in any combination of two or more;
- any one of them alone, with Basin Ledger around it as the controller: the run's clock, the ledger and its daily
  checks, the rules, the outputs, scenarios and calibration.

Adding a model to a run adds its links to the models already there and changes nothing else. Leaving one out removes
its links and nothing else.

## Where it stands

The models are optional on top of a hub, and the hub isn't optional:

- **The surface model is required.** `Basin._start` starts SWAT+ or a NextGen replay first, takes the run's start
  date from its time units (`days since YYYY-MM-DD`) and its length from its end time, and the driver reads it in 49
  places (`self.swat`, `self.sw`): the day's step, the router, the rules' state, the outputs, the recharge link, the
  exchange, lakes, irrigation, groundwater into the soil, weather and save.
- **The router assumes it.** `Router(self.sw, self.mf6, ...)` reads SWAT+'s places of use and point sources at
  construction. `outfall:` and `offsite:` are the only routes that need no model.
- **The rules assume it.** `rules.State.flows` is SWAT+'s channel flow; a rule naming a channel fails on day 0, not
  at start-up.
- **Everything else is already optional:** MODFLOW 6, wells, users, utilities, rules, lakes, irrigation, the
  exchange, sites. Each is refused at start-up when a model it needs is missing ("wells, rivers, the two-way exchange,
  transport and head outputs need a [modflow6] model").
- **No route into SWMM.** A site sends water (outfalls, flooding, recharge) but nothing can send water to it.

So for the four the question names:

| Run | Today | After this note |
|---|---|---|
| SWAT+ alone | yes | yes |
| MODFLOW 6 alone | no | yes |
| SWMM alone | no | yes |
| water users alone (ledger-only routes, utilities) | no | yes |
| SWAT+ + MODFLOW 6 | yes | yes |
| SWAT+ + users | yes | yes |
| SWAT+ + SWMM | yes | yes |
| MODFLOW 6 + users | no | yes |
| MODFLOW 6 + SWMM | no | yes |
| SWMM + users (a user's return into a SWMM node) | no | yes (round B) |
| SWAT+ + MODFLOW 6 + users | yes | yes |
| SWAT+ + MODFLOW 6 + SWMM | yes | yes |
| SWAT+ + users + SWMM | partly: no route into SWMM | yes (round B) |
| MODFLOW 6 + users + SWMM | no | yes (round B for returns into SWMM) |
| all four | partly: no route into SWMM | yes (round B) |

NextGen replay stands where SWAT+ does, with fewer links: it sends (channel flow, CFE's percolation as recharge) and
receives nothing.

## The design

### 1. The run owns the clock

`[run] start` and `[run] days` set the run's first day and length. Every component checks that it covers them, at
start-up, the way the SWMM site does now:

- SWAT+ and NextGen: their start must equal the run's (a mismatch is refused, not offset), and their end must reach
  the run's last day.
- MODFLOW 6: as now. Its first day is the run's, with the existing note where TDIS's `START_DATE_TIME` differs, and
  its simulation must be long enough.
- SWMM: as now (start at 00:00 on the run's first day, `END` far enough, the report starting with the run).
- Users: their forcing must cover the run.

Where `[run] start` is left out and a surface model is present, the start comes from the surface model, as today, so
existing configs don't change. A run with no surface model must give `[run] start` and `[run] days`.

### 2. Each model is a component in a slot

Four slots, each holding zero or one model, except users, which hold any number:

| Slot | Models | Config block |
|---|---|---|
| surface | SWAT+ (live, swatplus-bmi) or a NextGen replay | `[swatplus]` or `[nextgen]` |
| groundwater | MODFLOW 6 (one model, or several coupled in one simulation) | `[modflow6]` |
| sites | SWMM through epaswmm-bmi, each site in a worker process of its own | `[[sites]]` |
| users | any water-user BMI component | `[[users]]` |
| grid | a PyPSA network through `pypsa-bmi` (added Dec 5, 2026: power-and-grid.md, round P3) | `[grid]` |
| land and rivers, in the surface model's place | HEC-HMS through `hechms-bmi` and HEC-RAS through `hecras-bmi` (added Dec 10, 2026, minimal path: design/hec-slots.md) | `[hechms]`, `[hecras]` |
| land and reaches, in the surface model's place | HSPF through `hspf-bmi`, alone or over MODFLOW 6 (added Dec 24, 2026; MODFLOW 6 Dec 26, the run's forcing Dec 28: design/hspf-slot.md) | `[hspf]` |

Utilities stay accounting (`chain.py`), not a model. The driver keeps `self.swat`, `self.sw` and `self.mf6`, any of
which may be `None`. This isn't a plug-in framework: the four slots and their order are fixed in the driver, which is
where each link's timing is written and tested (principle 8, the links, not the models).

### 3. The day's order stays fixed

The order is today's, with absent components skipped:

1. rules;
2. users;
3. utilities;
4. yesterday's exchange as routes;
5. sites;
6. the surface model;
7. MODFLOW 6;
8. stream temperature (`[outputs] temperature = true`): the reach heat balance from the day's values in memory;
9. outputs;
10. the ledger's checks.

A link's lag (the exchange applied the next day, groundwater into the soil the next day) is a property of this order.
Keeping it fixed means each lag is written once in design.md and doesn't depend on which models a run has.

### 4. Ports and links

A port is something a component can send, receive or be read for. A link connects a sender's port to a receiver's,
and exists only when both components are in the run. The routes stay the addresses, and existing route strings keep
their meaning.

| Port | Component | Direction | Route or link |
|---|---|---|---|
| channel withdrawal | SWAT+ | receives a request, reports what it supplied | `swat:place_of_use:<n>` |
| channel discharge | SWAT+ | receives | `swat:point_source:<n>` |
| channel flow, depth | SWAT+, NextGen | read | rules, outputs, the exchange's limit |
| recharge (aquifer or HRU) | SWAT+, NextGen | sends | recharge link |
| groundwater exchange, soil, reservoirs, HRU irrigation | SWAT+ | both | exchange, groundwater to soil, lakes, irrigation |
| a share of a channel's outflow | SWAT+ | sends | kettles link (`[kettles]`, swatplus-bmi 0.21.0) |
| well | MODFLOW 6 | receives a request, reports what it pumped | `well:<n>` |
| wellfield: several wells by fixed shares | MODFLOW 6 | receives a request, split among its wells by share; reports what they pumped, each well and the sum | `wellfield:<n>` |
| recharge | MODFLOW 6 | receives | recharge link (from the surface model, sites and kettles) |
| heads | MODFLOW 6 | read | rules, outputs |
| river, SFR, LAK, drains | MODFLOW 6 | both | exchange, lakes, groundwater to soil |
| outfall, flooding | SWMM site | sends | to any discharge route |
| infiltration and seepage | SWMM site | sends | recharge link |
| node inflow | SWMM site | receives | `swmm:<site>:<node>` (new, round B) |
| site state: outfall flow, storage depth, flooding | SWMM site | read | rules, outputs (round B) |
| withdrawal, return | user | sends a request, sends | any withdrawal or discharge route |
| limit, dry mode | user | receives a control | rules |
| ledger only | none | both | `outfall:<n>`, `offsite:<n>` |

The router is built from the components present (`Router(surface, groundwater, sites, wells, ledger)`, each possibly
`None`). `Router.check` refuses a route whose component isn't in the run, by name: "route swat:point_source:campus
needs a surface model; this run has none". A link needing two components (the exchange, lakes, irrigation,
groundwater into the soil, the whole-basin balance) is refused the same way when one is missing. `basinledger check`
lists every such refusal, as it lists problems now.

**What each link does without its partner.** Where a sender's water has no receiver in the run, the config must say
where it goes, and the ledger books it there; nothing leaves silently:

- MODFLOW 6 with no surface model keeps its own recharge package as its files give it. No recharge link is made, and
  `recharge:received` isn't declared.
- A SWMM site with no MODFLOW 6 books infiltration and seepage as leaving the modeled system (`site:<n>:infiltration`
  and `:exfiltration`, today's accounts). Its outfalls must go to `outfall:` or `offsite:` routes, or to a SWAT+
  point source when SWAT+ is in the run.
- A user with no surface model and no MODFLOW 6 withdraws from `offsite:` or `utility:` and returns to `outfall:`,
  `offsite:`, `utility:` or a SWMM node.

### 5. One model alone: what Basin Ledger adds

With one component, Basin Ledger is the controller around it, through the model's BMI and nothing else (principle 4,
models stay whole):

- **the clock:** the run's days, stepped to each midnight;
- **the ledger:** each day's volumes and masses as the model reports them, its own balance checked daily (SWMM's
  `site:<n>:in` pair now, MODFLOW 6's budget through `_groundwater_accounts`, SWAT+'s through `balance.py`);
- **rules:** decisions at the pause between days, from the model's state, applied to the coming day;
- **outputs, scenarios from a shared warm-up, calibration's forward model, `basinledger check`.**

Rules set controls only on inputs a component declares through BMI. Today those are users' `limit` and `dry_mode`.
Round C adds model inputs the wrappers already declare as settable (a SWMM node's inflow, a well's rate, a SWAT+
place of use's demand), so a rule set can act as an operating procedure for built and natural systems: monitoring
points, triggers from standards, operating responses. Each response is booked in the ledger like any other transfer.

### 6. The SWMM node port (round B)

A route `swmm:<site>:<node>` sets epaswmm-bmi's `node_water~incoming~external__volume_flow_rate` (m3 s-1) at that node to
the day's request divided by 86,400 s, before the site's day. Every pair still closes, with one thing to book: SWMM
steps a set inflow in as a trapezoid from the rate before. The first routing step after a change carries half a step
at the old rate (epaswmm-bmi's `test_set_inflow_is_the_same_water_in_every_unit`: 864 m3 asked, 864 − 0.01 × 30 / 2
taken on the first day). So:

- `route:swmm:<site>:<node>:delivered` is SWMM's own external inflow volume since the mark (as built: the system's,
  since epaswmm-bmi reports external inflow for the whole system only; see "Round B as built");
- `route:swmm:<site>:<node>:carried` is requested − delivered: what is still on its way at midnight, at most
  |q_today − q_yesterday| × Δt / 2;
- the pair is requested = delivered + carried, and `carried` is held to that bound every day. With a fixed step its
  sum over the run is the half step at the last rate (zero for a run that ends at zero); with a variable step, the
  sum of each day's half step, booked as SWMM took it.

The site's own pair needs nothing new, since external inflow is already one of its inflows.

### 7. Each model at its own step (round D; Andrew, Dec 1, 2026)

The run's clock becomes a nest of steps, so each model runs as it was built and calibrated and its outputs keep their
own time density, instead of every model being cut to one day.

**Already nested below the day.** A SWMM site runs at its own routing steps to midnight, and a water user steps hourly;
each hands up the day's volumes and masses as it summed them. Round D extends this upward.

**Each model at its own step:**

- MODFLOW 6 at its own stress periods and time steps (monthly, seasonal), read from its TDIS. Today
  `coupling/timesteps.py` rewrites every model to one-day steps. Stepping a model as it was built fits principle 4
  (models stay whole) and the extend-an-existing-MODFLOW way in better. The outer steps come from TDIS, not a fixed 30
  days, since calendar months differ.
- SWAT+ (or a NextGen replay) daily.
- SWMM sites and water users at their own steps inside the day, as now.

**Each link exchanges at the coarser of its two ends' steps:**

- **Up (fine to coarse): volumes summed.** A month of SWAT+'s recharge goes to MODFLOW 6 as the month's volume, set
  as the month's rate. Volume is kept exactly; timing inside the month is lost, which a monthly MODFLOW 6 model can't
  represent anyway.
- **Down (coarse to fine): state held.** SWAT+, the rules and the users see MODFLOW 6's heads from the end of its last
  step until its next.
- **The ledger books each pair over its link's interval.** A monthly transfer is entered on the interval's last day,
  and its pair is checked then. Daily accounts stay daily.

**One-way links coarsen cleanly:** recharge into MODFLOW 6, users' pumping, a site's outfall into SWAT+. **Feedback
links don't:** the stream-aquifer exchange, groundwater into the soil, lakes, and rules reading heads all act on a
state a whole outer step old. A losing reach could be asked for more than its channel carried in a dry week, and an
explicit coupling with a long lag can overshoot. These links stay daily unless a config coarsens one on purpose. The
supply limit is still held against each day's flow, and the start-up says what was coarsened.

**Outputs at each model's own step.** Besides the daily series, each model's series is recorded at its own step
(SWMM's outfall hydrograph at its reporting step, MODFLOW 6's heads at its steps), so the time density the nesting
keeps is in the results.

**The first case:** an existing monthly MODFLOW 6 model under daily SWAT+ with one-way links only. That is a
consultant's own model run as they calibrated it, and an early Basinworks example.

**Kept safe:** with every model on daily steps, the reference runs (`tests/test_golden.py`) stay identical to the
byte. New tests:

- a monthly model's month equals the sum of its days' transfers;
- a monthly MODFLOW 6 run against the same model cut to days, which differ in heads, as they should, but each closes;
- a feedback link refused at a coarse step unless the config asks for it.

**Not here:** SWMM exchanging with SWAT+ below the day needs SWAT+ sub-daily through swatplus-bmi, which isn't
there.

## How it's built and kept safe

**Round A: the hub made optional (no new links).** Run-owned clock; `self.swat` and `self.sw` optional; the router,
rules' state, outputs, save and check built from what's present; uniform refusals. New runs that come out of this
with no new physics: MODFLOW 6 alone, MODFLOW 6 + users, SWMM alone, SWMM + MODFLOW 6, users alone. Users in a
run with no surface model took constant inputs only until round C, which gives them a `[forcing]` place.

**Round B: into SWMM.** The node port, site state for rules and outputs, and the tests below for SWMM + users.

**Round D: each model at its own step** (section 7). On the universal driver (Andrew, Dec 1, 2026); after round A,
and held from merging with the rest.

**Round C: model controls.** Rules setting declared model inputs; the run's one forcing into SWMM's rain
(`atmosphere_water__precipitation_leq-volume_flux`) and into users without a surface model, so every model in a study runs on the
study's weather.

**Tests:**

- **Unchanged runs stay identical.** Every config in `examples/synthetic/` is run on main and on the branch, and each
  ledger CSV and output series is compared exactly. A round doesn't merge with one byte different.
- **One test per new combination,** each on the synthetic models: MODFLOW 6 alone with a pumping user and a drawdown
  rule (its capture held to Glover and Balmer, as now); SWMM alone against epaswmm-bmi run on its own; users alone
  through a utility chain; MODFLOW 6 + SWMM (the site's recharge received); SWMM + a user returning to a node
  (`carried` within its bound every day, zero over a run that ends at zero).
- **Each refusal,** by component and by link, listed by `basinledger check`.
- **Conformance** (`test_bmi_conformance.py`) unchanged.

**The Rappahannock.** Its calibration runs from pinned commits
(`/Users/andrew/.cache/basinledger/virginia-basin-study/rappahannock/pins/`), so main can move without touching the
run in progress. A study takes the refactor when it moves its pin, and the identical-runs test is what makes that
safe. Test runs stay small and niced while it calibrates.

## Which combinations (Andrew, Dec 1, 2026)

Not full subsetting: a combination is built when a study needs it, and only the parts of round A it needs. Ranked by
how often a study would ask for it:

1. **MODFLOW 6 + users, no surface model.** A user's wells in someone's existing groundwater model, with drawdown
   rules and capture against Glover and Balmer: the groundwater study firms already sell, and the extend-an-existing-
   MODFLOW way in. The first to build, and it needs only round A's clock and an optional surface slot.
2. **SWMM + MODFLOW 6.** A campus's infiltration and pond seepage as recharge, without a basin model. Comes with round
   A once the first is built.
3. **SWMM + users (the node port, round B).** A user's returns into its own site's drainage. Built when a campus study
   needs it.

**One model alone is a real stage, not a curiosity** (Andrew, Dec 1, 2026). epaswmm-bmi, modflowapi and Water
Ledger already run each model by itself, but a modeler building piece by piece starts from one model: their own
existing SWMM model, say, then a SWAT+ area built around it, then MODFLOW 6 attached under both. In Basinworks every
step of that is something to open, run, check and show, and a consultant or an academic will want to see their own
model in it first, before anything is added. So round A's single-model runs are supported and tested as stages.

Single models may be among Basinworks' first proof of value (Andrew, Dec 1, 2026): a modeler opens their own SWMM or
MODFLOW 6 model with no code and gets its daily balance checked, SI outputs, scenarios from one warm-up, rules as
operating procedures and calibration, before any coupling is asked of them.

This doesn't add parts; it asks more of the same ones (Andrew: not more scope, a higher density of it). The clock, the
slots, the links and their checks are what round A builds either way. Piece-by-piece builds mean each of them has to
hold in every state a study passes through, so the tests cover the stages, not only the finished combinations.

## Built piece by piece

A study grows by adding models to a run that already works. Each stage is a config that runs on its own:

1. **One model as given:** SWMM, SWAT+ or MODFLOW 6, the modeler's own, on the run's clock, its balance in the ledger,
   its outputs, and rules where it takes controls.
2. **A second model linked to it:** a SWAT+ area around the SWMM site (the site's outfalls into its channels, the
   site's footprint taken out of SWAT+'s copy), or MODFLOW 6 under it (the site's infiltration as recharge).
3. **The third, and users:** MODFLOW 6 under both, wells and returns for the users.

What holds from stage to stage, and is tested that way:

- **Adding a model changes nothing upstream of a new link.** A one-way link (SWMM's outfall into SWAT+, recharge into
  MODFLOW 6) leaves the sender's results identical: the SWMM site's ledger at stage 2 equals stage 1's to the byte.
  Only a link that feeds back (the stream-aquifer exchange, groundwater into the soil, a user's rule) changes the
  models it feeds, and the ledger shows by how much.
- **No land or water counted twice.** Every stage's areas add up: a site's footprint leaves the surface model when
  the surface model is added (built Dec 1, 2026: design.md, "The footprint"; the user's SWAT+ project as calibrated,
  its HRUs under the site keeping their area and parameters, their routing shares lowered in the run's copy), and the
  start-up holds the footprint to SWMM's area.
- **Each stage keeps its own record.** A stage is a config and its run; the next stage's config adds blocks to it.
  Comparing two stages is comparing two ledgers.

Building the models themselves (the SWAT+ area around a site, the MODFLOW 6 grid under it) stays out of Basin Ledger
(principle 8): QSWAT+, flopy and the study's tools build them, and Basinworks is where a guided, possibly AI-assisted,
build would live. Basin Ledger's part is that each stage runs, links and balances.

Timing (Andrew, Dec 1): the universal driver is built now, on its own branch; it merges, and the studies move their
pins to it, only when that makes sense against the Rappahannock study.

## Round A as built (Dec 1, 2026, `universal-driver`)

- `[run] start` (a date) and `days`; without a surface model both are required. With one, `start` is optional and a
  different start is refused (the first open question, settled the conservative way for now).
- `self.swat` and `self.sw` may be `None`. The surface model's day is `Basin._surface_day`, skipped without one. The
  router refuses `swat:` routes without a surface model and `well:` routes without MODFLOW 6; a rule reading a
  channel or a cell is refused at start-up without the model it reads.
- Sections that need a surface model (`[exchange]`, `[rivers]`, `[transport]`, `[weather]`,
  `[groundwater_to_soil]`, `[irrigation]`, `[[lakes]]`, and since the merge of 0.24.0 `[salt]`, `[transfers]`,
  `[[land]]`, `[soil_cover]`, `[soil_hold]`, `[plant_et_cn]`, `[riparian_et]` and `[replay]`) are refused in the config. `[[ground]]` returns need
  only MODFLOW 6. `[recharge]` without one names
  only the package the sites' recharge goes to (`package`, `add`).
- MODFLOW 6 with no surface model keeps its own recharge (and UZF), booked as water from outside, as a start-up note.
  A site's recharge goes through `recharge.SitesRecharge`: every entry of its package must be on a site's cell
  (usually a package Basin Ledger adds, `[recharge] add = true`), and the model's own recharge on the same cells is
  refused (`existing.problems(surface=False)`).
- Users without a surface model took constant inputs; round C gives them hourly weather from a `[forcing]` place.
- Checked: every synthetic example's ledger and series identical to before, to the byte (15 days each), now a repo
  test against recorded references (`tests/test_golden.py`, testing.md tier 2a); the four new examples; the site's own
  accounts identical alone, over MODFLOW 6 and beside SWAT+.

## Round D as built (Dec 1, 2026, `universal-driver`)

- `[modflow6] steps = "own"` (default `"daily"`, as before). Links exchange at MODFLOW 6's **stress periods**, over
  which a model's inputs are constant anyway. Inside a period MODFLOW 6 takes its own time steps, however many and
  however they grow (Pleasant Lake: five steps a month growing by 1.2). `timesteps.own_steps` reads each period's
  length in whole days from TDIS. Periods that aren't whole days end on the nearest day, as `daily_steps` does, and the
  run's copy says so. Adaptive time stepping is refused. A run must end on a period's end (a run ending inside one
  would leave its water held), so a run's days are refused at start-up unless they do. (The first build exchanged at time steps and refused steps
  that weren't whole days; Pleasant Lake, the first real model tried, showed that was the wrong unit.)
- Each day the recharge (the surface model's and the sites') and the wells' requests are booked and held
  (`RechargeLink.hold`, `Router.hold_wells`). On the period's last day each of MODFLOW 6's steps is prepared, the held
  volumes are set as the period's mean rates (after the prepare, which reads the period's own input), and the step is
  solved. `Modflow6.step_days` makes its flows read as the step's volumes, and the period books their sum. Several
  groundwater models coupled together (an LGR inset and its parent) take the step's length on every view.
- What's held is its own account (`recharge:held_change`, `route:well:<n>:held_change`), so every pair closes every
  day: what was sent equals what was received plus the change in what's held
  (`recharge:sent_to_groundwater`). A well over several cells holds each cell's entry and books its route as one
  (until Dec 19, 2026 its cells weren't held, so it pumped nothing); a wellfield books its own request and what's
  held beside its wells'.
- Refused with own steps: the exchange, rivers, transport, groundwater into the soil, irrigation, lakes,
  multi-aquifer wells, restarts and saving, and since the merge of 0.24.0 `[[ground]]` returns, `[riparian_et]`,
  `[budget]` areas, `[salt]` and `[replay]` (each exchanges with MODFLOW 6 daily, or reads its daily budget). Rules reading heads need
  `rules_on_step_heads = true`.
- Heads in the outputs are on each period's last day, and empty between: no number is made up for days the model
  didn't solve. MODFLOW 6's closure is checked on each of its steps, and the period books the worst.
- `[modflow6] closure_rtol` (default 1e-6): a model taken as given closes to its own solver's settings, so an example
  may loosen the closure check, saying why. Pleasant Lake closes its heads to 1 cm (IMS `OUTER_DVCLOSE 0.01`); its
  inset's first day leaves 0.137 m3 of about 9,000 m3 unbalanced (1.5e-5), the same as MODFLOW 6's own listing, so its
  example sets 1e-4. Basin Ledger books the model's residual; it doesn't correct it. **Decided (Andrew, Dec 1,
  2026): a model taken as given keeps its own solver settings, and the looser tolerance is stated, not tightened
  away.** The start-up notes it and the run's summary records it (`modflow6_closure_rtol`).
- Checked (`tests/test_own_steps.py`, `examples/synthetic/monthly.toml`): over 90 days, three monthly steps take
  the same recharge and pumping as the daily run, month by month and in total, with nothing left held. SWAT+'s side is
  identical to the daily run's. MODFLOW 6's budget closes on each step. The daily path stays byte-identical to the
  reference runs, and the monthly run has a reference of its own.
- Checked on a published model (`tests/test_pleasant_own_steps.py`, `examples/central-sands/pleasant.toml`):
  Pleasant Lake as given, parent and LGR inset, a steady day and three months of its own growing steps (16 time steps,
  19 s), gives heads identical to the byte to MODFLOW 6 run alone through the same steps. With a made-up user pumping a
  new well in the inset (`pleasant_user.toml`), the well delivers each month what the user asked, and the heads draw
  down around it. A SWMM site over the synthetic monthly model keeps its own accounts identical to the daily run's,
  and MODFLOW 6 receives its recharge whole, month by month.
- Not yet: outputs at each model's own step beyond heads (SWMM's reporting step), feedback links at a coarse step on
  purpose, and a surface model over a real monthly model (Pleasant Lake has no SWAT+ project; building one is a
  study's work, not Basin Ledger's).

## The run's clock (Dec 7, 2026)

Time matters here only to get the physical world right (Andrew, Dec 7, 2026). Hours are real instants; a model's day
is where its hours are added up; and every component of a run agrees on both.

- **The run's days are the calibration observations' days.** `[run] utc_offset` states them in hours from UTC: USGS
  daily values are kept on the gage's local standard time, so -5 in Michigan and Virginia, -6 in central Texas. With
  SWAT+ the days are its weather files' (a study builds them on the observations' days), and `utc_offset` says what
  they are. It is required with `[nextgen]`, whose hours are UTC, and for a user on SWAT+'s weather.
- **NextGen** (`coupling/nextgen.py`): t-route's and CFE's UTC hours are cut at the run's midnights; the hours before
  the first and a last short day are left out. Users on its forcing take its UTC stamps moved to the run's clock, and
  temperature and humidity, values at the stamp [A], averaged over each hour.
- **SWAT+'s days to hours** (`forcing.swatplus_inputs`): on the sun's clock at the station, from its longitude and
  `utc_offset`. Temperature rises from the day's minimum at sunrise to its maximum at 14:00 solar time [A] and falls
  to the next day's minimum at the next sunrise, each on a half cosine (Goudriaan and van Laar 1994); sunrise from
  the latitude and the day. The vapor pressure is held through the day (hmd times saturation at the day's mean
  temperature, as the studies make hmd), so the relative humidity falls as the air warms and the dew point stays put.
- **Components with a calendar**: a user whose BMI time units name its time 0 ("s since 2010-01-01T00:00:00", from
  its start_date) is refused unless that is the run's first midnight (`driver.user_start_problem`). A time 0 stated
  against UTC ("...+00:00": the grid component's start, or a cooling component's own weather file, waterledger-models
  3.31) is moved to the run's clock first, so a weather file on local solar time (UTC-6 in Michigan) is refused on a
  run kept on the gage's UTC-5: its days would be an hour off.
- **Not yet**: a PyPSA network's snapshots are taken on the run's clock (`grid.py`); a network on UTC needs them moved.
  SWMM's own temperature and evaporation, where an .inp keeps them, are on its clock, which is the run's.

## Round C as built: the run's one forcing (Dec 1, 2026, `universal-driver`)

- `[forcing]`: the run's hourly weather by place, a CSV each (`time`, then any of `precipitation` mm in the hour,
  `temperature` degC, `humidity` percent; every hour, in order, on the run's clock with no time zone;
  `forcing.Hourly`). A refusal names the file and line; a CSV saved by Excel reads.
- **A SWMM site's rain** (`[[sites]] rain = {<gage> = "forcing:<place>" | "swatplus"}`, every gage or none). It is
  written into the run's copy of the .inp as each gage's own hourly intensity series (`swmm.write_rain`: the .inp's
  rain units, its snow catch factor kept, its other files made absolute), so SWMM cuts its runoff steps where the rain
  changes, as it does for any gage. Setting the rain through the BMI each hour was tried first and lost rain: a dry
  runoff step SWMM had already taken past the hour missed the start of a storm (1.08 of 65 m3 on the campus's day 3).
  - `"forcing:<place>"`: the place's precipitation. Beside SWAT+ each day's total must equal SWAT+'s rain on the
    site's land (its footprint HRUs' gages, area-weighted, from the project's records or the `[weather]` series,
    `weather.land_precipitation`) within `rain_atol` (0.01 mm a day), or the run is refused naming the day; with
    several gages it is their rain weighted by each gage's subcatchments' area in the .inp that must (each gage's
    own may differ, as places on the land do; since Dec 17, 2026, when each gage was held to it alone); a
    `[weather.change]` to precipitation scales it as it scales SWAT+'s.
  - `"swatplus"`: SWAT+'s own rain on the land, spread evenly over each day, stated at start-up as an assumption [A]:
    nothing to disagree with, but a storm's peak is lost.
  - With a surface model, a site keeping its .inp's own rain is refused (one forcing). Without one it may (the .inp's
    rain is then the run's forcing). SWAT+'s rain adjusted by elevation (`lapse`) is refused, not built.
- Booked and held every day: `site:<n>:rain:set` (the rain written, on SWMM's own subcatchment areas) equals SWMM's
  `precipitation` (the campus: 7e-11 m3 on any day), and beside SWAT+ equals `site:<n>:swat_land:precipitation`
  (SWAT+'s rain on the footprint as SWAT+ read it that day) within `site:<n>:rain:bound` (`rain_atol` over the land,
  and the areas' difference).
- **A user's weather without a surface model:** `forcing = {source = "forcing", place = "<place>"}` gives its
  temperature and humidity from the place. An input the component takes that the place lacks is refused unless the
  user's inputs give a constant, so no user runs on its component's default weather without saying so. With a
  surface model a user takes the surface model's weather; a place is refused, so the run has one forcing.
- The synthetic campus (`site_alone`, `site_groundwater`, `site`) now takes `examples/synthetic/weather/campus.csv`:
  Osu_1hru's daily rain falling 06:00 to 12:00, and its temperature on a cosine (`weather/campus.py`), in place of the
  .inp's storm. Its references were recorded again for it.
- Checked (`tests/test_run_forcing.py`): the rain set equals SWMM's precipitation and the place's rain every day; beside
  SWAT+, SWAT+'s rain on the land every day, with SWAT+'s own rain spread over the day, and with a scenario 1.2 times
  wetter; a place 1 mm wetter than SWAT+ on one day refused, naming it; the .inp's own rain refused beside SWAT+ and
  kept alone; lapse refused; a user's hourly temperature is the place's, hour by hour.
- Not in this round: rules setting model inputs. Transfers, the existing way a rule moves water and books it, are
  built around SWAT+ intakes; a rule acting on another model's input is a transfer from any source route to any
  receiving route, which round B's node port gives its first new receiver.

## Round B as built: into SWMM (Dec 1, 2026, `universal-driver`)

- A route `swmm:<site>:<node>` takes a day's water into a SWMM node: a user's return, a utility's outfall (a
  withdrawal was refused here; since Dec 2, 2026 a user may draw from a storage unit the site lists, below). Before the site's day its node's inflow is set to the request over the day;
  after it, the route books what SWMM took and what its ramp left on the way at midnight (`routes.Router.apply_swmm`,
  `read_swmm`). The route's syntax is checked when it is named, its site and node once the site exists.
- epaswmm-bmi reports external inflow for the system only, not per node. So:
  - one route into a site: what it delivered is SWMM's external inflow, to the byte;
  - several: each delivered its request less half a step times its change of rate, with a fixed routing step
    (`VARIABLE_STEP 0`; refused otherwise), and their sum is held to SWMM's external inflow every day;
  - the .inp's own external inflows (`[INFLOWS]`) beside routes were refused: they couldn't be told apart. Since
    Dec 25, 2026 each route's part is its request less its ramp's, as with several routes. The .inp's own are
    the rest of SWMM's external inflow (`site:<name>:external_inflow:own`). With a variable step that takes the
    step SWMM ramped over, which epaswmm-bmi times from 0.7.0 (docs/design.md, A site's springs, Beside the .inp's
    own inflows). Several routes with a variable step and no `[INFLOWS]` or springs are still refused.
- `carried` is held to |Δq| × ROUTING_STEP / 2 every day (`carried_excess` stays zero; a variable step's first step
  is no longer than ROUTING_STEP). With a fixed step it is exactly that, and sums to zero over a run that ends at a
  rate of zero; with a variable step it sums to what SWMM took over the run (−0.009 m3 of 2,654 on the example).
- **Site state.** After each day the site's outfall volumes, flooding and storage depths are kept; a rule reads them
  at the next pause (`State.site("<site>:outfall:<o>" | "<site>:flooding" | "<site>:storage:<unit>")`), and each
  storage unit's depth goes to the outputs (`site:<n>:depth:<unit>`, m).
- Example: `examples/synthetic/site_user.toml`, the campus alone with a user returning its water to J3 until Jan 25
  and a rule (`site_rules.py`) holding the user's withdrawal the day after the outfall ran above 250 m3. Its reference
  is recorded over 40 days.
- Checked (`tests/test_site_nodes.py`): requested = delivered + carried every day, delivered SWMM's own, carried within
  its bound; with a fixed step, exactly half a step times the change and zero over the run; two routes refused with a
  variable step and closing on SWMM's total with a fixed one; a missing node, a withdrawal, the .inp's own inflows
  refused; the rule acting the day after the outfall ran high; depths in the outputs.
- **Drawing from a storage unit (Dec 2, 2026).** A user's withdrawal `swmm:<site>:<unit>` from a storage unit the site
  lists in `withdrawals = {<unit> = <minimum depth, m>}`: water held in a pond reused on site. Before the site's day
  the request is the unit's withdrawal rate (epaswmm-bmi's `storage-unit_water__withdrawal_volume_flow_rate`); SWMM takes it
  a routing step at a time while the unit is above its minimum depth, never more than it holds. The route books
  `requested` = `delivered` + `shortfall` (`ramp_excess`, the half step a change of rate takes, stays zero); the site
  books `withdrawal` among its outflows, so its balance closes; the user's day is scaled by the share it got and its
  return held overnight, as a user's on a SWAT+ intake. Junctions are refused (they hold almost no water), as is a
  unit water is also put into (SWMM books a node's lateral flow net), and a variable routing step. Works with the
  site alone, over MODFLOW 6 and beside SWAT+, and a restart replays the withdrawals set. Example
  `examples/synthetic/site_reuse.toml`; tests `tests/test_site_withdrawal.py`.
- **Onto its subcatchments (Dec 14, 2026).** `[[sites.watering]]` puts a file's dated volumes on named
  subcatchments as SWMM's rain is: each watered subcatchment on a gage of its own in the run's copy, its gage's rain
  plus its water, booked apart from the forcing's rain (`site:<n>:watering`), so the rain checks still hold the rain
  alone (docs/design.md, Water put on a site's subcatchments). A user's or system's delivery onto them waits on
  epaswmm-bmi (docs/requests.md, epaswmm-bmi 1): its inputs can't put water on a subcatchment during the run exactly.
- Not yet: rules setting model inputs directly. A rule acts on water through a user's controls, as here; a transfer
  from any source route to a `swmm:` node, scheduled by a rule, is the next step there.

## Wellfields (Dec 19, 2026)

A water system that reports one withdrawal total pumps it from several wells. `[[wellfields]]` names a wellfield and
its wells by fixed shares, and the route `wellfield:<name>` is a withdrawal like any other: a user's, or a water
system's source (design note: `docs/design/wellfields.md`).

```toml
[[wellfields]]
name = "milan"
wells = {"well:milan_1" = 0.4, "well:milan_2" = 0.3, "well:milan_3" = 0.3}   # [[wells]] entries; shares sum to 1

[[users]]
name = "milan"
withdrawal = "wellfield:milan"
```

- Each day the request is split by share. Each well is booked as its own route (`route:well:<w>:requested`,
  `:delivered`, and `:shortfall` where it may pump less: AUTO_FLOW_REDUCE, a multi-aquifer well), and the wellfield
  as their sum (`route:wellfield:<n>:requested` = `:delivered` + `:shortfall`), so every pair closes per well and in
  total. A well that can't pump its share leaves it unmet; the others don't make it up.
- The total is under its own kind, so the groundwater budget's pumping (`route:well:*:delivered`) counts each well
  once. A user taking its delivered water back is given the wellfield's share.
- The shares follow the HEC-HMS outlets' rule (`config.route_shares`): above 0, summing to 1 within `SHARES_SUM`,
  each route once. A well is in one wellfield at most and asked for its water only through it.
- Daily and at MODFLOW 6's own steps (each well's share held, the wellfield's request and what's held booked), on
  DIS and DISV grids, with wells the model has or Basin Ledger adds (`add = true`), and wells over several cells.
  Restarts carry on to the byte. Not with `[transport]`, `[salt]` or `[replay]` yet.
- Checked in `tests/test_wellfields.py` on `examples/synthetic/wellfield.toml`: three wells on the refined DISV
  grid, one of them running dry.

## Links by rule, and a run's composition (Dec 25, 2026)

**Links by rule** (`linkrules.py`). An outlet spread over several boundaries has a reason for each share. Written as
numbers, the reason stays in a study's script and the numbers have to be made again whenever a model changes. A rule
keeps it in the config:

```toml
[hechms.outlets]
"J-AUS" = {by = "drainage_area_km2", from = "maps/laterals.csv", over = ["ras:d1", "ras:d2", "ras:d3"]}
"J-HW" = {by = "drainage_area_km2", from = "maps/laterals.csv", over = ["ras:d1", "ras:d2", "ras:d3"],
          fixed = {"ras:top" = {part = 38.6, of = 52.5}}, source = "drainage areas from the RAS model's terrain"}
```

- `from` is a CSV with a `route` column and the one `by` names: any number that splits water, an area or a length.
  Each route in `over` takes its number over their sum. The units don't matter, since only the proportions are used.
- `fixed` holds the shares that are the study's own judgment, as a share or as a part of a whole; the rule splits the
  rest. The file has to come from the study: neither HEC-HMS nor HEC-RAS holds the land draining to a lateral.
- The shares are worked out once, at load, and are ordinary shares from there. The run's summary keeps the rule, its
  file's sha256, the values and the shares (`link_rules`).
- Built for `[hechms] outlets`. Wellfields take the same kind of shares and are the next place for it.
- Checked in `tests/test_linkrules.py`, and on a study's 24 scripted shares, which the rule gives bit for bit.

**A run's composition** (`compose.py`). A coupled run is a set of jobs, each done by one model: runoff, urban
drainage, channels, floodplain, groundwater, power, air. `basinledger links <config>` says which model does which job
here, then what passes between them:

```
synthetic-town
SWAT+ for the runoff and channels, MODFLOW 6 for the groundwater, with 1 water system and 1 water user

  runoff          SWAT+       Osu_1hru
  channels        SWAT+       Osu_1hru
  groundwater     MODFLOW 6   built by model:build_small
  water systems   1
  water users     1

Between the models
  SWAT+ -> MODFLOW 6
      recharge, by aquifer
  SWAT+ <-> MODFLOW 6
      stream-aquifer exchange: next day

Water systems and users
         takes from     returns to
  town   MODFLOW 6 pw2  outfall town
  plant  MODFLOW 6 pw1  outfall offsite
```

- A model's **ports** are the named places in its own files that a link may use: a HEC-HMS outlet, source or
  diversion, a HEC-RAS flow boundary, a SWAT+ channel or aquifer, a MODFLOW 6 package, a SWMM outfall or junction. A
  port's name is the name a route uses for it (`ras:d1` is the port `d1` of HEC-RAS), so a config, an error and a
  drawing call a place the same thing. `basinledger offers <config>` lists each model's ports with what is linked at
  each, and marks the ones a run still leaves open: a HEC-HMS outlet with no route, a HEC-RAS boundary on its plan's
  own flow.
- A **link** has the part and port at each end, what it carries (water, stage, weather, power, emissions, demand), its
  share and rule, its timing, and the setting in the config that makes it. The config's own forms stay as they are;
  this is the one shape they are all read into.
- `--json <file>` writes the whole as one document (`"format": "basinledger-composition"`, `"version": 1`): `jobs`,
  `parts`, `outside`, `links`, `rules`. It names the config by its file name and other files from the config's folder
  or from `~`. A picture of the run, a methods table or a tool that edits links reads this document.
- Nothing starts a model, and HEC-HMS and HEC-RAS needn't be installed (`config.load(path, engines=False)`). A model a
  study's builder makes at start-up has no files to read until it's built; it says so (`unread`) and the rest go on.
- A test holds that every route in every example's config is on a link, and that a water link's port is one its
  model's files hold, so a new kind of link can't be left out unseen.

**Where its places are** (`positions.py`). A HEC-RAS, HEC-HMS or SWAT+ part carries a `map`, read from its files:
`{crs, units, points, lines, flows, ties}`. `points` gives a port or element its x and y, `lines` a river's course by
reach, upstream first, `flows` the pairs of elements water passes between. A HEC-RAS boundary stands on its reach at its
station, and a lateral at the middle of its stretch. `crs` is there only when the files give longitude and latitude. Most
HEC-RAS geometries and HEC-HMS canvases hold coordinates and don't name their system, so Basin Ledger doesn't either;
`ties` are the elements a HEC-HMS file gives both ways, `[x, y, longitude, latitude]`, from which it can be worked out. A
long reach is thinned to 240 points: enough to draw, not to measure.

**What doesn't line up** (`gaps.py`). The config's names are held against the ports read from the files, and each that
isn't there is a gap: `{kind, part, text, port, setting, near}`, where `near` is the closest names the files hold.
`links` prints them and the document carries them. Kinds: `missing` (a name the files don't have), `unlinked` (a place
every run needs linked), `direction` (a withdrawal at a reach's upstream end or from a SWMM node that isn't storage, a HEC-RAS
outlet where the river flows on into a junction)
and `unread` (files not read, so not checked). A run refuses the first three too, one at a time and only once its models
start. Whether models agree on time, area or datum isn't checked here. Every example lines up, and
`tests/test_gaps.py` breaks each kind of name on purpose.

Next, in this order: ports read straight from model files with no config; a config that `load` still refuses (it stops
at the first problem in the file itself) described with its gaps; rules for wellfields.

**A run as one file.** `basinledger export` makes a composition with its models, maps and weather into one file someone
else can open, check and move to other weather: [design/shared-runs.md](design/shared-runs.md).

## Still open, for when it's built

1. A surface model whose start differs from `[run] start`: refused (proposed), or offset with a warning as MODFLOW 6
   is now.
2. Rules acting on model inputs, limited to inputs the wrappers declare as settable: whether, and when. Not built in
   rounds B or C: transfers, the way a rule moves water and books it, are built around SWAT+ intakes; generalizing
   them to any source route and any receiving route (a `swmm:` node, a well) is the likely form.

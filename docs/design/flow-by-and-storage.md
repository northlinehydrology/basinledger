# Intakes at low flow: flow-by, switching to storage, and releases for a downstream intake (designed and built Dec 11, 2026)

Status: Andrew approved the six recommended decisions (end of this note) on Dec 11, 2026; built the same day
on branch flowby-rules, tested in `tests/test_flow_by.py`. Not released.

Asked by the Rappahannock study (Dec 11, 2026). In the model, Fredericksburg's flow in August 2002 collapses in the
last reach. The Motts Run river intake there takes a fixed reported draw of about 0.39 m3/s (DEQ, monthly, replayed
daily) from a river that is itself about that size. About half low above the intake leaves about 5% below it (0.02
against 0.34 m3/s observed). Real intakes don't run like that:

- a permit's **flow-by** lets the intake take only the flow above a minimum instream flow;
- the Motts Run plant can **switch** to Motts Run Reservoir when the river is held back, and the river pump station
  **refills** the reservoir only at higher flows, under its own flow-by;
- Hunting Run Reservoir **releases** stored water to the Rapidan at low Rappahannock flow, so it can be drawn at the
  Motts Run intake downstream.

So one user's share of a river grows as the river falls, until a rule stops it. This note adds that to Basin Ledger
as operating rules on the routes, systems and transfers it already has. Study values (each permit's minimum, the
floors, the release's size) stay in the study.

## What Basin Ledger already has

- **Rules at the pause** (`rules.py`): decided from yesterday's state, applied to the coming day, strictest wins,
  `rule:<name>:active` booked. `curtailment` caps a user's `limit` the day after its channel was below a threshold.
- **Transfers** (`operations.py`): a SWAT+ intake (on a channel or a reservoir) or a well to a point source, at the
  rate the rules set. What the intake delivered goes into the point source the next day, held overnight.
- **`pumped_storage`**: pump the flow above `above` into a reservoir while it is below `below` x pool.
- **`release`**: release a channel's deficit below `below` from a reservoir, never below `keep` x pool.
- **Systems with priority sources** (`chain.py`): `priority = 1, 2, ...` with a fixed `capacity` each. What no
  source is asked for is booked in the system's `shortfall` and its customers' `unmet`.
- **`ReportedUser`** takes a `limit` and scales the day down to it.
- **SWAT+ caps an intake at what the channel has**; the rest is `route:<r>:shortfall`.

## What is missing

1. **No rule draws only the flow above a minimum.** `curtailment` switches a fixed limit on and off. A flow-by's limit
   is the flow above the minimum, and it changes every day.
2. **Rules read the channel's outflow, which is after the day's draws there.** SWAT+ places of use take from a
   channel's outflow after routing, so `state.flows[c]` is what was left. A pump that ran yesterday sees less river
   today than was there, and switches off; then on again. `pumped_storage` and `release` both read it this way. (No
   study uses either today. The Clam study's `curtailment` rules watch channels its campus doesn't draw from, so they
   are unaffected.)
3. **A source's capacity is fixed**, so a system can't move what the river can't give onto its reservoir, and a
   system on reported shares (the Rappahannock's) can't switch at all.
4. **A release arrives two days after the low flow it answers.** The rule reads yesterday's flow, and the transfer
   holds its water overnight. It is also sized to a channel's deficit, not to what an intake was held back, and
   it reads a flow that already includes its own release, so it swings day to day.
5. **The shortfall is one number.** A system's `shortfall` lumps together water no source was asked for and water a
   source didn't deliver.

## What can't be done at the pause, and how it is handled

A rule decides before the day, and the day's flow at the intake is known only after SWAT+ has run it. Every choice
here is about how to live with that.

**Recommended: decide from a forecast of today's flow, and measure what the forecast got wrong.** The rule reads
the flow above the intake yesterday (outflow plus the day's draws there) and forecasts today's:

- `forecast = "recession"` (proposed default): today = yesterday x min(yesterday / the day before, 1). A falling
  river is assumed to keep falling at its last rate; a rising one is assumed flat, never rising.
- `forecast = "persistence"`: today = yesterday.

After the day the run books how far the draw took the channel below its minimum (`below_minimum`, below). Operators
also decide from the last gage reading, so this is close to how intakes really run.

How large the error is, from the observed Fredericksburg record (01668000, Jul-Sep, days below 1.5 m3/s; the gage is
below the intake, so this only gives an idea): with persistence the over-allowance averaged 0.052 m3/s in 2002 (90th
percentile 0.113, largest 0.184, on 26 of 41 days). With the recession forecast it averaged 0.015 (0.054, 0.093, on 15
days). In 2010 the numbers were 0.062 and 0.039. Against a 0.39 m3/s draw that is a real error on falling days, and
the recession forecast removes most of it.

**Not recommended now:**

- *Same-day decisions through a probe.* A second SWAT+ runs the day first, the intake's flow is read, and then the
  run's SWAT+ runs it (as `[exchange] timing = "same_day"` already does for the exchange). That is exact apart from
  upstream rules interacting, but it doubles SWAT+'s cost. The systems and users would also have to plan their day
  again after the probe. Worth building only if `below_minimum` shows the forecast isn't good enough.
- *Flow-by inside SWAT+'s allocation (swatplus-bmi).* SWAT+ 62.0.1 has a `const_min` on a channel place of use, but it
  only stops the draw when the flow is already at or below the minimum. Above it, the place takes its whole demand,
  down to an empty channel. A real flow-by would be new process in the wrapper, against its pure-wrapper rule.

## 1. Flow-by: `kind = "flow_by"`

```toml
[[rules]]
name = "motts_permit"
kind = "flow_by"
routes = [{route = "swat:place_of_use:motts_river"},                   # the senior: the plant's supply
          {route = "swat:place_of_use:motts_fill", minimum = 13.0}]    # a junior with its own, higher minimum (refill)
minimum = 1.5            # m3 s-1: a number; 12 monthly values; or {share = 0.3, of = 45.0}, a share of mean annual
                         # flow, the mean stated in m3 s-1 [A] (never the model's own mean, which moves with calibration)
forecast = "recession"   # or "persistence"
variances = [{from = 2002-08-30, to = 2002-12-31, minimum = 0.3}]      # optional: a declared drought's relief
                                                                       # (9VAC25-210-390), dates and values the study's [A]
```

- All the routes are SWAT+ places of use on one channel (refused otherwise; a reservoir's intake has `floor`, part 2).
- **The day's allowance**, m3 s-1, from the forecast flow above the intake, F: route i may take
  `max(F - minimum_i - (the allowances of the routes listed before it), 0)`. The senior's own minimum is the rule's
  `minimum`. A junior's minimum is its own, never below the rule's. Each route is allowed what is left after the
  routes listed before it take all of theirs. That is conservative, and it doesn't depend on the order in which the
  driver plans the day.
- **Whatever draws through the route is capped at its allowance**, as a new control on the route (`route:<r>`,
  `limit`). Several rules on one route: the smallest wins, as for every limit.
  - A system's source: its request is the smaller of what the plan wanted and the allowance. What was held back goes
    to the source's fallback (part 2), or is left unasked.
  - A transfer (a refill pump): the smaller of its rate and the allowance.
  - A user: its `limit`, if its component takes one (refused at the start if it doesn't). `ReportedUser` gains an
    output, `water_user_water__unmet_demand_volume_flux` (the name the systems already use): the reported day less
    what the limit let it take. So a replayed draw that was held back is booked, never dropped.
- Several parties on one route share its allowance in planning order. A route under a flow-by with more than one
  party is refused in this build: the Rappahannock's intakes each have their own place of use.

## 2. Switching to storage: a source's `fallback`, and a reservoir's `floor`

```toml
[[utilities]]
name = "motts_run"
sources = [{route = "swat:place_of_use:motts_river", fallback = "swat:place_of_use:motts_reservoir"},
           {route = "swat:place_of_use:motts_reservoir", floor = 0.2}]   # floor: a share of the pool (or {m3 = ...})
shares = "motts_shares.csv"          # the reported split, kept on days nothing holds the river back
```

- **`fallback`** names another of the system's sources. What a flow-by held back of this source today is asked of
  the fallback instead, up to its own limits. That works with constant, monthly, dated or priority shares. The
  reported split is kept whenever the river can supply it; only the part held back moves. Priority sources already
  switch by themselves once the river's capacity is capped, so they don't need it.
- **`floor`** on a source drawing from a SWAT+ reservoir (`res:<r>`) caps its request at
  `(volume at the end of yesterday - floor x pool) / day`, never below 0. A share of the pool; `pool` as the existing
  rules read it, SWAT+'s principal spillway volume unless given.
- What neither the river nor the fallback can give is **left unasked**, booked as `unasked` (below). It reaches the
  customers as `unmet`, as today.
- **Same day**: both the hold-back and the fallback are decided at the pause, so the reservoir supplies the plant on
  the day the river is held back. Not on the same day: if SWAT+ delivers less from the river than the forecast
  allowed, the reservoir can't make it up that day. It is the river route's shortfall, booked, and the system's
  unmet.
- **Refill** is the existing `pumped_storage` (a transfer from the river into the reservoir) or a replayed fill user
  (the Rappahannock's `motts_fill`), listed as a junior route under the intake's `flow_by`. Its own minimum is the
  permit's refill threshold (20-40% of mean annual flow in the 1998 report). Its `below` x pool already stops it at
  full pool.

## 3. A release for a downstream intake: `release` with `support`, and a same-day transfer

```toml
[[transfers]]
name = "hunting_release"
from = "swat:place_of_use:hunting_out"        # an intake on res27
to = "swat:point_source:hunting_back"         # a point source on the Rapidan below the dam
capacity = 1.0
timing = "same_day"                           # new: in the channel the day it leaves the reservoir

[[rules]]
name = "support_motts"
kind = "release"
transfer = "hunting_release"
support = "motts_permit"                      # new: the flow_by rule of the intake it supports
reservoir = "res27"
keep = 0.3
margin = 0.1                                  # optional: released over what is needed, for losses on the way [A]
```

- **`support`**: the release aims to give the supported intake its wanted draw plus its minimum. Its rate is the
  smallest of the capacity, what the reservoir holds above `keep` x pool over a day, and
  `(1 + margin) x max(minimum + wanted - natural, 0)`. Here `wanted` is what the intake's parties asked yesterday
  before the cap, and `natural` is the flow above the intake yesterday less the release that went into the river
  that day (the rule keeps it in its memory). Sizing from the natural flow, not from the flow with the release in it,
  keeps the release from switching on and off. The existing `below = <m3 s-1>` form stays as it is.
- **The supported flow_by counts today's release**: its forecast is the natural flow's, plus the release going into
  the river today. Release rules are decided before flow-by rules at the pause, so the flow-by knows today's release.
  If SWAT+'s routing holds some of the release back in the reaches between, the intake takes a little more than was
  there that day. That is booked in `below_minimum`, and `margin` is for it.
- **`timing = "same_day"`** on a transfer from a SWAT+ reservoir: the point source today is today's request, and the
  reservoir's intake takes it the same day. The release no longer waits overnight. The reservoir almost always has
  it, because the rule sizes the release from yesterday's volume above `keep`, and SWAT+'s reservoir intake takes
  from the storage after the day's inflow. If the reservoir still delivers less (SWAT+'s 4-byte rounding, the day's
  evaporation and seepage, or another intake on the same reservoir served first), the difference is **owed**: taken from the reservoir the next day on top of the request, and
  never sent twice. It works like the exchange's owed water and is checked the same way at the run's end. What is
  owed beyond a day may be no more than `owed_tolerance` (default 1%) of what the transfer moved.
  - Not built [A]: same-day transfers with transport or salt (the point source's load would need the reservoir's
    concentration before its day), or from a well. Both are refused at the start.
- **Travel**: SWAT+ routes the released water down the reaches in the day it is released, with its own storage,
  losses and the exchange with the aquifer. So what arrives at the intake is the model's, not the rule's.

## 4. Reading the flow above an intake (a fix to existing rules)

`State` gains `flow_above(channel)`: yesterday's outflow plus everything that day's places of use took from that
channel (`route:<r>:delivered`). `flow_by`, `pumped_storage` and `release` read it. `curtailment`, `dry_mode` and the
others keep reading the outflow, which is what a gage below an intake sees.

This changes `pumped_storage` and `release` runs: the pump no longer sees its own draw. No study uses them; the
synthetic operations test's expected rates change with it.

## The ledger

Under `flowby:<name>:`, each day (m3 unless stated):

- `flow_above`: yesterday's flow above the intake; `forecast`: today's, as the rule used it; `minimum` (the day's,
  after variances, m3 s-1 x day).
- `allowance:<route>`; `wanted:<route>` (what the parties asked before the cap); `held_back:<route>`;
  `drawn:<route>` (the route's delivered); `short:<route>` (the route's SWAT+ shortfall).
- Pair: `wanted:<route>` = `drawn:<route>` + `held_back:<route>` + `short:<route>`.
- After the day: `flow_left`, the channel's outflow today; `below_minimum` = the smaller of the routes' draw and
  `max(minimum - flow_left, 0)`. This is how far the intake itself took the channel below its minimum: the
  forecast's error, not a breach of the books. A run's summary lists its total, its largest day and how many days it
  was above zero.

For systems, under `utility:<name>:`: `source:<r>:held_back` (what the flow-by held back) and `source:<r>:fallback`
(how much of it the fallback took on), and `unasked` (asked of no source). The pair becomes `shortfall` = `unasked`
+ the sum over sources of (`requested` - `delivered`).

For transfers, under `transfer:<name>:`: `held_back` (rule rate less the flow-by's cap); with `timing = "same_day"`,
`owed`, and the pair `sent` = `delivered` + `owed` - `owed yesterday`.

For users: `user:<name>:unmet` from the component's unmet output, where it has one.

`rule:<name>:active` stays: 1 on a day the rule held something back or released.

**Mass balance.** Nothing here makes or loses water. A flow-by only lowers a request, and what isn't asked stays in
the channel. A fallback moves a request from one route to another. A same-day transfer sends what it took, with the
gap carried as owed. Every route keeps its own pair, requested = delivered + shortfall. The tests close the channel,
the reservoir and the system to the run's tolerance (1e-9 between float64 parts, SWAT+'s 1e-6 across its side).

## Restarts and replays

- The rules' memory (yesterday's release, the day before's flow for the recession forecast) is in `rule_memory`,
  saved with a restart. A same-day transfer's owed water is saved with its held water.
- A replay record holds each day's controls already (the restrictions' cuts). It gains the route caps, the
  fallbacks and the same-day transfers' owed water. A replay puts the caps back on before the systems plan again. An
  older record is refused for a config with a flow-by.

## Not in this build

- **Off-stream storage** that isn't a SWAT+ reservoir: a tank in the ledger (`[[storages]]`, route
  `storage:<name>`, volume, floor, no evaporation or seepage [A]). The Rappahannock's three reservoirs (res26, 27
  and 28) are all SWAT+'s, so nothing needs it yet. It would take a day or so when a study does.
- Same-day decisions through a probe (above).
- Several parties sharing one route under a flow-by.
- A flow-by on a well (streamflow depletion permits). It would be the same rule with a stream depletion estimate in
  place of the draw; not asked for.

## Tests

1. **A toy river** (a stub surface model, as `tests/test_same_day.py`'s `FakeSwat`, with a reservoir upstream, two
   reaches and an intake; the natural flow falls through the minimum and recovers):
   - **the draw**: the intake takes the demand at high flow, the flow above the minimum as the river falls, and
     nothing below it. `held_back` and the user's or system's `unmet` add up to what was wanted.
   - **the switch**: a system on reported shares moves exactly what was held back to its reservoir, down to the
     floor and no further. Then it goes `unasked` and `unmet`.
   - **the release**: the upstream reservoir releases once the intake is held back. Sent the same day, it raises the
     intake's allowance the same day. It stops at `keep`.
   - **refill**: a junior pump fills the reservoir only above its own minimum and below full pool.
   - **mass balance**: every day, the channel (upstream inflow + release = draws + outflow), the reservoir
     (volume change = inflow + refill - release - its own outflow), the system and the ledger's pairs close. A
     same-day transfer's owed stays at zero on the toy, and is forced non-zero in a case of its own.
2. **On Osu_1hru with SWAT+** (the operations test's project): a flow-by on `cha01`, a fallback to `res01`, the
   ledger closing each day, and a restart matching bit for bit.
3. **Unit tests** for each rule: the minimum's three forms, variances on their dates, both forecasts, juniors after
   seniors, `support` sized from the natural flow, and the refusals (routes on several channels, a party without a
   `limit`, a same-day transfer with transport).
4. The existing operations test with its expected pump rates read from the flow above the intake (part 4).

A short entry in `docs/design.md` under "Operating rules for systems and reservoirs", the rules listed in
`rules.py`'s docstring, and a changelog line.

## For Andrew to decide

1. **Timing.** Decide at the pause from a forecast, with the error measured each day (`below_minimum`). Default
   forecast: recession (persistence as the option). A probe for exact same-day decisions only if the measured error
   calls for it. *Recommended.*
2. **Fix how `pumped_storage` and `release` read a channel**: the flow above the intake, not the outflow after their
   own draw (part 4). It changes their results; no study uses them. *Recommended.*
3. **Switching by `fallback` on a source**, keeping a system's reported split except for what is held back, over
   requiring priority sources. *Recommended.*
4. **Same-day transfers from a reservoir**, with owed water, so a release reaches the river the day it leaves.
   *Recommended.*
5. **Off-stream storage**: left out until a study needs it. *Recommended.*
6. **Drought variances** on a flow-by (dated relief): in, since 2002 is the drought the study is looking at.
   *Recommended.*

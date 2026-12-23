# Dated land change: SWAT+'s HRUs changing land use on dates (design, Dec 14, 2026)

Status: decided by Andrew on Dec 22, 2026 (Decisions, at the end) and built (As built, at the end): swatplus-bmi's
settable land use (swatplus-bmi PR 38) and Basin Ledger's `[land_change]` (`coupling/landchange.py`) and trajectory
helper (`trajectories.py`). Asked by Andrew on Dec 14, 2026, from the Rappahannock study's recalibration on
WY2000-2011, whose base case has no land change: "it's a clear use case for our linkage."

## Why

One capability serves three uses:

1. **A base case with its own history.** The Rappahannock runs 1991-2025 on one map, USGS Annual NLCD 2021. Basin-wide
   developed land went from 5.7% (1997) to 7.2% (2021), more around Culpeper, Warrenton and Fredericksburg. Since
   stage 4 (Dec 7) the calibration is WY2000-2011, so the model calibrates on years about 1.2 points less developed
   and 1.3 points more forested than its map (the study's `landuse/NOTES.md`). Annual NLCD has every year from 1985
   in one legend, so the data exists.
2. **Scenario campuses with dated phases:** pre-construction, construction, built out. Andrew approved this on Dec 5
   for runoff, sediment and organic N and P ("the run off will be important even if the land use change is small for
   many future studies").
3. **SWMM site footprints.** Basin Ledger takes a site's land out of SWAT+'s copy, from the first day (Placing water
   users) or on one date by the study's own `hru_fr_update` table (A dated handover of a site's land). The land's
   phases before the handover aren't Basin Ledger's yet.

What they share: an HRU's land use changes on a date, the water on it stays where it is, the HRU-to-cell map stays
fixed, and the ledger shows the area by land use every day.

## The earlier decision, and what changed

Andrew remembered agreeing to keep land use change out of Basin Ledger and swatplus-bmi. It's on record three times:

- **Nov 4, 2026, scoping swatplus-bmi.** The plan said users "can't overwrite storage, change land use or soils mid-run,
  or edit parameters." Andrew: "that is ok, since those would be, sceario level inputs and definition." swatplus-bmi's
  README still says it: "Not storage, land use or soils; those are scenario inputs."
- **Dec 2, Placing water users** (design.md). A dated `lu_change` on SWAT+'s HRUs was weighed and a nested SWMM site
  per user chosen instead. A footprint on part of several HRUs would need each split in the run's copy (new HRUs in
  hru.con, hru-data.hru, the routing and landscape units, object.cnt and the recharge map), and calibration
  parameters set by HRU range would miss the new ones silently.
- **Dec 5, A dated handover of a site's land** (design.md): "Basin Ledger stays a coupler: the land use change and its
  erosion (pre, construction as bare and graded, built out) are the study's SWAT+ input (`lu_change` and
  `hru_fr_update` in its scenario decision tables)." Option C, Basin Ledger writing the scenario table, was refused:
  "Basin Ledger would be changing SWAT+'s land, and its table would collide with the study's own `scen_lu.dtl`."
  The same day swatplus-bmi tested `lu_change` and `hru_fr_update` across a save and a load
  (`tests/test_land_change.py`, 0.22.0), found SWAT+ item 30 (below), and listed the warm-start limit.

What changed since:

- **The base case needs it, not just scenarios.** With calibration on WY2000-2011, the static 2021 map is wrong for
  the calibration years, by more than the product difference for developed land and forest (NOTES, Nov 19).
- **A basin's schedule isn't a hand-written table.** Thousands of HRUs changing over 25 years need start-up checks,
  calibration that survives the change, the recharge map held fixed and the area in the ledger. Those are a link's
  parts (principle 8), so they are Basin Ledger's. The Dec 5 refusal stands in one respect: Basin Ledger still
  doesn't decide the land. The study gives the schedule; Basin Ledger runs it, checks it and books it.
- **The split problem from Dec 2 goes away** when the HRUs come from the build (below), not from splitting in the
  run's copy.
- **The Nov 4 line was about storage and parameters set by a caller.** The recommended mechanism (option D) calls
  SWAT+'s own land use change action. It sets no storage and no parameter. It does make land use settable through the
  wrapper, so the README line would change. That is Andrew's call (decision 1).

## What SWAT+ 62.0.1's `lu_change` does (read in the source)

`actions.f90`, `case ("lu_change")`, for HRU `j`:

- sets the HRU's land use (`hru(j)%land_use_mgt`, `dbs%land_use_mgt`, the name) and writes a line to
  `lu_change_out.txt`;
- `hru_lum_init`: the plant community's name, the management schedule, the land use's calibration group, the
  structure indices (tile, septic, filter strip, grassed waterway, user BMP), the curve number row and conservation
  practice;
- `plant_init(1, j)`: deallocates and rebuilds the plant community. Biomass, roots and yield go. The surface residue
  is reset to the new community's initial residue (`rsdin`). Each plant's residue in the soil layers (`soil1(j)%pl`) is
  reallocated without a value set. Plants start dormant. The schedule restarts at its first operation on or after
  the run's first day of the year (`time%day_start`), rotation year 1. Also set again: each plant's `epco` from the
  HRU's (so a calibrated `epco` carries), the USLE P and LS factors, the urban type and its runoff option
  (`urb_lu`, `urb_ro`), and overland Manning's n (`ovn`);
- `cn2_init`: CN2 from `cntable.lum`'s row for the new land use and the soil's hydrologic group, then `curno`
  (S_max, the retention shape). **Any `calibration.cal` change to `cn2` is lost**, since that is applied once, at
  start-up (`proc_cal`);
- the composite USLE factor (`usle_mult`), as `hydro_init` does.

What it leaves alone:

- **All the water.** Soil water by layer and in total, snow, canopy storage, the lag stores, the aquifer. The HRU's
  area doesn't change. Water is conserved through the switch by construction; the ledger shows it (below).
- The soil, its nutrient and carbon pools (legacy nitrogen in a former field stays in the soil).
- The HRU's hydrology record (`hydrology.hyd`: `esco`, `canmx`, `perco`, `lat_ttime`, `cn3_swf` and the rest), with
  any `calibration.cal` changes to them.
- **The time of concentration and surface lag** (`tconc`, `brt`, `time_conc_init.f90`), computed once from the
  starting land use's `ovn` and the HRU's area. MUSLE's peak rate uses `tconc` (`ero_pkq.f90`). A forest HRU that is
  built on keeps the forest's slower surface lag and lower peak rate.
- Wetland and paddy storage (`surf_stor` is the HRU's, not the land use's).

Where stock SWAT+ falls short, and what follows:

| Behaviour | Effect | In this design |
|---|---|---|
| CN2 reset to the table | a calibrated CN is lost at the change | calibrate CN in `cntable.lum` (Calibration below) |
| `tconc` and `brt` not recomputed | built land keeps the old surface lag and MUSLE peak | [A]; measured in test 9; drafted as a question upstream |
| hydrology record unchanged | built land keeps the old `esco`, `canmx`, `perco` | [A]; decision 3 |
| `urb_lu` never reset to 0 (`plant_init` sets it only when the new land use is urban) | urban to non-urban keeps urban washoff | refused; drafted upstream |
| `ovn` kept when the new land use's name isn't in `ovn_table.lum` | silent | refused at start-up |
| tile and septic not installed (`structure_set_parms` isn't called) | a new land use's tile or septic does nothing | refused |
| item 30: a land use whose schedule has auto operations and that no HRU starts with crashes on the day (swatplus-bmi design.md) | segfault | refused at start-up |
| plants and residue dropped | N, P and C leave SWAT+'s books | booked as mass leaving (The ledger) |
| a mid-year change into a scheduled land use waits for the schedule's next date | that year's earlier operations are skipped | warned; base-case dates on Jan 1 |

None of these touch the water balance. Each is SWAT+'s behaviour, so swatplus-bmi keeps it, and Basin Ledger refuses
or books what a study shouldn't run into silently.

## HRUs from the overlay of the dated maps

SWAT+ changes a whole HRU. So every area with its own dated history has to be its own HRU, and that has to happen in
the build: in the run's copy it is the Dec 2 split problem. QSWAT+ makes HRUs from one land use raster, so the
build's raster becomes a **trajectory map**: each cell's class is its sequence of land uses on the schedule's dates.
Each trajectory gets a land use code of its own in QSWAT+'s lookup and the editor's tables, a copy of its first land
use, as the Rappahannock added `udct`. QSWAT+ then makes HRUs as usual: same thresholds, same rules. After the editor,
each HRU's `lu_mgt` in hru-data.hru points back to its first land use's row. The HRUs stay apart (QSWAT+ already made
them), and outputs, calibration groups and land use conditions see real land uses. The study's schedule CSV is written
from each HRU's trajectory.

Splitting land into HRUs changes SWAT+'s results a little even with no change scheduled: `tconc` grows with an HRU's
area (`time_conc_init.f90`; the Dec 1 footprint finding). So the trajectory build is the build that gets calibrated,
and test 1 measures the split's effect.

**The HRU-to-cell map stays fixed.** It is made once from the trajectory raster, as now (the Rappahannock's
`coupled/hru_map.py` reads QSWAT+'s land use raster). An HRU's ground never moves; only its land use does. Recharge
HRU by HRU, the soil link's pieces and riparian ET keep their maps.

For scenario campuses (use 2), the candidate footprints go into the same build as their own trajectory classes
(first class until their date), so a scenario without a campus runs those HRUs unchanged. A footprint not in the build
uses the existing partial-HRU route (a SWMM site from the first day).

### For the Rappahannock: how many HRUs (estimates [A])

Estimated from the study's own rasters and QSWAT+'s rules as built (land use 0%, soil 8%, one slope band; each
landscape unit's pieces). The estimator reproduces the build's 33,525 HRUs to within 5 (33,530). Script and output in
the shared notes folder (`land-change-hru-estimate.py`, its output, and `land-change-fetch-annual-nlcd.py` for the
years the study hadn't fetched). "Floor" drops a
trajectory's land in a landscape unit below that area and leaves it at its 2021 class, as now.

| Trajectories | No floor | 1 ha floor | 5 ha floor |
|---|---|---|---|
| none (the build) | 33,525 | | |
| every class change, 1997 against 2021 | 80,400 (2.4x) | 54,600 | 39,500 |
| new developed land only, 1997 against 2021 | 45,200 | 38,700 | 34,500 |
| every class change, each year 1997-2021 | 233,900 (7x) | 60,300 | 37,200 |
| new developed land, dated by year | 71,700 | 37,000 | 33,600 |
| new developed land, dated at 2001, 2008, 2015 and 2021 | 55,600 | **39,100 (+17%)** | 34,200 |

- 10.2% of the basin's cells (420 km2) change class between 1997 and 2021, mostly pasture and crops trading places and
  forest cut and regrowing as grass and shrub (NOTES). That is rotation and harvest, not conversion, and the build's
  rotations already carry much of it. 64 km2 is newly developed.
- Yearly dating splits each landscape unit's new developed land 24 ways. With a 1 ha floor only 31% of it keeps a
  dated HRU of its own; dated at the study's four maps, 63% does.
- Recommended for the Rappahannock: new developed land, dated at its existing Annual NLCD maps, 1 ha floor, changes
  on Jan 1 of the map year [A]: about 39,100 HRUs. At 2.9 h per member now, about 3.4 h if time follows HRU count [A].
  150 trajectory codes for QSWAT+.
- The existing data center parcels are burned in on the 2021 map. Their dates come from their records (the existing
  users rule: campuses as users with dated phases), not from the map.

## The options for the switch

All use SWAT+'s own `lu_change`. They differ in how it is triggered.

- **A1. Scenario tables (`scen_lu.dtl`), written by Basin Ledger into the run's copy, merged after the study's own.**
  Stock, no wrapper change. But SWAT+ evaluates every scenario table for every HRU every day (`time_control.f90`: for
  each table, `conditions(j)` and `actions(j)` for all HRUs). A table can only find its HRUs by a land use condition,
  so each trajectory keeps its own land use name all run, and calibration conditions by land use need expanding. A
  table naming one HRU in its action runs that action once for every HRU in the basin (the action's object is fixed,
  the loop isn't; `max_hits` is read and never used in 62.0.1). Cost: tables x HRUs x days. The Rappahannock's 150
  trajectories at 39,100 HRUs are about 6 million table checks a day. At tens of nanoseconds each [A], that is
  minutes to an hour over a 35-year run, to be measured (test 13). Fine for a scenario's few phases, doubtful for a
  basin's history. A table's dates are also part of SWAT+'s memory, so a saved state restores the warm-up's tables
  over a scenario's (Restarts below).
- **A2. Auto operations (`lum.dtl`) on per-trajectory schedule copies.** Stock. Basin Ledger writes, in the run's copy,
  a land use and a schedule copy for each trajectory with one auto operation (`lu_change` on its date). SWAT+ checks
  it only for that schedule's HRUs, so the cost is small. Basin Ledger then writes landuse.lum, management.sch and
  lum.dtl rows into SWAT+'s copy, the role the Dec 5 note refused, and land uses keep copy names until they change.
  A forest land use with no schedule (`mgt = null`, every Rappahannock forest) needs an empty schedule to carry the
  auto operation.
- **B. Area shifts between fixed-class HRUs (`hru_fr_update`).** Fewer HRUs, but SWAT+ keeps water as depths, so a
  shrinking HRU loses its water and a growing one gains water from nowhere. Making it conserve needs soil water set
  through the BMI: storage, which the Nov 4 scope excludes and swatplus-bmi doesn't offer. Refused.
- **C. One build per period** (a 2006 map for the calibration years). No new capability, and a run can't move from
  one build to the next. It stays a study's fallback, not a design.
- **D. swatplus-bmi runs SWAT+'s own `lu_change` for an HRU when Basin Ledger sets it (recommended).** A new input on
  the HRU grid: the land use (landuse.lum's row) for the coming day. At the pause, before the day's water allocation
  and command loop, the wrapper runs SWAT+'s `actions` routine on a one-row `lu_change` table it holds. So the code
  that runs is SWAT+'s, line for line, including the line in `lu_change_out.txt`. The test of faithfulness is an
  identity: a set on day D gives every output file byte for byte the same as a `scen_lu.dtl` change on day D (both
  run before the day's computing; projects with manure allocation are the exception, since `mallo_control` runs
  between the tables and the pause, and are refused until tested).
  - Cost: one call per change. No per-day table checks.
  - HRUs are addressed by index, so they keep their real land use names. No copies in SWAT+'s files, and Basin Ledger
    writes nothing into landuse.lum, management.sch or the tables.
  - Basin Ledger reads the HRU before and after the set at the same pause, so it books exactly what SWAT+ dropped
    (The ledger).
  - A scenario's changes after a warm-up's saved day are issued by Basin Ledger after the load, so scenarios from a
    shared warm-up work (Restarts).
  - Later, a rule can change land (a campus built when its supply is secured), not only a date.
  - Against: a new settable in swatplus-bmi, and the README's "not land use" line changes. It sets no storage and no
    parameter; what changes is the same as a scenario table would change.

**Recommended: D**, with A1 kept for the Dec 5 handover's `hru_fr_update` (a study's few tables), and A2 as the
fallback if Andrew wants swatplus-bmi's scope unchanged. The rest of this note holds for A1 and A2 too, except where
it says D.

## The schedule

```toml
[land_change]
schedule = "land/changes.csv"            # or a list: the base case's file, then a scenario's
# groups = "land/groups.csv"             # land_use,group: the ledger's area by group too (developed, forest, ...)
```

`changes.csv`, one row per change; an HRU's land use before its first row is its own in hru-data.hru:

```
hru,date,land_use
hru004121,2001-01-01,urld
hru004121,2015-01-01,urmd
hru031877,2027-04-01,bare_graded
hru031877,2028-10-01,site:east_campus
```

- `land_use` is a landuse.lum name, or `site:<name>`: the land is handed to that SWMM site on the date. That row and
  the site's `from` must agree. The handover itself is the Dec 5 one, as built (the study's `hru_fr_update` table,
  checked on the day).
- A scenario's file adds rows. Two rows for one HRU on one date, and a row whose land use is already the HRU's on
  that date, are refused.
- Placement (Placing water users) writes a placed user's footprint rows from its phases when its footprint HRUs are
  stated (`hrus`) and exist in the build.
- Changes take effect on the date's morning: SWAT+ computes the whole day on the new land use.

## Calibration

`cn2` set in `calibration.cal` is lost at a change. Two fixes, both stock:

- **CN calibrated in the curve number table (recommended).** A new SWAT+ target, `cntable:pctchg:rows=<cn_lu,...>`,
  multiplies those rows of the run's copy of `cntable.lum`, written at full precision. SWAT+ makes CN2 from the table
  at start-up and again at every change, so each land use always has its calibrated CN. At start-up it gives the same
  CN2 as `cn2:pctchg` on the HRUs using those rows, to the files' precision (test 8). The plant-ET curve number rule
  (Dec 13) already rescales S when S_max changes.
- A `cn_update` action after each change, carrying the new land use's parameter. It only works with tables (A1, A2),
  and it ties the tables to the calibration's values.

With a schedule, a `cn2:` target that touches an HRU with a change is refused: the parameter would act only until the
change, without saying so.

The other HRU-level parameters (`esco`, `epco`, `perco`, `lat_ttime`, `cn3_swf`, `canmx`, `awc`) stay on the HRU all
run. A changing HRU is in its first land use's group by default [A]. A study may put it in its final land use's group
instead (decision 3). Either is an assumption until SWAT+ can change them on a date.

## The ledger

Every day:

- `land:area:<land_use>` (m2): the HRUs' areas (swatplus-bmi's `land_surface__area`) by their land use that day (a new
  read, below), a state. Paired: their sum = `land:area`, SWAT+'s land, every day. With `groups`, the same by group.
- `land_change:<hru>:m2` on its date: the HRU's area leaving one land use and entering another, paired with the
  schedule's row. On any other day an HRU whose land use moved, or a scheduled HRU whose land use didn't, stops the run
  with the dates and land uses.
- What SWAT+ held on the land when it changed, read before and after the set at the same pause (D): soil water by
  layer, snow, and the lag stores (`hru_wb:lagsurf`, `laglatq`, `lagsatex`), as m3. Before and after must be equal
  (`land_change:<hru>:water_carried`); a difference stops the run. No water crosses a link, so the whole-basin balance
  gains no term, and its residual on a change day is the same as on any other.
- Mass dropped: the community's above-ground mass and the surface residue before less after
  (`land_vegetation__above-ground_mass-per-area_density`, `land_surface_residue__mass-per-area_density`, times the
  area),
  as `land_change:<hru>:biomass_kg` and `:residue_kg`, leaving SWAT+'s books. Their N and P, roots, and the residue
  in the soil layers aren't offered by swatplus-bmi yet (below). Until they are, the ledger books mass only and says
  so.

Under A1 and A2 the table runs before the pause, so the before reads aren't there. Water still carries by
construction. The check falls back to the previous day's values, and mass can't be booked.

## Checks at start-up (all listed at once by `basinledger check`)

Refused, each with its reason:

- an HRU or land use the project doesn't have; a date outside the run, or on its first day (leave the change out and
  start on the land use);
- item 30: a change to a land use whose schedule has auto operations that no HRU starts with;
- urban to non-urban (`urb_lu` stays); a land use whose `ovn` name isn't in `ovn_table.lum`; a change that adds or
  drops tile drains or septic;
- a wetland or paddy HRU (`surf_stor`);
- features that read land use at start-up, on an HRU with a change, until each is taught to follow the date:
  `[soil_cover]` by land use, `[irrigation]` (each HRU's sources read from its schedule), `[[land]]` routes chosen by
  land use, salt and transport land sources `by = "landuse"`, the footprint's partial-HRU hand-off;
- a `cn2:` calibration target on a changing HRU (Calibration);
- a change on a site's footprint HRU after its handover;
- (D) a project with manure allocation, and a swatplus-bmi without the land use input.

Warned: a change into a land use with a schedule after that schedule's first date in the year (that year's earlier
operations are skipped).

## Restarts, warm starts and scenarios

- **A plain restart** carries the changed HRUs in SWAT+'s saved state (tested in swatplus-bmi 0.22.0). Basin Ledger
  saves each HRU's land use as last read and the schedule rows done. A restart on a change day issues that day's rows
  (D), or relies on the tables (A1, A2), and the day check still sees the change.
- **A warm start with new parameters** (`parameters="own"`): an HRU changed before the saved day keeps the saving run's
  post-change values, CN2 included (swatplus-bmi README). The new member's CN wouldn't reach it. Refused when any
  change precedes the saved day. The Rappahannock's recommended schedule starts Jan 1, 2001, after its warm-up starts
  from the end-of-WY1997 state, so its calibration members are unaffected.
- **A scenario from a shared warm-up** with its own rows after the saved day: under D, Basin Ledger issues them after
  the load, the same as a run from the first day (test 11). Under A1 and A2 the tables are in SWAT+'s memory, so a load
  restores the warm-up's tables over the scenario's, and such a scenario runs from the first day
  (`scenarios.from_first_day`), as sites do now.

## What swatplus-bmi needs

For D:

1. **The land use input, settable** on the HRU grid: landuse.lum's row for the coming day (an integer; the name in
   swatplus-bmi's design). It runs SWAT+'s own `lu_change` action through `actions`, as above. Read back: the HRU's
   land use. Refused: a row that doesn't exist; a set under manure allocation until tested; item 30's case (stock
   crashes). Everything else is SWAT+'s behaviour and passes through: the wrapper doesn't refuse urban to non-urban;
   Basin Ledger does. Tests: the identity against `scen_lu.dtl` on Osu_1hru and Ames_sub1, every output file, byte
   for byte; a set on one HRU changing only that HRU; across a branch, a save and a load; on the bounds-checked build.
2. **The land use, read** (also needed under A1 and A2 for the day check).

Later, read-only, for mass: the community's N and P (`pl_mass%tot`), the surface residue's (`rsd_tot`), and the
residue in the soil layers (`soil1%pl`).

Upstream questions to draft (as questions, for Andrew to post): `lu_change` recomputes `usle_mult` "as in
hydro_init" but not `tconc` and `brt` from the new `ovn`: intended? `urb_lu` isn't reset when the new land use isn't
urban; and the residue in the soil layers is reallocated without a value (`plant_init.f90`; to confirm on the
bounds-checked build first).

An opt-in fix recomputing `tconc` at a change would be the opt-in, temporary kind (Nov 27): only if test 9 shows it
matters for a study's results.

## What a study's build changes

- The land use raster becomes a trajectory map. Which changes count is a study choice with a reason (the Rappahannock:
  new developed land; pasture and crop exchange stays with management; harvest regrowth left out [A]). So are the
  dates and the floor. Trajectory codes go in QSWAT+'s lookup and the editor's tables as copies of their first land
  use. After the editor, `lu_mgt` goes back to the first land use. The schedule CSV is written from the trajectories.
- QSWAT+'s HRUs again, the editor, the study's post-editor steps (management, reservoirs, soils, urban types).
- The HRU-to-cell map again, from the trajectory raster, fixed from then on.
- The start map is the first date's: 1997 for the Rappahannock (its spin-up, 1991-1997, on it [A]; NOTES finds under
  0.3 points of change in Mountain Run over those years).
- New spin-up and warm-up, saved before the first change.
- CN parameters as `cntable` rows; the other HRU-level parameters' groups (decision 3).
- Calibration restarts on the new build, once (structure before restart).
- A helper that makes the trajectory map, lookup and schedule from dated rasters is general (any SWAT+ study with
  dated maps). It could live in Basin Ledger beside `mapping.py`, or in the study (decision 5).

## Sign, predicted before the build

- Pasture or forest to developed: CN2 up, so more surface runoff on storm days; less infiltration, percolation and
  recharge; ET down where the developed land use's plants transpire less. Storm peaks up, base flow down over years.
  For the Rappahannock against the static 2021 map: the early calibration years have less developed land, so less
  storm runoff and a little more base flow in the developed headwaters; basin-wide, small next to the 2-5x drought-low
  misses.
- Construction (bare, graded): little cover and a high USLE C, so sediment up while bare; built out, sediment down
  (impervious, and urban `fimp` in `ero_ovrsed.f90`). Built land keeps the old land use's `tconc` [A], so its MUSLE peak
  and sediment are lower than SWAT+ would give a built HRU from the start.
- On a change day, water carried equals water before; mass dropped is above zero for a vegetated HRU in leaf, near
  zero for a winter change.

## Test plan (synthetic)

A project writer, `examples/synthetic/landchange.py`, like `handover.py`: Osu_1hru made upland (as swatplus-bmi's
0.15.0 tests do) and split into three HRUs of the same soil in its one landscape unit. H1, 3 ha of pasture, becomes
`urld` on Jan 1, 2012. H2, 2 ha of forest, is graded bare on Apr 1, 2013 and built on Oct 1, 2014. H3, 5 ha, never
changes. Coupled both ways to the 10 x 10 grid, with an HRU map that puts each HRU on its own cells. Ames_sub1 (12 HRUs,
crop schedules) for scheduled land uses and item 30.

1. **The split alone.** Three HRUs with Osu_1hru's land and no schedule, against the one HRU: per-area outputs differ
   only through `tconc` (surface lag, MUSLE peak). The difference is reported, so a study knows what the trajectory
   build costs before any change.
2. **No schedule, no change.** Every golden reference byte for byte.
3. **(D) The wrapper identity,** through Basin Ledger: a schedule against the same changes in `scen_lu.dtl`, every
   SWAT+ output file and every ledger byte for byte.
4. **Water carried.** On each change day, each HRU's soil water by layer, snow and lag stores the same before and
   after; SWAT+'s HRU and basin balances closing every day; every ledger pair every day; the whole-basin residual on
   change days the same as without the schedule.
5. **Area by land use.** Sums to 10 ha every day; exactly H1's area moves on its day and nothing on other days; a
   schedule a day early or late (a table one day off, A1) stops the run on the day.
6. **The map fixed.** The map's rows identical before and after; `recharge:made` held to SWAT+'s aquifer recharge
   every day; H1's percolation per area down after its change (the predicted sign).
7. **Signs.** H1: surface runoff up, percolation and ET down. H2: sediment up while bare, down once built. Predicted
   here, checked by the test.
8. **CN.** `cntable` rows against `cn2:pctchg` on the same HRUs at start-up (the same CN2 to the files' precision);
   after a change, the HRU's CN2 (`hru_wb:cn` on a dry day, or the plant-ET rule's S_max) is the new row's calibrated
   value; a `cn2:` target on a changing HRU refused.
9. **`tconc` kept.** H2 built against a project whose H2 is built from the first day, both after Oct 1, 2014: the
   difference in surface lag and sediment is reported. Decision 6 rests on it.
10. **Restarts.** Saved five days before a change, on its day and after it: every ledger and output byte for byte the
    unbroken run. A warm start with new parameters after a change: refused; before every change: runs.
11. **Scenarios.** A scenario adding H2's rows, from a warm-up saved before them, against the same scenario from the
    first day: byte for byte from the saved day (D).
12. **Mass.** Biomass and residue dropped equal the reads before less after; H1 in winter near zero, H2 in April above.
13. **Cost.** A1: a run with 1, 10 and 100 tables, the time per table per HRU-day, scaled to 39,100 HRUs and 12,800
    days. D: 1,000 changes against none.
14. **Site phases.** H2 graded on its date, then handed to a SWMM site (the Dec 5 handover) with the site's `from`
    from the schedule: area and water pairs closing on both days. A whole-HRU handover (basin fraction 0) is tested
    first: `ru_control.f90` divides by an HRU's area where its element takes a share, so if SWAT+ can't run a
    zero-area HRU, a whole-HRU handover is refused.
15. **Schedules (Ames_sub1).** A change on Jan 1 into a scheduled land use runs its operations that year; a mid-year
    change warns and resumes at the next date; item 30's case refused at start-up.
16. **Every refusal** in the list above, each by name.

## Not in this design

- Soil changes (grading's compaction or cut and fill: the soil is the HRU's).
- Changes to hydrology parameters on a date (no SWAT+ action does it).
- Land change on NextGen catchments.
- Wetlands made or drained.
- Fractional area shifts (option B).

## For Andrew to decide (as it stood on Dec 14; decided Dec 22, below)

1. **The mechanism.** D (recommended): swatplus-bmi sets an HRU's land use by running SWAT+'s own action, one call per
   change, faithful by the byte-identity test, and the README's "not land use" line changes. Or A2: stock tables on
   per-trajectory copies that Basin Ledger writes into SWAT+'s copy. Or A1 for small schedules only.
2. **CN through `cntable.lum` rows** (recommended), with `cn2:` targets refused on changing HRUs. The Rappahannock's
   three `cn2` groups (forest, open, developed) would move to table rows.
3. **The other HRU-level parameters of a changing HRU:** its first land use's group (default) or its final one's.
4. **The Rappahannock schedule:** new developed land only (recommended), dated at the 2001, 2008, 2015 and 2021 maps
   (or yearly), a 1 ha floor per landscape unit, Jan 1 dates; about 39,100 HRUs.
5. **Where the trajectory helper lives:** Basin Ledger (general, beside `mapping.py`) or the study.
6. **`tconc` after a change:** accept it as [A] and send the question upstream, or an opt-in swatplus-bmi fix if test 9
   shows it matters.
7. **When.** Stage 7 finishes on the current build. This goes in before the final calibration, with the new build and
   spin-up, as one structural change.

## Decisions (Andrew, Dec 22, 2026)

1. **The mechanism: D**, as recommended. swatplus-bmi sets an HRU's land use by running SWAT+'s own `lu_change`, one
   call per change; the swatplus-bmi PR first, then Basin Ledger.
2. **The curve number: through cntable, keeping a study's `cn2` grouping** (changed from the recommendation). Andrew:
   losing per-group CN "is not a small trade." Cloned rows in the run's copy: for each calibration group, a clone of
   the land use and its cntable row, and a dated change sends the HRU to the new land use's clone for its group, so
   SWAT+ reads that group's calibrated row. The shipped project stays stock; outputs and the ledger map clones back to
   the real names. Refused only what clones can't express, with the reason.
3. **The other HRU parameters of a changing HRU:** its first land use's group [A], as recommended.
4. **The Rappahannock schedule:** the study's, not Basin Ledger's (study-level).
5. **The trajectory helper lives in Basin Ledger**, as recommended.
6. **`tconc` after a change:** kept as [A]; the upstream question drafted, not sent.
7. **When:** the study's (study-level).

## As built (Dec 22, 2026)

**swatplus-bmi** (PR 38, released in 0.26.0). `land_surface__land-use_index` on the HRU grid: the land use's landuse.lum
row, read and set; `SwatPlusBmi.land_uses()` names the rows. A set runs `actions` on a one-row `lu_change` table at the
pause, at once, so Basin Ledger reads the HRU before and after at the same pause. Setting the row the HRU has runs
nothing. Refused there: a value that isn't a row, manure allocation, item 30. Tested: the identity against
`scen_lu.dtl` on Osu_1hru, every output file byte for byte; one day early differs; the water kept; save, load, a set
after a load, a branch; the bounds-checked build. The upstream question is `docs/upstream-issue-lu-change.md` there
(`tconc`/`brt` and `urb_lu`). The third question (the residue in the soil layers reallocated without a value) wasn't
confirmed on the bounds-checked build and isn't in the draft.

**Basin Ledger** (`[land_change]`, `coupling/landchange.py`; the config reference is in config.py and the README):

```toml
[land_change]
schedule = "land/changes.csv"            # hru,date,land_use; or a list: the base case's file, then a scenario's
groups = "land/groups.csv"               # optional: land_use,group
```

- **The schedule.** Each row is set on its date's morning; SWAT+ computes the whole day on the new land use. Refused
  at start-up, all listed at once: an HRU or land use the project doesn't have; a date on or before the run's first
  day or after its last; two rows for one HRU on one date, in one file or across them; a row whose land use is the
  HRU's already; a `site:` row (below); urban to non-urban; a new land use whose `ov_mann` isn't in ovn_table.lum; a
  change that adds or drops tile drains or septic; item 30; a wetland or paddy HRU; an HRU that `[soil_cover]`,
  `[irrigation]`, a site's footprint or a salt source by land use reads at start-up; a `cn2` row with a YEAR or DAY
  window or a condition other than hsg, texture and landuse on a changing HRU; a warm start with this run's
  parameters (`restart_parameters = "own"`) after a change; a restart whose curve number clones differ from the saved
  run's. Warned: a change into a land use with a schedule on a date other than Jan 1.
- **The curve number clones (decision 2).** The "group" a clone carries is worked out from calibration.cal itself:
  for a changing HRU and the land use it changes to, the `cn2` rows that would apply had the HRU started on that land
  use (its number against the row's objects, its soil's hydrologic group and texture, the land use's name against a
  `landuse` condition), the project's own rows and the run's `cn2` parameters in file order. One clone per land use
  and set of rows: `<land use>_c<n>` in landuse.lum, the same row with its `cn2` column pointing at `<cntable row>_c<n>`,
  whose A-D curve numbers are the table's with those rows applied in 4-byte reals as `chg_par` makes them, clamped to
  cal_parms.cal's cn2 range, and written so a 4-byte read gives them back exactly. Where no row applies, the change
  goes to the real land use. Two choices here, each meant to keep a run with no change identical to the run without
  `[land_change]`: an HRU starts on its own land use and takes SWAT+'s own `calibration.cal` rows at start-up (the
  same CN2 by construction), and only its changes go to clones; and nothing else in calibration.cal is rewritten, so
  the other parameters stay as start-up made them (decision 3). With this, a `cn2` target that splits HRUs sharing a
  land use gives each its own clone, so nothing of that kind is refused. Clone names are held to 25 characters, what
  SWAT+'s `lu_change` keeps. `land_change.json` in the run's folder lists the rows and the clones.
- **The ledger**, every day: `land:area` paired with `land:area:<land use>` (the land uses any HRU has in the run,
  clones counted as their real land use) and with `land:area:group:<group>`; `land:changed:m2` (SWAT+'s land uses
  read, against yesterday's) paired with `land:scheduled:m2`; on a change day, `land_change:<hru>:water_before` and
  `:water_after` (soil water by layer and snow, m3, read before and after the set) paired exactly, and
  the mass SWAT+'s `plant_init` drops and makes booked in kg, each read before and after the set and summed over
  the plants as SWAT+ holds them (swatplus-bmi's eight mass reads, PR 38): the old plants' whole mass, N and P, all
  of which go (`land_change:<hru>:plants_kg`, `:plants_n_kg`, `:plants_p_kg`), the new plants' plant.ini start
  (`:plants_started_kg` and its N and P), the surface residue before less after (`:residue_kg` and its N and P;
  reset to the new community's `rsdin`, so negative where that is more than was there: forest to grass on Osu,
  -9,856 kg), and the fresh residue in the soil layers before less after (`:soil_residue_kg` and its N and P; set to
  0). SWAT+'s community sums (`ab_gr_com`) are made only in `pl_community`, later in the HRU's day, so they aren't
  used. A land use with no plant community (`urbn_lum`) rebuilds nothing: the plants and the soil layers' residue go
  from SWAT+'s reading, and the surface residue stays. A land use that moved with no row, or a set SWAT+ didn't
  take, stops the run on the day. The lag stores aren't read at the set: swatplus-bmi offers them only as the day
  before's printed values, which a set can't change.
- **Restarts.** A plain restart carries the changed HRUs in SWAT+'s state; Basin Ledger checks SWAT+'s land uses at
  the first pause against the schedule up to the day before and saves the clone list (`basin.json`'s
  `land_change`). A scenario's rows after a shared warm-up's saved day are set after the load.
- **The trajectory helper** (`trajectories.py`, pure numpy): `trajectories` (dated class maps, a rule for which
  changes count, zones and a floor in cells) gives the trajectory map and each code's dated classes; `lookup` names a
  QSWAT+ land use per code (`<first land use>_t<code>`); `schedule` and `write_schedule` give the `[land_change]` CSV
  from each HRU's code.
- **Tests.** `tests/test_land_change.py` (no model: the schedule, the clones against `chg_par`, every refusal, and
  the day on a stand-in for swatplus-bmi, closing and breaking each pair); `tests/test_trajectories.py`;
  `tests/test_land_change_run.py` on `examples/synthetic/land_change.toml` (Osu_1hru upland, forest to grass on Feb 1
  and urban on Mar 15, 2010): every pair closing over 90 days, the area moving exactly on the dates, the water equal
  before and after, a schedule with no rows byte for byte the run without `[land_change]`, the HRU's S_max after the
  change equal to a project starting on grass with the same calibration.cal and not the table's own, a restart after
  a change equal to the unbroken run, and a warm start with own parameters refused. These skip until a swatplus-bmi
  with the land use input is installed.

**Built after the first round (Dec 22, 2026):**

- **Site rows.** `site:<name>` rows in a schedule: the site's footprint HRUs handed to it on its `from` (the Dec 5
  handover), every footprint HRU with its row, on that date only; land use rows on a dated site's HRUs on or after its
  `from` are refused.
- **Placed users' phases.** A placed user's phase may carry a `land_use` for its stated `hrus`; placement writes those
  rows into the scenario's `land_change` (refused with `impervious`, with a `site:` land use, or without SWAT+).
- **The mass dropped, with N and P.** Read per plant through swatplus-bmi (PR 38's eight mass reads) and booked as
  above.
- **Item 31, found by the Ames tests.** An HRU that started on a schedule without auto operations has no decision
  table counters (stock SWAT+ sizes them once, from the first schedule), and `lu_change` doesn't remake them: a change
  into a schedule with autos read past them the next day (a segfault). Refused at start-up here and by swatplus-bmi's
  set.
- **Manure allocation stays refused.** `mallo_control` runs after the scenario tables and before the pause, so on a
  change day it would judge manure demand on the old land use; it indexes the HRU's counters by the database id, and
  reads `mallo%src(0)`. No reference project has `manure_allo.mnu` to test against.

**Measured (the test plan's numbers, Dec 22, 2026):**

- **1, the split alone** (Osu_1hru, 10 ha against 3, 2 and 5 ha, 2010): percolation, ET, lateral flow and soil
  water identical every day; the surface lag differs through the time of concentration (1,062 mm a year through the
  lag in the one HRU, 638-847 mm in the three), sediment by 3-5% (0.352 t/ha against 0.361-0.369). What a trajectory
  build's extra HRUs cost before any change.
- **7, signs** (Osu_1hru, forest to grass Feb 1 to urban Mar 15, against the forest kept, to Dec 31): surface runoff
  668 to 785 mm, percolation 399 to 265 mm, sediment 0.352 to 0.300 t/ha, as predicted. ET was predicted down and
  rises, 323 to 346 mm: SWAT+'s soil evaporation follows the cover and the soil's water, and an urban land use's
  impervious share enters only its curve number, so the bare urban HRU evaporates at PET (346 of 347 mm). On
  Ames_sub1, crops to urban on Jan 1 1976: runoff 5 to 314 mm, ET 943 to 315 mm, sediment 0.012 to 0.624 t/ha, and the
  other eleven HRUs identical to the run without the change.
- **9, `tconc` kept** (Ames_sub1 hru0004 built on Jan 1 1976, against urban from 1975): 1976 surface runoff 314
  against 466 mm (-33%), sediment 0.62 against 3.32 t/ha (-81%); the HRU built from the start holds nothing in its
  surface lag (its short time of concentration releases it the same day) and the built one 1.6 mm. Part of this is
  1975's soil water under crops, part is `tconc`: decision 6's [A] is large for runoff peaks and sediment on a changed
  HRU, which is the case for sending the upstream question and for a study to say so.
- **13, cost** (Ames_sub1, 1,092 changes in 1975 against none): 3.0 s against 3.1 s, no measurable time a change.
- **15, schedules** (Ames_sub1): a change starts a schedule at its first year (mgt_08's four-year corn rotation
  plants on Apr 28, its first year's date, on the changed HRU and May 3 on the HRU in its second year); a change on
  Jun 1 warns and grows no corn that year; item 30 and item 35 refused.

**Still open:**

- The A1 parts of item 13 (scaled to 39,100 HRUs); only D is built.
- The `tconc` question upstream, drafted and not sent (decision 6).

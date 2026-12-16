# AERMOD in the run, through aermod-bmi (proposed Dec 11, 2026)

Status: **the minimal path built (Dec 11), on the recommended answer to each of the six decisions below, and
released in 0.38.0 (#94); see "As built (Dec 11)" at the end.** This is waterledger design 0029's tier 3 (dispersion stepped
in the run) as a Basin Ledger slot, on aermod-bmi 0.2 (AERMOD 26135 one hour at a time; AERMET from a study's own
weather). It sets out what the slot would do, what it needs that Basin Ledger doesn't have yet, and the decisions to
take before a minimal path is built.

## What it is for

On-site combustion (engines, turbines, backup diesels) is never a water win with nothing against it (0029, "no free
lunch"). Basin Ledger already books what every plant emits each day, by species (`grid:<species>:<carrier>`, the
plant users' own where they report it). The slot adds where it goes:

1. **Concentrations at receptors, as a control signal.** Hourly concentration at the fence line and in town, which a
   rule can read to change how the plant runs (engines or the grid, 0029 decision 8).
2. **Deposition into the basin.** The day's nitrogen landing on the basin, by subbasin or HRU, for the `air:` link
   into the land model (0029 tier 2).
3. **The air balance.** Per pollutant, every day: emitted = deposited in the basin + leaving the basin.

Concentrations stay inside runs and private reports, never on public pages (0029 decision 4).

## What exists, and what doesn't

| Need | Today |
|---|---|
| AERMOD stepped hourly, emissions in, concentration and deposition out | aermod-bmi 0.1.0 on PyPI; 0.2.0 tagged Dec 11, not yet on PyPI when this was written |
| AERMOD's meteorology from the study's weather | aermod-bmi 0.2.0's `aermod_bmi.aermet` (ONSITE path), five choices open for Andrew (its docs/aermet.md: upper air, night cloud cover, calm threshold, ADJ_U*, surface characteristics) |
| Background ozone and NOx for NO2 | aermod-bmi 0.2.0: settable by sector each hour |
| Each plant's emissions | the grid slot books them per day (`integrals`); **not kept by the hour** |
| The weather AERMET needs | Basin Ledger's hourly `[forcing]` has precipitation, temperature and humidity; **no wind, pressure, cloud cover or shortwave** |
| Deposition into SWAT+ | **swatplus-bmi has no setter** for atmospheric deposition (SWAT+ reads `atmo.cli`); HEC-HMS has none either |
| A rule acting on a plant | rules set a user's `limit` or `dry_mode` for the coming day; the grid takes each plant's hourly availability |

## Proposed design

```toml
[aermod]                                   # optional: AERMOD through aermod-bmi (basinledger[aermod])
input = "air/nox.inp"                      # the study's AERMOD input: sources, receptors, groups, its SFC and PFL
species = "nox"                            # the pollutant it carries, one of the plant users' species
sources = {ENG1 = "plant", ENG2 = "plant"} # every AERMOD source, to the plant user (or grid generator) it emits for
basin = "air/receptors.csv"                # each receptor's area in the basin and its subbasin (deposition)
fence = "FENCE"                            # a receptor group read as the control signal (optional)
```

**1. Its place in the day: after the grid, 24 hours at once.** The grid slot already works in hours inside the day:
the window dispatches 24 hours, then the plants step their day on that dispatch. AERMOD steps its 24 hours right after
the plants, from their hourly emissions, before the land model's day. Nothing feeds back inside the day: a rule
reading today's concentrations acts on tomorrow's window, as every Basin Ledger rule acts at the pause between days.
*Flagged, not built:* hourly feedback (an operator reading a monitor and acting the next hour) needs the grid slot in
hourly windows.

**2. The study builds the AERMOD input; Basin Ledger adds nothing to it.** Sources, stack parameters, receptors
(fence line, town, a grid over the basin), source groups, the pollutant, deposition options and the SFC and PFL files
are the study's, as its HEC and SWAT+ models are. Basin Ledger maps every source to the user that emits for it, and
refuses a source left unmapped or a user's emissions left with no source (nothing emitted silently). Several stacks
per plant split its emissions by the shares given [A] (`sources = {ENG1 = {user = "plant", share = 0.5}, ...}`).

**3. One AERMOD per pollutant.** AERMOD carries one pollutant a run (`POLLUTID`), so `[aermod]` is an array: NOx for
concentration and NO2, PM for drift and engines, and HNO3 for nitrate deposition at a conversion fraction [A] of the
NOx (0029 decision 9). Each is its own AermodBmi, stepped the same 24 hours.

**4. Hourly emissions from the plants.** The grid slot keeps each plant user's emission outputs by the hour as well as
the day's total (a change to its tracking, held by a test: the 24 hours sum to the day's booked tonnes). AERMOD's
source rate each hour is the plant's rate (kg s-1, converted to g s-1) times the source's share. A grid generator in
range can be a source too, at its hourly dispatch's fuel times its `[grid] emission_rates` [A] (0029: the grid's
share as plants, not as an average). *Proposed:* plant users first; grid generators within 50 km when a study asks.

**5. Stack exit temperature and velocity: the input file's, held** [A]. aermod-bmi takes them each hour, so plume
rise could follow load, but no plant user reports them yet. *Flagged:* a request to waterledger-models' plant
components for flue gas temperature and flow by load.

**6. The weather: the study runs AERMET from its own forcing; Basin Ledger checks it.** The forcing Basin Ledger reads
lacks wind, pressure and cloud cover, so for the first build the study makes the SFC and PFL with
`aermod_bmi.aermet.write_inputs` from its forcing record (its five AERMET choices declared in its methods), and Basin
Ledger checks that the SFC covers the run's hours and that its temperature and precipitation match the run's
`[forcing]` place hour by hour (one forcing per study, held, not assumed). *Alternative:* `[forcing]` gains wind,
direction, pressure, cloud cover and shortwave columns and Basin Ledger runs AERMET itself before the run. Proposed
for later: it puts AERMET's choices into Basin Ledger's config, and they are the study's.

**7. Time.** AERMOD's hours are local standard time; Basin Ledger's run clock is `[run] utc_offset` from UTC. The SFC's
first hour must be the run's first hour on the run's clock (refused otherwise, as the HEC slots refuse an offset).
AERMOD's hour h is the hour ending at h; the grid's hour h starts at h. The mapping is one hour's shift, stated and
tested.

**8. The air balance, every day, per pollutant.**
- `air:<species>:emitted`: what the slot gave AERMOD, the sum of every source's g s-1 times 3600 over the day. Paired
  with what the plant users booked for that species (the link's own check: nothing lost between the grid and AERMOD).
- `air:<species>:deposited`: the receptors' deposition (g m-2 over each hour) times each receptor's area in the basin
  (`basin`: a table the study makes from its receptor grid and its basin outline), summed over the day; also by
  subbasin.
- `air:<species>:leaving`: emitted less deposited. It closes by construction (AERMOD keeps no mass ledger, 0029), so
  what's checked is that deposited never exceeds emitted, any day, and the study's own convergence check on the
  receptor spacing (0029 decision 9).
- Concentrations go to the run's series: each fence and town receptor group's hourly maximum, by day
  (`conc:aermod:<species>:<group>`), and the hourly values to their own file for the study.

**9. Deposition into the land model: booked, not yet delivered.** The day's deposition by subbasin is in the ledger
and the series, but it doesn't reach SWAT+ until swatplus-bmi can take atmospheric deposition as an input (a request
there). With HEC-HMS as the land model there is no water quality to receive it. So the first build gives the
numbers and the bound (0029 tier 2, step 1: the campus's deposition against the basin's present TDep total), not
the feedback.

**10. Rules on concentrations.** A built-in rule reads the fence group's maximum from the day before and sets a plant
user's availability for the coming day (0029 decision 8: on-site engines down to a share when NO2 at the fence passed
a share of the 1-hour standard [A]; the cost is the grid draw and its power plant water, which the grid books). The
rule's threshold and share are the study's [A]. *Proposed:* build the reading and one rule kind; the first rule's
numbers are Andrew's (0029 decision 8).

**11. NO2.** With OLM, PVMRM or GRSM in the input, background ozone comes from the input's own hourly file for the first
build (the study's nearest AQS monitor [A]). aermod-bmi 0.2 can set it each hour; a `[forcing]` ozone column is later.

**12. Runtime and scenarios.** AERMOD's cost is sources times receptors (0029: about 12 µs per source-receptor-hour
for concentration, up to about 200 µs with gas deposition). A few representative stacks and a basin grid coarse away
from the sources keep it to minutes a year for concentration, hours a year with deposition. AERMOD's state can't be
saved, only forked in the same process (Linux and macOS), so the first build runs AERMOD from the run's start in
every case and refuses restarts, as the HEC slots do; AERMOD never runs inside calibration, where its deposition is
a fixed input.

**13. Beside everything else.** Air is not a water body, so `[aermod]` runs beside any surface model (SWAT+, NextGen,
HEC-HMS) and MODFLOW 6. It needs a `[grid]` with plant users that report the species (refused otherwise). Extra
`aermod = ["aermod-bmi>=0.2"]`.

## Decisions for Andrew

1. **Daily, after the grid (1).** AERMOD steps its 24 hours after the plants, and rules act the next day. Or the grid
   slot moves to hourly windows first, so a rule can act the next hour (a larger change to the grid slot).
2. **Weather (6).** The study runs AERMET from its forcing and Basin Ledger checks the SFC against the forcing. Or
   Basin Ledger runs AERMET itself from new `[forcing]` columns. And AERMET's five choices (aermod-bmi docs/aermet.md:
   IGRA soundings, night cloud from longwave for AORC, calm threshold 0, ADJ_U* on, AERSURFACE on NLCD 2021) taken
   as recommended there, for every study.
3. **Sources (4).** Plant users only in the first build, grid generators within 50 km when a study asks.
4. **Deposition (9).** Booked and bounded in the first build; into SWAT+ after a swatplus-bmi setter (a request).
5. **The first rule (10).** Build the fence reading and an availability rule; its NO2 share and the engines' share
   are 0029 decision 8, still open.
6. **Stacks at full load (5) and ozone from the input's file (11)** for the first build, each [A] and stated.

## A minimal path, once these are decided

- `[aermod]` (one pollutant), sources mapped to plant users, hourly emissions from the grid slot, 24 updates a day
  after the plants; the balance in (8) with its pair and checks; the SFC checked against the forcing; the fence
  series. No rule, no deposition into the land.
- Example and test on one of EPA's cases that aermod-bmi already runs (its SFC and PFL; for instance aertest), with
  the synthetic grid's plant user that reports NOx (`SyntheticPlantWithAir`) on the case's dates. Tests: the 24
  hours' emissions given AERMOD equal the plant's booked tonnes; AERMOD stepped by the slot writes the same
  concentrations as AERMOD run alone on an hourly emissions file of the same rates; deposited never exceeds emitted.
- Needs aermod-bmi 0.2.0 on PyPI (tagged Dec 11).

## Requests this would make

- **swatplus-bmi:** atmospheric deposition (NO3 and NH4, wet and dry) as a settable input by subbasin, for the `air:`
  link into SWAT+.
- **waterledger-models:** flue gas exit temperature and flow from the plant components by load, for plume rise.
- **aermod-bmi:** nothing for the first build.

## As built (Dec 11)

Andrew asked for the work on Dec 11, for 0.38.0. Built on the recommended answers: daily after the grid (1), the
study's AERMET checked against the forcing (2), plant users as sources (3), deposition booked and bounded, not into
SWAT+ (4), the fence reading and an availability rule (5), stacks and ozone from the input (6).

- **`[aermod]`** (coupling/aermod.py), one table, one pollutant a run (the array in 3 is later):

  ```toml
  [aermod]
  input = "air/nox.inp"
  species = "nox"
  sources = {STK1 = {user = "plant", share = 0.6}, STK2 = {user = "plant", share = 0.4}}
  receptors = "air/receptors.csv"    # x, y, area_m2 in the basin, subbasin, fence (0 or 1)
  forcing = "forcing:campus"         # the place AERMOD's weather was made from
  group = "ALL"                      # optional, the source group read
  ```

  The proposal's `basin` table and `fence` group became one receptor table with a fence column, each row matched to
  AERMOD's receptor at its x and y (to 1 cm). `forcing` names the place the check reads. Refused: an AERMOD source
  not mapped, a plant user reporting the species with no source, a user's shares not summing to 1, a source mapped
  to a user that isn't a plant or doesn't report the species, emission units other than g s-1 (EMISUNIT),
  deposition units other than g m-2 (DEPOUNIT), no fence receptor, a run without `[grid]`, restarts and saves.
- **Hourly emissions (4)**: the grid slot tracks each plant user's `emission:<species>` by the hour beside the day's
  integral (grid.py, `hourly_emission`, scaled by its water share as the day's total is). AERMOD steps its 24 hours
  after `GridSlot.close_day`, before the ledger closes the day.
- **The weather (6, 7)**: the surface file's first record must be the run's first day, hour 1, and its temperature
  and precipitation must be the forcing place's hour by hour to the file's precision (0.06 K, 0.006 mm): AERMOD's hour
  ending k is the forcing's row for the hour starting k - 1, on the run's clock (AERMET's local standard time).
- **The balance (8)**: `air:<sp>:emitted` paired with `air:<sp>:booked` (the grid's tonnes for the mapped plants,
  rtol 1e-9); `air:<sp>:deposited` and `:deposited:<subbasin>` (each receptor's dry plus wet, or total, deposition
  times its area); `air:<sp>:leaving`; `air:<sp>:over` (deposited beyond emitted) held to zero. Series
  `conc:aermod:<sp>:fence` (the day's highest hourly concentration at the fence) and `deposited:aermod:<sp>` (kg);
  every hour's emitted and deposited kg and fence maximum in `aermod_hourly.csv`.
- **The rule (10)**: `kind = "air_quality"` (plant, species, above, cap = 0): the day after any hour at the fence was
  above `above`, the plant's availability is held at or below `cap`; the grid dispatches around it. A new control,
  `cap` on `plant:<name>` (the smallest wins), and `State.fence(species)` for a study's own rule. Its numbers in a
  study are Andrew's (0029 decision 8).
- **Example** `examples/synthetic/grid_air.toml`, with `air/make.py`: the grid example's dates (2010), so not one of
  EPA's cases (their weather is 1988, and the grid network starts 2010-01-01). AERMET makes the surface and profile
  files from the synthetic campus's own forcing (`weather/campus.csv`), with made-up wind, humidity, pressure, cloud
  and mixing heights; two stacks, a fence ring at 300 m, a 20 x 20 basin grid of 500 m cells in two subbasins; gas
  dry and wet deposition with EPA's testgas.inp (benzene) parameters, which exercise the coupling and aren't NOx's.
- **Tests** (tests/test_aermod.py, 21): emitted equals booked each day; the hours add to the day; each stack gets its
  share each hour; AERMOD stepped by the slot gives every receptor's hourly concentration as AERMOD run alone on an
  hourly emissions file (SO HOUREMIS) of the same rates, to the POSTFILE's precision; deposition by subbasin, and
  never more than emitted; the fence series; the rule acting the day after the fence was over and letting go once the
  cap brought it down; the weather and mapping refusals.
- **Not yet**: deposition into SWAT+ (a swatplus-bmi request), several pollutants, stack exit by load, ozone from the
  run, hourly feedback, restarts. (Grid generators as sources: built Dec 15, below.)
- **The `aermod` extra** (`aermod-bmi>=0.2`) and the dev pin, with aermod-bmi 0.2.0 from PyPI in uv.lock.

## Grid generators as sources (Dec 15)

Decision 3's deferred part ("grid generators within 50 km when a study asks"), asked by the Saline-Raisin study on
Dec 15: its base question is on-site against off-site power, and AERMOD is in it for that. A campus on grid power (S1)
puts its air at the grid's plants, DTE's Monroe plant at the Raisin's mouth about 47 km from the campus among them; a
campus with its own gas plant (S4) puts it into the campus basin's air. So a source can now be a grid generator:

```toml
[aermod.sources]
M1 = {generator = "CMonroe (MI)_1733_1"}              # share defaults to 1
M2 = {generator = "CMonroe (MI)_1733_2", share = 1.0}
ONS = {user = "onsite", share = 1.0}                  # a plant user, as before
```

- **The generator's hourly emission** is its fuel each hour (its dispatch over the network's efficiency, MWh) times
  its rate in `[grid] emission_rates` (t per MWh of fuel; the study's table, from eGRID or AP-42 [A]). That is the
  arithmetic the grid books its tonnes with (`grid_generators.csv`, `grid:<species>:<carrier>`), so the 24 hours add
  to the day: `air:<sp>:emitted` is paired with `air:<sp>:booked`, the plant users' and the generators' tonnes
  together, to 1e-9. `GridSlot.generator_emission` gives the hours. `ThermalPlantBmi` reports no emissions, so an
  existing plant's air goes through its grid generator, not a plant user.
- **Which generators** a study carries is its choice: those in its AERMOD domain (within 50 km, say). The others stay
  booked by the grid and aren't dispersed. The slot doesn't check the distance: the study places each stack in its
  AERMOD input.
- **Refused:** a generator that isn't the network's (or a plant link), one a plant user is mapped to (map the user,
  whose emissions are its own), one with no rate for the species, a generator's shares not summing to 1, and in the
  config a share outside (0, 1], other keys, or a bare `"generator:..."` string.
- **Tests** (`tests/test_aermod_generators.py`, 13): on the synthetic grid with Frankfurt Gas left to the grid, AERMOD
  emits what the grid booked for it each day and each hour is its fuel that hour at its rate; deposition never more
  than emitted; a plant user and a grid generator together; each refusal. `tests/test_aermod_monroe.py` runs Monroe's
  four coal units (EIA plant 1733, units 1 to 4) on the study's MISO network, where `BASINLEDGER_MISO_NETWORK` names
  its pypsa-bmi config (it skips otherwise): on Jun 24 and 25, 2025, with a campus at the Saline bus, they dispatched
  27.4 and 29.3 GWh, and AERMOD's NOx equalled the grid's booked tonnes each day (11.9 and 12.8 t at a test rate of
  0.15 kg per MWh of fuel [A]; stacks and weather made up).

**On-site gas beside the HEC slots.** `examples/hec/hms_ras_gas.toml` runs `[aermod]` with `[hechms]`, `[hecras]` and
`[grid]` in one config: HEC-HMS's Tifton into HEC-RAS's Butte Creek; the synthetic network on the same three days from
Sep 3, 1998 with a 100 MW gas unit at London under `[grid] onsite` (`examples/hec/air/make.py`); waterledger-models'
`GasPlantBmi` as its plant user, its blowdown returned to Butte Creek; and AERMOD on its two stacks, on AERMET weather
made from the run's own rain. `tests/test_hec.py::test_on_site_gas_is_aermods_source_beside_hms_and_ras` holds every
pair closed: AERMOD's NOx equals the plant's booked tonnes each day (58 to 66 kg), and HEC-HMS's diversion delivers the
campus's withdrawal.

## Unit sources: a stack a unit (Dec 15)

Asked by the Saline-Raisin study (Round 4), whose only air source in the basin is the campus's emergency diesels,
each engine with its own stack. A scheduled plant (docs/power-and-grid.md, Scheduled plants) reports its units' hours,
so an AERMOD source can be one unit:

```toml
[aermod.sources]             # a subtable: TOML's inline tables can't span lines
G01 = {user = "diesels", unit = "G01"}
G02 = {user = "diesels", unit = "G02"}
FP1 = {user = "diesels", unit = "FP1"}
```

- Each hour a unit's emission is its share of its group's MW (the units on one input) times the group's emission:
  the plant's total less its parts for the units on the dispatch input, the part's own (the fire pump's
  `fire_pump_<species>__emission_rate`) for the others. A unit that isn't running emits nothing.
- `air:<sp>:emitted` is paired with the scheduled plant's own tonnes (`grid:scheduled:<s>:<sp>`, through
  `GridSlot.booked`), as with a plant's.
- Refused: a unit mapping on a user that isn't a scheduled plant, a unit not in its schedule, a user mapped both by
  unit and by share, a unit mapped twice or left out, and a day where the plant emits with no unit running or was asked
  beyond its rating (`grid:scheduled:<s>:not_made` above zero), since its units' shares aren't known then.
- Share mapping is as before, and a scheduled plant can be mapped by shares too (one stack for all, say).

**Beside the HEC slots.** `examples/hec/hms_ras_air.toml` runs `[aermod]` with `[hechms]`, `[hecras]` and `[grid]` in
one config: HEC-HMS's Tifton into HEC-RAS's Butte Creek, the synthetic network on the same three days from Sep 3,
1998, and the diesels as a scheduled plant at the campus's bus, on AERMET weather made from the run's own Tifton rain
(`examples/hec/air/make.py`). `tests/test_hec.py::test_aermod_runs_beside_hms_and_ras` holds every pair closed:
AERMOD's emitted equals the diesels' booked tonnes each day, and HEC-HMS's diversion delivers the user's withdrawal.

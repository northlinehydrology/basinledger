# HEC-HMS and HEC-RAS slots (proposed Dec 10, 2026, asked by a study)

Status: proposed; a minimal working path is built (below) so the decisions can be judged on something that runs.
Andrew decides the numbered decisions before anything is built beyond it. Water temperature through HEC-RAS 1D was
designed and built on Dec 11, 2026 (its own section).

## Why

A study of a large water user and the power plants that serve it asked to run on the models consultants and
reviewers use: HEC-HMS for the land (continuous, soil moisture accounting, snow), HEC-RAS for the rivers (1D, and 2D
where floods matter), beside SWMM, MODFLOW 6, PyPSA and Water Ledger's users. Basin Ledger had no slot for either. The wrappers exist: hechms-bmi 0.1.0 and hecras-bmi 0.1.1, each stepping
HEC's unchanged program one window at a time through its own saved states.

## What a run looks like

```toml
[run]
start = 1998-09-03
days = 3

[forcing]
tifton = "weather/tifton.csv"           # the run's one forcing

[hechms]                                 # HEC-HMS through hechms-bmi (basinledger[hechms])
project = "hms/tifton_user/tifton.hms"   # the study's project; its control starts on the run's first midnight
run = "1970 simulation"
hms = "/Applications/HEC-HMS-4.14.app"   # or $HECHMS_HOME
rain = {"Gage 38" = "forcing:tifton"}    # every precipitation gage from a [forcing] place, written hourly
outlets = {"Station I" = "ras:butte"}    # every element with nothing downstream, to a route
recharge = "offsite:deep"                # HMS's aquifer recharge (to MODFLOW 6 once that link is built)

[hecras]                                 # HEC-RAS through hecras-bmi (basinledger[hecras])
plan = "ras/groundwater/GroundwaterInterac.p01.tmp.hdf"   # the preprocessed plan
engine = "/path/to/hec-ras/7.0.1"        # or $HECRAS_ENGINE
boundaries = {butte = "River: Butte Cr.  Reach: Butte Cr.  RS: 0.4"}   # short names for routes, ras:<name>
outlets = {"Fall River/Lower Reach/9.3" = "outfall:fall"}             # where RAS's water leaves, to a route

[[users]]
name = "plant"
withdrawal = "hms:Dv"                    # a specified-flow diversion in the HMS project
return = "ras:butte"                     # or "hms:In", a source in the HMS project
```

Routes added: `hms:<element>` (a source the run's water goes into, or a specified-flow diversion a user draws from)
and `ras:<boundary>` (a flow boundary: upstream, internal or lateral inflow, or a 2D boundary-line inflow). A SWMM
site's outfall, a utility's plant and a user's return all take them, as they take any discharge route.

## The day

The order stays fixed (components-and-links.md, section 3); HMS and RAS stand where the surface model does:

1. rules; 2. users; 3. utilities; 4. sites (SWMM, to midnight);
5. **HEC-HMS's day:** the day's requests on `hms:` routes set as each source's or diversion's gage flow, constant
   over the day; one HEC-HMS window; each outlet's day volume requested on its route;
6. **HEC-RAS's day:** the day's requests on `ras:` routes, HMS's outlets among them, set as each boundary's flow,
   constant over the day; one HEC-RAS window; each outlet cross section's day volume requested on its route;
7. MODFLOW 6; 8. outputs; 9. the ledger's checks.

HMS and RAS each run their own steps inside the window (HMS at its control's interval, RAS at its computation
interval). The driver stays daily.

## Decisions for Andrew

**1. HMS and RAS take the surface slot together; a run with `[swatplus]` or `[nextgen]` refuses them.** One owner of
the land and the channels. Either may run alone (HMS alone; RAS alone on its own boundaries), or together. *Not
built, and later if a study asks:* SWAT+'s land with RAS's channels (SWAT+'s channels cut where RAS starts).

**2. One owner per water body: HMS's basin ends where RAS's domain starts.** The study builds its HMS model so the
reaches RAS models aren't in it: each subbasin or junction that drains into RAS's domain is an outlet (nothing
downstream), and the config sends it to a RAS boundary (`ras:<name>`), upstream or lateral. Basin Ledger checks, from
the run's copy of the basin file:
- every element with nothing downstream is named in `outlets` (nothing leaves HMS silently);
- an outlet's route names a RAS boundary that exists, or a ledger route.

So no water is routed twice: what HMS routes ends at RAS's door, and RAS routes the rest. *Alternative:* Basin Ledger
cuts the HMS reaches inside RAS's domain in the run's copy (as the SWMM footprint lowers SWAT+'s routing shares).
Proposed against: it changes a model's structure, and HMS's reaches would then sit in the project doing nothing.

**3. HMS hands RAS each day's volume as a constant rate over the day.** The volume is kept exactly (less RAS's
rounding, booked; below), and the hydrograph's shape inside the day is lost: a storm's peak at RAS's door is
flattened to the day's mean. That matters for the floods RAS 2D is for. *Flagged, not built:* the same link handing
RAS HMS's own hourly hydrograph for the same day. It is one-way inside the day (RAS gives nothing back to HMS), so it
needs no sub-daily feedback, only hecras-bmi taking a series over a window rather than one value (a request). *Built in
0.43.0* as an opt in per outlet (below, "HEC-HMS's hydrograph into HEC-RAS").

**4. HMS's rain is the run's one forcing, written hourly into each gage.** For each gage in `rain`, Basin Ledger
writes the place's hourly precipitation into a DSS file in the run's copy of the project and points the gage there,
before HEC-HMS starts (hechms-bmi's own `Engine.write` and `project.edit_file`). It is SWMM's way
(`swmm.write_rain`): HEC-HMS cuts its steps where the rain changes, so a storm keeps its peak. (Setting the gage
through the BMI each day would spread the day's rain evenly.) Every precipitation gage the met model reads must be
in `rain`, or the run is refused: the run has one forcing. Checked every day: each subbasin's `PRECIP-INC` equals
its gage's day total, to the byte (`hms:rain:<subbasin>:set` against `hms:rain:<subbasin>:taken`).

**5. Users.**
- *Returns into HMS:* `hms:<source>`, a source element with gage flow, its gage read by it alone. Paired:
  requested = delivered (the source's own outflow volume over the day).
- *Withdrawals from HMS:* `hms:<diversion>`, a specified-flow diversion with nothing to divert to (the water leaves
  HMS), its gage read by it alone. HEC-HMS caps a diversion at its inflow; what it took is its inflow less its
  outflow over the day (no storage in a diversion), paired requested = delivered + shortfall, and the user's day is
  scaled by the share delivered, its return held overnight, as on a SWAT+ intake.
- *Returns into RAS:* `ras:<boundary>`, a flow boundary. Paired requested = delivered + rounding (below).
- *Withdrawals from RAS: not built.* RAS takes a negative lateral inflow without a cap, and would draw a dry
  section dry. A withdrawal would need a supply limit Basin Ledger holds (from yesterday's flow at the section, as
  the exchange's limit is held on SWAT+'s channels). A power plant's river intake is the common case.
- The study adds the sources and diversions to its HMS project (hechms-bmi adds no elements, and neither does Basin
  Ledger), and the RAS lateral inflows to its plan before preprocessing.

**6. MODFLOW 6 (not built in the minimal path; replaced Dec 18, 2026 by two-way coupling,
`docs/design/mf6-beside-hec.md`).**
- *HMS to MODFLOW 6, one-way:* HMS's aquifer recharge (water leaving the lowest groundwater layer, which leaves HMS)
  onto MODFLOW 6's cells by a subbasin-to-cells map, as SWAT+'s aquifer recharge goes now (`recharge.py`).
- *Counted twice unless decided:* HMS's groundwater layers make baseflow, and MODFLOW 6's discharge to the rivers is
  baseflow too. Proposed: under MODFLOW 6, a subbasin's soil moisture accounting keeps its groundwater layers as
  calibrated, its lowest layer's percolation is the recharge, and MODFLOW 6's stream leakage is reported beside the
  rivers (as under a NextGen replay), not added to them. The alternative, MODFLOW 6's discharge into RAS and HMS's
  baseflow turned off, changes HMS's calibrated structure.
- *RAS with MODFLOW 6, two-way, a later round:* hecras-bmi's groundwater interflow already takes the groundwater stage
  behind each interflow and reports RAS's Darcy flow, so MODFLOW 6's head under a reach can set RAS's groundwater
  stage, and RAS's interflow volume can go to MODFLOW 6 the same day; and RAS's water surface can set MODFLOW 6's RIV
  stage (the better stage the Nov 5 notes wanted). Both feed back, so both are daily.

**7. The models' own balances: what can be checked, and what can't yet.** Every link pairs exactly. Inside the models:
- *HMS:* each junction's outflow equals its elements' inflows, every day (checked: `hms:junctions:residual` held
  to zero). The land column can't be closed from what hechms-bmi reports: Tifton's run writes no soil
  evapotranspiration (`ET-SOIL`), and the groundwater layers' outflows and percolations (`OUTFLOW-GW-1`, `PERC-GW-1`
  and so on) are written but not exposed, and water in transforms and baseflow reservoirs isn't reported. Booked: the
  reported terms, and the remainder as `hms:land:remainder` (not checked). A request to hechms-bmi (docs/requests.md)
  for the missing terms; once there, the column closes each day.
- *RAS:* each boundary takes what Basin Ledger wrote, less HEC-RAS's eight-character rounding, booked and bounded.
  The reaches' storage isn't reported (1D), so RAS's own balance is booked as its in, out and storage-area volumes,
  with the reaches' storage change as the remainder (`ras:reaches:remainder`, not checked). HEC-RAS computes its own
  volume accounting each run; a request to hecras-bmi to expose it per window, so its own closure is booked, as
  SWMM's continuity error is.

**8. Runtime (measured, Dec 10, on this Mac).** HEC-HMS: 105 s to start (its first two steps computed once, to see
what it writes), then 6 to 11 s a day on Tifton, one subbasin, almost all of it HEC-HMS starting each compute. HEC-RAS
1D: 2.5 s a day (Fall River, 20 sections) to 4.7 s (Bald Eagle, 178), under Rosetta in Docker; the linked 1D/2D
example under a minute a day, 2D minutes. So one coupled year is about an hour, and ten years a working day, before
MODFLOW 6. A calibration of hundreds of runs isn't possible through the daily loop at that cost. Options to decide:
(a) calibrate HMS and RAS each in one unbroken run first, against the gages, then couple (against "calibrate jointly");
(b) ask the wrappers for faster windows (HMS: several days per compute where nothing feeds back, and its session kept
warm, which it is; RAS: natively on Linux x86-64 at the university's compute); (c) a daily surrogate for calibration.

**9. Time.** Each model's time 0 must be the run's first midnight on the run's clock (`[run] utc_offset`), and its
end must reach the run's last day: refused otherwise, not offset. A HEC model's control or plan is on whatever clock
the study wrote it in; the study states it.

## As built (Dec 10, minimal path, branch `hec-slots`)

- `coupling/hechms.py` (`HmsSlot`) and `coupling/hecras.py` (`RasSlot`); `[hechms]`, `[hecras]` in the config;
  routes `hms:` and `ras:`; the day's order above; outputs `flow:hms:<element>` and `stage:ras:<section>`.
- Decisions 1 to 5 and 9 as proposed, 7's checks and remainders, MODFLOW 6 refused beside either (6 not built),
  restarts refused (a later round: both wrappers keep their states in files a save can copy; built in 0.44.0).
- Example: `examples/hec/` from HEC's samples, which aren't in the repository (`examples/hec/build.py` stages them):
  Tifton with a source and a diversion added (hechms-bmi's own test layout), and HEC-RAS's groundwater interflow
  example (Fall River and Butte Creek), on Sep 3 to 6, 1998, with Tifton's outlet as Butte Creek's upstream inflow.
- Tests (`tests/test_hec.py`, skipped without HEC-HMS, HEC-RAS's Linux engine and Docker, marked slow).

## As built (Dec 11): snow and air temperature (hechms-bmi 0.2)

- **Air temperature is the run's forcing, as the rain is.** Where the met model reads air temperature from gages
  (which temperature-index snow and Hamon ET need), `[hechms] temperature` gives every one it reads from a `[forcing]`
  place's `temperature` column. Each gets the place's hourly temperature as an instantaneous series at each hour's
  start, with the hour after the run's last (held from the last hour where the forcing ends there). HEC-HMS takes each
  hour as the mean of the stamps at its ends, so its daily mean is the forcing's to 4e-15 degC on the example.
- **ET from what the forcing gives.** None, monthly evaporation or Hamon (from that temperature). ET gages from
  0.47.0 (below). The met inputs the forcing has no column for (pressure, dew point, wind, radiation) are refused:
  not built.
- **The snowpack in the balance.** A subbasin's pack holds its water equivalent and its liquid water; both are in
  `hms:stores_change`. The pack closes on its own every day (`hms:snow:<subbasin>:change` against
  `:in_less_out`, the canopy's throughfall less the liquid water reaching the ground), from the basin file's bands at
  the start: 2e-10 m3 on the example. Outputs `air:hms:<subbasin>` and `snow:hms:<subbasin>` (m).
- Example `hms_snow.toml`: Tifton with snow in two bands, a temperature gage and Hamon ET (hechms-bmi's snow
  sample's spellings), on a made-up winter week that snows, holds and thaws.

## Water temperature through HEC-RAS 1D (designed Dec 11, 2026, before the build)

Status: designed and built Dec 11, 2026 (as built, below); released in 0.40.0 (#100). Decisions marked **Andrew's** are built as proposed so
they can be judged on a run; each says what changes if he decides otherwise. Asked by the Saline-Raisin study, whose HEC-RAS model of
18.9 km of the Saline River (Jul-Sep 2025) asks whether a campus's sanitary outfall and its construction dewatering
show up downstream.

hecras-bmi 0.2 to 0.4 give water temperature in 1D: each window runs HEC's own water quality engine
(`RasWaterQuality.exe`, Windows, here through the Parallels VM) on the window's hydraulics, from the last window's
restart. Its input is Ras.exe's `.bc##` for the plan, which holds the weather, each boundary's water temperature and
the engine's settings. Its state is each water quality cell's temperature at the window's end
(`channel_water__temperature`); `wq_series` gives each window's output at every cell (hourly on the study's model).

### What a run looks like

```toml
[forcing]
saline = "weather/saline.csv"     # time, temperature, humidity, shortwave, cloud, wind, pressure

[hecras]
plan = "{cache}/hec/saline/p01/Saline.p01.tmp.hdf"
boundaries = {dewater = "River: Saline River  Reach: Campus-Maple  RS: 18247 to 18097"}
outlets = {"Saline River/Campus-Maple/97" = "outfall:maple"}

[hecras.temperature]              # water temperature (hecras-bmi 0.3 or later)
met = {Saline = "forcing:saline"} # every met dataset of the .bc, from a [forcing] place
shade = {Saline = 0.4}            # share of shortwave blocked by trees [A]; HEC-RAS 1D has no shade input
step = 60                         # the water quality engine's fixed step, s
runner = "parallels"              # RasWaterQuality.exe: natively on Windows or in a Parallels VM
vm = "Windows 11"

[[users]]
name = "dewatering"
withdrawal = "offsite:groundwater"
return = "ras:dewater"
return_temperature = 11.0         # C [A]
```

### 1. The energy budget's weather is the run's one forcing (Andrew's)

The engine reads six series per met dataset: air temperature, humidity (as vapour pressure, mb), shortwave, cloud
cover, wind speed and air pressure. A place in `[forcing]` gives them, with four new columns beside `temperature`
(degC) and `humidity` (percent):

| Column | Unit | |
|---|---|---|
| `shortwave` | W m-2 | incoming at the surface, the hour's mean |
| `cloud` | fraction, 0 to 1 | |
| `wind` | m s-1 | at the height the model's wind function was fitted for |
| `pressure` | Pa | at the surface |

- **Written hourly into the run's copy of the `.bc##` before the run starts**, as HEC-HMS's rain is written into
  its gages (decision 4): each met series gets the place's value at each hour's start, from the run's first midnight
  through the hour after its last (held from the last hour where the forcing ends at the run's end). Setting them
  through the BMI each day would hold each one constant over the day and flatten the daily cycle of air temperature
  and sun, which is most of what drives a summer reach (hecras-bmi's docs say so too).
- **Humidity** goes in as vapour pressure: e = RH x es(T), with es as Basin Ledger's forcing defines relative humidity
  (Bolton 1980, forcing.py), so the vapour pressure the forcing describes is the one the engine reads. Ras.exe's own
  conversion from a dew point uses Tetens; that matters only to a `.bc` Ras.exe wrote from the `.w##`, and Basin
  Ledger replaces those series.
- **Checked at start-up**: every met series of the run's `.bc##` is read back and compared with the forcing, value by
  value, to the `.bc`'s seven digits; a difference stops the run (as HEC-HMS's rain is held to its gage's day).
- **What's missing is refused, not filled.** A met dataset the `.bc` lists with no place in `met`, or a place
  without one of the six columns, stops the run before it starts. *Proposed*: no defaults, not even for pressure
  (whose effect is small: it enters the evaporation term) or cloud (which gridMET doesn't give; a study derives it
  from shortwave against clear sky, as Saline-Raisin did, and writes the column). *Alternative*: a constant stated in
  the config for pressure, [A].
- **Shade (Andrew's).** HEC-RAS 1D temperature has no shade input. `shade` (per met dataset, default 0) is the share
  of shortwave blocked, applied to the forcing's shortwave as it is written, [A] (the study's 0.4). It is the reach
  model's property, not the weather's, so it sits in `[hecras.temperature]`, not in the forcing.

### 2. Temperatures on the flows Basin Ledger sends (Andrew's: water with none stated)

A `ras:<name>` route's water comes from HEC-HMS's outlets, users' returns, sites' outfalls and utilities' plants.

- **Water with a stated temperature carries its heat**, booked as now on any route: `route:<route>:heat_m3C` (m3 C)
  and `:heat_m3` (the water it is for). A user states `return_temperature` (one value or 12 monthly, C) or its
  component reports one (`CoolingWaterBmi`'s return); a site states `temperature` for its outfalls; a utility states
  its plant's `temperature`. These were allowed only on SWAT+ point sources; `ras:` routes now take them. So a sewer
  plant (a utility's plant, or a user returning at 20 C), construction dewatering (11 C, near the ground's) and a
  cooling return each bring their own heat.
- **Water with none stated** (HEC-HMS's outlets: HMS has no water temperature) **takes the boundary's own temperature
  in the plan's `.bc`**, the study's estimate of the water arriving there (Saline-Raisin's Mohseni fit at the top of
  the reach), its mean over the day [A]. *Alternatives*: refuse unstated water at a temperature boundary; or an
  air-temperature rule in Basin Ledger (Mohseni, or SWAT+'s `5 + 0.75 x` air). Proposed: the `.bc`'s own, since the
  study already writes the boundary's temperature there and the run then has one source for it.
- **What the boundary gets each day.** A route's flow is constant over the day (decision 3), so its heat is too: the
  mixed temperature, (stated heat + unstated water x the own series' daily mean) / the day's water, set through the
  BMI (`boundary_water__temperature`, constant over the window). Where none of the day's water has a stated
  temperature, or there's no water, the plan's own series stays (NaN), keeping its daily cycle; with the flow
  constant, the heat that brings is still the water times the series' daily mean, exactly.
- A boundary no route names keeps its own flow and its own temperature series: water and heat from outside the run.

### 3. Outputs

- `hecras_temperature.csv`: each water quality cell's temperature at each day's end (the engine's state, from the
  restart), a row a day.
- `hecras_temperature_subdaily.csv`: every output time of the engine (the `.bc`'s Output Interval; hourly on
  Saline-Raisin) at every cell, from `wq_series` after each day (step averages, single precision, as the engine writes
  them). Windows join without repeats.
- `temperature:ras:<outlet>` in `series.csv`: the day's mean of the sub-daily series in the cell just above each
  outlet section.

### 4. Heat, booked to close the way water does

Heat is booked in m3 C (volume times temperature above 0 C; times rho c = 4.186e6 J m-3 K-1 for joules), the unit
routes already carry.

- **At RAS's door, every day, every routed boundary:** what the routes sent (`route:ras:<name>:heat_sent`: stated
  heat, plus unstated water at the boundary's own daily mean) against what HEC-RAS took (`:heat_taken`: the water
  HEC-RAS took through the boundary times the temperature as the `.bc` holds it, seven digits). Paired, sent = taken +
  `:heat_rounding`; the rounding comes from the water's eight characters in the `.b##` and the temperature's seven
  digits, and is held to its bound (`:heat_rounding_excess` stays zero), as the water's is. The temperature the
  engine read for the day is checked against the mix, from the window's own `.bc##`.
- **At RAS's outlets:** each outlet's day volume times the day's mean temperature in the cell above it [A] goes onto
  its route with the water (`route:<route>:heat_m3C`, `:heat_m3`), so heat leaves RAS as water does.
- **RAS's own heat:** `ras:heat:in` (every boundary: routed as taken; own as the day's water times the series' daily
  mean [A], exact only where its flow is constant over the day), `ras:heat:out` (the outlets), and
  `ras:heat:remainder` = in - out: the reach's change in stored heat plus what it exchanged with the air (and the
  bed), not checked, as the reaches' water storage isn't (decision 7). The engine doesn't write its surface heat flux,
  and hecras-bmi doesn't yet give cell volumes, so neither the storage nor the exchange can be booked apart. Requests
  to hecras-bmi (docs/requests.md): each cell's volume and flow at each output (the engine's `.wq##` holds both), so
  the storage change is booked and the remainder is the exchange alone.

### 5. The check that matters: reproduce the study's baseline

Saline-Raisin's baseline (plan 01, Jun 24 to Oct 1, 2025, 99 daily windows, 60 s water quality steps), run through
Basin Ledger with its weather from the run's forcing (the study's hourly gridMET series as a `[forcing]` place) and
no routes, must give the hecras-bmi daily-window run's temperatures, and match the study's unbroken run within the
wrapper's own daily-window tolerance (largest hourly difference 0.0068 C at 126 cells in the study's pass check). A
second run puts the construction dewatering (681 gpm at 11 C) in as a user on plan 01's zero-flow lateral, against the
study's scenario (c), its own plan with the flow written in.

### As built (Dec 11)

- `coupling/hecras.py` (`RasSlot`, `met_values`, `write_met`, `daily_means`), `[hecras.temperature]` in config.py,
  the four forcing columns in forcing.py (each held to its range), and `ras:` allowed for users', sites' and
  utilities' stated temperatures. Examples `examples/hec/saline_baseline.toml` and `saline_dewatering.toml`, the
  study's model in `examples/hec/saline/model/` (BSD-3, as the study), staged by `examples/hec/saline/build.py`.
- **The `.b##` holds cfs, in an SI plan too.** Found building this: HEC-RAS 7.0.1 reads a `.b##`'s flows in cfs
  whatever the plan's units (Ras.exe writes 1 m3 s-1 as 35.31467; 0.042964 written into the Saline plan gave 0.0012166
  m3 s-1). hecras-bmi 0.4.0 and earlier set and read them in the plan's units, so in an SI plan Basin Ledger's routed
  water went in 35.3147 times too small and a boundary's own volume came back in cubic feet. Basin Ledger 0.40.0
  corrected both in the slot (`b_correction`); hecras-bmi 0.5.0 (Dec 12) converts at the file (docs/requests.md 4),
  and 0.40.1 dropped the correction and needs it. The earlier examples are U.S. customary and unchanged. The routed
  water's rounding is held to what its eight characters in cfs can drop (half a unit in the sixth decimal below
  1 cfs, five parts in a million above), with single precision's 2e-6 (`rounding_bound`).
- **The water quality engine takes a lateral's inflow from the `.bc##`.** Also found building this: with the
  dewatering set only in the `.b##` (as hecras-bmi 0.4.0 sets a flow), the hydraulics carried it and the reach's
  temperature stayed within 0.04 C of the baseline on average; the study's own plan (c), with the flow in the `.bc##`
  as Ras.exe writes it, runs 2.5 C cooler in the cell below. Basin Ledger 0.40.0 wrote each routed lateral's day flow
  into the `.bc##` itself (`_set_laterals`, through hecras-bmi's internals); hecras-bmi 0.5.0 writes a lateral's flow
  into each window's `.bc##` as the hydraulics take it and reads it back (docs/requests.md 5), and since 0.40.1 the
  slot only finds each routed boundary's lateral series (by location, from the `.bc##`'s layout) and checks the
  engine's window for the day's flow as hecras-bmi reports it. An upstream flow boundary has no `.bc##` flow series;
  the engine takes it from the hydraulics.
- **The reproduction (decision 5's check).** The baseline through Basin Ledger, 99 daily windows, weather from the
  forcing: every one of 2,376 hours at all 126 cells equals the study's hecras-bmi daily-window run (p01_daily) to
  the bit, and each day's end state too. Against the study's unbroken run (p01_unbroken): largest hourly difference
  0.0068 C (Aug 28, 13:00, cell 6410 - 6247), mean 0.00005 C; the end state within 0.00035 C. The written met series
  equal the study's `.bc01` at all 2,378 points of all six. About 2.9 s a day (283 s for 99 days; the dewatering 334 s) on this Mac.
- **The dewatering (decision 5's second run).** 681 gpm at 11 C as a `ReportedUser` into plan 01's empty lateral,
  99 days, against the study's plan (c) run unbroken: largest hourly difference 0.0101 C, mean 0.0001 C (the daily
  windows' 0.007 C and the flow: 0.0429644 m3/s here, 0.042960 in the study's plan). Against Basin Ledger's own
  baseline, the cell below the outfall runs 2.58 C cooler on average (5.78 C at most; 0.92 C warmer at some hours),
  as the study found; at Maple Rd the difference is gone (mean -0.003 C, -0.23 to +0.35 C). Heat sent 4.0425e6 m3 C
  over the run, taken 4.0425e6, the largest day's rounding 0.008 m3 C, within its bound every day.
- **On hecras-bmi 0.5.0 (Basin Ledger 0.40.1, Dec 12).** Both 99-day runs again, the slot's workarounds gone: every
  hour at all 126 cells bit-identical to 0.40.0's runs (so to p01_daily as before; against p01_unbroken 0.0068 C and
  against p03_unbroken 0.0101 C at most, as above; the cell below the outfall 2.58 C cooler on average). The ledgers
  agree with 0.40.0's to 2e-9 m3 and m3 C (the conversion to cfs now in hecras-bmi), and the dewatering's rounding
  over the run is 0.0740 m3 in both.
- **Heat.** RAS's heat in = out + remainder every day (paired). Over the baseline, 1.76e8 m3 C in and 1.94e8 out:
  the reach gains 10% over what comes in, from the sun and air, in the remainder. The outlet at Maple Rd runs 15.1 to
  27.2 C (mean 22.7) as daily means. (0.40's books; since 0.41.0 the remainder is split: below, "RAS's heat split".)
- The tests (`tests/test_hec.py`): the refusals, the forcing's units, the met conversion, exact daily means, the
  boundary names and the rounding bound (against hecras-bmi's own eight-character field over flows of either sign),
  everywhere; with the engine and the VM (slow), the
  baseline against hecras-bmi's own unbroken run of the same `.bc` (within 0.007 C hourly and at the end), the heat
  books, and a week of the dewatering: heat sent = taken + rounding within its bound at 11 C, and the cell below the
  outfall more than 0.5 C cooler each day than the baseline's.

### Not in this round

- Water temperature with HEC-HMS's hourly hydrograph (decision 3 holds for heat as for water), withdrawals from RAS
  (an intake's water would leave at the cell's temperature; built in 0.42.0), restarts (the water quality restart is a file a save
  can copy, once RAS's restarts are built), other constituents (nutrients, dissolved oxygen: the engine runs them,
  the slot doesn't book them), 2D (HEC-RAS 7.0.1's water quality is 1D), rules reading RAS's temperatures (a
  curtailment on river temperature, as `temperature_curtailment` reads SWAT+'s), and a temperature boundary at
  a downstream end (inflow only).

## RAS's heat split (item 5 of the Dec 12 design; built Dec 12, 2026, 0.41.0)

Status: built. Andrew approved the design's recommended answers on Dec 12, 2026 ("Build with recommendations"):
5.1, report the residual first, then hold it to a bound set from the Saline-Raisin baseline's 99 days; 5.2, keep the
study's `Non Conservative` transport and run Saline once with `Conservative` to compare; 5.3, book the bed's exchange
whenever the plan has it on.

hecras-bmi 0.6.0 gives what the split needs, all of it output only (the engine's state bit-identical with it on or
off): `output_every_step` (the engine's binary output at every computation step), `pathways` (the energy budget's
heat terms: `q_net` and its five parts, W m-2, positive into the water), `summary` (the engine's water continuity
table, a row per step), and `wq_hydraulics` / `channel_water__volume` (each cell's volume, surface area, flow and
depth as the engine took them). `[hecras.temperature] budget = true`, the default with temperature, turns the three
on.

### The books, each day

Heat in m3 C (times rho c = 4.186e6 J m-3 K-1 for joules), from the engine's own numbers on its own steps (60 s on
Saline, 1,440 a day):

- **In.** A routed boundary: what it took, as at RAS's door (its flow is constant over the day, so the day's water
  times the mix, or its own series' daily mean, is exact). An unrouted upstream end: each step, the summary's inflow
  (m3 over the step) times the upstream boundary's temperature as the engine took it (its `US Boundary` record in
  the binary output). An unrouted lateral: each step, its `.bc##` flow times its `.bc##` temperature at the step's
  middle, times the step (the flow series is linear between its points, so its water is exact; the heat is the
  midpoint rule). 0.40's day volume times the daily mean [A] is gone.
- **Out.** Each outlet: each step, the flow out of the cell above it times that cell's temperature, times the step;
  onto the outlet's route with the outlet's water. Its daily mean temperature (`temperature:ras:<outlet>`) stays the
  time mean at the `.bc##`'s output interval.
- **Stored** (`ras:heat:stored_change`): the sum over cells of volume times temperature at the day's end, less the
  same at its start. The volume is the engine's (`channel_water__volume`), the temperature its state (the restart).
  The engine writes no volume at its first window's start, so the first day's change, and its residual, are NaN:
  reported, not checked.
- **Surface** (`ras:heat:surface`): each step and cell, `q_net` times the cell's surface area times the step, over
  rho c, positive into the water. Its five parts (`ras:heat:surface:q_solar0`, `:q_longwave_down`, `:q_longwave_up`,
  `:q_latent`, `:q_sensible`) are booked the same way, and their sum is paired with it within the engine's single
  precision (2e-4 W m-2 at every step and cell).
- **Bed** (`ras:heat:bed`): zero, stated: Saline's kinetics have `Sediment Temperature` off, and with it off the
  energy budget's terms are all atmospheric. A plan with it on is refused with the budget: which pathway the engine
  writes for the bed hasn't been read (docs/requests.md, hecras-bmi 8). `budget = false` runs it with 0.40's books.
- **The engine's water error** (`ras:heat:water_error`): under `Non Conservative` transport (Saline's), each step,
  the engine's continuity error (m3; its cells gained that much more water than its flows brought) at its cells'
  temperatures. Found building this (below): the non-conservative scheme changes its cells' heat by the error at
  their own temperatures. The part of the error that is the laterals' lag (next) is at each lagging lateral's own
  cells (their volume-weighted temperature, each step); the engine reports the rest for the reach, not by cell, so
  it is at the reach's volume-weighted temperature that step [A]. Under `Conservative` transport the engine's heat
  follows its flows and the error changes its temperatures instead, so none is booked (zero); the slot reads the
  method from the `.bc##`.
- **The laterals' lag** (`ras:heat:lateral_lag`; after 0.49.0, below "The laterals' lag"): the heat of the
  `.bc##`'s lateral water that the engine's laterals didn't carry, negative where they carried less. Each step, the
  lag's water is the engine's own: the `.bc##`'s laterals' water less the summary's lateral water. It is shared among
  the laterals whose hydraulics' rows (as the engine reads them) differ from their `.bc##` that step, as they differ
  [A], and is none in a step where no lateral's rows differ (what the summary shows then is its printing). Each
  lateral's share is at its own temperature (a withdrawal: at its cells', as the engine takes one). The heat in
  counts each lateral's whole `.bc##` water; this takes out what never came in as the lateral's. Booked under either
  transport. `ras:wq:lateral_lag` is its water; `ras:wq:lateral_lag_rows`, reported beside it, what the rows alone
  would make it.
- **Residual** (`ras:heat:residual`) = in - out + surface + bed + water error + laterals' lag - stored. Held to a
  bound: at most
  `HEAT_RESIDUAL` = 7.5e-3 of the day's heat in (`ras:heat:residual_bound`; `ras:heat:residual_excess` stays zero),
  twice the largest day's on Saline (below, decision 5.1).

The engine's water, the same way (docs/requests.md, hecras-bmi 1): `ras:wq:water:in` (the summary's reach and lateral
inflows), `:out` (its reach and lateral outflows), `ras:wq:water_error` (its continuity error), `:stored_change`
(its cells' volume at the day's ends) and `:residual` = in - out + error - stored, held to what the summary's
printing can leave (`WATER_PRINT`: 5e-4 of the water through and of the error, the summary's four significant
digits, and 1e-4 of the cells' volume, its rows against the binary output's).

Outputs: `hecras_heat_budget.csv` (a row a day: the terms above and the engine's water), `hecras_heat_flux.csv`
(each cell's `q_net`, the day's mean, W m-2). `hecras_temperature_subdaily.csv` keeps the `.bc##`'s output interval:
the engine's rows at every step are its hourly rows at those times, value for value.

Limits: one reach with one upstream end (the summary gives the reaches' inflow together; others are refused with
the budget, docs/requests.md hecras-bmi 10); the bed not read; the first day's storage unknown.

### Found building it

- **The design's sign for the surface term was wrong.** It wrote residual = in - out - stored - surface - bed, with
  `q_net` positive into the water. Surface heat is a gain: residual = in - out + surface + bed - stored.
- **What the residual was, before the water error was booked: the engine's own water continuity error, carried at
  the cells' temperatures.** On Saline's first days the remainder after storage and surface was 6.5% of the day's
  heat in. With every lateral's flow set to zero through the BMI (three days, scratch runs), each cell's volume change
  less its flows matched the summary's continuity error (2,142 m3 against 2,140 on day 2), and the reach's residual
  was minus the sum of each cell's error times its temperature, to 1% (-56,430 m3 C against 55,550). The
  non-conservative transport carries a cell's heat as V dT/dt from the flows, and its volume changes by its flows plus
  the error, so its stored heat changes by the error at its temperature too. The error is large on Saline (up to 7%
  of the water through on a day) because of the cell length below: the engine's volumes are `ZSTRT` over the reach
  length times the hydraulics', and change by that much more than the flows bring.
- **The engine's cell length is its cross section's `ZSTRT`, not the reach length** (HEC-RAS 7.0.1's engine;
  found by hecras-bmi 0.6.0, docs/requests.md hecras-bmi 11). Its volumes and surface areas, and so its stored heat
  and surface exchange, are scaled by that ratio (1.39 to 4.40 on Saline). The books take the engine's numbers as
  hecras-bmi reports them, which is what closes the engine's own heat balance. (Since 0.43.0 a study may have the
  engine take each cell's channel length instead: "The engine's cell length", below.) The engine's cell volumes are not
  the hydraulics' for the same reason, so they don't close `ras:reaches:remainder` (the hydraulics' change in
  storage), which stays a remainder.

### On Saline (99 days, Jun 24 to Oct 1, 2025)

Baseline and dewatering, `budget = true`, against 0.40.1's runs of the same configs:

- **Temperatures bit-identical.** Every cell's hourly temperature (2,376 rows by 126 cells), every day's end state,
  and `temperature:ras:<outlet>` are identical to 0.40.1's, in both runs: the budget's output changes nothing the
  engine computes.
- **The residual.** Baseline: at most 3.67e-3 of the day's heat in (Jul 24, -4,393 m3 C of 1.20e6 in), median
  7.2e-4, 95th percentile 1.75e-3; over days 2 to 99, -72,827 m3 C against 1.76e8 in (4.1e-4). Dewatering: at most
  3.72e-3 (Jul 24, -4,610 m3 C), median 7.5e-4. `HEAT_RESIDUAL` is twice the larger, 7.5e-3 [A]. Without the water
  error's heat the residual would be up to 16.7% of a day's heat in (median 1.2%): the engine's continuity error is
  up to 14.9% of a day's water in (mean 1.9%), from the cell length below.
- **Heat in and out, on the engine's steps.** Over 99 days, heat in is 5.6e-5 above 0.40's day volume times daily
  mean, and heat out 1.4e-4 above its day volume times the cell's daily mean: the diurnal covariance of flow and
  temperature those books missed.
- **The exchange with the air.** Over 99 days the baseline's surface gains 1.75e7 m3 C (10% of heat in, as 0.40's
  remainder showed): solar and longwave down in, longwave up, evaporation and (on most days) conduction out. The
  five parts sum to `q_net` within 0.0042 m3 C a day (their bound, single precision, is 1.39).
- **The engine's water** closes within 55 m3 a day (a sixth of the summary's printing bound). Its change in storage
  is 1.62 times the hydraulics' (`ras:reaches:remainder`, median over days 2 to 99): the `ZSTRT` scaling.

**Conservative against Non Conservative (decision 5.2).** The baseline once more with the `.bc01`'s `Transport
Method = Conservative` (nothing else changed):

- Each transport closes its own way: Conservative's residual, with no water error's heat, is at most 3.66e-3 of a
  day's heat in; with Non Conservative's term it would be up to 15.7%. Non Conservative's is 3.67e-3 with its term
  and 16.7% without. So the slot reads the method and books the term under Non Conservative only.
- The temperatures differ, because the engine's water error (the cell length again) goes into heat under one and
  into temperature under the other: hourly, up to 2.78 C (the Maple Rd cell), mean |difference| 0.12 C, 99th
  percentile 1.14 C; at Maple Rd the daily mean differs by up to 1.65 C, by more than 0.5 C on 7 days and 0.1 C on
  41, +0.02 C on average; heat out at Maple Rd is 0.14% lower under Conservative.
- The study's `Non Conservative` stays (Andrew's 5.2). How much the choice matters here is the `ZSTRT` defect's
  doing; with a corrected cell length the engine's error, and so this difference, should mostly go.

## Withdrawals from RAS (item 2 of the Dec 12 design; built Dec 12, 2026, 0.42.0)

Status: built. Andrew's answers (Dec 12, 2026, the design's recommendations): 2.1, the limit is a share of
yesterday's flow at the section above the intake (`max_share`, default 0.5 [A]) or a passby flow (`passby_m3s`); 2.2,
heat leaving is integrated on the engine's every step (the heat split's output); 2.3 doesn't arise: hecras-bmi 0.6.0's
test 2a showed the engine takes a negative lateral's water out at its cell's temperature, whatever the lateral's own
temperature series holds.

- **Config.** `[[users]] withdrawal = "ras:<name>"`, a point or uniform lateral named in `[hecras] boundaries`; the
  study adds a zero-flow lateral to its plan before preprocessing, as for returns (its own series is replaced, as a
  routed boundary's is). `[hecras] limits = {<name> = {max_share = 0.5}}` or `{passby_m3s = ...}`; none given is
  `max_share = 0.5` [A]. Refused: an upstream end or a 2D line (the model's door, not a reach; hecras-bmi refuses a
  negative flow there too), a lateral users' or sites' water also goes into (one sign a lateral), and with
  temperature a lateral over more than one water quality cell (its heat leaves at one cell's temperature).
- **The day.** Users run first; the slot sets each withdrawal as a negative flow constant over the day, at most its
  limit on yesterday's mean flow at the section above (from `channel_water_x-section__last-update_time_integral_of_volume_flow_rate`). The
  first day has no yesterday (HEC-RAS computes its starting flows in its first run), so it takes nothing [A]: booked
  limited, the user scaled to zero. After RAS's day: `route:ras:<name>:requested` = delivered + shortfall, the
  shortfall = limited + rounding (RAS's eight characters, held to their bound), delivered being HEC-RAS's own volume
  through the lateral. The user's day is scaled by the share delivered and its return held overnight, as on a SWAT+
  intake. `ras:inflow` stays what came in; `ras:withdrawn` is booked beside `ras:outflow`, and the hydraulics'
  remainder takes it out.
- **Heat.** Each step, the withdrawal's flow times its cell's temperature (the engine's per-step output), summed over
  the day: `route:ras:<name>:heat_m3C` (with `:heat_m3`, its water) and `ras:heat:withdrawn`, which is part of
  `ras:heat:out`, so the heat split's residual takes it. With `budget = false`, the day's water times the cell's
  daily mean at the output interval [A].
- **The user's intake temperature.** A component that reads `water_user_intake_water__temperature` (or
  `power_plant_intake_water__temperature`, or `variables.intake_temperature`) gets yesterday's daily mean in the
  lateral's cell [A] (users run before RAS), the cell's starting temperature on the first day.
- **The stop.** After each day the run stops if any section's flow over the day ran backwards, or (with the heat
  split's per-step output) any cell's flow ran backwards or its depth fell below `MIN_DEPTH` = 0.01 m [A] at any step:
  a limit set too loosely.
- **Outputs.** `withdrawal:ras:<name>` (delivered, m3 s-1) and `temperature:ras:<name>` (the cell's daily mean, deg C)
  in the series.

### On Saline

`examples/hec/saline_intake.toml`: the baseline with a made-up intake on the campus lateral (18397 to 18247) [A],
0.043 m3 s-1 (681 gpm) asked every day, held to half of yesterday's flow above it (the default), all of it piped
away. 99 days against the baseline:

- **The limit.** 367,805 m3 asked, 342,358 delivered (93%): the first day nothing (no yesterday), and the limit bound
  on 38 days, the user's day scaled to 75% of its ask at the least (flow above the intake 0.064 m3 s-1 at its
  lowest). Delivered is within its limit but for RAS's rounding of the rate (0.012 m3 a day at most, within its
  bound). The stop never fired.
- **Water.** Maple Rd's water over days 2 to 99 is 339,568 m3 less than the baseline's: 99.2% of what was taken, the
  rest still in the reach's storage. Its end-of-day flow is at most 7.7% lower.
- **Heat.** 7.23e6 m3 C left with the water, at the intake cell's temperature (12.3 to 25.1 C as daily means). The
  heat split's residual is at most 3.61e-3 of a day's heat in (median 6.4e-4; the baseline's 3.67e-3 and 7.2e-4):
  the withdrawal adds none. The engine's water closes within 57 m3 a day.
- **Temperature.** Maple Rd's daily mean moves by -0.10 to +0.09 C (mean -0.005 C). Hourly, cells downstream move
  by up to 1.98 C (14047 to 13897, Sep 19, 02:00; 99th percentile 0.96 C, mean 0.16 C over every hour and cell):
  most likely the diurnal cycle arriving later as less water travels slower, since the daily means barely move (not
  checked further). At the intake's own cell, 0.23 C at most.

## The engine's cell length (0.43.0)

hecras-bmi 0.7.0 corrects the water quality engine's cell length as an opt in: `[water_quality] cell_length =
"channel"` has the engine take each cell's channel length (the sum of the geometry's channel lengths between its
faces) in each window's copy of the plan HDF, where HEC-RAS 7.0.1's engine takes its cross section's `ZSTRT`. Andrew
decided on Dec 12, 2026: the default stays HEC-RAS's own, byte-matched; the correction is opt in.

- `[hecras.temperature] cell_length = "engine"` (the default) or `"channel"`, passed through to hecras-bmi. The slot
  books what the engine computed with either way: its volumes, surface areas, water error and heat terms.
- The Saline examples (`saline_baseline.toml`, `saline_dewatering.toml`, `saline_intake.toml`) set `"channel"`: the
  study's choice. Their numbers in the sections above were measured with the engine's own lengths, before the setting
  existed.

**On Saline (99 days, baseline, `"channel"` against `"engine"`).** The hydraulics are the same (Maple Rd's water
identical); the water quality engine's cells take their channel lengths:

- The engine's water error falls from at most 14.9% of a day's water in (mean 1.9%) to 0.82% (mean 0.05%), and its
  change in storage from 1.62 times the hydraulics' to 1.01 (medians over days 2 to 99).
- The heat split's residual falls from at most 3.67e-3 of a day's heat in (median 7.2e-4) to 2.35e-3 (median
  5.2e-4), inside `HEAT_RESIDUAL` (7.5e-3) either way.
- The temperatures move: hourly by up to 4.26 C (cell 13447 to 13297), daily means by up to 2.08 C (6495 to 6410);
  at Maple Rd (247 to 97) hourly by -2.40 to +2.08 C (mean -0.24 C, mean |difference| 0.61 C), daily means by -0.97
  to +0.81 C (by more than 0.5 C on 15 days). Its highest hour is 30.50 C against 30.92 C.
- Against hecras-bmi's own unbroken run of the same plan and `.bc01` (the slow test), the daily windows differ by up
  to 0.0089 C in an hour (mean 8.6e-5 C) with the channel's lengths, against 0.0068 C with the engine's: the floor
  from the engine reading each window's initial conditions as eight-character text, as measured. The test holds
  0.007 C with `"engine"` and 0.009 C with `"channel"`.
- Dewatering and intake with `"channel"`: the residual at most 2.40e-3 and 2.33e-3 of a day's heat in (3.72e-3 and
  3.61e-3 with the engine's lengths). The dewatering cools the cell below it by 0.51 to 4.03 C as daily means (mean
  2.55 C) and Maple Rd's daily mean by up to 0.11 C (mean 0.04 C); the intake's water is the same as before
  (342,358 m3 delivered of 367,805, Maple Rd 99.2% of it less), and Maple Rd's daily mean moves by -0.07 to +0.08 C.

## HEC-HMS's hydrograph into HEC-RAS (decision 3; built Dec 12, 2026, 0.43.0)

Andrew's decisions of Dec 12, 2026: HEC-HMS's own points cross, unresampled, and a run whose RAS output interval
doesn't divide HEC-HMS's is refused (1.1); HEC-HMS's day volume is booked against the trapezoid of its points as
`:shape`, bounded, and HEC-HMS is never rescaled (1.2); the temperature is mixed at each point, and where none is
stated the boundary keeps its own series (1.3); other sub-daily links come later (1.4).

- `[hechms] subdaily = ["Outlet", ...]`: outlets whose day goes to their `ras:` boundary as HEC-HMS's `FLOW` points
  (hechms-bmi 0.3 `series`: the control's interval, the day's start and end, 25 points for an hourly day), through
  hecras-bmi 0.10's `set_series` for that update only. Each must be an outlet into a `ras:` boundary that no user
  draws from. An outlet not listed hands its day's volume at a constant rate, as before.
- The route's other water that day (users' returns, other outlets' volumes) is added at its constant rate, so the
  series' points are HEC-HMS's summed over the route's listed outlets, plus that rate.
- **Interval.** HEC-HMS's interval must be a whole number of the plan's Base Output Interval: the water quality engine
  reads a boundary's flow from the hydraulics' output, so it sees HEC-HMS's hydrograph only if every point is an
  output time. Refused otherwise, naming both intervals.
- **Water, per route and day.** `requested` (the route's volume: HEC-HMS's `FLOW-CUMULATIVE` plus the rest) =
  `delivered` (HEC-RAS's trapezoid of the points as written, `boundary_water__last-update_time_integral_of_volume_flow_rate`) + `rounding` (the
  `.b##`'s eight characters in cfs; `rounding_excess` against the series' bound, held to zero) + `shape` (HEC-HMS's
  volume less the trapezoid of its own points; `shape_excess` against 1e-9 of the day's volume plus 1e-9 m3, held to
  zero). HEC-HMS integrates `FLOW-CUMULATIVE` by the trapezoid of the same points, so the shape is round-off; if a
  later HEC-HMS integrates differently the run stops rather than rescale its flows.
- **Temperature.** Stated heat on the route (a user's return, an outfall) enters at its constant rate; the rest of the
  water at the boundary's own series at that point: `T_i = (H/86400 + (q_i - V/86400) * T_own,i) / q_i`, set as a
  series on the boundary's `.bc##` temperature. Nothing stated: the boundary's own series stays.
- **Heat, on the engine's steps** (the water quality step, or the `.bc##`'s Max time step): `heat_sent` (the stated
  heat and the rest at the boundary's own temperature, both on the points' linear flow), `heat_taken` (the flow and
  temperature HEC-RAS read, its `.b##` and `.bc##` as `boundary_series` gives them, linear between points, midpoint
  rule), `heat_rounding` (the mix as set against as read: the flow's eight characters and the temperature's twelve,
  bounded; `heat_rounding_excess` held to zero) and `heat_mix` (reported: a ratio of linear flows set at the points
  and taken as linear between them). `heat_sent = heat_taken + heat_rounding + heat_mix`. RAS's heat split (0.41)
  takes `heat_taken` as the route's heat in, unchanged.
- Output `hecras_boundaries_subdaily.csv`: each subdaily route's flow and temperature at each of HEC-HMS's points, as
  HEC-RAS read them.
- Withdrawals (0.42) are untouched: a withdrawal lateral can't take a series, and the limits read yesterday's flows
  at the section above, which now carry HEC-HMS's peaks.

### On Saline (99 days, Jun 24 to Oct 1, 2025)

`examples/hec/saline_hms.toml`: HW's hourly outflow at the top of the reach, against the same run with `subdaily =
[]` (the day's volume at a constant rate), `cell_length = "channel"`. HW's rain is the study's daily gridMET spread
evenly over the hours [A], and the Clark transform (14.4 h, 21.6 h) spreads it again, so the hydrograph inside a day
is gentle: what is lost in the daily path is the rise and fall of a storm across midnight.

- **Water.** HEC-HMS's outflow is bit-identical in both runs (979,758 m3 over 99 days): the link changes nothing
  upstream. `:shape` is at most 7.3e-12 m3 a day (HEC-HMS's `FLOW-CUMULATIVE` is the trapezoid of its points), and
  the rounding at most 0.0018 m3 a day (the daily path's 0.012). Maple Rd's water over 99 days differs by 73 m3 of
  8.2e6 (timing at the run's end); its daily volume by up to 1.8% on a day, as a storm crosses midnight.
- **The storm of Jul 30 to Aug 1.** At the top, Jul 30's hours run 0.080 to 0.176 m3 s-1 against the daily path's
  0.099 all day (its peak 77% above the day's mean), and Jul 31's 0.188 to 0.392 against 0.296. The top's largest
  hour over the run is 0.467 m3 s-1 against the daily path's 0.464 (Aug 2, on the recession). Downstream the
  study's own diffuse laterals carry most of the water at constant daily rates, so the difference fades: day peaks
  0.026 m3 s-1 higher at Austin Rd (13147, Jul 31; 0.699 against 0.673), 0.027 higher above the WWTP (4597, Aug 1),
  and within 0.018 at Maple Rd.
- **Temperature.** The top keeps its own series (no heat is stated on HEC-HMS's water). Hourly temperatures differ
  by up to 0.29 C (cell 17047 to 16897, on the storm), daily means by up to 0.045 C; at Maple Rd by up to 0.046 C
  hourly and 0.004 C as daily means.
- **Heat.** The route's heat sent = taken + rounding (+ mix, zero here) every day; the rounding is at most 0.035 m3
  C a day (the daily path's 0.25). The heat split's residual is at most 2.42e-3 of a day's heat in (the daily path's
  2.44e-3). The engine's water closes within 0.62% of a day's water in.

`examples/hec/saline_hms_dewatering.toml` (the dewatering's 681 gpm at 11 C returned at the top with HW's water [A]),
against its daily path: the top's temperature is mixed at each hour, 10.7 to 22.3 C. `heat_mix` is at most 5.7e-5 of
a day's heat sent (23 m3 C over 99 days of 2.43e7), the heat rounding at most 0.057 m3 C a day (the daily path's
0.22), the water's rounding 0.0025 m3 and `:shape` 7.3e-12 m3. The top cell's temperature moves by up to 1.96 C in an
hour (Aug 1, 00:00, in the storm, as the dewatering's share of the water changes through the day) and 0.097 C as a
daily mean (Jul 30); Maple Rd's by up to 0.16 C hourly and 0.007 C as a daily mean. The heat split's residual is at
most 2.48e-3 of a day's heat in (the daily path's 2.42e-3).

## Saving and restarting (decisions 3.1 to 3.3; built Dec 12, 2026, 0.44.0)

Andrew's decisions of Dec 12, 2026: a restart is bit-identical to Basin Ledger's own unbroken run (3.1; the daily
windows' floor against HEC's own unbroken run stays as measured, above); HEC-HMS's restarts come in the same release
as HEC-RAS's (3.2); restarts were built last, after the sub-daily link (3.3).

`Basin.save(folder)` and `Basin(..., restart=folder)` now take runs with `[hechms]` and `[hecras]`:

- **What is saved.** Each wrapper's own saved run (`save_state`: hecras-bmi 0.10 with the water quality's state and
  the hydraulic row it carries into the next window; hechms-bmi 0.3 with HEC-HMS's state file), into
  `folder/hecras/bmi` and `folder/hechms/bmi`. With them, what each slot carries from one day to the next: RAS's
  storage areas' volume at the last midnight, yesterday's flow above each withdrawal (its limit), the day's
  temperatures it gives users and outlets, and the heat budget's volumes and temperatures at the last window's end;
  HMS's stores, reservoirs and snowpacks at the last midnight. Floats are kept exactly (hex in JSON, arrays in npz).
- **The output files.** `hecras_temperature.csv`, `hecras_temperature_subdaily.csv`, `hecras_heat_budget.csv`,
  `hecras_heat_flux.csv` and `hecras_boundaries_subdaily.csv` are copied into the save, and a restart carries them
  on, so its files are the unbroken run's. A restart whose settings write other files is refused.
- **The weather in the `.bc##`.** Before 0.44.0 the run wrote the forcing's weather for its own days, so a run of 3
  days and one of 6 had different `.bc##` files, and hecras-bmi's `load_state` refused the restart (the met series
  differ over the plan's span). The slot now writes the weather over the plan's whole simulation, as far as every met
  place's forcing covers it, and at least the run's days. The `.bc##` is then the same for any run of a plan on the
  same forcing. A side effect: a run shorter than its plan reads the real weather after its last day where the
  water quality engine reaches past a window's end, not a value held. The Saline examples, whose runs are their
  plan's 99 days, are unchanged.
- **A warm start with other parameters** (Dec 30, 2026; needs hechms-bmi 0.7.0). `Basin(..., restart=folder,
  restart_parameters="own")` starts HEC-HMS from the saved stores with this run's basin file, whose numbers may differ
  from the saved run's (docs/design.md, A warm start with new parameters, is SWAT+'s side of it). A calibration's
  members can then share one warmed-up state.
  - hechms-bmi refuses a basin that differs in anything else, and cuts a store that holds more than its new capacity.
    The next day's `hms:stores_change` starts from the stores after the cut, so the water cut is in no day's books.
  - `hechms/warm_start.json` in the run's folder lists the parameters that differ and the water cut (mm by store, m3 in
    all); a cut also warns.
  - Leave a settling period out of any score: stores saved under other parameters take time to drain or fill.
  - HEC-RAS restarts as saved. MODFLOW 6 takes this run's parameters in any restart, as before.
- **A later end.** A run saved on a plan (or HEC-HMS control) ending earlier continues on the same model ending
  later (hecras-bmi and hechms-bmi allow only that difference). With water quality, save before the plan's last
  window (hecras-bmi's restart tests: the window ending at the old end can differ).
- **Refused.** A restart with other HEC slots than the saved run's (either way), a different model (the wrappers
  name what differs), and other settings that change the slot's output files.

Both wrappers compare a stamp their programs write when they compute: Ras.exe's `Geometry/Geometry Time` in the plan
HDF (set when the geometry is preprocessed) and HEC-HMS's `Last Modified` lines in the basin and met files. A plan or
project staged a second time from its sources then differs from the saved one in that stamp alone, and the restart is
refused. The Saline example stages its shorter plan from the whole plan's preprocessed folder and copies the HEC-HMS
project with only the control's end changed (docs/requests.md, hechms-bmi 4 and hecras-bmi 14).

Tested on Saline (Dec 12, 2026), each with `cell_length` `"engine"` and `"channel"`: the baseline, the dewatering
return, the intake held to yesterday's flow, and HEC-HMS's hours into RAS with the dewatering mixed in. Each saved
after 3 days of 6 (2 of 4 in the tests) and continued; every output file (the ledger, the series, the summary and
the five HEC-RAS files; with HEC-HMS, its outflow too) is the unbroken run's, byte for byte, all eight cases. To a
later end: HEC-HMS's hours into RAS with the dewatering, saved after 3 days on the plan and control ending Jul 1 and
continued on the whole ones to day 8, byte for byte the unbroken 8 days, with either cell length.

## ET gages (Specified ET; built Dec 14, 2026)

Asked by the Saline-Raisin study, whose HEC-HMS model reads gridMET's daily grass reference ET through one ET gage per
subbasin (`Evapotranspiration Method: Specified ET`); 0.45.0 refused the met model at the config's load.

- **The config.** `[hechms] et = {"ET-HW" = {file = "forcing/eto.csv", column = "HW"}}`: every ET gage the met model's
  subbasins read, each from a daily reference ET CSV (`date`, then a column per place, mm a day), the layout a
  user's `reference_et` already reads (forcing.py), so a study's users and its HEC-HMS can read one file. The file
  alone (`"ET-HW" = "forcing/eto.csv"`) reads the column named as the gage. A `[forcing]` place has no reference ET
  column, so `"forcing:<place>"` is refused with that reason (an hourly reference ET column is not built: reference
  ET comes daily, from gridMET or a station's ETo).
- **What HEC-HMS reads.** Each day's value spread evenly over its hours, `v / 24` mm in each, period-cumulative,
  stamped at each hour's end, as the rain, in the run's copy's `basinledger_forcing.dss`, the gage pointed there
  before HEC-HMS starts. This is how a study writes its own ET gages from a daily series (the Saline study's
  `hms/scripts/build_project.py`: `x / 24` in `MM`, `PER-CUM`, `1HOUR`), so a study's own series and the linked
  run's are the same values to the bit where the daily values are the same doubles.
- **Validation.** Every ET gage the subbasins read is given, and no other (at the slot's start); each subbasin names
  exactly one ET gage; each is of `Gage Type: Evapotranspiration` in the gage file (hechms-bmi skips a gage of another
  type silently); every run day is in the CSV, finite and not below zero; `et` given to a met model on another method
  is refused by the same check. The method is read in any case, as HEC-HMS reads it.
- **The books.** Each day each subbasin's gage day (`hms:et:<subbasin>:set`, m3 over the subbasin) times its canopy's
  crop coefficient (`:crop`; `Crop Coefficient` in the basin file, 1 without one) is paired with HEC-HMS's own
  potential ET (`:taken`, `ET-POTENTIAL`) at 1e-9: HEC-HMS applies the crop coefficient to the gage's ET.
- **Faithful.** On the example (`examples/hec/hms_et.toml`: Tifton with Specified ET and a crop coefficient of 1.2,
  its gage's own series written by `examples/hec/build.py` from the same CSV), HEC-HMS's unbroken native run of the
  staged project against the linked run: the ET series HEC-HMS reads is the native one to the bit (times, values,
  units, type); the outlet's flow at each day's end is the native run's to the bit; potential ET and the canopy's and
  surface's ET each day agree to 1e-16 relative (summing hours in another order). Saved after one day and restarted
  to three, the ledger, series and summary are the unbroken run's byte for byte.

## An outlet split by shares (built Dec 14, 2026)

Asked by the Saline-Raisin study. Its HEC-RAS plan spreads the land between its top and Maple Rd over 16 diffuse
laterals by drainage-area weight. HEC-HMS can't split a flow by shares: a diversion with Divert To breaks the junction
check, and cutting subbasins into pieces leaves each subbasin's users and the town wells on one piece too small to carry
them. So the split is Basin Ledger's, after HEC-HMS's day:

- **The config.** `[hechms] outlets = {"J-AUS" = {"ras:d1" = 0.0343, "ras:d2" = 0.1230, ...}}`: an outlet to routes
  by share, beside outlets to one route. Each share is a number above 0, the shares sum to 1 within 1e-9, each route a
  `ras:`, `outfall:` or `offsite:` route (not `hms:`), and with `subdaily` every one a `ras:` boundary.
- **The water.** Each day each route but the last (in the config's order) takes the outlet's volume times its share,
  and the last what they leave, so the parts sum to the outlet's volume; the sum's rounding is booked
  (`hms:outlet:<e>:split_residual`, held to 1e-9 m3; zero on every day of the tests and on the study's 16 weights over
  500 volumes). Each part is booked (`hms:outlet:<e>:to:<route>`) and paired with `hms:outlet:<e>` at 1e-12.
  HEC-HMS runs as unsplit: nothing in it changes.
- **Inside the day.** With `subdaily`, each route gets HEC-HMS's own points times its share and its part's volume;
  each route's rounding and shape are booked and bounded as before, each with its own bound.
- **Temperature.** Each part is routed water at its boundary: with no heat stated on HEC-HMS's water, it takes the
  boundary's own water temperature, mixed with any water that states its own, as before.
- **Tested.** `hms_alone` with Station I split 3.43% / 96.57%: HEC-HMS's outlet and flow are the unsplit run's to
  the bit, the parts sum to the unsplit route's water bit for bit every day, and a save and restart is the unbroken
  run byte for byte. `saline_hms_split.toml` (HW 70% at the top, 30% into the campus lateral, hourly): the parts'
  requests sum to the unsplit top's bit for bit, each route's points are HEC-HMS's times its share as HEC-RAS read
  them, and the Saline restart tests take it too.

## The laterals' lag (found Dec 15, 2026; after 0.49.0)

Found by the Saline-Raisin study's linked run (HEC-HMS's hourly hydrograph into plan (a), S0 and S1, 99 days): both
stopped on day 37 (Jul 31, 2025, the storm's first day) on `ras:heat:residual_excess` (S0: residual 40,199 m3 C,
0.766% of the day's heat in, against 7.5e-3). The residual ran with the booked water error's heat on every rising
day, and with the opposite sign on falling days.

**What the engine does.** From the window it ran that day (the run folder's `wq/`: its `.bc01`, its hydraulics
`Saline.p01.hdf`, its binary output and summary, through hecras-bmi 0.10.0):

- The day's continuity error, 1,824 m3, is all in its first hour: 57.9 m3 a step at 00:01, falling linearly to 3.9
  at 01:00, then within a few m3 of zero, either sign, for the rest of the day.
- In that hour the summary's lateral inflow ramps from 95 to 154.5 m3 a step, while the `.bc01`'s laterals hold
  154.3 from midnight; the gap (bc less summary) is 1,777 m3 over the day, against the error's 1,824. The cells'
  volume rises 70.3 m3 a step through the hour, as the hydraulics give it (linear between their hourly rows).
- The ramp is the hydraulics' `Flow Lateral`: a window's first row is the window before's last (hecras-bmi's
  start-row carry), with yesterday's rates (0.54 of today's on the storm's rise; the WWTP's constant return the
  same both days). A lateral over several cells the engine takes from those rows, linear between them; one within a
  single cell (here d1, d4, d5, d7, d9, the WWTP) from the `.bc01` itself. On Jul 31 that gives the summary's
  lateral inflow within 0.2 m3 a step through the hour. But not on every day: on Jul 14 (falling, laterals half the
  day before's) the engine's ramp starts 0.3 of the way from the `.bc01`'s rates to the row's, so the rows make the
  lag 379 m3 where the summary's is 115. Where the ramp starts is the engine's and not read here; the rows say which
  laterals lag and when, the summary how much.
- So the hydraulics take a lateral's new water from midnight and the engine's lateral over the first output
  interval; what the lateral lacks is the continuity error, in the lateral's cells, and the non-conservative scheme
  fills it at their temperature. The engine's own heat balance, step by step (stored change against in, out at the
  last cell's temperature, surface): the error carried 6,045 m3 C in the first hour, not the 44,966 its water times
  the reach's temperature gives. The lag's 1,719 m3 that hour at the laterals' cells' temperature (23.9 C) less at
  the laterals' own (21.6 C), and the rest of the error at the reach's, gives 5,690.

**The fault in the books.** The heat in counts each lateral's whole `.bc##` water at its temperature (at RAS's door,
which is right: it is what the route brought), and the water error's heat counted the lag again at the reach's
temperature. The lag's water was counted twice, once at each temperature; on Jul 31, 38,448 m3 C. The engine's water
error itself, and its heat at the cells' temperature, were right; the bound was not the wrong shape.

**The fix.** `ras:heat:lateral_lag` (above, "The books, each day"): the lag's water from the engine's summary, shared
among the lagging laterals from the `.bc##` the engine read and the hydraulics' rows it read, and the error's lag
part at those laterals' own cells. No model input changes: the hydraulics, the `.bc##` and the engine's state are as
before, bit for bit; only the books and two columns at the end of `hecras_heat_budget.csv` (`lateral_lag`,
`water_lateral_lag`) are new. On the saved windows: Jul 31, lag 1,776.9 m3, residual -637 m3 C (-0.012%; was
40,199); Jul 14, lag -115.8 m3, residual 613 (0.07%; was -2,122). A first build took the lag's water from the rows
alone; S0's rerun with it stopped on Jul 14 (0.80%), which is how the ramp's start was found.

**On Saline S0, 99 days** (the study's `linked/s0.toml`, this branch over its locked environment): every day closes.
The residual is at most 0.40% of a day's heat in (Jul 24, -2,372 m3 C, a dry day the lag doesn't touch: the old
books gave -2,367; the round 3 baseline's worst was the same day), median 0.057%, 95th percentile 0.16%; Jul 31,
the storm's first day, -637 (0.012%). The lag's water over the run is 1,611 m3 (the rows alone would make it 204:
they overstate rises and falls alike). The hourly temperatures, the end states, the surface flux and every other
term of the budget are identical, byte for byte, to the run with 0.48.0's books over the 37 days it ran.

The engine's ramp is the engine's own: a storm's first hour of new lateral water enters at the reach's temperature
rather than the runoff's. It comes from HEC-RAS 7.0.1's water quality reading the hydraulics' rows with daily
windows (whether an unbroken run ramps the same way is not checked); it is booked where it can be seen, not changed.

Tests (`tests/test_hec.py`): a box whose lateral steps up at midnight and reaches the engine over the first hour
(its hydraulics' rows ramping from elsewhere), both transports, closes with the lag (non-conservative: to the rest
of the error's reach-mean [A] exactly), and without it leaves the lag's heat counted twice; the lag's terms by hand
(shared as the rows differ, none where they don't); the laterals read from a small `.bc##` and hydraulics file
(several cells from the rows, one cell from the `.bc##`).

## Flagged, not built

- Other sub-daily links (decision 1.4), MODFLOW 6 (6), rules reading HMS's stores or
  RAS's stages, AERMOD (its own slot, apart from these).
- HEC-HMS: the other met inputs (no forcing column for them), an hourly reference ET column, lapse rates between a gage and the snow
  bands, gridded snow and temperature (hechms-bmi doesn't step them yet), and setting the snowpack.

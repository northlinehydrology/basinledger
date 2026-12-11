# HEC-HMS and HEC-RAS slots (proposed Dec 10, 2026, asked by a study)

Status: proposed; a minimal working path is built (below) so the decisions can be judged on something that runs.
Andrew decides the numbered decisions before anything is built beyond it.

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
needs no sub-daily feedback, only hecras-bmi taking a series over a window rather than one value (a request).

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

**6. MODFLOW 6 (not built in the minimal path).**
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
  restarts refused (a later round: both wrappers keep their states in files a save can copy).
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
- **ET from what the forcing gives.** None, monthly evaporation or Hamon (from that temperature). An ET gage, and the
  met inputs the forcing has no column for (pressure, dew point, wind, radiation), are refused: not built.
- **The snowpack in the balance.** A subbasin's pack holds its water equivalent and its liquid water; both are in
  `hms:stores_change`. The pack closes on its own every day (`hms:snow:<subbasin>:change` against
  `:in_less_out`, the canopy's throughfall less the liquid water reaching the ground), from the basin file's bands at
  the start: 2e-10 m3 on the example. Outputs `air:hms:<subbasin>` and `snow:hms:<subbasin>` (m).
- Example `hms_snow.toml`: Tifton with snow in two bands, a temperature gage and Hamon ET (hechms-bmi's snow
  sample's spellings), on a made-up winter week that snows, holds and thaws.

## Flagged, not built

- Sub-daily HMS to RAS (decision 3), withdrawals from RAS (5), MODFLOW 6 (6), restarts, rules reading HMS's stores or
  RAS's stages, water temperature through RAS 1D (hecras-bmi's, merged and not yet released), AERMOD (its own
  slot, apart from these).
- HEC-HMS: ET gages and the other met inputs (no forcing column for them), lapse rates between a gage and the snow
  bands, gridded snow and temperature (hechms-bmi doesn't step them yet), and setting the snowpack.

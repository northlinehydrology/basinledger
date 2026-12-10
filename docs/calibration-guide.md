# Calibrating coupled SWAT+ and MODFLOW 6: a short guide

Written Nov 16, 2026, from a study's calibration (a 600 km2 glacial-drift basin, three stages with PEST++ IES over
November 2026). The stage drivers stay in the study, since they hold its models; this note gives the order, the
reasons for it, and the Basin Ledger functions each step uses. The design is in design.md, "Calibration".

## Before any calibration: check the build

A calibration fits what it is given. Given a build with a structural error, it moves parameters to their bounds to
hide it, and the fit looks like a range that needs widening. Check first:

1. **The models run as built.** `basinledger check basin.toml` lists every problem the start-up finds, with the
   run's own hooks (a prepare hook that rewrites `calibration.cal` is checked on what it writes).
2. **The soils have settled.** A warm-up whose soils are still filling carries the trend into every run
   (`scenarios.warm_up` warns, from `balance.soil_water_trend`). In the study, parameters fitted while the soils
   filled were wrong for every later year.
3. **The water balance can close.** Precipitation less an independent ET (`independent.ssebop_series`) against the
   gage's volume. In the study that left 320 mm a year against the gage's 188: water the gage never sees, leaving
   underground past the divide. A model closed at its divide can only lose that water as ET.
4. **The boundaries agree with independent heads.** Where groundwater leaves through a boundary, compare its outside
   heads with USGS's national water table (`independent.water_table_depth`, `boundary_check`).
5. **The parameters move the outputs.** Run each at its bounds with the others at their starting values; a
   parameter that moves nothing is a knob the model doesn't read (the study found three).

## The stages

**Stage 1: SWAT+ alone, against streamflow.** Land, soil, snow and channel parameters, against daily flow and its
log (`flow`, `log_flow`), with monthly base flow (`base_flow`, the gage's by `monthly_base_flow`) against SWAT+'s
own aquifer discharge, and SSEBop's annual ET (`et`) as a check or a loosely weighted target. SWAT+'s aquifer
parameters are stand-ins that MODFLOW 6 replaces later.

Why first: SWAT+ makes the recharge every later stage depends on, and on its own it runs in about a minute, so the
land's parameters are found cheaply. It also tests the build: in the study, stage 1 on a basin closed at its divide
stopped at +44% volume with the ensemble collapsed and six parameters at bounds, which is how the missing export
was found.

**Stage 2: MODFLOW 6 under SWAT+'s recharge, one way.** SWAT+ runs once at stage 1's pick; its daily recharge
drives MODFLOW 6, and nothing goes back. Streambed conductance, specific yield, storage and K multipliers (by
zone or pilot point) against heads and monthly base flow (groundwater discharge to the coupled streams).

Why one way: it tests stage 1's recharge against the groundwater data without letting the groundwater change it.
Recharge isn't a parameter here, since a recharge multiplier would hide a recharge that's wrong; if recharge is short
of base flow, no groundwater parameter closes the gap, and that is stage 1's to fix.

**Stage 3: both ways, jointly.** The models linked through Basin Ledger's exchange (MODFLOW 6 supplying base flow,
streams losing to the aquifer, groundwater up into the soil), with the parameters the feedback touches free: both
models' together, starting from stages 1 and 2. Every family of observations is fitted at once, with weights
balanced so each makes a set share of the objective (`calibration.balanced`); otherwise 1,462 days of flow outweigh
24 months of base flow and 151 wells.

Why joint at the end: with feedback, each model's best parameters depend on the other's. The separate stages give
a prior near the answer and find the build's errors one model at a time, where they are cheaper to see.

When the coupled models at their starting values already meet the volume targets (the study's corrected build did,
before any calibration), one joint calibration from the models' own starting values may be enough. The study did
that, and kept stage 1 alone as the standalone baseline: SWAT+ alone on the same build reached NSE 0.10 with nine of
16 parameters at bounds; coupled, 0.70.

## Running PEST++ IES

- `calibration.write_pest_files` writes the control file with Basin Ledger's forward model as the model command.
  It starts with lambda tests on 12 realizations spread over the objective and automatic adaptive localization
  (`IES_OPTIONS`). With many more observations than realizations, a wide prior and random subsets, the study's first
  joint run judged improving steps bad twice and nearly ended, and small lambdas collapsed every upgraded
  realization onto one extreme point.
- Test on a representative subset of the period before the full run, and read each lambda cycle's upgraded
  parameters: a subset that collapsed onto one point is the sign.
- After each iteration, `basinledger diagnose MASTER CASE parameters.csv`: parameters pinned at a bound and spreads
  that collapsed against the prior's. Read them as a sign of a build or structure error before a range to widen.
- A stopped or misbehaving run is carried on from an iteration's ensembles with `calibration.restart` (no runs
  repeated unless the model changed, `rerun=True`), from a lambda 100 times PEST++'s own [A].
- PEST++ writes a log-transformed parameter at its bound a hair past it; `read_parameters` puts it on the bound.

## The pick and the answer

- **The pick** is an iteration's median-parameter realization (`calibration.median_member`), a member that was
  actually run, scored over calibration and validation years by `calibration.validate_member`, against published
  criteria (Moriasi and others 2015).
- **The answer across the ensemble.** A study's question (how much a well takes from a reach in summer) is run for
  every realization from its own warm-up, base and scenario, and reported as the paired change
  (`ensemble.run_ensemble`, `paired_summary`). The change is far better constrained than the flow: in the study the
  summer flow spread 2.3 to 5.7 times the well's depletion, while the depletion's 5-95% range was 4.0-5.5% of the
  flow. A converged ensemble understates the spread, and the structure and forcing are left out; say so.
- **Upgrades.** After a new version of any tool, rerun one short case and compare it bit for bit with the last
  (`basinledger compare`; testing.md, tier 7).

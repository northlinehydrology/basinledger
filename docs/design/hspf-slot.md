# HSPF in the run, through hspf-bmi (proposed Dec 24, 2026; choices made Dec 26)

Status: the standalone slot is built (`[hspf]`, `src/basinledger/coupling/hspf.py`, `examples/hspf/`), and so are
links 1 and 2 to MODFLOW 6 (Dec 26: `examples/hspf/hspf_mf6.toml`; As built, MODFLOW 6 beside HSPF) and HSPF's weather
from the run's `[forcing]` (Dec 28: `examples/hspf/hspf_forcing.toml`; choice 1), made on the choices below (Choices). Users on HSPF's reaches (link 4) work through the same routes; link 3 is not built (choice
5: MODFLOW 6's own ET first). [A] marks an assumption.

hspf-bmi exposes HSPF as built, whole and useful alone: every flux and input of HSPF's own, coupled or not. Rules
that keep a coupled run from counting water twice (DEEPFR = 1 under link 1, a reach's own baseflow off when MODFLOW 6
carries it, a UCI's own point sources become Basin Ledger's users) live here, in the slot, not in the wrapper.

## Why

HSPF is EPA's long-standing land and reach model, kept by RESPEC (in BASINS, the Chesapeake Bay Program's Phase 5
watershed model and many state TMDLs). Many basins already have a calibrated HSPF model, and "plug into existing work"
means Basin Ledger should take one as built, as it takes a published MODFLOW 6 model. hspf-bmi (0.1.0, Dec 24; the
slot needs 0.6.0 since Dec 28) runs Fortran HSPF 12.5 in a process of its own, paused through HSPF's own coupling hooks,
and reproduces HSPF's unbroken run at any whole multiple of the model's step: its series byte for byte, its reports
at most reordered, with one exception (below).

## HSPF's role

HSPF holds the land (PERLND, pervious segments; IMPLND, impervious) and the reaches (RCHRES: a reach or a reservoir,
each with an FTABLE of depth, area, volume and outflow, and up to five exits). In a Basin Ledger run it can stand:

1. **In the surface model's place**, as HEC-HMS does (`hec-slots.md`, decision 1): HSPF owns the land and the
   streams; MODFLOW 6, users and systems link to it. This is the slot built here.
2. **Beside SWAT+ or HEC-HMS**, each owning part of a basin (HSPF upstream of a SWAT+ basin, say). One owner per
   water body holds: a reach is HSPF's or the other model's, never both, and the link between them is an outlet into
   a route. Not proposed for a first coupled round.
3. **As the land only**, its reaches handed to MODFLOW 6's SFR (choice 2's alternative).

## What a run looks like

```toml
[run]
start = 1976-01-01          # the UCI's START: HSPF's time 0 is the run's first midnight
days = 366

[hspf]
uci = "{cache}/hspf/standard/TEST10.UCI"
outlets = {5 = "outfall:creek"}   # every reach whose water goes to no other reach, to a route
deep = "offsite:deep"             # IGWI, the pervious segments' inflow to inactive groundwater, which leaves HSPF
reaches = [1]                     # other reaches whose day's mean outflow goes to the series
```

The slot reads the UCI's water links (SCHEMATIC with its MASS-LINKs, each reach's exits, the unit systems) and
refuses what it would book wrongly: water linked in the NETWORK or EXT SOURCES blocks (a reach's IVOL from a point
source series, a segment's lateral inflows), irrigation withdrawals from reaches (HYDR-IRRIG), a reach passing some
exits on and letting others leave, a MASS-LINK factor that isn't a unit conversion, a segment whose water reaches no
reach, a pervious segment with DEEPFR above zero and no `deep` route. Beside `[hspf]` the slot refuses `[swatplus]`,
`[nextgen]`, `[hechms]`, `[hecras]`, `[sites]` and `[aermod]`, and `[forcing]` without `met` (The forcing). A run saves and restarts through
hspf-bmi's save and load (choice 9).

With MODFLOW 6 (links 1 and 2):

```toml
[hspf]
uci = "{cache}/hspf/standard/TEST10GW.UCI"
outlets = {5 = "outfall:creek"}
recharge = "modflow6"             # IGWI onto MODFLOW 6's cells, in place of deep; every PERLND's DEEPFR is 1

[modflow6]
builder = "aquifer:build"

[recharge]
package = "rch"
map = "all:1"                     # pervious segment -> cells, scaled to the segments' areas: it places, never adds

[exchange]                        # the creek to and from reach 5, the next day
package = "riv"
map = "maps/riv_links.csv"
links = {"5" = {gain = "hspf:5", loss = "hspf:5:2"}}   # reach 5's inflow entry and its exit 2's demand
```

An `hspf:` route is a reach's inflow, `hspf:<reach>` (the one EXT SOURCES entry from a WDM file into its IVOL,
which hspf-bmi sets), or a demand exit's, `hspf:<reach>:<exit>` (an exit with its ODGTFG, whose OUTDGT hspf-bmi
sets). The UCI declares both, as its modeller would; the slot reads them only where a route uses them, and refuses
any other: a study's own point source or withdrawal becomes a Basin Ledger user (choice 7), so nothing goes in or out
of HSPF unbooked. A user drawing from a demand exit is held to the share it gave, as on HEC-HMS's diversions, and
returns what it got, less what it consumed, the next day (`tests/test_hspf_users.py`).

## The day and HSPF's steps

The slot updates hspf-bmi once a day with `fluxes = "update"` (hspf-bmi 0.6.0, request 3): each flux is its mean over
the day's steps (the ingroup's INDELT), added up in 64-bit as HSPF takes them. The run's day is exactly HSPF's steps
in it. HSPF's outputs don't change with the pauses: hspf-bmi checked hourly and daily windows on RESPEC's standard
tests (its docs/feasibility.md), and the slot's TEST10 files are its unbroken run's to the byte (As built).

One exception: HSPF's IHM evapotranspiration option (a PERLND with VLE 2 or 3) keeps a saved local, `LZRAT`, outside
HSPF's state, which windows shorter than a day change (hspf-bmi's docs/feasibility.md). hspf-bmi stops HSPF at each
step to add its fluxes up, so it refuses such a UCI on a step shorter than a day, and the slot does before HSPF starts.

## The forcing

Basin Ledger's rule is one forcing per study (`one-forcing-per-study`): every model reads the run's `[forcing]`. HSPF
reads its met series (PREC, PETINP or EVAP, ATEM, WIND, SOLR, DEWP, CLDC) from WDM files through EXT SOURCES, as the
study built them. Where the run has a `[forcing]`, the slot writes them (built Dec 28, choice 1; `coupling/hspf_met.py`):

```toml
[forcing]
basin = "weather/basin_hourly.csv"    # precipitation, temperature, humidity, wind, shortwave, cloud, potential_et

[hspf]
uci = "hspf/basin.uci"
outlets = {5 = "outfall:creek"}
met_file = "WDM2"                     # the UCI's WDM file (its FILES block) the slot writes, whole
met = {11 = "forcing:basin", 12 = {file = "weather/et.csv", column = "basin"}}   # each dataset the UCI reads from it
```

- **What goes in.** The UCI's own EXT SOURCES entries say which segments and reaches read each dataset, as what (PREC;
  PETINP and POTEV; GATMP and AIRTMP; DTMPG and DEWTMP; WINMOV and WIND; SOLRAD; CLOUD) and in which units (METR or
  ENGL), so `met` only names each dataset's place. The dewpoint comes from the place's temperature and humidity.
  Potential ET is the place's hourly `potential_et` column, or a daily reference ET CSV, as HEC-HMS's `et` takes, which
  the entry's `DIV` divides over the day.
- **Where.** HSPF runs on a copy of the UCI's folder (`<run>/hspf/model`) with the file written into it by RESPEC's own
  WDM library (hspf-bmi 0.6.0). The study's folder and UCI are left as they were. To run the UCI outside Basin Ledger on
  the same weather, copy the file beside it.
- **One forcing.** With `met`, every weather input the UCI reads comes from the file, and the file holds nothing else.
  A segment's factors on an input sum to 1: one dataset, or gages weighted. Potential ET takes any factor, a pan or
  cover coefficient. A rain adjusted for elevation, say, is a `[forcing]` place of its own.
- **The check.** Every day the slot holds the total (or mean) each segment and reach read, as hspf-bmi reports it
  (request 5), to the forcing's within 0.2% or 0.025 degC [A], and stops the run on a day that isn't. A wrong
  transformation in the UCI (`SAME` on a daily total, which gives it to every step) is caught on its first day. The one input
  it can't check is the cloud cover the land's snow reads, which HSPF doesn't keep.
- **HSPF's own conversions** are why the check isn't exact. Its time series catalog takes a millimetre as 0.0394 in, so
  metric rain and PET go in 0.08% high; a reach takes degF to degC at 0.555 (0.1%); and a segment takes degC to degF as
  1.8 (T + 17.8), 0.022 degC warm. A dataset in the UCI's own unit system (ENGL in an English model) avoids the land's.
- **Coverage.** HSPF runs on to the UCI's END after the run's last day, so the forcing reaches END or is refused.
- **Restarting.** HSPF repeats the saved run from START on a restart, so the saved state keeps the weather file, and a
  restart whose forcing gives other series is refused.

Without `met` HSPF runs on the UCI's own series, the only weather in the run (MODFLOW 6 beside it reads none), as "a
model alone may keep its own inputs as the run's forcing" (`components-and-links.md`, Round C); a `[forcing]` section
beside it is then refused.

## How the slot books HSPF's water

Every day, in m3 (each segment's depths times its area; each reach's volumes as they are):

- **Each segment's column.** PERLND: canopy, surface, upper zone, interflow, lower zone and active groundwater stores
  change by SUPY (rain, and snowmelt where SNOW is on) less PERO (surface runoff, interflow and baseflow), IGWI and
  TAET. IMPLND: retention and surface storage change by SUPY less SURO and IMPEV. A segment's area is the sum of its
  SCHEMATIC lines' area factors (acres or hectares, by its unit system). `hspf:land:supply = outflow + et + deep +
  store_change`, and each segment's own residual within its bound (`hspf:land:excess` held to zero).
- **The mass-links.** A SCHEMATIC line passes its segment's water members (PERO, or SURO, IFWO and AGWO; IMPLND's
  SURO) times its area and its MASS-LINK factor. The factor converts units (inches times acres times 1/12 is
  acre-feet; mm times hectares times 1e-5 is Mm3), and HSPF reads it as a 4-byte real: 0.0833333 passes 0.99999958 of
  the water. What the factors lose is booked (`hspf:links:lost`); a factor more than 1e-5 [A] from a conversion is
  refused, since the rest would leave unbooked.
- **Each reach.** Its volume changes by its inflow (IVOL) and the rain on it (PRSUPY), less its evaporation (VOLEV) and
  its outflow (ROVOL). `hspf:reaches:in = outflow + evaporation + volume_change`, each reach within its bound.
- **The links between them.** What the reaches took in is what the land's lines gave and the reaches upstream passed:
  `hspf:reaches:inflow = links:from_land + links:from_reaches`, each group of reaches within its bound. A reach whose
  exits go to several reaches puts those reaches in one group, since hspf-bmi reports a reach's whole outflow, not each
  exit's (TEST10's pond, reach 1: exit 1 to reach 2 and exit 2 to reach 3).
- **The whole of HSPF.** `hspf:in` (the land's supply and the reaches' rain) = land ET + reach evaporation + deep +
  the outlets + the change in land and reach storage + what the factors lost.
- **Out of HSPF.** Each outlet's day of outflow onto its route (`hspf:outlet:<reach>`, then the route's
  requested and delivered); IGWI onto `deep`. Series `flow:hspf:<reach>`: the day's mean outflow, m3 s-1.

**Rounding.** HSPF keeps its stores and fluxes as 4-byte reals, which round by at most 2^-24 of themselves. Each
balance's bound sums, over the day's steps, 2^-22 of the land's stores and water and 2^-21 of a reach's volume and
water [A] (hspf-bmi measured a reach's step to 7e-8 of its terms). A store's value at each step inside the day isn't
read; it is at most the day's start plus all that came in, and at most the day's end plus all that left, so the bound
takes the lesser of the two at every step. Measured worst shares of those bounds on TEST10 are
in As built.

**The reach outflow.** In hspf-bmi 0.1.x, `channel_exit_water_x-section__volume_flow_rate` was HSPF's RO, the
outflow rate at the step's end, which doesn't close a reach's balance, and the slot took each step's outflow as what
the reach's balance left. hspf-bmi 0.2.0 made it ROVOL over the step, a mean like every other flux, and named RO
`channel_exit_water_x-section__step-end_volume_flow_rate`. The slot needs a later hspf-bmi than that, so a reach's
outflow is always ROVOL: each reach's balance is a check on HSPF's own terms, and the links check what passed from a
reach against what the reaches below it took in.

## The links to MODFLOW 6

Each link below names the variables it exchanges, how it conserves water and which way it moves the targets. The
paper checks are for a basin like the studies': a shallow aquifer with streams that mostly gain.

### Link 1. Recharge: HSPF's percolation onto MODFLOW 6's cells (built)

HSPF's water leaving the soil for groundwater is GWI (from the lower zone's percolation and the infiltration split),
split by DEEPFR into IGWI (inactive groundwater, which leaves HSPF) and AGWI (active groundwater, the AGWS store,
whose outflow AGWO is HSPF's baseflow and whose ET is AGWET).

- *Variables:* IGWI per PERLND (`groundwater_layer~inactive_water~incoming__volume_flux`, m s-1, reported by
  hspf-bmi) to MODFLOW 6's RCH (or UZF) on each segment's cells by area share, as HEC-HMS's recharge goes through
  `[recharge] map` (`mf6-beside-hec.md`).
- *Conserves:* IGWI times each segment's area is `hspf:land:deep`, already booked; the map, scaled to the segments'
  areas, puts that volume on the cells (`recharge:sent`); RCH takes it in (`recharge:received`). Paired every day.
- *Direction:* heads rise under the segments. If the segment's percolation all becomes IGWI (DEEPFR = 1), AGWS empties,
  so HSPF's baseflow AGWO and AGWET go to zero: without link 2, streamflow falls by the baseflow (low flows far too
  low) and heads rise by what AGWET took. With link 2 the baseflow comes back from MODFLOW 6 with the aquifer's timing
  (slower recession, flatter low flows).

### Link 2. The stream exchange: MODFLOW 6's gain and loss into HSPF's reaches (built)

- *Variables:* MODFLOW 6's RIV flow per entry under a reach (m3 per day), summed by reach. The stage each RIV entry
  sees is the river package's input (`stage = "fixed"`, the default) or, with `stage = "hspf"` and `bed_thickness`
  on the link, the entry's RBOT plus the bed's thickness [A] plus HSPF's reach depth at the day's end
  (`channel_water__depth`, m), set before MODFLOW 6's day. HSPF computes the depth where the reach's AUX1FG is 1, and
  the slot refuses the link otherwise. Into HSPF: a gain as the reach's inflow, a loss as its withdrawal.
- *Conserves:* as the HEC links do (`mf6-beside-hec.md`): today's exchange is due on the reach tomorrow; what the
  reach can't give (a loss above its volume) is owed and carried; over the run MODFLOW 6's exchange = what HSPF took or
  gave + what is in transit, held by the run's last-day check (`check_link`). hspf-bmi sets a reach inflow since
  0.2.0 and a demand exit's OUTDGT since 0.4.0 (request 4), each where the UCI declares it: an EXT SOURCES entry from a
  WDM file into the reach's IVOL, an exit with its ODGTFG. Without them the only way is setting the reach's volume
  (`channel_water__volume`, settable): booked exactly, but the water appears all at once at the step it is set.
- *Direction:* a gaining reach's low flows rise and the heads under it fall toward the stage; a losing reach's flow
  falls and the heads under it rise. With link 1 at DEEPFR = 1, link 2 is where all of the basin's baseflow comes from.

### Link 3. The head back into HSPF's land

A shallow water table makes ET from groundwater and saturates soils. HSPF's settable stores are PERLND's SURS, UZS,
IFWS, LZS and AGWS, and IMPLND's RETS and SURS.

- *Variables, options:* (a) none: MODFLOW 6's EVT (or UZF's ET) takes groundwater ET where the water table is shallow;
  (b) AGWS set from MODFLOW 6's head (depth to water times a specific yield [A]), so HSPF's baseflow and AGWET follow
  the aquifer; (c) the IHM way: HSPF's lower-zone ET from the depth to the water table. The Integrated Hydrologic Model
  (IHM) of Tampa Bay Water and the Southwest Florida Water Management District coupled HSPF to MODFLOW, and HSPF's
  IHM evapotranspiration option (VLE 2 and 3) is named for it; it is the prior art to read before deciding. hspf-bmi
  exposes no depth-to-water input for it (request 10); (d) MODFLOW 6's groundwater discharge at the land surface (a
  drain at the surface, or UZF's rejected and seeping water) put on the segment as a lateral inflow (SURLI, or UZLI
  for water into the soil), settable since hspf-bmi 0.5.0 where the UCI declares the entry, so it runs off through
  HSPF's own surface processes.
- *Conserves:* (a) nothing crosses; (b) and (c) set or change HSPF's water outside HSPF's own fluxes, so each set is a
  booked source or sink that must pair with MODFLOW 6's own (a set AGWS rise must be water the aquifer gave up);
  (d) is HSPF's own input, booked as what the segment took (hspf-bmi reports each lateral inflow as HSPF read it),
  paired with what MODFLOW 6 discharged, owed and carried as the stream exchange is.
- *Direction:* (b) and (c) raise ET where the water table is shallow, so streamflow and heads both fall there; (d)
  raises quick flow where the water table meets the surface and lowers the heads there.

### Link 4. Users on HSPF's reaches (built)

- *Variables:* a withdrawal as an HSPF demand exit (an exit with ODGTFG and its OUTDGT series, HSPF's own way to
  withdraw from a reach, limited by HSPF to what the reach holds) whose demand Basin Ledger sets daily; a return as a
  reach inflow. Both are hspf-bmi inputs (request 4: inflows since 0.2.0, demands since 0.4.0), each where the UCI
  declares it.
- *Conserves:* the demand exit's outflow (OVOL of that exit, `channel_water__diversion_volume_flow_rate` since
  hspf-bmi 0.4.0) is what the user received; the shortfall is
  HSPF's limit. A return set as inflow is what the reach took.
- *Direction:* a withdrawal lowers flow below the intake and, through link 2, raises the loss to the aquifer there; a
  return raises flow below it.

## Choices

Proposed as decisions on Dec 24 and made on Dec 26 as recommended, after Andrew's rules for the slot: count nothing
twice; the wrapper makes sense alone and stays HSPF's; the coupling goes through the wrapper's inputs and outputs.
Each stays open to a study that shows another is better.

**1. The forcing.** HSPF reads its met series from WDM files. *Options:* (a) a staging tool writes the study's WDM from
the run's `[forcing]` (the forcing's hourly rain and PET into PREC and PETINP), and the slot checks each step that HSPF
read the forcing (hspf-bmi reports its EXTNL inputs since 0.6.0, request 5); (b) the slot sets HSPF's met inputs through
hspf-bmi each step (request 5, settable). *Chosen:* (a), built Dec 28 (The forcing): the UCI stays the study's own and runs unchanged
outside Basin Ledger, and the check holds the rule. The slot writes the file itself at the run's start, rather than a
tool before it, so it can't be left behind when the forcing changes, and checks each day's total, which is what the
slot reads of HSPF since choice 6. Until a study has a `[forcing]`, a run where HSPF is the only model
reading weather keeps HSPF's own series as the run's forcing, as HSPF alone does: MODFLOW 6 beside it reads no
weather (its recharge is HSPF's, its ET rates its own input).

**2. HSPF's reaches route, or SFR does.** *Chosen:* HSPF's RCHRES keeps routing, with MODFLOW 6's RIV under the
reaches (link 2). The calibrated FTABLEs, ponds and reservoirs (TEST10's pond with two exits) stay as the study built
them, and one owner per water body holds. *Alternative:* HSPF as the land only, RCHRES off, its segments' outflow into
SFR's reaches as runoff. Possible with hspf-bmi as it is (PERO and SURO are reported), but it replaces HSPF's routing
with SFR's and drops the reservoirs. The alternative is worth it only where the study's question is the exchange along
long reaches and HSPF's FTABLEs are rough.

**3. Which HSPF flux becomes MODFLOW 6's recharge.** *Options:* (a) IGWI, with the study's DEEPFR set to 1 so all
percolation to groundwater leaves HSPF (AGWS empty, AGWO and AGWET zero); (b) AGWI, AGWS kept as a pass-through and
AGWO held near zero (HEC-HMS's layer 2 in `mf6-beside-hec.md`, decision 2); (c) GWI, both. *Chosen:* (a): IGWI is
already reported and booked (`hspf:land:deep`), DEEPFR = 1 is a one-number change the study can see in its UCI, and
nothing double counts baseflow. The slot refuses a pervious segment with DEEPFR below 1 when its IGWI goes to
MODFLOW 6, since its AGWO would be baseflow beside MODFLOW 6's. The costs: AGWET, HSPF's ET from groundwater, is
gone, and must come from MODFLOW 6's EVT (choice 5); and a UCI calibrated with HSPF's own baseflow is no longer
calibrated once MODFLOW 6 carries it, so the coupled model is calibrated again
(`calibrate-jointly-not-standalone`). (b) would use AGWI, reported since hspf-bmi 0.5.0 (request 2), and a held
baseflow.

**4. How MODFLOW 6's exchange enters HSPF's reaches.** *Options:* (a) a reach inflow and a reach withdrawal input in
hspf-bmi (request 4), set each step from yesterday's exchange; (b) setting the reach's volume at the day's start, with
the change booked. *Chosen:* (a). (b) conserves but puts a day of water in at once, which HSPF's FTABLE then
releases as a pulse, and on a losing reach it can't take more than the volume. hspf-bmi 0.4.0 has both inputs
(request 4), each where the UCI declares it.

**5. Groundwater ET and the head back into HSPF.** *Chosen:* link 3 (a) first: no head into HSPF, MODFLOW 6's EVT
takes groundwater ET under riparian cells. Then judge from the study's low flows and heads whether (c) or (d) is
needed. Setting HSPF's stores from MODFLOW 6's head (b) has no physical mapping to defend.

**6. The daily step.** *Options:* (a) pause HSPF every INDELT and add the day up in the slot; (b) hspf-bmi reports
fluxes over the update, and the slot updates it once a day (request 3). *Chosen:* (b), built Dec 28 on hspf-bmi 0.6.0,
for speed; (a) until then. IHM models stay refused on a step shorter than a day: hspf-bmi still stops HSPF at each step
to add it up.

**7. Users on HSPF's reaches.** *Chosen:* withdrawals through an HSPF demand exit (HSPF limits it to what the
reach holds, as HEC-RAS's withdrawal limit does for RAS), returns through a reach inflow. hspf-bmi 0.4.0 has both
inputs (request 4) and what a demand exit took (request 1); each needs the UCI to declare it (an exit with its ODGTFG,
an EXT SOURCES entry into the reach's IVOL). The study's own UCI point sources and irrigation (EXT SOURCES into IVOL,
HYDR-IRRIG) become Basin Ledger users or replayed reported users, so every existing user is one of Basin Ledger's and
none is counted twice.

**8. HSPF beside SWAT+ or HEC-HMS.** *Chosen:* not yet. When a study needs it, an HSPF outlet goes onto the other
model's route (and back), one owner per water body.

**9. Saving and restarting.** hspf-bmi 0.3.0 saves and loads HSPF's state, and a loaded run writes the saved run's
files byte for byte (request 7). *Options:* (a) the slot saves and loads through it; (b) a restart replays HSPF from
START to the saved day with the values Basin Ledger set, recorded. *Chosen:* (a), built Dec 26: the slot saves
hspf-bmi's saved run and the reaches' inflow over the last day (the stores at the saved midnight are read again after
the load, word for word), and a restart loads them once the slot is set up. Three days unbroken and one day, saved,
then two more give the same ledger, series and summary, and HSPF's own files, byte for byte, alone and over MODFLOW 6
(`tests/test_hspf_restart.py`).

## Requests to hspf-bmi this would make

Listed in `docs/requests.md` under hspf-bmi, with the same numbers:

1. ROVOL over the step under `channel_exit_water_x-section__volume_flow_rate` (done in 0.2.0), and OVOL, each exit's
   outflow over the step, so a reach whose exits part between reaches and leaving the model is booked, and a demand
   exit's water is the user's (a demand exit's OVOL done in 0.4.0, as what the demand took; other exits' not yet).
2. AGWI, the inflow to active groundwater (and GWI), for choice 3's options (b) and (c) (done in 0.5.0, with
   PERLND's whole budget store by store; GWI is AGWI plus IGWI).
3. Fluxes summed over the update (or since a mark), so one pause a day adds up HSPF's steps (done in 0.6.0).
4. A reach inflow input (water added to IVOL each step) and a demand exit input (OUTDGT), for links 2 and 4 (inflows
   done in 0.2.0, demands in 0.4.0).
5. HSPF's met inputs (PREC, PETINP, ATEM) reported, and settable, for choice 1 (reported since 0.6.0; not settable: a
   WDM writer, also 0.6.0, gives them through HSPF's own files).
6. The snowpack's water (PACK) and its terms, so the land's supply splits rain from melt.
7. Save and load of HSPF's state (done in 0.3.0).
8. Irrigation: RCHRES's withdrawals (RIRWDL) and the land's application, for UCIs with HYDR-IRRIG.
9. Lateral inflows (SURLI, UZLI, IFWLI, LZLI, AGWLI) reported, for UCIs that put water on segments from EXT SOURCES or
   NETWORK (done in 0.5.0: reported, and settable where the UCI declares an entry from a WDM file, for link 3 (d)).
10. A depth-to-water input to HSPF's IHM evapotranspiration, for link 3 (c).

## As built (Dec 24, 2026)

On RESPEC's TEST10 (one pervious segment of 6,000 acres and one impervious of 3,000, five reaches with a pond of two
exits, snow on, DEEPFR 0.10, hourly, 1976, English units), staged by `examples/hspf/build.py`, run as `hspf_alone.toml`
(366 days), first with hspf-bmi 0.1.1 and again with hspf-bmi 0.4.0 (Dec 25), the slot adding up each of 8,784
pauses. The figures are 0.4.0's, with 0.1.1's where they differ. On hspf-bmi 0.6.0, updated once a day (Dec 28), every
volume in the ledger is the same to 4e-16 of its largest, but for the small differences of large volumes (what the
factors lose, say), which move by under 1e-10 m3; here and over MODFLOW 6. The bounds are 2 to 50% wider on average;
the land closes within 0.16 of its own and the reaches within 0.05.

- **HSPF's files.** Every file HSPF wrote in the run's copy (`test10.out`, `.ech`, `.d66`, `.p94`, `.p95`) is the one
  hspf-bmi's own unbroken run of the same UCI writes (initialized and finalized, no pause), byte for byte.
- **The land's columns** close each day within 0.17 of their bound (worst day 2.5 m3, on 2.5e7 m3 of supply in the
  year).
- **The reaches** close each day within 0.05 of their bound (worst day 0.11 m3). With 0.1.1, whose outflow was what
  the balance left, the reach pair was its definition (residual 2e-10 m3).
- **The links** close within 0.04 of their bound (worst day 0.08 m3; 4.4e-6 of the day's inflow at worst); 0.09 with
  0.1.1 (worst day 0.17 m3).
- **The whole of HSPF** closes within 0.14 of its bound (worst day 2.6 m3).
- **The year's water:** 2.48e7 m3 of supply on the land, 1.49e7 m3 of ET, 4.11e5 m3 to inactive groundwater, 1.08e7 m3
  out of reach 5, 7.9e4 m3 of rain on the reaches and 4.9e4 m3 evaporated from them; the MASS-LINK factors lost 4.5
  m3, 4.2e-7 of the land's outflow.
- **Against HSPF's own print.** PLTGEN 1 prints each day's mean of reaches 1 and 5's ROVOL in ft3 s-1 to 7 digits.
  Reach 5's day's mean is within 4.5e-7 of it (4.8e-7 with 0.1.1), and reach 1's, the pond, within 4.4e-7 (2.5e-4
  with 0.1.1, worst 0.1 m3 a day, its outflow then taken from its volume).
- **Speed.** The year runs in about 2.5 s on Andrew's Mac, against about 10 s with 0.1.1 under load: since hspf-bmi
  0.3.0 a read has HSPF write only the words it uses. hspf-bmi's unbroken run of it takes 0.2 s, so most of the
  slot's time was the 8,784 pauses. Updated once a day the year takes about two thirds of that, and over MODFLOW 6
  about three quarters (Dec 28, the two timed one after the other on a loaded machine).

Tests: `tests/test_hspf.py` (the config's and the UCI's refusals anywhere; the run with hspf-bmi's build, else
skipped).

## As built: MODFLOW 6 beside HSPF (Dec 26, 2026)

On TEST10GW (`examples/hspf/build.py`): TEST10 with DEEPFR 1 and no starting active groundwater, reach 5 given a
second exit whose demand is OUTDGT(2), and an EXT SOURCES entry into reach 5's IVOL with a factor of 0. It runs over a
synthetic two-layer aquifer of ten by ten cells covering the pervious segment's 6,000 acres, with a creek of ten RIV
entries at a fixed stage [A] (`examples/hspf/aquifer.py`), as `hspf_mf6.toml` (366 days, hourly HSPF, daily MODFLOW
6, hspf-bmi 0.5.0). With `stage = "hspf"` and a bed 1 m thick the creek's stage follows reach 5's depth, about 1 m
below the fixed 96 m, so the creek gains more (`tests/test_hspf_mf6.py`).

- **The day.** HSPF's day, then MODFLOW 6's. The day's IGWI is that day's recharge; the creek's exchange is due on
  reach 5 the next day, a gain through the inflow entry and a loss through the demand exit, each set as a rate over
  the day before HSPF's first step.
- **What each link books.** Each day HSPF's IGWI (`hspf:land:deep`) is what the map sent (`recharge:made`, to 1e-12)
  and what RCH took in (`recharge:received`). A route's gain is what HSPF added to the reach's IVOL: the links' pair
  includes it (`hspf:reaches:inflow = links:from_land + links:from_reaches + routes:in`, within its bound each day).
  A demand exit delivers what HSPF's OVOL for that exit was, at most what the reach could give; the rest is owed into
  the link's next due, as on HEC-HMS's links. What a reach passes on, to the reach below or its outlet's route, is
  its ROVOL less its demand exits' OVOL, and what those took leaves HSPF in its whole balance (`hspf:routes:out`).
- **The limit.** A link's water for the next day's loss is its reach's inflow today less its own gain [A], less what
  it owes, as on HEC-HMS's links. The demand exit takes what the reach holds at each step, so after a storm the day's
  inflow overstates the next day's water and part of the loss is owed; the owed water holds the next days' losses
  back.
- **A year, gaining** (the example, the water table above the creek): 2.48e7 m3 of supply on the land, 1.41e7 m3 of
  ET (1.49e7 m3 alone: AGWET is gone with DEEPFR 1, choice 3), 4.08e6 m3 of IGWI onto the aquifer, 2.06e6 m3 of
  baseflow from it into reach 5, 9.95e6 m3 out through the outlet (1.08e7 m3 alone). Nothing owed.
- **A year, losing** (the water table 1.5 m below the creek's stage, its bed 30 times as leaky): the creek gives the
  aquifer 5.21e5 m3 net. Reach 5 took in 1.45e5 m3 of gains and gave 6.58e5 m3 through its demand exit; 7.3e3 m3 is
  owed at the end. The limit lowered the creek's stage by at most 1.49 m. 7.39e6 m3 leaves through the outlet.
- **Speed.** About 11 s for the year on Andrew's Mac, against about 2.5 s for HSPF alone: MODFLOW 6's day and the
  exchange's limit.

Tests: `tests/test_hspf_mf6.py` (the config's and the slot's refusals; gaining and losing runs of 60 days).

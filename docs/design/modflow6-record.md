# MODFLOW 6 alone on a coupled run's record (built Dec 12, 2026)

Status: built Dec 12, 2026 (`src/basinledger/mf6_record.py`, tested in `tests/test_mf6_record.py`); not released.

Asked by the Rappahannock study (Dec 12, 2026). After a dozen tests its drought-low miss was cornered in the
aquifer's year-to-year memory, so Andrew approved a MODFLOW-only pre-calibration on a recorded coupled run as the
starting point for one joint round. That breaks the usual guideline (calibrate jointly, docs/calibration-guide.md),
so this note says plainly what a MODFLOW-only run holds fixed. The study's prototypes (`record_mf6.py`,
`mf6_alone.py`) reproduced its stage 5 coupled heads at 1,170 observation cells to 0.0000 m over 10 days, at about
1.2 s a day on 600,000 cells; this is that, general, in Basin Ledger. Model builds, calibration and results stay in
the study.

## What it does

A coupled run with

```toml
[modflow6_record]
record = "../../runs/mf6-record"   # a new or empty folder, or an earlier record (replaced)
precision = "float32"              # or "float64": the coupled run bit for bit
# chunk_days = 365                 # days per file; a replay may start on each file's first day
```

records what it feeds MODFLOW 6 each day. Then

```bash
uv run python -m basinledger mf6-alone runs/mf6-record --check              # the coupled run again, compared
uv run python -m basinledger mf6-alone runs/mf6-record --edit study.py:k --days 3650 --out runs/k-test
uv run python -m basinledger mf6-alone runs/mf6-record --weekly             # the surrogate
```

or from Python:

```python
from basinledger.mf6_record import run_alone, compare
run = run_alone("runs/mf6-record", edit=lambda ws: ..., on_day=None, days=None, start=0, weekly=False)
run.heads["GWF"], run.budget["gwf/riv"], run.obs["gwf.obs.head.csv"]["W1"], run.closure
```

runs MODFLOW 6 alone from it: no surface model, no users, no links.

## Recording

The recorder attaches to the run's `Modflow6` as soon as it starts (before anything else writes into it) and notes
every address Basin Ledger writes into libmf6's memory (`set_value`). Each day, after the solve has converged (so a
within-day callback's last word, such as the exchange's stage limit, is what is kept), it reads:

- every address a link wrote once the days began: recharge, wells, river stages and conductances, the soil link's
  drains, the riparian strips' ET, SFR's inflows and stages, a mover's values, transport's sources;
- every per-entry input of the simulation's standard boundary packages (RCH, RIV, DRN, GHB, CHD, WEL, EVT, and their
  auxiliary variables), whoever set them, so what the model's own files give (time series included) is there too,
  for the weekly means;
- each of those packages' entries: NBOUND and a CRC of NODELIST.

A value is kept only on a day it changed, at the record's precision (integers as they are). Each chunk of
`chunk_days` days is a compressed npz whose first day holds every variable, so a chunk stands on its own. Kept once:

| File | What |
|---|---|
| `workspace/` | the MODFLOW 6 simulation as the run built it (one-day steps, the run's own packages), outputs left out |
| `state_000000.npz` | the start state: every address a link wrote before the first day, each model's `X`, lakes' and multi-aquifer wells' state |
| `state_<day>.npz` | the heads (and lakes' and wells' state) at each chunk's first day, for a replay starting there |
| `inputs_<k>.npz` | the chunks: `<variable>@<day>` |
| `budget.csv` | the coupled run's budget each day, by `budget_row` (the replay's own, so the two compare column for column) |
| `reference/` | the coupled run's end heads and its observations' files |
| `manifest.json` | Basin Ledger's, modflowapi's, xmipy's, flopy's and numpy's versions; libmf6's file and SHA-256; the start date and days; the model's units; the precision; every variable with its dtype, shape, first day and source (`coupling`, `package` or `structure`); the days a link moved an input inside the solve (`moved_in_solve`); what a replay can't carry |

Values are kept as libmf6 holds them, in the model's own units: nothing is converted either way, so a model in feet
replays exactly as one in meters.

A run restarted from a saved state records afresh: its record starts on the restart's day, from the restart's heads
and the days left of the simulation. A run that stops early leaves a record of the days it ran (the manifest's
`days`, written at each chunk's end and at the close). A state written once the days began (a UZF restart's waves) is
named in the manifest and a replay refuses the record.
A run at MODFLOW 6's own steps (`[modflow6] steps = "own"`) isn't recorded (refused). A forward run (PEST++) and a
warm-up's cycles never record. A salt replay solves no flow, so `[modflow6_record]` there is refused.

## Running MODFLOW 6 alone

`run_alone` copies the workspace, lets `edit(ws)` change its files, opens it with Basin Ledger's own `Modflow6` (the
same library, units and daily steps), sets the start state, and each day: MODFLOW 6 prepares the day (reading its
period data as in the coupled run), every recorded input is set to its value that day, the entries of each recorded
package are checked against the record's, `on_day(mf6, day)` runs if given, and MODFLOW 6 solves. It returns the
heads at the end (m, per model), the budget of each day (m3: each package's net flow, each GWF-GWF exchange's, the
storage release, and the closure share, held within 1e-6 of the gross flow), each observations' file as columns, and
the workspace with MODFLOW 6's own outputs.

- **All or part of the days**: `days` from `start`, which is 0 or a chunk's first day. A start inside the record
  needs the state the record keeps there: heads, lakes and multi-aquifer wells. UZF's water, CSUB's compaction and
  transport models' concentrations aren't kept, so a replay of a simulation with them starts on day 0.
- **An edit** (`edit(ws)`): any change to the workspace's files: a conductivity, a storage, a drain's conductance in
  the model's own package, a package added. An edit that changes a recorded package's entries (a well moved, a river
  cell removed) is refused, naming the package and day: its recorded values belong to the entries recorded.
- **An input the coupling set each day comes from the record**, so an edit to its file has no effect. To change one
  (a riparian extinction depth, a recharge multiplier) use `on_day`, which runs after the record's values are set.

### What it can't carry

With the aquifer as recorded, MODFLOW 6 alone is the coupled run. With it changed, it is the change's effect on the
groundwater with the surface held as it was:

- a stream's flow and depth, and so the stage the exchange gives a river cell, are the coupled run's: more or less
  groundwater reaching a stream doesn't change its stage;
- SWAT+'s uptake of groundwater into the soil, and the riparian ET demand SWAT+ left unmet, are the coupled run's;
- users' demands capped by their supply, or cut by a drawdown rule, are what the coupled run pumped;
- the exchange's within-day stage limit is the coupled run's converged stages, set before the solve, not moved again.

So a pre-calibration on it is a starting point for a joint round, not a substitute.

## Faithfulness

`tests/test_mf6_record.py`, on the repository's synthetic examples, from float64 records:

- bit for bit (every day's heads, every budget column, every observation, the end heads) where the links set MODFLOW
  6's inputs before the solve: one-way recharge and wells (`basin.toml`), SFR (`sfr.toml`), UZF (`uzf.toml`), the
  groundwater without a surface model (`groundwater.toml`), the soil drain with the riparian strip (the soil link's
  column);
- where the exchange's stage limit moves stages inside the solve (`two_way.toml`, `nitrate.toml`): bit for bit until
  the first day it does (`moved_in_solve`), then within 1e-6 m and 1e-6 of the gross flow (seen: 1e-9 m). The coupled
  run iterated to its converged stages; the replay starts from them, and converges to the same solution within the
  solver's closure;
- from float32 (the default): heads within 1e-4 m and budgets within 1e-5 of the gross flow on `basin.toml`;
- a replay of part of the days, or from a chunk's first day, is those days of the coupled run bit for bit.

`basinledger mf6-alone RECORD --check` does the same comparison on any record.

## Weekly steps: a surrogate

`weekly=True` (`--weekly`): MODFLOW 6 takes 7-day steps inside each stress period (a period's remainder of 1 to 6 days
a period of its own, one step; package period blocks renumbered to match, so every period's data still start on their
day). Each step's inputs are the mean of the record's days in it, so every rate's volume over the step is the days'
exactly: recharge, pumping, ET demand, a stream's inflow (tested over every recorded variable, and by MODFLOW 6's own
recharge and well flows). An integer input takes the step's last day's value; a package's entries must not change
inside a step. Head-dependent flows (rivers, drains, ET) are solved on the week's mean stage, conductance and
surface, so **daily extremes are approximated, not reproduced**: a dry spell's lowest heads and a storm's peaks are
smoothed. The budget closes on every step. It is labelled as a surrogate wherever it is reported (`Mf6Run.label`,
the command line), and `--check` refuses to compare it with the coupled run.

## Cost

The record reads each watched variable once a day and keeps what changed; the study's prototype of the same measured
about 160 MB a simulated year at float32 on 600,000 cells and 49 variables, and 1.2 s a simulated day alone. The
record here adds each chunk's first day in full (about a day's values a year) and the coupled run's daily budget.

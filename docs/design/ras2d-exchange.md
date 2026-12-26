# MODFLOW 6's exchange with HEC-RAS's 2D flow areas (agreed Dec 22, 2026, asked by a study)

Status: agreed. Andrew asked for it ("We might as well do hec ras 2d communication with modflow", Dec 20, 2026,
for the Saline-Raisin study), chose L1 for decision 5 (Dec 20) and accepted decisions 1-4, 6 and 7 as built (Dec 22,
2026). It extends `mf6-beside-hec.md` (the exchange through HEC's routes,
decisions 1 and 4 to 8) from HEC-RAS's 1D reaches to its 2D flow areas. [A] marks an assumption.

## Why

`mf6-beside-hec.md` links MODFLOW 6's river entries to HEC-RAS 1D: the stage from a section's water surface, the
gain into a lateral, the loss out of a withdrawal lateral. A stream or floodplain HEC-RAS carries in a 2D flow area
has no laterals and no sections. hecras-bmi 0.10 already reports each 2D cell's water surface and depth and takes
each cell's rain. Two things were missing: a way to add water to a cell that isn't rain, and a way to take water out
of one.

## What a run looks like

```toml
[hecras]
plan = "{cache}/hec/ras/bald_eagle_2d/BaldEagleDamBrk.p06.tmp.hdf"
outlets = {}                               # a 2D area alone: no cross sections

[exchange]
package = "riv"
map = "maps/riv_mesh_links.csv"            # the link's river entries, as for any link
links = {creek = {gain = "ras:cells:creek", stage = "mesh", mesh = "maps/riv_mesh.csv"}}
limit = true
```

`maps/riv_mesh.csv` lists, for each of the link's river entries, the 2D cells over it and the area each shares with
the entry's cell (`object, layer, row, col, cell, area_m2`; `cell` as hecras-bmi names it, `<2D area>/<index>`).
`hec_exchange.mesh_overlay` writes it from the river cells' polygons and the mesh's (shapely, the `gis` extra);
the run reads only the CSV. `examples/hec/aquifer_2d.py` shows it for the example.

## The day

The order is the 1D link's: HEC-RAS runs the day, MODFLOW 6's river stages are set from HEC-RAS's surface at the
day's end, MODFLOW 6 solves, and what the aquifer gave the stream goes to HEC-RAS the next day.

## Decisions (agreed Dec 22, 2026)

1. **The stage: the area-weighted water surface of the wet 2D cells over each entry [A].** Each river entry's stage
   is the mean of the water surfaces at the day's end of the 2D cells over it, weighted by the area each shares with
   the entry, over the cells at least 1 mm deep (`MESH_WET_M` [A]), never below the entry's bottom. Where none is wet,
   the stage is the entry's bottom: a dry stream can gain and loses nothing. Same timing as 1D decision 7 (the day's
   end, not its mean). *Alternatives:* the deepest cell's surface (a channel cell under a coarse river cell); the
   day's mean surface (hecras-bmi would have to read every output time).

2. **The gain: water added to the link's 2D cells, carried on the plan's gridded rain.** hecras-bmi 0.11 adds an
   input, `model_grid_cell_water~added__volume_flow_rate` (m3 s-1 per cell), which it writes into the plan's gridded rain as
   extra depth over the cell's plan area (`Cells Surface Area`) at every stamp of the window, and reports what each
   cell was given as written (`model_grid_cell_water~added__time_integral_of_volume_flow_rate`). Basin Ledger books it on its own route,
   `ras:cells:<link>` (requested = delivered + rounding, as a lateral is), never as rain. Checked on the engine
   (Bald Eagle 2D, plan 06, 6 h, 2 m3/s on 20 cells): HEC-RAS's precipitation on those cells rose by the 864,000 m3
   given (largest difference per cell 7e-8 of it), nowhere else, and the 2D area's volume rose by that less what the
   cells' curve-number infiltration took (2,781.5 m3), matching HEC-RAS's own volume accounting to its precision.
   Single precision rounds each stamp: the bound is 2^-22 of the water written as the cells' rain over the day (their
   rain, which hecras-bmi 0.13 gives without the added water, plus the added water) plus 1e-6 m3 a cell; what HEC-RAS didn't take is owed and carried, as for a 1D lateral.
   *Alternatives:* an internal boundary line's inflow (none of the staged plans has an internal line, and it puts
   the water in at a line, not where the aquifer gives it); a storage area connected to the 2D area (a structure to
   add to the study's model).
   *What it needs:* a plan with gridded rain on the link's 2D area. A plan whose 2D rain is a precipitation
   hydrograph (FEMA's BLE models, Brushy Creek's among them) can't take a gain this way until hecras-bmi writes the
   hydrograph out as a gridded raster when it stages the plan (a hecras-bmi change, not built).

3. **No infiltration on a linked 2D area (refused).** HEC-RAS's infiltration takes from rain and added water alike,
   and doesn't say which, so part of the gain would leave the run unbooked (0.3% in the check above, on a wet day).
   hecras-bmi can't switch it off per cell, so a link's 2D area must have none; the example's plan has its
   infiltration taken out (`examples/hec/build.py`). *Alternative:* keep infiltration and book what it took on the
   link's cells beyond the plan's own as an estimate [A]. A precipitation hydrograph on the same area is refused too.

4. **How a link's gain is spread [A]: by the area its cells share with its river entries.** A link's gain is one
   number a day (as for 1D); it goes onto the link's cells in proportion to the area each shares with the link's
   entries, so the same depth over the overlap. *Alternative:* each entry's own exchange onto its own cells, which
   needs the exchange per entry, not per link (each entry its own link would do it, at the cost of more routes).

5. **The loss: L1, an internal boundary line per link (Andrew, Dec 20, 2026, after L2 failed its checks); built (hecras-bmi 0.12). A 2D link with no loss is still held to gaining.** Until one is
   built a 2D link has no `loss`: its water for the limit is zero, so MODFLOW 6's solve lowers its stages until it
   gains, and the limit must be on (`[exchange] limit = false` with a loss-less link is refused). When a loss lands,
   its water for the limit is the water on its cells (`hec_exchange.mesh_water`: each cell's depth times its plan
   area) less what it owes, as in 1D.

   What the engine does (L1 test, Dec 20, 2026, Bald Eagle 2D plan 03, 2 h windows, hecras-bmi 0.10.0 with its
   refusal of a negative flow on a 2D line lifted in memory): HEC-RAS 7.0.1 takes a negative flow on a 2D boundary
   line, but only as much as reaches the line's cells, step by step. Asked for -200 m3/s after 2 h at +500, it applied
   -200 at the first step, then the flow fell as the line's cells drained (-0.07 m3/s at the window's end); the area
   lost 96,700 m3 of the 1.44e6 asked, with no volume error and no negative depths. At -20 m3/s it took 24% of what
   was asked. hecras-bmi reported the flow as set (-200 m3/s, -1.44e6 m3), which is wrong for a flow the engine cuts:
   a negative flow on a 2D line needs the applied flow read back from RAS's output series for the line.

   - **L1: an internal boundary line per link (or per stretch), its negative flow the loss.** Needs hecras-bmi to
     allow negative flows on 2D lines and read back the applied flow; Basin Ledger books what wasn't applied as
     owed, like a lateral's shortfall. The water leaves at a line, from the cells along it, so the loss is
     concentrated there and limited by the inflow to those cells, not taken where the aquifer takes it. Each link
     needs an internal line in the study's geometry (RasGeomPreprocess on Linux, or RAS Mapper in the VM): a change
     to the study's model, and untested, since no staged model has an internal line.
   - **L2: infiltration on the link's cells as the sink.** hecras-bmi would set each linked cell's infiltration for
     the window (a constant rate, the link's loss over the cells' area, by the area they share with the link's
     entries, as the gain is spread), and HEC-RAS reports what each cell infiltrated, so the loss booked is what was
     taken, from where the aquifer takes it, capped by the water in each cell as the engine steps. Needs hecras-bmi to
     write HEC-RAS's infiltration layer per cell per window (its layout under `Geometry/2D Flow Areas/<area>/
     Infiltration` to be worked out and checked on the engine, the way the gridded rain was, including that
     HEC-RAS infiltrates standing water in a cell and not only the rain falling on it), and decision 3 to
     become "the linked area's infiltration is the link's alone".

   **L2 checked on the engine (Dec 20, 2026): it fails.** Bald Eagle 2D plan 06 (gridded rain), 2 h windows,
   hecras-bmi `ras2d-cells`, numbers from RAS's per-cell cumulative infiltration and Volume Accounting:

   - *Per-cell values between windows (check 1):* Deficit and Constant rates written into the plan between windows
     take effect at the next window. Raising 20 cells' rate from 0 to 0.5 in/hr took 198.6 m3 more in each later
     window, and the area's volume fell by the same amount (198.57 m3). Curve numbers written between windows are
     ignored: CN 98 on 20 dry cells in the rain changed nothing, matching to the last digit.
   - *Standing water (check 2): not infiltrated.* Each cell infiltrates the smaller of the rain falling on it and its
     rate, and nothing from the water standing on it. This holds for Deficit and Constant, Green-Ampt with saturated
     soil, and curve number. Channel cells 1.6-3.3 m deep at 0.5 in/hr (12.7 mm/hr) took exactly their rain each
     window: 3.42, 3.43 and 3.64 mm. At 2 in/hr they took the same, at 0.0072 mm of rain they took 0.0072 mm, and with
     rain set to zero they took 0. A rate of 100 in/hr on 2 m of water with no rain took 0.
   - The rest, for the record: a plan's infiltration can be switched to Deficit and Constant by writing its HDF
     (check 3). A cell's take never exceeds its rain, so depths stay non-negative and Volume Accounting's error is the
     control's (check 4). 50% impervious halves the take (check 5). A restart with changed rates matches the unbroken
     run bit for bit (check 6).

   So L2 can't take water from a wet channel, and a losing stretch is wet. Writing extra rain for the cell to
   infiltrate would be a workaround: the water the aquifer takes would be water the link adds, not water from the
   stretch. One lead remains unchecked. The engine holds an `INFILTRATE_SURFACE_WATER` card in its curve-number
   reader, which is not read from the plan HDF as far as its strings show. Whether RAS Mapper exposes it would need
   the Parallels VM.

   **The lead, checked (Dec 20, 2026): it fails too.** RAS Mapper doesn't show the setting (its only curve-number
   option is "SCS Initial Reset Time"), and neither the plan HDF nor the `.p##` holds it. The engine reads it from a
   hydrology card file named in the `.b##`'s `Extra Commands` block (`Extra Commands` / `       1` / `CARD_FILE` /
   `'cards.txt'`, the file in the run folder). The card file holds `HYDROLOGY_REGION_BEGIN`, `NAME <2D area>`,
   `<DEFICIT_CONSTANT|CURVE_NUMBER|GREEN_AMPT>_BEGIN`, `INFILTRATE_SURFACE_WATER ON`, `END` and `END`. It is read
   after the plan HDF, and cards it omits keep the HDF's values. All three methods take the card. hecras-bmi could
   write it: its per-window `.b06` keeps the block.

   With the card on, RAS *reports* infiltration from standing water at the cell's rate, with no rain: 25.4 mm per
   2 h at 0.5 in/hr, 101.6 mm at 2 in/hr, Green-Ampt the same, and curve number at its 0.12 in/hr minimum after the
   first window. But **none of that water leaves the cells.** Each cell's depth, the area's volume and Volume
   Accounting (Precip Excess 264.539 acre-ft, Vol Ending 1,244.06 acre-ft, Error -0.051 acre-ft) match the run
   without the card to every digit. The extra 1.1e6 m3 reported over four windows has no matching volume change.
   Cells at 100 in/hr report 5,080 mm a window from about 2 m of water, with no cap. The card changes the hydrology
   module's bookkeeping, not the 2D solver's water. Restarts still match bit for bit.

   *Decided (Andrew, Dec 20, 2026):* L1. L2 is closed for HEC-RAS 7.0.1. L1 takes the
   water from the stretch's own cells, through the line, and the engine caps the take by what reaches the line. Its
   costs are an internal line per link in the study's geometry and hecras-bmi reading back the applied flow.

   **L1 checked on an internal line (Dec 20, 2026).** An internal flow line `L1 Link` was added to Bald Eagle 2D
   plan 06's geometry text (`.g09`) with a zero flow hydrograph in its `.u03`, and Windows HEC-RAS 7.0.1 built it
   (`hecras-bmi-stage build`): the plan HDF lists it as `Internal`, with its cells and their stations
   (`Geometry/Boundary Condition Lines/Internal Cells`), and RAS's output gives its flow and its flow per cell. 2 h
   windows, hecras-bmi `ras2d-cells` with the refusal of a negative flow lifted in memory, from window 2:

   - *A line on one wet cell is exact.* A 150 ft line inside channel cell 17296 (1-2 m deep): at -5 and -50 m3/s
     the area's volume fell by exactly what was asked (36,000 and 360,000 m3 a window, against a run with the line
     at zero), Volume Accounting's error was the control's (-0.049, -0.084 acre-ft), no depth went negative, and the
     channel kept the cell wet (its depth fell from 1.55 to 1.0 m at -50 m3/s, then recovered). A restart after
     window 2 matched the unbroken run bit for bit.
   - *A line over a dry cell books water it doesn't take.* A 707 ft line across the channel lies on three cells (the
     channel cell and a bank cell each side). RAS splits the line's flow over its cells by length, wet or dry, reports
     the whole flow as applied and books it as outflow; what a dry cell couldn't give goes into Volume Accounting's
     error. At -5 m3/s the bank cell that stayed dry had 1.25 m3/s, 9,000 m3, booked over window 2; the area lost
     26,681 m3 of the 36,000 asked, and the error rose by 9,258 m3. At -50 m3/s it lost 224,417 of 360,000 m3 and
     the error was 110 acre-ft. Unlike an external line (above), an internal line's reported flow isn't cut, so
     reading it back doesn't find the shortfall.

   So L1 holds with two rules: a link's line lies only on cells that stay wet (channel cells: one cell, or a short
   run of channel cells along the stretch), and hecras-bmi checks each line cell's depth through the window and
   refuses or flags a window in which a line cell with a share went dry, since RAS's own numbers then overstate the
   loss. The water a line can take is not the water on its cells (cell 17296 held about 9,000 m3 and gave 360,000
   m3 in 2 h): the channel keeps it full, so the limit is the stretch's flow, as for a 1D lateral.

   **As built (Dec 20, 2026).** A 2D link's `loss = "ras:<name>"` names, through `[hecras] boundaries`, an internal
   line of its 2D area lying on the link's own cells (refused otherwise, and on an outer line). Each day's loss is
   asked of the line the next day as a negative flow, constant over the day, as on a withdrawal lateral: at most its
   limit, `max_share` (0.5 [A]) of yesterday's inflow to the line's cells from the rest of the area (hecras-bmi's
   `internal-line_water~incoming__last-update_time_integral_of_volume_flow_rate`, from HEC-RAS's face flows), or that less `passby_m3s`; nothing on
   the first day [A]. hecras-bmi refuses a day that runs a line's cell dry (`DryLineError`, nothing advanced); the
   slot runs it again with the line's take halved, at most six times, then with none, and books the cut
   (`route:<loss>:dry_cut`) with the limited water, so the link owes it, as on 1D. The link's water for MODFLOW 6's
   limit is the line's cap for tomorrow less today's gain [A], less what it owes. A line is placed in the study's
   geometry (RAS Mapper, or hecras-bmi's `tools/internal_lines.py` with Windows HEC-RAS building its cells) across
   the stretch's channel, on cells that stay wet.

6. **What leaves a 2D area isn't routed.** A plan of 2D areas alone has no cross sections for `[hecras] outlets`,
   which may be empty for it (refused for a plan with cross sections). The water leaving through the area's boundary
   lines leaves the run, as `ras:reaches:remainder` already holds 2D storage and rain unchecked. Routing a 2D
   boundary line's outflow is a separate change.

7. **One link per 2D cell.** Two links may not share a cell: what the cell was given would be theirs together.

## Refused

A 2D link without gridded rain on its area, with infiltration or a precipitation hydrograph there, with a gain route
other than `ras:cells:<link>`, with a loss that isn't an internal line of its area on its own cells, with neither a loss
nor the limit, sharing a 2D cell with another link, or whose mesh map misses one of its river entries.

## As built: checked on the engine

`examples/hec/bald_eagle_2d_mf6.toml`: Bald Eagle 2D (plan 06, a dam break on Sep 9 and 10, 2018, its infiltration
taken out) over `aquifer_2d.py`'s synthetic aquifer, 26 river entries under 107 2D cells. `tests/test_ras2d_mf6.py`,
on HEC-RAS 7.0.1 with hecras-bmi 0.11 (unreleased; Basin Ledger's `hecras` extra moves to `hecras-bmi>=0.11` when
it is):

- **Gaining** (heads at 200 m, over the flood): day 1's gain, 141,098.48 m3, was added to the link's cells on day 2;
  single precision left 0.0003 m3, owed and carried; `route:ras:cells:creek:rounding_excess` zero; the link closes
  (residual 0).
- **The stage:** every entry at the area-weighted surface of the wet cells over it (all 107 wet in the flood),
  never below its bottom.
- **Losing, before the loss is built** (heads 3 m over the ground, under the flood's 179 to 197.6 m): the limit
  lowered the link's stages 4.7 and 10.3 m and held the loss to 4.6 m3 a day, owed.
- **Restart:** saved after day 1 with water due, restarted: the unbroken run's ledger and series, byte for byte.
- **Refused:** the plan with its curve-number infiltration (hecras-bmi's own `baldeagle-2d-rain`).
- **Speed:** about 4.3 min a simulated day (HEC-RAS's 18,066 cells at its own time step, 10-minute output) on the
  Mac under the Rappahannock calibration's load; MODFLOW 6's share is negligible. Brushy Creek's BLE model (403,801 cells, FEMA's, through hecras-bmi
  alone: its rain is a hydrograph, so it can be timed but can't take a gain, decision 2): one 6-hour window took
  811 s of HEC-RAS, about 54 min a simulated day on the same loaded Mac, 22 times the cells for 12 times the time.
  A study at that size runs a day an hour: a year's daily run is two weeks of one machine.

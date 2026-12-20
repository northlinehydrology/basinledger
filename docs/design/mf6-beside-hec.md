# MODFLOW 6 beside HEC-HMS and HEC-RAS (proposed Dec 18, 2026, asked by a study)

Status: proposed; the decisions below are Andrew's. This replaces decision 6 of `hec-slots.md` (HEC-HMS's recharge
one-way into MODFLOW 6, MODFLOW 6's leakage reported beside the rivers) with two-way coupling. [A] marks an
assumption.

## Why

The Saline-Raisin study (HEC-HMS on the land, HEC-RAS 1D with water temperature on the Saline River, PyPSA, AERMOD and
40 existing Water Ledger users) has no aquifer: every well user takes its water from the stream at its subbasin's
outlet, in full and at once [A], and HEC-HMS's two groundwater layers stand in for the aquifer. Basin Ledger refuses
`[modflow6]` beside `[hechms]`/`[hecras]`. The study's scope note (`saline-raisin-study/MF6_SCOPE.md`) asks for
MODFLOW 6 under HEC-HMS before calibration, which will step HEC-HMS and MODFLOW 6 together daily.

## What a run looks like

```toml
[hechms]
project = "hms/tifton_gw/tifton.hms"
run = "1970 simulation"
rain = {"Gage 38" = "forcing:tifton"}
outlets = {"Station I" = "outfall:creek"}
recharge = "modflow6"                     # HEC-HMS's aquifer recharge onto MODFLOW 6's cells (was offsite:)

[modflow6]
builder = "aquifer:build"
model = "gwf"

[recharge]
package = "rch"
map = "maps/subbasin_cells.csv"           # subbasin -> cells (area_m2), scaled to HEC-HMS's areas: it places, never adds
# [recharge.delay] tau_days = ...         # optional, as under SWAT+

[exchange]                                # the stream exchange, to HEC's routes
package = "riv"
map = "maps/riv_links.csv"                # each RIV entry's cell -> its link (object); a RAS link's rows also a section
links = {"74006" = {gain = "hms:Gw in", loss = "hms:Gw out"},
         butte   = {gain = "ras:gw_in", loss = "ras:gw_out", stage = "ras"}}

[[wells]]                                 # wells and returns to the ground, as in any run with MODFLOW 6
name = "town1"
package = "wel"
cell = [1, 12, 20]

[[users]]
name = "town"
withdrawal = "well:town1"                 # no longer the stream at the outlet
return = "hms:Plant"
```

## The day

The order stays (`components-and-links.md`, section 3): rules, users, systems, sites; HEC-HMS's day; HEC-RAS's day;
MODFLOW 6; outputs and checks. MODFLOW 6 comes after both HEC models, so:

- HEC-HMS's recharge for a day reaches MODFLOW 6 the same day.
- MODFLOW 6's stream exchange for a day reaches HEC-HMS and HEC-RAS the next day (as with SWAT+).
- HEC-RAS's water surface for a day sets MODFLOW 6's river stage the same day.
- Wells pump and `ground:` returns inject the same day (users run first).

## Which way each link moves the water, checked on paper

**Recharge (land to aquifer).** HEC-HMS's `AQUIFER RECHARGE` (layer 2's percolation out of the bottom, which leaves
HEC-HMS) times each subbasin's area is the day's volume out of HEC-HMS (`hms:recharge`, already booked). The map
scaled to the subbasins' areas puts exactly that volume on the cells (`recharge:sent`), and MODFLOW 6's recharge
package takes it in (`recharge:received`, paired). A subbasin of 49.9 km2 recharging 1 mm in a day: 49,900 m3 leaves
HEC-HMS, 49,900 m3 is set on its cells, 49,900 m3 is in RCH's budget. HEC-HMS's own remainder doesn't change: the
recharge was already a term of it. Sign: heads rise under the subbasin.

**The exchange (aquifer to and from the streams).** RIV's flow per entry is `cond (stage - max(head, rbot))`,
positive into the aquifer. Summed over a link's entries and reversed it is the link's flow to the stream
(`exchange:<link>:to_stream`). Tomorrow:

- a gain (head above stage, to_stream > 0) is requested on the link's `gain` route: an HEC-HMS source puts it in
  over the day, or a HEC-RAS lateral inflow does. The outlet below gets that much more water (HEC-HMS's routing, or
  RAS's reach, carries it on);
- a loss (stage above head, to_stream < 0) is requested on the link's `loss` route: an HEC-HMS specified-flow
  diversion with nowhere to divert to takes it, at most its inflow, or a HEC-RAS withdrawal lateral takes it, at most
  its limit. Whatever couldn't be taken is **owed**: MODFLOW 6 has the water already, so it is carried into the
  link's next day (`exchange:<link>:owed`), and the link's water for the next day's limit is that much less.

Paper case, one link: day 1 the river loses 1,000 m3 to the aquifer. Day 2 the diversion is asked 1,000 m3; its
inflow is 600 m3, so it takes 600 and 400 is owed. Day 2's solve sees 600 - 400 = 200 m3 available, so the limit
lowers the stage until the day's loss is at most 200. Day 3 is asked day 2's loss plus 400. Over the run MODFLOW 6's
exchange = what HEC applied + what is in transit (the last day's, less what is owed), held by the run's last-day
check as with SWAT+ (`Basin.check_link`).

**The stage on HEC-RAS's reach (stream to aquifer, through the stage).** A RAS link's RIV entries take their stage
from HEC-RAS's water surface at the section each row of the map names, that day. A higher river means more loss and
less gain. Never below the entry's river bottom: at the bottom the entry exchanges nothing it can't.

## Decisions for Andrew

**1. Configuration: `[exchange]` with `links`, not a new section.** The SWAT+ exchange's own section, its map file
(each RIV entry's cell to an `object`, here the link's name), its limit (`limit`, `limit_tolerance`,
`limit_warm_start`) and its end-of-run check (`owed_tolerance`, 1%) are reused, so the two couplings keep one
meaning. `links` names each link's two routes. *Proposed:* yes. Refused beside HEC (not built): SFR, drains, lakes,
`timing = "same_day"`, `[rivers]`, several groundwater models' streams.

**2. HEC-HMS's layer 2 is a pass-through; its baseflow held at zero.** Under MODFLOW 6 the aquifer's discharge to
the streams is the gain above; HEC-HMS's layer 2 baseflow would count it twice. Layer 1 stays as the fast path
(tile-like, days), its baseflow kept. The study sets layer 2 to pass its water through (its storage small, its
percolation large, its routing coefficient large: whether HEC-HMS 4.14 accepts a layer that passes everything through
is the study's test). Basin Ledger books layer 2's outflow every day (`hms:gw2:outflow`) and holds it, over the run,
to at most **1% [A] of HEC-HMS's recharge** (`[hechms] layer2_tolerance`), failing the run otherwise. hechms-bmi 0.4.0 reports the layer terms
(`OUTFLOW-GW-1/2`, `PERC-GW-1/2`; `PERC-GW-2` is AQUIFER RECHARGE value for value). HEC-HMS 4.14 accepts layer 2 as a
pass-through with no warning at its limits (percolation 19.68 in/hr, routing coefficient 10000 h; 100000 h is
refused) and about 1 in of storage: 99.997% leaves as recharge on Tifton, and the baseflow is about 3e-5 of the
layer's inflow, never exactly zero (hechms-bmi's notes, Dec 18, 2026). With an older hechms-bmi the account is booked
NaN and the run warns that layer 2 isn't checked. *Alternative:* held
to zero each day (atol); likely too strict for a linear reservoir that is never exactly empty.

**3. HEC-HMS's recharge reaches the water table the same day, unless `[recharge.delay]` is set.** HEC-HMS's soil
and groundwater layers already hold the water for days before it leaves; a second store would delay it twice.
*Proposed:* no delay by default; the delay store stays available (calibrated, booked, saved) if the study wants it.

**4. One exchange pair per HEC-HMS subbasin outlet, of its own.** The study adds a gage-driven source and a
specified-flow diversion (nothing to divert to) at each subbasin's outlet, as it adds them for users. Refused: a
route of a link that a user, a system, a site or another link also uses (the shortfall must be the link's alone);
the source upstream of its own diversion (the diversion's inflow would carry the link's own gain). *Proposed:* yes.

**5. A HEC-HMS link's water for the limit is its diversion's inflow that day.** That is the flow at the outlet before
the link's own loss and without its own gain (decision 4), so it is the SWAT+ limit's "flow without today's exchange";
less what the link owes. Tomorrow HEC-HMS caps the diversion at tomorrow's inflow, so a falling limb can still leave a
little owed, carried on. *Proposed:* yes.

**6. A HEC-RAS link: a gain lateral and a loss lateral on the same reach, the loss under RAS's withdrawal limit.**
One sign a lateral (RAS's own rule), so two laterals. The loss lateral is a withdrawal lateral like a user's, with
its `[hecras] limits` (default `max_share = 0.5` of yesterday's flow above [A]); MODFLOW 6's limit uses tomorrow's
cap (that share of today's flow above the loss's limiting section) less what is owed, and less the link's own gain
where the gain enters above that section (it would be counted as water the creek has). Gain and loss on different
reaches is refused. Nothing on RAS's first day (it has no yesterday) is no loss here: the first day's due is zero.
*Proposed:* yes, with the default share kept. The study may set `passby_m3s` or a larger share for these laterals.

**7. The RIV stage on RAS's reach: HEC-RAS's water surface at the day's end [A], per section.** The map's `section`
column gives each RIV entry's RAS cross section (`River/Reach/Station`, as `[hecras] outlets` names them). hecras-bmi
reports the end-of-update water surface; a daily mean would be better on a day of rising or falling water.
*Proposed:* the day's end, marked [A], and a request to hecras-bmi for the day's mean. Where HEC-HMS owns the stream,
the stage is fixed in the model's input [A] (lidar water surface, the study's).

**8. HEC-RAS's own groundwater interflow is refused on a reach MODFLOW 6 links to.** RAS's interflow is an aquifer
exchange of its own, against a fixed groundwater stage: beside MODFLOW 6's it counts the reach's exchange twice.
*Proposed:* refuse a run whose `[exchange]` links any RAS lateral while the plan reports any groundwater interflow;
the study turns them off. (Coupling MODFLOW 6's head into RAS's interflow is `hec-slots.md`'s later round.)

**9. Wells and returns to the ground beside the HEC slots work as in any run with MODFLOW 6.** `well:` routes,
`[[ground]]` returns (septic drain fields as WEL injections at the homes' cells), `HomeWellsBmi` with `points`. No
new code beyond lifting the refusal: the existing no-surface-model path already runs them. *Proposed:* yes.

**10. Saving and restarting** carry the links' due (what MODFLOW 6 gave or took today, owed included) and the limit's
last depths, as with SWAT+; the RAS stage needs nothing (it is read each day). Checked bit-identical against the
unbroken run with HEC-HMS and MODFLOW 6.

**11. The daily loop's speed.** Measured on the example and reported in "As built". The study's estimate
(MF6_SCOPE.md) is 3 to 5 s a simulated day, dominated by HEC-HMS's compute.

## As built: the daily loop's speed

`examples/hec/hms_mf6.toml`, 30 days (Tifton, one subbasin on the aquifer, a 10 x 10 two-layer MODFLOW 6 grid, the
exchange on), profiled on Andrew's Mac on Dec 18, 2026 while it ran PEST++ (load about 150 on 14 cores):

| | s per simulated day |
|---|---|
| The whole day | 2.33 |
| HEC-HMS (hechms-bmi 0.4.0) | 2.32: its compute 1.80, reading its results 0.45, writing its inputs 0.07 |
| MODFLOW 6's day with the exchange and recharge | 0.007 |
| Start-up (once) | 29 s |

HEC-HMS is the whole cost: it recomputes each day as its own window. MODFLOW 6's share grows with the study's grid
(the example's is 200 cells), not with HEC. An unloaded Mac should be faster; this is an upper figure for Tifton.

## As built: the HEC-RAS link on the engine

`examples/hec/saline_mf6.toml`: the Saline study's HEC-RAS plan 01 (flow only) over the synthetic aquifer, set under
the Campus-Maple reach, its exchange through plan 01's two zero-flow campus laterals (the loss lateral above the
gain's, so the gain is not in the loss's cap). Checked (tests/test_hec_mf6.py):

- A gaining river: each day's gain is in the gain lateral the next day. HEC-RAS rounds a lateral's flow (about 1e-3 m3
  a day), and that is owed and carried. MODFLOW 6's river entries sit at HEC-RAS's water surface at their sections.
- A losing river with the limit (about 0.25 m3/s above the loss lateral, so a cap near 11,000 m3 a day): the stages
  are lowered 1.6 to 1.7 m. On the first day the loss came out 4% over the next day's cap (447 m3), because the limit
  works at each converged outer iteration's heads and the day's last heads move it a little. That water was owed and
  taken the next day, and HEC-RAS never took past its cap. At the end of the run 0.01 m3 was still owed.
- Saved after a day with water owed and restarted: the unbroken run, byte for byte.

The day with HEC-RAS and MODFLOW 6 took about 4 s on the loaded Mac.

## Not built here

- MODFLOW 6's head under a RAS reach setting RAS's groundwater interflow (the later round of `hec-slots.md`).
- The exchange's water temperature into RAS (a gain at the aquifer's temperature): a gain lateral takes its
  boundary's own temperature where none is stated, as any routed water does [A].
- The exchange with SFR, drains, lakes, same-day timing or stage-with-today's-exchange beside HEC.

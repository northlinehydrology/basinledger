# Requests to other packages

Basin Ledger asks for changes to the packages it depends on, rather than working around them here. Each entry says
what, why, and how Basin Ledger copes until then. Written Nov 4, 2026.

## waterledger-models

1. **Declare pyyaml as a dependency (a bug in 3.9.0).** `waterledger_models/datacenter/bmi.py` imports `yaml`, but
   pyyaml isn't among the package's dependencies, so `from waterledger_models.datacenter.bmi import CoolingWaterBmi`
   fails in a clean environment. Until fixed, Basin Ledger's dev group installs pyyaml. *Status: fixed in 3.10.0
   (yaml is imported only when a YAML config file is read). Basin Ledger still installs pyyaml with `users`, since
   its examples give `CoolingWaterBmi` a YAML config and waterledger-models declares pyyaml only under its `bmi`
   extra.*
2. **A withdrawal limit input on every user component:** `water_user_water__withdrawal_volume_flux_limit` (m3 s-1;
   infinity means no limit). Curtailment and well drawdown rules set it before each day. `CoolingWaterBmi` should
   meet a limit the way a campus would: by running dry or with more assist, using more electricity. Its balance must
   still close, and the electricity must follow. Until then, rules can only be tested on the synthetic user.
   *Status (requests 2 to 5): released in waterledger-models 3.11.0 (Nov 6, 2026), which Basin Ledger 0.2.0
   requires; a study's rules case curtails a real `CoolingWaterBmi` campus. The design follows realistic
   operation:*
   - *The heat to remove is fixed, since the campus must hold its temperature. A limit caps the wet share of the heat
     rejected each step, and the heat balance is solved again.*
   - *Capped evaporative duty moves to dry coolers and chillers, at more electricity. A limit of 0 is dry mode.*
   - *Heat the installed dry and chiller capacity can't take is reported as heat not removed (IT load that would
     have to be shed), never dropped.*
   - *Energy and water balances close every hour.*
   - *Return load = intake concentration × withdrawal for cooling × (1 − drift's share of the dissolved mass). Drift's
     share is drift × circulation × (cycles − 1) / evaporation: about 1–16% across the model's ranges and 3–6% at central
     values, not the 0.1% first written here (drift is 0.005–0.02% of the circulating flow, but blowdown is small beside
     it). Evaporation carries no dissolved solids, so all of the intake's mass leaves in blowdown and drift; blowdown
     concentration is the intake's times the cycles of concentration (waterledger design 0006).*
   - *As built: towers plants, with no dry side, shed the load a limit leaves them and report it as heat not removed.
     Dry mode is `water_user__dry_mode_flag`. The component also reports `water_user_unreturned_water_<name>__mass_flux`
     (drift, leaks, scale), which with the return's mass adds to the intake's, and the common names as aliases
     (request 5).*
3. **A dry-mode input on `CoolingWaterBmi`**, for days a rule calls for no evaporative cooling. It may be the same
   mechanism as the limit, with a limit of zero for cooling water.
4. **Intake concentrations and return loads.** For quality balances, a user needs the concentration of what it takes
   in as an input, and should report the mass in its return. Inputs: `water_user_intake_water_<name>__mass_concentration`,
   in kg m-3. Outputs: `water_user_return_water_<name>__mass_flux`, in kg s-1. Dissolved solids, chloride and
   phosphorus come first. For cooling, blowdown carries the intake's mass, concentrated by the cycles of concentration.
   Return temperature (`water_user_return_water__temperature`, degC) is also needed, for heat.
5. **The common names, as aliases.** Basin Ledger maps any names by role in an example's config, so this is optional.
   Still, reporting `water_user_water__withdrawal_volume_flux` and the other common names alongside
   `data_center_cooling_water__*` would let every user model plug in with no mapping. Each new user model (mines,
   battery and EV plants, fabs, food processing, hydrogen) should report the roles in `docs/design.md`, Water users,
   and close the balance withdrawal + gain = consumption + return + change in storage every step.
6. **State functions** (`get_state`/`set_state`, after CSDMS bmi PR #112), for any user model that keeps state
   between steps (ponds, tailings), so scenarios can start from a shared warm-up.

## swatplus-bmi

*Status: in swatplus-bmi 0.2.0: request 2, channel depth (`channel_water__depth`), and request 4, a channel's groundwater exchange set directly (`channel_water__groundwater_exchange_volume_flow_rate`). Basin Ledger uses both. In swatplus-bmi 0.6.0: request 1, HRU percolation (`soil_water__percolation_volume_flux`), which Basin Ledger's `[recharge] source = "hru"` uses. In swatplus-bmi 0.11.0 (on its branch `lakes-irrigation`, not yet released): reservoirs (6) and HRU irrigation (7), which `[irrigation]` and the lakes use. In swatplus-bmi 0.14.0: the place-of-use fix (5) and the irrigation withdrawal reads (8), with a channel's irrigation taken out of the channel. Still to come: point source loads (3).*

1. **HRU percolation (recharge) per HRU**, for mapping recharge to cells by HRU area as Bailey et al. (2025) do. Today
   only aquifer recharge is exposed, and SWAT+'s aquifers are lumped per subbasin.
2. **Channel water depth (stage)**, for MODFLOW 6's river stage in the two-way exchange.
3. **Loads on point sources:** settable daily mass (and temperature, if SWAT+ 62 carries it) on recall objects, for
   users' outfall loads.
4. **Withdrawal from a channel by channel**, not only through water allocation objects defined in the project. The
   two-way exchange takes water from losing reaches. Today each such reach needs a water allocation place of use set
   up in the SWAT+ project.

5. **SWAT+ 62.0.1's water allocation reads a place of use's duty with the wrong indices (confirmed Nov 24, 2026).**
   `wallo_withdraw.f90` reads `pou(ipou)%pod(ipod)%duty`, where `ipou` is the place's position in its point of
   diversion's list and `ipod` is the point of diversion's number. The right entry is
   `pou(pou_num)%pod(pod_num)%duty`, which the routine computes a few lines later.
   - On any channel but the first, the read runs past the place of use's own list and withdraws 0 or a stray value.
     The Rappahannock study's intakes got nothing past the first channel, cha1031 included, which carried 2.8 m3/s.
   - On a shared channel, each place gets another's demand.

   The fix is four lines, tested on a scratch build. The write-up, its reproduction on Osu_1hru and the study's
   project, and the diff are with the swatplus-bmi hand-over. Basin Ledger's side, after the release: refuse places
   of use past the first channel on older swatplus-bmi, and add a two-channel test.

6. **Reservoirs (lakes), for coupling a model's lakes the way its streams are (Nov 14, 2026).** Per reservoir: its
   water level (stage, m) and volume after the day; its groundwater exchange set for the next day, positive into the
   reservoir, with a loss limited to what it holds and read back as what was exchanged (as request 4 does for
   channels); and its inflow, precipitation and evaporation for the day, read. Basin Ledger then sets MODFLOW 6's lake
   (LAK) from them each day and returns its exchange, with SWAT+'s reservoir owning the lake's water and quality
   (docs/design.md, "Extending an existing MODFLOW 6 model", lakes).
7. **HRU irrigation, for pumping it from MODFLOW 6's wells (Nov 14, 2026).** Per HRU: the irrigation SWAT+ applied
   the day just run (m3, the decision table's demand from an outside source, `irrig(j)%demand`), read. Basin Ledger
   then pumps the same volume that day from the MODFLOW 6 wells the study maps to that HRU, so the water is pumped
   once, from the model that owns groundwater, and lands on SWAT+'s fields (docs/design.md, "Large users and
   irrigation, MODFLOW first"). Optionally, the HRU's irrigation demand set from outside, for a study that keeps a
   model's own pumping and applies it to the fields.
8. **Irrigation from SWAT+'s channels and reservoirs, booked (Nov 24, 2026).** Read only, for the day just run:
   - by channel, `channel_water__irrigation_withdrawal_volume_flow_rate` (m3 s-1): the water SWAT+'s `irrigate`
     actions took from the channel's storage (actions.f90, case `cha`/`sdc`: `rto * ch_stor%flo`, 0 when the channel
     held too little);
   - by reservoir, `reservoir_water__irrigation_withdrawal_volume_flow_rate`, the same for case `res`;
   - by HRU, `land_irrigation_water__withdrawal_volume_flow_rate`: what the HRU's irrigation took from a SWAT+
     channel or reservoir.

   With request 7's irrigation that reached the soil and ran off, the HRU's application loss follows (it leaves SWAT+
   with no account). SWAT+ doesn't tag `irrig(j)%demand` with its source, so the patch adds the volume up where
   actions.f90 removes it, zeroed at the day's start like the other daily records. It is a diagnostic, with no
   change to what SWAT+ does. The aquifer case isn't needed, since Basin Ledger refuses it in two-way mode, and
   62.0.1 computes its delivery from the storage already reduced. Basin Ledger then books SWAT+'s own surface
   irrigation by source and closes the whole-basin balance (docs/design.md, "Irrigation from surface water").

9. **Irrigation applied to HRUs from outside SWAT+ (Nov 25, 2026; for the Virginia study's reported irrigators; done in swatplus-bmi 0.15.0, used by the `land:` route in Basin Ledger 0.18.0).**
   Settable, per HRU, for the coming day; swatplus-bmi adds them inside the HRU's day:
   - `land_irrigation_water__infiltration_volume_flow_rate` (m3 s-1): water onto the field that enters the soil.
     Its depth (mm = m3 / (area_ha x 10)) is added to `irrig(j)%applied` in hru_control.f90, after `mgt_operatn`
     (whose `irrigate` actions assign `irrig(j)%applied` with `=`), so a decision table's irrigation the same day
     adds rather than overwrites. It counts where SWAT+ counts irrigation: `hwb_d(j)%irr`, `hru(j)%irr_yr` and the
     0.14.0 read `land_irrigation_water__volume_flow_rate`;
   - `land_irrigation_water__runoff_volume_flow_rate` (m3 s-1): water onto the field that runs off, added to
     `irrig(j)%runoff` at the same place, before `surface` adds it to `surfq`;
   - `land_irrigation_water_nitrate-as-nitrogen__mass_flow_rate` and `land_irrigation_water_phosphorus~soluble__mass_flow_rate` (kg s-1): the
     water's nitrate and soluble P, added to the top layer (`soil1(j)%mn(1)%no3`, `soil1(j)%mp(1)%lab`) that day,
     before the soil routines. SWAT+ 62.0.1 adds upland irrigation's nitrate to no soil; only a paddy's
     (wetland_control.f90).

   Each, read after the day, gives what was added (zero for an HRU with no area), so Basin Ledger pairs what it set
   with what SWAT+ took. Each is zeroed after the day, saved and loaded with the state. With nothing set, SWAT+ is
   unchanged. Basin Ledger then applies a reported irrigator's withdrawal on its fields, the day after it is
   withdrawn (docs/design.md, Mass through the human-system routes, part 4).

10. **A channel's whole day, for its own books (Dec 6, 2026; Andrew: "It is paramount").** Basin Ledger closes each
    channel's day (docs/design.md, "SWAT+'s channels' own books"; `channels.py`):
    inflow + rain = outflow + evaporation + transmission loss + groundwater loss + outflow taken + diversions +
    irrigation + the gain in channel and floodplain storage. swatplus-bmi reports the inflow, outflow, channel
    storage, exchange, outflow taken and irrigation already, and its reads of the daily channel record give the rain
    (`channel_sd:precip`, m3: `ch_wat_d%precip`, which `sd_channel_sediment3` adds to the inflow after `ch_in_d` is
    set, and only on a day the channel has some inflow) and the evaporation (`channel_sd:evap`, m3). Three more, read
    only, per SWAT-deg channel in `channel_water__volume`'s order, for the day just done, zeroed at the day's start,
    saved and loaded with the state:
    - `channel_water__transmission_loss_volume_flow_rate` (m3 s-1): `ch_rtmusk`'s own `trans_loss` /86400 (in
      `ch_fp_wb%tl`), apart from what the exchange's loss and share take: `exch_channel` adds those to
      `ch_wat_d%seep` (`channel_sd:seep`), and with SWAT+'s gwflow on `ch_wat_d%seep` is 0 while `trans_loss` still
      leaves storage;
    - `channel_floodplain_water__volume` (m3): `fp_stor(ich)%flo` at the day's end (`channel_water__volume` is
      `ch_stor` only, so a reach over bankfull would show its floodplain's water as made or lost);
    - `channel_water__diversion_volume_flow_rate` (m3 s-1): what SWAT+'s water allocation took from the channel for
      its places of use, `ht2%flo` before `wallo_control` less after (`wallo_withdraw.f90`, case `cha`, takes it
      from the routed outflow), so the project's own `water_allocation` objects count as Basin Ledger's places of
      use do.

    Floodplain wetlands (`wet_stor`) aren't needed: SWAT+ 62.0.1's routing doesn't move water into or out of them.
    Until all three are there, Basin Ledger warns at start-up, naming what's missing, and keeps no channel books.
    *Dec 6: the session fixing the channels' first-fill water (swatplus-bmi branch `channel-dry-onset-balance`)
    asked that these be added on a branch from its own once it is committed, since it changes the exchange module's
    variable list, options and saved-state layout. (Its `object.prt` row of type `cha_fp` prints `ch_fp_wb`, the
    whole budget, but as a file, not a read.)*
    *Status: built Dec 6 on swatplus-bmi's branch `channel-books-reads` (off `channel-dry-onset-balance`; commits
    371cc44 and 422c390, not yet pushed or released): the three reads, patch 0007 around `wallo_control`, and the
    day's diversion saved last in `SWXSTATE-14`. On `Osu_1hru` with the floodplain wet 55 days and a place of use,
    every day closes to 6e-8 of its gross with either routing; with nothing set the exchange build is stock to the
    byte. Basin Ledger's suite passes on it, the coupled books test included (every day closes).*
    *Status (Dec 9): released in swatplus-bmi 0.23.0 (its PR 31, the same reads ported onto its saved-settings
    record), Basin Ledger's floor since the channel books reached main.*

A note for the swatplus-bmi docs: SWAT+ keeps one point of diversion per channel (`sd_ch%wallo_pod`), so several
places of use on one channel must share one `point_of_diver.wro` row listing them all. Separate rows for the same
channel leave all of them withdrawing nothing, with no error.

A second note for the swatplus-bmi docs: in print.prt, SWAT+ reads object rows by position unless `use_obj_labels` (the
second value under `csvout dbout cdfout`) is `y`. Osu_1hru's rows aren't in the order SWAT+ reads them, so turning on
one object's daily output by editing its row does nothing unless labels are on. swatplus-bmi's tests turn everything
on, which hides this. (An earlier version of this file reported daily outputs missing after an early stop. That was
this issue. A run stopped early writes its daily outputs in full.) *Done in 0.1.1:
`swatplus_bmi.project.set_print` turns labels on and edits rows by name, and Basin Ledger's tests use it.*

## hechms-bmi (asked Dec 10, 2026, by the HEC slots: docs/design/hec-slots.md)

1. **The land column's terms, so HEC-HMS's own balance closes each day in the ledger.** HEC-HMS 4.14 writes
   `OUTFLOW-GW-1`, `OUTFLOW-GW-2`, `PERC-GW-1` and `PERC-GW-2` for soil moisture accounting (Tifton), which
   hechms-bmi doesn't expose (0.2.0 added `EXCESS-CANOPY`, which closes the snowpack); and Tifton's run writes no `ET-SOIL`, though the wrapper maps
   it. With soil ET and the layers' flows, each subbasin's soil and groundwater layers close each day; with the water
   held in the transform and the baseflow reservoirs (or their inflows and outflows), the column closes whole. Until
   then the slot books the reported terms and the remainder (`hms:land:remainder`), not checked.
2. **Faster windows.** A day costs 6 to 11 s on Tifton (one subbasin), nearly all of it HEC-HMS starting a compute,
   and `initialize` about 100 s. Wanted: several days in one compute where nothing set changes between them (a run
   whose routes are scheduled ahead), and the probe at start-up made cheaper. Until then a coupled year is about an
   hour.
3. **A public helper for writing a gage's series** (the slot writes the run's forcing into each precipitation and
   air temperature gage
   with `engine.Engine.write` and `project.edit_file`, and would rather call one documented function, which would
   also handle a gage's `Variant` block of start and end times).

4. **Leave HEC-HMS's `Last Modified Date` and `Last Modified Time` lines out of a saved run's fingerprint** (asked
   Dec 12, 2026, by Basin Ledger 0.44.0's restart to a later end). HEC-HMS stamps the basin and met files with the
   time it last computed them, so two stagings of the same project (a spin-up each) differ only there, and
   `load_state` refuses the second. The Saline example copies its staged project and changes only the control's end.

## hecras-bmi (asked Dec 10, 2026, by the HEC slots)

1. **HEC-RAS's own volume accounting per window** (the plan HDF's summary of volume in, out and error), so RAS's own
   closure is booked each day as SWMM's continuity error is. Until then the reaches' change in storage is the
   remainder of what the boundaries, outlets, interflows and storage areas report (`ras:reaches:remainder`), not
   checked.
   *Status (Dec 12, 2026): partly, in hecras-bmi 0.6.0. With water temperature, the water quality engine's own water
   continuity summary (`wq_summary`) and its cells' volumes (`channel_water__volume`) are booked each day
   (`ras:wq:water:*`, Basin Ledger 0.41.0) and close within the summary's printed precision. That is the engine's
   water, not the hydraulics': HEC-RAS 7.0.1's engine takes each cell's length as its cross section's `ZSTRT` (below,
   11), so its volumes don't close `ras:reaches:remainder`. The hydraulics' own volume accounting is still wanted, and
   for runs without temperature too.*
2. **A flow boundary set as a series over a window**, not one value: HEC-HMS's hourly hydrograph at RAS's door for
   the same day (one-way inside the day), so a storm's peak reaches RAS (design note, decision 3).
3. **The reaches' downstream ends** (which cross sections leave the model), so the slot can check that every one has
   a route, as it checks HEC-HMS's outlets.
4. **Flow boundaries in cfs in the `.b##`, whatever the plan's units (a bug in 0.4.0 and earlier; found Dec 11,
   2026). Done in hecras-bmi 0.5.0 (Dec 12, 2026).** HEC-RAS 7.0.1 holds the `.b##`'s flow hydrographs and lateral
   inflows in cfs in an SI plan too (stages and gate openings in feet), and hecras-bmi 0.4.0 wrote and read them in
   the plan's units, 35.3147 times off in an SI plan. 0.5.0 converts at the file: m3 s-1 in and out of the BMI in SI
   and U.S. plans alike. The HEC-RAS slot's correction (`b_correction`) is gone, and the `hecras` extra needs 0.5.
5. **A lateral inflow set through the BMI written into the `.bc##` too. Done in hecras-bmi 0.5.0 (Dec 12, 2026).**
   HEC-RAS's water quality engine takes a lateral's inflow from the `.bc##`'s own lateral series, not from the
   hydraulics: the Saline-Raisin dewatering set only in the `.b##` left the reach within 0.04 C of the baseline,
   against 2.5 C cooler with the same flow in the `.bc##` too (Dec 11, 2026). 0.5.0 writes a lateral's flow into
   each window's `.bc##` as the hydraulics take it, with its sign, and reads it back; it refuses a model whose
   `.bc##` and `.b##` laterals disagree. The slot no longer writes the `.bc##` itself (`_set_laterals` is gone); it
   still checks the engine's window `.bc##` for each routed lateral's day flow.
6. **Each water quality cell's volume and flow at each output** (the engine's `.wq##` holds both), so the slot books
   the reach's change in stored heat and RAS's heat remainder is its exchange with the air and bed alone
   (`ras:heat:remainder`, docs/design/hec-slots.md). *Done in hecras-bmi 0.6.0 (Dec 12, 2026): `wq_hydraulics`
   (volume, surface area, flow, depth at every output), `channel_water__volume` and `channel_water_surface__area`,
   and `output_every_step`; Basin Ledger 0.41.0 books the change in stored heat from them.*
7. **The water quality engine's own heat budget per window**, if the engine writes one (surface flux by term), so
   the exchange is booked and checked rather than left as a remainder. *Done in hecras-bmi 0.6.0: `pathways`
   (`q_net` and its five parts, W m-2) and `wq_pathways`; Basin Ledger 0.41.0 books the exchange with the air from
   them and holds the residual to a bound.*
8. **The bed's heat exchange with sediment temperature on** (asked Dec 12, 2026, by RAS's heat split). Saline-Raisin's
   kinetics have `Sediment Temperature` off, so the energy budget's six pathways are all the exchange there. With it
   on, which pathway (if any) the engine writes for the bed, in what units and sign, hasn't been read; until it is,
   Basin Ledger refuses `budget = true` on such a plan rather than leave the bed in the residual unbooked.
9. **The upstream boundary's temperature at each output, through the BMI** (asked Dec 12, 2026). The engine's binary
   output carries each reach's `US Boundary` and `DS Boundary` records with their constituents, and `wq_hydraulics`
   and `wq_series` give the cells only; the slot reads the upstream boundary's temperature with
   `hecras_bmi.wq.read_output` from `run_dir/wq/<project>.wq##`. A `wq_boundaries(window)` beside `wq_series` would
   keep it on the public interface.
10. **Each upstream end's inflow at each step, for plans with several reaches** (asked Dec 12, 2026). The engine's
    summary gives the reaches' inflows together, so the slot's heat split is built for one reach with one upstream
    end and refuses others (`budget = false` keeps 0.40's books). Each external face's flow at each step would let
    each end's heat be integrated on the engine's steps.
11. **HEC-RAS 7.0.1's water quality engine takes each cell's length as its cross section's `ZSTRT`** (found by
    hecras-bmi 0.6.0, Dec 12, 2026; an engine defect, not the wrapper's). Its cell volumes and surface areas, and so
    its heat budget, are scaled by `ZSTRT` over the reach length (1.39 to 4.40 on Saline). *Done in hecras-bmi 0.7.0
    (Dec 12, 2026), as an opt-in correction: `[water_quality] cell_length = "channel"` makes the engine take each
    cell's channel length. Decided by Andrew (Dec 12, 2026): the default stays HEC-RAS's own, byte-matched
    (`"engine"`), and the correction is opt in. Basin Ledger 0.43.0 passes `[hecras.temperature] cell_length` through
    (default `"engine"`); the Saline examples set `"channel"`, the study's choice. The books take the engine's numbers
    either way.*
12. **The plan's starting flows before the first update** (asked Dec 12, 2026, by withdrawals from RAS, Basin Ledger
    0.42.0). Before the first window HEC-RAS hasn't computed its initial conditions, so
    `channel_water_x-section__volume_flow_rate` is NaN, and a withdrawal's limit has no flow above it to read on the first
    day: the slot takes nothing that day [A]. The plan's initial flows (its restart's or the first profile's, as the hydraulics start from them) at each
    cross section would give the first day a limit.

13. **The plan's output interval, public** (asked Dec 12, 2026, by HEC-HMS's hydrograph into RAS, Basin Ledger
    0.43.0). `set_series` checks that each point falls on the plan's Base Output Interval with a private
    `_output_interval`; the slot reads the same attribute from the plan HDF (`Plan Data/Plan Information`) itself to
    refuse a HEC-HMS interval it doesn't divide before the first day. A public property would keep the two in step.
14. **`Geometry/Geometry Time` as bookkeeping in a saved run's fingerprint** (asked Dec 12, 2026, by Basin Ledger
    0.44.0's restart to a later end). Ras.exe writes the time it preprocessed the geometry into the plan HDF; staging
    a plan again from the project's files (without the preprocessed `.g##.hdf`) preprocesses it again, and
    `load_state` then refuses the later plan though only that attribute differs (beside the end and the series). The
    Saline example stages its plan ending earlier from the whole plan's preprocessed folder to keep the same time;
    leaving the attribute out of the fingerprint, as `Date Processed` is, would let any two stagings match.

## epaswmm-bmi (asked Dec 14, 2026, by water put on a site's subcatchments: docs/design.md)

1. **Water put on a subcatchment during the run, as SWMM's rain is.** Basin Ledger puts a file's water on a site's
   subcatchments by giving each watered subcatchment a gage of its own in the run's copy of the .inp (its gage's rain
   plus the water), which is exact but needs the water when SWMM opens. Water from a Basin Ledger user or water system
   (a town's lawn water through its `land_to`) is known only during the run, and none of 0.4.0's inputs takes it
   exactly (measured on the synthetic campus, 3 mm an hour on LAWN from 04:00 to 08:00):
   - the gage's rain set through the BMI applies from SWMM's next runoff step, and SWMM's dry runoff steps run past
     the hour it was set at: the first set hour of each day put 82.9 of its 97.5 m3 on the land (the runoff clock 9
     minutes ahead, 15-minute dry steps), and it replaces the gage's rain from the .inp for the rest of the run;
   - a node inflow into an outfall routed onto the subcatchment put 678 of 720 m3 on it as runon, and SWMM booked the
     other 42 m3 as its own continuity error (5.8%).

   Wanted: a per-subcatchment input, say `subcatchment_water~added__volume_flux` (m s-1 over the subcatchment), that
   - is added to the rain the subcatchment's gage gives it at each runoff step, after the gage's snow split, so it
     lands on the subcatchment's parts and LIDs as rain does and is never snow;
   - applies from the time it is set, exactly: the runoff step in progress ends at that time (SWMM's runoff clock may
     not run past a set), as `update_until` already ends a routing step on the time asked;
   - is booked apart from the precipitation, per subcatchment and for the land surface
     (`subcatchment_water~added__time_integral_of_volume_flow_rate` and its `since-mark_` window, and a term of its own in `continuity()`'s land surface),
     so Basin Ledger's rain checks still compare the forcing's rain alone;
   - is replayed by a restart as the other inputs are.

   Until then Basin Ledger refuses a `land:<site>:<group>` route and a group without a file, and the study writes its
   users' water to a file (docs/design.md, Water put on a site's subcatchments). With it, the group's water is set
   each hour of the day after it was delivered, and the gages of its own in the .inp are no longer needed for it.

   *Status: built Dec 17, 2026 on epaswmm-bmi's branch `added-water` (for 0.5.0): `added_water` opens named
   subcatchments for the input, each on a hidden gage of its own whose rain is its gage's plus the water, with the
   runoff clock stopped at every time stepped to; set each hour, it is the run a gage series with the water gives, to
   1e-9, LIDs included. It goes in before SWMM's snow split, not after (that needs a hook inside the solver's
   `getNetPrecip`), so a model with snow is refused, as Basin Ledger refuses one for a file. Basin Ledger's
   `land:<site>:<group>` route takes a water system's `land_to` onto a group with no file with it (docs/design.md,
   Water put on a site's subcatchments, From a route), and needs epaswmm-bmi 0.5.0.*

## hspf-bmi (asked Dec 24, 2026, by the HSPF slot: docs/design/hspf-slot.md)

The slot was built on hspf-bmi 0.1.1 and needs 0.6.0 since Dec 28. These are for its links to MODFLOW 6 and users,
numbered as in the design note.

1. **A reach's outflow over the step, and each exit's.** `channel_exit_water_x-section__volume_flow_rate` as ROVOL over
   the step, a mean like every other flux, so a reach's balance closes; and OVOL, each exit's outflow over the step.
   With exits' own outflow, a reach whose exits go partly to reaches and partly out of the model can be booked (the
   slot refuses one now), the reaches below a multi-exit reach are checked one by one rather than together, and a
   demand exit's water is what a user received. *Status: ROVOL done in hspf-bmi 0.2.0 (RO renamed
   `channel_exit_water_x-section__step-end_volume_flow_rate`); the slot reads it. A demand exit's OVOL done in 0.4.0,
   as what the demand took (`channel_water__diversion_volume_flow_rate`); other exits' OVOL not yet.*
2. **AGWI, the inflow to active groundwater (and GWI, the inflow to groundwater).** For MODFLOW 6's recharge from
   HSPF's active groundwater rather than IGWI (choice 3, options b and c). *Status: done in hspf-bmi 0.5.0, with
   PERLND's whole water budget store by store (infiltration, the inflow to each store, percolation, ET from each
   place); GWI is AGWI plus IGWI. The slot's chosen recharge is IGWI (choice 3 a).*
3. **Fluxes summed over the update (or since a mark).** The slot pauses HSPF every INDELT to add up the day, since a
   flux is a mean over HSPF's last step only: 8,784 pauses for an hourly year. Summed over the update, one pause a
   day would do, faster, and a UCI with HSPF's IHM evapotranspiration option (VLE 2 or 3), which the slot refuses on
   steps shorter than a day, would run. *Status: done in hspf-bmi 0.6.0 (`fluxes = "update"`), and the slot updates it
   once a day. IHM models on a step shorter than a day are still refused: hspf-bmi stops HSPF at each step.*
4. **Water into a reach and out of it.** An input added to a reach's IVOL each step (m3 s-1), and an input for a demand
   exit's OUTDGT (HSPF's own withdrawal, limited by HSPF to what the reach holds). For MODFLOW 6's stream exchange
   into HSPF's reaches and for users drawing from and returning to them. Until then the only way in is setting the
   reach's volume, which puts the water in all at once at a step. *Status: inflows done in hspf-bmi 0.2.0: a reach
   inflow the UCI declares as an EXT SOURCES entry from a WDM file into IVOL, set through the BMI. Demands done in
   0.4.0: each `OUTDGT(k)` set through `channel_water__diversion_demand_volume_flow_rate`, and what it took reported.
   The slot uses neither yet: it refuses EXT SOURCES into IVOL, and how a route sets a demand is for the design note's
   links.*
5. **HSPF's met inputs reported, and settable.** PREC, PETINP (or EVAP) and ATEM as HSPF read them each step, so the
   slot can check a study's WDM against the run's one forcing; settable, so the forcing could be given to HSPF
   directly. *Status: 22 met inputs reported since hspf-bmi 0.6.0, all but the land's cloud cover, which HSPF doesn't
   keep; not settable. hspf-bmi 0.6.0 writes WDM files too, so the slot gives HSPF the forcing through one and checks
   what it read (`[hspf] met`, Dec 28).*
6. **The snowpack's water (PACK) and its terms (snowfall, melt, sublimation).** The land's supply SUPY is rain and
   melt together; with the snowpack the land's balance would start from precipitation, as the forcing gives it.
7. **Save and load of HSPF's state** (`save_state` and `load_state`, as the other Northline wrappers have), so a run
   with `[hspf]` can be saved and restarted to the byte. *Status: done in hspf-bmi 0.3.0; the slot saves and restarts
   through it since Dec 26 (design note, choice 9).*
8. **Irrigation.** RCHRES's irrigation withdrawals (RIRWDL) and the land's irrigation application, so a UCI with
   HYDR-IRRIG can be booked. The slot refuses one now.
9. **Lateral inflows reported** (SURLI, UZLI, IFWLI, LZLI, AGWLI), so a UCI putting water on segments from EXT SOURCES
   or NETWORK can be booked. The slot refuses one now. *Status: done in hspf-bmi 0.5.0: reported, and settable
   (`boundary_water__volume_flux`) where the UCI declares an EXT SOURCES entry from a WDM file, for the head back into
   HSPF's land (link 3, option d).*
10. **A depth-to-water input to HSPF's IHM evapotranspiration**, for the head back into HSPF's land (link 3, option c),
    if a study needs it.

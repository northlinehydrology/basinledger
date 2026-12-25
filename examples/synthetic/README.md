# Synthetic example

The engine's test case. It wires real models, but the place and the numbers mean nothing.

- **SWAT+:** the Osu_1hru project that ships with SWAT+ (one 10 ha HRU, one aquifer, 2010–2023), run one day at a time
  through swatplus-bmi. Its aquifer's daily recharge rate is the only thing passed on.
- **MODFLOW 6** (`model.py`, built with flopy): one layer, 41 × 41 cells of 50 m, 100 m thick, K = 5 m/d, specific
  yield 0.15, transmissivity held constant. A river runs along the west edge (stage 88 m); the other edges are
  no-flow. The recharge rate from SWAT+ is applied to every cell (the map `all:aqu001`), so the grid receives about
  4.2 km² × Osu's recharge. A real example maps matching areas from the same geography.
- **Water user:** the synthetic user (`basinledger.testing.SyntheticUser`, `user.toml`), hourly. It withdraws about
  520 m³ a day from well `pw1`, with daily and seasonal cycles. 70% is consumed, and the rest plus a 1% gain goes to
  an outfall account. It also reports a dissolved solids load and electricity.
- **Calibration:** none, and no record, so the engine labels it a screening run. Its objects keep their SWAT+
  names; it has no hydrofabric.

Two more configs use the same SWAT+ project:

- **`surface.toml`:** surface routes, a utility and rules.
  - A mill (`mill.toml`) takes water from Osu_1hru's channel through a SWAT+ water allocation place of use and
    returns 70% of it through a point source. It is curtailed the day after the channel's outflow falls below
    0.004 m³/s.
  - The plant is on a utility, `city`. The utility pumps well `pw1`, adds existing customers (0.002 m³/s) and 10%
    distribution losses, and discharges its sewer flow to the channel through a treatment plant's point source.
  - The plant runs dry the day after low flow, and its withdrawal is capped the day after the head at the well falls
    below 88.3 m.
- **`two_way.toml`:** the stream-aquifer exchange, both ways.
  - The MODFLOW 6 grid is 10 × 10 cells of 1,000 m², exactly Osu_1hru's 10 ha aquifer, so the recharge maps area for
    area (`area_rtol`).
  - SWAT+'s aquifer passes its recharge through. MODFLOW 6's river exchange enters SWAT+'s channel the next day, as a
    point source where the river gains and as a water allocation demand where it loses.
  - A small user pumps a well near the river (`small_user.toml`).
- **`transport.toml`:** `two_way.toml` with chloride through the aquifer (MODFLOW 6 transport, `coupling/transport.py`).
- **`nitrate.toml`:** `two_way.toml` with nitrate (decaying) and soluble phosphorus (sorbing) through every link
  between SWAT+ and MODFLOW 6: HRU recharge, the river's gains and losses, drains and the soil link
  (`coupling/surface_mass.py`).
  - Porosity 0.25, longitudinal dispersivity 5 m, a start of 0.01 kg/m³, all [A].
  - Recharge carries 0.03 kg/m³ and the river's losses 0.02 kg/m³ [A], so the aquifer's chloride rises.
  - The user (`intake_user.toml`) takes in the aquifer's chloride at its well, a day late, and returns all of it.
- **`sfr.toml`:** `two_way.toml` with the river as MODFLOW 6's streamflow routing package (SFR): the channel's
  water in at the top reach, SFR's stages and leakage back to the channel the next day.
- **`lakes.toml`** and **`lakes_sfr.toml`:** `two_way.toml` and `sfr.toml` with a small lake east of the well.
  - Four cells at a fixed surface of 88.5 m, the lakebed 2 m below it, 10 m²/d of conductance per cell [A], in a RIV
    package of their own ("lakes", `build_small`'s `lake_stage`).
  - The lake's cells map to the channel it flows into (`maps/lakes.csv`; Osu_1hru has one). Its net exchange joins
    the channel's the next day, and the channel's water limits what it takes.
- **`disv.toml`:** `two_way.toml` on a vertex grid (DISV), with transport's chloride and a drawdown rule.
  - The same 10 ha aquifer as 4 × 4 cells of 79 m, the 2 × 2 block east of center refined to 40 m (`model.py`,
    `build_small_disv`), 28 cells. Each large cell beside the block lists the vertex mid-edge, so MODFLOW 6 connects
    it to both small cells.
  - The maps (`maps/disv_recharge.csv`, `maps/disv_river.csv`, written by `write_small_disv_maps`), the well, the head
    output and the rule name cells as layer, icell2d.
- **`existing.toml`:** the second way in: Osu_1hru coupled both ways to a MODFLOW 6 model written in someone
  else's style (`existing.py`), taken as given.
  - A 12 × 12 two-layer grid rotated 15° at UTM-like coordinates, the top layer's outer ring inactive, monthly stress
    periods, and its own recharge, creek (with a tributary no channel reaches), tile drains, regional boundaries,
    city wells and riparian ET.
  - Basin Ledger takes over the recharge (`rch_swb`), the creek's entries cha01 reaches and one city well; the rest
    stays the model's (`basinledger check` lists it). Its maps (`maps/existing_*.csv`) are written by `gridmaps.py`
    from an aquifer polygon and the creek's line (`existing.write_maps`).

- **`site.toml`** and **`campuses.toml`:** nested SWMM sites (`coupling/swmm.py`). `site.toml` puts a small campus
  (`site/campus.inp`, three subcatchments and a pond) on 3.25 of Osu_1hru's 10 ha, its outfall into cha01 as a point
  source, its infiltration and seepage onto the aquifer's cells under it. `campuses.toml` adds a second campus
  (`site/campus_east.inp`, the same land with nitrate and phosphorus), each in a worker process of its own, each on its
  own point source and cells. `site_alone.toml`, `site_groundwater.toml`, `site_user.toml` and `site_reuse.toml` run a
  campus without SWAT+. `site_watering.toml` is `site_alone.toml` with water put on its subcatchments
  (`[[sites.watering]]`, from `site/watering.csv`): the lawn watered at dawn five mornings a week, and leaks under its
  unpaved ground every hour. `site_land_route.toml` puts a town's lawn water there instead, from its supply system's
  `land_to` (`land:campus:lawns`, a group with no file; `site/town_lawns.toml`), the day after delivery.
- **`site_springs.toml`:** a site's springs. The campus with a SWMM aquifer under its lawn
  (`site/campus_springs.inp`) over the synthetic aquifer, no SWAT+. A drain package, `cap`, has four cells
  (`model.py`, `build`'s `drains`): the site maps three to its junctions (`maps/campus_springs.csv`), two of them
  under the lawn's aquifer, and each day's flow out of them enters the junctions the next day. The fourth stays the
  model's. The lawn's aquifer takes MODFLOW 6's water up only in its beds' columns (`maps/campus_beds.csv`).
- **`grid_alone.toml`** and **`grid.toml`:** the grid slot (`[grid]`, `basinledger[grid]`; docs/power-and-grid.md).
  PyPSA's own `ac_dc_meshed` example network, its capacities fixed and its 10 hours tiled to 60 days from the run's
  first day (`grid/build_network.py`, written to `grid/meshed.nc`), dispatched a day at a time. The synthetic user is
  a campus at the London bus; the synthetic plant (`SyntheticPlant`, a stand-in with ThermalPlantBmi's names) is the
  Frankfurt Gas generator, mostly air-cooled, 60 % available from day 8. `grid_alone.toml` books its water to ledger
  accounts; `grid.toml` takes it from Osu_1hru's channel and returns its blowdown, warmer, to it.
- **`grid_gas.toml`** and **`scenarios/campus_gas.toml`:** the same network with a gas sector in PyPSA-USA's layout
  (`grid/build_network.py --gas`, written to `grid/gas.nc`; docs/power-and-grid.md, Gas), with the synthetic plant
  at the Frankfurt Gas link and London Gas, a campus's own plant, under `[grid] onsite`. The set adds a 50 MW campus
  at London, with its own gas plant and on the grid alone, each against the grid without it.
- **`grid_diesel.toml`** and **`grid_air_diesel.toml`:** a scheduled plant (`[users.schedule]`;
  docs/power-and-grid.md, Scheduled plants) on `grid_alone.toml`: the campus's emergency diesels at London, three
  generators and a fire pump (`SyntheticDiesel`, a stand-in with waterledger-models' `EmergencyDieselBmi` names, from
  `grid/diesel.toml`), run in weekly tests and one load-shed event, never on dispatch. What they make nets from
  London's load. `grid_air_diesel.toml` adds AERMOD with a stack a unit (`air/diesel.inp`, written by
  `air/make.py`).
- **`campus_handover.toml`:** the east campus's land handed from SWAT+ to SWMM on Feb 1, 2010 (`[[sites]] from`;
  docs/design.md, A dated handover of a site's land). Its SWAT+ project is Osu_1hru with a scenario table taking the
  3.25 ha out of the HRU that morning: `uv run python examples/synthetic/handover.py` writes it to
  `runs/swatplus-projects/`. From then the campus's TSS goes into SWAT+ as sediment, silt and clay, and its nitrate
  as nitrate (swatplus-bmi 0.22.0).
- **`land_change.toml`:** dated land change (`[land_change]`; docs/design/dated-land-change.md). Osu_1hru's one HRU,
  upland and forest at the start (`uv run python examples/synthetic/landchange.py` writes it to
  `runs/swatplus-projects/`), becomes grass on Feb 1, 2010 and urban on Mar 15 (`land/changes.csv`), each set on its
  morning through SWAT+'s own `lu_change`; the project's calibrated cn2 (+7.714%) carried by curve number clones;
  area by land use and by group (`land/groups.csv`) in the ledger. Needs a swatplus-bmi with the land use input
  (after 0.25.0).

Run it:

```bash
uv run python examples/synthetic/fetch.py --get                     # SWAT+ (2 compile jobs) and libmf6, if missing
uv run pytest                                                       # the tests use these configs
uv run python -m basinledger run examples/synthetic/surface.toml    # outputs in runs/synthetic-surface/base/outputs
uv run --group examples marimo edit examples/synthetic/notebook.py  # the whole period, with and without the user
```

What the notebook shows: drawdown at the well settles at about 1.1–1.5 m with a seasonal swing. Streamflow depletion
reaches the mean pumping rate after about five years, because every cubic meter pumped eventually comes from the
river in this model.

![Recharge and pumping](../../docs/figures/synthetic-recharge.png)
![Drawdown](../../docs/figures/synthetic-drawdown.png)
![Depletion](../../docs/figures/synthetic-depletion.png)

"""An example's configuration: one TOML file that wires real models for one basin and its water users.

Paths are relative to the config file. ``{swatplus_refdata}`` stands for the example projects that ship with SWAT+
(``refdata/`` in the source that ``swatplus-bmi build`` fetched), for the synthetic example.

    name = "synthetic"
    description = "..."

    [run]
    folder = "../../runs/synthetic"     # each run copies the models here
    days = 0                            # 0: the SWAT+ project's whole period
    # start = 2010-01-01                # the run's first day; with a surface model, its start (and the default)
    # utc_offset = -5                   # the run's clock, hours from UTC: its days are the calibration observations'
                                        #   days (USGS daily values: the gage's local standard time, -5 in Michigan).
                                        #   Required with [nextgen], whose hours are UTC; with SWAT+ the clock is the
                                        #   study's weather files' (their days), and this says what it is, for any
                                        #   UTC source in the run. Hours stay real instants; only days are cut here

    The surface model is optional (docs/components-and-links.md): a run of MODFLOW 6, SWMM sites or water users
    without one gives [run] start and days, and the links that need a surface model are refused.

    [swatplus]                          # the surface model: SWAT+, stepped live through swatplus-bmi
    project = "{swatplus_refdata}/Osu_1hru"
    places_of_use = [{name = "intake", channel = "cha01"}]    # added to the run's copy, set daily; or
                                        #   {name, reservoir = "res01"}; sharing a channel or reservoir, served in
                                        #   this order (the first is senior); or over several channels by weight,
                                        #   {name, channels = [{channel, weight}, ...]} (design 0028, B14): an
                                        #   intake <name>_<i> on each, the route's request split by the weights
    point_sources = [{name = "wwtp", channel = "cha01"}]   # or {name, reservoir = "res01"}: into a reservoir
    # routing_fix = "muskingum_daily"   # optional, swatplus-bmi 0.18.0: SWAT+ 62.0.1's daily Muskingum routing
                                        #   (rte_cha 1) fixed; "none" or unset routes as stock. Given to swatplus-bmi
                                        #   in its start file; a restart keeps the setting it was saved with
    # channel_surface = "land"          # optional, swatplus-bmi's patch 0006: no rain or evaporation on the channels,
                                        #   whose footprint the HRUs already cover (SWAT+ 62.0.1 counts it twice);
                                        #   "swat" or unset is stock. Given and kept as routing_fix is

    # or [nextgen]                      # the surface model: a finished NGIAB run, replayed (coupling/nextgen.py)
    # run = "{nextgen_michigan}/runs/scenarios/baseline"

    [modflow6]                          # optional: the groundwater model
    builder = "model:build"             # model.py beside this file: build(workspace, days, start_date)
    builder_args = {}                   # optional keyword arguments for the builder (a scenario's variant)
    # workspace = "mf6"                 # or an existing simulation folder, copied into the run
    # length_units = "feet"             # the model's, only where its DIS leaves LENGTH_UNITS undefined
    # time_units = "days"               # the model's, only where its TDIS leaves TIME_UNITS undefined
    model = "gwf"
    # steps = "daily"                   # "daily" (default): every step cut to one day; "own": the model's own steps
                                        #   (monthly, say), its one-way links (recharge, wells) held each day and set
                                        #   as the step's mean rates at its end; links that feed back each day are
                                        #   refused (docs/components-and-links.md, section 7)
    # rules_on_step_heads = true        # with steps = "own": rules may read heads held from its last step
    # closure_rtol = 1e-6               # how closely MODFLOW 6's budget must close each day, as a share of its gross
                                        #   flow (default 1e-6); a model taken as given closes to its own solver's
                                        #   settings, so an example may set it, saying why
    # storage = {sy = 0.15, ss = 1e-5}  # for a model handed over steady: Basin Ledger adds a storage package to the
                                        #   run's copy (or makes the model's own transient, with storage = {}); sy a
                                        #   fraction, ss per meter, the study's values [A] (existing.add_storage)
    # models = ["parent", "inset"]      # or several groundwater models of the simulation coupled together (an LGR
                                        #   inset and its parent): maps then give each row's model in a model
                                        #   column, a well its model, and the exchange, a lake and head outputs
                                        #   theirs (each the first if not given)

    [recharge]                          # SWAT+ -> MODFLOW 6 recharge (one-way)
    package = "rch"
    source = "aquifer"                  # each aquifer's recharge (default), or "hru": each HRU's percolation, placed
                                        #   on the cells under its ground (swatplus-bmi 0.6.0; coupling/recharge.py)
    map = "all:aqu001"                  # every top-layer cell to one aquifer (or HRU), or a CSV (see mapping.py)
    # add = true                        # a model without a recharge package: Basin Ledger adds one, named by package,
                                        #   on the map's cells (a CSV of cells), to the run's copy (existing.py)
    area_rtol = 1e-6                    # mapped area must match each object's area in the surface model (default 1e-6);
    area_check = false                  #   or no check, where an example maps more or less area on purpose (say why)

    [recharge.delay]                    # optional, off unless given: a linear store per cell between the soil's
    tau_days = 30                       #   bottom and the water table, released at store / tau, solved exactly over
                                        #   the day (coupling/recharge.py). tau_days for every cell; or a table of
    # zones = "maps/delay_zones.csv"    #   zone = days with zones (cells as the recharge map gives them, and zone);
    # map = "maps/delay_tau.csv"        #   or map (cells and tau_days), without tau_days. Calibration multiplies it
                                        #   (model recharge, target delay.tau:all or delay.tau:zone=<id>). With
                                        #   [transport], each species' mass through a store of its own beside the
                                        #   water's, well mixed [A]; refused with [salt] and [replay]

    [recharge.uzf]                      # optional, off unless given: the percolation on cells with a UZF land entry
    package = "uzf"                     #   goes to MODFLOW 6's UZF as infiltration (FINF), the rest to [recharge]
    # cells = "maps/uzf_cells.csv"      #   (and its delay). cells: the study's choice, held equal to the model's land
    # sy_tolerance = 1e-6               #   cells. Every UZF cell needs convertible storage and SY = thts - thtr
    # closure_rtol = 1e-6               #   (within sy_tolerance); UZF's ET, seepage and mover off. UZF's own budget
    # uzt = "uzt"                       #   held to closure_rtol a day; rejected water reported (coupling/uzf.py).
                                        #   With [transport], each species' transport model has a UZT package on UZF
                                        #   (uzt names it) that carries the percolation's mass (coupling/uzt.py);
                                        #   refused with [salt]

    [weather]                      # optional, SWAT+ only: series written into its gage records (weather.py)
    precipitation = "weather/pcp.csv"   # a date column, then one column per gage file, mm/day (temperature_max,
    change = {temperature = 2.0}        #   temperature_min, solar, humidity, wind); a scenario's change, on the
                                        #   series or the project's own records
    [groundwater_to_soil]               # optional: MODFLOW 6's water up into SWAT+'s HRU soil layers (coupling/gwsoil.py;
    rule = "drain"                      #   swatplus-bmi 0.7.0). Required, no default: "drain" (a drain at the profile's
    cap = "none"                        #   bottom, solved by MODFLOW 6) or "gwflow" (SWAT+ gwflow's rule, a well);
    package = "soil"                    #   cap "none" or "room" (no more than the layers' room). The package (DRN for
                                        #   drain, WEL for gwflow) has one entry on each mapped cell. Needs recharge by
                                        #   HRU and the two-way [exchange]. Or "water_table" (a DRN; cap "room", the
                                        #   drain's conductance cut each day to the held layers' room, or "none"): the
    # held_lateral = "none"             #   layers below MODFLOW 6's water table held saturated, its top the profile's
    # top_tolerance = 1.0               #   bottom (checked per HRU against hru.con's elev less the profile, m, or
    # land_surface = "land.csv"         #   cell by cell against land_m per cell, a map table's cell columns);
                                        #   or each map row's (a file with the recharge map's object and cell
                                        #   columns, in its order: each HRU's piece of a cell its own table, the
                                        #   drain at the pieces' mean profile bottom), with cell_land_surface (per
                                        #   cell) for the top check where cells are only partly under HRUs;
                                        #   held_lateral "none" (default) or "swatplus" (SWAT+'s own lateral flow from
                                        #   held layers). Not with transport, salt or a replay record (yet).
    # modflow6_top = "profile_bottom"   #   water_table's MODFLOW 6 top: "profile_bottom" (default, as above) or
                                        #   "land_surface" (the drain rule's layout: the drain at the profile's bottom
                                        #   by share inside layer 1, its water split as drain's, the layers below the
                                        #   table held; no top check, and no top_tolerance or land surface files)
    # drains = "cell"                   # "cell" (default: one drain per cell at its share-weighted profile bottom)
                                        #   or "piece" (drain, or water_table with modflow6_top = "land_surface"):
                                        #   each HRU piece of a cell its own drain at its own land surface less its
                                        #   profile, with land_surface a file per map row; Basin Ledger rewrites the
                                        #   package in the run's copy, one entry per drain, a bottom below layer 1
                                        #   clipped to it; outputs/gw_soil_pieces.csv per row. cap "none" with drain;
                                        #   not with transport, salt or a replay record (yet)
    [soil_cover]                        # optional, SWAT+ only: the soil cover its soil evaporation sees, for the HRUs
    rule = "leaves"                     #   and land uses named (coupling/soilcover.py). "leaves": a tree's leaves and
    land_uses = ["frst_lum"]            #   the residue, no wood; other plants SWAT+'s own. And/or hrus = ["hru0001"].
                                        #   Off without this section
    [land_change]                       # optional, SWAT+ only: HRUs' land use changed on dates
    schedule = "land/changes.csv"       #   (coupling/landchange.py): hru,date,land_use rows, or a list of files (the
    # groups = "land/groups.csv"        #   base case's, then a scenario's). Set on the date's morning through SWAT+'s
                                        #   own lu_change; calibrated cn2 carried by curve number clones; area by land
                                        #   use (and by group: land_use,group) in the ledger. A land_use of
                                        #   site:<name> names a [[sites]]'s handover on its from. Off without this
                                        #   section
    [soil_hold]                         # optional, SWAT+ only: soil layers held above freezing under snow, each day
    temperature_c = 0.1                 #   before SWAT+'s (coupling/soilhold.py): a layer at or below this [A], in an
    snow_m = 0.010                      #   HRU with more snow water (m) than this [A], is set to it. Both default as
                                        #   shown. Off without this section
    [plant_et_cn]                       # optional, SWAT+ only: SWAT2012's plant-ET curve number (ICN = 1), each HRU's
    cncoef = 1.0                        #   curve number set each day from a retention that rises with PET and falls
    # initial = 0.9                     #   with the water reaching the soil (coupling/plantcn.py). cncoef [A] (SWAT2012
    # cap = 1.0                         #   default 1.0); initial, S's start as a share of S_max (0.9); cap, S held
                                        #   to cap x S_max (ICN = 2's bound; none by default). Off without this section

    [budget]                           # optional: a groundwater budget for each area, every day, in the ledger
    areas = "areas.csv"                 #   (budget:<area>:<term>; budget.py): a CSV of areas as cells (area, layer,
                                        #   row, col; area, row, col a column of cells; area, layer, icell2d; area,
                                        #   node) or SWAT+ channels and reservoirs (area, channel: the columns under
                                        #   their HRUs, by majority, through the recharge map by HRU), or a list of
                                        #   such files. One groundwater model; areas don't overlap

    [riparian_et]                       # optional: riparian groundwater ET at stream cells (coupling/riparian.py):
    cells = "riparian.csv"              #   an EVT package Basin Ledger adds on the cells (layer, row, col or layer,
    width_m = 30.0                      #   icell2d, 0-based; surface_m the stream bed's top, length_m the stream's
    extinction_depth = 3.0              #   length in the cell), its rate each day the strip's share of the cell
    # package = "riparian"              #   (2 x width_m x length_m / cell area, held to the HRU ground) times the
                                        #   unmet demand SWAT+'s HRUs left, max(0, PET - ET). Needs SWAT+, MODFLOW 6
                                        #   and [recharge] source = "hru"; with [groundwater_to_soil] too. One model;
                                        #   not with transport, salt or a replay record (yet)
    # leaf_on = [0, 0, 0, 0.5, 1, 1, 1, 1, 1, 1, 0.5, 0]  # optional: twelve monthly factors, 0 to 1, January
                                        #   first, on the day's rate (a dormant HRU's unmet demand isn't the trees');
                                        #   unset, 1 every month

    [kettles]                           # optional: closed depressions whose inflow recharges MODFLOW 6 under them
    depressions = "kettles.csv"         #   (coupling/kettles.py): channel (the SWAT+ channel a depression's
    map = "kettle_cells.csv"            #   catchment ends in), class; and the depressions' footprints on MODFLOW 6's
    share = { outwash = 1.0, till = 0.5 }  # cells (object = the channel; columns as a [recharge] map). Each day the
                                        #   class's share of each channel's outflow is taken out of SWAT+'s routing
                                        #   and set on its cells in the [recharge] package: 0 behaves as filled, 1
                                        #   as closed. Calibration sets a class's share (model kettles, target the
                                        #   class). Needs SWAT+ (swatplus-bmi 0.21.0), MODFLOW 6 and [recharge];
                                        #   not with transport, salt or a replay record (yet)

    [[wells]]
    name = "pw1"
    package = "wel"
    cell = [0, 20, 30]                  # layer, row, col (0-based) on a structured grid (DIS); layer, icell2d on a
                                        #   vertex grid (DISV), e.g. [0, 412]
    # add = true                        # a well the model doesn't have (a new user's): Basin Ledger adds a WEL
                                        #   package of its own, named by package, to the run's copy (existing.py)
    # well = 3                          # or, for a multi-aquifer well (package a MAW package), its number there,
                                        #   from 1, in place of cell: its rate is set and what it pumped read
    # pump = {user = "campus", efficiency = 0.65, discharge_head_m = 0.0}  # optional, with [grid] and [modflow6]
                                        #   (grid.py, Pumping): the electricity to lift the water asked of the well
                                        #   each day, rho g Q H / efficiency, into the load of user (a demand user,
                                        #   with a bus), evenly over the day's 24 hours, before the grid dispatches
                                        #   it. H: the land surface (the top of the uppermost active cell over the
                                        #   well's cell, or surface_m = <m>) less the cell's head at the day's start,
                                        #   plus discharge_head_m (m, default 0); efficiency wire to water, 0 to 1
                                        #   [A]. A negative lift is refused. Its water is asked of it by users that
                                        #   step before the grid (not plant users), or by water systems through their
                                        #   sources, which then plan before the grid. Not on a MAW well

    [[wellfields]]                      # optional: one route over several [[wells]] by fixed shares (a town's wells
    name = "town"                       #   under one reported total; docs/design/wellfields.md). Route
    wells = {"well:pw1" = 0.6, "well:pw2" = 0.4}   # wellfield:<name>: each day its request is split by share, each
                                        #   well books what it pumped (route:well:<w>:...), and the wellfield books
                                        #   the sum (route:wellfield:<name>:requested = delivered [+ shortfall, where
                                        #   a well may pump less: AUTO_FLOW_REDUCE, MAW; + held_change at own steps]).
                                        #   Shares above 0, summing to 1 (within SHARES_SUM), each well once; a well
                                        #   in one wellfield at most, and asked for its water only through it. Not with
                                        #   [transport], [salt] or [replay] (yet)

    [[ground]]                          # optional: a return to the ground (route ground:<name>): a septic
    name = "drainfield1"                #   drainfield, a system's leaks. Its water goes into this aquifer cell,
    cell = [0, 20, 31]                  #   through a WEL entry Basin Ledger adds (package "wel_ground" unless named;
                                        #   add = false for an entry the model has), and MODFLOW 6's budget takes it
    # concentration = {chloride = 0.08}  # with transport: kg m-3 for water from users that report none of it [A]

    [[land]]                            # optional: water put on SWAT+'s fields (route land:<name>; swatplus-bmi
    name = "golf1"                      #   0.15.0): a reported irrigator's return, the day after it was withdrawn,
    hrus = [{hru = "hru0012", weight = 1.0}]  # over HRUs by weight (or a CSV of hru, weight); runoff = 0.0 the share
                                        #   that runs off [A]; concentration = {nitrate = 0.002} for a source Basin
                                        #   Ledger can't work out [A]

    [irrigation]                        # optional: SWAT+'s irrigation pumped from MODFLOW 6's wells (coupling/
    wells = [{hru = "hru0001", well = "irr1", share = 1.0}]  # irrigation.py; swatplus-bmi 0.11.0): each day, the
                                        #   water irrigation put on each HRU, from the [[wells]] named, in their
                                        #   shares; or a CSV with columns hru, well, share. The HRU must irrigate
                                        #   from an outside source in SWAT+

    [[lakes]]                           # optional: a SWAT+ reservoir holding a MODFLOW 6 lake's water (coupling/
    reservoir = "res01"                 #   lakes.py; swatplus-bmi 0.11.0): the lake set from the reservoir each day,
    package = "lak"                     #   its leakage the reservoir's groundwater exchange the next day. lake: its
    lake = 1                            #   1-based number in the package; form "active" (A, within the day from the
    form = "active"                     #   reservoir's start) or "fixed_stage" (B, at the stage of its volume)

    [exchange]                          # optional: two-way stream-aquifer exchange (MODFLOW 6 RIV or SFR <-> SWAT+)
    package = "riv"                     #   a river (RIV) or streamflow routing (SFR) package
    map = "all:cha01"                   # every RIV entry to one channel, or a CSV: object, layer, row, col (or
                                        #   object, layer, icell2d on a DISV grid, or object, node; mapping.py; or
                                        #   object, reach for SFR's 0-based reach numbers). With several models
                                        #   coupled a model column names each row's, and a RIV channel may have rows
                                        #   in more than one: one exchange, one limit
    limit = true                        # RIV: a losing reach takes no more than its channel carries (default; SFR
                                        #   does this itself)
    limit_tolerance = 0.001             # m: the limit's stages agree with the heads once none moves more than this
                                        #   in an outer iteration (default 1 mm; a large model's stages can chase
                                        #   its heads for dozens of iterations at 1 mm: 1 cm took a 1,157-channel
                                        #   basin from 43 outer iterations a day to 11)
    limit_warm_start = true             # each day's limit starts from yesterday's lowered stages (default); the
                                        #   answer is the same, found in fewer outer iterations
    owed_tolerance = 0.01               # a loss SWAT+ can't supply the next day is owed: carried into the channel's
                                        #   next due, and the channel's water for the limit is that much less. What
                                        #   the channels still owe at the run's end beyond each one's largest day's
                                        #   loss (the lag's own transit) may be this share of the water the link
                                        #   exchanged (default 1%); above it the run fails (LinkNotClosed)
    sfr = "route"                       # SFR: "route" (each channel's reaches route its water, A; a channel that
                                        #   doesn't line up is refused), "route_or_stage" (A where a channel lines up,
                                        #   a fixed stage from SWAT+'s depth where it doesn't, B) or "stage" (B for all)
    drains = {package = "drn", map = "maps/drains.csv"}   # optional: seepage cells, to their channels the next day
    lakes = {package = "lakes", map = "maps/lakes.csv"}   # optional: lake cells at a fixed stage (a RIV package of
                                        #   their own), each to its outlet channel, one of the rivers' or drains'
    # timing = "next_day"               # or "same_day" (SWAT+, with [rivers] exchange_in_stage = "today"): MODFLOW
                                        #   6's exchange for a day into SWAT+'s channels that day, not the next
                                        #   (coupling/sameday.py: SWAT+'s day run twice, a probe for MODFLOW 6 first)

    [transport.chloride]                # optional: a MODFLOW 6 transport model per species (coupling/transport.py),
    recharge = 0.02                     #   built by the example's builder (add_transport); kg m-3 of recharge [A]
    stream = 0.03                       #   kg m-3 of water a coupled river loses to the aquifer [A] (with [exchange])
    # model = "gwt_chloride"            #   the GWT model's name, if not gwt_<species>
    # et_takes_mass = false             #   evapotranspiration from groundwater (every EVT package) leaves the species
                                        #   in the aquifer (a zero concentration, MIXED, in SSM); true: EVT takes it
                                        #   at the cell's concentration (nitrate taken up by riparian trees, say)

    [transport.nitrate]                 # a species SWAT+ carries (coupling/surface_mass.py), stage 2:
    surface = "no3"                     #   SWAT+'s species through swatplus-bmi: "no3" or "solp" (default the name)
    recharge = "swatplus"               #   SWAT+'s leached mass, HRU by HRU with [recharge] source = "hru"
    stream = "swatplus"                 #   gains, drains and the soil link carry the cells' concentrations into SWAT+,
                                        #   losses SWAT+'s own (needs add_transport's stream_mass on rivers, drains)
    point_sources = {quarry = 0.001}    #   kg m-3 SWAT+'s point source load takes for water no user or system
                                        #   reports [A] (the systems' plants and reporting users load it themselves)
    sources = [{name = "septic", rate = "septic_n.csv", by = "landuse", timing = "uniform"}]  # optional, with
                                        #   recharge "swatplus": mass SWAT+ has no path for, kg m-2 of the HRU a
                                        #   year in [salt]'s forms (uniform or 12 monthly weights), held below the roots
                                        #   until the HRU recharges, then into its recharge [A]
    multipliers = {septic = 1.0}        #   on each source group's mass (calibration: model transport, target
                                        #   <species>:<group>)

    [salt.chloride]                     # optional: a conservative species through the land, the aquifer's
    precipitation = 0.0003              #   [transport.<species>] (its recharge and stream then come from here) and the
                                        #   streams, each day (salt.py; needs SWAT+, MODFLOW 6 in meters, [recharge]
                                        #   source = "hru" and the two-way [exchange]); kg m-3 in precipitation [A]
    road_salt = {annual = "road_salt_hru.csv", repeat_last = 5, repeat_first = 1}  # kg m-2 of the HRU by calendar
                                        #   year (hru, year, kg_m2) over the year's snow and ice days [A]; or rate and
                                        #   share, or series and share
    sources = [{name = "septic", rate = "septic.csv", timing = "uniform"},          # land sources, kg m-2 a year:
               {name = "potash", rate = "potash.csv", timing = "fertilizer", group = "agricultural"}]  # a number,
                                        #   hru, year, kg_m2, hru, kg_m2_yr or (by = "landuse") landuse, kg_m2_yr;
                                        #   timing uniform, fertilizer or 12 monthly weights [A]; a source in
                                        #   group septic beside septic water on ground: routes says
                                        #   outside_routes = true (it covers only homes no route carries)
    point_sources = {wwtp = 0.08}       # a point source's concentration, for water no user reports [A]
    multipliers = {road_salt = 1.0, agricultural = 1.0}  # on each input group's mass (calibration: model salt,
                                        #   target <species>:<group>)
    surface_store = true                # a snowpack and road store in front of the soil's [A]
    soil_start = 0.002                  # starting concentrations, kg m-3 [A]
    stream_start = 0.002
    [salt.weathering]                   # a second species: weathering's ions, from GWT's weathering source by zone
    precipitation = 0.0
    [salt.conductance]                  # specific conductance (uS/cm) from the species' mg/L, per study [A]
    base = 20.0
    slopes = {chloride = 3.0, weathering = 1.5}

    [replay]                            # optional: record what transport and the salt balances read from the flow
    record = "../../runs/flow-record"   #   side each day, so the salt can be run again from it without SWAT+ or
    precision = "float32"               #   MODFLOW 6's flow (replay.py; Basin(cfg, replay=folder)). precision of
    # mantissa_bits = 16                #   MODFLOW 6's flows in it: float32 (default) or float64 (bit for bit);
                                        #   mantissa_bits rounds float32's 23 to fewer, for a smaller record [A]
    # specific_discharge = false        # leave it out (dispersion's only use, 38% of a record): replays without
                                        #   dispersion (add_transport's dispersivity None) only

    [modflow6_record]                   # optional: record what the run feeds MODFLOW 6 each day, at the values in
    record = "../../runs/mf6-record"    #   effect at each day's convergence, to run MODFLOW 6 alone from it
    precision = "float32"               #   (mf6_record.py; basinledger mf6-alone). float32 (default) or float64
                                        #   (the coupled run bit for bit); only what changes is kept [A]
    # chunk_days = 365                  # days per file; a replay may start on each file's first day [A]

    [rivers]                            # optional: MODFLOW 6 river cells by flowpath, for stage and base flow out
    package = "riv"
    map = "maps/river_cells.csv"        # object (flowpath or channel), layer, row, col (or layer, icell2d)
    stage = "nextgen_depth"             # or "fixed": the stage in MODFLOW 6's input
    bed_thickness = 1.0                 # m [A]: stage = RBOT + bed thickness + the day's depth
    # stage_floor = "surface"           # optional: a column of the map, each cell's floor under the day's stage (m;
                                        #   blank for none): stage = max(floor, RBOT + bed thickness + depth)
    # exchange_in_stage = "yesterday"   # or "today" (SWAT+, the exchange's own RIV package): the depth in the stage
                                        #   with today's exchange in it, not yesterday's (coupling/exchange.py,
                                        #   depth_today), solved with the heads inside MODFLOW 6's day
    # rating_exponent = 0.6             #   [A] with "today": depth ~ flow^b through SWAT+'s own depth and flow

    [[utilities]]                       # optional: a water system (see chain.py)
    name = "city"
    sources = [{route = "well:pw1", share = 1.0}]   # a route, "effluent:<system>" (reuse) or "utility:<system>"
                                        #   (wholesale: bought from another system's tap)
    outfall = "swat:point_source:wwtp"  # or "outfall:<name>"; or "user:<name>", a water user its plant's outflow
                                        #   feeds (a lagoon: docs/design.md, A plant's outfall into a water user)
    temperature = [9, 9, 10, 12, 15, 18, 20, 21, 19, 16, 13, 10]   # optional: the plant's outflow, C (or one value),
                                        #   for an outfall to a SWAT+ point source; with stream temperature, state
                                        #   it: unstated, it takes the ground's [A]
    # component = "pkg.module:Town"    or the town's own demand, losses and returns from a component (chain.py, B3):
    #   config, forcing, inputs, variables as a user's; ground_to = "ground:<name>", land_to = "land:<name>" (either may be "offsite:<name>": leaving the area);
    #   or split, land_to = [{route = "land:<site>:<group>", share = 0.6}, {route = "land:<name>", share = 0.4}];
    #   customers_in_record = true (or a list of users): in-record users' water set on the component
    # customers = [{name = "homes", demand = 0.002, sewered = 0.8, consumed = 0.2},    or its classes of customers
    #              {name = "reclaimed", demand = "reuse.csv", land = 1.0, land_to = "land:<site>:<group>"}]
    #   demand: m3 s-1, 12 monthly values or a CSV (date, m3); shares summing to 1: sewered (to the plant), septic
    #   (to septic_to, a ground: route), land (onto the land through land_to, which takes what a component's
    #   land_to takes, the next day) and consumed (the rest)
    # infiltration = [12 monthly m3 s-1]   inflow and infiltration into the sewer: a constant, 12 monthly values or
    #                                   a dated CSV (date,m3_s, held to the next date)
    effluent = {chloride = 0.1}         # with transport, kg m-3: the plant's outflow, and septic_effluent, what septic
                                        #   water carries to the water table (chain.py; a constant, 12 monthly
                                        #   values, a dated CSV, or "sewer" / "tap")

    [[transfers]]                       # optional: water moved from an intake to a point source at the rate the
    name = "fill"                       #   rules set (pumped storage, a release; operations.py): held overnight
    from = "swat:place_of_use:pump"
    to = "swat:point_source:into_res"
    capacity = 0.5                      # m3 s-1
    # concentration = {nitrate = 0.001}  # kg m-3 [A], over the intake's (a reservoir's nitrate and P must be stated)
    # timing = "same_day"               # from a reservoir's intake: into the point source the day it is taken, what
                                        #   the intake didn't give owed to the next day (docs/design/flow-by-and-storage.md)

    [[rules]]                           # optional: feedback rules (see rules.py)
    name = "low-flow cut"
    kind = "curtailment"
    user = "plant"
    channel = "cha01"
    threshold = 0.001

    [outputs]                           # optional: daily series written with the ledger
    channels = ["cha01"]                # outflow, m3 s-1 (default: every channel)
    heads = [{name = "pw1", cell = [0, 20, 28]}]
    temperature = true                  # SWAT+ prints what the reach heat balance needs (temperature.py)
    balance = "cha01"                   # the outlet: SWAT+ prints what the whole-basin balance needs (balance.py)
    recirculation = true                # each HRU's percolation, groundwater into the soil and where its soil water
                                        #   went, summed over the run (balance.recirculation; reads only)

    [checks]                            # optional: the models' own books, on by default (channels.py)
    channel_water = "stop"              # each SWAT+ channel's day closes (in + rain = out + losses + withdrawals +
                                        #   storage gain, floodplain included): "stop" (default), "warn" or "off"
    channel_water_rtol = 1.2207e-4      # of each channel's gross (its terms and storages): 2,048 float32 roundoffs [A]
    channel_water_atol = 1e-3           # m3

    [calibration]                       # optional: the example's calibration record
    record = "calibration/record.toml"  # without one, the example is a screening run
    parameters = "calibration/parameters.csv"  # optional: applied on every run (calibration.py's table)
    zones = "calibration/zones.csv"     # optional: MODFLOW 6 cells' zones for parameters by zone
    pilot_points = {file = "calibration/pilot_points.csv", range = 2000.0, nugget = 0.0}  # optional: pp=<set>

    [[users]]
    name = "plant"
    component = "basinledger.testing:SyntheticUser"
    config = "user.toml"
    withdrawal = "well:pw1"             # source: a MODFLOW 6 well (later: a SWAT+ place of use, a utility), or
                                        #   wellfield:<name>, several wells by share ([[wellfields]])
    return = "outfall:creek"            # sink: an outfall account (later: a SWAT+ point source, a sewer); left out
                                        #   for a user that returns nothing (B13: livestock, a reported irrigator),
                                        #   whose return must then be nothing every day
    # variables = {withdrawal = "...", gain = "..."}   for components without the common names
    # forcing = {source = "nextgen", catchment = "cat-652059"}   hourly weather inputs (forcing.py)
    # forcing = {source = "swatplus", station = "sta035"}         or from a SWAT+ station's daily files
    # forcing = {source = "forcing", place = "campus"}            or, with no surface model, a [forcing] place
    #   reference_et = "weather/eto.csv"  with any of them, or alone: reference ET from a daily CSV (date, a column per
    #                                     station, mm a day: the pack's gridMET ETo), {file, column} for another column
    # inputs = {water_user_intake_water_chloride__mass_concentration = 0.012}   constant inputs [A]
    # report = {unremoved_heat_MWh = "data_center__unremoved_heat_power"}      booked as user:<name>:<key> daily
    # return_temperature = 14.0       its returned water, C (or 12 monthly), for a component that reports none and a
    #                                   return to a SWAT+ point source; with stream temperature, unstated returned
    #                                   water takes the ground's [A]
    # phases = [{from = "2027-01-01", mw = 60}, {from = "2030-01-01", mw = 300}]  its size on a dated schedule, off
    #                                   before the first: mw (CoolingWaterBmi's it_capacity_mw), config = {key = value}
    #                                   (the component's config for the phase) or multiplier (phases.py)
    # ground_return = "ground:pond"   returns by destination (design 0028, B1): the part of its return its
    #                                   component reports going to the ground (water_user_water__ground_return_volume_
    #                                   flux, a pond's seepage, a septic field) to a ground: route (or offsite:<name>,
    #                                   leaving the area, as land_return may); the rest to return
    # sewer_return = "utility:city"   the same for the sewer (water_user_water__sewer_return_volume_flux), to a
    #                                   water system's sewer; stream_return = "swat:point_source:...", "outfall:..."
    #                                   or "ras:<lateral>" (__stream_return_volume_flux); land_return = "land:..."
    #                                   (__land_return_volume_flux), held overnight as a return to the land is. Each
    #                                   part carries the mass its component reports in it (water_user_<dest>_return_
    #                                   water_<name>__mass_flux), and its own temperature where it reports one
    #                                   (water_user_<dest>_return_water__temperature), else the return's mean
    # points = "homes_points.csv"     wells as arrays (design 0028, B7), for a component reporting each well's
    #                                   withdrawal (water_user_well_water__withdrawal_volume_flux, one value a well,
    #                                   HomeWellsBmi): each well's cell (layer,row,col or layer,icell2d; one of its
    #                                   withdrawal's [[wells]] cells), optionally its home's septic cell (ground_layer,
    #                                   ...; one of its ground route's cells) and id (the component's well_ids())

    [[users]]                           # a user a water system's outfall feeds (outfall = "user:lagoon"): a lagoon
    name = "lagoon"
    component = "waterledger_models.ponds:WastewaterLagoonBmi"
    config = "lagoon.yaml"              # no withdrawal: its inflow is the plant's outflow, set on its component's
    return = "swat:point_source:lagoon" #   water_user_inflow_water__volume_flux and reported back as its inflow
                                        #   (water_user_water__inflow_volume_flux); its evaporation is consumption
    ground_return = "ground:lagoon"
    # bus = "London"                    with a [grid]: a demand user's bus, where its hourly electricity is load
    # generator = "Frankfurt Gas"       with a [grid]: a plant user's generator, whose dispatch sets its generation
    #                                   (its roles: grid.PLANT and grid.HEAT, mapped under variables like the others)
    # schedule = {units = {G01 = 2.75}, weekly = [{weekday = "tue", hour = 10, hours = 1, units = ["G01"]}]}
    #                                   with a [grid] and a bus: a scheduled plant (emergency diesels), run in its
    #                                   schedule's hours, never on dispatch; its electricity nets from the bus's load
    #                                   (schedule.py, grid.py)

    [grid]                              # optional: a PyPSA network through pypsa-bmi (grid.py; basinledger[grid])
    network = "grid/meshed.toml"        # pypsa-bmi's config (window_hours = 24), or a network file; first snapshot
                                        #   the run's first day at 00:00
    basin_buses = ["Frankfurt"]         # the buses inside the basin: each generator there maps to a plant user, or
    without_water = ["Frankfurt Wind"]  #   is listed here as using no water
    emission_rates = "grid/rates.csv"   # optional: kg per MWh of fuel by generator or carrier and species (NOx, SO2,
                                        #   ...; grid.read_rates), for the generators without a plant user's own
    # onsite = ["London Gas"]           optional: units on a campus's own site, which run only when a plant user maps
                                        #   to them (held at zero otherwise), so a case without the campus has none

    [hechms]                            # optional, in the surface model's place: HEC-HMS through hechms-bmi
    project = "hms/x/x.hms"             #   (coupling/hechms.py; basinledger[hechms]; docs/design/hec-slots.md); its
    run = "Simulation 1"                #   control starts on the run's first midnight
    rain = {"Gage 1" = "forcing:campus"}  # every precipitation gage the met model reads, from a [forcing] place
    temperature = {"Thermo" = "forcing:campus"}  # with snow or Hamon ET: every air temperature gage it reads
    et = {"ET 1" = {file = "weather/eto.csv", column = "campus"}}  # with Specified ET: every ET gage it reads, from
                                        #   a daily reference ET CSV (date, a column per place, mm a day, as a
                                        #   user's reference_et), spread evenly over the day's hours
    outlets = {"Outlet" = "ras:upper"}  # every element with nothing downstream, to a route, or to routes by share
                                        #   ({"J1" = {"ras:d1" = 0.4, "ras:d2" = 0.6}}, summing to 1: its water each
                                        #   day split among them, the last route taking what the others leave), or
                                        #   by a rule (linkrules.py): {"J1" = {by = "area_km2", from = "laterals.csv",
                                        #   over = ["ras:d1", "ras:d2"], fixed = {"ras:top" = {part = 38.6,
                                        #   of = 52.5}}}}, the shares from a CSV's column (route, area_km2)
    recharge = "modflow6"               # its aquifer recharge: onto MODFLOW 6's cells by [recharge] map (subbasins
                                        #   -> cells, scaled to HEC-HMS's areas; docs/design/mf6-beside-hec.md), or
                                        #   to an outfall: or offsite: route
    layer2_tolerance = 0.01             # with recharge = "modflow6": layer 2's baseflow over the run held to this
                                        #   share of HEC-HMS's recharge [A] (layer 2 a pass-through)
    subdaily = ["Outlet"]               # outlets whose hydrograph goes to their ras: boundary as HEC-HMS's own points
                                        #   over the day, not the day's volume at a constant rate (default none)

    [aermod]                            # optional, with [grid]: AERMOD through aermod-bmi (coupling/aermod.py;
    input = "air/nox.inp"               #   basinledger[aermod]; docs/design/aermod-slot.md); the study's input
    species = "nox"                     # the plant users' species it carries
    sources = {ENG1 = "plant"}          # every AERMOD source to the plant user it emits for (or {user, share}, or a
                                        #   scheduled plant's unit, {user, unit}), or a grid generator,
                                        #   {generator = "...", share = ...}
    receptors = "air/receptors.csv"     # x, y, area_m2 in the basin, subbasin, fence (0 or 1)
    forcing = "forcing:campus"          # the place AERMOD's weather was made from, checked hour by hour

    [hecras]                            # optional: HEC-RAS through hecras-bmi (coupling/hecras.py; basinledger[hecras])
    plan = "ras/x.p01.tmp.hdf"          #   the preprocessed plan, starting on the run's first midnight
    boundaries = {upper = "River: A  Reach: B  RS: 10.4"}   # flow boundaries' short names, for ras:<name> routes
    outlets = {"A/B/0.1" = "outfall:river"}                # where its water leaves, to a route
    limits = {intake = {max_share = 0.5}}  # a withdrawal's limit (a user's withdrawal = "ras:intake", a lateral):
                                        #   a share of yesterday's flow at the section above (default 0.5 [A]), or
                                        #   {passby_m3s = 0.05}, the flow left in the river

    [hecras.temperature]                # optional: water temperature (1D; hecras-bmi 0.3; docs/design/hec-slots.md)
    met = {Reach = "forcing:campus"}    # every met dataset of the plan's .bc##, from a [forcing] place with
                                        #   temperature, humidity, shortwave, cloud, wind and pressure
    shade = {Reach = 0.4}               # share of shortwave trees block [A] (default 0)
    step = 60                           # the water quality engine's fixed step, s (default the .bc's)
    runner = "parallels"                # RasWaterQuality.exe natively on Windows or in a Parallels VM (vm = ...)
    budget = true                       # RAS's heat split: stored, surface, bed, the engine's water error and the
                                        #   residual, each day (hecras-bmi 0.6; default true; false: 0.40's books)
    cell_length = "engine"              # the engine's cell length: "engine", HEC-RAS 7.0.1's as it is (ZSTRT, the
                                        #   default), or "channel", each cell's channel length (hecras-bmi 0.7)

    [[sites]]                          # optional: a nested SWMM site (coupling/swmm.py; needs basinledger[swmm]),
                                        #   as many as a study has, each in a worker process (coupling/site_worker.py)
    name = "campus"
    inp = "site/campus.inp"             # starts on the run's first day at 00:00
    outfalls = {OUT1 = "swat:point_source:campus"}   # every SWMM outfall, each to a route
    flooding = "swat:point_source:campus"            # where flooded water goes, unless SWMM ponds it
    recharge_map = "maps/campus.csv"    # subcatchments and storage units -> cells (area_m2), for MODFLOW 6; and
                                        #   outfalls whose route is "recharge" (a creek bed's losses onto its cells)
    aquifer_leakance = 1e-7             # optional: keep SWMM's aquifers beside MODFLOW 6, exchanging leakance (s-1)
                                        #   x (SWMM's water table - MODFLOW 6's) both ways [A] (design.md, A site's
                                        #   own aquifers); or by subcatchment, {default = 1e-10, map =
                                        #   "maps/leakance.csv"}: the map's rows are object (a subcatchment with a
                                        #   groundwater zone) and leakance (s-1, 0 or more), and every zone it
                                        #   leaves out takes default
    aquifer_deep = "inp"                # or, in place of aquifer_leakance: what the .inp's own zones send down (its
                                        #   DEEP expressions in [GWF]) goes to MODFLOW 6, one way
    springs = {package = "cap", map = "maps/springs.csv"}   # optional: a MODFLOW 6 drain (DRN) package's cells
                                        #   whose flow enters the site's own nodes the next day; the map's rows are
                                        #   object (the SWMM node), then the cell (layer,row,col; layer,icell2d; or
                                        #   node), and model with several coupled; the only drain cells allowed under
                                        #   its SWMM aquifers; not with [transport]. The .inp may have [INFLOWS] of
                                        #   its own; with a variable routing step that, or a node route beside the
                                        #   springs, needs epaswmm-bmi 0.7.0 on Linux or macOS (design.md, A
                                        #   site's springs)
    rain = {RG1 = "forcing:campus"}     # each rain gage's rain: a [forcing] place, or "swatplus" (coupling/swmm.py)
    loads = {NO3 = "no3"}               # optional: SWMM pollutant -> SWAT+ point-source constituent (no3, solp), or
                                        #   {constituent = "solp", share = 0.4}, the share of its mass that is [A],
                                        #   where no [transport] species carries the constituent
    species = {nitrate = "NO3"}         # optional: the SWMM pollutant carrying each species, into point sources
    recharge_concentration = {nitrate = 0.002}  # kg m-3 in its recharge [A]: every species, with transport
    temperature = 18.0                  # optional: its outfalls' water, C (or 12 monthly); with stream temperature

    [forcing]                           # optional: the run's hourly forcing, by place (forcing.py): for SWMM sites'
    campus = "weather/campus.csv"       #   rain, and users' weather in a run without a surface model

Routes also include ``offsite:<name>``: water from or to somewhere outside the basin (a Great Lakes intake, a plant on
another river), entered in the ledger only.

``{nextgen_michigan}`` stands for a checkout of github.com/northlinehydrology/nextgen-michigan (``$NEXTGEN_MICHIGAN``,
or ``~/repos/nextgen-michigan``).
"""

from __future__ import annotations

import csv
import datetime as dt
import math
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import linkrules
from .temperature import stated_temperature


def cache_dir() -> Path:
    """Where examples keep downloaded and generated data, outside git: $BASINLEDGER_CACHE or ~/.cache/basinledger."""
    return Path(os.environ.get("BASINLEDGER_CACHE", Path.home() / ".cache" / "basinledger"))


def nextgen_michigan() -> Path:
    return Path(os.environ.get("NEXTGEN_MICHIGAN", Path.home() / "repos" / "nextgen-michigan"))


def swatplus_refdata() -> Path:
    if os.environ.get("SWATPLUS_REFDATA"):
        return Path(os.environ["SWATPLUS_REFDATA"])
    from swatplus_bmi.build import DEFAULT_TAG, home
    return home() / "build" / DEFAULT_TAG / "swatplus" / "refdata"


@dataclass
class UserConfig:
    name: str
    component: str
    config: Path | None
    withdrawal: str | None   # None: a user a water system's outfall feeds, resolved to "plant:<system>" (fed_users)
    returns: str
    variables: dict = field(default_factory=dict)
    constituents: dict | None = None
    forcing: dict | None = None
    inputs: dict = field(default_factory=dict)   # constant inputs, e.g. intake concentrations [A]
    report: dict = field(default_factory=dict)   # other outputs booked each day (users.WaterUser)
    phases: list | None = None                   # phases.Phase: its size on a dated schedule (phases.py)
    return_temperature: list | None = None       # its returned water, C, 12 months, for a component that reports none
    ground_return: str | None = None             # returns by destination (B1): a ground: route for the part of its
                                                 #   return its component reports going to the ground (seepage);
    sewer_return: str | None = None              #   a utility: route for its sewer part; a point source or outfall
    stream_return: str | None = None             #   for its stream part; a land: route for its land part. The rest
    land_return: str | None = None               #   goes to returns
    points: tuple | None = None                  # B7: each well's cell, in its component's array order, its home's
                                                 #   septic cell (or None) and its id (or None): ((cell, ground cell,
                                                 #   id), ...)
    soil: dict | None = None                     # B6: its fields' soil as inputs, {hrus = [...]} or {land = "<name>"}
    bus: str | None = None                       # [grid]: a demand user's bus, where its electricity is load (grid.py)
    generator: str | None = None                 # [grid]: a plant user's generator, whose dispatch sets its generation
    schedule: object | None = None               # [grid]: a scheduled plant's hours (schedule.Schedule), with a bus:
                                                 #   it runs on them, never on dispatch, and its electricity nets there
    serves: dict | None = None                   # [grid]: an on-site plant's campus, {user, export}: with a generator,
                                                 #   it serves that demand user's MW first; the grid, the rest

    @property
    def parts(self) -> dict[str, str]:
        """Its returns by destination with a route: destination (sewer, stream, ground, land) -> route."""
        return {d: r for d in RETURN_PARTS if (r := getattr(self, f"{d}_return")) is not None}


@dataclass
class WellConfig:
    name: str
    package: str
    cell: tuple[int, ...] | None  # (layer, row, col) on a DIS grid, (layer, icell2d) on a DISV grid; None for MAW
    add: bool = False       # a well the model doesn't have, in a WEL package Basin Ledger adds (existing.add_wells)
    model: str | None = None  # with several models coupled, the one it's in (the first if not given)
    well: int | None = None   # a multi-aquifer well (MAW): its number in the package, 1-based, in place of a cell
    cells: tuple = ()         # several cells, in place of cell: ((cell, weight), ...), the weights summing to 1
    # [[ground]]: kg m-3 by transport species for the water of users that report none of it [A]
    concentration: dict = field(default_factory=dict)
    # the electricity to lift its water, in a demand user's load (_pump; grid.py, Pumping): {user, efficiency,
    # discharge_head_m, surface_m}; None for a well whose pumping takes no electricity in the run
    pump: dict | None = None


def _closure_rtol(path: Path, v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= 1e-3:
        raise ValueError(f"{path}: [modflow6] closure_rtol is a share of the gross flow, above 0 and at most 1e-3; "
                         f"got {v!r}")
    return float(v)


def _flag(path: Path, where: str, v) -> bool:
    if not isinstance(v, bool):
        raise ValueError(f"{path}: {where} must be true or false; got {v!r}")
    return v


def _pilot_points(path, base, pp) -> dict | None:
    """``[calibration] pilot_points``: {file, range, nugget}, the file resolved."""
    if pp is None:
        return None
    if not isinstance(pp, dict) or "file" not in pp or "range" not in pp or set(pp) - {"file", "range", "nugget"}:
        raise ValueError(f"{path}: [calibration] pilot_points is {{file, range, nugget}} (an exponential variogram's "
                         "range in the grid's length units; nugget optional, 0 to 1)")
    return {"file": _path(base, pp["file"]), "range": float(pp["range"]), "nugget": float(pp.get("nugget", 0.0))}


def _recharge_delay(path, base, d, c) -> dict | None:
    """``[recharge.delay]``: a linear store between the soil's bottom and the water table (coupling/recharge.py's
    ``RechargeDelay``). One of: ``tau_days`` (days, every cell); ``tau_days`` a table of zone -> days with ``zones``
    (a CSV of cells and zone); ``map`` (a CSV of cells and tau_days). Off when the section is absent."""
    if d is None:
        return None
    where = f"{path}: [recharge.delay]"
    if c.get("salt"):
        raise ValueError(f"{where} with [salt] isn't built: salt's land and stream terms would need the store's "
                         "routing too ([transport] species go through a store of their own)")
    if c.get("transport") and "replay" in c:
        raise ValueError(f"{where} with [transport] and [replay] isn't built: a replay would need the store's mass "
                         "recorded")
    if not isinstance(d, dict) or set(d) - {"tau_days", "zones", "map"}:
        raise ValueError(f"{where} takes tau_days (with zones, for a value per zone) or map; got {sorted(d)}")
    if "map" in d:
        if set(d) != {"map"}:
            raise ValueError(f"{where}: map gives each cell's tau_days; tau_days and zones go without it")
        return {"map": _path(base, d["map"])}
    if "tau_days" not in d:
        raise ValueError(f"{where}: give tau_days (days), or map")
    tau = d["tau_days"]
    days = lambda v: (isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
                      and math.isfinite(v) and v >= 0)
    if "zones" in d:
        if not isinstance(tau, dict) or not tau or not all(days(v) for v in tau.values()):
            raise ValueError(f"{where}: with zones, tau_days is a table of zone = days (at least 0); got {tau!r}")
        return {"zones": _path(base, d["zones"]), "tau_days": {str(k): float(v) for k, v in tau.items()}}
    if not days(tau):
        raise ValueError(f"{where}: tau_days is a number of days, at least 0 (or a table of zones, with zones); "
                         f"got {tau!r}")
    return {"tau_days": float(tau)}


def _recharge_uzf(path, base, u, c) -> dict | None:
    """``[recharge.uzf]``: SWAT+'s percolation as MODFLOW 6's UZF infiltration on the cells UZF has land entries on,
    recharge on the rest (coupling/uzf.py). ``package`` (the UZF package, required); ``cells`` (a CSV of the cells
    given UZF, checked against the model's land cells); ``sy_tolerance`` (how far SY may differ from thts - thtr,
    1e-6); ``closure_rtol`` (UZF's own budget, held to this share of the larger of its day's gross flow and its
    water, 1e-6); ``uzt`` (with [transport], the UZT package's name in each species' transport model, ``uzt``). Off
    when absent."""
    if u is None:
        return None
    where = f"{path}: [recharge.uzf]"
    if not isinstance(u, dict) or set(u) - {"package", "cells", "sy_tolerance", "closure_rtol", "uzt"}:
        raise ValueError(f"{where} takes package, cells, sy_tolerance, closure_rtol and uzt; got "
                         f"{sorted(u) if isinstance(u, dict) else u!r}")
    if not isinstance(u.get("package"), str) or not u["package"]:
        raise ValueError(f"{where}: package names the model's UZF package")
    if c.get("salt"):
        raise ValueError(f"{where} with [salt] isn't built: salt's land and stream terms would need UZT's routing too "
                         "([transport] species go through UZT)")
    if "uzt" in u and (not isinstance(u["uzt"], str) or not u["uzt"]):
        raise ValueError(f"{where}: uzt names the UZT package in each species' transport model")
    if "replay" in c:
        raise ValueError(f"{where} with [replay] isn't built: a replay's recorded recharge would need its UZF cells' "
                         "share and UZF's waves recorded too")
    if "swatplus" not in c:
        raise ValueError(f"{where} takes SWAT+'s percolation; this run has no [swatplus]")
    if c.get("modflow6", {}).get("steps", "daily") != "daily":
        raise ValueError(f"{where} at MODFLOW 6's own steps isn't built; UZF steps daily with the run")
    out = {"package": u["package"], "cells": _path(base, u["cells"]) if u.get("cells") else None,
           "uzt": u.get("uzt", "uzt")}
    for k, default in (("sy_tolerance", 1e-6), ("closure_rtol", 1e-6)):
        v = u.get(k, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            raise ValueError(f"{where}: {k} is a number, at least 0; got {v!r}")
        out[k] = float(v)
    return out


def _well(path: Path, w: dict) -> WellConfig:
    """A [[wells]] entry: a cell for a WEL package, or ``well``, a multi-aquifer well's number in a MAW package."""
    where = f"well {w.get('name')!r}"
    pump = _pump(path, where, w.get("pump"))
    if "well" in w:
        if "cell" in w or w.get("add"):
            raise ValueError(f"{path}: {where}: a MAW well is named by its number (well), not a cell, and isn't added")
        if not isinstance(w["well"], int) or isinstance(w["well"], bool) or w["well"] < 1:
            raise ValueError(f"{path}: {where}: well is the MAW well's number in its package, from 1; got {w['well']!r}")
        if pump is not None:
            raise ValueError(f"{path}: {where}: pump on a multi-aquifer well isn't built (its lift is from its "
                             "wellbore's head, which MAW keeps, not a cell's)")
        return WellConfig(w["name"], w.get("package", "maw"), None, False, w.get("model"), w["well"])
    if "cells" in w:
        if "cell" in w:
            raise ValueError(f"{path}: {where}: cell or cells, not both")
        return WellConfig(w["name"], w.get("package", "wel"), None, _flag(path, f"{where} add", w.get("add", False)),
                          w.get("model"), cells=_cells(path, where, w["cells"]), pump=pump)
    return WellConfig(w["name"], w.get("package", "wel"), _cell(path, where, w.get("cell")),
                      _flag(path, f"{where} add", w.get("add", False)), w.get("model"), pump=pump)


PUMP_KEYS = {"user", "efficiency", "discharge_head_m", "surface_m"}


def _pump(path: Path, where: str, p) -> dict | None:
    """A well's ``pump`` (grid.py, Pumping): ``user``, the demand user whose load takes the electricity to lift the
    well's water; ``efficiency``, wire to water, above 0 and at most 1 [A] (required: the study states it);
    ``discharge_head_m``, the head added above the land surface (the wellhead's pressure, a lift to a tank; 0 by
    default, at least 0); ``surface_m``, the land surface at the well, m, in place of the model's top over its cell."""
    if p is None:
        return None
    if not isinstance(p, dict) or set(p) - PUMP_KEYS or "user" not in p or "efficiency" not in p:
        raise ValueError(f"{path}: {where}: pump is {{user = \"<demand user>\", efficiency = <wire to water, 0 to 1>, "
                         f"discharge_head_m = <m, default 0>, surface_m = <m, optional>}}; got {p!r}")
    if not isinstance(p["user"], str) or not p["user"]:
        raise ValueError(f"{path}: {where}: pump user names a demand user (a user with a bus)")
    def num(v) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    e = p["efficiency"]
    if not num(e) or not 0 < e <= 1:
        raise ValueError(f"{path}: {where}: pump efficiency is wire to water, above 0 and at most 1; got {e!r}")
    h = p.get("discharge_head_m", 0.0)
    if not num(h) or h < 0:
        raise ValueError(f"{path}: {where}: pump discharge_head_m is m above the land surface, at least 0; got {h!r}")
    z = p.get("surface_m")
    if z is not None and not num(z):
        raise ValueError(f"{path}: {where}: pump surface_m is the land surface at the well, m; got {z!r}")
    return {"user": p["user"], "efficiency": float(e), "discharge_head_m": float(h),
            "surface_m": None if z is None else float(z)}


def pump_problems(cfg) -> list[str]:
    """What's wrong with the wells' ``pump`` in a whole config: its electricity goes into a demand user's load at
    its bus, so the run needs a [grid] and a [modflow6] model, and the user must be a demand user (a bus, and neither a
    generator nor a schedule)."""
    out = []
    users = {u.name: u for u in cfg.users}
    for w in cfg.wells:
        if w.pump is None:
            continue
        where = f"well {w.name!r}: pump"
        if cfg.grid is None:
            out.append(f"{where} puts its electricity in a user's load at its bus, which needs a [grid]")
        if not cfg.has_modflow6:
            out.append(f"{where} lifts the water from MODFLOW 6's head in its cell, which needs a [modflow6] model")
        u = users.get(w.pump["user"])
        if u is None:
            out.append(f"{where} user {w.pump['user']!r} isn't a user of the run")
        elif u.bus is None or u.generator is not None or getattr(u, "schedule", None) is not None:
            out.append(f"{where} user {u.name!r} isn't a demand user with a bus (bus = \"...\", no generator or "
                       "schedule): the electricity is load at its bus")
    return out


def _cells(path: Path, where: str, cells) -> tuple:
    """``cells``: [[layer, row, col, weight], ...] (DIS) or [[layer, icell2d, weight], ...] (DISV), or a CSV of those
    columns (layer, row, col, weight or layer, icell2d, weight). The weights are normalized to sum to 1. A route on
    them splits each day's request by weight."""
    if isinstance(cells, str):
        with open(_path(path.parent, cells), newline="") as f:
            rows = list(csv.DictReader(f))
        keys = ["layer", "row", "col"] if rows and "row" in rows[0] else ["layer", "icell2d"]
        cells = [[int(r[k]) for k in keys] + [float(r["weight"])] for r in rows]
    if not isinstance(cells, (list, tuple)) or not cells:
        raise ValueError(f"{path}: {where} cells must be a non-empty list of [cell..., weight] or a CSV file")
    out = []
    for c in cells:
        if not isinstance(c, (list, tuple)) or len(c) not in (3, 4) or not isinstance(c[-1], (int, float)) \
                or isinstance(c[-1], bool) or c[-1] <= 0:
            raise ValueError(f"{path}: {where} cells: each is [layer, row, col, weight] or [layer, icell2d, weight] "
                             f"with a positive weight; got {c!r}")
        out.append((_cell(path, where, list(c[:-1])), float(c[-1])))
    if len({c for c, _ in out}) != len(out):
        raise ValueError(f"{path}: {where} cells: a cell is listed twice")
    total = sum(w for _, w in out)
    return tuple((c, w / total) for c, w in out)


@dataclass
class LandConfig:
    """A ``[[land]]`` entry: water put on SWAT+'s fields (route ``land:<name>``), a reported irrigator's, over HRUs by
    weight (normalized), the day after it was withdrawn (docs/design.md, Mass through the human-system routes, part
    4). ``runoff``: the share of it that runs off the field [A]; ``concentration``: kg m-3 by transport species of
    the withdrawal's water, for users that report none and a source Basin Ledger can't work out [A]."""
    name: str
    hrus: tuple                 # ((hru, weight), ...), the weights summing to 1
    runoff: float = 0.0
    concentration: dict = field(default_factory=dict)


def _land(path: Path, x: dict) -> LandConfig:
    where = f"[[land]] {x.get('name')!r}"
    if not isinstance(x, dict) or "name" not in x or "hrus" not in x or \
            set(x) - {"name", "hrus", "runoff", "concentration"}:
        raise ValueError(f"{path}: {where} takes name and hrus, and may have runoff and concentration; got "
                         f"{sorted(x) if isinstance(x, dict) else x!r}")
    hrus = x["hrus"]
    if isinstance(hrus, str):
        with open(_path(path.parent, hrus), newline="") as f:
            hrus = [{"hru": r["hru"], "weight": float(r["weight"])} for r in csv.DictReader(f)]
    if not isinstance(hrus, list) or not hrus or any(
            not isinstance(h, dict) or set(h) != {"hru", "weight"} or isinstance(h["weight"], bool)
            or not isinstance(h["weight"], (int, float)) or h["weight"] <= 0 for h in hrus):
        raise ValueError(f"{path}: {where} hrus is [{{hru, weight}}, ...] with positive weights, or a CSV of hru, "
                         "weight")
    names = [str(h["hru"]) for h in hrus]
    if len(set(names)) != len(names):
        raise ValueError(f"{path}: {where} hrus: an HRU is listed twice")
    total = sum(float(h["weight"]) for h in hrus)
    runoff = x.get("runoff", 0.0)
    if isinstance(runoff, bool) or not isinstance(runoff, (int, float)) or not 0 <= runoff < 1:
        raise ValueError(f"{path}: {where} runoff is a share from 0 up to (not including) 1; got {runoff!r}")
    return LandConfig(x["name"], tuple((n, float(h["weight"]) / total) for n, h in zip(names, hrus)), float(runoff),
                      _concentrations(path, f"{where} concentration", x.get("concentration", {})))


def _ground(path: Path, g: dict) -> WellConfig:
    """A [[ground]] entry: a return to the ground at an aquifer cell, as a WEL entry injecting it (``WellConfig``;
    route ``ground:<name>``). Added by Basin Ledger in a package of its own unless ``add = false``."""
    where = f"[[ground]] {g.get('name')!r}"
    if "name" not in g or set(g) - {"name", "cell", "cells", "package", "add", "model", "concentration"}:
        raise ValueError(f"{path}: {where} takes name and cell (or cells), and may have package, add, model and "
                         f"concentration; got {sorted(g)}")
    conc = _concentrations(path, f"{where} concentration", g.get("concentration", {}))
    if "cells" in g:
        if "cell" in g:
            raise ValueError(f"{path}: {where}: cell or cells, not both")
        return WellConfig(g["name"], g.get("package", "wel_ground"), None, _flag(path, f"{where} add",
                          g.get("add", True)), g.get("model"), cells=_cells(path, where, g["cells"]),
                          concentration=conc)
    return WellConfig(g["name"], g.get("package", "wel_ground"), _cell(path, where, g.get("cell")),
                      _flag(path, f"{where} add", g.get("add", True)), g.get("model"), concentration=conc)


def _concentrations(path: Path, where: str, c) -> dict[str, float]:
    """``{<species> = kg m-3}``: a stated concentration by transport species, none below zero."""
    if not isinstance(c, dict) or any(isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0
                                      for v in c.values()):
        raise ValueError(f"{path}: {where} is {{<species> = kg m-3}}, none below zero; got {c!r}")
    return {str(k): float(v) for k, v in c.items()}


def _user(path: Path, base: Path, u: dict) -> UserConfig:
    """A [[users]] table; its paths relative to ``base``. ``phases``: its size on a dated schedule (phases.py)."""
    phases = None
    if "phases" in u:
        from .phases import parse
        phases = parse(f"{path}: user {u.get('name')!r}", u["phases"])
    return UserConfig(
        name=u["name"], component=u["component"],
        config=_path(base, u["config"]) if u.get("config") else None,
        withdrawal=u.get("withdrawal"), returns=u.get("return") or f"none:{u['name']}",  # B13: none, consumed
        variables=u.get("variables", {}), constituents=u.get("constituents"), forcing=_user_forcing(path, base, u),
        inputs=u.get("inputs", {}), report=u.get("report", {}), phases=phases,
        return_temperature=_return_temperature(path, u),
        **{f"{d}_return": _return_part(path, u, d) for d in RETURN_PARTS},
        points=_points(path, base, u), soil=_soil(path, u),
        bus=_name(path, u, "bus"), generator=_name(path, u, "generator"), schedule=_schedule(path, u),
        serves=_serves(path, u))


def _serves(path: Path, u: dict) -> dict | None:
    """An on-site plant's ``serves`` (docs/power-and-grid.md, On-site plants serving their campus): the demand user
    whose MW it serves first, hour by hour, ``"campus"`` or ``{user = "campus", export = false}``. With ``export``
    its spare capacity is also offered to the grid's dispatch; without it the unit sells nothing to the grid."""
    if "serves" not in u:
        return None
    where = f"{path}: user {u.get('name')!r}"
    v = u["serves"]
    if isinstance(v, str) and v:
        v = {"user": v}
    if not (isinstance(v, dict) and set(v) <= {"user", "export"} and isinstance(v.get("user"), str) and v["user"]
            and isinstance(v.get("export", False), bool)):
        raise ValueError(f"{where}: serves is a demand user's name, or {{user = \"...\", export = true or false}}; "
                         f"got {u['serves']!r}")
    if u.get("generator") is None:
        raise ValueError(f"{where}: serves needs the on-site unit it runs, a generator (generator = \"...\")")
    if v["user"] == u.get("name"):
        raise ValueError(f"{where}: a plant serves another user, its campus, not itself")
    return {"user": v["user"], "export": bool(v.get("export", False))}


def _schedule(path: Path, u: dict):
    """A scheduled plant's ``schedule`` (schedule.py): with a bus, whose load its electricity nets from, and no generator."""
    if "schedule" not in u:
        return None
    where = f"{path}: user {u.get('name')!r}"
    if u.get("generator") is not None:
        raise ValueError(f"{where}: a scheduled plant runs on its schedule, not a generator's dispatch; give it a bus, "
                         "not a generator")
    if u.get("bus") is None:
        raise ValueError(f"{where}: a scheduled plant's electricity nets from the load at its bus; give it a bus")
    from .schedule import Schedule
    return Schedule(where, u["schedule"])


def _soil(path: Path, u: dict) -> dict | None:
    """A user's ``soil`` (design 0028, B6): the HRUs whose soil its component takes as inputs, ``{hrus = [...]}``
    (weighted alike) or ``{land = "<name>"}`` (a [[land]] entry's HRUs and weights: the fields it puts water on)."""
    s = u.get("soil")
    if s is None:
        return None
    ok = isinstance(s, dict) and (
        (set(s) == {"hrus"} and isinstance(s["hrus"], list) and s["hrus"] and all(isinstance(h, str) for h in s["hrus"])
         and len(set(s["hrus"])) == len(s["hrus"])) or (set(s) == {"land"} and isinstance(s["land"], str)))
    if not ok:
        raise ValueError(f"{path}: user {u.get('name')!r}: soil is {{hrus = [\"<hru>\", ...]}} or {{land = \"<name>\"}}; "
                         f"got {s!r}")
    return dict(s)


def _user_forcing(path: Path, base: Path, u: dict) -> dict | None:
    """A user's ``forcing``; its ``reference_et`` (a daily CSV, mm a day; forcing.reference_et) made
    ``{file, column}`` with the file's path absolute. The column is the station, catchment or place by default."""
    f = u.get("forcing")
    if f is None:
        return None
    where = f"{path}: user {u.get('name')!r} forcing"
    if not isinstance(f, dict):
        raise ValueError(f"{where} is a table, {{source = ..., ...}}")
    f = dict(f)
    if "reference_et" in f:
        r = f["reference_et"]
        r = {"file": r} if isinstance(r, str) else r
        if not isinstance(r, dict) or set(r) - {"file", "column"} or not isinstance(r.get("file"), str):
            raise ValueError(f"{where}: reference_et is a daily CSV (mm a day), or {{file, column}}; got {r!r}")
        column = r.get("column") or f.get("station") or f.get("catchment") or f.get("place")
        if not column:
            raise ValueError(f"{where}: reference_et needs its column (the file's station, cell or place)")
        f["reference_et"] = {"file": _path(base, r["file"]), "column": str(column)}
    elif "source" not in f:
        raise ValueError(f"{where}: no source (swatplus, nextgen or forcing) and no reference_et")
    return f


# a return's parts by destination (design 0028, B1): each one's key, <dest>_return, and the routes it may take
RETURN_PARTS = ("sewer", "stream", "ground", "land")
PART_ROUTES = {"sewer": ("utility:",), "stream": ("swat:point_source:", "outfall:", "ras:"),
               "ground": ("ground:", "offsite:"), "land": ("land:", "offsite:")}  # offsite: leaves the area (a service area outside the models, or none)
_PART_WHAT = {"sewer": "a water system's sewer (utility:)",
              "stream": "a SWAT+ point source, an outfall or a HEC-RAS lateral (ras:)",
              "ground": "a ground: route ([[ground]]) or offsite:", "land": "a land: route ([[land]]) or offsite:"}


def _return_part(path: Path, u: dict, d: str) -> str | None:
    """A user's return to destination ``d``: a route of that kind, apart from its return and its other parts."""
    key = f"{d}_return"
    g = u.get(key)
    if g is None:
        return None
    others = [u.get("return")] + [u.get(f"{x}_return") for x in RETURN_PARTS if x != d]
    if not isinstance(g, str) or not g.startswith(PART_ROUTES[d]) or g in others:
        raise ValueError(f"{path}: user {u.get('name')!r} {key} is {_PART_WHAT[d]} apart from its return and its "
                         f"other returns; got {g!r}")
    return g


def _points(path: Path, base: Path, u: dict) -> tuple | None:
    """A user's ``points`` (B7): a CSV, one row a well: its cell (layer, row, col or layer, icell2d; 0-based, as
    [[wells]] cells), optionally its home's septic cell (ground_layer, ground_row, ground_col or ground_layer,
    ground_icell2d) and its id (``id``: the component's, for a component that names its wells, ``well_ids()``; the
    rows then in any order), else in the component's array order. -> ((cell, ground cell or None, id or None), ...)."""
    f = u.get("points")
    if f is None:
        return None
    where = f"{path}: user {u.get('name')!r} points"
    with open(_path(base, f), newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise ValueError(f"{where}: no wells")
    cols = set(rows[0])
    keys = ["layer", "row", "col"] if "row" in cols else ["layer", "icell2d"]
    gkeys = ["ground_" + k for k in keys]
    if not set(keys) <= cols or (cols & set(gkeys) and not set(gkeys) <= cols):
        raise ValueError(f"{where}: columns {', '.join(keys)} (and {', '.join(gkeys)} for a septic cell); got "
                         f"{sorted(cols)}")
    try:
        out = tuple((tuple(int(r[k]) for k in keys),
                     tuple(int(r[k]) for k in gkeys) if set(gkeys) <= cols else None,
                     str(r["id"]) if "id" in cols else None) for r in rows)
    except (TypeError, ValueError):
        raise ValueError(f"{where}: cells are whole numbers") from None
    ids = [x for _, _, x in out if x is not None]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{where}: a well id is listed twice")
    return out


def fed_users(utilities: list[dict], users: list[UserConfig], where: str = "") -> None:
    """Each user a water system's outfall feeds (``outfall = "user:<name>"``): its withdrawal is that plant's outflow,
    ``plant:<system>``; or another user's return does (``return = "user:<name>"``, design 0028, B2): its withdrawal is
    ``user:<sender>``. Such a user states no withdrawal of its own; every other user states one. One sender a user,
    and a fed user returns to the models. Checked again when a run starts, after scenarios have added their systems and
    users."""
    by_name = {u.name: u for u in users}
    feeds: dict[str, str] = {}  # user -> plant:<system> or user:<sender>
    senders = [(f"utility {x.get('name')!r}: outfall", str(x.get("outfall", "")), f"plant:{x.get('name')}")
               for x in utilities]
    senders += [(f"user {u.name!r}: return", u.returns, f"user:{u.name}") for u in users]
    for what, out, src in senders:
        if not out.startswith("user:"):
            continue
        n = out[len("user:"):]
        if n not in by_name:
            raise ValueError(f"{where}{what} {out}: no [[users]] {n!r}")
        if n in feeds:
            raise ValueError(f"{where}user {n!r} is fed by {feeds[n]} and {src}; one sender to a user (one "
                             "system's plant or one user's return)")
        feeds[n] = src
    for u in users:
        plant = feeds.get(u.name)
        if plant is not None:
            if u.withdrawal not in (None, plant):
                raise ValueError(f"{where}user {u.name!r}: {plant} feeds it, so its inflow is that water; it takes "
                                 f"no withdrawal ({u.withdrawal!r})")
            if u.phases:
                raise ValueError(f"{where}user {u.name!r}: a user a plant's outfall feeds takes all the plant "
                                 "sends; it has no phases (to take it out of a scenario, send the system's outfall "
                                 "elsewhere)")
            for r in (u.returns, u.sewer_return):
                if r is not None and r.startswith(("utility:", "user:")):
                    raise ValueError(f"{where}user {u.name!r}: a user a plant's outfall or another user feeds "
                                     f"returns to the models, not to a water system or a user ({r!r})")
            u.withdrawal = plant
        elif u.withdrawal is None:
            raise ValueError(f"{where}user {u.name!r} has no withdrawal (no system's outfall feeds it)")
        elif u.withdrawal.startswith("user:"):
            raise ValueError(f"{where}user {u.name!r}: withdrawal {u.withdrawal!r}: that user doesn't return to it; "
                             f"a user's return comes to another through return = \"user:{u.name}\"")
        elif u.withdrawal.startswith("plant:"):
            raise ValueError(f"{where}user {u.name!r}: withdrawal {u.withdrawal!r}: no system's outfall feeds it; a "
                             f"plant's outflow comes to a user through the system's outfall = \"user:{u.name}\"")


def _name(path: Path, u: dict, key: str) -> str | None:
    v = u.get(key)
    if v is not None and (not isinstance(v, str) or not v):
        raise ValueError(f"{path}: user {u.get('name')!r} {key} is the network's name for it, a string; got {v!r}")
    return v


GRID_KEYS = {"network", "basin_buses", "without_water", "emission_rates", "electric_carriers", "fuel_carriers",
             "onsite"}


def _grid(path: Path, base: Path, c: dict, users: list) -> dict | None:
    """``[grid]`` (grid.py; docs/power-and-grid.md): the network (pypsa-bmi's config, or a PyPSA network file), the
    buses inside the basin, and the basin's generators that use no water."""
    mapped = [u.name for u in users if u.bus is not None or u.generator is not None]
    if "grid" not in c:
        if mapped:
            raise ValueError(f"{path}: users {mapped} name a bus or a generator, which needs a [grid]")
        return None
    g = c["grid"]
    if not isinstance(g, dict) or set(g) - GRID_KEYS or "network" not in g:
        raise ValueError(f"{path}: [grid] takes network (pypsa-bmi's config, or a PyPSA network file), basin_buses, "
                         f"without_water, emission_rates, electric_carriers, fuel_carriers and onsite; got "
                         f"{sorted(g) if isinstance(g, dict) else g!r}")
    for k in ("basin_buses", "without_water", "electric_carriers", "fuel_carriers", "onsite"):
        v = g.get(k, [])
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise ValueError(f"{path}: [grid] {k} is a list of the network's names; got {v!r}")
    if "basin_buses" not in g:
        raise ValueError(f"{path}: [grid] basin_buses names the buses inside the basin (an empty list if none is), "
                         "so every generator there is mapped to a plant user or said to use no water")
    if "replay" in c:
        raise ValueError(f"{path}: [grid] with [replay] isn't built")
    out = {"network": _path(base, g["network"]), "basin_buses": list(g["basin_buses"]),
           "without_water": list(g.get("without_water", []))}
    if "emission_rates" in g:
        out["emission_rates"] = _path(base, g["emission_rates"])
    for k in ("electric_carriers", "fuel_carriers", "onsite"):
        if k in g:
            out[k] = list(g[k])
    return out


def _return_temperature(path: Path, u: dict) -> list | None:
    """A user's stated return temperature: only for a return to a SWAT+ point source or a HEC-RAS boundary, the routes
    whose heat reaches a stream (a sewer's water leaves at its plant's temperature, a site's at the site's)."""
    where = f"{path}: user {u.get('name')!r} return_temperature"
    t = stated_temperature(where, u.get("return_temperature"))
    if t is not None and not str(u.get("return", "")).startswith(("swat:point_source:", "ras:")):
        raise ValueError(f"{where}: stated for a return to {u.get('return')!r}; only a return to a SWAT+ point source "
                         "or a HEC-RAS boundary (ras:) carries its heat to a stream (a sewer's water takes its plant's "
                         "temperature, a utility's temperature)")
    return t


def _cell(path: Path, where: str, cell) -> tuple[int, ...]:
    """A cell as configured: 0-based layer, row, col (DIS) or layer, icell2d (DISV). Which one the model's grid takes
    is checked when MODFLOW 6 starts (``Modflow6.node``)."""
    if not isinstance(cell, (list, tuple)) or len(cell) not in (2, 3) or \
            not all(isinstance(c, int) and not isinstance(c, bool) for c in cell):
        raise ValueError(f"{path}: {where} cell must be [layer, row, col] (DIS) or [layer, icell2d] (DISV), "
                         f"0-based integers; got {cell!r}")
    return tuple(cell)


@dataclass
class ExampleConfig:
    path: Path
    name: str
    description: str
    run_folder: Path
    days: int
    swat_project: Path | None
    mf6_builder: str | None
    mf6_workspace: Path | None
    mf6_model: str
    recharge_package: str
    recharge_map: str
    area_rtol: float | None
    wells: list[WellConfig]
    users: list[UserConfig]
    calibration_record: Path | None = None
    calibration_parameters: Path | None = None
    calibration_zones: Path | None = None
    calibration_pilot_points: dict | None = None  # {file, range, nugget}: MODFLOW 6 parameters by pilot point
    places_of_use: list[tuple[str, str]] = field(default_factory=list)
    # a place of use over several channels (B14): its name -> ((each channel's intake, weight), ...), the weights
    # summing to 1; each intake is one of places_of_use
    place_groups: dict = field(default_factory=dict)
    point_sources: list[tuple[str, str]] = field(default_factory=list)  # (name, channel or "res:<reservoir>")
    transfers: list[dict] = field(default_factory=list)  # name, from, to, capacity (operations.py)
    exchange: dict | None = None
    utilities: list[dict] = field(default_factory=list)
    rules: list[dict] = field(default_factory=list)
    outputs: dict = field(default_factory=dict)
    nextgen_run: Path | None = None
    rivers: dict | None = None
    mf6_builder_args: dict = field(default_factory=dict)
    transport: dict[str, dict] = field(default_factory=dict)  # species -> recharge, stream (kg m-3) [A], model
    salt: dict = field(default_factory=dict)  # species -> salt.Settings: chloride through land, aquifer and streams
    salt_conductance: dict | None = None  # {base, slopes: {species: uS/cm per mg/L}} (salt.conductance)
    recharge_source: str = "aquifer"   # or "hru"
    recharge_add: bool = False          # a recharge package Basin Ledger adds, for a model without one
    recharge_delay: dict | None = None  # [recharge.delay]: tau_days (one, or per zone with zones), or map; off if None
    recharge_uzf: dict | None = None  # [recharge.uzf]: package, cells, sy_tolerance, closure_rtol, uzt; off if None
    weather: dict | None = None        # kind -> CSV path, and change (weather.py)
    groundwater_to_soil: dict | None = None  # rule, cap, package (coupling/gwsoil.py)
    routing_fix: str | None = None     # [swatplus] routing_fix: swatplus-bmi's, into its start file; None unset
    channel_surface: str | None = None  # [swatplus] channel_surface: swatplus-bmi's ("swat", "land"); None unset
    # {"swatplus": library}: that model from its C++ wrapper, to test the wrapper (cppbmi.py). Not a setting of a study's
    # config: it changes who calls SWAT+ and nothing SWAT+ does
    cpp_libraries: dict = field(default_factory=dict)
    soil_cover: object | None = None   # soilcover.Settings: the soil cover SWAT+'s soil evaporation sees
    land_change: object | None = None  # landchange.Settings: HRUs' land use changed on dates; off if None
    soil_hold: object | None = None    # soilhold.Settings: soil layers held above freezing under snow; off if None
    plant_et_cn: object | None = None  # plantcn.Settings: SWAT2012's plant-ET curve number each day; off if None
    mf6_length_units: str | None = None  # the model's, where its DIS leaves them undefined (coupling/modflow6.py)
    mf6_time_units: str | None = None
    mf6_models: list[str] = field(default_factory=list)  # several groundwater models coupled together, the first first
    mf6_storage: dict | None = None  # sy, ss (per meter), iconvert: storage for a model handed over steady
    irrigation: dict[str, list[tuple[str, float]]] | None = None  # HRU -> its wells and shares (coupling/irrigation.py)
    lakes: list = field(default_factory=list)  # LakeConfig: a SWAT+ reservoir coupled to a LAK lake (coupling/lakes.py)
    sites: list = field(default_factory=list)  # SiteConfig: a nested SWMM site (coupling/swmm.py)
    forcing: dict = field(default_factory=dict)  # place -> an hourly CSV (forcing.py)
    start: dt.date | None = None  # [run] start: the run's first day (the surface model's start if not given)
    utc_offset: int | None = None  # [run] utc_offset: hours from UTC of the run's clock (its days), None if not stated
    mf6_steps: str = "daily"   # "daily": cut into one-day steps; "own": MODFLOW 6 at its own steps (round D)
    mf6_rules_on_step_heads: bool = False  # rules may read heads held from MODFLOW 6's last step (steps = "own")
    mf6_closure_rtol: float = 1e-6  # MODFLOW 6's daily (or step's) closure, as a share of its gross flow
    ground: list = field(default_factory=list)  # WellConfig: returns to the ground, into an aquifer cell (route ground:)
    # [[wellfields]]: a route over several wells by fixed shares (route wellfield:<name>): name -> {"well:<w>": share},
    # in the config's order, the shares summing to 1 (within SHARES_SUM)
    wellfields: dict = field(default_factory=dict)
    land: list = field(default_factory=list)    # LandConfig: water onto SWAT+'s fields, HRUs by weight (route land:)
    replay_record: Path | None = None   # [replay] record: the folder a run records its flow side into (replay.py)
    replay_precision: str = "float32"   # of MODFLOW 6's flows in the record: float32 or float64
    replay_mantissa_bits: int | None = None  # float32's mantissa rounded to these bits (replay.Precision)
    replay_specific_discharge: bool = True  # recorded, for dispersion
    mf6_record: Path | None = None   # [modflow6_record] record: the folder MODFLOW 6's daily inputs go to (mf6_record.py)
    mf6_record_precision: str = "float32"  # of the record's real values: float32 or float64
    mf6_record_chunk_days: int = 365  # days per file of the record, each a day a replay may start on
    budget_areas: list = field(default_factory=list)  # [budget] areas: files of areas, a budget for each (budget.py)
    riparian_et: dict | None = None  # [riparian_et]: cells (a path), width_m, extinction_depth, package, leaf_on (riparian.py)
    kettles: dict | None = None  # [kettles]: depressions, map (paths), share by class (coupling/kettles.py)
    grid: dict | None = None  # [grid]: network, basin_buses, without_water (grid.py)
    hechms: dict | None = None  # [hechms]: HEC-HMS through hechms-bmi (coupling/hechms.py)
    hecras: dict | None = None  # [hecras]: HEC-RAS through hecras-bmi (coupling/hecras.py)
    aermod: dict | None = None  # [aermod]: AERMOD through aermod-bmi (coupling/aermod.py)
    hspf: dict | None = None  # [hspf]: HSPF through hspf-bmi (coupling/hspf.py)
    link_rules: list = field(default_factory=list)  # links given by rule: each rule, its file and its shares (linkrules.py)
    # [checks]: SWAT+'s channels' own books (channels.py): "stop" (default), "warn" or "off", and their tolerance
    channel_water: str = "stop"
    channel_water_rtol: float = 2.0 ** -13   # channels.RTOL: 2,048 float32 roundoffs [A]
    channel_water_atol: float = 1e-3

    @property
    def surface(self) -> str | None:
        """The surface model, "swatplus" or "nextgen", or None for a run without one."""
        if self.nextgen_run:
            return "nextgen"
        return "swatplus" if self.swat_project else None

    @property
    def has_modflow6(self) -> bool:
        return bool(self.mf6_builder or self.mf6_workspace)

    @property
    def models(self) -> list[str]:
        """The hydrologic models a run of this example uses, for its calibration status."""
        return (([self.surface] if self.surface else []) + (["hechms"] if self.hechms else [])
                + (["hecras"] if self.hecras else []) + (["hspf"] if self.hspf else [])
                + (["modflow6"] if self.has_modflow6 else []))

    @property
    def folder(self) -> Path:
        return self.path.parent

    @property
    def calibration_status(self) -> str:
        """'calibrated' or 'screening' (no record, or a record that doesn't say calibrated)."""
        from .calibration import record_status
        return record_status(self.calibration_record, self.models)


PATHS_READ: list[str] | None = None   # while share.plan loads a config: the strings it reads as paths


def _path(base: Path, p: str) -> Path:
    if PATHS_READ is not None:
        PATHS_READ.append(p)
    if "{swatplus_refdata}" in p:
        p = p.replace("{swatplus_refdata}", str(swatplus_refdata()))
    p = p.replace("{nextgen_michigan}", str(nextgen_michigan()))
    p = p.replace("{cache}", str(cache_dir()))
    q = Path(p).expanduser()
    return q if q.is_absolute() else (base / q).resolve()


def _place_of_use(path: Path, x: dict) -> tuple[str, str]:
    """``[swatplus] places_of_use``'s entry: {name, channel} or {name, reservoir}, as (name, source) with a reservoir
    written "res:<reservoir>" (coupling/swatplus.py, ``place_source``)."""
    if "name" not in x or ("channel" in x) == ("reservoir" in x):
        raise ValueError(f"{path}: [swatplus] places_of_use: each needs a name and one of channel or reservoir; got "
                         f"{x}")
    return (x["name"], x["channel"]) if "channel" in x else (x["name"], "res:" + x["reservoir"])


def _places_of_use(path: Path, xs: list) -> dict:
    """``[swatplus] places_of_use``: each a place of its own, or one over several channels by weight (design 0028,
    B14: a small user drawing on the streams it lies along, not all on one outlet), an intake ``<name>_<i>`` on each
    channel, in the order given, and the place's route a group of them (``place_groups``)."""
    places, groups = [], {}
    for x in xs:
        if not isinstance(x, dict) or "channels" not in x:
            places.append(_place_of_use(path, x))
            continue
        where = f"{path}: [swatplus] places_of_use {x.get('name')!r}"
        chans = x["channels"]
        if set(x) - {"name", "channels"} or "name" not in x or not isinstance(chans, list) or not chans or any(
                not isinstance(c, dict) or set(c) != {"channel", "weight"} or isinstance(c["weight"], bool)
                or not isinstance(c["weight"], (int, float)) or c["weight"] <= 0 for c in chans):
            raise ValueError(f"{where}: over several channels it is {{name, channels = [{{channel, weight}}, ...]}}, "
                             "the weights above 0")
        total = sum(float(c["weight"]) for c in chans)
        subs = tuple((f"{x['name']}_{i}", float(c["weight"]) / total) for i, c in enumerate(chans, 1))
        places += [(s, str(c["channel"])) for (s, _), c in zip(subs, chans)]
        groups[x["name"]] = subs
    names = [n for n, _ in places] + list(groups)
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise ValueError(f"{path}: [swatplus] places_of_use: {dup} named twice (a place over several channels "
                         "names its intakes <name>_1, <name>_2, ...)")
    return {"places_of_use": places, "place_groups": groups}


def _point_source(path: Path, x: dict) -> tuple[str, str]:
    """``[swatplus] point_sources``' entry: {name, channel} or {name, reservoir}, as (name, destination) with a
    reservoir written "res:<reservoir>" (as a place of use's source)."""
    if not isinstance(x, dict) or "name" not in x or ("channel" in x) == ("reservoir" in x) or \
            set(x) - {"name", "channel", "reservoir"}:
        raise ValueError(f"{path}: [swatplus] point_sources: each needs a name and one of channel or reservoir; got "
                         f"{x}")
    return (x["name"], x["channel"]) if "channel" in x else (x["name"], "res:" + x["reservoir"])


def _transfer(path: Path, x: dict) -> dict:
    """A [[transfers]] table (operations.py)."""
    if not isinstance(x, dict) or not {"name", "from", "to", "capacity"} <= set(x) or \
            set(x) - {"name", "from", "to", "capacity", "concentration", "timing", "owed_tolerance"}:
        raise ValueError(f"{path}: [[transfers]]: each has name, from (a SWAT+ intake), to (a point source, outfall: "
                         f"or offsite:) and capacity (m3 s-1), and may have concentration = {{<species> = kg m-3}}, "
                         f"timing (next_day or same_day) and owed_tolerance; got "
                         f"{sorted(x) if isinstance(x, dict) else x!r}")
    if x.get("timing", "next_day") not in ("next_day", "same_day"):
        raise ValueError(f"{path}: transfer {x['name']!r}: timing is next_day or same_day; got {x['timing']!r}")
    tol = x.get("owed_tolerance", 0.01)
    if isinstance(tol, bool) or not isinstance(tol, (int, float)) or tol < 0:
        raise ValueError(f"{path}: transfer {x['name']!r}: owed_tolerance is a share, 0 or more; got {tol!r}")
    conc = x.get("concentration", {})
    if not isinstance(conc, dict) or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0
                                             for v in conc.values()):
        raise ValueError(f"{path}: transfer {x['name']!r}: concentration is {{<species> = kg m-3 >= 0}}")
    if not str(x["from"]).startswith(("swat:place_of_use:", "well:")):
        raise ValueError(f"{path}: transfer {x['name']!r}: from is a SWAT+ intake (swat:place_of_use:<name>), on a "
                         f"channel or a reservoir, or a well (well:<name>, B9); got {x['from']!r}")
    if not str(x["to"]).startswith(("swat:point_source:", "outfall:", "offsite:")):
        raise ValueError(f"{path}: transfer {x['name']!r}: to is a point source (swat:point_source:<name>), "
                         f"outfall: or offsite:; got {x['to']!r}")
    if isinstance(x["capacity"], bool) or not isinstance(x["capacity"], (int, float)) or x["capacity"] < 0:
        raise ValueError(f"{path}: transfer {x['name']!r}: capacity is a rate, m3 s-1 >= 0")
    return {"name": x["name"], "from": x["from"], "to": x["to"], "capacity": float(x["capacity"]),
            "concentration": {k: float(v) for k, v in conc.items()},
            **({"timing": x["timing"]} if "timing" in x else {}),
            **({"owed_tolerance": float(x["owed_tolerance"])} if "owed_tolerance" in x else {})}


def _checks(path: Path, ck: dict) -> dict:
    """``[checks]``: SWAT+'s channels' own books (channels.py), on unless said otherwise."""
    from .channels import ATOL, MODES, RTOL
    if not isinstance(ck, dict) or set(ck) - {"channel_water", "channel_water_rtol", "channel_water_atol"}:
        raise ValueError(f"{path}: [checks] takes channel_water, channel_water_rtol and channel_water_atol; got "
                         f"{sorted(ck) if isinstance(ck, dict) else ck!r}")
    mode = ck.get("channel_water", "stop")
    if mode not in MODES:
        raise ValueError(f"{path}: [checks] channel_water is one of {', '.join(repr(m) for m in MODES)}; got {mode!r}")
    out = {"channel_water": mode}
    for key, default in (("channel_water_rtol", RTOL), ("channel_water_atol", ATOL)):
        v = ck.get(key, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (v >= 0) or v == float("inf"):
            raise ValueError(f"{path}: [checks] {key} is a number >= 0; got {v!r}")
        out[key] = float(v)
    return out


def load(path: str | Path, engines: bool = True) -> ExampleConfig:
    """An example's config, checked. ``engines = False`` reads one to describe it (compose.py), on a machine without
    HEC-HMS or HEC-RAS: a slot whose program isn't given is None there, and can't be run. A SWMM site may have no outfalls
    linked yet."""
    path = Path(path).resolve()
    with open(path, "rb") as f:
        c = tomllib.load(f)
    base = path.parent
    known = {"name", "description", "run", "swatplus", "modflow6", "recharge", "wells", "users", "calibration",
             "exchange", "utilities", "rules", "outputs", "nextgen", "rivers", "transport", "weather",
             "groundwater_to_soil", "irrigation", "lakes", "salt", "replay", "ground", "transfers", "land",
             "soil_cover", "soil_hold", "plant_et_cn", "budget", "riparian_et", "sites", "forcing", "kettles", "grid", "checks", "hechms", "hecras",
             "aermod", "modflow6_record", "wellfields", "land_change", "hspf"}
    if set(c) - known:
        raise ValueError(f"{path}: unknown sections {sorted(set(c) - known)}")
    mf = c.get("modflow6", {})
    if "model" in mf and "models" in mf:
        raise ValueError(f"{path}: [modflow6] takes model (one) or models (several coupled together), not both")
    models = mf.get("models", [])
    if "models" in mf and (not isinstance(models, list) or not models or not all(isinstance(m, str) for m in models)):
        raise ValueError(f"{path}: [modflow6] models is a list of the groundwater models' names; got {models!r}")
    st = mf.get("storage")
    if st is not None and (not isinstance(st, dict) or set(st) - {"sy", "ss", "iconvert"}):
        raise ValueError(f"{path}: [modflow6] storage takes sy, ss (per meter) and iconvert; got {st!r}")
    if "modflow6" in c and bool(mf.get("builder")) == bool(mf.get("workspace")):
        raise ValueError(f"{path}: [modflow6] needs one of builder or workspace")
    from .coupling.modflow6 import DAYS, METERS
    for key, known in (("length_units", METERS), ("time_units", DAYS)):
        if key in mf and mf[key] not in known:
            raise ValueError(f"{path}: [modflow6] {key} = {mf[key]!r}; one of {', '.join(known)}")
    steps = mf.get("steps", "daily")
    if steps not in ("daily", "own"):
        raise ValueError(f"{path}: [modflow6] steps is \"daily\" (cut into one-day steps) or \"own\" (the model's "
                         f"own steps); got {steps!r}")
    if steps == "own":
        # links that feed back each day stay daily (docs/components-and-links.md, section 7)
        daily_only = [s for s in ("exchange", "rivers", "transport", "groundwater_to_soil", "irrigation", "lakes",
                                  "ground", "riparian_et", "budget", "salt", "replay", "modflow6_record") if s in c]
        if daily_only:
            raise ValueError(f"{path}: {', '.join(f'[{s}]' for s in daily_only)} exchange with MODFLOW 6 every day; "
                             "with [modflow6] steps = \"own\" only one-way links (recharge, wells) step with it")
        heads = [r.get("name", r.get("kind")) for r in c.get("rules", []) if r.get("kind") == "drawdown_limit"]
        if heads and not mf.get("rules_on_step_heads", False):
            raise ValueError(f"{path}: rules {heads} read heads, which with [modflow6] steps = \"own\" are held from "
                             "the end of its last step; say so with [modflow6] rules_on_step_heads = true")
    if "rules_on_step_heads" in mf and steps != "own":
        raise ValueError(f"{path}: [modflow6] rules_on_step_heads is for steps = \"own\"")
    if "swatplus" in c and "nextgen" in c:
        raise ValueError(f"{path}: one surface model, [swatplus] or [nextgen], not both")
    hec = [s for s in ("hechms", "hecras") if s in c]
    if hec and ("swatplus" in c or "nextgen" in c):  # one owner of the land and the channels (docs/design/hec-slots.md)
        raise ValueError(f"{path}: {' and '.join(f'[{s}]' for s in hec)} take the surface model's place: a run has "
                         "them or [swatplus]/[nextgen], not both (docs/design/hec-slots.md, decision 1)")
    beside = [s for s in HSPF_NOT_BESIDE if s in c]
    if "hspf" in c and "forcing" in c and not (isinstance(c["hspf"], dict) and c["hspf"].get("met")):
        raise ValueError(f"{path}: [forcing] beside [hspf] needs [hspf] met, the UCI's weather datasets from it: "
                         "without it HSPF reads other weather, and a run has one forcing (docs/design/hspf-slot.md, "
                         "choice 1)")
    if "hspf" in c and beside:   # docs/design/hspf-slot.md: HSPF alone in this round
        raise ValueError(f"{path}: [hspf] beside {', '.join(f'[{s}]' for s in beside)} isn't built: HSPF holds the "
                         "land and the reaches, beside MODFLOW 6 at most "
                         "(docs/design/hspf-slot.md, Choices)")
    if "hspf" in c and "modflow6" in c and mf.get("steps", "daily") != "daily":
        raise ValueError(f"{path}: [hspf] beside [modflow6] steps it daily (docs/design/hspf-slot.md)")
    if hec and "modflow6" in c and mf.get("steps", "daily") != "daily":
        raise ValueError(f"{path}: {' and '.join(f'[{s}]' for s in hec)} beside [modflow6] steps it daily "
                         "(docs/design/mf6-beside-hec.md)")
    run = c.get("run", {})
    # a misspelt setting would be ignored and the run go on without it (step = "own" running daily)
    for section, keys, given in (("run", {"folder", "start", "days", "utc_offset"}, run),
                                 ("modflow6", {"builder", "builder_args", "workspace", "model", "models", "storage",
                                               "length_units", "time_units", "steps", "rules_on_step_heads",
                                               "closure_rtol"}, mf)):
        if set(given) - keys:
            raise ValueError(f"{path}: [{section}] unknown settings {sorted(set(given) - keys)} (it takes "
                             f"{', '.join(sorted(keys))})")
    if "days" in run and (isinstance(run["days"], bool) or not isinstance(run["days"], int) or run["days"] < 1):
        raise ValueError(f"{path}: [run] days is a whole number of days, 1 or more; got {run['days']!r}")
    utc_offset = run.get("utc_offset")
    if utc_offset is not None and (isinstance(utc_offset, bool) or not isinstance(utc_offset, int)
                                   or not -12 <= utc_offset <= 14):
        raise ValueError(f"{path}: [run] utc_offset is whole hours from UTC, -12 to 14 (-5: a Michigan gage's local "
                         f"standard time); got {utc_offset!r}")
    if "nextgen" in c and utc_offset is None:
        raise ValueError(f"{path}: [run] utc_offset is needed with [nextgen]: its hours are UTC, and the run's days are "
                         "the calibration observations' (USGS daily values: the gage's local standard time, -5 in "
                         "Michigan, -6 in central Texas)")
    start = run.get("start")
    if start is not None:
        if isinstance(start, dt.datetime) or not isinstance(start, dt.date):
            raise ValueError(f"{path}: [run] start is a date (start = 2010-01-01); got {start!r}")
    if "swatplus" not in c and "nextgen" not in c:
        # no surface model: the run's clock is its own, and every link to a surface model is refused here
        if start is None or not int(run.get("days", 0)) > 0:
            raise ValueError(f"{path}: a run without a surface model gives [run] start and days")
        needs = [s for s in ("exchange", "rivers", "transport", "weather", "groundwater_to_soil", "irrigation", "lakes",
                             "salt", "transfers", "land", "soil_cover", "soil_hold", "plant_et_cn", "riparian_et",
                             "replay", "land_change") if s in c]
        if (hec or "hspf" in c) and "links" in c.get("exchange", {}):
            needs.remove("exchange")   # the exchange to HEC's or HSPF's routes (design/mf6-beside-hec.md, hspf-slot.md)
        if needs:
            raise ValueError(f"{path}: {', '.join(f'[{s}]' for s in needs)} need a surface model ([swatplus] or "
                             "[nextgen]); this run has none")
        hms_rch = c.get("hechms", {}).get("recharge") == "modflow6"  # HEC-HMS's recharge onto MODFLOW 6's cells
        hspf_rch = c.get("hspf", {}).get("recharge") == "modflow6"   # HSPF's IGWI onto them
        if hspf_rch:
            rch_left = set(c.get("recharge", {})) - {"package", "add", "map", "area_check", "area_rtol", "delay"}
            if rch_left:
                raise ValueError(f"{path}: with HSPF's recharge, [recharge] takes package, map, area_check, area_rtol "
                                 f"and delay; {sorted(rch_left)} aren't built beside HSPF")
            if not c.get("recharge", {}).get("map"):
                raise ValueError(f"{path}: [hspf] recharge = \"modflow6\" needs [recharge] map, each pervious "
                                 "segment's cells (docs/design/hspf-slot.md, link 1)")
        elif hms_rch:
            rch_left = set(c.get("recharge", {})) - {"package", "add", "map", "area_check", "area_rtol", "delay"}
            if rch_left:
                raise ValueError(f"{path}: with HEC-HMS's recharge, [recharge] takes package, map, area_check, "
                                 f"area_rtol and delay; {sorted(rch_left)} aren't built beside HEC-HMS")
            if not c.get("recharge", {}).get("map"):
                raise ValueError(f"{path}: [hechms] recharge = \"modflow6\" needs [recharge] map, each subbasin's "
                                 "cells (docs/design/mf6-beside-hec.md)")
            if any(s.get("recharge_map") for s in c.get("sites", [])):
                raise ValueError(f"{path}: a site's recharge_map beside HEC-HMS's recharge isn't built: both would set "
                                 "the one [recharge] package")
        else:
            rch_left = set(c.get("recharge", {})) - {"package", "add"}
            if rch_left:
                raise ValueError(f"{path}: without a surface model, [recharge] names only the package the sites' "
                                 f"recharge goes to (package, add); {sorted(rch_left)} map a surface model's recharge")
            if "recharge" in c and not c.get("sites"):
                raise ValueError(f"{path}: [recharge] without a surface model is for [[sites]]' recharge, HEC-HMS's "
                                 "([hechms] recharge = \"modflow6\") or HSPF's ([hspf] recharge = \"modflow6\"); this "
                                 "run has none")
    sw = c.get("swatplus", {})
    if "routing_fix" in sw:
        from .coupling.swatplus import ROUTING_FIXES
        if sw["routing_fix"] not in ROUTING_FIXES:
            raise ValueError(f"{path}: [swatplus] routing_fix is one of {ROUTING_FIXES}; got {sw['routing_fix']!r}")
    if "channel_surface" in sw:
        from .coupling.swatplus import CHANNEL_SURFACES
        if sw["channel_surface"] not in CHANNEL_SURFACES:
            raise ValueError(f"{path}: [swatplus] channel_surface is one of {CHANNEL_SURFACES}; "
                             f"got {sw['channel_surface']!r}")
    rch = c.get("recharge", {})
    if rch.get("source", "aquifer") not in ("aquifer", "hru"):
        raise ValueError(f"{path}: [recharge] source must be aquifer or hru")
    if rch.get("source") == "hru" and "nextgen" in c:
        raise ValueError(f"{path}: [recharge] source = hru needs SWAT+'s HRUs; a NextGen run gives catchments")
    weather = None
    if "weather" in c:
        from .weather import CHANGES, KINDS
        wx = c["weather"]
        if "nextgen" in c:
            raise ValueError(f"{path}: [weather] writes SWAT+'s gage records; a replayed NextGen run has its own forcing")
        if set(wx) - set(KINDS) - {"change"}:
            raise ValueError(f"{path}: [weather] unknown settings {sorted(set(wx) - set(KINDS) - {'change'})}")
        if set(wx.get("change", {})) - CHANGES:
            raise ValueError(f"{path}: [weather.change] unknown settings {sorted(set(wx['change']) - CHANGES)} "
                             f"(one of {sorted(CHANGES)})")
        weather = {k: _path(base, v) for k, v in wx.items() if k != "change"}
        weather["change"] = dict(wx.get("change", {}))
    gs = c.get("groundwater_to_soil")
    if gs is not None:
        from .coupling.gwsoil import CAPS, RULES
        missing = [k for k in ("rule", "cap", "package") if k not in gs]
        if missing:
            raise ValueError(f"{path}: [groundwater_to_soil] needs {missing}: the rule and the cap have no default")
        own = {"held_lateral", "top_tolerance", "land_surface", "cell_land_surface", "modflow6_top"}
        piece = gs.get("drains", "cell") == "piece"  # a drain per HRU piece (docs/design.md, A soil drain per HRU piece)
        known = ({"rule", "cap", "package", "drains"} | (own if gs.get("rule") == "water_table" else set())
                 | ({"land_surface"} if piece else set()))
        if set(gs) - known:
            raise ValueError(f"{path}: [groundwater_to_soil] unknown settings {sorted(set(gs) - known)}"
                             + (" (held_lateral, top_tolerance, land_surface, cell_land_surface and modflow6_top are "
                                "water_table's)"
                                if set(gs) & own else ""))
        if gs["rule"] not in RULES or gs["cap"] not in CAPS:
            raise ValueError(f"{path}: [groundwater_to_soil] rule is one of {RULES}, cap one of {CAPS}")
        from .coupling.gwsoil import DRAINS
        if gs.get("drains", "cell") not in DRAINS:
            raise ValueError(f"{path}: [groundwater_to_soil] drains is one of {DRAINS}")
        if piece:
            if gs["rule"] == "gwflow" or (gs["rule"] == "water_table"
                                          and gs.get("modflow6_top", "profile_bottom") != "land_surface"):
                raise ValueError(f'{path}: [groundwater_to_soil] drains = "piece" is rule = "drain"\'s, or '
                                 '"water_table"\'s with modflow6_top = "land_surface"')
            if gs["rule"] == "drain" and gs["cap"] == "room":
                raise ValueError(f'{path}: [groundwater_to_soil] drains = "piece" with rule = "drain" takes '
                                 "cap = \"none\": the raised drain per piece isn't built")
            if "land_surface" not in gs or "cell_land_surface" in gs:
                raise ValueError(f'{path}: [groundwater_to_soil] drains = "piece" needs land_surface, a file of each '
                                 "map row's land surface (object, the cell, land_m), and no cell_land_surface")
            with_ = [k for k in ("transport", "salt", "replay") if k in c]
            if with_:
                raise ValueError(f'{path}: [groundwater_to_soil] drains = "piece" is not built with '
                                 f"{', '.join('[' + k + ']' for k in with_)} yet")
            if str(rch.get("map", "")).startswith("all:"):
                raise ValueError(f'{path}: [groundwater_to_soil] drains = "piece" needs a recharge map of cells (a '
                                 'CSV), not "all:"')
            gs = dict(gs, land_surface=_path(base, gs["land_surface"]))
        if gs["rule"] == "water_table":
            from .coupling.gwsoil import HELD_LATERAL
            if gs.get("held_lateral", "none") not in HELD_LATERAL:
                raise ValueError(f"{path}: [groundwater_to_soil] held_lateral is one of {HELD_LATERAL}")
            from .coupling.gwsoil import MODFLOW6_TOPS
            top = gs.get("modflow6_top", "profile_bottom")
            if top not in MODFLOW6_TOPS:
                raise ValueError(f"{path}: [groundwater_to_soil] modflow6_top is one of {MODFLOW6_TOPS}")
            profile = [k for k in ("top_tolerance", "land_surface", "cell_land_surface") if k in gs
                       and not (piece and k == "land_surface")]
            if top == "land_surface" and profile:
                raise ValueError(f'{path}: [groundwater_to_soil] {", ".join(profile)} describe MODFLOW 6\'s top at the '
                                 'profile\'s bottom; with modflow6_top = "land_surface" the top is the land surface')
            tol = gs.get("top_tolerance", 1.0)
            if isinstance(tol, bool) or not isinstance(tol, (int, float)) or not tol > 0:
                raise ValueError(f"{path}: [groundwater_to_soil] top_tolerance is a positive number of metres")
            if "cell_land_surface" in gs and "land_surface" not in gs:
                raise ValueError(f"{path}: [groundwater_to_soil] cell_land_surface goes with a land_surface file "
                                 "per map row")
            for k in ("land_surface", "cell_land_surface"):
                if k in gs and not (piece and k == "land_surface"):  # a piece's already resolved
                    gs = dict(gs, **{k: _path(base, gs[k])})
            with_ = [k for k in ("transport", "salt", "replay") if k in c]
            if with_:
                raise ValueError(f'{path}: [groundwater_to_soil] rule = "water_table" is not built with '
                                 f"{', '.join('[' + k + ']' for k in with_)} yet: the water no layer takes goes back "
                                 "as recharge, and its mass isn't carried")
        if rch.get("source") != "hru" or "exchange" not in c or "modflow6" not in c or "swatplus" not in c:
            raise ValueError(f"{path}: [groundwater_to_soil] needs SWAT+, MODFLOW 6, [recharge] source = \"hru\" (the "
                             "HRU map) and the two-way [exchange] (SWAT+'s aquifers passing recharge through)")
    land_change = None
    if "land_change" in c:
        from .coupling.landchange import settings as land_change_settings
        if "swatplus" not in c:
            raise ValueError(f"{path}: [land_change] changes SWAT+'s HRUs' land use; a replayed NextGen run has none")
        land_change = land_change_settings(str(path), base, c["land_change"])
    soil_cover = None
    if "soil_cover" in c:
        from .coupling.soilcover import settings
        if "swatplus" not in c:
            raise ValueError(f"{path}: [soil_cover] sets SWAT+'s soil cover; a replayed NextGen run has none")
        soil_cover = settings(str(path), c["soil_cover"])
    soil_hold = None
    if "soil_hold" in c:
        from .coupling.soilhold import settings as hold_settings
        if "swatplus" not in c:
            raise ValueError(f"{path}: [soil_hold] sets SWAT+'s soil temperature; a replayed NextGen run has none")
        soil_hold = hold_settings(str(path), c["soil_hold"])
    plant_et_cn = None
    if "plant_et_cn" in c:
        from .coupling.plantcn import settings as plant_cn_settings
        if "swatplus" not in c:
            raise ValueError(f"{path}: [plant_et_cn] sets SWAT+'s daily curve number; a replayed NextGen run has none")
        plant_et_cn = plant_cn_settings(str(path), c["plant_et_cn"])
    transport = c.get("transport", {})
    salt = {}
    salt_conductance = None
    for sp, st in c.get("salt", {}).items():
        from .salt import Settings
        if sp == "conductance":
            salt_conductance = st
            continue
        if sp not in transport:
            raise ValueError(f"{path}: [salt.{sp}] carries {sp} through the aquifer's transport model: it needs "
                             f"[transport.{sp}]")
        if set(transport[sp]) & {"recharge", "stream", "point_sources"}:
            raise ValueError(f"{path}: [transport.{sp}]'s recharge, stream and point sources come from [salt.{sp}]; "
                             "remove them")
        if set(transport[sp]) - {"model", "et_takes_mass"}:
            raise ValueError(f"{path}: [transport.{sp}] unknown settings "
                             f"{sorted(set(transport[sp]) - {'model', 'et_takes_mass'})}")
        if "swatplus" not in c or "modflow6" not in c or rch.get("source") != "hru" or "exchange" not in c:
            raise ValueError(f"{path}: [salt.{sp}] needs SWAT+, MODFLOW 6, [recharge] source = \"hru\" (the "
                             "recharge's mass is placed HRU by HRU) and the two-way [exchange]")
        salt[sp] = Settings.from_config(sp, st, base)
    if salt_conductance is not None:
        if not isinstance(salt_conductance, dict) or set(salt_conductance) != {"base", "slopes"} \
                or not isinstance(salt_conductance["slopes"], dict):
            raise ValueError(f"{path}: [salt] conductance is {{base = uS/cm, slopes = {{<species> = uS/cm per mg/L}}}}")
        unknown = sorted(set(salt_conductance["slopes"]) - set(salt))
        if unknown or not salt_conductance["slopes"]:
            raise ValueError(f"{path}: [salt] conductance slopes name species with no [salt.<species>]: {unknown}")
        salt_conductance = {"base": float(salt_conductance["base"]),
                            "slopes": {k: float(v) for k, v in salt_conductance["slopes"].items()}}
    for sp, t in transport.items():
        if sp in salt:
            continue
        if not isinstance(t, dict) or "recharge" not in t:
            raise ValueError(f"{path}: [transport.{sp}] needs recharge (kg m-3, or \"swatplus\")")
        known = {"recharge", "stream", "model", "surface", "point_sources", "et_takes_mass", "sources", "multipliers"}
        if set(t) - known:
            raise ValueError(f"{path}: [transport.{sp}] unknown settings {sorted(set(t) - known)}")
        if "sources" in t or "multipliers" in t:  # land sources into the recharge (surface_mass.LandSources)
            from .salt import _land_source
            if t.get("recharge") != "swatplus" or rch.get("source") != "hru":
                raise ValueError(f"{path}: [transport.{sp}] sources go into each HRU's recharge with SWAT+'s leached "
                                 "mass: they need recharge = \"swatplus\" and [recharge] source = \"hru\"")
            t["sources"] = [_land_source(sp, x, base) for x in t.get("sources", [])]
            names = [x.name for x in t["sources"]]
            if len(set(names)) != len(names):
                raise ValueError(f"{path}: [transport.{sp}] sources: each needs a name of its own")
            if any(x.timing == "fertilizer" for x in t["sources"]):
                raise ValueError(f"{path}: [transport.{sp}] sources: timing is \"uniform\" or 12 monthly weights "
                                 "(SWAT+ applies its own fertilizer)")
            mult = t.get("multipliers", {})
            groups = {x.group for x in t["sources"]}
            if not isinstance(mult, dict) or set(mult) - groups:
                raise ValueError(f"{path}: [transport.{sp}] multipliers: no source group "
                                 f"{sorted(set(mult) - groups) if isinstance(mult, dict) else mult} "
                                 f"(groups: {sorted(groups)})")
            t["multipliers"] = {k: float(v) for k, v in mult.items()}
        if "point_sources" in t:
            t["point_sources"] = _concentrations(path, f"[transport.{sp}] point_sources", t["point_sources"])
        if "stream" in t and "exchange" not in c:
            raise ValueError(f"{path}: [transport.{sp}] stream needs the two-way [exchange]")
        if "exchange" in c and "stream" not in t:
            raise ValueError(f"{path}: [transport.{sp}] needs stream (kg m-3, or \"swatplus\"): the coupled rivers' "
                             "losses carry it")
        for k in ("recharge", "stream"):
            v = t.get(k)
            if isinstance(v, str) and v != "swatplus" or isinstance(v, bool):
                raise ValueError(f"{path}: [transport.{sp}] {k} is a concentration (kg m-3) or \"swatplus\"")
        from_swat = "swatplus" in (t.get("recharge"), t.get("stream"))
        if from_swat or "surface" in t:
            t.setdefault("surface", sp)
            from .coupling.surface_mass import SPECIES
            if t["surface"] not in SPECIES:
                raise ValueError(f"{path}: [transport.{sp}] surface is SWAT+'s species, one of {SPECIES} "
                                 "(swatplus-bmi's names)")
            if "swatplus" not in c:
                raise ValueError(f"{path}: [transport.{sp}] carries SWAT+'s {t['surface']}: it needs [swatplus]")
        if any(isinstance(x, dict) and x.get("surface") == t.get("surface") and o != sp and t.get("surface")
               for o, x in transport.items()):
            raise ValueError(f"{path}: [transport.{sp}]: two species carry SWAT+'s {t['surface']}")
    for sp, t in transport.items():
        if isinstance(t, dict) and not isinstance(t.get("et_takes_mass", False), bool):
            raise ValueError(f"{path}: [transport.{sp}] et_takes_mass is true or false")
    irrigation = None
    if "irrigation" in c:
        from .coupling.irrigation import read_map
        ir = c["irrigation"]
        if set(ir) != {"wells"}:
            raise ValueError(f"{path}: [irrigation] takes wells (a list of {{hru, well, share}}, or a CSV file "
                             "with those columns)")
        if "swatplus" not in c or "modflow6" not in c:
            raise ValueError(f"{path}: [irrigation] pumps SWAT+'s irrigation from MODFLOW 6's wells; it needs both")
        irrigation = read_map(base, ir["wells"])
        named = {w["name"] for w in c.get("wells", [])}
        missing = sorted({w for ws in irrigation.values() for w, _ in ws} - named)
        if missing:
            raise ValueError(f"{path}: [irrigation] wells {missing} aren't in [[wells]]")
    lakes = []
    if c.get("lakes"):
        from .coupling.lakes import FORMS, LakeConfig
        if "swatplus" not in c or "modflow6" not in c:
            raise ValueError(f"{path}: [[lakes]] couple SWAT+'s reservoirs to MODFLOW 6's lakes; they need both")
        for lk in c["lakes"]:
            if set(lk) - {"reservoir", "package", "lake", "form", "model"} or "reservoir" not in lk or \
                    "package" not in lk:
                raise ValueError(f"{path}: each [[lakes]] has reservoir and package, and may have lake (1-based) and "
                                 f"form; got {sorted(lk)}")
            if lk.get("form", "active") not in FORMS:
                raise ValueError(f"{path}: [[lakes]] {lk['reservoir']}: form is one of {', '.join(FORMS)}")
            lakes.append(LakeConfig(lk["reservoir"], lk["package"], int(lk.get("lake", 1)), lk.get("form", "active"),
                                    lk.get("model")))
    rp = c.get("replay", {})
    if set(rp) - {"record", "precision", "mantissa_bits", "specific_discharge"} or ("replay" in c and "record" not in rp):
        raise ValueError(f"{path}: [replay] takes record (a folder), precision (float32 or float64), mantissa_bits "
                         "and specific_discharge")
    if "mantissa_bits" in rp and (rp.get("precision", "float32") != "float32"
                                  or not isinstance(rp["mantissa_bits"], int) or not 8 <= rp["mantissa_bits"] <= 23):
        raise ValueError(f"{path}: [replay] mantissa_bits (8 to 23) rounds float32's mantissa")
    if rp.get("precision", "float32") not in ("float32", "float64"):
        raise ValueError(f"{path}: [replay] precision is \"float32\" or \"float64\"")
    if rp and ("swatplus" not in c or "modflow6" not in c):
        raise ValueError(f"{path}: [replay] records a coupled SWAT+ and MODFLOW 6 run; it needs both")
    mr = c.get("modflow6_record", {})
    if "modflow6_record" in c and (set(mr) - {"record", "precision", "chunk_days"} or "record" not in mr):
        raise ValueError(f"{path}: [modflow6_record] takes record (a folder), precision (float32 or float64) and "
                         "chunk_days")
    if not isinstance(mr.get("chunk_days", 365), int) or isinstance(mr.get("chunk_days"), bool) \
            or mr.get("chunk_days", 365) < 1:
        raise ValueError(f"{path}: [modflow6_record] chunk_days is a whole number of days (365 by default)")
    if mr.get("precision", "float32") not in ("float32", "float64"):
        raise ValueError(f"{path}: [modflow6_record] precision is \"float32\" or \"float64\"")
    if mr and "modflow6" not in c:
        raise ValueError(f"{path}: [modflow6_record] records MODFLOW 6's inputs; the run has no [modflow6]")
    _hec_links(path, c)
    ex_lakes = c.get("exchange", {}).get("lakes")
    if ex_lakes is not None and (not isinstance(ex_lakes, dict) or set(ex_lakes) != {"package", "map"}):
        raise ValueError(f"{path}: [exchange] lakes is {{package = \"<a RIV package>\", map = \"<a map>\"}}")
    for h in c.get("outputs", {}).get("heads", []):
        _cell(path, f"[outputs] heads {h.get('name')!r}", h.get("cell"))
    for r in c.get("rules", []):
        if r.get("kind") == "drawdown_limit":
            _cell(path, f"rule {r.get('name', r['kind'])!r}", r.get("cell"))
    checks = _checks(path, c.get("checks", {}))
    bd = c.get("budget", {})
    if "budget" in c:
        if set(bd) != {"areas"}:
            raise ValueError(f"{path}: [budget] takes areas (a CSV of areas, or a list of them); got {sorted(bd)}")
        if "modflow6" not in c:
            raise ValueError(f"{path}: [budget] areas are budgets of MODFLOW 6's groundwater; they need [modflow6]")
        if models and len(models) > 1:
            raise ValueError(f"{path}: [budget] areas are built on one groundwater model, not several coupled "
                             "together (yet)")
        files = bd["areas"] if isinstance(bd["areas"], list) else [bd["areas"]]
        if not files or not all(isinstance(x, str) for x in files):
            raise ValueError(f"{path}: [budget] areas is a CSV file of areas, or a list of them")
    riparian = _riparian(path, base, c)
    kettles = _kettles(path, base, c)
    users = [_user(path, base, u) for u in c.get("users", [])]
    from .coupling.swmm import site_config
    sites = [site_config(path, base, s, _path, runs=engines) for s in c.get("sites", [])]
    if len({s.name for s in sites}) != len(sites):
        raise ValueError(f"{path}: [[sites]] names must differ")
    forcing = c.get("forcing", {})
    if not isinstance(forcing, dict) or not all(isinstance(v, str) for v in forcing.values()):
        raise ValueError(f"{path}: [forcing] is a table of place = an hourly CSV")
    surface = "swatplus" in c or "nextgen" in c
    for s in sites:
        for g, src in s.rain.items():
            if src.startswith("forcing:") and src[8:] not in forcing:
                raise ValueError(f"{path}: site {s.name!r} gage {g}: no [forcing] place {src[8:]!r}")
            if src == "swatplus" and "swatplus" not in c:
                raise ValueError(f"{path}: site {s.name!r} gage {g}: rain from SWAT+ needs [swatplus]")
    fed_users(c.get("utilities", []), users, f"{path}: ")
    for u in users:
        f = u.forcing or {}
        if f.get("source") == "forcing":
            if surface:
                raise ValueError(f"{path}: user {u.name!r}: with a surface model a user takes its weather from it "
                                 "(source = \"swatplus\" or \"nextgen\"), so the run has one forcing")
            if f.get("place") not in forcing:
                raise ValueError(f"{path}: user {u.name!r}: no [forcing] place {f.get('place')!r}")
    cfg = ExampleConfig(
        path=path, name=c["name"], description=c.get("description", ""),
        run_folder=_path(base, c.get("run", {}).get("folder", f"runs/{c['name']}")),
        days=int(c.get("run", {}).get("days", 0)),
        start=start,
        utc_offset=utc_offset,
        mf6_steps=steps,
        mf6_rules_on_step_heads=_flag(path, "[modflow6] rules_on_step_heads", mf.get("rules_on_step_heads", False)),
        mf6_closure_rtol=_closure_rtol(path, mf.get("closure_rtol", 1e-6)),
        swat_project=_path(base, sw["project"]) if sw else None,
        mf6_builder=mf.get("builder"),
        mf6_workspace=_path(base, mf["workspace"]) if mf.get("workspace") else None,
        mf6_model=models[0] if models else mf.get("model", "gwf"),
        mf6_models=list(models),
        mf6_storage=dict(st) if st is not None else None,
        recharge_package=rch.get("package", "rch"),
        recharge_map=rch.get("map", ""),
        recharge_add=_flag(path, "[recharge] add", rch.get("add", False)),
        area_rtol=None if rch.get("area_check", True) is False else float(rch.get("area_rtol", 1e-6)),
        wells=[_well(path, w) for w in c.get("wells", [])],
        users=users,
        calibration_record=_path(base, c["calibration"]["record"]) if c.get("calibration", {}).get("record") else None,
        calibration_parameters=(_path(base, c["calibration"]["parameters"])
                                if c.get("calibration", {}).get("parameters") else None),
        calibration_zones=_path(base, c["calibration"]["zones"]) if c.get("calibration", {}).get("zones") else None,
        calibration_pilot_points=_pilot_points(path, base, c.get("calibration", {}).get("pilot_points")),
        **_places_of_use(path, sw.get("places_of_use", [])),
        point_sources=[_point_source(path, x) for x in sw.get("point_sources", [])],
        transfers=[_transfer(path, x) for x in c.get("transfers", [])],
        exchange=c.get("exchange"),
        utilities=c.get("utilities", []),
        rules=c.get("rules", []),
        outputs=c.get("outputs", {}),
        **checks,
        nextgen_run=_path(base, c["nextgen"]["run"]) if "nextgen" in c else None,
        rivers=c.get("rivers"),
        mf6_builder_args=mf.get("builder_args", {}),
        mf6_length_units=mf.get("length_units"),
        mf6_time_units=mf.get("time_units"),
        transport={sp: dict(t) for sp, t in transport.items()},
        salt=salt,
        salt_conductance=salt_conductance,
        recharge_source=rch.get("source", "aquifer"),
        recharge_delay=_recharge_delay(path, base, rch.get("delay"), c),
        recharge_uzf=_recharge_uzf(path, base, rch.get("uzf"), c),
        weather=weather,
        groundwater_to_soil=dict(gs) if gs is not None else None,
        routing_fix=sw.get("routing_fix"),
        channel_surface=sw.get("channel_surface"),
        soil_cover=soil_cover,
        land_change=land_change,
        soil_hold=soil_hold,
        plant_et_cn=plant_et_cn,
        irrigation=irrigation,
        lakes=lakes,
        ground=[_ground(path, g) for g in c.get("ground", [])],
        wellfields=_wellfields(path, c),
        land=[_land(path, x) for x in c.get("land", [])],
        replay_record=_path(base, rp["record"]) if rp.get("record") else None,
        replay_precision=rp.get("precision", "float32"),
        replay_mantissa_bits=rp.get("mantissa_bits"),
        replay_specific_discharge=_flag(path, "[replay] specific_discharge", rp.get("specific_discharge", True)),
        mf6_record=_path(base, mr["record"]) if mr.get("record") else None,
        mf6_record_precision=mr.get("precision", "float32"),
        mf6_record_chunk_days=mr.get("chunk_days", 365),
        budget_areas=[_path(base, x) for x in files] if "budget" in c else [],
        riparian_et=riparian,
        kettles=kettles,
        sites=sites,
        forcing={k: _path(base, v) for k, v in forcing.items()},
        grid=_grid(path, base, c, users),
        hechms=(hms := _hechms(path, base, c, engines)),
        hecras=_hecras(path, base, c, engines),
        link_rules=hms.pop("link_rules") if hms else [],
        aermod=_aermod(path, base, c),
        hspf=_hspf(path, base, c),
    )
    for p in pump_problems(cfg):
        raise ValueError(f"{path}: {p}")
    return cfg


# what [hspf] isn't built beside (docs/design/hspf-slot.md): another owner of the land or the reaches, nested sites
HSPF_NOT_BESIDE = ("swatplus", "nextgen", "hechms", "hecras", "sites", "aermod")


def _hspf_met(where: str, base: Path, h: dict, places: dict) -> dict[int, object]:
    """``[hspf] met``: each dataset of ``met_file`` the UCI reads as weather, to a [forcing] place or, for potential
    ET, a daily reference ET CSV's column (coupling/hspf_met.py)."""
    met, file = h.get("met"), h.get("met_file")
    if met is None and file is None:
        return {}
    if not isinstance(met, dict) or not met or not isinstance(file, str) or \
            file.upper() not in ("WDM", "WDM1", "WDM2", "WDM3", "WDM4"):
        raise ValueError(f"{where} met and met_file go together: met_file names the UCI's WDM file the slot writes "
                         '("WDM2") and met each of its datasets, {11 = "forcing:<place>"}; got '
                         f"met_file = {file!r}, met = {met!r}")
    out = {}
    for k, v in met.items():
        if not str(k).isdigit() or int(k) < 1:
            raise ValueError(f"{where} met: {k!r} isn't a dataset's number")
        if isinstance(v, str) and v.startswith("forcing:"):
            if v[len("forcing:"):] not in places:
                raise ValueError(f"{where} met {k}: {v!r} isn't a [forcing] place")
            out[int(k)] = v
        elif isinstance(v, dict) and set(v) == {"file", "column"} and all(isinstance(x, str) and x for x in v.values()):
            out[int(k)] = {"file": _path(base, v["file"]), "column": v["column"]}
        else:
            raise ValueError(f'{where} met {k}: a [forcing] place, "forcing:<place>", or for potential ET a daily '
                             f'reference ET CSV, {{file = "<csv>", column = "<column>"}} (mm a day); got {v!r}')
    return out


def _hspf(path: Path, base: Path, c: dict) -> dict | None:
    """``[hspf]``: HSPF through hspf-bmi (coupling/hspf.py; docs/design/hspf-slot.md)."""
    if "hspf" not in c:
        return None
    h = c["hspf"]
    where = f"{path}: [hspf]"
    keys = {"uci", "hspf", "message_file", "outlets", "deep", "recharge", "reaches", "met", "met_file"}
    if not isinstance(h, dict):
        raise ValueError(f"{where} is one table")
    if set(h) - keys:
        raise ValueError(f"{where} unknown settings {sorted(set(h) - keys)} (it takes {', '.join(sorted(keys))})")
    if not isinstance(h.get("uci"), str) or not h["uci"]:
        raise ValueError(f"{where} needs uci, the study's UCI file")
    for k in ("hspf", "message_file"):
        if k in h and (not isinstance(h[k], str) or not h[k]):
            raise ValueError(f"{where} {k} is a path; got {h[k]!r}")

    def leaving(label: str, r) -> str:
        from .routes import kind
        if not isinstance(r, str):
            raise ValueError(f"{where} {label}: a route is a string; got {r!r}")
        try:
            k, name = kind(r)
        except ValueError as e:
            raise ValueError(f"{where} {label}: {e}") from None
        if k not in ("outfall", "offsite") or not name:
            raise ValueError(f"{where} {label}: {r!r}: water leaving HSPF goes to an outfall: or offsite: route (into "
                             "another model isn't built: docs/design/hspf-slot.md)")
        return r

    outlets = h.get("outlets")
    if not isinstance(outlets, dict) or not outlets:
        raise ValueError(f"{where} outlets maps each reach whose water goes to no other reach to a route, "
                         '{5 = "outfall:creek"}')
    out = {}
    for k, r in outlets.items():
        if not str(k).isdigit():
            raise ValueError(f"{where} outlets: {k!r} isn't a reach's number")
        out[int(k)] = leaving(f"outlets {k}", r)
    deep = leaving("deep", h["deep"]) if "deep" in h else None
    recharge = h.get("recharge")
    if recharge is not None:
        if recharge != "modflow6":
            raise ValueError(f"{where} recharge is \"modflow6\" (the pervious segments' IGWI onto MODFLOW 6's cells); "
                             f"got {recharge!r}")
        if deep is not None:
            raise ValueError(f"{where} sends IGWI to MODFLOW 6 (recharge) or to a route (deep), not both")
        if "modflow6" not in c:
            raise ValueError(f"{where} recharge = \"modflow6\" needs a [modflow6] model")
    reaches = h.get("reaches", [])
    if not isinstance(reaches, list) or not all(isinstance(r, int) and not isinstance(r, bool) for r in reaches):
        raise ValueError(f"{where} reaches lists reach numbers whose day's mean outflow goes to the series; got "
                         f"{reaches!r}")
    return {"uci": _path(base, h["uci"]), "hspf": _path(base, h["hspf"]) if "hspf" in h else None,
            "message_file": _path(base, h["message_file"]) if "message_file" in h else None,
            "outlets": out, "deep": deep, "recharge": recharge, "reaches": list(reaches),
            "met_file": h.get("met_file"), "met": _hspf_met(where, base, h, c.get("forcing", {}))}


def _aermod(path: Path, base: Path, c: dict) -> dict | None:
    """``[aermod]``: AERMOD through aermod-bmi (coupling/aermod.py; docs/design/aermod-slot.md)."""
    if "aermod" not in c:
        return None
    a = c["aermod"]
    where = f"{path}: [aermod]"
    if not isinstance(a, dict):
        raise ValueError(f"{where} is one table (one pollutant a run; more are a later round)")
    keys = {"input", "species", "sources", "receptors", "forcing", "group", "executable"}
    if set(a) - keys:
        raise ValueError(f"{where} unknown settings {sorted(set(a) - keys)} (it takes {', '.join(sorted(keys))})")
    for k in ("input", "species", "receptors", "forcing"):
        if not isinstance(a.get(k), str) or not a[k]:
            raise ValueError(f"{where} needs {k}")
    if "grid" not in c:
        raise ValueError(f"{where} takes the plants' emissions from [grid]; the example has none")
    if not a["forcing"].startswith("forcing:") or a["forcing"][len("forcing:"):] not in c.get("forcing", {}):
        raise ValueError(f"{where} forcing is the [forcing] place AERMOD's weather was made from, "
                         f"\"forcing:<place>\"; got {a['forcing']!r}")
    src = a.get("sources")
    if not isinstance(src, dict) or not src:
        raise ValueError(f"{where} sources maps every AERMOD source to the plant user or grid generator it emits for")
    sources = {}
    for s, v in src.items():
        share = v.get("share", 1.0) if isinstance(v, dict) else 1.0
        if isinstance(share, bool) or not isinstance(share, (int, float)) or not 0 < share <= 1:
            share = None
        if isinstance(v, str) and not v.startswith("generator:"):
            sources[s] = (v, 1.0)
        elif isinstance(v, dict) and set(v) == {"user", "share"} and share is not None:
            sources[s] = (str(v["user"]), float(share))
        elif isinstance(v, dict) and set(v) == {"user", "unit"} and isinstance(v["unit"], str):
            sources[s] = (str(v["user"]), str(v["unit"]))   # a scheduled plant's unit: its share each hour (grid.py)
        elif isinstance(v, dict) and set(v) in ({"generator"}, {"generator", "share"}) and share is not None \
                and isinstance(v["generator"], str) and v["generator"]:
            # a generator of [grid]'s network, its emissions its hourly fuel at the network's rates
            sources[s] = (f"generator:{v['generator']}", float(share))
        else:
            raise ValueError(f"{where} sources: {s!r} takes a plant user, {{user = \"...\", share = 0 to 1}}, a "
                             f"scheduled plant's unit, {{user = \"...\", unit = \"...\"}}, or a grid generator, "
                             f"{{generator = \"...\", share = 0 to 1 (default 1)}}; got {v!r}")
    return {"input": _path(base, a["input"]), "species": a["species"], "sources": sources,
            "receptors": _path(base, a["receptors"]), "forcing": a["forcing"], "group": a.get("group", "ALL"),
            "executable": _path(base, a["executable"]) if a.get("executable") else None}


def _hec_route(path: Path, where: str, route) -> str:
    from .routes import kind
    if not isinstance(route, str):
        raise ValueError(f"{path}: {where}: a route is a string; got {route!r}")
    try:
        k, _ = kind(route)
    except ValueError as e:
        raise ValueError(f"{path}: {where}: {e}") from None
    if k not in ("ras", "outfall", "offsite", "hms"):
        raise ValueError(f"{path}: {where}: {route!r}: water leaving HEC-HMS or HEC-RAS goes to a ras:, hms:, outfall: "
                         "or offsite: route here")
    return route


def _hechms(path: Path, base: Path, c: dict, engines: bool = True) -> dict | None:
    """``[hechms]``: HEC-HMS through hechms-bmi (coupling/hechms.py; docs/design/hec-slots.md)."""
    if "hechms" not in c:
        return None
    h = c["hechms"]
    keys = {"project", "run", "hms", "runner", "heap", "rain", "temperature", "et", "outlets", "recharge", "subdaily",
            "layer2_tolerance"}
    where = f"{path}: [hechms]"
    if set(h) - keys:
        raise ValueError(f"{where} unknown settings {sorted(set(h) - keys)} (it takes {', '.join(sorted(keys))})")
    for k in ("project", "run"):
        if not isinstance(h.get(k), str) or not h[k]:
            raise ValueError(f"{where} needs {k}")
    hms = h.get("hms") or os.environ.get("HECHMS_HOME")
    if not hms and engines:
        raise ValueError(f"{where}: no HEC-HMS: give hms (its install) or set HECHMS_HOME")
    gages = {}
    for k, what in (("rain", "precipitation"), ("temperature", "air temperature")):
        m = h.get(k, {})
        if not isinstance(m, dict) or not all(isinstance(v, str) and v.startswith("forcing:") for v in m.values()):
            raise ValueError(f"{where} {k} maps each {what} gage to a [forcing] place, "
                             '{"<gage>" = "forcing:<place>"}; got ' + repr(m))
        for g, v in m.items():
            if v[len("forcing:"):] not in c.get("forcing", {}):
                raise ValueError(f"{where} {k}: gage {g!r} takes {v!r}, which isn't a [forcing] place")
        gages[k] = dict(m)
    et = _hechms_et(where, base, h.get("et", {}))
    outlets = h.get("outlets", {})
    if not isinstance(outlets, dict):
        raise ValueError(f"{where} outlets maps each element with nothing downstream to a route")
    rules = []
    for e, r in outlets.items():
        if linkrules.is_rule(r):   # its shares from a named column, now ordinary ones (linkrules.py)
            shares, record = linkrules.resolve(r, base, f"{path}: [hechms] outlets {e!r}")
            rules.append({"link": f"[hechms] outlets {e!r}", "from_model": "hechms", "element": e, **record})
            outlets = {**outlets, e: shares}
    outlets = {e: _hechms_outlet(path, e, r) for e, r in outlets.items()}
    if any(r.startswith("hms:") for v in outlets.values() for r, _ in outlet_parts(v)):
        raise ValueError(f"{where} outlets: an outlet into HEC-HMS again would be routed twice; not built")
    recharge = h.get("recharge")
    if recharge == "modflow6":   # onto MODFLOW 6's cells by [recharge] map (docs/design/mf6-beside-hec.md)
        if "modflow6" not in c:
            raise ValueError(f"{where} recharge = \"modflow6\": the run has no [modflow6]")
    elif recharge is not None:
        recharge = _hec_route(path, "[hechms] recharge", recharge)
        if not recharge.startswith(("outfall:", "offsite:")):
            raise ValueError(f"{where} recharge: HEC-HMS's aquifer recharge goes to MODFLOW 6 (\"modflow6\"), or to an "
                             "outfall: or offsite: route")
    tol = h.get("layer2_tolerance", LAYER2_TOLERANCE)
    if "layer2_tolerance" in h and recharge != "modflow6":
        raise ValueError(f"{where} layer2_tolerance holds layer 2's baseflow under MODFLOW 6; it goes with recharge = "
                         "\"modflow6\"")
    if isinstance(tol, bool) or not isinstance(tol, (int, float)) or not 0 <= tol:
        raise ValueError(f"{where} layer2_tolerance is a share of HEC-HMS's recharge over the run, 0 or more; got "
                         f"{tol!r}")
    subdaily = h.get("subdaily", [])
    if not isinstance(subdaily, list) or not all(isinstance(e, str) for e in subdaily) or len(set(subdaily)) < len(
            subdaily):
        raise ValueError(f"{where} subdaily lists HEC-HMS outlets (element names, once each) whose hydrograph goes to "
                         f"HEC-RAS as a series; got {subdaily!r}")
    for e in subdaily:
        if e not in outlets:
            raise ValueError(f"{where} subdaily: {e!r} isn't one of the outlets ({sorted(outlets)})")
        for r, _ in outlet_parts(outlets[e]):
            if not r.startswith("ras:"):
                raise ValueError(f"{where} subdaily: outlet {e!r} goes to {r!r}; a hydrograph inside the day goes to a "
                                 "HEC-RAS boundary (ras:<name>) only (docs/design/hec-slots.md, decision 1.4)")
    if subdaily and "hecras" not in c:
        raise ValueError(f"{where} subdaily: HEC-HMS's hydrograph goes to HEC-RAS; this run has no [hecras]")
    return {"project": _path(base, h["project"]), "run": h["run"], "hms": _path(base, hms) if hms else None,
            "runner": h.get("runner", "auto"), "heap": h.get("heap", "2g"), "rain": gages["rain"],
            "temperature": gages["temperature"], "et": et, "outlets": outlets,
            "recharge": recharge, "subdaily": list(subdaily), "layer2_tolerance": float(tol),
            "link_rules": rules}


LAYER2_TOLERANCE = 0.01   # [hechms] layer2_tolerance [A]: layer 2's baseflow over the run, at most this share of HEC-HMS's
#                           recharge, when MODFLOW 6 owns the aquifer (docs/design/mf6-beside-hec.md, decision 2)


HEC_EXCHANGE_KEYS = {"package", "map", "links", "limit", "limit_tolerance", "limit_warm_start", "owed_tolerance"}


def _hec_links(path: Path, c: dict) -> None:
    """``[exchange] links``: MODFLOW 6's stream exchange to HEC-HMS's and HEC-RAS's routes (coupling/hec_exchange.py;
    docs/design/mf6-beside-hec.md). Each link names a ``gain`` and a ``loss`` route on one HEC model, and with HEC-RAS
    may take its stage from RAS's water surface (``stage = "ras"``), or lie under HEC-RAS's 2D cells (``stage =
    "mesh"``, its ``mesh`` map; gain ``ras:cells:<link>``; loss, if any, a ``ras:`` route on one of the 2D area's internal
    lines, else the limit holds it to gaining; docs/design/ras2d-exchange.md)."""
    ex = c.get("exchange", {})
    if "links" not in ex:
        return
    where = f"{path}: [exchange]"
    if "hechms" not in c and "hecras" not in c and "hspf" not in c:
        raise ValueError(f"{where} links take the exchange to HEC-HMS's, HEC-RAS's or HSPF's routes; this run has none "
                         "(SWAT+'s channels are named by the map alone)")
    if "modflow6" not in c:
        raise ValueError(f"{where} links: the run has no [modflow6]")
    if set(ex) - HEC_EXCHANGE_KEYS:
        raise ValueError(f"{where} with links takes {', '.join(sorted(HEC_EXCHANGE_KEYS))}; "
                         f"{sorted(set(ex) - HEC_EXCHANGE_KEYS)} aren't built beside HEC (docs/design/mf6-beside-hec.md)")
    if not isinstance(ex.get("map"), str) or not ex["map"]:
        raise ValueError(f"{where} links need map: each river entry's cell to its link")
    if c.get("modflow6", {}).get("models"):
        raise ValueError(f"{where} links with several groundwater models aren't built")
    links = ex["links"]
    if not isinstance(links, dict) or not links:
        raise ValueError(f"{where} links names each link's routes, {{<link> = {{gain = \"hms:<source>\", loss = "
                         f"\"hms:<diversion>\"}}}}; got {links!r}")
    seen: dict[str, str] = {}
    for name, v in links.items():
        w = f"{where} links {name!r}"
        mesh = isinstance(v, dict) and v.get("stage") == "mesh"
        if mesh:
            if set(v) - {"gain", "loss", "stage", "mesh"} or not {"gain", "mesh"} <= set(v):
                raise ValueError(f"{w} under HEC-RAS's 2D cells is {{gain = \"ras:cells:{name}\", loss = \"ras:<an "
                                 "internal line>\", stage = \"mesh\", mesh = <map>}} (without a loss it is held to "
                                 "gaining)")
            if "loss" in v and (not isinstance(v["loss"], str) or not v["loss"].startswith("ras:")
                                or v["loss"].startswith("ras:cells:")):
                raise ValueError(f"{w}: a 2D link's loss is a ras: route on an internal line of its 2D area ([hecras] "
                                 f"boundaries names it); got {v['loss']!r}")
            if v["gain"] != f"ras:cells:{name}":
                raise ValueError(f"{w}: a 2D link's gain is \"ras:cells:{name}\" (water added to its 2D cells); got "
                                 f"{v['gain']!r}")
            if not isinstance(v["mesh"], str) or not v["mesh"]:
                raise ValueError(f"{w}: mesh is a CSV of its river entries' 2D cells (object, layer, row, col, cell, "
                                 "area_m2)")
            if "loss" not in v and ex.get("limit") is False:
                raise ValueError(f"{w}: a 2D link with no loss route needs the limit on ([exchange] limit), which "
                                 "holds it to gaining")
        elif not isinstance(v, dict) or set(v) - {"gain", "loss", "stage", "bed_thickness"} or \
                not {"gain", "loss"} <= set(v):
            raise ValueError(f"{w} is {{gain = <route>, loss = <route>}} (and stage = \"ras\" on HEC-RAS's reach, or "
                             "stage = \"hspf\" with bed_thickness on HSPF's)")
        kinds = set()
        for k in (("gain", "loss") if not mesh or "loss" in v else ("gain",)):
            r = v[k]
            if not isinstance(r, str) or not r.startswith(("hms:", "ras:", "hspf:")) or len(r.split(":", 1)[1]) < 1:
                raise ValueError(f"{w}: its {k} is an hms:, ras: or hspf: route; got {r!r}")
            if r in seen:
                raise ValueError(f"{w}: {r!r} is also {seen[r]}; each link's routes are its own")
            seen[r] = f"link {name!r}'s"
            kinds.add(r.split(":", 1)[0])
        if len(kinds) != 1:
            raise ValueError(f"{w}: its gain and loss are on one model's stream, both hms:, both ras: or both hspf:")
        model = kinds.pop()
        section = {"hms": "hechms", "ras": "hecras", "hspf": "hspf"}[model]
        if section not in c:
            raise ValueError(f"{w}: its routes are {model}:, and the run has no [{section}]")
        stage = v.get("stage", "fixed")
        if stage not in ("fixed", "ras", "mesh", "hspf") or (stage in ("ras", "mesh") and model != "ras") or \
                (stage == "hspf" and model != "hspf"):
            raise ValueError(f"{w}: stage is \"fixed\" (the river package's input), on HEC-RAS's reach \"ras\" (its "
                             f"water surface), or on HSPF's reach \"hspf\" (its depth); got {stage!r}")
        if stage == "hspf":
            bed = v.get("bed_thickness")
            if not isinstance(bed, (int, float)) or isinstance(bed, bool) or not 0 <= bed < 100:
                raise ValueError(f"{w}: stage = \"hspf\" needs bed_thickness, m (the river entries' bottom to the "
                                 f"reach's bed: stage = RBOT + bed_thickness + HSPF's depth); got {bed!r}")
        elif "bed_thickness" in v:
            raise ValueError(f"{w}: bed_thickness goes with stage = \"hspf\"")
    used = [x.get(k) for x in c.get("users", []) for k in ("withdrawal", "return", "land_return", "ground_return")]
    used += [r for x in c.get("users", []) for r in (x.get("parts") or {}).values()]
    for u in c.get("utilities", []):
        used += [x.get("route") for x in u.get("sources", []) if isinstance(x, dict)]
        used += [u.get("outfall")] + [o.get("route") for o in u.get("outfalls", []) if isinstance(o, dict)]
    used += [r for v in c.get("hechms", {}).get("outlets", {}).values() for r, _ in outlet_parts(v)]
    used += list(c.get("hecras", {}).get("outlets", {}).values())
    used += list(c.get("hspf", {}).get("outlets", {}).values())
    used += [r for st in c.get("sites", []) for r in [*(st.get("outfalls") or {}).values(), st.get("flooding")]]
    clash = sorted({r for r in used if isinstance(r, str) and r in seen})
    if clash:
        raise ValueError(f"{where} links: {clash} are also used by a user, a system, a site or an outlet; each link's "
                         "routes are its own (its shortfall is the link's)")


SHARES_SUM = 1e-9   # how far a route's shares (an outlet's, a wellfield's) may sum from 1 (a study's weights in full)


def _hechms_outlet(path: Path, element: str, v) -> str | dict[str, float]:
    """An ``[hechms] outlets`` entry: one route, or routes by share (``{"ras:d1" = 0.25, "ras:d2" = 0.75}``), each
    share a number above zero, the shares summing to 1 (within SHARES_SUM), each route at most once."""
    where = f"[hechms] outlets {element!r}"
    if isinstance(v, str):
        return _hec_route(path, where, v)
    if not isinstance(v, dict) or not v:
        raise ValueError(f"{path}: {where}: a route, or routes by share {{\"ras:a\" = 0.25, \"ras:b\" = 0.75}}; "
                         f"got {v!r}")
    return route_shares(path, where, v, lambda r: _hec_route(path, where, r), "every drop of the outlet goes "
                        "somewhere, once")


def route_shares(path: Path, where: str, v: dict, route, why: str) -> dict[str, float]:
    """Routes by share, ``{route: share}`` in the config's order: each route checked by ``route`` (which returns it),
    at most once; each share a number above 0; the shares summing to 1 within SHARES_SUM (``why`` says what that
    means here). The HEC-HMS outlets' rule, and the wellfields'."""
    out = {}
    for r, w in v.items():
        r = route(r)
        if r in out:
            raise ValueError(f"{path}: {where}: route {r!r} is listed twice; each route once")
        if isinstance(w, bool) or not isinstance(w, (int, float)) or not math.isfinite(w) or w <= 0:
            raise ValueError(f"{path}: {where}: route {r!r}'s share is {w!r}; a share is a number above 0")
        out[r] = float(w)
    total = math.fsum(out.values())
    if abs(total - 1.0) > SHARES_SUM:
        raise ValueError(f"{path}: {where}: the shares sum to {total!r}; they sum to 1 (within {SHARES_SUM:g}): {why}")
    return out


def _wellfields(path: Path, c: dict) -> dict[str, dict[str, float]]:
    """``[[wellfields]]``: each a name and its wells by share, ``wells = {"well:<w>" = share, ...}``
    (docs/design/wellfields.md). Each well a [[wells]] entry, in one wellfield at most; the shares as the HEC-HMS
    outlets' (``route_shares``). Not built with transport, salt or a replay record: their mass at the user's intake
    would mix the wells' water by what each pumped."""
    fields = c.get("wellfields", [])
    if not fields:
        return {}
    if not isinstance(fields, list) or not all(isinstance(x, dict) for x in fields):
        raise ValueError(f"{path}: [[wellfields]] is a list of tables, each {{name, wells}}")
    for s in ("transport", "salt", "replay"):
        if c.get(s):
            raise ValueError(f"{path}: [[wellfields]] with [{s}] isn't built: the water a wellfield gives a user mixes "
                             "its wells' by what each pumped, and that mixing isn't carried yet")
    named = {w.get("name") for w in c.get("wells", [])}
    out, owner = {}, {}
    for x in fields:
        name = x.get("name")
        where = f"[[wellfields]] {name!r}"
        if set(x) - {"name", "wells"} or not isinstance(name, str) or not name or ":" in name or "wells" not in x:
            raise ValueError(f"{path}: {where} takes name (no colons) and wells, "
                             f"{{\"well:<a>\" = 0.6, \"well:<b>\" = 0.4}}; got {sorted(x)}")
        if name in out:
            raise ValueError(f"{path}: {where} is named twice")
        if not isinstance(x["wells"], dict) or not x["wells"]:
            raise ValueError(f"{path}: {where}: wells maps each well's route to its share, "
                             f"{{\"well:<a>\" = 0.6, \"well:<b>\" = 0.4}}; got {x['wells']!r}")

        def well(r, where=where):
            if not isinstance(r, str) or not r.startswith("well:") or r[5:] not in named:
                raise ValueError(f"{path}: {where}: {r!r} isn't a well: route of [[wells]] (well:<name>)")
            return r
        out[name] = route_shares(path, where, x["wells"], well, "each day's request goes to its wells, all of it, "
                                 "once")
        for r in out[name]:
            if r in owner:
                raise ValueError(f"{path}: {where}: {r} is in wellfield {owner[r]!r} too; a well is in one wellfield "
                                 "at most, so what it pumped is the one wellfield's")
            owner[r] = name
    return out


def outlet_parts(v: str | dict[str, float]) -> list[tuple[str, float]]:
    """An HEC-HMS outlet's routes and their shares, in the config's order: one route takes 1."""
    return [(v, 1.0)] if isinstance(v, str) else list(v.items())


def _hechms_et(where: str, base: Path, m) -> dict[str, dict]:
    """``[hechms] et``: each ET gage (a met model's Specified ET) to a daily reference ET CSV, as a user's
    ``reference_et`` (forcing.reference_et: ``date``, then a column per place, mm a day): ``{file, column}``, or the
    file alone, its column the gage's name. Made ``{gage: {file, column}}``, the file's path absolute."""
    if not isinstance(m, dict):
        raise ValueError(f"{where} et maps each ET gage to a daily reference ET CSV, "
                         '{"<gage>" = {file = "<csv>", column = "<column>"}}; got ' + repr(m))
    out = {}
    for g, r in m.items():
        if isinstance(r, str) and r.startswith("forcing:"):
            raise ValueError(f"{where} et: gage {g!r} takes {r!r}; a [forcing] place has no reference ET column, so an "
                             'ET gage reads a daily CSV, {file = "<csv>", column = "<column>"} (mm a day)')
        r = {"file": r} if isinstance(r, str) else r
        if not isinstance(r, dict) or set(r) - {"file", "column"} or not isinstance(r.get("file"), str) or not \
                isinstance(r.get("column", g), str):
            raise ValueError(f"{where} et: gage {g!r} reads a daily reference ET CSV (mm a day), "
                             f'{{file = "<csv>", column = "<column>"}} or the file alone (its column {g!r}); got {r!r}')
        out[g] = {"file": _path(base, r["file"]), "column": r.get("column", g)}
    return out


def _hecras(path: Path, base: Path, c: dict, engines: bool = True) -> dict | None:
    """``[hecras]``: HEC-RAS through hecras-bmi (coupling/hecras.py; docs/design/hec-slots.md)."""
    if "hecras" not in c:
        return None
    r = c["hecras"]
    keys = {"plan", "engine", "runner", "threads", "boundaries", "outlets", "temperature", "limits"}
    where = f"{path}: [hecras]"
    if set(r) - keys:
        raise ValueError(f"{where} unknown settings {sorted(set(r) - keys)} (it takes {', '.join(sorted(keys))})")
    if not isinstance(r.get("plan"), str):
        raise ValueError(f"{where} needs plan (the preprocessed <project>.p##.tmp.hdf)")
    engine = r.get("engine") or os.environ.get("HECRAS_ENGINE")
    if not engine and engines:
        raise ValueError(f"{where}: no HEC-RAS engine: give engine (HEC's Linux engine folder) or set HECRAS_ENGINE")
    bnd = r.get("boundaries", {})
    if not isinstance(bnd, dict) or not all(isinstance(v, str) for v in bnd.values()):
        raise ValueError(f"{where} boundaries maps a short name to each flow boundary's HEC-RAS name")
    bad = [n for n in bnd if not n or ":" in n]
    if bad:
        raise ValueError(f"{where} boundaries: names {bad} can't be route names (no colons)")
    outlets = r.get("outlets", {})
    # given, and empty only for a plan of 2D areas alone (RasSlot checks): ``outlets = {}``
    if not isinstance(outlets, dict) or ("outlets" not in r):
        raise ValueError(f"{where} outlets maps each cross section where RAS's water leaves (river/reach/station) to "
                         "a route: nothing leaves silently (a plan of 2D areas alone: outlets = {})")
    outlets = {x: _hec_route(path, f"[hecras] outlets {x!r}", v) for x, v in outlets.items()}
    if any(v.startswith(("ras:", "hms:")) for v in outlets.values()):
        raise ValueError(f"{where} outlets: RAS's outflow goes to an outfall: or offsite: route (into HEC-HMS or RAS "
                         "again would be routed twice)")
    limits = r.get("limits", {})
    if not isinstance(limits, dict):
        raise ValueError(f"{where} limits maps a boundary's short name to {{max_share = ...}} or {{passby_m3s = ...}}")
    lim = {}
    for n, v in limits.items():
        if n not in bnd:
            raise ValueError(f"{where} limits {n!r}: not a short name in boundaries")
        if not isinstance(v, dict) or len(v) != 1 or not set(v) <= {"max_share", "passby_m3s"}:
            raise ValueError(f"{where} limits {n!r}: one of max_share (a share of yesterday's flow above the "
                             "lateral) or passby_m3s (a flow left in the river); got {v!r}")
        (k, x), = v.items()
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x < 0 or (
                k == "max_share" and x > 1):
            raise ValueError(f"{where} limits {n!r}: {k} is a number{' in [0, 1]' if k == 'max_share' else ' >= 0'}; "
                             f"got {x!r}")
        lim[n] = {k: float(x)}
    return {"plan": _path(base, r["plan"]), "engine": _path(base, engine) if engine else None, "runner": r.get("runner", "auto"),
            "threads": int(r.get("threads", 1)), "boundaries": dict(bnd), "outlets": outlets, "limits": lim,
            "temperature": _hecras_temperature(path, base, c, r.get("temperature"))}


def _hecras_temperature(path: Path, base: Path, c: dict, t) -> dict | None:
    """``[hecras.temperature]``: water temperature through HEC-RAS 1D's water quality engine (hecras-bmi 0.3 or later;
    docs/design/hec-slots.md, "Water temperature through HEC-RAS 1D")."""
    if t is None:
        return None
    where = f"{path}: [hecras.temperature]"
    keys = {"met", "shade", "bc", "step", "runner", "vm", "exe", "kinetics", "budget", "cell_length"}
    if not isinstance(t, dict) or set(t) - keys:
        raise ValueError(f"{where} unknown settings {sorted(set(t) - keys) if isinstance(t, dict) else t!r} (it takes "
                         f"{', '.join(sorted(keys))})")
    met = t.get("met")
    if not isinstance(met, dict) or not met or not all(isinstance(v, str) and v.startswith("forcing:")
                                                      for v in met.values()):
        raise ValueError(f"{where} met maps each met dataset of the plan's .bc## to a [forcing] place, "
                         '{"<dataset>" = "forcing:<place>"}; got ' + repr(met))
    for n, v in met.items():
        if v[len("forcing:"):] not in c.get("forcing", {}):
            raise ValueError(f"{where} met: dataset {n!r} takes {v!r}, which isn't a [forcing] place")
    shade = t.get("shade", {})
    if not isinstance(shade, dict) or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x < 1
                                              for x in shade.values()):
        raise ValueError(f"{where} shade maps a met dataset to the share of shortwave trees block, 0 to below 1 [A]; "
                         f"got {shade!r}")
    step = t.get("step")
    if step is not None and (not isinstance(step, (int, float)) or isinstance(step, bool) or step <= 0
                             or 86400 % step):
        raise ValueError(f"{where} step is the water quality engine's fixed step in seconds, dividing a day; got "
                         f"{step!r}")
    budget = t.get("budget", True)
    if not isinstance(budget, bool):
        raise ValueError(f"{where} budget is true (RAS's heat split, the default) or false (0.40's books); got "
                         f"{budget!r}")
    cell_length = t.get("cell_length", "engine")
    if cell_length not in ("engine", "channel"):
        raise ValueError(f"{where} cell_length is \"engine\" (HEC-RAS 7.0.1's engine as it is: each cell's length its "
                         "cross section's ZSTRT, the default) or \"channel\" (each cell's channel length, hecras-bmi "
                         f"0.7's correction); got {cell_length!r}")
    out = {"met": dict(met), "shade": {k: float(v) for k, v in shade.items()}, "step": step,
           "runner": t.get("runner", "auto"), "vm": t.get("vm", "Windows 11"), "budget": budget,
           "cell_length": cell_length}
    for k in ("bc", "kinetics"):
        out[k] = _path(base, t[k]) if t.get(k) else None
    out["exe"] = t.get("exe")
    return out


def _kettles(path: Path, base: Path, c: dict) -> dict | None:
    """``[kettles]`` (coupling/kettles.py; docs/components-and-links.md, Closed depressions)."""
    if "kettles" not in c:
        return None
    k = c["kettles"]
    where = f"{path}: [kettles]"
    known = {"depressions", "map", "share"}
    if set(k) - known:
        raise ValueError(f"{where} unknown settings {sorted(set(k) - known)} (it takes {sorted(known)})")
    missing = [x for x in sorted(known) if x not in k]
    if missing:
        raise ValueError(f"{where} needs {missing}")
    for x in ("depressions", "map"):
        if not isinstance(k[x], str) or not k[x]:
            raise ValueError(f"{where} {x} is a CSV file")
    share = k["share"]
    if not isinstance(share, dict) or not share:
        raise ValueError(f"{where} share is {{<class> = 0 to 1}}, one per class")
    for cl, v in share.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0.0 <= v <= 1.0:
            raise ValueError(f"{where} share of class {cl!r} is a fraction, 0 to 1; got {v!r}")
    if "swatplus" not in c or "modflow6" not in c or "recharge" not in c:
        raise ValueError(f"{where} needs SWAT+, MODFLOW 6 and [recharge]: the water goes from SWAT+'s channels into "
                         "the recharge package")
    with_ = [x for x in ("transport", "salt", "replay") if x in c]
    if with_:
        raise ValueError(f"{where} is not built with {', '.join('[' + x + ']' for x in with_)} yet: the water "
                         "goes to the ground and the mass it carries isn't carried with it")
    return {"depressions": _path(base, k["depressions"]), "map": _path(base, k["map"]),
            "share": {str(cl): float(v) for cl, v in share.items()}}


def _riparian(path: Path, base: Path, c: dict) -> dict | None:
    """``[riparian_et]`` (coupling/riparian.py; docs/design.md, Riparian groundwater ET at stream cells)."""
    if "riparian_et" not in c:
        return None
    r = c["riparian_et"]
    where = f"{path}: [riparian_et]"
    known = {"cells", "width_m", "extinction_depth", "package", "leaf_on"}
    if set(r) - known:
        raise ValueError(f"{where} unknown settings {sorted(set(r) - known)} (it takes {sorted(known)})")
    missing = [k for k in ("cells", "width_m", "extinction_depth") if k not in r]
    if missing:
        raise ValueError(f"{where} needs {missing}: the cells, the strip's width and the extinction depth have no "
                         "default")
    if not isinstance(r["cells"], str):
        raise ValueError(f"{where} cells is a CSV file of the stream cells")
    for k, low in (("width_m", 0.0), ("extinction_depth", None)):
        v = r[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (v >= 0 if low is not None else v > 0):
            raise ValueError(f"{where} {k} is a number of metres, {'0 or more' if low is not None else 'above 0'}; "
                             f"got {v!r}")
    leaf_on = r.get("leaf_on")
    if leaf_on is not None and (not isinstance(leaf_on, list) or len(leaf_on) != 12 or not all(
            not isinstance(v, bool) and isinstance(v, (int, float)) and 0 <= v <= 1 for v in leaf_on)):
        raise ValueError(f"{where} leaf_on is twelve monthly factors, January first, each 0 to 1 (the share of the "
                         "unmet demand the strip takes that month)")
    package = r.get("package", "riparian")
    if not isinstance(package, str) or not package or len(package) > 16 or " " in package:
        raise ValueError(f"{where} package is a MODFLOW 6 package name (1 to 16 characters, no spaces)")
    if "swatplus" not in c or "modflow6" not in c or c.get("recharge", {}).get("source") != "hru":
        raise ValueError(f'{where} needs SWAT+, MODFLOW 6 and [recharge] source = "hru" (the HRU ground in each '
                         "cell, for the unmet demand)")
    if len(c["modflow6"].get("models", [])) > 1:
        raise ValueError(f"{where} with several groundwater models coupled isn't built")
    with_ = [k for k in ("transport", "salt", "replay") if k in c]
    if with_:
        raise ValueError(f"{where} is not built with {', '.join('[' + k + ']' for k in with_)} yet: EVT takes the "
                         "water and leaves its mass, which the transport side doesn't carry")
    return {"cells": _path(base, r["cells"]), "width_m": float(r["width_m"]),
            "extinction_depth": float(r["extinction_depth"]), "package": package.lower(),
            "leaf_on": None if leaf_on is None else [float(v) for v in leaf_on]}

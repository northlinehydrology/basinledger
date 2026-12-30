# HSPF in Basin Ledger (engine tests)

Three runs on RESPEC's own standard test model, for the HSPF slot (docs/design/hspf-slot.md). The places and numbers
mean nothing: they show HSPF running and balancing in Basin Ledger, alone, over MODFLOW 6 and on the run's forcing.

- `hspf_alone.toml`: HSPF alone. RESPEC's TEST10: one pervious segment (BICKNELL FARM, 6,000 acres) draining to a pond
  with two exits (MEIER POND), one impervious segment (DONIGIAN INDUSTRY, 3,000 acres) draining to the lowest reach,
  five reaches in all, snow on, hourly through 1976. HSPF reads its own met series from the model's WDM file. Reach 5
  goes to an outfall, and the pervious segment's inflow to inactive groundwater (DEEPFR 0.10) goes off site.
- `hspf_mf6.toml`: HSPF over MODFLOW 6 (links 1 and 2). TEST10GW, TEST10 made ready for the links as a study would
  make its UCI ready: DEEPFR 1 and no starting active groundwater, so all of the pervious segment's inflow to
  groundwater goes onto a synthetic aquifer under it (`aquifer.py`, ten by ten cells, a creek of ten RIV entries) and
  HSPF has no baseflow of its own; a second exit on reach 5 whose demand takes the creek's losses; an EXT SOURCES
  entry into reach 5's IVOL that takes its gains, the next day.
- `hspf_forcing.toml`: HSPF on the run's `[forcing]` (choice 1). TEST10WX, TEST10 with its seven weather inputs read
  from a WDM file of their own, which the slot writes from an hourly CSV before HSPF starts. Each day what every segment
  and reach read is held to the CSV. The year of weather is made up.

Set up, once:

    uv sync --extra hspf
    uv run hspf-bmi build                   # RESPEC's HSPF 12.5 source, checked, built with gfortran
    uv run python examples/hspf/build.py    # TEST10, TEST10GW and TEST10WX staged into {cache}/hspf/standard

`build.py` copies RESPEC's standard test inputs from the build's source and runs TEST01 to TEST03 with stock HSPF,
since TEST10 reads what they write to the shared WDM file (hspf-bmi's own tests do the same). With an hspf-bmi
checkout's build instead of `hspf-bmi build`'s, set `HSPFBMI_HOME` to it (or `~/repos/hspf-bmi/build` is found).
The slot needs hspf-bmi 0.6.0. It refuses a build made by an earlier version, so build HSPF again after upgrading.

Run:

    uv run python -m basinledger run examples/hspf/hspf_alone.toml
    uv run python -m basinledger run examples/hspf/hspf_mf6.toml     # MODFLOW 6 (mf6) on the PATH
    uv run python -m basinledger run examples/hspf/hspf_forcing.toml

The run copies the staged folder into `runs/hspf-alone/base/hspf/run` and HSPF writes its own reports and plot files
there (`test10.out`, `test10.p94`, ...), the same files as its unbroken run, byte for byte. The ledger books each
segment's column, each reach, the links between them and the whole of HSPF every day (`hspf:*`), and the series
carries reach 5's and reach 1's mean outflow each day (`flow:hspf:5`, `flow:hspf:1`, m3 s-1).

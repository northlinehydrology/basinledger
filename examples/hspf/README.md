# HSPF in Basin Ledger (engine tests)

One run on RESPEC's own standard test model, for the HSPF slot (docs/design/hspf-slot.md). The places and numbers
mean nothing: it shows HSPF running and balancing in Basin Ledger.

- `hspf_alone.toml`: HSPF alone. RESPEC's TEST10: one pervious segment (BICKNELL FARM, 6,000 acres) draining to a pond
  with two exits (MEIER POND), one impervious segment (DONIGIAN INDUSTRY, 3,000 acres) draining to the lowest reach,
  five reaches in all, snow on, hourly through 1976. HSPF reads its own met series from the model's WDM file. Reach 5
  goes to an outfall, and the pervious segment's inflow to inactive groundwater (DEEPFR 0.10) goes off site.

Set up, once:

    uv sync --extra hspf
    uv run hspf-bmi build                   # RESPEC's HSPF 12.5 source, checked, built with gfortran
    uv run python examples/hspf/build.py    # TEST10 staged into {cache}/hspf/standard

`build.py` copies RESPEC's standard test inputs from the build's source and runs TEST01 to TEST03 with stock HSPF,
since TEST10 reads what they write to the shared WDM file (hspf-bmi's own tests do the same). With an hspf-bmi
checkout's build instead of `hspf-bmi build`'s, set `HSPFBMI_HOME` to it (or `~/repos/hspf-bmi/build` is found).
hspf-bmi 0.3.0 and later refuse a build made by an earlier version, so build HSPF again after upgrading.

Run:

    uv run python -m basinledger run examples/hspf/hspf_alone.toml

The run copies the staged folder into `runs/hspf-alone/base/hspf/run` and HSPF writes its own reports and plot files
there (`test10.out`, `test10.p94`, ...), the same files as its unbroken run, byte for byte. The ledger books each
segment's column, each reach, the links between them and the whole of HSPF every day (`hspf:*`), and the series
carries reach 5's and reach 1's mean outflow each day (`flow:hspf:5`, `flow:hspf:1`, m3 s-1).

# HEC-HMS and HEC-RAS in Basin Ledger (engine tests)

Two small runs on HEC's own samples, for the HEC slots (docs/design/hec-slots.md). The places and numbers mean
nothing: they show the links running and balancing.

- `hms_alone.toml`: HEC-HMS alone. HEC's Tifton sample, its control moved to Sep 3 to 6, 1998, with a source and a
  specified-flow diversion added at its outlet; a water user draws from the diversion and returns to the source.
- `hms_ras.toml`: the same HEC-HMS project draining into Butte Creek in HEC-RAS's groundwater interflow example
  (Fall River, 1D, with storage areas and groundwater interflows); the user returns to Butte Creek.

- `hms_ras_gas.toml`: `hms_ras.toml` with a grid and AERMOD in the same run: the synthetic network on the same days
  with a 100 MW gas unit at London under `[grid] onsite`, waterledger-models' `GasPlantBmi` as its plant user (its
  blowdown to Butte Creek), and its NOx in AERMOD from two stacks, on AERMET weather made from the run's own rain.
  `air/make.py` writes the network, the weather, the receptors and the AERMOD input; it needs
  `basinledger[grid,aermod,users]` too.

- `hms_ras_air.toml`: `hms_ras.toml` with a grid and AERMOD in the same run: the synthetic network on the same days
  and the campus's emergency diesels as a scheduled plant at its bus, their NOx in AERMOD from a stack a unit, on
  AERMET weather made from the run's own rain (the same `air/make.py`).

- `hms_snow.toml`: HEC-HMS alone with temperature-index snow in two elevation bands, a temperature gage and Hamon ET
  (Tifton, built the way hechms-bmi builds its snow sample), on a made-up winter week: snow on two cold days, then a
  thaw with rain. The run's forcing gives both the rain and the air temperature.

- `hms_et.toml`: HEC-HMS alone reading ET from an ET gage (Tifton with `Specified ET` and a crop coefficient of 1.2,
  `examples/hec/build.py`), its gage from a daily reference ET series (`weather/tifton_eto.csv`, mm a day, as a
  study's gridMET ETo) through `[hechms] et`. The tests run HEC-HMS's own unbroken run of the staged project beside
  it, and a save and restart.

- `saline_baseline.toml`: the Saline-Raisin study's HEC-RAS water temperature model (18.9 km of the Saline River in
  Michigan, 1D, Jun 24 to Oct 1, 2025; `saline/model/`, BSD-3 as the study), its weather the run's one forcing
  (`weather/saline.csv`, the study's hourly series from gridMET, made by `saline/from_study.py`). No routes: it
  reproduces the study's own run.
- `saline_dewatering.toml`: the same with the study's scenario (c), construction dewatering of 681 gpm at 11 C [A], as
  a water user (`ReportedUser`, `saline/dewatering.csv`) returning into the lateral below the campus outfall.
- `saline_intake.toml`: the baseline with a made-up river intake [A]: 0.043 m3 s-1 (681 gpm) asked every day from the
  campus lateral, held to half of yesterday's flow above it, all of it piped away (`ReportedUser`, `saline/intake.csv`).

- `saline_hms.toml`: HEC-HMS on the land above that reach, handing HEC-RAS its hydrograph inside the day: the
  study's headwater subbasin HW cut at HEC-RAS's upstream end (its area cut to the top's 38.6 km2 [A]; `saline/hms/`,
  made by `saline/hms_from_study.py`, staged and spun up from 2021 by `saline/build_hms.py`), its outflow at each hour
  the top of the reach's flow (`[hechms] subdaily`). Its rain and air temperature are the study's daily gridMET over
  HW spread over the hours (`weather/saline_hw.csv`) [A].
- `saline_hms_split.toml`: the same headwater split by shares, 70% at the top of the reach and 30% into the campus
  lateral [A], each part HEC-HMS's hourly points times its share (`[hechms] outlets` with shares).
- `saline_hms_dewatering.toml`: the same with the dewatering returned at the top of the reach [A: 600 m above the
  study's lateral, so the top's temperature is mixed at each hour].

- `hms_mf6.toml`: MODFLOW 6 under HEC-HMS (docs/design/mf6-beside-hec.md). HEC's Tifton project over a month
  with groundwater layer 2 passing its water through (`build.py`, `tifton_gw`) over a synthetic two-layer aquifer
  covering its subbasin (`aquifer.py`): HEC-HMS's recharge onto the aquifer's cells the same day, a town on a well
  returning part of its water to the ground through drain fields, and the plant of `hms_alone.toml` on HEC-HMS's
  diversion and source. A month of made-up rain (`weather/tifton_month.csv`).
- `saline_mf6.toml`: MODFLOW 6 under HEC-RAS (docs/design/mf6-beside-hec.md, decisions 6 to 8). The Saline-Raisin
  study's HEC-RAS model (plan 01, flow only) over the same synthetic aquifer, set under its Campus-Maple reach
  (`maps/riv_ras_links.csv`, each creek cell at a section). The river entries take HEC-RAS's water surface each day;
  the exchange goes to plan 01's two zero-flow campus laterals the next day, the loss under HEC-RAS's withdrawal limit.
  Needs the Saline plan staged (`saline/build.py`) and HEC-RAS's Linux engine; no Parallels (no water temperature).

The first two and the ET run take three days of made-up hourly rain (`weather/tifton.csv`; the ET run also
`weather/tifton_eto.csv`); the snow run a week of made-up rain and
temperature (`weather/tifton_winter.csv`), both from `weather/make.py`.

## Running

HEC's software and samples aren't in this repository. You need HEC-HMS (`HECHMS_HOME`), HEC-RAS's Linux engine
(`HECRAS_ENGINE`; Docker off Linux x86-64), HEC-HMS's samples and HEC-RAS's preprocessed examples as the wrappers
stage them (`HECHMS_SAMPLES`, `HECRAS_BMI_MODELS`). Then:

```bash
uv sync --extra hechms --extra hecras
uv run python examples/hec/build.py
uv run python -m basinledger run examples/hec/hms_ras.toml
uv run pytest tests/test_hec.py
```

HEC-HMS takes about 100 s to start and 6 to 11 s a day; HEC-RAS about 2.5 s a day on this model.

The Saline runs also need HEC-RAS's water quality engine, `RasWaterQuality.exe`, in a Parallels VM with HEC-RAS 7.0.1
installed (or natively on Windows), and Ras.exe once to write the plan's `.bc01`:

```bash
uv run python examples/hec/saline/build.py           # Ras.exe in the VM; stages {cache}/hec/saline/p01
uv run python -m basinledger run examples/hec/saline_baseline.toml
```

For the HEC-HMS runs, stage HW too (half a minute; HEC-HMS only):

```bash
uv run python examples/hec/saline/build_hms.py       # {cache}/hec/saline_hms, its state at Jun 24, 2025
uv run python -m basinledger run examples/hec/saline_hms.toml
```

About 2.5 s a day for each, 99 days; the Saline tests in `tests/test_hec.py` run the baseline, hecras-bmi's unbroken
run beside it (about a minute) and a week of the dewatering.

The restart tests also continue a saved run on a plan and a control that end later. Stage both ending Jul 1, after the
whole ones above (the plan is run again in Ras.exe from the whole plan's folder; the HEC-HMS project is copied with its
control's end changed, nothing else):

```bash
uv run python examples/hec/saline/build.py --end 2025-07-01       # {cache}/hec/saline_until_20250701
uv run python examples/hec/saline/build_hms.py --end 2025-07-01   # {cache}/hec/saline_hms_until_20250701
```

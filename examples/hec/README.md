# HEC-HMS and HEC-RAS in Basin Ledger (engine tests)

Two small runs on HEC's own samples, for the HEC slots (docs/design/hec-slots.md). The places and numbers mean
nothing: they show the links running and balancing.

- `hms_alone.toml`: HEC-HMS alone. HEC's Tifton sample, its control moved to Sep 3 to 6, 1998, with a source and a
  specified-flow diversion added at its outlet; a water user draws from the diversion and returns to the source.
- `hms_ras.toml`: the same HEC-HMS project draining into Butte Creek in HEC-RAS's groundwater interflow example
  (Fall River, 1D, with storage areas and groundwater interflows); the user returns to Butte Creek.

- `hms_snow.toml`: HEC-HMS alone with temperature-index snow in two elevation bands, a temperature gage and Hamon ET
  (Tifton, built the way hechms-bmi builds its snow sample), on a made-up winter week: snow on two cold days, then a
  thaw with rain. The run's forcing gives both the rain and the air temperature.

The first two take three days of made-up hourly rain (`weather/tifton.csv`); the snow run a week of made-up rain and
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

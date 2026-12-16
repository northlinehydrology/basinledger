"""Monroe's coal units as AERMOD sources on a MISO network (docs/design/aermod-slot.md, "Grid generators as
sources"): the case the Saline-Raisin study asked for. A campus on grid power at the Saline bus puts its air at the
grid's plants, DTE's Monroe plant at the Raisin's mouth among them; here Monroe's four coal units (EIA plant 1733,
units 1 to 4) are each an AERMOD source, their hourly NOx their dispatch's fuel at a rate [A], and AERMOD's emitted is
paired with what the grid booked for them each day.

It needs the study's MISO network (grid-networks' MISO build moved to the study's dates), named by
``BASINLEDGER_MISO_NETWORK`` (its pypsa-bmi config, starting 2025-06-24), and AERMOD and AERMET (``aermod-bmi build
--aermet``); otherwise it skips. The weather, stacks and rate are made up here [A]: the test is of the coupling, not
of Monroe's air."""

from __future__ import annotations

import csv
import datetime as dt
import os
import shutil
from pathlib import Path

import numpy as np
import pytest

from basinledger import config as C
from conftest import ROOT, RUNS

pytest.importorskip("pypsa_bmi")
pytest.importorskip("aermod_bmi")

NETWORK = os.environ.get("BASINLEDGER_MISO_NETWORK")
START, DAYS = dt.date(2025, 6, 24), 2
UTC_OFFSET = -5
UNITS = {f"M{k}": f"CMonroe (MI)_1733_{k}" for k in (1, 2, 3, 4)}
# [A] made up for the test: four stacks 60 m apart, Monroe-like height and exit; not the plant's
STACKS = {s: (-90.0 + 60.0 * i, 0.0) for i, s in enumerate(UNITS)}
STACK = (244.0, 410.0, 25.0, 7.0)     # height m, exit K, velocity m s-1, diameter m
NOX = 0.15                            # kg NOx per MWh of fuel [A: test value, about 0.1 lb/MMBtu]
FENCE = 1200.0
CELL, HALF = 2000.0, 10000.0


def _built() -> bool:
    try:
        from aermod_bmi.aermet import find_aermet
        from aermod_bmi.bmi import find_executable
        find_executable()
        find_aermet()
    except Exception:  # noqa: BLE001
        return False
    return True


pytestmark = [
    pytest.mark.skipif(not NETWORK or not Path(NETWORK).is_file(),
                       reason="no MISO network (BASINLEDGER_MISO_NETWORK names its pypsa-bmi config)"),
    pytest.mark.skipif(not _built(), reason="no AERMOD and AERMET with the exchange mode (aermod-bmi build --aermet)"),
]


def _forcing(path: Path):
    """Two days and one to spare of made-up hourly weather on the run's clock [A]."""
    rows = []
    for k in range(24 * (DAYS + 1)):
        t = dt.datetime.combine(START, dt.time()) + dt.timedelta(hours=k)
        rows.append((t.isoformat(), 22.0 + 6.0 * np.sin(np.pi * (t.hour - 9) / 12.0), 0.0))
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["time", "temperature", "precipitation"])
        w.writerows([(t, f"{x:.2f}", f"{p:.2f}") for t, x, p in rows])
    return rows


def _aermet(folder: Path, rows):
    from aermod_bmi.aermet import Site, Surface, run_aermet, write_inputs

    n = len(rows)
    k = np.arange(n)
    hour = k % 24
    sun = np.clip(np.sin(np.pi * (hour - 6) / 14.0), 0, None)
    met = {
        "time": np.array([np.datetime64(t) for t, *_ in rows], "datetime64[s]") + np.timedelta64(1, "h")
        - np.timedelta64(UTC_OFFSET, "h"),
        "air_temperature": np.array([round(x, 2) for _, x, _ in rows]) + 273.15,
        "precipitation": np.zeros(n),
        "wind_speed": 3.0 + 2.0 * sun,
        "wind_direction": np.mod(200.0 + 40.0 * np.sin(2 * np.pi * k / 24.0), 360.0),
        "relative_humidity": 70.0 - 20.0 * sun,
        "surface_air_pressure": np.full(n, 99000.0),
        "cloud_cover": np.full(n, 0.3),
        "mixing_height": np.where(sun > 0, 200.0 + 1300.0 * sun, np.nan),
    }
    site = Site(latitude=41.89, longitude=-83.35, elevation=177.0, utc_offset=UTC_OFFSET)
    surface = Surface.from_land_use({"cultivated": 0.6, "water": 0.3, "urban": 0.1})
    result = run_aermet(write_inputs(met, site, surface, folder / "aermet", name="monroe"))
    shutil.copy(result.sfc, folder / "monroe.sfc")
    shutil.copy(result.pfl, folder / "monroe.pfl")


def _case(folder: Path):
    rec = []
    ring = np.arange(-FENCE, FENCE + 1e-9, 300.0)
    seen = set()
    for x, y in [(x, -FENCE) for x in ring] + [(FENCE, y) for y in ring] + [(x, FENCE) for x in ring] + \
            [(-FENCE, y) for y in ring]:
        if (x, y) not in seen:
            seen.add((x, y))
            rec.append((x, y, 0.0, "", 1))
    for y in np.arange(-HALF + CELL / 2, HALF, CELL):
        for x in np.arange(-HALF + CELL / 2, HALF, CELL):
            rec.append((float(x), float(y), CELL * CELL, "lake" if x > 0 else "land", 0))
    with open(folder / "receptors.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["x", "y", "area_m2", "subbasin", "fence"])
        w.writerows([(f"{x:.1f}", f"{y:.1f}", f"{a:.1f}", s, fe) for x, y, a, s, fe in rec])
    h, t, v, d = STACK
    lines = ["CO STARTING", "   TITLEONE  Monroe's coal units as grid generators (tests only)",
             "   MODELOPT  CONC  FLAT", "   AVERTIME  1", "   POLLUTID  NOX", "   RUNORNOT  RUN", "CO FINISHED",
             "SO STARTING"]
    lines += [f"   LOCATION  {s}  POINT  {x:.1f}  {y:.1f}  0.0" for s, (x, y) in STACKS.items()]
    lines += [f"   SRCPARAM  {s}  1.0  {h:.1f}  {t:.1f}  {v:.1f}  {d:.1f}" for s in STACKS]
    lines += ["   SRCGROUP  ALL", "SO FINISHED", "RE STARTING"]
    lines += [f"   DISCCART  {x:.1f}  {y:.1f}" for x, y, *_ in rec]
    lines += ["RE FINISHED", "ME STARTING", "   SURFFILE  monroe.sfc", "   PROFFILE  monroe.pfl",
              "   SURFDATA  99999  2025", "   UAIRDATA  99999  2025", "   PROFBASE  177.0", "ME FINISHED",
              "OU STARTING", "   RECTABLE  ALLAVE  FIRST", "OU FINISHED"]
    (folder / "monroe.inp").write_text("\n".join(lines) + "\n")
    with open(folder / "rates.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["generator", "carrier", "species", "kg_per_mwh_fuel"])
        w.writerows([(g, "", "nox", NOX) for g in UNITS.values()])


def _config(folder: Path) -> Path:
    toml = folder / "monroe.toml"
    sources = "\n".join(f'{s} = {{generator = "{g}"}}' for s, g in UNITS.items())
    toml.write_text(f'''name = "monroe-grid-generators"
description = "Monroe's coal units as AERMOD sources on the MISO network (tests only)."

[run]
folder = "{RUNS}"
start = {START.isoformat()}
days = {DAYS}

[forcing]
monroe = "weather.csv"

[grid]
network = "{NETWORK}"
basin_buses = []
emission_rates = "rates.csv"

[aermod]
input = "air/monroe.inp"
species = "nox"
receptors = "air/receptors.csv"
forcing = "forcing:monroe"

[aermod.sources]
{sources}

[[users]]
name = "campus"
component = "basinledger.testing:SyntheticUser"
config = "{ROOT / 'examples' / 'synthetic' / 'user.toml'}"
withdrawal = "offsite:supply"
return = "outfall:creek"
bus = "p1030 1"
''')
    return toml


def test_monroes_units_carry_what_the_grid_booked_for_them(tmp_path):
    from basinledger.driver import Basin

    air = tmp_path / "air"
    air.mkdir()
    rows = _forcing(tmp_path / "weather.csv")
    _aermet(air, rows)
    _case(air)
    shutil.move(air / "rates.csv", tmp_path / "rates.csv")
    cfg = C.load(_config(tmp_path))
    b = Basin(cfg, run="aermod-monroe", days=DAYS)
    try:
        b.run()
        out = b.write_outputs()
        t = {k: np.asarray(v, float) for k, v in b.ledger.table().items()}
        gens = [r for r in csv.DictReader(open(out / "grid_generators.csv")) if r["generator"] in UNITS.values()]
        booked = np.array([sum(float(r["nox_t"]) for r in gens if int(r["day"]) == d) for d in range(DAYS)]) * 1000
        fuel = np.array([sum(float(r["fuel_MWh"]) for r in gens if int(r["day"]) == d) for d in range(DAYS)])
        print(f"\nMonroe 1-4: dispatched {[round(sum(float(r['dispatched_MWh']) for r in gens if int(r['day']) == d)) for d in range(DAYS)]} MWh, "
              f"NOx booked {np.round(booked, 1).tolist()} kg, emitted {np.round(t['air:nox:emitted'], 1).tolist()} kg, "
              f"fence max {np.round(b.series['conc:aermod:nox:fence'], 2).tolist()} ug m-3")
        assert booked.sum() > 0, "Monroe ran no coal in these days: pick days it runs"
        assert np.allclose(t["air:nox:emitted"], t["air:nox:booked"], rtol=1e-9, atol=0)
        assert np.allclose(t["air:nox:booked"], booked, rtol=1e-12)
        assert np.allclose(booked, fuel * NOX, rtol=1e-12)
    finally:
        b.finalize()
        shutil.rmtree(RUNS / "aermod-monroe", ignore_errors=True)

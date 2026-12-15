"""Grid generators as AERMOD sources ([aermod] sources = {generator = "..."}; coupling/aermod.py,
docs/design/aermod-slot.md, "Grid generators as sources"): a generator of [grid]'s network with no plant user gives
AERMOD its hourly fuel times its rate in [grid] emission_rates, and AERMOD's emitted is paired with what the grid
booked for it.

On the synthetic grid with air (``examples/synthetic/grid_air.toml``) with Frankfurt Gas left to the grid (no plant
user, so its basin bus isn't the basin's) and a NOx rate for it [A]. A Monroe check on the study's MISO network runs
where ``BASINLEDGER_MISO_NETWORK`` names its pypsa-bmi config (tests/test_aermod_monroe.py)."""

from __future__ import annotations

import csv
import dataclasses
import shutil

import numpy as np
import pytest

from basinledger import config as C
from conftest import ROOT, RUNS

pytest.importorskip("pypsa_bmi")
pytest.importorskip("aermod_bmi")
SYNTHETIC = ROOT / "examples" / "synthetic"
DAYS = 3
NOX = 0.25          # kg NOx per MWh of fuel at Frankfurt Gas [A: test value]


def _aermod_built() -> bool:
    from aermod_bmi.bmi import find_executable
    try:
        find_executable()
    except Exception:  # noqa: BLE001
        return False
    return True


pytestmark = pytest.mark.skipif(not _aermod_built(), reason="no AERMOD with the exchange mode (aermod-bmi build)")


def rates(folder, rows=(("Frankfurt Gas", "", "nox", NOX), ("", "gas", "nox", 0.4))):
    p = folder / "rates.csv"
    folder.mkdir(parents=True, exist_ok=True)
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["generator", "carrier", "species", "kg_per_mwh_fuel"])
        w.writerows(rows)
    return p


def config(folder, plant=False, sources=None, with_rates=True) -> C.ExampleConfig:
    """grid_air.toml with Frankfurt Gas the grid's (no plant user) unless ``plant``, and its stacks on the generator."""
    cfg = C.load(SYNTHETIC / "grid_air.toml")
    cfg.run_folder = RUNS
    grid = {**cfg.grid, "basin_buses": [] if not plant else cfg.grid["basin_buses"]}
    if with_rates:
        grid["emission_rates"] = rates(folder)
    users = cfg.users if plant else [u for u in cfg.users if u.name != "plant"]
    sources = sources or {"STK1": ("generator:Frankfurt Gas", 0.6), "STK2": ("generator:Frankfurt Gas", 0.4)}
    return dataclasses.replace(cfg, grid=grid, users=users, aermod={**cfg.aermod, "sources": sources})


def run(cfg, name, days=DAYS):
    from basinledger.driver import Basin
    b = Basin(cfg, run=name, days=days)
    try:
        b.run()
        out = b.write_outputs()
    finally:
        b.finalize()
    return b, out


def start(cfg, name="aermod-gen-refused"):
    from basinledger.driver import Basin
    b = Basin(cfg, run=name, days=1)
    b.finalize()


def table(b):
    return {k: np.asarray(v, float) for k, v in b.ledger.table().items()}


@pytest.fixture(scope="module")
def generator(tmp_path_factory):
    b, out = run(config(tmp_path_factory.mktemp("rates")), "aermod-generator")
    yield b, out
    shutil.rmtree(RUNS / "aermod-generator", ignore_errors=True)


def test_aermod_emits_what_the_grid_booked_for_the_generator(generator):
    b, out = generator
    t = table(b)
    assert np.all(t["air:nox:booked"] > 0)
    assert np.allclose(t["air:nox:emitted"], t["air:nox:booked"], rtol=1e-9, atol=0)
    rows = [r for r in csv.DictReader(open(out / "grid_generators.csv")) if r["generator"] == "Frankfurt Gas"]
    assert len(rows) == DAYS
    assert np.allclose(t["air:nox:booked"], [float(r["nox_t"]) * 1000.0 for r in rows], rtol=1e-12)
    # its tonnes are its fuel at its own rate, over the carrier's
    assert np.allclose([float(r["nox_t"]) for r in rows], [float(r["fuel_MWh"]) * NOX / 1000.0 for r in rows],
                       rtol=1e-12)


def test_each_hour_is_the_generators_fuel_that_hour_at_its_rate(generator):
    b, out = generator
    rows = list(csv.DictReader(open(out / "aermod_hourly.csv")))
    assert len(rows) == 24 * DAYS
    last = np.array([float(r["emitted_kg"]) for r in rows if int(r["day"]) == DAYS - 1])
    i = b.grid.units.index("Frankfurt Gas")
    assert np.allclose(last, b.grid._fuel[i] * NOX, rtol=1e-12)   # MWh of fuel that hour x kg per MWh
    e = np.array([float(r["emitted_kg"]) for r in rows])
    assert e.std() > 0.01 * e.mean()                               # the dispatch's hours, not flat


def test_the_deposition_balance_holds(generator):
    b, _ = generator
    t = table(b)
    assert np.all(t["air:nox:deposited"] > 0)
    assert np.all(t["air:nox:over"] == 0)
    assert np.allclose(t["air:nox:leaving"], t["air:nox:emitted"] - t["air:nox:deposited"], rtol=1e-12)


def test_a_plant_user_and_a_grid_generator_together(tmp_path):
    """The plant user at Frankfurt Gas on one stack and Manchester Gas, the grid's, on the other: both carried, and
    the balance pairs what AERMOD was given with both bookings."""
    cfg = config(tmp_path, plant=True, sources={"STK1": ("plant", 1.0), "STK2": ("generator:Manchester Gas", 1.0)})
    b, out = run(cfg, "aermod-generator-mixed", days=2)
    try:
        t = table(b)
        assert np.allclose(t["air:nox:emitted"], t["air:nox:booked"], rtol=1e-9, atol=0)
        rows = list(csv.DictReader(open(out / "grid_generators.csv")))
        want = [sum(float(r["nox_t"]) for r in rows if int(r["day"]) == d
                    and r["generator"] in ("Frankfurt Gas", "Manchester Gas")) * 1000.0 for d in range(2)]
        assert np.allclose(t["air:nox:booked"], want, rtol=1e-12)
    finally:
        shutil.rmtree(RUNS / "aermod-generator-mixed", ignore_errors=True)


@pytest.mark.parametrize("sources, plant, with_rates, says", [
    ({"STK1": ("generator:Nowhere Gas", 1.0), "STK2": ("generator:Frankfurt Gas", 1.0)}, False, True,
     "'Nowhere Gas' isn't a generator"),
    ({"STK1": ("plant", 1.0), "STK2": ("generator:Frankfurt Gas", 1.0)}, True, True,
     "is plant user plant's: map the user"),
    (None, False, False, "has no rate for 'nox'"),
    ({"STK1": ("generator:Frankfurt Gas", 0.6), "STK2": ("generator:Frankfurt Gas", 0.3)}, False, True,
     "shares sum to"),
])
def test_generator_sources_refused(tmp_path, sources, plant, with_rates, says):
    with pytest.raises(ValueError, match=says):
        start(config(tmp_path, plant=plant, sources=sources, with_rates=with_rates))


@pytest.mark.parametrize("value", [{"generator": "Frankfurt Gas", "share": 0}, {"generator": ""},
                                   {"generator": "Frankfurt Gas", "user": "plant"}, "generator:Frankfurt Gas"])
def test_a_bad_generator_source_is_refused_in_the_config(tmp_path, value):
    with pytest.raises(ValueError, match="takes a plant user"):
        C._aermod(tmp_path / "x.toml", tmp_path, {"grid": {}, "forcing": {"campus": "w.csv"}, "aermod": {
            "input": "a.inp", "species": "nox", "receptors": "r.csv", "forcing": "forcing:campus",
            "sources": {"STK1": value}}})


def test_a_generator_source_in_the_config(tmp_path):
    a = C._aermod(tmp_path / "x.toml", tmp_path, {"grid": {}, "forcing": {"campus": "w.csv"}, "aermod": {
        "input": "a.inp", "species": "nox", "receptors": "r.csv", "forcing": "forcing:campus",
        "sources": {"STK1": {"generator": "Frankfurt Gas"}, "STK2": {"generator": "Frankfurt Gas", "share": 0.5},
                    "STK3": "plant"}}})
    assert a["sources"] == {"STK1": ("generator:Frankfurt Gas", 1.0), "STK2": ("generator:Frankfurt Gas", 0.5),
                            "STK3": ("plant", 1.0)}

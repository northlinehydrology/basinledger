"""The grid's air (design 0029, decision 2's study path): what each generator emits, by species, booked by carrier each
day, at ``[grid] emission_rates`` (by generator or carrier) or a plant user's own. Without a table or a plant's own,
nothing changes: CO2 is the carrier's, as before. Runs the synthetic grid alone (pypsa-bmi only)."""
from __future__ import annotations

import csv
import dataclasses

import numpy as np
import pytest

from basinledger.grid import read_rates, species_of
from conftest import RUNS
from test_grid import assert_restart_matches, config, run, table, with_users, GAS_CO2

pytest.importorskip("pypsa_bmi")
GENS = ["Manchester Wind", "Manchester Gas", "Norway Wind", "Norway Gas", "Frankfurt Wind", "Frankfurt Gas"]
CARRIERS = ["wind", "gas", "wind", "gas", "wind", "gas"]


def rates_file(tmp_path, rows):
    p = tmp_path / "rates.csv"
    with open(p, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["generator", "carrier", "species", "kg_per_mwh_fuel"])
        w.writerows(rows)
    return p


def generators(out):
    return list(csv.DictReader(open(out / "grid_generators.csv")))


def test_species_names():
    assert species_of("water_user_nitrogen~oxides__emission_rate") == "nox"
    assert species_of("water_user_carbon~dioxide__emission_rate") == "co2"
    assert species_of("water_user_mercury__emission_rate") == "mercury"
    assert species_of("water_user_water__withdrawal_volume_flux") is None


def test_a_generators_row_is_over_its_carriers(tmp_path):
    r = read_rates(rates_file(tmp_path, [["", "gas", "nox", "0.3"], ["Norway Gas", "", "nox", "0.1"],
                                         ["", "gas", "so2", "0.02"]]), GENS, CARRIERS)
    assert list(r["nox"]) == pytest.approx([np.nan, 3e-4, np.nan, 1e-4, np.nan, 3e-4], nan_ok=True)
    assert list(np.isnan(r["so2"])) == [True, False, True, False, True, False]


@pytest.mark.parametrize("row,says", [(["Norway Gas", "gas", "nox", "1"], "one of generator or carrier"),
                                      (["Oslo Gas", "", "nox", "1"], "isn't a generator"),
                                      (["", "coal", "nox", "1"], "carrier 'coal'"),
                                      (["", "gas", "nox", "-1"], "0 or more"),
                                      (["", "gas", "nox", "lots"], "a number")])
def test_a_bad_row_is_refused_by_line(tmp_path, row, says):
    with pytest.raises(ValueError, match=says):
        read_rates(rates_file(tmp_path, [row]), GENS, CARRIERS)


def test_without_rates_only_co2_is_booked_as_before():
    b, out = run(config(), "grid-air-none", days=3)
    t = table(b)
    assert [k for k in t if k.startswith("grid:") and k.split(":")[1] not in
            ("supply", "generation", "unserved", "storage", "load", "losses", "electricity", "fuel", "rejected",
             "not_made", "plant")] == ["grid:co2:gas"]
    assert np.allclose(t["grid:co2:gas"], t["grid:fuel:gas"] * GAS_CO2, rtol=1e-12)
    assert list(generators(out)[0])[-1] == "co2_t"


def test_rates_book_by_generator_and_carrier(tmp_path):
    p = rates_file(tmp_path, [["", "gas", "nox", "0.3"], ["Norway Gas", "", "nox", "0.1"], ["", "gas", "so2", "0.02"]])
    cfg = config(grid={**config().grid, "emission_rates": p})
    b, out = run(cfg, "grid-air-rates", days=4)
    t = table(b)
    rows = generators(out)
    assert list(rows[0])[-3:] == ["co2_t", "nox_t", "so2_t"]
    rate = {"Norway Gas": 0.1}
    for d in range(4):
        day = [r for r in rows if int(r["day"]) == d]
        for r in day:
            f = float(r["fuel_MWh"])
            want = f * rate.get(r["generator"], 0.3) / 1000.0 if r["carrier"] == "gas" else 0.0
            assert float(r["nox_t"]) == pytest.approx(want, rel=1e-12, abs=0.0), r["generator"]
            assert float(r["co2_t"]) == pytest.approx(f * (GAS_CO2 if r["carrier"] == "gas" else 0.0), rel=1e-12)
        for sp in ("nox", "so2", "co2"):
            got = sum(float(r[f"{sp}_t"]) for r in day if r["carrier"] == "gas")
            assert got == pytest.approx(t[f"grid:{sp}:gas"][d], rel=1e-12), sp
    assert "grid:nox:wind" not in t
    # the mapped plant (Frankfurt Gas) burns its own fuel at its generator's rate: it reports no air of its own
    plant = [r for r in rows if r["generator"] == "Frankfurt Gas"]
    assert np.allclose([float(r["fuel_MWh"]) for r in plant], t["heat:plant:fuel"], rtol=1e-12)


def test_a_plant_users_own_air_is_booked_as_its_own(tmp_path):
    p = rates_file(tmp_path, [["", "gas", "nox", "0.3"]])
    cfg = with_users(config(grid={**config().grid, "emission_rates": p}),
                     plant={"component": "basinledger.testing:SyntheticPlantWithAir"})
    b, out = run(cfg, "grid-air-own", days=4)
    t = table(b)
    rows = generators(out)
    plant = [r for r in rows if r["generator"] == "Frankfurt Gas"]
    fuel = np.array([float(r["fuel_MWh"]) for r in plant])
    assert fuel.sum() > 0
    # its own NOx (0.25 kg/MWh of fuel) and CO2 (181), not the table's 0.3 or the carrier's 240
    assert np.allclose([float(r["nox_t"]) for r in plant], fuel * 0.25 / 1000.0, rtol=1e-9)
    assert np.allclose([float(r["co2_t"]) for r in plant], fuel * 181.0 / 1000.0, rtol=1e-9)
    for d in range(4):
        day = [r for r in rows if int(r["day"]) == d and r["carrier"] == "gas"]
        for sp in ("nox", "co2"):
            assert sum(float(r[f"{sp}_t"]) for r in day) == pytest.approx(t[f"grid:{sp}:gas"][d], rel=1e-12)


def test_a_restart_with_air_continues_to_the_byte(tmp_path):
    p = rates_file(tmp_path, [["", "gas", "nox", "0.3"]])
    cfg = with_users(config(grid={**config().grid, "emission_rates": p}),
                     plant={"component": "basinledger.testing:SyntheticPlantWithAir"})
    assert_restart_matches(cfg, "grid-air")


def test_a_pause_saved_without_the_air_carries_on_with_it(tmp_path):
    """A pause saved with no emission rates (or by 0.35.0, before species were booked) carries on with them: the
    generators' saved days are the saved fuel x the rate. One whose plant user reports its own air is refused."""
    from basinledger.driver import Basin
    w = Basin(config(), run="grid-air-warm", days=6)
    try:
        w.run(2)
        w.save(RUNS / "grid-air-state")
    finally:
        w.finalize()
    rates = rates_file(tmp_path, [["", "gas", "nox", "0.3"]])
    cfg = config(grid={**config().grid, "emission_rates": rates})
    b, out = run(cfg, "grid-air-restarted", days=6, restart=RUNS / "grid-air-state")
    whole, whole_out = run(cfg, "grid-air-whole", days=6)
    assert (out / "grid_generators.csv").read_bytes() == (whole_out / "grid_generators.csv").read_bytes()
    own = with_users(cfg, plant={"component": "basinledger.testing:SyntheticPlantWithAir"})
    with pytest.raises(ValueError, match="warm up again"):
        Basin(own, run="grid-air-refused", days=6, restart=RUNS / "grid-air-state")

"""The reach heat balance (temperature.py): energy closes, mixing is by volume, and the floor's heat is counted."""

from __future__ import annotations

import pytest

from basinledger.temperature import RHO_C, Coefficients, reach_heat_balance

GEO = {"wd": 10.0, "dp": 1.0, "slp": 0.001, "len": 3.0, "mann": 0.05}
SUMMER = dict(tave=22.0, rhum=0.7, wind=3.0, solar=24.0, solar_max=30.0)
WINTER = dict(tave=-12.0, rhum=0.8, wind=6.0, solar=4.0, solar_max=9.0)
AUTUMN = dict(tave=4.0, rhum=0.8, wind=4.0, solar=6.0, solar_max=12.0)  # cooling, short of the floor


def run(parts, weather, **coef):
    return reach_heat_balance(parts, **weather, geo=GEO, q_in=2.0, q_out=2.0, area_ha=20000.0,
                              coef=Coefficients(**coef))


@pytest.mark.parametrize("weather", [SUMMER, WINTER])
def test_energy_closes(weather):
    r = run([(100000.0, 14.0), (40000.0, 8.0), (5000.0, 20.0)], weather)
    assert r["in_J"] + r["exchanged_J"] + r["floor_J"] == pytest.approx(r["out_J"], rel=1e-12)
    assert r["out_J"] == pytest.approx(RHO_C * r["volume_m3"] * r["t_out"], rel=1e-12)


def test_mixing_is_by_volume():
    r = run([(100000.0, 14.0), (50000.0, 8.0)], SUMMER, heat_exchange=False)
    assert r["t_init"] == pytest.approx((100000 * 14 + 50000 * 8) / 150000)
    assert r["t_out"] == pytest.approx(r["t_init"]) and r["exchanged_J"] == 0.0


def test_more_groundwater_cools_a_summer_reach():
    warm = run([(100000.0, 18.0), (10000.0, 7.0)], SUMMER)
    cool = run([(100000.0, 18.0), (60000.0, 7.0)], SUMMER)
    assert cool["t_out"] < warm["t_out"]


def test_exchange_heads_toward_equilibrium():
    r = run([(100000.0, 10.0)], SUMMER)
    assert (r["t_eq"] - r["t_init"]) * (r["t_out"] - r["t_init"]) > 0


def test_travel_time_is_at_the_days_flow():
    """The travel time comes from a Manning velocity at the day's inflow; ``travel_flow = "peak"`` takes SWAT+'s
    Fuller and Peck peak rate, as ch_temp, which on the same day matches the day's flow scaled by that ratio."""
    day = run([(100000.0, 10.0)], SUMMER)
    dep = (2.0 * GEO["mann"] / (GEO["wd"] * GEO["slp"] ** 0.5)) ** 0.6
    assert day["travel_s"] == pytest.approx(GEO["len"] * 1000.0 / (2.0 / (GEO["wd"] * dep)))
    ratio = 1.0 + 2.66 * (20000.0 / 100.0) ** -0.3
    peak = run([(100000.0, 10.0)], SUMMER, travel_flow="peak")
    scaled = reach_heat_balance([(100000.0, 10.0)], **SUMMER, geo=GEO, q_in=2.0 * ratio, q_out=2.0,
                                area_ha=20000.0, coef=Coefficients())
    assert peak["travel_s"] == pytest.approx(scaled["travel_s"]) and peak["travel_s"] < day["travel_s"]


@pytest.mark.parametrize("weather", [SUMMER, AUTUMN])
def test_the_days_flow_moves_the_reach_further(weather):
    """Slower water stays longer and goes further toward the equilibrium than at the peak rate, more so on a small
    stream, where the peak rate is furthest from the day's flow."""
    def moved(area_ha, q, travel_flow):
        r = reach_heat_balance([(q * 86400.0, 10.0)], **weather, geo=GEO, q_in=q, q_out=q, area_ha=area_ha,
                               coef=Coefficients(travel_flow=travel_flow))
        return abs(r["t_out"] - r["t_init"])
    small, large = (100.0, 0.05), (100000.0, 10.0)
    assert moved(*small, "day") > moved(*small, "peak") and moved(*large, "day") > moved(*large, "peak")
    assert moved(*small, "day") / moved(*small, "peak") > moved(*large, "day") / moved(*large, "peak")


def test_travel_flow_is_day_or_peak():
    with pytest.raises(ValueError, match="travel_flow"):
        Coefficients(travel_flow="mean")


def test_the_floor_is_counted():
    r = run([(100000.0, 0.5)], WINTER)
    assert r["t_out"] == pytest.approx(0.001)
    assert r["floor_J"] > 0
    assert r["in_J"] + r["exchanged_J"] + r["floor_J"] == pytest.approx(r["out_J"], rel=1e-9, abs=1e-3)


@pytest.mark.slow
def test_on_a_coupled_run(swatplus):
    """The heat balance on the synthetic two-way run (testing G4): it closes every reach and day, follows the
    seasons, and colder groundwater makes a cooler summer stream."""
    import numpy as np
    from basinledger import config as C
    from basinledger.driver import Basin
    from basinledger.temperature import stream_temperature
    from conftest import ROOT, RUNS
    cfg = C.load(ROOT / "examples" / "synthetic" / "two_way.toml")
    cfg.run_folder = RUNS
    cfg.outputs = dict(cfg.outputs, temperature=True)
    b = Basin(cfg, run="two-way-temperature", days=730)
    b.run()
    b.write_outputs()
    b.finalize()
    run = RUNS / "two-way-temperature"
    r = stream_temperature(run)
    h = r["heat"]
    np.testing.assert_allclose(h["in_J"] + h["exchanged_J"] + h["floor_J"], h["out_J"], rtol=1e-9, atol=1.0)
    t = r["temperature"][:, 0]
    months = np.array([int(d[5:7]) for d in r["dates"]])
    assert np.isfinite(t).all()
    assert t[np.isin(months, (7, 8))].mean() > t[np.isin(months, (1, 2))].mean()
    # the land's runoff and lateral flow reach the channel (cha01's routing unit is rtu001: before Dec 2, 2026 the
    # name rule looked for rtu01 and the land's water never arrived)
    assert r["sources"]["surface"][:, 0].sum() > 0 and r["sources"]["lateral"][:, 0].sum() > 0
    # colder groundwater cools the mixed inflow on every day groundwater flows in. With the exchange on, the summer
    # outflow can come out a little warmer: ch_temp's exchange coefficient rises with the inflow's temperature, so a
    # colder inflow lowers it and raises the equilibrium temperature, which wins where groundwater is a small share
    # of the flow (about 5% of the synthetic channel's summer inflow once the land's water is counted)
    mixed = stream_temperature(run, Coefficients(heat_exchange=False))
    cold = stream_temperature(run, Coefficients(heat_exchange=False, gw_temperature=2.0))
    gw = mixed["sources"]["groundwater"][:, 0] > 0
    assert gw.any()
    assert (cold["temperature"][gw, 0] < mixed["temperature"][gw, 0]).all()


def test_the_stepper_needs_swatplus_bmi_020(tmp_path):
    """Stream temperature during the run reads swatplus-bmi 0.20.0's HRU runoff, lateral flow and snowmelt; an older
    swatplus-bmi is refused at start-up, naming what's missing."""
    import datetime as dt

    from basinledger.temperature import Stepper

    class Old:
        def has(self, var):
            return var not in ("land_surface_water__runoff_volume_flux", "soil_water__lateral_flow_volume_flux",
                               "snowpack__melt_volume_flux")
    with pytest.raises(ValueError, match="swatplus-bmi 0.20.0") as e:
        Stepper(tmp_path, Old(), dt.date(2010, 1, 1))
    assert "snowpack__melt_volume_flux" in str(e.value)

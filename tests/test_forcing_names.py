"""The weather basinledger sends a waterledger-models user goes under names the user takes.

The driver sets only the inputs a component lists (driver.py ``_forcing``), so a weather name the component doesn't
list is dropped without a word, and the component runs on its own default. Both sides use the CSDMS Standard Names
the BMI wrappers share (waterledger-models from 3.37.0): these tests fail if either side's names move alone.
"""

from __future__ import annotations

import datetime as dt

import pytest

from basinledger import forcing as F
from basinledger.forcing import Hourly, daily, hourly_inputs
from conftest import ROOT

CAMPUS = ROOT / "examples" / "synthetic" / "weather" / "campus.csv"

# every weather name forcing.py can send a user, and its units there
SENT = {F.TEMPERATURE: "degC", F.HUMIDITY: "percent", F.PRECIPITATION: "m s-1", F.SHORTWAVE: "W m-2",
        F.WIND: "m s-1", F.REFERENCE_ET: "m s-1", F.TEMPERATURE_MAX: "degC", F.TEMPERATURE_MIN: "degC"}
# weather a component takes that basinledger leaves at the component's own value (forcing.py's docstring)
NOT_SENT = {"atmosphere_bottom_air__pressure", "atmosphere_bottom_air_water_vapor__mass_fraction",
            "land_surface_radiation~incoming~longwave__energy_flux"}
# waterledger-models' user components that take weather, and what each takes of basinledger's
TAKES = {
    "datacenter.bmi:CoolingWaterBmi": {F.TEMPERATURE, F.HUMIDITY},
    "datacenter.bmi:LakeCoolingBmi": {F.WIND},
    "ponds.bmi:CoolingPondBmi": {F.TEMPERATURE, F.HUMIDITY, F.PRECIPITATION, F.SHORTWAVE, F.WIND},
    "ponds.bmi:TailingsPondBmi": {F.TEMPERATURE, F.HUMIDITY, F.PRECIPITATION, F.SHORTWAVE, F.WIND},
    "ponds.bmi:WastewaterLagoonBmi": {F.TEMPERATURE, F.HUMIDITY, F.PRECIPITATION, F.SHORTWAVE, F.WIND},
    "thermal.bmi:ThermalPlantBmi": {F.TEMPERATURE, F.HUMIDITY, F.WIND},
    "gas.bmi:GasPlantBmi": {F.TEMPERATURE, F.HUMIDITY, F.WIND},
    "battery.bmi:BatteryCellBmi": {F.TEMPERATURE, F.HUMIDITY, F.WIND},
    "grid.bmi:GridWaterBmi": {F.TEMPERATURE},
    "grid.bmi:GridEmissionsBmi": {F.TEMPERATURE},
}


def weather(names):
    return {v for v in names if v.startswith(("atmosphere", "land_surface_radiation"))}


def component(spec):
    import importlib
    module, cls = spec.split(":")
    return getattr(importlib.import_module(f"waterledger_models.{module}"), cls)()


def test_what_forcing_sends_is_its_named_weather():
    """A [forcing] place's hourly series, and a daily component's day from it, go under SENT's names."""
    series = hourly_inputs(Hourly(CAMPUS), dt.datetime(2010, 1, 1))
    assert series and set(series) <= set(SENT)
    assert set(daily(series, set(SENT))) <= set(SENT)


@pytest.mark.parametrize("spec", sorted(TAKES))
def test_a_users_weather_is_under_its_input_names(spec):
    """Each name basinledger sends a component is among its inputs, in the same units; and each weather input it
    lists is one basinledger sends, or one it leaves at the component's value on purpose."""
    pytest.importorskip("waterledger_models")
    bmi = component(spec)
    ins = set(bmi.get_input_var_names())
    assert TAKES[spec] <= ins, f"{spec} doesn't take {sorted(TAKES[spec] - ins)}"
    assert weather(ins) - NOT_SENT == TAKES[spec]
    for name in TAKES[spec]:
        assert bmi.get_var_units(name) == SENT[name], name


def test_the_outdoor_users_weather_is_what_forcing_sends():
    """Homes, turf, herds and a town's supply system take outdoor.WEATHER_INPUTS: every name and unit forcing.py has."""
    outdoor = pytest.importorskip("waterledger_models.users.outdoor")
    assert outdoor.WEATHER_INPUTS == SENT


def test_every_name_forcing_sends_has_a_user():
    """A name no waterledger-models user takes would be dropped by every one of them."""
    pytest.importorskip("waterledger_models")
    from waterledger_models.users import outdoor
    taken = set().union(*TAKES.values(), outdoor.WEATHER_INPUTS)
    assert set(SENT) <= taken

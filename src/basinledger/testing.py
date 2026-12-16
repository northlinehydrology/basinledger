"""A synthetic water user for the tests: a BMI component with the common water-user variables and nothing else.

It stands for any large user. Withdrawal follows a daily and a seasonal cycle; a fixed fraction is consumed (evaporated);
an optional gain enters with the return; all dissolved solids withdrawn leave in the return, since evaporation carries
none. Its numbers mean nothing physically; they only exercise the interface.

Config (TOML, all optional):
    withdrawal = 0.006          # m3 s-1, mean
    consumed_fraction = 0.7
    gain_fraction = 0.0         # of withdrawal
    intake_tds = 0.3            # kg m-3 of dissolved solids in the water withdrawn
    power = 50.0                # MW
    dry_withdrawal = 0.1        # in dry mode, the share of withdrawal still taken (staff and process water)
    dry_power = 1.15            # in dry mode, power x this
    time_step = 3600            # s
    intake_species = []         # e.g. ["chloride"]: an input water_user_intake_water_<c>__mass_concentration (kg m-3)
                                #   for each, all of it returned (water_user_return_water_<c>__mass_flux)
"""

from __future__ import annotations

import math
import tomllib

import datetime as _dt

import numpy as np
from bmipy import Bmi

OUTPUTS = {
    "water_user_water__withdrawal_volume_flux": "m3 s-1",
    "water_user_water__gain_volume_flux": "m3 s-1",
    "water_user_water__consumption_volume_flux": "m3 s-1",
    "water_user_water__return_volume_flux": "m3 s-1",
    "water_user_return_water__temperature": "degC",
    "water_user_return_water_dissolved_solids__mass_flux": "kg s-1",
    "water_user__electric_power": "MW",
}
INPUTS = {
    "water_user_water__withdrawal_volume_flux_limit": "m3 s-1",  # a cap set by a feedback rule; inf = none
    "water_user__dry_mode_flag": "1",                            # 1 = dry: no evaporative cooling
}


class SyntheticUser(Bmi):
    _name = "Basin Ledger synthetic water user"

    def __init__(self):
        self._outputs, self._inputs = dict(OUTPUTS), dict(INPUTS)
        self._intake: list[str] = []
        self._v = {k: np.zeros(1) for k in [*OUTPUTS, *INPUTS]}
        self._v["water_user_water__withdrawal_volume_flux_limit"][:] = np.inf
        self._t = 0.0
        self._dt = 3600.0
        self._end = 100 * 365 * 86400.0
        self.p = dict(withdrawal=0.006, consumed_fraction=0.7, gain_fraction=0.0, intake_tds=0.3, power=50.0,
                      dry_withdrawal=0.1, dry_power=1.15)

    def initialize(self, config_file=None):
        cfg = {}
        if config_file:
            with open(config_file, "rb") as f:
                cfg = tomllib.load(f)
        self._dt = float(cfg.pop("time_step", 3600.0))
        self._intake = list(cfg.pop("intake_species", []))
        self._mode = str(cfg.pop("mode", "free"))  # design 0028's modes, only reported (B11)
        # a constrained user's model totals by period (B20): kept, not used
        self.model_totals = cfg.pop("model_totals", None)
        self.model_outdoor_totals = cfg.pop("model_outdoor_totals", None)
        cfg.pop("record_granularity", None)
        # what its source delivered yesterday, given back (B4): taken as an input and kept by day, nothing else
        self.delivered_seen: dict[int, float] = {}
        # its fields' soil (B6): taken as inputs and kept by day, nothing else
        self.soil_seen: dict[int, tuple] = {}
        if cfg.pop("soil_input", False):
            for v, u in (("soil_water__depth", "m"), ("soil_water__field_capacity_depth", "m"),
                         ("soil_top_layer__temperature", "degC")):
                self._inputs[v] = u
                self._v[v] = np.full(1, np.nan)
        if cfg.pop("delivered_input", False):
            self._inputs["water_user_water__delivered_volume_flux"] = "m3 s-1"
            self._v["water_user_water__delivered_volume_flux"] = np.full(1, np.nan)
        # returns by destination (design 0028, B1): parts = {ground = 0.2, ...}, each a share of the return, with
        # that share of each constituent in it (well mixed)
        self._parts = {d: float(x) for d, x in cfg.pop("parts", {}).items()}
        if set(self._parts) - {"sewer", "stream", "ground", "land"} or sum(self._parts.values()) > 1.0 + 1e-12:
            raise ValueError(f"parts: shares of the return to sewer, stream, ground or land; got {self._parts}")
        # a part's own temperature, C (part_temperatures = {stream = 12.0}): reported as
        # water_user_<dest>_return_water__temperature, the return's mean staying the return's (a campus's condensate)
        self._part_t = {d: float(x) for d, x in cfg.pop("part_temperatures", {}).items()}
        if set(self._part_t) - set(self._parts):
            raise ValueError(f"part_temperatures: for parts it has; got {self._part_t}")
        for c in self._intake:
            self._inputs[f"water_user_intake_water_{c}__mass_concentration"] = "kg m-3"
            self._outputs[f"water_user_return_water_{c}__mass_flux"] = "kg s-1"
        for d in self._parts:
            self._outputs[f"water_user_water__{d}_return_volume_flux"] = "m3 s-1"
            for c in ["dissolved_solids", *self._intake]:
                self._outputs[f"water_user_{d}_return_water_{c}__mass_flux"] = "kg s-1"
        for d in self._part_t:
            self._outputs[f"water_user_{d}_return_water__temperature"] = "degC"
        self._v.update({k: np.zeros(1) for k in [*self._outputs, *self._inputs] if k not in self._v})
        unknown = set(cfg) - set(self.p)
        if unknown:
            raise ValueError(f"unknown parameters: {sorted(unknown)}")
        self.p.update({k: float(v) for k, v in cfg.items()})
        self._t = 0.0

    def update(self):
        if "water_user_water__delivered_volume_flux" in self._inputs:
            self.delivered_seen[int(self._t // 86400.0)] = float(self._v["water_user_water__delivered_volume_flux"][0])
        if "soil_water__depth" in self._inputs:
            self.soil_seen[int(self._t // 86400.0)] = tuple(float(self._v[v][0]) for v in (
                "soil_water__depth", "soil_water__field_capacity_depth", "soil_top_layer__temperature"))
        mid = self._t + self._dt / 2  # the step's midpoint sets its rates
        self._t += self._dt
        hour = (mid / 3600.0) % 24
        doy = (mid / 86400.0) % 365.25
        w = self.p["withdrawal"] * (1 + 0.2 * math.sin(2 * math.pi * (hour - 9) / 24)) \
            * (1 + 0.3 * math.sin(2 * math.pi * (doy - 110) / 365.25))
        dry = self._v["water_user__dry_mode_flag"][0] >= 0.5
        if dry:
            w *= self.p["dry_withdrawal"]
        w = min(w, float(self._v["water_user_water__withdrawal_volume_flux_limit"][0]))
        f = 0.2 if dry else self.p["consumed_fraction"]
        g = self.p["gain_fraction"] * w
        c = f * w
        self._v["water_user_water__withdrawal_volume_flux"][0] = w
        self._v["water_user_water__gain_volume_flux"][0] = g
        self._v["water_user_water__consumption_volume_flux"][0] = c
        self._v["water_user_water__return_volume_flux"][0] = (w - c) + g
        self._v["water_user_return_water_dissolved_solids__mass_flux"][0] = w * self.p["intake_tds"]
        self._v["water_user_return_water__temperature"][0] = 25.0 + 5.0 * math.sin(2 * math.pi * (doy - 110) / 365.25)
        self._v["water_user__electric_power"][0] = self.p["power"] * (self.p["dry_power"] if dry else 1.0)
        for c in self._intake:  # evaporation carries none: what is taken in is returned
            self._v[f"water_user_return_water_{c}__mass_flux"][0] = \
                w * self._v[f"water_user_intake_water_{c}__mass_concentration"][0]
        for d, x in getattr(self, "_parts", {}).items():
            self._v[f"water_user_water__{d}_return_volume_flux"][0] = \
                x * self._v["water_user_water__return_volume_flux"][0]
            for c in ["dissolved_solids", *self._intake]:
                self._v[f"water_user_{d}_return_water_{c}__mass_flux"][0] = \
                    x * self._v[f"water_user_return_water_{c}__mass_flux"][0]
        for d, t in getattr(self, "_part_t", {}).items():
            self._v[f"water_user_{d}_return_water__temperature"][0] = t

    def update_until(self, time):
        while self._t + self._dt <= time + 1e-9:
            self.update()

    def get_mode(self):
        """Its mode (replay, constrained or free), as waterledger-models' users give it; it runs the same in each."""
        return getattr(self, "_mode", "free")

    def finalize(self):
        pass

    def get_component_name(self):
        return self._name

    def get_input_item_count(self):
        return len(self._inputs)

    def get_output_item_count(self):
        return len(self._outputs)

    def get_input_var_names(self):
        return tuple(self._inputs)

    def get_output_var_names(self):
        return tuple(self._outputs)

    def get_var_grid(self, name):
        self._units(name)
        return 0

    def _units(self, name):
        return {**self._outputs, **self._inputs}[name]

    def get_var_type(self, name):
        return "float64"

    def get_var_units(self, name):
        return self._units(name)

    def get_var_itemsize(self, name):
        return 8

    def get_var_nbytes(self, name):
        return 8

    def get_var_location(self, name):
        return "node"

    def get_current_time(self):
        return self._t

    def get_start_time(self):
        return 0.0

    def get_end_time(self):
        return self._end

    def get_time_units(self):
        return "s"

    def get_time_step(self):
        return self._dt

    def get_value(self, name, dest):
        dest[:] = self._v[name]
        return dest

    def get_value_ptr(self, name):
        return self._v[name]

    def get_value_at_indices(self, name, dest, inds):
        dest[:] = self._v[name].take(inds)
        return dest

    def set_value(self, name, src):
        if name not in self._inputs:
            raise KeyError(f"{name} is not an input variable")
        self._v[name][:] = src

    def set_value_at_indices(self, name, inds, src):
        self.set_value(name, src)

    def get_grid_rank(self, grid):
        return 0

    def get_grid_size(self, grid):
        return 1

    def get_grid_type(self, grid):
        return "scalar"

    def get_grid_node_count(self, grid):
        return 1

    def get_grid_edge_count(self, grid):
        return 0

    def get_grid_face_count(self, grid):
        return 0

    def _none(self, *a):
        raise NotImplementedError("scalar grid")

    get_grid_shape = get_grid_spacing = get_grid_origin = _none
    get_grid_x = get_grid_y = get_grid_z = _none
    get_grid_edge_nodes = get_grid_face_edges = get_grid_face_nodes = get_grid_nodes_per_face = _none


# A synthetic thermal plant: a stand-in for waterledger-models' ThermalPlantBmi (design 0026), with its variable names.
PLANT_INPUTS = {
    "power_plant__electric_power": "MW",                       # the dispatch, set from the grid
    "power_plant_intake_water__temperature": "degC",
    "atmosphere_bottom_air__temperature": "degC",
    "water_user_water__withdrawal_volume_flux_limit": "m3 s-1",
}
PLANT_OUTPUTS = {
    "water_user_water__withdrawal_volume_flux": "m3 s-1",
    "water_user_water__gain_volume_flux": "m3 s-1",
    "water_user_water__consumption_volume_flux": "m3 s-1",
    "water_user_water__evaporation_volume_flux": "m3 s-1",
    "water_user_water__return_volume_flux": "m3 s-1",
    "water_user_water__volume": "m3",
    "water_user_return_water__temperature": "degC",
    "power_plant__electric_power_output": "MW",
    "power_plant__curtailed_electric_power": "MW",
    "power_plant__derated_electric_power": "MW",
    "power_plant__available_capacity_fraction": "1",
    "water_user__electric_power": "MW",
    "water_user__fuel_power": "MW",
    "water_user__sensible_heat_to_water_power": "MW",
    "water_user__latent_heat_to_water_power": "MW",
    "water_user__heat_to_air_power": "MW",
    "water_user__stack_heat_power": "MW",
}
RHO, CP = 1000.0, 4186.0  # water, kg m-3 and J kg-1 K-1


def latent_heat(t_c: float) -> float:
    """Latent heat of vaporization of water at t_c, J kg-1 (FAO-56: 2.501 - 0.002361 T MJ kg-1)."""
    return (2.501 - 0.002361 * t_c) * 1e6


class SyntheticPlant(SyntheticUser):
    """A thermal plant behind the water-user interface, with ThermalPlantBmi's variable names, for the grid slot's
    tests. Its numbers mean nothing; its balances close every step:

        dispatch = output + curtailed + derated
        fuel = output + sensible + latent + heat to air + stack            (MW, fuel at the net efficiency)
        latent = evaporation x 1000 x L(intake temperature);  sensible = 1000 x 4186 x return x (return - intake temp)
        withdrawal = consumption (evaporation) + return (blowdown, ``cycles`` - 1 parts in ``cycles``)

    Available capacity is ``available`` of ``capacity_mw``, or ``derated_share`` from day ``derated_from_day`` on
    (a schedule standing in for water and air derating, which the real plant computes). Dispatch above it is derated;
    dispatch the withdrawal limit can't cool is curtailed. Its auxiliary load (``water_user__electric_power``) comes from
    its own output, and its heat is in the heat to air, as ThermalPlantBmi's.

    Config (TOML, all optional): capacity_mw = 400, efficiency = 0.35, stack_share = 0.12 (of fuel), latent_share =
    0.8 (of the cooling's heat), cycles = 4, blowdown_rise = 6 (C), aux_share = 0.05 (of output), available = 1.0,
    derated_from_day = -1 (none), derated_share = 0.6, intake_temperature = 20, time_step = 3600.
    """

    _name = "Basin Ledger synthetic thermal plant"

    def __init__(self):
        super().__init__()
        self._outputs, self._inputs = dict(PLANT_OUTPUTS), dict(PLANT_INPUTS)
        self._v = {k: np.zeros(1) for k in [*PLANT_OUTPUTS, *PLANT_INPUTS]}
        self.p = dict(capacity_mw=400.0, efficiency=0.35, stack_share=0.12, latent_share=0.8, cycles=4.0,
                      blowdown_rise=6.0, aux_share=0.05, available=1.0, derated_from_day=-1.0, derated_share=0.6,
                      intake_temperature=20.0)

    def initialize(self, config_file=None):
        cfg = {}
        if config_file:
            with open(config_file, "rb") as f:
                cfg = tomllib.load(f)
        self._dt = float(cfg.pop("time_step", 3600.0))
        unknown = set(cfg) - set(self.p)
        if unknown:
            raise ValueError(f"unknown parameters: {sorted(unknown)}")
        self.p.update({k: float(v) for k, v in cfg.items()})
        for v in self._v.values():
            v[:] = 0.0
        self._v["water_user_water__withdrawal_volume_flux_limit"][:] = np.inf
        self._v["power_plant_intake_water__temperature"][:] = self.p["intake_temperature"]
        self._v["atmosphere_bottom_air__temperature"][:] = 20.0
        self._t = 0.0

    def update(self):
        p, v = self.p, self._v
        day = int((self._t + self._dt / 2) // 86400.0)
        self._t += self._dt
        share = p["derated_share"] if 0 <= p["derated_from_day"] <= day else p["available"]
        avail = share * p["capacity_mw"]
        dispatch = float(v["power_plant__electric_power"][0])
        t_in = float(v["power_plant_intake_water__temperature"][0])
        lat = latent_heat(t_in)
        # per MW of output: the cooling's heat, the water it evaporates and the blowdown
        cool = 1.0 / p["efficiency"] - 1.0 - p["stack_share"] / p["efficiency"]
        evap = p["latent_share"] * cool * 1e6 / (RHO * lat)
        blow = evap / (p["cycles"] - 1.0)
        made = min(dispatch, avail)
        derated = dispatch - made
        limit = float(v["water_user_water__withdrawal_volume_flux_limit"][0])
        curtailed = 0.0
        if made > 0 and made * (evap + blow) > limit:
            curtailed = made - limit / (evap + blow)
            made -= curtailed
        fuel = made / p["efficiency"]
        e, r = made * evap, made * blow
        latent = e * RHO * lat / 1e6
        sensible = RHO * CP * r * p["blowdown_rise"] / 1e6
        stack = p["stack_share"] * fuel
        v["water_user_water__withdrawal_volume_flux"][0] = e + r
        v["water_user_water__consumption_volume_flux"][0] = e
        v["water_user_water__evaporation_volume_flux"][0] = e
        v["water_user_water__return_volume_flux"][0] = r
        v["water_user_return_water__temperature"][0] = t_in + p["blowdown_rise"]
        v["power_plant__electric_power_output"][0] = made
        v["power_plant__curtailed_electric_power"][0] = curtailed
        v["power_plant__derated_electric_power"][0] = derated
        v["power_plant__available_capacity_fraction"][0] = share
        v["water_user__electric_power"][0] = p["aux_share"] * made
        v["water_user__fuel_power"][0] = fuel
        v["water_user__sensible_heat_to_water_power"][0] = sensible
        v["water_user__latent_heat_to_water_power"][0] = latent
        v["water_user__heat_to_air_power"][0] = fuel - made - sensible - latent - stack
        v["water_user__stack_heat_power"][0] = stack


class SyntheticPlantWithAir(SyntheticPlant):
    """The synthetic plant reporting its own emissions, as waterledger-models' GasPlantBmi does (design 0029): NOx and
    CO2 at fixed rates per MWh of its fuel (config ``nox_kg_per_mwh_fuel`` = 0.25, ``co2_kg_per_mwh_fuel`` = 181.0),
    in kg s-1. Its numbers mean nothing; they exercise the grid slot's booking of a plant's own air."""

    _name = "Basin Ledger synthetic thermal plant with air"
    AIR = {"water_user_nitrogen~oxides__emission_rate": "nox_kg_per_mwh_fuel",
           "water_user_carbon~dioxide__emission_rate": "co2_kg_per_mwh_fuel"}

    def __init__(self):
        super().__init__()
        self._outputs.update({k: "kg s-1" for k in self.AIR})
        self._v.update({k: np.zeros(1) for k in self.AIR})
        self.p.update(nox_kg_per_mwh_fuel=0.25, co2_kg_per_mwh_fuel=181.0)

    def update(self):
        super().update()
        fuel = float(self._v["water_user__fuel_power"][0])
        for k, rate in self.AIR.items():
            self._v[k][0] = fuel * self.p[rate] / 3600.0


# A synthetic set of emergency diesels: a stand-in for waterledger-models' EmergencyDieselBmi (design 0029), with its
# variable names, for the scheduled plant's tests (schedule.py, grid.py).
DIESEL_INPUTS = {"power_plant__electric_power_demand": "MW", "fire_pump__shaft_power_demand": "MW"}
DIESEL_SPECIES = ("nitrogen~oxides", "carbon~dioxide")
DIESEL_OUTPUTS = {
    "water_user_water__withdrawal_volume_flux": "m3 s-1",
    "water_user_water__gain_volume_flux": "m3 s-1",
    "water_user_water__consumption_volume_flux": "m3 s-1",
    "water_user_water__return_volume_flux": "m3 s-1",
    "power_plant__electric_power_output": "MW",
    "power_plant__unserved_electric_power": "MW",
    "fire_pump__shaft_power_output": "MW",
    "fire_pump__unserved_shaft_power": "MW",
    "water_user__fuel_power": "MW",
    "water_user__rejected_heat_power": "MW",
    **{f"water_user_{sp}__emission_rate": "kg s-1" for sp in DIESEL_SPECIES},
    **{f"fire_pump_{sp}__emission_rate": "kg s-1" for sp in DIESEL_SPECIES},
}


class SyntheticDiesel(SyntheticUser):
    """Emergency generators and a fire pump behind EmergencyDieselBmi's names, for the scheduled plant's tests. Its numbers
    mean nothing; its balances close every step:

        electricity = min(asked, units x unit_mw);  shaft = min(fire pump asked, fire_pump_mw)
        fuel = (electricity / alternator + shaft) / efficiency = electricity + shaft + rejected heat
        NOx = (generators' brake MWh x nox_gen + the fire pump's x nox_pump), kg per MWh; CO2 per MWh of fuel
        no water

    Config (TOML, all optional): units = 3, unit_mw = 2.0, fire_pump_mw = 0.3, alternator = 0.96, efficiency = 0.36,
    nox_gen = 6.4, nox_pump = 4.0 (kg per brake MWh), co2_per_mwh_fuel = 266.0 (kg), time_step = 3600.
    """

    _name = "Basin Ledger synthetic emergency diesels"

    def __init__(self):
        super().__init__()
        self._outputs, self._inputs = dict(DIESEL_OUTPUTS), dict(DIESEL_INPUTS)
        self._v = {k: np.zeros(1) for k in [*DIESEL_OUTPUTS, *DIESEL_INPUTS]}
        self.p = dict(units=3.0, unit_mw=2.0, fire_pump_mw=0.3, alternator=0.96, efficiency=0.36, nox_gen=6.4,
                      nox_pump=4.0, co2_per_mwh_fuel=266.0)

    def initialize(self, config_file=None):
        cfg = {}
        if config_file:
            with open(config_file, "rb") as f:
                cfg = tomllib.load(f)
        self._dt = float(cfg.pop("time_step", 3600.0))
        unknown = set(cfg) - set(self.p)
        if unknown:
            raise ValueError(f"unknown parameters: {sorted(unknown)}")
        self.p.update({k: float(v) for k, v in cfg.items()})
        for v in self._v.values():
            v[:] = 0.0
        self._t = 0.0

    def update(self):
        p, v = self.p, self._v
        self._t += self._dt
        asked = float(v["power_plant__electric_power_demand"][0])
        pump = float(v["fire_pump__shaft_power_demand"][0])
        made = min(asked, p["units"] * p["unit_mw"])
        shaft = min(pump, p["fire_pump_mw"])
        brake = made / p["alternator"]
        fuel = (brake + shaft) / p["efficiency"]
        v["power_plant__electric_power_output"][0] = made
        v["power_plant__unserved_electric_power"][0] = asked - made
        v["fire_pump__shaft_power_output"][0] = shaft
        v["fire_pump__unserved_shaft_power"][0] = pump - shaft
        v["water_user__fuel_power"][0] = fuel
        v["water_user__rejected_heat_power"][0] = fuel - made - shaft
        pump_fuel = shaft / p["efficiency"]
        v["fire_pump_nitrogen~oxides__emission_rate"][0] = shaft * p["nox_pump"] / 3600.0
        v["fire_pump_carbon~dioxide__emission_rate"][0] = pump_fuel * p["co2_per_mwh_fuel"] / 3600.0
        v["water_user_nitrogen~oxides__emission_rate"][0] = (brake * p["nox_gen"] + shaft * p["nox_pump"]) / 3600.0
        v["water_user_carbon~dioxide__emission_rate"][0] = fuel * p["co2_per_mwh_fuel"] / 3600.0


class StubLagoon(SyntheticUser):
    """A stand-in for a wastewater stabilization lagoon (waterledger-models' WastewaterLagoonBmi, until it lands, with
    its variable names): it takes in all a town's plant sends (``water_user_inflow_water__volume_flux``, set by Basin
    Ledger; reported as ``water_user_water__inflow_volume_flux``, its withdrawal 0), holds it, loses evaporation
    and seepage over a fixed area, and discharges only in its permit's months, down to a floor. Well mixed: what
    leaves in the discharge and the seepage leaves at the pond's concentration, and evaporation carries none. Its
    numbers mean nothing physically; they only exercise the coupling.

    Config (TOML, all optional):
        area_m2 = 20000.0
        initial_volume_m3 = 20000.0
        min_volume_m3 = 5000.0          # the discharge draws it no lower
        max_volume_m3 = 60000.0         # above it, the excess spills with the discharge
        evaporation_mm_day = 3.0        # or 12 monthly values
        seepage_mm_day = 1.0
        discharge_months = [4, 5, 10, 11]
        discharge_rate = 0.004          # m3 s-1 in the permit's months
        species = []                    # e.g. ["nitrate"]: an inflow concentration input and the return's mass,
                                        #   with the part of it in the seepage
        start = "2010-01-01"            # the date at its time 0, for the months
        time_step = 3600
    """
    _name = "Basin Ledger stub lagoon"

    def __init__(self):
        super().__init__()
        self._outputs = {k: OUTPUTS[k] for k in ("water_user_water__withdrawal_volume_flux",
                                                  "water_user_water__gain_volume_flux",
                                                  "water_user_water__consumption_volume_flux",
                                                  "water_user_water__return_volume_flux")}
        self._outputs.update({"water_user_water__inflow_volume_flux": "m3 s-1",
                              "water_user_water__stream_return_volume_flux": "m3 s-1",
                              "water_user_water__ground_return_volume_flux": "m3 s-1",
                              "water_user_water__volume": "m3"})
        self._inputs = {"water_user_inflow_water__volume_flux": "m3 s-1"}
        self.p = dict(area_m2=20000.0, initial_volume_m3=20000.0, min_volume_m3=5000.0, max_volume_m3=60000.0,
                      evaporation_mm_day=3.0, seepage_mm_day=1.0, discharge_months=[4, 5, 10, 11],
                      discharge_rate=0.004)
        self._species: list[str] = []

    def initialize(self, config_file=None):
        cfg = {}
        if config_file:
            with open(config_file, "rb") as f:
                cfg = tomllib.load(f)
        self._dt = float(cfg.pop("time_step", 3600.0))
        self._species = list(cfg.pop("species", []))
        self._start = _dt.date.fromisoformat(str(cfg.pop("start", "2010-01-01")))
        unknown = set(cfg) - set(self.p)
        if unknown:
            raise ValueError(f"unknown parameters: {sorted(unknown)}")
        self.p.update(cfg)
        for c in self._species:
            self._inputs[f"water_user_inflow_water_{c}__mass_concentration"] = "kg m-3"
            self._outputs[f"water_user_return_water_{c}__mass_flux"] = "kg s-1"
            self._outputs[f"water_user_ground_return_water_{c}__mass_flux"] = "kg s-1"
        self._v = {k: np.zeros(1) for k in [*self._outputs, *self._inputs]}
        self._v["water_user_water__volume"][0] = float(self.p["initial_volume_m3"])
        self._mass = {c: 0.0 for c in self._species}
        self._t = 0.0

    def update(self):
        p, v, dt = self.p, self._v, self._dt
        month = (self._start + _dt.timedelta(seconds=self._t + dt / 2)).month
        evap_mm = p["evaporation_mm_day"]
        evap_mm = evap_mm[month - 1] if isinstance(evap_mm, list) else evap_mm
        q_in = float(v["water_user_inflow_water__volume_flux"][0])
        v0 = float(v["water_user_water__volume"][0])
        have = v0 + q_in * dt  # what can leave this step
        evap = min(p["area_m2"] * evap_mm / 1000.0 / 86400.0, have / dt)
        seep = min(p["area_m2"] * p["seepage_mm_day"] / 1000.0 / 86400.0, have / dt - evap)
        rest = have - (evap + seep) * dt
        out = min(p["discharge_rate"], max(rest - p["min_volume_m3"], 0.0) / dt) \
            if month in p["discharge_months"] else 0.0
        out += max(rest - out * dt - p["max_volume_m3"], 0.0) / dt  # a spill over the top
        v1 = rest - out * dt
        for c in self._species:  # well mixed, implicit: what leaves at the step's end concentration
            m1 = (self._mass[c] + dt * q_in * float(v[f"water_user_inflow_water_{c}__mass_concentration"][0])) \
                / (1.0 + dt * (out + seep) / max(v1, 1e-12))
            c1 = m1 / max(v1, 1e-12)
            v[f"water_user_return_water_{c}__mass_flux"][0] = (out + seep) * c1
            v[f"water_user_ground_return_water_{c}__mass_flux"][0] = seep * c1
            self._mass[c] = m1
        v["water_user_water__inflow_volume_flux"][0] = q_in  # received, not withdrawn
        v["water_user_water__consumption_volume_flux"][0] = evap
        v["water_user_water__return_volume_flux"][0] = out + seep
        v["water_user_water__stream_return_volume_flux"][0] = out
        v["water_user_water__ground_return_volume_flux"][0] = seep
        v["water_user_water__volume"][0] = v1
        self._t += dt


class SyntheticTown(SyntheticUser):
    """A stand-in for a town's supply system (design 0028's SupplySystemBmi, until it lands, with its variable names;
    B3): it steps a day; indoor use is flat, outdoor use rises with the day's air temperature above a base and is cut
    by a restriction's outdoor share; distribution losses are a share of production. Indoor water goes to the sewer
    and, for the share on septic, to the ground; half the losses leak to the ground and the rest are unaccounted;
    outdoor water goes partly to the land (lawns) and the rest is consumed. With the in-record users' water set
    (``water_user_customer_water__withdrawal_volume_flux``), its production is the record less theirs, its indoor
    class giving up their part (``from_indoor``) as far as it can (the rest ``uncovered``). Its numbers mean nothing
    physically; they only exercise the coupling.

    Config (TOML, all optional):
        indoor = 0.002                  # m3 s-1
        outdoor_per_degree = 0.0001     # m3 s-1 per degC above base_temperature
        base_temperature = 15.0
        loss_share = 0.1                # of production
        septic = 0.0                    # of indoor, to the ground
        leaks = 0.0                     # of the losses, to the ground
        to_land = 0.0                   # of outdoor, to the land
        record = 0.0                    # m3 s-1, the town's record with its in-record customers (0: none)
        short = 0.0                     # of each class's demand unmet: each class's unmet in delivered water, the
                                        # total in production (the class sum / (1 - loss_share)), as SupplySystemBmi
    """
    _name = "Basin Ledger synthetic town"
    CLASSES = ("indoor", "outdoor")

    def __init__(self):
        super().__init__()
        w = "water_user_water__"
        self._outputs = {f"{w}withdrawal_volume_flux": "m3 s-1", f"{w}gain_volume_flux": "m3 s-1",
                         f"{w}consumption_volume_flux": "m3 s-1", f"{w}return_volume_flux": "m3 s-1",
                         f"{w}sewer_return_volume_flux": "m3 s-1", f"{w}ground_return_volume_flux": "m3 s-1",
                         f"{w}land_return_volume_flux": "m3 s-1", f"{w}unmet_demand_volume_flux": "m3 s-1",
                         f"{w}day_over_mean_ratio": "1", "water_user_loss_water__volume_flux": "m3 s-1",
                         "water_user_customer_water__from_indoor_volume_flux": "m3 s-1",
                         "water_user_customer_water__uncovered_volume_flux": "m3 s-1"}
        for c in self.CLASSES:
            self._outputs[f"water_user_{c}_water__volume_flux"] = "m3 s-1"
            self._outputs[f"water_user_{c}_water__unmet_demand_volume_flux"] = "m3 s-1"
        self._inputs = {"atmosphere_bottom_air__temperature": "degC",
                        "water_user_outdoor_water__restriction_fraction": "1",
                        "water_user_customer_water__withdrawal_volume_flux": "m3 s-1",
                        "water_user_customer_water__return_volume_flux": "m3 s-1",
                        "water_user_water__withdrawal_volume_flux_limit": "m3 s-1"}
        self.p = dict(indoor=0.002, outdoor_per_degree=0.0001, base_temperature=15.0, loss_share=0.1, septic=0.0,
                      leaks=0.0, to_land=0.0, record=0.0, short=0.0)

    def initialize(self, config_file=None):
        cfg = {}
        if config_file:
            with open(config_file, "rb") as f:
                cfg = tomllib.load(f)
        self._mode = str(cfg.pop("mode", "free"))  # design 0028's modes and model totals (B11, B20): kept, not used
        self.model_totals = cfg.pop("model_totals", None)
        self.model_outdoor_totals = cfg.pop("model_outdoor_totals", None)
        cfg.pop("record_granularity", None)
        unknown = set(cfg) - set(self.p)
        if unknown:
            raise ValueError(f"unknown parameters: {sorted(unknown)}")
        self.p.update({k: float(v) for k, v in cfg.items()})
        self._dt = 86400.0
        self._v = {k: np.zeros(1) for k in [*self._outputs, *self._inputs]}
        self._v["atmosphere_bottom_air__temperature"][0] = self.p["base_temperature"]
        self._v["water_user_water__withdrawal_volume_flux_limit"][0] = np.inf
        self._t = 0.0

    def update(self):
        p, v = self.p, self._v
        t = float(v["atmosphere_bottom_air__temperature"][0])
        cut = float(v["water_user_outdoor_water__restriction_fraction"][0])
        indoor = p["indoor"]
        outdoor = p["outdoor_per_degree"] * max(t - p["base_temperature"], 0.0) * (1.0 - cut)
        from_indoor = uncovered = 0.0
        if p["record"] > 0:  # the record holds its customers too: the town's own is the rest, taken off indoor
            cw = float(v["water_user_customer_water__withdrawal_volume_flux"][0])
            own = max(p["record"] - cw, 0.0) * (1.0 - p["loss_share"])
            gap = indoor + outdoor - own
            if gap >= 0:  # the customers' water out of indoor use, then what indoor can't cover
                from_indoor = min(gap, indoor)
                uncovered = gap - from_indoor
                indoor -= from_indoor
                outdoor -= uncovered
            else:  # the record holds more than the model's demand: the rest indoor
                indoor -= gap
        unmet = {"indoor": p["short"] * indoor, "outdoor": p["short"] * outdoor}
        indoor -= unmet["indoor"]
        outdoor -= unmet["outdoor"]
        production = (indoor + outdoor) / (1.0 - p["loss_share"])
        loss = production - indoor - outdoor
        sewer = (1.0 - p["septic"]) * indoor
        ground = p["septic"] * indoor + p["leaks"] * loss
        land = p["to_land"] * outdoor
        w = "water_user_water__"
        v[f"{w}withdrawal_volume_flux"][0] = production
        v[f"{w}consumption_volume_flux"][0] = (1.0 - p["to_land"]) * outdoor + (1.0 - p["leaks"]) * loss
        v[f"{w}return_volume_flux"][0] = sewer + ground + land
        v[f"{w}sewer_return_volume_flux"][0] = sewer
        v[f"{w}ground_return_volume_flux"][0] = ground
        v[f"{w}land_return_volume_flux"][0] = land
        v[f"{w}day_over_mean_ratio"][0] = (indoor + outdoor) / p["indoor"]
        v["water_user_loss_water__volume_flux"][0] = loss
        for c, x in unmet.items():
            v[f"water_user_{c}_water__unmet_demand_volume_flux"][0] = x
        v[f"{w}unmet_demand_volume_flux"][0] = sum(unmet.values()) / (1.0 - p["loss_share"])
        v["water_user_indoor_water__volume_flux"][0] = indoor
        v["water_user_outdoor_water__volume_flux"][0] = outdoor
        v["water_user_customer_water__from_indoor_volume_flux"][0] = from_indoor
        v["water_user_customer_water__uncovered_volume_flux"][0] = uncovered
        self._t += self._dt


class SyntheticHomeWells(SyntheticUser):
    """A stand-in for waterledger-models' HomeWellsBmi (design 0028, 4.3, B7): a group of homes, each on its own well,
    the wells an array on grid 1 (one point a well). Each day it takes each well's head
    (``water_user_well_water__head``) and, with species, its water's concentration
    (``water_user_intake_water_<sp>__mass_concentration``), both arrays; a well whose head is below its pump is dry and
    draws nothing, and its home's septic stops with it. Each well's withdrawal and septic return, and its water column
    above the pump, are arrays out; the group's withdrawal, consumption and returns (septic to the ground, lawns to
    the land) are the roles; and the counts of wells short, dry and over a standard. Its numbers mean nothing
    physically; they only exercise the coupling.

    Config (TOML, all optional but pumps):
        pumps = [40.0, 41.0, ...]      # each well's pump elevation, m: the array's length is the number of wells
        per_home = 0.00001             # m3 s-1 a home
        septic = 0.8                   # of each home's water, back to the ground through its septic
        to_land = 0.0                  # of each home's water, onto the land (the rest consumed)
        margin = 1.0                   # m: a well with less water column above its pump is short
        species = []                   # e.g. ["chloride"]: what each well's water carries back in the septic and land
        standard = 0.25                # kg m-3: a well over it counts over the standard
    """
    _name = "Basin Ledger synthetic home wells"
    ARRAYS = ("water_user_well_water__withdrawal_volume_flux", "water_user_well_water__ground_return_volume_flux",
              "water_user_well_water__column_height", "water_user_well_water__head")

    def __init__(self):
        super().__init__()
        w = "water_user_water__"
        self._outputs = {f"{w}withdrawal_volume_flux": "m3 s-1", f"{w}gain_volume_flux": "m3 s-1",
                         f"{w}consumption_volume_flux": "m3 s-1", f"{w}return_volume_flux": "m3 s-1",
                         f"{w}ground_return_volume_flux": "m3 s-1", f"{w}land_return_volume_flux": "m3 s-1",
                         "water_user_well_water__withdrawal_volume_flux": "m3 s-1",
                         "water_user_well_water__ground_return_volume_flux": "m3 s-1",
                         "water_user_well_water__column_height": "m",
                         "water_user_wells__short_count": "1", "water_user_wells__dry_count": "1",
                         "water_user_wells__over_standard_count": "1"}
        self._inputs = {"water_user_well_water__head": "m"}
        self.p = dict(per_home=0.00001, septic=0.8, to_land=0.0, margin=1.0, standard=0.25)
        self._species: list[str] = []
        self._n = 1

    def initialize(self, config_file=None):
        cfg = {}
        if config_file:
            with open(config_file, "rb") as f:
                cfg = tomllib.load(f)
        self._dt = 86400.0
        self._pumps = np.asarray(cfg.pop("pumps"), dtype=np.float64)
        self._n = len(self._pumps)
        self._species = list(cfg.pop("species", []))
        unknown = set(cfg) - set(self.p)
        if unknown:
            raise ValueError(f"unknown parameters: {sorted(unknown)}")
        self.p.update({k: float(v) for k, v in cfg.items()})
        for c in self._species:
            self._inputs[f"water_user_intake_water_{c}__mass_concentration"] = "kg m-3"
            self._outputs[f"water_user_return_water_{c}__mass_flux"] = "kg s-1"
            self._outputs[f"water_user_ground_return_water_{c}__mass_flux"] = "kg s-1"
            self._outputs[f"water_user_land_return_water_{c}__mass_flux"] = "kg s-1"
        self._v = {k: np.zeros(self._n if self._array(k) else 1) for k in [*self._outputs, *self._inputs]}
        self._v["water_user_well_water__head"][:] = np.nan
        self._t = 0.0

    def _array(self, name):
        return name in self.ARRAYS or name.startswith("water_user_intake_water_")

    def update(self):
        p, v = self.p, self._v
        head = v["water_user_well_water__head"]
        column = head - self._pumps
        dry = column <= 0  # (an unknown head, NaN, draws)
        q = np.where(dry, 0.0, p["per_home"])
        septic, land = p["septic"] * q, p["to_land"] * q
        w = "water_user_water__"
        v["water_user_well_water__withdrawal_volume_flux"][:] = q
        v["water_user_well_water__ground_return_volume_flux"][:] = septic
        v["water_user_well_water__column_height"][:] = column
        v[f"{w}withdrawal_volume_flux"][0] = q.sum()
        v[f"{w}consumption_volume_flux"][0] = (q - septic - land).sum()
        v[f"{w}return_volume_flux"][0] = (septic + land).sum()
        v[f"{w}ground_return_volume_flux"][0] = septic.sum()
        v[f"{w}land_return_volume_flux"][0] = land.sum()
        v["water_user_wells__short_count"][0] = float(((column < p["margin"]) & ~dry).sum())
        v["water_user_wells__dry_count"][0] = float(dry.sum())
        over = np.zeros(self._n, bool)
        for c in self._species:  # what each home's water carries goes back with its septic and its lawn
            x = v[f"water_user_intake_water_{c}__mass_concentration"]
            v[f"water_user_ground_return_water_{c}__mass_flux"][0] = (septic * x).sum()
            v[f"water_user_land_return_water_{c}__mass_flux"][0] = (land * x).sum()
            v[f"water_user_return_water_{c}__mass_flux"][0] = ((septic + land) * x).sum()
            over |= x > p["standard"]
        v["water_user_wells__over_standard_count"][0] = float(over.sum())
        self._t += self._dt

    def get_var_grid(self, name):
        self._units(name)
        return 1 if self._array(name) else 0

    def get_var_nbytes(self, name):
        return 8 * self._v[name].size

    def get_grid_size(self, grid):
        return self._n if grid == 1 else 1

    def get_grid_type(self, grid):
        return "points" if grid == 1 else "scalar"

    def get_grid_rank(self, grid):
        return 1 if grid == 1 else 0

    def well_ids(self) -> list[str]:
        """Its wells' ids, in its arrays' order."""
        return [f"w{i + 1}" for i in range(self._n)]

    def get_state(self) -> str:
        """Its whole state (the clock and every value, which set the next step), for a restart."""
        import json
        return json.dumps({"t": float(self._t).hex(),
                           "v": {k: [float(x).hex() for x in a] for k, a in self._v.items()}})

    def set_state(self, text: str):
        import json
        s = json.loads(text)
        self._t = float.fromhex(s["t"])
        for k, a in s["v"].items():
            self._v[k][:] = [float.fromhex(x) for x in a]

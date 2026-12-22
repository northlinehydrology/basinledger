"""The water-user interface: any BMI component that withdraws, consumes and returns water.

A water user (a data center's cooling, a mine, a battery plant, a fab) is a BMI component stepped at its own time step,
usually hourly. Basin Ledger reads it through roles, not through model-specific names:

    role          common variable name                                       units
    withdrawal    water_user_water__withdrawal_volume_flux                   m3 s-1   taken from a source
    gain          water_user_water__gain_volume_flux                         m3 s-1   water entering by other ways (condensate from air, ore moisture)
    consumption   water_user_water__consumption_volume_flux                  m3 s-1   evaporated, or leaving in product or waste
    return        water_user_water__return_volume_flux                       m3 s-1   discharged (to a sewer or an outfall)
    storage       water_user_water__volume                                   m3       water held on site (ponds, tailings), optional
    temperature   water_user_return_water__temperature                       degC     of the return, optional
    power         water_user__electric_power                                 MW       optional
    constituents  water_user_return_water_<name>__mass_flux                  kg s-1   in the return, one per constituent, optional

A user whose water leaves by more than one way (a pond or lagoon that discharges and also seeps through its bed; a
food plant's sewer, spray field and stream) reports the parts of its return by destination, ``sewer``, ``stream``,
``ground`` or ``land`` (design 0028, B1). Basin Ledger sends each part it has a route for (``sewer_return``,
``stream_return``, ``ground_return``, ``land_return``) there, and the rest of the return to ``return``:

    <dest>_return water_user_water__<dest>_return_volume_flux                m3 s-1   the part of return to <dest>
    <dest> constituents water_user_<dest>_return_water_<name>__mass_flux     kg s-1   the part of each in it
    <dest>_temperature water_user_<dest>_return_water__temperature          degC     optional: the part's own; else it
                                                                                      is at the return's mean

A user a water system's plant feeds (``outfall = "user:<name>"``, chain.py: a lagoon) reports what it received apart
from what it withdrew, and Basin Ledger sets what the plant sends:

    inflow        water_user_water__inflow_volume_flux                       m3 s-1   received from the plant, not
                                                                                      withdrawn (0 for other users)
    inflow_input  water_user_inflow_water__volume_flux                       m3 s-1   input: the plant's outflow, the
                                                                                      day's mean, all of it taken in
    (input)       water_user_inflow_water_<name>__mass_concentration         kg m-3   the plant's effluent's, by species

What its source delivered, given back (design 0028, B4; optional, for a user that keeps state, a tank or a
deficit, by what it got):

    delivered_input water_user_water__delivered_volume_flux                m3 s-1   input: yesterday's water delivered
                                                                                      to it, the day's mean; NaN on
                                                                                      the run's first day (all of it)

Inputs a feedback rule sets (optional; a rule asking for one the component lacks is refused):

    limit         water_user_water__withdrawal_volume_flux_limit             m3 s-1   a cap on withdrawal; inf = none
    dry_mode      water_user__dry_mode_flag                                  1        1 = run without evaporative cooling

The balance every user must close, every step:  withdrawal + inflow + gain = consumption + return + d(storage)/dt,
and each part, and their sum, between 0 and the return.

A component using other names is mapped role by role in the example's config (CoolingWaterBmi reports
``data_center_cooling_water__withdrawal_volume_flux`` and so on, and its condensate is a gain). Nothing here knows what
kind of user it is.

Values read after ``update()`` describe the step just ended. The daily hydrologic models get the day's total volumes:
``WaterUser.advance_day`` steps the component to the end of the day and integrates each rate over its steps.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from . import units as U

COMMON = {
    "withdrawal": "water_user_water__withdrawal_volume_flux",
    "gain": "water_user_water__gain_volume_flux",
    "consumption": "water_user_water__consumption_volume_flux",
    "return": "water_user_water__return_volume_flux",
    "storage": "water_user_water__volume",
    "temperature": "water_user_return_water__temperature",
    "power": "water_user__electric_power",
    "sewer_return": "water_user_water__sewer_return_volume_flux",
    "stream_return": "water_user_water__stream_return_volume_flux",
    "ground_return": "water_user_water__ground_return_volume_flux",
    "land_return": "water_user_water__land_return_volume_flux",
    "inflow": "water_user_water__inflow_volume_flux",
    "unmet": "water_user_water__unmet_demand_volume_flux",  # demand a limit held back (a flow-by), optional
}
CONTROLS = {
    "limit": "water_user_water__withdrawal_volume_flux_limit",
    "dry_mode": "water_user__dry_mode_flag",
}
INFLOW = "water_user_inflow_water__volume_flux"  # the input a plant's outflow sets (role "inflow_input")
INFLOW_CONCENTRATION = "water_user_inflow_water_{}__mass_concentration"
DELIVERED = "water_user_water__delivered_volume_flux"  # the input yesterday's delivered water sets (B4)
OUTDOOR_WITHDRAWAL = "water_user_outdoor_water__withdrawal_volume_flux"  # out, m3 s-1 in production terms: a
# component's outdoor water, added up in a constrained user's standalone pass (B20, model_outdoor_totals)
VOLUME_ROLES = ("withdrawal", "gain", "consumption", "return")
CONSTITUENT = "water_user_return_water_{}__mass_flux"
# a user that holds its wells as arrays (design 0028, B7; waterledger-models' HomeWellsBmi): one value a well, on a grid
# of points, in its ``points`` order
WELL_Q = "water_user_well_water__withdrawal_volume_flux"          # m3 s-1, out: each well's pumping
WELL_GROUND = "water_user_well_water__ground_return_volume_flux"   # m3 s-1, out: each home's septic return
WELL_HEAD = "water_user_well_water__head"                         # m, in: each well's cell's head, yesterday's
WELL_COUNTS = {c: f"water_user_wells__{c}" for c in ("short_count", "dry_count", "over_standard_count")}
# an HRU's soil from SWAT+ (B6): the profile's water above the wilting point, each layer's field capacity (above the
# wilting point) and temperature; and the inputs a user's component takes of its fields' soil [A: names], each the
# day's value at the end of yesterday, weighted over its HRUs
SOIL_WATER = "soil_water__depth"                          # m, per HRU
SOIL_FC = "soil_layer_water__field-capacity_depth"        # m, per HRU layer (hru:layer)
SOIL_TEMPERATURE = "soil_layer__temperature"              # C, per HRU layer (hru:layer)
SOIL_INPUTS = {"soil_water__depth": "water",                      # m above the wilting point
               "soil_water__field_capacity_depth": "field_capacity",  # m above the wilting point
               "soil_top_layer__temperature": "temperature"}       # C, the top layer's
DESTINATIONS = ("sewer", "stream", "ground", "land")  # a return's parts by where they go (design 0028, B1)
PART_CONSTITUENT = "water_user_{}_return_water_{}__mass_flux"
PART_TEMPERATURE = "water_user_{}_return_water__temperature"  # degC, a part's own, optional (else the return's mean)
GROUND_CONSTITUENT = "water_user_ground_return_water_{}__mass_flux"


class BalanceError(RuntimeError):
    pass


def _value(x) -> np.ndarray:
    """An input's value as the BMI takes it: a scalar as one value, an array (one value a point) as it is."""
    return np.asarray(x, dtype=np.float64).reshape(-1)


@dataclass
class DailyUse:
    """One day of a water user, as the daily models see it. Volumes in m3, masses in kg, energy in MWh."""

    day: int
    withdrawal: float = 0.0
    inflow: float = 0.0  # received from a water system's plant, not withdrawn
    gain: float = 0.0
    consumption: float = 0.0
    returned: float = 0.0
    storage_change: float = 0.0
    constituents: dict[str, float] = field(default_factory=dict)  # kg returned
    parts: dict[str, float] = field(default_factory=dict)  # the parts of returned by destination (DESTINATIONS)
    part_constituents: dict[str, dict[str, float]] = field(default_factory=dict)  # kg of constituents in each
    part_heat: dict[str, float] = field(default_factory=dict)  # m3 C of each part at its own temperature, where its
    #                                                            component reports one (else it is at the return's mean)
    return_temperature: float | None = None  # flow-weighted mean, degC
    energy: float | None = None  # MWh
    reported: dict[str, float] = field(default_factory=dict)  # other outputs the example asked for (``report``)
    # what the grid slot reads (grid.py), filled only for the variables ``WaterUser.track`` names:
    hourly: dict[str, np.ndarray] = field(default_factory=dict)  # each hour of the day's time-weighted mean
    integrals: dict[str, float] = field(default_factory=dict)  # each variable x its factor, integrated over the day
    unmet: float | None = None  # demand a limit held back, m3, where the component reports it (a flow-by)
    heat_above_intake: float | None = None  # sum of return x (return temperature - intake temperature) x dt, m3 C
    arrays: dict[str, np.ndarray] = field(default_factory=dict)  # an array variable x its factor, per point, integrated

    @property
    def ground_returned(self) -> float:
        """The part of returned to the ground."""
        return self.parts.get("ground", 0.0)

    @property
    def ground_constituents(self) -> dict[str, float]:
        """The kg of constituents in the part returned to the ground."""
        return self.part_constituents.get("ground", {})

    def rate(self, volume: float) -> float:
        """A day's volume as the day's mean rate, m3 s-1."""
        return volume / U.DAY

    @property
    def imbalance(self) -> float:
        return self.withdrawal + self.inflow + self.gain - self.consumption - self.returned - self.storage_change


def load_component(spec: str):
    """'package.module:Class' -> a new instance."""
    mod, _, name = spec.partition(":")
    return getattr(importlib.import_module(mod), name)()


class WaterUser:
    """A BMI water-user component behind the common roles.

    variables: role -> the component's variable name, for components that don't use the common names.
    constituents: constituent name -> the component's variable (default: the common pattern, if the component has it).
    inputs: component input variable -> function of seconds since the run start, set before each step (forcing).
    report: name -> any other output to book each day, a variable name or {variable, how}: a power (MW or W) is
    integrated to MWh (``MW``); an amount of time (h or s) is taken as a running total, and the day's increase is
    booked (``change``: CoolingWaterBmi's ``data_center__setpoint_lost_time`` is summed since initialize); anything
    else is the day's time-weighted mean (``mean``). The campus's heat it couldn't reject under a limit
    (``data_center__unremoved_heat_power``) is the first use.
    """

    def __init__(self, name: str, component, config: str | None = None, *, variables: dict | None = None,
                 constituents: dict | None = None, inputs: dict[str, Callable[[float], float]] | None = None,
                 report: dict[str, str] | None = None, rtol: float = 1e-9):
        self.name = name
        self.bmi = component
        self.bmi.initialize(config)
        outs = set(self.bmi.get_output_var_names())
        ins = set(self.bmi.get_input_var_names())
        self.inputs = inputs or {}
        self.control_vars = {k: (variables or {}).get(k, v) for k, v in CONTROLS.items()
                             if (variables or {}).get(k, v) in ins}
        self.controls: dict[str, float] = {}
        self.rtol = rtol
        self.var: dict[str, str] = {}
        for role, common in COMMON.items():
            v = (variables or {}).get(role, common)
            if v in outs:
                self.var[role] = v
            elif variables and role in variables:
                raise KeyError(f"{name}: {v!r} (role {role}) is not an output of {self.bmi.get_component_name()}")
        if "withdrawal" not in self.var:
            raise KeyError(f"{name}: no withdrawal variable; map one under variables.withdrawal")
        self.constituents: dict[str, str] = {}
        for c, v in (constituents or {}).items():
            if v not in outs:
                raise KeyError(f"{name}: constituent variable {v!r} is not an output")
            self.constituents[c] = v
        if constituents is None:
            for v in outs:
                if v.startswith("water_user_return_water_") and v.endswith("__mass_flux"):
                    self.constituents[v[len("water_user_return_water_"):-len("__mass_flux")]] = v
        # the part of each constituent in each part of the return, where the component reports one
        self.parts = [d for d in DESTINATIONS if f"{d}_return" in self.var]
        self.part_constituents: dict[str, dict[str, str]] = {
            d: {c: PART_CONSTITUENT.format(d, c) for c in self.constituents if PART_CONSTITUENT.format(d, c) in outs}
            for d in self.parts}
        self.ground_constituents = self.part_constituents.get("ground", {})
        # each part's own temperature, where the component reports one (or the example maps one,
        # variables.<dest>_temperature); a part without one is at the return's mean
        self.part_temperature: dict[str, str] = {}
        for d in self.parts:
            v = (variables or {}).get(f"{d}_temperature", PART_TEMPERATURE.format(d))
            if v in outs:
                self.part_temperature[d] = v
            elif variables and f"{d}_temperature" in variables:
                raise KeyError(f"{name}: {v!r} (role {d}_temperature) is not an output of "
                               f"{self.bmi.get_component_name()}")
        # the plant's outflow into it, for a user a water system's outfall feeds (None: the component takes none)
        v = (variables or {}).get("inflow_input", INFLOW)
        self.inflow_var = v if v in ins else None
        if variables and "inflow_input" in variables and self.inflow_var is None:
            raise KeyError(f"{name}: {v!r} (role inflow_input) is not an input of {self.bmi.get_component_name()}")
        # what its source delivered yesterday, given back (B4; None: the component takes none), and its units' m3 s-1
        v = (variables or {}).get("delivered_input", DELIVERED)
        self.delivered_var = v if v in ins else None
        if variables and "delivered_input" in variables and self.delivered_var is None:
            raise KeyError(f"{name}: {v!r} (role delivered_input) is not an input of {self.bmi.get_component_name()}")
        self.delivered_factor = (U.factor(U.VOLUME_FLUX, self.bmi.get_var_units(v), v)
                                 if self.delivered_var is not None else 1.0)
        self.report: dict[str, tuple[str, str]] = {}
        for name, spec in (report or {}).items():
            v, how = (spec, None) if isinstance(spec, str) else (spec["variable"], spec.get("how"))
            if v not in outs:
                raise KeyError(f"{name}: reported variable {v!r} is not an output of {self.bmi.get_component_name()}")
            u = self.bmi.get_var_units(v)
            how = how or ("MW" if u in ("MW", "W") else "change" if u in ("h", "s") else "mean")
            if how not in ("MW", "change", "mean"):
                raise ValueError(f"{name}: how = {how!r} (MW, change or mean)")
            self.report[name] = (v, how)
        self.seconds = U.time_factor(self.bmi.get_time_units())
        self._factor = {}
        for role, v in self.var.items():
            u = self.bmi.get_var_units(v)
            if role in VOLUME_ROLES or role in ("inflow", "unmet") or role.endswith("_return"):
                self._factor[role] = U.factor(U.VOLUME_FLUX, u, v)
            elif role == "storage":
                self._factor[role] = U.factor(U.VOLUME, u, v)
            elif role == "power":
                self._factor[role] = U.factor(U.POWER, u, v)
            elif role == "temperature":
                self._factor[role] = U.factor(U.TEMPERATURE, u, v)
        for c, v in self.constituents.items():
            self._factor["c:" + c] = U.factor(U.MASS_FLUX, self.bmi.get_var_units(v), v)
        for d, cs in self.part_constituents.items():
            for c, v in cs.items():
                self._factor[f"p:{d}:{c}"] = U.factor(U.MASS_FLUX, self.bmi.get_var_units(v), v)
        for d, v in self.part_temperature.items():
            self._factor[f"t:{d}"] = U.factor(U.TEMPERATURE, self.bmi.get_var_units(v), v)
        self._buf = np.zeros(1, dtype=np.float64)
        self._hourly: dict[str, tuple[str, float]] = {}
        self._integrals: dict[str, tuple[str, float]] = {}
        self._intake_temperature: str | None = None
        self._arrays: dict[str, tuple[str, float]] = {}

    def track(self, hourly: dict[str, tuple[str, float]] | None = None,
              integrals: dict[str, tuple[str, float]] | None = None, intake_temperature: str | None = None,
              arrays: dict[str, tuple[str, float]] | None = None):
        """What the grid slot needs from the day (grid.py), beside the roles: ``hourly`` name -> (variable, factor),
        each hour of the day's time-weighted mean of the variable x factor (a power in MW: the hour's MWh);
        ``integrals`` name -> (variable, factor per second), the day's integral (a power in MW with 1/3600: MWh; a
        volume flux with 1: m3); ``intake_temperature``, a variable (input or output, degC) the return's heat above
        the intake is taken against. Nothing is tracked unless asked, so a run without a grid steps as before."""
        for v, _ in [*(hourly or {}).values(), *(integrals or {}).values()]:
            if v not in self.bmi.get_output_var_names() and v not in self.bmi.get_input_var_names():
                raise KeyError(f"{self.name}: {v!r} is not a variable of {self.bmi.get_component_name()}")
        for v, _ in (arrays or {}).values():
            if v not in self.bmi.get_output_var_names():
                raise KeyError(f"{self.name}: {v!r} is not an output of {self.bmi.get_component_name()}")
        self._hourly.update(hourly or {})
        self._integrals.update(integrals or {})
        self._arrays.update(arrays or {})  # (B7: each well's withdrawal and septic, one value a point)
        if intake_temperature is not None:
            if "temperature" not in self.var:
                raise KeyError(f"{self.name}: the return's heat above the intake needs its return temperature")
            self._intake_temperature = intake_temperature

    def _get(self, var: str) -> float:
        buf = np.zeros(self.bmi.get_grid_size(self.bmi.get_var_grid(var)),
                       dtype=self.bmi.get_var_type(var) or "float64")
        self.bmi.get_value(var, buf)
        return float(buf.sum())  # one user per component; a multi-point component is summed

    def _get_array(self, var: str) -> np.ndarray:
        """An array variable's values, one a point of its grid."""
        buf = np.zeros(self.bmi.get_grid_size(self.bmi.get_var_grid(var)),
                       dtype=self.bmi.get_var_type(var) or "float64")
        self.bmi.get_value(var, buf)
        return buf.astype(np.float64)

    def _role(self, role: str) -> float:
        v = self.var.get(role)
        if v is None:
            return 0.0
        if role == "temperature":
            return self._get(v) + self._factor[role]
        return self._get(v) * self._factor[role]

    def set_controls(self, **controls: float):
        """Limits for the coming day (limit in m3 s-1, dry_mode 0 or 1). Controls not given go back to none."""
        for k in controls:
            if k not in self.control_vars:
                raise KeyError(f"{self.name}: the component has no {k!r} input ({CONTROLS.get(k, k)})")
        self.controls = dict(controls)

    def _apply_controls(self):
        for k, v in self.control_vars.items():
            default = np.inf if k == "limit" else 0.0
            self.bmi.set_value(v, np.array([self.controls.get(k, default)], dtype=np.float64))

    def fast_forward(self, day: int):
        """Step the component to the start of day ``day`` without recording, for a restart. Inputs are set as in a
        run, so a deterministic component reaches the same state."""
        t_end = day * U.DAY / self.seconds
        while self.bmi.get_current_time() < t_end - 1e-9 * max(1.0, abs(t_end)):
            t0 = self.bmi.get_current_time()
            for v, f in self.inputs.items():
                self.bmi.set_value(v, _value(f(t0 * self.seconds)))
            self.bmi.update()

    def advance_day(self, day: int) -> DailyUse:
        """Step the component to the end of day ``day`` (0-based, from the run start) and integrate the day."""
        t_end = (day + 1) * U.DAY / self.seconds
        out = DailyUse(day=day)
        energy = 0.0
        heat = 0.0
        rep = dict.fromkeys(self.report, 0.0)
        start = {n: float(self._get(v)) for n, (v, how) in self.report.items() if how == "change"}
        s0 = self._role("storage") if "storage" in self.var else 0.0
        eps = 1e-9 * max(1.0, abs(t_end))
        self._apply_controls()
        while self.bmi.get_current_time() < t_end - eps:
            t0 = self.bmi.get_current_time()
            for v, f in self.inputs.items():
                self.bmi.set_value(v, _value(f(t0 * self.seconds)))
            self.bmi.update()
            dt = (self.bmi.get_current_time() - t0) * self.seconds
            if dt <= 0:
                raise RuntimeError(f"{self.name}: update() did not advance time")
            w, g, c, r = (self._role(k) for k in VOLUME_ROLES)
            ds = 0.0
            if "storage" in self.var:
                s1 = self._role("storage")
                ds, s0 = s1 - s0, s1
            q = self._role("inflow")
            scale = max(w + q + g, c + r, 1e-12)
            if abs((w + q + g) * dt - (c + r) * dt - ds) > self.rtol * scale * dt:
                raise BalanceError(f"{self.name}: withdrawal + inflow + gain != consumption + return + storage change "
                                   f"at t={t0} ({w}+{q}+{g} vs {c}+{r}, ds={ds})")
            out.withdrawal += w * dt
            out.inflow += q * dt
            out.gain += g * dt
            out.consumption += c * dt
            out.returned += r * dt
            out.storage_change += ds
            if "unmet" in self.var:
                out.unmet = (out.unmet or 0.0) + self._role("unmet") * dt
            if self.parts:
                total = 0.0
                for d in self.parts:
                    x = self._role(f"{d}_return")
                    if x < -self.rtol * scale or x > r + self.rtol * scale:
                        raise BalanceError(f"{self.name}: {d} return {x} outside 0 to the return {r} at t={t0}")
                    out.parts[d] = out.parts.get(d, 0.0) + x * dt
                    if d in self.part_temperature:
                        t_d = self._get(self.part_temperature[d]) + self._factor[f"t:{d}"]
                        out.part_heat[d] = out.part_heat.get(d, 0.0) + x * dt * t_d
                    total += x
                if total > r + self.rtol * scale:
                    raise BalanceError(f"{self.name}: its returns by destination ({total}) above the return {r} at "
                                       f"t={t0}")
            for name, v in self.constituents.items():
                out.constituents[name] = out.constituents.get(name, 0.0) + self._get(v) * self._factor["c:" + name] * dt
            for d, cs in self.part_constituents.items():
                got = out.part_constituents.setdefault(d, {})
                for name, v in cs.items():
                    got[name] = got.get(name, 0.0) + self._get(v) * self._factor[f"p:{d}:{name}"] * dt
            if "temperature" in self.var:
                heat += r * dt * self._role("temperature")
            if "power" in self.var:
                energy += self._role("power") * dt / 3600.0
            for name, (v, f) in self._arrays.items():
                a = self._get_array(v) * (f * dt)
                out.arrays[name] = out.arrays[name] + a if name in out.arrays else a
            if self._hourly or self._integrals or self._intake_temperature:
                self._track_step(out, day, t0 * self.seconds, dt, r)
            for name, (v, how) in self.report.items():
                x = float(self._get(v))
                if how == "MW":
                    rep[name] += x * (1e-6 if self.bmi.get_var_units(v) == "W" else 1.0) * dt / 3600.0
                elif how == "change":
                    rep[name] = x - start[name]
                else:
                    rep[name] += x * dt / U.DAY
        out.reported = rep
        if "temperature" in self.var and out.returned > 0:
            out.return_temperature = heat / out.returned
        if "power" in self.var:
            out.energy = energy
        return out

    def _track_step(self, out: DailyUse, day: int, t0: float, dt: float, r: float):
        """One step's share of what ``track`` asked for. ``t0`` in seconds since the run's start."""
        for name, (v, f) in self._integrals.items():
            out.integrals[name] = out.integrals.get(name, 0.0) + self._get(v) * f * dt
        if self._hourly:
            a = t0 - day * U.DAY
            b = a + dt
            for name, (v, f) in self._hourly.items():
                x = self._get(v) * f
                arr = out.hourly.setdefault(name, np.zeros(24))
                lo, h = a, int(a // 3600.0)
                while lo < b and h < 24:
                    hi = min(b, (h + 1) * 3600.0)
                    arr[h] += x * (hi - lo) / 3600.0
                    lo, h = hi, h + 1
        if self._intake_temperature is not None:
            t_in = self._get(self._intake_temperature)
            out.heat_above_intake = (out.heat_above_intake or 0.0) + r * dt * (self._role("temperature") - t_in)

    def finalize(self):
        self.bmi.finalize()

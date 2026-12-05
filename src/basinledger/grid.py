"""The grid slot (``[grid]``; docs/power-and-grid.md, round P3): a PyPSA network dispatched a day at a time through
pypsa-bmi, between the water users who use its electricity and the plants that make it.

The day with a grid (the driver's ``_day_users``):

1. **demand users** (a campus's cooling and any user mapped to a bus, ``bus = "..."``) step their day; their hourly
   electricity is kept, hour by hour;
2. **the grid's window** (``GridSlot.window``): the demand users' hourly MW at their buses, each plant's availability
   from yesterday's hours (``availability``: the plant's own ``available`` output, hour by hour, a day late; P4 derates
   it from the reach), one ``update()`` of pypsa-bmi (24 hours kept), its energy balance booked;
3. **dispatched users** (plants, ``generator = "..."``) step their day with their generation set hour by hour from the
   grid's dispatch (``dispatch_at``);
4. the rest of the day as before; at its end (``close_day``), once each intake's share of water is known, the
   plants' electricity, fuel and heat are booked, scaled with their water by that share, and the rest of the
   dispatch they didn't make for want of water is ``grid:plant:<p>:water_short``.

The ledger's families (MWh each day; thermal MWh for heat and fuel):

- ``grid:``, the network's energy balance: ``grid:supply`` = generation + unserved + storage discharging = network
  load + users' load + losses + storage charging; generation in the basin (generators at ``basin_buses``) and
  outside; each plant's dispatch (``grid:plant:<p>:generation``) = its electricity made + what it couldn't make
  (curtailed, derated, unserved); fuel by carrier = electricity + rejected heat, with CO2 where the carrier has an
  emission factor.
- ``heat:``, each user's: a plant's fuel = electricity + sensible and latent heat to water + heat to air + stack, or
  + ``unsplit`` where its component doesn't split its rejected heat (GasPlantBmi); a demand user's electricity =
  sensible + latent + heat to air (all of it leaves as heat [A]), or ``unsplit``. Latent heat ties to the water evaporated (``latent_of_evaporation``, within the
  range of L(T) over 0 to 40 C); sensible heat ties to the return's heat above the intake
  (``sensible_of_return``), the same heat the return route carries to the reach.

Basin Ledger stays the coupler (Andrew, Dec 5, 2026): it maps, orders the steps, routes the water and books and
checks the ledger. The plants' physics (heat rates, rejected heat and its split, derating, NOx water) is the plant
user components', and the grid's is PyPSA's. Fuel is the mapped plant user's own, booked once; a generator with no
plant user burns its dispatch over the network's own efficiency, as plain accounting [A]. The ties use only
conversions (L(T) over a range, water's density and heat capacity) to check what the components report, and change
no number.

The plant's per-day dispatch is kept, so a restart replays a plant to the day it carries on from, and the network's
state at the last hour solved (storage state of charge, unit status and dispatch for minimum up and down times and
ramp limits) is saved and set back (``state``, ``load``).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import units as U

# A plant user's roles: one interface that waterledger-models' plants fit as they are, GasPlantBmi (released; design
# 0014: a new gas plant, on-site or not) and ThermalPlantBmi (design 0026: the grid's existing thermal fleet). A
# [[users]] entry's variables table maps other names, as for the water roles.
DISPATCH = ("power_plant__electric_power",          # ThermalPlantBmi: the dispatch, MW (input)
            "power_plant__electric_power_demand")   # GasPlantBmi: the output asked of it, MW (input)
PLANT = {
    "output": "power_plant__electric_power_output",             # MW made (required)
    "fuel": "water_user__fuel_power",                           # MW of fuel burned, as the plant states it (required)
    # what it couldn't make of the dispatch, each optional; dispatch = output + these, every step
    "curtailed": "power_plant__curtailed_electric_power",       # the water couldn't carry it (ThermalPlantBmi)
    "derated": "power_plant__derated_electric_power",           # above what air and water allow (ThermalPlantBmi)
    "unserved": "power_plant__unserved_electric_power",         # beyond the available units (GasPlantBmi)
    "available": "power_plant__available_capacity_fraction",    # 1, for the next window (optional: 1 without it)
}
SHORT = ("curtailed", "derated", "unserved")
# the split of rejected heat, all or none: where a plant gives it, fuel = electricity + these, and latent and sensible
# heat are tied to its water; where it doesn't (GasPlantBmi), its rejected heat is booked unsplit
HEAT = {
    "sensible": "water_user__sensible_heat_to_water_power",
    "latent": "water_user__latent_heat_to_water_power",
    "air": "water_user__heat_to_air_power",
    "stack": "water_user__stack_heat_power",
}
EVAPORATION = "water_user_water__evaporation_volume_flux"
INTAKE_TEMPERATURE = ("power_plant_intake_water__temperature", "water_user_intake_water__temperature")
RHO, CP = 1000.0, 4186.0      # water, kg m-3 and J kg-1 K-1
J_PER_MWH = 3.6e9
MMBTU_PER_MWH = 3.412142      # 1 MWh = 3.412142 MMBtu


def latent_heat(t_c: float) -> float:
    """Latent heat of vaporization of water at ``t_c``, J kg-1 (FAO-56: 2.501 - 0.002361 T MJ kg-1)."""
    return (2.501 - 0.002361 * t_c) * 1e6


# [A] the water's temperature range the latent tie allows: what a cooling model evaporates must match its latent heat
# at some temperature between these, so it can't evaporate more water than its heat drives, or less
LATENT_RANGE_C = (0.0, 40.0)
# the solver's tolerance on the network's energy balance (pypsa-bmi's windows close to about 1e-11 MWh)
GRID_RTOL = 1e-6


@dataclass
class Mapped:
    """A user in the grid slot: a demand user at a bus, or a plant at a generator."""
    name: str
    wu: object
    bus: str | None = None
    generator: str | None = None
    index: int = -1                                   # its bus's or generator's row in the network
    roles: dict[str, str] = field(default_factory=dict)
    heat: dict[str, str] = field(default_factory=dict)
    evaporation: str | None = None
    intake_temperature: str | None = None


def pypsa_bmi():
    try:
        from pypsa_bmi import PypsaBmi
    except ImportError as e:
        raise ImportError("[grid] needs pypsa-bmi: install Basin Ledger with its grid extra "
                          "(pip install 'basinledger[grid]', or uv sync --extra grid)") from e
    return PypsaBmi


class GridSlot:
    """The network and its maps. ``cfg``: the ``[grid]`` section (config.py); ``users``: the run's (UserConfig,
    WaterUser) pairs; ``problem``: the start-up's way of raising or listing a problem (``Basin._problem``)."""

    def __init__(self, cfg: dict, start: dt.date, days: int, day: int, users: list, ledger, problem, saved=None,
                 restart: Path | None = None, awaiting: set | None = None):
        self.cfg = cfg
        self.start, self.days = start, days
        self.awaiting = set(awaiting or ())  # users whose day waits on the share of water delivered (_user_share)
        self._plant_uses, self._share = {}, {}
        self.problem = problem
        PypsaBmi = pypsa_bmi()
        self.bmi = PypsaBmi()
        self.bmi.initialize(str(cfg["network"]))
        b = self.bmi
        if b.get_time_step() != 24:
            raise ValueError(f"[grid] {cfg['network']}: window_hours is {b.get_time_step():g}; the grid steps with "
                             "the run, one day a window (window_hours = 24)")
        first = b.get_time_units().split(" since ")[1]
        if first != f"{start.isoformat()} 00:00:00":
            raise ValueError(f"[grid] the network's first snapshot is {first}; the run starts {start} 00:00:00, and "
                             "the network must too")
        if b.get_end_time() < 24 * days:
            raise ValueError(f"[grid] the network's snapshots cover {b.get_end_time() / 24:g} days; the run needs "
                             f"{days}")
        n = b.network
        self.ids = {k: list(v) for k, v in b.ids.items()}
        buses, gens = self.ids["bus"], self.ids["generator"]
        self.gen_bus = [str(x) for x in n.generators.loc[gens, "bus"]]
        self.carrier = [str(x) for x in n.generators.loc[gens, "carrier"]]
        co2 = n.carriers["co2_emissions"] if "co2_emissions" in n.carriers else None
        self.co2 = [float(co2.get(c, 0.0)) if co2 is not None else 0.0 for c in self.carrier]  # t per MWh of fuel
        self.efficiency = n.get_switchable_as_dense("Generator", "efficiency")[gens].to_numpy(float)
        bad = [g for g, e in zip(gens, self.efficiency.min(axis=0) if len(self.efficiency) else []) if not e > 0]
        if bad:
            raise ValueError(f"[grid] generators with efficiency 0 or less burn no defined fuel: {bad[:5]}")
        self.basin = set(cfg.get("basin_buses", []))
        unknown = sorted(self.basin - set(buses))
        if unknown:
            raise ValueError(f"[grid] basin_buses {unknown} aren't buses of the network (it has {buses[:8]}"
                             f"{', ...' if len(buses) > 8 else ''})")
        self.without_water = set(cfg.get("without_water", []))
        for g in sorted(self.without_water - set(gens)):
            problem(ValueError(f"[grid] without_water {g!r} isn't a generator of the network"))

        # the maps: each demand user to a bus, each plant user to a generator
        self.demand: list[Mapped] = []
        self.plants: list[Mapped] = []
        mapped_gens: dict[str, str] = {}
        for u, wu in users:
            if u.generator is not None:
                self._add_plant(u, wu, gens, mapped_gens)
            elif u.bus is not None:
                self._add_demand(u, wu, buses)
            elif "power" in wu.var:
                problem(ValueError(f"user {u.name}: reports electricity ({wu.var['power']}) and isn't on the grid: "
                                   "map it to a bus (bus = \"...\"), or to a generator if it is a plant"))
        self.basin_generators = [g for g, bus in zip(gens, self.gen_bus) if bus in self.basin]
        for g in self.basin_generators:   # a plant inside the basin can't run without its water
            if g not in mapped_gens and g not in self.without_water:
                i = gens.index(g)
                problem(ValueError(f"[grid] generator {g!r} (carrier {self.carrier[i]}) at basin bus "
                                   f"{self.gen_bus[i]} isn't mapped to a plant user: map one (generator = {g!r}), "
                                   "or list it under [grid] without_water if it uses no water"))
        for g in sorted(self.without_water & set(mapped_gens)):
            problem(ValueError(f"[grid] without_water {g!r} is mapped to plant user {mapped_gens[g]}"))
        self.plant_of = {p.index: p for p in self.plants}

        # the days' records: each plant's dispatch and availability by hour, per generator by day
        self.day = day
        self.dispatch: dict[str, list[np.ndarray]] = {p.name: [] for p in self.plants}
        self.available: dict[str, np.ndarray] = {}
        self.by_generator = {k: [] for k in ("dispatched", "electricity", "fuel")}
        self.unserved_days: list[int] = []
        if saved is not None:
            self.load(saved, restart)
        self._declare(ledger)

    # ---------- start-up ----------
    def _add_demand(self, u, wu, buses):
        if u.bus not in buses:
            raise ValueError(f"user {u.name}: bus {u.bus!r} isn't a bus of the network")
        if "power" not in wu.var:
            raise ValueError(f"user {u.name}: mapped to bus {u.bus} but reports no electricity (map its "
                             "water_user__electric_power under variables.power)")
        m = Mapped(u.name, wu, bus=u.bus, index=buses.index(u.bus))
        m.heat = {k: v for k, v in self._names(u, HEAT).items() if k != "stack" and self._has(wu, v)}
        if m.heat and set(m.heat) != {"sensible", "latent", "air"}:
            self.problem(ValueError(f"user {u.name}: reports {sorted(m.heat)} of its heat, not all of sensible, "
                                    "latent and heat to air; map the rest under variables, or none"))
            m.heat = {}
        self._ties(u, wu, m)
        wu.track(hourly={"power": (wu.var["power"], wu._factor["power"])},
                 integrals={k: (v, self._mw(wu, v) / 3600.0) for k, v in m.heat.items()}
                 | ({"evaporation": (m.evaporation, self._m3(wu, m.evaporation))} if m.evaporation else {}),
                 intake_temperature=m.intake_temperature)
        self.demand.append(m)

    def _add_plant(self, u, wu, gens, mapped):
        if u.generator not in gens:
            raise ValueError(f"user {u.name}: generator {u.generator!r} isn't a generator of the network")
        if u.generator in mapped:
            raise ValueError(f"user {u.name}: generator {u.generator!r} is already mapped to {mapped[u.generator]}")
        if u.bus is not None:
            raise ValueError(f"user {u.name}: a plant maps to a generator, not also a bus (its generator is at "
                             "its bus)")
        i = gens.index(u.generator)
        if self.gen_bus[i] not in self.basin:
            raise ValueError(f"user {u.name}: generator {u.generator!r} is at bus {self.gen_bus[i]}, not one of "
                             f"[grid] basin_buses ({sorted(self.basin)}): a plant user's water is the basin's")
        m = Mapped(u.name, wu, generator=u.generator, index=i)
        m.roles = self._names(u, PLANT)
        ins, outs = set(wu.bmi.get_input_var_names()), set(wu.bmi.get_output_var_names())
        given = (u.variables or {}).get("dispatch")
        dispatch = [v for v in ([given] if given else DISPATCH) if v in ins]
        if not dispatch:
            raise ValueError(f"user {u.name}: a plant takes its generation as an input ({' or '.join(DISPATCH)}); "
                             f"{wu.bmi.get_component_name()} has none (map one under variables.dispatch)")
        m.roles["dispatch"] = dispatch[0]
        if dispatch[0] in (u.inputs or {}):
            raise ValueError(f"user {u.name}: {dispatch[0]} is set from the grid's dispatch; remove its constant input")
        for k, what in (("output", "the electricity it made"), ("fuel", "the fuel it burned")):
            if m.roles[k] not in outs:
                raise ValueError(f"user {u.name}: a plant reports {what} ({m.roles[k]}); "
                                 f"{wu.bmi.get_component_name()} doesn't (map it under variables.{k})")
        for k in (*SHORT, "available"):
            if m.roles[k] not in outs:
                del m.roles[k]
        m.heat = {k: v for k, v in self._names(u, HEAT).items() if v in outs}
        if m.heat and len(m.heat) != len(HEAT):
            raise ValueError(f"user {u.name}: reports {sorted(m.heat)} of its rejected heat, not all of "
                             f"{sorted(HEAT)}; map the rest under variables, or none")
        step = wu.bmi.get_time_step() * wu.seconds
        if not 0 < step <= 3600 or (3600.0 / step) % 1:
            raise ValueError(f"user {u.name}: a plant steps an hour or a whole fraction of one, so its generation "
                             f"follows the grid's hours; its step is {step:g} s")
        self._ties(u, wu, m)
        mw = {k: m.roles[k] for k in ("output", "fuel", *SHORT) if k in m.roles} | m.heat
        wu.track(hourly={"available": (m.roles["available"], 1.0)} if "available" in m.roles else {},
                 integrals={**{k: (v, self._mw(wu, v) / 3600.0) for k, v in mw.items()},
                            **({"evaporation": (m.evaporation, self._m3(wu, m.evaporation))} if m.evaporation
                               else {})},
                 intake_temperature=m.intake_temperature)
        wu.inputs[m.roles["dispatch"]] = lambda t, name=u.name: self.dispatch_at(name, t)
        mapped[u.generator] = u.name
        self.plants.append(m)

    @staticmethod
    def _names(u, roles: dict) -> dict:
        return {k: (u.variables or {}).get(k, v) for k, v in roles.items()}

    @staticmethod
    def _has(wu, v) -> bool:
        return v in wu.bmi.get_output_var_names()

    @staticmethod
    def _mw(wu, v) -> float:
        return U.factor(U.POWER, wu.bmi.get_var_units(v), v)

    @staticmethod
    def _m3(wu, v) -> float:
        return U.factor(U.VOLUME_FLUX, wu.bmi.get_var_units(v), v)

    def _ties(self, u, wu, m: Mapped):
        """The variables the latent and sensible ties read, where the component has them."""
        ev = (u.variables or {}).get("evaporation", EVAPORATION)
        m.evaporation = ev if self._has(wu, ev) and "latent" in m.heat else None
        names = set(wu.bmi.get_input_var_names()) | set(wu.bmi.get_output_var_names())
        given = (u.variables or {}).get("intake_temperature")
        for v in ([given] if given else INTAKE_TEMPERATURE):
            if v in names and "temperature" in wu.var and "sensible" in m.heat:
                if U.factor(U.TEMPERATURE, wu.bmi.get_var_units(v), v) != 0.0:
                    raise ValueError(f"user {u.name}: {v} in {wu.bmi.get_var_units(v)}; the tie reads degC")
                m.intake_temperature = v
                break

    def _declare(self, L):
        """Every pair the grid and heat families close on each day."""
        L.pair("grid:supply", ["grid:generation", "grid:unserved", "grid:storage:discharging"], rtol=GRID_RTOL)
        L.pair("grid:supply", ["grid:load:network", "grid:load:users", "grid:losses", "grid:storage:charging"],
               rtol=GRID_RTOL)
        L.pair("grid:generation", ["grid:generation:basin", "grid:generation:outside"], rtol=GRID_RTOL)
        if self.demand:
            L.pair("grid:load:users", [f"heat:{m.name}:electricity" for m in self.demand])
        L.pair("grid:generation", [f"grid:electricity:{c}" for c in sorted(set(self.carrier))] + ["grid:not_made"],
               rtol=GRID_RTOL)
        for c in sorted(set(self.carrier)):
            L.pair(f"grid:fuel:{c}", [f"grid:electricity:{c}", f"grid:rejected:{c}"], rtol=GRID_RTOL)
        for m in self.demand:
            k = f"heat:{m.name}:"
            L.pair(k + "electricity", [k + "sensible_to_water", k + "latent_to_water", k + "to_air"] if m.heat
                   else [k + "unsplit"])
        for m in self.plants:
            k, g = f"heat:{m.name}:", f"grid:plant:{m.name}:"
            L.pair(g + "generation", [k + "electricity"] + [g + x for x in (*SHORT, "water_short")])
            L.pair(k + "fuel", [k + "electricity", k + "sensible_to_water", k + "latent_to_water", k + "to_air",
                                k + "stack"] if m.heat else [k + "electricity", k + "unsplit"])
        for m in self.demand + self.plants:
            k = f"heat:{m.name}:"
            if m.evaporation:
                L.pair(k + "latent_of_evaporation", k + "latent_to_water", bound=k + "latent_bound")
            if m.intake_temperature:
                L.pair(k + "sensible_to_water", [k + "sensible_of_return", k + "sensible_to_storage"])

    # ---------- the day ----------
    def dispatch_at(self, name: str, t: float) -> float:
        """A plant's generation at ``t`` seconds since the run's start, MW: the grid's dispatch for that hour (a
        restart replays the days kept)."""
        h = int(t // 3600.0)
        return float(self.dispatch[name][h // 24][h % 24])

    def availability(self, m: Mapped) -> np.ndarray:
        """A plant's availability for today's window, by hour: its own ``available`` output, hour by hour yesterday
        (the one-day lag [A]); 1 on the first day and for a plant that reports none. Round P4 derates it from the
        reach's flow and temperature here."""
        return self.available.get(m.name, np.ones(24))

    def window(self, d: int, uses: dict, L):
        """The grid's day: the demand users' hourly MW at their buses, the plants' availability, one window
        dispatched, and its balance booked. ``uses``: the demand users' DailyUse."""
        b = self.bmi
        if b.get_current_time() != 24 * d:
            raise RuntimeError(f"the grid is at hour {b.get_current_time():g}, not day {d}'s start")
        nb, ng = len(self.ids["bus"]), len(self.ids["generator"])
        added = np.zeros((nb, 24))
        for m in self.demand:
            use = uses[m.name]
            added[m.index] += use.hourly["power"]
            k = f"heat:{m.name}:"
            L.enter(k + "electricity", use.energy)
            if m.heat:
                L.enter(k + "sensible_to_water", use.integrals["sensible"])
                L.enter(k + "latent_to_water", use.integrals["latent"])
                L.enter(k + "to_air", use.integrals["air"])
            else:
                L.enter(k + "unsplit", use.energy)
            self._water_ties(m, use, L)
        avail = np.ones((ng, 24))
        for m in self.plants:
            avail[m.index] = self.availability(m)
        if nb:
            b.set_value("bus_electric_load__added_power", added)
        if ng:
            b.set_value("generator__available_capacity_fraction", avail)
        b.update()

        def get(name, rows):
            if name not in b.get_output_var_names():
                return np.zeros((rows, 24))
            return b.get_value_ptr(name).reshape(rows, 24).copy()

        gen = get("generator__electric_power", ng)
        sign = b.network.generators.loc[self.ids["generator"], "sign"].to_numpy(float)
        unserved = get("bus__unserved_power", nb)
        load = get("bus_electric_load__power", nb)
        losses = get("network__transmission_power_loss", 1)
        ns = len(self.ids["storage"])
        sp = get("storage__electric_power", ns)  # positive discharging
        g = gen * sign[:, None]
        basin = np.array([bus in self.basin for bus in self.gen_bus], bool)
        L.enter("grid:generation", float(g.sum()))
        L.enter("grid:generation:basin", float(g[basin].sum()))
        L.enter("grid:generation:outside", float(g[~basin].sum()))
        L.enter("grid:unserved", float(unserved.sum()))
        L.enter("grid:load:users", float(added.sum()))
        L.enter("grid:load:network", float(load.sum() - added.sum()))
        L.enter("grid:losses", float(losses.sum()))
        L.enter("grid:storage:discharging", float(np.clip(sp, 0.0, None).sum()))
        L.enter("grid:storage:charging", float(-np.clip(sp, None, 0.0).sum()))
        L.enter("grid:supply", float(g.sum() + unserved.sum() + np.clip(sp, 0.0, None).sum()))
        if unserved.sum() > 0:
            self.unserved_days.append(d)
        for m in self.plants:
            self.dispatch[m.name].append(g[m.index].copy())
        self._gen = g
        self._eff = self.efficiency[24 * d:24 * (d + 1)].T if len(self.efficiency) else np.ones((ng, 24))

    def after_plants(self, d: int, uses: dict, L):
        """The plants have stepped their day: kept until the day's end (``close_day``), when the share of water their
        intakes delivered is known. ``uses``: the plants' DailyUse."""
        self._plant_uses = {m.name: uses[m.name] for m in self.plants}
        self._share = {}

    def share(self, name: str, share: float):
        """The share of a user's withdrawal its intake delivered today (the driver's ``_user_share``), for a plant
        whose water waits on it."""
        if name in self._plant_uses:
            self._share[name] = share

    def close_day(self, d: int, L):
        """The plants' day booked: their heat, what the grid asked against what they made, and every generator's
        electricity, fuel and CO2 by carrier.

        A plant whose intake delivered only a share of its water is scaled by that share, its electricity, fuel and
        heat with its water, as any user's day is (the driver's ``_user_share``), through its own outputs: Basin
        Ledger computes no plant physics. What it didn't make for want of water is booked as
        ``grid:plant:<p>:water_short`` and is part of ``grid:not_made``, so the energy balance closes."""
        g = self._gen
        dispatched = g.sum(axis=1)
        electricity = dispatched.copy()
        fuel = (g / self._eff).sum(axis=1)       # [A] the network's efficiency, on its own heating-value basis
        not_made = 0.0
        missing = sorted(set(self.awaiting) & set(self._plant_uses) - set(self._share))
        if missing:
            raise RuntimeError(f"day {d}: plant users {missing} got no share of their water before the day's end")
        for m in self.plants:
            use = self._plant_uses[m.name]
            f = self._share.get(m.name, 1.0)
            e = {k: v * f for k, v in use.integrals.items()}
            k, gk = f"heat:{m.name}:", f"grid:plant:{m.name}:"
            L.enter(gk + "generation", float(dispatched[m.index]))
            for x in SHORT:  # what the plant itself couldn't make of the dispatch, whatever water it got
                L.enter(gk + x, use.integrals.get(x, 0.0))
                not_made += use.integrals.get(x, 0.0)
            short = (1.0 - f) * use.integrals["output"]
            L.enter(gk + "water_short", short)
            not_made += short
            L.enter(k + "electricity", e["output"])
            L.enter(k + "fuel", e["fuel"])
            if m.heat:
                L.enter(k + "sensible_to_water", e["sensible"])
                L.enter(k + "latent_to_water", e["latent"])
                L.enter(k + "to_air", e["air"])
                L.enter(k + "stack", e["stack"])
            else:  # the plant's rejected heat, which it doesn't split: its fuel less its electricity
                L.enter(k + "unsplit", e["fuel"] - e["output"])
            self._water_ties(m, use, L, f)
            electricity[m.index] = e["output"]   # a mapped plant's own electricity and fuel, not the network's
            fuel[m.index] = e["fuel"]
            if "available" in use.hourly:
                self.available[m.name] = use.hourly["available"].copy()
        L.enter("grid:not_made", not_made)
        for c in sorted(set(self.carrier)):
            sel = np.array([x == c for x in self.carrier], bool)
            L.enter(f"grid:electricity:{c}", float(electricity[sel].sum()))
            L.enter(f"grid:fuel:{c}", float(fuel[sel].sum()))
            L.enter(f"grid:rejected:{c}", float(fuel[sel].sum() - electricity[sel].sum()))
            co2 = np.array(self.co2)[sel]
            if (co2 > 0).any():
                L.enter(f"grid:co2:{c}", float((fuel[sel] * co2).sum()))
        self.by_generator["dispatched"].append(dispatched)
        self.by_generator["electricity"].append(electricity)
        self.by_generator["fuel"].append(fuel)
        self.day = d + 1

    def _water_ties(self, m: Mapped, use, L, f: float = 1.0):
        """Latent heat against the water evaporated, sensible heat against the return's heat above the intake; a
        plant's day scaled by the share ``f`` of its water its intake delivered."""
        k = f"heat:{m.name}:"
        if m.evaporation:
            ev = use.integrals["evaporation"] * f   # m3
            lo, hi = (latent_heat(t) for t in reversed(LATENT_RANGE_C))
            L.enter(k + "latent_of_evaporation", ev * RHO * (lo + hi) / 2 / J_PER_MWH)
            L.enter(k + "latent_bound", ev * RHO * (hi - lo) / 2 / J_PER_MWH)
        if m.intake_temperature:
            of_return = RHO * CP * (use.heat_above_intake or 0.0) * f / J_PER_MWH
            L.enter(k + "sensible_of_return", of_return)
            # a component holding water (a pond) keeps some of the heat in it: booked as the rest, not checked [A]
            stored = use.integrals["sensible"] * f - of_return if use.storage_change != 0.0 else 0.0
            L.enter(k + "sensible_to_storage", stored)

    # ---------- outputs and restarts ----------
    def summary(self, L) -> dict:
        t = L.totals()
        tab = L.table()
        # a plant whose intake gave less than it asked: its day scaled to the share delivered, its electricity, fuel
        # and heat with its water; the rest of its dispatch booked as grid:plant:<p>:water_short
        short = {m.name: [int(i) for i in np.flatnonzero(np.nan_to_num(tab[f"user:{m.name}:unmet"]) > 0)]
                 for m in self.plants if f"user:{m.name}:unmet" in tab}
        return {"network": str(self.cfg["network"]), "basin_buses": sorted(self.basin),
                "plants": {m.name: m.generator for m in self.plants},
                "demand": {m.name: m.bus for m in self.demand},
                "unserved_MWh": t.get("grid:unserved", 0.0), "unserved_days": list(self.unserved_days),
                "not_made_MWh": t.get("grid:not_made", 0.0),
                "plants_short_of_water_days": {k: v for k, v in short.items() if v},
                "note": "day d's availability is the plants' own from day d - 1 (a one-day lag [A]); what a plant "
                        "couldn't make of its dispatch is booked as grid:not_made, never smoothed"}

    def write_generators(self, path: Path, dates: list[str]):
        """Each generator's day: its dispatch, the electricity made, fuel (thermal MWh and MMBtu) and CO2, for a
        study to route fuel to pipelines and supply basins."""
        gens = self.ids["generator"]
        with open(path, "w") as f:
            f.write("day,date,generator,carrier,bus,basin,plant_user,dispatched_MWh,electricity_MWh,fuel_MWh,"
                    "fuel_mmbtu,co2_t\n")
            for d, (di, el, fu) in enumerate(zip(*(self.by_generator[k] for k in ("dispatched", "electricity",
                                                                                     "fuel")))):
                for i, g in enumerate(gens):
                    plant = self.plant_of[i].name if i in self.plant_of else ""
                    f.write(f"{d},{dates[d]},{_csv(g)},{_csv(self.carrier[i])},{_csv(self.gen_bus[i])},"
                            f"{int(self.gen_bus[i] in self.basin)},{_csv(plant)},{float(di[i])!r},{float(el[i])!r},"
                            f"{float(fu[i])!r},{float(fu[i]) * MMBTU_PER_MWH!r},{float(fu[i]) * self.co2[i]!r}\n")

    def history_rows(self) -> int:
        """How many hours before a window PyPSA reads: unit commitment's minimum up and down times, one for ramp
        limits and the storage's state of charge."""
        n = self.bmi.network
        h = 1
        for c in ("Generator", "Link"):
            df = n.components[c].static
            if "committable" in df and df["committable"].any():
                com = df[df["committable"]]
                h = max(h, int(com[["min_up_time", "min_down_time"]].to_numpy().max()) + 1)
        return h

    RESULTS = (("Generator", "p"), ("Generator", "status"), ("Link", "p0"), ("Link", "status"),
               ("StorageUnit", "state_of_charge"))

    def state(self, folder: Path) -> dict:
        """The grid at the pause: the hours before the next window that PyPSA reads, the plants' dispatch so far and
        yesterday's availability, and each generator's days; arrays to ``grid.npz``, the rest returned."""
        n = self.bmi.network
        s = int(self.bmi.get_current_time())
        h = min(self.history_rows(), s)
        arrays, frames = {}, {}
        for comp, attr in self.RESULTS:
            df = n.components[comp].dynamic[attr]
            if df.empty or not h:
                continue
            frames[f"{comp}.{attr}"] = [str(c) for c in df.columns]
            arrays[f"net|{comp}.{attr}"] = df.iloc[s - h:s].to_numpy(float)
        for name, days in self.dispatch.items():
            arrays[f"dispatch|{name}"] = np.array(days, float).reshape(-1, 24)
        for name, a in self.available.items():
            arrays[f"available|{name}"] = a
        for k, rows in self.by_generator.items():
            arrays[f"by_generator|{k}"] = np.array(rows, float).reshape(-1, len(self.ids["generator"]))
        np.savez(Path(folder) / "grid.npz", **arrays)
        return {"hour": s, "history": h, "frames": frames, "unserved_days": self.unserved_days}

    def load(self, saved: dict, restart: Path):
        """Set the network back to the saved pause (pypsa-bmi 0.1 has no state of its own to save: the hours PyPSA
        reads are written into the network, and the wrapper's window count set)."""
        import pandas as pd
        b = self.bmi
        n = b.network
        s, h = int(saved["hour"]), int(saved["history"])
        if not hasattr(b, "_k"):
            raise RuntimeError("this pypsa-bmi has no window count to set back (built for pypsa-bmi 0.1)")
        with np.load(Path(restart) / "grid.npz") as z:
            for key, cols in saved["frames"].items():
                comp, attr = key.split(".")
                frame = pd.DataFrame(0.0, index=n.snapshots, columns=pd.Index(cols, name="name"))
                frame.iloc[s - h:s] = z[f"net|{key}"]
                frame.index.name = "snapshot"
                n.components[comp].dynamic[attr] = frame
            for f in z.files:
                kind, _, name = f.partition("|")
                if kind == "dispatch":
                    self.dispatch[name] = list(z[f])
                elif kind == "available":
                    self.available[name] = z[f].copy()
                elif kind == "by_generator":
                    self.by_generator[name] = list(z[f])
        b._k = s // int(b.get_time_step())
        self.unserved_days = list(saved.get("unserved_days", []))
        missing = sorted(name for name, days in self.dispatch.items() if len(days) * 24 != s)
        if missing:
            raise ValueError(f"plant users {missing} aren't in the saved state {restart}: a restart carries on the "
                             "warm-up's plants")

    def finalize(self):
        self.bmi.finalize()


def _csv(x: str) -> str:
    return f'"{x}"' if "," in x or '"' in x else x

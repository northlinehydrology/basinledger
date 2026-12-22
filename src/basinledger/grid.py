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
  (curtailed, derated, unserved); fuel by carrier = electricity + rejected heat, with what it emits by species
  (``grid:<species>:<carrier>``, tonnes): CO2 at the carrier's factor, and every species at the rates of ``[grid]
  emission_rates`` (``read_rates``: kg per MWh of fuel, by generator or carrier), or a plant user's own where it
  reports them (design 0029: GasPlantBmi's ``water_user_<species>__emission_rate``). So a grid that a campus draws on
  carries its own air, plant by plant, as on-site generation does.
- ``fuel:<bus>:``, each fuel bus's (a sector network in PyPSA-USA's layout: "{ST} gas"), its own MWh: what links
  bring in and take out by their carrier, its load, what goes unserved, stores and generators on it. Plant units are
  generators at electric buses and links from a fuel bus to an electric one (PyPSA-USA's gas plants); there, the
  ``grid:`` balance is the electric buses' alone, with ``grid:links:in`` and ``out`` for other links to other carriers.
  Units under ``[grid] onsite`` (a campus's own plant) run only when a plant user maps to them, held at zero
  otherwise, so a scenario set's baseline has no campus plant (attribution.py compares the cases on the grid).
- ``heat:``, each user's: a plant's fuel = electricity + sensible and latent heat to water + heat to air + stack, or
  + ``unsplit`` where its component doesn't split its rejected heat (GasPlantBmi); a demand user's electricity =
  sensible + latent + heat to air (all of it leaves as heat [A]), or ``unsplit``. Latent heat ties to the water evaporated (``latent_of_evaporation``, within the
  range of L(T) over 0 to 40 C); sensible heat ties to the return's heat above the intake
  (``sensible_of_return``), the same heat the return route carries to the reach.

**Scheduled plants** (``schedule`` on a user with a bus; schedule.py): a campus's emergency diesels never run on price. They
step their day before the window, like the demand users, with their inputs set from the schedule hour by hour; what they make
nets from their bus's load, so the grid serves less in those hours (``grid:load:users`` is the users' load less it, and
``grid:load:users:gross`` the users' own). Their electricity, fuel, heat and emissions are booked as a plant's are, under
``heat:<p>:`` and ``grid:scheduled:<p>:`` (asked = electricity + not_made; tonnes by species), and kept by the hour, and
by unit (their share of the hour's MW in their group, the units on one input), for AERMOD's stacks (coupling/aermod.py). A
scheduled plant's water can't wait on its intake's share (its electricity is netted before the day's water is known).

**Pumping** (a ``[[wells]]`` entry's ``pump``; asked Dec 18, 2026 by the Little River study's Taylor campus on new
Hosston wells): the electricity to lift a well's water goes into the load of the demand user it names, at that user's
bus, before the window, so its campus's on-site plant serves it first where one ``serves`` the campus, and the grid
the rest. Each day, energy = rho g Q H / efficiency (``lift_energy``), spread evenly over the 24 hours: Q the water
asked of the well that day (``route:well:<w>:requested``; the grid dispatches before MODFLOW 6 solves the day, so
what the well will pump isn't known yet, and a shortfall's MWh stays booked [A]); H the land surface over the well's
cell (the top of the uppermost active cell in its column, or the well's ``surface_m``) less the cell's head at the
day's start (yesterday's end; the starting head on the first day), plus ``discharge_head_m``; efficiency wire to water
[A]. The head is the cell's, not the pumping level in the well: well losses and the cone inside the cell aren't in it.
A well over several cells lifts each cell's weight of Q from that cell. A negative lift (a flowing well) on a day the
well is asked for water is refused, not clamped. Booked: ``grid:pumping:well:<w>`` (MWh), its ``:water`` (m3,
paired with the route's request) and ``:lift_m`` (Q-weighted), and ``grid:pumping:user:<u>``, their sum; the users'
load is their electricity plus their pumping, and a campus's heat tie stays on its own electricity, since pumping
power isn't its IT heat.

Basin Ledger stays the coupler (Andrew, Dec 5, 2026): it maps, orders the steps, routes the water and books and
checks the ledger. The plants' physics (heat rates, rejected heat and its split, derating, NOx water) is the plant
user components', and the grid's is PyPSA's. Fuel is the mapped plant user's own, booked once; a generator with no
plant user burns its dispatch over the network's own efficiency, as plain accounting [A]. The ties use only
conversions (L(T) over a range, water's density and heat capacity) to check what the components report, and change
no number.

The plant's per-day dispatch is kept, so a restart replays a plant to the day it carries on from, and the network's
state (storage state of charge, unit status and dispatch for minimum up and down times and ramp limits, the window
count) is saved and set back through pypsa-bmi's own ``get_state`` and ``set_state`` (``state``, ``load``).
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
# a plant user's own emissions (waterledger-models' GasPlantBmi, design 0029), each species it reports, kg s-1: booked as
# its own, as its fuel is, in place of the network's rate for its generator
EMISSION = ("water_user_", "__emission_rate")
SPECIES = {"carbon~dioxide": "co2", "nitrogen~oxides": "nox", "sulfur~dioxide": "so2", "methane": "ch4",
           "nitrous~oxide": "n2o", "carbon~monoxide": "co", "volatile~organic~compounds": "voc",
           "particulate~matter": "pm", "formaldehyde": "formaldehyde"}
EVAPORATION = "water_user_water__evaporation_volume_flux"
INTAKE_TEMPERATURE = ("power_plant_intake_water__temperature", "water_user_intake_water__temperature")
RHO, CP = 1000.0, 4186.0      # water, kg m-3 and J kg-1 K-1
G = 9.80665                   # standard gravity, m s-2
J_PER_MWH = 3.6e9
MMBTU_PER_MWH = 3.412142      # 1 MWh = 3.412142 MMBtu
# bus carriers (PyPSA's ``carrier`` of a bus; blank is AC): the electric ones, whose balance is the grid's, and the fuels
# whose buses are booked as ``fuel:`` (a sector network in PyPSA-USA's layout: "{ST} gas" buses). A link from a fuel
# bus to an electric bus is a plant (PyPSA-USA's gas plants, convert_generators_2_links), as a generator is.
ELECTRIC = ("AC", "DC")
FUELS = ("gas",)


def species_of(name: str) -> str | None:
    """The species a ``water_user_<species>__emission_rate`` output reports (its short name), or None."""
    pre, suf = EMISSION
    if not (name.startswith(pre) and name.endswith(suf)) or name == pre + "water" + suf:
        return None
    long = name[len(pre):-len(suf)]
    return SPECIES.get(long, long.replace("~", "_"))


def read_rates(path, generators: list[str], carriers: list[str]) -> dict[str, np.ndarray]:
    """``[grid] emission_rates``: a CSV of ``species,kg_per_mwh_fuel`` with a ``generator`` or a ``carrier`` on each
    row (the other blank). A carrier's row applies to each of its generators, and a generator's row to it alone,
    over its carrier's. Returns {species: t per MWh of fuel for each generator}, NaN where the table gives none.
    A study builds it from its sources (eGRID's plants, AP-42); Basin Ledger only applies it, per MWh of the fuel
    the network or the plant burns [A]."""
    import csv
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    parsed = []
    for line, r in enumerate(rows, 2):
        g, c, sp = ((r.get(k) or "").strip() for k in ("generator", "carrier", "species"))
        if bool(g) == bool(c) or not sp:
            raise ValueError(f"{path}, line {line}: each row names a species and one of generator or carrier")
        try:
            v = float(r["kg_per_mwh_fuel"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"{path}, line {line}: kg_per_mwh_fuel is a number") from None
        if not v >= 0:
            raise ValueError(f"{path}, line {line}: a rate is 0 or more; got {v}")
        if g and g not in generators:
            raise ValueError(f"{path}, line {line}: {g!r} isn't a generator of the network")
        if c and c not in carriers:
            raise ValueError(f"{path}, line {line}: no generator of the network has carrier {c!r}")
        parsed.append((g, c, sp, v / 1000.0))
    out: dict[str, np.ndarray] = {}
    for g, c, sp, v in sorted(parsed, key=lambda x: bool(x[0])):   # carriers' rows first, generators' over them
        a = out.setdefault(sp, np.full(len(generators), np.nan))
        if g:
            a[generators.index(g)] = v
        else:
            a[np.array(carriers) == c] = v
    return out


def lift_energy(q_m3: float, lift_m: float, efficiency: float) -> float:
    """MWh of electricity to lift ``q_m3`` of water ``lift_m`` at a wire-to-water ``efficiency``: rho g Q H / eta."""
    return RHO * G * q_m3 * lift_m / efficiency / J_PER_MWH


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
    emissions: dict[str, str] = field(default_factory=dict)   # species -> the plant's own emission rate output
    # a scheduled plant's (schedule.py): its schedule, the MW asked of each input by hour of the run, each unit's load by
    # hour of the run, and the part (output prefix) of each input other than its generation's
    schedule: object | None = None
    asked: dict[str, np.ndarray] = field(default_factory=dict)
    loads: dict[str, np.ndarray] = field(default_factory=dict)
    parts: dict[str, str] = field(default_factory=dict)
    # an on-site plant serving its campus first (config.UserConfig.serves): the demand user, and whether its spare
    # capacity is offered to the grid
    serves: str | None = None
    export: bool = False


def pypsa_bmi():
    try:
        from pypsa_bmi import PypsaBmi
    except ImportError as e:
        raise ImportError("[grid] needs pypsa-bmi: install Basin Ledger with its grid extra "
                          "(pip install 'basinledger[grid]', or uv sync --extra grid)") from e
    if not hasattr(PypsaBmi, "get_state"):  # restarts save and set the network's state through it
        raise ImportError("[grid] needs pypsa-bmi 0.1.2 or later (get_state and set_state): "
                          "pip install -U 'basinledger[grid]'")
    return PypsaBmi


class GridSlot:
    """The network and its maps. ``cfg``: the ``[grid]`` section (config.py); ``users``: the run's (UserConfig,
    WaterUser) pairs; ``problem``: the start-up's way of raising or listing a problem (``Basin._problem``)."""

    def __init__(self, cfg: dict, start: dt.date, days: int, day: int, users: list, ledger, problem, saved=None,
                 restart: Path | None = None, awaiting: set | None = None, pumps: dict | None = None):
        self.cfg = cfg
        self.pumps = dict(pumps or {})  # a pumped well -> the demand user whose load takes its electricity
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
        buses = self.ids["bus"]
        self._units(cfg, n)
        gens = self.units
        co2 = n.carriers["co2_emissions"] if "co2_emissions" in n.carriers else None
        self.co2 = [float(co2.get(c, 0.0)) if co2 is not None else 0.0 for c in self.carrier]  # t per MWh of fuel
        for i, x in self.link_co2.items():   # a plant link's own: its CO2 port, or its fuel's carrier
            self.co2[i] = x if x is not None else float(co2.get(self.fuel_of[i], 0.0)) if co2 is not None else 0.0
        # t per MWh of fuel by species for each generator: CO2 the carrier's, the rest (and any CO2 given) the table's
        self.rates = {"co2": np.array(self.co2, float)}
        if cfg.get("emission_rates"):
            for sp, r in read_rates(cfg["emission_rates"], list(gens), self.carrier).items():
                base = self.rates.get(sp, np.zeros(len(gens)))
                self.rates[sp] = np.where(np.isnan(r), base, r)
        gen_units = [g for g, k in zip(gens, self.kind) if k == "generator"]
        self.efficiency = n.get_switchable_as_dense("Generator", "efficiency")[gen_units].to_numpy(float)
        bad = [g for g, e in zip(gen_units, self.efficiency.min(axis=0) if len(self.efficiency) else []) if not e > 0]
        if bad:
            raise ValueError(f"[grid] generators with efficiency 0 or less burn no defined fuel: {bad[:5]}")
        self.basin = set(cfg.get("basin_buses", []))
        unknown = sorted(self.basin - set(buses))
        if unknown:
            raise ValueError(f"[grid] basin_buses {unknown} aren't buses of the network (it has {buses[:8]}"
                             f"{', ...' if len(buses) > 8 else ''})")
        self.without_water = set(cfg.get("without_water", []))
        for g in sorted(self.without_water - set(gens)):
            problem(ValueError(f"[grid] without_water {g!r} isn't a generator of the network (or a plant link, from "
                               "a fuel bus to an electric one)"))
        self.onsite = set(cfg.get("onsite", []))
        for g in sorted(self.onsite - set(gens)):
            problem(ValueError(f"[grid] onsite {g!r} isn't a generator of the network (or a plant link, from a fuel "
                               "bus to an electric one)"))
        for g in sorted(self.onsite & self.without_water):
            problem(ValueError(f"[grid] onsite {g!r} is also under without_water: an on-site unit runs only with its "
                               "plant user"))

        # the maps: each demand user to a bus, each plant user to a generator
        self.demand: list[Mapped] = []
        self.plants: list[Mapped] = []
        self.scheduled: list[Mapped] = []
        mapped_gens: dict[str, str] = {}
        for u, wu in users:
            if u.generator is not None:
                self._add_plant(u, wu, gens, mapped_gens)
            elif getattr(u, "schedule", None) is not None:
                self._add_scheduled(u, wu, buses)
            elif u.bus is not None:
                self._add_demand(u, wu, buses)
            elif "power" in wu.var:
                problem(ValueError(f"user {u.name}: reports electricity ({wu.var['power']}) and isn't on the grid: "
                                   "map it to a bus (bus = \"...\"), or to a generator if it is a plant"))
        self.basin_generators = [g for g, bus in zip(gens, self.gen_bus) if bus in self.basin]
        for g in self.basin_generators:   # a plant inside the basin can't run without its water
            if g not in mapped_gens and g not in self.without_water and g not in self.onsite:
                i = gens.index(g)
                problem(ValueError(f"[grid] generator {g!r} (carrier {self.carrier[i]}) at basin bus "
                                   f"{self.gen_bus[i]} isn't mapped to a plant user: map one (generator = {g!r}), "
                                   "or list it under [grid] without_water if it uses no water"))
        for g in sorted(self.without_water & set(mapped_gens)):
            problem(ValueError(f"[grid] without_water {g!r} is mapped to plant user {mapped_gens[g]}"))
        self.plant_of = {p.index: p for p in self.plants}
        # on-site units with no plant user in this run: held at zero, so a case without the campus has no plant of its
        # own running for the grid
        self.held = [i for i, g in enumerate(gens) if g in self.onsite and g not in mapped_gens]
        # the basin's units: those at a basin bus, and a campus's own (under [grid] onsite) that a plant user runs,
        # whose water is the campus's wherever the network puts its bus
        self.in_basin = np.array([bus in self.basin or (g in self.onsite and g in mapped_gens)
                                  for g, bus in zip(gens, self.gen_bus)], bool)
        demand_names = {m.name for m in self.demand}
        for w, u in self.pumps.items():
            if u not in demand_names:
                problem(ValueError(f"well {w}: pump user {u!r} isn't a demand user on the grid (a user with a bus)"))
        self.pumped = [m.name for m in self.demand if m.name in set(self.pumps.values())]
        # on-site plants serving their campus first: each hour they serve its MW up to their capacity, the grid the rest
        self.serving = [m for m in self.plants if m.serves is not None]
        self._served: dict[str, np.ndarray] = {}
        if self.serving:
            demand = {m.name: m for m in self.demand}
            dense = n.get_switchable_as_dense("Generator", "p_max_pu")
            self.cap_mw: dict[str, np.ndarray] = {}   # each serving plant's MW by hour of the network, before availability
            for m in self.serving:
                if m.serves not in demand:
                    problem(ValueError(f"user {m.name}: serves {m.serves!r}, which isn't a demand user on the grid (a "
                                       "user with a bus)"))
                    continue
                if self.is_link[m.index]:
                    problem(ValueError(f"user {m.name}: serves its campus from a plant link ({m.generator!r}); only a "
                                       "generator can serve a campus first (a link's fuel comes through the network)"))
                    continue
                if self.gen_bus[m.index] != self.ids["bus"][demand[m.serves].index]:
                    problem(ValueError(f"user {m.name}: its generator {m.generator!r} is at bus {self.gen_bus[m.index]}, "
                                       f"and {m.serves!r} at {self.ids['bus'][demand[m.serves].index]}: an on-site plant "
                                       "serves a campus at its own bus"))
                    continue
                if bool(n.generators.at[m.generator, "p_nom_extendable"]):
                    problem(ValueError(f"user {m.name}: generator {m.generator!r} is extendable; a plant serving its "
                                       "campus needs a fixed p_nom"))
                    continue
                self.cap_mw[m.name] = float(n.generators.at[m.generator, "p_nom"]) * dense[m.generator].to_numpy(float)
        # what's booked by species and carrier: where a generator of the carrier has a rate, or a plant user on it
        # reports the species; the same keys every day
        own = {(sp, self.carrier[m.index]) for m in self.plants for sp in m.emissions}
        self.air = sorted({(sp, c) for sp, r in self.rates.items() for c, x in zip(self.carrier, r) if x > 0} | own)
        self.species = sorted({sp for sp, _ in self.air} | {"co2"})

        # the days' records: each plant's dispatch and availability by hour, per generator by day
        self.day = day
        self.dispatch: dict[str, list[np.ndarray]] = {p.name: [] for p in self.plants}
        self.available: dict[str, np.ndarray] = {}
        self.hourly_emission: dict[str, dict[str, np.ndarray]] = {}   # plant -> species -> kg s-1 by hour, today
        self.caps: dict[str, float] = {}      # plant -> its availability's cap for the coming day, set by a rule
        # a scheduled plant's days (asked, electricity, fuel, t of each species) and each unit's emissions by hour today
        self.scheduled_days = {m.name: {k: [] for k in ("asked", "electricity", "fuel", *(f"t_{sp}" for sp in m.emissions))}
                               for m in self.scheduled}
        self.unit_emission: dict[str, dict[str, dict[str, np.ndarray]]] = {}   # plant -> unit -> species -> kg s-1 by hour
        self.by_generator = {k: [] for k in ("dispatched", "electricity", "fuel", *(f"t_{sp}" for sp in self.species))}
        self.unserved_days: list[int] = []
        if saved is not None:
            self.load(saved, restart)
        self._declare(ledger)

    # ---------- start-up ----------
    def _units(self, cfg: dict, n):
        """The plant units: every generator at an electric bus, and every link from a fuel bus to an electric one (a
        plant, in a sector network: PyPSA-USA's gas plants). Each unit's electric bus, carrier and fuel; and the
        buses of each carrier."""
        b = self.bmi
        self.electric = set(cfg.get("electric_carriers", ELECTRIC))
        self.fuels = set(cfg.get("fuel_carriers", FUELS))
        c = n.buses.carrier.reindex(self.ids["bus"]).fillna("").astype(str)
        self.bus_carrier = {k: (v or "AC") for k, v in c.items()}
        self.sector = any(v not in self.electric for v in self.bus_carrier.values())
        outs, ins = set(b.get_output_var_names()), set(b.get_input_var_names())
        # a link's ports past bus0 (pypsa-bmi 0.3's link_bus<k>__power, k >= 1)
        self.ports = sorted(int(v[len("link_bus"):].split("__")[0]) for v in outs
                            if v.startswith("link_bus") and v.endswith("__power") and not v.startswith("link_bus0__"))
        if self.sector and self.ids["link"] and not self.ports:
            raise ImportError(f"[grid] {cfg['network']} has buses of {sorted(set(self.bus_carrier.values()) - self.electric)}"
                              ": a sector network needs pypsa-bmi with stores and link ports (0.2 or later)")
        self.link_bus = {k: n.links[f"bus{k}"].reindex(self.ids["link"]).fillna("").astype(str).to_list()
                         for k in [0, *self.ports]}
        el = lambda bus: bool(bus) and self.bus_carrier.get(bus) in self.electric
        units, kind, pos, bus, carrier = [], [], [], [], []
        for i, g in enumerate(self.ids["generator"]):
            gb = str(n.generators.at[g, "bus"])
            if el(gb):
                units.append(g); kind.append("generator"); pos.append(i); bus.append(gb)
                carrier.append(str(n.generators.at[g, "carrier"]))
        self.fuel_of: dict[int, str] = {}
        self.link_co2: dict[int, float | None] = {}
        for i, name in enumerate(self.ids["link"]):
            b0, b1 = self.link_bus[0][i], self.link_bus.get(1, [""] * (i + 1))[i]
            if self.bus_carrier.get(b0) in self.fuels and el(b1):
                if name in units:
                    raise ValueError(f"[grid] {name!r} is both a generator and a plant link; rename one")
                j = len(units)
                units.append(name); kind.append("link"); pos.append(i); bus.append(b1)
                carrier.append(str(n.links.at[name, "carrier"]) or self.bus_carrier[b0])
                self.fuel_of[j] = self.bus_carrier[b0]
                b2 = self.link_bus.get(2, [""] * (i + 1))[i]
                self.link_co2[j] = (float(n.links.at[name, "efficiency2"])
                                    if b2 and "co2" in self.bus_carrier.get(b2, "").lower() else None)
        if "link" in kind and "link__capacity_fraction" not in ins:
            raise ImportError("[grid] plant links need pypsa-bmi with link__capacity_fraction (0.2 or later)")
        self.units, self.kind, self.pos, self.gen_bus, self.carrier = units, kind, np.array(pos, int), bus, carrier
        self.is_link = np.array([k == "link" for k in kind], bool)
        self.fuel_buses = [x for x in self.ids["bus"] if self.bus_carrier[x] in self.fuels]
        # what flows in and out of each fuel bus, by the carrier of the link that carries it: fixed now, so the
        # ledger's keys are the same every day
        self.fuel_links = {}
        for f in self.fuel_buses:
            cs = {str(n.links.at[name, "carrier"]) or "link" for i, name in enumerate(self.ids["link"])
                  if any(self.link_bus[k][i] == f for k in self.link_bus)}
            self.fuel_links[f] = sorted(cs)

    def _add_demand(self, u, wu, buses):
        if u.bus not in buses:
            raise ValueError(f"user {u.name}: bus {u.bus!r} isn't a bus of the network")
        if self.bus_carrier[u.bus] not in self.electric:
            raise ValueError(f"user {u.name}: bus {u.bus!r} is a {self.bus_carrier[u.bus]} bus; a user's electricity "
                             f"goes on an electric one ({sorted(self.electric)})")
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
            raise ValueError(f"user {u.name}: generator {u.generator!r} isn't a generator of the network, or a plant "
                             f"link (from a bus of {sorted(self.fuels)} to an electric bus)")
        if u.generator in mapped:
            raise ValueError(f"user {u.name}: generator {u.generator!r} is already mapped to {mapped[u.generator]}")
        if u.bus is not None:
            raise ValueError(f"user {u.name}: a plant maps to a generator, not also a bus (its generator is at "
                             "its bus)")
        i = gens.index(u.generator)
        if self.gen_bus[i] not in self.basin and u.generator not in self.onsite:
            raise ValueError(f"user {u.name}: generator {u.generator!r} is at bus {self.gen_bus[i]}, not one of "
                             f"[grid] basin_buses ({sorted(self.basin)}): a plant user's water is the basin's (a campus's own unit, listed under [grid] onsite, may sit at any bus)")
        m = Mapped(u.name, wu, generator=u.generator, index=i)
        sv = getattr(u, "serves", None)
        if sv:
            m.serves, m.export = sv["user"], sv["export"]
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
        m.emissions = {sp: v for v in sorted(outs) if (sp := species_of(v)) is not None}
        if m.heat and len(m.heat) != len(HEAT):
            raise ValueError(f"user {u.name}: reports {sorted(m.heat)} of its rejected heat, not all of "
                             f"{sorted(HEAT)}; map the rest under variables, or none")
        step = wu.bmi.get_time_step() * wu.seconds
        if not 0 < step <= 3600 or (3600.0 / step) % 1:
            raise ValueError(f"user {u.name}: a plant steps an hour or a whole fraction of one, so its generation "
                             f"follows the grid's hours; its step is {step:g} s")
        self._ties(u, wu, m)
        mw = {k: m.roles[k] for k in ("output", "fuel", *SHORT) if k in m.roles} | m.heat
        emission = {f"emission:{sp}": (v, U.factor(U.MASS_FLUX, wu.bmi.get_var_units(v), v))
                    for sp, v in m.emissions.items()}   # kg s-1: the day's integral, and each hour's mean (aermod.py)
        wu.track(hourly={**({"available": (m.roles["available"], 1.0)} if "available" in m.roles else {}),
                         **emission},
                 integrals={**{k: (v, self._mw(wu, v) / 3600.0) for k, v in mw.items()},
                            **emission,
                            **({"evaporation": (m.evaporation, self._m3(wu, m.evaporation))} if m.evaporation
                               else {})},
                 intake_temperature=m.intake_temperature)
        wu.inputs[m.roles["dispatch"]] = lambda t, name=u.name: self.dispatch_at(name, t)
        mapped[u.generator] = u.name
        self.plants.append(m)

    def _add_scheduled(self, u, wu, buses):
        """A scheduled plant (schedule.py): its inputs set from its schedule, hour by hour; its electricity nets from the load at
        its bus; its emissions kept by the hour, and its own parts' (a fire pump's) apart."""
        if u.bus not in buses:
            raise ValueError(f"user {u.name}: bus {u.bus!r} isn't a bus of the network")
        if self.bus_carrier[u.bus] not in self.electric:
            raise ValueError(f"user {u.name}: bus {u.bus!r} is a {self.bus_carrier[u.bus]} bus; a scheduled plant's "
                             f"electricity nets on an electric one ({sorted(self.electric)})")
        if u.name in self.awaiting:
            raise ValueError(f"user {u.name}: a scheduled plant's electricity nets at its bus before the day's water is known, "
                             f"so its water can't wait on its source's delivery ({u.withdrawal}); give it a supply that isn't "
                             "an intake, a water system or a site's storage, and no return to the land")
        m = Mapped(u.name, wu, bus=u.bus, index=buses.index(u.bus), schedule=u.schedule)
        m.roles = self._names(u, PLANT)
        ins, outs = set(wu.bmi.get_input_var_names()), set(wu.bmi.get_output_var_names())
        given = (u.variables or {}).get("dispatch")
        dispatch = [v for v in ([given] if given else DISPATCH) if v in ins]
        if not dispatch:
            raise ValueError(f"user {u.name}: a scheduled plant takes its generation as an input ({' or '.join(DISPATCH)}); "
                             f"{wu.bmi.get_component_name()} has none (map one under variables.dispatch)")
        m.roles["dispatch"] = dispatch[0]
        for k, what in (("output", "the electricity it made"), ("fuel", "the fuel it burned")):
            if m.roles[k] not in outs:
                raise ValueError(f"user {u.name}: a plant reports {what} ({m.roles[k]}); "
                                 f"{wu.bmi.get_component_name()} doesn't (map it under variables.{k})")
        for k in (*SHORT, "available"):
            if k == "available" or m.roles[k] not in outs:
                del m.roles[k]
        m.heat = {k: v for k, v in self._names(u, HEAT).items() if v in outs}
        if m.heat and len(m.heat) != len(HEAT):
            raise ValueError(f"user {u.name}: reports {sorted(m.heat)} of its rejected heat, not all of "
                             f"{sorted(HEAT)}; map the rest under variables, or none")
        m.emissions = {sp: v for v in sorted(outs) if (sp := species_of(v)) is not None}
        step = wu.bmi.get_time_step() * wu.seconds
        if not 0 < step <= 3600 or (3600.0 / step) % 1:
            raise ValueError(f"user {u.name}: a plant steps an hour or a whole fraction of one, so its generation "
                             f"follows the run's hours; its step is {step:g} s")
        m.asked = u.schedule.hourly_mw(self.start, self.days, m.roles["dispatch"])
        m.loads = u.schedule.loads(self.start, self.days)
        for inp in m.asked:
            if inp not in ins:
                raise ValueError(f"user {u.name}: schedule units on input {inp!r}, which {wu.bmi.get_component_name()} "
                                 "doesn't take")
            if inp in (u.inputs or {}):
                raise ValueError(f"user {u.name}: {inp} is set from the schedule; remove its constant input")
        part_vars = {}
        for x in u.schedule.units.values():
            if x.input is not None and x.input != m.roles["dispatch"]:
                m.parts[x.input] = x.part
                for sp, v in m.emissions.items():
                    pv = x.part + v[len(EMISSION[0]) - 1:]       # water_user_<species>... -> <part>_<species>...
                    if pv not in outs:
                        raise ValueError(f"user {u.name}: schedule unit {x.name!r} is part {x.part!r}, and "
                                         f"{wu.bmi.get_component_name()} reports no {pv} for its {sp}")
                    part_vars[f"part:{x.part}:{sp}"] = (pv, U.factor(U.MASS_FLUX, wu.bmi.get_var_units(pv), pv))
        self._ties(u, wu, m)
        mw = {k: m.roles[k] for k in ("output", "fuel", *SHORT) if k in m.roles} | m.heat
        emission = {f"emission:{sp}": (v, U.factor(U.MASS_FLUX, wu.bmi.get_var_units(v), v))
                    for sp, v in m.emissions.items()}
        wu.track(hourly={"output": (m.roles["output"], self._mw(wu, m.roles["output"])), **emission, **part_vars},
                 integrals={**{k: (v, self._mw(wu, v) / 3600.0) for k, v in mw.items()}, **emission,
                            **({"evaporation": (m.evaporation, self._m3(wu, m.evaporation))} if m.evaporation else {})},
                 intake_temperature=m.intake_temperature)
        last = 24 * self.days - 1
        for inp, a in m.asked.items():
            wu.inputs[inp] = lambda t, a=a: float(a[min(int(t // 3600.0), last)])
        self.scheduled.append(m)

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
        links = (["grid:links:in"], ["grid:links:out"]) if self.sector else ([], [])
        L.pair("grid:supply", ["grid:generation", "grid:unserved", "grid:storage:discharging", *links[0]],
               rtol=GRID_RTOL)
        L.pair("grid:supply", ["grid:load:network", "grid:load:users", "grid:losses", "grid:storage:charging",
                               *links[1]], rtol=GRID_RTOL)
        for f in self.fuel_buses:   # each fuel bus balances: what comes in = what goes out
            k = f"fuel:{f}:"
            L.pair(k + "supply", [k + "generation", k + "unserved", k + "stores:discharging",
                                  *(k + "in:" + c for c in self.fuel_links[f])], rtol=GRID_RTOL)
            L.pair(k + "supply", [k + "load", k + "stores:charging", *(k + "out:" + c for c in self.fuel_links[f])],
                   rtol=GRID_RTOL)
        L.pair("grid:generation", ["grid:generation:basin", "grid:generation:outside"], rtol=GRID_RTOL)
        own = [f"heat:{m.name}:electricity" for m in self.demand] + [f"grid:pumping:user:{u}" for u in self.pumped]
        if self.scheduled:   # the users' load less what the scheduled plants made at their buses
            L.pair("grid:load:users:gross", own)
            L.pair("grid:load:users:gross", ["grid:load:users", *(f"heat:{m.name}:electricity" for m in self.scheduled)])
        elif self.demand:
            L.pair("grid:load:users", own)
        for u in self.pumped:   # a user's pumping: its wells' electricity, each the water asked of it lifted
            L.pair(f"grid:pumping:user:{u}", [f"grid:pumping:well:{w}" for w, x in self.pumps.items() if x == u])
        for w in self.pumps:
            L.pair(f"grid:pumping:well:{w}:water", f"route:well:{w}:requested")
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
        for m in self.serving:   # what an on-site plant was given: its campus's MW it served, and what it sold
            L.pair(f"grid:plant:{m.name}:generation", [f"grid:onsite:{m.name}:served", f"grid:onsite:{m.name}:exported"])
        for c in sorted({m.serves for m in self.serving}):   # a campus's MW: its plants' and the grid's
            met = [f"grid:onsite:{c}:from_grid", *(f"grid:onsite:{m.name}:served" for m in self.serving if m.serves == c)]
            if c in self.pumped:   # with its wells' pumping, which its plants serve as they do the rest of its load
                L.pair(f"grid:onsite:{c}:load", [f"heat:{c}:electricity", f"grid:pumping:user:{c}"])
                L.pair(f"grid:onsite:{c}:load", met)
            else:
                L.pair(f"heat:{c}:electricity", met)
        for m in self.scheduled:
            k, g = f"heat:{m.name}:", f"grid:scheduled:{m.name}:"
            L.pair(g + "asked", [k + "electricity", g + "not_made"])
            L.pair(k + "fuel", [k + "electricity", k + "sensible_to_water", k + "latent_to_water", k + "to_air",
                                k + "stack"] if m.heat else [k + "electricity", k + "unsplit"])
        for m in self.demand + self.plants + self.scheduled:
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
        reach's flow and temperature here. A rule's cap for the day (``caps``: an air rule, aermod.py) holds it at
        or below the cap."""
        own = self.available.get(m.name, np.ones(24))
        return np.minimum(own, self.caps[m.name]) if m.name in self.caps else own

    def window(self, d: int, uses: dict, L, pumping: dict | None = None):
        """The grid's day: the demand users' hourly MW at their buses, the plants' availability, one window
        dispatched, and its balance booked. ``uses``: the demand users' DailyUse; ``pumping``: each pumped well's
        day, (MWh, m3 asked, Q-weighted lift m), its MWh into its user's load evenly over the 24 hours."""
        b = self.bmi
        if b.get_current_time() != 24 * d:
            raise RuntimeError(f"the grid is at hour {b.get_current_time():g}, not day {d}'s start")
        nb, ng, nl = len(self.ids["bus"]), len(self.ids["generator"]), len(self.ids["link"])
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
        pumped = self._pumping(pumping or {}, L)
        for m in self.demand:
            if m.name in pumped:
                added[m.index] += pumped[m.name]
        if self.scheduled:
            L.enter("grid:load:users:gross", float(added.sum()))
        for m in self.scheduled:   # what they made nets from their bus's load, hour by hour
            use = uses[m.name]
            added[m.index] -= use.hourly["output"]
            self._scheduled_day(m, d, use, L)
        avail = np.ones((ng, 24))
        lavail = np.ones((nl, 24))
        for m in self.plants:
            (lavail if self.is_link[m.index] else avail)[self.pos[m.index]] = self.availability(m)
        for i in self.held:
            (lavail if self.is_link[i] else avail)[self.pos[i]] = 0.0
        # on-site plants serve their campus's MW first, up to what they have this hour; the grid gets the rest, and
        # the unit is out of its dispatch (or offers only what's spare, with export)
        served_total = 0.0
        left = {m.name: uses[m.name].hourly["power"] + pumped[m.name] if m.name in pumped
                else uses[m.name].hourly["power"].copy() for m in self.demand
                if any(p.serves == m.name for p in self.serving)}
        for c, mw in left.items():
            if c in pumped:
                L.enter(f"grid:onsite:{c}:load", float(mw.sum()))
        for m in self.serving:
            j = self.pos[m.index]
            cap = self.cap_mw[m.name][24 * d:24 * (d + 1)] * avail[j]
            served = np.clip(np.minimum(left[m.serves], cap), 0.0, None)
            left[m.serves] -= served
            bus = self.ids["bus"].index(self.gen_bus[m.index])
            added[bus] -= served
            served_total += float(served.sum())
            self._served[m.name] = served
            if m.export:
                full = self.cap_mw[m.name][24 * d:24 * (d + 1)]
                avail[j] = np.where(full > 0, np.clip(cap - served, 0.0, None) / np.where(full > 0, full, 1.0), 0.0)
            else:
                avail[j] = 0.0
        if nb:
            b.set_value("bus_load~added__power", added)
        if ng:
            b.set_value("generator__available_capacity_fraction", avail)
        if self.is_link.any():
            b.set_value("link__capacity_fraction", lavail)
        b.update()

        def get(name, rows):
            if name not in b.get_output_var_names():
                return np.zeros((rows, 24))
            return b.get_value_ptr(name).reshape(rows, 24).copy()

        n = b.network
        gen = get("generator__power", ng) * n.generators.loc[self.ids["generator"], "sign"].to_numpy(float)[:, None]
        unserved = get("bus_load~unserved__power", nb)
        load = get("bus_load__power", nb)
        losses = get("network__power_loss", 1).sum()
        sp = get("storage-unit__power", len(self.ids["storage"]))  # positive discharging
        # each plant unit's electricity (a link's at its electric bus) and fuel: a generator's over the network's
        # efficiency [A], on its own heating-value basis; a link's is what it takes from its fuel bus, as PyPSA has it
        p = {k: get(f"link_bus{k}__power", nl) for k in [0, *self.ports]} if nl else {}
        g = np.zeros((len(self.units), 24))
        fuel = np.zeros_like(g)
        gi = ~self.is_link
        g[gi] = gen[self.pos[gi]]
        for m in self.serving:   # what it served its campus, and (with export) what the grid dispatched of the rest
            g[m.index] += self._served[m.name]
        eff = self.efficiency[24 * d:24 * (d + 1)].T if len(self.efficiency) else np.ones((int(gi.sum()), 24))
        fuel[gi] = g[gi] / eff
        if self.is_link.any():
            g[self.is_link] = -p[1][self.pos[self.is_link]]
            fuel[self.is_link] = p[0][self.pos[self.is_link]]
        el_bus = np.array([self.bus_carrier[x] in self.electric for x in self.ids["bus"]], bool)
        if self.sector:
            # the electric buses' balance only: stores there count as storage; a link wholly between electric buses
            # (a converter) loses what it carries as the lines do; any other link that isn't a plant moves
            # electricity to or from another carrier (links:in, links:out)
            st = get("store__power", len(self.ids["store"])) if self.ids.get("store") else np.zeros((0, 24))
            st_el = np.array([self.bus_carrier[x] in self.electric for x in b.network.stores.loc[self.ids["store"], "bus"]],
                             bool) if len(st) else np.zeros(0, bool)
            su_el = np.array([self.bus_carrier.get(x) in self.electric
                              for x in n.storage_units.loc[self.ids["storage"], "bus"]], bool) if len(sp) else \
                np.zeros(0, bool)
            sp = np.vstack([sp[su_el], st[st_el]]) if len(sp) or len(st) else sp
            # lines and transformers: pypsa-bmi 0.3 leaves a link's ports at a CO2 bus out of the losses and gives
            # them NaN in the ports' power, so both sides leave them out
            branch = losses - sum(float(np.nansum(x)) for x in p.values())
            el_in = np.zeros(24)
            el_out = np.zeros(24)
            conv = 0.0
            plant_rows = set(self.pos[self.is_link].tolist())
            for i in range(nl):
                ports = [k for k in p if self.link_bus[k][i]]
                into = sum(-p[k][i] for k in ports if self.bus_carrier[self.link_bus[k][i]] in self.electric)
                if i in plant_rows or not np.any(into):
                    continue
                if all(self.bus_carrier[self.link_bus[k][i]] in self.electric for k in ports):
                    conv -= float(into.sum())
                else:
                    el_in += np.clip(into, 0.0, None)
                    el_out += -np.clip(into, None, 0.0)
            losses = branch + conv
            L.enter("grid:links:in", float(el_in.sum()))
            L.enter("grid:links:out", float(el_out.sum()))
            self._fuel_day(unserved, load, gen, p, L)
            unserved, load = unserved[el_bus], load[el_bus]
        else:
            el_in = np.zeros(24)
        basin = self.in_basin
        L.enter("grid:generation", float(g.sum()))
        L.enter("grid:generation:basin", float(g[basin].sum()))
        L.enter("grid:generation:outside", float(g[~basin].sum()))
        L.enter("grid:unserved", float(unserved.sum()))
        L.enter("grid:load:users", float(added.sum()) + served_total)   # the users' own, what their plants served too
        L.enter("grid:load:network", float(load.sum() - added.sum()))
        for m in self.serving:
            k = f"grid:onsite:{m.name}:"
            L.enter(k + "served", float(self._served[m.name].sum()))
            L.enter(k + "exported", float(g[m.index].sum() - self._served[m.name].sum()))
        for c in sorted({m.serves for m in self.serving}):
            L.enter(f"grid:onsite:{c}:from_grid", float(left[c].sum()))
        L.enter("grid:losses", float(losses))
        L.enter("grid:storage:discharging", float(np.clip(sp, 0.0, None).sum()))
        L.enter("grid:storage:charging", float(-np.clip(sp, None, 0.0).sum()))
        L.enter("grid:supply", float(g.sum() + unserved.sum() + np.clip(sp, 0.0, None).sum() + el_in.sum()))
        if unserved.sum() > 0:
            self.unserved_days.append(d)
        for m in self.plants:
            self.dispatch[m.name].append(g[m.index].copy())
        self._gen = g
        self._fuel = fuel

    def _pumping(self, pumping: dict, L) -> dict[str, np.ndarray]:
        """The pumped wells' day booked, and each user's pumping MW by hour (its wells' MWh evenly over 24 hours)."""
        if set(pumping) != set(self.pumps):
            raise RuntimeError(f"the day's pumping is for wells {sorted(pumping)}; the grid has {sorted(self.pumps)}")
        mwh = dict.fromkeys(self.pumped, 0.0)
        for w, u in self.pumps.items():
            e, q, lift = pumping[w]
            k = f"grid:pumping:well:{w}"
            L.enter(k, e)
            L.enter(k + ":water", q)
            L.enter(k + ":lift_m", lift)
            mwh[u] += e
        for u, e in mwh.items():
            L.enter(f"grid:pumping:user:{u}", e)
        return {u: np.full(24, e / 24.0) for u, e in mwh.items()}

    def _scheduled_day(self, m: Mapped, d: int, use, L):
        """A scheduled plant's day booked, as it nets at its bus: what its schedule asked, what it made and couldn't, its fuel,
        heat and tonnes of each species; and its emissions by the hour and by unit, for AERMOD."""
        k, g = f"heat:{m.name}:", f"grid:scheduled:{m.name}:"
        hours = slice(24 * d, 24 * (d + 1))
        e = use.integrals
        asked = float(m.asked[m.roles["dispatch"]][hours].sum())
        not_made = sum(e.get(x, 0.0) for x in SHORT)
        L.enter(g + "asked", asked)
        L.enter(g + "not_made", not_made)
        L.enter(k + "electricity", e["output"])
        L.enter(k + "fuel", e["fuel"])
        if m.heat:
            for x, key in (("sensible", "sensible_to_water"), ("latent", "latent_to_water"), ("air", "to_air"),
                           ("stack", "stack")):
                L.enter(k + key, e[x])
        else:
            L.enter(k + "unsplit", e["fuel"] - e["output"])
        self._water_ties(m, use, L)
        tonnes = {sp: e[f"emission:{sp}"] / 1000.0 for sp in m.emissions}
        for sp, t in tonnes.items():
            L.enter(g + sp, t)
        days = self.scheduled_days[m.name]
        days["asked"].append(asked)
        days["electricity"].append(e["output"])
        days["fuel"].append(e["fuel"])
        for sp, t in tonnes.items():
            days[f"t_{sp}"].append(t)
        # by the hour, and by unit: each group (the units on one input) carries its part of the plant's emissions, split
        # among its units by their MW that hour (exact where a group's units have the same factors per kWh [A])
        total = {sp: use.hourly[f"emission:{sp}"] for sp in m.emissions}
        self.hourly_emission[m.name] = total
        dispatch = m.roles["dispatch"]
        part_em = {inp: {sp: use.hourly[f"part:{part}:{sp}"] for sp in m.emissions} for inp, part in m.parts.items()}
        part_em[dispatch] = {sp: total[sp] - sum(p[sp] for p in part_em.values()) for sp in m.emissions}
        units = {}
        for name, x in m.schedule.units.items():
            inp = x.input or dispatch
            mw = m.loads[name][hours] * x.mw
            group = sum(m.loads[o][hours] * y.mw for o, y in m.schedule.units.items() if (y.input or dispatch) == inp)
            share = np.divide(mw, group, out=np.zeros(24), where=group > 0)
            units[name] = {sp: part_em[inp][sp] * share for sp in m.emissions}
        for inp, em in part_em.items():   # nothing emitted in an hour no unit of the group ran
            group = sum(m.loads[o][hours] for o, y in m.schedule.units.items() if (y.input or dispatch) == inp)
            for sp, a in em.items():
                scale = max(float(np.abs(total[sp]).max()), 1e-30)
                if np.any((group == 0) & (np.abs(a) > 1e-9 * scale)):
                    h = int(np.flatnonzero((group == 0) & (np.abs(a) > 1e-9 * scale))[0])
                    raise RuntimeError(f"day {d} hour {h}: scheduled plant {m.name} emitted {sp} on input {inp} with no "
                                       "unit of its schedule running there")
        self.unit_emission[m.name] = units

    def booked(self, name: str, sp: str) -> float:
        """Today's tonnes of ``sp`` booked for a plant user or a scheduled plant (coupling/aermod.py)."""
        if name in self.scheduled_days:
            return float(self.scheduled_days[name][f"t_{sp}"][-1])
        m = next(m for m in self.plants if m.name == name)
        return float(self.by_generator[f"t_{sp}"][-1][m.index])

    def _fuel_day(self, unserved, load, gen, p, L):
        """Each fuel bus's day, in its own MWh: what links bring in and take out by their carrier (production,
        pipelines, storage, the plants that burn it), its load (heating), what goes unserved, generators and stores
        on it; it closes as the network's own balance at the bus does."""
        b, n = self.bmi, self.bmi.network
        buses = self.ids["bus"]
        st = self.ids.get("store", [])
        sp = (b.get_value_ptr("store__power").reshape(len(st), 24) if st else np.zeros((0, 24)))
        st_bus = list(n.stores.loc[st, "bus"]) if st else []
        gens_bus = list(n.generators.loc[self.ids["generator"], "bus"])
        lc = [str(n.links.at[x, "carrier"]) or "link" for x in self.ids["link"]]
        for f in self.fuel_buses:
            k, j = f"fuel:{f}:", buses.index(f)
            ins = {c: 0.0 for c in self.fuel_links[f]}
            outs = dict(ins)
            for i in range(len(self.ids["link"])):
                into = sum(-p[q][i] for q in p if self.link_bus[q][i] == f)
                if isinstance(into, np.ndarray):
                    ins[lc[i]] += float(np.clip(into, 0.0, None).sum())
                    outs[lc[i]] += float(-np.clip(into, None, 0.0).sum())
            here = [i for i, x in enumerate(st_bus) if x == f]
            s = sp[here] if here else np.zeros((0, 24))
            gen_f = float(sum(gen[i].sum() for i, x in enumerate(gens_bus) if x == f))
            sup = gen_f + float(unserved[j].sum()) + float(np.clip(s, 0.0, None).sum()) + sum(ins.values())
            L.enter(k + "supply", sup)
            L.enter(k + "generation", gen_f)
            L.enter(k + "unserved", float(unserved[j].sum()))
            L.enter(k + "load", float(load[j].sum()))
            L.enter(k + "stores:discharging", float(np.clip(s, 0.0, None).sum()))
            L.enter(k + "stores:charging", float(-np.clip(s, None, 0.0).sum()))
            for c in self.fuel_links[f]:
                L.enter(k + "in:" + c, ins[c])
                L.enter(k + "out:" + c, outs[c])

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
        electricity, fuel and emissions by carrier (a plant user's own where it reports them, scaled with its water).

        A plant whose intake delivered only a share of its water is scaled by that share, its electricity, fuel and
        heat with its water, as any user's day is (the driver's ``_user_share``), through its own outputs: Basin
        Ledger computes no plant physics. What it didn't make for want of water is booked as
        ``grid:plant:<p>:water_short`` and is part of ``grid:not_made``, so the energy balance closes."""
        g = self._gen
        dispatched = g.sum(axis=1)
        electricity = dispatched.copy()
        fuel = self._fuel.sum(axis=1)       # the network's: see window
        not_made = 0.0
        own: dict[int, dict] = {}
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
            own[m.index] = {sp: e[f"emission:{sp}"] / 1000.0 for sp in m.emissions}   # kg to t
            # each hour's mean emission rate (kg s-1), scaled with its water as the day's total is (aermod.py)
            self.hourly_emission[m.name] = {sp: use.hourly[f"emission:{sp}"] * f for sp in m.emissions}
            if "available" in use.hourly:
                self.available[m.name] = use.hourly["available"].copy()
        L.enter("grid:not_made", not_made)
        emitted = {}
        for sp in self.species:   # t: fuel x the generator's rate, or a plant user's own
            x = fuel * self.rates.get(sp, np.zeros(len(fuel)))
            for i, o in own.items():
                if sp in o:
                    x[i] = o[sp]
            emitted[sp] = x
        carriers = np.array(self.carrier)
        for c in sorted(set(self.carrier)):
            sel = carriers == c
            L.enter(f"grid:electricity:{c}", float(electricity[sel].sum()))
            L.enter(f"grid:fuel:{c}", float(fuel[sel].sum()))
            L.enter(f"grid:rejected:{c}", float(fuel[sel].sum() - electricity[sel].sum()))
        for sp, c in self.air:
            L.enter(f"grid:{sp}:{c}", float(emitted[sp][carriers == c].sum()))
        self.by_generator["dispatched"].append(dispatched)
        self.by_generator["electricity"].append(electricity)
        self.by_generator["fuel"].append(fuel)
        for sp in self.species:
            self.by_generator[f"t_{sp}"].append(emitted[sp])
        self.day = d + 1

    def generator_emission(self, i: int, sp: str) -> np.ndarray:
        """Today's hourly emission rate of unit ``i`` that no plant user is mapped to, kg s-1: its fuel each hour (the
        network's dispatch over its efficiency, MWh) times its rate (t per MWh of fuel), so its 24 hours add to the
        tonnes ``close_day`` booked for it (aermod.py)."""
        if i in self.plant_of:
            raise ValueError(f"{self.units[i]!r} is plant user {self.plant_of[i].name}'s: its emissions are its own")
        return self._fuel[i] * float(self.rates.get(sp, np.zeros(len(self.units)))[i]) * 1000.0 / 3600.0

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
                **({"scheduled": {m.name: m.bus for m in self.scheduled},
                    "scheduled_MWh": {m.name: t.get(f"heat:{m.name}:electricity", 0.0) for m in self.scheduled}}
                   if self.scheduled else {}),
                "note": "day d's availability is the plants' own from day d - 1 (a one-day lag [A]); what a plant "
                        "couldn't make of its dispatch is booked as grid:not_made, never smoothed"}

    def write_generators(self, path: Path, dates: list[str]):
        """Each generator's day: its dispatch, the electricity made, fuel (thermal MWh and MMBtu) and what it emitted
        (tonnes, CO2 first and then each other species booked), for a study to route fuel to pipelines and supply
        basins and its air to a dispersion model."""
        gens = self.units
        others = [sp for sp in self.species if sp != "co2"]
        keys = ("dispatched", "electricity", "fuel", "t_co2", *(f"t_{sp}" for sp in others))
        with open(path, "w") as f:
            f.write("day,date,generator,carrier,bus,basin,plant_user,dispatched_MWh,electricity_MWh,fuel_MWh,"
                    "fuel_mmbtu,co2_t" + "".join(f",{sp}_t" for sp in others) + "\n")
            for d, (di, el, fu, *em) in enumerate(zip(*(self.by_generator[k] for k in keys))):
                for i, g in enumerate(gens):
                    plant = self.plant_of[i].name if i in self.plant_of else ""
                    f.write(f"{d},{dates[d]},{_csv(g)},{_csv(self.carrier[i])},{_csv(self.gen_bus[i])},"
                            f"{int(self.in_basin[i])},{_csv(plant)},{float(di[i])!r},{float(el[i])!r},"
                            f"{float(fu[i])!r},{float(fu[i]) * MMBTU_PER_MWH!r}"
                            + "".join(f",{float(x[i])!r}" for x in em) + "\n")

    def write_scheduled(self, path: Path, dates: list[str]):
        """Each scheduled plant's day: what its schedule asked, the electricity it made (netted at its bus), its fuel (thermal
        MWh and MMBtu) and its tonnes of each species."""
        species = sorted({sp for m in self.scheduled for sp in m.emissions})
        with open(path, "w") as f:
            f.write("day,date,plant_user,bus,asked_MWh,electricity_MWh,fuel_MWh,fuel_mmbtu"
                    + "".join(f",{sp}_t" for sp in species) + "\n")
            for m in self.scheduled:
                r = self.scheduled_days[m.name]
                for d in range(len(r["asked"])):
                    f.write(f"{d},{dates[d]},{_csv(m.name)},{_csv(m.bus)},{float(r['asked'][d])!r},"
                            f"{float(r['electricity'][d])!r},{float(r['fuel'][d])!r},"
                            f"{float(r['fuel'][d]) * MMBTU_PER_MWH!r}"
                            + "".join(f",{float(r[f't_{sp}'][d])!r}" if f"t_{sp}" in r else "," for sp in species)
                            + "\n")

    def state(self, folder: Path) -> dict:
        """The grid at the pause: the network's own state (pypsa-bmi's ``get_state``: the window count, storage state
        of charge, unit status and dispatch, its variables) to ``grid_network.json``, and the plants' dispatch so far,
        yesterday's availability and each generator's days to ``grid.npz``; the rest returned."""
        folder = Path(folder)
        (folder / "grid_network.json").write_text(self.bmi.get_state())
        arrays = {}
        for name, days in self.dispatch.items():
            arrays[f"dispatch|{name}"] = np.array(days, float).reshape(-1, 24)
        for name, a in self.available.items():
            arrays[f"available|{name}"] = a
        for k, rows in self.by_generator.items():
            arrays[f"by_generator|{k}"] = np.array(rows, float).reshape(-1, len(self.units))
        for name, days in self.scheduled_days.items():
            for k, rows in days.items():
                arrays[f"scheduled|{name}|{k}"] = np.array(rows, float)
        np.savez(folder / "grid.npz", **arrays)
        return {"hour": int(self.bmi.get_current_time()), "unserved_days": self.unserved_days}

    def load(self, saved: dict, restart: Path):
        """Set the grid back to the saved pause: the network through pypsa-bmi's ``set_state``, which refuses a state
        of another network or config, and the plants' days."""
        restart = Path(restart)
        self.bmi.set_state((restart / "grid_network.json").read_text())
        s = int(saved["hour"])
        if self.bmi.get_current_time() != s:
            raise ValueError(f"the saved grid is at hour {self.bmi.get_current_time():g}, its record at {s}")
        with np.load(restart / "grid.npz") as z:
            for f in z.files:
                kind, _, name = f.partition("|")
                if kind == "dispatch" and name in self.dispatch:
                    self.dispatch[name] = list(z[f])
                elif kind == "available":
                    self.available[name] = z[f].copy()
                elif kind == "by_generator":
                    self.by_generator[name] = list(z[f])
                elif kind == "scheduled":
                    plant, _, k = name.partition("|")
                    if plant in self.scheduled_days and k in self.scheduled_days[plant]:
                        self.scheduled_days[plant][k] = [float(x) for x in z[f]]
        self.unserved_days = list(saved.get("unserved_days", []))
        # a pause saved before a species was booked (an earlier Basin Ledger, or no rates for it): its days are the saved
        # fuel x the rate, exactly, unless a plant user reports the species itself, whose days weren't kept
        fuel = self.by_generator["fuel"]
        own = {sp for m in self.plants for sp in m.emissions}
        for sp in self.species:
            k = f"t_{sp}"
            if len(self.by_generator[k]) != len(fuel):
                if sp in own:
                    raise ValueError(f"the saved grid in {restart} has no {sp} for its generators' days, and plant "
                                     f"users report {sp} of their own: it was saved by an earlier Basin Ledger or "
                                     "without them; warm up again")
                self.by_generator[k] = [f * self.rates.get(sp, np.zeros(len(f))) for f in fuel]
        # a plant user the saved run didn't have (a scenario's campus, added after the warm-up) starts at the pause:
        # it dispatched nothing before
        for name, days in self.dispatch.items():
            if not days:
                self.dispatch[name] = [np.zeros(24) for _ in range(s // 24)]
        for name, days in self.scheduled_days.items():   # a scheduled plant the saved run didn't have starts at the pause
            for k, rows in days.items():
                if not rows:
                    days[k] = [0.0] * (s // 24)
        bad = sorted(name for name, days in self.dispatch.items() if len(days) * 24 != s)
        bad += sorted(name for name, days in self.scheduled_days.items()
                      if any(len(rows) * 24 != s for rows in days.values()))
        if bad:
            raise ValueError(f"plant users {bad} have a saved record that doesn't reach the pause in {restart}")

    def finalize(self):
        self.bmi.finalize()


def _csv(x: str) -> str:
    return f'"{x}"' if "," in x or '"' in x else x

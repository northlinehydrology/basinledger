"""AERMOD in the run, through aermod-bmi (docs/design/aermod-slot.md; waterledger design 0029, tier 3).

AERMOD takes where the plants' emissions go: each day, after the grid's day has booked what every plant emitted,
AERMOD steps the day's 24 hours on the plant users' and the mapped grid generators' hourly emissions. It gives the concentration at the receptors
(the fence line's maximum a rule can read the next day) and the deposition onto the basin. Air is not a water body,
so the slot runs beside any surface model; it needs a ``[grid]`` whose plant users report the species, or whose
generators have a rate for it.

The config::

    [aermod]
    input = "air/nox.inp"                      # the study's AERMOD input; the run takes a copy of its folder
    species = "nox"                            # the plant users' species it carries (water_user_<species>__...)
    sources = {ENG1 = "plant"}                 # every AERMOD source, to the plant user it emits for; or
                                               #   {user = "plant", share = 0.5}: a user's shares sum to 1; a
                                               #   scheduled plant's unit, {user = "diesels", unit = "G01"}: its
                                               #   share of the plant's emissions each hour (grid.py); or
                                               #   {generator = "Monroe 1", share = 1}: a grid generator's
    receptors = "air/receptors.csv"            # x, y (AERMOD's m), area_m2 in the basin, subbasin, fence (0 or 1)
    forcing = "forcing:campus"                 # the [forcing] place AERMOD's weather was made from: checked
    group = "ALL"                              # the source group read (default ALL)
    executable = "<aermod>"                    # optional: aermod-bmi's build otherwise

**The study builds AERMOD's input** (sources, stacks, receptors, groups, deposition options, and the surface and
profile files from its own weather through AERMET, ``aermod_bmi.aermet``); Basin Ledger adds nothing to it. Each
source is mapped to the plant user that emits for it, and every plant user reporting the species is mapped: nothing
is emitted silently. Stack exit temperature and velocity stay the input's [A]. A scheduled plant's units (emergency
diesels; schedule.py) each map to their own stack, every unit once: each hour a stack gets its unit's share, the unit's
MW over the MW of the units running on its input then, of that input's emissions (a fire pump's own part apart).

**Grid generators** (the on-site against off-site trade-off: a campus on grid power puts its air at the grid's
plants). A source may be a generator of ``[grid]``'s network that no plant user is mapped to: its emission each hour
is its fuel that hour (its dispatch over the network's efficiency) times its rate in ``[grid] emission_rates`` (t per
MWh of fuel) [A], the same arithmetic the grid books its tonnes with, so the hours add to the day. Which generators a
study carries (those within its domain, 50 km say) is the study's choice: the rest stay booked by the grid
(``grid:<species>:<carrier>``) and aren't dispersed. A generator with no rate for the species, or one a plant user is
mapped to (map the user), is refused.

**One weather.** AERMOD's hour h of a day is the hour ending at h on the run's clock (AERMET's local standard time is
the run's clock). The surface file's first record must be the run's first hour, and its temperature and precipitation
must be the ``forcing`` place's, hour by hour, to the surface file's precision.

**The air balance, every day** (kg of the species): ``air:<sp>:emitted``, what the sources were given, is paired with
what the grid booked for the mapped plants (``air:<sp>:booked``); ``air:<sp>:deposited``, each receptor's deposition
(g m-2 over the hour) times its area in the basin, also by subbasin; ``air:<sp>:leaving``, emitted less deposited.
AERMOD keeps no mass ledger, so leaving closes by construction; what is checked is that the basin never gets more
than was emitted (``air:<sp>:over``, held to zero). Each day's fence maximum is a series
(``conc:aermod:<sp>:fence``), and every hour's fence maximum and deposition go to ``aermod_hourly.csv``.
"""

from __future__ import annotations

import csv
import datetime as dt
import math
import shutil
from dataclasses import dataclass
from pathlib import Path

import numpy as np

CONC = "atmosphere_air_pollutant__mass_concentration"
# the hour's deposition per area (aermod-bmi 0.3.0's names): DEPOS, dry and wet together; or DDEP and WDEP
DEPOSITION = ("land_surface_pollutant__one-hour_time_integral_of_deposition_mass_flux",)
DRY_WET = ("land_surface_pollutant__one-hour_time_integral_of_dry_deposition_mass_flux",
           "land_surface_pollutant__one-hour_time_integral_of_wet_deposition_mass_flux")
EMISSION = "source_pollutant__emission_rate"
GENERATOR = "generator:"  # a source mapped to a grid generator (config.py), not a plant user
MATCH_M = 0.01           # a receptor in the table is AERMOD's within this, m
TEMPERATURE_K = 0.06     # AERMET writes temperature to 0.1 K (from the 0.01 C it is given)
PRECIPITATION_MM = 0.006 # and precipitation to 0.01 mm


@dataclass
class Receptor:
    index: int           # AERMOD's
    area_m2: float       # its area in the basin
    subbasin: str
    fence: bool


def read_receptors(path: Path, x: np.ndarray, y: np.ndarray) -> list[Receptor]:
    """The study's receptor table, each row matched to AERMOD's receptor at its x and y."""
    out, seen = [], set()
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    need = {"x", "y", "area_m2", "subbasin", "fence"}
    if not rows or not need <= set(rows[0]):
        raise ValueError(f"[aermod] receptors {path}: columns {', '.join(sorted(need))}, a row a receptor")
    for n, r in enumerate(rows, start=2):
        try:
            rx, ry, area = float(r["x"]), float(r["y"]), float(r["area_m2"] or 0.0)
        except ValueError as e:
            raise ValueError(f"[aermod] receptors {path}, line {n}: {e}") from None
        d = np.hypot(x - rx, y - ry)
        i = int(np.argmin(d)) if d.size else -1
        if i < 0 or d[i] > MATCH_M:
            raise ValueError(f"[aermod] receptors {path}, line {n}: no AERMOD receptor at ({rx}, {ry})")
        if i in seen:
            raise ValueError(f"[aermod] receptors {path}, line {n}: AERMOD's receptor {i} is listed twice")
        if area < 0:
            raise ValueError(f"[aermod] receptors {path}, line {n}: area_m2 is 0 or more")
        seen.add(i)
        out.append(Receptor(i, area, (r["subbasin"] or "").strip(), (r["fence"] or "0").strip() in ("1", "true")))
    return out


def check_weather(sfc: dict, start: dt.date, days: int, forcing, place: str) -> None:
    """The surface file is the run's: its first record the run's first hour (hour ending 1), and its temperature and
    precipitation the forcing place's, hour by hour (AERMOD's hour k ends where the forcing's row k starts + 1 h)."""
    n = 24 * days
    if len(sfc["year"]) < n:
        raise ValueError(f"[aermod] the surface file has {len(sfc['year'])} hours; the run's {days} days need {n}")
    first = (int(sfc["year"][0]), int(sfc["month"][0]), int(sfc["day"][0]), int(sfc["hour"][0]))
    year = first[0] if first[0] >= 100 else (1900 + first[0] if first[0] >= 50 else 2000 + first[0])
    if (year, *first[1:]) != (start.year, start.month, start.day, 1):
        raise ValueError(f"[aermod] the surface file starts {year}-{first[1]:02d}-{first[2]:02d} hour {first[3]}; the "
                         f"run's first hour is {start} hour 1 (AERMET's local standard time is the run's clock)")
    checked = []
    if "temperature" in forcing.columns:
        want = forcing.hours("temperature", start, days).ravel() + 273.15
        got = sfc["air_temperature"][:n]
        bad = np.flatnonzero(~(np.abs(got - want) <= TEMPERATURE_K))
        if bad.size:
            k = int(bad[0])
            raise ValueError(f"[aermod] the surface file's temperature isn't the forcing's ({place}): day {k // 24} "
                             f"hour {k % 24 + 1}, {got[k]:.2f} K against {want[k]:.2f} K ({bad.size} hours differ; "
                             "one forcing per study)")
        checked.append("temperature")
    if "precipitation" in forcing.columns:
        want = forcing.hours("precipitation", start, days).ravel()
        got = sfc["precipitation"][:n]
        bad = np.flatnonzero(~(np.abs(got - want) <= PRECIPITATION_MM))
        if bad.size:
            k = int(bad[0])
            raise ValueError(f"[aermod] the surface file's precipitation isn't the forcing's ({place}): day "
                             f"{k // 24} hour {k % 24 + 1}, {got[k]:.2f} mm against {want[k]:.2f} mm ({bad.size} "
                             "hours differ; one forcing per study)")
        checked.append("precipitation")
    if not checked:
        raise ValueError(f"[aermod] forcing {place} has no temperature or precipitation to check AERMOD's weather "
                         "against")


class AermodSlot:
    """AERMOD's day in the run: the plants' hourly emissions in, 24 hours stepped, the air booked."""

    def __init__(self, cfg: dict, start: dt.date, days: int, folder: Path, grid, hourly, ledger):
        from aermod_bmi import AermodBmi
        from aermod_bmi.aermet import read_sfc
        from aermod_bmi.inp import surface_file

        self.cfg, self.start, self.days, self.grid = cfg, start, days, grid
        self.sp = cfg["species"]
        if grid is None:
            raise ValueError("[aermod] takes the plants' emissions from [grid]; the run has no grid")
        src = Path(cfg["input"])
        root = folder / "aermod"
        copy = root / "case"
        if root.exists():
            shutil.rmtree(root)
        shutil.copytree(src.parent, copy)
        inp = copy / src.name

        # one weather: the surface file against the run's forcing
        place = cfg["forcing"][len("forcing:"):]
        check_weather(read_sfc(surface_file(inp)), start, days, hourly(place), place)

        toml = root / "aermod.toml"
        toml.write_text(f'input = "{inp}"\nrun_dir = "{copy}"\n'
                        + (f'executable = "{cfg["executable"]}"\n' if cfg.get("executable") else ""))
        self.bmi = b = AermodBmi()
        b.initialize(str(toml))
        if b.get_end_time() < 24 * days:
            raise ValueError(f"[aermod] AERMOD's run is {b.get_end_time():g} hours; the run's {days} days need "
                             f"{24 * days}")

        # the plant users (and scheduled plants) that report the species, the grid generators mapped, and AERMOD's
        # sources for them
        plants = {m.name: m for m in grid.plants + getattr(grid, "scheduled", [])}
        scheduled = {m.name for m in getattr(grid, "scheduled", [])}
        emitting = sorted(n for n, m in plants.items() if self.sp in m.emissions)
        generators = sorted({u for u, _ in cfg["sources"].values() if u.startswith(GENERATOR)})
        if not emitting and not generators:
            raise ValueError(f"[aermod] species {self.sp!r}: no plant user in [grid] reports it "
                             f"(water_user_<species>__emission_rate), and no grid generator is mapped")
        self.generators: dict[str, int] = {}   # "generator:<name>" -> the grid's unit index
        rate = grid.rates.get(self.sp, np.zeros(len(grid.units)))
        for key in generators:
            g = key[len(GENERATOR):]
            if g not in grid.units:
                raise ValueError(f"[aermod] {g!r} isn't a generator of [grid]'s network (or a plant link)")
            i = grid.units.index(g)
            if i in grid.plant_of:
                raise ValueError(f"[aermod] generator {g!r} is plant user {grid.plant_of[i].name}'s: map the user, "
                                 "whose emissions are its own")
            if not rate[i] > 0:
                raise ValueError(f"[aermod] generator {g!r} has no rate for {self.sp!r} ([grid] emission_rates, by "
                                 "generator or carrier)")
            self.generators[key] = i
        names = b.source_names
        unknown = sorted(set(cfg["sources"]) - set(names))
        if unknown:
            raise ValueError(f"[aermod] sources {unknown} aren't AERMOD's (its sources: {names})")
        unmapped = sorted(set(names) - set(cfg["sources"]))
        if unmapped:
            raise ValueError(f"[aermod] AERMOD's sources {unmapped} aren't mapped to a plant user or grid generator "
                             "(nothing emitted silently)")
        self.sources: list[tuple[int, str, float]] = []   # (AERMOD's index, plant user, share)
        self.unit_sources: list[tuple[int, str, str]] = []   # (AERMOD's index, scheduled plant, unit)
        shares: dict[str, float] = {}
        units: dict[str, list[str]] = {}
        for s, (user, share) in cfg["sources"].items():
            if user in self.generators:
                self.sources.append((b.get_source_index(s), user, share))
                shares[user] = shares.get(user, 0.0) + share
                continue
            if user not in plants:
                raise ValueError(f"[aermod] source {s!r}: {user!r} isn't a plant user of [grid] "
                                 f"(plant users: {sorted(plants)})")
            if self.sp not in plants[user].emissions:
                raise ValueError(f"[aermod] source {s!r}: plant user {user!r} doesn't report {self.sp!r}")
            if isinstance(share, str):   # a scheduled plant's unit
                if user not in scheduled:
                    raise ValueError(f"[aermod] source {s!r}: {user!r} isn't a scheduled plant, so it has no units; "
                                     "map it by share")
                if share not in plants[user].schedule.units:
                    raise ValueError(f"[aermod] source {s!r}: {share!r} isn't a unit of {user!r}'s schedule "
                                     f"({sorted(plants[user].schedule.units)})")
                self.unit_sources.append((b.get_source_index(s), user, share))
                units.setdefault(user, []).append(share)
                continue
            self.sources.append((b.get_source_index(s), user, share))
            shares[user] = shares.get(user, 0.0) + share
        both = sorted(set(units) & set(shares))
        if both:
            raise ValueError(f"[aermod] {both}: map a scheduled plant's sources by unit or by share, not both")
        for user, got in units.items():
            twice = sorted({x for x in got if got.count(x) > 1})
            missing = sorted(set(plants[user].schedule.units) - set(got))
            if twice or missing:
                raise ValueError(f"[aermod] scheduled plant {user!r}: every unit has one stack (units with none: "
                                 f"{missing}; with more than one: {twice})")
        left = sorted(set(emitting) - set(shares) - set(units))
        if left:
            raise ValueError(f"[aermod] plant users {left} report {self.sp!r} and have no AERMOD source (nothing "
                             "emitted silently)")
        off = {u: v for u, v in shares.items() if not math.isclose(v, 1.0, rel_tol=0, abs_tol=1e-9)}
        if off:
            raise ValueError(f"[aermod] each plant user's or generator's sources share all its emissions: shares sum "
                             f"to {off}")
        self.users = sorted(set(shares) | set(units))
        self.unit_users = sorted(units)
        label = b.get_var_units(EMISSION)
        if label != "g s-1":
            raise ValueError(f"[aermod] AERMOD's emission units are {label!r}; the slot gives g s-1 (no EMISUNIT, "
                             "point and volume sources)")

        # what it reads: the group's concentration and deposition
        group = cfg.get("group", "ALL")
        outs = b.get_output_var_names()
        self.conc = f"{CONC}:{group}"
        if self.conc not in outs:
            raise ValueError(f"[aermod] AERMOD gives no {self.conc} (CONC and source group {group!r}; its groups: "
                             f"{b.groups})")
        self.deposition = [f"{v}:{group}" for v in DEPOSITION if f"{v}:{group}" in outs] or \
                          [f"{v}:{group}" for v in DRY_WET if f"{v}:{group}" in outs]
        for v in self.deposition:
            if b.get_var_units(v) != "g m-2":
                raise ValueError(f"[aermod] {v} is in {b.get_var_units(v)!r}; the slot reads g m-2 over the hour "
                                 "(no DEPOUNIT)")
        n = b.get_grid_size(0)
        x, y = b.get_grid_x(0, np.empty(n)), b.get_grid_y(0, np.empty(n))
        self.receptors = read_receptors(Path(cfg["receptors"]), x, y)
        self.fence = np.array([r.index for r in self.receptors if r.fence], int)
        if not self.fence.size:
            raise ValueError("[aermod] receptors: no fence receptor (fence = 1), so no concentration to read")
        self.area = np.zeros(n)
        for r in self.receptors:
            self.area[r.index] = r.area_m2
        self.subbasins = sorted({r.subbasin for r in self.receptors if r.subbasin and r.area_m2 > 0})
        self.by_subbasin = {s: np.array([r.index for r in self.receptors if r.subbasin == s], int)
                            for s in self.subbasins}
        self.fence_max: float = math.nan     # yesterday's fence maximum, for the rules
        self.hourly_rows: list[tuple] = []
        self.ledger = ledger

    def declare(self, L):
        k = f"air:{self.sp}:"
        L.pair(k + "emitted", k + "booked", rtol=1e-9)
        L.zero(k + "over", atol=0.0)

    def day(self, L, d: int) -> None:
        """AERMOD's 24 hours of day ``d``, on the plants' hourly emissions the grid kept for today."""
        b, k = self.bmi, f"air:{self.sp}:"
        hours = {u: self.grid.generator_emission(self.generators[u], self.sp) if u in self.generators
                 else self.grid.hourly_emission[u][self.sp] for u in self.users}   # kg s-1 by hour
        for u in self.unit_users:   # a unit's share of a scheduled plant's emissions is known only if it made what was asked
            if L.today(f"grid:scheduled:{u}:not_made") > 0:
                raise RuntimeError(f"day {d}: scheduled plant {u!r} couldn't make all its schedule asked, so its units' "
                                   "shares of its emissions aren't known; its schedule asks more of a unit than its "
                                   "component's rating")
        unit = {u: self.grid.unit_emission[u] for u in self.unit_users}
        rates = np.zeros(b.get_grid_size(1))
        n = b.get_grid_size(0)
        emitted = deposited = 0.0
        sub = dict.fromkeys(self.subbasins, 0.0)
        peak = -math.inf
        dep = np.zeros(n)
        for h in range(24):
            rates[:] = 0.0
            for i, u, share in self.sources:
                rates[i] += hours[u][h] * share * 1000.0     # g s-1
            for i, u, x in self.unit_sources:
                rates[i] += unit[u][x][self.sp][h] * 1000.0
            b.set_value(EMISSION, rates)
            b.update()
            e = float(rates.sum()) * 3600.0 / 1000.0          # kg over the hour
            dep[:] = 0.0
            for v in self.deposition:
                dep += np.nan_to_num(b.get_value(v, np.empty(n)))
            g = dep * self.area                               # g over the hour, on each receptor's area in the basin
            hour_dep = float(g.sum()) / 1000.0
            for s, idx in self.by_subbasin.items():
                sub[s] += float(g[idx].sum()) / 1000.0
            c = b.get_value(self.conc, np.empty(n))
            fmax = float(np.nanmax(c[self.fence]))
            peak = max(peak, fmax)
            emitted += e
            deposited += hour_dep
            self.hourly_rows.append((d, h + 1, e, hour_dep, fmax))
        booked = 0.0
        for u in self.users:   # what the grid booked for the plant, scheduled plant or generator today, t to kg
            booked += (float(self.grid.by_generator[f"t_{self.sp}"][-1][self.generators[u]]) if u in self.generators
                       else self.grid.booked(u, self.sp)) * 1000.0
        L.enter(k + "emitted", emitted)
        L.enter(k + "booked", booked)
        L.enter(k + "deposited", deposited)
        for s, v in sub.items():
            L.enter(k + f"deposited:{s}", v)
        L.enter(k + "leaving", emitted - deposited)
        L.enter(k + "over", max(deposited - emitted, 0.0))
        self.fence_max = peak

    def write_hourly(self, path: Path, dates: list[str]):
        units = self.bmi.get_var_units(self.conc)
        with open(path, "w") as f:
            f.write(f"day,date,hour,emitted_kg,deposited_kg,fence_max_{units.replace(' ', '_')}\n")
            for d, h, e, dep, c in self.hourly_rows:
                f.write(f"{d},{dates[d]},{h},{e!r},{dep!r},{c!r}\n")

    def finalize(self):
        """AERMOD's tables once its run has ended; stopped where the run ends before AERMOD's last hour."""
        from aermod_bmi.exchange import ExchangeError

        if getattr(self, "bmi", None) is not None:
            b, self.bmi = self.bmi, None
            if b.ended:
                b.finalize()
                return
            try:
                b.finalize()
            except ExchangeError:   # stopped before its last hour: it writes no tables, and says so by its code
                pass

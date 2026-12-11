"""Feedback rules: decisions made at the pause between days, from the models' state, applied to the coming day.

A rule reads the state at the end of yesterday (SWAT+ channel flow, MODFLOW 6 heads) and returns controls for a user's
coming day: ``limit`` (a cap on withdrawal, m3 s-1) and ``dry_mode`` (1 = run without evaporative cooling). The user
component must take that control as an input (``users.CONTROLS``); otherwise the rule is refused when the run starts.

Built-in rules (``[[rules]]`` in an example's config):

    kind = "curtailment"      user, channel, threshold (m3 s-1), limit (m3 s-1, default 0)
                              cap the user's withdrawal the day after its channel's flow was below the threshold
    kind = "dry_mode"         user, channel, threshold (m3 s-1)
                              run the user dry the day after the flow was below the threshold
    kind = "drawdown_limit"   user, cell [layer, row, col] or [layer, icell2d] (DISV), head_min (m),
                              limit (m3 s-1, default 0)
                              cap the user's withdrawal the day after the head in that cell was below head_min
    kind = "temperature_dry_mode"     user, channel, above (C)
                              run the user dry the day after the channel's outflow was warmer than ``above``
    kind = "temperature_curtailment"  user, channel, above (C), limit (m3 s-1, default 0)
                              cap the user's withdrawal the day after the channel's outflow was warmer than ``above``

The temperature rules read the reach heat balance computed during the run (temperature.Stepper), so they need
``[outputs] temperature = true``; a study's own rule reads it with ``state.temperature(channel, rule)``.

Operating rules (docs/design.md, "Operating rules for systems and reservoirs"); a transfer's rate is 0 on a day no
rule sets it, and a reservoir's pool is its normal volume (``pool`` m3, or SWAT+'s principal spillway volume):

    kind = "pumped_storage"   transfer, channel, above (m3 s-1), reservoir, below (share of the pool, default 1),
                              pool (m3, optional)
                              pump the river's flow above ``above`` into the reservoir while it is below
                              ``below`` x pool: the least of the transfer's capacity, the flow above the threshold and
                              the room to the target over a day
    kind = "release"          transfer, channel, below (m3 s-1), reservoir and keep (share of the pool, optional),
                              pool (optional)
                              release the channel's deficit below ``below``: the least of the capacity, the deficit and
                              what the reservoir holds above ``keep`` x pool over a day; or, with support = a flow_by
                              rule's name (and margin, a share, default 0) in place of channel and below, the
                              supported intake's minimum and wanted draw over its natural flow, times 1 + margin
                              (docs/design/flow-by-and-storage.md, part 3)
    kind = "flow_by"          routes = [{route}, {route, minimum}, ...] (SWAT+ places of use on one channel, the senior
                              first), minimum (m3 s-1: a number, 12 monthly values or {share, of}), forecast
                              ("recession" or "persistence"), variances = [{from, to, minimum}] (optional)
                              (docs/design/flow-by-and-storage.md, part 1) each route takes only the flow above its
                              minimum, forecast for the day from the flow above the intake, less what the routes before
                              it are expected to take; a limit on whatever draws through the route
    kind = "restriction"      utility, stages = [{when = {channel, below} or {reservoir, below (share)}, cut =
                              {class = share}}, ...]
                              cut the system's customer classes by the last stage whose trigger held yesterday
    kind = "lake_level"       transfer, lake (a [[lakes]] reservoir), on_below (m), off_above (m, default
                              on_below), rate (m3 s-1, default the transfer's capacity), season = ["MM-DD", "MM-DD"]
                              (optional), vetoes = [{channel, below}, ...] (optional)
                              (design 0028, B6) hold a lake's level: run the transfer (a well into the lake, B9) once
                              its stage falls below on_below, until it is back at off_above (a band, kept between
                              days), in the season, and not the day after any veto's channel was below its flow

An air rule, with ``[aermod]`` (coupling/aermod.py; docs/design/aermod-slot.md, decision 5):

    kind = "air_quality"      plant (a [grid] plant user), above (AERMOD's concentration units, ug m-3 by default),
                              cap (share of its capacity, 0 to 1, default 0)
                              hold the plant's availability at or below ``cap`` the day after any hour's concentration
                              at the fence was above ``above``; the grid dispatches around it, and the water the plant
                              would have drawn follows its generation

``pumped_storage``, ``release`` and ``flow_by`` read the flow above an intake (``state.above``): yesterday's outflow
plus what that day's places of use took from the channel, so a pump doesn't see its own draw as less river.

A study can add its own: ``kind = "rules:my_rule"`` names a function in the example folder,
``my_rule(state, **settings) -> {user: {control: value}}``.

When several rules give the same user the same control, the strictest wins: the smallest limit, and dry if any says
dry; the smallest rate for a transfer (``transfer:<name>``), the largest cut for a system's class
(``utility:<name>``, control ``cut:<class>``). Every rule's decision is entered in the ledger (``rule:<name>:active``, 1 or 0) so a run shows when it acted.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class State:
    """What a rule may read at the pause before day ``day``: yesterday's results."""

    day: int
    flows: dict[str, float]                 # channel -> outflow, m3 s-1, yesterday
    head_at: object                         # cell (layer, row, col or layer, icell2d) -> head, m, after yesterday
    memory: dict = field(default_factory=dict)  # a rule's own memory between days (saved with restarts)
    volumes: dict[str, float] = field(default_factory=dict)  # reservoir -> volume, m3, at the end of yesterday
    pools: dict[str, float] = field(default_factory=dict)    # reservoir -> normal pool, m3 (principal spillway)
    capacities: dict[str, float] = field(default_factory=dict)  # transfer -> its capacity, m3 s-1
    sites: dict[str, float] = field(default_factory=dict)  # "<site>:outfall:<o>", ":flooding" (m3 yesterday),
    #                                                         ":storage:<unit>" (depth, m, at the end of yesterday)
    temperatures: dict[str, float] | None = None  # channel -> outflow temperature, C, yesterday (temperature.Stepper);
    #                                               None when the run doesn't compute stream temperature
    stages: dict[str, float] = field(default_factory=dict)  # a [[lakes]] reservoir -> its stage, m, at the end of
    #                                                         yesterday (LAK's curve at SWAT+'s volume; B6)
    soil_at: object = None  # (hru, what, layer) -> an HRU's soil at the end of yesterday (B6): what "water" (m above
    #                         the wilting point, the profile), "field_capacity" (m, the same) or "temperature" (C,
    #                         the layer's, from 1 at the top); None without SWAT+
    date: object = None     # the coming day's date
    air: dict[str, float] = field(default_factory=dict)  # "<species>:fence" -> yesterday's highest hourly
    #                                                       concentration at the fence ([aermod]); empty without it
    flow_above: dict[str, float] = field(default_factory=dict)  # channel -> yesterday's outflow plus what its places
    #                                                             of use took that day, m3 s-1 (the flow above them)
    sent: dict[str, float] = field(default_factory=dict)     # transfer -> m3 it put into ``to`` yesterday
    sending: dict[str, float] = field(default_factory=dict)  # transfer -> m3 it puts into ``to`` today (filled once
    #                                                          the rules other than flow_by have decided)
    wanted: dict[str, float] = field(default_factory=dict)   # "<flow_by>:<route>" -> what the route's party asked
    #                                                          yesterday before the cap, m3 s-1
    flowby: dict[str, dict] = field(default_factory=dict)    # flow_by -> {minimum (today), wanted (its senior route,
    #                                                          yesterday), natural (yesterday)}, m3 s-1, for support
    notes: dict[str, dict] = field(default_factory=dict)     # what a flow_by decided today, for the ledger

    def fence(self, species: str, rule: str) -> float:
        """Yesterday's highest hourly concentration of a species at the fence ([aermod]); NaN before the first day."""
        k = f"{species}:fence"
        if k not in self.air:
            raise KeyError(f"{rule}: reads AERMOD's fence concentration of {species!r}, and the run has "
                           + (f"[aermod] for {sorted(x.split(':')[0] for x in self.air)}" if self.air else "no [aermod]"))
        return self.air[k]

    def above(self, channel: str, rule: str) -> float:
        """The flow above the channel's intakes yesterday, m3 s-1: its outflow and what its places of use took."""
        if channel not in self.flow_above:
            raise KeyError(f"{rule}: channel {channel!r} not in SWAT+")
        return self.flow_above[channel]

    def flow(self, channel: str, rule: str) -> float:
        if channel not in self.flows:
            raise KeyError(f"{rule}: channel {channel!r} not in SWAT+")
        return self.flows[channel]

    def temperature(self, channel: str, rule: str) -> float:
        """A channel's outflow temperature yesterday, C, from the reach heat balance during the run."""
        if self.temperatures is None:
            raise KeyError(f"{rule}: reads reach temperature, which the run computes only with [outputs] "
                           "temperature = true")
        if channel not in self.temperatures:
            if self.day == 0:
                raise KeyError(f"{rule}: no reach temperature before the first day")
            raise KeyError(f"{rule}: channel {channel!r} not in SWAT+")
        return self.temperatures[channel]

    def site(self, key: str, rule: str) -> float:
        """A SWMM site's state at the end of yesterday: ``"<site>:outfall:<o>"`` and ``"<site>:flooding"`` (m3 over
        the day), ``"<site>:storage:<unit>"`` (depth, m)."""
        if key not in self.sites:
            raise KeyError(f"{rule}: no site state {key!r} (the sites have {sorted(self.sites)})")
        return self.sites[key]

    def stage(self, lake: str, rule: str) -> float:
        """A coupled lake's stage at the end of yesterday, m (B6)."""
        if lake not in self.stages:
            raise KeyError(f"{rule}: no lake {lake!r} ([[lakes]] reservoirs: {sorted(self.stages)})")
        return self.stages[lake]

    def soil_water(self, hru: str, rule: str) -> float:
        """An HRU's soil water above the wilting point at the end of yesterday, m, the whole profile (B6)."""
        return self._soil(hru, "water", 1, rule)

    def soil_temperature(self, hru: str, rule: str, layer: int = 1) -> float:
        """An HRU soil layer's temperature at the end of yesterday, C, layer 1 the top (B6)."""
        return self._soil(hru, "temperature", layer, rule)

    def _soil(self, hru, what, layer, rule):
        if self.soil_at is None:
            raise KeyError(f"{rule}: reads an HRU's soil, and the run has no SWAT+")
        return self.soil_at(hru, what, layer)

    def volume(self, reservoir: str, rule: str) -> float:
        if reservoir not in self.volumes:
            raise KeyError(f"{rule}: reservoir {reservoir!r} not in SWAT+")
        return self.volumes[reservoir]

    def pool(self, reservoir: str, given: float | None) -> float:
        return float(given) if given is not None else self.pools[reservoir]


def curtailment(state: State, *, user: str, channel: str, threshold: float, limit: float = 0.0):
    q = state.flows.get(channel)
    if q is None:
        raise KeyError(f"curtailment: channel {channel!r} not in SWAT+")
    return {user: {"limit": float(limit)}} if (state.day > 0 and q < threshold) else {}


def dry_mode(state: State, *, user: str, channel: str, threshold: float):
    q = state.flows.get(channel)
    if q is None:
        raise KeyError(f"dry_mode: channel {channel!r} not in SWAT+")
    return {user: {"dry_mode": 1.0}} if (state.day > 0 and q < threshold) else {}


def drawdown_limit(state: State, *, user: str, cell, head_min: float, limit: float = 0.0):
    if state.day == 0:
        return {}
    h = state.head_at(tuple(cell))
    return {user: {"limit": float(limit)}} if h < head_min else {}


def temperature_dry_mode(state: State, *, user: str, channel: str, above: float):
    if state.day == 0:
        return {}
    return {user: {"dry_mode": 1.0}} if state.temperature(channel, "temperature_dry_mode") > above else {}


def temperature_curtailment(state: State, *, user: str, channel: str, above: float, limit: float = 0.0):
    if state.day == 0:
        return {}
    t = state.temperature(channel, "temperature_curtailment")
    return {user: {"limit": float(limit)}} if t > above else {}


DAY = 86400.0


def pumped_storage(state: State, *, transfer: str, channel: str, above: float, reservoir: str,
                   below: float = 1.0, pool: float | None = None):
    if state.day == 0:
        return {}
    q = state.above(channel, "pumped_storage")
    room = below * state.pool(reservoir, pool) - state.volume(reservoir, "pumped_storage")
    rate = min(state.capacities[transfer], q - above, room / DAY)
    return {f"transfer:{transfer}": {"rate": rate if rate > 0 else 0.0}}


def release(state: State, *, transfer: str, channel: str | None = None, below: float | None = None,
            reservoir: str | None = None, keep: float = 0.0, pool: float | None = None, support: str | None = None,
            margin: float = 0.0):
    if state.day == 0:
        return {}
    if support is not None:  # the supported intake's minimum and wanted draw over its natural flow (part 3)
        v = state.flowby[support]
        need = (1.0 + margin) * max(v["minimum"] + v["wanted"] - v["natural"], 0.0)
        rate = min(state.capacities[transfer], need)
    else:
        rate = min(state.capacities[transfer], below - state.above(channel, "release"))
    if reservoir is not None:
        rate = min(rate, (state.volume(reservoir, "release") - keep * state.pool(reservoir, pool)) / DAY)
    return {f"transfer:{transfer}": {"rate": rate if rate > 0 else 0.0}}


def _day(x):
    import datetime as _dt
    return x if isinstance(x, _dt.date) else _dt.date.fromisoformat(str(x))


def minimum_on(minimum, date, variances=None) -> float:
    """A flow-by's minimum on a date, m3 s-1: a variance's whose dates hold it (both days in), else the minimum's (a
    number, 12 monthly values, or {share, of}: a share of a stated mean annual flow)."""
    for v in variances or ():
        if date is not None and _day(v["from"]) <= date <= _day(v["to"]):
            return float(v["minimum"])
    if isinstance(minimum, dict):
        return float(minimum["share"]) * float(minimum["of"])
    if isinstance(minimum, list):
        return float(minimum[date.month - 1])
    return float(minimum)


def flow_by(state: State, *, routes: list, minimum, channel: str, name: str, forecast: str = "recession",
            variances: list | None = None, supported_by: tuple = ()):
    """Each route's allowance for the day (docs/design/flow-by-and-storage.md, part 1). The natural flow above the
    intake yesterday is its flow above less what supporting releases put into the river that day; today's is
    forecast from it (``recession``: on at yesterday's rate of fall, never rising; ``persistence``: as yesterday),
    and today's supporting releases added. Route i may take that less its minimum (the rule's, or its own if higher)
    less what the routes before it are expected to take (the least of their allowance and what they asked
    yesterday). ``channel``, ``name`` and ``supported_by`` are set by the driver."""
    if state.day == 0:
        return {}
    natural = state.above(channel, name) - sum(state.sent.get(t, 0.0) for t in supported_by) / DAY
    key = f"flow_by:{name}"
    before = state.memory.get(key, {}).get("natural")
    f = max(natural, 0.0)
    if forecast == "recession" and before is not None and before > 0 and natural > 0:
        f = natural * min(natural / before, 1.0)
    state.memory[key] = {"natural": natural}
    released = sum(state.sending.get(t, 0.0) for t in supported_by) / DAY
    total = f + released
    m0 = minimum_on(minimum, state.date, variances)
    out, allowance, taken = {}, {}, 0.0
    for r in routes:
        m = max(m0, float(r.get("minimum", m0)))
        a = max(total - m - taken, 0.0)
        allowance[r["route"]] = a
        w = state.wanted.get(f"{name}:{r['route']}")
        taken += a if w is None else min(a, w)
        out[f"route:{r['route']}"] = {"limit": a}
    state.notes[name] = {"natural": natural, "forecast": f, "released": released, "minimum": m0,
                         "allowance": allowance}
    return out


def _triggered(state: State, when: dict, where: str) -> bool:
    if set(when) == {"channel", "below"}:
        return state.flow(when["channel"], where) < when["below"]
    if set(when) - {"reservoir", "below", "pool"} or not {"reservoir", "below"} <= set(when):
        raise ValueError(f"{where}: a stage's when is {{channel, below}} (m3 s-1) or {{reservoir, below}} (a share of "
                         f"its pool, which pool = m3 may give); got {when!r}")
    return state.volume(when["reservoir"], where) < when["below"] * state.pool(when["reservoir"], when.get("pool"))


def restriction(state: State, *, utility: str, stages: list):
    if state.day == 0:
        return {}
    cut = None
    for i, s in enumerate(stages, 1):
        if _triggered(state, s["when"], f"restriction on {utility}, stage {i}"):
            cut = s["cut"]
    return {f"utility:{utility}": {f"cut:{c}": float(v) for c, v in cut.items()}} if cut else {}


def _in_season(date, season) -> bool:
    """A date in a season ["MM-DD", "MM-DD"], both days in; a season may run over the new year."""
    if season is None or date is None:
        return True
    md = f"{date.month:02d}-{date.day:02d}"
    a, b = season
    return a <= md <= b if a <= b else (md >= a or md <= b)


def lake_level(state: State, *, transfer: str, lake: str, on_below: float, off_above: float | None = None,
               rate: float | None = None, season: list | None = None, vetoes: list | None = None):
    if state.day == 0:
        return {}
    key = f"lake_level:{transfer}:{lake}"
    off = on_below if off_above is None else off_above
    h = state.stage(lake, "lake_level")
    on = state.memory.get(key, False)
    on = h < off if on else h < on_below  # the band: on below on_below, off again at off_above
    state.memory[key] = on
    run = on and _in_season(state.date, season) and not any(
        state.flow(v["channel"], "lake_level") < v["below"] for v in (vetoes or ()))
    cap = state.capacities[transfer]
    return {f"transfer:{transfer}": {"rate": min(cap, cap if rate is None else float(rate)) if run else 0.0}}


def air_quality(state: State, *, plant: str, species: str, above: float, cap: float = 0.0):
    c = state.fence(species, "air_quality")
    return {f"plant:{plant}": {"cap": float(cap)}} if (state.day > 0 and c > above) else {}


BUILT_IN = {"curtailment": curtailment, "dry_mode": dry_mode, "drawdown_limit": drawdown_limit,
            "temperature_dry_mode": temperature_dry_mode, "temperature_curtailment": temperature_curtailment,
            "pumped_storage": pumped_storage, "release": release, "restriction": restriction,
            "lake_level": lake_level, "air_quality": air_quality, "flow_by": flow_by}
READS_TEMPERATURE = {"temperature_dry_mode", "temperature_curtailment"}  # need the reach heat balance in the run
TARGET = {"pumped_storage": "transfer", "release": "transfer", "restriction": "utility",  # what else a rule acts on
          "lake_level": "transfer", "air_quality": "plant", "flow_by": "route"}
FORECASTS = ("recession", "persistence")


def _check_minimum(m, where: str, what: str = "minimum"):
    ok = (isinstance(m, (int, float)) and not isinstance(m, bool) and m >= 0) or (
        isinstance(m, list) and len(m) == 12 and all(isinstance(x, (int, float)) and x >= 0 for x in m)) or (
        isinstance(m, dict) and set(m) == {"share", "of"} and all(
            isinstance(m[k], (int, float)) and m[k] >= 0 for k in m))
    if not ok:
        raise ValueError(f"{where}: {what} is m3 s-1 (a number 0 or more), 12 monthly values, or {{share, of}} (a "
                         f"share of a stated mean annual flow, m3 s-1); got {m!r}")


def check(kind: str, settings: dict, where: str):
    """An operating rule's settings, at the start."""
    if kind == "flow_by":
        known = {"routes", "minimum", "forecast", "variances"}
        if not {"routes", "minimum"} <= set(settings) or set(settings) - known:
            raise ValueError(f"{where}: flow_by takes routes and minimum, and may have forecast and variances; got "
                             f"{sorted(settings)}")
        _check_minimum(settings["minimum"], where)
        routes = settings["routes"]
        if not isinstance(routes, list) or not routes or not all(
                isinstance(r, dict) and "route" in r and set(r) <= {"route", "minimum"} for r in routes):
            raise ValueError(f"{where}: routes is a list of {{route}} or {{route, minimum}}, the senior first; got "
                             f"{routes!r}")
        for r in routes:
            if not str(r["route"]).startswith("swat:place_of_use:"):
                raise ValueError(f"{where}: {r['route']!r}: a flow-by is on SWAT+ places of use (swat:place_of_use:)")
            if "minimum" in r and (isinstance(r["minimum"], bool) or not isinstance(r["minimum"], (int, float))
                                   or r["minimum"] < 0):
                raise ValueError(f"{where}: route {r['route']}'s own minimum is m3 s-1, 0 or more; got "
                                 f"{r['minimum']!r}")
        if len({r["route"] for r in routes}) != len(routes):
            raise ValueError(f"{where}: a route listed twice")
        if settings.get("forecast", "recession") not in FORECASTS:
            raise ValueError(f"{where}: forecast is {' or '.join(FORECASTS)}; got {settings['forecast']!r}")
        for v in settings.get("variances", []):
            if not isinstance(v, dict) or set(v) != {"from", "to", "minimum"}:
                raise ValueError(f"{where}: a variance is {{from, to, minimum}}; got {v!r}")
            try:
                a, b = _day(v["from"]), _day(v["to"])
            except ValueError as e:
                raise ValueError(f"{where}: a variance's from and to are dates; got {v!r}") from e
            if b < a:
                raise ValueError(f"{where}: a variance ends ({b}) before it starts ({a})")
            if isinstance(v["minimum"], bool) or not isinstance(v["minimum"], (int, float)) or v["minimum"] < 0:
                raise ValueError(f"{where}: a variance's minimum is m3 s-1, 0 or more; got {v['minimum']!r}")
    if kind == "release":
        known = {"transfer", "channel", "below", "reservoir", "keep", "pool", "support", "margin"}
        if set(settings) - known:
            raise ValueError(f"{where}: release takes {sorted(known)}; got {sorted(settings)}")
        if "support" in settings:
            if "channel" in settings or "below" in settings:
                raise ValueError(f"{where}: a release with support sizes itself to the flow_by it supports; it takes "
                                 "no channel or below")
            m = settings.get("margin", 0.0)
            if isinstance(m, bool) or not isinstance(m, (int, float)) or m < 0:
                raise ValueError(f"{where}: margin is a share, 0 or more; got {m!r}")
        elif not {"channel", "below"} <= set(settings) or "margin" in settings:
            raise ValueError(f"{where}: release takes channel and below, or support (and margin)")
    if kind == "lake_level":
        known = {"transfer", "lake", "on_below", "off_above", "rate", "season", "vetoes"}
        if not {"transfer", "lake", "on_below"} <= set(settings) or set(settings) - known:
            raise ValueError(f"{where}: lake_level takes transfer, lake and on_below, and may have off_above, rate, "
                             f"season and vetoes; got {sorted(settings)}")
        off = settings.get("off_above", settings["on_below"])
        if not isinstance(off, (int, float)) or off < settings["on_below"]:
            raise ValueError(f"{where}: off_above ({off}) is at or above on_below ({settings['on_below']})")
        s = settings.get("season")
        if s is not None and (not isinstance(s, list) or len(s) != 2 or not all(
                isinstance(x, str) and len(x) == 5 and x[2] == "-" for x in s)):
            raise ValueError(f"{where}: season is [\"MM-DD\", \"MM-DD\"]; got {s!r}")
        for v in settings.get("vetoes", []):
            if not isinstance(v, dict) or set(v) != {"channel", "below"}:
                raise ValueError(f"{where}: a veto is {{channel, below}} (m3 s-1); got {v!r}")
    if kind == "air_quality":
        known = {"plant", "species", "above", "cap"}
        if not {"plant", "species", "above"} <= set(settings) or set(settings) - known:
            raise ValueError(f"{where}: air_quality takes plant, species and above, and may have cap; got "
                             f"{sorted(settings)}")
        cap = settings.get("cap", 0.0)
        if not isinstance(cap, (int, float)) or not 0 <= cap <= 1:
            raise ValueError(f"{where}: cap is a share of the plant's capacity, 0 to 1; got {cap!r}")
        if not isinstance(settings["above"], (int, float)) or settings["above"] < 0:
            raise ValueError(f"{where}: above is a concentration, 0 or more; got {settings['above']!r}")
    if kind == "restriction":
        stages = settings.get("stages")
        if not isinstance(stages, list) or not stages:
            raise ValueError(f"{where}: stages is a list of {{when, cut}}")
        for s in stages:
            if not isinstance(s, dict) or set(s) != {"when", "cut"} or not isinstance(s["cut"], dict) or \
                    not all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in s["cut"].values()):
                raise ValueError(f"{where}: each stage is {{when = {{...}}, cut = {{class = share 0 to 1}}}}; got {s!r}")
            w = s["when"]
            if not isinstance(w, dict) or not (set(w) == {"channel", "below"} or
                                               {"reservoir", "below"} <= set(w) <= {"reservoir", "below", "pool"}):
                raise ValueError(f"{where}: a stage's when is {{channel, below}} (m3 s-1) or {{reservoir, below}} (a "
                                 f"share of its pool, which pool = m3 may give); got {w!r}")


@dataclass
class Rule:
    name: str
    fn: object
    settings: dict

    def __call__(self, state: State) -> dict:
        return self.fn(state, **self.settings) or {}


def combine(decisions: list[dict]) -> dict[str, dict[str, float]]:
    """The strictest control per user: the smallest limit, and dry if any rule says dry; the smallest rate for a
    transfer and cap for a plant, the largest cut for a system's class."""
    out: dict[str, dict[str, float]] = {}
    for d in decisions:
        for user, controls in d.items():
            c = out.setdefault(user, {})
            for k, v in controls.items():
                if k == "limit":
                    c[k] = min(c.get(k, math.inf), v)
                elif k == "dry_mode" or k.startswith("cut:"):
                    c[k] = max(c.get(k, 0.0), v)
                elif k in ("rate", "cap"):
                    c[k] = min(c.get(k, math.inf), v)
                else:
                    raise KeyError(f"unknown control {k!r}")
    return out

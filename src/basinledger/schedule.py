"""A scheduled plant's hours (``[[users]] schedule``; docs/power-and-grid.md, Scheduled plants): which of its units run in each
hour of the run, and the MW each is asked, from the schedule a study gives [A].

A campus's emergency diesel generators and fire pump never run on price: they run in their tests and, in a load-shed scenario, when the
grid can't serve the campus. So their hours aren't the grid's dispatch but a schedule on the run's clock (the run's local standard time;
hour h of a day is the hour that starts at h:00)::

    [users.schedule]
    units = {G01 = 2.75, G02 = 2.75, FP1 = {mw = 0.3, input = "fire_pump__shaft_power_demand", part = "fire_pump"}}
    weekly = [{weekday = "tue", hour = 10, hours = 1, units = ["G01"]},
              {weekday = "tue", hour = 11, hours = 1, units = ["G02"], every = 2, first = 2010-01-05}]
    events = [{date = 2010-01-07, hour = 13, hours = 4, units = "all", load = 0.8}]

``units``: each unit's MW when it runs [A], on its component's input (default the plant's generation input, whose electricity nets
from the bus's load), or a mechanical unit on another input, ``part`` naming the prefix of the outputs that carry its own emissions
(``<part>_<species>__emission_rate``). ``weekly``: a window each week (``every`` weeks, from ``first``, a date on that weekday; by
default the first on or after the run's start) at ``hour`` for ``hours``; ``events``: a window on a date. ``units`` in a window is a list
of unit names or "all"; ``load`` (default 1) is the share of each unit's MW it runs at. A unit in two windows in the same hour runs once,
at the larger load. A window may run past midnight.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True)
class Unit:
    name: str
    mw: float
    input: str | None = None     # None: the plant's generation input
    part: str | None = None      # the prefix of its own emission outputs, for a unit on another input


@dataclass(frozen=True)
class Window:
    units: tuple[str, ...]
    hour: int
    hours: int
    load: float
    weekday: int | None = None   # weekly
    every: int = 1
    first: dt.date | None = None
    date: dt.date | None = None  # an event


def _number(where: str, v, lo: float, hi: float = np.inf, low_open=False) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not (lo < v if low_open else lo <= v) or not v <= hi:
        raise ValueError(f"{where}: a number {'above' if low_open else 'at least'} {lo:g}"
                         + (f" and at most {hi:g}" if hi < np.inf else "") + f"; got {v!r}")
    return float(v)


def _int(where: str, v, lo: int, hi: int) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ValueError(f"{where}: a whole number from {lo} to {hi}; got {v!r}")
    return v


def _date(where: str, v) -> dt.date:
    if isinstance(v, dt.datetime):
        raise ValueError(f"{where}: a date (2010-01-05), not a time; got {v!r}")
    if isinstance(v, dt.date):
        return v
    try:
        return dt.date.fromisoformat(str(v))
    except ValueError:
        raise ValueError(f"{where}: a date (2010-01-05); got {v!r}") from None


class Schedule:
    """The parsed schedule. ``where``: the config's place, for messages."""

    def __init__(self, where: str, s: dict):
        if not isinstance(s, dict) or set(s) - {"units", "weekly", "events"} or "units" not in s:
            raise ValueError(f"{where}: schedule takes units, and weekly and events; got "
                             f"{sorted(s) if isinstance(s, dict) else s!r}")
        if not isinstance(s["units"], dict) or not s["units"]:
            raise ValueError(f"{where}: schedule units is {{<unit> = MW}} or {{<unit> = {{mw, input, part}}}}")
        self.units: dict[str, Unit] = {}
        for name, v in s["units"].items():
            w = f"{where}: schedule unit {name!r}"
            if isinstance(v, dict):
                if set(v) - {"mw", "input", "part"} or "mw" not in v:
                    raise ValueError(f"{w} takes mw, and input and part")
                if ("input" in v) != ("part" in v):
                    raise ValueError(f"{w}: a unit on another input names the part its own emissions are reported as "
                                     "(part = \"fire_pump\": fire_pump_<species>__emission_rate), and only such a unit")
                self.units[name] = Unit(name, _number(f"{w} mw", v["mw"], 0.0, low_open=True), v.get("input"), v.get("part"))
            else:
                self.units[name] = Unit(name, _number(f"{w}", v, 0.0, low_open=True))
        parts: dict[str, str] = {}
        for u in self.units.values():
            if u.input is not None and parts.setdefault(u.input, u.part) != u.part:
                raise ValueError(f"{where}: schedule units on input {u.input!r} name different parts")
        self.windows: list[Window] = []
        for kind in ("weekly", "events"):
            rows = s.get(kind, [])
            if not isinstance(rows, list):
                raise ValueError(f"{where}: schedule {kind} is a list of windows")
            for i, r in enumerate(rows):
                w = f"{where}: schedule {kind}[{i}]"
                keys = {"weekday", "hour", "hours", "units", "load", "every", "first"} if kind == "weekly" else \
                    {"date", "hour", "hours", "units", "load"}
                need = {"weekday", "hour", "hours", "units"} if kind == "weekly" else {"date", "hour", "hours", "units"}
                if not isinstance(r, dict) or set(r) - keys or need - set(r):
                    raise ValueError(f"{w} takes {', '.join(sorted(need))}, and {', '.join(sorted(keys - need))}; got "
                                     f"{sorted(r) if isinstance(r, dict) else r!r}")
                units = tuple(self.units) if r["units"] == "all" else r["units"]
                if not isinstance(units, (list, tuple)) or not units or any(x not in self.units for x in units):
                    raise ValueError(f"{w} units is \"all\" or a list of the schedule's units ({sorted(self.units)}); "
                                     f"got {r['units']!r}")
                common = dict(units=tuple(units), hour=_int(f"{w} hour", r["hour"], 0, 23),
                              hours=_int(f"{w} hours", r["hours"], 1, 24 * 14),
                              load=_number(f"{w} load", r.get("load", 1.0), 0.0, 1.0, low_open=True))
                if kind == "weekly":
                    day = str(r["weekday"]).lower()[:3]
                    if day not in WEEKDAYS:
                        raise ValueError(f"{w} weekday is one of {', '.join(WEEKDAYS)}; got {r['weekday']!r}")
                    first = _date(f"{w} first", r["first"]) if "first" in r else None
                    if first is not None and first.weekday() != WEEKDAYS.index(day):
                        raise ValueError(f"{w} first ({first}) isn't a {day}")
                    every = _int(f"{w} every", r.get("every", 1), 1, 520)
                    if every * 168 < common["hours"]:
                        raise ValueError(f"{w} runs longer than its weeks apart")
                    self.windows.append(Window(**common, weekday=WEEKDAYS.index(day), every=every, first=first))
                else:
                    self.windows.append(Window(**common, date=_date(f"{w} date", r["date"])))
        if not self.windows:
            raise ValueError(f"{where}: schedule has no weekly window or event, so the plant never runs")

    def inputs(self, generation: str) -> list[str]:
        """The component inputs the units are on, the generation input first."""
        return [generation] + sorted({u.input for u in self.units.values() if u.input is not None} - {generation})

    def loads(self, start: dt.date, days: int) -> dict[str, np.ndarray]:
        """Each unit's share of its MW in each hour of the run: {unit: (24 x days,)}, 0 where it doesn't run."""
        n = 24 * days
        out = {u: np.zeros(n) for u in self.units}
        for w in self.windows:
            starts = []
            if w.date is not None:
                starts.append(((w.date - start).days) * 24 + w.hour)
            else:
                first = w.first or start + dt.timedelta(days=(w.weekday - start.weekday()) % 7)
                h0 = (first - start).days * 24 + w.hour
                step = 168 * w.every
                if h0 + w.hours <= 0:   # a first before the run: its next window that reaches the run
                    h0 += step * ((-(h0 + w.hours)) // step + 1)
                starts.extend(range(h0, n, step))
            for h0 in starts:
                lo, hi = max(h0, 0), min(h0 + w.hours, n)
                for u in w.units:
                    if lo < hi:
                        out[u][lo:hi] = np.maximum(out[u][lo:hi], w.load)
        return out

    def hourly_mw(self, start: dt.date, days: int, generation: str) -> dict[str, np.ndarray]:
        """The MW asked of each input in each hour of the run: {input: (24 x days,)}."""
        loads = self.loads(start, days)
        out = {i: np.zeros(24 * days) for i in self.inputs(generation)}
        for name, u in self.units.items():
            out[u.input or generation] += loads[name] * u.mw
        return out

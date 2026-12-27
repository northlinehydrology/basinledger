"""Operations of systems and reservoirs (docs/design.md, "Operating rules for systems and reservoirs"): transfers,
drought restrictions on a system's classes, and the reservoirs' normal pools the rules read.

**A transfer** (``[[transfers]]``) moves water from a SWAT+ intake (on a channel or a reservoir), or from a well
(``well:<name>``, design 0028, B9: a lake augmentation well), to a point source (into a reservoir or a channel), an
outfall or offsite, at the rate the rules set for the day (``rules.py``: ``pumped_storage``, ``release``,
``lake_level``; 0 when none does), up to its capacity. The intake's delivery is known only after SWAT+'s day (a
well's after MODFLOW 6's) and a point source is set before it, so what was delivered goes into ``to`` the next day,
held overnight (carried by a restart). Under ``transfer:<name>:`` the ledger books ``rate`` (m3 s-1), ``requested`` = ``delivered``
+ ``shortfall`` and ``delivered`` = ``sent`` + ``held_gain``.

With ``timing = "same_day"`` (a transfer from a SWAT+ reservoir's intake; docs/design/flow-by-and-storage.md, part 3)
the water goes into ``to`` the day it is taken: ``sent`` is today's rate x day, the intake is asked that and what the
transfer still owes (``owed_before``), and what the intake didn't give is ``owed``, asked again tomorrow:
``requested`` = ``sent`` + ``owed_before`` = ``delivered`` + ``owed``. A transfer whose intake a flow-by caps books
``wanted`` (the rules' rate) = ``requested`` + ``held_back``.

Its water carries the intake's concentration of each species salt or SWAT+ carries: salt's channel or reservoir that
day, SWAT+'s channel outflow concentration for nitrate and soluble P, or ``concentration = {<species> = kg m-3}``
stated on the transfer [A] (needed for a reservoir's nitrate and P, which swatplus-bmi can't read). The mass is held
overnight with the water and goes in with it: into salt's water body, or SWAT+'s point source load. Booked under
``transfer:<name>:<species>:``: ``concentration``, ``delivered:kg`` = ``sent:kg`` + ``held_gain:kg``.

**A restriction** (rule ``restriction``) cuts a system's customer classes by share. Each class's demand asked is its
demand times (1 - cut); under ``utility:<name>:`` the ledger books ``wanted:<class>`` = ``demand:<class>`` +
``restricted:<class>``, and ``restricted`` for the day, apart from what the sources didn't deliver (``unmet``).
"""

from __future__ import annotations

from pathlib import Path

from .units import DAY

FLOAT32 = 1e-6


def pools(project: str | Path) -> dict[str, float]:
    """Each reservoir's normal pool, m3, by its name in reservoir.con (SWAT+'s, as BMI reports it): its principal
    spillway volume (hydrology.res ``vol_ps``, ha-m), through reservoir.con's ``res`` row of reservoir.res and that
    row's hydrology. Empty for a project without reservoirs."""
    project = Path(project)
    if not all((project / f).exists() for f in ("reservoir.con", "reservoir.res", "hydrology.res")):
        return {}

    def table(name):
        lines = [ln.split() for ln in (project / name).read_text().splitlines()[1:] if ln.split()]
        head = lines[0]
        return [dict(zip(head, row)) for row in lines[1:]]

    hyd = {r["name"]: float(r["vol_ps"]) * 1e4 for r in table("hydrology.res")}
    res = table("reservoir.res")
    out = {}
    for c in table("reservoir.con"):
        i = int(c["res"]) - 1
        if 0 <= i < len(res) and res[i].get("hyd") in hyd:
            out[c["name"]] = hyd[res[i]["hyd"]]
    return out


WATER = ("rate", "requested", "delivered", "shortfall", "sent", "held_gain")  # a transfer's water accounts
SAME_DAY = ("rate", "requested", "delivered", "sent", "owed", "owed_before")  # a same-day transfer's
CAPPED = ("wanted", "held_back")  # a transfer whose intake a flow-by caps
TIMINGS = ("next_day", "same_day")
OWED_TOLERANCE = 0.01  # a same-day transfer's owed_tolerance: what it may still owe at the run's end, beyond its
#                        largest day's request, as a share of what it sent over the run


def flowby_routes(rules: list[dict]) -> dict[str, str]:
    """The routes a flow_by rule caps: route -> the rule's name."""
    out = {}
    for r in rules or ():
        if r.get("kind") == "flow_by":
            for x in r.get("routes") or ():
                if isinstance(x, dict) and "route" in x:
                    out[x["route"]] = r.get("name", r["kind"])
    return out


class Transfer:
    def __init__(self, name: str, frm: str, to: str, capacity: float, held=0.0, concentration: dict | None = None,
                 timing: str = "next_day", capped: bool = False, owed_tolerance: float = OWED_TOLERANCE):
        self.name, self.frm, self.to, self.capacity = name, frm, to, float(capacity)
        if timing not in TIMINGS:
            raise ValueError(f"transfer {name}: timing is {' or '.join(TIMINGS)}; got {timing!r}")
        self.timing = timing
        self.capped = capped  # its intake is under a flow-by: it books what the rules wanted and what the cap held back
        self.owed_tolerance = float(owed_tolerance)
        held = held if isinstance(held, dict) else {"vol": held, "kg": {}}
        self.held = float(held["vol"])  # delivered yesterday, into ``to`` today
        self.held_kg = dict(held.get("kg", {}))  # its mass, by species
        self.owed = float(held.get("owed", 0.0))  # same_day: sent and not yet taken from ``frm``, taken tomorrow
        self.stated = dict(concentration or {})  # species -> kg m-3 [A], over the intake's
        self.species: list[str] = []  # the species it carries (set by the driver)
        self._req = self._sent = 0.0

    @property
    def same_day(self) -> bool:
        return self.timing == "same_day"

    def water(self) -> tuple[str, ...]:
        """Its water accounts (under ``transfer:<name>:``), which a replay record carries."""
        return (SAME_DAY if self.same_day else WATER) + (CAPPED if self.capped else ())

    def sending(self, rate: float) -> float:
        """What goes into ``to`` today, m3, at the rules' rate (before the day; a flow-by doesn't cap a same-day
        transfer, whose intake is a reservoir's)."""
        return min(max(rate, 0.0), self.capacity) * DAY if self.same_day else self.held

    def state(self) -> dict:
        return {"vol": self.held, "kg": self.held_kg, **({"owed": self.owed} if self.same_day else {})}

    def declare_mass(self, ledger, species: list[str]):
        self.species = list(species)
        for sp in self.species:
            k = f"transfer:{self.name}:{sp}:"
            ledger.pair(k + "delivered:kg", [k + "sent:kg", k + "held_gain:kg"])

    def mass_before(self, ledger) -> dict[str, float]:
        """At the day's start: yesterday's mass, into ``to`` with its water (kg, by species)."""
        out = {sp: self.held_kg.get(sp, 0.0) for sp in self.species}
        for sp, kg in out.items():
            ledger.enter(f"transfer:{self.name}:{sp}:sent:kg", kg)
        return out

    def mass_after(self, ledger, concentration: dict[str, float]):
        """After the surface's day: the mass of what was delivered, at the intake's concentration (or the stated
        one), held for tomorrow."""
        got = ledger.today(f"transfer:{self.name}:delivered")
        for sp in self.species:
            k = f"transfer:{self.name}:{sp}:"
            c = self.stated.get(sp, concentration.get(sp))
            kg = got * c
            ledger.enter(k + "concentration", c)
            ledger.enter(k + "delivered:kg", kg)
            ledger.enter(k + "held_gain:kg", kg - ledger.today(k + "sent:kg"))
            self.held_kg[sp] = kg

    def declare(self, ledger):
        k = f"transfer:{self.name}:"
        if self.same_day:  # sent today what it takes today; what the intake didn't give is owed, taken tomorrow
            ledger.pair(k + "requested", [k + "delivered", k + "owed"], rtol=FLOAT32)
            ledger.pair(k + "requested", [k + "sent", k + "owed_before"])
        else:
            ledger.pair(k + "requested", [k + "delivered", k + "shortfall"], rtol=FLOAT32)
            ledger.pair(k + "delivered", [k + "sent", k + "held_gain"])
        if self.capped:
            ledger.pair(k + "wanted", [k + "requested", k + "held_back"])

    def before(self, ledger, router, rate: float, cap: float | None = None):
        """Before the models' day: the day's withdrawal at ``rate`` (m3 s-1, up to the capacity and a flow-by's
        ``cap``), and what goes into ``to``: yesterday's delivery, or with ``timing = "same_day"`` today's (its
        withdrawal then adds what it still owes)."""
        k = f"transfer:{self.name}:"
        rate = min(max(rate, 0.0), self.capacity)
        if self.capped:
            want = rate
            if cap is not None:
                rate = min(rate, max(cap, 0.0))
            ledger.enter(k + "wanted", want * DAY)
            ledger.enter(k + "held_back", (want - rate) * DAY)
        ledger.enter(k + "rate", rate)
        if self.same_day:
            self._sent = rate * DAY
            self._req = self._sent + self.owed
            ledger.enter(k + "owed_before", self.owed)
        else:
            self._req, self._sent = rate * DAY, self.held
        ledger.enter(k + "requested", self._req)
        ledger.enter(k + "sent", self._sent)
        router.request(self.frm, self._req)
        router.request(self.to, self._sent)

    def after_surface(self, ledger):
        """After SWAT+'s day (a well's: after MODFLOW 6's): its part of what the intake delivered, held for tomorrow
        (or, same day, what it still owes). Its part of the water SWAT+ took, not capped at what it asked: SWAT+'s
        4-byte rounding can give a hair more, and the mass leaves the channel or reservoir with all of it."""
        k = f"transfer:{self.name}:"
        asked = ledger.today(f"route:{self.frm}:requested")
        got = self._req * (ledger.today(f"route:{self.frm}:delivered") / asked) if asked > 0 else 0.0
        ledger.enter(k + "delivered", got)
        if self.same_day:  # (a hair more than asked, SWAT+'s 4-byte rounding, is owed nothing)
            self.owed = max(self._req - got, 0.0)
            ledger.enter(k + "owed", self.owed)
            return
        ledger.enter(k + "shortfall", self._req - got)
        ledger.enter(k + "held_gain", got - self._sent)
        self.held = got


class Restricted:
    """A system's class of customers whose demand the day's restriction cuts by ``cut`` (a share)."""

    def __init__(self, base):
        self._base = base
        for a in ("name", "sewered", "septic", "consumed", "septic_to", "land", "land_to"):
            setattr(self, a, getattr(base, a))
        self.cut = 0.0
        self.today = (0.0, 0.0)  # (wanted, restricted), m3, the day planned

    def __getattr__(self, a):  # anything else the class carries (its mass, say) is the class's own
        return getattr(self.__dict__["_base"], a)

    def on(self, day) -> float:
        wanted = self._base.on(day)
        asked = wanted * (1.0 - self.cut)
        self.today = (wanted, wanted - asked)
        return asked


def restrict(chain) -> dict[str, Restricted]:
    """The system's classes, each behind a restriction (0 until a rule cuts it); returns them by name."""
    out = {}
    for i, c in enumerate(chain.customers):
        if not isinstance(c, Restricted):
            chain.customers[i] = c = Restricted(c)
        out[c.name] = c
    return out


def declare_restricted(ledger, system: str, classes):
    k = f"utility:{system}:"
    for c in classes:
        ledger.pair(k + f"wanted:{c}", [k + f"demand:{c}", k + f"restricted:{c}"])


def book_restricted(ledger, system: str, classes: dict[str, Restricted]):
    """After the system's plan: what each class wanted and what the restriction held back."""
    k = f"utility:{system}:"
    total = 0.0
    for name, c in classes.items():
        wanted, held_back = c.today
        ledger.enter(k + f"wanted:{name}", wanted)
        ledger.enter(k + f"restricted:{name}", held_back)
        total += held_back
    ledger.enter(k + "restricted", total)

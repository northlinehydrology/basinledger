"""HSPF in the run, through hspf-bmi (docs/design/hspf-slot.md).

HSPF holds the land and the reaches: the PERLND and IMPLND segments of its UCI and the RCHRES reaches they drain to.
hspf-bmi runs HSPF once, start to end, in a process of its own, paused at the end of each update; HSPF reads its UCI
and WDM files and writes its reports and plot files as it always does, in a copy of the UCI's folder in the run's
folder. Nothing in the UCI is changed. Alone, nothing is set; beside MODFLOW 6, the routes below set the reach
inflows and demand exits the UCI declares, and its IGWI goes onto MODFLOW 6's cells.

The config::

    [hspf]
    uci = "hspf/basin/basin.uci"          # the study's UCI; hspf-bmi runs it in a copy of its folder
    hspf = "/path/to/build/step/hspf"     # hspf-bmi's stepping build; default hspf-bmi's own ($HSPFBMI_HSPF, or
                                          #   hspf-bmi build's)
    outlets = {5 = "outfall:creek"}       # every reach whose water goes to no other reach, to a route
    deep = "offsite:deep"                 # its inflow to inactive groundwater (IGWI), which leaves HSPF, to a route
    # recharge = "modflow6"               # or IGWI onto MODFLOW 6's cells by [recharge] map (coupling/recharge.py's
                                          #   HspfRecharge); every pervious segment's DEEPFR must be 1 (choice 3)
    reaches = [1]                         # other reaches whose day's mean outflow goes to the run's series
    # met_file = "WDM2"                   # the UCI's WDM file the slot writes from the run's [forcing], and each
    # met = {11 = "forcing:basin"}        #   dataset the UCI reads from it (coupling/hspf_met.py)

**The clock.** The UCI's START must be the run's first midnight, and its END at or past the run's last. After the
run's last day the slot finalizes hspf-bmi, which lets HSPF run on to END unpaused, so its files are complete.

**HSPF's steps inside the day.** The slot updates hspf-bmi once a day with ``fluxes = "update"``: each flux is its mean
over the day's steps (the ingroup's INDELT), which hspf-bmi adds up in 64-bit as HSPF takes them, so the run's day is
the sum of HSPF's steps in it. A UCI with HSPF's IHM evapotranspiration option (a PERLND's VLE 2 or 3) is refused on a
step shorter than a day: hspf-bmi stops HSPF at each step to add it up, and that option's saved local gives other
results in windows shorter than a day (its docs/feasibility.md).

**The forcing.** HSPF reads its met series from its WDM files. With ``met`` the slot writes the WDM file they are read
from, from the run's ``[forcing]``, before HSPF starts, and every day holds what each segment and reach read to it
(coupling/hspf_met.py; choice 1 in the design note). Without ``met`` HSPF runs on the series the study built, the only
weather in the run, and a ``[forcing]`` section beside it is refused (one forcing per study).

**The land.** Each PERLND and IMPLND segment's area is what the UCI's SCHEMATIC block gives it: the sum of its lines'
area factors, in acres (English) or hectares (metric, by the segments' and reaches' time series units). Each day each
segment's column closes on its own: the change in its stores (PERLND: canopy, surface, upper zone, interflow, lower
zone, active groundwater; IMPLND: retention and surface) is its moisture supply (SUPY: rain, and snowmelt where SNOW is
on) less its outflow (PERO; IMPLND's SURO), its inflow to inactive groundwater (IGWI) and its evapotranspiration (TAET;
IMPLND's IMPEV), within HSPF's 4-byte rounding (a bound of ``EPS_LAND`` of its stores and its water each step [A];
``step_stores``).

**The mass-links.** What each SCHEMATIC line passes to its reach is the line's water members (PERO, or SURO, IFWO and
AGWO; IMPLND's SURO) times its area and its MASS-LINK factor. A factor is a unit conversion (1/12 for inches times
acres to acre-feet, 1e-5 for millimetres times hectares to million cubic metres), and HSPF reads it as written:
0.0833333 passes 0.9999996 of the water. What a factor's rounding makes or loses is booked (``hspf:links:lost``); a
factor more than ``FACTOR_RTOL`` from a unit conversion is refused, since the rest of the water would leave unbooked.

**The reaches.** Each reach's volume changes by its inflow and the rain on it, less its evaporation and its outflow,
each day within its rounding (``EPS_REACH`` of its volume and its water each step [A]). Its outflow is HSPF's ROVOL over
each step (``channel_exit_water_x-section__volume_flow_rate``), so each term of the reach's balance is HSPF's own. The
links close each day too: what the reaches downstream took in (their IVOL) is what the reaches upstream passed and the
land's lines gave, within the rounding of both (``hspf:links:excess`` held to zero), so an outflow passed on is checked
where it arrives.

**Outlets.** Each reach whose water goes to no other reach hands its day's outflow to its route (``outfall:`` or
``offsite:``); every one must be named, and nothing else. Its day's mean outflow, and each reach in ``reaches``, go to
the run's series (``flow:hspf:<reach>``, m3 s-1).

**Routes** (MODFLOW 6's exchange links, users): ``hspf:<reach>`` is a reach's inflow, the one EXT SOURCES entry from
a WDM file into its IVOL, set through hspf-bmi as a rate over the day; it gives all of what was asked, and the links'
pair checks that HSPF added it to the reach's IVOL. ``hspf:<reach>:<exit>`` is a demand exit's, its OUTDGT set the
same way; it delivers what HSPF's OVOL for the exit was, at most what the reach could give. A reach passes on its
outflow less its demand exits' water, which leaves HSPF (``hspf:routes:out``). Every inflow entry and demand exit
the UCI has must be a route's, so nothing goes in or out unbooked.

**Refused** (not built, each a choice or a request in the design note): water linked in the NETWORK or EXT SOURCES
blocks but a routed reach inflow (a segment's lateral inflows among them), irrigation withdrawals from reaches
(HYDR-IRRIG), a reach whose exits go partly to reaches and partly out of the model but through routed demand exits, a
segment with water whose water reaches no reach.

**Saving and restarting** (choice 9): the slot saves hspf-bmi's own saved run (HSPF's run to the pause, which a load
repeats word for word, so HSPF writes its files as the saved run did), the reaches' inflow over the last day and the
weather file it wrote; a restart loads it once the slot is set up. hspf-bmi refuses a model whose files, time step or HSPF build differ.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..units import DAY
from . import hspf_met as HM

# hspf-bmi's names (0.6; docs/standard-names.md there). Stores in m (land) and m3 (reaches) at the day's end; fluxes in
# m s-1 and m3 s-1, each a mean over the day's steps (fluxes = "update")
PERLND_STORES = ("land_vegetation_canopy_water__depth", "land~pervious_surface_water__depth",
                 "soil_layer~upper_water__depth", "soil_interflow_water__depth", "soil_layer~lower_water__depth",
                 "groundwater_layer~active_water__depth")
IMPLND_STORES = ("land~impervious_surface_retention_water__depth", "land~impervious_surface_water__depth")
P_SUPPLY = "land~pervious_surface_water__rain-and-snowmelt_volume_flux"
P_OUT = "land~pervious_water~outgoing__volume_flux"                    # PERO = SURO + IFWO + AGWO
P_DEEP = "groundwater_layer~inactive_water~incoming__volume_flux"      # IGWI
P_ET = "land~pervious_water__evapotranspiration_volume_flux"           # TAET
P_MEMBERS = {"PERO": P_OUT, "SURO": "land~pervious_surface_water__runoff_volume_flux",
             "IFWO": "soil_interflow_water~outgoing__volume_flux",
             "AGWO": "groundwater_layer~active_water~outgoing__volume_flux"}
I_SUPPLY = "land~impervious_surface_water__rain-and-snowmelt_volume_flux"
I_OUT = "land~impervious_surface_water__runoff_volume_flux"            # SURO
I_ET = "land~impervious_surface_water__evaporation_volume_flux"         # IMPEV
VOLUME = "channel_water__volume"
INFLOW = "channel_entrance_water_x-section__volume_flow_rate"           # IVOL
RAIN = "channel_water__precipitation_volume_flow_rate"                  # PRSUPY
EVAP = "channel_water__evaporation_volume_flow_rate"                    # VOLEV
OUTFLOW = "channel_exit_water_x-section__volume_flow_rate"              # ROVOL
BOUNDARY = "boundary_water__volume_flow_rate"     # a reach inflow the UCI reads from a WDM file, set (m3 s-1)
DEMAND = "channel_water__diversion_demand_volume_flow_rate"   # a demand exit's OUTDGT, set (m3 s-1)
DIVERTED = "channel_water__diversion_volume_flow_rate"        # what a demand exit took (OVOL), m3 s-1

ACRE, HECTARE = 4046.8564224, 1.0e4                  # m2
# a factor's unit conversion: SI volume per (m of depth times m2 of area) per unit of MFACT. English: inches times
# acres times 1/12 is acre-feet (0.3048 / 0.0254 = 12); metric: mm times hectares times 1e-5 is Mm3 (1e6 / (1e-3 1e4))
CONVERSION = {1: 12.0, 2: 1.0e5}
AREA_UNIT = {1: ACRE, 2: HECTARE}
FACTOR_RTOL = 1e-5   # a MASS-LINK factor within this of a unit conversion [A]; 0.0833333 is 4.6e-7 from 1/12
# HSPF keeps its stores and fluxes in 4-byte reals, so a day's balance closes to their rounding: the bound is this
# share of the stores and of the step's water, summed over the day's steps [A]. A 4-byte real rounds by at most 2**-24
# of itself, so the land's bound is four roundings a step and a reach's eight (hspf-bmi measured a reach's step to
# 7e-8 of its terms). TEST10's measured worst shares of the bounds are in docs/design/hspf-slot.md (As built)
EPS_LAND = 2.0 ** -22
EPS_REACH = 2.0 ** -21
LAND_WATER = {"PERLND": {"PERO", "SURO", "IFWO", "AGWO"}, "IMPLND": {"SURO"}}
LATERALS = {"SURLI", "UZLI", "IFWLI", "LZLI", "AGWLI"}


class HspfRefused(ValueError):
    """A UCI the slot doesn't take: a link it would book wrongly or not at all."""


# ---------- the UCI ----------
def _text(path: Path) -> list[str]:
    return [ln.rstrip("\r\n") for ln in Path(path).read_text(errors="replace").splitlines()]


def block(lines: list[str], name: str) -> list[str]:
    """A top-level block's lines (``NAME`` to ``END NAME``), without comment lines (HSPF's ``***``) or blank ones;
    empty if the UCI has none."""
    out, inside = [], False
    for ln in lines:
        s = ln.strip()
        if not inside and s == name:
            inside = True
        elif inside and s.startswith("END " + name) and s[len("END " + name):].strip() == "":
            return out
        elif inside and "***" not in ln and s:
            out.append(ln)
    return out


def table(op_block: list[str], name: str) -> list[str]:
    """An operation block's table rows (``  NAME`` to ``  END NAME``), every occurrence."""
    out, inside = [], False
    for ln in op_block:
        s = ln.strip()
        if not inside and s == name:
            inside = True
        elif inside and s == "END " + name:
            inside = False
        elif inside:
            out.append(ln)
    return out


def _field(ln: str, a: int, b: int) -> str:
    """Columns a to b of a line, 1-based and inclusive, as HSPF's formats count them."""
    return ln[a - 1:b].strip()


def _int(s: str, default: int) -> int:
    return int(s) if s else default


def _real(s: str, default: float) -> float:
    """A REAL as HSPF reads it: four bytes."""
    return float(np.float32(float(s))) if s else default


def _ops(ln: str) -> range:
    """A table row's operations: the first in columns 1-5, the last in 6-10 (blank: the first alone)."""
    first = int(_field(ln, 1, 5))
    return range(first, _int(_field(ln, 6, 10), first) + 1)


@dataclass
class LandLine:
    """A SCHEMATIC line from a PERLND or IMPLND to a reach, with its mass-link's water members."""
    kind: str                       # PERLND or IMPLND
    number: int
    reach: int
    area: float                     # m2: the line's area factor in acres or hectares
    members: list[tuple[str, float]]   # (member, share): the MASS-LINK factor times its unit conversion


@dataclass
class ReachLine:
    """A SCHEMATIC line from one reach to another: its whole outflow (exits None) or the exits named."""
    reach: int
    target: int
    exits: tuple[int, ...] | None


@dataclass
class Uci:
    land: list[LandLine] = field(default_factory=list)
    reach_lines: list[ReachLine] = field(default_factory=list)
    nexits: dict[int, int] = field(default_factory=dict)        # reach -> its exits
    units: dict[tuple[str, int], tuple[int, int]] = field(default_factory=dict)   # op -> (t-series in, out)
    vle: dict[int, int] = field(default_factory=dict)           # PERLND -> its VLE flag (PWAT-PARM1)
    deepfr: dict[int, float] = field(default_factory=dict)      # PERLND -> DEEPFR (PWAT-PARM3; 0 if not given)
    irrigated: list[int] = field(default_factory=list)          # reaches with an irrigation exit (HYDR-IRRIG)
    aux1: dict[int, int] = field(default_factory=dict)          # reach -> AUX1FG (HYDR-PARM1; 1: depth computed)

    def outlets(self, reaches: list[int]) -> list[int]:
        """The reaches whose water goes to no other reach."""
        out = {ln.reach for ln in self.reach_lines}
        return [r for r in reaches if r not in out]

    def downstream(self, reach: int) -> list[int]:
        return sorted({ln.target for ln in self.reach_lines if ln.reach == reach})


def _gen_info(lines: list[str], uci: Uci) -> None:
    """Each operation's time series unit systems (1 English, 2 metric; blank 1), and each reach's exits. Columns as
    HSPF's GEN-INFO tables lay them out: PERLND's name, NBLKS and UUNITS before them, IMPLND's name and UUNITS, and
    RCHRES's name, NEXITS and UUNITS."""
    cols = {"PERLND": ((41, 45), (46, 50)), "IMPLND": ((36, 40), (41, 45)), "RCHRES": ((41, 45), (46, 50))}
    for kind, ((a, b), (c, d)) in cols.items():
        for ln in table(block(lines, kind), "GEN-INFO"):
            for n in _ops(ln):
                uci.units[(kind, n)] = (_int(_field(ln, a, b), 1), _int(_field(ln, c, d), 1))
                if kind == "RCHRES":
                    uci.nexits[n] = _int(_field(ln, 31, 35), 1)


def _mass_links(lines: list[str]) -> dict[int, list[dict]]:
    """Each MASS-LINK's lines: source volume, group, member and subscript, factor, target volume, group, member."""
    out: dict[int, list[dict]] = {}
    current = None
    for ln in block(lines, "MASS-LINK"):
        s = ln.strip()
        m = re.fullmatch(r"MASS-LINK\s+(\d+)", s)
        if m:
            current = out.setdefault(int(m[1]), [])
        elif re.fullmatch(r"END MASS-LINK\s+\d+", s):
            current = None
        elif current is not None:
            current.append({"svol": _field(ln, 1, 6), "sgrp": _field(ln, 12, 17), "smem": _field(ln, 19, 24),
                            "ssub": _int(_field(ln, 25, 26), 0), "mfact": _real(_field(ln, 29, 38), 1.0),
                            "tvol": _field(ln, 44, 49), "tgrp": _field(ln, 59, 64), "tmem": _field(ln, 66, 71)})
    return out


def _water_into_reach(x: dict) -> bool:
    return x["tgrp"] == "INFLOW" and x["tmem"] in ("", "IVOL")


def read_uci(path: Path, inflows=frozenset(), demands=frozenset()) -> Uci:
    """The water links of a UCI: SCHEMATIC's lines with their MASS-LINKs' water, each reach's exits, and the units.
    Refuses what the slot would book wrongly (HspfRefused, every problem at once). ``inflows``: the reaches whose
    EXT SOURCES entry into IVOL a route sets; ``demands``: the (reach, exit) pairs whose demand a route sets, which
    leave the model through that exit."""
    lines = _text(path)
    uci, bad = Uci(), []
    _gen_info(lines, uci)
    for ln in table(block(lines, "PERLND"), "PWAT-PARM1"):
        for n in _ops(ln):
            uci.vle[n] = _int(_field(ln, 51, 55), 0)
    for ln in table(block(lines, "PERLND"), "PWAT-PARM3"):
        for n in _ops(ln):
            uci.deepfr[n] = _real(_field(ln, 51, 60), 0.0)
    for ln in table(block(lines, "RCHRES"), "HYDR-PARM1"):   # AUX1FG: HSPF computes the reach's depth (DEP)
        for n in _ops(ln):
            uci.aux1[n] = _int(_field(ln, 15, 17), 0)
    for ln in table(block(lines, "RCHRES"), "HYDR-IRRIG"):   # IREXIT: the exit irrigation water is taken from
        if _int(_field(ln, 11, 15), 0) >= 1:
            uci.irrigated += list(_ops(ln))
    links = _mass_links(lines)
    for ln in block(lines, "SCHEMATIC"):
        svol, sno = _field(ln, 1, 6), int(_field(ln, 7, 10))
        afactr = _real(_field(ln, 29, 38), 1.0)
        tvol, tno, ml = _field(ln, 44, 49), int(_field(ln, 50, 53)), _int(_field(ln, 54, 60), 0)
        where = f"SCHEMATIC {svol} {sno} to {tvol} {tno} (MASS-LINK {ml})"
        if ml not in links:
            bad.append(f"{where}: no MASS-LINK {ml}")
            continue
        water = [x for x in links[ml] if (x["svol"] in LAND_WATER and x["smem"] in LAND_WATER[x["svol"]])
                 or (x["svol"] == "RCHRES" and _reach_water(x))]
        if svol in LAND_WATER:
            if tvol != "RCHRES":
                if water:
                    bad.append(f"{where}: a segment's water goes to {tvol}, not a reach (not built)")
                continue
            mem = {x["smem"] for x in water}
            if not water:
                continue   # a line for heat or quality alone
            if any(not _water_into_reach(x) for x in water):
                bad.append(f"{where}: its water members go to {sorted({x['tgrp'] + ' ' + x['tmem'] for x in water})};"
                           " a reach takes water as INFLOW IVOL")
                continue
            if len(water) != len(mem) or mem not in ({"PERO"}, {"SURO", "IFWO", "AGWO"}, {"SURO"}) \
                    or (svol == "IMPLND" and mem != {"SURO"}):
                bad.append(f"{where}: its water members are {sorted(x['smem'] for x in water)}; a line carries a "
                           "segment's whole outflow once (PERO, or SURO, IFWO and AGWO; an IMPLND's SURO)")
                continue
            ou, iu = uci.units.get((svol, sno), (1, 1))[1], uci.units.get(("RCHRES", tno), (1, 1))[0]
            if ou != iu:
                bad.append(f"{where}: the segment's time series are in unit system {ou} and the reach's in {iu} "
                           "(not built)")
                continue
            members = []
            for x in water:
                share = x["mfact"] * CONVERSION[ou]
                if abs(share - 1.0) > FACTOR_RTOL:
                    bad.append(f"{where}: {x['smem']}'s factor {x['mfact']:g} passes {share:.7g} of the water, not "
                               f"a unit conversion ({1 / CONVERSION[ou]:g}); the rest would leave unbooked")
                members.append((x["smem"], share))
            uci.land.append(LandLine(svol, sno, tno, afactr * AREA_UNIT[ou], members))
        elif svol == "RCHRES":
            if not water:
                continue
            if tvol != "RCHRES" or any(not _water_into_reach(x) for x in water):
                bad.append(f"{where}: a reach's water goes to {tvol} {sorted({x['tgrp'] for x in water})}, not a "
                           "reach's INFLOW (not built)")
                continue
            if afactr != 1.0 or any(x["mfact"] != 1.0 for x in water):
                bad.append(f"{where}: a factor on a reach's outflow makes or loses water")
                continue
            whole = [x for x in water if x["ssub"] == 0]
            exits = tuple(sorted(x["ssub"] for x in water if x["ssub"] > 0))
            if whole and exits:
                bad.append(f"{where}: passes the reach's whole outflow and exits {list(exits)} too")
                continue
            uci.reach_lines.append(ReachLine(sno, tno, None if whole else exits))
    bad += _reach_exits(uci, demands)
    bad += _other_water(lines, inflows)
    if uci.irrigated:
        bad.append(f"RCHRES {uci.irrigated}: irrigation withdrawals (HYDR-IRRIG) aren't reported by hspf-bmi, so the "
                   "water they take would leave unbooked (not built)")
    if bad:
        raise HspfRefused(f"{Path(path).name}: " + "; ".join(bad) + " (docs/design/hspf-slot.md)")
    return uci


def _reach_water(x: dict) -> bool:
    """A MASS-LINK line passing a reach's outflow: ROFLOW, OFLOW for an exit, or HYDR's ROVOL or OVOL."""
    return ((x["sgrp"] == "ROFLOW" and x["smem"] in ("", "ROVOL"))
            or (x["sgrp"] == "OFLOW" and x["smem"] in ("", "OVOL"))
            or (x["sgrp"] == "HYDR" and x["smem"] in ("ROVOL", "OVOL")))


def _reach_exits(uci: Uci, demands=frozenset()) -> list[str]:
    """Each reach passes its outflow to one reach whole, or each of its exits to a reach once, but for the exits
    whose demand a route sets (``demands``), which leave the model and are reported; a reach with no line out is an
    outlet. A reach passing some exits on and not others would leave water whose share isn't reported."""
    bad = []
    by = defaultdict(list)
    for ln in uci.reach_lines:
        by[ln.reach].append(ln)
    for r, lns in by.items():
        whole = [ln for ln in lns if ln.exits is None]
        if whole and len(lns) > 1:
            bad.append(f"RCHRES {r}: its whole outflow goes to {[ln.target for ln in whole]} and more lines take its "
                       "water; that passes it more than once")
            continue
        if whole:
            continue
        exits = [e for ln in lns for e in ln.exits] + [k for rr, k in demands if rr == r]
        n = uci.nexits.get(r, 1)
        if sorted(exits) != list(range(1, n + 1)):
            bad.append(f"RCHRES {r}: its {n} exits are passed as {sorted(exits)}; each exit goes to a reach once, or "
                       "the reach is an outlet (an exit leaving the model beside one passed on needs hspf-bmi's "
                       "outflow by exit, docs/requests.md)")
    return bad


def _other_water(lines: list[str], inflows=frozenset()) -> list[str]:
    """Water into a reach or onto a segment from the NETWORK or EXT SOURCES blocks: not read (not built), but for an
    EXT SOURCES entry into the IVOL of a reach in ``inflows``, which a route sets (hspf-bmi checks it is one entry
    from a WDM file)."""
    bad = []
    for name in ("NETWORK", "EXT SOURCES"):
        for ln in block(lines, name):
            tvol, tgrp, tmem = _field(ln, 44, 49), _field(ln, 59, 64), _field(ln, 66, 71)
            into = tvol == "RCHRES" and (tmem == "IVOL" or (tgrp == "INFLOW" and tmem == ""))
            if into and name == "EXT SOURCES" and _int(_field(ln, 50, 53), 0) in inflows \
                    and not _field(ln, 54, 57).strip():
                continue
            if into or (tvol in ("PERLND", "IMPLND") and tmem in LATERALS):
                bad.append(f"{name}: {' '.join(ln.split())}: water into {tvol} {tmem or tgrp} outside SCHEMATIC "
                           "isn't booked (not built)")
    return bad


def groups(uci: Uci, reaches: list[int]) -> list[set[int]]:
    """The reaches checked together where they take water: a reach whose exits go to several reaches puts them in one
    group, since what each exit passed isn't reported (hspf-bmi reports a reach's outflow, not each exit's)."""
    parent = {r: r for r in reaches}

    def find(r):
        while parent[r] != r:
            parent[r] = parent[parent[r]]
            r = parent[r]
        return r

    for r in reaches:
        ts = uci.downstream(r)
        for t in ts[1:]:
            parent[find(t)] = find(ts[0])
    out = defaultdict(set)
    for r in reaches:
        out[find(r)].add(r)
    return sorted(out.values(), key=min)


def parse_route(route: str) -> tuple[int] | tuple[int, int]:
    """An hspf: route's place: ``hspf:<reach>`` a reach's inflow, (reach,); ``hspf:<reach>:<exit>`` a demand exit's,
    (reach, exit)."""
    parts = route.split(":")[1:]
    if parts[0] == "" or not 1 <= len(parts) <= 2 or not all(x.isdigit() for x in parts):
        raise ValueError(f"route {route!r}: an hspf: route is hspf:<reach> (its inflow) or hspf:<reach>:<exit> (a "
                         "demand exit)")
    return tuple(int(x) for x in parts)


def step_stores(s0: np.ndarray, s1: np.ndarray, into: np.ndarray, out: np.ndarray, steps: int) -> np.ndarray:
    """The most a store's values at the day's steps add up to, from its values at the day's start and end and the
    day's water in and out: at every step it held at most what it started with and all that came in, and at most what
    it ended with and all that left."""
    return steps * np.minimum(np.abs(s0) + into, np.abs(s1) + out)


# ---------- the slot ----------
class HspfSlot:
    """HSPF's day in the run: its outlets onto routes, its books."""

    def __init__(self, cfg: dict, start: dt.date, days: int, folder: Path, ledger, bmi=None, routes=(), hourly=None,
                 saved: Path | None = None):
        from hspf_bmi.bmi import read_uci as clock

        self.cfg, self.start, self.days, self.L = cfg, start, days, ledger
        # the hspf: routes the run uses (users', the exchange's links'): a reach's inflow, hspf:<reach>, or a demand
        # exit's, hspf:<reach>:<exit>
        self.route_of = {r: parse_route(r) for r in routes}
        uci_path = Path(cfg["uci"])
        info = clock(uci_path)
        first = dt.datetime.combine(start, dt.time())
        if info["start"] != first:
            raise ValueError(f"[hspf] the UCI starts {info['start']}; the run's first midnight is {first} (a model's "
                             "time 0 is the run's: docs/design/hspf-slot.md)")
        if info["end"] < first + dt.timedelta(days=days):
            raise ValueError(f"[hspf] the UCI ends {info['end']}; the run's {days} days need "
                             f"{first + dt.timedelta(days=days)}")
        if info["ingroups"] != 1 or info["outside"] or not info["indelt"]:
            raise ValueError("[hspf] the UCI runs its operations in more than one ingroup; hspf-bmi pauses one")
        self.indelt = info["indelt"][0]    # minutes
        if 1440 % self.indelt:
            raise ValueError(f"[hspf] the ingroup's step is {self.indelt} min, which doesn't divide a day")
        self.steps = 1440 // self.indelt
        self.uci = read_uci(uci_path, inflows={x[0] for x in self.route_of.values() if len(x) == 1},
                            demands={x for x in self.route_of.values() if len(x) == 2})
        ihm = sorted(n for n, v in self.uci.vle.items() if v >= 2)
        if ihm and self.steps > 1:
            raise HspfRefused(f"[hspf] PERLND {ihm} use HSPF's IHM evapotranspiration option (VLE 2 or 3), which keeps "
                              "a saved local that windows shorter than a day change (hspf-bmi's docs/feasibility.md); "
                              f"hspf-bmi stops HSPF every {self.indelt} min to add up the day's fluxes, so such a UCI "
                              "runs on a daily step (INDELT 24:00)")

        # the run's forcing as the UCI's met series (coupling/hspf_met.py), written into a copy of its folder
        self.weather = None
        if cfg.get("met"):
            self.weather = HM.Weather(HM.read_met(uci_path, cfg["met_file"], cfg["met"]), cfg["met"], hourly, start,
                                      info["end"])

        if bmi is None:
            from hspf_bmi import HspfBmi
            root = folder / "hspf"
            root.mkdir(parents=True, exist_ok=True)
            if self.weather is not None:
                uci_path = HM.stage(uci_path, root / "model")
                self.weather.write(uci_path.parent, cfg.get("hspf"), saved / "hspf" if saved else None)
            lines = {"uci": uci_path.as_posix(), "run_dir": (root / "run").as_posix(), "time_step": DAY,
                     "fluxes": "update"}
            for k in ("hspf", "message_file"):
                if cfg.get(k):
                    lines[k] = Path(cfg[k]).as_posix()
            toml = root / "hspf.toml"
            toml.write_text("".join(f"{k} = {json.dumps(v)}\n" for k, v in lines.items()))
            bmi = HspfBmi()
            bmi.initialize(str(toml))
        self.bmi = bmi
        try:
            self._start(cfg)
        except Exception:
            self.finalize()   # HSPF's process doesn't outlive a refusal
            raise

    def _start(self, cfg: dict):
        b = self.bmi
        if abs(b.get_time_step() - DAY) > 1e-9:
            raise ValueError(f"[hspf] hspf-bmi steps {b.get_time_step():g} s; the slot takes HSPF a day at a time")
        names = set(b.get_output_var_names())
        self.perlnd = [int(n) for n in b.object_ids(0)] if P_SUPPLY in names else []
        self.implnd = [int(n) for n in b.object_ids(1)] if I_SUPPLY in names else []
        self.reaches = [int(n) for n in b.object_ids(2)] if VOLUME in names else []
        self._check_ops()

        # each segment's area (m2) over its lines, and each line's member shares
        self.p_area = np.array([sum(ln.area for ln in self.uci.land if ln.kind == "PERLND" and ln.number == n)
                                for n in self.perlnd])
        self.i_area = np.array([sum(ln.area for ln in self.uci.land if ln.kind == "IMPLND" and ln.number == n)
                                for n in self.implnd])
        self.members = sorted({m for ln in self.uci.land if ln.kind == "PERLND" for m, _ in ln.members})
        self.outlets = {int(k): v for k, v in cfg["outlets"].items()}
        ends = self.uci.outlets(self.reaches)
        missing, extra = sorted(set(ends) - set(self.outlets)), sorted(set(self.outlets) - set(ends))
        if missing or extra:
            raise ValueError(f"[hspf] outlets: the reaches whose water goes to no other reach are {ends}; "
                             + (f"{missing} aren't given a route" if missing else "")
                             + ("; " if missing and extra else "")
                             + (f"{extra} aren't outlets" if extra else "")
                             + " (nothing leaves HSPF silently: docs/design/hspf-slot.md)")
        unknown = sorted(set(cfg.get("reaches") or []) - set(self.reaches))
        if unknown:
            raise ValueError(f"[hspf] reaches {unknown} aren't in the UCI's ingroup ({self.reaches})")
        self.series_reaches = sorted(set(self.outlets) | set(cfg.get("reaches") or []))
        self.groups = groups(self.uci, self.reaches)
        self._ri = {r: i for i, r in enumerate(self.reaches)}
        self._routes()
        # the stores at the run's start: HSPF's initial conditions as hspf-bmi reads them at time 0
        self._p_store, self._i_store, self._vol = self._stores()
        self.day_flow: dict[int, float] = {}

    def _check_ops(self):
        """Every segment with water drains to a reach through SCHEMATIC, every line's operations are in the ingroup,
        and every linked operation has its water section on."""
        bad = []
        linked = {(ln.kind, ln.number) for ln in self.uci.land}
        ops = {("PERLND", n) for n in self.perlnd} | {("IMPLND", n) for n in self.implnd}
        reaches = set(self.reaches)
        for k, n in sorted(linked - ops):
            bad.append(f"SCHEMATIC links {k} {n}, which isn't in the ingroup (or its water section is off)")
        for ln in self.uci.land:
            if ln.reach not in reaches:
                bad.append(f"SCHEMATIC links {ln.kind} {ln.number} to RCHRES {ln.reach}, which isn't in the ingroup")
        for ln in self.uci.reach_lines:
            if ln.reach not in reaches or ln.target not in reaches:
                bad.append(f"SCHEMATIC links RCHRES {ln.reach} to RCHRES {ln.target}; both must be in the ingroup")
        for kind, nums, store in (("PERLND", self.perlnd, PERLND_STORES[1]), ("IMPLND", self.implnd, IMPLND_STORES[1]),
                                  ("RCHRES", self.reaches, VOLUME)):
            if not nums:
                continue
            x = self._get(store)
            for n, v in zip(nums, x):
                on = math.isfinite(v)
                if kind != "RCHRES" and on and (kind, n) not in linked:
                    bad.append(f"{kind} {n} computes water that no SCHEMATIC line takes to a reach (nothing leaves "
                               "HSPF silently)")
                if not on and ((kind, n) in linked or kind == "RCHRES"):
                    section = "HYDR" if kind == "RCHRES" else "PWATER/IWATER"
                    bad.append(f"{kind} {n} has its water section off ({section})")
        deep = sorted(n for n in self.perlnd if self.uci.deepfr.get(n, 0.0) > 0)
        if deep and not self.cfg.get("deep") and not self.cfg.get("recharge"):
            bad.append(f"PERLND {deep} send part of their groundwater inflow to inactive groundwater (DEEPFR), which "
                       "leaves HSPF: give it a route (deep)")
        if self.cfg.get("recharge"):   # choice 3 (a): all of it to MODFLOW 6, so HSPF has no baseflow of its own
            shallow = {n: self.uci.deepfr.get(n, 0.0) for n in self.perlnd if self.uci.deepfr.get(n, 0.0) != 1.0}
            if shallow:
                fr = ", ".join(sorted({f"{v:g}" for v in shallow.values()}))
                bad.append(f"PERLND {sorted(shallow)} have DEEPFR {fr}, not 1: with their "
                           "IGWI going to MODFLOW 6 (recharge), the rest would fill active groundwater, whose outflow "
                           "AGWO is baseflow beside MODFLOW 6's (choice 3)")
        if bad:
            raise HspfRefused("[hspf] " + "; ".join(bad) + " (docs/design/hspf-slot.md)")

    def _get(self, name: str) -> np.ndarray:
        b = self.bmi
        return np.array(b.get_value(name, np.empty(b.get_grid_size(b.get_var_grid(name)))), dtype=np.float64)

    def _stores(self):
        p = sum(self._get(n) for n in PERLND_STORES) if self.perlnd else np.zeros(0)
        i = sum(self._get(n) for n in IMPLND_STORES) if self.implnd else np.zeros(0)
        v = self._get(VOLUME) if self.reaches else np.zeros(0)
        return p, i, v

    # ---------- routes ----------
    def _routes(self):
        """Each route's point on hspf-bmi's grid: a reach inflow its reach's one EXT SOURCES entry, a demand exit its
        demand; and every such point the UCI has, a route's (nothing goes in or out of HSPF unbooked)."""
        b, bad = self.bmi, []
        names = set(b.get_input_var_names())
        bounds = b.boundaries() if BOUNDARY in names else []
        dems = b.demands() if DEMAND in names else []
        self.inflow_at, self.demand_at = {}, {}
        for route, x in sorted(self.route_of.items()):
            if len(x) == 1:
                at = [i for i, e in enumerate(bounds) if e["reach"] == x[0]]
                if len(at) != 1:
                    bad.append(f"route {route!r}: RCHRES {x[0]} has {len(at)} inflow entries hspf-bmi can set (EXT "
                               "SOURCES from a WDM file into its IVOL); a route sets one")
                    continue
                self.inflow_at[route] = at[0]
            else:
                at = [i for i, e in enumerate(dems) if (e["reach"], e["exit"]) == x]
                if len(at) != 1:
                    bad.append(f"route {route!r}: RCHRES {x[0]} exit {x[1]} has no demand hspf-bmi can set (an exit "
                               "with its ODGTFG, a rate)")
                    continue
                self.demand_at[route] = at[0]
        for i, e in enumerate(bounds):
            if i not in self.inflow_at.values():
                bad.append(f"RCHRES {e['reach']} reads an inflow from WDM dataset {e['dataset']} that no route sets "
                           "(a study's own point source becomes a Basin Ledger user: choice 7)")
        for i, e in enumerate(dems):
            if i not in self.demand_at.values():
                bad.append(f"RCHRES {e['reach']} exit {e['exit']} has a demand (ODGTFG) that no route sets; its water "
                           "would leave unbooked or as the outlet's (a study's own withdrawal becomes a Basin Ledger "
                           "user: choice 7)")
        if bad:
            raise HspfRefused("[hspf] " + "; ".join(bad) + " (docs/design/hspf-slot.md)")
        self._n_bounds, self._n_dems = len(bounds), len(dems)
        self._dem_reach = np.array([self._ri[dems[i]["reach"]] for i in range(len(dems))], int)
        self._in_reach = np.array([self._ri[bounds[i]["reach"]] for i in range(len(bounds))], int)
        self.day_in: dict[str, float] = {}
        self._last_in = np.zeros(len(self.reaches))

    def check_route(self, route: str):
        """An hspf: route the slot was started with (the driver gives it every one the run uses)."""
        if route not in self.route_of:
            raise KeyError(f"route {route!r}: not among the routes HSPF's slot was started with")
        return self.route_of[route]

    def depth(self, reach: int) -> float:
        """The reach's depth at the end of HSPF's last step (DEP, m); HSPF computes it where the reach's AUX1FG is 1."""
        if self.uci.aux1.get(reach, 0) != 1:
            raise ValueError(f"RCHRES {reach}: HSPF computes its depth only with AUX1FG 1 in HYDR-PARM1")
        return float(self._get("channel_water__depth")[self._ri[reach]])

    def inflow(self, reach: int) -> float:
        """The reach's inflow over the last day (IVOL), m3: the land's, the reaches' above and the routes'."""
        return float(self._last_in[self._ri[reach]])

    def _set_routes(self, rt):
        """Each route's request as a rate over the day, set before the day's first step (it holds until set again)."""
        b = self.bmi
        if self._n_bounds:
            q = np.zeros(self._n_bounds)
            for route, i in self.inflow_at.items():
                q[i] = rt.req.get(route, 0.0) / DAY
            b.set_value(BOUNDARY, q)
        if self._n_dems:
            q = np.zeros(self._n_dems)
            for route, i in self.demand_at.items():
                q[i] = rt.req.get(route, 0.0) / DAY
            b.set_value(DEMAND, q)

    def out_routes(self) -> list[str]:
        """Every route the slot sends water to, in a fixed order."""
        return [self.outlets[r] for r in sorted(self.outlets)] + ([self.cfg["deep"]] if self.cfg.get("deep") else [])

    # ---------- the day ----------
    def day(self, L, rt, d: int) -> dict[int, float]:
        """HSPF's day, booked; each outlet's outflow (m3) requested on its route."""
        np_, ni, nr = len(self.perlnd), len(self.implnd), len(self.reaches)
        p0, i0, v0 = self._p_store, self._i_store, self._vol
        self._set_routes(rt)
        self.bmi.update()
        if self.weather is not None:
            self.weather.check(self._get, {"PERLND": self.perlnd, "IMPLND": self.implnd, "RCHRES": self.reaches}, d)
        day = lambda n: self._get(n) * DAY  # noqa: E731  (a flux's mean over the day's steps, as the day's water)
        took = day(DIVERTED) if self._n_dems else np.zeros(0)
        p1, i1, v1 = self._stores()
        p_sup, p_out, p_deep, p_et = (day(n) if np_ else np.zeros(0) for n in (P_SUPPLY, P_OUT, P_DEEP, P_ET))
        p_mem = {m: p_out if m == "PERO" else day(P_MEMBERS[m]) for m in self.members}
        i_sup, i_out, i_et = (day(n) if ni else np.zeros(0) for n in (I_SUPPLY, I_OUT, I_ET))
        r_in, r_rain, r_ev, r_out = (day(n) if nr else np.zeros(0) for n in (INFLOW, RAIN, EVAP, OUTFLOW))
        # each balance's rounding: the store at each step and each step's water
        p_bnd = EPS_LAND * (step_stores(p0, p1, p_sup, p_out + p_deep + p_et, self.steps) + p_sup + p_out + p_deep
                            + p_et)
        i_bnd = EPS_LAND * (step_stores(i0, i1, i_sup, i_out + i_et, self.steps) + i_sup + i_out + i_et)
        r_bnd = EPS_REACH * (step_stores(v0, v1, r_in + r_rain, r_out + r_ev, self.steps) + r_in + r_rain + r_ev
                             + r_out)
        self._p_store, self._i_store, self._vol = p1, i1, v1
        self.day_deep = p_deep   # m over each pervious segment: link 1's recharge (coupling/recharge.py)
        self._last_in = r_in
        self._book(L, rt, dict(p0=p0, p1=p1, p_sup=p_sup, p_out=p_out, p_deep=p_deep, p_et=p_et, p_bnd=p_bnd,
                               p_mem=p_mem, i0=i0, i1=i1, i_sup=i_sup, i_out=i_out, i_et=i_et, i_bnd=i_bnd,
                               v0=v0, v1=v1, r_in=r_in, r_rain=r_rain, r_ev=r_ev, r_out=r_out, r_bnd=r_bnd,
                               took=took))
        return {r: L.today(f"hspf:outlet:{r}") for r in self.outlets}

    def _book(self, L, rt, x: dict):
        p_area, i_area = self.p_area, self.i_area
        # the land: each segment's column, then the basin's totals over the areas
        p_res = (x["p1"] - x["p0"]) - (x["p_sup"] - x["p_out"] - x["p_deep"] - x["p_et"])
        i_res = (x["i1"] - x["i0"]) - (x["i_sup"] - x["i_out"] - x["i_et"])
        supply = float(x["p_sup"] @ p_area + x["i_sup"] @ i_area)
        et = float(x["p_et"] @ p_area + x["i_et"] @ i_area)
        deep = float(x["p_deep"] @ p_area)
        outflow = float(x["p_out"] @ p_area + x["i_out"] @ i_area)
        stores = float((x["p1"] - x["p0"]) @ p_area + (x["i1"] - x["i0"]) @ i_area)
        L.enter("hspf:land:supply", supply)
        L.enter("hspf:land:et", et)
        L.enter("hspf:land:deep", deep)
        L.enter("hspf:land:outflow", outflow)
        L.enter("hspf:land:store_change", stores)
        L.enter("hspf:land:rounding", float(x["p_bnd"] @ p_area + x["i_bnd"] @ i_area))
        L.enter("hspf:land:excess", float(np.maximum(np.abs(p_res) - x["p_bnd"], 0.0) @ p_area
                                          + np.maximum(np.abs(i_res) - x["i_bnd"], 0.0) @ i_area))
        if self.cfg.get("deep"):
            rt.request(self.cfg["deep"], deep)

        # the routes: a reach inflow gives all of what was asked (HSPF adds it to IVOL; the links below check it),
        # a demand exit what the reach could give
        into = np.zeros(len(self.reaches))
        for route, i in self.inflow_at.items():
            want = rt.req.get(route, 0.0)
            into[self._in_reach[i]] += want
            r = f"route:{route}:"
            L.enter(r + "requested", want)
            L.enter(r + "delivered", want)
            L.enter(r + "shortfall", 0.0)
        dem = np.zeros(len(self.reaches))
        for route, i in self.demand_at.items():
            want, got = rt.req.get(route, 0.0), float(x["took"][i])
            dem[self._dem_reach[i]] += got
            r = f"route:{route}:"
            L.enter(r + "requested", want)
            L.enter(r + "delivered", got)
            L.enter(r + "shortfall", want - got)
        L.enter("hspf:routes:in", float(into.sum()))
        L.enter("hspf:routes:out", float(dem.sum()))

        # the reaches: each one's volume against its water
        r_in, r_rain, r_ev, r_out = x["r_in"], x["r_rain"], x["r_ev"], x["r_out"]
        dv = x["v1"] - x["v0"]
        r_res = dv - (r_in + r_rain - r_ev - r_out)
        L.enter("hspf:reaches:inflow", float(r_in.sum()))
        L.enter("hspf:reaches:precipitation", float(r_rain.sum()))
        L.enter("hspf:reaches:in", float(r_in.sum() + r_rain.sum()))
        L.enter("hspf:reaches:evaporation", float(r_ev.sum()))
        L.enter("hspf:reaches:outflow", float(r_out.sum()))
        L.enter("hspf:reaches:volume_change", float(dv.sum()))
        L.enter("hspf:reaches:rounding", float(x["r_bnd"].sum()))
        L.enter("hspf:reaches:excess", float(np.maximum(np.abs(r_res) - x["r_bnd"], 0.0).sum()))

        # the links: what each group of reaches took in is what the reaches above passed and the land's lines gave
        from_land = defaultdict(float)
        for ln in self.uci.land:
            if ln.kind == "PERLND":
                j = self.perlnd.index(ln.number)
                v = sum(x["p_mem"][m][j] * share for m, share in ln.members)
            else:
                j = self.implnd.index(ln.number)
                v = x["i_out"][j] * ln.members[0][1]
            from_land[ln.reach] += v * ln.area
        ri = self._ri
        on = r_out - dem   # what each reach passes on: its outflow but for its demand exits' water, which left
        passed = sum(on[ri[r]] for r in self.reaches if r not in self.outlets)
        excess = bound = 0.0
        for g in self.groups:
            above = {ln.reach for ln in self.uci.reach_lines if ln.target in g}
            took = sum(r_in[ri[r]] for r in g)
            gave = sum(on[ri[u]] for u in above) + sum(from_land[r] for r in g) + sum(into[ri[r]] for r in g)
            b = (sum(x["r_bnd"][ri[u]] + EPS_REACH * abs(dem[ri[u]]) for u in above)
                 + EPS_REACH * (sum(abs(r_in[ri[r]]) for r in g) + sum(abs(from_land[r]) for r in g)
                                + sum(abs(into[ri[r]]) for r in g)))
            bound += b
            excess += max(abs(took - gave) - b, 0.0)
        land_in = float(sum(from_land.values()))
        L.enter("hspf:links:from_land", land_in)
        L.enter("hspf:links:from_reaches", float(passed))
        L.enter("hspf:links:lost", outflow - land_in)     # what the MASS-LINK factors' rounding lost (made, if < 0)
        L.enter("hspf:links:rounding", bound)
        L.enter("hspf:links:excess", excess)

        # the outlets, onto their routes; the day's mean outflow of the reaches in the series
        for r in sorted(self.outlets):
            v = float(on[ri[r]])
            L.enter(f"hspf:outlet:{r}", v)
            rt.request(self.outlets[r], v)
        self.day_flow = {r: float(r_out[ri[r]]) / DAY for r in self.series_reaches}

        # HSPF's whole water: in (the land's supply and the rain on the reaches) is out (evapotranspiration,
        # evaporation, deep inflow, the outlets), the change in its stores and what the factors lost
        L.enter("hspf:in", supply + float(r_rain.sum()) + float(into.sum()))
        L.enter("hspf:rounding", L.today("hspf:land:rounding") + L.today("hspf:reaches:rounding") + bound)

    def declare(self, L):
        """The pairs and zeros the slot books every day."""
        L.pair("hspf:land:supply", ["hspf:land:outflow", "hspf:land:et", "hspf:land:deep", "hspf:land:store_change"],
               rtol=1e-12, bound="hspf:land:rounding")
        L.zero("hspf:land:excess")
        L.pair("hspf:reaches:in", ["hspf:reaches:outflow", "hspf:reaches:evaporation", "hspf:reaches:volume_change"],
               rtol=1e-12, bound="hspf:reaches:rounding")
        L.zero("hspf:reaches:excess")
        L.pair("hspf:reaches:inflow", ["hspf:links:from_land", "hspf:links:from_reaches", "hspf:routes:in"],
               rtol=1e-12, bound="hspf:links:rounding")
        L.zero("hspf:links:excess")
        L.pair("hspf:in", ["hspf:land:et", "hspf:reaches:evaporation", "hspf:land:deep", "hspf:land:store_change",
                           "hspf:reaches:volume_change", "hspf:links:lost", "hspf:routes:out"]
               + [f"hspf:outlet:{r}" for r in sorted(self.outlets)], rtol=1e-12, bound="hspf:rounding")
        if not self.cfg.get("deep") and not self.cfg.get("recharge"):
            L.zero("hspf:land:deep")
        for route in self.inflow_at:   # a reach inflow gives all of what was asked
            L.zero(f"route:{route}:shortfall")

    # ---------- saving and restarting (docs/design/hspf-slot.md, choice 9) ----------
    def save_state(self, folder: Path) -> None:
        """Everything the slot carries from one day to the next, into ``folder/hspf``: hspf-bmi's own saved run
        (``save_state``: HSPF's run to this pause, repeated exactly on load) and the reaches' inflow over the last day.
        The stores at the last midnight aren't saved: a loaded run reads them again at the same pause, word for
        word."""
        out = folder / "hspf"
        out.mkdir(parents=True)
        self.bmi.save_state(out / "bmi")
        if self.weather is not None:
            self.weather.save(out)
        (out / "slot.json").write_text(json.dumps({"last_in": [float(v).hex() for v in self._last_in]}))

    def restore(self, folder: Path) -> None:
        """Continue a run saved by ``save_state`` (folder is the saved run's): after the slot is set up, before the
        first day. hspf-bmi checks that the model's files, the time step and HSPF's build are the ones saved."""
        src = folder / "hspf"
        if not (src / "slot.json").exists():
            raise ValueError(f"the saved state in {folder} has no HSPF slot: it was saved from a run without [hspf]")
        meta = json.loads((src / "slot.json").read_text())
        if len(meta["last_in"]) != len(self.reaches):
            raise ValueError(f"[hspf]: the saved run has {len(meta['last_in'])} reaches, this run "
                             f"{len(self.reaches)}")
        self.bmi.load_state(src / "bmi")
        self._p_store, self._i_store, self._vol = self._stores()
        self._last_in = np.array([float.fromhex(v) for v in meta["last_in"]])

    def finalize(self):
        """hspf-bmi lets HSPF run on to the UCI's END and close its files."""
        if getattr(self, "bmi", None) is not None:
            b, self.bmi = self.bmi, None
            b.finalize()

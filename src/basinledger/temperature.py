"""Stream temperature: a reach heat balance (Andrew, Nov 6, 2026: "yes I like that"), each day during a coupled run
(``Stepper``, Dec 3, 2026) or after it (``stream_temperature``); both run the same day, ``reach_day``.

Each reach, each day, upstream first:

1. **Mixing.** The water entering the reach is mixed by volume (m3), each source at its temperature [A]:
   upstream reaches at the temperature this module gave them; lakes at ``5 + 0.75 x`` the day's air temperature
   (what SWAT+ gives any inflow that isn't a channel); water users' returns through point sources at their own
   temperature (the ledger's ``route:<point source>:heat_m3C`` over the water it is for, ``:heat_m3``), and returned
   water with no stated temperature (a utility plant's outfall, a user or site without one) at the ground's, the
   temperature groundwater takes below [A]: it has run through buried mains, sewers and a plant, and treated
   wastewater sits near it (Andrew, Dec 4, 2026); surface runoff, lateral flow and snowmelt at
   ``ch_temp.f90``'s lagged air temperatures (0.75 x the 5-, 10- and 2-day means, melt capped at 2.5 C); and
   **groundwater from MODFLOW 6 at a stated temperature**, by default the mean annual air temperature at the reach's
   station over the run [A] (shallow groundwater tracks the mean annual air temperature, typically within 1 to 2 C;
   Kurylyk and others 2014, to check). SWAT+'s own ``ch_temp`` can't do this step: no aquifer routine fills the
   groundwater term it reads (``hdsep%flo_gwsw``), and it mixes HRU water yields in mm with flows in m3/s.
2. **Heat exchange with the air** over the reach's travel time, by ``ch_temp``'s equilibrium-temperature method
   (Edinger and others 1974) and coefficients [A], integrated exactly (an exponential approach to the equilibrium
   temperature) where ``ch_temp`` takes one explicit step that overshoots it on long reaches: the exchange coefficient from wind and temperature, the
   equilibrium temperature from solar and long-wave radiation and the dew point, the flow's depth from the channel's
   geometry and ``hex_coef2``, travel time from the reach length and a Manning velocity at the day's inflow [A]
   (``travel_flow = "day"``; Andrew, Dec 12, 2026, on a reviewer's point). ``ch_temp`` takes its travel time from
   the rating curve at the Fuller and Peck peak rate (``sd_channel_sediment3.f90``, a sediment step's number), up to
   3.7 times the day's flow on a 1 km2 headwater; water that fast passes through too soon, and the reach's
   temperature moves too little toward the equilibrium (about a fifth of a summer day's warming lost on a headwater
   reach, little on a large river). ``travel_flow = "peak"`` keeps SWAT+'s basis, with a Manning velocity in place of
   the rating curve, which swatplus-bmi doesn't expose. The dew point is
   ``tave - (100 - RH%) / 5`` (Lawrence 2005); SWAT+'s ``tave - (1 - rhum) / 5`` takes RH as a fraction and sits
   about 100 times too close to the air temperature (``swat_dew_point`` uses it).
3. **Energy.** ``reach_heat_balance`` returns the heat each source brings, the heat exchanged and the heat leaving,
   in J relative to 0 C; they close by construction and a test holds them to it. Water at 0 C stays at least
   0.001 C (as ``ch_temp``); the heat that floor adds is returned too (ice isn't modelled). A loss to the aquifer
   leaves at the mixed temperature and doesn't change it. A temperature or heat that isn't a finite number stops the
   run, naming the reach and the day: it is never carried forward, written or read by a rule.

During the run it reads the models' values in memory and the day's ledger (``Stepper``; swatplus-bmi 0.20.0). After
the run it reads SWAT+'s printed outputs and ``ledger.csv``, and needs SWAT+ to print ``lsunit_wb`` and
``channel_sd`` daily (``print_daily``); they agree to the printed files' rounding (tests/test_temperature_in_run.py).
"""

from __future__ import annotations

import csv
import datetime as dt
import math
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass
class Coefficients:
    """``ch_temp``'s defaults (channel_data_module.f90, water_temperature_data)."""
    gw_temperature: float | None = None  # C; None: the station's mean annual air temperature over the run [A]
    sno_lag: int = 2
    surf_lag: int = 5
    lat_lag: int = 10
    surf_lag_coef: float = 0.75   # also snowmelt
    lat_lag_coef: float = 0.75
    hex_coef1: float = 0.75       # dew point
    hex_coef2: float = 1.5        # channel geometry
    ssff: float = 0.5             # shade
    travel_flow: str = "day"      # the flow the travel time is taken at: "day" (the day's inflow) [A] or "peak"
    #                               (SWAT+'s Fuller and Peck peak rate, as ch_temp)
    pk_rto: float = 1.0           # SWAT+'s peak rate ratio (sd_ch%pk_rto), for travel_flow = "peak" [A]
    swat_dew_point: bool = False
    heat_exchange: bool = True    # off: the mixed temperature only, for checks
    humidity_if_generated: float = 0.7  # relative humidity (fraction) where SWAT+ generates it [A]
    seepage_as_runoff: bool = True  # drains' seepage reaches the stream over land, at the runoff's temperature [A]

    def __post_init__(self):
        if self.travel_flow not in ("day", "peak"):
            raise ValueError(f"travel_flow is 'day' or 'peak'; got {self.travel_flow!r}")


def print_daily(project: Path, objects: list[str]):
    """Switch SWAT+'s daily print on for the given objects (``print.prt`` rows, e.g. ``lsunit_wb``), from the first
    day: ``nyskip`` (years not printed) is set to 0, since a balance or a heat balance needs every day, and the rows
    are read by their labels."""
    path = Path(project) / "print.prt"
    lines = path.read_text().splitlines()
    f = lines[2].split()
    if f and f[0] != "0":
        lines[2] = "  ".join(["0"] + f[1:])
    # SWAT+ 62.0.1 reads the object rows by position unless use_obj_labels (the csvout line's second flag) is y
    # (basin_print_codes_read.f90); by label, a row edited by its name is the row SWAT+ applies
    for i, ln in enumerate(lines[:-1]):
        if ln.split()[:1] == ["csvout"]:
            v = lines[i + 1].split()
            if len(v) >= 2 and v[1] != "y":
                v[1] = "y"
                lines[i + 1] = "  ".join(v)
            break
    for i, ln in enumerate(lines):
        f = ln.split()
        if f and f[0] in objects and len(f) == 5:
            lines[i] = f"{f[0]:<20s}{'y':>14s}{f[2]:>14s}{f[3]:>14s}{f[4]:>14s}"
    path.write_text("\n".join(lines) + "\n")


def _rows(path: Path, skip: int = 1):
    lines = Path(path).read_text().splitlines()
    head = lines[skip].split()
    rows = [ln.split() for ln in lines[skip + 1:] if ln.split()]
    if "jday" in head:  # SWAT+'s output files carry a units row under the header
        rows = [r for r in rows if r[0].lstrip("-").isdigit()]
    return head, rows


def _weather(swat: Path, name: str, humidity_if_generated: float) -> dict:
    """A station's daily series, keyed by date: tmax, tmin, solar (MJ/m2), relative humidity (fraction), wind (m/s),
    from the files ``weather-sta.cli`` names, and its latitude. A variable SWAT+ generates (``sim``) has no series:
    humidity then takes ``humidity_if_generated`` [A]; the others are needed."""
    lines = (swat / "weather-sta.cli").read_text().splitlines()
    head = lines[1].split()
    files = dict(zip(head, next(ln.split() for ln in lines[2:] if ln.split() and ln.split()[0] == name)))
    out, lat = {}, None
    for kind, cols in (("tmp", ("tmax", "tmin")), ("slr", ("slr",)), ("hmd", ("hmd",)), ("wnd", ("wnd",))):
        fname = files.get(kind, "sim")
        if fname in ("sim", "null"):
            if kind != "hmd":
                raise ValueError(f"station {name!r}: SWAT+ generates its {kind}; the heat balance needs a series")
            continue
        flines = (swat / fname).read_text().splitlines()
        lat = float(flines[2].split()[2])
        for ln in flines[3:]:
            f = ln.split()
            if not f:
                continue
            d = dt.date(int(f[0]), 1, 1) + dt.timedelta(days=int(f[1]) - 1)
            rec = out.setdefault(d, {})
            for c, v in zip(cols, f[2:]):
                rec[c] = float(v)
    for rec in out.values():
        rec.setdefault("hmd", humidity_if_generated)
    return {"lat": lat, "days": out}


def _solradmx(lat_deg: float, jday: int) -> float:
    """SWAT+'s maximum possible solar radiation, MJ/m2 (cli_clgen.f90)."""
    latr = math.radians(lat_deg)
    sd = math.asin(0.4 * math.sin((jday - 82.0) / 58.09))
    dd = 1.0 + 0.033 * math.cos(jday / 58.09)
    sdlat = -math.sin(latr) * math.tan(sd) / math.cos(latr)
    h = 0.0 if sdlat > 1 else math.acos(sdlat) if sdlat >= -1 else 3.1416
    ys, yc = math.sin(latr) * math.sin(sd), math.cos(latr) * math.cos(sd)
    return 30.0 * dd * (h * ys + yc * math.sin(h))


@dataclass
class Links:
    """SWAT+'s connections as the heat balance needs them, read from the project's own files by id, so names of any
    width work (``cha0075``, ``rtu00010``). ``down[b]``: [(body, share)] for each channel and reservoir; ``order``: the
    channels upstream first; ``land[c]``: [(landscape unit, surface share, lateral share)], the share of each unit's
    surface runoff and lateral flow that reaches channel ``c``; ``points``: point source -> channel."""
    channels: list[str]
    down: dict[str, list[tuple[str, float]]]
    order: list[str]
    land: dict[str, list[tuple[str, float, float]]]
    points: dict[str, str]


def _ls_units(swat: Path) -> dict[str, list[tuple[str, float]]]:
    """Each landscape unit's HRUs and their share of its area (``ls_unit.def``'s elements, ``ls_unit.ele``'s
    ``sub_frac``)."""
    from .salt import _elements
    ele = {}
    for ln in (swat / "ls_unit.ele").read_text().splitlines()[2:]:
        f = ln.split()
        if f and f[0].isdigit():
            ele[int(f[0])] = (f[2], int(f[3]), float(f[5]))
    hru_name = {}
    from .salt import _con
    for r in _con(swat / "hru.con"):
        hru_name[r["id"]] = r["name"]
    out = {}
    for ln in (swat / "ls_unit.def").read_text().splitlines()[3:]:
        f = ln.split()
        if not f or not f[0].isdigit():
            continue
        parts = []
        for e in _elements(f[4:]):
            typ, oid, frac = ele[e]
            if typ == "hru" and oid in hru_name:
                parts.append((hru_name[oid], frac))
        out[f[1]] = parts
    return out


def _links(swat: Path) -> Links:
    """Read the routing from the project's connection files (``chandeg.con``, ``reservoir.con``, ``rout_unit.con``
    with ``.def`` and ``.ele``, ``hru.con``, ``recall.con``), through the salt balance's reader (``salt.routing``):
    a body's downstream objects by their ids, each HRU's surface and lateral water to the channels as SWAT+ routes it
    (through routing units, nested ones included, or the HRU's own outputs), and each point source's channel. A
    landscape unit's water goes as its HRUs' does, weighted by their share of its area [A] (``lsunit_wb`` gives the
    unit's total, not each HRU's; exact where a unit's HRUs share one routing, as SWAT+'s editor writes them)."""
    from .salt import _con, routing
    chans = [r["name"] for r in _con(swat / "chandeg.con")]
    res = [r["name"] for r in _con(swat / "reservoir.con")] if (swat / "reservoir.con").exists() else []
    hrus = [r["name"] for r in _con(swat / "hru.con")]
    rt = routing(swat, hrus, chans, res, who="temperature")
    bodies = rt.bodies
    down = {bodies[b]: [(bodies[d], s) for d, s in rt.down[b]] for b in range(len(bodies))}
    order = [bodies[b] for b in rt.order if b < rt.n_channels]
    hidx = {h: i for i, h in enumerate(hrus)}
    share = {}
    for comp in ("sur", "lat"):
        hh, bb, ss = rt.land[comp]
        m = {}
        for h, b, s in zip(hh, bb, ss):
            m.setdefault(int(h), []).append((int(b), float(s)))
        share[comp] = m
    land: dict[str, list[tuple[str, float, float]]] = {c: [] for c in chans}
    for lsu, parts in _ls_units(swat).items():
        to = {}
        for hru, frac in parts:
            h = hidx[hru]
            for k, comp in enumerate(("sur", "lat")):
                for b, s in share[comp].get(h, []):
                    if b < rt.n_channels:
                        v = to.setdefault(bodies[b], [0.0, 0.0])
                        v[k] += frac * s
        for c, (s_sur, s_lat) in to.items():
            land[c].append((lsu, s_sur, s_lat))
    points = {p: bodies[b] for p, b in rt.points.items() if b < rt.n_channels}
    return Links(chans, down, order, land, points)


RHO_C = 1000.0 * 4186.0  # J m-3 K-1, water (as ch_temp)


def reach_heat_balance(parts, tave: float, rhum: float, wind: float, solar: float, solar_max: float, geo: dict,
                       q_in: float, q_out: float, area_ha: float, coef: Coefficients) -> dict:
    """One reach, one day. ``parts``: [(m3, C), ...], the water entering and its temperatures; the weather (air
    temperature C, relative humidity as a fraction, wind m/s, solar and its clear-sky maximum MJ/m2); the reach's
    geometry (``wd``, ``dp``, ``slp``, ``len`` km, ``mann``); its inflow and outflow (m3/s) and drainage area (ha).

    Returns the mixed temperature ``t_init``, the equilibrium temperature ``t_eq``, the outflow temperature
    ``t_out``, and the energy relative to 0 C (J): ``in_J`` brought by the sources, ``exchanged_J`` with the air
    (the surface flux integrated over the parcel's surface, V / depth, and its travel time), ``floor_J`` added by the
    0.001 C floor, and ``out_J`` leaving with the mixed volume. in + exchanged + floor = out."""
    vol = sum(v for v, _ in parts)
    in_j = RHO_C * sum(v * t for v, t in parts)
    t_init = in_j / (RHO_C * vol) if vol > 0 else 5.0 + 0.75 * tave
    dewpt = tave - (1.0 - rhum) / 5.0 if coef.swat_dew_point else tave - (100.0 - 100.0 * rhum) / 5.0
    tdx = min(dewpt * coef.hex_coef1, tave)
    t_md = (t_init + tdx) / 2.0
    ke_beta = 0.35 + 0.015 * t_md + 0.0012 * t_md ** 2
    f_wind = 9.2 + 0.46 * wind ** 2
    k_e = 4.48 + 0.05 * t_init + (ke_beta + 0.47) * f_wind                  # W m-2 K-1
    h_sr = 0.97 * (solar * 11.57) * (1.0 - coef.ssff)                       # MJ m-2 d-1 to W m-2
    e_a = 6.1275 * math.exp(17.62 * tave / (237.3 + tave)) * rhum
    cloud = 0.0 if solar_max < 1e-4 else 0.9 * (solar / solar_max) + 0.1
    e_atm = 0.74 + 0.0065 * e_a * (1.0 + 0.17 * cloud ** 2)
    h_atm = 0.96 * e_atm * 5.67e-8 * (tave + 273.15) ** 4
    t_eq = tdx + h_sr / k_e + (h_atm - 305.5 - 4.48 * tdx) / k_e
    if coef.travel_flow == "peak":                                          # Fuller and Peck peak rate, m3/s
        q_v = coef.pk_rto * (1.0 + 2.66 * (area_ha / 100.0) ** -0.3) * q_in
    else:
        q_v = q_in                                                          # the day's inflow, m3/s [A]
    wd, dp, slp = geo["wd"], geo["dp"], geo["slp"]
    dep = (max(q_v, 1e-6) * geo["mann"] / (wd * math.sqrt(slp))) ** 0.6 if slp > 0 else 0.1
    vc = max(0.01, max(q_v, 1e-6) / (wd * max(dep, 1e-3)))                 # Manning velocity, m/s [A]
    wid_chan = wd if wd >= 0.1 else wd * 0.25
    wid_flow = math.sqrt(((q_out / vc) * 2) / ((dp / coef.hex_coef2) / wid_chan)) if q_out > 0 else 0.0
    dep_flow = min(max(0.1, ((dp / coef.hex_coef2) / wid_chan) * wid_flow), dp * 2)
    tau = geo["len"] * 1000.0 / vc                                          # travel time, s
    # the exchange integrated over the travel time: dT/dt = k_e (T_eq - T) / (rho c d) gives an exponential approach
    # to T_eq. ch_temp takes one explicit step, k_e (T_eq - T) tau / (rho c d), which overshoots T_eq once tau is long
    # against rho c d / k_e (Osu_1hru's channel reached 90 C); the exact solution can't
    rate = k_e * tau / (RHO_C * dep_flow)
    dt_ex = (t_eq - t_init) * -math.expm1(-rate) if coef.heat_exchange else 0.0
    exchanged = RHO_C * vol * dt_ex                                         # J through the parcel's surface
    t = t_init + dt_ex
    floor = 0.0
    if t < 0.001:
        floor = RHO_C * vol * (0.001 - t)
        t = 0.001
    out = RHO_C * vol * t
    return {"t_init": t_init, "t_eq": t_eq, "t_out": t, "in_J": in_j, "exchanged_J": exchanged, "floor_J": floor,
            "out_J": out, "volume_m3": vol, "travel_s": tau, "depth_m": dep_flow}


@dataclass
class Reaches:
    """What the heat balance needs of the project, read once from its files: each channel's station, geometry and
    drainage area; the routing (``Links``); each landscape unit's area (m2) and HRUs with their share of its area; the
    channels each channel takes water from; whether a reservoir or lake feeds it; each station's latitude and gage
    files."""
    links: Links
    wst: dict[str, str]
    geo: dict[str, dict]
    area_ha: dict[str, float]
    lsu_area: dict[str, float]
    lsu_hrus: dict[str, list[tuple[str, float]]]
    ups_of: dict[str, list[tuple[str, float]]]
    has_lake: dict[str, bool]
    files: dict[str, dict[str, str]]

    @property
    def channels(self) -> list[str]:
        return self.links.channels


def reaches(swat: Path) -> Reaches:
    """Read the project's channels, routing units and stations (``chandeg.con``, ``hyd-sed-lte.cha``,
    ``channel-lte.cha``, ``ls_unit.def`` and ``.ele``, the connection files, ``weather-sta.cli``)."""
    swat = Path(swat)
    head, rows = _rows(swat / "chandeg.con")
    links = _links(swat)
    chans = links.channels
    wst = {r[1]: r[head.index("wst")] for r in rows}
    # each channel's geometry: chandeg.con's lcha row in channel-lte.cha names its hyd-sed-lte.cha row (cha_hyd)
    h2, r2 = _rows(swat / "hyd-sed-lte.cha")
    hyd = {r[0]: {k: float(r[h2.index(k)]) for k in ("wd", "dp", "slp", "len", "mann")} for r in r2}
    h3, r3 = _rows(swat / "channel-lte.cha")
    lte = {r[h3.index("id")]: r[h3.index("cha_hyd")] for r in r3}
    geo = {r[1]: hyd[lte[r[head.index("lcha")]]] for r in rows}
    area_ha = {r[1]: float(r[head.index("area")]) for r in rows}  # the channel's drainage area, for the peak rate
    col_of = set(chans)
    lsu_area = {}
    _, rl = _rows(swat / "ls_unit.def", skip=2)
    for r in rl:
        lsu_area[r[1]] = float(r[2]) * 1e4  # m2
    down = links.down
    ups_of = {c: [(x, s) for x, dn in down.items() for y, s in dn if y == c and x in col_of] for c in chans}
    has_lake = {c: any(y == c for x, dn in down.items() if x not in col_of for y, _ in dn) for c in chans}
    lines = (swat / "weather-sta.cli").read_text().splitlines()
    whead = lines[1].split()
    files = {}
    for ln in lines[2:]:
        f = ln.split()
        if f and f[0] in set(wst.values()):
            files[f[0]] = dict(zip(whead, f))
    return Reaches(links, wst, geo, area_ha, lsu_area, _ls_units(swat), ups_of, has_lake, files)


def _lagged(tave_on, d: dt.date, n: int) -> float:
    """The mean air temperature over day ``d`` and the ``n - 1`` days before it, as far back as there are days
    (``tave_on(date)`` is None where there's none)."""
    vals = []
    for k in range(n):
        t = tave_on(d - dt.timedelta(days=k))
        if t is None:
            break
        vals.append(t)
    return float(np.mean(vals))


SOURCES = ("upstream", "lakes", "surface", "lateral", "snowmelt", "groundwater", "returns")


def stated_temperature(where: str, v) -> list[float] | None:
    """A temperature stated in the config for returned water, C: one value, or 12 monthly values (January first).
    Returns the 12 months, or None when none is stated."""
    if v is None:
        return None
    months = [v] if isinstance(v, (int, float)) and not isinstance(v, bool) else v
    if not isinstance(months, list) or len(months) not in (1, 12) or not all(
            isinstance(t, (int, float)) and not isinstance(t, bool) and math.isfinite(t) and -5 <= t <= 100
            for t in months):
        raise ValueError(f"{where}: the returned water's temperature in C: one value or 12 monthly values, each "
                         f"between -5 and 100; got {v!r}")
    return [float(t) for t in months] * (12 if len(months) == 1 else 1)


DEFAULTED_SHARE = 0.5  # the report lists reach-days where returned water at the ground's temperature is over this


def defaulted(d, res: dict) -> list[list]:
    """The day's reaches where returned water with no stated temperature (at the ground's [A]) is more than half the
    reach's water: [date, channel, that water m3, the reach's water m3, share]. Where these are, the default decides
    the reach's temperature."""
    out = []
    for c, (r, _) in res.items():
        v = r.get("unstated_m3", 0.0)
        if v > 0 and r["volume_m3"] > 0 and v / r["volume_m3"] > DEFAULTED_SHARE:
            out.append([str(d), c, v, r["volume_m3"], v / r["volume_m3"]])
    return out


def write_defaulted(rows: list, path: str | Path):
    """temperature_defaulted.csv: the reach-days where returned water at the ground's temperature [A] is more than
    half the reach's water (``defaulted``), with the share."""
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "channel", "defaulted_m3", "reach_m3", "share"])
        for d, c, v, tot, share in rows:
            w.writerow([d, c, f"{v:.6g}", f"{tot:.6g}", f"{share:.4f}"])


class UnstatedReturnTemperature(UserWarning):
    """Water returned through a point source with no stated temperature: it enters the reach at the reach's [A]."""


def point_returns(points: dict, get, warned: set, day=None) -> dict:
    """One day's water returned through point sources, by channel: {c: (m3, m3 C stated, m3 the heat is for)}.

    ``points``: point source -> channel; ``get(account, default)``: the day's ledger entry. A point source's heat
    (``route:<p>:heat_m3C``) is for ``route:<p>:heat_m3`` of its water (a ledger from before Dec 4, 2026 has no
    ``heat_m3``: the heat is taken as for all of it). Water with none stated is warned of once per point source
    (``warned`` holds those already named) and takes the ground's temperature in ``reach_day``. Heat booked for some
    water that isn't a finite number is refused, naming the point source and ``day``."""
    out = {}
    for name, c in points.items():
        k = f"route:swat:point_source:{name}:"
        v = get(k + "delivered", math.nan)
        if not v > 0:
            continue
        h = get(k + "heat_m3C", math.nan)
        hv = get(k + "heat_m3", math.nan)
        if not math.isfinite(h):
            if math.isfinite(hv) and hv > 0:  # heat booked for this water, and it isn't a number
                raise ValueError(f"{day}: point source {name}: the heat stated for {hv!r} m3 of its water is {h!r}; "
                                 "the stream temperature stops here rather than carry it")
            h = hv = 0.0  # no heat booked today: none of its water has a stated temperature
        elif not math.isfinite(hv):  # an older ledger
            hv = v
        elif abs(hv - v) <= 1e-6 * v:  # the same water: SWAT+ gives back what it took in 4-byte reals
            h, hv = h * v / hv, v
        if hv < v and name not in warned:
            warned.add(name)
            warnings.warn(f"point source {name}: water returned into {c} with no stated temperature enters it at the "
                          "ground's temperature, groundwater's [A]; state the user's or site's temperature to carry "
                          "its own heat", UnstatedReturnTemperature,
                          stacklevel=3)
        vol, heat, stated = out.get(c, (0.0, 0.0, 0.0))
        out[c] = (vol + v, heat + h, stated + hv)
    return out
HEAT = ("in_J", "exchanged_J", "out_J", "floor_J")


def reach_day(R: Reaches, coef: Coefficients, d: dt.date, weather: dict, tave_on: dict, t_gw: dict, lat: dict,
              flow: dict, lsu_day: dict, gw: dict, seep_before: dict, returns: dict) -> dict:
    """Every reach on day ``d``, upstream first: the one day both the after-run module and the stepper run.

    ``weather[station]``: tmax, tmin (C), slr (MJ m-2), hmd (a fraction), wnd (m/s); ``tave_on[station](date)``: the
    mean air temperature that day, for ``ch_temp``'s lags; ``t_gw[station]``: groundwater's temperature, C;
    ``lat[station]``: its latitude;
    ``flow[c]``: (inflow, outflow), m3/s; ``lsu_day[unit]``: precip, snofall, snomlt, surq_gen, latq, mm over the
    unit; ``gw[c]``: groundwater into the channel (the ledger's ``exchange:<c>:applied``), m3; ``seep_before[c]``: the
    drains' seepage booked the day before (``exchange:<c>:seepage``), m3; ``returns[c]``: (m3, m3 C, m3) of the
    water returned through point sources, the heat stated for it and the water that heat is for; the rest takes the
    ground's temperature, groundwater's ``t_gw`` [A].

    Returns {channel: (heat balance, [(m3, C) per source in ``SOURCES`` order])}, the heat balance carrying
    ``unstated_m3``, the returned water at the ground's temperature. Raises ValueError, naming the reach and the day,
    where an input, the temperature or a heat term isn't a finite number."""
    out = {}
    temp_today = {}
    for c in R.links.order:
        st = R.wst[c]
        w = weather[st]
        tave = 0.5 * (w["tmax"] + w["tmin"])
        t_surf = max(0.01, _lagged(tave_on[st], d, coef.surf_lag)) * coef.surf_lag_coef
        t_lat = max(0.01, _lagged(tave_on[st], d, coef.lat_lag)) * coef.lat_lag_coef
        t_sno = min(2.5, max(0.01, _lagged(tave_on[st], d, coef.sno_lag))) * coef.surf_lag_coef
        t_lake = 5.0 + 0.75 * tave
        v_surf = v_lat = v_melt = 0.0  # the land's water into this reach, by the routing's shares
        for unit, s_sur, s_lat in R.links.land[c]:
            u = lsu_day.get(unit)
            if u is None:
                continue
            a = R.lsu_area.get(unit, 0.0)
            vs, vl = u["surq_gen"] / 1000 * a * s_sur, u["latq"] / 1000 * a * s_lat
            rain = max(u["precip"] - u["snofall"], 0.0)
            melt = u["snomlt"] / (u["snomlt"] + rain) if (u["snomlt"] + rain) > 0 else 0.0
            v_surf += (1 - melt) * vs
            v_lat += (1 - melt) * vl
            v_melt += melt * (vs + vl)
        v_gw = max(gw.get(c, 0.0), 0.0)
        # yesterday's seepage arrives today with the rest of the exchange (the one-day lag)
        v_seep = min(max(seep_before.get(c, 0.0), 0.0), v_gw) if coef.seepage_as_runoff else 0.0
        v_gw -= v_seep
        ups = R.ups_of[c]
        v_up = sum(flow[x][1] * 86400 * s for x, s in ups)
        t_up = (sum(flow[x][1] * 86400 * s * temp_today[x] for x, s in ups) / v_up) if v_up > 0 else 0.0
        v_in = flow[c][0] * 86400
        v_ret, heat_stated, v_stated = returns.get(c, (0.0, 0.0, 0.0))
        if not v_ret > 0:
            v_ret = heat_stated = v_stated = 0.0
        elif v_stated > v_ret:  # less delivered than the heat was stated for: the heat in proportion
            heat_stated, v_stated = heat_stated * v_ret / v_stated, v_ret
        v_stated = max(v_stated, 0.0)
        v_lake = max(v_in - v_up - v_surf - v_lat - v_melt - v_gw - v_seep - v_ret, 0.0) if R.has_lake[c] else 0.0
        parts = [(v_up, t_up), (v_lake, t_lake), (v_surf + v_seep, t_surf), (v_lat, t_lat), (v_melt, t_sno),
                 (v_gw, t_gw[st])]
        # returned water with no stated temperature at the ground's, groundwater's [A] (Andrew, Dec 4, 2026)
        t_ret = (heat_stated + (v_ret - v_stated) * t_gw[st]) / v_ret if v_ret > 0 else 0.0
        parts.append((v_ret, t_ret))
        bad = [f"{k} {v!r} m3 at {t!r} C" for k, (v, t) in zip(SOURCES, parts) if not (math.isfinite(v)
                                                                                         and math.isfinite(t))]
        # the flows and weather too: max() and min() pass a NaN by silently (max(0.01, nan) is 0.01)
        bad += [f"{k} {x!r}" for k, x in (("inflow", flow[c][0]), ("outflow", flow[c][1]),
                                         *((f"{k} at {st}", w[k]) for k in ("tmax", "tmin", "slr", "hmd", "wnd")))
                if not math.isfinite(x)]
        if bad:
            raise ValueError(f"{d}: reach {c}: water or weather that isn't a finite number ({'; '.join(bad)}); the "
                             "stream temperature stops here rather than carry it")
        jd = d.timetuple().tm_yday
        r = reach_heat_balance(parts, tave, w["hmd"], w["wnd"], w["slr"], _solradmx(lat[st], jd), R.geo[c],
                               flow[c][0], flow[c][1], R.area_ha[c], coef)
        bad = [f"{k} {r[k]!r}" for k in ("t_out", *HEAT) if not math.isfinite(r[k])]
        if bad:
            raise ValueError(f"{d}: reach {c}: {', '.join(bad)} isn't a finite number (air {tave!r} C, humidity "
                             f"{w['hmd']!r}, wind {w['wnd']!r} m/s, solar {w['slr']!r} MJ/m2, inflow {flow[c][0]!r} "
                             f"and outflow {flow[c][1]!r} m3/s); the stream temperature stops here rather than carry "
                             "it")
        r["unstated_m3"] = v_ret - v_stated  # returned water at the ground's temperature [A], for the report
        temp_today[c] = r["t_out"]
        out[c] = (r, parts)
    return out


def _station_files(swat: Path, R: Reaches, coef: Coefficients) -> tuple[dict, dict, dict]:
    """Each station's series from its gage files, groundwater's temperature (``coef.gw_temperature``, or the
    station's mean air temperature over its files' days [A]) and the station's latitude."""
    stations = {s: _weather(swat, s, coef.humidity_if_generated) for s in set(R.wst.values())}
    t_gw = {}
    for name, st in stations.items():
        days = [0.5 * (w["tmax"] + w["tmin"]) for w in st["days"].values()]
        t_gw[name] = coef.gw_temperature if coef.gw_temperature is not None else (
            float(np.mean(days)) if days else math.nan)
        if not math.isfinite(t_gw[name]):
            raise ValueError(f"station {name}: groundwater's temperature is {t_gw[name]!r} (its gage files hold "
                             f"{len(days)} days to average); state Coefficients.gw_temperature")
    return stations, t_gw, {name: st["lat"] for name, st in stations.items()}


def stream_temperature(run: str | Path, coef: Coefficients | None = None) -> dict:
    """Each channel's outflow temperature each day of a finished run (``run`` holds ``swatplus/`` and
    ``outputs/ledger.csv``), from SWAT+'s printed files. Returns {"dates": [...], "channels": [...], "temperature":
    array days x channels, C, "swat_ch_temp": SWAT+'s own ch_temp result for comparison, "sources": volumes by
    source, m3}. ``Stepper`` computes the same during the run, from the models' values in memory."""
    coef = coef or Coefficients()
    run = Path(run)
    swat = run / "swatplus"
    R = reaches(swat)
    chans = R.channels

    # SWAT+ outputs by day
    def daily(path, key_col, cols):
        h, rr = _rows(path)
        idx = {c: h.index(c) for c in cols}
        out = {}
        for r in rr:
            d = dt.date(int(r[3]), 1, 1) + dt.timedelta(days=int(r[0]) - 1)
            out.setdefault(d, {})[r[h.index(key_col)]] = {c: float(r[i]) for c, i in idx.items()}
        return out

    cha = daily(swat / "channel_sd_day.txt", "name", ["flo_in", "flo_out"])
    hc, rc = _rows(swat / "channel_sd_day.txt")
    swat_t = {}
    for r in rc:  # ch_temp's own result is the unlabeled column before water_temp (ch_out_d%temp)
        d = dt.date(int(r[3]), 1, 1) + dt.timedelta(days=int(r[0]) - 1)
        swat_t.setdefault(d, {})[r[hc.index("name")]] = float(r[-2])
    lsu = daily(swat / "lsunit_wb_day.txt", "name", list(LSU_COLUMNS))
    ledger, seep_made = {}, {}
    with open(run / "outputs" / "ledger.csv", newline="") as f:
        for r in csv.DictReader(f):
            d = dt.date.fromisoformat(r["date"])
            ledger[d] = {c: float(r[f"exchange:{c}:applied"]) for c in chans if f"exchange:{c}:applied" in r}
            seep_made[d] = {c: float(r[f"exchange:{c}:seepage"]) for c in chans if f"exchange:{c}:seepage" in r}
    dates = sorted(set(cha) & set(lsu) & set(ledger))
    # water returned into channels through point sources: volume, the heat stated (m3 C) and the water it is for
    returns, unstated = {}, set()
    if R.links.points:
        with open(run / "outputs" / "ledger.csv", newline="") as f:
            for r in csv.DictReader(f):
                def get(account, default, r=r):
                    v = r.get(account)
                    return default if v in (None, "") else float(v)
                d = dt.date.fromisoformat(r["date"])
                returns[d] = point_returns(R.links.points, get, unstated, d)
    stations, t_gw_of, lat = _station_files(swat, R, coef)

    def tave_of(st):
        def f(day):
            w = st["days"].get(day)
            return None if w is None else 0.5 * (w["tmax"] + w["tmin"])
        return f
    tave_on = {name: tave_of(st) for name, st in stations.items()}

    T = np.zeros((len(dates), len(chans)))
    S = np.zeros_like(T)
    rows_defaulted = []
    src = {k: np.zeros_like(T) for k in SOURCES}
    heat = {k: np.zeros_like(T) for k in HEAT}
    col = {c: j for j, c in enumerate(chans)}
    for i, d in enumerate(dates):
        res = reach_day(R, coef, d, {n: st["days"][d] for n, st in stations.items()}, tave_on, t_gw_of, lat,
                        {c: (v["flo_in"], v["flo_out"]) for c, v in cha[d].items()}, lsu[d], ledger[d],
                        seep_made.get(d - dt.timedelta(days=1), {}), returns.get(d, {}))
        rows_defaulted += defaulted(d.isoformat(), res)
        for c, (r, parts) in res.items():
            j = col[c]
            T[i, j] = r["t_out"]
            S[i, j] = swat_t.get(d, {}).get(c, np.nan)
            for k, (v, _) in zip(SOURCES, parts):
                src[k][i, j] = v
            for k in heat:
                heat[k][i, j] = r[k]
    return {"dates": [d.isoformat() for d in dates], "channels": chans, "temperature": T, "swat_ch_temp": S,
            "sources": src, "heat": heat, "groundwater_temperature": t_gw_of, "defaulted": rows_defaulted}


LSU_COLUMNS = ("precip", "snofall", "snomlt", "surq_gen", "latq")  # what the heat balance reads of lsunit_wb, mm


# swatplus-bmi's reads the stepper takes: the HRUs' day (0.20.0's three, and the generated reads of the printed
# hru_wb columns for precipitation and snowfall), the channels' flows and the gages' records
RUNOFF = "land_surface_water__runoff_volume_flux"           # m s-1, surq_gen
LATERAL = "soil_water__lateral_flow_volume_flux"            # m s-1, latq
MELT = "snowpack__melt_volume_flux"                         # m s-1, snomlt
HRU_READS = {"surq_gen": (RUNOFF, 86400000.0), "latq": (LATERAL, 86400000.0), "snomlt": (MELT, 86400000.0),
             "precip": ("hru_wb:precip", 1.0), "snofall": ("hru_wb:snofall", 1.0)}   # to mm a day
QIN = "channel_entrance_water_x-section__volume_flow_rate"
QOUT = "channel_exit_water_x-section__volume_flow_rate"
GAGES = {"tmax": ("tmp", "atmosphere_bottom_air__diurnal_max_of_temperature", 1.0),
         "tmin": ("tmp", "atmosphere_bottom_air__diurnal_min_of_temperature", 1.0),
         "slr": ("slr", "land_surface_radiation~incoming~shortwave__energy_flux", 0.0864),  # W m-2 to MJ m-2 d-1
         "hmd": ("hmd", "atmosphere_bottom_air_water~vapor__relative_saturation", 1.0),
         "wnd": ("wnd", "atmosphere_bottom_air_flow__reference_height_speed", 1.0)}


class Stepper:
    """Stream temperature during the run: ``reach_day`` each day, after MODFLOW 6, from the models' values in
    memory, where ``stream_temperature`` reads SWAT+'s printed files after the run.

    At start-up it reads the project's files once, as ``stream_temperature`` does: the channels, the routing units'
    HRUs and their shares (``ls_unit.def`` and ``.ele``), the routing, each station's gage files. From the gage
    files it takes the days before the run, for ``ch_temp``'s 2-, 5- and 10-day lags on the first days, and
    groundwater's temperature (``Coefficients.gw_temperature``, or the station's mean over its files' days [A]).

    Each day it reads, after SWAT+ and MODFLOW 6 have stepped:
    - each HRU's surface runoff, lateral flow, snowmelt, precipitation and snowfall (swatplus-bmi 0.20.0), summed to
      the routing units by each HRU's share of the unit's area, which is what SWAT+ prints in ``lsunit_wb``;
    - each channel's inflow and outflow;
    - each gage's record for the day (a gage SWAT+ generates humidity for takes ``humidity_if_generated`` [A]);
    - the ledger's groundwater into each channel (``exchange:<c>:applied``), yesterday's drain seepage
      (``exchange:<c>:seepage``) and water returned through point sources with its heat and the water the heat is
      for (``route:swat:point_source:<p>:delivered``, ``:heat_m3C``, ``:heat_m3``; ``point_returns``).

    It books the day's heat, summed over the reaches, as ``temperature:reaches:<term>`` (J relative to 0 C), paired
    so the ledger holds in + exchanged + floor = out every day, and refuses a day on which any reach's own terms
    don't close, or on which a reach's temperature or heat isn't a finite number (``reach_day``: nothing is written
    or kept that day). ``temperature`` holds the day's outflow temperature of each channel, which rules read the next
    day."""

    def __init__(self, swat_dir: Path, sw, start: dt.date, coef: Coefficients | None = None,
                 saved: dict | None = None):
        self.coef = coef or Coefficients()
        self.sw = sw
        missing = [v for v, _ in HRU_READS.values() if not sw.has(v)] + [v for v in (QIN, QOUT) if not sw.has(v)]
        if missing:
            raise ValueError(f"stream temperature during the run reads {', '.join(missing)}, which this swatplus-bmi "
                             "doesn't have: it needs swatplus-bmi 0.20.0 or later")
        swat_dir = Path(swat_dir)
        self.R = reaches(swat_dir)
        stations, self.t_gw, self.lat = _station_files(swat_dir, self.R, self.coef)
        # the routing units' HRUs on swatplus-bmi's hru grid, each with its share of the unit's area
        hrus = {h: i for i, h in enumerate(sw.names(RUNOFF))}
        units = [u for u, parts in self.R.lsu_hrus.items() if parts]
        self.units = units
        self.W = np.zeros((len(units), len(hrus)))
        for k, u in enumerate(units):
            for h, frac in self.R.lsu_hrus[u]:
                if h not in hrus:
                    raise ValueError(f"routing unit {u}: HRU {h} isn't on swatplus-bmi's hru grid")
                self.W[k, hrus[h]] += frac
        chans = self.R.channels
        self.ch = np.array([sw.names(QOUT).index(c) for c in chans])
        self.ch_in = np.array([sw.names(QIN).index(c) for c in chans])
        # each station's gage on each record's grid, by the gage file weather-sta.cli names
        self.gage = {}
        for st in stations:
            files = self.R.files[st]
            g = {}
            for key, (kind, var, _) in GAGES.items():
                fname = files.get(kind, "sim")
                if fname in ("sim", "null"):
                    if kind != "hmd":
                        raise ValueError(f"station {st!r}: SWAT+ generates its {kind}; the heat balance needs a series")
                    g[key] = None
                    continue
                names = sw.names(var)
                if fname not in names:
                    raise ValueError(f"station {st!r}: gage {fname!r} isn't on swatplus-bmi's {kind} grid")
                g[key] = names.index(fname)
            self.gage[st] = g
        n_lag = max(self.coef.sno_lag, self.coef.surf_lag, self.coef.lat_lag)
        if saved is not None:
            self.history = {st: {dt.date.fromisoformat(d): t for d, t in h.items()} for st, h in saved["history"].items()}
            self.seep_before = dict(saved["seepage"])
            self.temperature = dict(saved["temperature"])
            self.rows = [list(r) for r in saved["rows"]]
            self.unstated = set(saved.get("unstated", ()))  # point sources already warned of
            self.defaulted = [list(r) for r in saved.get("defaulted", [])]
        else:  # the days before the run, from the gage files, for the lags on the first days
            self.history = {}
            for st, w in stations.items():
                days = [start - dt.timedelta(days=k) for k in range(1, n_lag)]
                self.history[st] = {d: 0.5 * (w["days"][d]["tmax"] + w["days"][d]["tmin"])
                                    for d in days if d in w["days"]}
            self.seep_before = {}
            self.temperature = {}
            self.rows = []
            self.unstated = set()
            self.defaulted = []  # reach-days where the ground's temperature decides (``defaulted``)
        self.n_lag = n_lag

    def declare(self, L):
        """The day's heat terms, summed over the reaches, paired in the ledger."""
        k = "temperature:reaches:"
        L.pair(k + "out_J", [k + "in_J", k + "exchanged_J", k + "floor_J"], rtol=1e-9)

    def _weather(self) -> dict:
        used = {GAGES[k][1] for g in self.gage.values() for k, i in g.items() if i is not None}
        got = {var: self.sw.get(var) for var in used}  # a record no station has a gage for isn't on swatplus-bmi
        out = {}
        for st, g in self.gage.items():
            w = {}
            for key, (_, var, f) in GAGES.items():
                w[key] = self.coef.humidity_if_generated if g[key] is None else float(got[var][g[key]]) * f
            out[st] = w
        return out

    def day(self, L, d: dt.date) -> dict:
        """Day ``d``, after SWAT+ and MODFLOW 6. Returns {channel: (heat balance, sources)}."""
        R, sw = self.R, self.sw
        weather = self._weather()
        for st, w in weather.items():
            self.history[st][d] = 0.5 * (w["tmax"] + w["tmin"])
        tave_on = {st: h.get for st, h in self.history.items()}
        per_unit = {k: self.W @ (sw.get(var) * f) for k, (var, f) in HRU_READS.items()}
        lsu_day = {u: {k: float(v[i]) for k, v in per_unit.items()} for i, u in enumerate(self.units)}
        q_in, q_out = sw.get(QIN)[self.ch_in], sw.get(QOUT)[self.ch]
        flow = {c: (float(q_in[j]), float(q_out[j])) for j, c in enumerate(R.channels)}
        gw = {c: L.today(f"exchange:{c}:applied") for c in R.channels}
        returns = point_returns(R.links.points, L.today, self.unstated, d)
        res = reach_day(R, self.coef, d, weather, tave_on, self.t_gw, self.lat, flow, lsu_day, gw, self.seep_before,
                        returns)
        tot = dict.fromkeys(HEAT, 0.0)
        bad = []
        for c, (r, _) in res.items():
            if abs(r["in_J"] + r["exchanged_J"] + r["floor_J"] - r["out_J"]) > 1e-9 * max(abs(r["out_J"]), 1.0):
                bad.append(c)
            for k in HEAT:
                tot[k] += r[k]
        if bad:
            raise AssertionError(f"{d}: the heat balance doesn't close in {', '.join(bad[:5])}")
        for k, v in tot.items():
            L.enter(f"temperature:reaches:{k}", v)
        self.seep_before = {c: L.today(f"exchange:{c}:seepage") for c in R.channels}
        self.temperature = {c: res[c][0]["t_out"] for c in R.channels}
        self.rows.append([d.isoformat(), *(self.temperature[c] for c in R.channels)])
        self.defaulted += defaulted(d.isoformat(), res)
        for st, h in self.history.items():  # only the lags' days are kept
            for old in [x for x in h if (d - x).days >= self.n_lag - 1]:
                del h[old]
        return res

    def state(self) -> dict:
        return {"history": {st: {x.isoformat(): t for x, t in h.items()} for st, h in self.history.items()},
                "seepage": self.seep_before, "temperature": self.temperature, "rows": self.rows,
                "unstated": sorted(self.unstated), "defaulted": self.defaulted}

    def result(self) -> dict:
        """The run's temperatures so far, as ``stream_temperature`` gives them (dates, channels, temperature)."""
        return {"dates": [r[0] for r in self.rows], "channels": self.R.channels, "defaulted": self.defaulted,
                "temperature": np.array([r[1:] for r in self.rows], float).reshape(len(self.rows),
                                                                                   len(self.R.channels))}


def write(result: dict, path: str | Path):
    """temperature.csv: date, then one column per channel, C."""
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", *result["channels"]])
        for d, row in zip(result["dates"], result["temperature"]):
            w.writerow([d, *(f"{v:.4f}" for v in row)])

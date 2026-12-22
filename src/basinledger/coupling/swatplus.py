"""SWAT+ through swatplus-bmi: project edits an example needs, and the daily reads and sets the driver uses.

The edits add objects to a copy of a SWAT+ project before it starts: water allocation places of use (withdrawals from
a channel, set daily through ``place-of-use_water__demand_volume_flow_rate``) and daily point sources (recall objects,
set daily through ``point-source_water__volume_flow_rate``). They follow the input readers of SWAT+ 62.0.1
(water_allocation_read.f90, recall_read.f90), as swatplus-bmi's tests do. Places of use are of type "out": SWAT+
delivers their water nowhere, so it leaves SWAT+ and the driver places it.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np

DEMAND = "place-of-use_water__demand_volume_flow_rate"        # m3 s-1, set for the next day
WITHDRAWN = "place-of-use_water__withdrawal_volume_flow_rate"  # m3 s-1, what SWAT+ took
POINT = "point-source_water__volume_flow_rate"           # m3 s-1, set for the next day
QOUT = "channel_exit_water_x-section__volume_flow_rate"
AQU_OUT = "aquifer_water~outgoing__volume_flow_rate"
DEPTH = "channel_water__depth"                                   # m, swatplus-bmi 0.2.0
GW_EXCHANGE = "channel_water__groundwater_exchange_volume_flow_rate"  # m3 s-1, positive into the channel, 0.2.0

# A species' or a point source's field's word in swatplus-bmi's names (0.25.0's ``sp_word`` and ``rcf_word``): SWAT+'s
# code spelled out by CSDMS Standard Names (``point-source_water_nitrate-as-nitrogen__mass_flow_rate``). A salt the
# table doesn't know keeps its code, as swatplus-bmi does.
WORD = {"so4": "sulfate", "ca": "calcium", "mg": "magnesium", "na": "sodium", "k": "potassium", "cl": "chloride",
        "co3": "carbonate", "hco3": "bicarbonate", "no3": "nitrate-as-nitrogen", "solp": "phosphorus~soluble",
        "sed": "sediment", "orgn": "nitrogen~organic", "sedp": "phosphorus~organic", "nh3": "ammonium-as-nitrogen",
        "no2": "nitrite-as-nitrogen", "chla": "chlorophyll-a", "cbod": "carbonaceous-biochemical-oxygen-demand",
        "dox": "oxygen~dissolved", "san": "sediment_sand", "sil": "sediment_silt", "cla": "sediment_clay",
        "sag": "sediment_aggregate~small", "lag": "sediment_aggregate~large", "grv": "sediment_gravel"}


def word(x: str) -> str:
    """SWAT+'s code for a species or a point source's field (``no3``, ``sed``) as swatplus-bmi's names spell it."""
    return WORD.get(x, x)


def point_load(x: str) -> str:
    """The point source's load of ``x`` (kg s-1, set for the next day), by SWAT+'s code."""
    return f"point-source_water_{word(x)}__mass_flow_rate"


def _swatplus_bmi_version() -> tuple[int, int]:
    from importlib.metadata import version
    major, minor = (int(x) for x in version("swatplus-bmi").split(".")[:2])
    return major, minor


def has_groundwater_exchange() -> bool:
    """Whether the installed swatplus-bmi sets a channel's groundwater exchange directly (0.2.0 and later). Earlier
    versions route the exchange through a point source and a water allocation place of use per channel."""
    return _swatplus_bmi_version() >= (0, 2)


def places_of_use_fixed() -> bool:
    """Whether the installed swatplus-bmi patches SWAT+'s place of use (0.14.0 and later). SWAT+ 62.0.1's
    wallo_withdraw.f90 sizes a withdrawal from ``pou(ipou)%pod(ipod)%duty``, with ``ipou`` the place's position in
    its point of diversion's list and ``ipod`` the point of diversion's number. So a place of use on any channel but
    the first takes nothing, or a stray value past the end of an array, and places sharing a channel take each other's
    demands. Found on the Rappahannock study's intakes (Nov 24, 2026)."""
    return _swatplus_bmi_version() >= (0, 14)


ROUTING_FIXES = ("none", "muskingum_daily")  # swatplus-bmi 0.18.0's routing_fix, given to SWAT+ at its start


def has_routing_fix() -> bool:
    """Whether the installed swatplus-bmi takes ``routing_fix`` in its start file (0.18.0 and later):
    ``"muskingum_daily"`` fixes SWAT+ 62.0.1's daily Muskingum routing (``rte_cha`` 1), which resets the stability
    substeps so every reach delays about 0.6 day whatever its K. It touches daily Muskingum only."""
    return _swatplus_bmi_version() >= (0, 18)


CHANNEL_SURFACES = ("swat", "land")  # swatplus-bmi's channel_surface (its patch 0006), given to SWAT+ at its start


def has_channel_surface() -> bool:
    """Whether the installed swatplus-bmi takes ``channel_surface`` in its start file: ``"land"`` puts no rain or
    evaporation on a channel, whose footprint SWAT+ 62.0.1 also counts as its HRUs' land (swatplus-bmi's patch 0006).
    Released in 0.23.0, Basin Ledger's floor; a checkout of its branch from before the release still says 0.22.0,
    so the start file's reader is asked too."""
    if _swatplus_bmi_version() >= (0, 23):
        return True
    try:
        import inspect

        from swatplus_bmi import SwatPlusBmi
        return '"channel_surface"' in inspect.getsource(SwatPlusBmi.initialize)
    except (ImportError, OSError, TypeError):
        return False


def has_warm_start() -> bool:
    """Whether the installed swatplus-bmi's ``load_state`` takes ``parameters="own"``: a warm start that keeps a saved
    state's storages and this run's parameters (swatplus-bmi PR 22, after 0.18.0). Read from the signature, not the
    version, so an unreleased build that has it is found."""
    import inspect
    from swatplus_bmi import SwatPlusBmi
    return "parameters" in inspect.signature(SwatPlusBmi.load_state).parameters


def write_start_file(path: Path, project: Path, **options: str) -> Path:
    """swatplus-bmi's start file (0.17.0 and later), a TOML file given to ``initialize`` in place of the project
    folder: the project, then each option given, in order (``held_lateral``, ``routing_fix``,
    ``channel_surface``). Paths written
    POSIX-style, so Windows' backslashes aren't read as TOML escapes."""
    path = Path(path)
    path.write_text(f'project = "{Path(project).resolve().as_posix()}"\n'
                    + "".join(f'{k} = "{v}"\n' for k, v in options.items()))
    return path


RESERVOIR = "res:"  # a place of use's source written "res:<reservoir>" draws from that reservoir, else a channel


def place_source(source: str) -> tuple[str, str]:
    """A place of use's source as SWAT+'s point of diversion type and the object's name: ("cha", "cha01") or
    ("res", "res01") for "res:res01"."""
    return ("res", source[len(RESERVOIR):]) if source.startswith(RESERVOIR) else ("cha", source)


def ponded_hrus(project: Path) -> set[str]:
    """The HRUs ``hru-data.hru`` gives a surface storage (``surf_stor`` not null): wetlands and paddies, whose
    irrigation SWAT+ puts into the ponded water (swatplus-bmi 0.15.0 refuses irrigation set on them)."""
    f = Path(project) / "hru-data.hru"
    lines = [x.split() for x in f.read_text().splitlines()[1:] if x.strip()] if f.exists() else []
    if not lines or "surf_stor" not in lines[0]:
        return set()
    i, n = lines[0].index("surf_stor"), lines[0].index("name")
    return {r[n] for r in lines[1:] if len(r) > i and r[i].lower() != "null"}


def septic_land_uses(project: Path) -> list[str]:
    """The land uses in ``landuse.lum`` with a septic system (its ``sep`` column not null)."""
    f = Path(project) / "landuse.lum"
    if not f.exists():
        return []
    lines = [x.split() for x in f.read_text().splitlines()[1:] if x.strip()]
    if not lines or "sep" not in lines[0]:
        return []
    i = lines[0].index("sep")
    return [r[0] for r in lines[1:] if len(r) > i and r[i].lower() != "null"]


def places_of_use_problems(uses: list[tuple[str, str]]) -> list[str]:
    """What an older SWAT+ would get wrong in places of use [(name, source), ...]: with swatplus-bmi before 0.14.0,
    only places of use on one channel or reservoir take their own demands (``places_of_use_fixed``)."""
    sources = list(dict.fromkeys(src for _, src in uses))
    if len(sources) <= 1 or places_of_use_fixed():
        return []
    major, minor = _swatplus_bmi_version()
    names = [place_source(x)[1] for x in sources]
    named = ", ".join(names[:5]) + (", ..." if len(names) > 5 else "")
    return [(f"places of use on {len(sources)} channels or reservoirs ({named}) need swatplus-bmi 0.14.0 or later "
             f"(installed: {major}.{minor}): SWAT+ 62.0.1 gives a place of use on any point of diversion but the "
             "first another's demand or none (wallo_withdraw.f90), which 0.14.0 patches")]


def add_places_of_use(project: Path, uses: list[tuple[str, str]], rate_max: float = 100.0):
    """Water allocation places of use, each taking from one channel or reservoir: [(name, source), ...], the source a
    channel's name or "res:<reservoir>" (``place_source``).

    Several places of use on one channel or reservoir share its point of diversion, which lists them in the order
    given here, and SWAT+ serves them in that order: the first takes its demand, the next what it asks of what is
    left, and so on, so the first listed is the senior (wallo_control.f90). Each gets its own demand only with
    swatplus-bmi 0.14.0 or later (``places_of_use_fixed``). A channel's places of use take from its outflow after
    routing (sd_channel_control3.f90); a reservoir's from its storage after the day's inflow and before its release
    (res_control.f90), nothing left below the reservoir's minimum (``const_min``, 0 here)."""
    project = Path(project)
    cio = (project / "file.cio").read_text().splitlines()
    cio = ["water_rights      place_of_use.wro  point_of_diver.wro  null" if l.startswith("water_rights") else l
           for l in cio]
    (project / "file.cio").write_text("\n".join(cio) + "\n")
    objects = {"cha": _channels(project), "res": _reservoirs(project)}
    for name, src in uses:
        typ, obj = place_source(src)
        if obj not in objects[typ]:
            raise ValueError(f"place of use {name}: no {'channel' if typ == 'cha' else 'reservoir'} {obj!r} in the "
                             f"SWAT+ project ({'chandeg.con' if typ == 'cha' else 'reservoir.con'})")
    pou = [f"place_of_use.wro: {len(uses)} places of use (Basin Ledger)", str(len(uses)),
           "num name typ typ_num pods pors dtbl_mx rate_max dtbl_pod_fr dtbl_por_fr"]
    # SWAT+ keeps one point of diversion per channel or reservoir (sd_ch%wallo_pod, res_ob%wallo_pod), so the places
    # of use on one share it
    order = list(dict.fromkeys(src for _, src in uses))

    def where(src):
        typ, obj = place_source(src)
        return obj, typ, objects[typ].index(obj) + 1

    for i, (name, src) in enumerate(uses, 1):
        obj, typ, num = where(src)
        pou.append(f"{i} {name} out {i} 1 0 null {rate_max} null null")
        pou.append(f"1 {order.index(src) + 1} {obj} {typ} {num} null 0 null 0.0 null 1000000. 1.0 n")
    pod = ["point_of_diver.wro: one per channel or reservoir (Basin Ledger)", str(len(order)),
           "num name typ typ_num pous pou_num pou_name pod_num typ typ_num right"]
    for k, src in enumerate(order, 1):
        obj, typ, num = where(src)
        mine = [(i, name) for i, (name, s) in enumerate(uses, 1) if s == src]
        pod.append(f"{k} {obj} {typ} {num} {len(mine)} "
                   + " ".join(f"{i} {name} 1 out {i} senior" for i, name in mine))
    (project / "place_of_use.wro").write_text("\n".join(pou) + "\n")
    (project / "point_of_diver.wro").write_text("\n".join(pod) + "\n")


def add_point_sources(project: Path, sources: list[tuple[str, str]]):
    """Daily point sources (recall objects), zero flow in the files: [(name, destination), ...], the destination a
    channel or "res:<reservoir>" (``place_source``): SWAT+ routes the recall object's water to it, and a reservoir
    takes it with its other inflow (command.f90)."""
    project = Path(project)
    start, end = _period(project)
    objects = {"cha": _channels(project), "res": _reservoirs(project)}
    for name, dest in sources:
        typ, obj = place_source(dest)
        if obj not in objects[typ]:
            raise ValueError(f"point source {name}: no {'channel' if typ == 'cha' else 'reservoir'} {obj!r} in the "
                             f"SWAT+ project ({'chandeg.con' if typ == 'cha' else 'reservoir.con'})")
    created = not (project / "recall.con").exists()
    if created:
        _no_recalls_yet(project, next((d for _, d in sources if place_source(d)[0] == "cha"), objects["cha"][0]))
    con = (project / "recall.con").read_text().splitlines()
    hdr = con[:2]
    template = con[2].split()
    # the project's own point sources (its recall objects, e.g. sewer plants from their records) stay as they are,
    # first; Basin Ledger's are added after them. Only those object.cnt counts are SWAT+'s (a project may carry a
    # recall.con it doesn't use, object.cnt's rec 0, as Osu_1hru does)
    cnt = (project / "object.cnt").read_text().splitlines()
    n_own = int(cnt[2].split()[11])
    own = [] if created else [ln for ln in con[2:] if ln.split()][:n_own]
    own_rec = ([ln for ln in (project / "recall.rec").read_text().splitlines()[2:] if ln.split()]
               if own else [])
    clash = sorted({ln.split()[1] for ln in own} & {n for n, _ in sources})
    if clash:
        raise ValueError(f"point sources {clash} are already the SWAT+ project's own (recall.con): Basin Ledger's "
                         "need other names")
    rows = list(own)
    for i, (name, dest) in enumerate(sources, 1):
        f = list(template)
        typ, obj = place_source(dest)
        k = len(own) + i
        f[0], f[1], f[2], f[7] = str(k), name, str(k), str(len(own_rec) + i)
        f[13], f[14] = ("sdc" if typ == "cha" else "res"), str(objects[typ].index(obj) + 1)
        rows.append("  ".join(f))
    (project / "recall.con").write_text("\n".join(hdr + rows) + "\n")
    f = cnt[2].split()  # name ls_area tot_area obj hru lhru rtu mfl aqu cha res rec ...
    old = int(f[11])
    f[3] = str(int(f[3]) + len(own) + len(sources) - old)
    f[11] = str(len(own) + len(sources))
    cnt[2] = "  ".join(f)
    (project / "object.cnt").write_text("\n".join(cnt) + "\n")
    rec = ((project / "recall.rec").read_text().splitlines()[:2] + own_rec if own
           else ["recall.rec: daily point sources (Basin Ledger)", "NUM     NAME    TYPE     FNAME"])
    for i, (name, dest) in enumerate(sources, 1):
        typ, ch = place_source(dest)
        typ = "sdc" if typ == "cha" else "res"
        rec.append(f"   {len(own_rec) + i}    {name}      1    {name}.rec")
        lines = [f"{name}.rec: daily point source, zero in the file; set daily through BMI", "14",
                 "jday mo day_mo yr ob_typ ob_name flo sed orgn sedp no3 solp chla nh3 no2 "
                 "cbod dox san sil cla sag lag grv temp"]
        d = start
        while d <= end:
            lines.append(f"{d.timetuple().tm_yday} {d.month} {d.day} {d.year} {typ} {ch} 0 " + " ".join(["0"] * 17))
            d += dt.timedelta(days=1)
        (project / f"{name}.rec").write_text("\n".join(lines) + "\n")
    (project / "recall.rec").write_text("\n".join(rec) + "\n")


def _no_recalls_yet(project: Path, channel: str):
    """A project with no point sources: write recall.con with one template row (at the channel's position and
    station) and name it in file.cio (the recall line, and recall.con in the connect line's ninth place, as SWAT+
    62.0.1's readcio_read.f90 reads them)."""
    lines = (project / "chandeg.con").read_text().splitlines()
    head = lines[1].split()
    row = next(ln.split() for ln in lines[2:] if ln.split() and ln.split()[1] == channel)
    get = dict(zip(head, row))
    (project / "recall.con").write_text(
        "recall.con: point sources (Basin Ledger)\n"
        "      NUMB    NAME    GIS_ID    AREA_HA      LAT     LONG       ELEV    RECALL     WST   CONSTIT  OVERFLOW  "
        "RULESET OUT_TOT OBTYP_OUT1 HTYPNO_OUT1  HTYP_OUT1  FRAC_OUT1\n"
        f"         1  template      1        0.000    {get['lat']}   {get['lon']}     {get['elev']}      1    "
        f"{get['wst']}         0         0        0       1         sdc          {get['id']}        tot     1.0000\n")
    cio = (project / "file.cio").read_text().splitlines()
    for i, ln in enumerate(cio):
        f = ln.split()
        if f[:1] == ["connect"]:
            while len(f) < 10:
                f.append("null")
            f[9] = "recall.con"
            cio[i] = "  ".join(f)
        elif f[:1] == ["recall"]:
            cio[i] = "recall            recall.rec"
    (project / "file.cio").write_text("\n".join(cio) + "\n")


def aquifer_pass_through(project: Path):
    """SWAT+'s aquifers keep the recharge they get and return none of it (no return flow, revap or deep recharge),
    for two-way coupling, where MODFLOW 6 handles groundwater. SWAT+ 62.0.1 (aqu_1d_control.f90) returns flow when
    the depth to water is at or above flo_min (m) and allows revap above revap_min (m), so both are set to a depth the
    water table can't reach (-1e6 m); rchg_dp is zero.

    Their soluble P too: SWAT+ 62.0.1 sends an aquifer's channels soluble P of the day's recharge volume times the
    aquifer's concentration (``aqu_d%minp = hin%flo * aqu_dat%minp / 1000``, ``hd(1)%solp``), whether or not any
    water flows out, so with return flow off a project with ``sol_p`` above zero (aquifer.aqu, ``aqu_dat%minp``) put
    phosphorus in its channels with no water, and in two-way mode MODFLOW 6's base flow is where groundwater P comes
    from. ``sol_p`` is set to zero. Its nitrate leaves only with return flow and seepage (``conc_no3 * flo``), so with
    both off its recharge nitrate stays in the aquifer's store, as its water does."""
    path = Path(project) / "aquifer.aqu"
    lines = path.read_text().splitlines()
    cols = lines[1].split()
    i_flo, i_rev, i_dp = cols.index("flo_min"), cols.index("revap_min"), cols.index("rchg_dp")
    i_p = AQUIFER_SOLP_COLUMN if len(cols) > AQUIFER_SOLP_COLUMN else None
    out = lines[:2]
    for l in lines[2:]:
        f = l.split()
        if not f:
            continue
        f[i_flo] = f[i_rev] = "-1000000.0"
        f[i_dp] = "0.0"
        if i_p is not None:
            f[i_p] = "0.0"
        out.append("  ".join(f))
    path.write_text("\n".join(out) + "\n")


# aquifer.aqu's soluble P column, by position as SWAT+ 62.0.1 reads it (aqu_read.f90 into aquifer_database: id,
# name, init, flo, dep_bot, dep_wt, no3, minp...), whatever the header calls it (the editor writes sol_p)
AQUIFER_SOLP_COLUMN = 7

# calibration.cal parameters that would undo aquifer_pass_through once SWAT+ applies them
PASS_THROUGH_UNDONE = ("flo_min", "revap_min", "rchg_dp", "chk", "minp_init")


def coupling_problems(project: Path, two_way: bool) -> list[str]:
    """What in a SWAT+ project (the run's copy, after its parameters are written) would make it fight MODFLOW 6.

    - a daily time step (``time.sim`` step 0), since Basin Ledger steps one day at a time;
    - two-way: the aquifers pass recharge through, and nothing in ``calibration.cal`` (applied after aquifer.aqu)
      turns their return flow, revap or deep recharge back on;
    - two-way: no channel transmission loss (``k`` in ``hyd-sed-lte.cha``): the stream-aquifer exchange is MODFLOW
      6's, and SWAT+'s own seepage would go to an aquifer that passes nothing on;
    - two-way: nothing drawn from SWAT+'s aquifers (``aquifer_withdrawals``)."""
    project = Path(project)
    out = []
    step = (project / "time.sim").read_text().splitlines()[2].split()[4]
    if int(step) != 0:
        out.append(f"time.sim: step {step}; Basin Ledger needs a daily time step (0)")
    if not two_way:
        return out
    lines = (project / "aquifer.aqu").read_text().splitlines()
    cols = lines[1].split()
    for ln in lines[2:]:
        f = ln.split()
        if f and (float(f[cols.index("flo_min")]) > -1e5 or float(f[cols.index("revap_min")]) > -1e5
                  or float(f[cols.index("rchg_dp")]) != 0.0):
            out.append(f"aquifer.aqu: {f[1]} doesn't pass recharge through (flo_min, revap_min, rchg_dp)")
            break
        if f and len(f) > AQUIFER_SOLP_COLUMN and float(f[AQUIFER_SOLP_COLUMN]) != 0.0:
            out.append(f"aquifer.aqu: {f[1]} has soluble P ({cols[AQUIFER_SOLP_COLUMN]} "
                       f"{f[AQUIFER_SOLP_COLUMN]}), which SWAT+ sends its channels with the recharge's volume and no "
                       "water; in two-way mode groundwater P is MODFLOW 6's, so set it to 0")
            break
    cio = (project / "file.cio").read_text().split()
    if "calibration.cal" in cio and (project / "calibration.cal").exists():
        names = {ln.split()[0] for ln in (project / "calibration.cal").read_text().splitlines()[3:] if ln.split()}
        bad = sorted(names & set(PASS_THROUGH_UNDONE))
        if bad:
            out.append(f"calibration.cal sets {', '.join(bad)}, which turns SWAT+'s own groundwater or channel loss "
                       "back on; MODFLOW 6 owns both in two-way mode, so leave them out")
    out += aquifer_withdrawals(project)
    cha = project / "hyd-sed-lte.cha"
    if cha.exists():
        lines = cha.read_text().splitlines()
        cols = lines[1].split()
        k = [float(ln.split()[cols.index("k")]) for ln in lines[2:] if ln.split()]
        if any(v != 0.0 for v in k):
            out.append(f"hyd-sed-lte.cha: {sum(v != 0 for v in k)} channels have transmission loss k > 0; in "
                       "two-way mode the river exchange is MODFLOW 6's, so set k to 0")
    return out


class StartWarning(UserWarning):
    """A setting or a warm-up that doesn't stop a run but can leave its start drifting."""


def start_warnings(project: Path) -> list[str]:
    """What in a SWAT+ project can leave the run's first years drifting: warnings, not refusals.

    - soils that start empty (``sw_frac`` 0 in ``soil_plant.ini``, for an initialization the HRUs use): SWAT+ then
      fills the profile from the first day, which can take years where soils are deep or drain slowly. A study
      basin's took more than 15 years, so a one-year warm-up left soil water, percolation and base flow rising
      through a 20-year run (Nov 7, 2026). Warm up long enough, or start the soils wetter."""
    project = Path(project)
    ini, hru = project / "soil_plant.ini", project / "hru-data.hru"
    if not ini.exists() or not hru.exists():
        return []
    lines = ini.read_text().splitlines()
    i = lines[1].lower().split().index("sw_frac")  # SWAT+ reads by position; some projects' headers are capitals
    frac = {f[0]: float(f[i]) for f in (ln.split() for ln in lines[2:]) if f}
    lines = hru.read_text().splitlines()
    j = lines[1].lower().split().index("soil_plant_init")
    used = [f[j] for f in (ln.split() for ln in lines[2:]) if len(f) > j]
    empty = sum(frac.get(u, 1.0) == 0.0 for u in used)
    if not empty:
        return []
    return [f"soil_plant.ini: {empty} of {len(used)} HRUs start with empty soils (sw_frac 0); SWAT+ fills them from "
            "the first day, which can take years, so check the warm-up's soil water (scenarios.warm_up reports it) or "
            "start the soils wetter"]


def records_every_year(project: Path):
    """SWAT+ makes its daily output records from the first year: ``nyskip`` (print.prt's years not summarized) set to
    0. swatplus-bmi's reads of those records (``hru_pw:percn``, ``hru_ls:lchlabp``, ``aquifer:minp``) are NaN in the
    years SWAT+ skips (command.f90 summarizes only after nyskip), and the transport's links read them every day. Only
    what SWAT+ prints and sums changes (its average-annual files cover the skipped years too), not what it simulates."""
    path = Path(project) / "print.prt"
    lines = path.read_text().splitlines()
    f = lines[2].split()
    if f and f[0] != "0":
        lines[2] = "  ".join(["0"] + f[1:])
        path.write_text("\n".join(lines) + "\n")


def no_transmission_loss(project: Path):
    """No channel transmission loss (``k`` = 0 in hyd-sed-lte.cha), for two-way coupling. SWAT+ 62.0.1
    (ch_rtmusk.f90) takes the loss out of the channel, records it as ``seep`` and sends it nowhere, so in two-way mode
    it would leave the basin unbooked; the stream-aquifer exchange is MODFLOW 6's."""
    path = Path(project) / "hyd-sed-lte.cha"
    if not path.exists():
        return
    lines = path.read_text().splitlines()
    i = lines[1].split().index("k")
    out = lines[:2]
    for ln in lines[2:]:
        f = ln.split()
        if f:
            f[i] = "0.00000"
            out.append("  ".join(f))
    path.write_text("\n".join(out) + "\n")


def aquifer_areas(project: Path) -> dict[str, float]:
    """Each aquifer's area in m2, from aquifer.con (hectares)."""
    lines = (Path(project) / "aquifer.con").read_text().splitlines()
    cols = lines[1].split()
    i, a = cols.index("name"), cols.index("area")
    return {f[i]: float(f[a]) * 1e4 for f in (l.split() for l in lines[2:]) if f}


def hru_areas(project: Path) -> dict[str, float]:
    """Each HRU's area in m2, from hru.con (hectares), as SWAT+ reads it into ``ob%area_ha``."""
    lines = (Path(project) / "hru.con").read_text().splitlines()
    cols = lines[1].split()
    i, a = cols.index("name"), cols.index("area")
    return {f[i]: float(f[a]) * 1e4 for f in (l.split() for l in lines[2:]) if f}


def hru_elevations(project: Path) -> dict[str, float]:
    """Each HRU's land surface elevation in m, from hru.con's ``elev``."""
    lines = (Path(project) / "hru.con").read_text().splitlines()
    cols = lines[1].split()
    i, e = cols.index("name"), cols.index("elev")
    return {f[i]: float(f[e]) for f in (l.split() for l in lines[2:]) if f}


def aquifer_withdrawals(project: Path) -> list[str]:
    """What draws water from SWAT+'s own aquifers: an irrigate action whose source is an aquifer (``irrigate ...
    aqu <n>`` in a decision table, actions.f90) or a water allocation point of diversion of type ``aqu``
    (point_of_diver.wro, wallo_withdraw.f90). In two-way mode an aquifer only holds the recharge it has passed to
    MODFLOW 6, so water drawn from it would be pumped twice: groundwater is MODFLOW 6's, and its wells are where it is
    pumped (docs/design.md, "Large users and irrigation, MODFLOW first")."""
    project = Path(project)
    out = []
    used = set()  # decision tables the project's management schedules and land uses name
    for name in ("management.sch", "landuse.lum"):
        if (project / name).exists():
            used |= set((project / name).read_text(errors="replace").split())
    for f in sorted(project.glob("*.dtl")):
        lines = f.read_text(errors="replace").splitlines()
        table = None
        for i, ln in enumerate(lines):
            w = ln.split()
            if len(w) >= 2 and w[0].lower() == "name" and w[1].lower() == "conds":  # a table's header; its name next
                nxt = next((x.split() for x in lines[i + 1:] if x.split()), [None])
                table = nxt[0]
            elif len(w) >= 3 and w[0] == "irrigate" and w[1] == "aqu" and table in used:
                out.append(f"{f.name}: decision table {table} irrigates from SWAT+'s aquifer {w[2]}; in two-way mode "
                           "groundwater is MODFLOW 6's, so irrigation from it is pumped from MODFLOW 6's wells")
    cio = (project / "file.cio").read_text().splitlines()
    names = next((ln.split()[1:] for ln in cio if ln.startswith("water_rights")), [])
    for name in names:
        f = project / name
        if name == "null" or not f.exists():
            continue
        for ln in f.read_text(errors="replace").splitlines()[3:]:
            w = ln.split()
            if (len(w) >= 3 and w[2] == "aqu") or (len(w) >= 4 and w[3] == "aqu"):
                out.append(f"{name}: water allocation draws from a SWAT+ aquifer; in two-way mode groundwater is "
                           "MODFLOW 6's, so that withdrawal is pumped from MODFLOW 6's wells")
                break
    return out


def _half_ulp(text: str) -> float:
    """Half a unit in the last digit of a number as written ("0.0000806" -> 5e-8; "2.61659" -> 5e-6)."""
    t = text.lower().split("e")[0]
    d = len(t.split(".")[1]) if "." in t else 0
    e = int(text.lower().split("e")[1]) if "e" in text.lower() else 0
    return 0.5 * 10.0 ** (e - d)


def hru_area_precision(project: Path) -> dict[str, float]:
    """How far each HRU's area as SWAT+ uses it can be from the area Basin Ledger reads, m2, from the precision the
    project's files are written to: half the last digit of its area in hru.con, plus, where rout_unit.ele lists it,
    half the last digit of its share of the routing unit times that unit's area (its area over its share). A small
    HRU in a large unit, its share written to 7 decimals, can be off by 6e-4 of its area. Used to bound the daily pair
    of percolation sent and SWAT+'s own aquifer recharge."""
    lines = (Path(project) / "hru.con").read_text().splitlines()
    cols = lines[1].split()
    i, a, k = cols.index("name"), cols.index("area"), cols.index("id")
    rows = [f for f in (ln.split() for ln in lines[2:]) if f]
    out = {f[i]: _half_ulp(f[a]) * 1e4 for f in rows}
    area = {f[i]: float(f[a]) * 1e4 for f in rows}
    name_of = {int(f[k]): f[i] for f in rows}
    ele = Path(project) / "rout_unit.ele"
    if ele.exists():
        lines = ele.read_text().splitlines()
        cols = lines[1].split()
        t, n, fr = cols.index("obj_typ"), cols.index("obj_id"), cols.index("frac")
        for f in (ln.split() for ln in lines[2:]):
            if f and f[t] == "hru" and int(f[n]) in name_of and float(f[fr]) > 0:
                h = name_of[int(f[n])]
                out[h] += _half_ulp(f[fr]) * area[h] / float(f[fr])
    return out


def _channels(project: Path) -> list[str]:
    if not (Path(project) / "chandeg.con").exists():  # a project of HRUs only (Ames_sub1)
        return []
    lines = (Path(project) / "chandeg.con").read_text().splitlines()
    return [l.split()[1] for l in lines[2:] if l.split()]


def _reservoirs(project: Path) -> list[str]:
    """The reservoirs in reservoir.con's order, as SWAT+ numbers them (none without one)."""
    path = Path(project) / "reservoir.con"
    if not path.exists():
        return []
    lines = path.read_text().splitlines()
    i = lines[1].split().index("name")
    return [f[i] for f in (ln.split() for ln in lines[2:]) if len(f) > i]


def _period(project: Path) -> tuple[dt.date, dt.date]:
    f = (Path(project) / "time.sim").read_text().splitlines()[2].split()
    d0, y0, d1, y1 = (int(x) for x in f[:4])
    start = dt.date(y0, 1, 1) + dt.timedelta(days=max(d0, 1) - 1)
    end = dt.date(y1, 12, 31) if d1 == 0 else dt.date(y1, 1, 1) + dt.timedelta(days=d1 - 1)
    return start, end


class Swat:
    """Index lookups and float32 buffers for the variables the driver reads and sets."""

    def __init__(self, bmi):
        self.bmi = bmi
        self._buf = {}

    def has(self, var):
        return var in set(self.bmi.get_input_var_names()) | set(self.bmi.get_output_var_names())

    def names(self, var):
        return list(self.bmi.get_grid_object_names(self.bmi.get_var_grid(var)))

    def get(self, var) -> np.ndarray:
        if var not in self._buf:
            self._buf[var] = np.empty(self.bmi.get_grid_size(self.bmi.get_var_grid(var)), np.float32)
        self.bmi.get_value(var, self._buf[var])
        return self._buf[var].astype(np.float64)

    def set(self, var, values: np.ndarray):
        self.bmi.set_value(var, np.asarray(values, np.float32))

    def set_at(self, var, indices, values: np.ndarray):
        """Only the objects at ``indices`` (0-based); the others keep their own input (a point source its file)."""
        self.bmi.set_value_at_indices(var, np.asarray(indices, np.int64), np.asarray(values, np.float32))


# ---------- a nested site's land, handed from SWAT+ to SWMM (coupling/swmm.py, footprint) ----------
def _table(path: Path) -> tuple[list[str], list[str], int]:
    """A SWAT+ table's lines, its header's words, and the header's line number."""
    lines = path.read_text().splitlines()
    for k, ln in enumerate(lines[:3]):
        w = ln.split()
        if w and w[0] == "id":
            return lines, w, k
    raise ValueError(f"{path.name}: no header line")


def _set_word(line: str, k: int, value: str) -> str:
    """The line with its k-th word replaced, the columns around it kept where the value fits."""
    import re
    a, b = [m.span() for m in re.finditer(r"\S+", line)][k]
    return line[:a] + value.rjust(b - a) + line[b:]


def _elements(project: Path) -> dict[int, str]:
    """rout_unit.def: each element id -> its routing unit's name (a negative id closes a range)."""
    lines = (Path(project) / "rout_unit.def").read_text().splitlines()
    out: dict[int, str] = {}
    for ln in lines[2:]:
        w = ln.split()
        if len(w) < 4:
            continue
        name, ids, prev = w[1], [int(x) for x in w[3:]], None
        for x in ids:
            if x < 0 and prev is not None:
                for e in range(prev + 1, -x + 1):
                    out[e] = name
            else:
                out[x] = name
            prev = abs(x)
    return out


def replace_land(project: Path, land: dict[str, float]) -> tuple[dict[str, float], dict[str, float], list[str]]:
    """Hand ``land`` (HRU name -> m2 under a nested site) from SWAT+ to the site, in a run's copy of the project.

    Each HRU keeps its area, its parameters and its day: SWAT+ computes it per area as before. What changes is how
    much of it its routing unit takes. A routing unit adds up an HRU's output times ``frac * unit area / HRU area``
    (``ru_control.f90``; with frac 1 or more, the HRU's whole output), so each of the HRU's elements gets the frac
    that makes that factor the kept share of before, ``1 - land / HRU area``. Each aquifer the routing unit recharges
    loses the land routed to it (its area times the unit's recharge fraction to it), so the aquifer's recharge falls
    by the site's percolation and is spread over the ground still feeding it (per area as before where the unit is
    one HRU; the rest of the unit's average where it has several).

    Refused: an HRU SWAT+ doesn't have, land over the HRU's area, an HRU connected other than through a routing unit
    (its own outflows in hru.con), and an aquifer left with no area. Returns (HRU -> kept share, aquifer -> m2 taken,
    notes)."""
    project = Path(project)
    lines, head, k = _table(project / "hru.con")
    rows = [ln.split() for ln in lines[k + 1:] if ln.split()]
    hrus = {r[head.index("name")]: (int(r[head.index("id")]), float(r[head.index("area")]) * 1e4,
                                    int(r[head.index("out_tot")])) for r in rows}
    unknown = sorted(set(land) - set(hrus))
    if unknown:
        raise ValueError(f"footprint: SWAT+ has no HRU {', '.join(unknown)}")
    kept = {}
    for h, a in land.items():
        hid, area, out_tot = hrus[h]
        if a > area * (1 + 1e-9):
            raise ValueError(f"footprint: {h} is {area:,.1f} m2; the site's land on it is {a:,.1f} m2")
        if out_tot:
            raise ValueError(f"footprint: {h} has outflows of its own in hru.con; only HRUs routed through a routing "
                             "unit are handed to a site")
        kept[h] = max(1.0 - a / area, 0.0)
    by_id = {hrus[h][0]: h for h in land}

    ru_lines, ru_head, rk = _table(project / "rout_unit.con")
    ru = {}
    for i in range(rk + 1, len(ru_lines)):
        w = ru_lines[i].split()
        if not w:
            continue
        n = int(w[ru_head.index("out_tot")])
        base = ru_head.index("obj_typ")
        outs = [(w[base + 4 * j], int(w[base + 4 * j + 1]), w[base + 4 * j + 2], float(w[base + 4 * j + 3]))
                for j in range(n)]
        ru[w[ru_head.index("name")]] = (float(w[ru_head.index("area")]) * 1e4, outs)
    owner = _elements(project)

    el_lines, el_head, ek = _table(project / "rout_unit.ele")
    taken_aqu: dict[int, float] = {}
    seen = set()
    for i in range(ek + 1, len(el_lines)):
        w = el_lines[i].split()
        if not w or w[el_head.index("obj_typ")] != "hru" or int(w[el_head.index("obj_id")]) not in by_id:
            continue
        h = by_id[int(w[el_head.index("obj_id")])]
        unit = owner.get(int(w[el_head.index("id")]))
        if unit is None:
            raise ValueError(f"footprint: {h}'s element {w[0]} isn't in any routing unit (rout_unit.def)")
        ru_area, outs = ru[unit]
        area = hrus[h][1]
        frac = float(w[el_head.index("frac")])
        ef = frac if frac >= 0.99999 else frac * ru_area / area      # ru_control.f90's expansion factor
        ef_new = ef * kept[h]
        frac_new = ef_new if ef_new >= 0.99999 else ef_new * area / ru_area
        el_lines[i] = _set_word(el_lines[i], el_head.index("frac"), f"{frac_new:.9g}")
        for typ, oid, hyd, f in outs:                                # the land's recharge, to each aquifer
            if typ == "aqu" and hyd == "rhg":
                taken_aqu[oid] = taken_aqu.get(oid, 0.0) + land[h] * ef / max(1.0, ef) * f
        seen.add(h)
    missing = sorted(set(land) - seen)
    if missing:
        raise ValueError(f"footprint: {', '.join(missing)} in no routing unit (rout_unit.ele)")
    (project / "rout_unit.ele").write_text("\n".join(el_lines) + "\n")

    aq_lines, aq_head, ak = _table(project / "aquifer.con")
    taken = {}
    for i in range(ak + 1, len(aq_lines)):
        w = aq_lines[i].split()
        if not w or int(w[aq_head.index("id")]) not in taken_aqu:
            continue
        name, area = w[aq_head.index("name")], float(w[aq_head.index("area")]) * 1e4
        new = area - taken_aqu[int(w[0])]
        if new <= 0:
            raise ValueError(f"footprint: aquifer {name} ({area:,.1f} m2) would be left with {new:,.1f} m2")
        aq_lines[i] = _set_word(aq_lines[i], aq_head.index("area"), f"{new / 1e4:.9g}")
        taken[name] = taken_aqu[int(w[0])]
    (project / "aquifer.con").write_text("\n".join(aq_lines) + "\n")
    notes = [f"site land taken from SWAT+ in the run's copy: {sum(land.values()):,.0f} m2 of {len(land)} HRUs "
             f"(their routing shares lowered), {sum(taken.values()):,.0f} m2 of {len(taken)} aquifers"]
    return kept, taken, notes


# ---------- a site's land handed over on a date by the study's own scenario table (docs/design.md, A dated handover) --
LAND_AREA = "land_surface__area"   # each HRU's area as SWAT+ holds it now, m2 (swatplus-bmi 0.22.0)


def area_updates(project: Path) -> list[tuple[str, str]]:
    """The ``hru_fr_update`` actions of the project's scenario decision tables (file.cio's ``decision_table`` line,
    its third file, ``scen_lu.dtl`` by default): each as (its ``ls_unit.ele`` file, its ``rout_unit.ele`` file), the
    action's OPTION and FILE_POINTER (``hru_fr_change.f90``)."""
    project = Path(project)
    name = None
    for ln in (project / "file.cio").read_text().splitlines():
        w = ln.split()
        if w and w[0] == "decision_table" and len(w) > 3:
            name = w[3]
    if name is None or name == "null" or not (project / name).is_file():
        return []
    out = []
    for ln in (project / name).read_text().splitlines():
        w = ln.split()
        if w and w[0] == "hru_fr_update" and len(w) >= 8:
            out.append((w[4], w[7]))
    return out


def _hru_rows(path: Path, frac_col: str, id_col: str) -> dict[int, list[str]]:
    """An element file's rows for HRUs: the HRU's id -> each of its elements' value in ``frac_col``, as written."""
    lines = Path(path).read_text().splitlines()
    head = lines[1].split()
    t, n, f = head.index("obj_typ"), head.index(id_col), head.index(frac_col)
    out: dict[int, list[str]] = {}
    for ln in lines[2:]:
        w = ln.split()
        if len(w) > max(t, n, f) and w[t] == "hru":
            out.setdefault(int(w[n]), []).append(w[f])
    return out


def handover_problems(project: Path, land: dict[str, float]) -> list[str]:
    """What stops the study's own scenario tables from handing ``land`` (HRU -> m2 under dated sites) over cleanly: an
    HRU no ``hru_fr_update`` lowers, and a routing unit element of the HRU that would still route the land after it.
    An element taking the HRU's whole output (frac 1 or more, ``ru_control.f90``) follows the HRU's area; one taking a
    share (frac below 1, a factor ``frac x unit area / HRU area`` that doesn't fall with the area) must fall with the
    HRU's basin fraction, or SWAT+ routes the land's water after SWMM has it."""
    project = Path(project)
    lines, head, k = _table(project / "hru.con")
    ids = {r[head.index("name")]: int(r[head.index("id")]) for r in (ln.split() for ln in lines[k + 1:]) if r}
    updates = area_updates(project)
    if not updates:
        return [f"sites handed over on a date need the study's SWAT+ to take their land out of HRUs "
                f"{', '.join(sorted(land))} on that day: a scenario decision table (file.cio's decision_table, "
                "scen_lu.dtl) with hru_fr_update, listed in scen_dtl.upd; the project has none"]
    files = {w[0]: w[1:] for w in (ln.split() for ln in (project / "file.cio").read_text().splitlines()) if w}
    lsu = files.get("regions", ["ls_unit.ele"])[0]
    rue = (files.get("routing_unit", ["", "rout_unit.ele"]) + ["rout_unit.ele"])[1]
    bsn0 = _hru_rows(project / lsu, "bsn_frac", "obj_typ_no")
    ru0 = _hru_rows(project / rue, "frac", "obj_id")
    out, lowered = [], set()
    for ls, ru in updates:
        for f in (ls, ru):
            if not (project / f).is_file():
                out.append(f"hru_fr_update reads {f}, which the project doesn't have")
        if out:
            continue
        bsn1 = _hru_rows(project / ls, "bsn_frac", "obj_typ_no")
        ru1 = _hru_rows(project / ru, "frac", "obj_id")
        for h in sorted(land):
            i = ids.get(h)
            if i is None or i not in bsn0 or i not in bsn1:
                continue
            b0, b1 = float(bsn0[i][0]), float(bsn1[i][0])
            if b0 <= 0 or b1 >= b0:
                continue
            lowered.add(h)
            r = b1 / b0
            if len(ru0.get(i, [])) != len(ru1.get(i, [])):
                out.append(f"{ru}: {h} has {len(ru1.get(i, []))} routing unit elements; rout_unit.ele has "
                           f"{len(ru0.get(i, []))}")
                continue
            for e, (f0, f1) in enumerate(zip(ru0.get(i, []), ru1.get(i, []))):
                v0, v1 = float(f0), float(f1)
                if v0 >= 0.99999:
                    if v1 < 0.99999:
                        out.append(f"{ru}: {h}'s element {e + 1} takes its whole output in rout_unit.ele (frac {f0}) "
                                   f"and {f1} after the handover; keep it whole, so it follows the HRU's area")
                    continue
                want = v0 * r
                tol = _half_ulp(f1) + r * _half_ulp(f0) + 1e-7 * want
                if abs(v1 - want) > tol:
                    out.append(f"{ru}: {h}'s element {e + 1} takes a share of its output (frac {f0}), which doesn't "
                               f"fall with its area: with its basin fraction {b0:g} -> {b1:g} it must be {want:.9g}, "
                               f"not {f1}, or SWAT+ routes the land's water after SWMM has it")
    for h in sorted(set(land) - lowered):
        out.append(f"no hru_fr_update in the project's scenario tables lowers {h}'s area (its basin fraction in "
                   "ls_unit.ele): the study's SWAT+ must take the site's land out on the handover day")
    return out

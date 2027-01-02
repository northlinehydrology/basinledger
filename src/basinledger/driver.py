"""The driver: steps every model of an example one day at a time, moves water between them, and keeps the ledger.

Day d, in order:

1. **Rules** read yesterday's state (SWAT+ channel flow, MODFLOW 6 heads) and set controls on users for today.
2. **Users** are stepped through the day (hourly) and their volumes integrated.
3. **Routing.** Each user's withdrawal and return go to their routes, directly or through a utility chain. Yesterday's
   stream-aquifer exchange is routed to SWAT+ too.
4. **SWAT+** takes today's demands and point sources and runs the day. Then what it actually withdrew and received is
   read back.
5. **MODFLOW 6** prepares the day, takes SWAT+'s recharge and today's well pumping, and solves. Then the wells and the
   river exchange are read back.
6. **The ledger** enters both sides of every transfer and checks them. The day's flows and heads go to the outputs.

**What Basin Ledger takes over in MODFLOW 6** (coupling/existing.py): on the first day, once the packages have their
entries, each package with flows is listed with the entries a link sets (recharge, the exchange, the soil link,
users' wells) and the rest, the model's, booked as water from or to outside the coupled models
(``Basin.takeover``). A model's own package that would count water twice (a second recharge package, UZF, EVT with
groundwater up into the soil) stops the start-up.

**Transport** (``[transport.<species>]``, coupling/transport.py): after MODFLOW 6 prepares the day, the recharge's and
the coupled rivers' losses' concentrations are set [A]; after the solve, each species' mass is booked (kg) and the
concentration at every configured well becomes the intake concentration
(``water_user_intake_water_<species>__mass_concentration``) of each user withdrawing from it, for the next day. The
users run before MODFLOW 6 each day, so their intake is the aquifer's at the end of the day before: a one-day lag, the
same as the exchange's. On the first day it is the starting concentration.

``save(folder)`` writes the state at the pause after a day: SWAT+'s saved state (swatplus-bmi), MODFLOW 6's heads and
concentrations, the ledger, and the exchange due. ``Basin(..., restart=folder)`` carries on from there. SWAT+ and
MODFLOW 6 continue exactly, the users are stepped forward to the restart day, and a nested SWMM site is replayed
through the saved days with the inputs it was given, so it continues exactly too.
``Basin(..., restart=folder, restart_parameters="own")`` is a warm start with this run's parameters: everything is
carried on as in a restart except SWAT+'s and HEC-HMS's parameters. HEC-HMS's are the numbers in this run's basin file
(hechms-bmi 0.7.0; docs/design/hec-slots.md, A warm start with other parameters). SWAT+'s are
this run's own (its ``[[parameter]]`` changes and
``prepare``'s file edits), by swatplus-bmi's ``load_state(..., parameters="own")`` (docs/design.md, A warm start with
new parameters). MODFLOW 6 takes its own parameters in either restart: only its heads are carried.
"""

from __future__ import annotations

import calendar
import contextlib
import dataclasses
import datetime as dt
import importlib.util
import json
import math
import shutil
import warnings
from pathlib import Path

import numpy as np
from swatplus_bmi import SwatPlusBmi
from swatplus_bmi.exchange import ExchangeError

from . import config as C
from . import rules as R
from .chain import UtilityChain, ordered, plan_order
from .folders import RUN, STATE, fresh, run_reads
from .forcing import REFERENCE_ET
from .coupling import existing as EX
from .coupling import irrigation as IR
from .coupling import lakes as LK
from .coupling import recharge as RC
from .coupling import swatplus as S
from .coupling.exchange import (
    OWED_TOLERANCE,
    STAGE_TOLERANCE_M,
    ChannelMap,
    StreamExchange,
    StreamExchanges,
    check_lake_package,
    lake_map,
    package_type,
    part_map,
    split_sfr,
)
from .coupling import exchange as XC
from .coupling.exchange import requests as exchange_requests
from .coupling import gwsoil as G
from .coupling import hec_exchange as HX
from .coupling.gwsoil import GroundwaterToSoil
from .coupling import riparian as RP
from .coupling import uzf as UZ
from .coupling import uzt as UT
from .coupling.modflow6 import Models, Modflow6, remaining_simulation
from .coupling.recharge import RechargeLink
from .coupling.swmm import NODE_INFLOW_FLOOR, RECHARGE_ROUTE, WATERING_SAVED, watering_volumes
from .coupling.timesteps import daily_steps, start_date
from .ledger import FLOAT32, Ledger, LinkNotClosed
from .mapping import AreaMap
from .routes import Router, kind
from .units import DAY
from .users import CONTROLS as _USER_CONTROLS
from .users import (INFLOW, INFLOW_CONCENTRATION, OUTDOOR_WITHDRAWAL, SOIL_FC, SOIL_INPUTS, SOIL_TEMPERATURE,
                    SOIL_WATER, WELL_COUNTS, WELL_GROUND, WELL_HEAD, WELL_Q, WaterUser, load_component)



def _to_point_source(route: str) -> bool:
    """Whether a site's outfall (or flooding) goes into a SWAT+ point source; an outfall onto MODFLOW 6's recharge
    ("recharge") has no route kind."""
    return route != RECHARGE_ROUTE and kind(route)[0] == "swat:point_source"

def _example_function(cfg: C.ExampleConfig, spec: str, default: str):
    mod, _, fn = spec.partition(":")
    name = f"basinledger_example_{cfg.name}_{mod}".replace("/", "_").replace("-", "_")
    spec_ = importlib.util.spec_from_file_location(name, cfg.folder / f"{mod}.py")
    m = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(m)
    return getattr(m, fn or default)


def add_route_wells(cfg: C.ExampleConfig, ws: Path) -> list[str]:
    """The run's copy of MODFLOW 6 given the users' wells and the returns to the ground Basin Ledger adds (``add``):
    a WEL package of its own per package named, in each model that has them, an entry per cell (``<name>#1``, ...
    over several). A return to the ground carries each transport species' concentration on an auxiliary of its
    entries, and each transport model's SSM takes it from there. The same for a run and its replay. Returns the
    notes."""
    from .coupling import existing as EX
    by_model: dict[str, list] = {}
    for w in list(cfg.wells) + list(cfg.ground):
        if w.add:
            cells = [(f"{w.name}#{i}", c) for i, (c, _) in enumerate(w.cells, 1)] or [(w.name, w.cell)]
            by_model.setdefault((w.model or cfg.mf6_model).lower(), []).extend((n, w.package, c) for n, c in cells)
    ground_aux = {g.package.lower(): list(cfg.transport) for g in cfg.ground if g.add and cfg.transport}
    notes = []
    for model, added in by_model.items():
        notes += EX.add_wells(ws, model, added, ground_aux)
    for sp, tc in cfg.transport.items():
        for package in ground_aux:
            notes += EX.add_ssm_sources(ws, tc.get("model") or f"gwt_{sp}", package, sp)
    return notes


def add_et_leaves_mass(cfg: C.ExampleConfig, ws: Path) -> list[str]:
    """The run's copy's transport models given each EVT package of the flow model at no concentration, MIXED in SSM,
    so evapotranspiration from groundwater leaves the solute behind (``existing.add_et_leaves_mass``), for every
    species but those with ``[transport.<species>] et_takes_mass = true`` (nitrate taken up by riparian trees, say),
    whose EVT takes mass at the cell's concentration, MODFLOW 6's own rule. The same for a run and its replay."""
    from .coupling import existing as EX
    notes = []
    for sp, tc in cfg.transport.items():
        if not tc.get("et_takes_mass", False):
            notes += EX.add_et_leaves_mass(ws, cfg.mf6_model, tc.get("model") or f"gwt_{sp}")
    return notes


def user_start_problem(units: str, start: dt.date, utc_offset: int | None) -> str | None:
    """Why a component's time 0 isn't the run's first midnight, or None. Its time units name time 0 where it has a calendar
    ("s since 2010-01-01T00:00:00", from its start_date: its dated records, shapes and seasons would otherwise sit days or
    months off the run's); with an offset from UTC ("...+00:00", a grid's UTC start, or a weather file's clock) it is moved
    to the run's clock first, which needs [run] utc_offset. Units without a date are a component with no calendar."""
    if " since " not in units:
        return None
    when = units.split(" since ", 1)[1].strip().replace(" ", "T")
    try:
        t0 = dt.datetime.fromisoformat(when)
    except ValueError:
        return f"time units {units!r}: the time after 'since' isn't ISO"
    if t0.tzinfo is not None:
        if utc_offset is None:
            return (f"its time 0 is stated against UTC ({units!r}); give [run] utc_offset so it can be held to the run's "
                    "clock")
        t0 = t0.astimezone(dt.timezone(dt.timedelta(hours=utc_offset))).replace(tzinfo=None)
    run0 = dt.datetime.combine(start, dt.time())
    if t0 != run0:
        return (f"its component starts at {t0} on the run's clock ({units!r}) and the run at {run0}: start it at the "
                "run's first midnight (its start_date, or its weather file's first hour)")
    return None


class Basin:
    areas = area_budget = None  # [budget] areas (budget.py): none without the section, and in a replay (no flow solved)
    grid = None  # [grid]: the grid slot (grid.GridSlot)
    hms = None  # [hechms]: HEC-HMS's slot (coupling/hechms.HmsSlot)
    ras = None  # [hecras]: HEC-RAS's slot (coupling/hecras.RasSlot)
    aermod = None  # [aermod]: AERMOD's slot (coupling/aermod.AermodSlot)
    hspf = None  # [hspf]: HSPF's slot (coupling/hspf.HspfSlot)
    _pumps: dict | None = None  # a pumped well ([[wells]] pump) -> its lift's cells, surface and efficiency (_pump_setup)
    _plan_early = False  # the systems plan before the grid's window: a pumped well is one of their sources
    stream_temperature = None  # [outputs] temperature: the reach heat balance during the run (temperature.Stepper)
    _record_rel = 0.0  # a replay's record precision (replay.Precision.rel): 0 in a run and from a float64 record

    def __init__(self, cfg: C.ExampleConfig, run: str = "base", users: bool = True, days: int | None = None,
                 restart: str | Path | None = None, prepare=None, heads: np.ndarray | None = None,
                 wrap_surface=None, parameters: list | None = None, _problems: list | None = None,
                 concentrations: dict | None = None, restart_parameters: str = "saved"):
        """See ``_start``. A start-up that stops finalizes the models it started, so libmf6 and SWAT+ can be started
        again in the same process (a second start of libmf6 over one left running ends the process)."""
        try:
            self._start(cfg, run=run, users=users, days=days, restart=restart, prepare=prepare, heads=heads,
                        wrap_surface=wrap_surface, parameters=parameters, _problems=_problems,
                        concentrations=concentrations, restart_parameters=restart_parameters)
        except BaseException:
            self._finalize_started()
            raise

    def _finalize_started(self):
        """Finalize whatever models a start-up that stopped had started, each on its own."""
        for _, wu in getattr(self, "users", None) or []:
            with contextlib.suppress(Exception):
                wu.finalize()
        for site in getattr(self, "sites", None) or []:
            with contextlib.suppress(Exception):
                site.finalize()
        if getattr(self, "grid", None) is not None:
            with contextlib.suppress(Exception):
                self.grid.finalize()
        for name in ("hms", "ras", "aermod", "hspf"):
            if getattr(self, name, None) is not None:
                with contextlib.suppress(Exception):
                    getattr(self, name).finalize()
        for name in ("mf6", "swat"):
            model = getattr(self, name, None)
            if model is not None:
                with contextlib.suppress(Exception):
                    model.finalize()

    def _start(self, cfg: C.ExampleConfig, run: str = "base", users: bool = True, days: int | None = None,
               restart: str | Path | None = None, prepare=None, heads: np.ndarray | None = None,
               wrap_surface=None, parameters: list | None = None, _problems: list | None = None,
               concentrations: dict | None = None, restart_parameters: str = "saved"):
        """``prepare(model, folder)``, if given, is called on the run's copy of each model's files ("swatplus",
        "modflow6") before that model starts, after the parameter set is written into them: the example's own
        (``[calibration] parameters``) with ``parameters``' values in place of any it names (calibration.py's
        ``apply_parameters``). ``heads``: MODFLOW 6's
        starting heads (per reduced node), in place of its input's, as from ``spin_up``. ``wrap_surface(model)``,
        if given, returns what the driver steps in place of the surface model once it has started: a study's way to
        hold or replace one of its values through BMI each day (a process substitution), with everything else
        passed through. ``concentrations``: each transport species' starting concentrations (per reduced node), in
        place of its input's, as from ``transport_steady_state``. ``restart_parameters``: with ``restart``, whose
        parameters SWAT+ runs with: ``"saved"`` (the default), the saved run's, its whole state put back; ``"own"``,
        this run's, the saved state's storages kept (a warm start; swatplus-bmi's ``load_state(path,
        parameters="own")``), and HEC-HMS's the same way (hechms-bmi 0.7.0).
        The run's copy of SWAT+ must start on the saved run's first day (its ``time.sim``), as
        swatplus-bmi checks."""
        if restart_parameters not in ("saved", "own"):
            raise ValueError(f"restart_parameters must be 'saved' or 'own', not {restart_parameters!r}")
        if restart_parameters == "own" and restart is None:
            raise ValueError("restart_parameters='own' is a warm start from a saved state: it needs restart=")
        self.restart_parameters = restart_parameters if restart is not None else None
        self.cfg = cfg
        if cfg.cpp_libraries:  # a model from its C++ wrapper: what the wrapper hasn't got is refused before anything runs
            from .cppbmi import refusals
            if bad := refusals(cfg, restart, restart_parameters):
                raise NotImplementedError("; ".join(bad))
        self._problems = _problems  # a check (Basin.check): problems listed here, each part carrying on
        self.status = cfg.calibration_status  # 'screening' unless the example's record says 'calibrated'
        from .calibration import apply_parameters, merged, read_parameters
        own = read_parameters(cfg.calibration_parameters) if cfg.calibration_parameters else []
        self.parameters = merged(own, parameters or [])
        ours = {"user"} | ({"salt"} if cfg.salt else set())  # a user's, or salt's input multipliers
        if cfg.kettles:
            ours.add("kettles")  # the share of each kettle class's inflow taken into the ground (coupling/kettles.py)
        if cfg.recharge_delay is not None:
            ours.add("recharge")  # the recharge delay's tau multipliers
        if any(t.get("sources") for t in cfg.transport.values()):
            ours.add("transport")  # a transport species' land sources' multipliers
        unused = sorted({q.model for q in self.parameters} - set(cfg.models) - ours)
        if unused:
            self._problem(ValueError(f"parameters for {', '.join(unused)}, which this example doesn't run "
                                     f"({cfg.models})"))
        user_prepare = prepare

        def prepare(model, folder):
            apply_parameters(model, folder, self.parameters, cfg.calibration_zones, cfg.mf6_model,
                             cfg.calibration_pilot_points)
            if user_prepare:
                user_prepare(model, folder)

        self.folder = fresh(cfg.run_folder / run, RUN, run_reads(cfg, saved_state=restart))
        saved = json.loads((Path(restart) / "basin.json").read_text()) if restart else None
        if saved is not None and (Path(restart) / "gw_soil_pieces.npz").exists():  # drains = "piece"'s totals
            with np.load(Path(restart) / "gw_soil_pieces.npz") as z:
                saved["_gw_soil_pieces"] = {k: z[k] for k in z.files}
        if saved is not None:  # [recharge.uzf]: UZF's waves (coupling/uzf.py), or None
            saved["_uzf"] = UZ.load(Path(restart))
            saved["_folder"] = Path(restart)

        # the surface model: SWAT+ from a copy of the project with the objects the run needs, or a NextGen run
        ex = cfg.exchange
        swat_dir = None
        self.direct_exchange = False
        if cfg.surface == "swatplus":
            swat_dir = self.folder / "swatplus"
            shutil.copytree(cfg.swat_project, swat_dir)
            channels = S._channels(swat_dir)
            ex_channels = self._exchange_channels(ex) if ex else []
            self.direct_exchange = bool(ex) and S.has_groundwater_exchange()
            via_routes = [] if self.direct_exchange else ex_channels  # before 0.2.0: a point source and a seep per channel
            places = list(cfg.places_of_use) + [(f"seep_{c}", c) for c in via_routes]
            self._place_source = dict(places)  # place of use -> its channel, or "res:<reservoir>"
            points = list(cfg.point_sources) + [(f"gw_{c}", c) for c in via_routes]
            self._bl_points = [n for n, _ in points]  # Basin Ledger's point sources; the project's own keep their files
            if places:
                for problem in S.places_of_use_problems(places):
                    self._problem(ValueError(problem))
                S.add_places_of_use(swat_dir, places)
            if points:
                S.add_point_sources(swat_dir, points)
            if ex:
                S.aquifer_pass_through(swat_dir)
                S.no_transmission_loss(swat_dir)
            self._footprints(cfg, swat_dir)  # nested sites' land handed from SWAT+ to SWMM, in the run's copy
            from .temperature import print_daily
            if cfg.outputs.get("temperature"):  # the reach heat balance reads the routing units' daily water
                print_daily(swat_dir, ["lsunit_wb", "channel_sd"])
            if cfg.outputs.get("balance"):      # the whole-basin balance reads SWAT+'s daily land budget
                print_daily(swat_dir, ["basin_wb", "channel_sd", "reservoir"])
            if cfg.salt or cfg.replay_record:  # salt reads SWAT+'s daily records, made only after print.prt's nyskip
                print_daily(swat_dir, [])     # years (salt.py), and a record keeps them for a replay's salt (replay.py)
            prepare("swatplus", swat_dir)
            if any(t.get("surface") for t in cfg.transport.values()):
                S.records_every_year(swat_dir)  # the leached mass is read from SWAT+'s daily records
            if cfg.outputs.get("recirculation"):
                S.records_every_year(swat_dir)  # each HRU's day, read from SWAT+'s daily records (balance.HruWater)
            if cfg.channel_water != "off":
                S.records_every_year(swat_dir)  # rain and evaporation on the channels, from SWAT+'s daily records
            if cfg.plant_et_cn is not None:
                S.records_every_year(swat_dir)  # each HRU's day for the plant-ET retention (coupling/plantcn.py)
            problems = S.coupling_problems(swat_dir, two_way=bool(ex))
            if problems:
                self._problem(ValueError("SWAT+ isn't set up to be coupled:\n- " + "\n- ".join(problems)))
            for w in ([] if saved else S.start_warnings(swat_dir)):  # a restart's soils are the saved state's
                warnings.warn(w, S.StartWarning, stacklevel=2)
            if cfg.weather and not saved:  # the days SWAT+ reads before it first pauses, into its files (weather.py)
                from . import weather as W
                W.write_first_days(swat_dir, cfg.weather, S._period(swat_dir)[0])
            self._land_plan = None  # [land_change]: the schedule checked and its curve number clones written
            if cfg.land_change is not None:
                self._part("[land_change]", lambda: self._land_change_plan(cfg, swat_dir))
            start, options = str(swat_dir), {}
            if "swatplus" in cfg.cpp_libraries:  # SWAT+ through its C++ wrapper, driving the same executable
                from swatplus_bmi.bmi import find_executable
                from .cppbmi import CppBmi
                self.swat = CppBmi(cfg.cpp_libraries["swatplus"])
                options["executable"] = find_executable().as_posix()
            else:
                self.swat = SwatPlusBmi()
            gs = cfg.groundwater_to_soil
            if gs and gs["rule"] == "water_table" and G.takes_start_file():
                # held_lateral is swatplus-bmi's own option, given at its start through a TOML file (0.17.0)
                options["held_lateral"] = G.SWATPLUS_BMI_HELD_LATERAL[gs.get("held_lateral", "none")]
            if cfg.routing_fix is not None:  # swatplus-bmi's too (0.18.0); unset, the start is as before
                if not S.has_routing_fix():
                    self._problem(ValueError(f"[swatplus] routing_fix needs swatplus-bmi 0.18.0 or later (this is "
                                             f"{'.'.join(map(str, S._swatplus_bmi_version()))})"))
                else:
                    options["routing_fix"] = cfg.routing_fix
            if cfg.channel_surface is not None:  # swatplus-bmi's too (its patch 0006); unset, the start is as before
                if not S.has_channel_surface():
                    self._problem(ValueError(f"[swatplus] channel_surface needs a swatplus-bmi with its patch 0006 "
                                             f"(0.23.0 or later; this is "
                                             f"{'.'.join(map(str, S._swatplus_bmi_version()))})"))
                else:
                    options["channel_surface"] = cfg.channel_surface
            if saved is not None and saved.get("channel_surface", "swat") != (cfg.channel_surface or "swat"):
                self._problem(ValueError(
                    f"[swatplus] channel_surface is {cfg.channel_surface or 'swat'!r} but the saved state in {restart} "
                    f"was run with {saved.get('channel_surface', 'swat')!r}: swatplus-bmi keeps the setting a state "
                    f"was saved with, so this restart would run as that. Restart from a state saved with the same "
                    f"setting"))
            if saved is not None and saved.get("routing_fix", "none") != (cfg.routing_fix or "none"):
                # swatplus-bmi's saved state carries the setting and a load takes it (one saved before 0.18.0 routes
                # as stock), whatever the start file says
                self._problem(ValueError(
                    f"[swatplus] routing_fix is {cfg.routing_fix or 'none'!r} but the saved state in {restart} was run "
                    f"with {saved.get('routing_fix', 'none')!r}: swatplus-bmi keeps the setting a state was saved "
                    f"with, so this restart would route as that. Restart from a state saved with the same setting"))
            if options:
                start = str(S.write_start_file(self.folder / "swatplus-bmi.toml", swat_dir, **options))
            try:
                self.swat.initialize(start)
            except ExchangeError as e:
                if "protocol" not in str(e):
                    raise
                raise ExchangeError(f"{e}: SWAT+ was built by another swatplus-bmi; build it again with this one "
                                    f"(uv run swatplus-bmi build --jobs 2)") from e
            self.same_day = None  # [exchange] timing = "same_day": the run's SWAT+ and its probe (coupling/sameday.py)
            if ex and ex.get("timing") == "same_day":
                from .coupling.sameday import SameDay
                self.swat = self.same_day = SameDay(self.swat)
            if cfg.soil_cover is not None:  # the cover SWAT+'s soil evaporation sees (coupling/soilcover.py)
                from .coupling.soilcover import wrap
                try:
                    self.swat = wrap(self.swat, cfg.soil_cover, swat_dir)
                except ValueError as e:
                    self._problem(e)
            if wrap_surface is not None:
                self.swat = wrap_surface(self.swat)
            if cfg.soil_hold is not None:  # soil layers held above freezing under snow (coupling/soilhold.py)
                from .coupling.soilhold import SoilHold
                try:
                    self.soil_hold = SoilHold(self.swat, cfg.soil_hold)
                except ValueError as e:
                    self._problem(e)
        elif cfg.surface == "nextgen":
            from .coupling.nextgen import NgenReplay
            if ex or cfg.places_of_use or cfg.point_sources:
                raise ValueError("a replayed NextGen run takes no surface routes or two-way exchange")
            self.swat = NgenReplay()
            self.swat.initialize(str(cfg.nextgen_run), cfg.utc_offset)
            channels = list(self.swat.ids)
            ex_channels = []
        else:  # no surface model: the run's clock is [run] start and days (config.py refuses the links needing one)
            self.swat = None
            channels = []
            # MODFLOW 6's exchange to HEC's routes: its links in the channels' place (coupling/hec_exchange.py)
            ex_channels = list(ex["links"]) if ex and ex.get("links") else []
        self.sw = S.Swat(self.swat) if self.swat is not None else None
        if self.swat is not None:
            units = self.swat.get_time_units()  # days since YYYY-MM-DD hh:mm:ss
            self.start = dt.date.fromisoformat(units.split(" since ")[1].split()[0])
            if cfg.start is not None and cfg.start != self.start:
                raise ValueError(f"[run] start is {cfg.start} and the surface model starts {self.start}: they must "
                                 "agree (or leave [run] start out to take the surface model's)")
            self.days = days or cfg.days or int(self.swat.get_end_time() - self.swat.get_start_time())
        else:
            self.start = cfg.start
            self.days = days or cfg.days
        self.day = 0
        if saved:
            if restart_parameters == "own":
                from .coupling import hechms as HW
                if self.swat is None and cfg.hechms is None:
                    raise ValueError("restart_parameters='own' is a warm start for SWAT+ or HEC-HMS: this run has "
                                     "neither")
                if self.swat is not None and not S.has_warm_start():
                    raise ValueError("restart_parameters='own' needs SWAT+ through a swatplus-bmi whose load_state "
                                     "takes parameters='own' (a warm start with new parameters)")
                if cfg.hechms is not None and not HW.has_warm_start():
                    raise ValueError("restart_parameters='own' with [hechms] needs hechms-bmi 0.7 or later, whose "
                                     "load_state takes parameters='own'")
                if self.swat is not None:
                    self.swat.load_state(str(Path(restart) / "surface"), parameters="own")
            elif self.swat is not None:
                self.swat.load_state(str(Path(restart) / "surface"))
            self.day = saved["day"]
            if (saved.get("probe_due") is not None and (Path(restart) / "surface_probe").is_dir()
                    and restart_parameters == "saved"):
                # [exchange] timing = "same_day": the probe as it was (a warm start with this run's parameters forks
                # it from the run's SWAT+ instead, so its land is the run's)
                self._saved_probe = (Path(restart) / "surface_probe", saved["probe_due"])
        self.plant_cn = None  # [plant_et_cn]: SWAT2012's plant-ET curve number (coupling/plantcn.py), from SWAT+'s
        if cfg.plant_et_cn is not None and swat_dir is not None:  # S_max after a restart's load
            from .coupling import plantcn as PC
            kept = (saved or {}).get("plant_et_cn")
            if saved is not None and kept is None:
                warnings.warn(f"[plant_et_cn]: the saved state in {restart} was run without it, so each HRU's "
                              f"retention starts at {cfg.plant_et_cn.initial} x S_max on the restart's first day",
                              PC.StartNote, stacklevel=3)
            try:
                self.plant_cn = PC.PlantEtCn(self.sw, cfg.plant_et_cn, PC.cn_froz(swat_dir / "parameters.bsn"), kept)
            except ValueError as e:
                self._problem(e)
        # weather into SWAT+'s gage records, from the first day it hasn't read (weather.py): a fresh run's first days
        # are already in its files; a restart keeps the warm-up's records up to then. A change is on the project's
        # own records, not the run's copy, whose first days hold it already
        self.weather = {}
        if cfg.weather:
            from . import weather as W
            last = self.start + dt.timedelta(days=min(self.days, int(self.swat.get_end_time())) - 1)
            self.weather = W.apply(self.swat, cfg.swat_project, cfg.weather, last,
                                   written=None if saved else self.start)

        # MODFLOW 6 (optional): built (or copied) for the run, or for the days left after a restart
        self.mf6 = None
        self.mf6_recorder = None  # [modflow6_record] (mf6_record.py)
        if cfg.has_modflow6:
            if cfg.surface == "nextgen" and \
                    "soil_water_sat-zone_top__recharge_volume_flux" not in self.swat.get_output_var_names():
                raise NotImplementedError("MODFLOW 6 with NextGen needs CFE's percolation (SOIL_TO_GW_FLUX) in the "
                                          "run's catchment outputs; see coupling/nextgen.py")
            ws = self.folder / "mf6"
            if cfg.mf6_builder:
                _example_function(cfg, cfg.mf6_builder, "build")(ws, self.days - self.day,
                                                                 self.start + dt.timedelta(days=self.day),
                                                                 **cfg.mf6_builder_args)
            else:
                shutil.copytree(cfg.mf6_workspace, ws)
            # every step one day, each stress period kept (coupling/timesteps.py), then a restart's days cut off; or
            # the model at its own steps, its one-way links exchanging at them (round D)
            self.mf6_steps = None
            if cfg.mf6_steps == "own":
                if saved:
                    raise NotImplementedError("a restart with [modflow6] steps = \"own\" isn't built")
                from .coupling.timesteps import own_steps
                self.mf6_steps, notes = own_steps(ws, cfg.mf6_time_units)
                ends = np.cumsum(self.mf6_steps)
                n = self.days - self.day
                if n not in ends:   # links exchange at period ends: a run ending inside one would leave water held
                    k = int(np.searchsorted(ends, n))
                    where = (f"inside stress period {k + 1} (days {int(ends[k - 1]) + 1 if k else 1}-{int(ends[k])})"
                             if k < len(ends) else f"after its last stress period (day {int(ends[-1])})")
                    raise ValueError(f"the run's {n} days end {where}; at [modflow6] steps = \"own\" a run ends on a "
                                     f"period's end: {', '.join(str(int(e)) for e in ends[:8])}"
                                     f"{', ...' if len(ends) > 8 else ''} days")
            else:
                notes = daily_steps(ws, cfg.mf6_time_units)
            for note in notes:
                warnings.warn(note, EX.TakeoverNote, stacklevel=2)
            several = len(cfg.mf6_models) > 1  # several groundwater models coupled together (modflow6.Models)
            if several:
                for what, on in (("transport", cfg.transport),):
                    if on:
                        raise ValueError(f"{what} with several groundwater models coupled isn't built")
            for note in add_route_wells(cfg, ws):
                warnings.warn(note, EX.TakeoverNote, stacklevel=2)
            for model in (cfg.mf6_models or [cfg.mf6_model]):  # storage, for a model handed over steady
                if cfg.mf6_storage is not None:
                    st = cfg.mf6_storage
                    for note in EX.add_storage(ws, model, st.get("sy"), st.get("ss"), int(st.get("iconvert", 1)),
                                               cfg.mf6_length_units):
                        warnings.warn(note, EX.TakeoverNote, stacklevel=2)
                elif (how := EX.steady_periods(ws, model)) is not None:
                    warnings.warn(f"{model}: {'no storage package' if how == 'no STO' else 'steady periods'}, so "
                                  "MODFLOW 6 solves those days without storage, each day's heads the day's steady "
                                  "state; [modflow6] storage gives it specific yield and storage",
                                  EX.TakeoverNote, stacklevel=2)
            if cfg.recharge_add:  # a model without recharge: a package of Basin Ledger's own on the map's cells,
                # in each coupled model the map has cells in (without a surface model, the sites' maps' cells)
                maps = ([cfg.recharge_map] if cfg.surface else
                        [str(s.recharge_map) for s in cfg.sites if s.recharge_map is not None])
                for model, cells in self._map_cells(cfg, maps).items():
                    for note in EX.add_recharge(ws, model, cfg.recharge_package, cells):
                        warnings.warn(f"{model}: {note}" if several else note, EX.TakeoverNote, stacklevel=2)
            gs = cfg.groundwater_to_soil
            if gs and gs.get("drains") == "piece":  # the soil package rewritten, a drain per piece's profile bottom
                if several:
                    raise ValueError('[groundwater_to_soil] drains = "piece" with several groundwater models coupled '
                                     "isn't built")
                warnings.warn(self._piece_package(cfg, ws), EX.TakeoverNote, stacklevel=2)
            if cfg.riparian_et:  # riparian groundwater ET: an EVT package of Basin Ledger's own on the stream cells
                rp = cfg.riparian_et
                self._riparian_cells = RP.read_cells(rp["cells"])
                warnings.warn(RP.write_package(ws, cfg.mf6_model, rp["package"], self._riparian_cells,
                                               rp["extinction_depth"]), EX.TakeoverNote, stacklevel=2)
            if saved and not cfg.mf6_builder:
                remaining_simulation(ws, ws, self.day, cfg.mf6_time_units)
            elif not saved:
                first = start_date(ws)
                if first is not None and first != self.start:
                    warnings.warn(f"MODFLOW 6's time starts on {first} (TDIS START_DATE_TIME) and the run on "
                                  f"{self.start}: the model's first day is taken as the run's, so its stress "
                                  f"periods fall {abs((first - self.start).days):,} days "
                                  f"{'earlier' if first > self.start else 'later'} than its dates",
                                  EX.TakeoverNote, stacklevel=2)
            if cfg.transport and not several:  # every EVT package leaves the solute behind, unless a species opts out
                for note in add_et_leaves_mass(cfg, ws):
                    warnings.warn(note, EX.TakeoverNote, stacklevel=2)
            prepare("modflow6", ws)
            self.mf6 = Modflow6(ws, cfg.mf6_model, length_units=cfg.mf6_length_units,
                                time_units=cfg.mf6_time_units)
            if not self.mf6.si:
                warnings.warn(f"MODFLOW 6 in {self.mf6.units_summary()}", EX.TakeoverNote, stacklevel=2)
            if cfg.mf6_closure_rtol != 1e-6:  # a model taken as given closes to its own solver's settings (decided Dec 1)
                warnings.warn(f"MODFLOW 6's budget held to close within {cfg.mf6_closure_rtol:g} of its gross flow "
                              "([modflow6] closure_rtol; Basin Ledger's default is 1e-6): the model's solver kept as "
                              "given, its residual booked, not corrected", EX.TakeoverNote, stacklevel=2)
            if several:
                try:
                    self.mf6 = Models(self.mf6, cfg.mf6_models)
                except ValueError:
                    self.mf6.finalize()
                    raise
            if saved:
                self.mf6.set_heads(np.load(Path(restart) / "heads.npy"))
                packages = Path(restart) / "packages.npz"  # lakes' stages, multi-aquifer wells' heads
                if packages.exists():
                    with np.load(packages) as z:
                        self.mf6.set_package_state({k.replace("|", "/"): z[k] for k in z.files})
                # what a restart doesn't carry: packages holding water from day to day start from their files
                held = {"uzf": "the unsaturated zone's water", "csub": "compaction"}
                coupled_uzf = (cfg.recharge_uzf or {}).get("package", "").upper()  # its waves are carried (uzf.py)
                for v in self._views():
                    for p in EX.flow_packages(v, v.model):
                        t = str(v.get("PACKAGE_TYPE", v.model, p)[0]).strip().lower()
                        if t in held and not (t == "uzf" and p == coupled_uzf):
                            warnings.warn(f"{p.lower()}: a restart carries MODFLOW 6's heads but not {held[t]} "
                                          f"({t.upper()}), which start from the model's files", EX.TakeoverNote,
                                          stacklevel=2)
            elif heads is not None:
                self.mf6.set_heads(np.asarray(heads, float))
            # the record of MODFLOW 6's daily inputs, to run it alone ([modflow6_record]; mf6_record.py): attached
            # before anything else writes into MODFLOW 6, so the links' start values are its start state
            if cfg.mf6_record is not None and _problems is None:
                if self.mf6_steps is not None:
                    raise ValueError('[modflow6_record] records one-day steps; with [modflow6] steps = "own" it '
                                     "isn't built")
                from .mf6_record import Recorder as Mf6Recorder
                self.mf6_recorder = Mf6Recorder(
                    self.mf6, cfg.mf6_record, precision=cfg.mf6_record_precision,
                    start=self.start + dt.timedelta(days=self.day), length_units=cfg.mf6_length_units,
                    time_units=cfg.mf6_time_units, source=f"{cfg.path} (run {run})",
                    chunk_days=cfg.mf6_record_chunk_days)
            if self.mf6.end < self.days - self.day - 1e-9:
                self._problem(ValueError(f"MODFLOW 6 simulation is {self.mf6.end} days; the run needs "
                                         f"{self.days - self.day}"))
        elif cfg.wells or ex or cfg.outputs.get("heads") or cfg.rivers or cfg.transport:
            raise ValueError("wells, rivers, the two-way exchange, transport and head outputs need a [modflow6] model")
        self.transport = {}
        if self.mf6 is not None:
            self.transport = self._transport_models(cfg)
            for sp, t in self.transport.items():
                if saved:
                    t.set_concentration(np.load(Path(restart) / f"concentration_{sp}.npy"))
                elif concentrations and sp in concentrations:
                    t.set_concentration(np.asarray(concentrations[sp], float))
            if concentrations and set(concentrations) - set(self.transport):
                self._problem(ValueError(f"starting concentrations for {sorted(set(concentrations) - set(self.transport))}"
                                         ", which aren't transported"))
        self.rivers = None  # built on the first day, once MODFLOW 6's river package has its entries
        self.river_floors = None  # with [rivers] stage_floor: per river package, its entries' floors and use
        if cfg.rivers and cfg.rivers.get("stage", "fixed") not in ("fixed", "surface_depth", "nextgen_depth"):
            self._problem(ValueError("[rivers] stage must be fixed or surface_depth"))
        if cfg.rivers and cfg.rivers.get("stage") in ("surface_depth", "nextgen_depth") and not self.sw.has(S.DEPTH):
            self._problem(ValueError("[rivers] stage = surface_depth needs the surface model's channel depth "
                                     "(NextGen's t-route, or swatplus-bmi 0.2.0)"))
        if cfg.rivers and "stage_floor" in cfg.rivers:
            try:
                self._check_stage_floor(cfg.rivers)
            except ValueError as e:
                self._problem(e)
        self.stage_today = False  # [rivers] exchange_in_stage = "today" (exchange.depth_today)
        if cfg.rivers and ("exchange_in_stage" in cfg.rivers or "rating_exponent" in cfg.rivers):
            try:
                self.stage_today = self._check_stage_today(cfg)
            except ValueError as e:
                self._problem(e)
        if cfg.exchange and "timing" in cfg.exchange:
            try:
                self._check_timing(cfg)
            except ValueError as e:
                self._problem(e)
        if saved is not None and saved.get("exchange_timing", "next_day") != (cfg.exchange or {}).get(
                "timing", "next_day"):
            # what the channels carry over a pause: tomorrow's due ("next_day") or what they owe ("same_day")
            self._problem(ValueError(
                f"[exchange] timing is {(cfg.exchange or {}).get('timing', 'next_day')!r} but the saved state in "
                f"{restart} was run with {saved.get('exchange_timing', 'next_day')!r}: the exchange each channel "
                "carries over the pause means another thing; rerun the warm-up with the same timing"))

        self.ledger = Ledger()
        L = self.ledger
        self.land_change = None  # [land_change]: the schedule run at SWAT+'s pause each day (coupling/landchange.py)
        if getattr(self, "_land_plan", None) is not None:
            self._part("[land_change]", lambda: self._land_change_start(saved, restart_parameters))
        # recharge: SWAT+ aquifers (or HRUs) -> MODFLOW 6 cells
        self.aquifer_check = None
        self.gw_soil = None
        self.riparian = None  # [riparian_et]: riparian groundwater ET at stream cells (coupling/riparian.py)
        self.hru_water = None  # [outputs] recirculation: each HRU's water over the run (balance.HruWater)
        self.recharge = None
        self.kettles = None  # [kettles]: closed depressions' inflow into MODFLOW 6's recharge (coupling/kettles.py)
        self.uzt = {}  # [recharge.uzf] with [transport]: species -> UZT on UZF's cells (coupling/uzt.py)
        self._recharge_senders = []
        if self.mf6 is not None and self.swat is not None:
            self._part("[recharge]", lambda: self._recharge(cfg, swat_dir, saved))
            if cfg.kettles:
                self._part("[kettles]", lambda: self._kettles(cfg))
            if cfg.riparian_et and getattr(self, "ground_map", None) is not None:
                self._part("[riparian_et]", lambda: self._riparian(cfg))
        if cfg.outputs.get("recirculation"):
            self._part("[outputs] recirculation", lambda: self._hru_water(cfg, swat_dir, saved))
        self.surface = {}  # species -> SurfaceMass, for species SWAT+ carries (coupling/surface_mass.py)
        self.land_sources = {}  # species -> LandSources, [transport.<species>] sources (coupling/surface_mass.py)
        self._track_transport = False  # transport_steady_state's mean flows
        self.swat_aquifer_ha = ({a: v / 1e4 for a, v in S.aquifer_areas(swat_dir).items()}
                                if swat_dir is not None and (swat_dir / "aquifer.con").exists() else {})
        for sp, t in self.transport.items():
            if cfg.transport[sp].get("surface"):
                self._part(f"[transport.{sp}]", lambda sp=sp: self._surface_mass(cfg, sp, saved))
        wells, groups = {}, {}
        self._wells_left_out = set()  # a check's wells with a problem: listed once, not again by the users on them
        for x in C.pump_problems(cfg):
            self._problem(ValueError(x))
        spread = [w for w in list(cfg.wells) + list(cfg.ground) if w.cells]
        for w in cfg.wells:
            if w.cells:
                self._spread(w, "well", wells, groups)
            elif self._part(f"well {w.name}", lambda w=w: wells.__setitem__(w.name, (w.package, self._well_node(w)))
                            or True) is None:
                self._wells_left_out.add(w.name)
        grounds = {}  # returns to the ground: a WEL entry at the cell, injecting (route ground:<name>)
        if cfg.ground and self.mf6 is None:
            self._problem(ValueError("[[ground]] returns water to MODFLOW 6's aquifer; it needs a [modflow6] model"))
        else:
            for g in cfg.ground:
                unknown = sorted(set(g.concentration) - set(cfg.transport))
                if unknown:
                    self._problem(ValueError(f"[[ground]] {g.name}: concentration for {unknown}, which aren't "
                                             "transported"))
            for g in cfg.ground:
                if g.cells:
                    self._spread(g, "ground", grounds, groups)
                else:
                    self._part(f"[[ground]] {g.name}", lambda g=g: grounds.__setitem__(g.name, (g.package,
                                                                                                self._well_node(g))))
        lands = {}  # water onto SWAT+'s fields (route land:<name>): each route's HRUs by weight
        self._land_cfg, self._land_kg = {}, {}
        self._land_held = dict((saved or {}).get("land_held") or {})  # user -> species -> kg held overnight
        if cfg.land:
            self._part("[[land]]", lambda: lands.update(self._lands(cfg, swat_dir)))
        for name, subs in cfg.place_groups.items():  # a place over several channels (B14): its intakes by weight
            groups[f"swat:place_of_use:{name}"] = [(f"swat:place_of_use:{s}", w) for s, w in subs]
        for name, shares in cfg.wellfields.items():  # a wellfield: its wells by share (docs/design/wellfields.md),
            total = math.fsum(shares.values())     # the shares made to sum to 1 to the float, so it books whole
            groups[f"wellfield:{name}"] = [(r, w / total) for r, w in shares.items()]
        self.router = Router(self.sw, self.mf6, wells, L, grounds, lands, points=getattr(self, "_bl_points", None))
        self.router.groups = groups
        self.router.fields = {r: f"wellfield:{name}" for name, shares in cfg.wellfields.items() for r in shares}
        self.router.hec = {k for k, c in (("hms", cfg.hechms), ("ras", cfg.hecras), ("hspf", cfg.hspf))
                           if c is not None}
        # the sites' watering groups, for the routes onto them (land:<site>:<group>; True: the group has a file)
        self.router.site_groups = {s.name: {w.name: w.file is not None for w in s.watering} for s in cfg.sites}
        if getattr(self, "mf6_steps", None):
            self.router.stepped = True
            self._mf6_k = self._mf6_in_step = 0
            if any(isinstance(node, tuple) for _, node in wells.values()):
                self._problem(ValueError("multi-aquifer wells with [modflow6] steps = \"own\" aren't built"))

        # irrigation pumped from MODFLOW 6's wells (coupling/irrigation.py): the HRUs mapped and their wells
        self.irrigation = None
        if cfg.irrigation:
            self._part("[irrigation]", lambda: self._irrigation(cfg, swat_dir, wells))
        # SWAT+'s own irrigation from its channels and reservoirs, booked (coupling/irrigation.py)
        self.native_irrigation = None
        if cfg.surface == "swatplus":
            self._part("irrigation from SWAT+'s channels and reservoirs", lambda: self._native_irrigation(cfg, swat_dir))
        # lakes: SWAT+'s reservoirs holding MODFLOW 6's lakes' water (coupling/lakes.py)
        self.lakes = None
        if cfg.lakes:
            self._part("[[lakes]]", lambda: self._lakes(cfg, swat_dir, saved))
        # groundwater budgets by area (budget.py, [budget] areas): the areas now, their packages on the first day
        self.areas = self.area_budget = None
        if cfg.budget_areas:
            self._part("[budget]", lambda: self._budget_areas(cfg, swat_dir))

        # stream-aquifer exchange (built on the first day, once MODFLOW 6's river package has its entries)
        self.exchange = None
        self.due = {c: 0.0 for c in ex_channels}  # yesterday's exchange, m3 per channel, applied in SWAT+ today
        if saved and saved.get("exchange_due"):
            self.due = dict(saved["exchange_due"])
        self._saved_limit = saved.get("limit_lowered") if saved else None
        self.hec_links = None  # [exchange] links: MODFLOW 6's exchange to HEC's routes (coupling/hec_exchange.py)
        if ex and ex.get("links"):
            self.hec_links = HX.links_from_config(ex)
            for lk in self.hec_links.values():   # a link's loss from HEC-RAS is a withdrawal lateral, as a user's
                if lk.model == "ras" and lk.loss is not None:
                    self.router.ras_out.add(lk.loss)
            for lk in self.hec_links.values():
                for r in (lk.gain, lk.loss):
                    if r is None:
                        continue
                    self._part("[exchange]", lambda r=r: self.router.check(r))
                k = f"exchange:{lk.name}:"
                L.pair(k + "due", [k + "applied", k + "shortfall"], rtol=FLOAT32)
            tol = ex.get("owed_tolerance", OWED_TOLERANCE)
            if isinstance(tol, bool) or not isinstance(tol, (int, float)) or not 0 <= tol:
                self._problem(ValueError(f"[exchange] owed_tolerance must be a share of the run's losses from the "
                                         f"links, 0 or more, not {tol!r}"))
        elif ex:
            for c in ex_channels:
                if not self.direct_exchange:
                    self._part("[exchange]", lambda c=c: self.router.check(f"swat:point_source:gw_{c}"))
                    self._part("[exchange]", lambda c=c: self.router.check(f"swat:place_of_use:seep_{c}"))
                k = f"exchange:{c}:"
                L.pair(k + "due", [k + "applied", k + "shortfall"], rtol=FLOAT32)
            L.zero("swatplus:aquifer_outflow", atol=1e-9)
            tol = ex.get("owed_tolerance", OWED_TOLERANCE)
            if isinstance(tol, bool) or not isinstance(tol, (int, float)) or not 0 <= tol:
                self._problem(ValueError(f"[exchange] owed_tolerance must be a share of the run's losses from the "
                                         f"channels, 0 or more, not {tol!r}"))

        # utilities, users, rules
        # water users' parameters (calibration, model user; B8): each user's or system's settings, multiplied
        from .calibration import calibrated_system, user_parameters
        self._user_params = user_parameters(self.parameters, [u.name for u in cfg.users],
                                            [u["name"] for u in cfg.utilities])
        self.utilities = ordered({
            u["name"]: UtilityChain.from_config(
                u if u.get("component") else calibrated_system(self._user_params.get(f"utility:{u['name']}"), u),
                cfg.path.parent) for u in cfg.utilities})
        held = (saved or {}).get("utilities_held") or {}
        self.system_components = {}  # a system whose demand comes from a component (B3): its WaterUser
        for u in self.utilities.values():
            if u.component is not None:
                self._part(f"utility {u.name}", lambda u=u: self._system_component(u, L))
            elif cfg.transport and any(c.land > 0 for c in u.customers):  # (as a component's returns' mass)
                on_land = [c.name for c in u.customers if c.land > 0]
                self._problem(NotImplementedError(
                    f"utility {u.name}: customers {on_land} put water on the land (land, land_to), and its mass with "
                    "transport isn't built"))
        from .operations import flowby_routes
        self._flowby_routes = flowby_routes(cfg.rules)  # route -> the flow_by rule capping it
        for u in self.utilities.values():  # a system whose sources an operating rule caps books what it held back
            u.tracked = any(x.route in self._flowby_routes or x.fallback is not None or x.floor is not None
                            for x in u.sources)
        for u in self.utilities.values():
            u.declare(L, rtol=FLOAT32)
            if u.name in held:
                u.held = held[u.name]
            for s in u.sources:
                if s.effluent is not None and s.effluent not in self.utilities:
                    self._problem(ValueError(f"utility {u.name}: source {s.route}: no utility {s.effluent!r}"))
            for route in u.routes():
                if kind(route)[0] == "user":  # a user its outfall feeds (config.fed_users; _add_user)
                    continue
                if route.removeprefix("well:") not in self._wells_left_out:
                    self._part(f"utility {u.name}", lambda r=route: self.router.check(r))
        self.users = []
        self._fed_species = {}  # a user a plant's outfall feeds -> the species it takes in at the plant's concentration
        self._part("the users the plants feed", lambda: C.fed_users(cfg.utilities, cfg.users))
        # a user drawing from a SWAT+ intake: its return held overnight, sent the next day scaled by the share its
        # intake delivered (_held_returns); what was held at a restart's pause
        self._held = {}
        self._points = {}  # a user holding its wells as arrays (B7) -> its PointMap
        self._soil_users = {}  # a user given its fields' soil (B6) -> ([(hru, weight)], today's values)
        self._soil_day, self._soil_cache = None, {}
        self._point_heads, self._heads_day = {}, (None, None)
        self._held_saved = (saved or {}).get("return_held") or {}
        if users:
            for u in cfg.users:
                self._part(f"user {u.name}", lambda u=u: self._add_user(u, L))
        # the grid slot ([grid], grid.py): a PyPSA network between the users who use its electricity and the plants
        # that make it, its maps checked once the users exist (before a restart replays the plants' days)
        self.grid = None
        if cfg.grid is not None:
            self._part("[grid]", lambda: self._start_grid(cfg, users, saved, restart, L))
        # AERMOD on the plants' hourly emissions (coupling/aermod.py), once the grid has its plants
        if cfg.aermod is not None:
            self._part("[aermod]", lambda: self._start_aermod(cfg, saved, L))
        # nested SWMM sites (coupling/swmm.py)
        self.sites = []
        # a restart replays each site through the saved days (docs/design.md, A nested site's mass and heat, part 4)
        self._sites_saved = (saved or {}).get("sites", {})
        self._restart_dir = Path(restart) if restart else None
        if saved and cfg.sites:
            missing = [s.name for s in cfg.sites if s.name not in self._sites_saved]
            if missing:
                self._problem(ValueError(f"sites {missing} aren't in the saved state {restart}: a restart carries on "
                                         "the warm-up's sites"))
        if cfg.sites:
            # each in a worker process of its own: swmm-toolkit holds one model per process (coupling/site_worker.py)
            for s in cfg.sites:
                self._part(f"site {s.name}", lambda s=s: self._add_site(s, L))
        self._site_offset = {site.name: site.offset for site in self.sites}
        if getattr(self, "_dated_land", None) and self.swat is not None:
            self._part("the sites' land handed over on a date", lambda: self._handover_setup(L, saved))
        # water into the sites' nodes (routes.py, swmm:<site>:<node>), checked once the sites exist
        self.router.sites = {site.name: site for site in self.sites}
        self._site_state = {site.name: (self._sites_saved[site.name]["state"] if site.name in self._sites_saved
                                        else site.state()) for site in self.sites}
        self._part("routes into SWMM", self.router.check_swmm)
        # the HEC slots (docs/design/hec-slots.md), where the surface model stands
        if cfg.hechms is not None or cfg.hecras is not None:
            self._part("the HEC slots", lambda: self._start_hec(cfg, L, saved))
        elif saved and saved.get("hec"):
            self._problem(ValueError(f"the saved state in {saved['_folder']} was run with HEC slots and this run has "
                                     "none: a restart carries the same slots"))
        # HSPF in the surface model's place (docs/design/hspf-slot.md)
        if cfg.hspf is not None:
            self._part("[hspf]", lambda: self._start_hspf(cfg, saved, L))
        elif saved and saved.get("hspf"):
            self._problem(ValueError(f"the saved state in {saved['_folder']} was run with [hspf] and this run has "
                                     "none: a restart carries the same slots"))
        if self.recharge is not None and getattr(self, "mf6_steps", None):
            # what the senders sent today is received at the step's end or held till then
            L.pair("recharge:sent_to_groundwater", ["recharge:received", "recharge:held_change"])
        elif self.recharge is not None:
            L.pair("recharge:received", self._recharge_senders)
        # intakes from the aquifer: each user on a configured well, for each species its component takes
        self.intakes = []  # (user, WaterUser, input variable, species, well)
        self._well_c = {}  # species -> well -> the concentration of the water it gave on the day just solved
        for u, wu in self.users:
            k, name = kind(u.withdrawal)
            if k != "well" or (name not in wells and f"well:{name}" not in groups):
                continue
            takes = set(wu.bmi.get_input_var_names())
            for sp in self.transport:
                var = f"water_user_intake_water_{sp}__mass_concentration"
                if var not in takes:
                    continue
                if var in (u.inputs or {}):
                    self._problem(ValueError(f"user {u.name}: {var} is set from the aquifer ([transport.{sp}]); "
                                             "remove its constant input"))
                    continue
                self.intakes.append((u.name, wu, var, sp, name))
        self._set_intakes()
        # what a user's return to the ground carries: what its component reports, or the [[ground]] entry's stated
        # concentration (docs/design.md, Mass through the human-system routes)
        self._ground_cfg = {g.name: g for g in cfg.ground}
        stated = {g.name: g.concentration for g in cfg.ground}
        for u, wu in self.users:
            for route in (u.returns, *u.parts.values()):
                k, name = kind(route)
                if k != "ground" or name not in stated:
                    continue
                missing = [sp for sp in self.transport if sp not in wu.constituents and sp not in stated[name]]
                if missing:
                    self._problem(ValueError(f"user {u.name} returns to ground:{name} reporting no {missing}, and "
                                             f"[[ground]] {name} states no concentration for them"))
        users_by_name = {u.name: wu for u, wu in self.users}
        # operations (operations.py): transfers, and the reservoirs' pools and restrictions the rules read and set
        from . import operations as OP
        self.transfers = {}
        held_t = (saved or {}).get("transfers_held") or {}
        for x in cfg.transfers:
            self._part(f"transfer {x['name']}", lambda x=x: self._add_transfer(x, held_t.get(x["name"], 0.0), L))
        self.pools = OP.pools(swat_dir) if swat_dir is not None else {}
        self.restricted = {}  # system -> its classes behind a restriction
        self._restricted_components = set()  # systems whose component takes a restriction's outdoor cut (B3)
        # stream temperature during the run ([outputs] temperature = true): the reach heat balance each day after
        # MODFLOW 6, from the models' values in memory (temperature.Stepper); rules read it the next day
        self.stream_temperature = None
        if cfg.outputs.get("temperature"):
            self._part("[outputs] temperature", lambda: self._stream_temperature(swat_dir, saved))
        self.rules = []
        self._flowbys = {}  # flow_by rule name -> {settings, parties} (docs/design/flow-by-and-storage.md)
        for r in cfg.rules:
            self._part(f"rule {r.get('name', r['kind'])}", lambda r=r: self._add_rule(r, users, users_by_name))
        self._part("the operating rules' links", self._link_operations)
        self.rule_memory = {}

        # salt: chloride through the land, the aquifer and the streams (salt.py)
        self.salt = {}
        for sp in cfg.salt:
            self._part(f"[salt.{sp}]", lambda sp=sp: self._salt(cfg, sp, swat_dir, restart))
        for sp in self.land_sources:  # septic counted once, as salt's (docs/design.md, Mass through the human-system
            routed = self._routed_septic()  # routes, part 3)
            land = [x.name for x in cfg.transport[sp]["sources"] if x.group == "septic" and not x.outside_routes]
            if routed and land:
                self._problem(ValueError(
                    f"[transport.{sp}] land source {land[0]} (group septic) and septic water on ground: routes "
                    f"({', '.join(routed[:3])}) would count the same septic {sp} twice: build the land source "
                    "without the routes' customers and say so with outside_routes = true, or drop one"))
        # the mass through the water systems and into SWAT+'s point sources (docs/design.md, Mass through the
        # human-system routes)
        self._system_species, self._ps_species, self.system_intakes = [], {}, []
        self._recharge_mass_senders = {}  # species -> the sites' recharge mass accounts, beside the surface model's
        if self.transport:
            self._part("the water systems' mass", lambda: self._systems_mass(cfg, swat_dir))
        if self.sites:
            self._part("the sites' mass", self._sites_mass)
        self._site_loads = {}   # (point source, constituent) -> the sites' passed accounts on it
        from .coupling.swmm import load_pairs
        self._load_pairs = {site.name: load_pairs(site.cfg.loads) for site in self.sites if site.cfg.loads}
        if any(site.cfg.loads for site in self.sites):
            self._part("the sites' loads into SWAT+", lambda: self._sites_loads(L))
        # SWAT+'s channels' own books: each channel's day closed, on unless [checks] says otherwise (channels.py)
        self.channel_water = None
        if cfg.surface == "swatplus" and self.sw is not None:
            self._part("[checks] channel_water", lambda: self._channel_water(cfg, saved))
        if self._land_cfg and self.transport:
            self._part("[[land]]", self._land_users_check)
            for sp in self.transport:
                for name in self._land_cfg:
                    if f"land:{name}" in self.router.used and sp in self.surface:
                        L.pair(f"transport:{sp}:land:{name}:sent", f"transport:{sp}:land:{name}:received",
                               rtol=FLOAT32)
        if self.transfers and (self.salt or self.surface):
            self._part("the transfers' mass", self._transfers_mass)

        # outputs
        out = cfg.outputs
        self.out_channels = out.get("channels", channels)
        self._ch_index = {c: channels.index(c) for c in self.out_channels}
        self.out_heads = []
        for h in out.get("heads", []):
            self._part(f"head output {h['name']}",
                       lambda h=h: self.out_heads.append((h["name"], self.mf6.node(*h["cell"], model=h.get("model")))))
        self.series: dict[str, list[float]] = {f"flow:{c}": [] for c in self.out_channels}
        # NextGen: flow at each nexus, from the flowpaths draining to it (the hydrofabric's topology)
        self._nexus: dict[str, list[int]] = {}
        for c, nx in getattr(self.swat, "nexus", {}).items():
            if c in self._ch_index and nx:
                self._nexus.setdefault(nx, []).append(self._ch_index[c])
        self.series.update({f"flow:{nx}": [] for nx in self._nexus})
        if cfg.rivers:
            for c in self._river_objects(cfg.rivers):
                self.series[f"baseflow:{c}"] = []
        self.series.update({f"head:{n}": [] for n, _ in self.out_heads})
        if self.stream_temperature is not None:  # each output channel's outflow temperature, C
            self.series.update({f"temperature:{c}": [] for c in self.out_channels})
        for sp in self.salt:  # each output channel's concentration (mg/L) and conductance (uS/cm)
            self.series.update({f"{sp}_mg_l:{c}": [] for c in self.out_channels})
        if self.salt and cfg.salt_conductance is not None:
            self.series.update({f"conductance_us_cm:{c}": [] for c in self.out_channels})
        if self.hms is not None:  # each outlet's flow at the day's end, m3 s-1
            self.series.update({f"flow:hms:{e}": [] for e in self.hms.outlets})
            self.series.update({f"air:hms:{s}": [] for s in self.hms.thermo})
            self.series.update({f"snow:hms:{s}": [] for s in self.hms.snowy})
        if self.ras is not None:  # each outlet section's flow and stage at the day's end, m3 s-1 and m
            for x in self.ras.outlets:
                self.series.update({f"flow:ras:{x}": [], f"stage:ras:{x}": []})
                if self.ras.temperature:  # the day's mean water temperature in the cell above it, deg C
                    self.series[f"temperature:ras:{x}"] = []
            for r in self.ras.withdrawals:  # each lateral users draw from: what it gave (m3 s-1), its cell's deg C
                self.series[f"withdrawal:{r}"] = []
                if self.ras.temperature:
                    self.series[f"temperature:{r}"] = []
        if self.aermod is not None:  # the day's highest hourly concentration at the fence, and the basin's deposition
            sp = self.aermod.sp
            self.series.update({f"conc:aermod:{sp}:fence": [], f"deposited:aermod:{sp}": []})
        if self.hspf is not None:  # each outlet's and listed reach's mean outflow over the day, m3 s-1
            self.series.update({f"flow:hspf:{r}": [] for r in self.hspf.series_reaches})

        if saved:
            L.load(saved["ledger"])
            self.series = saved["series"]
            self.rule_memory = saved["rule_memory"]
            for u, wu in self.users:
                pm = self._points.get(u.name)
                if pm is not None and pm.head:  # its wells' past heads aren't kept: its own state carries it (B7)
                    f = Path(restart) / "users" / f"{u.name}.state"
                    if not f.exists() or not hasattr(wu.bmi, "set_state"):
                        raise ValueError(f"user {u.name}: a restart of a user holding its wells as arrays needs its "
                                         "component's state (get_state and set_state) saved with the warm-up")
                    wu.bmi.set_state(f.read_text())
                    continue
                wu.fast_forward(self.day)
            for wu in self.system_components.values():
                wu.fast_forward(self.day)

        # the record of the flow side, for replays of the salt (replay.py; [replay] record)
        self.recorder = None
        if cfg.replay_record is not None and _problems is None:
            from .replay import Recorder
            self.recorder = Recorder(self, restart, users=users, heads=heads, prepare=prepare)

    # ---------- start-up, and checks ----------
    def _problem(self, e: Exception):
        """A problem at start-up: raised in a run, listed in a check, which carries on."""
        if self._problems is None:
            raise e
        self._problems.append(e.args[0] if isinstance(e, KeyError) and e.args else str(e))

    def _part(self, where: str, fn):
        """One part of the start-up: in a run it is just called, and a problem stops the run; in a check (Basin.check)
        a problem is listed under ``where`` and the start-up goes on without that part."""
        if self._problems is None:
            return fn()
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 (a check lists every kind of problem)
            msg = e.args[0] if isinstance(e, KeyError) and e.args else str(e)
            self._problems.append(msg if msg.startswith(where) else f"{where}: {msg}")
            return None

    def _stream_temperature(self, swat_dir, saved):
        """``[outputs] temperature = true``: the reach heat balance during the run (temperature.Stepper)."""
        from .temperature import Stepper
        if self.cfg.outputs["temperature"] is not True:
            raise ValueError(f"[outputs] temperature is true or left out; got {self.cfg.outputs['temperature']!r}")
        if swat_dir is None:
            raise ValueError("[outputs] temperature reads SWAT+'s channels and HRUs; the surface model isn't SWAT+")
        self.stream_temperature = Stepper(swat_dir, self.sw, self.start,
                                          saved=saved.get("temperature") if saved else None)
        self.stream_temperature.declare(self.ledger)

    def _channel_water(self, cfg, saved):
        """``[checks] channel_water``: each SWAT+ channel's day closed from what swatplus-bmi reports of it
        (channels.py). Off only when said; a swatplus-bmi that doesn't report all of a channel's day is a warning
        naming what it lacks, and the run goes on without the books."""
        from . import channels as CH
        if cfg.channel_water == "off":
            warnings.warn("[checks] channel_water = \"off\": SWAT+'s channels keep no books, so water made or lost "
                          "inside its channel routing isn't caught", CH.ChannelWaterWarning, stacklevel=3)
            return
        if self.sw.has(CH.STORAGE[0][1]) and not len(self.sw.names(CH.STORAGE[0][1])):
            return  # a project of HRUs only
        gone = CH.missing(self.sw)
        if gone:
            warnings.warn(f"[checks] channel_water: the installed swatplus-bmi doesn't report all of a channel's day "
                          f"(no {', '.join(gone)}), so SWAT+'s channels keep no books and water made or lost inside "
                          "its channel routing isn't caught", CH.ChannelWaterWarning, stacklevel=3)
            return
        self.channel_water = CH.ChannelWater(self.sw, cfg.channel_water, cfg.channel_water_rtol,
                                             cfg.channel_water_atol, saved.get("channel_water") if saved else None)

    def _hru_water(self, cfg, swat_dir, saved):
        """``[outputs] recirculation = true``: each HRU's percolation, groundwater into the soil and where the soil's
        water went, summed over the run for ``balance.recirculation``. Reads only."""
        from .balance import HruWater
        if cfg.outputs["recirculation"] is not True:
            raise ValueError(f"[outputs] recirculation is true or left out; got {cfg.outputs['recirculation']!r}")
        if swat_dir is None:
            raise ValueError("[outputs] recirculation reads SWAT+'s HRUs; the surface model isn't SWAT+")
        self.hru_water = HruWater(self.sw, S.hru_areas(swat_dir), saved.get("hru_water") if saved else None)

    def _recharge(self, cfg, swat_dir, saved):
        """Recharge from the surface model's aquifers or HRUs into MODFLOW 6's cells, and groundwater back up into the
        soil (its SWAT+ side; MODFLOW 6's on the first day)."""
        L = self.ledger
        var = RC.SOURCES[cfg.recharge_source]
        if not self.sw.has(var):
            raise ValueError(f"[recharge] source = {cfg.recharge_source} needs the surface model's {var} "
                             "(swatplus-bmi 0.6.0 for HRU percolation)")
        objects = self.sw.names(var)
        self.map = self._area_map(cfg.recharge_map, objects)
        if cfg.recharge_source == "hru":  # each HRU's area SWAT+ still routes (a site's land is SWMM's)
            areas = {h: a * getattr(self, "hru_kept", {}).get(h, 1.0) for h, a in S.hru_areas(swat_dir).items()}
        else:
            areas = S.aquifer_areas(swat_dir) if swat_dir else self.swat.areas
        source = np.array([areas[a] for a in objects])
        self.map.check(self.mf6.cell_area, source, cfg.area_rtol)
        if cfg.recharge_source == "hru":
            self.ground_map = self.map  # each HRU's ground in each cell, for groundwater up into the soil
            # each HRU's rows scaled to its area in SWAT+: the map places, never adds or loses (mapping.py)
            self.map = self.map.conserving(source)
            aquifers = self.sw.names(RC.RECHARGE) if self.sw.has(RC.RECHARGE) else []
            if aquifers:  # SWAT+'s own aquifer recharge, the same percolation summed by aquifer (recharge.py)
                a = S.aquifer_areas(swat_dir)
                self.aquifer_check = np.array([a[x] for x in aquifers])
                # the files' precision bounds the pair on days a few small HRUs carry the recharge (Nov 13, 2026)
                prec = S.hru_area_precision(swat_dir)
                self.aquifer_bound = np.array([prec[h] for h in self.sw.names(RC.PERCOLATION)])
                L.pair("recharge:made", "recharge:swat_aquifers", rtol=RC.AQUIFER_RTOL, bound="recharge:precision")
        uzf = self._recharge_uzf(cfg, saved) if cfg.recharge_uzf is not None else None
        if uzf is None and saved and saved.get("_uzf") is not None:
            raise ValueError("the saved state holds UZF's waves ([recharge.uzf]), and this run has no [recharge.uzf]: "
                             "a restart carries on the warm-up's settings")
        delay = self._recharge_delay(cfg, saved, uzf) if cfg.recharge_delay is not None else None
        if delay is None and saved and saved.get("recharge_delay"):
            raise ValueError("the saved state holds recharge in [recharge.delay]'s store, and this run has no delay: "
                             "a restart carries on the warm-up's settings")
        self.recharge = RechargeLink(self.swat, self.mf6, self.map, cfg.recharge_package, source, var, delay=delay,
                                     uzf=uzf)
        # groundwater up into the soil: SWAT+'s side now, MODFLOW 6's on the first day (coupling/gwsoil.py)
        if cfg.groundwater_to_soil:
            gs = cfg.groundwater_to_soil
            wt = gs["rule"] == "water_table"
            # each HRU's land surface, for the check of MODFLOW 6's top at the profile's bottom (water_table) or a
            # warning that the model looks built for it (drain, gwflow); or each cell's, from a file (water_table)
            elev = S.hru_elevations(swat_dir)
            land = np.array([elev[h] for h in self.ground_map.objects])
            land_cells = land_rows = None
            piece = gs.get("drains", "cell") == "piece"
            if piece:  # each map row's land surface, each piece's drain (checked per row at the package's rewrite)
                land_rows = G.read_row_land(gs["land_surface"], self.ground_map, self.mf6.node)
            elif wt and gs.get("land_surface") and G.is_per_row(gs["land_surface"]):  # each map row's, its order
                land_rows = G.read_row_land(gs["land_surface"], self.ground_map, self.mf6.node)
                if gs.get("cell_land_surface"):  # the whole cell's, for the check of MODFLOW 6's top
                    land_cells = G.read_land_surface(gs["cell_land_surface"], self.mf6.node,
                                                     len(self.mf6.cell_area))
            elif wt and gs.get("cell_land_surface"):
                raise ValueError("[groundwater_to_soil] cell_land_surface goes with a land_surface file per map row "
                                 "(an object column); a per-cell file is land_surface itself")
            elif wt and gs.get("land_surface"):
                land_cells = G.read_land_surface(gs["land_surface"], self.mf6.node, len(self.mf6.cell_area))
            self.gw_soil = GroundwaterToSoil(self.sw, self.ground_map, source, gs["rule"], gs["cap"],
                                             gs["package"], saved.get("gw_soil_due") if saved else None,
                                             held_lateral=gs.get("held_lateral", "none"), land=land,
                                             top_tolerance=float(gs.get("top_tolerance", 1.0)),
                                             saved=saved.get("gw_soil_state") if saved else None,
                                             n_cells=len(self.mf6.cell_area), land_cells=land_cells,
                                             land_rows=land_rows,
                                             modflow6_top=gs.get("modflow6_top", "profile_bottom"),
                                             drains=gs.get("drains", "cell"),
                                             saved_pieces=saved.get("_gw_soil_pieces") if saved else None,
                                             ponded=np.isin(self.ground_map.objects, list(S.ponded_hrus(swat_dir))))
            if wt:  # what no layer could take goes back to MODFLOW 6 as recharge the same day it was due
                L.pair("gw_soil:due", ["gw_soil:received", "gw_soil:not_taken"], rtol=FLOAT32)
                L.pair("gw_soil:not_taken", "gw_soil:returned")
            else:
                L.pair("gw_soil:due", "gw_soil:received", rtol=FLOAT32)
        # recharge:received is paired with every sender once the sites are added (_add_site): the surface model's,
        # groundwater SWAT+'s soil didn't take, and each site's
        to_rch = "recharge:sent"
        if uzf is not None:  # [recharge.uzf]: the percolation on UZF's land cells to UZF, the rest to the package
            to_rch = "recharge:to_rch"
            L.pair("recharge:sent", ["recharge:to_uzf", "recharge:to_rch"])
            L.pair("recharge:to_uzf", "uzf:applied")  # what UZF took is what was set
            # UZF's own budget: applied = into the groundwater + its storage change + rejected, within closure_rtol
            L.pair("uzf:applied", ["uzf:to_water_table", "uzf:storage_change", "uzf:rejected"], rtol=0.0,
                   bound="uzf:closure_bound")
        self._recharge_senders = [to_rch]
        if delay is not None:  # through the store first: what left the soil = what the store let go + its change
            L.pair(to_rch, ["recharge:delay:released", "recharge:delay:store_change"])
            self._recharge_senders = ["recharge:delay:released"]
        if uzf is not None:  # recharge:received is the package's and UZF's flow into the groundwater together
            self._recharge_senders.append("uzf:to_water_table")
        if self.gw_soil is not None and self.gw_soil.rule == "water_table":
            self._recharge_senders.append("gw_soil:returned")
        # what the surface model made, and what the map added to it (+) or couldn't place (-): water from outside
        L.pair("recharge:sent", ["recharge:made", "recharge:by_the_map"])

    def _recharge_uzf(self, cfg, saved):
        """[recharge.uzf]: SWAT+'s percolation as UZF's infiltration on its land cells (coupling/uzf.py), checked at
        start-up, with a restart's waves to put back on the first day."""
        u = cfg.recharge_uzf
        if isinstance(self.mf6, Models):
            raise ValueError("[recharge.uzf] with several groundwater models coupled isn't built")
        steady = EX.steady_periods(self.mf6.ws, self.mf6.model)
        if steady is not None:
            raise ValueError(f"[recharge.uzf]: MODFLOW 6 solves a period without storage ({steady}); UZF's waves start "
                             "at the first transient period and a steady one resets them, so a run with UZF is "
                             "transient throughout ([modflow6] storage makes a model handed over steady transient)")
        chosen = UZ.read_cells(u["cells"], self.mf6.node) if u.get("cells") else None
        link = UZ.UzfLink(self.mf6, u["package"], self.map.node, chosen, u["sy_tolerance"], u["closure_rtol"])
        link.sync_water_table()  # UZF's water table from the heads in memory (a warm start's), before its waves start
        st = (saved or {}).get("_uzf")
        if saved is not None and st is None:
            raise ValueError("[recharge.uzf]: the saved state has no UZF waves (its warm-up ran without UZF); a restart "
                             "carries on the warm-up's settings")
        if st is not None:
            link.restore(st)
        self.uzt = {}  # species -> coupling/uzt.py's UztLink: the percolation's mass through UZF's cells
        bad = []
        for sp, t in self.transport.items():
            z = UT.UztLink(t, link, u.get("uzt", "uzt"), u["closure_rtol"])
            bad += z.problems()
            t.uzt = z.package
            self.uzt[sp] = z
        if bad:
            raise ValueError("[recharge.uzf] with [transport]: the percolation's mass can't go through UZF's cells as "
                             "the transport models are:\n- " + "\n- ".join(bad))
        c = link.summary_cells()
        warnings.warn(f"{u['package'].lower()}: UZF takes SWAT+'s percolation as infiltration on {c['land']} cells "
                      f"({c['chained']} UZF cells chained below them), [recharge] the rest; its rejected water is "
                      "reported (uzf:rejected), leaving the coupled models", EX.TakeoverNote, stacklevel=2)
        return link

    def _recharge_delay(self, cfg, saved, uzf=None):
        """[recharge.delay]: each cell's tau (the config's, times calibration's multipliers) and the store, empty
        or a restart's (coupling/recharge.py's ``RechargeDelay``). With [recharge.uzf] the cells UZF takes need none."""
        mult = {}
        for q in self.parameters:  # model recharge, target delay.tau:all or delay.tau:zone=<id>
            if q.model != "recharge":
                continue
            what, _, where = q.target.partition(":")
            if what != "delay.tau" or not where:
                raise ValueError(f"parameter {q.name}: a recharge parameter's target is delay.tau:all or "
                                 f"delay.tau:zone=<id>, not {q.target!r}")
            if where in mult:
                raise ValueError(f"parameter {q.name}: a second parameter for delay.tau:{where}")
            mult[where] = q.value
        mapped = self.map.node if uzf is None else self.map.node[~uzf.on[self.map.node]]
        tau = RC.delay_tau(cfg.recharge_delay, len(self.mf6.cell_area), self.mf6.node, mapped, mult)
        st = (saved or {}).get("recharge_delay")
        if saved is not None and st is None:
            raise ValueError("[recharge.delay]: the saved state has no delay store (its warm-up ran without the "
                             "delay); a restart carries on the warm-up's settings")
        return RC.RechargeDelay(tau, np.asarray(st["store"], float) if st else None, st["start"] if st else None,
                                mass=st.get("mass") if st else None, mass_start=st.get("mass_start") if st else None)

    def _check_user_start(self, name: str, comp):
        """A component with a calendar must start at the run's first midnight (user_start_problem)."""
        problem = user_start_problem(comp.get_time_units(), self.start, self.cfg.utc_offset)
        if problem:
            raise ValueError(f"user {name}: {problem}")

    def _add_user(self, u, L):
        if u.phases:  # its size on a dated schedule: a component per phase's config, stepped together (phases.py)
            from .phases import PhasedUser
            comp = PhasedUser(lambda: load_component(u.component), u.phases, self.start,
                              self.folder / "users" / u.name, limit=(u.variables or {}).get("limit"),
                              dry_mode=(u.variables or {}).get("dry_mode"))
        else:
            comp = load_component(u.component)
        u = self._calibrated_user(u)
        u = dataclasses.replace(u, config=self._constrained_config(u, u.config))  # its standalone pass first (B20)
        wu = WaterUser(u.name, comp, str(u.config) if u.config else None,
                       variables=u.variables or None, constituents=u.constituents,
                       report=u.report or None)
        if not u.phases:
            self._check_user_start(u.name, comp)
        wu.inputs = self._forcing(u, comp)  # after initialize, when a component's inputs are known
        if u.return_temperature is not None and "temperature" in wu.var:
            raise ValueError(f"user {u.name}: return_temperature is stated, and its component reports the returned "
                             f"water's temperature ({wu.var['temperature']}); one or the other")
        if kind(u.withdrawal)[0] == "swmm":  # from a storage unit the site lists in withdrawals (checked once built)
            if u.withdrawal in [x.returns for x in self.cfg.users] + [
                    r for x in self.cfg.utilities for r in [x.get("outfall")] + [
                        o.get("route") for o in x.get("outfalls", []) if isinstance(o, dict)] if r]:
                raise ValueError(f"user {u.name}: withdrawal from {u.withdrawal}, which water is also put into; SWMM "
                                 "books a node's lateral flow net, so the two can't be told apart")
            self.router.swmm_out.add(u.withdrawal)
        if kind(u.withdrawal)[0] == "ras":  # from a lateral, as a negative flow (coupling/hecras.py, Withdrawals)
            into = [x.returns for x in self.cfg.users] + [r for x in self.cfg.users for r in x.parts.values()] + [
                r for x in self.cfg.utilities for r in [x.get("outfall")] + [
                    o.get("route") for o in x.get("outfalls", []) if isinstance(o, dict)] if r]
            if self.cfg.hechms is not None:
                into += [r for v in self.cfg.hechms["outlets"].values() for r, _ in C.outlet_parts(v)]
            into += [r for st in self.cfg.sites for r in [*st.outfalls.values(), st.flooding] if r]
            if u.withdrawal in into:
                raise ValueError(f"user {u.name}: withdrawal from {u.withdrawal}, which water is also put into; one "
                                 "sign a HEC-RAS lateral (docs/design/hec-slots.md, Withdrawals from RAS)")
            self.router.ras_out.add(u.withdrawal)
            self._ras_intake(u, wu)
        for route in (u.withdrawal, u.returns, *u.parts.values()):
            k, name = kind(route)
            if k == "land" and ":" in name:
                raise ValueError(f"user {u.name}: {route} puts its water on a SWMM site's subcatchments; a user's "
                                 "water there isn't built (its return is held overnight with its mass for SWAT+'s "
                                 "fields). A water system's land_to can go there, or the user returns to the system")
            if k == "none":
                continue
            if k in ("utility", "plant"):
                if name not in self.utilities:
                    raise KeyError(f"user {u.name}: no utility named {name!r}")
            elif not (k == "well" and name in self._wells_left_out) and not (
                    k == "wellfield" and any(r[5:] in self._wells_left_out for r in self.cfg.wellfields.get(name, ()))):
                self.router.check(route)
        supply, back = kind(u.withdrawal)[0], kind(u.returns)[0]
        k = f"user:{u.name}:"
        if supply in ("plant", "user"):  # the plant's outflow (or a user's return, B2) in, as the day's mean
            # rate, read from the ledger by day
            src = kind(u.withdrawal)[1]
            if wu.inflow_var is None or "inflow" not in wu.var:
                raise ValueError(f"user {u.name}: {u.withdrawal} feeds it, and "
                                 f"{u.component} takes no inflow ({INFLOW}) or reports none it received "
                                 "(water_user_water__inflow_volume_flux); or map them, variables.inflow_input and "
                                 "variables.inflow")
            wu.inputs[wu.inflow_var] = self._by_day(k + "inflow", 1.0 / DAY)
            L.pair(f"utility:{src}:outfall" if supply == "plant" else f"user:{src}:return_to:user:{u.name}",
                   k + "inflow")
            L.pair(k + "inflow", k + "inflow_taken")  # it takes in all the plant sends
        elif "inflow" in wu.var:  # water received from no plant would come from nowhere
            L.zero(k + "inflow_taken", atol=0.0)
        self._delivered_input(k, wu)  # what its source delivered yesterday, given back (B4)
        if u.soil is not None:
            self._soil_setup(u, wu)
        parts = u.parts
        for dest, route in parts.items():  # returns by destination (B1): each part its component reports, its route
            if f"{dest}_return" not in wu.var:
                raise ValueError(f"user {u.name}: {dest}_return = {route!r}, and {u.component} reports no {dest} "
                                 f"return (water_user_water__{dest}_return_volume_flux; or map one, "
                                 f"variables.{dest}_return)")
            unsplit = sorted(set(wu.constituents) - set(wu.part_constituents.get(dest, {})))
            if unsplit:
                raise ValueError(f"user {u.name}: its component reports {unsplit} in its return and not the part of "
                                 f"it in its {dest} return (water_user_{dest}_return_water_<name>__mass_flux), so "
                                 "its returns' mass can't be split")
        if "land" in parts and back == "land" and kind(parts["land"])[0] == "land":
            raise ValueError(f"user {u.name}: its return and its land_return both go to the land; one land route "
                             "a user")
        if parts:  # what it returns, or with a hold what it sends today (yesterday's), by route
            held = self._scaled_by_delivery(u)  # (with parts a user on a system is held whole, below)
            L.pair(k + ("return_sent" if held else "return"),
                   [k + f"return_to:{r}" for r in (u.returns, *parts.values())])
        if WELL_Q in wu.bmi.get_output_var_names():  # its wells as arrays, one value a well (B7)
            self._points[u.name] = self._point_map(u, wu)
        self.users.append((u, wu))
        if "inflow" in wu.var:  # what it received from a plant is in its balance beside what it withdrew
            L.pair(k + "withdrawal", [k + "consumption", k + "return", k + "storage_less_gain_inflow"])
        else:
            L.pair(k + "withdrawal", [k + "consumption", k + "return", k + "storage_less_gain"])
        if back == "none" and parts:
            raise ValueError(f"user {u.name}: returns by destination, and no return route; give it one")
        if self._land_of(u) is not None and supply not in ("well", "wellfield", "swat:place_of_use", "utility"):
            raise ValueError(f"user {u.name}: water onto the land comes from a well, an intake or a water system, "
                             f"not {u.withdrawal}")
        if self._scaled_by_delivery(u):
            # (a return to the land is held overnight whatever its supply: its mass is the delivered water's, known
            # only after the models' day; docs/design.md, Mass through the human-system routes, part 4)
            # the intake's or the system's delivery is known only after the models' day, and the return enters them
            # before it: the day's use scales by the share delivered (_user_share). Its return leaves the next day
            # (held here), or, to a system's sewer, goes with that system's held outflow
            L.pair(k + "withdrawal", [k + "delivered", k + "unmet"], rtol=FLOAT32)
            L.pair(k + "delivered", [k + "consumption_met", k + "return_due", k + "storage_less_gain_met"],
                   rtol=FLOAT32)
            # (a user on a system returning to its sewer goes with the system's held outflow; one with returns by
            # destination is held whole, its parts with it, since the others leave before the share is known)
            if not (supply == "utility" and back == "utility" and not parts):
                self._held[u.name] = self._held_saved.get(u.name) or {"vol": 0.0, "kg": {}, "heat": None,
                                                                      "parts": {}}
                L.pair(k + "return_due", [k + "return_sent", k + "return_held_gain"])

    def _point_map(self, u, wu):
        """A user that holds its wells as arrays (design 0028, B7): each well (an entry of its component's array, in
        ``points`` order) to an entry of its withdrawal's well route and, with septic cells, of its ground route;
        its per-well withdrawal and septic tracked by day; its wells' heads set each day (``_point_inputs``)."""
        from types import SimpleNamespace

        from . import units as U
        bmi = wu.bmi
        n = bmi.get_grid_size(bmi.get_var_grid(WELL_Q))
        if u.points is None:
            raise ValueError(f"user {u.name}: {u.component} reports each well's withdrawal ({WELL_Q}, {n} wells), and "
                             "the user has no points (a CSV of each well's cell, in the component's order)")
        if len(u.points) != n:
            raise ValueError(f"user {u.name}: points lists {len(u.points)} wells, and its component has {n}")
        points = list(u.points)
        if points[0][2] is not None:  # by the component's well ids, into its array order
            if not hasattr(bmi, "well_ids"):
                raise ValueError(f"user {u.name}: points gives well ids, and {u.component} names no wells (well_ids)")
            order = [str(x) for x in bmi.well_ids()]
            by_id = {x: p for p in points for x in [p[2]]}
            if set(order) != set(by_id):
                missing, unknown = sorted(set(order) - set(by_id))[:3], sorted(set(by_id) - set(order))[:3]
                raise ValueError(f"user {u.name}: points' well ids aren't its component's (missing {missing}, "
                                 f"unknown {unknown})")
            points = [by_id[x] for x in order]
        if self.mf6 is None:
            raise ValueError(f"user {u.name}: wells as arrays need a [modflow6] model")

        def entries(route, cells, what):
            k, name = kind(route)
            cfgs = {w.name: w for w in (self.cfg.wells if k == "well" else self.cfg.ground)}
            subs = [x for x, _ in self.router.groups.get(route, ())] or [route]
            table = self.router.wells if k == "well" else self.router.grounds
            if any(self.router._maw(table[x.split(":", 1)[1]][1]) for x in subs):
                raise ValueError(f"user {u.name}: wells as arrays on a multi-aquifer well ({route}) aren't built")
            at = {table[x.split(":", 1)[1]][1]: j for j, x in enumerate(subs)}
            nodes = [self.mf6.node(*c, model=cfgs[name].model) for c in cells]
            out = [at.get(nd) for nd in nodes]
            if None in out:
                i = out.index(None)
                raise ValueError(f"user {u.name}: {what} {i + 1}'s cell {list(cells[i])} isn't one of {route}'s cells")
            return np.asarray(out, int), len(subs), np.asarray(nodes, int)

        if kind(u.withdrawal)[0] != "well":
            raise ValueError(f"user {u.name}: wells as arrays draw from a well: route ([[wells]] with its cells), not "
                             f"{u.withdrawal}")
        well_idx, n_well, nodes = entries(u.withdrawal, [p[0] for p in points], "well")
        f = U.factor(U.VOLUME_FLUX, bmi.get_var_units(WELL_Q), WELL_Q)
        arrays = {"well": (WELL_Q, f)}
        ground = next((r for r in (u.ground_return, u.returns) if r and kind(r)[0] == "ground"), None)
        g = SimpleNamespace(route=None, idx=None, n=0)
        if ground is not None and WELL_GROUND in bmi.get_output_var_names():
            cells = [p[1] for p in points]
            if all(c is not None for c in cells):
                g.route = ground
                g.idx, g.n, _ = entries(ground, cells, "septic")
                arrays["ground"] = (WELL_GROUND, U.factor(U.VOLUME_FLUX, bmi.get_var_units(WELL_GROUND), WELL_GROUND))
            elif any(c is not None for c in cells):
                raise ValueError(f"user {u.name}: points gives some wells a septic cell and not others")
        wu.track(arrays=arrays)
        head = WELL_HEAD in bmi.get_input_var_names()
        if head:
            if WELL_HEAD in (u.inputs or {}):
                raise ValueError(f"user {u.name}: {WELL_HEAD} is set from MODFLOW 6's heads; remove its constant "
                                 "input")
            wu.inputs[WELL_HEAD] = lambda t, name=u.name: self._point_heads[name]
        outs = set(bmi.get_output_var_names())
        for c, v in WELL_COUNTS.items():  # the wells short, dry and over a standard: the day's mean
            if v in outs and f"wells:{c}" not in wu.report:
                wu.report[f"wells:{c}"] = (v, "mean")
        return SimpleNamespace(well=u.withdrawal, well_idx=well_idx, n_well=n_well, nodes=nodes, head=head,
                               ground=g)

    def _point_inputs(self, u, d: int):
        """Before a user holding its wells as arrays steps: each well's cell's head now (yesterday's, MODFLOW 6's
        latest), read once a day for all of them."""
        pm = self._points[u.name]
        if pm.head:
            if self._heads_day[0] != d:
                self._heads_day = (d, np.asarray(self.mf6.head(), np.float64).copy())
            self._point_heads[u.name] = self._heads_day[1][pm.nodes]

    def _soil_setup(self, u, wu):
        """A user given its fields' soil (``soil``, B6): its HRUs and weights (named, or a [[land]] entry's), and the
        inputs its component takes of SOIL_INPUTS, set each day from SWAT+'s soil at the end of yesterday."""
        if self.swat is None:
            raise ValueError(f"user {u.name}: soil is SWAT+'s HRUs' soil; the run has no SWAT+")
        s = u.soil
        if "land" in s:
            if s["land"] not in self._land_cfg:
                raise KeyError(f"user {u.name}: soil = {{land = {s['land']!r}}}: no [[land]] {s['land']!r}")
            hrus = list(self._land_cfg[s["land"]].hrus)
        else:
            hrus = [(h, 1.0 / len(s["hrus"])) for h in s["hrus"]]
        known = set(self.sw.names(SOIL_WATER))
        missing = sorted({h for h, _ in hrus} - known)
        if missing:
            raise KeyError(f"user {u.name}: soil HRUs {missing[:5]} aren't in SWAT+")
        ins = set(wu.bmi.get_input_var_names())
        taken = {v: what for v, what in SOIL_INPUTS.items() if v in ins}
        if not taken:
            raise ValueError(f"user {u.name}: soil is given, and {u.component} takes none of {sorted(SOIL_INPUTS)}")
        self._soil_users[u.name] = (hrus, {})
        for v, what in taken.items():
            wu.inputs[v] = lambda t, name=u.name, what=what: self._soil_users[name][1][what]

    def _soil_inputs(self, u):
        """A user's fields' soil at the end of yesterday, weighted over its HRUs (B6)."""
        hrus, now = self._soil_users[u.name]
        for what in ("water", "field_capacity", "temperature"):
            now[what] = sum(w * self._soil_at(h, what) for h, w in hrus)

    def _point_split(self, u, route: str, vol: float, per_point: np.ndarray, idx, n: int) -> np.ndarray:
        """A user's per-well water (m3) summed onto its route's entries; it must be the route's water."""
        by = np.bincount(idx, weights=per_point, minlength=n)
        if abs(by.sum() - vol) > 1e-9 * max(abs(vol), 1e-12) + 1e-12:
            raise ValueError(f"user {u.name}: its wells' water to {route} ({by.sum()} m3) isn't its {vol} m3 there "
                             "(the arrays must sum to its roles: the withdrawal, and the ground return to its route)")
        return by

    def _ras_intake(self, u, wu):
        """A user drawing from a HEC-RAS lateral whose component reads its intake water's temperature: yesterday's
        daily mean in the lateral's cell [A] (users run before RAS in the day; coupling/hecras.py, Withdrawals)."""
        from .grid import INTAKE_TEMPERATURE
        if self.cfg.hecras is None or self.cfg.hecras["temperature"] is None:
            return
        given = (u.variables or {}).get("intake_temperature")
        takes = set(wu.bmi.get_input_var_names())
        for v in ([given] if given else INTAKE_TEMPERATURE):
            if v in takes:
                if v in (u.inputs or {}):
                    raise ValueError(f"user {u.name}: {v} is set from HEC-RAS's cell ({u.withdrawal}); remove its "
                                     "constant input")
                wu.inputs[v] = lambda t, route=u.withdrawal: self.ras.intake_temperature(route)
                return

    @staticmethod
    def _scaled_by_delivery(u) -> bool:
        """A user whose day is scaled by the share of its withdrawal delivered (``_user_share``): on an intake, a
        water system or a site's storage unit, or returning to the land."""
        return (kind(u.withdrawal)[0] in ("swat:place_of_use", "utility", "swmm", "hms", "ras", "hspf")
                or kind(u.returns)[0] == "land"
                or Basin._land_part(u))

    @staticmethod
    def _land_part(u) -> bool:
        """A user's land return (B1) onto a [[land]] entry; one to offsite: leaves the area like any return."""
        return u.land_return is not None and kind(u.land_return)[0] == "land"

    @staticmethod
    def _land_of(u) -> str | None:
        """The [[land]] entry a user's water goes onto, by its return or its land return (one a user), or None."""
        for route in (u.returns, u.land_return):
            if route is not None and kind(route)[0] == "land":
                return kind(route)[1]
        return None

    def _start_hec(self, cfg, L, saved):
        """HEC-RAS's slot, then HEC-HMS's (whose outlets may go into RAS), each checking the routes that name it
        (docs/design/hec-slots.md)."""
        rt = self.router
        if cfg.hecras is not None:
            from .coupling.hecras import RasSlot
            self.ras = rt.ras = RasSlot(cfg.hecras, self.start, self.days, self.folder, self._hourly)
            self.ras.withdrawals = set(rt.ras_out)   # before its routes are checked
            self.ras.cell_names = {lk.gain for lk in (self.hec_links or {}).values() if lk.stage == "mesh"}
            self._link_cells = {}
            if self.ras.cell_names:   # each 2D link's cells for its gain, from its mesh map (the stages wait for MODFLOW 6)
                ids, taken = self.ras.mesh()[0], {}
                for lk in self.hec_links.values():
                    if lk.stage != "mesh":
                        continue
                    cells, shared = HX.mesh_cells(lk.mesh, cfg.folder, lk, ids)
                    both = sorted({taken[c] for c in cells.tolist() if c in taken})
                    if both:
                        raise ValueError(f"[exchange] link {lk.name!r} shares 2D cells with links {both}; each 2D cell "
                                         "is one link's (what it was given would be the links' together)")
                    taken.update({c: lk.name for c in cells.tolist()})
                    self._link_cells[lk.name] = cells
                    self.ras.add_cells(lk.gain, cells, shared)
        if cfg.hechms is not None:
            from .coupling.hechms import HmsSlot
            self.hms = rt.hms = HmsSlot(cfg.hechms, self.start, self.days, self.folder, self._hourly, L)
        for r in sorted(rt.used):  # routes checked before the slots existed (the users')
            k = kind(r)[0]
            if k == "hms":
                self.hms.check_route(r)
            elif k == "ras":
                self.ras.check_route(r)
        if self.hms is not None:
            rch = cfg.hechms["recharge"]
            for r in self.hms.out_routes() + ([rch] if rch and rch != "modflow6" else []):
                rt.check(r)
            if rch == "modflow6":   # onto MODFLOW 6's cells (docs/design/mf6-beside-hec.md)
                from .coupling import hechms as HMS
                self._hms_recharge(cfg, saved, L, HMS)
        if self.hec_links is not None:
            self._check_hec_links()
        if self.ras is not None:
            for _, r in self.ras.outlets.values():
                rt.check(r)
            if self.hms is not None:   # HEC-HMS's outlets whose points over the day go to RAS (decision 1.1)
                self.ras.take_subdaily(self.hms)
            self.ras.declare(L)
        if self.hms is not None:
            self.hms.declare(L)
        if saved:   # each slot's saved run, its values and (RAS) its output files so far
            had = saved.get("hec", {"hecras": False, "hechms": False})
            has = {"hecras": self.ras is not None, "hechms": self.hms is not None}
            if had != has:
                raise ValueError(f"the saved state in {saved['_folder']} was run with "
                                 f"{[k for k, v in had.items() if v] or 'no HEC slot'} and this run has "
                                 f"{[k for k, v in has.items() if v] or 'none'}: a restart carries the same slots")
            if self.ras is not None:
                self.ras.restore(saved["_folder"])
            if self.hms is not None:
                self.hms.restore(saved["_folder"], self.restart_parameters)

    def _check_hec_links(self):
        """The exchange's links against the HEC models (coupling/hec_exchange.py): an HEC-HMS link a source and a
        diversion, the source not upstream of it; a HEC-RAS link's laterals in one reach, and HEC-RAS's own
        groundwater interflow off (it would count the reach's exchange twice)."""
        links = self.hec_links
        if self.mf6 is None:
            raise ValueError("[exchange] links: the run has no [modflow6]")
        if self.hms is not None:
            bad = HX.hms_problems(links, self.hms.elements)
            if bad:
                raise ValueError("; ".join(bad))
        self._ras_gain_above = {}
        ras = [lk for lk in links.values() if lk.model == "ras" and lk.stage != "mesh"]
        if ras and self.ras.has_interflow:
            raise ValueError(f"[exchange] links {[lk.name for lk in ras]} exchange HEC-RAS's reach with MODFLOW 6, and "
                             "the plan has groundwater interflows of its own, which would count that exchange twice; "
                             "turn them off in the plan (docs/design/mf6-beside-hec.md, decision 8)")
        for lk in links.values():   # a 2D link's loss: an internal line on the link's own cells
            if lk.model != "ras" or lk.stage != "mesh" or lk.loss is None:
                continue
            if lk.loss not in self.ras.lines:
                raise ValueError(f"[exchange] link {lk.name!r}: its loss {lk.loss!r} is "
                                 f"{self.ras.flow_names[self.ras.boundary[lk.loss]]!r}, not an internal line of a 2D "
                                 "area; a 2D link loses through an internal line (docs/design/ras2d-exchange.md, "
                                 "decision 5)")
            line = self.ras.bmi.internal_line(self.ras.lines[lk.loss])
            off = sorted(set(line.cells.tolist()) - set(self._link_cells[lk.name].tolist()))
            if off:
                raise ValueError(f"[exchange] link {lk.name!r}: its loss line lies on 2D cells {off} that aren't the "
                                 "link's (its mesh map's); the line takes the stretch's water, so it lies on the "
                                 "stretch's cells")
        for lk in ras:
            names = self.ras.flow_names
            g, w = names[self.ras.boundary[lk.gain]], names[self.ras.boundary[lk.loss]]
            if HX.lateral_place(g)[0] != HX.lateral_place(w)[0]:
                raise ValueError(f"[exchange] link {lk.name!r}: its gain {g!r} and loss {w!r} are in different reaches; "
                                 "a link is one stretch of one reach")
            self._ras_gain_above[lk.name] = HX.ras_gain_above(g, self.ras.sections[self.ras.above[lk.loss]])

    def _hec_available(self, side: dict, L) -> dict[str, float]:
        """Each link's water for today's limit, m3 (coupling/hec_exchange.py): an HEC-HMS link's diversion's inflow
        today, a HEC-RAS link's loss lateral's cap for tomorrow less today's gain where it enters above the cap's
        section, an HSPF link's reach's inflow today less its own gain; less what the link owes."""
        out = {}
        for name, lk in self.hec_links.items():
            applied, owed = side[name]
            if lk.model == "hms":
                have = self.hms.inflow(lk.loss[4:])
            elif lk.model == "hspf":   # its reach's inflow today, less the link's own gain into it [A]
                have = self.hspf.inflow(int(lk.gain[5:])) - L.today(f"route:{lk.gain}:delivered")
            elif lk.loss is None:   # a 2D link with no loss route: no water for a loss, so it is held to gaining
                have = 0.0
            elif lk.stage == "mesh":   # its line's cap for tomorrow, less today's gain onto its cells [A]
                have = self.ras.allowed(lk.loss) - max(applied, 0.0)
            else:
                have = self.ras.allowed(lk.loss)
                if self._ras_gain_above.get(name):
                    have -= max(applied, 0.0)
            out[name] = max(have - max(owed, 0.0), 0.0)
        return out

    def _hec_stages(self):
        """The RAS links' river entries at HEC-RAS's water surface today, before MODFLOW 6's day: at their sections
        on a 1D reach, over their 2D cells in a 2D flow area (coupling/hec_exchange.py's ``mesh_stages``). An HSPF
        link's entries (stage = "hspf") at their bottom, the bed's thickness and the reach's depth at the day's end
        [A] (docs/design/hspf-slot.md, link 2)."""
        mesh = getattr(self, "_mesh_links", None)
        hspf = getattr(self, "_hspf_stage", None)
        if not getattr(self, "_ras_sections", None) and not mesh and not hspf:
            return
        pkg = self.exchange.package
        st = self.mf6.get("STAGE", self.mf6.model, pkg.upper()).astype(float)
        for idx, reach, bed in (hspf or {}).values():   # HSPF has run the day already (HSPF, then MODFLOW 6)
            st[idx] = self.exchange._rbot[idx] + bed + self.hspf.depth(reach)
        if getattr(self, "_ras_sections", None):
            st = HX.ras_stages(st, self.exchange._rbot, self._ras_sections, self.ras.stage)
        if mesh:   # HEC-RAS has run the day already (HEC-HMS, HEC-RAS, then MODFLOW 6)
            _, _, ws, depth = self.ras.mesh()
            st = HX.mesh_stages(st, self.exchange._rbot, list(mesh.values()), ws, depth)
        self.mf6.set_stage(pkg, st)

    def _hms_recharge(self, cfg, saved, L, HMS):
        """HEC-HMS's aquifer recharge onto MODFLOW 6's cells (coupling/recharge.py's ``HmsRecharge``): the map checked
        against the subbasins' areas, then scaled to them so it places and never adds; the delay's store if set."""
        if self.mf6 is None:
            raise ValueError("[hechms] recharge = \"modflow6\" needs a [modflow6] model")
        if getattr(self, "mf6_steps", None):
            raise ValueError("HEC-HMS's recharge with [modflow6] steps = \"own\" isn't built")
        hms = self.hms
        self.map = self._area_map(cfg.recharge_map, list(hms.subbasins))
        self.map.check(self.mf6.cell_area, hms.area, cfg.area_rtol)
        self.map = self.map.conserving(hms.area)
        delay = self._recharge_delay(cfg, saved) if cfg.recharge_delay is not None else None
        if delay is None and saved and saved.get("recharge_delay"):
            raise ValueError("the saved state holds recharge in [recharge.delay]'s store, and this run has no delay: "
                             "a restart carries on the warm-up's settings")
        self.recharge = RC.HmsRecharge(hms, self.mf6, self.map, cfg.recharge_package, delay=delay)
        self._recharge_senders = ["recharge:sent"]
        if delay is not None:  # through the store first: what left HEC-HMS = what the store let go + its change
            L.pair("recharge:sent", ["recharge:delay:released", "recharge:delay:store_change"])
            self._recharge_senders = ["recharge:delay:released"]
        L.pair("recharge:sent", ["recharge:made", "recharge:by_the_map"])
        L.pair("hms:recharge", "recharge:made", rtol=1e-12)   # what left HEC-HMS is what was sent
        if not hms.layer2_checked:
            warnings.warn("[hechms] recharge = \"modflow6\": the installed hechms-bmi doesn't report groundwater layer "
                          "2's outflow (OUTFLOW-GW-2), so its pass-through isn't checked: hms:gw2:outflow is booked NaN "
                          "(docs/design/mf6-beside-hec.md, decision 2)", HMS.HmsLayer2Unchecked, stacklevel=3)

    def _hec_day(self, L, rt, d: int):
        """HEC-HMS's day, then HEC-RAS's, which takes HMS's outlets the same day (docs/design/hec-slots.md)."""
        if self.hms is not None:
            self.hms.day(L, rt, d)
            if self._held:  # users drawing from a diversion: their day at the share it gave
                self._held_returns(L, rt, ("hms",))
            for e in self.hms.outlets:
                self.series[f"flow:hms:{e}"].append(self.hms.flow(e))
            for s in self.hms.thermo:   # its mean air temperature, from the run's forcing
                self.series[f"air:hms:{s}"].append(self.hms.air(s))
            for s in self.hms.snowy:    # its snowpack's water, frozen and liquid, m
                self.series[f"snow:hms:{s}"].append(self.hms.snow(s))
        if self.ras is not None:
            self.ras.day(L, rt, d, self.hms.today if self.hms is not None else None)
            if self._held:  # users drawing from a lateral: their day at the share it gave
                self._held_returns(L, rt, ("ras",))
            for r in sorted(self.ras.withdrawals):
                self.series[f"withdrawal:{r}"].append(L.today(f"route:{r}:delivered") / DAY)
                if self.ras.temperature:
                    self.series[f"temperature:{r}"].append(self.ras.day_w[r])
            for x in self.ras.outlets:
                self.series[f"flow:ras:{x}"].append(self.ras.flow(x))
                self.series[f"stage:ras:{x}"].append(self.ras.stage(x))
                if self.ras.temperature:
                    self.series[f"temperature:ras:{x}"].append(self.ras.outlet_temperature(x))

    def _plan_systems(self, d: int):
        """The systems' day planned: a component's demand (B3), each system's requests of its sources (chain.py),
        buyers first, and what restrictions held back."""
        L, rt, controls = self.ledger, self.router, self._controls
        today = self.start + dt.timedelta(days=d)
        if self.system_components:  # a system's own demand from its component (B3)
            self._system_components_day(L, d, controls)
        for chain in plan_order(self.utilities):  # what each system asks of its sources (chain.py), buyers first
            for route, vol in chain.plan(L, today, self.utilities).items():
                rt.request(route, vol)
        for name, classes in self.restricted.items():  # what the restrictions held back of the demand planned
            from .operations import book_restricted
            book_restricted(L, name, classes)

    def _start_grid(self, cfg, users: bool, saved, restart, L):
        """The grid slot: every demand user at a bus, every plant user at a generator, every generator at a basin bus
        mapped or said to use no water (grid.GridSlot). Its links are all through users, so a run without them
        leaves the grid out."""
        if not users:
            warnings.warn("[grid] is left out of a run without its water users: its links are all through them",
                          EX.TakeoverNote, stacklevel=2)
            return
        from .grid import GridSlot
        pumps = {w.name: w.pump["user"] for w in cfg.wells if w.pump is not None}
        self.grid = GridSlot(cfg.grid, self.start, self.days, self.day, self.users, L, self._problem,
                             saved=(saved or {}).get("grid"), restart=restart,
                             awaiting={u.name for u, _ in self.users if self._scaled_by_delivery(u)}, pumps=pumps)
        if pumps:
            self._pump_setup(cfg)

    def _pump_setup(self, cfg):
        """The pumped wells (``[[wells]] pump``; grid.py, Pumping): each one's cells, their weights and the land surface
        over each (the top of the uppermost active cell in its column, or the well's ``surface_m``), in metres as
        MODFLOW 6's heads are read. Its water is asked of it before the grid's window: by users that step before it
        (demand users, scheduled plants) or by the water systems, which then plan their day before the window; a plant
        user (stepping after the window), a transfer or SWAT+'s irrigation on a pumped well, and a plant user on a
        water system that then plans early, are refused (the day's ``grid:pumping:well:<w>:water`` =
        ``route:well:<w>:requested`` pair would catch any other)."""
        if self.mf6 is None:
            return  # refused by pump_problems
        self._pumps = {}
        for w in cfg.wells:
            if w.pump is None or w.name in self._wells_left_out:
                continue
            cells = w.cells or ((w.cell, 1.0),)
            nodes, weights, surface = [], [], []
            for cell, weight in cells:
                nodes.append(self.mf6.node(*cell, model=w.model))
                weights.append(weight)
                surface.append(w.pump["surface_m"] if w.pump["surface_m"] is not None
                               else self._land_surface(w, cell))
            self._pumps[w.name] = {"user": w.pump["user"], "efficiency": w.pump["efficiency"],
                                   "discharge": w.pump["discharge_head_m"], "nodes": np.array(nodes, int),
                                   "weights": np.array(weights, float), "surface": np.array(surface, float)}
        routes = {f"well:{w}" for w in self._pumps}
        routes |= {f"wellfield:{f}" for f, shares in cfg.wellfields.items() if set(shares) & routes}  # and theirs
        plants = {m.name for m in self.grid.plants}
        for u in cfg.users:
            if u.name in plants and u.withdrawal in routes:
                self._problem(ValueError(f"user {u.name}: a plant user steps after the grid's window, so the water it "
                                         f"asks of pumped well {u.withdrawal} can't be in the day's pumping load"))
        for x in cfg.transfers:
            if x["from"] in routes:
                self._problem(ValueError(f"transfer {x['name']}: from pumped well {x['from']}, asked after the grid's "
                                         "window; its pumping isn't built"))
        for hru, ws in (cfg.irrigation or {}).items():
            for w, _ in ws:
                if f"well:{w}" in routes:
                    self._problem(ValueError(f"[irrigation] {hru}: from pumped well {w}, asked after the grid's window; "
                                             "its pumping isn't built"))
        self._plan_early = any(r in routes for c in self.utilities.values() for r in c.routes())
        if self._plan_early:
            for u in cfg.users:
                if u.name in plants and kind(u.withdrawal)[0] == "utility":
                    self._problem(ValueError(
                        f"user {u.name}: a plant user on a water system; with a pumped well among the systems' "
                        "sources they plan their day before the grid's window, and a plant steps after it"))

    def _land_surface(self, w, cell) -> float:
        """The land surface over a well's cell, m: the top of the uppermost active cell in its column (layer 1's top
        where layer 1 is active there), in metres as MODFLOW 6's heads."""
        v = self._view(w.model)
        if v.grid == "disu":
            raise ValueError(f"well {w.name}: pump on an unstructured grid (DISU) needs surface_m (it has no columns)")
        top = np.asarray(v.get("TOP", v.model, v.grid.upper()), float)[: v.nodes]
        for k in range(cell[0] + 1):
            try:
                n = v.node(k, *cell[1:])
            except ValueError:  # inactive in this layer
                continue
            return float(top[n])
        raise ValueError(f"well {w.name}: no active cell over {list(cell)}")

    def _pumping_day(self, d: int) -> dict:
        """Each pumped well's day before the grid's window: (MWh, m3 asked of it today, its Q-weighted lift, m). The
        lift is from the head at the day's start (MODFLOW 6 solves the day after the grid dispatches it)."""
        from .grid import lift_energy
        h = self.mf6.head()
        out = {}
        for w, p in self._pumps.items():
            q = float(self.router.req.get(f"well:{w}", 0.0))
            head = np.asarray(h[p["nodes"]], float)
            dry = ~np.isfinite(head) | (head <= -1e29)   # MODFLOW 6's HDRY
            lifts = p["surface"] - head + p["discharge"]
            if q > 0 and dry.any():
                raise ValueError(f"well {w}: day {d}: asked {q:.6g} m3 from a dry cell; its lift has no head")
            if q > 0 and (lifts < 0).any():
                i = int(np.argmin(lifts))
                raise ValueError(f"well {w}: day {d}: a lift of {lifts[i]:.4g} m (the surface {p['surface'][i]:.6g} m, "
                                 f"the head {head[i]:.6g} m, discharge head {p['discharge']:g} m): a flowing well "
                                 "is refused, not clamped (give surface_m or discharge_head_m, or leave its pump off)")
            lift = 0.0 if dry.any() else float(p["weights"] @ lifts)
            out[w] = (lift_energy(q, lift, p["efficiency"]) if q > 0 else 0.0, q, lift)
        return out

    def _start_hspf(self, cfg, saved, L):
        """HSPF's slot: its UCI read and checked, hspf-bmi started on a copy of its folder, its outlets onto their
        routes (docs/design/hspf-slot.md). A restart loads hspf-bmi's saved run (choice 9)."""
        if saved and not saved.get("hspf"):
            raise ValueError(f"the saved state in {saved['_folder']} was run without [hspf] and this run has it: a "
                             "restart carries the same slots")
        from .coupling.hspf import HspfSlot
        rt = self.router
        routes = sorted(r for r in rt.used if kind(r)[0] == "hspf")   # users', the exchange's links' (checked first)
        self.hspf = rt.hspf = HspfSlot(cfg.hspf, self.start, self.days, self.folder, L, routes=routes,
                                       hourly=self._hourly, saved=Path(saved["_folder"]) if saved else None)
        if self.hec_links is not None:
            self._check_hspf_links()
        if cfg.hspf.get("recharge") == "modflow6":
            self._hspf_recharge(cfg, saved, L)
        for r in self.hspf.out_routes():
            self.router.check(r)
        self.hspf.declare(L)
        if saved:   # hspf-bmi's saved run, and the slot's values at the saved midnight
            self.hspf.restore(saved["_folder"])

    def _check_hspf_links(self):
        """The exchange's links on HSPF's reaches (docs/design/hspf-slot.md, link 2): a link's gain a reach inflow and
        its loss a demand exit of the same reach, so the reach's inflow less the link's own gain is its water for the
        limit."""
        from .coupling.hspf import parse_route
        if self.mf6 is None:
            raise ValueError("[exchange] links: the run has no [modflow6]")
        for lk in self.hec_links.values():
            if lk.model != "hspf":
                continue
            g, w = parse_route(lk.gain), parse_route(lk.loss)
            if len(g) != 1 or len(w) != 2 or g[0] != w[0]:
                raise ValueError(f"[exchange] link {lk.name!r}: its gain is a reach's inflow (hspf:<reach>) and its "
                                 f"loss a demand exit of the same reach (hspf:<reach>:<exit>); got {lk.gain!r} and "
                                 f"{lk.loss!r}")

    def _hspf_recharge(self, cfg, saved, L):
        """HSPF's IGWI onto MODFLOW 6's cells (coupling/recharge.py's ``HspfRecharge``; docs/design/hspf-slot.md,
        link 1): the map checked against the pervious segments' areas, then scaled to them so it places and never
        adds; the delay's store if set."""
        if self.mf6 is None:
            raise ValueError("[hspf] recharge = \"modflow6\" needs a [modflow6] model")
        h = self.hspf
        names = [str(n) for n in h.perlnd]
        self.map = self._area_map(cfg.recharge_map, names)
        self.map.check(self.mf6.cell_area, h.p_area, cfg.area_rtol)
        self.map = self.map.conserving(h.p_area)
        delay = self._recharge_delay(cfg, saved) if cfg.recharge_delay is not None else None
        self.recharge = RC.HspfRecharge(h, self.mf6, self.map, cfg.recharge_package, delay=delay)
        self._recharge_senders = ["recharge:sent"]
        if delay is not None:  # through the store first: what left HSPF = what the store let go + its change
            L.pair("recharge:sent", ["recharge:delay:released", "recharge:delay:store_change"])
            self._recharge_senders = ["recharge:delay:released"]
        L.pair("recharge:sent", ["recharge:made", "recharge:by_the_map"])
        L.pair("hspf:land:deep", "recharge:made", rtol=1e-12)   # HSPF's IGWI is what was sent

    def _hspf_day(self, L, rt, d: int):
        """HSPF's day, booked; its outlets' water onto their routes."""
        self.hspf.day(L, rt, d)
        if self._held:  # users drawing from a demand exit: their day at the share it gave
            self._held_returns(L, rt, ("hspf",))
        for r in self.hspf.series_reaches:
            self.series[f"flow:hspf:{r}"].append(self.hspf.day_flow[r])

    def _start_aermod(self, cfg, saved, L):
        """AERMOD's slot: its sources mapped to the grid's plant users, its weather checked against the run's forcing
        (docs/design/aermod-slot.md)."""
        if saved:
            raise ValueError("a restart of a run with [aermod] isn't built (docs/design/aermod-slot.md)")
        if self.grid is None:
            raise ValueError("[aermod] takes the plants' emissions from [grid], which the run leaves out")
        from .coupling.aermod import AermodSlot
        self.aermod = AermodSlot(cfg.aermod, self.start, self.days, self.folder, self.grid, self._hourly, L)
        self.aermod.declare(L)

    def _day_users(self, d: int):
        """The users in the day's order. Without a grid, as configured. With one: the demand users (any user not
        mapped to a generator), then the grid's window on their hourly electricity, then the plants with their
        generation set from its dispatch (docs/power-and-grid.md, Day order with a grid); their electricity, fuel
        and heat are booked at the day's end (``GridSlot.close_day``). Each user's day is booked by the caller's loop as it is yielded."""
        if self.grid is None:
            yield from self.users
            return
        plants = {m.name for m in self.grid.plants}
        for uw in self.users:
            if uw[0].name not in plants:
                yield uw
        if self._plan_early:  # a pumped well among the systems' sources: what they ask of it, before the window
            self._plan_systems(d)
        if self._pumps:
            self.grid.window(d, self._uses, self.ledger, self._pumping_day(d))
        else:
            self.grid.window(d, self._uses, self.ledger)
        for uw in self.users:
            if uw[0].name in plants:
                yield uw
        self.grid.after_plants(d, self._uses, self.ledger)

    def _footprints(self, cfg, swat_dir):
        """Each nested site's land, taken from SWAT+'s routing in the run's copy (swatplus.replace_land): its HRUs'
        shares and its aquifers' areas. ``self.site_land``: site -> {HRU: m2}; ``self.hru_kept``: HRU -> the share
        of it SWAT+ still routes."""
        from .coupling.swmm import read_footprint
        self.site_land, self.hru_kept = {}, {}
        self._dated_land = {}   # site -> {HRU: m2} its land, handed over on its from day (A dated handover)
        land: dict[str, float] = {}
        dated: dict[str, float] = {}
        for s in cfg.sites:
            if s.footprint is None:
                self._problem(ValueError(f"site {s.name}: SWAT+ is the surface model, so say where the site's land is: "
                                         "footprint = a CSV of the SWAT+ HRUs under it (hru, area_m2), or \"outside\" "
                                         "where SWAT+'s project doesn't cover it"))
            elif s.footprint != "outside":
                own = read_footprint(s.footprint)
                self.site_land[s.name] = own
                if s.start is not None:   # SWAT+'s until its from day: its own scenario table takes it out then
                    self._dated_land[s.name] = own
                for h, a in own.items():
                    (land if s.start is None else dated)[h] = (land if s.start is None else dated).get(h, 0.0) + a
        if not land and not dated:
            return
        every = {h: land.get(h, 0.0) + dated.get(h, 0.0) for h in set(land) | set(dated)}
        shared = {h for h in every if sum(h in own for own in self.site_land.values()) > 1}
        if shared:   # several sites on one HRU: their land together within its area
            area = S.hru_areas(swat_dir)
            for h in sorted(shared & set(area)):
                if every[h] > area[h] * (1 + 1e-9):
                    on = {n: own[h] for n, own in self.site_land.items() if h in own}
                    self._problem(ValueError(
                        f"sites {', '.join(on)}: their footprints on SWAT+'s {h} add up to {every[h]:,.1f} m2 "
                        f"({', '.join(f'{n} {a:,.1f}' for n, a in on.items())}), and {h} is {area[h]:,.1f} m2: two "
                        "sites can't both have the same land"))
                    if h in land:
                        land[h] = min(land[h], area[h])   # so the hand-over below doesn't refuse it again
        busy = [what for what, on in (("[groundwater_to_soil]", cfg.groundwater_to_soil), ("[irrigation]", cfg.irrigation),
                                      ("[riparian_et]", cfg.riparian_et),
                                      ("[outputs] balance", cfg.outputs.get("balance")),
                                      ("[outputs] recirculation", cfg.outputs.get("recirculation"))) if on]
        if busy:
            self._problem(ValueError(f"a site's footprint with {', '.join(busy)}: each reads whole HRUs; not built"))
        for problem in self.land_under_footprints(cfg.land or [], self.site_land):
            self._problem(ValueError(problem))
        from . import weather as W
        self._land_gage = W.hru_gages(swat_dir)
        if dated:   # handed over on a date by the study's own scenario table: checked here and on the day
            if cfg.recharge_source == "hru" and (cfg.mf6_builder or cfg.mf6_workspace):
                self._problem(ValueError(f"sites {', '.join(self._dated_land)} hand their land over on a date, and "
                                         "[recharge] source = \"hru\" maps each HRU's percolation onto its cells: the "
                                         "map would need its rows before and after; not built"))
            for problem in S.handover_problems(swat_dir, dated):
                self._problem(ValueError(problem))
            S.records_every_year(swat_dir)  # the land's lag stores, read from SWAT+'s daily records at the handover
        if not land:
            return
        self.hru_kept, taken, notes = S.replace_land(swat_dir, land)
        for n in notes:
            warnings.warn(n, S.StartWarning, stacklevel=3)

    @staticmethod
    def land_under_footprints(lands, site_land: dict[str, dict[str, float]]) -> list[str]:
        """[[land]] puts water on whole HRUs, and a footprint takes part of an HRU from SWAT+'s routing, so a [[land]]
        entry sits beside the sites only on HRUs no footprint touches (a site's own lawns are its
        [[sites.watering]]). The problems, one an entry naming its HRUs under a footprint and whose."""
        out = []
        for g in lands:
            under = sorted({h for h, _ in g.hrus} & {h for own in site_land.values() for h in own})
            if under:
                on = sorted(n for n, own in site_land.items() if set(own) & set(under))
                out.append(f"[[land]] {g.name}: HRUs {under} are under the footprint of site"
                           f"{'s' if len(on) > 1 else ''} {', '.join(on)}; [[land]] puts water on whole HRUs, and "
                           "part of each is the site's land. Take them out of the [[land]] entry, or put the water "
                           "on the site's subcatchments ([[sites.watering]], land:<site>:<group>)")
        return out

    def _footprint_day(self, L):
        """What the sites' land did in SWAT+'s terms today, booked beside what SWMM did with it: the percolation and
        the ET SWAT+ computed on it (per area, as on the rest of its HRUs), no longer routed. For comparison only."""
        for name, land in self.site_land.items():
            if self.day < self._site_offset.get(name, 0):   # still SWAT+'s land (A dated handover)
                continue
            k = f"site:{name}:swat_land:"
            for var, acct in ((RC.PERCOLATION, "percolation"), (RP.ET, "et")):
                if self.sw.has(var):
                    rate = dict(zip(self.sw.names(var), self.sw.get(var)))
                    L.enter(k + acct, float(sum(rate[h] * DAY * a for h, a in land.items())))
            from .weather import PCP
            if self.sw.has(PCP):  # on the gages: each HRU's, as SWAT+ read it today
                rate = dict(zip(self.sw.names(PCP), self.sw.get(PCP)))
                L.enter(k + "precipitation", float(sum(rate.get(self._land_gage[h], 0.0) * DAY * a
                                                       for h, a in land.items())))

    def _add_site(self, s, L):
        from .coupling.site_worker import SiteWorker
        from .coupling.swmm import AQUIFER_INFLOWS, AQUIFER_OUTFLOWS, INFLOWS, OUTFLOWS
        rain, rain_bound = self._site_rain(s)
        offset = 0   # the run's day the site starts on: its from day (A dated handover of a site's land), else 0
        if s.start is not None:
            offset = (s.start - self.start).days
            if offset <= 0:
                raise ValueError(f"site {s.name}: from {s.start} is on or before the run's first day {self.start}: "
                                 "a site whose land is SWMM's from the start leaves from out")
            rain = {g: r[offset:] for g, r in rain.items()}   # the run's rain from the site's first day
        # water put on its subcatchments, m3 in each hour of its days (Water put on a site's subcatchments)
        watering = {w.name: watering_volumes(w, self.start + dt.timedelta(days=offset), max(0, self.days - offset))
                    for w in s.watering}
        saved = self._sites_saved.get(s.name)
        if saved is not None:  # the warm-up's rain as it was set (a scenario's change starts at the restart)
            with np.load(self._restart_dir / f"site_{s.name}.npz") as z:
                for g in rain:
                    if f"rain:{g}" not in z.files:
                        raise ValueError(f"site {s.name}: gage {g} has no rain in the saved state")
                    rain[g] = rain[g].copy()
                    rain[g][: saved["days"]] = z[f"rain:{g}"]
                # the warm-up's watering as it was set, so the site replays what it was given
                kept = {f[len(WATERING_SAVED):] for f in z.files if f.startswith(WATERING_SAVED)}
                if kept != set(watering):
                    raise ValueError(f"site {s.name}: the saved state's watering groups are {sorted(kept)}, and this "
                                     f"run's {sorted(watering)}: a restart replays the warm-up's site, so the same "
                                     "groups")
                for g in watering:
                    watering[g][: saved["days"]] = z[WATERING_SAVED + g]
                if "aquifer_head" in z.files:   # the heads set under its aquifers, replayed with the rest
                    saved = dict(saved, aquifer_head=z["aquifer_head"])
        site = SiteWorker(s, s.start or self.start, max(0, self.days - offset), self.folder,
                          modflow=self.mf6 is not None, rain=rain, watering=watering)
        site.offset = offset
        site.watering_m3 = watering
        self.sites.append(site)
        if saved is not None:
            if saved["days"] != max(0, self.day - offset):
                raise ValueError(f"site {s.name}: the saved state has {saved['days']} of its days; the restart is "
                                 f"at day {self.day}" + (f", {self.day - offset} days after its from {s.start}"
                                                         if offset else ""))
            site.replay(saved)
            for r, q in saved["swmm_rate"].items():
                self.router.swmm_rate[r] = q
            if (saved.get("springs") is None) != (s.springs is None):
                raise ValueError(f"site {s.name}: the saved state was run "
                                 f"{'without' if s.springs is not None else 'with'} its springs and this run is "
                                 f"{'with' if s.springs is not None else 'without'} them: a restart carries on the "
                                 "warm-up's sites, with the springs' water on its way")
        for route in (set(s.outfalls.values()) - {RECHARGE_ROUTE}) | ({s.flooding} if s.flooding else set()):
            self.router.check(route)
        k = f"site:{s.name}:"
        land = getattr(self, "site_land", {}).get(s.name)
        if land is not None and s.area_rtol is not None:
            swmm, mine = float(np.sum(site._area())), sum(land.values())
            if abs(mine - swmm) > s.area_rtol * swmm:
                raise ValueError(f"site {s.name}: its footprint in SWAT+ is {mine:,.1f} m2 and its SWMM subcatchments "
                                 f"{swmm:,.1f} m2 (area_rtol {s.area_rtol:g}): the same land, so the same area")
        if self.swat is None and s.footprint not in (None, "outside"):
            raise ValueError(f"site {s.name}: a footprint names SWAT+ HRUs, and the run has no surface model")
        # the site's own balance, every day: in = where it went (SWMM's own error included, as its own account)
        L.pair(k + "in", [k + t for t in (AQUIFER_OUTFLOWS if site.aquifers else OUTFLOWS)])
        # all of SWMM's outflow leaves through the outfalls the config routes; none at a junction with no outlet
        L.pair(k + "outflow", [k + f"outfall:{o}" for o in site.outfalls] + [k + "outflow_elsewhere"])
        L.zero(k + "outflow_elsewhere", atol=1e-6)
        if s.recharge_map is not None:
            if self.mf6 is not None and self.swat is None and self.recharge is None:
                self.recharge = RC.SitesRecharge(self.mf6, self.cfg.recharge_package)  # the sites' recharge alone
            if self.mf6 is None or self.recharge is None:
                raise ValueError(f"site {s.name}: a recharge_map needs MODFLOW 6 and its [recharge] package")
            site.map_cells(self.mf6.node, self.mf6.cell_area)
            if s.aquifer_beds is not None:   # the beds' columns, where MODFLOW 6's water can come up into SWMM's
                site.bed, site.bed_elevation = self._columns_in(s, s.aquifer_beds)
            if s.aquifer_ground is not None:   # each column's ground, where the zone hangs
                site.ground = self._columns_in(s, s.aquifer_ground)[1]
                if site.ground is None or np.isnan(site.ground[np.unique(site.map.node)]).any():
                    raise ValueError(f"site {s.name}: aquifer_ground {s.aquifer_ground} gives no elevation for some "
                                     "of its recharge map's columns")
            if isinstance(self.recharge, RC.SitesRecharge):
                self.recharge.add_site(site.map)
            # here by column: a list package (RCH, not RCHA) has its entries only once its period is read, and an
            # array package then moves a column's recharge to its highest active cell; the cells themselves are
            # checked once the period is read (_check_site_recharge)
            pk = self.mf6.package_nodes(self.cfg.recharge_package)
            _, col = self.mf6.columns()
            cols = set(col[pk[pk >= 0]].tolist())
            off = sorted({int(col[i]) for i in site.map.node} - cols)
            if off and cols and not (pk < 0).any():   # an entry not yet on a cell (-1) may be any column's
                raise ValueError(f"site {s.name}: {len(off)} mapped columns have no entry in MODFLOW 6's "
                                 f"{self.cfg.recharge_package} package")
            self._site_recharge_due = (getattr(self, "_site_recharge_due", None) or []) + [
                (s.name, set(site.map.node.tolist()))]
            L.pair(k + "recharge:made", k + "recharge:sent")
            self._recharge_senders.append(k + "recharge:sent")
        elif self.mf6 is not None:
            raise ValueError(f"site {s.name}: MODFLOW 6 is coupled, so the site's infiltration goes to it: give the "
                             "site a recharge_map")
        site.declared = (AQUIFER_INFLOWS, AQUIFER_OUTFLOWS) if site.aquifers else (INFLOWS, OUTFLOWS)
        site.springs = None
        if s.springs is not None:   # a drain package's cells into its nodes (docs/design.md, A site's springs)
            self._springs_setup(site, L, saved)
        if s.watering:
            # water put on its subcatchments: each group's from its file (water from outside the basin) as set on
            # SWMM's areas, and all of it what SWMM put on the watered subcatchments beyond their rain; an inflow of
            # its own in the site's balance, apart from the forcing's rain
            site.declared = (site.declared[0] + ("watering",), site.declared[1])
            for w in s.watering:   # a file's water from outside the basin; a route's from what the route brought
                L.pair(k + f"watering:{w.name}:{'from_outside' if w.file is not None else 'from_route'}",
                       k + f"watering:{w.name}:set")
            L.pair(k + "watering", [k + f"watering:{w.name}:set" for w in s.watering])
            # SWMM's side is its precipitation on the watered subcatchments less their rain: a day's change in running
            # totals since the run's start, so it rounds as the rain check's does (0 where the site sets no rain)
            L.pair(k + "watering", k + "watering:swmm", bound=k + "precipitation:rounding")
        if site.aquifers or site.springs is not None:
            self._site_rivers_checked = False
        site.rain_bound = None
        if rain:
            # SWMM's precipitation is the day's change in running totals since the run's start, which round
            L.pair(k + "rain:set", k + "precipitation", bound=k + "precipitation:rounding")
            if rain_bound is not None:
                # the same rain on the same land: a place's rain may differ from SWAT+'s by rain_atol a day, and
                # SWMM's area from the footprint's by what the area check allowed
                swmm, mine = float(np.sum(site._area())), sum(land.values())
                site.rain_bound = (rain_bound / 1000.0 * mine, abs(swmm - mine) / mine)
                L.pair(k + "rain:set", k + "swat_land:precipitation", rtol=FLOAT32, bound=k + "rain:bound")
        elif self.cfg.surface is not None and site.gages:
            raise ValueError(f"site {s.name}: gages {site.gages} would keep the .inp's own rain, and the run has a "
                             "surface model with its own: every model runs on the run's one forcing, so give "
                             "rain = {<gage> = \"swatplus\"} or \"forcing:<place>\" ([forcing])")

    # ---------- dated land change (docs/design/dated-land-change.md, coupling/landchange.py) ----------
    def _land_change_plan(self, cfg, swat_dir):
        """The schedule checked against the run's copy of SWAT+, with the HRUs other parts of the config read the land
        use of at start-up refused, and the curve number clones written into the copy."""
        from .coupling import landchange as LC
        project = LC.read_project(swat_dir)
        other = {}
        sc = cfg.soil_cover
        if sc is not None:
            other["[soil_cover]"] = set(sc.hrus) | {h for h, lu in project.hru_lu.items() if lu in sc.land_uses}
        if cfg.irrigation:
            other["[irrigation]"] = set(cfg.irrigation)
        sites = {}
        for s in cfg.sites:
            if s.footprint is not None and s.footprint != "outside":
                from .coupling.swmm import read_footprint
                land = read_footprint(s.footprint)
                sites[s.name] = (s.start, land)
                if s.start is None:      # the land is SWMM's from the first day, its HRUs' share set at start-up
                    other[f"site {s.name}'s footprint"] = set(land)
        for sp, st in (cfg.salt or {}).items():
            if any(getattr(src, "by", "hru") == "landuse" for src in getattr(st, "sources", ())):
                other[f"[salt.{sp}] sources by land use"] = set(project.hru_lu)
        self._land_plan = LC.plan(swat_dir, cfg.land_change, other, sites)
        LC.write_record(self.folder, self._land_plan)

    def _land_change_start(self, saved, restart_parameters):
        from .coupling.landchange import LandChange
        self.land_change = LandChange(self.sw, self._land_plan, self.start, self.days, self.ledger,
                                      restart_day=self.day, warm_own=restart_parameters == "own",
                                      saved=(saved or {}).get("land_change") if saved else None)

    # ---------- a site's land handed over on a date (docs/design.md, A dated handover of a site's land) ----------
    HANDOVER_TERMS = (("soil_water", "soil_water__depth", 1.0), ("snow", "snowpack__liquid-equivalent_depth", 1.0),
                      ("lag_surface", "hru_wb:lagsurf", 1e-3), ("lag_lateral", "hru_wb:laglatq", 1e-3),
                      ("lag_saturation_excess", "hru_wb:lagsatex", 1e-3), ("wetland", "hru_wb:wet_stor", 1e-3))

    def _handover_setup(self, L, saved):
        """The dated sites' HRUs, each HRU's area the day before (startup's, or the saved run's last day's), and the
        pairs: each HRU's area handed with the sites' land handed on it, and each site's water at the handover."""
        if not self.sw.has(S.LAND_AREA):
            raise ValueError(f"sites {', '.join(self._dated_land)} hand their land over on a date: the driver holds "
                             f"SWAT+'s change of each HRU's area to it, read through {S.LAND_AREA} (swatplus-bmi "
                             "0.22.0 or later)")
        missing = [v for _, v, _ in self.HANDOVER_TERMS if not self.sw.has(v)]
        if missing:
            raise ValueError(f"the sites' land handed over on a date: the installed swatplus-bmi offers no {missing}, "
                             "which the water SWAT+ held on the land is booked by")
        names = list(self.sw.names(S.LAND_AREA))
        hrus = sorted({h for land in self._dated_land.values() for h in land})
        unknown = [h for h in hrus if h not in names]
        if unknown:
            raise ValueError(f"the sites' footprints name HRUs {unknown}, which SWAT+ doesn't have")
        self._area_index = {h: names.index(h) for h in hrus}
        prev = (saved or {}).get("hru_area_prev")
        self._hru_area_prev = np.asarray(prev, float) if prev is not None else self.sw.get(S.LAND_AREA).copy()
        if len(self._hru_area_prev) != len(names):
            raise ValueError(f"the saved state has {len(self._hru_area_prev)} HRU areas; SWAT+ has {len(names)}")
        for h in hrus:
            on = [n for n, land in self._dated_land.items() if h in land]
            L.pair(f"swat:hru:{h}:area_handed", [f"site:{n}:handover:{h}:m2" for n in on],
                   bound=f"swat:hru:{h}:area_precision")
        for n in self._dated_land:
            k = f"site:{n}:handover:"
            L.pair(k + "swat_storage", [k + t for t, _, _ in self.HANDOVER_TERMS])
            L.pair(k + "swat_storage", [k + "swmm_storage", k + "not_carried"])

    def _handover_day(self, L):
        """Before SWAT+'s day, at the pause: the day's scenario tables have run, so its HRU areas are the day's. Each
        dated site's HRU's drop since the day before, held to the land the sites hand over today (none on other days);
        on a site's day, the water SWAT+ held on its land (each term's depth times the land, as SWAT+ reports it at
        the end of the day before) and what SWMM starts with."""
        now = self.sw.get(S.LAND_AREA).astype(np.float64)
        prev = self._hru_area_prev
        for h, i in self._area_index.items():
            L.enter(f"swat:hru:{h}:area_handed", float(prev[i] - now[i]))
            # two 4-byte areas, each from a basin fraction and the landscape's area: a few units in their last place
            L.enter(f"swat:hru:{h}:area_precision", 4.0 * float(np.spacing(np.float32(prev[i]))))
        today = [site for site in self.sites if site.name in self._dated_land and site.offset == self.day]
        if today:
            values = {}
            for _, var, _ in self.HANDOVER_TERMS:
                v = dict(zip(self.sw.names(var), self.sw.get(var).astype(np.float64)))
                values[var] = v
            for site in today:
                land, k = self._dated_land[site.name], f"site:{site.name}:handover:"
                total = 0.0
                for term, var, to_m in self.HANDOVER_TERMS:
                    depth = [values[var][h] for h in land]
                    if not np.all(np.isfinite(depth)):
                        raise ValueError(f"site {site.name}: SWAT+ has no {var} for the day before its handover "
                                         "(print.prt's nyskip years)")
                    m3 = float(sum(d * to_m * land[h] for d, h in zip(depth, land)))
                    L.enter(k + term, m3)
                    total += m3
                for h, a in land.items():
                    L.enter(k + f"{h}:m2", a)
                L.enter(k + "swat_storage", total)
                L.enter(k + "swmm_storage", float(site.storage0))
                L.enter(k + "not_carried", total - float(site.storage0))
        self._hru_area_prev = now

    def _sites_loads(self, L):
        """The sites' ``loads`` (docs/design.md, Outfall loads into SWAT+'s point sources): each site's checked, each
        outfall's load paired with what went on to SWAT+ and what didn't, and each point source's constituent with
        the sites' loads on it and with what SWAT+ carried."""
        for site in self.sites:
            if site.cfg.loads:
                self._site_loads_check(site, L)
        for (ps, x), passed in self._site_loads.items():
            a = f"point_source:{ps}:{x}:"
            L.pair(a + "from_sites:kg", passed)
            L.pair(a + "set:kg", a + "from_sites:kg")
            L.pair(a + "set:kg", a + "received:kg", rtol=FLOAT32)
        # sediment's books in SWAT+'s channels: each channel the sites' sediment reaches, its budget as SWAT+ reports it
        self._sed_channels = self._site_sediment_channels()
        if self._sed_channels:
            self._sediment_setup(L)

    def _site_loads_check(self, site, L):
        """A site's ``loads``: each mapped pollutant SWMM's, each constituent one SWAT+ takes on a point source and no
        [transport] species carries, and an outfall on a point source to take them."""
        from .coupling.swmm import LOADS_SINCE, POINT_SOURCE_LOADS, RECALL_ONLY, load_pairs
        s, k = site.cfg, f"site:{site.name}:"
        if self.swat is None:
            raise ValueError(f"site {s.name}: loads go into SWAT+'s point sources, and the run has no SWAT+")
        unknown = [p for p in s.loads if p not in site.pollutants]
        if unknown:
            raise ValueError(f"site {s.name}: loads names pollutants {unknown}, which SWMM's .inp doesn't have "
                             f"({site.pollutants or 'none'})")
        carried = {x: sp for sp, x in self._ps_species.items()}
        pairs = load_pairs(s.loads)
        for p, x, _, _ in pairs:
            if site.pollutant_units.get(p) == "#/L":
                raise ValueError(f"site {s.name}: loads {p} is in counts (#/L), and SWAT+'s {x} is a mass")
            if x in RECALL_ONLY:
                raise ValueError(f"site {s.name}: loads {p} = {x}: a point source's temperature isn't a load; SWAT+ "
                                 "62.0.1 reads it from the recall record but replaces a channel inflow's temperature "
                                 "with one from the air, so it would reach nothing (the site's water carries heat at "
                                 "its stated temperature)")
            if x not in POINT_SOURCE_LOADS:
                raise ValueError(f"site {s.name}: loads {p} = {x}: SWAT+ takes {', '.join(POINT_SOURCE_LOADS)} from "
                                 "a site's outfalls (its salt model's ions go through [salt]'s own point-source "
                                 "accounting, not built for sites)")
            if x in carried:
                raise ValueError(f"site {s.name}: loads {p} = {x}, and [transport.{carried[x]}] carries {x} into "
                                 f"SWAT+'s point sources already: give the site species = {{{carried[x]} = \"{p}\"}} "
                                 "so its mass goes with the transport's (a point source's load is set once a day)")
            if not self.sw.has(S.point_load(x)):
                raise ValueError(f"site {s.name}: loads {p} = {x}: the installed swatplus-bmi offers no "
                                 f"{S.point_load(x)} (swatplus-bmi {LOADS_SINCE[x]} or later)")
        points = {o: kind(r)[1] for o, r in s.outfalls.items() if _to_point_source(r)}
        if not points:
            raise ValueError(f"site {s.name}: loads go into SWAT+'s point sources, and none of its outfalls drains to "
                             f"one ({s.outfalls})")
        for o in site.outfalls:
            for p, x, _, stem in pairs:
                a = k + f"outfall:{o}:{stem}"
                L.pair(k + f"outfall:{o}:{p}:kg", [a + "passed:kg", a + "not_passed:kg"])
                if o in points:
                    self._site_loads.setdefault((points[o], x), []).append(a + "passed:kg")

    def _site_rain(self, s) -> tuple[dict[str, np.ndarray], float | None]:
        """A site's rain from the run's one forcing (coupling/swmm.py, "The rain"): each gage's hourly rates, m s-1
        (days, 24), for SWMM to take as its gages' series; and, beside SWAT+, the mm a day the rain may differ from
        SWAT+'s on the site's land (``rain_atol`` for a place, 0 for SWAT+'s own), else None. Beside SWAT+ the
        gages' rain, weighted by each gage's subcatchments' area, must be SWAT+'s on the site's land each day within
        ``rain_atol`` (the same land, so the same rain on it; each gage's own rain may differ, as places do)."""
        from . import weather as W
        if not s.rain:
            return {}, None
        land = getattr(self, "site_land", {}).get(s.name)
        swat = self.cfg.surface == "swatplus"
        dates = [self.start + dt.timedelta(days=i) for i in range(self.days)]
        depth = None                                    # SWAT+'s rain on the site's land, mm a day
        if swat and land:
            # from the project's own records, as [weather] reads them: the run's copy already holds the changed
            # first days (weather.write_first_days)
            depth = W.land_precipitation(self.cfg.swat_project, self.cfg.weather, land, dates[0], dates[-1])
        factor = W.precipitation_factor(self.cfg.weather, dates)[:, None] if swat else 1.0
        rates, atol, placed, daily = {}, 0.0, {}, {}
        for g, src in s.rain.items():
            if src == "swatplus":
                if depth is None:
                    raise ValueError(f"site {s.name} gage {g}: rain from SWAT+ is SWAT+'s rain on the site's land, so "
                                     "the site needs a footprint of SWAT+ HRUs (not \"outside\")")
                mm = np.repeat(depth[:, None] / 24.0, 24, axis=1)
                warnings.warn(f"site {s.name}: gage {g}'s rain is SWAT+'s daily rain on the site's land, spread evenly "
                              "over each day [A]: a storm's peak is lost; an hourly [forcing] place keeps it",
                              S.StartWarning, stacklevel=3)
            else:
                place = src[len("forcing:"):]
                mm = self._hourly(place).hours("precipitation", self.start, self.days) * factor
                atol = s.rain_atol
                placed[g] = place
            rates[g] = mm / 1000.0 / 3600.0
            daily[g] = mm.sum(axis=1)
        if depth is not None and placed:
            self._site_rain_check(s, daily, placed, depth, dates)
        return rates, (atol if depth is not None else None)

    def _site_rain_check(self, s, mm: dict[str, np.ndarray], placed: dict[str, str], depth: np.ndarray, dates):
        """Each day the gages' rain (mm), weighted by each gage's subcatchments' area in the .inp, against SWAT+'s
        rain on the site's land, within ``rain_atol``. One gage: its own rain, named with its place."""
        if len(s.rain) == 1:
            (g, day), = mm.items()
            bad = np.nonzero(np.abs(day - depth) > s.rain_atol)[0]
            if bad.size:
                i = int(bad[0])
                raise ValueError(f"site {s.name} gage {g}: [forcing] {placed[g]} has {day[i]:.3f} mm on "
                                 f"{dates[i]}, and SWAT+ {depth[i]:.3f} mm on the site's land ({bad.size} days "
                                 f"differ by more than rain_atol {s.rain_atol:g} mm): one forcing, so the same rain")
            return
        area = self._inp_gage_area(s)
        total = sum(area.get(g, 0.0) for g in mm)
        if not total > 0:
            return   # no subcatchment takes the gages' rain: none of it lands
        weighted = sum(area.get(g, 0.0) / total * v for g, v in mm.items())
        bad = np.nonzero(np.abs(weighted - depth) > s.rain_atol)[0]
        if bad.size:
            i = int(bad[0])
            each = ", ".join(f"{g} {v[i]:.3f}" for g, v in mm.items() if area.get(g, 0.0) > 0)
            raise ValueError(f"site {s.name}: its gages' rain weighted by their subcatchments' area is "
                             f"{weighted[i]:.3f} mm on {dates[i]}, and SWAT+ {depth[i]:.3f} mm on the site's land "
                             f"({bad.size} days differ by more than rain_atol {s.rain_atol:g} mm; that day the gages "
                             f"had, in mm: {each}): one forcing, so the same rain on the same land")

    @staticmethod
    def _inp_gage_area(s) -> dict[str, float]:
        """Each rain gage's subcatchments' area in the site's .inp (in its own units: only their ratios are used)."""
        from epaswmm_bmi.inp import read_sections
        from .coupling.swmm import _float_of
        out: dict[str, float] = {}
        for t in read_sections(s.inp).get("SUBCATCHMENTS", []):
            if len(t) >= 4:
                out[t[1]] = out.get(t[1], 0.0) + _float_of(t[3])
        return out

    def _sites_day(self, L, rt):
        """Every site to the day's end, side by side (each in its worker), then each booked in the config's order. A
        site handed its land on a date runs from that day (its own day counted from it)."""
        live = [site for site in self.sites if self.day >= site.offset]
        for site in live:
            link = site.springs   # yesterday's flow out of its mapped drain cells, into its nodes over today
            if link is not None:   # a node's water under SWMM's least inflow would enter nothing: it waits
                link.put = np.where(link.due / DAY > NODE_INFLOW_FLOOR, link.due, 0.0)
            rt.apply_swmm(site, None if link is None else dict(zip(link.index.tolist(), (link.put / DAY).tolist())))
            if site.route_groups:   # what the routes brought its watering groups yesterday, over each group's hours
                day = self.day - site.offset
                water = {}
                for w in site.cfg.watering:
                    if w.file is None:
                        water[w.name] = rt.req.get(f"land:{site.name}:{w.name}", 0.0) * np.asarray(w.hours)
                        site.watering_m3[w.name][day] = water[w.name]
                site.set_route_water(day, water)
            if site.aquifers and site.cfg.aquifer_leakance is not None:   # MODFLOW 6's heads at the day's start
                site.set_aquifer_heads(self._heads_under(site))
            site.begin_day(self.day - site.offset)
        for site in self.sites:
            if self.day >= site.offset:
                self._site_day(site, site.end_day(), L, rt)
            else:   # not yet the site's: its storage units' depths are none
                for st in site.storages:
                    self.series.setdefault(f"site:{site.name}:depth:{st}", []).append(float("nan"))

    def _columns_in(self, s, path):
        """Per node: whether it is in the column of a cell of ``path`` (a CSV in the recharge map's form: ``layer,
        row, col`` or ``node``, and ``model`` with several models; a site's ``aquifer_beds`` or ``aquifer_ground``),
        and its column's elevation where the CSV gives one (``elevation``, m; the lowest given in a column), else
        NaN (None if it gives none)."""
        import csv
        from .mapping import cell_node
        _, col = self.mf6.columns()
        z = {}
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                c = int(col[cell_node(r, self.mf6.node, path)])
                v = float(r["elevation"]) if (r.get("elevation") or "").strip() else np.nan
                z[c] = v if c not in z or np.isnan(z[c]) else min(z[c], v) if np.isfinite(v) else z[c]
        if not z:
            raise ValueError(f"site {s.name}: {path} gives no cells")
        cols = np.array(sorted(z))
        elev = np.full(int(col.max()) + 1, np.nan)
        elev[cols] = [z[c] for c in cols]
        return np.isin(col, cols), (elev[col] if np.isfinite(elev).any() else None)

    def _heads_under(self, site) -> np.ndarray:
        """The head under each of a site's subcatchments (m; NaN where it has no SWMM aquifer): MODFLOW 6's water
        table on its recharge map's cells, overlap-weighted, where a dry cell or one off the beds counts no higher
        than the aquifer's bottom (``SiteMaps.aquifer_heads``; docs/design.md, A site's own aquifers)."""
        n = len(self.mf6.cell_area)
        table, wet = np.full(n, np.nan), np.zeros(n, bool)
        nodes = np.unique(site.map.node)
        table[nodes], wet[nodes] = self._water_table(nodes, wet=True)
        return site.aquifer_heads(table, wet)

    def _water_table(self, nodes: np.ndarray, wet: bool = False):
        """The water table at each of ``nodes``, m: the cell's head if it is wet, else the head of the first wet cell
        below it in its column, else the column's bottom [A]. MODFLOW 6 gives a dry cell HDRY (1e30 in size) or,
        with Newton, a head at or below its bottom. ``wet``: also whether each node is wet itself."""
        mf6 = self.mf6
        if not hasattr(self, "_wt_grid"):
            bot = mf6.bottoms()              # every coupled model's, in their one sequence
            layer, col = mf6.columns()
            below = {}   # each column's nodes, top layer first
            for i in np.lexsort((layer, col)):
                below.setdefault(int(col[i]), []).append(int(i))
            self._wt_grid = (bot, layer, col, below)
        bot, layer, col, below = self._wt_grid
        h = np.asarray(mf6.head(), float)
        out, own = np.empty(len(nodes)), np.zeros(len(nodes), bool)
        for k, i in enumerate(nodes):
            column = below[int(col[i])]
            out[k] = bot[column[-1]]
            for j in column[column.index(int(i)):]:
                if np.isfinite(h[j]) and abs(h[j]) < 1e20 and h[j] > bot[j]:
                    out[k], own[k] = h[j], j == int(i)
                    break
        return (out, own) if wet else out

    def _check_site_rivers(self):
        """A site keeping its own aquifers drains to its own nodes through them, so MODFLOW 6 can't also drain the
        same ground to a river, drain or general head: those packages' cells under its aquifers are refused, in every
        coupled model (once, when the packages' entries have been read). A drain cell the site maps to one of its
        own nodes is its spring, and stays (docs/design.md, A site's springs): each site's springs find their
        entries in the drain package here. And each site's recharge cells have their entries in the recharge package
        then (``_check_site_recharge``)."""
        self._check_site_recharge()
        if getattr(self, "_site_rivers_checked", True):
            return
        self._site_rivers_checked = True
        mf6 = self.mf6
        for site in self.sites:
            if getattr(site, "springs", None) is not None:
                self._springs_entries(site)
        drains = []   # (model's view, its first node in the one sequence, package)
        for v, off in zip(getattr(mf6, "views", [mf6]), getattr(mf6, "offset", [0])):
            names = sorted({n.split("/")[1] for n in v.api.get_input_var_names()
                            if n.startswith(v.model + "/") and n.count("/") >= 2})
            drains += [(v, int(off), p) for p in names if v._ptype(v.model, p) in ("riv", "drn", "ghb")]
        for site in self.sites:
            if not getattr(site, "aquifers", False):
                continue
            n = len(site.subcatchments)
            under = set(site.map.node[np.isin(site.map.obj, np.flatnonzero(site.has_aquifer[:n]))].tolist())
            link = getattr(site, "springs", None)
            for v, off, p in drains:
                own = v.package_nodes(p)
                there = set((own[own >= 0] + off).tolist())
                kind_ = v._ptype(v.model, p)
                if link is not None and kind_ == "drn" and p == site.cfg.springs.package.upper():
                    there -= set(link.cells.tolist())   # its springs: each mapped cell's water into its own node
                hit = sorted(under & there)
                if hit:
                    where = f" of model {v.model.lower()}" if hasattr(mf6, "views") else ""
                    spring = (" (a drain cell may stay where the site's springs map it to one of its nodes)"
                              if kind_ == "drn" else "")
                    raise ValueError(f"site {site.name}: MODFLOW 6's {kind_.upper()} package "
                                     f"{p.lower()}{where} has {len(hit)} cells under its SWMM aquifers (nodes "
                                     f"{[h - off + 1 for h in hit[:10]]}{' ...' if len(hit) > 10 else ''}): the "
                                     "site's aquifers drain that ground to its own nodes, so MODFLOW 6 can't drain it "
                                     "too. Take those entries out of the model where the site's creeks are SWMM's"
                                     + spring)

    def _check_site_recharge(self):
        """Each site's recharge cells against the recharge package's entries once its period is read (a list package
        has none before; an array package moves a column's recharge down to its highest active cell then, so the
        cells match only by column at the start-up)."""
        due = getattr(self, "_site_recharge_due", None)
        if not due:
            return
        self._site_recharge_due = None
        nodes = set(self.mf6.package_nodes(self.cfg.recharge_package).tolist())
        for name, mapped in due:
            off = sorted(mapped - nodes)
            if off:
                raise ValueError(f"site {name}: {len(off)} mapped cells have no entry in MODFLOW 6's "
                                 f"{self.cfg.recharge_package} package once its period is read (nodes "
                                 f"{[o + 1 for o in off[:10]]}{' ...' if len(off) > 10 else ''})")

    # ---------- a site's springs (docs/design.md, A site's springs) ----------
    def _cell_label(self, node: int) -> str:
        """A cell of the coupled models' one sequence as MODFLOW 6 lists it: its node, from 1, in its model."""
        if isinstance(self.mf6, Models):
            v, local = self.mf6.model_of(int(node))
            return f"{v.model.lower()} node {local + 1}"
        return f"node {int(node) + 1}"

    def _cells_label(self, nodes) -> str:
        nodes = sorted(int(n) for n in nodes)
        return ", ".join(self._cell_label(n) for n in nodes[:10]) + (" ..." if len(nodes) > 10 else "")

    def _springs_setup(self, site, L, saved):
        """A site's springs at start-up: its map read onto MODFLOW 6's cells and the site's own nodes, what can be
        refused before the drain package's entries are read (the rest on the first day, ``_springs_entries``), the
        link's pairs, and a restart's water on its way."""
        from .coupling.swmm import read_springs
        s, sp = site.cfg, site.cfg.springs
        where = f"site {s.name}: springs"
        if self.mf6 is None:
            raise ValueError(f"{where} are a MODFLOW 6 drain package's cells, and the run has no [modflow6]")
        if getattr(self, "mf6_steps", None):
            raise ValueError(f"{where} with [modflow6] steps = \"own\" isn't built: each day's flow out of the cells "
                             "is the nodes' inflow the next day, and MODFLOW 6 would give a whole step's")
        have = [v for v in self._views() if v.has_package(sp.package)]
        if not have:
            raise ValueError(f"{where}: no coupled groundwater model has a package {sp.package!r}")
        other = [f"{v.model.lower()}'s is {v._ptype(v.model, sp.package.upper()).upper() or 'not a boundary package'}"
                 for v in have if v._ptype(v.model, sp.package.upper()) != "drn"]
        if other:
            raise ValueError(f"{where}: {sp.package!r} must be a drain (DRN) package, whose cells only give water up "
                             f"({'; '.join(other)})")
        link = read_springs(sp.map, self.mf6.node, site.nodes, site.inflow_index, s.name)
        for o in self.sites:   # a cell's water enters one node, of one site
            both = set(link.cells.tolist()) & set(o.springs.cells.tolist()) if o is not site and \
                getattr(o, "springs", None) is not None else set()
            if both:
                raise ValueError(f"{where}: {len(both)} of its cells are in site {o.name}'s springs map too "
                                 f"({self._cells_label(both)}); a cell's water enters one node, of one site")
        if site.aquifers and site.map is not None and site.cfg.aquifer_leakance is not None:
            # two ways up from one cell: where its SWMM aquifers can take MODFLOW 6's water up (every column under
            # them, or with aquifer_beds the beds' columns), a spring would give the same head's water up again
            _, col = self.mf6.columns()
            n = len(site.subcatchments)
            under = site.map.node[np.isin(site.map.obj, np.flatnonzero(site.has_aquifer[:n]))]
            up = np.zeros(int(col.max()) + 1, bool)
            up[col[under]] = True if site.bed is None else site.bed[under]
            hit = link.cells[up[col[link.cells]]]
            if hit.size and site.bed is None:
                raise ValueError(f"{where}: {hit.size} of its cells are under its SWMM aquifers "
                                 f"({self._cells_label(hit)}), which take MODFLOW 6's water up in every column under "
                                 "them: the cell's head would give water up twice, through the aquifer's bottom and "
                                 "through the drain. Give the site aquifer_beds (the columns where water comes up "
                                 "into its aquifers) without those cells' columns, so the exchange there runs down "
                                 "only and the spring is the way up")
            if hit.size:
                raise ValueError(f"{where}: {hit.size} of its cells are in the columns of its aquifer_beds "
                                 f"({self._cells_label(hit)}), where MODFLOW 6's water comes up into its SWMM "
                                 "aquifers: the cell's head would give water up twice, through the aquifer's bottom "
                                 "and through the drain. Take those columns out of aquifer_beds (the exchange there "
                                 "then runs down only, and the spring is the way up), or the cells out of the "
                                 "springs map")
        kept = (saved or {}).get("springs")
        if kept is not None:   # a restart: the last saved day's flow, into the nodes on the restart's first day
            if set(kept["due"]) != set(link.nodes):
                raise ValueError(f"{where}: the saved state's springs feed nodes {sorted(kept['due'])}, and this "
                                 f"run's {sorted(link.nodes)}: a restart carries on the warm-up's site")
            link.due = np.array([float(kept["due"][n]) for n in link.nodes])
            link.rate = float(kept["rate"])
        site.springs = link
        k = f"site:{s.name}:springs:"
        # what left MODFLOW 6's cells today is at the nodes tomorrow: today's flow against what was set today
        # (yesterday's) and the change in what is on its way; and what was set against what SWMM took in and what its
        # ramp left on the way at midnight (routes.py), held to the ramp's bound
        L.pair(k + "sent", [k + "due", k + "in_transit_change"])
        L.pair(k + "due", [k + "received", k + "carried"])
        L.zero(k + "carried_excess")
        if isinstance(self.mf6, Models):   # each coupled model's part, where it has the package
            L.pair(k + "sent", [k + f"sent:{v.model.lower()}" for v in have])

    def _springs_entries(self, site):
        """Once the drain package's entries are read (MODFLOW 6's first day): each mapped cell's entries in its
        model's package, every one of them the spring's. A mapped cell with no entry is refused."""
        sp, link = site.cfg.springs, site.springs
        order = np.argsort(link.cells)
        cells = link.cells[order]
        found = np.zeros(len(cells), bool)
        parts = []
        for v, off in zip(self._views(), getattr(self.mf6, "offset", [0])):
            if not v.has_package(sp.package):
                continue
            nodes = v.package_nodes(sp.package)
            nodes = np.where(nodes >= 0, nodes + int(off), -1)
            entries = np.flatnonzero(np.isin(nodes, cells))
            rows = np.searchsorted(cells, nodes[entries])
            found[rows] = True
            parts.append((v, entries, link.slot[order][rows], nodes[entries]))
        if not found.all():
            missing = cells[~found]
            raise ValueError(f"site {site.name}: springs: {missing.size} mapped cells have no entry in MODFLOW 6's "
                             f"{sp.package} package once its period is read ({self._cells_label(missing)}); a "
                             "spring is one of the package's drain cells")
        link.parts = parts

    def _springs_day(self, L):
        """After MODFLOW 6's day: each site's springs' flow out of its mapped drain cells as MODFLOW 6 simulated it
        (SIMVALS, the way [exchange] drains reads its cells'), summed by the node it enters, held for the site's
        next day."""
        several = isinstance(self.mf6, Models)
        for site in self.sites:
            link = getattr(site, "springs", None)
            if link is None:
                continue
            pkg, k = site.cfg.springs.package, f"site:{site.name}:springs:"
            new = np.zeros(len(link.nodes))
            total = 0.0
            for v, entries, slot, nodes in link.parts:
                q = np.zeros(0)
                if entries.size:
                    now = v.package_nodes(pkg)
                    off = int(self.mf6.offset[self.mf6.views.index(v)]) if several else 0
                    if len(now) <= entries.max() or not np.array_equal(now[entries] + off, nodes):
                        raise ValueError(f"site {site.name}: springs: MODFLOW 6's {pkg} package has other entries "
                                         f"today than on the first day; its entries must stay as they are")
                    q = -v.simvals(pkg)[entries]   # m3 for the day, out of the aquifer
                    if (q < 0).any():
                        raise AssertionError(f"site {site.name}: springs: MODFLOW 6's {pkg} package put water into "
                                             f"the aquifer ({float(q.min())!r} m3); a drain only takes it out")
                    new += np.bincount(slot, weights=q, minlength=len(new))
                if several:
                    L.enter(k + f"sent:{v.model.lower()}", float(q.sum()))
                total += float(q.sum())
            L.enter(k + "sent", total)
            new += link.due - link.put   # what waited at a node today (under SWMM's least inflow) is still due
            L.enter(k + "in_transit_change", float(new.sum()) - float(link.due.sum()))
            link.due = new

    def springs_report(self) -> dict[str, dict[str, float]]:
        """Each site's springs over the run so far, m3: what left MODFLOW 6's mapped drain cells (``sent_m3``), what
        SWMM took in at the site's nodes (``received_m3``), and what is on its way: the last day's flow, at the nodes
        the next day (``awaiting_m3``), and what SWMM's ramps left at midnight (``carried_m3``, half a routing step
        of the last rate). ``residual_m3``: sent less received and on its way, zero to rounding when the link
        conserves."""
        out = {}
        linked = [site for site in getattr(self, "sites", []) if getattr(site, "springs", None) is not None]
        t = self.ledger.totals() if linked else {}   # a replay has no sites (replay.py)
        for site in linked:
            link = site.springs
            k = f"site:{site.name}:springs:"
            sent, received, carried = (t.get(k + x, 0.0) for x in ("sent", "received", "carried"))
            awaiting = float(link.due.sum())
            out[site.name] = {"sent_m3": sent, "received_m3": received, "awaiting_m3": awaiting,
                              "carried_m3": carried, "in_transit_m3": awaiting + carried,
                              "residual_m3": sent - received - awaiting - carried}
        return out

    def check_springs(self):
        """Each site's springs conserve water over the run: what left MODFLOW 6's cells is what SWMM took in at the
        nodes plus what is on its way at the end (the lag's day and the ramp's half step), as the stream exchange's
        link is checked (``check_link``). Raises ``LinkNotClosed`` otherwise."""
        bad = [f"site {name}: MODFLOW 6's cells gave {r['sent_m3']:.6g} m3, SWMM took in {r['received_m3']:.6g} and "
               f"{r['in_transit_m3']:.6g} is on its way: {r['residual_m3']:.6g} m3 no model accounts for"
               for name, r in self.springs_report().items()
               if abs(r["residual_m3"]) > 1e-6 + 1e-9 * abs(r["sent_m3"])]
        if bad:
            raise LinkNotClosed("the sites' springs don't close over the run: " + "; ".join(bad))

    def _site_day(self, site, d, L, rt):
        """Book a site's day: outfalls and flooding on their routes, the rest in the ledger."""
        link = site.springs
        if link is None:
            rt.read_swmm(site, d.terms["external_inflow"], d.withdrawn, ramp=d.inflow_ramp)
        else:   # its springs: what was set on its nodes (yesterday's flow out of the cells), and what SWMM took in
            due = float(link.put.sum())
            rate = float((link.put / DAY).sum())
            change = rate - link.rate
            got = rt.read_swmm(site, d.terms["external_inflow"], d.withdrawn, springs=(due, change),
                               ramp=d.inflow_ramp)
            ks = f"site:{site.name}:springs:"
            L.enter(ks + "due", due)
            L.enter(ks + "received", got)
            L.enter(ks + "carried", due - got)
            L.enter(ks + "carried_excess",
                    max(abs(due - got) - abs(change) * site.routing_step / 2.0 * (1 + 1e-9), 0.0))
            link.rate = rate
        self._site_state[site.name] = site.state(d)
        for st in site.storages:  # each storage unit's depth at the day's end, for the outputs
            self.series.setdefault(f"site:{site.name}:depth:{st}", []).append(
                self._site_state[site.name][f"storage:{st}"])
        s = site.cfg
        k = f"site:{site.name}:"
        inflows, outflows = site.declared
        L.enter(k + "in", sum(d.terms[t] for t in inflows))
        for t in inflows + outflows:
            L.enter(k + t, d.terms[t])
        for o, v in d.outfalls.items():
            L.enter(k + f"outfall:{o}", v)
            if s.outfalls[o] != RECHARGE_ROUTE:   # an outfall onto MODFLOW 6's cells goes with the site's recharge
                rt.request(s.outfalls[o], v)
        L.enter(k + "outflow_elsewhere", d.terms["outflow"] - sum(d.outfalls.values()))
        if s.watering:
            day = self.day - site.offset
            for w in s.watering:
                if w.file is not None:
                    L.enter(k + f"watering:{w.name}:from_outside", float(site.watering_m3[w.name][day].sum()))
                else:   # the route's day, all of it put on as set (route:<r>:delivered)
                    r = f"land:{site.name}:{w.name}"
                    L.enter(k + f"watering:{w.name}:from_route", rt.req.get(r, 0.0))
                    if r in rt.used:
                        L.enter(f"route:{r}:requested", rt.req.get(r, 0.0))
                        L.enter(f"route:{r}:delivered", d.watering[w.name])
                L.enter(k + f"watering:{w.name}:set", d.watering[w.name])
            L.enter(k + "watering:swmm", d.watering_swmm)
        if site.rain:
            L.enter(k + "rain:set", d.rain_set)
            L.enter(k + "precipitation:rounding", d.precipitation_rounding)
            if site.rain_bound is not None:
                L.enter(k + "rain:bound", site.rain_bound[0] + site.rain_bound[1] * d.rain_set)
        pairs = self._load_pairs.get(site.name, ())
        for (o, p), kg in d.loads.items():
            L.enter(k + f"outfall:{o}:{p}:kg", kg)
            for p2, x, share, stem in pairs:   # into SWAT+'s point source, the mapped share (design.md, Outfall loads)
                if p2 != p:
                    continue
                route = s.outfalls[o]
                on = _to_point_source(route)
                passed = share * kg if on else 0.0
                L.enter(k + f"outfall:{o}:{stem}passed:kg", passed)
                L.enter(k + f"outfall:{o}:{stem}not_passed:kg", kg - passed)
                if on:
                    by = self._site_point.setdefault(x, {})
                    by[route] = by.get(route, 0.0) + passed
        if d.terms["flooding"]:
            if s.flooding is None:
                raise AssertionError(f"site {site.name}: {d.terms['flooding']:.3f} m3 flooded with no route")
            rt.request(s.flooding, d.terms["flooding"])
        # its mass and heat into SWAT+'s point sources (docs/design.md, A nested site's mass and heat): each outfall's
        # SWMM load with its water; flooded water carries none (the point source's stated concentration, or unstated)
        into = [(o, r) for o, r in s.outfalls.items() if _to_point_source(r)]
        for sp in self._ps_species:
            pol = s.species.get(sp)
            for o, route in into if pol is not None else ():
                self._point_add(sp, route, d.loads[(o, pol)], d.outfalls[o])
        if s.temperature is not None:  # the outfalls' water at the stated temperature [A], flooded water's too
            t_c = s.temperature[(self.start + dt.timedelta(days=self.day)).month - 1]
            heated = into + [(o, r) for o, r in s.outfalls.items() if kind(r)[0] == "ras"]   # and HEC-RAS's boundaries
            for o, route in heated:  # the heat, and the water it is for (beside water stated nowhere)
                L.enter(f"route:{route}:heat_m3C", d.outfalls[o] * t_c)
                L.enter(f"route:{route}:heat_m3", d.outfalls[o])
            if d.terms["flooding"] and s.flooding and kind(s.flooding)[0] in ("swat:point_source", "ras"):
                L.enter(f"route:{s.flooding}:heat_m3C", d.terms["flooding"] * t_c)
                L.enter(f"route:{s.flooding}:heat_m3", d.terms["flooding"])
        if site.map is not None:
            L.enter(k + "recharge:made", float(d.recharge.sum()))
            self._site_recharge.append((site, d))

    def _add_rule(self, r, users, users_by_name):
        settings = {k: v for k, v in r.items() if k not in ("name", "kind")}
        fn = R.BUILT_IN.get(r["kind"]) or _example_function(self.cfg, r["kind"], "rule")
        target = R.TARGET.get(r["kind"])
        if target is not None:  # an operating rule: on a transfer, or a system's classes
            where = f"rule {r.get('name', r['kind'])}"
            R.check(r["kind"], settings, where)
            if target == "route":
                return self._add_flow_by(r.get("name", r["kind"]), fn, settings, where, users_by_name)
            if target == "plant":
                if self.aermod is None:
                    raise KeyError(f"{where}: reads AERMOD's fence concentration; the run has no [aermod]")
                if settings["plant"] not in {m.name for m in self.grid.plants}:
                    raise KeyError(f"{where}: no plant user {settings['plant']!r} in [grid]")
                if settings["species"] != self.aermod.sp:
                    raise KeyError(f"{where}: [aermod] carries {self.aermod.sp!r}, not {settings['species']!r}")
            if target == "transfer" and settings.get("transfer") not in self.transfers:
                raise KeyError(f"{where}: no transfer {settings.get('transfer')!r} ([[transfers]])")
            for res in [settings.get("reservoir")] + [s["when"].get("reservoir") for s in settings.get("stages", [])]:
                if res is not None and res not in self.pools:
                    raise KeyError(f"{where}: no reservoir {res!r} in SWAT+ (reservoir.res)")
            if target == "utility":
                name = settings.get("utility")
                if name not in self.utilities:
                    raise KeyError(f"{where}: no utility {name!r}")
                from . import operations as OP
                if self.utilities[name].component is not None:  # its component takes the outdoor cut (B3)
                    from .chain import RESTRICTION
                    cuts = sorted({c for s in settings["stages"] for c in s["cut"]})
                    if cuts != ["outdoor"]:
                        raise KeyError(f"{where}: utility {name!r}'s demand is its component's; a restriction cuts "
                                       f"its outdoor use only (cut = {{outdoor = ...}}), not {cuts}")
                    if RESTRICTION not in self.system_components[name].bmi.get_input_var_names():
                        raise KeyError(f"{where}: utility {name!r}'s component takes no {RESTRICTION}")
                    self._restricted_components.add(name)
                    self.rules.append(R.Rule(r.get("name", r["kind"]), fn, settings))
                    return
                if name not in self.restricted:
                    self.restricted[name] = OP.restrict(self.utilities[name])
                    OP.declare_restricted(self.ledger, name, self.restricted[name])
                unknown = sorted({c for s in settings["stages"] for c in s["cut"]} - set(self.restricted[name]))
                if unknown:
                    raise KeyError(f"{where}: utility {name!r} has no customers {unknown}")
            self.rules.append(R.Rule(r.get("name", r["kind"]), fn, settings))
            return
        if users and settings.get("user") not in users_by_name:
            raise KeyError(f"rule {r.get('name', r['kind'])}: no user {settings.get('user')!r}")
        need = {"curtailment": "limit", "drawdown_limit": "limit", "dry_mode": "dry_mode",
                "temperature_curtailment": "limit", "temperature_dry_mode": "dry_mode"}.get(r["kind"])
        if users and need and need not in users_by_name[settings["user"]].control_vars:
            raise KeyError(f"rule {r.get('name')}: user {settings['user']!r} takes no {need!r} input")
        if "channel" in settings and self.swat is None:
            raise ValueError(f"rule {r.get('name', r['kind'])}: reads channel {settings['channel']!r}, and the run "
                             "has no surface model")
        if "cell" in settings and self.mf6 is None:
            raise ValueError(f"rule {r.get('name', r['kind'])}: reads a cell's head, and the run has no [modflow6]")
        if r["kind"] in R.READS_TEMPERATURE:
            if self.stream_temperature is None:
                raise ValueError(f"rule {r.get('name', r['kind'])}: reads reach temperature, which the run computes "
                                 "only with [outputs] temperature = true")
            if settings.get("channel") not in self.stream_temperature.R.channels:
                raise KeyError(f"rule {r.get('name', r['kind'])}: channel {settings.get('channel')!r} not in SWAT+")
        if "cell" in settings and self.mf6 is not None:
            self.mf6.node(*settings["cell"])  # the cell is checked now, not on the first day it's read
        self.rules.append(R.Rule(r.get("name", r["kind"]), fn, settings))

    def _add_flow_by(self, name: str, fn, settings: dict, where: str, users_by_name: dict):
        """A flow_by rule (docs/design/flow-by-and-storage.md, part 1): its routes, places of use on one channel, and
        the one party drawing through each (a user, a system's source, or a transfer)."""
        if name in self._flowbys:
            raise KeyError(f"{where}: two flow_by rules named {name!r}")
        places = getattr(self, "_place_source", {})
        channels = set()
        for x in settings["routes"]:
            route = x["route"]
            src = places.get(kind(route)[1])
            if src is None:
                raise KeyError(f"{where}: {route!r} isn't a SWAT+ place of use ([swatplus] places_of_use)")
            if src.startswith("res:"):
                raise ValueError(f"{where}: {route!r} takes from a reservoir; a flow-by is on a channel's intake (a "
                                 "reservoir's intake has a floor)")
            channels.add(src)
            for other, fb in self._flowbys.items():
                if route in fb["routes"]:
                    raise ValueError(f"{where}: {route!r} is under flow_by {other!r} already; list every intake under "
                                     "one permit in one rule")
        if len(channels) != 1:
            raise ValueError(f"{where}: its routes take from channels {sorted(channels)}; a flow-by's routes are on "
                             "one channel")
        party = {}
        for x in settings["routes"]:
            route = x["route"]
            found = [("user", u, wu) for u, wu in self.users if u.withdrawal == route]
            found += [("system", c, None) for c in self.utilities.values() if route in {s.route for s in c.sources}]
            found += [("transfer", t, None) for t in self.transfers.values() if t.frm == route]
            if len(found) > 1:
                raise NotImplementedError(f"{where}: {len(found)} draw through {route} ("
                                          + ", ".join(f"{k} {o.name}" for k, o, _ in found)
                                          + "); several parties sharing a route under a flow-by isn't built")
            if found and found[0][0] == "user":
                u, wu = found[0][1], found[0][2]
                if "limit" not in wu.control_vars:
                    raise KeyError(f"{where}: user {u.name} draws through {route} and takes no withdrawal limit "
                                   f"({_USER_CONTROLS['limit']}); a flow-by caps it through one")
                if "unmet" not in wu.var:
                    warnings.warn(f"{where}: user {u.name} reports no unmet demand "
                                  "(water_user_water__unmet_demand_volume_flux), so what the flow-by holds back of it "
                                  "isn't known: booked as 0", EX.TakeoverNote, stacklevel=2)
            party[route] = found[0] if found else None
            self.router.check(route)
        (channel,) = channels
        settings.update(channel=channel, name=name, supported_by=[])
        k = f"flowby:{name}:"
        for x in settings["routes"]:  # what a party wanted is what it drew, what the cap held back, and what SWAT+ lacked
            r = x["route"]
            self.ledger.pair(k + f"wanted:{r}", [k + f"drawn:{r}", k + f"held_back:{r}", k + f"short:{r}"],
                             rtol=FLOAT32)
        self._flowbys[name] = {"settings": settings, "routes": [x["route"] for x in settings["routes"]],
                               "channel": channel, "party": party}
        self.rules.append(R.Rule(name, fn, settings))

    def _link_operations(self):
        """After every rule is in: each supporting release on its flow_by, and each system source's floor on its
        reservoir."""
        for rule in self.rules:
            sup = rule.settings.get("support") if rule.fn is R.release else None
            if sup is None:
                continue
            if sup not in self._flowbys:
                raise KeyError(f"rule {rule.name}: supports {sup!r}, which isn't a flow_by rule "
                               f"({', '.join(self._flowbys) or 'none'})")
            self._flowbys[sup]["settings"]["supported_by"].append(rule.settings["transfer"])
        self._floors = []  # (system, source route, reservoir, floor)
        for c in self.utilities.values():
            for x in c.sources:
                if x.floor is None:
                    continue
                src = getattr(self, "_place_source", {}).get(kind(x.route)[1], "")
                if not src.startswith("res:"):
                    raise ValueError(f"utility {c.name}: source {x.route} has a floor and isn't a SWAT+ reservoir's "
                                     "intake")
                res = src[len("res:"):]
                if self.sw is None or not self.sw.has(LK.VOLUME):
                    raise ValueError(f"utility {c.name}: source {x.route}'s floor reads the reservoir's volume "
                                     "(reservoir_water__volume, swatplus-bmi 0.11.0)")
                if not isinstance(x.floor, dict) and res not in self.pools:
                    raise KeyError(f"utility {c.name}: source {x.route}: no pool for reservoir {res!r} (reservoir.res); "
                                   "give floor = {m3 = ...}")
                self._floors.append((c, x.route, res, x.floor))

    def _add_transfer(self, x: dict, held: float, L):
        from .operations import Transfer
        if x["from"] in self.router.groups and not x["from"].startswith("well:"):
            raise NotImplementedError(f"transfer {x['name']}: from {x['from']}, a place over several channels (B14); "
                                      "a transfer takes from one intake")
        if x["from"].startswith("well:"):  # a lake augmentation well (B9)
            if self.mf6 is None:
                raise ValueError(f"transfer {x['name']}: from {x['from']} needs a [modflow6] model")
            if getattr(self, "mf6_steps", None):
                raise NotImplementedError(f"transfer {x['name']}: from a well with MODFLOW 6 at its own steps isn't "
                                          "built (its water is pumped at the period's end)")
            if self.transport or self.cfg.salt:
                raise NotImplementedError(f"transfer {x['name']}: from a well with transport or salt isn't built (the "
                                          "well's water's mass into the lake)")
        for route in (x["from"], x["to"]):
            self.router.check(route)
        timing = x.get("timing", "next_day")
        if timing == "same_day":  # from a reservoir's intake, which has the day's release (flow-by-and-storage.md)
            src = getattr(self, "_place_source", {}).get(kind(x["from"])[1], "") if x["from"].startswith(
                "swat:place_of_use:") else ""
            if not src.startswith("res:"):
                raise ValueError(f"transfer {x['name']}: timing = \"same_day\" takes from a SWAT+ reservoir's intake "
                                 f"(a place of use with reservoir = ...); {x['from']} isn't one")
            if self.transport or self.cfg.salt:
                raise NotImplementedError(f"transfer {x['name']}: a same-day transfer with transport or salt isn't "
                                          "built (its point source's load would need the reservoir's concentration "
                                          "before its day)")
        from .operations import OWED_TOLERANCE
        t = Transfer(x["name"], x["from"], x["to"], x["capacity"], held, x.get("concentration"), timing=timing,
                     capped=x["from"] in getattr(self, "_flowby_routes", {}),
                     owed_tolerance=x.get("owed_tolerance", OWED_TOLERANCE))
        t.declare(L)
        self.transfers[t.name] = t

    def _transfers_mass(self):
        """Each transfer's species (salt's and SWAT+'s), each one's intake concentration checked (what Basin Ledger
        can't work out must be stated), and its point source's mass reported to salt."""
        species = list(self.salt) + [sp for sp in self.surface if sp not in self.salt]
        bad = []
        for n, tr in self.transfers.items():
            k, name = kind(tr.to)
            unknown = sorted(set(tr.stated) - set(self.transport))
            if unknown:
                bad.append(f"transfer {n}: concentration names {unknown}, which aren't transported")
            missing = [sp for sp in species if sp not in tr.stated and sp not in self._derivable(tr.frm, species)]
            if missing:
                bad.append(f"transfer {n}: {missing} at {tr.frm} can't be read (a reservoir's nitrate and P): state "
                           "concentration = {<species> = kg m-3}")
            if k == "swat:point_source":
                for sp in self.surface:
                    if sp not in self._ps_species and sp not in self.salt:
                        bad.append(f"transfer {n}: SWAT+ takes no {sp} load on its point sources "
                                   f"({S.point_load(self.surface[sp].x)})")
                for sp, s in self.salt.items():
                    s.reported_points.setdefault(name, []).append((f"transfer:{n}:{sp}:sent:kg", f"transfer:{n}:sent"))
            tr.declare_mass(self.ledger, species)
        if bad:
            raise ValueError("\n- ".join(["the transfers' mass (operations.py):"] + bad))

    def _transfers_after(self, L):
        """After the surface's day (salt's included): each transfer's delivered water's mass, held overnight."""
        for tr in self.transfers.values():
            if tr.species:
                tr.mass_after(L, {sp: self._route_concentration(sp, tr.frm) for sp in tr.species
                                  if sp not in tr.stated})

    def _salt(self, cfg, sp: str, swat_dir, restart):
        """A species' salt balance (salt.py), with its ledger's pairs and checks. What it can't carry yet is refused."""
        from .salt import SaltBalance
        why = [w for w, bad in (
            ("a NextGen surface", cfg.surface != "swatplus"),
            ("several groundwater models", len(cfg.mf6_models) > 1),
            ("reservoirs coupled to LAK lakes ([[lakes]])", bool(cfg.lakes)),
            ("irrigation from wells ([irrigation])", bool(cfg.irrigation)),
            ("an exchange through SFR (needs SFT)", bool(cfg.exchange) and self.mf6 is not None
             and package_type(self._view(cfg.exchange.get("model")), cfg.exchange.get("package", "riv")) == "sfr"),
            ("swatplus-bmi before 0.2.0 (the exchange through routes)", not self.direct_exchange),
        ) if bad]
        if why:
            raise NotImplementedError(f"[salt.{sp}] with {', '.join(why)} isn't built")
        if sp not in self.transport or self.recharge is None:
            raise ValueError(f"[salt.{sp}] needs the transport model gwt_{sp} and the recharge link")
        # point source -> its direct users, what they report, and the account of the water they send it today: a
        # return held overnight (a user on an intake or a system) sends yesterday's (return_sent), not today's
        # (a user with returns by destination: the part it sends there, return_to:<route>, and its mass,
        # <species>:kg_to:<route>)
        direct: dict[str, list[tuple[str, set, str, str]]] = {}
        for u, wu in self.users:
            for route in (u.returns, *u.parts.values()):
                k, name = kind(route)
                if k != "swat:point_source":
                    continue
                if u.parts:
                    water, kg = f"user:{u.name}:return_to:{route}", f"user:{u.name}:{{}}:kg_to:{route}"
                else:
                    held = self._scaled_by_delivery(u) and not (kind(u.withdrawal)[0] == "utility"
                                                                and kind(u.returns)[0] == "utility")
                    water, kg = f"user:{u.name}:{'return_sent' if held else 'return'}", f"user:{u.name}:{{}}:kg"
                direct.setdefault(name, []).append((u.name, set(wu.constituents), water, kg))
        # point source -> the water systems whose plants discharge there, with the account of each plant's water
        outfalls: dict[str, list[tuple[str, str]]] = {}
        for chain in getattr(self, "utilities", {}).values():
            for o in chain.outfalls:
                k, name = kind(o.route)
                if k == "swat:point_source":
                    outfalls.setdefault(name, []).append((chain.name, chain.outfall_account(o.route)))
        # septic chloride once (docs/design.md, Mass through the human-system routes, part 3): septic water on a
        # ground: route carries its own; a land source in group septic only what no route carries, and says so
        routed = self._routed_septic()
        land = [x.name for x in cfg.salt[sp].sources if x.group == "septic" and not x.outside_routes]
        if routed and land:
            raise ValueError(f"[salt.{sp}] land source {land[0]} (group septic) and septic water on ground: routes "
                             f"({', '.join(routed[:3])}) would count the same septic {sp} twice: build the land source "
                             "without the routes' customers and say so with outside_routes = true, or drop one")
        saved = None
        if restart:
            with np.load(Path(restart) / f"salt_{sp}.npz") as z:
                saved = {k: z[k] for k in z.files}
        areas = S.hru_areas(swat_dir)
        hru_area = np.array([areas[h] for h in self.sw.names(RC.PERCOLATION)])
        settings = cfg.salt[sp]
        mult = {}  # calibration's multipliers (model salt, target <species>:<group>), over the config's
        for q in self.parameters:
            if q.model == "salt":
                species, _, group = q.target.partition(":")
                if species not in cfg.salt:
                    raise ValueError(f"parameter {q.name}: no [salt.{species}] (target <species>:<group>)")
                if species == sp:
                    mult[group] = q.value
        if mult:
            import dataclasses
            settings.check_groups(mult, f"[salt.{sp}] calibration parameters")
            settings = dataclasses.replace(settings, multipliers={**settings.multipliers, **mult})
        s = SaltBalance(sp, settings, self.sw, swat_dir, self.map, hru_area, cfg.places_of_use, direct,
                        self.gw_soil, saved, start=self.start, days=self.days, system_outfalls=outfalls)
        L, k = self.ledger, f"salt:{sp}:"
        L.pair(k + "land:to_streams", k + "streams:from_land")
        L.pair(k + "streams:losses", k + "aquifer:from_streams")
        L.zero(k + "land:closure_share", atol=1e-9)
        L.zero(k + "streams:closure_share", atol=1e-9)
        L.zero(k + "closure_share", atol=1e-6)
        if self.gw_soil is not None:
            L.pair(k + "soil:sent", k + "soil:mapped")
        self.salt[sp] = s
        return s

    def _irrigation(self, cfg, swat_dir, wells):
        if not self.sw.has(IR.IRRIGATION):
            raise ValueError("[irrigation] reads each HRU's irrigation (land_irrigation_water__volume_flow_rate, "
                             "swatplus-bmi 0.11.0)")
        bad, notes = IR.problems(swat_dir, cfg.irrigation, set(wells))
        if bad:
            raise ValueError("\n- ".join(["irrigation can't be pumped as mapped:"] + bad))
        for n in notes:
            warnings.warn(n, EX.TakeoverNote, stacklevel=3)
        for ws in cfg.irrigation.values():
            for w, _ in ws:
                self.router.check(f"well:{w}")
        used = sorted({w for ws in cfg.irrigation.values() for w, _ in ws})
        self.ledger.pair("irrigation:pumped", [f"irrigation:well:{w}" for w in used])
        names = list(self.sw.names(IR.IRRIGATION))
        self.irrigation = [(names.index(h), ws) for h, ws in cfg.irrigation.items()]
        self._irrigation_rest = np.ones(len(names), bool)
        for i, _ in self.irrigation:
            self._irrigation_rest[i] = False

    def _user_share(self, L, u, share: float) -> float:
        """A user's day scaled by the share of its withdrawal delivered: booked, its return held overnight if it is,
        and the return due returned."""
        use, k = self._uses[u.name], f"user:{u.name}:"
        L.enter(k + "delivered_share", share)
        L.enter(k + "delivered", share * use.withdrawal)
        L.enter(k + "unmet", (1.0 - share) * use.withdrawal)
        L.enter(k + "consumption_met", share * use.consumption)
        L.enter(k + "storage_less_gain_met", share * (use.storage_change - use.gain))
        due = share * use.returned
        L.enter(k + "return_due", due)
        held = self._held.get(u.name)
        if held is not None:
            L.enter(k + "return_held_gain", due - held["vol"])
            L.enter(k + "return_held", due)
            self._held[u.name] = {
                "vol": due, "kg": {c: share * kg for c, kg in use.constituents.items()},
                "heat": None if use.return_temperature is None else due * use.return_temperature,
                # its returns by destination (B1), each at the share, by route
                "parts": {r: {"vol": share * use.parts.get(dest, 0.0),
                              "kg": {c: share * m for c, m in use.part_constituents.get(dest, {}).items()},
                              **({"heat": share * use.part_heat[dest]} if dest in use.part_heat else {})}
                          for dest, r in u.parts.items()}}
            pm = self._points.get(u.name)
            if pm is not None and pm.ground.route is not None:  # each home's septic at the share (B7)
                self._held[u.name]["points"] = (share * np.bincount(
                    pm.ground.idx, weights=use.arrays["ground"], minlength=pm.ground.n)).tolist()
        if self.grid is not None:  # a plant's electricity, fuel and heat scale with its water (grid.py)
            self.grid.share(u.name, share)
        return due

    def _systems_after(self, L):
        """After the models' day: each system's share of production delivered, its users' days at that share (a
        return to a system's sewer joins it), then each system's water by where it went (chain.py)."""
        for chain in self.utilities.values():
            chain.share(L, self.utilities)
        for u, _ in self.users:
            k, name = kind(u.withdrawal)
            if k != "utility":
                continue
            share = self.utilities[name]._day["share"]
            due = self._user_share(L, u, share)
            back, to = kind(u.returns)
            if back == "utility" and u.name not in self._held:
                self.utilities[to].add_return(due, {c: share * kg for c, kg in self._uses[u.name].constituents.items()})
        for chain in self.utilities.values():
            chain.settle(L)
        if self._system_species:
            today = self.start + dt.timedelta(days=self.day)
            for chain in self.utilities.values():
                chain.mass_settle(L, today, self._system_species, self._source_concentrations(chain),
                                  self._system_scale())
            self._set_system_intakes()

    # ---------- the mass through the water systems (chain.py) and into SWAT+'s point sources ----------
    def _systems_mass(self, cfg, swat_dir):
        """At start-up: the species the systems carry, each system's concentrations checked (what Basin Ledger can't
        work out must be stated), their pairs, the users on them taking in their water, and SWAT+'s point source
        loads for the species it carries in its streams."""
        species = list(self.transport)
        points = list(self.sw.names(S.POINT)) if self.sw.has(S.POINT) else []
        routed = self._routed_septic()
        if routed and self.surface and swat_dir is not None:  # SWAT+'s own septic systems carry nitrate and P
            septic = S.septic_land_uses(swat_dir)
            if septic:
                raise ValueError(f"SWAT+'s land uses {septic[:3]} have septic systems (landuse.lum sep), and septic "
                                 f"water reaches the ground on routes ({', '.join(routed[:3])}) carrying "
                                 f"{sorted(self.surface)}: the same septic mass would be counted twice; turn SWAT+'s "
                                 "septic off where the routes carry it, or drop the routes' septic")
        if points:
            self._ps_species = {sp: sm.x for sp, sm in self.surface.items()
                                if self.sw.has(S.point_load(sm.x))}
        for sp in self._ps_species:  # point sources carrying water no one reports and no concentration is stated for
            stated = self.cfg.transport[sp].get("point_sources", {})
            if set(stated) - set(points):
                raise ValueError(f"[transport.{sp}] point_sources names {sorted(set(stated) - set(points))}, which "
                                 "SWAT+ doesn't have")
            silent = sorted({kind(u.returns)[1] for u, wu in self.users if kind(u.returns)[0] == "swat:point_source"
                             and sp not in wu.constituents and kind(u.returns)[1] not in stated})
            if silent:
                warnings.warn(f"[transport.{sp}]: point sources {silent[:5]}{' ...' if len(silent) > 5 else ''} take "
                              f"water from users reporting no {sp}, with no point_sources concentration stated: that "
                              "water carries none into SWAT+ (booked as unstated_m3)", S.StartWarning, stacklevel=3)
        self._fed_mass(species)
        if not self.utilities:
            return
        returning = {kind(r)[1] for u in cfg.users for r in (u.returns, u.sewer_return)
                     if r is not None and kind(r)[0] == "utility"}
        bad = []
        for chain in self.utilities.values():
            derivable = {s.route: self._derivable(s.route, species) for s in chain.sources}
            for m in chain.missing(species, chain.name in returning, derivable):
                bad.append(f"utility {chain.name}: {m}")
        if bad:
            raise ValueError("\n- ".join(["the water systems' mass needs stated concentrations (kg m-3; docs/design.md, "
                                          "Mass through the human-system routes):"] + bad))
        for chain in self.utilities.values():
            chain.declare_mass(self.ledger, species)
        self._system_species = species
        for u, wu in self.users:  # the users on a system take in its water's concentration of the day before
            k, name = kind(u.withdrawal)
            if k != "utility" or getattr(wu, "bmi", None) is None:  # (a replay's recorded user runs no component)
                continue
            takes = set(wu.bmi.get_input_var_names())
            for sp in species:
                var = f"water_user_intake_water_{sp}__mass_concentration"
                if var in takes and var not in (u.inputs or {}):
                    self.system_intakes.append((u.name, wu, var, sp, name))
        self._set_system_intakes()

    def _fed_mass(self, species: list[str]):
        """A user a plant's outfall or another user's return feeds (B2) takes the sender's mass in, at its water's
        concentration of the day, and reports what leaves; its intake's mass pairs with what the sender sent."""
        for u, wu in self.users:
            src_kind, src = kind(u.withdrawal)
            if src_kind not in ("plant", "user") or getattr(wu, "bmi", None) is None:
                continue
            takes = set(wu.bmi.get_input_var_names())
            lacks = [sp for sp in species if INFLOW_CONCENTRATION.format(sp) not in takes or sp not in wu.constituents]
            if lacks:
                who = "plant" if src_kind == "plant" else "sender"
                raise ValueError(f"user {u.name}: {u.withdrawal} feeds it and the run carries {lacks}: its component "
                                 f"must take the {who}'s water's concentration "
                                 "(water_user_inflow_water_<name>__mass_concentration) and report what its returns "
                                 f"carry (water_user_return_water_<name>__mass_flux), or the {who}'s mass would "
                                 "stop at it")
            if src_kind == "user":
                sender = next(w for x, w in self.users if x.name == src)
                silent = [sp for sp in species if sp not in sender.constituents]
                if silent:
                    raise ValueError(f"user {src} returns to user {u.name} reporting no {silent} in its return, and "
                                     "the run carries them: what it sends would carry none")
            self._fed_species[u.name] = list(species)
            k = f"user:{u.name}:"
            for sp in species:
                wu.inputs[INFLOW_CONCENTRATION.format(sp)] = self._by_day(k + f"intake:{sp}")
                self.ledger.pair(f"utility:{src}:{sp}:outfall:kg" if src_kind == "plant"
                                 else f"user:{src}:{sp}:kg_to:user:{u.name}", k + f"intake:{sp}:kg")

    def _routed_septic(self) -> list[str]:
        """The ground: routes carrying septic water: a system's septic classes', and a user's return to the ground."""
        out = [c.septic_to for chain in getattr(self, "utilities", {}).values() for c in chain.customers
               if c.septic > 0]
        out += [r for u in self.cfg.users for r in (u.returns, u.ground_return) if r and kind(r)[0] == "ground"]
        return list(dict.fromkeys(out))

    def _derivable(self, route: str, species: list[str]) -> set[str]:
        """The species whose concentration Basin Ledger works out for a source's water (the rest need one stated)."""
        k, name = kind(route) if not route.startswith("effluent:") else ("effluent", route)
        if k in ("well", "effluent", "utility"):  # a seller's tap (wholesale): its mixed water's
            return set(species)
        if k != "swat:place_of_use":
            return set()
        if name in self.cfg.place_groups:
            raise NotImplementedError(f"{route}: a place over several channels (B14) with transport or salt isn't "
                                      "built (its water's concentration, mixed from its channels')")
        typ, _ = S.place_source(dict(self.cfg.places_of_use).get(name, ""))
        out = set()
        for sp in species:
            tc = self.cfg.transport[sp]
            if sp in self.cfg.salt:
                out.add(sp)  # salt.py's channels and reservoirs
            elif sp in self.surface:
                if typ == "cha" and self.cfg.surface == "swatplus" and \
                        self.sw.has(f"channel_water_{S.word(self.surface[sp].x)}__mass_concentration"):
                    out.add(sp)  # SWAT+'s outflow concentration; a reservoir's isn't readable
            elif isinstance(tc.get("stream"), (int, float)):
                out.add(sp)  # stage 1's stated stream concentration
        return out

    def _route_concentration(self, sp: str, route: str) -> float:
        """A source's water's concentration today, kg m-3 (one Basin Ledger can work out, ``_derivable``)."""
        k, name = kind(route)
        if k == "well":
            return self._well_concentration(sp, name, self.transport[sp].concentration())
        if name in self.cfg.place_groups:
            raise NotImplementedError(f"{route}: a place over several channels (B14) with transport or salt isn't "
                                      "built")
        if sp in self.salt:
            return self.salt[sp].place_concentration(name)
        if sp in self.surface:
            _, ch = S.place_source(dict(self.cfg.places_of_use)[name])
            var = f"channel_water_{S.word(self.surface[sp].x)}__mass_concentration"
            return float(self.sw.get(var)[list(self.sw.names(var)).index(ch)])
        return float(self.cfg.transport[sp]["stream"])

    def _source_concentrations(self, chain) -> dict[str, dict[str, float]]:
        out = {}
        for s in chain.sources:
            out[s.route] = {}
            for sp in self._system_species:
                if sp in s.concentration:
                    c = s.concentration[sp]
                elif s.effluent is not None:
                    c = self.utilities[s.effluent].effluent_concentration(sp)
                elif s.seller is not None:  # the seller's mixed water today (it settles first)
                    c = self.utilities[s.seller].concentration.get(sp, 0.0)
                else:
                    c = self._route_concentration(sp, s.route)
                out[s.route][sp] = c
        return out

    def _system_scale(self) -> dict:
        """Salt's multipliers on the systems' stated concentrations: septic effluent by the septic group, the plants'
        effluent by point_sources."""
        return {sp: {"septic": s.s.multiplier("septic"), "effluent": s.s.multiplier("point_sources")}
                for sp, s in self.salt.items()}

    def _systems_release(self, L, chain, today):
        """A system's plant outflow and ground returns' mass at the day's start: to its outfall (a SWAT+ point source's
        load, salt.py's, or booked as leaving) and to its ground routes."""
        got = chain.mass_release(L, today, self._system_species, self._system_scale())
        for route, by in got["ground"].items():
            if kind(route)[0] != "ground":  # offsite: booked leaving (to_ground:<route>:kg), into no model
                continue
            for sp, m in by.items():
                g = self._ground_kg.setdefault(sp, {})
                g[route] = g.get(route, 0.0) + m
        for o in chain.outfalls:  # each plant's, where its sewer is split across several
            if kind(o.route)[0] == "swat:point_source":
                for sp in self._ps_species:
                    self._point_add(sp, o.route, got["outfalls"][o.route].get(sp, 0.0),
                                    L.today(f"utility:{chain.name}:{chain.outfall_account(o.route)}"))

    def _sites_mass(self):
        """At start-up: what each site's water carries (docs/design.md, A nested site's mass and heat). Its species
        and recharge concentrations name transported species; a site recharging MODFLOW 6 states a concentration for
        every one, since SWMM's infiltration carries none [A]; salt with a site isn't built. A point source taking a
        site's water and a species the site doesn't carry, with no concentration stated, is warned of."""
        bad = []
        for site in self.sites:
            s, where = site.cfg, f"site {site.name}"
            for key, names in (("species", s.species), ("recharge_concentration", s.recharge_concentration)):
                unknown = sorted(set(names) - set(self.transport))
                if unknown:
                    bad.append(f"{where}: {key} names {unknown}, which aren't transported ([transport.<species>])")
            if self.cfg.outputs.get("temperature") and s.temperature is None and any(
                    _to_point_source(r) for r in list(s.outfalls.values()) + [s.flooding or ""]):
                # the reach heat balance takes a point source's heat over all its water: water with none would cool it
                bad.append(f"{where}: stream temperature is an output and its water reaches SWAT+'s point sources; "
                           "SWMM has no water temperature, so state the outfalls' (temperature, C) [A]")
            if not self.transport:
                continue
            if s.springs is not None:
                # the cells' water leaves MODFLOW 6 with its mass, and SWMM's node can take none: epaswmm-bmi sets a
                # node's inflow as water only (docs/design.md, A site's springs, Not built)
                bad.append(f"{where}: springs with [transport] isn't built: the cells' water would leave MODFLOW 6 "
                           "with its mass, and SWMM's node takes the water alone")
            if self.salt:
                bad.append(f"{where}: [salt.{next(iter(self.salt))}] with a [[sites]] SWMM model isn't built")
            if site.map is not None:
                missing = [sp for sp in self.transport if sp not in s.recharge_concentration]
                if missing:
                    bad.append(f"{where}: its infiltration and seepage recharge MODFLOW 6, and SWMM's infiltration "
                               f"carries no pollutant; state recharge_concentration for {missing} (kg m-3) [A]")
            for sp in self._ps_species:
                stated = self.cfg.transport[sp].get("point_sources", {})
                silent = sorted({kind(r)[1] for r in s.outfalls.values() if _to_point_source(r)
                                 and sp not in s.species and kind(r)[1] not in stated})
                if silent:
                    warnings.warn(f"{where}: point sources {silent} take its outfalls' water, which carries no {sp} "
                                  f"(not in its species) and has no [transport.{sp}] point_sources concentration: "
                                  "booked as unstated_m3", S.StartWarning, stacklevel=3)
        if bad:
            raise ValueError("\n- ".join(["the sites' mass:"] + bad))
        for site in self.sites:
            if site.map is not None:
                for sp in self.transport:
                    self._recharge_mass_senders.setdefault(sp, []).append(f"transport:{sp}:site:{site.name}:recharge:sent")

    def _site_point_loads(self, L):
        """The sites' loads on SWAT+'s point sources, before its day: the sites' kg as the day's rate."""
        names = list(self.sw.names(S.POINT))
        for x in sorted({x for _, x in self._site_loads}):
            kg = {p: self._site_point.get(x, {}).get(f"swat:point_source:{p}", 0.0) for p in names}
            self.sw.set(S.point_load(x), np.array([kg[p] / DAY for p in names]))
            for p in names:
                if (p, x) in self._site_loads:
                    a = f"point_source:{p}:{x}:"
                    L.enter(a + "from_sites:kg", kg[p])
                    L.enter(a + "set:kg", kg[p])   # set as kg[p] / DAY, kg s-1 for the day

    def _site_point_received(self, L):
        """What each point source carrying sites' loads carried that day, as SWAT+ read it from its recall record."""
        names = list(self.sw.names(S.POINT))
        for x in sorted({x for _, x in self._site_loads}):
            got = dict(zip(names, self.sw.get(S.point_load(x)) * DAY))
            for (p, x2) in self._site_loads:
                if x2 == x:
                    L.enter(f"point_source:{p}:{x}:received:kg", float(got[p]))

    # each channel's sediment budget, as SWAT+ reports it (swatplus-bmi 0.22.0; docs/design.md, Sediment's ledger)
    SED = "channel_water_sediment__"
    SED_MASS = SED + "mass"                                  # kg, held in the channel
    SED_BED_EROSION = SED + "bed_erosion_mass_flow_rate"     # kg s-1, booked beside
    # (account, variable, sign): in = what entered (inflow, the bank's erosion), out = what left or stayed (the gain in
    # storage, deposition on the floodplain and the bed, outflow, seepage, the outflow share, a groundwater loss: the
    # exchange is reported negative out of the channel, so its loss is the exchange's negative)
    SED_IN = (("in", "channel_entrance_water_x-section_sediment__mass_flow_rate", 1.0),
              ("bank_erosion", SED + "bank_erosion_mass_flow_rate", 1.0))
    SED_OUT = (("floodplain_deposition", SED + "floodplain_deposition_mass_flow_rate", 1.0),
               ("bed_deposition", SED + "bed_deposition_mass_flow_rate", 1.0),
               ("out", "channel_exit_water_x-section_sediment__mass_flow_rate", 1.0),
               ("seepage", SED + "seepage_mass_flow_rate", 1.0),
               ("outflow_taken", SED + "outflow_taken_mass_flow_rate", 1.0),
               ("groundwater_loss", SED + "groundwater_exchange_mass_flow_rate", -1.0))

    def _site_sediment_channels(self) -> list[str]:
        """The channels the sites' sediment (``sed`` or a size class) reaches through their point sources: the
        channels whose sediment budget the ledger books from SWAT+'s day."""
        from .coupling.swmm import SEDIMENT
        dest = dict(self.cfg.point_sources)
        return sorted({dest[p] for p, x in self._site_loads
                       if x in SEDIMENT and p in dest and not dest[p].startswith("res:")})

    def _sediment_setup(self, L):
        """Each channel's sediment budget declared: what entered paired with the gain in storage and what left, every
        day, to SWAT+'s 4-byte reals; the bed's erosion booked beside, as reported (SWAT+ 62.0.1 never adds it to the
        water). The storage the day before: what SWAT+ holds now (its start, or a restart's saved day)."""
        names = [v for _, v, _ in self.SED_IN + self.SED_OUT] + [self.SED_BED_EROSION, self.SED_MASS]
        missing = [v for v in names if not self.sw.has(v)]
        if missing:
            raise ValueError(f"the sites' sediment into SWAT+'s channels {self._sed_channels}: the installed "
                             f"swatplus-bmi offers no {', '.join(missing[:3])}{' ...' if len(missing) > 3 else ''} "
                             "(a channel's sediment budget, swatplus-bmi 0.22.0), which the ledger books it by")
        cha = list(self.sw.names(self.SED_MASS))
        unknown = [c for c in self._sed_channels if c not in cha]
        if unknown:
            raise ValueError(f"point sources drain to channels {unknown}, which SWAT+ doesn't have")
        self._sed_index = np.array([cha.index(c) for c in self._sed_channels])
        self._sed_mass = self.sw.get(self.SED_MASS).astype(np.float64)[self._sed_index]
        for c in self._sed_channels:
            k = f"channel:{c}:sed:"
            L.pair(k + "entered:kg", [k + a + ":kg" for a, _, _ in self.SED_IN])
            L.pair(k + "entered:kg", [k + "storage_change:kg"] + [k + a + ":kg" for a, _, _ in self.SED_OUT],
                   rtol=FLOAT32, bound=k + "precision:kg")

    def _site_sediment_read(self, L):
        """Each channel's sediment budget for the day just done, as SWAT+ reports it (kg s-1 over the day, kg),
        booked, never computed: the storage's change is SWAT+'s storage today less yesterday's."""
        got = {v: self.sw.get(v).astype(np.float64)[self._sed_index]
               for _, v, _ in self.SED_IN + self.SED_OUT}
        bed = self.sw.get(self.SED_BED_EROSION).astype(np.float64)[self._sed_index]
        mass = self.sw.get(self.SED_MASS).astype(np.float64)[self._sed_index]
        for i, c in enumerate(self._sed_channels):
            k = f"channel:{c}:sed:"
            terms = {a: sign * got[v][i] * DAY for a, v, sign in self.SED_IN + self.SED_OUT}
            if not all(np.isfinite(x) for x in terms.values()) or not np.isfinite(mass[i]):
                raise ValueError(f"channel {c}: SWAT+'s sediment budget isn't a number on day {self.day}")
            for a, x in terms.items():
                L.enter(k + a + ":kg", float(x))
            L.enter(k + "entered:kg", float(sum(terms[a] for a, _, _ in self.SED_IN)))
            L.enter(k + "storage:kg", float(mass[i]))
            L.enter(k + "storage_change:kg", float(mass[i] - self._sed_mass[i]))
            L.enter(k + "bed_erosion_reported:kg", float(bed[i] * DAY))   # beside: not in SWAT+'s water
            # SWAT+'s 4-byte reals: the storage's last places, on each side of the change
            L.enter(k + "precision:kg", FLOAT32 * float(abs(mass[i]) + abs(self._sed_mass[i])))
        self._sed_mass = mass

    def _point_add(self, sp: str, route: str, kg: float, m3: float):
        self._point_kg.setdefault(sp, {})[route] = self._point_kg.get(sp, {}).get(route, 0.0) + kg
        self._point_m3.setdefault(sp, {})[route] = self._point_m3.get(sp, {}).get(route, 0.0) + m3

    def _point_source_loads(self, L):
        """SWAT+'s point source loads for the species it carries, before its day: the systems' outfall mass and the
        users' reported mass, and ``[transport.<sp>] point_sources``' stated concentration times the rest of the
        water [A]; water no one reports with none stated carries none (booked, ``unstated_m3``)."""
        names = list(self.sw.names(S.POINT))
        for sp, x in self._ps_species.items():
            stated = self.cfg.transport[sp].get("point_sources", {})
            rate = np.zeros(len(names))
            for i, p in enumerate(names):
                route = f"swat:point_source:{p}"
                if route not in self.router.used or (not self.direct_exchange and p.startswith("gw_")):
                    continue
                water = self.router.req.get(route, 0.0)
                kg = self._point_kg.get(sp, {}).get(route, 0.0)
                rest = water - self._point_m3.get(sp, {}).get(route, 0.0)
                rest = rest if rest > 1e-9 * max(water, 1.0) else 0.0
                if p in stated:
                    kg += stated[p] * rest
                rate[i] = kg / DAY
                k = f"transport:{sp}:point_source:{p}:"
                L.enter(k + "sent", kg)
                L.enter(k + "unstated_m3", 0.0 if p in stated else rest)
            self.sw.set(S.point_load(x), rate)

    def _set_system_intakes(self):
        for user, wu, var, sp, system in self.system_intakes:
            chain = self.utilities[system]
            c = chain.concentration.get(sp, chain.held.get("concentration", {}).get(sp, 0.0))
            wu.inputs[var] = (lambda value: (lambda t: value))(c)
            self.intake[(user, sp)] = c

    # ---------- water onto SWAT+'s fields (route land:) ----------
    def _lands(self, cfg, swat_dir) -> dict:
        """Each [[land]] route's HRUs (their indexes in SWAT+'s hru grid) and weights, checked: swatplus-bmi 0.15.0's
        irrigation applied from outside, HRUs SWAT+ has, none a wetland or paddy (SWAT+ puts their irrigation into
        the ponded water) and none pumped for SWAT+'s own decision tables too ([irrigation])."""
        from .routes import LAND_MASS, LAND_RUNOFF, LAND_SOIL
        if cfg.surface != "swatplus" or not (self.sw.has(LAND_SOIL) and self.sw.has(LAND_RUNOFF)):
            raise ValueError("[[land]] puts water on SWAT+'s fields through swatplus-bmi 0.15.0's irrigation applied "
                             "from outside (land_irrigation_water__infiltration_volume_flow_rate)")
        names = list(self.sw.names(LAND_SOIL))
        ponded = S.ponded_hrus(swat_dir) if swat_dir is not None else set()
        pumped = set(cfg.irrigation or {})
        out, bad = {}, []
        for g in cfg.land:
            rows = []
            for h, w in g.hrus:
                if h not in names:
                    bad.append(f"[[land]] {g.name}: SWAT+ has no HRU {h!r}")
                elif h in ponded:
                    bad.append(f"[[land]] {g.name}: HRU {h} is a wetland or paddy (surf_stor in hru-data.hru); "
                               "SWAT+ puts its irrigation into the ponded water")
                elif h in pumped:
                    bad.append(f"[[land]] {g.name}: HRU {h} is irrigated by SWAT+'s decision tables from wells "
                               "([irrigation]) too; one field's water by one rule")
                else:
                    rows.append((names.index(h), w))
            out[g.name] = (g, rows)
            unknown = sorted(set(g.concentration) - set(cfg.transport))
            if unknown:
                bad.append(f"[[land]] {g.name}: concentration for {unknown}, which aren't transported")
        for sp, sm in self.surface.items():
            if not self.sw.has(LAND_MASS.format(x=S.word(sm.x))):
                bad.append(f"[[land]] carries {sp} through {LAND_MASS.format(x=S.word(sm.x))}, which this "
                           "swatplus-bmi lacks")
        if bad:
            raise ValueError("\n- ".join(["the land routes can't be set as configured:"] + bad))
        self._land_cfg = {g.name: g for g in cfg.land}
        return out

    def _land_users_check(self):
        """What a user's water onto the land carries, per transport species: its component's report, the [[land]]
        entry's stated concentration, or its source's water's (a well's, an intake's, a system's). One with none
        is refused."""
        species = list(self.transport)
        for u, wu in self.users:
            name = self._land_of(u)
            if name is None or not species:
                continue
            derivable = set(species) if kind(u.withdrawal)[0] == "utility" else self._derivable(u.withdrawal, species)
            missing = [sp for sp in species if sp not in wu.constituents
                       and sp not in self._land_cfg[name].concentration and sp not in derivable]
            if missing:
                raise ValueError(f"user {u.name} puts water on land:{name} with no {missing}: its component reports "
                                 f"none, [[land]] {name} states none, and its source's ({u.withdrawal}) isn't known")

    def _land_hold(self, L):
        """At the day's end, each user's water onto the land held overnight carries its withdrawal's whole delivered
        mass (its consumption, the application's loss, is evaporation and carries none) [A]: what its component
        reported, scaled by the share delivered; else the [[land]] entry's stated concentration, or its source's
        water's today, times what was delivered. Read from the day's ledger lines, so a replay holds it alike."""
        x = {sp: t.concentration() for sp, t in self.transport.items()}
        for u, wu in self.users:
            name = self._land_of(u)
            if name is None or not self.transport:
                continue
            k = f"user:{u.name}:"
            share = L.today(k + "delivered_share")
            # a land return (B1) carries its own part: what its component reported in it, or its water at the
            # stated or the source's concentration [A]; a whole return to the land, the withdrawal's delivered mass
            part = self._land_part(u)
            delivered = share * L.today(k + "land_reported") if part else L.today(k + "delivered")
            stated = self._land_cfg[name].concentration
            kg = {}
            for sp in self.transport:
                if sp in wu.constituents:
                    kg[sp] = share * L.today(k + (f"{sp}:kg_reported:land" if part else f"{sp}:kg_reported"))
                    continue
                if sp in stated:
                    c = stated[sp]
                else:
                    supply, src = kind(u.withdrawal)
                    if supply == "utility":
                        c = self.utilities[src].concentration.get(sp, 0.0)
                    elif supply == "well":
                        c = self._well_concentration(sp, src, x[sp])
                    else:
                        c = self._route_concentration(sp, u.withdrawal)
                kg[sp] = c * delivered
                L.enter(k + f"land:{sp}:concentration", c)
            for sp, m in kg.items():
                L.enter(k + f"land:{sp}:kg_held", m)
            self._land_held[u.name] = kg

    def _land_mass_today(self, L):
        """Today's mass onto the fields, by species and land route (what the users held overnight), set in SWAT+ for
        the species it carries (after the water: swatplus-bmi refuses a mass with no water into the soil) and
        handed to salt.py for the salted ones, HRU by HRU by each route's weights."""
        from .routes import LAND_MASS
        for u, _ in self.users:
            name = self._land_of(u)
            if name is not None:
                for sp, m in self._land_held.get(u.name, {}).items():
                    by = self._land_kg.setdefault(sp, {})
                    by[name] = by.get(name, 0.0) + m
        for sp in self.transport:
            by = self._land_kg.get(sp, {})
            for name in self._land_cfg:
                if f"land:{name}" in self.router.used:
                    L.enter(f"transport:{sp}:land:{name}:sent", by.get(name, 0.0))
            if sp in self.surface:
                v = np.zeros(len(self.router.hrus))
                for name, (_, rows) in self.router.lands.items():
                    for i, w in rows:
                        v[i] += by.get(name, 0.0) * w
                self.sw.set(LAND_MASS.format(x=S.word(self.surface[sp].x)), v / DAY)
            if sp in self.salt:
                s = self.salt[sp]
                at = {h: i for i, h in enumerate(s.hrus)}
                v = np.zeros(len(s.hrus))
                for name, g in self._land_cfg.items():
                    for h, w in g.hrus:
                        v[at[h]] += by.get(name, 0.0) * w
                s.irrigation = v

    def _land_mass_read(self, L):
        """After SWAT+'s day: the mass SWAT+ reports went into the fields' top layers, each HRU's shared among the
        routes by what each sent there."""
        from .routes import LAND_MASS
        for sp, sm in self.surface.items():
            got = self.sw.get(LAND_MASS.format(x=S.word(sm.x))) * DAY
            by = self._land_kg.get(sp, {})
            sent = np.zeros(len(got))
            parts = {}
            for name, (_, rows) in self.router.lands.items():
                v = np.zeros(len(got))
                for i, w in rows:
                    v[i] += by.get(name, 0.0) * w
                parts[name] = v
                sent += v
            f = np.divide(got, sent, out=np.zeros_like(got), where=sent > 0)
            for name, v in parts.items():
                if f"land:{name}" in self.router.used:
                    L.enter(f"transport:{sp}:land:{name}:received", float((v * f).sum()))

    def _land_after_modflow(self, L):
        """A user on a well (or a wellfield) putting its water on the land: its day at the share its well delivered,
        held overnight."""
        for u, _ in self.users:
            if self._land_of(u) is not None and kind(u.withdrawal)[0] in ("well", "wellfield"):
                r = f"route:{u.withdrawal}:"
                asked, got = L.today(r + "requested"), L.today(r + "delivered")
                self._user_share(L, u, min(got / asked, 1.0) if asked > 0 else 1.0)

    def _held_returns(self, L, rt, kinds=("swat:place_of_use",)):
        """After SWAT+'s day, each user drawing from a SWAT+ intake: the share of its withdrawal delivered scales its
        day (consumption, gain, storage, return and the return's loads and heat, as a withdrawal limit does), what it
        didn't get is unmet, and its return is held overnight, to leave tomorrow. So no user returns water its intake
        never delivered (the Virginia study's Lake Pelham intake returned 829,326 m3 of the 8,697 it got, Nov 25,
        2026)."""
        for u, _ in self.users:
            if u.name not in self._held or kind(u.withdrawal)[0] not in kinds:
                continue
            r = f"route:{u.withdrawal}:"
            asked, got = L.today(r + "requested"), L.today(r + "delivered")
            self._user_share(L, u, min(got / asked, 1.0) if asked > 0 else 1.0)

    def _native_irrigation(self, cfg, swat_dir):
        """Book SWAT+'s own irrigation from its channels and reservoirs, where the project has any."""
        hrus, objects = IR.native(swat_dir)
        if not hrus:
            return
        if not (self.sw.has(IR.HRU_TAKE) and self.sw.has(IR.CHANNEL_TAKE)):
            msg = (f"{len(hrus)} HRU(s) irrigate from SWAT+'s own channels or reservoirs ({', '.join(hrus[:3])}"
                   f"{', ...' if len(hrus) > 3 else ''}); booking that water needs swatplus-bmi 0.14.0 (its "
                   "irrigation withdrawal reads), which also takes a channel's irrigation out of the channel, as "
                   "SWAT+ 62.0.1 didn't")
            if cfg.outputs.get("balance"):
                raise ValueError(msg + ", so the whole-basin balance can't close without it")
            warnings.warn(msg + "; it isn't booked", S.StartWarning, stacklevel=3)
            return
        self.native_irrigation = IR.NativeIrrigation(self.sw, self.ledger, objects)

    def _lakes(self, cfg, swat_dir, saved):
        if not self.sw.has(LK.VOLUME) or not self.sw.has(LK.GW):
            raise ValueError("[[lakes]] read and set SWAT+'s reservoirs (reservoir_water__volume and its groundwater "
                             "exchange, swatplus-bmi 0.11.0)")
        if self.mf6 is None:
            raise ValueError("[[lakes]] need a [modflow6] model")
        bad = LK.problems(self.mf6, cfg.lakes, list(self.sw.names(LK.VOLUME)), swat_dir)
        if bad:
            raise ValueError("\n- ".join(["the lakes can't be coupled as configured:"] + bad))
        self.lakes = LK.LakeLink(self.mf6, self.sw, cfg.lakes)
        if saved and saved.get("lakes_due"):
            self.lakes.due = dict(saved["lakes_due"])
        for lk in cfg.lakes:
            k = f"lake:{lk.reservoir}:"
            self.ledger.pair(k + "due", [k + "applied", k + "shortfall"], rtol=FLOAT32)
            self.ledger.zero(k + "outlet_flow")  # cut: SWAT+ routes the reservoir's release

    def _lakes_day(self, L):
        """Each lake's day: yesterday's leakage as SWAT+'s reservoir took it, and today's leakage, due tomorrow."""
        form = {lk.reservoir: lk.form for lk in self.cfg.lakes}
        for res, d in self.lakes.after_solve().items():
            k = f"lake:{res}:"
            short = d["due"] - d["applied"] if d["due"] < 0 and d["applied"] > d["due"] else 0.0  # a loss it lacked
            L.enter(k + "due", d["due"])
            L.enter(k + "applied", d["applied"])
            L.enter(k + "shortfall", short)
            L.enter(k + "to_aquifer", d["to_aquifer"])       # today's, out of the lake into MODFLOW 6
            L.enter(k + "outlet_flow", d["outlet_flow"])
            L.enter(k + "stage_m", d["stage"])
            L.enter(k + "volume", d["volume"])
            if form[res] == "active":  # where LAK's stage ended the day; not kept, tomorrow starts from SWAT+'s
                L.enter(k + "mf6_end_stage_m", d["mf6_end_stage"])

    def _irrigate(self, L, rt):
        """The day's irrigation on the mapped HRUs, requested from their wells; the rest stays water from outside,
        but for what SWAT+'s irrigation took from its own channels and reservoirs."""
        v = self.sw.get(IR.IRRIGATION) * DAY
        pumped = 0.0
        for i, ws in self.irrigation:
            for w, share in ws:
                rt.request(f"well:{w}", float(v[i]) * share)
                L.enter(f"irrigation:well:{w}", float(v[i]) * share)
            pumped += float(v[i])
        L.enter("irrigation:pumped", pumped)
        rest = self._irrigation_rest
        if self.native_irrigation is not None:  # what came from SWAT+'s own channels and reservoirs isn't outside
            rest = rest & ~self.native_irrigation.took
        L.enter("irrigation:from_outside", float(v[rest].sum()))

    def _exchange_channels(self, ex) -> list[str]:
        """The channels the exchange's rivers and drains couple, in order; needed before SWAT+ starts."""
        import csv
        out = []
        for spec in [ex.get("map", "")] + ([ex["drains"]["map"]] if ex.get("drains") else []):
            if spec.startswith("all:"):
                out.append(spec[4:])
                continue
            with open(self.cfg.folder / spec, newline="") as f:
                out += [r["object"] for r in csv.DictReader(f)]
        return list(dict.fromkeys(out))

    def _river_objects(self, rv) -> list[str]:
        spec = rv.get("map", "")
        if spec.startswith("all:"):
            return [spec[4:]]
        import csv
        with open(self.cfg.folder / spec, newline="") as f:
            return list(dict.fromkeys(r["object"] for r in csv.DictReader(f)))

    def _rivers_day(self):
        """Set today's river stages (if from NextGen's depth), before the solve, in each model with river cells."""
        rv = self.cfg.rivers
        if self.rivers is None:
            self._build_rivers()
        if rv.get("stage") in ("surface_depth", "nextgen_depth"):
            depth = dict(zip(self.sw.names(S.DEPTH), self.sw.get(S.DEPTH)))  # yesterday's (SWAT+) or today's (replay)
            held, raised = 0, 0.0
            for k, (mf, pkg, cmap, rbot, stage0) in enumerate(self.rivers):
                e = cmap.entry_channel
                stage = stage0.copy()
                for i, c in enumerate(cmap.channels):
                    stage[e == i] = rbot[e == i] + float(rv.get("bed_thickness", 1.0)) + depth[c]
                if self.river_floors is not None:  # the stage no lower than the cell's floor (a surveyed surface)
                    f = self.river_floors[k]
                    up = f["floor"] > stage
                    f["days"] += up
                    f["raise"] += np.where(up, f["floor"] - stage, 0.0)
                    held, raised = held + int(up.sum()), raised + float(np.sum(f["floor"][up] - stage[up]))
                    stage = np.where(up, f["floor"], stage)
                full = mf.get("STAGE", mf.model, pkg.upper()).astype(float)  # at MAXBOUND's length
                full[:len(stage)] = stage
                mf.set_stage(pkg, full)
            if self.river_floors is not None:
                self.ledger.enter("rivers:stage_floor:cells", float(held))      # entries at their floor today
                self.ledger.enter("rivers:stage_floor:raise_m", raised)         # m, summed over them

    def _check_stage_today(self, cfg) -> bool:
        """``[rivers] exchange_in_stage`` ("yesterday", the default, or "today") and ``rating_exponent`` (0 to 1,
        default 0.6 [A]): whether the day's stage carries today's exchange (exchange.depth_today)."""
        rv = cfg.rivers
        which = rv.get("exchange_in_stage", "yesterday")
        if which not in XC.EXCHANGE_IN_STAGE:
            raise ValueError(f"[rivers] exchange_in_stage is one of {XC.EXCHANGE_IN_STAGE}; got {which!r}")
        b = rv.get("rating_exponent", XC.RATING_EXPONENT)
        if isinstance(b, bool) or not isinstance(b, (int, float)) or not 0 < b <= 1:
            raise ValueError(f"[rivers] rating_exponent is a power above 0 and at most 1 (depth ~ flow^b); got {b!r}")
        if which == "yesterday":
            if "rating_exponent" in rv:
                raise ValueError("[rivers] rating_exponent is for exchange_in_stage = \"today\"")
            return False
        if rv.get("stage") != "surface_depth" or cfg.surface != "swatplus":
            raise ValueError("[rivers] exchange_in_stage = \"today\" needs the stage from SWAT+'s depth "
                             "(stage = \"surface_depth\")")
        ex = cfg.exchange or {}
        if not ex or ex.get("package", "riv").lower() != rv.get("package", "riv").lower():
            raise ValueError("[rivers] exchange_in_stage = \"today\": the stage is the exchange's, so [exchange] "
                             "package is [rivers] package")
        if "stage_floor" in rv:
            raise ValueError("[rivers] exchange_in_stage = \"today\" doesn't take a stage_floor (yet)")
        return True

    def _check_timing(self, cfg):
        """``[exchange] timing``: "next_day" (the default: MODFLOW 6's exchange for a day reaches SWAT+ the next) or
        "same_day" (coupling/sameday.py: SWAT+'s day run twice, a probe for MODFLOW 6 and the run's own with MODFLOW
        6's exchange). What the probe can't stand in for is refused here; the rest is checked each day (the land the
        same in both, ProbeDiverged)."""
        from .coupling.sameday import TIMINGS
        which = cfg.exchange.get("timing", "next_day")
        if which not in TIMINGS:
            raise ValueError(f"[exchange] timing is one of {TIMINGS}; got {which!r}")
        if which == "next_day":
            return
        need = "[exchange] timing = \"same_day\""
        if cfg.surface != "swatplus":
            raise ValueError(f"{need} runs SWAT+'s day twice: it needs SWAT+")
        if not S.has_groundwater_exchange():
            raise ValueError(f"{need} sets the channels' exchange directly (swatplus-bmi 0.2.0)")
        if not (cfg.rivers or {}).get("exchange_in_stage") == "today":
            raise ValueError(f"{need} needs [rivers] exchange_in_stage = \"today\": MODFLOW 6's stage is then the "
                             "channel's depth with the day's own exchange, the one the run's SWAT+ takes that day")
        if cfg.mf6_steps != "daily":
            raise ValueError(f"{need} needs MODFLOW 6's day every day ([modflow6] steps = \"daily\")")
        for on, what in ((cfg.kettles, "[kettles] (a share of each channel's outflow)"),
                         (cfg.lakes, "[[lakes]] (a reservoir's lake)"),
                         (cfg.salt, "[salt] (the streams' mass)"),
                         (cfg.transport, "[transport] (the streams' mass)")):
            if on:
                raise ValueError(f"{need} doesn't take {what} (yet): it reads the channels' day before the run's "
                                 "SWAT+ has run it")

    def _check_maps_agree(self):
        """With exchange_in_stage = "today" the exchange's river entries take their stage from their channel's depth:
        the [rivers] map must give each of them the same channel, and no others."""
        _, _, rmap, _, _ = self.rivers[0]
        xmap = self.exchange.map
        n = min(len(rmap.entry_channel), len(xmap.entry_channel))
        r, x = rmap.entry_channel[:n], xmap.entry_channel[:n]
        rn = np.array([rmap.channels[i] if i >= 0 else "" for i in r])
        xn = np.array([xmap.channels[i] if i >= 0 else "" for i in x])
        bad = np.flatnonzero(rn != xn)
        if len(bad):
            k = int(bad[0])
            raise ValueError(f"[rivers] exchange_in_stage = \"today\": the [rivers] map and the [exchange] map differ "
                             f"at {len(bad)} river entries (entry {k + 1}: {rn[k] or 'none'!r} and "
                             f"{xn[k] or 'none'!r}); the stage is the exchange's channel's")

    def _check_stage_floor(self, rv):
        """``[rivers] stage_floor``: a column of the rivers' map, each row's floor under the day's stage (m, the
        model's datum; blank: none). Only for a stage set each day from the surface model's depth."""
        col = rv["stage_floor"]
        if not isinstance(col, str) or not col:
            raise ValueError(f"[rivers] stage_floor names a column of the rivers' map; got {col!r}")
        if rv.get("stage") not in ("surface_depth", "nextgen_depth"):
            raise ValueError("[rivers] stage_floor is a floor under the stage set each day from the surface model's "
                             "depth (stage = surface_depth); a fixed stage is MODFLOW 6's input")
        spec = rv.get("map", "")
        if spec.startswith("all:"):
            raise ValueError(f"[rivers] stage_floor is a column of the rivers' map, cell by cell; map = {spec!r} "
                             "has none")
        import csv
        with open(self.cfg.folder / spec, newline="") as f:
            head = csv.DictReader(f).fieldnames or []
        if col not in head:
            raise ValueError(f"[rivers] stage_floor: the map {spec} has no column {col!r} (its columns: {head})")

    def _stage_floors(self, v, pkg: str, several: bool) -> np.ndarray:
        """Each of a river package's entries' floor (m), from the map's ``stage_floor`` column; -inf where a row
        gives none, or no row names the entry."""
        import csv

        from .mapping import cell_node
        rv = self.cfg.rivers
        spec, col = rv["map"], rv["stage_floor"]
        nodes = v.package_nodes(pkg)
        floor = np.full(len(nodes), -np.inf)
        with open(self.cfg.folder / spec, newline="") as f:
            for r in csv.DictReader(f):
                if several and ((r.get("model") or "").strip() or self.mf6.model).upper() != v.model.upper():
                    continue
                x = (r.get(col) or "").strip()
                if not x:
                    continue
                try:
                    value = float(x)
                except ValueError:
                    raise ValueError(f"[rivers] stage_floor: {spec}'s {col} {x!r} isn't a number (m)") from None
                if not math.isfinite(value):
                    raise ValueError(f"[rivers] stage_floor: {spec}'s {col} {x!r} isn't a finite number (m)")
                floor[nodes == cell_node(r, v.node, spec)] = value
        return floor

    def _build_rivers(self):
        """The river cells by flowpath, once MODFLOW 6 has read its first day: with several models coupled, each
        model's river package that the map's rows name (a row's model column, or the first's), its cells mapped
        there."""
        rv = self.cfg.rivers
        pkg = rv.get("package", "riv")
        several = isinstance(self.mf6, Models)
        views = [v for v in self._views() if v.has_package(pkg)] if several else [self.mf6]
        if not views:
            raise ValueError(f"[rivers]: no coupled model has a package {pkg!r}")
        self.rivers = []
        for v in views:
            if package_type(v, pkg) != "riv":
                raise ValueError(f"[rivers] sets a river (RIV) package's stage; {pkg!r} is "
                                 f"{package_type(v, pkg).upper()}")
            cmap = ChannelMap.from_spec(rv.get("map", ""), self.cfg.folder, v, pkg, self.sw.names(S.QOUT),
                                        first_model=self.mf6.model if several else None)
            if several and not (cmap.entry_channel >= 0).any():
                continue  # the map has no rows in this model
            # each entry's (MODFLOW 6 keeps the arrays at the package's MAXBOUND, which may be more than its entries)
            self.rivers.append((v, pkg, cmap, v.entry_values("RBOT", pkg), v.entry_values("STAGE", pkg)))
        if not self.rivers:
            raise ValueError(f"[rivers]: the map has no rows in a coupled model with a package {pkg!r}")
        if "stage_floor" in rv:
            self.river_floors = []
            for v, p, cmap, rbot, _ in self.rivers:
                floor = self._stage_floors(v, p, several)
                floor[cmap.entry_channel < 0] = -np.inf  # an entry no channel sets keeps its own stage
                self.river_floors.append({"floor": floor, "days": np.zeros(len(floor), dtype=int),
                                          "raise": np.zeros(len(floor))})
            n = sum(int(np.isfinite(f["floor"]).sum()) for f in self.river_floors)
            above = sum(int((f["floor"] > rb + float(rv.get("bed_thickness", 1.0))).sum())
                        for f, (_, _, _, rb, _) in zip(self.river_floors, self.rivers))
            warnings.warn(f"{pkg}: [rivers] stage_floor holds the stage of {n} river cells at or above their floor "
                          f"({above} of them above the bed's top, where a shallow channel puts the stage below it); "
                          "the ledger counts them each day (rivers:stage_floor:*), outputs/stage_floor.csv cell by "
                          "cell", EX.TakeoverNote, stacklevel=3)

    def _rivers_out(self):
        base: dict[str, float] = {}
        for mf, pkg, cmap, _, _ in self.rivers:
            q = mf.simvals(pkg)  # m3 d-1, positive into the aquifer
            for i, c in enumerate(cmap.channels):
                base[c] = base.get(c, 0.0) - float(q[cmap.entry_channel == i].sum())
        for c, v in base.items():
            self.series[f"baseflow:{c}"].append(v / DAY)

    def _hourly(self, place: str):
        """A ``[forcing]`` place's hourly table, read once (forcing.py)."""
        from .forcing import Hourly
        cache = self.__dict__.setdefault("_hourly_tables", {})
        if place not in cache:
            if place not in self.cfg.forcing:
                raise KeyError(f"no [forcing] place {place!r}")
            cache[place] = Hourly(self.cfg.forcing[place])
        return cache[place]

    def _forcing(self, u: C.UserConfig, comp) -> dict:
        """Hourly weather inputs for a user, from its forcing source, for the inputs its component takes, and its
        constant inputs."""
        takes = set(comp.get_input_var_names())
        out = {}
        if u.forcing and "source" in u.forcing:
            start = dt.datetime.combine(self.start, dt.time())
            src = u.forcing.get("source")
            if src == "nextgen" and self.cfg.surface == "nextgen":
                from .forcing import nextgen_inputs
                series = nextgen_inputs(self.cfg.nextgen_run, u.forcing["catchment"], start, self.cfg.utc_offset)
            elif src == "swatplus" and self.cfg.surface == "swatplus":
                from .forcing import swatplus_inputs
                if self.cfg.utc_offset is None:
                    raise ValueError(f"user {u.name}: hourly weather from SWAT+'s days needs [run] utc_offset, the hours "
                                     "from UTC of the days its weather files keep (the calibration observations' days), "
                                     "to place the hours on the sun's clock")
                series = swatplus_inputs(self.folder / "swatplus", u.forcing["station"], start, self.cfg.utc_offset,
                                         self.weather)
            elif src == "forcing" and self.cfg.surface is None:
                from .forcing import HUMIDITY, TEMPERATURE, hourly_inputs
                table = self._hourly(u.forcing["place"])
                series = hourly_inputs(table, start)
                # a weather input the component takes and the place doesn't have would run on the component's own
                # default, silently; a constant in the user's inputs is a stated choice
                for name, column in ((TEMPERATURE, "temperature"), (HUMIDITY, "humidity")):
                    if name in takes and name not in series and name not in (u.inputs or {}):
                        raise ValueError(f"user {u.name}: {u.component} takes {column}, and [forcing] place "
                                         f"{u.forcing['place']!r} ({table.path.name}) has no {column} column; add "
                                         f"it, or give a constant in the user's inputs ({name})")
            else:
                raise NotImplementedError(f"user {u.name}: forcing from {src!r} with "
                                          f"{f'a {self.cfg.surface}' if self.cfg.surface else 'no'} surface model "
                                          "(nextgen with NextGen, swatplus with SWAT+, a [forcing] place with neither)")
            if self._daily_step(comp):  # the day's means, and its maximum and minimum temperature (forcing.daily)
                from .forcing import daily
                series = daily(series, takes)
            out.update({k: v for k, v in series.items() if k in takes})
        if u.forcing and "reference_et" in u.forcing:  # a daily series the study states: its pack's gridMET ETo
            out[REFERENCE_ET] = self._reference_et(u, takes)
        for k, v in (u.inputs or {}).items():
            if k not in takes:
                raise KeyError(f"user {u.name}: {k!r} is not an input of {u.component}")
            out[k] = (lambda value: (lambda t: value))(float(v))
        return out

    def _system_component(self, chain, L):
        """A system's demand from a component (chain.py; design 0028, B3): its component started as a user's, with its
        weather, constant inputs, the in-record users' water and the day's restriction, and the volumes the chain
        reads tracked. Refused: a component with no classes, transport (its mass isn't built), and in-record users
        for a component that takes none."""
        from .chain import (CLASS_UNMET, CLASS_VOLUME, COMPONENT_CLASSES, CUSTOMER_IN, CUSTOMER_OUT, DAY_RATIO,
                            DESTINATIONS, LOSS, RESTRICTION, RETURN_TO, UNMET)
        from . import units as U
        spec, name = chain.component, chain.name
        if self.cfg.transport:
            raise NotImplementedError(f"utility {name}: a system's component with transport isn't built (its returns' "
                                      "mass by destination)")
        from .calibration import calibrated_config
        config = calibrated_config(self._user_params.get(f"utility:{name}"), spec.get("config"),
                                   self.folder / "utilities" / name, f"utility {name}")
        u = C.UserConfig(name=f"utility:{name}", component=spec["component"], config=config,
                         withdrawal=None, returns="", variables=dict(spec.get("variables", {})),
                         forcing=C._user_forcing(self.cfg.path, self.cfg.path.parent,
                                                 {"name": name, "forcing": spec.get("forcing")}),
                         inputs=dict(spec.get("inputs", {})))
        u = dataclasses.replace(u, config=self._constrained_config(u, u.config))  # its standalone pass first (B20)
        comp = load_component(u.component)
        wu = WaterUser(u.name, comp, str(u.config) if u.config else None, variables=u.variables or None)
        wu.inputs = self._forcing(u, comp)
        outs, ins = set(comp.get_output_var_names()), set(comp.get_input_var_names())
        chain.component_classes = [c for c in COMPONENT_CLASSES if CLASS_VOLUME.format(c) in outs]
        if not chain.component_classes:
            raise ValueError(f"utility {name}: {u.component} reports none of the classes "
                             f"({', '.join(CLASS_VOLUME.format(c) for c in COMPONENT_CLASSES)})")
        names = {c: CLASS_VOLUME.format(c) for c in chain.component_classes}
        names.update({f"unmet:{c}": CLASS_UNMET.format(c) for c in chain.component_classes
                      if CLASS_UNMET.format(c) in outs})
        names.update({"unmet:": UNMET, "loss": LOSS, **{d: RETURN_TO.format(d) for d in DESTINATIONS}})
        names.update({f"customers:{c}": CUSTOMER_IN.format(c) for c in CUSTOMER_OUT})
        integrals = {}
        for key, v in names.items():
            if v in outs:
                integrals[key] = (v, U.factor(U.VOLUME_FLUX, comp.get_var_units(v), v))
        wu.track(integrals=integrals)
        if DAY_RATIO in outs:
            wu.report["day_over_mean_ratio"] = (DAY_RATIO, "mean")
        k = f"utility:{name}:"
        rec = spec.get("customers_in_record", False)
        if rec:
            lacks = [CUSTOMER_IN.format(x) for x in ("withdrawal", "return") if CUSTOMER_IN.format(x) not in ins]
            if lacks:
                raise ValueError(f"utility {name}: customers_in_record, and {u.component} takes no {lacks}")
            on_tap = [x.name for x in self.cfg.users if kind(x.withdrawal or "")[0] == "utility"
                      and kind(x.withdrawal)[1] == name]
            if rec is not True:
                off = sorted(set(rec) - set(on_tap))
                if off:
                    raise ValueError(f"utility {name}: customers_in_record names {off}, not users on its tap")
            chain.in_record = on_tap if rec is True else list(rec)
            for x in ("withdrawal", "return"):
                wu.inputs[CUSTOMER_IN.format(x)] = self._by_day(k + f"in_record:{x}", 1.0 / DAY)
        else:
            chain.in_record = []
        if RESTRICTION in ins and RESTRICTION not in u.inputs:
            wu.inputs[RESTRICTION] = self._by_day(k + "component:restriction")
        self.system_components[name] = wu

    def _system_components_day(self, L, d: int, controls: dict):
        """Each system's component through the day, before the systems plan (B3): the in-record users' water of the
        day and the restriction's cut set, then its day handed to the chain."""
        from .chain import CUSTOMER_OUT, DESTINATIONS
        for name, wu in self.system_components.items():
            chain, k = self.utilities[name], f"utility:{name}:"
            if chain.in_record:
                w = sum(self._uses[n].withdrawal for n in chain.in_record if n in self._uses)
                r = sum(self._uses[u.name].returned for u, _ in self.users
                        if u.name in chain.in_record and u.returns == f"utility:{name}" and u.name in self._uses)
                L.enter(k + "in_record:withdrawal", w)
                L.enter(k + "in_record:return", r)
            if name in self._restricted_components:
                L.enter(k + "component:restriction", controls.get(f"utility:{name}", {}).get("cut:outdoor", 0.0))
            use = wu.advance_day(d)
            i = use.integrals
            chain.component_day(L, {
                "withdrawal": use.withdrawal, "gain": use.gain, "storage_change": use.storage_change,
                "consumption": use.consumption, "return": use.returned, "loss": i.get("loss", 0.0),
                **{dest: i.get(dest, 0.0) for dest in DESTINATIONS},
                "classes": {c: i[c] for c in chain.component_classes},
                "unmet": {key[6:]: v for key, v in i.items() if key.startswith("unmet:")},
                "customers": {c: i[f"customers:{c}"] for c in CUSTOMER_OUT if f"customers:{c}" in i},
                "means": dict(use.reported)})

    @staticmethod
    def _daily_step(comp) -> bool:
        """A component whose time step is a day or more: it takes the day's weather, not its first hour's."""
        from .units import time_factor
        return comp.get_time_step() * time_factor(comp.get_time_units()) >= DAY - 1e-6

    def _reference_et(self, u: C.UserConfig, takes: set):
        """A user's reference ET (forcing.reference_et), refused where its component doesn't take it, where a constant
        input gives it too, and beside a scenario's change to the weather SWAT+ makes its PET from (the file's
        wouldn't change with it: users and the land would see two atmospheres)."""
        from .forcing import reference_et
        r = u.forcing["reference_et"]
        if REFERENCE_ET not in takes:
            raise ValueError(f"user {u.name}: reference_et is given, and {u.component} takes no reference ET "
                             f"({REFERENCE_ET})")
        if REFERENCE_ET in (u.inputs or {}):
            raise ValueError(f"user {u.name}: reference ET given twice, as reference_et and a constant input")
        changed = sorted(set((self.cfg.weather or {}).get("change", {})) & {"temperature", "solar", "humidity", "wind"})
        if changed:
            raise ValueError(f"user {u.name}: reference ET from {r['file'].name} beside [weather.change] {changed}: "
                             "the file's ET wouldn't change with the scenario's weather; give the scenario's own "
                             "reference ET, or let the component estimate it from the weather")
        return reference_et(r["file"], r["column"], dt.datetime.combine(self.start, dt.time()), self.days)

    @staticmethod
    def _map_cells(cfg: C.ExampleConfig, maps: list[str] | None = None) -> dict[str, list[tuple[int, ...]]]:
        """The recharge map's cells (or each of ``maps``'), 0-based, in the grid's form, by model (a row's ``model``,
        or the first), for a recharge package Basin Ledger adds."""
        import csv
        maps = [cfg.recharge_map] if maps is None else maps
        if not maps or any(m.startswith("all:") or not m for m in maps):
            raise ValueError("[recharge] add = true needs a map of cells (a CSV), not \"all:\"")
        coupled = [m.lower() for m in (cfg.mf6_models or [cfg.mf6_model])]
        out: dict[str, list[tuple[int, ...]]] = {}
        for rows in maps:
            with open(cfg.folder / rows, newline="") as f:
                for r in csv.DictReader(f):
                    model = ((r.get("model") or "").strip() or coupled[0]).lower()
                    if model not in coupled:
                        raise ValueError(f"{rows}: a row of model {model!r}, which isn't coupled")
                    if (r.get("row") or "").strip():
                        cell = (int(r["layer"]), int(r["row"]), int(r["col"]))
                    elif (r.get("icell2d") or "").strip():
                        cell = (int(r["layer"]), int(r["icell2d"]))
                    else:
                        raise ValueError(f"{rows}: [recharge] add = true needs cells, not nodes")
                    out.setdefault(model, []).append(cell)  # add_recharge keeps each cell once
        return out

    def _piece_package(self, cfg: C.ExampleConfig, ws: Path) -> str:
        """``drains = "piece"``: the run's copy of the soil package with one drain per profile bottom in each cell
        (``gwsoil.write_piece_package``), from the recharge map, each row's land surface and SWAT+'s profiles, before
        MODFLOW 6 starts (docs/design.md, A soil drain per HRU piece). Returns the start-up's note."""
        import csv
        gs = cfg.groundwater_to_soil
        path = cfg.folder / cfg.recharge_map
        with open(path, newline="") as f:
            head = next(csv.reader(f), None) or []
        if "node" in head or "model" in head:
            raise ValueError(f'[groundwater_to_soil] drains = "piece" needs the recharge map\'s cells in the grid\'s '
                             f"form (layer, row, col or layer, icell2d), not nodes, in one model ({cfg.recharge_map})")
        if not G.is_per_row(gs["land_surface"]):
            raise ValueError('[groundwater_to_soil] drains = "piece" needs a land_surface file per map row (an object '
                             "column, the recharge map's rows in its order)")
        cells: dict[tuple[int, ...], int] = {}

        def label(*cell, model=None):  # each distinct cell a number in the map's order, before MODFLOW 6 has nodes
            return cells.setdefault(tuple(cell), len(cells))
        objects = self.sw.names(RC.SOURCES["hru"])
        amap = AreaMap.from_csv(path, objects, label)
        land = G.read_row_land(gs["land_surface"], amap, label)
        drains = G.PieceDrains(amap.node, amap.obj, amap.area, land, G.hru_profile_depths(self.sw, objects),
                               len(cells))
        of = list(cells)
        return G.write_piece_package(ws, cfg.mf6_model, gs["package"], [of[i] for i in amap.node], drains)

    def _area_map(self, spec: str, aquifers: list[str]) -> AreaMap:
        if spec.startswith("all:"):
            nodes = self.mf6.package_nodes(self.cfg.recharge_package)
            return AreaMap.all_cells(aquifers, spec[4:], nodes, self.mf6.cell_area)
        return AreaMap.from_csv(self.cfg.folder / spec, aquifers, self.mf6.node)

    def _transport_models(self, cfg: C.ExampleConfig) -> dict:
        """The configured species' transport models, and a check that the simulation has no others: a transport
        model the driver doesn't know would be solved with its files' concentrations and its mass left out."""
        from .coupling.transport import Transport
        names = set(self.mf6.api.get_input_var_names()) | set(self.mf6.api.get_output_var_names())
        found = {n.split("/")[0] for n in names if n.endswith("/SSM/IAUXPAK")}
        out = {sp: Transport(self.mf6, sp, t.get("model")) for sp, t in cfg.transport.items()}
        extra = found - {t.model for t in out.values()}
        if extra:
            raise ValueError(f"MODFLOW 6 has transport models with no [transport] section: {sorted(extra)}")
        return out

    def _surface_mass(self, cfg, sp, saved):
        """A species SWAT+ carries: its links' mass through swatplus-bmi (coupling/surface_mass.py)."""
        from .coupling.surface_mass import SurfaceMass
        t = cfg.transport[sp]
        if self.recharge is None and t["recharge"] == "swatplus":
            raise ValueError(f"[transport.{sp}] recharge = \"swatplus\" needs the [recharge] link")
        if t.get("stream") == "swatplus" and not self.direct_exchange:
            raise ValueError(f"[transport.{sp}] stream = \"swatplus\" sets the gain's mass with the gain "
                             "(swatplus-bmi 0.2.0's direct exchange)")
        sm = SurfaceMass(self.sw, self.transport[sp], t["surface"], recharge=t["recharge"] == "swatplus",
                         stream=t.get("stream") == "swatplus", soil=self.gw_soil is not None,
                         source=cfg.recharge_source,
                         source_area=self.recharge.source_area if self.recharge is not None else None)
        if saved and saved.get("surface_mass", {}).get(sp):
            sm.load(saved["surface_mass"][sp])
        self.surface[sp] = sm
        if t.get("sources"):  # land sources into the recharge, HRU by HRU (surface_mass.LandSources)
            from .coupling.surface_mass import LandSources
            from .salt import _hru_data
            mult = dict(t.get("multipliers", {}))
            groups = {x.group for x in t["sources"]}
            for q in self.parameters:  # calibration's (model transport, target <species>:<group>), over the config's
                if q.model == "transport":
                    species, _, group = q.target.partition(":")
                    if species not in cfg.transport or not cfg.transport[species].get("sources"):
                        raise ValueError(f"parameter {q.name}: no [transport.{species}] sources (target "
                                         "<species>:<group>)")
                    if species == sp:
                        if group not in groups:
                            raise ValueError(f"parameter {q.name}: [transport.{sp}] has no source group {group!r} "
                                             f"(groups: {sorted(groups)})")
                        mult[group] = q.value
            hrus = list(self.recharge.map.objects)
            landuse = _hru_data(self.folder / "swatplus", hrus)["landuse"]
            ls_saved = (saved or {}).get("land_sources", {}).get(sp)
            self.land_sources[sp] = LandSources(sp, t["sources"], mult, hrus, self.recharge.source_area, landuse,
                                                self.start, self.days, ls_saved)

    def _set_intakes(self):
        """Each intake user's concentration for the coming day: the aquifer's at its well now (over several cells,
        each cell's by what it gave on the day just solved; by the route's weights before any)."""
        self.intake = {}
        x = {sp: t.concentration() for sp, t in self.transport.items()}
        for user, wu, var, sp, well in self.intakes:
            pm = self._points.get(user)
            c = x[sp][pm.nodes].copy() if pm is not None else self._well_concentration(sp, well, x[sp])
            wu.inputs[var] = (lambda value: (lambda t: value))(c)
            self.intake[(user, sp)] = c

    def _well_concentration(self, sp: str, well: str, x: np.ndarray) -> float:
        """A well's water's concentration, kg m-3: its cell's; over several cells, what they gave on the day just
        solved over its water, or before any, the cells' by the route's weights."""
        got = self._well_c.get(sp, {}).get(well)
        if got is not None:
            return got
        subs = self.router.groups.get(f"well:{well}")
        if subs:
            return float(sum(w * x[self.router.wells[s.split(":", 1)[1]][1]] for s, w in subs))
        return float(x[self.router.wells[well][1]])

    def _build_mass_links(self):
        """The transport's links, once MODFLOW 6 has read its first day: recharge, the wells and the streams."""
        rp = self.cfg.recharge_package
        # the users' wells and the returns to the ground, an entry per cell (<name>#1, #2, ... over several)
        wells = {n: (pkg, self.mf6.entry(pkg, node)) for n, (pkg, node) in self.router.wells.items()}
        grounds = {n: (pkg, self.mf6.entry(pkg, node)) for n, (pkg, node) in self.router.grounds.items()}
        for sp, t in self.transport.items():
            for pkg in sorted({p for p, _ in grounds.values()}):
                if not t.takes_inflow(pkg):
                    raise ValueError(f"{t.model.lower()}: the returns to the ground's package {pkg!r} isn't an AUX "
                                     f"source in SSM, so their water would carry no {sp} ([[ground]] add = false: "
                                     "list it in add_transport's sources)")
        self._ground_links = grounds
        streams = []
        if self.exchange is not None:
            streams.append((self.exchange.package, self.exchange.map.entry_channel, self.exchange.map.channels))
            if self.exchange.drains is not None:
                dp, dmap = self.exchange.drains
                streams.append((dp, dmap.entry_channel, dmap.channels))
        if self.exchange is not None and self.exchange.kind == "sfr":
            raise NotImplementedError("transport with an SFR exchange needs MODFLOW 6's SFT package for the "
                                      "streams' concentrations; not built")
        if self.exchange is not None and self.exchange.lakes is not None:
            stated = [sp for sp in self.transport if sp not in self.salt and not self._stream_side(sp)]
            if stated:
                raise NotImplementedError("transport with [exchange] lakes needs the lakes' own concentrations for "
                                          f"what they lose to the aquifer; not built for a stated stream concentration "
                                          f"({stated}). With stream = \"swatplus\" or [salt] a lake's loss takes its "
                                          "outlet channel's mass, as its water is its outlet channel's")
            # with the stream side or [salt], a lake at a fixed stage is its outlet channel's, as its water is: its
            # gains carry the cells' concentrations into the channel, its losses the channel's mass back
            lp, lmap = self.exchange.lakes
            streams.append((lp, lmap.entry_channel, lmap.channels))
        # the packages whose entries lose stream water to the aquifer: the rivers' and the lakes' (drains only gain)
        self._loss_packages = [x for x in streams if self.exchange is None or self.exchange.drains is None
                               or x[0] != self.exchange.drains[0]]
        for sp, t in self.transport.items():
            if not t.takes_inflow(rp):
                raise ValueError(f"{t.model.lower()}: the recharge package {rp!r} isn't an AUX source in SSM "
                                 "(add_transport's sources)")
            if sp in self.salt:  # the losses' mass goes by a source the next day (salt.py)
                self._salt_sources(sp, t)
                continue
            if self.exchange is not None and not t.takes_inflow(self.exchange.package):
                raise ValueError(f"{t.model.lower()}: the coupled river package {self.exchange.package!r} isn't an "
                                 "AUX source in SSM, so its losses would carry nothing")
            if self._stream_side(sp):
                missing = [p for p, _, _ in streams if not t.has_stream_mass(p)]
                if missing:
                    raise ValueError(f"{t.model.lower()}: stream = \"swatplus\" puts a loss's mass back through a "
                                     f"mass source on the coupled packages' cells; {missing} have none "
                                     "(add_transport's stream_mass)")
        self._mass_links = (rp, wells, streams)
        L = self.ledger
        for sp in self.transport:
            for g in self.cfg.ground:
                if f"ground:{g.name}" in self.router.used:
                    k = f"transport:{sp}:ground:{g.name}:"
                    L.pair(k + "due", [k + "sent", k + "no_water"])
                    L.pair(k + "sent", k + "received", bound=k + "precision")
        channels = self.exchange.map.channels if self.exchange is not None else []
        if self.exchange is not None and self.exchange.drains is not None:
            channels = list(dict.fromkeys(channels + self.exchange.drains[1].channels))
        for sp in self.transport:
            k = f"transport:{sp}:"
            # what the transport model took is what the surface model sent and each site sent; with UZF and the
            # delay, the surface model's through UZT and the store first, as its water went
            senders = [k + "recharge:sent"]
            rc = self.recharge
            if isinstance(rc, RC.RechargeLink) and rc.uzf is not None:
                L.pair(k + "recharge:sent", [k + "recharge:to_uzt", k + "recharge:to_rch"])
                L.pair(k + "recharge:to_uzt", k + "uzt:applied")
                L.pair(k + "uzt:applied", [k + "uzt:to_water_table", k + "uzt:storage_change", k + "uzt:rejected"],
                       rtol=0.0, bound=k + "uzt:closure_bound")
                senders = [k + "recharge:to_rch"]
            if isinstance(rc, RC.RechargeLink) and rc.delay is not None:
                L.pair(senders[0], [k + "recharge:delay:released", k + "recharge:delay:store_change"])
                senders = [k + "recharge:delay:released"]
            if isinstance(rc, RC.RechargeLink) and rc.uzf is not None:
                senders.append(k + "uzt:to_water_table")
            L.pair(k + "recharge:received", senders + getattr(self, "_recharge_mass_senders", {}).get(sp, []),
                   bound=k + "recharge:record_precision")
            if sp in self.surface and self.surface[sp].recharge and sp in self.land_sources:
                # SWAT+'s leached mass and the land sources' (surface_mass.LandSources), sent together
                L.pair(k + "recharge:due", [k + "recharge:made", k + "land:to_recharge"])
                L.pair(k + "recharge:due", [k + "recharge:sent", k + "recharge:no_water"])
                L.pair(k + "land:sources", [k + "land:to_recharge", k + "land:held_change"])
            elif sp in self.surface and self.surface[sp].recharge:
                L.pair(k + "recharge:made", [k + "recharge:sent", k + "recharge:no_water"])
            if sp in self.surface and self.surface[sp].recharge:
                if self.surface[sp].x == "no3" and self.cfg.recharge_source == "hru" and \
                        self.sw.has("soil_water_sat-zone_top_nitrate-as-nitrogen__recharge_mass_flow_rate"):
                    # SWAT+'s own aquifer recharge mass, the same leached nitrate summed by aquifer (hru_hyds.f90)
                    L.pair(k + "recharge:made", k + "recharge:swat_aquifers", rtol=RC.AQUIFER_RTOL,
                           bound=k + "recharge:precision")
            for c in channels:
                if self._stream_side(sp):
                    L.pair(k + f"stream:{c}:due", [k + f"stream:{c}:in_swat", k + f"stream:{c}:returned"])
                    L.pair(k + f"stream:{c}:returned", k + f"stream:{c}:returned_received")
                else:
                    L.pair(k + f"stream:{c}:leakage_sent", k + f"stream:{c}:leakage_received")
            if self.gw_soil is not None:
                if sp in self.surface:
                    L.pair(k + "gw_soil:sent", k + "gw_soil:split")
                    L.pair(k + "gw_soil:due", k + "gw_soil:received", rtol=FLOAT32)
            L.zero(k + "closure_share", atol=1e-6)
        if self.exchange is not None and any(sm.stream for sm in self.surface.values()):
            # SWAT+'s aquifers pass recharge through, and with it their nitrate and soluble P: none of it leaves
            # them (aquifer_pass_through; their soluble P outflow is recharge water x sol_p, set to zero)
            for x in ("no3", "solp"):
                L.zero(f"swatplus:aquifer_{x}_outflow", atol=1e-9)

    def _stream_side(self, sp) -> bool:
        return sp in self.surface and self.surface[sp].stream

    def _transport_day(self, L):
        """The day's inflow concentrations and mass sources, after MODFLOW 6 prepares the day and the recharge is set:
        the recharge's (stated [A], or SWAT+'s leached mass over the water, cell by cell), the coupled rivers' losses'
        (stated [A], or none: with the stream side, a loss's mass comes the next day, as SWAT+ gave it, through the
        mass sources on its cells, with what SWAT+ didn't keep of the aquifer's discharge). The couplings are found on
        the first day, once the packages have their entries."""
        if not hasattr(self, "_mass_links"):
            self._build_mass_links()
        rp, _, streams = self._mass_links
        self._recharge_mass = {}
        for sp, t in self.transport.items():
            self._ground_inflows(L, sp, t)
            if sp in self.salt:  # from the land and the streams today (salt.py)
                self._salt_inflows(sp, t, rp, streams)
                continue
            k = f"transport:{sp}:"
            tc = self.cfg.transport[sp]
            sm = self.surface.get(sp)
            site_m3, site_kg = self._sites_recharge_mass(L, sp)
            if tc["recharge"] == "swatplus":
                land = None
                ls = self.land_sources.get(sp)
                if ls is not None:  # held below the roots until the HRU recharges, then with its water
                    added, land, change = ls.day(self.start + dt.timedelta(days=self.day), self.recharge.rate > 0)
                    for name, kg in added.items():
                        L.enter(k + f"land:source:{name}", kg)
                    L.enter(k + "land:sources", sum(added.values()))
                    L.enter(k + "land:to_recharge", float(land.sum()))
                    L.enter(k + "land:held_change", change)
                    L.enter(k + "land:held", float(ls.held.sum()))
                if self._routes_mass():  # through UZT or the delay's store, the way the water went
                    kg, m3, made = sm.recharge_cells(self.recharge, self.mf6, land_kg=land)
                    wet = m3 > 0
                    sent, dry = float(kg[wet].sum()), float(kg[~wet].sum())
                    self._route_recharge_mass(L, sp, t, rp, np.where(wet, kg, 0.0), site_m3, site_kg)
                else:
                    c, made, sent, dry = sm.recharge_mass(self.recharge, self.mf6, site_m3, site_kg, land_kg=land)
                    t.set_inflow(rp, c)
                if ls is not None:
                    L.enter(k + "recharge:due", made + float(land.sum()))
                L.enter(k + "recharge:made", made)
                L.enter(k + "recharge:sent", sent)
                L.enter(k + "recharge:no_water", dry)
                swat_recharge = "soil_water_sat-zone_top_nitrate-as-nitrogen__recharge_mass_flow_rate"
                if self.aquifer_check is not None and sm.x == "no3" and self.sw.has(swat_recharge):
                    L.enter(k + "recharge:swat_aquifers", float(np.sum(self.sw.get(swat_recharge)) * DAY))
                    # the precision bound of the water's pair, at the day's leached concentration
                    L.enter(k + "recharge:precision", L.today("recharge:precision") * made
                            / max(L.today("recharge:made"), 1e-30))
            elif self._routes_mass():  # the stated concentration on SWAT+'s water [A], the way the water went
                c = float(tc["recharge"])
                self._route_recharge_mass(L, sp, t, rp, c * self.recharge.cells * self.mf6.cell_area, site_m3,
                                          site_kg)
                L.enter(k + "recharge:sent", c * L.today("recharge:sent"))
            else:
                c = float(tc["recharge"])
                if site_m3 is not None:  # each cell's: the stated concentration on the rest of its water [A]
                    rest = (self.recharge.map.to_cells(self.recharge.rate, self.mf6.cell_area) * self.mf6.cell_area
                            if isinstance(self.recharge, RC.RechargeLink) else np.zeros_like(site_m3))
                    m3 = rest + site_m3
                    cell = np.divide(c * rest + site_kg, m3, out=np.full_like(m3, c), where=m3 > 0)
                    nodes = t.entry_nodes(rp)
                    c = np.where(nodes >= 0, cell[np.maximum(nodes, 0)], c)
                t.set_inflow(rp, c)
                L.enter(k + "recharge:sent", float(tc["recharge"]) * L.today("recharge:sent"))
            if self.exchange is None:
                continue
            if self._stream_side(sp):
                t.set_inflow(self.exchange.package, 0.0, entries=self.exchange.map.entry_channel >= 0)
                due = dict(sm.sent)
                for c in self.due:  # SWAT+'s outflow concentration for the day just run, its losses' today
                    L.enter(k + f"stream:{c}:concentration", sm.c_out.get(c, 0.0))
                for c, back in sm.put_back(streams).items():
                    L.enter(k + f"stream:{c}:due", due.get(c, 0.0))         # what the aquifer sent yesterday
                    L.enter(k + f"stream:{c}:in_swat", sm.in_swat.get(c, 0.0))  # of it, what SWAT+ kept today
                    L.enter(k + f"stream:{c}:returned", back)                # the rest, back into the aquifer
            else:
                t.set_inflow(self.exchange.package, float(tc["stream"]), entries=self.exchange.map.entry_channel >= 0)

    def _routes_mass(self) -> bool:
        """Whether the recharge's mass goes through UZT or the delay's store ([recharge.uzf], [recharge.delay])."""
        rc = self.recharge
        return isinstance(rc, RC.RechargeLink) and (rc.uzf is not None or rc.delay is not None)

    def _route_recharge_mass(self, L, sp, t, rp, kg, site_m3, site_kg):
        """The day's recharge mass per cell (``kg``, on SWAT+'s water, before it was split) the way its water went
        (docs/design.md, "Mass through the unsaturated zone"): on UZF's cells as UZT's infiltration concentration, the
        rest through the delay's store of its own, if set; then each recharge entry at the concentration of all its
        water (what the store let go, or the rest, and a site's), with their mass."""
        k = f"transport:{sp}:"
        rc = self.recharge
        m3 = rc.cells * self.mf6.cell_area  # SWAT+'s water per cell today
        kg = np.where(m3 > 0, np.asarray(kg, float), 0.0)
        rest_kg, rest_m3 = kg, m3
        if rc.uzf is not None:
            on = rc.uzf.on
            self.uzt[sp].set_infiltration(np.divide(kg, m3, out=np.zeros_like(kg), where=on & (m3 > 0)))
            rest_kg, rest_m3 = np.where(on, 0.0, kg), np.where(on, 0.0, m3)
            L.enter(k + "recharge:to_uzt", float(kg[on].sum()))
            L.enter(k + "recharge:to_rch", float(rest_kg.sum()))
        if rc.delay is not None:
            d = rc.delay
            rest_kg, rest_m3 = d.step_mass(sp, rest_kg), d.out
            L.enter(k + "recharge:delay:released", d.mass_released[sp])
            L.enter(k + "recharge:delay:store_change", d.mass_change[sp])
            L.enter(k + "recharge:delay:in_store", d.mass_in_store(sp))  # a state, kg at the day's end: not summed
        if site_m3 is not None:
            rest_kg, rest_m3 = rest_kg + site_kg, rest_m3 + site_m3
        c = np.divide(rest_kg, rest_m3, out=np.zeros_like(rest_kg), where=rest_m3 > 0)
        nodes = t.entry_nodes(rp)
        t.set_inflow(rp, np.where(nodes >= 0, c[np.maximum(nodes, 0)], 0.0))

    def _sites_recharge_mass(self, L, sp):
        """Today's recharge from the sites, m3 and kg of ``sp`` per cell, each site's water at its stated
        concentration [A], booked as the site's send; (None, None) with no site recharging."""
        if not getattr(self, "_site_cells", None):  # none today, or a replay (replay.py), which has no sites
            return None, None
        m3 = np.zeros(len(self.mf6.cell_area))
        kg = np.zeros_like(m3)
        for site, v in self._site_cells:
            c = site.cfg.recharge_concentration[sp]
            m3 += v
            kg += c * v
            L.enter(f"transport:{sp}:site:{site.name}:recharge:sent", c * float(np.sum(v)))
        return m3, kg

    def _ground_inflows(self, L, sp, t):
        """Each return to the ground's concentration today, on its WEL entries (every cell of a route over several
        the same, so its mass splits by the weights its water does): the mass sent to the route today (by the
        systems' septic water and leaks and the users' returns, ``_ground_kg``) over its water."""
        if not self._ground_links:
            return
        kg = self._ground_kg.get(sp, {})
        c_entry: dict[str, dict[int, float]] = {}
        for g in self.cfg.ground:
            route = f"ground:{g.name}"
            m, w = kg.get(route, 0.0), self.router.req.get(route, 0.0)
            c = m / w if w > 0 else 0.0
            for s in [s.split(":", 1)[1] for s, _ in self.router.groups.get(route, ())] or [g.name]:
                if s in self._ground_links:
                    pkg, i = self._ground_links[s]
                    c_entry.setdefault(pkg, {})[i] = c
            if route in self.router.used:
                k = f"transport:{sp}:ground:{g.name}:"
                L.enter(k + "due", m)
                L.enter(k + "sent", c * w)
                L.enter(k + "no_water", 0.0 if w > 0 else m)
        for pkg, by_entry in c_entry.items():
            n = t._copy(pkg)
            c = np.zeros(int(t._get(f"FMI-FT{n}", "NBOUND")[0]))
            for i, v in by_entry.items():
                c[i] = v
            t.set_inflow(pkg, c)

    def _entry_nodes(self, t, package: str) -> np.ndarray:
        """A flow package's entries' 0-based nodes as the transport model has them (-1 for none)."""
        n = t._copy(package)
        nb = int(t._get(f"FMI-FT{n}", "NBOUND")[0])
        return t._get(f"FMI-FT{n}", "NODELIST")[:nb].astype(int) - 1

    def _salt_sources(self, sp, t):
        """A salted species' stream-loss source (salt.add_stream_sources): one entry on each coupled river's and lake's
        entry, in order."""
        from .salt import STREAM_SOURCES
        if not self.mf6.si:
            raise NotImplementedError(f"[salt.{sp}] in a MODFLOW 6 model in {self.mf6.units_summary()} isn't built")
        if STREAM_SOURCES.upper() not in t.boundaries:
            raise ValueError(f"{t.model.lower()} has no {STREAM_SOURCES!r} source (salt.add_stream_sources in the "
                             "builder): the streams' losses carry their chloride into the aquifer by it")
        want = np.concatenate([self._entry_nodes(t, pkg) for pkg, _, _ in self._loss_packages] or [np.zeros(0, int)])
        nb = int(t._get(STREAM_SOURCES, "NBOUND")[0])
        have = t._get(STREAM_SOURCES, "NODELIST")[:nb].astype(int) - 1
        if not np.array_equal(want, have):
            raise ValueError(f"{t.model.lower()}'s {STREAM_SOURCES!r} source must have one entry on each entry of "
                             f"{', '.join(p for p, _, _ in self._loss_packages)}, in order ({len(have)} entries, "
                             f"{len(want)} wanted)")

    def _salt_inflows(self, sp, t, rp, streams):
        """The recharge's concentration per entry, each cell's share of the HRUs' percolation mass; the streams'
        losses carry none with their water, and yesterday's losses' mass enters by the stream-loss source."""
        from .salt import STREAM_SOURCES, WEATHERING, start_saturation
        s = self.salt[sp]
        t.set_inflow(rp, s.recharge_concentration(self._entry_nodes(t, rp)))
        for pkg, _, _ in self._loss_packages:
            if t.takes_inflow(pkg):
                t.set_inflow(pkg, 0.0)
        nb = int(t._get(STREAM_SOURCES, "NBOUND")[0])
        self.mf6.set("SMASSRATE", STREAM_SOURCES, s.stream_sources(nb), model=t.model)
        if WEATHERING.upper() in t.boundaries:  # weathering by each cell's water at the start of the day (salt.py)
            if s.weathering_entries is None:  # the builder's rates at full saturation and their cells, read once
                n = int(t._get(WEATHERING, "NBOUND")[0])
                s.weathering_entries = (t._get(WEATHERING, "SMASSRATE")[:n].astype(float),
                                        t._get(WEATHERING, "NODELIST")[:n].astype(int) - 1)

            def first(m=self.mf6):
                return start_saturation(m.head(), m.node_values("TOP", "DIS"), m.node_values("BOT", "DIS"),
                                        m.get_model_units("ICELLTYPE", m.model, "NPF"))
            self.mf6.set("SMASSRATE", WEATHERING, s.weathering_rates(*s.weathering_entries, first), model=t.model)

    def _transport_accounts(self, L):
        """Each species' mass for the day, kg: in with recharge (as sent: the stated concentration times the volume
        sent, or SWAT+'s leached mass on cells with water; as received: what the transport model took in), out with
        each well, to and from each coupled channel, up into the soil, across the boundaries not coupled (net,
        positive into the aquifer), the release from storage (of it, from sorbed storage), the loss to decay, and the
        closure share, checked every day. With the stream side, the gains' mass due in SWAT+ tomorrow and the soil
        link's split. Then the wells' concentrations, for tomorrow's intakes."""
        rp, wells, streams = self._mass_links
        gs = self.gw_soil.package if self.gw_soil is not None else None
        for sp, t in self.transport.items():
            b = t.budget(rp, wells, streams, gw_soil=gs, grounds=self._ground_links)
            x = t.concentration()
            k = f"transport:{sp}:"
            salt = self.salt.get(sp)
            sm = self.surface.get(sp)
            if salt is not None:  # the HRUs' percolation mass (salt.py); other species book theirs with the inflows
                L.enter(k + "recharge:sent", salt.perc_kg)
            L.enter(k + "recharge:received", b.recharge + b.uzt)  # the recharge package's and UZT's together
            if sp in getattr(self, "uzt", {}):  # UZT's own budget for the day (coupling/uzt.py)
                d = self.uzt[sp].after_solve()
                for a in ("applied", "to_water_table", "storage_change", "rejected", "residual", "closure_bound",
                          "closure_share"):
                    L.enter(k + f"uzt:{a}", d[a])
                L.enter(k + "uzt:in_storage", d["in_storage"])  # a state, kg at the day's end: not summed
            if self._record_rel:  # a replay from a float32 or fewer-bit record: what its flows' rounding can move
                if rp:
                    L.enter(k + "recharge:record_precision",
                            2.0 * self._record_rel * float(np.abs(t.last[rp.upper()][1]).sum()))
            for w, m in b.wells.items():  # each entry (over several cells, <name>#1, #2, ...)
                L.enter(k + f"well:{w}:withdrawn", m)
                L.enter(k + f"well:{w}:concentration", float(x[self.router.wells[w][1]]))
            self._well_c[sp] = {}
            for route, subs in self.router.groups.items():  # a well over several cells: what its cells gave
                kd, name = kind(route)
                if kd != "well":
                    continue
                parts = [s.split(":", 1)[1] for s, _ in subs]
                m = sum(b.wells.get(s, 0.0) for s in parts)
                water = -sum(float(t.last[wells[s][0].upper()][0][wells[s][1]]) for s in parts if s in wells)
                c = m / water if water > 0 else self._well_concentration(sp, name, x)
                L.enter(k + f"well:{name}:withdrawn", m)
                L.enter(k + f"well:{name}:concentration", c)
                self._well_c[sp][name] = c
            for g in self.cfg.ground:  # the returns to the ground, as the transport model took them in
                if f"ground:{g.name}" in self.router.used:
                    parts = [s.split(":", 1)[1] for s, _ in self.router.groups.get(f"ground:{g.name}", ())] or [g.name]
                    L.enter(k + f"ground:{g.name}:received", sum(b.grounds.get(s, 0.0) for s in parts))
                    if self._record_rel:
                        L.enter(k + f"ground:{g.name}:precision", 2.0 * self._record_rel * sum(
                            abs(float(t.last[self._ground_links[s][0].upper()][1][self._ground_links[s][1]]))
                            for s in parts if s in self._ground_links))
            for c in b.to_stream:
                L.enter(k + f"stream:{c}:to_stream", b.to_stream[c])
                if salt is not None:
                    # with salt, the losses' water carries none; its mass enters by a source the next day (salt.py)
                    L.enter(k + f"stream:{c}:leakage_received", b.from_stream[c])
                    L.enter(k + f"stream:{c}:leakage_sent", 0.0 * b.leakage_m3[c])
                elif self._stream_side(sp):
                    L.enter(k + f"stream:{c}:returned_received", b.returned.get(c, 0.0))
                else:
                    L.enter(k + f"stream:{c}:leakage_received", b.from_stream[c])
                    L.enter(k + f"stream:{c}:leakage_sent", float(self.cfg.transport[sp]["stream"]) * b.leakage_m3[c])
            if self._stream_side(sp):
                for c, m in sm.after_solve(streams, self.due, b).items():
                    L.enter(k + f"stream:{c}:mass_due", m)  # the gain's mass, in SWAT+ tomorrow
            if gs is not None:
                L.enter(k + "gw_soil:sent", b.gw_soil)
                if sm is not None:
                    L.enter(k + "gw_soil:split", sm.soil_after_solve(self.gw_soil, x))
                elif salt is None:  # a species neither SWAT+ nor salt.py carries: it leaves with the water
                    L.enter(k + "gw_soil:not_carried", b.gw_soil)
                # a salted species' soil link is salt.py's (after_groundwater: soil:sent, soil:mapped)
            for p, m in b.boundary.items():
                L.enter(k + f"boundary:{p}", m)
            L.enter(k + "storage_release", b.storage_release)
            if t.sorbs:
                L.enter(k + "sorbed_release", b.sorbed_release)
            if t.decays:
                L.enter(k + "decay", b.decay)
            L.enter(k + "closure_share", b.closure_share)
            if salt is not None:
                losses = [(t._entries(pkg, x)[0], ec, ch) for pkg, ec, ch in self._loss_packages]
                salt.after_groundwater(L, b, self.mf6, gs, x, losses, rounding=(
                    salt.perc_kg - b.recharge if self._record_rel else None))
            if self._track_transport:
                t.track()
        if self.exchange is not None and any(sm.stream for sm in self.surface.values()):
            area = {a: self.swat_aquifer_ha.get(a, 0.0) for a in self.sw.names("aquifer:no3_lat")}
            L.enter("swatplus:aquifer_no3_outflow",
                    float(np.nansum(self.sw.get("aquifer:no3_lat") * np.array(list(area.values())))))
            L.enter("swatplus:aquifer_solp_outflow", float(np.nansum(self.sw.get("aquifer:minp"))))
        self._set_intakes()

    def _spread(self, w, kind_: str, entries: dict, groups: dict):
        """A well or ground return over several cells: an entry per cell (<name>#1, #2, ...) and its route's group."""
        subs = []
        for i, (cell, weight) in enumerate(w.cells, 1):
            sub = f"{w.name}#{i}"
            ok = self._part(f"{'well' if kind_ == 'well' else '[[ground]]'} {w.name} cell {list(cell)}",
                            lambda c=cell: entries.__setitem__(sub, (w.package, self.mf6.node(*c, model=w.model)))
                            or True)
            if ok is None:
                self._wells_left_out.add(w.name)
            subs.append((f"{kind_}:{sub}", weight))
        groups[f"{kind_}:{w.name}"] = subs

    def _well_node(self, w: C.WellConfig):
        """A well's node (a WEL well's cell), or ("maw", its 0-based number, its model) for a multi-aquifer well."""
        if w.well is None:
            return self.mf6.node(*w.cell, model=w.model)
        v = self._view(w.model)
        if not v.has_package(w.package):
            raise ValueError(f"well {w.name}: the model has no package {w.package!r}")
        t = package_type(v, w.package)
        if t != "maw":
            raise ValueError(f"well {w.name}: well = {w.well} names a multi-aquifer well, but {w.package} is a "
                             f"{t.upper() or 'missing'} package")
        if not 1 <= w.well <= v.maw_wells(w.package):
            raise ValueError(f"well {w.name}: {w.package} has wells 1 to {v.maw_wells(w.package)}")
        if self.cfg.transport:
            raise ValueError(f"well {w.name}: transport with a multi-aquifer well isn't built")
        return ("maw", w.well - 1, v.model)

    def _views(self) -> list:
        """Each coupled groundwater model's view: several (``[modflow6] models``), or the one."""
        return self.mf6.views if isinstance(self.mf6, Models) else [self.mf6]

    def _view(self, model: str | None):
        """A link's model: the one named among several coupled, or the one."""
        return self.mf6.view_of(model) if isinstance(self.mf6, Models) else self.mf6

    # ---------- one day ----------
    def _state(self) -> R.State:
        q = self.sw.get(S.QOUT) if self.sw is not None else np.zeros(0)
        heads = self.mf6.head() if self.mf6 is not None else None

        def head_at(c):
            if heads is None:
                raise ValueError("a drawdown rule needs a [modflow6] model")
            return float(heads[self.mf6.node(*c)])

        volumes = {}
        if self.pools and self.sw is not None and self.sw.has(LK.VOLUME):
            volumes = dict(zip(self.sw.names(LK.VOLUME), self.sw.get(LK.VOLUME)))
        flows = dict(zip(self.sw.names(S.QOUT), q)) if self.sw is not None else {}
        sites = {f"{name}:{k}": v for name, st in getattr(self, "_site_state", {}).items() for k, v in st.items()}
        temps = dict(self.stream_temperature.temperature) if self.stream_temperature is not None else None
        stages = self.lakes.stages() if getattr(self, "lakes", None) is not None else {}
        flow_above, sent, wanted, views = self._operations_state(flows)
        return R.State(day=self.day, flows=flows, head_at=head_at, flow_above=flow_above, sent=sent, wanted=wanted,
                       flowby=views,
                       memory=self.rule_memory, volumes=volumes, pools=self.pools,
                       capacities={n: t.capacity for n, t in self.transfers.items()}, sites=sites,
                       temperatures=temps, stages=stages,
                       soil_at=self._soil_at if self.swat is not None else None,
                       date=self.start + dt.timedelta(days=self.day),
                       air={f"{self.aermod.sp}:fence": self.aermod.fence_max} if self.aermod is not None else {})

    def _last(self, account: str) -> float | None:
        """An account's entry on the last day closed, or None (none yet, or not entered that day)."""
        L = self.ledger
        col = L.rows.get(account)
        if not col or len(col) < L.days or L.days == 0:
            return None
        v = col[L.days - 1]
        return None if v != v else float(v)

    def _operations_state(self, flows: dict) -> tuple[dict, dict, dict, dict]:
        """What the operating rules read at the pause (docs/design/flow-by-and-storage.md): each channel's flow above
        its intakes yesterday (its outflow and what its places of use took, m3 s-1), what each transfer put into its
        ``to`` yesterday (m3), what each flow_by route's party asked yesterday before the cap (m3 s-1), and each
        flow_by's view for a release supporting it (its minimum today, its senior route's wanted draw and its natural
        flow yesterday, m3 s-1)."""
        took: dict[str, float] = {}
        for place, src in getattr(self, "_place_source", {}).items():
            if not src.startswith("res:"):
                v = self._last(f"route:swat:place_of_use:{place}:delivered")
                if v:
                    took[src] = took.get(src, 0.0) + v / DAY
        flow_above = {c: q + took.get(c, 0.0) for c, q in flows.items()}
        sent = {n: self._last(f"transfer:{n}:sent") or 0.0 for n in self.transfers}
        wanted, views = {}, {}
        date = self.start + dt.timedelta(days=self.day)
        for name, fb in self._flowbys.items():
            st = fb["settings"]
            for r in fb["routes"]:
                w = self._last(f"flowby:{name}:wanted:{r}")
                if w is not None:
                    wanted[f"{name}:{r}"] = w / DAY
            if fb["channel"] in flow_above:
                views[name] = {"minimum": R.minimum_on(st["minimum"], date, st.get("variances")),
                               "wanted": wanted.get(f"{name}:{fb['routes'][0]}", 0.0),
                               "natural": flow_above[fb["channel"]]
                               - sum(sent.get(t, 0.0) for t in st["supported_by"]) / DAY}
        return flow_above, sent, wanted, views

    def _book_flowby_pause(self, L, state):
        """What each flow_by decided at the pause, m3 for the day (the flows as m3 s-1 x a day)."""
        for name, fb in self._flowbys.items():
            note = state.notes.get(name)
            if note is None:  # the first day: nothing to decide from, no cap
                continue
            k = f"flowby:{name}:"
            L.enter(k + "flow_above", state.flow_above[fb["channel"]] * DAY)
            for a in ("natural", "forecast", "released", "minimum"):
                L.enter(k + a, note[a] * DAY)
            for r, a in note["allowance"].items():
                L.enter(k + f"allowance:{r}", a * DAY)

    def _source_caps(self, L, controls: dict):
        """The day's caps on the systems' sources: a flow-by's on a route, and a reservoir intake's floor (what the
        reservoir holds above it at the end of yesterday, over a day)."""
        for c in self.utilities.values():
            if c.tracked:
                c.caps = {x.route: controls[f"route:{x.route}"]["limit"] for x in c.sources
                          if "limit" in controls.get(f"route:{x.route}", {})}
        if not getattr(self, "_floors", None):
            return
        vols = dict(zip(self.sw.names(LK.VOLUME), self.sw.get(LK.VOLUME)))
        for c, route, res, floor in self._floors:
            low = float(floor["m3"]) if isinstance(floor, dict) else float(floor) * self.pools[res]
            above = max(float(vols[res]) - low, 0.0)
            L.enter(f"utility:{c.name}:source:{route}:above_floor", above)
            c.caps[route] = min(c.caps.get(route, math.inf), above / DAY)

    def _flowby_after(self, L):
        """After the day: each flow_by route's party's wanted draw, what was held back, drawn and short, and how far
        the draws took the channel below each route's minimum (the forecast's error; docs/design/flow-by-and-
        storage.md, The ledger)."""
        q = dict(zip(self.sw.names(S.QOUT), self.sw.get(S.QOUT)))
        date = self.start + dt.timedelta(days=self.day)
        for name, fb in self._flowbys.items():
            k = f"flowby:{name}:"
            st, c = fb["settings"], fb["channel"]
            left = float(q[c]) * DAY
            above = left + sum(L.today(f"route:swat:place_of_use:{p}:delivered")
                               for p, src in self._place_source.items() if src == c)
            m0 = R.minimum_on(st["minimum"], date, st.get("variances"))
            drawn_so_far, below_total, active = 0.0, 0.0, False
            for x in st["routes"]:
                r = x["route"]
                req, got = L.today(f"route:{r}:requested"), L.today(f"route:{r}:delivered")
                wanted, held = self._party_wanted(L, fb["party"][r], r, req)
                L.enter(k + f"wanted:{r}", wanted)
                L.enter(k + f"held_back:{r}", held)
                L.enter(k + f"drawn:{r}", got)
                L.enter(k + f"short:{r}", L.today(f"route:{r}:shortfall"))
                drawn_so_far += got
                m = max(m0, float(x.get("minimum", m0))) * DAY
                below = min(got, max(m - (above - drawn_so_far), 0.0))
                L.enter(k + f"below_minimum:{r}", below)
                below_total += below
                active = active or held > 1e-9 * max(wanted, 1.0)
            L.enter(k + "flow_left", left)
            L.enter(k + "below_minimum", below_total)
            L.enter(f"rule:{name}:active", 1.0 if active else 0.0)

    def _party_wanted(self, L, party, route: str, requested: float) -> tuple[float, float]:
        """What a flow_by route's party wanted to draw today before the cap, and what the cap held back, m3."""
        if party is None:
            return requested, 0.0
        what, obj, _ = party
        if what == "user":
            use = self._uses.get(obj.name)
            unmet = (use.unmet or 0.0) if use is not None else 0.0
            L.enter(f"user:{obj.name}:unmet", unmet)
            return requested + unmet, unmet
        if what == "system":
            k = f"utility:{obj.name}:source:{route}:"
            return L.today(k + "wanted"), L.today(k + "held_back")
        k = f"transfer:{obj.name}:"
        return L.today(k + "wanted"), L.today(k + "held_back")

    def check_transfers(self):
        """A same-day transfer conserves water over the run: what it still owes its intake at the end, beyond its
        largest day's send, is no more than its owed_tolerance (default 1%) of what it sent over the run. Raises
        ``LinkNotClosed`` otherwise."""
        t = self.ledger.table()
        bad = []
        for n, tr in self.transfers.items():
            if not tr.same_day or f"transfer:{n}:sent" not in t:
                continue
            sent = np.nan_to_num(t[f"transfer:{n}:sent"])
            beyond = max(tr.owed - float(sent.max(initial=0.0)), 0.0)
            if beyond > 1.0 + tr.owed_tolerance * float(sent.sum()):
                bad.append(f"transfer {n} owes its intake {tr.owed:.6g} m3 at the run's end, {beyond:.6g} beyond its "
                           f"largest day's send: more than {tr.owed_tolerance:g} of the {sent.sum():.6g} m3 it sent "
                           "(its reservoir ran out under the release)")
        if bad:
            raise LinkNotClosed("; ".join(bad))

    def _soil_at(self, hru: str, what: str, layer: int = 1) -> float:
        """An HRU's soil at the end of yesterday (B6), read from SWAT+ once a day: ``water`` (m above the wilting
        point, the profile, ``soil_water__depth``), ``field_capacity`` (m, the profile's, its layers' added up) or
        ``temperature`` (C, the layer's, 1 the top)."""
        if self._soil_day != self.day:
            self._soil_day, self._soil_cache = self.day, {}
        c = self._soil_cache
        if what == "water":
            if "water" not in c:
                c["water"] = dict(zip(self.sw.names(SOIL_WATER), self.sw.get(SOIL_WATER)))
            table, key = c["water"], hru
        elif what == "field_capacity":
            if "fc" not in c:
                fc = {}
                for n, v in zip(self.sw.names(SOIL_FC), self.sw.get(SOIL_FC)):
                    h = n.split(":")[0]
                    fc[h] = fc.get(h, 0.0) + float(v)
                c["fc"] = fc
            table, key = c["fc"], hru
        else:
            if "temperature" not in c:
                c["temperature"] = dict(zip(self.sw.names(SOIL_TEMPERATURE), self.sw.get(SOIL_TEMPERATURE)))
            table, key = c["temperature"], f"{hru}:{layer}"
        if key not in table:
            raise KeyError(f"no HRU soil {key!r} in SWAT+ ({what})")
        return float(table[key])

    def step(self):
        d = self.day
        L = self.ledger
        rt = self.router
        if getattr(self, "same_day", None) is not None and not self.same_day.started:
            # the probe: a fork of the run's SWAT+ at this pause, before any of the day's inputs (coupling/sameday.py)
            saved_probe = getattr(self, "_saved_probe", None)  # a restart's: the probe as it was at the pause
            self.same_day.start(self.folder / "swatplus_probe", saved_probe[0] if saved_probe else None)
            # a fork has the run's channels: nothing late on its first day
            self._probe_due = dict(saved_probe[1]) if saved_probe else dict.fromkeys(self.due, 0.0)
        for wx, w in self.weather.items():  # a series that ends before the run would leave SWAT+ on its files
            if self.start + dt.timedelta(days=d) > w["to"]:
                raise ValueError(f"[weather] {wx}: the series ends {w['to']}; the run needs "
                                 f"{self.start + dt.timedelta(days=d)}")

        # 1. rules
        if self.rules:
            state = self._state()
            decisions = []
            for rule in self.rules:  # the flow_by rules after the rest: they count today's supporting releases
                if rule.fn is R.flow_by:
                    continue
                dec = rule(state)
                L.enter(f"rule:{rule.name}:active", 1.0 if dec else 0.0)
                decisions.append(dec)
            if self._flowbys:
                so_far = R.combine(decisions)
                state.sending = {n: tr.sending(so_far.get(f"transfer:{n}", {}).get("rate", 0.0))
                                 for n, tr in self.transfers.items()}
                decisions += [rule(state) for rule in self.rules if rule.fn is R.flow_by]
                self._book_flowby_pause(L, state)
            controls = R.combine(decisions)
            for u, wu in self.users:  # its own controls, and a flow-by's cap on the route it draws through
                c = dict(controls.get(u.name, {}))
                cap = controls.get(f"route:{u.withdrawal}", {}).get("limit")
                if cap is not None:
                    c["limit"] = min(c.get("limit", math.inf), cap)
                wu.set_controls(**c)
        else:
            controls = {}
        self._source_caps(L, controls)
        self._controls = controls  # the day's, for a replay record (the restrictions' cuts)
        if self.grid is not None:  # the day's caps on plants' availability, none if no rule acts (an air rule)
            self.grid.caps = {k[len("plant:"):]: v["cap"] for k, v in controls.items()
                              if k.startswith("plant:") and "cap" in v}
        for name, classes in self.restricted.items():  # the day's cuts on a system's classes, none if no rule acts
            cuts = controls.get(f"utility:{name}", {})
            for c, cls in classes.items():
                cls.cut = cuts.get(f"cut:{c}", 0.0)

        # 2-3. users and routing
        self._uses = {}
        self._user_sent = {}  # a user another's return feeds (B2) -> (m3, {species: kg}) sent to it today
        self._ground_kg = {}  # species -> ground route -> kg sent to it today (users' returns, systems' septic and leaks)
        self._point_kg, self._point_m3 = {}, {}  # species -> point source route -> the reported kg and its water
        self._site_point = {}  # SWAT+ constituent -> point source route -> the sites' kg into it today (loads)
        self._land_kg = {}  # species -> land route -> kg onto the fields today
        month = (self.start + dt.timedelta(days=d)).month
        for u, wu in self._day_users(d):  # with a [grid]: demand users, the grid's window, then plants
            if kind(u.withdrawal)[0] not in ("plant", "user"):  # (a fed user steps once its sender has sent)
                self._user_day(L, rt, u, wu, d, month)
        today = self.start + dt.timedelta(days=d)
        if not self._plan_early:  # (else planned before the grid's window, _day_users)
            self._plan_systems(d)
        for chain in self.utilities.values():  # yesterday's plant outflow, less reuse, and septic water and leaks
            for route, vol in chain.release(L, today).items():
                if kind(route)[0] == "user":  # into the user the plant's outfall feeds, stepped below
                    L.enter(route + ":inflow", vol)
                else:
                    rt.request(route, vol)
            for o in chain.outfalls:  # each plant's outflow at its stated temperature [A]
                out = L.today(f"utility:{chain.name}:{chain.outfall_account(o.route)}")
                if o.temperature is not None and out > 0:
                    L.enter(f"route:{o.route}:heat_m3C", out * o.temperature[month - 1])
                    L.enter(f"route:{o.route}:heat_m3", out)
        for chain in self.utilities.values():  # and their mass (chain.py, mass_release)
            if self._system_species:
                self._systems_release(L, chain, today)
        for u, wu in self.users:  # the users the plants' outfalls feed: their day on what the plant sent today
            if kind(u.withdrawal)[0] in ("plant", "user"):
                self._fed_before(L, u)
                self._user_day(L, rt, u, wu, d, month)
        for n, tr in self.transfers.items():  # the day's transfers at the rules' rates, and yesterday's in
            tr.before(L, rt, controls.get(f"transfer:{n}", {}).get("rate", 0.0),
                      controls.get(f"route:{tr.frm}", {}).get("limit"))
            if tr.species and kind(tr.to)[0] == "swat:point_source":  # its mass, a load SWAT+ carries
                kgs = tr.mass_before(L)
                for sp in self._ps_species:
                    if sp not in self.salt:
                        self._point_add(sp, tr.to, kgs[sp], L.today(f"transfer:{n}:sent"))
            elif tr.species:
                tr.mass_before(L)
        if self.hec_links is not None:   # yesterday's exchange onto the links' routes (coupling/hec_exchange.py)
            for route, vol in HX.requests(self.due, self.hec_links).items():
                rt.request(route, vol)
        elif not self.direct_exchange:
            for route, vol in exchange_requests(self.due).items():
                rt.request(route, vol)
        # nested sites: SWMM to the day's end, its water onto routes before the surface model's day
        self._site_recharge = []
        self._site_cells = []  # (site, m3 per cell) of today's recharge, for the mass that goes with it
        if getattr(self, "_area_index", None):   # a site's land handed over on a date: SWAT+'s areas for the day
            self._handover_day(L)
        if self.sites:
            self._sites_day(L, rt)
        if self._held:  # users drawing from a site's storage unit: their day at the share it gave
            self._held_returns(L, rt, ("swmm",))

        if self.land_change is not None:  # [land_change]: today's rows set at SWAT+'s pause, and the land's books
            self.land_change.day(L, today)

        # 4. the surface model (SWAT+ live, or the next day of a NextGen run), where the run has one; or HEC-HMS and
        # HEC-RAS, or HSPF, in its place
        if self.hms is not None or self.ras is not None:
            self._hec_day(L, rt, d)
        if self.hspf is not None:
            self._hspf_day(L, rt, d)
        if self.swat is not None:
            self._surface_day(L, rt, d)
            if getattr(self, "site_land", None):
                self._footprint_day(L)

        # 5. MODFLOW 6, every day or at its own steps
        self._mf6_solved = False
        if self.mf6 is not None and getattr(self, "mf6_steps", None):
            self._modflow_own_day(L, rt)
        elif self.mf6 is not None:
            self._modflow_day(L, rt)
            self._mf6_solved = True
        rt.close_day()
        for tr in self.transfers.values():  # a transfer from a well (B9): what it pumped, into its point tomorrow
            if kind(tr.frm)[0] == "well":
                tr.after_surface(L)
        if self._land_cfg:
            self._land_after_modflow(L)
        if self.utilities:
            self._systems_after(L)
        if self._land_cfg and self.transport:
            self._land_hold(L)
        self._delivered_back(L)
        if self._flowbys:
            self._flowby_after(L)

        # 6. stream temperature, after MODFLOW 6: the day's reach heat balance from the values in memory
        if self.stream_temperature is not None:
            self.stream_temperature.day(L, today)
            for c in self.out_channels:
                self.series[f"temperature:{c}"].append(self.stream_temperature.temperature[c])

        # 7. outputs and checks
        q = self.sw.get(S.QOUT) if self._ch_index or self._nexus else None  # a project of HRUs only has no channels
        for c, i in self._ch_index.items():
            self.series[f"flow:{c}"].append(float(q[i]))
        for nx, idx in self._nexus.items():
            self.series[f"flow:{nx}"].append(float(q[idx].sum()))
        if self.out_heads:  # at MODFLOW 6's own steps, a head on the day its period ends, else none
            h = self.mf6.head() if self._mf6_solved else None
            for n, node in self.out_heads:
                self.series[f"head:{n}"].append(float(h[node]) if h is not None else math.nan)
        if self.salt:
            from .salt import conductance
            sc = self.cfg.salt_conductance
            for c in self.out_channels:
                mg_l = {sp: s.concentration(c) * 1000.0 for sp, s in self.salt.items()}
                for sp, v in mg_l.items():
                    self.series[f"{sp}_mg_l:{c}"].append(v)
                if sc is not None:
                    self.series[f"conductance_us_cm:{c}"].append(conductance(sc["base"], sc["slopes"], mg_l))
        if self.recorder is not None:  # the day's flow side, for replays (replay.py)
            self.recorder.day(self)
        if self.grid is not None:  # the plants' day, once their intakes' shares are known (grid.py)
            self.grid.close_day(d, L)
        if self.aermod is not None:  # AERMOD's 24 hours on the plants' emissions just booked (coupling/aermod.py)
            self.aermod.day(L, d)
            sp = self.aermod.sp
            self.series[f"conc:aermod:{sp}:fence"].append(self.aermod.fence_max)
            self.series[f"deposited:aermod:{sp}"].append(L.today(f"air:{sp}:deposited"))
        L.close_day()
        self.day += 1

    def _by_day(self, account: str, factor: float = 1.0):
        """An input read from the ledger by day: the account's entry on the day the time falls in (seconds since the
        run's start), times ``factor``; 0 on a day without one. A restart's fast-forward reads the saved days, so a
        user a plant feeds reaches the same state."""
        L = self.ledger

        def value(t: float) -> float:
            d = int(math.floor(t / DAY + 1e-9))
            col = L.rows.get(account, ())
            v = col[d] if 0 <= d < len(col) else 0.0
            return 0.0 if v != v else v * factor
        return value

    def _calibrated_user(self, u):
        """A user with its calibration parameters (model user, B8) in a copy of its config, written to the run's
        ``users/<name>/``; as it is with none. A phase setting a key a parameter multiplies is refused."""
        changes = getattr(self, "_user_params", {}).get(u.name)
        if not changes:
            return u
        from .calibration import calibrated_config
        for ph in u.phases or ():  # a phase's own key would replace the calibrated one
            hit = sorted({c[0][0] for c in changes} & set(ph.overrides))
            if hit:
                raise ValueError(f"user {u.name}: a phase sets {hit}, which a calibration parameter multiplies; one "
                                 "or the other")
        return dataclasses.replace(u, config=calibrated_config(changes, u.config, self.folder / "users" / u.name,
                                                               f"user {u.name}"))

    STANDALONE_DROPPED = ("model_totals", "model_outdoor_totals", "customers_in_record",
                          "missing")  # not in a standalone pass (B20)

    def _constrained_config(self, u, config):
        """A ``constrained`` user's model totals, from a standalone pass over the run's own forcing (design 0028,
        decision 2; B20): a user (or a system's component) whose config says ``mode = "constrained"`` and gives no
        ``model_totals`` is first run on its own in free mode, from the run's start for the run's days, with the
        weather and constant inputs Basin Ledger sets on it and nothing else (no limit, restriction, customers or
        delivered water), and its withdrawal added up by its record's periods (``record_granularity``: day, month or
        year [A: month]). Only whole periods are kept [A]: a period the run covers in part would scale the record's
        total against part of the model's. The config is written again with ``model_totals`` (the run's
        ``users/<name>/constrained.<ext>``) and the user starts from it; any other config is as it is. A component
        reporting its outdoor water (``water_user_outdoor_water__withdrawal_volume_flux``, production terms) has it
        added up by the same periods beside, ``model_outdoor_totals``, for a constrained mode that puts the
        difference from the record on outdoor water first; one that doesn't is written nothing more."""
        if config is None:
            return config
        from . import units as U
        from .phases import _absolute, read_config, write_config
        config = Path(config)
        try:
            cfg = read_config(config)
        except ValueError:  # a config Basin Ledger can't read (not TOML, YAML or JSON) is the component's own
            return config
        if cfg.get("mode") != "constrained" or "model_totals" in cfg:
            return config
        if u.phases:
            raise NotImplementedError(f"user {u.name}: a phased user in constrained mode without model_totals: its "
                                      "standalone pass isn't built (each phase's config is its own)")
        gran = cfg.get("record_granularity", "month")
        width = {"day": 10, "month": 7, "year": 4}.get(gran)
        if width is None:
            raise ValueError(f"user {u.name}: record_granularity is day, month or year; got {gran!r}")
        folder = self.folder / "users" / u.name.replace(":", "_")
        folder.mkdir(parents=True, exist_ok=True)
        free = {k: v for k, v in cfg.items() if k not in self.STANDALONE_DROPPED}
        free["mode"] = "free"
        _absolute(free, config.parent)
        comp = load_component(u.component)
        wu = WaterUser(u.name, comp, str(write_config(folder / "standalone", free, config)),
                       variables=u.variables or None)
        wu.inputs = self._forcing(u, comp)
        outdoor = OUTDOOR_WITHDRAWAL in comp.get_output_var_names()
        if outdoor:
            wu.track(integrals={"outdoor": (OUTDOOR_WITHDRAWAL, U.factor(
                U.VOLUME_FLUX, comp.get_var_units(OUTDOOR_WITHDRAWAL), OUTDOOR_WITHDRAWAL))})
        totals, outdoors, days = {}, {}, {}
        try:
            for d in range(self.days):
                key = (self.start + dt.timedelta(days=d)).isoformat()[:width]
                use = wu.advance_day(d)
                totals[key] = totals.get(key, 0.0) + use.withdrawal
                if outdoor:
                    outdoors[key] = outdoors.get(key, 0.0) + use.integrals["outdoor"]
                days[key] = days.get(key, 0) + 1
        finally:
            wu.finalize()

        def length(key):
            if width == 10:
                return 1
            if width == 4:
                return 366 if calendar.isleap(int(key)) else 365
            return calendar.monthrange(int(key[:4]), int(key[5:]))[1]
        out = dict(cfg)
        out["model_totals"] = {k: v for k, v in totals.items() if days[k] == length(k)}
        if outdoor:
            out["model_outdoor_totals"] = {k: v for k, v in outdoors.items() if days[k] == length(k)}
        _absolute(out, config.parent)
        return write_config(folder / "constrained", out, config)

    def _no_standalone_pass(self, u):
        """A replay reruns a user from its config as given: a constrained one needs its model_totals there (B20)."""
        if u.config is None:
            return
        from .phases import read_config
        try:
            cfg = read_config(Path(u.config))
        except ValueError:
            return
        if cfg.get("mode") == "constrained" and "model_totals" not in cfg:
            raise ValueError(f"replay: user {u.name} is constrained with no model_totals; a replay doesn't run its "
                             "standalone pass (B20): give the recorded run's (its users/<name>/constrained file)")

    def _delivered_input(self, k: str, wu):
        """What its source delivered yesterday on a component that takes it (B4), from ``<k>delivered_back``."""
        if getattr(wu, "delivered_var", None) is not None:
            wu.inputs[wu.delivered_var] = self._yesterday(k + "delivered_back", 1.0 / DAY / wu.delivered_factor)

    def _yesterday(self, account: str, factor: float = 1.0):
        """An input read from the ledger by day, a day late: the account's entry on the day before the one the time
        falls in, times ``factor``; NaN on the run's first day and on a day without one (B4: what a user's source
        delivered, given back). A restart's fast-forward reads the saved days, so the component reaches the same
        state."""
        L = self.ledger

        def value(t: float) -> float:
            d = int(math.floor(t / DAY + 1e-9)) - 1
            col = L.rows.get(account, ())
            return col[d] * factor if 0 <= d < len(col) else math.nan
        return value

    def _delivered_back(self, L, only: set[str] | None = None):
        """At the day's end, each user taking back what its source delivered (``delivered_input``, B4): the water
        delivered to it today, booked ``user:<name>:delivered_back`` and set on it tomorrow. A user whose day is
        scaled by delivery (an intake, a system, a storage unit, the land): its delivered water. On a well: its
        withdrawal at the share its route pumped (a WEL package with AUTO_FLOW_REDUCE, a multi-aquifer well's shut-off;
        at MODFLOW 6's own steps, all of it [A]). Any other: its withdrawal, all of it."""
        for u, wu in self.users:
            if getattr(wu, "delivered_var", None) is None or (only is not None and u.name not in only):
                continue
            k = f"user:{u.name}:"
            use = self._uses.get(u.name)
            w = use.withdrawal if use is not None else 0.0
            got = L.today(k + "delivered", math.nan)
            if got != got:
                got = w
                if kind(u.withdrawal)[0] in ("well", "wellfield") and not self.router.stepped and \
                        u.withdrawal in self.router.reducible:
                    r = f"route:{u.withdrawal}:"
                    asked, pumped = L.today(r + "requested"), L.today(r + "delivered")
                    got = w * min(pumped / asked, 1.0) if asked > 0 else w
            L.enter(k + "delivered_back", got)

    def _fed_before(self, L, u):
        """Before a user a plant's outfall feeds steps: the plant's effluent concentration of each species it takes
        in (its inflow, ``user:<name>:inflow``, is booked at the plant's release)."""
        k, src = kind(u.withdrawal)
        if k == "user":  # another user's return (B2): at what it sent today, its mass over its water [A: none, 0]
            vol, kg = self._user_sent.get(u.name, (0.0, {}))
            for sp in self._fed_species.get(u.name, ()):
                L.enter(f"user:{u.name}:intake:{sp}", kg.get(sp, 0.0) / vol if vol > 0 else 0.0)
            return
        chain = self.utilities[src]
        for sp in self._fed_species.get(u.name, ()):
            L.enter(f"user:{u.name}:intake:{sp}", chain.effluent_concentration(sp))

    def _user_day(self, L, rt, u, wu, d: int, month: int):
        """A user's day: its component stepped through the day, booked, and its water onto its routes."""
        pm = self._points.get(u.name)
        if pm is not None:  # its wells' heads (B7)
            self._point_inputs(u, d)
        if u.soil is not None:  # its fields' soil at the end of yesterday (B6)
            self._soil_inputs(u)
        use = wu.advance_day(d)
        if u.return_temperature is not None and use.returned > 0:  # stated in the config [A]
            use.return_temperature = u.return_temperature[month - 1]
        self._uses[u.name] = use
        k = f"user:{u.name}:"
        L.enter(k + "withdrawal", use.withdrawal)
        L.enter(k + "gain", use.gain)
        L.enter(k + "storage_less_gain", use.storage_change - use.gain)
        if "inflow" in wu.var:
            L.enter(k + "inflow_taken", use.inflow)
            L.enter(k + "storage_less_gain_inflow", use.storage_change - use.gain - use.inflow)
        L.enter(k + "consumption", use.consumption)
        L.enter(k + "return", use.returned)
        if kind(u.returns)[0] == "none" and abs(use.returned) > 1e-9:  # a user with no return route (B13)
            raise ValueError(f"user {u.name} returned {use.returned} m3 on day {d} and has no return route; give it "
                             "one (return = ...)")
        held = self._held.get(u.name)
        if held is not None:  # yesterday's return, scaled by what its intake delivered, leaves today
            for c, kg in use.constituents.items():
                L.enter(k + f"{c}:kg_reported", kg)
            if self._land_part(u):  # its land part today, held with its mass (_land_hold)
                L.enter(k + "land_reported", use.parts.get("land", 0.0))
                for c, kg in use.part_constituents.get("land", {}).items():
                    L.enter(k + f"{c}:kg_reported:land", kg)
            sent_kg = held["kg"]
            for c in set(use.constituents) | set(sent_kg):
                L.enter(k + f"{c}:kg", sent_kg.get(c, 0.0))
            L.enter(k + "return_sent", held["vol"])
        else:
            for c, kg in use.constituents.items():
                L.enter(k + f"{c}:kg", kg)
        for sp in self.transport:  # the intake from the aquifer: its concentration and the mass it brought in
            if (u.name, sp) in self.intake:
                c = self.intake[(u.name, sp)]
                if np.ndim(c):  # each well's water at its own (B7): the mass, and its mean over the water
                    kg = float(use.arrays["well"] @ c)
                    L.enter(k + f"intake:{sp}", kg / use.withdrawal if use.withdrawal > 0 else float(np.mean(c)))
                    L.enter(k + f"intake:{sp}:kg", kg)
                    continue
                L.enter(k + f"intake:{sp}", c)
                L.enter(k + f"intake:{sp}:kg", use.withdrawal * c)
        for sp in self._fed_species.get(u.name, ()):  # a plant's outflow at its effluent concentration (_fed_before)
            L.enter(k + f"intake:{sp}:kg", use.inflow * L.today(k + f"intake:{sp}"))
        if use.energy is not None:
            L.enter(k + "MWh", use.energy)
        for name, v in use.reported.items():
            L.enter(k + name, v)
        ret = use.returned if held is None else held["vol"]
        reported = use.constituents if held is None else held["kg"]  # the return's mass, kg
        # returns by destination (B1): each part its component reports, and its mass, on its route (held overnight
        # with the rest where the user's return is); the rest, and the rest of its mass, on its return
        backs = [(u.returns, ret, reported)]
        heats = None  # m3 C by route where a part reports its own temperature (_part_heats); else the return's mean
        if u.parts:
            if held is None:
                got = {r: (use.parts.get(dest, 0.0), use.part_constituents.get(dest, {}))
                       for dest, r in u.parts.items()}
            else:
                hp = held.get("parts") or {}
                got = {r: (hp.get(r, {}).get("vol", 0.0), hp.get(r, {}).get("kg", {})) for r in u.parts.values()}
            rest = ret - sum(v for v, _ in got.values())
            rest_kg = {c: m - sum(g.get(c, 0.0) for _, g in got.values()) for c, m in reported.items()}
            backs = [(u.returns, rest, rest_kg)] + [(r, v, dict(g)) for r, (v, g) in got.items()]
            heats = self._part_heats(u, use, held, ret, got)
            for route, v, kg in backs:
                L.enter(k + f"return_to:{route}", v)
                for c in wu.constituents:
                    L.enter(k + f"{c}:kg_to:{route}", kg.get(c, 0.0))
        for route, v, kg in backs:
            if self._ps_species and kind(route)[0] == "swat:point_source":  # a load SWAT+ carries in the stream
                for sp in self._ps_species:
                    if sp in wu.constituents:
                        self._point_add(sp, route, kg.get(sp, 0.0), v)
            if self.transport and kind(route)[0] == "ground":  # what the return carries into the aquifer
                stated = self._ground_cfg[kind(route)[1]].concentration
                for sp in self.transport:
                    m = kg.get(sp, 0.0) if sp in wu.constituents else stated.get(sp, 0.0) * v
                    by = self._ground_kg.setdefault(sp, {})
                    by[route] = by.get(route, 0.0) + m
        for route, vol, is_return, kg in [(u.withdrawal, use.withdrawal, False, None)] + [
                (r, v, True, m) for r, v, m in backs]:
            kd, name = kind(route)
            if kd in ("plant", "none") or (kd == "user" and not is_return):  # the plant's outflow (or a user's
                continue  # return) it took in, booked against the sender's; a user with no return route (B13)
            if kd == "user":  # into another user's inflow (B2): it steps after the users, on what this sent
                if not u.parts:
                    L.enter(k + f"return_to:{route}", vol)
                    for c in wu.constituents:
                        L.enter(k + f"{c}:kg_to:{route}", kg.get(c, 0.0))
                L.enter(route + ":inflow", vol)
                self._user_sent[name] = (vol, dict(kg))
                continue
            if kd == "utility":
                if not is_return:
                    self.utilities[name].add_user(vol, 0.0)
                elif held is not None or kind(u.withdrawal)[0] != "utility":
                    self.utilities[name].add_return(vol, kg)
                # else: its delivered share goes to the sewer after the day (_systems_after)
                continue
            if pm is not None and route == pm.well and not is_return:  # each well on its own entry (B7)
                rt.request_split(route, self._point_split(u, route, vol, use.arrays["well"], pm.well_idx, pm.n_well))
            elif pm is not None and route == pm.ground.route and is_return:  # each home's septic on its own
                per = (np.asarray(held.get("points") or np.zeros(pm.ground.n), np.float64) if held is not None
                       else np.bincount(pm.ground.idx, weights=use.arrays["ground"], minlength=pm.ground.n))
                rt.request_split(route, self._point_split(u, route, vol, per, np.arange(pm.ground.n), pm.ground.n))
            else:
                rt.request(route, vol)
            if not is_return:
                continue
            # heat, m3 C, for the stream temperature, and the water it is for: a route may also carry water
            # with no stated temperature (another user's, a site's, a plant's), which the stream takes apart
            if heats is not None:  # its parts each at its own temperature, the rest at what's left of the heat
                if heats.get(route) is not None:
                    L.enter(f"route:{route}:heat_m3C", heats[route])
                    L.enter(f"route:{route}:heat_m3", vol)
            elif held is not None:
                if held["heat"] is not None:  # its parts at the return's mean temperature [A]
                    L.enter(f"route:{route}:heat_m3C", held["heat"] * (vol / ret if ret > 0 else 0.0))
                    L.enter(f"route:{route}:heat_m3", vol)
            elif use.return_temperature is not None:
                L.enter(f"route:{route}:heat_m3C", vol * use.return_temperature)
                L.enter(f"route:{route}:heat_m3", vol)

    @staticmethod
    def _part_heats(u, use, held, ret: float, got: dict) -> dict | None:
        """A user's heat by route, m3 C, where any of its returns by destination reports its own temperature: each
        such part at its own (held overnight at the share delivered), the other parts at the return's mean and the
        return's route the rest of the return's heat, so the routes carry the return's heat once. None where no part
        reports one: every route at the return's mean, as before. A route's heat is None where nothing gives it."""
        if held is not None:
            own = {r: p["heat"] for r, p in (held.get("parts") or {}).items() if p.get("heat") is not None}
            total = held["heat"]
        else:
            own = {r: use.part_heat[d] for d, r in u.parts.items() if d in use.part_heat}
            total = None if use.return_temperature is None else ret * use.return_temperature
        if not own:
            return None
        mean = None if total is None else (total / ret if ret > 0 else 0.0)
        heats = {r: own[r] if r in own else (None if mean is None else v * mean) for r, (v, _) in got.items()}
        heats[u.returns] = None if total is None else total - sum(heats.values())
        return heats

    def _book_delay(self, L, sent: float) -> float:
        """The day's recharge through [recharge.delay]'s store, if there is one: what it let go to MODFLOW 6, its
        change and what it holds at the day's end. Returns the volume on its way to MODFLOW 6 today."""
        d = self.recharge.delay
        if d is None:
            return sent
        L.enter("recharge:delay:released", d.released)
        L.enter("recharge:delay:store_change", d.change)
        L.enter("recharge:delay:in_store", d.in_store())  # a state, m3 at the day's end: not summed
        return d.released

    def _book_uzf(self, L):
        """[recharge.uzf]: the day's UZF budget, m3 (coupling/uzf.py): what it took, put into the groundwater, kept
        and rejected, its residual and the bound it is held to, and its water at the day's end (a state)."""
        d = self.recharge.uzf.after_solve()
        for k in ("applied", "to_water_table", "storage_change", "rejected", "residual", "closure_bound",
                  "closure_share"):
            L.enter(f"uzf:{k}", d[k])
        L.enter("uzf:in_storage", d["in_storage"])  # a state, m3 at the day's end: not summed

    def _modflow_own_day(self, L, rt):
        """MODFLOW 6 at its own steps (round D): each day the one-way links' water is booked and held; on the step's
        last day it's set as the step's mean rates and the step is solved. Held water is its own account, so every
        pair closes each day: sent = received + the change in what's held."""
        to_gw = 0.0
        extra = None
        for site, d in getattr(self, "_site_recharge", []):
            v = site.cell_rates(d, len(self.mf6.cell_area), self.mf6.cell_area) * self.mf6.cell_area
            L.enter(f"site:{site.name}:recharge:sent", float(np.sum(v)))
            to_gw += float(np.sum(v))
            extra = v if extra is None else extra + v
        if self.kettles is not None:
            v = self.kettles.cells()
            L.enter("kettles:sent", float(np.sum(v)))
            to_gw += float(np.sum(v))
            extra = v if extra is None else extra + v
        if self.recharge is not None:
            before = self.recharge.held_volume()
            sent = self.recharge.hold(extra)
            if self.swat is not None:
                L.enter("recharge:sent", sent)
                L.enter("recharge:made", self.recharge.made)
                L.enter("recharge:by_the_map", sent - self.recharge.made)
                to_gw += self._book_delay(L, sent)
            L.enter("recharge:sent_to_groundwater", to_gw)
            L.enter("recharge:held_change", self.recharge.held_volume() - before)
        rt.hold_wells()
        self._mf6_in_step += 1
        days = self.mf6_steps[self._mf6_k]
        if self._mf6_in_step < days:
            return
        # the period's last day: MODFLOW 6 takes its own steps through the period, each at the period's mean rates
        done, totals, worst = 0.0, {}, {}
        while done < days - 1e-9:
            dt = self.mf6.prepare_step()
            self._check_site_rivers()
            if not hasattr(self, "_gw_packages"):
                self._start_takeover()
            if self.recharge is not None:
                self.recharge.release(days)
            rt.release_wells(days)
            self.mf6.solve_day()
            done += dt
            if self.recharge is not None:
                L.enter("recharge:received", self.recharge.received())
            rt.read_step_wells()
            for k, v in self._groundwater_step().items():
                if k.endswith("closure_share"):     # each step's closure; the period books its worst
                    if abs(v) >= abs(worst.get(k, 0.0)):
                        worst[k] = v
                else:
                    totals[k] = totals.get(k, 0.0) + v
        if abs(done - days) > 1e-6:
            raise ValueError(f"MODFLOW 6's steps in period {self._mf6_k + 1} add up to {done} days; the period is "
                             f"{days} days (its TDIS)")
        if self.recharge is not None:
            L.enter("recharge:held_change", -self.recharge.held_volume())
            self.recharge.let_go()
        rt.let_go_wells()
        self._declare_closure(L)
        for k, v in {**totals, **worst}.items():
            L.enter(k, v)
        self._mf6_k += 1
        self._mf6_in_step = 0
        self._mf6_solved = True

    def _groundwater_step(self) -> dict[str, float]:
        """One of MODFLOW 6's own steps' groundwater accounts (``_groundwater_accounts``), m3 over the step."""
        from .ledger import Ledger
        tmp = Ledger()
        declared = getattr(self, "_closure_declared", False)
        self._closure_declared = True                  # declared on the run's ledger, not this one
        try:
            self._groundwater_accounts(tmp)
        finally:
            self._closure_declared = declared
        return {k: tmp.today(k) for k in tmp.rows}

    def _declare_closure(self, L):
        if not getattr(self, "_closure_declared", False):
            tol = self.cfg.mf6_closure_rtol
            L.zero("groundwater:closure_share", atol=tol)
            if len(self._gw_packages) > 1:
                for v, _ in self._gw_packages:
                    L.zero(f"groundwater:{v.model.lower()}:closure_share", atol=tol)
            self._closure_declared = True

    def _surface_day(self, L, rt, d):
        """The surface model's day, and what reads it the same day: steps 4 of ``step``."""
        if self._ps_species:
            self._point_source_loads(L)
        if self._site_loads:
            self._site_point_loads(L)
        rt.apply_swat()
        if self._land_cfg and self.transport:  # the mass with the water onto the fields (after it: see the method)
            self._land_mass_today(L)
        gw_soil = getattr(self, "gw_soil", None)
        if gw_soil is not None:  # yesterday's groundwater, into the soil layers today
            L.enter("gw_soil:due", gw_soil.before_swat())
            if gw_soil.rule == "water_table":  # the layers held below yesterday's water table, a report
                L.enter("gw_soil:held_layers", float(gw_soil.held_count()))
        if self.direct_exchange:
            names = self.sw.names(S.GW_EXCHANGE)
            # same_day: the probe's, the run's SWAT+'s yesterday (the run's own is set after MODFLOW 6's day)
            due = self._probe_due if getattr(self, "same_day", None) is not None else self.due
            self.sw.set(S.GW_EXCHANGE, np.array([due.get(c, 0.0) / DAY for c in names]))
        if self.lakes is not None:  # yesterday's lake leakage, on the reservoirs today
            self.lakes.before_swat()
        if self.kettles is not None:  # each kettle channel's share of today's outflow, taken after routing; none
            # where yesterday's water table reached the depression's floor
            self.kettles.before_swat(self.mf6.head() if self.kettles.has_floor else None)
            if self.kettles.has_floor:
                L.enter("kettles:flooded", float(self.kettles.flooded))
        for sp, sm in self.surface.items():  # the mass with yesterday's gains and groundwater into the soil
            mass, soil = sm.before_swat(self.due if self.direct_exchange else {})
            for c, m in mass.items():
                L.enter(f"transport:{sp}:stream:{c}:mass_set", m)
            if gw_soil is not None:
                L.enter(f"transport:{sp}:gw_soil:due", soil)
        hold = getattr(self, "soil_hold", None)
        if hold is not None:  # soil layers held above freezing under snow, last before SWAT+'s day (soilhold.py)
            L.enter("soil_hold:held_layers", float(hold.before_swat()))
            L.enter("soil_hold:snowy_hrus", float(hold.snowy))
        if getattr(self, "plant_cn", None) is not None:  # the day's curve numbers from the plant-ET retention
            L.enter("plant_et_cn:frozen_hrus",
                    float(self.plant_cn.before_swat(hold.layers if hold is not None else ())))
            L.enter("plant_et_cn:cn_mean", float(np.mean(self.plant_cn.cn)))
        self.swat.update()
        if getattr(self, "plant_cn", None) is not None:  # the retention carried to the day's end (subbasin.f)
            self.plant_cn.after_swat()
            L.enter("plant_et_cn:surface_not_run", float(self.plant_cn.skipped))  # wetlands, paddies: S kept
        rt.read_swat()
        if self.kettles is not None:  # what SWAT+ took from the kettle channels, for MODFLOW 6's day
            L.enter("kettles:taken", self.kettles.after_swat())
            L.enter("kettles:due", self.kettles.due)
            for c, v in self.kettles.by_class().items():
                L.enter(f"kettles:{c}:taken", v)
        if getattr(self, "channel_water", None) is not None and getattr(self, "same_day", None) is None:
            # each channel's day closed (channels.py); with a probe, after the run's own day (_enter_exchange_same_day)
            self.channel_water.day(L, (self.start + dt.timedelta(days=d)).isoformat())
        if self._site_loads:
            self._site_point_received(L)
        if getattr(self, "_sed_channels", None):
            self._site_sediment_read(L)
        if self._land_cfg and self.surface:
            self._land_mass_read(L)
        for tr in self.transfers.values():
            if kind(tr.frm)[0] != "well":  # (a well's after MODFLOW 6's day, B9)
                tr.after_surface(L)
        if self._held:
            self._held_returns(L, rt)
        if self.lakes is not None:
            self.lakes.after_swat()
        if self.native_irrigation is not None:  # what SWAT+'s irrigation took from its channels and reservoirs
            self.native_irrigation.day(L)
        if self.irrigation is not None:  # the day's irrigation, pumped from MODFLOW 6's wells today
            self._irrigate(L, rt)
        if gw_soil is not None:
            L.enter("gw_soil:received", gw_soil.received())
            if gw_soil.rule == "water_table":
                L.enter("gw_soil:not_taken", gw_soil.not_taken)  # back to MODFLOW 6 as recharge today
                runoff, pond = gw_soil.saturation_excess()
                L.enter("soil:saturation_excess", runoff)  # part of SWAT+'s surface runoff
                L.enter("soil:saturation_excess_to_ponds", pond)  # a paddy's or wetland's, into its ponded water
        if getattr(self, "hru_water", None) is not None:
            self.hru_water.day()
        for sp, sm in self.surface.items():
            soil = sm.after_swat(list(self.due))
            if gw_soil is not None:
                L.enter(f"transport:{sp}:gw_soil:received", soil)
        if self.direct_exchange:
            got = dict(zip(self.sw.names(S.GW_EXCHANGE), self.sw.get(S.GW_EXCHANGE) * DAY))
            self._exchanged = {c: got[c] for c in self.due}

        reads = {}  # SWAT+'s day, read once for every species
        for s in self.salt.values():  # the land and the streams, from SWAT+'s day (salt.py)
            s.after_surface(L, self.start + dt.timedelta(days=d), reads)
        if self.transfers:
            self._transfers_after(L)

    def _kettles(self, cfg):
        """``[kettles]``: each kettle channel's share of its outflow taken out of SWAT+'s routing and set on its
        depression's cells in the recharge package, the same day (coupling/kettles.py). Calibration's shares (model
        ``kettles``, target the class) over the config's."""
        from .coupling import kettles as KT
        if self.recharge is None:
            raise ValueError("[kettles] puts the water in [recharge]'s package; this run has no recharge link")
        k = cfg.kettles
        depressions = KT.read_depressions(k["depressions"])
        shares = dict(k["share"])
        for q in self.parameters:
            if q.model == "kettles":
                if q.target not in shares:
                    raise ValueError(f"parameter {q.name}: no [kettles] share for class {q.target!r} (target is a "
                                     f"class: {sorted(shares)})")
                if not 0.0 <= q.value <= 1.0:
                    raise ValueError(f"parameter {q.name}: a share is 0 to 1; got {q.value}")
                shares[q.target] = q.value
        amap = AreaMap.from_csv(k["map"], [d[0] for d in depressions], self.mf6.node)
        amap.check(self.mf6.cell_area)
        self.kettles = KT.KettleLink(self.swat, self.sw, depressions, amap, shares, len(self.mf6.cell_area),
                                     exchange=self.direct_exchange)
        off = np.setdiff1d(self.kettles.nodes(), self.mf6.package_nodes(cfg.recharge_package))
        if len(off):
            raise ValueError(f"[kettles] {len(off)} of the depressions' cells have no entry in MODFLOW 6's "
                             f"{cfg.recharge_package} package")
        L = self.ledger
        # SWAT+ took its share of each channel's outflow (float32 reads); the cells got all of it; MODFLOW 6 took it
        L.pair("kettles:due", "kettles:taken", rtol=FLOAT32)
        L.pair("kettles:taken", "kettles:sent")
        self._recharge_senders.append("kettles:sent")

    def _riparian(self, cfg):
        """``[riparian_et]``: SWAT+'s side now, MODFLOW 6's on the first day (coupling/riparian.py). The package's
        cells were read when it was written into the run's copy."""
        rp = cfg.riparian_et
        cells = getattr(self, "_riparian_cells", None) or RP.read_cells(rp["cells"])
        self.riparian = RP.RiparianET(self.sw, self.ground_map, cells, rp["width_m"], rp["extinction_depth"],
                                      rp["package"], rp.get("leaf_on"))
        # EVT takes at most its rate times the cell's area, which is the day's demand: a day above it stops the run
        self.ledger.zero("riparian_et:above_demand_share", atol=RP.ABOVE_ATOL)

    def _attach_riparian(self):
        self.riparian.attach(self.mf6)
        for note in self.riparian.notes:
            warnings.warn(f"[riparian_et] {note}", EX.TakeoverNote, stacklevel=2)

    def _modflow_day(self, L, rt):
        self.mf6.prepare_day()
        self._check_site_rivers()
        if self.riparian is not None and self.riparian.mf6 is None:
            self._attach_riparian()
        if self.cfg.exchange and self.exchange is None:
            self._build_hec_exchange() if self.hec_links is not None else self._build_exchange()
            if self.exchange is not None and getattr(self, "_saved_limit", None) is not None:
                self.exchange.set_limit_state(self._saved_limit)  # where a restart's first day's limit starts
        if not hasattr(self, "_gw_packages"):
            self._start_takeover()
        if getattr(self.recharge, "uzf", None) is not None:  # a restart's waves, once MODFLOW 6 reset them
            self.recharge.uzf.before_day()
        back = None
        if self.gw_soil is not None and self.gw_soil.rule == "water_table":
            back = self.gw_soil.returned  # the groundwater SWAT+'s soil didn't take today, on its cells
            L.enter("gw_soil:returned", 0.0 if back is None else float(np.sum(back)))
        for site, day in getattr(self, "_site_recharge", []):  # nested sites' recharge, m3 per cell
            rates = site.cell_rates(day, len(self.mf6.cell_area), self.mf6.cell_area)
            v = rates * self.mf6.cell_area
            L.enter(f"site:{site.name}:recharge:sent", float(np.sum(v)))
            back = v if back is None else back + v
            self._site_cells.append((site, v))
        if self.kettles is not None:  # the kettles' water on their depressions' cells, m3 per cell
            v = self.kettles.cells()
            L.enter("kettles:sent", float(np.sum(v)))
            back = v if back is None else back + v
        if self.recharge is not None:
            sent = self.recharge.transfer(back)
        if self.recharge is not None and not isinstance(self.recharge, RC.SitesRecharge):  # the surface model's
            # recharge, or HEC-HMS's
            L.enter("recharge:sent", sent)
            L.enter("recharge:made", self.recharge.made)
            L.enter("recharge:by_the_map", sent - self.recharge.made)
            if getattr(self.recharge, "uzf", None) is not None:  # [recharge.uzf]: UZF's cells' share, the package's
                L.enter("recharge:to_uzf", self.recharge.to_uzf)
                L.enter("recharge:to_rch", self.recharge.to_rch)
            self._book_delay(L, sent)
        if self.aquifer_check is not None:
            L.enter("recharge:swat_aquifers", float(np.sum(self.sw.get(RC.RECHARGE) * DAY * self.aquifer_check)))
            L.enter("recharge:precision", float(np.sum(np.abs(self.sw.get(RC.PERCOLATION)) * DAY * self.aquifer_bound)))
        if self.transport:
            self._transport_day(L)
        rt.apply_wells()
        if self.lakes is not None:
            self.lakes.before_solve()
        if self.cfg.rivers:
            self._rivers_day()
        limit = None
        sfr = self.exchange is not None and self.exchange.kind == "sfr"
        on = self.exchange is not None and self.cfg.exchange.get("limit", True)
        if self.hec_links is not None:
            self._hec_stages()   # HEC-RAS's water surface today, where a link takes it
            if on:   # each link's water for today's limit, less what it owes (coupling/hec_exchange.py)
                side = {c: HX.side(L, self.due[c], self.hec_links[c]) for c in self.due}
                limit = self.exchange.limit(self._hec_available(side, L))
        elif self.exchange is not None and (sfr or on or self.stage_today):
            # what each channel has without today's exchange, which won't be there tomorrow when this one is taken:
            # SFR's inflow, or RIV's limit (a losing reach takes no more than its channel carries, exchange.limit)
            # less what the channel still owes: the loss SWAT+ couldn't supply today, due again tomorrow
            # (_enter_exchange)
            flow = dict(zip(self.sw.names(S.QOUT), self.sw.get(S.QOUT) * DAY))
            if getattr(self, "same_day", None) is not None:
                # the probe's flow and the exchange it carried, and what the run's channels owe from before, which
                # they give today: today's loss comes out of the rest (coupling/sameday.py)
                side = {c: (self._exchanged[c], max(-self.due[c], 0.0)) for c in self.due}
            else:
                side = {c: self._exchange_side(L, c) for c in self.due}
            available = {c: max(flow[c] - applied - owed, 0.0) for c, (applied, owed) in side.items()}
            if sfr:
                depth = None
                if self.exchange._stage:  # B: the stage from SWAT+'s depth for the day just run
                    depth = dict(zip(self.sw.names(S.DEPTH), self.sw.get(S.DEPTH)))
                    for c in self.exchange._stage:
                        L.enter(f"exchange:{c}:sfr_depth_m", float(depth[c]))
                self.exchange.set_inflow(available, depth)
                for c, v in available.items():
                    L.enter(f"exchange:{c}:sfr_inflow", v)
            if not sfr or self.exchange.lakes is not None:  # SFR's lakes have a limit of their own
                today = None
                if self.stage_today:  # the day's stage with today's exchange in it (exchange.depth_today)
                    depth = dict(zip(self.sw.names(S.DEPTH), self.sw.get(S.DEPTH)))
                    chans = self.exchange.map.channels
                    if self.exchange.network is None:  # SWAT+'s routing, read once (temperature._links)
                        self._check_maps_agree()
                        from .temperature import _links
                        lk = _links(self.folder / "swatplus")
                        self.exchange.network = XC.network(chans, lk.down, lk.order, self.exchange.map.entry_channel,
                                                           set(lk.down) - set(lk.channels))
                    today = XC.StageToday(
                        base=self.exchange._rbot + float(self.cfg.rivers.get("bed_thickness", 1.0)),
                        flow=np.array([flow[c] for c in chans]), depth=np.array([float(depth[c]) for c in chans]),
                        applied=np.array([side[c][0] for c in chans]),
                        exponent=float(self.cfg.rivers.get("rating_exponent", XC.RATING_EXPONENT)))
                limit = self.exchange.limit(available if on else dict.fromkeys(available, np.inf), today)
        if self.gw_soil is not None:
            if self.gw_soil.mf6 is None:
                self.gw_soil.attach(self.mf6)
                for note in self.gw_soil.notes:
                    warnings.warn(f"[groundwater_to_soil] {note}", EX.TakeoverNote, stacklevel=2)
            self.gw_soil.before_solve()
        if self.riparian is not None:  # the strip's share of the unmet demand SWAT+'s day just run left
            L.enter("riparian_et:demand",
                    self.riparian.before_solve((self.start + dt.timedelta(days=self.day)).month))
        self.mf6.solve_day(limit)
        if limit is not None:
            if self.stage_today and self.exchange.depth_today is not None:  # m, each channel's depth in its stage
                for c, d in self.exchange.depth_today.items():
                    L.enter(f"exchange:{c}:stage_depth_m", d)
            if not sfr:
                for c, d in self.exchange.lowered.items():
                    L.enter(f"exchange:{c}:stage_lowered_m", d)
            if self.exchange.lakes is not None:
                for c, d in self.exchange.lake_lowered.items():
                    L.enter(f"exchange:{c}:lake_stage_lowered_m", d)
            self.exchange.end_day()
        if self.recharge is not None:
            L.enter("recharge:received", self.recharge.received())
            if getattr(self.recharge, "uzf", None) is not None:  # SitesRecharge (no surface model) has none
                self._book_uzf(L)
        if isinstance(self.mf6, Models) and self.recharge is not None:  # each coupled model's share
            for v in self.mf6.views:
                if v.has_package(self.cfg.recharge_package):
                    L.enter(f"recharge:received:{v.model.lower()}", float(v.simvals(self.cfg.recharge_package).sum()))
        if self.lakes is not None:
            self._lakes_day(L)
        if self.gw_soil is not None:
            sent, at_bottom = self.gw_soil.after_solve()
            L.enter("gw_soil:sent", sent)                  # out of MODFLOW 6 today, into SWAT+'s soil tomorrow
            L.enter("gw_soil:to_bottom_layer", at_bottom)  # of it, from cells whose water table is below the HRU's profile
            if self.gw_soil.rule == "drain" and self.gw_soil.cap == "room":
                L.enter("gw_soil:drains_raised", float(self.gw_soil.raised))
            if self.gw_soil.rule == "water_table" and self.gw_soil.cap == "room":  # the drain cut to the room
                L.enter("gw_soil:drains_limited", float(self.gw_soil.limited))
                L.enter("gw_soil:drains_closed", float(self.gw_soil.closed))
            if self.gw_soil.land_top:  # the soil band's storage in both models at the day's end, m3: a report
                L.enter("gw_soil:overlap", self.gw_soil.overlap)
            if self.gw_soil.pieces:  # each piece's water today, into the per-row report's totals
                self.gw_soil.tally((self.start + dt.timedelta(days=self.day)).month)
        if self.riparian is not None:  # out of the aquifer as ET, positive
            L.enter("riparian_et:taken", self.riparian.after_solve())
            L.enter("riparian_et:above_demand_share", self.riparian.above_demand_share())
        rt.read_wells()
        if self.cfg.rivers:
            self._rivers_out()
        self._springs_day(L)   # the sites' springs: today's flow out of their drain cells, at their nodes tomorrow
        if self.hec_links is not None:
            self._enter_exchange(L)
        elif self.cfg.exchange:
            self._enter_exchange(L)
            L.enter("swatplus:aquifer_outflow", float(self.sw.get(S.AQU_OUT).sum()) * DAY)
        self._groundwater_accounts(L)
        if self.areas is not None:
            self._area_budget_day(L)
        if self.transport:
            self._transport_accounts(L)

    def _build_exchange(self):
        """The stream-aquifer exchange, once MODFLOW 6 has read its first day (the packages have their entries)."""
        ex = self.cfg.exchange
        if self._exchange_models():
            return self._build_exchanges()
        mf = self._view(ex.get("model"))  # the model whose package the channels exchange through
        names = self.sw.names(S.QOUT)
        cmap = ChannelMap.from_spec(ex.get("map", ""), self.cfg.folder, mf, ex.get("package", "riv"),
                                    names, channels=list(self.due))
        if cmap.channels != list(self.due):
            raise ValueError(f"exchange map channels {cmap.channels} differ from {list(self.due)}")
        drains = None
        if ex.get("drains"):
            dp = ex["drains"].get("package", "drn")
            drains = (dp, ChannelMap.from_spec(ex["drains"]["map"], self.cfg.folder, mf, dp, names,
                                               channels=list(self.due)))
        if "sfr" in ex and package_type(mf, ex.get("package", "riv")) != "sfr":
            raise ValueError("[exchange] sfr chooses how an SFR package's channels run; this exchange is on a "
                             f"{package_type(mf, ex.get('package', 'riv')).upper()} package")
        lakes = None
        if ex.get("lakes"):
            lp = ex["lakes"]["package"]
            if self.cfg.rivers and self.cfg.rivers.get("package", "riv").lower() == lp.lower():
                raise ValueError(f"[exchange] lakes: [rivers] sets the stages of {lp!r}; a lake's stage is fixed in "
                                 "the package's input")
            check_lake_package(mf, lp, ex.get("package", "riv"), drains[0] if drains else None)
            lakes = (lp, lake_map(ex["lakes"]["map"], self.cfg.folder, mf, lp, names, list(self.due)))
        self.exchange = StreamExchange(mf, ex.get("package", "riv"), cmap, drains, sfr=ex.get("sfr", "route"),
                                       lakes=lakes, stage_tolerance=ex.get("limit_tolerance", STAGE_TOLERANCE_M),
                                       warm_start=ex.get("limit_warm_start", True))
        if any(m == "stage" for m, _ in self.exchange.modes.values()) and not self.sw.has(S.DEPTH):
            raise ValueError("SFR channels at a fixed stage take SWAT+'s channel depth (swatplus-bmi 0.2.0)")
        if self.stage_today and self.exchange.kind != "riv":
            raise ValueError("[rivers] exchange_in_stage = \"today\" sets a river (RIV) exchange's stages; "
                             f"{ex.get('package', 'riv')!r} is {self.exchange.kind.upper()}")
        if self.exchange.kind == "sfr" and ex.get("limit") is False:
            raise ValueError("[exchange] limit = false: SFR limits a reach's loss to what it carries itself; the "
                             "limit is for a river (RIV) package")

    def _build_hec_exchange(self):
        """The exchange to HEC's routes, once MODFLOW 6 has read its first day: its river package's entries mapped to
        the links (exchange.py's ChannelMap and StreamExchange, the links in the channels' place), and the RAS links'
        entries' sections."""
        ex = self.cfg.exchange
        mf = self.mf6
        pkg = ex.get("package", "riv")
        if package_type(mf, pkg) != "riv":
            raise ValueError(f"[exchange] links: {pkg!r} is {package_type(mf, pkg).upper()}; the exchange to HEC's routes "
                             "is through a river (RIV) package (SFR beside HEC isn't built)")
        names = list(self.hec_links)
        cmap = ChannelMap.from_spec(ex["map"], self.cfg.folder, mf, pkg, names, channels=names)
        unmapped = [c for i, c in enumerate(cmap.channels) if not (cmap.entry_channel == i).any()]
        if cmap.channels != names or unmapped:
            raise ValueError(f"[exchange] map: links {unmapped or names} have no river entries in it")
        self.exchange = StreamExchange(mf, pkg, cmap, None, stage_tolerance=ex.get("limit_tolerance", STAGE_TOLERANCE_M),
                                       warm_start=ex.get("limit_warm_start", True))
        if not ex["map"].startswith("all:"):
            self._ras_sections = HX.read_sections(ex["map"], self.cfg.folder, mf.node, mf.package_nodes(pkg),
                                                  self.hec_links)
            bad = sorted(set(self._ras_sections.values()) - set(self.ras.sections)) if self._ras_sections else []
            if bad:
                raise ValueError(f"[exchange] map: sections {bad[:5]} aren't cross sections of HEC-RAS's plan")
        elif any(lk.stage == "ras" for lk in self.hec_links.values()):
            raise ValueError("[exchange] map: a link at HEC-RAS's water surface names each entry's section in a CSV")
        self._hspf_stage = {}
        for i, lk in enumerate(names):   # stage = "hspf": the entries of each link at its reach's depth
            link = self.hec_links[lk]
            if link.stage != "hspf":
                continue
            from .coupling.hspf import parse_route
            reach = parse_route(link.gain)[0]
            if self.hspf.uci.aux1.get(reach, 0) != 1:
                raise ValueError(f"[exchange] link {lk!r}: stage = \"hspf\" takes RCHRES {reach}'s depth, which HSPF "
                                 "computes only with AUX1FG 1 in HYDR-PARM1")
            self._hspf_stage[lk] = (np.flatnonzero(cmap.entry_channel == i), reach, link.bed_thickness)
        self._mesh_links = {}
        for lk in self.hec_links.values():
            if lk.stage != "mesh":
                continue
            ids = self.ras.mesh()[0]
            ml = HX.read_mesh(lk.mesh, self.cfg.folder, mf.node, mf.package_nodes(pkg), lk, ids)
            mapped = {i for i, k in enumerate(cmap.entry_channel) if cmap.channels[k] == lk.name}
            if set(ml.entries) != mapped:
                raise ValueError(f"[exchange] link {lk.name!r}: its mesh map {lk.mesh!r} covers river entries "
                                 f"{sorted(ml.entries)[:5]} and the exchange map gives it {sorted(mapped)[:5]}; "
                                 "each of the link's entries needs its 2D cells")
            self._mesh_links[lk.name] = ml

    def _drains_moved(self) -> bool:
        """Whether the exchange has drains whose moves into a coupled channel's reaches are cut, their water the
        channel's (exchange.sfr_problems)."""
        ex = self.exchange
        return ex is not None and any(getattr(p, "_drains_in", {}) for p in getattr(ex, "parts", [ex]))

    def _exchange_models(self) -> list[str]:
        """With several groundwater models coupled, the models the exchange's maps name, if more than one: the
        streams then run through each model's package (``StreamExchanges``). A row of the rivers' map without a model
        is the first model's. A model the drains' or lakes' map alone names counts too, unless ``[exchange] model``
        keeps the exchange in one."""
        ex = self.cfg.exchange
        spec = ex.get("map", "")
        if not isinstance(self.mf6, Models) or not spec or spec.startswith("all:"):
            return []
        named = {m or self.mf6.model for m in self._map_models(spec)}
        if len(named) > 1 or "model" not in ex:
            for other in ("drains", "lakes"):
                if ex.get(other) and not ex[other]["map"].startswith("all:"):
                    named |= self._map_models(ex[other]["map"]) - {""}
        models = [m for m in self.mf6.names if m in named]
        if named - set(models):
            raise ValueError(f"exchange map: models {sorted(m.lower() for m in named - set(models))} aren't coupled")
        return models if len(models) > 1 else []

    def _map_models(self, spec: str) -> set[str]:
        """The models a map's rows name, upper case ("" for a row without one)."""
        import csv
        with open(self.cfg.folder / spec, newline="") as f:
            return {(r.get("model") or "").strip().upper() for r in csv.DictReader(f)}

    def _build_exchanges(self):
        """The stream exchange through each coupled model's package, its channels mapped there. A channel through a
        river package may be in several models, its drains and lakes in any of them (docs/design/
        cross-model-channels.md); through SFR it is in one, and the mover between the models is lined up and cut as
        a connection between channels is (exchange.sfr_problems, ``others``)."""
        ex = self.cfg.exchange
        pkg, names = ex.get("package", "riv"), self.sw.names(S.QOUT)
        views = [self.mf6.view_of(m) for m in self._exchange_models()]
        first, due = self.mf6.model, list(self.due)
        with_package = [v for v in views if v.has_package(pkg)]
        if not with_package:
            raise ValueError(f"[exchange]: no coupled model has a package {pkg!r}")
        sfr = package_type(with_package[0], pkg) == "sfr"
        rivers = self._map_models(ex["map"])
        maps = []
        for v in views:
            if v in with_package or v.model in rivers or (v.model == first and "" in rivers):
                maps.append(ChannelMap.from_spec(ex["map"], self.cfg.folder, v, pkg, names, channels=due,
                                                 first_model=first))
            else:  # no river package, nor rows for one: its drains or lakes are its channels' only tie
                maps.append(ChannelMap([], np.zeros(0, dtype=int)))
        if sfr:
            models = {c: [v.model.lower() for v, m in zip(views, maps) if c in m.channels] for c in due}
            if shared := {c: m for c, m in models.items() if len(m) > 1}:
                raise ValueError(split_sfr(shared))
        parts = []
        sfr_maps = {(w.model.lower(), pkg.lower()): m for w, m in zip(views, maps)}
        for v, cmap in zip(views, maps):
            others = {k: m for k, m in sfr_maps.items() if k[0] != v.model.lower()}
            drains = lakes = None
            dp = ex["drains"].get("package", "drn") if ex.get("drains") else None
            lp = ex["lakes"]["package"] if ex.get("lakes") else None
            for what, p in (("drains", dp), ("lakes", lp)):
                if p is not None and not v.has_package(p) and not ex[what]["map"].startswith("all:") \
                        and v.model in {m or first for m in self._map_models(ex[what]["map"])}:
                    raise ValueError(f"[exchange] {what}: the map has rows in {v.model.lower()}, which has no package "
                                     f"{p!r}")
            dp = dp if dp is not None and v.has_package(dp) else None
            lp = lp if lp is not None and v.has_package(lp) else None
            if not sfr:  # the channels of its drains and lakes too, whose river entries may all be in another model
                tied = {c for what, p in (("drains", dp), ("lakes", lp)) if p is not None
                        for c in ChannelMap.from_spec(ex[what]["map"], self.cfg.folder, v, p, names,
                                                      first_model=first).channels}
                cmap = ChannelMap(cmap.channels + [c for c in due if c in tied and c not in cmap.channels],
                                  cmap.entry_channel)
            if dp is not None:  # each model's drains
                dmap, extra = part_map(ex["drains"]["map"], self.cfg.folder, v, dp, names, cmap.channels, first)
                if extra:
                    raise ValueError(f"[exchange] drains: {v.model.lower()}'s drains seep to {', '.join(extra)}, "
                                     "whose reaches are in another model; through SFR a drain seeps to a channel of "
                                     "its own model")
                drains = (dp, dmap)
            if lp is not None:  # each model's lakes at a fixed stage
                if self.cfg.rivers and self.cfg.rivers.get("package", "riv").lower() == lp.lower():
                    raise ValueError(f"[exchange] lakes: [rivers] sets the stages of {lp!r}; a lake's stage is "
                                     "fixed in the package's input")
                check_lake_package(v, lp, pkg, dp)
                lakes = (lp, lake_map(ex["lakes"]["map"], self.cfg.folder, v, lp, names, cmap.channels,
                                      first_model=first))
            parts.append(StreamExchange(v, pkg if v in with_package else None, cmap, drains,
                                        sfr=ex.get("sfr", "route"), others=others, lakes=lakes,
                                        stage_tolerance=ex.get("limit_tolerance", STAGE_TOLERANCE_M),
                                        warm_start=ex.get("limit_warm_start", True)))
        if ex.get("drains") and all(p.drains is None for p in parts):
            raise ValueError(f"[exchange] drains: no coupled model has a package {ex['drains'].get('package', 'drn')!r}")
        if ex.get("lakes") and all(p.lakes is None for p in parts):
            raise ValueError(f"[exchange] lakes: no coupled model has a package {ex['lakes']['package']!r}")
        self.exchange = StreamExchanges(parts)
        if sorted(self.exchange.channels) != sorted(due):
            raise ValueError(f"exchange map channels {self.exchange.channels} differ from {due}")
        for c, models in self.exchange.shared.items():  # each model's part of the channel's exchange
            self.ledger.pair(f"exchange:{c}:to_stream", [f"exchange:{c}:to_stream:{m}" for m in models])
        if self.stage_today:
            raise ValueError("[rivers] exchange_in_stage = \"today\" takes one groundwater model's exchange (yet)")
        if any(m == "stage" for m, _ in self.exchange.modes.values()) and not self.sw.has(S.DEPTH):
            raise ValueError("SFR channels at a fixed stage take SWAT+'s channel depth (swatplus-bmi 0.2.0)")

    def _coupled_entries(self, mf) -> dict[str, tuple[np.ndarray, list[str]]]:
        """Each package with flows (SIMVALS) of one coupled groundwater model (``mf``, its view), by upper-case name,
        with a mask of the entries a link sets and the links that set them. Entries no link sets are the model's
        (coupling/existing.py)."""
        pkgs = EX.flow_packages(mf)
        ex = self.exchange
        several = isinstance(self.mf6, Models)
        out = {}
        for p in pkgs:
            n = mf.nbound(p)
            m = np.zeros(n, bool)
            links: list[str] = []

            def take(sel, what, m=m, links=links):
                sel = np.asarray(sel, bool)
                if sel.any():
                    m[sel] = True
                    links.append(what)

            if p == self.cfg.recharge_package.upper() and self.recharge is not None:
                take(np.ones(n, bool), "recharge from SWAT+" if self.swat is not None else
                     "recharge from HEC-HMS" if isinstance(self.recharge, RC.HmsRecharge) else "recharge from SWMM sites")
            for part in (getattr(ex, "parts", [ex]) if ex is not None else []):
                if part.mf6 is mf and p == (part.package or "").upper():
                    modes = [m for m, _ in part.modes.values()]
                    how = (f" (routed: {modes.count('route')} channels, at SWAT+'s stage: {modes.count('stage')})"
                           if "stage" in modes else "")
                    take(part.map.entry_channel[:n] >= 0, ("stream exchange with HEC's routes" if self.hec_links
                                                           else "stream exchange with SWAT+'s channels") + how)
                if part.mf6 is mf and part.drains and p == part.drains[0].upper():
                    take(part.drains[1].entry_channel[:n] >= 0, "seepage to SWAT+'s channels")
                for entries in getattr(part, "_drains_in", {}).values():
                    for model, package, i in entries:
                        if model == mf.model.upper() and package == p:
                            sel = np.zeros(n, bool)
                            sel[i] = True
                            take(sel, "seepage to SWAT+'s channels through the mover (cut)")
                if part.mf6 is mf and getattr(part, "lakes", None) and p == part.lakes[0].upper():
                    take(part.lakes[1].entry_channel[:n] >= 0, "lakes at a fixed stage, through SWAT+'s channels")
            if self.gw_soil is not None and p == self.gw_soil.package.upper():
                take(np.ones(n, bool), "groundwater up into SWAT+'s soil")
            uzf = getattr(self.recharge, "uzf", None)
            if uzf is not None and uzf.mf6 is mf and p == uzf.package:
                take(np.ones(n, bool), "the unsaturated zone (UZF), SWAT+'s percolation as its infiltration")
            if self.riparian is not None and p == self.riparian.package.upper():
                take(np.ones(n, bool), "riparian groundwater ET, the strip's share of SWAT+'s unmet demand")
            for lk, s, v in zip(self.cfg.lakes, self.lakes.conn if self.lakes is not None else [],
                                self.lakes.views if self.lakes is not None else []):
                if v is mf and p == lk.package.upper():
                    sel = np.zeros(n, bool)
                    sel[s] = True
                    how = "active within the day (A)" if lk.form == "active" else "at a fixed stage (B)"
                    take(sel, f"lake {lk.lake}'s exchange with SWAT+'s reservoir {lk.reservoir}, {how}")
            wells, named = self._users_entries(mf, p, n, self.router.wells)
            ground, gnamed = self._users_entries(mf, p, n, self.router.grounds)
            take(wells | ground, "users' wells: " + ", ".join(named + [f"{g} (to the ground)" for g in gnamed]))
            for site in getattr(self, "sites", []):   # a site's springs: its mapped drain cells into its SWMM nodes
                link = getattr(site, "springs", None)
                for v, entries, _, _ in (link.parts or []) if link is not None else []:
                    if v is not mf or p != site.cfg.springs.package.upper() or not entries.size:
                        continue
                    sel = np.zeros(n, bool)
                    sel[entries] = True
                    if (m & sel).any():
                        raise ValueError(f"site {site.name}: springs: {int((m & sel).sum())} of its cells' entries "
                                         f"in {p.lower()} are another link's too ({', '.join(links)}); a drain "
                                         "cell's water goes one way")
                    take(sel, f"site {site.name}'s springs, into its SWMM nodes")
            out[p] = (m, links)
        return out

    def _users_entries(self, mf, p: str, n: int, routes: dict) -> tuple[np.ndarray, list[str]]:
        """The entries of package ``p`` (upper case, ``n`` entries) of one coupled model (``mf``, its view) that the
        routes' wells set (``routes``: the router's wells or its returns to the ground), and the routes'
        names."""
        several = isinstance(self.mf6, Models)
        wells = np.zeros(n, bool)
        named = []
        for name, (pkg, node) in routes.items():
            if pkg.upper() != p:
                continue
            if isinstance(node, tuple):  # a multi-aquifer well: its connections
                if self._view(node[2]) is mf:
                    wells[mf.maw_connections(p, node[1])] = True
                    named.append(name)
                continue
            v, local = self.mf6.model_of(node) if several else (self.mf6, node)
            if v is not mf:
                continue
            try:
                wells[mf.entry(p, local)] = True
            except ValueError:  # listed under the well by the start-up; refused by the router in a run
                continue
            named.append(name)
        return wells, named

    def _start_takeover(self):
        """What Basin Ledger takes over in MODFLOW 6 and what it leaves as the model's (coupling/existing.py), once the
        packages have their entries: ``self.takeover``, one row per package (``<model>/<package>`` with several
        models coupled). What would count water twice stops the start-up; what a reviewer should know is a warning
        (a check's notes)."""
        views = self._views()
        several = len(views) > 1
        coupled_names = {v.model for v in views}
        self._gw_packages = []  # (view, {package: mask of the entries a link sets})
        self.takeover = []
        notes, bad = [], []
        for v in views:
            coupled = self._coupled_entries(v)
            self._gw_packages.append((v, {p: m for p, (m, _) in coupled.items()}))
            rows = EX.roles(v, coupled)
            if several:
                for r in rows:
                    r.package = f"{v.model.lower()}/{r.package}"
            self.takeover += rows
        cover = {}  # each recharge package left as the model's, against SWAT+'s recharge map (cells covered)
        if self.recharge is not None:
            m = self.recharge.map
            share = np.bincount(m.node, weights=m.area, minlength=len(self.mf6.cell_area)) / self.mf6.cell_area
            for i, v in enumerate(views):
                off = int(self.mf6.offset[i]) if several else 0
                for r in self.takeover:
                    name = r.package.split("/")[-1]
                    mine = r.package.startswith(f"{v.model.lower()}/") if several else True
                    if mine and r.type == "rch" and not r.taken:
                        n = v.package_nodes(name)
                        cover[r.package] = EX.recharge_cover(share, np.where(n >= 0, n + off, n),
                                                             v.entry_multipliers(name), self.mf6.cell_area)
        bad, notes = EX.problems(self.takeover, self.gw_soil is not None, cover, surface=self.swat is not None,
                                 linked=self.recharge is not None,
                                 source="HEC-HMS's recharge" if isinstance(self.recharge, RC.HmsRecharge)
                                 else "the sites' recharge")
        if self.riparian is not None and self.riparian.mf6 is not None:  # a model's own EVT on a riparian cell
            bad += EX.riparian_problems(self.takeover, self.mf6, self.riparian.nodes, self.riparian.package)
        # other groundwater models of the simulation: what crosses to one not coupled is water from or to outside;
        # between coupled models it stays inside the groundwater
        for v in views:
            for name, other, sign in v.exchanges():
                if other.upper() not in coupled_names:
                    notes.append(f"{name.lower()}: groundwater to and from {other}, another model of the simulation "
                                 "that Basin Ledger doesn't couple, booked as from or to outside")
                elif sign > 0:
                    notes.append(f"{name.lower()}: groundwater between {v.model.lower()} and {other}, both coupled: "
                                 f"inside the groundwater (groundwater:exchange:{name.lower()}, positive into "
                                 f"{v.model.lower()})")
        if self.exchange is not None and any(m == "stage" for m, _ in self.exchange.modes.values()):
            routed = [c for c, (m, _) in self.exchange.modes.items() if m == "route"]
            notes.append(f"{self.exchange.package}: channels routed by SFR (A): {', '.join(routed) or 'none'}")
            for c, (m, why) in self.exchange.modes.items():
                if m == "stage":
                    notes.append(f"{self.exchange.package}: channel {c} at a fixed stage from SWAT+'s depth (B): "
                                 + "; ".join(w.split(": ", 1)[-1] for w in why))
        for c, models in getattr(self.exchange, "shared", {}).items():
            notes.append(f"exchange: channel {c} is in {' and '.join(models)}: one exchange, and one limit on what it "
                         f"loses, over them (each model's part: exchange:{c}:to_stream:<model>)")
        if self.cfg.rivers:
            notes.append(f"{self.cfg.rivers.get('package', 'riv')}: [rivers] sets its stage from the surface model's "
                         "depth; its flow stays the model's")
        for n in notes:
            warnings.warn(n, EX.TakeoverNote, stacklevel=2)
        if bad:
            raise ValueError("MODFLOW 6's own packages would count water twice:\n- " + "\n- ".join(bad))

    def _budget_areas(self, cfg: C.ExampleConfig, swat_dir):
        """``[budget] areas``: the areas' cells (budget.py), at start-up."""
        from .budget import build_areas
        if self.mf6 is None:
            raise ValueError("[budget] areas are budgets of MODFLOW 6's groundwater; they need [modflow6]")
        if isinstance(self.mf6, Models):
            raise ValueError("[budget] areas are built on one groundwater model, not several coupled together (yet)")
        hru_map = getattr(self, "ground_map", None) if cfg.recharge_source == "hru" else None
        self.areas = build_areas(cfg.budget_areas, self.mf6, swat_dir, hru_map)
        for note in self.areas.notes:
            warnings.warn(f"[budget] {note}", EX.TakeoverNote, stacklevel=2)

    def _budget_term(self, p: str) -> str:
        """Which of an area's terms a package's flows are (budget.py): by the link that sets it, then by its type."""
        from .coupling.exchange import package_type
        t = package_type(self.mf6, p)
        if self.gw_soil is not None and p == self.gw_soil.package.upper():
            return "soil_drains"
        if self.riparian is not None and p == self.riparian.package.upper():
            return "riparian_et"
        if getattr(self.recharge, "uzf", None) is not None and p == self.recharge.uzf.package:
            return "recharge"  # [recharge.uzf]: UZF's flow into the groundwater is SWAT+'s recharge, arrived
        lakes = {lk.package.upper() for lk in self.cfg.lakes}
        for part in (getattr(self.exchange, "parts", [self.exchange]) if self.exchange is not None else []):
            if getattr(part, "lakes", None):
                lakes.add(part.lakes[0].upper())
        if p in lakes or t == "lak":
            return "lakes"
        return {"rch": "recharge", "riv": "rivers", "sfr": "rivers", "drn": "drains", "wel": "wells",
                "maw": "wells"}.get(t, t)

    def _build_area_budget(self):
        """Each area's budget (budget.AreaBudget), once MODFLOW 6 has read its first day: the grid's connections and
        each package's term. A GWF-GWF exchange's flow into the model's cells isn't built yet, and is refused."""
        from .budget import CLOSURE_ATOL, AreaBudget
        mf = self.mf6
        if mf.exchanges():
            raise ValueError("[budget] areas: the model exchanges groundwater with another model of the simulation "
                             "(GWF-GWF), whose flow into its cells isn't in an area's budget yet")
        ia, ja, horizontal = mf.connections()
        self.area_budget = AreaBudget(self.areas.names, self.areas.node, ia, ja, horizontal)
        self._budget_terms = {p: self._budget_term(p) for p in EX.flow_packages(mf)}
        self._budget_storage = [v for v in ("STRGSY", "STRGSS") if mf._try(v, mf.model, "STO") is not None]
        for a in self.areas.names:
            self.ledger.zero(f"budget:{a}:closure_share", atol=CLOSURE_ATOL)

    def _area_budget_day(self, L):
        """The day's budget of each area, m3, into the ledger (``budget:<area>:<term>``)."""
        if self.area_budget is None:
            self._build_area_budget()
        mf = self.mf6
        terms: dict[str, list] = {}
        for v in self._budget_storage:
            terms["storage_sy" if v == "STRGSY" else "storage_ss"] = [(np.arange(mf.nodes), mf.get(v, mf.model, "STO"))]
        routes = {"users_wells": self.router.wells, "users_ground": self.router.grounds}
        for p, t in self._budget_terms.items():
            q, nodes = mf.simvals(p), mf.package_nodes(p)
            if t == "wells":  # users' wells and returns to the ground apart from the model's own
                own = np.ones(len(q), bool)
                for k, r in routes.items():
                    if r:  # a term for users' wells (returns) wherever the run has some, every day the same terms
                        sel, _ = self._users_entries(mf, p, len(q), r)
                        own &= ~sel
                        terms.setdefault(k, []).append((nodes[sel], q[sel]))
                terms.setdefault("wells", []).append((nodes[own], q[own]))
            else:
                terms.setdefault(t, []).append((nodes, q))
        for a, accounts in self.area_budget.day(mf.flowja(), terms).items():
            for k, x in accounts.items():
                L.enter(f"budget:{a}:{k}", x)

    def _groundwater_accounts(self, L):
        """Every flow in or out of the groundwater that no link carries, by package (water from or to outside the
        coupled models: fixed or general heads, drains and rivers not coupled, recharge packages Basin Ledger
        doesn't set, and what crosses to a groundwater model of the simulation that isn't coupled, by its GWF-GWF
        exchange), the release from storage, and the closure, all in m3 for the day. Positive is into the aquifer.
        With several models coupled, each model's accounts are under ``<model>/``, a GWF-GWF exchange between two of
        them is booked once, inside the groundwater (``groundwater:exchange:<name>``), and each model's closure is
        checked as well as the whole's. The closure is checked every day, against the day's gross flow."""
        several = len(self._gw_packages) > 1
        coupled_names = {v.model for v, _ in self._gw_packages}
        if not getattr(self, "_closure_declared", False):
            tol = self.cfg.mf6_closure_rtol
            L.zero("groundwater:closure_share", atol=tol)
            if several:
                for v, _ in self._gw_packages:
                    L.zero(f"groundwater:{v.model.lower()}:closure_share", atol=tol)
            self._closure_declared = True
        net_all = gross_all = sto_all = 0.0
        for mf, pkgs in self._gw_packages:
            pre = f"{mf.model.lower()}/" if several else ""
            net = gross = 0.0
            for p, m in pkgs.items():
                q = mf.simvals(p)
                if len(q) > len(m):
                    # a package left as the model's that has more entries in a later stress period (wells added
                    # year by year, as in the Northern Trinity GAM): the new entries are the model's as well; a
                    # package a link sets keeps its first day's entries, or the link would miss the new ones
                    if m.any():
                        raise ValueError(f"MODFLOW 6's {pre}{p.lower()} has {len(q)} entries today, {len(m)} on the "
                                         "first day, and a link sets some of them: its entries must stay as they are")
                    m = pkgs[p] = np.zeros(len(q), bool)
                L.enter(f"groundwater:boundary:{pre}{p.lower()}", float(q[~m[: len(q)]].sum()))
                net += float(q.sum())
                gross += float(np.abs(q).sum())
            for name, other, sign in mf.exchanges():
                q = float(mf.exchange_flow(name, sign).sum())
                if other.upper() not in coupled_names:
                    L.enter(f"groundwater:boundary:{pre}{name.lower()}", q)
                elif sign > 0:
                    L.enter(f"groundwater:exchange:{name.lower()}", q)
                net += q
                gross += abs(q)
            sto = 0.0
            for v in ("STRGSS", "STRGSY"):
                try:
                    x = mf.get(v, mf.model, "STO")
                except Exception:  # noqa: BLE001, S112  (a steady model has no storage)
                    continue
                sto += float(np.sum(x)) * (mf.step_days if mf.step_days != 1.0 else 1.0)
            if several:
                L.enter(f"groundwater:{mf.model.lower()}:storage_release", sto)
                L.enter(f"groundwater:{mf.model.lower()}:closure_share", (net + sto) / max(gross + abs(sto), 1.0))
            net_all, gross_all, sto_all = net_all + net, gross_all + gross, sto_all + sto
        L.enter("groundwater:storage_release", sto_all)  # MODFLOW 6's STRGSS + STRGSY: positive is released into the flow
        # against the day's gross flow, with a floor of 1 m3 so a day with almost no flow isn't noise over noise
        L.enter("groundwater:closure_share", (net_all + sto_all) / max(gross_all + abs(sto_all), 1.0))

    def _exchange_side(self, L, c) -> tuple[float, float]:
        """SWAT+'s side of a channel's exchange today: what it exchanged (m3, positive into the channel), and the
        loss it couldn't supply (m3, positive), which the channel still owes the aquifer. With [exchange] links, a
        link's HEC side (coupling/hec_exchange.py's ``side``: a gain HEC-RAS took less of is carried, negative)."""
        if self.hec_links is not None:
            return HX.side(L, self.due[c], self.hec_links[c])
        if self.direct_exchange:
            applied = self._exchanged[c]                 # what SWAT+ actually exchanged
            short = max(applied - self.due[c], 0.0) if self.due[c] < 0 else 0.0  # a loss it couldn't supply
        else:
            applied = (L.today(f"route:swat:point_source:gw_{c}:delivered")
                       - L.today(f"route:swat:place_of_use:seep_{c}:delivered"))
            short = L.today(f"route:swat:place_of_use:seep_{c}:shortfall")
        return applied, short

    def _enter_exchange(self, L):
        """Today's SWAT+ side of yesterday's exchange, then today's MODFLOW 6 exchange as tomorrow's due, with
        the loss SWAT+ couldn't supply today carried into it (``exchange:<c>:owed``): MODFLOW 6 has that water already,
        so the channel gives it tomorrow, or gets that much less of tomorrow's gain."""
        if getattr(self, "same_day", None) is not None:
            return self._enter_exchange_same_day(L)
        owed = {}
        for c in self.due:
            k = f"exchange:{c}:"
            applied, short = self._exchange_side(L, c)
            L.enter(k + "due", self.due[c])
            L.enter(k + "applied", applied)
            L.enter(k + "shortfall", -short)
            L.enter(k + "owed", short)
            owed[c] = short
        net_mf6 = self.exchange.after_solve()
        self.due = {c: x - owed.get(c, 0.0) for c, x in net_mf6.items()}
        for c, net in net_mf6.items():
            L.enter(f"exchange:{c}:to_stream", net)
            for model, x in getattr(self.exchange, "shares", {}).get(c, {}).items():  # a channel in several models
                L.enter(f"exchange:{c}:to_stream:{model}", x)
            if self.exchange.drains is not None:
                L.enter(f"exchange:{c}:seepage", self.exchange.seepage[c])  # the drains' part of to_stream
            if self.exchange.lakes is not None:
                L.enter(f"exchange:{c}:lakes", self.exchange.lake_flow[c])  # the lakes' part of to_stream
            if self._drains_moved():
                L.enter(f"exchange:{c}:drains_moved", self.exchange.drains_moved[c])  # drains moved in, cut

    def _enter_exchange_same_day(self, L):
        """``[exchange] timing = "same_day"`` (coupling/sameday.py): today's MODFLOW 6 exchange, less what each channel
        owes from before, is the run's SWAT+'s day now, after its probe's and MODFLOW 6's. A loss it can't supply is
        owed (``exchange:<c>:owed``), given the next day. What is in transit is only what the channels owe, kept as
        ``self.due`` (its negative, as tomorrow's due is with the default timing), so the link's report and check are
        the same. Every land value read from the probe today is checked against the run's SWAT+ (``ProbeDiverged``);
        the water SWAT+ gave a place of use from a channel is booked again from the run's."""
        from .coupling.sameday import GW_EXCHANGE
        net_mf6 = self.exchange.after_solve()
        due = {c: x + self.due.get(c, 0.0) for c, x in net_mf6.items()}   # less what is owed from before
        names = self.sw.names(GW_EXCHANGE)
        changed = self.same_day.lead_day(np.array([due.get(c, 0.0) / DAY for c in names]))
        if S.WITHDRAWN in changed:
            self.router.read_swat(again=True)
        if getattr(self, "channel_water", None) is not None:  # the run's channels, not its probe's (channels.py)
            self.channel_water.day(L, (self.start + dt.timedelta(days=self.day)).isoformat())
        got = dict(zip(names, self.sw.get(GW_EXCHANGE) * DAY))
        self._exchanged = {c: got[c] for c in due}
        owed = {}
        for c, x in net_mf6.items():
            k = f"exchange:{c}:"
            applied = got[c]
            short = owed[c] = max(applied - due[c], 0.0) if due[c] < 0 else 0.0  # a loss it couldn't supply today
            L.enter(k + "due", due[c])
            L.enter(k + "applied", applied)
            L.enter(k + "shortfall", -short)
            L.enter(k + "owed", short)
            L.enter(k + "to_stream", x)
            if self.exchange.drains is not None:
                L.enter(k + "seepage", self.exchange.seepage[c])
            if self.exchange.lakes is not None:
                L.enter(k + "lakes", self.exchange.lake_flow[c])
            if self._drains_moved():
                L.enter(k + "drains_moved", self.exchange.drains_moved[c])
        self._probe_due = due                     # the probe gets the run's exchange tomorrow, one day late
        self.due = {c: -v for c, v in owed.items()}  # in transit: what the channels owe, given tomorrow

    def run(self, days: int | None = None):
        """Run ``days`` more days (default: to the end). On the run's last day the stream exchange's link is checked
        over the whole run (``check_link``), and a run that fails it raises ``LinkNotClosed``."""
        n = self.days - self.day if days is None else days
        for _ in range(n):
            self.step()
        if n > 0 and self.day >= self.days:
            self.check_link()
            self.check_springs()
            self.check_transfers()
            bad = self.hms.check_run(self.ledger) if self.hms is not None else None
            if bad:
                raise LinkNotClosed(bad)
        return self

    def link_report(self) -> dict | None:
        """The stream exchange's link over the run so far, m3: what MODFLOW 6 exchanged with the coupled channels
        (``to_stream``, positive to the streams), what SWAT+ applied, what is in transit (tomorrow's due: today's
        exchange, less what the channels owe), the residual of to_stream = applied + in transit (zero to rounding
        when the link conserves), the water exchanged either way (each channel's days, gains and losses alike), the
        losses MODFLOW 6 took from the channels, and what the channels owe the aquifer now (the loss SWAT+ couldn't
        supply on the last day, due the next). Of what is owed, a channel's largest day's loss is the lag's own
        transit (a reach that lost on its last day of flow and has been dry since); the rest, ``owed_beyond_a_day``,
        is a debt piling up. ``owing``: the channels owing most beyond a day, then most. None without an exchange."""
        if getattr(self, "exchange", None) is None or not getattr(self, "due", None):
            return None
        t = self.ledger.table()
        zero = np.zeros(1)
        x = {c: np.nan_to_num(t.get(f"exchange:{c}:to_stream", zero)) for c in self.due}
        owed_now = {c: float(np.nan_to_num(t[f"exchange:{c}:owed"][-1])) if len(t.get(f"exchange:{c}:owed", [])) else 0.0
                    for c in self.due}
        day_loss = {c: float(np.max(np.clip(-v, 0.0, None), initial=0.0)) for c, v in x.items()}
        beyond = {c: max(owed_now[c] - day_loss[c], 0.0) for c in self.due}
        owed_series = sum(np.nan_to_num(t[f"exchange:{c}:owed"]) for c in self.due if f"exchange:{c}:owed" in t)
        to_stream = float(sum(v.sum() for v in x.values()))
        exchanged = float(sum(np.abs(v).sum() for v in x.values()))
        losses = float(sum(np.clip(-v, 0.0, None).sum() for v in x.values()))
        applied = float(sum(np.nansum(t.get(f"exchange:{c}:applied", zero)) for c in self.due))
        in_transit = float(sum(self.due.values()))
        owed, piled = float(sum(owed_now.values())), float(sum(beyond.values()))
        tol = float(self.cfg.exchange.get("owed_tolerance", OWED_TOLERANCE))
        owing = sorted((c for c in self.due if owed_now[c] > 0), key=lambda c: (-beyond[c], -owed_now[c]))[:10]
        return {
            "to_stream_m3": to_stream, "applied_m3": applied, "in_transit_m3": in_transit,
            "residual_m3": to_stream - applied - in_transit,
            "exchanged_m3": exchanged, "losses_m3": losses,
            "owed_m3": owed, "owed_beyond_a_day_m3": piled,
            "owed_beyond_a_day_share": piled / exchanged if exchanged > 0 else 0.0,
            "owed_max_m3": float(np.max(owed_series)) if np.ndim(owed_series) and len(owed_series) else 0.0,
            "owed_tolerance": tol,
            "owing": {c: {"owed_m3": owed_now[c], "largest_day_loss_m3": day_loss[c]} for c in owing},
        }

    def check_link(self):
        """The stream exchange conserves water over the run: every m3 MODFLOW 6 took from a channel was supplied by
        SWAT+ or is still owed (MODFLOW 6's exchange = SWAT+'s applied + in transit, to 1 m3 plus SWAT+'s rounding),
        and no debt piles up: what the channels owe at the end beyond each one's largest day's loss (the lag's own
        transit) is no more than ``[exchange] owed_tolerance`` (default 1%) of the water the link exchanged over the
        run. With the supply limit (or SFR) a channel's next loss is cut by what it owes, so a debt can't pile up;
        without it, a reach that loses more than it carries day after day does. Raises ``LinkNotClosed`` otherwise."""
        r = self.link_report()
        if r is None:
            return
        gross = r["exchanged_m3"] + abs(r["in_transit_m3"])
        bad = []
        if abs(r["residual_m3"]) > 1.0 + FLOAT32 * gross:
            bad.append(f"MODFLOW 6 exchanged {r['to_stream_m3']:.6g} m3 with the coupled channels, SWAT+ applied "
                       f"{r['applied_m3']:.6g} and {r['in_transit_m3']:.6g} is in transit: {r['residual_m3']:.6g} m3 "
                       "no model accounts for")
        if r["owed_beyond_a_day_m3"] > 1.0 + r["owed_tolerance"] * r["exchanged_m3"]:
            top = ", ".join(f"{c} {v['owed_m3']:.4g} (largest day's loss {v['largest_day_loss_m3']:.4g})"
                            for c, v in list(r["owing"].items())[:5])
            bad.append(f"the channels owe the aquifer {r['owed_m3']:.6g} m3 at the run's end, "
                       f"{r['owed_beyond_a_day_m3']:.6g} m3 of it beyond each one's largest day's loss: "
                       f"{100 * r['owed_beyond_a_day_share']:.3g}% of the {r['exchanged_m3']:.6g} m3 the link "
                       f"exchanged, above [exchange] owed_tolerance ({r['owed_tolerance']:g}); water the aquifer "
                       f"kept that no channel gave (most: {top})")
        if bad:
            raise LinkNotClosed("the stream exchange's link doesn't close over the run: " + "; ".join(bad))

    # ---------- restarts ----------
    def save(self, folder: str | Path):
        """The state at the pause after the last day run, for ``Basin(..., restart=folder)``."""
        if getattr(self, "mf6_steps", None):
            raise NotImplementedError("saving a run with [modflow6] steps = \"own\" isn't built")
        if self.aermod is not None:
            raise NotImplementedError("saving a run with [aermod] isn't built (docs/design/aermod-slot.md)")
        for library in self.cfg.cpp_libraries.values():
            from .cppbmi import lacks
            if missing := lacks(library, "bmi_model_save_state"):
                raise NotImplementedError(f"saving a run with SWAT+ from C++: {library} has no {missing[0]}")
        folder = fresh(folder, STATE)
        if self.swat is not None:
            self.swat.save_state(str(folder / "surface"))
        if getattr(self, "same_day", None) is not None and self.same_day.started:  # the probe, and what it gets next
            self.same_day.save_probe(folder / "surface_probe")
        if self.ras is not None:   # hecras-bmi's saved run, the slot's values and its output files so far
            self.ras.save_state(folder)
        if self.hms is not None:   # hechms-bmi's saved run and the slot's values
            self.hms.save_state(folder)
        if self.hspf is not None:   # hspf-bmi's saved run and the slot's values (docs/design/hspf-slot.md, choice 9)
            self.hspf.save_state(folder)
        if self.mf6 is not None:
            np.save(folder / "heads.npy", self.mf6.head())
            state = self.mf6.package_state()  # lakes' stages, multi-aquifer wells' heads (Modflow6.PACKAGE_STATE)
            if state:
                np.savez(folder / "packages.npz", **{k.replace("/", "|"): v for k, v in state.items()})
            for sp, t in self.transport.items():
                np.save(folder / f"concentration_{sp}.npy", t.concentration())
            if getattr(getattr(self, "recharge", None), "uzf", None) is not None:  # UZF's waves (coupling/uzf.py)
                UZ.save(folder, self.recharge.uzf)
        for sp, s in self.salt.items():
            np.savez(folder / f"salt_{sp}.npz", **s.state())
        if getattr(getattr(self, "gw_soil", None), "pieces", False):  # the per-row report's totals
            np.savez(folder / "gw_soil_pieces.npz", **self.gw_soil.pieces_state())
        for u, wu in self.users:  # a user holding its wells as arrays: its component's own state (B7)
            pm = self._points.get(u.name)
            if pm is not None and pm.head and hasattr(wu.bmi, "get_state"):
                (folder / "users").mkdir(exist_ok=True)
                (folder / "users" / f"{u.name}.state").write_text(wu.bmi.get_state())
        sites = {}
        for site in self.sites:  # what a restart needs to replay it: its inputs so far, and the rules' view of it
            meta, rain = site.saved_state()
            prefix = f"swmm:{site.name}:"
            meta["swmm_rate"] = {r: q for r, q in self.router.swmm_rate.items() if r.startswith(prefix)}
            meta["state"] = self._site_state[site.name]
            if site.springs is not None:   # its springs' water on its way, and the rate the ramp starts from
                meta["springs"] = {"due": dict(zip(site.springs.nodes, site.springs.due.tolist())),
                                   "rate": site.springs.rate}
            sites[site.name] = meta
            from .coupling.swmm import AQUIFER_HEADS
            np.savez(folder / f"site_{site.name}.npz",
                     **{(g if g == AQUIFER_HEADS or g.startswith(WATERING_SAVED) else f"rain:{g}"): r
                        for g, r in rain.items()})
        (folder / "basin.json").write_text(json.dumps({
            "day": self.day, "ledger": self.ledger.state(), "series": self.series,
            **({"hec": {"hecras": self.ras is not None, "hechms": self.hms is not None}}
               if self.ras is not None or self.hms is not None else {}),
            **({"hspf": True} if self.hspf is not None else {}),
            "rule_memory": self.rule_memory,
            "exchange_due": self.due,
            **({"exchange_timing": "same_day", "probe_due": getattr(self, "_probe_due", None)}
               if getattr(self, "same_day", None) is not None else {}),
            "limit_lowered": self.exchange.limit_state() if self.exchange is not None else None,
            "lakes_due": self.lakes.due if self.lakes is not None else None,
            "gw_soil_due": self.gw_soil.due.tolist() if getattr(self, "gw_soil", None) is not None else None,
            "gw_soil_state": self.gw_soil.state() if getattr(self, "gw_soil", None) is not None else None,
            **({"recharge_delay": {"store": d.store.tolist(), "start": d.start, **d.mass_state()}}
               if (d := getattr(getattr(self, "recharge", None), "delay", None)) is not None else {}),
            "surface_mass": {sp: sm.state() for sp, sm in self.surface.items()},
            "land_sources": {sp: ls.state() for sp, ls in self.land_sources.items()},
            "return_held": self._held,
            "land_held": self._land_held,
            "utilities_held": {n: c.held for n, c in self.utilities.items()},
            "transfers_held": {n: tr.state() for n, tr in self.transfers.items()},
            **({"routing_fix": self.cfg.routing_fix} if self.cfg.routing_fix is not None else {}),
            **({"channel_surface": self.cfg.channel_surface} if self.cfg.channel_surface is not None else {}),
            **({"sites": sites} if sites else {}),
            **({"hru_area_prev": self._hru_area_prev.tolist()} if getattr(self, "_area_index", None) else {}),
            **({"land_change": self.land_change.state()} if getattr(self, "land_change", None) is not None else {}),
            **({"hru_water": self.hru_water.state()} if getattr(self, "hru_water", None) is not None else {}),
            **({"plant_et_cn": self.plant_cn.state()} if getattr(self, "plant_cn", None) is not None else {}),
            **({"channel_water": self.channel_water.state()}
               if getattr(self, "channel_water", None) is not None else {}),
            **({"temperature": self.stream_temperature.state()} if self.stream_temperature is not None else {}),
            **({"grid": self.grid.state(folder)} if getattr(self, "grid", None) is not None else {}),
        }))

    # ---------- outputs ----------
    def dates(self) -> list[str]:
        return [(self.start + dt.timedelta(days=i)).isoformat() for i in range(self.ledger.days)]

    def write_outputs(self, folder: str | Path | None = None) -> Path:
        """ledger.csv (every account, m3 per day unless named otherwise; ``transport:`` accounts in kg, and
        concentrations in kg m-3), series.csv (flows m3 s-1, heads m) and
        summary.json (status, totals, what's in transit)."""
        out = Path(folder) if folder else self.folder / "outputs"
        out.mkdir(parents=True, exist_ok=True)
        dates = self.dates()
        self.ledger.write_csv(out / "ledger.csv", dates)
        with open(out / "series.csv", "w") as f:
            cols = sorted(self.series)
            f.write(",".join(["day", "date", *cols]) + "\n")
            for i in range(len(dates)):
                f.write(",".join([str(i), dates[i], *(repr(self.series[c][i]) for c in cols)]) + "\n")
        from .calibration import model_statuses, record_targets
        targets = record_targets(self.cfg.calibration_record)
        if self.status == "calibrated":
            note = ("calibrated: " + "; ".join(f"{m} to {t}" for m, t in targets.items()) +
                    ". Water users' settings are assumptions or applicant data, not calibrated.") if targets else None
        else:
            note = ("screening run: not every model is calibrated; results show how the engine and scenarios work, "
                    "not what would happen in this basin")
        summary = {
            "example": self.cfg.name, "status": self.status,
            "models": model_statuses(self.cfg.calibration_record, self.cfg.models),
            "calibrated_to": targets,
            "status_note": note,
            "start": self.start.isoformat(), "days": self.ledger.days,
            "totals": {k: v for k, v in self.ledger.totals().items() if not math.isnan(v)},
            "in_transit": self.due,
            **({"exchange_link": r} if (r := self.link_report()) is not None else {}),
            **({"modflow6_closure_rtol": self.cfg.mf6_closure_rtol} if self.cfg.mf6_closure_rtol != 1e-6 else {}),
            **({"link_rules": self.cfg.link_rules} if self.cfg.link_rules else {}),
        }
        if self.cfg.routing_fix is not None:
            summary["routing_fix"] = self.cfg.routing_fix
        if self.cfg.channel_surface is not None:
            summary["channel_surface"] = self.cfg.channel_surface
        if self.weather:
            summary["weather"] = {k: {"from": w["from"].isoformat(), "to": w["to"].isoformat(), "gages": w["series"].gages}
                                  for k, w in self.weather.items()}
        d = getattr(getattr(self, "recharge", None), "delay", None)
        if d is not None:  # [recharge.delay]: the water between the soil and the water table, at the start and end
            tot = self.ledger.totals()
            mapped = d.tau[np.unique(self.recharge.map.node)]
            summary["recharge_delay"] = {
                "tau_days": {"min": float(mapped.min()), "median": float(np.median(mapped)),
                             "max": float(mapped.max())},
                "in_store_start_m3": d.start, "in_store_end_m3": d.in_store(),
                "sent_m3": float(tot.get("recharge:sent", 0.0)),
                "released_m3": float(tot.get("recharge:delay:released", 0.0))}
            if d.mass:  # [transport]: each species' mass through the store of its own, kg
                summary["recharge_delay"]["mass"] = {
                    sp: {"in_store_start_kg": d.mass_start.get(sp, 0.0), "in_store_end_kg": d.mass_in_store(sp),
                         "released_kg": float(tot.get(f"transport:{sp}:recharge:delay:released", 0.0))}
                    for sp in d.mass}
        u = getattr(getattr(self, "recharge", None), "uzf", None)
        if u is not None:  # [recharge.uzf]: the run's UZF budget, and its water at the start and end
            t = self.ledger.table()
            tot = lambda k: float(np.nansum(t[k])) if k in t else 0.0  # noqa: E731
            share = np.nan_to_num(np.asarray(t.get("uzf:closure_share", []), float))
            stored = np.asarray(t.get("uzf:in_storage", []), float)
            worst = int(np.argmax(np.abs(share))) if len(share) else 0
            infiltration = tot("recharge:to_uzf")
            summary["recharge_uzf"] = {
                "package": u.package.lower(), "cells": u.summary_cells(),
                "infiltration_m3": infiltration, "to_water_table_m3": tot("uzf:to_water_table"),
                "storage_change_m3": tot("uzf:storage_change"), "rejected_m3": tot("uzf:rejected"),
                "rejected_share": tot("uzf:rejected") / infiltration if infiltration else 0.0,
                "residual_m3": tot("uzf:residual"),
                "in_storage_start_m3": u.start,
                "in_storage_end_m3": float(stored[-1]) if len(stored) else u.start,
                "max_closure_share": float(share[worst]) if len(share) else 0.0,
                "max_closure_day": self.dates()[worst] if len(share) else None}
            if getattr(self, "uzt", None):  # [recharge.uzf] with [transport]: each species' run through UZT, kg (coupling/uzt.py)
                summary["recharge_uzt"] = {}
                for sp, z in self.uzt.items():
                    k = f"transport:{sp}:uzt:"
                    held = t.get(k + "in_storage", np.zeros(0))
                    end = float(held[-1]) if len(held) else z.in_storage()
                    summary["recharge_uzt"][sp] = {
                        "package": z.package.lower(), "applied_kg": tot(k + "applied"),
                        "to_water_table_kg": tot(k + "to_water_table"), "storage_change_kg": tot(k + "storage_change"),
                        "rejected_kg": tot(k + "rejected"), "residual_kg": tot(k + "residual"),
                        "in_storage_start_kg": end - tot(k + "storage_change"), "in_storage_end_kg": end}
        if (springs := self.springs_report()):   # each site's springs: the lag's day and the ramp's half step
            summary["in_transit_springs"] = {name: r["in_transit_m3"] for name, r in springs.items()}
            summary["springs"] = springs
        if getattr(self, "gw_soil", None) is not None:
            summary["in_transit_gw_soil"] = self.gw_soil.due_volume()
            if self.gw_soil.rule == "water_table":  # the water-table link's own totals (docs/design.md)
                t = self.ledger.table()
                tot = lambda k: float(np.nansum(t[k])) if k in t else 0.0  # noqa: E731
                summary["water_table"] = {
                    "held_layer_days": tot("gw_soil:held_layers"),
                    "groundwater_not_taken_m3": tot("gw_soil:not_taken"),
                    "saturation_excess_m3": tot("soil:saturation_excess"),
                    "saturation_excess_to_ponds_m3": tot("soil:saturation_excess_to_ponds"),
                    "held_lateral": self.gw_soil.held_lateral,
                    "land_surface": self.gw_soil.land_source,
                    "cap": self.gw_soil.cap,
                    "drain_limited_cell_days": tot("gw_soil:drains_limited"),
                    "drain_closed_cell_days": tot("gw_soil:drains_closed"),
                }
                if self.gw_soil.land_top:  # the soil band's overlap, a state: not summed (docs/design.md)
                    ov = np.asarray(t["gw_soil:overlap"], float) if "gw_soil:overlap" in t else np.zeros(1)
                    summary["water_table"].update({
                        "modflow6_top": self.gw_soil.modflow6_top,
                        "overlap_mean_m3": float(np.nanmean(ov)), "overlap_max_m3": float(np.nanmax(ov)),
                        "overlap_last_m3": float(ov[-1])})
            # recirculation (bookkeeping only): recharge is gross; some of it came back up into the soil. What
            # water_table's soils didn't take and returned is neither, booked apart (docs/design.md, Drain water with
            # nowhere to go)
            tot = self.ledger.totals()
            back = float(tot.get("gw_soil:returned", 0.0) or 0.0)
            gross = float(tot.get("recharge:received", 0.0)) - back
            up = float(tot.get("gw_soil:sent", 0.0)) - back
            summary["recirculation"] = {"recharge_gross": gross, "groundwater_to_soil": up,
                                        "recharge_net": gross - up,
                                        "share": up / gross if gross else float("nan"),
                                        "returned_not_taken": back}
        if getattr(self, "soil_hold", None) is not None:  # [soil_hold]: the layer-days held (coupling/soilhold.py)
            t = self.ledger.table()
            held = np.asarray(t.get("soil_hold:held_layers", []), float)
            snowy = np.asarray(t.get("soil_hold:snowy_hrus", []), float)
            summary["soil_hold"] = {"temperature_c": self.soil_hold.s.temperature_c,
                                    "snow_m": self.soil_hold.s.snow_m,
                                    "held_layer_days": float(np.nansum(held)),
                                    "days_held": int(np.sum(held > 0)), "days_read": int(np.sum(snowy > 0))}
        if getattr(self, "plant_cn", None) is not None:  # [plant_et_cn] (coupling/plantcn.py)
            t = self.ledger.table()
            pc = self.plant_cn
            summary["plant_et_cn"] = {"cncoef": pc.s.cncoef, "initial": pc.s.initial, "cap": pc.s.cap,
                                      "cn_froz": pc.froz, "hrus": len(pc.hrus),
                                      "cn_mean": float(np.nanmean(np.asarray(t.get("plant_et_cn:cn_mean", []), float)))
                                      if len(t.get("plant_et_cn:cn_mean", [])) else float("nan"),
                                      "frozen_hru_days": float(np.nansum(np.asarray(
                                          t.get("plant_et_cn:frozen_hrus", []), float))),
                                      "surface_not_run_hru_days": float(np.nansum(np.asarray(
                                          t.get("plant_et_cn:surface_not_run", []), float))),
                                      "retention_mm_end": {"min": float(pc.S.min()), "mean": float(pc.S.mean()),
                                                           "max": float(pc.S.max())}}
        if getattr(self, "riparian", None) is not None:  # riparian groundwater ET (docs/design.md)
            tot = self.ledger.totals()
            summary["riparian_et"] = {**self.riparian.summary(),
                                      "demand_m3": float(tot.get("riparian_et:demand", 0.0)),
                                      "taken_m3": float(tot.get("riparian_et:taken", 0.0))}
        if getattr(getattr(self, "gw_soil", None), "pieces", False) and self.gw_soil.mf6 is not None:
            self.gw_soil.write_pieces(out / "gw_soil_pieces.csv")  # per map row (docs/design.md, The ledger)
            summary["pieces"] = self.gw_soil.pieces_summary("gw_soil_pieces.csv")
        if getattr(self, "hru_water", None) is not None:
            from .balance import HRU_FILE
            self.hru_water.write(out / HRU_FILE)
        if getattr(self, "channel_water", None) is not None:  # each channel's run, and the network's (channels.py)
            from .channels import FILE
            self.channel_water.write(out / FILE)
            summary["channel_water"] = self.channel_water.summary()
        if getattr(self, "river_floors", None):
            self._write_stage_floors(out / "stage_floor.csv")
        if self.stream_temperature is not None:  # every channel's outflow temperature, each day (temperature.py)
            from .temperature import DEFAULTED_SHARE, write_defaulted
            from .temperature import write as write_temperature
            result = self.stream_temperature.result()
            write_temperature(result, out / "temperature.csv")
            # where returned water with no stated temperature, at the ground's [A], is most of a reach's water
            write_defaulted(result["defaulted"], out / "temperature_defaulted.csv")
            summary["temperature_defaulted"] = {
                "share_over": DEFAULTED_SHARE, "reach_days": len(result["defaulted"]),
                "reaches": sorted({r[1] for r in result["defaulted"]}),
                "unstated_point_sources": sorted(self.stream_temperature.unstated)}
        if getattr(self, "grid", None) is not None:  # each generator's day, and the grid's totals (grid.py)
            self.grid.write_generators(out / "grid_generators.csv", dates)
            if self.grid.scheduled:   # each scheduled plant's day (grid.py)
                self.grid.write_scheduled(out / "grid_scheduled.csv", dates)
            summary["grid"] = self.grid.summary(self.ledger)
        if self.aermod is not None:  # every hour's emitted and deposited kg and fence maximum (coupling/aermod.py)
            self.aermod.write_hourly(out / "aermod_hourly.csv", dates)
        summary["modes"] = self.user_modes()
        (out / "summary.json").write_text(json.dumps(summary, indent=2))
        return out

    def user_modes(self) -> dict[str, str | None]:
        """Each water user's mode (design 0028, decision 2: replay, constrained or free), as its component gives it
        (``get_mode``), or None for one that has none; a system's component under ``utility:<name>``. Kept with the
        run (summary.json), so a scenario is never set against a base that ran a user in another mode (B11)."""
        def mode(bmi):
            m = getattr(bmi, "get_mode", None)
            return str(m()) if callable(m) else None
        out = {u.name: mode(wu.bmi) for u, wu in self.users if getattr(wu, "bmi", None) is not None}
        out.update({f"utility:{n}": mode(wu.bmi) for n, wu in getattr(self, "system_components", {}).items()})
        return out

    def _write_stage_floors(self, path: Path):
        """``[rivers] stage_floor``, cell by cell: each entry with a floor, its channel, its floor, the days the
        stage was held at it and the raise summed over those days (m days)."""
        with open(path, "w") as f:
            f.write("model,package,entry,node,channel,floor_m,days_at_floor,raise_m_days\n")
            for (v, pkg, cmap, _, _), fl in zip(self.rivers, self.river_floors):
                nodes = v.package_nodes(pkg)
                for j in np.flatnonzero(np.isfinite(fl["floor"])):
                    f.write(f"{v.model},{pkg},{j},{int(nodes[j])},{cmap.channels[cmap.entry_channel[j]]},"
                            f"{float(fl['floor'][j])!r},{int(fl['days'][j])},{float(fl['raise'][j])!r}\n")

    def finalize(self):
        """Every model finalized, each on its own: one that raises doesn't leave the others open (a SWMM site left open
        refuses the next run's in the same process); the first error is raised after all have been tried."""
        steps = []
        if getattr(self, "recorder", None) is not None:
            steps.append(self.recorder.close)
        if getattr(self, "mf6_recorder", None) is not None:
            steps.append(self.mf6_recorder.close)
        steps += [wu.finalize for _, wu in self.users] + [site.finalize for site in self.sites]
        steps += [wu.finalize for wu in getattr(self, "system_components", {}).values()]
        if getattr(self, "grid", None) is not None:
            steps.append(self.grid.finalize)
        steps += [m.finalize for m in (self.hms, self.ras, self.aermod, self.hspf) if m is not None]
        steps += [m.finalize for m in (self.mf6, self.swat) if m is not None]
        first = None
        for step in steps:
            try:
                step()
            except Exception as e:      # noqa: PERF203
                first = first or e
        if getattr(self, "mf6_recorder", None) is not None:  # the coupled run's observations, complete now
            try:
                self.mf6_recorder.after_finalize()
            except Exception as e:  # noqa: BLE001
                first = first or e
        if first is not None:
            raise first

    @classmethod
    def check(cls, cfg: C.ExampleConfig, users: bool = True, run: str = "check", prepare=None,
              heads: np.ndarray | None = None, wrap_surface=None, parameters: list | None = None,
              takeover: list | None = None, units: list | None = None) -> tuple[list[str], list[str]]:
        """Every problem the example's start-up can find, without running a day: (problems, notes). The models start
        as for a run, MODFLOW 6 reads its first day (the packages have their entries then) and the links are built:
        the SWAT+ settings, the parameters, the recharge map and its areas, the wells', head outputs' and rules'
        cells, the routes, users and rules, the exchange and its maps (SFR's checks included), the rivers,
        groundwater into the soil and transport. A part with a problem is listed and left out, and the rest go on;
        a problem that leaves a model unable to start ends the check there. Notes are the start-up's warnings.
        ``prepare``, ``heads``, ``wrap_surface`` and ``parameters`` are the run's start-up hooks (``Basin``), so a
        study checks what it runs: a prepare hook that rewrites a model's files is checked on the files it writes.
        ``takeover``, if given, gets what Basin Ledger takes over in MODFLOW 6 and what it leaves, one
        ``existing.PackageRole`` per package (coupling/existing.py); ``units``, if given, MODFLOW 6's units and
        the factors converting them at every link (``Modflow6.units_summary``)."""
        problems: list[str] = []
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            try:
                b = cls(cfg, run=run, users=users, days=1, prepare=prepare, heads=heads, wrap_surface=wrap_surface,
                        parameters=parameters, _problems=problems)
            except Exception as e:  # noqa: BLE001
                problems.append(f"the start-up stopped: {e}")
                b = None
            if b is not None:
                try:
                    first = ((lambda: b.mf6.prepare_step() or True) if getattr(b, "mf6_steps", None)
                             else (lambda: b.mf6.prepare_day() or True))
                    if b.mf6 is not None and b._part("MODFLOW 6's first day", first):
                        if cfg.exchange:
                            b._part("[exchange]", b._build_exchange)
                        if cfg.rivers:
                            b._part("[rivers]", b._build_rivers)
                        if b.sites:   # rivers and drains under the sites' aquifers, and their springs' cells
                            b._part("[[sites]]", b._check_site_rivers)
                        for name, (pkg, node) in b.router.wells.items():
                            if not isinstance(node, tuple):  # a multi-aquifer well is checked by its number
                                b._part(f"well {name}", lambda pkg=pkg, node=node: b.mf6.entry(pkg, node))
                        if b.gw_soil is not None:
                            b._part("[groundwater_to_soil]", lambda: b.gw_soil.attach(b.mf6))
                        if b.riparian is not None:
                            b._part("[riparian_et]", b._attach_riparian)
                        if b.transport:
                            b._part("[transport]", b._build_mass_links)
                        b._part("[modflow6]", b._start_takeover)
                        if b.areas is not None:
                            b._part("[budget]", b._build_area_budget)
                        if takeover is not None:
                            takeover.extend(getattr(b, "takeover", []))
                    if b.mf6 is not None and units is not None:
                        units.append(b.mf6.units_summary())
                finally:
                    b.finalize()
        return problems, list(dict.fromkeys(str(w.message) for w in caught))

    @classmethod
    def spin_up(cls, cfg: C.ExampleConfig, days: int = 365, cycles: int = 5, tol: float = 0.01, run: str = "spinup",
                users: bool = False, prepare=None, heads: np.ndarray | None = None) -> tuple[np.ndarray, list[dict]]:
        """MODFLOW 6's starting heads under the coupling: the first ``days`` run again and again, SWAT+ from its own
        start each time and MODFLOW 6 from the heads the last cycle ended with, until the cycle's net release from
        storage is within ``tol`` of the recharge it received (or ``cycles`` run). A start that isn't consistent with
        the coupling drains or fills storage over the run (a study basin's first coupled run drained 49 million m3,
        15% of its recharge). Returns the heads and each cycle's storage release and recharge, m3."""
        report = []
        import dataclasses
        cfg = dataclasses.replace(cfg, replay_record=None, mf6_record=None)  # a warm-up's cycles are no record
        for i in range(cycles):
            b = cls(cfg, run=f"{run}-{i}", users=users, days=days, prepare=prepare, heads=heads)
            try:
                b.run()
                t = b.ledger.totals()
                heads = b.mf6.head()
            finally:
                b.finalize()
            rel, rch = t.get("groundwater:storage_release", 0.0), t.get("recharge:received", 0.0)
            report.append({"cycle": i, "storage_release_m3": rel, "recharge_m3": rch,
                           "share": rel / rch if rch else float("nan")})
            if rch and abs(rel / rch) < tol:
                break
        return heads, report

    @classmethod
    def transport_steady_state(cls, cfg: C.ExampleConfig, days: int = 365, run: str = "steady-transport",
                               users: bool = False, prepare=None, heads: np.ndarray | None = None
                               ) -> tuple[dict[str, np.ndarray], dict]:
        """Each transport species' steady state (docs/design.md, Starting concentrations): the coupled run for
        ``days``, its flows and its inflows' water and mass (recharge at its concentration, the streams' losses,
        everything that brings mass in) averaged over them, and the concentrations each cell settles at under those
        means with its decay (``Transport.steady_state``; dispersion left out [A]). So with SWAT+'s leached mass, the
        start is under the run's own mean recharge concentration, flow-weighted. Run it on a year or more after the
        flow's warm-up (``spin_up``'s heads), then start the run from it: ``Basin(cfg, concentrations=...)``.
        Returns the concentrations and, per species, the mean recharge concentration (kg m-3) it was under."""
        if cfg.recharge_uzf is not None or cfg.recharge_delay is not None:
            raise NotImplementedError("the transport's steady start with [recharge.uzf] or [recharge.delay] isn't "
                                      "built: its means would need UZT's features and the delay's mass store; warm "
                                      "the transport up by running instead")
        b = cls(cfg, run=run, users=users, days=days, prepare=prepare, heads=heads)
        try:
            b._track_transport = True
            b.run()
            t = b.ledger.totals()
            out = {sp: tr.steady_state() for sp, tr in b.transport.items()}
            mean = {sp: t.get(f"transport:{sp}:recharge:received", 0.0) / max(t.get("recharge:received", 0.0), 1e-30)
                    for sp in b.transport}
        finally:
            b.finalize()
        return out, mean

    @classmethod
    def from_config(cls, path, run: str = "base", users: bool = True, days: int | None = None,
                    restart: str | Path | None = None, prepare=None, restart_parameters: str = "saved") -> "Basin":
        """``users=False`` runs the example without its water users (the baseline); ``days`` shortens the run;
        ``restart`` carries on from a folder written by ``save`` (``restart_parameters="own"``: with this run's
        SWAT+ parameters, a warm start)."""
        return cls(C.load(path), run, users, days, restart, prepare, restart_parameters=restart_parameters)

    def __new__(cls, *args, replay: str | Path | None = None, **kwargs):
        """``Basin(cfg, ..., replay=folder)``: a replay of the salt from a recorded flow run (replay.ReplayBasin)."""
        if replay is not None and cls is Basin:
            from .replay import ReplayBasin
            return super().__new__(ReplayBasin)
        if replay is not None:
            raise TypeError(f"{cls.__name__} takes no replay")
        return super().__new__(cls)

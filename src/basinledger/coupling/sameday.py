"""The stream-aquifer exchange on its own day in SWAT+ (``[exchange] timing = "same_day"``; docs/design.md, "The
exchange on its own day").

With the default timing (``"next_day"``) MODFLOW 6's exchange for day t reaches SWAT+'s channels on day t+1: SWAT+
runs day t first and MODFLOW 6 takes its stage from it. On a storm day the stage is high and the streams lose to
the aquifer, and SWAT+ is handed that loss the next day, after the storm has passed: the gage's flow drops below
its pre-storm level the day after a storm (the Dowagiac study's test M, Dec 9, 2026).

With ``"same_day"`` each day runs SWAT+ twice, in two processes that start from the same state:

1. the **probe**, a fork of the run's SWAT+ made once at the run's first day (swatplus-bmi's ``branch``), runs day
   t with every input the run sets, and the exchange one day late, as the default timing would hand it. MODFLOW 6
   takes its day from the probe: the recharge, the water returned to the soil, the irrigation, and the channels'
   flow and depth, with the exchange the probe carried swapped for today's inside the solve
   (``[rivers] exchange_in_stage = "today"``, exchange.depth_today);
2. the **run's own SWAT+** then runs day t with the same inputs and MODFLOW 6's exchange for day t, less what each
   channel still owes. Its day is the run's: the flows, the exchange applied, the ledger.

Nothing but the exchange differs between the two days, so everything SWAT+ computes on its land (HRUs, soil
layers, aquifers, landscape units) is the same to the bit in both, and MODFLOW 6 got the run's own recharge. That is
checked every day: every land value the driver read from the probe is read again from the run's SWAT+ and must be
equal (``ProbeDiverged`` otherwise, naming the variable). The water SWAT+ gave a place of use from a channel can
differ (the channel carries a different exchange); the driver books the run's (``Router.read_swat(again=True)``).

The link closes every day: MODFLOW 6's exchange for the day is SWAT+'s applied that day, less what a channel
couldn't supply (``exchange:<c>:owed``), which it gives the next day. Nothing else is in transit.

Costs: SWAT+'s day twice (two processes, one after the other: one core), its memory twice, and the probe's run folder
(a copy of the run's made once, with its own outputs, removed at the end).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np

TIMINGS = ("next_day", "same_day")  # [exchange] timing
LAND_GRIDS = ("hru", "hly", "aqu", "lsu", "bsn", "rec", "pcp", "tmp", "slr", "hmd", "wnd")  # what the exchange can't change: the probe's must be the run's
CHANNEL_GRIDS = ("cha", "res")  # what the exchange changes
GW_EXCHANGE = "channel_water__groundwater_exchange_volume_flow_rate"


class ProbeDiverged(AssertionError):
    """The probe's land differs from the run's SWAT+ on a day: something the channels carry reached the land."""


class SameDay:
    """A SWAT+ (swatplus-bmi's ``SwatPlusBmi``) and its probe, as one BMI for the driver.

    Every set goes to both, except the exchange (``GW_EXCHANGE``): a set of it before the day is the probe's, and
    the run's is set by ``lead_day``. ``update`` runs the probe; reads then come from it until ``lead_day`` runs
    the run's SWAT+, after which they come from the run's (also between days). Anything else (names, grids, times,
    saving a state) is the run's SWAT+'s. Before ``start`` there is no probe, and this is the run's SWAT+ alone."""

    def __init__(self, bmi):
        self._m = bmi
        self._p = None
        self._probe_dir = None
        self._active = bmi
        self._read = {}       # during the probe's day: var -> the last values read (land grids only)
        self._grid_kind = {}

    # -- the probe ------------------------------------------------------
    @property
    def started(self) -> bool:
        return self._p is not None

    def start(self, folder: Path, state: Path | None = None):
        """Fork the probe from the run's SWAT+ at this pause, running in ``folder`` (removed first); with ``state``,
        a probe saved by ``save_probe`` (a restart), so its channels carry what they carried at the pause."""
        folder = Path(folder)
        if folder.exists():
            shutil.rmtree(folder)
        self._p = self._m.branch(folder)
        self._probe_dir = folder
        self._active = self._m
        if state is not None:
            self._p.load_state(str(state))

    def save_probe(self, path: Path):
        """The probe's state at this pause, for a restart (``start(..., state=path)``)."""
        if self.probing:
            raise RuntimeError("the probe is saved at a pause, after the run's SWAT+'s day")
        self._p.save_state(str(path))

    def _kind(self, var) -> str:
        k = self._grid_kind.get(var)
        if k is None:
            g = self._m.get_var_grid(var)
            if hasattr(self._m, "get_grid_name"):  # SWAT+ from C++ (cppbmi.CppBmi)
                k = self._grid_kind[var] = self._m.get_grid_name(g)
            else:
                ids = getattr(self._m, "_grid_ids", {})  # swatplus-bmi's grid names (cha, hru, ...) -> BMI grid ids
                k = self._grid_kind[var] = next((n for n, i in ids.items() if i == g), "")
        return k

    @property
    def probing(self) -> bool:
        return self._p is not None and self._active is self._p

    def update(self):
        if self._p is None:
            return self._m.update()
        self._read = {}
        self._p.update()
        self._active = self._p

    def lead_day(self, exchange: np.ndarray) -> dict[str, int]:
        """The run's SWAT+'s day with ``exchange`` (m3 s-1 per channel, positive into it), after the probe's. Every
        land value read from the probe today is read again and checked; returns the variables on other grids than the
        channels' and reservoirs' (a place of use's) read from the probe today that differ now (name -> how many
        objects), for the driver to book again."""
        if not self.probing:
            raise RuntimeError("the run's SWAT+ steps after its probe's day")
        self._m.set_value(GW_EXCHANGE, np.asarray(exchange, np.float64))
        self._m.update()
        self._active = self._m
        bad, other = [], {}
        for var, (kind, was) in self._read.items():
            now = np.empty_like(was)
            self._m.get_value(var, now)
            diff = int(np.count_nonzero(~((now == was) | (np.isnan(now) & np.isnan(was)))))
            if not diff:
                continue
            if kind in LAND_GRIDS:
                bad.append(f"{var} ({kind}: {diff} of {len(now)}, most {float(np.nanmax(np.abs(now - was))):.4g})")
            elif kind not in CHANNEL_GRIDS:  # the channels and reservoirs differ: that's the exchange
                other[var] = diff
        self._read = {}
        if bad:
            raise ProbeDiverged(
                "[exchange] timing = \"same_day\": SWAT+'s land differs between the probe and the run's SWAT+ "
                "today, so MODFLOW 6 took the probe's day and not the run's: " + "; ".join(bad) + ". Something the "
                "channels carry reaches the land (SWAT+'s own irrigation or water allocation from a channel or "
                "reservoir); the timing can't be used with it")
        return other

    # -- BMI ------------------------------------------------------------
    def set_value(self, name, src):
        if self._p is not None:
            if name == GW_EXCHANGE:
                return self._p.set_value(name, src)
            self._p.set_value(name, src)
        return self._m.set_value(name, src)

    def set_value_at_indices(self, name, inds, src):
        if self._p is not None:
            if name == GW_EXCHANGE:
                return self._p.set_value_at_indices(name, inds, src)
            self._p.set_value_at_indices(name, inds, src)
        return self._m.set_value_at_indices(name, inds, src)

    def set_weather(self, *args, **kwargs):
        if self._p is not None:
            self._p.set_weather(*args, **kwargs)
        return self._m.set_weather(*args, **kwargs)

    def get_value(self, name, dest):
        out = self._active.get_value(name, dest)
        if self.probing:
            self._read[name] = (self._kind(name), np.array(dest, copy=True))
        return out

    def get_value_at_indices(self, name, dest, inds):
        out = self._active.get_value_at_indices(name, dest, inds)
        if self.probing and self._kind(name) in LAND_GRIDS:  # checked whole: the run's must be the probe's everywhere
            full = np.empty(self._m.get_grid_size(self._m.get_var_grid(name)), dest.dtype)
            self._p.get_value(name, full)
            self._read[name] = (self._kind(name), full)
        return out

    def get_current_time(self):
        return self._active.get_current_time()

    def update_until(self, time):
        raise NotImplementedError("[exchange] timing = \"same_day\" steps SWAT+ a day at a time")

    def load_state(self, *args, **kwargs):
        if self._p is not None:
            raise RuntimeError("a state is loaded before the probe starts")
        return self._m.load_state(*args, **kwargs)

    def branch(self, *args, **kwargs):
        raise NotImplementedError("[exchange] timing = \"same_day\": the run's SWAT+ isn't branched again")

    def finalize(self):
        try:
            if self._p is not None:
                p, self._p = self._p, None
                try:
                    p.finalize()
                except Exception:  # noqa: BLE001, S110  (the probe ends mid-run; its exit code isn't the run's)
                    pass
                if self._probe_dir is not None:
                    shutil.rmtree(self._probe_dir, ignore_errors=True)
        finally:
            self._active = self._m
            self._m.finalize()

    def __getattr__(self, name):
        return getattr(self._m, name)

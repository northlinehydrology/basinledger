"""Closed depressions (kettles): a share of the water reaching each one recharges MODFLOW 6 under it.

A closed depression on outwash (a kettle) that sits above the water table can only soak its ponded runoff in or
evaporate it: focused recharge. A surface model built on a filled DEM sends that water downstream instead. Where the
build gives each depression an outlet of its own, so its catchment ends in its own SWAT+ channel (a QSWAT+ outlet
point at each kettle), this link takes a share of that channel's outflow out of SWAT+'s routing each day and sets
it on the MODFLOW 6 cells under the depression's footprint as recharge, the way a nested site's infiltration goes
(``RechargeLink.transfer(extra)``). The rest flows on downstream.

The share is set per kettle class: 0 behaves as filled (all flows on), 1 as closed (all soaks in). It is the
depression's whole fate in one number [A]: ponding, evaporation from the pond and a spill when it fills are not
modelled; water taken is recharged the same day. Calibration can set it (``[calibration] parameters``, model
``kettles``, target the class).

**The floor.** Recharge on MODFLOW 6's cells has no limit on head, so a depression the water table has reached would
go on taking water in, and where the aquifer also feeds the same channel the water goes round and the head climbs
without end. With a floor elevation for a depression (``floor_m`` in the depressions file, m, MODFLOW 6's datum),
a depression whose water table, yesterday's head under its footprint by area, is at or above its floor takes nothing
that day: it is wet, a pond or lake, and its water flows on [A]. That's a one-day lag, and a depression's whole
footprint switches at once. ``kettles:flooded`` counts the depressions switched off each day.

SWAT+ side (swatplus-bmi 0.21.0, ``channel_water__outflow_taken_fraction``): set before SWAT+'s day, the share comes
off the day's outflow after routing and water allocation, before any groundwater loss set the same day, and SWAT+
counts it in the channel's seepage, so its printed channel balance closes. After the day, what it took is read
(``channel_water__outflow_taken_volume_flow_rate``) and spread over the depression's cells by the map's areas, so the
cells receive exactly what was taken.

Ledger: ``kettles:due`` (the share of each channel's outflow before the take, from SWAT+'s reads) against
``kettles:taken`` (what SWAT+ took, float32); ``kettles:taken`` against ``kettles:sent`` (what was set on the cells);
and ``kettles:sent`` is a sender in ``recharge:received``. ``kettles:<class>:taken`` books each class. The basin
balance (balance.py) counts the water taken out of the channels.
"""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

from ..mapping import AreaMap
from ..units import DAY

SHARE = "channel_water__outflow_taken_fraction"      # 1, set for the next day (swatplus-bmi 0.21.0)
TAKEN = "channel_water__outflow_taken_volume_flow_rate"   # m3 s-1, the day just done
QOUT = "channel_exit_water_x-section__volume_flow_rate"
GW_EXCHANGE = "channel_water__groundwater_exchange_volume_flow_rate"


def read_depressions(path: Path) -> list[tuple[str, str]]:
    """``depressions``: a CSV with ``channel`` (the SWAT+ channel the depression's catchment ends in), ``class`` and,
    optionally, ``floor_m`` (the depression's floor elevation, m, MODFLOW 6's datum; blank for none); other columns (the
    depression's id, its upstream area) are kept by the study, not read. One row per channel. Returns (channel, class,
    floor or nan)."""
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or not {"channel", "class"} <= set(rows[0]):
        raise ValueError(f"{path}: needs columns channel and class")
    out, seen = [], set()
    for r in rows:
        c, k = r["channel"].strip(), r["class"].strip()
        if not c or not k:
            raise ValueError(f"{path}: a row with no channel or class: {r}")
        if c in seen:
            raise ValueError(f"{path}: channel {c} is listed twice; one depression's catchment ends in one channel")
        seen.add(c)
        floor = (r.get("floor_m") or "").strip()
        try:
            f_m = float(floor) if floor else float("nan")
        except ValueError:
            raise ValueError(f"{path}: channel {c}: floor_m {floor!r} is not a number") from None
        if floor and not np.isfinite(f_m):
            raise ValueError(f"{path}: channel {c}: floor_m {floor!r} is not a finite number")
        out.append((c, k, f_m))
    return out


class KettleLink:
    """``swat``: the surface model's BMI; ``sw``: its ``Swat`` helper; ``depressions``: (channel, class[, floor])
    from ``read_depressions``; ``amap``: the depressions' footprints on MODFLOW 6's cells (objects the channels, areas
    m2); ``shares``: the share taken by class, 0 to 1."""

    def __init__(self, swat, sw, depressions: list[tuple], amap: AreaMap, shares: dict[str, float],
                 n_cells: int, exchange: bool = False):
        if not (sw.has(SHARE) and sw.has(TAKEN)):
            raise ValueError("[kettles] needs swatplus-bmi 0.21.0 (channel_water__outflow_taken_fraction): rebuild "
                             "or update swatplus-bmi")
        self.swat, self.sw = swat, sw
        self.channels = [d[0] for d in depressions]
        self.klass = [d[1] for d in depressions]
        self.floor = np.array([d[2] if len(d) > 2 else np.nan for d in depressions], float)
        self.has_floor = bool(np.isfinite(self.floor).any())
        names = sw.names(SHARE)
        index = {c: i for i, c in enumerate(names)}
        missing = [c for c in self.channels if c not in index]
        if missing:
            raise ValueError(f"[kettles] channels not in SWAT+: {missing[:5]}")
        self.idx = np.array([index[c] for c in self.channels], dtype=np.int32)
        unknown = sorted(set(self.klass) - set(shares))
        if unknown:
            raise ValueError(f"[kettles] no share for classes {unknown}")
        for k, v in shares.items():
            if not 0.0 <= float(v) <= 1.0:
                raise ValueError(f"[kettles] share of class {k} is {v}; a share is 0 to 1")
        self.shares = {k: float(v) for k, v in shares.items()}
        self.share = np.array([self.shares[k] for k in self.klass])
        self.classes = sorted(set(self.klass))
        # each channel's footprint, its rows' areas as shares that add to 1: the cells take what was taken, exactly
        if list(amap.objects) != self.channels:
            raise ValueError("[kettles] the map's objects must be the depressions' channels, in their order")
        area = amap.mapped_area()
        empty = [c for c, a in zip(self.channels, area) if not a > 0]
        if empty:
            raise ValueError(f"[kettles] depressions with no cells in the map: {empty[:5]}")
        self.map = amap
        self.weight = amap.area / area[amap.obj]
        self.n_cells = n_cells
        self.exchange = exchange  # a groundwater exchange on SWAT+'s channels too: its losses come after the take
        self.taken = np.zeros(len(self.channels))
        self.due = 0.0
        self.today = self.share.copy()  # the day's shares, after the floor
        self.flooded = 0

    def nodes(self) -> np.ndarray:
        return np.unique(self.map.node)

    def before_swat(self, heads: np.ndarray | None = None):
        """Set each kettle channel's share for SWAT+'s next day (a set value lasts one day). ``heads``: MODFLOW 6's
        heads at the end of yesterday (per reduced node), for the floors: a depression whose water table is at or
        above its floor takes nothing today."""
        self.today = self.share.copy()
        self.flooded = 0
        if self.has_floor:
            if heads is None:
                raise ValueError("[kettles] floors need MODFLOW 6's heads")
            wet = np.isfinite(self.floor) & (self.water_table(heads) >= self.floor)
            self.today[wet] = 0.0
            self.flooded = int(wet.sum())
        self.swat.set_value_at_indices(SHARE, self.idx, self.today.astype(np.float64))

    def water_table(self, heads: np.ndarray) -> np.ndarray:
        """Each depression's head under its footprint, the mean by area; a dry cell's (MODFLOW 6's HDRY, -1e30, or
        an inactive 1e30) counts as below any floor."""
        h = np.asarray(heads, float)[self.map.node]
        dry = ~np.isfinite(h) | (np.abs(h) >= 1e20)
        h = np.where(dry, -np.inf, h)
        w = np.bincount(self.map.obj, weights=self.map.area, minlength=len(self.channels))
        with np.errstate(invalid="ignore"):
            total = np.bincount(self.map.obj, weights=np.where(dry, 0.0, h * self.map.area),
                                minlength=len(self.channels))
        anydry = np.bincount(self.map.obj, weights=dry.astype(float), minlength=len(self.channels)) > 0
        return np.where(anydry, -np.inf, total / w)

    def after_swat(self) -> float:
        """Read what SWAT+ took from each kettle channel on the day just done, m3; the share of the outflow before
        the take (``due``) from its outflow, what was taken and any groundwater loss after it."""
        self.taken = self.sw.get(TAKEN)[self.idx] * DAY
        out = self.sw.get(QOUT)[self.idx] * DAY
        lost = np.zeros_like(out)
        if self.exchange:
            lost = np.clip(-self.sw.get(GW_EXCHANGE)[self.idx] * DAY, 0.0, None)
        self.due = float(np.sum(self.today * (out + self.taken + lost)))
        return float(np.sum(self.taken))

    def by_class(self) -> dict[str, float]:
        return {k: float(np.sum(self.taken[[x == k for x in self.klass]])) for k in self.classes}

    def cells(self) -> np.ndarray:
        """m3 per cell: each channel's take over its depression's cells by area."""
        return np.bincount(self.map.node, weights=self.taken[self.map.obj] * self.weight, minlength=self.n_cells)


"""Soil held above freezing under snow: a state set through swatplus-bmi (docs/design.md, Soil held above freezing
under snow). Off unless a config has ``[soil_hold]``, so a run without it is unchanged.

SWAT+ 62.0.1 lets soil layers freeze hard under snow: it halves the snow's insulation (``stmp_solt.f90``), so a layer
follows the air. A layer at or below 0 C neither percolates (``swr_percmicro.f90``) nor infiltrates as a thawed one
(``sq_dailycn.f90``). In the Dowagiac study layer 2 averaged -3 C in January-February.

Each day, before SWAT+'s day, Basin Ledger:
- reads each HRU's snow (``snowpack__liquid-equivalent_depth``, m of water);
- only on days some HRU's snow is over ``snow_m``, reads the soil layers' temperatures (``soil_layer__temperature``,
  per HRU layer, grid objects ``<hru>:<layer>``);
- sets the layers at or below ``temperature_c``, in HRUs with snow over ``snow_m``, to ``temperature_c``, and only
  those (``set_value_at_indices``).

At or below, not colder than: a layer held yesterday ends the day at the hold temperature, and must be held again
today, or SWAT+ cools it below 0 for the day. SWAT+ keeps temperatures in 4-byte reals, so a layer set to 0.1 reads
back as 0.10000000149, which is above 0.1: the comparison is with the hold temperature as SWAT+ stores it. So a layer
stays held while its HRU's snow lasts, with no state kept between days (a restart holds the same layers).

The values read are the end of yesterday. swatplus-bmi puts the value set in place of the one SWAT+ computes at the
start of the HRU's day, before snowmelt, runoff and percolation use it, and SWAT+ carries it on as its own
(swatplus-bmi's README, Setting a state). The temperatures are read only on snowy days because the exchange sends
each value it reads in its own write: reading ~12,000 layers every day costs more than SWAT+'s day.

It overrides SWAT+'s empirical soil temperature; no heat is accounted for (it isn't an energy balance). SWAT+ itself
stays stock.

The pieces here: ``Settings`` (the config's section, checked on read) and ``SoilHold`` (the day's hold).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

TEMPERATURE = "soil_layer__temperature"            # degC, per HRU layer (hru:layer), settable (swatplus-bmi 0.4.0)
SNOW = "snowpack__liquid-equivalent_depth"         # m of water, per HRU


@dataclass(frozen=True)
class Settings:
    temperature_c: float = 0.1   # [A] above 0: SWAT+ 62.0.1 counts a layer at 0 C as frozen (tmp <= 0.)
    snow_m: float = 0.010        # [A] the snow water (m) over which an HRU's layers are held: 10 mm


def settings(where: str, x: dict) -> Settings:
    """``[soil_hold]``: ``temperature_c`` (above 0) and ``snow_m`` (0 or more), each with its default."""
    if not isinstance(x, dict):
        raise ValueError(f"{where}: [soil_hold] is a table: temperature_c and snow_m")
    unknown = sorted(set(x) - {"temperature_c", "snow_m"})
    if unknown:
        raise ValueError(f"{where}: [soil_hold] unknown settings {unknown}")
    out = {}
    for key in ("temperature_c", "snow_m"):
        if key not in x:
            continue
        v = x[key]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"{where}: [soil_hold] {key} is a number; got {v!r}")
        out[key] = float(v)
    s = Settings(**out)
    if s.temperature_c <= 0:
        raise ValueError(f"{where}: [soil_hold] temperature_c is above 0: SWAT+ counts a layer at 0 C or below as "
                         f"frozen, so holding it there holds nothing; got {s.temperature_c}")
    if s.snow_m < 0:
        raise ValueError(f"{where}: [soil_hold] snow_m is 0 or more (m of snow water); got {s.snow_m}")
    return s


class SoilHold:
    """The hold on SWAT+ (``bmi``, swatplus-bmi or anything wrapping it). ``before_swat()`` holds the day's layers;
    ``held`` and ``snowy`` are its counts that day: the layers set and the HRUs with snow over ``snow_m``."""

    def __init__(self, bmi, s: Settings):
        names = set(bmi.get_output_var_names())
        missing = [v for v in (TEMPERATURE, SNOW) if v not in names]
        if missing or TEMPERATURE not in set(bmi.get_input_var_names()):
            import swatplus_bmi
            raise ValueError(f"[soil_hold] needs swatplus-bmi's soil temperature (settable) and snow "
                             f"({TEMPERATURE}, {SNOW}), which swatplus-bmi {swatplus_bmi.__version__} doesn't have")
        self._m, self.s = bmi, s
        hrus = {n: i for i, n in enumerate(bmi.get_grid_object_names(bmi.get_var_grid(SNOW)))}
        layers = bmi.get_grid_object_names(bmi.get_var_grid(TEMPERATURE))
        try:
            self.layer_hru = np.array([hrus[n.rpartition(":")[0]] for n in layers], dtype=int)
        except KeyError as e:
            raise ValueError(f"[soil_hold] soil layer of HRU {e} has no snow in SWAT+") from None
        self._t = np.empty(len(layers), dtype=bmi.get_var_type(TEMPERATURE))
        self._snow = np.empty(len(hrus), dtype=bmi.get_var_type(SNOW))
        # the hold temperature as SWAT+ stores it (4-byte reals): a layer held yesterday reads back at this
        self.ceiling = max(s.temperature_c, float(np.float32(s.temperature_c)))
        self.held = self.snowy = 0
        self.layers = np.empty(0, int)  # the day's layers held (indices of the temperature grid), for [plant_et_cn]

    def before_swat(self) -> int:
        """Hold the layers under snow at or below the hold temperature, at it; the number held."""
        self._m.get_value(SNOW, self._snow)
        over = self._snow > self.s.snow_m
        self.snowy, self.held, self.layers = int(over.sum()), 0, np.empty(0, int)
        if not self.snowy:  # no snow over the threshold: the temperatures aren't read
            return 0
        self._m.get_value(TEMPERATURE, self._t)
        hold = np.flatnonzero(over[self.layer_hru] & (self._t <= self.ceiling))
        if len(hold):
            self._m.set_value_at_indices(TEMPERATURE, hold, np.full(len(hold), self.s.temperature_c))
        self.held = len(hold)
        self.layers = hold
        return self.held

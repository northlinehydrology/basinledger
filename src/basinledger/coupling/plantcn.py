"""SWAT2012's plant-ET curve number (ICN = 1), as a Basin Ledger option on SWAT+ (docs/design.md, The plant-ET curve
number). Off unless a config has ``[plant_et_cn]``, so a run without it is unchanged.

SWAT+ dropped SWAT2012's second daily curve number method: codes.bsn's ``cn`` is "not used" in 61.0.2 and 62.0.1, and
``sq_dailycn.f90`` has only the soil-moisture retention (theory eq. 2:1.1.6). In SWAT2012 the plant-ET method keeps a
retention parameter S per HRU that rises with the day's potential ET and falls with the water reaching the soil, and
sets the day's curve number from it (Kannan et al. 2008; Neitsch et al. 2011, eq. 2:1.1.9). Soil-moisture retention
lets a storm on dry summer soil make runoff as soon as the profile's water rises; the plant-ET retention carries the
season's drying forward.

The rule here is SWAT2012's, taken from its source (rev 681 and rev 692 identical; github.com/swat-model/swat2012,
tag ``rev.692``, ``src/``) and checked against the theory document (Neitsch et al. 2011, pp. 105-106):

- The update, at the end of each HRU's day (``subbasin.f`` 283-284 in rev 692, 233-234 in rev 681)::

      S = S_prev + E0 * exp(-cncoef * S_prev / S_max) - P + Q_surf + Q_tile + Q_lat + W_perc

  ``E0`` the day's potential ET (``pet_day``), ``P`` the water reaching the soil surface (``precipday`` after
  ``snom.f`` and ``canopyint.f``: rain and melt less canopy interception), ``Q_surf`` the surface runoff reaching the
  channel that day (``qday``, after the surface lag), ``Q_tile`` the tile flow (``qtile``), ``Q_lat`` the lateral flow
  (``latq``) and ``W_perc`` the percolation out of the profile's bottom (``sepbtm``), all mm; ``S_max`` the CN1
  retention (``smx``, mm). The theory document's eq. 2:1.1.9 has ``E0``, ``R_day`` and ``Q_surf`` only; the source adds
  the three subsurface flows, and the source is followed.
- ICN = 1 puts no upper bound on S: only ICN = 2 holds it to ``smxco * smx`` (``subbasin.f`` 288). S may go below
  zero after a wet day; the curve number's floor below handles it. ``cap`` (off by default) is the ICN = 2 bound,
  offered as an option.
- The day's retention and curve number (``dailycn.f`` 80, 83-84, 86; theory eqs. 2:1.1.10, 2:1.1.11)::

      r = max(3, S);  frozen: r = S_max * (1 - exp(-cn_froz * r));  r = max(3, r);  CN = 25400 / (r + 254)

  Frozen is the second soil layer at or below 0 C, as in SWAT2012 and SWAT+'s ``sq_dailycn.f90``; ``cn_froz`` is the
  run's own (SWAT+'s ``parameters.bsn``, 0.000862 when unset: ``basin_prm_default.f90`` 37, as SWAT2012's
  ``readbsn.f`` 668).
- The start: ``S = 0.9 * S_max`` (``curno.f`` 94; theory p. 105).
- When an HRU's CN2 changes (a planting, harvest or tillage: ``curno``), S keeps its share of ``S_max``:
  ``S = S / S_max_old * S_max_new`` (``curno.f`` 96).
- ``cncoef``: SWAT2012's default 1.0 (``readbsn.f`` 662, ``readsub.f`` 400-406) [A]; its input documentation's range is
  0.5 to 2.

This module holds the rule as functions of the day's values (``initial``, ``rescale``, ``update``, ``retention``,
``curve_number``) and the config's section (``Settings``, ``settings``). The rule moves no water: it sets the curve
number SWAT+ splits the day's water reaching the soil with, into surface runoff and infiltration, and SWAT+ keeps its
own balance.

Kannan, N., Santhi, C., Williams, J.R., Arnold, J.G., 2008. Development of a continuous soil moisture accounting
procedure for curve number methodology and its behaviour with different evapotranspiration methods. Hydrological
Processes 22, 2114-2121. doi:10.1002/hyp.6811.
Neitsch, S.L., Arnold, J.G., Kiniry, J.R., Williams, J.R., 2011. Soil and Water Assessment Tool Theoretical
Documentation, Version 2009. Texas Water Resources Institute Technical Report 406.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

FLOOR = 3.0              # mm, the least retention (dailycn.f 80 and 84; SWAT+'s sq_dailycn.f90 the same)
CN_FROZ = 0.000862       # SWAT+'s and SWAT2012's cn_froz when the input leaves it unset
CN_FROZ_COLUMN = 26      # parameters.bsn: SWAT+ reads bsn_prm list-directed, cn_froz its 27th value (basin_module.f90)


@dataclass(frozen=True)
class Settings:
    cncoef: float = 1.0          # [A] SWAT2012's default (readbsn.f 662); its documented range 0.5 to 2
    initial: float = 0.9         # S at the run's start, a share of S_max (curno.f 94; theory p. 105)
    cap: float | None = None     # S held to cap * S_max after each update (ICN = 2's smxco); None: ICN = 1, no cap


def settings(where: str, x: dict) -> Settings:
    """``[plant_et_cn]``: ``cncoef`` (above 0), ``initial`` (above 0) and ``cap`` (above 0), each with its default."""
    if not isinstance(x, dict):
        raise ValueError(f"{where}: [plant_et_cn] is a table: cncoef, initial and cap")
    unknown = sorted(set(x) - {"cncoef", "initial", "cap"})
    if unknown:
        raise ValueError(f"{where}: [plant_et_cn] unknown settings {unknown}")
    out = {}
    for key in ("cncoef", "initial", "cap"):
        if key not in x:
            continue
        v = x[key]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
            raise ValueError(f"{where}: [plant_et_cn] {key} is a number above 0; got {v!r}")
        out[key] = float(v)
    return Settings(**out)


def cn_froz(parameters_bsn) -> float:
    """The run's ``cn_froz`` from SWAT+'s ``parameters.bsn`` (title, header, one row read in order), as SWAT+ takes
    it: 0.000862 when below 1e-6."""
    from pathlib import Path
    lines = Path(parameters_bsn).read_text().splitlines()
    head, row = lines[1].split(), lines[2].split()
    if len(head) > CN_FROZ_COLUMN and head[CN_FROZ_COLUMN] != "cn_froz":
        raise ValueError(f"{parameters_bsn}: the 27th column is {head[CN_FROZ_COLUMN]!r}, not cn_froz; SWAT+ reads "
                         "the row in order")
    v = float(row[CN_FROZ_COLUMN])
    return CN_FROZ if v < 1e-6 else v


def initial(smx, share: float = 0.9) -> np.ndarray:
    """S at the start: ``share * S_max`` (curno.f 94)."""
    return share * np.asarray(smx, float)


def rescale(s, smx_old, smx_new) -> np.ndarray:
    """S after CN2 changed: the same share of the new S_max (curno.f 96). Where S_max is unchanged, S as it is."""
    s, old, new = (np.asarray(a, float) for a in (s, smx_old, smx_new))
    return np.where(new != old, s / np.where(old > 0, old, 1.0) * new, s)


def update(s, smx, pet, water, qsurf, qtile, qlat, perc, cncoef: float = 1.0,
           cap: float | None = None) -> np.ndarray:
    """S at the end of the day from yesterday's (subbasin.f 283-284): the day's potential ET (``pet``), the water
    reaching the soil surface (``water``), surface runoff to the channel (``qsurf``), tile, lateral and percolation
    out of the profile (``qtile``, ``qlat``, ``perc``), all mm; ``cap`` the ICN = 2 bound (subbasin.f 288)."""
    s, smx = np.asarray(s, float), np.asarray(smx, float)
    out = (s + np.asarray(pet, float) * np.exp(-cncoef * s / smx) - np.asarray(water, float)
           + np.asarray(qsurf, float) + np.asarray(qtile, float) + np.asarray(qlat, float) + np.asarray(perc, float))
    return out if cap is None else np.minimum(out, cap * smx)


def retention(s, smx, frozen, froz: float = CN_FROZ) -> np.ndarray:
    """The day's retention r (mm; dailycn.f 80, 83-84): S held to 3 mm, then on frozen soil
    ``S_max * (1 - exp(-cn_froz * r))`` (theory eq. 2:1.1.10), held to 3 mm again."""
    smx = np.asarray(smx, float)
    r = np.maximum(FLOOR, np.asarray(s, float))
    r = np.where(np.asarray(frozen, bool), smx * (1.0 - np.exp(-froz * r)), r)
    return np.maximum(FLOOR, r)


def curve_number(r) -> np.ndarray:
    """CN from the retention (dailycn.f 86; theory eq. 2:1.1.11)."""
    return 25400.0 / (np.asarray(r, float) + 254.0)


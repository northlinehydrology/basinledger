"""SWAT+'s channels, each day: the water balance inside its channel routing (docs/design.md, SWAT+'s channels' own
books).

The ledger's pairs check what crosses between models. They can't see water made or lost inside one: in the Rappahannock
study (Dec 6, 2026) every pair closed while SWAT+'s channels took in about 2 million m3 in one storm that no link had
sent them (rain on the channels, which SWAT+ adds after the inflow it reports). This check closes each channel's day
from what swatplus-bmi reports of it, and the whole network's:

    inflow + rain on the channel
      = outflow + evaporation + transmission loss + groundwater loss + outflow taken + diversions + irrigation
        + gain in storage (the channel's and its floodplain's)

Each term is SWAT+'s own for the day just done (m3 s-1 over the day, or m3); nothing is computed but the
storage's change (today's less yesterday's, as sediment's books do) and the groundwater loss, the exchange's negative
(``channel_water__groundwater_exchange_volume_flow_rate`` is the gain less what was taken; Basin Ledger sets a channel
one or the other on a day, and a gain is in the inflow already).

- **inflow**: what SWAT+ reports entering (upstream channels and lakes, the land, aquifers, point sources, a gain
  from groundwater, transfers): ``ch_in_d``, set before rain is added;
- **rain**: rain on the channel's surface (``ch_wat_d%precip``, ``sd_channel_sediment3``; only on a day the channel
  has some inflow), read from SWAT+'s daily record (``channel_sd:precip``, m3);
- **outflow**: to the next object, after everything else (``ch_out_d``);
- **evaporation**, **transmission_loss**: ``ch_rtmusk``'s (``ch_wat_d%evap``, from ``channel_sd:evap``, m3; its
  ``trans_loss``). In two-way runs the transmission loss is set to zero (``no_transmission_loss``), the river
  exchange's;
- **groundwater_loss**: what a set groundwater loss took after routing; **outflow_taken**: what a set share took
  (``[kettles]``); **diversion**: what SWAT+'s water allocation took for its places of use (``wallo_control``);
  **irrigation**: what irrigation took from the channel's storage;
- **storage**: ``ch_stor`` and ``fp_stor``. Floodplain wetlands (``wet_stor``) aren't in it: SWAT+ 62.0.1's
  routing doesn't move water into or out of them, so their change is the HRUs' and isn't a channel's.

A channel's day closes if what it made (out + storage gain - in) is within ``atol`` + ``rtol`` x its gross (the sum
of every term's size and both storages'). SWAT+ keeps 4-byte reals and routes a day in substeps (with Muskingum,
``det / detmax + 1`` of them, more on a short reach), updating storage and outflow in each, so its own rounding grows
with the substeps, which aren't read. ``rtol`` is 2,048 of float32's unit roundoff (2**-24), 1.22e-4 [A]: the
Rappahannock's first days rounded to 250-330 of them (1.5e-5 and 2e-5 of a channel's gross), and the channels' rain
counted twice was 4% of a main stem's gross on a storm day. ``atol`` 1e-3 m3 (SWAT+ drops volumes below 1e-6 m3).
A message gives each share in roundoffs, so rounding and a leak can be told apart.

On by default (``[checks] channel_water = "stop"``): a day a channel doesn't close stops the run, naming the day, the
channels and what each made. ``"warn"`` books it and goes on with a warning; ``"off"`` (said explicitly) keeps no
books. SWAT+ makes the ``channel_sd`` records only after ``print.prt``'s ``nyskip`` years, so with the books on
the driver sets ``nyskip`` to 0 in the run's copy (as salt, transport and the recirculation's reads need; it changes
only what SWAT+ prints). The ledger takes the network's day (``channels:water:<term>``, summed over the channels, and what they made,
its gross, its share of the gross, how many channels were off and the worst one's); each channel's run totals and its
worst day go to ``outputs/channel_water.csv``. A channel's own day isn't in the ledger (a study basin has over 1,000).
"""

from __future__ import annotations

import csv
import math
import warnings
from pathlib import Path

import numpy as np

DAY = 86400.0
VAR = "channel_water__"
# (term, swatplus-bmi variable, to m3 for the day just done): its rates are m3 s-1 over the day; SWAT+'s daily
# channel_sd record (swatplus-bmi's reads of every printed column) is m3
IN = (("inflow", "channel_entrance_water_x-section__volume_flow_rate", DAY), ("rain", "channel_sd:precip", 1.0))
OUT = (("outflow", "channel_exit_water_x-section__volume_flow_rate", DAY), ("evaporation", "channel_sd:evap", 1.0),
       ("transmission_loss", VAR + "transmission_loss_volume_flow_rate", DAY),
       ("outflow_taken", VAR + "outflow_taken_volume_flow_rate", DAY),
       ("diversion", VAR + "diversion_volume_flow_rate", DAY),
       ("irrigation", VAR + "irrigation_withdrawal_volume_flow_rate", DAY))
EXCHANGE = VAR + "groundwater_exchange_volume_flow_rate"   # positive into the channel; its loss is an out term
STORAGE = (("channel", VAR + "volume"), ("floodplain", "channel_floodplain_water__volume"))  # m3 at the day's end
INS = {t for t, *_ in IN}
TERMS = (*(t for t, *_ in IN), *(t for t, *_ in OUT), "groundwater_loss")
MODES = ("stop", "warn", "off")
U32 = 2.0 ** -24          # float32's unit roundoff
RTOL, ATOL = 2048 * U32, 1e-3
FILE = "channel_water.csv"
SHOWN = 5  # channels named in a day's message


def variables() -> list[str]:
    """Every swatplus-bmi variable the books read."""
    return [v for _, v, *_ in (*IN, *OUT, *STORAGE)] + [EXCHANGE]



def _m3(x: float) -> str:
    """A volume for a message: whole m3, or three figures under 100 (a rounding residual reads as itself)."""
    return f"{x:,.0f}" if abs(x) >= 100 else f"{x:.3g}"


class ChannelWaterError(AssertionError):
    """A day SWAT+'s channels didn't close (``[checks] channel_water = "stop"``). An AssertionError, as the ledger's."""


class ChannelWaterWarning(UserWarning):
    """A day SWAT+'s channels didn't close (``[checks] channel_water = "warn"``), or, at start-up, books that aren't
    kept (said off, or a swatplus-bmi that doesn't report a channel's whole day). Not a ``StartWarning``: nothing
    about the run's start drifts."""


def missing(sw) -> list[str]:
    """The variables the installed swatplus-bmi doesn't offer."""
    return [v for v in variables() if not sw.has(v)]


class ChannelWater:
    """Each SWAT+ channel's water, each day, closed (module doc). ``sw``: swatplus-bmi's reads (``has``, ``names``,
    ``get``), after its start (or a restart's restore): the storage the first day starts from is what it holds now.
    ``saved``: ``state()`` from a restart."""

    def __init__(self, sw, mode: str = "stop", rtol: float = RTOL, atol: float = ATOL, saved: dict | None = None):
        if mode not in ("stop", "warn"):
            raise ValueError(f"[checks] channel_water is one of {MODES}; the books are kept for stop or warn, not "
                             f"{mode!r}")
        if not (rtol >= 0 and atol >= 0 and math.isfinite(rtol) and math.isfinite(atol)):
            raise ValueError(f"[checks] channel_water_rtol and channel_water_atol are numbers >= 0; got {rtol!r}, "
                             f"{atol!r}")
        gone = missing(sw)
        if gone:
            raise ValueError(f"[checks] channel_water: the installed swatplus-bmi offers no {', '.join(gone)}, which "
                             "a channel's day is closed by")
        self.sw, self.mode, self.rtol, self.atol = sw, mode, float(rtol), float(atol)
        self.channels = list(sw.names(STORAGE[0][1]))
        for v in variables()[1:]:
            if list(sw.names(v)) != self.channels:
                raise ValueError(f"swatplus-bmi's {v} isn't on the channels {STORAGE[0][1]} is on")
        self.storage = self._storage()
        n = len(self.channels)
        if saved:
            self.total = {k: np.array(v, float) for k, v in saved["total"].items()}
            self.worst = np.array(saved["worst"], float)
            self.worst_day = list(saved["worst_day"])
            self.days_off = np.array(saved["days_off"], float)
            self.days = int(saved["days"])
        else:
            self.total = {k: np.zeros(n) for k in (*TERMS, "storage_gain", "made")}
            self.worst = np.zeros(n)        # each channel's largest made in a day, by size, with its sign
            self.worst_day = [""] * n
            self.days_off = np.zeros(n)
            self.days = 0

    def _storage(self) -> np.ndarray:
        return sum(self.sw.get(v).astype(np.float64) for _, v in STORAGE)

    def day(self, L, date: str):
        """After SWAT+'s day: each channel's day closed, the network's booked in ``L``. Stops or warns (by the mode)
        on a channel that doesn't close, after booking the day."""
        terms = {t: self.sw.get(v).astype(np.float64) * k for t, v, k in (*IN, *OUT)}
        terms["groundwater_loss"] = np.clip(-self.sw.get(EXCHANGE).astype(np.float64) * DAY, 0.0, None)
        now = self._storage()
        gain = now - self.storage
        ins = sum(terms[t] for t, *_ in IN)
        outs = sum(terms[t] for t in TERMS if t not in INS)
        made = outs + gain - ins
        gross = sum(np.abs(v) for v in terms.values()) + np.abs(now) + np.abs(self.storage)
        bad_numbers = [c for i, c in enumerate(self.channels)
                       if not (np.isfinite(made[i]) and np.isfinite(gross[i]))]
        if bad_numbers:
            raise ChannelWaterError(f"SWAT+'s channels on {date} (day {self.days}): {', '.join(bad_numbers[:SHOWN])}"
                                    f"{' ...' if len(bad_numbers) > SHOWN else ''} report a day that isn't a number (a "
                                    "channel_sd read in print.prt's nyskip years?)")
        off = np.abs(made) > self.atol + self.rtol * gross

        k = "channels:water:"
        for t, v in terms.items():
            L.enter(k + t, float(v.sum()))
        L.enter(k + "storage", float(now.sum()))
        L.enter(k + "storage_gain", float(gain.sum()))
        L.enter(k + "made", float(made.sum()))
        L.enter(k + "made_gross", float(np.abs(made).sum()))
        g = float(gross.sum())
        L.enter(k + "closure_share", float(made.sum()) / g if g > 0 else 0.0)
        L.enter(k + "channels_off", float(off.sum()))
        i = int(np.argmax(np.abs(made))) if len(made) else 0
        L.enter(k + "worst_made", float(made[i]) if len(made) else 0.0)
        L.enter(k + "worst_share", float(made[i] / gross[i]) if len(made) and gross[i] > 0 else 0.0)

        for t, v in terms.items():
            self.total[t] += v
        self.total["storage_gain"] += gain
        self.total["made"] += made
        bigger = np.abs(made) > np.abs(self.worst)
        self.worst = np.where(bigger, made, self.worst)
        for j in np.flatnonzero(bigger):
            self.worst_day[j] = date
        self.days_off += off
        self.storage = now
        self.days += 1
        if off.any():
            msg = self.message(date, self.days - 1, terms, gain, made, gross, off)
            if self.mode == "stop":
                raise ChannelWaterError(msg)
            warnings.warn(msg, ChannelWaterWarning, stacklevel=2)

    def message(self, date, day, terms, gain, made, gross, off) -> str:
        idx = sorted(np.flatnonzero(off), key=lambda j: -abs(made[j]))
        n = len(idx)
        lines = [f"SWAT+'s channels didn't close on {date} (day {day}): {n} of {len(self.channels)} channels off, "
                 f"{_m3(made[idx].sum())} m3 made by them in all (negative: lost)"]
        for j in idx[:SHOWN]:
            ins = " + ".join(f"{t} {terms[t][j]:,.0f}" for t, *_ in IN)
            outs = " + ".join(f"{t} {terms[t][j]:,.0f}" for t in TERMS if t not in INS and terms[t][j] != 0.0)
            share = made[j] / gross[j] if gross[j] > 0 else math.inf
            lines.append(f"{self.channels[j]} made {_m3(made[j])} m3 ({share:.3g} of its gross {gross[j]:,.0f}, "
                         f"{abs(share) / U32:,.0f} float32 roundoffs): in {ins}; out {outs or '0'}; storage gain "
                         f"{gain[j]:,.0f}")
        if n > SHOWN:
            lines.append(f"and {n - SHOWN} more")
        lines.append(f"tolerance {self.rtol:.3g} of a channel's gross ({self.rtol / U32:,.0f} float32 roundoffs; SWAT+ "
                     f"rounds each substep in 4-byte reals) + {self.atol:g} m3 ([checks] channel_water_rtol, "
                     "channel_water_atol); [checks] channel_water = \"warn\" books it and goes on")
        return "\n- ".join(lines)

    def state(self) -> dict:
        return {"days": self.days, "total": {k: v.tolist() for k, v in self.total.items()},
                "worst": self.worst.tolist(), "worst_day": list(self.worst_day), "days_off": self.days_off.tolist()}

    def summary(self) -> dict:
        made = self.total["made"]
        i = int(np.argmax(np.abs(self.worst))) if len(self.worst) else 0
        return {"mode": self.mode, "rtol": self.rtol, "atol": self.atol, "channels": len(self.channels),
                "days": self.days, "made_m3": float(made.sum()), "made_gross_m3": float(np.abs(made).sum()),
                "channel_days_off": int(self.days_off.sum()),
                "worst": ({"channel": self.channels[i], "date": self.worst_day[i], "made_m3": float(self.worst[i])}
                          if len(self.worst) else None)}

    def write(self, path: Path):
        """Each channel's run: every term (m3), the storage's gain, what it made, its worst day and the days off."""
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["channel", "days", *TERMS, "storage_gain", "made", "worst_made", "worst_date", "days_off"])
            for j, c in enumerate(self.channels):
                w.writerow([c, self.days, *(repr(float(self.total[t][j])) for t in (*TERMS, "storage_gain", "made")),
                            repr(float(self.worst[j])), self.worst_day[j], int(self.days_off[j])])

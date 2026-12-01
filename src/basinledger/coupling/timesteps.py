"""A MODFLOW 6 model's time discretization rewritten to one-day steps, in a run's copy (docs/design.md, "Extending an
existing MODFLOW 6 model": stress periods).

Basin Ledger steps MODFLOW 6 one day at a time, with SWAT+. A model built for a study usually has longer steps:
monthly or seasonal stress periods of one step, or of a few steps growing by a factor. ``daily_steps`` rewrites the
TDIS file of a run's copy so that every period keeps its place and its length and is cut into one-day steps:

- **The stress periods stay.** Their number and order are unchanged, so every package's period blocks, time series,
  observations and output control apply to the same periods as before; only TDIS changes. Each rewritten row keeps
  the original after it (``was ...``), which MODFLOW 6 reads past.
- **A period's length becomes whole days.** Where periods aren't whole days (30.4375-day months, or a model in hours
  with a period of 36 hours), each period's end moves to the nearest day boundary, measured from the simulation's
  start, so no error builds up over the run: no end moves more than 12 hours. How far they moved is reported. A
  period too short to keep a whole day of its own is refused.
- **Adaptive time stepping is left out** (the ATS6 line commented out), since every step is a day.
- **Steady periods** are cut into days like the others: each day solved without storage, with that day's exchange.
- **Output control** keeps its words: ``ALL``, ``FIRST`` and ``LAST`` mean what they did, but ``STEPS`` and
  ``FREQUENCY`` count the new daily steps, and a model saving every step now writes every day.

A model whose steps are all one day already is left untouched. ``start_date`` reads TDIS's START_DATE_TIME, which the
driver compares with SWAT+'s start.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from pathlib import Path

import numpy as np

from .modflow6 import DAYS

KNOWN = ", ".join(repr(k) for k in DAYS)


def tdis_file(ws: str | Path) -> Path:
    """The simulation's TDIS file, from mfsim.nam's timing block."""
    ws = Path(ws)
    block = None
    for line in (ws / "mfsim.nam").read_text().splitlines():
        words = line.split()
        if not words or words[0].startswith("#"):
            continue
        key = words[0].upper()
        if key == "BEGIN":
            block = words[1].upper() if len(words) > 1 else None
        elif key == "END":
            block = None
        elif block == "TIMING" and key == "TDIS6" and len(words) > 1:
            return ws / words[1].strip("'\"")
    raise ValueError(f"{ws / 'mfsim.nam'}: no TDIS6 file in its timing block")


def _read(path: Path):
    """TDIS's options (upper-case keys), and its perioddata rows as (line index, perlen, nstp, tsmult)."""
    lines = path.read_text().splitlines()
    options: dict[str, tuple[int, list[str]]] = {}
    rows = []
    block = None
    for i, line in enumerate(lines):
        words = line.split()
        if not words or words[0].startswith(("#", "!", "//")):
            continue
        key = words[0].upper()
        if key == "BEGIN":
            block = words[1].upper() if len(words) > 1 else None
        elif key == "END":
            block = None
        elif block == "OPTIONS":
            options[key] = (i, words[1:])
        elif block == "PERIODDATA":
            if key in ("OPEN/CLOSE", "INTERNAL"):
                raise ValueError(f"{path.name}: period data read from {key}; Basin Ledger rewrites it in the file")
            rows.append((i, float(words[0].replace("d", "e").replace("D", "e")), int(words[1]),
                         float(words[2].replace("d", "e").replace("D", "e"))))
    return lines, options, rows


def _unit(path: Path, options, time_units: str | None) -> str:
    own = options.get("TIME_UNITS", (0, ["unknown"]))[1][0].lower()
    if own in DAYS:
        return own  # a stated unit that differs is refused when MODFLOW 6 starts (Modflow6)
    if own != "unknown" and own != "undefined":
        raise ValueError(f"MODFLOW 6 model in {own} (TDIS TIME_UNITS): a one-day step isn't a whole number of them; "
                         f"Basin Ledger converts {', '.join(DAYS)}")
    if time_units not in DAYS:
        raise ValueError(f"MODFLOW 6 model's time units are undefined (TDIS TIME_UNITS): state them in the config, "
                         f"[modflow6] time_units = one of {KNOWN}")
    return time_units


def daily_steps(ws: str | Path, time_units: str | None = None) -> list[str]:
    """Rewrite the TDIS of the MODFLOW 6 simulation in ``ws`` (a run's copy: it is changed in place) so every time
    step is one day, each stress period kept. ``time_units``: the model's, where its TDIS leaves them undefined.
    Returns what was changed, as notes for the start-up (empty when every step was a day already)."""
    path = tdis_file(ws)
    lines, options, rows = _read(path)
    unit = _unit(path, options, time_units)
    per_day = 1.0 / DAYS[unit]  # the model's time units in a day
    ats = "ATS6" in options
    t, ends, new = 0.0, [0], []
    for k, (_, perlen, nstp, tsmult) in enumerate(rows, start=1):
        if perlen <= 0.0 or nstp < 1:
            raise ValueError(f"{path.name}: period {k} has length {perlen} and {nstp} steps")
        t += perlen / per_day
        end = math.floor(t + 0.5)  # each end to the nearest day from the start, so no error builds up
        days = end - ends[-1]
        if days < 1:
            raise ValueError(f"{path.name}: period {k} is {perlen / per_day:g} days, too short to keep a whole day "
                             f"once periods end on day boundaries; Basin Ledger steps one day at a time")
        ends.append(end)
        new.append(days)
    daily = all(abs(p / per_day - n) < 1e-9 and n == d and (n == 1 or s == 1.0)
                for (_, p, n, s), d in zip(rows, new))
    if daily and not ats:
        return []

    out = list(lines)
    for (i, perlen, nstp, tsmult), days in zip(rows, [] if daily else new):
        out[i] = f"  {days * per_day!r} {days} 1.0  was {' '.join(lines[i].split())}"
    if ats:
        i = options["ATS6"][0]
        out[i] = f"# {lines[i].strip()}  (adaptive time stepping left out by Basin Ledger: every step is a day)"
    head = "# Basin Ledger: every time step one day (coupling/timesteps.py, daily_steps), each period kept"
    path.write_text("\n".join([head] + out) + "\n")

    steps = sum(n for _, _, n, _ in rows)
    growing = sum(1 for _, _, n, s in rows if n > 1 and s != 1.0)
    was = f"{steps:,} steps" + (f", growing in {growing} periods" if growing else "")
    notes = [] if daily else [(f"MODFLOW 6's time steps rewritten to one day each in the run's copy: {len(rows)} "
                               f"stress periods, {ends[-1]:,} days (they had {was}); each period's input stays as "
                               f"given")]
    moved = [abs(e - s) for e, s in zip(ends[1:], _starts(rows, per_day)) if abs(e - s) > 1e-9]
    if moved:
        notes.append(f"MODFLOW 6's stress periods aren't whole days: {len(moved)} of {len(rows)} period ends moved to "
                     f"the nearest day, at most {max(moved) * 24:.3g} hours")
    if ats:
        notes.append("MODFLOW 6's adaptive time stepping (ATS6) left out: every step is a day")
    return notes


def _starts(rows, per_day):
    """Each period's end in days from the simulation's start, as the model has it."""
    t, out = 0.0, []
    for _, perlen, _, _ in rows:
        t += perlen / per_day
        out.append(t)
    return out


def start_date(ws: str | Path) -> dt.date | None:
    """TDIS's START_DATE_TIME as a date, or None where it is missing or isn't an ISO date."""
    _, options, _ = _read(tdis_file(ws))
    words = options.get("START_DATE_TIME", (0, []))[1]
    m = re.match(r"\d{4}-\d{2}-\d{2}", words[0]) if words else None
    try:
        return dt.date.fromisoformat(m.group(0)) if m else None
    except ValueError:
        return None


# ---------- restarts: the days left ----------

def _input_files(ws: Path) -> dict[Path, str]:
    """The simulation's input files that can hold stress period blocks or times, each once, with what it is
    ("TS6", "TAS6", or "" for a package, an exchange, a mover or observations): every model's packages, every
    exchange, and what their options read."""
    from .mover import _blocks

    out: dict[Path, str] = {}

    def add(f: Path, kind: str = ""):
        if f in out or not f.exists():
            return
        out[f] = kind
        for name, _, lines in _blocks(f, ws):
            if name == "OPTIONS":
                for words in lines:
                    up = [w.upper() for w in words]
                    if "FILEIN" in up and up[0] in ("TS6", "TAS6", "MVR6", "MVE6", "OBS6"):
                        add(ws / words[up.index("FILEIN") + 1].strip("'\""), up[0] if up[0] in ("TS6", "TAS6")
                            else "")

    for name, _, lines in _blocks(ws / "mfsim.nam", ws):
        if name == "MODELS":
            for words in lines:
                for b, _, plines in _blocks(ws / words[1].strip("'\""), ws):
                    if b == "PACKAGES":
                        for p in plines:
                            add(ws / p[1].strip("'\""))
        elif name == "EXCHANGES":
            for words in lines:
                add(ws / words[1].strip("'\""))
    return out


_BEGIN = re.compile(r"^(\s*BEGIN\s+PERIOD\s+)(\d+)(.*)$", re.IGNORECASE)
_END = re.compile(r"^(\s*END\s+PERIOD)(\s+\d+)?(.*)$", re.IGNORECASE)
_DIGITS = re.compile(r"\d+")


def _rekey(path: Path, first: int) -> bool:
    """A file's PERIOD blocks renumbered for a simulation starting at period ``first`` (1-based): blocks from
    ``first`` on move down by ``first - 1``; of the blocks before it, the last becomes period 1 where ``first`` has
    no block of its own (its data are in effect then), and the others are left out. Returns whether it changed."""
    lines = path.read_text().splitlines()
    spans, k = [], None  # (period, begin line, end line)
    for i, line in enumerate(lines):
        m = _BEGIN.match(line)
        if m:
            k = (int(m.group(2)), i)
        elif k is not None and _END.match(line):
            spans.append((k[0], k[1], i))
            k = None
    if not spans or first == 1:
        return False
    before = [s for s in spans if s[0] < first]
    carried = before[-1] if before and not any(s[0] == first for s in spans) else None
    drop, renumber = set(), {}
    for s in spans:
        if s[0] >= first:
            renumber[s] = s[0] - first + 1
        elif s is carried:
            renumber[s] = 1
        else:
            drop.update(range(s[1], s[2] + 1))
    for s, n in renumber.items():
        b, e = _BEGIN.match(lines[s[1]]), _END.match(lines[s[2]])
        lines[s[1]] = f"{b.group(1)}{n}{b.group(3)}"
        number = _DIGITS.sub(str(n), e.group(2) or "")
        lines[s[2]] = f"{e.group(1)}{number}{e.group(3)}"
    path.write_text("\n".join(x for i, x in enumerate(lines) if i not in drop) + "\n")
    return True


def _shift_times(path: Path, t0: float) -> bool:
    """A time series' times (its TIMESERIES block's first column) or a time-array series' (each TIME block's
    header) moved back by ``t0``, in the model's time units, for a simulation starting ``t0`` later."""
    lines = path.read_text().splitlines()
    block, changed = None, False
    for i, line in enumerate(lines):
        words = line.split()
        if not words or words[0].startswith(("#", "!", "//")):
            continue
        key = words[0].upper()
        if key == "BEGIN":
            block = words[1].upper() if len(words) > 1 else None
            if block == "TIME" and len(words) > 2:  # a time-array series' array at a time
                lines[i] = line.replace(words[2], repr(float(words[2].replace("d", "e").replace("D", "e")) - t0), 1)
                changed = True
        elif key == "END":
            block = None
        elif block == "TIMESERIES":
            lead = line[: len(line) - len(line.lstrip())]
            t = float(words[0].replace("d", "e").replace("D", "e")) - t0
            lines[i] = lead + " ".join([repr(t)] + words[1:])
            changed = True
    if changed:
        path.write_text("\n".join(lines) + "\n")
    return changed


def remaining_days(ws: str | Path, day: int, time_units: str | None = None) -> list[str]:
    """The simulation in ``ws`` (a run's copy: changed in place) cut to the days from ``day`` on, for a restart:
    TDIS keeps the periods not yet over, the one ``day`` falls in shortened to its days left; every input file's
    PERIOD blocks are renumbered to match, the block in effect on ``day`` becoming period 1; and time series and
    time-array series move back by the days run, so each value falls on the same day as before. The steps must be
    one day each already (``daily_steps``). Returns the files changed, by name."""
    ws = Path(ws)
    path = tdis_file(ws)
    lines, options, rows = _read(path)
    unit = _unit(path, options, time_units)
    per_day = 1.0 / DAYS[unit]
    days = [p / per_day for _, p, _, _ in rows]
    if any(abs(d - round(d)) > 1e-9 or n != round(d) for d, (_, _, n, _) in zip(days, rows)):
        raise ValueError(f"restart at day {day}: the model's steps aren't one day each; a run rewrites them first "
                         f"(timesteps.daily_steps)")
    ends = np.cumsum([round(d) for d in days])
    if not 0 < day < ends[-1]:
        raise ValueError(f"restart at day {day}: the simulation is {int(ends[-1])} days")
    k = int(np.searchsorted(ends, day, side="right"))  # 0-based period the day falls in
    left = int(ends[k]) - day
    out = list(lines)
    first_row = rows[k][0]
    out[first_row] = f"  {left * per_day!r} {left} 1.0"
    drop = {r[0] for r in rows[:k]}
    text = []
    block = None
    for i, line in enumerate(out):
        if i in drop:
            continue
        words = line.split()
        if words and words[0].upper() == "BEGIN":
            block = words[1].upper() if len(words) > 1 else None
        elif words and words[0].upper() == "END":
            block = None
        elif block == "DIMENSIONS" and words and words[0].upper() == "NPER":
            line = f"  NPER  {len(rows) - k}"
        text.append(line)
    path.write_text("\n".join(text) + "\n")
    changed = [path.name]
    t0 = day * per_day
    for f, kind in _input_files(ws).items():
        if f == path:
            continue
        if (_shift_times(f, t0) if kind else _rekey(f, k + 1)):
            changed.append(f.name)
    return changed


def own_steps(ws: str | Path, time_units: str | None = None) -> tuple[list[int], list[str]]:
    """MODFLOW 6 at its own time steps (``[modflow6] steps = "own"``, docs/components-and-links.md, round D): each
    step's length in whole days, in order, and the start-up's notes. The model keeps its steps; where its periods
    aren't whole days (30.4375-day months), each period's end moves to the nearest day from the start, as
    ``daily_steps`` does, and the run's copy of TDIS says so. A period of several steps keeps them only where they
    fall on whole days (equal steps that divide its days); otherwise it's refused, and ``steps = "daily"`` takes it.
    Adaptive time stepping is refused: its steps aren't known before the run."""
    path = tdis_file(ws)
    lines, options, rows = _read(path)
    unit = _unit(path, options, time_units)
    per_day = 1.0 / DAYS[unit]
    if "ATS6" in options:
        raise ValueError(f"{path.name}: adaptive time stepping (ATS6) gives steps Basin Ledger can't know before the "
                         "run; [modflow6] steps = \"daily\" cuts the model into days instead")
    t, ends, steps, out, moved = 0.0, [0], [], list(lines), False
    for k, (i, perlen, nstp, tsmult) in enumerate(rows, start=1):
        if perlen <= 0.0 or nstp < 1:
            raise ValueError(f"{path.name}: period {k} has length {perlen} and {nstp} steps")
        t += perlen / per_day
        end = math.floor(t + 0.5)
        days = end - ends[-1]
        if days < nstp or (nstp > 1 and (tsmult != 1.0 or days % nstp)):
            raise ValueError(f"{path.name}: period {k}'s {nstp} steps of {perlen / per_day:g} days don't fall on whole "
                             "days; [modflow6] steps = \"daily\" cuts the model into days instead")
        if abs(perlen / per_day - days) > 1e-9:
            out[i] = f"  {days * per_day!r} {nstp} {tsmult!r}  was {' '.join(lines[i].split())}"
            moved = True
        ends.append(end)
        steps += [days // nstp] * nstp
    notes = [f"MODFLOW 6 at its own steps: {len(steps):,} steps over {ends[-1]:,} days, from {min(steps)} to "
             f"{max(steps)} days; links to it exchange at its steps"]
    if moved:
        path.write_text("\n".join(["# Basin Ledger: period ends moved to whole days (coupling/timesteps.py, own_steps)"]
                                  + out) + "\n")
        shifts = [abs(e - s) for e, s in zip(ends[1:], _starts(rows, per_day)) if abs(e - s) > 1e-9]
        notes.append(f"MODFLOW 6's stress periods aren't whole days: {len(shifts)} of {len(rows)} period ends moved "
                     f"to the nearest day, at most {max(shifts) * 24:.3g} hours")
    return steps, notes

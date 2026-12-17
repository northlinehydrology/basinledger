"""A nested SWMM site in a worker process of its own (docs/design.md, "Several sites, each in a process of its own").

swmm-toolkit holds one model per process (its solver's state is the library's globals), so each ``[[sites]]`` entry
runs in a worker: ``python -m basinledger.coupling.site_worker``, started with the driver's own interpreter, holding
epaswmm-bmi's model and ``SwmmSite`` (coupling/swmm.py) and nothing of the other models'. The driver keeps a
``SiteWorker``, a stand-in with the site's fixed facts and the maps that need MODFLOW 6 (``SiteMaps``), and exchanges
with the worker every day:

- at start-up, in: the site's config, the run's start, length and folder, whether MODFLOW 6 is coupled, each gage's
  hourly rain and each watering group's hourly water; out: the site's fixed facts (``SwmmSite.facts``);
- each day, in: the day, each node route's inflow rate and each storage unit's withdrawal rate (routes.py), the
  head under each SWMM aquifer where the site keeps its own beside MODFLOW 6, and the water the routes brought each
  watering group with no file (``land:<site>:<group>``), by the hour; out: the day as SWMM booked it (``SiteDay``),
  with each storage unit's depth at midnight;
- at a save, out: what a restart needs to replay the site (``SwmmSite.saved_state``); at a restart, in: that, replayed
  in the worker before the first day (``SwmmSite.replay``);
- at the end: finalize (SWMM's report and output written).

The messages go over the worker's stdin and stdout, each a pickle of plain values (floats, numpy arrays, dicts) after
its length: float64 crosses exactly, so a site gives the same numbers here as it would in the driver's process. The
worker first moves its stdout aside (fd 1 onto stderr), so nothing a library prints can get into the messages; its
stderr goes to ``worker.log`` in the site's run folder.

``subprocess``, not ``multiprocessing``: a fresh interpreter on every platform (Windows has no fork; macOS spawns), no
re-import of the study's own script (multiprocessing's spawn runs an unguarded ``__main__`` again in the child, which
would start the study again), and allowed inside a scenario's case, which already runs in a process of its own.

Failure: an exception in the worker (a refusal at start-up, a SWMM error mid-run) comes back as the same exception with
the same message, raised in the driver at the call that made it; a worker that dies without a word stops the run with
the site's name, the day, its exit code and the end of its log. Warnings in the worker are raised again in the driver.
No orphans: ``close`` asks for SWMM's finalize, waits, and kills a worker that doesn't answer; a worker still alive
when the driver's process exits is killed (``atexit``); and a worker exits by itself when its stdin closes, so one whose
driver was killed outright doesn't outlive it.
"""

from __future__ import annotations

import atexit
import datetime as dt
import os
import pickle
import struct
import subprocess
import sys
import traceback
import warnings
import weakref
from pathlib import Path

import numpy as np

from .swmm import SiteConfig, SiteDay, SiteMaps

_HEADER = struct.Struct("<Q")
_LIVE: weakref.WeakSet = weakref.WeakSet()   # every worker not yet closed, killed at exit
FINALIZE_WAIT = 60.0                          # s a worker has to finalize SWMM before it's killed
LOG_TAIL = 20                                 # lines of a dead worker's log in the error


def _binary(fd: int):
    """Windows: a pipe's descriptor in binary mode, so no byte of a message is translated."""
    if sys.platform == "win32":
        import msvcrt
        msvcrt.setmode(fd, os.O_BINARY)


def _send(stream, obj):
    data = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
    stream.write(_HEADER.pack(len(data)))
    stream.write(data)
    stream.flush()


def _read_exactly(stream, n: int) -> bytes | None:
    out = bytearray()
    while len(out) < n:
        chunk = stream.read(n - len(out))
        if not chunk:
            return None
        out += chunk
    return bytes(out)


def _receive(stream):
    """The next message, or None when the other end has closed."""
    head = _read_exactly(stream, _HEADER.size)
    if head is None:
        return None
    body = _read_exactly(stream, _HEADER.unpack(head)[0])
    return None if body is None else pickle.loads(body)


def _picklable(e: BaseException) -> BaseException:
    """``e`` if it crosses the boundary as itself, else a RuntimeError with its type and message."""
    try:
        pickle.loads(pickle.dumps(e))
        return e
    except Exception:
        return RuntimeError(f"{type(e).__name__}: {e}")


class SiteWorker(SiteMaps):
    """A site's stand-in in the driver: its fixed facts, its maps, and its worker process (see the module's note)."""

    def __init__(self, cfg: SiteConfig, start: dt.date, days: int, folder: Path, modflow: bool,
                 rain: dict[str, np.ndarray] | None = None, watering: dict[str, np.ndarray] | None = None):
        import importlib.util
        if importlib.util.find_spec("epaswmm_bmi") is None:
            raise ImportError("a [[sites]] SWMM model needs epaswmm-bmi: pip install 'basinledger[swmm]'")
        self.cfg, self.name = cfg, cfg.name
        self.day: int | None = None
        self._inflows: dict[int, float] = {}
        self._withdrawals: dict[int, float] = {}
        self._heads: np.ndarray | None = None
        self._route_water: dict[str, np.ndarray] = {}
        self._waiting = self._failed = False
        run_dir = Path(folder) / "sites" / cfg.name
        run_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = run_dir / "worker.log"
        log = open(self.log_path, "wb")
        try:
            # unbuffered, so its log is complete if it dies; the driver's own basinledger first on the path, so the
            # worker runs the same code however the driver found it; -P: nothing imported from the working folder
            import basinledger
            here = str(Path(basinledger.__file__).resolve().parents[1])
            env = dict(os.environ, PYTHONUNBUFFERED="1",
                       PYTHONPATH=os.pathsep.join(p for p in (here, os.environ.get("PYTHONPATH")) if p))
            self._proc = subprocess.Popen([sys.executable, "-P", "-m", "basinledger.coupling.site_worker"],
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, env=env)
        finally:
            log.close()
        _LIVE.add(self)
        _binary(self._proc.stdin.fileno())
        _binary(self._proc.stdout.fileno())
        try:
            facts = self._call("start", (cfg, start, days, Path(folder), modflow, rain, watering), "at start-up")
        except BaseException:
            self.close()
            raise
        for k, v in facts.items():
            setattr(self, k, v)
        self.rain = dict.fromkeys(facts["rain_gages"])   # the gages the run's rain is set on (the rates stay there)

    # ---------- the exchange ----------
    def _send(self, op: str, args: tuple, when: str):
        try:
            _send(self._proc.stdin, (op, args))
        except (BrokenPipeError, OSError):
            self._failed = True
            self._died(when)

    def _answer(self, when: str):
        try:
            msg = _receive(self._proc.stdout)
        except (OSError, EOFError, pickle.UnpicklingError):
            msg = None
        if msg is None:
            self._failed = True
            self._died(when)
        status, value, caught = msg[0], msg[1], msg[-1]
        for category, text in caught:
            warnings.warn(text, category, stacklevel=3)
        if status == "error":
            self._failed = True
            value.add_note(f"(site {self.name}'s SWMM worker, {when}; its log: {self.log_path})")
            raise value
        return value

    def _call(self, op: str, args: tuple, when: str):
        self._send(op, args, when)
        return self._answer(when)

    def _died(self, when: str):
        try:
            code = self._proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            code = self._proc.wait()
        _LIVE.discard(self)
        try:
            tail = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-LOG_TAIL:]
        except OSError:
            tail = []
        raise RuntimeError(f"site {self.name}: its SWMM worker stopped {when} (exit code {code}) without an answer; "
                           f"the end of its log ({self.log_path}):\n" + ("\n".join(tail) or "(empty)"))

    # ---------- water into its nodes, and out of its storage units (routes.py) ----------
    def set_inflows(self, rates: dict[int, float]):
        """The day's inflow rate (m3 s-1) into each node a route reaches: sent with the day."""
        self._inflows = {int(i): float(q) for i, q in rates.items()}

    def set_withdrawals(self, rates: dict[int, float]):
        """The day's withdrawal rate (m3 s-1) asked of each storage unit a route draws from: sent with the day."""
        self._withdrawals = {int(k): float(q) for k, q in rates.items()}

    def set_aquifer_heads(self, heads: np.ndarray):
        """The day's head under each subcatchment, m (SwmmSite.set_aquifer_heads): sent with the day."""
        self._heads = np.asarray(heads, float).copy()

    def set_route_water(self, day: int, water: dict[str, np.ndarray]):
        """The water the routes brought each group with no file, m3 in each hour (SwmmSite.set_route_water): sent
        with the day."""
        self._route_water = {g: np.asarray(v, float).copy() for g, v in water.items()}

    # ---------- restarts (SwmmSite.saved_state, SwmmSite.replay) ----------
    def saved_state(self) -> tuple[dict, dict[str, np.ndarray]]:
        return self._call("saved_state", (), "at the save")

    def replay(self, meta: dict):
        self._call("replay", (meta,), "replaying the saved days")

    # ---------- the day ----------
    def begin_day(self, day: int):
        """Send the worker its day (``day``, 0-based) with the inflows and withdrawals set for it; it runs while the
        driver sends the other sites theirs."""
        self.day = day
        args = (day, self._inflows, self._withdrawals, self._heads, self._route_water)
        self._inflows, self._withdrawals, self._heads, self._route_water = {}, {}, None, {}
        self._send("day", args, f"on day {day}")
        self._waiting = True

    def end_day(self) -> SiteDay:
        """The day the worker ran, as SWMM booked it."""
        self._waiting = False
        return self._answer(f"on day {self.day}")

    def advance_day(self, day: int) -> SiteDay:
        self.begin_day(day)
        return self.end_day()

    def _area(self) -> np.ndarray:
        return self.area

    # ---------- the end ----------
    def finalize(self):
        """SWMM finalized in the worker (its report and output written), and the worker gone."""
        self.close(finalize=True)

    def close(self, finalize: bool = True):
        """Finalize SWMM if asked, wait for the worker to exit, kill it if it doesn't. An error from SWMM's finalize
        is raised once the worker is gone, unless the worker had failed already (the run has that error)."""
        proc = getattr(self, "_proc", None)
        if proc is None or getattr(self, "_closed", False):
            return
        self._closed = True
        error = None
        try:
            if finalize and proc.poll() is None:
                try:
                    if self._waiting:         # a day sent and not read (another site failed first): read it
                        self._waiting = False
                        _receive(proc.stdout)
                    _send(proc.stdin, ("finalize", ()))
                    proc.wait(timeout=FINALIZE_WAIT)   # the answer is in the pipe by then
                    msg = _receive(proc.stdout)
                    if msg is not None and msg[0] == "error" and not self._failed:
                        error = msg[1]
                except (BrokenPipeError, OSError, EOFError, pickle.UnpicklingError, subprocess.TimeoutExpired):
                    pass
        finally:
            for s in (proc.stdin, proc.stdout):
                try:
                    s.close()
                except OSError:
                    pass
            if proc.poll() is None:
                try:
                    proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            _LIVE.discard(self)
        if error is not None:
            raise error

    def kill(self):
        """Stop the worker at once (at exit)."""
        proc = getattr(self, "_proc", None)
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        _LIVE.discard(self)


@atexit.register
def _kill_all():
    for w in list(_LIVE):
        w.kill()


# ---------- the worker ----------
def _category(c: type) -> type:
    """A warning's category if it crosses the boundary as itself, else UserWarning."""
    try:
        pickle.loads(pickle.dumps(c))
        return c
    except Exception:
        return UserWarning


def main() -> int:
    """The worker's loop: one SwmmSite, run as the driver asks, until it says finalize or its stdin closes."""
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)               # anything printed now goes to the log, not into the messages
    _binary(out.fileno())
    _binary(0)
    inp = sys.stdin.buffer
    site = None
    try:
        while True:
            msg = _receive(inp)
            if msg is None:      # the driver is gone
                return 0
            op, args = msg
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                try:
                    if op == "start":
                        from .swmm import SwmmSite
                        site = SwmmSite(*args)
                        result = site.facts()
                    elif op == "day":
                        day, inflows, withdrawals, heads, water = args
                        site.set_inflows(inflows)
                        site.set_withdrawals(withdrawals)
                        if heads is not None:
                            site.set_aquifer_heads(heads)
                        if water:
                            site.set_route_water(day, water)
                        result = site.advance_day(day)
                    elif op == "saved_state":
                        result = site.saved_state()
                    elif op == "replay":
                        result = site.replay(*args)
                    elif op == "finalize":
                        s, site = site, None
                        if s is not None:
                            s.finalize()
                        result = None
                    else:
                        raise ValueError(f"site worker: no operation {op!r}")
                    reply = ("ok", result)
                except BaseException as e:   # noqa: BLE001 - every error goes back to the driver
                    traceback.print_exc()
                    reply = ("error", _picklable(e))
                    if op == "start":
                        site = None
            _send(out, reply + ([(_category(w.category), str(w.message)) for w in caught],))
            if op == "finalize" or (op == "start" and reply[0] == "error"):
                return 0
    finally:
        if site is not None:
            try:
                site.finalize()
            except Exception:   # noqa: BLE001 - the driver is gone or has its error already
                traceback.print_exc()


if __name__ == "__main__":
    sys.exit(main())

"""SWAT+'s percolation into MODFLOW 6's unsaturated zone (UZF) on chosen cells (``[recharge.uzf]``; docs/design.md,
"The unsaturated zone through MODFLOW 6's UZF").

A cell whose node has a UZF land entry (LANDFLAG 1) takes its share of the surface model's percolation as UZF's
infiltration (FINF), set each day in MODFLOW 6's input memory before the solve; every other mapped cell takes it as
recharge (coupling/recharge.py), through ``[recharge.delay]`` if that is set. UZF's cells, their chains below layer 1
(IVERTCON), their properties and waves are the model's: Basin Ledger sets only FINF.

**The checks** (``UzfLink.problems``, all listed at once, refused): every UZF cell's node has convertible storage
(STO ICONVERT 1) and specific yield equal to its thts - thtr (UZF places the water table by specific yield, so a
chained cell over confined storage empties its profile on the first day); UZF's ET and its groundwater seepage off;
no mover and no auxiliary area multiplier; one land entry per node, each on the recharge map; and, with ``cells``,
the land cells exactly the study's choice. Steady periods are refused by the driver (``existing.steady_periods``).

**The day** (``set_infiltration`` before the solve, ``after_solve`` after it), m3: what Basin Ledger set (``to_uzf``),
what UZF took (APPLIEDINF), what it put into the groundwater (its SIMVALS, UZF-GWRCH), its storage change (QSTO,
positive a gain) and what it rejected (REJINF), which leaves the coupled models, reported. UZF's own budget closes
to about 1e-7 of its infiltration, not to the bit: its storage term is the water content averaged over the
unsaturated thickness times the thickness, so a water table that moves on a dry day leaves a residual of its own
(1e-5 m3 on the test aquifer's first day, with nothing infiltrating). The residual is booked and held to
``closure_rtol`` of the larger of the day's gross flow and the water UZF holds.

**State** (``state``, ``restore``): the waves (UZDPST, UZTHST, UZFLST, UZSPST: cells x waves; NWAVST), the water
table (WATAB, WATABOLD) and the water content (WCNEW, WCOLD), as MODFLOW 6 holds them (model units). The wave arrays
are cut to the most waves any cell holds, as only those are read. MODFLOW 6 resets the waves at its first period
(``uzf_rp``), so a restart's state goes back after the first day is prepared and before it is solved.

**UZT (next).** UZT's sources are by UZF entry, so the percolation's concentration can go on the same land entries
(``land``) the same day; nothing here stands in its way. Until it is built, transport and salt are refused with UZF.
"""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

from .modflow6 import LT, Modflow6

WAVES = ("UZDPST", "UZTHST", "UZFLST", "UZSPST")          # cells x waves
CELLS = ("NWAVST", "WATAB", "WATABOLD", "WCNEW", "WCOLD")  # one per cell
STATE = WAVES + CELLS
CLOSURE_FLOOR = 1.0  # m3: the least a day's residual is measured against (as MODFLOW 6's closure)


def read_cells(path, node_of) -> np.ndarray:
    """``[recharge.uzf] cells``: a CSV of the cells given UZF (layer,row,col | layer,icell2d | node), as 0-based
    reduced nodes, sorted. A cell listed twice is refused."""
    from ..mapping import cell_node
    with open(path, newline="") as f:
        nodes = [cell_node(r, node_of, "[recharge.uzf] cells") for r in csv.DictReader(f)]
    if not nodes:
        raise ValueError(f"[recharge.uzf] cells: {path} lists no cells")
    if len(set(nodes)) != len(nodes):
        raise ValueError(f"[recharge.uzf] cells: {len(nodes) - len(set(nodes))} cells listed more than once")
    return np.array(sorted(nodes), int)


class UzfLink:
    """The surface model's percolation as UZF's infiltration on the cells UZF has land entries on.

    ``mf6``: the coupled groundwater model; ``package``: its UZF package's name; ``mapped``: the nodes the recharge
    map reaches; ``chosen``: ``[recharge.uzf] cells`` as nodes, or None (the land cells are the choice);
    ``sy_tolerance``, ``closure_rtol``: the setting's. The checks run at construction; what fails is raised at once,
    every problem listed."""

    def __init__(self, mf6: Modflow6, package: str, mapped: np.ndarray, chosen: np.ndarray | None = None,
                 sy_tolerance: float = 1e-6, closure_rtol: float = 1e-6):
        self.mf6, self.package = mf6, package.upper()
        self.sy_tolerance, self.closure_rtol = float(sy_tolerance), float(closure_rtol)
        m, p = mf6.model, self.package
        if str(mf6.get("PACKAGE_TYPE", m, p)[0]).strip().lower() != "uzf":
            raise ValueError(f"[recharge.uzf] package {package!r} isn't a UZF package")
        self.nodes = mf6.package_nodes(p)                                   # each UZF cell's node, 0-based
        self.landflag = mf6.get_model_units("LANDFLAG", m, p).astype(int)[: len(self.nodes)]
        self.ivertcon = mf6.get_model_units("IVERTCON", m, p).astype(int)[: len(self.nodes)]  # 1-based, 0 none
        self.land = np.flatnonzero(self.landflag == 1)                      # land entries, 0-based
        n_cells = len(mf6.cell_area)
        self.on = np.zeros(n_cells, bool)                                   # by node: a land entry takes its water
        self.on[self.nodes[self.land]] = True
        self.entry_of = np.full(n_cells, -1, int)
        self.entry_of[self.nodes[self.land]] = self.land
        self._finf = f"__INPUT__/{m}/{p}/FINF"
        self._finf_buf = np.zeros(len(self.nodes))
        self._factor = 1.0 if mf6.si else mf6.factor(LT)                    # model units -> m d-1
        bad = self.problems(np.unique(mapped), chosen)
        if bad:
            raise ValueError(f"[recharge.uzf] {package}: MODFLOW 6's UZF package can't take SWAT+'s percolation as "
                             "it is:\n- " + "\n- ".join(bad))
        self.thtr = mf6.get("THTR", m, p).astype(float)[: len(self.nodes)]
        self.started = False
        self.start = None              # UZF's water at the run's start, m3 (a restart's: the saved run's start)
        self.pending: dict | None = None
        self.to_uzf = 0.0
        self.day: dict[str, float] = {}

    # ---------- the checks ----------
    def problems(self, mapped: np.ndarray, chosen: np.ndarray | None) -> list[str]:
        """What stops UZF taking the percolation as it is, each a line (docs/design.md, "The checks at start-up")."""
        mf6, m, p = self.mf6, self.mf6.model, self.package
        bad = []
        flag = lambda v: int(mf6.get_model_units(v, m, p)[0])  # noqa: E731
        if flag("IETFLAG") or flag("IGWETFLAG"):
            bad.append("UZF simulates ET (SIMULATE_ET, UNSAT_ETWC, UNSAT_ETAE, LINEAR_GWET or SQUARE_GWET): SWAT+'s "
                       "plants take the soil's water, so UZF's ET would take it twice; turn it off in the run's copy")
        if flag("ISEEPFLAG"):
            bad.append("UZF simulates groundwater seepage (SIMULATE_GWSEEP): groundwater at the land goes through the "
                       "seepage drains to SWAT+'s channels or up into the soil; UZF's seepage would have nowhere "
                       "stated to go")
        if flag("IMOVER"):
            bad.append("UZF is in the mover (MOVER): its rejected water and seepage would leave the link's budget")
        if flag("IAUXMULTCOL") > 0:
            bad.append("UZF has an auxiliary area multiplier (AUXMULTNAME): the infiltration set would no longer be "
                       "the volume taken")
        if not len(self.land):
            bad.append("UZF has no land cells (LANDFLAG 1): nothing would take the percolation")
            return bad
        land_nodes = self.nodes[self.land]
        if len(np.unique(land_nodes)) != len(land_nodes):
            bad.append(f"{len(land_nodes) - len(np.unique(land_nodes))} nodes have more than one UZF land entry; "
                       "Basin Ledger sets one infiltration per cell")
        area = mf6.get("UZFAREA", m, p).astype(float)[: len(self.nodes)]
        cell = mf6.cell_area[self.nodes]
        if np.any(np.abs(area - cell) > 1e-9 * cell):
            bad.append("UZF's cell areas (UZFAREA) differ from the grid's cells' areas")
        off = np.setdiff1d(land_nodes, mapped)
        if len(off):
            bad.append(f"{len(off)} UZF land cells aren't on the recharge map (first, node {int(off[0])}): Basin "
                       "Ledger sets every land cell's infiltration, and these would get none")
        if chosen is not None:
            extra, missing = np.setdiff1d(land_nodes, chosen), np.setdiff1d(chosen, land_nodes)
            if len(extra) or len(missing):
                parts = []
                if len(missing):
                    parts.append(f"{len(missing)} cells listed have no UZF land entry (first, node {int(missing[0])})")
                if len(extra):
                    parts.append(f"{len(extra)} UZF land cells aren't listed (first, node {int(extra[0])})")
                bad.append("[recharge.uzf] cells and the model's UZF land cells differ: " + "; ".join(parts))
        # storage where the water table can sit: convertible, with SY = thts - thtr (the Dowagiac's one column)
        try:
            iconvert = mf6.get_model_units("ICONVERT", m, "STO").astype(int)
            sy = mf6.get("SY", m, "STO").astype(float)
        except Exception:  # noqa: BLE001 (no storage package: refused as steady by the driver)
            return bad
        thts = mf6.get("THTS", m, p).astype(float)[: len(self.nodes)]
        thtr = mf6.get("THTR", m, p).astype(float)[: len(self.nodes)]
        chained = np.zeros(len(self.nodes), bool)
        chained[self.ivertcon[self.ivertcon > 0] - 1] = True
        conf = np.flatnonzero(iconvert[self.nodes] != 1)
        if len(conf):
            i = int(conf[0])
            what = "chained below another" if chained[i] else ("a land cell" if self.landflag[i] else "a UZF cell")
            bad.append(f"{len(conf)} UZF cells sit where storage is confined (STO ICONVERT 0; first, UZF cell {i + 1} "
                       f"at node {int(self.nodes[i])}, {what}). UZF places the water table by specific yield, so a "
                       "cell over confined storage empties its profile on the first day; make the storage of every "
                       "layer the water table can sit in convertible (ICONVERT 1; ICELLTYPE may stay 0)")
        diff = np.abs(sy[self.nodes] - (thts - thtr))
        far = np.flatnonzero(diff > self.sy_tolerance)
        if len(far):
            i = int(far[np.argmax(diff[far])])
            bad.append(f"{len(far)} UZF cells' specific yield differs from their thts - thtr by more than "
                       f"{self.sy_tolerance:g} (most at UZF cell {i + 1}, node {int(self.nodes[i])}: SY "
                       f"{sy[self.nodes[i]]:g}, thts - thtr {thts[i] - thtr[i]:g}). They are one parameter: UZF "
                       "moves the water table by it, so set SY to thts - thtr ([recharge.uzf] sy_tolerance states "
                       "how far they may differ)")
        return bad

    def summary_cells(self) -> dict[str, int]:
        return {"land": int(len(self.land)), "chained": int(len(self.nodes) - len(self.land)),
                "all": int(len(self.nodes))}

    # ---------- the day ----------
    def sync_water_table(self):
        """UZF's water table from the heads in memory (clipped to each cell, as MODFLOW 6's own ``sethead``), before
        the first day is prepared: starting heads set after initialize would otherwise leave UZF at the IC file's.
        Without such heads it changes nothing."""
        m, p = self.mf6.model, self.package
        h = self.mf6.get_model_units("X", m, "")[self.nodes]
        top = self.mf6.get_model_units("CELTOP", m, p)[: len(self.nodes)]
        bot = self.mf6.get_model_units("CELBOT", m, p)[: len(self.nodes)]
        w = np.minimum(np.where(h > bot, h, bot), top)
        for v in ("WATAB", "WATABOLD"):
            a = self.mf6.get_model_units(v, m, p)
            a[: len(w)] = w
            self.mf6.api.set_value(self.mf6.address(v, m, p), a)

    def before_day(self):
        """After the day is prepared: a restart's waves put back (once), and the run's starting water noted."""
        if self.pending is not None:
            self._set_state(self.pending)
            self.pending = None
        if not self.started:
            self.started = True
            now = self.in_storage(old=True)
            if self.start is None:
                self.start = now
            self.first = now

    def set_infiltration(self, rate: np.ndarray) -> float:
        """The day's infiltration (m d-1 per node; only land cells' are read) set on the land entries' FINF. Returns
        the volume set, m3 (rate x the cell's area)."""
        self._finf_buf[:] = 0.0
        self._finf_buf[self.land] = rate[self.nodes[self.land]]
        vals = self._finf_buf / self._factor if self._factor != 1.0 else self._finf_buf
        cur = self.mf6.api.get_value(self._finf)
        cur[: len(vals)] = vals
        self.mf6.api.set_value(self._finf, cur)
        self.to_uzf = float(np.sum(rate[self.nodes[self.land]] * self.mf6.cell_area[self.nodes[self.land]]))
        return self.to_uzf

    def _sum(self, var: str) -> float:
        return float(np.sum(self.mf6.get(var, self.mf6.model, self.package).astype(float)[: len(self.nodes)]))

    def to_water_table(self) -> float:
        """UZF's flow into the groundwater on the day solved, m3 (its SIMVALS: UZF-GWRCH, with seepage and ET off)."""
        return float(self.mf6.simvals(self.package).sum())

    def after_solve(self) -> dict[str, float]:
        """The day's UZF accounts, m3: applied, to the water table, storage change, rejected, the residual, the bound
        it is held to and its share, and the water in UZF at the day's end (a state)."""
        applied = self._sum("APPLIEDINF")
        to_wt = self.to_water_table()
        sto = self._sum("QSTO")
        rej = self._sum("REJINF")
        held = self.in_storage()
        # what the residual is measured against: the day's gross flow, or the water UZF holds, whose averaged
        # storage term is where a dry day's residual comes from
        scale = max(applied + abs(to_wt) + abs(sto) + abs(rej), abs(held), CLOSURE_FLOOR)
        res = applied - to_wt - sto - rej
        self.day = {"applied": applied, "to_water_table": to_wt, "storage_change": sto, "rejected": rej,
                    "residual": res, "closure_bound": self.closure_rtol * scale, "closure_share": res / scale,
                    "in_storage": held}
        return self.day

    def in_storage(self, old: bool = False) -> float:
        """UZF's water above residual content, m3 (``water``, summed)."""
        return float(np.sum(self.water(old)))

    def water(self, old: bool = False) -> np.ndarray:
        """UZF's water above residual content per cell, m3: its unsaturated thickness (its top less the water table,
        no less than its bottom) x (water content - thtr) x its area, as UZF's storage term reckons it. ``old``: at
        the start of the day prepared (WATABOLD, and the water content the day starts from)."""
        m, p, n = self.mf6.model, self.package, len(self.nodes)
        top = self.mf6.get("CELTOP", m, p)[:n]
        bot = self.mf6.get("CELBOT", m, p)[:n]
        w = self.mf6.get("WATABOLD" if old else "WATAB", m, p)[:n]
        wc = self.mf6.get_model_units("WCNEW", m, p)[:n]
        area = self.mf6.get("UZFAREA", m, p)[:n]
        thick = np.clip(top - np.maximum(bot, w), 0.0, None)
        return thick * (wc - self.thtr) * area

    # ---------- state ----------
    def state(self) -> dict[str, np.ndarray]:
        """UZF's state as MODFLOW 6 holds it (model units), the wave arrays cut to the most waves any cell holds."""
        m, p = self.mf6.model, self.package
        raw = {v: np.array(self.mf6.get_model_units(v, m, p)) for v in STATE}
        k = max(int(raw["NWAVST"].max()), 1)
        out = {v: (raw[v][:, :k].copy() if v in WAVES else raw[v].copy()) for v in STATE}
        out["start_m3"] = np.array([np.nan if self.start is None else self.start])
        return out

    def restore(self, saved: dict[str, np.ndarray]):
        """A saved state, put back after the first day is prepared (``before_day``): checked against the model now."""
        m, p = self.mf6.model, self.package
        missing = [v for v in STATE if v not in saved]
        if missing:
            raise ValueError(f"[recharge.uzf]: the saved UZF state lacks {missing}")
        for v in STATE:
            cur = self.mf6.get_model_units(v, m, p)
            s = np.asarray(saved[v])
            if v in WAVES:
                if s.ndim != 2 or s.shape[0] != cur.shape[0] or s.shape[1] > cur.shape[1]:
                    raise ValueError(f"[recharge.uzf]: the saved UZF {v} is {s.shape}; the model's is {cur.shape} "
                                     "(its cells, and no more waves than NWAVESETS x NTRAILWAVES)")
            elif s.shape != cur.shape:
                raise ValueError(f"[recharge.uzf]: the saved UZF {v} is {s.shape}; the model's is {cur.shape}")
        start = float(np.asarray(saved.get("start_m3", [np.nan]))[0])
        self.start = None if np.isnan(start) else start
        self.pending = {v: np.asarray(saved[v]) for v in STATE}

    def _set_state(self, saved: dict[str, np.ndarray]):
        m, p = self.mf6.model, self.package
        for v in STATE:
            cur = np.array(self.mf6.get_model_units(v, m, p))
            s = saved[v]
            if v in WAVES:
                cur[:, : s.shape[1]] = s
            else:
                cur[...] = s
            self.mf6.api.set_value(self.mf6.address(v, m, p), cur)


def save(folder: Path, link: UzfLink):
    np.savez(Path(folder) / "uzf.npz", **link.state())


def load(folder: Path) -> dict[str, np.ndarray] | None:
    f = Path(folder) / "uzf.npz"
    if not f.exists():
        return None
    with np.load(f) as z:
        return {k: z[k] for k in z.files}

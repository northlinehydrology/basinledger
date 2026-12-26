"""A capture map: for candidate well cells on a steady groundwater model, the share of a well's water taken from each
stream reach (docs/design.md, "Placing campuses", Capture map; Leake and others 2010, Barlow and Leake 2012).

For each cell, one well pumping ``rate`` (m3 d-1) is added to a copy of the steady model, the model solved, and each
head-dependent boundary's flow compared with the run without the well. At steady state everything a well pumps is
taken from those boundaries (no storage), so the shares sum to 1 less the solver's closure:

- a stream package's (RIV, DRN, SFR, GHB) entries are grouped by the channel the exchange map gives their cell
  (``reaches``: a CSV of object, layer, row, col or icell2d), else by package: the share is the increase of the flow
  into the aquifer (or the decrease out of it) over the rate;
- every other package (CHD, EVT, a lake's) is one source each, by package name.

Each solve runs in a process of its own (libmf6 holds one model a process), ``workers`` at once at the given
niceness. A boundary that turns on or off (a drain going dry, a river losing to a dropped water table) makes the
model nonlinear, so a share is for this rate; a smaller rate gives the marginal map (Leake's unit well).
"""

from __future__ import annotations

import csv
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .folders import MF6, fresh

STREAMS = ("riv", "drn", "sfr", "ghb")
OTHERS = ("chd", "evt", "lak", "maw", "uzf")  # specified fluxes (RCH, WEL) don't answer a well


@dataclass
class CaptureResult:
    cells: list[tuple[int, ...]]
    rate: float
    shares: list[dict[str, float]]   # per cell: source -> share of the rate (positive: taken from it)
    closure: list[float]             # per cell: 1 - sum of the shares


def _packages(ws: Path, model: str) -> list[tuple[str, str]]:
    """(type, name) of the model's packages, from its name file."""
    sim = (ws / "mfsim.nam").read_text().splitlines()
    nam = None
    inside = False
    for ln in sim:
        w = ln.split()
        if not w or w[0].startswith("#"):
            continue
        if w[0].upper() == "BEGIN" and w[1].upper() == "MODELS":
            inside = True
        elif w[0].upper() == "END":
            inside = False
        elif inside and len(w) >= 3 and w[2].lower() == model.lower():
            nam = ws / w[1]
    if nam is None:
        raise ValueError(f"{ws}: no model {model!r} in mfsim.nam")
    out, inside, counts = [], False, {}
    for ln in nam.read_text().splitlines():
        w = ln.split()
        if not w or w[0].startswith("#"):
            continue
        if w[0].upper() == "BEGIN" and w[1].upper() == "PACKAGES":
            inside = True
        elif w[0].upper() == "END":
            inside = False
        elif inside:
            ftype = w[0].lower().rstrip("6")
            counts[ftype] = counts.get(ftype, 0) + 1
            name = w[2] if len(w) >= 3 else f"{ftype}_{counts[ftype]}" if counts[ftype] > 1 else ftype
            out.append((ftype, name.lower()))
    return out, nam


def _add_well(ws: Path, nam: Path, cell: tuple[int, ...], rate: float):
    """The capture well's package in a workspace copy: its file, and its line in the model's name file (once)."""
    (ws / "capture.wel").write_text(
        "BEGIN options\nEND options\n\nBEGIN dimensions\n  MAXBOUND 1\nEND dimensions\n\n"
        f"BEGIN period 1\n  {' '.join(str(c + 1) for c in cell)} {-rate!r}\nEND period 1\n")
    text = nam.read_text()
    if "capture.wel" not in text:
        lines = text.splitlines()
        k = next(i for i, ln in enumerate(lines) if ln.split()[:2] and ln.split()[0].upper() == "END"
                 and ln.split()[1].upper() == "PACKAGES")
        lines.insert(k, "  WEL6  capture.wel  capture_well")
        nam.write_text("\n".join(lines) + "\n")


def _solve(ws: str, model: str, nice: int) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """One steady solve in this process: each package's entries' nodes (1-based reduced) and flows (positive into the
    aquifer, model units)."""
    if nice and hasattr(os, "nice"):
        os.nice(nice)
    from .coupling.modflow6 import Modflow6
    m = Modflow6(ws, model)
    try:
        end = m.api.get_end_time()
        while m.api.get_current_time() < end:
            m.api.update()
        pk, _ = _packages(Path(ws), model)
        out = {}
        for ftype, name in pk:
            if ftype not in STREAMS + OTHERS or name == "capture_well":
                continue
            try:
                n = m.nbound(name)
                q = m.get("SIMVALS", m.model, name.upper())[:n].astype(float)
                nodes = m.get("NODELIST", m.model, name.upper())[:n].astype(int)
            except Exception:  # a package with no entries in the period, or none readable
                continue
            out[f"{ftype}:{name}"] = (nodes, q)
        return out
    finally:
        m.finalize()


def _reach_names(ws: Path, model: str, reaches: Path | None) -> dict[int, str]:
    """1-based reduced node -> channel, from the exchange map."""
    if reaches is None:
        return {}
    from .coupling.modflow6 import Modflow6
    m = Modflow6(ws, model)
    try:
        out = {}
        with open(reaches, newline="") as f:
            for r in csv.DictReader(f):
                cell = ((int(r["layer"]), int(r["row"]), int(r["col"])) if (r.get("row") or "").strip()
                        else (int(r["layer"]), int(r["icell2d"])))
                out[m.node(*cell) + 1] = r["object"]
        return out
    finally:
        m.finalize()


def _job(args):
    ws, model, nice = args
    return _solve(ws, model, nice)


def capture_map(workspace: str | Path, cells: list[tuple[int, ...]], rate: float, model: str = "gwf",
                reaches: str | Path | None = None, workers: int = 1, nice: int = 10,
                scratch: str | Path | None = None) -> CaptureResult:
    """The capture map (see the module) for ``cells`` (0-based (layer, row, col) or (layer, icell2d)) on the steady
    model in ``workspace``, each well pumping ``rate`` (model units: L3 T-1). ``reaches``: the exchange map, to group
    stream entries by channel. Returns each cell's shares by source."""
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor
    workspace = Path(workspace).resolve()
    _, nam0 = _packages(workspace, model)
    ours = scratch is None      # a scratch folder given is kept, and only the runs in it are removed
    scratch = Path(scratch or tempfile.mkdtemp(prefix="basinledger-capture-"))
    runs = []
    for i, cell in enumerate([None, *cells]):
        ws = scratch / f"run{i:05d}"
        fresh(ws, MF6, {"the model": workspace})
        shutil.copytree(workspace, ws, ignore=shutil.ignore_patterns("*.cbc", "*.hds", "*.lst", "*.bud"),
                        dirs_exist_ok=True)
        if cell is not None:
            _add_well(ws, ws / nam0.name, tuple(int(c) for c in cell), float(rate))
        runs.append(str(ws))
    ctx = mp.get_context("spawn")
    with ProcessPoolExecutor(max_workers=max(1, workers), mp_context=ctx, max_tasks_per_child=1) as pool:
        flows = list(pool.map(_job, [(ws, model, nice) for ws in runs]))
    names = _reach_names(Path(runs[0]), model, Path(reaches) if reaches else None)
    base = flows[0]
    shares, closure = [], []
    for f in flows[1:]:
        s: dict[str, float] = {}
        for key, (nodes, q) in f.items():
            b_nodes, b_q = base.get(key, (nodes, np.zeros_like(q)))
            if len(b_nodes) != len(nodes) or not np.array_equal(b_nodes, nodes):
                raise RuntimeError(f"{key}: its entries changed between the runs")
            d = (q - b_q) / rate   # more into the aquifer (or less out of it): water taken from that source
            ftype = key.split(":")[0]
            if ftype in STREAMS and names:
                for node, x in zip(nodes, d):
                    src = names.get(int(node), key)
                    s[src] = s.get(src, 0.0) + float(x)
            else:
                s[key] = s.get(key, 0.0) + float(d.sum())
        shares.append(s)
        closure.append(1.0 - sum(s.values()))
    for ws in [scratch] if ours else runs:
        shutil.rmtree(ws, ignore_errors=True)
    return CaptureResult([tuple(c) for c in cells], float(rate), shares, closure)


def write(result: CaptureResult, path: str | Path, min_share: float = 1e-4) -> Path:
    """The map as a CSV: the well's cell, each source with a share of at least ``min_share``, and the closure."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    width = len(result.cells[0]) if result.cells else 3
    cols = ["layer", "row", "col"] if width == 3 else ["layer", "icell2d"]
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow([*cols, "source", "share"])
        for cell, s, cl in zip(result.cells, result.shares, result.closure):
            for src, x in sorted(s.items(), key=lambda kv: -kv[1]):
                if abs(x) >= min_share:
                    w.writerow([*cell, src, f"{x:.6f}"])
            w.writerow([*cell, "closure", f"{cl:.2e}"])
    return path

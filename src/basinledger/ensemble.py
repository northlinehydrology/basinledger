"""Scenarios across a calibration's ensemble, as paired differences (design.md, "Scenarios across an ensemble").

Every realization (a parameter set, e.g. a PEST++ IES iteration's ``<case>.<i>.par.csv``) runs its own warm-up and
then every case from it (``scenarios.warm_up``, ``scenarios.run_case``), and each case's metrics are taken less the
base case's of the same realization. The change is paired: errors the two runs share (the forcing, the structure,
most of the parameters' error) mostly cancel in it, so the change is far better constrained than the flow itself.
The summary gives each change's median and 5-95% range across the ensemble, the share of realizations agreeing in
its sign, and beside it the spread of the base case's metric itself.

What it doesn't cover: the structure and the forcing, which every realization shares, and an ensemble that has
converged, which understates the spread (``calibration.diagnose`` says whether it collapsed).

    records = run_ensemble(cfg, members, cases, warm_days, metrics, folder, workers=4)
    summary = paired_summary(records)

``members``: name -> parameters (``calibration.Parameter``), e.g. ``members_from_ensemble``; ``cases``: name ->
``Case`` (with users or not, and a change to the config), the base case first; ``metrics(case, run_folder)``: a
module-level function returning a dict of numbers from a finished case's outputs (``run_folder/outputs``). Each
realization's record is written as ``<folder>/<member>.json`` as it finishes, and a record already there is read
instead of run again, so a stopped run carries on. Run folders are deleted once their metrics are taken (``keep``
keeps them).
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from . import config as C
from .calibration import Parameter, read_ensemble, read_parameters


@dataclass
class Case:
    users: bool = True
    change: Callable[[C.ExampleConfig], None] | None = None


def members_from_ensemble(ensemble: Path, parameters: Path, names: list[str] | None = None
                          ) -> dict[str, list[Parameter]]:
    """Each realization of a PEST++ parameter ensemble (``ensemble``) as a parameter set: the calibration's table
    (``parameters``) with the realization's values (by PEST++'s lower-case names; bounds as in the table, values a
    hair past them put back on them). ``names``: only these realizations."""
    from .calibration import on_bounds
    ens = read_ensemble(ensemble)
    table = read_parameters(parameters)
    out = {}
    for r in ens.realizations:
        if names is not None and r not in names:
            continue
        row = ens.row(r)
        vals = on_bounds({p.name: row[p.name.lower()] for p in table if p.name.lower() in row},
                         {p.name: (p.lower, p.upper) for p in table})
        out[r] = [Parameter(p.name, p.model, p.target, vals.get(p.name, p.value), p.lower, p.upper, p.transform)
                  for p in table]
    if names is not None and set(names) - set(out):
        raise KeyError(f"{ensemble}: no realizations {sorted(set(names) - set(out))}")
    return out


def run_member(args) -> dict:
    """One realization: its warm-up, each case from it, each case's metrics; the run folders then deleted."""
    cfg, name, params, cases, warm_days, metrics, folder, keep, prepare, wrap_surface = args
    from .scenarios import run_case, warm_up
    folder = Path(folder)
    rec_path = folder / f"{name}.json"
    if rec_path.exists():
        return json.loads(rec_path.read_text())
    import copy
    c = copy.deepcopy(cfg)
    c.run_folder = folder / f"r{name}"
    state = warm_up(c, warm_days, run="warmup", prepare=prepare, wrap_surface=wrap_surface, parameters=params)
    rec = {"member": str(name), "cases": {}}
    for case, how in cases.items():
        b = run_case(c, state, case, users=how.users, change=how.change, prepare=prepare, wrap_surface=wrap_surface,
                     parameters=params)
        run_folder = b.folder
        b.finalize()
        rec["cases"][case] = {k: float(v) for k, v in metrics(case, run_folder).items()}
    rec_path.write_text(json.dumps(rec, indent=1))
    if not keep:
        shutil.rmtree(c.run_folder, ignore_errors=True)
    return rec


def run_ensemble(cfg: C.ExampleConfig, members: dict[str, list[Parameter]], cases: dict[str, Case], warm_days: int,
                 metrics: Callable[[str, Path], dict[str, float]], folder: str | Path, workers: int = 1,
                 keep: bool = False, prepare=None, wrap_surface=None) -> list[dict]:
    """Every member's warm-up and cases (module docstring), ``workers`` at a time, each in its own process (libmf6
    lives in the process that runs it). Returns the members' records, in ``members``' order."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if not cases:
        raise ValueError("run_ensemble: no cases")
    jobs = [(cfg, n, p, cases, warm_days, metrics, folder, keep, prepare, wrap_surface) for n, p in members.items()]
    if workers <= 1:
        return [run_member(j) for j in jobs]
    import multiprocessing as mp
    with mp.get_context("spawn").Pool(workers) as pool:
        recs = {r["member"]: r for r in pool.imap_unordered(run_member, jobs)}
    return [recs[str(n)] for n in members]


def _spread(v) -> dict[str, float]:
    v = np.asarray(v, float)
    return {"median": float(np.median(v)), "p5": float(np.percentile(v, 5)), "p95": float(np.percentile(v, 95)),
            "min": float(v.min()), "max": float(v.max())}


def paired_summary(records: list[dict], base: str | None = None) -> dict:
    """For each case beside ``base`` (default: the records' first case) and each metric: the paired change (case less
    base, realization by realization) across the ensemble (median, 5th and 95th percentiles, min and max), the share
    of realizations whose change has the median's sign, and the base metric's own spread beside it."""
    if not records:
        raise ValueError("paired_summary: no records")
    base = base or next(iter(records[0]["cases"]))
    cases = [c for c in records[0]["cases"] if c != base]
    out = {"members": len(records), "base": base, "base_metrics": {}, "cases": {}}
    for m in records[0]["cases"][base]:
        out["base_metrics"][m] = _spread([r["cases"][base][m] for r in records])
    for c in cases:
        out["cases"][c] = {}
        for m in records[0]["cases"][c]:
            if m not in records[0]["cases"][base]:
                continue
            d = np.array([r["cases"][c][m] - r["cases"][base][m] for r in records])
            med = np.median(d)
            out["cases"][c][m] = {"change": _spread(d),
                                  "same_sign_share": float(np.mean(np.sign(d) == np.sign(med)))}
    return out

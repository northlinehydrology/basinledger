"""The command line.

    python -m basinledger run basin.toml [--run NAME] [--days N] [--baseline] [--out DIR]
                                         [--save-at DAY --save DIR] [--restart DIR]
    python -m basinledger status basin.toml
    python -m basinledger check basin.toml [--baseline]
    python -m basinledger forward basin.toml parameters.csv observations.csv simulated.csv [--run-folder DIR]
    python -m basinledger diagnose MASTER CASE parameters.csv [--json OUT]
    python -m basinledger compare OLD_RUN NEW_RUN [--json OUT]

``run`` steps the example's models through its period (or ``--days``), checking the ledger every day, and writes
ledger.csv, series.csv and summary.json to the run's outputs folder. ``--baseline`` runs it without its water users.
``--save-at`` stops after that day and saves the state to ``--save``; ``--restart`` carries on from a saved state.
``status`` prints whether the example is calibrated or a screening run. ``check`` starts the example's models without
running a day, prints MODFLOW 6's units and the factors that convert them at every link, lists MODFLOW 6's packages
with what Basin Ledger takes over in each and what it leaves as the model's (coupling/existing.py), and lists every
problem its start-up finds (``Basin.check``); it exits with 1 if there are any. ``forward`` is the forward model PEST++
runs (calibration.py): the parameter set applied, the example run, and its value at each observation written;
``--run-folder`` puts the run's files there instead of the example's run folder. ``diagnose`` reads each iteration's
parameter ensemble a PEST++ IES run (control file ``CASE.pst``) wrote in ``MASTER``, against the parameter table it
was set up with, and names the parameters pinned at a bound and the spreads that collapsed (calibration.diagnose);
it exits with 1 if the last iteration has any. ``compare`` says whether two runs' ``series.csv`` and ``ledger.csv``
are the same to the bit (reproduce.py), e.g. a study's run before and after a new version of the tools; it exits with
1 if they aren't.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import config as C
from .driver import Basin


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="basinledger", description="Basin Ledger: coupled basin water accounting.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run an example")
    r.add_argument("config")
    r.add_argument("--run", default=None, help="run name (default: base, or baseline with --baseline)")
    r.add_argument("--days", type=int, default=None)
    r.add_argument("--baseline", action="store_true", help="without the example's water users")
    r.add_argument("--out", default=None, help="outputs folder (default: <run folder>/outputs)")
    r.add_argument("--save-at", type=int, default=None, help="stop after this many days and save the state")
    r.add_argument("--save", default=None, help="folder for the saved state")
    r.add_argument("--restart", default=None, help="carry on from a saved state")
    s = sub.add_parser("status", help="calibrated or screening run")
    s.add_argument("config")
    k = sub.add_parser("check", help="every problem the start-up finds, without running a day")
    k.add_argument("config")
    k.add_argument("--baseline", action="store_true", help="without the example's water users")
    f = sub.add_parser("forward", help="the forward model for PEST++")
    for name in ("config", "parameters", "observations", "out"):
        f.add_argument(name)
    f.add_argument("--run-folder", default=None, help="where the run's files go (default: the example's)")
    g = sub.add_parser("diagnose", help="a PEST++ IES run's ensembles: parameters pinned at bounds, collapsed spreads")
    g.add_argument("master")
    g.add_argument("case")
    g.add_argument("parameters")
    g.add_argument("--json", default=None, help="write the whole diagnosis here")
    q = sub.add_parser("compare", help="two runs' outputs, bit for bit")
    q.add_argument("old")
    q.add_argument("new")
    q.add_argument("--json", default=None, help="write the comparison here")
    a = ap.parse_args(argv)

    if a.cmd == "compare":
        from .reproduce import main as compare
        return compare(a.old, a.new, a.json)

    if a.cmd == "diagnose":
        from .calibration import diagnose, diagnosis_lines, read_parameters
        d = diagnose(a.master, a.case, read_parameters(a.parameters))
        for ln in diagnosis_lines(d):
            print(ln)
        if a.json:
            from pathlib import Path
            Path(a.json).write_text(json.dumps(d, indent=1))
        last = d["iterations"][max(d["iterations"])]
        return 1 if last["pinned"] or last["collapsed"] else 0

    if a.cmd == "check":
        cfg = C.load(a.config)
        takeover, units = [], []
        problems, notes = Basin.check(cfg, users=not a.baseline, takeover=takeover, units=units)
        for u in units:
            print(f"MODFLOW 6's units: {u}")
            notes = [n for n in notes if u not in n]
        if takeover:
            from .coupling.existing import table
            print("MODFLOW 6's packages:")
            print("  " + table(takeover).replace("\n", "\n  "))
        for n in notes:
            print(f"note: {n}")
        if problems:
            print(f"{cfg.name}: {len(problems)} problem{'s' if len(problems) > 1 else ''}")
            for x in problems:
                print("- " + x.replace("\n", "\n  "))
            return 1
        print(f"{cfg.name}: no problems found")
        return 0

    if a.cmd == "forward":
        from .calibration import run_forward_model
        run_forward_model(a.config, a.parameters, a.observations, a.out, run_folder=a.run_folder)
        return 0

    if a.cmd == "status":
        cfg = C.load(a.config)
        print(f"{cfg.name}: {cfg.calibration_status}")
        return 0

    if (a.save_at is None) != (a.save is None):
        ap.error("--save-at and --save go together")
    run = a.run or ("baseline" if a.baseline else "base")
    b = Basin.from_config(a.config, run=run, users=not a.baseline, days=a.days, restart=a.restart)
    try:
        if a.save_at is not None:
            b.run(a.save_at - b.day)
            b.save(a.save)
        else:
            b.run()
        out = b.write_outputs(a.out)
    finally:
        b.finalize()
    summary = json.loads((out / "summary.json").read_text())
    print(f"{summary['example']} ({summary['status']}): {summary['days']} days, ledger closed every day")
    print(f"outputs: {out}")
    if summary["status_note"]:
        print("note: " + summary["status_note"])
    return 0


if __name__ == "__main__":
    sys.exit(main())

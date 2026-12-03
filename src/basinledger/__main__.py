"""The command line.

    python -m basinledger run basin.toml [--run NAME] [--days N] [--baseline] [--out DIR]
                                         [--save-at DAY --save DIR] [--restart DIR] [--replay RECORD]
    python -m basinledger status basin.toml
    python -m basinledger check basin.toml [--baseline]
    python -m basinledger forward basin.toml parameters.csv observations.csv simulated.csv [--run-folder DIR]
                                                                                          [--replay RECORD]
    python -m basinledger scenarios set.toml [--workers N] [--cases A,B] [--fresh] [--tables]
    python -m basinledger increments PROJECT AREA=CHANNEL [AREA=CHANNEL ...] --out areas.csv

``run`` steps the example's models through its period (or ``--days``), checking the ledger every day, and writes
ledger.csv, series.csv and summary.json to the run's outputs folder. ``--baseline`` runs it without its water users.
``--save-at`` stops after that day and saves the state to ``--save``; ``--restart`` carries on from a saved state.
``status`` prints whether the example is calibrated or a screening run. ``check`` starts the example's models without
running a day, prints MODFLOW 6's units and the factors that convert them at every link, lists MODFLOW 6's packages
with what Basin Ledger takes over in each and what it leaves as the model's (coupling/existing.py), and lists every
problem its start-up finds (``Basin.check``); it exits with 1 if there are any. ``forward`` is the forward model PEST++
runs (calibration.py): the parameter set applied, the example run, and its value at each observation written;
``--run-folder`` puts the run's files there instead of the example's run folder. ``--replay`` (``run`` and
``forward``) runs only the salt, from a record of the flow made by a run with ``[replay] record`` (replay.py); the
parameters may then be salt's only, and anything that would change the flow is refused. ``scenarios`` runs a set of
scenarios of water users (scenarios.py): the warm-up once, then the baseline, each scenario and each combination in
parallel processes, skipping what is done and resuming what was stopped, and writes the tables comparing them
(attribution.py); ``--tables`` only writes the tables from the cases already run. ``increments`` writes a file of
channel areas for ``[budget] areas`` (budget.py): for each gage, named by its area and the SWAT+ channel it is at the
outlet of, the channels and reservoirs upstream of it in the SWAT+ project, less those upstream of the gages above it.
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
    r.add_argument("--replay", default=None, help="run only the salt, from this record of the flow (replay.py)")
    s = sub.add_parser("status", help="calibrated or screening run")
    s.add_argument("config")
    k = sub.add_parser("check", help="every problem the start-up finds, without running a day")
    k.add_argument("config")
    k.add_argument("--baseline", action="store_true", help="without the example's water users")
    f = sub.add_parser("forward", help="the forward model for PEST++")
    for name in ("config", "parameters", "observations", "out"):
        f.add_argument(name)
    f.add_argument("--run-folder", default=None, help="where the run's files go (default: the example's)")
    f.add_argument("--replay", default=None, help="run only the salt, from this record of the flow (replay.py)")
    sc = sub.add_parser("scenarios", help="a set of scenarios of water users, run and compared")
    sc.add_argument("set")
    sc.add_argument("--workers", type=int, default=None, help="cases at once (default: the set's [run] workers)")
    sc.add_argument("--cases", default=None, help="only these cases, comma-separated")
    sc.add_argument("--fresh", action="store_true", help="run everything again")
    sc.add_argument("--tables", action="store_true", help="only write the tables from the cases already run")
    inc = sub.add_parser("increments", help="channel areas between gages, for [budget] areas")
    inc.add_argument("project", help="the SWAT+ project (its TxtInOut folder)")
    inc.add_argument("gages", nargs="+", help="AREA=CHANNEL: an area's name and the channel its gage is at")
    inc.add_argument("--out", required=True, help="the CSV to write (area, channel)")
    bl = sub.add_parser("block", help="a block of a finished run's cells, for Basinworks' block cutaway")
    bl.add_argument("spec", help="the block spec (TOML): the run, its config, the box and the study's words (block.py)")
    a = ap.parse_args(argv)

    if a.cmd == "block":
        from .block import extract, load_spec
        out = extract(load_spec(a.spec))
        print(f"block: {out}")
        return 0

    if a.cmd == "increments":
        from .budget import gage_increments, write_channel_areas
        gages = {}
        for g in a.gages:
            name, sep, channel = g.partition("=")
            if not sep or not name or not channel:
                ap.error(f"increments: {g!r} isn't AREA=CHANNEL")
            gages[name] = channel
        areas = gage_increments(a.project, gages)
        out = write_channel_areas(a.out, areas)
        for name, bodies in areas.items():
            print(f"{name}: {len(bodies)} channels and reservoirs")
        print(f"areas: {out}")
        return 0

    if a.cmd == "scenarios":
        from . import scenarios as SC
        if a.tables:
            from .attribution import write_tables
            out = write_tables(SC.load_set(a.set))
        else:
            out = SC.run_set(a.set, workers=a.workers, cases=a.cases.split(",") if a.cases else None, fresh=a.fresh)
        print(f"tables: {out}")
        return 0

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
        run_forward_model(a.config, a.parameters, a.observations, a.out, run_folder=a.run_folder, replay=a.replay)
        return 0

    if a.cmd == "status":
        cfg = C.load(a.config)
        print(f"{cfg.name}: {cfg.calibration_status}")
        return 0

    if (a.save_at is None) != (a.save is None):
        ap.error("--save-at and --save go together")
    if a.replay:
        b = Basin(C.load(a.config), run=a.run or "replay", users=False if a.baseline else None, days=a.days,
                  restart=a.restart, replay=a.replay)
    else:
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

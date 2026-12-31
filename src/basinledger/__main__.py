"""The command line.

    python -m basinledger run basin.toml [--run NAME] [--days N] [--baseline] [--out DIR]
                                         [--save-at DAY --save DIR] [--restart DIR] [--replay RECORD]
    python -m basinledger status basin.toml
    python -m basinledger check basin.toml [--baseline]
    python -m basinledger forward basin.toml parameters.csv observations.csv simulated.csv [--run-folder DIR]
                                                                                          [--replay RECORD]
    python -m basinledger scenarios set.toml [--workers N] [--cases A,B] [--fresh] [--tables]
    python -m basinledger increments PROJECT AREA=CHANNEL [AREA=CHANNEL ...] --out areas.csv
    python -m basinledger diagnose MASTER CASE parameters.csv [--json OUT]
    python -m basinledger compare OLD_RUN NEW_RUN [--json OUT]
    python -m basinledger check-cpp basin.toml --swatplus LIBRARY [--days N] [--restart DIR] [--out DIR]
    python -m basinledger mf6-alone RECORD [--days N] [--start DAY] [--weekly] [--edit MODULE:FUNCTION] [--out DIR]
                                           [--check [--tolerance X]]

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
``diagnose`` reads each iteration's parameter ensemble a PEST++ IES run (control file ``CASE.pst``) wrote in
``MASTER``, against the parameter table it was set up with, and names the parameters pinned at a bound and the
spreads that collapsed (calibration.diagnose); it exits with 1 if the last iteration has any. ``compare`` says
whether two runs' ``series.csv`` and ``ledger.csv`` are the same to the bit (reproduce.py), e.g. a study's run
before and after a new version of the tools; it exits with 1 if they aren't. ``check-cpp`` runs a config with SWAT+
through swatplus-bmi's Python wrapper and again through its C++ library, and compares the two to the bit, SWAT+'s own
files included (cppbmi.py); it exits with 1 if anything differs. ``mf6-alone`` runs MODFLOW 6 alone on
a record of a coupled run's daily inputs (``[modflow6_record]``, mf6_record.py), after ``--edit``'s function has
changed the workspace's files; ``--weekly`` takes the surrogate's 7-day steps; ``--check`` compares the replay's
budget, observations and end heads with the coupled run's and exits with 1 if any differs by more than
``--tolerance``.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import config as C
from .driver import Basin
from .ledger import LinkNotClosed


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
    r.add_argument("--restart-parameters", choices=("saved", "own"), default="saved",
                   help="with --restart: SWAT+ and HEC-HMS with the saved run's parameters (default) or this run's own")
    r.add_argument("--replay", default=None, help="run only the salt, from this record of the flow (replay.py)")
    s = sub.add_parser("status", help="calibrated or screening run")
    s.add_argument("config")
    k = sub.add_parser("check", help="every problem the start-up finds, without running a day")
    k.add_argument("config")
    k.add_argument("--baseline", action="store_true", help="without the example's water users")
    for name, what in (("links", "a run's composition: which model does which job, and every link between them"),
                       ("offers", "what each model in a run offers to link, and what is linked there")):
        o = sub.add_parser(name, help=what + " (no model is started)")
        o.add_argument("config")
        o.add_argument("--json", default=None, help="write the whole composition here: parts, ports, links, rules")
    e = sub.add_parser("export", help="a run as one file someone else can open and run")
    e.add_argument("config")
    e.add_argument("--out", default=None, help="the file (default: beside the config, ending .bl)")
    e.add_argument("--proof-days", type=int, default=10,
                   help="days the copy is run and compared with the original before it is written (0: none)")
    e.add_argument("--list", action="store_true", help="what the file would hold; writes and runs nothing")
    op = sub.add_parser("open", help="a shared run unpacked and checked; runs nothing")
    op.add_argument("archive")
    op.add_argument("into", nargs="?", default=None, help="a new folder (default: the file's name, here)")
    op.add_argument("--with-code", action="store_true", help="also unpack the run's own Python code, once you trust it")
    ve = sub.add_parser("verify", help="a shared run's first days, run here against the ones it came with")
    ve.add_argument("folder")
    we = sub.add_parser("weather", help="where a run's weather comes from, or the run moved to other weather")
    we.add_argument("config")
    we.add_argument("--use", default=None, help="a folder of new weather, for every model in the run")
    we.add_argument("--out", default=None,
                    help="with --use: the new config, beside the old one (default: say what the weather would be)")
    for q in (e, op, ve, we):
        q.add_argument("--json", default=None, help="also write the answer here, or {\"error\": ...} when refused")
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
    pl = sub.add_parser("place", help="water users from a table (CSV or GeoJSON) placed as a set of scenarios")
    pl.add_argument("table", help="the records: a CSV or GeoJSON (placement.record has the columns)")
    pl.add_argument("--example", required=True, help="the example the scenarios add to")
    pl.add_argument("--out", required=True, help="the set's TOML file to write")
    pl.add_argument("--name", default=None, help="the set's name (default: the out file's stem)")
    pl.add_argument("--workspace", default=None, help="a built MODFLOW 6 model of the example (default: its own)")
    pl.add_argument("--crs", default=None, help="the grid's world CRS, e.g. EPSG:5070")
    pl.add_argument("--hru-map", default=None, help="HRU-to-cell map, where the example's recharge isn't by HRU")
    pl.add_argument("--by", default="record", choices=["record", "group", "all"], help="one scenario per ...")
    pl.add_argument("--component", default=None, help="the users' component, where a row gives none")
    pl.add_argument("--config", default=None, help="the users' component config file, where a row gives none")
    pl.add_argument("--rules", default=None, help="a TOML of placement rules: [options], [user], component, config")
    pl.add_argument("--warm-up-days", type=int, default=None)
    pl.add_argument("--days", type=int, default=None, help="the run's days in all, warm-up included")
    pl.add_argument("--land", default=None, help="a TOML of the land template's settings (land.SiteDesign), for "
                    "records that change their land")
    pl.add_argument("--strict", action="store_true", help="fail if any record is refused")
    cap = sub.add_parser("capture", help="a capture map: each candidate well's water by stream reach, steady model")
    cap.add_argument("workspace", help="the steady MODFLOW 6 model's folder")
    cap.add_argument("cells", help="a CSV of candidate cells (layer, row, col or layer, icell2d; 0-based)")
    cap.add_argument("--rate", type=float, required=True, help="each well's rate, the model's units (L3/T)")
    cap.add_argument("--model", default="gwf")
    cap.add_argument("--reaches", default=None, help="the exchange map (object, layer, row, col) for channels")
    cap.add_argument("--workers", type=int, default=1)
    cap.add_argument("--out", required=True)
    inc = sub.add_parser("increments", help="channel areas between gages, for [budget] areas")
    inc.add_argument("project", help="the SWAT+ project (its TxtInOut folder)")
    inc.add_argument("gages", nargs="+", help="AREA=CHANNEL: an area's name and the channel its gage is at")
    inc.add_argument("--out", required=True, help="the CSV to write (area, channel)")
    bl = sub.add_parser("block", help="a block of a finished run's cells, for Basinworks' block cutaway")
    bl.add_argument("spec", help="the block spec (TOML): the run, its config, the box and the study's words (block.py)")
    g = sub.add_parser("diagnose", help="a PEST++ IES run's ensembles: parameters pinned at bounds, collapsed spreads")
    g.add_argument("master")
    g.add_argument("case")
    g.add_argument("parameters")
    g.add_argument("--json", default=None, help="write the whole diagnosis here")
    q = sub.add_parser("compare", help="two runs' outputs, bit for bit")
    q.add_argument("old")
    q.add_argument("new")
    q.add_argument("--json", default=None, help="write the comparison here")
    cc = sub.add_parser("check-cpp", help="a run with a model from its C++ wrapper, against the same with Python's")
    cc.add_argument("config")
    cc.add_argument("--swatplus", required=True, metavar="LIBRARY", help="swatplus-bmi's C++ library (libswatplusbmi)")
    cc.add_argument("--days", type=int, default=None)
    cc.add_argument("--restart", default=None, metavar="DIR", help="carry both runs on from this saved state")
    cc.add_argument("--out", default=None, help="keep both runs here (default: kept only if they differ)")
    m6 = sub.add_parser("mf6-alone", help="MODFLOW 6 alone on a record of a coupled run's daily inputs")
    m6.add_argument("record", help="the folder a run with [modflow6_record] wrote")
    m6.add_argument("--days", type=int, default=None, help="days to run (default: the rest of the record)")
    m6.add_argument("--start", type=int, default=0, help="the first day: 0, or a chunk's first day")
    m6.add_argument("--weekly", action="store_true", help="a surrogate: 7-day steps from the record's weekly means")
    m6.add_argument("--edit", default=None, help="module:function or file.py:function, called with the workspace")
    m6.add_argument("--out", default=None, help="where MODFLOW 6 runs (default: a new temporary folder)")
    m6.add_argument("--check", action="store_true", help="compare with the coupled run the record was made from")
    m6.add_argument("--tolerance", type=float, default=1e-6, help="for --check: the largest difference allowed")
    a = ap.parse_args(argv)

    if a.cmd == "mf6-alone":
        from .mf6_record import cli
        return cli(a)

    if a.cmd == "compare":
        from .reproduce import main as compare
        return compare(a.old, a.new, a.json)

    if a.cmd == "check-cpp":
        from .cppbmi import main as check_cpp
        return check_cpp(a)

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

    if a.cmd == "place":
        return _place(a)

    if a.cmd == "capture":
        import csv as _csv

        from .capture_map import capture_map, write
        with open(a.cells, newline="") as f:
            rows = list(_csv.DictReader(f))
        keys = ["layer", "row", "col"] if rows and "row" in rows[0] else ["layer", "icell2d"]
        cells = [tuple(int(r[k]) for k in keys) for r in rows]
        res = capture_map(a.workspace, cells, a.rate, model=a.model, reaches=a.reaches, workers=a.workers)
        print(f"capture map: {write(res, a.out)} ({len(cells)} cells; largest closure "
              f"{max(abs(c) for c in res.closure) if cells else 0:.1e})")
        return 0

    if a.cmd == "block":
        from .block import extract, load_spec
        out = extract(load_spec(a.spec))
        print(f"block: {out}")
        return 0

    if a.cmd in ("links", "offers"):
        from pathlib import Path

        from . import compose
        d = compose.describe(a.config)
        print(compose.text(d) if a.cmd == "links" else compose.offers_text(d))
        if a.json:
            Path(a.json).write_text(json.dumps(d, indent=1))
        return 0

    if a.cmd in ("export", "open", "verify", "weather"):
        return _shared(a)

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
        b = Basin.from_config(a.config, run=run, users=not a.baseline, days=a.days, restart=a.restart,
                              restart_parameters=a.restart_parameters)
    try:
        if a.save_at is not None:
            b.run(a.save_at - b.day)
            b.save(a.save)
        else:
            try:
                b.run()
            except LinkNotClosed:  # the outputs still written, to look into it
                print(f"outputs: {b.write_outputs(a.out)}", file=sys.stderr)
                raise
        out = b.write_outputs(a.out)
    finally:
        b.finalize()
    summary = json.loads((out / "summary.json").read_text())
    print(f"{summary['example']} ({summary['status']}): {summary['days']} days, ledger closed every day")
    print(f"outputs: {out}")
    if summary["status_note"]:
        print("note: " + summary["status_note"])
    return 0


def _shared(a) -> int:
    """``basinledger export``, ``open``, ``verify`` (share.py) and ``weather`` (reweather.py)."""
    from pathlib import Path

    from . import share as S

    def keep(answer: dict) -> None:
        if a.json:
            Path(a.json).write_text(json.dumps(answer, indent=1, default=str), encoding="utf-8")
    try:
        if a.cmd == "export" and a.list:
            p = S.plan(a.config)
            keep({"files": {dst: str(src) for src, dst in [*p.folders, *p.files.items()]},
                  "built": p.cfg.mf6_builder, "problems": p.problems})
            for src, dst in [*p.folders, *p.files.items()]:
                print(f"{dst:44} from {src}")
            if p.cfg.mf6_builder:
                print(f"{'models/modflow6':44} built by {p.cfg.mf6_builder}")
            for x in p.problems:
                print(f"problem: {x}")
            return 1 if p.problems else 0
        if a.cmd == "export":
            m = S.export(a.config, a.out, a.proof_days)
            keep(m)
            print(f"{m['archive']} ({m['bytes'] / 1e6:.1f} MB, {len(m['files'])} files)")
            print(f"proof: {m['proof']['days']} days, {m['proof']['result']}" if m["proof"] else
                  "no proof: the copy hasn't been run")
            if m["code"]:
                print(f"holds Python code that runs with it: {', '.join(m['code'])}")
            if m["review"]:
                print("read these before you send it:")
                for x in m["review"]:
                    print(f"  {x}")
            return 0
        if a.cmd == "open":
            m = S.open_(a.archive, a.into, a.with_code)
            keep(m)
            print(f"{m['name']}: {m['checked']} files unpacked into {m['folder']}, all as they were sent")
            for p in m["missing"]:
                print(f"missing here: {p} {m['programs'][p] or ''}".rstrip())
            for p, v in m["differs"].items():
                print(f"{p} is {v['here']} here; the run was made with {v['made_with']}")
            if m["code_left"]:
                print(f"left in the file: Python code the run needs ({', '.join(m['code_left'])}). Read it, then open "
                      "again with --with-code")
            print(f"next: basinledger {'verify' if m['proof'] else 'check'} "
                  f"{m['folder']}{'' if m['proof'] else '/' + S.CONFIG}")
            return 1 if m["missing"] else 0
        if a.cmd == "weather":
            from . import reweather as R
            if a.use is None:
                rows = R.sources(a.config)
                keep({"sources": rows, "lines": R.lines(rows)})
                print("\n".join(R.lines(rows) or ["no weather"]))
                return 0
            r = R.use(a.config, a.use, a.out)
            keep(r | {"was": R.lines(r["before"]), "now": R.lines(r["after"])})
            for head, rows in (("before", r["before"]), ("now" if a.out else "would be", r["after"])):
                print(head + "\n  " + "\n  ".join(R.lines(rows)))
            if r["change_kept"]:
                print("the run's [weather] change is kept, on the new weather")
            if r["calibration_dropped"]:
                print("not calibrated: its calibration was to the old weather")
            print(r["config"] or "nothing written: give --out, the new config's name, to make this run")
            return 0
        v = S.verify(a.folder)
        keep(v)
        says = {"identical": "the same to the bit", "close": f"the same within {v['tolerance']:g} of each column's "
                "largest value", "differs": "different"}[v["result"]]
        print(f"{v['name']}: {v['days']} days run here ({v['here']}; made on {v['made_on']}), {says}")
        if v["largest"]["column"]:
            print(f"largest difference: {v['largest']['share']:.2g} of the column's largest value "
                  f"({v['largest']['column']})")
        if v["changed"]:
            print(f"changed here since it was opened: {', '.join(v['changed'][:5])}"
                  + (f" and {len(v['changed']) - 5} more" if len(v["changed"]) > 5 else ""))
        return 1 if v["result"] == "differs" else 0
    except S.ShareError as x:
        keep({"error": str(x)})
        print(f"{x}", file=sys.stderr)
        return 1


def _place(a) -> int:
    """``basinledger place``: a table of records to a set of scenarios, with a report of what was placed."""
    import tomllib
    from pathlib import Path

    from . import placement as P
    rules = P.Rules(component=a.component, config=Path(a.config).resolve() if a.config else None)
    if a.rules:
        with open(a.rules, "rb") as f:
            r = tomllib.load(f)
        rules.options.update(r.get("options", {}))
        rules.user.update(r.get("user", {}))
        rules.component = rules.component or r.get("component")
        if "config" in r and rules.config is None:
            rules.config = (Path(a.rules).resolve().parent / r["config"]).resolve()
    ctx = P.context_from_example(a.example, a.workspace, a.crs, a.hru_map)
    placed, refused = P.place_all(P.read_table(a.table), ctx, rules)
    out = Path(a.out).resolve()
    land = None
    if a.land:
        from .land import Land
        land = Land.from_toml(a.land, a.example, out.parent / f"{out.stem}_land", ctx, days=a.days)
    s = P.scenario_set(placed, a.example, a.name or out.stem, by=a.by, base=out.parent, land=land,
                       warm_up={"days": a.warm_up_days} if a.warm_up_days else None,
                       run={"days": a.days} if a.days else None)
    P.write_set(s, out)
    print(P.report(placed, refused))
    print(f"set: {out} ({len(s['scenario'])} scenarios)")
    return 1 if refused and a.strict else 0

if __name__ == "__main__":
    sys.exit(main())

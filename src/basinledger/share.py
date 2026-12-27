"""A run as one file another person can open and run (docs/design/shared-runs.md).

    basinledger export basin.toml                 # basin.bl, after its copy has run and matched
    basinledger open basin.bl                     # unpacked into a folder, every file checked
    basinledger verify basin                      # its first days run here, against the ones it came with

A shared run is a folder, and the file is that folder zipped. Everything the run reads is inside it, by relative path:

    run.toml              the config, its comments kept and its paths rewritten
    models/               each model's own files, as that model keeps them
    weather/              the run's weather series
    users/                water users' settings and their series
    data/                 maps and the other tables the config names
    expected/             the run's first days, from the machine it was made on
    basinledger.json      every file with its size and SHA-256, the programs and their versions, the proof
    README.md             what it is and how to run it, for a person

**A model a study's code builds is built.** With ``[modflow6] builder``, the exported run holds the model the
builder made, for the run's whole period, and names it as its ``workspace``: whoever opens it needs none
of the study's code.
Rules a study writes in Python have to travel as code. ``open`` leaves code in the archive and says so, unless
``with_code`` is given.

**Programs aren't inside.** HEC's, SWAT+'s and MODFLOW 6's are each machine's own. The manifest names each one's
version, ``open`` says which are missing or differ, and a config that gives a program's path loses it (``PROGRAMS``).

**The proof.** ``export`` runs the first days of the original and of a copy unpacked somewhere else, and refuses to
write the file unless their ledgers and series are the same to the bit. A file left behind stops it there.
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import fnmatch
import hashlib
import json
import os
import platform
import shutil
import tempfile
import tomllib
import zipfile
import zlib
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path, PurePosixPath

from . import config as C

FORMAT, VERSION = "basinledger-run", 1
SUFFIX = ".bl"                   # not .basin: HEC-HMS's basin files have that name
MANIFEST, CONFIG, README, EXPECTED = "basinledger.json", "run.toml", "README.md", "expected"
PROOF_DAYS = 10
TOLERANCE = 1e-4                 # [A] on another platform: the largest difference, over a column's largest value. The
#                                  examples agree within 1e-7 across Linux, macOS and Windows (shared.yml); larger
#                                  models with an iterating solver can be further apart
ROUNDING = 1e-12                 # [A] a difference this small, in the column's own unit, is rounding whatever its share
ROUNDING_CLOSURE = 1e-9          # [A] and in a balance's closure share, which is only rounding when the balance closes
CODE = (".py", ".pyc", ".pyo", ".pyd", ".so")   # what Python would load; open leaves it in the file unless told
SKIP = (".git", "__pycache__", ".DS_Store", ".venv")
SECRETS = (".env", ".env.*", "*.pem", "*.key", "*.p12", "credentials*", "*secret*", ".netrc", ".pgpass")
# settings that give a program's place on one machine, not part of the run
PROGRAMS = {"hechms": {"hms": "HECHMS_HOME"}, "hecras": {"engine": "HECRAS_ENGINE"},
            "aermod": {"executable": "AERMOD"}, "hspf": {"hspf": "HSPF", "message_file": "HSPF"}}
# where a run writes, not reads
WRITTEN = {("run", "folder"): "runs", ("modflow6_record", "record"): "runs/modflow6_record"}
# keys whose one-word value is a name even where a file or folder happens to have it
NAMES = {"name", "description", "package", "model", "models", "channel", "reservoir", "component", "kind", "species"}
# the packages that run each model, by config section
PACKAGES = {"swatplus": "swatplus-bmi", "modflow6": "modflowapi", "sites": "epaswmm-bmi", "hechms": "hechms-bmi",
            "hecras": "hecras-bmi", "aermod": "aermod-bmi", "hspf": "hspf-bmi", "grid": "pypsa-bmi"}


class ShareError(ValueError):
    """A run that can't be shared, or a shared file that can't be opened; every reason at once."""


@dataclass
class Plan:
    """What an export would hold: (source, its place inside) for folders and files, and the config's strings."""
    cfg: C.ExampleConfig
    folders: list[tuple[Path, str]] = field(default_factory=list)
    files: dict[Path, str] = field(default_factory=dict)
    strings: dict[tuple, str] = field(default_factory=dict)    # a path in the config, by its keys -> what it becomes
    users: list[tuple[Path, str]] = field(default_factory=list)
    sites: list[tuple[Path, str]] = field(default_factory=list)
    code: list[str] = field(default_factory=list)              # Python files the run executes
    problems: list[str] = field(default_factory=list)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _strings(x, keys: tuple = ()):
    """Every string in a parsed TOML document, with the keys and places in lists that lead to it."""
    if isinstance(x, str):
        yield keys, x
    elif isinstance(x, (dict, list)):
        for k, v in x.items() if isinstance(x, dict) else enumerate(x):
            yield from _strings(v, (*keys, k))


def _replace(doc, strings: dict[tuple, str]) -> None:
    """Strings of a tomlkit document replaced where they stand; comments and layout stay."""
    for keys, new in strings.items():
        at = doc
        for k in keys[:-1]:
            at = at[k]
        at[keys[-1]] = new


def _is_file(base: Path, s: str, known: bool = False) -> Path | None:
    """The file a string names, if it reads as a path (or is ``known`` to be one) and the file is there."""
    if "\n" in s or len(s) > 1000 or not (known or "/" in s or "\\" in s or Path(s).suffix):
        return None
    try:
        p = C._path(base, s)
        return p if p.exists() else None
    except (OSError, ValueError, ImportError):
        return None


def _free(name: str, taken) -> str:
    """``name``, numbered if something else has it."""
    p, n, out = PurePosixPath(name), 2, name
    while out in taken:
        out = str(p.with_name(f"{p.stem}_{n}{p.suffix}"))
        n += 1
    return out


def plan(path: str | Path) -> Plan:
    """Everything a run reads and where it goes in the shared folder. Copies and starts nothing."""
    path = Path(path).resolve()
    C.PATHS_READ = read = []
    try:
        cfg = C.load(path, engines=False)
    except FileNotFoundError as e:
        raise ShareError(f"there is no {e.filename or path}") from e
    except ValueError as e:                                # a config that doesn't load, TOML's own errors among them
        raise ShareError(f"this can't be read as a run: {e}") from e
    finally:
        C.PATHS_READ = None
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    base, P, read = path.parent, Plan(cfg), set(read)

    def folder(src: Path, dst: str):
        if base == src or base.is_relative_to(src):
            P.problems.append(f"{src} holds the run's config as well as a model's files; put the model in a folder of "
                              "its own")
        elif (src, dst) not in P.folders:
            P.folders.append((src, dst))

    if cfg.swat_project is not None:
        folder(cfg.swat_project, "models/swatplus")
    if cfg.mf6_workspace is not None:
        folder(cfg.mf6_workspace, "models/modflow6")
    if cfg.nextgen_run is not None:
        folder(cfg.nextgen_run, "models/nextgen")
    for name, key in (("hechms", "project"), ("hecras", "plan"), ("aermod", "input"), ("hspf", "uci")):
        slot = getattr(cfg, name) or (raw.get(name) and {key: C._path(base, raw[name][key])})  # None: no program here
        if slot:
            f = Path(slot[key])
            folder(f if f.is_dir() else f.parent, f"models/{name}")
    for s in cfg.sites:
        P.sites.append((Path(s.inp), f"models/sites/{s.name}/{Path(s.inp).name}"))
        P.files[Path(s.inp)] = P.sites[-1][1]
    for u in cfg.users:
        if u.config is not None and u.config not in P.files:
            P.files[u.config] = _free(f"users/{u.config.name}", P.files.values())
            P.users.append((u.config, P.files[u.config]))

    weather = {*cfg.forcing.values(), *(v for v in (cfg.weather or {}).values() if isinstance(v, Path)),
               *(u.forcing["reference_et"]["file"] for u in cfg.users if u.forcing and "reference_et" in u.forcing)}
    for keys, s in _strings(raw):
        if keys[:2] == ("modflow6", "builder_args") or keys in WRITTEN or keys[-1] in NAMES or \
                keys == ("hechms", "run") or (len(keys) == 2 and keys[1] in PROGRAMS.get(keys[0], {})):
            continue
        f = _is_file(base, s, s in read)    # maps and tables are read as paths later, when the run starts
        if f is None:
            continue
        inside = next(((src, dst) for src, dst in P.folders if f == src or f.is_relative_to(src)), None)
        if inside:
            rel = f.relative_to(inside[0]).as_posix()
            P.strings[keys] = inside[1] if rel == "." else f"{inside[1]}/{rel}"
            continue
        if f.is_dir():
            dst = f"data/{f.name}"
            folder(f, dst)
        elif f not in P.files:
            P.files[f] = _free(f"{'weather' if f in weather else 'data'}/{f.name}", P.files.values())
        P.strings[keys] = P.files.get(f) or dst

    # Python the run would execute: a study's own rules. A builder's model is built, and its code stays home
    for r in cfg.rules:
        mod, sep, _ = str(r.get("kind", "")).partition(":")
        if sep and (base / f"{mod}.py").is_file():
            P.files[base / f"{mod}.py"] = f"{mod}.py"
            P.code.append(f"{mod}.py")
    for c in sorted(_components(raw)):
        if _distribution(c) is None:
            P.problems.append(f"the component {c} isn't from an installed package, so nobody else has it")
    for src in [f for f, _ in P.folders] + list(P.files):
        if not src.exists():
            P.problems.append(f"missing: {src}")
    return P


def _components(raw: dict) -> set[str]:
    return {s for keys, s in _strings(raw) if keys[-1] == "component"}


def _distribution(component: str) -> str | None:
    """The installed package a component comes from."""
    top = component.partition(":")[0].partition(".")[0]
    return "basinledger" if top == "basinledger" else (metadata.packages_distributions().get(top) or [None])[0]


def _version(package: str) -> str | None:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def programs(raw: dict) -> dict[str, str | None]:
    """The packages a run needs and their versions here."""
    need = {"basinledger"} | {p for s, p in PACKAGES.items() if raw.get(s)}
    need |= {d for c in _components(raw) if (d := _distribution(c))}
    return {p: _version(p) for p in sorted(need)}


def _copy_tree(src: Path, dst: Path) -> None:
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(*SKIP), dirs_exist_ok=True)


def _copy_site(inp: Path, dst: Path) -> None:
    """A SWMM input and the files it reads, beside it."""
    from .coupling.swmm import file_line, file_word
    dst.parent.mkdir(parents=True, exist_ok=True)
    out, section, taken = [], None, {dst.name: inp}
    for raw in inp.read_text(encoding="utf-8", errors="surrogateescape").splitlines():
        if raw.strip().startswith("["):
            section = raw.strip().strip("[]").upper()
        named = file_word(raw, section)
        if named and not (section == "FILES" and named[0][0].upper() == "SAVE"):
            words, at, tail = named
            f = Path(words[at])
            f = f if f.is_absolute() else inp.parent / f
            if not f.is_file():
                raise ShareError(f"{inp}: [{section}] names {words[at]}, which isn't there")
            name = next((n for n, s in taken.items() if s == f), None) or _free(f.name, taken)
            taken[name] = f
            shutil.copyfile(f, dst.parent / name)
            words[at] = name
            raw = file_line(words, tail)
        out.append(raw)
    dst.write_text("\n".join(out) + "\n", encoding="utf-8", errors="surrogateescape")


def _copy_settings(src: Path, dst: Path) -> None:
    """A settings file (a water user's, a grid's) and the files it names, beside it."""
    import tomlkit
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.suffix != ".toml":
        shutil.copyfile(src, dst)
        return
    doc, strings = tomlkit.parse(src.read_text(encoding="utf-8")), {}
    for keys, s in _strings(tomllib.loads(src.read_text(encoding="utf-8"))):
        f = _is_file(src.parent, s)
        if f is not None and f.is_file():
            name = f"{dst.stem}_{f.name}"
            shutil.copyfile(f, dst.parent / name)
            strings[keys] = name
    _replace(doc, strings)
    dst.write_text(tomlkit.dumps(doc), encoding="utf-8")


def _period(cfg: C.ExampleConfig) -> tuple[dt.date, int]:
    """The run's first day and its days."""
    if cfg.swat_project is not None:
        from .coupling.swatplus import _period as swat
        first, last = swat(cfg.swat_project)
        return first, cfg.days or (last - first).days + 1
    if cfg.start is None or not cfg.days:
        raise ShareError("a run with [nextgen] needs [run] start and days to be shared with a built groundwater model")
    return cfg.start, cfg.days


def _write_folder(P: Plan, to: Path) -> dict:
    """The shared folder's own files, without the proof: copied, built and rewritten. Returns what was built."""
    import tomlkit
    cfg, built = P.cfg, {}
    for src, dst in P.folders:
        _copy_tree(src, to / dst)
    special = {s for s, _ in P.sites} | {s for s, _ in P.users}
    for src, dst in P.files.items():
        if src not in special and src.suffix == ".toml":    # a grid's settings name its network file, say
            _copy_settings(src, to / dst)
        elif src not in special:
            (to / dst).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, to / dst)
    for src, dst in P.sites:
        _copy_site(src, to / dst)
    for src, dst in P.users:
        _copy_settings(src, to / dst)
    doc = tomlkit.parse(cfg.path.read_text(encoding="utf-8"))
    if cfg.mf6_builder:
        from .driver import _example_function
        start, days = _period(cfg)
        ws = to / "models/modflow6"
        ws.parent.mkdir(parents=True, exist_ok=True)
        _example_function(cfg, cfg.mf6_builder, "build")(ws, days, start, **cfg.mf6_builder_args)
        code = cfg.folder / f"{cfg.mf6_builder.partition(':')[0]}.py"
        built["modflow6"] = {"builder": cfg.mf6_builder, "sha256": sha256(code), "start": start.isoformat(),
                             "days": days}
        mf = doc["modflow6"]
        mf["builder"] = "models/modflow6"
        _rename(mf, "builder", "workspace")
        mf.pop("builder_args", None)
    for section, keys in PROGRAMS.items():
        for k in keys:
            if section in doc:
                doc[section].pop(k, None)
    _replace(doc, {k: v for k, v in P.strings.items() if k != ("modflow6", "builder")})
    if "run" not in doc:
        doc.add("run", tomlkit.table())
    for (section, key), place in WRITTEN.items():
        if section in doc:
            doc[section][key] = place
    (to / CONFIG).write_text(tomlkit.dumps(doc), encoding="utf-8")
    return built


def _rename(table, old: str, new: str) -> None:
    """A key renamed where it stands, so its comment stays beside it."""
    value = table[old]
    table.pop(old)
    table[new] = value


def _run(config: Path, days: int, folder: Path) -> Path:
    """The first days of a run, into a folder of its own; its outputs."""
    from .driver import Basin
    cfg = dataclasses.replace(C.load(config), run_folder=folder)
    b = Basin(cfg, "proof", days=days)
    try:
        b.run()
        return b.write_outputs()
    finally:
        b.finalize()


def _proof_days(cfg: C.ExampleConfig, workspace: Path, n: int, scratch: Path) -> int:
    """``n`` days, or the first of MODFLOW 6's period ends after them, where it runs at its own steps."""
    if cfg.mf6_steps != "own":
        return n
    from .coupling.timesteps import own_steps
    shutil.copytree(workspace, scratch)     # own_steps writes whole days into the model it is given
    t = 0
    for days in own_steps(scratch, cfg.mf6_time_units)[0]:
        t += days
        if t >= n:
            break
    return t


def _listed(folder: Path) -> list[Path]:
    """Every file of a shared run but its manifest, and what running it leaves (Python's compiled copies)."""
    return sorted(f for f in folder.rglob("*") if f.is_file() and f.name != MANIFEST and "__pycache__" not in f.parts)


def _role(rel: str) -> str:
    top = rel.split("/")[0]
    return {"models": "model", "weather": "weather", "users": "user", "data": "data", EXPECTED: "expected"}.get(
        top, "config" if rel == CONFIG else "code" if rel.endswith(CODE) else "about")


def review(folder: Path) -> list[str]:
    """Lines to read before sending a run to anyone: this machine's folders and names left in its text files."""
    marks, out = {str(Path.home()), "C:\\Users\\", "/Users/", "/home/"}, []
    for f in _listed(folder):
        if f.stat().st_size > 20_000_000:
            continue
        data = f.read_bytes()
        if b"\0" in data[:4096]:
            continue
        for n, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            if any(m in line for m in marks):
                out.append(f"{f.relative_to(folder).as_posix()}, line {n}: {line.strip()[:120]}")
                break
    return out


def export(path: str | Path, out: str | Path | None = None, proof_days: int = PROOF_DAYS) -> dict:
    """The run at ``path`` as one file. ``proof_days`` = 0 leaves the proof out, and the file says it has none."""
    P = plan(path)
    if P.problems:
        raise ShareError("this run can't be shared yet:\n- " + "\n- ".join(P.problems))
    raw = tomllib.loads(P.cfg.path.read_text(encoding="utf-8"))
    out = Path(out) if out else P.cfg.path.with_suffix(SUFFIX)
    with tempfile.TemporaryDirectory(prefix="basinledger-export-") as tmp:
        folder, scratch = Path(tmp) / "shared", Path(tmp) / "original"
        folder.mkdir()
        built = _write_folder(P, folder)
        secrets = [f.relative_to(folder).as_posix() for f in _listed(folder)
                   if any(fnmatch.fnmatch(f.name.lower(), s) for s in SECRETS)]
        if secrets:
            raise ShareError("these look like passwords or keys, which don't belong in a shared run: "
                             + ", ".join(secrets))
        start, days = _period(P.cfg)
        proof = None
        if proof_days:
            from .reproduce import compare_outputs, report_lines
            n = _proof_days(P.cfg, folder / "models/modflow6", min(proof_days, days), Path(tmp) / "steps")
            try:
                first = _run(P.cfg.path, n, scratch)
            except Exception as e:
                raise ShareError(f"the original doesn't run here, so its copy can't be checked:\n- {e}\nMend it, or "
                                 "share the run unchecked with --proof-days 0") from e
            res = compare_outputs(first, _run(folder / CONFIG, n, Path(tmp) / "copy"))
            if not res["bit_identical"]:
                raise ShareError("the copy doesn't give the original's numbers, so it isn't written:\n- "
                                 + "\n- ".join(report_lines(res)))
            (folder / EXPECTED).mkdir()
            for f in ("series.csv", "ledger.csv"):
                shutil.copyfile(first / f, folder / EXPECTED / f)
            proof = {"days": n, "result": "the copy matched the original to the bit"}
        look = review(folder)
        m = {"format": FORMAT, "version": VERSION, "name": P.cfg.name, "status": P.cfg.calibration_status,
             "start": start.isoformat(), "days": days, "models": P.cfg.models + (["swmm"] if P.cfg.sites else []),
             "made": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
             "platform": f"{platform.system()} {platform.machine()}", "programs": programs(raw), "built": built,
             "code": P.code, "proof": proof}
        (folder / README).write_text(_readme(m, P.cfg.description), encoding="utf-8")
        m["files"] = [{"path": (r := f.relative_to(folder).as_posix()), "role": _role(r), "bytes": f.stat().st_size,
                       "sha256": sha256(f)} for f in _listed(folder)]
        (folder / MANIFEST).write_text(json.dumps(m, indent=1), encoding="utf-8")
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_name(out.name + ".part")
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:    # zip has no 1970
            for f in [folder / MANIFEST, *_listed(folder)]:
                z.write(f, f.relative_to(folder).as_posix())
        os.replace(part, out)
    return m | {"archive": str(out), "bytes": out.stat().st_size, "review": look}


def _readme(m: dict, description: str) -> str:
    need = "\n".join(f"- {p} {v or ''}".rstrip() for p, v in m["programs"].items())
    proof = (f"`expected/` holds the first {m['proof']['days']} days from the machine this was made on "
             f"({m['platform']}). "
             "`basinledger verify .` runs those days here and compares them.") if m["proof"] else \
        "This run was shared without a proof: nobody has checked that the copy runs."
    built = "\n\nThe MODFLOW 6 model was built by the study's own code and is here as built." if m["built"] else ""
    code = f"\n\n**Python code runs with it:** {', '.join(m['code'])}. Read it before you run it." if m["code"] else ""
    return (f"# {m['name']}\n\n{description.strip()}\n\nA Basin Ledger run: {', '.join(m['models']) or 'water users'}, "
            f"{m['days']} days from {m['start']} ({m['status']}).\n\n## Run it\n\n```\nbasinledger check run.toml\n"
            f"basinledger verify .\nbasinledger run run.toml\n```\n\n{proof}{built}{code}\n\n"
            "## What it was made with\n\n"
            f"{need}\n\n## What's here\n\n`run.toml` is the run: which models, how they're linked and who uses water. "
            "`models/` holds each model's own files, `weather/` the run's weather, `users/` the water users and "
            "`data/` the maps. `basinledger.json` lists every file.\n")


def _member(name: str) -> bool:
    p = PurePosixPath(name)
    return not (p.is_absolute() or ".." in p.parts or "\\" in name or ":" in name)


def open_(archive: str | Path, into: str | Path | None = None, with_code: bool = False) -> dict:
    """A shared run unpacked into a new folder and checked: every file against the manifest, and the programs it was
    made with against the ones here. Runs nothing. Python files stay in the archive unless ``with_code``."""
    archive = Path(archive)
    into = Path(into) if into else Path.cwd() / archive.stem
    if into.exists() and any(into.iterdir()):
        raise ShareError(f"{into} isn't empty; give a new folder")
    if not archive.is_file():
        raise ShareError(f"there is no file {archive}")
    try:
        return _unpack(archive, into, with_code)
    except (zipfile.BadZipFile, zlib.error, EOFError) as e:
        raise ShareError(f"{archive} isn't a whole {SUFFIX} file, so nothing was unpacked: it may have been cut short "
                         f"on its way here ({e})") from e


def _unpack(archive: Path, into: Path, with_code: bool) -> dict:
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        links = [i.filename for i in z.infolist() if (i.external_attr >> 28) == 0xA]
        if bad := [n for n in names if not _member(n)] + links:
            raise ShareError(f"{archive} has files that would land outside its folder: {', '.join(bad[:3])}")
        if MANIFEST not in names:
            raise ShareError(f"{archive} isn't a shared Basin Ledger run: it has no {MANIFEST}")
        m = json.loads(z.read(MANIFEST))
        if m.get("format") != FORMAT or m.get("version") != VERSION:
            raise ShareError(f"{archive} is {m.get('format')} version {m.get('version')}; this Basin Ledger reads "
                             f"{FORMAT} version {VERSION}")
        listed = {f["path"]: f for f in m["files"]}
        if extra := sorted(set(names) - set(listed) - {MANIFEST}):
            raise ShareError(f"{archive} holds files its manifest doesn't list: {', '.join(extra[:3])}")
        raw = tomllib.loads(z.read(CONFIG).decode("utf-8"))
        if named := [f"[{s}] {k}" for s, keys in PROGRAMS.items() for k in keys if k in raw.get(s, {})]:
            raise ShareError(f"{archive} names programs to run ({', '.join(named)}); a shared run never does")
        code = [n for n in names if n.lower().endswith(CODE)]
        kept = [] if with_code else code
        into.parent.mkdir(parents=True, exist_ok=True)
        part = Path(tempfile.mkdtemp(prefix=f".{into.name}-", dir=into.parent))   # moved into place once checked
        try:
            for n in names:
                if n not in kept:
                    (part / n).parent.mkdir(parents=True, exist_ok=True)
                    with z.open(n) as src, open(part / n, "wb") as dst:
                        shutil.copyfileobj(src, dst)
            damaged = [p for p, f in listed.items() if p not in kept
                       and (not (part / p).is_file() or sha256(part / p) != f["sha256"])]
            if damaged:
                raise ShareError(f"{archive} is damaged or was changed after it was made, so nothing was unpacked: "
                                 f"{', '.join(damaged[:5])} {'does' if len(damaged) == 1 else 'do'}n't match")
            if into.exists():
                into.rmdir()
            part.rename(into)
            into.chmod(0o755)
        finally:
            shutil.rmtree(part, ignore_errors=True)
    here = {p: (v, _version(p)) for p, v in m["programs"].items()}
    return m | {"folder": str(into), "checked": len(listed) - len(kept), "code_left": kept,
                "missing": [p for p, (_, h) in here.items() if h is None],
                "differs": {p: {"made_with": v, "here": h} for p, (v, h) in here.items() if h and v and h != v}}


def verify(folder: str | Path, days: int | None = None, tolerance: float = TOLERANCE) -> dict:
    """The shared run's first days, run here and compared with the ones it came with. ``result``: ``identical`` to the
    bit; ``close``, every column within ``tolerance`` of its largest value or no further apart than rounding (another
    platform's arithmetic); or ``differs``. ``largest`` is the largest difference beyond rounding, ``differ`` every
    column that isn't the same (``gaps``), and ``changed`` the files edited since the run was opened, which can be
    why."""
    from .reproduce import compare_outputs
    folder = Path(folder)
    if not (folder / MANIFEST).is_file():
        raise ShareError(f"{folder} isn't a shared run's folder: it has no {MANIFEST}. Open the {SUFFIX} file first")
    m = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    if not m["proof"]:
        raise ShareError(f"{m['name']} was shared without a proof, so there is nothing to compare with")
    if away := [c for c in m["code"] if not (folder / c).is_file()]:
        raise ShareError(f"the run needs Python code that was left in its file: {', '.join(away)}. Read it, then "
                         "open the file again with --with-code")
    changed = [f["path"] for f in m["files"] if not (folder / f["path"]).is_file()
               or sha256(folder / f["path"]) != f["sha256"]]
    with tempfile.TemporaryDirectory(prefix="basinledger-verify-") as tmp:
        out = _run(folder / CONFIG, m["proof"]["days"], Path(tmp))
        res = compare_outputs(folder / EXPECTED, out)
        differ = [] if res["bit_identical"] else gaps(folder / EXPECTED, out)
    worst = next((g for g in differ if not g["rounding"]), {"share": 0.0, "size": None, "column": None})
    result = "identical" if res["bit_identical"] else "close" if worst["share"] <= tolerance else "differs"
    return {"name": m["name"], "days": m["proof"]["days"], "result": result, "largest": worst, "differ": differ,
            "changed": changed, "tolerance": tolerance, "made_on": m["platform"],
            "here": f"{platform.system()} {platform.machine()}"}


def gaps(a: Path, b: Path) -> list[dict]:
    """Every column that differs between two runs' ledgers and series: ``share``, its largest difference over the
    column's largest value ``size`` (a column in one only: 1), and ``rounding``, whether that difference is no more than
    arithmetic leaves (``ROUNDING``, ``ROUNDING_CLOSURE``). A column that is zero but for rounding, such as a balance's
    closure, has a large share of nothing. A concentration's difference is never taken as rounding, since a trace
    constituent's own values can be that small. Those beyond rounding come first, then the largest share."""
    out = []
    for name in ("series.csv", "ledger.csv"):
        tables = []
        for f in (a / name, b / name):
            with open(f, newline="") as fh:
                rows = list(csv.reader(fh))
            tables.append({h: [r[i] for r in rows[1:]] for i, h in enumerate(rows[0])})
        for h in sorted(set(tables[0]) | set(tables[1])):
            x, y = tables[0].get(h), tables[1].get(h)
            if x is None or y is None or len(x) != len(y) or (h == "date" and x != y):
                out.append({"share": 1.0, "size": None, "rounding": False, "column": f"{name}: {h}"})
            if x is None or y is None or len(x) != len(y) or h == "date" or x == y:
                continue
            u, v = [float(i or "nan") for i in x], [float(i or "nan") for i in y]
            size = max((abs(i) for i in u if i == i), default=0.0)
            pairs = [(i, j) for i, j in zip(u, v, strict=True) if i == i or j == j]
            whole = all(i == i and j == j for i, j in pairs)      # no day with a value in one only
            gap = max((abs(i - j) for i, j in pairs), default=0.0) if whole else None
            floor = (0.0 if "concentration" in h else ROUNDING_CLOSURE if h.endswith("closure_share") else ROUNDING)
            out.append({"share": gap / (size or 1.0) if whole else 1.0, "size": size, "column": f"{name}: {h}",
                        "rounding": whole and gap <= floor})
    return sorted(out, key=lambda g: (g["rounding"], -g["share"]))

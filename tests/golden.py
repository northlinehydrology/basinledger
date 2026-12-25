"""Reference runs: every synthetic example's ledger and series, saved and compared to the byte.

A change that isn't meant to change a number (a refactor, a new optional link) must leave every example's ledger and
series identical. ``tests/test_golden.py`` runs each example for ``DAYS`` days and compares it with the reference
recorded on this machine's platform. Bit-for-bit only holds on the same builds, so a reference carries a fingerprint
(the platform, the libmf6 and SWAT+ binaries' hashes, the packages that compute) and the test skips, saying why, when
this machine's differs.

The references for darwin-arm64 were recorded with a SWAT+ built for swatplus-bmi 0.26.0 and kept apart from the shared
and studies' builds, at ``~/.cache/basinledger/swatplus-bmi-0.26.0/bin/swatplus-62.0.1-exchange`` (built with
``SWATPLUS_BMI_HOME=<a folder> swatplus-bmi build``, then copied there): point ``SWATPLUS_EXCHANGE`` at it to compare.

Recording, on a commit whose numbers are the reference (in a commit of its own, saying why the numbers changed):

    SWATPLUS_EXCHANGE=<the SWAT+ build> uv run python tests/golden.py save          # every example
    uv run python tests/golden.py save groundwater,site_alone                         # some

``compare`` prints each example's result without pytest.

Before a release, on the machine the references were recorded on, every reference is compared and none may skip:
    BASINLEDGER_REFERENCES=strict SWATPLUS_EXCHANGE=<the SWAT+ build> uv run pytest tests/test_golden.py
A skip there (a missing reference, another build, a package version since recorded) fails. In CI, where the
binaries differ and every reference skips, ``test_references_on_the_locked_packages`` still holds each reference's
recorded package versions to uv.lock's, so a dependency bump without new references fails on every push.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
import tomllib
import warnings
from importlib import metadata
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = ROOT / "examples" / "synthetic"
GOLDEN = Path(__file__).resolve().parent / "golden"
DAYS = 15
# what each example needs: "swatplus" (and libmf6), "libmf6", "swmm"
EXAMPLES = {
    "basin": ("swatplus",),
    "surface": ("swatplus",),
    "two_way": ("swatplus",),
    "disv": ("swatplus",),
    "existing": ("swatplus",),
    "sfr": ("swatplus",),
    "lakes": ("swatplus",),
    "lakes_sfr": ("swatplus",),
    "transport": ("swatplus",),
    "nitrate": ("swatplus",),
    "salt": ("swatplus",),
    "town": ("swatplus",),
    "site": ("swatplus", "swmm"),
    "groundwater": ("libmf6",),
    "site_alone": ("swmm",),
    "site_groundwater": ("libmf6", "swmm"),
    "users_alone": (),
    "monthly": ("swatplus",),
    "site_user": ("swmm",),
    "site_reuse": ("swmm",),
    "site_watering": ("swmm",),
    "campuses": ("swatplus", "swmm"),
    "campus_handover": ("swatplus", "swmm"),
    "site_land_route": ("swmm",),
    "site_springs": ("libmf6", "swmm"),
}
# examples that need longer than DAYS to show what they test (monthly: three monthly steps; site_user: its rule acting
# on day 21 and its user's return stopping on day 25; campus_handover: its land handed over on day 31)
LONGER = {"monthly": 90, "site_user": 40, "campus_handover": 40}
# examples whose SWAT+ project a script of theirs writes first (campus_handover: its scenario table, handover.py)
PREPARE = {"campus_handover": "handover"}
PACKAGES = ("numpy", "swatplus-bmi", "modflowapi", "epaswmm-bmi", "swmm-toolkit", "flopy")
# a release compares every reference: a skip fails (BASINLEDGER_REFERENCES=strict)
STRICT = os.environ.get("BASINLEDGER_REFERENCES", "").lower() == "strict"


def locked_versions(lock: Path = ROOT / "uv.lock") -> dict[str, set[str]]:
    """The versions uv.lock pins for each package: one, or one per Python or platform where they differ (numpy 2.4
    for Python 3.11, 2.5 above it, say)."""
    out: dict[str, set[str]] = {}
    with open(lock, "rb") as f:
        for p in tomllib.load(f).get("package", []):
            if "version" in p:
                out.setdefault(p["name"], set()).add(p["version"])
    return out


def platform_key() -> str:
    return f"{sys.platform}-{platform.machine().lower()}"


def _sha256(path) -> str | None:
    if path is None:
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fingerprint() -> dict:
    """What a run's numbers depend on besides Basin Ledger: the binaries and the packages that compute."""
    from basinledger.coupling.modflow6 import find_library
    try:
        libmf6 = find_library()
    except FileNotFoundError:
        libmf6 = None
    try:
        from swatplus_bmi.bmi import find_executable
        swat = find_executable()
    except (ImportError, FileNotFoundError):
        swat = None
    versions = {}
    for p in PACKAGES:
        try:
            versions[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            versions[p] = None
    return {"platform": platform_key(), "libmf6": _sha256(libmf6), "swatplus": _sha256(swat), "packages": versions}


# what an example's numbers depend on, by what it needs: binaries and packages
DEPENDS = {"swatplus": (("swatplus",), ("swatplus-bmi",)), "libmf6": (("libmf6",), ("modflowapi", "flopy")),
           "swmm": ((), ("epaswmm-bmi", "swmm-toolkit"))}


def relevant(fp: dict, needs: tuple[str, ...]) -> dict:
    """The part of a fingerprint an example with ``needs`` depends on (SWAT+ runs need libmf6 too)."""
    needs = set(needs) | ({"libmf6"} if "swatplus" in needs else set())
    keys = {"platform"} | {k for n in needs for k in DEPENDS[n][0]}
    pkgs = {"numpy"} | {p for n in needs for p in DEPENDS[n][1]}
    return {**{k: fp.get(k) for k in sorted(keys)},
            "packages": {p: fp.get("packages", {}).get(p) for p in sorted(pkgs)}}


def fingerprint_of(name: str, meta: dict) -> dict:
    """The fingerprint ``name``'s reference was recorded with: its own, or the folder's (older records)."""
    return meta.get("fingerprints", {}).get(name) or relevant(meta["fingerprint"], EXAMPLES[name])


def differences(saved: dict, now: dict) -> list[str]:
    """What differs between a reference's fingerprint and this machine's, in what the reference records."""
    out = [f"{k}: {saved.get(k)} here {now.get(k)}" for k in ("platform", "libmf6", "swatplus")
           if k in saved and saved.get(k) != now.get(k)]
    for p, a in saved.get("packages", {}).items():
        b = now["packages"].get(p)
        if a != b:
            out.append(f"{p} {a}, here {b}")
    return out


def run(name: str, days: int, runs: Path) -> dict[str, np.ndarray]:
    """One example's ledger and series, ``days`` days, in ``runs``."""
    from basinledger import config as C
    from basinledger.driver import Basin
    if name in PREPARE:
        import importlib
        sys.path.insert(0, str(EXAMPLES_DIR))
        try:
            importlib.import_module(PREPARE[name]).write()
        finally:
            sys.path.remove(str(EXAMPLES_DIR))
    cfg = C.load(EXAMPLES_DIR / f"{name}.toml")
    cfg.run_folder = runs
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days)
        try:
            b.run()
        finally:
            b.finalize()
    out = {f"ledger|{k}": np.asarray(v, float) for k, v in b.ledger.table().items()}
    out.update({f"series|{k}": np.asarray(v, float) for k, v in b.series.items()})
    return out


def compare(want: dict, got: dict) -> list[str]:
    """Every column missing, added or different (not identical to the byte, NaN equal to NaN)."""
    out = [f"{k}: only in the reference" for k in sorted(set(want) - set(got))]
    out += [f"{k}: not in the reference" for k in sorted(set(got) - set(want))]
    for k in sorted(set(want) & set(got)):
        a, b = want[k], got[k]
        if a.shape != b.shape:
            out.append(f"{k}: {a.shape[0]} days, now {b.shape[0]}")
        elif not np.array_equal(a, b, equal_nan=True):
            d = np.nanmax(np.abs(a - b))
            out.append(f"{k}: differs by up to {d:.6g} (day {int(np.nanargmax(np.abs(a - b)))})")
    return out


def folder() -> Path:
    return GOLDEN / platform_key()


def load(name: str) -> tuple[dict, dict] | None:
    """The reference for ``name`` on this platform, and its fingerprint, or None."""
    f, meta = folder() / f"{name}.npz", folder() / "meta.json"
    if not (f.exists() and meta.exists()):
        return None
    with np.load(f) as z:
        data = {k: z[k] for k in z.files}
    return data, json.loads(meta.read_text())


def days_of(name: str, meta: dict | None = None) -> int:
    """How many days ``name``'s reference runs."""
    if meta is not None:
        return meta.get("days_of", {}).get(name, meta["days"])
    return LONGER.get(name, DAYS)


def save(names: list[str], days: int = DAYS, runs: Path | None = None):
    import tempfile
    d = folder()
    d.mkdir(parents=True, exist_ok=True)
    meta_file = d / "meta.json"
    meta = json.loads(meta_file.read_text()) if meta_file.exists() else {}
    fp = fingerprint()
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                            text=True).stdout.strip()
    with tempfile.TemporaryDirectory() as tmp:
        for name in names:
            data = run(name, LONGER.get(name, days), runs or Path(tmp))
            np.savez_compressed(d / f"{name}.npz", **{k: v for k, v in data.items()})
            print(f"{name}: saved {len(data)} columns", flush=True)
    meta.update({"days": days, "recorded_at": commit})
    meta.setdefault("fingerprints", {}).update({n: relevant(fp, EXAMPLES[n]) for n in names})
    meta.setdefault("days_of", {}).update({n: LONGER[n] for n in names if n in LONGER})
    meta.setdefault("examples", {}).update({n: commit for n in names})
    meta_file.write_text(json.dumps(meta, indent=2) + "\n")


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("save", "compare"):
        raise SystemExit(__doc__)
    names = sys.argv[2].split(",") if len(sys.argv) > 2 else list(EXAMPLES)
    unknown = sorted(set(names) - set(EXAMPLES))
    if unknown:
        raise SystemExit(f"unknown examples {unknown}; known: {', '.join(EXAMPLES)}")
    if sys.argv[1] == "save":
        save(names)
        return
    import tempfile
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        for name in names:
            ref = load(name)
            if ref is None:
                print(f"{name}: no reference on {platform_key()}")
                continue
            stale = differences(fingerprint_of(name, ref[1]), fingerprint())
            if stale:
                print(f"{name}: recorded on other builds ({'; '.join(stale)})")
                continue
            diff = compare(ref[0], run(name, days_of(name, ref[1]), Path(tmp)))
            bad += bool(diff)
            print(f"{name}: " + ("identical" if not diff else "DIFFERS\n  " + "\n  ".join(diff[:10])), flush=True)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()

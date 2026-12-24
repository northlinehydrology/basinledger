"""Stage RESPEC's HSPF standard test models for the HSPF example into the cache ({cache}/hspf/standard), outside git.

    uv run python examples/hspf/build.py

RESPEC's standard tests come with HSPF's source, which hspf-bmi's build downloads and checks (`hspf-bmi build`, or
tools/build_hspf.sh in an hspf-bmi checkout). The build is looked for in ``$HSPFBMI_HOME`` (hspf-bmi's own home, where
`hspf-bmi build` writes) and then in ``~/repos/hspf-bmi/build`` (a checkout's). It holds stock HSPF, the stepping build
the slot runs, HSPF's message file and the source with its tests.

The tests share one WDM file, and each reads what the ones before it wrote, so TEST10 runs on the files TEST01 to
TEST03 leave: this runs them with stock HSPF, as hspf-bmi's own tests do. The UCIs name their data files in lower case
and the files are in upper case (written on Windows, which ignores case), so the data files are copied under the
UCIs' names. Nothing in the models is changed.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from basinledger.config import cache_dir

EXE = ".exe" if os.name == "nt" else ""


def build_dir() -> Path:
    """hspf-bmi's build: $HSPFBMI_HOME (or hspf-bmi's default home), else a checkout's build/."""
    from hspf_bmi.build import home

    for b in (home(), Path.home() / "repos" / "hspf-bmi" / "build"):
        if (b / "stock" / f"hspf{EXE}").is_file() and (b / "step" / f"hspf{EXE}").is_file():
            return b
    raise SystemExit("no HSPF build: run `hspf-bmi build` (or set HSPFBMI_HOME to a build with stock/, step/ and "
                     "src/)")


def stage(dest: Path, build: Path) -> Path:
    base = next((build / "src").glob("FORTRAN-*")) / "test" / "hspf" / "standard" / "Base"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for f in base.iterdir():
        if f.suffix.upper() == ".UCI":
            shutil.copy2(f, dest / f.name)
        elif f.suffix.upper() in (".WDM", ".DSS") or re.match(r"TEST\d\dDT\.", f.name, re.I):
            shutil.copy2(f, dest / f.name.lower())
    shutil.copy2(build / "hspfmsg.wdm", dest / "hspfmsg.wdm")
    for t in ("01", "02", "03"):
        # HSPF's batch program reads the UCI's name from standard input
        p = subprocess.run([str(build / "stock" / f"hspf{EXE}")], cwd=dest, input=f"TEST{t}.UCI\n", text=True,
                           capture_output=True, timeout=600)
        if p.returncode != 0:
            raise SystemExit(f"stock HSPF failed on TEST{t}.UCI: {p.stdout[-2000:]}")
    for f in [*dest.glob("test0[123].ech"), dest / "error.fil"]:
        f.unlink(missing_ok=True)
    return dest


def main() -> int:
    dest = stage(cache_dir() / "hspf" / "standard", build_dir())
    print(f"staged {dest} (TEST10.UCI runs on it)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

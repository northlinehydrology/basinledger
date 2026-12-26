"""Stage RESPEC's HSPF standard test models for the HSPF example into the cache ({cache}/hspf/standard), outside git.

    uv run python examples/hspf/build.py

RESPEC's standard tests come with HSPF's source, which hspf-bmi's build downloads and checks (`hspf-bmi build`, or
tools/build_hspf.sh in an hspf-bmi checkout). The build is looked for in ``$HSPFBMI_HOME`` (hspf-bmi's own home, where
`hspf-bmi build` writes) and then in ``~/repos/hspf-bmi/build`` (a checkout's). It holds stock HSPF, the stepping build
the slot runs, HSPF's message file and the source with its tests.

The tests share one WDM file, and each reads what the ones before it wrote, so TEST10 runs on the files TEST01 to
TEST03 leave: this runs them with stock HSPF, as hspf-bmi's own tests do. The UCIs name their data files in lower case
and the files are in upper case (written on Windows, which ignores case), so the data files are copied under the
UCIs' names. Nothing in TEST10 is changed.

For MODFLOW 6 beside HSPF (hspf_mf6.toml), it also writes TEST10GW.UCI, TEST10 made ready for the links in
docs/design/hspf-slot.md as a study would make its own UCI ready: DEEPFR 1 and no starting active groundwater, so all
of the pervious segment's inflow to groundwater goes to MODFLOW 6 and HSPF has no baseflow of its own (choice 3); a
second exit on reach 5 whose demand is OUTDGT(2), for MODFLOW 6's losses (ODGTFG 2, as hspf-bmi's DEMAND10); and an
EXT SOURCES entry into reach 5's IVOL with a factor of 0, for its gains (hspf-bmi sets it through the entry).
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


GAINS = "WDM    140 CLND     ENGL           0.0SAME RCHRES   5     INFLOW IVOL\n"


def _set(line: str, end: int, value: str) -> str:
    """``line`` with the field of ten columns ending at ``end`` set to ``value``, right-aligned."""
    return line[:end - 10].ljust(end - 10) + value.rjust(10) + line[end:]


def coupled(dest: Path) -> Path:
    """TEST10GW.UCI beside TEST10.UCI in ``dest``: TEST10 ready for MODFLOW 6 (the module's docstring)."""
    lines = (dest / "TEST10.UCI").read_text().replace("test10.", "test10gw.").split("\n")

    def row(after: str, start: str) -> int:
        i = lines.index(next(ln for ln in lines if ln.strip() == after))
        return next(j for j in range(i, len(lines)) if lines[j].startswith(start))

    j = row("PWAT-PARM3", "    1  ")
    lines[j] = _set(lines[j], 60, "1.0")         # DEEPFR
    j = row("PWAT-STATE1", "    1  ")
    lines[j] = _set(lines[j], 70, "0.0")         # AGWS
    j = next(i for i, ln in enumerate(lines) if ln.startswith("    5     LOWER KITTLE CREEK"))
    assert lines[j][34] == "1"                    # NEXITS
    lines[j] = lines[j][:34] + "2" + lines[j][35:]
    j = next(i for i, ln in enumerate(lines) if ln.startswith("    2    5      1  1  1    4"))
    own = list(("    5     " + lines[j][10:]).ljust(78))
    own[50] = "2"                                 # ODGTFG of exit 2, column 51
    lines[j:j + 1] = ["    2    4" + lines[j][10:], "".join(own).rstrip()]
    text = "\n".join(lines).replace("END EXT SOURCES", GAINS + "END EXT SOURCES", 1)
    (dest / "TEST10GW.UCI").write_text(text)
    return dest / "TEST10GW.UCI"


def main() -> int:
    dest = stage(cache_dir() / "hspf" / "standard", build_dir())
    coupled(dest)
    print(f"staged {dest} (TEST10.UCI and TEST10GW.UCI run on it)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

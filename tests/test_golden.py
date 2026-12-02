"""Every synthetic example's ledger and series, identical to the byte to its reference (tests/golden.py).

A change meant to leave the numbers alone must pass this as it stands. A change meant to move them records the
references again, in a commit of its own that says why. References are per platform and per build: where this
machine's builds differ from the ones recorded, the test skips and names what differs; with
BASINLEDGER_REFERENCES=strict (a release) every skip fails.
"""

from __future__ import annotations

import json

import pytest

import golden


def _skip(why: str):
    if golden.STRICT:
        pytest.fail(f"{why} (BASINLEDGER_REFERENCES=strict: a release compares every reference)", pytrace=False)
    pytest.skip(why)


def test_references_on_the_locked_packages():
    """Every reference was recorded on the package versions uv.lock pins, and every example has one: a dependency
    bumped without recording the references again fails here, on every platform, though the byte comparison itself
    skips where the binaries differ."""
    locked = golden.locked_versions()
    stale, missing = [], []
    for meta_file in sorted(golden.GOLDEN.glob("*/meta.json")):
        meta = json.loads(meta_file.read_text())
        plat = meta_file.parent.name
        missing += [f"{plat}/{n}" for n in golden.EXAMPLES if n not in meta.get("examples", {})]
        for name in meta.get("examples", {}):
            for pkg, v in golden.fingerprint_of(name, meta).get("packages", {}).items():
                if pkg in locked and v not in locked[pkg]:
                    stale.append(f"{plat}/{name}: {pkg} {v}, uv.lock {' or '.join(sorted(locked[pkg]))}")
    assert not missing, "examples with no reference: " + ", ".join(missing)
    assert not stale, ("references recorded on other package versions than uv.lock's; record them again "
                       "(tests/golden.py save) and check what changed:\n  " + "\n  ".join(stale))


@pytest.mark.slow
@pytest.mark.parametrize("name", list(golden.EXAMPLES))
def test_identical_to_the_reference(name, request, tmp_path):
    needs = golden.EXAMPLES[name]
    try:
        if "swatplus" in needs:
            request.getfixturevalue("swatplus")
        elif "libmf6" in needs:
            request.getfixturevalue("libmf6")
        if "swmm" in needs:
            pytest.importorskip("epaswmm_bmi")
    except pytest.skip.Exception as e:
        _skip(f"{name} can't run here: {e.msg}")
    ref = golden.load(name)
    if ref is None:
        _skip(f"no reference for {name} on {golden.platform_key()}: uv run python tests/golden.py save {name}")
    want, meta = ref
    differs = golden.differences(golden.fingerprint_of(name, meta), golden.fingerprint())
    if differs:
        _skip(f"the references were recorded on other builds ({'; '.join(differs)}): record them again on "
              "this machine to compare to the byte")
    diff = golden.compare(want, golden.run(name, golden.days_of(name, meta), tmp_path))
    assert not diff, f"{name} differs from its reference (recorded at {meta['examples'].get(name)}):\n  " + \
        "\n  ".join(diff[:20])

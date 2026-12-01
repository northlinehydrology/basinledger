"""Every synthetic example's ledger and series, identical to the byte to its reference (tests/golden.py).

A change meant to leave the numbers alone must pass this as it stands. A change meant to move them records the
references again, in a commit of its own that says why. References are per platform and per build: where this
machine's builds differ from the ones recorded, the test skips and names what differs.
"""

from __future__ import annotations

import pytest

import golden


@pytest.mark.slow
@pytest.mark.parametrize("name", list(golden.EXAMPLES))
def test_identical_to_the_reference(name, request, tmp_path):
    needs = golden.EXAMPLES[name]
    if "swatplus" in needs:
        request.getfixturevalue("swatplus")
    elif "libmf6" in needs:
        request.getfixturevalue("libmf6")
    if "swmm" in needs:
        pytest.importorskip("epaswmm_bmi")
    ref = golden.load(name)
    if ref is None:
        pytest.skip(f"no reference for {name} on {golden.platform_key()}: uv run python tests/golden.py save {name}")
    want, meta = ref
    differs = golden.differences(golden.fingerprint_of(name, meta), golden.fingerprint())
    if differs:
        pytest.skip(f"the references were recorded on other builds ({'; '.join(differs)}): record them again on "
                    "this machine to compare to the byte")
    diff = golden.compare(want, golden.run(name, golden.days_of(name, meta), tmp_path))
    assert not diff, f"{name} differs from its reference (recorded at {meta['examples'].get(name)}):\n  " + \
        "\n  ".join(diff[:20])

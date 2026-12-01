"""Pleasant Lake (Fienen, Haserodt and Leaf, 2021, doi:10.5066/P9BVFSGJ) at its own steps: a published MODFLOW 6
model, a parent and its LGR inset, run as given through Basin Ledger with no surface model (examples/central-sands).

- As given, Basin Ledger's run is MODFLOW 6's own: the heads after the steady day and three months of five growing
  steps each are identical to the byte to MODFLOW 6 run alone through the same steps.
- With a water user pumping a new well in the inset, the user's water is held each day and pumped at each month's
  end as the month's mean rate: the well delivers each month what the user asked, and the heads draw down around it.

Skipped until the model is fetched (``uv run python examples/central-sands/fetch.py``).
"""

from __future__ import annotations

import importlib.util
import shutil
import warnings

import numpy as np
import pytest

from basinledger import config as C
from conftest import ROOT, RUNS

spec = importlib.util.spec_from_file_location("central_sands_fetch", ROOT / "examples" / "central-sands" / "fetch.py")
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)
pytestmark = [pytest.mark.slow,
              pytest.mark.skipif(not (F.workspace() / "mfsim.nam").exists(),
                                 reason="Pleasant Lake not fetched: uv run python examples/central-sands/fetch.py")]
EX = ROOT / "examples" / "central-sands"
DAYS = 92


def run(name):
    from basinledger.driver import Basin
    cfg = C.load(EX / f"{name}.toml")
    cfg.run_folder = RUNS
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=f"pleasant-{name}")
        try:
            b.run()
            heads = [v.head().copy() for v in b.mf6.views]
        finally:
            b.finalize()
    return b, heads


@pytest.fixture(scope="module")
def as_given(libmf6):
    return run("pleasant")


def test_as_given_is_modflow_6s_own(as_given, libmf6):
    from basinledger.coupling.modflow6 import Modflow6
    b, heads = as_given
    assert b.mf6_steps[:4] == [1, 31, 29, 31] and b.ledger.days == DAYS
    import json
    summary = json.loads((b.write_outputs(RUNS / "pleasant-outputs") / "summary.json").read_text())
    assert summary["modflow6_closure_rtol"] == 1e-4               # the looser closure, stated
    t = b.ledger.table()
    assert np.nonzero(~np.isnan(t["groundwater:storage_release"]))[0].tolist() == [0, 31, 60, 91]
    ws = RUNS / "pleasant-alone"
    if ws.exists():
        shutil.rmtree(ws)
    shutil.copytree(F.workspace(), ws)
    mf = Modflow6(ws, "plsnt_lgr_parent")
    try:
        inset = mf.view("plsnt_lgr_inset")
        while mf.time < DAYS - 1e-9:
            mf.prepare_step()
            mf.solve_day()
        alone = [mf.head().copy(), inset.head().copy()]
    finally:
        mf.finalize()
    for a, h in zip(alone, heads):
        np.testing.assert_array_equal(a, h)


def test_a_user_on_its_own_steps(as_given):
    b, heads = run("pleasant_user")
    t = b.ledger.table()
    asked = t["user:plant:withdrawal"]
    delivered = t["route:well:pw1:delivered"]
    for month in (slice(0, 1), slice(1, 32), slice(32, 61), slice(61, 92)):
        assert np.nansum(delivered[month]) == pytest.approx(np.sum(asked[month]), rel=1e-9)
    assert abs(np.nansum(t["route:well:pw1:held_change"])) < 1e-6
    # drawn down at the well's cell, against the model as given
    inset = b.mf6.views[1]
    node = inset.node(2, 20, 100)
    assert as_given[1][1][node] - heads[1][node] > 0.0

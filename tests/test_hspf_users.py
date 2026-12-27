"""Users on HSPF's reaches (docs/design/hspf-slot.md, link 4 and choice 7; coupling/hspf.py, routes.py).

Needs hspf-bmi's HSPF build, as tests/test_hspf.py does. A synthetic user draws 0.05 m3 s-1 from reach 5 of TEST10GW
through its demand exit (hspf:5:2) and returns what it doesn't consume through the reach's inflow entry (hspf:5).
What it holds: the demand exit gives at most what the user asked, and what it gave is the user's withdrawal; the
user's day is scaled by that share, so it never returns water it didn't get; the return HSPF added to reach 5 is
the links' (their pair closes every day); and what the demand exit took leaves HSPF in its whole balance.
"""

from __future__ import annotations

import shutil
import warnings

import numpy as np
import pytest

from basinledger import config as C
from conftest import ROOT, RUNS
from test_hspf_mf6 import staged  # noqa: F401  (the fixture: TEST10 and TEST10GW staged)

TEXT = """name = "hspf-users"
[run]
folder = "runs"
start = 1976-01-01
days = 90

[hspf]
uci = "{uci}"
outlets = {{5 = "outfall:creek"}}
deep = "offsite:deep"

[[users]]
name = "plant"
component = "basinledger.testing:SyntheticUser"
config = "user.toml"
withdrawal = "hspf:5:2"
return = "hspf:5"
"""


@pytest.fixture(scope="module")
def run(staged, tmp_path_factory):  # noqa: F811
    from basinledger.driver import Basin
    d = tmp_path_factory.mktemp("users")
    shutil.copy(ROOT / "examples" / "hec" / "user.toml", d / "user.toml")
    (d / "basin.toml").write_text(TEXT.format(uci=(staged / "TEST10GW.UCI").as_posix()))
    cfg = C.load(d / "basin.toml")
    cfg.run_folder = RUNS
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="hspf-users")
    try:
        b.run()
    finally:
        b.finalize()
    return b


def _t(b, k):
    return np.asarray(b.ledger.table()[k], float)


@pytest.mark.slow
def test_a_user_draws_from_a_demand_exit_and_returns_to_an_inflow(run):
    asked, got = _t(run, "route:hspf:5:2:requested"), _t(run, "route:hspf:5:2:delivered")
    assert asked.sum() > 0 and got.sum() > 0
    assert np.all(got <= asked * (1 + 1e-6) + 1e-6)
    assert np.array_equal(_t(run, "hspf:routes:out"), got)
    back = _t(run, "route:hspf:5:delivered")
    assert back.sum() > 0 and np.array_equal(_t(run, "hspf:routes:in"), back)
    assert back.sum() < got.sum()           # it consumes 70% of what it got, and returns no more than the rest
    assert np.all(_t(run, "hspf:links:excess") == 0.0)


@pytest.mark.slow
def test_a_short_day_scales_the_user(run):
    """Where reach 5 couldn't give all the user asked, its day is scaled by the share given."""
    asked, got = _t(run, "route:hspf:5:2:requested"), _t(run, "route:hspf:5:2:delivered")
    short = got < asked * (1 - 1e-6)
    assert short.any(), "the reach never ran short in the window: the test shows nothing"
    share = _t(run, "user:plant:delivered_share")
    assert np.allclose(share[short], got[short] / asked[short], rtol=1e-9)
    assert np.all(_t(run, "user:plant:unmet")[short] > 0)
    # held overnight: what it sends back each day is no more than what it got, less what it consumed
    assert _t(run, "user:plant:return_sent").sum() <= 0.3 * got.sum() * (1 + 1e-9)


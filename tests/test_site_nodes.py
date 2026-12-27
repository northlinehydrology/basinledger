"""Water into a SWMM site's nodes, and its state for the rules (docs/components-and-links.md, round B; routes.py,
``swmm:<site>:<node>``), on examples/synthetic/site_user.toml: the campus alone, a user returning its water to
junction J3, and a rule reading the campus's outfall.

- Every day what the user returned is what SWMM took plus what its ramp left on the way at midnight, held to half a
  routing step times the change of rate; what SWMM took is SWMM's own external inflow.
- With a fixed routing step the water on the way is exactly half a step times the change, so over a run that ends at a
  rate of zero it sums to zero. With a variable step it is booked as SWMM took it, within the bound.
- Several routes into one site need a fixed step. Beside the .inp's own external inflows a route's part is its
  request less its ramp's, and the .inp's own are the rest of SWMM's external inflow (with a variable step, where
  epaswmm-bmi times the routing step after the set). A node SWMM doesn't have and a withdrawal from a junction are
  refused.
- A rule reads the site's state at the end of yesterday, and each storage unit's depth goes to the outputs.
"""

from __future__ import annotations

import dataclasses
import warnings

import numpy as np
import pytest

pytest.importorskip("epaswmm_bmi")

from basinledger import config as C  # noqa: E402
from conftest import ROOT, RUNS  # noqa: E402

EX = ROOT / "examples" / "synthetic"
INP = EX / "site" / "campus.inp"
R = "route:swmm:campus:J3:"
DAYS = 40
STEP = 15.0                     # the campus's ROUTING_STEP, s (fixed; the variable copy's longest step)


def load(**changes):
    cfg = C.load(EX / "site_user.toml")
    cfg.run_folder = RUNS
    for k, v in changes.items():
        setattr(cfg, k, v)
    return cfg


def inp(tmp_path, old, new):
    text = INP.read_text()
    assert old in text, old
    p = tmp_path / "campus.inp"
    p.write_text(text.replace(old, new))
    return p


def variable(tmp_path):
    """The campus with a variable routing step, as SWMM's own .inp files often have it: allowed without MODFLOW 6,
    where no unit's seepage goes cell by cell."""
    return inp(tmp_path, "VARIABLE_STEP        0\n", "VARIABLE_STEP        0.75\n")


def start(cfg, name):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Basin(cfg, run=name)


def run(cfg, name):
    b = start(cfg, name)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            b.run()
    finally:
        b.finalize()
    return b


@pytest.fixture(scope="module")
def site_user(tmp_path_factory):
    return run(load(sites=[dataclasses.replace(load().sites[0], inp=variable(tmp_path_factory.mktemp("variable")))]),
               "site-user")


# ---------- the water in ----------
def test_what_the_user_returned_is_what_swmm_took_and_what_is_on_the_way(site_user):
    t = site_user.ledger.table()
    returned = t["user:plant:return"]
    np.testing.assert_allclose(t[R + "requested"], returned, rtol=1e-12)
    np.testing.assert_allclose(t[R + "requested"], t[R + "delivered"] + t[R + "carried"], rtol=1e-12, atol=1e-9)
    np.testing.assert_array_equal(t[R + "delivered"], t["site:campus:external_inflow"])   # SWMM's own
    q = t[R + "requested"] / 86400.0
    change = np.diff(np.concatenate([[0.0], q]))
    assert np.all(np.abs(t[R + "carried"]) <= np.abs(change) * STEP / 2 + 1e-6)
    assert t[R + "requested"][:24].min() > 0 and t[R + "requested"][24:].max() == 0      # the phase ends Jan 25


def test_a_fixed_step_carries_exactly_half_a_step(tmp_path):
    b = run(load(), "site-user-fixed")
    t = b.ledger.table()
    q = t[R + "requested"] / 86400.0
    change = np.diff(np.concatenate([[0.0], q]))
    np.testing.assert_allclose(t[R + "carried"], change * STEP / 2, rtol=0, atol=1e-8)   # SWMM's rounding
    assert abs(t[R + "carried"].sum()) < 1e-8                       # ends at a rate of zero: nothing left on the way
    assert t[R + "delivered"].sum() == pytest.approx(t[R + "requested"].sum(), abs=1e-8)


def test_two_routes_need_a_fixed_step_and_close_on_swmms_total(tmp_path):
    cfg = load()
    second = dataclasses.replace(cfg.users[0], name="mill", returns="swmm:campus:J1")
    cfg.users = [cfg.users[0], second]
    cfg.rules = []
    fixed = cfg.sites
    cfg.sites = [dataclasses.replace(fixed[0], inp=variable(tmp_path))]
    with pytest.raises(ValueError, match="need a fixed routing step"):
        start(cfg, "site-two-routes-variable").finalize()
    cfg.sites = fixed
    b = run(cfg, "site-two-routes")
    t = b.ledger.table()
    both = t[R + "delivered"] + t["route:swmm:campus:J1:delivered"]
    np.testing.assert_allclose(both, t["site:campus:external_inflow"], rtol=1e-9, atol=1e-6)


# ---------- refused ----------
def test_a_route_needs_a_node():
    from basinledger.ledger import Ledger
    from basinledger.routes import Router
    with pytest.raises(ValueError, match=r"swmm:<site>:<node>"):
        Router(None, None, {}, Ledger()).check("swmm:campus")


def test_a_node_swmm_doesnt_have_is_refused():
    cfg = load()
    cfg.users[0].returns = "swmm:campus:J9"
    with pytest.raises(KeyError, match="has no node 'J9'"):
        start(cfg, "site-no-node").finalize()


def test_a_withdrawal_from_a_junction_is_refused():
    """A user draws only from a storage unit the site lists in withdrawals (test_site_withdrawal.py)."""
    cfg = load()
    cfg.users[0].withdrawal = "swmm:campus:J3"
    cfg.users[0].returns = "outfall:plant"
    with pytest.raises(ValueError, match="draw only from the storage units"):
        start(cfg, "site-withdraw").finalize()


# ---------- beside the .inp's own external inflows ----------
OWN = 0.001 * 0.3048 ** 3 / 0.02832 * 86400.0      # the .inp's 0.001 CMS at J1 over a day, m3 as SWMM takes it


def own_inflows(tmp_path, variable_step=False):
    p = inp(tmp_path, "[DWF]", "[INFLOWS]\nJ1 FLOW \"\" FLOW 1.0 1.0 0.001\n\n[DWF]")
    if variable_step:
        p.write_text(p.read_text().replace("VARIABLE_STEP        0\n", "VARIABLE_STEP        0.75\n"))
    return load(sites=[dataclasses.replace(load().sites[0], inp=p)])


def test_a_route_beside_the_inps_own_external_inflows(tmp_path):
    """SWMM reports one external inflow. The route's part is its request less half a routing step of its change of
    rate, and the rest is the .inp's own: every day the water of its constant inflow, which nothing here computed
    from the route."""
    b = run(own_inflows(tmp_path), "site-own-inflows")
    t = b.ledger.table()
    own = t["site:campus:external_inflow:own"]
    np.testing.assert_allclose(own[1:], OWN, rtol=1e-9, atol=1e-6)
    assert own[0] == pytest.approx(OWN * (1 - STEP / 2 / 86400.0), rel=1e-9)        # its first step ramps in
    np.testing.assert_allclose(t["site:campus:external_inflow"], own + t[R + "delivered"], rtol=1e-9, atol=1e-6)
    change = np.diff(np.concatenate([[0.0], t[R + "requested"] / 86400.0]))
    np.testing.assert_allclose(t[R + "carried"], change * STEP / 2, rtol=0, atol=1e-8)
    assert t[R + "requested"][:24].min() > 0 and t[R + "delivered"].sum() == pytest.approx(t[R + "requested"].sum(),
                                                                                         abs=1e-8)


def test_a_route_beside_own_inflows_with_a_variable_step(tmp_path):
    """With a variable routing step the route's ramp is the step SWMM took after the set, which epaswmm-bmi times
    (after 0.6.0, on Linux and macOS). Where it doesn't, the run is refused and says what to do."""
    cfg = own_inflows(tmp_path, variable_step=True)
    from epaswmm_bmi import added
    if not hasattr(added, "steps_library") or added.steps_library()[1]:
        with pytest.raises(ValueError, match=r"beside its .inp's own external inflows \(.INFLOWS.\), and its routing "
                                             r"step varies .*or use a fixed routing step"):
            start(cfg, "site-own-inflows-variable").finalize()
        return
    t = run(cfg, "site-own-inflows-variable").ledger.table()
    own = t["site:campus:external_inflow:own"]
    np.testing.assert_allclose(own[1:], OWN, rtol=1e-9, atol=1e-6)
    np.testing.assert_allclose(t["site:campus:external_inflow"], own + t[R + "delivered"], rtol=1e-9, atol=1e-6)
    assert np.all(t[R + "carried_excess"] < 1e-8)


# ---------- its state ----------
def test_a_rule_reads_the_sites_state(site_user):
    t = site_user.ledger.table()
    high = t["site:campus:outfall:OUT1"] > 250.0
    acted = t["rule:outfall high:active"] > 0
    np.testing.assert_array_equal(acted[1:], high[:-1])            # the day after
    assert acted.sum() >= 1
    day = int(np.nonzero(acted)[0][0])
    assert t["user:plant:withdrawal"][day] == pytest.approx(0.002 * 86400.0, rel=1e-9)


def test_storage_depth_in_the_outputs(site_user):
    depth = np.array(site_user.series["site:campus:depth:ST1"])
    assert len(depth) == DAYS and np.all(depth >= 0)


def test_unknown_site_state_is_refused():
    from basinledger.rules import State
    s = State(day=1, flows={}, head_at=None, sites={"campus:flooding": 0.0})
    with pytest.raises(KeyError, match="no site state 'campus:storage:X'"):
        s.site("campus:storage:X", "r")


# ---------- finalize ----------
class FailingUser:
    """The synthetic user whose finalize raises."""

    def __new__(cls):
        from basinledger.testing import SyntheticUser

        class _User(SyntheticUser):
            def finalize(self):
                raise RuntimeError("the user's finalize failed")
        return _User()


def test_a_failing_finalize_closes_the_site_too():
    """One model's finalize that raises doesn't leave the others open: SWMM allows one model per process, so a site
    left open would refuse the next run's."""
    cfg = load()
    cfg.users[0].component = "test_site_nodes:FailingUser"
    b = start(cfg, "site-failing-finalize")
    with pytest.raises(RuntimeError, match="the user's finalize failed"):
        b.finalize()
    start(load(), "site-after-failing-finalize").finalize()        # the site was closed: a new one starts

"""The stream exchange's link checked over the run (Basin.check_link), on a ledger written by hand: no models needed.

A loss SWAT+ couldn't supply is owed and carried into the channel's next due (driver._enter_exchange), so over a run
MODFLOW 6's exchange = SWAT+'s applied + what is in transit at the end. The check fails a run whose accounts don't add
up, or whose channels owe the aquifer more at the end than ``[exchange] owed_tolerance`` of their losses.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from basinledger.driver import Basin
from basinledger.ledger import Ledger, LinkNotClosed


class _Run:
    """What Basin.link_report reads of a run: its ledger, the exchange, tomorrow's due and the [exchange] table."""
    link_report = Basin.link_report
    check_link = Basin.check_link

    def __init__(self, ledger, due, **exchange):
        self.ledger, self.due = ledger, due
        self.exchange = object()
        self.cfg = SimpleNamespace(exchange=exchange)


def _carried(x: np.ndarray, flow: np.ndarray) -> tuple[Ledger, float]:
    """One channel's days as the driver books them: MODFLOW 6's exchange ``x`` (positive to the stream) due the next
    day less what was owed, SWAT+ supplying a loss from that day's ``flow`` only. Returns the ledger and the due in
    transit at the end."""
    L = Ledger()
    due = 0.0
    k = "exchange:c:"
    for d in range(len(x)):
        applied = due if due >= 0 else -min(-due, flow[d])
        short = applied - due if due < 0 else 0.0
        for a, v in (("due", due), ("applied", applied), ("shortfall", -short), ("owed", short), ("to_stream", x[d])):
            L.enter(k + a, v)
        due = x[d] - short
        L.close_day()
    return L, due


def test_carried_losses_close_the_link():
    """A losing spell longer than the channel's flow: each day's unsupplied loss is owed, paid when the flow
    returns, and the run's accounts add up."""
    x = np.array([5.0, -8.0, -8.0, -6.0, 3.0, 10.0, 10.0, -2.0, 4.0, 4.0])
    flow = np.array([9.0, 9.0, 3.0, 2.0, 1.0, 0.0, 12.0, 12.0, 12.0, 12.0])
    L, due = _carried(x, flow)
    t = L.table()
    assert t["exchange:c:owed"].max() > 0
    r = _Run(L, {"c": due}).link_report()
    assert r["residual_m3"] == pytest.approx(0.0, abs=1e-12)
    assert r["to_stream_m3"] == pytest.approx(r["applied_m3"] + r["in_transit_m3"])
    assert r["losses_m3"] == pytest.approx(24.0)
    assert r["owed_m3"] == 0.0
    _Run(L, {"c": due}).check_link()


def test_a_shortfall_kept_by_the_aquifer_fails():
    """The leak before Dec 8, 2026: the loss SWAT+ couldn't supply booked as a shortfall and dropped, not carried. The
    accounts balance every day and not over the run."""
    L = Ledger()
    k = "exchange:c:"
    x = [-8.0, -8.0, 2.0]
    due = 0.0
    for d, f in enumerate([9.0, 3.0, 3.0]):
        applied = due if due >= 0 else -min(-due, f)
        short = applied - due if due < 0 else 0.0
        for a, v in (("due", due), ("applied", applied), ("shortfall", -short), ("owed", 0.0), ("to_stream", x[d])):
            L.enter(k + a, v)
        due = x[d]  # dropped: not carried
        L.close_day()
    with pytest.raises(LinkNotClosed, match="no model accounts for"):
        _Run(L, {"c": due}).check_link()


def test_a_debt_piling_up_fails():
    """A channel that loses more than it carries day after day (no supply limit) piles up a debt beyond its largest
    day's loss; a run that ends so, beyond owed_tolerance of what the link exchanged, fails naming the channel. A
    looser tolerance, set in the study's TOML where everyone sees it, lets it pass."""
    x = np.array([-50.0, -50.0, -50.0])
    flow = np.array([10.0, 10.0, 10.0])
    L, due = _carried(x, flow)
    r = _Run(L, {"c": due}).link_report()
    assert r["owed_m3"] == pytest.approx(80.0)  # day 2: 40 owed from day 1 plus 50 due, 10 of it supplied
    assert r["owed_beyond_a_day_m3"] == pytest.approx(30.0)  # beyond its largest day's loss, 50
    assert r["owing"] == {"c": {"owed_m3": pytest.approx(80.0), "largest_day_loss_m3": 50.0}}
    with pytest.raises(LinkNotClosed, match=r"owe the aquifer 80 m3.*30 m3 of it beyond.*most: c 80"):
        _Run(L, {"c": due}).check_link()
    _Run(L, {"c": due}, owed_tolerance=0.2).check_link()


def test_owing_the_last_days_loss_is_transit():
    """A channel that lost on its last day of flow and has been dry since owes that day's loss at the run's end: the
    lag's own transit, which the next flow pays, so the run passes however short it is."""
    x = np.array([-0.1, -30.0, -0.1, -0.1])
    flow = np.array([0.0, 40.0, 0.0, 0.0])
    L, due = _carried(x, flow)
    r = _Run(L, {"c": due}).link_report()
    assert r["owed_m3"] == pytest.approx(30.1) and r["owed_beyond_a_day_m3"] == pytest.approx(0.1)
    _Run(L, {"c": due}, owed_tolerance=0.0).check_link()


def test_no_exchange_no_check():
    run = _Run(Ledger(), {})
    run.exchange = None
    assert run.link_report() is None
    run.check_link()

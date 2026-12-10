"""A package's well entries set in one call (design 0028, B12): the router reads each package's nodes once, writes its
Q once a day and reads its simulated flows once, so a day costs the entries, not their square (``set_well`` per entry
rewrote the whole array each time: tens of thousands of home wells ran at minutes a day). The rates are those set one
by one; on a MODFLOW 6 run the result is unchanged to the bit."""

from __future__ import annotations

import time
from collections import Counter

import numpy as np
import pytest

from basinledger.coupling.modflow6 import entries_at
from basinledger.ledger import Ledger
from basinledger.routes import Router


class FakeModflow:
    """A WEL package per name, its entries at the given nodes, counting reads and writes of Q and SIMVALS."""

    def __init__(self, packages: dict[str, np.ndarray]):
        self.nodes = {p: np.asarray(n) for p, n in packages.items()}
        self.q = {p: np.zeros(len(n)) for p, n in packages.items()}
        self.calls = Counter()

    def package_nodes(self, p):
        self.calls["nodes", p] += 1
        return self.nodes[p]

    def entry(self, p, node):
        return int(entries_at(p, self.package_nodes(p), [node])[0])

    def entries(self, p, nodes):
        return entries_at(p, self.package_nodes(p), nodes)

    def set_wells(self, p, entries, q):
        self.calls["write", p] += 1
        self.q[p][np.asarray(entries, int)] = q

    def set_well(self, p, i, q):
        self.set_wells(p, [i], [q])

    def simvals(self, p):
        self.calls["read", p] += 1
        return self.q[p].copy()


def router(n=3000):
    rng = np.random.default_rng(7)
    nodes = rng.permutation(10 * n)[:n]
    mf = FakeModflow({"wel_homes": nodes, "wel_ground": nodes[:n // 2]})
    wells = {f"h{i}": ("wel_homes", int(nodes[i])) for i in range(n)}
    grounds = {f"s{i}": ("wel_ground", int(nodes[i])) for i in range(n // 2)}
    rt = Router(None, mf, wells, Ledger(), grounds)
    for i in range(n):
        rt.check(f"well:h{i}")
        rt.request(f"well:h{i}", 1.0 + i)
    for i in range(n // 2):
        rt.check(f"ground:s{i}")
        rt.request(f"ground:s{i}", 0.5 * i)
    return rt, mf, nodes


def test_one_write_and_one_read_per_package_a_day():
    rt, mf, nodes = router()
    rt.apply_wells()
    assert mf.calls["write", "wel_homes"] == 1 and mf.calls["write", "wel_ground"] == 1
    assert mf.calls["nodes", "wel_homes"] == 1 and mf.calls["nodes", "wel_ground"] == 1
    n = len(nodes)
    np.testing.assert_array_equal(mf.q["wel_homes"], -(1.0 + np.arange(n)))   # each well at its own entry
    np.testing.assert_array_equal(mf.q["wel_ground"], 0.5 * np.arange(n // 2))
    rt.read_wells()
    assert mf.calls["read", "wel_homes"] == 1 and mf.calls["read", "wel_ground"] == 1
    T = rt.ledger.rows
    assert T["route:well:h17:delivered"][-1] == 18.0 and T["route:ground:s9:delivered"][-1] == 4.5


def test_the_cost_grows_as_the_entries():
    def cost(n):
        rt, _, _ = router(n)
        t = time.perf_counter()
        rt.apply_wells()
        rt.read_wells()
        return time.perf_counter() - t
    cost(500)
    small, big = min(cost(2000) for _ in range(3)), min(cost(20000) for _ in range(3))
    assert big / small < 30   # ten times the entries: about ten times the time, not a hundred


def test_entries_at_refuses_a_node_with_none_or_several():
    assert list(entries_at("p", np.array([5, 3, 9]), [9, 5])) == [2, 0]
    with pytest.raises(ValueError, match="0 entries at node 4"):
        entries_at("p", np.array([5, 3, 9]), [4])
    with pytest.raises(ValueError, match="2 entries at node 3"):
        entries_at("p", np.array([3, 3, 9]), [3])

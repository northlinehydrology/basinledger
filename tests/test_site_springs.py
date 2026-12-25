"""A site's springs: a MODFLOW 6 drain package's cells into the site's own SWMM nodes (coupling/swmm.py, routes.py;
docs/design.md, A site's springs).

The synthetic campus with an aquifer under its lawn, over the synthetic aquifer, no surface model
(examples/synthetic/site_springs.toml). The drain package ``cap`` has three cells the site maps to its junctions (two
under the lawn's aquifer into J2, one beside the campus into J3) and one far from it that stays the model's.

- Each day what MODFLOW 6's budget file says left the mapped cells is what the link sent; it is set on the nodes the
  next day; what was set is what SWMM took in plus what its ramp left on the way at midnight. The ledger stops the run
  on any day a pair differs.
- Over the run what left the cells is what SWMM took in plus what is on its way at the end.
- A restart reproduces the unbroken run to the byte.
- Beside the .inp's own [INFLOWS] (sewer plants' monthly series, one at a spring's junction) and a user's return,
  what SWMM took of each is told by the routing step that followed the set, with a fixed step and with a variable one
  timed by epaswmm-bmi; the .inp's own inflows are the rest of SWMM's external inflow, which is the series' water.
- A node's water under SWMM's least inflow waits until it adds up to more.
- Everything the link can't do is refused at start-up, or on the first day where the package's entries are needed.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import sys
import warnings

import numpy as np
import pytest

eb = pytest.importorskip("epaswmm_bmi")
if not hasattr(eb, "INPUT_LEAKANCE"):
    pytest.skip("epaswmm-bmi without SWMM's aquifers", allow_module_level=True)
if sys.platform == "win32":
    pytest.skip("epaswmm-bmi offers SWMM's aquifer hooks on Linux and macOS only", allow_module_level=True)

from basinledger import config as C  # noqa: E402
from basinledger.coupling.swmm import NODE_INFLOW_FLOOR, SpringsConfig, read_springs  # noqa: E402
from basinledger.ledger import LinkNotClosed  # noqa: E402
from conftest import ROOT, RUNS  # noqa: E402

EX = ROOT / "examples" / "synthetic"
SPRINGS = EX / "site_springs.toml"
K = "site:campus:"
S = K + "springs:"
DAY = 86400.0
STEP = 15.0                       # the campus's ROUTING_STEP, s
NCOL = 41
MAPPED = {"J2": [(11, 34), (11, 35)], "J3": [(13, 33)]}     # maps/campus_springs.csv
OWN = (20, 10)                    # the cell left to the model
CAP = [[0, 11, 34, 88.2, 50.0], [0, 11, 35, 88.2, 50.0], [0, 13, 33, 88.3, 30.0], [0, 20, 10, 88.2, 20.0]]


def _timed() -> bool:
    """Whether this epaswmm-bmi times the routing step after a set inflow with a variable step (after 0.6.0, where
    SWMM's clock can be reached)."""
    if not hasattr(eb, "INFLOW_RAMP"):
        return False
    from epaswmm_bmi import added
    return not added.steps_library()[1]


TIMED = _timed()
# the routing options the campus is run with: its own fixed step; the Little River site's (Kenney Fort: dynamic wave,
# ROUTING_STEP 15, LENGTHENING_STEP 15, VARIABLE_STEP 0.75); and a Courant factor that makes the step vary all day
STEPS = {"fixed": None, "kenney-fort": ("0.75", "LENGTHENING_STEP     15\n"), "tight": ("0.1", "")}
needs_timing = pytest.mark.skipif(not TIMED, reason="this epaswmm-bmi doesn't time a variable routing step's ramp")
STEP_CASES = [pytest.param("fixed"), pytest.param("kenney-fort", marks=needs_timing),
              pytest.param("tight", marks=needs_timing)]
# sewer plants in the .inp's own [INFLOWS], as the Little River site has them: a monthly step series each (two points
# a month, so the rate holds for the month and ramps over its last minute), m3 s-1 in the .inp's CMS. One at J2,
# which is a spring's node too, and one at J1, which is not
PLANTS = {"J2": {12: 0.004, 1: 0.006, 2: 0.005, 3: 0.0045}, "J1": {12: 0.003, 1: 0.002, 2: 0.0025, 3: 0.003}}
CMS = 0.3048 ** 3 / 0.02832       # SWMM's own m3 s-1 per CMS (it takes a cubic metre as 0.02832 ft3)
JAN, FEB = slice(1, 30), slice(32, None)   # the days the plants' rates hold all day: Jan 2-30, and Feb 2 on


def campus(tmp_path, step="fixed", plants=True, averages=False):
    """The campus's .inp with the routing options of ``step``, and the plants' [INFLOWS]."""
    text = C.load(SPRINGS).sites[0].inp.read_text()

    def swap(old, new):
        nonlocal text
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    if STEPS[step] is not None:
        courant, more = STEPS[step]
        swap("VARIABLE_STEP        0\n", f"VARIABLE_STEP        {courant}\n{more}")
        # a seeping storage unit and a variable step are refused beside MODFLOW 6
        swap("ST1 95.0 2.0 0.2 TABULAR SC1 0 1.0 101.6 1.27 0.3\n", "ST1 95.0 2.0 0.2 TABULAR SC1 0 1.0\n")
    if plants:
        last = {12: 31, 1: 31, 2: 28, 3: 31}
        rows = [f"PL{node} {m:02d}/{d:02d}/{2009 if m == 12 else 2010} {hm} {q}"
                for node, by_month in PLANTS.items() for m, q in by_month.items()
                for d, hm in ((1, "00:00"), (last[m], "23:59"))]
        swap("[TIMESERIES]\n", "[INFLOWS]\n" + "".join(f"{n} FLOW PL{n} FLOW 1.0 1.0\n" for n in PLANTS)
             + "\n[TIMESERIES]\n" + "\n".join(rows) + "\n")
    if averages:
        swap("[REPORT]\n", "[REPORT]\nAVERAGES YES\n")
    path = tmp_path / f"campus_{step}.inp"
    path.write_text(text)
    return path


def plants_water(days: int) -> np.ndarray:
    """The plants' water on each day their rates hold all day, m3 as SWMM takes it (NaN on the other days)."""
    out = np.full(days, np.nan)
    for d in range(days):
        date = dt.date(2010, 1, 1) + dt.timedelta(days=d)
        nxt = date + dt.timedelta(days=1)
        if d > 0 and date.day > 1 and nxt.month == date.month:
            out[d] = sum(by_month[date.month] for by_month in PLANTS.values()) * CMS * DAY
    return out


def load(example=SPRINGS, drains=CAP, **site):
    """The example, with the drain package's entries and the site's settings changed."""
    cfg = C.load(example)
    cfg.run_folder = RUNS
    if drains is not None:
        cfg.mf6_builder_args = dict(cfg.mf6_builder_args, drains={"cap": drains})
    cfg.sites = [dataclasses.replace(s, **site) for s in cfg.sites]
    return cfg


def basin(cfg, name, days, **kw):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Basin(cfg, run=name, days=days, **kw)


def run(cfg, name, days, **kw):
    b = basin(cfg, name, days, **kw)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            b.run()
    finally:
        b.finalize()
    return b


def refused(cfg, name, match, days=1, error=ValueError):
    """The start-up, or the first day, stops with ``match``."""
    with pytest.raises(error, match=match):
        run(cfg, name, days)


def springs_map(tmp_path, rows, header="object,layer,row,col", name="springs.csv"):
    p = tmp_path / name
    p.write_text(header + "\n" + "\n".join(rows) + "\n")
    return SpringsConfig("cap", p)


def drained(ws, model="gwf", ncol=NCOL):
    """What MODFLOW 6's budget file says left each DRN cell each day, m3: {(row, col): [day]}."""
    import flopy
    cbc = flopy.utils.CellBudgetFile(ws / f"{model}.cbc", precision="double")
    out: dict[tuple[int, int], list[float]] = {}
    for rec in cbc.get_data(text="DRN"):
        for node, q in zip(rec["node"], rec["q"]):
            out.setdefault(divmod(int(node) - 1, ncol), []).append(-float(q))
    return {cell: np.array(v) for cell, v in out.items()}


@pytest.fixture(scope="module")
def example(libmf6):
    b = run(load(drains=None), "site-springs", 20)
    return {"basin": b, "t": b.ledger.table(), "cells": drained(b.mf6.ws)}


# ---------- the setting and its map ----------
def test_the_setting_is_read_and_checked():
    sp = C.load(SPRINGS).sites[0].springs
    assert sp == SpringsConfig("cap", EX / "maps" / "campus_springs.csv")
    assert C.load(EX / "site_groundwater.toml").sites[0].springs is None
    raw = SPRINGS.read_text()
    setting = 'springs = {package = "cap", map = "maps/campus_springs.csv"}'
    assert setting in raw
    try:
        for bad in ('springs = "maps/campus_springs.csv"', 'springs = {package = "cap"}',
                    'springs = {package = "cap", map = "maps/campus_springs.csv", node = "J2"}',
                    'springs = {package = "", map = "maps/campus_springs.csv"}'):
            (EX / "_springs.toml").write_text(raw.replace(setting, bad))
            with pytest.raises(ValueError, match=r"site 'campus': springs = \{package = "):
                C.load(EX / "_springs.toml")
    finally:
        (EX / "_springs.toml").unlink()


def test_the_map_is_read_onto_cells_and_nodes(tmp_path):
    nodes, index = ["J1", "J2", "J3", "OUT1", "ST1"], {"J1": 0, "J2": 1, "J3": 2, "OUT1": 3, "ST1": 4}
    node_of = lambda layer, row, col, model=None, node=None: row * NCOL + col  # noqa: E731
    link = read_springs(EX / "maps" / "campus_springs.csv", node_of, nodes, index, "campus")
    assert link.nodes == ["J2", "J3"] and link.index.tolist() == [1, 2]
    assert link.cells.tolist() == [11 * NCOL + 34, 11 * NCOL + 35, 13 * NCOL + 33]
    assert link.slot.tolist() == [0, 0, 1]
    assert link.due.tolist() == [0.0, 0.0] and link.rate == 0.0

    def read(rows, header="object,layer,row,col"):
        return read_springs(springs_map(tmp_path, rows, header).map, node_of, nodes, index, "campus")
    with pytest.raises(ValueError, match="has columns object"):
        read(["J2,0,11,34"], header="node,layer,row,col")
    with pytest.raises(ValueError, match="line 3: 'J9' isn't a node of its .inp"):
        read(["J2,0,11,34", "J9,0,11,35"])
    with pytest.raises(ValueError, match="line 3: the cell is on line 2 too; a cell's water enters one node"):
        read(["J2,0,11,34", "J3,0,11,34"])
    with pytest.raises(ValueError, match="springs map .*line 2"):
        read(["J2,0,,34"])


# ---------- the water ----------
def test_what_left_the_cells_is_what_the_link_sent(example):
    """MODFLOW 6's own budget file, cell by cell: the mapped cells' flow is the springs', the other cell's stays the
    model's boundary."""
    t, cells = example["t"], example["cells"]
    assert set(cells) == {c for v in MAPPED.values() for c in v} | {OWN}
    mapped = sum(cells[c] for v in MAPPED.values() for c in v)
    assert np.all(mapped > 10.0)
    np.testing.assert_allclose(t[S + "sent"], mapped, rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(-t["groundwater:boundary:cap"], cells[OWN], rtol=1e-12, atol=1e-9)
    rows = {r.package: r for r in example["basin"].takeover}
    assert rows["cap"].role == "partly Basin Ledger's"
    assert rows["cap"].taken == 3 and rows["cap"].entries == 4
    assert rows["cap"].what == "site campus's springs, into its SWMM nodes"


def test_the_water_enters_the_nodes_the_next_day(example):
    t = example["t"]
    assert t[S + "due"][0] == 0.0 and t[S + "received"][0] == 0.0
    assert np.array_equal(t[S + "due"][1:], t[S + "sent"][:-1])
    np.testing.assert_allclose(t[S + "in_transit_change"], t[S + "sent"] - t[S + "due"], rtol=1e-12, atol=1e-9)


def test_each_cells_water_enters_its_own_node(example):
    """What waits at the run's end, by node: the last day's flow out of that node's cells."""
    link, cells = example["basin"].sites[0].springs, example["cells"]
    assert link.nodes == ["J2", "J3"]
    for node, due in zip(link.nodes, link.due):
        assert due == pytest.approx(sum(cells[c][-1] for c in MAPPED[node]), rel=1e-12)


def test_what_was_set_is_what_swmm_took_and_its_ramp(example):
    """The springs are the site's only inflow here: what SWMM took in is its own external inflow, and the rest is
    half a routing step of the change of rate."""
    t = example["t"]
    assert np.array_equal(t[S + "received"], t[K + "external_inflow"])
    np.testing.assert_allclose(t[S + "due"], t[S + "received"] + t[S + "carried"], rtol=1e-12, atol=1e-9)
    rate = t[S + "due"] / DAY
    change = np.diff(rate, prepend=0.0)
    np.testing.assert_allclose(t[S + "carried"], change * STEP / 2.0, rtol=1e-6, atol=1e-7)
    assert np.all(t[S + "carried_excess"] < 1e-8)      # the ledger holds it to zero: SWMM's sum's rounding


def test_the_sites_balance_has_the_springs_water(example):
    from basinledger.coupling.swmm import AQUIFER_OUTFLOWS
    t = example["t"]
    np.testing.assert_allclose(t[K + "in"], sum(t[K + x] for x in AQUIFER_OUTFLOWS), rtol=1e-9, atol=1e-6)
    # the nodes' water runs to the outfall: more leaves there than without the springs
    dry = run(load(springs=None, aquifer_beds=None, drains=[[0, 20, 10, 88.2, 20.0]]), "site-springs-none", 20)
    more = t[K + "outfall:OUT1"].sum() - dry.ledger.table()[K + "outfall:OUT1"].sum()
    assert more == pytest.approx(t[S + "received"].sum(), rel=0.05)


def test_the_run_closes_with_the_water_on_its_way(example, tmp_path):
    b, t = example["basin"], example["t"]
    r = b.springs_report()["campus"]
    assert r["sent_m3"] == pytest.approx(t[S + "sent"].sum())
    assert r["awaiting_m3"] == t[S + "sent"][-1] > 0
    assert r["carried_m3"] == pytest.approx(t[S + "carried"].sum())
    assert abs(r["residual_m3"]) < 1e-6
    assert r["sent_m3"] == pytest.approx(r["received_m3"] + r["in_transit_m3"], rel=1e-12)
    b.check_springs()
    summary = json.loads((b.write_outputs(tmp_path) / "summary.json").read_text())
    assert summary["in_transit_springs"] == {"campus": r["in_transit_m3"]}
    assert summary["springs"]["campus"]["sent_m3"] == r["sent_m3"]
    # water the ledger lost would stop the run at its end
    link = b.sites[0].springs
    link.due = link.due + 1.0
    try:
        with pytest.raises(LinkNotClosed, match="site campus: MODFLOW 6's cells gave"):
            b.check_springs()
    finally:
        link.due = link.due - 1.0


def test_a_restart_reproduces_the_unbroken_run(libmf6, example):
    """Saved on day 8 and restarted: the ledger is the unbroken run's to the byte, with day 8's flow out of the cells
    at the nodes on day 9."""
    n = 20
    w = basin(load(drains=None), "site-springs-warm", n)
    try:
        w.run(8)
        w.save(RUNS / "site-springs-state")
    finally:
        w.finalize()
    saved = json.loads((RUNS / "site-springs-state" / "basin.json").read_text())["sites"]["campus"]["springs"]
    assert set(saved["due"]) == {"J2", "J3"} and sum(saved["due"].values()) == example["t"][S + "sent"][7]
    b = run(load(drains=None), "site-springs-restarted", n, restart=RUNS / "site-springs-state")
    ta, tb = example["t"], b.ledger.table()
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key
    # a state saved without the springs isn't one the run with them can carry on
    w = basin(load(springs=None, aquifer_beds=None, drains=[[0, 20, 10, 88.2, 20.0]]), "site-springs-warm-none", n)
    try:
        w.run(2)
        w.save(RUNS / "site-springs-state-none")
    finally:
        w.finalize()
    cfg = load(drains=None)
    with pytest.raises(ValueError, match="the saved state was run without its springs and this run is with them"):
        basin(cfg, "site-springs-restart-refused", n, restart=RUNS / "site-springs-state-none").finalize()
    with pytest.raises(ValueError, match="the saved state was run with its springs and this run is without them"):
        basin(load(springs=None), "site-springs-restart-refused", n, restart=RUNS / "site-springs-state").finalize()


# ---------- beside the site's other ways in ----------
def test_a_site_without_aquifers_takes_springs_too(libmf6, tmp_path):
    """The campus with no SWMM aquifers (site_groundwater.toml): nothing under it is refused, and a drain cell under
    its lawn feeds its junction the same way."""
    cfg = load(EX / "site_groundwater.toml", springs=C.load(SPRINGS).sites[0].springs)
    b = run(cfg, "site-springs-no-aquifers", 8)
    t, cells = b.ledger.table(), drained(b.mf6.ws)
    np.testing.assert_allclose(t[S + "sent"], sum(cells[c] for v in MAPPED.values() for c in v), rtol=1e-12)
    assert np.array_equal(t[S + "due"][1:], t[S + "sent"][:-1])
    assert np.array_equal(t[S + "received"], t[K + "external_inflow"])
    assert abs(b.springs_report()["campus"]["residual_m3"]) < 1e-6


def test_springs_beside_a_users_return_to_a_node(libmf6):
    """A user returning its water to J3 as well: each source's water is told apart by its own change of rate, and
    the two together are SWMM's external inflow."""
    cfg = load(drains=None)
    user = C.load(EX / "site_user.toml").users[0]
    cfg.users = [dataclasses.replace(user, phases=None)]
    b = run(cfg, "site-springs-and-user", 10)
    t = b.ledger.table()
    R = "route:swmm:campus:J3:"
    assert np.all(t[R + "delivered"] > 0) and np.all(t[S + "received"][1:] > 0)
    np.testing.assert_allclose(t[S + "received"] + t[R + "delivered"], t[K + "external_inflow"], rtol=1e-9,
                               atol=1e-6)
    np.testing.assert_allclose(t[S + "due"], t[S + "received"] + t[S + "carried"], rtol=1e-12, atol=1e-9)
    assert np.all(t[S + "carried_excess"] < 1e-8)      # the ledger holds it to zero: SWMM's sum's rounding
    assert abs(b.springs_report()["campus"]["residual_m3"]) < 1e-6


def test_springs_alone_with_a_variable_step(libmf6, tmp_path):
    """With a variable routing step (allowed beside MODFLOW 6 where no storage unit seeps) the springs alone are
    SWMM's whole external inflow, whatever its steps."""
    b = run(load(drains=None, inp=campus(tmp_path, "kenney-fort", plants=False)), "site-springs-variable-alone", 6)
    t = b.ledger.table()
    assert np.array_equal(t[S + "received"], t[K + "external_inflow"])
    assert np.all(np.abs(t[S + "carried"]) <= np.abs(np.diff(t[S + "due"] / DAY, prepend=0.0)) * STEP / 2 + 1e-8)
    assert abs(b.springs_report()["campus"]["residual_m3"]) < 1e-6


# ---------- beside the .inp's own inflows, and a route ----------
@pytest.fixture(scope="module", params=STEP_CASES)
def plants(request, libmf6, tmp_path_factory):
    """The campus with the plants' [INFLOWS], 35 days (through the month's end), under each routing option."""
    step = request.param
    b = run(load(drains=None, inp=campus(tmp_path_factory.mktemp("plants"), step)), f"site-springs-plants-{step}", 35)
    return {"step": step, "basin": b, "t": b.ledger.table(), "cells": drained(b.mf6.ws)}


def test_the_inps_own_inflows_are_the_plants_water(plants):
    """SWMM's one external inflow, less what it took of the springs by their ramp, is the .inp's own inflows: on
    every day the plants' rates hold, their series' water, which nothing here computed from the springs. The month's
    change is in its last day and the next one's first step."""
    t = plants["t"]
    own, want = t[K + "external_inflow:own"], plants_water(35)
    assert np.isfinite(want[JAN]).all() and np.isfinite(want[FEB]).all() and np.isnan(want[[0, 30, 31]]).all()
    for days in (JAN, FEB):
        np.testing.assert_allclose(own[days], want[days], rtol=1e-9, atol=1e-6)
    jan, feb = want[5], want[33]
    assert jan - 1.0 < own[0] < jan                         # the first step ramps in from nothing
    assert min(jan, feb) - 1e-6 <= own[30] <= max(jan, feb) + 1e-6 and own[30] != pytest.approx(jan, abs=1e-3)
    assert min(jan, feb) - 1e-6 <= own[31] <= max(jan, feb) + 1e-6
    np.testing.assert_allclose(t[K + "external_inflow"], own + t[S + "received"], rtol=1e-9, atol=1e-6)


def test_the_springs_close_beside_the_plants(plants):
    """The springs' link is as it is alone: what left the cells, set the next day, taken in less the ramp's part."""
    b, t, cells = plants["basin"], plants["t"], plants["cells"]
    mapped = sum(cells[c] for v in MAPPED.values() for c in v)
    np.testing.assert_allclose(t[S + "sent"], mapped, rtol=1e-12, atol=1e-9)
    assert np.all(mapped > 10.0)
    assert np.array_equal(t[S + "due"][1:], t[S + "sent"][:-1])
    np.testing.assert_allclose(t[S + "due"], t[S + "received"] + t[S + "carried"], rtol=1e-12, atol=1e-9)
    assert np.all(t[S + "carried_excess"] < 1e-8)      # the ledger holds it to zero: rounding at the bound itself
    change = np.diff(t[S + "due"] / DAY, prepend=0.0)
    if plants["step"] == "fixed":                           # the ramp is the routing step
        np.testing.assert_allclose(t[S + "carried"], change * STEP / 2.0, rtol=1e-9, atol=1e-12)
    else:                                                   # the step SWMM took, at most the routing step
        ramp = 2.0 * t[S + "carried"][1:] / change[1:]
        assert np.all(ramp > 0.0) and np.all(ramp <= STEP * (1 + 1e-6))   # carried is a small difference
        if plants["step"] == "tight":
            assert ramp.max() < STEP - 1.0, "the step never varied, so the test shows nothing"
    r = b.springs_report()["campus"]
    assert abs(r["residual_m3"]) < 1e-6 and r["sent_m3"] == pytest.approx(r["received_m3"] + r["in_transit_m3"])
    b.check_springs()


def test_a_restart_beside_the_plants(plants, libmf6):
    """Saved on day 31, the day after the plants' rates change, and restarted: the unbroken run's ledger to the
    byte, the timed steps and the .inp's own inflows included."""
    step, cfg = plants["step"], plants["basin"].cfg
    w = basin(cfg, f"site-springs-plants-warm-{step}", 35)
    try:
        w.run(31)
        w.save(RUNS / f"site-springs-plants-state-{step}")
    finally:
        w.finalize()
    b = run(cfg, f"site-springs-plants-restarted-{step}", 35, restart=RUNS / f"site-springs-plants-state-{step}")
    ta, tb = plants["t"], b.ledger.table()
    assert set(ta) == set(tb) and K + "external_inflow:own" in ta
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key


def test_the_sites_other_terms_are_the_plants_run(plants, libmf6, tmp_path):
    """With a fixed step the site without its springs books the same plants' water, and its balance closes either
    way: the .inp's own inflows stay in SWMM's external inflow, where they were."""
    if plants["step"] != "fixed":
        pytest.skip("one comparison, with the fixed step")
    from basinledger.coupling.swmm import AQUIFER_OUTFLOWS
    t = plants["t"]
    np.testing.assert_allclose(t[K + "in"], sum(t[K + x] for x in AQUIFER_OUTFLOWS), rtol=1e-9, atol=1e-6)
    dry = run(load(springs=None, aquifer_beds=None, drains=[[0, 20, 10, 88.2, 20.0]],
                   inp=campus(tmp_path, "fixed")), "site-springs-plants-alone", 35).ledger.table()
    assert K + "external_inflow:own" not in dry             # nothing is set at its nodes: all of it is the .inp's
    np.testing.assert_allclose(dry[K + "external_inflow"], t[K + "external_inflow:own"], rtol=1e-9, atol=1e-6)


@pytest.mark.parametrize("step", STEP_CASES)
def test_springs_plants_and_a_users_return(libmf6, tmp_path, step):
    """A user returning its water to J3 as well, beside the springs and the plants: each one's water is told apart
    by its own change of rate, and the plants' is the rest."""
    cfg = load(drains=None, inp=campus(tmp_path, step))
    user = C.load(EX / "site_user.toml").users[0]
    cfg.users = [dataclasses.replace(user, phases=None)]
    b = run(cfg, f"site-springs-plants-user-{step}", 12)
    t = b.ledger.table()
    R = "route:swmm:campus:J3:"
    assert np.all(t[R + "delivered"] > 0) and np.all(t[S + "received"][1:] > 0)
    want = plants_water(12)
    np.testing.assert_allclose(t[K + "external_inflow:own"][1:], want[1:], rtol=1e-9, atol=1e-6)
    np.testing.assert_allclose(t[K + "external_inflow"], t[K + "external_inflow:own"] + t[S + "received"]
                               + t[R + "delivered"], rtol=1e-9, atol=1e-6)
    np.testing.assert_allclose(t[R + "requested"], t[R + "delivered"] + t[R + "carried"], rtol=1e-12, atol=1e-9)
    assert np.all(t[S + "carried_excess"] < 1e-8) and np.all(t[R + "carried_excess"] < 1e-8)
    assert abs(b.springs_report()["campus"]["residual_m3"]) < 1e-6


def test_springs_and_a_users_return_with_a_variable_step(libmf6, tmp_path):
    """No [INFLOWS] in the .inp: the springs' and the route's parts by the timed ramp are SWMM's external inflow,
    its own measurement. Without the timing the two can't be told apart, and the run is refused."""
    cfg = load(drains=None, inp=campus(tmp_path, "tight", plants=False))
    user = C.load(EX / "site_user.toml").users[0]
    cfg.users = [dataclasses.replace(user, phases=None)]
    if not TIMED:
        return refused(cfg, "site-springs-variable", "routes .* and its springs put water into its nodes, and its "
                       "routing step varies .* this epaswmm-bmi doesn't give that step")
    b = run(cfg, "site-springs-variable", 10)
    t = b.ledger.table()
    R = "route:swmm:campus:J3:"
    np.testing.assert_allclose(t[S + "received"] + t[R + "delivered"], t[K + "external_inflow"], rtol=1e-9,
                               atol=1e-6)
    off = t[S + "due"] - np.diff(t[S + "due"] / DAY, prepend=0.0) * STEP / 2.0 + t[R + "requested"] \
        - np.diff(t[R + "requested"] / DAY, prepend=0.0) * STEP / 2.0 - t[K + "external_inflow"]
    assert np.abs(off).max() > 1e-4, "the routing step in the ramp's place would have passed: the test shows nothing"


def test_a_variable_step_that_isnt_timed_is_refused(libmf6, tmp_path):
    """Where epaswmm-bmi doesn't time the step (here: the .inp reports averages; an epaswmm-bmi up to 0.6.0 never
    does), the springs beside the .inp's own inflows are refused with a variable step, and say what to do."""
    refused(load(drains=None, inp=campus(tmp_path, "kenney-fort", averages=True)), "site-springs-untimed",
            r"its springs put water into its nodes beside its .inp's own external inflows \(.INFLOWS.\), and its "
            r"routing step varies .*Install one that does, or use a fixed routing step \(VARIABLE_STEP 0\)")


def test_a_nodes_water_under_swmms_least_inflow_waits(libmf6, tmp_path):
    """SWMM takes a node's external inflow under 1e-5 cfs as none. A spring that small (a cell of little
    conductance into J1) is held back until it adds up to more, then set in a day; the ledger closes every day and
    over the run, and SWMM's external inflow is still what the springs set."""
    drains = CAP + [[0, 13, 34, 88.3, 0.04]]
    sp = springs_map(tmp_path, ["J2,0,11,34", "J2,0,11,35", "J3,0,13,33", "J1,0,13,34"])
    b = run(load(drains=drains, springs=sp), "site-springs-trickle", 20)
    t, cells = b.ledger.table(), drained(b.mf6.ws)
    trickle = cells[(13, 34)]
    assert np.all(trickle > 0) and np.all(trickle / DAY < NODE_INFLOW_FLOOR)
    others = sum(cells[c] for v in MAPPED.values() for c in v)
    waiting, put = 0.0, []
    for q in trickle:                                       # what the rule says, from MODFLOW 6's own budget file
        waiting += q
        put.append(waiting if waiting / DAY > NODE_INFLOW_FLOOR else 0.0)
        waiting -= put[-1]
    assert 2 <= sum(x > 0 for x in put) < len(put) - 2      # it waited some days and entered on others
    np.testing.assert_allclose(t[S + "sent"], others + trickle, rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(t[S + "due"][1:], others[:-1] + np.array(put[:-1]), rtol=1e-12, atol=1e-9)
    assert np.array_equal(t[S + "received"], t[K + "external_inflow"])
    assert np.all(t[S + "carried_excess"] < 1e-8)
    link = b.sites[0].springs
    assert link.nodes[-1] == "J1" and link.due[-1] == pytest.approx(waiting, rel=1e-9)
    r = b.springs_report()["campus"]
    assert abs(r["residual_m3"]) < 1e-6 and r["awaiting_m3"] == pytest.approx(others[-1] + waiting)
    # a restart carries the water that waits: saved on a day the trickle is waiting, the same ledger to the byte
    day = next(d for d in range(3, 15) if put[d] == 0.0)
    w = basin(load(drains=drains, springs=sp), "site-springs-trickle-warm", 20)
    try:
        w.run(day + 1)
        w.save(RUNS / "site-springs-trickle-state")
    finally:
        w.finalize()
    tb = run(load(drains=drains, springs=sp), "site-springs-trickle-restarted", 20,
             restart=RUNS / "site-springs-trickle-state").ledger.table()
    for key in t:
        assert np.array_equal(t[key], tb[key], equal_nan=True), key


# ---------- refused ----------
def test_springs_need_modflow_at_daily_steps(libmf6, tmp_path):
    sp = C.load(SPRINGS).sites[0].springs
    refused(load(EX / "site_alone.toml", drains=None, springs=sp), "site-springs-alone",
            "springs are a MODFLOW 6 drain package's cells, and the run has no .modflow6.")
    cfg = load()
    cfg.mf6_steps = "own"
    cfg.mf6_builder_args = dict(cfg.mf6_builder_args, monthly=True)
    refused(cfg, "site-springs-own-steps", r'springs with \[modflow6\] steps = "own" isn\'t built')


def test_the_package_must_be_a_drain_the_model_has(libmf6):
    refused(load(springs=SpringsConfig("seeps", EX / "maps" / "campus_springs.csv")), "site-springs-no-package",
            "springs: no coupled groundwater model has a package 'seeps'")
    for kind in ("riv", "ghb"):
        cfg = load()
        cfg.mf6_builder_args = dict(cfg.mf6_builder_args, **{kind: True})
        refused(cfg, f"site-springs-{kind}", rf"'cap' must be a drain \(DRN\) package.*gwf's is {kind.upper()}")


def test_a_node_the_inp_doesnt_have_and_a_cell_twice(libmf6, tmp_path):
    refused(load(springs=springs_map(tmp_path, ["J2,0,11,34", "J9,0,11,35"])), "site-springs-no-node",
            "line 3: 'J9' isn't a node of its .inp")
    refused(load(springs=springs_map(tmp_path, ["J2,0,11,34", "J3,0,11,34"])), "site-springs-twice",
            "the cell is on line 2 too")


def test_a_mapped_cell_the_package_doesnt_have(libmf6, tmp_path):
    """Found on the first day, when the package's entries are read, and listed by ``basinledger check``."""
    from basinledger.driver import Basin
    cfg = load(springs=springs_map(tmp_path, ["J2,0,11,34", "J3,0,13,34", "J3,0,13,35"]))
    match = r"springs: 2 mapped cells have no entry in MODFLOW 6's cap package once its period is read \(node 568, "
    refused(cfg, "site-springs-no-entry", match + "node 569")
    problems, _ = Basin.check(cfg)
    assert len(problems) == 1 and "2 mapped cells have no entry" in problems[0]
    assert Basin.check(load(drains=None))[0] == []


def test_a_spring_where_the_aquifer_takes_water_up(libmf6, tmp_path):
    """A cell's head gives water up one way: a spring in a bed's column, or under the site's aquifers with no beds,
    is refused."""
    beds = tmp_path / "beds.csv"
    beds.write_text("layer,row,col\n0,11,30\n0,11,34\n")
    refused(load(aquifer_beds=beds), "site-springs-in-a-bed",
            r"springs: 1 of its cells are in the columns of its aquifer_beds \(node 486\)")
    refused(load(aquifer_beds=None), "site-springs-no-beds",
            r"springs: 2 of its cells are under its SWMM aquifers \(node 486, node 487\).*Give the site aquifer_beds")
    # off the lawn's aquifer nothing comes up, so the cell beside the campus alone needs no beds
    cfg = load(aquifer_beds=None, springs=springs_map(tmp_path, ["J3,0,13,33"]),
               drains=[[0, 13, 33, 88.3, 30.0], [0, 20, 10, 88.2, 20.0]])
    assert abs(run(cfg, "site-springs-beside", 3).springs_report()["campus"]["residual_m3"]) < 1e-6


def test_other_cells_under_the_aquifers_are_still_refused(libmf6, tmp_path):
    """A drain cell under the site's aquifers that its springs don't map, in the springs' package or another, and
    every river and general head cell there."""
    refused(load(springs=springs_map(tmp_path, ["J2,0,11,34", "J3,0,13,33"])), "site-springs-unmapped",
            r"DRN package cap has 1 cells under its SWMM aquifers \(nodes \[487\]\).*a drain cell may stay where "
            "the site's springs map it")
    cfg = load()
    cfg.mf6_builder_args = dict(cfg.mf6_builder_args, drains={"cap": CAP, "tiles": [[0, 11, 32, 88.2, 5.0]]})
    refused(cfg, "site-springs-other-drain", r"DRN package tiles has 1 cells under its SWMM aquifers")
    rows = (EX / "maps" / "campus_recharge.csv").read_text().splitlines()
    moved = [rows[0]] + [r if not r.startswith("LAWN,") else f"LAWN,0,{i},0,2500.0" for i, r in enumerate(rows[1:])]
    (tmp_path / "map.csv").write_text("\n".join(moved) + "\n")
    refused(load(recharge_map=tmp_path / "map.csv", aquifer_beds=None, springs=springs_map(tmp_path, ["J3,0,13,33"])),
            "site-springs-river", "RIV package riv has 6 cells under its SWMM aquifers")


def test_a_cell_in_two_sites_springs(libmf6, tmp_path):
    cfg = load()
    rows = (EX / "maps" / "campus_recharge.csv").read_text().splitlines()
    (tmp_path / "east.csv").write_text("\n".join([rows[0]] + [f"{o},{k},{int(r) + 15},{c},{a}" for o, k, r, c, a in
                                                              (x.split(",") for x in rows[1:])]) + "\n")
    east = dataclasses.replace(C.load(EX / "site_groundwater.toml").sites[0], name="east",
                               recharge_map=tmp_path / "east.csv", springs=springs_map(tmp_path, ["J1,0,13,33"]))
    cfg.sites = cfg.sites + [east]
    refused(cfg, "site-springs-two-sites",
            r"site east: springs: 1 of its cells are in site campus's springs map too \(node 567\)")


def test_a_dated_handover(libmf6, tmp_path):
    text = load().sites[0].inp.read_text()
    assert "START_DATE           01/01/2010" in text
    (tmp_path / "later.inp").write_text(text.replace("START_DATE           01/01/2010",
                                                     "START_DATE           01/05/2010"))
    refused(load(inp=tmp_path / "later.inp", start=dt.date(2010, 1, 5)), "site-springs-from",
            "its land is handed over 2010-01-05 .from., and its springs put MODFLOW 6's water into its nodes")


# ---------- with a surface model: SWAT+, MODFLOW 6 and the site (examples/synthetic/site.toml) ----------
def with_swat(tmp_path=None, **site):
    cfg = load(EX / "site.toml", springs=C.load(SPRINGS).sites[0].springs, **site)
    cfg.mf6_builder_args = dict(cfg.mf6_builder_args, drains={"cap": CAP})
    return cfg


def test_springs_with_a_surface_model(swatplus):
    """SWAT+ recharging the aquifer, MODFLOW 6 and the campus (no aquifers of its own): the springs' water is the
    budget file's, a day later at the nodes, and on to SWAT+'s channel through the campus's outfall."""
    b = run(with_swat(), "site-springs-swat", 6)
    t, cells = b.ledger.table(), drained(b.mf6.ws)
    np.testing.assert_allclose(t[S + "sent"], sum(cells[c] for v in MAPPED.values() for c in v), rtol=1e-12)
    np.testing.assert_allclose(-t["groundwater:boundary:cap"], cells[OWN], rtol=1e-12, atol=1e-9)
    assert np.all(t[S + "sent"] > 10.0)
    assert np.array_equal(t[S + "due"][1:], t[S + "sent"][:-1])
    assert np.array_equal(t[S + "received"], t[K + "external_inflow"])
    assert abs(b.springs_report()["campus"]["residual_m3"]) < 1e-6
    assert t["route:swat:point_source:campus:delivered"][1:].sum() > 0.5 * t[S + "received"].sum()


def test_springs_with_stream_temperature(swatplus):
    """SWMM carries no heat: the outfall's water is at the temperature the site states, the springs' with it, and
    the run closes."""
    cfg = with_swat(temperature=[18.0] * 12)
    cfg.outputs = {**cfg.outputs, "temperature": True}
    b = run(cfg, "site-springs-temperature", 5)
    t = b.ledger.table()
    R = "route:swat:point_source:campus:"
    assert t[S + "received"][1:].sum() > 100.0 and abs(b.springs_report()["campus"]["residual_m3"]) < 1e-6
    np.testing.assert_allclose(t[R + "heat_m3C"], 18.0 * t[R + "heat_m3"], rtol=1e-12)
    assert t[R + "heat_m3"][1:].sum() > 0.5 * t[S + "received"].sum()


def test_springs_with_transport_are_refused(swatplus):
    """The cells' water would leave MODFLOW 6 with its mass, and SWMM's node takes water alone."""
    cfg = with_swat(species={"nitrate": "TSS"}, recharge_concentration={"nitrate": 0.001}, temperature=[18.0] * 12)
    cfg.mf6_builder_args = dict(cfg.mf6_builder_args,
                                transport={"nitrate": {"porosity": 0.25, "dispersivity": 5.0, "strt": 0.002}})
    cfg.transport = {"nitrate": {"surface": "no3", "recharge": 0.003, "stream": 0.0}}
    refused(cfg, "site-springs-transport", r"site campus: springs with \[transport\] isn't built")


def test_a_cell_another_link_drains_is_refused(swatplus, tmp_path):
    """A drain cell's water goes one way: to SWAT+'s channel ([exchange] drains) or to the site's node."""
    (tmp_path / "drains.csv").write_text("object,layer,row,col\ncha01,0,13,33\ncha01,0,20,10\n")
    cfg = with_swat()
    cfg.exchange = {"package": "riv", "map": "all:cha01",
                    "drains": {"package": "cap", "map": str(tmp_path / "drains.csv")}}
    refused(cfg, "site-springs-and-exchange", "springs: 1 of its cells' entries in cap are another link's too")


# ---------- several groundwater models ----------
EAST = [[0, 12, 1, 88.2, 40.0], [0, 14, 2, 88.3, 20.0]]     # gwf_east's drain cells: east of the grid's east edge


def two_models(tmp_path, rows, gwf=None, east=EAST):
    cfg = load(drains=None, springs=springs_map(tmp_path, rows, header="object,model,layer,row,col"))
    args = {"recharge": False, "east": {"cap": east} if east else {}}
    if gwf:
        args["drains"] = {"cap": gwf}
    cfg.mf6_builder_args = args
    cfg.mf6_models = ["gwf", "gwf_east"]
    return cfg


def test_two_models_one_with_the_package(libmf6, tmp_path):
    """The package in the second model only: its cells feed the site's nodes, and the first model has no part."""
    b = run(two_models(tmp_path, ["J2,gwf_east,0,12,1", "J3,gwf_east,0,14,2"]), "site-springs-east", 8)
    t, cells = b.ledger.table(), drained(b.mf6.ws, "gwf_east", ncol=4)
    assert S + "sent:gwf_east" in t and S + "sent:gwf" not in t
    assert np.all(t[S + "sent"] > 1.0)
    assert np.array_equal(t[S + "sent"], t[S + "sent:gwf_east"])
    np.testing.assert_allclose(t[S + "sent"], cells[(12, 1)] + cells[(14, 2)], rtol=1e-12)
    assert np.array_equal(t[S + "due"][1:], t[S + "sent"][:-1])
    assert np.array_equal(t[S + "received"], t[K + "external_inflow"])
    link = b.sites[0].springs
    assert dict(zip(link.nodes, link.due)) == pytest.approx({"J2": cells[(12, 1)][-1], "J3": cells[(14, 2)][-1]})
    assert abs(b.springs_report()["campus"]["residual_m3"]) < 1e-6
    assert {r.package: r.role for r in b.takeover}["gwf_east/cap"] == "Basin Ledger's"


def test_two_models_both_with_the_package(libmf6, tmp_path):
    """Each model's cells by its own name (a row without one is the first model's), each model's part in the
    ledger, and a cell of the first left as the model's."""
    cfg = two_models(tmp_path, ["J2,,0,11,34", "J2,gwf,0,11,35", "J3,gwf_east,0,12,1"], gwf=CAP[:2] + CAP[3:],
                     east=EAST)
    b = run(cfg, "site-springs-both", 8)
    t = b.ledger.table()
    west, east = drained(b.mf6.ws), drained(b.mf6.ws, "gwf_east", ncol=4)
    np.testing.assert_allclose(t[S + "sent:gwf"], west[(11, 34)] + west[(11, 35)], rtol=1e-12)
    np.testing.assert_allclose(t[S + "sent:gwf_east"], east[(12, 1)], rtol=1e-12)
    np.testing.assert_allclose(t[S + "sent"], t[S + "sent:gwf"] + t[S + "sent:gwf_east"], rtol=1e-12)
    np.testing.assert_allclose(-t["groundwater:boundary:gwf/cap"], west[OWN], rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(-t["groundwater:boundary:gwf_east/cap"], east[(14, 2)], rtol=1e-12, atol=1e-9)
    assert np.array_equal(t[S + "due"][1:], t[S + "sent"][:-1])
    assert abs(b.springs_report()["campus"]["residual_m3"]) < 1e-6


def test_a_cell_of_the_model_without_the_package(libmf6, tmp_path):
    refused(two_models(tmp_path, ["J2,gwf_east,0,12,1", "J3,gwf,0,13,33"]), "site-springs-wrong-model",
            r"springs: 1 mapped cells have no entry in MODFLOW 6's cap package once its period is read "
            r"\(gwf node 567\)")
    refused(two_models(tmp_path, ["J2,gwf_east,0,12,1", "J3,gwf_west,0,13,33"]), "site-springs-no-model",
            "line 3.*gwf_west")

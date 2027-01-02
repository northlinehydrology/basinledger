"""One SWAT+ channel in several coupled groundwater models (docs/design/cross-model-channels.md): its exchange is the
sum over them, and it has one limit on what it can lose.

The aquifer is 10 x 10 cells of 1,000 m2 in two layers (Osu_1hru's 10 ha), written three ways by ``build``: ``whole``,
one model; ``cut``, the same cells in two models split down the middle, joined by a GWF-GWF exchange; ``inset``, its
middle 4 x 4 cells replaced by 12 x 12 of a third the size, in a model of their own.

- cut against whole, MODFLOW 6 alone: channels crossing the cut (one of them five times), a channel whose drains or
  lake are all on the other side of it, days with water to lose, little and none: heads, each channel's exchange,
  seepage, lake flow and depth lowered are the whole model's to solver precision (tier 1);
- cut against whole, coupled with SWAT+: every account of the ledger the two share, and the heads; a restart to the
  last digit (tier 2);
- the inset coupled with SWAT+: each model's closure and the whole's every day, and no day's loss more than the
  channel has (tier 2);
- a model with no river package whose drains seep to a channel in the other; a wellfield with wells on both sides;
  what is refused.
"""

from __future__ import annotations

import csv
import datetime as dt
import shutil
import warnings
from types import SimpleNamespace

import flopy
import numpy as np
import pytest
from conftest import RUNS
from test_existing import START, config

from basinledger import config as C
from basinledger.coupling import exchange as X
from basinledger.coupling.modflow6 import Models, Modflow6

N, CUT = 10, 5
CELL = 1000.0 ** 0.5
TOP, MIDDLE, BOTTOM = 100.0, 84.0, 60.0
INSET = range(3, 7)   # the rows and columns the inset replaces
REFINE = 3
MODELS = {"whole": ["whole"], "cut": ["west", "east"], "inset": ["parent", "inset"]}
ENTRIES = {  # package -> channel -> {(row, col): (level, conductance, bottom)}; layer 0, rivers, drains and lakes
    "riv": {
        # across the cut and the inset: losing in the west, gaining in the east, so one side pays for the other
        "cha01": {(4, c): (90.6 if c < 4 else 88.6, 60.0, 86.0) for c in range(N)},
        "cha02": {(7, c): (90.4, 40.0, 87.0) for c in range(2, N)},        # across the cut, losing
        "cha03": {(r, 4 + r % 2): (90.3, 30.0, 87.5) for r in (0, 1, 2)}   # back and forth over the cut
        | {(r, 4 + r % 2): (90.3, 30.0, 87.5) for r in (8, 9)},
        "cha04": {(r, 1): (90.5, 40.0, 87.0) for r in (0, 1, 2)}},         # in the west alone
    "drn": {"cha02": {(6, 2): (89.0, 5.0, None), (6, 8): (88.9, 5.0, None)},   # on both sides
            "cha04": {(2, 7): (88.8, 5.0, None), (2, 8): (88.8, 5.0, None)}},  # its channel's reaches in the west
    "lakes": {"cha01": {(5, 8): (90.5, 20.0, 86.0)},
              "cha04": {(0, 8): (90.2, 20.0, 86.0)}},
}
CHANNELS = ["cha01", "cha02", "cha03", "cha04"]
SIDES = [(1, r, c) for r in range(N) for c in (0, N - 1)]   # the regional head, in the bottom layer


def places(how: str, cell: tuple[int, int, int], along: bool = False) -> list[tuple[str, tuple[int, int, int]]]:
    """Where a cell of the whole model is: its model and cell there; in the inset, all its cells, or with ``along``
    the middle row of them (a stream's)."""
    k, r, c = cell
    if how == "whole":
        return [("whole", cell)]
    if how == "cut":
        return [("west", cell) if c < CUT else ("east", (k, r, c - CUT))]
    if r not in INSET or c not in INSET:
        return [("parent", cell)]
    r0, c0 = (r - INSET[0]) * REFINE, (c - INSET[0]) * REFINE
    return [("inset", (k, r0 + i, c0 + j)) for i in ([1] if along else range(REFINE)) for j in range(REFINE)]


def build(ws, days: int, how: str, entries=None, separate: bool = False, sfr: bool = False):
    """The aquifer, ``how`` "whole", "cut" or "inset". ``separate``: the cut's two models not joined, each in a
    solution of its own."""
    entries = ENTRIES if entries is None else entries
    if ws.exists():
        shutil.rmtree(ws)
    sim = flopy.mf6.MFSimulation(sim_name=how, sim_ws=ws)
    flopy.mf6.ModflowTdis(sim, time_units="days", start_date_time=START.isoformat(), nper=1,
                          perioddata=[(float(days), days, 1.0)])

    def solver(name):
        return flopy.mf6.ModflowIms(sim, complexity="moderate", outer_dvclose=1e-9, inner_dvclose=1e-11,
                                    rcloserecord=[1e-9, "strict"], outer_maximum=600, inner_maximum=200,
                                    linear_acceleration="bicgstab", relaxation_factor=0.0, pname=name,
                                    filename=f"{name}.ims", under_relaxation="none", backtracking_number=0)
    ims = [solver("solver")] + ([solver("solver2")] if separate else [])
    for i, m in enumerate(MODELS[how]):
        g = flopy.mf6.ModflowGwf(sim, modelname=m, save_flows=True)
        n, cell = (REFINE * len(INSET), CELL / REFINE) if m == "inset" else (N, CELL)
        ncol = CUT if how == "cut" else n
        idomain = np.ones((2, n, ncol), int)
        if m == "parent":
            idomain[:, INSET[0]:INSET[-1] + 1, INSET[0]:INSET[-1] + 1] = 0
        flopy.mf6.ModflowGwfdis(g, length_units="meters", nlay=2, nrow=n, ncol=ncol, delr=cell, delc=cell, top=TOP,
                                botm=[MIDDLE, BOTTOM], idomain=idomain)
        flopy.mf6.ModflowGwfnpf(g, icelltype=[1, 0], k=[6.0, 2.0], k33=[0.6, 0.2])
        flopy.mf6.ModflowGwfsto(g, iconvert=[1, 0], sy=0.15, ss=1e-5, transient={0: True})
        flopy.mf6.ModflowGwfic(g, strt=89.0)
        flopy.mf6.ModflowGwfrcha(g, recharge=0.0005, pname="rch")
        mine = [x for s in SIDES for mm, x in places(how, s) if mm == m]
        if mine:
            flopy.mf6.ModflowGwfghb(g, stress_period_data=[(x, 89.2, 4.0) for x in mine], pname="regional")
        for pkg, by_channel in entries.items():
            rows = []
            for cells in by_channel.values():
                for (r, c), (level, cond, rbot) in cells.items():
                    at = places(how, (0, r, c), along=True)
                    rows += [(x, level, cond / len(at)) + (() if rbot is None else (rbot,)) for mm, x in at if mm == m]
            if rows and pkg == "drn":
                flopy.mf6.ModflowGwfdrn(g, stress_period_data=rows, pname=pkg)
            elif rows and sfr:
                flopy.mf6.ModflowGwfsfr(g, pname=pkg, nreaches=len(rows), unit_conversion=86400.0,
                                        packagedata=[(j, x, CELL, 1.0, 1e-3, lv, 1.0, 0.1, 0.035, (j > 0) + (j < len(rows) - 1), 1.0, 0)
                                                     for j, (x, lv, *_) in enumerate(rows)],
                                        connectiondata=[[j] + ([j - 1] if j else []) + ([-(j + 1)] if j < len(rows) - 1 else [])
                                                        for j in range(len(rows))])
            elif rows:
                flopy.mf6.ModflowGwfriv(g, stress_period_data=rows, pname=pkg, filename=f"{m}.{pkg}.riv")
        if separate:
            sim.register_solution_package(ims[i], [m])
    if how == "cut" and not separate:
        flopy.mf6.ModflowGwfgwf(sim, exgtype="GWF6-GWF6", exgmnamea="west", exgmnameb="east", nexg=2 * N, exchangedata=[
            ((k, r, CUT - 1), (k, r, 0), 1, CELL / 2, CELL / 2, CELL) for k in range(2) for r in range(N)])
    elif how == "inset":
        rows, lo, hi, m = [], INSET[0], INSET[-1], REFINE * len(INSET)
        for k in range(2):
            for j in range(m):
                p = lo + j // REFINE
                for outer, inner in (((k, p, lo - 1), (k, j, 0)), ((k, p, hi + 1), (k, j, m - 1)),
                                     ((k, lo - 1, p), (k, 0, j)), ((k, hi + 1, p), (k, m - 1, j))):
                    rows.append((outer, inner, 1, CELL / 2, CELL / REFINE / 2, CELL / REFINE))
        flopy.mf6.ModflowGwfgwf(sim, exgtype="GWF6-GWF6", exgmnamea="parent", exgmnameb="inset", nexg=len(rows),
                                exchangedata=rows)
    if not separate:
        sim.register_solution_package(ims[0], MODELS[how])
    sim.write_simulation(silent=True)
    return ws


def write_map(path, how: str, by_channel: dict):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["object", "model", "layer", "row", "col"])
        for ch, cells in by_channel.items():
            w.writerows([ch, m, *x] for (r, c) in cells for m, x in places(how, (0, r, c), along=True))
    return path


def settings(folder, how: str, entries=None, **more) -> dict:
    """The run's ``[exchange]``: the rivers', drains' and lakes' maps of the model built ``how``."""
    entries = ENTRIES if entries is None else entries
    out = {"package": "riv", "map": str(write_map(folder / f"{how}-riv.csv", how, entries["riv"])),
           "limit_tolerance": 1e-9, **more}
    for what, pkg in (("drains", "drn"), ("lakes", "lakes")):
        if pkg in entries:
            out[what] = {"package": pkg, "map": str(write_map(folder / f"{how}-{pkg}.csv", how, entries[pkg]))}
    return out


def coupled(folder, how: str, ws, entries=None, **more):
    """Osu_1hru on the aquifer built in ``ws``: its recharge over the top layer's 10 ha, its channel the exchange's."""
    cfg = config()
    cfg.mf6_builder, cfg.mf6_builder_args, cfg.mf6_workspace = None, {}, ws
    cfg.mf6_model, cfg.mf6_models = MODELS[how][0], MODELS[how] if how != "whole" else []
    cfg.recharge_package, cfg.recharge_map = "rch", str(folder / f"{how}-recharge.csv")
    with open(cfg.recharge_map, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["object", "model", "layer", "row", "col", "area_m2"])
        for r in range(N):
            for c in range(N):
                at = places(how, (0, r, c))
                w.writerows(["aqu001", m, *x, 1000.0 / len(at)] for m, x in at)
    cfg.exchange = settings(folder, how, entries, **more)
    cfg.wells, cfg.users = [], []
    return cfg


def run(cfg, name, days, restart=None, until=None):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days, restart=restart)
        try:
            b.run(until)
            if until is not None:
                b.save(RUNS / f"{name}-state")
            return b.ledger.table(), b.mf6.head(), b
        finally:
            b.finalize()


def as_whole(heads: np.ndarray) -> np.ndarray:
    """The cut models' heads, one model after the other, in the whole model's cells."""
    west, east = heads[:2 * N * CUT].reshape(2, N, CUT), heads[2 * N * CUT:].reshape(2, N, N - CUT)
    return np.concatenate([west, east], axis=2).ravel()


# ---------- cut against whole, MODFLOW 6 alone ----------
def exchange(mf, spec: dict, channels: list[str]):
    """The exchange as the driver builds it from ``spec`` (``[exchange]``), on MODFLOW 6 alone, its first day prepared."""
    from basinledger.driver import Basin
    from basinledger.ledger import Ledger
    b = Basin.__new__(Basin)
    b.cfg = SimpleNamespace(exchange=spec, folder=RUNS, rivers=None)
    b.mf6, b.sw, b.ledger = mf, SimpleNamespace(names=lambda v: CHANNELS), Ledger()
    b.due, b.stage_today = dict.fromkeys(channels, 0.0), False
    b._build_exchange()
    return b.exchange


def started(how: str, ws):
    mf = Modflow6(ws, MODELS[how][0])
    return mf if how == "whole" else Models(mf, MODELS[how])


def water(day: int) -> dict[str, float]:
    """Each channel's water for a day: plenty, then little or none in turn."""
    little = [1e6, 30.0, 5.0, 0.0, 60.0][day % 5]
    return {"cha01": little, "cha02": [1e6, 0.0, 12.0][day % 3], "cha03": little / 2, "cha04": [0.0, 1e6, 8.0][day % 3]}


def alone(folder, how: str, days: int = 30, **more):
    mf = started(how, build(RUNS / f"cross-{how}", days, how))
    out = []
    try:
        for day in range(days):
            mf.prepare_day()
            if day == 0:
                ex = exchange(mf, settings(folder, how, **more), CHANNELS)
            mf.solve_day(ex.limit(water(day)))
            due = ex.after_solve()
            out.append({"due": due, "seepage": dict(ex.seepage), "lakes": dict(ex.lake_flow), "depth": ex.lowered,
                        "lake_depth": ex.lake_lowered, "head": mf.head().copy(),
                        "shares": {c: dict(x) for c, x in getattr(ex, "shares", {}).items()}})
            ex.end_day()
    finally:
        mf.finalize()
    return out, ex


@pytest.mark.parametrize("warm_start", [True, False])
def test_a_model_cut_in_two_gives_the_whole_models_answer(libmf6, tmp_path, warm_start):
    whole, _ = alone(tmp_path, "whole", limit_warm_start=warm_start)
    cut, ex = alone(tmp_path, "cut", limit_warm_start=warm_start)
    assert ex.shared == {c: ["west", "east"] for c in CHANNELS}   # cha04 by its drains and lake
    bound = dict.fromkeys(CHANNELS, 0)
    for day, (a, b) in enumerate(zip(whole, cut)):
        np.testing.assert_allclose(as_whole(b["head"]), a["head"], rtol=0, atol=1e-9)
        for what, atol in (("due", 1e-7), ("seepage", 1e-7), ("lakes", 1e-7), ("depth", 1e-8), ("lake_depth", 1e-8)):
            for c in CHANNELS:
                assert b[what][c] == pytest.approx(a[what][c], abs=atol), (day, what, c)
        for c in CHANNELS:
            assert -b["due"][c] <= water(day)[c] + 1e-6      # never more than it has, over both models
            assert sum(b["shares"][c].values()) == pytest.approx(b["due"][c], abs=1e-9)
            bound[c] += b["depth"][c] > 0
    assert min(bound.values()) >= 5                          # the limit held each of them on some days
    pays = [b for b in cut if b["depth"]["cha01"] > 0 and b["shares"]["cha01"]["east"] > 1.0]
    assert pays and all(-b["shares"]["cha01"]["west"] > 1.0 for b in pays)  # the east's gain pays for the west's loss


def test_a_model_with_drains_and_no_rivers(libmf6, tmp_path):
    """The east has no river package at all: its drain seeps to a channel whose reaches are in the west, and the west's stages are lowered against the east's seepage as in the whole model."""
    west = {"riv": {"cha01": {(4, c): (90.6, 60.0, 86.0) for c in range(CUT)}},
            "drn": {"cha01": {(3, 7): (88.6, 5.0, None)}}}
    got = {}
    for how in ("whole", "cut"):
        mf = started(how, build(RUNS / f"cross-drains-{how}", 10, how, entries=west))
        try:
            rows = []
            for day in range(10):
                mf.prepare_day()
                if day == 0:
                    ex = exchange(mf, settings(tmp_path, how, west), ["cha01"])
                mf.solve_day(ex.limit({"cha01": 20.0}))
                due = ex.after_solve()
                rows.append((due["cha01"], ex.seepage["cha01"], ex.lowered["cha01"]))
                ex.end_day()
            got[how] = np.array(rows)
            if how == "cut":
                assert ex.parts[1].package is None and ex.shared == {"cha01": ["west", "east"]}
        finally:
            mf.finalize()
    assert (got["whole"][:, 1] > 0.1).all() and (got["whole"][:, 2] > 0).any()
    np.testing.assert_allclose(got["cut"], got["whole"], rtol=0, atol=1e-5)
    assert (-got["cut"][:, 0] <= 20.0 + 1e-4).all()


# ---------- coupled with SWAT+ ----------
DAYS = 200
LOSING = {  # Osu_1hru's one channel: losing along row 4 in the west, gaining in the east, more than it has on dry days
    "riv": {"cha01": {(4, c): (90.0 if c < 4 else 88.9, 40.0, 86.0) for c in range(N)}},
    "drn": {"cha01": {(7, 2): (89.1, 2.0, None), (7, 8): (89.1, 2.0, None)}},
    "lakes": {"cha01": {(1, 8): (89.6, 5.0, 86.0)}}}


@pytest.fixture
def asked(monkeypatch):
    """What each day's limit was given, each channel's water, in order."""
    got = []
    real = X.supply_limit

    def record(parts, available, today=None):
        got.append(dict(available))
        return real(parts, available, today)
    monkeypatch.setattr(X, "supply_limit", record)
    return got


def no_more_than_it_has(t, asked, channel="cha01"):
    """Every day's loss, over all the models, within the water the limit was given."""
    loss, have = -t[f"exchange:{channel}:to_stream"], np.array([a[channel] for a in asked])
    assert len(loss) == len(have)
    assert (loss <= have + 1e-4).all()
    return (t[f"exchange:{channel}:stage_lowered_m"] > 0).sum()


def test_the_cut_model_coupled_gives_the_whole_models_ledger(swatplus, tmp_path, asked):
    got = {}
    for how in ("whole", "cut"):
        asked.clear()
        ws = build(RUNS / f"cross-coupled-{how}", DAYS, how, entries=LOSING)
        t, h, b = run(coupled(tmp_path, how, ws, LOSING), f"cross-{how}-run", DAYS)
        assert no_more_than_it_has(t, asked) > 10            # days the limit held it
        got[how] = (t, h)
    (a, ha), (c, hc) = got["whole"], got["cut"]
    np.testing.assert_allclose(as_whole(hc), ha, rtol=0, atol=1e-9)
    compared = 0
    for k in a:
        if k.startswith("groundwater:boundary:") or k.endswith("closure_share"):
            continue                                         # by model in the cut run
        np.testing.assert_allclose(c[k], a[k], rtol=1e-7, atol=1e-6, err_msg=k)
        compared += 1
    assert compared > 20
    west, east = (c[f"exchange:cha01:to_stream:{m}"] for m in MODELS["cut"])
    np.testing.assert_allclose(west + east, c["exchange:cha01:to_stream"], rtol=1e-9, atol=1e-9)
    assert (west * east < -1.0).any()                        # one side losing while the other gains
    assert not any(k.startswith("exchange:cha01:to_stream:") for k in a)
    np.testing.assert_allclose(c["groundwater:boundary:west/regional"] + c["groundwater:boundary:east/regional"],
                               a["groundwater:boundary:regional"], rtol=1e-7, atol=1e-6)
    for m in MODELS["cut"]:
        assert np.abs(c[f"groundwater:{m}:closure_share"]).max() < 1e-6


def test_a_restart_with_a_channel_in_both_models(swatplus, tmp_path):
    ws = build(RUNS / "cross-restart", 90, "cut", entries=LOSING)
    cfg = lambda: coupled(tmp_path, "cut", ws, LOSING)  # noqa: E731
    ta, ha, _ = run(cfg(), "cross-unbroken", 90)
    run(cfg(), "cross-warm", 90, until=47)
    tb, hb, _ = run(cfg(), "cross-restarted", 90, restart=RUNS / "cross-warm-state")
    assert np.array_equal(ha, hb) and set(ta) == set(tb)
    for k in ta:
        assert np.array_equal(ta[k], tb[k], equal_nan=True), k


def test_a_refined_inset_with_a_channel_across_its_edge(swatplus, tmp_path, asked):
    """The channel enters the inset and leaves it again, its entries a third the size there; its stage from SWAT+'s
    depth in both models."""
    ws = build(RUNS / "cross-inset", DAYS, "inset", entries=LOSING)
    cfg = coupled(tmp_path, "inset", ws, LOSING)
    found, notes = check(cfg, "cross-inset-check")
    assert found == []
    assert any(n.startswith("exchange: channel cha01 is in parent and inset: one exchange, and one limit") for n in notes)
    asked.clear()
    t, _, b = run(cfg, "cross-inset-run", DAYS)
    assert no_more_than_it_has(t, asked) > 10
    parent, inset = (t[f"exchange:cha01:to_stream:{m}"] for m in MODELS["inset"])
    assert np.abs(parent).max() > 1 and np.abs(inset).max() > 1
    np.testing.assert_allclose(parent + inset, t["exchange:cha01:to_stream"], rtol=1e-9, atol=1e-9)
    for k in ("groundwater:closure_share", "groundwater:parent:closure_share", "groundwater:inset:closure_share"):
        assert np.abs(t[k]).max() < 1e-6, k
    np.testing.assert_allclose(t["recharge:received"], t["recharge:made"], rtol=1e-6, atol=1e-6)
    link = b.link_report()
    assert abs(link["residual_m3"]) < 1e-6 * link["exchanged_m3"]

    cfg = coupled(tmp_path, "inset", ws, LOSING)
    cfg.rivers = {"package": "riv", "map": cfg.exchange["map"], "stage": "surface_depth", "bed_thickness": 3.0}
    asked.clear()
    t, _, b = run(cfg, "cross-inset-depth", 60)
    no_more_than_it_has(t, asked)
    assert [mf.model for mf, *_ in b.rivers] == ["PARENT", "INSET"]
    for k in ("groundwater:closure_share", "groundwater:parent:closure_share", "groundwater:inset:closure_share"):
        assert np.abs(t[k]).max() < 1e-6, k


def check(cfg, name):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Basin.check(cfg, run=name)


def test_a_wellfield_on_both_sides_of_the_edge(swatplus, tmp_path):
    """One user's wells in the parent and in the inset, as one wellfield: each well's share from its own model, the
    shares summing to the user's total. It needed nothing new: each ``[[wells]]`` entry names its model."""
    ws = build(RUNS / "cross-wellfield", 40, "inset", entries=LOSING)
    cfg = coupled(tmp_path, "inset", ws, LOSING)
    cfg.wells = [C.WellConfig("out", "wel_field", (1, 1, 2), add=True, model="parent"),
                 C.WellConfig("in", "wel_field", (1, 2, 9), add=True, model="inset")]
    cfg.wellfields = {"town": {"well:out": 0.7, "well:in": 0.3}}
    cfg.users = config().users
    cfg.users[0].withdrawal = "wellfield:town"
    t, _, _ = run(cfg, "cross-wellfield-run", 40)
    asked_ = t["route:wellfield:town:requested"]
    assert asked_.min() > 0
    np.testing.assert_allclose(t["route:well:out:delivered"], 0.7 * asked_, rtol=1e-9)
    np.testing.assert_allclose(t["route:well:in:delivered"], 0.3 * asked_, rtol=1e-9)
    np.testing.assert_allclose(t["route:wellfield:town:delivered"], asked_, rtol=1e-9)
    for k in ("groundwater:parent:closure_share", "groundwater:inset:closure_share"):
        assert np.abs(t[k]).max() < 1e-6, k


# ---------- refused ----------
def refusal(how_built: dict, spec, tmp_path, name: str) -> str:
    mf = started("cut", build(RUNS / f"cross-{name}", 2, "cut", **how_built))
    try:
        mf.prepare_day()
        with pytest.raises(ValueError) as e:
            exchange(mf, spec, list(spec.pop("channels")))
        return str(e.value)
    finally:
        mf.finalize()


def test_refused(libmf6, tmp_path):
    river = {"riv": {"cha01": {(4, c): (90.0, 40.0, 86.0) for c in range(N)}}}
    # SFR's channels are each in one model
    said = refusal({"entries": river, "sfr": True}, {**settings(tmp_path, "cut", river), "channels": ["cha01"]},
                   tmp_path, "refused-sfr")
    assert "channels in more than one model through SFR aren't built: cha01 (west, east)" in said
    # the models sharing a channel are solved together
    said = refusal({"entries": river, "separate": True}, {**settings(tmp_path, "cut", river), "channels": ["cha01"]},
                   tmp_path, "refused-apart")
    assert "channel cha01 has entries in west and east, which MODFLOW 6 doesn't solve together" in said
    # a drains' row in a model without the package was dropped
    drains = {**river, "drn": {"cha01": {(7, 2): (89.0, 2.0, None)}}}
    spec = settings(tmp_path, "cut", {**river, "drn": {"cha01": {(7, 2): (), (7, 8): ()}}})
    said = refusal({"entries": drains}, {**spec, "channels": ["cha01"]}, tmp_path, "refused-drains")
    assert "[exchange] drains: the map has rows in east, which has no package 'drn'" in said

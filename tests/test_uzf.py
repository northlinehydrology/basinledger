"""SWAT+'s percolation into MODFLOW 6's unsaturated zone (``[recharge.uzf]``, coupling/uzf.py; docs/design.md, "The
unsaturated zone through MODFLOW 6's UZF").

The test aquifer (examples/synthetic/model.py's ``build_uzf``): 10 x 10 cells under Osu_1hru, three layers, the water
table held in layer 2 by the river, about 6 m below the land; UZF on the seven east columns, its land cells in layer 1
chained to UZF cells in layers 2 and 3; plain recharge on the three columns by the river.

MODFLOW 6 alone (libmf6): the start-up's refusals, each and all at once; the water reaching the groundwater in layer
2, where the water table is, through the chain; why convertible storage is checked (with layer 2 confined, the chain
empties its profile on the first day); UZF's own budget each day; and its waves carried across a restart bit for bit
(and not without them).

On the models (SWAT+ and MODFLOW 6): every ledger pair closes each day; what left the soil is UZF's plus the
recharge package's; UZF's infiltration = its flow to the water table + its storage change + rejected, within its
residual; its water at each day's end follows its daily change; the water arrives later than it left the soil; a
restart carries the waves bit for bit, and a restart across a change of the setting is refused; the delay on the
other cells; the refusals of a run that would count UZF's water twice or start it steady.
"""

from __future__ import annotations

import datetime as dt
import functools
import importlib.util
import json
import shutil
import warnings

import numpy as np
import pytest

from basinledger import config as C
from basinledger.coupling import uzf as UZ
from basinledger.coupling.modflow6 import Modflow6
from conftest import ROOT, RUNS

EX = ROOT / "examples" / "synthetic"
START = dt.date(2010, 1, 1)
LAND = np.arange(100)  # layer 1's nodes: the recharge map's cells (all:hru0001)


@functools.cache
def synthetic():
    spec = importlib.util.spec_from_file_location("synthetic_model", EX / "model.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def model(name: str, days: int = 30, **kw) -> Modflow6:
    ws = RUNS / f"uzf-alone-{name}"
    shutil.rmtree(ws, ignore_errors=True)
    ws.mkdir(parents=True)
    synthetic().build_uzf(ws, days, START, **kw)
    return Modflow6(ws)


def refused(name: str, mapped=LAND, chosen=None, **kw) -> str:
    """The start-up's message for a model built with ``kw``."""
    mf = model(name, **kw)
    try:
        with pytest.raises(ValueError) as e:
            UZ.UzfLink(mf, "uzf", mapped, chosen)
        return str(e.value)
    finally:
        mf.finalize()


# --- the setting ----------------------------------------------------------------------------------------------------

def variant(tmp_name: str, text: str):
    p = EX / f"_{tmp_name}.toml"
    p.write_text(text)
    return p


def test_config_reads_the_setting():
    cfg = C.load(EX / "uzf.toml")
    assert cfg.recharge_uzf == {"package": "uzf", "cells": EX / "maps" / "uzf_cells.csv", "sy_tolerance": 1e-6,
                                "closure_rtol": 1e-6}
    assert C.load(EX / "basin.toml").recharge_uzf is None


@pytest.mark.parametrize("change, match", [
    (('[recharge.uzf]\npackage = "uzf"', '[recharge.uzf]\npackage = "uzf"\nwaves = 7'), "takes package, cells"),
    (('package = "uzf"\n', ''), "package names the model's UZF package"),
    (('package = "uzf"\n', 'package = "uzf"\nsy_tolerance = -1\n'), "sy_tolerance is a number"),
    (('[exchange]', '[transport.nitrate]\nrecharge = 0.002\nstream = 0.002\n\n[exchange]'), "UZT"),
    (('builder = "model:build_uzf"', 'builder = "model:build_uzf"\nsteps = "own"'), "own steps isn't built"),
    (('[exchange]', '[replay]\nrecord = "record"\n\n[exchange]'), "with \\[replay\\] isn't built"),
])
def test_config_refusals(change, match):
    text = (EX / "uzf.toml").read_text().replace(*change, 1)
    if "own" in change[1]:  # one-way links only at MODFLOW 6's own steps
        text = text[: text.index("[exchange]")]
    p = variant("uzf_refused", text)
    try:
        with pytest.raises(ValueError, match=match):
            C.load(p)
    finally:
        p.unlink()


def test_cells_listed_twice_refused(tmp_path):
    f = tmp_path / "cells.csv"
    f.write_text("layer,row,col\n0,0,3\n0,0,3\n")
    with pytest.raises(ValueError, match="more than once"):
        UZ.read_cells(f, lambda *c: c[1] * 10 + c[2])


# --- MODFLOW 6 alone: the checks ------------------------------------------------------------------------------------

def test_the_model_as_built_passes(libmf6):
    mf = model("ok")
    try:
        u = UZ.UzfLink(mf, "uzf", LAND)
        assert u.summary_cells() == {"land": 70, "chained": 140, "all": 210}
        assert u.on.sum() == 70 and np.all(u.on[100:] == 0)  # land cells in layer 1 only
        cells = UZ.read_cells(EX / "maps" / "uzf_cells.csv", mf.node)
        UZ.UzfLink(mf, "uzf", LAND, cells)  # the study's choice, equal to the model's land cells
    finally:
        mf.finalize()


def test_et_seepage_and_mover_refused(libmf6):
    msg = refused("all-three", et=True, seepage=True, mover=True)
    assert "simulates ET" in msg and "seepage (SIMULATE_GWSEEP)" in msg and "in the mover" in msg  # all at once


def test_confined_storage_under_a_chained_cell_refused(libmf6):
    msg = refused("confined", confined=[1])
    assert "140 UZF cells sit where storage is confined" not in msg  # layer 2's 70 cells, not every cell
    assert "70 UZF cells sit where storage is confined" in msg and "chained below another" in msg


def test_specific_yield_against_thts_less_thtr(libmf6):
    msg = refused("sy", sy=0.15)
    assert "210 UZF cells' specific yield differs" in msg and "SY 0.15" in msg
    mf = model("sy-tolerated", sy=0.40)  # 0.003 from thts - thtr = 0.397: stated as tolerated
    try:
        with pytest.raises(ValueError, match="specific yield differs"):
            UZ.UzfLink(mf, "uzf", LAND)
        UZ.UzfLink(mf, "uzf", LAND, sy_tolerance=0.01)
    finally:
        mf.finalize()


def test_the_choice_of_cells_held_to_the_model(libmf6, tmp_path):
    mf = model("cells")
    try:
        f = tmp_path / "cells.csv"
        synthetic().write_uzf_cells(f, columns=range(2, 9))  # one column more by the river, one fewer in the east
        with pytest.raises(ValueError, match="10 cells listed have no UZF land entry.*10 UZF land cells aren't listed"):
            UZ.UzfLink(mf, "uzf", LAND, UZ.read_cells(f, mf.node))
        river = np.array([r * 10 + c for r in range(10) for c in range(3)])  # a map of the river's three columns
        with pytest.raises(ValueError, match="70 UZF land cells aren't on the recharge map"):
            UZ.UzfLink(mf, "uzf", river)
    finally:
        mf.finalize()


def test_not_a_uzf_package_refused(libmf6):
    mf = model("not-uzf")
    try:
        with pytest.raises(ValueError, match="isn't a UZF package"):
            UZ.UzfLink(mf, "rch", LAND)
    finally:
        mf.finalize()


# --- MODFLOW 6 alone: the water -------------------------------------------------------------------------------------

def infiltration(days: int, seed: int = 4) -> np.ndarray:
    """A day's infiltration, m d-1, wet days and dry ones [test]."""
    rng = np.random.default_rng(seed)
    return np.where(rng.random(days) < 0.35, rng.exponential(0.006, days), 0.0)


def step(mf: Modflow6, u: UZ.UzfLink, rate: float) -> dict:
    mf.prepare_day()
    u.before_day()
    rates = np.zeros(len(mf.cell_area))
    rates[LAND] = rate
    set_ = u.set_infiltration(rates)
    mf.solve_day()
    d = u.after_solve()
    d["set"] = set_
    return d


def test_the_chain_puts_the_water_in_layer_2_where_the_water_table_is(libmf6):
    """Every day UZF's budget closes within its bound; the water reaches the groundwater through the chain at the
    layer-2 cells, where the water table is (nothing from the land cells in layer 1, nothing from layer 3), and the
    profile drains gently from the first day."""
    n = 240
    mf = model("chain", n)
    try:
        u = UZ.UzfLink(mf, "uzf", LAND)
        nodes = u.nodes
        layer = nodes // 100
        by_layer = np.zeros(3)
        days = []
        for f in infiltration(n):
            d = step(mf, u, f)
            q = mf.simvals("UZF")
            for k in range(3):
                by_layer[k] += q[layer == k].sum()
            assert d["set"] == pytest.approx(d["applied"], rel=1e-12, abs=1e-12)
            assert abs(d["residual"]) <= d["closure_bound"]
            days.append(d)
        head = mf.head()
    finally:
        mf.finalize()
    assert np.all((head[100:200] > 85.0) & (head[100:200] < 97.0))  # the water table in layer 2
    assert by_layer[1] > 0 and by_layer[0] == 0.0 and by_layer[2] == 0.0
    to_wt = np.array([d["to_water_table"] for d in days])
    assert to_wt.sum() == pytest.approx(by_layer[1], rel=1e-12)
    first = days[0]
    assert 0 < first["to_water_table"] < 1e-3 * first["in_storage"]  # drains; doesn't empty
    # over the run: what went in = what reached the water table + what UZF kept + its small residual
    applied = sum(d["applied"] for d in days)
    kept = days[-1]["in_storage"] - u.start
    residual = sum(d["residual"] for d in days)
    assert sum(d["storage_change"] for d in days) == pytest.approx(kept, rel=1e-9)
    assert applied == pytest.approx(to_wt.sum() + kept + residual, rel=1e-12)
    assert abs(residual) < 1e-6 * applied


def test_with_layer_2_confined_the_chain_gives_the_groundwater_nothing(libmf6):
    """Why convertible storage is checked. The model as built, and the same with layer 2's storage confined (where
    the water table is), run without the link's checks, 3 mm a day infiltrating from the third day: the convertible
    one drains to the water table every day; the confined one gives it nothing, day after day, and every drop
    infiltrated piles up in UZF. (The Dowagiac's one column, its water table held from below by a head boundary,
    failed the other way: it emptied its profile on the first day and gave nothing after; scripts/uzf_chain_column.py.)
    Either way the chain's answer is wrong without convertible storage where the water table sits."""
    out = {}
    for name, kw in (("convertible", {}), ("confined-run", {"confined": [1]})):
        mf = model(f"chain-{name}", 8, **kw)
        try:
            u = UZ.UzfLink.__new__(UZ.UzfLink)  # the link without its checks, to see what they prevent
            u.mf6, u.package, u.closure_rtol = mf, "UZF", 1e-6
            u.nodes = mf.package_nodes("UZF")
            u.thtr = mf.get("THTR", mf.model, "UZF")[: len(u.nodes)]
            u.land = np.flatnonzero(mf.get_model_units("LANDFLAG", mf.model, "UZF")[: len(u.nodes)] == 1)
            u._finf, u._finf_buf, u._factor = "__INPUT__/GWF/UZF/FINF", np.zeros(len(u.nodes)), 1.0
            u.pending, u.started, u.start = None, False, None
            days = [step(mf, u, 0.003 if i >= 2 else 0.0) for i in range(8)]
            out[name] = days
        finally:
            mf.finalize()
    good, bad = out["convertible"], out["confined-run"]
    assert all(d["to_water_table"] > 0 for d in good)
    assert all(d["to_water_table"] == 0.0 for d in bad)
    np.testing.assert_allclose([d["storage_change"] for d in bad[2:]], [d["applied"] for d in bad[2:]], rtol=1e-9)
    assert bad[-1]["in_storage"] > 0.99 * (bad[0]["in_storage"] + sum(d["applied"] for d in bad))


def test_a_restart_carries_the_waves(libmf6):
    """The waves saved after 60 days and set back into a model of the remaining 60, after its first day is
    prepared: the restarted days are the unbroken run's bit for bit. Without them the heads part."""
    n, k = 120, 60
    rain = infiltration(n, seed=9)

    def run(name, days, rates, heads=None, state=None, save_at=None):
        mf = model(name, days)
        saved, out = None, []
        try:
            if heads is not None:
                mf.set_heads(heads)
            u = UZ.UzfLink(mf, "uzf", LAND)
            u.sync_water_table()
            if state is not None:
                u.restore(state)
            for i, f in enumerate(rates):
                d = step(mf, u, f)
                out.append((mf.head().copy(), d["to_water_table"], d["in_storage"]))
                if save_at == i + 1:
                    saved = (mf.head().copy(), u.state())
        finally:
            mf.finalize()
        return out, saved

    whole, (heads, state) = run("unbroken", n, rain, save_at=k)
    assert state["UZTHST"].shape[1] == int(state["NWAVST"].max()) < 1400  # only the waves in use are kept
    again, _ = run("restarted", n - k, rain[k:], heads=heads, state=state)
    for a, b in zip(whole[k:], again):
        assert np.array_equal(a[0], b[0]) and a[1] == b[1] and a[2] == b[2]
    cold, _ = run("restarted-cold", n - k, rain[k:], heads=heads)
    assert max(np.abs(a[0] - b[0]).max() for a, b in zip(whole[k:], cold)) > 1e-4
    assert abs(sum(a[1] for a in whole[k:]) - sum(b[1] for b in cold)) > 0.01 * sum(a[1] for a in whole[k:])


def test_a_restarts_state_checked_against_the_model(libmf6):
    mf = model("state-check")
    try:
        u = UZ.UzfLink(mf, "uzf", LAND)
        s = u.state()
        bad = dict(s, NWAVST=s["NWAVST"][:-1])
        with pytest.raises(ValueError, match="saved UZF NWAVST"):
            u.restore(bad)
        with pytest.raises(ValueError, match="lacks"):
            u.restore({k: v for k, v in s.items() if k != "UZTHST"})
    finally:
        mf.finalize()


# --- on the models ------------------------------------------------------------------------------------------------

def run(tag, days, cfg=None, restart=None, cut=None, save=None, notes=None):
    from basinledger.driver import Basin
    cfg = cfg or C.load(EX / "uzf.toml")
    cfg.run_folder = RUNS
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        b = Basin(cfg, run=f"uzf-{tag}", days=days, restart=restart)
        try:
            b.run(cut)
            b.head_end = b.mf6.head().copy()
            if save:
                b.save(save)
            b.write_outputs()
        finally:
            b.finalize()
    if notes is not None:
        notes.extend(str(x.message) for x in w)
    return b


def test_the_link_closes_every_day_and_the_water_arrives_late(swatplus):
    n = 730
    notes = []
    b = run("two-years", n, notes=notes)
    t = b.ledger.table()
    # what left the soil: UZF's cells' share and the recharge package's
    np.testing.assert_allclose(t["recharge:to_uzf"] + t["recharge:to_rch"], t["recharge:sent"], rtol=1e-12)
    assert np.nansum(t["recharge:to_uzf"]) == pytest.approx(0.7 * np.nansum(t["recharge:sent"]), rel=1e-9)
    np.testing.assert_allclose(t["uzf:applied"], t["recharge:to_uzf"], rtol=1e-12, atol=1e-9)
    # UZF's budget: infiltration = to the water table + its storage change + rejected + its residual, every day
    np.testing.assert_allclose(t["uzf:applied"], t["uzf:to_water_table"] + t["uzf:storage_change"]
                               + t["uzf:rejected"] + t["uzf:residual"], rtol=1e-12, atol=1e-9)
    assert np.all(np.abs(t["uzf:residual"]) <= t["uzf:closure_bound"])
    assert np.nanmax(np.abs(t["uzf:closure_share"])) < 1e-8
    assert np.nansum(t["uzf:rejected"]) == 0.0  # 6 m down, VKS 0.5 m d-1: nothing turned away
    # the water UZF holds follows its daily change
    s = json.loads((b.folder / "outputs" / "summary.json").read_text())["recharge_uzf"]
    np.testing.assert_allclose(s["in_storage_start_m3"] + np.cumsum(t["uzf:storage_change"]), t["uzf:in_storage"],
                               rtol=1e-12, atol=1e-6)
    assert s["infiltration_m3"] == pytest.approx(s["to_water_table_m3"] + s["storage_change_m3"] + s["rejected_m3"]
                                                 + s["residual_m3"], rel=1e-12)
    assert s["cells"] == {"land": 70, "chained": 140, "all": 210}
    assert abs(s["residual_m3"]) < 1e-7 * s["infiltration_m3"]
    # the groundwater took the recharge package's water and UZF's, and nothing else
    np.testing.assert_allclose(t["recharge:received"], t["recharge:to_rch"] + t["uzf:to_water_table"], rtol=1e-9,
                               atol=1e-6)
    # later: the mean day UZF's water reached the water table comes after the mean day it left the soil, by months
    days = np.arange(n)
    into, out = t["recharge:to_uzf"], t["uzf:to_water_table"]
    late = out[365:]  # the second year, after the first year's starting profile has drained
    assert (days[365:] * late).sum() / late.sum() > (days * into).sum() / into.sum() + 60
    # what Basin Ledger took over: the UZF package is the link's
    row = next(r for r in b.takeover if r.package == "uzf")
    assert row.role == "Basin Ledger's" and "UZF" in row.what
    assert any("UZF takes SWAT+'s percolation as infiltration on 70 cells" in x for x in notes)


def test_a_restart_carries_the_waves_on_the_models(swatplus):
    n, k = 400, 200
    a = run("unbroken", n)
    run("warm", n, cut=k, save=RUNS / "uzf-state")
    with np.load(RUNS / "uzf-state" / "uzf.npz") as z:
        assert z["UZTHST"].shape[1] <= 1400 and np.isfinite(z["start_m3"][0])
    b = run("restarted", n, restart=RUNS / "uzf-state")
    ta, tb = a.ledger.table(), b.ledger.table()
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key
    assert np.array_equal(a.head_end, b.head_end)
    sa = json.loads((a.folder / "outputs" / "summary.json").read_text())["recharge_uzf"]
    sb = json.loads((b.folder / "outputs" / "summary.json").read_text())["recharge_uzf"]
    assert sa == sb
    # across a change of the setting, refused either way
    from basinledger.driver import Basin
    cfg = C.load(EX / "uzf.toml")
    cfg.run_folder = RUNS
    cfg.recharge_uzf = None
    with warnings.catch_warnings(), pytest.raises(ValueError, match="holds UZF's waves"):
        warnings.simplefilter("ignore")
        Basin(cfg, run="uzf-refused", days=n, restart=RUNS / "uzf-state").finalize()
    shutil.copytree(RUNS / "uzf-state", RUNS / "uzf-state-without", dirs_exist_ok=True)
    (RUNS / "uzf-state-without" / "uzf.npz").unlink()
    cfg = C.load(EX / "uzf.toml")
    cfg.run_folder = RUNS
    with warnings.catch_warnings(), pytest.raises(ValueError, match="has no UZF waves"):
        warnings.simplefilter("ignore")
        Basin(cfg, run="uzf-refused", days=n, restart=RUNS / "uzf-state-without").finalize()


def test_the_delay_on_the_other_cells(swatplus):
    """[recharge.delay] with [recharge.uzf]: the delay takes the recharge package's share only, and needs a tau only
    on the cells UZF doesn't take."""
    cfg = C.load(EX / "uzf.toml")
    cfg.recharge_delay = {"tau_days": 30.0}
    b = run("delay", 120, cfg)
    t = b.ledger.table()
    np.testing.assert_allclose(t["recharge:delay:released"] + t["recharge:delay:store_change"], t["recharge:to_rch"],
                               rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(t["recharge:received"], t["recharge:delay:released"] + t["uzf:to_water_table"],
                               rtol=1e-9, atol=1e-6)
    tau = b.recharge.delay.tau
    uzf_nodes = np.flatnonzero(b.recharge.uzf.on)
    assert np.all(tau[np.setdiff1d(np.arange(100), uzf_nodes)] == 30.0)
    assert np.all(b.recharge.delay.store[uzf_nodes] == 0.0)  # nothing of UZF's goes through the store


def test_a_model_with_uzf_but_no_link_is_refused(swatplus):
    from basinledger.driver import Basin
    cfg = C.load(EX / "uzf.toml")
    cfg.run_folder = RUNS
    cfg.recharge_uzf = None
    with warnings.catch_warnings(), pytest.raises(ValueError, match=r"name it in\s+\[recharge.uzf\]"):
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="uzf-unlinked", days=5)
        try:
            b.run()
        finally:
            b.finalize()


def test_a_steady_period_refused(swatplus):
    from basinledger.driver import Basin
    cfg = C.load(EX / "uzf.toml")
    cfg.run_folder = RUNS
    cfg.mf6_builder_args = {"steady": True}
    with warnings.catch_warnings(), pytest.raises(ValueError, match="transient throughout"):
        warnings.simplefilter("ignore")
        Basin(cfg, run="uzf-steady", days=5).finalize()


# The mix: UZF where the water table is deep, the delay's store everywhere else, a ring of store cells around the
# basin (the Dowagiac's plan, Dec 6, 2026), and the ring switched to UZF as a check
BASIN = [(r, c) for r in range(1, 9) for c in range(2, 9)]  # 56 cells; the other 44 are the ring, the river's included
DEEP = [(r, c) for r, c in BASIN if c >= 3]                 # 48: the basin's cells away from the river take UZF
RING = [(r, c) for r in range(10) for c in range(10) if (r, c) not in BASIN]


def mixed(tag, uzf_cells):
    """uzf.toml with UZF on ``uzf_cells`` and the delay on every other cell, from one tau map covering every cell
    (the basin's 20 days, the ring's 60), so switching cells between the two changes the cells file and the model's
    UZF package only."""
    folder = RUNS / f"uzf-mix-inputs-{tag}"  # beside the run's own folder, which a run clears
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    synthetic().write_uzf_cells(folder / "uzf_cells.csv", cells=uzf_cells)
    with open(folder / "tau.csv", "w") as f:
        f.write("layer,row,col,tau_days\n")
        for r in range(10):
            for c in range(10):
                f.write(f"0,{r},{c},{20.0 if (r, c) in BASIN else 60.0}\n")
    cfg = C.load(EX / "uzf.toml")
    cfg.mf6_builder_args = {"cells": uzf_cells}
    cfg.recharge_uzf = dict(cfg.recharge_uzf, cells=folder / "uzf_cells.csv")
    cfg.recharge_delay = {"map": folder / "tau.csv"}
    return cfg


def run_watching_the_seam(tag, days, cfg):
    """A coupled run that keeps, each day, every cell's share of the surface model's recharge (m d-1) as the map
    gave it, what went on to the recharge package's side (the delay's store), and the infiltration UZF holds in its
    input on that cell, read back from MODFLOW 6's memory."""
    from basinledger.driver import Basin
    cfg.run_folder = RUNS
    seen = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=f"uzf-mix-{tag}", days=days)
        try:
            link, u = b.recharge, b.recharge.uzf
            split = link._to_uzf

            def watched(cells):
                rest = split(cells)
                finf = np.asarray(u.mf6.api.get_value(u._finf), float)[: len(u.nodes)] * u._factor
                took = np.zeros_like(cells)
                np.add.at(took, u.nodes[u.land], finf[u.land])
                seen.append((cells.copy(), rest.copy(), took, link.to_uzf, link.to_rch))
                return rest

            link._to_uzf = watched
            b.run()
            b.write_outputs()
        finally:
            b.finalize()
    return b, seen


def test_the_seam_between_uzf_and_the_store_conserves_cell_by_cell(swatplus):
    n = 365
    b, seen = run_watching_the_seam("ring", n, mixed("ring", DEEP))
    u, d = b.recharge.uzf, b.recharge.delay
    on = u.on
    area = b.mf6.cell_area
    assert on[:100].sum() == len(DEEP) and not on[100:].any()
    assert len(seen) == n
    for cells, rest, took, to_uzf, to_rch in seen:
        # every cell's water goes one way, whole: UZF's cells into UZF and none to the package, the rest the reverse
        assert np.array_equal(took[on], cells[on]) and not rest[on].any()
        assert np.array_equal(rest[~on], cells[~on]) and not took[~on].any()
        assert to_uzf + to_rch == pytest.approx(float(np.sum(cells * area)), rel=1e-12)
    t = b.ledger.table()
    # the day's pairs: each side of the seam closes, and the groundwater took both sides' water
    np.testing.assert_allclose(t["recharge:to_uzf"] + t["recharge:to_rch"], t["recharge:sent"], rtol=1e-12)
    np.testing.assert_allclose(t["uzf:applied"], t["recharge:to_uzf"], rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(t["recharge:delay:released"] + t["recharge:delay:store_change"], t["recharge:to_rch"],
                               rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(t["uzf:applied"], t["uzf:to_water_table"] + t["uzf:storage_change"]
                               + t["uzf:rejected"] + t["uzf:residual"], rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(t["recharge:received"], t["recharge:delay:released"] + t["uzf:to_water_table"],
                               rtol=1e-9, atol=1e-6)
    assert np.all(np.abs(t["uzf:residual"]) <= t["uzf:closure_bound"])
    # the run: what left the soil = into the groundwater + what the store and UZF still hold + UZF's residual
    sent, held = np.nansum(t["recharge:sent"]), d.in_store()
    s = json.loads((b.folder / "outputs" / "summary.json").read_text())["recharge_uzf"]
    kept = s["in_storage_end_m3"] - s["in_storage_start_m3"]
    assert sent == pytest.approx(np.nansum(t["recharge:received"]) + held + kept + s["rejected_m3"]
                                 + s["residual_m3"], rel=1e-9)
    assert np.nansum(t["recharge:to_uzf"]) == pytest.approx(0.48 * sent, rel=1e-9)  # one HRU, spread evenly
    # the store holds water on its own cells, the ring and the basin's column nearest the river, and none on UZF's
    assert np.all(d.store[:100][~on[:100]] > 0) and not d.store[on].any()
    assert np.all(d.tau[on] > 0)  # the tau map covers UZF's cells too, unused there: switching a cell needs no new map
    assert s["rejected_m3"] == 0.0


def test_the_ring_switched_to_uzf(swatplus):
    """The study's check: the same run with the ring on UZF, from the cells file and the model's UZF package only."""
    n = 365
    a, _ = run_watching_the_seam("ring-store", n, mixed("ring-store", DEEP))
    b, seen = run_watching_the_seam("ring-uzf", n, mixed("ring-uzf", DEEP + RING))
    ta, tb = a.ledger.table(), b.ledger.table()
    on = b.recharge.uzf.on
    assert on[:100].sum() == 92  # the basin's river column alone stays on the store
    for cells, rest, took, _, _ in seen:
        assert np.array_equal(took[on], cells[on]) and not rest[on].any() and not took[~on].any()
    # the soil's water is the same: only where it goes below the soil changes
    np.testing.assert_allclose(tb["recharge:sent"], ta["recharge:sent"], rtol=1e-12)
    sent = np.nansum(tb["recharge:sent"])
    assert np.nansum(tb["recharge:to_uzf"]) == pytest.approx(0.92 * sent, rel=1e-9)
    assert np.nansum(ta["recharge:to_uzf"]) == pytest.approx(0.48 * sent, rel=1e-9)
    for t in (ta, tb):
        np.testing.assert_allclose(t["recharge:received"], t["recharge:delay:released"] + t["uzf:to_water_table"],
                                   rtol=1e-9, atol=1e-6)
        assert np.all(np.abs(t["uzf:residual"]) <= t["uzf:closure_bound"])
    # and the groundwater sees the difference: the ring's water through UZF arrives on its own time
    assert not np.allclose(ta["recharge:received"], tb["recharge:received"], rtol=1e-3)

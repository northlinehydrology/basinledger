"""A system's sewer split across plants by share (design 0028, B17; chain.py): ``outfalls = [{route, share, effluent,
temperature}, ...]``, each share a constant or 12 monthly values, or dated in ``outfall_shares``. Yesterday's sewer
leaves through each plant at the day's share, each at its own effluent; reuse takes from every plant in proportion
to its outflow, at its own concentration. Every pair closes: each plant's outflow = its outfall + its reuse, and the
system's are their sums."""

from __future__ import annotations

import datetime as dt
import warnings

import numpy as np
import pytest

from basinledger import config as C
from basinledger.chain import UtilityChain, ordered
from basinledger.ledger import FLOAT32, Ledger
from conftest import ROOT, RUNS

DAY = 86400.0
JAN = dt.date(2010, 1, 15)
SP = ["nitrate"]


def town(tmp_path=None, **kw):
    c = {"name": "town", "losses": 0.0, "sources": [{"route": "well:a", "share": 1.0}],
         "customers": [{"name": "homes", "demand": 0.002, "sewered": 1.0}],
         "outfalls": [{"route": "swat:point_source:east", "share": [0.8] * 6 + [0.6] * 6,
                       "effluent": {"nitrate": 0.01}},
                      {"route": "swat:point_source:west", "share": [0.2] * 6 + [0.4] * 6}],
         "effluent": {"nitrate": "sewer"}}
    c.update(kw)
    return UtilityChain.from_config(c, tmp_path)


def day(systems, L, date, mass=False, c_well=0.002):
    for s in systems.values():
        s.plan(L, date, systems)
    for s in systems.values():
        s.release(L, date)
        if mass:
            s.mass_release(L, date, SP)
    for s in systems.values():
        for r, v in s._day["requests"].items():
            if not r.startswith(("effluent:", "utility:")):
                L.enter(f"route:{r}:requested", v)
                L.enter(f"route:{r}:delivered", v)
    for s in systems.values():
        s.share(L, systems)
    for s in systems.values():
        s.settle(L)
    if mass:
        for s in systems.values():
            cs = {src.route: {"nitrate": systems[src.effluent].effluent_concentration("nitrate") if src.effluent
                              else c_well} for src in s.sources}
            s.mass_settle(L, date, SP, cs)
    L.close_day()


def test_yesterdays_sewer_leaves_through_each_plant_at_its_share():
    L = Ledger()
    t = town()
    systems = {"town": t}
    t.declare(L, rtol=FLOAT32)
    day(systems, L, JAN)
    sewer = t.held["sewer"]
    reqs = t.release(L, dt.date(2010, 7, 1))
    assert reqs == {"swat:point_source:east": pytest.approx(0.6 * sewer), "swat:point_source:west": pytest.approx(0.4 * sewer)}
    assert t.routes()[-2:] == ["swat:point_source:east", "swat:point_source:west"]


def test_each_plants_own_effluent_and_the_reuse_from_all_of_them(tmp_path):
    L = Ledger()
    t = town(tmp_path)
    dc = UtilityChain.from_config({"name": "dc", "outfall": "outfall:dc", "sources": [{"route": "effluent:town",
                                   "share": 1.0}], "customers": [{"name": "cooling", "demand": 0.0005, "consumed": 1.0}]})
    systems = ordered({"town": t, "dc": dc})
    for s in systems.values():
        s.declare(L, rtol=FLOAT32)
        s.declare_mass(L, SP)
    for d in range(4):
        day(systems, L, JAN + dt.timedelta(days=d), mass=True)
    T = L.table()
    k, n = "utility:town:", "utility:town:nitrate:"
    out, reuse = T[k + "plant_outflow"], T[k + "reuse"]
    np.testing.assert_allclose(T[k + "plant:swat:point_source:east:outflow"], 0.8 * out, rtol=1e-12)
    np.testing.assert_allclose(T[k + "plant:swat:point_source:west:reuse"], 0.2 * reuse, rtol=1e-12)
    np.testing.assert_allclose(T[k + "outfall:swat:point_source:west"], 0.2 * (out - reuse), rtol=1e-12)
    # east at its stated effluent; west passes its share of the sewer's mass (the tap's nitrate)
    np.testing.assert_allclose(T[n + "outfall:swat:point_source:east:kg"], 0.01 * 0.8 * (out - reuse), rtol=1e-12)
    sewer_kg = np.r_[0.0, T[n + "sewer:kg"][:-1]]
    np.testing.assert_allclose(T[n + "outfall:swat:point_source:west:kg"] + 0.2 * reuse * 0.002,
                               0.2 * sewer_kg, rtol=1e-9, atol=1e-15)
    # the reuse's water is the plants' mixed by their outflow
    mix = 0.8 * 0.01 + 0.2 * 0.002
    np.testing.assert_allclose(T["utility:dc:nitrate:source:effluent:town:kg"][1:], mix * reuse[1:], rtol=1e-9)
    assert (reuse[1:] > 0).all()
    assert np.nanmax(np.abs(T[n + "closure_share"])) < 1e-12


def test_dated_shares(tmp_path):
    (tmp_path / "split.csv").write_text("date,outfall:a,outfall:b\n2010-01-01,1,0\n2010-01-03,0.25,0.75\n")
    t = UtilityChain.from_config({"name": "t", "sources": [{"route": "well:a", "share": 1.0}],
                                  "customers": [{"name": "h", "demand": 0.001, "sewered": 1.0}],
                                  "outfalls": [{"route": "outfall:a"}, {"route": "outfall:b"}],
                                  "outfall_shares": "split.csv"}, tmp_path)
    assert t.split(dt.date(2010, 1, 2)) == {"outfall:a": 1.0, "outfall:b": 0.0}
    assert t.split(dt.date(2011, 6, 1)) == {"outfall:a": 0.25, "outfall:b": 0.75}
    with pytest.raises(ValueError, match="no shares on or before 2009-12-31"):
        t.split(dt.date(2009, 12, 31))


@pytest.mark.parametrize("change, match", [
    ({"outfall": "outfall:x"}, "outfall or outfalls, not both"),
    ({"outfalls": [{"route": "outfall:a", "share": 0.5}, {"route": "outfall:b", "share": 0.4}]}, "sum to 0.9"),
    ({"outfalls": [{"route": "user:lagoon", "share": 0.5}, {"route": "outfall:b", "share": 0.5}]}, "not a user"),
    ({"outfalls": [{"route": "outfall:a", "share": 0.5}, {"route": "outfall:a", "share": 0.5}]}, "distinct"),
    ({"outfalls": [{"route": "outfall:a", "share": 0.5}, {"route": "outfall:b"}]}, "each of outfalls takes a share"),
    ({"temperature": 15.0}, "each states its own temperature"),
    ({"outfalls": [{"route": "outfall:a", "share": 1.0, "temperature": 15.0}]}, "only an outfall to a SWAT\\+ point"),
    ({"outfalls": [{"route": "outfall:a", "share": 1.0, "flow": 1}]}, "route, share, effluent, temperature"),
])
def test_bad_splits_are_refused(change, match):
    with pytest.raises(ValueError, match=match):
        town(**change)


def test_what_the_mass_needs_stated_is_each_plants_effluent():
    t = town(effluent={})
    assert t.missing(SP, True, {"well:a": set(SP)}) == ["effluent nitrate (outfalls ['swat:point_source:west'])"]


def test_coupled_with_a_point_sources_heat_and_load(swatplus):
    """On the synthetic SWAT+ run: the town's sewer to two point sources on its channel, each with its own
    temperature; SWAT+ takes each plant's water, every pair closes."""
    from basinledger.driver import Basin
    cfg = C.load(ROOT / "examples" / "synthetic" / "surface.toml")
    cfg.run_folder = RUNS
    cfg.rules = []
    cfg.users = []
    cfg.point_sources = [("east", "cha01"), ("west", "cha01")]
    cfg.utilities = [{"name": "town", "losses": 0.1, "sources": [{"route": "well:pw1", "share": 1.0}],
                      "customers": [{"name": "homes", "demand": 0.002, "sewered": 0.9, "consumed": 0.1}],
                      "outfalls": [{"route": "swat:point_source:east", "share": 0.7, "temperature": 18.0},
                                   {"route": "swat:point_source:west", "share": 0.3, "temperature": 12.0}]}]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="sewer-split", days=20)
        try:
            b.run()
        finally:
            b.finalize()
    T = b.ledger.table()
    out = T["utility:town:outfall"]
    assert (out[1:] > 0).all()
    for r, sh, temp in (("swat:point_source:east", 0.7, 18.0), ("swat:point_source:west", 0.3, 12.0)):
        np.testing.assert_allclose(T[f"route:{r}:delivered"], sh * out, rtol=1e-6, atol=1e-6)
        np.testing.assert_allclose(T[f"route:{r}:heat_m3C"][1:], temp * sh * out[1:], rtol=1e-12)

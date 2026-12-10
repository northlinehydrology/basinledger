"""Runs with or without a surface model (docs/components-and-links.md): the run's own clock, the links that need a
model refused without it, and the new combinations on the synthetic models, each a run that works on its own:

- users alone (users_alone.toml): ledger-only routes;
- MODFLOW 6 and a user (groundwater.toml): a well, a drawdown rule, the model's own recharge left as its own;
- SWMM alone (site_alone.toml) and SWMM over MODFLOW 6 (site_groundwater.toml).

A study built piece by piece adds models to a run that works. A one-way link leaves the model upstream of it as it
was: the site's own accounts are the same, to the byte, alone, over MODFLOW 6 and beside SWAT+.
"""

from __future__ import annotations

import warnings

import numpy as np
import pytest

from basinledger import config as C
from conftest import ROOT, RUNS

EX = ROOT / "examples" / "synthetic"


def load(name, **changes):
    cfg = C.load(EX / f"{name}.toml")
    cfg.run_folder = RUNS
    for k, v in changes.items():
        setattr(cfg, k, v)
    return cfg


def start(cfg, run):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Basin(cfg, run=run)


def run(cfg, name):
    b = start(cfg, name)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            b.run()
    finally:
        b.finalize()
    return b


def site_accounts(b, own_only=True):
    """The site's own accounts: what SWMM booked, apart from where its recharge went and what its land did in SWAT+
    (and the bound its rain is held to SWAT+'s by)."""
    t = b.ledger.table()
    return {k: v for k, v in t.items()
            if k.startswith("site:campus:") and not (own_only and (":recharge:" in k or ":swat_land:" in k
                                                                   or k.endswith(":rain:bound")))}


# ---------- the config ----------
@pytest.mark.parametrize("text, match", [
    ("[run]\ndays = 10\n", r"gives \[run\] start and days"),
    ("[run]\nstart = 2010-01-01\n", r"gives \[run\] start and days"),
    ("[run]\nstart = 2010-01-01T00:00:00\ndays = 3\n", "is a date"),
    ("[run]\nstart = 2010-01-01\ndays = 3\n[exchange]\npackage = \"riv\"\n", "need a surface model"),
    ("[run]\nstart = 2010-01-01\ndays = 3\n[recharge]\nmap = \"all:aqu001\"\n", "names only the package"),
    ("[run]\nstart = 2010-01-01\ndays = 3\n[recharge]\npackage = \"rch\"\n", r"for \[\[sites\]\]"),
])
def test_config_without_a_surface_model(tmp_path, text, match):
    p = tmp_path / "x.toml"
    p.write_text('name = "x"\n' + text)
    with pytest.raises(ValueError, match=match):
        C.load(p)


def test_config_reads_the_runs_clock():
    import datetime as dt
    cfg = C.load(EX / "groundwater.toml")
    assert cfg.surface is None and cfg.start == dt.date(2010, 1, 1) and cfg.days == 60
    assert cfg.models == ["modflow6"]
    assert C.load(EX / "basin.toml").start is None          # with a surface model, its start unless given


def test_routes_refused_without_their_model():
    from basinledger.ledger import Ledger
    from basinledger.routes import Router
    rt = Router(None, None, {}, Ledger())
    with pytest.raises(ValueError, match="needs a surface model"):
        rt.check("swat:point_source:campus")
    with pytest.raises(ValueError, match=r"needs a \[modflow6\]"):
        rt.check("well:pw1")
    rt.check("offsite:supply")
    rt.check("outfall:creek")


@pytest.mark.parametrize("rule, match", [
    ({"name": "cut", "kind": "curtailment", "user": "plant", "channel": "cha01", "threshold": 1.0}, "no surface model"),
    ({"name": "low head", "kind": "drawdown_limit", "user": "plant", "cell": [0, 20, 28], "head_min": 88.0},
     r"no \[modflow6\]"),
])
def test_rules_refused_without_their_model(rule, match):
    with pytest.raises(ValueError, match=match):
        start(load("users_alone", rules=[rule]), "refused-rule").finalize()


# ---------- users alone ----------
def test_users_alone():
    b = run(load("users_alone"), "users-alone")
    t = b.ledger.table()
    assert b.swat is None and b.mf6 is None and b.ledger.days == 30
    assert b.dates()[0] == "2010-01-01"
    np.testing.assert_array_equal(t["route:offsite:supply:delivered"], t["user:plant:withdrawal"])
    np.testing.assert_array_equal(t["route:outfall:creek:delivered"], t["user:plant:return"])
    assert t["user:plant:withdrawal"].sum() > 0


# ---------- MODFLOW 6 and a user ----------
def test_groundwater_and_a_user(libmf6):
    from basinledger.driver import Basin
    cfg = load("groundwater")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        b = Basin(cfg, run="groundwater")
        try:
            b.run()
        finally:
            b.finalize()
    notes = [str(w.message) for w in caught]
    assert any("rch: recharge left as the model's, booked as water from outside" in n for n in notes), notes
    t = b.ledger.table()
    assert b.swat is None and b.ledger.days == 60
    # the well pumped what the user asked, every day (the ledger's pair), and the rule acted on the head it read
    np.testing.assert_allclose(t["route:well:pw1:delivered"], t["user:plant:withdrawal"], rtol=1e-9)
    assert 0 < t["rule:plant well limit:active"].sum() < 60
    assert len(b.series["head:pw1"]) == 60
    # no recharge link, and MODFLOW 6's own budget closed every day
    assert "recharge:received" not in t
    assert np.all(np.abs(t["groundwater:closure_share"]) < 1e-6)


# ---------- SWMM alone, and over MODFLOW 6 ----------
def test_site_alone():
    pytest.importorskip("epaswmm_bmi")
    b = run(load("site_alone"), "site-alone")
    t = b.ledger.table()
    k = "site:campus:"
    assert b.swat is None and b.mf6 is None and b.ledger.days == 60
    np.testing.assert_allclose(t["route:outfall:creek:delivered"], t[k + "outfall:OUT1"] + t[k + "flooding"],
                               rtol=1e-12, atol=1e-12)
    assert t[k + "infiltration"].sum() > 0                   # booked as leaving the modeled system
    assert not any(":recharge:" in c for c in t)


def test_site_over_groundwater_is_the_same_site(libmf6):
    """MODFLOW 6 added under the site: the site's own accounts don't change, and its recharge arrives whole."""
    pytest.importorskip("epaswmm_bmi")
    alone = site_accounts(run(load("site_alone"), "site-alone-2"))
    b = run(load("site_groundwater"), "site-groundwater")
    under = site_accounts(b)
    assert sorted(alone) == sorted(under)
    for c in alone:
        np.testing.assert_array_equal(alone[c], under[c], err_msg=c)
    t = b.ledger.table()
    k = "site:campus:"
    np.testing.assert_allclose(t["recharge:received"], t[k + "recharge:sent"], rtol=1e-9, atol=1e-6)
    np.testing.assert_allclose(t[k + "recharge:sent"], t[k + "infiltration"] + t[k + "exfiltration"], rtol=1e-9,
                               atol=1e-9)
    assert "recharge:sent" not in t                          # nothing from a surface model


def test_site_recharge_on_the_models_own_package_is_refused(libmf6):
    """The model's own recharge package covers every cell: set by the sites it would zero the rest."""
    pytest.importorskip("epaswmm_bmi")
    cfg = load("site_groundwater", mf6_builder_args={}, recharge_package="rch", recharge_add=False)
    b = start(cfg, "site-own-rch")
    try:
        with pytest.raises(ValueError, match="entries off the sites' mapped cells"):
            b.step()
    finally:
        b.finalize()


def test_site_recharge_over_the_models_own_is_refused(libmf6):
    """The sites' own package, but the model's recharge on the same cells: that ground would be recharged twice."""
    pytest.importorskip("epaswmm_bmi")
    b = start(load("site_groundwater", mf6_builder_args={}), "site-twice")
    try:
        with pytest.raises(ValueError, match="recharged twice"):
            b.step()
    finally:
        b.finalize()


@pytest.mark.slow
def test_site_beside_swatplus_is_the_same_site(swatplus):
    """SWAT+ and MODFLOW 6 added around the site (site.toml): the site's own accounts still don't change."""
    pytest.importorskip("epaswmm_bmi")
    alone = site_accounts(run(load("site_alone"), "site-alone-3"))
    coupled = site_accounts(run(load("site"), "site-coupled"))
    assert sorted(alone) == sorted(coupled)
    for c in alone:
        np.testing.assert_array_equal(alone[c], coupled[c], err_msg=c)

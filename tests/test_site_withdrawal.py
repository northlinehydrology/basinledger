"""A user drawing from a SWMM site's storage unit (routes.py, a ``swmm:<site>:<unit>`` withdrawal; epaswmm-bmi's
storage withdrawals), on examples/synthetic/site_reuse.toml: the campus's pond reused for a user's water.

- What the user asked is what the pond gave plus a shortfall, every day; the pond gave only from what it held above
  its minimum depth; the user's day is scaled by the share it got and its return held overnight.
- What the pond gave is the site's own withdrawal term, and the site's balance closes with it every day.
- The same alone, over MODFLOW 6 and beside SWAT+; a restart continues to the byte; the refusals.
"""

from __future__ import annotations

import dataclasses
import warnings

import numpy as np
import pytest

pytest.importorskip("epaswmm_bmi")
eb = pytest.importorskip("epaswmm_bmi.bmi")
if not hasattr(eb, "INPUT_WITHDRAWAL"):
    pytest.skip("epaswmm-bmi without storage withdrawals", allow_module_level=True)

from basinledger import config as C  # noqa: E402
from conftest import ROOT, RUNS  # noqa: E402

EX = ROOT / "examples" / "synthetic"
R = "route:swmm:campus:ST1:"


def load(example="site_reuse.toml", **changes):
    cfg = C.load(EX / example)
    cfg.run_folder = RUNS
    for k, v in changes.items():
        setattr(cfg, k, v)
    return cfg


def reuse(cfg):
    """An example's site with the pond to draw from, and a user drawing from it."""
    cfg.sites = [dataclasses.replace(cfg.sites[0], withdrawals={"ST1": 0.05})]
    cfg.users = [C.UserConfig(name="plant", component="basinledger.testing:SyntheticUser",
                              config=EX / "small_user.toml", withdrawal="swmm:campus:ST1", returns="outfall:plant")]
    return cfg


def run(cfg, name, days=None):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days)
        b.run()
    t, s = b.ledger.table(), b.series
    b.finalize()
    return t, s


@pytest.fixture(scope="module")
def alone():
    return run(load(), "site-reuse")


def test_the_pond_gives_what_it_holds(alone):
    t, s = alone
    asked, got, short = t[R + "requested"], t[R + "delivered"], t[R + "shortfall"]
    np.testing.assert_allclose(asked, got + short, rtol=0, atol=1e-9)
    assert got.sum() > 0 and short.sum() > 0              # it gave after storms, and fell short between them
    assert (got <= asked + 1e-9).all() and (t[R + "ramp_excess"] == 0).all()
    # what it gave is the site's withdrawal (the pond also drains through its own outlet, so it ends most days dry)
    np.testing.assert_allclose(t["site:campus:withdrawal"], got, rtol=0, atol=1e-12)
    # the user's day at the share it got: its consumption and return scaled, its return held overnight
    share = t["user:plant:delivered_share"]
    np.testing.assert_allclose(share, np.where(asked > 0, np.minimum(got / np.where(asked > 0, asked, 1), 1), 1),
                               rtol=1e-12)
    np.testing.assert_allclose(t["user:plant:delivered"], share * t["user:plant:withdrawal"], rtol=1e-12)
    assert (t["route:outfall:plant:delivered"][1:] <= t["user:plant:return_due"][:-1] + 1e-12).all()


def test_the_site_closes_with_it(alone):
    t, _ = alone
    k = "site:campus:"
    outs = ("evaporation", "infiltration", "exfiltration", "snow_removed", "outflow", "flooding", "withdrawal",
            "storage_change", "between_surface_and_drainage", "swmm_residual")
    np.testing.assert_allclose(t[k + "in"], sum(t[k + o] for o in outs), rtol=1e-9, atol=1e-9)
    # SWMM's own error is what it is without the withdrawals: no water made by them
    base, _ = run(load("site_alone.toml"), "site-reuse-base")
    own, without = abs(t[k + "swmm_residual"]).sum(), abs(base[k + "swmm_residual"]).sum()
    assert abs(own - without) < 1e-3 * t[k + "withdrawal"].sum()
    np.testing.assert_allclose(t[k + "outflow"], t[k + "outfall:OUT1"], rtol=0, atol=1e-6)


@pytest.mark.parametrize("example", ["site_groundwater.toml", "site.toml"])
def test_over_modflow6_and_beside_swatplus(libmf6, example):
    if example == "site.toml":
        pytest.importorskip("swatplus_bmi")
    t, _ = run(reuse(load(example)), f"site-reuse-{example.split('.')[0]}", days=30)
    np.testing.assert_allclose(t[R + "requested"], t[R + "delivered"] + t[R + "shortfall"], rtol=0, atol=1e-9)
    np.testing.assert_allclose(t["site:campus:withdrawal"], t[R + "delivered"], rtol=0, atol=1e-12)
    assert t[R + "delivered"].sum() > 0


def test_refusals(tmp_path):
    from basinledger.driver import Basin

    def refused(cfg, match):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with pytest.raises((ValueError, KeyError), match=match):
                Basin(cfg, run="site-reuse-refused").finalize()

    cfg = load()
    cfg.users[0].withdrawal = "swmm:campus:J3"
    refused(cfg, "draw only from the storage units")
    cfg = load()
    cfg.sites = [dataclasses.replace(cfg.sites[0], withdrawals={"J3": 0.0})]
    refused(cfg, "aren't SWMM storage units")
    cfg = load()
    cfg.users.append(C.UserConfig(name="other", component="basinledger.testing:SyntheticUser",
                                  config=EX / "small_user.toml", withdrawal="offsite:x", returns="swmm:campus:ST1"))
    refused(cfg, "also put into")
    var = tmp_path / "campus.inp"
    var.write_text((EX / "site" / "campus.inp").read_text().replace("VARIABLE_STEP        0\n",
                                                                    "VARIABLE_STEP        0.75\n"))
    cfg = load()
    cfg.sites = [dataclasses.replace(cfg.sites[0], inp=var)]
    refused(cfg, "must be fixed")

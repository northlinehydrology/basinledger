"""Restarts: a run saved after a warm-up and carried on in a new process matches the unbroken run exactly."""

from __future__ import annotations

import numpy as np
import pytest

from basinledger import config as C
from basinledger.driver import Basin
from conftest import ROOT, RUNS

pytestmark = pytest.mark.slow


def config(name):
    cfg = C.load(ROOT / "examples" / "synthetic" / name)
    cfg.run_folder = RUNS
    return cfg


@pytest.mark.parametrize("example", ["surface.toml", "two_way.toml", "sfr.toml", "lakes.toml", "lakes_sfr.toml"])
def test_restart_matches_the_unbroken_run(example, swatplus):
    n, k = 500, 200
    tag = example.split(".")[0]
    a = Basin(config(example), run=f"{tag}-unbroken", days=n)
    a.run()
    ta, sa, ha = a.ledger.table(), a.series, a.mf6.head()
    a.finalize()

    w = Basin(config(example), run=f"{tag}-warm", days=n)
    w.run(k)
    w.save(RUNS / f"{tag}-state")
    w.finalize()

    b = Basin(config(example), run=f"{tag}-restarted", days=n, restart=RUNS / f"{tag}-state")
    assert b.day == k
    b.run()
    tb, sb, hb = b.ledger.table(), b.series, b.mf6.head()
    b.finalize()

    assert np.array_equal(ha, hb)
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key
    for key in sa:
        assert np.array_equal(sa[key], sb[key]), key


@pytest.mark.parametrize("example", ["site.toml", "site_user.toml", "site_alone.toml"])
def test_a_site_restarts_as_the_unbroken_run(example, libmf6):
    """A nested SWMM site is replayed through the saved days with their inputs (docs/design.md, A nested site's mass
    and heat, part 4): its accounts and the basin's are the unbroken run's to the byte, whether the site sits beside
    SWAT+ and MODFLOW 6, takes a user's water into a node, or runs alone."""
    pytest.importorskip("epaswmm_bmi")
    if example == "site.toml":
        pytest.importorskip("swatplus_bmi")
    import warnings
    n, k = 40, 17
    tag = example.split(".")[0]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        a = Basin(config(example), run=f"{tag}-unbroken", days=n)
        a.run()
        ta, sa = a.ledger.table(), a.series
        ha = a.mf6.head() if a.mf6 is not None else None
        a.finalize()

        w = Basin(config(example), run=f"{tag}-warm", days=n)
        w.run(k)
        w.save(RUNS / f"{tag}-state")
        w.finalize()

        b = Basin(config(example), run=f"{tag}-restarted", days=n, restart=RUNS / f"{tag}-state")
        assert b.day == k
        b.run()
        tb, sb = b.ledger.table(), b.series
        hb = b.mf6.head() if b.mf6 is not None else None
        b.finalize()

    if ha is not None:
        assert np.array_equal(ha, hb)
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key
    for key in sa:
        assert np.array_equal(sa[key], sb[key]), key


def test_a_site_whose_inp_changed_isnt_restarted(libmf6, tmp_path):
    import dataclasses
    import shutil
    import warnings
    pytest.importorskip("epaswmm_bmi")
    cfg = config("site_alone.toml")
    inp = tmp_path / "campus.inp"
    shutil.copy(cfg.sites[0].inp, inp)
    cfg.sites = [dataclasses.replace(cfg.sites[0], inp=inp)]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        w = Basin(cfg, run="site-changed-warm", days=20)
        w.run(5)
        w.save(RUNS / "site-changed-state")
        w.finalize()
        inp.write_text(inp.read_text().replace("ROOF RG1 J1  1.00", "ROOF RG1 J1  1.10"))
        with pytest.raises(ValueError, match="changed since the state was saved"):
            Basin(cfg, run="site-changed", days=20, restart=RUNS / "site-changed-state").finalize()

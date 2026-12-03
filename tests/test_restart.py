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


@pytest.mark.parametrize("example", ["site.toml", "site_user.toml", "site_alone.toml", "site_reuse.toml",
                                     "campuses.toml"])
def test_a_site_restarts_as_the_unbroken_run(example, libmf6):
    """A nested SWMM site is replayed through the saved days with their inputs (docs/design.md, A nested site's mass
    and heat, part 4): its accounts and the basin's are the unbroken run's to the byte, whether the site sits beside
    SWAT+ and MODFLOW 6, takes a user's water into a node, runs alone, or is one of two (each replayed in its own
    worker process)."""
    pytest.importorskip("epaswmm_bmi")
    if example == "site_reuse.toml" and not hasattr(pytest.importorskip("epaswmm_bmi.bmi"), "INPUT_WITHDRAWAL"):
        pytest.skip("epaswmm-bmi without storage withdrawals")
    if example in ("site.toml", "campuses.toml"):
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


def _quiet_basin(cfg, run, **kw):
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Basin(cfg, run=run, **kw)


def _run_quiet(b, days=None):
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b.run(days) if days is not None else b.run()


def _same(ta, tb):
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key


def test_a_site_with_transport_restarts_as_the_unbroken_run(swatplus):
    """A site's recharge mass and its loads into SWAT+'s point sources carry on across a restart to the byte."""
    pytest.importorskip("epaswmm_bmi")
    from test_site_mass import load
    n, k = 20, 8
    a = _quiet_basin(load(), "site-mass-unbroken", days=n)
    _run_quiet(a)
    ta = a.ledger.table()
    a.finalize()
    w = _quiet_basin(load(), "site-mass-warm", days=n)
    _run_quiet(w, k)
    w.save(RUNS / "site-mass-state")
    w.finalize()
    b = _quiet_basin(load(), "site-mass-restarted", days=n, restart=RUNS / "site-mass-state")
    _run_quiet(b)
    tb = b.ledger.table()
    b.finalize()
    assert any(c.startswith("transport:nitrate:site:campus:") for c in ta)
    _same(ta, tb)


def test_a_restart_keeps_the_warm_ups_rain(tmp_path):
    """A restart whose forcing differs keeps the warm-up's rain on the warm-up's days (the site replays what it was
    given) and takes the new from the restart: the same as an unbroken run whose forcing changed on that day."""
    pytest.importorskip("epaswmm_bmi")
    import csv
    import datetime as dt
    n, k = 30, 12
    src = ROOT / "examples" / "synthetic" / "weather" / "campus.csv"
    rows = list(csv.DictReader(open(src, newline="")))
    cut = dt.datetime(2010, 1, 1) + dt.timedelta(days=k)

    def write(path, after):
        with open(path, "w", newline="") as f:
            out = csv.DictWriter(f, fieldnames=list(rows[0]))
            out.writeheader()
            for r in rows:
                r = dict(r)
                if after and dt.datetime.fromisoformat(r["time"]) >= cut:
                    r["precipitation"] = repr(2.0 * float(r["precipitation"]))
                out.writerow(r)

    write(tmp_path / "same.csv", False)
    write(tmp_path / "doubled.csv", True)
    assert (tmp_path / "same.csv").read_text() != (tmp_path / "doubled.csv").read_text()

    def cfg(path):
        c = config("site_alone.toml")
        c.forcing = {"campus": path}
        return c

    a = _quiet_basin(cfg(tmp_path / "doubled.csv"), "site-rain-unbroken", days=n)
    _run_quiet(a)
    ta = a.ledger.table()
    a.finalize()
    w = _quiet_basin(cfg(tmp_path / "same.csv"), "site-rain-warm", days=n)
    _run_quiet(w, k)
    w.save(RUNS / "site-rain-state")
    w.finalize()
    # the restart's own forcing doubles every hour, the warm-up's days too: the replay must keep the warm-up's rain
    for r in rows:
        r["precipitation"] = repr(2.0 * float(r["precipitation"]))
    write(tmp_path / "all_doubled.csv", False)
    b = _quiet_basin(cfg(tmp_path / "all_doubled.csv"), "site-rain-restarted", days=n,
                     restart=RUNS / "site-rain-state")
    _run_quiet(b)
    tb = b.ledger.table()
    b.finalize()
    _same(ta, tb)

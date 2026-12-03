"""Several SWMM sites in one run, each in a worker process of its own (coupling/site_worker.py; docs/design.md, "Several
sites, each in a process of its own").

The two-campus example (examples/synthetic/campuses.toml) puts two campuses on Osu_1hru's cha01, each through its own
point source, each recharging the synthetic aquifer. The ledger stops any day a pair differs; the tests check again
that each site closes its own balance and the basin's links close on both, that a site gives in company what it gives
alone, to the byte, and that the workers' failures stop the run with their reasons and leave no process behind.
"""

from __future__ import annotations

import dataclasses
import shutil
import warnings
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("epaswmm_bmi")

from basinledger import config as C  # noqa: E402
from conftest import ROOT, RUNS  # noqa: E402

EX = ROOT / "examples" / "synthetic"
CAMPUSES = EX / "campuses.toml"
SITE = EX / "site.toml"
ALONE = EX / "site_groundwater.toml"
# what SWMM books for a site, each day: the same with company as alone
SWMM_TERMS = ("in", "precipitation", "evaporation", "infiltration", "exfiltration", "outflow", "flooding",
              "storage_change", "between_surface_and_drainage", "swmm_residual", "outfall:OUT1", "outfall:OUT1:TSS:kg",
              "rain:set", "recharge:made")


def run(cfg, days, name="sites", **kw):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days, **kw)
    try:
        b.run()
    finally:
        b.finalize()
    return b


def load(path=CAMPUSES, **changes):
    cfg = C.load(path)
    cfg.run_folder = RUNS
    for k, v in changes.items():
        setattr(cfg, k, v)
    return cfg


def two_channels(dst: Path) -> Path:
    """Osu_1hru with a second channel below its one: cha01 flows into cha02, the outlet (the same channel data)."""
    shutil.copytree(C.swatplus_refdata() / "Osu_1hru", dst)
    lines = (dst / "chandeg.con").read_text().splitlines()
    head, row = lines[1].split(), lines[2].split()
    cut = head.index("out_tot")
    first = row[:cut] + ["1", "sdc", "2", "tot", "1.0"]
    second = row[:cut] + ["0"]
    second[0], second[1], second[2], second[head.index("lcha")] = "2", "cha02", "2", "2"
    (dst / "chandeg.con").write_text("\n".join(lines[:2] + ["  ".join(first), "  ".join(second)]) + "\n")
    cnt = (dst / "object.cnt").read_text().splitlines()
    names, vals = cnt[1].split(), cnt[2].split()
    for k in ("obj", "lcha"):
        vals[names.index(k)] = str(int(vals[names.index(k)]) + 1)
    cnt[2] = "  ".join(vals)
    (dst / "object.cnt").write_text("\n".join(cnt) + "\n")
    return dst


def no_workers_left():
    from basinledger.coupling.site_worker import _LIVE
    return not any(w._proc.poll() is None for w in list(_LIVE))


def assert_sites_close(t, names):
    """Each site's own balance, its outfalls' water on its routes and its recharge whole, every day."""
    for n in names:
        k = f"site:{n}:"
        out = sum(t[k + t_] for t_ in ("evaporation", "infiltration", "exfiltration", "snow_removed", "outflow",
                                       "flooding", "storage_change", "between_surface_and_drainage", "swmm_residual"))
        np.testing.assert_allclose(t[k + "in"], out, rtol=1e-9, atol=1e-6)
        np.testing.assert_allclose(t[k + "recharge:sent"], t[k + "recharge:made"], rtol=1e-9, atol=1e-9)
        assert t[k + "outfall:OUT1"].sum() > 100.0
        assert t[k + "recharge:made"].sum() > 0.0


# ---------- two campuses ----------
def test_two_campuses_on_one_channel(swatplus):
    b = run(load(), 60)
    t = b.ledger.table()
    assert b.day == 60
    assert_sites_close(t, ("west", "east"))
    for n in ("west", "east"):   # each campus's water on its own point source, delivered by SWAT+
        asked = t[f"site:{n}:outfall:OUT1"] + t[f"site:{n}:flooding"]
        np.testing.assert_allclose(t[f"route:swat:point_source:{n}:requested"], asked, rtol=1e-12, atol=1e-12)
        np.testing.assert_allclose(t[f"route:swat:point_source:{n}:delivered"], asked, rtol=1e-6, atol=1e-6)
    # MODFLOW 6 took Osu_1hru's recharge and both campuses', every day
    np.testing.assert_allclose(t["recharge:received"],
                               t["recharge:sent"] + t["site:west:recharge:sent"] + t["site:east:recharge:sent"],
                               rtol=1e-9, atol=1e-6)
    # 6.5 of hru0001's 10 ha are the campuses': its share of its routing unit is the 0.35 left
    from basinledger.coupling.swatplus import _table
    lines, head, k = _table(b.folder / "swatplus" / "rout_unit.ele")
    frac = [float(ln.split()[head.index("frac")]) for ln in lines[k + 1:] if ln.split()]
    assert frac == [pytest.approx(0.35, rel=1e-9)]
    # each campus in its own worker, both gone once the run is finalized
    assert len({s._proc.pid for s in b.sites}) == 2
    assert no_workers_left()


def test_a_site_in_company_books_what_it_books_alone(swatplus):
    """The west campus is site.toml's campus: the same .inp, rain and land. With the east campus beside it, in
    another process, its SWMM numbers are the same to the byte."""
    alone = run(load(SITE), 20, "alone").ledger.table()
    both = run(load(), 20, "both").ledger.table()
    for term in SWMM_TERMS:
        np.testing.assert_array_equal(both[f"site:west:{term}"], alone[f"site:campus:{term}"], err_msg=term)


def test_two_campuses_on_one_point_source(swatplus):
    cfg = load(point_sources=[("campuses", "cha01")])
    cfg.sites = [dataclasses.replace(s, outfalls={"OUT1": "swat:point_source:campuses"},
                                     flooding="swat:point_source:campuses") for s in cfg.sites]
    t = run(cfg, 30).ledger.table()
    assert_sites_close(t, ("west", "east"))
    asked = sum(t[f"site:{n}:outfall:OUT1"] + t[f"site:{n}:flooding"] for n in ("west", "east"))
    np.testing.assert_allclose(t["route:swat:point_source:campuses:requested"], asked, rtol=1e-12, atol=1e-12)
    np.testing.assert_allclose(t["route:swat:point_source:campuses:delivered"], asked, rtol=1e-6, atol=1e-6)


def test_two_campuses_on_different_channels(swatplus, tmp_path):
    cfg = load(swat_project=two_channels(tmp_path / "Osu_2cha"), point_sources=[("west", "cha01"), ("east", "cha02")])
    b = run(cfg, 30)
    t = b.ledger.table()
    assert_sites_close(t, ("west", "east"))
    for n in ("west", "east"):
        asked = t[f"site:{n}:outfall:OUT1"] + t[f"site:{n}:flooding"]
        np.testing.assert_allclose(t[f"route:swat:point_source:{n}:delivered"], asked, rtol=1e-6, atol=1e-6)
    # the recall objects point at different channels in the run's copy
    rows = [ln.split() for ln in (b.folder / "swatplus" / "recall.con").read_text().splitlines()[2:] if ln.split()]
    assert {r[1]: r[14] for r in rows} == {"west": "1", "east": "2"}


def test_two_campuses_over_modflow_at_its_own_steps(swatplus):
    """MODFLOW 6 monthly under daily SWAT+: both campuses' recharge held each day and set at the month's end."""
    b = run(load(mf6_steps="own", mf6_builder_args={"monthly": True}), 60)
    t = b.ledger.table()
    assert_sites_close(t, ("west", "east"))
    sent = t["recharge:sent"] + t["site:west:recharge:sent"] + t["site:east:recharge:sent"]
    np.testing.assert_allclose(t["recharge:sent_to_groundwater"], sent, rtol=1e-9, atol=1e-6)
    # what was held is received at the steps' ends (January 31, February 28) and on the run's last day, March's
    # first, which ends the run's last step; nothing is left held
    received = t["recharge:received"]
    assert np.flatnonzero(np.isfinite(received)).tolist() == [30, 58, 59]
    assert np.nansum(received) == pytest.approx(sent.sum(), rel=1e-9)


def test_two_campuses_over_modflow_alone(libmf6):
    """No surface model: two campuses' recharge through the package Basin Ledger adds on both sites' cells."""
    cfg = load(ALONE)
    east = C.load(CAMPUSES).sites[1]
    cfg.sites.append(dataclasses.replace(east, outfalls={"OUT1": "outfall:creek"}, flooding="outfall:creek",
                                         footprint=None, loads={}))
    t = run(cfg, 30).ledger.table()
    assert_sites_close(t, ("campus", "east"))
    np.testing.assert_allclose(t["recharge:received"], t["site:campus:recharge:sent"] + t["site:east:recharge:sent"],
                               rtol=1e-9, atol=1e-6)


# ---------- refused at start-up ----------
def test_footprints_beyond_an_hrus_area_are_refused(swatplus, tmp_path):
    (tmp_path / "big.csv").write_text("hru,area_m2\nhru0001,60000\n")
    cfg = load()
    cfg.sites = [dataclasses.replace(s, footprint=tmp_path / "big.csv") for s in cfg.sites]
    with pytest.raises(ValueError, match=r"sites west, east: their footprints on SWAT\+'s hru0001 add up to "
                                         r"120,000.0 m2 \(west 60,000.0, east 60,000.0\), and hru0001 is 100,000.0 m2"):
        run(cfg, 1)
    assert no_workers_left()


def test_site_names_must_differ(tmp_path):
    text = CAMPUSES.read_text().replace('name = "east"', 'name = "west"')
    (EX / "_same_names.toml").write_text(text)
    try:
        with pytest.raises(ValueError, match=r"\[\[sites\]\] names must differ"):
            C.load(EX / "_same_names.toml")
    finally:
        (EX / "_same_names.toml").unlink()


def test_a_refusal_in_a_worker_comes_back_as_itself(swatplus):
    """A site's start-up check runs in its worker; its error is raised in the driver with SWMM's reasons, as before,
    and `basinledger check` lists it beside the others."""
    from basinledger.driver import Basin
    cfg = load()
    cfg.sites[1] = dataclasses.replace(cfg.sites[1], outfalls={"OUT1": "swat:point_source:east",
                                                               "OUT9": "swat:point_source:east"})
    with pytest.raises(ValueError, match=r"site east: outfalls \['OUT9'\] aren't SWMM outfalls") as e:
        run(cfg, 1)
    assert any("SWMM worker, at start-up" in n for n in getattr(e.value, "__notes__", []))
    assert no_workers_left()
    problems, _ = Basin.check(cfg)
    assert any("outfalls ['OUT9'] aren't SWMM outfalls" in p for p in problems)
    assert no_workers_left()


# ---------- the worker ----------
def worker(tmp_path):
    from basinledger.coupling.site_worker import SiteWorker
    from basinledger.coupling.swmm import SiteConfig
    cfg = SiteConfig("campus", EX / "site" / "campus.inp", {"OUT1": "outfall:creek"}, "outfall:creek")
    return SiteWorker(cfg, C.load(ALONE).start, 60, tmp_path, modflow=False)


def test_an_error_mid_run_comes_back_with_where(tmp_path):
    w = worker(tmp_path)
    try:
        w.advance_day(0)
        with pytest.raises(ValueError, match="site worker: no operation 'nothing'") as e:
            w._call("nothing", (), "on day 1")
        assert any("site campus's SWMM worker, on day 1" in n for n in e.value.__notes__)
    finally:
        w.finalize()
    assert w._proc.poll() == 0


def test_a_worker_that_dies_stops_the_run(swatplus):
    """Killed from outside mid-run: the next day stops with the site, the day and the exit code, and finalize
    leaves no worker alive."""
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(load(), run="sites", days=10)
    try:
        b.run(3)
        b.sites[1]._proc.kill()
        b.sites[1]._proc.wait()
        with pytest.raises(RuntimeError, match=r"site east: its SWMM worker stopped on day 3 \(exit code -?\d+\)"):
            b.step()
    finally:
        b.finalize()
    assert no_workers_left()
    assert all(s._proc.poll() is not None for s in b.sites)


def test_a_worker_exits_when_its_driver_is_gone(tmp_path):
    """The driver killed outright can't finalize its workers: each exits by itself when its stdin closes, and
    finalizes SWMM on the way (its report written)."""
    w = worker(tmp_path)
    w.advance_day(0)
    w._proc.stdin.close()
    assert w._proc.wait(timeout=30) == 0
    assert (tmp_path / "sites" / "campus" / "campus.rpt").stat().st_size > 0
    w.close()


def test_the_worker_log(tmp_path):
    w = worker(tmp_path)
    w.finalize()
    assert w.log_path == tmp_path / "sites" / "campus" / "worker.log"
    assert w.log_path.exists()

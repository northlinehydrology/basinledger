"""Outfall loads into SWAT+'s point sources (docs/design.md, "Outfall loads into SWAT+'s point sources").

A site maps its SWMM pollutants to SWAT+'s point-source constituents (``[[sites]] loads``); each day the mapped share
of each outfall's load goes on with its water. The ledger pairs each outfall's load with what went on and what didn't,
each point source's constituent with the sites' loads on it, and what was set with what SWAT+'s point source carried.
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

pytest.importorskip("epaswmm_bmi")

from basinledger.coupling.swmm import _loads  # noqa: E402
from test_sites import CAMPUSES, EX, load, no_workers_left, run  # noqa: E402

EAST = EX / "site" / "campus_east.inp"


def with_loads(cfg=None, **loads):
    """campuses.toml with the east campus's loads set in place of its own (none if none are given)."""
    cfg = cfg or load()
    cfg.sites[1] = dataclasses.replace(cfg.sites[1], loads=_loads("test", loads))
    return cfg


# ---------- the config ----------
def test_loads_read():
    assert _loads("x", {"NO3": "no3", "TP": {"constituent": "solp", "share": 0.4}}) == \
        {"NO3": ("no3", 1.0), "TP": ("solp", 0.4)}


@pytest.mark.parametrize("loads, match", [
    (["no3"], "loads is a table of SWMM pollutant"),
    ({"TP": {"constituent": "solp", "fraction": 0.4}}, r"loads TP = \{constituent = \.\.\., share = \.\.\.\}"),
    ({"TP": {"share": 0.4}}, r"loads TP = \{constituent"),
    ({"TP": 3}, "loads TP: a SWAT\\+ constituent's name"),
    ({"TP": {"constituent": "solp", "share": 0.0}}, "share is the part of the pollutant's mass that is solp"),
    ({"TP": {"constituent": "solp", "share": 1.5}}, "above 0 and at most 1; got 1.5"),
    ({"TP": {"constituent": "solp", "share": True}}, "got True"),
    ({"TP": "solp", "OP": "solp"}, "loads TP and OP both go to solp: one SWMM pollutant per constituent"),
])
def test_loads_refused_in_the_config(loads, match):
    with pytest.raises(ValueError, match=match):
        _loads("site east", loads)


# ---------- refused at start-up ----------
@pytest.mark.parametrize("loads, match", [
    ({"DOC": "no3"}, r"site east: loads names pollutants \['DOC'\], which SWMM's .inp doesn't have"),
    ({"TSS": "sed"}, r"loads TSS = sed: SWAT\+'s point sources carry sed in their recall records, but swatplus-bmi "
                     r"can't set it"),
    ({"NO3": "orgn"}, "swatplus-bmi can't set it"),
    ({"NO3": "nitrate"}, r"loads NO3 = nitrate: SWAT\+ takes no3, solp from a site's outfalls"),
    ({"NO3": "chloride"}, "its salt model's ions go through \\[salt\\]'s own point-source accounting"),
])
def test_loads_refused_at_start_up(swatplus, loads, match):
    with pytest.raises(ValueError, match=match):
        run(with_loads(**loads), 1)
    assert no_workers_left()


def test_loads_in_counts_refused(swatplus, tmp_path):
    inp = tmp_path / "counts.inp"
    inp.write_text(EAST.read_text().replace("NO3 MG/L", "NO3 #/L"))
    cfg = with_loads(NO3="no3")
    cfg.sites[1] = dataclasses.replace(cfg.sites[1], inp=inp)
    with pytest.raises(ValueError, match=r"site east: loads NO3 is in counts \(#/L\), and SWAT\+'s no3 is a mass"):
        run(cfg, 1)


def test_loads_need_an_outfall_on_a_point_source(swatplus):
    cfg = with_loads(NO3="no3")
    cfg.sites[1] = dataclasses.replace(cfg.sites[1], outfalls={"OUT1": "outfall:creek"}, flooding="outfall:creek")
    with pytest.raises(ValueError, match=r"site east: loads go into SWAT\+'s point sources, and none of its outfalls "
                                         r"drains to one"):
        run(cfg, 1)


def test_loads_need_swatplus(libmf6):
    from test_sites import ALONE
    cfg = load(ALONE)
    cfg.sites[0] = dataclasses.replace(cfg.sites[0], inp=EAST, loads={"NO3": ("no3", 1.0)})
    with pytest.raises(ValueError, match=r"site campus: loads go into SWAT\+'s point sources, and the run has no "
                                         r"SWAT\+"):
        run(cfg, 1)


def test_loads_need_swatplus_bmi_to_offer_the_constituent(swatplus, monkeypatch):
    from basinledger.coupling import swatplus as S
    has = S.Swat.has
    monkeypatch.setattr(S.Swat, "has", lambda self, v: False if v == "point_source_water_solp__mass_flow_rate"
                        else has(self, v))
    with pytest.raises(ValueError, match=r"loads TP = solp: the installed swatplus-bmi offers no "
                                         r"point_source_water_solp__mass_flow_rate"):
        run(with_loads(TP="solp"), 1)


# ---------- the mass, every day ----------
def test_loads_into_swatplus_close_every_day(swatplus):
    cfg = with_loads(NO3="no3", TP={"constituent": "solp", "share": 0.4})
    t = run(cfg, 40).ledger.table()
    k = "site:east:outfall:OUT1:"
    no3, tp = t[k + "NO3:kg"], t[k + "TP:kg"]
    assert no3.sum() > 0.5 and tp.sum() > 0.05
    # the outfall's load: the share passed on, the rest not
    np.testing.assert_array_equal(t[k + "NO3:passed:kg"], no3)
    np.testing.assert_array_equal(t[k + "NO3:not_passed:kg"], 0.0 * no3)
    np.testing.assert_allclose(t[k + "TP:passed:kg"], 0.4 * tp, rtol=1e-12, atol=0)
    np.testing.assert_allclose(t[k + "TP:passed:kg"] + t[k + "TP:not_passed:kg"], tp, rtol=1e-12, atol=1e-15)
    # what the point source got from the site, what was set, and what SWAT+'s point source carried (4-byte reals)
    for x, want in (("no3", no3), ("solp", 0.4 * tp)):
        a = f"point_source:east:{x}:"
        np.testing.assert_allclose(t[a + "from_sites:kg"], want, rtol=1e-12, atol=0)
        np.testing.assert_array_equal(t[a + "set:kg"], t[a + "from_sites:kg"])
        np.testing.assert_allclose(t[a + "received:kg"], t[a + "set:kg"], rtol=1e-6, atol=1e-9)
    # TSS isn't mapped: booked at the outfall, nothing more; and the west campus maps nothing
    assert not any(c.startswith(("site:east:outfall:OUT1:TSS:passed", "point_source:west")) for c in t)


def test_two_campuses_loads_on_one_point_source(swatplus):
    cfg = load(point_sources=[("campuses", "cha01")])
    cfg.sites = [dataclasses.replace(s, inp=EAST, outfalls={"OUT1": "swat:point_source:campuses"},
                                     flooding="swat:point_source:campuses", loads={"NO3": ("no3", 1.0)})
                 for s in cfg.sites]
    t = run(cfg, 30).ledger.table()
    a = "point_source:campuses:no3:"
    both = t["site:west:outfall:OUT1:NO3:kg"] + t["site:east:outfall:OUT1:NO3:kg"]
    np.testing.assert_allclose(t[a + "from_sites:kg"], both, rtol=1e-12, atol=0)
    np.testing.assert_allclose(t[a + "received:kg"], both, rtol=1e-6, atol=1e-9)
    assert both.sum() > 1.0


def test_loads_leave_the_water_alone(swatplus):
    """Loads change no water: the run's water accounts are the same to the byte with and without them."""
    plain = run(with_loads(), 20, "plain").ledger.table()
    loaded = run(with_loads(NO3="no3", TP="solp"), 20, "loaded").ledger.table()
    for c in plain:
        np.testing.assert_array_equal(loaded[c], plain[c], err_msg=c)



def test_loads_on_a_constituent_a_transport_species_carries_are_refused(swatplus):
    """Where [transport] carries a constituent into SWAT+'s point sources, a site's mass goes with it through
    ``species``; ``loads`` on the same constituent would set the point source's load a second time, so it's refused,
    naming the species to use."""
    import test_site_mass as M
    cfg = M.load()
    cfg.sites[0] = dataclasses.replace(cfg.sites[0], loads=_loads("test", {"TSS": "no3"}))
    with pytest.raises(ValueError, match=r"loads TSS = no3, and \[transport.nitrate\] carries no3 into SWAT\+'s "
                                         r"point sources already: give the site species = \{nitrate = \"TSS\"\}"):
        run(cfg, 1, "loads-transport")
    assert no_workers_left()


def test_loads_beside_transport_on_another_constituent(swatplus):
    """Beside [transport] nitrate, a site's loads may still pass soluble P, which no species carries: both close."""
    import test_site_mass as M
    cfg = M.load()
    cfg.sites[0] = dataclasses.replace(cfg.sites[0], loads=_loads("test", {"TSS": {"constituent": "solp",
                                                                                     "share": 0.01}}))
    t = run(cfg, 5, "loads-beside-transport").ledger.table()
    np.testing.assert_allclose(t["point_source:campus:solp:set:kg"],
                               0.01 * t["site:campus:outfall:OUT1:TSS:kg"], rtol=1e-12)
    assert any(c.startswith("transport:nitrate:") for c in t)
    assert no_workers_left()

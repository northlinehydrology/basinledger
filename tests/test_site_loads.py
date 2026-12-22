"""Outfall loads into SWAT+'s point sources (docs/design.md, "Outfall loads into SWAT+'s point sources").

A site maps its SWMM pollutants to SWAT+'s point-source constituents (``[[sites]] loads``); each day the mapped share
of each outfall's load goes on with its water. The ledger pairs each outfall's load with what went on and what didn't,
each point source's constituent with the sites' loads on it, and what was set with what SWAT+'s point source carried.
"""

from __future__ import annotations

import dataclasses
import re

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


def test_loads_read_a_pollutant_as_several_constituents():
    """TSS as SWAT+'s sediment and its size classes: a list, each with its share; the accounts' stems name both."""
    from basinledger.coupling.swmm import load_pairs
    got = _loads("x", {"TSS": ["sed", {"constituent": "sil", "share": 0.6}, {"constituent": "cla", "share": 0.4}],
                       "NO3": "no3"})
    assert got == {"TSS": [("sed", 1.0), ("sil", 0.6), ("cla", 0.4)], "NO3": ("no3", 1.0)}
    assert load_pairs(got) == [("TSS", "sed", 1.0, "TSS:sed:"), ("TSS", "sil", 0.6, "TSS:sil:"),
                               ("TSS", "cla", 0.4, "TSS:cla:"), ("NO3", "no3", 1.0, "NO3:")]


@pytest.mark.parametrize("loads, match", [
    (["no3"], "loads is a table of SWMM pollutant"),
    ({"TP": {"constituent": "solp", "fraction": 0.4}}, r"loads TP = \{constituent = \.\.\., share = \.\.\.\}"),
    ({"TP": {"share": 0.4}}, r"loads TP = \{constituent"),
    ({"TP": 3}, "loads TP: a SWAT\\+ constituent's name"),
    ({"TP": {"constituent": "solp", "share": 0.0}}, "share is the part of the pollutant's mass that is solp"),
    ({"TP": {"constituent": "solp", "share": 1.5}}, "above 0 and at most 1; got 1.5"),
    ({"TP": {"constituent": "solp", "share": True}}, "got True"),
    ({"TP": "solp", "OP": "solp"}, "loads TP and OP both go to solp: one SWMM pollutant per constituent"),
    ({"TSS": "sed", "OP": ["sed"]}, "loads TSS and OP both go to sed"),
    ({"TSS": []}, "loads TSS is an empty list"),
    ({"TSS": ["sed", "sed"]}, r"loads TSS names a constituent twice: \['sed', 'sed'\]"),
    ({"TSS": [{"constituent": "sil", "share": 0.7}, {"constituent": "cla", "share": 0.4}]},
     "loads TSS: its size classes' shares add up to 1.1, more than its mass"),
    ({"TSS": [{"constituent": "sil", "share": 0.7}, {"constituent": "cla", "share": 0.0}]}, "above 0 and at most 1"),
])
def test_loads_refused_in_the_config(loads, match):
    with pytest.raises(ValueError, match=match):
        _loads("site east", loads)


# ---------- refused at start-up ----------
@pytest.mark.parametrize("loads, match", [
    ({"DOC": "no3"}, r"site east: loads names pollutants \['DOC'\], which SWMM's .inp doesn't have"),
    ({"TSS": "temp"}, r"loads TSS = temp: a point source's temperature isn't a load; SWAT\+ 62.0.1 reads it from the "
                      r"recall record but replaces a channel inflow's temperature"),
    ({"NO3": "nitrate"}, r"loads NO3 = nitrate: SWAT\+ takes no3, solp, sed, orgn, sedp, nh3, no2, chla, cbod, dox, "
                         r"san, sil, cla, sag, lag, grv from a site's outfalls"),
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
    monkeypatch.setattr(S.Swat, "has", lambda self, v: False
                        if v == "point-source_water_phosphorus~soluble__mass_flow_rate" else has(self, v))
    with pytest.raises(ValueError, match=r"loads TP = solp: the installed swatplus-bmi offers no "
                                         r"point-source_water_phosphorus~soluble__mass_flow_rate "
                                         r"\(swatplus-bmi 0.18.0 or later\)"):
        run(with_loads(TP="solp"), 1)


@pytest.mark.parametrize("x", ["sed", "orgn", "sedp", "nh3", "no2", "chla", "cbod", "dox",
                               "san", "sil", "cla", "sag", "lag", "grv"])
def test_the_rest_of_the_record_needs_swatplus_bmi_0_22(swatplus, monkeypatch, x):
    """Sediment and the rest of the recall record: set through swatplus-bmi 0.22.0; with an older one, refused by
    name and version."""
    from basinledger.coupling import swatplus as S
    has = S.Swat.has
    monkeypatch.setattr(S.Swat, "has", lambda self, v: False if v == S.point_load(x) else has(self, v))
    with pytest.raises(ValueError, match=rf"loads TSS = {x}: the installed swatplus-bmi offers no "
                                         + re.escape(S.point_load(x)) + r" \(swatplus-bmi 0.22.0 or later\)"):
        run(with_loads(TSS=x), 1)
    assert no_workers_left()


def test_sediment_books_need_swatplus_bmis_channel_budget(swatplus_022, monkeypatch):
    """The sites' sediment is booked in its channel from swatplus-bmi's sediment budget; without it, refused by name
    rather than left unbooked."""
    from basinledger.coupling import swatplus as S
    has = S.Swat.has
    monkeypatch.setattr(S.Swat, "has", lambda self, v: False if v.startswith("channel") and "_sediment__" in v
                        else has(self, v))
    with pytest.raises(ValueError, match=r"the sites' sediment into SWAT\+'s channels \['cha01'\]: the installed "
                                         r"swatplus-bmi offers no "
                                         r"channel_entrance_water_x-section_sediment__mass_flow_rate"):
        run(with_loads(TSS="sed"), 1)
    assert no_workers_left()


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


# ---------- the rest of the recall record: sediment, organic N and P, ammonium and the rest (swatplus-bmi 0.22.0) ----
RECORD = [
    # every field of the record after flow, nitrate and soluble P, across two runs of the east campus's three
    # pollutants (the numbers mean nothing: each field's mass reaches its point source the same day, and pairs)
    {"TSS": ["sed", {"constituent": "san", "share": 0.1}, {"constituent": "sil", "share": 0.4},
             {"constituent": "cla", "share": 0.3}, {"constituent": "sag", "share": 0.1},
             {"constituent": "lag", "share": 0.05}, {"constituent": "grv", "share": 0.05}],
     "NO3": [{"constituent": "nh3", "share": 0.3}, {"constituent": "no2", "share": 0.2}],
     "TP": [{"constituent": "sedp", "share": 0.6}, {"constituent": "orgn", "share": 0.9}]},
    {"TSS": [{"constituent": "chla", "share": 0.01}, {"constituent": "cbod", "share": 0.5},
             {"constituent": "dox", "share": 0.1}]},
]


@pytest.mark.parametrize("loads", RECORD, ids=["sediment-n-p", "chla-cbod-dox"])
def test_every_field_reaches_its_point_source_the_same_day(swatplus_022, loads):
    """Each field's share of the outfall's load is passed on (the rest booked as not passed), set on the point source
    as the day's rate, and read back from SWAT+'s recall object that same day, to its 4-byte reals."""
    from basinledger.coupling.swmm import load_pairs
    pairs = load_pairs(_loads("test", loads))
    t = run(with_loads(**loads), 30, "record").ledger.table()
    k = "site:east:outfall:OUT1:"
    for p, x, share, stem in pairs:
        kg = t[k + f"{p}:kg"]
        assert kg.sum() > 0, (p, x)
        np.testing.assert_allclose(t[k + stem + "passed:kg"], share * kg, rtol=1e-12, atol=0, err_msg=x)
        np.testing.assert_allclose(t[k + stem + "passed:kg"] + t[k + stem + "not_passed:kg"], kg, rtol=1e-12,
                                   atol=1e-15, err_msg=x)
        a = f"point_source:east:{x}:"
        np.testing.assert_allclose(t[a + "from_sites:kg"], share * kg, rtol=1e-12, atol=0, err_msg=x)
        np.testing.assert_array_equal(t[a + "set:kg"], t[a + "from_sites:kg"], err_msg=x)
        np.testing.assert_allclose(t[a + "received:kg"], t[a + "set:kg"], rtol=1e-6, atol=1e-9, err_msg=x)
        # the same day: every day with a load, SWAT+'s point source carried it that day
        assert (t[a + "received:kg"][kg > 0] > 0).all(), x
    assert no_workers_left()


SED_TERMS = ("in", "bank_erosion", "floodplain_deposition", "bed_deposition", "out", "seepage", "outflow_taken",
             "groundwater_loss")


def test_sediment_enters_the_channel_the_same_day_and_closes(swatplus_022):
    """The sites' sediment reaches the channel the same day: cha01's sediment in, against a run without loads (the
    water identical, so the land's sediment too), is higher by what the point source carried, to SWAT+'s 4-byte reals.
    The channel's budget, as SWAT+ reports it, closes every day: what entered (inflow, the bank's erosion) is the gain
    in storage and what left (deposition on the floodplain and the bed, outflow, seepage, the outflow share, a
    groundwater loss); the bed's erosion is beside it, as reported."""
    base = _channel_sed_in(with_loads(), 30, "sed-plain")
    t = run(with_loads(TSS=["sed", {"constituent": "sil", "share": 0.6}]), 30, "sed-loaded").ledger.table()
    got = t["point_source:east:sed:received:kg"]
    assert got.sum() > 1.0
    k = "channel:cha01:sed:"
    np.testing.assert_allclose(t[k + "in:kg"] - base, got, rtol=1e-5, atol=1e-3)
    entered = t[k + "in:kg"] + t[k + "bank_erosion:kg"]
    left = t[k + "storage_change:kg"] + sum(t[k + a + ":kg"] for a in SED_TERMS[2:])
    np.testing.assert_allclose(entered, left, rtol=1e-6, atol=1e-3 + 1e-6 * t[k + "storage:kg"].max())
    np.testing.assert_array_equal(t[k + "entered:kg"], entered)
    assert k + "bed_erosion_reported:kg" in t
    assert (t[k + "out:kg"] > 0).any() and (t[k + "storage:kg"] >= 0).all()
    assert not any(c.startswith("channel:cha01:sil") for c in t)


def _channel_sed_in(cfg, days, name) -> np.ndarray:
    """cha01's sediment in each day of a run, kg, read from swatplus-bmi after each day."""
    import warnings

    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days)
    out = []
    var = "channel_entrance_water_x-section_sediment__mass_flow_rate"
    try:
        i = list(b.sw.names(var)).index("cha01")
        for _ in range(days):
            b.step()
            out.append(float(b.sw.get(var)[i]) * 86400.0)
    finally:
        b.finalize()
    return np.array(out)

"""A nested site's mass and heat (docs/design.md, A nested site's mass and heat): its recharge's mass into MODFLOW 6's
transport on the cells it shares with SWAT+'s, its outfalls' loads into SWAT+'s point sources, and its outfalls' heat
for the stream temperature. The synthetic campus carries TSS; the tests map it to nitrate, since the numbers mean
nothing here."""

from __future__ import annotations

import dataclasses
import warnings
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("epaswmm_bmi")

from basinledger import config as C  # noqa: E402
from basinledger.coupling.surface_mass import SurfaceMass  # noqa: E402
from basinledger.mapping import AreaMap  # noqa: E402
from conftest import ROOT, RUNS  # noqa: E402

EX = ROOT / "examples" / "synthetic"
K = "transport:nitrate:"
DAYS = 20
SITE_C = 0.001   # kg m-3 in the site's recharge [A, for the tests]
SWAT_C = 0.003   # kg m-3 stated for SWAT+'s recharge [A, for the tests]


def load(recharge=SWAT_C, **site):
    cfg = C.load(EX / "site.toml")
    cfg.run_folder = RUNS
    cfg.days = DAYS
    cfg.mf6_builder_args = {"transport": {"nitrate": {"porosity": 0.25, "dispersivity": 5.0, "strt": 0.002}}}
    cfg.transport = {"nitrate": {"surface": "no3", "recharge": recharge, "stream": 0.0}}
    given = {"species": {"nitrate": "TSS"}, "recharge_concentration": {"nitrate": SITE_C}, "temperature": [18.0]}
    given.update(site)
    if given["temperature"] is not None and len(given["temperature"]) == 1:
        given["temperature"] = given["temperature"] * 12
    cfg.sites = [dataclasses.replace(cfg.sites[0], **given)]
    return cfg


def start(cfg, name):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Basin(cfg, run=name)


def run(cfg, name):
    b = start(cfg, name)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            b.run()
    finally:
        b.finalize()
    return b


@pytest.fixture(scope="module")
def site_mass(swatplus):
    return run(load(), "site-mass")


# ---------- into the aquifer ----------
def test_the_site_recharge_carries_its_stated_mass(site_mass):
    t = site_mass.ledger.table()
    np.testing.assert_allclose(t[K + "site:campus:recharge:sent"], SITE_C * t["site:campus:recharge:sent"],
                               rtol=1e-12, atol=0)
    assert t[K + "site:campus:recharge:sent"].sum() > 0


def test_the_transport_model_took_swats_and_the_sites(site_mass):
    """Each entry's concentration is all the mass over all the water, so MODFLOW 6's transport takes SWAT+'s
    stated mass and the site's, no more and no less (the ledger's pair, held here too). Before, the site's water took
    the stated 0.003 kg m-3 meant for SWAT+'s. SWAT+ sends no recharge in the campus's January and February, so
    cells taking both on one day are tested in test_recharge_mass_on_shared_cells."""
    t = site_mass.ledger.table()
    np.testing.assert_allclose(t[K + "recharge:received"],
                               SWAT_C * t["recharge:sent"] + SITE_C * t["site:campus:recharge:sent"],
                               rtol=1e-9, atol=1e-12)


def test_recharge_mass_on_shared_cells():
    """SWAT+'s mass rides only on its own water (on a cell where it sent none, it's booked as no_water), and each
    entry's concentration times all its water is SWAT+'s mass there plus the site's."""
    area = np.array([100.0, 100.0, 100.0, 100.0])
    amap = AreaMap(["h1", "h2"], np.array([0, 0, 1, 1]), np.array([0, 1, 2, 3]), area.copy())
    link = SimpleNamespace(map=amap, rate=np.array([0.01, 0.0]), package="rch")          # m d-1: h2 sent no water today
    sw = SimpleNamespace(get=lambda var: np.array([2.0, 3.0]))            # kg ha-1 leached
    t = SimpleNamespace(entry_nodes=lambda pkg: np.array([0, 1, 2, 3]))
    sm = SurfaceMass.__new__(SurfaceMass)
    sm.sw, sm.t, sm.x, sm.source, sm.source_area = sw, t, "no3", "hru", np.array([200.0, 200.0])
    mf6 = SimpleNamespace(cell_area=area)
    site_m3 = np.array([0.0, 0.5, 0.5, 0.0])
    site_kg = SITE_C * site_m3
    c, made, sent, dry = sm.recharge_mass(link, mf6, site_m3, site_kg)
    swat_m3 = np.array([1.0, 1.0, 0.0, 0.0])
    swat_kg = np.array([0.02, 0.02, 0.03, 0.03])                          # 2 and 3 kg ha-1 on 100 m2 cells
    np.testing.assert_allclose(c * (swat_m3 + site_m3), np.where(swat_m3 > 0, swat_kg, 0.0) + site_kg, rtol=1e-12)
    assert made == pytest.approx(0.04 + 0.06) and sent == pytest.approx(0.04) and dry == pytest.approx(0.06)
    c0, *_ = sm.recharge_mass(link, mf6)                                  # no site: as before
    np.testing.assert_allclose(c0, [0.02, 0.02, 0.0, 0.0], rtol=1e-12)


# ---------- into the streams ----------
def test_the_outfalls_loads_go_into_swats_point_source(site_mass):
    t = site_mass.ledger.table()
    np.testing.assert_array_equal(t[K + "point_source:campus:sent"], t["site:campus:outfall:OUT1:TSS:kg"])
    assert t[K + "point_source:campus:sent"].sum() > 0


def test_flooded_water_carries_no_load():
    """Flooded water on the point source has no SWMM load: it's the point source's stated concentration's, or
    booked as unstated, as any water no one reports."""
    from basinledger.driver import Basin
    b = Basin.__new__(Basin)
    b._point_kg, b._point_m3 = {}, {}
    b._point_add("nitrate", "swat:point_source:campus", 2.0, 10.0)
    assert b._point_kg["nitrate"]["swat:point_source:campus"] == 2.0
    assert b._point_m3["nitrate"]["swat:point_source:campus"] == 10.0     # the flooding's water isn't in it


def test_the_outfalls_heat_at_the_stated_temperature(site_mass):
    t = site_mass.ledger.table()
    water = t["site:campus:outfall:OUT1"] + t["site:campus:flooding"]
    np.testing.assert_allclose(t["route:swat:point_source:campus:heat_m3C"], 18.0 * water, rtol=1e-12)


# ---------- refused ----------
def test_a_site_recharging_with_transport_states_its_concentration(swatplus):
    with pytest.raises(ValueError, match=r"state recharge_concentration for \['nitrate'\]"):
        start(load(recharge_concentration={}), "site-mass-no-c").finalize()


def test_species_must_be_transported(swatplus):
    with pytest.raises(ValueError, match=r"recharge_concentration names \['chloride'\], which aren't transported"):
        start(load(recharge_concentration={"nitrate": SITE_C, "chloride": SITE_C}), "site-mass-unknown").finalize()


def test_a_species_carried_by_a_pollutant_swmm_lacks(swatplus):
    with pytest.raises(ValueError, match=r"carried by 'NO3', which isn't one of SWMM's pollutants"):
        start(load(species={"nitrate": "NO3"}), "site-mass-no-pollutant").finalize()


def test_stream_temperature_needs_the_sites(swatplus):
    cfg = load(temperature=None)
    cfg.outputs = {**cfg.outputs, "temperature": True}
    with pytest.raises(ValueError, match="SWMM has no water temperature"):
        start(cfg, "site-mass-no-temperature").finalize()


def test_site_config_reads_mass_and_heat(tmp_path):
    from basinledger.coupling.swmm import site_config
    base = {"name": "s", "inp": "x.inp", "outfalls": {"O": "outfall:out"}}
    s = site_config(tmp_path / "c.toml", tmp_path, {**base, "species": {"nitrate": "NO3"},
                                                    "recharge_concentration": {"nitrate": 0.001},
                                                    "temperature": 20}, lambda b, p: b / p)
    assert s.species == {"nitrate": "NO3"} and s.recharge_concentration == {"nitrate": 0.001}
    assert s.temperature == [20.0] * 12
    months = list(range(12))
    assert site_config(tmp_path / "c.toml", tmp_path, {**base, "temperature": months},
                       lambda b, p: b / p).temperature == [float(m) for m in months]
    for bad in ({"temperature": [1, 2]}, {"recharge_concentration": {"nitrate": -1}},
                {"species": {"a": "X", "b": "X"}}, {"temperature": True}):
        with pytest.raises(ValueError):
            site_config(tmp_path / "c.toml", tmp_path, {**base, **bad}, lambda b, p: b / p)


# ---------- hardening ----------
def test_monthly_temperatures_change_on_the_first(swatplus):
    """Twelve monthly temperatures: each day's heat at its own month's, January's to the 31st, February's from the 1st."""
    months = [5.0 + m for m in range(12)]
    cfg = load(temperature=months)
    cfg.days = 40
    b = run(cfg, "site-mass-months")
    t = b.ledger.table()
    water = t["site:campus:outfall:OUT1"] + t["site:campus:flooding"]
    want = np.array([months[0]] * 31 + [months[1]] * 9) * water
    np.testing.assert_allclose(t["route:swat:point_source:campus:heat_m3C"], want, rtol=1e-12)
    assert water[31:].sum() > 0 and water[:31].sum() > 0


def test_species_on_outfalls_sent_offsite_send_nothing_to_swat(swatplus):
    """A site's species with its water sent offsite: its loads are booked as leaving, none reach SWAT+'s point
    source, and no temperature is needed for water that reaches no point source."""
    cfg = load(outfalls={"OUT1": "offsite:creek"}, flooding="offsite:creek", temperature=None)
    cfg.outputs = {**cfg.outputs, "temperature": True}
    b = run(cfg, "site-mass-offsite")
    t = b.ledger.table()
    assert t["site:campus:outfall:OUT1:TSS:kg"].sum() > 0
    assert np.nansum(t.get(K + "point_source:campus:sent", np.zeros(1))) == 0.0
    assert "route:swat:point_source:campus:heat_m3C" not in t

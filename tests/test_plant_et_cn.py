"""SWAT2012's plant-ET curve number (``[plant_et_cn]``, coupling/plantcn.py; docs/design.md, The plant-ET curve
number):
- the rule as functions of the day's values, against numbers worked by hand from SWAT2012's lines (subbasin.f
  283-284 and 288, dailycn.f 80-86, curno.f 94 and 96);
- the config's section, checked on read, and the run's cn_froz from parameters.bsn."""

from __future__ import annotations

import json
import math
import warnings

import numpy as np
import pytest
from conftest import RUNS, SYNTHETIC

from basinledger import config as C
from basinledger.coupling import plantcn as P
from basinledger.coupling.plantcn import Settings
from basinledger.driver import Basin


# ---------- the rule ----------

def test_the_start_is_nine_tenths_of_s_max():
    np.testing.assert_allclose(P.initial([200.0, 50.0]), [180.0, 45.0])
    np.testing.assert_allclose(P.initial([200.0], share=0.5), [100.0])


def test_the_update_is_subbasin_f():
    # S = 100, S_max = 200, cncoef 1, E0 = 5: 100 + 5 exp(-0.5); then 20 mm reaching the soil and 2 + 0.5 + 1 + 3 mm
    # leaving it as surface runoff, tile, lateral and percolation
    s = P.update([100.0], [200.0], pet=[5.0], water=[20.0], qsurf=[2.0], qtile=[0.5], qlat=[1.0], perc=[3.0])
    assert s[0] == pytest.approx(100 + 5 * math.exp(-0.5) - 20 + 2 + 0.5 + 1 + 3, rel=1e-15)
    # cncoef weighs the drying: 2 halves the PET's term at S = S_max ln 2 / 2
    s = P.update([200 * math.log(2) / 2], [200.0], 4.0, 0.0, 0.0, 0.0, 0.0, 0.0, cncoef=2.0)
    assert s[0] == pytest.approx(200 * math.log(2) / 2 + 2.0, rel=1e-15)


def test_a_dry_spell_raises_s_and_slows_as_it_rises():
    s, smx, steps = np.array([0.0]), np.array([200.0]), []
    for _ in range(200):
        nxt = P.update(s, smx, 5.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        steps.append(float(nxt[0] - s[0]))
        s = nxt
    assert steps[0] == pytest.approx(5.0) and all(b < a for a, b in zip(steps, steps[1:]))
    # ICN = 1 has no cap: a long enough dry spell carries S past S_max (as SWAT2012 does)
    assert s[0] > 200.0


def test_cap_is_icn_2s_bound():
    s = P.update([190.0], [200.0], 30.0, 0.0, 0.0, 0.0, 0.0, 0.0, cap=1.0)
    assert s[0] == 200.0
    assert P.update([100.0], [200.0], 5.0, 0.0, 0.0, 0.0, 0.0, 0.0, cap=1.0)[0] < 200.0


def test_a_wet_day_can_take_s_below_zero_and_the_curve_number_holds_it_at_3_mm():
    s = P.update([20.0], [200.0], 1.0, 80.0, 5.0, 0.0, 0.0, 0.0)
    assert s[0] < 0
    r = P.retention(s, [200.0], [False])
    assert r[0] == 3.0 and P.curve_number(r)[0] == pytest.approx(25400 / 257)


def test_the_retention_and_curve_number_are_dailycn_f():
    smx = np.array([200.0, 200.0, 200.0, 200.0])
    s = np.array([150.0, 150.0, -10.0, 2.0])
    frozen = np.array([False, True, True, False])
    r = P.retention(s, smx, frozen, froz=0.000862)
    assert r[0] == 150.0
    assert r[1] == pytest.approx(200 * (1 - math.exp(-0.000862 * 150)), rel=1e-14)  # theory eq. 2:1.1.10
    # frozen from S below 3 mm: dailycn.f holds S to 3 mm first (line 80), so the frozen retention is S_max's share
    # of 3 mm, under the floor again (line 84)
    assert 200 * (1 - math.exp(-0.000862 * 3)) < 3 and r[2] == 3.0
    assert r[3] == 3.0
    np.testing.assert_allclose(P.curve_number([3.0, 254.0, 150.0]), [25400 / 257, 50.0, 25400 / 404], rtol=1e-15)


def test_a_new_cn2_keeps_s_share_of_s_max():
    s = P.rescale([90.0, 90.0, -6.0], [200.0, 200.0, 200.0], [100.0, 200.0, 300.0])
    np.testing.assert_allclose(s, [45.0, 90.0, -9.0])


# ---------- the config ----------

def _load(tmp_path, section: str):
    (tmp_path / "basin.toml").write_text(SYNTHETIC.read_text() + "\n" + section)
    return C.load(tmp_path / "basin.toml")


def test_off_without_the_section():
    assert C.load(SYNTHETIC).plant_et_cn is None


def test_the_section_and_its_defaults(tmp_path):
    assert _load(tmp_path, "[plant_et_cn]\n").plant_et_cn == Settings(cncoef=1.0, initial=0.9, cap=None)
    assert _load(tmp_path, "[plant_et_cn]\ncncoef = 0.5\ninitial = 1\ncap = 1.0\n").plant_et_cn == \
        Settings(0.5, 1.0, 1.0)


@pytest.mark.parametrize("section, message", [
    ("[plant_et_cn]\ncncoef = 0\n", "cncoef is a number above 0"),
    ("[plant_et_cn]\ncncoef = -1.0\n", "cncoef is a number above 0"),
    ("[plant_et_cn]\ninitial = true\n", "initial is a number above 0"),
    ("[plant_et_cn]\ncap = \"none\"\n", "cap is a number above 0"),
    ("[plant_et_cn]\nicn = 1\n", "unknown settings"),
])
def test_the_section_is_checked(tmp_path, section, message):
    with pytest.raises(ValueError, match=message):
        _load(tmp_path, section)


def _bsn(tmp_path, value: str, name: str = "cn_froz"):
    head = ["lai_noevap", "sw_init", "surq_lag", "adj_pkrt", "adj_pkrt_sed", "lin_sed", "exp_sed", "orgn_min",
            "n_uptake", "p_uptake", "n_perc", "p_perc", "p_soil", "p_avail", "rsd_decomp", "pest_perc", "msk_co1",
            "msk_co2", "msk_x", "nperco_lchtile", "evap_adj", "scoef", "denit_exp", "denit_frac", "man_bact",
            "adj_uhyd", name, "dorm_hr"]
    row = ["1.0"] * 26 + [value, "0.0"]
    p = tmp_path / "parameters.bsn"
    p.write_text("parameters.bsn: test\n" + " ".join(head) + "\n" + " ".join(row) + "\n")
    return p


def test_cn_froz_is_the_runs_own(tmp_path):
    assert P.cn_froz(_bsn(tmp_path, "0.00000")) == 0.000862  # unset: SWAT+'s basin_prm_default.f90
    assert P.cn_froz(_bsn(tmp_path, "0.00120")) == 0.0012
    with pytest.raises(ValueError, match="not cn_froz"):
        P.cn_froz(_bsn(tmp_path, "0.00120", name="dorm"))



# ---------- on SWAT+: the synthetic example's HRU as an upland forest ----------

DAYS = 400   # through the first winter
SAVE = 200   # the restart's pause

# each HRU's day from SWAT+'s own records (mm): in, out and the stores, for the HRU's water balance
IN = ("hru_wb:precip", "hru_wb:irr", "hru_wb:gwsoilq")
OUT = ("hru_wb:et", "hru_wb:surq_cont", "hru_wb:latq", "hru_wb:perc", "hru_wb:qtile")
STORES = ("hru_wb:sw_final", "hru_wb:sno_final")
READ = tuple(dict.fromkeys((*IN, *OUT, *STORES, "hru_wb:cn", P.WATER, *P.DAY.values())))


def upland(model, folder):
    """The synthetic example's HRU (Osu_1hru's rice paddy) as a temperate forest with no paddy: SWAT+ runs ``surface``
    only on an HRU without surface storage, so only there does it take the curve number set (swatplus-bmi's patch
    0008). As tests/test_soil_cover.py's forest, growing from the start, with no management schedule."""
    if model != "swatplus":
        return
    p = folder / "hru-data.hru"
    p.write_text(p.read_text().replace("rice140_lum", "frst_tems_lum").replace("paddy0001", "null"))
    p = folder / "plant.ini"
    lines = p.read_text().splitlines()
    i = next(k for k, ln in enumerate(lines) if ln.split()[:1] == ["frst_tems"])
    lines[i] = (f"{'':40s}frst_tems{'':12s} y{2.0:14.5f}{50000.0:14.5f}{0.0:14.5f}{0.0:14.5f}{1.0:14.5f}"
                f"{10000.0:14.5f}")
    p.write_text("\n".join(lines) + "\n")


def _run(name, s=None, days=DAYS, restart=None, save=None, read=True, prepare=upland):
    """The synthetic example's HRU as an upland forest to ``days`` (from ``restart``; saved after ``save`` days if
    given): its ledger, summary, each day's records (READ unless ``read`` is False, and with the option the curve
    numbers set, S at the day's end and the frozen HRUs) and the Basin's rule (None off)."""
    cfg = C.load(SYNTHETIC)
    cfg.run_folder = RUNS
    cfg.plant_et_cn = s
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        b = Basin(cfg, run=name, days=days, restart=restart, prepare=prepare)
    try:
        # off on a swatplus-bmi without the rule's variables: the rest
        read = [v for v in READ if b.sw.has(v)] if read else []
        rec = {v: [] for v in (*read, "set", "S", "frozen")}
        rec["S0"] = None if b.plant_cn is None else b.plant_cn.S.copy()
        rec["notes"] = [w for w in caught if issubclass(w.category, P.StartNote)]
        while b.day < days:
            b.step()
            for v in read:
                rec[v].append(b.sw.get(v).copy())
            if b.plant_cn is not None:
                rec["set"].append(b.plant_cn.cn.copy())
                rec["S"].append(b.plant_cn.S.copy())
                rec["frozen"].append(b.plant_cn.frozen.copy())
            if save is not None and b.day == save:
                b.save(RUNS / f"{name}-saved")
        out = b.write_outputs()
        rec = {k: np.array(v) if isinstance(v, list) and k != "notes" else v for k, v in rec.items()}
        return b.ledger.table(), json.loads((out / "summary.json").read_text()), rec, b.plant_cn
    finally:
        b.finalize()


@pytest.fixture(scope="module")
def off(swatplus):
    return _run("plantcn-off")


@pytest.fixture(scope="module")
def on(swatplus):
    try:
        return _run("plantcn-on", Settings(), save=SAVE)
    except ValueError as e:
        if "[plant_et_cn] needs swatplus-bmi" in str(e):
            pytest.skip(str(e))
        raise


def _residual(rec) -> np.ndarray:
    """Each HRU's water balance from the second day on, summed over the days (mm): in, less out, less the change in
    the soil's and the snow's water since the first day's end. SWAT+'s canopy storage isn't among the reads: it is
    in the residual, bounded by the canopy's capacity."""
    day = sum(rec[v] for v in IN) - sum(rec[v] for v in OUT)
    stores = sum(rec[v] for v in STORES)
    return np.cumsum(day[1:], axis=0) - (stores[1:] - stores[0])


def test_off_has_no_rule(off):
    ledger, summary, _, rule = off
    assert rule is None and "plant_et_cn" not in summary and not any(k.startswith("plant_et_cn:") for k in ledger)


def test_off_the_rules_variables_are_never_read_or_set(swatplus, monkeypatch):
    from basinledger.coupling import swatplus as S
    touched = []
    get, put = S.Swat.get, S.Swat.set
    monkeypatch.setattr(S.Swat, "get", lambda self, v: touched.append(v) or get(self, v))
    monkeypatch.setattr(S.Swat, "set", lambda self, v, x: touched.append(v) or put(self, v, x))
    _run("plantcn-off-touch", days=5, read=False)
    assert not {P.CN, P.SMX, P.WATER} & set(touched)


def test_on_swat_takes_the_curve_number_set_each_day(on):
    _, _, rec, _ = on
    np.testing.assert_array_equal(rec["hru_wb:cn"], rec["set"].astype(np.float32))


def test_on_s_follows_subbasin_f_from_swats_own_day(on):
    """S from the day's records, written out as SWAT2012's lines: curno.f 94, subbasin.f 283-284 and dailycn.f 80-86
    (cncoef 1)."""
    _, _, rec, rule = on
    smx, froz = rule.smx, rule.froz  # Osu_1hru's CN2 doesn't change in these days: S_max is the same throughout
    s = 0.9 * smx
    np.testing.assert_allclose(rec["S0"], s, rtol=1e-15)
    for d in range(DAYS):
        r = np.maximum(3.0, s)
        r = np.where(rec["frozen"][d], smx * (1.0 - np.exp(-froz * r)), r)
        np.testing.assert_allclose(rec["set"][d], 25400.0 / (np.maximum(3.0, r) + 254.0), rtol=1e-14)
        s = (s + rec[P.DAY["pet"]][d] * np.exp(-1.0 * s / smx) - rec[P.WATER][d] * 86400000.0 + rec[P.DAY["qsurf"]][d]
             + rec[P.DAY["qtile"]][d] + rec[P.DAY["qlat"]][d] + rec[P.DAY["perc"]][d])
        np.testing.assert_allclose(rec["S"][d], s, rtol=1e-12, atol=1e-9)


def test_on_the_rule_changes_the_runoff_and_its_hrus_water_still_closes(on, off):
    """The rule moves water between runoff and infiltration and creates none: each HRU's balance closes as off's
    does, with the runoff changed."""
    on_rec, off_rec = on[2], off[2]
    assert not np.array_equal(on_rec["hru_wb:surq_cont"], off_rec["hru_wb:surq_cont"])
    assert np.abs(on_rec["hru_wb:surq_cont"].sum() - off_rec["hru_wb:surq_cont"].sum()) > 1.0  # mm over the days
    bound = max(np.abs(_residual(off_rec)).max(), 1e-3)
    assert np.abs(_residual(on_rec)).max() <= bound + 1e-3


def test_the_water_is_precip_eff_rain_and_melt_less_snowfall_and_the_canopys_catch(on):
    """Not the gage's precipitation: on a snowfall day less reaches the soil, on a melt day more."""
    _, _, rec, _ = on
    water, precip = rec[P.WATER] * 86400000.0, rec["hru_wb:precip"]
    assert (water < precip - 0.5).any() and (water > precip + 0.5).any()
    assert np.all(water >= 0)


def test_on_a_paddy_the_set_is_never_taken_and_the_run_is_offs(swatplus, on):
    """Osu_1hru's rice paddy: SWAT+ doesn't run surface on an HRU with surface storage, so its water reads NaN, its S
    is kept, and every account is off's to the bit."""
    off_l, _, _, _ = _run("plantcn-paddy-off", days=60, prepare=None)
    on_l, summary, rec, rule = _run("plantcn-paddy-on", Settings(), days=60, prepare=None)
    assert np.isnan(rec[P.WATER]).all() and (rec["S"] == rec["S0"]).all()
    assert (on_l["plant_et_cn:surface_not_run"] == 1).all() and summary["plant_et_cn"]["surface_not_run_hru_days"] == 60
    for k, v in off_l.items():
        assert np.asarray(v).tobytes() == np.asarray(on_l[k]).tobytes(), k


def test_on_frozen_days_are_counted_and_reported(on):
    ledger, summary, rec, _ = on
    assert rec["frozen"].any()  # the first winter
    np.testing.assert_array_equal(ledger["plant_et_cn:frozen_hrus"], rec["frozen"].sum(axis=1))
    np.testing.assert_allclose(ledger["plant_et_cn:cn_mean"], rec["set"].mean(axis=1))
    assert summary["plant_et_cn"]["frozen_hru_days"] == float(rec["frozen"].sum())
    assert summary["plant_et_cn"]["cncoef"] == 1.0 and summary["plant_et_cn"]["cap"] is None


def test_a_restart_is_the_unbroken_run(on):
    ledger, _, rec, rule = on
    l2, _, r2, rule2 = _run("plantcn-restart", Settings(), restart=RUNS / "plantcn-on-saved")
    np.testing.assert_array_equal(r2["S0"], rec["S"][SAVE - 1])
    np.testing.assert_array_equal(r2["set"], rec["set"][SAVE:])
    np.testing.assert_array_equal(r2["S"], rec["S"][SAVE:])
    for k, v in l2.items():
        assert np.asarray(v)[SAVE:].tobytes() == np.asarray(ledger[k])[SAVE:].tobytes(), k
    assert not r2["notes"]


def test_a_restart_from_a_run_without_it_starts_s_again_with_a_note(on):
    _run("plantcn-off-save", days=SAVE, save=SAVE)
    _, _, rec, rule = _run("plantcn-late", Settings(), days=SAVE + 5, restart=RUNS / "plantcn-off-save-saved")
    np.testing.assert_allclose(rec["S0"], 0.9 * rule.smx)
    assert len(rec["notes"]) == 1 and "starts at 0.9 x S_max" in str(rec["notes"][0].message)

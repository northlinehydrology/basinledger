"""The footprint on a SWAT+ project with real routing units: many HRUs to a unit, each HRU a part of its unit (frac
below 1), each unit draining to its own channel and recharging its own aquifer.

Osu_1hru (test_site.py) has one HRU, the whole of its unit, so it can't show that the share is scaled by the HRU's
area to its unit's, or that the HRUs beside the site's are left alone. This test takes the project named by
``BASINLEDGER_SWATPLUS_PROJECT`` (a SWAT+ TxtInOut folder; skipped without one), finds two headwater units (their
channel and aquifer take water from that unit alone), and hands a site's land from them: half of one unit's largest
HRU and the whole of its smallest, and 30% of the other unit's largest. A year, whole and with the site's land taken:

- every HRU runs as before, to the byte (percolation, ET, runoff, lateral flow, tile flow);
- each aquifer's recharge falls by the site's percolation, every day;
- each unit's channel takes in less by the site's runoff, lateral and tile flow, and the aquifer's lower outflow,
  every day;
- every other aquifer, and every channel not downstream of the site, is identical to the byte.

The daily closures are held to SWAT+'s 4-byte reals (1e-6 of the day's largest value).
"""

from __future__ import annotations

import os
import shutil
import warnings
from pathlib import Path

import numpy as np
import pytest

PROJECT = os.environ.get("BASINLEDGER_SWATPLUS_PROJECT")
pytestmark = [pytest.mark.slow,
              pytest.mark.skipif(not PROJECT or not (Path(PROJECT) / "rout_unit.ele").exists(),
                                 reason="no SWAT+ project with routing units: set BASINLEDGER_SWATPLUS_PROJECT")]
DAYS = 365
RTOL = 1e-6
HRU_VARS = ["soil_water__percolation_volume_flux", "land_surface_water__evapotranspiration_volume_flux",
            "hru_wb:surq_gen", "hru_wb:surq_cont", "hru_wb:latq", "hru_wb:qtile", "hru_wb:perc"]
AQ_VARS = ["soil_water_sat-zone_top__recharge_volume_flux", "aquifer_water~outgoing__volume_flow_rate"]
CH_VARS = ["channel_entrance_water_x-section__volume_flow_rate"]
ROUTED = ["hru_wb:surq_cont", "hru_wb:latq", "hru_wb:qtile"]  # an HRU's total to its unit, mm on its area


def _rows(path):
    from basinledger.coupling.swatplus import _table
    lines, head, k = _table(path)
    return head, [ln.split() for ln in lines[k + 1:] if ln.split()]


def _outs(project, name):
    """Each object's id -> its outflows, (obj_typ, obj_id, hyd_typ) from the .con file's out_tot groups."""
    head, rows = _rows(project / name)
    j = head.index("out_tot")
    out = {}
    for w in rows:
        n = int(w[j])
        out[int(w[0])] = [(w[j + 1 + 4 * i], int(w[j + 2 + 4 * i]), w[j + 3 + 4 * i]) for i in range(n)]
    return out


def _elements(project):
    """Each routing unit's id -> its HRUs' ids (rout_unit.def ranges over rout_unit.ele)."""
    from basinledger.coupling.swatplus import _elements as unit_of
    _, ele = _rows(project / "rout_unit.ele")
    obj = {int(w[0]): (w[2], int(w[3])) for w in ele}
    _, rows = _rows(project / "rout_unit.def")
    ids = {w[1]: int(w[0]) for w in rows}
    units = {}
    for e, ru in sorted(unit_of(project).items()):
        units.setdefault(ids[ru], []).append(obj[e])
    return units


def _headwaters(project):
    """Routing units whose channel and aquifer take water from that unit (and the aquifer) alone."""
    files = {"hru": "hru.con", "ru": "rout_unit.con", "aqu": "aquifer.con", "sdc": "chandeg.con",
             "res": "reservoir.con"}
    outs = {t: _outs(project, f) for t, f in files.items() if (project / f).exists()}
    senders = {}
    for t, objs in outs.items():
        for i, links in objs.items():
            for typ, to, _ in links:
                senders.setdefault((typ, to), set()).add((t, i))
    units = _elements(project)
    found = []
    for ru, links in sorted(outs["ru"].items()):
        cha = [to for typ, to, hyd in links if typ == "sdc" and hyd == "tot"]
        aqu = [to for typ, to, hyd in links if typ == "aqu" and hyd == "rhg"]
        if len(links) != 2 or len(cha) != 1 or len(aqu) != 1:
            continue
        c, a = cha[0], aqu[0]
        if senders.get(("aqu", a)) != {("ru", ru)} or outs["aqu"].get(a) != [("sdc", c, "tot")]:
            continue
        if senders.get(("sdc", c)) != {("ru", ru), ("aqu", a)}:
            continue
        hrus = [i for typ, i in units[ru] if typ == "hru"]
        if len(hrus) >= 2 and len(hrus) == len(units[ru]):
            found.append((ru, c, a, hrus))
    return found, outs


def _downstream(outs, channel):
    """The channels downstream of one, itself included, through channels and reservoirs."""
    seen, todo = set(), [("sdc", channel)]
    while todo:
        typ, i = todo.pop()
        if typ == "sdc":
            if i in seen:
                continue
            seen.add(i)
        todo += [(t, to) for t, to, _ in outs.get(typ, {}).get(i, []) if t in ("sdc", "res")]
    return seen


def _year(folder):
    from swatplus_bmi import SwatPlusBmi
    m = SwatPlusBmi()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m.initialize(str(folder))
    try:
        got = {v: [] for v in HRU_VARS + AQ_VARS + CH_VARS}
        size = {v: m.get_grid_size(m.get_var_grid(v)) for v in got}
        for _ in range(DAYS):
            m.update()
            for v in got:
                got[v].append(m.get_value(v, np.empty(size[v], m.get_var_type(v))).copy())
        return {v: np.array(x, dtype=float) for v, x in got.items()}
    finally:
        m.finalize()


@pytest.fixture(scope="module")
def handed_over(swatplus, tmp_path_factory):
    from basinledger.coupling import swatplus as S
    project = Path(PROJECT)
    found, outs = _headwaters(project)
    if len(found) < 2:
        pytest.skip(f"{project}: fewer than two headwater routing units of several HRUs")
    head, rows = _rows(project / "hru.con")
    area = {int(w[0]): float(w[head.index("area")]) * 1e4 for w in rows}        # m2
    name = {int(w[0]): w[1] for w in rows}
    (r1, c1, a1, h1), (r2, c2, a2, h2) = found[:2]
    h1 = sorted(h1, key=lambda i: area[i])
    big2 = max(h2, key=lambda i: area[i])
    land = {h1[-1]: 0.5 * area[h1[-1]], h1[0]: area[h1[0]], big2: 0.3 * area[big2]}
    tmp = tmp_path_factory.mktemp("footprint-project")
    whole, part = tmp / "whole", tmp / "part"
    shutil.copytree(project, whole)
    shutil.copytree(project, part)
    kept, taken, _ = S.replace_land(part, {name[i]: a for i, a in land.items()})
    sites = [(a1, c1, [h1[-1], h1[0]]), (a2, c2, [big2])]
    return dict(whole=_year(whole), part=_year(part), land=land, kept=kept, taken=taken, sites=sites, outs=outs,
                areas=(S.aquifer_areas(whole), S.aquifer_areas(part)), name=name)


def test_the_shares_are_the_land_kept(handed_over):
    h = handed_over
    n = h["name"]
    (big1, small1), (big2,) = h["sites"][0][2], h["sites"][1][2]
    assert h["kept"] == pytest.approx({n[big1]: 0.5, n[small1]: 0.0, n[big2]: 0.7})
    aw, ap = h["areas"]
    for aqu, _, hrus in h["sites"]:
        a = f"aqu{aqu:03d}"
        assert aw[a] - ap[a] == pytest.approx(sum(h["land"][i] for i in hrus), rel=1e-6)


def test_every_hru_runs_as_before(handed_over):
    for v in HRU_VARS:
        np.testing.assert_array_equal(handed_over["whole"][v], handed_over["part"][v], err_msg=v)


def test_recharge_falls_by_the_sites_percolation(handed_over):
    h = handed_over
    W, P = h["whole"], h["part"]
    aw, ap = h["areas"]
    for aqu, _, hrus in h["sites"]:
        j, a = aqu - 1, f"aqu{aqu:03d}"
        was = W["soil_water_sat-zone_top__recharge_volume_flux"][:, j] * 86400 * aw[a]
        now = P["soil_water_sat-zone_top__recharge_volume_flux"][:, j] * 86400 * ap[a]
        site = sum(W["soil_water__percolation_volume_flux"][:, i - 1] * 86400 * h["land"][i] for i in hrus)
        assert site.sum() > 0
        np.testing.assert_allclose(was - now, site, rtol=0, atol=RTOL * was.max(), err_msg=a)


def test_the_channel_takes_in_less_by_the_sites_water(handed_over):
    h = handed_over
    W, P = h["whole"], h["part"]
    for aqu, cha, hrus in h["sites"]:
        j, k = aqu - 1, cha - 1
        was = W["channel_entrance_water_x-section__volume_flow_rate"][:, k] * 86400
        now = P["channel_entrance_water_x-section__volume_flow_rate"][:, k] * 86400
        aq_out = "aquifer_water~outgoing__volume_flow_rate"
        aquifer = (W[aq_out][:, j] - P[aq_out][:, j]) * 86400
        routed = sum(W[v][:, i - 1] / 1000 * h["land"][i] for i in hrus for v in ROUTED)
        np.testing.assert_allclose(was - now, routed + aquifer, rtol=0, atol=RTOL * was.max(), err_msg=f"sdc {cha}")


def test_the_rest_is_as_it_was(handed_over):
    h = handed_over
    W, P = h["whole"], h["part"]
    touched = {aqu - 1 for aqu, _, _ in h["sites"]}
    for v in AQ_VARS:
        changed = set(np.nonzero(np.any(W[v] != P[v], axis=0))[0])
        assert changed == touched, v
    below = set()
    for _, cha, _ in h["sites"]:
        below |= _downstream(h["outs"], cha)
    v = "channel_entrance_water_x-section__volume_flow_rate"
    changed = {k + 1 for k in np.nonzero(np.any(W[v] != P[v], axis=0))[0]}
    assert changed == below

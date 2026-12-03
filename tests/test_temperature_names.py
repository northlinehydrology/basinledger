"""Channels, routing units and their connections are read from SWAT+'s connection files by id, for names of any
width (the Virginia study's cha0075, cha1029 and rtu00010; Dec 2, 2026). Before, temperature.py and balance.py built a
channel's name as ``cha{id:03d}`` and its routing unit as ``"rtu" + name[3:]``, so every reach below cha1000 got no
upstream or land inflow.

The project here has 4-digit channels, 5-digit routing units and a trap: a routing unit named ``rtu1029`` that
drains to cha1200, not to cha1029 (the old name rule would have given it to cha1029)."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest

from basinledger.temperature import _links, stream_temperature

CON_HEAD = ("id name gis_id area lat lon elev {k} wst cst ovfl rule out_tot obj_typ obj_id hyd_typ frac")


def _con_row(i, name, area, k, outs, wst="sta1"):
    o = " ".join(f"{t} {oid} {h} {f:.5f}" for t, oid, h, f in outs)
    return f"{i} {name} {i} {area} 38.5 -77.5 100 {k} {wst} 0 0 0 {len(outs)} {o}".rstrip()


def _write(p: Path, lines):
    p.write_text("\n".join(lines) + "\n")


# channels: cha0075 (id 1) -> cha1029 (id 2) -> cha1200 (id 3, the outlet)
CHANNELS = [("cha0075", [("sdc", 2, "tot", 1.0)]), ("cha1029", [("sdc", 3, "tot", 1.0)]), ("cha1200", [])]
# routing units: name, its HRU, the channel id it drains to
UNITS = [("rtu00010", 1, 2), ("rtu00020", 2, 1), ("rtu1029", 3, 3)]
AREA_HA = {"rtu00010": 300.0, "rtu00020": 200.0, "rtu1029": 100.0}


def project(swat: Path, days: int = 2):
    swat.mkdir(parents=True)
    _write(swat / "file.cio", ["file.cio", "connect hru.con null rout_unit.con null null null null null recall.con "
                               "null null null chandeg.con"])
    _write(swat / "chandeg.con", ["chandeg.con", CON_HEAD.format(k="lcha")] +
           [_con_row(i + 1, n, 1000.0 * (i + 1), i + 1, outs) for i, (n, outs) in enumerate(CHANNELS)])
    _write(swat / "hyd-sed-lte.cha", ["hyd", "name wd dp slp len mann"] +
           [f"hyd{i + 1} 10.0 1.0 0.001 3.0 0.05" for i in range(3)])
    _write(swat / "channel-lte.cha", ["lte", "id name cha_ini cha_hyd"] +
           [f"{i + 1} {n} null hyd{i + 1}" for i, (n, _) in enumerate(CHANNELS)])
    _write(swat / "hru.con", ["hru.con", CON_HEAD.format(k="hru")] +
           [_con_row(h, f"hru{h:05d}", AREA_HA[u], h, []) for u, h, _ in UNITS])
    _write(swat / "rout_unit.con", ["rout_unit.con", CON_HEAD.format(k="rtu")] +
           [_con_row(k + 1, u, AREA_HA[u], k + 1, [("sdc", c, "tot", 1.0), ("aqu", 1, "rhg", 1.0)])
            for k, (u, _, c) in enumerate(UNITS)])
    _write(swat / "rout_unit.def", ["rout_unit.def", "id name elem_tot elements"] +
           [f"{k + 1} {u} 1 {k + 1}" for k, (u, _, _) in enumerate(UNITS)])
    _write(swat / "rout_unit.ele", ["rout_unit.ele", "id name obj_typ obj_id frac dlr"] +
           [f"{k + 1} hru{h:05d} hru {h} 1.0 0" for k, (_, h, _) in enumerate(UNITS)])
    _write(swat / "ls_unit.def", ["ls_unit.def", str(len(UNITS)), "id name area elem_tot elements"] +
           [f"{k + 1} {u} {AREA_HA[u]} 1 {k + 1}" for k, (u, _, _) in enumerate(UNITS)])
    _write(swat / "ls_unit.ele", ["ls_unit.ele", "id name obj_typ obj_typ_no bsn_frac sub_frac reg_frac"] +
           [f"{k + 1} hru{h:05d} hru {h} 0.3 1.0 0.0" for k, (_, h, _) in enumerate(UNITS)])
    _write(swat / "recall.con", ["recall.con: point sources (Basin Ledger)",
                                 "NUMB NAME GIS_ID AREA_HA LAT LONG ELEV RECALL WST CONSTIT OVERFLOW RULESET OUT_TOT "
                                 "OBTYP_OUT1 HTYPNO_OUT1 HTYP_OUT1 FRAC_OUT1",
                                 "1 plant1 1 0.000 38.5 -77.5 0 1 sta1 0 0 0 1 sdc 3 tot 1.0000"])
    _write(swat / "weather-sta.cli", ["weather-sta.cli", "name wgn pcp tmp slr hmd wnd wnd_dir atmo_dep",
                                      "sta1 null sta1.pcp sta1.tmp sta1.slr sta1.hmd sta1.wnd null null"])
    for kind, vals in (("tmp", "20.0 10.0"), ("slr", "20.0"), ("hmd", "0.7"), ("wnd", "2.0")):
        _write(swat / f"sta1.{kind}", ["sta", "nbyr tstep lat lon elev", "1 0 38.5 -77.5 100"] +
               [f"2011 {j} {vals}" for j in range(182 - 10, 182 + days)])
    flow = {"cha0075": (1.0, 1.0), "cha1029": (3.0, 3.0), "cha1200": (5.0, 5.0)}
    _write(swat / "channel_sd_day.txt", ["channel_sd", "jday mon day yr unit gis_id name flo_in flo_out x water_temp"] +
           [f"{182 + d} 7 {1 + d} 2011 {i + 1} {i + 1} {n} {flow[n][0]} {flow[n][1]} 15.0 0.0"
            for d in range(days) for i, (n, _) in enumerate(CHANNELS)])
    _write(swat / "lsunit_wb_day.txt", ["lsunit_wb", "jday mon day yr unit gis_id name precip snofall snomlt "
                                        "surq_gen latq"] +
           [f"{182 + d} 7 {1 + d} 2011 {k + 1} {k + 1} {u} 10.0 0.0 0.0 2.0 1.0"
            for d in range(days) for k, (u, _, _) in enumerate(UNITS)])
    out = swat.parent / "outputs"
    out.mkdir()
    with open(out / "ledger.csv", "w", newline="") as f:
        w = csv.writer(f)
        cols = [f"exchange:{n}:{k}" for n, _ in CHANNELS for k in ("applied", "seepage")]
        w.writerow(["date", *cols, "route:swat:point_source:plant1:delivered", "route:swat:point_source:plant1:heat_m3C"])
        for d in range(days):
            w.writerow([f"2011-07-{1 + d:02d}", *([0.0] * len(cols)), 8640.0, 8640.0 * 25.0])


def test_links_by_id(tmp_path):
    swat = tmp_path / "run" / "swatplus"
    project(swat)
    links = _links(swat)
    assert links.down["cha0075"] == [("cha1029", 1.0)]
    assert links.down["cha1029"] == [("cha1200", 1.0)]
    assert links.order.index("cha0075") < links.order.index("cha1029") < links.order.index("cha1200")
    assert links.land["cha1029"] == [("rtu00010", 1.0, 1.0)]
    assert links.land["cha0075"] == [("rtu00020", 1.0, 1.0)]
    assert links.land["cha1200"] == [("rtu1029", 1.0, 1.0)]  # not cha1029, whatever its name says
    assert links.points == {"plant1": "cha1200"}


def test_every_reach_gets_its_inflows(tmp_path):
    swat = tmp_path / "run" / "swatplus"
    project(swat)
    r = stream_temperature(swat.parent)
    j = {c: i for i, c in enumerate(r["channels"])}
    s = r["sources"]
    # upstream water: each channel's upstream outflow, m3 a day
    assert s["upstream"][0, j["cha1029"]] == pytest.approx(1.0 * 86400)
    assert s["upstream"][0, j["cha1200"]] == pytest.approx(3.0 * 86400)
    assert s["upstream"][0, j["cha0075"]] == 0.0
    # the land's water: surface 2 mm and lateral 1 mm over each unit's area, into the unit's own channel
    for c, u in (("cha1029", "rtu00010"), ("cha0075", "rtu00020"), ("cha1200", "rtu1029")):
        assert s["surface"][0, j[c]] == pytest.approx(2.0 / 1000 * AREA_HA[u] * 1e4)
        assert s["lateral"][0, j[c]] == pytest.approx(1.0 / 1000 * AREA_HA[u] * 1e4)
    # the point source's return, at its own temperature
    assert s["returns"][0, j["cha1200"]] == pytest.approx(8640.0)
    assert s["returns"][0, j["cha1029"]] == 0.0
    h = r["heat"]
    np.testing.assert_allclose(h["in_J"] + h["exchanged_J"] + h["floor_J"], h["out_J"], rtol=1e-9, atol=1.0)


def test_balance_other_inflow_by_id(tmp_path):
    """balance.py's channel inflow from upstream bodies: by the connection files' ids, not ``cha{id:03d}``."""
    from basinledger.balance import _other_inflow
    swat = tmp_path / "run" / "swatplus"
    project(swat, days=1)
    _write(swat / "basin_wb_day.txt", ["basin_wb", "jday mon day yr unit gis_id name surq_cha latq_cha",
                                       "182 7 1 2011 1 1 basin 0.0 0.0"])
    t = {"exchange:cha1029:applied": np.array([0.0]), "route:swat:point_source:plant1:delivered": np.array([0.0])}
    # inflows 1 + 3 + 5 m3/s; from upstream channels 1 (into cha1029) + 3 (into cha1200)
    assert _other_inflow(swat, t) == pytest.approx((9.0 - 4.0) * 86400)

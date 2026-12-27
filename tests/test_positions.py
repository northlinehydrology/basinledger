"""A composition's places, from the models' own files (positions.py)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from basinledger import positions

ROOT = Path(__file__).resolve().parents[1]

BASIN = """Basin: t
     Unit System: Metric
End:

Subbasin: A
{a}     Canvas X: 500000
     Canvas Y: 4500000
     Area: 10
     Downstream: J
End:

Junction: J
{j}     Canvas X: 501000
     Canvas Y: 4499000
End:
"""


def _basin(tmp_path, a="", j=""):
    f = tmp_path / "t.basin"
    f.write_text(BASIN.format(a=a, j=j))
    return positions.hechms(f)


LL = "     Latitude Degrees: 40.65\n     Longitude Degrees: -81.0\n"


def test_hec_hms_on_a_canvas_names_no_system(tmp_path):
    pytest.importorskip("hechms_bmi")
    m = _basin(tmp_path)
    assert "crs" not in m and "ties" not in m
    assert m["points"] == {"A": [500000.0, 4500000.0], "J": [501000.0, 4499000.0]} and m["flows"] == [["A", "J"]]


def test_a_place_given_both_ways_is_a_tie(tmp_path):
    pytest.importorskip("hechms_bmi")
    m = _basin(tmp_path, a=LL)
    assert "crs" not in m and m["ties"] == [[500000.0, 4500000.0, -81.0, 40.65]]


def test_hec_hms_with_every_place_in_longitude_and_latitude(tmp_path):
    pytest.importorskip("hechms_bmi")
    m = _basin(tmp_path, a=LL, j=LL)
    assert m["crs"] == "EPSG:4326" and m["points"]["A"] == [-81.0, 40.65]


def test_a_cross_section_is_where_its_cut_meets_the_river():
    river = np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 10.0]])
    assert positions._on(river, np.array([[4.0, -1.0], [4.0, 1.0]])).tolist() == [4.0, 0.0]
    assert positions._on(river, np.array([[9.0, 5.0], [9.5, 5.0]])).tolist() in ([10.0, 0.0], [10.0, 10.0])  # no crossing


def test_hec_ras_boundaries_stand_on_their_reach(tmp_path):
    h5py = pytest.importorskip("h5py")
    f = tmp_path / "p.hdf"
    with h5py.File(f, "w") as h:
        h.attrs["Units System"] = "SI Units"
        g = h.create_group("Geometry/River Centerlines")
        s = "S16"
        g["Attributes"] = np.array([(b"R", b"X")], dtype=[("River Name", s), ("Reach Name", s)])
        g["Polyline Info"] = np.array([[0, 2, 0, 1]])
        g["Polyline Points"] = np.array([[0.0, 0.0], [100.0, 0.0]])
        c = h.create_group("Geometry/Cross Sections")
        c["Attributes"] = np.array([(b"R", b"X", b"100"), (b"R", b"X", b"0")], dtype=[("River", s), ("Reach", s), ("RS", s)])
        c["Polyline Info"] = np.array([[0, 2, 0, 1], [2, 2, 1, 1]])
        c["Polyline Points"] = np.array([[0.0, -5.0], [0.0, 5.0], [100.0, -5.0], [100.0, 5.0]])
    m = positions.hecras(f, [("top", "River: R  Reach: X  RS: 100"), ("gain", "River: R  Reach: X  RS: 100 to 0"),
                             ("lost", "River: Q  Reach: X  RS: 1")])
    assert m["units"] == "m" and m["lines"] == [{"id": "R/X", "xy": [[0.0, 0.0], [100.0, 0.0]]}] and "crs" not in m
    assert m["points"] == {"R/X/100": [0.0, 0.0], "R/X/0": [100.0, 0.0], "top": [0.0, 0.0], "gain": [50.0, 0.0]}


CON = "t\nid name gis_id area lat lon elev obj wst cst ovfl rule out_tot obj_typ obj_id hyd_typ frac\n"


def test_swatplus_channels_and_what_they_drain_to(tmp_path):
    (tmp_path / "chandeg.con").write_text(CON + "1 cha1 1 3.0 35.6 127.3 100 1 w 0 0 0 1 sdc 2 tot 1.0\n"
                                          "2 cha2 2 3.0 35.5 127.4 90 2 w 0 0 0 1 out 1 tot 1.0\n")
    m = positions.swatplus(tmp_path)
    assert m["points"] == {"cha1": [127.3, 35.6], "cha2": [127.4, 35.5]} and m["flows"] == [["cha1", "cha2"]]
    (tmp_path / "recall.con").write_text(CON.upper() + "1 plant 1 0 35.4 127.2 0 1 w 0 0 0 1 sdc 1 tot 1.0\n"
                                         "2 unplaced 2 0 0 0 0 2 w 0 0 0 1 sdc 1 tot 1.0\n")
    m = positions.swatplus(tmp_path)
    assert m["points"]["plant"] == [127.2, 35.4] and "unplaced" not in m["points"]
    assert m["flows"] == [["plant", "cha1"], ["cha1", "cha2"]]
    (tmp_path / "recall.con").unlink()
    (tmp_path / "chandeg.con").write_text(CON + "1 cha1 1 3.0 0 0 100 1 w 0 0 0 0\n")
    assert positions.swatplus(tmp_path) is None

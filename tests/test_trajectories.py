"""Dated land maps to a trajectory map and a schedule (trajectories.py; docs/design/dated-land-change.md)."""

from __future__ import annotations

import csv
import datetime as dt

import numpy as np
import pytest

from basinledger import trajectories as T

D1, D2, D3 = dt.date(2001, 1, 1), dt.date(2008, 1, 1), dt.date(2015, 1, 1)
F, P, L, M = 41, 81, 22, 23          # forest, pasture, developed low and medium (NLCD's codes)
DEV = {L, M}


def maps():
    a = np.array([[F, F, P, P],
                  [F, F, P, P]])
    b = np.array([[L, F, P, L],          # (0,0) forest built on in 2008; (0,3) pasture built on
                  [F, P, F, L]])         # (1,1) forest to pasture, (1,2) pasture to forest: rotation, not counted
    c = np.array([[M, F, L, L],          # (0,0) densified in 2015; (0,2) built on in 2015
                  [F, P, F, L]])
    return {D1: a, D2: b, D3: c}


def new_development(old, new):
    return new in DEV and (old not in DEV or new != old)


def test_trajectories_of_counted_changes():
    t = T.trajectories(maps(), counts=new_development)
    assert t.table == {1000: ((D1, F), (D2, L), (D3, M)),
                       1001: ((D1, P), (D3, L)),
                       1002: ((D1, P), (D2, L))}
    np.testing.assert_array_equal(t.codes, [[1000, F, 1001, 1002],
                                            [F, F, P, 1002]])       # rotations keep the first map's class
    assert t.cells == {1000: 1, 1001: 1, 1002: 2} and t.dropped == 0


def test_every_change_counts_without_a_rule():
    t = T.trajectories(maps())
    assert ((D1, F), (D2, P)) in t.table.values() and ((D1, P), (D2, F)) in t.table.values()


def test_the_floor_by_zone():
    zones = np.array([[1, 1, 1, 2],
                      [1, 1, 1, 2]])
    t = T.trajectories(maps(), counts=new_development, zones=zones, floor_cells=2)
    assert t.table == {1000: ((D1, P), (D2, L))}           # only the 2-cell trajectory in zone 2 keeps its code
    np.testing.assert_array_equal(t.codes, [[F, F, P, 1000], [F, F, P, 1000]])
    assert t.dropped == 2


def test_nodata_is_left_alone():
    m = maps()
    m[D2] = m[D2].copy()
    m[D2][0, 0] = 0
    t = T.trajectories(m, counts=new_development, nodata=0)
    assert t.codes[0, 0] == F


@pytest.mark.parametrize("kw, why", [({"first_code": 50}, "first_code"), ({"zones": np.zeros((3, 3))}, "zones")])
def test_refused(kw, why):
    with pytest.raises(ValueError, match=why):
        T.trajectories(maps(), **kw)


def test_one_map_is_refused():
    with pytest.raises(ValueError, match="two"):
        T.trajectories({D1: maps()[D1]})


def test_lookup_and_schedule(tmp_path):
    t = T.trajectories(maps(), counts=new_development)
    lu = {F: "frst", P: "past", L: "urld", M: "urmd"}
    assert T.lookup(t.table, lu) == {1000: "frst_t1000", 1001: "past_t1001", 1002: "past_t1002"}
    rows = T.schedule({"hru0001": 1000, "hru0002": 1002, "hru0003": F}, t.table, lu)
    assert rows == [("hru0001", D2, "urld"), ("hru0002", D2, "urld"), ("hru0001", D3, "urmd")]
    path = T.write_schedule(tmp_path / "changes.csv", rows)
    with open(path, newline="") as f:
        got = list(csv.DictReader(f))
    assert got[0] == {"hru": "hru0001", "date": "2008-01-01", "land_use": "urld"}
    from basinledger.coupling.landchange import read_schedule
    assert [(r.hru, r.date, r.land_use) for r in read_schedule([path])] == rows


def test_a_class_without_a_land_use_is_refused():
    t = T.trajectories(maps(), counts=new_development)
    with pytest.raises(ValueError, match="no land use"):
        T.schedule({"hru0001": 1000}, t.table, {F: "frst"})

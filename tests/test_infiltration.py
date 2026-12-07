"""Inflow and infiltration into a system's sewer by month or by date (design 0028, B18; chain.py): ``infiltration``
a constant, 12 monthly values (m3 s-1) or a dated CSV (``date,m3_s``, each row held to the next date). A stated series,
not a constant fitted beside a flat indoor class (the two are collinear). It reaches the plant the next day with the
sewer, carrying no mass [A]."""

from __future__ import annotations

import datetime as dt
import warnings

import numpy as np
import pytest

from basinledger import config as C
from basinledger.chain import UtilityChain
from basinledger.ledger import FLOAT32, Ledger
from conftest import ROOT, RUNS

DAY = 86400.0
MONTHLY = [0.0004, 0.0005, 0.0004, 0.0003, 0.0002, 0.0001, 0.00005, 0.00005, 0.0001, 0.0002, 0.0003, 0.0004]


def system(tmp_path=None, infiltration=MONTHLY):
    return UtilityChain.from_config({"name": "town", "outfall": "outfall:plant", "losses": 0.0,
                                     "sources": [{"route": "well:a", "share": 1.0}],
                                     "customers": [{"name": "indoor", "demand": 0.001, "sewered": 1.0}],
                                     "infiltration": infiltration}, tmp_path)


def test_by_month():
    L = Ledger()
    t = system()
    t.declare(L, rtol=FLOAT32)
    for date in (dt.date(2010, 2, 10), dt.date(2010, 7, 10)):
        t.close_day(L, date)
        L.close_day()
        assert t.held["sewer"] == pytest.approx((0.001 + MONTHLY[date.month - 1]) * DAY)
    np.testing.assert_allclose(L.table()["utility:town:infiltration"], [0.0005 * DAY, 0.00005 * DAY])


def test_by_date_held_to_the_next(tmp_path):
    (tmp_path / "ii.csv").write_text("date,m3_s\n2010-01-01,0.0003\n2010-03-15,0.0001\n")
    t = system(tmp_path, "ii.csv")
    assert t.infiltration_on(dt.date(2010, 3, 14)) == 0.0003
    assert t.infiltration_on(dt.date(2012, 1, 1)) == 0.0001
    with pytest.raises(ValueError, match="no infiltration on or before 2009-12-31"):
        t.infiltration_on(dt.date(2009, 12, 31))
    assert t.needs(False)["effluent"]   # inflow alone gives the plant an outflow


@pytest.mark.parametrize("spec, text, match", [
    (-0.001, None, "not below zero"),
    ([0.001] * 11, None, "12 monthly values"),
    (True, None, "m3 s-1, 12 monthly"),
    ("ii.csv", "date,m3\n2010-01-01,1\n", "the columns date and m3_s"),
    ("ii.csv", "date,m3_s\n2010-01-01,1\n2010-01-01,2\n", "a date twice"),
    ("ii.csv", "date,m3_s\n2010-01-01,-1\n", "not below zero"),
])
def test_bad_infiltration_is_refused(tmp_path, spec, text, match):
    if text:
        (tmp_path / "ii.csv").write_text(text)
    with pytest.raises(ValueError, match=match):
        system(tmp_path, spec)


def test_coupled_the_plant_takes_it_the_next_day(tmp_path):
    from basinledger.driver import Basin
    (tmp_path / "ii.csv").write_text("date,m3_s\n2010-01-01,0.0002\n2010-01-11,0.0006\n")
    cfg = C.load(ROOT / "examples" / "synthetic" / "users_alone.toml")
    cfg.run_folder = RUNS
    cfg.utilities = [{"name": "town", "outfall": "outfall:plant", "sources": [{"route": "offsite:wells", "share": 1.0}],
                      "customers": [{"name": "indoor", "demand": 0.001, "sewered": 1.0}],
                      "infiltration": str(tmp_path / "ii.csv")}]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="infiltration")
        try:
            b.run()
        finally:
            b.finalize()
    T = b.ledger.table()
    ii = np.where(np.arange(30) < 10, 0.0002, 0.0006) * DAY
    np.testing.assert_allclose(T["utility:town:infiltration"], ii, rtol=1e-12)
    np.testing.assert_allclose(T["route:outfall:plant:delivered"][1:], 0.001 * DAY + ii[:-1], rtol=1e-12)

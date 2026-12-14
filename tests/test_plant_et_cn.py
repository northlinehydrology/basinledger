"""SWAT2012's plant-ET curve number (coupling/plantcn.py): the rule as functions of the day's values, against
numbers worked by hand from SWAT2012's lines (subbasin.f 283-284 and 288, dailycn.f 80-86, curno.f 94 and 96)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from basinledger.coupling import plantcn as P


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


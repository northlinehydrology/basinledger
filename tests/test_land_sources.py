"""Land sources of nitrate and phosphorus (``[transport.<species>] sources``; docs/design.md, Land sources of nitrate
and phosphorus; asked by the Virginia study, Dec 2, 2026, for rural septic N and P, which its SWAT+ project has no path
for).

A source in salt's form (kg per m2 of the HRU a year; uniform or monthly) is held per HRU below the roots until the
HRU recharges, then goes with its recharge into the aquifer, HRU by HRU, with SWAT+'s leached mass:

- the held store: nothing lost on dry days, all of it out on the next day the HRU recharges, the day's mass closed;
- the config: only with recharge = "swatplus" and HRU recharge; no fertilizer timing; multipliers name groups;
- on the synthetic nitrate example: a uniform septic source of round rates enters whole (its year's amount over the
  days), every pair holds every day (sources = to recharge + held change; due = SWAT+'s made + the land's = sent +
  no water), the aquifer receives the extra mass, and a calibration multiplier (model transport, target
  nitrate:septic) scales it; a restart carries the held store on.
"""

from __future__ import annotations

import datetime as dt
import warnings

import numpy as np
import pytest
from conftest import RUNS
from test_transport_stream import nitrate_config

from basinledger.coupling.surface_mass import LandSources
from basinledger.salt import LandSource

RATE = 1e-3  # kg m-2 a year [A]: a round rate, not data


# ---------- the held store ----------

def test_held_until_the_hru_recharges_and_closed_each_day():
    area = np.array([1000.0, 2000.0])
    ls = LandSources("nitrate", [LandSource("septic", RATE)], {}, ["a", "b"], area, ["urb", "frst"],
                     dt.date(2011, 1, 1), 365)
    added_total = released_total = 0.0
    for d in range(365):
        recharging = np.array([d % 7 == 0, False])  # a recharges weekly, b never
        added, out, change = ls.day(dt.date(2011, 1, 1) + dt.timedelta(days=d), recharging)
        assert sum(added.values()) == pytest.approx(out.sum() + change, rel=1e-12, abs=1e-15)
        assert out[1] == 0.0
        added_total += sum(added.values())
        released_total += out.sum()
    assert added_total == pytest.approx(RATE * area.sum(), rel=1e-12)  # the year's amount, whole
    assert ls.held[1] == pytest.approx(RATE * area[1], rel=1e-12)       # b's all held
    assert released_total + ls.held.sum() == pytest.approx(added_total, rel=1e-12)
    # by land use, monthly
    ls = LandSources("nitrate", [LandSource("septic", {"urb": RATE}, by="landuse", timing=[1.0] * 6 + [0.0] * 6)],
                     {"septic": 2.0}, ["a", "b"], area, ["urb", "frst"], dt.date(2011, 1, 1), 365)
    added, _, _ = ls.day(dt.date(2011, 8, 1), np.array([True, True]))
    assert added["septic"] == 0.0
    added, out, _ = ls.day(dt.date(2011, 2, 1), np.array([True, True]))
    assert out[1] == 0.0 and out[0] == pytest.approx(2.0 * RATE * 1000.0 / 6 / 28, rel=1e-12)


# ---------- the config ----------

CONFIG = """
name = "t"
[swatplus]
project = "p"
[modflow6]
workspace = "mf"
[recharge]
package = "rch"
source = "{source}"
map = "all:hru0001"
[transport.nitrate]
surface = "no3"
recharge = {recharge}
{more}
"""


@pytest.mark.parametrize("source, recharge, more, why", [
    ("hru", '"swatplus"', 'sources = [{name = "septic", rate = 0.001, timing = "uniform"}]', None),
    ("hru", "0.002", 'sources = [{name = "septic", rate = 0.001}]', 'recharge = "swatplus"'),
    ("aquifer", '"swatplus"', 'sources = [{name = "septic", rate = 0.001}]', 'source = "hru"'),
    ("hru", '"swatplus"', 'sources = [{name = "septic", rate = 0.001, timing = "fertilizer"}]', "monthly weights"),
    ("hru", '"swatplus"', 'sources = [{name = "septic", rate = 0.001}]\nmultipliers = {road = 2.0}', "no source group"),
    ("hru", '"swatplus"', 'sources = [{name = "s", rate = 0.001}, {name = "s", rate = 0.002}]', "a name of its own"),
])
def test_the_config_takes_land_sources_where_they_go(tmp_path, source, recharge, more, why):
    from basinledger import config as C
    p = tmp_path / "t.toml"
    p.write_text(CONFIG.format(source=source, recharge=recharge, more=more))
    if why is None:
        t = C.load(p).transport["nitrate"]
        assert [x.name for x in t["sources"]] == ["septic"] and t["multipliers"] == {}
    else:
        with pytest.raises(ValueError, match=why):
            C.load(p)


# ---------- on the models ----------

DAYS = 120


def septic_config(rate=RATE):
    cfg = nitrate_config()
    cfg.transport = {sp: dict(t) for sp, t in cfg.transport.items()}
    cfg.transport["nitrate"]["sources"] = [LandSource("septic", rate)]
    cfg.transport["nitrate"]["multipliers"] = {}
    return cfg


def run(cfg, name, days=DAYS, parameters=None, restart=None, save_at=None):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days, parameters=parameters, restart=restart)
    try:
        while b.day < (save_at or b.days):
            b.step()
        if save_at:
            b.save(b.folder / "state")
        return b.ledger.table()
    finally:
        b.finalize()


@pytest.fixture(scope="module")
def base(swatplus):
    return run(nitrate_config(), "septic-base")


@pytest.fixture(scope="module")
def septic(swatplus):
    return run(septic_config(), "septic")


def test_the_septic_mass_enters_whole_and_every_pair_holds(base, septic):
    t, k = septic, "transport:nitrate:"
    area = 1e5  # Osu_1hru's one HRU, 10 ha
    added = np.nansum(t[k + "land:source:septic"])
    assert added == pytest.approx(RATE * area * DAYS / 365, rel=1e-12)  # 2010: 365 days
    held, to_rch = np.asarray(t[k + "land:held"], float), np.nansum(t[k + "land:to_recharge"])
    assert to_rch + held[-1] == pytest.approx(added, rel=1e-12)
    assert to_rch > 0
    due = np.asarray(t[k + "recharge:due"], float)
    np.testing.assert_allclose(due, np.asarray(t[k + "recharge:made"], float) + np.nan_to_num(t[k + "land:to_recharge"]),
                               rtol=1e-12, atol=1e-15)
    np.testing.assert_allclose(due, np.nan_to_num(t[k + "recharge:sent"]) + np.nan_to_num(t[k + "recharge:no_water"]),
                               rtol=1e-9, atol=1e-12)
    assert np.nanmax(np.abs(t[k + "closure_share"])) < 1e-6
    # the aquifer received what the land released, about: SWAT+'s own leached mass moves a little too, since the
    # example's soil link carries the aquifer's nitrate up into the soil (0.07% by day 10)
    extra = np.nansum(t[k + "recharge:received"]) - np.nansum(base[k + "recharge:received"])
    assert extra == pytest.approx(to_rch, rel=0.05)


def test_a_calibration_multiplier_scales_the_source(septic):
    from basinledger.calibration import Parameter
    t = run(septic_config(), "septic-x3", days=40,
            parameters=[Parameter("septic_n", "transport", "nitrate:septic", 3.0, 0.1, 10.0)])
    k = "transport:nitrate:land:source:septic"
    np.testing.assert_allclose(t[k], 3.0 * np.asarray(septic[k][:40]), rtol=1e-12)
    with pytest.raises(ValueError, match="no source group"):
        run(septic_config(), "septic-bad", days=1,
            parameters=[Parameter("road_n", "transport", "nitrate:road", 3.0, 0.1, 10.0)])


def test_a_restart_carries_the_held_store_on(septic):
    run(septic_config(), "septic-warm", save_at=60)
    t = run(septic_config(), "septic-restarted", restart=RUNS / "septic-warm" / "state")
    k = "transport:nitrate:"
    for a in ("land:held", "land:to_recharge", "recharge:due"):
        np.testing.assert_array_equal(np.asarray(t[a if a.startswith(k) else k + a][60:], float),
                                      np.asarray(septic[k + a][60:], float), err_msg=a)

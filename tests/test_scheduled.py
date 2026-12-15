"""Scheduled plants (``schedule`` on a user with a bus; schedule.py, grid.py): a campus's emergency diesels run in their
schedule's hours and no others, never on dispatch; what they make nets from their bus's load, so the grid serves less
then and the energy closes; their emissions are kept by the hour and by unit for AERMOD; a restart carries them; and a
config without a schedule is as before.

They run the synthetic grid with the synthetic diesels (``examples/synthetic/grid_diesel.toml``) beside the same grid
without them (``grid_alone.toml``); they need pypsa-bmi. The AERMOD tests need aermod-bmi and its AERMOD build."""
from __future__ import annotations

import csv
import dataclasses
import datetime as dt

import numpy as np
import pytest

from basinledger import config as C
from basinledger.schedule import Schedule
from conftest import RUNS
from test_grid import SYNTHETIC, assert_restart_matches, config, run, table, with_users

DAYS = 9
GEN = "power_plant__electric_power_demand"
PUMP = "fire_pump__shaft_power_demand"
START = dt.date(2010, 1, 1)
# grid_diesel.toml's schedule, by (day, hour): MW asked of the generators, and of the fire pump
GEN_HOURS = {(4, 10): 2.0, (4, 11): 2.0, (6, 14): 1.0, (6, 15): 1.0, **{(7, h): 6.0 for h in range(13, 17)}}
PUMP_HOURS = {(5, 9): 0.3, **{(7, h): 0.3 for h in range(13, 17)}}


# ---------- the schedule, anywhere ----------
def test_the_schedule_gives_its_hours():
    s = config("grid_diesel.toml").users[2].schedule
    mw = s.hourly_mw(START, 15, GEN)
    got = {(int(i) // 24, int(i) % 24): float(mw[GEN][i]) for i in np.flatnonzero(mw[GEN])}
    assert got == {**GEN_HOURS, (11, 10): 2.0, (13, 14): 1.0, (13, 15): 1.0}   # G02 every other week
    got = {(int(i) // 24, int(i) % 24): float(mw[PUMP][i]) for i in np.flatnonzero(mw[PUMP])}
    assert got == {**PUMP_HOURS, (12, 9): 0.3}


def test_a_window_past_midnight_and_overlapping_windows():
    s = Schedule("t", {"units": {"A": 1.0}, "events": [{"date": "2010-01-02", "hour": 22, "hours": 4, "units": "all"},
                                                       {"date": "2010-01-03", "hour": 0, "hours": 1, "units": ["A"],
                                                        "load": 0.5}]})
    a = s.loads(START, 4)["A"]
    assert np.flatnonzero(a).tolist() == [46, 47, 48, 49] and a[48] == 1.0   # one unit runs once, at the larger load
    w = Schedule("t", {"units": {"A": 1.0}, "weekly": [{"weekday": "fri", "hour": 0, "hours": 2, "units": ["A"],
                                                        "first": dt.date(2009, 12, 18), "every": 2}]})
    assert np.flatnonzero(w.loads(START, 30)["A"]).tolist() == [0, 1, 336, 337, 672, 673]


@pytest.mark.parametrize("s, says", [
    ({"weekly": [{"weekday": "tue", "hour": 1, "hours": 1, "units": ["A"]}]}, "takes units"),
    ({"units": {"A": 0}, "events": [{"date": "2010-01-02", "hour": 1, "hours": 1, "units": "all"}]}, "above 0"),
    ({"units": {"A": 1.0}}, "never runs"),
    ({"units": {"A": 1.0}, "weekly": [{"weekday": "tues", "hour": 25, "hours": 1, "units": ["A"]}]}, "whole number"),
    ({"units": {"A": 1.0}, "weekly": [{"weekday": "xyz", "hour": 1, "hours": 1, "units": ["A"]}]}, "weekday"),
    ({"units": {"A": 1.0}, "weekly": [{"weekday": "tue", "hour": 1, "hours": 1, "units": ["B"]}]}, "schedule's units"),
    ({"units": {"A": 1.0}, "weekly": [{"weekday": "tue", "hour": 1, "hours": 1, "units": ["A"],
                                       "first": "2010-01-06"}]}, "isn't a tue"),
    ({"units": {"A": {"mw": 1.0, "input": "x"}}, "weekly": []}, "names the part"),
    ({"units": {"A": 1.0}, "events": [{"date": "2010-01-02", "hour": 1, "hours": 1, "units": "all", "load": 1.5}]},
     "at most 1"),
])
def test_a_bad_schedule_is_refused(s, says):
    with pytest.raises(ValueError, match=says):
        Schedule("t", s)


@pytest.mark.parametrize("change, says", [
    ({"generator": "Frankfurt Gas"}, "not a generator"),
    ({"bus": None}, "give it a bus"),
])
def test_a_scheduled_plant_needs_a_bus_and_no_generator(tmp_path, change, says):
    text = (SYNTHETIC / "grid_diesel.toml").read_text()
    if "generator" in change:
        text = text.replace('bus = "London"               # what', 'generator = "Frankfurt Gas"\n# what')
    else:
        text = text.replace('bus = "London"               # what', '# what')
    p = SYNTHETIC / f"_scheduled_{tmp_path.name}.toml"
    p.write_text(text)
    try:
        with pytest.raises(ValueError, match=says):
            C.load(p)
    finally:
        p.unlink()


# ---------- the runs ----------
def _capture(cfg, name, days=DAYS):
    """A run, keeping each day's network load at London, the diesels' hourly electricity and their units' emissions."""
    pytest.importorskip("pypsa_bmi")
    from basinledger import grid as G
    kept = {"london": [], "made": [], "units": [], "total": []}
    window = G.GridSlot.window

    def wrapped(self, d, uses, L):
        window(self, d, uses, L)
        i = self.ids["bus"].index("London")
        kept["london"].append(self.bmi.get_value_ptr("bus_electric_load__power").reshape(-1, 24)[i].copy())
        if self.scheduled:
            kept["made"].append(uses["diesels"].hourly["output"].copy())
            kept["units"].append({u: {sp: a.copy() for sp, a in x.items()}
                                  for u, x in self.unit_emission["diesels"].items()})
            kept["total"].append({sp: a.copy() for sp, a in self.hourly_emission["diesels"].items()})
            kept.setdefault("pump", []).append(uses["diesels"].hourly["part:fire_pump:nox"].copy())

    G.GridSlot.window = wrapped
    try:
        b, out = run(cfg, name, days=days)
    finally:
        G.GridSlot.window = window
    return b, out, {k: np.array(v) if k in ("london", "made", "pump") else v for k, v in kept.items()}


@pytest.fixture(scope="module")
def diesel():
    return _capture(config("grid_diesel.toml"), "grid-diesel")


@pytest.fixture(scope="module")
def alone():
    return _capture(config(), "grid-diesel-alone")


def test_the_scheduled_hours_run_and_no_others(diesel):
    """The generators make what their schedule asked in its hours and nothing in any other, the fire pump's hours
    included (it makes no electricity)."""
    _, _, k = diesel
    want = np.zeros((DAYS, 24))
    for (d, h), mw in GEN_HOURS.items():
        want[d, h] = mw
    assert np.array_equal(k["made"], want)
    pump = np.zeros((DAYS, 24), bool)
    for d, h in PUMP_HOURS:
        pump[d, h] = True
    assert np.array_equal(k["pump"] > 0, pump)   # the fire pump emits in its own hours and no others


def test_the_bus_load_is_less_by_the_diesels_mw(diesel, alone):
    """In the scheduled hours the network's load at London is the campus's less what the diesels made; in every other
    hour it is the same as without them."""
    _, _, k = diesel
    _, _, a = alone
    assert np.allclose(a["london"] - k["london"], k["made"], rtol=0, atol=1e-9)
    assert np.array_equal(a["london"][k["made"] == 0], k["london"][k["made"] == 0])


def test_the_energy_closes(diesel):
    b, _, k = diesel
    t = table(b)
    assert np.allclose(t["grid:load:users:gross"] - t["grid:load:users"], t["heat:diesels:electricity"], rtol=1e-12)
    assert np.allclose(t["heat:diesels:electricity"], k["made"].sum(axis=1), rtol=1e-12)
    assert np.allclose(t["heat:diesels:fuel"], t["heat:diesels:electricity"] + t["heat:diesels:unsplit"], rtol=1e-12)
    assert np.allclose(t["grid:scheduled:diesels:asked"],
                       t["heat:diesels:electricity"] + t["grid:scheduled:diesels:not_made"], rtol=1e-12)
    supply = t["grid:generation"] + t["grid:unserved"] + t["grid:storage:discharging"]
    demand = t["grid:load:network"] + t["grid:load:users"] + t["grid:losses"] + t["grid:storage:charging"]
    assert np.allclose(supply, demand, rtol=1e-9, atol=1e-6)
    assert t["heat:diesels:fuel"][5] > 0 == t["heat:diesels:electricity"][5]   # the fire pump alone burns fuel


def test_units_share_the_plants_emissions_each_hour(diesel):
    """Each hour the units' emissions add to the plant's; the fire pump's unit carries the fire pump's own part, and the
    generators share the rest by their MW."""
    b, _, k = diesel
    for d in range(DAYS):
        units, total = k["units"][d], k["total"][d]
        for sp in ("nox", "co2"):
            assert np.allclose(sum(u[sp] for u in units.values()), total[sp], rtol=1e-12, atol=1e-18)
        assert np.array_equal(units["FP1"]["nox"], k["pump"][d])
    ev = k["units"][7]
    assert np.allclose(ev["G01"]["nox"][13:17], ev["G03"]["nox"][13:17], rtol=1e-12)
    assert ev["G01"]["nox"][13] > 0 and ev["G01"]["nox"][12] == 0
    assert np.all(k["units"][4]["G02"]["nox"][10] == 0) and k["units"][4]["G01"]["nox"][10] > 0
    t = table(b)
    day_t = np.array([k["total"][d]["nox"].sum() * 3600.0 / 1000.0 for d in range(DAYS)])
    assert np.allclose(day_t, t["grid:scheduled:diesels:nox"], rtol=1e-12)   # the hours add to the day's tonnes


def test_the_scheduled_file(diesel):
    b, out, _ = diesel
    t = table(b)
    rows = list(csv.DictReader(open(out / "grid_scheduled.csv")))
    assert len(rows) == DAYS and {r["plant_user"] for r in rows} == {"diesels"}
    for d, r in enumerate(rows):
        assert float(r["electricity_MWh"]) == t["heat:diesels:electricity"][d]
        assert float(r["nox_t"]) == t["grid:scheduled:diesels:nox"][d]
        assert float(r["asked_MWh"]) == t["grid:scheduled:diesels:asked"][d]


def test_without_a_schedule_nothing_changes(alone):
    b, out, _ = alone
    assert not any("scheduled" in k or k == "grid:load:users:gross" for k in b.ledger.table())
    assert not (out / "grid_scheduled.csv").exists()
    assert "scheduled" not in b.grid.summary(b.ledger)


def test_asked_beyond_the_rating_is_booked_not_made(tmp_path):
    """One 2 MW generator asked for the load shed's 6 MW: it makes 2 MW, the rest is booked not made, and only what it
    made nets at the bus."""
    p = tmp_path / "diesel.toml"
    p.write_text("units = 1\nunit_mw = 2.0\n")
    cfg = with_users(config("grid_diesel.toml"), diesels={"config": p})
    b, _, k = _capture(cfg, "grid-diesel-short", days=8)
    t = table(b)
    assert t["grid:scheduled:diesels:not_made"][7] == pytest.approx(16.0)
    assert k["made"][7, 13:17].tolist() == [2.0] * 4


def test_a_restart_carries_the_scheduled_plant():
    a, b = assert_restart_matches(config("grid_diesel.toml"), "grid-diesel", n=12, k=5)
    assert table(a)["heat:diesels:electricity"][7] > 0   # the load shed after the pause
    assert (RUNS / "grid-diesel-unbroken" / "outputs" / "grid_scheduled.csv").read_bytes() == \
        (RUNS / "grid-diesel-restarted" / "outputs" / "grid_scheduled.csv").read_bytes()


def test_the_real_emergency_diesels(tmp_path):
    """waterledger-models' EmergencyDieselBmi as the scheduled plant (3.34.0 or later): the same hours and netting, its
    every species booked, its fire pump's part on the fire pump's unit."""
    pytest.importorskip("waterledger_models.diesel")
    p = tmp_path / "emergency.toml"
    p.write_text("units = 3\nunit_kw = 2000\nfire_pump_kw = 300\n")
    cfg = with_users(config("grid_diesel.toml"),
                     diesels={"component": "waterledger_models.diesel.bmi:EmergencyDieselBmi", "config": p})
    b, _, k = _capture(cfg, "grid-diesel-real", days=8)
    want = np.zeros((8, 24))
    for (d, h), mw in GEN_HOURS.items():
        want[d, h] = mw
    assert np.allclose(k["made"], want, rtol=1e-12, atol=0)
    t = table(b)
    for sp in ("co2", "nox", "co", "pm", "so2", "voc", "ch4", "formaldehyde"):
        assert t[f"grid:scheduled:diesels:{sp}"][7] > 0
    # NOx at Tier 2 (6.4 g per brake kWh, the alternator at 0.96) and the 300 kW fire pump's 4.0, over day 4's 4 MWh
    assert t["grid:scheduled:diesels:nox"][4] == pytest.approx(4.0 / 0.96 * 6.4e-3, rel=1e-9)
    assert t["grid:scheduled:diesels:nox"][5] == pytest.approx(0.3 * 4.0e-3, rel=1e-9)
    assert np.array_equal(k["units"][7]["FP1"]["nox"], k["pump"][7])


# ---------- AERMOD on the units' stacks ----------
def _aermod_built() -> bool:
    try:
        from aermod_bmi.bmi import find_executable
        find_executable()
    except Exception:  # noqa: BLE001
        return False
    return True


needs_aermod = pytest.mark.skipif(not _aermod_built(), reason="no aermod-bmi with AERMOD built (aermod-bmi build)")


@needs_aermod
def test_aermod_emits_what_the_plant_booked_from_a_stack_a_unit():
    """Each day AERMOD's emitted equals the diesels' booked tonnes; each hour's emitted is the plant's hour."""
    b, out, k = _capture(config("grid_air_diesel.toml"), "grid-air-diesel", days=8)
    t = table(b)
    assert np.allclose(t["air:nox:emitted"], t["air:nox:booked"], rtol=1e-9)
    assert np.allclose(t["air:nox:booked"], t["grid:scheduled:diesels:nox"] * 1000.0, rtol=1e-12)
    assert t["air:nox:emitted"][7] > 0 and t["air:nox:emitted"][0] == 0
    rows = list(csv.DictReader(open(out / "aermod_hourly.csv")))
    for d in range(8):
        got = np.array([float(r["emitted_kg"]) for r in rows if int(r["day"]) == d])
        assert np.allclose(got, k["total"][d]["nox"] * 3600.0, rtol=1e-12, atol=1e-15)
    assert np.all(t["air:nox:over"] == 0)


@needs_aermod
@pytest.mark.parametrize("sources, says", [
    ({"G01": ("diesels", "G01"), "G02": ("diesels", "G02"), "G03": ("diesels", "G03"), "FP1": ("diesels", "G01")},
     "every unit has one stack"),
    ({"G01": ("diesels", "G01"), "G02": ("diesels", "G02"), "G03": ("diesels", "G03"), "FP1": ("diesels", "XX")},
     "isn't a unit"),
    ({"G01": ("diesels", 0.5), "G02": ("diesels", 0.5), "G03": ("diesels", "G03"), "FP1": ("diesels", "FP1")},
     "by unit or by share"),
])
def test_aermod_unit_mapping_refusals(sources, says):
    from basinledger.driver import Basin
    cfg = config("grid_air_diesel.toml")
    cfg = dataclasses.replace(cfg, aermod={**cfg.aermod, "sources": sources})
    with pytest.raises(ValueError, match=says):
        Basin(cfg, run="grid-air-diesel-refused", days=1).finalize()


@needs_aermod
def test_aermod_refuses_a_day_its_units_shares_are_unknown(tmp_path):
    p = tmp_path / "diesel.toml"
    p.write_text("units = 1\nunit_mw = 2.0\n")
    cfg = with_users(config("grid_air_diesel.toml"), diesels={"config": p})
    with pytest.raises(RuntimeError, match="couldn't make all its schedule asked"):
        run(cfg, "grid-air-diesel-short", days=8)

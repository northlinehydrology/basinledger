"""The AERMOD slot ([aermod], coupling/aermod.py; docs/design/aermod-slot.md): the plants' hourly emissions into
AERMOD's sources, the air balance every day, AERMOD's weather checked against the run's forcing, the fence series and
the air rule acting the next day, and the refusals at start-up.

They run the synthetic grid with air (``examples/synthetic/grid_air.toml``: the synthetic plant with air at Frankfurt
Gas, two stacks, the case air/make.py writes), which needs pypsa-bmi, aermod-bmi and its AERMOD build
(``aermod-bmi build``); without them they skip."""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import re
import shutil

import numpy as np
import pytest

from basinledger import config as C
from conftest import ROOT, RUNS

pytest.importorskip("pypsa_bmi")
pytest.importorskip("aermod_bmi")
SYNTHETIC = ROOT / "examples" / "synthetic"
DAYS = 3
P_NOM = 4229.640525       # Frankfurt Gas, as the network fixed it (test_grid.py)


def _aermod_built() -> bool:
    from aermod_bmi.bmi import find_executable
    try:
        find_executable()
    except Exception:  # noqa: BLE001
        return False
    return True


pytestmark = pytest.mark.skipif(not _aermod_built(), reason="no AERMOD with the exchange mode (aermod-bmi build)")


def config(**aermod) -> C.ExampleConfig:
    cfg = C.load(SYNTHETIC / "grid_air.toml")
    cfg.run_folder = RUNS
    if aermod:
        cfg = dataclasses.replace(cfg, aermod={**cfg.aermod, **aermod})
    return cfg


def run(cfg, name, days=DAYS):
    from basinledger.driver import Basin
    b = Basin(cfg, run=name, days=days)
    try:
        b.run()
        out = b.write_outputs()
    finally:
        b.finalize()
    return b, out


def start(cfg, name):
    """The start-up alone, for its refusals."""
    from basinledger.driver import Basin
    b = Basin(cfg, run=name, days=1)
    b.finalize()


@pytest.fixture(scope="module")
def air():
    b, out = run(config(), "aermod")
    yield b, out
    shutil.rmtree(RUNS / "aermod", ignore_errors=True)


def hourly(out):
    with open(out / "aermod_hourly.csv", newline="") as f:
        return list(csv.DictReader(f))


def table(b):
    return {k: np.asarray(v, float) for k, v in b.ledger.table().items()}


# ---------- the air balance ----------
def test_what_aermod_was_given_is_what_the_grid_booked_every_day(air):
    b, _ = air
    t = table(b)
    assert np.all(t["air:nox:booked"] > 0)
    assert np.allclose(t["air:nox:emitted"], t["air:nox:booked"], rtol=1e-9, atol=0)
    assert np.allclose(t["air:nox:booked"], t["grid:nox:gas"] * 1000.0, rtol=1e-12)   # the plant is the gas carrier


def test_the_hours_given_add_up_to_the_plants_day(air):
    b, out = air
    rows = hourly(out)
    assert len(rows) == 24 * DAYS
    by_day = np.zeros(DAYS)
    for r in rows:
        by_day[int(r["day"])] += float(r["emitted_kg"])
    assert np.allclose(by_day, table(b)["air:nox:emitted"], rtol=1e-12)
    # and each hour is the plant's own that hour: the hours aren't flat
    e = np.array([float(r["emitted_kg"]) for r in rows])
    assert e.std() > 0.01 * e.mean()


def test_deposition_is_booked_by_subbasin_and_never_more_than_was_emitted(air):
    b, _ = air
    t = table(b)
    assert np.all(t["air:nox:deposited"] > 0)
    assert np.allclose(t["air:nox:deposited"], t["air:nox:deposited:north"] + t["air:nox:deposited:south"],
                       rtol=1e-12)
    assert np.allclose(t["air:nox:leaving"], t["air:nox:emitted"] - t["air:nox:deposited"], rtol=1e-12)
    assert np.all(t["air:nox:over"] == 0)
    assert np.allclose(b.series["deposited:aermod:nox"], t["air:nox:deposited"])


def test_the_fence_series_is_each_days_highest_hour(air):
    b, out = air
    rows = hourly(out)
    peak = np.full(DAYS, -np.inf)
    for r in rows:
        d = int(r["day"])
        peak[d] = max(peak[d], float(r["fence_max_ug_m-3"]))
    assert np.allclose(b.series["conc:aermod:nox:fence"], peak, rtol=1e-12)
    assert np.all(peak > 0)


@pytest.fixture(scope="module")
def stepped():
    """A day stepped by the slot, with every hour's emission rates and concentrations AERMOD was given and gave."""
    from aermod_bmi import AermodBmi
    given, conc = [], []
    mp = pytest.MonkeyPatch()
    set_value, get_value = AermodBmi.set_value, AermodBmi.get_value

    def record_set(self, name, src):
        if name == "source_pollutant__emission_rate":
            given.append(dict(zip(self.source_names, np.array(src, float))))
        return set_value(self, name, src)

    def record_get(self, name, dest):
        out = get_value(self, name, dest)
        if name == "atmosphere_air_pollutant__mass_concentration:ALL":
            conc.append(np.array(out, float))
        return out

    mp.setattr(AermodBmi, "set_value", record_set)
    mp.setattr(AermodBmi, "get_value", record_get)
    try:
        b, _ = run(config(), "aermod-stepped", days=1)
    finally:
        mp.undo()
    yield b, given, np.array(conc)
    shutil.rmtree(RUNS / "aermod-stepped", ignore_errors=True)


def test_each_stack_gets_its_share_of_the_plants_hour(stepped):
    b, given, _ = stepped
    hours = b.grid.hourly_emission["plant"]["nox"] * 1000.0   # g s-1
    assert len(given) == 24
    assert np.allclose([g["STK1"] for g in given], 0.6 * hours, rtol=1e-12)
    assert np.allclose([g["STK2"] for g in given], 0.4 * hours, rtol=1e-12)


def test_aermod_stepped_gives_what_aermod_alone_gives_on_the_same_hourly_emissions(stepped, tmp_path):
    """The same 24 hours from AERMOD run alone on the input with an hourly emissions file (SO HOUREMIS) of the rates
    the slot gave, every receptor's hourly concentration from its POSTFILE."""
    import subprocess
    from aermod_bmi.bmi import find_executable
    _, given, conc = stepped
    case = tmp_path / "case"
    shutil.copytree(SYNTHETIC / "air", case, ignore=shutil.ignore_patterns("*.py", "*.csv"))
    hours = 24 * 16
    with open(case / "hourly.txt", "w") as f:
        for k in range(hours):
            t = dt.datetime(2010, 1, 1) + dt.timedelta(hours=k)
            for s in ("STK1", "STK2"):
                q = float(given[k][s]) if k < len(given) else 0.0
                f.write(f"SO HOUREMIS {t.year % 100:02d} {t.month:2d} {t.day:2d} {t.hour + 1:2d} {s} {q:.9e} 400.0 "
                        "20.0\n")
    text = (case / "nox.inp").read_text()
    text = text.replace("   SRCGROUP  ALL", "   HOUREMIS  hourly.txt  STK1  STK2\n   SRCGROUP  ALL")
    text = text.replace("OU FINISHED", "   POSTFILE  1  ALL  PLOT  post.txt\nOU FINISHED")
    (case / "nox.inp").write_text(text)
    r = subprocess.run([str(find_executable()), "nox.inp", "nox.out"], cwd=case, capture_output=True, check=False)
    out = (case / "nox.out").read_text(errors="replace")
    errors = re.findall(r"^ \w\w E\d\d\d .*$", out, re.M)               # AERMOD exits 0 after a fatal error
    assert r.returncode == 0 and not errors, errors or out[-2000:]
    alone = {}
    with open(case / "post.txt") as post:
        lines = [ln.split() for ln in post if not ln.startswith("*")]
    for f in lines:
        # x, y, concentration, dry and wet deposition, ..., averaging time, group, YYMMDDHH: each hour's receptors
        alone.setdefault(int(f[10]), []).append(float(f[2]))
    first = sorted(alone)[:24]
    a = np.array([alone[h] for h in first])
    assert a.shape == conc.shape
    assert np.allclose(conc, a, rtol=1e-4, atol=1e-5)    # the POSTFILE's own precision
    assert a.max() > 1.0


# ---------- the air rule ----------
def test_the_air_rule_caps_the_plant_the_day_after_the_fence_was_over(air):
    b0, _ = air
    peak = np.asarray(b0.series["conc:aermod:nox:fence"])
    above = float(peak[0]) * 0.999   # the first day is over: the rule acts on day 1
    cfg = dataclasses.replace(config(), rules=[{"name": "fence", "kind": "air_quality", "plant": "plant",
                                                "species": "nox", "above": above, "cap": 0.05}])
    b, _ = run(cfg, "aermod-rule")
    try:
        t = table(b)
        fence = np.asarray(b.series["conc:aermod:nox:fence"])
        active = t["rule:fence:active"]
        # it reads yesterday's fence: never on the first day, then each day after one over the threshold (and the
        # cap brings the fence down, so it lets go again: the feedback)
        assert active[0] == 0.0 and active[1] == 1.0
        assert list(active[1:]) == [1.0 if c > above else 0.0 for c in fence[:-1]]
        disp = np.array([np.max(x) for x in b.grid.dispatch["plant"]])
        assert disp[0] > 0.05 * P_NOM            # the first day isn't held
        held = active == 1.0
        assert np.all(disp[held] <= 0.05 * P_NOM * (1 + 1e-9))
        assert np.all(t["air:nox:emitted"][held] < t["air:nox:emitted"][0])
        assert fence[1] < fence[0]
    finally:
        shutil.rmtree(RUNS / "aermod-rule", ignore_errors=True)


# ---------- refusals ----------
def _forcing_copy(tmp_path, change):
    src = SYNTHETIC / "weather" / "campus.csv"
    with open(src, newline="") as f:
        rows = list(csv.reader(f))
    change(rows)
    p = tmp_path / "campus.csv"
    with open(p, "w", newline="") as f:
        csv.writer(f).writerows(rows)
    return p


def _check(forcing, start=dt.date(2010, 1, 1), days=DAYS):
    from aermod_bmi.aermet import read_sfc
    from basinledger.coupling.aermod import check_weather
    from basinledger.forcing import Hourly
    check_weather(read_sfc(SYNTHETIC / "air" / "campus.sfc"), start, days, Hourly(forcing), "campus")


def test_aermods_weather_is_the_runs_forcing():
    _check(SYNTHETIC / "weather" / "campus.csv", days=16)     # every hour of the surface file


@pytest.mark.parametrize("column, by, match", [
    (2, 0.5, r"temperature isn't the forcing's \(campus\): day 1 hour 6, "),
    (1, 0.1, r"precipitation isn't the forcing's \(campus\): day 1 hour 6, "),
])
def test_aermods_weather_must_be_the_runs_forcing(tmp_path, column, by, match):
    def change(rows):     # day 1, hour 6 (row 0 is the header; hour h of day d, from 1, is row 24 d + h)
        r = rows[24 + 6]
        r[column] = f"{float(r[column]) + by:.4f}"
    with pytest.raises(ValueError, match=match):
        _check(_forcing_copy(tmp_path, change))


def test_aermods_weather_must_start_on_the_runs_first_hour():
    with pytest.raises(ValueError, match="the surface file starts 2010-01-01 hour 1; the run's first hour is "
                                         "2010-01-02 hour 1"):
        _check(SYNTHETIC / "weather" / "campus.csv", start=dt.date(2010, 1, 2))
    with pytest.raises(ValueError, match="the run's 17 days need 408"):
        _check(SYNTHETIC / "weather" / "campus.csv", days=17)


@pytest.mark.parametrize("sources, match", [
    ({"STK1": ("plant", 1.0)}, r"sources \['STK2'\] aren't mapped"),
    ({"STK1": ("plant", 0.6), "STK2": ("plant", 0.3)}, "shares sum to"),
    ({"STK1": ("plant", 0.6), "STK2": ("plant", 0.4), "STK9": ("plant", 0.0)}, r"sources \['STK9'\] aren't AERMOD's"),
    ({"STK1": ("campus", 1.0), "STK2": ("plant", 1.0)}, "'campus' isn't a plant user"),
])
def test_every_source_is_mapped_and_every_plant_emits_whole(sources, match):
    with pytest.raises(ValueError, match=match):
        start(config(sources=sources), "aermod-refused")


def test_a_plant_reporting_the_species_must_have_a_source(tmp_path):
    cfg = config()
    users = [dataclasses.replace(u, component="basinledger.testing:SyntheticPlant") if u.name == "plant" else u
             for u in cfg.users]
    with pytest.raises(ValueError, match="no plant user in \\[grid\\] reports it"):
        start(dataclasses.replace(cfg, users=users), "aermod-refused")


def test_the_air_rule_needs_aermods_species():
    cfg = dataclasses.replace(config(), rules=[{"name": "fence", "kind": "air_quality", "plant": "plant",
                                                "species": "so2", "above": 100.0}])
    with pytest.raises(KeyError, match="carries 'nox', not 'so2'"):
        start(cfg, "aermod-refused")


def test_saving_a_run_with_aermod_is_refused(air):
    b, _ = air
    with pytest.raises(NotImplementedError, match=r"\[aermod\] isn't built"):
        b.save(RUNS / "aermod-saved")


@pytest.mark.parametrize("old, new, match", [
    ('STK2 = {user = "plant", share = 0.4}', 'STK2 = {user = "plant", share = 1.5}', "takes a plant user"),
    ('forcing = "forcing:campus"', 'forcing = "forcing:elsewhere"', r"forcing is the \[forcing\] place"),
    ('species = "nox"', 'species = "nox"\npollutants = ["nox"]', "unknown settings"),
])
def test_the_config_is_checked(tmp_path, old, new, match):
    text = (SYNTHETIC / "grid_air.toml").read_text()
    assert text.count(old) == 1
    p = SYNTHETIC / f"_aermod_config_{tmp_path.name}.toml"   # beside the example: its paths are relative to it
    p.write_text(text.replace(old, new))
    try:
        with pytest.raises(ValueError, match=match):
            C.load(p)
    finally:
        p.unlink()


def teardown_module():
    shutil.rmtree(RUNS / "aermod-refused", ignore_errors=True)

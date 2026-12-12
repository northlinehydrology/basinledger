"""The HEC slots: HEC-HMS through hechms-bmi and HEC-RAS through hecras-bmi (docs/design/hec-slots.md).

The config's refusals run anywhere. The runs need HEC-HMS ($HECHMS_HOME, default /Applications/HEC-HMS-4.14.app),
HEC-RAS's Linux engine ($HECRAS_ENGINE, default ~/repos/hecras-bmi/work/engines/7.0.1) with Docker off Linux x86-64,
and HEC's samples staged by examples/hec/build.py; without them they skip. HEC-HMS takes about 100 s to start, so each
example runs once (a module fixture) and is slow.

What they hold: every day's pairs close (the run stops otherwise); the rain written into HEC-HMS's gage is the rain its
subbasin takes, to the byte; a diversion gives a user what it asks while its inflow lasts, and a source puts in what a
user returns; each junction's outflow is its inflow; HEC-HMS's outlet goes to HEC-RAS whole, less HEC-RAS's eight
characters' rounding, within its bound; HEC-RAS's outflow reaches its route.
"""

from __future__ import annotations

import dataclasses
import os
import shutil
import warnings
from pathlib import Path

import numpy as np
import pytest

from basinledger import config as C
from conftest import ROOT, RUNS

EX = ROOT / "examples" / "hec"
HMS_HOME = Path(os.environ.get("HECHMS_HOME", "/Applications/HEC-HMS-4.14.app"))
RAS_ENGINE = Path(os.environ.get("HECRAS_ENGINE", Path.home() / "repos/hecras-bmi/work/engines/7.0.1"))
STAGED = C.cache_dir() / "hec"


def _write(tmp_path: Path, text: str) -> Path:
    shutil.copy(EX / "user.toml", tmp_path / "user.toml")
    (tmp_path / "weather").mkdir(exist_ok=True)
    shutil.copy(EX / "weather" / "tifton.csv", tmp_path / "weather" / "tifton.csv")
    p = tmp_path / "basin.toml"
    p.write_text(text)
    return p


BASE = """name = "hec-test"
[run]
folder = "runs"
start = 1998-09-03
days = 3

[forcing]
tifton = "weather/tifton.csv"

[hechms]
project = "hms/tifton.hms"
run = "1970 simulation"
hms = "/nowhere/HEC-HMS"
rain = {"Gage 38" = "forcing:tifton"}
outlets = {"Station I" = "outfall:creek"}
"""


# ---------- the config, anywhere ----------
def test_config_reads_both_slots(tmp_path):
    cfg = C.load(_write(tmp_path, BASE + """
[hecras]
plan = "ras/model.p01.tmp.hdf"
engine = "/nowhere/ras"
boundaries = {butte = "River: Butte Cr.  Reach: Butte Cr.  RS: 0.4"}
outlets = {"Fall River/Lower Reach/9.3" = "outfall:fall"}
"""))
    assert cfg.hechms["run"] == "1970 simulation" and cfg.hechms["outlets"] == {"Station I": "outfall:creek"}
    assert cfg.hecras["boundaries"]["butte"].startswith("River: Butte")
    assert cfg.surface is None and cfg.models == ["hechms", "hecras"]


@pytest.mark.parametrize("extra, match", [
    ('[swatplus]\nproject = "x"\n', "take the surface model's place"),
    ('[modflow6]\nworkspace = "x"\n', "isn't built yet"),
])
def test_one_owner(tmp_path, extra, match):
    with pytest.raises(ValueError, match=match):
        C.load(_write(tmp_path, BASE + extra))


@pytest.mark.parametrize("change, match", [
    (('outlets = {"Station I" = "outfall:creek"}', 'outlets = {"Station I" = "hms:In"}'), "routed twice"),
    (('outlets = {"Station I" = "outfall:creek"}', 'outlets = {"Station I" = "well:w"}'), "goes to a ras:"),
    (('"forcing:tifton"', '"forcing:nowhere"'), "isn't a \\[forcing\\] place"),
    (('"forcing:tifton"', '"swatplus"'), "to a \\[forcing\\] place"),
])
def test_refusals(tmp_path, change, match):
    with pytest.raises(ValueError, match=match):
        C.load(_write(tmp_path, BASE.replace(*change)))


def test_temperature_gages_come_from_the_forcing(tmp_path):
    cfg = C.load(_write(tmp_path, BASE + 'temperature = {"Thermo" = "forcing:tifton"}\n'))
    assert cfg.hechms["temperature"] == {"Thermo": "forcing:tifton"}
    with pytest.raises(ValueError, match=r"temperature: gage 'Thermo' takes 'forcing:nowhere'"):
        C.load(_write(tmp_path, BASE + 'temperature = {"Thermo" = "forcing:nowhere"}\n'))


# ---------- the met model and the snowpack, read from HEC-HMS's files ----------
MET = """Meteorology: M
     Unit System: English
     Precipitation Method: Specified Average
     Air Temperature Method: {air}
     Atmospheric Pressure Method: None
     Dew Point Method: None
     Wind Speed Method: None
     Shortwave Radiation Method: {shortwave}
     Longwave Radiation Method: None
     Snowmelt Method: None
     Evapotranspiration Method: {et}
End:

Subbasin: A
     Gage: Rain A
     Begin Air Temperature: Gage
     Temperature Gage Name: Thermo
     End Air Temperature:
End:
"""


def _met(tmp_path, air="Gage", et="Hamon", shortwave="None"):
    p = tmp_path / "m.met"
    p.write_text(MET.format(air=air, et=et, shortwave=shortwave))
    return p


def test_met_model_gages(tmp_path):
    pytest.importorskip("hechms_bmi")
    from basinledger.coupling.hechms import read_met
    m = read_met(_met(tmp_path))
    assert m.rain == {"A": ["Rain A"]} and m.temperature == {"A": "Thermo"} and m.et == "Hamon"
    assert read_met(_met(tmp_path, air="None", et="Monthly Evaporation")).temperature == {}


@pytest.mark.parametrize("kw, match", [
    ({"et": "Specified ET"}, "an ET gage or radiation isn't in the forcing"),
    ({"et": "Priestley Taylor"}, "an ET gage or radiation isn't in the forcing"),
    ({"air": "None"}, "Hamon takes the run's temperature through a gage"),
    ({"air": "Gridded"}, "air temperature method is 'Gridded'"),
    ({"shortwave": "Gage"}, "shortwave radiation method is 'Gage'"),
])
def test_met_model_refusals(tmp_path, kw, match):
    pytest.importorskip("hechms_bmi")
    from basinledger.coupling.hechms import read_met
    with pytest.raises(ValueError, match=match):
        read_met(_met(tmp_path, **kw))


def test_start_pack_from_the_bands():
    """A subbasin's snowpack at the start: each band's water equivalent and liquid water, by its share."""
    from basinledger.coupling.hechms import _start_pack
    body = """     Begin Snow: Temperature Index
     Elevation Band: Band 1
     Percent of Subbasin: 60
     Snow Water Equivalent: 1.0
     Liquid Water Content: 0.5
     End Elevation Band:
     Elevation Band: Band 2
     Percent of Subbasin: 40
     Snow Water Equivalent: 2.0
     Liquid Water Content: 0
     End Elevation Band:
     End Snow:""".splitlines()
    assert _start_pack(body, 0.0254) == pytest.approx((0.6 * 1.5 + 0.4 * 2.0) * 0.0254, rel=1e-15)
    assert _start_pack(["     Surface: Simple"], 0.0254) is None
    with pytest.raises(ValueError, match="temperature-index snow is the one"):
        _start_pack(["     Begin Snow: Gridded Temperature Index", "     End Snow:"], 0.0254)


def test_forcing_temperature_ends_on_the_hour_after(tmp_path):
    """The run's hours' starts and the run's end: the forcing's hour after, or its last hour held."""
    import datetime as dt
    from basinledger.coupling.hechms import forcing_temperature
    from basinledger.forcing import Hourly
    rows = ["time,temperature"] + [f"2000-01-01T{h:02d}:00,{h}" for h in range(24)]
    (tmp_path / "a.csv").write_text("\n".join(rows + ["2000-01-02T00:00,99"]) + "\n")
    (tmp_path / "b.csv").write_text("\n".join(rows) + "\n")
    a = forcing_temperature(Hourly(tmp_path / "a.csv"), dt.date(2000, 1, 1), 1)
    b = forcing_temperature(Hourly(tmp_path / "b.csv"), dt.date(2000, 1, 1), 1)
    assert a.size == b.size == 25
    assert a[-1] == 99 and b[-1] == 23 and np.array_equal(a[:24], np.arange(24))


def test_ras_outflow_goes_somewhere(tmp_path):
    with pytest.raises(ValueError, match="nothing leaves silently"):
        C.load(_write(tmp_path, BASE + '[hecras]\nplan = "p.tmp.hdf"\nengine = "/e"\n'))


# ---------- water temperature through HEC-RAS (docs/design/hec-slots.md) ----------
RAS_T = BASE + '''[hecras]
plan = "p.tmp.hdf"
engine = "/e"
boundaries = {up = "River: A  Reach: B  RS: 9"}
outlets = {"A/B/1" = "outfall:river"}
'''


@pytest.mark.parametrize("extra, match", [
    ('[hecras.temperature]\nmet = {M = "tifton"}\n', "maps each met dataset"),
    ('[hecras.temperature]\nmet = {M = "forcing:elsewhere"}\n', "isn't a \\[forcing\\] place"),
    ('[hecras.temperature]\nmet = {M = "forcing:tifton"}\nshade = {M = 1.0}\n', "share of shortwave"),
    ('[hecras.temperature]\nmet = {M = "forcing:tifton"}\nstep = 7\n', "dividing a day"),
    ('[hecras.temperature]\nmet = {M = "forcing:tifton"}\nsun = 1\n', "unknown settings"),
])
def test_ras_temperature_refusals(tmp_path, extra, match):
    with pytest.raises(ValueError, match=match):
        C.load(_write(tmp_path, RAS_T + extra))


def test_ras_temperature_config(tmp_path):
    c = C.load(_write(tmp_path, RAS_T + '[hecras.temperature]\nmet = {M = "forcing:tifton"}\nshade = {M = 0.4}\n'
                      'step = 60\nrunner = "parallels"\n'))
    t = c.hecras["temperature"]
    assert t["met"] == {"M": "forcing:tifton"} and t["shade"] == {"M": 0.4} and t["step"] == 60
    assert t["runner"] == "parallels" and t["vm"] == "Windows 11" and t["bc"] is None
    assert C.load(_write(tmp_path, RAS_T)).hecras["temperature"] is None


def test_return_temperature_to_ras(tmp_path):
    """A user's stated return temperature reaches a stream through a HEC-RAS boundary; not through HEC-HMS."""
    user = '''
[[users]]
name = "plant"
component = "basinledger.testing:SyntheticUser"
config = "user.toml"
withdrawal = "offsite:ground"
return = "{r}"
return_temperature = 11.0
'''
    c = C.load(_write(tmp_path, RAS_T + user.format(r="ras:up")))
    assert c.users[0].return_temperature == [11.0] * 12
    with pytest.raises(ValueError, match="HEC-RAS boundary"):
        C.load(_write(tmp_path, RAS_T + user.format(r="hms:In")))


def test_forcing_energy_columns(tmp_path):
    """The energy budget's columns are read in their units, and a value outside them is refused."""
    from basinledger.forcing import Hourly
    head = "time,temperature,humidity,shortwave,cloud,wind,pressure\n"
    (tmp_path / "a.csv").write_text(head + "2000-01-01T00:00,10,50,300,0.5,2,101325\n")
    h = Hourly(tmp_path / "a.csv")
    assert h.columns["pressure"][0] == 101325 and h.columns["cloud"][0] == 0.5
    for bad in ("300,1.5,2,101325", "300,0.5,2,1013", "-1,0.5,2,101325", "300,0.5,-2,101325"):
        (tmp_path / "b.csv").write_text(head + "2000-01-01T00:00,10,50," + bad + "\n")
        with pytest.raises(ValueError, match="runs"):
            Hourly(tmp_path / "b.csv")


def test_met_values_units(tmp_path):
    """The .bc's met from the forcing: hourly from the first midnight to the hour after the last, humidity as vapour
    pressure in mb (e = RH es(T)), shortwave less the shade, pressure in mb; the last hour held past the forcing."""
    import datetime as dt
    from basinledger.coupling.hecras import met_values
    from basinledger.forcing import Hourly, saturation_vapor_pressure
    rows = ["time,temperature,humidity,shortwave,cloud,wind,pressure"]
    rows += [f"2000-01-01T{h:02d}:00,{h},80,{100 * h},0.25,3,100000" for h in range(24)]
    rows += ["2000-01-02T00:00,24,80,2400,0.25,3,100000"]   # the run's end, which the last step reaches
    (tmp_path / "a.csv").write_text("\n".join(rows) + "\n")
    m = met_values(Hourly(tmp_path / "a.csv"), dt.date(2000, 1, 1), 1, 0.4)
    assert all(v.size == 26 for v in m.values())
    assert np.array_equal(m["Air Temperature"][:25], np.arange(25.0)) and m["Air Temperature"][25] == 24
    assert np.allclose(m["Humidity"][:24], 0.8 * saturation_vapor_pressure(np.arange(24.0)) / 100, rtol=1e-15)
    assert np.allclose(m["Short Wave"][:24], 60.0 * np.arange(24), rtol=1e-15)
    assert np.all(m["Barometric Pressure"] == 1000.0) and np.all(m["Cloudiness"] == 0.25)
    (tmp_path / "b.csv").write_text("\n".join(rows[:-1]) + "\n")
    with pytest.raises(ValueError, match="needs every hour"):
        met_values(Hourly(tmp_path / "b.csv"), dt.date(2000, 1, 1), 1, 0.0)


def test_daily_means_exact():
    """A .bc series' daily mean is its exact time mean: linear between points, held beyond them."""
    from basinledger.coupling.hecras import daily_means
    pairs = [(0.0, 10.0), (0.5, 20.0), (1.25, 10.0), (1.5, 10.0)]
    at1 = 20 - 10 * 0.5 / 0.75   # the value at the first day's end
    want = [15 * 0.5 + (20 + at1) / 2 * 0.5, (at1 + 10) / 2 * 0.25 + 10 * 0.75, 10.0]
    assert np.allclose(daily_means(pairs, 3), want, rtol=1e-14)


def test_temperature_boundary_names():
    from basinledger.coupling.hecras import _temperature_id
    assert _temperature_id("River: Saline River  Reach: Campus-Maple  RS: 18247 to 18097") == \
        "Saline River/Campus-Maple/18247 - 18097"
    assert _temperature_id("River: A  Reach: B  RS: 9") == "A/B/9"


def test_rounding_bound_in_cfs():
    """HEC-RAS's .b## holds cfs in eight characters: 681 gpm (0.0429644 m3/s, 1.517274 cfs) is written .042964 if
    set in m3/s, and the bound is what the field drops, with single precision's 2e-6."""
    from basinledger.coupling.hecras import CFS, DAY, ROUNDING, rounding_bound
    q = 681 * 0.003785411784 / 60
    assert rounding_bound(q, 1.0) == pytest.approx((abs(0.042964 - q) + ROUNDING * q) * DAY, rel=1e-9)
    assert rounding_bound(q, CFS) == pytest.approx((abs(1.517274 * CFS - q) + ROUNDING * q) * DAY, rel=1e-6)
    assert rounding_bound(1.0, 1.0) == pytest.approx(ROUNDING * DAY, rel=1e-12)


def test_b_correction():
    """hecras-bmi below 0.5 sets and reads an SI plan's .b## flows as if in m3/s; HEC-RAS holds them in cfs. A 2D
    boundary line's series is in the plan HDF, in the plan's units."""
    from types import SimpleNamespace as N
    from basinledger.coupling.hecras import CFS, b_correction
    pytest.importorskip("hecras_bmi")
    from importlib.metadata import version
    bnd = {"flow": [N(b_header="Lateral Inflow - River: A"), N(b_header=None)]}
    si, us = N(units=N(flow=1.0), _bnd=bnd), N(units=N(flow=CFS), _bnd=bnd)
    assert np.array_equal(b_correction(us), [1.0, 1.0])
    old = tuple(int(x) for x in version("hecras-bmi").split(".")[:2]) < (0, 5)
    assert np.array_equal(b_correction(si), [CFS, 1.0] if old else [1.0, 1.0])
    assert b_correction(N(units=N(flow=1.0), _bnd={})).size == 0


# ---------- the runs ----------
def _need_hms():
    if not HMS_HOME.exists():
        pytest.skip(f"no HEC-HMS at {HMS_HOME} (set HECHMS_HOME)")
    if not (STAGED / "tifton_user" / "tifton.hms").exists():
        pytest.skip(f"HEC's samples aren't staged in {STAGED}: uv run python examples/hec/build.py")


def _need_ras():
    if not RAS_ENGINE.exists():
        pytest.skip(f"no HEC-RAS Linux engine at {RAS_ENGINE} (set HECRAS_ENGINE)")
    if shutil.which("docker") is None:
        pytest.skip("HEC-RAS's Linux engine runs through Docker here, and there is no docker")
    if not (STAGED / "ras" / "groundwater").exists():
        pytest.skip(f"HEC's samples aren't staged in {STAGED}: uv run python examples/hec/build.py")


def _run(path: Path, name: str):
    from basinledger.driver import Basin
    os.environ.setdefault("HECHMS_HOME", str(HMS_HOME))
    os.environ.setdefault("HECRAS_ENGINE", str(RAS_ENGINE))
    cfg = C.load(path)
    cfg.run_folder = RUNS
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name)
    try:
        b.run()
    finally:
        b.finalize()
    return b


@pytest.fixture(scope="module")
def hms_alone():
    pytest.importorskip("hechms_bmi")
    _need_hms()
    return _run(EX / "hms_alone.toml", "hec-hms-alone")


@pytest.fixture(scope="module")
def hms_snow():
    pytest.importorskip("hechms_bmi")
    _need_hms()
    if not (STAGED / "tifton_snow" / "tifton.hms").exists():
        pytest.skip(f"HEC's samples aren't staged in {STAGED}: uv run python examples/hec/build.py")
    return _run(EX / "hms_snow.toml", "hec-hms-snow")


@pytest.fixture(scope="module")
def hms_ras():
    pytest.importorskip("hechms_bmi")
    pytest.importorskip("hecras_bmi")
    _need_hms()
    _need_ras()
    return _run(EX / "hms_ras.toml", "hec-hms-ras")


def _t(b, k):
    return np.asarray(b.ledger.table()[k], float)


@pytest.mark.slow
def test_hms_rain_is_the_forcing(hms_alone):
    """The place's hourly rain, written into the gage, is what the subbasin took each day, to the byte."""
    from basinledger.forcing import Hourly
    b = hms_alone
    set_, taken = _t(b, "hms:rain:74006:set"), _t(b, "hms:rain:74006:taken")
    assert np.array_equal(set_, taken)
    mm = Hourly(EX / "weather" / "tifton.csv").hours("precipitation", b.start, b.days).sum(axis=1)
    assert np.allclose(taken, mm / 1000.0 * b.hms.area[0], rtol=1e-12)
    assert taken[0] > 0 and taken[1] == 0


@pytest.mark.slow
def test_hms_routes_deliver(hms_alone):
    """The diversion gives the user what it asks; the source puts in the user's return, held a day."""
    b = hms_alone
    asked, got = _t(b, "route:hms:Dv:requested"), _t(b, "route:hms:Dv:delivered")
    assert asked.min() > 0
    assert np.allclose(asked, got, rtol=1e-9)
    assert np.allclose(got, _t(b, "user:plant:withdrawal"), rtol=1e-12)
    put = _t(b, "route:hms:In:delivered")
    assert np.allclose(put, _t(b, "route:hms:In:requested"), rtol=1e-9)
    assert np.allclose(put[1:], _t(b, "user:plant:return")[:-1], rtol=1e-12)  # the return held overnight
    assert np.all(_t(b, "hms:junctions:residual") == 0)


@pytest.mark.slow
def test_hms_outlet_leaves_by_its_route(hms_alone):
    b = hms_alone
    out = _t(b, "hms:outlet:Station I")
    assert np.array_equal(out, _t(b, "route:outfall:creek:delivered"))
    assert out.min() > 0
    assert len(b.series["flow:hms:Station I"]) == b.days


@pytest.mark.slow
def test_hms_air_temperature_is_the_forcing(hms_snow):
    """The place's hourly temperature, written into the gage, is what the subbasin's day averages: each hour the mean
    of the stamps at its ends."""
    from basinledger.forcing import Hourly
    b = hms_snow
    t = Hourly(EX / "weather" / "tifton_winter.csv").columns["temperature"][:24 * b.days + 1]
    hours = (t[:-1] + t[1:]) / 2
    want = hours.reshape(b.days, 24).mean(axis=1)
    assert np.allclose(b.series["air:hms:74006"], want, rtol=0, atol=1e-9)


@pytest.mark.slow
def test_hms_snowpack_closes(hms_snow):
    """The pack builds on the cold days and melts in the thaw; every day its change is what fell onto it less the
    liquid water it let go, from the bands' water at the start."""
    b = hms_snow
    change, net = _t(b, "hms:snow:74006:change"), _t(b, "hms:snow:74006:in_less_out")
    assert np.allclose(change, net, rtol=1e-9, atol=1e-6)
    pack = np.asarray(b.series["snow:hms:74006"])
    assert pack[1] > pack[0] > b.hms.elements["74006"].snow > 0   # snowfall on the first two days
    assert pack[4] == 0 and change[3] < 0                         # gone in the thaw
    assert np.allclose(np.cumsum(change), (pack - b.hms.elements["74006"].snow) * b.hms.area[0], rtol=1e-9)


@pytest.mark.slow
def test_hms_snow_refused_without_its_temperature(tmp_path):
    """A met model that reads a temperature gage needs it from the run's forcing."""
    pytest.importorskip("hechms_bmi")
    _need_hms()
    if not (STAGED / "tifton_snow" / "tifton.hms").exists():
        pytest.skip(f"HEC's samples aren't staged in {STAGED}: uv run python examples/hec/build.py")
    from basinledger.driver import Basin
    os.environ.setdefault("HECHMS_HOME", str(HMS_HOME))
    text = (EX / "hms_snow.toml").read_text().replace('temperature = {"Thermo" = "forcing:tifton"}\n', "")
    shutil.copytree(EX / "weather", tmp_path / "weather")
    p = tmp_path / "hms_snow.toml"
    p.write_text(text)
    cfg = C.load(p)
    cfg.run_folder = tmp_path / "runs"
    with pytest.raises(ValueError, match=r"temperature gives gages \[\]; the met model's subbasins read \['Thermo'\]"):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            Basin(cfg, run="refused")


@pytest.mark.slow
def test_hms_into_ras(hms_ras):
    """HMS's outlet and the user's return reach Butte Creek whole, less HEC-RAS's rounding, within its bound."""
    b = hms_ras
    want = _t(b, "route:ras:butte:requested")
    assert np.allclose(want, _t(b, "hms:outlet:Station I") + np.r_[0.0, _t(b, "user:plant:return")[:-1]], rtol=1e-12)
    got, rnd = _t(b, "route:ras:butte:delivered"), _t(b, "route:ras:butte:rounding")
    assert np.allclose(want, got + rnd, rtol=0, atol=1e-9)
    assert np.all(np.abs(rnd) <= 2e-6 * want + 1e-3)
    assert np.all(_t(b, "route:ras:butte:rounding_excess") == 0)
    assert np.array_equal(_t(b, "ras:outlet:Fall River/Lower Reach/9.3"), _t(b, "route:outfall:fall:delivered"))
    own = _t(b, "ras:boundary:River: Fall River  Reach: Upper Reach  RS: 10.4:own")
    assert np.allclose(_t(b, "ras:inflow"), got + own, rtol=1e-12)


@pytest.mark.slow
def test_hms_upstream_of_a_new_link_unchanged(hms_alone, hms_ras):
    """Adding HEC-RAS downstream changes nothing in HEC-HMS on the day before the user's return moved there."""
    a, b = hms_alone, hms_ras
    for k in ("hms:outlet:Station I", "hms:rain:74006:taken", "route:hms:Dv:delivered"):
        assert _t(a, k)[0] == _t(b, k)[0]


def test_route_needs_its_slot(tmp_path):
    """A user's route into HEC-RAS in a run without [hecras] is refused, by name."""
    from basinledger.routes import Router
    from basinledger.ledger import Ledger
    rt = Router(None, None, {}, Ledger())
    with pytest.raises(ValueError, match=r"needs a \[hecras\]"):
        rt.check("ras:butte")
    rt.hec = {"ras"}
    rt.check("ras:butte")  # its boundary is checked once the slot exists
    assert dataclasses.is_dataclass(C.ExampleConfig)


# ---------- water temperature: the Saline-Raisin study's HEC-RAS model (examples/hec/saline) ----------
SALINE = STAGED / "saline" / "p01"


def _need_saline():
    pytest.importorskip("hecras_bmi")
    if not RAS_ENGINE.exists():
        pytest.skip(f"no HEC-RAS Linux engine at {RAS_ENGINE} (set HECRAS_ENGINE)")
    if shutil.which("docker") is None or shutil.which("prlctl") is None:
        pytest.skip("HEC-RAS's water temperature runs RasUnsteady through Docker and RasWaterQuality.exe in a "
                    "Parallels VM here, and one of them is missing")
    if not (SALINE / "Saline.p01.tmp.hdf").exists():
        pytest.skip(f"the Saline plan isn't staged in {SALINE}: uv run python examples/hec/saline/build.py")


def _run_days(path: Path, name: str, days: int | None = None):
    from basinledger.driver import Basin
    os.environ.setdefault("HECRAS_ENGINE", str(RAS_ENGINE))
    cfg = C.load(path)
    cfg.run_folder = RUNS
    if days is not None:
        cfg.days = days
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name)
    try:
        b.run()
        b.write_outputs()
    finally:
        b.finalize()
    return b


@pytest.fixture(scope="module")
def saline():
    _need_saline()
    return _run_days(EX / "saline_baseline.toml", "saline-baseline")


@pytest.mark.slow
def test_saline_reproduces_the_unbroken_run(saline):
    """The study's baseline through Basin Ledger (99 daily windows, the weather written from the run's forcing) against
    hecras-bmi's own unbroken run of the same plan and .bc##: every cell's hourly temperature within the wrapper's
    daily-window tolerance (the study's check: 0.0068 C at most), and the end state too."""
    import pandas as pd
    from hecras_bmi import HecRasBmi
    b = saline
    sub = pd.read_csv(b.folder / "hecras_temperature_subdaily.csv", index_col=0)
    run = b.folder / "unbroken"
    toml = run / "bmi.toml"
    run.mkdir(exist_ok=True)
    toml.write_text(f'plan = "{SALINE / "Saline.p01.tmp.hdf"}"\nengine = "{RAS_ENGINE}"\nrunner = "auto"\n'
                    f'run_dir = "{run / "run"}"\ntime_step = {b.days * 86400}\nthreads = 1\n\n[water_quality]\n'
                    f'bc = "{b.ras.bc_path}"\nstep = 60\nrunner = "parallels"\nvm = "Windows 11"\n')
    m = HecRasBmi()
    m.initialize(str(toml))
    try:
        m.update()
        times, values = m.wq_series()
        end = np.asarray(m.get_value_ptr("channel_water__temperature"), float).copy()
        cells = m.object_ids(m.get_var_grid("channel_water__temperature"))
    finally:
        m.finalize()
    assert list(sub.columns) == cells and len(sub) == len(times) == 24 * b.days
    d = np.abs(sub.to_numpy() - values)
    print(f"hourly: max {d.max():.5f} C, mean {d.mean():.6f} C")
    assert d.max() <= 0.007 and d.mean() <= 1e-3
    state = pd.read_csv(b.folder / "hecras_temperature.csv", index_col=0).to_numpy()[-1]
    assert np.max(np.abs(state - end)) <= 0.007


@pytest.mark.slow
def test_saline_heat_books(saline):
    """No routes: every boundary's own heat in, the outlet's heat out onto its route at the day's mean temperature
    above it, the difference RAS's remainder; the outlet's series is that temperature."""
    b = saline
    heat_in, out, rem = _t(b, "ras:heat:in"), _t(b, "ras:heat:out"), _t(b, "ras:heat:remainder")
    assert np.allclose(heat_in, out + rem, rtol=1e-12)
    x = "Saline River/Campus-Maple/97"
    assert np.array_equal(out, _t(b, f"ras:outlet:{x}:heat"))
    assert np.array_equal(_t(b, "route:outfall:maple:heat_m3C"), out)
    t = np.asarray(b.series[f"temperature:ras:{x}"], float)
    assert np.allclose(out, _t(b, f"ras:outlet:{x}") * t, rtol=1e-12) and np.all((t > 5) & (t < 35))


@pytest.mark.slow
def test_saline_dewatering_carries_its_heat():
    """A user returns 681 gpm at 11 C into the zero-flow lateral below the outfall: HEC-RAS takes its water, less the
    .b##'s rounding, at the stated temperature (heat sent = taken + rounding, within the bound), the water quality
    engine's lateral carries it, and the cell below cools against the baseline's first week, every day."""
    _need_saline()
    b = _run_days(EX / "saline_dewatering.toml", "saline-dewatering", days=7)
    r = "route:ras:dewater:"
    sent, taken, rnd = _t(b, r + "heat_sent"), _t(b, r + "heat_taken"), _t(b, r + "heat_rounding")
    assert np.allclose(sent, taken + rnd, rtol=0, atol=1e-9) and np.all(_t(b, r + "heat_rounding_excess") == 0)
    assert np.allclose(sent, 11.0 * _t(b, r + "requested"), rtol=1e-12)
    assert np.allclose(taken, 11.0 * _t(b, r + "delivered"), rtol=1e-12)
    assert np.all(_t(b, r + "rounding_excess") == 0)
    import pandas as pd
    base = _run_days(EX / "saline_baseline.toml", "saline-baseline-week", days=7)
    cell = "Saline River/Campus-Maple/18097 - 17947"
    day = [pd.read_csv(r.folder / "hecras_temperature_subdaily.csv", index_col=0)[cell].to_numpy().reshape(7, 24)
           .mean(axis=1) for r in (b, base)]
    assert np.all(day[0] < day[1] - 0.5)

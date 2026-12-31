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
import datetime as dt
import json
import math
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
    ('[modflow6]\nworkspace = "x"\nsteps = "own"\n', "steps it daily"),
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


def test_outlet_by_shares_config(tmp_path):
    """An outlet to routes by share: read in the config's order, the shares as floats; one route is share 1."""
    from basinledger.config import outlet_parts
    out = '{"Station I" = {"outfall:creek" = 0.25, "offsite:rest" = 0.75}}'
    cfg = C.load(_write(tmp_path, BASE.replace('{"Station I" = "outfall:creek"}', out)))
    assert cfg.hechms["outlets"] == {"Station I": {"outfall:creek": 0.25, "offsite:rest": 0.75}}
    assert outlet_parts(cfg.hechms["outlets"]["Station I"]) == [("outfall:creek", 0.25), ("offsite:rest", 0.75)]
    assert outlet_parts("outfall:creek") == [("outfall:creek", 1.0)]


@pytest.mark.parametrize("out, match", [
    ('{"outfall:a" = 0.25, "offsite:b" = 0.7}', "the shares sum to 0.95; they sum to 1"),
    ('{"outfall:a" = 0.5, "offsite:b" = 0.5000001}', "the shares sum to"),
    ('{"outfall:a" = 1.25, "offsite:b" = -0.25}', "share is -0.25; a share is a number above 0"),
    ('{"outfall:a" = 1.0, "offsite:b" = 0}', "share is 0; a share is a number above 0"),
    ('{"outfall:a" = "half", "offsite:b" = 0.5}', "share is 'half'"),
    ('{"outfall:a" = true}', "share is True"),
    ('{"outfall:a" = 0.5, "well:w" = 0.5}', "goes to a ras:"),
    ('{"outfall:a" = 0.5, "hms:In" = 0.5}', "routed twice"),
    ('{}', "routes by share"),
])
def test_outlet_by_shares_refusals(tmp_path, out, match):
    with pytest.raises(ValueError, match=match):
        C.load(_write(tmp_path, BASE.replace('"outfall:creek"}', f'{out}}}')))


def test_outlet_by_shares_subdaily_goes_to_ras(tmp_path):
    """A split outlet's hydrograph inside the day goes to HEC-RAS boundaries, every part of it."""
    text = (BASE.replace('{"Station I" = "outfall:creek"}', '{"Station I" = {"ras:a" = 0.5, "outfall:b" = 0.5}}')
            + 'subdaily = ["Station I"]\n[hecras]\nplan = "x.hdf"\nengine = "/nowhere"\n'
            'boundaries = {a = "River: A  Reach: B  RS: 1"}\noutlets = {"A/B/0" = "outfall:river"}\n')
    with pytest.raises(ValueError, match="outlet 'Station I' goes to 'outfall:b'; a hydrograph inside the day goes"):
        C.load(_write(tmp_path, text))


def test_split_volume_sums_to_the_outlet():
    """Each part its share of the day's volume, the last what the others leave: the parts sum to the volume, bit for
    bit on the study's 16 drainage-area weights over a range of volumes; one route takes the volume itself."""
    from basinledger.coupling.hechms import split_volume
    rng = np.random.default_rng(7)
    areas = rng.uniform(0.5, 9.0, 16)
    shares = [("ras:d%d" % i, float(a / areas.sum())) for i, a in enumerate(areas)]
    for v in np.concatenate([rng.uniform(0, 5e5, 500), [0.0, 1e-300, 3.7e7]]):
        parts = split_volume(float(v), shares)
        assert len(parts) == 16 and sum(parts) == v
        assert all(p >= 0 for p in parts)
        assert all(abs(p - v * w) <= 1e-12 * v for p, (_, w) in zip(parts[:-1], shares))
    assert split_volume(1234.5678, [("ras:top", 1.0)]) == [1234.5678]
    assert split_volume(1000.0, [("a", 0.25), ("b", 0.75)]) == [250.0, 750.0]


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
    ({"et": "Priestley Taylor"}, "radiation and the other met inputs aren't in the forcing"),
    ({"et": "Specified ET"}, "subbasin 'A' names 0 ET gages"),
    ({"air": "None"}, "Hamon takes the run's temperature through a gage"),
    ({"air": "Gridded"}, "air temperature method is 'Gridded'"),
    ({"shortwave": "Gage"}, "shortwave radiation method is 'Gage'"),
])
def test_met_model_refusals(tmp_path, kw, match):
    pytest.importorskip("hechms_bmi")
    from basinledger.coupling.hechms import read_met
    with pytest.raises(ValueError, match=match):
        read_met(_met(tmp_path, **kw))


def test_met_model_et_gages(tmp_path):
    """Specified ET (in any case, as HEC-HMS reads it): each subbasin's one ET gage."""
    pytest.importorskip("hechms_bmi")
    from basinledger.coupling.hechms import read_met
    p = _met(tmp_path, air="None", et="specified et")
    p.write_text(p.read_text().replace("     Gage: Rain A\n", "     Gage: Rain A\n     Begin ET: Specified ET\n"
                                       "     ET Gage: PET A\n     End ET:\n"))
    m = read_met(p)
    assert m.et == "Specified ET" and m.et_gages == {"A": "PET A"} and m.rain == {"A": ["Rain A"]}
    assert read_met(_met(tmp_path, air="None", et="Monthly Evaporation")).et_gages == {}


def test_et_gages_config(tmp_path):
    """[hechms] et: each ET gage to a daily reference ET CSV, {file, column} or the file alone (column: the gage)."""
    (tmp_path / "weather").mkdir()
    shutil.copy(EX / "weather" / "tifton_eto.csv", tmp_path / "weather" / "tifton_eto.csv")
    cfg = C.load(_write(tmp_path, BASE + 'et = {"PET" = {file = "weather/tifton_eto.csv", column = "tifton"}, '
                        'tifton = "weather/tifton_eto.csv"}\n'))
    assert cfg.hechms["et"] == {"PET": {"file": tmp_path / "weather" / "tifton_eto.csv", "column": "tifton"},
                                "tifton": {"file": tmp_path / "weather" / "tifton_eto.csv", "column": "tifton"}}
    assert C.load(_write(tmp_path, BASE)).hechms["et"] == {}


@pytest.mark.parametrize("et, match", [
    ('{"PET" = "forcing:tifton"}', "a \\[forcing\\] place has no reference ET column"),
    ('{"PET" = {file = "e.csv", station = "x"}}', "gage 'PET' reads a daily reference ET CSV"),
    ('{"PET" = 3}', "gage 'PET' reads a daily reference ET CSV"),
    ('"weather/eto.csv"', "et maps each ET gage"),
])
def test_et_gages_refusals(tmp_path, et, match):
    with pytest.raises(ValueError, match=match):
        C.load(_write(tmp_path, BASE + f"et = {et}\n"))


def test_et_hours_are_the_day_over_24():
    """A day's reference ET spread over its hours: v / 24 in each, to the bit (what a study writes into its gage)."""
    from basinledger.coupling.hechms import et_hours
    h = et_hours(np.array([4.37, 5.21, 0.0]))
    assert h.shape == (3, 24)
    assert all(x == 4.37 / 24 for x in h[0]) and all(x == 5.21 / 24 for x in h[1]) and not h[2].any()


def test_daily_reference_et_is_the_file(tmp_path):
    """The values as the file holds them, every run day needed; users' reference ET reads the same file the same way."""
    import datetime as dt
    from basinledger.forcing import daily_reference_et, reference_et
    f = EX / "weather" / "tifton_eto.csv"
    v = daily_reference_et(f, "tifton", dt.date(1998, 9, 4), 2)
    assert v.tolist() == [5.21, 3.93]
    with pytest.raises(ValueError, match="no reference ET for 1998-09-06"):
        daily_reference_et(f, "tifton", dt.date(1998, 9, 4), 3)
    rate = reference_et(f, "tifton", dt.datetime(1998, 9, 4), 2)
    assert rate is not None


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
    ('[hecras.temperature]\nmet = {M = "forcing:tifton"}\nbudget = "yes"\n', "budget is true"),
    ('[hecras.temperature]\nmet = {M = "forcing:tifton"}\ncell_length = "reach"\n', "cell_length is"),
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
    assert t["budget"] is True   # RAS's heat split on by default with temperature
    assert C.load(_write(tmp_path, RAS_T)).hecras["temperature"] is None
    off = C.load(_write(tmp_path, RAS_T + '[hecras.temperature]\nmet = {M = "forcing:tifton"}\nbudget = false\n'))
    assert off.hecras["temperature"]["budget"] is False
    # the engine's cell length: HEC-RAS's own by default (byte-matched), the channel's opt in (hecras-bmi 0.7)
    assert t["cell_length"] == "engine"
    ch = C.load(_write(tmp_path, RAS_T + '[hecras.temperature]\nmet = {M = "forcing:tifton"}\ncell_length = "channel"\n'))
    assert ch.hecras["temperature"]["cell_length"] == "channel"


def test_ras_limits_config(tmp_path):
    """A withdrawal's limit: a share of yesterday's flow above the lateral, or a passby flow; one, on a named
    boundary."""
    c = C.load(_write(tmp_path, RAS_T + 'limits = {up = {passby_m3s = 0.05}}\n'))
    assert c.hecras["limits"] == {"up": {"passby_m3s": 0.05}}
    assert C.load(_write(tmp_path, RAS_T)).hecras["limits"] == {}
    for bad, match in (("{down = {max_share = 0.5}}", "not a short name"),
                       ("{up = {max_share = 0.5, passby_m3s = 0.1}}", "one of max_share"),
                       ("{up = {share = 0.5}}", "one of max_share"),
                       ("{up = {max_share = 1.5}}", "in \\[0, 1\\]"),
                       ("{up = {passby_m3s = -1.0}}", ">= 0")):
        with pytest.raises(ValueError, match=match):
            C.load(_write(tmp_path, RAS_T + f"limits = {bad}\n"))


def _withdrawal_slot(temperature=False):
    from basinledger.coupling.hecras import RasSlot
    slot = RasSlot.__new__(RasSlot)
    slot.flow_names = ["River: A  Reach: B  RS: 9", "River: A  Reach: B  RS: 8 to 7", "River: A  Reach: B  RS: 5",
                       "2D: Area  BCLine: In"]
    slot.boundary = {"ras:up": 0, "ras:lat": 1, "ras:point": 2, "ras:line": 3}
    slot.sections = ["A/B/9", "A/B/8", "A/B/7", "A/B/5", "A/B/1"]
    slot.temperature = temperature
    slot.cells = ["A/B/9 - 8", "A/B/8 - 7", "A/B/7 - 5", "A/B/5 - 1"]
    slot.lateral = {0: None, 1: "Uniform Lateral: A B 8 - 7", 2: "Lateral Inflow: A B 5", 3: None}
    slot.limits = {"ras:point": {"passby_m3s": 0.2}}
    slot.above, slot._above, slot.w_cell, slot.day_w = {}, {}, {}, {}
    slot.withdrawals, slot.routes = {"ras:up", "ras:lat", "ras:point", "ras:line"}, set()
    slot.lines = {}   # "In" is the 2D area's outer line, not an internal one (hecras-bmi 0.12's internal_line)
    slot.bmi = type("NoLines", (), {"internal_line": staticmethod(lambda i: None)})()
    return slot


def test_ras_withdrawal_limit():
    """The most a withdrawal may take: max_share (0.5 by default [A]) of yesterday's mean flow above its lateral, or
    that flow less the passby; nothing on the first day, which has no yesterday [A]."""
    from basinledger.coupling.hecras import MAX_SHARE
    slot = _withdrawal_slot()
    slot.check_route("ras:lat")
    slot.check_route("ras:point")
    assert slot.above == {"ras:lat": 1, "ras:point": 3} and slot.routes == set()
    assert slot.allowed("ras:lat") == 0.0 and slot.allowed("ras:point") == 0.0   # day 1
    slot._above = {"ras:lat": 0.3, "ras:point": 0.3}
    assert slot.allowed("ras:lat") == pytest.approx(MAX_SHARE * 0.3 * 86400) and MAX_SHARE == 0.5
    assert slot.allowed("ras:point") == pytest.approx(0.1 * 86400)
    slot._above["ras:point"] = 0.1   # below the passby: nothing
    assert slot.allowed("ras:point") == 0.0


def test_ras_withdrawal_refusals():
    """A withdrawal draws from a lateral, not through an upstream end or a 2D line; with temperature, from a lateral
    in one water quality cell, whose heat leaves at that cell's temperature."""
    slot = _withdrawal_slot()
    for r in ("ras:up", "ras:line"):
        with pytest.raises(ValueError, match="isn't a lateral inflow"):
            slot.check_route(r)
    t = _withdrawal_slot(temperature=True)
    t.check_route("ras:lat")
    t.check_route("ras:point")
    assert t.w_cell == {"ras:lat": 1, "ras:point": 3}
    t = _withdrawal_slot(temperature=True)
    t.flow_names[1] = "River: A  Reach: B  RS: 9 to 7"   # over two cells
    with pytest.raises(ValueError, match="one water quality cell"):
        t.check_route("ras:lat")


def test_ras_withdrawal_stops_a_river_run_backwards():
    """After the day, a withdrawal that turned the river's flow backwards, or left a cell nearly dry, stops the run."""
    slot = _withdrawal_slot()
    slot.check_route("ras:lat")
    slot._after_withdrawals(0, np.array([5.0, 4.0, 3.0, 3.0, 3.0]), None)
    assert slot._above["ras:lat"] == pytest.approx(4.0 / 86400)
    with pytest.raises(RuntimeError, match="ran backwards"):
        slot._after_withdrawals(1, np.array([5.0, 4.0, -1.0, 3.0, 3.0]), None)
    eng = {"flow": np.ones((3, 4)), "depth": np.ones((3, 4))}
    eng["depth"][1, 2] = 0.001
    with pytest.raises(RuntimeError, match="depth fell below"):
        slot._after_withdrawals(2, np.ones(5), eng)


def test_ras_withdrawal_takes_no_returns(tmp_path):
    """One sign a lateral: a user can't draw from a boundary another's water goes into."""
    users = """
[[users]]
name = "intake"
component = "basinledger.testing:SyntheticUser"
withdrawal = "ras:up"
return = "offsite:away"

[[users]]
name = "plant"
component = "basinledger.testing:SyntheticUser"
withdrawal = "offsite:ground"
return = "ras:up"
"""
    from basinledger.driver import Basin
    c = C.load(_write(tmp_path, RAS_T + users))
    with pytest.raises(Exception, match="one sign a HEC-RAS lateral"):
        Basin(c, run="refused")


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
    """HEC-RAS's .b## holds cfs in eight characters, in an SI plan too (hecras-bmi 0.5 converts): 681 gpm (0.0429644
    m3/s) is written 1.517274, and the bound holds what the field drops, with single precision's 2e-6, over a sweep of
    flows of either sign, to 2,000 m3/s (hecras-bmi 0.5.0's field drops a whole number's trailing zero at 1e6 cfs
    and above, or -1e5 and below: 2,571,050 as 257105, a bug outside any flow routed here)."""
    from basinledger.coupling.hecras import CFS, DAY, ROUNDING, rounding_bound
    pytest.importorskip("hecras_bmi")
    from hecras_bmi.plan import fmt8
    q = 681 * 0.003785411784 / 60
    assert float(fmt8(q / CFS)) == 1.517274
    assert abs(float(fmt8(q / CFS)) * CFS - q) * DAY < rounding_bound(q) - ROUNDING * q * DAY
    for q in np.concatenate([np.geomspace(1e-6, 2e3, 400), -np.geomspace(1e-6, 2e3, 400)]):
        drop = abs(float(fmt8(q / CFS)) * CFS - q) * DAY
        assert drop <= rounding_bound(q) - ROUNDING * abs(q) * DAY, q
    assert rounding_bound(-1.0) == rounding_bound(1.0)


# ---------- HEC-HMS's hydrograph into HEC-RAS (docs/design/hec-slots.md, "HEC-HMS's hydrograph into HEC-RAS") ----------
SUB = BASE.replace('outlets = {"Station I" = "outfall:creek"}', 'outlets = {"Station I" = "ras:butte"}') + """
[hecras]
plan = "ras/model.p01.tmp.hdf"
engine = "/nowhere/ras"
boundaries = {butte = "River: Butte Cr.  Reach: Butte Cr.  RS: 0.4"}
outlets = {"Fall River/Lower Reach/9.3" = "outfall:fall"}
"""


def test_subdaily_config(tmp_path):
    """``[hechms] subdaily`` lists outlets whose hydrograph goes to RAS: none by default (the day's volume at a
    constant rate, as before); each an outlet into a ras: boundary, in a run with [hecras]."""
    assert C.load(_write(tmp_path, SUB)).hechms["subdaily"] == []
    sub = SUB.replace('recharge', 'subdaily = ["Station I"]\nrecharge') if "recharge" in SUB else SUB.replace(
        'outlets = {"Station I" = "ras:butte"}', 'outlets = {"Station I" = "ras:butte"}\nsubdaily = ["Station I"]')
    assert C.load(_write(tmp_path, sub)).hechms["subdaily"] == ["Station I"]
    for text, match in (
            (sub.replace('subdaily = ["Station I"]', 'subdaily = ["Station J"]'), "isn't one of the outlets"),
            (sub.replace('subdaily = ["Station I"]', 'subdaily = "Station I"'), "lists HEC-HMS outlets"),
            (sub.replace('"ras:butte"}\nsubdaily', '"outfall:creek"}\nsubdaily'), "to a HEC-RAS boundary"),
            (sub.split("[hecras]")[0], "no \\[hecras\\]")):
        with pytest.raises(ValueError, match=match):
            C.load(_write(tmp_path, text))


def test_series_helpers():
    """A series' volume is the trapezoid of its points; its rounding bound is the constant's for a constant; HEC-RAS's
    intervals in seconds; the mix at each point carries the stated heat at its constant rate and the rest at the
    boundary's own temperature; heat on the engine's steps is exact for a constant."""
    from basinledger.coupling.hecras import (DAY, interval_seconds, mix_points, rounding_bound, series_rounding_bound,
                                             step_heat, trapezoid)
    t = np.arange(25) * 3600.0
    q = 0.2 + 0.1 * np.sin(t / DAY * np.pi)
    assert trapezoid(t, q) == pytest.approx(float(np.sum((q[1:] + q[:-1]) / 2) * 3600), rel=1e-15)
    assert series_rounding_bound(t, np.full(25, 0.3)) == pytest.approx(rounding_bound(0.3), rel=1e-12)
    assert [interval_seconds(x) for x in ("1HOUR", "15MIN", "1DAY", "30SEC")] == [3600, 900, 86400, 30]
    with pytest.raises(ValueError):
        interval_seconds("1MONTH")
    own = 20 + np.cos(t / DAY * 2 * np.pi)
    assert np.array_equal(mix_points(q, own, 0.0, 0.0), own)   # nothing stated: its own
    heat, water = 11.0 * 3700.0, 3700.0                           # 681 gpm at 11 C, about
    m = mix_points(q, own, heat, water)
    assert np.allclose(q * m, heat / DAY + (q - water / DAY) * own, rtol=1e-14)
    assert np.array_equal(mix_points(np.zeros(25), own, heat, water), own)   # no flow: its own
    assert step_heat(0.0, 1440, (t, np.full(25, 0.3)), (t, np.full(25, 15.0))) == pytest.approx(0.3 * 15 * DAY,
                                                                                                    rel=1e-13)
    # the routes' heat (stated, and the rest at its own) against the mix set at the points: apart only between them
    sent = step_heat(0.0, 1440, (t, q), (t, own), stated=(heat, water))
    meant = step_heat(0.0, 1440, (t, q), (t, m))
    assert 0 < abs(sent - meant) < 1e-4 * sent   # 3e-5 here: a flow up 50% in the day, its own 2 C swing


def _sub_slot(interval=3600.0):
    from basinledger.coupling.hecras import RasSlot
    slot = _withdrawal_slot()
    slot.withdrawals, slot.routes = set(), {"ras:up", "ras:lat"}
    slot.subdaily, slot.output_interval, slot.temperature, slot._sub_csv = {}, interval, False, None
    return slot, RasSlot


class _Hms:
    def __init__(self, interval=3600.0):
        self.subdaily, self.outlets, self.interval = ["S1", "S2"], {"S1": "ras:up", "S2": "ras:up"}, interval
        self.parts = {"S1": [("ras:up", 1.0)], "S2": [("ras:up", 1.0)]}


def test_subdaily_needs_the_output_interval_to_divide_hms(tmp_path):
    """HEC-HMS's points go across as they are (decision 1.1): the plan's output interval must divide HEC-HMS's; a
    route users draw from takes no hydrograph."""
    slot, _ = _sub_slot(1800.0)
    slot.folder = tmp_path
    slot.take_subdaily(_Hms(3600.0))
    assert slot.subdaily == {"ras:up": [("S1", "ras:up"), ("S2", "ras:up")]}
    slot.finalize = None
    slot._sub_csv.close()
    for ras, hms in ((3600.0, 1800.0), (2400.0, 3600.0)):
        slot, _ = _sub_slot(ras)
        slot.folder = tmp_path
        with pytest.raises(ValueError, match="must divide HEC-HMS's"):
            slot.take_subdaily(_Hms(hms))
    slot, _ = _sub_slot()
    slot.withdrawals, slot.routes = {"ras:up"}, set()
    with pytest.raises(ValueError, match="which users draw from"):
        slot.take_subdaily(_Hms())


def test_subdaily_series_and_shape():
    """A route's series: HEC-HMS's points summed over its outlets, plus the route's other water at its constant rate;
    ``:shape`` is HEC-HMS's day volume less the trapezoid of its points."""
    from basinledger.coupling.hecras import DAY, trapezoid
    slot, _ = _sub_slot()
    slot.subdaily = {"ras:up": ["S1", "S2"]}
    t = np.arange(25) * 3600.0
    q1, q2 = 0.1 + 0.01 * np.arange(25), np.full(25, 0.05)
    v1, v2 = trapezoid(t, q1) + 0.25, trapezoid(t, q2)
    rt = type("Rt", (), {})()
    rt.req = {"ras:up": v1 + v2 + 0.01 * DAY}   # HEC-HMS's two and a user's return of 0.01 m3 s-1
    x = slot._series_day(rt, 0, {"S1": (t, q1, v1), "S2": (t, q2, v2)})["ras:up"]
    assert np.allclose(x["q"], q1 + q2 + 0.01, rtol=0, atol=1e-15)
    assert x["shape"] == pytest.approx(0.25, abs=1e-9)
    with pytest.raises(AssertionError, match="same points"):
        slot._series_day(rt, 0, {"S1": (t, q1, v1), "S2": (t + 1, q2, v2)})


# ---------- saving and restarting (docs/design/hec-slots.md, "Saving and restarting") ----------
class _SavingBmi:
    """A wrapper's save_state and load_state, recorded."""
    def __init__(self):
        self.loaded = None

    def save_state(self, folder):
        Path(folder).mkdir(parents=True)
        (Path(folder) / "manifest.json").write_text("{}")

    def load_state(self, folder):
        self.loaded = Path(folder)


def _ras_to_save(folder, temperature=True):
    from basinledger.coupling.hecras import RasSlot
    slot = RasSlot.__new__(RasSlot)
    slot.folder, slot.bmi = folder, _SavingBmi()
    slot._sa, slot._above, slot.day_w, slot.day_out = None, {}, {}, {}
    slot._v0 = slot._t0 = None
    for k, n in RasSlot.OUTPUTS.items():
        setattr(slot, k, None)
    if temperature:
        slot._daily = open(folder / "hecras_temperature.csv", "w", newline="")
        slot._daily.write("time,a\n")
    return slot


def test_ras_slot_saves_what_it_carries(tmp_path):
    """The values the RAS slot carries from one day to the next come back exactly (NaN and an unknown volume too),
    hecras-bmi's own state is loaded from the saved folder, and the output files carry on from the saved run's."""
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    s = _ras_to_save(a)
    s._sa, s._above, s.day_w = 1234.5678901234567, {"ras:intake": 0.1 + 0.2}, {"ras:intake": math.nan}
    s.day_out = {"A/B/1": 21.123456789012345}
    s._v0, s._t0 = np.array([1.0, np.nan, 3.5]), np.array([20.1, 20.2, 20.3])
    s._daily.write("d1,20.5\n")
    s.save_state(tmp_path / "state")
    s._daily.write("d2,99\n")   # after the save: not the saved run's
    s._daily.close()
    r = _ras_to_save(b)
    r.restore(tmp_path / "state")
    assert r.bmi.loaded == tmp_path / "state" / "hecras" / "bmi"
    assert r._sa == s._sa and r._above == {"ras:intake": 0.1 + 0.2} and math.isnan(r.day_w["ras:intake"])
    assert r.day_out == s.day_out
    assert np.array_equal(r._v0, s._v0, equal_nan=True) and np.array_equal(r._t0, s._t0)
    r._daily.write("d2,20.6\n")
    r._daily.close()
    assert (b / "hecras_temperature.csv").read_text() == "time,a\nd1,20.5\nd2,20.6\n"
    s2 = _ras_to_save(tmp_path / "a")
    s2.save_state(tmp_path / "state2")
    s2._daily.close()
    r2 = _ras_to_save(b, temperature=False)
    with pytest.raises(ValueError, match="takes the saved run's settings"):
        r2.restore(tmp_path / "state2")
    with pytest.raises(ValueError, match="no HEC-RAS slot"):
        r2.restore(tmp_path)


def test_hms_slot_saves_what_it_carries(tmp_path):
    """The HMS slot's stores, reservoirs and snowpacks at the last midnight come back exactly; None stays None."""
    from basinledger.coupling.hechms import HmsSlot
    s = HmsSlot.__new__(HmsSlot)
    s.bmi, s._stores, s._reservoirs, s._pack = _SavingBmi(), 1.0 / 3.0, None, {"HW": 0.012345678901234567}
    s.save_state(tmp_path)
    r = HmsSlot.__new__(HmsSlot)
    r.bmi, r._stores, r._reservoirs, r._pack = _SavingBmi(), None, 5.0, {"HW": 0.0}
    r.restore(tmp_path)
    assert r.bmi.loaded == tmp_path / "hechms" / "bmi"
    assert r._stores == 1.0 / 3.0 and r._reservoirs is None and r._pack == {"HW": 0.012345678901234567}
    r._pack = {"KW": 0.0}
    with pytest.raises(ValueError, match="snowpacks"):
        r.restore(tmp_path)


def test_hms_slot_warm_start_books_the_stores_after_the_load(tmp_path):
    """restart_parameters = "own": the next day's change in stores starts from what hechms-bmi left in them, not from
    the saved volume, and the water it cut is reported."""
    from basinledger.coupling.hechms import HmsSlot

    class Bmi(_SavingBmi):
        state_changes = {"parameters": [], "removed": [{"element": "S", "removed_mm": 20.0}]}

        def load_state(self, folder, parameters="saved"):
            super().load_state(folder)
            self.how = parameters

    s = HmsSlot.__new__(HmsSlot)
    s.bmi, s._stores, s._reservoirs, s._pack = _SavingBmi(), 100.0, 7.0, {}
    s.save_state(tmp_path)
    r = HmsSlot.__new__(HmsSlot)
    r.bmi, r._stores, r._reservoirs, r._pack, r.root = Bmi(), None, None, {}, tmp_path
    r._store_volume = lambda: 80.0
    with pytest.warns(UserWarning, match="20 m3 in S"):
        r.restore(tmp_path, "own")
    assert r.bmi.how == "own" and r._stores == 80.0 and r._reservoirs == 7.0
    assert json.loads((tmp_path / "warm_start.json").read_text())["removed_m3"] == 20.0
    r.restore(tmp_path)
    assert r.bmi.how == "saved" and r._stores == 100.0


def test_met_covers_the_plan(tmp_path):
    """The .bc##'s weather covers the plan's whole simulation where the forcing does, whatever the run's length, and
    at least the run's days."""
    import h5py
    from basinledger.coupling.hecras import met_days
    plan = tmp_path / "p.tmp.hdf"
    with h5py.File(plan, "w") as h:
        h.create_group("Plan Data/Plan Information").attrs["Simulation End Time"] = np.bytes_(b"01Oct2025 00:00:00")
    start = dt.date(2025, 6, 24)
    table = type("T", (), {"times": [dt.datetime(2025, 6, 1) + dt.timedelta(hours=h) for h in range(24 * 130)]})()
    assert met_days(plan, start, 4, [table]) == 99 and met_days(plan, start, 99, [table]) == 99
    short = type("T", (), {"times": [dt.datetime(2025, 6, 24) + dt.timedelta(hours=h) for h in range(24 * 10 + 1)]})()
    assert met_days(plan, start, 4, [table, short]) == 10
    assert met_days(plan, start, 12, [short]) == 12   # the forcing's own check refuses it later


def test_hms_points_are_the_days():
    """HEC-HMS's points for an outlet are the day's, both ends, at its interval, and their volume is the outlet's."""
    from basinledger.coupling.hechms import DAY, HmsSlot
    slot = HmsSlot.__new__(HmsSlot)
    slot.interval = 3600.0
    t = DAY + np.arange(25) * 3600.0
    s = type("S", (), {"times": t, "values": np.full(25, 0.2), "volume": 0.2 * DAY})()
    slot.bmi = type("B", (), {"series": lambda self, e: s})()
    pts = slot._points("Out", 1, 0.2 * DAY)
    assert np.array_equal(pts[0], np.arange(25) * 3600.0) and pts[2] == 0.2 * DAY
    with pytest.raises(AssertionError, match="outflow volume"):
        slot._points("Out", 1, 0.2 * DAY + 1)
    with pytest.raises(AssertionError, match="25 points"):
        slot._points("Out", 0, 0.2 * DAY)


def test_heat_budget_terms():
    """rho c is 4.186e6 J m-3 K-1; a flux into the water warms it (positive); a lateral's water is exact on a linear
    series and its heat the midpoint rule; the water error carries the reach's volume-weighted temperature."""
    from basinledger.coupling.hecras import RHO_C, lateral_heat, surface_heat, water_error_heat
    assert RHO_C == 4.186e6
    assert surface_heat(np.full((1, 1), 100.0), np.full((1, 1), 1000.0), 86400.0) == pytest.approx(
        100.0 * 1000.0 * 86400.0 / 4.186e6, rel=1e-15)
    assert surface_heat(np.full((2, 3), -50.0), np.ones((2, 3)), 60.0) < 0
    flow, temp = [(0.0, 1.0), (1.0, 3.0), (2.0, 3.0)], [(0.0, 10.0), (2.0, 10.0)]
    water, heat = lateral_heat(flow, temp, 0, 1440)
    assert water == pytest.approx(2.0 * 86400.0, rel=1e-12) and heat == pytest.approx(10.0 * water, rel=1e-12)
    water, heat = lateral_heat(flow, [(0.0, 10.0), (1.0, 20.0)], 0, 1440)   # both linear: Q T integrated
    exact = 86400.0 * (10.0 + 30.0 / 2 + 20.0 / 3)   # (1 + 2s)(10 + 10s) = 10 + 30s + 20s2 over s in [0, 1]
    assert heat == pytest.approx(exact, rel=1e-6)
    v, t = np.array([[1.0, 3.0], [2.0, 2.0]]), np.array([[10.0, 20.0], [15.0, 25.0]])
    assert water_error_heat(np.array([4.0, -2.0]), v, t) == pytest.approx(4.0 * 17.5 - 2.0 * 20.0)


def _box(n=1440, seed=3, conservative=False, rising=False):
    """A reach of three cells run non-conservatively, as HEC-RAS 7.0.1's engine runs Saline (found Dec 12, 2026): each
    cell's volume changes by its flows plus a continuity error, and its heat by the water it takes in at the upstream
    temperature, the water it lets out at its own, its surface flux, and the error at its own temperature; or
    conservatively, its heat by its flows and surface flux only (the error then changes its temperature). Returns
    what the engine's output and summary would give, and its start.

    ``rising``: a second lateral into cell 2 steps up at the window's start, 0.1 to 0.6 m3 s-1 (a storm's first day),
    as the .bc## holds it; the hydraulics' volumes take it from the start, but the engine takes it over the first
    hour, linear from the rate before (as HEC-RAS 7.0.1 takes a lateral over several cells from the hydraulics' rows,
    the first of which is the window before's last: found on Saline, Jul 31, 2025). What its lateral lacks is in its
    continuity error, in that cell. The hydraulics' rows ramp from 0.0, not the engine's 0.1 (on Saline the engine's
    ramp starts between the row's value and the .bc##'s): they say which lateral lags and when, not how much."""
    rng = np.random.default_rng(seed)
    dt = 86400.0 / n
    nc = 3
    v0, t0 = np.array([300.0, 400.0, 350.0]), np.array([18.0, 19.0, 20.0])
    q_in = 1.0 + 0.3 * np.sin(np.linspace(0, 2 * np.pi, n))           # upstream inflow, m3 s-1
    t_up = 20.0 + 3.0 * np.sin(np.linspace(0, 2 * np.pi, n))          # its temperature
    lat = np.where(np.arange(n) > n // 3, 0.05, 0.0)                     # a lateral into cell 1, m3 s-1
    t_lat = 11.0
    flux = 200.0 * np.sin(np.linspace(0, 2 * np.pi, n))[:, None] * np.ones(nc)   # W m-2
    err = rng.normal(0.1, 0.05, (n, nc))           # m3 a step: the cells gain more than their flows bring, as on Saline
    ends = (np.arange(n) + 1) * dt
    q2_bc = np.full(n, 0.6 if rising else 0.0)                          # the rising lateral as the .bc## holds it
    q2_eng = np.where(ends < 3600.0, 0.1 + (0.6 - 0.1) * ends / 3600.0, 0.6) if rising else q2_bc   # as taken
    q2_rows = np.where(ends < 3600.0, 0.6 * ends / 3600.0, 0.6) if rising else q2_bc   # the hydraulics' rows
    t2 = 14.0 + 2.0 * np.sin(np.linspace(0, 2 * np.pi, n))              # its own temperature
    rest = err.copy()                                                     # the error but for the lag
    err[:, 2] += (q2_bc - q2_eng) * dt                                    # its lag: in the cell's continuity error
    V, T, A, Q = (np.empty((n, nc)) for _ in range(4))
    v, t = v0.copy(), t0.copy()
    for k in range(n):
        up_q, up_t = q_in[k], t_up[k]
        for c in range(nc):
            qi = up_q + (lat[k] if c == 1 else 0.0) + (q2_eng[k] if c == 2 else 0.0)
            hi = up_q * up_t + (lat[k] * t_lat if c == 1 else 0.0) + (q2_eng[k] * t2[k] if c == 2 else 0.0)
            qo = qi * (0.98 if k % 2 else 1.02) if c == 0 else qi
            a = v[c] / 0.5
            vn = v[c] + (qi - qo) * dt + err[k, c]
            # V T = V0 T0 + in - out at the new T + surface + error at the new T
            tn = (v[c] * t[c] + hi * dt + flux[k, c] * a * dt / 4.186e6) / (
                vn + qo * dt - (0.0 if conservative else err[k, c]))
            V[k, c], T[k, c], A[k, c], Q[k, c] = vn, tn, a, qo
            v[c], t[c] = vn, tn
            up_q, up_t = qo, tn
    summary = {"reach_in": q_in * dt, "error": err.sum(axis=1), "lateral_in": (lat + q2_eng) * dt,
               "reach_out": Q[:, -1] * dt, "lateral_out": np.zeros(n)}
    # the laterals as the slot reads them (_laterals_day): the first within one cell, from the .bc##; the second
    laterals = {"labels": ["one", "two"], "q_bc": np.stack([lat, q2_bc], axis=1),
                "q_rows": np.stack([lat, q2_rows], axis=1), "t_lat": np.stack([np.full(n, t_lat), t2], axis=1),
                "cells": [[1], [2]]}
    # the heat in at RAS's door: each lateral's .bc## water at its temperature (a routed one: the day's water times
    # its mix)
    lat_heat = float(np.sum(lat * t_lat) * dt + np.sum(q2_bc * t2) * dt)
    return {"dt": dt, "v0": v0, "t0": t0, "V": V, "T": T, "A": A, "Q": Q, "flux": flux, "summary": summary,
            "t_up": t_up, "lat_heat": lat_heat, "laterals": laterals, "rest": rest, "q2_lag": (q2_bc - q2_eng) * dt,
            "lag": float(np.sum(q2_bc - q2_eng) * dt), "lag_heat": float(np.sum((q2_bc - q2_eng) * t2) * dt)}


@pytest.mark.parametrize("conservative", [False, True])
def test_heat_budget_closes_on_a_box(conservative):
    """The slot's books on a reach whose engine is known: the residual is zero to rounding, the stored heat, surface,
    water error and in and out entered with their signs, and the engine's water closes. Under Conservative transport
    no water error's heat is booked, and the residual is zero to rounding."""
    from types import SimpleNamespace
    from basinledger.coupling.hecras import SURFACE, RasSlot
    from basinledger.ledger import Ledger
    import io
    x = _box(conservative=conservative)
    n = len(x["V"])
    slot = RasSlot.__new__(RasSlot)
    slot.conservative = conservative
    slot.start = __import__("datetime").date(2025, 6, 24)
    slot.bmi = SimpleNamespace(get_value_ptr=lambda name: x["V"][-1])
    slot._v0, slot._t0 = x["v0"], x["t0"]
    slot._budget, slot._flux = io.StringIO(), io.StringIO()
    L = Ledger()
    heat_in = float(np.sum(x["summary"]["reach_in"] * x["t_up"])) + x["lat_heat"]
    heat_out = float(np.sum(x["Q"][:, -1] * x["T"][:, -1]) * x["dt"])
    path = {p: x["flux"] if p == "q_net" else x["flux"] / 5 for p in SURFACE}
    eng = {"steps": n, "dt": x["dt"], "volume": x["V"], "area": x["A"], "flow": x["Q"], "path": path,
           "summary": x["summary"], "upstream": x["t_up"]}
    slot._book_budget(L, 0, eng, x["T"], x["T"][-1], heat_in, heat_out)
    t = {k: L.today(k) for k in L.rows}
    stored = float(np.sum(x["V"][-1] * x["T"][-1]) - np.sum(x["v0"] * x["t0"]))
    assert t["ras:heat:stored_change"] == pytest.approx(stored, rel=1e-12)
    assert t["ras:heat:surface"] > 0 or t["ras:heat:surface"] < 0
    if conservative:
        assert t["ras:heat:water_error"] == 0.0 and abs(t["ras:heat:residual"]) < 1e-9 * heat_in
    else:   # what is left is the water error's heat at each cell's own temperature, booked at the reach's mean [A]
        assert abs(t["ras:heat:residual"]) < 1e-5 * heat_in
        assert abs(t["ras:heat:water_error"]) > 10 * abs(t["ras:heat:residual"])
    assert t["ras:heat:residual_excess"] == 0.0 and t["ras:heat:bed"] == 0.0
    assert abs(t["ras:wq:water:residual"]) < 1e-9 * t["ras:wq:water:in"]
    assert t["ras:wq:water:residual_excess"] == 0.0
    assert slot._v0 is not x["v0"] and np.array_equal(slot._t0, x["T"][-1])   # tomorrow starts from today's end
    L.pair("ras:heat:surface", [f"ras:heat:surface:{p}" for p in SURFACE[1:]], rtol=0.0,
           bound="ras:heat:surface:rounding_bound")
    L.close_day()


def _book_box(x, conservative, laterals=True):
    from types import SimpleNamespace
    from basinledger.coupling.hecras import SURFACE, RasSlot
    from basinledger.ledger import Ledger
    import io
    n = len(x["V"])
    slot = RasSlot.__new__(RasSlot)
    slot.conservative = conservative
    slot.start = __import__("datetime").date(2025, 7, 31)
    slot.bmi = SimpleNamespace(get_value_ptr=lambda name: x["V"][-1])
    slot._v0, slot._t0 = x["v0"], x["t0"]
    slot._budget, slot._flux = io.StringIO(), io.StringIO()
    L = Ledger()
    heat_in = float(np.sum(x["summary"]["reach_in"] * x["t_up"])) + x["lat_heat"]
    heat_out = float(np.sum(x["Q"][:, -1] * x["T"][:, -1]) * x["dt"])
    path = {p: x["flux"] if p == "q_net" else x["flux"] / 5 for p in SURFACE}
    eng = {"steps": n, "dt": x["dt"], "volume": x["V"], "area": x["A"], "flow": x["Q"], "path": path,
           "summary": x["summary"], "upstream": x["t_up"], "laterals": x["laterals"] if laterals else None}
    slot._book_budget(L, 0, eng, x["T"], x["T"][-1], heat_in, heat_out)
    return {k: L.today(k) for k in L.rows}, heat_in


@pytest.mark.parametrize("conservative", [False, True])
def test_heat_budget_closes_on_rising_water(conservative):
    """A storm's first day (Saline S0 stopped on Jul 31, 2025 with ras:heat:residual_excess = 845): a lateral steps
    up at midnight; the hydraulics' volumes take it at once, the engine's lateral over the first hour, and what it
    lacks fills the cell through the continuity error at the cell's temperature. Booking that error at the cells'
    temperature while the heat in counts the lateral's whole water at its own counted the lag's water twice: the
    residual was the lag's water at the lateral's temperature (0.77% of the day's heat in on Saline). The books take
    the lag out of the heat in (ras:heat:lateral_lag) and put the error's lag at its own cells: the residual closes."""
    from basinledger.coupling.hecras import HEAT_RESIDUAL
    x = _box(conservative=conservative, rising=True)
    assert x["lag"] == pytest.approx(0.5 * 60.0 * 29.5, rel=1e-12)   # 885 m3: the first hour's 59 steps short
    t, heat_in = _book_box(x, conservative)
    assert t["ras:wq:lateral_lag"] == pytest.approx(x["lag"], rel=1e-12)   # the summary's, not the rows' (twice it)
    assert t["ras:wq:lateral_lag_rows"] == pytest.approx(0.6 * 60.0 * 29.5, rel=1e-9)
    assert t["ras:heat:lateral_lag"] == pytest.approx(-x["lag_heat"], rel=1e-12)
    if conservative:
        assert abs(t["ras:heat:residual"]) < 1e-9 * heat_in
    else:   # what is left is the rest of the error's heat at each cell's own temperature against the reach's mean [A]
        tbar = (x["V"] * x["T"]).sum(axis=1) / x["V"].sum(axis=1)
        gap = float(np.sum(x["rest"].sum(axis=1) * tbar) - np.sum(x["rest"] * x["T"]))
        assert t["ras:heat:residual"] == pytest.approx(gap, rel=1e-6, abs=1e-9 * heat_in)
    assert t["ras:heat:residual_excess"] == 0.0
    assert abs(t["ras:wq:water:residual"]) < 1e-9 * t["ras:wq:water:in"]
    # without the lag the residual is the lag's water at the lateral's own temperature, of the heat-in's size
    old, _ = _book_box(x, conservative, laterals=False)
    assert old["ras:heat:lateral_lag"] == 0.0 and old["ras:wq:lateral_lag"] == 0.0
    if conservative:   # heat follows the engine's flows: the door's heat in counted the lag's heat it never took
        assert old["ras:heat:residual"] == pytest.approx(x["lag_heat"], rel=1e-3)
    else:              # ... and the error, booked at the reach's temperature, carried it again
        lat = x["laterals"]
        d = x["q2_lag"]
        tbar = (x["V"] * x["T"]).sum(axis=1) / x["V"].sum(axis=1)
        twice = float(np.sum(d * (tbar - x["T"][:, 2] + lat["t_lat"][:, 1])))
        assert old["ras:heat:residual"] - t["ras:heat:residual"] == pytest.approx(twice, rel=1e-9)
        assert twice > 0.9 * x["lag"] * 14.0
    assert abs(old["ras:heat:residual"]) > 40 * abs(t["ras:heat:residual"])
    assert abs(old["ras:heat:residual"]) > HEAT_RESIDUAL * heat_in / 2


def test_lateral_lag_terms():
    """The lag's water is the engine's own (the .bc##'s lateral water less its summary's), shared among the laterals
    whose hydraulics' rows differ from their .bc## in proportion to the difference, and none in a step where no row
    differs (the summary's printing); an inflow's lag at its own temperature, a withdrawal's at its cells' (the
    engine takes a withdrawal at the cell's temperature), and the same water at the cells' for the error's part."""
    from basinledger.coupling.hecras import cells_temperature, lateral_lag, water_error_heat
    q_bc = np.array([[2.0, -1.0, 5.0], [2.0, -1.0, 5.0]])
    q_rows = np.array([[1.0, -0.5, 5.0], [2.0, -1.0, 5.0 * (1 + 1e-7)]])    # step 2: no lag (single precision)
    t_lat = np.array([[10.0, 99.0, 50.0], [10.0, 99.0, 50.0]])
    t_cells = np.array([[20.0, 30.0, 40.0], [21.0, 31.0, 41.0]])
    gap = np.array([45.0, 0.3])
    w, heat, at_cells = lateral_lag(gap, q_bc, q_rows, t_lat, t_cells)
    assert np.array_equal(w, [45.0, 0.0])
    assert heat == pytest.approx(30.0 * 10.0 + 15.0 * 30.0)          # 2:1 as the rows differ, 1.0 and 0.5 m3 s-1
    assert at_cells == pytest.approx(30.0 * 20.0 + 15.0 * 30.0)
    v, t = np.array([[1.0, 3.0, 2.0]]), np.array([[10.0, 20.0, 30.0]])
    assert cells_temperature(v, t, [[0, 1], [2]]).tolist() == [[17.5, 30.0]]
    # the error less the lag at the reach's mean, the lag at its cells
    assert water_error_heat(np.array([4.0]), v, t, np.array([1.0]), 25.0) == pytest.approx(3.0 * 130 / 6 + 25.0)


def _write_bc(path, laterals):
    """A minimal SI .bc## on one reach of four faces (RS 400, 300, 200, 100) and three cells, with each lateral's
    flow series and its temperature, as hecras_bmi.wq.layout reads one."""
    def series(label, pairs):
        return [label, f"{len(pairs):8d}", "".join(f"{d:20.8f}{v:12.7g}" for d, v in pairs)]
    rows = ["SI Units               =        T", "WQ Faces and Cells", "       4",
            " Face#  River           Reach           RS       FUpCell FUpJunc"]
    for k, rs in enumerate(("400", "300", "200", "100")):
        rows.append(f"{k + 1:6d}  {'Test River':16}{'Main':16}{rs:9}{0:6d}{0:8d}")
    rows += ["WQ Cell", "       3", "  Cell#  US Face DS Face"] + [f"{k + 1:8d}{k + 1:8d}{k + 2:8d}" for k in range(3)]
    rows += ["Boundary Conditions"]
    for loc, _, temp in laterals:
        rows += series(f"Water Temperature at: Test River Main {loc}", temp)
    rows += ["Lateral Boundary Conditions"]
    for loc, flow, _ in laterals:
        kind = "Uniform Lateral" if " - " in loc else "Point Lateral"
        rows += series(f"Lateral {kind}: Test River Main {loc}", flow)
    rows += ["Meteorological Datasets", "       0"]
    path.write_text("\n".join(rows) + "\n")


def test_laterals_as_the_engine_takes_them(tmp_path):
    """A lateral over several cells is read from the hydraulics' Flow Lateral rows, linear between them at each step's
    end, as the engine reads it; one within a single cell from the .bc## itself (HEC-RAS 7.0.1, found on Saline: the
    window's first hydraulics row is the window before's last, so a lateral that steps up at midnight comes in over
    the first output interval)."""
    import h5py
    from types import SimpleNamespace
    from hecras_bmi.wq import TS, Bc
    from basinledger.coupling.hecras import RasSlot
    (tmp_path / "wq").mkdir()
    _write_bc(tmp_path / "wq" / "T.bc01", [("400 - 200", [(0.0, 3.0), (1.0, 3.0)], [(0.0, 12.0), (1.0, 14.0)]),
                                           ("200", [(0.0, 0.5), (1.0, 0.5)], [(0.0, 30.0), (1.0, 30.0)])])
    rows = 25
    fl = np.zeros((rows, 4))
    fl[:, 0], fl[:, 1] = 1.5, 1.5          # the uniform lateral over faces 400 and 300: 3 m3 s-1 ...
    fl[0, 0], fl[0, 1] = 0.5, 0.5          # ... but 1 m3 s-1 in the first row (the window before's)
    fl[:, 2] = 0.5                         # the point lateral at 200
    fl[0, 2] = 0.1
    with h5py.File(tmp_path / "wq" / "T.p01.hdf", "w") as h:
        g = h.create_group(TS)
        g["Time"] = np.arange(rows) / 24.0
        g["Cross Sections/Flow Lateral"] = fl
        att = np.array([(b"Test River", b"Main", rs.encode(), b"") for rs in ("400", "300", "200", "100")],
                       dtype=[("River", "S16"), ("Reach", "S16"), ("Station", "S8"), ("Name", "S16")])
        g["Cross Sections/Cross Section Attributes"] = att
    slot = RasSlot.__new__(RasSlot)
    slot.bmi = SimpleNamespace(run_dir=str(tmp_path), project="T", plan="01")
    lat = slot._laterals_day(Bc.read(tmp_path / "wq" / "T.bc01"), 1440)
    ends = (np.arange(1440) + 1) * 60.0
    assert lat["cells"] == [[0, 1], [2]]
    assert np.allclose(lat["q_bc"][:, 0], 3.0) and np.allclose(lat["q_bc"][:, 1], 0.5)
    assert np.allclose(lat["q_rows"][:, 0], np.where(ends < 3600, 1.0 + 2.0 * ends / 3600, 3.0))
    assert np.array_equal(lat["q_rows"][:, 1], lat["q_bc"][:, 1])    # one cell: the .bc##'s, not the rows'
    assert np.allclose(lat["t_lat"][:, 0], 12.0 + 2.0 * ends / 86400)
    assert float(np.sum(lat["q_bc"] - lat["q_rows"]) * 60.0) == pytest.approx(2.0 * 60.0 * 29.5)   # 59 steps short


def test_heat_budget_first_day_unknown():
    """The engine writes no volume at its first window's start: the first day's stored heat and residual are NaN,
    reported, not checked."""
    from types import SimpleNamespace
    from basinledger.coupling.hecras import SURFACE, RasSlot
    from basinledger.ledger import Ledger
    import io
    x = _box(n=144)
    slot = RasSlot.__new__(RasSlot)
    slot.conservative = False
    slot.start = __import__("datetime").date(2025, 6, 24)
    slot.bmi = SimpleNamespace(get_value_ptr=lambda name: x["V"][-1])
    slot._v0, slot._t0 = None, x["t0"]
    slot._budget, slot._flux = io.StringIO(), io.StringIO()
    L = Ledger()
    path = {p: x["flux"] for p in SURFACE}
    eng = {"steps": 144, "dt": x["dt"], "volume": x["V"], "area": x["A"], "flow": x["Q"], "path": path,
           "summary": x["summary"], "upstream": x["t_up"]}
    slot._book_budget(L, 0, eng, x["T"], x["T"][-1], 1.0, 1.0)
    assert np.isnan(L.today("ras:heat:stored_change")) and np.isnan(L.today("ras:heat:residual"))
    assert np.isnan(L.today("ras:wq:water:stored_change"))
    L.zero("ras:heat:residual_excess", atol=0.0)
    L.close_day()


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


class _GageBmi:
    """A wrapper's flow gage inputs: what stands on each, and what was set."""
    def __init__(self, inputs):
        self.values = {v: np.array(x, float) for v, x in inputs.items()}
        self.set = {}

    def get_value_ptr(self, name):
        return self.values[name]

    def set_value(self, name, src):
        self.set[name] = np.array(src, float)


def _routed_slot(gages, values):
    from basinledger.coupling.hechms import Element, HmsSlot
    s = HmsSlot.__new__(HmsSlot)
    s.bmi, s.gages = _GageBmi(values), gages
    s.routes = {"hms:Src": Element("Source", "Src", None, gage="G-src"),
                "hms:Dv": Element("Diversion", "Dv", None, gage="G-dv")}
    return s


def test_hms_routes_set_their_own_inputs():
    """A source's route sets the sources' input and a specified diversion's its own; gages no route names keep what
    stands on them."""
    from basinledger.coupling.hechms import DEMAND, FLOW_IN
    from basinledger.units import DAY
    rt = type("Rt", (), {})()
    rt.req = {"hms:Src": 0.5 * DAY, "hms:Dv": 2.0 * DAY}
    s = _routed_slot({FLOW_IN: ["G-src", "G-own"], DEMAND: ["G-other", "G-dv"]},
                     {FLOW_IN: [9.0, 7.0], DEMAND: [3.0, 9.0]})
    s._set_routes(rt)
    assert s.bmi.set[FLOW_IN].tolist() == [0.5, 7.0] and s.bmi.set[DEMAND].tolist() == [3.0, 2.0]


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


@pytest.fixture(scope="module")
def hms_ras_gas():
    """HEC-HMS and HEC-RAS with a grid and AERMOD in one run (hms_ras_gas.toml): the campus's on-site gas plant
    (waterledger-models' GasPlantBmi under [grid] onsite) as AERMOD's sources."""
    pytest.importorskip("hechms_bmi")
    pytest.importorskip("hecras_bmi")
    pytest.importorskip("pypsa_bmi")
    pytest.importorskip("aermod_bmi")
    pytest.importorskip("waterledger_models.gas")
    from aermod_bmi.bmi import find_executable
    try:
        find_executable()
    except Exception:  # noqa: BLE001
        pytest.skip("no AERMOD with the exchange mode (aermod-bmi build)")
    _need_hms()
    _need_ras()
    return _run(EX / "hms_ras_gas.toml", "hec-hms-ras-gas")


@pytest.fixture(scope="module")
def hms_ras_air():
    """HEC-HMS and HEC-RAS with a grid and AERMOD in one run (hms_ras_air.toml): the campus's emergency diesels as a
    scheduled plant, AERMOD on a stack a unit."""
    pytest.importorskip("hechms_bmi")
    pytest.importorskip("hecras_bmi")
    pytest.importorskip("pypsa_bmi")
    pytest.importorskip("aermod_bmi")
    from aermod_bmi.bmi import find_executable
    try:
        find_executable()
    except Exception:  # noqa: BLE001
        pytest.skip("no AERMOD with the exchange mode (aermod-bmi build)")
    _need_hms()
    _need_ras()
    return _run(EX / "hms_ras_air.toml", "hec-hms-ras-air")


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
def test_on_site_gas_is_aermods_source_beside_hms_and_ras(hms_ras_gas):
    """[aermod] beside [hechms] and [hecras] on an on-site gas plant (docs/design/aermod-slot.md, "Beside the HEC
    slots"): every day's pairs close (the run stops otherwise); AERMOD emits what GasPlantBmi reported and the grid
    booked for it; its water comes from its utility and its blowdown goes to Butte Creek in HEC-RAS; HEC-HMS's
    diversion still delivers the campus's withdrawal."""
    b = hms_ras_gas
    assert b.hms is not None and b.ras is not None and b.aermod is not None
    emitted, booked = _t(b, "air:nox:emitted"), _t(b, "air:nox:booked")
    assert np.all(emitted > 0) and np.allclose(emitted, booked, rtol=1e-9)
    assert np.allclose(booked, _t(b, "grid:nox:gas") * 1000.0, rtol=1e-12)   # the on-site plant is the gas carrier
    assert np.all(_t(b, "air:nox:deposited") <= emitted) and np.all(_t(b, "air:nox:over") == 0)
    assert _t(b, "heat:onsite:electricity").sum() > 0
    assert np.allclose(_t(b, "heat:onsite:fuel"), _t(b, "heat:onsite:electricity") + _t(b, "heat:onsite:unsplit"),
                       rtol=1e-12)
    assert _t(b, "user:onsite:withdrawal").sum() > 0 and _t(b, "user:onsite:return").sum() > 0
    assert np.allclose(_t(b, "route:hms:Dv:delivered"), _t(b, "user:plant:withdrawal"), rtol=1e-9)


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
def test_aermod_runs_beside_hms_and_ras(hms_ras_air):
    """[aermod] beside [hechms] and [hecras] (docs/design/aermod-slot.md, 13): every day's pairs close (the run stops
    otherwise), AERMOD emits what the diesels booked, the water goes HEC-HMS to the user and on to HEC-RAS as without
    the air, and the diesels' electricity nets at the campus's bus."""
    b = hms_ras_air
    assert b.hms is not None and b.ras is not None and b.aermod is not None
    emitted, booked = _t(b, "air:nox:emitted"), _t(b, "air:nox:booked")
    assert np.allclose(emitted, booked, rtol=1e-9) and emitted[1] > emitted[0] > 0 and emitted[2] == 0
    assert np.allclose(booked, _t(b, "grid:scheduled:diesels:nox") * 1000.0, rtol=1e-12)
    assert np.all(_t(b, "air:nox:deposited") <= emitted)
    assert np.allclose(_t(b, "route:hms:Dv:delivered"), _t(b, "user:plant:withdrawal"), rtol=1e-9)
    assert np.allclose(_t(b, "grid:load:users:gross") - _t(b, "grid:load:users"), _t(b, "heat:diesels:electricity"),
                       rtol=1e-12)
    assert len(b.series["flow:ras:Fall River/Lower Reach/9.3"]) == len(b.series["conc:aermod:nox:fence"]) == b.days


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


# ---------- ET from ET gages (Specified ET) ----------
def _need_et():
    pytest.importorskip("hechms_bmi")
    _need_hms()
    if not (STAGED / "tifton_et" / "tifton.hms").exists():
        pytest.skip(f"HEC's samples aren't staged in {STAGED}: uv run python examples/hec/build.py")


@pytest.fixture(scope="module")
def hms_et():
    _need_et()
    return _run(EX / "hms_et.toml", "hec-hms-et")


def _native_et(folder: Path) -> dict:
    """The staged Specified ET project run natively by HEC-HMS, unbroken over its control (Sep 3 to 6, 1998): its
    rain gage on the run's hourly rain, written here (mm in each hour, at each hour's end), its ET gage on the
    project's own series (build.py: the daily CSV's mm / 24 in each hour). Its results by parameter, as read."""
    import csv

    from hechms_bmi.engine import Engine
    from hechms_bmi.project import Project, edit_file, hec_minutes
    out = folder / "tifton_et"
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(STAGED / "tifton_et", out)
    prj = Project.find(out)
    with open(EX / "weather" / "tifton.csv", newline="") as f:
        mm = [float(r["precipitation"]) for r in csv.DictReader(f)]
    t0 = dt.datetime(1998, 9, 3)
    path = "/NATIVE/GAGE38/PRECIP-INC//1HOUR/OBS/"
    run = "1970 simulation"
    with Engine(HMS_HOME, mounts=[out]) as eng:
        eng.write(out / "rain.dss", path, [hec_minutes(t0 + dt.timedelta(hours=h + 1)) for h in range(len(mm))], mm,
                  "MM", "PER-CUM")
        edit_file(prj.gage_file, "Gage", "Gage 38", {"Data Source Type": "External DSS", "Filename": "rain.dss",
                                                     "Pathname": path})
        eng.compute(prj.hms, run)
        want = {k: f"//{e}/{k.split(':')[1]}//1Hour/RUN:{run}/" for k, e in (
            ("out:FLOW", "Station I"), ("sub:FLOW", "74006"), ("sub:ET-POTENTIAL", "74006"),
            ("sub:ET-CANOPY", "74006"), ("sub:ET-SURFACE", "74006"))}
        got = eng.read(out / prj.run(run)["DSS File"], list(want.values()))
    return {k: got[p] for k, p in want.items()}


@pytest.mark.slow
def test_hms_et_is_the_native_run(hms_et, tmp_path):
    """The linked run, its ET gage fed each day from the daily reference ET CSV, against HEC-HMS's own unbroken run of
    the same project on the same ET series. The series HEC-HMS reads is the native one to the bit (times, values,
    units and type); the subbasin's potential ET (the gage's times its crop coefficient, 1.2) and its canopy's and
    surface's ET each day are the native run's but for the order of summing hours (1e-16 relative), and the outlet's
    flow at each day's end is the native run's to the bit."""
    from hechms_bmi.engine import Engine
    b = hms_et
    n = _native_et(tmp_path)
    mine = b.folder / "hechms" / "project"
    with Engine(HMS_HOME, mounts=[mine, STAGED / "tifton_et"]) as eng:
        (got,) = eng.read(mine / "basinledger_forcing.dss", ["/BASINLEDGER/PET/ET-POTENTIAL//1HOUR/FORCING/"]).values()
        (want,) = eng.read(STAGED / "tifton_et" / "et.dss", ["/NATIVE/PET/ET-POTENTIAL//1HOUR/OBS/"]).values()
    assert got == want
    inch, cfs = 0.0254, 0.028316846592
    area = b.hms.area[0]
    assert n["sub:ET-POTENTIAL"]["units"] == "IN" and n["out:FLOW"]["units"] == "CFS"
    pet = np.asarray(n["sub:ET-POTENTIAL"]["values"]).reshape(b.days, 24)
    assert np.all(pet == pet[:, :1])   # the day's value in every hour, times the crop coefficient
    assert np.allclose(pet[:, 0], [v / 24 * 1.2 / 25.4 for v in (4.37, 5.21, 3.93)], rtol=1e-15, atol=0)
    assert np.allclose(_t(b, "hms:et:74006:taken"), pet.sum(axis=1) * inch * area, rtol=1e-14, atol=0)
    assert np.allclose(_t(b, "hms:et:74006:set") * 1.2, _t(b, "hms:et:74006:taken"), rtol=1e-14, atol=0)
    actual = sum(np.asarray(n[f"sub:{k}"]["values"]).reshape(b.days, 24).sum(axis=1)
                 for k in ("ET-CANOPY", "ET-SURFACE"))
    assert np.allclose(_t(b, "hms:evaporation"), actual * inch * area, rtol=1e-14, atol=0)   # no ET-SOIL in Tifton
    assert _t(b, "hms:evaporation")[1] == _t(b, "hms:et:74006:taken")[1]   # the wet canopy at its potential
    q = np.asarray(n["out:FLOW"]["values"])[24::24] * cfs
    assert np.array_equal(np.asarray(b.series["flow:hms:Station I"], float), q)


def _hms_et_run(name: str, days: int, save: Path | None = None, restart: Path | None = None):
    from basinledger.driver import Basin
    os.environ.setdefault("HECHMS_HOME", str(HMS_HOME))
    cfg = C.load(EX / "hms_et.toml")
    cfg.run_folder, cfg.days = RUNS, days
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, restart=restart)
    try:
        b.run()
        b.write_outputs()
        if save is not None:
            b.save(save)
    finally:
        b.finalize()
    return b


@pytest.mark.slow
def test_hms_et_restart_is_the_unbroken_run():
    """Three days unbroken against one, saved, and two more from the saved state: the ledger (ET's books among it), the
    series and the summary, byte for byte."""
    import filecmp
    import json
    _need_et()
    a = _hms_et_run("restart-hms-et-unbroken", 3)
    _hms_et_run("restart-hms-et-first", 1, save=RUNS / "restart-hms-et-state")
    b = _hms_et_run("restart-hms-et-restarted", 3, restart=RUNS / "restart-hms-et-state")
    files = sorted(p.name for p in (a.folder / "outputs").glob("*"))
    assert {"ledger.csv", "series.csv", "summary.json"} <= set(files)
    for f in files:
        x, y = a.folder / "outputs" / f, b.folder / "outputs" / f
        if f == "summary.json":
            assert json.loads(x.read_text()) == json.loads(y.read_text())
        else:
            assert filecmp.cmp(x, y, shallow=False), f


@pytest.mark.slow
def test_hms_et_refused_without_its_gage(tmp_path):
    """A met model that reads an ET gage needs it from a daily reference ET series, and only it."""
    _need_et()
    from basinledger.driver import Basin
    os.environ.setdefault("HECHMS_HOME", str(HMS_HOME))
    shutil.copytree(EX / "weather", tmp_path / "weather")
    line = 'et = {"PET" = {file = "weather/tifton_eto.csv", column = "tifton"}}\n'
    for change, match in (((line, ""), r"et gives gages \[\]; the met model's subbasins read \['PET'\]"),
                          ((line, line.replace('"PET"', '"Other"')), r"et gives gages \['Other'\]")):
        p = tmp_path / "hms_et.toml"
        p.write_text((EX / "hms_et.toml").read_text().replace(*change))
        cfg = C.load(p)
        cfg.run_folder = tmp_path / "runs"
        with pytest.raises(ValueError, match=match):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                Basin(cfg, run="refused")


# ---------- an outlet split among routes by shares ----------
SPLIT = {"Station I": {"outfall:creek": 0.0343, "offsite:rest": 0.9657}}


def _hms_split_run(name: str, days: int = 3, save: Path | None = None, restart: Path | None = None):
    """hms_alone with Station I split 3.43% to the creek and the rest offsite."""
    from basinledger.driver import Basin
    os.environ.setdefault("HECHMS_HOME", str(HMS_HOME))
    cfg = C.load(EX / "hms_alone.toml")
    cfg.run_folder, cfg.days = RUNS, days
    cfg.hechms["outlets"] = SPLIT
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, restart=restart)
    try:
        b.run()
        b.write_outputs()
        if save is not None:
            b.save(save)
    finally:
        b.finalize()
    return b


@pytest.mark.slow
def test_hms_outlet_split_is_the_outlet(hms_alone):
    """Split by shares, HEC-HMS runs as unsplit (its outlet's volume and flow the same to the bit), each part is its
    share of the day's volume, the last what the others leave, and the parts delivered sum to the unsplit route's
    water, bit for bit, every day."""
    b = _hms_split_run("hec-hms-split")
    a = hms_alone
    out = _t(a, "hms:outlet:Station I")
    assert np.array_equal(_t(b, "hms:outlet:Station I"), out)
    assert np.array_equal(np.asarray(b.series["flow:hms:Station I"]), np.asarray(a.series["flow:hms:Station I"]))
    creek, rest = _t(b, "route:outfall:creek:delivered"), _t(b, "route:offsite:rest:delivered")
    assert np.array_equal(creek, out * 0.0343) and np.array_equal(rest, out - out * 0.0343)
    assert np.array_equal(creek + rest, _t(a, "route:outfall:creek:delivered"))
    assert np.array_equal(_t(b, "hms:outlet:Station I:to:outfall:creek"), creek)
    assert np.all(_t(b, "hms:outlet:Station I:split_residual") == 0)


@pytest.mark.slow
def test_hms_outlet_split_restart_is_the_unbroken_run():
    """Split by shares, three days unbroken against one, saved, and two more: every output byte for byte."""
    import filecmp
    import json
    pytest.importorskip("hechms_bmi")
    _need_hms()
    a = _hms_split_run("restart-hms-split-unbroken")
    _hms_split_run("restart-hms-split-first", 1, save=RUNS / "restart-hms-split-state")
    b = _hms_split_run("restart-hms-split-restarted", restart=RUNS / "restart-hms-split-state")
    files = sorted(p.name for p in (a.folder / "outputs").glob("*"))
    assert {"ledger.csv", "series.csv", "summary.json"} <= set(files)
    for f in files:
        x, y = a.folder / "outputs" / f, b.folder / "outputs" / f
        if f == "summary.json":
            assert json.loads(x.read_text()) == json.loads(y.read_text())
        else:
            assert filecmp.cmp(x, y, shallow=False), f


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


def _run_days(path: Path, name: str, days: int | None = None, budget: bool | None = None, subdaily=None):
    from basinledger.driver import Basin
    os.environ.setdefault("HECRAS_ENGINE", str(RAS_ENGINE))
    cfg = C.load(path)
    cfg.run_folder = RUNS
    if days is not None:
        cfg.days = days
    if budget is not None:
        cfg.hecras["temperature"]["budget"] = budget
    if subdaily is not None:
        cfg.hechms["subdaily"] = subdaily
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
    hecras-bmi's own unbroken run of the same plan and .bc##: every cell's hourly temperature within the daily windows'
    floor as measured (the engine reads each window's initial conditions as 8-character text): 0.007 C with HEC-RAS's
    own cell lengths (the study's check: 0.0068 C at most), 0.009 C with the channel's (0.0089 C, Dec 12, 2026), and
    the end state too."""
    import pandas as pd
    from hecras_bmi import HecRasBmi
    b = saline
    sub = pd.read_csv(b.folder / "hecras_temperature_subdaily.csv", index_col=0)
    run = b.folder / "unbroken"
    toml = run / "bmi.toml"
    run.mkdir(exist_ok=True)
    toml.write_text(f'plan = "{SALINE / "Saline.p01.tmp.hdf"}"\nengine = "{RAS_ENGINE}"\nrunner = "auto"\n'
                    f'run_dir = "{run / "run"}"\ntime_step = {b.days * 86400}\nthreads = 1\n\n[water_quality]\n'
                    f'bc = "{b.ras.bc_path}"\nstep = 60\nrunner = "parallels"\nvm = "Windows 11"\n'
                    f'cell_length = "{b.cfg.hecras["temperature"]["cell_length"]}"\n')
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
    floor = {"engine": 0.007, "channel": 0.009}[b.cfg.hecras["temperature"]["cell_length"]]
    state = pd.read_csv(b.folder / "hecras_temperature.csv", index_col=0).to_numpy()[-1]
    print(f"hourly: max {d.max():.5f} C, mean {d.mean():.6f} C; end state {np.max(np.abs(state - end)):.5f} C")
    assert d.max() <= floor and d.mean() <= 1e-3
    assert np.max(np.abs(state - end)) <= floor


@pytest.mark.slow
def test_saline_heat_books(saline):
    """No routes: every boundary's own heat in, the outlet's heat out onto its route, each from the engine's steps,
    the difference RAS's remainder; the outlet's series is the day's mean temperature above it, and the heat it
    leaves with is near it (flow-weighted, not time-weighted)."""
    b = saline
    heat_in, out, rem = _t(b, "ras:heat:in"), _t(b, "ras:heat:out"), _t(b, "ras:heat:remainder")
    assert np.allclose(heat_in, out + rem, rtol=1e-12)
    x = "Saline River/Campus-Maple/97"
    assert np.array_equal(out, _t(b, f"ras:outlet:{x}:heat"))
    assert np.array_equal(_t(b, "route:outfall:maple:heat_m3C"), out)
    t = np.asarray(b.series[f"temperature:ras:{x}"], float)
    assert np.all((t > 5) & (t < 35))
    # flow-weighted against time-weighted: 0.62 C apart at most, on Jul 27, 2025, as a storm's warm water rose
    assert np.all(np.abs(out / _t(b, f"ras:outlet:{x}") - t) < 1.0)


@pytest.mark.slow
def test_saline_heat_split(saline):
    """RAS's heat split every day after the first (whose start volume the engine doesn't write): in - out + surface
    + bed + the water error's heat - the change in stored heat is the residual, within its bound (decision 5.1); the
    surface is the sum of its five parts; the engine's water closes on its own summary; the bed is zero (Saline's
    sediment temperature is off). The bound holds as a share of the day's heat in."""
    from basinledger.coupling.hecras import HEAT_RESIDUAL, SURFACE
    b = saline
    k = {n: _t(b, f"ras:heat:{n}") for n in ("in", "out", "surface", "bed", "water_error", "stored_change",
                                              "residual", "residual_excess")}
    assert np.isnan(k["stored_change"][0]) and np.isnan(k["residual"][0])
    want = k["in"] - k["out"] + k["surface"] + k["bed"] + k["water_error"] - k["stored_change"]
    assert np.allclose(k["residual"][1:], want[1:], rtol=0, atol=1e-6 * np.max(k["in"]))
    assert np.all(np.abs(k["residual"][1:]) <= HEAT_RESIDUAL * k["in"][1:])
    assert np.all(k["residual_excess"][1:] == 0) and np.all(k["bed"] == 0)
    parts = sum(_t(b, f"ras:heat:surface:{p}") for p in SURFACE[1:])
    assert np.all(np.abs(k["surface"] - parts) <= _t(b, "ras:heat:surface:rounding_bound") + 1e-6)
    assert np.all(_t(b, "ras:wq:water:residual_excess")[1:] == 0)
    import pandas as pd
    budget = pd.read_csv(b.folder / "hecras_heat_budget.csv", index_col=0)
    assert len(budget) == b.days and np.allclose(budget["residual"][1:], k["residual"][1:], rtol=0, atol=0)
    flux = pd.read_csv(b.folder / "hecras_heat_flux.csv", index_col=0)
    assert flux.shape == (b.days, len(b.ras.cells))


@pytest.mark.slow
def test_saline_budget_changes_no_temperature():
    """The budget's output (every step, the heat terms, the summary) changes nothing the engine computes: three days
    with it off and on, every hour at every cell and each day's end state bit-identical."""
    _need_saline()
    import pandas as pd
    a = _run_days(EX / "saline_baseline.toml", "saline-budget-off", days=3, budget=False)
    on = _run_days(EX / "saline_baseline.toml", "saline-budget-on", days=3)
    for f in ("hecras_temperature_subdaily.csv", "hecras_temperature.csv"):
        x, y = (pd.read_csv(r.folder / f, index_col=0) for r in (a, on))
        assert list(x.index) == list(y.index) and np.array_equal(x.to_numpy(), y.to_numpy())
    assert not (a.folder / "hecras_heat_budget.csv").exists()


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


@pytest.mark.slow
def test_saline_intake_takes_its_water_and_heat():
    """A made-up intake draws 0.043 m3 s-1 from the campus lateral (half of yesterday's flow above it at most): nothing
    the first day, which has no yesterday; then what HEC-RAS took through the lateral, held to the limit, the user
    scaled by it; its heat out at its cell's temperature on the engine's steps, in RAS's heat out, the heat split still
    within its bound; and Maple Rd's water down by what was taken, after the first day's travel, against the
    baseline's first week."""
    _need_saline()
    b = _run_days(EX / "saline_intake.toml", "saline-intake", days=7)
    r = "route:ras:intake:"
    want, got = _t(b, r + "requested"), _t(b, r + "delivered")
    assert got[0] == 0 and _t(b, r + "limited")[0] == want[0]
    assert np.allclose(want, got + _t(b, r + "shortfall"), rtol=0, atol=1e-9)
    # within its limit, but for HEC-RAS's rounding of the rate
    assert np.all(got - _t(b, r + "allowed") <= np.abs(_t(b, r + "rounding")) + 1e-9)
    assert np.all(_t(b, r + "rounding_excess") == 0)
    assert np.allclose(_t(b, "user:intake:delivered"), got, rtol=1e-6, atol=1e-6)
    heat = _t(b, r + "heat_m3C")
    t = heat[1:] / got[1:]
    assert np.all((t > 10) & (t < 35)) and np.allclose(heat, _t(b, "ras:heat:withdrawn"))
    assert np.all(_t(b, "ras:heat:residual_excess")[1:] == 0) and np.all(_t(b, "ras:wq:water:residual_excess")[1:] == 0)
    base = _run_days(EX / "saline_baseline.toml", "saline-baseline-week", days=7)
    less = _t(base, "ras:outflow") - _t(b, "ras:outflow")
    print("intake: delivered", got, "Maple Rd less", less)
    assert 0 < less[1] < got[1]   # the first day's water reaches Maple Rd in part (the reach's travel and storage)
    assert np.allclose(less[2:], got[2:], rtol=0.05)   # after it, each day's within 5% (3.3% at most on Jun 27-30)


@pytest.mark.slow
def test_saline_hms_hands_its_hours_to_ras():
    """HEC-HMS's headwater above the Saline reach hands HEC-RAS its hourly points, with the dewatering returned at the
    top at 11 C: the points HEC-RAS read are HEC-HMS's plus the dewatering's rate, to the .b##'s eight characters; the
    route's water closes with its rounding and shape, each within its bound; the heat sent is taken but for the
    points' rounding and the mix between points; and HEC-HMS itself runs the same with the link daily."""
    import pandas as pd
    _need_saline()
    pytest.importorskip("hechms_bmi")
    if not HMS_HOME.exists():
        pytest.skip(f"no HEC-HMS at {HMS_HOME} (set HECHMS_HOME)")
    if not (STAGED / "saline_hms" / "saline_hw.hms").exists():
        pytest.skip(f"the Saline HEC-HMS project isn't staged in {STAGED}: uv run python examples/hec/saline/build_hms.py")
    os.environ.setdefault("HECHMS_HOME", str(HMS_HOME))
    path = EX / "saline_hms_dewatering.toml"
    b = _run_days(path, "saline-hms-dewatering", days=4)
    r = "route:ras:top:"
    want, got, rnd, shape = (_t(b, r + k) for k in ("requested", "delivered", "rounding", "shape"))
    assert np.allclose(want, got + rnd + shape, rtol=0, atol=1e-9)
    assert np.all(_t(b, r + "rounding_excess") == 0) and np.all(_t(b, r + "shape_excess") == 0)
    rate = _t(b, "user:dewatering:return")[0] / 86400
    assert np.allclose(want, _t(b, "hms:outlet:HW") + rate * 86400, rtol=1e-12)
    pts = pd.read_csv(b.folder / "hecras_boundaries_subdaily.csv")
    assert len(pts) == 4 * 25
    q = pts["flow:ras:top"].to_numpy()
    assert np.all(q > rate) and q.std() > 0   # HEC-HMS's water on top of the dewatering's, changing over the day
    sent, taken, hr, mix = (_t(b, r + k) for k in ("heat_sent", "heat_taken", "heat_rounding", "heat_mix"))
    assert np.allclose(sent, taken + hr + mix, rtol=0, atol=1e-6)
    assert np.all(_t(b, r + "heat_rounding_excess") == 0) and np.all(np.abs(mix) < 1e-6 * sent)
    t = pts["temperature:ras:top"].to_numpy()
    assert np.all((t > 11) & (t < 30))
    d = _run_days(path, "saline-hms-dewatering-daily", days=4, subdaily=[])
    assert np.array_equal(_t(d, "hms:outlet:HW"), _t(b, "hms:outlet:HW"))
    assert np.allclose(_t(d, r + "delivered"), got, rtol=1e-5)


@pytest.mark.slow
def test_saline_hms_split_by_shares():
    """HEC-HMS's headwater split 70/30 between the top of the reach and a lateral, each part as HEC-HMS's hourly points
    times its share: HEC-HMS runs as unsplit (its outlet to the bit), the parts' volumes sum to it bit for bit and
    to the unsplit top's request, each route's points are HEC-HMS's times its share (as HEC-RAS read them: eight
    characters), each route closes with its rounding and shape within their bounds (the run stops otherwise), and each
    part takes its boundary's own water temperature."""
    import pandas as pd
    _need_saline()
    _need_saline_hms("hms")
    os.environ.setdefault("HECHMS_HOME", str(HMS_HOME))
    s = _run_days(EX / "saline_hms_split.toml", "saline-hms-split", days=4)
    u = _run_days(EX / "saline_hms.toml", "saline-hms-unsplit", days=4)
    out = _t(s, "hms:outlet:HW")
    assert np.array_equal(out, _t(u, "hms:outlet:HW"))
    top, lat = _t(s, "route:ras:top:requested"), _t(s, "route:ras:lateral:requested")
    assert np.array_equal(top, out * 0.7) and np.array_equal(top + lat, out)
    assert np.array_equal(top + lat, _t(u, "route:ras:top:requested"))
    for r in ("top", "lateral"):
        k = f"route:ras:{r}:"
        assert np.allclose(_t(s, k + "requested"),
                           _t(s, k + "delivered") + _t(s, k + "rounding") + _t(s, k + "shape"), rtol=0, atol=1e-9)
        assert np.all(_t(s, k + "rounding_excess") == 0) and np.all(_t(s, k + "shape_excess") == 0)
    ps = pd.read_csv(s.folder / "hecras_boundaries_subdaily.csv")
    pu = pd.read_csv(u.folder / "hecras_boundaries_subdaily.csv")
    assert len(ps) == len(pu) == 4 * 25
    q = pu["flow:ras:top"].to_numpy()
    assert np.allclose(ps["flow:ras:top"], 0.7 * q, rtol=1e-6) and np.allclose(ps["flow:ras:lateral"], 0.3 * q, rtol=1e-6)
    assert np.allclose(ps["temperature:ras:top"], pu["temperature:ras:top"], rtol=0, atol=1e-9)   # the top's own
    t = ps["temperature:ras:lateral"].to_numpy()
    assert np.all((t > 5) & (t < 35))


# ---------- saving and restarting on Saline (docs/design/hec-slots.md, "Saving and restarting") ----------
def _hec_run(path: Path, name: str, days: int, cell_length: str, save: Path | None = None,
             restart: Path | None = None, plan: Path | None = None, project: Path | None = None):
    from basinledger.driver import Basin
    os.environ.setdefault("HECRAS_ENGINE", str(RAS_ENGINE))
    os.environ.setdefault("HECHMS_HOME", str(HMS_HOME))
    cfg = C.load(path)
    cfg.run_folder, cfg.days = RUNS, days
    cfg.hecras["temperature"]["cell_length"] = cell_length
    if plan is not None:
        cfg.hecras["plan"] = str(plan)
    if project is not None:
        cfg.hechms["project"] = str(project)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, restart=restart)
    try:
        b.run()
        b.write_outputs()
        if save is not None:
            b.save(save)
    finally:
        b.finalize()
    return b


def _same_files(a: Path, b: Path) -> list[str]:
    """Every output file of run ``a`` against run ``b``'s, byte for byte (summary.json as data); the ones that differ."""
    import filecmp
    import json
    files = sorted(p.relative_to(a) for p in [*a.glob("*.csv"), *(a / "outputs").glob("*")])
    assert len(files) >= 5
    bad = []
    for f in files:
        if not (b / f).exists():
            bad.append(str(f))
        elif not filecmp.cmp(a / f, b / f, shallow=False):
            if f.name != "summary.json" or json.loads((a / f).read_text()) != json.loads((b / f).read_text()):
                bad.append(str(f))
    return bad


def _need_saline_hms(example: str):
    if "hms" in example:
        pytest.importorskip("hechms_bmi")
        if not HMS_HOME.exists():
            pytest.skip(f"no HEC-HMS at {HMS_HOME} (set HECHMS_HOME)")
        if not (STAGED / "saline_hms" / "saline_hw.hms").exists():
            pytest.skip(f"the Saline HEC-HMS project isn't staged in {STAGED}: uv run python "
                        "examples/hec/saline/build_hms.py")


@pytest.mark.slow
@pytest.mark.parametrize("example", ["saline_baseline", "saline_dewatering", "saline_intake", "saline_hms_dewatering",
                                     "saline_hms_split"])
@pytest.mark.parametrize("cell_length", ["engine", "channel"])
def test_saline_restart_is_the_unbroken_run(example, cell_length):
    """Four days unbroken against two, saved, and two more from the saved state: every output file byte for byte (the
    ledger, the series, the summary and every HEC-RAS file), with the water quality engine's cell length either way;
    on the baseline, a user returning to RAS, an intake held to yesterday's flow, and HEC-HMS handing RAS its hours
    with the dewatering mixed in at each."""
    _need_saline()
    _need_saline_hms(example)
    tag = f"restart-{example}-{cell_length}"
    a = _hec_run(EX / f"{example}.toml", f"{tag}-unbroken", 4, cell_length)
    _hec_run(EX / f"{example}.toml", f"{tag}-first", 2, cell_length, save=RUNS / f"{tag}-state")
    b = _hec_run(EX / f"{example}.toml", f"{tag}-restarted", 4, cell_length, restart=RUNS / f"{tag}-state")
    assert _same_files(a.folder, b.folder) == []


@pytest.mark.slow
@pytest.mark.parametrize("cell_length", ["engine", "channel"])
def test_saline_restart_to_a_later_end(cell_length):
    """Saved after 3 days on the plan and HEC-HMS control ending Jul 1 (7 days; not at their last window), continued on
    the whole plan and control to day 8: every output file is the unbroken 8 days' on the whole plan, byte for byte."""
    _need_saline()
    _need_saline_hms("hms")
    plan = STAGED / "saline_until_20250701" / "p01" / "Saline.p01.tmp.hdf"
    project = STAGED / "saline_hms_until_20250701" / "saline_hw.hms"
    if not plan.exists() or not project.exists():
        pytest.skip("the Saline plan and HEC-HMS control ending Jul 1 aren't staged: examples/hec/saline/build.py "
                    "--end 2025-07-01 and build_hms.py --end 2025-07-01")
    tag = f"restart-later-{cell_length}"
    ex = EX / "saline_hms_dewatering.toml"
    a = _hec_run(ex, f"{tag}-unbroken", 8, cell_length)
    _hec_run(ex, f"{tag}-first", 3, cell_length, save=RUNS / f"{tag}-state", plan=plan, project=project)
    b = _hec_run(ex, f"{tag}-restarted", 8, cell_length, restart=RUNS / f"{tag}-state")
    assert _same_files(a.folder, b.folder) == []

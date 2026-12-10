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


def test_ras_outflow_goes_somewhere(tmp_path):
    with pytest.raises(ValueError, match="nothing leaves silently"):
        C.load(_write(tmp_path, BASE + '[hecras]\nplan = "p.tmp.hdf"\nengine = "/e"\n'))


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

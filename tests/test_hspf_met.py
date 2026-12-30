"""HSPF on the run's forcing (coupling/hspf_met.py; docs/design/hspf-slot.md, choice 1).

The config's and the UCI's refusals run anywhere. The runs need hspf-bmi's HSPF build, as tests/test_hspf.py does, and
skip without it. What they hold, on TEST10WX (TEST10 with every weather input in a WDM file the slot writes): HSPF reads
the forcing every day, for every input, segment and reach hspf-bmi reports; the run stops where it reads anything else;
weighted gages and a daily reference ET go in; and a restart is the unbroken run to the byte.
"""

from __future__ import annotations

import importlib.util
import os
import warnings
from pathlib import Path

import numpy as np
import pytest

from basinledger import compose, reweather
from basinledger import config as C
from basinledger.coupling import hspf_met as HM
from conftest import ROOT, RUNS
from test_hspf import BASE, _build, _write
from test_hspf_restart import _same_outputs

EX = ROOT / "examples" / "hspf"


def _module():
    spec = importlib.util.spec_from_file_location("hspf_example_build", EX / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


X = _module()
MET = {n: "forcing:basin" for n in range(11, 18)}


# ---------- the config, anywhere ----------
def _config(tmp_path, hspf="", forcing='[forcing]\nbasin = "w.csv"\n'):
    return C.load(_write(tmp_path, BASE + hspf + forcing))


def test_config_reads_met(tmp_path):
    cfg = _config(tmp_path, 'met_file = "WDM2"\nmet = {11 = "forcing:basin", 12 = {file = "et.csv", column = "b"}}\n')
    assert cfg.hspf["met"] == {11: "forcing:basin", 12: {"file": tmp_path / "et.csv", "column": "b"}}
    assert [(ln["from"], ln["to"]) for ln in compose.links(cfg) if ln["carries"] == "weather"] == [
        ("forcing:basin", "hspf"), ("file:et.csv", "hspf")]


@pytest.mark.parametrize("hspf, match", [
    ("", r"\[forcing\] beside \[hspf\] needs \[hspf\] met"),
    ('met = {11 = "forcing:basin"}\n', "met and met_file go together"),
    ('met_file = "WDM2"\n', "met and met_file go together|needs .hspf. met"),
    ('met_file = "test.wdm"\nmet = {11 = "forcing:basin"}\n', "met and met_file go together"),
    ('met_file = "WDM2"\nmet = {11 = "forcing:town"}\n', r"isn't a \[forcing\] place"),
    ('met_file = "WDM2"\nmet = {PREC = "forcing:basin"}\n', "isn't a dataset's number"),
    ('met_file = "WDM2"\nmet = {11 = "w.csv"}\n', r"a \[forcing\] place, "),
])
def test_config_refusals(tmp_path, hspf, match):
    with pytest.raises(ValueError, match=match):
        _config(tmp_path, hspf)


# ---------- the UCI, anywhere ----------
OWN = X.entry(140, "CLND", "ENGL", "", "SAME", "RCHRES   1     EXTNL  COLIND", "WDM")


def _uci(tmp_path, entries=X.WEATHER, more=(OWN,), files="WDM2       23   forcing.wdm", blocks=""):
    p = tmp_path / "wx.uci"
    p.write_text("\n".join(["FILES", "WDM        21   test.wdm", files, "END FILES", blocks, "EXT SOURCES",
                            *(X.entry(*e) for e in entries), *more, "END EXT SOURCES", ""]))
    return p


def test_the_entries_say_what_each_dataset_is(tmp_path):
    m = HM.read_met(_uci(tmp_path), "WDM2", MET)
    assert m.path == "forcing.wdm"
    assert m.datasets[11] == ("PREC", "precipitation", True) and m.datasets[16] == ("DEWP", "dewpoint", False)
    assert m.reads["RCHRES", "POTEV"] == {n: [(12, float(np.float32(0.7)))] for n in range(1, 6)}
    assert set(m.reads["PERLND", "AIRTMP"]) == {1}


def _but(of, **kw):
    """WEATHER with dataset ``of``'s first entry changed."""
    out, keys = list(X.WEATHER), ("n", "name", "units", "factor", "tran", "target")
    i = next(i for i, e in enumerate(out) if e[0] == of)
    out[i] = tuple(({**dict(zip(keys, out[i])), **kw}).values())
    return out


@pytest.mark.parametrize("kw, match", [
    ({"entries": _but(11, factor="1.1")}, "PERLND 1 PREC: its factors sum to 1.1"),
    ({"entries": _but(12, factor="-0.7")}, "its factor is -0.7"),
    ({"entries": _but(13, units="ENGL")}, "dataset 13 is also read as ATMP, air temperature in ENGL"),
    ({"entries": _but(17, n=18)}, "met has no 18"),
    ({"entries": [e for e in X.WEATHER if e[0] != 14]}, r"met \[14\]: no EXT SOURCES entry reads"),
    ({"more": (X.entry(39, "PREC", "ENGL", "", "SAME", "PERLND   2     EXTNL  PREC", "WDM"),)},
     "precipitation from WDM1, not the run's forcing"),
    ({"more": (OWN.replace("WDM ", "WDM2", 1),)}, "WDM2 holds the run's weather alone"),
    ({"files": "WDM3       23   forcing.wdm"}, "FILES block has no WDM2"),
    ({"files": "WDM2       23   ../forcing.wdm"}, "give its name alone"),
    ({"blocks": "\n".join(("NETWORK", X.entry(1, "OUTPUT", "", "", "SAME", "PERLND   1     EXTNL  PREC", "GENER"),
                           "END NETWORK"))},
     "weather from another operation"),
])
def test_the_uci_refusals(tmp_path, kw, match):
    with pytest.raises(HM.HspfWeather, match=match):
        HM.read_met(_uci(tmp_path, **kw), "WDM2", MET)


def test_a_daily_csv_is_potential_et_alone(tmp_path):
    with pytest.raises(HM.HspfWeather, match="met 11 is a daily reference ET CSV and the UCI reads it as precip"):
        HM.read_met(_uci(tmp_path), "WDM2", MET | {11: {"file": tmp_path / "et.csv", "column": "b"}})


def test_dewpoint():
    t = np.array([-10.0, 0.0, 25.0])
    assert np.allclose(HM.dewpoint(t, np.full(3, 100.0)), t, atol=1e-12)
    assert np.allclose(HM.dewpoint(t, np.full(3, 105.0)), t, atol=1e-12)
    assert HM.dewpoint(np.array([25.0]), np.array([50.0]))[0] == pytest.approx(13.86, abs=0.02)   # the usual table's


# ---------- TEST10WX ----------
@pytest.fixture(scope="module")
def staged(tmp_path_factory):
    pytest.importorskip("hspf_bmi")
    build = _build()
    if build is None:
        pytest.skip("no HSPF build (hspf-bmi build, or set HSPFBMI_HOME)")
    os.environ.setdefault("HSPFBMI_HOME", str(build))
    dest = X.stage(tmp_path_factory.mktemp("hspf") / "standard", build)
    X.weathered(dest)
    return dest


def _run(staged, name, days, uci="TEST10WX.UCI", met=None, spoil=None, save=None, restart=None, places=None):
    from basinledger.driver import Basin
    os.environ["BASINLEDGER_CACHE"], was = str(staged.parent), os.environ.get("BASINLEDGER_CACHE")
    try:
        cfg = C.load(EX / "hspf_forcing.toml")
    finally:
        os.environ.pop("BASINLEDGER_CACHE") if was is None else os.environ.update(BASINLEDGER_CACHE=was)
    cfg.hspf["uci"] = staged / uci
    cfg.hspf["met"] |= met or {}
    cfg.forcing.update({"basin": staged / "forcing.csv"} | (places or {}))
    cfg.run_folder, cfg.days = RUNS, days
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, restart=restart)
    try:
        if spoil:
            spoil(b)
        b.run()
        b.write_outputs()
        if save:
            b.save(save)
    finally:
        b.finalize()
    return b


@pytest.mark.slow
def test_hspf_reads_the_forcing(staged):
    """120 days (the check runs each day), and what the reaches' surfaces and the segments took is the CSV's rain."""
    seen = []

    def watch(b):
        w, check = b.hspf.weather, b.hspf.weather.check
        w.check = lambda get, numbers, d: (check(get, numbers, d), seen.append(
            get("channel_water_surface_water__precipitation_leq-volume_flux")[4] * 86400e3))
    _run(staged, "hspf-forcing", 120, spoil=watch)
    rows = [ln.split(",") for ln in (staged / "forcing.csv").read_text().splitlines()[1:]]
    rain = np.array([float(r[1]) for r in rows[:120 * 24]]).reshape(120, 24).sum(axis=1)
    assert rain.max() > 5 and np.allclose(seen, rain, rtol=HM.RTOL, atol=1e-6)
    assert not (staged / "forcing.wdm").exists()    # the study's folder is left as it was
    assert (RUNS / "hspf-forcing" / "hspf" / "model" / "forcing.wdm").is_file()


@pytest.mark.slow
@pytest.mark.parametrize("n, inputs", [(11, "precipitation"), (12, "potential ET"), (13, "air temperature"),
                                       (14, "wind"), (15, "solar radiation"), (16, "dewpoint"), (17, "cloud cover")])
def test_the_run_stops_on_other_weather(staged, n, inputs):
    def spoil(b):   # after the file is written: the forcing the check holds HSPF to is 1% other
        b.hspf.weather.values[n] = b.hspf.weather.values[n] * 1.01
    with pytest.raises(HM.HspfWeather, match=f"1976-01-.*of {inputs}|1976-01-.*{inputs}"):
        _run(staged, "hspf-forcing-other", 20, spoil=spoil)


def _variant(staged, name, change):
    text = (staged / "TEST10WX.UCI").read_text()
    out = change(text)
    assert out != text
    (staged / name).write_text(out)
    return name


@pytest.mark.slow
def test_a_daily_reference_et(staged):
    """A daily CSV goes in as a daily dataset: DIV divides it over the day's steps, and SAME, which would give it to
    each of them, is stopped."""
    import datetime as dt
    et = staged / "et.csv"
    et.write_text("date,basin\n" + "".join(f"{dt.date(1976, 1, 1) + dt.timedelta(days=i)},{1 + i % 5}\n"
                                           for i in range(366)))
    met = {12: {"file": et, "column": "basin"}}
    div = _variant(staged, "TEST10DV.UCI", lambda t: t.replace("0.7SAME", "0.7DIV "))
    _run(staged, "hspf-forcing-et", 5, uci=div, met=met)
    with pytest.raises(HM.HspfWeather, match="PERLND 1 read 16.8.* mm of potential ET .* forcing gives 0.7"):
        _run(staged, "hspf-forcing-et-same", 5, met=met)


@pytest.mark.slow
def test_weighted_gages(staged):
    """Two places' rain on one segment, 0.6 of one and 0.4 of the other."""
    rows = [ln.split(",") for ln in (staged / "forcing.csv").read_text().splitlines()]
    (staged / "hill.csv").write_text("\n".join(
        ",".join([r[0], r[1] if i == 0 else f"{2 * float(r[1]):.2f}"]) for i, r in enumerate(rows)) + "\n")
    old = X.entry(11, "PREC", "METR", "", "SAME", "PERLND   1     EXTNL  PREC")
    two = "\n".join((X.entry(11, "PREC", "METR", "0.6", "SAME", "PERLND   1     EXTNL  PREC"),
                     X.entry(18, "PREC", "METR", "0.4", "SAME", "PERLND   1     EXTNL  PREC")))
    uci = _variant(staged, "TEST10W2.UCI", lambda t: t.replace(old, two))
    _run(staged, "hspf-forcing-gages", 20, uci=uci, met={18: "forcing:hill"}, places={"hill": staged / "hill.csv"})


@pytest.mark.slow
def test_weather_that_stops_before_the_uci_is_refused(staged):
    short = staged / "short.csv"
    short.write_text("\n".join((staged / "forcing.csv").read_text().splitlines()[:24 * 30 + 1]) + "\n")
    with pytest.raises(ValueError, match="the run needs every hour from 1976-01-01"):
        _run(staged, "hspf-forcing-short", 3, places={"basin": short})


@pytest.mark.slow
def test_restart_is_the_unbroken_run(staged):
    a = _run(staged, "hspf-forcing-unbroken", 3)
    _run(staged, "hspf-forcing-first", 1, save=RUNS / "hspf-forcing-state")
    b = _run(staged, "hspf-forcing-second", 3, restart=RUNS / "hspf-forcing-state")
    _same_outputs(a, b)

    def wetter(text):
        (staged / "wetter.csv").write_text(text.replace(",0.00,", ",0.10,", 1))
        return {"basin": staged / "wetter.csv"}
    with pytest.raises(HM.HspfWeather, match="isn't the one the state in"):
        _run(staged, "hspf-forcing-second", 3, restart=RUNS / "hspf-forcing-state",
             places=wetter((staged / "forcing.csv").read_text()))


@pytest.mark.slow
def test_the_weather_can_be_changed_for_every_model(staged, tmp_path):
    """reweather: HSPF's weather is the [forcing] place's, so new weather for it moves HSPF."""
    text = (EX / "hspf_forcing.toml").read_text().replace("{cache}/hspf/standard", staged.as_posix())
    (tmp_path / "run.toml").write_text(text)
    assert [(s["name"], s["shared"]) for s in reweather.sources(tmp_path / "run.toml")] == [("basin", True)]
    (tmp_path / "new").mkdir()
    (tmp_path / "new" / "basin.csv").write_bytes((staged / "forcing.csv").read_bytes())
    out = reweather.use(tmp_path / "run.toml", tmp_path / "new", tmp_path / "moved.toml")
    assert C.load(out["config"]).forcing["basin"] == tmp_path / "weather" / "moved" / "basin.csv"
    assert Path(out["config"]).is_file()

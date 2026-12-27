"""HSPF through hspf-bmi (coupling/hspf.py; docs/design/hspf-slot.md).

The config's refusals and the UCI's reading run anywhere, on small UCIs written here. The run needs hspf-bmi's HSPF
build ($HSPFBMI_HOME, hspf-bmi's own home, or ~/repos/hspf-bmi/build), with RESPEC's standard tests in its source;
without it, it skips. TEST10 (366 days, hourly) is staged by examples/hspf/build.py's own code and run once.

What they hold: HSPF run a step at a time through the slot writes every file it writes run unbroken by hspf-bmi, to
the byte; every day's pairs close (the run stops otherwise), each within its stated bound; the outlet's day's mean
outflow is the one HSPF's own plot file prints for it; what goes to the outlet's route and to the deep route is what
HSPF gave.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import os
import warnings
from pathlib import Path

import numpy as np
import pytest

from basinledger import config as C
from basinledger.coupling import hspf as H
from conftest import ROOT, RUNS

EX = ROOT / "examples" / "hspf"
EXE = ".exe" if os.name == "nt" else ""
CFT = 0.3048 ** 3   # m3 per ft3


def _build() -> Path | None:
    """hspf-bmi's build, as examples/hspf/build.py looks for it."""
    try:
        from hspf_bmi.build import home
    except ImportError:
        return None
    for b in (home(), Path.home() / "repos" / "hspf-bmi" / "build"):
        if (b / "stock" / f"hspf{EXE}").is_file() and (b / "step" / f"hspf{EXE}").is_file():
            return b
    return None


# ---------- the config, anywhere ----------
BASE = """name = "hspf-test"
[run]
folder = "runs"
start = 1976-01-01
days = 3

[hspf]
uci = "model/TEST10.UCI"
outlets = {5 = "outfall:creek"}
"""


def _write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "basin.toml"
    p.write_text(text)
    return p


def test_config_reads_the_slot(tmp_path):
    cfg = C.load(_write(tmp_path, BASE + 'deep = "offsite:deep"\nreaches = [1]\n'))
    assert cfg.hspf["uci"] == tmp_path / "model" / "TEST10.UCI"
    assert cfg.hspf["outlets"] == {5: "outfall:creek"} and cfg.hspf["deep"] == "offsite:deep"
    assert cfg.hspf["reaches"] == [1] and cfg.hspf["hspf"] is None
    assert cfg.surface is None and cfg.models == ["hspf"]


@pytest.mark.parametrize("extra, match", [
    ('[swatplus]\nproject = "x"\n', r"beside \[swatplus\] isn't built"),
    ('[modflow6]\nworkspace = "x"\n', r"beside \[modflow6\] isn't built"),
    ('[forcing]\nfarm = "w.csv"\n', r"beside \[forcing\] isn't built"),
])
def test_config_refuses_what_isnt_built_beside_it(tmp_path, extra, match):
    with pytest.raises(ValueError, match=match):
        C.load(_write(tmp_path, BASE + extra))


@pytest.mark.parametrize("change, match", [
    (('outlets = {5 = "outfall:creek"}', 'outlets = {5 = "hms:x"}'), "outfall: or offsite: route"),
    (('outlets = {5 = "outfall:creek"}', 'outlets = {five = "outfall:creek"}'), "isn't a reach's number"),
    (('outlets = {5 = "outfall:creek"}', ""), "outlets maps each reach"),
    (('uci = "model/TEST10.UCI"', ""), "needs uci"),
    (('uci = "model/TEST10.UCI"', 'uci = "model/TEST10.UCI"\nstep = 3600'), r"unknown settings \['step'\]"),
    (('outlets = {5 = "outfall:creek"}', 'outlets = {5 = "outfall:creek"}\nreaches = ["1"]'), "reaches lists"),
])
def test_config_refusals(tmp_path, change, match):
    with pytest.raises(ValueError, match=match):
        C.load(_write(tmp_path, BASE.replace(*change)))


# ---------- the UCI, anywhere ----------
def _row(*fields: tuple[int, str]) -> str:
    """A UCI line with each text starting at its column (1-based), as HSPF's fixed formats lay them out."""
    out = ""
    for col, text in fields:
        out = out.ljust(col - 1) + text
    return out


def _uci(*, mfact="0.0833333", vle="0", deepfr="0.0", schematic=(), masslinks=(), extra="", indelt="01:00",
         start="1976/01/01 00:00", end="1976/01/03 24:00") -> str:
    """One PERLND (6,000 acres) and one IMPLND (3,000) draining to reach 1, whose two exits go to reaches 2 and 3,
    which both drain to reach 4: TEST10's shape, cut down."""
    sch = [_row((1, "PERLND"), (10, "1"), (29, "6000."), (44, "RCHRES"), (53, "1"), (60, "1")),
           _row((1, "IMPLND"), (10, "1"), (29, "3000."), (44, "RCHRES"), (53, "4"), (60, "2")),
           _row((1, "RCHRES"), (10, "1"), (44, "RCHRES"), (53, "2"), (60, "3")),
           _row((1, "RCHRES"), (10, "1"), (44, "RCHRES"), (53, "3"), (60, "4")),
           _row((1, "RCHRES"), (10, "2"), (44, "RCHRES"), (53, "4"), (60, "5")),
           _row((1, "RCHRES"), (10, "3"), (44, "RCHRES"), (53, "4"), (60, "5")), *schematic]
    ml = {1: [_row((1, "PERLND"), (12, "PWATER"), (19, "PERO"), (29, mfact), (44, "RCHRES"), (59, "INFLOW"),
                   (66, "IVOL"))],
          2: [_row((1, "IMPLND"), (12, "IWATER"), (19, "SURO"), (29, "0.0833333"), (44, "RCHRES"), (59, "INFLOW"),
                   (66, "IVOL"))],
          3: [_row((1, "RCHRES"), (12, "OFLOW"), (26, "1"), (44, "RCHRES"), (59, "INFLOW"))],
          4: [_row((1, "RCHRES"), (12, "OFLOW"), (26, "2"), (44, "RCHRES"), (59, "INFLOW"))],
          5: [_row((1, "RCHRES"), (12, "ROFLOW"), (44, "RCHRES"), (59, "INFLOW"))]}
    for n, lines in masslinks:
        ml[n] = lines
    masslink = "\n".join(f"  MASS-LINK        {n}\n" + "\n".join(v) + f"\n  END MASS-LINK    {n}"
                         for n, v in ml.items())
    return f"""RUN

GLOBAL
  TEST10 cut down
  START       {start}  END    {end}
  RUN INTERP OUTPT LEVELS    1    0
END GLOBAL

OPN SEQUENCE
    INGRP              INDELT {indelt}
      PERLND       1
      IMPLND       1
      RCHRES       1
      RCHRES       2
      RCHRES       3
      RCHRES       4
    END INGRP
END OPN SEQUENCE

PERLND
  GEN-INFO
    <PLS ><-------Name------->        Unit-systems   Printer ***
{_row((5, "1"), (12, "FARM"), (45, "1"), (50, "1"), (55, "1"), (60, "0"))}
  END GEN-INFO
  PWAT-PARM1
{_row((5, "1"), (15, "0"), (55, vle))}
  END PWAT-PARM1
  PWAT-PARM3
    # -  # ***PETMAX    PETMIN    INFEXP    INFILD    DEEPFR    BASETP    AGWETP
{_row((5, "1"), (17, "40."), (27, "35."), (37, "2.0"), (47, "2.0"), (60 - len(deepfr) + 1, deepfr))}
  END PWAT-PARM3
END PERLND

IMPLND
  GEN-INFO
{_row((5, "1"), (12, "TOWN"), (40, "1"), (45, "1"), (50, "1"), (55, "0"))}
  END GEN-INFO
END IMPLND

RCHRES
  GEN-INFO
    RCHRES<-------Name------->Nexit   Unit Systems   Printer      ***
{_row((5, "1"), (11, "POND"), (35, "2"), (45, "1"), (50, "1"), (55, "1"), (60, "0"))}
{_row((1, "    2    4"), (11, "CREEK"), (35, "1"), (45, "1"), (50, "1"), (55, "1"), (60, "0"))}
  END GEN-INFO
{extra}
END RCHRES

SCHEMATIC
<-Volume->                  <--Area-->     <-Volume->  <ML#> ***
{chr(10).join(sch)}
END SCHEMATIC

MASS-LINK
{masslink}
END MASS-LINK

END RUN
"""


def _read(tmp_path, **kw) -> H.Uci:
    p = tmp_path / "test.uci"
    p.write_text(_uci(**kw))
    return H.read_uci(p)


def test_uci_reads_the_links(tmp_path):
    uci = _read(tmp_path)
    (p, i) = uci.land
    assert (p.kind, p.number, p.reach) == ("PERLND", 1, 1) and (i.kind, i.number, i.reach) == ("IMPLND", 1, 4)
    assert p.area == np.float32(6000.0) * H.ACRE and i.area == np.float32(3000.0) * H.ACRE
    # HSPF reads 0.0833333 as a REAL: the line passes 0.99999958 of the water, booked as lost
    (member, share), = p.members
    assert member == "PERO" and share == float(np.float32(0.0833333)) * 12 and abs(share - 1) < 5e-7
    assert {(ln.reach, ln.target, ln.exits) for ln in uci.reach_lines} == {(1, 2, (1,)), (1, 3, (2,)), (2, 4, None),
                                                                            (3, 4, None)}
    assert uci.nexits == {1: 2, 2: 1, 3: 1, 4: 1} and uci.outlets([1, 2, 3, 4]) == [4]
    # reach 1's exits go to 2 and 3, so what each took is checked together: hspf-bmi reports a reach's whole outflow
    assert H.groups(uci, [1, 2, 3, 4]) == [{1}, {2, 3}, {4}]
    assert uci.vle == {1: 0} and uci.deepfr == {1: 0.0}


@pytest.mark.parametrize("kw, match", [
    ({"mfact": "0.08"}, r"passes 0.96 of the water, not a unit conversion"),
    ({"masslinks": [(1, [_row((1, "PERLND"), (12, "PWATER"), (19, "PERO"), (29, "0.0833333"), (44, "RCHRES"),
                                (59, "INFLOW"), (66, "IVOL")),
                         _row((1, "PERLND"), (12, "PWATER"), (19, "SURO"), (29, "0.0833333"), (44, "RCHRES"),
                              (59, "INFLOW"), (66, "IVOL"))])]}, "carries a segment's whole outflow once"),
    ({"masslinks": [(5, [_row((1, "RCHRES"), (12, "ROFLOW"), (29, "0.5"), (44, "RCHRES"), (59, "INFLOW"))])]},
     "a factor on a reach's outflow makes or loses water"),
    ({"extra": "  HYDR-IRRIG\n" + _row((5, "1"), (15, "2"), (25, "0.0")) + "\n  END HYDR-IRRIG"}, "HYDR-IRRIG"),
])
def test_uci_refusals(tmp_path, kw, match):
    with pytest.raises(H.HspfRefused, match=match):
        _read(tmp_path, **kw)


def test_uci_refuses_an_exit_leaving_beside_one_passed_on(tmp_path):
    p = tmp_path / "test.uci"
    text = _uci()
    exit2 = _row((1, "RCHRES"), (10, "1"), (44, "RCHRES"), (53, "3"), (60, "4"))
    p.write_text(text.replace(exit2 + "\n", ""))   # exit 2 of reach 1 now leaves the model
    with pytest.raises(H.HspfRefused, match=r"RCHRES 1: its 2 exits are passed as \[1\]"):
        H.read_uci(p)


def test_uci_refuses_water_outside_schematic(tmp_path):
    p = tmp_path / "test.uci"
    net = _row((1, "PERLND"), (10, "1"), (12, "PWATER"), (19, "PERO"), (29, "500."), (44, "RCHRES"), (53, "2"),
               (59, "EXTNL"), (66, "IVOL"))
    p.write_text(_uci().replace("SCHEMATIC\n", f"NETWORK\n{net}\nEND NETWORK\n\nSCHEMATIC\n", 1))
    with pytest.raises(H.HspfRefused, match=r"NETWORK: .* water into RCHRES IVOL outside SCHEMATIC"):
        H.read_uci(p)


@pytest.mark.parametrize("kw, days, match", [
    ({}, 3, None),
    ({"start": "1976/01/02 00:00"}, 3, "the UCI starts 1976-01-02"),
    ({}, 4, "the run's 4 days need"),
    ({"vle": "2"}, 3, r"PERLND \[1\] use HSPF's IHM evapotranspiration option"),
    ({"indelt": "07:00"}, 3, "doesn't divide a day"),
])
def test_slot_refuses_before_starting_hspf(tmp_path, kw, days, match):
    pytest.importorskip("hspf_bmi")
    p = tmp_path / "test.uci"
    p.write_text(_uci(**kw))
    cfg = {"uci": p, "outlets": {4: "outfall:creek"}, "deep": None, "reaches": []}

    class Started(Exception):
        pass

    class NoHspf:   # HSPF as the slot would find it started, had the UCI passed its checks
        finalized = False

        def get_time_step(self):
            raise Started

        def finalize(self):
            self.finalized = True

    m = NoHspf()
    if match is None:
        with pytest.raises(Started):
            H.HspfSlot(cfg, dt.date(1976, 1, 1), days, tmp_path, None, bmi=m)
        assert m.finalized   # a start-up that stops doesn't leave HSPF running
        return
    with pytest.raises(ValueError, match=match):
        H.HspfSlot(cfg, dt.date(1976, 1, 1), days, tmp_path, None, bmi=m)
    assert not m.finalized


# ---------- TEST10 through Basin Ledger ----------
@pytest.fixture(scope="module")
def staged(tmp_path_factory):
    pytest.importorskip("hspf_bmi")
    build = _build()
    if build is None:
        pytest.skip("no HSPF build (hspf-bmi build, or set HSPFBMI_HOME)")
    spec = importlib.util.spec_from_file_location("hspf_example_build", EX / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    os.environ.setdefault("HSPFBMI_HOME", str(build))
    return mod.stage(tmp_path_factory.mktemp("hspf") / "standard", build)


@pytest.fixture(scope="module")
def test10(staged):
    from basinledger.driver import Basin
    cfg = C.load(EX / "hspf_alone.toml")
    cfg.hspf["uci"] = staged / "TEST10.UCI"
    cfg.run_folder = RUNS
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="hspf-alone")
    try:
        b.run()
    finally:
        b.finalize()
    return b


@pytest.mark.slow
def test_a_shared_run_takes_hspfs_files(staged, tmp_path):
    """The UCI and the data files beside it, in one .bl file, and the same numbers from the copy."""
    from basinledger import share
    text = (EX / "hspf_alone.toml").read_text().replace("{cache}/hspf/standard", staged.as_posix())
    (tmp_path / "run.toml").write_text(text)
    m = share.export(tmp_path / "run.toml", tmp_path / "a.bl", proof_days=3)
    share.open_(m["archive"], tmp_path / "theirs")
    assert (tmp_path / "theirs" / "models" / "hspf" / "TEST10.UCI").is_file()
    assert share.verify(tmp_path / "theirs")["result"] == "identical"


@pytest.fixture(scope="module")
def unbroken(staged, tmp_path_factory):
    """hspf-bmi's own run of the same UCI, unbroken: initialized and finalized, so HSPF runs START to END unpaused."""
    from hspf_bmi import HspfBmi
    d = tmp_path_factory.mktemp("unbroken")
    uci, run = (staged / "TEST10.UCI").as_posix(), (d / "run").as_posix()
    (d / "hspf.toml").write_text(f'uci = "{uci}"\nrun_dir = "{run}"\n')
    m = HspfBmi()
    m.initialize(str(d / "hspf.toml"))
    m.finalize()
    return d / "run"


@pytest.mark.slow
def test_hspf_through_the_slot_is_its_unbroken_run(staged, test10, unbroken):
    before = {p.name: p.read_bytes() for p in staged.iterdir()}
    written = sorted(p.name for p in unbroken.iterdir() if not p.name.startswith((".hspf-bmi", "hspf-bmi"))
                     and p.name != "error.fil" and before.get(p.name) != p.read_bytes())
    assert {"test10.out", "test10.ech", "test10.d66", "test10.p94", "test10.p95"} <= set(written)
    ran = RUNS / "hspf-alone" / "hspf" / "run"
    assert {f: (ran / f).read_bytes() == (unbroken / f).read_bytes() for f in written} == {f: True for f in written}


@pytest.mark.slow
def test_every_balance_closes_within_its_bound(test10):
    t = test10.ledger.table()
    assert len(t["hspf:in"]) == 366
    land = t["hspf:land:supply"] - (t["hspf:land:outflow"] + t["hspf:land:et"] + t["hspf:land:deep"]
                                    + t["hspf:land:store_change"])
    reaches = t["hspf:reaches:in"] - (t["hspf:reaches:outflow"] + t["hspf:reaches:evaporation"]
                                      + t["hspf:reaches:volume_change"])
    links = t["hspf:reaches:inflow"] - (t["hspf:links:from_land"] + t["hspf:links:from_reaches"])
    whole = t["hspf:in"] - (t["hspf:land:et"] + t["hspf:reaches:evaporation"] + t["hspf:land:deep"]
                            + t["hspf:land:store_change"] + t["hspf:reaches:volume_change"] + t["hspf:links:lost"]
                            + t["hspf:outlet:5"])
    # each within its bound, as measured on TEST10 (docs/design/hspf-slot.md, As built): the land 0.17 of its bound,
    # the links 0.04, the whole 0.14
    assert np.max(np.abs(land) / t["hspf:land:rounding"]) < 0.5
    assert np.max(np.abs(reaches) / t["hspf:reaches:rounding"]) < 0.5
    assert np.max(np.abs(links) / t["hspf:links:rounding"]) < 0.5
    assert np.max(np.abs(whole) / t["hspf:rounding"]) < 0.5
    for k in ("hspf:land:excess", "hspf:reaches:excess", "hspf:links:excess"):
        assert not t[k].any(), k
    # the year's water, m3: a real year's, and the factors' rounding a part in 2.4 million of the land's outflow
    assert t["hspf:land:supply"].sum() > 2e7 and t["hspf:land:et"].sum() > 1e7 and t["hspf:land:deep"].sum() > 3e5
    assert t["hspf:outlet:5"].sum() > 1e7 and t["hspf:reaches:precipitation"].sum() > 0
    assert 0 < t["hspf:links:lost"].sum() < 1e-6 * t["hspf:land:outflow"].sum()


@pytest.mark.slow
def test_the_outlet_is_what_hspf_prints(test10):
    """PLTGEN 1 (test10.p94) prints each day's mean of reach 1's and reach 5's ROVOL in ft3 s-1, 7 digits."""
    printed = np.array([[float(x) for x in ln.split()[6:8]] for ln in
                        (RUNS / "hspf-alone" / "hspf" / "run" / "test10.p94").read_text().splitlines()
                        if ln.startswith("SIMU  1976")]) * CFT
    t = test10.ledger.table()
    for j, r in enumerate((1, 5)):
        ours = np.array(test10.series[f"flow:hspf:{r}"])
        assert ours.shape == printed[:, j].shape == (366,)
        # the print's 7 digits, and each day's reach rounding
        tol = 5e-7 * np.abs(printed[:, j]) + t["hspf:reaches:rounding"] / 86400
        assert np.all(np.abs(ours - printed[:, j]) <= tol), np.max(np.abs(ours - printed[:, j]) / tol)
    assert np.allclose(np.array(test10.series["flow:hspf:5"]) * 86400, t["hspf:outlet:5"], rtol=1e-15)


@pytest.mark.slow
def test_routes_take_what_hspf_gave(test10):
    t = test10.ledger.table()
    assert np.array_equal(t["route:outfall:creek:requested"], t["hspf:outlet:5"])
    assert np.array_equal(t["route:outfall:creek:delivered"], t["hspf:outlet:5"])
    assert np.array_equal(t["route:offsite:deep:requested"], t["hspf:land:deep"])


@pytest.mark.slow
def test_a_save_is_refused(test10, tmp_path):
    with pytest.raises(NotImplementedError, match=r"saving a run with \[hspf\] isn't built"):
        test10.save(tmp_path / "saved")


def test_example_config_loads():
    cfg = C.load(EX / "hspf_alone.toml")
    assert cfg.hspf["outlets"] == {5: "outfall:creek"} and cfg.days == 366 and cfg.start == dt.date(1976, 1, 1)
    assert cfg.hspf["uci"] == C.cache_dir() / "hspf" / "standard" / "TEST10.UCI"

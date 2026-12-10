"""Calibration: tables, statistics, simulated values at observations, the forward model, parameters applied to
SWAT+ and MODFLOW 6, and PEST++ IES files."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest

from basinledger import calibration as K
from conftest import ROOT, RUNS


def test_statistics_on_known_values():
    obs = np.array([1.0, 2.0, 3.0, 4.0])
    assert K.nse(obs, obs) == 1.0
    assert K.nse(np.full(4, obs.mean()), obs) == pytest.approx(0.0)
    assert K.kge(obs, obs) == pytest.approx(1.0)
    assert K.pbias(obs * 1.1, obs) == pytest.approx(10.0)
    assert K.rmse(obs + 0.5, obs) == pytest.approx(0.5) and K.mean_error(obs - 0.25, obs) == pytest.approx(-0.25)
    assert K.log_nse(obs, obs) == 1.0


def test_tables(tmp_path):
    p = tmp_path / "parameters.csv"
    p.write_text("name,model,target,value,lower,upper,transform\nk,modflow6,npf.k:all,5,0.5,50,log\n")
    assert K.read_parameters(p)[0].transform == "log"
    p.write_text("name,model,target,value,lower,upper,transform\nk,modflow6,npf.k:all,500,0.5,50,log\n")
    with pytest.raises(ValueError, match="outside"):
        K.read_parameters(p)
    o = tmp_path / "observations.csv"
    o.write_text("name,kind,object,date,value,weight,source\nq1,flow,cha01,2010-02-01,0.002,1,test\n"
                 "h1,head,pw1,2010-02-01,88.5,2,test\n")
    obs = K.read_observations(o)
    assert [x.kind for x in obs] == ["flow", "head"] and obs[1].weight == 2.0


def test_simulated_and_statistics_by_site():
    obs = [K.Observation("a", "flow", "cha01", "2010-01-02", 1.0), K.Observation("b", "flow", "cha01", "2010-01-03", 3.0),
           K.Observation("c", "head", "pw1", "2010-01-02", 88.0), K.Observation("d", "head", "pw1", "2010-01-03", 89.0)]
    series = {"flow:cha01": [0.5, 1.0, 3.0], "head:pw1": [87.0, 88.5, 89.5]}
    sim = K.simulated(series, ["2010-01-01", "2010-01-02", "2010-01-03"], obs)
    assert sim.tolist() == [1.0, 3.0, 88.5, 89.5]
    st = K.statistics(obs, sim)
    assert st["flow:cha01"]["nse"] == 1.0 and st["head:pw1"]["mean_error"] == pytest.approx(0.5)
    with pytest.raises(KeyError, match="no 'flow:cha09'"):
        K.simulated(series, ["2010-01-01"], [K.Observation("x", "flow", "cha09", "2010-01-01", 1.0)])


def test_forward_model(tmp_path, swatplus):
    """The forward model runs the example and writes simulated values at each observation."""
    import shutil
    d = tmp_path / "synthetic"
    shutil.copytree(ROOT / "examples" / "synthetic", d, ignore=shutil.ignore_patterns("__marimo__"))
    text = (d / "basin.toml").read_text().replace('folder = "../../runs/synthetic"', f'folder = "{(RUNS / "fwd").as_posix()}"')
    text = text.replace('[run]\nfolder', '[run]\ndays = 60\nfolder')
    text += '\n[outputs]\nheads = [{name = "pw1", cell = [0, 20, 28]}]\n'
    (d / "basin.toml").write_text(text)
    o = tmp_path / "obs.csv"
    o.write_text("name,kind,object,date,value,weight,source\nq1,flow,cha01,2010-02-01,0.002,1,synthetic\n"
                 "h1,head,pw1,2010-02-15,88.6,1,synthetic\n")
    out = K.run_forward_model(d / "basin.toml", None, o, tmp_path / "sim.csv")
    rows = list(csv.DictReader(open(out)))
    assert [r["name"] for r in rows] == ["q1", "h1"]
    assert 80 < float(rows[1]["simulated"]) < 100 and float(rows[0]["simulated"]) >= 0
    p = tmp_path / "pars.csv"
    p.write_text("name,model,target,value,lower,upper,transform\nk,modflow6,npf.k:all,5,0.5,50,log\n")
    out2 = K.run_forward_model(d / "basin.toml", p, o, tmp_path / "sim2.csv")
    rows2 = list(csv.DictReader(open(out2)))
    assert float(rows2[1]["simulated"]) != float(rows[1]["simulated"])  # K five times the head moves


@pytest.mark.slow
def test_forward_model_base_flow_and_et(tmp_path, swatplus):
    """The forward model scores a month of base flow from the exchange in the ledger, and a year of SWAT+'s ET from
    the daily files it asks SWAT+ to print."""
    import shutil
    d = tmp_path / "synthetic"
    shutil.copytree(ROOT / "examples" / "synthetic", d, ignore=shutil.ignore_patterns("__marimo__", "maps"))
    cfg = d / "two_way.toml"
    cfg.write_text(cfg.read_text().replace("[run]\n", "[run]\ndays = 365\n"))
    o = tmp_path / "observations.csv"
    o.write_text("name,kind,object,date,value,weight,source\nbf,base_flow,all,2010-03,0.001,1,t\n"
                 "bf1,base_flow,cha01,2010-03,0.001,1,t\net,et,basin,2010,600,1,t\n"
                 "lq,log_flow,cha01,2010-03-01,-5,1,t\n")
    K.run_forward_model(cfg, None, o, tmp_path / "sim.csv", run_folder=tmp_path / "runs")
    sim = {r["name"]: float(r["simulated"]) for r in csv.DictReader(open(tmp_path / "sim.csv"))}
    run = tmp_path / "runs" / "calibration"
    dates, et = K.swatplus_et(run / "swatplus")
    assert len(dates) == 365 and sim["et"] == pytest.approx(sum(et)) and 100 < sim["et"] < 2000
    assert sim["bf"] == sim["bf1"]  # Osu_1hru has one channel
    assert np.isfinite(sim["bf"]) and np.isfinite(sim["lq"]) and sim["lq"] >= np.log(K.LOG_FLOW_FLOOR)


def test_baseflow_separation():
    # a flow that only recedes is all base flow once the filter settles; a spike adds quick flow only
    q = 10 * 0.95 ** np.arange(200)
    alpha = float(np.quantile(K.recession_ratios(q), 0.9))
    assert alpha == pytest.approx(0.95)
    b = K.eckhardt(q, alpha)
    assert (b <= q + 1e-12).all() and b[-1] / q[-1] > 0.95
    spike = q.copy()
    spike[100] += 50
    bs = K.eckhardt(spike, alpha)
    assert bs[100] < spike[100] / 2 and bs.sum() < spike.sum()


def test_observation_kinds_and_their_dates(tmp_path):
    o = tmp_path / "observations.csv"
    o.write_text("name,kind,object,date,value,weight,source\n"
                 "lq1,log_flow,cha01,2010-02-01,-6.2,1,t\nbf1,base_flow,all,2010-02,0.01,1,t\net1,et,basin,2010,600,1,t\n")
    assert [x.kind for x in K.read_observations(o)] == ["log_flow", "base_flow", "et"]
    for kind, date in (("base_flow", "2010-02-01"), ("et", "2010-01"), ("flow", "2010"), ("log_flow", "20100201xx")):
        o.write_text(f"name,kind,object,date,value,weight,source\nx,{kind},a,{date},1,1,t\n")
        with pytest.raises(ValueError, match="date is"):
            K.read_observations(o)
    o.write_text("name,kind,object,date,value,weight,source\nx,stage,a,2010-01-01,1,1,t\n")
    with pytest.raises(ValueError, match="kind must be one of"):
        K.read_observations(o)


def test_simulated_log_flow_base_flow_and_et():
    dates = [f"2010-{m:02d}-{d:02d}" for m, n in ((1, 31), (2, 28)) for d in range(1, n + 1)]
    q = np.linspace(0.0, 2.0, len(dates))
    series = {"flow:cha01": q.tolist(), "baseflow:all": (q / 2).tolist(), "et:basin": [1.5] * len(dates)}
    obs = [K.Observation("lq", "log_flow", "cha01", "2010-01-01", 0.0),
           K.Observation("lq2", "log_flow", "cha01", "2010-02-28", 0.0),
           K.Observation("bf", "base_flow", "all", "2010-02", 0.0)]
    sim = K.simulated(series, dates, obs)
    assert sim[0] == np.log(K.LOG_FLOW_FLOOR) and sim[1] == pytest.approx(np.log(2.0))  # no flow is the floor
    assert sim[2] == pytest.approx(np.mean(q[31:] / 2))                                # the month's mean
    # a month or a year is scored only whole
    with pytest.raises(KeyError, match="0 of 2010-03's 31"):
        K.simulated(series, dates, [K.Observation("bf", "base_flow", "all", "2010-03", 0.0)])
    with pytest.raises(KeyError, match="59 of 2010's 365"):
        K.simulated(series, dates, [K.Observation("e", "et", "basin", "2010", 0.0)])
    year = [f"2011-{m:02d}-{d:02d}" for m in range(1, 13) for d in range(1, K._days_in(f"2011-{m:02d}") + 1)]
    assert K.simulated({"et:basin": [2.0] * 365}, year, [K.Observation("e", "et", "basin", "2011", 0.0)])[0] == 730.0
    with pytest.raises(KeyError, match="swatplus_et"):
        K.simulated(series, dates, [K.Observation("e", "et", "lakes", "2010", 0.0)])


def test_statistics_for_each_kind():
    obs = [K.Observation(f"b{i}", "base_flow", "all", f"2010-{i:02d}", v) for i, v in enumerate([1.0, 2.0, 3.0], 1)]
    obs += [K.Observation(f"e{y}", "et", "basin", str(y), v) for y, v in ((2010, 600.0), (2011, 650.0), (2012, 700.0))]
    obs += [K.Observation("l1", "log_flow", "cha01", "2010-01-01", 0.0), K.Observation("l2", "log_flow", "cha01",
                                                                                     "2010-01-02", 1.0)]
    sim = np.array([1.0, 2.0, 3.0, 660.0, 715.0, 770.0, 0.5, 1.5])
    st = K.statistics(obs, sim)
    assert st["base_flow:all"]["nse"] == 1.0 and st["base_flow:all"]["n"] == 3
    assert st["et:basin"]["pbias"] == pytest.approx(10.0) and st["et:basin"]["r"] == pytest.approx(1.0)
    assert st["log_flow:cha01"]["mean_error"] == pytest.approx(0.5)


def test_base_flow_series_from_the_ledger_or_the_rivers():
    rows = {"exchange:cha01:to_stream": [86400.0, 0.0], "exchange:cha02:to_stream": [43200.0, -86400.0],
            "exchange:cha01:due": [1.0, 1.0], "transport:cl:stream:cha01:to_stream": [5.0, 5.0]}
    s = K.base_flow_series(rows)
    assert s == {"baseflow:cha01": [1.0, 0.0], "baseflow:cha02": [0.5, -1.0], "baseflow:all": [1.5, -1.0]}
    one_way = K.base_flow_series({}, {"flow:cha01": [3.0], "baseflow:cha01": [0.25], "baseflow:cha02": [0.5]})
    assert one_way["baseflow:all"] == [0.75]
    assert K.base_flow_series({}, {"flow:cha01": [3.0]}) == {}


def _swat_table(path, title, head, rows):
    path.write_text(f"{title}\n" + "  ".join(head) + "\n" + "  ".join("mm" for _ in head) + "\n"
                    + "".join("  ".join(str(x) for x in r) + "\n" for r in rows))


def test_swatplus_et_over_land_and_lakes(tmp_path):
    d = tmp_path
    (d / "hru.con").write_text("hru.con\nid name gis_id area lat\n1 hru1 1 80 0\n2 hru2 2 10 0\n")
    _swat_table(d / "basin_wb_day.txt", "basin_wb", ["jday", "mon", "day", "yr", "unit", "et"],
                [[1, 1, 1, 2010, 1, 2.0], [2, 1, 2, 2010, 1, 1.0]])
    assert K.swatplus_et(d) == (["2010-01-01", "2010-01-02"], [2.0, 1.0])  # no lakes: the land's ET
    (d / "reservoir.con").write_text("reservoir.con\nid name gis_id area lat\n1 res1 1 10 0\n")
    # 10 ha of lake evaporating 500 m3 = 5 mm; the basin's 100 ha: (90 * 2 + 10 * 5) / 100
    _swat_table(d / "reservoir_day.txt", "reservoir", ["jday", "mon", "day", "yr", "unit", "evap"],
                [[1, 1, 1, 2010, 1, 500.0], [2, 1, 2, 2010, 1, 0.0]])
    dates, et = K.swatplus_et(d)
    assert et == pytest.approx([2.3, 0.9]) and K.swatplus_et(d, lakes=False)[1] == [2.0, 1.0]


def test_monthly_base_flow():
    dates = [f"2010-{m:02d}-{d:02d}" for m, n in ((1, 31), (2, 28)) for d in range(1, n + 1)] + ["2010-03-01"]
    q = 10 * 0.97 ** np.arange(len(dates))
    alpha = K.recession_constant(q)
    bf = K.monthly_base_flow(dates, q)
    assert list(bf) == ["2010-01", "2010-02"]  # March isn't whole
    b = K.eckhardt(q, alpha)
    assert bf["2010-02"] == pytest.approx(b[31:59].mean())
    assert K.monthly_base_flow(dates, q, alpha=0.5)["2010-01"] != bf["2010-01"]
    with pytest.raises(ValueError, match="gapless"):
        K.monthly_base_flow(dates, np.where(np.arange(len(q)) == 3, np.nan, q))


# ---------- parameters ----------

def par(name, model, target, value, lower=-1e9, upper=1e9, transform="none"):
    return K.Parameter(name, model, target, value, lower, upper, transform)


def test_swatplus_targets():
    from swatplus_bmi.calibration import Change
    assert K.swatplus_change(par("cn", "swatplus", "cn2:pctchg", -10)) == Change("cn2", -10.0, "pctchg")
    assert K.swatplus_change(par("a", "swatplus", "awc:absval:layers=1-2", 0.15)) == \
        Change("awc", 0.15, "absval", layers=(1, 2))
    assert K.swatplus_change(par("c", "swatplus", "cn2:pctchg:objects=1,3:hsg=D", 5)) == \
        Change("cn2", 5.0, "pctchg", objects=(1, 3), conditions=(("hsg", "D"),))
    with pytest.raises(ValueError, match="not 'cn2'"):
        K.swatplus_change(par("x", "swatplus", "cn2", 1))
    with pytest.raises(ValueError, match="'zone' in"):
        K.swatplus_change(par("x", "swatplus", "cn2:pctchg:zone=2", 1))


def test_swatplus_parameters_go_into_calibration_cal(tmp_path, swatplus):
    import shutil
    d = tmp_path / "p"
    shutil.copytree(swatplus / "Osu_1hru", d)
    own = int((d / "calibration.cal").read_text().splitlines()[1].split()[0])  # the project's own rows come first
    K.apply_parameters("swatplus", d, [par("cn", "swatplus", "cn2:pctchg", -10)])
    cio = [line.split() for line in (d / "file.cio").read_text().splitlines()]
    assert next(f for f in cio if f[:1] == ["chg"])[2] == "calibration.cal"
    rows = (d / "calibration.cal").read_text().splitlines()
    assert int(rows[1].split()[0]) == own + 1 and rows[-1].split()[:2] == ["cn2", "pctchg"]
    with pytest.raises(ValueError, match="wouldn't make as asked"):  # swatplus-bmi's evidence: read, never applied
        K.apply_parameters("swatplus", d, [par("e", "swatplus", "evlai:absval", 3)])


def mf6_model(tmp_path, name, sfr=False):
    import datetime as dt
    import importlib.util
    spec = importlib.util.spec_from_file_location("synthetic_model", ROOT / "examples" / "synthetic" / "model.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    ws = tmp_path / name
    (m.build_small_sfr if sfr else m.build_small)(ws, 10, dt.date(2010, 1, 1))
    return ws


def load(ws):
    import flopy
    return flopy.mf6.MFSimulation.load(sim_ws=str(ws), verbosity_level=0).get_model("gwf")


def test_modflow6_multipliers_by_where(tmp_path):
    ws = mf6_model(tmp_path, "mult")
    (tmp_path / "zones.csv").write_text("layer,row,col,zone\n" + "".join(f"0,{r},0,1\n" for r in range(5)))
    before = load(ws)
    k0, sy0 = before.npf.k.array.copy(), before.sto.sy.array.copy()
    cond0 = before.riv.stress_period_data.get_data(0)["cond"].copy()
    K.apply_parameters("modflow6", ws, [par("k", "modflow6", "npf.k:all", 2.0),
                                        par("sy", "modflow6", "sto.sy:layer=0", 0.5),
                                        par("c", "modflow6", "riv.cond:zone=1", 3.0)], zones=tmp_path / "zones.csv")
    after = load(ws)
    np.testing.assert_allclose(after.npf.k.array, 2.0 * k0, rtol=1e-15)
    np.testing.assert_allclose(after.sto.sy.array, 0.5 * sy0, rtol=1e-15)
    cond = after.riv.stress_period_data.get_data(0)["cond"]
    np.testing.assert_allclose(cond, np.r_[3.0 * cond0[:5], cond0[5:]], rtol=1e-15)


def test_sfr_bed_conductivity(tmp_path):
    ws = mf6_model(tmp_path, "sfr", sfr=True)
    rhk0 = load(ws).sfr.packagedata.get_data()["rhk"].copy()
    K.apply_parameters("modflow6", ws, [par("bed", "modflow6", "sfr.rhk:all", 0.1)])
    np.testing.assert_allclose(load(ws).sfr.packagedata.get_data()["rhk"], 0.1 * rhk0, rtol=1e-15)


def test_a_multiplier_of_one_changes_nothing(tmp_path, libmf6):
    """The changed package written again, at full precision: MODFLOW 6's heads are the same bit for bit."""
    from basinledger.coupling.modflow6 import Modflow6
    heads = []
    for name, params in (("plain", []), ("one", [par("k", "modflow6", "npf.k:all", 1.0)])):
        ws = mf6_model(tmp_path, name)
        K.apply_parameters("modflow6", ws, params)
        mf = Modflow6(ws)
        try:
            for _ in range(10):
                mf.prepare_day()
                mf.set_well("wel", 0, -50.0)
                mf.solve_day()
            heads.append(mf.head())
        finally:
            mf.finalize()
    assert np.array_equal(heads[0], heads[1])


@pytest.mark.parametrize("target, refused", [
    ("npf.icelltype:all", "npf.icelltype isn't a value Basin Ledger multiplies \\(npf: k, k22, k33\\)"),
    ("npf.k:zone=1", "zone=1 needs \\[calibration\\] zones"),
    ("npf.k:layer=1", "layer 1 isn't in the grid's 1"),
    ("evt.rate:all", "has no package 'evt'"),
    ("npf.k:row=2", "where is all, layer=<n> or zone=<id>"),
])
def test_modflow6_targets_refused(tmp_path, target, refused):
    ws = mf6_model(tmp_path, "refused")
    with pytest.raises(ValueError, match=refused):
        K.apply_parameters("modflow6", ws, [par("x", "modflow6", target, 2.0)])


def test_the_examples_set_and_the_forward_models_values():
    own = [par("a", "swatplus", "cn2:pctchg", 1), par("b", "modflow6", "npf.k:all", 2)]
    assert [(p.name, p.value) for p in K.merged(own, [par("b", "modflow6", "npf.k:all", 3)])] == [("a", 1), ("b", 3)]


def test_parameters_for_a_model_not_run_are_refused():
    from conftest import synthetic_config
    from basinledger.driver import Basin
    cfg = synthetic_config()
    cfg.mf6_builder = cfg.mf6_workspace = None
    with pytest.raises(ValueError, match="parameters for modflow6, which this example doesn't run"):
        Basin(cfg, run="no-mf6", days=1, parameters=[par("k", "modflow6", "npf.k:all", 2.0)])
    with pytest.raises(NotImplementedError, match="set by the driver"):  # (design 0028, B8: as each user starts)
        K.apply_parameters("user", RUNS, [par("c", "user", "cycles", 4.0)])


def test_a_coupled_run_with_parameters(swatplus):
    """Through the driver: a zero change to SWAT+'s cn2 and a K multiplier of one give the plain run bit for bit,
    and a real change to each moves the flow and the head."""
    from basinledger import config as C
    from basinledger.driver import Basin

    def run(name, params):
        cfg = C.load(ROOT / "examples" / "synthetic" / "two_way.toml")
        cfg.run_folder = RUNS
        b = Basin(cfg, run=name, days=120, parameters=params)
        b.run()
        out = {k: np.array(v) for k, v in b.series.items()}
        b.finalize()
        return out

    plain = run("par-plain", [])
    same = run("par-same", [par("cn", "swatplus", "cn2:pctchg", 0.0), par("k", "modflow6", "npf.k:all", 1.0)])
    moved = run("par-moved", [par("cn", "swatplus", "cn2:pctchg", -20.0), par("k", "modflow6", "npf.k:all", 0.5)])
    for k in plain:
        assert np.array_equal(plain[k], same[k]), k
    assert not np.array_equal(plain["flow:cha01"], moved["flow:cha01"])
    assert not np.array_equal(plain["head:pw1"], moved["head:pw1"])


# ---------- PEST++ ----------

def test_pest_files(tmp_path):
    p = tmp_path / "parameters.csv"
    p.write_text("name,model,target,value,lower,upper,transform\n"
                 "cn2,swatplus,cn2:pctchg,0,-25,25,none\n"
                 "riv_cond,modflow6,riv.cond:all,1,0.1,10,log\n")
    o = tmp_path / "observations.csv"
    o.write_text("name,kind,object,date,value,weight,source\n"
                 "q1,flow,cha01,2010-02-01,0.002,1,test\nq2,flow,cha01,2010-02-02,0.003,1,test\n"
                 "h1,head,pw1,2010-02-01,88.5,2,test\n")
    pst = K.write_pest_files(ROOT / "examples" / "synthetic" / "two_way.toml", p, o, tmp_path / "pest",
                             reals=20, python="python")
    d = pst.parent
    # the template, filled in as PEST++ would, is a parameter table
    tpl = (d / "parameters.csv.tpl").read_text().splitlines()
    assert tpl[0] == "ptf ~"
    filled = "\n".join(tpl[1:]).replace(f"~{'cn2':^24}~", f"{-12.5:<26}").replace(f"~{'riv_cond':^24}~", f"{3.0:<26}")
    (d / "parameters.csv").write_text(filled + "\n")
    assert [(q.name, q.value) for q in K.read_parameters(d / "parameters.csv")] == [("cn2", -12.5), ("riv_cond", 3.0)]
    # the instructions find each observation's value in the forward model's output
    ins = (d / "simulated.csv.ins").read_text().splitlines()
    assert ins == ["pif ~", "l1", "l1 ~,~ !q1!", "l1 ~,~ !q2!", "l1 ~,~ !h1!"]
    # the control file's counts and sections agree
    lines = pst.read_text().splitlines()
    assert lines[0] == "pcf" and lines[3].split() == ["2", "3", "2", "0", "2"]
    sec = {s: i for i, s in enumerate(lines) if s.startswith("*")}
    pdata = lines[sec["* parameter data"] + 1:sec["* observation groups"]]
    assert [r.split()[:6] for r in pdata] == [["cn2", "none", "relative", "0.0", "-25.0", "25.0"],
                                              ["riv_cond", "log", "factor", "1.0", "0.1", "10.0"]]
    odata = lines[sec["* observation data"] + 1:sec["* model command line"]]
    assert [r.split() for r in odata] == [["q1", "0.002", "1.0", "flow_cha01"], ["q2", "0.003", "1.0", "flow_cha01"],
                                          ["h1", "88.5", "2.0", "head_pw1"]]
    cmd = lines[sec["* model command line"] + 1]
    assert cmd.startswith("python -m basinledger forward ") and cmd.endswith("simulated.csv --run-folder runs")
    assert Path(cmd.split()[4]).is_absolute()
    assert lines[-4:] == ["++ ies_num_reals(20)", "++ ies_subset_how(phi_based)", "++ ies_subset_size(12)",
                          "++ ies_autoadaloc(true)"] and (d / "observations.csv").exists()
    # options beside the wide-prior defaults, None removing one
    pst = K.write_pest_files(ROOT / "examples" / "synthetic" / "two_way.toml", p, o, tmp_path / "pest2",
                             python="python", options={"ies_autoadaloc": None, "ies_bad_phi_sigma": 2.0})
    assert pst.read_text().splitlines()[-3:] == ["++ ies_subset_how(phi_based)", "++ ies_subset_size(12)",
                                                 "++ ies_bad_phi_sigma(2.0)"]


@pytest.mark.parametrize("rows, refused", [
    ("a b,swatplus,cn2:pctchg,0,-1,1,none\n", "PEST\\+\\+ names are 1 to 200 characters with no spaces"),
    ("K,swatplus,cn2:pctchg,0,-1,1,none\nk,modflow6,npf.k:all,1,0.5,2,none\n", "repeat"),
    ("k,modflow6,npf.k:all,1,0,2,log\n", "lower bound must be above 0"),
])
def test_pest_names_and_bounds_refused(tmp_path, rows, refused):
    p = tmp_path / "parameters.csv"
    p.write_text("name,model,target,value,lower,upper,transform\n" + rows)
    o = tmp_path / "observations.csv"
    o.write_text("name,kind,object,date,value,weight,source\nq1,flow,cha01,2010-02-01,0.002,1,test\n")
    with pytest.raises(ValueError, match=refused):
        K.write_pest_files(ROOT / "examples" / "synthetic" / "two_way.toml", p, o, tmp_path / "pest")


def test_the_forward_command(tmp_path, swatplus):
    """`basinledger forward`, as PEST++'s workers run it, with the run's files in the worker's own folder."""
    import shutil

    from basinledger.__main__ import main
    d = tmp_path / "synthetic"
    shutil.copytree(ROOT / "examples" / "synthetic", d, ignore=shutil.ignore_patterns("__marimo__", "maps"))
    cfg = d / "two_way.toml"
    cfg.write_text(cfg.read_text().replace("[run]\n", "[run]\ndays = 40\n"))
    p = tmp_path / "parameters.csv"
    p.write_text("name,model,target,value,lower,upper,transform\nk,modflow6,npf.k:all,2,0.5,5,log\n")
    o = tmp_path / "observations.csv"
    o.write_text("name,kind,object,date,value,weight,source\nh1,head,pw1,2010-02-01,88.5,1,test\n")
    assert main(["forward", str(cfg), str(p), str(o), str(tmp_path / "sim.csv"), "--run-folder",
                 str(tmp_path / "runs")]) == 0
    rows = list(csv.DictReader(open(tmp_path / "sim.csv")))
    assert rows[0]["name"] == "h1" and 80 < float(rows[0]["simulated"]) < 100
    assert (tmp_path / "runs" / "calibration").is_dir()


def test_a_restart_with_parameters_matches_the_unbroken_run(swatplus):
    """A restart writes the parameters into the new run's files again; SWAT+'s saved state already has them."""
    from basinledger import config as C
    from basinledger.driver import Basin
    params = [par("cn", "swatplus", "cn2:pctchg", -20.0), par("k", "modflow6", "npf.k:all", 0.5)]

    def cfg():
        c = C.load(ROOT / "examples" / "synthetic" / "two_way.toml")
        c.run_folder = RUNS
        return c

    a = Basin(cfg(), run="par-unbroken", days=120, parameters=params)
    a.run()
    ta = a.ledger.table()
    a.finalize()
    w = Basin(cfg(), run="par-warm", days=120, parameters=params)
    w.run(60)
    w.save(RUNS / "par-state")
    w.finalize()
    b = Basin(cfg(), run="par-restarted", days=120, restart=RUNS / "par-state", parameters=params)
    b.run()
    tb = b.ledger.table()
    b.finalize()
    for k in ta:
        assert np.array_equal(ta[k], tb[k], equal_nan=True), k


def test_kriging_weights():
    """Ordinary kriging, exponential covariance: the weights add to 1 everywhere and pick a point at the point; a
    nugget spreads them between points."""
    px, py = np.array([0.0, 100.0, 0.0]), np.array([0.0, 0.0, 100.0])
    x, y = np.array([0.0, 100.0, 50.0, 1e5]), np.array([0.0, 0.0, 50.0, 1e5])
    w = K.kriging_weights(px, py, x, y, range_=300.0)
    np.testing.assert_allclose(w.sum(axis=1), 1.0, atol=1e-12)
    np.testing.assert_allclose(w[0], [1.0, 0.0, 0.0], atol=1e-12)
    np.testing.assert_allclose(w[1], [0.0, 1.0, 0.0], atol=1e-12)
    # far from all, the points' declustered mean: K^-1 1 normalized (the corner, near both others, weighs least)
    d = np.hypot(px[:, None] - px[None, :], py[:, None] - py[None, :])
    g = np.linalg.solve(np.exp(-3.0 * d / 300.0), np.ones(3))
    np.testing.assert_allclose(w[3], g / g.sum(), atol=1e-9)
    assert w[3][0] < w[3][1] == pytest.approx(w[3][2])
    near = K.kriging_weights(px, py, np.array([10.0]), np.array([0.0]), range_=300.0)[0]
    spread = K.kriging_weights(px, py, np.array([10.0]), np.array([0.0]), range_=300.0, nugget=0.5)[0]
    assert spread[0] < near[0]  # a nugget spreads the weights off the nearest point (it still honours it at it)
    with pytest.raises(ValueError, match="range must be above 0"):
        K.kriging_weights(px, py, x, y, range_=0.0)


def test_modflow6_by_pilot_point(tmp_path):
    """Three log-transformed points on the small model's layer: K multiplied by their kriged field, in log10, each
    point's own value at its cell; a set's points on a layer, an array changed once by each set."""
    import flopy
    ws = mf6_model(tmp_path, "pp")
    grid = load(ws).modelgrid
    xc, yc = np.asarray(grid.xcellcenters), np.asarray(grid.ycellcenters)
    cells = [(0, 0), (5, 2), (9, 4)]
    with open(tmp_path / "pp.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "set", "layer", "x", "y"])
        for i, (r, c) in enumerate(cells):
            w.writerow([f"k{i}", "kpp", 0, xc[r, c], yc[r, c]])
    values = [2.0, 0.5, 4.0]
    params = [K.Parameter(f"k{i}", "modflow6", "npf.k:pp=kpp", v, 0.1, 10.0, "log") for i, v in enumerate(values)]
    k0 = load(ws).npf.k.array.copy()
    pp = {"file": tmp_path / "pp.csv", "range": 200.0, "nugget": 0.0}
    K.apply_parameters("modflow6", ws, params, pilot_points=pp)
    k = flopy.mf6.MFSimulation.load(sim_ws=str(ws), verbosity_level=0).get_model("gwf").npf.k.array
    mult = (k / k0)[0]
    for (r, c), v in zip(cells, values):
        assert mult[r, c] == pytest.approx(v, rel=1e-12)
    wts = K.kriging_weights(np.array([xc[r, c] for r, c in cells]), np.array([yc[r, c] for r, c in cells]),
                            xc.ravel(), yc.ravel(), 200.0)
    np.testing.assert_allclose(mult.ravel(), 10.0 ** (wts @ np.log10(values)), rtol=1e-12)
    with pytest.raises(ValueError, match="pp=<set> needs \\[calibration\\] pilot_points"):
        K.apply_parameters("modflow6", ws, params)
    with pytest.raises(ValueError, match="parameter kx: not a pilot point"):
        K.apply_parameters("modflow6", ws, [K.Parameter("kx", "modflow6", "npf.k:pp=kpp", 1.0, 0.1, 10.0, "log")],
                           pilot_points=pp)
    with pytest.raises(ValueError, match="all log-transformed or none"):
        K.apply_parameters("modflow6", ws, [params[0], K.Parameter("k1", "modflow6", "npf.k:pp=kpp", 1.0, 0.1,
                                                                   10.0)], pilot_points=pp)
    with pytest.raises(ValueError, match="pilot points multiply a griddata array"):
        K.apply_parameters("modflow6", ws, [K.Parameter("k0", "modflow6", "riv.cond:pp=kpp", 1.0, 0.1, 10.0, "log")],
                           pilot_points=pp)


def test_pilot_points_settings_read(tmp_path):
    from basinledger import config as C
    base = (ROOT / "examples" / "synthetic" / "two_way.toml").read_text().replace('"maps/', f'"{ROOT.as_posix()}/examples/synthetic/maps/')
    (tmp_path / "x.toml").write_text(base + '\n[calibration]\npilot_points = {file = "pp.csv", range = 500.0}\n')
    cfg = C.load(tmp_path / "x.toml")
    assert cfg.calibration_pilot_points == {"file": tmp_path / "pp.csv", "range": 500.0, "nugget": 0.0}
    (tmp_path / "y.toml").write_text(base + '\n[calibration]\npilot_points = "pp.csv"\n')
    with pytest.raises(ValueError, match="pilot_points is \\{file, range, nugget\\}"):
        C.load(tmp_path / "y.toml")


# ---------- weights balanced by family ----------

def test_balance_weights_sets_each_familys_share():
    rng = np.random.default_rng(1)
    fam = ["flow"] * 1000 + ["base_flow"] * 24 + ["head"] * 150 + [None] * 5
    w = np.r_[np.ones(1000), np.full(24, 2.0), np.full(150, 0.5), np.ones(5)]
    w[:10] = 0.0  # unweighted days stay so
    r = rng.normal(size=len(fam))
    out = K.balance_weights(w, r, fam, {"flow": 1 / 3, "base_flow": 1 / 3, "head": 1 / 3})
    before, after = K.phi_by_family(w, r, fam), K.phi_by_family(out, r, fam)
    assert sum(after.values()) == pytest.approx(sum(before.values()))     # the objective as it was
    assert after["flow"] == pytest.approx(after["base_flow"]) == pytest.approx(after["head"])
    assert (out[:10] == 0).all() and (out[-5:] == 1).all()                 # unweighted, and not in a family
    # within a family the weights keep their proportions
    assert out[24 + 1000 - 24] / out[1000 + 1] == pytest.approx(w[24 + 1000 - 24] / w[1000 + 1])


def test_balance_weights_with_a_nominal_error_matches_a_studys_rule():
    """A study's rule (Nov 13, 2026): flow, base flow and heads a third each of their objective at the start, and ET
    weighted so that a 10% miss in every year would be a tenth of the whole. ET's weights start as 1 / value."""
    rng = np.random.default_rng(2)
    n = {"flow": 50, "base_flow": 12, "head": 20, "et": 9}
    fam = [f for f, k in n.items() for _ in range(k)]
    val = np.r_[rng.uniform(1, 5, 82), rng.uniform(500, 650, 9)]
    w = np.r_[rng.uniform(0.5, 2, 82), 1 / val[82:]]
    r = rng.normal(size=91)
    out = K.balance_weights(w, r, fam, {"flow": 0.3, "base_flow": 0.3, "head": 0.3, "et": 0.1}, {"et": 0.1}, val)
    phi = K.phi_by_family(w, r, fam)
    target = (phi["flow"] + phi["base_flow"] + phi["head"]) / 3
    for f in ("flow", "base_flow", "head"):   # the study's: each family scaled to the mean
        idx = [i for i, x in enumerate(fam) if x == f]
        assert out[idx] == pytest.approx(w[idx] * np.sqrt(target / phi[f]), rel=1e-12)
    et_w = np.sqrt(0.1 / 0.9 * 3 * target / (9 * 0.1 ** 2)) / val[82:]
    assert out[82:] == pytest.approx(et_w, rel=1e-12)


@pytest.mark.parametrize("shares, nominal, refused", [
    ({"flow": 0.5, "head": 0.4}, None, "add to 1"),
    ({"flow": 0.5, "head": 0.5}, {"et": 0.1}, "no share"),
    ({"flow": 0.5, "et": 0.5}, None, "no weighted observations"),
    ({"flow": 0.5, "head": 0.5}, {"flow": 0.1, "head": 0.1}, "at least one family"),
])
def test_balance_weights_refusals(shares, nominal, refused):
    with pytest.raises(ValueError, match=refused):
        K.balance_weights([1, 1, 1], [0.1, 0.2, 0.3], ["flow", "head", "head"], shares, nominal, [1, 2, 3])


def test_balance_weights_refuses_an_exact_fit():
    with pytest.raises(ValueError, match="fits exactly"):
        K.balance_weights([1, 1], [0.0, 0.2], ["flow", "head"], {"flow": 0.5, "head": 0.5})


def test_balanced_observations_and_their_table(tmp_path):
    obs = [K.Observation("q1", "flow", "c", "2010-01-01", 1.0), K.Observation("l1", "log_flow", "c", "2010-01-01", 0.0),
           K.Observation("h1", "head", "w", "2010-01-01", 90.0, 2.0), K.Observation("v", "flow", "c", "2010-01-02", 1.0,
                                                                                    0.0)]
    out = K.balanced(obs, [1.5, 0.2, 89.0, 7.0], {"flow": 0.5, "head": 0.5})
    assert out[3].weight == 0.0 and out[0].name == "q1"
    phi = K.phi_by_family([o.weight for o in out], [0.5, 0.2, -1.0, 6.0], ["flow", "flow", "head", None])
    assert phi["flow"] == pytest.approx(phi["head"])
    back = K.read_observations(K.write_observations(tmp_path / "o.csv", out))
    assert [o.weight for o in back] == [o.weight for o in out]  # at full precision


# ---------- PEST++ IES: bounds, ensembles, the pick, restarts ----------

def test_on_bounds():
    b = {"surlag": (0.05, 12.0), "cn2": (-25.0, 25.0)}
    assert K.on_bounds({"surlag": 0.049999999, "cn2": 25.0000000001, "x": 3.0}, b) == {"surlag": 0.05, "cn2": 25.0,
                                                                                      "x": 3.0}
    with pytest.raises(ValueError, match="outside"):
        K.on_bounds({"surlag": 0.0499}, b)


def test_read_parameters_puts_a_hair_past_on_the_bound(tmp_path):
    p = tmp_path / "parameters.csv"
    p.write_text("name,model,target,value,lower,upper,transform\nsurlag,swatplus,surlag:absval,0.049999999,0.05,12,log\n")
    assert K.read_parameters(p)[0].value == 0.05


def ensemble_csv(path, names, cols, values):
    path.write_text(",".join(["real_name", *cols]) + "\n"
                    + "".join(",".join([n, *(repr(float(x)) for x in v)]) + "\n" for n, v in zip(names, values)))
    return path


def test_median_member(tmp_path):
    # k spreads over decades: on a linear scale b's k is near the median's, on a log scale it is not, and c's sy is
    e = K.read_ensemble(ensemble_csv(tmp_path / "e.csv", list("abcde"), ["K", "Sy"],
                                     [[1.0, 0.2], [2.0, 0.25], [10.0, 0.27], [500.0, 0.2], [1000.0, 0.4]]))
    assert e.columns == ["k", "sy"] and e.row("c") == {"k": 10.0, "sy": 0.27}
    assert K.median_member(e) == "b" and K.median_member(e, {"k"}) == "c"
    e2 = K.read_ensemble(K.write_ensemble(tmp_path / "e2.csv", e))
    assert e2.realizations == e.realizations and (e2.values == e.values).all()
    with pytest.raises(ValueError, match="at or below 0"):
        K.median_member(K.Ensemble(["a"], ["k"], np.array([[0.0]])), {"k"})


def test_statistics_by_period():
    obs = [K.Observation("q1", "flow", "c", "2010-12-31", 1.0), K.Observation("q2", "flow", "c", "2011-01-01", 2.0),
           K.Observation("b", "base_flow", "c", "2010-12", 1.0), K.Observation("e", "et", "basin", "2011", 1.0)]
    st = K.statistics_by_period(obs, [1.0, 2.5, 1.0, 1.1], {"cal": ("2010-01-01", "2010-12-31"),
                                                              "val": ("2011-01-01", "2011-12-30")})
    assert set(st["cal"]) == {"flow:c", "base_flow:c"} and st["cal"]["flow:c"]["n"] == 1
    assert set(st["val"]) == {"flow:c"}  # 2011's ET isn't all inside


def pest_case(tmp_path):
    p = tmp_path / "parameters.csv"
    p.write_text("name,model,target,value,lower,upper,transform\nk,modflow6,npf.k:all,2,0.5,5,log\n"
                 "riv,modflow6,riv.cond:all,1,0.1,10,log\n")
    o = tmp_path / "observations.csv"
    o.write_text("name,kind,object,date,value,weight,source\nh1,head,pw1,2010-02-01,88.5,1,t\n"
                 "h2,head,pw1,2010-02-02,88.6,0,t\nq1,flow,cha01,2010-02-01,0.002,10,t\n")
    return p, o


def test_restart_from_an_iteration(tmp_path):
    p, o = pest_case(tmp_path)
    pst = K.write_pest_files(ROOT / "examples" / "synthetic" / "two_way.toml", p, o, tmp_path / "pest",
                             python="python", iterations=3)
    m = tmp_path / "master"
    m.mkdir()
    ensemble_csv(m / "basin.2.par.csv", ["0", "1", "base"], ["k", "riv"], [[1.0, 2.0], [3.0, 0.5], [2.0, 1.0]])
    ensemble_csv(m / "basin.2.obs.csv", ["0", "1", "base"], ["h1", "h2", "q1"], [[88.0, 88.1, 0.001]] * 3)
    opts = K.restart(pst, m, 2, 4)
    d = pst.parent
    lines = pst.read_text().splitlines()
    assert lines[lines.index("* control data") + 7].split()[0] == "4"
    pp = [ln for ln in lines if ln.startswith("++")]
    assert "++ ies_par_en(restart.par.csv)" in pp and "++ ies_restart_obs_en(restart.obs.csv)" in pp
    assert "++ ies_initial_lambda(-100.0)" in pp and "++ ies_autoadaloc(true)" in pp and "++ ies_no_noise(false)" in pp
    assert len(pp) == len({x.split("(")[0] for x in pp})  # each option once
    noise = K.read_ensemble(d / "restart.noise.csv")
    assert noise.realizations == ["0", "1", "base"] and noise.row("1") == {"h1": 88.5, "h2": 88.6, "q1": 0.002}
    assert (d / "restart.par.csv").read_text() == (m / "basin.2.par.csv").read_text()
    assert opts["ies_initial_lambda"] == -100.0
    # the model changed: the ensemble runs again, and the outputs aren't offered
    K.restart(pst, m, 2, 2, rerun=True, lambda_factor=10)
    pp = [ln for ln in pst.read_text().splitlines() if ln.startswith("++")]
    assert not any("ies_restart_obs_en" in x for x in pp) and not (d / "restart.obs.csv").exists()
    assert "++ ies_initial_lambda(-10.0)" in pp
    with pytest.raises(FileNotFoundError, match="iteration 5"):
        K.restart(pst, m, 5, 2)


@pytest.mark.slow
def test_validate_member(tmp_path, swatplus):
    """The median member run over the whole period by the forward model, scored by period."""
    import json
    import shutil
    d = tmp_path / "synthetic"
    shutil.copytree(ROOT / "examples" / "synthetic", d, ignore=shutil.ignore_patterns("__marimo__", "maps"))
    cfg = d / "two_way.toml"
    cfg.write_text(cfg.read_text().replace("[run]\n", "[run]\ndays = 40\n"))
    p, o = pest_case(tmp_path)
    e = ensemble_csv(tmp_path / "it.par.csv", ["0", "1", "2"], ["k", "riv"],
                     [[0.5, 0.1], [2.0, 1.000000000001 * 10], [5.0, 10.0]])
    res = K.validate_member(cfg, p, e, o, tmp_path / "pick", {"cal": ("2010-01-01", "2010-02-01"),
                                                             "val": ("2010-02-02", "2010-02-09")})
    assert res["realization"] == "1" and res["parameters"] == {"k": 2.0, "riv": 10.0}  # put on its bound
    assert set(res["statistics"]["cal"]) == {"head:pw1", "flow:cha01"} and set(res["statistics"]["val"]) == {"head:pw1"}
    assert json.loads((tmp_path / "pick" / "member.json").read_text())["realization"] == "1"
    assert [q.value for q in K.read_parameters(tmp_path / "pick" / "parameters.csv")] == [2.0, 10.0]


def test_diagnose_pinned_and_collapsed(tmp_path, capsys):
    """Iteration 0 spread over the prior; by iteration 2, k sits at its lower bound in most realizations and riv's
    spread has collapsed; at iteration 3 everything has."""
    from basinledger.__main__ import main
    p, _ = pest_case(tmp_path)
    params = K.read_parameters(p)
    m = tmp_path / "master"
    m.mkdir()
    rng = np.random.default_rng(3)
    names = [str(i) for i in range(20)]
    k0, r0 = 10 ** rng.uniform(np.log10(0.5), np.log10(5), 20), 10 ** rng.uniform(-1, 1, 20)
    ensemble_csv(m / "basin.0.par.csv", names, ["k", "riv"], np.c_[k0, r0])
    k2 = np.where(np.arange(20) < 14, 0.5, 2.0)
    ensemble_csv(m / "basin.2.par.csv", names, ["k", "riv"], np.c_[k2, 1.0 + 1e-4 * rng.normal(size=20)])
    ensemble_csv(m / "basin.3.par.csv", names, ["k", "riv"], np.c_[2.0 + 1e-6 * np.arange(20), np.full(20, 1.0)])
    (m / "basin.phi.actual.csv").write_text("iteration,total_runs,mean,standard_deviation,min,max," + ",".join(names)
                                            + "\n" + "".join(f"{i},20,1,1,1,1," + ",".join(["100.0"] * 20) + "\n"
                                                              for i in (0, 2, 3)))
    d = K.diagnose(m, "basin", params)
    it0, it2, it3 = (d["iterations"][i] for i in (0, 2, 3))
    assert not it0["pinned"] and not it0["collapsed"] and it0["parameters"]["k"]["spread_of_prior"] == 1.0
    assert it2["pinned"] == ["k"] and it2["parameters"]["k"]["at_lower"] == 0.7 and it2["collapsed"] == ["riv"]
    assert it3["ensemble_collapsed"] and it3["phi"]["mean"] == 100.0
    assert d["iterations"][2]["parameters"]["k"]["median"] == pytest.approx(0.5)
    lines = K.diagnosis_lines(d)
    assert "pinned at a bound: k (lower)" in lines[1] and "THE ENSEMBLE COLLAPSED" in lines[2]
    assert main(["diagnose", str(m), "basin", str(p), "--json", str(tmp_path / "d.json")]) == 1
    assert "iteration 3" in capsys.readouterr().out and (tmp_path / "d.json").exists()
    with pytest.raises(FileNotFoundError):
        K.diagnose(tmp_path, "basin", params)

"""Scenarios across a calibration's ensemble, as paired differences (ensemble.py), on the synthetic two-way example."""

from __future__ import annotations

import json
import warnings

import numpy as np
import pytest

from basinledger import config as C
from basinledger import ensemble as E
from basinledger.analysis import read_ledger
from conftest import ROOT, RUNS


def metrics(case, run_folder):
    """After the warm-up: the mean groundwater discharge to the channel and what the well delivered."""
    t = read_ledger(run_folder / "outputs" / "ledger.csv")
    late = slice(60, None)
    return {"to_stream_m3_d": float(np.nanmean(t["exchange:cha01:to_stream"][late])),
            "well_m3": float(np.nansum(t.get("route:well:pw1:delivered", np.zeros(1))[late]))}


def test_paired_summary():
    recs = [{"member": str(i), "cases": {"base": {"q": 10.0 + i, "t": 5.0}, "well": {"q": 9.0 + i, "t": 5.0 + i}}}
            for i in range(5)]
    s = E.paired_summary(recs)
    assert s["base"] == "base" and s["members"] == 5
    assert s["cases"]["well"]["q"]["change"]["median"] == -1.0 and s["cases"]["well"]["q"]["same_sign_share"] == 1.0
    assert s["cases"]["well"]["t"]["change"]["min"] == 0.0 and s["cases"]["well"]["t"]["same_sign_share"] == 0.8
    assert s["base_metrics"]["q"]["median"] == 12.0 and s["base_metrics"]["q"]["max"] == 14.0
    with pytest.raises(ValueError, match="no records"):
        E.paired_summary([])


def test_members_from_an_ensemble(tmp_path):
    p = tmp_path / "parameters.csv"
    p.write_text("name,model,target,value,lower,upper,transform\nK,modflow6,npf.k:all,2,0.5,5,log\n"
                 "riv,modflow6,riv.cond:all,1,0.1,10,log\n")
    e = tmp_path / "e.csv"
    e.write_text("real_name,k,riv\n0,0.4999999999,1.5\n1,3.0,0.2\nbase,2.0,1.0\n")
    m = E.members_from_ensemble(e, p, names=["0", "1"])
    assert list(m) == ["0", "1"] and [x.value for x in m["0"]] == [0.5, 1.5]  # put on its bound
    assert m["1"][0].name == "K" and m["1"][0].lower == 0.5
    with pytest.raises(KeyError, match="no realizations"):
        E.members_from_ensemble(e, p, names=["7"])


@pytest.mark.slow
def test_an_ensemble_of_cases(tmp_path, swatplus):
    """Two realizations, each warmed up and run with no user, with no user again, and with the well: the case with
    no change is the base bit for bit (a change of zero), the well's isn't, and the realizations differ."""
    cfg = C.load(ROOT / "examples" / "synthetic" / "two_way.toml")
    cfg.run_folder = RUNS
    cfg.days = 150
    p = tmp_path / "parameters.csv"
    p.write_text("name,model,target,value,lower,upper,transform\nk,modflow6,npf.k:all,1,0.2,5,log\n")
    e = tmp_path / "e.csv"
    e.write_text("real_name,k\na,0.5\nb,3.0\n")
    members = E.members_from_ensemble(e, p)
    cases = {"base": E.Case(users=False), "again": E.Case(users=False), "well": E.Case(users=True)}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        recs = E.run_ensemble(cfg, members, cases, 60, metrics, tmp_path / "ens", workers=2)
    assert [r["member"] for r in recs] == ["a", "b"]
    s = E.paired_summary(recs)
    same = s["cases"]["again"]["to_stream_m3_d"]["change"]
    assert same["max"] == 0.0 == same["min"]
    assert s["cases"]["well"]["well_m3"]["change"]["min"] > 0
    assert s["cases"]["well"]["to_stream_m3_d"]["same_sign_share"] == 1.0
    assert recs[0]["cases"]["base"]["to_stream_m3_d"] != recs[1]["cases"]["base"]["to_stream_m3_d"]
    assert not (tmp_path / "ens" / "ra").exists()  # run folders deleted
    # a record already written is read, not run again
    (tmp_path / "ens" / "a.json").write_text(json.dumps(recs[0] | {"read": True}))
    again = E.run_ensemble(cfg, {"a": members["a"]}, cases, 60, metrics, tmp_path / "ens")
    assert again[0]["read"] is True

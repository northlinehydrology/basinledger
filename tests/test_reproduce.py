"""Reproduction between versions (reproduce.py; testing.md, tier 6): two runs' outputs compared bit for bit."""

from __future__ import annotations

import json

import pytest

from basinledger import reproduce as R
from basinledger.__main__ import main


def outputs(folder, series, ledger):
    (folder / "outputs").mkdir(parents=True)
    (folder / "outputs" / "series.csv").write_text(series)
    (folder / "outputs" / "ledger.csv").write_text(ledger)
    return folder


SERIES = "day,date,flow:cha01,head:pw1\n0,2010-01-01,0.1,88.5\n1,2010-01-02,0.2,88.25\n"
LEDGER = "day,date,recharge:sent,recharge:received\n0,2010-01-01,5.0,5.0\n1,2010-01-02,nan,nan\n"


def test_the_same_runs(tmp_path):
    a = outputs(tmp_path / "a", SERIES, LEDGER)
    b = outputs(tmp_path / "b", SERIES, LEDGER)
    r = R.compare_outputs(a, b)
    assert r["bit_identical"] and r["files"]["ledger.csv"]["columns"] == 2  # NaN in both is the same
    assert R.compare_outputs(a / "outputs", b / "outputs")["bit_identical"]  # an outputs folder will do


def test_a_difference_found_and_measured(tmp_path, capsys):
    a = outputs(tmp_path / "a", SERIES, LEDGER)
    b = outputs(tmp_path / "b", SERIES.replace("88.25", "88.25000000000001"), LEDGER.replace("nan,nan", "nan,1.0"))
    r = R.compare_outputs(a, b)
    s, led = r["files"]["series.csv"], r["files"]["ledger.csv"]
    assert not r["bit_identical"] and s["columns_differing"] == 1
    assert s["largest_difference"]["column"] == "head:pw1" and 0 < s["largest_difference"]["value"] < 1e-13
    assert led["largest_difference"] == {"column": "recharge:received", "value": float("inf")}  # a number for none
    assert main(["compare", str(a), str(b), "--json", str(tmp_path / "c.json")]) == 1
    assert "1 differing" in capsys.readouterr().out and json.loads((tmp_path / "c.json").read_text())["files"]


@pytest.mark.parametrize("change, what", [
    (lambda s: s.replace(",head:pw1", ",head:pw2"), "columns_only_in_one"),
    (lambda s: s.rsplit("1,2010-01-02", 1)[0], "days"),
    (lambda s: s.replace("2010-01-01,0.0,", "2010-01-01,-0.0,"), "sign of zero"),
])
def test_columns_days_and_bits(tmp_path, change, what):
    a = outputs(tmp_path / "a", SERIES.replace("0.1,", "0.0,"), LEDGER)
    b = outputs(tmp_path / "b", change(SERIES.replace("0.1,", "0.0,")), LEDGER)
    r = R.compare_outputs(a, b)["files"]["series.csv"]
    assert not r["bit_identical"]
    if what == "columns_only_in_one":
        assert r["columns_only_in_one"] == ["head:pw1", "head:pw2"]
    elif what == "days":
        assert r["days"] == [2, 1] and not r["same_dates"]
    else:
        assert r["columns_differing"] == 1 and r["largest_difference"]["value"] == 0.0


@pytest.mark.slow
def test_a_run_reproduces_itself(tmp_path, swatplus):
    """The driver run twice from the same inputs: its outputs the same to the bit."""
    from conftest import synthetic_config

    from basinledger.driver import Basin
    for name in ("one", "two"):
        cfg = synthetic_config()
        cfg.run_folder = tmp_path
        b = Basin(cfg, run=name, days=40)
        b.run()
        b.write_outputs()
        b.finalize()
    assert R.compare_outputs(tmp_path / "one", tmp_path / "two")["bit_identical"]

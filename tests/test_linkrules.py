"""Links given by rule (linkrules.py): a HEC-HMS outlet's shares from a CSV's column. No engine is started: the configs
here are read as on a machine without HEC-HMS."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from basinledger import config as C
from basinledger import linkrules


@pytest.fixture(autouse=True)
def no_engines(monkeypatch):
    for k in ("HECHMS_HOME", "HECRAS_ENGINE"):
        monkeypatch.delenv(k, raising=False)


HMS = """name = "rule-test"
[run]
start = 2020-01-01
days = 1
[forcing]
p = "p.csv"
[hechms]
project = "x.hms"
run = "r"
rain = {{P1 = "forcing:p"}}
outlets = {{J1 = {j1}}}
[[users]]
name = "plant"
component = "basinledger.testing:SyntheticUser"
withdrawal = "offsite:wells"
return = "hms:In"
"""
RULE = '{by = "area_km2", from = "laterals.csv", over = ["outfall:a", "outfall:b", "outfall:c"]}'


def rule_config(tmp_path, j1=RULE, laterals="route,area_km2\noutfall:a,1.5\noutfall:b,2.25\noutfall:c,7.1\noutfall:d,0\n"):
    (tmp_path / "laterals.csv").write_text(laterals)
    p = tmp_path / "basin.toml"
    p.write_text(HMS.format(j1=j1))
    return p


def test_a_rules_table_travels_in_a_shared_run(tmp_path):
    """Whatever the table is called: a name with no ending is known for a file only by the config's own reading of it."""
    from basinledger import share
    p = rule_config(tmp_path)
    (tmp_path / "laterals.csv").rename(tmp_path / "laterals")
    p.write_text(p.read_text().replace("laterals.csv", "laterals"))
    assert share.plan(p).files[tmp_path.resolve() / "laterals"] == "data/laterals"


def test_a_rule_gives_ordinary_shares(tmp_path):
    """The rule's shares are the written ones', in ``over``'s order, and the config keeps the rule and what it gave."""
    cfg = C.load(rule_config(tmp_path), engines=False)
    total = math.fsum((1.5, 2.25, 7.1))
    want = {"outfall:a": 1.5 / total, "outfall:b": 2.25 / total, "outfall:c": 7.1 / total}
    assert cfg.hechms["outlets"]["J1"] == want and list(cfg.hechms["outlets"]["J1"]) == list(want)
    (rule,) = cfg.link_rules
    assert rule["element"] == "J1" and rule["shares"] == want and len(rule["sha256"]) == 64
    written = "{" + ", ".join(f'"{r}" = {s!r}' for r, s in want.items()) + "}"
    assert C.load(rule_config(tmp_path, written), engines=False).hechms["outlets"] == cfg.hechms["outlets"]
    assert Path(rule["from"]).is_absolute()   # the run's own record keeps where the file was


@pytest.mark.parametrize("fixed", ["{part = 38.6, of = 52.5}", repr(38.6 / 52.5)])
def test_a_rules_fixed_share(tmp_path, fixed):
    """The study's own share first, whole; the rule splits what it leaves."""
    cfg = C.load(rule_config(tmp_path, RULE[:-1] + f', fixed = {{"outfall:top" = {fixed}}}}}'), engines=False)
    got, total = cfg.hechms["outlets"]["J1"], math.fsum((1.5, 2.25, 7.1))
    assert list(got) == ["outfall:top", "outfall:a", "outfall:b", "outfall:c"]
    assert got["outfall:top"] == 38.6 / 52.5 and got["outfall:b"] == (1 - 38.6 / 52.5) * (2.25 / total)
    assert math.fsum(got.values()) == pytest.approx(1.0, abs=1e-15)


def test_a_changed_file_moves_the_shares(tmp_path):
    a = C.load(rule_config(tmp_path), engines=False).link_rules[0]
    b = C.load(rule_config(tmp_path, laterals="route,area_km2\noutfall:a,1\noutfall:b,1\noutfall:c,2\n"),
               engines=False).link_rules[0]
    assert b["shares"] == {"outfall:a": 0.25, "outfall:b": 0.25, "outfall:c": 0.5} and a["sha256"] != b["sha256"]


@pytest.mark.parametrize("change, match", [
    (lambda r: r.replace("area_km2", "length_m"), "needs the columns route and length_m"),
    (lambda r: r.replace("laterals.csv", "none.csv"), "no file"),
    (lambda r: r.replace('"outfall:c"', '"outfall:x"'), r"no row for \['outfall:x'\]"),
    (lambda r: r.replace('"outfall:c"', '"outfall:d"'), "a number above 0 for each route"),
    (lambda r: r.replace('"outfall:c"', '"outfall:a"'), "each once"),
    (lambda r: r.replace("over =", "among ="), "a rule takes by"),
    (lambda r: r[:-1] + ', fixed = {"outfall:a" = 0.5}}', "in fixed and in over"),
    (lambda r: r[:-1] + ', fixed = {"outfall:t" = 1.0}}', "above 0 and below 1"),
    (lambda r: r[:-1] + ', fixed = {"outfall:t" = 0.5, "outfall:u" = 0.5}}', "leaving nothing"),
    (lambda r: r[:-1] + ', fixed = {"outfall:t" = {part = 60, of = 52.5}}}', "no more than the whole"),
])
def test_rule_refusals(tmp_path, change, match):
    with pytest.raises(ValueError, match=match):
        C.load(rule_config(tmp_path, change(RULE)), engines=False)


def test_a_route_twice_in_the_file(tmp_path):
    with pytest.raises(ValueError, match="line 3: route 'outfall:a' is there twice"):
        C.load(rule_config(tmp_path, laterals="route,area_km2\noutfall:a,1\noutfall:a,1\n"), engines=False)


def test_written_shares_are_not_a_rule():
    assert not linkrules.is_rule({"ras:a": 0.5, "ras:b": 0.5}) and not linkrules.is_rule("ras:a")

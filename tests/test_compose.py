"""A run described from its config (compose.py). No engine is started: the HEC configs here are read as on a machine
without HEC-HMS or HEC-RAS."""

from __future__ import annotations

import json
import math
import re
import tomllib
from pathlib import Path

import pytest
from conftest import ROOT
from test_linkrules import RULE, rule_config

from basinledger import compose
from basinledger import config as C
from basinledger.__main__ import main
from basinledger.routes import KINDS

EXAMPLES = [p for p in sorted((ROOT / "examples").glob("*/*.toml")) if "run" in tomllib.loads(p.read_text())]
ROUTE = re.compile(rf"^({'|'.join(KINDS)}|utility):.+")


@pytest.fixture(autouse=True)
def no_engines(monkeypatch):
    for k in ("HECHMS_HOME", "HECRAS_ENGINE"):
        monkeypatch.delenv(k, raising=False)


def _routes(x, skip=()) -> set[str]:
    """Every route written anywhere in a table, as a value or a key."""
    if isinstance(x, dict):
        return set().union(*(_routes(v) | _routes(k) for k, v in x.items() if k not in skip), set())
    if isinstance(x, list):
        return set().union(*(_routes(v) for v in x), set())
    return {x} if isinstance(x, str) and ROUTE.match(x) else set()


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: f"{p.parent.name}-{p.stem}")
def test_every_route_is_a_link(path):
    """Every route an example's config names is on a link of its description, so a new kind of link can't be left out
    unseen; every link's ends are parts or outside it; and the whole is JSON."""
    d = compose.describe(path)
    raw = tomllib.loads(path.read_text())
    named = set()
    for section in ("users", "utilities", "sites", "hechms", "hecras", "exchange", "transfers", "irrigation"):
        named |= _routes(raw.get(section, {}))
    named -= {"offsite:none"}
    linked = {ln.get(k) for ln in d["links"] for k in ("route", "loss", "source")}
    fields = {f"wellfield:{w['name']}" for w in raw.get("wellfields", [])}
    assert named - linked - fields == set()
    ids = {p["id"] for p in d["parts"]} | {o["id"] for o in d["outside"]}
    assert len(ids) == len(d["parts"]) + len(d["outside"])
    assert all(ln["from"] in ids and ln["to"] in ids for ln in d["links"])
    # a link's port is one its model's files hold, wherever they were read
    held = {p["id"]: {x["id"] for k in p["ports"] for x in k["items"]} for p in d["parts"] if p.get("ports")}
    for ln in d["links"]:
        for end in ("from", "to"):
            if ln[end] in held and ln.get(f"{end}_port") and ln["carries"] == "water":
                assert ln[f"{end}_port"] in held[ln[end]] or ln[end] in ("swatplus", "modflow6"), ln
    assert d["summary"] and compose.text(d)
    assert json.loads(json.dumps(d)) == d
    # the same document on any computer: the config by its name, files from its folder or from ~
    assert d["config"] == path.name and str(Path.home()) not in json.dumps(d)


def test_two_way_and_users():
    d = compose.describe(C.load(ROOT / "examples/synthetic/town.toml"))
    by = {(ln["from"], ln["to"], ln["what"]): ln for ln in d["links"]}
    assert by["swatplus", "modflow6", "stream-aquifer exchange"]["two_way"] is True
    assert "two_way" not in by["swatplus", "modflow6", "recharge"]
    assert by["modflow6", "utility:town", "supply"]["route"] == "well:pw2"
    assert ("modflow6", "user:plant", "withdrawal") in by and ("user:plant", "outfall:offsite", "return") in by
    assert [p["kind"] for p in d["parts"]] == ["model", "model", "system", "user"]
    assert by["modflow6", "user:plant", "withdrawal"]["from_port"] == "pw1"
    jobs = {j["job"]: j["parts"] for j in d["jobs"]}
    assert jobs["runoff"] == jobs["channels"] == ["swatplus"] and jobs["groundwater"] == ["modflow6"]
    assert jobs["floodplain"] == [] and jobs["water users"] == ["user:plant"]


def test_a_classs_land_routes_are_links():
    """A class of customers' ``land_to``: a link from its system to each route's part, with the route's share."""
    cfg = C.load(ROOT / "examples/synthetic/site_land_route.toml", engines=False)
    cfg.utilities = [{"name": "city_reuse", "sources": [{"route": "offsite:plant", "share": 1.0}],
                      "outfall": "offsite:city_reuse_sewer",
                      "customers": [{"name": "reclaimed", "demand": 0.001, "sewered": 0.0, "land": 1.0, "land_to": [
                          {"route": "land:campus:lawns", "share": 0.6}, {"route": "offsite:parks", "share": 0.4}]},
                          {"name": "yards", "demand": 0.001, "land": 0.5, "land_to": "offsite:yards"}]}]
    by = {ln["route"]: ln for ln in compose.links(cfg) if ln["from"] == "utility:city_reuse"}
    site = by["land:campus:lawns"]
    assert (site["to"], site["to_port"], site["share"]) == ("site:campus", "lawns", 0.6)
    assert site["what"] == "water on the land, reclaimed"
    assert (by["offsite:parks"]["to"], by["offsite:parks"]["share"]) == ("offsite:parks", 0.4)
    assert by["offsite:yards"]["what"] == "water on the land, yards" and "share" not in by["offsite:yards"]


def test_engines_are_needed_to_run_not_to_describe():
    path = ROOT / "examples/hec/hms_ras.toml"
    with pytest.raises(ValueError, match="no HEC-HMS"):
        C.load(path)
    cfg = C.load(path, engines=False)
    assert cfg.hechms["hms"] is None and cfg.hecras["engine"] is None
    d = compose.describe(cfg)
    assert {"hechms", "hecras"} <= {p["id"] for p in d["parts"]}
    assert any(ln["from"] == "hechms" and ln["to"] == "hecras" for ln in d["links"])


def test_offers_a_site():
    pytest.importorskip("epaswmm_bmi")
    (site,) = compose.offers(ROOT / "examples/synthetic/site_reuse.toml")
    assert site["jobs"] == ["urban drainage"]
    ports = {p["what"]: p["items"] for p in site["ports"]}
    assert ports["outfalls"] == [{"id": "OUT1", "linked": ["outfall:creek"]}]
    assert [p["needs_link"] for p in site["ports"]][:5] == [True, False, False, False, True]
    assert ports["storage units"] == [{"id": "ST1", "linked": ["user:plant"]}]
    assert [x["id"] for x in ports["junctions"]] == ["J1", "J2", "J3"]


BASIN = """Basin: b
     Unit System: Metric
End:

Subbasin: HW
     Area: 52.5
     Downstream: J1
End:

Junction: J1
End:

Source: In
     Flow Method: GAGE_FLOW
     Flow Gage: q in
     Downstream: J2
End:

Junction: J2
End:
"""
MET = """Meteorology: m
     Precipitation Method: Specified Average
End:

Subbasin: HW
     Gage: P1
End:
"""
def test_offers_hechms_shows_what_is_open(tmp_path):
    """An outlet with no route shows as unlinked, a source with a user's return as linked."""
    pytest.importorskip("hechms_bmi")
    project = "Project: x\nEnd:\n\nBasin: b\n     Filename: b.basin\nEnd:\n\nPrecipitation: m\n     Filename: m.met\nEnd:\n"
    for f, text in (("x.hms", project),
                    ("x.run", "Run: r\n     Basin: b\n     Precip: m\nEnd:\n"), ("b.basin", BASIN), ("m.met", MET)):
        (tmp_path / f).write_text(text)
    (hms,) = compose.offers(rule_config(tmp_path))
    assert "unread" not in hms, hms
    ports = {p["what"]: p["items"] for p in hms["ports"]}
    assert ports["outlets"] == [{"id": "J1", "linked": ["outfall:a", "outfall:b", "outfall:c"]}, {"id": "J2"}]
    assert ports["sources"] == [{"id": "In", "linked": ["user:plant"]}]
    assert ports["subbasins"] == [{"id": "HW", "area_km2": pytest.approx(52.5)}]


def test_offers_says_why_a_model_is_not_read(tmp_path):
    (hms,) = compose.offers(rule_config(tmp_path))
    assert hms["ports"] == [] and hms["unread"]


def test_a_rule_is_in_the_composition(tmp_path):
    """The document keeps the rule with its file by name, and each link it gave says which rule."""
    cfg = C.load(rule_config(tmp_path), engines=False)
    (rule,), (described,) = cfg.link_rules, compose.describe(cfg)["rules"]
    assert described["from"] == "laterals.csv" and described["sha256"] == rule["sha256"]
    ls = [ln for ln in compose.links(cfg) if ln.get("from_port") == "J1"]
    assert [ln["by"] for ln in ls] == ["area_km2"] * 3 and math.fsum(ln["share"] for ln in ls) == pytest.approx(1.0)
    fixed = C.load(rule_config(tmp_path, RULE[:-1] + ', fixed = {"outfall:top" = 0.5}}'), engines=False)
    by = {ln["route"]: ln.get("by") for ln in compose.links(fixed) if ln.get("from_port") == "J1"}
    assert by["outfall:top"] is None and by["outfall:a"] == "area_km2"


def test_commands(tmp_path, capsys):
    src = ROOT / "examples/synthetic/town.toml"
    out = tmp_path / "links.json"
    assert main(["links", str(src), "--json", str(out)]) == 0
    said = capsys.readouterr().out
    assert "SWAT+ for the runoff and channels, MODFLOW 6 for the groundwater, with 1 water system and 1 water user" in said
    assert "SWAT+ <-> MODFLOW 6\n      stream-aquifer exchange: next day" in said and "recharge, by aquifer" in said
    d = json.loads(out.read_text())
    assert d["format"] == compose.FORMAT and "ports" in d["parts"][0]
    assert main(["offers", str(src)]) == 0
    assert "not read: the study's builder" in capsys.readouterr().out

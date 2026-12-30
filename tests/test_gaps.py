"""What doesn't line up between a config's names and its models' files (gaps.py): each kind of name, broken on purpose.
No model is started."""

from __future__ import annotations

import tomllib
from types import SimpleNamespace

import pytest
from conftest import ROOT
from test_compose import BASIN, MET
from test_linkrules import HMS

from basinledger import compose, gaps
from basinledger.__main__ import main
from basinledger.config import load, swatplus_refdata

EXAMPLES = [p for p in sorted((ROOT / "examples").glob("*/*.toml")) if "run" in tomllib.loads(p.read_text())]


@pytest.fixture(autouse=True)
def no_engines(monkeypatch):
    for k in ("HECHMS_HOME", "HECRAS_ENGINE"):
        monkeypatch.delenv(k, raising=False)


def wrong(d) -> list[dict]:
    return [x for x in d["gaps"] if x["kind"] != "unread"]


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: f"{p.parent.name}-{p.stem}")
def test_the_examples_line_up(path):
    """A config that runs has nothing wrong, and a model whose files weren't read is said to be unchecked."""
    d = compose.describe(path)
    assert wrong(d) == []
    assert {x["part"] for x in d["gaps"]} == {p["id"] for p in d["parts"] if "unread" in p}


# ---------- HEC-RAS: parts as compose reads them, so no plan is needed ----------
R = "River: Fox  Reach: Main  RS: "
TOP, LAT, LONG = R + "900", R + "800 to 700", R + "600 to 100"


def ras(boundaries, links=(), outlets=("Fox/Main/10",)):
    named = {v: k for k, v in boundaries.items()}
    part = {"id": "hecras", "kind": "model", "model": "hecras", "label": "HEC-RAS", "ports": [
        {"what": "flow boundaries", "how": "", "needs_link": False,
         "items": [{"id": named.get(x, x), **({"label": x} if x in named else {})} for x in (TOP, LAT, LONG)]},
        {"what": "cross sections", "how": "", "needs_link": False,
         "items": [{"id": f"Fox/Main/{s}"} for s in (900, 800, 700, 600, 100, 10)]}]}
    cfg = SimpleNamespace(hecras={"boundaries": boundaries, "outlets": dict.fromkeys(outlets, "outfall:x")})
    return gaps.find(cfg, [part], [{"setting": "[[users]] u", **ln} for ln in links])


def into(route):
    return {"from": "user:u", "to": "hecras", "route": route}


def out_of(route):
    return {"from": "hecras", "to": "user:u", "route": route}


def test_hecras_lines_up():
    assert ras({"top": TOP, "a": LAT}, [into("ras:top"), into("ras:a"), out_of("ras:a")]) == []


def test_hecras_a_boundary_not_in_the_plan():
    """The nearest are by river station: the lateral covering that stretch first, whatever its middle."""
    (g,) = ras({"gain": R + "590 to 580"})
    assert (g["kind"], g["part"], g["port"], g["setting"]) == ("missing", "hecras", "gain", "[hecras] boundaries")
    assert g["near"][0] == LONG and "590 to 580" in g["text"]


def test_hecras_a_route_with_no_boundary():
    (g,) = ras({"intake": LAT}, [into("ras:intak")])
    assert g["kind"] == "missing" and g["port"] == "intak" and g["near"] == ["intake"]
    assert g["setting"] == "[[users]] u"


def test_hecras_a_loss_is_checked_too():
    ex = {"from": "modflow6", "to": "hecras", "route": "ras:a", "loss": "ras:b"}
    (g,) = ras({"a": LAT}, [ex])
    assert g["port"] == "b"


def test_hecras_no_withdrawal_at_the_upstream_end():
    (g,) = ras({"top": TOP}, [out_of("ras:top")])
    assert g["kind"] == "direction" and g["port"] == "top"


def test_hecras_outlets():
    (g,) = ras({}, outlets=("Fox/Main/11",))
    assert g["kind"] == "missing" and "Fox/Main/10" in g["near"]
    (g,) = ras({}, outlets=())
    assert g["kind"] == "unlinked" and g["setting"] == "[hecras] outlets"


def test_hecras_outlets_are_the_open_ends():
    """Where the geometry says how each reach ends: an open end needs an outlet, and only an open end is one."""
    def ends(outlets):
        part = {"id": "hecras", "kind": "model", "model": "hecras", "label": "HEC-RAS", "ports": [
            {"what": "cross sections", "how": "", "needs_link": False, "items": [
                {"id": "Fox/Upper/9"}, {"id": "Fox/Upper/5", "end": "junction Mill"}, {"id": "Fox/Lower/4"},
                {"id": "Fox/Lower/1", "end": "open"}]}]}
        cfg = SimpleNamespace(hecras={"boundaries": {}, "outlets": dict.fromkeys(outlets, "outfall:x")})
        return [(g["kind"], g["port"]) for g in gaps.find(cfg, [part], [])]
    assert ends(["Fox/Lower/1"]) == []
    assert ends([]) == [("unlinked", "Fox/Lower/1")]
    assert ends(["Fox/Lower/1", "Fox/Upper/5"]) == [("direction", "Fox/Upper/5")]
    assert ends(["Fox/Lower/1", "Fox/Lower/4"]) == [("direction", "Fox/Lower/4")]


# ---------- HEC-HMS: a small project's own files ----------
def hms(tmp_path, change=lambda t: t):
    pytest.importorskip("hechms_bmi")
    project = "Project: x\nEnd:\n\nBasin: b\n     Filename: b.basin\nEnd:\n\nPrecipitation: m\n     Filename: m.met\nEnd:\n"
    config = HMS.format(j1='"outfall:a", J2 = "outfall:b"')
    for f, text in (("x.hms", project), ("x.run", "Run: r\n     Basin: b\n     Precip: m\nEnd:\n"), ("b.basin", BASIN),
                    ("m.met", MET), ("basin.toml", change(config))):
        (tmp_path / f).write_text(text)
    return compose.describe(tmp_path / "basin.toml")


@pytest.mark.parametrize("change, want", [
    (lambda t: t, []),
    (lambda t: t.replace(', J2 = "outfall:b"', ""), [("unlinked", "J2")]),
    (lambda t: t.replace("J2 =", "J3 ="), [("missing", "J3"), ("unlinked", "J2")]),
    (lambda t: t.replace("P1 =", "P2 ="), [("missing", "P2"), ("unlinked", "P1")]),
    (lambda t: t.replace("hms:In", "hms:Inn"), [("missing", "Inn")]),
    (lambda t: t.replace("offsite:wells", "hms:In").replace('return = "hms:In"', 'return = "outfall:c"'),
     [("direction", "In")]),
])
def test_hechms(tmp_path, change, want):
    assert [(g["kind"], g["port"]) for g in wrong(hms(tmp_path, change))] == want


# ---------- SWMM and SWAT+: the examples, one name changed ----------
def edited(tmp_path, name, *changes):
    src = ROOT / "examples/synthetic" / name
    text = src.read_text()
    for a, b in changes:
        assert a in text, a
        text = text.replace(a, b)
    for f in ("site", "maps", "weather"):   # the files the config names, from the copy's folder
        (tmp_path / f).symlink_to(src.parent / f)
    for f in src.parent.glob("*.toml"):
        if f.name != name:
            (tmp_path / f.name).symlink_to(f)
    (tmp_path / name).write_text(text)
    return compose.describe(tmp_path / name)


@pytest.mark.parametrize("change, want", [
    (("swmm:campus:J3", "swmm:campus:J9"), [("missing", "J9")]),
    (("{OUT1 =", "{OUT2 ="), [("missing", "OUT2"), ("unlinked", "OUT1")]),
])
def test_a_site(tmp_path, change, want):
    pytest.importorskip("epaswmm_bmi")
    assert [(g["kind"], g["port"]) for g in wrong(edited(tmp_path, "site_user.toml", change))] == want


def test_a_site_with_nothing_linked_is_read_and_not_run(tmp_path):
    """A site just named is described with its outfall open; loading it to run refuses it, as before."""
    pytest.importorskip("epaswmm_bmi")
    inp = ROOT / "examples/synthetic/site/campus.inp"
    f = tmp_path / "basin.toml"
    f.write_text(f'name = "n"\n[run]\nstart = 2010-01-01\ndays = 3\n[[sites]]\nname = "campus"\ninp = "{inp.as_posix()}"\n')
    assert ("unlinked", "OUT1") in [(g["kind"], g["port"]) for g in compose.describe(f)["gaps"]]
    with pytest.raises(ValueError, match="needs outfalls"):
        load(f)


def test_a_site_gives_water_from_storage_only():
    held = {"junctions": ["J1"], "storage units": ["ST1"], "outfalls": [], "rain gages": []}
    part = {"id": "site:c", "kind": "model", "model": "swmm", "label": "EPA SWMM", "ports": [
        {"what": k, "how": "", "needs_link": False, "items": [{"id": x} for x in v]} for k, v in held.items()]}
    cfg = SimpleNamespace(sites=[SimpleNamespace(name="c", outfalls={}, rain={})])
    take = [{"from": "site:c", "to": "user:u", "route": f"swmm:c:{n}", "setting": "s"} for n in ("ST1", "J1")]
    (g,) = gaps.find(cfg, [part], take)
    assert g["kind"] == "direction" and g["port"] == "J1" and g["near"] == ["ST1"]


def test_swatplus(tmp_path):
    """A point source's name is the config's own; the channel it goes to is SWAT+'s."""
    if not (swatplus_refdata() / "Osu_1hru").is_dir():   # its files are read; SWAT+ itself isn't needed
        pytest.skip(f"no SWAT+ refdata at {swatplus_refdata()}")
    (g,) = wrong(edited(tmp_path, "surface.toml", ('{name = "wwtp", channel = "cha01"}', '{name = "wwtp", channel = "cha1"}')))
    assert (g["kind"], g["port"], g["near"]) == ("missing", "wwtp", ["cha01"])


def test_swatplus_a_place_over_several_channels():
    """A place of use over several channels is a route of its own; only a name that is neither is a gap."""
    cfg = SimpleNamespace(point_sources=[], places_of_use=[("farms_1", "cha01"), ("farms_2", "cha02")],
                          place_groups={"farms": (("farms_1", 0.75), ("farms_2", 0.25))})
    part = {"id": "swatplus", "kind": "model", "model": "swatplus", "label": "SWAT+", "ports": [
        {"what": "channels", "how": "", "needs_link": False, "items": [{"id": x} for x in ("cha01", "cha02")]}]}

    def draws(name):
        return {"from": "swatplus", "to": f"user:{name}", "carries": "water", "what": "withdrawal",
                "setting": f"[[users]] {name}", "from_port": name, "route": f"swat:place_of_use:{name}"}
    assert gaps.find(cfg, [part], [draws("farms"), draws("farms_2")]) == []
    (g,) = gaps.find(cfg, [part], [draws("farm")])
    assert (g["kind"], g["port"]) == ("missing", "farm")


def test_modflow6_packages():
    def well(name, package, add=False):
        return SimpleNamespace(name=name, package=package, add=add, model=None)
    part = {"id": "modflow6", "kind": "model", "model": "modflow6", "label": "MODFLOW 6", "ports": [
        {"what": "packages of gwf", "how": "", "needs_link": False, "items": [{"id": x} for x in ("rch", "wel", "riv")]}]}
    cfg = SimpleNamespace(recharge_map="m", recharge_add=False, recharge_package="rcha", exchange={"package": "RIV"},
                          wells=[well("pw1", "wel"), well("pw2", "wells"), well("new", "wel_new", add=True)], ground=[])
    assert [(g["port"], g["near"]) for g in gaps.find(cfg, [part], [])] == [("rcha", ["rch"]), ("pw2", ["wel"])]


def test_links_says_what_does_not_line_up(tmp_path, capsys):
    hms(tmp_path, lambda t: t.replace("hms:In", "hms:Inn"))
    assert main(["links", str(tmp_path / "basin.toml")]) == 0
    said = capsys.readouterr().out
    assert "Doesn't line up (1)" in said and "'Inn'" in said and "nearest: 'In'" in said

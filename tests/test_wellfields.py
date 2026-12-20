"""A wellfield: one route over several MODFLOW 6 wells by fixed shares (docs/design/wellfields.md).

A town reporting one withdrawal total pumps it from several wells. ``wellfield:<name>`` splits each day's request by
share; each well is booked as its own route (requested = delivered + shortfall where it may pump less), and the
wellfield as their sum, so the ledger closes per well and in total, every day.

- the config: shares as the HEC-HMS outlets' (above 0, summing to 1 within SHARES_SUM, each route once), wells of
  [[wells]] in one wellfield at most, refusals (tier 0);
- the example (examples/synthetic/wellfield.toml, DISV, two of the three wells added): the split, a well that runs
  dry (AUTO_FLOW_REDUCE), the ledger closing per well and in total, MODFLOW 6's own WEL flows, the user given what the
  wellfield delivered, each well counted once in the groundwater budget (tier 1 and 2);
- the same on a structured grid (DIS), at MODFLOW 6's own steps (a well over several cells among them), and a
  restart to the byte;
- a wellfield's well asked for directly, and a wellfield that isn't one, refused at start-up.
"""

from __future__ import annotations

import dataclasses
import math
import warnings

import numpy as np
import pytest
from conftest import ROOT, RUNS

from basinledger import config as C
from basinledger.units import DAY

EX = ROOT / "examples" / "synthetic"
SHARES = {"well:town_1": 0.4, "well:town_2": 0.3, "well:town_3": 0.3}


def example(**changes):
    cfg = C.load(EX / "wellfield.toml")
    cfg.run_folder = RUNS
    for k, v in changes.items():
        setattr(cfg, k, v)
    return cfg


def run(cfg, name, days, restart=None, save=None):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days, restart=restart)
    try:
        b.run(save[0] if save else None)
        if save:
            b.save(save[1])
        else:
            b.write_outputs()
        b.heads_at_end = b.mf6.head().copy()
        return b, b.ledger.table(), {p: b.mf6.simvals(p) for p in ("wel", "wel_town")}
    finally:
        b.finalize()


# ---------- the config ----------

def test_the_example_reads():
    cfg = example()
    assert cfg.wellfields == {"town": SHARES}
    assert list(cfg.wellfields["town"]) == list(SHARES)   # the config's order
    assert cfg.users[0].withdrawal == "wellfield:town"


def _toml(tmp_path, old, new, extra=""):
    text = (EX / "wellfield.toml").read_text()
    assert old in text
    p = tmp_path / "wellfield.toml"
    p.write_text(text.replace(old, new) + extra)
    return p


WELLS = '{"well:town_1" = 0.4, "well:town_2" = 0.3, "well:town_3" = 0.3}'


@pytest.mark.parametrize("wells, match", [
    ('{"well:town_1" = 0.4, "well:town_2" = 0.3, "well:town_3" = 0.2}', r"the shares sum to 0\.9"),
    ('{"well:town_1" = 0.4, "well:town_2" = 0.6, "well:town_3" = 0.0}', r"share is 0\.0; a share is a number above 0"),
    ('{"well:town_1" = 1.4, "well:town_2" = -0.4}', r"share is -0\.4"),
    ('{"well:town_1" = true}', r"share is True"),
    ('{"well:town_1" = 0.5, "well:town_9" = 0.5}', r"'well:town_9' isn't a well: route of \[\[wells\]\]"),
    ('{"well:town_1" = 0.5, "swat:place_of_use:x" = 0.5}', r"isn't a well: route"),
    ('{"well:town_1" = 0.4, "well:town_2" = 0.3, "well:town_3" = 0.3000001}', r"within 1e-09"),
    ('{}', r"wells maps each well's route to its share"),
    ('"well:town_1"', r"wells maps each well's route to its share"),
])
def test_shares_refused(tmp_path, wells, match):
    with pytest.raises(ValueError, match=match):
        C.load(_toml(tmp_path, WELLS, wells))


def test_shares_within_shares_sum_taken(tmp_path):
    """A study's weights written out in full sum to 1 within SHARES_SUM (1e-9), as an HEC-HMS outlet's do; the run
    makes them sum to 1 to the float."""
    cfg = C.load(_toml(tmp_path, WELLS, '{"well:town_1" = 0.4, "well:town_2" = 0.3, "well:town_3" = 0.3000000001}'))
    assert math.fsum(cfg.wellfields["town"].values()) == pytest.approx(1.0, abs=C.SHARES_SUM)


@pytest.mark.parametrize("old, new, extra, match", [
    ('name = "town"\nwells', 'name = "town"\nwell = 1\nwells', "", r"takes name \(no colons\) and wells"),
    ('name = "town"\nwells', 'name = "to:wn"\nwells', "", r"takes name \(no colons\) and wells"),
    ("", "", '\n[[wellfields]]\nname = "town"\nwells = {"well:town_2" = 1.0}\n', r"is named twice"),
    ("", "", '\n[[wellfields]]\nname = "other"\nwells = {"well:town_2" = 1.0}\n',
     r"well:town_2 is in wellfield 'town' too; a well is in one wellfield at most"),
])
def test_wellfields_refused(tmp_path, old, new, extra, match):
    with pytest.raises(ValueError, match=match):
        C.load(_toml(tmp_path, old or "\n", new or "\n", extra))


@pytest.mark.parametrize("section", ["transport", "salt", "replay"])
def test_not_built_with_mass(tmp_path, section):
    """The water a wellfield gives a user mixes its wells' by what each pumped; that mixing isn't carried yet."""
    c = {"wells": [{"name": "a"}, {"name": "b"}], section: {"x": {}},
         "wellfields": [{"name": "f", "wells": {"well:a": 0.5, "well:b": 0.5}}]}
    with pytest.raises(ValueError, match=rf"\[\[wellfields\]\] with \[{section}\] isn't built"):
        C._wellfields(tmp_path / "x.toml", c)


def test_hec_outlets_keep_their_rule(tmp_path):
    """The HEC-HMS outlets' shares and the wellfields' are one rule (config.route_shares)."""
    with pytest.raises(ValueError, match=r"the shares sum to 0\.9.*every drop of the outlet goes somewhere, once"):
        C._hechms_outlet(tmp_path / "x.toml", "Outlet", {"ras:a": 0.4, "ras:b": 0.5})
    assert C._hechms_outlet(tmp_path / "x.toml", "Outlet", {"ras:a": 0.25, "ras:b": 0.75}) == {"ras:a": 0.25,
                                                                                                "ras:b": 0.75}


# ---------- the example: split, a well running dry, the ledger ----------

@pytest.fixture(scope="module")
def daily(libmf6):
    return run(example(), "wellfield-daily", 30)


def test_the_request_split_by_share(daily):
    _, t, _ = daily
    asked = np.asarray(t["route:wellfield:town:requested"])
    np.testing.assert_array_equal(asked, t["user:town:withdrawal"])
    assert (asked > 0).all()
    for r, s in SHARES.items():
        np.testing.assert_allclose(t[f"route:{r}:requested"], asked * s, rtol=1e-15)


def test_a_well_running_dry_and_the_ledger_closing(daily):
    """The town's first well, in the thin top layer on a WEL package with AUTO_FLOW_REDUCE, pumps less than its share,
    and less as the water table falls; the added wells pump all of theirs. Every pair closes, per well and in total."""
    _, t, _ = daily
    w1 = "route:well:town_1:"
    asked, got, short = (np.asarray(t[w1 + x]) for x in ("requested", "delivered", "shortfall"))
    assert (short > 0.2 * asked).all() and (got > 0.2 * asked).all()   # about half, every day
    assert (np.diff(got) < 0).all()                                     # less as the cell dries
    np.testing.assert_allclose(asked, got + short, rtol=1e-12)
    for w in ("town_2", "town_3"):                                      # an added package: no AUTO_FLOW_REDUCE
        np.testing.assert_array_equal(t[f"route:well:{w}:requested"], t[f"route:well:{w}:delivered"])
        assert f"route:well:{w}:shortfall" not in t
    f = "route:wellfield:town:"
    total = sum(np.asarray(t[f"route:{r}:delivered"]) for r in SHARES)
    np.testing.assert_allclose(t[f + "delivered"], total, rtol=1e-15)
    np.testing.assert_allclose(t[f + "requested"], np.asarray(t[f + "delivered"]) + t[f + "shortfall"], rtol=1e-12)
    np.testing.assert_allclose(t[f + "shortfall"], short, rtol=1e-12)   # all of it the dry well's


def test_modflow6_pumped_what_the_wellfield_booked(daily):
    """The last day's WEL flows, read from MODFLOW 6 itself: the wellfield's delivered water, well by well."""
    b, t, q = daily
    entries = b.router._entries
    by_well = {w: -q[entries[w][0]][entries[w][1]] for w in ("town_1", "town_2", "town_3")}
    for w, v in by_well.items():
        assert t[f"route:well:{w}:delivered"][-1] == v
    assert t["route:wellfield:town:delivered"][-1] == pytest.approx(sum(by_well.values()), rel=1e-15)


def test_each_well_counted_once_in_the_groundwater_budget(daily):
    """The wellfield's total is booked under its own route, so the budget's pumping (route:well:*) counts each well's
    water once."""
    from basinledger.analysis import groundwater_terms
    _, t, _ = daily
    np.testing.assert_allclose(groundwater_terms(t)["pumping"], t["route:wellfield:town:delivered"], rtol=1e-14)


def test_the_user_is_given_what_the_wellfield_delivered(libmf6, tmp_path):
    """A user that takes its delivered water back (B4) gets its withdrawal at the share the wellfield pumped, the
    sum over its wells, the next day."""
    p = tmp_path / "town.toml"
    p.write_text((EX / "small_user.toml").read_text() + "delivered_input = true\n")
    cfg = example()
    cfg.users = [dataclasses.replace(cfg.users[0], config=p)]
    b, t, _ = run(cfg, "wellfield-delivered-back", 6)
    seen = b.users[0][1].bmi.delivered_seen
    f = "route:wellfield:town:"
    share = np.asarray(t[f + "delivered"]) / t[f + "requested"]
    assert (share < 0.95).all()
    np.testing.assert_allclose(t["user:town:delivered_back"], np.asarray(t["user:town:withdrawal"]) * share,
                               rtol=1e-12)
    assert math.isnan(seen[0])
    for d in range(1, 6):
        assert seen[d] == pytest.approx(t["user:town:delivered_back"][d - 1] / DAY, rel=1e-12)


# ---------- a structured grid, own steps, restarts ----------

def test_on_a_structured_grid(libmf6):
    """The same on DIS: the synthetic groundwater model's own well and one added, half each."""
    cfg = C.load(EX / "groundwater.toml")
    cfg.run_folder = RUNS
    cfg.rules, cfg.outputs = [], {}
    cfg.wells = [cfg.wells[0], C.WellConfig("pw2", "wel_added", (0, 22, 28), add=True)]
    cfg.wellfields = {"pair": {"well:pw1": 0.5, "well:pw2": 0.5}}
    cfg.users = [dataclasses.replace(cfg.users[0], withdrawal="wellfield:pair")]
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run="wellfield-dis", days=10)
    try:
        b.run()
        t = b.ledger.table()
        own, added = b.mf6.simvals("wel"), b.mf6.simvals("wel_added")
    finally:
        b.finalize()
    asked = np.asarray(t["route:wellfield:pair:requested"])
    for w in ("pw1", "pw2"):
        np.testing.assert_array_equal(t[f"route:well:{w}:requested"], asked * 0.5)
        np.testing.assert_array_equal(t[f"route:well:{w}:delivered"], asked * 0.5)
    np.testing.assert_array_equal(t["route:wellfield:pair:delivered"], asked)
    assert own[0] == added[0] == -asked[-1] * 0.5


def test_at_modflow6_own_steps(libmf6):
    """At MODFLOW 6's own steps each well's share is held and pumped at the period's end, a well over several cells
    among them; the wellfield books requested = delivered + held_change every day, and over the period it pumps what
    the daily run pumps, well by well."""
    def go(steps):
        cfg = example(mf6_steps=steps)
        cfg.mf6_builder_args = dict(cfg.mf6_builder_args, auto_flow_reduce=None)   # no well pumping less [A]
        cfg.wells[1] = dataclasses.replace(cfg.wells[1], cell=None, cells=(((1, 21), 0.5), ((1, 22), 0.5)))
        return run(cfg, f"wellfield-{steps}", 30)
    _, d, _ = go("daily")
    b, o, q = go("own")
    assert b.mf6_steps == [30]
    f = "route:wellfield:town:"
    np.testing.assert_array_equal(o[f + "requested"], d[f + "requested"])
    np.testing.assert_array_equal(o[f + "held_change"][:-1], o[f + "requested"][:-1])
    assert np.isnan(o[f + "delivered"][:-1]).all()                 # nothing pumped before the period's end
    for r in [*SHARES, "wellfield:town"]:
        total = np.nansum(o[f"route:{r}:delivered"])
        assert total == pytest.approx(np.sum(o[f"route:{r}:requested"]), rel=1e-12), r
        assert total == pytest.approx(np.sum(d[f"route:{r}:delivered"]), rel=1e-12), r
        assert abs(np.nansum(o[f"route:{r}:held_change"])) < 1e-9 * total, r
    assert q["wel_town"][0] == q["wel_town"][1] < 0               # town_2's two cells, half each


def test_a_restart_continues_to_the_byte(libmf6):
    """Nothing of the wellfield's own is carried over a pause: each day's split is from the day's request, and the
    heads a restart sets back decide what the dry well pumps. Saved on day 5 of 12, the restarted run is the
    unbroken run's, ledger and heads, to the byte."""
    a, ta, _ = run(example(), "wellfield-unbroken", 12)
    run(example(), "wellfield-warm", 12, save=(5, RUNS / "wellfield-state"))
    b, tb, _ = run(example(), "wellfield-restarted", 12, restart=RUNS / "wellfield-state")
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key
    assert (a.folder / "outputs" / "ledger.csv").read_bytes() == (b.folder / "outputs" / "ledger.csv").read_bytes()
    assert np.array_equal(a.heads_at_end, b.heads_at_end)
    assert tb["route:wellfield:town:shortfall"][6] > 0


# ---------- refused at start-up ----------

def test_a_wellfields_well_asked_for_directly_is_refused(libmf6):
    """A wellfield's well pumps for the wellfield only, so what it pumped is the wellfield's: a second user on it is
    refused, naming the wellfield."""
    from basinledger.driver import Basin
    cfg = example()
    cfg.users = [cfg.users[0], dataclasses.replace(cfg.users[0], name="mill", withdrawal="well:town_2")]
    with warnings.catch_warnings(), pytest.raises(ValueError, match=r"is a well of wellfield:town: its water is "
                                                                    r"asked through wellfield:town only"):
        warnings.simplefilter("ignore")
        Basin(cfg, run="wellfield-direct", days=2).finalize()


def test_a_wellfield_that_isnt_one_is_refused(libmf6):
    from basinledger.driver import Basin
    cfg = example()
    cfg.users = [dataclasses.replace(cfg.users[0], withdrawal="wellfield:nowhere")]
    with warnings.catch_warnings(), pytest.raises(KeyError, match=r"no \[\[wellfields\]\] named 'nowhere'"):
        warnings.simplefilter("ignore")
        Basin(cfg, run="wellfield-nowhere", days=2).finalize()

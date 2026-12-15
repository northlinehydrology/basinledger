"""Returns by destination (design 0028, B1; docs/design.md, Returns by destination): a user's component reports the
parts of its return going to the sewer, a stream, the ground or the land (``water_user_water__<dest>_return_volume_flux``
with ``water_user_<dest>_return_water_<name>__mass_flux``), and each part with a route (``sewer_return``,
``stream_return``, ``ground_return``, ``land_return``) goes there with its mass; the rest goes to ``return``.

- the keys read, and the routes of the wrong kind refused; the parts read through the user interface, and parts above
  the return refused;
- a user on an outside supply: each part on its route the same day, the sewer's into its system, every pair closed;
- a user on a water system, its return held overnight: its parts held with it and sent the next day at the share
  delivered;
- coupled, on the synthetic salt example: a ground return held overnight (a cooling user on the town's water), the
  salt at a point source a user with a ground return also sends to (a lagoon the town's plant feeds), and a replay
  with that fed user run again on the replay's effluent, bit for bit with the full run.
"""

from __future__ import annotations

import dataclasses
import warnings

import numpy as np
import pytest
from conftest import ROOT, RUNS

from basinledger import config as C
from basinledger.config import UserConfig
from basinledger.testing import SyntheticUser
from basinledger.users import BalanceError, WaterUser

DAY = 86400.0
EX = ROOT / "examples" / "synthetic"
USER = "basinledger.testing:SyntheticUser"


def _parts_config(tmp_path, name="parts.toml", **parts):
    p = tmp_path / name
    body = ", ".join(f"{d} = {x}" for d, x in parts.items())
    p.write_text((EX / "user.toml").read_text() + f"\nparts = {{{body}}}\n")
    return p


# ---------- read and refused ----------

def test_the_keys_read_and_the_wrong_routes_refused(tmp_path):
    u = {"name": "mill", "return": "outfall:creek", "stream_return": "swat:point_source:wwtp",
         "sewer_return": "utility:city", "ground_return": "ground:pond", "land_return": "land:field"}
    for d in C.RETURN_PARTS:
        assert C._return_part(tmp_path, u, d) == u[f"{d}_return"]
    x = UserConfig("mill", USER, None, "offsite:a", "outfall:creek", ground_return="ground:pond",
                   sewer_return="utility:city")
    assert x.parts == {"sewer": "utility:city", "ground": "ground:pond"}
    for d, bad in (("sewer", "ground:pond"), ("stream", "land:field"), ("ground", "outfall:creek"),
                   ("land", "ground:pond"), ("stream", "utility:city")):
        with pytest.raises(ValueError, match=f"{d}_return is"):
            C._return_part(tmp_path, {"name": "mill", "return": "outfall:x", f"{d}_return": bad}, d)
    with pytest.raises(ValueError, match="apart from its return"):
        C._return_part(tmp_path, {"name": "mill", "return": "outfall:x", "stream_return": "outfall:x"}, "stream")


def test_the_parts_through_the_user_interface(tmp_path):
    w = WaterUser("mill", SyntheticUser(), str(_parts_config(tmp_path, ground=0.25, stream=0.5)))
    assert w.parts == ["stream", "ground"]
    assert w.part_constituents["ground"] == {
        "dissolved_solids": "water_user_ground_return_water_dissolved_solids__mass_flux"}
    use = w.advance_day(0)
    assert use.parts["ground"] == pytest.approx(0.25 * use.returned, rel=1e-12)
    assert use.ground_returned == use.parts["ground"]
    assert use.parts["stream"] == pytest.approx(0.5 * use.returned, rel=1e-12)
    assert use.part_constituents["stream"]["dissolved_solids"] == pytest.approx(
        0.5 * use.constituents["dissolved_solids"], rel=1e-12)


def test_parts_above_the_return_refused(tmp_path):
    class Over(SyntheticUser):
        def update(self):
            super().update()
            self._v["water_user_water__ground_return_volume_flux"][0] *= 1.6  # 0.6 x 1.6 = 0.96 alone, with 0.3 more

    w = WaterUser("mill", Over(), str(_parts_config(tmp_path, ground=0.6, stream=0.3)))
    with pytest.raises(BalanceError, match="returns by destination"):
        w.advance_day(0)


# ---------- users alone (ledger only) ----------

def _alone(tmp_path, withdrawal="offsite:supply", returns="outfall:creek", **routes):
    cfg = C.load(EX / "users_alone.toml")
    cfg.run_folder = RUNS
    cfg.utilities = [{"name": "city", "outfall": "outfall:plant", "losses": 0.1,
                      "sources": [{"route": "offsite:wells", "share": 1.0}],
                      "customers": [{"name": "homes", "demand": 0.002, "sewered": 0.8, "consumed": 0.2}]}]
    parts = {d: 0.2 if d == "sewer" else 0.3 for d in ("sewer", "stream") if f"{d}_return" in routes}
    cfg.users = [dataclasses.replace(cfg.users[0], config=_parts_config(tmp_path, **parts), withdrawal=withdrawal,
                                     returns=returns, **routes)]
    return cfg


def _run(cfg, name, days=20, **kw):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days, **kw)
    try:
        while b.day < days:
            b.step()
        return b.ledger.table()
    finally:
        b.finalize()


def test_each_part_on_its_route_the_same_day(tmp_path):
    t = _run(_alone(tmp_path, stream_return="outfall:stream", sewer_return="utility:city"), "parts-alone")
    k = "user:plant:"
    r = t[k + "return"]
    np.testing.assert_allclose(t[k + "return_to:outfall:stream"], 0.3 * r, rtol=1e-12)
    np.testing.assert_allclose(t[k + "return_to:utility:city"], 0.2 * r, rtol=1e-12)
    np.testing.assert_allclose(t[k + "return_to:outfall:creek"], 0.5 * r, rtol=1e-12)
    np.testing.assert_allclose(t["route:outfall:stream:requested"], 0.3 * r, rtol=1e-12)
    np.testing.assert_allclose(t[k + "dissolved_solids:kg_to:outfall:stream"], 0.3 * t[k + "dissolved_solids:kg"],
                               rtol=1e-12)
    # the sewer's part joins the city's sewer with its homes' (no hold: the plant's supply is outside)
    np.testing.assert_allclose(t["utility:city:sewer"], 0.8 * 0.002 * DAY + 0.2 * r, rtol=1e-9)


def test_a_user_on_a_system_holds_its_parts_overnight(tmp_path):
    t = _run(_alone(tmp_path, withdrawal="utility:city", returns="utility:city", stream_return="outfall:stream"),
             "parts-held")
    k = "user:plant:"
    due = t[k + "return_due"]
    np.testing.assert_allclose(t[k + "return_to:outfall:stream"][1:], 0.3 * due[:-1], rtol=1e-12)
    np.testing.assert_allclose(t[k + "return_to:utility:city"][1:], 0.7 * due[:-1], rtol=1e-12)
    assert t[k + "return_to:outfall:stream"][0] == 0.0
    np.testing.assert_allclose(t["route:outfall:stream:requested"], t[k + "return_to:outfall:stream"], rtol=1e-12)
    np.testing.assert_allclose(t[k + "return_sent"], t[k + "return_to:outfall:stream"]
                               + t[k + "return_to:utility:city"], rtol=1e-12)


def test_a_part_the_component_doesnt_report_is_refused(tmp_path):
    cfg = _alone(tmp_path, stream_return="outfall:stream")
    cfg.users[0].config = EX / "user.toml"  # no parts
    with pytest.raises(ValueError, match="reports no stream return"):
        _run(cfg, "parts-refused", days=1)


# ---------- coupled: the salt example ----------

POND = (((0, 8, 5), 1.0),)
LAGOON_CELL = (((0, 6, 7), 1.0),)


def _salted(tmp_path, cooling_ground=True, record=None):
    """The salt example's town (tests/test_systems_mass.py) with its plant's outflow into a stub lagoon that
    discharges at the point source and seeps to the ground, and its cooling user, on the town's water, returning a
    fifth to a pond on the ground (held overnight with the rest)."""
    from test_systems_mass import EFFLUENT_CL, _config
    cfg = _config("salt.toml", {"chloride": EFFLUENT_CL, "weathering": "sewer"},
                  {"chloride": 0.08, "weathering": "tap"})
    cfg.utilities[0]["outfall"] = "user:lagoon"
    cfg.ground = cfg.ground + [C.WellConfig("pond", "wel_pond", None, True, cells=POND,
                                            concentration={"weathering": 0.1}),
                               C.WellConfig("lagoon", "wel_lagoon", None, True, cells=LAGOON_CELL)]
    lagoon = tmp_path / "lagoon.toml"
    text = (EX / "lagoon.toml").read_text().replace("discharge_months = [4, 5, 10, 11]",
                                                     "discharge_months = [1, 2, 3, 4]")  # inside the short run
    lagoon.write_text(text + 'species = ["chloride", "weathering"]\n')
    cool = next(u for u in cfg.users if u.name == "cooling")
    if cooling_ground:
        p = tmp_path / "cooling.toml"
        p.write_text((EX / "intake_user.toml").read_text() + "parts = {ground = 0.2}\n")
        cool.config, cool.ground_return = p, "ground:pond"
    cfg.users = cfg.users + [UserConfig("lagoon", "basinledger.testing:StubLagoon", lagoon, None,
                                        "swat:point_source:wwtp", ground_return="ground:lagoon")]
    C.fed_users(cfg.utilities, cfg.users)
    if record is not None:
        cfg.replay_record, cfg.replay_precision = RUNS / record, "float64"
    return cfg


@pytest.mark.slow
def test_a_ground_return_held_overnight_and_the_salt_at_a_point_source_with_one(swatplus, tmp_path):
    t = _run(_salted(tmp_path), "parts-salt", days=60)
    k = "user:cooling:"
    share, ret = t[k + "delivered_share"], t[k + "return"]
    # its pond's part leaves the next day at the share the town delivered, with the rest to the sewer
    np.testing.assert_allclose(t[k + "return_to:ground:pond"][1:], 0.2 * share[:-1] * ret[:-1], rtol=1e-12)
    np.testing.assert_allclose(t[k + "return_to:utility:town"][1:], 0.8 * share[:-1] * ret[:-1], rtol=1e-12)
    np.testing.assert_allclose(t["route:ground:pond:requested"], t[k + "return_to:ground:pond"], rtol=1e-12)
    np.testing.assert_allclose(t["transport:chloride:ground:pond:sent"], t[k + "chloride:kg_to:ground:pond"],
                               rtol=1e-12, atol=1e-15)
    assert np.nansum(t[k + "chloride:kg_to:ground:pond"]) > 0
    np.testing.assert_allclose(t["transport:weathering:ground:pond:sent"], 0.1 * t[k + "return_to:ground:pond"],
                               rtol=1e-12, atol=1e-15)
    # the lagoon's discharge reaches the salt's point source with what it reports, and the seepage the aquifer
    lk = "user:lagoon:"
    assert np.nansum(t[lk + "return_to:swat:point_source:wwtp"]) > 0
    assert np.nansum(t[lk + "chloride:kg_to:swat:point_source:wwtp"]) > 0
    np.testing.assert_allclose(t[lk + "chloride:kg_to:swat:point_source:wwtp"]
                               + t[lk + "chloride:kg_to:ground:lagoon"], t[lk + "chloride:kg"], rtol=1e-12)


@pytest.mark.slow
def test_a_replay_runs_the_fed_user_again(swatplus, tmp_path):
    full = _run(_salted(tmp_path, cooling_ground=False, record="record-parts"), "parts-full", days=40)
    rep = _run(_salted(tmp_path, cooling_ground=False), "parts-replay", days=40, replay=RUNS / "record-parts")
    for key in full:
        if key.startswith(("user:lagoon:", "salt:", "transport:", "utility:town:chloride:")):
            assert key in rep, key
            np.testing.assert_array_equal(rep[key], full[key], err_msg=key)
    assert np.nansum(rep["user:lagoon:chloride:kg_to:swat:point_source:wwtp"]) > 0


# ---------- a part at its own temperature, and a part to a HEC-RAS lateral (Saline-Raisin, Dec 14) ----------

def test_a_stream_part_may_go_to_a_ras_lateral(tmp_path):
    """A campus's condensate to a stormwater outlet's lateral while its sanitary return goes to another lateral."""
    u = {"name": "campus", "return": "ras:sanitary", "stream_return": "ras:basin_2c"}
    assert C._return_part(tmp_path, u, "stream") == "ras:basin_2c"
    for d in ("sewer", "ground", "land"):   # the other parts keep their routes
        with pytest.raises(ValueError, match=f"{d}_return is"):
            C._return_part(tmp_path, {"name": "campus", "return": "outfall:x", f"{d}_return": "ras:basin_2c"}, d)
    with pytest.raises(ValueError, match="apart from its return"):
        C._return_part(tmp_path, {"name": "campus", "return": "ras:a", "stream_return": "ras:a"}, "stream")


def _warm_parts(tmp_path, t=12.0, **routes):
    """_alone with a stream part at its own temperature, t C (the return's mean is 25 +- 5 C)."""
    cfg = _alone(tmp_path, **routes)
    p = cfg.users[0].config
    p.write_text(p.read_text() + f"part_temperatures = {{stream = {t}}}\n")
    return cfg


def test_a_part_at_its_own_temperature_through_the_user_interface(tmp_path):
    w = WaterUser("mill", SyntheticUser(), str(_warm_parts(tmp_path, stream_return="outfall:stream").users[0].config))
    assert w.part_temperature == {"stream": "water_user_stream_return_water__temperature"}
    use = w.advance_day(0)
    assert use.part_heat == {"stream": pytest.approx(12.0 * use.parts["stream"], rel=1e-12)}
    plain = WaterUser("mill", SyntheticUser(), str(_parts_config(tmp_path, "plain.toml", stream=0.3)))
    assert plain.part_temperature == {} and plain.advance_day(0).part_heat == {}


def test_a_part_carries_its_own_heat_and_the_rest_the_rest(tmp_path):
    """The stream part's route carries its water at its own temperature; the return's route the rest of the return's
    heat, so the routes together carry the return's heat (flow x its mean temperature) once."""
    plain = _run(_alone(tmp_path, stream_return="outfall:stream"), "parts-heat-mean")
    warm = _run(_warm_parts(tmp_path, stream_return="outfall:stream"), "parts-heat-own")
    k, s, c = "user:plant:", "route:outfall:stream:", "route:outfall:creek:"
    np.testing.assert_allclose(warm[s + "heat_m3C"], 12.0 * warm[k + "return_to:outfall:stream"], rtol=1e-12)
    np.testing.assert_array_equal(warm[s + "heat_m3"], warm[k + "return_to:outfall:stream"])
    np.testing.assert_allclose(warm[s + "heat_m3C"] + warm[c + "heat_m3C"],
                               plain[s + "heat_m3C"] + plain[c + "heat_m3C"], rtol=1e-12)
    assert np.all(warm[c + "heat_m3C"] > plain[c + "heat_m3C"])   # the rest is warmer than the mean, the part cooler
    # without a part temperature, every route is at the return's mean, as before
    mean = plain[c + "heat_m3C"] / plain[k + "return_to:outfall:creek"]
    np.testing.assert_allclose(plain[s + "heat_m3C"], mean * plain[k + "return_to:outfall:stream"], rtol=1e-12)


def test_a_part_at_its_own_temperature_held_overnight(tmp_path):
    """A user on a water system sends yesterday's return at the share delivered: its part at its own heat, scaled."""
    t = _run(_warm_parts(tmp_path, withdrawal="utility:city", returns="outfall:creek", stream_return="outfall:stream"),
             "parts-heat-held")
    k, s = "user:plant:", "route:outfall:stream:"
    assert t[k + "return_to:outfall:stream"][0] == 0.0
    np.testing.assert_allclose(t[s + "heat_m3C"][1:], 12.0 * t[k + "return_to:outfall:stream"][1:], rtol=1e-12)
    mean = (t[s + "heat_m3C"] + t["route:outfall:creek:heat_m3C"])[1:] / t[k + "return_sent"][1:]
    assert np.all((mean > 19.0) & (mean < 31.0))   # the routes together at the return's mean, 25 +- 5 C


def test_a_part_at_its_own_temperature_restarts_to_the_bit(tmp_path):
    """Its heat held overnight is in the saved state: a run stopped and carried on is the run unbroken, to the bit."""
    from basinledger.driver import Basin
    n, k = 20, 9

    def basin(name, **kw):
        return Basin(_warm_parts(tmp_path, withdrawal="utility:city", returns="outfall:creek",
                                 stream_return="outfall:stream"), run=name, days=n, **kw)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        a = basin("parts-heat-unbroken")
        a.run()
        ta = a.ledger.table()
        a.finalize()
        w = basin("parts-heat-warm")
        w.run(k)
        w.save(RUNS / "parts-heat-state")
        w.finalize()
        b = basin("parts-heat-restarted", restart=RUNS / "parts-heat-state")
        b.run()
        tb = b.ledger.table()
        b.finalize()
    assert set(ta) == set(tb)
    for key in ta:
        assert np.array_equal(ta[key], tb[key], equal_nan=True), key

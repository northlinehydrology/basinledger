"""Each well's conditions to its user (design 0028, B7; docs/design.md, Wells as arrays): a user whose component holds
its wells as arrays, one value a well (waterledger-models' HomeWellsBmi; here basinledger.testing:SyntheticHomeWells),
gets each day each well's cell's head and, with transport, its water's concentration, and its per-well withdrawal and
septic go to their own cells' WEL entries, in one call per package.

On the synthetic transport example (chloride in the aquifer), five homes on wells over three cells (two wells share
one), their septic over two cells; one well's pump sits above the water, so it is dry:

- the points read, and the refusals (a well off its route's cells, a count that isn't the component's, ids);
- each well's head is its cell's at the day's start, and its concentration its cell's;
- each cell pumps its own wells' water, and each septic cell takes its homes'; the dry well draws nothing, and its
  home's septic stops with it; every pair closes, with the transport's;
- the counts are booked, and a restart carries the wells on, to the bit, by the component's own state;
- with outdoor water onto the land, the septic is held overnight with the rest, each home's at the share delivered.
"""

from __future__ import annotations

import warnings

import numpy as np
import pytest
from conftest import ROOT, RUNS

from basinledger import config as C
from basinledger.config import UserConfig
from basinledger.driver import Basin

DAY = 86400.0
EX = ROOT / "examples" / "synthetic"
WELLS = (((0, 4, 4), 1.0), ((0, 5, 4), 1.0), ((0, 6, 4), 1.0))
SEPTIC = (((0, 4, 3), 1.0), ((0, 6, 3), 1.0))
POINTS = [((0, 4, 4), (0, 4, 3)), ((0, 4, 4), (0, 4, 3)), ((0, 5, 4), (0, 4, 3)), ((0, 6, 4), (0, 6, 3)),
          ((0, 6, 4), (0, 6, 3))]
PUMPS = [-100.0, -100.0, -100.0, 1000.0, -100.0]  # m: the fourth well's pump above any head, so it is dry


def _points(tmp_path, rows=POINTS, ids=False):
    head = "layer,row,col,ground_layer,ground_row,ground_col" + (",id" if ids else "")
    lines = [head] + [",".join(str(x) for x in (*w, *g)) + (f",w{i + 1}" if ids else "")
                      for i, (w, g) in enumerate(rows)]
    if ids:  # by id, in any order
        lines = [lines[0]] + lines[1:][::-1]
    (tmp_path / "points.csv").write_text("\n".join(lines) + "\n")
    return tmp_path / "points.csv"


def _homes(tmp_path, to_land=0.0, ids=False, **more):
    cfg = tmp_path / "homes.toml"
    cfg.write_text(f"pumps = {PUMPS}\nspecies = [\"chloride\"]\nmargin = 1e5\nstandard = 0.0\nto_land = {to_land}\n")
    return UserConfig(name="homes", component="basinledger.testing:SyntheticHomeWells", config=cfg,
                      withdrawal="well:homes", returns="ground:septic", **more,
                      points=C._points(tmp_path / "x.toml", tmp_path, {"name": "homes",
                                                                       "points": str(_points(tmp_path, ids=ids))}))


def _config(tmp_path, **kw):
    cfg = C.load(EX / "transport.toml")
    cfg.run_folder = RUNS
    cfg.wells = cfg.wells + [C.WellConfig("homes", "wel_homes", None, True, cells=WELLS)]
    cfg.ground = [C.WellConfig("septic", "wel_septic", None, True, cells=SEPTIC)]
    cfg.users = cfg.users + [_homes(tmp_path, **kw)]
    cfg.outputs = {}
    return cfg


def _run(cfg, name, days, each=None, save_at=None, restart=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days, restart=restart)
    rows = []
    try:
        while b.day < (save_at or days):
            before = (b.mf6.head().copy(), b.transport["chloride"].concentration().copy())
            b.step()
            if each is not None:
                rows.append(each(b, *before))
        if save_at:
            b.save(b.folder / "state")
        return b.ledger.table(), rows
    finally:
        b.finalize()


# ---------- read and refused ----------

def test_the_points_read(tmp_path):
    pts = C._points(tmp_path / "x.toml", tmp_path, {"name": "homes", "points": str(_points(tmp_path))})
    assert pts[0] == ((0, 4, 4), (0, 4, 3), None) and len(pts) == 5
    (tmp_path / "bad.csv").write_text("layer,row\n0,1\n")
    with pytest.raises(ValueError, match="columns"):
        C._points(tmp_path / "x.toml", tmp_path, {"name": "homes", "points": "bad.csv"})
    (tmp_path / "half.csv").write_text("layer,row,col,ground_layer\n0,1,2,0\n")
    with pytest.raises(ValueError, match="columns"):
        C._points(tmp_path / "x.toml", tmp_path, {"name": "homes", "points": "half.csv"})


@pytest.mark.slow
def test_what_the_start_up_refuses(swatplus, tmp_path):
    cfg = _config(tmp_path)
    cfg.users[-1].points = cfg.users[-1].points[:4]
    with pytest.raises(ValueError, match="points lists 4 wells, and its component has 5"):
        _run(cfg, "points-refused", 1)
    cfg = _config(tmp_path)
    cfg.users[-1].points = ((((0, 9, 9), (0, 4, 3), None)),) + cfg.users[-1].points[1:]
    with pytest.raises(ValueError, match="isn't one of well:homes's cells"):
        _run(cfg, "points-refused", 1)
    cfg = _config(tmp_path)
    cfg.users[-1].points = None
    with pytest.raises(ValueError, match="has no points"):
        _run(cfg, "points-refused", 1)


# ---------- coupled ----------

def _each(b, heads, conc):
    """Each day: the heads and concentrations the wells were given, against their cells' at the day's start; what
    each WEL entry of the wells' and the septic's packages pumped or took."""
    wu = next(w for u, w in b.users if u.name == "homes")
    nodes = b._points["homes"].nodes
    v = wu.bmi._v
    got = {}
    for pkg in ("wel_homes", "wel_septic"):
        sim = b.mf6.simvals(pkg)
        got[pkg] = [float(sim[i]) for name, (p, i) in {**b.router._entries, **b.router._ground_entries}.items()
                    if p == pkg]
    return {"head": v["water_user_well_water__column_height"] + np.asarray(PUMPS), "cell_head": heads[nodes],
            "c": v["water_user_intake_water_chloride__mass_concentration"].copy(), "cell_c": conc[nodes],
            "q": v["water_user_well_water__withdrawal_volume_flux"].copy(),
            "septic": v["water_user_well_water__ground_return_volume_flux"].copy(), **got}


@pytest.fixture(scope="module")
def homes(swatplus, tmp_path_factory):
    return _run(_config(tmp_path_factory.mktemp("points")), "points", 20, each=_each)


@pytest.mark.slow
def test_each_well_gets_its_cells_head_and_concentration(homes):
    _, rows = homes
    for r in rows:
        np.testing.assert_allclose(r["head"], r["cell_head"], rtol=0, atol=1e-9)
        np.testing.assert_array_equal(r["c"], r["cell_c"])
    assert len({float(x) for x in rows[-1]["cell_c"]}) > 1  # the wells' cells differ


@pytest.mark.slow
def test_each_cell_pumps_its_own_wells(homes):
    t, rows = homes
    for r in rows:
        q = r["q"] * DAY
        assert q[3] == 0.0  # the dry well draws nothing, and its home's septic stops with it
        assert r["septic"][3] == 0.0
        np.testing.assert_allclose(-np.asarray(r["wel_homes"]), [q[0] + q[1], q[2], q[3] + q[4]], rtol=1e-12)
        s = r["septic"] * DAY
        np.testing.assert_allclose(r["wel_septic"], [s[0] + s[1] + s[2], s[3] + s[4]], rtol=1e-12)
    np.testing.assert_allclose(t["route:well:homes:delivered"], t["user:homes:withdrawal"], rtol=1e-12)
    np.testing.assert_allclose(t["route:ground:septic:delivered"], t["user:homes:return"], rtol=1e-12)
    np.testing.assert_allclose(t["user:homes:wells:dry_count"], 1.0)
    np.testing.assert_allclose(t["user:homes:wells:short_count"], 4.0)
    # its intake's mass is each well's water at its own cell's concentration
    kg = [float(r["q"] @ r["cell_c"]) * DAY for r in rows]
    np.testing.assert_allclose(t["user:homes:intake:chloride:kg"], kg, rtol=1e-12)


@pytest.mark.slow
def test_a_restart_carries_the_wells_on(swatplus, tmp_path):
    full, _ = _run(_config(tmp_path), "points-unbroken", 12)
    _run(_config(tmp_path), "points-warm", 12, save_at=7)
    again, _ = _run(_config(tmp_path), "points-restarted", 12, restart=RUNS / "points-warm" / "state")
    for key in full:
        if key.startswith(("user:homes:", "route:well:homes", "route:ground:septic", "transport:")):
            np.testing.assert_array_equal(again[key], full[key], err_msg=key)


@pytest.mark.slow
def test_wells_by_id_in_any_order(swatplus, tmp_path):
    a, _ = _run(_config(tmp_path), "points-by-order", 3)
    b, _ = _run(_config(tmp_path, ids=True), "points-by-id", 3)
    np.testing.assert_array_equal(b["user:homes:intake:chloride:kg"], a["user:homes:intake:chloride:kg"])


@pytest.mark.slow
def test_with_the_lawns_on_the_land_the_septic_is_held_overnight(swatplus, tmp_path):
    import swatplus_bmi
    if tuple(int(x) for x in swatplus_bmi.__version__.split(".")[:2]) < (0, 15):
        pytest.skip("the land route needs swatplus-bmi 0.15.0")
    from land_fixtures import land_config
    cfg = land_config("transport.toml", tmp_path, 15)
    cfg.wells = cfg.wells + [C.WellConfig("homes", "wel_homes", None, True, cells=WELLS)]
    cfg.ground = [C.WellConfig("septic", "wel_septic", None, True, cells=SEPTIC)]
    cfg.users = cfg.users + [_homes(tmp_path, to_land=0.2, land_return="land:farm")]
    t, rows = _run(cfg, "points-land", 15, each=_each)
    k = "user:homes:"
    share = t[k + "delivered_share"]
    for d in range(1, 15):  # yesterday's septic, each home's at the share its wells delivered, on its own cell
        s = rows[d - 1]["septic"] * DAY * share[d - 1]
        np.testing.assert_allclose(rows[d]["wel_septic"], [s[0] + s[1] + s[2], s[3] + s[4]], rtol=1e-12)
    np.testing.assert_allclose(t[k + "return_to:land:farm"][1:], 0.2 * t[k + "withdrawal"][:-1] * share[:-1],
                               rtol=1e-12)
    assert rows[0]["wel_septic"] == [0.0, 0.0]


@pytest.mark.slow
def test_waterledger_models_home_wells(swatplus, tmp_path):
    """waterledger-models' HomeWellsBmi (S3) on the same wells, its wells named by id and the points by id, outdoor
    water consumed, weather from Osu_1hru's station: each cell pumps its own wells, the dry well none, and a restart
    carries it on to the bit through its own state."""
    pytest.importorskip("waterledger_models.users.homes")
    from basinledger.coupling import swatplus as S
    cfg = _config(tmp_path, ids=True)
    start = S._period(cfg.swat_project)[0]
    (tmp_path / "wells.csv").write_text("id,pump_elevation_m\n" + "".join(f"w{i + 1},{p}\n"
                                                                         for i, p in enumerate(PUMPS)))
    (tmp_path / "real.toml").write_text(f'start_date = "{start}"\npeople = 12\n'
                                        f'wells = "{(tmp_path / "wells.csv").as_posix()}"\n'
                                        'outdoor_to = "consumed"\nlatitude = 36.0\nconstituents = {chloride = {}}\n')
    homes = cfg.users[-1]
    homes.component = "waterledger_models.users.homes:HomeWellsBmi"
    homes.config = tmp_path / "real.toml"
    homes.forcing = {"source": "swatplus", "station": "s35610n127290e"}

    def each(b, heads, conc):
        wu = next(w for u, w in b.users if u.name == "homes")
        q = np.zeros(5)
        wu.bmi.get_value("water_user_well_water__withdrawal_volume_flux", q)
        sim = b.mf6.simvals("wel_homes")
        return q * DAY, [float(sim[i]) for _, (p, i) in b.router._entries.items() if p == "wel_homes"]
    t, rows = _run(cfg, "points-real", 10, each=each)
    for q, cells in rows:
        assert q[3] == 0.0 and q.sum() > 0
        np.testing.assert_allclose(-np.asarray(cells), [q[0] + q[1], q[2], q[3] + q[4]], rtol=1e-12)
    np.testing.assert_allclose(t["user:homes:wells:dry_count"], 1.0)
    _run(cfg, "points-real-warm", 10, save_at=6)
    again, _ = _run(cfg, "points-real-restarted", 10, restart=RUNS / "points-real-warm" / "state")
    for key in t:
        if key.startswith(("user:homes:", "route:well:homes", "route:ground:septic")):
            np.testing.assert_array_equal(again[key], t[key], err_msg=key)

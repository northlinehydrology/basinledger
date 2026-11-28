"""A soil drain per HRU piece (``[groundwater_to_soil] drains = "piece"``; docs/design.md, A soil drain per HRU piece):
each HRU's piece of a cell its own drain at its own profile bottom, the soil package rewritten in the run's copy, each
drain's water to its own pieces. Without models first (the drains, the rewrite, the link against stand-ins, the
config), then on the column of tests/test_water_table.py with two pieces of its one HRU."""

from __future__ import annotations

import json
import warnings

import numpy as np
import pytest

from basinledger.coupling import gwsoil as G
from basinledger.mapping import AreaMap
from test_water_table import BOTTOMS, LAYER_HRU, LAND, StandInSwat, column_config, need_water_table

# --- the drains of a cell ------------------------------------------------------------------------------------------


def test_pieces_at_one_profile_bottom_share_a_drain_and_a_whole_cell_keeps_the_drain_rules():
    # cell 0: a at 100 m, b at 99 m, a again at 100 m (three pieces, two bottoms); cell 1: a alone; cell 2: a and b
    # at one bottom (land 100.25 m for a, 100.5 for b: depths 0.75 and 1.0)
    node = np.array([0, 0, 0, 1, 2, 2])
    obj = np.array([0, 1, 0, 0, 0, 1])
    area = np.array([30.0, 50.0, 20.0, 100.0, 40.0, 60.0])
    land = np.array([100.0, 99.75, 100.0, 100.0, 100.25, 100.5])
    depth = np.array([0.75, 1.0])
    d = G.PieceDrains(node, obj, area, land, depth, 3)
    np.testing.assert_array_equal(d.drain, [0, 1, 0, 2, 3, 3])     # in the map's order, where each first is
    np.testing.assert_array_equal(d.first, [0, 1, 3, 4])
    np.testing.assert_array_equal(d.cell, [0, 0, 1, 2])
    np.testing.assert_array_equal(d.whole, [False, False, True, True])
    np.testing.assert_allclose(d.share, [0.5, 0.5, 1.0, 1.0])
    np.testing.assert_allclose(d.bottom, [99.25, 98.75, 99.25, 99.25, 99.5, 99.5])
    np.testing.assert_allclose(d.elevation, [99.25, 98.75, 99.25, 99.5])
    # a drain's pieces take its water by their ground in it, and add to it
    np.testing.assert_allclose(d.frac, [0.6, 1.0, 0.4, 1.0, 0.4, 0.6])
    np.testing.assert_allclose(np.bincount(d.drain, weights=d.frac), 1.0)
    # a whole cell's drain is the drain rule's: its elevation in that rule's form, the same floats
    m = AreaMap(["a", "b"], obj, node, area)
    top = np.array([100.0, 100.0, 100.25])
    e = G.drain_elevation(m, top, depth, 3)
    assert d.elevation[2] == e[1]
    m2 = AreaMap(["a", "b"], np.array([0, 1]), np.array([0, 0]), np.array([0.1, 0.2]))  # shares 1/3 and 2/3
    one = G.PieceDrains(m2.node, m2.obj, m2.area, np.array([100.1, 100.1]), np.array([0.7, 0.7]), 1)
    assert one.whole[0] and one.elevation[0] == G.drain_elevation(m2, np.array([100.1]), np.array([0.7, 0.7]), 1)[0]
    np.testing.assert_array_equal(one.frac, G.cell_shares(m2, 1))


# --- the soil package rewritten in the run's copy -------------------------------------------------------------------

def model_files(ws, soil: str, grid="dis"):
    ws.mkdir(exist_ok=True)
    (ws / "mfsim.nam").write_text("BEGIN models\n  gwf6  gwf.nam  gwf\nEND models\n")
    (ws / "gwf.nam").write_text(f"BEGIN packages\n  {grid.upper()}6  gwf.{grid}  {grid}\n  DRN6  gwf.soil  soil\n"
                                "END packages\n")
    (ws / "gwf.soil").write_text(soil)


SOIL = """# the study's soil drains
BEGIN options
  AUXILIARY  mult
  BOUNDNAMES
END options

BEGIN dimensions
  MAXBOUND  2
END dimensions

BEGIN period  1
  1 1 1 99.0 100.0  1.0  soil1  # a comment
  1 1 2 98.0 200.0  0.5  soil2
END period  1

BEGIN period  3
  OPEN/CLOSE  p3.txt
END period  3
"""


def drains_of_two_cells():
    # cell (0,0,0): pieces at two bottoms, shares 0.25 and 0.75; cell (0,0,1): one piece
    d = G.PieceDrains(np.array([0, 0, 1]), np.array([0, 1, 0]), np.array([25.0, 75.0, 100.0]),
                      np.array([100.0, 99.0, 99.5]), np.array([1.0, 1.0]), 2)
    return [(0, 0, 0), (0, 0, 0), (0, 0, 1)], d


def test_the_soil_package_gets_a_drain_per_piece_in_every_period(tmp_path):
    ws = tmp_path / "mf6"
    model_files(ws, SOIL)
    (ws / "p3.txt").write_text("1 1 2 97.0 300.0 1.0 soil2\n1 1 1 96.0 400.0 2.0 soil1\n")
    cells, d = drains_of_two_cells()
    note = G.write_piece_package(ws, "gwf", "soil", cells, d)
    assert "3 drains in place of 2 cells' entries" in note
    text = (ws / "gwf.soil").read_text()
    assert "MAXBOUND  3" in text and "AUXILIARY  mult" in text and "# the study's soil drains" in text
    periods = text.split("BEGIN period")[1:]
    rows = [[ln.split() for ln in p.splitlines()[1:] if ln.strip() and not ln.strip().startswith("END")]
            for p in periods]
    # each period: the drains in their order, their cell's line, the conductance by share; a whole cell's as it was
    assert rows[0] == [["1", "1", "1", "99.0", repr(100.0 * 0.25), "1.0", "soil1"],
                       ["1", "1", "1", "99.0", repr(100.0 * 0.75), "1.0", "soil1"],
                       ["1", "1", "2", "98.0", "200.0", "0.5", "soil2"]]
    assert rows[1] == [["1", "1", "1", "96.0", repr(400.0 * 0.25), "2.0", "soil1"],
                       ["1", "1", "1", "96.0", repr(400.0 * 0.75), "2.0", "soil1"],
                       ["1", "1", "2", "97.0", "300.0", "1.0", "soil2"]]


@pytest.mark.parametrize("soil,match", [
    (SOIL.replace("1 1 2 98.0 200.0", "1 1 3 98.0 200.0"), "a cell the map doesn't have"),
    (SOIL.replace("  1 1 2 98.0 200.0  0.5  soil2\n", ""), "no entry at 1 mapped cells"),
    (SOIL.replace("1 1 1 99.0 100.0  1.0", "1 1 2 99.0 100.0  1.0"), "two entries"),
    (SOIL.replace("98.0 200.0", "98.0 leak"), "not a number"),
    (SOIL.replace("OPEN/CLOSE  p3.txt", "OPEN/CLOSE  p3.bin  (BINARY)"), "binary"),
    (SOIL.replace("DRN6", "DRN6"), None),
])
def test_the_rewrite_refuses_what_it_cant_carry(tmp_path, soil, match):
    ws = tmp_path / "mf6"
    model_files(ws, soil)
    (ws / "p3.txt").write_text("1 1 2 97.0 300.0 1.0 soil2\n1 1 1 96.0 400.0 2.0 soil1\n")
    cells, d = drains_of_two_cells()
    if match is None:
        G.write_piece_package(ws, "gwf", "soil", cells, d)
        return
    with pytest.raises(ValueError, match=match):
        G.write_piece_package(ws, "gwf", "soil", cells, d)


def test_the_rewrite_needs_a_drain_package_and_the_grids_cells(tmp_path):
    ws = tmp_path / "mf6"
    model_files(ws, SOIL)
    cells, d = drains_of_two_cells()
    (ws / "gwf.nam").write_text((ws / "gwf.nam").read_text().replace("DRN6", "WEL6"))
    with pytest.raises(ValueError, match="not a drain"):
        G.write_piece_package(ws, "gwf", "soil", cells, d)
    model_files(ws, SOIL, grid="disv")
    with pytest.raises(ValueError, match="DISV form"):
        G.write_piece_package(ws, "gwf", "soil", cells, d)


# --- the link's day, against stand-ins -----------------------------------------------------------------------------

class PieceModflow:
    """MODFLOW 6 with one cell, its top (the land surface) at 100 m and its bottom at ``bot``, Sy 0.2, and the soil
    package as the rewrite left it: one entry per drain."""

    def __init__(self, drains: G.PieceDrains, bot=90.0):
        self.nodes = 1
        self.cells = drains.cell
        self.top, self.bot = np.array([100.0]), np.array([bot])
        self.h = np.array([99.0])
        self.out = np.zeros(len(drains))
        self.elev = None
        self.entries = {"COND": np.full(len(drains), 10.0)}

    def node_values(self, name, pkg):
        return {"TOP": self.top, "BOT": self.bot, "SY": np.array([0.2])}[name].copy()

    def package_nodes(self, pkg):
        return np.asarray(self.cells).copy()

    def head(self):
        return self.h.copy()

    def set_entries(self, name, pkg, v):
        self.entries[name] = np.asarray(v, float).copy()
        if name == "ELEV":
            self.elev = np.asarray(v, float)

    def entry_values(self, name, pkg):
        return self.entries[name].copy()

    def entry_multipliers(self, pkg):
        return np.ones(len(self.cells))

    def simvals(self, pkg):
        return -self.out


# one cell, two pieces: HRU a's (profile 0.75 m) low by a stream, at 99 m; HRU b's (profile 1.0 m) at 100.5 m
PIECES = AreaMap(["a", "b"], np.array([0, 1]), np.array([0, 0]), np.array([40.0, 60.0]))
PIECE_LAND = np.array([99.0, 100.5])


def piece_link(rule="drain", cap="none", bot=90.0, land=PIECE_LAND, **kw):
    sw = StandInSwat()
    extra = {"modflow6_top": "land_surface"} if rule == "water_table" else {}
    gs = G.GroundwaterToSoil(sw, PIECES, np.array([40.0, 60.0]), rule, cap, "soil", land_rows=land, n_cells=1,
                             drains="piece", **extra, **kw)
    mf = PieceModflow(G.PieceDrains(PIECES.node, PIECES.obj, PIECES.area, land, np.array([0.75, 1.0]), 1), bot)
    gs.attach(mf)
    return gs, sw, mf


def test_each_piece_drains_at_its_own_profile_bottom_and_gets_its_drains_water():
    gs, sw, mf = piece_link()
    area = np.array([40.0, 60.0])
    assert gs.notes == []  # the pieces' mean land 99.9 m, within 1 m of MODFLOW 6's top; nothing clipped
    gs.before_solve()
    np.testing.assert_allclose(mf.elev, [98.25, 99.5])  # each piece's land less its profile
    # the head at 99.0 m: above a's bottom, below b's; MODFLOW 6's drain on a gives 3 m3, b's nothing
    mf.h, mf.out = np.array([99.0]), np.array([3.0, 0.0])
    assert gs.after_solve() == (3.0, 0.0)
    np.testing.assert_allclose(gs.rows, [3.0, 0.0])
    # a's water into its layers below its own table, 0.0 m down (its land at 99 m, the head 99 m): all of a's layers
    due = gs.due * G.DAY * area[LAYER_HRU]
    np.testing.assert_allclose(due[:6], 3.0 * np.diff(np.concatenate([[0.0], BOTTOMS[:6]])) / 0.75)
    np.testing.assert_allclose(due[6:], 0.0)
    gs.tally(7)
    # the head up to 100 m: b's drain flows too, into b's layers below its table, 0.5 m down
    mf.h, mf.out = np.array([100.0]), np.array([5.0, 2.0])
    gs.after_solve()
    np.testing.assert_allclose(gs.rows, [5.0, 2.0])
    due = gs.due * G.DAY * area[LAYER_HRU]
    np.testing.assert_allclose(due[6:], [0.0, 2.0])
    gs.tally(8)
    np.testing.assert_allclose(gs.piece_sent, [8.0, 2.0])
    np.testing.assert_array_equal(gs.piece_days, [2, 1])
    np.testing.assert_allclose(gs.piece_month[6], [3.0, 0.0])
    s = gs.pieces_summary("f.csv")
    assert s["drains"] == 2 and s["pieces"] == 2 and s["clipped"] == 0 and s["sent_m3"] == 10.0
    assert gs.state() == {"drains": "piece"}
    sw.values[G.INFLOW] = gs.due
    gs.before_swat()
    assert gs.received() == pytest.approx(7.0)


def test_a_profile_bottom_below_the_cells_bottom_is_clipped_to_it(tmp_path):
    gs, _, mf = piece_link(bot=98.5)
    gs.before_solve()
    np.testing.assert_allclose(mf.elev, [98.5, 99.5])
    np.testing.assert_array_equal(gs.clipped, [True, False])
    assert any("1 of 2 drains have their profile bottom below their cell's bottom" in n and "0.25 m" in n
               for n in gs.notes)
    np.testing.assert_allclose(gs.piece_bottom, [98.25, 99.5])  # the table is the piece's own, unclipped
    gs.write_pieces(tmp_path / "p.csv")
    head, *rows = (tmp_path / "p.csv").read_text().splitlines()
    assert head.split(",")[:9] == ["object", "node", "drain", "land_m", "profile_bottom_m", "drain_m", "clipped",
                                   "sent_m3", "days_taking"]
    assert rows[0].split(",")[:7] == ["a", "0", "0", "99", "98.25", "98.5", "1"]
    assert gs.pieces_summary("p.csv")["clipped_max_m"] == pytest.approx(0.25)


def test_the_package_must_be_the_rewrites():
    sw = StandInSwat()
    gs = G.GroundwaterToSoil(sw, PIECES, np.array([40.0, 60.0]), "drain", "none", "soil", land_rows=PIECE_LAND,
                             n_cells=1, drains="piece")
    mf = PieceModflow(G.PieceDrains(PIECES.node, PIECES.obj, PIECES.area, PIECE_LAND, np.array([0.75, 1.0]), 1))
    mf.cells = np.array([0])  # the model's own package, one entry per cell
    with pytest.raises(ValueError, match="one entry per drain"):
        gs.attach(mf)


def test_drains_per_piece_refuses_what_it_isnt_built_for():
    sw = StandInSwat()
    a = np.array([40.0, 60.0])
    for rule, cap, kw, match in [
        ("gwflow", "none", {}, "drain rule's"),
        ("water_table", "none", {}, "drain rule's"),            # its top at the profile's bottom
        ("drain", "room", {}, "raised drain per piece"),
        ("drain", "none", {"land_rows": None}, "land_surface file per map row"),
    ]:
        with pytest.raises(ValueError, match=match):
            G.GroundwaterToSoil(sw, PIECES, a, rule, cap, "soil", **{"land_rows": PIECE_LAND, **kw}, n_cells=1,
                                drains="piece")
    with pytest.raises(ValueError, match="drains must be one of"):
        G.GroundwaterToSoil(sw, PIECES, a, "drain", "none", "soil", drains="hru")
    with pytest.raises(ValueError, match='saved run had drains = "cell"'):
        G.GroundwaterToSoil(sw, PIECES, a, "drain", "none", "soil", land_rows=PIECE_LAND, n_cells=1, drains="piece",
                            saved={})
    with pytest.raises(ValueError, match='saved run had drains = "piece"'):
        G.GroundwaterToSoil(sw, PIECES, a, "drain", "none", "soil", saved={"drains": "piece"})
    # without the setting, the link as built: a land surface per row is still water_table's alone
    with pytest.raises(ValueError, match="water_table's"):
        G.GroundwaterToSoil(sw, PIECES, a, "drain", "none", "soil", land_rows=PIECE_LAND)


def test_under_water_table_each_piece_holds_on_its_own_table_and_room_cuts_each_drain():
    gs, sw, mf = piece_link("water_table", "room")
    area = np.array([40.0, 60.0])
    gs.before_solve()
    assert gs.limited == 0  # nothing held yet: no drain cut
    # the head at 99.5 m: a's table 1.25 m above its bottom (above its land: every layer held), b's at its bottom
    mf.h, mf.out = np.array([99.5]), np.array([4.0, 0.0])
    gs.after_solve()
    np.testing.assert_array_equal(gs.flags, [1, 1, 1, 1, 1, 1, 0, 0])
    assert gs.overlap == pytest.approx(0.2 * 0.75 * 40.0)  # a's band, capped at its profile
    gs.before_swat()
    sw.room[:] = 0.001  # a's held layers: 6 x 0.001 m x 40 m2 = 0.24 m3 of room, at the pause too
    sw.values[G.SATURATION] = np.full(8, 0.001)
    sw.day(area)
    gs.received()
    mf.h = np.array([99.5])
    gs.before_solve()
    # a's drain cut to its room: 10 x (99.5 - 98.25) = 12.5 m3 wanted, 0.24 m3 taken; b's (no flow) not cut
    assert gs.limited == 1 and gs.closed == 0
    np.testing.assert_allclose(mf.entries["COND"], [10.0 * 0.24 / 12.5, 10.0])
    mf.out = np.array([0.24, 0.0])
    gs.after_solve()
    np.testing.assert_allclose(gs.rows, [0.24, 0.0])


def test_the_config_takes_drains_per_piece(tmp_path):
    from basinledger import config as C
    base = ('name = "x"\n[swatplus]\nproject = "p"\n[modflow6]\nbuilder = "m:b"\n'
            '[recharge]\nsource = "hru"\nmap = "map.csv"\n[exchange]\nmap = "all:cha01"\n')

    def load(extra, b=base):
        p = tmp_path / "c.toml"
        p.write_text(b + "\n[groundwater_to_soil]\n" + extra)
        return C.load(p)
    drain = 'rule = "drain"\ncap = "none"\npackage = "soil"\n'
    wt = 'rule = "water_table"\ncap = "none"\npackage = "soil"\n'
    gs = load(drain + 'drains = "piece"\nland_surface = "land.csv"\n').groundwater_to_soil
    assert gs["drains"] == "piece" and gs["land_surface"] == tmp_path / "land.csv"
    gs = load(wt + 'modflow6_top = "land_surface"\ndrains = "piece"\nland_surface = "land.csv"\n').groundwater_to_soil
    assert gs["land_surface"] == tmp_path / "land.csv"
    assert "drains" not in load(drain).groundwater_to_soil  # the default, as built
    assert load(drain + 'drains = "cell"\n').groundwater_to_soil["drains"] == "cell"
    for extra, b, match in [
        (drain + 'drains = "hru"\n', base, "drains is one of"),
        (drain + 'land_surface = "land.csv"\n', base, "unknown settings"),      # land_surface on drain: piece's
        (drain + 'drains = "piece"\n', base, "needs land_surface"),
        (drain.replace('"none"', '"room"') + 'drains = "piece"\nland_surface = "l.csv"\n', base, "cap = \"none\""),
        ('rule = "gwflow"\ncap = "none"\npackage = "soil"\ndrains = "piece"\nland_surface = "l.csv"\n', base,
         "drain\"'s"),
        (wt + 'drains = "piece"\nland_surface = "l.csv"\n', base, "modflow6_top = \"land_surface\""),
        (wt + 'modflow6_top = "land_surface"\ndrains = "piece"\nland_surface = "l.csv"\ncell_land_surface = "c.csv"\n',
         base, "no cell_land_surface"),
        (drain + 'drains = "piece"\nland_surface = "l.csv"\n', base.replace('"map.csv"', '"all:hru0001"'),
         "not \"all:\""),
        (drain + 'drains = "piece"\nland_surface = "l.csv"\n', base + '[transport.nitrate]\nporosity = 0.3\n',
         r"\[transport\]"),
    ]:
        with pytest.raises(ValueError, match=match):
            load(extra, b)


# --- on the column: Osu_1hru's one HRU in two pieces of its one cell, MODFLOW 6's top at the land surface ---------

COLUMN_CELL = 100_000.0 ** 0.5  # examples/synthetic/model.py's, the column's one cell of 10 ha
LOW, HIGH = LAND - 1.0, LAND + 0.5  # the two pieces' land surfaces, m; the HRU's profile is 0.75 m


def piece_config(tmp_path, land=(LOW, HIGH), piece=True, rule="drain", kind="slow_rise"):
    """The column with its HRU in two pieces of its cell, each half its ground, at ``land`` (m): ``drains = "piece"``
    or the link as built (``piece = False``) on the same map."""
    f, g = tmp_path / "map.csv", tmp_path / "land.csv"
    a = COLUMN_CELL ** 2 / 2
    f.write_text(f"object,layer,row,col,area_m2\nhru0001,0,0,0,{a!r}\nhru0001,0,0,0,{a!r}\n")
    g.write_text("object,layer,row,col,land_m\n" + "".join(f"hru0001,0,0,0,{x!r}\n" for x in land))
    cfg = column_config(kind, land_top=True, rule=rule)
    cfg.recharge_map = str(f)
    if piece:
        cfg.groundwater_to_soil = dict(cfg.groundwater_to_soil, drains="piece", land_surface=g)
    return cfg


def piece_run(cfg, name, days=150, restart=None, save_at=None):
    from basinledger.driver import Basin
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        b = Basin(cfg, run=name, users=False, days=days, restart=restart)
        rows, heads = [], []
        stop = save_at if save_at else days
        while b.day < stop:
            b.run(1)
            rows.append(np.array(b.gw_soil.rows, float))
            heads.append(float(b.mf6.head()[0]))
    if save_at:
        b.save(b.folder / "state")
    b.write_outputs()
    out = {"table": b.ledger.table(), "folder": b.folder, "series": dict(b.series), "heads": b.mf6.head(),
           "ws": b.mf6.ws, "rows": np.array(rows), "head": np.array(heads), "due": b.gw_soil.due.copy(),
           "notes": [str(w.message) for w in caught], "elev": np.asarray(b.gw_soil.elev0, float).copy()}
    b.finalize()
    return out


def soil_entries(ws) -> np.ndarray:
    """MODFLOW 6's budget for the soil package, day by day and entry by entry (m3 d-1, out of the aquifer)."""
    import flopy
    cbc = flopy.utils.CellBudgetFile(ws / "gwf.cbc", precision="double")
    return np.array([-np.asarray(d["q"], float) for d in cbc.get_data(text="DRN", paknam2="SOIL")])


@pytest.fixture(scope="module")
def two_pieces(swatplus, tmp_path_factory):
    need_water_table()
    return piece_run(piece_config(tmp_path_factory.mktemp("pieces")), "pieces-column")


@pytest.mark.slow
def test_the_low_piece_takes_water_first_and_the_high_one_once_the_head_passes_its_bottom(two_pieces):
    r = two_pieces
    low, high = r["rows"][:, 0], r["rows"][:, 1]
    np.testing.assert_allclose(r["elev"], [LOW - 0.75, HIGH - 0.75])
    assert any("2 drains in place of 1 cells' entries" in n for n in r["notes"])
    # the head starts between the two bottoms: the low piece takes water from the first day, the high one doesn't
    below = r["head"] < HIGH - 0.75
    above = r["head"] > HIGH - 0.75 + 1e-3
    assert below[:5].all() and above.any()
    assert (low[r["head"] > LOW - 0.75 + 1e-3] > 0).all()
    assert (high[below] == 0).all() and (high[above] > 0).all()
    first_low, first_high = np.argmax(low > 0), np.argmax(high > 0)
    assert first_low < first_high


@pytest.mark.slow
def test_each_pieces_water_is_its_drains_and_they_add_to_what_was_sent(two_pieces):
    r = two_pieces
    t = r["table"]
    q = soil_entries(r["ws"])  # two entries, the two drains, in the map's order
    assert q.shape == (150, 2)
    np.testing.assert_allclose(r["rows"], q, rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(r["rows"].sum(axis=1), t["gw_soil:sent"], rtol=1e-12, atol=1e-9)
    # the per-row report: the run's totals per piece, by month, adding to what was sent
    lines = (r["folder"] / "outputs" / "gw_soil_pieces.csv").read_text().splitlines()
    head = lines[0].split(",")
    vals = [dict(zip(head, ln.split(","))) for ln in lines[1:]]
    assert len(vals) == 2 and [v["drain"] for v in vals] == ["0", "1"]
    sent = np.array([float(v["sent_m3"]) for v in vals])
    np.testing.assert_allclose(sent, r["rows"].sum(axis=0), rtol=1e-5)
    months = np.array([[float(v[f"sent_m3_{m:02d}"]) for m in range(1, 13)] for v in vals])
    np.testing.assert_allclose(months.sum(axis=1), sent, rtol=1e-5)
    assert [int(v["days_taking"]) for v in vals] == [int((r["rows"][:, i] > 0).sum()) for i in range(2)]
    s = json.loads((r["folder"] / "outputs" / "summary.json").read_text())["pieces"]
    assert s["drains"] == 2 and s["pieces"] == 2 and s["cells"] == 1 and s["clipped"] == 0
    assert s["sent_m3"] == pytest.approx(t["gw_soil:sent"].sum(), rel=1e-12)


@pytest.mark.slow
def test_with_drains_per_piece_the_column_closes_every_day(two_pieces):
    from basinledger.balance import basin_balance
    t = two_pieces["table"]
    sent, due, got = t["gw_soil:sent"], t["gw_soil:due"], t["gw_soil:received"]
    assert sent.sum() > 0
    np.testing.assert_allclose(due[1:], sent[:-1], rtol=1e-12, atol=1e-9)  # the next day, whole
    np.testing.assert_allclose(got, due, rtol=1e-6, atol=1e-6)             # SWAT+ keeps 4-byte reals
    np.testing.assert_array_less(np.abs(t["groundwater:closure_share"]), 1e-6)
    r = basin_balance(two_pieces["folder"], "cha01")
    assert abs(r["groundwater_residual"]) <= 1e-6 * (r["recharge_received"] + r["groundwater_to_soil_sent"])
    assert r["groundwater_into_soil"] == pytest.approx(got.sum(), rel=1e-3)


@pytest.mark.slow
@pytest.mark.parametrize("rule", ["drain", "water_table"])
def test_pieces_at_the_cells_land_surface_are_the_run_as_built_bit_for_bit(swatplus, tmp_path, rule):
    """Both pieces at the cell's land surface (MODFLOW 6's top, LAND): one profile bottom, so one drain, the cell's;
    the run is the link's as built on the same map, to the bit."""
    need_water_table()
    kind = "slow_rise" if rule == "drain" else "cycle"
    built = piece_run(piece_config(tmp_path, piece=False, rule=rule, kind=kind), f"pieces-built-{rule}", days=90)
    piece = piece_run(piece_config(tmp_path, land=(LAND, LAND), rule=rule, kind=kind), f"pieces-flat-{rule}",
                      days=90)
    assert built["table"]["gw_soil:sent"].sum() > 0
    np.testing.assert_array_equal(piece["elev"], built["elev"])
    for k in ("gw_soil:sent", "gw_soil:due", "gw_soil:received", "recharge:received"):
        np.testing.assert_array_equal(piece["table"][k], built["table"][k])
    np.testing.assert_array_equal(piece["rows"], built["rows"])
    np.testing.assert_array_equal(piece["series"]["flow:cha01"], built["series"]["flow:cha01"])
    np.testing.assert_array_equal(piece["heads"], built["heads"])
    np.testing.assert_array_equal(piece["due"], built["due"])


@pytest.mark.slow
def test_with_drains_per_piece_a_restart_is_bit_for_bit_and_carries_the_pieces_totals(swatplus, tmp_path):
    need_water_table()
    cfg = piece_config(tmp_path)
    whole = piece_run(cfg, "pieces-whole", days=90)
    first = piece_run(cfg, "pieces-first", days=90, save_at=45)
    rest = piece_run(cfg, "pieces-rest", days=90, restart=first["folder"] / "state")
    assert rest["table"]["gw_soil:due"][45] > 0
    for k in ("gw_soil:sent", "gw_soil:received"):
        np.testing.assert_array_equal(rest["table"][k], whole["table"][k])
    np.testing.assert_array_equal(rest["series"]["flow:cha01"], whole["series"]["flow:cha01"])
    np.testing.assert_array_equal(rest["heads"], whole["heads"])
    a = (whole["folder"] / "outputs" / "gw_soil_pieces.csv").read_text()
    b = (rest["folder"] / "outputs" / "gw_soil_pieces.csv").read_text()
    assert a == b  # the whole run's totals, carried through the restart
    assert json.loads((first["folder"] / "state" / "basin.json").read_text())["gw_soil_state"] == {"drains": "piece"}

"""A block of a finished run's cells for Basinworks' block cutaway (block.py): from a small MODFLOW 6 model run through
libmf6, every cell's flows balance, the box's flows close against its storage, the package roles follow the config, and
a well is named; and SWAT+'s small parsers against values worked by hand."""

from __future__ import annotations

import json

import flopy
import numpy as np
import pytest

from basinledger import block as BK
from basinledger.coupling.modflow6 import Modflow6

NLAY, NROW, NCOL, CELL, DAYS = 3, 12, 16, 100.0, 3


def small_model(ws):
    """Three layers on a slope down to a river along the west edge; springs and a soil link in the middle, drains
    outside the surface model along the east edge, a pumped well in layer 2; transient, recharge everywhere."""
    sim = flopy.mf6.MFSimulation(sim_name="blk", sim_ws=ws, exe_name="mf6")
    flopy.mf6.ModflowTdis(sim, time_units="days", nper=1, perioddata=[(float(DAYS), DAYS, 1.0)])
    flopy.mf6.ModflowIms(sim, complexity="simple", outer_dvclose=1e-9, inner_dvclose=1e-11, rcloserecord=[1e-6, "strict"])
    gwf = flopy.mf6.ModflowGwf(sim, modelname="gwf", save_flows=True)
    top = 60.0 + 0.5 * np.arange(NCOL)[None, :].repeat(NROW, 0)
    flopy.mf6.ModflowGwfdis(gwf, length_units="meters", nlay=NLAY, nrow=NROW, ncol=NCOL, delr=CELL, delc=CELL, top=top,
                            botm=[top - 15.0, top - 35.0, np.full((NROW, NCOL), 0.0)])
    flopy.mf6.ModflowGwfnpf(gwf, icelltype=[1, 0, 0], k=[10.0, 4.0, 1.0], k33=[1.0, 0.4, 0.1])
    flopy.mf6.ModflowGwfsto(gwf, iconvert=[1, 0, 0], sy=[0.15, 0.1, 0.05], ss=1e-5, transient={0: True})
    flopy.mf6.ModflowGwfic(gwf, strt=np.stack([top - 3.0] * NLAY))
    flopy.mf6.ModflowGwfrcha(gwf, recharge=0.001, pname="rch")
    flopy.mf6.ModflowGwfriv(gwf, stress_period_data={0: [((0, r, 0), 58.0, 400.0, 55.0) for r in range(NROW)]}, pname="riv")
    flopy.mf6.ModflowGwfdrn(gwf, stress_period_data={0: [((0, r, 6), top[r, 6] - 1.0, 200.0) for r in range(3, 9)]},
                            pname="drn", filename="gwf.drn")
    flopy.mf6.ModflowGwfdrn(gwf, stress_period_data={0: [((0, r, 9), top[r, 9] - 2.0, 50.0) for r in range(NROW)]},
                            pname="soil", filename="gwf.soil")
    flopy.mf6.ModflowGwfdrn(gwf, stress_period_data={0: [((0, r, NCOL - 1), top[r, NCOL - 1] - 4.0, 100.0) for r in range(NROW)]},
                            pname="drn_out", filename="gwf.drn_out")
    flopy.mf6.ModflowGwfwel(gwf, stress_period_data={0: [((1, 5, 4), -300.0)]}, pname="wel")
    flopy.mf6.ModflowGwfoc(gwf, budget_filerecord="gwf.cbc", head_filerecord="gwf.hds",
                           saverecord=[("HEAD", "ALL"), ("BUDGET", "ALL")])
    sim.write_simulation(silent=True)
    mf = Modflow6(ws)
    for _ in range(DAYS):
        mf.prepare_day()
        mf.solve_day()
    mf.finalize()


@pytest.fixture(scope="module")
def run(libmf6, tmp_path_factory):
    root = tmp_path_factory.mktemp("blockrun")
    small_model(root / "run" / "mf6")
    (root / "basin.toml").write_text('[modflow6]\nmodel = "gwf"\n[groundwater_to_soil]\npackage = "soil"\n'
                                     '[exchange]\ndrains = {package = "drn"}\n'
                                     '[[wells]]\nname = "quarry_x_1"\npackage = "wel"\ncell = [1, 5, 4]\n')
    return root


def spec(root, box=(0, 0, NROW, NCOL), **more):
    lines = ['run = "run"', 'config = "basin.toml"', 'out = "block"', f"box = {list(box)}", 'title = "A small block"']
    lines += [f"{k} = {json.dumps(v)}" for k, v in more.items()]
    (root / "block.toml").write_text("\n".join(lines) + "\n")
    return BK.load_spec(root / "block.toml")


def test_the_whole_grid_balances_cell_by_cell_and_in_total(run):
    out = BK.extract(spec(run))
    meta = json.loads((out / "block.json").read_text())
    z = np.load(out / "block.npz")
    assert meta["source"]["cell_balance_residual_m3d"] < 1e-6
    assert z["botm"].shape == (NLAY, NROW, NCOL) and z["top"].shape == (NROW, NCOL) and meta["nlay"] == NLAY
    # the grid has no other boundary, so what comes in through the top, the wells and storage adds to nothing
    total = sum(float(z[k].sum()) for k in ("riv", "rch", "seep", "soil", "out", "wel", "sto"))
    assert abs(total) < 1e-8                                # m3/s
    assert z["rch"].sum() == pytest.approx(0.001 * NROW * NCOL * CELL * CELL / 86400, rel=1e-6)   # stored as float32


def test_the_packages_take_their_roles_from_the_config(run):
    z = np.load(BK.extract(spec(run)) / "block.npz")
    assert (z["out_cells"][:, NCOL - 1] == 1).all() and z["out_cells"][:, :NCOL - 1].sum() == 0
    assert (z["seep"][:, [c for c in range(NCOL) if c != 6]] == 0).all() and (z["seep"][3:9, 6] <= 0).all()
    assert (z["soil"][:, [c for c in range(NCOL) if c != 9]] == 0).all()
    assert (z["out"][:, :NCOL - 1] == 0).all()
    assert (z["riv"][:, 1:] == 0).all() and np.isfinite(z["river_stage"][:, 0]).all() and np.isnan(z["river_stage"][:, 1:]).all()
    assert z["wel"][1, 5, 4] == pytest.approx(-300.0 / 86400) and z["wel"].sum() == pytest.approx(-300.0 / 86400)


def test_the_flux_through_the_top_follows_the_rivers_exchange(run):
    """The top face of layer 1 carries the flows through the top, so where the river loses water into the aquifer the
    water moves down there, and where it gains, up; and the specific discharge is the face flow over the face's area."""
    z = np.load(BK.extract(spec(run)) / "block.npz")
    riv, qz = z["riv"][:, 0], z["qz"][0, :, 0]
    assert (riv != 0).all() and (np.sign(qz) == -np.sign(riv)).all()
    assert np.isnan(z["qx"][z["active"] == 0]).all() and np.isfinite(z["qx"][0, :, 1:-1]).all()


def test_a_box_names_its_wells_in_its_own_cells(run):
    out = BK.extract(spec(run, box=(2, 3, 8, 10)))
    meta = json.loads((out / "block.json").read_text())
    z = np.load(out / "block.npz")
    assert z["top"].shape == (8, 10) and z["botm"].shape == (NLAY, 8, 10)
    assert meta["pump_names"] == [{"k": 1, "r": 3, "c": 1, "who": "quarry x"}]
    assert meta["source"]["box"] == [2, 3, 8, 10]
    named = BK.load_spec(run / "block.toml")
    named.names = {"quarry_x": "the X quarry"}                   # by the name without the well's number
    assert json.loads((BK.extract(named) / "block.json").read_text())["pump_names"][0]["who"] == "the X quarry"
    with pytest.raises(ValueError, match="isn't inside the grid"):
        BK.extract(spec(run, box=(5, 5, NROW, NCOL)))


def test_the_command_line_writes_a_block(run, capsys):
    from basinledger.__main__ import main

    spec(run)
    assert main(["block", str(run / "block.toml")]) == 0
    assert "block:" in capsys.readouterr().out and (run / "block" / "block.npz").is_file()


def test_manning_speed_against_a_hand_worked_rectangle():
    # 10 m wide, 1 m deep, slope 0.001, n 0.03: A = 10, R = 10/12, Q = A R^(2/3) S^(1/2) / n = 9.3368 m3/s, V = Q / A
    q = 10 * (10 / 12) ** (2 / 3) * 0.001 ** 0.5 / 0.03
    assert BK.manning_speed(q, 10.0, 0.001, 0.03) == pytest.approx(q / 10, rel=1e-6)
    assert np.isnan(BK.manning_speed(0.0, 10.0, 0.001, 0.03))


def test_soil_travel_time_against_a_hand_worked_layer(tmp_path):
    # one 500 mm layer, bd 1.4, awc 0.15, Ksat 10 mm/h, clay 20%: porosity 1 - 1.4/2.65 = 0.4717, wilting point
    # 0.4 x 20 x 1.4 / 100 = 0.112; (0.4717 - 0.15 - 0.112) x 500 / 10 = 10.49 hours
    (tmp_path / "soils.sol").write_text("soils.sol: test\nname nly hyd_grp dp_tot anion_excl perc_crk texture\n"
                                        "s1 1 B 500.0 0.5 0.0 loam\n"
                                        "  500.0 1.4 0.15 10.0 1.0 20.0 40.0 40.0 0.0 0.1 0.3 0.0 0.0 7.0\n")
    s = BK.soils(tmp_path)
    tt = (1 - 1.4 / 2.65 - 0.15 - 0.4 * 20 * 1.4 / 100) * 500 / 10
    assert s["s1"]["dp_tot"] == 500.0 and s["s1"]["layers"][0]["tt_h"] == pytest.approx(tt) and tt == pytest.approx(10.49, abs=0.01)

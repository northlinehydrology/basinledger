"""Evapotranspiration from groundwater leaves solutes in the aquifer (docs/design.md, Evapotranspiration leaves
solutes in the aquifer; asked by the Virginia study, Dec 2, 2026).

MODFLOW 6's GWT takes water out through EVT at the cell's concentration unless SSM says otherwise, so ET from
groundwater removed chloride and weathering's ions (the Rappahannock's 90-day smoke run: 154 t of chloride, a third of
recharge's). Basin Ledger now gives every EVT package of the flow model a zero concentration with the MIXED condition
in each transport model's SSM (an SPC file of zeros, in the run's copy): the water leaves, the mass stays.
``[transport.<species>] et_takes_mass = true`` keeps MODFLOW 6's own rule for a species (nitrate taken up by riparian
trees).

- the run's copy: an SPC file of zeros per EVT package, list or array, and its line in SSM's FILEINPUT;
- on the synthetic salt example with an EVT package on every cell: EVT takes water and no mass, every transport and
  salt account closes every day, and the aquifer gains by evapoconcentration what EVT took before (the opt-out);
- a float64 record of that run replays bit for bit.
"""

from __future__ import annotations

import warnings

import numpy as np
import pytest
from conftest import RUNS
from test_salt import salt_config

EVT = {"surface": 88.5, "rate": 0.002, "depth": 5.0}  # m, m d-1, m: the water table within reach all year [A]


# ---------- the run's copy ----------

def _sim(tmp_path, arrays=False):
    import flopy

    from basinledger.coupling.transport import add_transport
    sim = flopy.mf6.MFSimulation(sim_name="t", sim_ws=str(tmp_path), exe_name="mf6")
    flopy.mf6.ModflowTdis(sim, time_units="days", nper=1, perioddata=[(1.0, 1, 1.0)])
    flopy.mf6.ModflowIms(sim)
    gwf = flopy.mf6.ModflowGwf(sim, modelname="gwf")
    flopy.mf6.ModflowGwfdis(gwf, nlay=1, nrow=2, ncol=3, delr=10.0, delc=20.0, top=50.0, botm=20.0)
    flopy.mf6.ModflowGwfnpf(gwf, k=1.0)
    flopy.mf6.ModflowGwfic(gwf, strt=45.0)
    if arrays:
        flopy.mf6.ModflowGwfevta(gwf, surface=50.0, rate=0.001, depth=3.0, pname="evt_up")
    else:
        flopy.mf6.ModflowGwfevt(gwf, stress_period_data={0: [((0, 0, 0), 50.0, 0.001, 3.0),
                                                             ((0, 1, 2), 50.0, 0.001, 3.0)]}, pname="strip")
    add_transport(sim, gwf, "chloride", 0.3, None)
    sim.write_simulation(silent=True)
    return tmp_path


@pytest.mark.parametrize("arrays, package", [(False, "strip"), (True, "evt_up")])
def test_each_evt_package_gets_a_zero_concentration_mixed(tmp_path, arrays, package):
    from basinledger.coupling.existing import add_et_leaves_mass
    ws = _sim(tmp_path, arrays)
    notes = add_et_leaves_mass(ws, "gwf", "gwt_chloride")
    assert len(notes) == 1 and "leaves the solute in the aquifer" in notes[0]
    ssm = (ws / "gwt_chloride.ssm").read_text().lower()
    spc = f"gwt_chloride.{package}.et.spc"
    assert f"{package}  spc6  filein  {spc}  mixed" in ssm
    text = (ws / spc).read_text().upper()
    if arrays:
        assert "READASARRAYS" in text and "CONSTANT 0.0" in text
    else:
        assert "MAXBOUND 2" in text and "1 CONCENTRATION 0.0" in text and "2 CONCENTRATION 0.0" in text
    # again: SSM already lists it, left as it is
    again = add_et_leaves_mass(ws, "gwf", "gwt_chloride")
    assert "already lists" in again[0]
    assert (ws / "gwt_chloride.ssm").read_text().lower().count(spc) == 1


CONFIG = """
name = "t"
[swatplus]
project = "p"
[modflow6]
workspace = "mf"
[recharge]
package = "rch"
source = "hru"
map = "all:hru0001"
[transport.chloride]
recharge = 0.02
{setting}
"""


@pytest.mark.parametrize("setting, expect", [
    ("", None), ("et_takes_mass = true", True), ("et_takes_mass = false", False),
    ('et_takes_mass = "yes"', "et_takes_mass is true or false"), ("et_take_mass = true", "unknown settings"),
])
def test_the_config_takes_et_takes_mass(tmp_path, setting, expect):
    from basinledger import config as C
    p = tmp_path / "t.toml"
    p.write_text(CONFIG.format(setting=setting))
    if isinstance(expect, str):
        with pytest.raises(ValueError, match=expect):
            C.load(p)
    else:
        assert C.load(p).transport["chloride"].get("et_takes_mass") is expect


# ---------- on the models ----------

def et_config(takes=(), **changes):
    cfg = salt_config(**changes)
    cfg.groundwater_to_soil = None  # the soil link refuses a model's own EVT; the Virginia study runs it off
    args = dict(cfg.mf6_builder_args)
    args.pop("soil", None)
    args["evt"] = EVT
    cfg.mf6_builder_args = args
    cfg.transport = {sp: dict(t, **({"et_takes_mass": True} if sp in takes else {})) for sp, t in cfg.transport.items()}
    return cfg


def run(cfg, name, days, replay=None):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days, users=False, **({"replay": replay} if replay else {}))
    xs = []
    try:
        while b.day < b.days:
            b.step()
            xs.append({sp: t.concentration().copy() for sp, t in b.transport.items()})
        return {"table": b.ledger.table(), "x": xs}
    finally:
        b.finalize()


DAYS = 180


@pytest.fixture(scope="module")
def leaves(swatplus):
    return run(et_config(replay_record=RUNS / "record-et", replay_precision="float64"), "et-leaves", DAYS)


@pytest.fixture(scope="module")
def takes(swatplus):
    return run(et_config(takes=("chloride", "weathering")), "et-takes", DAYS)


@pytest.mark.parametrize("sp", ["chloride", "weathering"])
def test_et_takes_water_and_leaves_the_mass(leaves, takes, sp):
    t, o = leaves["table"], takes["table"]
    et = np.nan_to_num(t["groundwater:boundary:evt"])
    assert et.sum() < -1000.0  # m3 out of the aquifer through EVT
    np.testing.assert_array_equal(np.nan_to_num(t[f"transport:{sp}:boundary:evt"]), 0.0)
    # every account closes every day, as before
    assert np.nanmax(np.abs(t[f"transport:{sp}:closure_share"])) < 1e-6
    assert np.nanmax(np.abs(t[f"salt:{sp}:closure_share"])) < 1e-9
    # the opt-out: EVT takes the cell's concentration, MODFLOW 6's own rule, and its water is the same
    np.testing.assert_array_equal(np.nan_to_num(o["groundwater:boundary:evt"])[:30], et[:30])
    took = -np.nansum(o[f"transport:{sp}:boundary:evt"])
    assert took > 0
    assert np.nanmax(np.abs(o[f"transport:{sp}:closure_share"])) < 1e-6
    # left behind, the aquifer holds more: its storage released less, by about what EVT took the other way (the
    # rest leaves with the river's gains at the higher concentration)
    kept = np.nansum(o[f"transport:{sp}:storage_release"]) - np.nansum(t[f"transport:{sp}:storage_release"])
    assert 0.5 * took < kept <= took * (1 + 1e-9)
    # evapoconcentration: the cells end more concentrated
    assert leaves["x"][-1][sp].mean() > takes["x"][-1][sp].mean()


def test_a_record_with_evt_replays_bit_for_bit(leaves):
    rep = run(et_config(), "et-replay", None, replay=RUNS / "record-et")
    assert len(rep["x"]) == DAYS
    for d in range(DAYS):
        for sp in ("chloride", "weathering"):
            np.testing.assert_array_equal(leaves["x"][d][sp], rep["x"][d][sp], err_msg=f"{sp} day {d}")
    for k in rep["table"]:
        if k.startswith(("salt:", "transport:")):
            np.testing.assert_array_equal(np.asarray(leaves["table"][k], float), np.asarray(rep["table"][k], float),
                                          err_msg=k)

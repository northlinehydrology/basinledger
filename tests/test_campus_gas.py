"""A campus's externality on the grid and its gas (design 0029, "Gas supply: no free lunch for on-site power"; Route 1,
round 3): the set examples/synthetic/scenarios/campus_gas.toml, on the synthetic gas grid (grid_gas.toml), run as
scenarios of water users. The baseline is the grid without the campus, its on-site plant held at zero; one case adds
the campus with its own gas plant on the UK gas bus, the other the campus on the grid alone. The tables split each
case's change into the campus's own units and the rest of the grid, and the parts close: on the units, on the gas
the campus's plant took off its bus, and on the grid's electricity."""
from __future__ import annotations

import csv
import dataclasses

import numpy as np
import pytest
from conftest import ROOT, RUNS

from basinledger import attribution as A
from basinledger import config as C
from basinledger import scenarios as SC

pypsa_bmi = pytest.importorskip("pypsa_bmi")
if not hasattr(pypsa_bmi.bmi, "link_ports"):
    pytest.skip("pypsa-bmi without stores and link ports (0.2)", allow_module_level=True)

SET = ROOT / "examples" / "synthetic" / "scenarios" / "campus_gas.toml"
EXAMPLE = ROOT / "examples" / "synthetic" / "grid_gas.toml"


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    path = tmp_path_factory.mktemp("campus-gas") / "set.toml"
    text = SET.read_text().replace('example = "../grid_gas.toml"',
                                   f'example = "{EXAMPLE.as_posix()}"\n'
                                   f'folder = "{(RUNS / "campus-gas").as_posix()}"')
    for rel in ("../user.toml", "../grid/onsite.toml"):
        text = text.replace(f'"{rel}"', f'"{(SET.parent / rel).resolve().as_posix()}"')
    path.write_text(text)
    tables = SC.run_set(path, workers=1, fresh=True)
    s = SC.load_set(path)
    return s, A.compare(s), tables


def rows(r, table, **match):
    return [x for x in r[table] if all(x[k] == v for k, v in match.items())]


def ext(r, case, part, line):
    (x,) = rows(r, "externality", case=case, part=part, line=line)
    return x["change"]


def grid(r, case, account):
    (x,) = rows(r, "grid", case=case, account=account)
    return x["change"]


def test_the_baseline_holds_the_onsite_plant_at_zero(ran):
    """The campus's own plant runs only in the case that adds its plant user; before the pause, and in the baseline
    and the grid-only case, London Gas made nothing and burned nothing."""
    s, _, _ = ran
    warm = 2
    for case in ("baseline", "campus_grid", "campus_onsite"):
        with open(s.folder / "cases" / case / "outputs" / "grid_generators.csv", newline="") as f:
            lg = [r for r in csv.DictReader(f) if r["generator"] == "London Gas"]
        fuel = np.array([float(r["fuel_MWh"]) for r in lg])
        assert len(fuel) == s.days
        assert (fuel[:warm] == 0).all()
        if case == "campus_onsite":
            assert (fuel[warm:] > 0).all() and {r["plant_user"] for r in lg} == {"onsite"}
        else:
            assert (fuel == 0).all() and {r["plant_user"] for r in lg} == {""}


def test_own_and_the_rest_add_up_to_every_unit(ran):
    _, r, _ = ran
    for case in ("campus_onsite", "campus_grid"):
        for q in ("electricity_MWh", "fuel_MWh", "co2_t"):
            own = sum(x["change"] for x in rows(r, "generators", case=case, quantity=q, own=True))
            rest = sum(x["change"] for x in rows(r, "generators", case=case, quantity=q, own=False))
            assert ext(r, case, "rest of the grid", q) == pytest.approx(rest, rel=1e-12)
            assert ext(r, case, "all units", q) == pytest.approx(own + rest, rel=1e-12)
            if own:
                assert ext(r, case, "own units", q) == pytest.approx(own, rel=1e-12)
    # on the grid alone, the campus has no units of its own
    assert not rows(r, "externality", case="campus_grid", part="own units")
    assert {x["generator"] for x in rows(r, "generators", case="campus_onsite", own=True)} == {"London Gas"}


def test_the_campus_plant_takes_its_gas_off_the_uk_bus(ran):
    """The own units' fuel is what the UK gas bus sent to the onsite gas link; the rest of the grid's gas plants'
    fuel change is what the gas buses sent to their links (carrier gas), to the existing plant's heat rate: its user
    burns at plant.toml's efficiency (six digits), the bus sends at the network's."""
    _, r, _ = ran
    c = "campus_onsite"
    assert ext(r, c, "own units", "fuel_MWh") == pytest.approx(grid(r, c, "fuel:UK gas:out:onsite gas"), rel=1e-9)
    assert ext(r, c, "own units", "fuel_MWh") > 0
    for case in ("campus_onsite", "campus_grid"):
        to_plants = sum(grid(r, case, f"fuel:{f}:out:gas") for f in ("DE gas", "UK gas")
                        if rows(r, "grid", case=case, account=f"fuel:{f}:out:gas"))
        gas_rest = sum(x["change"] for x in rows(r, "generators", case=case, quantity="fuel_MWh", own=False)
                       if x["carrier"] == "gas")
        assert gas_rest == pytest.approx(to_plants, rel=1e-5)


def test_the_units_change_is_the_grids(ran):
    """Every unit's electricity change is the grid's generation change, and that is what the network's balance moved:
    the users' load, losses, storage and links, less what went unserved."""
    _, r, _ = ran
    for case in ("campus_onsite", "campus_grid"):
        gen = grid(r, case, "grid:generation") - grid(r, case, "grid:not_made")
        assert ext(r, case, "all units", "electricity_MWh") == pytest.approx(gen, rel=1e-9)
        moved = sum(grid(r, case, k) for k in ("grid:load:users", "grid:losses", "grid:storage:charging",
                                                "grid:links:out")) \
            - sum(grid(r, case, k) for k in ("grid:unserved", "grid:storage:discharging", "grid:links:in"))
        assert grid(r, case, "grid:generation") == pytest.approx(moved, rel=1e-9, abs=1e-6)
        assert ext(r, case, "grid", "users' load") == pytest.approx(grid(r, case, "grid:load:users"), rel=1e-12)
        assert ext(r, case, "grid", "users' load") > 0


def test_the_grids_plants_water_is_in_every_case(ran):
    """The basin's existing plant runs more or less with the campus: its water is in the use table in both cases,
    though neither case changes it."""
    _, r, _ = ran
    for case in ("campus_onsite", "campus_grid"):
        (w,) = rows(r, "use", case=case, user="plant", account="withdrawal")
        gen = [x for x in rows(r, "generators", case=case, generator="Frankfurt Gas", quantity="electricity_MWh")]
        assert gen and np.sign(w["change"]) == np.sign(gen[0]["change"])


def test_the_tables_are_written(ran):
    _, _, tables = ran
    for name in ("grid.csv", "generators.csv", "externality.csv", "tables.md"):
        assert (tables / name).exists()
    md = (tables / "tables.md").read_text()
    assert "## The grid and its fuel: what each case moves" in md
    assert "Capture of the extra pumping" not in md     # no pumping in a grid-only set


def test_onsite_is_checked():
    cfg = C.load(EXAMPLE)
    cfg.run_folder = RUNS
    from basinledger.driver import Basin

    def problems(grid):
        c = dataclasses.replace(cfg, grid={**cfg.grid, **grid})
        with pytest.raises(ValueError) as e:
            Basin(c, run="campus-gas-bad", days=1).finalize()
        return str(e.value)

    assert "London Gas" in problems({"onsite": []})           # unmapped at a basin bus: map it or say why not
    assert "isn't a generator" in problems({"onsite": ["Nowhere"]})
    assert "without_water" in problems({"without_water": ["Frankfurt Wind", "London Gas"]})

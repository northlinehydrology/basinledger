"""The SWAT+ project's own point sources (recall objects with their records: sewer plants, in a study) keep their
water when Basin Ledger couples it. 0.45.0 set every point source through the BMI each day, zero where no route named
it, and the Little River study's 13 sewer plants (1.3 m3/s) vanished from its first coupled run (Dec 14, 2026)."""

from __future__ import annotations

import shutil

import numpy as np
import pytest

from basinledger import config as C
from basinledger.coupling import swatplus as S
from basinledger.driver import Basin
from conftest import ROOT, RUNS

DAYS = 20
FLOW = 864.0  # m3 a day, the plant's record: 0.01 m3/s


def project_with_a_plant(swatplus, tmp_path, flow: float):
    """Osu_1hru with a point source of its own on cha01, as a project's build would have it: daily record, FLOW."""
    proj = tmp_path / f"osu_{int(flow)}"
    shutil.copytree(swatplus / "Osu_1hru", proj)
    S.add_point_sources(proj, [("plant", "cha01")])
    rec = (proj / "plant.rec").read_text().splitlines()
    out = rec[:3]
    for ln in rec[3:]:
        f = ln.split()
        f[6] = repr(flow)
        out.append(" ".join(f))
    (proj / "plant.rec").write_text("\n".join(out) + "\n")
    (proj / "recall.rec").write_text((proj / "recall.rec").read_text().replace(
        "daily point sources (Basin Ledger)", "the project's own point sources"))
    return proj


def test_adding_point_sources_keeps_the_projects_own(swatplus, tmp_path):
    proj = project_with_a_plant(swatplus, tmp_path, FLOW)
    S.add_point_sources(proj, [("outfall", "cha01")])
    con = [ln.split() for ln in (proj / "recall.con").read_text().splitlines()[2:] if ln.split()]
    assert [(r[0], r[1], r[7]) for r in con] == [("1", "plant", "1"), ("2", "outfall", "2")]
    rec = [ln.split() for ln in (proj / "recall.rec").read_text().splitlines()[2:] if ln.split()]
    assert [(r[0], r[1], r[3]) for r in rec] == [("1", "plant", "plant.rec"), ("2", "outfall", "outfall.rec")]
    assert (proj / "object.cnt").read_text().splitlines()[2].split()[11] == "2"
    with pytest.raises(ValueError, match="already the SWAT\\+ project's own"):
        S.add_point_sources(proj, [("plant", "cha01")])


def run(proj, name):
    cfg = C.load(ROOT / "examples" / "synthetic" / "two_way.toml")
    cfg.run_folder = RUNS
    cfg.swat_project = proj
    cfg.point_sources = [("outfall", "cha01")]  # Basin Ledger's, no route on it: zero
    b = Basin(cfg, run=name, users=False, days=DAYS)
    got = []
    try:
        for _ in range(DAYS):
            b.step()
            got.append(dict(zip(b.sw.names(S.POINT), b.sw.get(S.POINT))))
        flow = np.array(b.series["flow:cha01"])
        t = b.ledger.totals()
    finally:
        b.finalize()
    return got, flow, t


def test_the_projects_own_point_source_keeps_its_record_when_coupled(swatplus, tmp_path):
    got, flow, t = run(project_with_a_plant(swatplus, tmp_path, FLOW), "own-point-source")
    assert all(d["plant"] == pytest.approx(FLOW / 86400.0, rel=1e-6) for d in got)
    assert all(d["outfall"] == 0.0 for d in got)
    _, flow0, _ = run(project_with_a_plant(swatplus, tmp_path, 0.0), "own-point-source-none")
    assert np.mean(flow[5:] - flow0[5:]) == pytest.approx(FLOW / 86400.0, rel=0.05)
    assert abs(t["groundwater:closure_share"]) < 1e-6 * DAYS

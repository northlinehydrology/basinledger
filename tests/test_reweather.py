"""A run moved to other weather (reweather.py): every model or none."""
import csv
import datetime as dt
import shutil
from pathlib import Path

import numpy as np
import pytest

from basinledger import config as C
from basinledger import reweather as R
from basinledger import weather as W
from basinledger.share import ShareError

SYN = Path(__file__).resolve().parents[1] / "examples" / "synthetic"


@pytest.fixture
def run(tmp_path):
    """The SWMM site alone, on an hourly [forcing] place, in a folder of its own."""
    shutil.copytree(SYN, tmp_path / "run", ignore=shutil.ignore_patterns("__pycache__", "runs"))
    return tmp_path / "run" / "site_alone.toml"


def wetter(cfg, folder: Path, factor=1.2) -> Path:
    folder.mkdir()
    for p, f in cfg.forcing.items():
        rows = list(csv.reader(open(f)))
        k = rows[0].index("precipitation")
        with open(folder / f"{p}.csv", "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(rows[0])
            w.writerows([*r[:k], repr(float(r[k]) * factor), *r[k + 1:]] for r in rows[1:])
    return folder


def test_where_the_weather_comes_from(run):
    (row,) = R.sources(run)
    assert row["kind"] == "forcing" and row["covers"] and row["precipitation_mm_a_year"] > 0


def test_every_place_moves(run, tmp_path):
    new = wetter(C.load(run), tmp_path / "wet")
    r = R.use(run, new, run.with_name("wet.toml"))
    a, b = r["before"][0], r["after"][0]
    assert b["precipitation_mm_a_year"] == pytest.approx(1.2 * a["precipitation_mm_a_year"])
    old, now = C.load(run), C.load(run.with_name("wet.toml"))
    assert set(old.forcing) == set(now.forcing) and all(f.is_relative_to(run.parent) for f in now.forcing.values())


def test_new_weather_can_be_seen_before_it_is_used(run, tmp_path):
    new = wetter(C.load(run), tmp_path / "wet")
    files = sorted(p.name for p in run.parent.rglob("*"))
    seen = R.use(run, new)
    assert seen["config"] is None and sorted(p.name for p in run.parent.rglob("*")) == files
    made = R.use(run, new, run.with_name("wet.toml"))
    assert R.lines(seen["after"]) == R.lines(made["after"]) != R.lines(made["before"])


def test_missing_weather_changes_nothing(run, tmp_path):
    before = sorted(p.name for p in run.parent.rglob("*"))
    (tmp_path / "none").mkdir()
    with pytest.raises(ShareError, match="none of it was changed"):
        R.use(run, tmp_path / "none", run.with_name("wet.toml"))
    assert sorted(p.name for p in run.parent.rglob("*")) == before


def test_weather_that_stops_early_is_refused(run, tmp_path):
    new = wetter(C.load(run), tmp_path / "short")
    f = next(new.glob("*.csv"))
    f.write_text("\n".join(f.read_text().splitlines()[:49]) + "\n")
    with pytest.raises(ShareError, match="the run is"):
        R.use(run, new, run.with_name("wet.toml"))


def test_a_calibration_does_not_follow_the_run_to_new_weather(run, tmp_path):
    (run.parent / "record.json").write_text("{}")
    run.write_text(run.read_text() + '\n[calibration]\nrecord = "record.json"\n')
    r = R.use(run, wetter(C.load(run), tmp_path / "wet"), run.with_name("wet.toml"))
    assert r["calibration_dropped"] and C.load(run.with_name("wet.toml")).calibration_record is None


def test_swatplus_gages_take_their_nearest_station(tmp_path):
    project = tmp_path / "swat"
    project.mkdir()
    (project / "file.cio").write_text("title\nclimate weather-sta.cli weather-wgn.cli null pcp.cli" + 5 * " null")
    (project / "pcp.cli").write_text("t\nfilename\na.pcp\nb.pcp\n")
    for g, lon in (("a.pcp", -85.0), ("b.pcp", -84.0)):
        (project / g).write_text(f"t\nnbyr tstep lat lon elev\n1 0 42.0 {lon} 200.0\n2010 1 1.0\n")
    new = tmp_path / "new"
    new.mkdir()
    W.write_csv(new / "precipitation.csv", W.Series(dt.date(2010, 1, 1), ["east", "west"], np.array([[3.0, 7.0]])))
    s = R._daily(new, "precipitation", project, {"east": (-84.1, 42.0), "west": (-85.1, 42.0)})
    assert s.gages == ["a.pcp", "b.pcp"] and s.values.tolist() == [[7.0, 3.0]]
    with pytest.raises(ShareError, match="stations.csv"):
        R._daily(new, "precipitation", project, None)

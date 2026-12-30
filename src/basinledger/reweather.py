"""A run's weather, listed, and a run moved to other weather in one step (docs/design/shared-runs.md).

    basinledger weather run.toml                                  # every place weather comes in, and what it holds
    basinledger weather run.toml --use era5/                      # what it would be on the weather in a folder
    basinledger weather run.toml --use era5/ --out run_era5.toml  # that run, made

Each model in a coupled run takes weather its own way: SWAT+ from daily gage files, HEC-HMS, HEC-RAS, SWMM and the water
users from an hourly ``[forcing]`` place. A run where some have the new weather and the rest the old is wrong with no
sign of it, so ``use`` moves all of them or stops, naming what the folder lacks and what keeps weather of its own.

The folder holds, for what the run has:

    <place>.csv           hourly, for each [forcing] place (forcing.Hourly: time, precipitation, temperature, ...)
    <variable>.csv        daily, for SWAT+: precipitation, temperature_max, temperature_min, solar, humidity, wind
                          (weather.KINDS and their units); a date column, then a column per SWAT+ gage file
    stations.csv          optional: name, lon, lat; then the daily files' columns are these stations, and each SWAT+
                          gage takes the nearest

The new config is the old one with its weather changed. It has no calibration record: a calibration is to the weather
it was made on.
"""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import shutil
import tempfile
from pathlib import Path

import numpy as np

from . import config as C
from . import weather as W
from .forcing import Hourly
from .share import ShareError, _period

# models that read weather from their own files, which this can't change, and where that is
OWN = {"hspf": "HSPF reads its met series from its WDM files ([hspf] met takes them from [forcing])",
       "aermod": "AERMOD's surface file is made from the weather with AERMET; make it again",
       "nextgen": "a finished NextGen run holds its own forcing"}


def _means(precip_mm: np.ndarray | None, temp: np.ndarray | None, days: float) -> dict:
    return {"precipitation_mm_a_year": None if precip_mm is None else float(precip_mm.sum() / days * 365.25),
            "temperature_c": None if temp is None else float(np.nanmean(temp))}


def _hourly(path: Path, start: dt.date, days: int) -> dict:
    h = Hourly(path)
    first = dt.datetime.combine(start, dt.time())
    i, n = round((first - h.times[0]).total_seconds() / 3600), days * 24
    covers = i >= 0 and i + n <= len(h.times)
    cut = {k: v[i:i + n] for k, v in h.columns.items()} if covers else {}
    return {"file": path, "step": "hourly", "holds": sorted(h.columns), "from": h.times[0].date(),
            "to": h.times[-1].date(), "covers": covers,
            **_means(cut.get("precipitation"), cut.get("temperature"), days)}


def _swat(cfg: C.ExampleConfig, start: dt.date, days: int) -> dict:
    spec, kinds = cfg.weather or {}, {}
    last = start + dt.timedelta(days=days - 1)
    for k, (_, _, gk, _) in W.KINDS.items():
        if gages := W.gage_files(cfg.swat_project, gk):
            kinds[k] = W._series(cfg.swat_project, spec, k, gages)
    out = {"file": cfg.swat_project, "step": "daily", "holds": list(kinds), "gages": 0, "covers": bool(kinds),
           "from": None, "to": None}
    if kinds:
        out |= {"from": max(s.start for s in kinds.values()), "to": min(s.end for s in kinds.values()),
                "gages": max(len(s.gages) for s in kinds.values())}
        out["covers"] = out["from"] <= start and last <= out["to"]
    cut = {k: s.between(start, last).values for k, s in kinds.items()} if out["covers"] else {}
    p = cut.get("precipitation")
    t = (cut["temperature_max"] + cut["temperature_min"]) / 2 if "temperature_max" in cut else None
    return out | _means(None if p is None else np.nanmean(p, axis=1), t, days)


def sources(path: str | Path) -> list[dict]:
    """Every place weather comes into a run: ``name`` (a [forcing] place, or a model), ``shared`` (``use`` can change
    it), its file, step, variables and days, whether it covers the run, and its means over the run's days."""
    cfg = C.load(path, engines=False)
    start, days = _period(cfg)
    out = [{"name": p, "kind": "forcing", "shared": True, **_hourly(f, start, days)} for p, f in cfg.forcing.items()]
    if cfg.swat_project is not None:
        out.append({"name": "swatplus", "kind": "swatplus", "shared": True, **_swat(cfg, start, days)})
    raw = _raw(path)
    own = [m for m in OWN if m in raw and not (m == "hspf" and cfg.hspf["met"])]   # met: HSPF's is the run's forcing
    if m := cfg.hspf and [x["file"] for x in cfg.hspf["met"].values() if isinstance(x, dict)]:
        out.append({"name": "hspf", "kind": "hspf", "shared": False,
                    "note": f"HSPF's potential ET is a daily CSV of its own ({m[0].name}); give the [forcing] place a "
                            "potential_et column for it to move with the rest"})
    out += [{"name": m, "kind": m, "shared": False, "note": OWN[m]} for m in own]
    return out


def _raw(path) -> dict:
    import tomllib
    return tomllib.loads(Path(path).read_text(encoding="utf-8"))


def _daily(folder: Path, kind: str, project: Path, stations: dict | None) -> W.Series:
    """A variable's new series, a column per SWAT+ gage file."""
    gages = W.gage_files(project, W.KINDS[kind][2])
    s = W.read_csv(folder / f"{kind}.csv")
    if stations is None:
        try:
            return s.columns(gages)
        except KeyError as e:
            raise ShareError(f"{folder / (kind + '.csv')}: {e.args[0]}. Name its columns for SWAT+'s gage files, or "
                             "give stations.csv (name, lon, lat) and each gage takes its nearest") from None
    if missing := [g for g in s.gages if g not in stations]:
        raise ShareError(f"stations.csv has no {', '.join(missing[:5])}, columns of {kind}.csv")
    where = [stations[g] for g in s.gages]
    at = [(project / g).read_text().splitlines()[2].split() for g in gages]    # nbyr, tstep, lat, lon, elev
    return W.from_grid(s.start, s.values, np.array([x for x, _ in where]), np.array([y for _, y in where]), gages,
                       [float(a[3]) for a in at], [float(a[2]) for a in at])


def use(path: str | Path, folder: str | Path, out: str | Path | None = None) -> dict:
    """The run at ``path`` on the weather in ``folder``, as a new config ``out`` in the same folder, its series
    copied to ``weather/<out's name>/`` beside it. Refuses unless every model gets the new weather for all of the
    run's days. Without ``out`` nothing is written: the answer is what the weather would be, or the same refusal."""
    import tomlkit
    path, folder, out = Path(path).resolve(), Path(folder), Path(out).resolve() if out else None
    if out and (out.parent != path.parent or out == path):
        raise ShareError(f"the new config goes beside the old one, under another name: {path.parent}/<name>.toml")
    if out and out.exists():
        raise ShareError(f"{out} is there already")
    cfg, before = C.load(path, engines=False), sources(path)
    start, days = _period(cfg)
    last, problems = start + dt.timedelta(days=days - 1), []
    problems += [s["note"] for s in before if not s["shared"]]
    new = {p: folder / f"{p}.csv" for p in cfg.forcing}
    for p, f in new.items():
        if not f.is_file():
            problems.append(f"no {f.name}, hourly weather for the [forcing] place {p}")
            continue
        h, was = _hourly(f, start, days), next(s for s in before if s["name"] == p)
        if not h["covers"]:
            problems.append(f"{f.name} runs {h['from']} to {h['to']}; the run is {start} to {last}")
        if lost := sorted(set(was["holds"]) - set(h["holds"])):
            problems.append(f"{f.name} has no {', '.join(lost)}, which {was['file'].name} has")
    series = {}
    if cfg.swat_project is not None:
        stations = None
        if (folder / "stations.csv").is_file():
            with open(folder / "stations.csv", newline="", encoding="utf-8-sig") as fh:
                stations = {r["name"]: (float(r["lon"]), float(r["lat"])) for r in csv.DictReader(fh)}
        for kind, (_, _, gk, _) in W.KINDS.items():
            if not W.gage_files(cfg.swat_project, gk):
                continue
            if not (folder / f"{kind}.csv").is_file():
                problems.append(f"no {kind}.csv, daily weather SWAT+ reads")
                continue
            s = _daily(folder, kind, cfg.swat_project, stations)
            if s.start > start or s.end < last:
                problems.append(f"{kind}.csv runs {s.start} to {s.end}; the run is {start} to {last}")
            elif np.isnan(s.between(start, last).values).any():
                problems.append(f"{kind}.csv has missing values in the run's days")
            series[kind] = s
    if not cfg.forcing and cfg.swat_project is None:
        problems.append("the run has no weather to change")
    if problems:
        raise ShareError("this run can't move to that weather yet, and none of it was changed:\n- "
                         + "\n- ".join(problems))

    doc = tomlkit.parse(path.read_text(encoding="utf-8"))
    record = "calibration" in doc and doc["calibration"].pop("record", None) is not None
    said = {"before": before, "calibration_dropped": record, "change_kept": bool((cfg.weather or {}).get("change"))}
    if out is None:
        with tempfile.TemporaryDirectory(prefix="basinledger-weather-") as tmp:
            for kind, s in series.items():
                W.write_csv(Path(tmp) / f"{kind}.csv", s)
            now = {k: Path(tmp) / f"{k}.csv" for k in series}
            then = dataclasses.replace(cfg, weather={**(cfg.weather or {}), **now})
            after = [s | (_hourly(new[s["name"]], start, days) if s["kind"] == "forcing" else _swat(then, start, days))
                     for s in before]
        return said | {"config": None, "weather": None, "after": after}

    place = path.parent / "weather" / out.stem
    if place.exists():
        raise ShareError(f"{place} is there already")
    place.mkdir(parents=True)
    for p, f in new.items():
        shutil.copyfile(f, place / f.name)
        doc["forcing"][p] = f"weather/{out.stem}/{f.name}"
    for kind, s in series.items():
        W.write_csv(place / f"{kind}.csv", s)
        if "weather" not in doc:
            doc.add("weather", tomlkit.table())
        doc["weather"][kind] = f"weather/{out.stem}/{kind}.csv"
    out.write_text(tomlkit.dumps(doc), encoding="utf-8")
    return said | {"config": str(out), "weather": str(place), "after": sources(out)}


def lines(rows: list[dict]) -> list[str]:
    """``sources``'s rows, for a person."""
    out = []
    for r in rows:
        if not r["shared"]:
            out.append(f"{r['name']}: its own ({r['note']})")
            continue
        p, t = r["precipitation_mm_a_year"], r["temperature_c"]
        means = ", ".join(([] if p is None else [f"{p:.0f} mm a year"]) + ([] if t is None else [f"{t:.1f} C"]))
        n = f"{r['gages']} gage{'' if r['gages'] == 1 else 's'}, " if r.get("gages") else ""
        out.append(f"{r['name']}: {r['step']}, {n}{r['from']} to {r['to']}"
                   + (f"; over the run {means}" if means else "") + ("" if r["covers"] else "; doesn't cover the run"))
    return out

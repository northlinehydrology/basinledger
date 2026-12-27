"""Where a composition's places are, from the models' own files: a part's ``map`` in the composition document.

``{crs, units, points, lines, flows}``: ``points`` gives a port or element its x and y, ``lines`` a river's course by
reach (upstream first), ``flows`` the pairs of points water passes between inside the model. ``crs`` is "EPSG:4326"
where the file gives longitude and latitude, and absent where it gives coordinates in a system it doesn't name, which is
usual: a HEC-RAS geometry and a HEC-HMS basin's canvas hold numbers and no more. ``ties`` are the places a file gives
both ways, [x, y, longitude, latitude], which tell the system. Nothing is guessed here; whoever draws the map says what
system they took, and why.

Read: HEC-RAS's river centerlines, cross sections and 1D flow boundaries; HEC-HMS's elements; SWAT+'s channels,
reservoirs and point sources. A model with none of these in its files has no ``map``.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from .salt import _con

MOST = 240      # points kept along a reach: enough to draw, not to measure
LONLAT = "EPSG:4326"


def _xy(p) -> list[float]:
    return [round(float(p[0]), 6), round(float(p[1]), 6)]


def _split(h, group: str) -> list[np.ndarray]:
    """A HEC-RAS geometry group's polylines, one array of points each."""
    info, pts = h[f"{group}/Polyline Info"][()], h[f"{group}/Polyline Points"][()]
    return [pts[i[0]:i[0] + i[1]] for i in info]


def _text(v) -> str:
    return v.decode(errors="replace").strip() if isinstance(v, bytes) else str(v).strip()


def hecras(plan: Path, boundaries: list[tuple[str, str]]) -> dict | None:
    """``boundaries``: each 1D flow boundary's port and its id in the plan."""
    import h5py
    with h5py.File(plan, "r") as h:
        river, cross = "Geometry/River Centerlines", "Geometry/Cross Sections"
        if f"{river}/Polyline Points" not in h or f"{cross}/Polyline Points" not in h:
            return None
        units = "m" if _text(h.attrs.get("Units System", "")).upper().startswith("SI") else "ft"
        rows, line = h[f"{river}/Attributes"][()], _split(h, river)
        at = h[f"{cross}/Attributes"][()]
        course = {f"{_text(r['River Name'])}/{_text(r['Reach Name'])}": p for r, p in zip(rows, line)}
        points, along = {}, {}
        for r, cut in zip(at, _split(h, cross)):
            reach, rs = f"{_text(r['River'])}/{_text(r['Reach'])}", _text(r["RS"])
            if reach not in course:
                continue
            p = _on(course[reach], cut)
            points[f"{reach}/{rs}"] = _xy(p)
            m = re.match(r"[\d.]+", rs)
            if m:
                along.setdefault(reach, []).append((float(m.group()), p))
    for port, full in boundaries:
        m = re.match(r"River: (.*?)  Reach: (.*?)  RS: ([\d.]+)(?: to ([\d.]+))?", full)
        near = along.get(f"{m[1].strip()}/{m[2].strip()}") if m else None
        if near:      # a lateral at the middle of its stretch, by station
            s = (float(m[3]) + float(m[4] or m[3])) / 2
            near = sorted(near, key=lambda x: x[0])
            st = [x[0] for x in near]
            points[port] = _xy([np.interp(s, st, [x[1][k] for x in near]) for k in (0, 1)])
    return {"units": units, "points": points,
            "lines": [{"id": k, "xy": [_xy(p) for p in _thin(v)]} for k, v in course.items()]}


def _thin(p: np.ndarray) -> np.ndarray:
    return p if len(p) <= MOST else p[np.unique(np.linspace(0, len(p) - 1, MOST).astype(int))]


def _on(course: np.ndarray, cut: np.ndarray) -> np.ndarray:
    """Where a cross section's cut line meets the river: the crossing, or the course's nearest point to its middle."""
    a, b = course[:-1, None], course[1:, None]
    c, d = cut[None, :-1], cut[None, 1:]
    r, s, q = b - a, d - c, c - a
    det = r[..., 0] * s[..., 1] - r[..., 1] * s[..., 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (q[..., 0] * s[..., 1] - q[..., 1] * s[..., 0]) / det
        u = (q[..., 0] * r[..., 1] - q[..., 1] * r[..., 0]) / det
    hit = np.argwhere((t >= 0) & (t <= 1) & (u >= 0) & (u <= 1))
    if len(hit):
        i, j = hit[0]
        return course[i] + t[i, j] * (course[i + 1] - course[i])
    mid = cut.mean(axis=0)
    return course[np.argmin(((course - mid) ** 2).sum(axis=1))]


def hechms(basin: Path) -> dict | None:
    """Longitude and latitude where every element has them, else the canvas's coordinates."""
    from hechms_bmi.project import blocks, get_prop

    lines = basin.read_text(errors="replace").splitlines()
    found, flows = {}, []
    for b in blocks(lines):
        if b.kind not in ("Subbasin", "Reach", "Junction", "Reservoir", "Source", "Sink", "Diversion"):
            continue
        found[b.name] = [_float(get_prop(lines, b, k)) for k in
                         ("Longitude Degrees", "Latitude Degrees", "Canvas X", "Canvas Y")]
        down = get_prop(lines, b, "Downstream")
        if down:
            flows.append([b.name, down])
    for (i, j), more in (((0, 1), {"crs": LONLAT, "units": "deg"}), ((2, 3), {})):
        if found and all(v[i] is not None and v[j] is not None for v in found.values()):
            ties = [] if i == 0 else [_xy(v[2:]) + _xy(v[:2]) for v in found.values() if None not in v]
            return {**more, "points": {n: _xy((v[i], v[j])) for n, v in found.items()}, "lines": [],
                    "flows": [f for f in flows if f[1] in found], **({"ties": ties} if ties else {})}
    return None


def _float(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def swatplus(project: Path) -> dict | None:
    """Channels, reservoirs and point sources, and what each drains to. One written with no place (zeros) is left out."""
    points: dict[str, list[float]] = {}
    names, down = {}, []
    for file, kind in (("reservoir.con", "res"), ("recall.con", "recall"), ("chandeg.con", "sdc")):
        if not (project / file).exists():
            continue
        rows = [ln.split() for ln in (project / file).read_text().splitlines()[1:] if ln.strip()]
        head = [x.lower() for x in rows[0]]
        if not {"name", "lat", "lon"} <= set(head):
            continue
        n, la, lo = (head.index(k) for k in ("name", "lat", "lon"))
        points |= {r[n]: _xy((r[lo], r[la])) for r in rows[1:]
                   if len(r) > max(n, la, lo) and (float(r[la]) or float(r[lo]))}
        for r in _con(project / file):
            names[(kind, r["id"])] = r["name"]
            down += [(r["name"], (o[0], o[1])) for o in r["out"]]
    if not points:
        return None
    flows = [[a, names[b]] for a, b in dict.fromkeys(down) if a in points and names.get(b) in points]
    return {"crs": LONLAT, "units": "deg", "points": points, "lines": [], "flows": flows}


def add(cfg, parts: list[dict]) -> None:
    """Each model part's ``map``, for the parts whose ports were read."""
    for p in parts:
        if "ports" not in p or "unread" in p:
            continue
        try:
            if p["model"] == "hecras":
                got = hecras(cfg.hecras["plan"], [(x["id"], x.get("label", x["id"])) for k in p["ports"]
                                                  if k["what"] == "flow boundaries" for x in k["items"]])
            elif p["model"] == "hechms":
                from hechms_bmi.project import Project
                got = hechms(Project.find(cfg.hechms["project"]).basin_file(cfg.hechms["run"]))
            elif p["model"] == "swatplus":
                got = swatplus(cfg.swat_project)
            else:
                got = None
        except (OSError, KeyError, ValueError, IndexError):     # a map is a help, never what stops a description
            got = None
        if got:
            p["map"] = got

"""The percolation's mass through MODFLOW 6's unsaturated zone: UZT on UZF's cells (docs/design.md, "Mass through the
unsaturated zone: UZT, and the delay's store").

Each species' transport model (``gwt_<species>``) has a UZT package on the UZF package ``[recharge.uzf]`` names, one
feature per UZF cell, in UZF's order. Each day, after the day is prepared, every UZF land cell's infiltration
concentration (UZT's CONCINFL) is set to the concentration of the water SWAT+ sent the cell, so UZT takes SWAT+'s mass
with the infiltration, carries it down the chain with the waves and puts it into the aquifer's cells with UZF's flow
into the groundwater. Rejected infiltration leaves at the infiltration's concentration, as its water does.

UZT's own budget, kg, each day: what it took (CONCINFL x UZF's APPLIEDINF) = what it put into the aquifer (its
SIMVALS) + its storage change (less its STORAGE term, QSTO) + what left with the rejected water (CONCINFL x REJINF),
held to ``closure_rtol`` of the larger of the day's gross mass and the mass it holds, floored at 1e-6 kg. Its mass in
storage is each feature's concentration (a row of the transport model's solution, X, after the cells) times UZF's
water above residual content in the feature, which matches its storage term to rounding. Restarts carry the
concentrations with X.

Concentrations kg m-3, masses kg, MODFLOW 6 in meters and days."""

from __future__ import annotations

import numpy as np

CLOSURE_FLOOR = 1e-6  # kg: the smallest scale the residual is held against


class UztLink:
    """One species' UZT on the UZF link's cells. ``t``: the species' ``Transport``; ``uzf``: the ``UzfLink``;
    ``package``: the UZT package's name in the transport model."""

    def __init__(self, t, uzf, package: str = "uzt", closure_rtol: float = 1e-6):
        self.t, self.uzf, self.package = t, uzf, package.upper()
        self.mf6 = uzf.mf6
        self.model = t.model
        self.closure_rtol = float(closure_rtol)
        self.day: dict[str, float] = {}

    # ---------- start-up ----------
    def problems(self) -> list[str]:
        """What keeps this UZT from carrying the link's mass, all at once."""
        api, m, p = self.mf6.api, self.model, self.package
        where = f"{m.lower()}"
        names = set(api.get_input_var_names()) | set(api.get_output_var_names())
        if f"{m}/{p}/CONCINFL" not in names:
            return [f"{where} has no UZT package named {p.lower()!r} ([recharge.uzf] uzt): the percolation's mass "
                    "through UZF's cells needs one, on the UZF package"]
        out = []
        # the flow packages an advanced package carries (FMI's IATP): UZT's flow package is the UZF package
        if self.uzf.package.upper() not in self.t.advanced:
            other = sorted(x.lower() for x in self.t.advanced) or "none"
            out.append(f"{where}'s UZT {p.lower()!r} isn't on the UZF package {self.uzf.package.lower()!r} (the flow "
                       f"packages an advanced package carries: {other})")
        n = int(api.get_value(f"{m}/{p}/NCV")[0])
        if n != len(self.uzf.nodes):
            out.append(f"{where}'s UZT {p.lower()!r} has {n} features; UZF has {len(self.uzf.nodes)} cells, one "
                       "feature each")
        if int(api.get_value(f"{m}/{p}/IMOVER")[0]) != 0:
            out.append(f"{where}'s UZT {p.lower()!r} has a mover (the model's MVT): UZF's is off, so its mass has "
                       "nowhere to move")
        if not self.mf6.si:
            out.append(f"{where}: UZT is built for a model in meters and days; this one is in "
                       f"{self.mf6.units_summary()}")
        return out

    # ---------- the day ----------
    def _x(self) -> np.ndarray:
        """Each feature's concentration, kg m-3: its rows of the transport model's solution, after the cells."""
        api, m, p = self.mf6.api, self.model, self.package
        nodes = int(api.get_value(f"{m}/DIS/NODES")[0])
        off = nodes + int(api.get_value(f"{m}/{p}/IOFFSET")[0])
        return np.asarray(api.get_value(f"{m}/X"), float)[off: off + len(self.uzf.nodes)]

    def set_infiltration(self, c_node: np.ndarray) -> np.ndarray:
        """The day's infiltration concentration per node (kg m-3) set on the land features' CONCINFL (0 on the rest).
        After the day is prepared. Returns what was set, per feature."""
        land, nodes = self.uzf.land, self.uzf.nodes
        c = np.zeros(len(nodes))
        c[land] = np.asarray(c_node, float)[nodes[land]]
        addr = self.mf6.address("CONCINFL", self.model, self.package)
        cur = self.mf6.api.get_value(addr)
        cur[: len(c)] = c
        self.mf6.api.set_value(addr, cur)
        return c

    def in_storage(self) -> float:
        """UZT's mass at the day's end, kg: each feature's concentration x UZF's water above thtr in it."""
        return float(np.sum(self._x() * self.uzf.water()))

    def after_solve(self) -> dict[str, float]:
        """The day's UZT accounts, kg: applied, to the water table, storage change (a gain positive), rejected, the
        residual, the bound it is held to and its share, and the mass held at the day's end (a state)."""
        m, p, n = self.model, self.package, len(self.uzf.nodes)
        cin = np.asarray(self.mf6.api.get_value(self.mf6.address("CONCINFL", m, p)), float)[:n]
        um, up = self.uzf.mf6.model, self.uzf.package
        applied = float(np.sum(cin * self.mf6.get("APPLIEDINF", um, up).astype(float)[:n]))
        rej = float(np.sum(cin * self.mf6.get("REJINF", um, up).astype(float)[:n]))
        to_wt = float(np.sum(self.mf6.api.get_value(self.mf6.address("SIMVALS", m, p))[:n]))
        gain = -float(np.sum(self.mf6.api.get_value(self.mf6.address("QSTO", m, p))[:n]))
        held = self.in_storage()
        scale = max(applied + abs(to_wt) + abs(gain) + abs(rej), abs(held), CLOSURE_FLOOR)
        res = applied - to_wt - gain - rej
        self.day = {"applied": applied, "to_water_table": to_wt, "storage_change": gain, "rejected": rej,
                    "residual": res, "closure_bound": self.closure_rtol * scale, "closure_share": res / scale,
                    "in_storage": held}
        return self.day

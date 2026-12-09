"""A user with no return needs no route (design 0028, B13): a consumed-only user (livestock, a reported irrigator)
leaves ``return`` out, in place of a dummy ``outfall:<name>_none``; its return must then be nothing every day."""

from __future__ import annotations

import dataclasses
import warnings

import numpy as np
import pytest
from conftest import ROOT, RUNS

from basinledger import config as C

EX = ROOT / "examples" / "synthetic"


def _run(cfg, name, days=10):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days)
    try:
        b.run()
        return b.ledger.table()
    finally:
        b.finalize()


def _alone(tmp_path, consumed):
    (tmp_path / "herd.toml").write_text(f"withdrawal = 0.0002\nconsumed_fraction = {consumed}\n")
    cfg = C.load(EX / "users_alone.toml")
    cfg.run_folder = RUNS
    cfg.users = [dataclasses.replace(cfg.users[0], name="herd", config=tmp_path / "herd.toml",
                                     returns="none:herd")]
    return cfg


def test_the_return_left_out_reads_as_none(tmp_path):
    p = tmp_path / "x.toml"
    p.write_text((EX / "users_alone.toml").read_text().replace('return = "outfall:creek"\n', ""))
    (u,) = C.load(p).users
    assert u.returns == "none:plant" and u.parts == {}


def test_a_consumed_only_user_runs_with_no_route(tmp_path):
    t = _run(_alone(tmp_path, 1.0), "no-return")
    assert (t["user:herd:withdrawal"] > 0).all()
    np.testing.assert_array_equal(t["user:herd:return"], 0.0)
    np.testing.assert_allclose(t["user:herd:consumption"], t["user:herd:withdrawal"], rtol=1e-12)
    assert not [k for k in t if k.startswith("route:none")]


def test_a_return_with_no_route_is_refused(tmp_path):
    with pytest.raises(ValueError, match="has no return route"):
        _run(_alone(tmp_path, 0.9), "no-return-refused", days=1)

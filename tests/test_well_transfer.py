"""A transfer from a well (design 0028, B9): a lake augmentation well, ``[[transfers]] from = "well:<name>"``, pumps
groundwater the rules ask for (here ``lake_level``, B6) and its water goes into the lake's reservoir through a point
source the next day, held overnight as an intake's is.

- coupled (the synthetic foreign model's pond on Osu_1hru's reservoir, LAK active, a well of its own added beside
  it): what the well pumped is the transfer's delivered water, and it reaches the point source the next day, every
  pair closed;
- refused: a from that is neither an intake nor a well.
"""

from __future__ import annotations

import warnings

import numpy as np
import pytest
from conftest import RUNS

from basinledger import config as C
from basinledger.config import WellConfig


def _augmented(swatplus):
    from test_lakes import with_the_pond
    cfg = with_the_pond("active", swatplus)
    cfg.wells = list(cfg.wells) + [WellConfig("aug", "wel_aug", (1, 3, 3), add=True)]
    cfg.point_sources = list(cfg.point_sources) + [("into_pond", "res:res01")]
    cfg.transfers = [{"name": "aug", "from": "well:aug", "to": "swat:point_source:into_pond", "capacity": 0.0005}]
    cfg.rules = list(cfg.rules) + [{"name": "hold the pond", "kind": "lake_level", "transfer": "aug",
                                    "lake": "res01", "on_below": 1e4, "rate": 0.0003}]  # always below: always on
    return cfg


def test_a_well_into_a_lake(swatplus):
    from basinledger.driver import Basin
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(_augmented(swatplus), run="well-transfer", days=20)
        try:
            b.run()
            t = b.ledger.table()
        finally:
            b.finalize()
    k, r = "transfer:aug:", "route:well:aug:"
    pumped = np.asarray(t[r + "delivered"])
    assert pumped[0] == 0.0
    np.testing.assert_allclose(pumped[1:], 0.0003 * 86400.0, rtol=1e-9)  # the rule's rate, from day 1
    np.testing.assert_allclose(t[k + "delivered"], pumped, rtol=1e-12)
    sent = np.asarray(t[k + "sent"])
    np.testing.assert_allclose(sent[1:], pumped[:-1], rtol=1e-12)  # into the lake the next day
    np.testing.assert_allclose(t["route:swat:point_source:into_pond:requested"], sent, rtol=1e-12)


def test_what_is_refused(tmp_path):
    with pytest.raises(ValueError, match="or a well"):
        C._transfer(tmp_path / "basin.toml", {"name": "x", "from": "ground:y", "to": "outfall:z", "capacity": 1.0})
    C._transfer(tmp_path / "basin.toml", {"name": "x", "from": "well:y", "to": "outfall:z", "capacity": 1.0})

"""swatplus-bmi's channel surface setting passed through (``[swatplus] channel_surface``; docs/design.md, The channel
surface passed through to swatplus-bmi):
- the setting, read and checked; unset by default;
- on SWAT+ (a swatplus-bmi with its patch 0006), the synthetic example: "land" reaches the start file and the channels
  take no rain or evaporation, with the channel books closing every day either way; unset, no start file;
- refused on a swatplus-bmi without it;
- a restart: swatplus-bmi keeps the setting a state was saved with, so a restart whose config says otherwise is
  refused, and one that agrees matches the unbroken run to the bit."""

from __future__ import annotations

import json
import warnings

import numpy as np
import pytest
from conftest import RUNS, SYNTHETIC, synthetic_config

from basinledger import channels as CH
from basinledger import config as C
from basinledger.coupling import swatplus as S
from basinledger.driver import Basin


def _load(tmp_path, line: str):
    text = SYNTHETIC.read_text().replace('[swatplus]\n', f'[swatplus]\n{line}\n', 1)
    (tmp_path / "basin.toml").write_text(text)
    return C.load(tmp_path / "basin.toml")


# ---------- the setting ----------

def test_unset_by_default():
    assert C.load(SYNTHETIC).channel_surface is None


@pytest.mark.parametrize("value", ["land", "swat"])
def test_the_setting_is_read(tmp_path, value):
    assert _load(tmp_path, f'channel_surface = "{value}"').channel_surface == value


@pytest.mark.parametrize("value", ['"none"', '"hru"', "true"])
def test_another_value_is_refused(tmp_path, value):
    with pytest.raises(ValueError, match=r"\[swatplus\] channel_surface is one of"):
        _load(tmp_path, f"channel_surface = {value}")


def test_the_start_file_takes_it_after_the_routing_fix(tmp_path):
    p = (tmp_path / "proj").resolve()
    f = S.write_start_file(tmp_path / "a.toml", p, routing_fix="muskingum_daily", channel_surface="land")
    assert f.read_text() == f'project = "{p.as_posix()}"\nrouting_fix = "muskingum_daily"\nchannel_surface = "land"\n'


# ---------- on SWAT+: the synthetic example ----------

DAYS = 120


@pytest.fixture(scope="module")
def surface(swatplus):
    if not S.has_channel_surface():
        pytest.skip("the channel surface setting needs a swatplus-bmi with its patch 0006")
    return swatplus


def _basin(name, channel_surface=None, days=DAYS, restart=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Basin(synthetic_config(channel_surface=channel_surface), run=name, days=days, restart=restart)


def _outflow(b, days):
    """cha01's outflow, m3 s-1, day by day, from SWAT+."""
    v = np.zeros(b.swat.get_grid_size(b.swat.get_var_grid(S.QOUT)))
    out = []
    for _ in range(days):
        b.step()
        b.swat.get_value(S.QOUT, v)
        out.append(v[0])
    return np.array(out)


def _run(name, channel_surface=None):
    b = _basin(name, channel_surface)
    try:
        q = _outflow(b, DAYS)
        b.write_outputs()
        return q, b.folder, b.ledger.table(), b.channel_water
    finally:
        b.finalize()


@pytest.mark.slow
def test_land_reaches_the_start_file_and_the_channels_take_no_rain(surface):
    stock, off, t_off, books_off = _run("cs-unset")
    land, on, t_on, books_on = _run("cs-land", "land")
    assert not (off / "swatplus-bmi.toml").exists()          # unset: SWAT+ started from the project, as before
    assert "channel_surface" not in json.loads((off / "outputs" / "summary.json").read_text())
    swat = (on / "swatplus").resolve().as_posix()
    assert (on / "swatplus-bmi.toml").read_text() == f'project = "{swat}"\nchannel_surface = "land"\n'
    assert json.loads((on / "outputs" / "summary.json").read_text())["channel_surface"] == "land"
    # stock puts rain on the channel; "land" puts neither rain nor evaporation, and each day still closes (the
    # example's channel evaporates nothing in these months either way: swatplus-bmi's tests cover evaporation)
    if books_off is None or books_on is None:
        pytest.skip("this swatplus-bmi doesn't report a channel's whole day: no channel books to compare")
    assert np.nansum(t_off["channels:water:rain"]) > 0
    assert np.nansum(t_on["channels:water:rain"]) == 0 and np.nansum(t_on["channels:water:evaporation"]) == 0
    for t in (t_off, t_on):
        assert np.all(t["channels:water:channels_off"] == 0)
        assert np.nanmax(np.abs(t["channels:water:worst_share"])) < CH.RTOL
    assert np.abs(land - stock).max() > 0                     # SWAT+ routed less water on the rainy days


def test_a_swatplus_bmi_without_it_is_refused(surface, monkeypatch):
    monkeypatch.setattr(S, "has_channel_surface", lambda: False)
    with pytest.raises(ValueError, match="channel_surface needs a swatplus-bmi"):
        _basin("cs-old", "land", days=10)


@pytest.mark.slow
def test_a_restart_keeps_the_saved_setting_and_refuses_another(surface):
    n, k = 60, 25
    a = _basin("cs-unbroken", "land", days=n)
    try:
        unbroken = _outflow(a, n)
    finally:
        a.finalize()
    for value, state in (("land", "cs-state-land"), (None, "cs-state-stock")):
        w = _basin(f"{state}-warm", value, days=n)
        try:
            w.run(k)
            w.save(RUNS / state)
        finally:
            w.finalize()
    # swatplus-bmi's state carries the setting and a load takes it, so a config that says otherwise is refused
    with pytest.raises(ValueError, match="channel_surface is 'swat' but the saved state"):
        _basin("cs-restart-unset", None, days=n, restart=RUNS / "cs-state-land")
    with pytest.raises(ValueError, match="channel_surface is 'land' but the saved state"):
        _basin("cs-restart-land-on-stock", "land", days=n, restart=RUNS / "cs-state-stock")
    b = _basin("cs-restarted", "land", days=n, restart=RUNS / "cs-state-land")
    try:
        assert b.day == k
        restarted = _outflow(b, n - k)
    finally:
        b.finalize()
    assert restarted.tobytes() == unbroken[k:].tobytes()

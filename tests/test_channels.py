"""SWAT+'s channels' own books (channels.py): each channel's day closes, from what swatplus-bmi reports of it.

A stand-in for swatplus-bmi reports a small network's days the way SWAT+ 62.0.1 routes them (rates in 4-byte reals,
as SWAT+ keeps them; storage split at bankfull into the channel's and the floodplain's). A clean network closes every
day; the leaks found in a study (rain on the channels that the reported inflow leaves out, a reach that fills from
nothing) and the others a routine could make are caught, naming the channel, the day and the amount.
"""

from __future__ import annotations

import re
import warnings

import numpy as np
import pytest

from basinledger import channels as CH
from basinledger.ledger import Ledger

DAY = 86400.0
NAMES = ["cha01", "cha02", "cha03"]


class StandInSwat:
    """swatplus-bmi's channel reads for one day at a time: each term (m3 for the day; a rate as SWAT+'s m3 s-1, the
    daily record's in m3, each a 4-byte real) and the storage at the day's end (channel, floodplain; m3).
    ``leave_out``: variables it doesn't offer."""

    def __init__(self, channel, floodplain=None, leave_out=()):
        n = len(NAMES)
        self.store = {CH.STORAGE[0][1]: np.asarray(channel, float),
                      CH.STORAGE[1][1]: np.zeros(n) if floodplain is None else np.asarray(floodplain, float)}
        self.m3 = {v: np.zeros(n) for _, v, _ in (*CH.IN, *CH.OUT)}
        self.m3[CH.EXCHANGE] = np.zeros(n)
        self.per = {v: k for _, v, k in (*CH.IN, *CH.OUT)} | {CH.EXCHANGE: DAY}
        self.leave_out = set(leave_out)

    def has(self, v):
        return v not in self.leave_out and v in {**self.m3, **self.store}

    def names(self, v):
        return list(NAMES)

    def get(self, v):
        x = self.store[v] if v in self.store else self.m3[v] / self.per[v]
        return x.astype(np.float32).astype(np.float64)

    def report(self, channel, floodplain=None, **terms):
        """The day just done: each term's m3 (an array over the channels, or a number for all) and the end storage."""
        for v in self.m3:
            self.m3[v] = np.zeros(len(NAMES))
        names = {t: v for t, v, _ in (*CH.IN, *CH.OUT)} | {"groundwater_exchange": CH.EXCHANGE}
        for t, x in terms.items():
            self.m3[names[t]] = np.broadcast_to(np.asarray(x, float), (len(NAMES),)).copy()
        self.store[CH.STORAGE[0][1]] = np.asarray(channel, float)
        self.store[CH.STORAGE[1][1]] = (np.zeros(len(NAMES)) if floodplain is None
                                        else np.asarray(floodplain, float))


def routed(sw, days, rain=None, leak=None, seed=1):
    """A chain cha01 -> cha02 -> cha03 routed by a linear store each day (a share of storage leaves), with rain on the
    channels, evaporation, a groundwater gain on one and a loss on another, a share taken, a diversion and irrigation;
    storage above bankfull (300 m3) goes to the floodplain. Returns each day's reported terms. ``leak``: (day,
    channel, m3) added to that channel's storage and not reported."""
    rng = np.random.default_rng(seed)
    held = sw.store[CH.STORAGE[0][1]] + sw.store[CH.STORAGE[1][1]]
    days_out = []
    for d in range(days):
        land = rng.uniform(0, 500, 3)
        r = np.zeros(3) if rain is None else np.asarray(rain[d], float)
        inflow = np.zeros(3)
        outflow = np.zeros(3)
        evap = np.zeros(3)
        taken = np.zeros(3)
        loss = np.zeros(3)
        div = np.zeros(3)
        irr = np.zeros(3)
        new = np.zeros(3)
        gain = np.array([40.0, 0.0, 0.0])          # a groundwater gain into cha01, in its inflow
        for i in range(3):
            inflow[i] = land[i] + gain[i] + (outflow[i - 1] if i else 0.0)
            irr[i] = min(5.0, held[i]) if i == 2 else 0.0                 # taken from storage
            s = held[i] - irr[i] + inflow[i] + r[i]
            out = 0.6 * s
            s -= out
            evap[i] = min(2.0, s)
            s -= evap[i]
            div[i] = 0.1 * out if i == 1 else 0.0                       # a place of use on cha02
            out -= div[i]
            loss[i] = min(30.0, out) if i == 1 else 0.0                  # a set groundwater loss on cha02
            taken[i] = 0.05 * (out - loss[i]) if i == 2 else 0.0         # a set share of cha03's outflow
            outflow[i] = out - loss[i] - taken[i]
            new[i] = s
        if leak is not None and leak[0] == d:
            new[NAMES.index(leak[1])] += leak[2]
        held = new
        channel, flood = np.minimum(new, 300.0), np.maximum(new - 300.0, 0.0)
        terms = dict(inflow=inflow, rain=r, outflow=outflow, evaporation=evap, diversion=div, outflow_taken=taken,
                     irrigation=irr, groundwater_exchange=gain - loss)
        days_out.append((terms, channel, flood))
    return days_out


def run(days, mode="stop", start=(50.0, 0.0, 400.0), **kw):
    """The books over the days ``routed`` makes, through a ledger: (books, ledger)."""
    start = np.asarray(start, float)
    sw = StandInSwat(np.minimum(start, 300.0), np.maximum(start - 300.0, 0.0))
    L = Ledger()
    books = CH.ChannelWater(sw, mode)
    for d, (terms, channel, flood) in enumerate(routed(sw, days, **kw)):
        sw.report(channel, flood, **terms)
        books.day(L, f"2002-08-{20 + d:02d}")
        L.close_day()
    return books, L


# -- a clean network ---------------------------------------------------------------------------------------------------

def test_a_clean_network_closes_every_day_and_books_the_network():
    rain = [[0, 0, 0], [3, 8, 12], [60, 90, 150], [0, 0, 0], [0, 0, 0]]
    books, L = run(5, rain=rain)
    t = L.table()
    assert books.days == 5
    assert np.all(t["channels:water:channels_off"] == 0)
    assert np.all(np.abs(t["channels:water:closure_share"]) < 1e-6)
    np.testing.assert_allclose(t["channels:water:rain"], [0, 23, 300, 0, 0], rtol=1e-6)
    # the network's day closes from its own terms
    ins = t["channels:water:inflow"] + t["channels:water:rain"]
    outs = sum(t[f"channels:water:{k}"] for k in CH.TERMS if k not in ("inflow", "rain"))
    np.testing.assert_allclose(outs + t["channels:water:storage_gain"] - ins, t["channels:water:made"], atol=1e-6)
    assert np.all(np.abs(t["channels:water:made"]) < 1e-2)


def test_the_floodplain_is_storage():
    """cha03 starts over bankfull: the water above it sits on the floodplain, and the day closes with it."""
    books, L = run(3, start=(50.0, 0.0, 900.0))
    t = L.table()
    assert t["channels:water:storage"][0] > 0
    assert np.all(t["channels:water:channels_off"] == 0)


def test_a_groundwater_gain_is_in_the_inflow_and_a_loss_is_an_out_term():
    books, L = run(3)
    t = L.table()
    np.testing.assert_allclose(t["channels:water:groundwater_loss"], 30.0, rtol=1e-6)   # cha02's, not cha01's gain
    assert np.all(t["channels:water:channels_off"] == 0)


def test_the_run_file_and_summary(tmp_path):
    books, _ = run(4, rain=[[0, 0, 0], [5, 5, 5], [0, 0, 0], [0, 0, 0]])
    books.write(tmp_path / CH.FILE)
    import csv
    rows = list(csv.DictReader(open(tmp_path / CH.FILE)))
    assert [r["channel"] for r in rows] == NAMES
    assert all(int(r["days"]) == 4 and int(r["days_off"]) == 0 for r in rows)
    np.testing.assert_allclose([float(r["rain"]) for r in rows], [5, 5, 5], rtol=1e-6)
    s = books.summary()
    assert s["mode"] == "stop" and s["channels"] == 3 and s["channel_days_off"] == 0


# -- leaks -------------------------------------------------------------------------------------------------------------

def test_rain_the_inflow_leaves_out_is_caught():
    """The Rappahannock case (Dec 6, 2026): SWAT+ adds rain on the channel after the inflow it reports. Reported
    without its rain, a dry reach's first wet day shows its storage rising from nothing."""
    rain = [[0, 0, 0], [0, 0, 0], [0, 900, 0]]
    sw = StandInSwat([50.0, 0.0, 300.0], [0, 0, 100.0])
    L = Ledger()
    books = CH.ChannelWater(sw)
    days = routed(sw, 3, rain=rain)
    for d, (terms, channel, flood) in enumerate(days):
        if d == 2:
            terms = {**terms, "rain": np.zeros(3)}   # the rain went into the water but isn't reported
        sw.report(channel, flood, **terms)
        if d < 2:
            books.day(L, f"2002-08-{26 + d}")
            L.close_day()
        else:
            with pytest.raises(CH.ChannelWaterError) as e:
                books.day(L, "2002-08-28")
    msg = str(e.value)
    assert "2002-08-28" in msg and "day 2" in msg
    assert "cha02 made 900 m3" in msg
    assert "1 of 3 channels" in msg
    assert L.today("channels:water:channels_off") == 1.0       # booked before it stopped
    assert L.today("channels:water:made") == pytest.approx(900.0, rel=1e-5)


def test_water_made_in_a_reach_is_caught_with_its_amount():
    with pytest.raises(CH.ChannelWaterError, match=r"cha03 made 44,900 m3"):
        run(4, leak=(2, "cha03", 44_900.0))


def test_water_lost_in_a_reach_is_caught():
    with pytest.raises(CH.ChannelWaterError, match=r"cha01 made -120 m3"):
        run(3, leak=(1, "cha01", -120.0))


def test_an_unreported_withdrawal_is_caught():
    """A diversion SWAT+ took but swatplus-bmi doesn't report: the water leaves and nothing says where."""
    sw = StandInSwat([50.0, 0.0, 300.0])
    books = CH.ChannelWater(sw)
    terms, channel, flood = routed(sw, 1)[0]
    sw.report(channel, flood, **{**terms, "diversion": np.zeros(3)})
    with pytest.raises(CH.ChannelWaterError, match=r"cha02 made -"):
        books.day(Ledger(), "2002-08-20")


def test_warn_books_and_goes_on():
    with pytest.warns(CH.ChannelWaterWarning, match=r"cha03 made 500 m3"):
        books, L = run(4, mode="warn", leak=(1, "cha03", 500.0))
    t = L.table()
    assert list(t["channels:water:channels_off"]) == [0, 1, 0, 0]
    assert t["channels:water:worst_made"][1] == pytest.approx(500.0, rel=1e-5)
    s = books.summary()
    assert s["channel_days_off"] == 1
    assert s["worst"] == {"channel": "cha03", "date": "2002-08-21", "made_m3": pytest.approx(500.0, rel=1e-5)}


def test_a_day_that_isnt_a_number_is_refused():
    sw = StandInSwat([50.0, 0.0, 300.0])
    books = CH.ChannelWater(sw)
    terms, channel, flood = routed(sw, 1)[0]
    sw.report(channel, flood, **{**terms, "inflow": np.array([np.nan, 1.0, 1.0])})
    with pytest.raises(CH.ChannelWaterError, match="cha01 report a day that isn't a number"):
        books.day(Ledger(), "2002-08-20")


# -- the tolerance -----------------------------------------------------------------------------------------------------

def test_four_byte_rounding_passes_and_a_real_gap_does_not():
    """SWAT+ rounds each routing substep in 4-byte reals: the Rappahannock's first days left 1.47e-5 and -1.98e-5 of
    a channel's gross (cha0169, 0.26 m3 of 17,681; cha0237, of 158), which pass; a leak of 5e-4 of the gross doesn't,
    nor the channels' doubled rain (4% of a main stem's storm day)."""
    assert CH.RTOL == 2048 * CH.U32 == pytest.approx(1.2207e-4, rel=1e-4)
    sw = StandInSwat([1e6, 1e6, 1e6])
    books = CH.ChannelWater(sw)
    big = np.full(3, 3e7)                       # gross ~ 6.2e7 a channel: made 3e7 x e is a share of ~ e / 2
    sw.report([1e6, 1e6, 1e6], inflow=big, outflow=big * (1 + np.array([2.94e-5, -3.96e-5, 3e-7])))
    books.day(Ledger(), "2002-08-20")
    sw.report([1e6, 1e6, 1e6], inflow=big, outflow=big * (1 + np.array([0.0, 1e-3, 0.08])))
    with pytest.raises(CH.ChannelWaterError) as e:
        books.day(Ledger(), "2002-08-21")
    assert "2 of 3 channels off" in str(e.value)
    assert re.search(r"cha02 made 30,00\d m3 \(0\.000484 of its gross [\d,]+, 8,1\d\d float32 roundoffs\)", str(e.value))
    assert "tolerance 0.000122 of a channel's gross (2,048 float32 roundoffs" in str(e.value)


def test_a_small_residual_reads_as_itself():
    sw = StandInSwat([0.0, 0.0, 0.0])
    books = CH.ChannelWater(sw, rtol=0.0)
    sw.report([0.26, 0.0, 0.0])
    with pytest.raises(CH.ChannelWaterError, match=r"cha01 made 0\.26 m3"):
        books.day(Ledger(), "2002-08-20")


def test_the_tolerance_is_stated_and_used():
    sw = StandInSwat([0.0, 0.0, 0.0])
    books = CH.ChannelWater(sw, atol=10.0, rtol=0.0)
    sw.report([5.0, 5.0, 5.0])                     # 5 m3 from nowhere, under 10
    books.day(Ledger(), "2002-08-20")
    sw.report([16.0, 5.0, 5.0])                    # 11 more in cha01
    with pytest.raises(CH.ChannelWaterError, match=r"tolerance 0 of a channel's gross \(0 float32 roundoffs; .*\) \+ 10 m3"):
        books.day(Ledger(), "2002-08-21")


# -- start-up and restarts ---------------------------------------------------------------------------------------------

def test_a_swatplus_bmi_without_a_term_is_named():
    gone = [CH.VAR + "transmission_loss_volume_flow_rate", "channel_floodplain_water__volume"]
    sw = StandInSwat([0, 0, 0], leave_out=gone)
    assert CH.missing(sw) == gone
    with pytest.raises(ValueError, match="offers no channel_water__transmission_loss_volume_flow_rate, "
                                         "channel_floodplain_water__volume"):
        CH.ChannelWater(sw)


def test_what_it_reads():
    """Rain and evaporation from SWAT+'s daily channel record (m3); the rest from swatplus-bmi's channel_water
    variables; three of them asked for (docs/requests.md, swatplus-bmi request 10)."""
    assert CH.variables() == [
        "channel_entrance_water_x-section__volume_flow_rate", "channel_sd:precip",
        "channel_exit_water_x-section__volume_flow_rate",
        "channel_sd:evap", "channel_water__transmission_loss_volume_flow_rate",
        "channel_water__outflow_taken_volume_flow_rate", "channel_water__diversion_volume_flow_rate",
        "channel_water__irrigation_withdrawal_volume_flow_rate", "channel_water__volume",
        "channel_floodplain_water__volume", "channel_water__groundwater_exchange_volume_flow_rate"]


def test_off_and_unknown_modes_keep_no_books():
    sw = StandInSwat([0, 0, 0])
    for mode in ("off", "loud"):
        with pytest.raises(ValueError, match="channel_water"):
            CH.ChannelWater(sw, mode)


def test_a_restart_carries_the_totals_and_starts_from_swat_storage():
    whole, _ = run(4, rain=[[0, 0, 0], [5, 5, 5], [0, 0, 0], [9, 0, 0]])
    days = None
    start = np.array([50.0, 0.0, 400.0])
    sw = StandInSwat(np.minimum(start, 300.0), np.maximum(start - 300.0, 0.0))
    days = routed(sw, 4, rain=[[0, 0, 0], [5, 5, 5], [0, 0, 0], [9, 0, 0]])
    first = CH.ChannelWater(sw)
    L = Ledger()
    for d in range(2):
        sw.report(days[d][1], days[d][2], **days[d][0])
        first.day(L, f"2002-08-{20 + d}")
        L.close_day()
    saved = first.state()
    again = CH.ChannelWater(sw, saved=saved)        # SWAT+ restored: its storage is the second day's end
    for d in range(2, 4):
        sw.report(days[d][1], days[d][2], **days[d][0])
        again.day(L, f"2002-08-{20 + d}")
        L.close_day()
    for k in whole.total:
        np.testing.assert_array_equal(again.total[k], whole.total[k])
    assert again.days == 4


# -- the config --------------------------------------------------------------------------------------------------------

def test_the_config_is_on_by_default_and_checked(tmp_path):
    from basinledger.config import _checks
    assert _checks(tmp_path, {}) == {"channel_water": "stop", "channel_water_rtol": CH.RTOL,
                                     "channel_water_atol": 1e-3}
    assert _checks(tmp_path, {"channel_water": "warn", "channel_water_rtol": 1e-4})["channel_water_rtol"] == 1e-4
    for bad in ({"channel_water": "quiet"}, {"channel_water_rtol": -1}, {"channel_water_atol": True},
                {"channels": "stop"}):
        with pytest.raises(ValueError, match=r"\[checks\]"):
            _checks(tmp_path, bad)


def test_warnings_are_their_own_kind():
    assert issubclass(CH.ChannelWaterError, AssertionError)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        sw = StandInSwat([0, 0, 0])
        CH.ChannelWater(sw).day(Ledger(), "2002-08-20")   # a still network: nothing to say


# -- on a real run -----------------------------------------------------------------------------------------------------

def _run_synthetic(name, days=60, **changes):
    from basinledger.driver import Basin
    from conftest import synthetic_config
    cfg = synthetic_config(**changes)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        b = Basin(cfg, run=name, days=days)
        b.run()
    out = b.write_outputs()
    table, books, gone = b.ledger.table(), b.channel_water, CH.missing(b.sw)
    b.finalize()
    return table, books, out, [str(w.message) for w in caught
                                                  if w.category is CH.ChannelWaterWarning], gone


@pytest.mark.slow
def test_a_coupled_run_keeps_the_books_or_says_why(swatplus):
    """The synthetic example, two months coupled: with a swatplus-bmi that reports a channel's whole day, every
    channel closes every day; with one that doesn't, the start-up says what it lacks."""
    import json
    table, books, out, said, gone = _run_synthetic("channel_books")
    if gone:
        assert books is None
        assert any("[checks] channel_water" in s and gone[0] in s for s in said), said
        assert "channel_water" not in json.loads((out / "summary.json").read_text())
        pytest.skip(f"swatplus-bmi doesn't report a channel's whole day yet (no {', '.join(gone)}); "
                    "the start-up said so")
    assert books is not None and books.days == 60
    assert np.all(table["channels:water:channels_off"] == 0)
    assert np.nanmax(np.abs(table["channels:water:worst_share"])) < CH.RTOL
    assert (out / CH.FILE).exists()


@pytest.mark.slow
def test_off_is_said(swatplus):
    table, books, out, said, _ = _run_synthetic("channel_books_off", days=3, channel_water="off")
    assert books is None
    assert any('channel_water = "off"' in s for s in said)
    assert not any(k.startswith("channels:water:") for k in table)

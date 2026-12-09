"""Soil held above freezing under snow (``[soil_hold]``, coupling/soilhold.py; docs/design.md, Soil held above
freezing under snow):
- the config's section, checked on read;
- the hold, on a stand-in for swatplus-bmi: only the layers under snow at or below the hold temperature are set
  (one held yesterday, read back as a 4-byte real, among them), and the temperatures aren't read on a day without
  snow over the threshold;
- on SWAT+, the synthetic example through its first snowy winter (snow over 10 mm from day 362, Dec 29, 2010):
  - off, nothing is held and the ledger has no hold;
  - with a threshold no snow reaches, the temperatures are never read and the run is off's to the bit;
  - on, the held layers end the day at the hold temperature, the others at SWAT+'s own, and a held layer stays held
    while the snow lasts."""

from __future__ import annotations

import json
import warnings
from collections import Counter

import numpy as np
import pytest
from conftest import ROOT, RUNS, SYNTHETIC

from basinledger import config as C
from basinledger.coupling import soilhold as SH
from basinledger.coupling.soilhold import Settings
from basinledger.driver import Basin


def _load(tmp_path, section: str):
    (tmp_path / "basin.toml").write_text(SYNTHETIC.read_text() + "\n" + section)
    return C.load(tmp_path / "basin.toml")


def test_off_without_the_section():
    assert C.load(SYNTHETIC).soil_hold is None


def test_the_section_is_read_with_its_defaults(tmp_path):
    assert _load(tmp_path, "[soil_hold]\n").soil_hold == Settings(temperature_c=0.1, snow_m=0.010)
    assert _load(tmp_path, "[soil_hold]\ntemperature_c = 0.5\nsnow_m = 0\n").soil_hold == Settings(0.5, 0.0)


@pytest.mark.parametrize("section, match", [
    ("[soil_hold]\ntemperature_c = 0\n", "temperature_c is above 0"),
    ("[soil_hold]\ntemperature_c = -1.0\n", "temperature_c is above 0"),
    ("[soil_hold]\nsnow_m = -0.001\n", "snow_m is 0 or more"),
    ("[soil_hold]\nsnow_m = \"10 mm\"\n", "snow_m is a number"),
    ("[soil_hold]\ntemperature_c = true\n", "temperature_c is a number"),
    ("[soil_hold]\nswe_mm = 10\n", "unknown settings"),
])
def test_a_bad_section_is_refused(tmp_path, section, match):
    with pytest.raises(ValueError, match=match):
        _load(tmp_path, section)


def test_a_section_that_is_not_a_table_is_refused():
    with pytest.raises(ValueError, match="is a table"):
        SH.settings("basin.toml", 0.1)


# ---------- on a stand-in: two HRUs, three layers each ----------

class _Stub:
    """swatplus-bmi's soil temperature and snow, for two HRUs of three layers ('a:1'.. and 'b:1'..)."""

    def __init__(self, snow, t):
        self.values = {SH.SNOW: np.asarray(snow, float), SH.TEMPERATURE: np.asarray(t, float)}
        self.reads, self.set = Counter(), []

    def get_output_var_names(self):
        return (SH.TEMPERATURE, SH.SNOW)

    def get_input_var_names(self):
        return (SH.TEMPERATURE,)

    def get_var_grid(self, var):
        return 1 if var == SH.TEMPERATURE else 0

    def get_grid_object_names(self, grid):
        return ["a:1", "a:2", "a:3", "b:1", "b:2", "b:3"] if grid == 1 else ["a", "b"]

    def get_var_type(self, var):
        return "float64"

    def get_value(self, var, dest):
        self.reads[var] += 1
        dest[:] = self.values[var]
        return dest

    def set_value_at_indices(self, var, inds, src):
        self.set.append((var, list(inds), list(src)))


def test_only_the_cold_layers_under_snow_are_held():
    # HRU a under 20 mm of snow, b under 5 mm; a's layer 3 is warm, just above the hold temperature as stored
    m = _Stub([0.020, 0.005], [-3.0, 0.0, 0.1001, -4.0, -1.0, 0.5])
    h = SH.SoilHold(m, Settings())
    assert h.before_swat() == 2 and h.snowy == 1
    assert m.set == [(SH.TEMPERATURE, [0, 1], [0.1, 0.1])]


def test_a_layer_held_yesterday_is_held_again():
    """Set to 0.1, SWAT+ gives it back as a 4-byte real, 0.10000000149: above 0.1, and still held."""
    m = _Stub([0.020, 0.0], [float(np.float32(0.1)), 0.5, 1.0, -4.0, -1.0, 0.5])
    assert float(np.float32(0.1)) > 0.1
    assert SH.SoilHold(m, Settings()).before_swat() == 1
    assert m.set == [(SH.TEMPERATURE, [0], [0.1])]


def test_every_cold_layer_of_a_snowy_hru_is_held_at_the_temperature_given():
    m = _Stub([0.020, 0.030], [-3.0, 0.0, 2.0, -4.0, -1.0, 1.0])
    assert SH.SoilHold(m, Settings(temperature_c=1.0)).before_swat() == 5
    assert m.set == [(SH.TEMPERATURE, [0, 1, 3, 4, 5], [1.0] * 5)]


def test_without_snow_over_the_threshold_the_temperatures_are_not_read():
    m = _Stub([0.010, 0.0], [-3.0, -2.0, -1.0, -4.0, -1.0, -0.5])  # 10 mm is the threshold, not over it
    h = SH.SoilHold(m, Settings())
    assert h.before_swat() == 0 and h.snowy == 0
    assert m.reads == Counter({SH.SNOW: 1}) and m.set == []


def test_snow_and_no_cold_layer_reads_and_sets_nothing():
    m = _Stub([0.020, 0.020], [0.2] * 6)
    assert SH.SoilHold(m, Settings()).before_swat() == 0
    assert m.reads[SH.TEMPERATURE] == 1 and m.set == []


def test_a_swatplus_bmi_without_a_settable_temperature_is_refused():
    m = _Stub([0.0, 0.0], [0.0] * 6)
    m.get_input_var_names = lambda: ()
    with pytest.raises(ValueError, match="needs swatplus-bmi's soil temperature"):
        SH.SoilHold(m, Settings())


# ---------- on SWAT+: the synthetic example's first snowy winter ----------

DAYS = 370
FIRST = 362  # the first day with snow over 10 mm (Dec 29, 2010), and soil layers below 0.1 C


class _Spy:
    """swatplus-bmi as the hold sees it, counting the values read and keeping the sets."""

    def __init__(self, m):
        self._m, self.reads, self.sets = m, Counter(), []

    def get_value(self, var, dest):
        self.reads[var] += 1
        return self._m.get_value(var, dest)

    def set_value_at_indices(self, var, inds, src):
        self.sets.append((int(self._m.get_current_time()), var, list(inds), list(src)))
        return self._m.set_value_at_indices(var, inds, src)

    def __getattr__(self, name):
        return getattr(self._m, name)


def _run(name, soil_hold=None, days=DAYS):
    """The synthetic example for ``days``: its ledger, summary, the hold's spy (None off), and each day's soil layer
    temperatures at the day's end (from day FIRST - 1)."""
    cfg = C.load(ROOT / "examples" / "synthetic" / "basin.toml")
    cfg.run_folder = RUNS
    cfg.soil_hold = soil_hold
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        b = Basin(cfg, run=name, days=days)
    try:
        spy = None
        if soil_hold is not None:
            spy = b.soil_hold._m = _Spy(b.soil_hold._m)
        else:
            assert getattr(b, "soil_hold", None) is None
        n = b.swat.get_grid_size(b.swat.get_var_grid(SH.TEMPERATURE))
        temps = {}
        for d in range(days):
            b.step()
            if d >= FIRST - 1:
                temps[d] = b.swat.get_value(SH.TEMPERATURE, np.empty(n)).copy()
        out = b.write_outputs()
        return b.ledger.table(), json.loads((out / "summary.json").read_text()), spy, temps
    finally:
        b.finalize()


def _same(a: dict, b: dict) -> bool:
    return a.keys() == b.keys() and all(np.asarray(a[k]).tobytes() == np.asarray(b[k]).tobytes() for k in a)


@pytest.fixture(scope="module")
def off(swatplus):
    return _run("hold-off")


def test_off_nothing_is_held_and_the_ledger_has_no_hold(off):
    ledger, summary, _, _ = off
    assert not any(k.startswith("soil_hold:") for k in ledger) and "soil_hold" not in summary


def test_with_no_snow_over_the_threshold_nothing_is_read_or_set_and_the_run_is_offs(off):
    ledger, summary, spy, temps = _run("hold-none", Settings(snow_m=1.0))
    assert spy.reads == Counter({SH.SNOW: DAYS}) and spy.sets == []
    assert summary["soil_hold"] == {"temperature_c": 0.1, "snow_m": 1.0, "held_layer_days": 0.0, "days_held": 0,
                                    "days_read": 0}
    hold = {k: ledger.pop(k) for k in ("soil_hold:held_layers", "soil_hold:snowy_hrus")}
    assert all(not np.any(v) for v in hold.values())
    assert _same(ledger, off[0])
    assert all(np.array_equal(temps[d], off[3][d]) for d in temps)


def test_on_the_cold_layers_under_snow_are_held_and_only_those(off):
    ledger, summary, spy, temps = _run("hold-on", Settings())
    held, snowy = ledger["soil_hold:held_layers"], ledger["soil_hold:snowy_hrus"]
    assert list(np.flatnonzero(snowy)) == list(range(FIRST, DAYS))           # snow over 10 mm from day 362
    assert spy.reads[SH.TEMPERATURE] == DAYS - FIRST                            # read on the snowy days only
    assert [s[0] for s in spy.sets] == list(range(FIRST, DAYS))                 # a set each snowy day
    for day, var, inds, values in spy.sets:
        assert var == SH.TEMPERATURE and values == [0.1] * len(inds)
        assert inds == list(np.flatnonzero(temps[day - 1] <= np.float32(0.1)))  # yesterday's cold or held layers
        assert held[day] == len(inds) and inds
        # SWAT+ ends the day with the value set on the held layers
        assert np.all(temps[day][inds] == np.float32(0.1))
    # a layer held stays held while the snow lasts: SWAT+ never gets a day to freeze it again
    for (day, _, inds, _), (_, _, after, _) in zip(spy.sets, spy.sets[1:]):
        assert set(inds) <= set(after)
    # the first held day: the layers not held end at SWAT+'s own, as off
    first = spy.sets[0][2]
    others = np.setdiff1d(np.arange(len(temps[FIRST])), first)
    assert len(others) and np.array_equal(temps[FIRST][others], off[3][FIRST][others])
    assert not np.array_equal(temps[FIRST][first], off[3][FIRST][first])
    # every account the same as off's before the first held day
    assert all(np.asarray(off[0][k])[:FIRST].tobytes() == np.asarray(v)[:FIRST].tobytes()
               for k, v in ledger.items() if not k.startswith("soil_hold:"))
    assert summary["soil_hold"] == {"temperature_c": 0.1, "snow_m": 0.01, "held_layer_days": float(held.sum()),
                                    "days_held": DAYS - FIRST, "days_read": DAYS - FIRST}

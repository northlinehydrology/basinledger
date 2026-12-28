"""A model from its C++ wrapper (cppbmi.py):
- ``CppBmi`` over a small C++ model compiled here (cpp/bucket.cxx): every type, the numbers in and out, lengths checked
  before C++ gets a pointer, each kind of C++ exception, objects' names, branches and saved states;
- what SWAT+'s C++ wrapper doesn't do, or an older library hasn't got, refused before anything runs;
- on SWAT+: the synthetic examples with SWAT+ from C++ and from Python, the same to the bit; an error of one part in ten
  million in one value set, noticed; the exchange on its own day (``timing = "same_day"``), whose probe is a branch; and
  a restart from a state either wrapper saved, the unbroken run's to the bit.

The last need swatplus-bmi's C++ library: ``BASINLEDGER_CPP_SWATPLUS`` names it (libswatplusbmi, built from the
swatplus-bmi whose SWAT+ is installed; .github/workflows/test.yml has the steps)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from conftest import ROOT, synthetic_config

from basinledger import cppbmi as X

CXX = os.environ.get("CXX", "c++")
pytestmark = pytest.mark.skipif(sys.platform == "win32" or shutil.which(CXX) is None,
                                reason="needs a C++ compiler, on macOS or Linux")


def _compile(to: Path, *flags) -> Path:
    subprocess.run([CXX, "-std=c++17", "-shared", "-fPIC", f"-I{X.HERE}", *flags,
                    str(Path(__file__).parent / "cpp" / "bucket.cxx"), "-o", str(to)], check=True)
    return to


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    return _compile(tmp_path_factory.mktemp("cpp") / "libbucket.so")


@pytest.fixture
def bucket(library):
    m = X.CppBmi(library)
    m.initialize("any")
    return m


# ---------- the adapter ----------

def test_it_says_what_the_model_says(bucket):
    assert bucket.get_component_name() == "bucket"
    assert (bucket.get_input_item_count(), bucket.get_output_item_count()) == (1, 3)
    assert bucket.get_input_var_names() == ("rain",) and bucket.get_output_var_names() == ("water", "rain", "days")
    assert [bucket.get_var_type(v) for v in ("water", "rain", "days")] == ["float64", "float32", "int32"]
    assert (bucket.get_var_units("rain"), bucket.get_var_location("rain")) == ("m", "node")
    assert (bucket.get_var_itemsize("rain"), bucket.get_var_nbytes("rain")) == (4, 12)
    assert (bucket.get_start_time(), bucket.get_end_time(), bucket.get_time_step()) == (0.0, 10.0, 1.0)
    assert bucket.get_time_units().startswith("days since 2010-01-01")
    assert (bucket.get_grid_type(0), bucket.get_grid_rank(0), bucket.get_grid_size(0)) == ("points", 2, 3)
    assert bucket.get_grid_x(0, np.empty(3)).tolist() == [0.0, 10.5, 21.0]


@pytest.mark.parametrize("dtype", [np.float64, np.float32])
def test_values_go_in_and_come_out_in_any_type(bucket, dtype):
    """Basin Ledger reads and sets in 4-byte reals whatever the model holds."""
    bucket.set_value("rain", np.array([1, 0, 0.5], dtype))
    bucket.update()
    out = np.empty(3, dtype)
    assert bucket.get_value("water", out) is out and out.tolist() == [5.0, 2.0, 1.5]
    bucket.set_value_at_indices("rain", np.array([1], np.int64), np.array([3], dtype))
    assert bucket.get_value("rain", out).tolist() == [1.0, 3.0, 0.5]
    assert bucket.get_value_at_indices("rain", np.empty(2, dtype), np.array([2, 1])).tolist() == [0.5, 3.0]
    assert bucket.get_value_at_indices("rain", np.empty(1, dtype), np.array([-1])).tolist() == [0.5]
    bucket.update_until(4)
    assert bucket.get_current_time() == 4.0 and bucket.get_value("days", np.empty(1, np.int32)).tolist() == [4]


def test_slices_and_other_strides_are_taken(bucket):
    """A strided array isn't the memory C++ would read."""
    bucket.set_value("rain", np.arange(6.0)[::2])
    into = np.zeros(6)
    bucket.get_value("rain", into[::2])
    assert into.tolist() == [0, 0, 2, 0, 4, 0]


def test_a_wrong_length_never_reaches_cpp(bucket):
    with pytest.raises(ValueError, match="2 values for 3 objects"):
        bucket.set_value("rain", np.zeros(2))
    with pytest.raises(ValueError, match="2 indices and 1 values"):
        bucket.set_value_at_indices("rain", np.array([0, 1]), np.zeros(1))
    with pytest.raises(ValueError):
        bucket.get_value("rain", np.zeros(2))
    with pytest.raises(IndexError):
        bucket.get_value_at_indices("rain", np.zeros(1), np.array([3]))


def test_cpp_exceptions_are_raised_with_their_messages(library, bucket):
    with pytest.raises(RuntimeError, match="can't start from bad"):
        X.CppBmi(library).initialize("bad")
    with pytest.raises(ValueError, match="no variable snow"):
        bucket.get_var_grid("snow")
    with pytest.raises(IndexError, match="rain has no object 7"):
        bucket.set_value_at_indices("rain", np.array([7]), np.zeros(1))
    with pytest.raises(NotImplementedError, match="not for points"):
        bucket.get_grid_shape(0, np.empty(2, np.int32))
    bucket.update()
    assert bucket.get_current_time() == 1.0            # and it goes on


def test_two_models_from_one_library_are_apart(library, bucket):
    other = X.CppBmi(library)
    other.initialize("any")
    bucket.update_until(3)
    assert (bucket.get_current_time(), other.get_current_time()) == (3.0, 0.0)


def test_objects_by_name(bucket, tmp_path):
    assert bucket.get_grid_object_names(0) == ["a", "b", "c"] and bucket.get_object_index("rain", "c") == 2
    with pytest.raises(IndexError):
        bucket.get_grid_object_names(5)
    m = X.CppBmi(_compile(tmp_path / "libnameless.so", "-DNO_NAMES"))
    m.initialize("any")
    with pytest.raises(NotImplementedError, match="bmi_model_object_names"):
        m.get_grid_object_names(0)
    with pytest.raises(NotImplementedError, match="bmi_model_branch"):
        m.branch("anywhere")
    assert [bucket.get_grid_name(g) for g in (0, 1)] == ["bucket", "clock"]
    with pytest.raises(IndexError):
        bucket.get_grid_name(5)


def test_a_branch_and_a_saved_state_go_on_alone(library, bucket, tmp_path):
    def water(m):
        return m.get_value("water", np.empty(3)).tolist()
    bucket.update()
    b = bucket.branch(tmp_path / "b")
    assert bucket.save_state(tmp_path / "state") == tmp_path / "state"
    bucket.set_value("rain", np.ones(3))
    bucket.update()
    assert (water(bucket), water(b)) == ([3.0, 2.0, 1.5], [4.0, 2.0, 1.0])
    del bucket                                          # the branch is a model of its own
    b.update()
    m = X.CppBmi(library)
    m.initialize("any")
    m.load_state(tmp_path / "state")
    assert (m.get_current_time(), water(m)) == (1.0, [4.0, 2.0, 1.0])
    m.update()
    assert water(m) == water(b) == [2.0, 1.0, 0.5]
    with pytest.raises(ValueError, match="taken already exists"):
        m.branch("taken")
    with pytest.raises(ValueError, match="can't load .*nothing"):
        m.load_state(tmp_path / "nothing")
    with pytest.raises(NotImplementedError, match="parameters='own'"):
        m.load_state(tmp_path / "state", parameters="own")


def test_a_library_that_isnt_one_is_refused(tmp_path):
    with pytest.raises(FileNotFoundError, match="no C\\+\\+ library"):
        X.CppBmi(tmp_path / "nothing.so")
    with pytest.raises(ValueError, match="bmi_model_create"):
        X.CppBmi(X.bridge())


def test_the_bridge_is_compiled_once(monkeypatch, tmp_path):
    monkeypatch.setenv("BASINLEDGER_CACHE", str(tmp_path))
    a = X.bridge()
    born = a.stat().st_mtime_ns
    assert a.is_relative_to(tmp_path) and X.bridge() == a and a.stat().st_mtime_ns == born
    monkeypatch.setenv("CXX", "no-such-compiler")
    with pytest.raises(FileNotFoundError, match="no-such-compiler"):
        X.bridge()


# ---------- what is refused, and the files compared ----------

def _refused(cfg, says, **restart):
    from basinledger.driver import Basin
    assert X.refusals(cfg, *restart.values()) and all(says in x for x in X.refusals(cfg, *restart.values()))
    with pytest.raises(NotImplementedError, match=says):
        Basin(cfg, run="cpp-refused", days=1, **restart)


def test_what_the_cpp_wrapper_lacks_is_refused(library, tmp_path):
    cfg = synthetic_config(cpp_libraries={"swatplus": library}, weather={"rain": Path("rain.csv")})
    _refused(cfg, "weather as series")
    _refused(synthetic_config(cpp_libraries={"swatplus": library}), "a warm start", restart=tmp_path,
             restart_parameters="own")


def test_what_an_older_library_lacks_is_refused(library, tmp_path):
    older = _compile(tmp_path / "libolder.so", "-DNO_NAMES")
    same_day = {"exchange": {"timing": "same_day"}}
    _refused(synthetic_config(cpp_libraries={"swatplus": older}, **same_day), "swatplus-bmi's has it from 0.30.0")
    _refused(synthetic_config(cpp_libraries={"swatplus": older}), "has no bmi_model_load_state", restart=tmp_path,
             restart_parameters="saved")
    for cfg in (synthetic_config(cpp_libraries={"swatplus": older}),                    # an ordinary run isn't
                synthetic_config(cpp_libraries={"swatplus": library}, **same_day),
                synthetic_config(weather={"rain": Path("rain.csv")}, **same_day)):      # with SWAT+ from Python
        assert X.refusals(cfg) == []
    assert X.refusals(synthetic_config(cpp_libraries={"swatplus": library}), tmp_path, "saved") == []


def test_files_are_compared_but_for_the_time_of_day(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for d, clock in ((a, " 9:05:07"), (b, "10:15:27")):
        d.mkdir()
        (d / "simulation.out").write_text(f" Date of Sim  12/27/2026 Time {clock}\n 41 channels\n")
        (d / "flow.txt").write_text("1.25\n")
    assert X._same_files(a, b) == []
    (b / "simulation.out").write_text((b / "simulation.out").read_text().replace("41", "42"))
    (b / "flow.txt").write_text("1.26\n")
    (b / "extra.txt").write_text("")
    assert X._same_files(a, b) == ["in one run only: extra.txt", "differs: flow.txt", "differs: simulation.out"]


# ---------- on SWAT+ ----------

@pytest.fixture(scope="module")
def swat_library(swatplus):
    if not os.environ.get("BASINLEDGER_CPP_SWATPLUS"):
        pytest.skip("swatplus-bmi's C++ library not given: BASINLEDGER_CPP_SWATPLUS")
    return Path(os.environ["BASINLEDGER_CPP_SWATPLUS"])


@pytest.mark.slow
@pytest.mark.parametrize("name", ["basin", "two_way", "campuses", "sfr", "lakes", "nitrate", "surface"])
def test_the_same_run_from_cpp(swat_library, name, tmp_path):
    """Coupled one way and two ways, with water users and their point sources and intakes, the river as SFR, a lake, and
    nitrate and phosphorus, water going into the soil's layers too."""
    res = X.check(ROOT / "examples" / "synthetic" / f"{name}.toml", {"swatplus": swat_library}, days=60, out=tmp_path)
    assert res["identical"], (res["files"], res["swat_files"][:10])
    assert res["days"] == 60 and res["files_compared"] > 100
    assert "executable" in (tmp_path / "cpp" / "swatplus-bmi.toml").read_text()     # C++ ran, on SWAT+ named to it


@pytest.mark.slow
@pytest.mark.parametrize("error, stopped", [(1e-7, False), (1e-3, True)])
def test_an_error_in_the_wrapper_is_found(swat_library, tmp_path, monkeypatch, error, stopped):
    """The exchange set into the channels a little wrong: at one part in 10^7 the two runs differ, though SWAT+'s files,
    printed to four digits or so, don't show it; at one in 1000 the ledger stops the run."""
    whole = X.CppBmi.set_value
    monkeypatch.setattr(X.CppBmi, "set_value", lambda m, name, src: whole(
        m, name, np.asarray(src, float) * (1 + error) if "groundwater_exchange" in name else src))
    res = X.check(ROOT / "examples" / "synthetic" / "two_way.toml", {"swatplus": swat_library}, days=60, out=tmp_path)
    assert not res["identical"] and ("stopped" in res) == stopped
    assert not stopped or "exchange:cha01" in res["stopped"]


@pytest.mark.slow
def test_the_same_runs_leave_nothing_and_both_can_restart(swat_library, tmp_path):
    from basinledger.driver import Basin
    basin = ROOT / "examples" / "synthetic" / "basin.toml"
    res = X.check(basin, {"swatplus": swat_library}, days=3)
    assert res["identical"] and res["folder"] is None
    cfg = synthetic_config()
    cfg.run_folder = tmp_path
    b = Basin(cfg, run="first", days=20)
    try:
        b.run()
        b.save(tmp_path / "state")
    finally:
        b.finalize()
    res = X.check(basin, {"swatplus": swat_library}, days=30, restart=tmp_path / "state")
    assert res["identical"] and res["days"] == 30


def _two_way(folder, run, library, timing, days=120, save_at=None, restart=None):
    """The synthetic two-way example over a deep bed, so it loses and at times owes; the probe's grids by name."""
    from test_same_day import _cfg

    from basinledger.driver import Basin
    cfg = _cfg(timing, bed_thickness=4.0)
    cfg.run_folder, cfg.cpp_libraries = folder, {"swatplus": library} if library else {}
    b = Basin(cfg, run=run, days=days, restart=restart)
    kinds = {}
    try:
        if save_at is not None:
            b.run(save_at)
            b.save(folder / f"{run}-state")
        b.run()
        b.write_outputs()
        if b.same_day is not None:
            kinds = dict(b.same_day._grid_kind)
    finally:
        b.finalize()
    return folder / run, kinds


def _identical(a, b):
    from basinledger.reproduce import compare_outputs
    res = compare_outputs(a, b)
    assert res["bit_identical"], res["files"]
    assert X._same_files(a / "swatplus", b / "swatplus") == []


@pytest.mark.slow
def test_the_exchange_on_its_own_day_from_cpp(swat_library, tmp_path):
    """The probe is a branch of the C++ model. Its land is checked against the run's every day, which takes each grid's
    kind: one not known would be passed over."""
    py, kinds = _two_way(tmp_path, "python", None, "same_day")
    cpp, cpp_kinds = _two_way(tmp_path, "cpp", swat_library, "same_day")
    _identical(py, cpp)
    assert cpp_kinds == kinds and set(kinds.values()) == {"aqu", "cha"}
    assert not (cpp / "swatplus_probe").exists()


@pytest.mark.slow
@pytest.mark.parametrize("timing", ["next_day", "same_day"])
@pytest.mark.parametrize("saver, loader", [("cpp", "cpp"), ("cpp", "python"), ("python", "cpp")])
def test_a_restart_from_cpp_is_the_unbroken_run(swat_library, tmp_path, timing, saver, loader):
    library = {"cpp": swat_library, "python": None}
    whole, _ = _two_way(tmp_path, "whole", None, timing)
    saved, _ = _two_way(tmp_path, "saved", library[saver], timing, save_at=50)
    _identical(whole, saved)                            # saving doesn't change the run it is taken from
    again, _ = _two_way(tmp_path, "again", library[loader], timing, restart=tmp_path / "saved-state")
    _identical(whole, again)

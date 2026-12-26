"""A run as one file (share.py; docs/design/shared-runs.md): what goes in, that the copy gives the original's numbers,
and what ``open`` refuses. The runs here need no SWAT+ program; the slow ones take SWAT+, MODFLOW 6 and
SWMM together."""
import hashlib
import json
import os
import shutil
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

from basinledger import share as S

SYN = Path(__file__).resolve().parents[1] / "examples" / "synthetic"


@pytest.fixture(scope="module")
def shared(tmp_path_factory):
    """The SWMM site with a water user and the study's own rule, exported with its proof."""
    pytest.importorskip("epaswmm_bmi")
    out = tmp_path_factory.mktemp("share") / "site.bl"
    with pytest.MonkeyPatch.context() as m:
        m.setattr(sys, "dont_write_bytecode", False)      # the proof then leaves compiled code in the copy, as it does
        return S.export(SYN / "site_user.toml", out, proof_days=3)      # wherever PYTHONDONTWRITEBYTECODE isn't set


def rewritten(src: Path, dst: Path, change: dict[str, bytes], add: dict[str, bytes] | None = None) -> Path:
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(dst, "w") as b:
        for n in a.namelist():
            b.writestr(n, change.get(n, a.read(n)))
        for n, d in (add or {}).items():
            b.writestr(n, d)
    return dst


def test_the_copy_is_proved_before_it_is_written(shared):
    assert shared["proof"] == {"days": 3, "result": "the copy matched the original to the bit"}
    assert Path(shared["archive"]).is_file()


def test_nothing_in_it_names_the_machine_it_came_from(shared):
    with zipfile.ZipFile(shared["archive"]) as z:
        for n in z.namelist():
            assert str(SYN).encode() not in z.read(n), n
    assert not shared["review"]


def test_opened_elsewhere_it_gives_the_numbers_it_came_with(shared, tmp_path):
    m = S.open_(shared["archive"], tmp_path / "theirs", with_code=True)
    assert m["code_left"] == [] and m["missing"] == [] and m["differs"] == {}
    v = S.verify(tmp_path / "theirs")
    assert v["result"] == "identical" and v["changed"] == []
    config = tmp_path / "theirs" / "run.toml"
    config.write_text(config.read_text() + "\n# mine now\n")
    assert S.verify(tmp_path / "theirs")["changed"] == ["run.toml"]


def test_code_stays_in_the_file_until_asked_for(shared, tmp_path):
    m = S.open_(shared["archive"], tmp_path / "theirs")
    assert m["code_left"] == ["site_rules.py"] and not list((tmp_path / "theirs").rglob("*.py"))
    with pytest.raises(S.ShareError, match="--with-code"):
        S.verify(tmp_path / "theirs")


def test_what_goes_wrong_is_said_plainly(shared, tmp_path):
    """No file, half of one, one byte of one, another kind of file, a folder that wasn't shared, a config that isn't."""
    whole = Path(shared["archive"]).read_bytes()
    bad = {"half": whole[:len(whole) // 2], "text": b"hello", "empty": b"",
           "byte": whole[:len(whole) // 3] + bytes([whole[len(whole) // 3] ^ 0xFF]) + whole[len(whole) // 3 + 1:]}
    for name, data in bad.items():
        (tmp_path / f"{name}.bl").write_bytes(data)
        with pytest.raises(S.ShareError, match="isn't a whole .bl file|is damaged"):
            S.open_(tmp_path / f"{name}.bl", tmp_path / name)
        assert not (tmp_path / name).exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(f"{n}.bl" for n in bad)    # and nothing left behind
    with pytest.raises(S.ShareError, match="there is no file"):
        S.open_(tmp_path / "none.bl", tmp_path / "none")
    with pytest.raises(S.ShareError, match="isn't a shared run's folder"):
        S.verify(tmp_path)
    with pytest.raises(S.ShareError, match="there is no .*none.toml"):
        S.export(tmp_path / "none.toml")
    (tmp_path / "odd.toml").write_text("name = \n")
    with pytest.raises(S.ShareError, match="can't be read as a run"):
        S.export(tmp_path / "odd.toml")


def test_old_files_go_into_a_new_folder(tmp_path):
    """Zip has no dates before 1980, and a file from an image or an archive can say 1970."""
    here = tmp_path / "mine"
    shutil.copytree(SYN, here, ignore=shutil.ignore_patterns("__pycache__"))
    text = (here / "surface.toml").read_text().replace("{swatplus_refdata}/Osu_1hru", "Osu_1hru")
    from basinledger.config import swatplus_refdata
    shutil.copytree(swatplus_refdata() / "Osu_1hru", here / "Osu_1hru")
    (here / "surface.toml").write_text(text)
    for f in here.rglob("*"):
        os.utime(f, (0, 0))
    got = S.export(here / "surface.toml", tmp_path / "new" / "folder" / "old.bl", proof_days=0)
    assert S.open_(got["archive"], tmp_path / "theirs")["checked"] == len(got["files"]) - len(got["code"])


def test_rounding_is_told_from_a_difference(tmp_path):
    """A closure of 4e-10 that moves by 1e-12 is a share of 2e-3 of nothing; a trace concentration that small is real."""
    def table(folder, **cols):
        folder.mkdir()
        for name, text in {"series.csv": "date\n2001-01-01\n",
                           "ledger.csv": f"date,{','.join(cols)}\n2001-01-01,{','.join(cols.values())}\n"}.items():
            (folder / name).write_text(text)
        return folder
    a = table(tmp_path / "a", closure_share="4e-10", gap="7e-13", flow="100", concentration="4e-12", late="")
    b = table(tmp_path / "b", closure_share="4.01e-10", gap="5e-13", flow="100.001", concentration="5e-12",
              late="1e-13")
    got = {g["column"].split(": ")[1]: g for g in S.gaps(a, b)}
    assert {k for k, g in got.items() if g["rounding"]} == {"closure_share", "gap"}
    assert got["flow"]["share"] == pytest.approx(1e-5) and got["concentration"]["share"] == pytest.approx(0.25)
    assert got["late"]["share"] == 1.0                          # a value where the other has none
    assert [g["rounding"] for g in S.gaps(a, b)] == [False, False, False, True, True]


def test_compiled_code_is_code_too(shared, tmp_path):
    """None is made part of the file, and any put there stays in it: Python would load it without its source."""
    with zipfile.ZipFile(shared["archive"]) as z:
        assert not [n for n in z.namelist() if "__pycache__" in n or n.endswith(".pyc")]
        m = json.loads(z.read(S.MANIFEST))
    m["files"].append({"path": "site_rules.pyc", "role": "code", "bytes": 1,
                       "sha256": hashlib.sha256(b"x").hexdigest()})
    other = rewritten(shared["archive"], tmp_path / "other.bl", {S.MANIFEST: json.dumps(m).encode()},
                      {"site_rules.pyc": b"x"})
    got = S.open_(other, tmp_path / "theirs")
    assert sorted(got["code_left"]) == ["site_rules.py", "site_rules.pyc"]
    assert not list((tmp_path / "theirs").rglob("*.py*"))


def test_the_config_keeps_its_comments_and_settings(tmp_path):
    """Only paths change; a folder named by one word is a path where a path is read, and a name where a name is."""
    (tmp_path / "wells").mkdir()
    for f in (SYN / "groundwater.toml", SYN / "user.toml", SYN / "model.py"):
        (tmp_path / f.name).write_text(f.read_text())
    config = tmp_path / "groundwater.toml"
    config.write_text(config.read_text() + '\n[modflow6_record]\nrecord = "wells"   # where it is written\n')
    out = tmp_path / "out"
    out.mkdir()
    S._write_folder(S.plan(config), out)
    old, new = config.read_text(), (out / "run.toml").read_text()
    a, b = tomllib.loads(old), tomllib.loads(new)
    assert "# where it is written" in new and not (out / "data" / "wells").exists()
    assert b["modflow6_record"]["record"] == "runs/modflow6_record" and b["modflow6"]["workspace"] == "models/modflow6"
    assert a["wells"] == b["wells"] and a["name"] == b["name"]


def test_a_model_folder_named_by_one_word_travels(tmp_path):
    import datetime as dt
    import runpy
    (tmp_path / "user.toml").write_text((SYN / "user.toml").read_text())
    text = (SYN / "groundwater.toml").read_text()
    cfg = tomllib.loads(text)
    runpy.run_path(str(SYN / "model.py"))["build"](tmp_path / "mf6", cfg["run"]["days"], dt.date(2010, 1, 1))
    lines = ['workspace = "mf6"' if ln.startswith("builder =") else ln for ln in text.splitlines()
             if not ln.startswith("builder_args")]
    (tmp_path / "g.toml").write_text("\n".join(lines) + "\n")
    m = S.export(tmp_path / "g.toml", proof_days=2)
    (tmp_path / "mf6").rename(tmp_path / "gone")
    S.open_(m["archive"], tmp_path / "theirs")
    assert S.verify(tmp_path / "theirs")["result"] == "identical"


def test_a_changed_file_is_refused_and_nothing_is_unpacked(shared, tmp_path):
    with zipfile.ZipFile(shared["archive"]) as z:
        text = z.read("run.toml")
    bad = rewritten(shared["archive"], tmp_path / "bad.bl", {"run.toml": text + b"\n# changed\n"})
    with pytest.raises(S.ShareError, match="changed after it was made"):
        S.open_(bad, tmp_path / "theirs")
    assert [p.name for p in tmp_path.iterdir()] == ["bad.bl"]


def test_a_file_that_would_land_outside_is_refused(shared, tmp_path):
    bad = rewritten(shared["archive"], tmp_path / "bad.bl", {}, {"../outside.txt": b"x"})
    with pytest.raises(S.ShareError, match="outside its folder"):
        S.open_(bad, tmp_path / "theirs")


def test_a_file_the_manifest_does_not_list_is_refused(shared, tmp_path):
    bad = rewritten(shared["archive"], tmp_path / "bad.bl", {}, {"extra.txt": b"x"})
    with pytest.raises(S.ShareError, match="doesn't list"):
        S.open_(bad, tmp_path / "theirs")


def test_a_program_named_in_a_shared_run_is_refused(shared, tmp_path):
    with zipfile.ZipFile(shared["archive"]) as z:
        text, m = z.read("run.toml") + b'\n[aermod]\nexecutable = "models/run-me"\n', json.loads(z.read(S.MANIFEST))
    next(f for f in m["files"] if f["path"] == "run.toml")["sha256"] = hashlib.sha256(text).hexdigest()
    bad = rewritten(shared["archive"], tmp_path / "bad.bl",
                    {"run.toml": text, S.MANIFEST: json.dumps(m).encode()})
    with pytest.raises(S.ShareError, match="names programs to run"):
        S.open_(bad, tmp_path / "theirs")


def test_a_folder_in_use_is_left_alone(shared, tmp_path):
    (tmp_path / "mine").mkdir()
    (tmp_path / "mine" / "notes.txt").write_text("keep")
    with pytest.raises(S.ShareError, match="isn't empty"):
        S.open_(shared["archive"], tmp_path / "mine")
    assert (tmp_path / "mine" / "notes.txt").read_text() == "keep"


def test_different_program_versions_are_said(shared, tmp_path):
    with zipfile.ZipFile(shared["archive"]) as z:
        m = json.loads(z.read(S.MANIFEST))
    m["programs"] |= {"epaswmm-bmi": "0.0.1", "no-such-model": "1.0"}
    other = rewritten(shared["archive"], tmp_path / "other.bl", {S.MANIFEST: json.dumps(m).encode()})
    got = S.open_(other, tmp_path / "theirs")
    assert got["missing"] == ["no-such-model"] and got["differs"]["epaswmm-bmi"]["made_with"] == "0.0.1"


def test_a_file_left_behind_stops_the_export(tmp_path, monkeypatch):
    """The proof, not the listing, is what says a copy is whole."""
    pytest.importorskip("epaswmm_bmi")
    real = S.plan

    def forgetful(path):
        P = real(path)
        P.files.pop(next(f for f in P.files if f.suffix == ".csv"))
        return P
    monkeypatch.setattr(S, "plan", forgetful)
    with pytest.raises((S.ShareError, OSError)):
        S.export(SYN / "site_user.toml", tmp_path / "x.bl", proof_days=2)
    assert not (tmp_path / "x.bl").exists()


def test_a_site_takes_the_files_its_inp_names(tmp_path):
    src = tmp_path / "far away"
    src.mkdir()
    (src / "rain.dat").write_text("RG1 2010 1 1 0 0 1.0\n")
    (src / "a.inp").write_text(f'[RAINGAGES]\nRG1 VOLUME 1:00 1.0 FILE "{src / "rain.dat"}" RG1 MM ; the gage\n'
                               "[FILES]\nSAVE HOTSTART end.hsf\n")
    S._copy_site(src / "a.inp", tmp_path / "out" / "a.inp")
    text = (tmp_path / "out" / "a.inp").read_text()
    assert str(src) not in text and "FILE rain.dat RG1 MM" in text and "; the gage" in text
    assert (tmp_path / "out" / "rain.dat").is_file()


def test_passwords_and_keys_are_refused(tmp_path):
    for f in ("user.toml",):
        (tmp_path / f).write_text((SYN / f).read_text())
    model = tmp_path / "grid"
    model.mkdir()
    (model / "credentials.json").write_text("{}")
    (tmp_path / "run.toml").write_text(
        'name = "s"\n[run]\nstart = 2010-01-01\ndays = 2\n[[users]]\nname = "u"\n'
        'component = "basinledger.testing:SyntheticUser"\nconfig = "user.toml"\nwithdrawal = "offsite:a"\n'
        'returns = "offsite:b"\n[calibration]\nzones = "grid"\n')
    with pytest.raises(S.ShareError, match="credentials.json"):
        S.export(tmp_path / "run.toml", proof_days=0)


@pytest.mark.slow
@pytest.mark.parametrize("name", ["site", "transport", "campuses", "salt", "monthly", "grid"])
def test_coupled_runs_travel(name, tmp_path):
    """SWAT+, MODFLOW 6 (built by the study's code), SWMM, users and the grid, each to the bit."""
    m = S.export(SYN / f"{name}.toml", tmp_path / "a.bl", proof_days=3)
    assert m["proof"] and m["built"]["modflow6"]["builder"]
    S.open_(m["archive"], tmp_path / "theirs")
    assert "builder" not in (tmp_path / "theirs" / "run.toml").read_text()
    assert S.verify(tmp_path / "theirs")["result"] == "identical"


@pytest.mark.slow
def test_the_builder_is_not_needed_to_run_it(tmp_path):
    m = S.export(SYN / "site.toml", tmp_path / "a.bl", proof_days=2)
    with zipfile.ZipFile(m["archive"]) as z:
        assert not [n for n in z.namelist() if n.endswith(".py")]
    assert m["code"] == [] and os.path.getsize(m["archive"]) > 0


def test_the_commands_answer_in_json_too(shared, tmp_path):
    """What an app reads: each command's answer, or its refusal in words."""
    from basinledger.__main__ import main

    def call(*args):
        code = main([*map(str, args), "--json", str(tmp_path / "a.json")])
        return code, json.loads((tmp_path / "a.json").read_text())
    code, m = call("open", shared["archive"], tmp_path / "theirs")
    assert code == 0 and m["code_left"] == ["site_rules.py"] and m["folder"] == str(tmp_path / "theirs")
    code, m = call("open", shared["archive"], tmp_path / "theirs")
    assert code == 1 and "isn't empty" in m["error"]
    code, m = call("verify", tmp_path / "theirs")
    assert code == 1 and "--with-code" in m["error"]
    code, m = call("weather", tmp_path / "theirs" / "run.toml")
    assert code == 0 and m["lines"] and m["sources"][0]["covers"]
    code, m = call("export", SYN / "site_user.toml", "--list")
    assert code == 0 and m["problems"] == [] and len(m["files"]) > 2

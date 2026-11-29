import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("verify_bundle", Path(__file__).resolve().parents[1] / "tools/acceptance/verify_bundle.py")
vb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vb)


def _bundle(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.txt").write_text("x", encoding="utf-8")
    (tmp_path / "y.txt").write_text("y", encoding="utf-8")
    lines = [f"{vb.sha256_file(str(tmp_path / p))}  {p}" for p in ("a/x.txt", "y.txt")]
    (tmp_path / vb.SUMS).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return tmp_path


def test_clean_bundle_passes_and_sums_file_itself_is_not_unexpected(tmp_path):
    r = vb.verify_dir(str(_bundle(tmp_path)))
    assert r["ok"] and r["unexpected"] == [] and r["listed"] == 2


def test_post_records_are_allowed_but_other_extra_files_are_unexpected(tmp_path):
    b = _bundle(tmp_path)
    (b / "bundle_result.json").write_text("{}", encoding="utf-8")
    assert vb.verify_dir(str(b))["ok"]
    (b / "stray.bin").write_text("?", encoding="utf-8")
    r = vb.verify_dir(str(b))
    assert not r["ok"] and r["unexpected"] == ["stray.bin"] and r["post_records_allowed"] == ["bundle_result.json"]


def test_missing_and_tampered_are_distinguished(tmp_path):
    b = _bundle(tmp_path)
    (b / "y.txt").write_text("changed", encoding="utf-8")
    (b / "a" / "x.txt").unlink()
    r = vb.verify_dir(str(b))
    assert not r["ok"] and r["missing"] == ["a/x.txt"] and r["tampered"] == ["y.txt"]


def test_sums_file_hash_is_checked_against_separate_record(tmp_path):
    b = _bundle(tmp_path)
    good = vb.sha256_file(str(b / vb.SUMS))
    assert vb.verify_dir(str(b), good)["ok"]
    assert not vb.verify_dir(str(b), "0" * 64)["ok"]


def test_cli_writes_new_result_and_never_overwrites(tmp_path):
    b = _bundle(tmp_path / "bundle") if (tmp_path / "bundle").mkdir() is None else None
    out = tmp_path / "res.json"
    assert vb.main([str(b), "--out", str(out), "--sha", "abc"]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["all_ok"] is True
    assert vb.main([str(b), "--out", str(out)]) == 2

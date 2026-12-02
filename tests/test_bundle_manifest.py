"""tools/bundle_manifest.py: 묶음 해시 기록 생성·대조·확인 기록 연결."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("bundle_manifest", ROOT / "tools" / "bundle_manifest.py")
bm = importlib.util.module_from_spec(_spec)
sys.modules["bundle_manifest"] = bm
_spec.loader.exec_module(bm)
REC = ROOT / "docs" / "review_artifact_records"


def _bundle(tmp_path, name="b"):
    d = tmp_path / name
    (d / "x").mkdir(parents=True)
    (d / "x" / "a.html").write_text("A")
    (d / "x" / "SHA.txt").write_text("deadbeef\n")
    return d


def test_make_and_verify_roundtrip(tmp_path):
    d = _bundle(tmp_path)
    m = bm.make_manifest(d, "github_artifact", "s" * 40, "1", "n")
    assert m["file_count"] == 2 and bm.validate_manifest(m) == []
    assert bm.verify(d, m)["ok"]


def test_verify_detects_changed_extra_missing(tmp_path):
    d = _bundle(tmp_path)
    m = bm.make_manifest(d, "local_rebuild")
    (d / "x" / "a.html").write_text("B")
    (d / "new.txt").write_text("1")
    (d / "x" / "SHA.txt").unlink()
    r = bm.verify(d, m)
    assert not r["ok"] and r["changed"] == ["x/a.html"] and r["extra"] == ["new.txt"] and r["missing"] == ["x/SHA.txt"]


def test_same_content_different_dir_same_bundle_hash(tmp_path):
    a = bm.make_manifest(_bundle(tmp_path, "a"), "local_rebuild")
    b = bm.make_manifest(_bundle(tmp_path, "b"), "github_artifact")
    assert a["bundle_sha256"] == b["bundle_sha256"]


def test_symlink_and_empty_and_bad_kind_rejected(tmp_path):
    d = _bundle(tmp_path)
    (d / "ln").symlink_to(d / "x" / "a.html")
    with pytest.raises(ValueError):
        bm.make_manifest(d, "local_rebuild")
    e = tmp_path / "e"; e.mkdir()
    with pytest.raises(ValueError):
        bm.make_manifest(e, "local_rebuild")
    with pytest.raises(ValueError):
        bm.make_manifest(_bundle(tmp_path, "c"), "whatever")


def test_tampered_manifest_rejected(tmp_path):
    m = bm.make_manifest(_bundle(tmp_path), "local_rebuild")
    m["files"][0]["path"] = "../evil"
    assert bm.validate_manifest(m)
    assert not bm.verify(_bundle(tmp_path, "z"), m)["ok"]


def test_cli_make_verify_exit_codes(tmp_path):
    d = _bundle(tmp_path)
    out = tmp_path / "m.json"
    assert bm._main(["make", str(d), "--out", str(out), "--source-kind", "local_rebuild"]) == 0
    assert bm._main(["verify", str(d), str(out)]) == 0
    (d / "x" / "a.html").write_text("changed")
    assert bm._main(["verify", str(d), str(out)]) == 1


def test_check_record_rules():
    m = {"bundle_sha256": "h1"}
    ok = {"bundle_sha256": "h1", "checks": [{"id": "a", "result": "pass", "evidence_bundle_sha256": "h1"},
                                             {"id": "b", "result": "observed_on_rebuild", "evidence_bundle_sha256": None}]}
    assert bm.check_record(m, ok) == []
    assert bm.check_record(m, {**ok, "bundle_sha256": "h2"})
    assert bm.check_record(m, {"bundle_sha256": "h1", "checks": [{"id": "c", "result": "pass", "evidence_bundle_sha256": "h9"}]})
    assert bm.check_record(m, {"bundle_sha256": "h1", "checks": [{"id": "d", "result": "pass"}]})


def test_committed_a93e60a_record_is_consistent():
    m = json.loads((REC / "a93e60a.manifest.json").read_text(encoding="utf-8"))
    r = yaml.safe_load((REC / "a93e60a.record.yaml").read_text(encoding="utf-8"))
    assert bm.validate_manifest(m) == []
    assert m["file_count"] == 5 and m["total_bytes"] == 5469284 and m["run_id"] == "46791534500"
    assert not any(f["path"].split("/")[-1] in ("diagnosis.html",) for f in m["files"])  # 기준 루트 없음
    assert bm.check_record(m, r) == []
    assert r["user_approval"] == "none" and r["deploy_state"]["deployed"] is False
    assert all(c["result"] != "pass" for c in r["checks"] if not c["evidence_bundle_sha256"])

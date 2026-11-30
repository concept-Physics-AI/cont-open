"""보존 목록(매니페스트): 세션과 참조 산출물의 상대 경로·해시, 원래 작업 경로 미포함, 누락 표시."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


def test_manifest_lists_session_and_artifacts_with_relative_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    from cont.view.phys3d import data, fem_store, session
    import preserve_manifest as pm
    run_id = "abcdef1234567890"
    art = fem_store._artifact_path(run_id)
    art.write_text(json.dumps({"x": 1}), encoding="utf-8")
    ref = {"current": session.record_result("beam", {"load_n": 8000}, data.beam_payload({"load_n": 8000})), "prev": session.record_result("beam", {"load_n": 3500}, data.beam_payload({"load_n": 3500}), role="prev")}
    s = session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "fem": {"saved": None, "pending": None, "results": [{"run_id": run_id, "cad_version": "v1", "calc_mode": "confirmed"}]},
                      "result_refs": ref, "view": {"scale": {"auto": True, "value": 5, "range_max": 1.0}}})
    m = pm.build(tmp_path / "data", s["id"])
    kinds = {f["kind"] for f in m["files"]}
    assert kinds == {"session", "fem_result", "result"} and sum(f["kind"] == "result" for f in m["files"]) == 2 and m["manifest_sha256"] != m["session_file_sha256"] and not m["missing"] and m["inline_in_session"]["beam_compare_target"] and m["inline_in_session"]["view_scale"]
    assert all(not Path(f["path"]).is_absolute() and str(tmp_path) not in f["path"] for f in m["files"])
    assert len(m["expected_list_sha256"]) == 64
    art.unlink()                                                              # 산출물이 사라지면 누락으로 표시(조용히 넘어가지 않음)
    m2 = pm.build(tmp_path / "data", s["id"])
    assert [x["ref"] for x in m2["missing"]] == [run_id]


def test_manifest_collects_every_ref_role_and_marks_each_missing(tmp_path, monkeypatch):
    """역할(current·current_prior·prev·compare)을 하드코딩하지 않고 result_refs 전부를 수집하며, 어느 역할의 산출물이 없어도 누락으로 표시한다."""
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    from cont.view.phys3d import data, session
    import preserve_manifest as pm
    ref = {"current": session.record_result("beam", {"load_n": 1750}, data.beam_payload({"load_n": 1750})),
           "current_prior": session.record_result("beam", {"load_n": 2000}, data.beam_payload({"load_n": 2000}), role="current_prior"),
           "prev": session.record_result("beam", {"load_n": 3500}, data.beam_payload({"load_n": 3500}), role="prev")}
    s = session.save({"kind": "beam", "params": {"beam": {"load_n": 1750}}, "result_refs": ref})
    m = pm.build(tmp_path / "data", s["id"])
    assert {x["ref"].split(":")[0] for x in m["files"] if x["kind"] == "result"} == set(ref) and not m["missing"]
    from cont.view.phys3d import fem_store
    fem_store._artifact_path(ref["prev"]["run_id"]).unlink()
    m2 = pm.build(tmp_path / "data", s["id"])
    assert [x["ref"].split(":")[0] for x in m2["missing"]] == ["prev"]


def test_manifest_expect_revision_guard(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    from cont.view.phys3d import session
    import preserve_manifest as pm
    s = session.save({"kind": "beam", "params": {"beam": {"load_n": 1750}}})
    rev = pm.build(tmp_path / "data", s["id"])["session_revision"]
    argv = ["x", "--data", str(tmp_path / "data"), "--session", s["id"]]
    monkeypatch.setattr(sys, "argv", argv + ["--expect-revision", str(rev + 1)])
    assert pm.main() == 3
    monkeypatch.setattr(sys, "argv", argv + ["--expect-revision", str(rev)])
    assert pm.main() == 0

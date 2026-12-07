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


# ───────── 동일 스냅샷 보존(⑥): 목록·리비전·해시·복사본이 한 번 읽은 바이트에서 나오고, 도중 변경은 성공으로 끝내지 않는다 ─────────

def _two_revs(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    from cont.view.phys3d import data, session
    ref = {"current": session.record_result("beam", {"load_n": 8000}, data.beam_payload({"load_n": 8000}))}
    s1 = session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": ref})
    return session, data, ref, s1


def _interject_after_first_session_read(monkeypatch, session, sid, do):
    """세션 파일을 처음 읽은 직후(목록용 읽기와 해시용 읽기 사이)에 자동 저장이 끼어드는 상황을 결정적으로 만든다."""
    sp = session._path(sid)
    state = {"n": 0}
    orig_bytes, orig_text = Path.read_bytes, Path.read_text

    def after(self):
        if self == sp and state["n"] == 0:
            state["n"] = 1
            do()

    def rb(self, *a, **k):
        r = orig_bytes(self, *a, **k)
        after(self)
        return r

    def rt(self, *a, **k):
        r = orig_text(self, *a, **k)
        after(self)
        return r
    monkeypatch.setattr(Path, "read_bytes", rb)
    monkeypatch.setattr(Path, "read_text", rt)
    return state


def test_snapshot_is_consistent_or_refuses_when_autosave_lands_between_reads(tmp_path, monkeypatch):
    """목록용 읽기 뒤 해시용 읽기 전에 저장이 끼어들면: 섞인 목록(리비전 N + 해시 N+1)을 내면 안 되고, 중단해야 한다."""
    session, data, ref, s1 = _two_revs(tmp_path, monkeypatch)
    import preserve_manifest as pm
    sid = s1["id"]
    from cont.view.phys3d import data as d
    def autosave():
        st = {"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": {"current": ref["current"]}, "view": {"scale": {"auto": True, "value": 9, "range_max": 1.0}}}
        session.save(st, sid, base_revision=1)
    state = _interject_after_first_session_read(monkeypatch, session, sid, autosave)
    try:
        m = pm.build(tmp_path / "data", sid)
    except Exception as e:                                                   # 수정 후: 변경 감지로 중단
        assert type(e).__name__ == "SnapshotChanged" and "성공으로 처리하지 않았습니다" in str(e)
        assert state["n"] == 1
        return
    # 중단하지 않았다면 최소한 리비전과 해시가 같은 시점이어야 한다(수정 전 코드는 여기서 실패한다)
    sess_file = next(f for f in m["files"] if f["kind"] == "session")
    on_disk = session._path(sid).read_bytes()
    doc_rev = json.loads(on_disk)["revision"]
    assert m["session_revision"] == doc_rev and sess_file["sha256"] == m["session_file_sha256"] == __import__("hashlib").sha256(on_disk).hexdigest(), \
        f"섞인 스냅샷: 리비전 {m['session_revision']} / 디스크 리비전 {doc_rev}"


def test_snapshot_cli_exit_code_4_when_session_changes_during_preservation(tmp_path, monkeypatch, capsys):
    session, data, ref, s1 = _two_revs(tmp_path, monkeypatch)
    import preserve_manifest as pm
    sid = s1["id"]
    def autosave():
        session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": {"current": ref["current"]}, "view": {"scale": {"auto": True, "value": 9, "range_max": 1.0}}}, sid, base_revision=1)
    _interject_after_first_session_read(monkeypatch, session, sid, autosave)
    out = tmp_path / "bundle"
    monkeypatch.setattr(sys, "argv", ["x", "--data", str(tmp_path / "data"), "--session", sid, "--bundle-out", str(out)])
    assert pm.main() == 4
    assert "보존 실패" in capsys.readouterr().err and not out.exists()        # 실패한 보존은 번들을 남기지 않는다


def test_snapshot_detects_artifact_change_and_new_artifact_during_preservation(tmp_path, monkeypatch):
    session, data, ref, s1 = _two_revs(tmp_path, monkeypatch)
    import preserve_manifest as pm
    from cont.view.phys3d import fem_store
    art = fem_store._artifact_path(ref["current"]["run_id"])
    orig = Path.read_bytes
    calls = {"n": 0}
    def rb(self, *a, **k):
        r = orig(self, *a, **k)
        if self == art:
            calls["n"] += 1
            if calls["n"] == 1:
                art.write_bytes(r + b" ")                                     # 첫 읽기 직후 산출물이 바뀐다
        return r
    monkeypatch.setattr(Path, "read_bytes", rb)
    with pytest.raises(pm.SnapshotChanged):
        pm.build(tmp_path / "data", s1["id"])


def test_snapshot_bundle_bytes_equal_manifest_hashes_and_stay_unchanged_run(tmp_path, monkeypatch):
    session, data, ref, s1 = _two_revs(tmp_path, monkeypatch)
    import hashlib
    import preserve_manifest as pm
    m, blobs = pm.snapshot(tmp_path / "data", s1["id"])
    out = tmp_path / "bundle"
    pm.write_bundle(out, m, blobs)
    for f in m["files"]:
        assert hashlib.sha256((out / f["path"]).read_bytes()).hexdigest() == f["sha256"] and (out / f["path"]).stat().st_size == f["bytes"]
    assert m["snapshot"]["verified_unchanged_at_end"] and m["snapshot"]["session_revision"] == m["session_revision"] == 1
    assert "manifest.json" not in [f["path"] for f in m["files"]]               # 목록은 자기 자신을 목록에 넣지 않는다
    with pytest.raises(FileExistsError):
        pm.write_bundle(out, m, blobs)                                          # 기존 번들을 덮어쓰지 않는다


import pytest  # noqa: E402  (파일 끝에 추가한 시험이 쓴다)

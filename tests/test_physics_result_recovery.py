"""C09~C12: 결과 파일을 쓴 뒤 최종 상태 저장 전에 서버가 죽은 경우의 복구. 솔버는 다시 부르지 않는다."""
from __future__ import annotations

import pytest

from cont.view.phys3d import gen_review as gr
from cont.view.phys3d import gen_target as gt
from test_physics_review import env  # noqa: F401  (fixture)
from test_physics_review_state_race import PROJECT, _Proc, _run, _setup

OUT = {"ok": True, "grid": {"v": [1.0, 2.0]}, "summary": {"vm_max_MPa": 12.5}, "equilibrium": {"ok": True}, "mesh": {"n": 3}, "reference": {"k": 1}, "engine": {"name": "t"}}


def _crash_after_result_file(env, monkeypatch):
    """결과 파일과 복구 기록까지 쓰고 최종 상태 저장 직전에 프로세스가 죽은 상태를 만든다."""
    base, tid, rid, run_id, prep = _setup(env, monkeypatch)
    monkeypatch.setattr(gr.subprocess, "Popen", lambda *a, **k: _Proc({}, dict(OUT)))
    monkeypatch.setattr(gr, "_finalize", lambda *a, **k: None)
    with gt.project_scope(PROJECT):
        gr._execute_inner(tid, run_id, prep)
    assert _run(tid, run_id)["state"] == "running"
    gr._STARTED.clear()                                                              # 새 프로세스: 시작한 실행 표시가 없다
    return tid, run_id


def _no_solver(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("복구가 솔버를 불렀다")
    monkeypatch.setattr(gr.subprocess, "Popen", boom)


def test_intact_result_is_published_once_without_the_solver(env, monkeypatch):
    tid, run_id = _crash_after_result_file(env, monkeypatch)
    _no_solver(monkeypatch)
    with gt.project_scope(PROJECT):
        gr.reconcile(tid)
        first = dict(_run(tid, run_id))
        gr.reconcile(tid)
        again = _run(tid, run_id)
        out = gt.result(tid, first["result_id"])
    assert first["state"] == "done" and first["recovered"] is True and first["summary"] == OUT["summary"]
    assert again == first and out["integrity"] == "verified"                         # 두 번째 조회가 다시 게시하거나 바꾸지 않는다


def test_tampered_result_file_is_not_published(env, monkeypatch):
    tid, run_id = _crash_after_result_file(env, monkeypatch)
    with gt.project_scope(PROJECT):
        p = gt.root() / f"{tid}.{_run(tid, run_id)['fingerprint'] and 'res-' + _run(tid, run_id)['fingerprint'][:16]}.result.json"
    p.write_bytes(p.read_bytes().replace(b"2.0", b"9.0"))
    with gt.project_scope(PROJECT):
        gr.reconcile(tid)
        r = _run(tid, run_id)
    assert r["state"] == "interrupted" and "result_id" not in r and p.exists()      # 성공으로 올리지 않고 파일도 지우지 않는다


def test_missing_journal_stays_interrupted(env, monkeypatch):
    tid, run_id = _crash_after_result_file(env, monkeypatch)
    with gt.project_scope(PROJECT):
        gr._journal_path(tid, run_id).unlink()
        gr.reconcile(tid)
        assert _run(tid, run_id)["state"] == "interrupted"


def test_corrupt_journal_stays_interrupted(env, monkeypatch):
    tid, run_id = _crash_after_result_file(env, monkeypatch)
    with gt.project_scope(PROJECT):
        gr._journal_path(tid, run_id).write_text("{not json", encoding="utf-8")
        gr.reconcile(tid)
        assert _run(tid, run_id)["state"] == "interrupted"


def test_cancel_requested_run_is_not_recovered_as_success(env, monkeypatch):
    tid, run_id = _crash_after_result_file(env, monkeypatch)

    def f(rec):
        next(x for x in rec["runs"] if x["run_id"] == run_id)["state"] = "cancel_requested"
    with gt.project_scope(PROJECT):
        gt._mutate(tid, f)
        gr.reconcile(tid)
        r = _run(tid, run_id)
    assert r["state"] == "interrupted" and "result_id" not in r                     # 취소 요청이 먼저다

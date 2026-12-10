"""저장 오류 두 경로의 제품 회귀 시험(v2.2 P0). 실패는 실제 gen_target._atomic 단계에 도달한 뒤 주입한다(_mutate 전체를 막지 않는다).

① 결과 파일 쓰기 실패, ② 취소 뒤 결과 파일 쓰기 실패, ③ 첫 최종 쓰기 실패와 두 번째 시도 사이의 상태 조회.
기존 8개 상태 시험(test_physics_review_state_race.py)은 그대로 둔다.

결과 파일 정책: 파일 이름은 입력 지문(res-<지문 16자>)으로 정해지므로 같은 입력의 다른 실행이 같은 파일을 쓰거나 참조할 수 있다.
따라서 최종 상태 저장이 실패해도 결과 파일을 자동 삭제하지 않는다(다른 실행의 파일을 지울 수 있음). 메타데이터가 없는 파일은 어떤 실행도 참조하지 않으며, 같은 입력의 다음 성공 실행이 같은 내용으로 덮어쓴다.
"""
from __future__ import annotations

import json
import threading

from cont.view.phys3d import gen_review as gr
from cont.view.phys3d import gen_target as gt
from test_physics_review_state_race import PROJECT, _Proc, _diag, _run, _setup
from test_physics_review import env  # noqa: F401  (fixture)


def _drive(monkeypatch, tid, run_id, prep, out, hooks, atomic_fail):
    """가짜 작업자 + 실제 save_result_file/_mutate/_write/_atomic. atomic_fail(path, state)가 True이면 그 쓰기에서 OSError."""
    monkeypatch.setattr(gr.subprocess, "Popen", lambda *a, **k: _Proc(hooks, out))
    real = gt._atomic
    state = {"after_worker": hooks, "target_writes": 0, "fails": 0, "trace": []}

    def atomic(path, data):
        if atomic_fail(path, state):
            state["fails"] += 1
            state["trace"].append(("fail", path.name))
            raise OSError("디스크 오류(시험)")
        return real(path, data)
    monkeypatch.setattr(gt, "_atomic", atomic)
    with gt.project_scope(PROJECT):
        gr._execute_inner(tid, run_id, prep)
    return state


def _result_files(tid):
    return sorted(p.name for p in gt.root().glob(f"{tid}.*.result.json"))


def test_result_file_write_failure_ends_failed_with_reason_and_clears_the_running_marker(env, monkeypatch):
    base, tid, rid, run_id, prep = _setup(env, monkeypatch)
    st = _drive(monkeypatch, tid, run_id, prep, {"ok": True, "grid": {"v": [1.0]}}, {}, lambda p, s: p.name.endswith(".result.json"))
    r = _run(tid, run_id)
    assert st["fails"] == 1 and r["state"] == "failed" and "결과 파일을 저장하지 못했습니다" in r["reason"] and "OSError" in r["reason"], _diag(tid, run_id)
    assert "result_id" not in r and "summary" not in r and _result_files(tid) == []                # 성공 결과로 보이지 않고 부분 파일도 남지 않는다
    assert f"{tid}/{run_id}" not in gr._STARTED
    with gt.project_scope(PROJECT):
        gr.reconcile(tid)                                                                          # 조회가 이를 중단으로 바꾸지 않는다
    assert _run(tid, run_id)["state"] == "failed"


def test_cancel_then_result_file_write_failure_keeps_cancelled_and_the_cancel_time(env, monkeypatch):
    base, tid, rid, run_id, prep = _setup(env, monkeypatch)
    hooks = {"during": lambda: gr.cancel(tid, run_id)}
    monkeypatch.setattr(_Proc, "kill", lambda self: None)                                            # 취소했지만 작업자는 정상 결과를 냈다
    st = _drive(monkeypatch, tid, run_id, prep, {"ok": True, "grid": {"v": [1.0]}}, hooks, lambda p, s: p.name.endswith(".result.json"))
    r = _run(tid, run_id)
    assert st["fails"] == 1 and r["state"] == "cancelled" and r.get("cancel_requested_at") and r["late_result_discarded"] is False, _diag(tid, run_id)
    assert "result_id" not in r and _result_files(tid) == [] and f"{tid}/{run_id}" not in gr._STARTED


def test_state_read_between_two_final_write_attempts_cannot_turn_a_cancel_into_interrupted_or_failed(env, monkeypatch):
    base, tid, rid, run_id, prep = _setup(env, monkeypatch)
    hooks = {"during": lambda: gr.cancel(tid, run_id)}
    seen: dict = {}
    box: dict = {}

    def fail(p, s):
        if p.name != f"{tid}.json" or not hooks.get("armed"):
            return False
        s["target_writes"] += 1
        if s["target_writes"] == 1:                                                                  # 첫 최종 쓰기: 실제 _write가 _atomic까지 도달한 뒤 실패
            def reader():
                with gt.project_scope(PROJECT):
                    gr.reconcile(tid)
                    box["after_reconcile"] = _run(tid, run_id)["state"]
            th = threading.Thread(target=reader, daemon=True)
            th.start()
            th.join(0.4)                                                                               # 같은 대상 잠금을 쥐고 있으면 조회는 여기서 끝나지 못한다
            seen["reader_finished_in_window"] = not th.is_alive()
            box["thread"] = th
            return True
        return False
    _drive(monkeypatch, tid, run_id, prep, {"ok": False, "error": "x"}, hooks, fail)
    box["thread"].join(5)
    r = _run(tid, run_id)
    assert seen["reader_finished_in_window"] is False, "재시도 사이에 상태 조회가 끼어들 수 있었다(잠금이 풀림)"
    assert r["state"] == "cancelled" and box["after_reconcile"] == "cancelled" and r.get("cancel_requested_at"), (_diag(tid, run_id), box)
    assert f"{tid}/{run_id}" not in gr._STARTED and f"{tid}/{run_id}" not in gr._FINAL_ERR


def test_permanent_final_write_failure_records_the_cause_before_releasing_the_marker(env, monkeypatch):
    base, tid, rid, run_id, prep = _setup(env, monkeypatch)
    hooks = {"during": lambda: gr.cancel(tid, run_id)}
    key = f"{tid}/{run_id}"
    holder: dict = {}

    def fail(p, s):
        if p.name == f"{tid}.json" and hooks.get("armed"):
            holder.setdefault("marker_during_failures", []).append(key in gr._STARTED)             # 두 시도 모두에서 실행 표시가 남아 있다
            return True
        return False
    _drive(monkeypatch, tid, run_id, prep, {"ok": False, "error": "x"}, hooks, fail)
    assert holder["marker_during_failures"] == [True, True]
    hooks["armed"] = False                                                                         # 저장소 회복: 이후 쓰기는 정상
    assert gr._FINAL_ERR.get(key) == "OSError" and key not in gr._STARTED
    with gt.project_scope(PROJECT):
        gr.reconcile(tid)                                                                          # 저장소 회복 뒤 조회
    r = _run(tid, run_id)
    assert r["state"] == "interrupted" and "OSError" in r["reason"] and "취소를 요청한 뒤" in r["reason"] and "result_id" not in r

"""계산 실행의 상태 전이를 가짜 작업자로 결정적으로 시험한다(취소·완료·재시작·저장 실패).

작업자가 끝난 뒤 최종 상태를 저장하기 전에 상태 조회(reconcile)가 끼어드는 순서를 직접 만든다. 실제 계산기 취소 흐름은 test_physics_review.py가 따로 확인한다.
(CI 실패 test_cancel_discards_late_result...의 원인 후보: 실행 표시를 먼저 지우고 나중에 저장하는 순서)
"""
from __future__ import annotations

import json

import pytest

from cont.view.phys3d import gen_review as gr
from cont.view.phys3d import gen_target as gt
from test_physics_review import _faces, _mk, _target, env, get, post  # noqa: F401  (fixtures)

PROJECT = "proj-a"


class _Proc:
    """가짜 작업자. communicate가 끝나면 '창'이 열린다(최종 상태 저장 직전)."""

    def __init__(self, hooks, out):
        self.hooks, self.out, self.killed = hooks, out, False

    def poll(self):
        return None if not self.killed else -9

    def kill(self):
        self.killed = True

    def communicate(self, data=None, timeout=None):
        if self.hooks.get("during"):
            self.hooks["during"]()
        self.hooks["armed"] = True
        out = self.out if not self.killed else {"ok": False, "error": "작업자가 중단되었습니다"}
        return json.dumps(out), ""


def _setup(env, monkeypatch):
    base, prov, f = env
    t = _target(base, f, PROJECT)
    tid, by = t["target_id"], _faces(t)
    a = _mk(base, tid, by["hole.1"], "A")
    st, r = post(base, {"action": "review_conditions", "id": tid, "project": PROJECT, "review_id": a["review_id"], "params": {"material": "steel", "load_n": 3000, "load_face": "edge.x1"}})
    assert st == 200, r
    captured = {}
    monkeypatch.setattr(gr, "_execute", lambda *a, **k: captured.setdefault("args", a))
    with gt.project_scope(PROJECT):
        gr.calc_start(tid, a["review_id"], {}, "req-race-1")
    tid2, run_id, prep, _ = captured["args"][:4] if len(captured["args"]) >= 4 else (*captured["args"], "")
    return base, tid, a["review_id"], run_id, prep


def _run(tid, run_id):
    with gt.project_scope(PROJECT):
        return next(x for x in gt._read(tid)["runs"] if x["run_id"] == run_id)


def _diag(tid, run_id):
    r = _run(tid, run_id)
    return {k: r.get(k) for k in ("state", "reason", "cancel_requested_at", "late_result_discarded", "engine_stopped")} | {"started_marker": f"{tid}/{run_id}" in gr._STARTED}


def _go(monkeypatch, tid, run_id, prep, out, hooks, reconcile_in_window=True):
    monkeypatch.setattr(gr.subprocess, "Popen", lambda *a, **k: _Proc(hooks, out))
    monkeypatch.setattr(gt, "save_result_file", lambda *a, **k: None)
    monkeypatch.setattr(gt, "run_record", lambda rec, prep, out, tid, secs: {k: ({} if k != "result_id" else "res-fake") for k in ("summary", "equilibrium", "mesh", "reference", "engine", "seconds", "result_id", "result_file", "scope_note")})
    real = gt._mutate
    state = {"fired": False}

    def mut(t, fn, project=None):
        if reconcile_in_window and hooks.get("armed") and not state["fired"]:
            state["fired"] = True
            with gt.project_scope(PROJECT):
                gr.reconcile(t)                                 # 작업자 종료와 최종 저장 사이에 GET /api/target이 들어온 순서
        return real(t, fn, project)
    monkeypatch.setattr(gt, "_mutate", mut)
    with gt.project_scope(PROJECT):
        gr._execute_inner(tid, run_id, prep)
    return state


def test_cancel_during_run_stays_cancelled_even_if_a_state_read_lands_before_the_final_save(env, monkeypatch):
    base, tid, rid, run_id, prep = _setup(env, monkeypatch)
    hooks = {"during": lambda: gr.cancel(tid, run_id)}
    with gt.project_scope(PROJECT):
        pass
    st = _go(monkeypatch, tid, run_id, prep, {"ok": False, "error": "x"}, {**hooks})
    assert st["fired"] and _run(tid, run_id)["state"] == "cancelled", _diag(tid, run_id)
    assert _run(tid, run_id).get("cancel_requested_at") and f"{tid}/{run_id}" not in gr._STARTED


def test_cancel_then_late_good_result_is_discarded_and_state_is_not_overwritten_by_a_read(env, monkeypatch):
    base, tid, rid, run_id, prep = _setup(env, monkeypatch)

    def cancel_but_keep_running():                            # 취소가 기록됐지만 작업자는 이미 결과를 냈다(프로세스가 죽기 전에 결과 도착)
        with gt.project_scope(PROJECT):
            gr.cancel(tid, run_id)
    hooks = {"during": cancel_but_keep_running}
    monkeypatch.setattr(_Proc, "kill", lambda self: None)       # 중단이 늦어 정상 결과가 나옴
    monkeypatch.setattr(_Proc, "poll", lambda self: None)
    _go(monkeypatch, tid, run_id, prep, {"ok": True}, hooks)
    r = _run(tid, run_id)
    assert r["state"] == "cancelled" and r["late_result_discarded"] is True and "result_id" not in r, _diag(tid, run_id)


def test_normal_success_is_not_mistaken_for_a_restart_when_a_read_lands_before_the_final_save(env, monkeypatch):
    base, tid, rid, run_id, prep = _setup(env, monkeypatch)
    st = _go(monkeypatch, tid, run_id, prep, {"ok": True}, {})
    r = _run(tid, run_id)
    assert st["fired"] and r["state"] == "done" and r["result_id"] == "res-fake", _diag(tid, run_id)
    assert f"{tid}/{run_id}" not in gr._STARTED


def test_worker_error_without_cancel_is_failed_with_reason_not_interrupted(env, monkeypatch):
    base, tid, rid, run_id, prep = _setup(env, monkeypatch)
    _go(monkeypatch, tid, run_id, prep, {"ok": False, "error": "해석 실패(시험)"}, {})
    r = _run(tid, run_id)
    assert r["state"] == "failed" and "해석 실패" in r["reason"], _diag(tid, run_id)


def test_cancel_before_the_worker_starts_ends_cancelled_without_launching_a_process(env, monkeypatch):
    base, tid, rid, run_id, prep = _setup(env, monkeypatch)
    with gt.project_scope(PROJECT):
        gr.cancel(tid, run_id)                                  # 계산 대기 중 취소
    launched = []
    monkeypatch.setattr(gr.subprocess, "Popen", lambda *a, **k: launched.append(1))
    with gt.project_scope(PROJECT):
        gr._execute_inner(tid, run_id, prep)
    r = _run(tid, run_id)
    assert r["state"] == "cancelled" and r["engine_stopped"] is True and launched == [], _diag(tid, run_id)
    assert f"{tid}/{run_id}" not in gr._STARTED


def test_cancel_after_done_does_not_change_the_finished_result(env, monkeypatch):
    base, tid, rid, run_id, prep = _setup(env, monkeypatch)
    _go(monkeypatch, tid, run_id, prep, {"ok": True}, {}, reconcile_in_window=False)
    with gt.project_scope(PROJECT):
        out = gr.cancel(tid, run_id)
    assert out["cancel_requested"] is False and out["already"] == "done" and _run(tid, run_id)["state"] == "done"


def test_server_restart_marks_leftover_runs_interrupted_and_keeps_the_cancel_trace(env, monkeypatch):
    base, tid, rid, run_id, prep = _setup(env, monkeypatch)
    with gt.project_scope(PROJECT):
        gr.cancel(tid, run_id)                                  # 취소 요청 기록 뒤 서버가 죽은 경우
    gr._STARTED.clear()                                         # 새 프로세스: 실행 표시가 없다
    with gt.project_scope(PROJECT):
        gr.reconcile(tid)
    r = _run(tid, run_id)
    assert r["state"] == "interrupted" and "취소를 요청한 뒤" in r["reason"] and r.get("cancel_requested_at"), _diag(tid, run_id)
    assert "result_id" not in r                                  # 자동으로 다시 계산하거나 결과를 만들지 않는다


def test_final_save_failure_is_recorded_not_hidden_and_never_becomes_a_result(env, monkeypatch):
    base, tid, rid, run_id, prep = _setup(env, monkeypatch)
    real = gt._mutate
    calls = {"n": 0}

    def boom(t, fn, project=None):
        calls["n"] += 1
        raise OSError("디스크 오류(시험)")
    monkeypatch.setattr(gr.subprocess, "Popen", lambda *a, **k: _Proc({}, {"ok": True}))
    monkeypatch.setattr(gt, "save_result_file", lambda *a, **k: None)
    monkeypatch.setattr(gt, "_mutate", boom)
    with gt.project_scope(PROJECT):
        gr._execute_inner(tid, run_id, prep)
    monkeypatch.setattr(gt, "_mutate", real)
    key = f"{tid}/{run_id}"
    assert calls["n"] == 2 and gr._FINAL_ERR.get(key) == "OSError" and key not in gr._STARTED
    with gt.project_scope(PROJECT):
        gr.reconcile(tid)
    r = _run(tid, run_id)
    assert r["state"] == "interrupted" and "최종 상태를 저장하지 못해" in r["reason"] and "OSError" in r["reason"] and "result_id" not in r

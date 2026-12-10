"""검토별 비동기 실행: A 실행 중 B를 열고 고쳐도 서로 섞이지 않고, A의 응답은 A에만 기록되며, 조건이 바뀐 뒤 도착한 결과는 이력에만 남는다. 합성 데이터·테스트용 응답(해석해는 실제 코드)."""
import threading
import time

import pytest

from test_beam_link_contract import env, stated, studio, _create, Counting, NoGen  # noqa: F401
from test_reviews import P, _open, _change, calls  # noqa: F401
from cont.view.phys3d import data, review_runs, reviews, session


@pytest.fixture
def gate():
    ev, started = threading.Event(), threading.Event()
    review_runs.BEFORE_COMPUTE = lambda run: (started.set(), ev.wait(15))
    yield ev, started
    ev.set()
    review_runs.BEFORE_COMPUTE = None


def _wait(project, run_id, want, t=15):
    end = time.time() + t
    while time.time() < end:
        r = review_runs.get(project, run_id)["run"]
        if r["state"] in want:
            return r
        time.sleep(0.05)
    raise AssertionError(f"기다린 상태 {want}에 도달하지 못함: {r['state']}")


def _two(stated):
    s, rec, _ = stated
    a = _open(s, rec)
    b = reviews.clone(P, a["review"]["review_id"], "B안")["review"]
    return a["review"], b


def test_a_running_while_b_is_edited_and_a_result_lands_only_in_a(stated, calls, gate):
    ev, started = gate
    a, b = _two(stated)
    rb0 = session.load(b["session_id"])["revision"]
    out = review_runs.start(P, a["review_id"], "req-run-a-0001")
    assert out["created"] and out["run"]["state"] == "running" and calls["beam"] == 0           # 시작은 즉시 돌아온다(계산은 뒤에서)
    assert started.wait(5)
    body = session.load(b["session_id"]); st = body["state"]; st.pop("restore_check", None); st.pop("saved_result", None)
    st["params"]["beam"] = {**st["params"]["beam"], "e_mpa": 70000.0}
    session.save(st, b["session_id"], body["revision"])                                           # A가 도는 동안 B를 편집·저장
    assert review_runs.summary(P, a["review_id"])["state"] == "running"                          # A 탭 상태는 실행 중
    ev.set()
    r = _wait(P, out["run"]["run_id"], ("done", "late", "failed"))
    assert r["state"] == "done" and r["result_ref"]["run_id"]
    la, lb = {x["review_id"]: x for x in reviews.list_reviews(P)["reviews"]}[a["review_id"]], {x["review_id"]: x for x in reviews.list_reviews(P)["reviews"]}[b["review_id"]]
    assert la["has_result"] and la["run_id"] == r["result_ref"]["run_id"] and la["validity"] == "valid"   # A에만 현재 결과로 기록
    assert not lb["has_result"] and session.load(b["session_id"])["state"]["params"]["beam"]["e_mpa"] == 70000.0   # B의 화면·조건·결과는 그대로
    assert session.load(b["session_id"])["revision"] == rb0 + 1                                  # B는 내 편집 한 번만 반영(A의 완료가 B를 건드리지 않음)
    assert calls["beam"] == 1


def test_late_result_after_condition_change_is_history_not_current(stated, calls, gate):
    ev, started = gate
    a, _b = _two(stated)
    out = review_runs.start(P, a["review_id"], "req-run-late-01")
    assert started.wait(5)
    _change(a["session_id"], e_mpa=70000.0)                                                       # v1 실행 중 v2 조건으로 변경
    ev.set()
    r = _wait(P, out["run"]["run_id"], ("done", "late", "failed"))
    assert r["state"] == "late" and "조건이 바뀌어" in r["reason"] and r["result_ref"]["run_id"]    # v1은 이력
    la = {x["review_id"]: x for x in reviews.list_reviews(P)["reviews"]}[a["review_id"]]
    assert not la["has_result"] and la["run"]["state"] == "late" and la["run"]["history"] == 1       # 현재 결과로 채택하지 않음
    refs = session.load(a["session_id"])["state"].get("result_refs") or {}
    assert "current" not in refs


def test_same_request_id_makes_one_run_and_second_start_is_refused_while_running(stated, calls, gate):
    ev, started = gate
    a, _b = _two(stated)
    r1 = review_runs.start(P, a["review_id"], "req-dup-000001")
    r2 = review_runs.start(P, a["review_id"], "req-dup-000001")                                   # 응답을 잃어 재전송
    assert r1["created"] and not r2["created"] and r1["run"]["run_id"] == r2["run"]["run_id"]
    assert started.wait(5)
    with pytest.raises(review_runs.RunError) as e:
        review_runs.start(P, a["review_id"], "req-other-0001")
    assert e.value.http == 409
    ev.set()
    _wait(P, r1["run"]["run_id"], ("done",))
    assert calls["beam"] == 1                                                                     # 중복 실행 없음


@pytest.fixture
def engine_gate():
    ev, started = threading.Event(), threading.Event()
    review_runs.DURING_COMPUTE = lambda run: (started.set(), ev.wait(15))
    yield ev, started
    ev.set()
    review_runs.DURING_COMPUTE = None


def test_cancel_request_is_not_engine_stop_and_late_result_is_not_adopted(stated, calls, engine_gate):
    ev, started = engine_gate
    a, _b = _two(stated)
    out = review_runs.start(P, a["review_id"], "req-cancel-001")
    assert started.wait(5)
    c = review_runs.cancel(P, out["run"]["run_id"])
    assert c["run"]["cancel_requested"] is True and "멈출 수 없어" in c["note"]
    ev.set()
    r = _wait(P, out["run"]["run_id"], ("cancelled_late", "done", "late"))
    assert r["state"] == "cancelled_late" and r["engine_stopped"] is False and r["result_ref"]["run_id"]
    assert not {x["review_id"]: x for x in reviews.list_reviews(P)["reviews"]}[a["review_id"]]["has_result"]
    with pytest.raises(review_runs.RunError):
        review_runs.cancel(P, out["run"]["run_id"])                                                # 끝난 실행은 취소 불가


def test_restart_marks_unfinished_run_interrupted_not_success(stated, calls, gate):
    ev, started = gate
    a, _b = _two(stated)
    before = set(threading.enumerate())                                                            # 앞선 시험이 남긴 스레드는 이 시험의 책임이 아니다(전체 실행에서 수십 개가 있을 수 있다)
    out = review_runs.start(P, a["review_id"], "req-restart-01")
    assert started.wait(5)
    review_runs._RUNNING.clear()                                                                   # 서버가 다시 시작된 것처럼 메모리의 실행 목록을 비운다
    assert review_runs.get(P, out["run"]["run_id"])["run"]["state"] == "interrupted"
    ev.set()
    end = time.time() + 15
    mine = lambda: [t for t in threading.enumerate() if t not in before and t.is_alive()]
    while mine() and time.time() < end:                                                            # 이 시험이 시작한 실행 스레드만 끝날 때까지 기다린다(계산 잠금을 아직 잡기 전일 수 있어 잠금 상태만 보면 경합한다)
        time.sleep(0.02)
    assert mine() == [] and not review_runs._COMPUTE.locked()


def test_http_ops_run_get_cancel_and_bad_input(stated, calls):
    a, _b = _two(stated)
    code, o = reviews.handle_post({"op": "run", "project": P, "review_id": a["review_id"], "request_id": "req-http-0001"})
    assert code == 202 and o["run"]["state"] in ("running", "done")
    _wait(P, o["run"]["run_id"], ("done",))
    code, g = reviews.handle_get({"project": [P], "run": [o["run"]["run_id"]]})
    assert code == 200 and g["run"]["state"] == "done"
    assert reviews.handle_post({"op": "run", "project": P, "review_id": "rvw-" + "0" * 16, "request_id": "req-http-0002"})[0] == 404
    assert reviews.handle_post({"op": "run", "project": P, "review_id": a["review_id"], "request_id": "x"})[0] == 400
    assert reviews.handle_get({"project": [P], "run": ["bad"]})[0] == 400


def test_cancel_before_engine_starts_stops_without_compute_and_is_persisted(stated, calls, gate):
    ev, started = gate
    a, _b = _two(stated)
    out = review_runs.start(P, a["review_id"], "req-cancel-pre1")
    assert started.wait(5)
    c = review_runs.cancel(P, out["run"]["run_id"])
    assert c["run"]["cancel_requested"] is True
    disk = next(r for r in review_runs._load(P) if r["run_id"] == out["run"]["run_id"])
    assert disk["cancel_requested"] is True                                                     # 취소 요청이 디스크에도 남았다
    ev.set()
    r = _wait(P, out["run"]["run_id"], ("cancelled", "cancelled_late", "done", "late"))
    assert r["state"] == "cancelled" and r["engine_stopped"] is True and calls["beam"] == 0     # 엔진을 시작하지 않았다


def test_second_run_waits_as_queued_while_global_engine_is_busy(stated, calls, engine_gate):
    ev, started = engine_gate
    a, b = _two(stated)
    ra = review_runs.start(P, a["review_id"], "req-queue-a-01")
    assert started.wait(5)
    rb = review_runs.start(P, b["review_id"], "req-queue-b-01")
    assert rb["run"]["state"] == "queued"                                                       # 동시에 계산 중이라고 표시하지 않는다
    assert review_runs.summary(P, b["review_id"])["state"] == "queued"
    ev.set()
    _wait(P, ra["run"]["run_id"], ("done",))
    _wait(P, rb["run"]["run_id"], ("done",))
    assert calls["beam"] == 2


def test_start_rolls_back_registration_when_record_cannot_be_saved(stated, calls, monkeypatch):
    a, _b = _two(stated)
    def boom(project, runs):
        raise OSError("disk full")
    with monkeypatch.context() as m:
        m.setattr(review_runs, "_save", boom)
        with pytest.raises(review_runs.RunError) as e:
            review_runs.start(P, a["review_id"], "req-nospace-01")
    assert e.value.http == 507 and not review_runs._RUNNING and calls["beam"] == 0              # 유령 실행·계산 없음
    assert review_runs.start(P, a["review_id"], "req-nospace-02")["created"]                    # 이후 정상 접수
    _wait(P, review_runs.summary(P, a["review_id"])["run_id"], ("done",))


def test_session_save_oserror_keeps_result_in_history_and_not_current(stated, calls, monkeypatch):
    a, _b = _two(stated)
    real = session.save
    def flaky(state, sid=None, base_revision=None):
        if sid == a["session_id"] and (state.get("result_refs") or {}).get("current"):
            raise OSError("io")
        return real(state, sid, base_revision)
    monkeypatch.setattr(session, "save", flaky)
    out = review_runs.start(P, a["review_id"], "req-ioerr-0001")
    r = _wait(P, out["run"]["run_id"], ("done", "late", "failed"))
    assert r["state"] == "late" and r["result_ref"]["run_id"] and "저장하지 못했습니다" in r["reason"]
    refs = session.load(a["session_id"])["state"].get("result_refs") or {}
    assert "current" not in refs


def test_request_id_survives_history_trim_and_does_not_rerun(stated, calls, monkeypatch):
    a, _b = _two(stated)
    monkeypatch.setattr(review_runs, "KEEP", 2)
    first = review_runs.start(P, a["review_id"], "req-trim-first1")
    _wait(P, first["run"]["run_id"], ("done",))
    for i in range(3):
        o = review_runs.start(P, a["review_id"], f"req-trim-more{i}")
        _wait(P, o["run"]["run_id"], ("done",))
    ids = [r["run_id"] for r in review_runs._load(P)]
    assert first["run"]["run_id"] not in ids and len(ids) == 2                                  # 첫 기록은 정리됐다
    n = calls["beam"]
    again = review_runs.start(P, a["review_id"], "req-trim-first1")                             # 응답을 잃은 오래된 재전송
    assert again["created"] is False and again["run"]["state"] == "history_trimmed" and calls["beam"] == n


def test_history_lists_past_runs_without_computing(stated, calls, gate):
    ev, started = gate
    a, _b = _two(stated)
    out = review_runs.start(P, a["review_id"], "req-hist-00001")
    assert started.wait(5)
    _change(a["session_id"], e_mpa=70000.0)
    ev.set()
    _wait(P, out["run"]["run_id"], ("late",))
    n = calls["beam"]
    code, h = reviews.handle_get({"project": [P], "history": [a["review_id"]]})
    assert code == 200 and h["read_only"] and h["runs"][0]["state"] == "late" and h["runs"][0]["result_ref"]["run_id"] and h["runs"][0]["params"]
    assert calls["beam"] == n                                                                     # 이력을 읽어도 계산하지 않는다


@pytest.fixture
def adopt_barrier():
    at_save, go_save, at_final, go_final = threading.Event(), threading.Event(), threading.Event(), threading.Event()
    review_runs.AFTER_ADOPT_SAVE = lambda run: (at_save.set(), go_save.wait(15))
    review_runs.AFTER_FINAL = lambda run: (at_final.set(), go_final.wait(15))
    yield at_save, go_save, at_final, go_final
    go_save.set(); go_final.set()
    review_runs.AFTER_ADOPT_SAVE = None
    review_runs.AFTER_FINAL = None


def test_cancel_after_result_adopted_is_refused_and_result_stays_current(stated, calls, adopt_barrier):
    """R06: 세션 반영 직후(반영 중)와 끝 상태 확정 직후에 온 취소는 접수되지 않고, 이미 반영된 결과는 현재 결과로 남는다. sleep이 아니라 장벽으로 순서를 고정한다."""
    at_save, go_save, at_final, go_final = adopt_barrier
    a, _b = _two(stated)
    out = review_runs.start(P, a["review_id"], "req-race-0001")
    rid = out["run"]["run_id"]
    assert at_save.wait(10)                                                                         # 세션에는 반영됐고 끝 상태는 아직 아님
    with pytest.raises(review_runs.RunError) as e1:
        review_runs.cancel(P, rid)
    assert e1.value.http == 409 and "반영하는 중" in str(e1.value)
    go_save.set()
    assert at_final.wait(10)                                                                        # 끝 상태 확정 직후, 원장 기록 전
    with pytest.raises(review_runs.RunError) as e2:
        review_runs.cancel(P, rid)
    assert e2.value.http == 409 and "이미 끝난" in str(e2.value)
    go_final.set()
    r = _wait(P, rid, ("done", "late", "cancelled_late"))
    assert r["state"] == "done" and not r.get("cancel_requested")
    assert {x["review_id"]: x for x in reviews.list_reviews(P)["reviews"]}[a["review_id"]]["has_result"]


def test_ledger_final_write_failure_keeps_true_state_and_is_retried(stated, calls, monkeypatch):
    """R07: 끝 상태를 원장에 못 적어도 세션에 반영된 결과를 '서버 재시작'(interrupted)으로 보이지 않는다. 확정 상태와 원인(ledger_error)을 보여 주고, 다음 조회에서 다시 적는다."""
    a, _b = _two(stated)
    real = review_runs._update
    def flaky(project, run):
        if run.get("state") not in review_runs.ACTIVE:
            raise OSError("disk full (test)")
        return real(project, run)
    monkeypatch.setattr(review_runs, "_update", flaky)
    out = review_runs.start(P, a["review_id"], "req-ledger-001")
    rid = out["run"]["run_id"]
    end = time.time() + 15
    while time.time() < end and rid in review_runs._RUNNING:
        time.sleep(0.05)
    r = review_runs.get(P, rid)["run"]
    assert r["state"] == "done" and r["ledger_error"] == "OSError"                                # 사실대로: 반영됨, 원장 기록만 실패
    assert {x["review_id"]: x for x in reviews.list_reviews(P)["reviews"]}[a["review_id"]]["has_result"]
    h = review_runs.history(P, a["review_id"])["runs"][0]
    assert h["state"] == "done" and h["ledger_error"] == "OSError"
    monkeypatch.setattr(review_runs, "_update", real)                                              # 디스크가 돌아오면 다음 조회가 다시 적는다
    review_runs.history(P, a["review_id"])
    assert rid not in review_runs._UNLOGGED
    assert review_runs._load(P)[0]["state"] == "done"                                               # 원장에도 확정 상태가 남았다
    assert calls["beam"] == 1                                                                      # 재조회·재시도가 계산을 다시 하지 않았다


def test_interrupted_ledger_is_reconciled_against_session_and_artifact(stated, calls):
    """R07: 원장에 '실행 중'으로 남은 채 끊긴 실행은 세션·산출물과 대조해 사실대로 정한다: 반영돼 있으면 done(재조정), 산출물만 있으면 late, 아무 흔적이 없으면 interrupted."""
    a, _b = _two(stated)
    out = review_runs.start(P, a["review_id"], "req-reconc-001")
    rid = out["run"]["run_id"]
    _wait(P, rid, ("done",))
    import json
    f = review_runs._file(P)
    doc = json.loads(f.read_text(encoding="utf-8"))
    run = next(x for x in doc["runs"] if x["run_id"] == rid)
    run.update(state="running", finished_at=None)                                                  # 끝 상태 기록 전에 끊긴 원장
    f.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    r = review_runs.get(P, rid)["run"]
    assert r["state"] == "done" and r.get("reconciled") is True and call_count(calls) == 1          # 세션에 반영돼 있다 → 완료로 정리, 재실행 없음
    run.pop("result_ref"); run["state"] = "running"                                                # 산출물 흔적도 없다
    f.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    r = review_runs.get(P, rid)["run"]
    assert r["state"] == "interrupted" and "원인은 확정하지 못했고" in r["reason"]


def call_count(calls):
    return calls["beam"]


def test_history_result_is_read_only_scoped_and_reports_tampering_without_recompute(stated, calls):
    """R08: 과거 결과 열기는 이 프로젝트·이 검토의 실행만, 읽기만 한다. 산출물이 바뀌었으면 오류 상태로 알리고 자동으로 다시 계산하지 않는다."""
    from cont.view.phys3d import fem_store
    a, b = _two(stated)
    out = review_runs.start(P, a["review_id"], "req-hist-0001")
    rid = out["run"]["run_id"]
    _wait(P, rid, ("done",))
    n = calls["beam"]
    got = review_runs.history_result(P, a["review_id"], rid)
    assert got["read_only"] is True and got["result"]["status"] == "ok" and got["current_result"] is True
    with pytest.raises(review_runs.RunError) as e:                                                  # 다른 검토의 실행으로는 열 수 없다
        review_runs.history_result(P, b["review_id"], rid)
    assert e.value.http == 404
    ref = got["run"]["result_ref"]
    p = fem_store._artifact_path(ref["run_id"])
    p.write_bytes(p.read_bytes() + b" ")                                                            # 산출물 변조
    bad = review_runs.history_result(P, a["review_id"], rid)
    assert bad["result"]["status"] == "hash_mismatch"
    assert calls["beam"] == n                                                                       # 읽기만 했고 다시 계산하지 않았다

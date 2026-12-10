"""해석 실행 상태 규칙: 참고 구현의 결함(이전 판정 잔존·응답이 필수 검사 기준을 낮춤·문제 개정 미대조·클라이언트 표시값 신뢰)을 고정하는 시험."""
import pytest

from cont.service import analysis_state as a

REQ = ["balance", "residual"]
ID = {"run_id": "r1", "caller_ref": "p/1", "geometry_revision": "g1", "problem_revision": "q1"}


def _res(run="r1", **kw):
    base = {"run_id": run, "caller_ref": "p/1", "geometry_revision": "g1", "problem_revision": "q1",
            "assessment": {"computation": "succeeded", "checks": {"balance": "pass", "residual": "pass"}, "required_checks": ["balance"], "conditions_unmet": []}}
    base.update(kw)
    return base


def _state():
    return a.new_state("p/1", "g1", "q1")


def test_matching_checked_result_is_ready_and_eligible():
    s = a.accept_result(a.start_run(_state(), ID), _res(), REQ)
    assert s["phase"] == "ready" and s["eligible"] is True and s["active"] is None


def test_new_run_clears_previous_eligibility_error_and_keeps_previous_result():
    s = a.accept_result(a.start_run(_state(), ID), _res(), REQ)
    s2 = a.start_run(s, {**ID, "run_id": "r2"})
    assert s2["phase"] == "running" and s2["eligible"] is False and s2["result"] is None and s2["error"] is None and s2["rejected"] == []
    assert s2["previous"]["run_id"] == "r1"                                         # 이전 성공은 이력으로 보존
    f = a.fail_run(a.start_run(_state(), ID), "boom")
    assert a.start_run(f, {**ID, "run_id": "r3"})["error"] is None                 # 이전 오류도 지운다


def test_response_cannot_lower_the_required_checks():
    weak = _res(assessment={"computation": "succeeded", "checks": {"balance": "pass"}, "required_checks": ["balance"], "conditions_unmet": []})
    s = a.accept_result(a.start_run(_state(), ID), weak, REQ)                       # 서버 계약은 residual도 필수인데 응답에 없다
    assert s["phase"] == "needs_review" and s["eligible"] is False
    for checks in ({}, {"balance": "pass", "residual": "not_run"}, {"balance": "pass", "residual": "pass", "extra": "fail"}):
        r = _res(assessment={"computation": "succeeded", "checks": checks, "required_checks": ["balance"], "conditions_unmet": []})
        assert a.accept_result(a.start_run(_state(), ID), r, REQ)["eligible"] is False
    assert a.accept_result(a.start_run(_state(), ID), _res(), [])["eligible"] is False   # 필수 목록이 비어 있으면 채택 불가


def test_unmet_conditions_block_eligibility():
    r = _res(assessment={"computation": "succeeded", "checks": {"balance": "pass", "residual": "pass"}, "required_checks": REQ, "conditions_unmet": ["material_range_unverified"]})
    assert a.accept_result(a.start_run(_state(), ID), r, REQ)["phase"] == "needs_review"


def test_problem_revision_is_checked_separately_from_geometry():
    s = a.accept_result(a.start_run(_state(), ID), _res(problem_revision="q2"), REQ)
    assert s["phase"] == "failed" and s["error"] == "problem_revision_mismatch" and s["eligible"] is False and s["result"] is None
    s = a.accept_result(a.start_run(_state(), ID), _res(geometry_revision="g9"), REQ)
    assert s["error"] == "geometry_revision_mismatch"


def test_late_result_after_revision_change_is_history_only():
    s = a.start_run(_state(), ID)
    s = a.change_revision(s, problem_revision="q2")                                 # 실행 중 조건 변경
    s = a.accept_result(s, _res(), REQ)
    assert s["phase"] == "superseded" and s["eligible"] is False and s["result"] is None and len(s["history"]) == 1


def test_changing_conditions_marks_existing_result_stale_not_deleted():
    s = a.accept_result(a.start_run(_state(), ID), _res(), REQ)
    s = a.change_revision(s, problem_revision="q2")
    assert s["phase"] == "stale" and s["eligible"] is False and s["previous"]["run_id"] == "r1"


def test_wrong_identity_rejected_without_touching_active_run():
    s = a.start_run(_state(), ID)
    s = a.accept_result(s, _res(caller_ref="other"), REQ)
    assert s["rejected"][0]["reason"] == "identity_mismatch" and s["phase"] == "running" and s["active"] is not None
    s = a.accept_result(s, _res(run="rX"), REQ)
    assert s["rejected"][-1]["reason"] == "identity_mismatch"


def test_duplicate_and_after_cancel_responses_do_not_overwrite():
    s = a.accept_result(a.start_run(_state(), ID), _res(), REQ)
    s = a.accept_result(s, _res(), REQ)                                             # 중복 응답
    assert s["phase"] == "ready" and s["rejected"][-1]["reason"] == "duplicate_response"
    c = a.cancel_run(a.start_run(_state(), {**ID, "run_id": "r5"}))
    c = a.accept_result(c, _res(run="r5"), REQ)                                    # 취소 직전에 끝난 응답
    assert c["phase"] == "cancelled" and c["eligible"] is False and c["result"] is None and len(c["history"]) == 1


def test_run_id_and_revisions_are_required_from_server_acceptance():
    for k in ("run_id", "caller_ref", "geometry_revision", "problem_revision"):
        bad = dict(ID)
        bad.pop(k)
        with pytest.raises(a.StateError):
            a.start_run(_state(), bad)


def test_reopen_trusts_ledger_hash_and_call_counters_not_client_flags():
    rec = {"manifest_sha256": "m" * 64, "result": _res(), "hash_verified": True, "engine_calls": 0}      # 클라이언트 표시값은 무시된다
    s = a.reopen_verified(_state(), rec, "m" * 64, 7, 7, REQ)
    assert s["phase"] == "ready" and s["eligible"] is True
    with pytest.raises(a.StateError, match="unverified_bundle"):
        a.reopen_verified(_state(), rec, "z" * 64, 7, 7, REQ)                       # 원장 해시와 다르면 거절
    with pytest.raises(a.StateError, match="engine_called"):
        a.reopen_verified(_state(), rec, "m" * 64, 7, 8, REQ)                       # 읽는 동안 엔진 호출 기록이 늘면 거절
    with pytest.raises(a.StateError, match="saved_revision_mismatch"):
        a.reopen_verified(a.new_state("p/1", "g1", "q2"), rec, "m" * 64, 7, 7, REQ)


def test_selection_requires_bound_current_revision():
    assert a.require_selection({"status": "bound", "revision": "g1", "target": "face:3"}, "g1") == "face:3"
    for sel in ({"status": "needs_reselection", "revision": "g1"}, {"status": "bound", "revision": "g0", "target": "x"}, None):
        with pytest.raises(a.StateError):
            a.require_selection(sel, "g1")

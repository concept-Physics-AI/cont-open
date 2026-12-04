"""해석 실행 상태 규칙(순수 함수). 첨부 참고 구현 `analysis_state.mjs`의 규칙을 제품 계약에 맞게 보강해 옮긴 것이다.

참고 구현에서 바꾼 점(정적 검토로 찾은 것을 시험으로 고정):
- 새 실행 접수는 이전 판정(eligible)·오류·거절 목록을 **명시적으로 초기화**한다(이전 성공이 새 실행에 남지 않게). 이전 성공 결과는 `previous`에 이력으로 보존한다.
- run_id는 서버의 접수 응답에서 받은 값만 받는다(프런트가 선점하지 않는다). 멱등 요청 ID(request_id)와 구분한다.
- 문제 개정(problem_revision)을 형상 개정(geometry_revision)과 따로 대조한다. 조건만 바뀌면 형상 개정이 같아도 문제 개정이 달라야 한다.
- 필수 검사 목록은 **신뢰된 서버 계약**(trusted_required)에서 받는다. 응답이 스스로 적은 required_checks로 기준을 낮출 수 없다.
- 취소·실패·개정 불일치·superseded에서 채택 가능 상태(eligible)를 끈다. 이미 끝난 실행에 늦게 도착한 응답·중복 응답은 현재 화면을 덮지 않고 이력/거절 기록에만 남는다.
- 재열기는 클라이언트가 보낸 hash_verified·engine_calls 값을 믿지 않는다. 프로젝트 원장이 보관한 manifest 해시와 서버의 엔진 호출 기록 전후 값으로 판정한다.

이 모듈은 네트워크·저장을 하지 않는다. 화면·route 연결은 별도 작업이며, 이 모듈이 연결되었다는 뜻이 아니다.
"""
from __future__ import annotations

from typing import Any, Mapping

IDENTITY = ("run_id", "caller_ref", "geometry_revision", "problem_revision")


class StateError(ValueError):
    pass


def new_state(current_caller_ref: str, current_geometry_revision: str, current_problem_revision: str) -> dict[str, Any]:
    return {"current_caller_ref": current_caller_ref, "current_geometry_revision": current_geometry_revision, "current_problem_revision": current_problem_revision,
            "phase": "idle", "active": None, "result": None, "eligible": False, "error": None, "rejected": [], "history": [], "previous": None, "settled_runs": []}


def start_run(state: Mapping[str, Any], accepted: Mapping[str, Any]) -> dict[str, Any]:
    """서버의 실행 접수 응답(run_id 포함)을 받은 뒤 호출한다. 이전 판정·오류를 지운다."""
    for k in IDENTITY:
        if not isinstance(accepted.get(k), str) or not accepted[k]:
            raise StateError("missing_" + k)
    prev = state.get("result") if state.get("phase") in ("ready", "needs_review") else state.get("previous")
    s = dict(state)
    s.update({"active": {k: accepted[k] for k in IDENTITY}, "phase": "running", "result": None, "eligible": False, "error": None, "rejected": [], "previous": prev})
    return s


def _eligible(assessment: Mapping[str, Any] | None, trusted_required: list[str]) -> bool:
    if not trusted_required or not isinstance(assessment, Mapping):
        return False
    checks = assessment.get("checks")
    if assessment.get("computation") != "succeeded" or not isinstance(checks, Mapping):
        return False
    if not all(checks.get(k) == "pass" for k in trusted_required):                 # 필수 검사는 서버 계약 기준. 누락·미실행은 통과가 아니다
        return False
    if not all(v in ("pass", "not_run") for v in checks.values()):                  # 필수가 아닌 검사의 실패도 채택을 막는다
        return False
    unmet = assessment.get("conditions_unmet")
    return isinstance(unmet, list) and not unmet


def _settle(s: dict[str, Any], run_id: str) -> None:
    s["settled_runs"] = list(s.get("settled_runs", [])) + [run_id]


def accept_result(state: Mapping[str, Any], result: Mapping[str, Any], trusted_required: list[str]) -> dict[str, Any]:
    s = dict(state)
    rid = result.get("run_id")
    act = s.get("active")
    if rid in s.get("settled_runs", []) or act is None or s.get("phase") != "running":
        # 이미 끝났거나 취소된 실행의 늦은·중복 응답: 현재 화면을 바꾸지 않고 이력에만 둔다
        reason = "duplicate_response" if rid in s.get("settled_runs", []) else "late_or_unexpected"
        s["rejected"] = list(s.get("rejected", [])) + [{"reason": reason, "run_id": rid}]
        if reason == "late_or_unexpected":
            s["history"] = list(s.get("history", [])) + [dict(result)]
        return s
    if rid != act["run_id"] or result.get("caller_ref") != act["caller_ref"]:
        s["rejected"] = list(s.get("rejected", [])) + [{"reason": "identity_mismatch", "run_id": rid}]
        return s
    _settle(s, rid)
    s["active"] = None
    if result.get("geometry_revision") != act["geometry_revision"]:
        s.update({"phase": "failed", "error": "geometry_revision_mismatch", "eligible": False, "result": None})
        return s
    if result.get("problem_revision") != act["problem_revision"]:
        s.update({"phase": "failed", "error": "problem_revision_mismatch", "eligible": False, "result": None})
        return s
    if (s["current_geometry_revision"] != act["geometry_revision"] or s["current_problem_revision"] != act["problem_revision"] or s["current_caller_ref"] != act["caller_ref"]):
        s.update({"phase": "superseded", "eligible": False, "result": None, "history": list(s.get("history", [])) + [dict(result)]})   # 완료는 이력으로만. 현재 결과를 덮지 않는다
        return s
    ok = _eligible(result.get("assessment"), trusted_required)
    s.update({"phase": "ready" if ok else "needs_review", "result": dict(result), "eligible": ok, "error": None})
    return s


def cancel_run(state: Mapping[str, Any]) -> dict[str, Any]:
    s = dict(state)
    s.update({"phase": "cancelled", "eligible": False, "result": None, "error": None})
    return s


def fail_run(state: Mapping[str, Any], error: str) -> dict[str, Any]:
    s = dict(state)
    if s.get("active"):
        _settle(s, s["active"]["run_id"])
    s.update({"phase": "failed", "active": None, "eligible": False, "result": None, "error": str(error)[:200]})
    return s


def change_revision(state: Mapping[str, Any], caller_ref: str | None = None, geometry_revision: str | None = None, problem_revision: str | None = None) -> dict[str, Any]:
    """사용자가 개정·조건을 바꿨다. 진행 중 실행이 있으면 그 완료는 superseded 이력으로만 남는다."""
    s = dict(state)
    if caller_ref:
        s["current_caller_ref"] = caller_ref
    if geometry_revision:
        s["current_geometry_revision"] = geometry_revision
    if problem_revision:
        s["current_problem_revision"] = problem_revision
    if s.get("phase") in ("ready", "needs_review"):
        s["previous"], s["result"], s["eligible"], s["phase"] = s.get("result"), None, False, "stale"      # 이전 결과는 현재 조건과 맞지 않는다(보존만)
    return s


def reopen_verified(state: Mapping[str, Any], record: Mapping[str, Any], ledger_manifest_sha256: str, engine_calls_before: int, engine_calls_after: int,
                    trusted_required: list[str]) -> dict[str, Any]:
    """저장 결과 재열기. 신뢰 근거는 (1) 프로젝트 원장이 보관한 manifest 해시와 기록의 해시 일치, (2) 서버 엔진 호출 기록이 읽기 전후 같음.
    클라이언트가 보낸 hash_verified·engine_calls 표시값은 입력으로 받지 않는다."""
    if not ledger_manifest_sha256 or record.get("manifest_sha256") != ledger_manifest_sha256:
        raise StateError("unverified_bundle")
    if engine_calls_after != engine_calls_before:
        raise StateError("engine_called_during_reopen")
    for k, cur in (("caller_ref", state["current_caller_ref"]), ("geometry_revision", state["current_geometry_revision"]), ("problem_revision", state["current_problem_revision"])):
        if record.get("result", {}).get(k) != cur:
            raise StateError("saved_revision_mismatch")
    res = record["result"]
    ok = _eligible(res.get("assessment"), trusted_required)
    s = dict(state)
    s.update({"phase": "ready" if ok else "needs_review", "result": dict(res), "eligible": ok, "error": None, "active": None})
    return s


def require_selection(selection: Mapping[str, Any] | None, geometry_revision: str) -> Any:
    if not selection or selection.get("status") != "bound" or selection.get("revision") != geometry_revision or not selection.get("target"):
        raise StateError("selection_needs_review")
    return selection["target"]

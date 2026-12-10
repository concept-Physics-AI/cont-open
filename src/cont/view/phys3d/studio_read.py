"""Studio가 Physics 세션의 변경 내용과 계산 결과를 ID·개정·해시로 읽는 서버 쪽 읽기 어댑터 (공유 상태 연결 U6, 설계 D3).

D3: 같은 PC 파일 읽기(`ref_reader`)는 그대로 두고, Studio → Physics 서버 GET(`GET /api/link/session`)을 호환되게 덧붙인다. 둘은 같은 함수 `read_for_studio`를 쓰므로 답이 같다.
- 읽기 전용: 계산·모형 호출·저장·산출물 쓰기를 하지 않는다. 세션·결과를 고치거나 대신 만들지 않는다.
- 프로젝트 접근 검사: 요청의 프로젝트 ID가 세션의 `link.project_id`와 같아야만 내용을 돌려준다. link가 없는 세션·다른 프로젝트의 세션은 거절한다(내용을 싣지 않는다).
- 상태는 `ref_reader`와 같은 낱말(ok · stale · hash_mismatch · missing · rejected · bad_ref · unreadable · unsupported_schema)이다. 결과는 역할(current 등)별로 따로 상태를 담는다.
"""
from __future__ import annotations

from typing import Any, Mapping

from cont.view.phys3d import fem_store, ref_reader as rr

_ROLES = ("current", "current_prior", "prev", "compare")
HTTP = {rr.OK: 200, rr.STALE: 200, rr.UNVERIFIED: 200, rr.BAD_REF: 400, rr.REJECTED: 403, rr.MISSING: 404, rr.HASH_MISMATCH: 409, rr.UNREADABLE: 422, rr.UNSUPPORTED: 422}


def _result_summary(ptr: Mapping[str, Any], include_payload: bool) -> dict[str, Any]:
    st, b = fem_store.read({"run_id": ptr.get("run_id"), "sha256": ptr.get("sha256")})
    out: dict[str, Any] = {"status": st, "run_id": ptr.get("run_id"), "result_id": ptr.get("result_id"), "sha256": ptr.get("sha256")}
    if st != "ok" or b is None:
        return out
    pl = b.get("payload") or {}
    d = ((pl.get("results") or {}).get("deflection") or {})
    out.update({"kind": b.get("kind"), "role": b.get("role"), "conditions": b.get("conditions"), "units": b.get("units"), "calculated_at": b.get("calculated_at"), "headline": b.get("headline"),
                "calc_mode": b.get("calc_mode"), "cad_version": b.get("cad_version"), "payload_sha256": b.get("payload_sha256"), "validation": b.get("validation"),
                "summary": {"max_deflection_mm": d.get("max_mm"), "max_at_x_mm": d.get("max_at_x_mm"), "method": (pl.get("provenance") or {}).get("method")}})
    if include_payload:
        out["payload"] = pl
    return out


def read_for_studio(project_id: str, session_id: str, *, revision: int | None = None, sha256: str | None = None, result_sha256: str | None = None,
                    include_payload: bool = False) -> dict[str, Any]:
    """Physics 세션 하나의 입력 조건 변경 내용·보류 항목·결과를 Studio가 읽는 모양으로 돌려준다.
    revision·sha256: 세션 개정과 세션 파일 해시(주면 맞아야 한다). result_sha256: 결과 산출물 해시(주면 세션이 가진 어떤 역할의 결과와 같아야 한다)."""
    if not isinstance(project_id, str) or not rr._PROJECT.match(project_id) or rr._bad_sha(result_sha256):
        return {"status": rr.BAD_REF, "reason": "프로젝트 ID 또는 결과 해시의 형식이 맞지 않습니다"}
    got = rr.read_session(session_id, revision=revision, sha256=sha256, include_state=True)
    if got["status"] not in (rr.OK, rr.STALE):
        return {"status": got["status"], "reason": got.get("reason"), **{k: got[k] for k in ("id", "revision", "session_sha256") if k in got}}
    lk = got.get("link") or {}
    if lk.get("project_id") != project_id:                              # 프로젝트 접근 검사: 내용을 싣지 않고 거절
        return {"status": rr.REJECTED, "reason": "이 세션은 요청한 프로젝트에 연결되어 있지 않아 읽을 수 없습니다"}
    refs = got.get("result_refs") or {}
    if result_sha256 is not None and result_sha256 not in {q.get("sha256") for q in refs.values()}:
        return {"status": rr.HASH_MISMATCH, "reason": "요청한 결과 해시가 이 세션이 가진 결과와 다릅니다", "id": got["id"], "revision": got["revision"]}
    results = {r: _result_summary(refs[r], include_payload) for r in _ROLES if isinstance(refs.get(r), dict)}
    sv = got.get("state_view") or {}
    return {"status": got["status"], "reason": got.get("reason"), "id": got["id"], "revision": got["revision"], "session_sha256": got["session_sha256"], "saved_at": got.get("saved_at"),
            "project_id": project_id, "link": lk, "state_kind": got.get("state_kind"),
            "conditions": {"params": sv.get("params"), "sources": sv.get("sources"), "pending": sv.get("link_pending")},
            "messages": sv.get("messages"), "results": results, "read_only": True}


def handle_get(query: Mapping[str, list[str]]) -> tuple[int, dict[str, Any]]:
    """`GET /api/link/session?project=prj-001&id=<세션>&revision=N&sha256=…&result_sha256=…&payload=1` 의 처리. (HTTP 코드, JSON)."""
    def one(k: str) -> str | None:
        v = (query.get(k) or [None])[0]
        return v or None
    rev = one("revision")
    if rev is not None and not rev.isdigit():
        return 400, {"status": rr.BAD_REF, "reason": "revision은 0 이상의 정수여야 합니다"}
    out = read_for_studio(one("project") or "", one("id") or "", revision=int(rev) if rev is not None else None, sha256=one("sha256"), result_sha256=one("result_sha256"),
                          include_payload=one("payload") == "1")
    return HTTP.get(out["status"], 200), out

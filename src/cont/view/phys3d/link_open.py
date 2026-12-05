"""Studio 보 → Physics 열기 (서버 쪽). 시드를 변환·검증하고(beam_link.convert_seed), 사용자가 명시적으로 확정한 값만 세션으로 만든다.

- preview: 아무것도 쓰지 않는다. 변환 결과(입력별 확정/확인 필요/없음)와 계산 허용 여부만 돌려준다.
- start: 사용자가 보낸 set·confirm을 적용한 뒤 세션을 저장한다(새 세션 하나). 계산·모형 호출은 하지 않는다.
Studio 결과·프로젝트는 읽기만 한다(ref_reader). 거절된 변환(다른 프로젝트·해시 불일치·지원하지 않는 지지 등)은 세션을 만들지 않는다.
"""
from __future__ import annotations

from typing import Any

from cont.view.phys3d import beam_link, session


def handle(body: Any) -> tuple[int, dict[str, Any]]:
    if not isinstance(body, dict) or body.get("mode") not in ("preview", "start"):
        return 400, {"error": "mode는 preview 또는 start여야 합니다"}
    project = body.get("project")
    if not isinstance(project, str) or not project:
        return 400, {"error": "project가 필요합니다"}
    conv = beam_link.convert_seed(body.get("seed"), project_id=project)
    if conv["status"] == beam_link.REJECTED:
        return 200, {"mode": body["mode"], "opened": False, "conversion": conv}
    state = conv["session_state"]
    req = {k: body[k] for k in ("set", "confirm") if k in body and body[k]}
    try:
        if req:
            state = beam_link.apply_condition_change(state, req)
    except beam_link.BeamLinkError as e:
        return 200, {"mode": body["mode"], "opened": False, "conversion": conv, "change_error": str(e)}
    allowed, reasons = beam_link.compute_allowed(state)
    out: dict[str, Any] = {"mode": body["mode"], "opened": False, "conversion": conv, "state_preview": {"params": state["params"]["beam"], "sources": state["sources"], "link_pending": state["link_pending"]},
                           "compute_allowed": allowed, "compute_blocked_reasons": reasons}
    if body["mode"] == "start":
        if not allowed:
            out["change_error"] = "확인이 끝나지 않아 열지 않았습니다: " + "; ".join(reasons)
            return 200, out
        try:
            saved = session.save(state)
        except session.SessionError as e:
            return 200, {**out, "change_error": str(e)}
        out.update(opened=True, session={"id": saved["id"], "revision": saved["revision"], "sha256": saved["sha256"]})
        try:                                                  # 열린 세션을 이 프로젝트의 검토로 담는다(계산하지 않음). 담지 못해도 열기는 그대로 성공이다
            from cont.view.phys3d import reviews
            n = len(reviews.list_reviews(project)["reviews"])
            out["review"] = reviews.add(project, saved["id"], "검토 %d" % (n + 1))["review"]
        except (reviews.ReviewError, ValueError) as e:
            out["review_note"] = "검토 목록에 담지 못했습니다: %s" % e
    return 200, out

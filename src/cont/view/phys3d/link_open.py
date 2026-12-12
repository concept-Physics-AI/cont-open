"""Studio 보 → Physics 열기 (서버 쪽). 시드를 변환·검증하고(beam_link.convert_seed), 사용자가 명시적으로 확정한 값만 세션으로 만든다.

- preview: 아무것도 쓰지 않는다. 변환 결과(입력별 확정/확인 필요/없음)와 계산 허용 여부, 같은 결과로 이미 확인을 끝낸 세션(resume)을 돌려준다.
- start: 사용자가 보낸 set·confirm을 적용한 뒤 세션을 저장한다(새 세션 하나). 계산·모형 호출은 하지 않는다.
Studio 결과·프로젝트는 읽기만 한다(ref_reader). 거절된 변환(다른 프로젝트·해시 불일치·지원하지 않는 지지 등)은 세션을 만들지 않는다.
"""
from __future__ import annotations

from typing import Any

from cont.view.phys3d import beam_link, session


def resumable(project: str, conv: dict[str, Any]) -> list[dict[str, Any]]:
    """이 Studio 결과(같은 프로젝트·대상·결과 ID·version·해시)로 이미 열어 확인을 끝낸 세션들. 읽기만 한다.
    이 프로젝트의 검토 목록에 담긴 세션만 본다(최근 세션이라는 이유로 다른 프로젝트·개정의 세션을 고르지 않는다).
    changed: 확인을 끝낸 순간의 값(link.confirmed)에서 달라진 항목. 그 기록이 없는 예전 세션은 Studio 기록에서 온 값만 견주고,
    견줄 기준이 없는 항목(탄성계수 등)을 unknown에 적는다(자동으로 이어 열지 않고 현재 값을 보여 준 뒤 고르게 한다)."""
    from cont.view.phys3d import reviews
    want, tid = conv["link"].get("studio_result"), (conv["link"].get("world") or {}).get("target_id")
    try:
        rows = reviews.list_reviews(project)["reviews"]
    except (reviews.ReviewError, ValueError):
        return []
    out = []
    for r in rows:
        st = session.read_state(r.get("session_id") or "")
        lk = (st or {}).get("link") or {}
        if not st or st.get("kind") != "beam" or lk.get("project_id") != project or not want or lk.get("studio_result") != want or (lk.get("world") or {}).get("target_id") != tid:
            continue
        if "link_pending" not in st or not beam_link.compute_allowed(st)[0]:
            continue                                                   # 확인이 끝나지 않은 세션은 이어 열 후보가 아니다
        p = ((st.get("params") or {}).get("beam") or {})
        inp = conv["inputs"]
        keys = beam_link.DIM_KEYS + ("e_mpa",)
        base = lk.get("confirmed")                                     # 확인을 끝낸 순간의 값(이 기록이 생기기 전에 연 세션에는 없다)
        if base:
            changed = [k for k in keys if not beam_link._same(p.get(k), base.get(k))]
        else:                                                          # 기준이 Studio 기록뿐이다: Studio에 없던 값(탄성계수 등)은 그대로인지 알 수 없다
            changed = [k for k in beam_link.DIM_KEYS if inp[k]["status"] == beam_link.FROM_STUDIO and not beam_link._same(p.get(k), inp[k]["value"])]
        unknown = [] if base else [k for k in keys if inp[k]["status"] != beam_link.FROM_STUDIO]
        out.append({"id": r["session_id"], "name": r.get("name"), "params": {k: p.get(k) for k in beam_link.DIM_KEYS + ("e_mpa",)}, "changed": changed, "unknown": unknown, "units": {k: beam_link.UNITS[k] for k in keys},
                    "has_result": bool((st.get("result_refs") or {}).get("current"))})
    return out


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
    if body["mode"] == "preview":
        out["resume"] = resumable(project, conv)
    if body["mode"] == "start":
        if not allowed:
            out["change_error"] = "확인이 끝나지 않아 열지 않았습니다: " + "; ".join(reasons)
            return 200, out
        state["link"] = {**state["link"], "confirmed": {k: state["params"]["beam"][k] for k in beam_link.DIM_KEYS + ("e_mpa",)}}   # 확인을 끝낸 순간의 값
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

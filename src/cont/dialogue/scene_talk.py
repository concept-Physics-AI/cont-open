"""장면 대화의 말하기 쪽(GF03): 답변·확인 질문·미지원 알림의 문장을 **코드가** 실제 상태에서 만든다.

LLM은 {"answer":{topic, ref}} / {"clarify":{candidates}} / {"unsupported":{reason}} 중 하나를 고르기만 하고 문장을 쓰지 않는다.
숫자·이름은 모두 명세와 보기 상태에서 읽는다. 값은 설명용 치수이며 계산·측정 결과가 아니다(명세의 dimension_status).
"""
from __future__ import annotations

from typing import Any, Mapping

from cont.objspec import ObjectSpec, ObjectSpecError, ViewState, select

TOPICS = ("parts", "part_info", "selection", "stages", "camera", "duration", "units", "last_image")
REASONS = ("undo", "no_physics_value", "other")
MAX_ROUNDS = 2                       # 같은 요청에 대한 확인 질문은 두 번까지. 그래도 정해지지 않으면 취소한다

_UNSUPPORTED = {
    "undo": "되돌리기·취소는 지원하지 않습니다. 원하는 값을 말씀해 주시면 그 값으로 고칩니다. 아무것도 바꾸지 않았습니다.",
    "no_physics_value": "이 장면에는 계산·측정 결과가 연결되어 있지 않아 온도·응력·변형 같은 물리 수치를 답할 수 없습니다(수치를 지어내지 않습니다). 아무것도 바꾸지 않았습니다.",
    "other": "지원하지 않는 요청입니다. 아무것도 바꾸지 않았습니다.",
}


def unsupported_reply(reason: str) -> str:
    return _UNSUPPORTED[reason if reason in _UNSUPPORTED else "other"]


def _part_line(spec: ObjectSpec, pid: str) -> str:
    p = spec.part(pid)
    q = p.part
    inner = f", 안쪽 반지름 {q.inner}" if q.inner else ""
    return (f"{q.name}({pid}, 층 {p.layer or '-'}): 아래면 {q.z0}~윗면 {q.z1} mm(두께 {round(q.z1 - q.z0, 6)} mm), 바깥 반지름 {q.outer}{inner} mm")


def answer(topic: str, ref: str, spec: ObjectSpec, view: ViewState, selection: tuple[str, ...], duration: float,
           last_image: Mapping[str, Any] | None) -> str:
    """질문 종류에 맞는 답을 실제 상태로 만든다. 모르는 종류·가리킬 수 없는 참조는 ValueError(ObjectSpecError 포함)."""
    note = f"(치수 출처: {spec.dimension_status}, 설명용 값이며 계산·측정 결과가 아닙니다)"
    if topic == "parts":
        rows = [f"- {p.part.name}({p.id}, 층 {p.layer or '-'})" for p in spec.parts]
        return f"현재 장면의 부품은 {len(spec.parts)}개입니다.\n" + "\n".join(rows)
    if topic == "part_info":
        if not ref:
            raise ValueError("부품 정보 질문에 대상이 없습니다")
        ids = select(spec, ref).parts                                   # 여러 부품을 가리키면 모두 보여 준다
        return "\n".join(_part_line(spec, i) for i in ids) + "\n" + note
    if topic == "selection":
        if not selection:
            return "현재 선택된 부품이 없습니다."
        return "현재 선택: " + ", ".join(f"{spec.part(i).part.name}({i})" for i in selection)
    if topic == "stages":
        rows = [f"- {i + 1}. {s.name}({s.id}): 재생 속도 {view.speed_of(s.id)}배" for i, s in enumerate(spec.stages)]
        return f"단계는 {len(spec.stages)}개입니다(설명용 단계 순서).\n" + "\n".join(rows)
    if topic == "camera":
        return f"카메라: 방위각 {view.azimuth}°, 고도 {view.elevation}°, 거리 배율 {view.distance}"
    if topic == "duration":
        return f"전체 설명용 재생 시간은 {duration:.1f}초입니다(설명용이며 물리 시간이 아닙니다)."
    if topic == "units":
        return f"단위: 길이 mm, 각도 deg, 시간 s(설명용). {note}"
    if topic == "last_image":
        if not last_image:
            return "아직 만든 설명 이미지가 없습니다."
        real = last_image.get("real")
        return (f"마지막 이미지: 단계 {last_image.get('stage') or '-'}, " + ("실제 모델이 만든 그림입니다." if real else "테스트 모드의 자리표시 그림이며 실제 생성이 아닙니다(AI 이미지 모델 미호출)."))
    raise ValueError(f"지원하지 않는 질문 종류: {topic}")


def clarify_reply(original: str, spec: ObjectSpec, candidates: tuple[str, ...], round_no: int) -> str:
    cands = ", ".join(f"{spec.part(i).part.name}({i})" for i in candidates)
    return (f"'{original[:80]}' 요청이 가리키는 부품이 하나로 정해지지 않습니다. 후보: {cands}. 어느 쪽인가요? "
            f"(확인 전에는 아무것도 바꾸지 않았습니다. 확인 {round_no}/{MAX_ROUNDS})")


def check_candidates(spec: ObjectSpec, candidates: Any) -> tuple[str, ...]:
    """LLM이 낸 후보가 명세에 있는 서로 다른 부품 둘 이상인지 확인한다."""
    if not isinstance(candidates, list) or not all(isinstance(c, str) for c in candidates):
        raise ValueError("후보는 부품 ID 목록이어야 합니다")
    ids = tuple(dict.fromkeys(candidates))
    unknown = [c for c in ids if c not in spec.part_ids]
    if unknown or len(ids) < 2:
        raise ValueError("후보가 명세에 없거나 둘 미만입니다" + (f": {unknown}" if unknown else ""))
    return ids


def candidates_cover(spec: ObjectSpec, plan_steps: list[tuple[str, Mapping[str, Any]]], candidates: tuple[str, ...],
                     selection: tuple[str, ...], select_region_fn: Any) -> str:
    """확인 질문 뒤의 계획이 후보 안의 부품만 고르는지 본다. 어긋나면 이유 글, 괜찮으면 빈 글."""
    allowed = set(candidates)
    picked = False
    for tool, args in plan_steps:
        try:
            if tool == "select_part":
                got = set(select(spec, args.get("ref", "")).parts)
            elif tool == "select_region":
                got = set(select_region_fn(spec, tuple(float(x) for x in args.get("rect", []))).parts)
            else:
                continue
        except (ObjectSpecError, ValueError, TypeError):
            continue                                                   # 가리킬 수 없는 참조는 실행 때 실패해 되돌려진다
        picked = True
        if not got <= allowed:
            return f"확인한 후보({', '.join(candidates)}) 밖의 부품을 고르는 계획입니다"
    if not picked and any(t == "edit_part" for t, _ in plan_steps) and not set(selection) <= allowed:
        return "후보를 고르지 않고 후보 밖의 선택을 고치는 계획입니다"
    return ""

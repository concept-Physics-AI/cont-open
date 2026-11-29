"""FLUX 변경 의존 규칙(순수 함수). 무엇이 바뀌면 어떤 결과를 다시 계산·갱신하는지 정한다.

- 입력: 변경 diff 하나({"kind", "before", "after"})와 결과 참조 목록({"id", "kind", "input_fingerprint", ...}).
- 출력: 결과마다 reuse / recompute / stale_keep 결정과 이유, 입력 지문, 의존 버전.
- 이전 결과는 지우지 않는다. 다시 계산하는 결과의 옛 값은 '이전 조건 결과'(previous_conditions)로 남기고 stale 이유를 적는다.
- 잔차가 작다는 이유로 stale을 풀거나 재검토를 건너뛰지 않는다 (이 모듈은 잔차 크기를 입력으로 받지 않는다).
- 파일·저장소·시계에 접근하지 않는다. 규칙표는 이 파일 한 곳에만 있다.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping, Sequence

RULES_VERSION = "flux-deps-1"
REUSE, RECOMPUTE, STALE_KEEP = "reuse", "recompute", "stale_keep"

# 결과 종류 (참조의 kind)
VIEW_KINDS = ("view", "thumbnail", "related_video")
RESULT_KINDS = ("geometry", "calc", "graph", "field_color", "residual", "video", "observation_compare", "image", "preview") + VIEW_KINDS

# 변경 종류 → 다시 갱신할 결과 종류. 목록에 없는 결과 종류는 재사용한다.
CHANGE_RULES: dict[str, dict[str, Any]] = {
    "camera": {"recompute": ("view", "thumbnail", "related_video"), "why": "카메라·선택·표시 배율은 보는 방법만 바꾼다. 물리 계산은 다시 하지 않는다"},
    "selection": {"recompute": ("view", "thumbnail", "related_video"), "why": "선택은 보는 방법만 바꾼다"},
    "display_scale": {"recompute": ("view", "thumbnail", "related_video"), "why": "표시 배율은 보는 방법만 바꾼다"},
    "load_n": {"recompute": ("calc", "graph", "field_color", "residual", "observation_compare", "video", "view", "thumbnail", "related_video"),
               "why": "하중이 바뀌면 같은 형상으로 계산이 달라진다. 기본 형상은 그대로 쓴다"},
    "youngs_modulus": {"recompute": ("calc", "graph", "field_color", "residual", "observation_compare", "video", "view", "thumbnail", "related_video"),
                       "why": "탄성계수가 바뀌면 같은 형상으로 계산이 달라진다. 기본 형상은 그대로 쓴다"},
    "length": {"recompute": ("geometry", "calc", "graph", "field_color", "residual", "observation_compare", "video", "view", "thumbnail", "related_video"),
               "why": "길이가 바뀌면 형상과 계산이 모두 달라진다"},
    "section": {"recompute": ("geometry", "calc", "graph", "field_color", "residual", "observation_compare", "video", "view", "thumbnail", "related_video"),
                "why": "단면이 바뀌면 형상과 계산이 모두 달라진다"},
    "observation_file": {"recompute": ("observation_compare", "residual", "graph", "view", "thumbnail"),
                         "why": "관측 파일이 바뀌면 비교와 잔차만 다시 한다. 입력이 같은 물리 계산은 재사용한다"},
    "time_alignment": {"recompute": ("observation_compare", "residual", "graph", "view", "thumbnail"),
                       "why": "시간 정렬이 바뀌면 비교와 잔차만 다시 한다. 입력이 같은 물리 계산은 재사용한다"},
    "material_appearance": {"recompute": ("image", "preview", "view", "thumbnail", "related_video"), "why": "재질 외관(색·질감)은 계산에 쓰이지 않는다"},
    "material_property": {"recompute": ("calc", "graph", "field_color", "residual", "observation_compare", "video", "view", "thumbnail", "related_video"),
                          "why": "물성(밀도·탄성 등)은 계산 입력이다. 영향받는 계산을 갱신한다"},
    "image_style": {"recompute": ("image", "preview"), "why": "이미지 스타일은 해당 이미지·미리보기에만 쓰인다"},
}
UNKNOWN_WHY = "의존 관계를 알 수 없는 변경이라 관련 결과 전체를 다시 검토한다"


def fingerprint(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":")).encode("utf-8")).hexdigest()[:16]


def _diff_ok(diff: Any) -> bool:
    return isinstance(diff, Mapping) and isinstance(diff.get("kind"), str) and bool(diff["kind"]) and "before" in diff and "after" in diff


def decide(diff: Mapping[str, Any], results: Sequence[Mapping[str, Any]], *, dependency_versions: Mapping[str, str] | None = None) -> dict[str, Any]:
    """변경 diff와 결과 참조 목록으로 결과별 결정을 낸다. 입력을 고치지 않는다."""
    versions = dict(dependency_versions or {})
    versions.setdefault("rules", RULES_VERSION)
    if not _diff_ok(diff):
        kind, widened, rule = "unknown", True, None
        why_change = "변경 내용({kind, before, after})이 올바르지 않아 " + UNKNOWN_WHY
    else:
        kind = str(diff["kind"])
        rule = CHANGE_RULES.get(kind)
        widened = rule is None
        why_change = UNKNOWN_WHY if widened else rule["why"]
        if not widened and diff["before"] == diff["after"]:
            # 값이 같으면 바뀐 것이 없다. 그래도 재사용 이유에 지문을 남긴다.
            rule = {"recompute": (), "why": "변경 전후 값이 같다"}
            why_change = rule["why"]
    out, counts = [], {REUSE: 0, RECOMPUTE: 0, STALE_KEEP: 0}
    for r in results:
        rid, rkind = str(r.get("id", "")), str(r.get("kind", ""))
        fp = str(r.get("input_fingerprint", ""))
        if widened:
            action, reason = RECOMPUTE, f"{UNKNOWN_WHY}: 종류 '{kind[:30]}'"
        elif rkind in rule["recompute"]:
            action, reason = RECOMPUTE, f"{kind} 변경: {rule['why']}"
        elif rkind in RESULT_KINDS:
            action, reason = REUSE, f"{kind} 변경이 이 결과의 입력이 아니다. 입력 지문이 같으면 재사용한다"
        else:
            action, reason = RECOMPUTE, f"결과 종류 '{rkind[:30]}'의 의존 관계를 알 수 없어 다시 검토한다"
        if action == REUSE and not fp:
            action, reason = RECOMPUTE, "입력 지문이 없어 같은 입력인지 확인할 수 없다. 다시 검토한다"
        if action == REUSE and r.get("stale"):
            # 이미 stale인 결과는 이번 변경과 무관해도 자동으로 풀지 않는다 (잔차가 작아도 마찬가지)
            action, reason = STALE_KEEP, "이전 조건의 결과로 이미 stale 표시되어 있다. 같은 조건으로 다시 계산하기 전에는 풀지 않는다"
        item: dict[str, Any] = {"id": rid, "kind": rkind, "action": action, "reason": reason, "input_fingerprint": fp,
                                "dependency_versions": versions, "validity": "valid" if action == REUSE else "stale_until_recomputed"}
        if action in (RECOMPUTE, STALE_KEEP):
            # 옛 결과는 지우지 않고 이전 조건 결과로 남긴다
            item["previous_conditions"] = {"result_id": rid, "input_fingerprint": fp, "stale": True,
                                           "stale_reason": reason if action == RECOMPUTE else r.get("stale_reason", reason), "caused_by": {"kind": kind, "before": (diff.get("before") if isinstance(diff, Mapping) else None),
                                           "after": (diff.get("after") if isinstance(diff, Mapping) else None)}, "deleted": False}
        counts[action] += 1
        out.append(item)
    return {"rules_version": RULES_VERSION, "change_kind": kind, "change_reason": why_change, "scope_widened": widened,
            "counts": counts, "decisions": out}

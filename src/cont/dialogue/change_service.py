"""자연어와 조건 패널이 함께 쓰는 변경 서비스(순수 함수: 파일·LLM·서버를 쓰지 않는다).

경로: 요청/패널 입력 → 대상·기준 version 확인 → 물리량·단위·근거 검증 → 지원 범위 검사 → 변경 diff → (새 spec, 근거 목록) 또는 오류.
- 검증·적용은 `studio_structure`의 기존 함수(ground_items·apply_changes·diff_params·material_modulus·stored_inputs)를 그대로 쓴다. 여기서는 다시 만들지 않는다.
- 두 경로는 같은 입력이면 같은 diff와 같은 입력 지문(fingerprint)을 만든다. 지문에는 출처 경로(source)·근거 문장을 넣지 않는다.
- 낡은 version이면 conflict 오류를 내고, 자동으로 덮어쓰거나 다시 시도하지 않는다.
- 새 모형·학습은 없다. 숫자는 사용자가 말한 값의 단위 환산뿐이다.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from cont.dialogue import studio_structure as sst
from cont.structure import StructureError

SOURCES = ("natural_language", "panel")
ORIGINS = ("user_stated", "assumed_default", "calculated")
# 물리량별 허용 단위와 기준 단위(길이 mm, 힘 N, 탄성계수 MPa, 비율 1)로의 환산 계수
UNITS: dict[str, dict[str, float]] = {
    "length": {"mm": 1.0, "cm": 10.0, "m": 1000.0},
    "force": {"N": 1.0, "kN": 1000.0},
    "pressure": {"Pa": 1e-6, "MPa": 1.0, "GPa": 1000.0},
    "ratio": {"": 1.0, "%": 0.01},
}
BASE_UNIT = {"length": "mm", "force": "N", "pressure": "MPa", "ratio": ""}
E_ITEM = "youngs_modulus_mpa"
# 사용자에게 보여 주는(지원하는) 항목. 보는 길이·폭·높이(depth)·하중·하중 위치·탄성계수만 연다.
EXPOSED: dict[str, tuple[str, ...]] = {"beam": ("length", "width", "depth", "load_n", "load_at", E_ITEM),
                                        "cup": sst.PARAMS["cup"], "pipe": sst.PARAMS["pipe"]}
LABEL = {**sst.LABELS, E_ITEM: "탄성계수(MPa)", "width": "폭", "depth": "높이(단면 depth)"}
# 지지 조건은 아직 바꿀 수 없다. 목록에서 선택 가능한 것처럼 내보내지 않고, 들어오면 '미지원'으로 거절한다.
UNSUPPORTED = {"support", "supports", "support_kind", "support_type", "boundary", "fixed", "cantilever", "pin", "roller"}


class ChangeError(ValueError):
    """code: version_conflict·target_mismatch·unsupported_item·unknown_item·invalid_value·invalid_unit·ungrounded·invalid_request."""

    def __init__(self, code: str, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.code, self.message, self.detail = code, message, detail

    def to_dict(self) -> dict[str, Any]:
        return {"error": self.code, "message": self.message, **self.detail}


@dataclass(frozen=True)
class ChangePlan:
    target_id: str
    base_version: str
    source: str
    items: tuple[dict[str, Any], ...]            # 항목별: item·label·original_value·original_unit·value·unit·before·after·origin
    diff: tuple[dict[str, Any], ...]             # 치수·하중 변경(spec). 탄성계수는 conditions에 따로 둔다
    conditions: dict[str, Any]                   # {"youngs_modulus_mpa": {value, unit, origin, material?, label?, before?}}
    evidence: tuple[dict[str, Any], ...]
    fingerprint: str
    new_spec: Any = field(compare=False, default=None)

    def to_dict(self) -> dict[str, Any]:
        return {"target_id": self.target_id, "base_version": self.base_version, "source": self.source, "items": list(self.items), "diff": list(self.diff),
                "conditions": self.conditions, "evidence": list(self.evidence), "fingerprint": self.fingerprint,
                "new_version": self.new_spec.version if self.new_spec is not None else None}


def exposed_items(kind: str) -> list[dict[str, Any]]:
    """조건 패널에 보여 줄 항목. 항목마다 물리량과 허용 단위를 준다. 지지 조건은 없다(미지원)."""
    if kind not in EXPOSED:
        raise ChangeError("invalid_request", f"알 수 없는 종류 {kind!r}")
    out = []
    for k in EXPOSED[kind]:
        q = sst.QUANTITY[k]
        out.append({"item": k, "label": LABEL.get(k, k), "quantity": q, "units": list(UNITS[q]), "default_unit": BASE_UNIT[q]})
    return out


def _real(item: str, v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ChangeError("invalid_value", f"{LABEL.get(item, item)}의 값이 유한한 숫자가 아닙니다: {v!r}", item=item)
    return float(v)


def _check_range(item: str, v: float, kind: str) -> None:
    """음수·0 거절(하중 위치만 0 허용). 비율 항목의 범위도 확인한다. 길이와의 관계(하중 위치 ≤ 길이)는 spec이 검증한다."""
    lab = LABEL.get(item, item)
    if item == "load_at":
        if v < 0:
            raise ChangeError("invalid_value", f"{lab}는 0 이상이어야 합니다: {v:g}", item=item)
    elif v <= 0:
        raise ChangeError("invalid_value", f"{lab}는 0보다 커야 합니다: {v:g}", item=item)
    if item == "fill" and v > 1:
        raise ChangeError("invalid_value", f"{lab}는 1 이하(100% 이하)여야 합니다: {v:g}", item=item)
    if item == "throat_center" and not v < 1:
        raise ChangeError("invalid_value", f"{lab}는 0과 1 사이여야 합니다: {v:g}", item=item)


def _norm(x: float) -> float:
    return round(x, 9) + 0.0


def _gate_item(kind: str, item: Any) -> str:
    if not isinstance(item, str):
        raise ChangeError("invalid_request", "항목 이름이 문자열이 아닙니다")
    if item in UNSUPPORTED:
        raise ChangeError("unsupported_item", f"'{item}'(지지 조건)은 아직 지원하지 않습니다. 지금은 양 끝 단순 지지(핀·롤러)만 계산합니다", item=item)
    if item not in EXPOSED[kind]:
        raise ChangeError("unknown_item", f"{sst.KINDS[kind]}에는 '{item}' 항목이 없습니다(있는 것: {list(EXPOSED[kind])})", item=item)
    return item


def _panel_values(kind: str, changes: Sequence[Mapping[str, Any]]) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    out: dict[str, dict[str, Any]] = {}
    ev: list[dict[str, Any]] = []
    for c in changes:
        if not isinstance(c, Mapping):
            raise ChangeError("invalid_request", "패널 입력은 {item, value, unit} 객체여야 합니다")
        item = _gate_item(kind, c.get("item"))
        if item in out:
            raise ChangeError("invalid_request", f"'{item}'이 두 번 들어 있습니다", item=item)
        q = sst.QUANTITY[item]
        raw = _real(item, c.get("value"))
        unit = c.get("unit")
        unit = "" if unit is None and q == "ratio" else unit
        if not isinstance(unit, str) or unit not in UNITS[q]:
            raise ChangeError("invalid_unit", f"{LABEL.get(item, item)}의 단위 {unit!r}는 쓸 수 없습니다(허용: {list(UNITS[q])})", item=item)
        out[item] = {"original_value": raw, "original_unit": unit, "value": _norm(raw * UNITS[q][unit])}
        ev.append({"item": item, "label": LABEL.get(item, item), "value": out[item]["value"], "unit": BASE_UNIT[q], "phrase": "", "link": "panel_unit_field"})
    return out, ev


def _nl_values(kind: str, changes: Mapping[str, Any], text: str) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    if not isinstance(text, str) or not text.strip():
        raise ChangeError("invalid_request", "자연어 경로에는 근거 문장(text)이 필요합니다")
    if not isinstance(changes, Mapping):
        raise ChangeError("invalid_request", "자연어 경로의 changes는 {항목: 값} 객체여야 합니다")
    for k in changes:
        _gate_item(kind, k)
    nums = {k: _real(k, v) for k, v in changes.items()}
    kept, dropped, ev = sst.ground_items(nums, text)
    if dropped:
        raise ChangeError("ungrounded", f"{', '.join(LABEL.get(k, k) for k in dropped)}의 값을 문장에서 확인하지 못했습니다. 문장에 있는 값만 쓸 수 있습니다", items=list(dropped))
    out: dict[str, dict[str, Any]] = {}
    for e in ev:
        out[e["item"]] = {"original_value": float(e["raw_value"]), "original_unit": e["unit"], "value": _norm(float(e["value"]))}
    return out, ev


def prepare_change(spec: Any, expected_version: str, changes: Any, source: str, *, target_id: str, expected_target_id: str | None = None,
                   text: str | None = None, material: str | None = None, prior_modulus: "Mapping[str, Any] | None" = None,
                   config_dir: Path | None = None) -> ChangePlan:
    """검증된 변경 계획을 만든다. 실패하면 ChangeError. spec은 바꾸지 않는다(새 spec은 plan.new_spec).
    - panel: changes=[{item, value, unit}, ...] / natural_language: changes={항목: 값}(LLM이 구조화한 값) + text(근거 문장).
    - expected_version: 사용자가 보던 spec version. 현재 spec.version과 다르면 version_conflict(덮어쓰기·재시도 없음).
    - expected_target_id: 입력이 만들어진 대상. target_id와 다르면 target_mismatch.
    - material: 재질 이름만 말했을 때의 탄성계수 기본 가정(assumed_default). E를 직접 입력하면 그 값이 우선(user_stated).
    - prior_modulus: 지금 저장된 E({value, origin}) — diff의 before에만 쓴다."""
    kind = getattr(spec, "kind", None)
    if kind not in EXPOSED:
        raise ChangeError("invalid_request", "변경할 구조 명세가 없습니다")
    if source not in SOURCES:
        raise ChangeError("invalid_request", f"source는 {SOURCES} 중 하나여야 합니다")
    if expected_target_id is not None and expected_target_id != target_id:
        raise ChangeError("target_mismatch", f"입력은 {expected_target_id}에 대한 것인데 {target_id}에 적용하려 했습니다. 다른 대상의 값은 쓰지 않습니다",
                          expected=expected_target_id, actual=target_id)
    if not isinstance(expected_version, str) or expected_version != spec.version:
        raise ChangeError("version_conflict", f"{target_id}가 그 사이에 바뀌었습니다(보던 version {str(expected_version)[:8]}, 현재 {spec.version[:8]}). 현재 값을 다시 확인한 뒤 요청해 주세요",
                          expected=expected_version, current=spec.version)
    vals, ev = _panel_values(kind, changes) if source == "panel" else _nl_values(kind, changes, text or "")
    if not vals and not material:
        raise ChangeError("invalid_request", "바꿀 항목이 없습니다")
    for k, d in vals.items():
        _check_range(k, d["value"], kind)
    if E_ITEM in vals and kind != "beam":
        raise ChangeError("unknown_item", f"{sst.KINDS[kind]}에는 탄성계수 항목이 없습니다", item=E_ITEM)
    if material and kind != "beam":
        raise ChangeError("invalid_request", "재질 기본 가정은 보에만 씁니다")
    spec_vals = {k: d["value"] for k, d in vals.items() if k != E_ITEM}
    before_all = sst.spec_params(spec)
    new = spec
    if spec_vals:
        try:
            new = sst.apply_changes(spec, spec_vals, {})
        except (sst.StructureRequestError, StructureError) as e:
            raise ChangeError("invalid_value", str(e)) from e
    diff = tuple(sst.diff_params(before_all, sst.spec_params(new)))
    cond: dict[str, Any] = {}
    if E_ITEM in vals:
        cond[E_ITEM] = {"value": vals[E_ITEM]["value"], "unit": "MPa", "origin": "user_stated"}
    elif material:
        try:
            e_val, label = sst.material_modulus(material, config_dir)
        except sst.StructureRequestError as e:
            raise ChangeError("invalid_value", str(e)) from e
        cond[E_ITEM] = {"value": e_val, "unit": "MPa", "origin": "assumed_default", "material": material, "label": label}
    if E_ITEM in cond and prior_modulus:
        cond[E_ITEM]["before"] = prior_modulus.get("value")
        cond[E_ITEM]["before_origin"] = prior_modulus.get("origin")
    items = []
    for k, d in vals.items():
        q = sst.QUANTITY[k]
        before = cond[E_ITEM].get("before") if k == E_ITEM else before_all.get(k)
        items.append({"item": k, "label": LABEL.get(k, k), **d, "unit": BASE_UNIT[q], "before": before,
                      "after": d["value"], "origin": "user_stated", "changed": before != d["value"]})
    if material and E_ITEM not in vals:
        items.append({"item": E_ITEM, "label": LABEL[E_ITEM], "original_value": None, "original_unit": None, "value": cond[E_ITEM]["value"], "unit": "MPa",
                      "before": cond[E_ITEM].get("before"), "after": cond[E_ITEM]["value"], "origin": "assumed_default", "changed": cond[E_ITEM].get("before") != cond[E_ITEM]["value"]})
    if not diff and not any(i["changed"] for i in items):
        raise ChangeError("invalid_request", "값이 이미 같아서 바꿀 것이 없습니다(새 version을 만들지 않습니다)")
    fp_items = sorted((i["item"], i["value"], i["origin"]) for i in items)
    fp = hashlib.sha256(json.dumps({"target": target_id, "base": spec.version, "items": fp_items, "material": cond.get(E_ITEM, {}).get("material")},
                                   sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    return ChangePlan(target_id, spec.version, source, tuple(items), diff, cond, tuple(ev), fp, new)


def stored_inputs_for(spec: Any, target_id: str) -> dict[str, dict[str, Any]]:
    """spec에 저장된 사용자 입력에 대상 id와 version을 붙인다(재사용 때 대상이 같은지 확인하기 위해)."""
    return {k: {**v, "target_id": target_id, "structure_version": spec.version} for k, v in sst.stored_inputs(spec).items()}


def require_same_target(entries: Mapping[str, Mapping[str, Any]], target_id: str, spec: Any) -> None:
    """다른 대상(또는 다른 version)에 저장된 입력은 이 대상에 쓰지 않는다."""
    for k, e in entries.items():
        if e.get("target_id") != target_id:
            raise ChangeError("target_mismatch", f"{k} 입력은 {e.get('target_id')}에 저장된 값이라 {target_id}에는 쓰지 않습니다", item=k)
        if e.get("structure_version") != spec.version:
            raise ChangeError("version_conflict", f"{k} 입력은 이전 version에 저장된 값입니다", item=k)


def derived_values(spec: Any) -> list[dict[str, Any]]:
    """계산으로 나온 값(출처 calculated). 보의 단면 2차 모멘트만 있다. 사용자가 말한 값이 아니다."""
    if getattr(spec, "kind", None) != "beam":
        return []
    return [{"item": "I_mm4", "label": "단면 2차 모멘트", "value": spec.width * spec.depth ** 3 / 12.0, "unit": "mm4", "origin": "calculated"}]

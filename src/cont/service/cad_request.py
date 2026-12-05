"""CAD 해석 요청 정규화·검사(ConT 쪽 계약). **계산하지 않는다.** 실제 정상 3D 열 → 선형 열탄성 계산은 인텔리전스의 승인된 실행 경로가 맡는다.

역할: 사용자 화면의 조건 카드 값(mm·MPa·°C 등)을 SI로 바꾸고, 첫 지원 범위 안인지, 필요한 물성·출처가 확정됐는지를 판정해
`ready | needs_confirmation | unsupported` 중 하나와 이유를 돌려준다. 지원 밖 입력을 숨겨서 근사 계산하지 않고, 검증용 예제 물성을 고객 재료값으로 채우지 않는다.

첫 지원 범위(첨부 V3 지침 M01·M02·M04): 단일 폐쇄 솔리드 STEP · 정상 열 · 단방향 선형 열탄성 · 완전 열접촉(계면 R''/h·기계접촉은 후속).
SI: 길이 m · 온도 K(절대)/K(온도차) · 압력·응력 Pa · 체적열원 W/m³ · 열유속 W/m² · 열전달계수 W/(m²K) · 열전도율 W/(m K).
"""
from __future__ import annotations

import math
import re
from typing import Any, Mapping

_LEN = {"m": 1.0, "mm": 1e-3, "um": 1e-6, "µm": 1e-6, "nm": 1e-9}
_PRESS = {"Pa": 1.0, "kPa": 1e3, "MPa": 1e6, "GPa": 1e9}
_TABLE: dict[str, dict[str, float]] = {
    "length": _LEN, "pressure": _PRESS, "stress": _PRESS, "youngs_modulus": _PRESS,
    "temperature_difference": {"K": 1.0, "delta_degC": 1.0},
    "heat_flux": {"W/m2": 1.0, "kW/m2": 1e3}, "volumetric_heat": {"W/m3": 1.0, "kW/m3": 1e3},
    "htc": {"W/m2K": 1.0}, "conductivity": {"W/mK": 1.0}, "density_cp": {"J/m3K": 1.0},
    "alpha": {"1/K": 1.0, "1e-6/K": 1e-6},
}
MAX_NU = 0.49          # 변위 정식화의 지원 밖(거의 비압축성)


class UnitError(ValueError):
    pass


def to_si(quantity: str, value: Any, unit: str) -> float:
    """온도(절대)는 K·°C를 오프셋 변환하고, 온도차는 따로 쓴다(둘을 같은 함수로 섞지 않는다). bool·NaN·무한값·알 수 없는 단위는 거절."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise UnitError("값이 유한한 숫자가 아닙니다")
    unit = re.sub(r"[()\s·*^]", "", unit) if isinstance(unit, str) else unit      # W/(m·K) → W/mK, W/m^2K → W/m2K
    if quantity == "temperature":
        if unit == "K":
            out = float(value)
        elif unit == "degC":
            out = float(value) + 273.15
        else:
            raise UnitError("절대 온도 단위는 K·degC만 지원합니다(온도차는 temperature_difference)")
        if out <= 0:
            raise UnitError("절대온도는 0 K보다 커야 합니다")
        return out
    tab = _TABLE.get(quantity)
    if tab is None or unit not in tab:
        raise UnitError("지원하지 않는 단위 조합입니다: %s [%s]" % (quantity, unit))
    return float(value) * tab[unit]


def _prop(card: Mapping[str, Any], key: str, quantity: str, need: list[str]) -> dict[str, Any] | None:
    p = card.get(key)
    if not isinstance(p, Mapping) or "value" not in p:
        need.append("%s 값이 없습니다" % key)
        return None
    try:
        v = to_si(quantity, p["value"], p.get("unit", ""))
    except UnitError as e:
        need.append("%s: %s" % (key, e))
        return None
    src = p.get("source")
    confirmed = p.get("confirmed_by") == "user"
    if not (isinstance(src, str) and src.strip()):
        need.append("%s의 출처가 없습니다(확인 대기)" % key)
    elif not confirmed:
        need.append("%s는 사용자가 확정하지 않았습니다(AI 추천값이거나 예제값이면 확정 전까지 계산하지 않습니다)" % key)
    return {"value_si": v, "source": src, "confirmed_by": p.get("confirmed_by")}


def build_request(card: Mapping[str, Any]) -> dict[str, Any]:
    """조건 카드 → 정규화 요청과 판정. card 필수: project_id, caller_ref, geometry_revision, problem_revision, idempotency_key,
    mode(steady|transient), coupling(one_way|two_way), solids(int), closed(bool), thermal{…}, structural{…}, interface."""
    unsupported: list[str] = []
    need: list[str] = []
    for k in ("project_id", "caller_ref", "geometry_revision", "problem_revision", "idempotency_key"):
        if not isinstance(card.get(k), str) or not card[k]:
            unsupported.append("%s가 없습니다" % k)
    if card.get("solids") != 1 or card.get("closed") is not True:
        unsupported.append("단일 폐쇄 솔리드만 지원합니다(조립체·열린 형상은 성공 처리하지 않습니다)")
    if card.get("mode") != "steady":
        unsupported.append("첫 지원 범위는 정상 열입니다(과도 열은 후속)")
    if card.get("coupling") != "one_way":
        unsupported.append("첫 지원 범위는 단방향 열탄성입니다(양방향·접촉 결합은 후속)")
    itf = card.get("interface") or {"type": "perfect_contact"}
    if itf.get("type") != "perfect_contact":
        unsupported.append("계면 열저항 R''/h·기계접촉은 후속 지원 항목입니다")
    th, st = card.get("thermal") or {}, card.get("structural") or {}
    req: dict[str, Any] = {"thermal": {}, "structural": {}}

    # --- 열
    mat = th.get("material") or {}
    req["thermal"]["conductivity"] = _prop(mat, "k", "conductivity", need)
    bcs = th.get("boundaries") or []
    nb, has_fix = [], False
    for b in bcs:
        try:
            kind = b["kind"]
            if kind == "temperature":
                nb.append({"tag": b["tag"], "kind": kind, "value_K": to_si("temperature", b["value"], b["unit"])})
                has_fix = True
            elif kind == "convection":
                nb.append({"tag": b["tag"], "kind": kind, "h_W_m2K": to_si("htc", b["h"], b["h_unit"]), "ambient_K": to_si("temperature", b["ambient"], b["ambient_unit"])})
                has_fix = True
            elif kind == "inward_flux":
                nb.append({"tag": b["tag"], "kind": kind, "flux_W_m2": to_si("heat_flux", b["value"], b["unit"])})
            else:
                unsupported.append("지원하지 않는 열 경계 종류: %s" % kind)
        except (KeyError, UnitError, TypeError) as e:
            need.append("열 경계 입력 오류: %s" % e)
    if not has_fix:
        unsupported.append("지정온도·대류 경계가 없는 순수 Neumann 정상 문제는 지원하지 않습니다")
    tags = [b["tag"] for b in nb]
    if len(tags) != len(set(tags)):
        unsupported.append("같은 면에 열 경계가 중복되어 있습니다")
    req["thermal"]["boundaries"] = nb
    src = th.get("source_W_m3")
    if src is not None:
        try:
            req["thermal"]["source_W_m3"] = to_si("volumetric_heat", src["value"], src["unit"])
        except (KeyError, UnitError, TypeError) as e:
            need.append("발열 입력 오류: %s" % e)
    unspec = [t for t in (th.get("all_faces") or []) if t not in tags]
    req["thermal"]["default_for_unspecified_faces"] = "adiabatic"                 # 지정하지 않은 외부 면은 단열(조건 요약에 표시해 사용자가 확인)
    req["thermal"]["unspecified_faces"] = unspec

    # --- 구조
    smat = st.get("material") or {}
    E = _prop(smat, "E", "youngs_modulus", need)
    nu = smat.get("nu")
    if isinstance(nu, Mapping) and isinstance(nu.get("value"), (int, float)) and not isinstance(nu.get("value"), bool):
        if not (0 <= nu["value"] <= MAX_NU):
            unsupported.append("푸아송비 ν는 0~%.2f여야 합니다(거의 비압축성은 지원 밖)" % MAX_NU)
        if not (isinstance(nu.get("source"), str) and nu["source"].strip() and nu.get("confirmed_by") == "user"):
            need.append("nu 출처·사용자 확정이 없습니다")
    else:
        need.append("nu 값이 없습니다")
    alpha = _prop(smat, "alpha", "alpha", need)
    rt = st.get("reference_temperature")
    try:
        ref_k = to_si("temperature", rt["value"], rt["unit"]) if isinstance(rt, Mapping) else None
    except (KeyError, UnitError):
        ref_k = None
    if ref_k is None:
        need.append("무응력 기준온도가 없습니다")
    req["structural"].update({"E": E, "nu": nu.get("value") if isinstance(nu, Mapping) else None, "alpha": alpha, "reference_K": ref_k})
    cons = st.get("constraints") or []
    comps = {(c.get("tag"), c.get("component")) for c in cons if isinstance(c, Mapping)}
    if len(comps) < 3:
        unsupported.append("강체 운동을 막는 구속이 부족합니다(전역 x·y·z 성분 구속 3개 이상 필요, 곡면 법선 구속은 지원하지 않음)")
    req["structural"]["constraints"] = [{"tag": c["tag"], "component": c["component"], "value_m": to_si("length", c.get("value", 0.0), c.get("unit", "m"))} for c in cons if isinstance(c, Mapping) and "tag" in c and "component" in c]
    for ld in st.get("loads") or []:
        if ld.get("kind") == "pressure":
            unsupported.append("압력 하중은 면 법선·부호를 반영한 traction 벡터(Pa)로 변환해야 합니다(자동 추론하지 않음)")
        elif ld.get("kind") == "traction":
            req["structural"].setdefault("tractions", []).append({"tag": ld["tag"], "vector_Pa": [to_si("stress", x, ld.get("unit", "Pa")) for x in ld["vector"]], "frame": "global"})
        else:
            unsupported.append("지원하지 않는 하중 종류: %s" % ld.get("kind"))

    status = "unsupported" if unsupported else ("needs_confirmation" if need else "ready")
    ident = {k: card.get(k) for k in ("project_id", "caller_ref", "geometry_revision", "problem_revision", "idempotency_key")}
    return {"status": status, "unsupported": unsupported, "needs_confirmation": need, "request": req if status == "ready" else None, "preview": req, "identity": ident,
            "scope": "single_solid_steady_one_way", "computes": False}

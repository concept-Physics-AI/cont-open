"""CAD 해석 요청 정규화·검사(ConT 쪽 계약). **계산하지 않는다.** 실제 정상 3D 열 → 선형 열탄성 계산은 인텔리전스의 승인된 실행 경로가 맡는다.

역할: 사용자 화면의 조건 카드 값(mm·MPa·°C 등)을 SI로 바꾸고, 첫 지원 범위 안인지, 필요한 물성·출처가 확정됐는지를 판정해
`ready | needs_confirmation | unsupported` 중 하나와 이유(필드별 오류 포함)를 돌려준다. 지원 밖 입력을 숨겨서 근사 계산하지 않고, 검증용 예제 물성을 고객 재료값으로 채우지 않는다.
- 요청 형식이 정상(status=ready)인 것과 실제로 계산할 엔진이 제공된 것(engine.provided)은 다른 상태다. 엔진 승인 계약이 없으면 runnable은 false다.
- 열 전용(analysis=thermal)은 구조 물성·구속을 요구하지 않는다. 열탄성(thermoelastic)만 E·ν·α·기준온도·구속·하중을 요구한다.
- 형상 개정·솔리드 수·닫힘·면 목록은 서버가 보관한 산출물에서 읽은 `inventory`로만 확인한다. 카드가 스스로 적은 solids·closed·all_faces는 근거로 쓰지 않는다.
- 구속 개수는 안정성의 증거가 아니다. 방향 포함 여부는 필요조건으로만 보고, 강체 운동 제거는 엔진의 구속 검증(constraints_verified)이 있어야 확인된 것으로 본다.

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
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise UnitError("값이 유한한 숫자가 아닙니다")
    try:
        value = float(value)                                    # 아주 큰 정수는 여기서 OverflowError가 난다(예외로 새지 않게 막는다)
    except OverflowError:
        raise UnitError("값이 너무 커서 처리할 수 없습니다") from None
    if not math.isfinite(value):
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
    out = float(value) * tab[unit]
    if not math.isfinite(out):                                  # 단위 변환 뒤에 넘치는 값(예: 1e308 GPa)도 거절한다
        raise UnitError("단위를 바꾼 값이 너무 커서 처리할 수 없습니다")
    return out


def _fin(v: Any) -> bool:
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return False
    try:
        return math.isfinite(v)
    except OverflowError:
        return False


def _prop(card: Mapping[str, Any], key: str, quantity: str, need: list[str], errors: list[dict[str, str]], field: str, positive: bool = True) -> dict[str, Any] | None:
    p = card.get(key)
    if not isinstance(p, Mapping) or "value" not in p:
        need.append("%s 값이 없습니다" % key)
        return None
    try:
        v = to_si(quantity, p["value"], p.get("unit", ""))
    except UnitError as e:
        need.append("%s: %s" % (key, e))
        errors.append({"field": field, "code": "bad_value", "message": str(e)})
        return None
    if positive and v <= 0:
        errors.append({"field": field, "code": "not_positive", "message": "%s는 0보다 커야 합니다" % key})
        need.append("%s는 0보다 커야 합니다" % key)
        return None
    src = p.get("source")
    confirmed = p.get("confirmed_by") == "user"
    if not (isinstance(src, str) and src.strip()):
        need.append("%s의 출처가 없습니다(확인 대기)" % key)
    elif not confirmed:
        need.append("%s는 사용자가 확정하지 않았습니다(AI 추천값이거나 예제값이면 확정 전까지 계산하지 않습니다)" % key)
    return {"value_si": v, "source": src, "confirmed_by": p.get("confirmed_by")}


_STEP_FACE = re.compile(rb"#(\d+)\s*=\s*ADVANCED_FACE\s*\(")
_STEP_SOLID = re.compile(rb"=\s*MANIFOLD_SOLID_BREP\s*\(")
_STEP_CLOSED = re.compile(rb"=\s*CLOSED_SHELL\s*\(")
_STEP_OPEN = re.compile(rb"=\s*OPEN_SHELL\s*\(")


def inventory_from_step(raw: bytes, sha256: str, cad_version: str | None = None) -> dict[str, Any]:
    """서버가 보관한 STEP 산출물의 바이트에서 솔리드 수·닫힘·면 목록을 읽는다(형상을 만들거나 계산하지 않는다). 면 태그는 STEP 엔티티 번호('#123')이며 같은 바이트에서는 항상 같다.
    geometry_revision은 산출물 해시('step-<앞 20자>')다. 카드의 geometry_revision이 이 값과 같아야 같은 개정의 요청으로 본다."""
    faces = sorted({"#" + m.group(1).decode() for m in _STEP_FACE.finditer(raw)}, key=lambda t: int(t[1:]))
    return {"source": "server_step_artifact", "geometry_revision": "step-" + sha256[:20], "artifact_sha256": sha256, "cad_version": cad_version,
            "solids": len(_STEP_SOLID.findall(raw)), "closed": bool(_STEP_CLOSED.search(raw)) and not _STEP_OPEN.search(raw), "faces": faces}


def _err(errors: list[dict[str, str]], field: str, code: str, msg: str) -> None:
    errors.append({"field": field, "code": code, "message": msg})


def _map(x: Any, field: str, errors: list[dict[str, str]]) -> Mapping[str, Any]:
    if x is None:
        return {}
    if not isinstance(x, Mapping):
        _err(errors, field, "bad_type", "%s는 객체여야 합니다" % field)
        return {}
    return x


def _list(x: Any, field: str, errors: list[dict[str, str]]) -> list[Any]:
    if x is None:
        return []
    if not isinstance(x, list):
        _err(errors, field, "bad_type", "%s는 목록이어야 합니다" % field)
        return []
    return x


def build_request(card: Mapping[str, Any], inventory: Mapping[str, Any] | None = None, *, constraints_verified: bool = False, engine: str | None = None) -> dict[str, Any]:
    """조건 카드 → 정규화 요청과 판정(계산하지 않는다). 잘못된 입력은 예외 대신 필드별 오류(errors)와 unsupported/needs_confirmation으로 돌려준다.
    card 필수: project_id, caller_ref, geometry_revision, problem_revision, idempotency_key, analysis(thermal|thermoelastic), mode(steady), thermal{…};
    thermoelastic이면 coupling(one_way), structural{…}도. inventory: inventory_from_step()의 서버 확인값. constraints_verified: 엔진이 확인한 구속 충분성(서버가 넣는 값).
    engine: 승인된 계산 엔진 이름(없으면 None → runnable=false)."""
    errors: list[dict[str, str]] = []
    try:
        if not isinstance(card, Mapping):
            raise TypeError("card")
        return _build(card, inventory, constraints_verified, engine, errors)
    except (TypeError, KeyError, AttributeError, ValueError, IndexError) as e:
        errors.append({"field": "card", "code": "bad_input", "message": "입력 형식을 해석하지 못했습니다(%s)" % type(e).__name__})
        return _out("unsupported", ["입력 형식 오류: 카드의 구조나 자료형이 맞지 않습니다"], [], errors, None, {}, {}, inventory, engine)


def _out(status: str, unsupported: list[str], need: list[str], errors: list[dict[str, str]], request: Any, preview: Any, ident: Mapping[str, Any], inventory: Any, engine: str | None,
         summary: list[str] | None = None, checks: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"status": status, "unsupported": unsupported, "needs_confirmation": need, "errors": errors, "request": request if status == "ready" else None, "preview": preview,
            "identity": dict(ident), "scope": "single_solid_steady", "computes": False, "summary": summary or [], "checks": checks or {},
            "engine": {"provided": bool(engine), "name": engine, "reason": None if engine else "승인된 계산 엔진 계약이 연결되지 않았습니다(요청 형식이 정상이어도 실행할 수 없습니다)"},
            "runnable": status == "ready" and bool(engine),
            "inventory": ({k: inventory.get(k) for k in ("source", "geometry_revision", "solids", "closed")} | {"faces": len(inventory.get("faces") or [])}) if isinstance(inventory, Mapping) else None}


def _build(card: Mapping[str, Any], inventory: Mapping[str, Any] | None, constraints_verified: bool, engine: str | None, errors: list[dict[str, str]]) -> dict[str, Any]:
    unsupported: list[str] = []
    need: list[str] = []
    checks: dict[str, Any] = {}
    for k in ("project_id", "caller_ref", "geometry_revision", "problem_revision", "idempotency_key"):
        if not isinstance(card.get(k), str) or not card[k]:
            unsupported.append("%s가 없습니다" % k)
            _err(errors, k, "missing", "%s가 없습니다" % k)
    analysis = card.get("analysis")
    if analysis not in ("thermal", "thermoelastic"):
        unsupported.append("analysis는 thermal(열 전용) 또는 thermoelastic(열탄성)이어야 합니다")
        _err(errors, "analysis", "bad_value", "thermal 또는 thermoelastic")
    if card.get("mode") != "steady":
        unsupported.append("첫 지원 범위는 정상 열입니다(과도 열은 후속)")
    if analysis == "thermoelastic" and card.get("coupling") != "one_way":
        unsupported.append("첫 지원 범위는 단방향 열탄성입니다(양방향·접촉 결합은 후속)")
    itf = _map(card.get("interface") or {"type": "perfect_contact"}, "interface", errors)
    if itf.get("type") != "perfect_contact":
        unsupported.append("계면 열저항 R''/h·기계접촉은 후속 지원 항목입니다")

    # --- 형상: 서버가 확인한 개정·솔리드·면 목록만 근거
    faces: set[str] = set()
    ignored = [k for k in ("solids", "closed") if k in card] + (["thermal.all_faces"] if isinstance(card.get("thermal"), Mapping) and "all_faces" in card["thermal"] else [])
    if ignored:
        checks["ignored_client_claims"] = ignored                        # 카드가 스스로 적은 형상 주장은 쓰지 않았다
    if not isinstance(inventory, Mapping):
        need.append("서버가 확인한 CAD 개정·솔리드·면 목록이 없어 형상을 검증하지 못했습니다(카드의 solids·closed·all_faces는 근거로 쓰지 않습니다)")
    else:
        faces = set(inventory.get("faces") or [])
        if inventory.get("geometry_revision") != card.get("geometry_revision"):
            unsupported.append("요청의 형상 개정이 서버가 보관한 개정과 다릅니다(%s ≠ %s)" % (card.get("geometry_revision"), inventory.get("geometry_revision")))
        if inventory.get("solids") != 1 or inventory.get("closed") is not True:
            unsupported.append("단일 폐쇄 솔리드만 지원합니다(서버 확인: 솔리드 %s개, 닫힘 %s. 조립체·열린 형상은 성공 처리하지 않습니다)" % (inventory.get("solids"), inventory.get("closed")))
        if not faces:
            unsupported.append("서버가 확인한 면 목록이 비어 있어 면 선택을 검증할 수 없습니다")

    def check_tag(tag: Any, field: str) -> bool:
        if not isinstance(tag, str) or not tag:
            _err(errors, field, "missing", "면 태그가 없습니다")
            need.append("%s: 면 태그가 없습니다" % field)
            return False
        if isinstance(inventory, Mapping) and faces and tag not in faces:
            unsupported.append("선택한 면 %s는 서버가 확인한 이 개정의 면 목록에 없습니다" % tag)
            _err(errors, field, "unknown_face", "면 %s는 이 개정에 없습니다" % tag)
            return False
        return True

    th = _map(card.get("thermal"), "thermal", errors)
    req: dict[str, Any] = {"analysis": analysis, "thermal": {}}

    # --- 열(열 전용·열탄성 공통)
    mat = _map(th.get("material"), "thermal.material", errors)
    req["thermal"]["conductivity"] = _prop(mat, "k", "conductivity", need, errors, "thermal.material.k")
    nb: list[dict[str, Any]] = []
    has_fix = False
    for i, b in enumerate(_list(th.get("boundaries"), "thermal.boundaries", errors)):
        f = "thermal.boundaries[%d]" % i
        if not isinstance(b, Mapping):
            _err(errors, f, "bad_type", "경계는 객체여야 합니다")
            need.append("열 경계 입력 오류: %s는 객체여야 합니다" % f)
            continue
        try:
            kind = b.get("kind")
            ok_tag = check_tag(b.get("tag"), f + ".tag")
            if kind == "temperature":
                v = to_si("temperature", b.get("value"), b.get("unit"))
                if ok_tag:
                    nb.append({"tag": b["tag"], "kind": kind, "value_K": v})
                    has_fix = True
            elif kind == "convection":
                h = to_si("htc", b.get("h"), b.get("h_unit"))
                if h <= 0:
                    unsupported.append("대류계수는 0보다 커야 합니다(0은 대류 경계가 아닙니다. 단열은 경계를 지정하지 않는 것입니다)")
                    _err(errors, f + ".h", "not_positive", "h > 0")
                    continue
                amb = to_si("temperature", b.get("ambient"), b.get("ambient_unit"))
                if ok_tag:
                    nb.append({"tag": b["tag"], "kind": kind, "h_W_m2K": h, "ambient_K": amb})
                    has_fix = True
            elif kind == "inward_flux":
                v = to_si("heat_flux", b.get("value"), b.get("unit"))
                if ok_tag:
                    nb.append({"tag": b["tag"], "kind": kind, "flux_W_m2": v})
            else:
                unsupported.append("지원하지 않는 열 경계 종류: %s" % kind)
                _err(errors, f + ".kind", "unsupported_kind", str(kind))
        except UnitError as e:
            need.append("열 경계 입력 오류: %s" % e)
            _err(errors, f, "bad_value", str(e))
    if not has_fix:
        unsupported.append("지정온도·대류 경계가 없는 순수 Neumann 정상 문제는 지원하지 않습니다")
    tags = [b["tag"] for b in nb]
    if len(tags) != len(set(tags)):
        unsupported.append("같은 면에 열 경계가 중복되어 있습니다")
    req["thermal"]["boundaries"] = nb
    src = th.get("source_W_m3")
    if src is not None:
        try:
            req["thermal"]["source_W_m3"] = to_si("volumetric_heat", _map(src, "thermal.source_W_m3", errors).get("value"), _map(src, "thermal.source_W_m3", errors).get("unit"))
        except UnitError as e:
            need.append("발열 입력 오류: %s" % e)
            _err(errors, "thermal.source_W_m3", "bad_value", str(e))
    unspec = sorted((t for t in faces if t not in tags), key=lambda t: (len(t), t))
    req["thermal"]["default_for_unspecified_faces"] = "adiabatic"                 # 지정하지 않은 외부 면은 단열(조건 요약에서 사용자가 확인한다)
    req["thermal"]["unspecified_faces"] = unspec
    summary = []
    if unspec:
        summary.append("경계를 지정하지 않은 면 %d개는 단열(열이 드나들지 않음)로 계산됩니다." % len(unspec))
        if "adiabatic_unspecified" not in (card.get("acknowledged_defaults") or []):
            need.append("경계를 지정하지 않은 면 %d개가 단열로 계산됨을 확인해 주세요(acknowledged_defaults에 adiabatic_unspecified)" % len(unspec))

    # --- 구조(열탄성만)
    if analysis == "thermoelastic":
        st = _map(card.get("structural"), "structural", errors)
        req["structural"] = {}
        smat = _map(st.get("material"), "structural.material", errors)
        E = _prop(smat, "E", "youngs_modulus", need, errors, "structural.material.E")
        nu = smat.get("nu")
        if isinstance(nu, Mapping) and _fin(nu.get("value")):
            if not (0 <= nu["value"] <= MAX_NU):
                unsupported.append("푸아송비 ν는 0~%.2f여야 합니다(거의 비압축성은 지원 밖)" % MAX_NU)
                _err(errors, "structural.material.nu", "out_of_range", "0~%.2f" % MAX_NU)
            if not (isinstance(nu.get("source"), str) and nu["source"].strip() and nu.get("confirmed_by") == "user"):
                need.append("nu 출처·사용자 확정이 없습니다")
        else:
            need.append("nu 값이 없습니다")
        alpha = _prop(smat, "alpha", "alpha", need, errors, "structural.material.alpha", positive=False)
        rt = st.get("reference_temperature")
        try:
            ref_k = to_si("temperature", rt["value"], rt["unit"]) if isinstance(rt, Mapping) else None
        except (KeyError, UnitError):
            ref_k = None
        if ref_k is None:
            need.append("무응력 기준온도가 없습니다")
        req["structural"].update({"E": E, "nu": nu.get("value") if isinstance(nu, Mapping) and _fin(nu.get("value")) else None, "alpha": alpha, "reference_K": ref_k})
        cons_out: list[dict[str, Any]] = []
        seen: dict[tuple[str, int], float] = {}
        for i, c in enumerate(_list(st.get("constraints"), "structural.constraints", errors)):
            f = "structural.constraints[%d]" % i
            if not isinstance(c, Mapping):
                _err(errors, f, "bad_type", "구속은 객체여야 합니다")
                need.append("구속 입력 오류: %s" % f)
                continue
            comp = c.get("component")
            if isinstance(comp, bool) or comp not in (0, 1, 2):
                unsupported.append("구속 성분은 전역 0(x)·1(y)·2(z)만 지원합니다(곡면 법선 구속은 지원하지 않음)")
                _err(errors, f + ".component", "bad_value", "0|1|2")
                continue
            ok_tag = check_tag(c.get("tag"), f + ".tag")
            try:
                v = to_si("length", c.get("value", 0.0), c.get("unit", "m"))
            except UnitError as e:
                need.append("구속 값 오류: %s" % e)
                _err(errors, f + ".value", "bad_value", str(e))
                continue
            if ok_tag:
                key = (c["tag"], int(comp))
                if key in seen and seen[key] != v:
                    unsupported.append("같은 면·같은 성분에 서로 다른 구속값이 있습니다(%s, %d)" % key)
                    _err(errors, f, "conflict", "같은 면·성분의 구속값 충돌")
                    continue
                if key not in seen:
                    cons_out.append({"tag": c["tag"], "component": int(comp), "value_m": v})
                seen[key] = v
        comps = {c["component"] for c in cons_out}
        checks["constraint_directions"] = sorted(comps)
        if comps != {0, 1, 2}:
            unsupported.append("전역 x·y·z 세 방향 모두에 구속이 있어야 합니다(현재 방향: %s). 이는 필요조건일 뿐입니다" % (sorted(comps) or "없음"))
        if not constraints_verified:
            need.append("강체 운동(회전 포함) 제거는 엔진의 구속 검증이 필요합니다. 구속 개수·방향이 충족돼도 '안정한 구조'로 보지 않습니다")
        checks["rigid_body_verified"] = bool(constraints_verified)
        req["structural"]["constraints"] = cons_out
        for i, ld in enumerate(_list(st.get("loads"), "structural.loads", errors)):
            f = "structural.loads[%d]" % i
            if not isinstance(ld, Mapping):
                _err(errors, f, "bad_type", "하중은 객체여야 합니다")
                need.append("하중 입력 오류: %s" % f)
                continue
            if ld.get("kind") == "pressure":
                unsupported.append("압력 하중은 면 법선·부호를 반영한 traction 벡터(Pa)로 변환해야 합니다(자동 추론하지 않음)")
            elif ld.get("kind") == "traction":
                vec = ld.get("vector")
                if not isinstance(vec, list) or len(vec) != 3 or not all(_fin(x) for x in vec):
                    unsupported.append("traction 벡터는 유한한 숫자 3성분이어야 합니다")
                    _err(errors, f + ".vector", "bad_value", "유한한 숫자 3성분")
                    continue
                if check_tag(ld.get("tag"), f + ".tag"):
                    try:
                        req["structural"].setdefault("tractions", []).append({"tag": ld["tag"], "vector_Pa": [to_si("stress", x, ld.get("unit", "Pa")) for x in vec], "frame": "global"})
                    except UnitError as e:
                        need.append("하중 단위 오류: %s" % e)
                        _err(errors, f + ".unit", "bad_value", str(e))
            else:
                unsupported.append("지원하지 않는 하중 종류: %s" % ld.get("kind"))
    else:
        if "structural" in card:
            checks["ignored_client_claims"] = checks.get("ignored_client_claims", []) + ["structural(열 전용에서는 쓰지 않음)"]

    if errors and not (unsupported or need):                           # 필드별 오류가 있는데 준비 완료로 나가지 않는다
        unsupported.append("입력 오류가 있습니다(errors의 필드를 확인하세요)")
    status = "unsupported" if unsupported else ("needs_confirmation" if need else "ready")
    ident = {k: card.get(k) for k in ("project_id", "caller_ref", "geometry_revision", "problem_revision", "idempotency_key")}
    return _out(status, unsupported, need, errors, req, req, ident, inventory, engine, summary, checks)

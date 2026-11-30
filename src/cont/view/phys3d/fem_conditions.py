"""구멍 판 FEM '조건 묶음' 서비스: 자연어·조건 패널·재실행이 같은 검증·변경 함수(`resolve_conditions`)를 쓴다.

조건 하나하나에 출처를 붙인다(서로 다른 것으로 취급한다):
  user_now         현재 사용자 입력(패널 입력 또는 이번 발화 원문에서 확인된 값)
  saved_confirmed  같은 대상·같은 CAD 버전에서 사용자가 확정해 저장한 입력
  material_data    재료 자료(표 값). 사용자 확정이 아니다
  system_proposal  시스템 제안(방향·적용 면·구속·격자·ν 등). 사용자 확정이 아니다
  unconfirmed      출처를 확인하지 못한 값(예: 사용자 원문에 없는 LLM 숫자). 계산에 쓰지 않는다
LLM이 낸 숫자는 사용자 원문에 같은 값이 있거나 저장된 확정값과 같을 때만 사용자 입력으로 인정한다.

두 경로: '조건 확정 후 계산'(필수 조건이 모두 확정이어야 함), '제안 조건으로 탐색 계산'(명시 선택이 필요하며 결과에 '탐색 계산'과
사용한 가정이 남는다). 모드를 고르지 않으면 계산하지 않고 선택을 묻는다. 하중 값은 어느 경로에서도 기본값으로 대신하지 않는다.
형상(CAD 버전)이 바뀌면 이전 확정·제시된 제안은 자동 적용하지 않고, 하중·구속 면이 사라졌으면 가까운 면으로 옮기지 않고 재선택을 요청한다.
"""
from __future__ import annotations

import copy
import math
import re
from typing import Any, Mapping

from cont.view.phys3d import cad, femplate as fp

SCHEMA = "cont.fem.conditions/0.1"
SOURCES = ("user_now", "saved_confirmed", "material_data", "system_proposal", "unconfirmed")
SOURCE_LABEL = {"user_now": "현재 사용자 입력", "saved_confirmed": "저장된 확정 입력(같은 대상·같은 버전)", "material_data": "재료 자료(사용자 확정 아님)",
                "system_proposal": "시스템 제안(사용자 확정 아님)", "unconfirmed": "미확인(계산에 쓰지 않음)"}
MODE_LABEL = {"confirmed": "조건 확정 후 계산", "exploratory": "제안 조건으로 탐색 계산"}
ANALYSIS = {"kind": "linear_static", "label": "선형 탄성·정적·작은 변형·등방", "plane_note": "3D 사면체 얇은 판(평면응력은 근사)"}
SUPPORTED_LOAD_FACE, SUPPORTED_SUPPORT_FACE, SUPPORTED_DIRECTION = "edge.x1", "edge.x0", "+x"
REQUIRED = ("load_value", "load_direction", "load_face", "support_face", "material")
_UNIT_N = {"n": 1.0, "kn": 1000.0}
_LOAD_RE = re.compile(r"(-?\d[\d,]*(?:\.\d+)?)\s*(kN|KN|kn|N|n)(?![A-Za-z])")


def parse_loads_from_text(text: str | None) -> list[float]:
    """발화 원문에서 '숫자+N|kN'을 N 단위로 뽑는다(0·음수도 그대로 돌려줘 호출자가 거절하게 한다)."""
    out = []
    for m in _LOAD_RE.finditer(text or ""):
        try:
            out.append(float(m.group(1).replace(",", "")) * _UNIT_N[m.group(2).lower()])
        except ValueError:
            continue
    return out


def _cond(value: Any, source: str, evidence: str, unit: str | None = None, confirmed: bool | None = None) -> dict[str, Any]:
    assert source in SOURCES
    return {"value": value, "unit": unit, "source": source, "source_label": SOURCE_LABEL[source], "evidence": evidence,
            "confirmed": (source in ("user_now", "saved_confirmed")) if confirmed is None else confirmed}


def _to_newton(v: Any, unit: str | None) -> float:
    u = (unit or "N").strip().lower()
    if u not in _UNIT_N:
        raise ValueError(f"하중 단위 '{unit}'을 알 수 없습니다(N 또는 kN)")
    return float(v) * _UNIT_N[u]


def _same_target(saved: Mapping[str, Any] | None, target: Mapping[str, Any]) -> bool:
    return bool(saved) and saved.get("shape_id") == target.get("shape_id") and saved.get("cad_version") == target.get("cad_version")


def resolve_conditions(*, target: Mapping[str, Any], user_text: str | None = None, user_input: Mapping[str, Any] | None = None, llm_input: Mapping[str, Any] | None = None,
                       saved: Mapping[str, Any] | None = None, pending: Mapping[str, Any] | None = None, material_data: Mapping[str, Any] | None = None,
                       mode: str | None = None, confirm: bool | list[str] = False, scale: Mapping[str, Any] | None = None, mesh_proposal: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """조건 묶음을 검증·병합한다(계산하지 않는다).

    target:  {"shape_id","cad_version","refs":[현재 형상의 면 참조]}
    user_input / llm_input: {"load":{"value","unit"}, "direction", "load_face", "support_face", "material":{name,E_MPa,nu}, "mesh":{...}, "objective"}
    saved:   {"shape_id","cad_version","conditions":{키: 값(_cond 형식 또는 단순 값)}} — 같은 대상·같은 버전일 때만 적용
    pending: 이전에 제시한 제안 {"cad_version","conditions":{...}} — 같은 버전일 때만 '확정' 응답이 적용
    confirm: True면 제시된 제안 전체를, 목록이면 그 키들만 사용자가 확정한 것으로 본다
    scale:   {"factor":0.5} '반으로 줄여줘' — 선택 대상의 확정 하중이 기준(없으면 질문)
    반환 status: ready_confirmed | ready_exploratory | needs_mode_choice | needs_input | rejected | reselect
    """
    user_input = dict(user_input or {})
    llm_input = dict(llm_input or {})
    refs = list(target.get("refs") or [])
    out: dict[str, Any] = {"schema": SCHEMA, "target": {"shape_id": target.get("shape_id"), "cad_version": target.get("cad_version")}, "analysis": dict(ANALYSIS),
                           "conditions": {}, "questions": [], "rejections": [], "reselect": [], "notes": [], "mode": mode, "status": None, "assumptions": []}
    C = out["conditions"]
    if mode not in (None, "confirmed", "exploratory"):
        out["rejections"].append(f"계산 방식 '{mode}'을 알 수 없습니다(조건 확정 후 계산 / 제안 조건으로 탐색 계산)")
    # --- 저장된 확정 입력: 같은 대상·같은 버전만 적용한다
    sv: dict[str, Any] = {}
    if saved:
        if _same_target(saved, target):
            sv = dict(saved.get("conditions") or {})
        else:
            out["notes"].append(f"저장된 확정 입력은 다른 형상 버전({saved.get('cad_version')})의 것이라 현재 형상({target.get('cad_version')})에 자동 적용하지 않았습니다. 다시 확인해 주세요.")
            out["stale_saved"] = {"cad_version": saved.get("cad_version"), "shape_id": saved.get("shape_id")}
            for k in ("load_face", "support_face"):
                v = (saved.get("conditions") or {}).get(k)
                v = v.get("value") if isinstance(v, Mapping) else v
                if v and refs and v not in refs:
                    out["reselect"].append({"key": k, "ref": v, "reason": f"이전에 지정한 면 '{v}'가 새 형상에 없습니다. 가까운 면으로 옮기지 않았으니 대상을 다시 선택해 주세요"})
    sv = {k: (v if isinstance(v, Mapping) and "value" in v else {"value": v}) for k, v in sv.items()}
    # --- 제시된 제안에 대한 확정
    confirmed_keys: set[str] = set()
    prop = dict((pending or {}).get("conditions") or {})
    if confirm:
        if pending and pending.get("cad_version") != target.get("cad_version"):
            out["notes"].append(f"조건을 제시한 뒤 형상이 바뀌었습니다({pending.get('cad_version')}→{target.get('cad_version')}). 이전 제시에 대한 확정은 적용하지 않았습니다. 새 형상 기준으로 다시 제시합니다.")
        elif not pending:
            out["notes"].append("확정할 제안 조건이 없습니다(먼저 조건을 제시해야 합니다).")
        else:
            confirmed_keys = set(prop) if confirm is True else set(confirm) & set(prop)
    # --- 하중 값
    lv = None
    if "load" in user_input and user_input["load"] is not None:
        ld = user_input["load"]
        try:
            lv = _cond(_to_newton(ld["value"], ld.get("unit")), "user_now", "조건 입력", "N")
        except (ValueError, KeyError, TypeError) as e:
            out["rejections"].append(f"하중 입력 오류: {e}")
    else:
        tl = parse_loads_from_text(user_text)
        if tl:
            lv = _cond(tl[0], "user_now", f"사용자 발화 원문에서 확인: '{(user_text or '')[:60]}'", "N")
            if len(tl) > 1 and len(set(tl)) > 1:
                out["rejections"].append(f"발화에 하중 값이 여러 개({', '.join(f'{x:g} N' for x in tl)})라 어느 것인지 확정할 수 없습니다")
    if lv is None and "load" in llm_input and llm_input["load"] is not None:
        try:
            n = _to_newton(llm_input["load"]["value"], llm_input["load"].get("unit"))
        except (ValueError, KeyError, TypeError):
            n = None
        texts = parse_loads_from_text(user_text)
        sv_n = (sv.get("load_value") or {}).get("value")
        if n is not None and any(abs(n - x) <= 1e-9 * max(1.0, abs(x)) for x in texts):
            lv = _cond(n, "user_now", "LLM이 읽은 값이 사용자 원문의 값과 같음", "N")
        elif n is not None and sv_n is not None and abs(n - sv_n) <= 1e-9 * max(1.0, abs(sv_n)):
            lv = _cond(n, "saved_confirmed", "LLM 값이 저장된 확정 하중과 같음", "N")
        else:
            out["conditions"]["load_value_llm_rejected"] = _cond(n, "unconfirmed", "LLM이 낸 숫자이며 사용자 원문·저장된 확정값에 근거가 없어 쓰지 않음", "N", False)
            out["notes"].append("LLM이 낸 하중 숫자는 사용자 원문 또는 저장된 확정 하중에 근거가 없어 사용하지 않았습니다.")
    if lv is None and scale and scale.get("factor") is not None:
        base = (sv.get("load_value") or {}).get("value")
        if base is None:
            out["questions"].append("줄일 기준이 되는 확정 하중이 선택한 대상에 없습니다. 하중 값을 알려 주세요.")
        else:
            lv = _cond(float(base) * float(scale["factor"]), "user_now", f"사용자 지시(×{scale['factor']:g}) × 선택 대상의 확정 하중 {base:g} N", "N")
    if lv is None and "load_value" in sv and sv["load_value"].get("value") is not None and not scale:
        lv = _cond(float(sv["load_value"]["value"]), "saved_confirmed", "같은 대상·같은 버전의 저장된 확정 하중", "N")
    if lv is None and "load_value" in prop and "load_value" in confirmed_keys:
        lv = _cond(float(prop["load_value"]["value"] if isinstance(prop["load_value"], Mapping) else prop["load_value"]), "user_now", "제시한 조건에 대한 사용자 확정", "N")
    if lv is not None:
        v = lv["value"]
        if not math.isfinite(v):
            out["rejections"].append("하중 값이 유한한 수가 아닙니다(NaN·무한대)")
        elif v == 0.0:
            out["rejections"].append("하중 0 N은 무하중 상태라 응력이 0이므로 해석하지 않습니다. 0이 아닌 인장 하중을 알려 주세요")
        elif v < 0.0:
            out["rejections"].append(f"음수 하중({v:g} N)은 지원하지 않습니다(x 방향 인장만). 0보다 큰 인장 하중을 알려 주세요")
        else:
            C["load_value"] = lv
    else:
        out["questions"].append("하중 값을 알려 주세요(예: 10 kN). 기본값으로 대신 계산하지 않습니다.")
    # --- 방향·면·구속: 사용자/저장/제안 순
    def pick(key: str, ui_key: str, proposal: Any, label: str, supported: Any = None) -> None:
        val = user_input.get(ui_key)
        src = "user_now" if val is not None else None
        ev = "조건 입력"
        if val is None and llm_input.get(ui_key) is not None:
            lv_ = llm_input[ui_key]
            if user_text and str(lv_) in user_text:
                val, src, ev = lv_, "user_now", "LLM이 읽은 값이 사용자 원문에 있음"
            elif key in sv and sv[key].get("value") == lv_:
                val, src, ev = lv_, "saved_confirmed", "LLM 값이 저장된 확정값과 같음"
            else:
                C[key + "_llm_rejected"] = _cond(lv_, "unconfirmed", "LLM이 낸 값이며 사용자 원문·저장 확정값 근거 없음", None, False)
        if val is None and key in sv:
            val, src, ev = sv[key]["value"], "saved_confirmed", "같은 대상·같은 버전의 저장된 확정 입력"
        if val is None and key in prop and key in confirmed_keys:
            pv = prop[key]
            val, src, ev = (pv.get("value") if isinstance(pv, Mapping) else pv), "user_now", "제시한 조건에 대한 사용자 확정"
        if val is None:
            C[key] = _cond(proposal, "system_proposal", f"{label} 제안(사용자 확정 아님)", None, False)
            return
        if key in ("load_face", "support_face") and refs and val not in refs:
            out["reselect"].append({"key": key, "ref": val, "reason": f"지정한 면 '{val}'가 현재 형상({target.get('cad_version')})에 없습니다. 가까운 면으로 옮기지 않았으니 다시 선택해 주세요"})
            return
        if supported is not None and val != supported:
            if True:
                out["rejections"].append(f"{label} '{val}'은(는) 이번 범위에서 지원하지 않습니다(지원: {supported}). 압축·다른 방향·다른 면 조합은 아직 검증하지 않았습니다")
            return
        C[key] = _cond(val, src, ev, None, True)
    pick("load_direction", "direction", SUPPORTED_DIRECTION, "하중 방향", SUPPORTED_DIRECTION)
    pick("load_face", "load_face", SUPPORTED_LOAD_FACE, "하중 적용 면", SUPPORTED_LOAD_FACE)
    pick("support_face", "support_face", SUPPORTED_SUPPORT_FACE, "구속 면", SUPPORTED_SUPPORT_FACE)
    C["load_distribution"] = _cond("면 전체 균일", "system_proposal", "하중 분포는 균일 합력만 지원", None, "load_distribution" in confirmed_keys)
    C["rigid_body"] = _cond("지지 끝면 대칭 중심 점 2개(A: uy,uz / B: uz)", "system_proposal", "강체 운동 방지 점 제안", None, "rigid_body" in confirmed_keys)
    for k in ("load_distribution", "rigid_body"):
        if k in confirmed_keys:
            C[k]["source"], C[k]["source_label"], C[k]["evidence"] = "user_now", SOURCE_LABEL["user_now"], "제시한 조건에 대한 사용자 확정"
    # 자유도 구속 표기(지원 구속은 ux 고정)
    C["support_fix"] = _cond("ux=0(끝면 전체), uy·uz 자유", "system_proposal", "구속 자유도 제안", None, "support_fix" in confirmed_keys)
    if "support_fix" in confirmed_keys:
        C["support_fix"]["source"], C["support_fix"]["source_label"] = "user_now", SOURCE_LABEL["user_now"]
    # --- 재료
    mat = user_input.get("material") or None
    if mat:
        try:
            m = fp.PlateMaterial(str(mat.get("name", "사용자 입력 재료")), float(mat["E_MPa"]), float(mat["nu"]), str(mat.get("source", "사용자 입력")), True)
            fp._validate_material(m)
            C["material"] = _cond({"name": m.name, "E_MPa": m.e_mpa, "nu": m.nu, "unit": "E: MPa, ν: 무차원", "origin": m.source}, "user_now", "조건 입력", None, True)
        except (KeyError, TypeError, ValueError, fp.FemError) as e:
            out["rejections"].append(f"재료 입력 오류: {e}")
    elif "material" in sv:
        C["material"] = _cond(sv["material"]["value"], "saved_confirmed", "같은 대상·같은 버전의 저장된 확정 재료", None, True)
    elif "material" in prop and "material" in confirmed_keys:
        pv = prop["material"]
        C["material"] = _cond(pv.get("value") if isinstance(pv, Mapping) and "value" in pv else pv, "user_now", "제시한 재료에 대한 사용자 확정", None, True)
    elif material_data:
        C["material"] = _cond({"name": material_data["name"], "E_MPa": float(material_data["E_MPa"]), "nu": float(material_data.get("nu", 0.3)), "unit": "E: MPa, ν: 무차원",
                               "origin": material_data.get("source", "재료 자료")}, "material_data", "재료 자료 표 값(E)과 ν=0.3 대표값 — 사용자 확정 아님", None, False)
    else:
        d = fp.default_candidate_material()
        C["material"] = _cond({"name": d.name, "E_MPa": d.e_mpa, "nu": d.nu, "unit": "E: MPa, ν: 무차원", "origin": d.source}, "system_proposal", "기본 후보(확인 안 됨)", None, False)
    # --- 격자·목적
    mp = dict(mesh_proposal or {"element": "사면체", "order": 2, "far_size_mm": 8.0, "hole_size_mm": 1.5, "transition_mm": 30.0, "local_refinement": "구멍 벽 거리 기반 크기장"})
    um = user_input.get("mesh")
    if um:
        try:
            merged = {**mp, **{k: float(v) for k, v in um.items() if k.endswith("_mm")}}
            if any((not math.isfinite(merged[k]) or merged[k] <= 0) for k in ("far_size_mm", "hole_size_mm", "transition_mm")):
                raise ValueError("격자 크기는 0보다 큰 유한한 값이어야 합니다")
            C["mesh"] = _cond(merged, "user_now", "조건 입력", None, True)
        except (TypeError, ValueError, KeyError) as e:
            out["rejections"].append(f"격자 입력 오류: {e}")
    else:
        C["mesh"] = _cond(mp, "system_proposal", "격자 제안(요소·차수·크기·국부 세분화)", None, "mesh" in confirmed_keys)
        if "mesh" in confirmed_keys:
            C["mesh"]["source"], C["mesh"]["source_label"] = "user_now", SOURCE_LABEL["user_now"]
    obj = user_input.get("objective")
    obj_sv = (sv.get("objective") or {}).get("value")
    if obj:
        C["objective"] = _cond(obj, "user_now", "조건 입력", None, True)
    elif obj_sv:
        C["objective"] = _cond(obj_sv, "saved_confirmed", "같은 대상·같은 버전의 저장된 확정 입력", None, True)
    else:
        C["objective"] = _cond("구멍 주변 응력집중(후프 응력) 확인", "user_now" if "objective" in confirmed_keys else "system_proposal", "제시한 목적에 대한 사용자 확정" if "objective" in confirmed_keys else "목적 제안", None, "objective" in confirmed_keys)
    for k in ("load_distribution", "rigid_body", "support_fix", "mesh"):                 # 제안 항목도 같은 대상·같은 버전에서 확정해 저장했다면 그 값을 쓴다
        if k in sv and not C[k]["confirmed"] and sv[k].get("value") is not None:
            C[k] = _cond(sv[k]["value"], "saved_confirmed", "같은 대상·같은 버전의 저장된 확정 입력", None, True)
    # --- 상태 결정
    unconf = sorted(k for k, c in C.items() if not k.endswith("_llm_rejected") and not c["confirmed"])
    assumptions = [{"key": k, "value": C[k]["value"], "source": C[k]["source"], "source_label": C[k]["source_label"], "evidence": C[k]["evidence"]} for k in unconf]
    out["assumptions"] = assumptions
    if out["rejections"]:
        out["status"] = "rejected"
    elif out["reselect"]:
        out["status"] = "reselect"
    elif "load_value" not in C:
        out["status"] = "needs_input"
    elif mode is None:
        out["status"] = "needs_mode_choice" if unconf else "ready_confirmed"
        if unconf:
            out["questions"].append("계산 방식을 선택해 주세요: ① '조건 확정 후 계산'(아래 제안 조건을 확인·확정한 뒤 계산) ② '제안 조건으로 탐색 계산'(제안 조건을 가정으로 쓰고 결과에 탐색 계산으로 표시).")
        else:
            out["mode"] = "confirmed"
    elif mode == "confirmed":
        need = [k for k in REQUIRED if k in C and not C[k]["confirmed"]]
        if need:
            out["status"] = "needs_input"
            out["questions"].append("확정되지 않은 조건이 있어 '조건 확정 후 계산'을 시작하지 않았습니다: " + ", ".join(need) + ". 이 조건들을 확정하거나 값을 알려 주세요.")
        else:
            out["status"] = "ready_confirmed"
    else:
        out["status"] = "ready_exploratory"
    out["proposal"] = {"cad_version": target.get("cad_version"), "conditions": {k: copy.deepcopy(C[k]) for k in unconf}}
    return out


def _json_safe(obj: Any) -> Any:
    import json
    return json.loads(json.dumps(obj, ensure_ascii=False, default=float))


def to_plate_request(resolved: Mapping[str, Any], model: cad.CadModel) -> fp.PlateRequest:
    if resolved["status"] not in ("ready_confirmed", "ready_exploratory"):
        raise fp.FemError(f"조건이 계산 가능 상태가 아닙니다({resolved['status']})")
    if resolved["target"]["cad_version"] != model.version:
        raise fp.FemError(f"조건의 형상 버전({resolved['target']['cad_version']})이 현재 형상({model.version})과 다릅니다")
    C = resolved["conditions"]
    mv = C["material"]["value"]
    mat = fp.PlateMaterial(mv["name"], float(mv["E_MPa"]), float(mv["nu"]), f"{C['material']['source_label']}: {mv.get('origin', '')}", bool(C["material"]["confirmed"]))
    me = C["mesh"]["value"]
    req = fp.tension_request(model, mat, float(C["load_value"]["value"]), far_size_mm=float(me["far_size_mm"]), hole_size_mm=float(me["hole_size_mm"]), transition_mm=float(me["transition_mm"]))
    req.notes += [f"조건 출처: {k}={C[k]['source_label']}" for k in ("load_value", "load_direction", "load_face", "support_face", "material")]
    return req


def run_conditions(resolved: Mapping[str, Any], model: cad.CadModel) -> dict[str, Any]:
    """계산 가능한 조건으로 풀고 근거 카드를 만든다. 탐색 계산이면 카드·세션 기록에 '탐색 계산'과 가정이 남는다."""
    req = to_plate_request(resolved, model)
    from cont.view.phys3d import runlog
    runlog.record("fem", "fem_conditions.run_conditions")
    res = fp.solve_plate(req)
    mode = "exploratory" if resolved["status"] == "ready_exploratory" else "confirmed"
    res["calc_mode"], res["calc_mode_label"] = mode, MODE_LABEL[mode]
    res["condition_set"] = _json_safe({k: v for k, v in resolved.items() if k != "proposal"})
    card = fp.evidence_card(res)
    card["calc_mode"], card["calc_mode_label"] = mode, MODE_LABEL[mode]
    card["condition_set"] = res["condition_set"]
    card["assumptions"] = _json_safe(resolved["assumptions"])
    card["detail"]["calc_mode"] = mode
    card["detail"]["condition_sources"] = {k: v["source"] for k, v in resolved["conditions"].items() if isinstance(v, Mapping) and "source" in v}
    if mode == "exploratory":
        card["status"]["계산 성공"] = "탐색 계산 성공(제안 조건을 가정으로 사용, 사용자 확정 조건 아님) · " + card["status"]["계산 성공"]
        card["check"] = ("탐색 계산: 다음 조건은 사용자가 확정하지 않은 가정입니다 — " + ", ".join(a["key"] for a in resolved["assumptions"]) + ". ") + card["check"]
        card["result"] = "[탐색 계산] " + card["result"]
    else:
        card["status"]["계산 성공"] = "확정 조건 계산 성공 · " + card["status"]["계산 성공"]
    card["session_record"] = session_record(res)
    return {"result": res, "card": card}


def session_record(res: Mapping[str, Any]) -> dict[str, Any]:
    """세션 저장용 기록(수치 배열 제외): 형상 버전·계산 방식·조건 묶음·가정. 복원하면 입력 조건으로 다시 계산하며 이 기록으로 '탐색 계산' 상태를 유지한다."""
    return _json_safe({"schema": SCHEMA, "cad_version": res["cad_version"], "calc_mode": res.get("calc_mode"), "calc_mode_label": res.get("calc_mode_label"),
                       "assumptions": [a for a in (res.get("condition_set") or {}).get("assumptions", [])], "condition_set": res.get("condition_set"),
                       "note": "결과 수치는 저장하지 않고 입력 조건으로 다시 계산한다. 탐색 계산은 확정 조건 계산으로 승격되지 않는다."})


def confirmed_record(resolved: Mapping[str, Any]) -> dict[str, Any]:
    """확정 조건(출처가 사용자 입력·저장 확정인 값)만 같은 대상·같은 버전의 '저장된 확정 입력'으로 만든다."""
    conds = {k: v["value"] for k, v in resolved["conditions"].items() if isinstance(v, Mapping) and v.get("confirmed") and v.get("source") in ("user_now", "saved_confirmed")}
    return _json_safe({"shape_id": resolved["target"]["shape_id"], "cad_version": resolved["target"]["cad_version"], "conditions": conds})


def describe(resolved: Mapping[str, Any]) -> str:
    """사용자에게 보여 줄 한국어 조건 목록(출처 포함)."""
    names = {"load_value": "하중", "load_direction": "하중 방향", "load_face": "하중 적용 면", "load_distribution": "하중 분포", "support_face": "구속 면", "support_fix": "구속 자유도",
             "rigid_body": "강체 이동·회전 방지", "material": "재료", "mesh": "격자", "objective": "목적"}
    lines = []
    for k, n in names.items():
        c = resolved["conditions"].get(k)
        if not c:
            continue
        v = c["value"]
        vs = (f"{v:g} N" if k == "load_value" else (f"{v['name']} E={v['E_MPa']:g} MPa ν={v['nu']:g}" if k == "material" else (", ".join(f"{a}={b}" for a, b in v.items()) if k == "mesh" else str(v))))
        lines.append(f"- {n}: {vs} [{c['source_label']}]" + ("" if c["confirmed"] else " ※확정 필요"))
    return "\n".join(lines)

"""Physics 화면의 대화 명령 계층.

흐름: 말 → 구조화 명령(규칙 해석 또는 `cont.llm` 어댑터의 JSON) → 대상·단위·지원 범위 검증 → 조건 변경 → 계산 →
계산 결과에서 읽은 숫자로 답변·근거 카드를 만든다. LLM은 명령 JSON만 만들고 숫자·조건은 항상 계산 결과에서 가져온다.
요청하지 않은 물리 조건은 넣지 않고, 모자란 값은 짧게 되묻는다. 지원하지 않는 해석은 가능한 범위를 설명한다.
공급자 SDK는 직접 부르지 않는다(`cont.llm`만 사용).
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from cont.view.phys3d import cad, data
from cont.view.phys3d.data import ViewerDataError

# 파라미터: (표시 이름, 표준 단위, {입력 단위: 표준 단위 환산})
PARAMS: dict[str, dict[str, tuple[str, str, dict[str, float]]]] = {
    "beam": {
        "load_n": ("하중", "N", {"N": 1, "kN": 1000}),
        "length": ("길이", "mm", {"mm": 1, "cm": 10, "m": 1000}),
        "width": ("폭", "mm", {"mm": 1, "cm": 10, "m": 1000}),
        "depth": ("높이", "mm", {"mm": 1, "cm": 10, "m": 1000}),
        "load_at": ("하중 위치", "mm", {"mm": 1, "cm": 10, "m": 1000}),
        "e_mpa": ("탄성계수", "MPa", {"MPa": 1, "GPa": 1000}),
    },
    "heat": {
        "t_init": ("초기 온도", "°C", {"°C": 1}),
        "t_edge": ("가장자리 온도", "°C", {"°C": 1}),
        "duration": ("계산 시간", "s", {"s": 1, "min": 60}),
        "lx": ("판 길이", "mm", {"mm": 1, "cm": 10, "m": 1000}),
        "ly": ("판 폭", "mm", {"mm": 1, "cm": 10, "m": 1000}),
        "thickness": ("두께(표시용)", "mm", {"mm": 1, "cm": 10, "m": 1000}),
        "nx": ("격자 수", "", {"": 1}),
    },
}
DEFAULTS: dict[str, dict[str, Any]] = {
    "beam": {"load_n": 1000, "length": 400, "width": 20, "depth": 30, "load_at": 200, "e_mpa": 200000},
    "heat": {"t_init": 200, "t_edge": 20, "duration": 60, "lx": 100, "ly": 60, "thickness": 10, "nx": 31, "material": "steel"},
}
MAT_WORDS = {"steel": ("강재", "강철", "철", "스틸"), "aluminum": ("알루미늄", "알루"), "copper": ("구리", "동"), "glass": ("유리",)}
LABEL = {k: v[0] for d in PARAMS.values() for k, v in d.items()} | {"material": "재질"}
UNSUPPORTED = (
    (("응력", "안전율", "안전 ", "수명", "피로", "좌굴", "파괴", "항복"), "응력·안전율·수명은 아직 계산하지 않아 답하지 않습니다. 지금은 보의 처짐과 판의 온도 변화만 계산합니다."),
    (("진동", "고유", "공진", "충격"), "진동·동적 응답은 검증된 동역학 계산이 연결되지 않아 지원하지 않습니다. 정적 처짐만 계산합니다."),
    (("공기", "대류", "냉각수", "열전달계수", "복사"), "주변 공기·대류 냉각은 지원하지 않습니다. 지원하는 경계는 '가장자리 온도를 일정하게 고정'뿐입니다. 고정할 온도를 말씀해 주시면 적용합니다."),
)
SYSTEM_PROMPT = (
    "너는 Physics 화면의 명령 해석기다. 사용자 말을 JSON 하나로만 답한다: "
    '{"physics":{"actions":[{"op":"set","param":"load_n","value":1000,"unit":"N"},{"op":"scale","param":"load_n","factor":0.5},'
    '{"op":"ask","topic":"max_location|why_slow|evidence|result"},{"op":"show","view":"section|compare|graph|struct|field"},'
    '{"op":"compare_material","material":"aluminum"},{"op":"switch","kind":"beam|heat"},{"op":"unsupported","reason":"..."}]}} '
    "허용 param: beam(load_n,length,width,depth,load_at,e_mpa) heat(t_init,t_edge,duration,lx,ly,thickness,nx,material). "
    "사용자가 말한 숫자·단위만 쓰고 말하지 않은 조건은 만들지 않는다. '이 하중' 같은 지시어는 selection을 보고 param을 정한다. "
    "숫자 계산 결과나 설명은 쓰지 않는다. 지원하지 않는 해석(응력·수명·진동·대류)은 op=unsupported로 둔다."
)
_NUM = r"(-?\d+(?:\.\d+)?)"
_UNIT = r"(mm|cm|kN|MPa|GPa|min|°C|℃|도|N|m|s|초|분|K)"


def _norm_unit(u: str) -> str:
    return {"℃": "°C", "도": "°C", "초": "s", "분": "min"}.get(u, u)


def _material_of(text: str) -> str | None:
    for k, ws in MAT_WORDS.items():
        if any(w in text for w in ws):
            return k
    return None


def _e_of(material: str) -> tuple[float, str] | None:
    try:
        from cont.dialogue.studio_structure import material_modulus
        return material_modulus(material)
    except Exception:
        return None


# ---------------------------------------------------------------- 규칙 해석(테스트 모드: AI 모델 미호출)
def rules_parse(text: str, state: Mapping[str, Any]) -> list[dict[str, Any]]:
    kind = state.get("kind", "beam")
    t = text.strip()
    acts: list[dict[str, Any]] = []
    for kws, why in UNSUPPORTED:
        if any(k in t for k in kws):
            return [{"op": "unsupported", "reason": why}]
    if re.search(r"(^|\s)판|열|온도|식|뜨거|차갑|가장자리", t) and "보" not in t.replace("보여", "").replace("보기", "").replace("보면", ""):
        want = "heat"
    elif re.search(r"보(를|가|의|는|에|\s|$)|처짐|휘|하중|지지|받치", t):
        want = "beam"
    else:
        want = kind
    if want != kind:
        acts.append({"op": "switch", "kind": want})
        kind = want
    pend = state.get("pending") or {}
    if pend.get("op") == "hole":
        q = re.search(_NUM + r"\s*(mm)?", t)
        if q:
            return acts + [{"op": "hole", "d": float(q.group(1)), "center": True}]
    if pend.get("op") == "set" and pend.get("param"):
        q = re.search(_NUM + r"\s*" + _UNIT + "?", t)
        if q:
            u = _norm_unit(q.group(2)) if q.group(2) else None
            acts.append({"op": "set", "param": pend["param"], "value": float(q.group(1)), "unit": u, "src": "user"})
            return acts
    # 대기 중인 질문에 대한 답(숫자·%)
    m = re.search(_NUM + r"\s*%", t)
    if pend.get("op") == "scale" and m:
        pct = float(m.group(1)) / 100
        acts.append({"op": "scale", "param": pend["param"], "factor": 1 + pct if pend.get("dir", 1) > 0 else 1 - pct, "compare": bool(pend.get("compare"))})
        return acts
    sel = state.get("selection") or {}
    clauses = [c for c in re.split(r"[,.;]|고\s|며\s|하고\s", t) if c.strip()]
    for c in clauses:
        acts += _clause(c, kind, sel, state)
    return acts or [{"op": "unknown"}]


def _param_of(c: str, kind: str, sel: Mapping[str, Any]) -> str | None:
    kws = {
        "beam": [("load_at", ("하중 위치", "위치", "가운데", "중앙", "중간")), ("load_n", ("하중", "힘", "N", "kN")), ("length", ("길이",)), ("width", ("폭", "너비")), ("depth", ("높이", "두께", "깊이")), ("e_mpa", ("탄성", "영률"))],
        "heat": [("t_init", ("초기", "처음", "뜨거운", "뜨겁")), ("t_edge", ("가장자리", "경계", "변", "테두리", "차갑", "식혀")), ("duration", ("시간", "동안")), ("lx", ("길이", "가로")), ("ly", ("폭", "세로")), ("thickness", ("두께",)), ("nx", ("격자",))],
    }[kind]
    for p, ws in kws:
        if any(w in c for w in ws):
            return p
    typ = sel.get("type")
    if typ == "load" and kind == "beam":
        return "load_n"
    if typ == "edge" and kind == "heat":
        return "t_edge"
    return None


def _clause(c: str, kind: str, sel: Mapping[str, Any], state: Mapping[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    sm = re.search(r"절반|반으로|반\s*으로|반만", c)
    dbl = re.search(r"(두|2)\s*배|곱절", c)
    pct = re.search(_NUM + r"\s*%\s*(늘|증가|키|올|줄|감소|낮|내)", c)
    times = re.search(_NUM + r"\s*배", c)
    up = bool(re.search(r"늘|키우|올|높|크게|증가|두껍", c))
    down = bool(re.search(r"줄|낮|내려|작게|감소|얇", c))
    if re.search(r"구멍|홀|관통", c):
        d = re.search(_NUM + r"\s*mm", c)
        if kind != "heat":
            return [{"op": "unsupported", "reason": "구멍은 현재 판에만 지원합니다(보에는 구멍 연산이 없습니다)."}]
        if not d:
            return [{"op": "need", "what": "hole", "text": "구멍 지름을 mm로 알려주세요. 위치를 말하지 않으면 판 가운데에 만듭니다."}]
        return [{"op": "hole", "d": float(d.group(1)), "center": not re.search(r"x|위치|에서", c)}]
    if re.search(r"단면|잘라|자른|내부", c):
        out.append({"op": "show", "view": "section"})
    elif re.search(r"비교", c):
        mat = _material_of(c)
        out.append({"op": "compare_material", "material": mat} if (kind == "heat" and mat) else {"op": "show", "view": "compare"})
    elif re.search(r"그래프|변화를 보여|에 따른|추이", c):
        out.append({"op": "show", "view": "graph"})
    if re.search(r"어디.*(휘|처지|많이|가장)|가장 많이|최대", c) and re.search(r"휘|처짐|어디|위치|뜨겁|온도", c):
        out.append({"op": "ask", "topic": "max_location"})
    if re.search(r"왜.*(늦|느리|천천|안 ?식)", c):
        out.append({"op": "ask", "topic": "why_slow"})
    if re.search(r"근거|어떻게 계산|어떤 방법|가정", c):
        out.append({"op": "ask", "topic": "evidence"})
    if out:
        return out
    param = _param_of(c, kind, sel)
    qs = [(float(a), _norm_unit(u)) for a, u in re.findall(_NUM + r"\s*" + _UNIT, c)]
    mat = _material_of(c)
    if kind == "heat" and mat and not qs and re.search(r"바꿔|변경|로 해", c):
        return [{"op": "set", "param": "material", "value": mat, "src": "user"}]
    if re.search(r"가운데|중앙", c) and kind == "beam" and "load_at" == param:
        out.append({"op": "set", "param": "load_at", "value": "center", "src": "user"})
        if qs:
            out.append({"op": "set", "param": "load_n", "value": qs[0][0], "unit": qs[0][1], "src": "user"})
        return out
    if re.search(r"받치|지지|고정", c) and kind == "beam" and not qs:
        return [{"op": "ack", "text": "양 끝 핀·롤러 단순지지가 기본 지지 조건입니다. 다른 지지 조건은 아직 지원하지 않습니다."}]
    mm = re.search(_NUM + r"\s*[x×*]\s*" + _NUM, c)
    if kind == "heat" and mm and re.search(r"판|크기|mm", c):
        rest = re.sub(_NUM + r"\s*[x×*]\s*" + _NUM + r"\s*(mm|cm|m)?", " ", c)
        return [{"op": "set", "param": "lx", "value": float(mm.group(1)), "unit": "mm", "src": "user"}, {"op": "set", "param": "ly", "value": float(mm.group(2)), "unit": "mm", "src": "user"}] + (_clause(rest, kind, sel, state) if re.search(_NUM, rest) else [])
    if sm or dbl or pct or times:
        if param is None:
            return [{"op": "need", "what": "param", "text": "어느 조건을 바꿀까요? 하중·길이·높이 중 하나를 선택하거나 말씀해 주세요." if kind == "beam" else "어느 조건을 바꿀까요? 온도·판 크기 중 하나를 말씀해 주세요."}]
        f = 0.5 if sm else (2.0 if dbl else None)
        if pct:
            f = 1 + float(pct.group(1)) / 100 if re.match(r"늘|증가|키|올", pct.group(2)) else 1 - float(pct.group(1)) / 100
        if times and f is None:
            f = float(times.group(1))
        return [{"op": "scale", "param": param, "factor": f}]
    if qs and param:
        a, u = qs[0]
        out.append({"op": "set", "param": param, "value": a, "unit": u, "src": "user"})
        if mat and kind == "beam":
            out.append({"op": "set", "param": "material", "value": mat, "src": "user"})
        return out
    if qs and kind == "beam":
        a, u = qs[0]
        pm = {"N": "load_n", "kN": "load_n", "mm": "length", "cm": "length", "m": "length", "MPa": "e_mpa", "GPa": "e_mpa"}.get(u)
        if pm:
            out.append({"op": "set", "param": pm, "value": a, "unit": u, "src": "user"})
    elif qs and kind == "heat":
        a, u = qs[0]
        if u in ("°C", "K"):
            out.append({"op": "set", "param": "t_edge" if re.search(r"차갑|식|가장자리|경계", c) else "t_init", "value": a, "unit": u, "src": "user"})
    if mat and kind == "beam" and not any(o["op"] == "set" and o["param"] == "material" for o in out):
        out.append({"op": "set", "param": "material", "value": mat, "src": "user"})
    if re.search(r"차갑|식혀|냉각", c) and not qs and kind == "heat":
        return [{"op": "need", "what": "value", "param": "t_edge", "text": "가장자리를 몇 °C로 일정하게 유지할까요? (지원하는 경계는 고정 온도입니다)"}]
    if (up or down) and param and not out:
        return [{"op": "need", "what": "amount", "param": "depth" if param == "depth" else param, "dir": 1 if up else -1, "compare": bool(re.search(r"얼마나|좋아|비교", c)),
                 "text": f"{LABEL[param]}를 얼마나 {'늘릴' if up else '줄일'}까요? 예: 20% 또는 {'40mm' if param in ('depth', 'length', 'width') else '값'}."}]
    if re.search(r"만들|생성|보여줘|만들어", c) and not out:
        out.append({"op": "ack", "text": "기본 조건으로 표시했습니다."})
    return out


# ---------------------------------------------------------------- LLM 경로(cont.llm 어댑터만 사용)
def llm_parse(text: str, state: Mapping[str, Any], provider: Any) -> list[dict[str, Any]] | None:
    from cont.llm.base import Message
    ctx = {"kind": state.get("kind"), "params": state.get("params"), "selection": state.get("selection")}
    r = provider.complete([Message("system", SYSTEM_PROMPT), Message("user", json.dumps(ctx, ensure_ascii=False) + "\n" + text)])
    raw = r.text.strip()
    if raw.startswith("```"):
        raw = raw.strip("`").removeprefix("json").strip()
    try:
        obj, _ = json.JSONDecoder().raw_decode(raw)
        acts = obj["physics"]["actions"]
    except (ValueError, KeyError, TypeError):
        return None
    ok = [a for a in acts if isinstance(a, dict) and a.get("op") in {"set", "scale", "ask", "show", "compare_material", "switch", "unsupported"}]
    return ok or None


# ---------------------------------------------------------------- 검증·적용
def _convert(kind: str, param: str, value: Any, unit: str | None) -> float | str:
    if param == "material":
        if value not in data.MATERIALS:
            raise ViewerDataError(f"재질은 {', '.join(data.MATERIALS)} 중 하나여야 합니다")
        return value
    if param not in PARAMS[kind]:
        raise ViewerDataError(f"'{param}'은 {kind} 해석에서 바꿀 수 있는 조건이 아닙니다")
    _, std, conv = PARAMS[kind][param]
    u = _norm_unit(unit) if unit else std
    if u == "K" and std == "°C":
        return float(value) - 273.15
    if u not in conv:
        raise ViewerDataError(f"{LABEL[param]}의 단위는 {', '.join(conv) or '없음'} 중 하나여야 합니다(받은 단위: {unit})")
    return float(value) * conv[u]


SMALL_DEFLECTION = 0.02          # 처짐/길이가 이보다 크면 작은 변형 가정(선형 해석식)을 벗어난다


def small_def_warning(max_mm: float, length_mm: float) -> str:
    return f"처짐 {max_mm:.6g} mm가 길이의 {max_mm / length_mm * 100:.3g}%로 작은 변형 가정(약 {SMALL_DEFLECTION * 100:.0f}% 이하)을 벗어나 이 결과는 신뢰할 수 없습니다. 하중·치수를 줄이거나 비선형 해석이 필요합니다."


def _fmt(v: float) -> str:
    return f"{v:.6g}"


def payload_for(kind: str, params: Mapping[str, Any]) -> dict[str, Any]:
    return data.beam_payload(dict(params)) if kind == "beam" else data.heat_payload(dict(params))


def status_of(kind: str, hole: Mapping[str, Any] | None, cadd: dict[str, Any] | None) -> dict[str, str]:
    """형상 생성·해석 지원·계산 성공·정확도 검증은 서로 다른 상태다(하나가 참이어도 다른 것을 보장하지 않는다)."""
    shape = ("CAD 솔리드 유효" if cadd and cadd.get("valid_solid") else "CAD 검사 못 함(엔진 없음 또는 실패)") if cadd is not None else "CAD 엔진 없음: 화면 메시만"
    supported = hole is None
    return {"형상 생성": shape,
            "해석 지원": "지원(보 해석식)" if kind == "beam" and supported else ("지원(직사각형 판 2D 열전도)" if supported else "미지원(구멍 판)"),
            "계산 성공": "성공" if supported else "해당 없음(구멍 판은 계산하지 않음)",
            "정확도 검증": "기준해(해석해)와 일치" if kind == "beam" and supported else ("푸리에 기준해·격자 수렴 비교 가능(자세히)" if supported else "해당 없음"),
            "현실 검증": "미수행(재료 상수는 대표값, 실측과 비교하지 않음)"}


def evidence_card(kind: str, params: Mapping[str, Any], p: dict[str, Any], sources: Mapping[str, str], hole: Mapping[str, Any] | None = None) -> dict[str, Any]:
    card = _evidence_core(kind, params, p, sources)
    try:
        cadd = cad.describe("plate" if kind == "heat" else kind, dict(params), dict(hole) if hole else None)
    except Exception as e:                       # CAD 실패가 계산 근거 표시를 막지 않는다
        cadd = {"valid_solid": False, "error": str(e)}
    card["status"] = status_of(kind, hole, cadd)
    card["detail"]["cad"] = cadd
    if hole:
        card["check"] = "⚠ " + (cadd or {}).get("analysis_note", "구멍 판은 해석 가능으로 표시하지 않습니다.") + " 아래 계산 결과는 구멍 없는 판 기준입니다."
    return card


def _evidence_core(kind: str, params: Mapping[str, Any], p: dict[str, Any], sources: Mapping[str, str]) -> dict[str, Any]:
    if kind == "beam":
        d = p["results"]["deflection"]
        inp = d["inputs"]
        return {
            "result": f"최대 처짐 {_fmt(d['max_mm'])} mm · 하중 위치 x={_fmt(d['max_at_x_mm'])} mm",
            "conditions": f"하중 {_fmt(inp['P'])} N (위치 {_fmt(inp['load_at'])} mm) · 양 끝 핀·롤러 단순지지 · E {_fmt(inp['E'])} MPa",
            "method": "선형 탄성 보 해석식(오일러–베르누이) · 작은 변형 가정 · 해석해",
            "check": ("⚠ " + small_def_warning(d["max_mm"], inp["L"]) if d["max_mm"] / inp["L"] > SMALL_DEFLECTION else "탄성계수 출처와 적용 재료를 확인하세요. 전단 변형·접촉·국부 응력은 포함하지 않습니다."),
            "detail": {"inputs": inp, "units": p.get("units"), "sources": dict(sources), "fingerprint": d["fingerprint"], "scope": "집중하중 하나 · 단순지지"},
        }
    T = p["results"]["temperature"]
    q = T["quality"]
    tt = p["time"]["times"][-1]
    return {
        "result": f"{_fmt(tt)} s 동안 {_fmt(T['min'])}~{_fmt(T['max'])} °C 범위 · 판 {params['lx']}×{params['ly']} mm",
        "conditions": f"초기 {params['t_init']} °C · 네 변 {params['t_edge']} °C 고정 · 재질 {p['geometry']['material_label']}",
        "method": f"2차원 열전도 유한차분(크랭크–니콜슨) · 내부 {q['internal_steps']}단계 · 시각 사이 보간 없음",
        "check": ("격자가 거칠어 초기 구간 오차가 큽니다. 격자 수를 늘려 확인하세요." if not q["resolution_ok"] else "두께는 표시용입니다(2차원 가정). 격자·시간 수렴 값은 '자세히'에서 확인합니다."),
        "detail": {"inputs": T["inputs"], "sources": dict(sources), "quality": q},
    }


def _center_stats(p: dict[str, Any]) -> dict[str, float]:
    T = p["results"]["temperature"]
    nx, ny = T["nx"], T["ny"]
    times = p["time"]["times"]
    t0, te = T["inputs"]["t_init_C"], T["inputs"]["t_edge_C"]
    half = (t0 + te) / 2
    lx = T["inputs"]["lx_mm"]
    ci, cj = nx // 2, ny // 2
    near = 2  # 변에서 두 번째 칸 안쪽 = 변 근처
    out: dict[str, float] = {"half": half, "d_edge_mm": min(T["inputs"]["lx_mm"], T["inputs"]["ly_mm"]) / 2}
    for name, (i, j) in (("center", (ci, cj)), ("near", (near, cj))):
        tcross = None
        for fr, arr in zip(times, T["frames"]):
            v = arr[j * nx + i]
            if (t0 > te and v <= half) or (t0 < te and v >= half):
                tcross = fr
                break
        out[name + "_t"] = tcross if tcross is not None else float("nan")
        out[name + "_end"] = T["frames"][-1][j * nx + i]
    out["near_dx_mm"] = near * lx / (nx - 1)
    return out


def handle(text: str, state: Mapping[str, Any], provider: Any = None) -> dict[str, Any]:
    """대화 한 번을 처리한다. state: {kind, params, sources, selection, pending}. 상태 저장은 클라이언트가 한다(서버는 무상태)."""
    kind = state.get("kind", "beam")
    engine = {"mode": "rules", "label": "규칙 해석(테스트 모드 · AI 모델 미호출)"}
    acts = None
    if provider is not None and getattr(provider, "name", "") != "echo":
        try:
            acts = llm_parse(text, state, provider)
            if acts:
                engine = {"mode": "llm", "label": f"{provider.name} · {getattr(provider, 'model', '')}", "provider": provider.name}
            else:
                engine["fallback"] = "AI 출력을 명령으로 읽지 못해 규칙 해석을 썼습니다"
        except Exception as e:  # 공급자 오류는 대화를 막지 않고 규칙 해석으로 처리
            engine["fallback"] = f"AI 호출 실패({type(e).__name__}): 규칙 해석을 썼습니다"
    acts = acts or rules_parse(text, state)
    params = dict(DEFAULTS[kind]) | dict(state.get("params") or {})
    sources = {k: "기본 제안값" for k in params} | dict(state.get("sources") or {})
    reply: list[str] = []
    ui: dict[str, Any] = {}
    changes: list[dict[str, Any]] = []
    pending = None
    out_kind = kind
    hole = dict(state["hole"]) if state.get("hole") else None
    before = None
    try:
        before = payload_for(kind, params)
    except ViewerDataError:
        pass
    for a in acts:
        op = a.get("op")
        try:
            if op == "switch":
                out_kind = a["kind"]
                params = dict(DEFAULTS[out_kind])
                sources = {k: "기본 제안값" for k in params}
                before = payload_for(out_kind, params)
                reply.append(f"{'보' if out_kind == 'beam' else '판 열전달'} 화면으로 전환했습니다(기본 조건).")
            elif op == "hole":
                lx, ly = float(params["lx"]), float(params["ly"])
                hx, hz = (lx / 2, ly / 2) if a.get("center", True) else (lx / 2, ly / 2)
                m = cad.build("plate", {"lx": lx, "ly": ly, "thickness": float(params["thickness"])}, {"d": a["d"], "x": hx, "z": hz})
                hole = {"d": a["d"], "x": hx, "z": hz}
                v = cad.validate(m)
                reply.append(f"지름 {_fmt(a['d'])} mm 관통 구멍을 판 가운데({_fmt(hx)}, {_fmt(hz)} mm)에 CAD 솔리드로 만들었습니다(유효·부피 {_fmt(v['volume_mm3'])} mm³). " + v["analysis_note"] + " 3D 화면의 메시는 아직 구멍을 그리지 않으며 계산 결과는 구멍 없는 판 기준입니다.")
            elif op == "unsupported":
                reply.append(a.get("reason", "지원하지 않는 해석입니다."))
            elif op == "ack":
                reply.append(a["text"])
            elif op == "need":
                reply.append(a["text"])
                if a.get("what") == "hole":
                    pending = {"op": "hole"}
                if a.get("what") == "amount":
                    pending = {"op": "scale", "param": a["param"], "dir": a.get("dir", 1), "compare": a.get("compare", False)}
                elif a.get("what") == "value":
                    pending = {"op": "set", "param": a.get("param")}
            elif op in ("set", "scale"):
                p0 = a["param"]
                if op == "scale":
                    if p0 not in PARAMS[out_kind]:
                        raise ViewerDataError(f"'{p0}'은 비율로 바꿀 수 없는 조건입니다")
                    if a.get("factor") is None or a["factor"] <= 0:
                        raise ViewerDataError("비율이 올바르지 않습니다")
                    new = float(params[p0]) * float(a["factor"])
                    src = "사용자 확정(비율 적용)"
                elif a.get("value") == "center":
                    new, src = float(params["length"]) / 2, "사용자 확정(가운데)"
                else:
                    new = _convert(out_kind, p0, a["value"], a.get("unit"))
                    src = "사용자 확정"
                if p0 == "material":
                    if out_kind == "heat":
                        params["material"], sources["material"] = new, src
                        changes.append({"param": "material", "label": "재질", "old": state.get("params", {}).get("material", DEFAULTS["heat"]["material"]), "new": new, "unit": "", "source": src})
                    else:
                        e = _e_of(new)
                        if e is None:
                            raise ViewerDataError("이 재질의 탄성계수 자료를 찾지 못했습니다. 탄성계수(MPa)를 직접 말씀해 주세요")
                        old = params["e_mpa"]
                        params["e_mpa"], sources["e_mpa"] = e[0], f"재료 자료값({new}: {e[1]})"
                        changes.append({"param": "e_mpa", "label": "탄성계수", "old": old, "new": e[0], "unit": "MPa", "source": sources["e_mpa"]})
                    continue
                if p0 == "length" and out_kind == "beam" and float(params["load_at"]) > new:
                    raise ViewerDataError(f"하중 위치({_fmt(float(params['load_at']))} mm)가 새 길이({_fmt(new)} mm)보다 큽니다. 하중 위치를 함께 말씀해 주세요")
                old = params[p0]
                if p0 == "nx":
                    new = int(round(new))
                params[p0] = new
                sources[p0] = src
                changes.append({"param": p0, "label": LABEL[p0], "old": old, "new": new, "unit": PARAMS[out_kind][p0][1], "source": src})
            elif op == "show":
                ui["view"] = a["view"]
                if a["view"] == "graph":
                    ui["graphs"] = True
                reply.append({"section": "단면 보기로 전환했습니다(표시 변경이며 형상은 그대로입니다).", "compare": "비교 보기로 전환했습니다.", "graph": "그래프를 펼쳤습니다.", "struct": "구조 보기로 전환했습니다.", "field": "결과 보기로 전환했습니다."}.get(a["view"], "보기를 바꿨습니다."))
            elif op == "compare_material":
                ui["view"] = "compare"
                ui["b_material"] = a["material"]
                reply.append(f"재질만 {data.MATERIALS[a['material']]['label']}(으)로 바꿔 같은 조건을 계산하고, 현재 재질(A)과 나란히 비교합니다.")
            elif op == "ask":
                ui.setdefault("asks", []).append(a["topic"])
            elif op == "unknown":
                reply.append("명령으로 이해하지 못했습니다. 예: '하중을 반으로 줄여줘', '가장자리를 20도로 유지해줘', '어디가 가장 많이 휘나요?'")
        except (ViewerDataError, cad.CadError) as e:
            return {"ok": False, "reply": str(e), "engine": engine, "kind": out_kind, "pending": None, "changes": [], "ui": {}}
    try:
        now = payload_for(out_kind, params)
    except ViewerDataError as e:
        return {"ok": False, "reply": str(e), "engine": engine, "kind": out_kind, "pending": None, "changes": [], "ui": {}}
    same = [c for c in changes if c["old"] == c["new"]]
    changes = [c for c in changes if c["old"] != c["new"]]
    if same and not changes:
        reply.append("이미 같은 조건입니다: " + " · ".join(f"{c['label']} {_fmt(float(c['new'])) if not isinstance(c['new'], str) else c['new']}{(' ' + c['unit']) if c['unit'] else ''}" for c in same) + ". 조건을 그대로 두고 결과를 보여드립니다.")
    # 변경 요약과 이전/현재 비교는 계산 결과에서 읽는다
    if changes:
        parts = [f"{c['label']} {_fmt(float(c['old'])) if not isinstance(c['old'], str) else c['old']}→{_fmt(float(c['new'])) if not isinstance(c['new'], str) else c['new']}{(' ' + c['unit']) if c['unit'] else ''}" for c in changes]
        reply.append("적용: " + " · ".join(parts) + ".")
        if out_kind == "beam" and now["results"]["deflection"]["max_mm"] / now["results"]["deflection"]["inputs"]["L"] > SMALL_DEFLECTION:
            reply.append("⚠ " + small_def_warning(now["results"]["deflection"]["max_mm"], now["results"]["deflection"]["inputs"]["L"]))
        if out_kind == "beam" and before and before["kind"] == "beam":
            a0, a1 = before["results"]["deflection"]["max_mm"], now["results"]["deflection"]["max_mm"]
            reply.append(f"최대 처짐 {_fmt(a0)} → {_fmt(a1)} mm (이전 대비 {a1 / a0 * 100:.0f}%).")
        elif out_kind == "heat":
            reply.append("계산을 다시 해서 시간 변화를 갱신했습니다.")
    for topic in ui.get("asks", []):
        reply.append(_answer(topic, out_kind, params, now, state.get("selection") or {}))
    card = evidence_card(out_kind, params, now, sources, hole if out_kind == "heat" else None)
    if changes or out_kind != kind:
        now["evidence"] = card
    return {"ok": True, "reply": "\n".join(reply) if reply else "변경 사항이 없습니다.", "kind": out_kind, "params": params, "sources": sources, "changes": changes,
            "payload": now if (changes or out_kind != kind) else None, "ui": ui, "evidence": card, "pending": pending, "engine": engine,
            "hole": hole if out_kind == "heat" else None, "previous_max_mm": (before["results"]["deflection"]["max_mm"] if before and before["kind"] == "beam" else None)}


def _answer(topic: str, kind: str, params: Mapping[str, Any], p: dict[str, Any], sel: Mapping[str, Any]) -> str:
    if topic == "evidence":
        c = evidence_card(kind, params, p, {})
        return f"{c['result']}. 조건: {c['conditions']}. 방법: {c['method']}. 확인할 점: {c['check']}"
    if kind == "beam":
        d = p["results"]["deflection"]
        if topic in ("max_location", "result"):
            return f"가장 많이 휘는 곳은 x = {_fmt(d['max_at_x_mm'])} mm(하중 작용 위치 부근)이고, 최대 처짐은 {_fmt(d['max_mm'])} mm입니다. 장면에 표시했습니다."
        return "이 질문은 보 해석에서 지원하지 않습니다."
    s = _center_stats(p)
    if topic == "why_slow":
        near = f"변에서 {_fmt(s['near_dx_mm'])} mm 안쪽은 {_fmt(s['near_t'])} s" if s["near_t"] == s["near_t"] else "변 근처는 계산 시간 안에 절반 온도에 도달하지 않았고"
        cen = f"중심은 {_fmt(s['center_t'])} s" if s["center_t"] == s["center_t"] else "중심은 계산 시간 안에 절반 온도에 도달하지 않았습니다"
        return (f"고정 온도 변에서 열이 빠져나가는데, 중심은 가장 가까운 변까지 {_fmt(s['d_edge_mm'])} mm로 가장 멀어 변에서 생긴 온도 변화가 도달하는 데 시간이 걸립니다. "
                f"계산에서 초기·변 온도의 중간({_fmt(s['half'])} °C)에 도달한 시각은 {near}, {cen}. (시각은 계산 프레임 간격 단위이며 보간하지 않았습니다.) 마지막 시각 중심 온도는 {_fmt(s['center_end'])} °C입니다.")
    if topic in ("max_location", "result"):
        return f"계산 마지막 시각에 가장 뜨거운 곳은 변에서 가장 먼 판 중심 부근이며 {_fmt(s['center_end'])} °C입니다."
    return "이 질문은 열 해석에서 지원하지 않습니다."

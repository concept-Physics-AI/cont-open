"""Physics 화면의 대화 명령 계층.

흐름: 말 → 구조화 명령(규칙 해석 또는 `cont_models.llm` 어댑터의 JSON) → 대상·단위·지원 범위 검증 → 조건 변경 → 계산 →
계산 결과에서 읽은 숫자로 답변·근거 카드를 만든다. LLM은 명령 JSON만 만들고 숫자·조건은 항상 계산 결과에서 가져온다.
요청하지 않은 물리 조건은 넣지 않고, 모자란 값은 짧게 되묻는다. 지원하지 않는 해석은 가능한 범위를 설명한다.
공급자 SDK는 직접 부르지 않는다(`cont_models.llm`만 사용).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import threading
import time
import uuid
from typing import Any, Mapping

from cont.view.phys3d import cad, cadjob, data, look, step_store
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
def _unit_table() -> str:
    return "; ".join(f"{k}={v[0]}({v[1]})" for kind, d in PARAMS.items() for k, v in d.items())


_EXAMPLES = (
    ("길이 400mm 강재 보를 만들어줘", [{"op": "switch", "kind": "beam"}, {"op": "set", "param": "length", "value": 400, "unit": "mm"}]),
    ("양 끝을 받치고 가운데에 1000N 하중을 걸어줘(보 길이 400)", [{"op": "set", "param": "load_n", "value": 1000, "unit": "N"}, {"op": "set", "param": "load_at", "value": 200, "unit": "mm"}]),
    ("이 하중을 반으로 줄여줘", [{"op": "scale", "param": "load_n", "factor": 0.5}]),
    ("계산해줘 / 최대 처짐은?", [{"op": "ask", "topic": "result"}]),
    ("하중이 바뀐 이유와 결과 변화를 설명해줘", [{"op": "ask", "topic": "change"}]),
    ("가로 100mm 세로 60mm 두께 10mm 판을 만들어줘", [{"op": "switch", "kind": "heat"}, {"op": "set", "param": "lx", "value": 100, "unit": "mm"}, {"op": "set", "param": "ly", "value": 60, "unit": "mm"}, {"op": "set", "param": "thickness", "value": 10, "unit": "mm"}]),
    ("판 길이를 120mm로 늘려줘", [{"op": "set", "param": "lx", "value": 120, "unit": "mm"}]),
    ("판 가운데에 지름 10mm 구멍을 뚫어줘", [{"op": "switch", "kind": "heat"}, {"op": "hole", "d": 10}]),
)
SYSTEM_PROMPT = (
    "너는 Physics 화면의 명령 해석기다. 사용자 말을 JSON 하나로만 답한다(설명 문장 금지): "
    '{"physics":{"actions":[...]}} . 허용 action: '
    '{"op":"set","param":P,"value":숫자,"unit":단위} · {"op":"scale","param":P,"factor":숫자} · '
    '{"op":"hole","d":지름mm,"x":mm,"y":mm} (x,y 생략하면 판 가운데) · {"op":"edit_hole","index":구멍번호,"d":mm,"x":mm,"y":mm} · '
    '{"op":"ask","topic":"max_location|why_slow|evidence|result|change"} (result=계산 결과·최대 처짐, change=직전 조건 변경의 이유와 결과 변화) · {"op":"show","view":"section|compare|graph|struct|field"} · '
    '{"op":"fillet","edges":[모서리참조],"r":mm} · {"op":"chamfer","edges":[모서리참조],"d":mm} · {"op":"pocket","d":mm,"x":mm,"y":mm,"depth":mm} (막힌 원형 포켓) · {"op":"step","side":"x0|x1","width":mm,"height":mm} (윗면 한쪽 끝 단차) · {"op":"edit_feature","index":연산번호,"r|d|depth|width|height":mm} · '
    '{"op":"look","appearance":외형,"display":"real|analysis|overlay","lighting":조명} (화면 표현만 바꾸며 다시 계산하지 않는다; 외형=' + "|".join(look.LOOKS) + ', 조명=' + "|".join(look.LIGHTS) + ') · '
    '{"op":"compare_geometry"} (이전·직전 형상, 바꾸기 전 모양과 비교하거나 겹쳐 보기) · {"op":"export_step"} · {"op":"compare_material","material":M} · {"op":"switch","kind":"beam|heat"} · '
    '{"op":"need","text":"되물을 한국어 한 문장"} · {"op":"unsupported","reason":"한국어 한 문장"}. '
    "허용 P(표준 단위): " + _unit_table() + "; heat의 material=steel|aluminum|copper|glass. "
    "단위를 말하지 않은 값은 표준 단위로 읽고 단위를 되묻지 않는다(unit은 생략 가능). '가운데'는 현재 params.length의 절반(mm)이다. '반으로 줄여줘'는 scale factor 0.5, '두 배'는 2다. "
    "need는 위 목록으로 표현할 수 없고 값을 추측할 수도 없을 때만 쓰며, need 문장에 파라미터 영문 이름을 나열하지 않는다. 계산 결과·최대 처짐·'계산해줘'는 ask result, 변화의 이유·설명 요청은 ask change다(unsupported로 두지 않는다). "
    "판(plate)은 switch heat 뒤 lx(길이)·ly(폭)·thickness(두께)로만 만든다(length·width·depth는 보 전용이다). 구멍 좌표 x,y는 판 모서리에서 잰 mm, 판은 x=길이 방향 y=폭 방향이다. 모서리참조: vert.x0y0|vert.x1y0|vert.x0y1|vert.x1y1(세로 모서리), top.x0|x1|y0|y1, bottom.x0|x1|y0|y1. 모서리를 확정할 수 없으면 need. "
    "사용자가 말한 숫자·단위만 쓰고, 말하지 않은 값은 만들거나 추측하지 말고 need로 한 번만 묻는다. 이미 state에 확정된 값은 다시 묻지 않는다. "
    "'이 하중/이 구멍' 같은 지시어는 selection을 보고 대상을 정한다(구멍이 여러 개인데 selection이 없으면 need). "
    "pending은 직전에 되물은 질문이다. 사용자 말이 그 질문의 답이 아니면 pending을 무시하고 새 요청으로 처리한다. edit_feature의 index는 features 목록 번호(1부터)이며 같은 종류가 하나뿐이거나 selection이 곡면이면 되묻지 않고 그 번호를 쓴다('이 필렛'). 필렛 반지름을 바꾸는 요청은 edit_feature(r)이다. 숫자 계산 결과나 물리 설명은 쓰지 않는다. 응력·안전율·수명·진동·대류(공기 냉각)는 op=unsupported로 둔다. "
    "양 끝 단순 지지는 기본 조건이라 별도 action이 필요 없으니 나머지 값(하중·위치)만 set으로 만든다. actions를 빈 목록으로 두지 않는다. "
    "예시: " + " ".join(f"[{t} → {json.dumps({'physics': {'actions': a}}, ensure_ascii=False)}]" for t, a in _EXAMPLES)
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
    if kind == "heat" and (state.get("holes") or state.get("hole")):
        fem_op = _fem_op(t, state)
        if fem_op:
            return [fem_op]
    for kws, why in UNSUPPORTED:
        if any(k in t for k in kws):
            return [{"op": "unsupported", "reason": why}]
    lk, dm, lt = look.find(look.LOOKS, t), look.find(look.DISPLAYS, t), look.find(look.LIGHTS, t)
    if (lk or dm or lt) and re.search(r"보여|보이|바꿔|해줘|보기|로 |으로 |조명|외형|질감", t) and not re.search(r"\d\s*(mm|cm|N|kN|MPa|GPa|°C|도)\b", t):
        return [{"op": "look", **({"appearance": lk} if lk else {}), **({"display": dm} if dm else {}), **({"lighting": lt} if lt else {})}]
    if re.search(r"(바뀐|변경|달라진|줄인|늘린).{0,8}(이유|원인|결과)|결과.{0,3}변화|변화.{0,6}설명|변화.{0,12}영향", t):
        return [{"op": "ask", "topic": "change"}]
    if re.search(r"STEP|스텝|step", t) and re.search(r"저장|내보|만들|파일|뽑", t):
        return [{"op": "export_step"}]
    if re.search(r"(이전|직전|예전|원래)\s*(형상|모양|도면|CAD|버전)|전\s*형상|바꾸기\s*전|수정\s*전|(형상|모양).{0,6}비교", t):
        return [{"op": "compare_geometry"}]
    if re.search(r"필렛|라운드|둥글|모따기|챔퍼|포켓|단차|계단|홈을? ?(파|내)", t):
        got = _feature_clause(t, state.get("selection") or {}, state)
        return ([{"op": "switch", "kind": "heat"}] if kind != "heat" else []) + got
    if (state.get("pending") or {}).get("op") in ("fillet", "chamfer", "pocket", "step", "edit_feature"):
        got = _feature_clause(t, state.get("selection") or {}, state, state["pending"])
        if got:
            return got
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
    if pend.get("op") in ("hole", "edit_hole"):
        got = _hole_clause(t, "heat", state.get("selection") or {}, state, pend)
        if got:
            return acts + got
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
    if re.search(r"구멍|홀|관통|지름", c) or (sel.get("type") == "hole" and re.search(_NUM + r"\s*mm", c)):
        if kind != "heat":
            return [{"op": "unsupported", "reason": "구멍은 현재 판에만 지원합니다(보에는 구멍 연산이 없습니다)."}]
        return _hole_clause(c, kind, sel, state, None)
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


_SIDE = {"왼쪽": "x0", "오른쪽": "x1", "앞": "y0", "뒤": "y1", "앞쪽": "y0", "뒤쪽": "y1"}


def _edges_from_text(c: str, sel: Mapping[str, Any]) -> list[str] | None:
    """말에서 모서리 참조를 읽는다. 확정할 수 없으면 None(되묻는다). 면 번호는 쓰지 않는다."""
    corners = ["vert.x0y0", "vert.x1y0", "vert.x0y1", "vert.x1y1"]
    if re.search(r"네 ?(개의 )?(모서리|꼭짓점|모퉁이)|세로 모서리|모서리 기둥|꼭짓점|모퉁이", c):
        return corners
    z = "bottom" if re.search(r"아랫면|아래", c) else ("top" if re.search(r"윗면|위", c) else None)
    sides = [v for k, v in (("왼쪽", "x0"), ("오른쪽", "x1"), ("앞", "y0"), ("뒤", "y1")) if k in c]
    if z and re.search(r"가장자리|테두리|둘레|전체|모두", c) and not sides:
        return [f"{z}.{s}" for s in ("x0", "x1", "y0", "y1")]
    if z and sides:
        return [f"{z}.{s}" for s in sides]
    if sel.get("type") == "face" and sel.get("id") in ("top", "bottom") and re.search(r"이 면|가장자리|테두리|모서리", c):
        return [f"{sel['id']}.{s}" for s in ("x0", "x1", "y0", "y1")]
    return None


def _feature_clause(c: str, sel: Mapping[str, Any], state: Mapping[str, Any], pend: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """필렛·모따기·포켓·단차(CAD 형상 연산)와 크기 수정을 명령으로 바꾼다. 값이 부족하면 부족한 것만 한 번 묻는다."""
    pend = dict(pend or {})
    mm = re.search(_NUM + r"\s*(mm|밀리)?", c)
    val = float(mm.group(1)) if mm and (mm.group(2) or pend or re.search(r"필렛|모따기|챔퍼|포켓|단차|깊이|높이|폭", c)) else None
    feats = state.get("features") or []
    op = pend.get("op") or ("fillet" if re.search(r"필렛|라운드|둥글", c) else "chamfer" if re.search(r"모따기|챔퍼", c) else "pocket" if re.search(r"포켓|홈", c) else "step")
    # 이미 있는 연산의 크기 수정: 선택한 면(fillet./chamfer.) 또는 "반지름을 ~로"
    ref = sel.get("ref") if sel.get("type") == "feature" else None
    if op in ("fillet", "chamfer") and (ref or (re.search(r"바꿔|수정|키워|줄여|으로 해|로 해|반지름을|반지름은|거리를|거리는", c) and not _edges_from_text(c, sel))) and feats:
        idx = pend.get("index") or (sel.get("index") if ref else None)
        same = [i for i, f in enumerate(feats, 1) if f["op"] == op]
        idx = idx or (same[0] if len(same) == 1 else None)
        if idx is None:
            return [{"op": "need", "what": "feature_index", "pending": {"op": "edit_feature", "index": None}, "text": f"{'필렛' if op == 'fillet' else '모따기'}가 여러 개입니다. 장면에서 해당 곡면(경사면)을 클릭하거나 번호를 말씀해 주세요."}]
        if val is None:
            return [{"op": "need", "what": "feature_value", "pending": {"op": "edit_feature", "index": idx}, "text": f"새 {'반지름' if op == 'fillet' else '거리'}를 mm로 알려주세요."}]
        return [{"op": "edit_feature", "index": idx, ("r" if op == "fillet" else "d"): val}]
    if pend.get("op") == "edit_feature":
        if val is None:
            return []
        f = feats[(pend["index"] or 1) - 1]
        return [{"op": "edit_feature", "index": pend["index"] or 1, ("r" if f["op"] == "fillet" else "d"): val}]
    if op in ("fillet", "chamfer"):
        edges = pend.get("edges") or _edges_from_text(c, sel)
        if not edges:
            return [{"op": "need", "what": "edges", "pending": {"op": op, "value": val}, "text": "어느 모서리인가요? 예: 판 네 모서리(세로), 윗면 가장자리 전체, 윗면 왼쪽 모서리. 면을 먼저 선택해도 됩니다."}]
        val = val if val is not None else pend.get("value")
        if val is None:
            return [{"op": "need", "what": "size", "pending": {"op": op, "edges": edges}, "text": f"{'반지름' if op == 'fillet' else '모따기 거리'}를 mm로 알려주세요."}]
        return [{"op": op, "edges": edges, ("r" if op == "fillet" else "d"): val}]
    if op == "pocket":
        d = re.search(r"지름\s*" + _NUM, c)
        dep = re.search(r"깊이\s*" + _NUM, c)
        px, py = re.search(r"x\s*=?\s*" + _NUM, c), re.search(r"y\s*=?\s*" + _NUM, c)
        need = []
        got = {k: pend.get(k) for k in ("d", "depth", "x", "y")}
        if d:
            got["d"] = float(d.group(1))
        if dep:
            got["depth"] = float(dep.group(1))
        if px and py:
            got["x"], got["y"] = float(px.group(1)), float(py.group(1))
        elif re.search(r"가운데|중앙", c):
            got["x"] = got["y"] = "center"
        if got["d"] is None:
            need.append("지름")
        if got["depth"] is None:
            need.append("깊이")
        if got["x"] is None:
            need.append("위치(x, y 또는 '가운데')")
        if need:
            return [{"op": "need", "what": "pocket", "pending": {"op": "pocket", **{k: v for k, v in got.items() if v is not None}}, "text": "막힌 포켓(바닥이 평면)을 만들려면 " + ", ".join(need) + "을(를) 알려주세요."}]
        return [{"op": "pocket", **got}]
    w = re.search(r"폭\s*" + _NUM, c)
    h = re.search(r"(높이|깊이)\s*" + _NUM, c)
    side = next((v for k, v in _SIDE.items() if k in c and v in ("x0", "x1")), None)
    got = {"width": float(w.group(1)) if w else pend.get("width"), "height": float(h.group(2)) if h else pend.get("height"), "side": side or pend.get("side")}
    need = [n for n, k in (("폭", "width"), ("높이", "height"), ("왼쪽/오른쪽 중 어느 끝인지", "side")) if got[k] is None]
    if need:
        return [{"op": "need", "what": "step", "pending": {"op": "step", **{k: v for k, v in got.items() if v is not None}}, "text": "윗면 한쪽 끝을 전폭으로 깎는 단차를 만들려면 " + ", ".join(need) + "을(를) 알려주세요."}]
    return [{"op": "step", **got}]


def _fem_op(t: str, state: Mapping[str, Any]) -> dict[str, Any] | None:
    """구멍 판 FEM 명령(응력·FEM·유한요소, 또는 FEM 조건이 이미 있을 때의 확정·반으로·계산). 수명·피로·진동은 기존 미지원 안내로 둔다."""
    if re.search(r"안전율|안전\s|수명|피로|좌굴|파괴|항복|진동|충격|공진", t):
        return None
    has_state = bool(state.get("fem_saved") or state.get("fem_pending"))
    named = re.search(r"응력|FEM|유한요소", t)
    follow = has_state and re.search(r"확정|반으로|절반|계산해|탐색", t)
    if not (named or follow):
        return None
    fm = re.search(_NUM + r"\s*(kN|N)\b", t)
    op: dict[str, Any] = {"op": "fem_hole_plate", "force_n": (float(fm.group(1)) * (1000.0 if fm.group(2) == "kN" else 1.0)) if fm else None}
    if re.search(r"탐색|제안\s*조건으로", t):
        op["mode"] = "exploratory"
    elif re.search(r"확정", t):
        op["mode"] = "confirmed"
        op["confirm"] = bool(re.search(r"이대로|확정(할게|합니다|해|했)|그대로 확정", t))
    if re.search(r"반으로|절반", t):
        op["scale"] = {"factor": 0.5}
    return op


def _hole_clause(c: str, kind: str, sel: Mapping[str, Any], state: Mapping[str, Any], pend: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """구멍 추가/수정 말을 명령으로 바꾼다. 이미 확정된 값(pend의 d, 선택한 구멍)은 다시 묻지 않는다."""
    holes = state.get("holes") or ([state["hole"]] if state.get("hole") else [])
    pend = dict(pend or {})
    nums = [float(x) for x in re.findall(_NUM, c)]
    mm = re.search(_NUM + r"\s*mm", c)
    mx = re.search(r"x\s*=?\s*" + _NUM, c)
    my = re.search(r"y\s*=?\s*" + _NUM, c)
    idx_m = re.search(r"(\d+)\s*번|구멍\s*(\d+)", c)
    idx = int(idx_m.group(1) or idx_m.group(2)) if idx_m else (sel.get("index") if sel.get("type") == "hole" else None)
    d = float(mm.group(1)) if mm else pend.get("d")
    if pend.get("op") == "edit_hole" and idx is None and len(nums) == 1 and not mm:
        idx = int(nums[0])                                 # "어느 구멍?"에 대한 답
    elif pend.get("op") == "hole" and d is None and nums and not mx:
        d = nums[0]                                        # "지름은?"에 대한 답
    pos = None
    if mx and my:
        pos = (float(mx.group(1)), float(my.group(1)))
    elif pend.get("op") == "hole" and pend.get("need") == "pos" and len(nums) >= 2 and not mm:
        pos = (nums[0], nums[1])
    elif re.search(r"가운데|중앙", c):
        pos = "center"
    editing = pend.get("op") == "edit_hole" or (pend.get("op") != "hole" and holes and (sel.get("type") == "hole" or idx is not None or re.search(r"수정|바꿔|키워|줄여|늘려|으로 해|로 해|이동|옮겨", c)) and not re.search(r"뚫|추가|새로|하나 더", c))
    if editing:
        if not holes:
            return [{"op": "need", "what": "none", "text": "수정할 구멍이 아직 없습니다. 먼저 구멍을 만들어 주세요."}]
        if idx is None:
            idx = 1 if len(holes) == 1 else None
        if idx is None:
            return [{"op": "need", "what": "hole_index", "pending": {"op": "edit_hole", "d": d}, "text": f"구멍이 {len(holes)}개입니다. 어느 구멍인가요? 장면에서 구멍 벽을 클릭하거나 번호(1~{len(holes)})로 말씀해 주세요."}]
        kw: dict[str, Any] = {}
        if d is not None:
            kw["d"] = d
        if pos not in (None, "center"):
            kw["x"], kw["y"] = pos
        if not kw:
            return [{"op": "need", "what": "hole_field", "pending": {"op": "edit_hole", "index": idx}, "text": f"구멍 {idx}의 무엇을 바꿀까요? 지름(mm) 또는 위치(x, y)를 말씀해 주세요."}]
        return [{"op": "edit_hole", "index": idx, **kw}]
    if d is None:
        return [{"op": "need", "what": "hole", "pending": {"op": "hole", "need": "d", "pos": pos}, "text": "구멍 지름을 mm로 알려주세요." + (" 위치를 말하지 않으면 판 가운데에 만듭니다." if not holes else "")}]
    if pos is None and holes:
        return [{"op": "need", "what": "hole", "pending": {"op": "hole", "need": "pos", "d": d}, "text": f"지름 {d:g} mm 구멍을 어디에 뚫을까요? 판 모서리에서 잰 x, y(mm)를 알려주세요. 예: x 30 y 20"}]
    a: dict[str, Any] = {"op": "hole", "d": d}
    if pos not in (None, "center"):
        a["x"], a["y"] = pos
    return [a]


# ---------------------------------------------------------------- LLM 경로(cont_models.llm 어댑터만 사용)
_PLATE_ALIAS = {"length": "lx", "width": "ly", "depth": "thickness", "height": "thickness"}
ALLOWED_OPS = {"look", "set", "scale", "ask", "show", "compare_material", "switch", "unsupported", "hole", "edit_hole", "compare_geometry", "export_step", "need", "fillet", "chamfer", "pocket", "step", "edit_feature"}
CALL_LOG: list[dict[str, Any]] = []


# 진단 기록 설정: 요청·응답 원문(시스템·사용자 메시지, 모델 응답 원문)은 기본으로 저장하지 않는다.
# CONT_PHYS3D_LLM_LOG_BODY=1 일 때만, 항목마다 CONT_PHYS3D_LLM_LOG_BODY_MAX(기본 4000자)로 잘라 기록한다. 이름만 .env.example에 있다.
LOG_BODY_ENV = "CONT_PHYS3D_LLM_LOG_BODY"
LOG_BODY_MAX_ENV = "CONT_PHYS3D_LLM_LOG_BODY_MAX"
LOG_BODY_MAX_DEFAULT = 4000


def log_body_enabled() -> bool:
    return os.environ.get(LOG_BODY_ENV, "").strip().lower() in ("1", "true", "yes", "on")


def _body_max() -> int:
    try:
        return max(200, min(20000, int(os.environ.get(LOG_BODY_MAX_ENV, "") or LOG_BODY_MAX_DEFAULT)))
    except ValueError:
        return LOG_BODY_MAX_DEFAULT


def _log_call(rec: dict[str, Any]) -> None:
    """실제 모델 호출 기록(성공·실패 모두). 기본 기록은 진단 정보(선택 요지·개정·명령 요지·응답 op·호출 ID·시각)만 담는다.
    원문은 log_body_enabled()일 때만 호출부가 `body` 항목으로 넣는다. CONT_PHYS3D_LLM_LOG 파일이 있으면 JSON 줄로 덧붙인다."""
    rec.setdefault("call_id", len(CALL_LOG) + 1)
    CALL_LOG.append(rec)
    del CALL_LOG[:-200]
    path = os.environ.get("CONT_PHYS3D_LLM_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _selection_brief(state: Mapping[str, Any]) -> dict[str, Any] | None:
    sel = state.get("selection")
    if not isinstance(sel, Mapping) or not sel:
        return None
    return {k: sel.get(k) for k in ("type", "index", "label") if sel.get(k) is not None}


def _acts_brief(acts: Any) -> list[dict[str, Any]] | None:
    """명령 요지: op·항목·수치·단위·번호만(원문·그 밖의 필드는 싣지 않는다)."""
    if not isinstance(acts, list):
        return None
    out = []
    for a in acts[:8]:
        if not isinstance(a, Mapping):
            continue
        item = a.get("param") or next((k for k in ("d", "r", "depth", "width", "height", "x", "y") if a.get(k) is not None), None)
        val = a.get("value") if a.get("value") is not None else (a.get(item) if item in ("d", "r", "depth", "width", "height", "x", "y") else a.get("factor"))
        out.append({"op": a.get("op"), "item": item, "value": val if isinstance(val, (int, float)) else None, "unit": a.get("unit"), "index": a.get("index")})
    return out


def _acts_structured(acts: Any) -> list[dict[str, Any]] | None:
    """모델이 낸 명령 목록에서 자유 문장(text·reason: 되묻는 말·거절 사유)을 뺀 것. 원문이 아니라 구조화된 명령이다."""
    if not isinstance(acts, list):
        return None
    return [{k: v for k, v in a.items() if k not in ("text", "reason")} for a in acts if isinstance(a, Mapping)]


def _diag_rec(state: Mapping[str, Any], provider: Any, ok: bool, ms: int, acts: Any, attempt: int, stage: str, error: str | None = None) -> dict[str, Any]:
    try:
        ver = geom_version(state)
    except Exception:       # 진단 기록 때문에 대화가 실패하면 안 된다
        ver = None
    rec: dict[str, Any] = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "provider": provider.name, "model": getattr(provider, "model", ""), "ok": ok, "latency_ms": ms,
                           "attempt": attempt, "stage": stage, "selection": _selection_brief(state), "revision": {"geom_version": ver},
                           "command": _acts_brief(acts), "actions": _acts_structured(acts), "response_op": (acts[0].get("op") if isinstance(acts, list) and acts and isinstance(acts[0], Mapping) else None)}
    if error:
        rec["error"] = error
    return rec


def _body_rec(rec: dict[str, Any], messages: list[Any], raw: str | None) -> None:
    """원문 기록(별도 설정에서만). 길이를 잘라 `body`에 둔다."""
    if not log_body_enabled():
        return
    n = _body_max()
    rec["body"] = {"messages": [{"role": m.role, "content": m.content[:n], "truncated": len(m.content) > n} for m in messages], "raw": (raw or "")[:n], "max_chars": n}


def _build_messages(text: str, state: Mapping[str, Any], extra_system: str | None = None) -> list[Any]:
    from cont_models.llm.base import Message
    ctx = {"kind": state.get("kind"), "params": state.get("params"), "holes": state.get("holes") or ([state["hole"]] if state.get("hole") else []),
           "features": state.get("features") or [], "selection": state.get("selection"), "pending": state.get("pending"), "recent": (state.get("recent") or [])[-6:], "last_change": (state.get("history") or [None])[-1]}
    msgs = [Message("system", SYSTEM_PROMPT)]
    if extra_system:
        msgs.append(Message("system", extra_system))                   # 재질의 보조 메시지(어댑터가 시스템 메시지를 합친다)
    msgs.append(Message("user", json.dumps(ctx, ensure_ascii=False) + "\n사용자 말: " + text))
    return msgs


def llm_parse(text: str, state: Mapping[str, Any], provider: Any, extra_system: str | None = None) -> tuple[list[dict[str, Any]] | None, str, int]:
    """실제 모델에 현재 형상·선택·최근 대화를 주고 명령 JSON을 받는다. (명령 목록 또는 None, 원문, 지연 ms). extra_system은 재질의 때만 쓴다."""
    t0 = time.time()
    r = provider.complete(_build_messages(text, state, extra_system))
    ms = int((time.time() - t0) * 1000)
    raw = r.text.strip()
    body = raw
    if body.startswith("```"):
        body = body.strip("`").removeprefix("json").strip()
    try:
        obj, _ = json.JSONDecoder().raw_decode(body)
        acts = obj["physics"]["actions"]
    except (ValueError, KeyError, TypeError):
        return None, raw, ms
    if not isinstance(acts, list) or not acts or any(not isinstance(a, dict) or a.get("op") not in ALLOWED_OPS for a in acts):
        return None, raw, ms
    return acts, raw, ms


# ---------------------------------------------------------------- 되묻기 개선(필요한 경우로 제한)
# 대상(선택)·변경 항목·수치·단위가 문장과 화면 선택에 모두 있는데 모델이 대상을 다시 묻는 경우에만 자동 재질의를 한 번 한다.
# 정보가 부족하거나 요청이 모순·모호하면 되묻기(need)를 그대로 둔다. 재질의 결과도 기존 검증(_ground_actions·_revalidate_holes·범위 검사)을 다시 통과해야 적용된다.
RETRY_MAX = 1
RETRY_NOTE = ("[재질의 안내] 사용자가 고른 대상은 이미 선택되어 있다(selection: {selection}). 대상을 다시 묻지 말고(op:need로 대상을 묻는 것 금지), "
              "사용자가 말한 변경 항목·수치·단위로 변경 명령 JSON({{\"physics\":{{\"actions\":[...]}}}})으로만 답한다. 말하지 않은 값은 만들지 않는다.")
_TARGET_ASK = re.compile(r"어느\s*(구멍|부위|부분|대상|것|곳)|어떤\s*(구멍|부위|부분|대상)|(대상|구멍|부위|부분)을?\s*(선택|알려|말씀|지정)|몇\s*번|번호")
_ITEM_WORDS = {"hole": {"d": re.compile(r"지름|직경|[φØ]")},
               "fillet": {"r": re.compile(r"반지름|반경")},
               "chamfer": {"d": re.compile(r"모따기\s*(거리|크기)|거리|크기")},
               "pocket": {"d": re.compile(r"지름|직경"), "depth": re.compile(r"깊이")}}
_LEN_NUM = re.compile(r"(-?\d+(?:\.\d+)?)\s*(mm|㎜|cm|m(?![A-Za-z]))")
_ANY_NUM = re.compile(r"-?\d+(?:\.\d+)?")
_INDEX_REF = re.compile(r"(구멍|필렛|모따기|포켓|연산)\s*\d+|\d+\s*번(째)?")
_ALL_TARGETS = re.compile(r"모든|전부|모두|둘\s*다|각각|구멍들|여러")
_UP = re.compile(r"키우|늘리|늘려|크게|넓히|넓혀|키워")
_DOWN = re.compile(r"줄이|줄여|작게|좁히|좁혀|낮추|낮춰")
_MIXED = re.compile(r"그대로|유지|건드리지|말고|제외")


def judge_redundant_need(acts: Any, text: str, state: Mapping[str, Any]) -> tuple[bool, str]:
    """모델이 '선택된 대상을 다시 묻는' 불필요한 need를 냈는지 판정한다. (재질의할지, 이유 코드).
    참이 되려면 모두 필요: 응답이 need 하나이고 그 문장이 대상을 묻는다 · 화면 선택이 구멍/필렛/모따기/포켓이고 번호가 현재 형상에 있다 ·
    문장에 변경 항목이 정확히 하나 · 길이 수치가 정확히 하나이고 단위가 붙어 있다 · 다른 대상·충돌 지시가 없다."""
    if not isinstance(acts, list) or len(acts) != 1 or not isinstance(acts[0], Mapping) or acts[0].get("op") != "need":
        return False, "not_need"
    if not _TARGET_ASK.search(str(acts[0].get("text") or "")):
        return False, "need_not_about_target"
    sel = state.get("selection")
    if not isinstance(sel, Mapping) or not sel:
        return False, "no_selection"
    typ = sel.get("type")
    key = "hole" if typ == "hole" else (sel.get("op") if typ == "feature" else None)
    if key not in _ITEM_WORDS:
        return False, "selection_not_editable"
    try:
        idx = int(sel.get("index"))
    except (TypeError, ValueError):
        return False, "selection_no_index"
    pool = (state.get("holes") or ([state["hole"]] if state.get("hole") else [])) if typ == "hole" else (state.get("features") or [])
    if not 1 <= idx <= len(pool):
        return False, "selection_not_in_shape"
    if _ALL_TARGETS.search(text):
        return False, "ambiguous_target"
    for m in re.finditer(r"(구멍|필렛|모따기|포켓|연산)\s*(\d+)", text):
        if int(m.group(2)) != idx:
            return False, "target_conflict"
    if re.search(r"(\d+)\s*번", text) and any(int(n) != idx for n in re.findall(r"(\d+)\s*번", text)):
        return False, "target_conflict"
    if (_UP.search(text) and _DOWN.search(text)) or _MIXED.search(text):
        return False, "conflicting_instruction"
    if typ == "hole" and re.search(r"반지름|반경", text):
        return False, "radius_ambiguous"
    items = [name for name, rx in _ITEM_WORDS[key].items() if rx.search(text)]
    if len(items) != 1:
        return False, "missing_item" if not items else "multiple_items"
    rest = _INDEX_REF.sub(" ", text)
    nums = _ANY_NUM.findall(rest)
    with_unit = _LEN_NUM.findall(rest)
    if not nums:
        return False, "missing_value"
    if len(nums) != 1:
        return False, "multiple_values"
    if not with_unit:
        return False, "missing_unit"
    return True, "target_already_selected"


_POS_CUE = re.compile(r"위치|좌표|옮겨|이동|중심|가운데|중앙|\bx\s*=?\s*-?\d|\by\s*=?\s*-?\d|[xy]\s*좌표")


def _ground_actions(acts: list[dict[str, Any]], text: str, state: Mapping[str, Any]) -> list[dict[str, Any]]:
    """모델이 만든 명령의 대상을 화면 선택·현재 형상과 대조한다. 모델의 추측이 선택보다 앞서지 않는다.
    - 선택한 구멍이 있으면 그 구멍 번호를 쓴다(모델이 다른 번호를 냈으면 선택을 따른다).
    - '이 구멍'처럼 가리키는 말인데 구멍이 여럿이고 선택이 없으면 추측하지 않고 선택을 요청한다.
    - 필렛·모따기 수정에서 번호가 빠졌고 형상 이력에 하나뿐이면 그 번호를, 화면에서 고른 곡면이 있으면 그 번호를 쓴다."""
    sel = state.get("selection") or {}
    holes = state.get("holes") or ([state["hole"]] if state.get("hole") else [])
    deictic = re.search(r"(이|그|해당|선택한)\s*구멍", text) is not None
    out: list[dict[str, Any]] = []
    for a in acts:
        if a.get("op") == "edit_hole":
            moved = False
            if sel.get("type") == "hole" and sel.get("index"):
                moved = a.get("index") not in (None, "") and int(a["index"]) != int(sel["index"])
                a = {**a, "index": int(sel["index"]), "grounded": f"선택한 구멍 {int(sel['index'])}"}
            elif deictic and len(holes) > 1:
                out.append({"op": "need", "what": "hole_index", "pending": {"op": "edit_hole", "index": None}, "text": f"구멍이 {len(holes)}개입니다. 화면에서 바꿀 구멍의 벽을 눌러 선택한 뒤 다시 말씀해 주세요."})
                continue
            said = [float(x) for x in re.findall(_NUM, text)]
            drop = [k for k in ("x", "y") if a.get(k) is not None and _POS_CUE.search(text) is None]          # 위치를 말하지 않았으면 모델이 낸 위치는 무시(지름만 바꾸는 명령은 위치를 바꾸지 않는다)
            if moved:                                                                                           # 모델이 다른 구멍 번호를 냈으면 그 구멍용 값(지름·위치)은 문장에 같은 숫자가 있을 때만 남긴다
                drop += [k for k in ("d", "x", "y") if k not in drop and a.get(k) is not None and not any(abs(float(a[k]) - v) < 1e-9 for v in said)]
            if drop:
                a = {k: v for k, v in a.items() if k not in drop}
                a["grounded"] = a.get("grounded", "") + f"(모델이 낸 {'·'.join(drop)} 값은 문장에 근거가 없어 버림)"
            if a.get("index") not in (None, "") and not any(a.get(k) is not None for k in ("d", "x", "y")):
                out.append({"op": "need", "what": "hole_field", "pending": {"op": "edit_hole", "index": int(a["index"])}, "text": f"구멍 {int(a['index'])}의 무엇을 바꿀까요? 지름(mm) 또는 위치(x, y)를 말씀해 주세요."})
                continue
        if a.get("op") == "edit_feature" and a.get("index") in (None, ""):
            feats = state.get("features") or []
            if sel.get("type") == "feature" and sel.get("index"):
                a = {**a, "index": int(sel["index"])}
            elif len(feats) == 1:
                a = {**a, "index": 1}
        out.append(a)
    return out


def _revalidate_holes(acts: list[dict[str, Any]], state: Mapping[str, Any]) -> str | None:
    """선택에 맞춰 바뀐 구멍 명령을 현재 형상에 순서대로 적용해 본다(번호 범위·지름 단위·판 안쪽·겹침). 위반 사유 또는 None."""
    if state.get("kind", "beam") != "heat":
        return None
    p = state.get("params") or {}
    try:
        dims = {"lx": float(p.get("lx", DEFAULTS["heat"]["lx"])), "ly": float(p.get("ly", DEFAULTS["heat"]["ly"]))}
    except (TypeError, ValueError, KeyError):
        return None
    hs = [dict(h) for h in (state.get("holes") or ([state["hole"]] if state.get("hole") else []))]
    for a in acts:
        if a.get("op") != "edit_hole" or a.get("index") in (None, ""):
            continue
        try:
            i = int(a["index"])
            if not 1 <= i <= len(hs):
                return f"구멍 {i}번이 없습니다(구멍 {len(hs)}개)"
            for k in ("d", "x", "y"):
                if a.get(k) is not None:
                    hs[i - 1][k] = float(a[k])
            cad.check_holes(dims, hs)
        except cad.CadError as e:
            return str(e)
        except (TypeError, ValueError):
            return "구멍 값이 숫자가 아닙니다"
    return None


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


SMALL_DEFLECTION = 0.02          # 제품의 임시 경고 기준(내부 관리값): 보편적인 작은 변형 유효성 기준이 아니다. 근거 있는 기준으로 교체 예정


def small_def_warning(max_mm: float, length_mm: float) -> str:
    return f"처짐 {max_mm:.6g} mm가 길이의 {max_mm / length_mm * 100:.3g}%로 ConT의 임시 경고 기준({SMALL_DEFLECTION * 100:.0f}%, 보편 기준 아님)을 넘었습니다. 작은 변형 가정이 맞는지 확인이 필요하며, 이 선형 해석 결과를 그대로 믿기 어렵습니다."


def _fmt(v: float) -> str:
    return f"{v:.6g}"


def payload_for(kind: str, params: Mapping[str, Any]) -> dict[str, Any]:
    return data.beam_payload(dict(params)) if kind == "beam" else data.heat_payload(dict(params))


SOLVERS = {
    "beam": {"analysis": "static_beam_analytic", "geometry": "rect_beam", "loads": ("point",), "supports": ("simple",), "material": ("e_mpa",), "max_holes": 0},
    "heat": {"analysis": "heat_2d_fd", "geometry": "rect_plate", "loads": (), "supports": ("fixed_temp_4_edges",), "material": ("alpha",), "max_holes": 0},
}


def support_check(kind: str, holes: list[Mapping[str, Any]] | None, material_known: bool = True, loads: tuple[str, ...] = (), supports: tuple[str, ...] = (), analysis: str | None = None, features: list[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """형상·재료·하중·경계조건·해석 종류가 현재 계산기의 지원 범위 안인지 함께 본다. 하나라도 벗어나면 해석 가능으로 표시하지 않는다."""
    sv = SOLVERS[kind]
    why = []
    if len(holes or []) > sv["max_holes"]:
        why.append(f"구멍 {len(holes)}개: 현재 {sv['geometry']} 계산기는 구멍 없는 형상만 해석")
    if features:
        why.append("형상 연산(" + ", ".join(sorted({f["op"] for f in features})) + "): 현재 화면 계산기는 지원하지 않음(FEM 경로는 별도 검증 중)")
    if analysis and analysis != sv["analysis"]:
        why.append(f"해석 종류 '{analysis}'는 지원하지 않음(지원: {sv['analysis']})")
    for l in loads:
        if l not in sv["loads"]:
            why.append(f"하중 종류 '{l}' 미지원(지원: {', '.join(sv['loads']) or '없음'})")
    for b in supports:
        if b not in sv["supports"]:
            why.append(f"경계조건 '{b}' 미지원(지원: {', '.join(sv['supports'])})")
    if not material_known:
        why.append("필요한 재료 물성(" + ", ".join(sv["material"]) + ")이 확정되지 않음")
    return {"supported": not why, "reasons": why, "solver": sv["analysis"]}


def status_of(kind: str, hole: Any, cadd: dict[str, Any] | None, features: Any = None) -> dict[str, str]:
    """형상 생성·해석 지원·계산 성공·정확도 검증은 서로 다른 상태다(하나가 참이어도 다른 것을 보장하지 않는다)."""
    shape = ("CAD 솔리드 유효" if cadd and cadd.get("valid_solid") else "CAD 검사 못 함(엔진 없음 또는 실패)") if cadd is not None else "CAD 엔진 없음: 화면 메시만"
    sc = support_check(kind, hole or [], True, (), (), None, features)
    supported = sc["supported"]
    return {"형상 생성": shape,
            "해석 지원": ("지원(보 해석식)" if kind == "beam" else "지원(직사각형 판 2D 열전도)") if supported else "미지원: " + "; ".join(sc["reasons"]),
            "계산 성공": "성공" if supported else "해당 없음(미지원 형상은 계산하지 않음)",
            "정확도 검증": "기준해(해석해)와 일치" if kind == "beam" and supported else ("푸리에 기준해·격자 수렴 비교 가능(자세히)" if supported else "해당 없음"),
            "현실 검증": "미수행(재료 상수는 대표값, 실측과 비교하지 않음)"}


def evidence_card(kind: str, params: Mapping[str, Any], p: dict[str, Any], sources: Mapping[str, str], holes: list[Mapping[str, Any]] | None = None, features: list[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    card = _evidence_core(kind, params, p, sources)
    hole = [dict(h) for h in (holes or [])]
    try:
        cadd = cadjob.describe("plate" if kind == "heat" else kind, dict(params), hole or None, [dict(f) for f in (features or [])] or None)
    except Exception as e:                       # CAD 실패가 계산 근거 표시를 막지 않는다
        cadd = {"valid_solid": False, "error": str(e)}
    card["status"] = status_of(kind, hole, cadd, features)
    card["detail"]["cad"] = cadd
    if hole or features:
        card["check"] = "⚠ " + "; ".join(support_check(kind, hole, features=features)["reasons"]) + ". 아래 계산 결과는 구멍 없는 판(이전 형상) 기준이며 현재 구멍 형상의 결과가 아닙니다."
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


_YES = re.compile(r"^\s*(네|예|응|맞아요?|맞습니다|그래요?|좋아요?|그렇게\s*해(줘|요)?|yes|y)\s*[.!]*\s*$", re.I)
_NO = re.compile(r"^\s*(아니(요|야)?|아뇨|취소|no|n)\s*[.!]*\s*$", re.I)
_SAFE_CANDIDATE = {"compare_geometry": "이전 형상을 겹쳐 비교", "export_step": "현재 형상을 STEP으로 저장"}     # 읽지 못한 요청을 확인 질문으로만 제안할 수 있는 동작(형상을 바꾸지 않는 것)
LLM_MAX_ATTEMPTS = 2


def _unreadable_reply(text: str, state: Mapping[str, Any], label: str, kind: str, attempts: int) -> dict[str, Any]:
    """모델 출력을 명령으로 읽지 못했을 때: 형상은 그대로 두고, 규칙이 안전한 동작 하나를 짚으면 확인 질문으로만 제안한다(자동 실행하지 않는다)."""
    cand = [a for a in rules_parse(text, state) if isinstance(a, dict)]
    pending = state.get("pending")
    if cand and all(a.get("op") in _SAFE_CANDIDATE for a in cand):
        what = " + ".join(_SAFE_CANDIDATE[a["op"]] for a in cand)
        reply = (f"AI의 출력을 실행 가능한 명령으로 읽지 못했습니다({attempts}회 시도). 규칙 응답으로 대체하지 않았고 형상은 그대로 두었습니다. "
                 f"혹시 '{what}'을(를) 원하셨나요? 맞으면 '네'라고 답해 주세요. 아니면 다른 표현으로 다시 말씀해 주세요.")
        pending = {"op": "confirm_candidate", "actions": cand, "text": text[:200]}
    else:
        reply = (f"AI의 출력을 실행 가능한 명령으로 읽지 못했습니다({attempts}회 시도). 규칙 응답으로 대체하지 않았고 형상은 그대로 두었습니다. "
                 "원하시는 동작(예: 이전 형상과 비교, STEP 저장, 구멍·포켓 수정)을 한 문장으로 다시 말씀해 주세요.")
    return {"ok": False, "reply": reply, "kind": kind, "pending": pending, "changes": [], "ui": {}, "kept_last_valid_shape": True,
            "engine": {"mode": "llm", "label": label, "failed": True, "call_id": len(CALL_LOG), "attempts": attempts}}


FEM_NOT_CONNECTED = "현재 구멍 판의 FEM 대화 실행은 아직 연결되지 않았습니다. 현재 형상과 조건은 변경하지 않았습니다."


def _fem_misrouted(text: str, state: Mapping[str, Any], acts: list[dict[str, Any]]) -> bool:
    """구멍 판 FEM을 말했는데(응력·FEM·유한요소) 실제 모델이 보 쪽 명령(보 화면으로 전환·보 전용 조건 변경)을 냈는지.
    실제 모델 경로에는 FEM 명령이 연결돼 있지 않아서(ALLOWED_OPS에 없음) 이런 명령은 대상이 틀린 것이므로 실행하지 않는다.
    같은 말에 들어 있는 치수·구멍 수정 같은 다른 명령도 이 차례에는 실행하지 않는다(일부만 적용된 상태를 만들지 않는다)."""
    if state.get("kind") != "heat" or not (state.get("holes") or state.get("hole")) or not _fem_op(text, state):
        return False
    beam_only = set(DEFAULTS["beam"]) - set(DEFAULTS["heat"]) - set(_PLATE_ALIAS)
    return any(a.get("op") == "switch" or (a.get("op") in ("set", "scale") and a.get("param") in beam_only) for a in acts)


_WHOLE = re.compile(r"(판\s*(전체|의)?\s*(길이|가로|폭|세로|두께)|전체\s*(길이|가로|폭|세로|두께)|판\s*전체)")
_HOLE_WORD = re.compile(r"구멍|지름|직경|홀|이것|이 부분|여기")
_KEEP = re.compile(r"그대로|유지|제외|말고|빼고|건드리지|바꾸지\s*(말|않)|변경하지|놔두")
_KEEP_NOUN = re.compile(r"구멍|홀|지름|직경|판|길이|가로|세로|폭|두께|필렛|모따기|이것|이 부분|나머지|형상|모양|그것|여기")
_SEL_SCOPED = ("hole", "feature")


def _split_clauses(text: str) -> list[str]:
    return [c.strip() for c in re.split(r"[,.;，]|(?<=고)\s+|(?<=며)\s+", text) if c.strip()]


def analyze_scope(text: str, state: Mapping[str, Any]) -> dict[str, Any]:
    """선택한 대상과 수정 범위를 따로 정한다. 문장을 절로 나눠 '그대로·유지·말고·건드리지 말고'가 붙은 절은 유지 대상으로 빼고,
    남은 절마다 판 전체/선택 부위를 가른다. 절이 하나뿐이면 유지 표현을 해석하지 않는다(기존 동작).
    반환: scope(whole|part|mixed|none), change(바꿀 절 목록 [(문장, whole|part)]), kept(유지 절), text(바꿀 절만 이은 문장)."""
    sel = state.get("selection") or {}
    clauses = _split_clauses(text)
    kept: list[str] = []
    change: list[str] = clauses
    if len(clauses) >= 2:
        k = [c for c in clauses if _KEEP.search(c) and _KEEP_NOUN.search(c)]
        rest = [c for c in clauses if c not in k]
        if k:
            kept, change = k, rest
    sel_scoped = sel.get("type") in _SEL_SCOPED
    parts = [(c, "whole" if (sel_scoped and _WHOLE.search(c) and not _HOLE_WORD.search(c)) else ("part" if sel else "none")) for c in change]
    kinds = {sc for _, sc in parts}
    scope = "none" if not sel and not kinds - {"none"} else ("mixed" if kinds >= {"whole", "part"} else ("whole" if "whole" in kinds else ("part" if sel else "none")))
    return {"scope": scope, "change": parts, "kept": kept, "text": ", ".join(c for c, _ in parts) if kept else text}


def scope_of(text: str, state: Mapping[str, Any]) -> str:
    return analyze_scope(text, state)["scope"]


def _scope_info(an: Mapping[str, Any], state: Mapping[str, Any]) -> dict[str, Any]:
    """화면이 부위 상자에 표시할 적용 범위. 대상 이름과 실제로 바뀐 범위, 유지한 부분."""
    sel = state.get("selection") or {}
    label = sel.get("label") or ("구멍 %s" % sel.get("index") if sel.get("type") == "hole" else None)
    names = {"whole": "판 전체", "part": label or "선택 부위", "mixed": "판 전체와 " + (label or "선택 부위"), "none": "지정 없음"}
    return {"scope": an["scope"], "applies_to": names[an["scope"]], "target_label": label, "kept": list(an["kept"])}


_PART_OPS = {"hole", "edit_hole", "edit_feature", "fillet", "chamfer", "pocket", "step"}     # 선택 부위(구멍·형상 요소)를 바꾸는 명령
_KEEP_DIMS = re.compile(r"판|길이|가로|세로|폭|두께")        # '나머지·형상·그것'은 바꿀 대상 밖을 가리키는 말이라 여기서 특정하지 않는다
_KEEP_HOLE = re.compile(r"구멍|홀|지름|직경")
_DIM_NOUN = re.compile(r"판|길이|가로|세로|폭|두께|전체")


def _scope_violation(acts: list[dict[str, Any]], an: Mapping[str, Any], state: Mapping[str, Any]) -> str | None:
    """실행 전 범위 검증(규칙 경로와 모델 경로가 같이 쓴다). 명령이 말한 범위·유지 대상과 어긋나면 사유를 돌려준다.
    - 유지하라고 한 대상(판 치수 또는 구멍)을 바꾸는 명령
    - 판 전체만 말했는데 구멍·형상 요소를 바꾸는 명령
    - 선택 부위만 말했는데(판 치수 말이 없는데) 판 치수를 바꾸는 명령"""
    if state.get("kind", "beam") != "heat":
        return None
    kept = " ".join(an["kept"])
    dim_kept = bool(kept) and _KEEP_DIMS.search(kept) is not None
    part_kept = bool(kept) and _KEEP_HOLE.search(kept) is not None
    change_text = " ".join(c for c, _ in an["change"])
    for a in acts:
        op = a.get("op")
        is_dim = op in ("set", "scale") and (a.get("param") in ("lx", "ly", "thickness") or a.get("param") in _PLATE_ALIAS)
        is_part = op in _PART_OPS
        if is_dim and dim_kept:
            return "유지하라고 하신 판 치수를 바꾸는 명령"
        if is_part and part_kept:
            return "유지하라고 하신 구멍·형상을 바꾸는 명령"
        if is_part and an["scope"] == "whole":
            return "판 전체만 바꾸라고 하셨는데 구멍·형상을 바꾸는 명령"
        if is_dim and an["scope"] == "part" and (state.get("selection") or {}).get("type") in _SEL_SCOPED and not _DIM_NOUN.search(change_text):
            return "선택한 부위만 바꾸라고 하셨는데 판 치수를 바꾸는 명령"
    return None


_REQ: dict[str, dict[str, Any]] = {}   # "세션" → 마지막으로 서버가 확인한 형상 {ver, geom}, "세션|창" → 마지막 순번. 서버를 다시 시작하면 비워지고, 그때 기준은 저장된 세션에서 다시 만든다


_SLOCKS: dict[str, Any] = {}
_SLOCKS_GUARD = threading.Lock()


def session_lock(sid: str) -> Any:
    """세션별 잠금: 기준 검사→변경 확정(대화)과 저장→기준 기록이 서로 끼어들지 않게 한다."""
    with _SLOCKS_GUARD:
        return _SLOCKS.setdefault(sid, threading.RLock())


def _canon(o: Any) -> Any:
    if isinstance(o, bool) or o is None or isinstance(o, str):
        return o
    if isinstance(o, (int, float)):
        return round(float(o), 9)
    if isinstance(o, Mapping):
        return {str(k): _canon(v) for k, v in sorted(o.items(), key=lambda kv: str(kv[0]))}
    if isinstance(o, (list, tuple)):
        return [_canon(v) for v in o]
    return str(o)


def _geom(state: Mapping[str, Any]) -> dict[str, Any]:
    k = state.get("kind") or "beam"
    heat = k == "heat"
    return {"k": k, "p": _canon({**DEFAULTS.get(k, {}), **(state.get("params") or {})}),
            "h": _canon(state.get("holes") or ([state["hole"]] if state.get("hole") else [])) if heat else [], "f": _canon(state.get("features") or []) if heat else []}


def _ver(g: Mapping[str, Any]) -> str:
    import hashlib
    return hashlib.sha1(json.dumps(g, sort_keys=True, default=str).encode()).hexdigest()[:12]


def geom_version(state: Mapping[str, Any]) -> str:
    """형상 기준 토큰. 종류·조건·구멍·형상 연산의 정규화된 내용에서 만든다(숫자 표기 차이·기본값 생략과 무관)."""
    return _ver(_geom(state))


def _saved_state_geom(st: Mapping[str, Any]) -> dict[str, Any]:
    """저장 세션 형식(params가 {beam, heat} 묶음)에서 같은 기준을 만든다."""
    k = st.get("kind")
    p = st.get("params") or {}
    p = p.get(k) if isinstance(p.get(k), dict) else p
    return _geom({"kind": k, "params": p, "holes": st.get("holes"), "features": st.get("features")})


def saved_version(st: Mapping[str, Any]) -> str:
    return _ver(_saved_state_geom(st))


def note_saved(sid: str, st: Mapping[str, Any]) -> str:
    """세션이 저장될 때 서버가 확인한 기준을 기억한다(저장 응답과 다른 창의 낡은 기준 판정에 쓴다)."""
    g = _saved_state_geom(st)
    v = _ver(g)
    _REQ.setdefault(sid, {}).update({"ver": v, "geom": g})
    return v


def known_base(sid: str) -> dict[str, Any] | None:
    """서버가 아는 이 세션의 기준: 이 프로세스가 마지막으로 확인한 것, 없으면(서버 재시작 뒤) 저장된 세션에서 다시 계산한 것."""
    m = _REQ.get(sid)
    if m and m.get("ver"):
        return {"ver": m["ver"], "geom": m["geom"], "source": "memory"}
    from cont.view.phys3d import session
    st = session.read_state(sid)
    if st:
        g = _saved_state_geom(st)
        return {"ver": _ver(g), "geom": g, "source": "saved"}
    return None


def _sel_target(sel: Mapping[str, Any]) -> str | None:
    if sel.get("type") == "hole" and sel.get("index") is not None:
        return f"hole.{int(sel['index'])}.wall"
    if sel.get("type") == "feature":
        return sel.get("ref") or None
    return None


def check_seq(req: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """순번 검사(읽기만). 같은 (세션, 창) 안에서만 비교한다 — 새로고침·재접속·다른 창은 순번이 1부터 다시 시작한다."""
    if not req:
        return None
    key = f"{req.get('session') or ''}|{req.get('client') or ''}"
    if int(req.get("seq") or 0) <= (_REQ.get(key) or {}).get("seq", 0):
        return {"reason": "stale_request", "error": "오래된 요청이라 처리하지 않았습니다(더 새로운 요청이 이미 있습니다)."}
    return None


def is_mutating(res: Mapping[str, Any], state: Mapping[str, Any]) -> bool:
    """응답이 입력 형상·조건·종류를 바꿨는가(구멍·형상 연산은 changes에 안 들어가므로 형상 토큰도 비교한다)."""
    if not res.get("ok"):
        return False
    return bool(res.get("changes")) or res.get("kind") not in (None, state.get("kind")) or bool((res.get("ui") or {}).get("geometry_changed")) or (res.get("geom_version") not in (None, geom_version(state)))


def check_base(req: Mapping[str, Any] | None, state: Mapping[str, Any], res: Mapping[str, Any]) -> dict[str, Any] | None:
    """변경 요청의 기준·대상 검사(조회·질문은 건너뛴다). 요청이 만든 변경은 이 검사가 끝난 뒤에만 확정된다.
    프로젝트(세션)·기준 버전·입력 내용·대상·선택을 함께 본다. 대상 존재는 클라이언트가 보낸 개수가 아니라 서버가 아는 현재 형상으로 판단한다."""
    if not req or not is_mutating(res, state):
        return None
    sid = str(req.get("session") or "")
    sel = state.get("selection") or {}
    tid = str(req.get("target") or "") or None
    st_t = _sel_target(sel)
    if (tid or st_t) and tid != st_t:
        return {"reason": "target_selection_mismatch", "error": f"요청 대상({tid or '없음'})과 선택({st_t or '없음'})이 달라 아무것도 바꾸지 않았습니다. 다시 선택해 요청해 주세요."}
    base = req.get("base_version") or None
    kb = known_base(sid) if sid else None
    if not base:
        if req.get("init") and kb is None:
            kb = None                                        # 새 작업의 명시적 초기화: 이 요청의 입력을 기준으로 삼는다
        else:
            return {"reason": "base_missing", "error": "이 작업의 기준 버전을 받지 못해 아무것도 바꾸지 않았습니다. 저장된 작업은 다시 불러온 뒤 요청해 주세요."}
    else:
        if base != geom_version(state):
            return {"reason": "base_state_mismatch", "error": "요청에 담긴 입력 내용이 기준 버전과 달라 아무것도 바꾸지 않았습니다(저장이 끝난 뒤 다시 요청해 주세요)."}
        if kb is None:
            return {"reason": "base_unknown", "error": "서버가 이 작업의 저장된 기준을 찾지 못해 아무것도 바꾸지 않았습니다(저장되지 않은 작업이거나 서버가 다시 시작됐습니다). 저장한 뒤 다시 요청해 주세요."}
        if base != kb["ver"]:
            return {"reason": "base_mismatch", "error": "다른 창이나 저장으로 형상이 요청을 만든 뒤 바뀌었습니다. 최신 내용을 불러온 뒤 다시 요청해 주세요."}
    g = (kb or {}).get("geom") or _geom(state)               # 서버가 아는 현재 형상(새 작업이면 이 요청의 입력)
    hm = re.fullmatch(r"hole\.(\d+)\.wall", tid or "")
    if hm:
        n = int(hm.group(1))
        if not 1 <= n <= len(g["h"]):
            return {"reason": "target_missing", "error": f"선택한 대상({tid})이 현재 형상에 없어 아무것도 바꾸지 않았습니다."}
        tg = req.get("target_geo")
        if isinstance(tg, Mapping) and any(abs(float(tg.get(k, 0)) - float(g["h"][n - 1].get(k, 0))) > 1e-6 for k in ("d", "x", "y") if k in tg):
            return {"reason": "target_changed", "error": f"{tid}가 요청을 만든 뒤 다른 구멍으로 바뀌어 아무것도 바꾸지 않았습니다. 다시 선택해 요청해 주세요."}
    return None


def commit_request(req: Mapping[str, Any] | None, state: Mapping[str, Any], res: Mapping[str, Any]) -> None:
    """수락된 요청의 순번과(변경이거나 새 작업 초기화면) 결과 형상을 서버의 기준으로 기억한다."""
    if not req:
        return
    sid = str(req.get("session") or "")
    _REQ[f"{sid}|{req.get('client') or ''}"] = {"seq": int(req.get("seq") or 0)}
    if res.get("ok") and (is_mutating(res, state) or (req.get("init") and not req.get("base_version"))):
        g = _geom({"kind": res.get("kind"), "params": res.get("params"), "holes": res.get("holes"), "features": res.get("features")})
        _REQ.setdefault(sid, {}).update({"ver": _ver(g), "geom": g})


def _rules_scoped(an: Mapping[str, Any], text: str, state: Mapping[str, Any]) -> list[dict[str, Any]]:
    """규칙 해석. 판 전체와 선택 부위가 한 문장에 섞이면 절마다 자기 범위로 해석하고, 유지 절은 해석하지 않는다."""
    if an["scope"] == "mixed":
        acts: list[dict[str, Any]] = []
        for c, sc in an["change"]:
            st = {**state, "selection": None} if sc == "whole" else state
            acts += [a for a in rules_parse(c, st) if a.get("op") != "unknown"]
        return acts or [{"op": "unknown"}]
    return rules_parse(an["text"], state)


def handle(text: str, state: Mapping[str, Any], provider: Any = None, request_id: str | None = None) -> dict[str, Any]:
    """대화 한 번을 처리한다. state: {kind, params, sources, selection, pending}. 상태 저장은 클라이언트가 한다(서버는 무상태)."""
    kind = state.get("kind", "beam")
    an = analyze_scope(text, state)
    scope = an["scope"]
    scope_info = _scope_info(an, state)
    if scope == "whole":
        state = {**state, "selection": None, "scope": "whole"}      # 선택(대상)은 유지하되 이번 수정 범위는 판 전체
    if an["kept"] and not an["change"]:
        return {"ok": True, "reply": "유지하라고 하신 부분만 있어 아무것도 바꾸지 않았습니다.", "kind": kind, "pending": state.get("pending"), "changes": [], "ui": {}, "engine": {"mode": "rules", "label": "규칙 해석(테스트 모드 · AI 모델 미호출)"}, "scope": scope, "scope_info": scope_info}
    engine = {"mode": "rules", "label": "규칙 해석(테스트 모드 · AI 모델 미호출)"}
    acts = None
    pend0 = state.get("pending") or {}
    if pend0.get("op") == "confirm_candidate":
        if _YES.match(text):
            acts = [dict(a) for a in pend0.get("actions") or [] if isinstance(a, dict) and a.get("op") in _SAFE_CANDIDATE]
            engine = {"mode": "confirm", "label": "규칙 응답으로 대체됨 · 사용자 확인 후 실행(AI 출력을 읽지 못한 직전 요청의 후보)", "substituted": True, "substituted_reason": "llm_unreadable"}
            state = {**state, "pending": None}
        elif _NO.match(text):
            return {"ok": True, "reply": "알겠습니다. 아무것도 바꾸지 않았습니다. 원하시는 동작을 다시 말씀해 주세요.", "kind": kind, "pending": None, "changes": [], "ui": {}, "engine": engine}
    if acts is None and provider is not None and getattr(provider, "name", "") != "echo":
        label = f"{provider.name} · {getattr(provider, 'model', '')}"
        from cont.view.phys3d import runlog
        rid = request_id or runlog.current_request_id() or uuid.uuid4().hex[:12]       # 최초 응답·재질의·최종 판정을 같은 요청 ID로 묶는다(기존 X-Request-Id가 있으면 그것)
        recs: list[dict[str, Any]] = []

        def _flush(first_op: Any, retry_reason: Any, final_op: Any, skipped: Any = None) -> None:
            for r_ in recs:
                r_.update({"request_id": rid, "first_op": first_op, "retry_reason": retry_reason, "final_op": final_op})
                if skipped:
                    r_["retry_skipped"] = skipped
                _log_call(r_)
            recs.clear()

        attempts = 0
        while True:
            attempts += 1
            t0 = time.time()
            try:
                acts, raw, ms = llm_parse(text, state, provider)
            except Exception as e:      # 모델 오류·시간 초과는 규칙 응답으로 조용히 대체하지 않고 실패로 기록한다(재시도하지 않는다)
                rec = _diag_rec(state, provider, False, int((time.time() - t0) * 1000), None, attempts, "initial", f"{type(e).__name__}: {e}")
                _body_rec(rec, _build_messages(text, state), None)
                recs.append(rec)
                _flush(None, None, None)
                return {"ok": False, "reply": f"AI 호출에 실패했습니다({type(e).__name__}: {str(e)[:200]}). 규칙 응답으로 대체하지 않았습니다. 잠시 후 다시 시도해 주세요.", "kind": kind, "pending": state.get("pending"), "changes": [], "ui": {},
                        "engine": {"mode": "llm", "label": label, "failed": True}}
            rec = _diag_rec(state, provider, acts is not None, ms, acts, attempts, "initial")
            _body_rec(rec, _build_messages(text, state), raw)
            recs.append(rec)
            if acts is not None or attempts >= LLM_MAX_ATTEMPTS:
                break                   # 빈 출력·JSON이 아닌 출력은 한 번만 다시 묻는다
        if acts is None:
            _flush(None, None, None)
            return _unreadable_reply(text, state, label, kind, attempts)
        first_op = acts[0].get("op") if acts and isinstance(acts[0], dict) else None
        retry_reason = None
        retry_info = None
        redundant, why = judge_redundant_need(acts, text, state)
        if redundant:                  # 필요한 정보가 모두 있는데 대상을 다시 물었다: 자동 재질의는 최대 RETRY_MAX(1)회
            retry_reason = why
            note = RETRY_NOTE.format(selection=json.dumps(_selection_brief(state), ensure_ascii=False))
            t1 = time.time()
            try:
                acts2, raw2, ms2 = llm_parse(text, state, provider, extra_system=note)
            except Exception as e:     # 재질의 실패는 최초 응답(되묻기)을 그대로 사용자에게 전한다. 규칙으로 대체하지 않는다
                rec2 = _diag_rec(state, provider, False, int((time.time() - t1) * 1000), None, attempts + 1, "retry_need", f"{type(e).__name__}: {e}")
                _body_rec(rec2, _build_messages(text, state, note), None)
                recs.append(rec2)
                retry_info = {"attempted": True, "reason": why, "result": "failed"}
            else:
                rec2 = _diag_rec(state, provider, acts2 is not None, ms2, acts2, attempts + 1, "retry_need")
                _body_rec(rec2, _build_messages(text, state, note), raw2)
                recs.append(rec2)
                if acts2 is not None:
                    acts = acts2
                    ms = ms2
                    retry_info = {"attempted": True, "reason": why, "result": "answered", "final_op": acts2[0].get("op")}
                else:
                    retry_info = {"attempted": True, "reason": why, "result": "unreadable"}
        final_op = acts[0].get("op") if acts and isinstance(acts[0], dict) else None
        _flush(first_op, retry_reason, final_op, skipped=(why if first_op == "need" and not redundant else None))
        engine = {"mode": "llm", "label": label, "provider": provider.name, "latency_ms": ms, "call_id": len(CALL_LOG)}
        if retry_info:
            engine["retry"] = {**retry_info, "request_id": rid, "first_op": first_op}
        if _fem_misrouted(text, state, acts):
            return {"ok": True, "reply": FEM_NOT_CONNECTED, "kind": kind, "pending": state.get("pending"), "changes": [], "ui": {}, "engine": {**engine, "blocked": "fem_not_connected"}, "unsupported": "fem_chat_not_connected"}
    acts = _ground_actions(acts, text, state) if acts and engine.get("mode") == "llm" else (acts or _rules_scoped(an, text, state))
    bad = _scope_violation(acts, an, state)
    if bad:      # 잘못된 범위는 그대로 실행하지도, 다른 해석으로 조용히 대체하지도 않는다(규칙·모델 경로 공통)
        return {"ok": True, "reply": f"요청하신 범위와 맞지 않는 명령이 만들어져({bad}) 아무것도 바꾸지 않았습니다. 바꿀 대상과 그대로 둘 대상을 나눠 다시 말씀해 주세요.", "kind": kind, "pending": state.get("pending"), "changes": [], "ui": {},
                "engine": {**engine, "blocked": "scope_mismatch"}, "scope": scope, "scope_info": scope_info, "unsupported": "scope_mismatch"}
    if engine.get("mode") == "llm":      # 대상을 바꾼 뒤 명령 전체를 다시 검증한다(번호 범위·지름·판 안쪽·겹침). 위반이면 아무것도 바꾸지 않는다
        why = _revalidate_holes(acts, state)
        if why:
            return {"ok": True, "reply": f"명령을 선택한 대상에 맞춰 확인했더니 적용할 수 없어({why}) 아무것도 바꾸지 않았습니다.", "kind": kind, "pending": state.get("pending"), "changes": [], "ui": {},
                    "engine": {**engine, "blocked": "grounded_invalid"}, "scope": scope, "scope_info": scope_info, "unsupported": "grounded_invalid"}
    params = dict(DEFAULTS[kind]) | dict(state.get("params") or {})
    sources = {k: "기본 제안값" for k in params} | dict(state.get("sources") or {})
    reply: list[str] = []
    ui: dict[str, Any] = {}
    changes: list[dict[str, Any]] = []
    pending = None
    out_kind = kind
    holes = [dict(h) for h in (state.get("holes") or ([state["hole"]] if state.get("hole") else []))]
    prev_holes = [dict(h) for h in holes]
    feats = [dict(f) for f in (state.get("features") or [])]
    prev_feats = [dict(f) for f in feats]
    step_req = False
    before = None
    try:
        before = payload_for(kind, params)
    except ViewerDataError:
        pass
    for a in acts:
        op = a.get("op")
        if op in ("set", "scale") and out_kind == "heat" and a.get("param") in _PLATE_ALIAS:       # 판 화면에서 보 이름으로 온 치수는 판 이름으로 읽는다(응답에 표시)
            a = {**a, "param": _PLATE_ALIAS[a["param"]]}
        try:
            if op == "switch":
                out_kind = a["kind"]
                params = dict(DEFAULTS[out_kind])
                sources = {k: "기본 제안값" for k in params}
                before = payload_for(out_kind, params)
                reply.append(f"{'보' if out_kind == 'beam' else '판 열전달'} 화면으로 전환했습니다(기본 조건).")
            elif op in ("hole", "edit_hole"):
                dims = {"lx": float(params["lx"]), "ly": float(params["ly"]), "thickness": float(params["thickness"])}
                if op == "hole":
                    x = float(a["x"]) if a.get("x") is not None else dims["lx"] / 2
                    y = float(a["y"]) if a.get("y") is not None else dims["ly"] / 2
                    r = cadjob.run({"kind": "plate", "dims": dims, "holes": holes, "features": feats, "edit": {"op": "add_hole", "d": float(a["d"]), "x": x, "y": y}})
                    what = f"구멍 {len(r['holes'])}: 지름 {_fmt(a['d'])} mm, 중심 ({_fmt(x)}, {_fmt(y)}) mm"
                    changes.append({"param": f"hole.{len(r['holes'])}", "target_id": f"hole.{len(r['holes'])}.wall", "label": f"구멍 {len(r['holes'])} 추가", "old": "없음",
                                    "new": f"지름 {_fmt(r['holes'][-1]['d'])} mm · 중심 ({_fmt(r['holes'][-1]['x'])}, {_fmt(r['holes'][-1]['y'])}) mm", "unit": "", "source": "CAD 이력 재생", "geometry": True})
                else:
                    kw = {k: a[k] for k in ("d", "x", "y") if a.get(k) is not None}
                    hole_old = dict(holes[int(a["index"]) - 1]) if 1 <= int(a["index"]) <= len(holes) else {}
                    r = cadjob.run({"kind": "plate", "dims": dims, "holes": holes, "features": feats, "edit": {"op": "edit_hole", "index": int(a["index"]), **kw}})
                    what = f"구멍 {a['index']}을 " + ", ".join(f"{ {'d': '지름', 'x': 'x', 'y': 'y'}[k]} {_fmt(float(v))}" for k, v in kw.items()) + "로 수정"
                    hole_new = r["holes"][int(a["index"]) - 1] if 1 <= int(a["index"]) <= len(r["holes"]) else {}
                    for k_ in kw:                      # 변경 내역은 클라이언트 요청값이 아니라 서버(CAD 이력 재생)가 확정한 전후 값으로 만든다
                        if k_ in hole_old and k_ in hole_new:
                            changes.append({"param": f"hole.{int(a['index'])}.{k_}", "target_id": f"hole.{int(a['index'])}.wall", "label": f"구멍 {int(a['index'])} " + {"d": "지름", "x": "중심 x", "y": "중심 y"}[k_],
                                            "old": float(hole_old[k_]), "new": float(hole_new[k_]), "unit": "mm", "source": "CAD 이력 재생", "geometry": True})
                holes = [dict(h) for h in r["holes"]]
                feats = [dict(f) for f in r["features"]]
                v = r["validate"]
                reply.append(f"{what} — CAD 솔리드를 이력 재생으로 다시 만들었습니다(유효·부피 {_fmt(v['volume_mm3'])} mm³, 형상 {r['version']}, 계산 위치 {_where(r)}). 화면의 3D 메시는 이 솔리드에서 만들어집니다. "
                             + "; ".join(support_check(out_kind if out_kind != "heat" else "heat", holes)["reasons"]) + ". 기존 계산 결과는 이전 형상의 결과로 남겨 두었습니다.")
                ui["geometry_changed"] = True
            elif op in ("fillet", "chamfer", "pocket", "step", "edit_feature"):
                dims = {"lx": float(params["lx"]), "ly": float(params["ly"]), "thickness": float(params["thickness"])}
                if op == "edit_feature":
                    kw = {k: a[k] for k in ("r", "d", "depth", "width", "height", "x", "y") if a.get(k) is not None}
                    idx = int(a["index"])
                    old_op = feats[idx - 1]["op"] if 1 <= idx <= len(feats) else None
                    r = cadjob.run({"kind": "plate", "dims": dims, "holes": holes, "features": feats, "edit": {"op": "edit_feature", "index": idx, **kw}})
                    what = f"{old_op} {idx}의 " + ", ".join(f"{k}={_fmt(float(v))} mm" for k, v in kw.items()) + " 수정"
                else:
                    feat = {k: v for k, v in a.items() if k != "op" and v is not None}
                    if op == "pocket":
                        for ax, key in (("x", "lx"), ("y", "ly")):
                            if feat.get(ax) == "center":
                                feat[ax] = dims[key] / 2
                    r = cadjob.run({"kind": "plate", "dims": dims, "holes": holes, "features": feats, "edit": {"op": "add_feature", "feature": {"op": op, **feat}}})
                    what = {"fillet": f"필렛 R{_fmt(feat.get('r', 0))} mm", "chamfer": f"모따기 {_fmt(feat.get('d', 0))} mm", "pocket": f"막힌 포켓 지름 {_fmt(feat.get('d', 0))} mm·깊이 {_fmt(feat.get('depth', 0))} mm",
                            "step": f"단차(윗면 {feat.get('side')} 끝, 폭 {_fmt(feat.get('width', 0))}·높이 {_fmt(feat.get('height', 0))} mm)"}[op]
                    if op in ("fillet", "chamfer"):
                        what += " (" + ", ".join(feat["edges"]) + ")"
                holes = [dict(h) for h in r["holes"]]
                feats = [dict(f) for f in r["features"]]
                v = r["validate"]
                reply.append(f"{what}을(를) 실제 CAD 연산으로 적용했습니다(유효·부피 {_fmt(v['volume_mm3'])} mm³, 형상 {r['version']}, 계산 위치 {_where(r)}). 화면의 3D 메시는 이 솔리드에서 만들어지며 계산 격자와는 별개입니다. "
                             + "; ".join(support_check("heat", holes, features=feats)["reasons"]) + ". 기존 계산 결과는 이전 형상의 결과로 남겨 두었습니다.")
                ui["geometry_changed"] = True
            elif op == "look":
                new = {k: a[k] for k, tbl in (("appearance", look.LOOKS), ("display", look.DISPLAYS), ("lighting", look.LIGHTS)) if a.get(k) in tbl}
                bad = [k for k in ("appearance", "display", "lighting") if a.get(k) and k not in new]
                if bad or not new:
                    raise ViewerDataError("화면 표현은 외형(" + ", ".join(look.LOOKS) + "), 표시(" + ", ".join(look.DISPLAYS) + "), 조명(" + ", ".join(look.LIGHTS) + ") 중에서 고를 수 있습니다.")
                names = [f"외형 '{look.LOOKS[new['appearance']]['label']}'" if "appearance" in new else None, f"표시 '{look.DISPLAYS[new['display']]['label']}'" if "display" in new else None,
                         f"조명 '{look.LIGHTS[new['lighting']]['label']}'" if "lighting" in new else None]
                reply.append("바뀐 것: " + ", ".join(n for n in names if n) + ".\n화면 반영: 같은 형상·같은 카메라에서 " + ("색과 광택·질감만" if "appearance" in new or "lighting" in new else "표시 방식만") + " 달라집니다. 선택·단면·시점은 그대로입니다.\n"
                             "다시 계산: 필요 없습니다(치수·물리 재질·조건이 그대로라 계산 값은 이전과 같습니다).\n근거: 외형은 화면 표현 값이며 계산에 쓰는 물리 재질(탄성계수·열확산계수)과 별개입니다."
                             + ("\n※ 유리는 반투명 합성이 아니라 반사 중심 표현입니다." if new.get("appearance") == "glass" else "")
                             + ("\n※ 해석 보기·겹쳐 보기의 색은 계산 결과가 있을 때만 나타납니다." if new.get("display") in ("analysis", "overlay") else ""))
                ui["look"] = {{"appearance": "look", "display": "dmode", "lighting": "light"}[k]: v for k, v in new.items()}
            elif op == "compare_geometry":
                if holes == prev_holes and not state.get("prev_holes") and not state.get("holes"):
                    reply.append("비교할 이전 형상이 아직 없습니다. 형상을 한 번 바꾼 뒤 말씀해 주세요.")
                else:
                    ui["compare_geometry"] = True
                    reply.append("이전 형상을 장면에 반투명으로 겹쳐 비교합니다.")
            elif op == "export_step":
                step_req = True
                reply.append("현재 CAD 솔리드를 STEP으로 내보내고 다시 열어 대조합니다.")
            elif op == "fem_hole_plate":
                fem_out = _fem_hole_plate(params, sources, holes, feats, a, text, state)
                reply.append(fem_out["reply"])
                ui["fem"] = fem_out["card"]
                ui["fem_state"] = fem_out["state"]
            elif op == "unsupported":
                reply.append(a.get("reason", "지원하지 않는 해석입니다."))
            elif op == "ack":
                reply.append(a["text"])
            elif op == "need":
                reply.append(a["text"])
                if a.get("what") in ("hole", "hole_index", "hole_field", "edges", "size", "pocket", "step", "feature_index", "feature_value"):
                    pending = dict(a.get("pending") or {"op": "hole"})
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
            why = f"실패한 연산: {op}. 원인: {e} 마지막 유효 형상을 그대로 유지했습니다." if isinstance(e, cad.CadError) else str(e)
            return {"ok": False, "reply": why, "engine": engine, "kind": out_kind, "pending": None, "changes": [], "ui": {}, "kept_last_valid_shape": isinstance(e, cad.CadError)}
    if out_kind == "heat" and kind == "heat" and (holes or feats):                # 판 치수를 바꾸면 CAD 솔리드도 같은 버전 이력으로 다시 만든다(구멍·필렛은 이력 재생)
        dim_old = {k: float((state.get("params") or {}).get(k, DEFAULTS["heat"][k])) for k in ("lx", "ly", "thickness")}
        for name in ("lx", "ly", "thickness"):
            if abs(float(params[name]) - dim_old[name]) > 1e-9:
                try:
                    r = cadjob.run({"kind": "plate", "dims": dict(dim_old), "holes": holes, "features": feats, "edit": {"op": "edit_dimension", "name": name, "value": float(params[name])}})
                except (ViewerDataError, cad.CadError) as e:
                    return {"ok": False, "reply": f"{LABEL[name]} 변경을 거절했습니다: {e} 마지막 유효 형상({_fmt(dim_old['lx'])}×{_fmt(dim_old['ly'])}×{_fmt(dim_old['thickness'])} mm)을 그대로 유지했습니다.", "engine": engine, "kind": out_kind, "pending": None, "changes": [], "ui": {}, "kept_last_valid_shape": True}
                dim_old[name] = float(params[name])
                holes, feats = [dict(h) for h in r["holes"]], [dict(f) for f in r["features"]]
                ui["geometry_changed"] = True
                reply.append(f"CAD 솔리드를 {LABEL[name]} {_fmt(float(params[name]))} mm로 이력 재생해 다시 만들었습니다(유효·부피 {_fmt(r['validate']['volume_mm3'])} mm³, 형상 {r['version']}, 계산 위치 {_where(r)}). 구멍·필렛은 같은 위치 기준으로 유지됩니다.")
    try:
        now = payload_for(out_kind, params)
    except ViewerDataError as e:
        return {"ok": False, "reply": str(e), "engine": engine, "kind": out_kind, "pending": None, "changes": [], "ui": {}}
    same = [c for c in changes if c["old"] == c["new"]]
    changes = [c for c in changes if c["old"] != c["new"]]
    for c in changes:           # 모든 변경 항목에 대상 ID와 적용 범위를 붙인다(서버가 확정한 범위)
        c.setdefault("target_id", "plate" if c.get("param") in ("lx", "ly", "thickness") else "conditions")
        c["scope"] = "part" if c.get("geometry") else ("whole" if c["target_id"] == "plate" else "conditions")
    param_changes = [c for c in changes if not c.get("geometry")]
    if same and not changes:
        reply.append("이미 같은 조건입니다: " + " · ".join(f"{c['label']} {_fmt(float(c['new'])) if not isinstance(c['new'], str) else c['new']}{(' ' + c['unit']) if c['unit'] else ''}" for c in same) + ". 조건을 그대로 두고 결과를 보여드립니다.")
    # 변경 요약과 이전/현재 비교는 계산 결과에서 읽는다
    geo_changes = [c for c in changes if c.get("geometry")]
    if geo_changes:
        reply.append("변경 내역: " + " · ".join(f"{c['label']} {_fmt(float(c['old'])) if not isinstance(c['old'], str) else c['old']}→{_fmt(float(c['new'])) if not isinstance(c['new'], str) else c['new']}{(' ' + c['unit']) if c['unit'] else ''}" for c in geo_changes)
                     + f" (적용 범위: {scope_info['applies_to']}).")
    if param_changes:
        parts = [f"{c['label']} {_fmt(float(c['old'])) if not isinstance(c['old'], str) else c['old']}→{_fmt(float(c['new'])) if not isinstance(c['new'], str) else c['new']}{(' ' + c['unit']) if c['unit'] else ''}" for c in param_changes]
        reply.append("적용: " + " · ".join(parts) + ".")
        if out_kind == "beam" and now["results"]["deflection"]["max_mm"] / now["results"]["deflection"]["inputs"]["L"] > SMALL_DEFLECTION:
            reply.append("⚠ " + small_def_warning(now["results"]["deflection"]["max_mm"], now["results"]["deflection"]["inputs"]["L"]))
        if out_kind == "beam" and before and before["kind"] == "beam":
            a0, a1 = before["results"]["deflection"]["max_mm"], now["results"]["deflection"]["max_mm"]
            reply.append(f"최대 처짐 {_fmt(a0)} → {_fmt(a1)} mm, {_ratio_phrase(a0, a1)}.")
        elif out_kind == "heat":
            reply.append("계산을 다시 해서 시간 변화를 갱신했습니다.")
    rec = None
    if changes:
        rec = {"kind": out_kind, "changes": [{k: c[k] for k in ("label", "old", "new", "unit", "param", "target_id", "scope") if k in c} for c in changes],
               "scope": scope_info["scope"], "applies_to": scope_info["applies_to"], "target_ids": sorted({c["target_id"] for c in changes}),
               "before_max_mm": before["results"]["deflection"]["max_mm"] if before and before["kind"] == "beam" else None,
               "after_max_mm": now["results"]["deflection"]["max_mm"] if out_kind == "beam" else None}
    for topic in ui.get("asks", []):
        reply.append(_explain_change(rec or (state.get("history") or [None])[-1]) if topic == "change" else _answer(topic, out_kind, params, now, state.get("selection") or {}))
    card = evidence_card(out_kind, params, now, sources, holes if out_kind == "heat" else None, feats if out_kind == "heat" else None)
    step = None
    if step_req:
        step = _step_check(out_kind, params, holes, feats)
        reply.append(step["summary"])
    if changes or out_kind != kind:
        now["evidence"] = card
    if ui.get("fem_state") or state.get("fem_results"):
        from cont.view.phys3d import fem_store
        fs = ui.get("fem_state") or {"fem_saved": state.get("fem_saved"), "fem_pending": state.get("fem_pending"), "fem_results": state.get("fem_results") or []}
        ui["fem_state"] = fs
        ui["fem_results"] = fem_store.classify(fs.get("fem_results") or [], fem_store.current_version(out_kind, params, holes if out_kind == "heat" else [], feats), fs.get("fem_saved"), aliases=(fem_store.legacy_version(out_kind, params, holes if out_kind == "heat" else [], feats),))
    return {"ok": True, "reply": "\n".join(reply) if reply else "변경 사항이 없습니다.", "kind": out_kind, "params": params, "sources": sources, "changes": changes,
            "payload": now if (param_changes or out_kind != kind) else None, "ui": ui, "evidence": card, "pending": pending, "engine": engine, "scope": scope, "scope_info": scope_info,
            "geom_version": geom_version({"kind": out_kind, "params": params, "holes": holes if out_kind == "heat" else [], "features": feats if out_kind == "heat" else []}),
            "change_record": rec, "holes": holes if out_kind == "heat" else [], "features": feats if out_kind == "heat" else [], "prev_features": prev_feats, "prev_holes": prev_holes if holes != prev_holes else state.get("prev_holes"), "step": step, "previous_max_mm": (before["results"]["deflection"]["max_mm"] if before and before["kind"] == "beam" else None)}


def _fem_hole_plate(params: Mapping[str, Any], sources: Mapping[str, str], holes: list[dict[str, float]], feats: list[dict[str, Any]], a: Mapping[str, Any], text: str, state: Mapping[str, Any]) -> dict[str, Any]:
    """구멍 판 FEM 조건 묶음 서비스(fem_conditions)를 거쳐 푼다. 조건 검증·출처·계산 방식 선택은 서비스가 하며 여기서는 말로 옮기기만 한다.
    하중이 없으면 묻고, 방식을 고르지 않으면 선택을 묻고, 탐색 계산이면 카드에 가정이 남는다. fem_state(saved/pending)는 클라이언트가 저장한다."""
    from cont.view.phys3d import fem_conditions as fc, femplate
    from cont.view.phys3d import fem_store
    dims = {"lx": float(params["lx"]), "ly": float(params["ly"]), "thickness": float(params["thickness"])}
    model = fem_store.plate_model(params, holes, feats)    # 버전은 치수·구멍 해시라 CAD 엔진 없이 구한다(숫자 표기는 화면 JSON과 같게 맞춘다)
    keep = {"fem_saved": state.get("fem_saved"), "fem_pending": state.get("fem_pending"), "fem_results": list(state.get("fem_results") or [])}
    try:
        from cont.view.phys3d import cad as _cad
        _cad.check_holes(model.dims, model.holes)          # 가장자리에 걸치거나 겹치는 구멍은 계산 전에 이유와 함께 거절한다(격자·구속점 오류로 이어지지 않게)
        femplate.check_scope(model)
        if not femplate.available():
            raise femplate.FemError("Gmsh 또는 scikit-fem을 쓸 수 없는 환경입니다")
    except (femplate.FemError, _cad.CadError) as e:
        return {"reply": f"구멍 판 응력 해석을 하지 않았습니다: {e}", "card": {"ok": False, "reason": str(e), "reasons": getattr(e, "reasons", [str(e)])}, "state": keep}
    e = _e_of(str(params.get("material", "steel")))
    mat_data = {"name": f"{params.get('material')} 자료값", "E_MPa": float(e[0]), "nu": 0.3, "source": f"{e[1]}; ν=0.3은 대표값"} if e else None
    force = a.get("force_n")
    resolved = fc.resolve_conditions(
        target={"shape_id": state.get("shape_id") or "plate", "cad_version": model.version, "refs": femplate.face_refs(model)}, user_text=text,
        llm_input={"load": {"value": force, "unit": "N"}} if force is not None else None, saved=state.get("fem_saved"), pending=state.get("fem_pending"),
        material_data=mat_data, mode=a.get("mode"), confirm=bool(a.get("confirm")), scale=a.get("scale"),
        mesh_proposal={"element": "사면체", "order": 2, "far_size_mm": max(4.0 * max(1.0, dims["ly"] / 50.0), 5.0), "hole_size_mm": 1.5 * max(1.0, dims["ly"] / 50.0), "transition_mm": 0.3 * dims["ly"], "local_refinement": "구멍 벽 거리 기반 크기장"})
    st = resolved["status"]
    base_card = {"ok": False, "status": st, "condition_set": resolved, "needs": resolved["questions"], "proposed_conditions": {"confirmed_by_user": False, "conditions": resolved["proposal"]["conditions"]}}
    listing = fc.describe(resolved)
    if st in ("rejected", "reselect"):
        why = resolved["rejections"] + [r["reason"] for r in resolved["reselect"]]
        return {"reply": "구멍 판 응력 해석을 하지 않았습니다: " + "; ".join(why), "card": {**base_card, "reason": "; ".join(why), "reasons": why}, "state": keep}
    if st in ("needs_input", "needs_mode_choice"):
        notes = (" " + " ".join(resolved["notes"])) if resolved["notes"] else ""
        reason = "하중 미입력" if "load_value" not in resolved["conditions"] else ("계산 방식 미선택" if st == "needs_mode_choice" else "확정되지 않은 조건")
        reply = ("하중이 정해지지 않아 응력 해석을 시작하지 않았습니다. " if "load_value" not in resolved["conditions"] else "") + " ".join(resolved["questions"]) + notes + "\n제안 조건(edge.x1 하중·edge.x0 고정 포함, 사용자 확정 아님):\n" + listing
        return {"reply": reply, "card": {**base_card, "reason": reason, "reasons": [reason]}, "state": {"fem_saved": fc.confirmed_record(resolved) if "load_value" in resolved["conditions"] else keep["fem_saved"], "fem_pending": resolved["proposal"], "fem_results": keep["fem_results"]}}
    try:
        out = fc.run_conditions(resolved, model)
    except femplate.FemError as e:                              # 격자·구속점 등 계산 중 지원 범위 오류: 서버를 멈추지 않고 이유를 알리며 마지막 유효 결과(fem_results)는 그대로 둔다
        return {"reply": f"구멍 판 응력 해석을 하지 않았습니다: {e} 이전 저장 결과는 그대로 유지했습니다.", "card": {**base_card, "reason": str(e), "reasons": [str(e)]}, "state": keep}
    res, card = out["result"], out["card"]
    hoop = femplate.hole_edge_hoop_stress(res)
    P = float(resolved["conditions"]["load_value"]["value"])
    ref = femplate.hole_plate_reference(model, P)
    cmp = (f" 기준식(Kt={ref['Kt_net']:.4g}, 보조 비교값·원문 미대조) {ref['sigma_max_ref_MPa']:.4g} MPa와 비교하면 {100 * (hoop['value_MPa'] - ref['sigma_max_ref_MPa']) / ref['sigma_max_ref_MPa']:+.1f}%(거친 격자 한 번의 결과라 격자 수렴 전 값이며 판정 기준이 아닙니다)." if ref.get("applicable") else " 기준식 적용 조건(구멍 하나·판 중앙·길이≥폭의 2배)이 맞지 않아 기준식과 비교하지 않았습니다.")
    explor = res["calc_mode"] == "exploratory"
    reply = (f"[{res['calc_mode_label']}] 구멍 판 선형 탄성 FEM을 계산했습니다(형상 {res['cad_version']}, x 방향 인장 {P:g} N, 재료 {res['material']['name']}). "
             + ("다음은 사용자가 확정하지 않은 가정입니다: " + ", ".join(x["key"] for x in resolved["assumptions"]) + ". 이 결과는 탐색 계산이며 확정 조건 계산이 아닙니다. " if explor else "모든 조건이 확정되어 있습니다. ")
             + f"구멍 벽 θ=90° 후프 응력 {hoop['value_MPa']:.4g} MPa(복원 응력·거친 격자 {res['mesh']['tets']}개 사면체).{cmp} 힘 평형 잔차 {res['equilibrium']['residual_rel']:.1e}. "
             + "정확도 검증(격자 수렴 3단계)은 이 응답에서 하지 않았고 실측 검증도 하지 않았습니다.")
    card["detail"]["input_basis"] = {"load_N": P, "load_source": resolved["conditions"]["load_value"]["source_label"], "confirmed_by_user": not explor}
    from cont.view.phys3d import fem_store
    ptr = fem_store.store(out)                                     # 결과 산출물(해시)과 세션 포인터: 저장·복원 때 재계산 없이 다시 보여 줄 수 있다
    return {"reply": reply, "card": card, "state": {"fem_saved": fc.confirmed_record(resolved), "fem_pending": None, "fem_results": [ptr] + keep["fem_results"]}}


def _where(r: Mapping[str, Any]) -> str:
    c = r.get("computed_on") or {}
    e = c.get("engine") or {}
    eng = f", {e.get('name')} {e.get('version') or ''}".rstrip() if e else ""
    return ("이 PC" if c.get("where") == "local" else "이 PC의 별도 작업 프로세스" if c.get("where") == "local-process" else f"원격 CAD 계산 환경({c.get('host', '?')})") + eng


def _step_check(kind: str, params: Mapping[str, Any], holes: list[dict[str, float]], feats: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """현재 CAD를 STEP으로 쓰고 다시 열어 외곽·구멍까지 대조한다. 파일 해시를 함께 돌려 같은 파일임을 추적한다."""
    k = "plate" if kind == "heat" else kind
    dims = ({"lx": params["lx"], "ly": params["ly"], "thickness": params["thickness"]} if k == "plate" else {"length": params["length"], "width": params["width"], "depth": params["depth"]})
    res = cadjob.run({"kind": k, "dims": dims, "holes": holes if k == "plate" else [], "features": (feats or []) if k == "plate" else [], "step": True})
    st = res["step"]
    r, sha = st["reopen"], st["sha256"]
    ok = r["matches_model"]
    art = step_store.put(st)                                  # 방금 내보낸 파일을 그대로 보관하고, 표시 해시·내려받는 파일을 이 산출물 하나로 맞춘다
    return {"ok": ok, "version": res["version"], "sha256": art["sha256"], "artifact_id": art["artifact_id"], "bytes": art["bytes"], "reopen": r, "url": f"/api/cad/step?id={art['artifact_id']}", "computed_on": res["computed_on"],
            "summary": ("STEP 대조 통과: " if ok else "⚠ STEP 대조 불일치: ") + f"솔리드 {r['solids']}개, 부피 {_fmt(r['volume_mm3'])} mm³, 외곽 {' × '.join(_fmt(c) for c in r['extent_mm'])} mm, 구멍 {len(r['holes_found'])}개 위치·지름 {'일치' if r['holes_ok'] else '불일치'} (sha256 {sha[:12]}, 계산 위치 {_where(res)})."}


_SENS = {"load_n": "하중에 비례", "e_mpa": "탄성계수에 반비례", "width": "폭에 반비례", "depth": "높이의 3제곱에 반비례", "length": "길이의 3제곱에 비례(가운데 하중 기준)"}


def _ratio_phrase(before: float, after: float) -> str:
    """변화 비율을 '이전의 2배, 100% 증가'로 쓴다('이전 대비 200%'는 증가분과 헷갈려 쓰지 않는다)."""
    r = after / before
    pct = (r - 1) * 100
    if abs(pct) < 0.05:
        return "이전과 같음"
    return f"이전의 {r:.3g}배, {abs(pct):.0f}% {'증가' if pct > 0 else '감소'}"


def _explain_change(rec: Mapping[str, Any] | None) -> str:
    """직전 조건 변경의 이유와 결과 변화. 값은 계산 결과(기록)에서 읽고, 관계식 설명은 해석식의 비례 관계만 쓴다."""
    if not rec or not rec.get("changes"):
        return "아직 설명할 조건 변경이 없습니다. 조건을 바꾼 뒤 물어봐 주세요."
    parts = " · ".join(f"{c['label']} {_fmt(float(c['old'])) if not isinstance(c['old'], str) else c['old']}→{_fmt(float(c['new'])) if not isinstance(c['new'], str) else c['new']}{(' ' + c['unit']) if c.get('unit') else ''}" for c in rec["changes"])
    out = f"직전에 바뀐 조건: {parts}."
    b, a = rec.get("before_max_mm"), rec.get("after_max_mm")
    if rec.get("kind") == "beam" and b and a:
        why = [_SENS[c["param"]] for c in rec["changes"] if c.get("param") in _SENS]
        out += f" 최대 처짐은 {_fmt(b)} → {_fmt(a)} mm, {_ratio_phrase(b, a)}로 바뀌었습니다."
        if why:
            out += " 보 해석식에서 처짐은 " + ", ".join(why) + "하므로 방향이 맞습니다."
    else:
        out += " 이 변경으로 계산을 다시 했고 결과 그래프가 갱신되었습니다."
    return out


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

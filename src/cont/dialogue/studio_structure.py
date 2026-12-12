"""Studio의 구조 요청(컵·관·보): LLM이 요청을 구조화한 JSON을 코드가 검증하고 명세·계산·저장 기록으로 바꾼다.

- LLM은 문장을 해석해 `{"structure": {...}}` 한 개를 낼 뿐이다. 대상·종류·변경 항목·값은 여기서 검증하고, 모르는 항목·범위 밖 값은 거절한다.
  특정 문장에만 반응하는 키워드 분기는 두지 않는다(같은 요청의 다른 말투도 LLM이 같은 구조로 만든다). 대상이 둘 이상이라 불명확하면 되묻는다.
- 구조 렌더링에는 생성 모델(SDXL 등)을 쓰지 않는다: 명세에서 `cont.structure.render`가 그린다.
- 숫자(처짐 등)는 지원 계산기(`cont.structure.calc`)만 만든다. 지원하지 않는 계산(관 압력·컵 냉각 등)은 지원하지 않는다고 답한다.
"""
from __future__ import annotations

import json
import math
import os
import re
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping

import yaml

from cont.structure import BeamSpec, CupSpec, Load, PipeSpec, StructureError, from_dict

CONFIG_DIR = Path(os.environ.get("CONT_CONFIG_DIR", Path(__file__).resolve().parents[3] / "config"))
KINDS = {"cup": "컵", "pipe": "관", "beam": "보"}
OPS = ("create", "modify", "calculate")
# LLM이 쓰는 매개변수 이름(길이 mm, 하중 N, 탄성계수 MPa). 이름 밖의 항목은 거절한다.
PARAMS: dict[str, tuple[str, ...]] = {
    "cup": ("height", "outer_d", "wall", "base", "fill"),
    "pipe": ("length", "radius", "wall", "throat_radius", "throat_center", "throat_length", "taper_length"),
    "beam": ("length", "width", "depth", "load_at", "load_n"),
}
LABELS = {"height": "높이", "outer_d": "바깥지름", "wall": "벽 두께", "base": "바닥 두께", "fill": "물 높이 비율", "length": "길이", "radius": "안쪽 반지름",
          "throat_radius": "가운데(수축부) 반지름", "throat_center": "수축부 위치 비율", "throat_length": "수축부 길이", "taper_length": "경사 길이",
          "width": "폭", "depth": "깊이", "load_at": "하중 위치", "load_n": "하중(N)"}
PHENOMENON = {"cup": "heat_transfer", "pipe": "fluid_flow", "beam": "bending"}

STRUCT_RULE = (
    " 사용자가 컵·관·보의 구조를 단면으로 보여 달라고 하거나(만들기), 만든 구조를 고쳐 달라고 하거나(수정), 보의 처짐을 계산해 달라고 할 때만, 다른 글 없이 JSON 한 개만 출력한다. "
    "만들기: {\"structure\":{\"op\":\"create\",\"kind\":\"pipe\",\"params\":{\"throat_radius\":10}}}. "
    "수정: {\"structure\":{\"op\":\"modify\",\"kind\":\"pipe\",\"target\":\"target.pipe.001\",\"changes\":{\"throat_radius\":8}}} — 상대적으로 말하면(더 좁혀줘 등) 'scale':{\"throat_radius\":0.8}처럼 곱할 비율을 쓴다. "
    "계산: {\"structure\":{\"op\":\"calculate\",\"kind\":\"beam\",\"target\":\"target.beam.001\",\"conditions\":{\"load_n\":1000,\"youngs_modulus_mpa\":200000}}} — 재질 이름만 말하면(대화 앞부분에서 말한 재질 포함, 예: 강재) conditions에 탄성계수 숫자를 쓰지 말고 'material':'steel'(steel·aluminum·copper)만 쓴다. 하중은 사용자가 말한 N 값만 쓴다. "
    "kind는 cup·pipe·beam, 길이는 mm다. target에는 능력 표 아래 '현재 구조 대상'의 ID를 쓰고, '아까 만든 것'은 'latest'를 쓴다. 사용자가 대상을 말하지 않았고 같은 종류가 둘 이상이면 target을 비운다. "
    "말 매핑: 관의 radius는 수축부 밖 몸체 부분의 안쪽 반지름(내경의 절반, PipeSpec.radius)이고, '가운데·좁은 곳·수축부 반지름'은 throat_radius다. '관 하나 더·또 만들어줘'는 새 대상을 만드는 create다(기존 관을 고치는 modify가 아니다). 허용 매개변수: cup(height,outer_d,wall,base,fill) pipe(length,radius,wall,throat_radius,throat_center,throat_length,taper_length) beam(length,width,depth,load_at,load_n). "
    "사용자가 문장에서 말한 수치만 params·changes·conditions에 넣고, 말하지 않은 치수는 넣지 않는다(기본값은 코드가 정한다). 예: 치수를 말하지 않은 관 만들기는 \"params\":{}. 인사·일반 설명·'왜 그래' 같은 질문, 그림(이미지)을 만들어 달라는 요청, 관 압력·컵 냉각 수치 계산 요청에는 이 JSON을 쓰지 않는다(지원하지 않는 계산은 지원하지 않는다고 답한다). ")


class StructureRequestError(ValueError):
    pass


def parse_structure_request(raw: str) -> dict[str, Any] | None:
    """LLM 출력이 구조 요청 JSON이면 검증한 요청을, 아니면 None. 모양이 비슷한데 틀린 것은 StructureRequestError."""
    t = raw.strip()
    if t.startswith("```"):
        t = t.strip("`").removeprefix("json").strip()
    if not t.startswith("{"):
        return None
    try:
        obj, end = json.JSONDecoder().raw_decode(t)            # 실제 LLM이 JSON을 두 줄 이상 내는 일이 있다(예: 생성 뒤에 요청하지 않은 계산). 첫 요청 하나만 쓴다
    except ValueError:
        return None
    rest = t[end:].strip()
    if rest and not rest.startswith("{"):
        return None                                            # JSON 뒤에 일반 문장이 붙은 것은 구조 요청으로 보지 않는다(기존 동작과 같다)
    ignored: list[str] = []                                    # 첫 요청 뒤에 온 JSON 요청은 실행하지 않되 버렸다는 사실을 기록해 답에 알린다
    dec = json.JSONDecoder()
    while rest.startswith("{"):
        try:
            extra, n = dec.raw_decode(rest)
        except ValueError:
            ignored.append("해석할 수 없는 요청")
            break
        a2 = extra.get("structure") if isinstance(extra, Mapping) else None
        ignored.append(str(a2.get("op")) if isinstance(a2, Mapping) and a2.get("op") else "알 수 없는 요청")
        rest = rest[n:].strip()
    if not isinstance(obj, Mapping) or "structure" not in obj:
        return None
    a = obj["structure"]
    if not isinstance(a, Mapping):
        raise StructureRequestError("구조 요청의 모양이 맞지 않습니다")
    op, kind = a.get("op"), a.get("kind")
    if op not in OPS:
        raise StructureRequestError(f"op는 {OPS} 중 하나여야 합니다")
    if kind is not None and kind not in KINDS:
        raise StructureRequestError(f"kind는 {tuple(KINDS)} 중 하나여야 합니다")
    if op == "create" and kind is None:
        raise StructureRequestError("만들 구조의 종류(kind)가 없습니다")
    target = a.get("target")
    if target is not None and not isinstance(target, str):
        raise StructureRequestError("target은 문자열이어야 합니다")
    out: dict[str, Any] = {"op": op, "kind": kind, "target": target or None}
    for key in ("params", "changes", "scale", "conditions"):
        v = a.get(key)
        if v is not None and not isinstance(v, Mapping):
            raise StructureRequestError(f"{key}는 객체여야 합니다")
        out[key] = dict(v or {})
    mat = a.get("material")
    out["material"] = str(mat) if mat is not None else None
    name = a.get("name")
    out["name"] = str(name) if name is not None else None
    out["ignored_extra"] = ignored
    if kind == "beam":                                          # 실제 모델은 보 단면 높이를 height로 내기도 한다(실측). 보에는 depth뿐이라 같은 뜻으로 받는다. 값의 근거는 ground_items가 따로 확인한다
        for key in ("params", "changes", "scale"):
            d = out[key]
            if "height" in d:
                v = d.pop("height")
                d.setdefault("depth", v)
    return out


def _num(name: str, v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise StructureRequestError(f"{name}의 값이 유한한 숫자가 아닙니다: {v!r}")
    return float(v)


def check_names(kind: str, d: Mapping[str, Any], what: str) -> None:
    bad = [k for k in d if k not in PARAMS[kind]]
    if bad:
        raise StructureRequestError(f"{KINDS[kind]}에는 {what} 항목 {bad}가 없습니다(있는 것: {list(PARAMS[kind])})")


def spec_params(spec: "CupSpec | PipeSpec | BeamSpec") -> dict[str, float | None]:
    if isinstance(spec, CupSpec):
        return {k: getattr(spec, k) for k in PARAMS["cup"]}
    if isinstance(spec, PipeSpec):
        return {k: getattr(spec, k) for k in PARAMS["pipe"]}
    ld = spec.loads[0]
    return {"length": spec.length, "width": spec.width, "depth": spec.depth, "load_at": ld.at, "load_n": ld.magnitude}


def build_spec(kind: str, params: Mapping[str, Any], name: str | None = None) -> "CupSpec | PipeSpec | BeamSpec":
    check_names(kind, params, "만들 때 쓰는")
    p = {k: _num(k, v) for k, v in params.items() if v is not None}
    nm = {"name": name} if name else {}
    try:
        if kind == "cup":
            return CupSpec(**p, **nm)
        if kind == "pipe":
            return PipeSpec(**p, **nm)
        return _beam(p, nm, None)
    except StructureError as e:
        raise StructureRequestError(str(e)) from e


def _beam(p: dict[str, float], nm: dict[str, Any], base: "BeamSpec | None") -> BeamSpec:
    from cont.structure import Support
    length = p.get("length", base.length if base else 400.0)
    load_at = p["load_at"] if "load_at" in p else (base.loads[0].at if base is not None else length / 2)
    mag = p["load_n"] if "load_n" in p else (base.loads[0].magnitude if base else None)
    src = dict(getattr(base, "input_sources", {}) or {})
    src.update({k: "user_stated" for k in p})
    return BeamSpec(length=length, width=p.get("width", base.width if base else 20.0), depth=p.get("depth", base.depth if base else 30.0),
                    supports=(Support("support.left", 0.0, "pin"), Support("support.right", length, "roller")),
                    loads=(Load("load.main", load_at, mag),), name=nm.get("name", base.name if base else "보"),
                    dimension_status=_status("beam", src), input_sources=src)


def _status(kind: str, sources: Mapping[str, str]) -> str:
    """사용자가 말한 항목이 하나도 없으면 설명용, 일부면 partial_user_input, 모든 항목이면 user_input."""
    if not sources:
        return "illustrative"
    return "user_input" if all(k in sources for k in PARAMS[kind] if k not in ("fill",)) else "partial_user_input"


def apply_changes(spec: "CupSpec | PipeSpec | BeamSpec", changes: Mapping[str, Any], scale: Mapping[str, Any]) -> "CupSpec | PipeSpec | BeamSpec":
    kind = spec.kind
    check_names(kind, changes, "고칠 수 있는")
    check_names(kind, scale, "비율로 고칠 수 있는")
    cur = spec_params(spec)
    new: dict[str, float] = {}
    for k, v in changes.items():
        new[k] = _num(k, v)
    for k, f in scale.items():
        f = _num(k, f)
        if not 0 < f <= 100:
            raise StructureRequestError(f"{k} 비율 {f}: 0 초과 100 이하여야 합니다")
        if cur[k] is None:
            raise StructureRequestError(f"{LABELS[k]}이 아직 정해지지 않아 비율로 바꿀 수 없습니다")
        new[k] = (new[k] if k in new else float(cur[k])) * f
    if not new:
        raise StructureRequestError("바꿀 항목이 없습니다")
    try:
        if kind == "beam":
            return _beam(new, {}, spec)                                       # type: ignore[arg-type]
        src = dict(spec.input_sources or {})
        src.update({k: ("user_stated" if k in changes else "suggestion_accepted") for k in new})
        return replace(spec, dimension_status=_status(kind, src), input_sources=src, **new)
    except StructureError as e:
        raise StructureRequestError(str(e)) from e


def describe(spec: "CupSpec | PipeSpec | BeamSpec") -> str:
    p = spec_params(spec)
    return ", ".join(f"{LABELS[k]} {v:g}" + ("" if k in ("fill", "throat_center") else "mm" if k != "load_n" else "N") for k, v in p.items() if v is not None)


def material_modulus(name: str, config_dir: Path | None = None) -> tuple[float, str]:
    with open((config_dir or CONFIG_DIR) / "structure" / "materials.yaml", encoding="utf-8") as fh:
        mats = (yaml.safe_load(fh) or {}).get("materials") or {}
    m = mats.get(name)
    if not m:
        raise StructureRequestError(f"재질 '{name}'의 기본 가정이 없습니다(있는 것: {sorted(mats)}). 탄성계수를 직접 알려 주세요")
    return float(m["youngs_modulus_mpa"]), str(m.get("label", name))


# --- 숫자 근거: 사용자가 한 말에서 (항목·값·단위·구절)을 뽑아 LLM이 낸 값과 항목별로 맞춘다 ---------------------------------
_QTY = re.compile(r"(?<![\w.])([-−]?\d[\d,]*(?:\.\d+)?)\s*(mm|cm|kN|MPa|GPa|N|m(?![a-zA-Z])|%|퍼센트)?")
_TARGET_REF = re.compile(r"(?:관|컵|보)\s*\d+|\d+\s*(?:번째|번|개|호)")          # '관 1', '2번'은 대상 번호이지 치수가 아니다
_CLAUSE = re.compile(r"[,，;·\n]|그리고|하고|이고|이며|이랑|인데|고\s")
# 단위 → (물리량, SI에 가까운 기준 단위로의 환산: 길이 mm, 힘 N, 압력 MPa, 비율 1)
_UNITS = {"mm": ("length", 1.0), "cm": ("length", 10.0), "m": ("length", 1000.0), "N": ("force", 1.0), "kN": ("force", 1000.0),
          "MPa": ("pressure", 1.0), "GPa": ("pressure", 1000.0), "%": ("ratio", 0.01), "퍼센트": ("ratio", 0.01)}
QUANTITY = {k: "length" for k in ("height", "outer_d", "wall", "base", "length", "radius", "throat_radius", "throat_length", "taper_length", "width", "depth", "load_at")}
QUANTITY.update({"load_n": "force", "youngs_modulus_mpa": "pressure", "fill": "ratio", "throat_center": "ratio"})
# 항목 말(구체적인 것부터). 같은 구절에서 먼저 잡힌 말이 자리를 차지한다.
_KEYS = (("throat_length", r"(?:수축부|목)\s*길이"), ("throat_center", r"(?:수축부|목)\s*위치"), ("taper_length", r"경사\s*(?:구간\s*)?길이"),
         ("throat_radius", r"(?:가운데|좁은\s*(?:곳|부분)|수축부|목)(?:\s*\(수축부\))?(?:\s*(?:부분|쪽))?(?:\s*(?:반지름|반경))?"),
         ("load_at", r"하중\s*위치|힘\s*위치"), ("load_n", r"하중|힘|무게"), ("youngs_modulus_mpa", r"탄성\s*계수|영률"),
         ("fill", r"물\s*높이|수위|물(?:을)?\s*채"), ("outer_d", r"바깥\s*지름|외경|(?<!반)지름|직경"),
         ("base", r"바닥(?:\s*두께)?"), ("wall", r"벽(?:\s*두께)?|두께"), ("radius", r"안쪽\s*반지름|관\s*반지름|반지름|반경"),
         ("width", r"폭|너비"), ("depth", r"깊이|단면\s*높이"), ("height", r"높이|키"), ("length", r"길이"))
_KEY_RE = tuple((k, re.compile(p)) for k, p in _KEYS)


_GROUPED = re.compile(r"(?<![\d,.])\d{1,3}(?:,\d{3})+(?![\d,])")      # 올바른 천 단위 표기: 1,500 · 12,345,678


def _blank_targets(text: str) -> str:
    return _TARGET_REF.sub(lambda m: " " * len(m.group(0)), text or "")


def _normalize_numbers(text: str) -> str:
    """숫자 안의 올바른 천 단위 쉼표는 절 구분보다 먼저 숫자로 묶고(1,500 → 1500), 그룹이 맞지 않는 표기(1,50 · 1,5000)는
    일부 숫자만 취하지 않도록 통째로 비운다(그 값은 근거가 없어 되묻게 된다). 숫자 뒤 쉼표+공백('20 mm, 폭')은 절 구분이라 건드리지 않는다."""
    t = _GROUPED.sub(lambda m: m.group(0).replace(",", ""), text or "")
    return re.sub(r"\d[\d,]*\d(?:\.\d+)?", lambda m: " " * len(m.group(0)) if "," in m.group(0) else m.group(0), t)


def quantities(text: str) -> list[dict[str, Any]]:
    """문장에서 (값·단위·물리량·가까운 항목 말·구절)을 뽑는다. 대상 번호('관 1')는 값이 아니다."""
    t = _blank_targets(_normalize_numbers(text))
    out: list[dict[str, Any]] = []
    pos = 0
    for part in _CLAUSE.split(t):
        start = t.find(part, pos) if part else pos
        pos = start + len(part)
        taken: list[tuple[int, int, str]] = []
        for k, rx in _KEY_RE:
            for m in rx.finditer(part):
                if not any(a < m.end() and m.start() < b for a, b, _ in taken):
                    taken.append((m.start(), m.end(), k))
        for m in _QTY.finditer(part):
            try:
                val = float(m.group(1).replace(",", "").replace("−", "-"))
            except ValueError:
                continue
            unit = m.group(2)
            qty0 = _UNITS[unit][0] if unit else None
            cands = [(m.start() - b, 0, k) for a, b, k in taken if b <= m.start() and qty0 in (None, QUANTITY.get(k))]
            cands += [(a - m.end(), 1, k) for a, b, k in taken if a >= m.end() and qty0 in (None, QUANTITY.get(k))]
            key = min(cands)[2] if cands else None                      # 단위 종류가 맞는 항목 말 중 가장 가까운 것(같으면 앞의 것)
            qty, f = _UNITS[unit] if unit else (None, 1.0)
            out.append({"value": val, "unit": unit, "quantity": qty, "factor": f, "item": key, "phrase": part.strip()[:60]})
    return out


_BEAM_WORD = re.compile(r"(?<![가-힣])보(?:에|의|를|가|는|인|이|와|도)?(?![가-힣])")


def describes_new_beam(text: str) -> bool:
    """'만들어 줘'가 없어도 사용자가 문장 안에서 보 하나를 직접 설명했는지: '보'라는 말과 길이(길이 말 옆의 길이 단위 숫자), 힘 단위 숫자가 함께 있을 때만.
    '하중 1500 N일 때 처짐을 계산해 줘'처럼 대상을 설명하지 않은 문장은 해당하지 않는다."""
    t = text or ""
    if not _BEAM_WORD.search(t):
        return False
    qs = quantities(t)
    return any(q["item"] == "length" and q["quantity"] == "length" for q in qs) and any(q["quantity"] == "force" for q in qs)


def fill_unique_load(kind: str | None, params: Mapping[str, Any], text: str) -> dict[str, Any]:
    """보를 만들 때 LLM이 하중(load_n)을 빠뜨렸으면, 사용자 문장에 힘 단위 숫자가 정확히 하나일 때만 그 값을 N으로 환산해 채운다.
    값의 근거는 이어서 ground_items가 다시 확인한다(같은 문장·단위 종류·환산값). 숫자가 둘 이상이거나 힘 단위가 없으면 채우지 않는다."""
    out = dict(params)
    if kind != "beam" or out.get("load_n") is not None:
        return out
    forces = [q for q in quantities(text) if q["quantity"] == "force"]
    if len(forces) == 1 and forces[0]["value"] > 0:
        out["load_n"] = forces[0]["value"] * forces[0]["factor"]
    return out


def fill_stated_dimensions(kind: str | None, params: Mapping[str, Any], text: str) -> dict[str, Any]:
    """보를 만들 때 LLM이 길이·폭·단면 높이를 빠뜨렸으면, 사용자가 그 항목 말('길이'·'폭'·'높이/단면 높이') 옆에 길이 단위로 말한 숫자가
    정확히 하나일 때만 mm로 환산해 채운다. 값의 근거는 이어서 ground_items가 다시 확인한다. 항목 말 옆 숫자가 둘 이상이거나 단위가 길이가 아니면 채우지 않는다."""
    out = dict(params)
    if kind != "beam":
        return out
    qs = quantities(text)
    for key, items in (("length", ("length",)), ("width", ("width",)), ("depth", ("depth", "height"))):
        if out.get(key) is not None:
            continue
        hits = [q for q in qs if q["item"] in items and q["quantity"] == "length"]
        if len(hits) == 1 and hits[0]["value"] > 0:
            out[key] = hits[0]["value"] * hits[0]["factor"]
    return out


def stored_inputs(spec: "CupSpec | PipeSpec | BeamSpec") -> dict[str, dict[str, Any]]:
    """계산에 다시 쓸 수 있는, 이 구조에 이미 저장된 입력. 사용자가 말한 것(user_stated)으로 기록된 보 하중 항목만 인정한다.
    기본 가정값(출처 없음)이나 제안 수락 값은 사용자 입력으로 승격하지 않는다."""
    if spec.kind != "beam":
        return {}
    src, cur, out = dict(spec.input_sources or {}), spec_params(spec), {}
    for k in ("load_n", "load_at"):
        if src.get(k) == "user_stated" and cur.get(k) is not None:
            out[k] = {"item": k, "label": LABELS.get(k, k), "value": cur[k], "unit": "N" if k == "load_n" else "mm", "phrase": "", "link": "stored_input"}
    return out


def ground_items(values: Mapping[str, Any], text: str, kind: str | None = None) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """LLM이 낸 항목별 값을, 사용자가 그 항목을 말한 구절의 숫자와 맞는 것만 남긴다.
    맞는 조건: ① 같은 항목 말 옆의 숫자 ② 단위가 그 항목의 물리량과 같음(길이·힘·압력·비율) ③ 단위 환산 뒤 값이 같음.
    항목 말이 없는 숫자는 문장에 숫자가 하나뿐이고 요청한 값도 하나뿐일 때만 그 항목에 쓴다(예: '5mm로 바꿔줘').
    반환: (남긴 값, 버린 값, 근거 목록[항목·값·단위·구절])."""
    qs = quantities(text)
    kept: dict[str, Any] = {}
    dropped: dict[str, Any] = {}
    ev: list[dict[str, Any]] = []
    alias = {"depth": "height"} if kind == "beam" else {}            # 보에서 '높이'는 단면 높이(depth)다. 컵·관의 높이와 섞지 않는다
    for k, v in values.items():
        want = QUANTITY.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or want is None:
            dropped[k] = v
            continue
        hit = None
        for q in qs:
            by_unit = (q["item"] is None and q["quantity"] in ("force", "pressure") and q["quantity"] == want       # 단위가 물리량을 정한다: N은 힘, MPa는 압력
                       and sum(1 for kk in values if QUANTITY.get(kk) == want) == 1 and sum(1 for x in qs if x["quantity"] == want) == 1)
            if q["item"] != k and q["item"] != alias.get(k) and not (q["item"] is None and len(qs) == 1 and len(values) == 1) and not by_unit:
                continue
            if q["quantity"] not in (None, want):
                continue                                           # 예: 벽 두께에 '5N'은 단위 종류가 다르다
            fs = (q["factor"],) if q["quantity"] else ((1.0, 0.01) if want == "ratio" else (1.0,))      # 단위 없는 비율은 0.8 또는 80(%) 둘 다 인정
            if any(abs(float(v) - q["value"] * f) <= 1e-9 * max(1.0, abs(float(v))) for f in fs):
                hit = q
                break
        if hit is None:
            dropped[k] = v
        else:
            kept[k] = v
            ev.append({"item": k, "label": LABELS.get(k, k), "value": v, "unit": hit["unit"] or {"length": "mm", "force": "N", "pressure": "MPa", "ratio": ""}[want],
                       "phrase": hit["phrase"], "link": "item_phrase" if (hit["item"] is not None and hit["item"] in (k, alias.get(k))) else ("unit_kind" if hit["item"] is None and hit["quantity"] else "single_value")})
    return kept, dropped, ev


_REL = (("절반|반으로|반만", lambda m: 0.5), (r"(\d+(?:\.\d+)?)\s*배", lambda m: float(m.group(1))), ("두\\s*배", lambda m: 2.0),
        (r"(\d+(?:\.\d+)?)\s*(?:%|퍼센트)\s*(?:만큼\s*)?(?:줄|좁|작게|감소|낮|얇)", lambda m: 1 - float(m.group(1)) / 100),
        (r"(\d+(?:\.\d+)?)\s*(?:%|퍼센트)\s*(?:만큼\s*)?(?:늘|넓|키|크게|증가|높|두껍)", lambda m: 1 + float(m.group(1)) / 100))


def ground_scale(scale: Mapping[str, Any], text: str) -> tuple[dict[str, float], dict[str, float]]:
    """상대 변경 비율은 사용자가 비율을 분명히 말했을 때만 쓴다(절반·두 배·N%·N배). 그 밖('조금 좁혀줘')의 LLM 비율은 제안값일 뿐이라 따로 돌려준다."""
    expected = []
    for rx, fn in _REL:
        for m in re.finditer(rx, text or ""):
            try:
                expected.append(fn(m))
            except (ValueError, IndexError):
                pass
    kept: dict[str, float] = {}
    suggested: dict[str, float] = {}
    for k, f in scale.items():
        try:
            f = float(f)
        except (TypeError, ValueError):
            continue
        (kept if any(abs(f - e) < 1e-6 for e in expected) else suggested)[k] = f
    return kept, suggested


def fmt_value(v: Any) -> str:
    """변경 요약용 값 표기. 이전 값이 없던 항목(예: 하중 크기 없음)은 '없음'으로 적는다."""
    return "없음" if v is None else (f"{v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v))


def diff_params(a: Mapping[str, Any], b: Mapping[str, Any]) -> list[dict[str, Any]]:
    out = []
    for k in b:
        if a.get(k) != b.get(k):
            out.append({"name": k, "label": LABELS.get(k, k), "before": a.get(k), "after": b.get(k)})
    return out


_CENTER = re.compile(r"(?:정\s*)?(?:한\s*)?(?:가운데|중앙|한가운데|정중앙|중심)")
_NEG_AFTER = re.compile(r"^\s*(?:에서)?\s*(?:이|가|은|는|을|를|에|로|으로)?\s*(?:아니|아닌|말고|이외|외에|밖|빼고|제외|벗어|피해|떨어)")
_APPROX_AFTER = re.compile(r"^\s*(?:에서)?\s*(?:쯤|부근|근처|근방|주변|언저리|가까|인근|정도|비슷|대충|대략)")
_APPROX_BEFORE = re.compile(r"(?:대략|약|거의|대충|얼추)\s*$")
_LOAD_NEAR = re.compile(r"하중|힘|누르|걸|가해|올리|\d\s*(?:N|kN|뉴턴)")


def center_mode(text: str) -> str:
    """하중 문장의 '가운데' 표현을 셋으로 가른다: explicit(정확한 중앙, 0.5L로 기록) / negated(중앙이 아니라고 말함) / approx(중앙 부근 등 정확한 위치 아님).
    하중 말이 가까이 없거나 중앙 말이 없으면 none. 명시·부정·근사 어느 쪽도 아닌 위치 미지정 기본값은 여기서 만들지 않는다."""
    t = text or ""
    modes = []
    for m in _CENTER.finditer(t):
        if not _LOAD_NEAR.search(t[max(0, m.start() - 20):m.end() + 24]):
            continue
        after, before = t[m.end():m.end() + 12], t[max(0, m.start() - 6):m.start()]
        # 한국어 조사·접미: '가운데에/에서/쯤/부근/지점' — 부정과 근사를 먼저 가른다
        if _NEG_AFTER.match(after) or re.match(r"^\s*(?:에서)?\s*(?:이|가)?\s*아니", after):
            modes.append("negated")
        elif _APPROX_AFTER.match(after) or _APPROX_BEFORE.search(before):
            modes.append("approx")
        else:
            modes.append("explicit")
    if not modes:
        return "none"
    for k in ("negated", "approx", "explicit"):          # 한 문장에 섞이면 더 조심스러운 쪽(부정>근사>명시)
        if k in modes:
            return k
    return "none"


def ground_center(kind: str | None, params: Mapping[str, Any], kept: dict[str, Any], dropped: dict[str, Any], ev: list[dict[str, Any]], text: str):
    """보를 만들 때 사용자가 하중을 정확히 '가운데·중앙'에 둔다고 말했을 때만 하중 위치(load_at)를 길이의 0.5배로 인정한다(출처 user_stated).
    '가운데가 아니라 오른쪽', '중앙 부근'처럼 부정·근사 표현은 0.5L로 확정하지 않고, 모델이 낸 load_at이 있으면 근거가 없으므로 버린다.
    하중 위치를 따로 mm로 말한 경우는 ground_items 결과가 우선한다."""
    if kind != "beam" or "load_at" in kept or "load_n" not in kept:
        return kept, dropped, ev
    if center_mode(text) != "explicit":
        return kept, dropped, ev
    m = _CENTER.search(text)
    length = float(kept.get("length", 400.0))
    kept = {**kept, "load_at": length / 2}
    dropped = {k: v for k, v in dropped.items() if k != "load_at"}
    return kept, dropped, ev + [{"item": "load_at", "label": LABELS["load_at"], "value": length / 2, "unit": "mm", "phrase": m.group(0) if m else "가운데", "link": "center_word"}]


def stated_summary(spec: Any) -> str:
    """사용자가 말해서 반영한 보 조건을 한 줄로(길이 mm, 하중 N·위치, 양단 지지). 말하지 않은 값은 넣지 않는다."""
    if getattr(spec, "kind", "") != "beam":
        return ""
    src, ld = dict(spec.input_sources or {}), spec.loads[0]
    parts = []
    if src.get("length") == "user_stated":
        parts.append(f"길이 {spec.length:g} mm")
    if src.get("load_n") == "user_stated" and ld.magnitude is not None:
        pos = "중앙(0.5L)" if src.get("load_at") == "user_stated" and abs(ld.at - spec.length / 2) < 1e-6 else (f"위치 {ld.at:g} mm" if src.get("load_at") == "user_stated" else "")
        parts.append(f"하중 {ld.magnitude:g} N" + (f" {pos}" if pos else " (위치는 말씀하지 않아 기본 가정)"))
    if parts:
        parts.append("양단 지지(고정 형식)")
    return ", ".join(parts)

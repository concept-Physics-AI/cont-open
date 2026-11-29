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
    "말 매핑: 관의 radius는 관 전체(바깥쪽 몸체) 반지름이고, '가운데·좁은 곳·수축부 반지름'은 throat_radius다. '관 하나 더·또 만들어줘'는 새 대상을 만드는 create다(기존 관을 고치는 modify가 아니다). 허용 매개변수: cup(height,outer_d,wall,base,fill) pipe(length,radius,wall,throat_radius,throat_center,throat_length,taper_length) beam(length,width,depth,load_at,load_n). "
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
        obj = json.loads(t)
    except ValueError:
        return None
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
    return BeamSpec(length=length, width=p.get("width", base.width if base else 20.0), depth=p.get("depth", base.depth if base else 30.0),
                    supports=(Support("support.left", 0.0, "pin"), Support("support.right", length, "roller")),
                    loads=(Load("load.main", load_at, mag),), name=nm.get("name", base.name if base else "보"), dimension_status="user_input" if base is not None or p else "illustrative")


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
        return replace(spec, dimension_status="user_input", **new)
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


_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_UNIT_FACTORS = (1.0, 10.0, 100.0, 1000.0, 0.1, 0.01, 0.001)       # mm·cm·m, N·kN, MPa·GPa 같은 단위 환산을 허용한다


def numbers_in(text: str) -> list[float]:
    out = []
    for m in _NUM.finditer(text or ""):
        try:
            out.append(float(m.group(0).replace(",", "")))
        except ValueError:
            pass
    return out


def ground(values: Mapping[str, Any], text: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """LLM이 낸 숫자 중 사용자 문장에 나온 숫자(단위 환산 포함)와 맞는 것만 남긴다. 나머지는 사용자가 말하지 않은 값이라 버린다(값을 LLM이 지어내지 못하게 하는 코드 쪽 검사)."""
    nums = numbers_in(text)
    kept: dict[str, Any] = {}
    dropped: dict[str, Any] = {}
    for k, v in values.items():
        ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and any(
            abs(float(v) - n * f) <= 1e-9 * max(1.0, abs(float(v))) for n in nums for f in _UNIT_FACTORS)
        (kept if ok else dropped)[k] = v
    return kept, dropped


def diff_params(a: Mapping[str, Any], b: Mapping[str, Any]) -> list[dict[str, Any]]:
    out = []
    for k in b:
        if a.get(k) != b.get(k):
            out.append({"name": k, "label": LABELS.get(k, k), "before": a.get(k), "after": b.get(k)})
    return out

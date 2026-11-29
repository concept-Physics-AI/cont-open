"""지원 계산기와 설명용 변형 곡선: 단순 지지보(양 끝 핀·롤러)의 집중하중 처짐(오일러-베르누이 해석해).

- 지원 범위 밖(고정단·양 끝이 아닌 지지·하중 둘 이상·크기 없음·E 없음)이면 계산하지 않고 이유를 돌려준다. 숫자는 이 계산기만 만든다.
- 최대 처짐은 해석적 극값(연속 곡선의 정확한 최댓값)이다. 표본 곡선의 최댓값은 `sampled_max_mm`로 따로 적고, 표본이 극값을 놓친 정도를 함께 알 수 있다.
- 결과는 `structure_version`(계산에 쓴 보 명세 해시)과 입력 지문을 가진다. 렌더러는 현재 구조의 version과 다른 계산 결과를 거절한다.
- `shape_curve`는 크기 없는 설명용 변형 형상이다(하중 위치·지지 조건에 맞춘 단위 최대 1 곡선). 지원 조건이 아니면 None을 돌려 그리지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from .spec import BeamSpec

SOURCE = "analytic:euler_bernoulli_simply_supported_point_load"
SAMPLES = 40


def _supported_shape(beam: BeamSpec) -> bool:
    return (len(beam.supports) == 2 and {s.at for s in beam.supports} == {0.0, beam.length}
            and not any(s.kind == "fixed" for s in beam.supports))


def _y_unit(x: float, L: float, a: float) -> float:
    """하중점 a의 단위 하중(EI=1) 처짐. 양 끝 단순 지지."""
    b = L - a
    if x <= a:
        return b * x * (L * L - b * b - x * x) / (6 * L)
    return a * (L - x) * (L * L - a * a - (L - x) ** 2) / (6 * L)


def shape_curve(beam: BeamSpec) -> tuple[list[float], list[float]] | None:
    """설명용 변형 형상: 하중(들)의 위치를 따라 비대칭이 되고 최댓값이 1이 되게 정규화한 곡선. 지원 조건이 아니면 None(그리지 않는다)."""
    if not _supported_shape(beam):
        return None
    L = beam.length
    w = [(l.at, float(l.magnitude) if l.magnitude is not None else 1.0) for l in beam.loads]
    xs = [L * i / SAMPLES for i in range(SAMPLES + 1)]
    ys = [sum(m * _y_unit(x, L, a) for a, m in w) for x in xs]
    peak = max(abs(v) for v in ys) or 1.0
    return xs, [v / peak for v in ys]


def _unsupported(beam: BeamSpec, E: Any) -> str:
    if not _supported_shape(beam):
        return "지원 범위는 양 끝 두 지지(핀·롤러, 고정단 제외)입니다"
    if len(beam.loads) != 1:
        return "하중이 하나일 때만 계산합니다"
    if beam.loads[0].magnitude is None:
        return "하중 크기가 정해지지 않았습니다(설명용 하중)"
    if isinstance(E, bool) or not isinstance(E, (int, float)) or not math.isfinite(E) or not E > 0:
        return "탄성계수 E(MPa)가 필요합니다(0보다 큰 유한한 수)"
    return ""


def beam_deflection(beam: BeamSpec, youngs_modulus_mpa: float | None) -> dict[str, Any]:
    """최대 처짐(mm)과 곡선. 단위: 길이 mm, 하중 N, E MPa(N/mm²), 단면 2차 모멘트 mm⁴. 결과는 입력 보의 version을 적는다."""
    why = _unsupported(beam, youngs_modulus_mpa)
    if why:
        return {"supported": False, "reason": why, "source": SOURCE, "structure_version": beam.version}
    load = beam.loads[0]
    L, P, E = beam.length, float(load.magnitude), float(youngs_modulus_mpa)       # type: ignore[arg-type]
    I = beam.width * beam.depth ** 3 / 12.0
    a = load.at
    b = L - a
    at_load = P * a * a * b * b / (3 * E * I * L)
    # 해석적 극값: 긴 구간(길이 c, 반대 구간 d)에서 x*=sqrt((L²−d²)/3), y_max = P d (L²−d²)^1.5 / (9√3 E I L). 하중이 중앙이면 하중점과 같다.
    d = min(a, b)
    y_max = P * d * (L * L - d * d) ** 1.5 / (9 * math.sqrt(3) * E * I * L)
    x_star = math.sqrt((L * L - d * d) / 3)
    x_peak = x_star if a >= b else L - x_star
    xs = [L * i / SAMPLES for i in range(SAMPLES + 1)]
    curve = [P * _y_unit(x, L, a) / (E * I) for x in xs]
    inputs = {"L": L, "width": beam.width, "depth": beam.depth, "P": P, "E": E, "load_at": a, "I_mm4": I}
    return {"supported": True, "source": SOURCE, "unit": {"length": "mm", "load": "N", "E": "MPa"},
            "structure_version": beam.version, "inputs": inputs,
            "inputs_fingerprint": hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:12],
            "deflection_at_load_mm": at_load, "max_deflection_mm": y_max, "max_at_x_mm": x_peak,
            "sampled_max_mm": max(abs(v) for v in curve), "x_mm": xs, "y_mm": curve, "label": "계산된 변위(해석해)"}

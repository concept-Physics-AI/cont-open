"""지원 계산기: 단순 지지보의 중앙·임의 위치 집중하중 처짐(오일러-베르누이 해석해). 지원 범위 밖이면 계산하지 않고 이유를 돌려준다.

지원: 지지 두 곳(핀·롤러)이 양 끝, 하중 하나(크기·탄성계수 E 제공). 그 밖(고정단·여러 하중·다른 지지 위치)은 `supported=False`.
숫자는 이 계산기만 만든다. 이미지·설명 문구는 숫자를 만들지 않는다.
"""
from __future__ import annotations

from typing import Any

from .spec import BeamSpec, StructureError

SOURCE = "analytic:euler_bernoulli_simply_supported_point_load"


def beam_deflection(beam: BeamSpec, youngs_modulus_mpa: float | None) -> dict[str, Any]:
    """최대 처짐(mm)과 곡선. 단위: 길이 mm, 하중 N, E MPa(N/mm²), 단면 2차 모멘트 mm⁴."""
    why = _unsupported(beam, youngs_modulus_mpa)
    if why:
        return {"supported": False, "reason": why, "source": SOURCE}
    load = beam.loads[0]
    L, P, E = beam.length, float(load.magnitude), float(youngs_modulus_mpa)       # type: ignore[arg-type]
    I = beam.width * beam.depth ** 3 / 12.0
    a = min(load.at, L - load.at)          # 가까운 지지까지 거리
    b = L - a
    # 임의 위치 집중하중: 하중점 처짐 = P a² b² / (3 E I L). 최대 처짐은 중앙 하중일 때 P L³ / (48 E I)로 하중점과 같다.
    at_load = P * a * a * b * b / (3 * E * I * L)
    xs = [L * i / 40 for i in range(41)]
    curve = [_y(x, L, load.at, P, E, I) for x in xs]
    peak = max(abs(v) for v in curve)
    return {"supported": True, "source": SOURCE, "unit": {"length": "mm", "load": "N", "E": "MPa"},
            "inputs": {"L": L, "P": P, "E": E, "I_mm4": I, "load_at": load.at},
            "deflection_at_load_mm": at_load, "max_deflection_mm": peak, "x_mm": xs, "y_mm": curve,
            "label": "계산된 변위(해석해)"}


def _unsupported(beam: BeamSpec, E: float | None) -> str:
    if len(beam.supports) != 2 or {s.at for s in beam.supports} != {0.0, beam.length}:
        return "지원 범위는 양 끝 두 지지(핀·롤러)입니다"
    if any(s.kind == "fixed" for s in beam.supports):
        return "고정단은 이 계산기가 지원하지 않습니다"
    if len(beam.loads) != 1:
        return "하중이 하나일 때만 계산합니다"
    if beam.loads[0].magnitude is None:
        return "하중 크기가 정해지지 않았습니다(설명용 하중)"
    if E is None or isinstance(E, bool) or not E > 0:
        return "탄성계수 E(MPa)가 필요합니다"
    return ""


def _y(x: float, L: float, a: float, P: float, E: float, I: float) -> float:
    """하중점 a에서 위치 x의 처짐(아래 방향 +). 양 끝 단순 지지, 집중하중 P."""
    b = L - a
    if x <= a:
        return P * b * x * (L * L - b * b - x * x) / (6 * E * I * L)
    return P * a * (L - x) * (L * L - a * a - (L - x) ** 2) / (6 * E * I * L)

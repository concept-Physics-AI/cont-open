"""보 3D 장면 데이터: BeamSpec과 그 구조 version으로 계산된 처짐 결과에서 회전·선택할 수 있는 메시를 만든다.

- 입력은 이미지가 아니라 현재 명세와 계산 결과다. 계산을 다시 하지 않는다(카메라·확대 배율을 바꿔도 계산·구조 version은 그대로).
- 좌표계: x = 보 길이 방향(mm, 0~L), y = 위쪽(mm, 보 윗면이 +), z = 폭 방향(mm, 중심 0). 길이 단위 mm.
- 변위 `dy_mm`는 계산된 실제 값(아래로 처짐 = 음수 y)이다. 화면 확대 배율은 뷰어의 표시값이며 이 데이터에 섞지 않는다.
- 하중 표시는 하중점 변위만큼 함께 내려간다(강체 이동). 지지 표시는 움직이지 않는다.
- 표본 사이는 선형 보간한다(계산은 SAMPLES+1개 점). 메시는 렌더링용이며 CAD 형상이 아니다.
- 지지 표시: 핀 = 삼각형, 롤러 = 삼각형 + 원, 고정단 = 블록. 하중은 보 쪽을 가리키는 뿔 머리가 달린 화살표(아래 방향).
- 지원 계산이 없으면 변위를 만들지 않는다(0으로 채우지 않고 `deformed=False`).
"""
from __future__ import annotations

import math
from typing import Any

from .calc import SAMPLES
from .spec import BeamSpec

SCHEMA = 1
ARROW_LEN = 60.0


def _box(pos: list[float], idx: list[int], part: list[int], pid: int, x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> None:
    b = len(pos) // 3
    for x in (x0, x1):
        for y in (y0, y1):
            for z in (z0, z1):
                pos += [x, y, z]
    # 정점 번호: (x,y,z) = (i>>2 &1, i>>1 &1, i&1)
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    for a, c, d, e in faces:
        idx += [b + a, b + c, b + d, b + a, b + d, b + e]
        part += [pid, pid]


def _prism(pos: list[float], idx: list[int], part: list[int], pid: int, poly: list[tuple[float, float]], z0: float, z1: float) -> None:
    """x-y 평면의 볼록 다각형을 z0~z1로 늘린 각기둥(삼각형 지지·원통 근사에 쓴다)."""
    b, n = len(pos) // 3, len(poly)
    for z in (z0, z1):
        for x, y in poly:
            pos += [x, y, z]
    for i in range(n):
        j = (i + 1) % n
        idx += [b + i, b + j, b + n + j, b + i, b + n + j, b + n + i]
        part += [pid, pid]
    for i in range(1, n - 1):
        idx += [b, b + i, b + i + 1, b + n, b + n + i, b + n + i + 1]
        part += [pid, pid]


def _pyramid(pos: list[float], idx: list[int], part: list[int], pid: int, cx: float, y_base: float, y_apex: float, half: float) -> None:
    """사각뿔(하중 화살표 머리): 밑면 y_base, 꼭짓점 y_apex."""
    b = len(pos) // 3
    pos += [cx - half, y_base, -half, cx + half, y_base, -half, cx + half, y_base, half, cx - half, y_base, half, cx, y_apex, 0.0]
    for i in range(4):
        idx += [b + i, b + (i + 1) % 4, b + 4]
        part += [pid]
    idx += [b, b + 1, b + 2, b, b + 2, b + 3]
    part += [pid, pid]


def _interp(xs: list[float], ys: list[float], x: float) -> float:
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    lo, hi = 0, len(xs) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if xs[mid] <= x:
            lo = mid
        else:
            hi = mid
    t = (x - xs[lo]) / (xs[hi] - xs[lo])
    return ys[lo] + t * (ys[hi] - ys[lo])


def beam_scene(beam: BeamSpec, calc: dict[str, Any] | None) -> dict[str, Any]:
    """회전·선택 가능한 보 장면. calc는 이 보의 version으로 계산된 것이어야 변위가 붙는다."""
    L, w, d = beam.length, beam.width, beam.depth
    parts = [{"id": "beam.body", "kind": "solid", "label": beam.name or "보"}]
    pos: list[float] = []
    idx: list[int] = []
    face_part: list[int] = []
    # 보 몸체: 길이 방향 SAMPLES 구간을 정점을 공유하는 연속 표면(옆 4면 + 양 끝 마개)으로 만든다. 단면 정점 순서: 위-앞, 위-뒤, 아래-뒤, 아래-앞
    n = SAMPLES
    for i in range(n + 1):
        x = L * i / n
        pos += [x, d / 2, -w / 2, x, d / 2, w / 2, x, -d / 2, w / 2, x, -d / 2, -w / 2]
    for i in range(n):
        for j in range(4):
            a0, a1 = 4 * i + j, 4 * i + (j + 1) % 4
            b0, b1 = 4 * (i + 1) + j, 4 * (i + 1) + (j + 1) % 4
            idx += [a0, a1, b1, a0, b1, b0]
            face_part += [0, 0]
    for base, flip in ((0, False), (4 * n, True)):
        q = [base, base + 1, base + 2, base + 3]
        idx += ([q[0], q[2], q[1], q[0], q[3], q[2]] if flip else [q[0], q[1], q[2], q[0], q[2], q[3]])
        face_part += [0, 0]
    body_verts = len(pos) // 3
    for s in beam.supports:
        parts.append({"id": s.id, "kind": "support", "support_kind": s.kind, "label": f"지지 {s.id} ({s.kind})", "at_mm": s.at})
        pid, zh = len(parts) - 1, w / 2 + 4
        if s.kind == "pin":              # 핀 = 삼각형
            _prism(pos, idx, face_part, pid, [(s.at, -d / 2), (s.at - 10, -d / 2 - 18), (s.at + 10, -d / 2 - 18)], -zh, zh)
        elif s.kind == "roller":         # 롤러 = 삼각형 + 원(12각 기둥 근사)
            _prism(pos, idx, face_part, pid, [(s.at, -d / 2), (s.at - 9, -d / 2 - 12), (s.at + 9, -d / 2 - 12)], -zh, zh)
            cy = -d / 2 - 12 - 5
            _prism(pos, idx, face_part, pid, [(s.at + 5 * math.cos(2 * math.pi * k / 12), cy + 5 * math.sin(2 * math.pi * k / 12)) for k in range(12)], -zh, zh)
        else:                            # 고정단 = 넓은 블록
            _box(pos, idx, face_part, pid, s.at - 8, s.at + 8, -d / 2 - 18, -d / 2, -zh, zh)
    load_vert_range: dict[str, tuple[int, int]] = {}
    for ld in beam.loads:
        parts.append({"id": ld.id, "kind": "load", "label": f"하중 {ld.id}" + (f" {ld.magnitude:g} N" if ld.magnitude is not None else " (크기 없음, 설명용)"),
                      "at_mm": ld.at, "magnitude_N": ld.magnitude, "direction": "아래(-y)"})
        pid, first = len(parts) - 1, len(pos) // 3
        _box(pos, idx, face_part, pid, ld.at - 2.5, ld.at + 2.5, d / 2 + 16, d / 2 + ARROW_LEN, -2.5, 2.5)         # 화살표 축
        _pyramid(pos, idx, face_part, pid, ld.at, d / 2 + 16, d / 2, 9.0)                                        # 보 쪽을 가리키는 뿔 머리
        load_vert_range[ld.id] = (first, len(pos) // 3)
    nv = len(pos) // 3
    dy = [0.0] * nv
    deformed = bool(calc and calc.get("supported") and calc.get("structure_version") == beam.version)
    if deformed:
        xs, ys = calc["x_mm"], calc["y_mm"]
        for v in range(body_verts):                     # 보 몸체는 계산된 변위만큼 처진다
            dy[v] = -_interp(xs, ys, pos[3 * v])
        for ld in beam.loads:                           # 하중 표시는 하중점의 보 윗면 변위만큼 같이 내려가(강체 이동) 보 위에 얹혀 있게 한다. 지지는 움직이지 않는다
            first, last = load_vert_range[ld.id]
            shift = -_interp(xs, ys, ld.at)
            for v in range(first, last):
                dy[v] = shift
    scene = {
        "schema": SCHEMA, "kind": "beam_mesh", "cad": False,
        "structure_version": beam.version, "units": {"length": "mm"},
        "axes": {"x": "보 길이 방향", "y": "위(처짐은 아래 = 음수)", "z": "폭 방향"},
        "size_mm": {"length": L, "width": w, "depth": d},
        "parts": parts,
        "mesh": {"positions": [round(v, 4) for v in pos], "indices": idx, "face_part": face_part,
                 "dy_mm": [round(v, 9) for v in dy], "dy_applies_to_parts": ["beam.body", "load(강체 이동)"]},
        "deformed": deformed,
    }
    if deformed:
        scene["calc_ref"] = {"source": calc["source"], "inputs_fingerprint": calc["inputs_fingerprint"], "max_deflection_mm": calc["max_deflection_mm"],
                             "max_at_x_mm": calc["max_at_x_mm"], "inputs": calc["inputs"]}
        scene["curve"] = {"x_mm": calc["x_mm"], "y_mm": calc["y_mm"], "unit": "mm", "label": calc.get("label", "")}
    else:
        scene["reason"] = (calc or {}).get("reason") or ("계산 결과가 없거나 현재 구조 version과 다릅니다" if calc else "계산 결과가 없습니다")
    return scene

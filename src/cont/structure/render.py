"""구조 장면 렌더러: 구조 명세(컵·관·보)를 옆 단면 SVG로 그린다. 생성 모델(SDXL 등)을 쓰지 않는다.

- 요소마다 `data-region`(영역 ID)을 달아 같은 ID로 Physics·결과·편집이 가리킨다. 이름 등 사용자 지정 문자열은 모두 이스케이프한다.
- 표현의 종류를 구분한다: 구조(structure) / 설명용 표시(explanatory: 열 이동 화살표·유동 방향·크기 없는 변형 형상) / 계산 결과(computed: 지원 계산기 값).
  설명용 표시에는 수치가 없다. 계산 결과는 현재 구조 version과 같은 version으로 계산된 `calc`가 있을 때만 그린다(다르면 거절).
- 보기 설정(`View`)은 계산 원본과 분리한다: 변형 확대 배율은 View에만 있고 `calc`는 바꾸지 않는다. 그린 배율은 `provenance["view"]`와 그림 안 '변형 ×N 확대' 표시로 확인한다.
- 반환값 `Scene`은 svg, 출처 기록(provenance), 그린 영역 ID, 검사 결과를 담는다. 검사는 그린 좌표를 다시 재서 만든다.
"""
from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Any

from .calc import shape_curve
from .spec import BeamSpec, CupSpec, PipeSpec

NAVY, GREY, GREY_L, TEAL, TEAL_L, BG = "#2b3a55", "#8a93a0", "#c9ced6", "#2f8f8b", "#bfe3e0", "#ffffff"
W, H, PAD = 640, 360, 40
MAX_AUTO_SCALE = 4000.0


class RenderError(ValueError):
    pass


@dataclass(frozen=True)
class View:
    """보기 설정(구조·계산과 무관). deform_scale=None이면 자동(화면에서 보이는 크기가 되게)."""
    deform_scale: float | None = None

    def __post_init__(self) -> None:
        d = self.deform_scale
        if d is not None and (isinstance(d, bool) or not isinstance(d, (int, float)) or not 0 < d <= 1e6 or d != d):
            raise RenderError("변형 확대 배율은 0 초과 1,000,000 이하의 수여야 합니다")

    def to_dict(self) -> dict[str, Any]:
        return {"deform_scale": self.deform_scale}


@dataclass(frozen=True)
class Scene:
    svg: str
    provenance: dict[str, Any]
    regions: tuple[str, ...]
    checks: dict[str, Any]


def render_scene(spec: "CupSpec | PipeSpec | BeamSpec", calc: dict[str, Any] | None = None, explanatory: bool = True,
                 view: View | None = None) -> Scene:
    view = view or View()
    computed = bool(calc and calc.get("supported"))
    if calc is not None and calc.get("structure_version") != spec.version:
        raise RenderError("계산 결과가 현재 구조 버전에서 계산된 것이 아닙니다(다른 구조 또는 이전 버전의 결과는 붙일 수 없습니다)")
    if calc is not None and not isinstance(spec, BeamSpec):
        raise RenderError("계산 결과는 보에만 붙일 수 있습니다")
    if isinstance(spec, CupSpec):
        body, regions, checks = _cup(spec, explanatory)
        used = {}
    elif isinstance(spec, PipeSpec):
        body, regions, checks = _pipe(spec, explanatory)
        used = {}
    elif isinstance(spec, BeamSpec):
        body, regions, checks, used = _beam(spec, calc, explanatory, view)
    else:
        raise RenderError(f"그릴 수 없는 구조: {type(spec).__name__}")
    prov = {"renderer": "cont.structure.render@2", "representation": "structure", "generator": "none",
            "kind": spec.kind, "structure_version": spec.version, "dimension_status": spec.dimension_status,
            "explanatory_marks": bool(explanatory), "computed": computed,
            "calc_source": calc.get("source") if computed else None,
            "calc_fingerprint": calc.get("inputs_fingerprint") if computed else None,
            "view": {**view.to_dict(), **used},
            "note": "구조는 명세에서 그렸다. 설명용 표시에는 수치가 없다." + (" 계산된 변위는 지원 계산기 값이고 화면에는 확대해 그렸다." if computed else "")}
    label = html.escape(f"{spec.name} 단면" + (" (설명용 표시 포함)" if explanatory else "") + (" (계산된 변위 포함)" if computed else ""), quote=True)
    svg = (f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{label}" xmlns="http://www.w3.org/2000/svg">'
           f'<rect width="{W}" height="{H}" fill="{BG}"/>{_defs()}{body}</svg>')
    return Scene(svg, prov, tuple(regions), checks)


def _defs() -> str:
    return ('<defs><marker id="ar" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M0 0L10 5L0 10z" fill="{TEAL}"/></marker></defs>')


def _cup(c: CupSpec, expl: bool) -> tuple[str, list[str], dict[str, Any]]:
    s = min((W - 2 * PAD - 160) / c.outer_d, (H - 2 * PAD) / c.height)
    cx, bottom = W / 2, H - PAD
    ow, oh, wl, bs = c.outer_d * s, c.height * s, c.wall * s, c.base * s
    x0 = cx - ow / 2
    inner_h = oh - bs
    wh = inner_h * c.fill
    parts = [
        f'<rect data-region="cup.water" x="{x0 + wl:.1f}" y="{bottom - bs - wh:.1f}" width="{ow - 2 * wl:.1f}" height="{wh:.1f}" fill="{TEAL_L}"/>',
        f'<rect data-region="cup.wall" x="{x0:.1f}" y="{bottom - oh:.1f}" width="{wl:.1f}" height="{oh:.1f}" fill="{NAVY}"/>',
        f'<rect data-region="cup.wall" x="{x0 + ow - wl:.1f}" y="{bottom - oh:.1f}" width="{wl:.1f}" height="{oh:.1f}" fill="{NAVY}"/>',
        f'<rect data-region="cup.base" x="{x0:.1f}" y="{bottom - bs:.1f}" width="{ow:.1f}" height="{bs:.1f}" fill="{NAVY}"/>',
        f'<rect data-region="ambient.air" x="{PAD / 2:.0f}" y="{PAD / 2:.0f}" width="{W - PAD:.0f}" height="{H - PAD:.0f}" fill="none" stroke="{GREY_L}" stroke-dasharray="4 4"/>',
    ]
    if expl:   # 물 → 벽 → 바깥 공기 설명용 열 이동 화살표 (수치 없음)
        y = bottom - bs - wh / 2
        parts.append(f'<g data-explanatory="heat_path" stroke="{TEAL}" stroke-width="2.5" fill="none" marker-end="url(#ar)">'
                     f'<path d="M{cx:.1f} {y:.1f} L{x0 + ow + 70:.1f} {y:.1f}"/>'
                     f'<path d="M{cx:.1f} {y - wh / 4:.1f} L{x0 - 70:.1f} {y - wh / 4:.1f}"/></g>')
    inside = x0 - 70 >= 0 and x0 + ow + 70 <= W and bottom - oh >= 0
    return "".join(parts), [r.id for r in c.regions()], {"water_inside_cup": c.fill <= 1, "within_canvas": bool(inside)}


def _pipe(p: PipeSpec, expl: bool) -> tuple[str, list[str], dict[str, Any]]:
    # 가로·세로 모두 화면 안에 들어오게 배율을 정한다(짧은 관·굵은 관도 잘리지 않는다)
    s = min((W - 2 * PAD) / p.length, (H - 2 * PAD) / (2 * (p.radius + p.wall)))
    x_off = (W - p.length * s) / 2
    cy = H / 2
    n = 80
    xs = [p.length * i / n for i in range(n + 1)]
    inner_t = [(x_off + x * s, cy - p.inner_radius_at(x) * s) for x in xs]
    inner_b = [(x_off + x * s, cy + p.inner_radius_at(x) * s) for x in xs]
    outer_t = [(px, py - p.wall * s) for px, py in inner_t]
    outer_b = [(px, py + p.wall * s) for px, py in inner_b]
    pts = lambda a: " ".join(f"{x:.1f},{y:.1f}" for x, y in a)
    parts = [f'<polygon data-region="pipe.fluid" points="{pts(inner_t + inner_b[::-1])}" fill="{TEAL_L}"/>',
             f'<polygon data-region="pipe.wall" points="{pts(outer_t + inner_t[::-1])}" fill="{NAVY}"/>',
             f'<polygon data-region="pipe.wall" points="{pts(inner_b + outer_b[::-1])}" fill="{NAVY}"/>']
    marks: list[tuple[float, float, float]] = []                  # (시작 x, 끝 x, 높이 dy) mm
    if expl:   # 유동 방향 화살표: 구간 전체에서 안쪽 반지름의 절반 안, 관 길이 안에서만 그린다
        half = min(12.0, p.length * 0.04)
        arrows = []
        for fx in (0.08, 0.5, 0.92):
            x = p.length * fx
            xa, xb = max(0.0, x - half), min(p.length, x + half)
            rmin = min(p.inner_radius_at(xa + (xb - xa) * k / 8) for k in range(9))
            for dy in (-rmin * 0.5, rmin * 0.5):
                arrows.append(f'<path d="M{x_off + xa * s:.1f} {cy + dy * s:.1f} L{x_off + xb * s:.1f} {cy + dy * s:.1f}"/>')
                marks.append((xa, xb, dy))
        parts.append(f'<g data-explanatory="flow_direction" stroke="{TEAL}" stroke-width="2.5" fill="none" marker-end="url(#ar)">{"".join(arrows)}</g>')
    # 그린 좌표로 다시 잰다: 유체 다각형의 모든 점과 화살표의 모든 표본점이 그 위치의 안쪽 반지름 안, 그림 전체가 화면 안
    fluid_ok = all(abs(y - cy) <= p.inner_radius_at(min(max((px - x_off) / s, 0.0), p.length)) * s + 1e-6 for px, y in inner_t + inner_b)
    arrows_ok = all(0 <= xa and xb <= p.length and all(abs(dy) <= p.inner_radius_at(xa + (xb - xa) * k / 8) + 1e-9 for k in range(9)) for xa, xb, dy in marks)
    canvas_ok = all(0 <= x <= W and 0 <= y <= H for x, y in outer_t + outer_b)
    return "".join(parts), [r.id for r in p.regions()], {"fluid_inside_wall": bool(fluid_ok and arrows_ok), "arrows_inside_wall": bool(arrows_ok),
                                                        "within_canvas": bool(canvas_ok), "has_throat": p.throat_radius < p.radius}


def _beam(b: BeamSpec, calc: dict[str, Any] | None, expl: bool, view: View) -> tuple[str, list[str], dict[str, Any], dict[str, Any]]:
    s = (W - 2 * PAD) / b.length
    cy = H / 2 - 20
    th = max(b.depth * s, 12.0)
    x0 = PAD
    parts = [f'<rect data-region="beam.body" x="{x0}" y="{cy - th / 2:.1f}" width="{b.length * s:.1f}" height="{th:.1f}" fill="{GREY_L}" stroke="{GREY}" stroke-dasharray="5 4"/>']
    used: dict[str, Any] = {}
    mode = "none"
    xs_ys: tuple[list[float], list[float]] | None = None
    if calc and calc.get("supported"):          # 계산된 변위: 계산 원본은 바꾸지 않고, 화면용 확대 배율은 View에서 정한다
        xs_ys, mode = (calc["x_mm"], calc["y_mm"]), "computed"
        peak = max(abs(v) for v in calc["y_mm"]) or 1e-12
        auto = min(40.0 / peak, MAX_AUTO_SCALE)
    elif expl:                                  # 설명용: 하중 위치·지지 조건에 맞춘 크기 없는 형상. 지원 조건이 아니면 그리지 않는다
        sc = shape_curve(b)
        if sc is not None:
            xs_ys, mode = sc, "explanatory"
            auto = 40.0
    if xs_ys is not None:
        k = view.deform_scale if view.deform_scale is not None else auto
        px = [x0 + x * s for x in xs_ys[0]]
        py = [cy + y * k for y in xs_ys[1]]
        attr = "data-computed" if mode == "computed" else "data-explanatory"
        parts.append(f'<polyline {attr}="deflection" points="{" ".join(f"{a:.1f},{c:.1f}" for a, c in zip(px, py))}" fill="none" stroke="{NAVY}" stroke-width="{th:.1f}" opacity="0.88"/>')
        label = f"변형 ×{k:.0f} 확대" + ("" if mode == "computed" else " (설명용, 크기 없음)")
        parts.append(f'<text data-view="deform_scale" x="{W - PAD}" y="{H - 14}" text-anchor="end" font-size="13" fill="{GREY}">{html.escape(label)}</text>')
        used = {"deform_scale_used": k, "deform_scale_auto": view.deform_scale is None}
    for sp in b.supports:
        x = x0 + sp.at * s
        yb = cy + th / 2 + 2
        parts.append(f'<g data-support="{html.escape(sp.id, quote=True)}"><path d="M{x:.1f} {yb:.1f} l-14 22 h28 z" fill="{GREY}"/>'
                     + (f'<circle cx="{x:.1f}" cy="{yb + 28:.1f}" r="5" fill="{GREY}"/>' if sp.kind == "roller" else "")
                     + (f'<rect x="{x - 4:.1f}" y="{cy - th:.1f}" width="8" height="{th * 2:.1f}" fill="{GREY}"/>' if sp.kind == "fixed" else "") + '</g>')
    for ld in b.loads:
        x = x0 + ld.at * s
        parts.append(f'<g data-load="{html.escape(ld.id, quote=True)}" stroke="{TEAL}" stroke-width="3" fill="none" marker-end="url(#ar)"><path d="M{x:.1f} {cy - th / 2 - 70:.1f} L{x:.1f} {cy - th / 2 - 6:.1f}"/></g>')
    src = dict(getattr(b, "input_sources", {}) or {})                  # 사용자가 말한 조건만 도해에 적는다(말하지 않은 값은 적지 않는다)
    if src.get("length") == "user_stated":
        ly = H - 44
        parts.append(f'<g data-dimension="length" stroke="{GREY}" stroke-width="1.5" fill="none"><path d="M{x0:.1f} {ly} H{x0 + b.length * s:.1f} M{x0:.1f} {ly - 6} V{ly + 6} M{x0 + b.length * s:.1f} {ly - 6} V{ly + 6}"/></g>'
                     f'<text data-dimension-label="length" x="{x0 + b.length * s / 2:.1f}" y="{ly - 8}" text-anchor="middle" font-size="14" fill="{GREY}">L = {b.length:g} mm</text>')
    for ld in b.loads:
        if src.get("load_n") == "user_stated" and ld.magnitude is not None:
            lx = x0 + ld.at * s
            if src.get("load_at") == "user_stated":                       # 위치를 말한 경우만 말한 위치로 표기
                where = " (중앙, 0.5L)" if abs(ld.at - b.length / 2) < 1e-6 else f" (위치 {ld.at:g} mm)"
            else:                                                         # 말하지 않은 위치는 기본 가정이라고 밝힌다(중앙이어도 '중앙'으로 적지 않는다)
                where = " (위치: 기본 가정)"
            parts.append(f'<text data-load-label="{html.escape(ld.id, quote=True)}" x="{lx + 10:.1f}" y="{cy - th / 2 - 74:.1f}" font-size="14" fill="{TEAL}">F = {ld.magnitude:g} N{html.escape(where)}</text>')
    return "".join(parts), [r.id for r in b.regions()], {"supports": len(b.supports), "loads": len(b.loads), "deflection": mode if mode != "none" else "not_drawn"}, used

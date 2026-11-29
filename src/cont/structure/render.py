"""구조 장면 렌더러: 구조 명세(컵·관·보)를 옆 단면 SVG로 그린다. 생성 모델을 쓰지 않는다.

- 요소마다 `data-region`(영역 ID)을 달아 같은 ID로 Physics·결과·편집이 가리킨다.
- 표현의 종류를 구분한다: 구조(structure) / 설명용 표시(explanatory: 열 이동 화살표·유동 방향·과장 처짐) / 계산 결과(computed: 지원 계산기 값).
  설명용 표시에는 숫자를 넣지 않고 '설명용'이라고 aria·메타에 적는다. 계산 결과는 `calc` 딕셔너리가 있을 때만 그리고 출처를 적는다.
- 반환값 `Scene`은 svg, 출처 기록(provenance), 그린 영역 ID 목록, 검사 결과를 담는다.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .spec import BeamSpec, CupSpec, PipeSpec

NAVY, GREY, GREY_L, TEAL, TEAL_L, BG = "#2b3a55", "#8a93a0", "#c9ced6", "#2f8f8b", "#bfe3e0", "#ffffff"
W, H, PAD = 640, 360, 40


class RenderError(ValueError):
    pass


@dataclass(frozen=True)
class Scene:
    svg: str
    provenance: dict[str, Any]
    regions: tuple[str, ...]
    checks: dict[str, Any]


def render_scene(spec: "CupSpec | PipeSpec | BeamSpec", calc: dict[str, Any] | None = None, explanatory: bool = True) -> Scene:
    if isinstance(spec, CupSpec):
        body, regions, checks = _cup(spec, explanatory)
    elif isinstance(spec, PipeSpec):
        body, regions, checks = _pipe(spec, explanatory)
    elif isinstance(spec, BeamSpec):
        body, regions, checks = _beam(spec, calc, explanatory)
    else:
        raise RenderError(f"그릴 수 없는 구조: {type(spec).__name__}")
    computed = bool(calc and calc.get("supported"))
    prov = {"renderer": "cont.structure.render@1", "representation": "structure", "generator": "none",
            "kind": spec.kind, "structure_version": spec.version, "dimension_status": spec.dimension_status,
            "explanatory_marks": bool(explanatory), "computed": computed,
            "calc_source": calc.get("source") if computed else None,
            "note": "구조는 명세에서 그렸다. 설명용 표시에는 수치가 없다." + (" 계산된 변위는 지원 계산기 값이다." if computed else "")}
    label = f"{spec.name} 단면" + (" (설명용 표시 포함)" if explanatory else "") + (" (계산된 변위 포함)" if computed else "")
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
    return "".join(parts), [r.id for r in c.regions()], {"water_inside_cup": c.fill <= 1}


def _pipe(p: PipeSpec, expl: bool) -> tuple[str, list[str], dict[str, Any]]:
    s = (W - 2 * PAD) / p.length
    cy = H / 2
    n = 60
    xs = [p.length * i / n for i in range(n + 1)]
    inner_t = [(PAD + x * s, cy - p.inner_radius_at(x) * s) for x in xs]
    inner_b = [(PAD + x * s, cy + p.inner_radius_at(x) * s) for x in xs]
    outer_t = [(px, py - p.wall * s) for px, py in inner_t]
    outer_b = [(px, py + p.wall * s) for px, py in inner_b]
    pts = lambda a: " ".join(f"{x:.1f},{y:.1f}" for x, y in a)
    fluid = pts(inner_t + inner_b[::-1])
    wall_t = pts(outer_t + inner_t[::-1])
    wall_b = pts(inner_b + outer_b[::-1])
    marks: list[tuple[float, float]] = []
    parts = [f'<polygon data-region="pipe.fluid" points="{fluid}" fill="{TEAL_L}"/>',
             f'<polygon data-region="pipe.wall" points="{wall_t}" fill="{NAVY}"/>',
             f'<polygon data-region="pipe.wall" points="{wall_b}" fill="{NAVY}"/>']
    if expl:   # 유동 방향 화살표: 관 안쪽 반지름 안에서만 그린다
        arrows = []
        for fx in (0.08, 0.5, 0.92):
            x = p.length * fx
            r = p.inner_radius_at(x) * 0.5
            for dy in (-r, r):
                arrows.append(f'<path d="M{PAD + (x - 12) * s:.1f} {cy + dy * s:.1f} L{PAD + (x + 12) * s:.1f} {cy + dy * s:.1f}"/>')
                marks.append((x - 12, dy)); marks.append((x + 12, dy))
        parts.append(f'<g data-explanatory="flow_direction" stroke="{TEAL}" stroke-width="2.5" fill="none" marker-end="url(#ar)">{"".join(arrows)}</g>')
    # 유체가 관 벽 밖으로 나가지 않는다는 검사: 모든 표본에서 유체 반지름 ≤ 안쪽 반지름
    # 유체 다각형의 모든 점과 유동 화살표의 끝점이 그 위치의 안쪽 반지름 안에 있는지 다시 잰다(그린 좌표 기준).
    fluid_pts = inner_t + inner_b
    inside = all(abs(y - cy) <= p.inner_radius_at(min(max((px - PAD) / s, 0.0), p.length)) * s + 1e-6 for px, y in fluid_pts)
    inside = inside and all(abs(dy) <= p.inner_radius_at(min(max(mx, 0.0), p.length)) for mx, dy in marks)
    return "".join(parts), [r.id for r in p.regions()], {"fluid_inside_wall": bool(inside), "has_throat": p.throat_radius < p.radius}


def _beam(b: BeamSpec, calc: dict[str, Any] | None, expl: bool) -> tuple[str, list[str], dict[str, Any]]:
    s = (W - 2 * PAD) / b.length
    cy = H / 2 - 20
    th = max(b.depth * s, 12.0)
    x0 = PAD
    parts = [f'<rect data-region="beam.body" x="{x0}" y="{cy - th / 2:.1f}" width="{b.length * s:.1f}" height="{th:.1f}" fill="{GREY_L}" stroke="{GREY}" stroke-dasharray="5 4"/>']
    if calc and calc.get("supported"):          # 계산된 변위: 값이 있을 때만, 화면용 배율로 그리고 배율을 기록한다
        peak = max(calc["max_deflection_mm"], 1e-12)
        k = min(40.0 / peak, 4000.0)
        pts = " ".join(f"{x0 + x * s:.1f},{cy + y * k:.1f}" for x, y in zip(calc["x_mm"], calc["y_mm"]))
        parts.append(f'<polyline data-computed="deflection" points="{pts}" fill="none" stroke="{NAVY}" stroke-width="{th:.1f}" stroke-linecap="butt" opacity="0.9"/>')
        calc.setdefault("display_scale", k)
    elif expl:                                      # 설명용 처짐: 과장한 포물선, 수치 없음
        a = min(b.loads[0].at, b.length - b.loads[0].at) / b.length
        pts = " ".join(f"{x0 + b.length * s * t / 40:.1f},{cy + 26 * 4 * (t / 40) * (1 - t / 40):.1f}" for t in range(41))
        parts.append(f'<polyline data-explanatory="deflection" points="{pts}" fill="none" stroke="{NAVY}" stroke-width="{th:.1f}" opacity="0.85"/>')
    for sp in b.supports:
        x = x0 + sp.at * s
        yb = cy + th / 2 + 2
        parts.append(f'<g data-support="{sp.id}"><path d="M{x:.1f} {yb:.1f} l-14 22 h28 z" fill="{GREY}"/>'
                     + (f'<circle cx="{x:.1f}" cy="{yb + 28:.1f}" r="5" fill="{GREY}"/>' if sp.kind == "roller" else "")
                     + (f'<rect x="{x - 4:.1f}" y="{cy - th:.1f}" width="8" height="{th * 2:.1f}" fill="{GREY}"/>' if sp.kind == "fixed" else "") + '</g>')
    for ld in b.loads:
        x = x0 + ld.at * s
        parts.append(f'<g data-load="{ld.id}" stroke="{TEAL}" stroke-width="3" fill="none" marker-end="url(#ar)"><path d="M{x:.1f} {cy - th / 2 - 70:.1f} L{x:.1f} {cy - th / 2 - 6:.1f}"/></g>')
    return "".join(parts), [r.id for r in b.regions()], {"supports": len(b.supports), "loads": len(b.loads), "deflection": "computed" if calc and calc.get("supported") else ("explanatory" if expl else "none")}

"""치수 기반 CAD 최소 경로: CAD 솔리드 → 표시 메시 → STEP 이 같은 형상을 가리키도록 한 곳에서 관리한다.

구분(서로 다른 것으로 취급한다):
  · CAD 솔리드  — OCP(OpenCascade)가 만든 편집 가능한 형상. 형상 이력(`history`)과 치수가 정본이다.
  · 표시 메시   — 위 솔리드를 삼각분할해 화면에 그린 것(`tessellate`). 렌더링용이며 계산 격자가 아니다.
  · 해석 격자   — FEM 경로가 STEP을 읽어 따로 만든다(여기서는 만들지 않는다).
세 가지 모두 `version`(종류+치수+구멍 해시)으로 원본 형상에 연결한다.

좌표·단위(여기서만 정의한다): 길이 단위는 mm이다.
  · CAD 판: x=판 길이, y=판 폭, z=두께(돌출 방향). 구멍 중심은 (x, y).
  · CAD 보: x=단면 폭, y=단면 높이, z=길이(돌출 방향).
  · 화면(뷰어): X=길이 방향, Y=위(두께·높이), Z=폭 방향. 변환은 `to_view`만 쓴다.
지원 연산은 의도적으로 작게 고정한다: 직사각형 스케치→돌출, 판의 관통 구멍(최대 `MAX_HOLES`개, 이력 목록),
막힌 원형 포켓(바닥 평면), 단차(윗면 한쪽 끝을 전폭으로 깎음), 모따기·필렛(지정 모서리), 치수 수정(이력 전체 재생),
유효성·부피 검사, STEP 내보내기·재열기 대조. 형상 커널은 기존 `cont.shape.cad_ocp`(OCP).
재생 순서(제품의 지원 규칙): 관통 구멍 → 포켓 → 단차 → 모따기 → 필렛. 사용자가 말한 순서는 history에 그대로 남긴다.
가장자리 여유 1 mm 등의 제약은 제품의 지원 규칙이며 제조 가능성이나 구조 안전이 검증된 최소 치수가 아니다.
연산이 실패하면 CadError(연산·원인)를 내고 호출자는 마지막 유효 형상을 그대로 둔다(부분 생성물로 덮어쓰지 않는다).
"""
from __future__ import annotations

import os

import hashlib
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cont.shape import cad_ocp

MAX_HOLES = 8
TOL = 1e-6


class CadError(ValueError):
    pass


ENGINES = ("ocp", "gmsh")


def engine() -> str:
    """CAD 실행 구현. 설정(환경 변수 CONT_PHYS3D_CAD_ENGINE 또는 --cad-engine)으로만 정하며 조용히 바꾸지 않는다. 기본은 ocp."""
    e = os.environ.get("CONT_PHYS3D_CAD_ENGINE", "ocp").strip().lower()
    if e not in ENGINES:
        raise CadError(f"CAD 엔진 설정이 올바르지 않습니다: {e!r} (허용: {', '.join(ENGINES)})")
    return e


def engine_status(name: str | None = None) -> dict[str, Any]:
    """엔진 상태(설치되지 않음/설치됐으나 실행 실패/보안 정책 차단/실행 가능). 선택하지 않은 엔진은 불러오지 않는다."""
    name = name or engine()
    if name == "gmsh":
        from cont.view.phys3d import cadgmsh
        return {"engine": "gmsh", **cadgmsh.status()}
    if os.environ.get("CONT_PHYS3D_NO_OCP") == "1":
        return {"engine": "ocp", "state": "blocked", "label": "사용 안 함(시험용 차단 설정)"}
    try:
        import OCP  # noqa: F401
    except ModuleNotFoundError as e:
        return {"engine": "ocp", "state": "not_installed", "label": "설치되지 않음", "detail": str(e)[:200]}
    except ImportError as e:
        m = str(e)
        if "정책" in m or "policy" in m.lower() or "blocked" in m.lower():
            return {"engine": "ocp", "state": "blocked", "label": "보안 정책 차단", "detail": m[:200]}
        return {"engine": "ocp", "state": "failed", "label": "설치됐으나 실행 실패", "detail": m[:200]}
    return {"engine": "ocp", "state": "ready", "label": "실행 가능"}


def engine_info() -> dict[str, Any]:
    e = engine()
    if e == "gmsh":
        from cont.view.phys3d import cadgmsh
        return {"name": "gmsh", "version": cadgmsh.version() if cadgmsh.available() else None, "kernel": "Gmsh(OpenCASCADE 커널 내장)"}
    return {"name": "ocp", "version": None, "kernel": "OCP(OpenCascade)"}


def available() -> bool:
    """선택한 엔진을 이 프로세스에서 쓸 수 있는가. 선택하지 않은 엔진은 불러오지 않는다."""
    if engine() == "gmsh":
        from cont.view.phys3d import cadgmsh
        return cadgmsh.available()
    if os.environ.get("CONT_PHYS3D_NO_OCP") == "1":
        return False
    return cad_ocp.available()


def to_view(kind: str, p: tuple[float, float, float]) -> tuple[float, float, float]:
    """CAD 좌표 → 화면 좌표(길이 단위 mm 그대로). 판: (x,y,z)→(X=x, Y=z, Z=y). 보: (x,y,z)→(X=z, Y=y, Z=x)."""
    return (p[0], p[2], p[1]) if kind == "plate" else (p[2], p[1], p[0])


@dataclass
class CadModel:
    kind: str                                              # beam | plate
    dims: dict[str, float]                                 # mm
    holes: list[dict[str, float]] = field(default_factory=list)   # [{"d","x","y"}] 판 모서리 기준 중심(mm)
    history: list[dict[str, Any]] = field(default_factory=list)
    shape: Any = None
    features: list[dict[str, Any]] = field(default_factory=list)   # pocket/step/chamfer/fillet 사양(사용자 순서)
    derived: dict[str, Any] = field(default_factory=dict)          # 재생 중 계산된 값(모서리 길이 등, 버전 해시에는 넣지 않는다)

    @property
    def version(self) -> str:
        return hashlib.sha256(json.dumps([self.kind, self.dims, self.holes, self.features], sort_keys=True).encode()).hexdigest()[:12]

    @property
    def expected_volume(self) -> float:
        """치수로 계산한 부피. 모따기·필렛은 직선 모서리 제거량 추정(`derived['edge_removed_mm3']`)을 뺀다(근사 검사)."""
        d = self.dims
        if self.kind == "beam":
            return d["length"] * d["width"] * d["depth"]
        t = d["thickness"]
        v = (d["lx"] * d["ly"] - sum(math.pi / 4 * h["d"] ** 2 for h in self.holes)) * t
        for f in self.features:
            if f["op"] == "pocket":
                v -= math.pi / 4 * f["d"] ** 2 * f["depth"]
            elif f["op"] == "step":
                v -= f["width"] * d["ly"] * f["height"]
        return v - self.derived.get("edge_removed_mm3", 0.0)


def _box(x: float, y: float, z: float):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Pnt, gp_Vec
    poly = BRepBuilderAPI_MakePolygon()                       # 직사각형 스케치(x×y, z=0 평면)
    for px, py in ((0, 0), (x, 0), (x, y), (0, y)):
        poly.Add(gp_Pnt(px, py, 0))
    poly.Close()
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(poly.Wire()).Face(), gp_Vec(0, 0, z)).Shape()   # 돌출


def _positive(name: str, v: float, lo: float, hi: float) -> float:
    if not (isinstance(v, (int, float)) and math.isfinite(v) and lo <= v <= hi):
        raise CadError(f"{name}={v!r}: {lo:g}~{hi:g} mm 범위의 유한한 수여야 합니다")
    return float(v)


def check_holes(dims: dict[str, float], holes: list[dict[str, float]]) -> None:
    """모든 구멍이 판 안쪽 1 mm 이상이고 서로 겹치지 않는지 검사한다(이력을 재생할 때마다 다시 부른다)."""
    if len(holes) > MAX_HOLES:
        raise CadError(f"구멍은 최대 {MAX_HOLES}개까지 지원합니다")
    lx, ly = dims["lx"], dims["ly"]
    for i, h in enumerate(holes, 1):
        d = _positive(f"구멍 {i} 지름", h["d"], 1, min(lx, ly))
        if not (d / 2 + 1 <= h["x"] <= lx - d / 2 - 1 and d / 2 + 1 <= h["y"] <= ly - d / 2 - 1):
            raise CadError(f"구멍 {i}(지름 {d:g} mm, 중심 {h['x']:g}, {h['y']:g})이 판({lx:g}×{ly:g} mm) 가장자리에서 1 mm 이상 안쪽에 있어야 합니다")
    for i in range(len(holes)):
        for j in range(i + 1, len(holes)):
            a, b = holes[i], holes[j]
            if math.hypot(a["x"] - b["x"], a["y"] - b["y"]) < (a["d"] + b["d"]) / 2 + 1:
                raise CadError(f"구멍 {i + 1}과 {j + 1}이 겹치거나 1 mm 이내로 붙습니다")


def _cut_holes(shape, t: float, holes: list[dict[str, float]]):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    for h in holes:
        cyl = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(h["x"], h["y"], -1), gp_Dir(0, 0, 1)), h["d"] / 2, t + 2).Shape()
        shape = BRepAlgoAPI_Cut(shape, cyl).Shape()
    return shape


EDGE_REFS = ([f"vert.x{a}y{b}" for a in (0, 1) for b in (0, 1)] + [f"{z}.{s}" for z in ("top", "bottom") for s in ("x0", "x1", "y0", "y1")])


def _edge_line(dims: dict[str, float], ref: str) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """모서리 참조 → (고정 좌표 점, 방향). 판 좌표: x=길이, y=폭, z=두께."""
    lx, ly, t = dims["lx"], dims["ly"], dims["thickness"]
    if ref.startswith("vert."):
        return (lx if ref[6] == "1" else 0.0, ly if ref[8] == "1" else 0.0, 0.0), (0, 0, 1)
    zname, side = ref.split(".")
    z = t if zname == "top" else 0.0
    if side in ("x0", "x1"):
        return (lx if side == "x1" else 0.0, 0.0, z), (0, 1, 0)
    return (0.0, ly if side == "y1" else 0.0, z), (1, 0, 0)


def _find_edge(shape, dims: dict[str, float], ref: str):
    """참조한 직선 모서리를 현재 솔리드에서 찾는다. 0개 또는 여러 개면 확정할 수 없다고 거절한다(면·모서리 번호는 쓰지 않는다)."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Line
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    if ref not in EDGE_REFS:
        raise CadError(f"모서리 참조 '{ref}'를 알 수 없습니다")
    (px, py, pz), d = _edge_line(dims, ref)
    found = []
    ex = TopExp_Explorer(shape, TopAbs_EDGE)
    while ex.More():
        e = TopoDS.Edge_s(ex.Current()) if hasattr(TopoDS, "Edge_s") else TopoDS.Edge(ex.Current())
        ex.Next()
        c = BRepAdaptor_Curve(e)
        if c.GetType() != GeomAbs_Line:
            continue
        a, b = c.Value(c.FirstParameter()), c.Value(c.LastParameter())
        ok = all(abs((q.X() - px) * (1 - d[0]) ) < 1e-6 and abs((q.Y() - py) * (1 - d[1])) < 1e-6 and abs((q.Z() - pz) * (1 - d[2])) < 1e-6 for q in (a, b))
        if ok and not any(e.IsSame(f) for f, _ in found):
            found.append((e, a.Distance(b)))
    if len(found) != 1:
        raise CadError(f"모서리 '{ref}'를 {'찾지 못했습니다' if not found else '하나로 확정할 수 없습니다'}. 형상이 바뀌어 사라졌을 수 있으니 대상을 다시 선택해 주세요")
    return found[0]


def _apply_edges(shape, dims: dict[str, float], f: dict[str, Any], derived: dict[str, Any]):
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
    op, size = f["op"], float(f["r"] if f["op"] == "fillet" else f["d"])
    if not (isinstance(size, float) and 0.1 <= size <= 0.4 * min(dims["lx"], dims["ly"], dims["thickness"] * 5)):
        raise CadError(f"{'필렛 반지름' if op == 'fillet' else '모따기 거리'} {size!r} mm는 지원 범위(0.1 mm 이상, 판 크기의 40% 이하)를 벗어납니다")
    mk = BRepFilletAPI_MakeFillet(shape) if op == "fillet" else BRepFilletAPI_MakeChamfer(shape)
    total = 0.0
    for ref in f["edges"]:
        edge, length = _find_edge(shape, dims, ref)
        if op == "fillet":
            mk.Add(size, edge)
            total += (1 - math.pi / 4) * size ** 2 * length
        else:
            mk.Add(size, edge)             # 양쪽 면에 같은 거리(대칭 모따기)
            total += size ** 2 / 2 * length
    try:
        mk.Build()
    except Exception as e:                                   # OCC 예외를 이유가 있는 오류로 바꾼다
        raise CadError(f"{'필렛' if op == 'fillet' else '모따기'} 실패(모서리 {', '.join(f['edges'])}, 크기 {size:g} mm): {type(e).__name__}") from e
    if not mk.IsDone():
        raise CadError(f"{'필렛' if op == 'fillet' else '모따기'} 실패(모서리 {', '.join(f['edges'])}, 크기 {size:g} mm): 연산이 완료되지 않았습니다. 크기를 줄이거나 모서리를 바꿔 보세요")
    out = mk.Shape()
    from OCP.BRepCheck import BRepCheck_Analyzer
    if not BRepCheck_Analyzer(out).IsValid():
        raise CadError(f"{'필렛' if op == 'fillet' else '모따기'} 결과가 유효한 솔리드가 아닙니다(크기 {size:g} mm). 이전 형상을 유지합니다")
    derived["edge_removed_mm3"] = derived.get("edge_removed_mm3", 0.0) + total
    return out


def _check_features(dims: dict[str, float], holes: list[dict[str, float]], features: list[dict[str, Any]]) -> None:
    lx, ly, t = dims["lx"], dims["ly"], dims["thickness"]
    circles = list(holes)
    step = None
    for i, f in enumerate(features, 1):
        op = f.get("op")
        if op == "pocket":
            if not (0 < f["depth"] < t):
                raise CadError(f"포켓 {i}: 깊이 {f['depth']:g} mm는 0보다 크고 판 두께({t:g} mm)보다 작아야 합니다(관통은 '관통 구멍'으로 구분)")
            if f.get("bottom", "flat") != "flat":
                raise CadError("포켓 바닥은 평면(flat)만 지원합니다")
            circles.append({"d": f["d"], "x": f["x"], "y": f["y"]})
        elif op == "step":
            if f.get("side") not in ("x0", "x1") or f.get("face", "top") != "top":
                raise CadError("단차는 윗면(top)의 x0/x1 쪽 끝만 지원합니다")
            if not (0 < f["height"] < t) or not (0 < f["width"] < lx * 0.8):
                raise CadError(f"단차 높이 {f['height']:g} mm(0~{t:g} 미만)·폭 {f['width']:g} mm(판 길이의 80% 미만)가 지원 범위를 벗어납니다")
            if step:
                raise CadError("단차는 한 개만 지원합니다")
            step = f
        elif op in ("fillet", "chamfer"):
            if not f.get("edges") or any(e not in EDGE_REFS for e in f["edges"]):
                raise CadError(f"{op}: 대상 모서리가 비었거나 알 수 없습니다(허용: {', '.join(EDGE_REFS)})")
        else:
            raise CadError(f"알 수 없는 형상 연산: {op}")
    if len(circles) > MAX_HOLES:
        raise CadError(f"구멍·포켓은 합쳐 최대 {MAX_HOLES}개까지 지원합니다")
    check_holes(dims, circles)
    if step:
        x0, x1 = (0.0, step["width"]) if step["side"] == "x0" else (lx - step["width"], lx)
        for c in circles:
            if c["x"] + c["d"] / 2 + 1 > x0 and c["x"] - c["d"] / 2 - 1 < x1:
                raise CadError(f"단차 영역(x {x0:g}~{x1:g} mm)이 구멍/포켓(x {c['x']:g}, 지름 {c['d']:g})과 1 mm 이내로 겹칩니다")


def _apply_features(shape, dims: dict[str, float], features: list[dict[str, Any]], derived: dict[str, Any]):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    t, lx, ly = dims["thickness"], dims["lx"], dims["ly"]
    derived["edge_removed_mm3"] = 0.0
    for f in (x for x in features if x["op"] == "pocket"):
        cyl = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(f["x"], f["y"], t - f["depth"]), gp_Dir(0, 0, 1)), f["d"] / 2, f["depth"] + 1).Shape()
        shape = BRepAlgoAPI_Cut(shape, cyl).Shape()
    for f in (x for x in features if x["op"] == "step"):
        x0 = 0.0 if f["side"] == "x0" else lx - f["width"]
        box = BRepPrimAPI_MakeBox(gp_Pnt(x0 - (1 if f["side"] == "x0" else 0), -1, t - f["height"]), f["width"] + 1, ly + 2, f["height"] + 1).Shape()
        shape = BRepAlgoAPI_Cut(shape, box).Shape()
    for op in ("chamfer", "fillet"):
        for f in (x for x in features if x["op"] == op):
            shape = _apply_edges(shape, dims, f, derived)
    return shape


def build(kind: str, dims: dict[str, float], holes: list[dict[str, float]] | None = None, features: list[dict[str, Any]] | None = None) -> CadModel:
    """치수와 구멍 목록으로 이력(스케치→돌출→구멍들)을 처음부터 재생해 형상을 만든다. 솔리드와 기록이 어긋날 수 없다."""
    if not available():
        st = engine_status()
        raise CadError(f"CAD 엔진({engine()})을 쓸 수 없습니다: {st['label']}" + (f" — {st['detail']}" if st.get("detail") else ""))
    holes = [{"d": float(h["d"]), "x": float(h["x"]), "y": float(h["y"])} for h in (holes or [])]
    if kind == "beam":
        if holes:
            raise CadError("구멍은 판에만 지원합니다")
        L, w, d = (_positive(k, dims[k], lo, hi) for k, lo, hi in (("length", 20, 5000), ("width", 1, 500), ("depth", 1, 500)))
        bd = {"length": L, "width": w, "depth": d}
        if engine() == "gmsh":
            from cont.view.phys3d import cadgmsh
            key = CadModel("beam", bd).version
            return CadModel("beam", bd, [], [{"op": "sketch_rect", "w_mm": w, "h_mm": d}, {"op": "extrude", "length_mm": L}], cadgmsh.build_shape("beam", bd, [], [], {}, key))
        return CadModel("beam", bd, [], [{"op": "sketch_rect", "w_mm": w, "h_mm": d}, {"op": "extrude", "length_mm": L}], _box(w, d, L))
    if kind == "plate":
        lx, ly, t = (_positive(k, dims[k], lo, hi) for k, lo, hi in (("lx", 10, 1000), ("ly", 10, 1000), ("thickness", 1, 200)))
        dd = {"lx": lx, "ly": ly, "thickness": t}
        feats = [dict(f) for f in (features or [])]
        check_holes(dd, holes)
        _check_features(dd, holes, feats)
        hist = [{"op": "sketch_rect", "w_mm": lx, "h_mm": ly}, {"op": "extrude", "length_mm": t}]
        hist += [{"op": "through_hole", "d_mm": h["d"], "x_mm": h["x"], "y_mm": h["y"]} for h in holes]
        hist += [{"op": f["op"], **{k: v for k, v in f.items() if k != "op"}} for f in feats]
        derived: dict[str, Any] = {}
        if engine() == "gmsh":
            from cont.view.phys3d import cadgmsh
            key = CadModel("plate", dd, holes, [], None, feats).version
            shape = cadgmsh.build_shape("plate", dd, holes, feats, derived, key)
        else:
            shape = _apply_features(_cut_holes(_box(lx, ly, t), t, holes), dd, feats, derived)
        return CadModel("plate", dd, holes, hist, shape, feats, derived)
    raise CadError(f"지원하지 않는 형상 종류입니다: {kind}")


def add_hole(m: CadModel, d: float, x: float, y: float) -> CadModel:
    if m.kind != "plate":
        raise CadError("관통 구멍은 판에만 지원합니다")
    n = build("plate", m.dims, m.holes + [{"d": d, "x": x, "y": y}], m.features)
    n.history = m.history + [n.history[-1]]
    return n


def edit_hole(m: CadModel, index: int, **kw: float) -> CadModel:
    """index는 1부터. d/x/y 중 바꿀 값만 받는다. 없는 구멍 번호는 거절한다."""
    if not 1 <= index <= len(m.holes):
        raise CadError(f"구멍 {index}이 없습니다(현재 {len(m.holes)}개)")
    holes = [dict(h) for h in m.holes]
    old = dict(holes[index - 1])
    for k, v in kw.items():
        if k not in ("d", "x", "y"):
            raise CadError(f"구멍의 '{k}'은 바꿀 수 없습니다(d, x, y)")
        holes[index - 1][k] = float(v)
    n = build("plate", m.dims, holes, m.features)
    n.history = m.history + [{"op": "edit_hole", "index": index, "old": old, "new": dict(holes[index - 1])}]
    return n


def edit_dimension(m: CadModel, name: str, value: float) -> CadModel:
    """치수를 바꾸면 이력을 처음부터 다시 재생한다. 구멍이 새 판 밖으로 나가면 거절한다."""
    if name not in m.dims:
        raise CadError(f"'{name}'은 {m.kind}의 치수가 아닙니다({', '.join(m.dims)})")
    dims = dict(m.dims)
    old = dims[name]
    dims[name] = value
    n = build(m.kind, dims, m.holes, m.features)
    n.history = m.history + [{"op": "edit_dimension", "name": name, "old_mm": old, "new_mm": float(value)}]
    return n


def add_feature(m: CadModel, feature: dict[str, Any]) -> CadModel:
    """pocket/step/chamfer/fillet 추가. 실패하면 CadError — 호출자는 m을 그대로 둔다(부분 생성물 없음)."""
    if m.kind != "plate":
        raise CadError("이 형상 연산은 판에만 지원합니다")
    n = build("plate", m.dims, m.holes, m.features + [dict(feature)])
    n.history = m.history + [{"op": feature["op"], **{k: v for k, v in feature.items() if k != "op"}}]
    return n


def edit_feature(m: CadModel, index: int, **kw: float) -> CadModel:
    """index는 1부터(features 순서). 크기(r/d/depth/width/height)와 위치(x/y)만 바꾼다."""
    if not 1 <= index <= len(m.features):
        raise CadError(f"형상 연산 {index}이 없습니다(현재 {len(m.features)}개)")
    feats = [dict(f) for f in m.features]
    old = dict(feats[index - 1])
    allowed = {"fillet": ("r",), "chamfer": ("d",), "pocket": ("d", "x", "y", "depth"), "step": ("width", "height")}[old["op"]]
    for k, v in kw.items():
        if k not in allowed:
            raise CadError(f"{old['op']}의 '{k}'은 바꿀 수 없습니다({', '.join(allowed)})")
        feats[index - 1][k] = float(v)
    n = build("plate", m.dims, m.holes, feats)
    n.history = m.history + [{"op": "edit_feature", "index": index, "feature": old["op"], "old": old, "new": dict(feats[index - 1])}]
    return n


def validate(m: CadModel) -> dict[str, Any]:
    if engine() == "gmsh":
        from cont.view.phys3d import cadgmsh
        return cadgmsh.validate(m)
    from OCP.BRepCheck import BRepCheck_Analyzer
    valid = bool(BRepCheck_Analyzer(m.shape).IsValid())
    vol = cad_ocp.solid_volume(m.shape)
    exp = m.expected_volume
    rel = abs(vol - exp) / exp if exp else 1.0
    est = m.derived.get("edge_removed_mm3", 0.0)           # 모따기·필렛 제거량은 직선 모서리 근사이므로 그만큼 허용 폭을 둔다
    tol = 1e-6 + (0.05 * est / exp if est else 0.0)
    return {"valid_solid": valid, "volume_mm3": vol, "expected_volume_mm3": exp, "volume_rel_err": rel, "volume_ok": rel < tol,
            "volume_check": "치수 계산" if not est else "치수 계산 + 모서리 제거량 근사(5%)", "version": m.version, "holes": len(m.holes), "features": len(m.features)}


# ---------------------------------------------------------------- 표시 메시(CAD 솔리드에서 생성)
def _plane_ref(axis: tuple[float, float, float], reversed_: bool) -> str:
    sign = -1 if reversed_ else 1
    n = tuple(int(round(sign * c)) for c in axis)
    return {(0, 0, 1): "top", (0, 0, -1): "bottom", (1, 0, 0): "edge.x1", (-1, 0, 0): "edge.x0", (0, 1, 0): "edge.y1", (0, -1, 0): "edge.y0"}.get(n, "face")


def _line_dist(m: CadModel, ref: str, p: tuple[float, float, float]) -> float:
    (px, py, pz), d = _edge_line(m.dims, ref)
    v = (p[0] - px, p[1] - py, p[2] - pz)
    k = v[0] * d[0] + v[1] * d[1] + v[2] * d[2]
    return math.sqrt(max(0.0, sum(c * c for c in v) - k * k))


def _edge_feature_ref(m: CadModel, op: str, cen: tuple[float, float, float]) -> str:
    """모따기/필렛 면 → 가장 가까운 대상 모서리의 '연산 번호.모서리' 이름(면 번호가 아니라 형상 이력과 면 특성으로 대응한다)."""
    best = None
    for fi, f in enumerate(m.features, 1):
        if f["op"] == op:
            for e in f["edges"]:
                dd = _line_dist(m, e, cen)
                if best is None or dd < best[0]:
                    best = (dd, f"{op}.{fi}.{e}")
    return best[1] if best else "face"


def _classify_plane(m: CadModel, base: str, cen: tuple[float, float, float]) -> str:
    """축 방향 평면의 의미 이름. 판 윗면(top)과 높이가 다른 위쪽 평면은 포켓 바닥·단차 바닥, 안쪽 x 평면은 단차 벽이다."""
    if base == "face":
        return _edge_feature_ref(m, "chamfer", cen)
    if m.kind != "plate":
        return base
    t, lx = m.dims["thickness"], m.dims["lx"]
    if base == "top" and abs(cen[2] - t) > 1e-6:
        for i, f in enumerate([f for f in m.features if f["op"] == "pocket"], 1):
            if abs(cen[2] - (t - f["depth"])) < 1e-6 and math.hypot(cen[0] - f["x"], cen[1] - f["y"]) <= f["d"] / 2 + 1e-6:
                return f"pocket.{i}.floor"
        if any(f["op"] == "step" and abs(cen[2] - (t - f["height"])) < 1e-6 for f in m.features):
            return "step.floor"
    if base in ("edge.x0", "edge.x1") and 1e-6 < cen[0] < lx - 1e-6 and any(f["op"] == "step" for f in m.features):
        return "step.wall"
    return base


def _classify_cylinder(m: CadModel, c0: tuple[float, float], axis_z: bool, cen: tuple[float, float, float]) -> str:
    if axis_z:
        for i, h in enumerate(m.holes, 1):
            if math.hypot(c0[0] - h["x"], c0[1] - h["y"]) < 1e-3:
                return f"hole.{i}.wall"
        for i, f in enumerate([f for f in m.features if f["op"] == "pocket"], 1):
            if math.hypot(c0[0] - f["x"], c0[1] - f["y"]) < 1e-3:
                return f"pocket.{i}.wall"
    return _edge_feature_ref(m, "fillet", cen)


QUALITY = {"low": (0.2, 0.35), "standard": (0.05, 0.15), "high": (0.01, 0.06)}      # (선형 허용오차 mm, 각도 허용오차 rad)
_MESH_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}


def tessellate_cached(m: CadModel, quality: str = "standard") -> dict[str, Any]:
    """형상 버전·표시 허용오차(품질 단계)별 캐시. 표시 메시일 뿐이며 해석 격자의 수렴과는 무관하다."""
    if quality not in QUALITY:
        raise CadError(f"표시 품질은 {', '.join(QUALITY)} 중 하나여야 합니다")
    key = (engine(), m.version, quality)
    if key not in _MESH_CACHE:
        t0 = time.time()
        mesh = tessellate(m, *QUALITY[quality])
        mesh.update(quality=quality, build_ms=int((time.time() - t0) * 1000), cached=False)
        if len(_MESH_CACHE) >= 64:
            _MESH_CACHE.pop(next(iter(_MESH_CACHE)))
        _MESH_CACHE[key] = mesh
        return mesh
    return {**_MESH_CACHE[key], "cached": True}


def tessellate(m: CadModel, lin_defl: float = 0.05, ang_defl: float = 0.1) -> dict[str, Any]:
    """솔리드를 삼각분할한다. 반환 좌표는 화면 좌표(`to_view`)이고 삼각형 감김은 바깥쪽에서 반시계다.
    면마다 의미 이름(top/bottom/edge.*/hole.N.wall)과 법선(면 안에서만 부드럽게)을 준다."""
    if engine() == "gmsh":
        from cont.view.phys3d import cadgmsh
        return cadgmsh.tessellate(m, lin_defl, ang_defl)
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    BRepMesh_IncrementalMesh(m.shape, lin_defl, False, ang_defl, True)
    faces: list[dict[str, Any]] = []
    ex = TopExp_Explorer(m.shape, TopAbs_FACE)
    k = 0
    while ex.More():
        f = TopoDS.Face_s(ex.Current()) if hasattr(TopoDS, "Face_s") else TopoDS.Face(ex.Current())
        ex.Next()
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f, loc)
        if tri is None:
            raise CadError("면 삼각분할에 실패했습니다")
        rev = f.Orientation() == TopAbs_REVERSED
        tr = loc.Transformation()
        pts = []
        for i in range(1, tri.NbNodes() + 1):
            p = tri.Node(i).Transformed(tr)
            pts.append((p.X(), p.Y(), p.Z()))
        tris = []
        for i in range(1, tri.NbTriangles() + 1):
            a, b, c = tri.Triangle(i).Get()
            tris.append((a - 1, c - 1, b - 1) if rev else (a - 1, b - 1, c - 1))
        s = BRepAdaptor_Surface(f)
        st = s.GetType()
        cen = tuple(sum(p[q] for p in pts) / len(pts) for q in range(3))
        if st == GeomAbs_Plane:
            d = s.Plane().Axis().Direction()
            ref, stype = _plane_ref((d.X(), d.Y(), d.Z()), rev), "plane"
            ref = _classify_plane(m, ref, cen)
        elif st == GeomAbs_Cylinder:
            cy = s.Cylinder()
            c0, ax = cy.Axis().Location(), cy.Axis().Direction()
            ref, stype = _classify_cylinder(m, (c0.X(), c0.Y()), abs(ax.Z()) > 1 - 1e-9, cen), "cylinder"
        else:
            ref, stype = "face", "other"
        acc = [[0.0, 0.0, 0.0] for _ in pts]       # 면 안에서만 법선 평균(원통 벽은 부드럽게, 평면은 평평하게)
        for a, b, c in tris:
            pa, pb, pc = pts[a], pts[b], pts[c]
            u = (pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2])
            v = (pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2])
            n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            for i in (a, b, c):
                for q in range(3):
                    acc[i][q] += n[q]
        vp = [to_view(m.kind, p) for p in pts]
        vn = []
        for n in acc:
            l = math.sqrt(sum(c * c for c in n)) or 1.0
            vn.append(to_view(m.kind, (n[0] / l, n[1] / l, n[2] / l)))
        idx = [i for a, b, c in tris for i in (a, c, b)]   # 좌표 변환은 반사(det=-1)라서 감김을 뒤집어 바깥쪽 반시계를 유지한다
        faces.append({"id": f"face.{k}", "ref": ref, "type": stype,
                      "pos": [round(c, 5) for p in vp for c in p], "nrm": [round(c, 5) for n in vn for c in n], "idx": idx})
        k += 1
    xs = [v for fc in faces for v in fc["pos"][0::3]]
    ys = [v for fc in faces for v in fc["pos"][1::3]]
    zs = [v for fc in faces for v in fc["pos"][2::3]]
    return {"version": m.version, "kind": m.kind, "frame": "view(X=길이, Y=위, Z=폭) mm", "faces": faces,
            "bbox": [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)], "tessellation": {"lin_defl_mm": lin_defl, "ang_defl_rad": ang_defl, "triangles": sum(len(fc["idx"]) // 3 for fc in faces), "vertices": sum(len(fc["pos"]) // 3 for fc in faces), "note": "표시 메시 허용오차이며 해석 격자 크기·수렴과 무관"}}


def mesh_topology(mesh: dict[str, Any], tol: float = 1e-3) -> dict[str, Any]:
    """표시 메시의 닫힘 검사. 면마다 따로 둔 정점(날카로운 모서리 표현)을 tol(mm) 안에서 같은 점으로 대응시킨 뒤,
    경계 모서리(한 번만 쓰임)·비다양체 모서리(셋 이상)·방향 충돌(같은 방향으로 두 번 쓰임)·퇴화 삼각형·오일러 지표를 센다.
    부피 일치만으로는 닫힌 표면을 보장하지 못하므로 따로 확인한다."""
    cell: dict[tuple[int, int, int], list[int]] = {}
    rep: list[int] = []                                      # 정점 번호 → 대표 번호
    pts: list[tuple[float, float, float]] = []

    def vid(x: float, y: float, z: float) -> int:
        cx, cy, cz = int(x // tol), int(y // tol), int(z // tol)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for j in cell.get((cx + dx, cy + dy, cz + dz), ()):
                        a = pts[j]
                        if abs(a[0] - x) <= tol and abs(a[1] - y) <= tol and abs(a[2] - z) <= tol:
                            return j
        j = len(pts)
        pts.append((x, y, z))
        cell.setdefault((cx, cy, cz), []).append(j)
        return j

    directed: dict[tuple[int, int], int] = {}
    tris = degenerate = 0
    for fc in mesh["faces"]:
        P, I = fc["pos"], fc["idx"]
        ids = [vid(P[3 * k], P[3 * k + 1], P[3 * k + 2]) for k in range(len(P) // 3)]
        for t in range(0, len(I), 3):
            a, b, c = ids[I[t]], ids[I[t + 1]], ids[I[t + 2]]
            tris += 1
            if a == b or b == c or a == c:
                degenerate += 1
                continue
            for u, v in ((a, b), (b, c), (c, a)):
                directed[(u, v)] = directed.get((u, v), 0) + 1
    und: dict[tuple[int, int], int] = {}
    for (u, v), n in directed.items():
        k = (u, v) if u < v else (v, u)
        und[k] = und.get(k, 0) + n
    boundary = sum(1 for n in und.values() if n == 1)
    nonmanifold = sum(1 for n in und.values() if n > 2)
    conflict = sum(1 for n in directed.values() if n > 1)
    used = {i for e in und for i in e}
    chi = len(used) - len(und) + (tris - degenerate)
    return {"vertices_welded": len(used), "edges": len(und), "triangles": tris, "degenerate": degenerate, "boundary_edges": boundary, "nonmanifold_edges": nonmanifold,
            "orientation_conflicts": conflict, "euler": chi, "closed": boundary == 0 and nonmanifold == 0 and conflict == 0 and degenerate == 0 and chi % 2 == 0, "tol_mm": tol}


def mesh_volume(mesh: dict[str, Any]) -> float:
    """표시 메시의 부피(발산 정리). CAD 솔리드 부피와 같아야 메시가 바깥쪽 감김으로 닫혀 있다는 뜻이다."""
    v = 0.0
    for fc in mesh["faces"]:
        P, I = fc["pos"], fc["idx"]
        for t in range(0, len(I), 3):
            a, b, c = (P[3 * I[t + q]: 3 * I[t + q] + 3] for q in range(3))
            v += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
    return v


# ---------------------------------------------------------------- STEP
def export_step(m: CadModel, path: str | Path) -> Path:
    if engine() == "gmsh":
        from cont.view.phys3d import cadgmsh
        return cadgmsh.export_step(m, path)
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    cad_ocp._quiet()
    w = STEPControl_Writer()
    w.Transfer(m.shape, STEPControl_AsIs)
    if w.Write(str(path)) != IFSelect_RetDone:
        raise CadError(f"STEP 파일을 쓰지 못했습니다: {path}")
    return Path(path)


def reopen_check(m: CadModel, path: str | Path, tol: float = 1e-4) -> dict[str, Any]:
    """내보낸 STEP을 다시 열어 부피뿐 아니라 외곽 치수·원점·구멍 위치·지름·축 방향까지 원래 모델과 대조한다.
    (부피가 같다는 이유만으로 같은 형상으로 판정하지 않는다.)"""
    if engine() == "gmsh":
        from cont.view.phys3d import cadgmsh
        return cadgmsh.reopen_check(m, path, tol)
    from OCP.Bnd import Bnd_Box
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBndLib import BRepBndLib
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    cad_ocp._quiet()
    r = STEPControl_Reader()
    if r.ReadFile(str(path)) != IFSelect_RetDone:
        raise CadError(f"STEP 파일을 읽지 못했습니다: {path}")
    r.TransferRoots()
    shape = r.OneShape()
    n_solids = 0
    e = TopExp_Explorer(shape, TopAbs_SOLID)
    while e.More():
        n_solids += 1
        e.Next()
    vol = cad_ocp.solid_volume(shape)
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box)
    lo, hi = box.CornerMin(), box.CornerMax()
    got = (hi.X() - lo.X(), hi.Y() - lo.Y(), hi.Z() - lo.Z())
    d = m.dims
    exp = (d["lx"], d["ly"], d["thickness"]) if m.kind == "plate" else (d["width"], d["depth"], d["length"])
    ext_ok = all(abs(a - b) < tol * 10 for a, b in zip(got, exp))          # 축 순서까지 같아야 한다(CAD 좌표계 그대로)
    origin_ok = abs(lo.X()) < tol and abs(lo.Y()) < tol and abs(lo.Z()) < tol
    found: list[dict[str, float]] = []
    planes: list[bool] = []
    fe = TopExp_Explorer(shape, TopAbs_FACE)
    while fe.More():
        f = TopoDS.Face_s(fe.Current()) if hasattr(TopoDS, "Face_s") else TopoDS.Face(fe.Current())
        fe.Next()
        s = BRepAdaptor_Surface(f)
        if s.GetType() == GeomAbs_Cylinder:
            cy = s.Cylinder()
            c0, ax = cy.Axis().Location(), cy.Axis().Direction()
            found.append({"d": 2 * cy.Radius(), "x": c0.X(), "y": c0.Y(), "axis_z": abs(ax.Z())})
        elif s.GetType() == GeomAbs_Plane:
            pd = s.Plane().Axis().Direction()
            planes.append(not any(abs(abs(c) - 1) < 1e-9 for c in (pd.X(), pd.Y(), pd.Z())))      # 축과 나란하지 않은 평면 = 모따기 면
    circ = list(m.holes) + [f for f in m.features if f["op"] == "pocket"]      # 관통 구멍 + 막힌 포켓(축 z, 위치·지름 일치)
    used: list[int] = []
    circ_ok = True
    for h in circ:
        hit = next((i for i, f in enumerate(found) if i not in used and abs(f["d"] - h["d"]) < tol * 10 and abs(f["x"] - h["x"]) < tol * 10
                    and abs(f["y"] - h["y"]) < tol * 10 and f["axis_z"] > 1 - 1e-9), None)
        if hit is None:
            circ_ok = False
        else:
            used.append(hit)
    left = [f for i, f in enumerate(found) if i not in used]
    want_r = [float(f["r"]) for f in m.features if f["op"] == "fillet" for _ in f["edges"]]
    fillet_ok = all(any(abs(l["d"] / 2 - r) < tol * 10 for l in left) for r in set(want_r)) and all(any(abs(l["d"] / 2 - r) < tol * 10 for r in want_r) for l in left)
    n_chamf = sum(len(f["edges"]) for f in m.features if f["op"] == "chamfer")
    oblique = sum(1 for p in planes if p)
    chamfer_ok = oblique == n_chamf
    holes_ok = circ_ok and fillet_ok and chamfer_ok
    est = m.derived.get("edge_removed_mm3", 0.0)
    vol_ok = abs(vol - m.expected_volume) / m.expected_volume < 1e-6 + (0.05 * est / m.expected_volume if est else 0.0)
    return {"solids": n_solids, "volume_mm3": vol, "extent_mm": list(got), "extent_ok": ext_ok, "origin_ok": origin_ok,
            "holes_found": found, "holes_ok": holes_ok, "circular_ok": circ_ok, "fillet_ok": fillet_ok, "chamfer_ok": chamfer_ok, "volume_ok": vol_ok,
            "matches_model": n_solids == 1 and vol_ok and ext_ok and origin_ok and holes_ok}


def describe(kind: str, params: dict[str, Any], holes: list[dict[str, float]] | None = None, features: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """근거 카드용 요약. 엔진이 없으면 None(메시 표시만 있다고 밝힌다)."""
    if not available():
        return None
    dims = ({"length": params["length"], "width": params["width"], "depth": params["depth"]} if kind == "beam"
            else {"lx": params["lx"], "ly": params["ly"], "thickness": params["thickness"]})
    m = build(kind, dims, holes, features if kind == "plate" else None)
    return {"kernel": engine_info()["kernel"], "engine": engine_info(), "operations": [h["op"] for h in m.history], "dims_mm": m.dims, "holes": m.holes, "features": m.features, **validate(m),
            "note": "화면의 3D 메시는 이 CAD 솔리드를 삼각분할한 것이고 계산 격자는 아닙니다."}

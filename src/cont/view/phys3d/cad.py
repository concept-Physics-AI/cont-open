"""치수 기반 CAD 최소 경로(렌더링용 메시와 별개의 솔리드).

지원 연산은 의도적으로 작게 고정한다: 직사각형 스케치 → 돌출, 판의 지정 위치 관통 구멍, 치수 수정(형상 이력 유지),
유효성·부피 검사, STEP 내보내기와 다시 열기. 형상 커널은 기존 `cont.shape.cad_ocp`(OCP)를 쓴다.
CAD로 만들 수 있는 것과 물리 해석을 할 수 있는 것은 다르다: 구멍 판은 CAD 솔리드로는 유효하지만
현재 열 계산기는 구멍 없는 직사각형 판만 풀므로 `analysis_supported`를 거짓으로 둔다.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cont.shape import cad_ocp


class CadError(ValueError):
    pass


def available() -> bool:
    return cad_ocp.available()


@dataclass
class CadModel:
    kind: str                                  # beam | plate
    dims: dict[str, float]                     # mm
    hole: dict[str, float] | None = None       # {"d","x","z"} 판의 관통 구멍(mm). x,z는 판 모서리에서 잰 중심 위치
    history: list[dict[str, Any]] = field(default_factory=list)
    shape: Any = None

    # ---- 해석 가능 범위: 형상 이력과 별개로 검사한다
    @property
    def analysis_supported(self) -> bool:
        return self.hole is None

    @property
    def expected_volume(self) -> float:
        d = self.dims
        if self.kind == "beam":
            return d["length"] * d["width"] * d["depth"]
        v = d["lx"] * d["ly"] * d["thickness"]
        if self.hole:
            v -= math.pi / 4 * self.hole["d"] ** 2 * d["thickness"]
        return v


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


def build(kind: str, dims: dict[str, float], hole: dict[str, float] | None = None, history: list[dict[str, Any]] | None = None) -> CadModel:
    if not cad_ocp.available():
        raise CadError("CAD 엔진(OCP)이 설치되어 있지 않아 솔리드를 만들 수 없습니다")
    if kind == "beam":
        L, w, d = (_positive(k, dims[k], lo, hi) for k, lo, hi in (("length", 20, 5000), ("width", 1, 500), ("depth", 1, 500)))
        shape = _box(w, d, L)                                  # 단면 스케치(폭×높이)를 길이만큼 돌출
        hist = [{"op": "sketch_rect", "w_mm": w, "h_mm": d}, {"op": "extrude", "length_mm": L}]
        m = CadModel("beam", {"length": L, "width": w, "depth": d}, None, hist, shape)
    elif kind == "plate":
        lx, ly, t = (_positive(k, dims[k], lo, hi) for k, lo, hi in (("lx", 10, 1000), ("ly", 10, 1000), ("thickness", 1, 200)))
        shape = _box(lx, ly, t)
        hist = [{"op": "sketch_rect", "w_mm": lx, "h_mm": ly}, {"op": "extrude", "length_mm": t}]
        m = CadModel("plate", {"lx": lx, "ly": ly, "thickness": t}, None, hist, shape)
        if hole:
            m = add_hole(m, hole["d"], hole["x"], hole["z"])
    else:
        raise CadError(f"지원하지 않는 형상 종류입니다: {kind}")
    if history:
        m.history = list(history)
    return m


def add_hole(m: CadModel, d: float, x: float, z: float) -> CadModel:
    """판의 지정 위치에 관통 구멍. 구멍이 판 밖으로 나가거나 가장자리에 1 mm 이내로 붙으면 거절한다."""
    if m.kind != "plate":
        raise CadError("관통 구멍은 판에만 지원합니다")
    lx, ly, t = m.dims["lx"], m.dims["ly"], m.dims["thickness"]
    d = _positive("구멍 지름", d, 1, min(lx, ly))
    if not (d / 2 + 1 <= x <= lx - d / 2 - 1 and d / 2 + 1 <= z <= ly - d / 2 - 1):
        raise CadError(f"구멍(지름 {d:g} mm, 중심 {x:g}, {z:g})이 판({lx:g}×{ly:g} mm) 가장자리에서 1 mm 이상 안쪽에 있어야 합니다")
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    cyl = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, z, -1), gp_Dir(0, 0, 1)), d / 2, t + 2).Shape()
    shape = BRepAlgoAPI_Cut(m.shape, cyl).Shape()
    return CadModel("plate", dict(m.dims), {"d": d, "x": float(x), "z": float(z)}, m.history + [{"op": "through_hole", "d_mm": d, "x_mm": x, "z_mm": z}], shape)


def edit_dimension(m: CadModel, name: str, value: float) -> CadModel:
    """치수를 바꾸면 같은 이력으로 형상을 다시 만든다. 구멍이 새 판 밖으로 나가면 거절한다."""
    if name not in m.dims:
        raise CadError(f"'{name}'은 {m.kind}의 치수가 아닙니다({', '.join(m.dims)})")
    dims = dict(m.dims)
    old = dims[name]
    dims[name] = value
    n = build(m.kind, dims, m.hole)
    n.history = m.history + [{"op": "edit_dimension", "name": name, "old_mm": old, "new_mm": float(value)}]
    return n


def validate(m: CadModel) -> dict[str, Any]:
    from OCP.BRepCheck import BRepCheck_Analyzer
    valid = bool(BRepCheck_Analyzer(m.shape).IsValid())
    vol = cad_ocp.solid_volume(m.shape)
    exp = m.expected_volume
    rel = abs(vol - exp) / exp if exp else 1.0
    return {"valid_solid": valid, "volume_mm3": vol, "expected_volume_mm3": exp, "volume_rel_err": rel, "volume_ok": rel < 1e-6,
            "analysis_supported": m.analysis_supported,
            "analysis_note": None if m.analysis_supported else "구멍이 있는 판: CAD 솔리드는 유효하지만 현재 열 계산기는 구멍 없는 직사각형 판만 해석하므로 해석 가능으로 표시하지 않습니다."}


def export_step(m: CadModel, path: str | Path) -> Path:
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    cad_ocp._quiet()
    w = STEPControl_Writer()
    w.Transfer(m.shape, STEPControl_AsIs)
    if w.Write(str(path)) != IFSelect_RetDone:
        raise CadError(f"STEP 파일을 쓰지 못했습니다: {path}")
    return Path(path)


def reopen_check(m: CadModel, path: str | Path) -> dict[str, Any]:
    """내보낸 STEP을 다시 열어 솔리드 수와 부피가 원래 형상과 같은지 확인한다."""
    vols = cad_ocp.read_step_volumes(path)
    ok = len(vols) == 1 and abs(vols[0] - m.expected_volume) / m.expected_volume < 1e-6
    return {"solids": len(vols), "volumes_mm3": vols, "matches_model": ok}


def describe(kind: str, params: dict[str, Any], hole: dict[str, float] | None = None) -> dict[str, Any] | None:
    """근거 카드용 요약. 엔진이 없으면 None(메시 표시만 있다고 밝힌다)."""
    if not available():
        return None
    dims = ({"length": params["length"], "width": params["width"], "depth": params["depth"]} if kind == "beam"
            else {"lx": params["lx"], "ly": params["ly"], "thickness": params["thickness"]})
    m = build(kind, dims, hole)
    v = validate(m)
    return {"kernel": "OCP(OpenCascade)", "operations": [h["op"] for h in m.history], "dims_mm": m.dims, "hole": m.hole, **v,
            "note": "화면의 3D 메시는 렌더링용이고, 위 값은 별도로 만든 CAD 솔리드의 검사 결과입니다."}

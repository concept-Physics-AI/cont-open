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
구멍·판 치수 수정(이력 전체 재생), 유효성·부피 검사, STEP 내보내기·재열기 대조. 형상 커널은 기존 `cont.shape.cad_ocp`(OCP).
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cont.shape import cad_ocp

MAX_HOLES = 8
TOL = 1e-6


class CadError(ValueError):
    pass


def available() -> bool:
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

    @property
    def version(self) -> str:
        return hashlib.sha256(json.dumps([self.kind, self.dims, self.holes], sort_keys=True).encode()).hexdigest()[:12]

    @property
    def expected_volume(self) -> float:
        d = self.dims
        if self.kind == "beam":
            return d["length"] * d["width"] * d["depth"]
        return (d["lx"] * d["ly"] - sum(math.pi / 4 * h["d"] ** 2 for h in self.holes)) * d["thickness"]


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


def build(kind: str, dims: dict[str, float], holes: list[dict[str, float]] | None = None) -> CadModel:
    """치수와 구멍 목록으로 이력(스케치→돌출→구멍들)을 처음부터 재생해 형상을 만든다. 솔리드와 기록이 어긋날 수 없다."""
    if not cad_ocp.available():
        raise CadError("CAD 엔진(OCP)이 설치되어 있지 않아 솔리드를 만들 수 없습니다")
    holes = [{"d": float(h["d"]), "x": float(h["x"]), "y": float(h["y"])} for h in (holes or [])]
    if kind == "beam":
        if holes:
            raise CadError("구멍은 판에만 지원합니다")
        L, w, d = (_positive(k, dims[k], lo, hi) for k, lo, hi in (("length", 20, 5000), ("width", 1, 500), ("depth", 1, 500)))
        return CadModel("beam", {"length": L, "width": w, "depth": d}, [], [{"op": "sketch_rect", "w_mm": w, "h_mm": d}, {"op": "extrude", "length_mm": L}], _box(w, d, L))
    if kind == "plate":
        lx, ly, t = (_positive(k, dims[k], lo, hi) for k, lo, hi in (("lx", 10, 1000), ("ly", 10, 1000), ("thickness", 1, 200)))
        dd = {"lx": lx, "ly": ly, "thickness": t}
        check_holes(dd, holes)
        hist = [{"op": "sketch_rect", "w_mm": lx, "h_mm": ly}, {"op": "extrude", "length_mm": t}]
        hist += [{"op": "through_hole", "d_mm": h["d"], "x_mm": h["x"], "y_mm": h["y"]} for h in holes]
        return CadModel("plate", dd, holes, hist, _cut_holes(_box(lx, ly, t), t, holes))
    raise CadError(f"지원하지 않는 형상 종류입니다: {kind}")


def add_hole(m: CadModel, d: float, x: float, y: float) -> CadModel:
    if m.kind != "plate":
        raise CadError("관통 구멍은 판에만 지원합니다")
    n = build("plate", m.dims, m.holes + [{"d": d, "x": x, "y": y}])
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
    n = build("plate", m.dims, holes)
    n.history = m.history + [{"op": "edit_hole", "index": index, "old": old, "new": dict(holes[index - 1])}]
    return n


def edit_dimension(m: CadModel, name: str, value: float) -> CadModel:
    """치수를 바꾸면 이력을 처음부터 다시 재생한다. 구멍이 새 판 밖으로 나가면 거절한다."""
    if name not in m.dims:
        raise CadError(f"'{name}'은 {m.kind}의 치수가 아닙니다({', '.join(m.dims)})")
    dims = dict(m.dims)
    old = dims[name]
    dims[name] = value
    n = build(m.kind, dims, m.holes)
    n.history = m.history + [{"op": "edit_dimension", "name": name, "old_mm": old, "new_mm": float(value)}]
    return n


def validate(m: CadModel) -> dict[str, Any]:
    from OCP.BRepCheck import BRepCheck_Analyzer
    valid = bool(BRepCheck_Analyzer(m.shape).IsValid())
    vol = cad_ocp.solid_volume(m.shape)
    exp = m.expected_volume
    rel = abs(vol - exp) / exp if exp else 1.0
    return {"valid_solid": valid, "volume_mm3": vol, "expected_volume_mm3": exp, "volume_rel_err": rel, "volume_ok": rel < 1e-6,
            "version": m.version, "holes": len(m.holes)}


# ---------------------------------------------------------------- 표시 메시(CAD 솔리드에서 생성)
def _plane_ref(axis: tuple[float, float, float], reversed_: bool) -> str:
    sign = -1 if reversed_ else 1
    n = tuple(int(round(sign * c)) for c in axis)
    return {(0, 0, 1): "top", (0, 0, -1): "bottom", (1, 0, 0): "edge.x1", (-1, 0, 0): "edge.x0", (0, 1, 0): "edge.y1", (0, -1, 0): "edge.y0"}.get(n, "face")


def tessellate(m: CadModel, lin_defl: float = 0.05, ang_defl: float = 0.1) -> dict[str, Any]:
    """솔리드를 삼각분할한다. 반환 좌표는 화면 좌표(`to_view`)이고 삼각형 감김은 바깥쪽에서 반시계다.
    면마다 의미 이름(top/bottom/edge.*/hole.N.wall)과 법선(면 안에서만 부드럽게)을 준다."""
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
        if st == GeomAbs_Plane:
            d = s.Plane().Axis().Direction()
            ref, stype = _plane_ref((d.X(), d.Y(), d.Z()), rev), "plane"
        elif st == GeomAbs_Cylinder:
            c0 = s.Cylinder().Axis().Location()
            ref, stype = "cylinder", "cylinder"
            for i, h in enumerate(m.holes, 1):
                if math.hypot(c0.X() - h["x"], c0.Y() - h["y"]) < 1e-3:
                    ref = f"hole.{i}.wall"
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
            "bbox": [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)], "tessellation": {"lin_defl_mm": lin_defl, "ang_defl_rad": ang_defl}}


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
    from OCP.Bnd import Bnd_Box
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBndLib import BRepBndLib
    from OCP.GeomAbs import GeomAbs_Cylinder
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
    found = []
    fe = TopExp_Explorer(shape, TopAbs_FACE)
    while fe.More():
        f = TopoDS.Face_s(fe.Current()) if hasattr(TopoDS, "Face_s") else TopoDS.Face(fe.Current())
        fe.Next()
        s = BRepAdaptor_Surface(f)
        if s.GetType() == GeomAbs_Cylinder:
            cy = s.Cylinder()
            c0, ax = cy.Axis().Location(), cy.Axis().Direction()
            found.append({"d": 2 * cy.Radius(), "x": c0.X(), "y": c0.Y(), "axis_z": abs(ax.Z())})
    holes_ok = len(found) == len(m.holes) and all(
        any(abs(f["d"] - h["d"]) < tol * 10 and abs(f["x"] - h["x"]) < tol * 10 and abs(f["y"] - h["y"]) < tol * 10 and f["axis_z"] > 1 - 1e-9 for f in found) for h in m.holes)
    vol_ok = abs(vol - m.expected_volume) / m.expected_volume < 1e-6
    return {"solids": n_solids, "volume_mm3": vol, "extent_mm": list(got), "extent_ok": ext_ok, "origin_ok": origin_ok,
            "holes_found": found, "holes_ok": holes_ok, "volume_ok": vol_ok,
            "matches_model": n_solids == 1 and vol_ok and ext_ok and origin_ok and holes_ok}


def describe(kind: str, params: dict[str, Any], holes: list[dict[str, float]] | None = None) -> dict[str, Any] | None:
    """근거 카드용 요약. 엔진이 없으면 None(메시 표시만 있다고 밝힌다)."""
    if not available():
        return None
    dims = ({"length": params["length"], "width": params["width"], "depth": params["depth"]} if kind == "beam"
            else {"lx": params["lx"], "ly": params["ly"], "thickness": params["thickness"]})
    m = build(kind, dims, holes)
    return {"kernel": "OCP(OpenCascade)", "operations": [h["op"] for h in m.history], "dims_mm": m.dims, "holes": m.holes, **validate(m),
            "note": "화면의 3D 메시는 이 CAD 솔리드를 삼각분할한 것이고 계산 격자는 아닙니다."}

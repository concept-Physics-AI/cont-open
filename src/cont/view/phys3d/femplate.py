"""구멍 판 FEM(선형 탄성·정적·작은 변형·등방 재료의 직사각형 판 + 관통 구멍, 균일 하중·면 구속).

범위를 일부러 좁게 고정한다. 이 범위를 벗어나는 요청(비선형·큰 변형·이방성·접촉·동적·포켓/단차/필렛이 있는 판)은 계산하지 않고 거절한다.
`fem.py`의 공통 계약(Material·RunState·FemError)은 그대로 쓰고, 이 모듈은 'CAD 버전에 연결된 해석 격자 + 면 참조 경계 조건 +
응력 복원 + 표시 메시로의 매핑 + 근거 카드'를 더한다. 상용 도구 연동은 하지 않는다.

좌표·단위: 길이 mm, 힘 N, 응력·탄성계수 MPa. 좌표는 CAD 좌표(판: x=길이, y=폭, z=두께)를 그대로 쓴다. 화면 좌표 변환은 `cad.to_view`.
면 참조(공통 규약, cad.tessellate의 face.ref와 같은 이름): top, bottom, edge.x0, edge.x1, edge.y0, edge.y1, hole.N.wall (N은 1부터).
해석 격자는 같은 CadModel(kind·dims·holes)에서 Gmsh(OpenCASCADE)로 직접 만들며 `cad_version`(CadModel.version)을 결과에 기록한다.
형상은 cadgmsh와 같은 방식(상자에서 원통을 뺌)이고, 격자 부피를 `CadModel.expected_volume`과 대조해 결과에 기록한다.

3D 솔리드 사면체로 푸는 얇은 판이므로 '평면응력'은 가정이 아니라 근사이다: 위·아래 면이 자유이면 판이 얇을수록 평면응력에 가까워지지만
구멍 가장자리에서는 두께 방향 3차원 효과(평면변형 쪽 성분)가 남는다. 두께 대비 구멍 지름이 클수록 기준식(평면응력)과의 편차에 섞인다.
"""
from __future__ import annotations

import hashlib
import math
import time
from dataclasses import dataclass, field
from typing import Any, Mapping

import numpy as np

from cont.view.phys3d import cad
from cont.view.phys3d.fem import FemError, Material, RunState, tool_versions

SCHEMA = "cont.fem.plate/0.1"
UNSUPPORTED = {
    "nonlinear": "비선형 재료·거동(소성·초탄성 등)",
    "plasticity": "소성",
    "large_deformation": "큰 변형(기하 비선형)",
    "anisotropic": "이방성 재료",
    "contact": "접촉",
    "dynamic": "동적 해석(진동·충격)",
    "thermal": "열응력(온도장 결합)",
}
PLANE_REFS = ("top", "bottom", "edge.x0", "edge.x1", "edge.y0", "edge.y1")


class FemScopeError(FemError):
    """지원 범위를 벗어난 요청. 이유를 사람이 읽을 수 있게 담는다."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("지원 범위 밖입니다: " + "; ".join(reasons))
        self.reasons = reasons


class FemRefError(FemError):
    """사라졌거나 알 수 없는 면 참조."""


def available() -> bool:
    try:
        import gmsh  # noqa: F401
        import skfem  # noqa: F401
        import scipy  # noqa: F401
        return True
    except Exception:
        return False


@dataclass
class PlateMaterial(Material):
    confirmed: bool = False          # True=사용자가 확정한 값, False=기본 후보(확인 안 됨)


def default_candidate_material() -> PlateMaterial:
    """사용자가 재료를 정하지 않았을 때의 기본 후보. 확정값이 아니며 근거 카드에 그렇게 표시한다."""
    return PlateMaterial("일반 구조용 강 후보(확인 안 됨)", 200000.0, 0.3,
                         "기본 후보: 시험·설명용 대표값(E=200 GPa, ν=0.3). 실제 재료 인증서·시험 성적이 아니며 사용자 확정이 필요함", False)


# ------------------------------------------------------------------ 범위 검사
def check_scope(model: cad.CadModel, options: Mapping[str, Any] | None = None) -> None:
    why: list[str] = []
    if model.kind != "plate":
        why.append(f"형상 종류 '{model.kind}': 이 경로는 구멍이 있는(또는 없는) 직사각형 판만 지원합니다")
    if model.features:
        why.append("포켓·단차·모따기·필렛이 있는 판: 구멍 판 검증을 마친 뒤 확장할 범위이며 아직 지원하지 않습니다")
    opts = dict(options or {})
    for k, label in UNSUPPORTED.items():
        if opts.get(k):
            why.append(f"{label}: 선형 탄성·정적·작은 변형·등방 재료만 지원합니다")
    an = opts.get("analysis", "linear_static")
    if an != "linear_static":
        why.append(f"해석 종류 '{an}': 지원하는 것은 linear_static 뿐입니다")
    if why:
        raise FemScopeError(why)


# ------------------------------------------------------------------ 면 참조와 CAD 재생성 추적
def face_refs(model: cad.CadModel) -> list[str]:
    return list(PLANE_REFS) + [f"hole.{i}.wall" for i in range(1, len(model.holes) + 1)]


@dataclass
class RefBinding:
    """면 참조를 어떤 형상 버전·이력 위치에서 어떤 특성(구멍이면 중심·지름)으로 연결했는지 기록한다. 면 번호만으로 이어 붙이지 않는다."""
    ref: str
    version: str
    history_len: int
    hole: dict[str, float] | None = None      # hole.N.wall일 때 연결 시점의 {"d","x","y"}
    hole_index: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"ref": self.ref, "version": self.version, "history_len": self.history_len, "hole": self.hole, "hole_index": self.hole_index}


def _hole_index(ref: str) -> int | None:
    if ref.startswith("hole.") and ref.endswith(".wall"):
        try:
            return int(ref.split(".")[1])
        except ValueError:
            return None
    return None


def bind_refs(model: cad.CadModel, refs: list[str]) -> list[RefBinding]:
    out = []
    valid = face_refs(model)
    for r in refs:
        if r not in valid:
            raise FemRefError(f"면 참조 '{r}'가 현재 형상({model.version})에 없습니다. 선택 가능: {', '.join(valid)}")
        hi = _hole_index(r)
        out.append(RefBinding(r, model.version, len(model.history), dict(model.holes[hi - 1]) if hi else None, hi))
    return out


def rebind_refs(bindings: list[RefBinding], old: cad.CadModel, new: cad.CadModel) -> dict[str, Any]:
    """CAD를 다시 만든(치수·구멍 수정) 뒤 예전 면 참조가 새 형상에서 어느 면인지 이력으로 따라간다.
    결과: {"resolved": [{"old","new","note"}], "lost": [{"ref","reason"}]}.
    · 이력이 이어지지 않으면(old 이력이 new 이력의 앞부분이 아님) 모든 구멍 참조를 잃은 것으로 안내한다.
    · 구멍 참조는 구멍 번호가 같아도 '이력의 edit_hole 기록'을 따라가며, 바뀐 위치·지름을 기록한다. 번호만으로 이어 붙이지 않는다."""
    resolved: list[dict[str, Any]] = []
    lost: list[dict[str, str]] = []
    n_old = len(old.history)
    chained = new.history[:n_old] == old.history and len(new.history) >= n_old
    tail = new.history[n_old:] if chained else []
    valid = set(face_refs(new))
    for b in bindings:
        hi = b.hole_index
        if hi is None:
            if b.ref in valid:
                resolved.append({"old": b.ref, "new": b.ref, "note": "평면 면은 의미 이름(top/bottom/edge.*)으로 다시 찾았습니다"})
            else:
                lost.append({"ref": b.ref, "reason": f"새 형상({new.version})에 '{b.ref}' 면이 없습니다"})
            continue
        if not chained:
            lost.append({"ref": b.ref, "reason": "새 형상의 이력이 이전 형상 이력에서 이어지지 않아 구멍을 같은 구멍으로 확정할 수 없습니다. 대상을 다시 선택해 주세요"})
            continue
        cur = dict(b.hole or {})
        idx = hi
        gone = False
        for op in tail:
            if op.get("op") == "edit_hole" and op.get("index") == idx:
                # 기록된 이전 값이 추적 중인 구멍과 같을 때만 같은 구멍으로 인정한다
                if any(abs(float(op["old"][k]) - cur[k]) > 1e-9 for k in ("d", "x", "y")):
                    gone = True
                    break
                cur = {k: float(op["new"][k]) for k in ("d", "x", "y")}
        if gone:
            lost.append({"ref": b.ref, "reason": "이력 기록과 추적한 구멍 값이 맞지 않아 같은 구멍으로 확정할 수 없습니다"})
            continue
        if idx > len(new.holes):
            lost.append({"ref": b.ref, "reason": f"새 형상에 구멍 {idx}이 없습니다(현재 {len(new.holes)}개)"})
            continue
        h = new.holes[idx - 1]
        if any(abs(h[k] - cur[k]) > 1e-6 for k in ("d", "x", "y")):
            lost.append({"ref": b.ref, "reason": f"구멍 {idx}의 현재 값(지름 {h['d']:g}, 중심 {h['x']:g},{h['y']:g})이 이력으로 추적한 값과 달라 같은 구멍으로 확정할 수 없습니다"})
            continue
        moved = any(abs(cur[k] - (b.hole or {})[k]) > 1e-9 for k in ("d", "x", "y"))
        resolved.append({"old": b.ref, "new": f"hole.{idx}.wall",
                         "note": ("구멍 이력(edit_hole)을 따라 같은 구멍으로 이어 붙였습니다: " + f"지름 {b.hole['d']:g}→{cur['d']:g}, 중심 ({b.hole['x']:g},{b.hole['y']:g})→({cur['x']:g},{cur['y']:g})") if moved else "구멍이 그대로라 같은 면입니다"})
    return {"old_version": old.version, "new_version": new.version, "chained": chained, "resolved": resolved, "lost": lost}


# ------------------------------------------------------------------ 요청
@dataclass
class PlateRequest:
    model: cad.CadModel
    material: PlateMaterial
    loads: list[dict[str, Any]]          # [{"name","ref","force_n":(fx,fy,fz)}] 면 전체에 고르게 퍼뜨린 합력
    supports: list[dict[str, Any]]       # [{"name","ref","fix":(bool,bool,bool)}] 면 전체 절점
    pins: list[dict[str, Any]] = field(default_factory=list)   # 강체 운동 방지 점: [{"name","at":(x,y,z) CAD mm,"fix":(...)}] — 격자에 그 점 절점을 만든다
    far_size_mm: float = 8.0
    hole_size_mm: float = 2.0
    transition_mm: float = 30.0          # 구멍 벽에서 이 거리까지 far_size_mm로 커진다
    options: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def tension_request(model: cad.CadModel, material: PlateMaterial, force_n: float, far_size_mm: float = 8.0, hole_size_mm: float = 2.0, transition_mm: float = 30.0) -> PlateRequest:
    """x 방향 균일 인장 표준 조건: edge.x1에 +x 합력, edge.x0는 ux=0, 강체 운동 방지는 x0 면 중앙 점(uy,uz)과 x0 면 y=0 선 중점(uz).
    정확한 균일 인장 해가 구속과 모순되지 않도록(포아송 수축 허용) 점 구속 위치를 대칭 중심에 둔다."""
    ly, t = model.dims["ly"], model.dims["thickness"]
    return PlateRequest(
        model=model, material=material,
        loads=[{"name": "끝면 인장", "ref": "edge.x1", "force_n": (float(force_n), 0.0, 0.0)}],
        supports=[{"name": "고정 끝면(x 방향만)", "ref": "edge.x0", "fix": (True, False, False)}],
        pins=[{"name": "강체 이동 방지 점 A(끝면 중심)", "at": (0.0, ly / 2, t / 2), "fix": (False, True, True)},
              {"name": "강체 회전 방지 점 B(끝면 y=0 선 중점)", "at": (0.0, 0.0, t / 2), "fix": (False, False, True)}],
        far_size_mm=far_size_mm, hole_size_mm=hole_size_mm, transition_mm=transition_mm,
        notes=["끝면 균일 합력(분포 형태는 균일 가정)", "x0 끝면은 ux=0이고 y·z 방향은 자유(포아송 수축 허용)"])


# ------------------------------------------------------------------ 격자
def _classify_surface(model: cad.CadModel, g: Any, tag: int) -> str:
    lx, ly, t = model.dims["lx"], model.dims["ly"], model.dims["thickness"]
    x0, y0, z0, x1, y1, z1 = g.model.getBoundingBox(2, tag)
    typ = g.model.getType(2, tag)
    eps = 1e-6
    if typ == "Plane":
        if z1 - z0 < eps:
            return "top" if abs(z0 - t) < 1e-5 else ("bottom" if abs(z0) < 1e-5 else "face")
        if x1 - x0 < eps:
            return "edge.x0" if abs(x0) < 1e-5 else ("edge.x1" if abs(x0 - lx) < 1e-5 else "face")
        if y1 - y0 < eps:
            return "edge.y0" if abs(y0) < 1e-5 else ("edge.y1" if abs(y0 - ly) < 1e-5 else "face")
        return "face"
    if typ == "Cylinder":
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        return cad._classify_cylinder(model, (cx, cy), True, (cx, cy, (z0 + z1) / 2))
    return "face"


def mesh_plate(model: cad.CadModel, pins: list[dict[str, Any]], far_size_mm: float, hole_size_mm: float, transition_mm: float) -> dict[str, Any]:
    """CadModel에서 사면체 해석 격자를 만든다. 구멍 벽 주변은 hole_size_mm, 멀리서는 far_size_mm까지 커지는 크기장을 쓴다.
    pins 위치에는 격자 절점이 반드시 생기게 점을 형상에 끼워 넣는다. 면별 삼각형을 면 참조 이름으로 기록한다."""
    from cont.view.phys3d import cadgmsh
    if not (np.isfinite(far_size_mm) and far_size_mm > 0 and np.isfinite(hole_size_mm) and hole_size_mm > 0):
        raise FemError("격자 크기는 0보다 큰 유한한 값이어야 합니다")
    lx, ly, t = model.dims["lx"], model.dims["ly"], model.dims["thickness"]
    with cadgmsh._LOCK:
        g = cadgmsh._gmsh()
        try:
            g.clear()
            g.model.add("femplate")
            occ = g.model.occ
            vol = occ.addBox(0, 0, 0, lx, ly, t)
            if model.holes:
                tools = [(3, occ.addCylinder(h["x"], h["y"], -1, 0, 0, t + 2, h["d"] / 2)) for h in model.holes]
                out, _ = occ.cut([(3, vol)], tools)
                vs = [tg for d, tg in out if d == 3]
                if len(vs) != 1:
                    raise FemError("구멍을 뺀 결과가 하나의 솔리드가 아닙니다")
                vol = vs[0]
            pts = [occ.addPoint(*[float(c) for c in p["at"]]) for p in pins]
            if pts:
                occ.fragment([(3, vol)], [(0, p) for p in pts])
            occ.synchronize()
            ents3 = g.model.getEntities(3)
            if len(ents3) != 1:
                raise FemError("격자 대상 솔리드가 하나가 아닙니다")
            walls = [tg for _, tg in g.model.getEntities(2) if g.model.getType(2, tg) == "Cylinder"]
            f = g.model.mesh.field
            for k, v in (("Mesh.MeshSizeFromPoints", 0), ("Mesh.MeshSizeFromCurvature", 0), ("Mesh.MeshSizeExtendFromBoundary", 0),
                         ("Mesh.MeshSizeMax", far_size_mm), ("Mesh.MeshSizeMin", min(hole_size_mm, far_size_mm) * 0.5)):
                g.option.setNumber(k, v)
            if walls:
                f.add("Distance", 1)
                f.setNumbers(1, "SurfacesList", walls)
                f.setNumber(1, "Sampling", 200)
                f.add("Threshold", 2)
                f.setNumber(2, "InField", 1)
                f.setNumber(2, "SizeMin", min(hole_size_mm, far_size_mm))
                f.setNumber(2, "SizeMax", far_size_mm)
                f.setNumber(2, "DistMin", 0.0)
                f.setNumber(2, "DistMax", max(transition_mm, 1e-6))
                f.setAsBackgroundMesh(2)
            else:
                f.add("MathEval", 1)
                f.setString(1, "F", str(far_size_mm))
                f.setAsBackgroundMesh(1)
            g.model.mesh.generate(3)
            tags, coords, _ = g.model.mesh.getNodes()
            _, _, conn = g.model.mesh.getElements(3)
            if not len(conn):
                raise FemError("격자 생성 결과에 사면체가 없습니다")
            etags = np.asarray(conn[0], dtype=np.int64).reshape(-1, 4)
            p_all = np.asarray(coords, dtype=float).reshape(-1, 3)
            tags = np.asarray(tags, dtype=np.int64)
            used = np.unique(etags)
            remap = -np.ones(int(tags.max()) + 1, dtype=np.int64)
            order = {int(tg): i for i, tg in enumerate(tags)}
            sel = np.array([order[int(u)] for u in used])
            remap[used] = np.arange(len(used))
            p = p_all[sel]
            tet = remap[etags]
            tri_ref: dict[tuple[int, int, int], str] = {}
            for _, stag in g.model.getEntities(2):
                ref = _classify_surface(model, g, stag)
                _, _, tconn = g.model.mesh.getElements(2, stag)
                for tc in tconn:
                    for tri in np.asarray(tc, dtype=np.int64).reshape(-1, 3):
                        idx = tuple(sorted(int(remap[x]) for x in tri))
                        tri_ref[idx] = ref
        except FemError:
            raise
        except Exception as e:
            raise FemError(f"해석 격자를 만들지 못했습니다: {type(e).__name__}: {str(e)[:200]}") from e
        finally:
            try:
                g.clear()
            except Exception:
                pass
            cadgmsh._CUR["key"] = None            # Gmsh 전역 모델을 덮었으므로 CAD 쪽 캐시를 무효화한다
    return {"p": p, "t": tet, "tri_ref": tri_ref, "gmsh_version": __import__("gmsh").__version__}


def _tet_stats(p: np.ndarray, t: np.ndarray) -> dict[str, float]:
    a, b, c, d = (p[t[:, i]] for i in range(4))
    vol = np.einsum("ij,ij->i", np.cross(b - a, c - a), d - a) / 6.0
    return {"volume_mm3": float(np.abs(vol).sum()), "min_volume_mm3": float(np.abs(vol).min()), "inverted": int((vol < 0).sum())}


# ------------------------------------------------------------------ 풀이
def _comp_array(basis: Any) -> np.ndarray:
    comp = np.zeros(basis.N, dtype=int)
    for c in range(3):
        comp[basis.nodal_dofs[c]] = c
        if getattr(basis, "edge_dofs", None) is not None and basis.edge_dofs.size:
            comp[basis.edge_dofs[c]] = c
    return comp


def _rigid_rank(locs: np.ndarray, comp: np.ndarray, dofs: np.ndarray, scale: float) -> int:
    """고정한 자유도가 막는 강체 운동(이동 3+회전 3)의 수."""
    if dofs.size == 0:
        return 0
    x = locs[:, dofs].T / scale
    c = comp[dofs]
    R = np.zeros((len(dofs), 6))
    for k in range(3):
        R[c == k, k] = 1.0
    # 회전 ω_k: u = ω × x → 성분 c
    rot = [np.array([[0, 0, 0], [0, 0, -1], [0, 1, 0]], float), np.array([[0, 0, 1], [0, 0, 0], [-1, 0, 0]], float), np.array([[0, -1, 0], [1, 0, 0], [0, 0, 0]], float)]
    for k in range(3):
        u = x @ rot[k].T
        R[:, 3 + k] = u[np.arange(len(dofs)), c]
    s = np.linalg.svd(R, compute_uv=False)
    return int((s > 1e-8).sum())


def _validate_material(mt: Material) -> None:
    if not (np.isfinite(mt.e_mpa) and mt.e_mpa > 0):
        raise FemError(f"재료 탄성계수 E={mt.e_mpa!r} MPa는 0보다 큰 유한한 값이어야 합니다")
    if not (np.isfinite(mt.nu) and -1.0 < mt.nu < 0.5):
        raise FemError(f"푸아송비 ν={mt.nu!r}는 -1과 0.5 사이(0.5 제외)여야 합니다")


def _validate(req: PlateRequest) -> None:
    _validate_material(req.material)
    if not req.loads or all(not np.any(np.asarray(l["force_n"], dtype=float)) for l in req.loads):
        raise FemError("하중이 없거나 모두 0입니다")
    if not req.supports and not req.pins:
        raise FemError("지지(구속)가 없습니다")
    valid = face_refs(req.model)
    for item in list(req.loads) + list(req.supports):
        if item["ref"] not in valid:
            raise FemRefError(f"'{item.get('name', '')}'의 면 참조 '{item['ref']}'가 현재 형상({req.model.version})에 없습니다. 사라졌거나 이름이 바뀐 면일 수 있으니 대상을 다시 선택해 주세요. 선택 가능: {', '.join(valid)}")


def solve_plate(req: PlateRequest, run: RunState | None = None) -> dict[str, Any]:
    """구멍 판 선형 탄성 정적 풀이. 결과에 cad_version·격자·평형·반력·응력 복원·지표를 담는다(내부 배열은 '_'로 시작)."""
    from scipy.sparse import diags
    from scipy.sparse.linalg import cg, spsolve
    from skfem import Basis, ElementTetP1, ElementTetP2, ElementVector, DiscreteField, FacetBasis, Functional, LinearForm, MeshTet, asm, BilinearForm
    from skfem.models.elasticity import lame_parameters, linear_elasticity
    run = run or RunState()
    t_all = time.time()
    check_scope(req.model, req.options)
    _validate(req)
    model = req.model
    try:
        run.set("meshing", cad_version=model.version, far_mm=req.far_size_mm, hole_mm=req.hole_size_mm)
        t0 = time.time()
        m = mesh_plate(model, req.pins, req.far_size_mm, req.hole_size_mm, req.transition_mm)
        mesh = MeshTet(m["p"].T.copy(), m["t"].T.copy())
        st = _tet_stats(m["p"], m["t"])
        if st["inverted"] or st["min_volume_mm3"] < 1e-9 * req.far_size_mm ** 3:
            raise FemError(f"퇴화 또는 뒤집힌 요소가 있습니다(뒤집힘 {st['inverted']}개, 최소 부피 {st['min_volume_mm3']:.3g} mm³)")
        exp_v = model.expected_volume
        t_mesh = time.time() - t0
        run.set("solving", nodes=int(m["p"].shape[0]), tets=int(m["t"].shape[0]))
        t0 = time.time()
        el = ElementVector(ElementTetP2())
        basis = Basis(mesh, el)
        lam, mu = lame_parameters(req.material.e_mpa, req.material.nu)
        K = asm(linear_elasticity(lam, mu), basis)
        locs = basis.doflocs
        comp = _comp_array(basis)
        # 경계 면 → 참조 이름
        bf = mesh.boundary_facets()
        fkeys = [tuple(sorted(int(v) for v in mesh.facets[:, i])) for i in bf]
        flab = np.array([m["tri_ref"].get(k, "?") for k in fkeys])
        if (flab == "?").any():
            raise FemError("경계 면 일부를 면 참조에 대응시키지 못했습니다(격자 경계 분류 오류)")
        facets_of = {ref: bf[flab == ref] for ref in np.unique(flab)}

        def facets(ref: str, who: str) -> np.ndarray:
            fs = facets_of.get(ref)
            if fs is None or not len(fs):
                raise FemRefError(f"'{who}'의 면 참조 '{ref}'에 해당하는 해석 격자 면이 없습니다(형상이 바뀌어 사라졌을 수 있습니다)")
            return fs

        f = np.zeros(basis.N)
        applied = []
        for ld in req.loads:
            fs = facets(ld["ref"], ld["name"])
            fb = FacetBasis(mesh, el, facets=fs)
            area = float(Functional(lambda w: 1.0 + 0 * w.x[0]).assemble(fb))
            fx = np.asarray(ld["force_n"], dtype=float)

            @LinearForm
            def traction(v, w, fx=fx, area=area):
                return (fx[0] * v[0] + fx[1] * v[1] + fx[2] * v[2]) / area
            f += asm(traction, fb)
            applied.append({"name": ld["name"], "ref": ld["ref"], "force_n": [float(c) for c in fx], "area_mm2": area, "distribution": "면 전체 균일"})
        fixed = np.zeros(basis.N, dtype=bool)
        sup_dofs: list[tuple[str, np.ndarray]] = []
        sup_info = []
        for sp in req.supports:
            fs = facets(sp["ref"], sp["name"])
            alld = basis.get_dofs(fs).all()
            alld = np.unique(np.asarray(alld).ravel())
            mask = np.zeros(basis.N, dtype=bool)
            for c in range(3):
                if sp["fix"][c]:
                    mask[alld[comp[alld] == c]] = True
            if not mask.any():
                raise FemError(f"지지 '{sp['name']}'에 해당하는 자유도가 없습니다")
            fixed |= mask
            sup_dofs.append((sp["name"], np.nonzero(mask)[0]))
            sup_info.append({"name": sp["name"], "ref": sp["ref"], "fix": list(sp["fix"]), "dofs": int(mask.sum())})
        for pn in req.pins:
            at = np.asarray(pn["at"], dtype=float)
            d = np.linalg.norm(m["p"] - at, axis=1)
            k = int(d.argmin())
            if d[k] > 1e-6:
                raise FemError(f"구속점 '{pn['name']}' 위치에 격자 절점이 없습니다(가장 가까운 절점까지 {d[k]:.3g} mm)")
            mask = np.zeros(basis.N, dtype=bool)
            for c in range(3):
                if pn["fix"][c]:
                    mask[basis.nodal_dofs[c, k]] = True
            fixed |= mask
            sup_dofs.append((pn["name"], np.nonzero(mask)[0]))
            sup_info.append({"name": pn["name"], "ref": None, "at_mm": [float(c) for c in at], "fix": list(pn["fix"]), "dofs": int(mask.sum())})
        D = np.nonzero(fixed)[0]
        extent = float(np.ptp(m["p"], axis=0).max())
        rank = _rigid_rank(locs, comp, D, extent)
        if rank < 6:
            raise FemError(f"구속이 부족합니다: 강체 운동 {6 - rank}개가 남습니다(이동 3·회전 3 중 막지 못한 것). 지지 또는 구속점을 추가하세요")
        u = np.zeros(basis.N)
        free = np.setdiff1d(np.arange(basis.N), D)
        u[free] = spsolve(K[free][:, free].tocsc(), f[free])
        react = K @ u - f
        t_solve = time.time() - t0
        if not np.all(np.isfinite(u)):
            raise FemError("풀이 결과에 유한하지 않은 값이 있습니다")
        free_res = float(np.linalg.norm((K @ u - f)[free]) / (np.linalg.norm(f[free]) or 1.0))
        if free_res > 1e-6:
            raise FemError(f"풀이가 불안정합니다(자유 자유도 잔차 {free_res:.2e})")

        def comp_sum(vec: np.ndarray, sel: np.ndarray | None = None) -> np.ndarray:
            idx = np.arange(basis.N) if sel is None else sel
            return np.array([vec[idx][comp[idx] == c].sum() for c in range(3)])

        def moment(vec: np.ndarray, sel: np.ndarray) -> np.ndarray:
            F3 = np.zeros((len(sel), 3))
            F3[np.arange(len(sel)), comp[sel]] = vec[sel]
            return np.cross(locs[:, sel].T, F3).sum(axis=0)

        allsel = np.arange(basis.N)
        F_app, F_rea = comp_sum(f), comp_sum(react, D)
        M_app, M_rea = moment(f, allsel), moment(react, D)
        norm_f = float(np.linalg.norm(F_app)) or 1.0
        # 모멘트 잔차는 하중 크기 × 판 크기로 정규화(작은 모멘트 합으로 나누면 의미가 없다)
        norm_m = norm_f * extent
        reactions = [{"name": nm, "reaction_N": [float(c) for c in comp_sum(react, ds)]} for nm, ds in sup_dofs]
        # 응력 복원: 요소 응력(P2 변위의 기울기, 요소 안 선형)을 연속 P2 스칼라 공간으로 L2 투영한다
        basis_s = Basis(mesh, ElementTetP2())
        G = basis.interpolate(u).grad                       # (3,3,nel,nqp): G[i,j]=∂u_i/∂x_j
        eps = 0.5 * (G + G.transpose(1, 0, 2, 3))
        tr = eps[0, 0] + eps[1, 1] + eps[2, 2]
        sig = {}
        for (i, j) in ((0, 0), (1, 1), (2, 2), (0, 1), (1, 2), (0, 2)):
            sig[(i, j)] = 2 * mu * eps[i, j] + (lam * tr if i == j else 0.0)
        Mm = asm(BilinearForm(lambda a, b, w: a * b), basis_s)
        Pinv = diags(1.0 / np.asarray(Mm.diagonal()))
        proj = {}
        for key, val in sig.items():
            @LinearForm
            def rhs(v, w, val=val):
                return w["s"] * v
            b = asm(rhs, basis_s, s=DiscreteField(val))
            sol, info = cg(Mm, b, rtol=1e-12, maxiter=1000, M=Pinv)       # 대각 스케일링 CG
            if info != 0:
                raise FemError("응력 복원(투영)이 수렴하지 않았습니다")
            proj[key] = sol
        vloc = basis_s.doflocs
        S = {k: v[:mesh.p.shape[1]] for k, v in proj.items()}       # 꼭짓점 절점 값(P2 스칼라의 절점 자유도가 앞쪽)
        nv = mesh.p.shape[1]
        sx, sy, sz, sxy, syz, sxz = (S[(0, 0)], S[(1, 1)], S[(2, 2)], S[(0, 1)], S[(1, 2)], S[(0, 2)])
        vm = np.sqrt(0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2) + 3 * (sxy ** 2 + syz ** 2 + sxz ** 2))
        T = np.zeros((nv, 3, 3))
        T[:, 0, 0], T[:, 1, 1], T[:, 2, 2] = sx, sy, sz
        T[:, 0, 1] = T[:, 1, 0] = sxy
        T[:, 1, 2] = T[:, 2, 1] = syz
        T[:, 0, 2] = T[:, 2, 0] = sxz
        pr = np.linalg.eigvalsh(T)                                     # 오름차순 주응력
        # 정점 변위(꼭짓점 절점 자유도)
        uvert = np.stack([u[basis.nodal_dofs[c]] for c in range(3)], axis=1)
        res: dict[str, Any] = {
            "schema": SCHEMA, "ok": True, "tools": tool_versions(),
            "cad_version": model.version, "kind": model.kind,
            "model": {"dims": dict(model.dims), "holes": [dict(h) for h in model.holes], "history_len": len(model.history)},
            "mesh": {"far_size_mm": req.far_size_mm, "hole_size_mm": req.hole_size_mm, "transition_mm": req.transition_mm, "order": 2,
                     "nodes": int(nv), "tets": int(m["t"].shape[0]), "dofs": int(basis.N), "min_volume_mm3": st["min_volume_mm3"], "inverted": st["inverted"],
                     "volume_mm3": st["volume_mm3"], "cad_expected_volume_mm3": exp_v,
                     "volume_rel_diff": abs(st["volume_mm3"] - exp_v) / exp_v,
                     "volume_note": "격자는 곡면(구멍)을 평면 삼각형으로 근사하므로 CAD 부피보다 약간 작다(세분화로 줄어든다)",
                     "boundary_facets_by_ref": {k: int(len(v)) for k, v in facets_of.items()}},
            "material": {"name": req.material.name, "E_MPa": req.material.e_mpa, "nu": req.material.nu, "source": req.material.source,
                         "confirmed_by_user": bool(req.material.confirmed), "assumptions": "선형 탄성·등방·작은 변형·정적"},
            "loads": applied, "supports": sup_info, "reactions": reactions,
            "equilibrium": {"applied_N": [float(c) for c in F_app], "reaction_N": [float(c) for c in F_rea],
                            "residual_N": [float(a + b) for a, b in zip(F_app, F_rea)],
                            "residual_rel": float(np.linalg.norm(F_app + F_rea) / norm_f),
                            "moment_applied_Nmm": [float(c) for c in M_app], "moment_reaction_Nmm": [float(c) for c in M_rea],
                            "moment_residual_Nmm": [float(a + b) for a, b in zip(M_app, M_rea)],
                            "moment_residual_rel": float(np.linalg.norm(M_app + M_rea) / norm_m),
                            "moment_note": "모멘트는 원점 기준. 잔차는 '하중 크기×판 최대 치수'로 나눈 상대값",
                            "free_dof_residual_rel": free_res,
                            "pin_reaction_max_rel": float(max((np.linalg.norm(r["reaction_N"]) for r, pn in zip(reactions[len(req.supports):], req.pins)), default=0.0) / norm_f)},
            "stress_recovery": "요소 응력(P2 변위의 기울기)을 연속 P2 공간으로 L2 투영한 꼭짓점 값. 날카로운 점·모서리에서의 피크 값은 정확도 증거로 쓰지 않는다",
            "stress_summary": {"vm_max_MPa": float(vm.max()), "vm_max_note": "복원 응력의 최댓값(구멍 가장자리 근처). 정확도 증거가 아니라 참고값",
                               "principal_max_MPa": float(pr[:, 2].max()), "principal_min_MPa": float(pr[:, 0].min())},
            "timing_s": {"mesh": round(t_mesh, 3), "solve": round(t_solve, 3), "total": round(time.time() - t_all, 3)},
            "notes": list(req.notes),
            "_p": m["p"], "_tet": m["t"], "_tri_ref": m["tri_ref"], "_basis": basis, "_u": u, "_uvert": uvert,
            "_vm": vm, "_pr": pr, "_T": T, "_facets_of": facets_of, "_mesh": mesh, "_comp": comp, "_G": G, "_lam": lam, "_mu": mu,
            "_basis_s": basis_s, "_proj": proj,
        }
        run.set("done", seconds=res["timing_s"]["total"])
        res["run_log"] = run.log
        return res
    except Exception as e:
        run.set("failed", reason=f"{type(e).__name__}: {e}")
        if isinstance(e, FemError):
            raise
        raise FemError(f"{type(e).__name__}: {e}") from e


# ------------------------------------------------------------------ 지표(수렴하는 양)
def end_face_mean_ux(res: dict[str, Any], ref: str = "edge.x1") -> float:
    """끝면 평균 x 변위(면 적분/면적, mm). 격자가 바뀌어도 같은 정의."""
    from skfem import FacetBasis, Functional
    basis, mesh = res["_basis"], res["_mesh"]
    fb = FacetBasis(mesh, basis.elem, facets=res["_facets_of"][ref])
    ux = fb.interpolate(res["_u"])
    area = float(Functional(lambda w: 1.0 + 0 * w.x[0]).assemble(fb))
    return float(Functional(lambda w: w["u"][0]).assemble(fb, u=ux) / area)


def band_mean_stress(res: dict[str, Any], comp: tuple[int, int], x_lo: float, x_hi: float) -> float:
    """x_lo<=x<=x_hi 띠 안 체적 평균 응력 성분(MPa). 가중치는 적분점 위치로 정한다(띠 경계에서 O(h) 영향)."""
    from skfem import DiscreteField, Functional
    basis = res["_basis"]
    G, lam, mu = res["_G"], res["_lam"], res["_mu"]
    eps = 0.5 * (G + G.transpose(1, 0, 2, 3))
    i, j = comp
    s = 2 * mu * eps[i, j] + (lam * (eps[0, 0] + eps[1, 1] + eps[2, 2]) if i == j else 0.0)
    X = basis.global_coordinates()
    w = ((X[0] >= x_lo) & (X[0] <= x_hi)).astype(float)
    num = float(Functional(lambda q: q["w"] * q["s"]).assemble(basis, w=DiscreteField(w), s=DiscreteField(s)))
    den = float(Functional(lambda q: q["w"]).assemble(basis, w=DiscreteField(w)))
    if den <= 0:
        raise FemError("띠 안에 적분점이 없습니다")
    return num / den


def global_mean_sigma_xx(res: dict[str, Any]) -> float:
    """판 전체 체적 평균 σxx. 평형상 (끝면 합력×길이)/체적과 같아야 하는 항등식 점검용(격자 체적 기준)."""
    return band_mean_stress(res, (0, 0), -1e9, 1e9)


def hole_edge_hoop_stress(res: dict[str, Any], hole_index: int = 1, theta_deg: float = 90.0) -> dict[str, Any]:
    """구멍 벽 위 θ(구멍 중심에서 +x축 기준)에서 접선 방향(후프) 응력(MPa). 구멍 벽의 매끈한 곡선 위 한 방향이며 격자 꼭짓점이 아니라 선형 회귀로 구한다.
    복원 응력 텐서(꼭짓점 값)를 벽 절점마다 접선 방향으로 투영하고, θ±창 안 절점들(두께 방향 모두)의 값을 θ에 대한 직선으로 맞춰 θ에서 평가한다.
    θ=90°와 270°(하중 방향에 수직한 단면의 양쪽)를 평균한다. 점·모서리 특이점 값이 아니다."""
    model = res["model"]
    h = model["holes"][hole_index - 1]
    cx, cy, r = h["x"], h["y"], h["d"] / 2
    p, T = res["_p"], res["_T"]
    ref = f"hole.{hole_index}.wall"
    nodes = np.unique(np.concatenate([np.asarray(sorted(k)) for k, v in res["_tri_ref"].items() if v == ref]))
    ang = np.degrees(np.arctan2(p[nodes, 1] - cy, p[nodes, 0] - cx))
    th = np.radians(ang)
    tvec = np.stack([-np.sin(th), np.cos(th), np.zeros_like(th)], axis=1)
    hoop = np.einsum("ni,nij,nj->n", tvec, T[nodes], tvec)
    wall_h = res["mesh"]["hole_size_mm"]
    win = max(2.5 * wall_h / r, 1e-3)               # 라디안: 벽 격자 크기의 2.5배에 해당하는 각도 창
    vals = []
    for c in (theta_deg, theta_deg + 180.0):
        d = (ang - c + 180.0) % 360.0 - 180.0
        sel = np.abs(np.radians(d)) <= win
        if sel.sum() < 4:
            raise FemError(f"구멍 {hole_index} 벽 θ={c:g}° 근처 절점이 부족합니다({int(sel.sum())}개)")
        A = np.stack([np.ones(sel.sum()), d[sel]], axis=1)
        coef, *_ = np.linalg.lstsq(A, hoop[sel], rcond=None)
        vals.append(float(coef[0]))
    return {"value_MPa": float(np.mean(vals)), "two_sides_MPa": vals, "window_rad": float(win), "nodes_used": int(sel.sum()),
            "definition": f"구멍 {hole_index} 벽, θ={theta_deg:g}°·{theta_deg + 180:g}°, 접선(후프) 응력, 복원 응력 꼭짓점 값의 θ 직선 회귀, 두께 방향 평균"}


# ------------------------------------------------------------------ 기준 해
def kt_net_pilkey(d_over_w: float) -> float:
    """유한 폭 판 가운데 원형 구멍, 균일 인장의 응력집중계수(순단면 공칭응력 기준).
    Kt = 3.000 − 3.140(d/W) + 3.667(d/W)² − 1.527(d/W)³, σ_nom = P/((W−d)t), σ_max = Kt·σ_nom.
    출처: Pilkey, Formulas for Stress, Strain, and Structural Matrices 2판의 도표 근사식을 인용한 2차 자료(amesweb 계산기 설명)에서 확인.
    원문(Peterson/Pilkey) 대조는 하지 않았다. 조건: 평면응력 근사(얇은 판), 구멍이 판 중앙, 판 길이가 폭에 비해 충분히 김, 끝에서 균일 인장, 0≤d/W<1."""
    if not 0.0 <= d_over_w < 1.0:
        raise FemError("d/W는 0 이상 1 미만이어야 합니다")
    x = d_over_w
    return 3.000 - 3.140 * x + 3.667 * x ** 2 - 1.527 * x ** 3


def uniform_tension_reference(model: cad.CadModel, material: Material, force_n: float) -> dict[str, float]:
    """구멍 없는 판 균일 인장 해석해(σ=P/(W t), ε=σ/E, 끝면 신장 δ=εL). 구멍이 있으면 쓰지 않는다."""
    if model.holes:
        raise FemError("구멍이 있는 판에 구멍 없는 판의 해석해를 쓸 수 없습니다")
    lx, ly, t = model.dims["lx"], model.dims["ly"], model.dims["thickness"]
    sig = force_n / (ly * t)
    return {"sigma_xx_MPa": sig, "end_ux_mm": sig / material.e_mpa * lx, "eps_x": sig / material.e_mpa}


def hole_plate_reference(model: cad.CadModel, force_n: float, hole_index: int = 1) -> dict[str, Any]:
    """구멍 하나가 판 중앙에 있는 구멍 판의 기준량. 조건이 맞지 않으면 'applicable': False와 이유를 돌려주며 값을 만들지 않는다."""
    lx, ly, t = model.dims["lx"], model.dims["ly"], model.dims["thickness"]
    why = []
    if len(model.holes) != 1:
        why.append("구멍이 정확히 하나여야 함")
    else:
        h = model.holes[0]
        if abs(h["x"] - lx / 2) > 1e-6 or abs(h["y"] - ly / 2) > 1e-6:
            why.append("구멍이 판 중앙이어야 함")
        if lx < 2.0 * ly:
            why.append("판 길이가 폭의 2배 이상이어야 함(끝 조건 영향 분리)")
        if h["d"] / ly > 0.6:
            why.append("d/W가 0.6 이하여야 함(이 시험에서 확인한 범위)")
    if why:
        return {"applicable": False, "reasons": why}
    d = model.holes[0]["d"]
    x = d / ly
    sig_net = force_n / ((ly - d) * t)
    sig_gross = force_n / (ly * t)
    kt = kt_net_pilkey(x)
    return {"applicable": True, "d_over_w": x, "Kt_net": kt, "sigma_net_MPa": sig_net, "sigma_gross_MPa": sig_gross, "sigma_max_ref_MPa": kt * sig_net,
            "formula": "Kt_net = 3.000 − 3.140(d/W) + 3.667(d/W)² − 1.527(d/W)³ (2차 자료 인용, 원문 대조 미수행)",
            "conditions": "유한 폭 판·중앙 원형 구멍·끝에서 균일 인장·평면응력 근사(얇은 판)·순단면 공칭응력 σ_net=P/((W−d)t)·선형 탄성"}


# ------------------------------------------------------------------ 격자 수렴
def convergence_study(model: cad.CadModel, material: PlateMaterial, force_n: float, base_far_mm: float, base_hole_mm: float,
                      levels: int = 3, ratio: float = 0.5, transition_mm: float = 30.0, band: tuple[float, float] | None = None, refine_far: bool = False,
                      on_level: Any = None) -> dict[str, Any]:
    """구멍 벽 격자 크기(refine_far=True면 먼 곳 크기도)를 ratio배씩 줄이며 같은 문제를 푼다. 같은 CAD 버전에서 수렴하는 양만 표로 만든다.
    양: ① 끝면 평균 신장 ux ② 먼 영역(하중 끝 쪽 띠) 평균 σxx ③ 구멍 벽 θ=90° 후프 응력(복원, 회귀) ④ 판 전체 체적 평균 σxx.
    관찰 차수는 마지막 세 단계에서 p = ln((q1−q2)/(q2−q3))/ln(1/ratio) (단조 수렴일 때만)."""
    if levels < 3:
        raise FemError("수렴 표는 격자 3단계 이상이 필요합니다")
    lx = model.dims["lx"]
    lo, hi = band if band else (0.75 * lx, lx)
    rows = []
    for k in range(levels):
        s = ratio ** k
        far = base_far_mm if not refine_far else base_far_mm * s
        req = tension_request(model, material, force_n, far, base_hole_mm * s, transition_mm)
        r = solve_plate(req)
        row: dict[str, Any] = {"level": k + 1, "far_mm": far, "hole_mm": base_hole_mm * s, "tets": r["mesh"]["tets"], "dofs": r["mesh"]["dofs"],
                               "end_ux_mm": end_face_mean_ux(r), "far_sigma_xx_MPa": band_mean_stress(r, (0, 0), lo, hi),
                               "global_sigma_xx_MPa": global_mean_sigma_xx(r),
                               "force_residual_rel": r["equilibrium"]["residual_rel"], "moment_residual_rel": r["equilibrium"]["moment_residual_rel"],
                               "volume_rel_diff": r["mesh"]["volume_rel_diff"], "solve_s": r["timing_s"]["total"]}
        if model.holes:
            hh = hole_edge_hoop_stress(r)
            row["hoop_90_MPa"] = hh["value_MPa"]
            row["hoop_90_sides_MPa"] = hh["two_sides_MPa"]
        rows.append(row)
        if on_level:
            on_level(row, r)
    out: dict[str, Any] = {"cad_version": model.version, "force_N": force_n, "ratio": ratio, "far_band_x_mm": [lo, hi], "rows": rows, "quantities": {}}
    keys = ["end_ux_mm", "far_sigma_xx_MPa", "global_sigma_xx_MPa"] + (["hoop_90_MPa"] if model.holes else [])
    for q in keys:
        v = [r_[q] for r_ in rows]
        d1, d2 = v[-2] - v[-3], v[-1] - v[-2]
        info: dict[str, Any] = {"values": v, "last_change_rel": abs(v[-1] - v[-2]) / abs(v[-1]) if v[-1] else None}
        if d1 * d2 > 0 and abs(d2) < abs(d1):
            p = math.log(abs(d1) / abs(d2)) / math.log(1 / ratio)
            info["observed_order"] = p
            info["richardson_extrapolated"] = v[-1] + d2 / (2 ** p - 1) if p > 0 else None
            info["monotone"] = True
        else:
            info["observed_order"] = None
            info["richardson_extrapolated"] = None
            info["monotone"] = bool(d1 * d2 > 0)
            info["note"] = "마지막 세 단계가 단조롭게 줄어들지 않아 차수·외삽을 계산하지 않음"
        out["quantities"][q] = info
    return out


# ------------------------------------------------------------------ 다른 d/W 기준 비교(판정 기준은 결과를 보기 전에 docs/femplate_hole_plate.md에 먼저 적었다)
PREREG_CRITERIA = {
    "M1_equilibrium_max": 1e-9,               # 모든 단계 힘·모멘트 잔차
    "M2_end_ux_last_change_max": 1e-3,        # 끝면 신장 마지막 두 단계 상대 변화
    "M3_hoop_last_change_max": 2e-2,           # 후프 응력 마지막 두 단계 상대 변화(+ 마지막 세 단계 단조)
    "M3_order_range": (0.8, 3.0),              # 후프 응력 관찰 차수
    "M5_global_identity_max": 1e-3,            # 체적 평균 σxx 항등식 상대 차이
    "M6_reference_investigate_above": 5e-2,    # 기준식 편차(판정 아님): 이 값을 넘으면 '조사 대상' 표시
}


def evaluate_prereg(conv: Mapping[str, Any], ref: Mapping[str, Any] | None, model: cad.CadModel, force_n: float) -> dict[str, Any]:
    """미리 적어 둔 기준(PREREG_CRITERIA)으로 수렴·평형 지표를 판정하고, 기준식 편차는 보고만 한다."""
    c = PREREG_CRITERIA
    rows, q = conv["rows"], conv["quantities"]
    m1 = max(max(r["force_residual_rel"], r["moment_residual_rel"]) for r in rows)
    m2 = q["end_ux_mm"]["last_change_rel"]
    h = q["hoop_90_MPa"]
    m3c = h["last_change_rel"]
    order = h.get("observed_order")
    gm = q["global_sigma_xx_MPa"]["values"][-1]
    m5 = abs(gm - force_n * model.dims["lx"] / (model.expected_volume * (1.0 - rows[-1]["volume_rel_diff"]))) / gm
    lo, hi = c["M3_order_range"]
    out: dict[str, Any] = {
        "M1_equilibrium": {"value": m1, "limit": c["M1_equilibrium_max"], "pass": bool(m1 <= c["M1_equilibrium_max"])},
        "M2_end_ux_last_change": {"value": m2, "limit": c["M2_end_ux_last_change_max"], "pass": bool(m2 is not None and m2 <= c["M2_end_ux_last_change_max"])},
        "M3_hoop_convergence": {"monotone": bool(h["monotone"]), "last_change": m3c, "limit": c["M3_hoop_last_change_max"], "order": order, "order_range": [lo, hi],
                                "pass": bool(h["monotone"] and m3c is not None and m3c <= c["M3_hoop_last_change_max"] and order is not None and lo <= order <= hi)},
        "M5_global_identity": {"value": m5, "limit": c["M5_global_identity_max"], "pass": bool(m5 <= c["M5_global_identity_max"])},
    }
    last = h["values"][-1]
    if ref and ref.get("applicable"):
        dev = last / ref["sigma_max_ref_MPa"] - 1.0
        out["M6_reference"] = {"judged": False, "label": "보조 비교값·원문 미대조", "hoop_last_MPa": last, "ref_net_MPa": ref["sigma_max_ref_MPa"], "dev_net_rel": dev,
                               "ref_if_gross_definition_MPa": ref["Kt_net"] * ref["sigma_gross_MPa"], "dev_if_gross_rel": last / (ref["Kt_net"] * ref["sigma_gross_MPa"]) - 1.0,
                               "investigate": bool(abs(dev) > c["M6_reference_investigate_above"]), "investigate_above": c["M6_reference_investigate_above"]}
    else:
        out["M6_reference"] = {"judged": False, "applicable": False, "reasons": (ref or {}).get("reasons")}
    out["judged_all_pass"] = all(out[k]["pass"] for k in ("M1_equilibrium", "M2_end_ux_last_change", "M3_hoop_convergence", "M5_global_identity"))
    return out


def reference_study(d_over_w: list[float], material: PlateMaterial, force_n: float = 10000.0, levels: int = 4, lx: float = 200.0, ly: float = 100.0, t: float = 4.0,
                    base_far_mm: float = 10.0, base_hole_mm: float = 2.0, transition_mm: float = 15.0, on_case: Any = None) -> dict[str, Any]:
    """여러 d/W에서 같은 방식의 격자 수렴·기준 비교·사전 기준 판정을 한다(구멍 하나·판 중앙, 형상 버전은 case마다 따로 기록)."""
    cases = []
    for x in d_over_w:
        d = x * ly
        model = cad.CadModel("plate", {"lx": lx, "ly": ly, "thickness": t}, [{"d": d, "x": lx / 2, "y": ly / 2}], [], None, [])
        conv = convergence_study(model, material, force_n, base_far_mm, base_hole_mm, levels=levels, transition_mm=transition_mm, band=(0.75 * lx, lx))
        ref = hole_plate_reference(model, force_n)
        case = {"d_over_w": x, "d_mm": d, "cad_version": model.version, "convergence": conv, "reference": ref, "prereg": evaluate_prereg(conv, ref, model, force_n)}
        cases.append(case)
        if on_case:
            on_case(case)
    return {"criteria": {k: (list(v) if isinstance(v, tuple) else v) for k, v in PREREG_CRITERIA.items()}, "force_N": force_n, "cases": cases,
            "note": "M6(기준식 편차)은 판정하지 않는 보조 비교값이며 원문 미대조. 허용 오차는 정하지 않았다."}


# ------------------------------------------------------------------ 표시 메시 매핑
def _view_to_cad(kind: str, p: tuple[float, float, float]) -> tuple[float, float, float]:
    # cad.to_view(plate): (x,y,z) -> (X=x, Y=z, Z=y). 역변환은 (X,Y,Z) -> (x=X, y=Z, z=Y)
    return (p[0], p[2], p[1]) if kind == "plate" else (p[2], p[1], p[0])


def map_to_display(res: dict[str, Any], tess: Mapping[str, Any], disp_scale: float = 1.0) -> dict[str, Any]:
    """해석 결과를 표시 메시(cad.tessellate 결과)의 정점·면에 같은 순서로 매핑한다. 형상 버전이 다르면 거절한다.
    면(ref)마다 그 면에 속한 해석 격자 절점만 후보로 쓰고, 정점에서 가까운 3개 절점의 역거리 가중 평균을 쓴다(정점이 절점과 겹치면 그 값).
    반환 면 배열은 tess['faces']와 같은 순서이며 'u'(화면 좌표 변위 mm, 정점당 3개)·'vm'·'p1'(최대 주응력)·'dist'(가장 가까운 절점까지 mm)을 가진다."""
    from scipy.spatial import cKDTree
    if tess.get("version") != res["cad_version"]:
        raise FemError(f"표시 메시 형상 버전({tess.get('version')})과 해석 결과 형상 버전({res['cad_version']})이 다릅니다. 현재 형상의 결과가 아니므로 매핑하지 않습니다")
    p, uvert, vm, pr = res["_p"], res["_uvert"], res["_vm"], res["_pr"][:, 2]
    by_ref: dict[str, set[int]] = {}
    for k, v in res["_tri_ref"].items():
        by_ref.setdefault(v, set()).update(k)
    trees = {ref: (np.array(sorted(ids)), cKDTree(p[sorted(ids)])) for ref, ids in by_ref.items()}
    allids = np.arange(len(p))
    alltree = cKDTree(p)
    faces = []
    maxd = 0.0
    for fc in tess["faces"]:
        pos = np.asarray(fc["pos"], dtype=float).reshape(-1, 3)
        cadp = np.array([_view_to_cad(tess["kind"], tuple(q)) for q in pos])
        ids, tree = trees.get(fc["ref"], (allids, alltree))
        dd, ii = tree.query(cadp, k=min(3, len(ids)))
        dd, ii = np.atleast_2d(dd.T).T if dd.ndim == 1 else dd, ii
        if dd.ndim == 1:
            dd, ii = dd[:, None], ii[:, None]
        w = 1.0 / np.maximum(dd, 1e-9)
        w = w / w.sum(axis=1, keepdims=True)
        nid = ids[ii]
        uc = np.einsum("nk,nkc->nc", w, uvert[nid])
        uview = np.array([cad.to_view(tess["kind"], tuple(q * disp_scale)) for q in uc])
        faces.append({"id": fc["id"], "ref": fc["ref"], "u": [round(float(c), 9) for c in uview.ravel()],
                      "vm": [round(float(c), 6) for c in np.einsum("nk,nk->n", w, vm[nid])],
                      "p1": [round(float(c), 6) for c in np.einsum("nk,nk->n", w, pr[nid])],
                      "dist": [round(float(c), 6) for c in dd[:, 0]]})
        maxd = max(maxd, float(dd[:, 0].max()))
    return {"version": res["cad_version"], "mesh_version": tess["version"], "frame": "view(X=길이, Y=위, Z=폭) mm", "faces": faces,
            "fields": {"u": "변위 mm(화면 좌표, 정점당 3개)", "vm": "von Mises MPa(복원 응력)", "p1": "최대 주응력 MPa(복원 응력)"},
            "max_nearest_node_distance_mm": maxd,
            "mapping": "면 참조별 해석 격자 절점 3개의 역거리 가중 평균(표시용, 요소 보간이 아님)",
            "vm_range_MPa": [float(vm.min()), float(vm.max())]}


# ------------------------------------------------------------------ 근거 카드
def evidence_card(res: dict[str, Any], verification: Mapping[str, Any] | None = None, rebind: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """chat.evidence_card와 같은 키(result·conditions·method·check·detail·status)를 가진 구조 데이터."""
    mat = res["material"]
    mesh = res["mesh"]
    eq = res["equilibrium"]
    loads = "; ".join(f"{l['name']}: {l['ref']}에 ({', '.join(f'{c:g}' for c in l['force_n'])}) N {l['distribution']}" for l in res["loads"])
    sups = "; ".join(f"{s['name']}({s['ref'] or '점 ' + ', '.join(f'{c:g}' for c in s['at_mm'])}, 고정 {''.join(a for a, b in zip('xyz', s['fix']) if b) or '없음'})" for s in res["supports"])
    src_flag = "사용자 확정" if mat["confirmed_by_user"] else "기본 후보(확인 안 됨)"
    sev = verification or {}
    acc = "미검증: 기준 비교·격자 수렴이 이 결과에 연결되어 있지 않음"
    if sev:
        acc = (f"기준 비교·격자 수렴 {sev.get('levels', '?')}단계 수행(형상 {sev.get('cad_version')}): " + str(sev.get("summary", "")) + " — 허용 오차는 정하지 않았으므로 편차만 보고하며 합격 판정이 아님")
    card = {
        "result": f"최대 변위 {float(np.abs(res['_uvert']).max()):.5g} mm · 복원 von Mises 최대 {res['stress_summary']['vm_max_MPa']:.5g} MPa(구멍 가장자리 근처, 참고값) · 형상 {res['cad_version']}",
        "conditions": f"{loads} · 구속 {sups} · 재료 {mat['name']} E={mat['E_MPa']:g} MPa ν={mat['nu']:g} [{src_flag}]",
        "method": f"3D 사면체 2차 요소 선형 탄성 정적(작은 변형·등방) · Gmsh {res['tools']['gmsh']} + scikit-fem {res['tools']['scikit-fem']} · 격자 {mesh['tets']} 사면체 · 구멍 벽 {mesh['hole_size_mm']:g} mm / 먼 곳 {mesh['far_size_mm']:g} mm",
        "check": ("재료 값은 기본 후보이며 확인되지 않았습니다. " if not mat["confirmed_by_user"] else "") + "지원 범위: 선형 탄성·정적·작은 변형·등방. 비선형·큰 변형·이방성·접촉은 거절합니다. 3D 얇은 판의 평면응력 근사이며 실측과 비교하지 않았습니다.",
        "detail": {
            "cad_version": res["cad_version"], "model": res["model"], "mesh": mesh, "material": mat, "loads": res["loads"], "supports": res["supports"],
            "equilibrium": {k: eq[k] for k in ("residual_rel", "moment_residual_rel", "free_dof_residual_rel", "pin_reaction_max_rel")},
            "stress_recovery": res["stress_recovery"], "tools": res["tools"], "verification": dict(sev) if sev else None, "ref_rebind": dict(rebind) if rebind else None,
            "limits": ["선형 탄성·정적·작은 변형·등방 재료만", "구멍 판(관통 구멍, 포켓·단차·모따기·필렛 없음)", "단일 하중 방향 균일 면 하중", "점·모서리 특이점의 최대 응력은 정확도 근거로 쓰지 않음", "재료 값은 사용자 확정 또는 기본 후보를 구분하며 실측 재료 성적이 아님"],
        },
        "status": {
            "형상 생성": f"CAD 버전 {res['cad_version']}에서 해석 격자 생성(격자 부피 차이 {mesh['volume_rel_diff']:.2e})",
            "해석 지원": "지원(구멍 판 3D 선형 탄성 정적)",
            "계산 성공": f"성공(힘 평형 잔차 {eq['residual_rel']:.1e}, 모멘트 잔차 {eq['moment_residual_rel']:.1e})",
            "정확도 검증": acc,
            "현실 검증": "미수행(실측·시험 데이터와 비교하지 않음)",
        },
    }
    return card


def verification_summary(conv: Mapping[str, Any], ref: Mapping[str, Any] | None) -> dict[str, Any]:
    q = conv["quantities"]
    parts = []
    if "hoop_90_MPa" in q:
        hv = q["hoop_90_MPa"]["values"][-1]
        parts.append(f"구멍 벽 θ=90° 후프 응력 마지막 단계 {hv:.4g} MPa")
        if ref and ref.get("applicable"):
            parts.append(f"기준식 σmax={ref['sigma_max_ref_MPa']:.4g} MPa(Kt={ref['Kt_net']:.4g}) 대비 {100 * (hv - ref['sigma_max_ref_MPa']) / ref['sigma_max_ref_MPa']:+.2f}%")
    parts.append("끝면 신장 마지막 두 단계 변화 " + (f"{100 * q['end_ux_mm']['last_change_rel']:.3g}%" if q["end_ux_mm"]["last_change_rel"] is not None else "-"))
    return {"cad_version": conv["cad_version"], "levels": len(conv["rows"]), "summary": "; ".join(parts), "reference": ref}


def result_json(res: Mapping[str, Any]) -> dict[str, Any]:
    """저장용(내부 배열 제외) 결과."""
    return {k: v for k, v in res.items() if not k.startswith("_")}


def sha256_of(obj: Any) -> str:
    import json
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()

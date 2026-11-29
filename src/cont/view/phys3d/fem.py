"""일반 형상 FEM 경로(첫 범위: 선형 탄성 정적, 작은 변형, 등방 재료).

선정한 공개 소프트웨어 경로(근거는 docs/physics_roadmap.md):
  · gmsh(GPLv2+, pip 설치, Windows·Linux·macOS, Python API, OpenCASCADE 커널로 STEP 읽기·사면체 격자)
  · scikit-fem(BSD-3, 순수 Python, 2차 사면체 요소, SciPy 희소 직접 풀이)
CAD 솔리드(STEP)에서 격자를 만들므로 화면 표시 메시와는 별개의 '해석 격자'이며 같은 형상 버전(sha)에 연결한다.

공통 계약(상용 도구를 나중에 같은 형식으로 붙일 수 있게 요청·진행 상태·결과 형식만 고정한다. 상용 연동은 구현하지 않는다):
  SolveRequest → run_state 기록(queued/meshing/solving/done/failed + 사유·로그) → SolveResult(변위·반력·평형·격자·가정).
길이 mm, 힘 N, 응력 MPa(=N/mm²), 탄성계수 MPa. 좌표는 STEP(CAD) 좌표를 그대로 쓴다.
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np

SCHEMA = "cont.fem.solve/0.1"


class FemError(RuntimeError):
    pass


def available() -> bool:
    try:
        import gmsh  # noqa: F401
        import skfem  # noqa: F401
        return True
    except Exception:
        return False


def tool_versions() -> dict[str, str]:
    import gmsh
    import scipy
    import skfem
    return {"gmsh": gmsh.__version__, "scikit-fem": skfem.__version__, "numpy": np.__version__, "scipy": scipy.__version__,
            "licenses": "gmsh GPLv2+ / scikit-fem BSD-3-Clause / numpy·scipy BSD"}


@dataclass
class Material:
    name: str
    e_mpa: float
    nu: float
    source: str                      # 값의 출처(사용자 확정/기본 제안값/자료명). 이름만으로 물성을 정하지 않는다.


@dataclass
class SolveRequest:
    step_path: str
    material: Material
    mesh_size_mm: float
    # 지지: [{"name","test":f(x,y,z)->bool 배열, "fix":(ux,uy,uz) 각 bool}] — 좌표 조건으로 고른 절점 집합
    supports: list[dict[str, Any]]
    # 하중: [{"name","force_n":(fx,fy,fz),"region":f(x,y,z)->가중치(>=0)}] 표면에 퍼뜨린 합력(점하중 특이성 회피)
    loads: list[dict[str, Any]]
    order: int = 2                   # 요소 차수(2=2차 사면체)
    notes: list[str] = field(default_factory=list)


@dataclass
class RunState:
    log: list[dict[str, Any]] = field(default_factory=list)

    def set(self, state: str, **kw: Any) -> None:
        self.log.append({"t": time.strftime("%H:%M:%S"), "state": state, **kw})


def mesh_step(step_path: str, size_mm: float, order: int = 1) -> dict[str, Any]:
    """STEP을 gmsh(OpenCASCADE)로 읽어 사면체 격자를 만든다. 1차 요소 연결표를 돌려준다(2차는 scikit-fem이 만든다)."""
    import gmsh
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("part")
        gmsh.model.occ.importShapes(str(step_path))
        gmsh.model.occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMin", size_mm * 0.5)
        gmsh.option.setNumber("Mesh.MeshSizeMax", size_mm)
        gmsh.model.mesh.generate(3)
        tags, coords, _ = gmsh.model.mesh.getNodes()
        _, _, conn = gmsh.model.mesh.getElements(3)
        if not len(conn):
            raise FemError("격자 생성 결과에 사면체가 없습니다")
        etags = np.asarray(conn[0], dtype=np.int64).reshape(-1, 4)
        idx = {int(t): i for i, t in enumerate(tags)}
        t = np.vectorize(idx.get)(etags)
        p = np.asarray(coords, dtype=float).reshape(-1, 3)
        return {"p": p, "t": t, "n_nodes": len(p), "n_tets": len(t)}
    finally:
        gmsh.finalize()


def _tet_quality(p: np.ndarray, t: np.ndarray) -> dict[str, float]:
    a, b, c, d = (p[t[:, i]] for i in range(4))
    vol = np.einsum("ij,ij->i", np.cross(b - a, c - a), d - a) / 6.0
    return {"min_volume_mm3": float(np.abs(vol).min()), "total_volume_mm3": float(np.abs(vol).sum()), "inverted": int((vol < 0).sum())}


def _validate_request(req: SolveRequest) -> None:
    mt = req.material
    if not (np.isfinite(mt.e_mpa) and mt.e_mpa > 0):
        raise FemError(f"재료 탄성계수 E={mt.e_mpa!r} MPa는 0보다 큰 유한한 값이어야 합니다")
    if not (np.isfinite(mt.nu) and -1.0 < mt.nu < 0.5):
        raise FemError(f"푸아송비 ν={mt.nu!r}는 -1과 0.5 사이(0.5 제외)여야 합니다")
    if not (np.isfinite(req.mesh_size_mm) and req.mesh_size_mm > 0):
        raise FemError(f"격자 크기 {req.mesh_size_mm!r} mm가 올바르지 않습니다")
    if req.order not in (1, 2):
        raise FemError("요소 차수는 1 또는 2만 지원합니다")
    if not req.loads or all(not np.any(np.asarray(l["force_n"], dtype=float)) for l in req.loads):
        raise FemError("하중이 없거나 모두 0입니다")
    if not req.supports:
        raise FemError("지지(구속)가 없습니다")


def _moment(vec: np.ndarray, basis: Any) -> np.ndarray:
    """절점 힘 벡터 vec(자유도 배열)의 원점 기준 모멘트 합."""
    M = np.zeros(3)
    for arr in (basis.nodal_dofs, getattr(basis, "edge_dofs", np.zeros((3, 0), dtype=int))):
        if arr.size:
            pos = basis.doflocs[:, arr[0]].T
            M += np.cross(pos, vec[arr].T).sum(axis=0)
    return M


def solve(req: SolveRequest, run: RunState | None = None) -> dict[str, Any]:
    """선형 탄성 정적 문제를 푼다. 실패하면 사유를 담은 FemError. 결과에 반력·힘 평형·가정을 같이 기록한다."""
    from skfem import Basis, ElementTetP1, ElementTetP2, ElementVector, DiscreteField, FacetBasis, Functional, LinearForm, MeshTet, asm
    from skfem.models.elasticity import lame_parameters, linear_elasticity
    run = run or RunState()
    t_all = time.time()
    _validate_request(req)
    try:
        run.set("meshing", size_mm=req.mesh_size_mm)
        t0 = time.time()
        m = mesh_step(req.step_path, req.mesh_size_mm)
        mesh = MeshTet(m["p"].T.copy(), m["t"].T.copy())
        q = _tet_quality(m["p"], m["t"])
        t_mesh = time.time() - t0
        if q["inverted"] or q["min_volume_mm3"] < 1e-9 * req.mesh_size_mm ** 3:
            raise FemError(f"퇴화 또는 뒤집힌 요소가 있습니다(뒤집힘 {q['inverted']}개, 최소 부피 {q['min_volume_mm3']:.3g} mm³)")
        run.set("solving", nodes=m["n_nodes"], tets=m["n_tets"], order=req.order)
        t0 = time.time()
        el = ElementVector(ElementTetP2() if req.order == 2 else ElementTetP1())
        basis = Basis(mesh, el)
        lam, mu = lame_parameters(req.material.e_mpa, req.material.nu)
        K = asm(linear_elasticity(lam, mu), basis)
        # 하중: 윗표면 등 영역 가중치를 경계 면 전체에 적분해 합력이 정확히 요구값이 되게 정규화한다
        f = np.zeros(basis.N)
        fb = FacetBasis(mesh, el, facets=mesh.boundary_facets())
        applied = []
        for ld in req.loads:
            w = ld["region"]
            fx = np.asarray(ld["force_n"], dtype=float)
            X = np.asarray(fb.global_coordinates())
            wq = np.asarray(w(X[0], X[1], X[2]), dtype=float)
            norm = float(Functional(lambda wk: wk["w"]).assemble(fb, w=DiscreteField(wq)))
            if norm <= 0:
                raise FemError(f"하중 '{ld['name']}'의 작용 영역에 경계 면이 없습니다(영역 조건을 확인하세요)")

            @LinearForm
            def traction(v, wk, fx=fx, norm=norm):
                return wk["w"] / norm * (fx[0] * v.value[0] + fx[1] * v.value[1] + fx[2] * v.value[2])
            f += asm(traction, fb, w=DiscreteField(wq))
            applied.append({"name": ld["name"], "force_n": [float(c) for c in fx], "region_area_weight": norm})
        # 지지: 요소 자유도 위치로 고른다(2차 요소의 변 가운데 절점 포함)
        locs = basis.doflocs
        comp = np.zeros(basis.N, dtype=int)
        for c in range(3):
            comp[basis.nodal_dofs[c] if hasattr(basis, "nodal_dofs") else []] = c
        if hasattr(basis, "edge_dofs") and basis.edge_dofs.size:
            for c in range(3):
                comp[basis.edge_dofs[c]] = c
        fixed = np.zeros(basis.N, dtype=bool)
        sup_info = []
        for sp in req.supports:
            sel = np.asarray(sp["test"](locs[0], locs[1], locs[2]), dtype=bool)
            n = 0
            for c in range(3):
                if sp["fix"][c]:
                    mask = sel & (comp == c)
                    fixed |= mask
                    n += int(mask.sum())
            if n == 0:
                raise FemError(f"지지 '{sp['name']}'에 해당하는 자유도가 없습니다(조건과 격자를 확인하세요)")
            sup_info.append({"name": sp["name"], "fix": list(sp["fix"]), "dofs": n})
        D = np.nonzero(fixed)[0]
        u = np.zeros(basis.N)
        free = np.setdiff1d(np.arange(basis.N), D)
        from scipy.sparse.linalg import spsolve
        u[free] = spsolve(K[free][:, free].tocsc(), f[free])
        react = K @ u - f
        t_solve = time.time() - t0
        if not np.all(np.isfinite(u)):
            raise FemError("풀이 결과에 유한하지 않은 값이 있습니다(구속 부족 가능)")
        free_res = float(np.linalg.norm((K @ u - f)[free]) / (np.linalg.norm(f[free]) or 1.0))
        extent = float(np.ptp(m["p"], axis=0).max())
        if free_res > 1e-6 or np.abs(u).max() > 1e3 * extent:
            raise FemError(f"구속이 부족하거나 풀이가 불안정합니다(자유 자유도 잔차 {free_res:.2e}, 최대 변위 {np.abs(u).max():.3g} mm)")
        rsum = np.array([react[D][comp[D] == c].sum() for c in range(3)])
        fsum = np.array([f[comp == c].sum() for c in range(3)])
        # 절점별 변위 벡터(변위는 자유도 위치 순서; 점 위치 locs는 성분마다 같다)
        disp = {}
        for c in range(3):
            disp[c] = (locs[:, comp == c], u[comp == c])
        res = {
            "schema": SCHEMA, "ok": True, "tools": tool_versions(),
            "mesh": {"size_mm": req.mesh_size_mm, "order": req.order, "nodes": m["n_nodes"], "tets": m["n_tets"], "dofs": int(basis.N), **q},
            "material": {"name": req.material.name, "E_MPa": req.material.e_mpa, "nu": req.material.nu, "source": req.material.source,
                         "assumptions": "선형 탄성·등방·작은 변형·정적"},
            "loads": applied, "supports": sup_info,
            "equilibrium": {"applied_N": [float(c) for c in fsum], "reaction_N": [float(c) for c in rsum],
                            "residual_N": [float(a + b) for a, b in zip(fsum, rsum)],
                            "residual_rel": float(np.linalg.norm(fsum + rsum) / (np.linalg.norm(fsum) or 1.0)),
                            "moment_applied_Nmm": [float(c) for c in _moment(f, basis)],
                            "moment_reaction_Nmm": [float(c) for c in _moment(-react * fixed, basis) * -1],
                            "moment_residual_rel": None,
                            "free_dof_residual_rel": free_res},
            "timing_s": {"mesh": round(t_mesh, 3), "solve": round(t_solve, 3), "total": round(time.time() - t_all, 3)},
            "step_sha256": hashlib.sha256(Path(req.step_path).read_bytes()).hexdigest(),
            "notes": req.notes, "_disp": disp, "_locs": locs, "_basis": basis, "_u": u,
        }
        eq = res["equilibrium"]
        ma, mr = np.array(eq["moment_applied_Nmm"]), np.array(eq["moment_reaction_Nmm"])
        eq["moment_residual_rel"] = float(np.linalg.norm(ma + mr) / (np.linalg.norm(ma) or 1.0))
        run.set("done", seconds=res["timing_s"]["total"])
        res["run_log"] = run.log
        return res
    except Exception as e:
        run.set("failed", reason=f"{type(e).__name__}: {e}")
        if isinstance(e, FemError):
            raise
        raise FemError(f"{type(e).__name__}: {e}") from e


def displacement_at(res: dict[str, Any], comp: int, x: float, y: float, z: float, tol: float) -> float:
    """주어진 점 근처(tol mm 이내) 절점들의 comp 방향 변위 평균(가까운 절점이 없으면 FemError)."""
    locs, u = res["_disp"][comp]
    d = np.linalg.norm(locs - np.array([[x], [y], [z]]), axis=0)
    sel = d <= tol
    if not sel.any():
        raise FemError(f"({x:g},{y:g},{z:g}) 근처 {tol:g} mm 안에 절점이 없습니다")
    return float(u[sel].mean())


def displacement_probe(res: dict[str, Any], comp: int, point: tuple[float, float, float]) -> float:
    """지정한 물리 위치(mm)에서 요소 보간으로 구한 변위 성분. 격자가 바뀌어도 같은 위치·같은 정의로 비교할 수 있다.
    (`displacement_at`의 '반경 안 절점 평균'과 다른 정의이다.) 점이 격자 밖이면 FemError."""
    basis, u = res["_basis"], res["_u"]
    try:
        P = basis.probes(np.asarray(point, dtype=float).reshape(3, 1))
        v = P @ u
    except Exception as e:
        raise FemError(f"점 {point}에서 변위를 구하지 못했습니다: {e}") from e
    if v.shape[0] != 3:
        v = np.asarray(v).reshape(-1)[:3]
    out = float(np.asarray(v).reshape(-1)[comp])
    if not np.isfinite(out):
        raise FemError(f"점 {point}가 격자 밖입니다")
    return out

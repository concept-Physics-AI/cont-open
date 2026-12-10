"""Gmsh(OpenCASCADE 커널 내장) CAD 실행부. cad.py의 형상 이력 계약(검사·버전·면 이름)을 그대로 쓰고, 솔리드 생성·검사·표시 메시·STEP만 Gmsh API로 한다.

이 모듈은 OCP를 import하지 않는다(보안 정책으로 차단된 PC에서도 Gmsh 경로가 돌아가야 한다).
Gmsh는 프로세스 전역 상태를 가지므로 작업마다 별도 프로세스(cadproc)에서 부르는 것을 기본으로 한다. 이 모듈 안에서는 전역 잠금을 쓴다.

지원 연산: 직사각형 판·보 돌출, 관통 구멍, 막힌 원형 포켓, 단차, 모따기, 필렛(직선 모서리), 치수·구멍·연산 크기 수정(이력 전체 재생).
면 번호는 장기 식별자로 쓰지 않는다. 면 이름은 매번 위치·방향·종류로 다시 붙인다(cad._classify_*).
"""
from __future__ import annotations

import math
import os
import threading
from pathlib import Path
from typing import Any

_LOCK = threading.RLock()
_CUR: dict[str, Any] = {"key": None}


def status() -> dict[str, Any]:
    """설치됨/실행 가능 여부를 구분해서 돌려준다."""
    try:
        import gmsh
    except ImportError as e:
        msg = str(e)
        if "정책" in msg or "policy" in msg.lower() or "blocked" in msg.lower():
            return {"state": "blocked", "label": "보안 정책 차단", "detail": msg[:200]}
        if isinstance(e, ModuleNotFoundError):
            return {"state": "not_installed", "label": "설치되지 않음", "detail": msg[:200]}
        return {"state": "failed", "label": "설치됐으나 실행 실패", "detail": msg[:200]}
    except Exception as e:                                       # 초기화 중 다른 오류
        return {"state": "failed", "label": "설치됐으나 실행 실패", "detail": f"{type(e).__name__}: {e}"[:200]}
    return {"state": "ready", "label": "실행 가능", "version": gmsh.__version__}


def available() -> bool:
    return status()["state"] == "ready"


def version() -> str:
    import gmsh
    return gmsh.__version__


class GShape:
    """Gmsh 솔리드 핸들. 실제 형상은 Gmsh 전역 모델에 있고, 여기에는 어떤 형상인지(key)만 둔다."""
    def __init__(self, key: str, spec: dict[str, Any]) -> None:
        self.key, self.spec = key, spec


def _ignore_sigpipe() -> None:
    """Gmsh 초기화가 SIGPIPE를 기본 동작(프로세스 종료)으로 되돌릴 수 있다. 서버·시험 프로세스가 닫힌 연결에 쓰다가 종료코드 141로 죽지 않도록
    프로세스 전체에서 다시 무시로 둔다. 서버 스레드에서도 되도록 파이썬 신호 모듈 대신 C 라이브러리를 부른다. 지원하지 않는 환경(Windows)에서는 아무것도 하지 않는다."""
    import sys
    if not sys.platform.startswith(("linux", "darwin")):
        return
    try:
        import ctypes
        import signal
        ctypes.CDLL(None).signal(int(signal.SIGPIPE), ctypes.c_void_p(1))        # SIG_IGN
    except (OSError, AttributeError, ValueError):
        pass


def _gmsh():
    import gmsh
    if not gmsh.isInitialized():
        gmsh.initialize(interruptible=False)
        _ignore_sigpipe()          # 서버 스레드에서도 쓸 수 있게 한다(신호 처리기는 주 스레드에서만 등록 가능)
        gmsh.option.setNumber("General.Terminal", 0)
    return gmsh


def _fail(op: str, e: Exception) -> Exception:
    from cont.view.phys3d.cad import CadError
    return CadError(f"{op} 실패(Gmsh): {type(e).__name__}: {str(e)[:160]}")


def _line_match(g, dims: dict[str, float], ref: str) -> list[int]:
    from cont.view.phys3d import cad
    (px, py, pz), d = cad._edge_line(dims, ref)
    out = []
    for dim, tag in g.model.getEntities(1):
        if g.model.getType(1, tag) != "Line":
            continue
        x0, y0, z0, x1, y1, z1 = g.model.getBoundingBox(1, tag)
        lo, hi = (x0, y0, z0), (x1, y1, z1)
        ok = True
        for a, (p, dd) in enumerate(zip((px, py, pz), d)):
            if dd:                                               # 방향 축: 길이가 있어야 한다
                ok &= (hi[a] - lo[a]) > 1e-6
            else:                                                # 고정 축: 두 끝점이 같은 좌표
                ok &= abs(lo[a] - p) < 1e-5 and abs(hi[a] - p) < 1e-5
        if ok:
            out.append(tag)
    return out


def _edge_length(g, tag: int) -> float:
    x0, y0, z0, x1, y1, z1 = g.model.getBoundingBox(1, tag)
    return math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2)


def _apply_edges(g, vol: int, dims: dict[str, float], f: dict[str, Any], derived: dict[str, Any]) -> int:
    from cont.view.phys3d import cad
    op, size = f["op"], float(f["r"] if f["op"] == "fillet" else f["d"])
    if not (0.1 <= size <= 0.4 * min(dims["lx"], dims["ly"], dims["thickness"] * 5)):
        raise cad.CadError(f"{'필렛 반지름' if op == 'fillet' else '모따기 거리'} {size!r} mm는 지원 범위(0.1 mm 이상, 판 크기의 40% 이하)를 벗어납니다")
    curves, total = [], 0.0
    for ref in f["edges"]:
        if ref not in cad.EDGE_REFS:
            raise cad.CadError(f"모서리 참조 '{ref}'를 알 수 없습니다")
        found = _line_match(g, dims, ref)
        if len(found) != 1:
            raise cad.CadError(f"모서리 '{ref}'를 {'찾지 못했습니다' if not found else '하나로 확정할 수 없습니다'}. 형상이 바뀌어 사라졌을 수 있으니 대상을 다시 선택해 주세요")
        curves.append(found[0])
        L = _edge_length(g, found[0])
        total += ((1 - math.pi / 4) * size ** 2 * L) if op == "fillet" else (size ** 2 / 2 * L)
    try:
        if op == "fillet":
            out = g.model.occ.fillet([vol], curves, [size] * len(curves), True)
        else:
            surfs = []
            for c in curves:
                up, _down = g.model.getAdjacencies(1, c)
                if len(up) == 0:
                    raise cad.CadError("모따기 기준 면을 찾지 못했습니다")
                surfs.append(int(up[0]))
            out = g.model.occ.chamfer([vol], curves, surfs, [size] * len(curves), True)
        g.model.occ.synchronize()
    except cad.CadError:
        raise
    except Exception as e:
        raise cad.CadError(f"{'필렛' if op == 'fillet' else '모따기'} 실패(모서리 {', '.join(f['edges'])}, 크기 {size:g} mm, Gmsh): {type(e).__name__}: {str(e)[:120]}") from e
    vols = [t for d, t in out if d == 3]
    if len(vols) != 1:
        raise cad.CadError(f"{'필렛' if op == 'fillet' else '모따기'} 결과가 하나의 솔리드가 아닙니다(크기 {size:g} mm). 이전 형상을 유지합니다")
    derived["edge_removed_mm3"] = derived.get("edge_removed_mm3", 0.0) + total
    return vols[0]


def build_shape(kind: str, dims: dict[str, float], holes: list[dict[str, float]], feats: list[dict[str, Any]], derived: dict[str, Any], key: str) -> GShape:
    """검증된 형상 명세로 Gmsh 솔리드를 만든다(처음부터 재생). 실패하면 CadError."""
    from cont.view.phys3d import cad
    with _LOCK:
        g = _gmsh()
        g.clear()
        g.model.add("part")
        occ = g.model.occ
        try:
            if kind == "beam":
                vol = occ.addBox(0, 0, 0, dims["width"], dims["depth"], dims["length"])
            else:
                lx, ly, t = dims["lx"], dims["ly"], dims["thickness"]
                vol = occ.addBox(0, 0, 0, lx, ly, t)
                tools = [(3, occ.addCylinder(h["x"], h["y"], -1, 0, 0, t + 2, h["d"] / 2)) for h in holes]
                tools += [(3, occ.addCylinder(f["x"], f["y"], t - f["depth"], 0, 0, f["depth"] + 1, f["d"] / 2)) for f in feats if f["op"] == "pocket"]
                for f in (x for x in feats if x["op"] == "step"):
                    x0 = 0.0 if f["side"] == "x0" else lx - f["width"]
                    tools.append((3, occ.addBox(x0 - (1 if f["side"] == "x0" else 0), -1, t - f["height"], f["width"] + 1, ly + 2, f["height"] + 1)))
                if tools:
                    out, _ = occ.cut([(3, vol)], tools)
                    vs = [tg for d, tg in out if d == 3]
                    if len(vs) != 1:
                        raise cad.CadError("구멍·포켓·단차를 뺀 결과가 하나의 솔리드가 아닙니다")
                    vol = vs[0]
            occ.synchronize()
            derived["edge_removed_mm3"] = 0.0
            if kind == "plate":
                for op in ("chamfer", "fillet"):
                    for f in (x for x in feats if x["op"] == op):
                        vol = _apply_edges(g, vol, dims, f, derived)
        except cad.CadError:
            _CUR["key"] = None
            raise
        except Exception as e:
            _CUR["key"] = None
            raise _fail("형상 생성", e) from e
        _CUR["key"] = key
        return GShape(key, {"kind": kind})


def _ensure(m) -> Any:
    """Gmsh 전역 모델이 m의 형상인지 확인하고, 아니면 이력에서 다시 만든다."""
    with _LOCK:
        if _CUR["key"] != m.version:
            derived: dict[str, Any] = {}
            build_shape(m.kind, m.dims, m.holes, m.features, derived, m.version)
        return _gmsh()


def validate(m) -> dict[str, Any]:
    with _LOCK:
        g = _ensure(m)
        vols = g.model.getEntities(3)
        vol = sum(g.model.occ.getMass(3, t) for _, t in vols)
        exp = m.expected_volume
        rel = abs(vol - exp) / exp if exp else 1.0
        est = m.derived.get("edge_removed_mm3", 0.0)
        tol = 1e-6 + (0.05 * est / exp if est else 0.0)
        valid = len(vols) == 1 and vol > 0                  # Gmsh에는 OCP의 BRepCheck 같은 검사기가 없어 '단일 솔리드·양의 부피·부피 일치'로 판정한다
        return {"valid_solid": valid, "validity_basis": "Gmsh: 단일 솔리드·양의 부피(OCP의 BRepCheck 검사와 같은 검사가 아님)", "volume_mm3": vol, "expected_volume_mm3": exp, "volume_rel_err": rel,
                "volume_ok": rel < tol, "volume_check": "치수 계산" if not est else "치수 계산 + 모서리 제거량 근사(5%)", "version": m.version, "holes": len(m.holes), "features": len(m.features)}


def _mesh_surfaces(g, lin_defl: float, ang_defl: float) -> None:
    g.option.setNumber("Mesh.MeshSizeFromCurvature", max(12, min(180, round(2 * math.pi / max(ang_defl, 0.02)))))
    g.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 1)
    x0, y0, z0, x1, y1, z1 = g.model.getBoundingBox(-1, -1)
    diag = math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2)
    g.option.setNumber("Mesh.MeshSizeMax", diag / 4)
    g.option.setNumber("Mesh.MeshSizeMin", min(0.05, lin_defl))
    g.option.setNumber("Mesh.Algorithm", 6)
    g.model.mesh.clear()
    g.model.mesh.generate(2)


def _surface_tris(g, tag: int, sign: int):
    import numpy as np
    types, _, nodes = g.model.mesh.getElements(2, tag)
    types = [int(t) for t in types]
    tri = np.array(nodes[types.index(2)], dtype=np.int64).reshape(-1, 3) if 2 in types else np.zeros((0, 3), dtype=np.int64)
    ntags, coords, _ = g.model.mesh.getNodes(2, tag, True)
    P = {int(t): coords[3 * i: 3 * i + 3] for i, t in enumerate(ntags)}
    uniq = sorted(set(tri.ravel().tolist()))
    remap = {t: i for i, t in enumerate(uniq)}
    pts = np.array([P[t] for t in uniq])
    idx = np.array([[remap[a], remap[b], remap[c]] for a, b, c in tri])
    return pts, idx


def _orient_faces(raw):
    """면별 삼각분할 감김을 닫힌 표면 하나로 일관되게 맞춘다.
    Gmsh의 면 고유 방향·경계 부호는 불리언 연산(포켓 등) 뒤 일부 면에서 바깥쪽과 어긋난다. 그래서 인접한 면이 공유하는 모서리가
    서로 반대 방향으로 지나도록 면 단위로 전파하고, 전체 부피의 부호가 양수가 되도록 마지막에 한 번 정한다. 반환: 면별 뒤집을지 여부."""
    import numpy as np
    from collections import deque
    key = lambda p: tuple(int(round(c * 1e4)) for c in p)
    edges: dict = {}
    for f, (pts, idx) in enumerate(raw):
        ks = [key(p) for p in pts]
        for a, b, c in idx.tolist():
            for u, v in ((a, b), (b, c), (c, a)):
                ku, kv = ks[u], ks[v]
                if ku <= kv:
                    edges.setdefault((ku, kv), []).append((f, 1))
                else:
                    edges.setdefault((kv, ku), []).append((f, -1))
    adj: dict = {f: {} for f in range(len(raw))}
    for lst in edges.values():
        if len(lst) != 2:
            continue
        (fa, da), (fb, db) = lst
        if fa != fb:
            rel = 0 if da != db else 1          # 1이면 두 면의 현재 감김이 서로 어긋남
            adj[fa][fb] = rel
            adj[fb][fa] = rel
    flip = [None] * len(raw)
    for start in range(len(raw)):
        if flip[start] is not None:
            continue
        flip[start] = 0
        q = deque([start])
        while q:
            a = q.popleft()
            for b, rel in adj[a].items():
                want = flip[a] ^ rel
                if flip[b] is None:
                    flip[b] = want
                    q.append(b)
    vol = 0.0
    for f, (pts, idx) in enumerate(raw):
        i = idx[:, [0, 2, 1]] if flip[f] else idx
        vol += float(np.einsum("ij,ij->", pts[i[:, 0]], np.cross(pts[i[:, 1]], pts[i[:, 2]]))) / 6.0
    if vol < 0:
        flip = [1 - x for x in flip]
    return flip


def _circle_fit(xy):
    import numpy as np
    A = np.c_[2 * xy[:, 0], 2 * xy[:, 1], np.ones(len(xy))]
    b = (xy ** 2).sum(1)
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    cx, cy = sol[0], sol[1]
    r = math.sqrt(max(sol[2] + cx * cx + cy * cy, 0.0))
    res = float(np.abs(np.hypot(xy[:, 0] - cx, xy[:, 1] - cy) - r).max())
    return float(cx), float(cy), r, res


def tessellate(m, lin_defl: float = 0.05, ang_defl: float = 0.1) -> dict[str, Any]:
    import numpy as np
    from cont.view.phys3d import cad
    with _LOCK:
        g = _ensure(m)
        _mesh_surfaces(g, lin_defl, ang_defl)
        (_, vol), = g.model.getEntities(3)
        bnd = g.model.getBoundary([(3, vol)], combined=False, oriented=True)
        faces: list[dict[str, Any]] = []
        raw = []
        for dim, signed in bnd:
            pts0, idx0 = _surface_tris(g, abs(signed), 1 if signed > 0 else -1)
            if len(idx0) == 0:
                raise cad.CadError("면 삼각분할에 실패했습니다")
            raw.append((pts0, idx0))
        flips = _orient_faces(raw)
        for k, (dim, signed) in enumerate(bnd):
            tag = abs(signed)
            pts, idx = raw[k]
            if flips[k]:
                idx = idx[:, [0, 2, 1]]
            cen = tuple(float(c) for c in pts.mean(0))
            stype = g.model.getType(2, tag)
            tn = np.cross(pts[idx[:, 1]] - pts[idx[:, 0]], pts[idx[:, 2]] - pts[idx[:, 0]])
            if stype == "Plane":
                n = tn.sum(0)
                n = n / (np.linalg.norm(n) or 1.0)
                ref = cad._classify_plane(m, cad._plane_ref(tuple(n), False), cen)
                st = "plane"
            elif stype == "Cylinder":
                cx, cy, r, res = _circle_fit(pts[:, :2])
                axis_z = res < 1e-3 * max(r, 1.0) and (pts[:, 2].max() - pts[:, 2].min()) > 1e-9
                ref, st = cad._classify_cylinder(m, (cx, cy), axis_z, cen), "cylinder"
            else:
                ref, st = "face", "other"
            acc = np.zeros_like(pts)
            for q in range(3):
                np.add.at(acc, idx[:, q], tn)
            ln = np.linalg.norm(acc, axis=1)
            ln[ln == 0] = 1.0
            acc = acc / ln[:, None]
            vp = [cad.to_view(m.kind, tuple(p)) for p in pts.tolist()]
            vn = [cad.to_view(m.kind, tuple(n_)) for n_ in acc.tolist()]
            flat = [i for a, b, c in idx.tolist() for i in (a, c, b)]     # 화면 좌표 변환이 반사이므로 감김을 뒤집는다(OCP 경로와 같은 규칙)
            faces.append({"id": f"face.{k}", "ref": ref, "type": st, "pos": [round(c, 5) for p in vp for c in p], "nrm": [round(c, 5) for n_ in vn for c in n_], "idx": flat})
        xs = [v for fc in faces for v in fc["pos"][0::3]]
        ys = [v for fc in faces for v in fc["pos"][1::3]]
        zs = [v for fc in faces for v in fc["pos"][2::3]]
        return {"version": m.version, "kind": m.kind, "frame": "view(X=길이, Y=위, Z=폭) mm", "faces": faces, "bbox": [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)],
                "tessellation": {"lin_defl_mm": lin_defl, "ang_defl_rad": ang_defl, "triangles": sum(len(fc["idx"]) // 3 for fc in faces), "vertices": sum(len(fc["pos"]) // 3 for fc in faces),
                                 "note": "표시 메시 허용오차이며 해석 격자 크기·수렴과 무관", "engine": "gmsh"}}


def export_step(m, path: str | Path) -> Path:
    from cont.view.phys3d import cad
    with _LOCK:
        g = _ensure(m)
        try:
            g.write(str(path))
        except Exception as e:
            raise cad.CadError(f"STEP 파일을 쓰지 못했습니다: {path} ({type(e).__name__}: {str(e)[:120]})") from e
        if not Path(path).exists() or Path(path).stat().st_size < 100:
            raise cad.CadError(f"STEP 파일을 쓰지 못했습니다: {path}")
        return Path(path)


def reopen_check(m, path: str | Path, tol: float = 1e-4) -> dict[str, Any]:
    """STEP을 Gmsh로 다시 열어 솔리드 수·부피·외곽·원점·원통(구멍·필렛) 위치·지름·축·비스듬한 평면(모따기)을 원래 모델과 대조한다."""
    import numpy as np
    from cont.view.phys3d import cad
    with _LOCK:
        g = _gmsh()
        g.clear()
        _CUR["key"] = None                                       # 전역 모델을 다시 열기 결과로 덮었으므로 이후 호출은 이력에서 재생한다
        g.model.add("reopen")
        try:
            g.model.occ.importShapes(str(path))
            g.model.occ.synchronize()
        except Exception as e:
            raise cad.CadError(f"STEP 파일을 읽지 못했습니다: {path} ({type(e).__name__}: {str(e)[:120]})") from e
        vols = g.model.getEntities(3)
        vol = sum(g.model.occ.getMass(3, t) for _, t in vols)
        x0, y0, z0, x1, y1, z1 = g.model.getBoundingBox(-1, -1)
        got = (x1 - x0, y1 - y0, z1 - z0)
        d = m.dims
        exp = (d["lx"], d["ly"], d["thickness"]) if m.kind == "plate" else (d["width"], d["depth"], d["length"])
        # Gmsh의 경계상자는 허용오차만큼 약간 크게 나올 수 있어 외곽 판정은 0.01 mm로 둔다(부피·구멍은 tol 그대로)
        ext_ok = all(abs(a - b) < 1e-2 for a, b in zip(got, exp))
        origin_ok = abs(x0) < 1e-2 and abs(y0) < 1e-2 and abs(z0) < 1e-2
        _mesh_surfaces(g, 0.05, 0.1)
        found, planes = [], []
        for _, tag in g.model.getEntities(2):
            stype = g.model.getType(2, tag)
            pts, idx = _surface_tris(g, tag, 1)
            if stype == "Cylinder":
                cx, cy, r, res = _circle_fit(pts[:, :2])
                axis_z = res < 1e-3 * max(r, 1.0) and (pts[:, 2].max() - pts[:, 2].min()) > 1e-9
                found.append({"d": 2 * r, "x": cx, "y": cy, "axis_z": 1.0 if axis_z else 0.0})
            elif stype == "Plane":
                n = np.cross(pts[idx[0, 1]] - pts[idx[0, 0]], pts[idx[0, 2]] - pts[idx[0, 0]])
                n = n / (np.linalg.norm(n) or 1.0)
                planes.append(not any(abs(abs(c) - 1) < 1e-6 for c in n))
        # 같은 원통이 둘로 나뉘어 읽히는 경우(심 분할)를 합친다: 같은 중심·반지름이면 하나로 센다
        merged: list[dict[str, float]] = []
        for f in found:
            if not any(abs(f["d"] - h["d"]) < 1e-3 and abs(f["x"] - h["x"]) < 1e-3 and abs(f["y"] - h["y"]) < 1e-3 and f["axis_z"] == h["axis_z"] for h in merged):
                merged.append(f)
        found = merged
        circ = list(m.holes) + [f for f in m.features if f["op"] == "pocket"]
        used: list[int] = []
        circ_ok = True
        for h in circ:
            hit = next((i for i, f in enumerate(found) if i not in used and abs(f["d"] - h["d"]) < 1e-2 and abs(f["x"] - h["x"]) < 1e-2 and abs(f["y"] - h["y"]) < 1e-2 and f["axis_z"] > 0.5), None)
            if hit is None:
                circ_ok = False
            else:
                used.append(hit)
        left = [f for i, f in enumerate(found) if i not in used]
        # 필렛: 지정한 모서리마다 대응하는 원통이 있어야 한다(개수·반지름·위치). 수직 모서리(vert.*)는 중심 위치까지, 그 밖의 모서리는 개수·반지름만 대조한다.
        fillet_detail: list[dict[str, Any]] = []
        pool = list(left)
        lx, ly = (m.dims["lx"], m.dims["ly"]) if m.kind == "plate" else (0.0, 0.0)
        for f in (f for f in m.features if f["op"] == "fillet"):
            r = float(f["r"])
            for e in f["edges"]:
                hit = None
                if e.startswith("vert.x") and len(e) == 9:
                    cx = r if e[6] == "0" else lx - r
                    cy = r if e[8] == "0" else ly - r
                    hit = next((i for i, l in enumerate(pool) if abs(l["d"] / 2 - r) < 2e-2 and abs(l["x"] - cx) < 2e-2 and abs(l["y"] - cy) < 2e-2 and l["axis_z"] > 0.5), None)
                else:
                    hit = next((i for i, l in enumerate(pool) if abs(l["d"] / 2 - r) < 2e-2 and l["axis_z"] < 0.5), None)
                fillet_detail.append({"edge": e, "r": r, "found": hit is not None})
                if hit is not None:
                    pool.pop(hit)
        fillet_ok = all(d["found"] for d in fillet_detail) and not pool          # 남는 원통(예상 밖의 필렛)도 없어야 한다
        n_chamf = sum(len(f["edges"]) for f in m.features if f["op"] == "chamfer")
        chamfer_ok = sum(1 for p in planes if p) == n_chamf
        holes_ok = circ_ok and fillet_ok and chamfer_ok
        est = m.derived.get("edge_removed_mm3", 0.0)
        vol_ok = abs(vol - m.expected_volume) / m.expected_volume < 1e-6 + (0.05 * est / m.expected_volume if est else 0.0)
        return {"solids": len(vols), "volume_mm3": vol, "extent_mm": list(got), "extent_ok": ext_ok, "origin_ok": origin_ok, "holes_found": found, "holes_ok": holes_ok, "circular_ok": circ_ok,
                "fillet_ok": fillet_ok, "fillet_detail": fillet_detail, "fillet_unexpected": len(pool), "chamfer_ok": chamfer_ok, "volume_ok": vol_ok, "matches_model": len(vols) == 1 and vol_ok and ext_ok and origin_ok and holes_ok}

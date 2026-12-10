"""CAD 파일에서 부위(부품·면)와 표시 메시를 읽는 작업자. 별도 프로세스로 돈다(Gmsh는 전역 상태를 가진다).

    python -m cont.view.phys3d.gen_import <파일> <형식 step|stl>

표준 출력에 JSON 한 개를 쓴다. 계산(해석)은 하지 않는다. 면적·부피·경계 상자는 형상에서 잰 값이며 물리 해석 값이 아니다.
"""
from __future__ import annotations

import json
import math
import struct
import sys


def _stl(raw: bytes) -> dict:
    tris = []
    if raw[:5].lower() == b"solid" and b"facet" in raw[:400]:
        nums = []
        for ln in raw.decode("utf-8", "replace").splitlines():
            t = ln.split()
            if len(t) == 4 and t[0] == "vertex":
                nums.append((float(t[1]), float(t[2]), float(t[3])))
        tris = [nums[i:i + 3] for i in range(0, len(nums) - 2, 3)]
    else:
        n = struct.unpack_from("<I", raw, 80)[0]
        if 84 + 50 * n > len(raw):
            raise ValueError("STL 파일 길이가 삼각형 수와 맞지 않습니다")
        for i in range(n):
            v = struct.unpack_from("<12f", raw, 84 + 50 * i)
            tris.append([(v[3], v[4], v[5]), (v[6], v[7], v[8]), (v[9], v[10], v[11])])
    if not tris:
        raise ValueError("STL에서 삼각형을 읽지 못했습니다")
    return {"parts": [_part(1, "본체", "body", tris, None)], "engine": "내장 STL 읽기"}


def _area(tris) -> float:
    a = 0.0
    for p, q, r in tris:
        u = (q[0] - p[0], q[1] - p[1], q[2] - p[2]); v = (r[0] - p[0], r[1] - p[1], r[2] - p[2])
        c = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        a += 0.5 * math.sqrt(c[0] ** 2 + c[1] ** 2 + c[2] ** 2)
    return a


def _part(pid: int, name: str, kind: str, tris, volume) -> dict:
    xs = [p[0] for t in tris for p in t]; ys = [p[1] for t in tris for p in t]; zs = [p[2] for t in tris for p in t]
    pos = [round(c, 4) for t in tris for p in t for c in p]
    return {"id": pid, "name": name, "kind": kind, "bbox": [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)],
            "area_mm2": round(_area(tris), 3), "volume_mm3": None if volume is None else round(volume, 3), "tris": len(tris), "pos": pos}


def step_unit(path: str) -> dict:
    """STEP 머리글에 선언된 길이 단위. 못 찾으면 declared=None(단위 미확정으로 다룬다)."""
    import re
    txt = open(path, "rb").read().decode("latin-1", "replace")
    m = re.search(r"LENGTH_UNIT\(\)\s*NAMED_UNIT\(\*\)\s*SI_UNIT\((\.[A-Z]+\.|\$),\.METRE\.\)", txt)
    if m:
        pre = {".MILLI.": ("mm", 1.0), "$": ("m", 1000.0), ".CENTI.": ("cm", 10.0), ".MICRO.": ("um", 0.001), ".KILO.": ("km", 1e6)}.get(m.group(1))
        if pre:
            return {"declared": pre[0], "declared_to_mm": pre[1]}
    if re.search(r"CONVERSION_BASED_UNIT\('(INCH|inch)'", txt):
        return {"declared": "inch", "declared_to_mm": 25.4}
    return {"declared": None, "declared_to_mm": None}


def _circle(pts, a, b):
    import numpy as np
    x = np.array([p[a] for p in pts]); y = np.array([p[b] for p in pts])
    A = np.c_[2 * x, 2 * y, np.ones(len(x))]
    sol, *_ = np.linalg.lstsq(A, x ** 2 + y ** 2, rcond=None)
    cx, cy = sol[0], sol[1]
    r = math.sqrt(max(sol[2] + cx ** 2 + cy ** 2, 0.0))
    res = float(np.abs(np.hypot(x - cx, y - cy) - r).max())
    return float(cx), float(cy), r, res


def recognize_plate(faces: list[dict], bb: list[float], volume: float) -> dict:
    """한 솔리드가 '직사각형 판 + 판 두께를 관통하는 원형 구멍'인지 형상으로 확인한다. 아니면 이유를 돌려준다(다른 형상으로 바꾸지 않는다).
    faces: [{tag,type,bbox,pts}] 원본 좌표. 통과 기준: 면 종류·방향·관통 여부와 부피 일치(0.1%)."""
    ext = [bb[i + 3] - bb[i] for i in range(3)]
    k = min(range(3), key=lambda i: ext[i])
    a, b = [i for i in range(3) if i != k]
    t, La, Lb = ext[k], ext[a], ext[b]
    diag = math.sqrt(sum(e * e for e in ext)) or 1.0
    tol = 1e-4 * diag + 1e-7
    if t > min(La, Lb) / 2:
        return {"supported": False, "reason": "판 모양이 아닙니다(두께가 가장 짧은 변이 아니거나 두껍습니다)"}
    refs: dict = {}
    holes: list[dict] = []
    for f in faces:
        e = [f["bbox"][i + 3] - f["bbox"][i] for i in range(3)]
        if f["type"] == "Plane":
            n = min(range(3), key=lambda i: e[i])
            if e[n] > tol:
                return {"supported": False, "reason": "축에 나란하지 않은 평면이 있습니다"}
            pos = f["bbox"][n]
            if n == k:
                ref = "top" if abs(pos - bb[k + 3]) < tol else ("bottom" if abs(pos - bb[k]) < tol else None)
            else:
                nm = "x" if n == a else "y"
                ref = f"edge.{nm}0" if abs(pos - bb[n]) < tol else (f"edge.{nm}1" if abs(pos - bb[n + 3]) < tol else None)
            if ref is None:
                return {"supported": False, "reason": "판 안쪽에 평면이 있습니다(포켓·단차 등은 지원 범위 밖)"}
            if ref in refs.values():
                return {"supported": False, "reason": f"같은 위치의 면이 둘 이상입니다({ref})"}
            refs[f["tag"]] = ref
        elif f["type"] == "Cylinder":
            if abs(e[k] - t) > tol * 10:
                return {"supported": False, "reason": "판 두께를 관통하지 않는 원통면이 있습니다(막힌 구멍·필렛 등은 지원 범위 밖)"}
            cx, cy, r, res = _circle(f["pts"], a, b)
            if res > max(1e-3 * r, 1e-3):
                return {"supported": False, "reason": "원통면이 판 두께 방향 축의 원이 아닙니다"}
            for h in holes:
                if math.hypot(h["cx"] - cx, h["cy"] - cy) < 0.02 * r + tol and abs(h["r"] - r) < 0.02 * r + tol:
                    h["tags"].append(f["tag"]); break
            else:
                holes.append({"cx": cx, "cy": cy, "r": r, "tags": [f["tag"]]})
        else:
            return {"supported": False, "reason": f"{f['type']} 곡면이 있어 지원 범위 밖입니다(지원: 평면·판 두께 관통 원통)"}
    need = {"top", "bottom", "edge.x0", "edge.x1", "edge.y0", "edge.y1"}
    if set(refs.values()) != need:
        return {"supported": False, "reason": "윗면·아랫면·네 끝면이 모두 있는 직사각형 판이 아닙니다"}
    holes.sort(key=lambda h: (h["cx"], h["cy"]))
    for i, h in enumerate(holes, 1):
        for tg in h["tags"]:
            refs[tg] = f"hole.{i}"
    exp = (La * Lb - sum(math.pi * h["r"] ** 2 for h in holes)) * t
    rel = abs(volume - exp) / exp if exp else 1.0
    if rel > 1e-3:
        return {"supported": False, "reason": f"부피가 판+관통 구멍 치수와 맞지 않습니다(차이 {rel * 100:.2f}%)"}
    R = lambda v: round(v, 4)
    return {"supported": True, "frame": {"thin_axis": k, "axes": [a, b]}, "lx": R(La), "ly": R(Lb), "thickness": R(t),
            "holes": [{"x": R(h["cx"] - bb[a]), "y": R(h["cy"] - bb[b]), "d": R(2 * h["r"])} for h in holes], "refs": refs, "volume_rel_diff": rel}


_REFNAME = {"top": "윗면", "bottom": "아랫면", "edge.x0": "끝면 x0", "edge.x1": "끝면 x1", "edge.y0": "끝면 y0", "edge.y1": "끝면 y1"}


def _step(path: str) -> dict:
    import gmsh
    gmsh.initialize(interruptible=False)
    gmsh.option.setNumber("General.Terminal", 0)
    try:
        gmsh.model.add("imp")
        ents = gmsh.model.occ.importShapes(path)
        gmsh.model.occ.synchronize()
        vols = [t for d, t in gmsh.model.getEntities(3)]
        if not vols and not gmsh.model.getEntities(2):
            raise ValueError("STEP에서 솔리드나 면을 읽지 못했습니다")
        x0, y0, z0, x1, y1, z1 = gmsh.model.getBoundingBox(-1, -1)
        diag = math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2) or 1.0
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 36)
        gmsh.option.setNumber("Mesh.MeshSizeMax", diag / 8)
        gmsh.option.setNumber("Mesh.MeshSizeMin", diag / 400)
        gmsh.option.setNumber("Mesh.Algorithm", 6)
        gmsh.model.mesh.generate(2)

        def surf_tris(tag):
            types, _, nodes = gmsh.model.mesh.getElements(2, tag)
            types = [int(t) for t in types]
            if 2 not in types:
                return []
            idx = nodes[types.index(2)]
            nt, co, _ = gmsh.model.mesh.getNodes(2, tag, True)
            P = {int(t): tuple(co[3 * i:3 * i + 3]) for i, t in enumerate(nt)}
            return [[P[int(idx[i])], P[int(idx[i + 1])], P[int(idx[i + 2])]] for i in range(0, len(idx) - 2, 3)]

        parts = []
        if len(vols) > 1:
            for k, v in enumerate(vols):
                bnd = gmsh.model.getBoundary([(3, v)], combined=False, oriented=False)
                tris = [t for _, s in bnd for t in surf_tris(abs(s))]
                parts.append(_part(k + 1, f"부품 {k + 1}", "body", tris, gmsh.model.occ.getMass(3, v)))
        else:
            surfs = [t for d, t in gmsh.model.getEntities(2)]
            kname = {"Plane": "평면", "Cylinder": "원통면", "Cone": "원뿔면", "Sphere": "구면", "Torus": "토러스면"}
            fdesc = []
            for k, s in enumerate(surfs):
                tris = surf_tris(s)
                if tris:
                    ty = gmsh.model.getType(2, s)
                    parts.append(_part(k + 1, f"{kname.get(ty, '곡면')} {k + 1}", "face", tris, None))
                    bx = gmsh.model.getBoundingBox(2, s)
                    pts = [p for t in tris for p in t]
                    fdesc.append({"tag": k + 1, "type": ty, "bbox": list(bx), "pts": pts[:: max(1, len(pts) // 400)]})
        unit = step_unit(path)
        plate = None
        if len(vols) == 1 and len(parts) >= 6:
            try:
                plate = recognize_plate(fdesc, [x0, y0, z0, x1, y1, z1], gmsh.model.occ.getMass(3, vols[0]))
            except Exception as e:  # 인식 실패는 '미지원'으로 다룬다
                plate = {"supported": False, "reason": f"형상 인식 실패: {type(e).__name__}"}
        else:
            plate = {"supported": False, "reason": "솔리드 하나로 된 판이 아닙니다" if len(vols) != 1 else "면이 너무 적습니다"}
        if plate.get("supported"):
            plate["bbox_origin"] = [x0, y0, z0]
            plate["refs"] = {str(k): v for k, v in plate["refs"].items()}
        return {"parts": parts, "engine": "Gmsh " + gmsh.__version__, "bodies": len(vols), "unit": unit, "plate": plate}
    finally:
        gmsh.finalize()


def main() -> None:
    path, fmt = sys.argv[1], sys.argv[2]
    try:
        out = _stl(open(path, "rb").read()) if fmt == "stl" else _step(path)
    except Exception as e:  # 읽기 실패는 이유와 함께 알린다
        out = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
    sys.stdout.write(json.dumps(out))


if __name__ == "__main__":
    main()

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
            for k, s in enumerate(surfs):
                tris = surf_tris(s)
                if tris:
                    parts.append(_part(k + 1, f"{kname.get(gmsh.model.getType(2, s), '곡면')} {k + 1}", "face", tris, None))
        return {"parts": parts, "engine": "Gmsh " + gmsh.__version__, "bodies": len(vols)}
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

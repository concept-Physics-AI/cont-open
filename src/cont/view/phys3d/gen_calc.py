"""범용 작업 공간의 구멍 판 계산 작업자(별도 프로세스). 기존 구멍 판 계산기(femplate)를 그대로 부른다.

    python -m cont.view.phys3d.gen_calc   (표준 입력: JSON, 표준 출력: JSON 하나)

입력: {"plate": {"lx","ly","thickness","holes":[{x,y,d}]}  — 계산기 좌표계(x=하중 방향 길이, y=폭, z=두께, mm),
       "material": {"name","E_MPa","nu"}, "load_n": float, "mesh": {"far","hole","transition"},
       "grid": {"nx","ny","to_plate": {"swap": bool, "mirror_x": bool, "min": [x,y], "max": [x,y]}}  — 표시용 격자(CAD 좌표 기준)}
지원 범위(계산기와 같음): 선형 탄성·정적·작은 변형·등방 재료, 직사각형 판 + 두께 관통 원형 구멍, 한 끝면 균일 인장·반대 끝면 길이 방향 구속.
입력 형상을 다른 형상으로 바꾸지 않는다. 범위를 벗어나면 계산하지 않고 이유를 돌려준다.
"""
from __future__ import annotations

import json
import sys

import numpy as np


def run(job: dict) -> dict:
    from cont.view.phys3d import cad, femplate as fp
    pl = job["plate"]
    model = cad.build("plate", {"lx": pl["lx"], "ly": pl["ly"], "thickness": pl["thickness"]}, pl["holes"])
    mt = job["material"]
    mat = fp.PlateMaterial(str(mt["name"]), float(mt["E_MPa"]), float(mt["nu"]), str(mt.get("source", "사용자 선택")), True)
    me = job["mesh"]
    req = fp.tension_request(model, mat, float(job["load_n"]), far_size_mm=float(me["far"]), hole_size_mm=float(me["hole"]), transition_mm=float(me["transition"]))
    res = fp.solve_plate(req)
    p, vm, uv = res["_p"], res["_vm"], res["_uvert"]
    t = pl["thickness"]
    top = np.where(np.abs(p[:, 2] - t) < 1e-6 * max(t, 1.0) + 1e-9)[0]
    g = job["grid"]
    nx, ny = int(g["nx"]), int(g["ny"])
    tp = g["to_plate"]
    xs = np.linspace(tp["min"][0], tp["max"][0], nx)           # CAD x
    ys = np.linspace(tp["max"][1], tp["min"][1], ny)           # CAD y (위에서 아래로: 화면 Z 증가 방향)
    X, Y = np.meshgrid(xs, ys)
    a, b = (Y, X) if tp["swap"] else (X, Y)
    a0, b0 = (tp["min"][1], tp["min"][0]) if tp["swap"] else (tp["min"][0], tp["min"][1])
    a1 = tp["max"][1] if tp["swap"] else tp["max"][0]
    PX = (a1 - a) if tp["mirror_x"] else (a - a0)
    PY = b - b0
    from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator
    src = p[top][:, :2]
    lin = LinearNDInterpolator(src, vm[top])
    near = NearestNDInterpolator(src, vm[top])
    F = lin(PX, PY)
    bad = ~np.isfinite(F)
    F[bad] = near(PX[bad], PY[bad])
    # 구멍 안쪽(형상 밖)은 값이 없다: 가장 가까운 절점 값이 아니라 표시에서 가리도록 마스크한다
    inside = np.zeros_like(F, dtype=bool)
    for h in model.holes:
        inside |= np.hypot(PX - h["x"], PY - h["y"]) < h["d"] / 2
    lo, hi = float(np.nanmin(vm)), float(np.nanmax(vm))
    eq = res["equilibrium"]
    nominal = float(job["load_n"]) / (pl["ly"] * pl["thickness"])
    ref = fp.hole_plate_reference(model, float(job["load_n"]))
    out = {
        "ok": True, "engine": res["tools"], "cad_version": res["cad_version"],
        "mesh": {"nodes": int(len(p)), "tets": int(len(res["_tet"])), "volume_rel_diff": res["mesh"]["volume_rel_diff"]},
        "summary": {"vm_max_MPa": hi, "vm_min_MPa": lo, "principal_max_MPa": res["stress_summary"]["principal_max_MPa"],
                    "end_face_mean_ux_mm": fp.end_face_mean_ux(res), "nominal_gross_stress_MPa": nominal,
                    "vm_max_over_nominal": hi / nominal if nominal else None},
        "equilibrium": {"residual_rel": eq["residual_rel"], "moment_residual_rel": eq["moment_residual_rel"]},
        "reference": ref, "note": res["stress_recovery"],
        "grid": {"nx": nx, "ny": ny, "lo": lo, "hi": hi, "values": [[None if inside[j, i] else round(float(F[j, i]), 4) for i in range(nx)] for j in range(ny)]},
    }
    return json.loads(json.dumps(out, default=float))


def main() -> None:
    try:
        job = json.loads(sys.stdin.read())
        out = run(job)
    except Exception as e:
        out = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"}
    sys.stdout.write(json.dumps(out))


if __name__ == "__main__":
    main()

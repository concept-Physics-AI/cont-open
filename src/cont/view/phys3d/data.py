"""렌더러 데이터 계약을 만든다. 계산은 기존 계산기만 한다(보: structure.calc, 열: packs.heat.fd). 이 모듈은 값을 새로 만들지 않고 모양만 바꾼다.

계약: {schema, target_id, version, kind, units, geometry, results, time, provenance}
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any

import numpy as np

from cont.packs.heat import fd
from cont.structure.calc import SOURCE as BEAM_SOURCE, beam_deflection
from cont.structure.scene3d import beam_scene
from cont.structure.spec import BeamSpec, Load, Support
from cont.view.phys3d import runlog

SCHEMA = 1
K0 = 273.15
MAX_INTERNAL_STEPS = 4000
LIMITS = {"nx": (11, 41), "steps": (10, 120)}
MATERIALS = {                                       # 열확산계수 α(m²/s): 대표값(문헌 근사). 사용자가 직접 바꿀 수 있다
    "steel": {"label": "강철", "alpha": 1.2e-5},
    "aluminum": {"label": "알루미늄", "alpha": 9.7e-5},
    "copper": {"label": "구리", "alpha": 1.1e-4},
    "glass": {"label": "유리", "alpha": 5.0e-7},
}


class ViewerDataError(ValueError):
    pass


def _num(params: dict[str, Any], key: str, default: float, lo: float, hi: float) -> float:
    v = params.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise ViewerDataError(f"{key}={v!r}: {lo:g}~{hi:g} 범위의 유한한 수여야 합니다")
    return float(v)


def _fp(d: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(d, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


# --- 보 ---
def beam_payload(params: dict[str, Any]) -> dict[str, Any]:
    """양 끝 핀·롤러 단순 지지보의 중앙(또는 load_at) 집중하중. 입력: length·width·depth(mm), load_n(N), load_at(mm), e_mpa(MPa)."""
    runlog.record("beam", "data.beam_payload")
    L = _num(params, "length", 400.0, 50.0, 5000.0)
    w = _num(params, "width", 20.0, 2.0, 500.0)
    d = _num(params, "depth", 30.0, 2.0, 500.0)
    P = _num(params, "load_n", 1000.0, 0.0, 1e7)
    a = _num(params, "load_at", L / 2 if "load_at" not in params else params["load_at"], 0.0, L)
    E = _num(params, "e_mpa", 200000.0, 1.0, 1e7)
    if P <= 0:
        raise ViewerDataError("load_n은 0보다 커야 합니다")
    beam = BeamSpec(length=L, width=w, depth=d, supports=(Support("support.left", 0.0, "pin"), Support("support.right", L, "roller")),
                    loads=(Load("load.main", a, P),), name="보", dimension_status="user_input")
    calc = beam_deflection(beam, E)
    scene = beam_scene(beam, calc)
    if not calc.get("supported"):
        raise ViewerDataError(calc.get("reason", "지원하지 않는 조건입니다"))
    return {"schema": SCHEMA, "target_id": "beam.review", "version": beam.version[:12], "kind": "beam",
            "units": {"length": "mm", "load": "N", "E": "MPa", "deflection": "mm"},
            "geometry": scene,
            "results": {"deflection": {"x_mm": calc["x_mm"], "y_mm": calc["y_mm"], "max_mm": calc["max_deflection_mm"], "max_at_x_mm": calc["max_at_x_mm"],
                                       "label": calc["label"], "inputs": calc["inputs"], "fingerprint": calc["inputs_fingerprint"]}},
            "time": {"kind": "static", "physical_time": None, "note": "정적 해석입니다. 하중 전환 재생은 설명용이며 진동·시간 응답이 아닙니다."},
            "provenance": {"source": BEAM_SOURCE, "method": "해석해(오일러-베르누이, 선형 탄성·작은 변형)",
                           "support_scope": "양 끝 핀·롤러 단순 지지, 하중 하나", "display_scale": "표시 전용(실제 변위와 구분)",
                           "mesh": "렌더링용(CAD 형상 아님)"}}


# --- 열전달(2차원 판, 네 변 온도 고정) ---
def heat_payload(params: dict[str, Any], _nx_cap: int = 0) -> dict[str, Any]:
    """2차원 판의 냉각. 입력: lx·ly·thickness(mm), material 또는 alpha(m²/s), t_init·t_edge(°C), duration(s), nx, steps."""
    runlog.record("heat", "data.heat_payload")
    lx = _num(params, "lx", 100.0, 5.0, 2000.0)
    ly = _num(params, "ly", 60.0, 5.0, 2000.0)
    th = _num(params, "thickness", 10.0, 1.0, 200.0)
    if "alpha" in params:
        alpha, mat = _num(params, "alpha", 1.2e-5, 1e-8, 1e-3), "custom"
    else:
        mat = params.get("material", "steel")
        if mat not in MATERIALS:
            raise ViewerDataError(f"material은 {list(MATERIALS)} 중 하나여야 합니다")
        alpha = MATERIALS[mat]["alpha"]
    t0 = _num(params, "t_init", 200.0, -50.0, 1500.0)
    te = _num(params, "t_edge", 20.0, -50.0, 1500.0)
    dur = _num(params, "duration", 60.0, 0.1, 1e6)
    nx = int(_num(params, "nx", 31, LIMITS["nx"][0], _nx_cap or LIMITS["nx"][1]))
    steps = int(_num(params, "steps", 60, *LIMITS["steps"]))
    ny = max(LIMITS["nx"][0], min(LIMITS["nx"][1], int(round(nx * ly / lx))))
    plate = fd.Plate2D(lx / 1000.0, ly / 1000.0, alpha, te + K0, lambda X, Y: np.full_like(X, t0 + K0), dur)
    # 크랭크-니콜슨은 시간 간격이 크면 불연속 초기 조건 근처에서 진동해 가장자리 온도 아래로 내려간다(최대 원리 위반).
    # 표시 프레임 수(steps)는 그대로 두고, 계산기에 주는 내부 단계 수만 가장 큰 고유값 기준 z=α·dt·(1/hx²+1/hy²)·2 ≤ 1 이 되도록 늘린다(계산기는 바꾸지 않는다).
    hx, hy = lx / 1000.0 / (nx - 1), ly / 1000.0 / (ny - 1)
    dt_max = 1.0 / (2.0 * alpha * (1.0 / hx ** 2 + 1.0 / hy ** 2))
    sub = max(1, int(math.ceil(dur / steps / dt_max)))
    if not _nx_cap and steps * sub > MAX_INTERNAL_STEPS:
        raise ViewerDataError(f"이 조건은 안정한 계산에 내부 {steps * sub}단계가 필요해 한도({MAX_INTERNAL_STEPS})를 넘습니다. 계산 시간·격자·재질을 조정하세요")
    sol = fd.solve_2d(plate, nx, ny, steps * sub)
    T = sol.temperature[::sub] - K0
    times = sol.times[::sub]
    lo, hi = float(T.min()), float(T.max())
    undershoot, overshoot = max(0.0, min(te, t0) - lo), max(0.0, hi - max(te, t0))
    inputs = {"lx_mm": lx, "ly_mm": ly, "thickness_mm": th, "alpha": alpha, "t_init_C": t0, "t_edge_C": te, "duration_s": dur, "nx": nx, "ny": ny, "steps": steps}
    return {"schema": SCHEMA, "target_id": "plate.review", "version": _fp(inputs), "kind": "heat",
            "units": {"length": "mm", "temperature": "°C", "time": "s", "alpha": "m²/s"},
            "geometry": {"kind": "plate", "size_mm": {"lx": lx, "ly": ly, "thickness": th}, "material": mat,
                         "material_label": MATERIALS.get(mat, {}).get("label", "직접 입력"), "cad": False},
            "results": {"temperature": {"nx": nx, "ny": ny, "x_mm": [round(v * 1000, 6) for v in sol.x.tolist()], "y_mm": [round(v * 1000, 6) for v in sol.y.tolist()],
                                        "frames": [[round(float(v), 4) for v in f.ravel()] for f in T], "min": lo, "max": hi,
                                        "inputs": inputs, "fingerprint": _fp(inputs),
                                        "quality": {"internal_steps": steps * sub, "substeps_per_frame": sub, "resolved_from_s": round((2.0 * max(hx, hy)) ** 2 / alpha, 3), "resolution_ok": (2.0 * max(hx, hy)) ** 2 / alpha <= 0.5 * dur, "undershoot_C": round(undershoot, 4), "overshoot_C": round(overshoot, 4),
                                                    "note": "가장자리·초기 온도 범위를 벗어난 값은 수치 진동입니다(0이어야 정상)."}}},
            "time": {"kind": "physical", "unit": "s", "times": [round(float(t), 6) for t in times], "interpolation": "none",
                     "note": "계산기가 낸 시각별 프레임을 그대로 보입니다. 프레임 사이는 보간하지 않고 가장 가까운 계산 프레임을 보여 줍니다."},
            "provenance": {"source": "packs.heat.fd.solve_2d", "method": "유한차분(중심차분 · 크랭크-니콜슨), 네 변 온도 고정, 초기 온도 균일",
                           "support_scope": "2차원 판(두께 방향 온도 균일 가정). 두께는 표시용이며 적층체·대류 경계는 이 사례에서 다루지 않음",
                           "mesh": "렌더링용(CAD 형상 아님)"}}


def heat_reference(params: dict[str, Any], frame: int) -> np.ndarray:
    """검증용 해석해(균일 초기·네 변 고정의 이중 푸리에 급수, °C). 화면 데이터에는 쓰지 않는다."""
    p = heat_payload(params)
    inp = p["results"]["temperature"]["inputs"]
    t = p["time"]["times"][frame]
    lx, ly, a = inp["lx_mm"] / 1000.0, inp["ly_mm"] / 1000.0, inp["alpha"]
    X, Y = np.meshgrid(np.array(p["results"]["temperature"]["x_mm"]) / 1000.0, np.array(p["results"]["temperature"]["y_mm"]) / 1000.0)
    s = np.zeros_like(X)
    for m in range(1, 80, 2):
        for n in range(1, 80, 2):
            s += 16.0 / (math.pi ** 2 * m * n) * np.sin(m * math.pi * X / lx) * np.sin(n * math.pi * Y / ly) * math.exp(-a * math.pi ** 2 * (m * m / lx ** 2 + n * n / ly ** 2) * t)
    return inp["t_edge_C"] + (inp["t_init_C"] - inp["t_edge_C"]) * s


def heat_verification(params: dict, frames: tuple[int, ...] | None = None) -> dict:
    """열 결과의 정확도 검증(반올림 전 값). ① 이중 푸리에 급수 기준해와의 차이(초기·중간·후반 프레임)
    ② 격자 2배 세분화·내부 시간 간격 절반과의 차이(수렴). 화면 표시는 이 값을 반올림 없이 기록한다."""
    base = heat_payload(params)
    Tb = base["results"]["temperature"]
    nx, ny = Tb["nx"], Tb["ny"]
    n = len(base["time"]["times"]) - 1
    frames = frames or tuple(sorted({max(1, n // 20), n // 4, n // 2, n}))
    ref = []
    for fr in frames:
        r = heat_reference(params, fr)
        g = np.array(Tb["frames"][fr], dtype=float).reshape(r.shape)
        d = g - r
        ref.append({"frame": fr, "t_s": base["time"]["times"][fr], "max_abs_err_C": float(np.abs(d).max()), "rms_err_C": float(np.sqrt((d ** 2).mean()))})
    fine = heat_payload({**params, "nx": 2 * nx - 1}, _nx_cap=2 * nx - 1)
    Tf = fine["results"]["temperature"]
    conv = []
    for fr in frames:
        a = np.array(Tb["frames"][fr], dtype=float).reshape(ny, nx)
        b = np.array(Tf["frames"][fr], dtype=float).reshape(Tf["ny"], Tf["nx"])[::2, ::2]
        if a.shape == b.shape:
            conv.append({"frame": fr, "max_abs_diff_vs_2x_grid_C": float(np.abs(a - b).max())})
    return {"vs_reference": ref, "grid_convergence": conv, "grid": [nx, ny], "internal_steps": Tb["quality"]["internal_steps"]}

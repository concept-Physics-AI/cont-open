"""FEM 경로(gmsh + scikit-fem) 기준 시험: STEP → 격자 → 선형 탄성 정적 → 독립 해석해·격자 수렴·힘 평형.
도구가 없으면 건너뛰며, 건너뛴 실행은 FEM 인수로 인정하지 않는다."""
from __future__ import annotations

import math

import numpy as np
import pytest

from cont.view.phys3d import cad, fem

pytestmark = pytest.mark.skipif(not (fem.available() and cad.available()), reason="gmsh/scikit-fem/OCP 없음 — FEM 인수 불가")
E, NU, P = 200000.0, 0.3, 1000.0
L, W, H = 400.0, 20.0, 30.0           # CAD 보: x=폭, y=높이, z=길이


def beam_request(step, h, s=None):
    s = s if s is not None else H          # 하중 분포 반폭(z): 점하중 특이성을 피하려고 윗면에 퍼뜨린다
    return fem.SolveRequest(
        step_path=str(step), material=fem.Material("강재(테스트 입력)", E, NU, "사용자 확정(시험용)"), mesh_size_mm=h,
        supports=[{"name": "왼쪽 받침선", "test": lambda x, y, z: (abs(y) < 1e-6) & (abs(z) < 1e-6), "fix": (False, True, True)},
                  {"name": "오른쪽 받침선", "test": lambda x, y, z: (abs(y) < 1e-6) & (abs(z - L) < 1e-6), "fix": (False, True, False)},
                  {"name": "강체 이동 방지(폭 방향 한 점)", "test": lambda x, y, z: (abs(x - W / 2) < 1e-6) & (abs(y) < 1e-6) & (abs(z) < 1e-6), "fix": (True, False, False)}],
        loads=[{"name": "가운데 하중", "force_n": (0.0, -P, 0.0), "region": lambda x, y, z: ((abs(y - H) < 1e-6) & (abs(z - L / 2) <= s)).astype(float)}],
        notes=["보 윗면 가운데 띠에 분포시킨 하중(점하중 아님)", "받침은 양 끝 아랫변 선 지지"])


@pytest.fixture(scope="module")
def beam_step(tmp_path_factory):
    m = cad.build("beam", {"length": L, "width": W, "depth": H})
    return cad.export_step(m, tmp_path_factory.mktemp("fem") / "beam.step")


def analytic():
    I = W * H ** 3 / 12
    bend = P * L ** 3 / (48 * E * I)
    G = E / (2 * (1 + NU))
    shear = P * L / (4 * (5 / 6) * G * W * H)             # Timoshenko 전단 보정(κ=5/6 가정)
    return bend, bend + shear


def test_beam_reference_against_analytic_and_equilibrium(beam_step):
    """독립 해석해(오일러 굽힘 + 티모셴코 전단 보정)와 비교하고 하중·반력 평형을 확인한다.
    짧은 보(L/h≈13)라 전단 처짐(약 1.6%)이 있어 오일러 식과는 가정 차이로 달라진다."""
    res = fem.solve(beam_request(beam_step, 6.0, s=10.0))
    bend, timo = analytic()
    mid = -fem.displacement_at(res, 1, W / 2, 0.0, L / 2, 1.0)          # 가운데 아랫면 처짐
    assert res["ok"] and len(res["step_sha256"]) == 64 and res["mesh"]["inverted"] == 0
    assert res["equilibrium"]["residual_rel"] < 1e-8
    assert res["equilibrium"]["reaction_N"][1] == pytest.approx(P, rel=1e-8)
    assert mid == pytest.approx(timo, rel=0.01)
    assert 0.005 < mid / bend - 1 < 0.03                                 # 오일러 식과의 차이는 전단 처짐 크기와 같은 자릿수


def test_mesh_refinement_converges_and_run_state_recorded(beam_step):
    d = []
    for h in (12.0, 8.0, 6.0):
        run = fem.RunState()
        r = fem.solve(beam_request(beam_step, h, s=10.0), run)
        d.append(-fem.displacement_at(r, 1, W / 2, 0.0, L / 2, 1.0))
        assert [x["state"] for x in run.log] == ["meshing", "solving", "done"]
        assert r["mesh"]["inverted"] == 0 and r["mesh"]["dofs"] > 0
    assert abs(d[2] - d[1]) / d[2] < 0.005 and abs(d[1] - d[0]) / d[1] < 0.02      # 격자를 줄이면 값이 안정된다


def test_missing_support_region_reports_reason(beam_step):
    req = beam_request(beam_step, 10.0)
    req.supports[0]["test"] = lambda x, y, z: (z > 1e9)
    with pytest.raises(fem.FemError, match="지지"):
        fem.solve(req)

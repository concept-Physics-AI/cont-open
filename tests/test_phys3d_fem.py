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


def analytic(kappa: float = 5 / 6) -> tuple[float, float]:
    """독립 해석해(중립축 가운데 처짐). 가정: 단순지지·가운데 집중 하중 P·직사각형 단면 b×h·등방 선형 탄성(E, ν)·
    티모셴코 전단 보정계수 κ(기본 5/6, Cowper 식 κ=10(1+ν)/(12+11ν)도 비교 가능)."""
    I = W * H ** 3 / 12
    bend = P * L ** 3 / (48 * E * I)
    G = E / (2 * (1 + NU))
    return bend, bend + P * L / (4 * kappa * G * W * H)


def mid_neutral(res):
    """비교 정의: 보 가운데 단면(z=L/2) 폭 중앙·중립축(y=H/2)의 y 방향 처짐을 요소 보간으로 구한다(절점 평균 아님)."""
    return -fem.displacement_probe(res, 1, (W / 2, H / 2, L / 2))


def test_beam_reference_against_analytic_and_equilibrium(beam_step):
    res = fem.solve(beam_request(beam_step, 6.0, s=1.5))               # 하중 띠를 좁혀 집중 하중에 가깝게
    bend, timo = analytic()
    cowper = analytic(10 * (1 + NU) / (12 + 11 * NU))[1]
    d = mid_neutral(res)
    assert res["ok"] and len(res["step_sha256"]) == 64 and res["mesh"]["inverted"] == 0
    eq = res["equilibrium"]
    assert eq["residual_rel"] < 1e-8 and eq["moment_residual_rel"] < 1e-8 and eq["free_dof_residual_rel"] < 1e-8
    assert eq["reaction_N"][1] == pytest.approx(P, rel=1e-8)
    assert d == pytest.approx(timo, rel=0.005)                          # κ=5/6 티모셴코
    assert d == pytest.approx(cowper, rel=0.005)                        # κ 선택 차이(약 0.1%)는 허용 폭보다 작다
    assert 0.01 < d / bend - 1 < 0.025                                  # 오일러 식과의 차이는 전단 보정 크기(1.6%)와 같은 범위


def test_load_distribution_effect_is_quantified_separately(beam_step):
    """하중 띠 폭만 바꿔 분포 영향을 따로 잰다(같은 격자·같은 지정 위치). 폭이 넓을수록 처짐이 약간 작아진다."""
    d = {s: mid_neutral(fem.solve(beam_request(beam_step, 6.0, s=s))) for s in (0.5, 1.5, 10.0, 20.0)}
    assert d[0.5] > d[1.5] > d[10.0] > d[20.0]
    assert (d[0.5] - d[10.0]) / d[0.5] < 0.005                          # 분포 영향은 0.5% 미만(해석식 비교 허용 폭의 일부)


def test_mesh_refinement_same_physical_point(beam_step):
    d = []
    for h in (12.0, 8.0, 6.0):
        run = fem.RunState()
        r = fem.solve(beam_request(beam_step, h, s=10.0), run)
        d.append(mid_neutral(r))
        assert [x["state"] for x in run.log] == ["meshing", "solving", "done"]
        assert r["mesh"]["inverted"] == 0 and r["mesh"]["dofs"] > 0
    assert abs(d[2] - d[1]) / d[2] < 0.003 and abs(d[1] - d[0]) / d[1] < 0.02


def test_missing_support_region_reports_reason(beam_step):
    req = beam_request(beam_step, 10.0)
    req.supports[0]["test"] = lambda x, y, z: (z > 1e9)
    with pytest.raises(fem.FemError, match="지지"):
        fem.solve(req)


def test_empty_load_region_rejected(beam_step):
    req = beam_request(beam_step, 10.0)
    req.loads[0]["region"] = lambda x, y, z: np.zeros_like(x)
    with pytest.raises(fem.FemError, match="하중"):
        fem.solve(req)


@pytest.mark.parametrize("e,nu,msg", [(0.0, 0.3, "탄성계수"), (-5.0, 0.3, "탄성계수"), (float("nan"), 0.3, "탄성계수"), (200000.0, 0.5, "푸아송"), (200000.0, -1.0, "푸아송")])
def test_material_range_rejected(beam_step, e, nu, msg):
    req = beam_request(beam_step, 10.0)
    req.material = fem.Material("범위 밖", e, nu, "시험")
    with pytest.raises(fem.FemError, match=msg):
        fem.solve(req)


def test_zero_load_and_missing_support_rejected(beam_step):
    req = beam_request(beam_step, 10.0)
    req.loads[0]["force_n"] = (0.0, 0.0, 0.0)
    with pytest.raises(fem.FemError, match="하중"):
        fem.solve(req)
    req2 = beam_request(beam_step, 10.0)
    req2.supports = []
    with pytest.raises(fem.FemError, match="지지"):
        fem.solve(req2)


def test_under_constrained_model_rejected(beam_step):
    """강체 이동·회전을 막지 못하는 구속(왼쪽 받침선의 y만 고정)은 계산하지 않고 거절한다."""
    req = beam_request(beam_step, 10.0)
    req.supports = [{"name": "y만 고정", "test": lambda x, y, z: (abs(y) < 1e-6) & (abs(z) < 1e-6), "fix": (False, True, False)}]
    with pytest.raises(fem.FemError, match="구속"):
        fem.solve(req)


def test_probe_outside_mesh_rejected(beam_step):
    res = fem.solve(beam_request(beam_step, 10.0))
    with pytest.raises(fem.FemError):
        fem.displacement_probe(res, 1, (500.0, 500.0, 500.0))

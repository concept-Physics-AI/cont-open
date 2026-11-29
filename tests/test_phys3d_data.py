"""물리 뷰어 데이터 계약 검증(계산 기반 결과). 보는 해석해, 열은 이중 푸리에 급수 기준과 대조한다.
화면·렌더러 품질은 별도(브라우저 증거)로 확인한다."""
from __future__ import annotations

import numpy as np
import pytest

from cont.view.phys3d import data


def test_beam_matches_analytic_1000n():
    p = data.beam_payload({"load_n": 1000})
    assert p["kind"] == "beam"
    assert p["results"]["deflection"]["max_mm"] == pytest.approx(0.148148, abs=1e-5)
    assert p["time"]["kind"] == "static" and p["time"]["physical_time"] is None


def test_beam_scales_linearly_with_load():
    a = data.beam_payload({"load_n": 1000})["results"]["deflection"]["max_mm"]
    b = data.beam_payload({"load_n": 2500})["results"]["deflection"]["max_mm"]
    assert b / a == pytest.approx(2.5, rel=1e-6)


def test_heat_respects_maximum_principle():
    q = data.heat_payload({"material": "steel"})["results"]["temperature"]
    assert q["min"] >= 20.0 - 1e-9 and q["max"] <= 200.0 + 1e-9
    assert q["quality"]["undershoot_C"] == 0.0 and q["quality"]["overshoot_C"] == 0.0


def test_heat_vs_fourier_reference_steel():
    h = data.heat_payload({"material": "steel"})
    T = h["results"]["temperature"]
    for frame, tol in ((15, 0.6), (30, 0.2), (60, 0.1)):
        ref = data.heat_reference({"material": "steel"}, frame)
        got = np.array(T["frames"][frame]).reshape(ref.shape)
        assert np.abs(got - ref).max() < tol


def test_heat_time_is_not_interpolated_and_monotone():
    h = data.heat_payload({})
    assert h["time"]["interpolation"] == "none"
    t = h["time"]["times"]
    assert all(b > a for a, b in zip(t, t[1:]))


def test_underresolved_case_is_flagged():
    q = data.heat_payload({"material": "glass"})["results"]["temperature"]["quality"]
    assert q["resolution_ok"] is False


def test_out_of_range_input_rejected():
    with pytest.raises(data.ViewerDataError):
        data.beam_payload({"load_n": -5})


def test_verification_reports_unrounded_errors_and_convergence():
    v = data.heat_verification({"material": "steel"})
    assert all(isinstance(r["max_abs_err_C"], float) for r in v["vs_reference"])
    late = v["vs_reference"][-1]["max_abs_err_C"]
    early = v["vs_reference"][0]["max_abs_err_C"]
    assert 0 < late < early  # 반올림해서 0이 되지 않고, 초기 구간 오차가 더 크다
    assert v["grid_convergence"][-1]["max_abs_diff_vs_2x_grid_C"] < v["grid_convergence"][0]["max_abs_diff_vs_2x_grid_C"]


def test_glass_default_grid_is_not_converged():
    v = data.heat_verification({"material": "glass"})
    assert v["grid_convergence"][-1]["max_abs_diff_vs_2x_grid_C"] > 0.5

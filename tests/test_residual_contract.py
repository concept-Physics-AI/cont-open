"""잔차 계약 시험: 종류 구분, 빈 상태, 정렬 실패, 출처 표식, 표시 곡선 거절, JSON 왕복·해시."""
import copy
import json

import numpy as np
import pytest

from cont.residual import (KINDS, ObservationOperator, ResidualError, ResidualRecord, ResidualRefused, build_observation_residual, empty_state,
                           from_json, request_residual, to_json)


def _op(**kw):
    base = dict(sensor_direction="z", coordinate_map={"sensor_x_m": 0.5, "model_node": "x=0.5"}, unit="mm", dt_s=1.0, max_gap_s=2.0)
    base.update(kw)
    return ObservationOperator(**base)


def _build(origin="synthetic_test", t_obs=None, y_obs=None, obs_unit="mm", pred_unit="mm", t_pred=(0.0, 1.0, 2.0, 3.0), op=None, **kw):
    t_obs = np.arange(0.0, 5.0) if t_obs is None else t_obs
    y_obs = np.array([1.0, 2.0, 3.0, 4.0, 5.0]) if y_obs is None else y_obs
    tp = np.array(t_pred)
    return build_observation_residual(origin=origin, t_obs=t_obs, y_obs=y_obs, obs_unit=obs_unit, t_pred=tp, y_pred=np.array([1.0, 1.5, 3.0, 3.0])[: tp.size],
                                      pred_unit=pred_unit, positions=[0.5] * tp.size, op=op or _op(), **kw)


def test_kinds_are_separate_and_not_a_single_score():
    assert set(KINDS) == {"observation_difference", "physics_equation", "boundary_initial", "conservation", "numerical"}


def test_empty_state_has_no_numbers():
    for t, y in ((None, None), ([], [])):
        r = build_observation_residual(origin="real_measurement", t_obs=t, y_obs=y, obs_unit="mm", t_pred=[0.0], y_pred=[1.0], pred_unit="mm", positions=[0.5], op=_op())
        assert r["status"] == "no_observation" and r["values"] is None and r["validated_against_real"] is False
        assert r["reason"] and r["next_action"]
        assert "0.0" not in json.dumps(r) and "residual" not in r
    assert empty_state("conservation")["kind_label"] == KINDS["conservation"]


def test_ready_residual_sign_and_units():
    rec = _build(obs_unit="m", y_obs=np.array([1.0, 2.0, 3.0, 4.0, 5.0]) / 1000)   # m로 올린 관측을 mm로 맞춘다
    assert rec.status == "ready" and rec.unit == "mm" and rec.sign_convention == "y_obs - H(y_pred)"
    assert rec.raw == pytest.approx([0.0, 0.5, 0.0, 1.0])
    assert rec.uncertainty is None and rec.to_dict()["uncertainty"] == "unknown"


def test_partial_with_gap_keeps_mask_and_no_filled_values():
    t = np.array([0.0, 1.0, 2.0, 9.0, 10.0])
    rec = _build(t_obs=t, t_pred=(0.0, 1.0, 5.0, 10.0), op=_op(max_gap_s=2.0))
    assert rec.status == "partial" and rec.valid_mask == [True, True, False, True] and rec.raw[2] is None and rec.reason


def test_alignment_failures_carry_reason_and_no_values():
    cases = [dict(obs_unit="degC"),                       # 차원 다름
             dict(obs_unit="furlong"),                    # 모르는 단위
             dict(t_pred=(0.0, 1.0, 50.0, 60.0)),         # 외삽
             dict(op=_op(dt_s=None)),                     # 정렬 설정 없음
             dict(t_obs=np.array([0.0, 0.0, 1.0, 2.0, 3.0]))]   # 중복 시각
    for kw in cases:
        r = _build(**kw)
        assert isinstance(r, ResidualRecord) and r.status == "alignment_failed" and r.reason and r.raw == [] and not r.validated_against_real
        r.validate()


def test_synthetic_and_analytic_never_validated_against_real():
    for origin in ("synthetic_test", "analytic_reference"):
        rec = _build(origin=origin)
        assert rec.validated_against_real is False and rec.synthetic_only_marker is True and rec.to_dict()["validated_against_real"] is False
    assert _build(origin="real_measurement").validated_against_real is True
    with pytest.raises(ResidualError):
        d = _build().to_dict(); d["synthetic_only_marker"] = False; ResidualRecord.from_dict(d)


def test_display_curve_requests_refused():
    for kind in KINDS:
        with pytest.raises(ResidualRefused):
            request_residual(kind, "beam_display_curve")
    with pytest.raises(ResidualRefused, match="표시 곡선"):
        request_residual("physics_equation", "beam_display_curve")
    request_residual("physics_equation", "solver_grid")        # 솔버 격자는 허용
    with pytest.raises(ResidualRefused):
        request_residual("nonsense", "solver_grid")


def test_json_roundtrip_and_hash():
    rec = _build(t_obs=np.array([0.0, 1.0, 2.0, 9.0, 10.0]), t_pred=(0.0, 1.0, 5.0, 10.0), normalization_scale=2.0, normalization_basis="관측 최댓값 5 mm", uncertainty=0.1)
    back = from_json(to_json(rec))
    assert back == rec and back.data_hash == rec.data_hash and back.normalized[0] == rec.raw[0] / 2 and back.normalized[2] is None


def test_tamper_detected():
    d = _build().to_dict()
    bad = copy.deepcopy(d); bad["raw"][1] = 9.0
    with pytest.raises(ResidualError, match="해시"):
        ResidualRecord.from_dict(bad)
    bad = copy.deepcopy(d); bad["validated_against_real"] = True
    with pytest.raises(ResidualError):
        ResidualRecord.from_dict(bad)
    with pytest.raises(ResidualError):
        from_json('{"schema": 1}')


def test_validate_rules():
    rec = _build()
    for change in (dict(valid_mask=[True, True, True, False]), dict(normalized=[0.0] * 4), dict(kind="bogus"), dict(origin="guess"),
                   dict(status="no_observation"), dict(uncertainty=-1.0), dict(raw=[0.0, 0.0, 0.0, float("nan")])):
        d = {**rec.__dict__, **change}
        with pytest.raises(ResidualError):
            ResidualRecord(**d).validate()
    with pytest.raises(ResidualError):
        ResidualRecord(**{**rec.__dict__, "operator": None}).validate()       # 관측 차이에는 H가 필요


def test_file_roundtrip_in_tmp(tmp_path):
    rec = _build()
    p = tmp_path / "r.json"
    p.write_text(to_json(rec), encoding="utf-8")
    assert from_json(p.read_text(encoding="utf-8")).data_hash == rec.data_hash

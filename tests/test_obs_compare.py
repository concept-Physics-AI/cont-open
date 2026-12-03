"""C41 관측 비교 계약 시험. 자료는 모두 테스트용 합성 관측이다(실측이 아니다)."""
import math

import numpy as np
import pytest

from cont.obs import (CompareConfig, ComparisonLedger, ObsError, OverwriteRefused, Prediction, compare, load_raw, reopen_state)

REF = {"run_id": "r1", "result_id": "res1", "sha256": "ab" * 32}


def raw(csv, **kw):
    kw.setdefault("sensors", {"T1": "S1"})
    kw.setdefault("origin", "test_synthetic")
    return load_raw(csv, source_name="obs.csv", **kw)


def pred(t=(0, 1, 2, 3, 4), v=(10, 11, 12, 13, 14), unit="degC", t_unit="s", **kw):
    return Prediction(REF, kw.pop("sensor_id", "S1"), np.array(t, float), np.array(v, float), unit, t_unit, **kw)


CSV = "t [s],T1 [degC]\n0,10.5\n1,11.5\n2,12.5\n3,13.5\n"


def test_basic_difference_sign_unit_and_label():
    o = raw(CSV)
    c = compare(o, pred(), CompareConfig("T1"))
    assert c.status == "compared" and c.n_valid == 4 and c.sign == "obs - pred"
    assert np.allclose(c.diff, 0.5) and c.diff_unit == "ddegC" and c.unit == "degC"
    assert o.origin_label == "테스트용 합성 관측"
    assert c.uncertainty == {"state": "not_estimated", "value": None}      # 0이 아니다


def test_raw_fields_preserved():
    o = raw("t [ms],T1 [degC],T1_quality\n0,10,good\n1000,11,bad\n", calibration={"T1": {"scale": 1.0, "offset": 0.2, "id": "cal-1"}})
    ch = o.channels["T1"]
    assert o.sha256 and o.time_unit == "ms" and np.allclose(o.time_s, [0, 1]) and ch.unit == "degC" and ch.sensor_id == "S1"
    assert ch.quality == ("good", "bad") and ch.calibration["id"] == "cal-1" and np.allclose(o.time_raw, [0, 1000])


def test_same_filename_different_content_is_distinct():
    a, b = raw(CSV), raw(CSV.replace("10.5", "10.6"))
    assert a.source_name == b.source_name and a.sha256 != b.sha256 and a.source_id != b.source_id
    ca, cb = compare(a, pred(), CompareConfig("T1")), compare(b, pred(), CompareConfig("T1"))
    assert ca.provenance_hash != cb.provenance_hash


def test_missing_not_filled_with_zero():
    o = raw("t [s],T1 [degC]\n0,10\n1,\n2,N/A\n3,13\n")
    assert o.channels["T1"].missing_reason == ("", "missing", "nonnumeric", "")
    c = compare(o, pred(), CompareConfig("T1"))
    assert c.n_valid == 2 and c.exclusion_counts == {"missing": 1, "nonnumeric": 1}
    assert math.isnan(c.obs[1]) and math.isnan(c.diff[1])
    assert c.summary["n_valid"] == 2 and not np.any(c.diff[~c.mask] == 0)


def test_saturation_excluded():
    o = raw("t [s],T1 [degC]\n0,10\n1,150\n2,12\n", saturation={"T1": (-50.0, 150.0)})
    c = compare(o, pred(), CompareConfig("T1"))
    assert c.reasons == ("", "saturated", "") and c.n_valid == 2


def test_bad_quality_excluded():
    o = raw("t [s],T1 [degC],T1_quality\n0,10,ok\n1,11,bad\n")
    c = compare(o, pred(), CompareConfig("T1"))
    assert c.reasons == ("", "quality_bad")


def test_duplicate_time_rejected_or_excluded_explicitly():
    o = raw("t [s],T1 [degC]\n0,10\n1,11\n1,99\n2,12\n")
    assert o.issues["duplicates"] == 1
    c = compare(o, pred(), CompareConfig("T1"))
    assert c.status == "error" and c.code == "duplicate_time" and c.diff is None
    c2 = compare(o, pred(), CompareConfig("T1", on_duplicate="exclude_later"))
    assert c2.reasons == ("", "", "duplicate_time", "") and c2.n_valid == 3


def test_reversed_time_rejected_or_sorted_with_raw_axis_kept():
    o = raw("t [s],T1 [degC]\n0,10\n2,12\n1,11\n3,13\n")
    assert compare(o, pred(), CompareConfig("T1")).code == "reversed_time"
    c = compare(o, pred(), CompareConfig("T1", on_reverse="sort"))
    assert c.status == "compared" and np.allclose(c.t_s, [0, 1, 2, 3]) and "sorted_by_time" in c.flags
    assert c.provenance["alignment"]["raw_time_s"] == [0.0, 2.0, 1.0, 3.0] and c.provenance["alignment"]["order"] == [0, 2, 1, 3]


def test_large_gap_flagged_not_interpolated():
    o = raw("t [s],T1 [degC]\n0,10\n1,11\n50,60\n")
    c = compare(o, pred(t=(0, 1, 50), v=(10, 11, 60)), CompareConfig("T1", max_gap_s=5.0))
    assert c.n_total == 3 and c.n_valid == 3 and any(f.startswith("observation_gap") for f in c.flags)
    assert c.provenance["alignment"]["observation_interpolated"] is False


def test_prediction_gap_not_interpolated_when_limited():
    o = raw("t [s],T1 [degC]\n0,10\n25,35\n50,60\n")
    c = compare(o, pred(t=(0, 50), v=(10, 60)), CompareConfig("T1", pred_max_gap_s=10.0))
    assert c.reasons == ("", "no_prediction_at_time", "") and c.n_valid == 2
    c2 = compare(o, pred(t=(0, 50), v=(10, 60)), CompareConfig("T1", pred_interp="none"))
    assert c2.reasons[1] == "no_prediction_at_time"


def test_unit_conversion_mm_m_applied():
    o = raw("t [s],d [mm]\n0,1000\n1,2000\n", sensors={"d": "S1"})
    c = compare(o, pred(v=(1, 2), t=(0, 1), unit="m"), CompareConfig("d"))
    assert c.status == "compared" and np.allclose(c.diff, 0.0)          # 단위를 맞춘 뒤 뺀다. 1000 − 1 이 아니다


def test_unit_dimension_confusion_rejected():
    o = raw("t [s],d [mm]\n0,1\n1,2\n", sensors={"d": "S1"})
    c = compare(o, pred(v=(1, 2), t=(0, 1), unit="ms"), CompareConfig("d"))
    assert c.status == "error" and c.code == "unit_mismatch" and c.diff is None


def test_missing_unit_not_guessed():
    with pytest.raises(Exception) as e:
        raw("t,T1 [degC]\n0,1\n1,2\n")
    assert e.value.code == "unit_missing"
    o = raw("t [s],T1\n0,1\n1,2\n")
    assert compare(o, pred(), CompareConfig("T1")).code == "unit_missing"


def test_ms_time_axis_converted_against_prediction_in_seconds():
    o = raw("t [ms],T1 [degC]\n0,10\n1000,11\n2000,12\n")
    c = compare(o, pred(), CompareConfig("T1"))
    assert c.status == "compared" and np.allclose(c.diff, 0.0) and np.allclose(c.t_s, [0, 1, 2])
    c2 = compare(o, pred(t=(0, 1000, 2000), t_unit="ms", v=(10, 11, 12)), CompareConfig("T1"))
    assert np.allclose(c2.diff, 0.0)


def test_clock_mismatch_not_subtracted_directly():
    o = raw(CSV)
    c = compare(o, pred(clock="absolute", clock_ref="UTC"), CompareConfig("T1"))
    assert c.status == "error" and c.code == "clock_mismatch"
    oa = raw(CSV, clock="absolute", clock_ref="KST")
    assert compare(oa, pred(clock="absolute", clock_ref="UTC"), CompareConfig("T1")).code == "clock_mismatch"
    with pytest.raises(Exception) as e:
        raw(CSV, clock="absolute")
    assert e.value.code == "clock_ref_missing"


def test_explicit_time_shift_is_recorded():
    o = raw("t [s],T1 [degC]\n10,10\n11,11\n12,12\n")
    c = compare(o, pred(), CompareConfig("T1", time_shift_s=-10.0))
    assert np.allclose(c.diff, 0.0) and c.provenance["alignment"]["time_shift_s"] == -10.0


def test_delay_not_applied_twice():
    # 센서 지연 2 s. 예측 변환이 이미 2 s를 반영했다면 여기서 다시 적용하지 않는다.
    f = lambda t: 10 + 2 * t
    o = raw("t [s],T1 [degC]\n" + "\n".join(f"{t},{f(t)}" for t in (3, 4, 5)) + "\n")
    tp = np.arange(0, 8.0)
    already = Prediction(REF, "S1", tp, f(tp), "degC", "s", delay_applied_s=2.0)   # 같은 시각의 값이 이미 지연 반영분이라고 선언한 예측
    c = compare(o, already, CompareConfig("T1", sensor_delay_s=2.0))
    assert c.provenance["alignment"]["delay_applied_here_s"] == 0.0 and np.allclose(c.diff, 0.0)
    fresh = Prediction(REF, "S1", tp, f(tp), "degC", "s", delay_applied_s=0.0)
    c2 = compare(o, fresh, CompareConfig("T1", sensor_delay_s=2.0))
    assert c2.provenance["alignment"]["delay_applied_here_s"] == 2.0 and np.allclose(c2.pred, f(np.array([1.0, 2.0, 3.0])))


def test_sensor_and_cad_revision_mismatch_and_unspecified():
    o = raw(CSV)
    assert compare(o, pred(sensor_id="S2"), CompareConfig("T1")).code == "sensor_mismatch"
    assert compare(o, pred(sensor_id=None), CompareConfig("T1")).code == "sensor_unspecified"
    o2 = raw(CSV, cad_revision={"T1": "rev3"})
    assert compare(o2, pred(cad_revision="rev4"), CompareConfig("T1")).code == "cad_revision_mismatch"
    assert compare(o2, pred(cad_revision="rev3"), CompareConfig("T1")).status == "compared"


def test_zero_valid_samples_not_comparable_no_zero_mean():
    o = raw("t [s],T1 [degC]\n0,\n1,N/A\n")
    c = compare(o, pred(), CompareConfig("T1"))
    assert c.status == "not_comparable" and c.code == "no_valid_samples" and c.n_valid == 0
    assert c.summary is None and np.all(np.isnan(c.diff))


def test_outside_prediction_range_excluded():
    o = raw("t [s],T1 [degC]\n0,10\n9,19\n")
    c = compare(o, pred(), CompareConfig("T1"))
    assert c.reasons == ("", "outside_prediction_range") and c.n_valid == 1


def test_observation_only_and_prediction_only_are_not_success():
    o = raw(CSV)
    a = compare(o, None, CompareConfig("T1"))
    b = compare(None, pred(), CompareConfig("T1"))
    assert a.status == "observation_only" and b.status == "prediction_only" and a.diff is None and b.diff is None
    assert compare(None, None, CompareConfig("T1")).status == "error"
    with pytest.raises(ObsError):
        ComparisonLedger().record("x", a)


def test_calibration_recorded_applied_only_when_explicit_and_once():
    cal = {"T1": {"scale": 1.0, "offset": 1.0, "id": "c"}}
    o = raw(CSV, calibration=cal)
    off = compare(o, pred(), CompareConfig("T1"))
    assert "calibration_not_applied" in off.flags and np.allclose(off.diff, 0.5)
    on = compare(o, pred(), CompareConfig("T1", apply_calibration=True))
    assert "calibration_applied" in on.flags and np.allclose(on.diff, 1.5)
    assert np.allclose(o.channels["T1"].values, [10.5, 11.5, 12.5, 13.5])      # 원자료 값은 그대로


def test_ledger_refuses_overwrite_with_changed_raw_and_reopen_state():
    o1, o2 = raw(CSV), raw(CSV.replace("10.5", "10.6"))
    c1, c2 = compare(o1, pred(), CompareConfig("T1")), compare(o2, pred(), CompareConfig("T1"))
    led = ComparisonLedger()
    assert led.record("cmp-1", c1) == "recorded" and led.record("cmp-1", c1) == "unchanged"
    with pytest.raises(OverwriteRefused) as e:
        led.record("cmp-1", c2)
    assert e.value.code == "source_or_config_changed"
    assert led.get("cmp-1")["provenance"]["observation"]["sha256"] == o1.sha256        # 과거 기록 그대로
    assert led.record("cmp-2", c2) == "recorded"                                      # 새 ID로는 저장 가능
    rec = led.get("cmp-1")
    assert reopen_state(rec, o1.sha256)["state"] == "ok"
    assert reopen_state(rec, o2.sha256)["state"] == "source_changed" and reopen_state(rec, None)["state"] == "source_missing"
    assert rec["diff"] == led.get("cmp-1")["diff"]                                    # 다시 열어도 다시 계산하지 않는다


def test_not_comparable_can_be_recorded_and_json_safe():
    import json
    o = raw("t [s],T1 [degC]\n0,\n1,\n")
    c = compare(o, pred(), CompareConfig("T1"))
    led = ComparisonLedger()
    led.record("cmp-0", c)
    json.dumps(led.to_dict(), allow_nan=False)
    assert led.get("cmp-0")["summary"] is None and led.get("cmp-0")["uncertainty"]["value"] is None


def test_provenance_binds_prediction_ref_and_config():
    o = raw(CSV)
    a = compare(o, pred(), CompareConfig("T1"))
    p2 = Prediction({**REF, "sha256": "cd" * 32}, "S1", np.arange(5.0), np.arange(10.0, 15.0), "degC", "s")
    b = compare(o, p2, CompareConfig("T1"))
    assert a.provenance_hash != b.provenance_hash


def test_structural_load_errors():
    for text, code in [("t [s],T1 [degC]\n", "no_rows"), ("t [s],T1 [degC]\n0,1,2\n", "ragged_row"),
                       ("t [s],T1 [degC]\nx,1\n", "time_unparseable"), ("t [s],t [s]\n0,1\n", "duplicate_column")]:
        with pytest.raises(Exception) as e:
            raw(text)
        assert e.value.code == code

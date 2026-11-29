"""예상 시간은 같은 모델·해상도·단계 수의 실제 실행 기록이 충분할 때만 범위로 준다. cold와 warm을 섞지 않는다."""
from cont.dialogue.job_estimate import MIN_RUNS, estimates


def rec(cold, load, infer, *, steps=20, w=1024, model="sdxl", real=True):
    return {"model": model, "weights": "w", "real": real, "width": w, "height": w,
            "params": {"steps": steps, "dtype": "fp16", "timing": {"cold": cold, "load_s": load, "infer_s": infer, "encode_s": 0.1}}, "timings": {"save_s": 0.01}}


def test_no_range_below_minimum_runs():
    e = estimates([rec(False, 0.0, 10.0 + i) for i in range(MIN_RUNS - 1)])
    (v,) = e.values()
    assert v["warm"] is None and v["cold"] is None and v["counts"]["warm"] == MIN_RUNS - 1


def test_cold_and_warm_are_separate_ranges():
    rs = [rec(True, 30.0 + i, 10.0) for i in range(MIN_RUNS)] + [rec(False, 0.0, 10.0 + i * 0.1) for i in range(MIN_RUNS)]
    (v,) = estimates(rs).values()
    assert v["cold"]["low_s"] > 35 and v["warm"]["high_s"] < 12 and v["cold"]["n"] == v["warm"]["n"] == MIN_RUNS


def test_different_resolution_or_steps_or_fake_are_not_mixed():
    rs = [rec(False, 0, 10, w=1024) for _ in range(MIN_RUNS)] + [rec(False, 0, 40, w=2048) for _ in range(MIN_RUNS)] + [rec(False, 0, 99, real=False) for _ in range(9)]
    e = estimates(rs)
    assert len(e) == 2 and all(v["warm"] is not None for v in e.values())
    lows = sorted(v["warm"]["low_s"] for v in e.values())
    assert lows[0] < 12 and lows[1] > 38                        # 해상도가 다른 기록을 합치지 않는다. 가짜(real=False) 기록은 쓰지 않는다

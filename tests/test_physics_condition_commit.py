"""LC-01: 오래된 계산이 끝나도 그사이 저장한 새 조건을 덮어쓰지 않는다.

실제 gen_target 함수(조건 검증·저장·준비·기록)를 임시 데이터에 대해 실행하고, 계산기(worker)만 시험용 응답으로 바꾼다.
이 시험은 서버 함수 층의 시험이다(화면·실제 계산기·HTTP 아님). 실제 FEM 정확도를 말하지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import pytest

from cont.view.phys3d import gen_target as gt

TID = "tgt-0123456789ab"


def _params(n: float) -> dict:
    return {"material": "steel", "load_n": n, "load_face": "edge.x1"}


def _ok() -> dict:
    return {"ok": True, "summary": {"vm_max_MPa": 1}, "equilibrium": {}, "mesh": {}, "reference": {}, "engine": {"mode": "시험용 응답"},
            "grid": {"nx": 1, "ny": 1, "values": [[1]], "lo": 1, "hi": 1}}


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(gt, "root", lambda: Path(tmp_path))
    gt._write({"target_id": TID, "project_id": "", "revision": 0, "kind": "cad", "bbox": [0, 0, 0, 120, 60, 4], "parts": [], "materials": {},
               "source": {"sha256": "합성 데이터", "unit": {"scale_to_mm": 1.0}},
               "solver": {"supported": True, "plate": {"lx": 120, "ly": 60, "thickness": 4, "holes": []}}, "runs": [], "conditions": None})
    return Path(tmp_path)


def _slow_worker(monkeypatch):
    seen: list[float] = []
    entered, release = threading.Event(), threading.Event()

    def worker(module, args, job, *a, **kw):
        seen.append(job["load_n"])
        entered.set()
        assert release.wait(10)
        return _ok()
    monkeypatch.setattr(gt, "_worker", worker)
    return seen, entered, release


def _run_calc_in_thread(n: float, base):
    ret, errs = [], []

    def go():
        try:
            ret.append(gt.calc(TID, params=_params(n), base=base))
        except Exception as e:                                                    # noqa: BLE001
            errs.append(e)
    th = threading.Thread(target=go)
    th.start()
    return th, ret, errs


def test_older_calc_completion_keeps_newer_saved_condition(store, monkeypatch):
    base = gt._read(TID)["revision"]
    gt.set_conditions(TID, _params(5000), base=base)
    seen, entered, release = _slow_worker(monkeypatch)
    th, ret, errs = _run_calc_in_thread(5000, gt._read(TID)["revision"])
    assert entered.wait(10)
    gt.set_conditions(TID, _params(3000), base=gt._read(TID)["revision"])        # 계산 중에 새 조건 저장
    release.set()
    th.join(10)
    assert not th.is_alive() and not errs, errs
    rec = gt._read(TID)
    assert seen == [5000.0]                                                      # 계산기는 클릭 때의 5000을 받았다
    assert rec["conditions"]["load_n"] == 3000.0                                 # 저장 조건은 새 값 그대로
    run = ret[0]["run"]
    assert run["inputs"]["load_n"] == 5000.0                                     # 끝난 결과는 자기 입력과 함께 붙는다
    body = json.loads((store / run["result_file"]).read_text())
    assert body["inputs"]["load_n"] == 5000.0
    assert hashlib.sha256((store / run["result_file"]).read_bytes()).hexdigest() == run["result_sha256"]   # 같은 파일임(물리 정확도 아님)
    assert ret[0]["conditions_committed"] is False                               # 응답이 조건을 쓰지 않았음을 알린다
    assert gt.reusable_run(rec, gt.prepare(rec, None, _params(3000))["fp"]) is None   # 다시 계산을 자동으로 시작하지 않는다(3000 결과 없음)


def test_completion_commits_condition_when_nobody_changed_it(store, monkeypatch):
    seen, entered, release = _slow_worker(monkeypatch)
    release.set()
    out = gt.calc(TID, params=_params(5000), base=gt._read(TID)["revision"])
    assert out["conditions_committed"] is True
    assert gt._read(TID)["conditions"]["load_n"] == 5000.0


def test_other_target_changes_do_not_block_commit(store, monkeypatch):
    """대화·배치 저장으로 대상 전체 개정만 바뀌어도 조건 항목이 그대로면 거짓 충돌 없이 조건이 반영된다."""
    gt.set_conditions(TID, _params(5000), base=gt._read(TID)["revision"])
    seen, entered, release = _slow_worker(monkeypatch)
    th, ret, errs = _run_calc_in_thread(4000, gt._read(TID)["revision"])
    assert entered.wait(10)
    gt._mutate(TID, lambda r: r.setdefault("chat", []).append({"t": "무관한 변경"}))
    release.set()
    th.join(10)
    assert not errs, errs
    assert ret[0]["conditions_committed"] is True and gt._read(TID)["conditions"]["load_n"] == 4000.0


def test_reused_result_does_not_overwrite_newer_condition(store, monkeypatch):
    seen, _e, release = _slow_worker(monkeypatch)
    release.set()
    gt.calc(TID, params=_params(5000), base=None)                                # 5000 결과 생성
    gt.set_conditions(TID, _params(3000), base=None)
    base = gt._read(TID)["revision"]
    # 같은 5000 입력을 다시 요청하면 결과는 재사용(워커 호출 없음)이며 base가 최신이므로 조건이 5000으로 바뀐다
    n_before = len(seen)
    out = gt.calc(TID, params=_params(5000), base=base)
    assert out["reused"] is True and len(seen) == n_before and out["conditions_committed"] is True
    assert gt._read(TID)["conditions"]["load_n"] == 5000.0


def test_calc_with_stale_base_is_rejected_before_worker(store, monkeypatch):
    base = gt._read(TID)["revision"]
    gt.set_conditions(TID, _params(3000), base=base)
    seen, _e, release = _slow_worker(monkeypatch)
    release.set()
    with pytest.raises(gt.TargetConflict):
        gt.calc(TID, params=_params(5000), base=base)                            # 내가 본 개정 뒤에 조건이 바뀜 → 접수 거절
    assert seen == [] and gt._read(TID)["conditions"]["load_n"] == 3000.0


def test_legacy_call_without_base_is_last_write_wins_documented(store):
    """LC-02 문서화: base_revision을 보내지 않는 옛 클라이언트의 조건 저장은 거절되지 않고 마지막 저장이 이긴다.
    새 화면은 base를 보내 보호된다. base 없는 모든 클라이언트가 보호된다고 말하지 않는다."""
    base = gt._read(TID)["revision"]
    gt.set_conditions(TID, _params(3000), base=base)
    gt.set_conditions(TID, _params(5000), base=None)
    assert gt._read(TID)["conditions"]["load_n"] == 5000.0
    with pytest.raises(gt.TargetConflict):
        gt.set_conditions(TID, _params(4000), base=base)                             # base가 있으면 같은 낡은 상태는 거절된다

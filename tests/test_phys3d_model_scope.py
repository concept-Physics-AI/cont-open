"""모델 경로의 수정 범위 검증 — '고정 응답 시험'(테스트 모드).

여기의 공급자는 미리 정한 명령 JSON을 그대로 돌려주는 테스트용 응답이다. 실제 AI 모델 시험이 아니다.
목적: 모델이 어떤 명령을 내든(맞게든 틀리게든) 실행 전에 규칙 경로와 같은 범위 검증·기준 검사를 거치는지 본다.
실제 모델 확인은 노트북 개발 검증으로 따로 기록한다(docs/execution_ledger.yaml 인계 블록)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from cont.view.phys3d import chat

PLATE = {"lx": 100, "ly": 60, "thickness": 10}
H1 = {"d": 10, "x": 50, "y": 30}


def _need_cad():
    if not chat.cad.available():
        pytest.skip("CAD 엔진(OCP) 없음 — CAD 인수로 인정하지 않음")


def _fixed(*acts):
    class P:
        name, model = "고정응답(테스트 모드)", "fixed-1"

        def complete(self, messages, **o):
            return SimpleNamespace(text=json.dumps({"physics": {"actions": list(acts)}}, ensure_ascii=False))
    return P()


def _state(sel=True):
    return {"kind": "heat", "params": dict(PLATE), "holes": [dict(H1)],
            "selection": {"type": "hole", "index": 1, "label": "구멍 1 벽"} if sel else None}


S1 = "이 구멍 지름을 14mm로 바꿔줘."
S2 = "구멍은 그대로 두고 판 전체 길이를 120mm로 바꿔줘."
S3 = "판 길이는 유지하고 이 구멍 지름만 16mm로 바꿔줘."
EDIT = lambda d: {"op": "edit_hole", "index": 1, "d": d}
SETLX = lambda v: {"op": "set", "param": "lx", "value": v, "unit": "mm"}


def _unchanged(r, st):
    assert r["changes"] == [] and not (r.get("ui") or {}).get("geometry_changed")
    assert r.get("geom_version") in (None, chat.geom_version(st))


# --- 모델이 맞는 명령을 낸 경우: 규칙 경로와 같은 결과 ---------------------------------------------------------

def test_고정응답_이_구멍_지름_14_구멍만_바뀐다():
    _need_cad()
    r = chat.handle(S1, _state(), _fixed(EDIT(14)))
    assert r["ok"] and r["engine"]["mode"] == "llm"
    assert r["holes"][0]["d"] == 14 and r["params"]["lx"] == 100
    assert r["scope"] == "part"


def test_고정응답_구멍은_그대로_판_전체_길이_120():
    _need_cad()
    r = chat.handle(S2, _state(), _fixed(SETLX(120)))
    assert r["ok"] and r["params"]["lx"] == 120 and r["holes"][0]["d"] == 10
    assert r["scope"] == "whole" and r["scope_info"]["kept"]


def test_고정응답_판_길이는_유지_이_구멍_지름만_16():
    _need_cad()
    r = chat.handle(S3, _state(), _fixed(EDIT(16)))
    assert r["ok"] and r["holes"][0]["d"] == 16 and r["params"]["lx"] == 100
    assert r["scope"] == "part" and r["scope_info"]["kept"]


# --- 모델이 틀린 범위를 낸 경우: 실행하지 않고 아무것도 바꾸지 않는다 ---------------------------------------------

@pytest.mark.parametrize("text,acts,why", [
    (S2, [EDIT(120)], "판 전체 문장을 구멍 지름으로 해석"),
    (S2, [SETLX(120), EDIT(12)], "유지하라는 구멍도 같이 수정"),
    (S3, [SETLX(16)], "구멍 지름 문장을 판 길이로 해석"),
    (S3, [EDIT(16), SETLX(110)], "유지하라는 판 길이도 같이 수정"),
    (S1, [SETLX(14)], "구멍 지름 문장을 판 길이로 해석"),
])
def test_고정응답_틀린_범위는_실행하지_않는다(text, acts, why):
    _need_cad()
    st = _state()
    r = chat.handle(text, st, _fixed(*acts))
    assert r["ok"] is True, why
    assert r["engine"].get("blocked") == "scope_mismatch", why
    _unchanged(r, st)
    assert "아무것도 바꾸지 않았" in r["reply"]


def test_고정응답_잘못된_범위를_다른_해석으로_조용히_바꾸지_않는다():
    _need_cad()
    st = _state()
    r = chat.handle(S2, st, _fixed(EDIT(12)))                   # 규칙 해석(판 길이 120)으로 대체되면 안 된다
    assert r["engine"]["mode"] == "llm" and r["engine"].get("blocked") == "scope_mismatch"
    assert r["changes"] == [] and "params" not in r and "holes" not in r


# --- 규칙 경로와 모델 경로가 같은 검증을 쓴다 -----------------------------------------------------------------------

def test_규칙_경로도_같은_결과_회귀():
    _need_cad()
    r2 = chat.handle(S2, _state())
    assert r2["params"]["lx"] == 120 and r2["holes"][0]["d"] == 10 and r2["engine"]["mode"] == "rules"
    r3 = chat.handle(S3, _state())
    assert r3["holes"][0]["d"] == 16 and r3["params"]["lx"] == 100


def test_고정응답_모델_결과도_공통_기준_검사를_거친다():
    _need_cad()
    st = _state()
    r = chat.handle(S1, st, _fixed(EDIT(14)))
    assert r["ok"] and chat.is_mutating(r, st)
    req = {"session": "ms1", "client": "w", "seq": 1, "base_version": None, "init": True, "target": "hole.2.wall"}   # 선택(구멍 1)과 다른 대상
    bad = chat.check_base(req, st, r)
    assert bad and bad["reason"] == "target_selection_mismatch"
    ok = chat.check_base({**req, "target": "hole.1.wall"}, st, r)
    assert ok is None


def test_고정응답_나머지는_그대로_표현은_바꿀_대상을_막지_않는다():
    _need_cad()
    r = chat.handle("이 구멍 지름만 14mm로 바꾸고 나머지는 그대로 둬줘.", _state(), _fixed(EDIT(14)))
    assert r["ok"] and r["holes"][0]["d"] == 14 and r["params"]["lx"] == 100 and not r["engine"].get("blocked")

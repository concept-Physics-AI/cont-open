"""이전 형상 비교의 모델 출력 흔들림(신뢰성 결함) 회귀 시험.

실제 실패 사례(2026-11-30 노트북, gpt-oss:20b, 포켓 흐름 7단계): 사용자 말 "이전 형상과 비교해줘"에 모델이 빈 출력(raw "")을 냈고
15.7초 뒤 '읽지 못함'으로 끝났다. 같은 후보 SHA에서 다른 실행은 통과했다(출력이 실행마다 달랐다).
여기서는 모델 대신 출력을 정해 둔 테스트용 응답을 쓴다. 실제 모델 반복 측정은 tools/acceptance/compare_reliability.py 로 한다."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from cont.view.phys3d import chat

FAILED_CASE_TEXT = "이전 형상과 비교해줘"
FAILED_CASE_RAW = ""                                         # 실제로 기록된 모델 출력(빈 문자열)

STATE = {"kind": "heat", "params": {"heat": {"lx": 100, "ly": 60, "thickness": 10}},
         "holes": [{"d": 8.0, "x": 25.0, "y": 30.0}], "prev_holes": [], "features": [{"op": "pocket", "d": 14.0, "x": 70.0, "y": 30.0, "depth": 3.0}]}
OK_RAW = '{"physics":{"actions":[{"op":"compare_geometry"}]}}'

PHRASES = ["이전 형상과 비교해줘", "직전 형상이랑 비교해 줘", "바꾸기 전 모양과 비교해줘", "예전 형상 보여줘 비교",
           "수정 전 형상과 겹쳐서 비교", "원래 모양이랑 비교해줘", "이전 버전 형상 비교", "형상 비교해줘"]


class Scripted:
    name, model = "stub", "scripted"

    def __init__(self, *outs):
        self.outs, self.calls = list(outs), 0

    def complete(self, messages, **o):
        self.calls += 1
        return SimpleNamespace(text=self.outs.pop(0) if self.outs else "")


@pytest.mark.parametrize("phrase", PHRASES)
def test_rules_recognize_every_phrasing_as_compare(phrase):
    acts = chat.rules_parse(phrase, STATE)
    assert [a["op"] for a in acts] == ["compare_geometry"], phrase


def test_empty_output_is_retried_once_and_then_executes():
    p = Scripted(FAILED_CASE_RAW, OK_RAW)
    r = chat.handle(FAILED_CASE_TEXT, STATE, p)
    assert p.calls == 2 and r["ok"] is True and r["ui"].get("compare_geometry") is True


def test_two_unreadable_outputs_keep_shape_and_ask_for_confirmation():
    p = Scripted(FAILED_CASE_RAW, "네 알겠습니다")
    r = chat.handle(FAILED_CASE_TEXT, STATE, p)
    assert p.calls == chat.LLM_MAX_ATTEMPTS and r["ok"] is False and r["kept_last_valid_shape"] is True
    assert r["changes"] == [] and not r["ui"]                   # 아무것도 바꾸지 않았다
    assert "혹시" in r["reply"] and "네" in r["reply"] and "대체하지 않았" in r["reply"]
    assert r["pending"]["op"] == "confirm_candidate" and r["pending"]["actions"] == [{"op": "compare_geometry"}]


def test_yes_executes_the_confirmed_candidate_without_calling_the_model():
    first = chat.handle(FAILED_CASE_TEXT, STATE, Scripted("", ""))
    p = Scripted()
    r = chat.handle("네", {**STATE, "pending": first["pending"]}, p)
    assert p.calls == 0 and r["ok"] is True and r["ui"].get("compare_geometry") is True
    assert r["engine"]["mode"] == "confirm"


def test_no_clears_the_candidate_and_changes_nothing():
    first = chat.handle(FAILED_CASE_TEXT, STATE, Scripted("", ""))
    r = chat.handle("아니요", {**STATE, "pending": first["pending"]}, Scripted())
    assert r["ok"] is True and r["pending"] is None and r["changes"] == [] and not r["ui"]


def test_other_text_ignores_the_candidate_and_is_handled_normally():
    first = chat.handle(FAILED_CASE_TEXT, STATE, Scripted("", ""))
    p = Scripted('{"physics":{"actions":[{"op":"compare_geometry"}]}}')
    r = chat.handle("이전 형상이랑 겹쳐 보여줘", {**STATE, "pending": first["pending"]}, p)
    assert p.calls == 1 and r["engine"]["mode"] == "llm"


def test_unreadable_without_safe_candidate_does_not_guess_and_does_not_set_confirmation():
    r = chat.handle("지름 8mm 구멍을 뚫어줘", STATE, Scripted("", ""))
    assert r["ok"] is False and r["kept_last_valid_shape"] is True
    assert (r["pending"] or {}).get("op") != "confirm_candidate" and "다시 말씀" in r["reply"]


def test_a_confirmed_candidate_is_limited_to_non_destructive_ops():
    forged = {"op": "confirm_candidate", "actions": [{"op": "hole", "d": 30, "x": 1, "y": 1}, {"op": "compare_geometry"}]}
    r = chat.handle("네", {**STATE, "pending": forged}, Scripted())
    assert r["ok"] is True and r["changes"] == [] and len(r["payload"] or {}) >= 0
    assert all(h in STATE["holes"] for h in r["holes"]) and len(r["holes"]) == len(STATE["holes"])   # 위조된 대기 상태로 구멍이 늘지 않는다


def test_exception_is_not_retried_and_reports_the_failure():
    class Boom:
        name, model, n = "stub", "x", 0

        def complete(self, messages, **o):
            Boom.n += 1
            raise TimeoutError("모델 시간 초과")
    r = chat.handle(FAILED_CASE_TEXT, STATE, Boom())
    assert Boom.n == 1 and r["ok"] is False and "AI 호출에 실패" in r["reply"]

"""되묻기 개선(담당 T2, 2026-12-02 대표 지시 6항): 선택된 대상·변경 항목·수치·단위가 모두 있는데 모델이 대상을 다시 물은 경우에만 자동 재질의를 한 번 한다.

공급자는 테스트용 응답(호출 순서대로 정해진 JSON을 돌려주는 스텁)이다. 실제 AI 모델 호출이 아니다(실제 모델 확인은 별도).
재질의 결과도 기존 검증(선택 범위·좌표·겹침·치수)을 다시 통과해야 적용되고, 실패하면 형상은 그대로다."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from cont.view.phys3d import chat

PLATE = {"lx": 100, "ly": 60, "thickness": 10}
SEL1 = {"type": "hole", "index": 1, "label": "구멍 1 벽"}
NEED_TARGET = '{"physics":{"actions":[{"op":"need","text":"어느 구멍의 지름을 바꿀까요?"}]}}'
EDIT = '{"physics":{"actions":[{"op":"edit_hole","index":1,"d":14}]}}'


def _state(holes=None, sel=SEL1):
    return {"kind": "heat", "params": dict(PLATE), "holes": holes if holes is not None else [{"d": 10, "x": 50, "y": 30}], "selection": sel}


class Seq:
    """호출 순서대로 정해진 응답을 돌려주는 테스트용 공급자. 받은 메시지를 기록한다."""
    name, model = "stub", "stub-1"

    def __init__(self, *texts):
        self.texts, self.calls = list(texts), []

    def complete(self, messages, **o):
        self.calls.append(messages)
        return SimpleNamespace(text=self.texts[min(len(self.calls), len(self.texts)) - 1])


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    chat.CALL_LOG.clear()
    monkeypatch.delenv("CONT_PHYS3D_LLM_LOG_BODY", raising=False)
    monkeypatch.delenv("CONT_PHYS3D_LLM_LOG", raising=False)


# ---------- 판정 함수 ----------
@pytest.mark.parametrize("text", ["지름을 14mm로 키워줘", "이 구멍 지름 14 mm로 바꿔줘", "직경을 1.4cm로", "구멍 1의 지름을 14mm로"])
def test_judge_true_when_target_item_value_unit_all_present(text):
    ok, why = chat.judge_redundant_need(json.loads(NEED_TARGET)["physics"]["actions"], text, _state())
    assert ok and why == "target_already_selected"


@pytest.mark.parametrize("text,state,why", [
    ("지름을 바꿔줘", _state(), "missing_value"),                              # 수치 없음
    ("지름을 14로 바꿔줘", _state(), "missing_unit"),                           # 단위 없음
    ("14mm로 바꿔줘", _state(), "missing_item"),                                # 변경 항목 없음
    ("지름을 14mm로", _state(sel=None), "no_selection"),                       # 선택 없음
    ("지름을 14mm로", _state(sel={"type": "face", "id": "top"}), "selection_not_editable"),
    ("지름을 14mm로", _state(sel={"type": "hole", "index": 3, "label": "구멍 3 벽"}), "selection_not_in_shape"),
    ("모든 구멍 지름을 14mm로", _state(), "ambiguous_target"),                  # 여러 대상 모호
    ("구멍 2 지름을 14mm로", _state(), "target_conflict"),                      # 선택(구멍 1)과 말한 대상이 다르다
    ("지름을 14mm로 키우고 줄여줘", _state(), "conflicting_instruction"),        # 충돌 지시
    ("지름은 그대로 두고 14mm로", _state(), "conflicting_instruction"),
    ("지름을 14mm에서 16mm로", _state(), "multiple_values"),
    ("반지름을 7mm로", _state(), "radius_ambiguous"),
])
def test_judge_false_when_info_missing_or_contradictory(text, state, why):
    ok, got = chat.judge_redundant_need(json.loads(NEED_TARGET)["physics"]["actions"], text, state)
    assert (ok, got) == (False, why)


def test_judge_false_when_response_is_not_a_target_question():
    assert chat.judge_redundant_need([{"op": "need", "text": "지름을 몇 mm로 할까요?"}], "지름을 14mm로", _state()) == (False, "need_not_about_target")
    assert chat.judge_redundant_need([{"op": "edit_hole", "index": 1, "d": 14}], "지름을 14mm로", _state()) == (False, "not_need")
    assert chat.judge_redundant_need([{"op": "need", "text": "어느 구멍인가요?"}, {"op": "ask", "topic": "result"}], "지름을 14mm로", _state()) == (False, "not_need")


# ---------- 재질의 흐름 ----------
def test_need_then_one_retry_then_correct_edit_is_applied_and_logged_with_one_request_id():
    p = Seq(NEED_TARGET, EDIT)
    r = chat.handle("지름을 14mm로 키워줘", _state(), p, request_id="req-abc123")
    assert len(p.calls) == 2 and r["ok"] and r["holes"][0]["d"] == 14.0
    assert r["engine"]["retry"] == {"attempted": True, "reason": "target_already_selected", "result": "answered", "final_op": "edit_hole", "request_id": "req-abc123", "first_op": "need"}
    # 재질의 호출에는 시스템 보조 메시지(선택 정보·대상 질문 금지·변경 JSON으로만)가 붙는다. 첫 호출에는 없다
    first_sys = [m.content for m in p.calls[0] if m.role == "system"]
    second_sys = [m.content for m in p.calls[1] if m.role == "system"]
    assert len(first_sys) == 1 and len(second_sys) == 2
    assert "대상을 다시 묻지 말고" in second_sys[1] and '"index": 1' in second_sys[1] and "변경 명령 JSON" in second_sys[1]
    assert second_sys[1] == chat.RETRY_NOTE.format(selection=json.dumps({"type": "hole", "index": 1, "label": "구멍 1 벽"}, ensure_ascii=False))
    # 같은 요청 ID로 연결된 호출 기록
    recs = list(chat.CALL_LOG)
    assert [x["request_id"] for x in recs] == ["req-abc123", "req-abc123"] and [x["attempt"] for x in recs] == [1, 2]
    assert [x["stage"] for x in recs] == ["initial", "retry_need"]
    assert all(x["first_op"] == "need" and x["retry_reason"] == "target_already_selected" and x["final_op"] == "edit_hole" for x in recs)
    assert [x["response_op"] for x in recs] == ["need", "edit_hole"] and recs[0]["call_id"] != recs[1]["call_id"]


def test_retry_that_still_needs_stops_after_one_retry_and_forwards_the_question():
    p = Seq(NEED_TARGET, NEED_TARGET, EDIT)                                    # 세 번째 응답이 있어도 부르지 않는다
    s = _state()
    r = chat.handle("지름을 14mm로 키워줘", s, p, request_id="req-loop")
    assert len(p.calls) == 2, "재질의는 최대 1회"
    assert r["engine"]["retry"]["result"] == "answered" and r["engine"]["retry"]["final_op"] == "need"
    assert "어느 구멍" in r["reply"]
    assert "holes" not in r or r["holes"][0]["d"] == 10.0
    assert (r.get("changes") or []) == []
    recs = list(chat.CALL_LOG)
    assert len(recs) == 2 and all(x["final_op"] == "need" and x["first_op"] == "need" for x in recs)


@pytest.mark.parametrize("text,state", [
    ("지름을 바꿔줘", _state()),                  # 수치 없음
    ("지름을 14로 바꿔줘", _state()),              # 단위 없음
    ("14mm로 바꿔줘", _state()),                  # 항목 없음
    ("지름을 14mm로", _state(sel=None)),          # 선택 없음
    ("모든 구멍 지름을 14mm로", _state()),         # 여러 대상 모호
    ("지름은 그대로 두고 14mm로 키워줘", _state()),  # 충돌 지시
])
def test_missing_or_contradictory_info_is_not_retried_and_need_is_kept(text, state):
    p = Seq(NEED_TARGET, EDIT)
    r = chat.handle(text, state, p, request_id="req-keep")
    assert len(p.calls) == 1 and "retry" not in r["engine"] and "어느 구멍" in r["reply"]
    rec = chat.CALL_LOG[-1]
    assert rec["request_id"] == "req-keep" and rec["attempt"] == 1 and rec["first_op"] == "need" and rec["final_op"] == "need"
    assert rec["retry_reason"] is None and rec["retry_skipped"]                  # 재질의하지 않은 이유가 코드로 남는다


def test_retry_result_must_still_pass_overlap_and_bounds_checks_and_shape_is_unchanged():
    holes = [{"d": 10, "x": 50, "y": 30}, {"d": 10, "x": 70, "y": 30}]
    st = _state(holes)
    # 교정 응답이 구멍 1을 구멍 2와 겹치게 키운다: 선택 범위 검증(겹침)에서 막혀 형상 불변
    p = Seq(NEED_TARGET, '{"physics":{"actions":[{"op":"edit_hole","index":1,"d":30}]}}')
    r = chat.handle("지름을 30mm로 키워줘", st, p, request_id="req-ovl")
    assert len(p.calls) == 2 and r["engine"].get("blocked") == "grounded_invalid" and "holes" not in r and st["holes"] == holes
    # 교정 응답이 판 밖 좌표로 옮긴다(문장에 위치 말이 없으므로 모델이 낸 x,y는 버려지고 지름만 적용) → 판 밖으로 나가는 큰 지름은 막힌다
    p = Seq(NEED_TARGET, '{"physics":{"actions":[{"op":"edit_hole","index":1,"d":14,"x":500,"y":30}]}}')
    r = chat.handle("지름을 14mm로 키워줘", _state(), p, request_id="req-pos")
    assert r["ok"] and r["holes"][0]["x"] == 50.0 and r["holes"][0]["y"] == 30.0 and r["holes"][0]["d"] == 14.0        # 문장에 없는 좌표는 적용되지 않는다
    p = Seq(NEED_TARGET, '{"physics":{"actions":[{"op":"edit_hole","index":1,"d":90}]}}')
    r = chat.handle("지름을 90mm로 키워줘", _state(), p, request_id="req-big")
    assert r["engine"].get("blocked") == "grounded_invalid" and "holes" not in r
    # 교정 응답이 선택하지 않은 구멍 번호를 내면 선택을 따른다(구멍 2는 건드리지 않는다)
    st2 = _state(holes)
    p = Seq(NEED_TARGET, '{"physics":{"actions":[{"op":"edit_hole","index":2,"d":12}]}}')
    r = chat.handle("지름을 12mm로 키워줘", st2, p, request_id="req-wrong")
    assert r["ok"] and [h["d"] for h in r["holes"]] == [12.0, 10.0]


def test_retry_failure_keeps_first_need_for_the_user_and_does_not_substitute_rules():
    class Fail(Seq):
        def complete(self, messages, **o):
            self.calls.append(messages)
            if len(self.calls) == 1:
                return SimpleNamespace(text=NEED_TARGET)
            raise TimeoutError("시간 초과")
    p = Fail()
    r = chat.handle("지름을 14mm로 키워줘", _state(), p, request_id="req-fail")
    assert len(p.calls) == 2 and r["engine"]["retry"]["result"] == "failed" and "어느 구멍" in r["reply"]
    assert [x["ok"] for x in chat.CALL_LOG] == [True, False] and chat.CALL_LOG[1]["error"].startswith("TimeoutError")
    p = Seq(NEED_TARGET, "JSON 아님")
    r = chat.handle("지름을 14mm로 키워줘", _state(), p, request_id="req-bad")
    assert r["engine"]["retry"]["result"] == "unreadable" and "어느 구멍" in r["reply"]


def test_request_id_defaults_to_runlog_request_id_then_generated():
    from cont.view.phys3d import runlog
    runlog.set_exec("exec1", "hdr-req-9")
    try:
        chat.handle("지름을 14mm로 키워줘", _state(), Seq(NEED_TARGET, EDIT))
        assert {x["request_id"] for x in chat.CALL_LOG} == {"hdr-req-9"}
    finally:
        runlog.set_exec(None, None)
    chat.CALL_LOG.clear()
    chat.handle("지름을 14mm로 키워줘", _state(), Seq(NEED_TARGET, EDIT))
    ids = {x["request_id"] for x in chat.CALL_LOG}
    assert len(ids) == 1 and next(iter(ids))


# ---------- 진단 기록: 원문은 기본으로 저장하지 않는다 ----------
SECRETISH = "지름을 14mm로 키워줘 - 고객사 도면 비밀"


def test_default_log_has_diagnostics_but_no_request_or_response_body(monkeypatch, tmp_path):
    path = tmp_path / "llm.jsonl"
    monkeypatch.setenv("CONT_PHYS3D_LLM_LOG", str(path))
    chat.handle(SECRETISH, _state(), Seq(NEED_TARGET, EDIT), request_id="req-diag")
    text = path.read_text(encoding="utf-8")
    assert "고객사 도면" not in text and "어느 구멍의 지름을 바꿀까요" not in text and "SYSTEM" not in text
    assert "body" not in text and "user_text" not in text and '"raw"' not in text
    recs = [json.loads(x) for x in text.splitlines()]
    assert len(recs) == 2
    for r in recs:
        assert set(r) >= {"ts", "provider", "model", "ok", "latency_ms", "attempt", "stage", "selection", "revision", "command", "response_op", "call_id", "request_id", "first_op", "retry_reason", "final_op"}
        assert r["selection"] == {"type": "hole", "index": 1, "label": "구멍 1 벽"} and r["revision"]["geom_version"]
    assert recs[1]["command"] == [{"op": "edit_hole", "item": "d", "value": 14, "unit": None, "index": 1}] and recs[0]["command"] == [{"op": "need", "item": None, "value": None, "unit": None, "index": None}]
    assert all("body" not in r for r in chat.CALL_LOG)
    assert recs[0]["actions"] == [{"op": "need"}] and recs[1]["actions"] == [{"op": "edit_hole", "index": 1, "d": 14}]       # 구조화된 명령만(되묻는 말 같은 자유 문장은 뺀다)


def test_body_is_recorded_only_with_the_setting_and_is_length_limited(monkeypatch, tmp_path):
    monkeypatch.setenv("CONT_PHYS3D_LLM_LOG_BODY", "1")
    monkeypatch.setenv("CONT_PHYS3D_LLM_LOG_BODY_MAX", "300")
    chat.handle(SECRETISH, _state(), Seq(NEED_TARGET, EDIT), request_id="req-body")
    r0, r1 = chat.CALL_LOG[-2:]
    for r in (r0, r1):
        b = r["body"]
        assert b["max_chars"] == 300 and all(len(m["content"]) <= 300 for m in b["messages"]) and len(b["raw"]) <= 300
        last = b["messages"][-1]
        assert last["role"] == "user" and (("고객사 도면" in last["content"]) or last["truncated"])
    assert len(r0["body"]["messages"]) == 2 and len(r1["body"]["messages"]) == 3        # 재질의에만 보조 시스템 메시지
    assert r0["body"]["messages"][0]["truncated"] is True                                 # 시스템 프롬프트는 길이 제한으로 잘린다
    assert "어느 구멍" in r0["body"]["raw"] and "edit_hole" in r1["body"]["raw"]
    monkeypatch.setenv("CONT_PHYS3D_LLM_LOG_BODY", "0")
    chat.CALL_LOG.clear()
    chat.handle(SECRETISH, _state(), Seq(NEED_TARGET, EDIT), request_id="req-off")
    assert all("body" not in r for r in chat.CALL_LOG)


def test_single_call_without_need_logs_one_attempt_with_same_fields():
    chat.handle("지름을 14mm로 키워줘", _state(), Seq(EDIT), request_id="req-one")
    assert len(chat.CALL_LOG) == 1
    r = chat.CALL_LOG[0]
    assert (r["request_id"], r["attempt"], r["stage"], r["first_op"], r["retry_reason"], r["final_op"]) == ("req-one", 1, "initial", "edit_hole", None, "edit_hole") and "retry_skipped" not in r

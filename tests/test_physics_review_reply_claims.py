"""답변 출처 검사의 절(clause) 단위 보완(v2.5 N25-02). 외부 모델 없이 검사 함수만 직접 시험한다.

범위: 근거 ID·출처 종류·'측정' 단정의 연결만 본다. 수치의 물리적 타당성, 모든 자연어 사실의 검증은 하지 않는다.
"""
from __future__ import annotations

import json

import pytest

from cont.view.phys3d import gen_review as gr

SYN = "시험용 합성 자료(실제 관측 아님)"


def _ctx(two_e1=False, measured_note=None):
    ev = [{"id": "h1/e1", "자료 출처": SYN, "설명": "시험값 10 MPa"}]
    if measured_note:
        ev.append({"id": "h1/e3", "자료 출처": gr.EV_ORIGIN_LABEL["user_measurement"], "설명": measured_note})
    hyp = [{"근거": ev}]
    if two_e1:
        hyp.append({"근거": [{"id": "h2/e1", "자료 출처": "계산 결과", "설명": "계산값 12 MPa"}]})
    return json.dumps({"이 검토의 가설": hyp}, ensure_ascii=False)


def _kinds(reply, **kw):
    return [i["kind"] for i in gr.validate_reply(reply, _ctx(**kw))]


@pytest.mark.parametrize("reply", ["h1/e1은 측정값입니다.", "다른 오류는 없으며 h1/e1은 측정값입니다.", "h1/e1은 합성 자료이며 측정값입니다.",
                                   "h1/e1은 측정값이 아니며 h1/e1은 측정값입니다."])
def test_synthetic_called_measured_is_caught_even_when_an_unrelated_negation_is_in_the_same_sentence(reply):
    assert "origin_mislabeled_as_measurement" in _kinds(reply)


@pytest.mark.parametrize("reply", ["h1/e1은 측정값이 아닙니다.", "h1/e1은 측정값이 아니며 계산값입니다.", "h1/e1은 합성 자료이며 측정값이 아닙니다.",
                                   "나중에 10 MPa를 측정해 보시면 확인할 수 있습니다.", "실제 측정이 필요합니다."])
def test_normal_negations_questions_and_future_measurement_suggestions_are_not_blocked(reply):
    assert _kinds(reply) == []


def test_short_id_shared_by_two_hypotheses_requires_the_full_id():
    assert "ambiguous_evidence_id" in _kinds("e1은 측정값입니다.", two_e1=True)
    assert _kinds("h1/e1은 합성 자료입니다.", two_e1=True) == []
    assert _kinds("e1은 합성 자료입니다.") == []                                  # 유일한 짧은 ID는 그대로 해석한다


def test_measured_value_without_any_evidence_link_is_flagged_unless_the_user_supplied_that_measurement():
    assert _kinds("측정값은 10 MPa입니다.") == ["unsourced_measurement_claim"]
    assert _kinds("측정값은 10 MPa입니다.", measured_note="사용자가 제공한 측정 10 MPa") == []
    assert _kinds("측정값은 10 MPa입니다.", measured_note="사용자가 제공한 측정 12 MPa") == ["unsourced_measurement_claim"]


def test_unknown_ids_are_still_caught():
    assert _kinds("h9/e9를 확인했습니다.") == ["unknown_evidence_id"]

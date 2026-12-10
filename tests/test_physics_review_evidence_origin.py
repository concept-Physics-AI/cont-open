"""근거의 출처(계산·합성·사용자 측정·AI·미상)와 가설 관계(지지·반대)를 분리하고, 모델 답변이 근거 ID·출처 종류를 지키는지 검사한다.
수치의 타당성은 이 시험의 범위가 아니다(계산 실행 성공과 별도)."""
from __future__ import annotations

import json
import threading

import pytest

from cont.view.phys3d import gen_review as gr
from cont.view.phys3d.server import make_server
from test_physics_review import _faces, _mk, _plate, _target, post, get  # noqa: F401


class _Script:
    name, model = "scripted", "t"

    def __init__(self, replies):
        self.replies, self.seen = list(replies), []

    def complete(self, messages, **opts):
        from cont_models.llm import LLMResponse
        self.seen.append([(m.role, m.content) for m in messages])
        return LLMResponse(text=self.replies.pop(0) if self.replies else "근거를 확인했습니다.", provider="scripted", model="t")


@pytest.fixture()
def env2(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "d"))
    prov = _Script([])
    s = make_server(0, "evidence-origin", prov)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{s.server_address[1]}"
    try:
        yield base, prov, _plate(tmp_path)
    finally:
        s.shutdown(); s.server_close()


def _hyp(base, tid, rid, claim):
    st, r = post(base, {"action": "review_hyp", "op": "add", "id": tid, "review_id": rid, "claim": claim, "project": "proj-a"})
    assert st == 200, r
    return next(h for h in r["hypotheses"] if h["claim"] == claim)["id"]


def _ev(base, tid, rid, hid, role, kind, text, **kw):
    st, r = post(base, {"action": "review_hyp", "op": "evidence", "id": tid, "review_id": rid, "hyp_id": hid, "role": role, "kind": kind, "text": text, "project": "proj-a", **kw})
    assert st == 200, r
    return r


def _setup(base, f):
    t = _target(base, f)
    tid, by = t["target_id"], _faces(t)
    a = _mk(base, tid, by["hole.1"], "구멍 주변")
    return tid, a["review_id"]


def test_origin_and_verification_are_stored_per_kind_and_independent_of_the_support_or_oppose_role(env2):
    base, prov, f = env2
    tid, rid = _setup(base, f)
    h1, h2 = _hyp(base, tid, rid, "구멍에서 집중된다"), _hyp(base, tid, rid, "하중 위치 때문이다")
    _ev(base, tid, rid, h1, "support", "synthetic", "합성 구멍 판에서 계산한 관측", unit="MPa")
    _ev(base, tid, rid, h2, "oppose", "synthetic", "합성 구멍 판에서 계산한 관측", unit="MPa")          # 같은 자료가 다른 가설에서는 반대 근거
    _ev(base, tid, rid, h1, "reference", "measurement", "사용자가 준 변형률 값", observed_at="2026-12-01T09:00:00+09:00")
    r = get(base, f"/api/target?id={tid}&project=proj-a")[1]["reviews"][0]
    e = {(h["id"], x["id"]): x for h in r["hypotheses"] for x in h["evidence"]}
    assert e[(h1, "e1")]["origin_kind"] == "synthetic" and e[(h2, "e1")]["origin_kind"] == "synthetic"
    assert e[(h1, "e1")]["role"] == "support" and e[(h2, "e1")]["role"] == "oppose"                      # 출처는 같고 가설 관계만 다르다
    assert e[(h1, "e2")]["origin_kind"] == "user_measurement" and e[(h1, "e2")]["verification_state"] == "unverified"
    assert e[(h1, "e1")]["unit"] == "MPa" and e[(h1, "e2")]["observed_at"].startswith("2026-12-01")
    st, bad = post(base, {"action": "review_hyp", "op": "evidence", "id": tid, "review_id": rid, "hyp_id": h1, "role": "support", "kind": "bogus", "text": "x", "project": "proj-a"})
    assert st != 200


def test_old_records_without_origin_stay_unknown_and_are_not_promoted_to_measurement_by_wording():
    assert gr.ev_origin({"id": "e1", "role": "support", "text": "측정한 값이다"}) == "unknown"                    # 종류 없는 옛 기록: 문장에 '측정'이 있어도 측정이 아니다
    assert gr.ev_origin({"kind": "calc", "result_id": "res-1"}) == "computed"
    assert gr.ev_origin({"kind": "measurement"}) == "user_measurement" and gr.ev_verification({"kind": "measurement"}) == "unverified"
    assert gr.ev_origin({"kind": "synthetic"}) == "synthetic"
    assert gr.EV_ORIGIN_LABEL[gr.ev_origin({})] == "출처 확인 필요"


def test_model_receives_origin_and_verification_and_the_prompt_forbids_calling_them_measurements(env2):
    base, prov, f = env2
    tid, rid = _setup(base, f)
    h = _hyp(base, tid, rid, "구멍에서 집중된다")
    _ev(base, tid, rid, h, "support", "synthetic", "합성 관측")
    prov.replies = ["h1/e1은 시험용 합성 자료입니다."]
    st, r = post(base, {"action": "review_chat", "id": tid, "review_id": rid, "text": "근거를 요약해 줘", "request_id": "q1", "project": "proj-a"})
    assert st == 200 and r["mode"] == "provider"
    sysmsg = prov.seen[0][0][1]
    assert "시험용 합성 자료(실제 관측 아님)" in sysmsg and "확인 전" in sysmsg and "'측정'이라고 부르지 말고" in sysmsg


def test_reply_calling_a_synthetic_observation_a_measurement_is_retried_then_replaced_by_stored_facts(env2):
    base, prov, f = env2
    tid, rid = _setup(base, f)
    h = _hyp(base, tid, rid, "구멍에서 집중된다")
    _ev(base, tid, rid, h, "support", "synthetic", "합성 관측")
    bad = "h1/e1은 실제 측정으로 확인된 값입니다."
    prov.replies = [bad, bad]
    st, r = post(base, {"action": "review_chat", "id": tid, "review_id": rid, "text": "근거는?", "request_id": "q2", "project": "proj-a"})
    assert st == 200 and r["mode"] == "evidence_fallback" and "시험용 합성 자료(실제 관측 아님)" in r["reply"] and "실제 측정으로 확인" not in r["reply"]
    assert len(prov.seen) == 2                                                                           # 한 번만 다시 시도했다
    m = get(base, f"/api/target?id={tid}&project=proj-a")[1]["reviews"][0]["thread"][-1]
    assert m["validation"]["retried"] and m["validation"]["first"][0]["kind"] == "origin_mislabeled_as_measurement" and m["validation"]["first"][0]["actual"].startswith("시험용 합성")


def test_one_bad_then_good_reply_is_accepted_after_retry_and_good_replies_are_not_retried(env2):
    base, prov, f = env2
    tid, rid = _setup(base, f)
    h = _hyp(base, tid, rid, "구멍에서 집중된다")
    _ev(base, tid, rid, h, "support", "synthetic", "합성 관측")
    prov.replies = ["h1/e1은 측정값입니다.", "h1/e1은 시험용 합성 자료이며 측정이 아닙니다."]
    st, r = post(base, {"action": "review_chat", "id": tid, "review_id": rid, "text": "근거?", "request_id": "q3", "project": "proj-a"})
    assert r["mode"] == "provider_retry" and "측정이 아닙니다" in r["reply"] and len(prov.seen) == 2
    prov.replies = ["h1/e1은 시험용 합성 자료이며 실제 측정이 아닙니다."]
    st, r = post(base, {"action": "review_chat", "id": tid, "review_id": rid, "text": "다시", "request_id": "q4", "project": "proj-a"})
    assert r["mode"] == "provider" and len(prov.seen) == 3


def test_unknown_or_other_review_evidence_id_is_rejected_by_the_reply_check(env2):
    base, prov, f = env2
    tid, rid = _setup(base, f)
    h = _hyp(base, tid, rid, "구멍에서 집중된다")
    _ev(base, tid, rid, h, "support", "synthetic", "합성 관측")
    ctx = json.dumps({"이 검토의 가설": [{"근거": [{"id": "h1/e1", "자료 출처": gr.EV_ORIGIN_LABEL["synthetic"], "확인 수준": "확인 전", "역할": "support", "설명": "x"}]}]}, ensure_ascii=False)
    assert gr.validate_reply("h1/e1과 h1/e7을 봤습니다.", ctx) == [{"kind": "unknown_evidence_id", "id": "h1/e7"}]
    assert gr.validate_reply("e1은 시험용 합성이라 측정이 아닙니다.", ctx) == []
    assert gr.validate_reply("e1은 측정입니다.", ctx)[0]["kind"] == "origin_mislabeled_as_measurement"

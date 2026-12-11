"""조건 저장과 조건 초안(임시 저장)의 응답이 실제로 겹치는 순서를 강제해 본다(DRAFT-01~05).
모든 POST /api/target을 시험이 가로채 요청 시작('start')과 응답 전달('reply')을 한 줄 기록으로 남긴다. 붙잡는 것은 서버가 실제로 준 응답이고(합성 응답 아님), 풀어 주는 시점만 시험이 정한다.
집계 경계는 클릭이 아니라 조건 저장 POST의 실제 시작이다."""
from __future__ import annotations

import json

import pytest

from test_physics_review_condition_conflict import _card, _pair, _save, _srv, _tab
from test_physics_review_flow import br, gw, plate_file  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser

_OTHER = ("review_new", "review_branch", "review_layout", "review_calc", "calc", "conditions", "material")


class Wire:
    """X의 POST를 가로챈다. hold에 넣은 종류는 서버 응답을 받아 둔 채 화면에 전달하지 않고 기다린다."""

    def __init__(self, pg):
        self.pg, self.log, self.held, self.hold = pg, [], {}, set()
        pg.route("**/api/target*", self._on)

    @staticmethod
    def _kind(b):
        a = b.get("action")
        if a == "review_draft":
            return "draft:" + b.get("kind", "") + (":clear" if not b.get("value") else "")
        return a or "?"

    def _on(self, route):
        rq = route.request
        if rq.method != "POST" or not rq.post_data:
            return route.continue_()
        b = json.loads(rq.post_data)
        k = self._kind(b)
        load = (b.get("value") or {}).get("load") if isinstance(b.get("value"), dict) else (b.get("params") or {}).get("load_n")
        self.log.append(("start", k, load, b.get("review_id", "")[-4:]))
        resp = route.fetch()
        if k in self.hold and k not in self.held:
            self.held[k] = (route, resp, load)
            return
        self.log.append(("reply", k, resp.status, load))
        route.fulfill(response=resp)

    def wait_held(self, k):
        for _ in range(200):
            if k in self.held:
                return self.held[k][1]
            self.pg.wait_for_timeout(50)
        raise AssertionError((k, self.log))

    def release(self, k):
        route, resp, load = self.held[k]
        self.log.append(("reply", k, resp.status, load))
        route.fulfill(response=resp)

    def after_save_start(self):
        i = next(n for n, e in enumerate(self.log) if e[:2] == ("start", "review_conditions"))
        return self.log[i + 1:]


def _stale(x, y, w1):
    """Y가 저장해 X의 조건 개정과 조건 초안 기준 개정을 낡게 만든다."""
    assert _save(y, w1, 3100) == 200
    y.wait_for_timeout(800)
    _tab(x, w1, "cond")


def test_draft01_save_started_before_the_draft_timer_sends_no_stale_draft(gw, br, plate_file):
    """DRAFT-01: 입력 직후(0.7초 초안 타이머가 요청을 만들기 전) 저장을 시작한다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        _stale(x, y, w1)
        wire = Wire(x)
        n0 = x.evaluate("window.__gen.W.T.reviews.length")
        x.fill(f"{w1} [data-k=load]", "3200")
        x.click(f"{w1} [data-act=savecond]")
        x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
        x.wait_for_timeout(1500)                                                                    # 타이머 시간이 지나도
        starts = [e[1] for e in wire.log if e[0] == "start"]
        assert starts == ["review_conditions"], wire.log                                             # 조건 초안은 저장 전에도 뒤에도 나가지 않았다
        assert ("reply", "review_conditions", 409, "3200") in wire.log
        assert x.input_value(f"{w1} [data-k=load]") == "3200" and "저장하지 못한 값: 강재 · 하중 3200 N" in _card(x, w1)
        assert x.evaluate("window.__gen.W.T.reviews.length") == n0 and not errs, errs
    finally:
        ctx2.close()


@pytest.mark.parametrize("release", ["before_save_reply", "after_card"])
def test_draft02_03_a_held_draft_409_is_not_resent_and_the_later_edit_stays(gw, br, plate_file, release):
    """DRAFT-02: 첫 초안의 409 응답을 붙잡고, 조건 저장 POST가 시작된 뒤·그 응답 전에 풀어 준다.
    DRAFT-03: 조건 저장이 409로 끝나 충돌 카드가 뜬 뒤에 풀어 준다. 두 경우 모두 응답을 기다리는 동안 한 번 더 입력한다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        _stale(x, y, w1)
        wire = Wire(x)
        wire.hold = {"draft:cond"} | ({"review_conditions"} if release == "before_save_reply" else set())
        n0 = x.evaluate("window.__gen.W.T.reviews.length")
        x.fill(f"{w1} [data-k=load]", "3200")
        d = wire.wait_held("draft:cond")                                                             # 초안이 먼저 나갔고 서버는 실제로 409(초안 개정 불일치, 서버 초안은 비어 있음)를 줬다
        dj = d.json()
        assert d.status == 409 and dj.get("draft_conflict") and not (dj.get("current_draft") or {}).get("value"), dj
        x.click(f"{w1} [data-act=savecond]")
        if release == "before_save_reply":
            assert wire.wait_held("review_conditions").status == 409                                 # 조건 저장 POST는 시작됐고 응답은 아직 화면에 가지 않았다
            wire.release("draft:cond")
            x.wait_for_timeout(600)
            x.fill(f"{w1} [data-k=load]", "3260")                                                    # 저장 응답을 기다리는 동안의 새 입력
            x.wait_for_timeout(300)
            assert not x.locator(f"{w1} .grcconf").count()
            wire.release("review_conditions")
            x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
        else:
            x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
            x.wait_for_function("(r)=>!window.__gen.RV.busy[r]", arg=r1, timeout=10000)
            x.fill(f"{w1} [data-k=load]", "3260")                                                    # 카드가 뜬 뒤의 새 입력
            x.press(f"{w1} [data-k=load]", "Tab")
            wire.release("draft:cond")
        x.wait_for_timeout(1800)
        after = wire.after_save_start()
        assert [e for e in after if e[0] == "start"] == [], wire.log                                  # 조건 저장 POST 시작 뒤에는 어떤 쓰기도 새로 시작되지 않았다(초안 재전송 0)
        assert [e[1:3] for e in wire.log if e[0] == "reply"].count(("draft:cond", 409)) == 1           # 붙잡았던 원래 응답은 그대로 전달됐다
        assert [e[1] for e in wire.log if e[0] == "start"] == ["draft:cond", "review_conditions"], wire.log
        t = _card(x, w1)
        srv = _srv(x, r1)
        assert "저장하지 못한 값: 강재 · 하중 3200 N" in t and "현재 입력: 강재 · 하중 3260 N" in t and f"서버 최신 값 · 개정 {srv[1]}: 강재 · 하중 3100 N" in t, t
        assert x.input_value(f"{w1} [data-k=load]") == "3260" and srv[0] == 3100
        _tab(x, w2, "cond")
        assert x.input_value(f"{w2} [data-k=load]") == "4000"                                         # 다른 검토는 그대로
        assert x.evaluate("window.__gen.W.T.reviews.length") == n0 and not errs, errs
    finally:
        ctx2.close()


def test_draft04_edit_typed_while_a_save_that_succeeds_is_pending_is_kept_apart(gw, br, plate_file):
    """DRAFT-04(200): 저장 응답을 기다리는 동안 한 번 더 입력한다. 먼저 보낸 값은 서버에 저장되고, 나중 입력은 저장하지 않은 변경으로 남아 따로 임시 저장된다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        _tab(x, w1, "cond")
        wire = Wire(x)
        wire.hold = {"review_conditions"}
        x.fill(f"{w1} [data-k=load]", "3050")
        x.click(f"{w1} [data-act=savecond]")
        assert wire.wait_held("review_conditions").status == 200
        x.fill(f"{w1} [data-k=load]", "3070")                                                        # 응답 대기 중 새 입력
        x.wait_for_timeout(1000)                                                                    # 0.7초가 지나도 저장 대기 중에는 초안을 보내지 않는다
        assert [e[1] for e in wire.after_save_start() if e[0] == "start"] == [], wire.log
        wire.release("review_conditions")
        x.wait_for_function("(r)=>!window.__gen.RV.busy[r]", arg=r1, timeout=10000)
        x.wait_for_timeout(1500)
        assert x.input_value(f"{w1} [data-k=load]") == "3070" and _srv(x, r1)[0] == 3050               # 옛 응답이 새 입력을 덮지 않았다
        later = [e for e in wire.after_save_start() if e[0] == "start"]
        assert later == [("start", "draft:cond", "3070", r1[-4:])], wire.log                          # 응답 뒤: 나중 입력만 임시 저장 1건(빈 초안 정리는 보내지 않음)
        assert "저장하지 않은 변경" in x.inner_text(w1) and not errs, errs
    finally:
        ctx2.close()


def test_draft05_without_a_save_the_stale_draft_is_still_retried_once_and_stored(gw, br, plate_file):
    """DRAFT-05: 저장을 누르지 않은 입력. 초안 기준 개정이 낡아 409가 와도(서버 초안은 비어 있음) 최신 개정으로 한 번 다시 보내 임시 저장된다 - 저장 경계 밖의 기존 재시도는 그대로다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        _stale(x, y, w1)
        wire = Wire(x)
        x.fill(f"{w1} [data-k=load]", "3200")
        x.wait_for_function("(r)=>{const d=(window.__gen.W.T.reviews.find(q=>q.review_id===r)||{});return true}", arg=r1)
        for _ in range(100):
            if [e[1:3] for e in wire.log if e[0] == "reply"] == [("draft:cond", 409), ("draft:cond", 200)]:
                break
            x.wait_for_timeout(50)
        assert [e[:3] for e in wire.log] == [("start", "draft:cond", "3200"), ("reply", "draft:cond", 409), ("start", "draft:cond", "3200"), ("reply", "draft:cond", 200)], wire.log
        x.wait_for_timeout(1200)
        assert len(wire.log) == 4 and not x.locator(f"{w1} .grcconf").count()                          # 더 보내지 않고, 충돌 카드도 없다
        x.reload()
        x.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===2", timeout=30000)
        x.wait_for_selector(w1, timeout=20000)
        _tab(x, w1, "cond")
        assert x.input_value(f"{w1} [data-k=load]") == "3200" and not errs, errs                       # 서버에 임시 저장된 입력이 돌아온다
    finally:
        ctx2.close()

"""FB-107: 이 브라우저에 두는 검토 대화 초안과 화면 상태는 로그인 사용자 범위·프로젝트·대상·검토가 모두 같을 때만 읽고 보낸다.

같은 브라우저에서 계정이 바뀌는 가장 불리한 경우(대상·검토 ID까지 같음)를 재현한다: 사용자 범위 응답(/__scope)만 바꿔 같은 화면을 다시 연다.
- 다른 사용자 범위: A가 쓰던 초안이 입력칸에 올라오지 않고, 서버 임시 저장으로 나가지 않으며, A의 화면 상태(선택 부위)도 따르지 않는다. A로 돌아오면 그대로 있다.
- 범위를 확인할 수 없을 때(로그인 만료): 보관된 초안을 올리지도 보내지도 않는다. 보관분은 지우지 않는다.
- 사용자 범위가 없는 예전 형식 보관분: 누구 것인지 알 수 없으므로 올리지도 보내지도 지우지도 않는다.
AI·계산 호출은 없다.
"""
from __future__ import annotations

import json

import pytest

from test_physics_review_flow import br, gw, plate_file  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser

A, B = "a" * 16, "b" * 16
DRAFT = "A가 쓰던 합성 초안(보내지 않음)"
_READY = "window.__gen && window.__gen.W.T && window.__gen.W.T.reviews"


def _ctx(br, who):
    """/__scope 응답을 바꿔 가며 쓰는 브라우저. who['scope']가 None이면 로그인 만료(401)."""
    ctx = br.new_context(viewport={"width": 1440, "height": 900})

    def scope(route):
        if who["scope"] is None:
            return route.fulfill(status=401, content_type="application/json", body='{"error":"login required"}')
        return route.fulfill(status=200, content_type="application/json", body=json.dumps({"scope": who["scope"]}))

    ctx.route("**/__scope", scope)
    sent = []
    ctx.on("request", lambda r: sent.append(json.loads(r.post_data)) if r.method == "POST" and "/api/target" in r.url and '"review_draft"' in (r.post_data or "") else None)
    return ctx, sent


def _start(gw, ctx, plate_file):
    """대상을 열고 구멍에 검토 하나를 만든 뒤, 끝면을 골라 둔다. 대화 입력칸의 선택자를 돌려준다."""
    pg = ctx.new_page()
    pg.errs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    pg.goto(gw[0] + "/physics?project=prj-rv")
    pg.wait_for_selector("#gentry:not([hidden])", timeout=20000)
    pg.set_input_files("#ent_file", str(plate_file))
    pg.wait_for_selector("#gws:not([hidden])", timeout=60000)
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.solver.supported === true", timeout=30000)
    by = {v: int(k) for k, v in pg.evaluate("window.__gen.W.T.solver.refs").items()}
    pg.evaluate("id=>window.__gen.select(id)", by["hole.1"])
    pg.click("#grevnew")
    pg.wait_for_function("window.__gen.W.T.reviews.length===1", timeout=20000)
    rid = pg.evaluate("window.__gen.W.T.reviews[0].review_id")
    pg.evaluate("id=>window.__gen.select(id)", by["edge.y0"])                                          # 화면 상태: 선택 부위
    pg.wait_for_timeout(300)
    return pg, rid, by, f"#grq-{rid}"


def _reopen(pg, ta):
    pg.reload()
    pg.wait_for_function(_READY + " && window.__gen.W.T.reviews.length===1", timeout=30000)
    pg.wait_for_selector(ta, state="attached", timeout=20000)
    pg.wait_for_timeout(1500)                                                                         # 임시 저장 예약(0.7초)이 있었다면 나갈 시간
    return pg.evaluate("s=>document.querySelector(s).value", ta)


def test_another_user_scope_neither_sees_nor_sends_my_review_draft_or_view_state(gw, br, plate_file):
    who = {"scope": A}
    ctx, sent = _ctx(br, who)
    try:
        ctx.route("**/api/target", lambda r: r.abort() if '"review_draft"' in (r.request.post_data or "") and who["scope"] == A else r.continue_())   # A의 초안은 이 브라우저에만 남긴다(서버 임시 저장 실패 상황)
        pg, rid, by, ta = _start(gw, ctx, plate_file)
        pg.evaluate("([s,v])=>{const e=document.querySelector(s);e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}))}", [ta, DRAFT])
        pg.wait_for_timeout(1200)
        assert _reopen(pg, ta) == DRAFT and pg.evaluate("window.__gen.W.sel") == by["edge.y0"]         # 같은 사용자: 초안과 선택 부위가 돌아온다
        keys_a = pg.evaluate("Object.keys(localStorage).sort()")

        who["scope"] = B                                                                              # 같은 브라우저, 다른 계정
        del sent[:]
        assert _reopen(pg, ta) == ""                                                                  # B 화면에 A의 초안 표시 0
        assert DRAFT not in pg.inner_text("body")
        assert not [s for s in sent if s.get("value")], sent                                          # B 세션으로 A 초안 쓰기 0
        assert pg.evaluate("window.__gen.W.sel") != by["edge.y0"]                                     # A의 화면 상태도 따르지 않는다
        assert pg.evaluate("(r)=>(window.__gen.W.T.reviews[0].drafts||{}).chat", rid) in (None, {"rev": 0, "value": None}) or not pg.evaluate("(window.__gen.W.T.reviews[0].drafts||{chat:{}}).chat.value")
        assert set(keys_a) <= set(pg.evaluate("Object.keys(localStorage)"))                           # A의 보관분은 지우지 않았다

        who["scope"] = A                                                                              # A가 다시 로그인
        assert _reopen(pg, ta) == DRAFT and pg.evaluate("window.__gen.W.sel") == by["edge.y0"]
        assert pg.errs == []
    finally:
        ctx.close()


def test_when_the_login_scope_cannot_be_confirmed_a_kept_draft_is_neither_shown_nor_sent(gw, br, plate_file):
    who = {"scope": A}
    ctx, sent = _ctx(br, who)
    try:
        ctx.route("**/api/target", lambda r: r.abort() if '"review_draft"' in (r.request.post_data or "") and who["scope"] == A else r.continue_())
        pg, rid, by, ta = _start(gw, ctx, plate_file)
        pg.evaluate("([s,v])=>{const e=document.querySelector(s);e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}))}", [ta, DRAFT])
        pg.wait_for_timeout(1200)
        keys = pg.evaluate("Object.keys(localStorage).sort()")
        who["scope"] = None                                                                           # 로그인 만료: 범위를 확인할 수 없다
        del sent[:]
        assert _reopen(pg, ta) == ""
        assert not [s for s in sent if s.get("value")], sent
        assert pg.evaluate("window.__gen.W.sel") != by["edge.y0"]
        assert pg.evaluate("Object.keys(localStorage).sort()") == keys                                # 보관분은 그대로(지우지도 새로 쓰지도 않음)
        assert pg.errs == []
    finally:
        ctx.close()


def test_kept_items_without_a_user_scope_are_not_restored_sent_or_deleted(gw, br, plate_file):
    who = {"scope": A}
    ctx, sent = _ctx(br, who)
    try:
        pg, rid, by, ta = _start(gw, ctx, plate_file)
        tid = pg.evaluate("window.__gen.W.T.target_id")
        old = {f"cont.gen.draft.{tid}.{rid}": "사용자 범위가 없던 때의 초안", f"cont.gen.view.{tid}": json.dumps({"sel": by["edge.x0"], "aux": "cond"})}
        pg.evaluate("o=>{localStorage.clear();for(const k in o)localStorage.setItem(k,o[k])}", old)
        del sent[:]
        assert _reopen(pg, ta) == ""                                                                  # 누구 것인지 알 수 없는 초안은 올리지 않는다
        assert not [s for s in sent if s.get("value")], sent
        assert pg.evaluate("window.__gen.W.sel") != by["edge.x0"]
        assert pg.evaluate("o=>Object.keys(o).every(k=>localStorage.getItem(k)===o[k])", old)         # 지우지도 바꾸지도 않는다
        assert pg.errs == []
    finally:
        ctx.close()


def test_a_target_that_cannot_be_opened_leaves_no_usable_inputs_and_sends_nothing(gw, br):
    """다른 계정의 대상 주소처럼 열 수 없는 대상: 안내만 보이고 대화·메모·조건 입력과 버튼은 쓸 수 없다. 쓰기 요청은 없다."""
    ctx = br.new_context(viewport={"width": 1280, "height": 720})
    try:
        pg = ctx.new_page()
        errs, posts = [], []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
        pg.goto(gw[0] + "/physics?target=tgt-000000000000&project=prj-rv")
        pg.wait_for_function("document.getElementById('gws').dataset.notarget==='1'", timeout=20000)
        assert "대상을 열지 못했습니다" in pg.inner_text("#gwho")
        live = pg.evaluate("[...document.querySelectorAll('#gws input,#gws textarea,#gws select,#gws button')].filter(e=>!e.disabled&&e.offsetParent!==null).map(e=>e.id||e.textContent.trim().slice(0,20))")
        assert live == [], live                                                                       # 보이는 입력·버튼 중 쓸 수 있는 것이 없다
        pg.wait_for_timeout(1200)
        assert posts == [] and errs == [], (posts, errs)
    finally:
        ctx.close()


# ---------------------------------------------------------------- FB-107-R2: 열어 둔 이전 계정의 탭
@pytest.mark.parametrize("now", [B, None], ids=["other-account", "expired"])
@pytest.mark.parametrize("path", ["return-to-tab", "pending-save"])
def test_a_tab_left_open_hides_the_previous_account_and_sends_nothing(gw, br, plate_file, now, path):
    """A의 검토 화면을 열어 둔 채 다른 탭에서 로그아웃·B 로그인(또는 만료)한 뒤 그 화면으로 돌아온 경우.
    이전 화면의 내용을 숨기고, 대기 중이던 저장을 포함해 아무것도 보내지 않는다. A가 다시 열면 서버 초안이 그대로다."""
    who = {"scope": A}
    ctx, sent = _ctx(br, who)
    try:
        pg, rid, by, ta = _start(gw, ctx, plate_file)
        with pg.expect_response(lambda r: r.request.method == "POST" and '"review_draft"' in (r.request.post_data or ""), timeout=15000) as saved:
            pg.fill(ta, DRAFT)
        assert saved.value.status == 200                                                              # A의 초안이 서버에 임시 저장됐다
        pg.wait_for_timeout(1200)                                                                      # 계정 확인 결과를 잠깐 재사용하는 시간(1초)을 넘긴다
        posts = []
        pg.on("request", lambda r: posts.append(json.loads(r.post_data).get("action")) if r.method == "POST" and r.post_data else None)
        n0 = len(sent)
        if path == "pending-save":                                                                    # 저장 대기(0.7초) 중에 계정이 바뀐다
            pg.type(ta, " 더")
            who["scope"] = now
        else:                                                                                         # 계정이 바뀐 뒤 이 탭으로 돌아온다
            who["scope"] = now
            pg.evaluate("window.dispatchEvent(new Event('focus'))")
        pg.wait_for_selector("#glocked", state="visible", timeout=10000)
        pg.wait_for_timeout(1500)
        assert pg.evaluate("document.getElementById('gws').hidden") is True
        text = pg.inner_text("body")
        assert DRAFT not in text and ("로그인이 끝났습니다" if now is None else "로그인한 계정이 바뀌었습니다") in text, text[:300]
        assert pg.evaluate("['cont-project','cont-target'].every(i=>{const e=document.getElementById(i);return !e||e.offsetParent===null})")   # 상단 줄의 이전 대상·프로젝트 표시도 숨긴다
        assert pg.evaluate("[...document.querySelectorAll('#gws textarea')].every(t=>t.value==='')")      # 숨긴 입력칸에도 이전 글이 남지 않는다
        assert posts == [] and len(sent) == n0, (posts, sent[n0:])                                      # 전송 시도 0(서버 수락 0)
        who["scope"] = A                                                                              # A가 다시 로그인해 연다
        _reopen(pg, ta)
        assert pg.evaluate("window.__gen.W.T.reviews[0].drafts.chat.value") == DRAFT                    # 서버 초안은 그대로
        assert pg.input_value(ta).startswith(DRAFT)
        assert pg.errs == [], pg.errs
    finally:
        ctx.close()

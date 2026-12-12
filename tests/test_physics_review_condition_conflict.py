"""UI-31: 검토별 조건 저장이 409로 거절될 때(전역 조건과 별도 경로).

두 브라우저가 같은 대상의 같은 검토를 연다. 한쪽이 3100을 먼저 저장하면 다른 쪽의 3200은 낡은 개정이라 거절된다.
확인하는 것:
- 거절된 쪽의 입력(3200)이 입력칸에 남고, 거절 사실을 알린다. 서버의 그 검토 조건은 3100 그대로다(덮어쓰지 않음). 자동 재전송·계산은 없다.
- 다른 검토의 대화 초안과 조건은 그대로다.
이 시험이 다루지 않는 것(현재 화면에 없음): 거절 값·서버 최신 값·개정을 나란히 보여 주는 안내와 고르는 버튼. 전역 조건의 충돌 안내(C-01)와 같은 수준이 아니다.
AI·계산 호출은 없다.
"""
from __future__ import annotations

import json

import pytest

from test_physics_review_flow import _new, _open, _tab, br, gw, plate_file  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser
OTHER = "다른 검토에 쓰던 합성 초안"


def _save(pg, w, load):
    _tab(pg, w, "cond")
    pg.fill(f"{w} [data-k=load]", str(load))
    with pg.expect_response(lambda r: r.request.method == "POST" and "/api/target" in r.url and '"review_conditions"' in (r.request.post_data or "")) as info:
        pg.click(f"{w} [data-act=savecond]")
    return info.value.status


def test_rejected_review_condition_keeps_my_input_and_other_reviews(gw, br, plate_file):
    pg1, prov, by, errs1 = _open(gw, br, plate_file, (1440, 900))
    r1 = _new(pg1, by["hole.1"], False)
    r2 = _new(pg1, by["top"], False)
    w1, w2 = f".grw[data-review='{r1}']", f".grw[data-review='{r2}']"
    _tab(pg1, w1, "cond")
    pg1.select_option(f"{w1} [data-k=mat]", "steel")
    assert _save(pg1, w1, 3000) == 200
    _tab(pg1, w2, "chat")
    with pg1.expect_response(lambda r: r.request.method == "POST" and "/api/target" in r.url and '"review_draft"' in (r.request.post_data or ""), timeout=15000) as dr:
        pg1.fill(f"{w2} textarea.grin", OTHER)
    assert dr.value.status == 200                                                              # 다른 검토의 초안이 서버에 임시 저장됐다
    tid = pg1.evaluate("window.__gen.W.T.target_id")
    ctx2 = br.new_context(viewport={"width": 1440, "height": 900})
    try:
        pg2 = ctx2.new_page()
        errs2 = []
        pg2.on("pageerror", lambda e: errs2.append(str(e)))
        posts = []
        pg2.on("request", lambda r: posts.append(json.loads(r.post_data).get("action")) if r.method == "POST" and "/api/target" in r.url and r.post_data else None)
        pg2.goto(gw[0] + f"/physics?target={tid}&project=prj-rv")
        pg2.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===2", timeout=30000)
        pg2.wait_for_selector(w1, timeout=20000)
        assert _save(pg1, w1, 3100) == 200                                                         # 다른 창이 먼저 저장
        assert _save(pg2, w1, 3200) == 409                                                         # 내 3200은 낡은 개정 → 거절
        pg2.wait_for_function("(s)=>document.querySelector(s).innerText.includes('조건이 다른 곳에서 바뀌었습니다')", arg=w1, timeout=10000)
        pg2.wait_for_timeout(1500)
        _tab(pg2, w1, "cond")
        assert pg2.input_value(f"{w1} [data-k=load]") == "3200"                                    # 거절된 내 입력이 남아 있다
        srv = pg2.evaluate("(r)=>window.__gen.W.T.reviews.find(x=>x.review_id===r).conditions.load_n", r1)
        assert srv == 3100                                                                         # 서버 값은 덮이지 않았다
        assert posts.count("review_conditions") == 1 and "review_calc" not in posts                # 자동 재전송·계산 없음
        _tab(pg2, w2, "chat")
        assert pg2.input_value(f"{w2} textarea.grin") == OTHER                                     # 다른 검토의 초안은 그대로
        assert pg2.evaluate("(r)=>window.__gen.W.T.reviews.find(x=>x.review_id===r).drafts.chat.value", r2) == OTHER
        assert pg2.evaluate("window.__gen.W.T.runs.length") == 0
        assert not errs1 and not errs2, (errs1, errs2)
    finally:
        ctx2.close()


# ---------------------------------------------------------------- UI-31-D1·D2: 읽을 수 있는 카드, 새로고침·재열기 복원, 서버 재변경
_ACTS = ("review_conditions", "review_draft", "review_calc", "conditions")


def _pair(gw, br, plate_file):
    """X(창 1)와 Y(창 2)가 같은 대상의 검토 r1을 연다. r1은 3000으로 저장돼 있고, 다른 검토 r2에는 4000과 질문 초안이 있다."""
    x, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    r1 = _new(x, by["hole.1"], False)
    r2 = _new(x, by["top"], False)
    w1, w2 = f".grw[data-review='{r1}']", f".grw[data-review='{r2}']"
    _tab(x, w1, "cond")
    x.select_option(f"{w1} [data-k=mat]", "steel")
    assert _save(x, w1, 3000) == 200
    _tab(x, w2, "cond")
    x.select_option(f"{w2} [data-k=mat]", "steel")
    assert _save(x, w2, 4000) == 200
    _tab(x, w2, "chat")
    with x.expect_response(lambda r: r.request.method == "POST" and '"review_draft"' in (r.request.post_data or ""), timeout=15000):
        x.fill(f"{w2} textarea.grin", OTHER)
    tid = x.evaluate("window.__gen.W.T.target_id")
    posts = []
    x.on("request", lambda r: posts.append(json.loads(r.post_data).get("action")) if r.method == "POST" and "/api/target" in r.url and r.post_data else None)
    ctx2 = br.new_context(viewport={"width": 1440, "height": 900})
    y = ctx2.new_page()
    y.goto(gw[0] + f"/physics?target={tid}&project=prj-rv")
    y.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===2", timeout=30000)
    y.wait_for_selector(w1, timeout=20000)
    x.reload()                                                                                      # X가 3000을 본 상태에서 시작
    x.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===2", timeout=30000)
    x.wait_for_selector(w1, timeout=20000)
    posts.clear()
    return x, y, ctx2, r1, r2, w1, w2, tid, posts, errs


def _card(pg, w):
    """카드의 제목·세 줄('이름: 값')·안내·'자세히 보기' 안의 내용까지 한 글로 읽는다(접혀 있어도 읽는다)."""
    return pg.evaluate("(s)=>{const e=document.querySelector(s);return [e.querySelector('.grct').textContent,...[...e.querySelectorAll('.grcrow')].map(r=>r.children[0].textContent+': '+r.children[1].textContent),"
                       "...[...e.querySelectorAll('.note')].map(n=>n.textContent)].join('\\n')}", f"{w} .grcconf")


def _card_shown(pg, w):
    """펼치지 않고 바로 보이는 부분."""
    return pg.inner_text(f"{w} .grcconf")


def _writes(posts):
    return {a: posts.count(a) for a in _ACTS if posts.count(a)}


def _since_save(posts):
    """조건 저장 요청이 나간 뒤의 쓰기만 센다. 그 전의 조건 초안 임시 저장(입력 뒤 0.7초)은 충돌 전의 정상 동작이라 따로 본다."""
    i = posts.index("review_conditions") if "review_conditions" in posts else len(posts)
    return _writes(posts[i:])


def _srv(pg, rid):
    return pg.evaluate("(r)=>{const c=window.__gen.W.T.reviews.find(x=>x.review_id===r).conditions;return [c.load_n,c.rev]}", rid)


def test_rejected_review_condition_card_is_readable_and_survives_reload_and_reopen(gw, br, plate_file):
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        assert _save(y, w1, 3100) == 200
        assert _save(x, w1, 3200) == 409
        x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
        rev = _srv(x, r1)[1]
        t = _card(x, w1)
        assert "저장하지 못한 값: 강재 · 하중 3200 N" in t and f"서버 최신 값 · 개정 {rev}: 강재 · 하중 3100 N" in t, t   # D1: 값·단위·개정을 읽을 수 있다
        assert "null" not in t and "{" not in t and "undefined" not in t, t
        assert _since_save(posts) == {"review_conditions": 1}, posts                                     # 충돌을 낸 최초 쓰기 1건뿐
        seen = x.evaluate("(s)=>[...document.querySelectorAll(s+' .grcconf button')].map(e=>{const r=e.getBoundingClientRect(),h=e.closest('.grbody').getBoundingClientRect();return r.top>=h.top&&r.bottom<=h.bottom&&r.bottom<=innerHeight})", w1)
        assert seen == [True, True], seen                                                              # 떠 있는 창에서 스크롤 없이 두 버튼이 보인다
        x.wait_for_timeout(1200)                                                                    # 초안 저장 지연이 지나도 조건 초안을 따로 보내지 않는다
        assert _since_save(posts) == {"review_conditions": 1}, posts
        x.fill(f"{w1} [data-k=load]", "3250")                                                        # 거절 뒤 추가 편집
        x.press(f"{w1} [data-k=load]", "Tab")
        x.wait_for_function("(s)=>document.querySelector(s+' .grcconf').innerText.includes('3250')", arg=w1, timeout=10000)
        t = _card(x, w1)
        assert "저장하지 못한 값: 강재 · 하중 3200 N" in t and "현재 입력: 강재 · 하중 3250 N" in t, t
        x.wait_for_timeout(1200)
        assert _since_save(posts) == {"review_conditions": 1}, posts                                     # 편집만으로 쓰기 없음
        for b in ("ccmine", "ccserver"):                                                            # 두 버튼: 화면 안, 키보드로 닿는다
            box = x.evaluate("(s)=>{const e=document.querySelector(s);e.focus();const r=e.getBoundingClientRect();return [document.activeElement===e,r.top>=0,r.bottom<=innerHeight,r.left>=0,r.right<=innerWidth,e.disabled]}", f"{w1} [data-act={b}]")
            assert box == [True, True, True, True, True, False], (b, box)
        assert x.evaluate("(s)=>document.querySelector(s).disabled", f"{w1} [data-act=calc]") is True  # 고르기 전에는 계산 불가

        for how in ("reload", "reopen"):                                                            # D2: 새로고침, 같은 프로젝트에서 다시 열기
            posts.clear()
            x.reload() if how == "reload" else x.goto(gw[0] + f"/physics?target={tid}&project=prj-rv")
            x.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===2", timeout=30000)
            x.wait_for_selector(f"{w1} .grcconf", timeout=20000)
            x.wait_for_timeout(1500)
            t = _card(x, w1)
            assert "복원했습니다" in t and "저장하지 못한 값: 강재 · 하중 3200 N" in t and "현재 입력: 강재 · 하중 3250 N" in t and f"서버 최신 값 · 개정 {rev}: 강재 · 하중 3100 N" in t, (how, t)
            assert x.input_value(f"{w1} [data-k=load]") == "3250", how
            assert _writes(posts) == {}, (how, posts)                                                # 복원만으로 조건·초안 쓰기, 계산 없음
            assert _srv(x, r1) == [3100, rev]

        _tab(x, w2, "cond")                                                                         # 다른 검토: 4000과 질문 초안, 전역 조건, 실행 없음
        assert x.input_value(f"{w2} [data-k=load]") == "4000"
        _tab(x, w2, "chat")
        assert x.input_value(f"{w2} textarea.grin") == OTHER
        assert x.evaluate("window.__gen.W.T.runs.length") == 0 and not x.evaluate("!!window.__gen.W.T.conditions")
        assert not errs, errs
    finally:
        ctx2.close()


def test_a_slow_save_sends_no_draft_after_the_request_and_a_dropped_input_does_not_come_back(gw, br, plate_file):
    """CI에서 본 추가 초안 쓰기의 재현: 입력 뒤 초안 전송 대기(0.7초)가 저장 응답보다 먼저 끝나는 느린 환경.
    구간별로 나눠 본다 - ① 저장 전 입력(초안 임시 저장 1건은 정상) ② 저장 요청~409~카드 ③ 서버 값 사용 ④ 새로고침."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        assert _save(y, w1, 3100) == 200
        _tab(x, w1, "cond")
        with x.expect_response(lambda r: r.request.method == "POST" and '"review_draft"' in (r.request.post_data or ""), timeout=15000):
            x.fill(f"{w1} [data-k=load]", "3200")                                                    # ① 입력하고 기다리면 초안이 서버에 임시 저장된다
        x.wait_for_timeout(1000)                                                                    # 다른 창의 저장으로 초안 개정이 바뀌어 있으면 최신 개정으로 한 번 다시 보낸다(초안 쓰기만)
        assert set(_writes(posts)) == {"review_draft"}, posts
        posts.clear()

        def slow(route):
            body = route.request.post_data or ""
            if route.request.method == "POST" and '"review_conditions"' in body:
                x.wait_for_timeout(1600)                                                             # 저장 응답이 초안 전송 대기보다 늦다
            route.continue_()
        x.route("**/api/target*", slow)
        x.fill(f"{w1} [data-k=load]", "3210")                                                        # ② 고친 직후 바로 저장을 누른다(초안 전송 대기 중)
        with x.expect_response(lambda r: r.request.method == "POST" and '"review_conditions"' in (r.request.post_data or ""), timeout=20000) as info:
            x.click(f"{w1} [data-act=savecond]")
        assert info.value.status == 409
        x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
        x.wait_for_timeout(1500)
        assert posts.count("review_conditions") == 1 and _since_save(posts) == {"review_conditions": 1}, posts   # 저장 요청 뒤에는 초안 쓰기 없음
        assert "review_draft" not in posts, posts                                                    # 저장을 누르면 대기 중이던 초안 전송도 취소된다
        x.unroute("**/api/target*", slow)
        assert x.input_value(f"{w1} [data-k=load]") == "3210"                                        # 거절된 입력은 그대로
        rev = _srv(x, r1)[1]

        posts.clear()                                                                               # ③ 서버 값 사용
        x.click(f"{w1} [data-act=ccserver]")
        x.wait_for_function("(s)=>!document.querySelector(s+' .grcconf')", arg=w1, timeout=15000)
        assert x.input_value(f"{w1} [data-k=load]") == "3100" and _srv(x, r1) == [3100, rev]
        x.wait_for_timeout(800)
        assert _writes(posts) == {"review_draft": 1}, posts                                          # 조건 쓰기·계산 없음. 서버에 남은 임시 저장본 1건만 비운다
        assert "임시 저장본도 비웠습니다" in x.inner_text(w1)

        posts.clear()                                                                               # ④ 새로고침: 버린 입력(①의 임시 저장본 3200)이 되살아나지 않는다
        x.reload()
        x.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===2", timeout=30000)
        x.wait_for_selector(w1, timeout=20000)
        x.wait_for_timeout(1500)
        _tab(x, w1, "cond")
        assert x.input_value(f"{w1} [data-k=load]") == "3100", x.inner_text(w1)
        assert x.locator(f"{w1} .grcconf").count() == 0
        assert "review_conditions" not in posts and "review_calc" not in posts, posts
        assert not errs, errs
    finally:
        ctx2.close()


@pytest.mark.parametrize("choice", ["ccmine", "ccserver"])
def test_choice_after_the_server_changed_again_shows_the_new_value_first(gw, br, plate_file, choice):
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        assert _save(y, w1, 3100) == 200
        assert _save(x, w1, 3200) == 409
        x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
        rev1 = _srv(x, r1)[1]
        x.fill(f"{w1} [data-k=load]", "3250")
        x.press(f"{w1} [data-k=load]", "Tab")
        assert _save(y, w1, 3300) == 200                                                             # X가 고르기 전에 서버가 다시 바뀐다
        posts.clear()
        drafts = []                                                                                  # 이 구간의 초안 쓰기 본문(느린 실행의 자동 보관 때문에 서버에 내 초안이 이미 있었는지 가린다)
        x.on("request", lambda r: drafts.append(json.loads(r.post_data)) if r.method == "POST" and "/api/target" in r.url and r.post_data and '"review_draft"' in r.post_data else None)
        x.click(f"{w1} [data-act={choice}]")
        x.wait_for_function("(s)=>document.querySelector(s+' .grcconf')&&document.querySelector(s+' .grcconf').innerText.includes('3300')", arg=w1, timeout=15000)
        rev2 = _srv(x, r1)[1]
        t = _card(x, w1)
        assert rev2 > rev1 and f"서버 최신 값 · 개정 {rev2}: 강재 · 하중 3300 N" in t and f"이전에 본 서버 값(개정 {rev1}, 과거 값): 강재 · 하중 3100 N" in t, t
        assert _srv(x, r1)[0] == 3300 and x.input_value(f"{w1} [data-k=load]") == "3250"             # 덮어쓰지 않았고 내 입력도 그대로
        assert _writes(posts) == ({"review_conditions": 1} if choice == "ccmine" else {}), posts      # 다시 저장은 거절된 1건, 서버 값 사용은 쓰기 없음
        posts.clear()
        if choice == "ccmine":                                                                      # 새 개정을 본 뒤의 명시적 쓰기
            with x.expect_response(lambda r: r.request.method == "POST" and '"review_conditions"' in (r.request.post_data or "")) as info:
                x.click(f"{w1} [data-act=ccmine]")
            assert info.value.status == 200
            x.wait_for_function("(s)=>!document.querySelector(s+' .grcconf')", arg=w1, timeout=15000)
            x.wait_for_function("(r)=>window.__gen.W.T.reviews.find(v=>v.review_id===r).conditions.load_n===3250", arg=r1, timeout=15000)   # 화면이 읽은 서버 값도 3250
            assert posts.count("review_conditions") == 1 and "review_calc" not in posts
        else:
            x.click(f"{w1} [data-act=ccserver]")
            x.wait_for_function("(s)=>!document.querySelector(s+' .grcconf')", arg=w1, timeout=15000)
            assert x.input_value(f"{w1} [data-k=load]") == "3300" and _srv(x, r1)[0] == 3300
            # 서버 값을 쓰면 새 쓰기는 없다. 단 입력 0.7초 뒤의 자동 보관이 저장 클릭 전에 나간 느린 실행에서는 서버에 내 초안이 이미 있어, 그것을 비우는 쓰기 1건(정상 정리)이 있다:
            # 그 경우 허용하는 것은 조건 초안 비우기 1건뿐이고 값을 새로 쓰는 호출은 실패다
            w = _writes(posts)
            assert w in ({}, {"review_draft": 1}), (posts, drafts)
            if w:
                assert len(drafts) == 1 and drafts[0].get("kind") == "cond" and not drafts[0].get("value"), drafts
        x.reload()                                                                                  # 고른 뒤에는 보관분이 남지 않는다
        x.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===2", timeout=30000)
        x.wait_for_selector(w1, timeout=20000)
        x.wait_for_timeout(800)
        assert x.locator(f"{w1} .grcconf").count() == 0
        assert x.evaluate("(r)=>window.__gen.W.T.reviews.find(v=>v.review_id===r).conditions.load_n", r2) == 4000
        assert x.evaluate("window.__gen.W.T.runs.length") == 0 and not errs, errs
    finally:
        ctx2.close()


# ---------------------------------------------------------------- 응답을 기다리는 동안의 새 입력, 중복 클릭, 보관 실패 안내, 오른쪽 고정
_SLOW = """()=>{const f=window.fetch;window.__slow=0;window.fetch=async function(u,o){const r=await f.apply(this,arguments);
 if(window.__slow&&o&&typeof o.body==='string'&&o.body.includes('"review_conditions"'))await new Promise(k=>setTimeout(k,window.__slow));return r}}"""


def _conflict(x, y, w1):
    assert _save(y, w1, 3100) == 200
    assert _save(x, w1, 3200) == 409
    x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
    x.fill(f"{w1} [data-k=load]", "3250")
    x.press(f"{w1} [data-k=load]", "Tab")


@pytest.mark.parametrize("path", ["save-409", "resave-200", "resave-409"])
def test_input_typed_while_waiting_for_the_save_reply_is_kept(gw, br, plate_file, path):
    """저장 요청의 응답이 늦게 오는 동안 3275를 새로 입력한다. 응답이 200이든 409든 3275는 미저장 입력으로 남고, 서버 값·개정과 따로 보인다. 중복 클릭은 요청을 늘리지 않는다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        x.evaluate("(" + _SLOW + ")()")
        if path == "save-409":
            assert _save(y, w1, 3100) == 200
            _tab(x, w1, "cond")
            x.fill(f"{w1} [data-k=load]", "3200")
            act, want_srv, mine = "savecond", 3100, "3200"
        else:
            _conflict(x, y, w1)
            if path == "resave-409":
                assert _save(y, w1, 3300) == 200
            act, want_srv, mine = "ccmine", (3250 if path == "resave-200" else 3300), "3250"
        posts.clear()
        x.evaluate("window.__slow=1500")
        with x.expect_response(lambda r: r.request.method == "POST" and '"review_conditions"' in (r.request.post_data or "")) as info:
            x.click(f"{w1} [data-act={act}]")
            x.evaluate("(s)=>{const b=document.querySelector(s);if(b)b.click()}", f"{w1} [data-act={act}]")   # 중복 클릭
            x.fill(f"{w1} [data-k=load]", "3275")                                                    # 응답을 기다리는 동안 새 입력
        assert info.value.status == (200 if path == "resave-200" else 409)
        x.wait_for_function("(a)=>window.__gen.W.T.reviews.find(v=>v.review_id===a[0]).conditions.load_n===a[1] && !(window.__gen.RV.busy||{})[a[0]]", arg=[r1, want_srv], timeout=20000)
        x.evaluate("window.__slow=0")
        x.wait_for_timeout(1500)
        _tab(x, w1, "cond")
        assert x.input_value(f"{w1} [data-k=load]") == "3275", path                                  # 새 입력이 남아 있다
        assert _srv(x, r1)[0] == want_srv                                                            # 서버 값은 따로
        assert posts.count("review_conditions") == 1 and "review_calc" not in posts, posts            # 중복 클릭은 요청을 늘리지 않는다. 계산 없음
        if path == "resave-200":
            assert x.locator(f"{w1} .grcconf").count() == 0 and x.locator(f"{w1} .grdirty").count() == 1   # 충돌은 끝났고 3275는 저장하지 않은 변경
        else:
            t = _card(x, w1)
            assert f"저장하지 못한 값: 강재 · 하중 {mine} N" in t and "현재 입력: 강재 · 하중 3275 N" in t and f"하중 {want_srv} N" in t, t
        assert x.evaluate("(r)=>{const v=window.__gen.W.T.reviews.find(v=>v.review_id===r);return [v.conditions.load_n,v.drafts.chat.value]}", r2) == [4000, OTHER]
        assert x.evaluate("window.__gen.W.T.runs.length") == 0 and not errs, errs
    finally:
        ctx2.close()


def test_card_says_so_when_the_browser_cannot_keep_the_rejected_input(gw, br, plate_file):
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        x.evaluate("()=>{const s=Storage.prototype.setItem;Storage.prototype.setItem=function(k){if(String(k).startsWith('cont.gen.rcconf.'))throw new DOMException('blocked','QuotaExceededError');return s.apply(this,arguments)}}")
        assert _save(y, w1, 3100) == 200
        assert _save(x, w1, 3200) == 409
        x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
        t = _card(x, w1)
        assert "임시 보관하지 못했습니다" in t and "새로고침 뒤에도 남습니다" not in t, t              # 복원된다고 말하지 않는다
        assert x.input_value(f"{w1} [data-k=load]") == "3200" and not errs, errs
    finally:
        ctx2.close()


@pytest.mark.parametrize("vp", [(1280, 720), (1024, 700)])
def test_docked_conflict_card_buttons_are_visible_and_keyboard_reachable(gw, br, plate_file, vp):
    """오른쪽 고정 영역: 충돌 카드와 두 버튼이 탭을 열었을 때 화면 안에 보이고, Tab으로 닿아 Enter로 실행된다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        x.set_viewport_size({"width": vp[0], "height": vp[1]})
        _conflict(x, y, w1)
        x.click(f"{w1} [data-act=dock]")
        x.wait_for_selector("#grevdetail .grcconf", timeout=10000)
        x.wait_for_timeout(500)
        D = "#grevdetail"
        seen = x.evaluate("(d)=>[...document.querySelectorAll(d+' .grcconf button')].map(e=>{const r=e.getBoundingClientRect(),t=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return [e.dataset.act,r.top>=0&&r.bottom<=innerHeight&&r.left>=0&&r.right<=innerWidth,t===e]})", D)
        assert seen == [["ccmine", True, True], ["ccserver", True, True]], (vp, seen)                 # 스크롤 없이 화면 안, 다른 것에 가리지 않음
        x.focus(f"{D} [data-act=ccmine]")
        x.keyboard.press("Tab")
        assert x.evaluate("document.activeElement.dataset.act") == "ccserver"
        posts.clear()
        x.keyboard.press("Enter")                                                                   # 서버 값 사용(서버가 그대로이므로 바로 적용)
        x.wait_for_function("(d)=>!document.querySelector(d+' .grcconf')", arg=D, timeout=15000)
        w = _writes(posts)                                                                           # 느린 환경에서는 저장 전에 임시 저장된 조건 초안이 서버에 있어, 서버 값 적용 때 그 초안을 비우는 쓰기 1건이 정상으로 나간다(CI 52f8860에서 관측, 입력~저장 1.1초 간격으로 재현)
        assert x.input_value(f"{D} [data-k=load]") == "3100" and w in ({}, {"review_draft": 1}) and _srv(x, r1)[0] == 3100, w
        assert not errs, errs
    finally:
        ctx2.close()


def test_use_server_value_records_the_lookup_and_survives_a_failed_lookup(gw, br, plate_file):
    """'서버 값 사용'은 조회만 한다: 누를 때마다 대상 조회 1건, 응답의 개정이 카드에 그대로 보이고, 같은 개정을 다시 확인한 뒤에만 입력칸이 바뀐다.
    조회가 실패하면 카드와 현재 입력이 그대로 남고 다시 고를 수 있다. 한 번 내 값으로 저장한 뒤 다시 생긴 충돌에서도 같다(검토창 v2.3 실패 순서)."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        gets = []

        def on_resp(r):
            if r.request.method == "GET" and "/api/target?id=" in r.url:
                try:
                    j = r.json(); rev = next(v for v in j["reviews"] if v["review_id"] == r1)["conditions"].get("rev")
                except Exception:
                    rev = None
                gets.append((r.status, rev))
        x.on("response", on_resp)
        _conflict(x, y, w1)                                                                          # X 3200 거절, 3250 편집
        x.click(f"{w1} [data-act=ccmine]")                                                           # 먼저 내 값 3250을 저장한다
        x.wait_for_function("(s)=>!document.querySelector(s+' .grcconf')", arg=w1, timeout=15000)
        x.wait_for_timeout(1500)
        y.evaluate("window.__gen.reload()")                                                          # Y가 X의 저장을 본 뒤 다시 바꾼다
        assert _save(y, w1, 3400) == 200                                                             # 다시 충돌: Y 3400 → X 3450 거절 → 3475 편집
        _tab(x, w1, "cond")
        assert _save(x, w1, 3450) == 409
        x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
        x.fill(f"{w1} [data-k=load]", "3475"); x.press(f"{w1} [data-k=load]", "Tab")
        rev_a = _srv(x, r1)[1]
        assert _save(y, w1, 3600) == 200                                                             # 그 사이 Y가 다시 3600
        x.wait_for_timeout(300)
        # 1) 조회 실패: 카드·입력 그대로, 안내가 카드에 남는다
        posts.clear(); del gets[:]
        x.route("**/api/target?id=*", lambda r: r.abort() if r.request.method == "GET" else r.continue_())
        x.click(f"{w1} [data-act=ccserver]")
        x.wait_for_function("(s)=>(document.querySelector(s+' .grcmsg')||{}).textContent?.includes('조회하지 못했습니다')", arg=w1, timeout=15000)
        assert x.input_value(f"{w1} [data-k=load]") == "3475" and f"서버 최신 값 · 개정 {rev_a}: 강재 · 하중 3400 N" in _card(x, w1)
        assert _writes(posts) == {} and "review_calc" not in posts
        x.unroute("**/api/target?id=*")
        # 2) 첫 클릭: 조회 200, 응답 개정이 카드에 보이고 입력은 그대로
        del gets[:]
        x.click(f"{w1} [data-act=ccserver]")
        x.wait_for_function("(s)=>document.querySelector(s+' .grcconf').textContent.includes('3600')", arg=w1, timeout=15000)
        x.wait_for_function("(r)=>!window.__gen.RV.busy[r]", arg=r1, timeout=10000)
        rev_b = _srv(x, r1)[1]
        assert gets and gets[-1] == (200, rev_b) and rev_b > rev_a, gets                             # 조회 요청·상태·응답 개정
        t = _card(x, w1)
        assert f"서버 최신 값 · 개정 {rev_b}: 강재 · 하중 3600 N" in t and f"이전에 본 서버 값(개정 {rev_a}, 과거 값): 강재 · 하중 3400 N" in t and "현재 입력: 강재 · 하중 3475 N" in t, t
        assert x.input_value(f"{w1} [data-k=load]") == "3475" and _writes(posts) == {}
        # 3) 다시 선택: 같은 개정을 다시 확인하고 입력칸만 서버 값으로
        del gets[:]
        x.click(f"{w1} [data-act=ccserver]")
        x.wait_for_function("(s)=>!document.querySelector(s+' .grcconf')", arg=w1, timeout=15000)
        for _ in range(50):                                                                         # 조회 응답 기록은 화면 갱신보다 조금 늦게 도착할 수 있다
            if gets:
                break
            x.wait_for_timeout(100)
        assert gets and gets[-1] == (200, rev_b), gets
        assert x.input_value(f"{w1} [data-k=load]") == "3600" and _srv(x, r1) == [3600, rev_b]
        x.wait_for_timeout(800)
        assert "review_conditions" not in posts and "review_calc" not in posts and "conditions" not in posts, posts   # 조건 쓰기·계산 0(남은 임시 저장본 비우기는 초안 쓰기라 따로 센다)
        assert posts.count("review_draft") <= 1, posts
        assert x.evaluate("(r)=>{const v=window.__gen.W.T.reviews.find(v=>v.review_id===r);return [v.conditions.load_n,v.drafts.chat.value]}", r2) == [4000, OTHER]
        assert x.evaluate("window.__gen.W.T.runs.length") == 0 and not errs, errs
    finally:
        ctx2.close()


def test_conflict_card_shows_three_short_rows_and_keeps_the_rest_folded(gw, br, plate_file):
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        assert _save(y, w1, 3100) == 200
        assert _save(x, w1, 3200) == 409
        x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
        x.wait_for_timeout(500)                                                                     # 카드가 나타난 직후(자동으로 카드 위치로 옮긴 뒤)의 배치를 잰다
        geo = x.evaluate("(s)=>{const w=document.querySelector(s).getBoundingClientRect(),c=document.querySelector(s+' .grcconf').getBoundingClientRect(),b=[...document.querySelectorAll(s+' .grcbtn button')].map(e=>e.getBoundingClientRect());"
                         "return {top:c.top>=w.top-1,btn:b.every(r=>r.bottom<=Math.min(w.bottom,innerHeight)+1&&r.top>=w.top),h:b.map(r=>Math.round(r.height))}}", w1)
        assert geo["top"] and geo["btn"] and min(geo["h"]) >= 44, geo                                 # 카드 윗부분과 두 버튼이 창 안에 있다
        x.fill(f"{w1} [data-k=load]", "3250")                                                        # 입력칸으로 가면 창 안이 그 위치로 스크롤될 수 있다(사용자가 옮긴 위치를 되돌리지 않는다)
        x.press(f"{w1} [data-k=load]", "Tab")
        rev = _srv(x, r1)[1]
        shown = _card_shown(x, w1)
        assert shown.startswith("조건이 다른 곳에서 바뀌었습니다") and "저장하지 못한 값" in shown and "현재 입력" in shown and f"서버 최신 값 · 개정 {rev}" in shown
        assert "임시 보관되어" not in shown and "자세히 보기" in shown                                # 과거 값·복원·보관 설명은 접혀 있다
        x.focus(f"{w1} .grcmore summary"); x.keyboard.press("Enter")
        assert "임시 보관되어 새로고침 뒤에도 남습니다" in _card_shown(x, w1)
        x.fill(f"{w1} [data-k=load]", "3260"); x.wait_for_timeout(400)
        assert x.evaluate("(s)=>document.querySelector(s+' .grcmore').open", w1)                      # 입력해도 펼친 상태가 유지된다
        assert not errs, errs
    finally:
        ctx2.close()


@pytest.mark.parametrize("mode", ["floating", "docked"])
@pytest.mark.parametrize("choice", ["ccserver", "ccmine"])
def test_first_mouse_click_with_focus_still_in_the_input_is_not_lost(gw, br, plate_file, mode, choice):
    """입력칸에 포커스를 둔 채(값을 고치고 Tab을 누르지 않음) 마우스로 한 번 누른다.
    누르는 순간 입력칸이 포커스를 잃으며 change가 나고 카드가 다시 그려지는데, 그 때문에 첫 클릭이 사라지면 안 된다.
    사건 순서(focusout/change → 카드 렌더 → click → 요청 시작)를 기록해 판정한다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        assert _save(y, w1, 3100) == 200
        assert _save(x, w1, 3200) == 409
        x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
        rev1 = _srv(x, r1)[1]
        assert _save(y, w1, 3300) == 200                                                             # 그 사이 서버가 다시 바뀐다
        if mode == "docked":
            x.set_viewport_size({"width": 1280, "height": 720})
            x.click(f"{w1} [data-act=dock]")
            x.wait_for_selector("#grevdetail .grcconf", timeout=10000)
            x.wait_for_timeout(500)
        host = "#grevdetail" if mode == "docked" else w1
        x.evaluate("""(h)=>{window.__ev=[];const log=(n)=>window.__ev.push(n);const el=document.querySelector(h);
            el.addEventListener('focusout',e=>{if(e.target.dataset&&e.target.dataset.k==='load')log('focusout')},true);
            el.addEventListener('change',e=>{if(e.target.dataset&&e.target.dataset.k==='load')log('change')},true);
            el.addEventListener('mousedown',e=>{if(e.target.closest('[data-act^=cc]'))log('mousedown')},true);
            el.addEventListener('click',e=>{if(e.target.closest('[data-act^=cc]'))log('click')},true);
            new MutationObserver(()=>{if(window.__ev[window.__ev.length-1]!=='render')log('render')}).observe(el,{childList:true,subtree:true})}""", host)
        gets = []
        x.on("request", lambda r: (gets.append(r.method), x.evaluate("window.__ev.push('request')")) if "/api/target" in r.url and (r.method == "GET" or '"review_conditions"' in (r.post_data or "")) else None)
        x.click(f"{host} [data-k=load]")
        x.keyboard.press("Control+A")
        x.keyboard.type("3250")                                                                     # Tab을 누르지 않는다: 포커스는 입력칸에 남아 있다
        assert x.evaluate("document.activeElement.dataset.k") == "load"
        posts.clear()
        btn = x.locator(f"{host} [data-act={choice}]")
        btn.scroll_into_view_if_needed()
        bb = btn.bounding_box()
        x.mouse.move(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
        x.mouse.down()
        x.wait_for_timeout(120)                                                                     # 사람이 누르고 떼는 사이
        x.mouse.up()
        try:
            x.wait_for_function("(s)=>{const c=document.querySelector(s+' .grcconf');return c&&c.textContent.includes('3300')}", arg=host, timeout=8000)   # 한 번의 클릭으로 최신 값이 보인다
        except Exception:
            raise AssertionError(("첫 클릭 뒤 최신 값이 보이지 않음", x.evaluate("window.__ev"), gets))
        ev = x.evaluate("window.__ev")
        assert "click" in ev and "request" in ev and ev.index("click") < ev.index("request"), ev
        rev2 = _srv(x, r1)[1]
        assert rev2 > rev1 and x.input_value(f"{host} [data-k=load]") == "3250", ev                  # 내 입력 유지
        assert _srv(x, r1)[0] == 3300
        if choice == "ccserver":
            assert gets == ["GET"], gets                                                             # 대상 조회 1건
            assert "review_conditions" not in posts and "review_calc" not in posts, posts            # 조건 쓰기·계산 0
        else:
            assert posts.count("review_conditions") == 1 and "review_calc" not in posts, posts       # 거절된 저장 1건
        assert not errs, errs
    finally:
        ctx2.close()


def test_docked_panel_scrolled_down_then_409_still_reaches_card_and_buttons(gw, br, plate_file):
    """1280x720: 도킹한 패널을 아래로 스크롤해 둔 상태에서 저장이 409로 거절된다. 그 패널의 카드와 두 버튼에 마우스와 Tab/Enter로 닿는다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        x.set_viewport_size({"width": 1280, "height": 720})
        assert _save(y, w1, 3100) == 200
        _tab(x, w1, "cond")                                                                          # 이 검토를 쓰던 중(활성)에 오른쪽으로 옮긴다
        x.click(f"{w1} [data-act=dock]")
        D = "#grevdetail"
        x.wait_for_selector(f"{D} [data-act=tab][data-tab=cond]", timeout=10000)
        assert x.get_attribute(D, "data-review") == r1
        x.click(f"{D} [data-act=tab][data-tab=cond]")
        x.fill(f"{D} [data-k=load]", "3200")
        x.evaluate("(d)=>{let e=document.querySelector(d+' [data-act=savecond]');for(let p=e;p;p=p.parentElement){if(p.scrollHeight>p.clientHeight+2)p.scrollTop=p.scrollHeight}scrollTo(0,document.documentElement.scrollHeight)}", D)   # 패널을 맨 아래까지 내린다
        with x.expect_response(lambda r: r.request.method == "POST" and '"review_conditions"' in (r.request.post_data or "")) as info:
            x.click(f"{D} [data-act=savecond]")
        assert info.value.status == 409
        x.wait_for_selector(f"{D} .grcconf", timeout=10000)
        x.wait_for_timeout(700)
        seen = x.evaluate("(d)=>[...document.querySelectorAll(d+' .grcconf .grct,'+d+' .grcconf button')].map(e=>{const r=e.getBoundingClientRect(),t=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return [e.dataset.act||'title',r.top>=0&&r.bottom<=innerHeight,!!t&&(t===e||e.contains(t))]})", D)
        assert seen == [["title", True, True], ["ccmine", True, True], ["ccserver", True, True]], seen   # 제목과 두 버튼이 화면 안, 가려지지 않음
        x.focus(f"{D} [data-k=load]")
        hops = 0
        while x.evaluate("document.activeElement.dataset.act") != "ccserver" and hops < 40:            # Tab으로 닿는다
            x.keyboard.press("Shift+Tab"); hops += 1
        assert x.evaluate("document.activeElement.dataset.act") == "ccserver", hops
        posts.clear()
        x.keyboard.press("Enter")                                                                   # Enter: 같은 개정이면 서버 값 적용
        x.wait_for_function("(d)=>!document.querySelector(d+' .grcconf')", arg=D, timeout=15000)
        assert x.input_value(f"{D} [data-k=load]") == "3100"
        assert "review_conditions" not in posts and "review_calc" not in posts, posts
        assert not errs, errs
    finally:
        ctx2.close()


@pytest.mark.parametrize("mode", ["floating", "docked"])
def test_enter_on_use_server_value_keeps_keyboard_focus_in_the_same_review(gw, br, plate_file, mode):
    """키보드로 '서버 값 사용'에 닿아 Enter: 최신값을 보여 주는 단계(카드가 남음)와 적용 단계(카드가 닫힘)에서 포커스가 BODY나 다른 검토로 빠지지 않는다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        if mode == "docked":
            x.set_viewport_size({"width": 1280, "height": 720})
        assert _save(y, w1, 3100) == 200
        assert _save(x, w1, 3200) == 409
        x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
        host = w1
        if mode == "docked":
            x.click(f"{w1} [data-act=dock]")
            x.wait_for_selector("#grevdetail .grcconf", timeout=10000)
            x.wait_for_timeout(500)
            host = "#grevdetail"
        assert _save(y, w1, 3300) == 200                                                             # 그 사이 서버가 다시 바뀐다
        where = "(h)=>{const a=document.activeElement,r=document.querySelector(h);return [a.tagName,(a.dataset&&(a.dataset.act||a.dataset.k))||'',!!r&&r.contains(a)]}"
        x.focus(f"{host} [data-act=ccmine]")
        x.keyboard.press("Tab")
        assert x.evaluate(where, host) == ["BUTTON", "ccserver", True]
        posts.clear()
        x.keyboard.press("Enter")                                                                   # 1) 최신값 표시: 카드가 남는다
        x.wait_for_function("(s)=>{const c=document.querySelector(s+' .grcconf');return c&&c.textContent.includes('3300')}", arg=host, timeout=15000)
        x.wait_for_function("(r)=>!window.__gen.RV.busy[r]", arg=r1, timeout=10000)
        assert x.evaluate(where, host) == ["BUTTON", "ccserver", True]                               # 같은 버튼에서 이어간다
        x.keyboard.press("Shift+Tab")
        assert x.evaluate(where, host) == ["BUTTON", "ccmine", True]                                 # 앞 버튼으로도 간다
        x.keyboard.press("Tab")
        x.keyboard.press("Enter")                                                                   # 2) 적용: 카드가 닫힌다
        x.wait_for_function("(s)=>!document.querySelector(s+' .grcconf')", arg=host, timeout=15000)
        x.wait_for_function("(r)=>!window.__gen.RV.busy[r]", arg=r1, timeout=10000)
        assert x.evaluate(where, host) == ["INPUT", "load", True]                                    # 그 검토의 하중 입력칸
        assert x.input_value(f"{host} [data-k=load]") == "3300"
        x.keyboard.press("Tab")
        assert x.evaluate(where, host)[2] is True                                                    # 다음 Tab도 같은 검토 안
        assert "review_conditions" not in posts and "review_calc" not in posts and not errs, (posts, errs)
    finally:
        ctx2.close()


def test_mobile_390_review_tab_409_card_is_reachable_and_survives_switching_reviews(gw, br, plate_file):
    """390x844(자동 브라우저의 화면 폭 흉내): 검토 탭에서 검토 A를 골라 저장이 409로 거절된다. 제목·세 값·두 버튼에 닿고, 검토 B로 갔다 와도 카드와 입력이 남는다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        assert _save(y, w1, 3100) == 200
        x.set_viewport_size({"width": 390, "height": 844})
        x.wait_for_timeout(500)
        x.evaluate("()=>{const b=document.querySelector('#gseg button[data-aux=rev]');if(b&&b.getAttribute('aria-pressed')!=='true')b.click()}")   # 모바일: 검토 탭
        chip = lambda r: f".grchip[data-review='{r}']"
        x.wait_for_selector(chip(r1), timeout=20000)
        x.click(chip(r1))
        D = "#grevdetail"
        x.wait_for_selector(f"{D} [data-act=tab][data-tab=cond]", timeout=10000)
        assert x.get_attribute(D, "data-review") == r1 and x.is_visible(chip(r2))                    # A를 열었고 B로 바꿀 칩도 보인다
        x.click(f"{D} [data-act=tab][data-tab=cond]")
        x.fill(f"{D} [data-k=load]", "3200")
        posts.clear()
        with x.expect_response(lambda r: r.request.method == "POST" and '"review_conditions"' in (r.request.post_data or "")) as info:
            x.click(f"{D} [data-act=savecond]")
        assert info.value.status == 409
        x.wait_for_selector(f"{D} .grcconf", timeout=10000)
        x.wait_for_timeout(700)
        seen = x.evaluate("(d)=>[...document.querySelectorAll(d+' .grcconf .grct,'+d+' .grcconf .grcrow,'+d+' .grcconf button')].map(e=>{const r=e.getBoundingClientRect();return [e.dataset.act||e.className,r.left>=0&&r.right<=innerWidth,r.height>0]})", D)
        assert len(seen) == 6 and all(v[1] and v[2] for v in seen), seen                               # 제목·세 줄·두 버튼이 화면 폭 안
        for act in ("ccmine", "ccserver"):
            ok = x.evaluate("(s)=>{const e=document.querySelector(s);e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect(),t=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return [r.height>=44,!!t&&(t===e||e.contains(t))]}", f"{D} [data-act={act}]")
            assert ok == [True, True], (act, ok)                                                      # 44px 이상, 가려지지 않음
        t = _card(x, D)
        assert "저장하지 못한 값: 강재 · 하중 3200 N" in t and "서버 최신 값" in t and "하중 3100 N" in t, t
        assert _since_save(posts) == {"review_conditions": 1}, posts
        x.click(chip(r2))                                                                            # B로 전환
        x.wait_for_function("(a)=>document.getElementById('grevdetail').dataset.review===a", arg=r2, timeout=10000)
        assert x.locator(f"{D} .grcconf").count() == 0
        x.click(chip(r1))                                                                            # 다시 A
        x.wait_for_selector(f"{D} .grcconf", timeout=10000)
        assert x.input_value(f"{D} [data-k=load]") == "3200"
        x.locator(f"{D} [data-act=ccserver]").scroll_into_view_if_needed()
        x.click(f"{D} [data-act=ccserver]")                                                          # 같은 개정: 서버 값 적용
        x.wait_for_function("(d)=>!document.querySelector(d+' .grcconf')", arg=D, timeout=15000)
        assert x.input_value(f"{D} [data-k=load]") == "3100"
        assert posts.count("review_conditions") == 1 and "review_calc" not in posts and not errs, (posts, errs)
    finally:
        ctx2.close()


_WHERE = "(h)=>{const a=document.activeElement,r=document.querySelector(h);return [a.tagName,(a.dataset&&(a.dataset.act||a.dataset.k))||a.id||'',!!r&&r.contains(a)]}"


def test_keyboard_save_keeps_focus_in_the_review_after_success_and_after_a_409(gw, br, plate_file):
    """저장 버튼에서 Enter: 성공하면 같은 저장 버튼, 거절되면 그 검토의 충돌 카드 첫 버튼에서 이어간다(예전에는 다시 그리며 BODY로 빠졌다)."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        n0 = x.evaluate("window.__gen.W.T.reviews.length")
        assert _save(y, w1, 3100) == 200
        _tab(x, w1, "cond")
        x.fill(f"{w1} [data-k=load]", "3200")
        x.focus(f"{w1} [data-act=savecond]")
        posts.clear()
        x.keyboard.press("Enter")
        x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
        x.wait_for_function("(r)=>!window.__gen.RV.busy[r]", arg=r1, timeout=10000)
        assert x.evaluate(_WHERE, w1) == ["BUTTON", "ccmine", True]
        x.keyboard.press("Tab")
        assert x.evaluate(_WHERE, w1) == ["BUTTON", "ccserver", True]
        x.keyboard.press("Enter")                                                                   # 서버 값(같은 개정) 적용: 카드가 닫힌다
        x.wait_for_function("(s)=>!document.querySelector(s+' .grcconf')", arg=w1, timeout=15000)
        x.wait_for_function("(r)=>!window.__gen.RV.busy[r]", arg=r1, timeout=10000)
        assert x.evaluate(_WHERE, w1) == ["INPUT", "load", True] and x.input_value(f"{w1} [data-k=load]") == "3100"
        x.fill(f"{w1} [data-k=load]", "3150")
        x.focus(f"{w1} [data-act=savecond]")
        with x.expect_response(lambda r: r.request.method == "POST" and '"review_conditions"' in (r.request.post_data or "")) as info:
            x.keyboard.press("Enter")
        assert info.value.status == 200
        x.wait_for_function("(r)=>!window.__gen.RV.busy[r]", arg=r1, timeout=10000)
        assert x.evaluate(_WHERE, w1) == ["BUTTON", "savecond", True]
        assert x.evaluate("window.__gen.W.T.reviews.length") == n0                                   # 검토가 새로 생기거나 갈라지지 않았다
        assert not [a for a in posts if a in ("review_new", "review_branch", "review_calc", "calc")], posts
        assert not errs, errs
    finally:
        ctx2.close()


def test_from_the_load_input_shift_tab_reaches_use_server_value_inside_the_same_review(gw, br, plate_file):
    """충돌 카드는 입력칸 위에 있다. 하중 입력칸에서 Shift+Tab으로 같은 검토의 '서버 값 사용'에 닿고, 거기서 Enter 두 번(최신값 표시→적용)이 조회만 하며 검토 수를 바꾸지 않는다.
    앞으로 가는 Tab은 카드에 닿지 않고 창 밖(다른 검토·전역 버튼)으로 나가므로, Enter 직전에 어느 버튼인지 확인한다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        gets = []
        x.on("response", lambda r: gets.append(r.status) if r.request.method == "GET" and "/api/target?" in r.url else None)
        assert _save(y, w1, 3100) == 200
        assert _save(x, w1, 3200) == 409
        x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
        x.click(f"{w1} [data-k=load]")
        x.fill(f"{w1} [data-k=load]", "3260")
        assert _save(y, w1, 3300) == 200                                                             # 카드보다 서버가 앞선다
        n0 = x.evaluate("window.__gen.W.T.reviews.length")
        hops = []
        for _ in range(8):
            x.keyboard.press("Shift+Tab")
            hops.append(x.evaluate(_WHERE, w1))
            if hops[-1][1] == "ccserver":
                break
        assert hops[-1] == ["BUTTON", "ccserver", True] and all(h[2] for h in hops), hops           # 가는 동안 이 검토 밖으로 나가지 않는다
        posts.clear(); gets.clear()
        x.keyboard.press("Enter")                                                                   # 1) 최신값 표시
        x.wait_for_function("(s)=>{const c=document.querySelector(s+' .grcconf');return c&&c.textContent.includes('3300')}", arg=w1, timeout=15000)
        x.wait_for_function("(r)=>!window.__gen.RV.busy[r]", arg=r1, timeout=10000)
        assert x.evaluate(_WHERE, w1) == ["BUTTON", "ccserver", True] and x.input_value(f"{w1} [data-k=load]") == "3260"
        assert gets == [200] and posts == [], (gets, posts)
        gets.clear()
        x.keyboard.press("Enter")                                                                   # 2) 적용
        x.wait_for_function("(s)=>!document.querySelector(s+' .grcconf')", arg=w1, timeout=15000)
        x.wait_for_function("(r)=>!window.__gen.RV.busy[r]", arg=r1, timeout=10000)
        assert x.evaluate(_WHERE, w1) == ["INPUT", "load", True] and x.input_value(f"{w1} [data-k=load]") == "3300"
        x.wait_for_timeout(1200)
        assert gets == [200] and not [a for a in posts if a != "review_draft"] and posts.count("review_draft") <= 1, (gets, posts)   # 서버의 임시 저장본 비우기 1회까지만
        assert x.evaluate("window.__gen.W.T.reviews.length") == n0
        x.keyboard.press("Tab")
        assert x.evaluate(_WHERE, w1) == ["SELECT", "face", True]
        assert not errs, errs
    finally:
        ctx2.close()


def test_short_floating_window_shows_the_card_title_again_when_the_keyboard_returns_to_its_buttons(gw, br, plate_file):
    """1280×720의 떠 있는 창은 카드와 입력칸이 한 화면에 다 들어가지 않는다(CI에서 본 카드 위쪽 잘림의 조건).
    409 직후에는 제목과 두 버튼이 보이고, 입력칸으로 가면 창 안이 그쪽으로 스크롤되며(사용자가 옮긴 위치), 키보드로 카드 버튼에 돌아오면 제목부터 다시 보인다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        x.set_viewport_size({"width": 1280, "height": 720})
        x.wait_for_timeout(300)
        geo = ("(s)=>{const w=document.querySelector(s),c=w.querySelector('.grcconf'),sr=w.querySelector('.grbody').getBoundingClientRect(),"
               "v=e=>{const r=e.getBoundingClientRect();return r.top>=sr.top-1&&r.bottom<=Math.min(sr.bottom,innerHeight)+1};"
               "return {title:v(c.querySelector('.grct')),rows:[...c.querySelectorAll('.grcrow')].every(v),btns:[...c.querySelectorAll('.grcbtn button')].every(v)}}")
        assert _save(y, w1, 3100) == 200
        assert _save(x, w1, 3200) == 409
        x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
        x.wait_for_timeout(500)
        assert x.evaluate(geo, w1) == {"title": True, "rows": True, "btns": True}                    # 409 직후
        x.click(f"{w1} [data-k=load]")
        x.fill(f"{w1} [data-k=load]", "3250")
        x.wait_for_timeout(300)
        moved = x.evaluate(geo, w1)
        assert not moved["title"], moved                                                             # 이 크기에서는 입력칸으로 가면 카드 위쪽이 창 밖으로 올라간다
        posts.clear()
        for _ in range(8):
            x.keyboard.press("Shift+Tab")
            if x.evaluate(_WHERE, w1)[1] == "ccserver":
                break
        x.wait_for_timeout(300)
        assert x.evaluate(_WHERE, w1) == ["BUTTON", "ccserver", True]
        assert x.evaluate(geo, w1) == {"title": True, "rows": True, "btns": True}                    # 버튼에 돌아오면 제목·세 줄·두 버튼이 함께 보인다
        assert x.input_value(f"{w1} [data-k=load]") == "3250" and not [a for a in posts if a != "review_draft"], posts
        assert not errs, errs
    finally:
        ctx2.close()


def test_a_draft_already_on_its_way_is_not_resent_after_the_save_request(gw, br, plate_file):
    """느린 환경(CI b9604db browser에서 관측): 입력 0.7초 뒤 조건 초안이 먼저 나가고, 그 응답(초안 개정 불일치 409)이 저장 요청 뒤에 도착한다.
    예전에는 그 초안을 최신 개정으로 한 번 더 보내 저장 요청 뒤에 초안 쓰기가 1건 생겼다. 저장을 눌렀으면 다시 보내지 않는다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        assert _save(y, w1, 3100) == 200                                                             # 서버 조건과 초안 개정이 앞서간다
        y.wait_for_timeout(800)
        held = []

        def hold(route):
            if '"review_draft"' in (route.request.post_data or "") and '"cond"' in route.request.post_data and not held:
                held.append(route)
            else:
                route.continue_()
        x.route("**/api/target*", hold)
        _tab(x, w1, "cond")
        posts.clear()
        x.fill(f"{w1} [data-k=load]", "3200")
        for _ in range(100):
            if held:
                break
            x.wait_for_timeout(50)
        assert held, posts                                                                           # 조건 초안이 먼저 나갔고 응답은 붙잡혀 있다
        x.click(f"{w1} [data-act=savecond]")
        x.wait_for_function("(n)=>true", arg=0)
        x.wait_for_timeout(300)
        held[0].continue_()
        x.wait_for_selector(f"{w1} .grcconf", timeout=10000)
        x.wait_for_timeout(1500)
        x.unroute("**/api/target*")
        assert posts.count("review_conditions") == 1 and _since_save(posts) == {"review_conditions": 1}, posts
        assert x.input_value(f"{w1} [data-k=load]") == "3200" and "3200" in x.inner_text(f"{w1} .grcconf")   # 입력은 카드와 입력칸에 그대로
        assert not errs, errs
    finally:
        ctx2.close()

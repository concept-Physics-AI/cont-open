"""저장된 조건보다 오래된 미저장 조건 초안(v2.9d): 다시 열면 저장된 조건이 기본이고, 초안은 따로 보여 준다.
보기·불러오기·버리기는 사용자가 고를 때만 일어나고, 불러오기만으로는 조건 저장·초안 전송·계산이 없다. 쓰기는 목적별로 따로 센다."""
from __future__ import annotations

import json

import pytest

from test_physics_review_condition_conflict import _pair, _save, _srv, _tab
from test_physics_review_flow import br, gw, plate_file  # noqa: F401

pytestmark = pytest.mark.browser

READY = "window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===2"


class Writes:
    """이 페이지가 보낸 쓰기를 목적별로 센다: 조건 저장 / 비어 있지 않은 조건 초안 / 조건 초안 비우기 / 질문 초안 / 배치 / 계산. 읽기(GET)는 따로 센다."""

    def __init__(self, pg):
        self.log, self.gets, self.url = [], 0, None
        pg.on("request", self._on)

    def _on(self, r):
        if "/api/target" not in r.url:
            return
        if r.method == "GET":
            self.gets += 1
            return
        if r.method != "POST" or not r.post_data:
            return
        self.url = r.url
        b = json.loads(r.post_data)
        a = b.get("action")
        if a == "review_draft":
            a = "draft:" + b.get("kind", "") + ("" if b.get("value") else ":clear")
        self.log.append(a)

    def count(self):
        return {a: self.log.count(a) for a in sorted(set(self.log))}

    def clear(self):
        self.log.clear()
        self.gets = 0


def _server(pg, rid):
    """서버에 지금 있는 값: (조건 초안 기록 전체 또는 None, 저장된 하중, 조건 개정, 이 검토의 실행 수, 질문 초안)."""
    return pg.evaluate("async(r)=>{const u=new URL(location.href),j=await (await fetch(u.pathname.replace(/physics.*/,'')+'physics-api/api/target?id='+window.__gen.W.T.target_id+'&project='+u.searchParams.get('project'))).json();"
                       "const v=(j.reviews||(j.target||{}).reviews||[]).find(q=>q.review_id===r),d=(v.drafts||{}).cond||null;return [d&&d.value?d:null,(v.conditions||{}).load_n,(v.conditions||{}).rev,v.run_count,((v.drafts||{}).chat||{}).value||null]}", rid)


def _y_draft(y, w1, load):
    _tab(y, w1, "cond")
    with y.expect_response(lambda r: r.request.method == "POST" and '"review_draft"' in (r.request.post_data or ""), timeout=15000):
        y.fill(f"{w1} [data-k=load]", str(load))
    y.wait_for_timeout(300)


def _reopen(x, w1):
    x.reload()
    x.wait_for_function(READY, timeout=30000)
    x.wait_for_selector(w1, timeout=20000)
    _tab(x, w1, "cond")
    x.wait_for_timeout(600)


def _parked(gw, br, plate_file, y_load=3050):
    """Y가 저장하지 않은 초안(y_load)을 서버에 남긴 뒤 X가 3400을 저장(200)한다. X를 다시 열어 둔다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    _y_draft(y, w1, y_load)
    assert _save(x, w1, 3400) == 200
    x.wait_for_function("(r)=>window.__gen.W.T.reviews.find(q=>q.review_id===r).conditions.load_n===3400", arg=r1, timeout=10000)
    x.wait_for_timeout(1200)
    return x, y, ctx2, r1, r2, w1, errs


def _rows(pg, w1):
    return pg.evaluate("(s)=>[...document.querySelectorAll(s+' .grodraft .grorow')].map(e=>[e.dataset.f,e.dataset.diff,e.children[1].textContent])", w1)


def test_after_an_explicit_save_reopen_shows_the_saved_condition_and_the_other_draft_apart(gw, br, plate_file):
    """X 3400 저장 성공, Y의 3050 초안 존재: 저장 직후와 다시 연 뒤 모두 입력칸은 3400, 초안 3050은 서버에 그대로이고 따로 표시된다. 다시 열기와 초안 보기는 쓰기 0."""
    x, y, ctx2, r1, r2, w1, errs = _parked(gw, br, plate_file)
    try:
        now = x.inner_text(w1)
        assert "조건을 저장했습니다" in now and "저장하지 못했습니다" not in now and "지우지 못했습니다" not in now      # 저장 성공으로 보인다(초안 정리의 충돌을 저장 실패로 말하지 않는다)
        assert x.locator(f"{w1} .grdconf").count() == 0 and x.locator(f"{w1} .grcconf").count() == 0
        assert x.locator(f"{w1} .grodraft").count() == 1 and x.input_value(f"{w1} [data-k=load]") == "3400"
        d0, saved, crev, runs, _ = _server(x, r1)
        assert saved == 3400 and d0["value"]["load"] == "3050" and d0["cond_rev"] < crev               # 초안은 이전 조건 개정에서 쓴 것으로 기록돼 있다
        assert d0["base_params"]["load_n"] in (3000, "3000")
        wr = Writes(x)
        _reopen(x, w1)
        assert x.input_value(f"{w1} [data-k=load]") == "3400"                                          # 기본 편집값은 저장된 조건
        card = x.inner_text(f"{w1} .grodraft")
        assert "이전 개정의 미저장 초안이 있습니다" in card and "다른 탭" not in card                    # 어느 탭의 것인지는 알 수 없어 말하지 않는다
        assert x.locator(f"{w1} .grdirty").count() == 0                                                 # 입력칸은 저장 조건 그대로라 '저장하지 않은 변경'이 아니다
        x.click(f"{w1} [data-act=odview]")
        rows = _rows(x, w1)
        assert ["load", "1", "저장 조건 3400 / 초안 3050"] in rows and [r[1] for r in rows if r[0] != "load"] == ["0", "0"], rows
        card = x.inner_text(f"{w1} .grodraft")
        assert "하중 (N)" in card and f"조건 개정 {d0['cond_rev']}" in card and f"개정 {crev}" in card and "초안이 바꾼 칸만" in card
        x.wait_for_timeout(1500)
        assert wr.count() == {} and wr.gets >= 1, wr.log                                               # 다시 열기와 초안 보기: 조건·초안·배치·계산 쓰기 0
        d1, saved1, crev1, runs1, _ = _server(x, r1)
        assert (d1["rev"], d1["value"], saved1, crev1, runs1) == (d0["rev"], d0["value"], 3400, crev, runs) and not errs, errs
        print("OD-REOPEN", {"saved": saved1, "cond_rev": crev1, "draft": [d1["value"]["load"], d1["rev"], d1["cond_rev"]], "input": "3400", "writes": wr.count(), "gets": wr.gets})
    finally:
        ctx2.close()


def test_loading_the_draft_writes_nothing_and_only_an_explicit_save_changes_the_saved_condition(gw, br, plate_file):
    x, y, ctx2, r1, r2, w1, errs = _parked(gw, br, plate_file)
    try:
        _reopen(x, w1)
        d0, _, crev, runs, _ = _server(x, r1)
        wr = Writes(x)
        x.click(f"{w1} [data-act=odview]")
        x.click(f"{w1} [data-act=odload]")
        x.wait_for_function("(s)=>!document.querySelector(s+' .grodraft')", arg=w1, timeout=10000)
        x.wait_for_timeout(1500)
        assert x.input_value(f"{w1} [data-k=load]") == "3050" and x.locator(f"{w1} .grdirty").count() == 1   # 입력칸 3050, '저장하지 않은 변경'
        assert "아직 저장하지 않았습니다" in x.inner_text(w1)
        d1, saved, crev1, runs1, _ = _server(x, r1)
        assert wr.count() == {} and (saved, crev1, runs1, d1["rev"]) == (3400, crev, runs, d0["rev"]), (wr.log, saved)   # 불러오기만으로 조건 저장·초안 전송·계산 0
        loaded = {"input": "3050", "saved": saved, "writes": wr.count()}
        with x.expect_response(lambda r: r.request.method == "POST" and '"review_conditions"' in (r.request.post_data or "")) as info:
            x.click(f"{w1} [data-act=savecond]")
        assert info.value.status == 200
        x.wait_for_function("(r)=>window.__gen.W.T.reviews.find(q=>q.review_id===r).conditions.load_n===3050", arg=r1, timeout=10000)
        x.wait_for_timeout(1200)
        d2, saved2, crev2, runs2, _ = _server(x, r1)
        assert wr.count() == {"draft:cond:clear": 1, "review_conditions": 1} and (d2, saved2, runs2) == (None, 3050, runs) and crev2 > crev and not errs, (wr.log, d2, errs)
        print("OD-LOAD", {"after_load": loaded, "after_save": {"saved": saved2, "draft": d2, "writes": wr.count(), "runs": [runs, runs2]}})
    finally:
        ctx2.close()


def test_if_the_draft_changes_while_i_look_at_it_loading_shows_the_newest_and_asks_again(gw, br, plate_file):
    x, y, ctx2, r1, r2, w1, errs = _parked(gw, br, plate_file)
    try:
        _reopen(x, w1)
        x.click(f"{w1} [data-act=odview]")
        assert ["load", "1", "저장 조건 3400 / 초안 3050"] in _rows(x, w1)
        _y_draft(y, w1, 3150)                                                                          # 그사이 Y가 초안을 3150으로 고쳤다
        wr = Writes(x)
        x.click(f"{w1} [data-act=odload]")
        x.wait_for_function("(s)=>/그사이/.test((document.querySelector(s+' .grodraft')||{}).textContent||'')", arg=w1, timeout=10000)
        assert x.input_value(f"{w1} [data-k=load]") == "3400" and ["load", "1", "저장 조건 3400 / 초안 3150"] in _rows(x, w1)   # 불러오지 않았고 최신 초안을 보여 준다
        assert wr.count() == {}
        x.click(f"{w1} [data-act=odload]")
        x.wait_for_function("(s)=>!document.querySelector(s+' .grodraft')", arg=w1, timeout=10000)
        d, saved, *_ = _server(x, r1)
        assert x.input_value(f"{w1} [data-k=load]") == "3150" and wr.count() == {} and saved == 3400 and d["value"]["load"] == "3150" and not errs, (wr.log, errs)
    finally:
        ctx2.close()


def test_discard_asks_first_cancel_writes_nothing_and_a_newer_draft_is_never_deleted(gw, br, plate_file):
    x, y, ctx2, r1, r2, w1, errs = _parked(gw, br, plate_file)
    try:
        _reopen(x, w1)
        other_chat = _server(x, r2)[4]
        wr = Writes(x)
        x.click(f"{w1} [data-act=odview]")
        x.click(f"{w1} [data-act=oddrop]")
        ask = x.inner_text(f"{w1} .grodraft")
        assert "서버에서 지웁니다" in ask and "다른 창과 기기에서도" in ask and "저장된 조건" in ask      # 대상과 범위를 알린다
        x.click(f"{w1} [data-act=odcancel]")
        x.wait_for_timeout(800)
        assert wr.count() == {} and _server(x, r1)[0]["value"]["load"] == "3050"                       # 취소: 쓰기 0
        _y_draft(y, w1, 3150)                                                                          # Y가 3150으로 고친 뒤, X는 예전 3050을 버리려 한다
        x.click(f"{w1} [data-act=oddrop]")
        with x.expect_response(lambda r: r.request.method == "POST" and '"review_draft"' in (r.request.post_data or "")) as info:
            x.click(f"{w1} [data-act=oddropok]")
        assert info.value.status == 409
        x.wait_for_function("(s)=>/그사이 초안이 바뀌어 지우지 않았습니다/.test((document.querySelector(s+' .grodraft')||{}).textContent||'')", arg=w1, timeout=10000)
        d, saved, *_ = _server(x, r1)
        assert d["value"]["load"] == "3150" and saved == 3400 and ["load", "1", "저장 조건 3400 / 초안 3150"] in _rows(x, w1)   # 3150은 남는다
        assert wr.count() == {"draft:cond:clear": 1}                                                    # 거절된 정리 1건, 다시 보내지 않는다
        x.click(f"{w1} [data-act=oddrop]")
        with x.expect_response(lambda r: r.request.method == "POST" and '"review_draft"' in (r.request.post_data or "")) as info:
            x.click(f"{w1} [data-act=oddropok]")
        assert info.value.status == 200
        x.wait_for_function("(s)=>!document.querySelector(s+' .grodraft')", arg=w1, timeout=10000)
        x.wait_for_timeout(800)
        d, saved, _, _, chat1 = _server(x, r1)
        assert d is None and saved == 3400 and x.input_value(f"{w1} [data-k=load]") == "3400" and wr.count() == {"draft:cond:clear": 2}
        assert _server(x, r2)[4] == other_chat and other_chat and not errs, errs                        # 다른 검토의 질문 초안은 그대로
        print("OD-DROP", {"writes": wr.count(), "saved": saved, "draft": d})
    finally:
        ctx2.close()


def test_my_own_edit_is_not_overwritten_or_stored_over_the_other_draft_without_asking(gw, br, plate_file):
    """따로 보이는 초안이 있을 때 X가 새로 입력: 서버의 다른 초안 위에 임시 저장하지 않고, 불러오려 하면 덮기 전에 묻는다. 버리면 내 입력이 다시 임시 저장된다."""
    x, y, ctx2, r1, r2, w1, errs = _parked(gw, br, plate_file)
    try:
        _reopen(x, w1)
        wr = Writes(x)
        x.fill(f"{w1} [data-k=load]", "3600")
        x.wait_for_timeout(1500)
        assert wr.count() == {} and _server(x, r1)[0]["value"]["load"] == "3050"                       # 다른 초안을 덮지 않았다
        assert "이 화면에만 있습니다" in x.inner_text(w1) and x.locator(f"{w1} .grdconf").count() == 0
        x.click(f"{w1} [data-act=odview]")
        x.click(f"{w1} [data-act=odload]")
        assert "덮습니다" in x.inner_text(f"{w1} .grodraft") and x.input_value(f"{w1} [data-k=load]") == "3600"
        x.click(f"{w1} [data-act=odcancel]")
        assert x.input_value(f"{w1} [data-k=load]") == "3600" and wr.count() == {}                     # 취소: 내 입력 그대로, 쓰기 0
        x.click(f"{w1} [data-act=oddrop]")
        with x.expect_response(lambda r: r.request.method == "POST" and '"review_draft"' in (r.request.post_data or "") and '"3600"' in (r.request.post_data or ""), timeout=15000):
            x.click(f"{w1} [data-act=oddropok]")
        x.wait_for_timeout(500)
        d, saved, crev, *_ = _server(x, r1)
        assert d["value"]["load"] == "3600" and d["cond_rev"] == crev and saved == 3400 and wr.count() == {"draft:cond": 1, "draft:cond:clear": 1} and not errs, (wr.log, d, errs)
    finally:
        ctx2.close()


def test_a_draft_that_differs_only_in_how_the_number_is_written_offers_nothing_to_load(gw, br, plate_file):
    x, y, ctx2, r1, r2, w1, errs = _parked(gw, br, plate_file, y_load="3400.0")
    try:
        _reopen(x, w1)
        assert x.input_value(f"{w1} [data-k=load]") == "3400"
        x.click(f"{w1} [data-act=odview]")
        card = x.inner_text(f"{w1} .grodraft")
        assert "저장된 조건과 같습니다" in card and x.locator(f"{w1} [data-act=odload]").count() == 0 and x.locator(f"{w1} [data-act=oddrop]").count() == 1, card
        assert [r[1] for r in _rows(x, w1)] == ["0", "0", "0"] and not errs                              # 3400과 3400.0은 같은 값
    finally:
        ctx2.close()


def test_a_draft_stored_before_this_change_is_shown_without_claiming_a_revision(gw, br, plate_file):
    """개정 기록(cond_rev·base_params)이 없는 예전 형식의 초안: 읽히고, 지우거나 자동으로 덮지 않으며, '이전 개정'이라고 말하지 않는다. 불러오면 저장 조건과 다른 칸을 가져온다."""
    x, y, ctx2, r1, r2, w1, errs = _parked(gw, br, plate_file)
    try:
        def old(route):
            resp = route.fetch()
            j = resp.json()
            for v in (j.get("reviews") or (j.get("target") or {}).get("reviews") or []):
                d = (v.get("drafts") or {}).get("cond")
                if d:
                    d.pop("cond_rev", None)
                    d.pop("base_params", None)
            route.fulfill(response=resp, json=j)
        x.route(lambda u: "/api/target" in u, lambda route: old(route) if route.request.method == "GET" else route.continue_())
        _reopen(x, w1)
        wr = Writes(x)
        card = x.inner_text(f"{w1} .grodraft")
        assert card.startswith("미저장 초안이 있습니다") and "이전 개정" not in card and x.input_value(f"{w1} [data-k=load]") == "3400"
        x.click(f"{w1} [data-act=odview]")
        assert "기록이 없어" in x.inner_text(f"{w1} .grodraft")
        x.click(f"{w1} [data-act=odload]")
        x.wait_for_function("(s)=>!document.querySelector(s+' .grodraft')", arg=w1, timeout=10000)
        assert x.input_value(f"{w1} [data-k=load]") == "3050" and wr.count() == {} and _server(x, r1)[0]["value"]["load"] == "3050" and not errs, (wr.log, errs)
    finally:
        ctx2.close()


def test_a_client_that_sends_no_base_revision_still_stores_a_readable_draft(gw, br, plate_file):
    """예전 화면(기준 조건 개정을 보내지 않음)의 초안 저장도 그대로 받고, 서버가 그때의 저장 조건 개정을 적는다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    try:
        wr = Writes(x)
        _tab(x, w1, "cond")
        with x.expect_response(lambda r: r.request.method == "POST" and '"review_draft"' in (r.request.post_data or ""), timeout=15000) as info:
            x.fill(f"{w1} [data-k=load]", "3300")
        sent = json.loads(info.value.request.post_data)
        d, saved, crev, *_ = _server(x, r1)
        assert sent["base_cond_rev"] == crev and d["cond_rev"] == crev and d["base_params"]["load_n"] in (3000, "3000")
        st = x.evaluate("async([u,b])=>{const r=await fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});return [r.status,await r.json()]}",
                        [wr.url, {**{k: v for k, v in sent.items() if k != "base_cond_rev"}, "value": {**sent["value"], "load": "3350"}, "base_draft_rev": d["rev"]}])
        assert st[0] == 200 and st[1]["draft"]["cond_rev"] == crev and st[1]["draft"]["value"]["load"] == "3350", st
    finally:
        ctx2.close()


def test_mobile_390_the_other_draft_card_sits_in_the_same_review_and_works_by_keyboard(gw, br, plate_file):
    x, y, ctx2, r1, r2, w1, errs = _parked(gw, br, plate_file)
    try:
        x.set_viewport_size({"width": 390, "height": 844})
        x.reload()
        x.wait_for_function(READY, timeout=30000)
        x.wait_for_timeout(500)
        x.evaluate("()=>{const b=document.querySelector('#gseg button[data-aux=rev]');if(b&&b.getAttribute('aria-pressed')!=='true')b.click()}")
        x.wait_for_selector(f".grchip[data-review='{r1}']", timeout=20000)
        x.click(f".grchip[data-review='{r1}']")
        D = "#grevdetail"
        x.wait_for_selector(f"{D} [data-act=tab][data-tab=cond]", timeout=10000)
        x.click(f"{D} [data-act=tab][data-tab=cond]")
        x.wait_for_selector(f"{D} .grodraft", timeout=10000)
        wr = Writes(x)
        where = "()=>{const a=document.activeElement;return [a.dataset.act||a.dataset.k||a.tagName,!!a.closest('#grevdetail'),!!a.closest('.grodraft')]}"
        x.focus(f"{D} [data-act=odview]")
        x.keyboard.press("Enter")
        x.wait_for_selector(f"{D} [data-act=odload]", timeout=10000)
        assert x.evaluate(where)[1:] == [True, True]                                                    # 다시 그려져도 같은 검토의 카드 안
        fit = x.evaluate("(d)=>{const c=document.querySelector(d+' .grodraft').getBoundingClientRect();return [c.left>=0,c.right<=innerWidth+1,document.documentElement.scrollWidth<=innerWidth+1]}", D)
        assert fit == [True, True, True], fit                                                           # 가로로 넘치지 않는다
        assert x.get_attribute(D, "data-review") == r1 and "저장 조건 3400 / 초안 3050" in x.inner_text(f"{D} .grodraft")
        seen = []
        x.focus(f"{D} [data-act=odload]")
        for _ in range(3):
            seen.append(x.evaluate(where)[0])
            x.keyboard.press("Tab")
        assert seen == ["odload", "oddrop", "odcancel"], seen                                           # 불러오기·버리기·닫기에 Tab으로 닿는다
        x.focus(f"{D} [data-act=oddrop]")
        x.keyboard.press("Enter")
        x.wait_for_selector(f"{D} [data-act=oddropok]", timeout=10000)
        assert x.evaluate(where)[1:] == [True, True]
        x.focus(f"{D} [data-act=odcancel]")
        x.keyboard.press("Enter")
        x.wait_for_selector(f"{D} [data-act=odload]", timeout=10000)
        assert x.evaluate(where)[1:] == [True, True] and wr.count() == {}
        x.focus(f"{D} [data-act=odload]")
        x.keyboard.press("Enter")
        x.wait_for_function("(d)=>!document.querySelector(d+' .grodraft')", arg=D, timeout=10000)
        assert x.input_value(f"{D} [data-k=load]") == "3050" and x.evaluate(where)[1] is True and wr.count() == {} and not errs, (x.evaluate(where), wr.log, errs)
    finally:
        ctx2.close()

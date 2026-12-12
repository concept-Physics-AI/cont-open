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


# ---------- v2.9h 보강: 필드 병합(H02), 최신 조회 실패·역전·조회 중 새 입력·이동(H07), 버리기 확인 중 초안 갱신(H03) ----------
M0, M1, F0, F1 = "steel", "aluminum", "edge.x1", "edge.y0"          # 합성 기준 M0=강재·F0=끝면 x1(_pair의 저장값), X가 저장하는 M1=알루미늄·F1=끝면 y0


def _form(pg, w1):
    return [pg.input_value(f"{w1} [data-k=load]"), pg.input_value(f"{w1} [data-k=mat]"), pg.input_value(f"{w1} [data-k=face]")]


def _saved(pg, rid):
    return pg.evaluate("async(r)=>{const u=new URL(location.href),j=await (await fetch(u.pathname.replace(/physics.*/,'')+'physics-api/api/target?id='+window.__gen.W.T.target_id+'&project='+u.searchParams.get('project'))).json();"
                       "const v=(j.reviews||(j.target||{}).reviews||[]).find(q=>q.review_id===r),p=(v.conditions||{}).params||{};return [String(p.load_n),p.material,p.load_face,(v.conditions||{}).rev,v.run_count,j.revision]}", rid)


def _parked_fields(gw, br, plate_file):
    """기준 3000/M0/F0. Y는 하중만 3050으로 바꾼 초안을 남기고, X는 3400/M1/F1을 명시 저장한 뒤 다시 연다."""
    x, y, ctx2, r1, r2, w1, w2, tid, posts, errs = _pair(gw, br, plate_file)
    _y_draft(y, w1, 3050)
    _tab(x, w1, "cond")
    x.select_option(f"{w1} [data-k=mat]", M1)
    x.select_option(f"{w1} [data-k=face]", F1)
    assert _save(x, w1, 3400) == 200
    x.wait_for_function("(r)=>window.__gen.W.T.reviews.find(q=>q.review_id===r).conditions.load_n===3400", arg=r1, timeout=10000)
    x.wait_for_timeout(1200)
    _reopen(x, w1)
    return x, y, ctx2, r1, r2, w1, w2, errs


def _strip(x, keys):
    """서버 응답에서 초안의 기록 항목을 빼 예전 데이터를 흉내 낸다(읽기 응답만)."""
    def old(route):
        resp = route.fetch()
        j = resp.json()
        for v in (j.get("reviews") or []):
            d = (v.get("drafts") or {}).get("cond")
            for k in keys:
                if d:
                    d.pop(k, None)
        route.fulfill(response=resp, json=j)
    x.route(lambda u: "/api/target" in u, lambda route: old(route) if route.request.method == "GET" else route.continue_())


@pytest.mark.parametrize("record", ["full", "no_base_params", "legacy"])
def test_h02_loading_takes_only_what_the_draft_changed_and_says_which_fields(gw, br, plate_file, record):
    """H02: Y 하중만 3050, X 3400/M1/F1 저장. full: 불러오면 3050/M1/F1(초안이 바꾼 하중만). 기준값이 없는 기록(no_base_params·legacy): 무엇을 가져오는지 밝히고 저장 조건과 다른 칸을 모두 가져온다.
    어느 경우에도 불러오기는 쓰기 0이고 서버 저장 조건은 3400/M1/F1 그대로다."""
    x, y, ctx2, r1, r2, w1, w2, errs = _parked_fields(gw, br, plate_file)
    try:
        if record != "full":
            _strip(x, ["base_params"] if record == "no_base_params" else ["base_params", "cond_rev"])
            _reopen(x, w1)
        s0 = _saved(x, r1)
        d0 = _server(x, r1)[0]
        assert s0[:3] == ["3400", M1, F1] and _form(x, w1) == ["3400", M1, F1] and d0["value"]["load"] == "3050" and d0["value"]["mat"] == M0 and d0["value"]["face"] == F0
        wr = Writes(x)
        x.click(f"{w1} [data-act=odview]")
        rows = x.evaluate("(s)=>[...document.querySelectorAll(s+' .grodraft .grorow')].map(e=>[e.dataset.f,e.dataset.diff,e.dataset.take,e.children[1].textContent])", w1)
        card = x.inner_text(f"{w1} .grodraft")
        assert [r[:2] for r in rows] == [["mat", "1"], ["load", "1"], ["face", "1"]] and "저장 조건 3400 / 초안 3050" in rows[1][3] and "알루미늄" in rows[0][3] and "강재" in rows[0][3], rows   # 세 칸 모두 두 값이 구분된다
        take = [r[0] for r in rows if r[2] == "1"]
        x.click(f"{w1} [data-act=odcancel]")
        assert _form(x, w1) == ["3400", M1, F1] and wr.count() == {}                                    # 보기·닫기: 그대로, 쓰기 0
        x.click(f"{w1} [data-act=odview]")
        x.click(f"{w1} [data-act=odload]")
        x.wait_for_function("(s)=>!document.querySelector(s+' .grodraft')", arg=w1, timeout=10000)
        x.wait_for_timeout(1500)
        if record == "full":
            assert take == ["load"] and "초안이 바꾼 칸만" in card and _form(x, w1) == ["3050", M1, F1], (take, card, _form(x, w1))
        else:
            assert take == ["mat", "load", "face"] and "기록이 없어" in card and "재료" in card and "하중 면" in card and _form(x, w1) == ["3050", M0, F0], (take, card, _form(x, w1))
            assert ("이전 개정" in card) == (record == "no_base_params")                                # 조건 개정 기록까지 없으면 어느 개정인지 말하지 않는다
        s1 = _saved(x, r1)
        assert s1 == s0 and wr.count() == {} and _server(x, r1)[0]["rev"] == d0["rev"] and x.locator(f"{w1} .grdirty").count() == 1 and not errs, (s1, wr.log, errs)
        print("H02", record, {"form[load,mat,face]": _form(x, w1), "saved[load,mat,face,cond_rev,runs,target_rev]": s1, "draft[load,rev,cond_rev]": [d0["value"]["load"], d0["rev"], d0.get("cond_rev")], "take": take, "writes": wr.count(), "gets": wr.gets})
        if record == "full":
            with x.expect_response(lambda r: r.request.method == "POST" and '"review_conditions"' in (r.request.post_data or "")) as info:
                x.click(f"{w1} [data-act=savecond]")
            assert info.value.status == 200
            x.wait_for_timeout(1200)
            s2 = _saved(x, r1)
            assert s2[:3] == ["3050", M1, F1] and s2[4] == s0[4] and wr.count() == {"draft:cond:clear": 1, "review_conditions": 1}, (s2, wr.log)   # 명시 저장 1, 정리 1, 계산 0
    finally:
        ctx2.close()


class Gets:
    """이 페이지의 대상 조회(GET)를 붙잡아 순서를 정한다."""

    def __init__(self, pg):
        self.pg, self.on, self.held = pg, False, []
        pg.route(lambda u: "/api/target" in u, self._h)

    def _h(self, route):
        if route.request.method == "GET" and self.on:
            self.held.append(route)
        else:
            route.continue_()

    def wait(self, n):
        for _ in range(200):
            if len(self.held) >= n:
                return
            self.pg.wait_for_timeout(50)
        raise AssertionError(f"조회 {n}건을 붙잡지 못함: {len(self.held)}")


def _viewing(gw, br, plate_file):
    x, y, ctx2, r1, r2, w1, errs = _parked(gw, br, plate_file)
    _reopen(x, w1)
    x.click(f"{w1} [data-act=odview]")
    return x, y, ctx2, r1, r2, w1, errs


def test_h07_if_the_latest_read_fails_nothing_is_loaded_and_the_user_is_told(gw, br, plate_file):
    x, y, ctx2, r1, r2, w1, errs = _viewing(gw, br, plate_file)
    try:
        wr = Writes(x)
        g = Gets(x)
        g.on = True
        x.click(f"{w1} [data-act=odload]")
        g.wait(1)
        g.on = False
        g.held[0].abort()
        x.wait_for_timeout(1500)
        text = x.inner_text(f"{w1} .grodraft") if x.locator(f"{w1} .grodraft").count() else ""
        print("H07-fail", {"input": x.input_value(f"{w1} [data-k=load]"), "card": text[-90:], "writes": wr.count()})
        assert x.input_value(f"{w1} [data-k=load]") == "3400" and wr.count() == {} and _server(x, r1)[0]["value"]["load"] == "3050"   # 적용 0, 초안 보존, 쓰기 0
        assert "확인하지 못해 불러오지 않았습니다" in text, text                                         # 다시 확인하라고 알린다
    finally:
        ctx2.close()


def test_h07_a_read_overtaken_by_another_read_does_not_count_as_the_latest(gw, br, plate_file):
    """불러오기의 조회(1)가 다른 조회(2)에 밀려 화면에 반영되지 않은 채 끝난다. 그사이 Y는 초안을 3150으로 고쳤다. 최신이 확인되기 전에는 3050을 적용하지 않는다."""
    x, y, ctx2, r1, r2, w1, errs = _viewing(gw, br, plate_file)
    try:
        _y_draft(y, w1, 3150)
        wr = Writes(x)
        g = Gets(x)
        g.on = True
        x.click(f"{w1} [data-act=odload]")
        g.wait(1)
        x.evaluate("()=>{window.__gen.reload()}")
        g.wait(2)
        g.on = False
        g.held[0].continue_()                                                                          # 조회 1의 응답만 먼저 온다(이미 조회 2에 밀렸다)
        x.wait_for_timeout(1200)
        early = x.input_value(f"{w1} [data-k=load]")
        g.held[1].continue_()
        x.wait_for_timeout(2000)
        print("H07-overtaken", {"input_before_read2": early, "input_after": x.input_value(f"{w1} [data-k=load]"), "writes": wr.count(), "card": x.locator(f"{w1} .grodraft").count()})
        assert early == "3400", early                                                                  # 확인되지 않은 적용 0
        assert x.input_value(f"{w1} [data-k=load]") == "3400" and "초안 3150" in x.inner_text(f"{w1} .grodraft") and wr.count() == {} and not errs   # 최신 초안을 보여 주고 다시 고르게 한다
    finally:
        ctx2.close()


def test_h07_what_i_type_while_the_read_is_on_its_way_is_not_overwritten(gw, br, plate_file):
    x, y, ctx2, r1, r2, w1, errs = _viewing(gw, br, plate_file)
    try:
        wr = Writes(x)
        g = Gets(x)
        g.on = True
        x.click(f"{w1} [data-act=odload]")
        g.wait(1)
        x.fill(f"{w1} [data-k=load]", "3700")                                                          # 조회를 기다리는 동안 X가 새로 입력
        g.on = False
        g.held[0].continue_()
        x.wait_for_timeout(2000)
        print("H07-typed", {"input": x.input_value(f"{w1} [data-k=load]"), "writes": wr.count(), "card": x.locator(f"{w1} .grodraft").count()})
        assert x.input_value(f"{w1} [data-k=load]") == "3700"                                           # 새 입력을 덮지 않는다
        assert x.locator(f"{w1} .grodraft").count() == 1 and _server(x, r1)[0]["value"]["load"] == "3050" and wr.count() == {} and not errs, wr.log
    finally:
        ctx2.close()


def test_h07_a_late_read_after_i_moved_to_another_review_changes_nothing_there_or_here(gw, br, plate_file):
    """390: 검토 A에서 불러오기를 누른 뒤 응답이 오기 전에 검토 B로 옮긴다. 늦은 응답은 A의 입력을 조용히 바꾸지 않는다."""
    x, y, ctx2, r1, r2, w1, errs = _parked(gw, br, plate_file)
    try:
        x.set_viewport_size({"width": 390, "height": 844})
        x.reload()
        x.wait_for_function(READY, timeout=30000)
        x.wait_for_timeout(500)
        x.evaluate("()=>{const b=document.querySelector('#gseg button[data-aux=rev]');if(b&&b.getAttribute('aria-pressed')!=='true')b.click()}")
        chip = lambda r: f".grchip[data-review='{r}']"
        x.wait_for_selector(chip(r1), timeout=20000)
        x.click(chip(r1))
        D = "#grevdetail"
        x.wait_for_selector(f"{D} [data-act=tab][data-tab=cond]", timeout=10000)
        x.click(f"{D} [data-act=tab][data-tab=cond]")
        x.click(f"{D} [data-act=odview]")
        x.wait_for_timeout(1500)
        wr = Writes(x)
        b_before = x.evaluate("(r)=>JSON.stringify(window.__gen.RV.cdraft[r]||null)", r2)
        g = Gets(x)
        g.on = True
        x.click(f"{D} [data-act=odload]")
        g.wait(1)
        g.on = False
        x.click(chip(r2))
        x.wait_for_function("b=>document.getElementById('grevdetail').dataset.review===b", arg=r2)
        for h in g.held:
            h.continue_()
        x.wait_for_timeout(2000)
        state = x.evaluate("([a,b])=>[JSON.stringify(window.__gen.RV.cdraft[a]||null),JSON.stringify(window.__gen.RV.cdraft[b]||null),!!window.__gen.RV.odraft[a]]", [r1, r2])
        print("H07-moved", {"A_edit_buffer": state[0], "B_edit_buffer": state[1], "A_other_draft_kept": state[2], "writes": [a for a in wr.log if a != "review_layout"], "layout_writes": wr.log.count("review_layout")})
        assert state == ["null", b_before, True], state                                                 # A에 적용 0, B 불변, A의 초안 카드는 남는다
        assert [a for a in wr.log if a != "review_layout"] == [] and _server(x, r1)[0]["value"]["load"] == "3050" and not errs
    finally:
        ctx2.close()


def test_h03_a_newer_draft_that_reaches_my_screen_during_the_discard_question_cancels_that_question(gw, br, plate_file):
    """H03(화면 갱신 뒤): 버리기 확인이 떠 있는 동안 Y의 3150이 조회로 X 화면에 들어온다. 예전 확인은 무효가 되고 3150은 지워지지 않는다. (갱신 전 변형은 위의 discard 시험: 409로 거절)"""
    x, y, ctx2, r1, r2, w1, errs = _viewing(gw, br, plate_file)
    try:
        wr = Writes(x)
        x.click(f"{w1} [data-act=oddrop]")
        assert x.locator(f"{w1} [data-act=oddropok]").count() == 1 and "초안 개정" in x.inner_text(f"{w1} .grodraft")
        old_rev = _server(x, r1)[0]["rev"]
        _y_draft(y, w1, 3150)
        x.evaluate("()=>window.__gen.reload()")
        x.wait_for_function("(s)=>/초안 3150/.test((document.querySelector(s+' .grodraft')||{}).textContent||'')", arg=w1, timeout=10000)
        card = x.inner_text(f"{w1} .grodraft")
        assert x.locator(f"{w1} [data-act=oddropok]").count() == 0 and "그사이 초안이 바뀌었습니다" in card, card      # 확인 화면이 닫히고 바뀌었다고 알린다
        d = _server(x, r1)[0]
        assert d["value"]["load"] == "3150" and d["rev"] > old_rev and wr.count() == {} and not errs      # 삭제 요청 0, 3150 유지
        print("H03-after-refresh", {"draft": [d["value"]["load"], d["rev"]], "confirm_rev_was": old_rev, "writes": wr.count()})
    finally:
        ctx2.close()


@pytest.mark.parametrize("typed", ["3400", "3600"])
def test_h07_an_edit_made_just_before_loading_is_not_sent_over_the_other_draft_afterwards(gw, br, plate_file, typed):
    """입력칸을 고친 직후 불러오기를 누른다(입력칸을 떠나며 0.7초 뒤 임시 저장이 예약된다). 불러온 뒤에 그 예약이 옛 입력을 서버의 다른 초안 위에 쓰면 안 된다.
    3400: 저장값과 같아 바로 불러온다. 3600: 덮을지 물은 뒤 곧바로 확인한다. (격리판 65d26b6에서 3400 변형으로 초안 쓰기 1건이 관측됐다)"""
    x, y, ctx2, r1, r2, w1, errs = _viewing(gw, br, plate_file)
    try:
        d0 = _server(x, r1)[0]
        wr = Writes(x)
        x.fill(f"{w1} [data-k=load]", typed)
        x.click(f"{w1} [data-act=odload]")
        if typed != "3400":
            x.click(f"{w1} [data-act=odloadok]")
        x.wait_for_function("(s)=>!document.querySelector(s+' .grodraft')", arg=w1, timeout=10000)
        x.wait_for_timeout(2500)
        d1, saved, *_ = _server(x, r1)
        print("H07-before-load", typed, {"input": x.input_value(f"{w1} [data-k=load]"), "writes": wr.count(), "draft[load,rev]": [d1 and d1["value"]["load"], d1 and d1["rev"]], "saved": saved})
        assert x.input_value(f"{w1} [data-k=load]") == "3050" and wr.count() == {}, wr.log                # 불러오기 뒤의 쓰기 0
        assert (d1["value"]["load"], d1["rev"], saved) == ("3050", d0["rev"], 3400) and not errs           # 서버 초안과 저장값 그대로
    finally:
        ctx2.close()


def test_h07_two_reads_with_different_drafts_delivered_in_reverse_keep_the_newer_one(gw, br, plate_file):
    """조회 1은 초안 3050을, 조회 2는 Y가 고친 3150을 서버에서 받아 온다(응답을 받아 둔 채 전달만 보류). 2를 먼저, 1을 나중에 전달한다.
    늦게 온 옛 응답(3050)이 화면의 최신 초안(3150)과 편집기를 되돌리지 않는다. 쓰기 0."""
    x, y, ctx2, r1, r2, w1, errs = _viewing(gw, br, plate_file)
    try:
        held, on = [], {"v": True}

        def h(route):
            if route.request.method == "GET" and on["v"]:
                held.append((route, route.fetch()))
            else:
                route.continue_()
        x.route(lambda u: "/api/target" in u, h)
        wr = Writes(x)
        x.evaluate("()=>{window.__gen.reload()}")                                                    # 조회 1: 3050을 담은 응답
        for _ in range(100):
            if len(held) >= 1:
                break
            x.wait_for_timeout(50)
        _y_draft(y, w1, 3150)
        x.evaluate("()=>{window.__gen.reload()}")                                                    # 조회 2: 3150을 담은 응답
        for _ in range(100):
            if len(held) >= 2:
                break
            x.wait_for_timeout(50)
        on["v"] = False
        vals = [((next(r for r in resp.json()["reviews"] if r["review_id"] == r1)["drafts"].get("cond") or {}).get("value") or {}).get("load") for _, resp in held[:2]]
        held[1][0].fulfill(response=held[1][1]); x.wait_for_timeout(800)
        mid = x.inner_text(f"{w1} .grodraft")
        held[0][0].fulfill(response=held[0][1]); x.wait_for_timeout(1500)
        end = x.inner_text(f"{w1} .grodraft")
        d1, saved, *_ = _server(x, r1)
        print("H07-reverse", {"responses[load]": vals, "card_has_3150_after_newer": "3150" in mid, "card_has_3150_after_older": "3150" in end, "input": x.input_value(f"{w1} [data-k=load]"), "writes": wr.count(), "server_draft": d1["value"]["load"], "saved": saved})
        assert vals == ["3050", "3150"], vals                                                         # 두 응답은 서로 다른 초안을 담고 있다
        assert "3150" in end and "초안 3050" not in end and x.input_value(f"{w1} [data-k=load]") == "3400"
        assert wr.count() == {} and (d1["value"]["load"], saved) == ("3150", 3400) and not errs
    finally:
        ctx2.close()

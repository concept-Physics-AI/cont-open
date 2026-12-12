"""검토 창의 네 메뉴(대화·조건·가설·근거·결과)와 쉬운 문구를 실제 브라우저로 확인한다(UXW 문구표 적용분).

- 메뉴 전환은 서버 호출(AI·계산·저장)을 일으키지 않고 입력 초안·커서를 지우지 않는다.
- 내부 ID·해시는 기본 화면이 아니라 '상세 정보' 안에 있다.
- 조건 저장 실패 때 입력값이 화면에 남아 있고, 그때에만 그 사실을 알린다.
- 저장하지 않은 조건 변경을 표시하고, 조건 저장은 계산을 시작하지 않는다.
"""
from __future__ import annotations

import pytest

from test_physics_review_flow import _new, _open, _tab, br, gw, plate_file  # noqa: F401  (fixtures)


pytestmark = pytest.mark.browser          # gw·br fixture로 브라우저를 부르며 소스에 playwright가 없어 자동 분류에서 빠졌었다(CI 분류 누락). 필수 브라우저 작업에서 돈다


def _posts(pg):
    return pg.evaluate("window.__posts||[]")


def test_four_tabs_do_not_call_server_keep_draft_and_hide_internal_ids(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    a = _new(pg, by["hole.1"], False)
    wa = f".grw[data-review='{a}']"
    pg.evaluate("()=>{window.__posts=[];const f=window.fetch;window.fetch=function(u,o){if(o&&o.method==='POST')window.__posts.push(String(u)+' '+(o.body||'').slice(0,200));return f.apply(this,arguments)}}")
    names = pg.evaluate("(w)=>[...document.querySelectorAll(w+' [data-act=tab]')].map(b=>b.textContent)", wa)
    assert names == ["대화", "조건", "가설·근거", "결과"]
    pg.fill(f"{wa} textarea.grin", "작성 중인 질문")
    pg.focus(f"{wa} textarea.grin")
    pg.evaluate("(w)=>{const t=document.querySelector(w+' textarea.grin');t.setSelectionRange(2,4)}", wa)
    for t in ("cond", "hyp", "res", "chat"):
        _tab(pg, wa, t)
    assert pg.input_value(f"{wa} textarea.grin") == "작성 중인 질문"
    assert pg.evaluate("(w)=>{const t=document.querySelector(w+' textarea.grin');return [t.selectionStart,t.selectionEnd]}", wa) == [2, 4]
    # 탭 전환은 AI·계산·저장 호출 0. 입력한 질문의 임시 저장(review_draft, 입력 0.7초 뒤 자동)은 탭 전환과 별개라 느린 실행에서는 이 구간에 걸릴 수 있다:
    # 허용하는 것은 질문 초안(kind=chat) 저장뿐이고 그 밖의 호출은 모두 실패다(390px 시험과 같은 기준을 더 엄격하게)
    api = [u for u in _posts(pg) if "/api/" in u]
    assert all('"action":"review_draft"' in u.replace(" ", "") and '"kind":"chat"' in u.replace(" ", "") for u in api), api
    assert pg.evaluate("window.__gen.W.T.reviews[0].runs?.length||0") == 0
    # 기본 화면에 내부 ID·해시가 없고 상세 정보 안에 있다
    visible = pg.inner_text(f"{wa} .grloc")
    assert a not in visible and "tgt-" not in visible and "sha" not in visible.lower()
    pg.click(f"{wa} .grdet summary")
    assert a in pg.inner_text(f"{wa} .grdet")
    # 새 문구
    assert "이 부위 검토하기" in pg.inner_text("#grevnew") and pg.inner_text("#wh_title") in ("물리 검토", "보 3D 해석", "열판 해석")
    _tab(pg, wa, "cond")
    assert pg.is_visible(f"{wa} [data-act=savecond]") and pg.inner_text(f"{wa} [data-act=savecond]") == "조건 저장" and pg.inner_text(f"{wa} [data-act=calc]") == "계산 시작"
    assert not errs, errs


def test_condition_save_failure_keeps_input_and_unsaved_note_and_save_does_not_calculate(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    a = _new(pg, by["hole.1"], False)
    wa = f".grw[data-review='{a}']"
    _tab(pg, wa, "cond")
    pg.select_option(f"{wa} [data-k=mat]", "steel")
    pg.fill(f"{wa} [data-k=load]", "4321")
    assert "저장하지 않은 변경이 있습니다" in pg.inner_text(f"{wa} .grdirty")
    # 저장 요청을 실패시킨다
    pg.route("**/api/target", lambda r: r.fulfill(status=500, content_type="application/json", body='{"error":"저장 실패(시험)"}') if r.request.method == "POST" and "review_conditions" in (r.request.post_data or "") else r.continue_())
    pg.click(f"{wa} [data-act=savecond]")
    pg.wait_for_function("(w)=>document.querySelector(w+' .grmsg')", arg=wa, timeout=10000)
    _tab(pg, wa, "cond")
    assert pg.input_value(f"{wa} [data-k=load]") == "4321"                              # 입력은 남아 있다
    assert "입력한 값은 화면에 그대로 남아 있습니다" in pg.inner_text(f"{wa} .grmsg") or "저장 실패" in pg.inner_text(f"{wa} .grmsg")
    # 실패 해제 후 저장 → 저장 안내, 계산 0건
    pg.unroute("**/api/target")
    pg.click(f"{wa} [data-act=savecond]")
    pg.wait_for_function("(w)=>/조건을 저장했습니다. 계산은 시작하지 않았습니다/.test(document.querySelector(w).innerText)", arg=wa, timeout=10000)
    runs = pg.evaluate("(a)=>window.__gen.W.T.runs.filter(r=>r.review_id===a).length", a)
    assert runs == 0
    assert not errs, errs


def test_face_selection_shows_area_first_and_zero_extent_is_not_called_thickness(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    pg.evaluate("id=>window.__gen.select(id)", by["top"])
    txt = pg.inner_text("#gcondbody")
    assert "선택한 면의 면적" in txt and "전체 크기" not in txt
    assert "면적" in pg.inner_text("#gbox") and "×" not in pg.inner_text("#gbox")           # 0 치수가 든 가로×세로×높이를 면에 쓰지 않는다
    pg.click("#gcondbody .grdet summary")
    assert "부품 두께가 아닙니다" in pg.inner_text("#gcondbody")
    # 부품 전체(부피가 있는 선택)의 문구 경로는 이 STEP이 면 단위로만 읽혀 브라우저 시험이 없다(미검증)
    assert not errs, errs


def _server_draft(pg, rid, kind="chat"):
    return pg.evaluate("""async ([t,r,k])=>{const j=await (await fetch('/physics-api/api/target?id='+t+'&project=prj-rv')).json();const x=j.reviews.find(v=>v.review_id===r);return x&&x.drafts&&x.drafts[k]?x.drafts[k].value:null}""", [pg.evaluate("window.__gen.W.T.target_id"), rid, kind])


_SPY = """()=>{if(window.__dlog)return;window.__dlog=[];const f=window.fetch;window.fetch=async function(u,o){let b=null;try{b=o&&o.body?JSON.parse(o.body):null}catch(e){}
 const r=await f.apply(this,arguments);if(b&&b.action==='review_draft'){let j=null;try{j=await r.clone().json()}catch(e){}
 window.__dlog.push({value:b.value,base:b.base_draft_rev,status:r.status,rev:j&&j.draft?j.draft.rev:null,conflict:!!(j&&j.draft_conflict)})}return r}}"""


def _spy(pg):
    pg.evaluate(_SPY)


def _await_draft(pg, value, status, timeout=15000):
    """해당 내용의 초안 저장 요청이 끝나 응답 상태가 status일 때까지 기다리고 그 기록을 돌려준다(화면 배지는 보지 않는다)."""
    pg.wait_for_function("([v,s])=>window.__dlog.some(x=>x.value===v&&x.status===s)", arg=[value, status], timeout=timeout)
    return pg.evaluate("([v,s])=>window.__dlog.filter(x=>x.value===v&&x.status===s).pop()", [value, status])


def _server_draft_rev(pg, rid, kind="chat"):
    return pg.evaluate("""async ([t,r,k])=>{const j=await (await fetch('/physics-api/api/target?id='+t+'&project=prj-rv')).json();const x=j.reviews.find(v=>v.review_id===r);return x&&x.drafts&&x.drafts[k]?[x.drafts[k].value,x.drafts[k].rev]:[null,0]}""", [pg.evaluate("window.__gen.W.T.target_id"), rid, kind])


def test_question_draft_follows_to_a_fresh_browser_context_and_conflict_is_never_silent(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    _spy(pg)
    a = _new(pg, by["hole.1"], False)
    wa = f".grw[data-review='{a}']"
    tid = pg.evaluate("window.__gen.W.T.target_id")
    first = "서버 초안 글"
    pg.fill(f"{wa} textarea.grin", first)
    assert pg.get_attribute(f"{wa} .grdraftnote", "data-dstate") == "local"                 # 입력 직후에는 서버 저장 전이라고 표시한다
    ok1 = _await_draft(pg, first, 200)                                                       # 이 내용의 저장 요청이 성공했다
    assert _server_draft_rev(pg, a) == [first, ok1["rev"]]                                   # 서버 값과 개정 번호가 그 요청의 결과다
    assert "서버에 임시 저장" in pg.inner_text(f"{wa} .grdraftnote")
    # 저장소가 없는 새 컨텍스트(다른 기기와 같음)에서 이어 쓴다
    ctx2 = br.new_context(viewport={"width": 1440, "height": 900})
    p2 = ctx2.new_page()
    p2.goto(gw[0] + f"/physics?target={tid}&project=prj-rv")
    p2.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===1", timeout=30000)
    w2 = f".grw[data-review='{a}']"
    p2.wait_for_selector(w2 + " textarea.grin", timeout=20000)
    _spy(p2)
    assert p2.input_value(w2 + " textarea.grin") == first and prov.seen == []               # 질문은 보내지 않았고 모델 호출도 없다
    second = "다른 기기에서 고친 글"
    p2.fill(w2 + " textarea.grin", second)
    assert p2.get_attribute(f"{w2} .grdraftnote", "data-dstate") == "local"                 # 수정 전의 '서버 저장됨'이 남아 있지 않다
    ok2 = _await_draft(p2, second, 200)
    assert ok2["base"] == ok1["rev"] and ok2["rev"] > ok1["rev"]                             # 두 번째 화면은 첫 화면이 저장한 개정 위에 저장했다
    assert _server_draft_rev(pg, a) == [second, ok2["rev"]]
    # 첫 화면은 오래된 기준(ok1 개정)으로 쓰려다 충돌을 본다: 서버 글을 조용히 덮어쓰지 않는다
    third = "서버 초안 글에 이어 쓴 내용"
    pg.fill(f"{wa} textarea.grin", third)
    stale = _await_draft(pg, third, 409)                                                     # 서버가 409로 거절했다
    assert stale["base"] == ok1["rev"] and stale["conflict"] is True and stale["base"] < ok2["rev"]
    pg.wait_for_selector(f"{wa} .grdconf", timeout=15000)                                    # 화면에 충돌 안내가 나타났다(요청 응답과 따로 검사)
    assert _server_draft_rev(pg, a) == [second, ok2["rev"]]
    assert second in pg.inner_text(f"{wa} .grdconf") and third in pg.inner_text(f"{wa} .grdconf")
    pg.click(f"{wa} [data-act=draftserver]")
    assert pg.input_value(f"{wa} textarea.grin") == second
    assert pg.evaluate("window.__gen.W.T.reviews[0].thread.length") == 0
    ctx2.close()


def test_saving_conditions_right_after_typing_leaves_no_stale_server_draft(gw, br, plate_file):
    """입력 직후 [조건 저장]을 누르면 700ms 뒤에 예약된 초안 저장이 저장 결과 뒤에 서버 초안을 되살리면 안 된다."""
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    a = _new(pg, by["hole.1"], False)
    wa = f".grw[data-review='{a}']"
    _tab(pg, wa, "cond")
    pg.select_option(f"{wa} [data-k=mat]", "steel"); pg.fill(f"{wa} [data-k=load]", "3000")
    pg.click(f"{wa} [data-act=savecond]")                                                    # 입력 후 바로 저장(예약된 초안 저장이 아직 안 나간 때)
    pg.wait_for_function("(a)=>window.__gen.W.T.reviews.find(r=>r.review_id===a).conditions", arg=a, timeout=15000)
    pg.wait_for_timeout(1600)                                                                # 예약 시간(700ms)을 지나도
    assert _server_draft_rev(pg, a, "cond")[0] is None                                       # 서버에 오래된 초안이 남지 않았다(정리 요청의 개정만 올라간다)
    pg.reload()
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===1", timeout=30000)
    pg.wait_for_selector(wa, timeout=20000)
    _tab(pg, wa, "cond")
    assert "저장하지 않은 변경이 있습니다" not in pg.inner_text(wa)                          # 저장한 조건을 저장 안 한 것처럼 보이지 않는다
    assert pg.input_value(f"{wa} [data-k=load]") == "3000"
    assert not errs, errs


def _alt_flow(gw, br, plate_file, vp, mobile):
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    a = _new(pg, by["hole.1"], mobile)
    root = lambda rid: "#grevdetail" if mobile else f".grw[data-review='{rid}']"
    if mobile:
        pg.click(f".grchip[data-review='{a}']")
    _tab(pg, root(a), "cond")
    pg.select_option(f"{root(a)} [data-k=mat]", "steel"); pg.fill(f"{root(a)} [data-k=load]", "4500")
    pg.click(f"{root(a)} [data-act=savecond]")
    pg.wait_for_function("(a)=>window.__gen.W.T.reviews.find(r=>r.review_id===a).conditions", arg=a, timeout=15000)
    _tab(pg, root(a), "chat")
    pg.fill(f"{root(a)} textarea.grin", "A의 질문"); pg.click(f"{root(a)} [data-act=send]")
    pg.wait_for_function("(a)=>window.__gen.W.T.reviews.find(r=>r.review_id===a).thread.length===2", arg=a, timeout=30000)
    n_runs = pg.evaluate("window.__gen.W.T.runs.length")
    pg.click(f".grfork[data-review='{a}']")                                   # 대안 검토 만들기
    pg.wait_for_function("window.__gen.W.T.reviews.length===2", timeout=20000)
    a2 = pg.evaluate("window.__gen.W.T.reviews.find(r=>r.parent_id)?.review_id")
    R = pg.evaluate("(x)=>{const r=window.__gen.W.T.reviews.find(v=>v.review_id===x);return {badge:r.badge,part:r.selection.part_id,load:r.conditions.load_n,thread:r.thread.length,hyp:r.hypotheses.length,runs:window.__gen.W.T.runs.filter(q=>q.review_id===x).length}}", a2)
    assert R["badge"] == "A2" and R["part"] == by["hole.1"] and R["load"] == 4500 and R["thread"] == 0 and R["hyp"] == 0 and R["runs"] == 0
    assert pg.evaluate("window.__gen.W.T.runs.length") == n_runs                       # 분기는 계산하지 않는다
    if mobile:
        pg.click(f".grchip[data-review='{a2}']")
    else:                                                                                  # PC 기본은 오른쪽 고정: 창에서 보려면 사용자가 '창으로 펼치기'를 누른다
        pg.wait_for_function("(r)=>document.getElementById('grevdetail').dataset.review===r", arg=a2, timeout=10000)
        pg.click("#grfloat")
        pg.wait_for_selector(root(a2), timeout=10000)
    assert "대안 검토" in pg.inner_text(root(a2))
    _tab(pg, root(a2), "chat")
    pg.fill(f"{root(a2)} textarea.grin", "A2의 질문"); pg.click(f"{root(a2)} [data-act=send]")
    pg.wait_for_function("(x)=>window.__gen.W.T.reviews.find(r=>r.review_id===x).thread.length===2", arg=a2, timeout=30000)
    assert pg.evaluate("(a)=>window.__gen.W.T.reviews.find(r=>r.review_id===a).thread.map(m=>m.text).join('|')", a).count("A2의 질문") == 0   # A와 섞이지 않는다
    pg.reload(); pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===2", timeout=30000)
    assert pg.evaluate("(x)=>window.__gen.W.T.reviews.find(r=>r.review_id===x).thread.length", a2) == 2
    assert not errs, errs


def test_alternative_review_branches_with_same_place_and_conditions_pc(gw, br, plate_file):
    _alt_flow(gw, br, plate_file, (1440, 900), False)


def test_alternative_review_branches_with_same_place_and_conditions_390(gw, br, plate_file):
    _alt_flow(gw, br, plate_file, (390, 844), True)


def test_four_tabs_keep_draft_and_do_not_call_server_on_390px_detail_pane(gw, br, plate_file):
    """390px에서는 검토 창 하나가 #grevdetail에 보인다. 메뉴를 오가도 작성 중인 질문이 지워지지 않고 서버 호출이 없다."""
    pg, prov, by, errs = _open(gw, br, plate_file, (390, 844))
    a = _new(pg, by["hole.1"], True)
    others = [p for k, p in by.items() if k != "hole.1"][:2]
    for p in others:                                                                       # 같은 CAD에 A·B·C를 만든 뒤 A로 돌아온다
        _new(pg, p, True)
    pg.click(f".grchip[data-review='{a}']")
    root = "#grevdetail"
    pg.evaluate("()=>{window.__posts=[];const f=window.fetch;window.fetch=function(u,o){if(o&&o.method==='POST')window.__posts.push(String(u)+' '+(o.body||'').slice(0,80));return f.apply(this,arguments)}}")
    _tab(pg, root, "chat")
    pg.fill(f"{root} textarea.grin", "작성 중인 질문(390px)")
    pg.evaluate("(w)=>{const t=document.querySelector(w+' textarea.grin');t.focus();t.setSelectionRange(2,4)}", root)
    for t in ("cond", "hyp", "res", "chat"):
        _tab(pg, root, t)
    assert pg.input_value(f"{root} textarea.grin") == "작성 중인 질문(390px)"
    assert [u for u in _posts(pg) if "/api/target" in u and "review_draft" not in u] == [], _posts(pg)       # 임시저장 예약(review_draft)은 탭 전환과 별개
    assert not errs, errs


def test_390px_chip_switches_the_review_on_screen_without_waiting_for_the_layout_reply(gw, br, plate_file):
    """검토 칩을 누르면 서버 응답을 기다리지 않고 그 검토가 보이고, 바로 입력해도 그 검토의 초안으로 저장된다(느린 응답 동안 마지막에 만든 검토에 입력되던 결함, 라이브 후보에서 재현)."""
    pg, prov, by, errs = _open(gw, br, plate_file, (390, 844))
    a = _new(pg, by["hole.1"], True)
    ids = [_new(pg, p, True) for p in [p for k, p in by.items() if k != "hole.1"][:2]]
    c = ids[-1]
    pg.evaluate("()=>{const f=window.fetch;window.fetch=function(u,o){const b=o&&o.body?String(o.body):'';if(o&&o.method==='POST'&&b.includes('review_layout'))return new Promise(r=>setTimeout(()=>r(f.apply(this,arguments)),1500));return f.apply(this,arguments)}}")
    pg.evaluate("(a)=>document.querySelector(\".grchip[data-review='\"+a+\"']\").click()", a)         # 사람이 누르는 것과 같은 한 번의 클릭
    shown = pg.evaluate("document.querySelector('#grevdetail').dataset.review")
    assert shown == a, ("응답을 기다리는 동안 다른 검토가 보인다", shown, a, c)
    _tab(pg, "#grevdetail", "chat")
    pg.fill("#grevdetail textarea.grin", "A에 쓰는 질문(390px)")
    pg.wait_for_timeout(2500)                                                              # 늦은 배치 응답이 도착한 뒤에도
    text = pg.evaluate("(()=>{const t=document.querySelector('#grevdetail textarea.grin');return t?t.value:null})()")
    keys = pg.evaluate("Object.keys(localStorage).filter(k=>k.includes('.rdraft.'))")
    assert pg.evaluate("document.querySelector('#grevdetail').dataset.review") == a and text == "A에 쓰는 질문(390px)", (text, keys)
    assert any(k.endswith(a) for k in keys) and not any(k.endswith(c) for k in keys), (keys, a, c)
    assert not errs, errs


def _until_server_draft(pg, rid, want, tries=40):
    for _ in range(tries):
        if _server_draft(pg, rid) == want:
            return
        pg.wait_for_timeout(250)
    raise AssertionError(("서버 초안이 기대한 값이 되지 않았다", want, _server_draft(pg, rid)))


def _conflict_flow(gw, br, plate_file, vp, mobile):
    """같은 초안 개정을 읽은 두 컨텍스트: Y가 먼저 저장하고 X가 오래된 기준으로 저장하다 충돌을 본다. 선택 중 Y(제3 저장)가 또 바꾸면 조용히 덮어쓰지 않고 다시 비교한다."""
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    a = _new(pg, by["hole.1"], mobile)
    root = "#grevdetail" if mobile else f".grw[data-review='{a}']"
    if mobile:
        pg.click(f".grchip[data-review='{a}']")
    tid = pg.evaluate("window.__gen.W.T.target_id")
    pg.fill(f"{root} textarea.grin", "기준 글")
    pg.wait_for_function("(w)=>document.querySelector(w+' .grdraftnote').dataset.dstate==='server'", arg=root, timeout=15000)
    ctx2 = br.new_context(viewport={"width": vp[0], "height": vp[1]})
    p2 = ctx2.new_page()
    p2.goto(gw[0] + f"/physics?target={tid}&project=prj-rv")
    p2.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===1", timeout=30000)
    r2 = f".grw[data-review='{a}']"
    if mobile:
        p2.evaluate("()=>{const b=document.querySelector('#gseg button[data-aux=rev]');if(b&&b.getAttribute('aria-pressed')!=='true')b.click()}")
        p2.wait_for_selector(f".grchip[data-review='{a}']", timeout=20000)
        p2.click(f".grchip[data-review='{a}']")
        r2 = "#grevdetail"
    p2.wait_for_selector(r2 + " textarea.grin", timeout=20000)
    assert p2.input_value(r2 + " textarea.grin") == "기준 글"                       # 두 컨텍스트가 같은 초안 개정을 읽었다
    p2.fill(r2 + " textarea.grin", "Y가 먼저 저장한 글")
    _until_server_draft(pg, a, "Y가 먼저 저장한 글")                                     # 저장 상태 표시가 이미 '서버'여서 표시만으로는 순서를 고정할 수 없다: 서버 값으로 기다린다
    pg.fill(f"{root} textarea.grin", "X가 나중에 쓴 글")                                   # X는 오래된 개정을 기준으로 저장한다
    pg.wait_for_selector(f"{root} .grdconf", timeout=15000)
    box = pg.inner_text(f"{root} .grdconf")
    assert "Y가 먼저 저장한 글" in box and "X가 나중에 쓴 글" in box, box               # 서버 내용과 이 기기 내용을 모두 보여 준다
    for sel in ("[data-act=draftlocal]", "[data-act=draftserver]"):
        assert pg.is_visible(f"{root} .grdconf {sel}"), sel                           # 고를 버튼이 화면에 보인다
    bb = pg.evaluate("(r)=>{const b=document.querySelector(r+' .grdconf [data-act=draftlocal]').getBoundingClientRect();return [b.top,b.bottom,innerHeight,innerWidth,b.right]}", root)
    assert bb[0] >= 0 and bb[1] <= bb[2] and bb[4] <= bb[3], bb
    assert _server_draft(pg, a) == "Y가 먼저 저장한 글"                                   # 선택 전에는 서버 내용이 그대로다
    assert pg.is_visible(f"{root} .grdconf [data-act=draftcmp]")
    pg.click(f"{root} [data-act=draftcmp]")                                         # 두 내용 비교: 서로 다른 부분만 따로 보여 준다
    cmp = pg.inner_text(f"{root} .grcmp")
    assert "X가 나중에 쓴" in cmp and "Y가 먼저 저장한" in cmp and "같은 끝부분: 글" in cmp and _server_draft(pg, a) == "Y가 먼저 저장한 글", cmp
    # 선택하는 동안 제3 저장이 끼어든다
    p2.fill(r2 + " textarea.grin", "제3 저장이 끼어든 글")
    _until_server_draft(pg, a, "제3 저장이 끼어든 글")
    pg.click(f"{root} [data-act=draftlocal]")
    pg.wait_for_function("(w)=>{const c=document.querySelector(w+' .grdconf');return c&&c.innerText.includes('제3 저장이 끼어든 글')&&!c.querySelector('[data-act=draftlocal]').disabled}", arg=root, timeout=15000)   # 거절 응답이 온 뒤 최신 서버 내용으로 다시 비교한다
    assert _server_draft(pg, a) == "제3 저장이 끼어든 글"                                 # 조용히 덮어쓰지 않았다
    def slow(route):                                                                # 저장 응답이 늦는 환경(CI에서 본 실패의 조건)
        if route.request.method == "POST" and '"review_draft"' in (route.request.post_data or ""):
            pg.wait_for_timeout(1200)
        route.continue_()
    pg.route("**/api/target*", slow)
    pg.click(f"{root} [data-act=draftlocal]")                                       # 최신 개정을 보고 다시 고른다
    pg.wait_for_timeout(300)
    assert "저장하는 중" in pg.inner_text(f"{root} .grdconf") and pg.is_disabled(f"{root} .grdconf [data-act=draftlocal]")   # 저장이 확인되기 전에는 안내를 닫지 않는다
    assert _server_draft(pg, a) == "제3 저장이 끼어든 글"
    pg.wait_for_function("(w)=>!document.querySelector(w+' .grdconf')", arg=root, timeout=15000)
    pg.unroute("**/api/target*", slow)
    assert _server_draft(pg, a) == "X가 나중에 쓴 글"
    assert prov.seen == [] and not errs, (prov.seen, errs)
    ctx2.close()


def test_draft_conflict_is_compared_chosen_and_rechecked_on_pc(gw, br, plate_file):
    _conflict_flow(gw, br, plate_file, (1440, 900), False)


def test_draft_conflict_is_compared_chosen_and_rechecked_on_390px(gw, br, plate_file):
    _conflict_flow(gw, br, plate_file, (390, 844), True)


@pytest.mark.parametrize("mobile", [False, True])
def test_hangul_composition_then_switching_review_keeps_the_text_on_the_original_review(gw, br, plate_file, mobile):
    """한글 조합 중(IME) 바로 다른 검토를 눌러도 쓰던 글은 원래 검토의 초안에만 저장된다."""
    pg, prov, by, errs = _open(gw, br, plate_file, (390, 844) if mobile else (1440, 900))
    a = _new(pg, by["hole.1"], mobile)
    others = [_new(pg, p, mobile) for p in [p for k, p in by.items() if k != "hole.1"][:2]]
    if mobile:
        pg.click(f".grchip[data-review='{a}']")
        root = lambda r: "#grevdetail"
    else:
        root = lambda r: f".grw[data-review='{r}']"
    _tab(pg, root(a), "chat")
    pg.click(f"{root(a)} textarea.grin")
    cdp = pg.context.new_cdp_session(pg)
    cdp.send("Input.insertText", {"text": "압력 "})
    cdp.send("Input.imeSetComposition", {"text": "한", "selectionStart": 1, "selectionEnd": 1})   # 조합이 끝나기 전에
    pg.click(f".grchip[data-review='{others[0]}']")                                           # 칩으로 다른 검토를 가져온다(PC에서는 요약 줄이 펼쳐진다)
    if not mobile:
        pg.wait_for_selector(f".grw[data-review='{others[0]}'] textarea.grin", state="visible", timeout=10000)
        pg.click(f".grw[data-review='{others[0]}'] textarea.grin")
    pg.wait_for_timeout(1800)                                                                # 초안 저장 지연이 지나도록
    keys = pg.evaluate("Object.keys(localStorage).filter(k=>k.includes('.rdraft.')).map(k=>[k,localStorage.getItem(k)])")
    on_a = [v for k, v in keys if k.endswith(a)]
    assert on_a and "압력" in on_a[0], keys
    assert not [1 for k, v in keys if not k.endswith(a) and "압력" in (v or "")], keys          # 다른 검토에는 들어가지 않는다
    srv = pg.evaluate("""async ([t])=>{const j=await (await fetch('/physics-api/api/target?id='+t+'&project=prj-rv')).json();return j.reviews.map(r=>[r.review_id,(r.drafts&&r.drafts.chat&&r.drafts.chat.value)||''])}""", [pg.evaluate("window.__gen.W.T.target_id")])
    assert not [1 for rid, v in srv if rid != a and "압력" in v], srv
    assert not errs, errs


def test_390px_typing_across_the_late_layout_repaint_keeps_focus_caret_and_text(gw, br, plate_file):
    """칩을 누른 뒤 늦게 도착하는 배치 응답이 상세 창을 다시 그려도, 그 사이 한 글자씩 입력하는 글·초점·커서가 끊기지 않는다."""
    pg, prov, by, errs = _open(gw, br, plate_file, (390, 844))
    a = _new(pg, by["hole.1"], True)
    b = _new(pg, by["edge.x1"], True)
    pg.click(f".grchip[data-review='{a}']")
    pg.wait_for_function("a=>document.getElementById('grevdetail').dataset.review===a", arg=a)
    pg.evaluate("()=>{const f=window.fetch;window.fetch=function(u,o){const b=o&&o.body?String(o.body):'';if(o&&o.method==='POST'&&b.includes('review_layout'))return new Promise(r=>setTimeout(()=>r(f.apply(this,arguments)),900));return f.apply(this,arguments)}}")
    pg.click(f".grchip[data-review='{b}']")
    pg.wait_for_function("b=>document.getElementById('grevdetail').dataset.review===b", arg=b)
    _tab(pg, "#grevdetail", "chat")
    pg.click("#grevdetail textarea.grin")
    text = "가나다라마바사아자차카타파하"
    for i, ch in enumerate(text, 1):
        pg.keyboard.type(ch)
        pg.wait_for_timeout(120)
        st = pg.evaluate("(()=>{const t=document.querySelector('#grevdetail textarea.grin');return [t.value.length,document.activeElement===t,t.selectionStart]})()")
        assert st == [i, True, i], (i, st)                                   # 글자 수·초점·커서 위치가 매번 이어진다(1초 안팎의 늦은 다시 그리기 구간 포함)
    assert pg.input_value("#grevdetail textarea.grin") == text and not errs, errs


# ---- 초안 저장 경계(발송 중·응답 역전·저장 중 새 편집·실패): 요청 순서를 시험이 직접 잡는다(시간 대기로 순서를 가정하지 않는다)
_GATE = """()=>{window.__gate={mode:null,match:null,held:0,release:null,fail:null};
 const f=window.fetch;window.fetch=async function(u,o){let b=null;try{b=o&&o.body?JSON.parse(o.body):null}catch(e){}
  const g=window.__gate;const hit=b&&g.match&&g.match(b);
  if(hit&&g.fail)throw new TypeError('network down(시험)');
  if(hit&&g.mode==='before'){g.held++;await new Promise(r=>{g.release=r});return f.apply(this,arguments)}
  const r=await f.apply(this,arguments);
  if(hit&&g.mode==='after'){g.held++;await new Promise(r2=>{g.release=r2})}
  return r}}"""


def _gate(pg, mode, match_js, fail=False):
    pg.evaluate("([m,mj,fl])=>{const g=window.__gate;g.mode=m;g.match=new Function('b','return ('+mj+')');g.held=0;g.fail=fl}", [mode, match_js, fail])


def _release(pg):
    pg.wait_for_function("window.__gate.held>=1", timeout=15000)
    pg.evaluate("()=>window.__gate.release()")


_COND_DRAFT = "b.action==='review_draft'&&b.kind==='cond'&&b.value&&b.value.load==='%s'"
_COND_CLEAR = "b.action==='review_draft'&&b.kind==='cond'&&!b.value"


def _boundary_open(gw, br, plate_file, vp, mobile):
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    _spy(pg)
    pg.evaluate(_GATE)
    a = _new(pg, by["hole.1"], mobile)
    root = "#grevdetail" if mobile else f".grw[data-review='{a}']"
    if mobile:
        pg.click(f".grchip[data-review='{a}']")
    _tab(pg, root, "cond")
    pg.select_option(f"{root} [data-k=mat]", "steel")
    return pg, prov, a, root, errs


def _cond_saved(pg, a, load):
    pg.wait_for_function("([a,l])=>{const r=window.__gen.W.T.reviews.find(v=>v.review_id===a);return r&&r.conditions&&r.conditions.load_n===l}", arg=[a, load], timeout=15000)


def _reopen(pg, a, root, mobile):
    pg.reload()
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===1", timeout=30000)
    if mobile:
        pg.evaluate("()=>{const b=document.querySelector('#gseg button[data-aux=rev]');if(b&&b.getAttribute('aria-pressed')!=='true')b.click()}")
        pg.wait_for_selector(f".grchip[data-review='{a}']", timeout=20000)
        pg.click(f".grchip[data-review='{a}']")
    pg.wait_for_selector(root, timeout=20000)
    _tab(pg, root, "cond")


def _settled(pg, a, root):
    """서버 초안이 비어 있고 충돌이 없으며 화면에 저장하지 않은 변경 표시가 없다."""
    pg.wait_for_function("(w)=>{const n=document.querySelector(w+' .grdraftnote');return !n||n.dataset.dstate!=='saving'}", arg=root, timeout=15000)
    assert _server_draft_rev(pg, a, "cond")[0] is None, pg.evaluate("window.__dlog")
    assert not [x for x in pg.evaluate("window.__dlog") if x["status"] == 409]


def _flow_in_flight(gw, br, plate_file, vp, mobile):
    """B. 초안 저장 요청이 서버에 닿기 전에 조건 저장을 누른다 → 정리 요청은 그 뒤에 순서대로 가고, 오래된 초안이 남지 않는다."""
    pg, prov, a, root, errs = _boundary_open(gw, br, plate_file, vp, mobile)
    _gate(pg, "before", _COND_DRAFT % "3000")
    pg.fill(f"{root} [data-k=load]", "3000")
    pg.wait_for_function("window.__gate.held>=1", timeout=15000)                             # 초안 저장 요청이 나가 서버 반영 전에 멈춰 있다
    assert _server_draft_rev(pg, a, "cond") == [None, 0]
    pg.click(f"{root} [data-act=savecond]")                                                   # 실제 [조건 저장] 버튼
    _cond_saved(pg, a, 3000)
    _release(pg)
    pg.wait_for_function("window.__dlog.some(x=>x.value===''||x.value===null)", timeout=15000)   # 정리 요청이 처리됐다
    _settled(pg, a, root)
    log = pg.evaluate("window.__dlog")
    assert [x["status"] for x in log] == [200, 200] and log[1]["base"] == log[0]["rev"], log   # 순서대로 처리했고 정리는 앞 요청의 개정 위에서 성공했다
    _reopen(pg, a, root, mobile)
    assert "저장하지 않은 변경이 있습니다" not in pg.inner_text(root)
    assert pg.input_value(f"{root} [data-k=load]") == "3000"
    assert not errs, errs


def _flow_reversed_response(gw, br, plate_file, vp, mobile):
    """C. 옛 초안은 서버가 처리했지만 응답만 늦다. 그 사이 조건을 저장해도 늦은 응답이 화면 개정·상태를 과거로 돌리지 않는다."""
    pg, prov, a, root, errs = _boundary_open(gw, br, plate_file, vp, mobile)
    _gate(pg, "after", _COND_DRAFT % "3000")
    pg.fill(f"{root} [data-k=load]", "3000")
    pg.wait_for_function("window.__gate.held>=1", timeout=15000)
    assert _server_draft_rev(pg, a, "cond")[0]["load"] == "3000"                              # 서버는 이미 옛 초안을 반영했다(응답만 아직 못 받음)
    pg.click(f"{root} [data-act=savecond]")
    _cond_saved(pg, a, 3000)
    _release(pg)
    pg.wait_for_function("window.__dlog.some(x=>x.value===''||x.value===null)", timeout=15000)
    _settled(pg, a, root)
    rev = _server_draft_rev(pg, a, "cond")[1]
    assert pg.evaluate("(a)=>window.__gen.RV?window.__gen.RV.drev[a+':cond']:null", a) in (None, rev)   # 화면이 아는 개정이 서버 개정보다 과거가 아니다
    _reopen(pg, a, root, mobile)
    assert "저장하지 않은 변경이 있습니다" not in pg.inner_text(root) and pg.input_value(f"{root} [data-k=load]") == "3000"
    assert not errs, errs


def _flow_new_edit_during_save(gw, br, plate_file, vp, mobile):
    """D. 3000을 저장하는 동안 3200을 새로 입력한다. 저장 완료가 3200을 지우지 않고, 저장된 조건(3000)과 새 초안(3200)을 구분해 둔다."""
    pg, prov, a, root, errs = _boundary_open(gw, br, plate_file, vp, mobile)
    pg.fill(f"{root} [data-k=load]", "3000")
    pg.wait_for_function("window.__dlog.some(x=>x.value&&x.value.load==='3000'&&x.status===200)", timeout=15000)
    pg.evaluate("()=>{const g=window.__gate;g.mode='before';g.match=b=>b.action==='review_conditions';g.held=0;g.fail=false}")
    pg.click(f"{root} [data-act=savecond]")
    pg.wait_for_function("window.__gate.held>=1", timeout=15000)                              # 저장 요청이 서버에 닿기 전
    pg.fill(f"{root} [data-k=load]", "3200")                                                  # 저장하는 동안 새 편집
    _release(pg)
    _cond_saved(pg, a, 3000)
    assert pg.input_value(f"{root} [data-k=load]") == "3200"                                  # 저장 완료가 새 입력을 지우지 않았다
    pg.wait_for_function("window.__dlog.some(x=>x.value&&x.value.load==='3200'&&x.status===200)", timeout=15000)
    assert _server_draft_rev(pg, a, "cond")[0]["load"] == "3200"                              # 서버 초안은 새 입력, 저장 조건은 3000
    assert pg.evaluate("(a)=>window.__gen.W.T.reviews.find(v=>v.review_id===a).conditions.load_n", a) == 3000
    assert "저장하지 않은 변경이 있습니다" in pg.inner_text(root)
    assert not [x for x in pg.evaluate("window.__dlog") if x["status"] == 409]
    _reopen(pg, a, root, mobile)
    assert pg.input_value(f"{root} [data-k=load]") == "3200" and "저장하지 않은 변경이 있습니다" in pg.inner_text(root)
    assert not errs, errs


def _flow_clear_fails(gw, br, plate_file, vp, mobile):
    """E. 초안 정리 요청이 실패한다: 조건은 저장됐고 입력은 남으며 실패를 알리고 성공처럼 표시하지 않는다."""
    pg, prov, a, root, errs = _boundary_open(gw, br, plate_file, vp, mobile)
    pg.fill(f"{root} [data-k=load]", "3000")
    pg.wait_for_function("window.__dlog.some(x=>x.value&&x.value.load==='3000'&&x.status===200)", timeout=15000)
    _gate(pg, None, _COND_CLEAR, fail=True)
    pg.click(f"{root} [data-act=savecond]")
    _cond_saved(pg, a, 3000)
    pg.wait_for_function("(w)=>/임시 저장본을 지우지 못했습니다/.test(document.querySelector(w).innerText)", arg=root, timeout=15000)
    assert pg.input_value(f"{root} [data-k=load]") == "3000"
    assert pg.get_attribute(f"{root} .grdraftnote", "data-dstate") != "server" if pg.query_selector(f"{root} .grdraftnote") else True
    assert not errs, errs


@pytest.mark.parametrize("flow", [_flow_in_flight, _flow_reversed_response, _flow_new_edit_during_save, _flow_clear_fails])
@pytest.mark.parametrize("vp,mobile", [((1440, 900), False), ((390, 844), True)])
def test_condition_draft_boundaries_with_controlled_request_order(gw, br, plate_file, flow, vp, mobile):
    flow(gw, br, plate_file, vp, mobile)


def _inside_scene(pg, sel):
    return pg.evaluate("""(s)=>{const e=document.querySelector(s),sc=document.getElementById('gscene').getBoundingClientRect(),b=e.getBoundingClientRect();
      const top=document.elementFromPoint(b.left+b.width/2,Math.min(b.top+16,innerHeight-2));return {inside:b.left>=sc.left-1&&b.right<=sc.right+1&&b.top>=sc.top-1,front:!!top&&(top===e||e.contains(top))}}""", sel)


@pytest.mark.parametrize("vp", [(1440, 900), (1280, 720)])
def test_overlapping_review_windows_are_reachable_with_real_clicks_pc(gw, br, plate_file, vp):
    """겹친 A·B·C 검토 창에서 칩을 눌러 앞으로 가져온 뒤 각 창의 실제 버튼으로 조건 저장 → 계산 시작 → 결과를 연다(force·DOM 클릭·API 우회 없음)."""
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    ids = [_new(pg, by[k], False) for k in ("hole.1", "edge.x1", "top")]
    for rid in ids[1:]:                                                                      # 사용자가 머리글을 끌어 창을 A 위에 겹친다
        hb = pg.locator(f".grw[data-review='{rid}'] .grwh").bounding_box()
        ha = pg.locator(f".grw[data-review='{ids[0]}'] .grwh").bounding_box()
        pg.mouse.move(hb["x"] + 60, hb["y"] + 10); pg.mouse.down()
        pg.mouse.move(ha["x"] + 70, ha["y"] + 30 + 22 * ids.index(rid), steps=8); pg.mouse.up()
        pg.wait_for_function("(r)=>{const p=window.__gen.W.T.layout.panels[r];return p&&p.x!=null}", arg=rid, timeout=10000)
    rects = pg.evaluate("(ids)=>ids.map(i=>{const r=document.querySelector(\".grw[data-review='\"+i+\"']\").getBoundingClientRect();return [r.left,r.top,r.right,r.bottom]})", ids)
    ov = lambda p, q: min(p[2], q[2]) > max(p[0], q[0]) and min(p[3], q[3]) > max(p[1], q[1])
    assert ov(rects[0], rects[1]) and ov(rects[1], rects[2]), rects                          # 실제로 겹친 상태에서 시험한다
    loads = {ids[0]: "3000", ids[1]: "3100", ids[2]: "3200"}
    for rid in ids:                                                                          # 새로 만든 창은 모두 같은 자리에서 시작해 서로 겹친다
        pg.click(f".grchip[data-review='{rid}']")                                            # 칩 = 사용자가 쓰는 창 앞으로 가져오기
        w = f".grw[data-review='{rid}']"
        pg.wait_for_function("(r)=>document.querySelector(\".grw[data-review='\"+r+\"']\").dataset.active==='true'", arg=rid, timeout=10000)
        _tab(pg, w, "cond")
        pg.select_option(f"{w} [data-k=mat]", "steel")
        pg.fill(f"{w} [data-k=load]", loads[rid])
        st = _inside_scene(pg, w)
        assert st["inside"] and st["front"], (rid, st)                                       # 화면 안에 있고 맨 앞이다
        pg.click(f"{w} [data-act=savecond]", timeout=8000)                                   # 가려져 있으면 Playwright가 기다리다 실패한다
        _cond_saved(pg, rid, int(loads[rid]))
    for rid in ids:
        pg.click(f".grchip[data-review='{rid}']")
        w = f".grw[data-review='{rid}']"
        _tab(pg, w, "cond")
        pg.click(f"{w} [data-act=calc]", timeout=8000)
        _tab(pg, w, "res")
        pg.wait_for_selector(f"{w} .grrun[data-state=done]", timeout=180000)
    assert pg.evaluate("window.__gen.W.T.runs.length") == 3
    assert not errs, errs


def test_390px_chips_reach_save_and_calc_buttons_for_each_review_with_real_clicks(gw, br, plate_file):
    """390px: 검토 칩으로 A·B·C를 오가며 실제 버튼으로 조건 저장 → 계산 시작 → 결과, 다시 열면 3000·3100·3200이 각 조건 탭에 보인다."""
    pg, prov, by, errs = _open(gw, br, plate_file, (390, 844))
    ids = [_new(pg, by[k], True) for k in ("hole.1", "edge.x1", "top")]
    loads = dict(zip(ids, ("3000", "3100", "3200")))
    for rid in ids:
        pg.click(f".grchip[data-review='{rid}']")
        _tab(pg, "#grevdetail", "cond")
        pg.select_option("#grevdetail [data-k=mat]", "steel")
        pg.fill("#grevdetail [data-k=load]", loads[rid])
        pg.click("#grevdetail [data-act=savecond]", timeout=8000)
        _cond_saved(pg, rid, int(loads[rid]))
    for rid in ids:
        pg.click(f".grchip[data-review='{rid}']")
        _tab(pg, "#grevdetail", "cond")
        pg.click("#grevdetail [data-act=calc]", timeout=8000)
        _tab(pg, "#grevdetail", "res")
        pg.wait_for_selector("#grevdetail .grrun[data-state=done]", timeout=180000)
    assert pg.evaluate("window.__gen.W.T.runs.length") == 3
    pg.reload()
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===3", timeout=30000)
    pg.evaluate("()=>{const b=document.querySelector('#gseg button[data-aux=rev]');if(b&&b.getAttribute('aria-pressed')!=='true')b.click()}")
    for rid in ids:                                                                          # 재열기: 각 조건 탭에 자기 값이 있다
        pg.wait_for_selector(f".grchip[data-review='{rid}']", timeout=20000)
        pg.click(f".grchip[data-review='{rid}']")
        _tab(pg, "#grevdetail", "cond")
        assert pg.input_value("#grevdetail [data-k=load]") == loads[rid], (rid, loads)
    assert not errs, errs

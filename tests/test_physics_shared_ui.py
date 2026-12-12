"""후보 B: 공유 재료 화면 흐름(PC 1440·390px, 실제 계산). 이 검토만/공유 재료 → 영향 미리보기 → 취소/적용 → 이전 결과 표시 → 직접 계산 → 다시 열기. A/B만 바뀌고 C는 유지된다."""
from __future__ import annotations

import pytest

from test_physics_review_flow import _new, _open, _shot, _tab, br, gw, plate_file  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser


def _root(rid, mobile):
    return "#grevdetail" if mobile else f".grw[data-review='{rid}']"


def _show(pg, rid, mobile):
    if mobile:
        pg.click(f".grchip[data-review='{rid}']")
    return _root(rid, mobile)


def _T(pg):
    return pg.evaluate("(()=>{const T=window.__gen.W.T;return {runs:T.runs.length,done:T.runs.filter(r=>r.state==='done').length,rv:Object.fromEntries(T.reviews.map(r=>[r.review_id,{mat:r.conditions&&r.conditions.material.name,load:r.conditions&&r.conditions.load_n,recalc:!!r.needs_recalc,link:r.cond_link||null}])),shared:T.shared_conditions||{}}})()")


def _cond(pg, rid, mobile, load):
    r = _show(pg, rid, mobile)
    _tab(pg, r, "cond")
    pg.select_option(f"{r} [data-k=mat]", "steel")
    pg.fill(f"{r} [data-k=load]", load)
    pg.click(f"{r} [data-act=savecond]")
    pg.wait_for_function("(a)=>window.__gen.W.T.reviews.find(r=>r.review_id===a).conditions", arg=rid, timeout=15000)


def _in_view(pg, sel):
    return pg.evaluate("(s)=>{const e=document.querySelector(s);if(!e)return false;const b=e.getBoundingClientRect();return b.top>=0&&b.bottom<=innerHeight+1&&b.left>=0&&b.right<=innerWidth+1}", sel)


@pytest.mark.parametrize("vp,mobile", [((1440, 900), False), ((390, 844), True)])
def test_shared_material_flow_preview_cancel_apply_recalc_reopen(gw, br, plate_file, vp, mobile):
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    a = _new(pg, by["hole.1"], mobile)
    b = _new(pg, by["edge.x1"], mobile)
    c = _new(pg, by["top"], mobile)
    for rid, load in ((a, "3000"), (b, "3100"), (c, "3200")):
        _cond(pg, rid, mobile, load)
    runs0 = _T(pg)["runs"]

    # 1) 공유 만들기: A·B를 고르고 C는 뺀다 → 변경 내용 확인 → 적용
    r = _show(pg, a, mobile)
    _tab(pg, r, "cond")
    assert pg.inner_text(f"{r} .gscopechip") == "독립 조건"
    pg.click(f"{r} [data-act=sharedopen]")
    pg.wait_for_selector("#gshdlg .gshbox", timeout=5000)
    pg.uncheck(f"#gshdlg input[data-rid='{c}']")
    pg.select_option("#gshmat", "steel")
    pg.click("#gshdlg [data-sd=preview]")
    pg.wait_for_selector("#gshpv", timeout=15000)
    assert pg.is_hidden("#gshdlg [data-sd=apply]") is False
    pg.click("#gshdlg [data-sd=apply]")
    pg.wait_for_function("(a)=>!!window.__gen.W.T.reviews.find(r=>r.review_id===a).cond_link", arg=a, timeout=15000)
    pg.wait_for_selector("#gshdlg", state="detached", timeout=5000)
    st = _T(pg)
    assert st["rv"][a]["link"]["shared_id"] == st["rv"][b]["link"]["shared_id"] and st["rv"][c]["link"] is None and st["runs"] == runs0

    # 2) 공유 재료 변경: 영향 미리보기 → 취소(아무것도 저장하지 않는다)
    r = _show(pg, a, mobile)
    _tab(pg, r, "cond")
    assert "공유 재료" in pg.inner_text(f"{r} .gscopechip") and pg.is_disabled(f"{r} [data-k=mat]")             # 공유를 따르는 검토의 재료 칸은 잠긴다
    before = _T(pg)
    pg.click(f"{r} [data-act=sharedopen]")
    pg.wait_for_selector("#gshdlg .gshbox")
    pg.select_option("#gshmat", "copper")
    pg.click("#gshdlg [data-sd=preview]")
    pg.wait_for_selector("#gshpv")
    rows = pg.evaluate("[...document.querySelectorAll('#gshpv .gshrow')].map(e=>[e.dataset.rid,e.dataset.kind,e.dataset.changes])")
    assert sorted(x[0] for x in rows if x[1] == "affected") == sorted([a, b]) and [x[0] for x in rows if x[1] == "unaffected"] == [c]
    assert "강재 → 구리" in pg.inner_text("#gshpv") and "독립 조건" in pg.inner_text("#gshpv")
    if mobile:
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1") and _in_view(pg, "#gshdlg [data-sd=apply]") and _in_view(pg, "#gshdlg [data-sd=cancel]")
    _shot(pg, f"shared_preview_{'m390' if mobile else 'pc'}.png")
    pg.click("#gshdlg [data-sd=cancel]")
    pg.wait_for_selector("#gshdlg", state="detached")
    assert _T(pg) == before                                                                                      # 취소 = 변화 없음

    # 3) 다시 열어 적용 → A/B만 '다시 계산 필요', C는 그대로, 계산은 시작하지 않는다
    pg.click(f"{r} [data-act=sharedopen]")
    pg.wait_for_selector("#gshdlg .gshbox")
    pg.select_option("#gshmat", "copper")
    pg.click("#gshdlg [data-sd=preview]")
    pg.wait_for_selector("#gshpv")
    pg.click("#gshdlg [data-sd=apply]")
    pg.wait_for_function("(a)=>window.__gen.W.T.reviews.find(r=>r.review_id===a).needs_recalc", arg=a, timeout=15000)
    st = _T(pg)
    assert st["rv"][a]["mat"] == "구리" and st["rv"][b]["mat"] == "구리" and st["rv"][c]["mat"] == "강재" and st["rv"][c]["recalc"] is False
    assert st["rv"][a]["recalc"] and st["rv"][b]["recalc"] and st["rv"][a]["load"] == 3000 and st["rv"][b]["load"] == 3100 and st["runs"] == runs0
    r = _show(pg, a, mobile)
    _tab(pg, r, "cond")
    assert pg.is_visible(f"{r} [data-recalc]") and "다시 계산 필요" in pg.inner_text(f"{r} .grscope")
    rc = _show(pg, c, mobile)
    _tab(pg, rc, "cond")
    assert pg.query_selector(f"{rc} [data-recalc]") is None and pg.inner_text(f"{rc} .gscopechip") == "독립 조건"      # C는 화면에서도 그대로
    _shot(pg, f"shared_applied_{'m390' if mobile else 'pc'}.png")

    # 4) 직접 계산: A를 계산하면 A의 표시만 사라지고 B는 남는다
    r = _show(pg, a, mobile)
    _tab(pg, r, "cond")
    pg.click(f"{r} [data-act=calc]")
    pg.wait_for_function("(a)=>{const T=window.__gen.W.T;return T.runs.some(r=>r.review_id===a&&r.state==='done')&&!T.reviews.find(r=>r.review_id===a).needs_recalc}", arg=a, timeout=120000)
    st = _T(pg)
    assert st["rv"][a]["recalc"] is False and st["rv"][b]["recalc"] is True and st["done"] == 1

    # 5) 다시 열기: 새로 고쳐도 같은 상태
    pg.reload()
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===3", timeout=30000)
    st2 = _T(pg)
    assert st2["rv"][a]["mat"] == "구리" and st2["rv"][b]["recalc"] is True and st2["rv"][a]["recalc"] is False and st2["rv"][c]["mat"] == "강재" and st2["rv"][c]["link"] is None
    assert not errs, errs


def _group(pg, a, b, c, mobile):
    for rid, load in ((a, "3000"), (b, "3100"), (c, "3200")):
        _cond(pg, rid, mobile, load)
    r = _show(pg, a, mobile)
    _tab(pg, r, "cond")
    pg.click(f"{r} [data-act=sharedopen]")
    pg.wait_for_selector("#gshdlg .gshbox")
    pg.uncheck(f"#gshdlg input[data-rid='{c}']")
    pg.click("#gshdlg [data-sd=preview]")
    pg.wait_for_selector("#gshpv")
    pg.click("#gshdlg [data-sd=apply]")
    pg.wait_for_function("(a)=>!!window.__gen.W.T.reviews.find(r=>r.review_id===a).cond_link", arg=a, timeout=15000)
    pg.wait_for_selector("#gshdlg", state="detached")


@pytest.mark.parametrize("vp,mobile", [((1440, 900), False), ((390, 844), True)])
def test_conflict_from_another_screen_keeps_my_choice_and_asks_to_check_the_latest(gw, br, plate_file, vp, mobile):
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    a = _new(pg, by["hole.1"], mobile)
    b = _new(pg, by["edge.x1"], mobile)
    c = _new(pg, by["top"], mobile)
    _group(pg, a, b, c, mobile)
    tid = pg.evaluate("window.__gen.W.T.target_id")
    r = _show(pg, a, mobile)
    _tab(pg, r, "cond")
    pg.click(f"{r} [data-act=sharedopen]")
    pg.wait_for_selector("#gshdlg .gshbox")
    pg.select_option("#gshmat", "copper")
    pg.click("#gshdlg [data-sd=preview]")
    pg.wait_for_selector("#gshpv")
    # 다른 화면(다른 기기와 같음)에서 먼저 알루미늄으로 바꾼다
    p2 = br.new_page(viewport={"width": 1440, "height": 900})
    p2.goto(gw[0] + f"/physics?target={tid}&project=prj-rv")
    p2.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===3", timeout=30000)
    r2 = _root(a, False) if not mobile else "#grevdetail"                                   # 첫 화면이 창으로 펼쳤으면 창, 모바일에서 만든 자료는 PC 기본(오른쪽 고정)으로 열린다
    if mobile:
        p2.click(f".grchip[data-review='{a}']")
        p2.wait_for_function("(r)=>document.getElementById('grevdetail').dataset.review===r", arg=a, timeout=10000)
    _tab(p2, r2, "cond")
    p2.click(f"{r2} [data-act=sharedopen]")
    p2.wait_for_selector("#gshdlg .gshbox")
    p2.select_option("#gshmat", "aluminum")
    p2.click("#gshdlg [data-sd=preview]")
    p2.wait_for_selector("#gshpv")
    p2.click("#gshdlg [data-sd=apply]")
    p2.wait_for_function("(a)=>window.__gen.W.T.reviews.find(r=>r.review_id===a).needs_recalc", arg=a, timeout=15000)
    # 첫 화면은 오래된 기준으로 적용하려다 거절된다: 조용히 덮어쓰지 않고 안내와 [최신 내용 확인]이 나온다
    pg.click("#gshdlg [data-sd=apply]")
    pg.wait_for_selector("#gsherr", timeout=15000)
    assert "다른 곳에서 조건을 바꿨습니다. 최신 내용을 확인해 주세요." in pg.inner_text("#gsherr") and pg.is_visible("#gshdlg [data-sd=refresh]")
    assert pg.input_value("#gshmat") == "copper" and pg.query_selector("#gshdlg [data-sd=apply]") is None      # 내 선택은 남고 낡은 미리보기로는 더 적용할 수 없다
    server_mat = pg.evaluate("fetch('/physics-api/api/target?id='+window.__gen.W.T.target_id+'&project=prj-rv').then(r=>r.json()).then(j=>j.reviews.find(r=>r.review_id==='%s').conditions.material.name)" % a)
    assert server_mat == "알루미늄"                                                                            # 서버에는 먼저 바꾼 값이 그대로
    if mobile:
        assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1") and _in_view(pg, "#gshdlg [data-sd=cancel]")
    _shot(pg, f"shared_conflict_{'m390' if mobile else 'pc'}.png")
    pg.click("#gshdlg [data-sd=refresh]")
    pg.wait_for_selector("#gshpv", timeout=15000)
    assert pg.input_value("#gshmat") == "copper"
    pg.click("#gshdlg [data-sd=apply]")
    pg.wait_for_selector("#gshdlg", state="detached", timeout=15000)
    assert _T(pg)["rv"][a]["mat"] == "구리" and _T(pg)["rv"][c]["mat"] == "강재"
    assert not errs, errs
    p2.close()


@pytest.mark.parametrize("vp,mobile", [((1440, 900), False), ((390, 844), True)])
def test_this_review_only_then_back_to_shared_changes_only_that_review(gw, br, plate_file, vp, mobile):
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    a = _new(pg, by["hole.1"], mobile)
    b = _new(pg, by["edge.x1"], mobile)
    c = _new(pg, by["top"], mobile)
    _group(pg, a, b, c, mobile)
    runs0 = _T(pg)["runs"]
    r = _show(pg, b, mobile)
    _tab(pg, r, "cond")
    pg.click(f"{r} [data-act=scopeown]")
    pg.wait_for_selector("#gshdlg .gshbox")
    pg.select_option("#gshmat", "aluminum")
    pg.click("#gshdlg [data-sd=preview]")
    pg.wait_for_selector("#gshpv")
    assert [x for x in pg.evaluate("[...document.querySelectorAll('#gshpv .gshrow')].map(e=>e.dataset.rid)")] == [b]      # 이 검토만 영향 받는다
    pg.click("#gshdlg [data-sd=cancel]")
    assert _T(pg)["rv"][b]["mat"] == "강재"
    pg.click(f"{r} [data-act=scopeown]")
    pg.wait_for_selector("#gshdlg .gshbox")
    pg.select_option("#gshmat", "aluminum")
    pg.click("#gshdlg [data-sd=preview]")
    pg.wait_for_selector("#gshpv")
    pg.click("#gshdlg [data-sd=apply]")
    pg.wait_for_function("(b)=>window.__gen.W.T.reviews.find(r=>r.review_id===b).needs_recalc", arg=b, timeout=15000)
    st = _T(pg)
    assert st["rv"][b]["link"]["override"] is True and st["rv"][b]["mat"] == "알루미늄" and st["rv"][a]["mat"] == "강재" and st["rv"][a]["recalc"] is False and st["rv"][c]["mat"] == "강재" and st["runs"] == runs0
    r = _show(pg, b, mobile)
    _tab(pg, r, "cond")
    assert "이 검토만" in pg.inner_text(f"{r} .gscopechip")
    pg.click(f"{r} [data-act=scopeshared]")
    pg.wait_for_selector("#gshdlg .gshbox")
    pg.click("#gshdlg [data-sd=preview]")
    pg.wait_for_selector("#gshpv")
    pg.click("#gshdlg [data-sd=apply]")
    pg.wait_for_function("(b)=>window.__gen.W.T.reviews.find(r=>r.review_id===b).cond_link.override===false", arg=b, timeout=15000)
    assert _T(pg)["rv"][b]["mat"] == "강재" and _T(pg)["rv"][a]["mat"] == "강재"
    assert not errs, errs

"""Physics 화면 개편(시안 P01·P02·P03)을 실제 브라우저로 확인한다. Chrome/Playwright가 없으면 건너뛴다.
관측은 화면에 연결되지 않았으므로 '연결 전' 표시와, 합성 데이터로 채운 차이 목록(테스트용)만 확인한다."""
from __future__ import annotations

import re
import threading

import pytest

from cont.view.phys3d.server import make_server

sync_api = pytest.importorskip("playwright.sync_api")

ARGS = ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
SYN = [{"id": "d1", "label": "차이 1", "where": "가운데 위치", "signed": "+0.12", "unit": "mm", "synthetic": True}]


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    srv = make_server(0, "redesign-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


def _open(p, base, size):
    try:
        b = p.chromium.launch(args=ARGS)
    except Exception as e:
        pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
    pg = b.new_page(viewport={"width": size[0], "height": size[1]})
    pg.errs = []
    pg.reqs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    pg.on("request", lambda r: pg.reqs.append(r.url))
    pg.goto(base + "/")
    try:
        pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=20000)
    except Exception:
        pytest.skip("이 환경의 브라우저에서 3D 장면을 준비하지 못했다(WebGL 없음)")
    return b, pg


@pytest.fixture()
def pg(base):
    with sync_api.sync_playwright() as p:
        b, page = _open(p, base, (1440, 900))
        yield page
        assert not page.errs, page.errs
        b.close()


def _say(page, text):
    page.fill("#chatin", text)
    page.click("#chatsend")
    page.wait_for_function("!document.getElementById('chatsend').disabled", timeout=20000)


def _solves(page):
    return len([u for u in page.reqs if "/api/beam" in u or "/api/heat" in u])


def _rect(page, sel):
    return page.evaluate("s=>{const b=document.querySelector(s).getBoundingClientRect();return [b.left,b.top,b.right,b.bottom,b.width,b.height]}", sel)


# ------------------------------------------------------------------ P01 배치
def test_three_column_layout_with_big_center_stage(pg):
    rail, stage, ai = _rect(pg, "#rail"), _rect(pg, "#stage"), _rect(pg, "aside.side")
    assert rail[2] <= stage[0] + 1 and stage[2] <= ai[0] + 1                 # 왼쪽 조건 | 가운데 3D | 오른쪽 AI
    assert stage[4] > rail[4] * 2.5 and stage[4] > ai[4] * 1.8               # 가운데가 가장 크다
    vp = _rect(pg, "#vp")
    assert vp[4] >= 640 and vp[5] >= 450                                      # 3D 작업 영역


def test_header_has_title_and_three_chips(pg):
    assert pg.inner_text("header h1") == "물리를 보다"
    assert pg.eval_on_selector_all("#addchips button", "e=>e.map(b=>b.textContent)") == ["＋ 물리", "관측 연결", "비교"]
    assert pg.eval_on_selector_all("#cases button", "e=>e.map(b=>b.textContent)") == ["보 3D", "열전달 4D"]


def test_detail_panels_default_collapsed(pg):
    for i in ("condBox", "viewBox", "runinfo", "obsPanel"):
        assert pg.get_attribute("#" + i, "open") is None, i
    assert pg.get_attribute("#graphsBox", "open") is None


def test_add_physics_menu_lists_supported_and_unconnected(pg):
    pg.click("#addphysb")
    assert pg.is_visible("#addphys") and pg.get_attribute("#addphysb", "aria-expanded") == "true"
    assert pg.is_disabled("#addphys button:disabled")
    assert "연결 전" in pg.inner_text("#addphys")
    pg.keyboard.press("Escape")
    assert not pg.is_visible("#addphys")
    pg.click("#addphysb")
    pg.click("#addphys button[data-kind=heat]")
    pg.wait_for_function("window.__phys.S.kind==='heat' && window.__phys.ready===true", timeout=20000)
    assert not pg.is_visible("#addphys")


# ------------------------------------------------------------------ 접기/펼치기
def test_rail_and_ai_fold_unfold_by_mouse_and_keyboard(pg):
    w0 = _rect(pg, "#stage")[4]
    pg.click("#railtoggle")
    assert pg.get_attribute("#railtoggle", "aria-expanded") == "false" and not pg.is_visible("#rail")
    assert _rect(pg, "#stage")[4] > w0 + 150
    pg.focus("#railtoggle")
    pg.keyboard.press("Enter")                                                # 키보드로 다시 펼침(한 번에 한 번만 전환)
    assert pg.get_attribute("#railtoggle", "aria-expanded") == "true" and pg.is_visible("#rail")
    pg.click("#aitoggle")
    assert not pg.is_visible("#chatin") and pg.get_attribute("#aitoggle", "aria-expanded") == "false"
    pg.focus("#aitoggle")
    pg.keyboard.press("Space")
    assert pg.is_visible("#chatin") and pg.get_attribute("#aitoggle", "aria-expanded") == "true"
    assert abs(_rect(pg, "#stage")[4] - w0) < 2                              # 원래 배치로 복귀


def test_folding_keeps_conversation_selection_and_inputs(pg):
    _say(pg, "가운데에 2000N을 걸어줘")
    pg.click("#evidbody .hl[data-hl=cond]")
    before = pg.evaluate("JSON.stringify([window.__phys.S.sel,window.__phys.CH.log.length,window.__phys.S.dataCond])")
    n = _solves(pg)
    pg.click("#aitoggle"); pg.click("#railtoggle"); pg.click("#aitoggle"); pg.click("#railtoggle")
    assert pg.evaluate("JSON.stringify([window.__phys.S.sel,window.__phys.CH.log.length,window.__phys.S.dataCond])") == before
    assert _solves(pg) == n                                                  # 접고 펼쳐도 계산을 다시 하지 않는다


# ------------------------------------------------------------------ 모드: 구조/물리/차이
def test_mode_switch_does_not_change_calculation_inputs(pg):
    snap = "JSON.stringify([window.__phys.S.dataCond,window.__phys.S.data.results.deflection.max_mm,window.__phys.S.dataAt])"
    before, n = pg.evaluate(snap), _solves(pg)
    pg.click("#modeSeg button[data-mode=struct]")
    assert pg.evaluate("window.__phys.S.tab") == "struct" and pg.get_attribute("#modeSeg button[data-mode=struct]", "aria-pressed") == "true"
    pg.click("#modeSeg button[data-mode=diff]")
    assert pg.evaluate("window.__phys.S.tab") == "field" and pg.is_visible("#diffchip") and pg.evaluate("document.getElementById('obsPanel').open")
    pg.click("#modeSeg button[data-mode=phys]")
    assert not pg.is_visible("#diffchip") and pg.get_attribute("#modeSeg button[data-mode=phys]", "aria-pressed") == "true"
    assert pg.evaluate(snap) == before and _solves(pg) == n


def test_mode_buttons_have_one_pressed_state_and_keyboard_focus(pg):
    pg.focus("#modeSeg button[data-mode=struct]")
    pg.keyboard.press("Enter")
    assert pg.eval_on_selector_all("#modeSeg button", "e=>e.map(b=>b.getAttribute('aria-pressed'))") == ["true", "false", "false"]
    assert pg.evaluate("getComputedStyle(document.activeElement).outlineStyle") != "none"


def test_view_manipulation_leaves_calc_inputs_unchanged(pg):
    snap = "JSON.stringify([window.__phys.S.dataCond,window.__phys.S.data.results.deflection.max_mm])"
    before, n = pg.evaluate(snap), _solves(pg)
    pg.select_option("#camSel", "top")
    pg.click("#fitbtn")
    pg.click("#modeSeg button[data-mode=struct]")
    pg.click("#tabs button[data-tab=section]")
    pg.click("#cmpbtn")
    assert pg.evaluate(snap) == before and _solves(pg) == n


# ------------------------------------------------------------------ 관측과 예측
def test_obs_panel_states_not_connected_and_two_separate_legends(pg):
    pg.click("#cmpbtn")
    assert pg.evaluate("document.getElementById('obsPanel').open")
    t = pg.inner_text("#obsPanel")
    assert "연결 전" in t and "관측 − 예측" in t and "물리식 잔차" in t
    assert pg.is_disabled("#obsconnect") and pg.is_disabled("#hypbtn")
    assert pg.locator("#lg_diff").count() == 1 and pg.locator("#lg_res").count() == 1
    assert "별개" in pg.inner_text("#lg_res") and "부호" in pg.inner_text("#lg_diff")
    assert pg.inner_text("#diffempty").startswith("연결된 관측이 없어")
    assert not re.search(r"가짜|fake|dummy", pg.inner_text("body"), re.I)
    pg.click("#obsbtn")                                                       # 관측 연결 칩은 같은 패널을 연다
    assert pg.evaluate("document.getElementById('obsPanel').open")


def test_obs_panel_keeps_prediction_graphs(pg):
    pg.click("#cmpbtn")
    pg.click("#graphsBox > summary")
    assert pg.is_visible("#g1") and pg.evaluate("document.getElementById('g1').innerHTML.length") > 50


# ------------------------------------------------------------------ P02 숨은 물리
def test_hidden_physics_hypotheses_labeled_and_no_certainty(pg):
    pg.evaluate("window.__physUi.setDifferences(%s)" % __import__("json").dumps(SYN))
    pg.click("#cmpbtn")
    assert pg.is_disabled("#hypbtn")                                          # 차이를 고르기 전에는 쓸 수 없다
    assert "합성 데이터" in pg.inner_text("#difflist")
    pg.click("#difflist .diffitem")
    assert not pg.is_disabled("#hypbtn")
    pg.click("#hypbtn")
    assert pg.is_visible("#hypPanel")
    items = pg.eval_on_selector_all("#hyplist li", "e=>e.map(x=>x.innerText)")
    assert len(items) >= 3 and all("가설" in i and "확인 방법" in i for i in items)
    shown = pg.inner_text("#hypPanel")
    assert not re.search(r"\d\s*%|확률|원인은|원인입니다|확실", shown)
    assert "확정된 것이 아니" in shown and "테스트용 응답" in shown
    pg.click("#hypclose")
    assert not pg.is_visible("#hypPanel")


# ------------------------------------------------------------------ P03 변경안
def _select_load(pg):
    _say(pg, "가운데에 2000N을 걸어줘")
    pg.click("#evidbody .hl[data-hl=cond]")
    pg.wait_for_function("!document.getElementById('planBox').hidden", timeout=5000)


def _load(pg):
    return pg.evaluate("window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N")


def test_plan_hidden_without_selection_and_preview_leaves_original_unchanged(pg):
    assert pg.is_hidden("#planBox")
    _select_load(pg)
    assert "2000" in pg.inner_text("#plancur")
    snap = "JSON.stringify([window.__phys.S.dataCond,window.__phys.S.dataAt,window.__phys.CH.log.length,document.getElementById('msgs').children.length])"
    before, n = pg.evaluate(snap), _solves(pg)
    pg.fill("#planin", "3500")
    t = pg.inner_text("#planprev")
    assert "미리보기" in t and "2000" in t and "3500" in t and "1.75배" in t and "아직 적용하지 않았습니다" in t
    assert _load(pg) == 2000 and pg.evaluate(snap) == before and _solves(pg) == n   # 원본·계산·대화 모두 그대로
    assert not pg.is_disabled("#planapply")
    pg.click("#plancancel")
    assert pg.input_value("#planin") == "" and pg.is_disabled("#planapply")


def test_plan_apply_goes_through_chat_once_then_shows_recalc_and_done(pg):
    _select_load(pg)
    u0 = pg.evaluate("document.querySelectorAll('#msgs .m.u').length")
    pg.fill("#planin", "3500")
    pg.focus("#planin")
    pg.keyboard.press("Enter")                                               # Enter 한 번 = 적용 한 번
    pg.wait_for_function("window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N===3500", timeout=20000)
    assert pg.evaluate("document.querySelectorAll('#msgs .m.u').length") == u0 + 1
    pg.wait_for_function("document.getElementById('plannote').textContent.includes('반영됨')", timeout=10000)
    assert pg.is_disabled("#planapply")                                      # 적용한 변경안은 다시 적용되지 않는다


def test_plan_shows_recalc_needed_before_result_arrives(pg):
    _select_load(pg)
    pg.fill("#planin", "3500")
    pg.evaluate("window.__phys.S.__hold=1")
    pg.route("**/api/beam**", lambda r: (pg.wait_for_timeout(1500), r.continue_()))
    pg.click("#planapply")
    pg.wait_for_function("document.getElementById('plannote').textContent.includes('재계산 필요')", timeout=5000)
    assert pg.get_attribute("#plannote", "data-state") == "need"


def test_plan_undo_is_disabled_with_reason(pg):
    _select_load(pg)
    assert pg.is_disabled("#planundo")
    assert "연결 전" in pg.inner_text("#planundowhy")


def test_plan_refuses_stale_preview_when_current_value_changed(pg):
    _select_load(pg)
    pg.fill("#planin", "3000")
    pg.evaluate("const e=document.getElementById('c_load_n');e.value=2500;e.dispatchEvent(new Event('change'))")   # 미리본 뒤에 현재 값이 바뀜
    pg.wait_for_function("window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N===2500", timeout=20000)
    u0 = pg.evaluate("document.querySelectorAll('#msgs .m.u').length")
    pg.evaluate("window.__physUi.applyPlan()")
    assert pg.evaluate("document.querySelectorAll('#msgs .m.u').length") == u0
    assert _load(pg) == 2500
    assert "적용하지 않았습니다" in pg.inner_text("#planprev") or pg.input_value("#planin") == ""


def test_plan_for_unsupported_target_does_not_offer_apply(pg):
    pg.evaluate("window.__phys.onPick({part:1,p:[0,0,0]},{clientX:0,clientY:0})")  # 보 본체
    pg.wait_for_function("!document.getElementById('planBox').hidden", timeout=5000)
    assert pg.is_disabled("#planapply") or "아직 만들 수 없습니다" in pg.inner_text("#planprev") or "현재" in pg.inner_text("#plangrid")


# ------------------------------------------------------------------ 채팅 Enter 규칙은 그대로
def test_chat_enter_sends_once_and_shift_enter_does_not(pg):
    u0 = pg.evaluate("document.querySelectorAll('#msgs .m.u').length")
    pg.fill("#chatin", "지금 하중이 얼마야?")
    pg.focus("#chatin")
    pg.keyboard.press("Shift+Enter")
    assert pg.evaluate("document.querySelectorAll('#msgs .m.u').length") == u0
    pg.keyboard.press("Backspace")
    pg.keyboard.press("Enter")
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=20000)
    assert pg.evaluate("document.querySelectorAll('#msgs .m.u').length") == u0 + 1


# ------------------------------------------------------------------ 모바일
def test_mobile_390_no_horizontal_scroll_and_controls_reachable(base):
    with sync_api.sync_playwright() as p:
        b, page = _open(p, base, (390, 844))
        assert not page.evaluate("document.documentElement.scrollWidth>innerWidth+1")
        for sel in ("#modeSeg button[data-mode=struct]", "#railtoggle", "#aitoggle", "#addphysb", "#obsbtn", "#cmpbtn", "#chatin"):
            box = page.evaluate("s=>{const b=document.querySelector(s).getBoundingClientRect();return [b.left,b.right,b.height]}", sel)
            assert box[0] >= -1 and box[1] <= 391, (sel, box)
        for sel in ("#modeSeg button", "#addchips button", "#railtoggle", "#aitoggle"):
            hs = page.eval_on_selector_all(sel, "e=>e.map(b=>b.getBoundingClientRect().height)")
            assert min(hs) >= 40, (sel, hs)
        page.click("#cmpbtn")
        assert not page.evaluate("document.documentElement.scrollWidth>innerWidth+1")
        assert not page.errs, page.errs
        b.close()

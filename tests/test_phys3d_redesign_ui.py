"""Physics 화면 개편(시안 P01·P02·P03)을 실제 브라우저로 확인한다. Chrome/Playwright가 없으면 건너뛴다.
관측은 화면에 연결되지 않았으므로 '연결 전' 표시와, 합성 데이터로 채운 차이 목록(테스트용)만 확인한다."""
from __future__ import annotations

from phys_panel import show, edit_beam, open_more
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
    pg.goto(base + "/?example=beam")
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
    show(page, "chat")
    show(page, "chat")
    page.fill("#chatin", text)
    page.click("#chatsend")
    page.wait_for_function("!document.getElementById('chatsend').disabled", timeout=20000)


def _solves(page):
    return len([u for u in page.reqs if "/api/beam" in u or "/api/heat" in u])


def _rect(page, sel):
    return page.evaluate("s=>{const b=document.querySelector(s).getBoundingClientRect();return [b.left,b.top,b.right,b.bottom,b.width,b.height]}", sel)


# ------------------------------------------------------------------ P01 배치
def test_three_column_layout_with_big_center_stage(pg):
    stage = _rect(pg, "#stage")
    assert pg.evaluate("document.getElementById('mainGrid').dataset.aux") == "none" and not pg.is_visible("aside.side") and not pg.is_visible("#rail")   # 기본: 보조 패널 닫힘
    vp = _rect(pg, "#vp")
    assert vp[4] >= 900 and vp[5] >= 450                                      # 3D 작업 영역이 가장 넓다
    pg.click("#aitoggle")
    ai = _rect(pg, "aside.side"); st2 = _rect(pg, "#stage")
    assert st2[2] <= ai[0] + 1 and st2[4] > ai[4] * 1.8 and st2[4] < stage[4]   # 열면 장면 | 오른쪽 패널


def test_header_has_title_and_three_chips(pg):
    assert pg.inner_text("#wh_title") in ("물리 검토", "보 3D 해석", "열판 해석")
    assert pg.eval_on_selector_all("#addchips button", "e=>e.map(b=>b.textContent)") == ["＋ 물리", "관측 연결", "비교"]
    assert pg.eval_on_selector_all("#cases button", "e=>e.map(b=>b.textContent)") == ["보 3D", "열전달 4D"]


def test_detail_panels_default_collapsed(pg):
    for i in ("condBox", "viewBox", "runinfo", "obsPanel"):
        assert pg.get_attribute("#" + i, "open") is None, i
    assert pg.get_attribute("#graphsBox", "open") is None


def test_add_physics_menu_lists_supported_and_unconnected(pg):
    open_more(pg)
    pg.click("#addphysb")
    assert pg.is_visible("#addphys") and pg.get_attribute("#addphysb", "aria-expanded") == "true"
    assert pg.is_disabled("#addphys button:disabled")
    assert "연결 전" in pg.inner_text("#addphys")
    pg.keyboard.press("Escape")
    assert not pg.is_visible("#addphys")
    open_more(pg)
    pg.click("#addphysb")
    pg.click("#addphys button[data-kind=heat]")
    pg.wait_for_function("window.__phys.S.kind==='heat' && window.__phys.ready===true", timeout=20000)
    assert not pg.is_visible("#addphys")


# ------------------------------------------------------------------ 접기/펼치기
def test_aux_panel_is_single_and_switches_by_mouse_and_keyboard(pg):
    # 기본: 큰 장면만(보조 패널 닫힘). 하나를 열면 한 번에 하나만 보이고, 같은 탭을 다시 누르면 닫혀 장면이 전체 폭을 쓴다
    assert pg.evaluate("document.getElementById('mainGrid').dataset.aux") == "none" and not pg.is_visible("#chatin")
    pg.click("#aitoggle")
    assert pg.evaluate("document.getElementById('mainGrid').dataset.aux") == "chat"
    assert pg.is_visible("#chatin") and not pg.is_visible("#rail") and not pg.is_visible("#evid")
    w0 = _rect(pg, "#stage")[4]
    pg.click("#railtoggle")
    assert pg.get_attribute("#railtoggle", "aria-pressed") == "true" and pg.get_attribute("#aitoggle", "aria-pressed") == "false"
    assert pg.is_visible("#rail") and not pg.is_visible("#chatin") and not pg.is_visible("#evid")      # 한 번에 하나만 보인다
    pg.focus("#evtoggle")
    pg.keyboard.press("Enter")                                                # 키보드로 전환
    assert pg.is_visible("#evid") and not pg.is_visible("#rail") and not pg.is_visible("#chatin")
    pg.click("#evtoggle")                                                     # 같은 탭 다시: 닫힘
    assert pg.evaluate("document.getElementById('mainGrid').dataset.aux") == "none"
    assert not pg.is_visible("#rail") and not pg.is_visible("#chatin") and not pg.is_visible("#evid")
    assert _rect(pg, "#stage")[4] > w0 + 150                                  # 장면이 넓어진다
    pg.focus("#aitoggle")
    pg.keyboard.press("Space")
    assert pg.is_visible("#chatin") and pg.get_attribute("#aitoggle", "aria-expanded") == "true"
    assert abs(_rect(pg, "#stage")[4] - w0) < 2                              # 원래 배치로 복귀


def test_folding_keeps_conversation_selection_and_inputs(pg):
    _say(pg, "가운데에 2000N을 걸어줘")
    show(pg, "evid")
    pg.click("#evidbody .hl[data-hl=cond]")
    before = pg.evaluate("JSON.stringify([window.__phys.S.sel,window.__phys.CH.log.length,window.__phys.S.dataCond])")
    n = _solves(pg)
    pg.click("#railtoggle"); pg.click("#evtoggle"); pg.click("#aitoggle"); pg.click("#railtoggle"); pg.click("#aitoggle")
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
    open_more(pg)
    pg.click("#cmpbtn")
    assert pg.evaluate(snap) == before and _solves(pg) == n


# ------------------------------------------------------------------ 관측과 예측
def test_obs_panel_states_not_connected_and_two_separate_legends(pg):
    open_more(pg)
    pg.click("#cmpbtn")
    assert pg.evaluate("document.getElementById('obsPanel').open")
    t = pg.inner_text("#obsPanel")
    assert "연결 전" in t and "관측 − 예측" in t and "물리식 잔차" in t
    assert pg.is_disabled("#obsconnect") and pg.is_disabled("#hypbtn")
    assert pg.locator("#lg_diff").count() == 1 and pg.locator("#lg_res").count() == 1
    assert "별개" in pg.inner_text("#lg_res") and "부호" in pg.inner_text("#lg_diff")
    assert pg.inner_text("#diffempty").startswith("연결된 관측이 없어")
    assert not re.search(r"가짜|fake|dummy", pg.inner_text("body"), re.I)
    open_more(pg)
    pg.click("#obsbtn")                                                       # 관측 연결 칩은 같은 패널을 연다
    assert pg.evaluate("document.getElementById('obsPanel').open")


def test_obs_panel_keeps_prediction_graphs(pg):
    open_more(pg)
    pg.click("#cmpbtn")
    pg.click("#graphsBox > summary")
    assert pg.is_visible("#g1") and pg.evaluate("document.getElementById('g1').innerHTML.length") > 50


# ------------------------------------------------------------------ P02 숨은 물리
def test_hidden_physics_hypotheses_labeled_and_no_certainty(pg):
    pg.evaluate("window.__physUi.setDifferences(%s)" % __import__("json").dumps(SYN))
    open_more(pg)
    pg.click("#cmpbtn")
    assert pg.is_disabled("#hypbtn")                                          # 차이를 고르기 전에는 쓸 수 없다
    assert "합성 데이터" in pg.inner_text("#difflist")
    pg.click("#difflist .diffitem")
    assert not pg.is_disabled("#hypbtn")
    pg.click("#hypbtn")
    show(pg, "evid")                                                          # 가설 후보는 근거 패널에 열린다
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
    show(pg, "evid")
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
    assert "미리보기" in t and "2000" in t and "3500" in t and "1.75배" in t and "아직 요청하지 않았습니다" in t
    assert _load(pg) == 2000 and pg.evaluate(snap) == before and _solves(pg) == n   # 원본·계산·대화 모두 그대로
    assert not pg.is_disabled("#planapply")
    pg.click("#plancancel")
    assert pg.input_value("#planin") == "" and pg.is_disabled("#planapply")


def _phase(pg):
    return pg.evaluate("document.getElementById('planstages').hidden?null:document.getElementById('planstages').dataset.phase")


def _cur_stage(pg):
    return pg.evaluate("(document.querySelector('#planstages li[aria-current=step]')||{}).textContent||null")


def _wait_phase(pg, ph, timeout=15000):
    pg.wait_for_function("p=>!document.getElementById('planstages').hidden&&document.getElementById('planstages').dataset.phase===p", arg=ph, timeout=timeout)


def _plan_ready(pg, v="3500"):
    _select_load(pg)
    pg.fill("#planin", v)
    pg.focus("#planin")


def test_plan_apply_goes_through_chat_once_and_completes_by_request_id(pg):
    _plan_ready(pg)
    bodies, resp = [], []
    pg.on("request", lambda r: bodies.append(r.post_data) if r.url.endswith("/api/chat") else None)
    pg.on("response", lambda r: resp.append(r) if r.url.endswith("/api/chat") else None)
    u0 = pg.evaluate("document.querySelectorAll('#msgs .m.u').length")
    pg.keyboard.press("Enter")                                               # Enter 한 번 = 요청 한 번
    _wait_phase(pg, "done")
    assert pg.evaluate("document.querySelectorAll('#msgs .m.u').length") == u0 + 1 and len(bodies) == 1
    import json
    rid = json.loads(bodies[0])["req"]["request_id"]
    assert rid.startswith("plan-") and resp[0].json()["request_id"] == rid   # 서버가 같은 요청 ID를 돌려준다
    t = pg.inner_text("#plannote")
    assert "계산 완료" in t and "2000 → 3500 N" in t and "이 요청의 결과와 일치" in t and "재계산 필요" not in t
    assert _cur_stage(pg) == "계산 완료" and _load(pg) == 3500
    assert pg.is_disabled("#planapply") and pg.input_value("#planin") == ""   # 끝난 변경안은 다시 보내지지 않는다
    pg.focus("#planin")
    pg.keyboard.press("Enter")
    assert len(bodies) == 1


def test_plan_stages_are_shown_in_order_while_waiting_for_the_server(pg):
    _plan_ready(pg)
    held = []
    pg.route("**/api/chat", lambda r: held.append(r) if len(held) == 0 else r.continue_())
    pg.click("#planapply")
    pg.wait_for_function("window.__physUi.reqActive()", timeout=5000)
    pg.wait_for_function("document.getElementById('planstages').dataset.phase==='accepted'", timeout=5000)
    assert _cur_stage(pg) == "요청 접수" and "서버 응답을 기다리는 중" in pg.inner_text("#plannote")
    assert pg.is_disabled("#planapply") and _load(pg) == 2000                 # 응답 전: 값도 결과도 이전 그대로, 버튼은 한 번만
    pg.evaluate("window.__physUi.applyPlan()")                                # 진행 중 두 번째 요청은 만들어지지 않는다
    pg.wait_for_timeout(300)
    assert len(held) == 1
    held[0].continue_()
    _wait_phase(pg, "done")
    assert _load(pg) == 3500 and "계산 완료" in pg.inner_text("#plannote")


def test_plan_server_409_keeps_original_and_shows_rejected(pg):
    _plan_ready(pg)
    pg.evaluate("window.__phys.CH.rseq=-1")                                    # 서버가 낡은 요청 순번(0)으로 보고 거절하게 한다(실제 409)
    pg.keyboard.press("Enter")
    _wait_phase(pg, "rejected")
    assert _cur_stage(pg) == "거절·실패" and "거절·실패" in pg.inner_text("#plannote")
    assert "계산 완료" not in pg.inner_text("#plannote")
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=20000)
    assert _load(pg) == 2000                                                  # 원본 그대로
    assert pg.input_value("#planin") == "3500" and not pg.is_disabled("#planapply")   # 변경안은 남고 다시 요청할 수 있다


def test_plan_server_refusal_and_connection_failure_do_not_complete(pg):
    _plan_ready(pg)
    pg.route("**/api/chat", lambda r: r.abort())
    pg.keyboard.press("Enter")
    _wait_phase(pg, "failed")
    assert "완료로" not in pg.inner_text("#plannote") or "확인되지 않았습니다" in pg.inner_text("#plannote")
    assert _cur_stage(pg) == "거절·실패" and _load(pg) == 2000 and pg.input_value("#planin") == "3500"
    pg.unroute("**/api/chat")
    import json

    def refuse(route):
        rid = json.loads(route.request.post_data)["req"]["request_id"]
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": False, "reply": "이 값은 허용 범위를 벗어나 적용하지 않았습니다.", "engine": {"label": "t"}, "request_id": rid, "changes": []}))
    pg.route("**/api/chat", refuse)
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=20000)
    pg.click("#planapply")
    _wait_phase(pg, "rejected")
    assert "허용 범위를 벗어나" in pg.inner_text("#plannote") and _load(pg) == 2000


def test_plan_not_completed_by_other_request_or_other_computation(pg):
    _plan_ready(pg)
    held = []
    pg.route("**/api/chat", lambda r: held.append(r) if len(held) == 0 else r.continue_())
    pg.click("#planapply")
    pg.wait_for_function("document.getElementById('planstages').dataset.phase==='accepted'", timeout=5000)
    # (1) 다른 요청 ID의 완료 사건
    pg.evaluate("document.dispatchEvent(new CustomEvent('phys-chat',{detail:{rid:'other-1',phase:'applied',echo:'other-1',ok:true,has_payload:true,result_id:'x'}}))")
    assert _phase(pg) == "accepted"
    # (2) 같은 화면의 다른 계산(슬라이더 값 변경)이 새 결과를 만들어도 이 요청은 끝나지 않는다
    at0 = pg.evaluate("window.__phys.S.dataAt")
    edit_beam(pg, 2500)
    pg.wait_for_function("a=>window.__phys.S.dataAt!==a", arg=at0, timeout=20000)
    pg.wait_for_timeout(800)
    assert _phase(pg) == "accepted" and "계산 완료" not in pg.inner_text("#plannote")
    held[0].continue_()
    pg.wait_for_function("window.__physUi&&!window.__physUi.reqActive()", timeout=20000)
    ph = _phase(pg)
    assert ph in ("done", "rejected", "unconfirmed", "stale")
    if ph == "done":                                                          # 완료라면 이 요청의 값·결과가 실제로 일치해야 한다
        assert _load(pg) == 3500


def test_plan_without_payload_waits_in_calc_and_never_reports_done(pg):
    _plan_ready(pg)
    import json

    def noresult(route):
        rid = json.loads(route.request.post_data)["req"]["request_id"]
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "reply": "적용: 테스트용 응답", "engine": {"label": "t"}, "request_id": rid, "changes": [], "kind": "beam"}))
    pg.route("**/api/chat", noresult)
    pg.click("#planapply")
    _wait_phase(pg, "calc")
    pg.wait_for_timeout(1200)
    assert _phase(pg) == "calc" and _load(pg) == 2000 and "계산 완료" not in pg.inner_text("#plannote")   # 결과가 안 왔으면 '반영됨'이 되지 않는다
    assert _cur_stage(pg) == "계산 중"


def test_plan_undo_is_disabled_with_reason(pg):
    _select_load(pg)
    assert pg.is_disabled("#planundo")
    assert "연결 전" in pg.inner_text("#planundowhy")


def test_plan_refuses_stale_preview_when_current_value_changed(pg):
    _select_load(pg)
    pg.fill("#planin", "3000")
    edit_beam(pg, 2500)   # 미리본 뒤에 현재 값이 바뀜
    pg.wait_for_function("window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N===2500", timeout=20000)
    u0 = pg.evaluate("document.querySelectorAll('#msgs .m.u').length")
    pg.evaluate("window.__physUi.applyPlan()")
    assert pg.evaluate("document.querySelectorAll('#msgs .m.u').length") == u0
    assert _load(pg) == 2500
    assert "요청하지 않았습니다" in pg.inner_text("#planprev") or pg.input_value("#planin") == ""


def test_plan_for_unsupported_target_does_not_offer_apply(pg):
    pg.evaluate("window.__phys.onPick({part:1,p:[0,0,0]},{clientX:0,clientY:0})")  # 보 본체
    pg.wait_for_function("!document.getElementById('planBox').hidden", timeout=5000)
    assert pg.is_disabled("#planapply") or "아직 만들 수 없습니다" in pg.inner_text("#planprev") or "현재" in pg.inner_text("#plangrid")


# ------------------------------------------------------------------ 채팅 Enter 규칙은 그대로
def test_chat_enter_sends_once_and_shift_enter_does_not(pg):
    u0 = pg.evaluate("document.querySelectorAll('#msgs .m.u').length")
    show(pg, "chat")
    show(pg, "chat")
    pg.fill("#chatin", "지금 하중이 얼마야?")
    show(pg, "chat")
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
        open_more(page)                                                                # 더보기를 열어야 ＋ 물리·관측 연결·비교에 닿는다(작업 헤더 정리)
        for sel in ("#modeSeg button[data-mode=struct]", "#railtoggle", "#aitoggle", "#addphysb", "#obsbtn", "#cmpbtn", "#chatin"):
            # 한 줄 도구줄은 가로로 밀어 닿는다: 사용자가 밀어서 보이게 한 뒤 화면 안에 들어오는지 본다
            box = page.evaluate("s=>{const e=document.querySelector(s);e.scrollIntoView({block:'nearest',inline:'center'});const b=e.getBoundingClientRect();return [b.left,b.right,b.height]}", sel)
            assert box[0] >= -1 and box[1] <= 391, (sel, box)
            assert not page.evaluate("document.documentElement.scrollWidth>innerWidth+1"), sel
        for sel in ("#modeSeg button", "#addchips button", "#railtoggle", "#aitoggle"):
            hs = page.eval_on_selector_all(sel, "e=>e.map(b=>b.getBoundingClientRect().height)")
            assert min(hs) >= 40, (sel, hs)
        open_more(page)
        page.click("#cmpbtn")
        assert not page.evaluate("document.documentElement.scrollWidth>innerWidth+1")
        assert not page.errs, page.errs
        b.close()


def test_mobile_390_plan_box_and_chat_input_reachable(base):
    with sync_api.sync_playwright() as p:
        b, page = _open(p, base, (390, 844))
        _select_load(page)
        page.fill("#planin", "3500")
        for sel in ("#planin", "#planapply", "#plancancel", "#planundo", "#chatin", "#chatsend"):
            show(page, "chat" if sel.startswith("#chat") else "evid")           # 모바일도 보조 패널은 하나씩: 근거(계획)·대화를 탭으로 전환
            page.locator(sel).scroll_into_view_if_needed()
            box = page.evaluate("s=>{const e=document.querySelector(s),b=e.getBoundingClientRect(),m=document.elementFromPoint(b.left+b.width/2,b.top+b.height/2);return [b.left,b.right,b.top,innerHeight,m===e||e.contains(m)]}", sel)
            assert box[0] >= -1 and box[1] <= 391 and 0 <= box[2] < box[3] and box[4], (sel, box)   # 화면 안에 들어오고 다른 요소에 가려지지 않는다
        show(page, "evid")
        page.locator("#planapply").scroll_into_view_if_needed()
        page.click("#planapply")
        _wait_phase(page, "done")
        page.locator("#plannote").scroll_into_view_if_needed()
        assert page.is_visible("#plannote") and not page.evaluate("document.documentElement.scrollWidth>innerWidth+1")
        show(page, "chat")
        show(page, "chat")
        page.fill("#chatin", "지금 하중이 얼마야?")                          # 입력창은 모바일에서도 쓸 수 있다
        assert page.input_value("#chatin") == "지금 하중이 얼마야?"
        assert not page.errs, page.errs
        b.close()


def test_play_button_is_reachable_only_for_time_results_and_toggles(pg):
    assert pg.is_hidden("#timebar")                                           # 보(정적 해석)에는 시간 재생이 없다
    pg.click('#cases button[data-kind="heat"]')
    pg.wait_for_function("window.__phys.S.kind==='heat'&&window.__phys.S.data&&window.__phys.S.data.time", timeout=30000)
    pg.wait_for_function("!document.getElementById('timebar').hidden", timeout=10000)
    assert pg.is_visible("#play") and pg.get_attribute("#play", "aria-pressed") == "false"
    pg.click("#play")
    assert pg.get_attribute("#play", "aria-pressed") == "true" and pg.inner_text("#play") == "정지"
    pg.click("#play")
    assert pg.get_attribute("#play", "aria-pressed") == "false"


def test_plan_not_done_when_response_has_no_payload_even_if_other_result_appears(pg):
    """V61-02: 결과 없는 응답은 다른 계산이 만든 '이전과 다른 결과 ID'가 화면에 떠도 완료가 되지 않는다."""
    _plan_ready(pg)
    import json

    def noresult(route):
        rid = json.loads(route.request.post_data)["req"]["request_id"]
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "reply": "적용: 테스트용 응답", "engine": {"label": "t"}, "request_id": rid, "changes": [], "kind": "beam", "geom_version": "v-test"}))
    pg.route("**/api/chat", noresult)
    pg.click("#planapply")
    _wait_phase(pg, "calc")
    at0 = pg.evaluate("window.__phys.S.dataAt")
    edit_beam(pg, 2500)   # 다른 계산이 새 결과 ID를 만든다
    pg.wait_for_function("a=>window.__phys.S.dataAt!==a", arg=at0, timeout=20000)
    pg.wait_for_timeout(1200)
    assert _phase(pg) != "done" and "계산 완료" not in pg.inner_text("#plannote")


def test_plan_not_done_when_response_lacks_revision(pg):
    """V61-02: 응답에 기준 개정(geom_version)이 없으면 결과 ID가 맞아도 완료로 올리지 않는다."""
    _plan_ready(pg)
    import json

    def norev(route):
        resp = route.fetch()
        body = json.loads(resp.text())
        body.pop("geom_version", None)
        route.fulfill(response=resp, body=json.dumps(body))
    pg.route("**/api/chat", norev)
    pg.click("#planapply")
    pg.wait_for_function("window.__physUi&&!window.__physUi.reqActive()", timeout=45000)
    assert _phase(pg) != "done" and "계산 완료" not in pg.inner_text("#plannote")

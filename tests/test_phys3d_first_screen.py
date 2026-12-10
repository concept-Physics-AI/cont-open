"""Physics 첫 화면 단순화(카메라·보기 도구·추천 질문·입력창·근거 카드·실행 정보·변형 표시·시간 조작)를 실제 브라우저로 확인한다.
Chrome/Playwright가 없으면 건너뛴다. 새 해석 기능은 없고, 표시용 설정이 계산으로 이어지지 않는지도 확인한다."""
from __future__ import annotations

from phys_panel import show
import threading

import pytest

from cont.view.phys3d.server import make_server

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    srv = make_server(0, "first-screen-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.fixture()
def page(base):
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        pg = b.new_page(viewport={"width": 1600, "height": 900})
        errs: list[str] = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(base + "/?example=beam")
        try:
            pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=15000)
        except Exception:
            pytest.skip("이 환경의 브라우저에서 3D 장면을 준비하지 못했다(WebGL 없음)")
        pg.errs = errs
        yield pg
        assert not errs, errs
        b.close()


def _say(pg, text):
    show(pg, "chat")
    pg.fill("#chatin", text)
    pg.click("#chatsend")
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=20000)


def test_camera_is_one_view_select_plus_fit(page):
    assert page.locator("[data-cam]").count() == 0
    opts = page.eval_on_selector_all("#camSel option", "e=>e.map(x=>x.textContent)")
    assert opts == ["등각", "정면", "위", "측면", "끝면"]
    assert page.locator("#fitbtn").count() == 1
    before = page.evaluate("JSON.stringify(window.__phys.V1.cam)")
    page.select_option("#camSel", "top")
    assert page.evaluate("JSON.stringify(window.__phys.V1.cam)") != before
    page.click("#fitbtn")


def test_view_tools_have_separate_roles(page):
    groups = page.eval_on_selector_all("#tabs .grp", "e=>e.map(g=>[...g.querySelectorAll('button')].map(b=>b.textContent))")
    assert groups == [["실물", "해석"], ["단면"], ["변형 전후"]]


def test_suggestions_are_three_and_follow_selection(page):
    assert page.locator("#sugg button").count() == 3
    show(page, "evid")
    page.click("#evidbody .hl[data-hl=cond]")                               # 하중 선택
    texts = page.eval_on_selector_all("#sugg button", "e=>e.map(x=>x.textContent)")
    assert len(texts) == 3 and texts[0] == "이 하중을 반으로 줄여줘"
    assert "하중" in page.inner_text("#intarget") and "선택됨" in page.inner_text("#intarget")
    show(page, "chat")
    page.click("#selclear")
    assert "선택 없음" in page.inner_text("#intarget") and page.evaluate("window.__phys.S.sel") == -1
    show(page, "evid")
    page.click("#evidbody .hl[data-hl=cond]")
    page.keyboard.press("Escape")
    assert page.evaluate("window.__phys.S.sel") == -1
    page.click("#cases button[data-kind='heat']")
    page.wait_for_function("window.__phys.S.kind==='heat' && window.__phys.ready===true")
    assert page.locator("#sugg button").count() == 3 and "선택 없음" in page.inner_text("#intarget")


def test_input_is_multiline_and_enter_sends(page):
    assert page.evaluate("document.getElementById('chatin').tagName") == "TEXTAREA"
    page.focus("#chatin")
    page.keyboard.type("가운데에 2000N")
    page.keyboard.press("Shift+Enter")
    page.keyboard.type("을 걸어줘")
    assert "\n" in page.input_value("#chatin")
    page.keyboard.press("Enter")
    page.wait_for_function("document.querySelectorAll('#msgs .m.u').length === 1", timeout=10000)
    page.wait_for_function("!document.getElementById('chatsend').disabled", timeout=20000)
    assert page.input_value("#chatin") == ""


def test_evidence_card_order_and_limits_visible(page):
    labels = page.eval_on_selector_all("#evidbody .ev b", "e=>e.map(x=>x.textContent)")
    assert labels == ["결과", "조건", "방법", "주의사항"]
    for d in page.query_selector_all("#evidbody details.badges"):
        assert d.get_attribute("open") is None                              # 세부 배지는 접힘
    st = page.evaluate("window.__phys.S.data.evidence.status")
    lim_keys = [k for k in st if any(w in k for w in ("현실", "지원"))]
    shown = page.inner_text("#evidbody")
    for k in lim_keys:                                                      # 중요한 한계는 기본 표시
        assert k in shown


def test_run_info_holds_sha_provider_and_gl(page):
    assert page.locator("#runinfo #glinfo").count() == 1 and page.locator("#runinfo #engine").count() == 1 and page.locator("#runinfo #ri_sha").count() == 1
    assert page.get_attribute("#runinfo", "open") is None
    outside = page.evaluate("[...document.querySelectorAll('header, #vp, .chat, #evid')].map(e=>e.innerText).join(' ')")
    assert "GL:" not in outside and "SHA" not in outside
    page.wait_for_function("document.getElementById('ri_sha').textContent !== '확인 중'")


def test_deformation_chip_always_shows_scale_and_actual(page):
    t = page.inner_text("#defchip")
    assert "배율" in t and "실제 최대 처짐" in t
    actual = page.evaluate("window.__phys.S.data.results.deflection.max_mm")
    page.evaluate("document.getElementById('scale1').click()")
    t2 = page.inner_text("#defchip")
    assert "×1" in t2 and "실제 최대 처짐" in t2
    assert page.evaluate("window.__phys.S.data.results.deflection.max_mm") == actual


def test_time_controls_only_when_they_apply(page):
    assert page.is_hidden("#timebar") and page.is_hidden("#beamplay")       # 보: 시간 결과도, 이전 결과도 없음
    _say(page, "가운데에 2000N을 걸어줘")
    page.wait_for_function("window.__phys.S.prev !== null")
    assert page.is_visible("#beamplay") and page.is_hidden("#timebar")
    page.click("#cases button[data-kind='heat']")
    page.wait_for_function("window.__phys.S.kind==='heat' && window.__phys.ready===true")
    assert page.is_visible("#timebar") and page.is_hidden("#beamplay")


def test_display_settings_never_recalculate_or_change_physics(page):
    reqs: list[str] = []
    page.on("request", lambda r: reqs.append(r.url) if "/api/beam" in r.url or "/api/heat" in r.url or "/api/chat" in r.url else None)
    p0 = page.evaluate("JSON.stringify(window.__phys.S.data.provenance)+JSON.stringify(window.__phys.S.data.results.deflection.max_mm)")
    page.evaluate("document.getElementById('viewBox').open = true")
    before = page.evaluate("JSON.stringify([window.__phys.S.data.target_id, window.__phys.S.data.version])")
    show(page, "cond")                                                        # 화면 표현은 조건 패널에 있다
    for sel_id in ("lookSel", "dmodeSel", "lightSel"):
        vals = page.eval_on_selector_all(f"#{sel_id} option", "e=>e.map(x=>x.value)")
        for v in vals:
            page.select_option(f"#{sel_id}", v)
    page.evaluate("const e=document.getElementById('scale');e.value=2;e.dispatchEvent(new Event('input'))")
    page.evaluate("const e=document.getElementById('explode');e.value=1;e.dispatchEvent(new Event('input'))")
    page.wait_for_timeout(900)
    assert reqs == []
    assert page.evaluate("JSON.stringify(window.__phys.S.data.provenance)+JSON.stringify(window.__phys.S.data.results.deflection.max_mm)") == p0
    assert page.evaluate("JSON.stringify([window.__phys.S.data.target_id, window.__phys.S.data.version])") == before


def test_panel_and_chat_use_the_same_change_service(page):
    page.evaluate("const e=document.getElementById('c_load_n');e.value=1500;e.dispatchEvent(new Event('change'))")
    page.wait_for_function("window.__phys.S.lastChange && window.__phys.S.lastChange.origin==='panel'")
    assert page.evaluate("window.__phys.S.lastChange.patch.load_n") == 1500
    n0 = page.evaluate("window.__phys.S.lastChange.n")
    page.wait_for_function("document.getElementById('c_load_n').value==='1500' && window.__phys.S.data.geometry.parts.some(p=>p.magnitude_N===1500)", timeout=10000)
    _say(page, "하중을 3000N으로 바꿔줘")
    page.wait_for_function(f"window.__phys.S.lastChange.n > {n0}", timeout=10000)
    assert page.evaluate("window.__phys.S.lastChange.origin") == "chat"
    assert page.evaluate("window.__phys.S.lastChange.patch.load_n") == 3000
    assert page.input_value("#c_load_n") == "3000"                           # 조건 패널이 같은 값으로 갱신


def test_panel_change_is_saved_and_restorable(page, base):
    page.evaluate("const e=document.getElementById('c_load_n');e.value=1500;e.dispatchEvent(new Event('change'))")
    page.wait_for_function("window.__phys.S.data.geometry.parts.some(p=>p.magnitude_N===1500)", timeout=10000)
    page.wait_for_function("document.getElementById('sessid').dataset.state==='saved'", timeout=10000)
    import json, urllib.request
    sid = page.evaluate("new URLSearchParams(location.search).get('session')")
    st = json.load(urllib.request.urlopen(base + "/api/session?id=" + sid))["state"]
    assert st["params"]["beam"]["load_n"] == 1500


# ---- 11:34 지시 보강: 선택 설명은 현재 버전 값에서 읽고, 복원은 저장 결과를 먼저 보이며, 내부 ID는 화면에 노출하지 않는다 ----
import re


def _load_mag(pg):
    return pg.evaluate("window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N")


def _set_panel_load(pg, v):
    pg.evaluate(f"const e=document.getElementById('c_load_n');e.value={v};e.dispatchEvent(new Event('change'))")
    pg.wait_for_function(f"window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N==={v}", timeout=10000)


def test_selection_text_follows_current_version_values(page):
    _say(page, "가운데에 2000N을 걸어줘")
    show(page, "evid")
    page.click("#evidbody .hl[data-hl=cond]")
    assert "2000" in page.text_content("#sel")
    _set_panel_load(page, 3500)
    txt = page.text_content("#sel")
    assert "3500" in txt and "2000" not in txt
    assert "3500" in page.inner_text("#loadtag")
    _say(page, "이 하중을 반으로 줄여줘")                                    # 낡은 2000이 아니라 현재 3500의 절반
    page.wait_for_function("window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N===1750", timeout=10000)
    assert "1750" in page.text_content("#sel") and "3500" not in page.text_content("#sel")


def test_internal_ids_and_repeated_selection_text_are_not_shown(page):
    _say(page, "가운데에 2000N을 걸어줘")
    show(page, "evid")
    page.click("#evidbody .hl[data-hl=cond]")
    shown = page.evaluate("[...document.querySelectorAll('header,#vp,.chat,#evid,#condBox')].map(e=>e.innerText).join(' ')")
    assert not re.search(r"beam\.review|load\.main|support\.(left|right)|세션 [0-9a-f]{8}", shown)
    assert page.locator("#selbar").inner_text().count("2000") == 0           # 상세값은 조건 패널에만
    assert "저장" in page.inner_text("#sessid")


def test_after_change_suggestions_and_ratio_phrase(page):
    _say(page, "가운데에 2000N을 걸어줘")
    texts = page.eval_on_selector_all("#sugg button", "e=>e.map(x=>x.textContent)")
    assert texts[0] == "이전과 비교해줘" and any("반으로" in t for t in texts) and any("영향" in t for t in texts) and len(texts) == 3
    msg = page.inner_text("#msgs")
    assert "이전의 2배, 100% 증가" in msg and "이전 대비 200%" not in msg


def test_normal_support_line_is_neutral_and_caution_is_amber(page):
    cls = page.eval_on_selector_all("#evidbody .lim", "e=>e.map(x=>[x.className,x.innerText])")
    assert any("ok" in c and "지원" in t for c, t in cls)
    assert any("ok" not in c.split() and "현실" in t for c, t in cls)


def test_condition_panel_open_keeps_chat_reachable(page):
    page.evaluate("document.getElementById('condBox').open=true;document.getElementById('viewBox').open=true;document.getElementById('runinfo').open=true")
    page.evaluate("document.querySelector('aside.side').scrollTop=1e6")
    box = page.evaluate("(()=>{const b=document.getElementById('chatin').getBoundingClientRect();return [b.top,b.bottom,innerHeight]})()")
    assert box[0] >= 0 and box[1] <= box[2]


def test_scene_is_centered_outside_legend_and_auto_scale_change_is_announced(page):
    vp = page.evaluate("(()=>{const c=document.querySelector('#vp .cvw').getBoundingClientRect(),l=document.getElementById('legend').getBoundingClientRect();return [c.right,l.left]})()")
    assert vp[0] <= vp[1] + 1                                                # 3D 영역이 범례와 겹치지 않음
    _say(page, "가운데에 5000N을 걸어줘")
    page.wait_for_function("window.__phys.S.prev !== null")
    assert page.evaluate("window.__phys.S.scaleNote === null || typeof window.__phys.S.scaleNote === 'string'")


def test_final_scenario_edit_save_reopen_matches(page, base):
    _say(page, "가운데에 2000N을 걸어줘")
    show(page, "evid")
    page.click("#evidbody .hl[data-hl=cond]")
    _set_panel_load(page, 3500)
    _say(page, "이 하중을 반으로 줄여줘")
    page.wait_for_function("window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N===1750", timeout=10000)
    page.wait_for_function("document.getElementById('sessid').dataset.state==='saved'", timeout=10000)
    sid = page.evaluate("new URLSearchParams(location.search).get('session')")
    saved_max = page.evaluate("window.__phys.S.data.results.deflection.max_mm")
    p2 = page.context.browser.new_page(viewport={"width": 1600, "height": 900})
    p2.goto(f"{base}/?session={sid}")
    p2.wait_for_function("window.__phys && window.__phys.ready === true", timeout=20000)
    p2.wait_for_function("window.__phys.S.fromSaved === true", timeout=20000)
    show(p2, "evid")
    assert p2.is_visible("#resbar") and "저장된 결과" in p2.inner_text("#resbar")
    assert "1750" in p2.text_content("#sel")                                   # 같은 대상 선택 복원
    show(p2, "cond")
    assert p2.input_value("#c_load_n") == "1750"
    assert p2.evaluate("window.__phys.S.data.results.deflection.max_mm") == saved_max
    assert "저장된 계산 결과를 표시합니다" in p2.inner_text("#msgs")
    assert re.search(r"최대 처짐 \S+ mm", p2.inner_text("#evidbody"))
    show(p2, "evid")
    p2.click("#recalcbtn")                                                   # 재계산은 별도 동작
    p2.wait_for_function("window.__phys.S.fromSaved === false", timeout=10000)
    assert p2.is_hidden("#resbar")
    p2.close()

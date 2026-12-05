"""검토 탭 화면: 열기 → 검토 1, 복제(계산 없음), 탭 전환, 전환 중 계산 격리, 나란히 비교, 390px. 합성 데이터·테스트용 응답이며 실제 모델 확인이 아니다."""
import json
import re
import urllib.request

import pytest

from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401
from test_beam_roundtrip_ui import gateway  # noqa: F401

sync_api = pytest.importorskip("playwright.sync_api")
BEAM = re.compile(r"/api/(beam|heat)\?")


def _get(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.loads(r.read())


def _open_beam(pg, base, rec):
    pg.goto(f"{base}/physics/?project=prj-001&result={rec['id']}")
    pg.wait_for_selector("#lkp table", timeout=20000)
    for cb in pg.locator("#lkp input[type=checkbox]").all():
        cb.check()
    pg.locator("#lkp input[type=text][aria-label='탄성계수 E (MPa)']").fill("210000")
    pg.click("#lkp button")
    pg.wait_for_url("**session=*")
    pg.wait_for_function("window.__phys&&window.__phys.S", timeout=30000)
    return pg.url.split("session=")[1].split("&")[0]


def _sid(pg):
    return re.search(r"session=([0-9a-f]+)", pg.url).group(1)


def test_review_tabs_clone_switch_isolate_and_compare(gateway, monkeypatch):
    base, rec, prov, tmp = gateway
    import time
    from cont.view.phys3d import data
    slow = {"on": False}
    orig = data.beam_payload
    monkeypatch.setattr(data, "beam_payload", lambda pr: (time.sleep(1.5) if slow["on"] else None, orig(pr))[1])      # B 계산을 느리게 해 전환이 진행 중 계산과 겹치게 한다
    api = f"{base}/physics-api/api"
    beams = []
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: beams.append(r.url) if BEAM.search(r.url) else None)
        sid_a = _open_beam(pg, base, rec)
        pg.wait_for_selector("#revbar [role=tab]", timeout=15000)
        assert pg.locator("#revtabs [role=tab]").count() == 1
        t = pg.inner_text("#revtabs")
        assert "검토 1" in t and "결과 없음" in t and pg.get_attribute("#revtabs [role=tab]", "aria-selected") == "true"
        assert beams == []                                                                      # 열기·탭 줄 표시에 계산 없음
        # A 계산(명시)
        pg.wait_for_selector("#recalcnow", state="visible", timeout=20000)
        pg.click("#recalcnow")
        pg.wait_for_function("!window.__phys.S.fromSaved&&!!window.__phys.S.data", timeout=90000)
        for _ in range(100):
            ra = _get(f"{api}/session?id={sid_a}")["state"].get("result_refs", {}).get("current")
            if ra:
                break
            pg.wait_for_timeout(200)
        assert ra and ra["run_id"]
        n_calc = len(beams)
        # 복제: 계산 없이 새 검토(새 세션), 결과 없음
        pg.click("#revnew")
        pg.wait_for_url(re.compile(r"session=(?!%s)[0-9a-f]+" % sid_a), timeout=20000)
        sid_b = _sid(pg)
        assert sid_b != sid_a and len(beams) == n_calc                                           # 복제는 계산하지 않는다
        pg.wait_for_selector("#revtabs [role=tab]", timeout=15000)
        pg.wait_for_function("document.querySelectorAll('#revtabs [role=tab]').length===2", timeout=15000)
        names = [x.inner_text() for x in pg.locator("#revtabs [role=tab]").all()]
        assert any("검토 1 복제" in n and "결과 없음" in n for n in names)
        assert pg.locator("#revtabs [role=tab][aria-selected=true]").inner_text().startswith("검토 1 복제")
        pg.wait_for_selector("#recalcnow", state="visible", timeout=20000)                       # B에는 A의 결과가 없다(조건만 복사)
        assert not _get(f"{api}/session?id={sid_b}")["state"].get("result_refs")
        # B 계산 중에 A 탭으로 전환: B의 계산·저장이 끝난 뒤 이동하고, A 화면·A 세션은 B 결과로 덮이지 않는다
        slow["on"] = True
        pg.click("#recalcnow")
        pg.wait_for_function("window.__phys.RUN&&window.__phys.RUN.state==='running'||window.__phys.contract().compute.busy>0", timeout=5000)
        pg.locator("#revtabs [role=tab]:not([aria-selected=true])").first.click()
        pg.wait_for_function("/끝나면 이동/.test(document.getElementById('revnote').textContent)", timeout=5000)
        assert sid_b in pg.url                                                                   # 계산이 끝나기 전에는 이동하지 않았다
        pg.wait_for_url(re.compile(r"session=%s" % sid_a), timeout=60000)
        pg.wait_for_function("window.__phys&&window.__phys.S&&window.__phys.S.fromSaved===true", timeout=30000)
        a_after = _get(f"{api}/session?id={sid_a}")["state"]["result_refs"]["current"]
        b_after = _get(f"{api}/session?id={sid_b}")["state"].get("result_refs", {}).get("current")
        assert a_after["run_id"] == ra["run_id"] and a_after["result_id"] == ra["result_id"]     # A 결과 그대로
        assert b_after and b_after["run_id"] != ra["run_id"]                                      # B의 계산은 B 세션에 저장됨
        # 비교: 같은 형상·같은 단위 → 차이, 계산 호출 없음
        n_before = len(beams)
        pg.wait_for_function("document.querySelectorAll('#revtabs [role=tab]').length===2", timeout=15000)
        pg.click("#revcmp")
        pg.click("#revdo")
        pg.wait_for_selector("#revdiff", timeout=15000)
        assert pg.locator("#revout section").count() == 2
        assert re.search(r"B − A 최대 처짐: .* mm", pg.inner_text("#revdiff")) and len(beams) == n_before
        # 이름 바꾸기
        pg.click("#revren")
        pg.fill("#revname", "기준안")
        pg.click("#revnamesave")
        pg.wait_for_function("[...document.querySelectorAll('#revtabs [role=tab]')].some(e=>e.textContent.startsWith('기준안'))", timeout=10000)
        # 재열기(새로고침): 이름·선택·결과 유지
        pg.reload()
        pg.wait_for_function("window.__phys&&window.__phys.S&&window.__phys.S.fromSaved===true", timeout=30000)
        pg.wait_for_selector("#revtabs [role=tab]", timeout=15000)
        assert any(x.inner_text().startswith("기준안") for x in pg.locator("#revtabs [role=tab]").all())
        # 390px: 가로로 넘치지 않고 탭 줄은 자체 스크롤
        pg.set_viewport_size({"width": 390, "height": 800})
        pg.wait_for_timeout(300)
        assert pg.evaluate("document.documentElement.scrollWidth<=window.innerWidth+1")
        assert pg.locator("#revbar").is_visible() and pg.locator("#revnew").is_visible()
        b.close()
    assert not errs, errs
    assert prov.calls == 1


def test_server_run_in_a_does_not_block_switching_and_lands_only_in_a(gateway, monkeypatch):
    """A를 서버에서 실행해 두고 기다리지 않고 B로 옮긴다. A 탭에 실행 중→완료가 보이고, 결과는 A 세션에만 기록되며 B 화면·세션은 그대로다."""
    base, rec, prov, tmp = gateway
    import time
    from cont.view.phys3d import data
    slow = {"on": False}
    orig = data.beam_payload
    monkeypatch.setattr(data, "beam_payload", lambda pr: (time.sleep(4) if slow["on"] else None, orig(pr))[1])
    api = f"{base}/physics-api/api"
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []; beams = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: beams.append(r.url) if BEAM.search(r.url) else None)
        sid_a = _open_beam(pg, base, rec)
        pg.wait_for_selector("#revbar [role=tab]", timeout=15000)
        pg.click("#revnew")
        pg.wait_for_url(re.compile(r"session=(?!%s)[0-9a-f]+" % sid_a), timeout=20000)
        sid_b = _sid(pg)
        pg.wait_for_function("document.querySelectorAll('#revtabs [role=tab]').length===2", timeout=15000)
        pg.locator("#revtabs [role=tab]:not([aria-selected=true])").first.click()
        pg.wait_for_url(re.compile(r"session=%s" % sid_a), timeout=30000)
        pg.wait_for_function("window.__phys&&window.__phys.S", timeout=30000)
        pg.wait_for_selector("#revrun:not([disabled])", timeout=15000)
        slow["on"] = True
        t0 = time.time()
        pg.click("#revrun")
        pg.wait_for_function("/서버에서 실행 중입니다/.test(document.getElementById('revnote').textContent)", timeout=10000)
        pg.locator("#revtabs [role=tab]:not([aria-selected=true])").first.click()                # 기다리지 않고 B로
        pg.wait_for_url(re.compile(r"session=%s" % sid_b), timeout=3500)
        assert time.time() - t0 < 4.5 and "끝나면 이동" not in pg.inner_text("#revnote")          # 계산 종료를 기다리지 않았다
        pg.wait_for_function("window.__phys&&window.__phys.S", timeout=30000)
        pg.wait_for_function("[...document.querySelectorAll('#revtabs [role=tab]')].some(e=>!e.getAttribute('aria-selected').includes('true')&&/실행 중/.test(e.textContent))", timeout=8000)
        pg.wait_for_function("[...document.querySelectorAll('#revtabs [role=tab]')].some(e=>/실행 완료/.test(e.textContent))", timeout=20000)    # 느린 서버 실행이 끝나면 A 탭에만 완료 표시
        assert "실행 완료" not in pg.locator("#revtabs [role=tab][aria-selected=true]").inner_text()
        assert not _get(f"{api}/session?id={sid_b}")["state"].get("result_refs")                  # B 세션·화면에 A의 결과가 들어오지 않았다
        a_refs = _get(f"{api}/session?id={sid_a}")["state"].get("result_refs") or {}
        assert a_refs.get("current", {}).get("run_id")                                            # A 세션에만 기록
        assert beams == []                                                                         # 화면은 계산 호출을 하지 않았다(서버 작업이 계산)
        b.close()
    assert not errs, errs


def test_keyboard_tab_navigation_and_mobile_single_active_review(gateway):
    base, rec, prov, tmp = gateway
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        sid_a = _open_beam(pg, base, rec)
        pg.wait_for_selector("#revbar [role=tab]", timeout=15000)
        pg.click("#revnew")
        pg.wait_for_url(re.compile(r"session=(?!%s)[0-9a-f]+" % sid_a), timeout=20000)
        pg.wait_for_function("document.querySelectorAll('#revtabs [role=tab]').length===2", timeout=15000)
        tabs = pg.locator("#revtabs [role=tab]")
        sel = pg.locator("#revtabs [role=tab][aria-selected=true]")
        assert sel.get_attribute("tabindex") == "0" and pg.locator("#revtabs [role=tab][aria-selected=false]").first.get_attribute("tabindex") == "-1"     # 선택 탭만 탭 순서에 있다
        sel.focus()
        pg.keyboard.press("Home")
        assert pg.evaluate("document.activeElement.dataset.reviewId") == tabs.first.get_attribute("data-review-id")
        pg.keyboard.press("End")
        assert pg.evaluate("document.activeElement.dataset.reviewId") == tabs.last.get_attribute("data-review-id")
        pg.keyboard.press("ArrowRight")                                                          # 끝에서 오른쪽은 처음으로
        assert pg.evaluate("document.activeElement.dataset.reviewId") == tabs.first.get_attribute("data-review-id")
        assert pg.evaluate("location.href.includes('%s')" % sid_a) is False                       # 방향키는 이동(전환)하지 않고 초점만 옮긴다
        pg.set_viewport_size({"width": 390, "height": 800})                                      # 모바일: 활성 검토 하나 + 선택칸
        pg.wait_for_timeout(300)
        assert not pg.locator("#revtabs").is_visible() and pg.locator("#revsel").is_visible()
        assert pg.locator("#revsel option").count() == 2 and pg.evaluate("document.documentElement.scrollWidth<=window.innerWidth+1")
        pg.click("#revcmp"); pg.click("#revdo"); pg.wait_for_selector("#revdiff", timeout=15000)
        assert pg.locator("#revout section.on").count() == 1 and pg.locator("#revsw").is_visible()   # 비교는 A/B 전환으로 한 번에 하나
        pg.click("#revsw button:has-text('보기: B')")
        assert pg.locator("#revout section.on").get_attribute("data-side") == "B"
        b.close()
    assert not errs, errs


def test_cad_input_check_panel_separates_stages_and_never_computes(gateway):
    base, rec, prov, tmp = gateway
    import base64, hashlib
    from cont.view.phys3d import step_store
    from test_cad_request import _card
    from test_cad_request_route import STEP
    a = step_store.put({"b64": base64.b64encode(STEP).decode(), "sha256": hashlib.sha256(STEP).hexdigest(), "version": "v1"})
    card = _card(); card["geometry_revision"] = "step-" + a["sha256"][:20]
    beams = []
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: beams.append(r.url) if BEAM.search(r.url) else None)
        _open_beam(pg, base, rec)
        pg.wait_for_selector("#cadchk", timeout=15000)
        pg.click("#cadchk")
        pg.fill("#cadcard", json.dumps(card))
        pg.fill("#cadstep", a["artifact_id"])
        pg.click("#cadgo")
        pg.wait_for_selector("#cadstatus", timeout=15000)
        txt = pg.inner_text("#cadout")
        assert "확인이 더 필요합니다" in pg.inner_text("#cadstatus")                              # HTTP 200이어도 성공 배지가 아니다
        assert "솔리드 1개, 면 7개" in txt and "미검증" in txt and "구속 개수나 방향으로 안정한 구조라고 판단하지 않습니다" in txt
        assert "✕ 승인된 실제 엔진이 연결되지 않았습니다" in txt and "✕ 실행할 수 없습니다" in txt
        card["thermal"]["boundaries"][0]["tag"] = "#404"                                          # 서버 목록에 없는 면
        pg.fill("#cadcard", json.dumps(card)); pg.click("#cadgo")
        pg.wait_for_function("/지원하지 않는 요청/.test(document.getElementById('cadstatus').textContent)", timeout=10000)
        assert "맞지 않는 선택" in pg.inner_text("#cadout") and "#404" in pg.inner_text("#cadout")
        pg.fill("#cadcard", "{깨진"); pg.click("#cadgo")
        assert "올바른 JSON이 아닙니다" in pg.inner_text("#cadout")
        assert beams == []                                                                         # 입력 확인은 계산하지 않는다
        b.close()
    assert not errs, errs


def test_viewer_more_menu_keyboard_open_close_and_primary_actions(gateway):
    base, rec, prov, tmp = gateway
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1100, "height": 800}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{base}/?result={rec['id']}&project=prj-001")
        pg.wait_for_selector("#vw img", timeout=20000)
        assert pg.locator("#vwk").is_hidden() and pg.locator("#vwd").is_hidden()                  # 보조 동작은 메뉴 안에 있다
        pg.locator("#vwmore summary").focus()
        pg.keyboard.press("Enter")                                                                # 키보드로 열기
        assert pg.locator("#vwk").is_visible() and pg.locator("#vwd").is_visible()
        pg.keyboard.press("Escape")                                                               # 닫으면 메뉴 버튼으로 초점이 돌아온다(보기 창은 닫히지 않는다)
        assert pg.locator("#vwk").is_hidden() and pg.evaluate("document.activeElement.tagName==='SUMMARY'")
        assert pg.locator("#vw").is_visible()
        b.close()
    assert not errs, errs

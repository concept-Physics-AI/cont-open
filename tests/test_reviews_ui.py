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
    pg.goto(f"{base}/physics/?project=prj-001&result={rec['id']}&new=1")      # new=1: 확인한 보를 이어 열지 않고 새로 확인한다(같은 보로 검토를 하나 더 만드는 경로)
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
        pg.click("#recalcnow")                                                                   # 화면의 '재계산'은 서버 실행 하나로 통일됐다(주 실행)
        pg.wait_for_function("!!window.__phys.S.data", timeout=90000)                              # 끝나면 저장된 결과를 불러와 표시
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
        # B 실행 중에 A 탭으로 전환: 서버 실행이므로 기다리지 않고 바로 이동하고, B 결과는 B 세션에만 기록된다
        slow["on"] = True
        pg.click("#recalcnow")
        pg.wait_for_function("document.getElementById('revtabs').textContent.includes('실행 중')", timeout=10000)
        pg.locator("#revtabs [role=tab]:not([aria-selected=true])").first.click()
        pg.wait_for_url(re.compile(r"session=%s" % sid_a), timeout=15000)                         # 계산이 끝나길 기다리지 않고 이동
        pg.wait_for_function("window.__phys&&window.__phys.S&&window.__phys.S.fromSaved===true", timeout=30000)
        for _ in range(150):
            b_cur = _get(f"{api}/session?id={sid_b}")["state"].get("result_refs", {}).get("current")
            if b_cur:
                break
            pg.wait_for_timeout(200)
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
        pg.click("#revmore")                                                                         # 390px에서는 비교가 '더 보기' 안에 있다(의도적 조정)
        pg.click("#revcmp"); pg.click("#revdo"); pg.wait_for_selector("#revdiff", timeout=15000)
        assert pg.locator("#revout section.on").count() == 1 and pg.locator("#revsw").is_visible()   # 비교는 A/B 전환으로 한 번에 하나
        pg.click("#revsw button:has-text('보기: B')")
        assert pg.locator("#revout section.on").get_attribute("data-side") == "B"
        b.close()
    assert not errs, errs


def test_cad_form_uses_current_cad_without_json_and_separates_thermal_from_structural(gateway):
    """사용자는 JSON·STEP ID를 넣지 않는다: 현재 세션의 CAD가 자동 선택되고 서버가 읽은 면 목록에서 면을 고른다. 열 전용은 구조 구속이 '해당 없음'이다. 계산하지 않는다."""
    base, rec, prov, tmp = gateway
    import base64, hashlib
    from cont.view.phys3d import session, step_store
    from test_cad_request_route import STEP
    a = step_store.put({"b64": base64.b64encode(STEP).decode(), "sha256": hashlib.sha256(STEP).hexdigest(), "version": "v1"})
    beams = []
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: beams.append(r.url) if BEAM.search(r.url) else None)
        sid = _open_beam(pg, base, rec)
        body = session.load(sid); st = body["state"]; st.pop("restore_check", None); st.pop("saved_result", None)
        st["step_refs"] = [{"artifact_id": a["artifact_id"]}]
        session.save(st, sid, body["revision"])                                                    # 세션이 현재 CAD(서버 보관 STEP)를 참조한다
        pg.reload()
        pg.wait_for_function("window.__cadForm&&window.__cadForm.ready===true", timeout=20000)
        pg.click("#cadchk")
        assert pg.locator("#cadBox").evaluate("e=>e.open")
        assert a["artifact_id"] in pg.inner_text("#cadstepnote") or "자동 선택" in pg.inner_text("#cadstepnote")   # 현재 CAD 자동 선택
        assert pg.locator("#cadstepsel").input_value() == a["artifact_id"]
        opts = pg.locator("#cadbd [aria-label='면 선택'] option").all_inner_texts()
        assert "#10" in opts and len(opts) == 7                                                    # 서버가 읽은 면 목록에서 고른다(직접 입력 아님)
        assert pg.locator("#cadstruct").evaluate("e=>getComputedStyle(e).display") == "none"       # 열 전용에는 구조 입력이 없다
        pg.fill("#cadk", "200"); pg.fill("#cadksrc", "공급사 시험성적서"); pg.check("#cadkok"); pg.check("#cadack")
        pg.select_option("#cadbd [aria-label='면 선택']", "#10")
        pg.locator("#cadbd input").first.fill("20")
        pg.click("#cadgo")
        pg.wait_for_selector("#cadstatus", timeout=15000)
        txt = pg.inner_text("#cadout")
        assert "요청 형식 정상(계산 아님)" in pg.inner_text("#cadstatus")
        assert "구조 구속 충분성" in txt and "해당 없음: 열 전용 해석은 구조 구속 검증 대상이 아닙니다" in txt
        assert "✕ 승인된 실제 엔진이 연결되지 않았습니다" in txt and "✕ 실행할 수 없습니다" in txt and "미연결" in txt   # 형식 정상 ≠ 실행 가능, 형상 커널 검사 미연결
        # 열탄성으로 바꾸면 구조 입력이 나타나고 구속 검증 전 상태가 보인다
        pg.select_option("#cadanalysis", "thermoelastic")
        assert pg.locator("#cadstruct").evaluate("e=>getComputedStyle(e).display") != "none"
        pg.click("#cadgo")
        pg.wait_for_function("/확인이 더 필요합니다|지원하지 않는/.test((document.getElementById('cadstatus')||{}).textContent||'')", timeout=10000)
        assert "엔진의 구속 검증 전" in pg.inner_text("#cadout")
        # 잘못된 값은 해당 행에 표시된다
        pg.select_option("#cadanalysis", "thermal")
        pg.locator("#cadbd input").first.fill("abc")
        pg.click("#cadgo")
        pg.wait_for_function("document.querySelector('#cadbd .rowerr').textContent.length>0", timeout=10000)
        assert pg.locator("#cadbd [data-row=bd]").first.evaluate("e=>e.style.borderLeftColor") != "transparent"
        # 네트워크 실패에도 입력을 보존한다
        pg.route("**/api/cad/request/check", lambda r: r.abort())
        pg.click("#cadgo")
        pg.wait_for_function("/연결하지 못했습니다/.test(document.getElementById('cadout').textContent)", timeout=10000)
        assert pg.input_value("#cadk") == "200" and pg.input_value("#cadksrc") == "공급사 시험성적서"
        pg.unroute("**/api/cad/request/check")
        # 고급(개발자): JSON·산출물 ID 입력 경로는 접힌 상세에만 있다
        assert not pg.locator("#cadcard").is_visible()
        pg.click("#cadadv summary")
        from test_cad_request import _card
        card = _card(); card["geometry_revision"] = "step-" + a["sha256"][:20]
        card["thermal"]["boundaries"][0]["tag"] = "#404"
        pg.fill("#cadcard", json.dumps(card)); pg.fill("#cadstep", a["artifact_id"]); pg.click("#cadgojson")
        pg.wait_for_function("/지원하지 않는 요청/.test((document.getElementById('cadstatus')||{}).textContent||'')", timeout=10000)
        assert "#404" in pg.inner_text("#cadout")
        assert beams == []                                                                         # 입력 확인은 계산하지 않는다
        b.close()
    assert not errs, errs


def test_recalc_while_run_active_never_falls_back_to_direct_compute(gateway, monkeypatch):
    """R02: 서버 실행이 대기·실행 중일 때 재계산을 눌러도(연속 클릭 포함) 직접 계산으로 내려가지 않고, 접수는 하나뿐이며, 이유를 화면에 보여 준다."""
    base, rec, prov, tmp = gateway
    import time
    from cont.view.phys3d import data
    orig = data.beam_payload
    monkeypatch.setattr(data, "beam_payload", lambda pr: (time.sleep(2.5), orig(pr))[1])
    direct, runs = [], []
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: (direct.append(r.url) if BEAM.search(r.url) else None, runs.append(r.post_data) if r.url.endswith("/api/reviews") and r.post_data and '"run"' in r.post_data else None))
        _open_beam(pg, base, rec)
        pg.wait_for_selector("#recalcnow", state="visible", timeout=20000)
        pg.wait_for_function("window.__reviewRun&&window.__reviewRun.available()", timeout=20000)
        pg.evaluate("()=>{const b=document.getElementById('recalcnow');b.click();b.click();b.click()}")   # 빠른 연속 클릭
        pg.wait_for_function("window.__reviewRun.reason()==='busy'", timeout=15000)
        pg.click("#recalcnow")                                                                       # 실행 중에 다시 누른다
        assert "이미 실행 중" in pg.inner_text("#revbar") or "접수 중" in pg.inner_text("#revbar")
        assert len(runs) == 1 and direct == []                                                       # 접수 하나, 직접 계산 0
        pg.wait_for_function("!!window.__phys.S.data", timeout=90000)
        assert len(runs) == 1 and direct == []
        b.close()
    assert not errs, errs


def test_click_before_session_known_or_when_session_fails_never_computes_directly(gateway):
    """R02-I: 서버 세션 응답이 늦거나 실패해 프로젝트 소속을 모를 때의 재계산 클릭은 직접 계산으로 내려가지 않는다(알 수 없는 상태를 독립 화면으로 취급하지 않는다).
    프로젝트에 연결되지 않은 것이 확인된 세션(독립 화면)은 기존대로 직접 계산한다."""
    base, rec, prov, tmp = gateway
    direct = []
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: direct.append(r.url) if BEAM.search(r.url) else None)
        sid = _open_beam(pg, base, rec)
        # 1) 세션 응답이 실패하는 상태로 다시 연다
        pg.route("**/api/session?id=*&for=reviews", lambda r: r.abort())          # 검토 줄의 소속 확인만 실패시킨다(화면 본체의 복원은 그대로)
        pg.reload()
        pg.wait_for_function("window.__reviewRun&&window.__reviewRun.scope()==='error'", timeout=20000)
        pg.wait_for_selector("#recalcnow", state="visible", timeout=20000)
        pg.click("#recalcnow")
        assert "확인하지 못해 계산하지 않았습니다" in pg.inner_text("#revbar")
        assert direct == [] and pg.evaluate("window.__reviewRun.available()") is False
        pg.unroute("**/api/session?id=*&for=reviews")
        # 2) 세션 응답이 아주 늦은 상태(확인 전)
        held = []
        pg.route("**/api/session?id=*&for=reviews", lambda r: held.append(r))        # 응답을 붙들어 둔다(동기 API라 핸들러 안에서 기다리지 않는다)
        pg.reload()
        pg.wait_for_function("window.__reviewRun&&window.__reviewRun.scope()==='unknown'", timeout=20000)
        pg.wait_for_selector("#recalcnow", state="visible", timeout=20000)
        pg.click("#recalcnow")
        assert "확인하는 중" in pg.inner_text("#revbar") or "불러오는 중" in pg.inner_text("#revbar")
        assert direct == []
        for r_ in held:
            r_.continue_()
        pg.wait_for_function("window.__reviewRun.scope()==='managed'", timeout=30000)
        pg.unroute("**/api/session?id=*&for=reviews")
        assert direct == [] and not errs
        b.close()


def test_cad_form_sends_current_face_after_cad_change_and_does_not_inherit_old_selection(gateway):
    """R03: CAD를 바꾸면 면 선택 요소가 새로 만들어진다. 전송값은 지금 화면의 선택이어야 하고, 이전 CAD에서 고른 면은 승계되지 않는다(같은 #태그여도 다른 형상의 면일 수 있다)."""
    base, rec, prov, tmp = gateway
    import base64, hashlib
    from cont.view.phys3d import session, step_store
    from test_cad_request_route import STEP
    STEP2 = STEP + b"\n/* second revision */\n"
    a = step_store.put({"b64": base64.b64encode(STEP).decode(), "sha256": hashlib.sha256(STEP).hexdigest(), "version": "v1"})
    b2 = step_store.put({"b64": base64.b64encode(STEP2).decode(), "sha256": hashlib.sha256(STEP2).hexdigest(), "version": "v2"})
    sent, beams = [], []
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: (beams.append(r.url) if BEAM.search(r.url) else None, sent.append(json.loads(r.post_data)) if r.url.endswith("/api/cad/request/check") and r.post_data else None))
        sid = _open_beam(pg, base, rec)
        body = session.load(sid); st = body["state"]; st.pop("restore_check", None); st.pop("saved_result", None)
        st["step_refs"] = [{"artifact_id": a["artifact_id"]}, {"artifact_id": b2["artifact_id"]}]
        session.save(st, sid, body["revision"])
        pg.reload()
        pg.wait_for_function("window.__cadForm&&window.__cadForm.ready===true", timeout=20000)
        pg.click("#cadchk")
        pg.fill("#cadk", "200"); pg.fill("#cadksrc", "시험성적서"); pg.check("#cadkok"); pg.check("#cadack")
        pg.select_option("#cadbd [aria-label='면 선택']", "#10"); pg.locator("#cadbd input").first.fill("20")
        pg.click("#cadgo"); pg.wait_for_selector("#cadstatus", timeout=15000)
        assert sent[-1]["card"]["thermal"]["boundaries"][0]["tag"] == "#10"
        other = [o for o in pg.locator("#cadstepsel option").evaluate_all("els=>els.map(e=>e.value)") if o != pg.locator("#cadstepsel").input_value()]
        assert other, "두 번째 CAD가 목록에 있어야 한다"
        pg.select_option("#cadstepsel", other[0])                                                  # CAD 변경: 면 선택 요소가 새로 만들어진다
        assert pg.locator("#cadbd [aria-label='면 선택']").input_value() == ""                     # 이전 선택을 승계하지 않는다
        assert "다시 선택" in pg.inner_text("#cadbd .rowerr")
        pg.click("#cadgo"); pg.wait_for_function("document.querySelector('#cadstatus')", timeout=15000)
        assert sent[-1]["card"]["thermal"]["boundaries"][0]["tag"] == ""                           # 보이지 않는 이전 값을 보내지 않는다
        assert sent[-1].get("step_artifact_id") == other[0]
        pg.select_option("#cadbd [aria-label='면 선택']", "#11")                                   # 새 화면에서 고른 값이 요청에 실린다
        pg.click("#cadgo"); pg.wait_for_function("document.getElementById('cadgo').disabled===false", timeout=15000)
        assert sent[-1]["card"]["thermal"]["boundaries"][0]["tag"] == "#11"
        assert beams == []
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


def test_compare_panel_shows_scalar_difference_across_design_revisions_and_changed_conditions(gateway):
    """같은 설계 대상의 수정안(v1→v2)도 화면에서 최대 처짐 차이·형상 개정·바뀐 조건을 확인한다. 공간장 점별 차이는 제공하지 않는다고 표시한다."""
    base, rec, prov, tmp = gateway
    from test_reviews import P, _open
    from test_shelf_flow import _modify
    from cont.view.phys3d import review_runs, reviews
    s = prov.studio
    s.provider.r.append(_modify(rec["target_id"], depth=14))
    v2 = s.turn("선반 깊이를 14mm로 바꿔줘").data["structure"]
    assert v2["target_id"] == rec["target_id"] and v2["version"] == rec["version"] + 1
    a, b = _open(s, rec), _open(s, v2)
    runs = [review_runs.start(P, x["review"]["review_id"], f"req-ui-cmp-{i}000")["run"]["run_id"] for i, x in enumerate((a, b))]
    import time
    end = time.time() + 30
    while time.time() < end and any(review_runs.get(P, r)["run"]["state"] in review_runs.ACTIVE for r in runs):
        time.sleep(0.1)
    beams = []
    with sync_api.sync_playwright() as p:
        try:
            br = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = br.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: beams.append(r.url) if BEAM.search(r.url) else None)
        pg.goto(f"{base}/physics/?session={a['session']['id']}&project={P}")
        pg.wait_for_function("window.__phys&&window.__phys.S&&window.__phys.S.fromSaved===true", timeout=30000)
        pg.wait_for_selector("#revcmp:not([disabled])", timeout=15000)
        n = len(beams)
        pg.click("#revcmp")
        pg.select_option("#revA", a["review"]["review_id"]); pg.select_option("#revB", b["review"]["review_id"])
        pg.click("#revdo")
        pg.wait_for_selector("#revchg", timeout=15000)
        t = pg.inner_text("#revdiff")
        assert re.search(r"B − A 최대 처짐: [0-9.]+ mm", t) and "형상 개정: A v%d → B v%d" % (rec["version"], v2["version"]) in t
        assert "바뀐 조건" in t and "depth" in t and "30" not in t.split("바뀐 조건")[0] or "depth" in t
        assert "질량·체적은 비교하지 않았습니다" in t and "공간장의 점별 차이는" in t
        assert len(beams) == n                                                                   # 비교는 계산하지 않는다
        br.close()
    assert not errs, errs


def test_history_panel_lists_runs_and_opens_stored_result_read_only(gateway):
    """R08: 검토의 실행 이력을 화면에서 열어 과거 실행의 조건 개정·상태·사유를 읽고, 저장된 결과를 읽기 전용으로 본다. 열어도 계산·현재 결과 변경이 없다."""
    base, rec, prov, tmp = gateway
    direct, posts = [], []
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: (direct.append(r.url) if BEAM.search(r.url) else None, posts.append(r.url) if r.method == "POST" else None))
        sid = _open_beam(pg, base, rec)
        pg.wait_for_function("window.__reviewRun&&window.__reviewRun.available()", timeout=20000)
        pg.click("#recalcnow")
        pg.wait_for_function("!!window.__phys.S.data", timeout=90000)
        api = f"{base}/physics-api/api"
        cur0 = _get(f"{api}/session?id={sid}")["state"]["result_refs"]["current"]
        pg.click("#revhist")
        pg.wait_for_selector("#revhistlist li", timeout=15000)
        txt = pg.inner_text("#revhistlist")
        assert "완료(현재 결과로 반영됨)" in txt and "조건 개정" in txt
        n_posts = len(posts)
        pg.click("#revhistlist li button")
        pg.wait_for_selector("#revhistlist .histres", timeout=15000)
        pg.wait_for_function("document.querySelector('#revhistlist .histres').textContent.length>0")
        box = pg.inner_text("#revhistlist .histres")
        assert "최대 처짐" in box and "현재 결과입니다" in box and "읽기만" in box
        assert len(posts) == n_posts and direct == []                                                 # 열기에 POST·직접 계산이 없다
        assert _get(f"{api}/session?id={sid}")["state"]["result_refs"]["current"] == cur0             # 현재 결과 불변
        b.close()
    assert not errs, errs

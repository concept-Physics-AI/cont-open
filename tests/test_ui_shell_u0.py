"""U0: 새 공통 UI 틀과 일반 진입. 일반 시작 주소('/')가 새 시작 화면이고, 세 공간이 같은 상단 틀을 쓰며, 기존 기능(프로젝트 목록·질문 초안·Studio 열기)에
연결된다. 합성 데이터·테스트용 응답. 캡처는 CONT_EVIDENCE_DIR/captures/u0/ (있을 때만)."""
import json
import os
import re
import pathlib
import socket
import threading

import pytest

from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401
from cont.dialogue.serve_studio import make_server as studio_server
from cont.fab.store import render_store, catalog
from cont.runtime_gateway import make_gateway
from cont.view.phys3d.page import page
from cont.view.phys3d.server import make_server as physics_server
from cont.view.shell import start_html
from cont.view.switcher import with_switcher

sync_api = pytest.importorskip("playwright.sync_api")
ARGS = ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
OUT = os.environ.get("CONT_EVIDENCE_DIR")
Q = "덜 처지는 선반을 만들고 싶어요"


def _build(tmp_path, monkeypatch, new_start):
    sk = socket.socket(); sk.bind(("127.0.0.1", 0)); port = sk.getsockname()[1]; sk.close()
    monkeypatch.setenv("CONT_HOME_URL", "/" if new_start else ""); monkeypatch.setenv("CONT_STUDIO_URL", "/studio" if new_start else "/")
    monkeypatch.setenv("CONT_PHYSICS_URL", "/physics"); monkeypatch.setenv("CONT_FAB_URL", "/fab"); monkeypatch.setenv("CONT_PHYS3D_URL", f"http://127.0.0.1:{port}/physics")
    s, prov = studio(tmp_path, _create(length=500, load_n=1500))
    s.turn("길이 500 보에 1500N")
    ph = physics_server(0, "t", None)
    nav = {"studio": "/studio", "physics": "/physics", "fab": "/fab", "home": "/"} if new_start else {"studio": "/", "physics": "/physics", "fab": "/fab", "home": ""}
    st = studio_server(s, 0, "t", nav=nav)
    pages = {"/physics": with_switcher(page("/physics-api", "t"), "physics", nav, "server").encode(),
             "/fab": render_store(catalog(), make_url="/fab-api/make", analyze_url="/fab-api/analyze").encode()}
    pages["/physics/"] = pages["/physics"]
    if new_start:
        pages["/"] = with_switcher(start_html(), "studio", nav, "server").encode()
    gw = make_gateway(port, {"studio": st.server_port, "physics": ph.server_port, "fab": ph.server_port}, pages, f"http://127.0.0.1:{port}")
    for x in (st, ph, gw):
        threading.Thread(target=x.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{gw.server_port}", prov, (gw, st, ph)


@pytest.fixture
def u0(tmp_path, env, monkeypatch):  # noqa: F811
    base, prov, xs = _build(tmp_path, monkeypatch, True)
    yield base, prov
    for x in xs:
        x.shutdown(); x.server_close()


@pytest.fixture
def legacy(tmp_path, env, monkeypatch):  # noqa: F811
    base, prov, xs = _build(tmp_path, monkeypatch, False)
    yield base, prov
    for x in xs:
        x.shutdown(); x.server_close()


def _cap(pg, name, step):
    if OUT:
        d = pathlib.Path(OUT) / "captures" / "u0"; d.mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=str(d / f"{name}-{step}.png"))


@pytest.mark.parametrize("vp", [("pc", 1440, 900), ("m390", 390, 844)])
def test_general_entry_is_new_start_and_three_spaces_share_the_frame(u0, vp):
    name, w, h = vp
    base, prov = u0
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": w, "height": h}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(base + "/")                                                                   # 일반 진입 주소
        pg.wait_for_selector("h1", timeout=15000)
        assert "무엇을 만들거나 알아보고 싶으신가요" in pg.inner_text("h1")
        assert pg.get_attribute(".psw nav a[aria-current=page]", "href").startswith("/studio") and pg.get_attribute("a.psn", "href") == "/"
        pg.wait_for_function("document.querySelector('#recent li a')||/없습니다|읽지/.test(document.getElementById('recent').textContent)", timeout=15000)
        assert pg.evaluate("document.documentElement.scrollWidth<=document.documentElement.clientWidth")
        if name == "m390":                                                                     # 390px: 최근 작업은 접힌 목록(키보드·터치로 펼침)
            assert pg.is_visible("#railtog") and not pg.is_visible("#recent"); pg.click("#railtog"); assert pg.is_visible("#recent")
            pg.click("#railtog")
        _cap(pg, name, "1-start")
        # 질문 입력 → 새로고침해도 유지 → 보내기: 초안 저장 후 Studio가 입력칸에 채운다(전송·생성 없음)
        pg.fill("#q", Q); pg.reload(); pg.wait_for_selector("#q")
        assert pg.input_value("#q") == Q                                                       # 새로고침 보존
        pg.click("#send")
        pg.wait_for_url("**/studio?project=*draft=*", timeout=20000)
        pg.wait_for_function("document.getElementById('t')&&document.getElementById('t').value.length>0", timeout=20000)
        assert pg.input_value("#t") == Q and prov.calls == 1                                  # 보 만들기 준비 턴 1회 외 새 모델 호출 없음(시험용 응답)
        assert pg.get_attribute(".psw nav a[aria-current=page]", "href").startswith("/studio")
        _cap(pg, name, "2-studio-draft")
        # 뒤로가기: 시작 화면과 쓰던 질문이 남는다
        pg.go_back(); pg.wait_for_selector("h1")
        assert pg.input_value("#q") == Q
        # 세 공간 왕복(같은 상단 틀). Physics → 로고 → 시작 → FAB → 로고
        pg.goto(base + "/studio?project=prj-001"); pg.wait_for_selector(".psw")
        pg.click(".psw nav a:has-text('Physics')")
        pg.wait_for_url("**/physics*", timeout=15000); pg.wait_for_selector(".psw a[aria-current=page]")
        assert "project=" in pg.url and pg.inner_text(".psw a[aria-current=page]") == "Physics"
        _cap(pg, name, "3-physics")
        pg.click("a.psn"); pg.wait_for_selector("h1"); assert pg.url.rstrip("/") == base
        pg.click(".psw nav a:has-text('FAB')"); pg.wait_for_url("**/fab*", timeout=15000)
        assert pg.inner_text(".psw a[aria-current=page]") == "FAB"
        _cap(pg, name, "4-fab")
        pg.click("a.psn"); pg.wait_for_selector("h1")
        pg.reload(); pg.wait_for_selector("h1")                                                # 새로고침 뒤에도 새 시작 화면
        assert "무엇을 만들거나" in pg.inner_text("h1") and not errs
        b.close()


def test_start_survives_project_list_failure_and_draft_failure_without_losing_the_question(u0):
    base, prov = u0
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        pg.route("**/api/projects", lambda r: r.abort())
        pg.goto(base + "/"); pg.wait_for_selector("h1")
        pg.wait_for_function("/읽지 못했습니다/.test(document.getElementById('recent').textContent)", timeout=15000)   # 자료 읽기 실패 표시
        pg.fill("#q", Q); pg.click("#send")
        pg.wait_for_selector("#msg button", timeout=10000)
        assert "넘기지 못했습니다" in pg.inner_text("#msg") and pg.input_value("#q") == Q and "/studio" not in pg.url   # 자동 이동·질문 소실 없음
        _cap(pg, "pc", "5-error")
        pg.click("#msg button"); pg.wait_for_url("**/studio*", timeout=15000)                   # 저장 없이 이동은 명시 선택일 때만
        b.close()


def test_start_creates_a_project_and_passes_only_its_selected_files_to_studio(u0):
    base, prov = u0
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = browser.new_page(viewport={"width": 390, "height": 844})
        errors = []
        pg.on("pageerror", lambda error: errors.append(str(error)))
        pg.goto(base + "/")
        pg.wait_for_function("!document.getElementById('attach').disabled")
        pg.fill("#q", Q)
        pg.click("#newtask")
        pg.fill("#project-name", "UI 시안 확인 프로젝트")
        pg.get_by_role("button", name="만들기", exact=True).click()
        pg.wait_for_function("document.querySelector('#recent a[aria-current=true]')?.textContent === 'UI 시안 확인 프로젝트'")
        pid = pg.evaluate("sessionStorage.getItem('cont.project')")
        assert pid != "prj-001" and pg.input_value("#q") == Q

        # 입력창에 성공·실패·연결 해제할 자료를 함께 놓는다.
        pg.evaluate("""() => {
          const files = new DataTransfer();
          files.items.add(new File(['synthetic'], '설계-메모.txt', {type:'text/plain'}));
          files.items.add(new File(['synthetic'], 'unsupported.step', {type:'application/octet-stream'}));
          files.items.add(new File(['additional'], '보조-메모.txt', {type:'text/plain'}));
          document.getElementById('ask').dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:files}));
        }""")
        pg.wait_for_function("document.querySelectorAll('#attached li').length===2 && !document.getElementById('send').disabled")
        assert pg.inner_text("#files-status [data-k=bad]") == "unsupported.step · 지원하지 않는 형식"   # 실패는 파일별로 짧게
        assert pg.inner_text("#files-summary") == "파일 2개 저장됨 · 1개는 올리지 못함"                  # 성공은 한 줄 요약
        assert not pg.is_visible("#files-log") and not pg.evaluate("document.getElementById('examples').open")   # 세부 내역은 접혀 있고, 자료를 연결하면 예시도 접힌다
        pg.click("#files-more summary")
        log = pg.inner_text("#files-more")
        assert "설계-메모.txt: 프로젝트에 저장했습니다." in log and ".step 형식은 아직 지원하지 않아" in log and "지원 형식: 텍스트(.txt" in log
        pg.click("#files-more summary")
        assert "이 질문에서만 연결을 해제" in pg.inner_text(".unlink-note")
        pg.get_by_role("button", name="보조-메모.txt 이 질문에서 연결 해제").click()                    # 이 질문에서만 뗀다(아래에서 프로젝트 자료에 남았는지 확인)
        assert pg.locator("#attached li").count() == 1
        box = pg.evaluate("['attach','send','q'].map(i=>{const r=document.getElementById(i).getBoundingClientRect();return [Math.round(r.top),Math.round(r.height),Math.round(r.left),Math.round(r.right)]})")
        assert box[0][0] >= box[2][0] + box[2][1] - 1 and abs(box[0][0] - box[1][0]) <= 2 and box[0][1] >= 44 and box[1][1] >= 44   # 입력칸 아래 같은 줄, 44px 이상
        assert box[0][2] < box[1][2] and box[1][3] <= 390 and pg.evaluate("document.documentElement.scrollWidth<=document.documentElement.clientWidth")
        _cap(pg, "m390", "6-attached")
        pg.fill("#q", "")
        assert pg.is_enabled("#send")

        before = prov.calls
        with pg.expect_request(lambda r: r.method == "POST" and r.url.endswith("/api/draft")) as draft:
            pg.click("#send")
        body = draft.value.post_data_json
        assert body["project"] == pid and body["text"] == "이 자료를 함께 살펴보고 싶어요."
        assert len(body["refs"]) == 1 and body["refs"][0]["kind"] == "material"
        pg.wait_for_url(f"**/studio?project={pid}&draft=*")
        pg.wait_for_function("document.getElementById('dref').textContent.includes('설계-메모.txt')")
        assert pg.input_value("#t") == body["text"] and prov.calls == before and not errors, errors
        registered = pg.request.get(f"{base}/api/materials?project={pid}").json()["materials"]
        assert {m["name"] for m in registered} == {"설계-메모.txt", "보조-메모.txt"}
        assert next(m["id"] for m in registered if m["name"] == "설계-메모.txt") == body["refs"][0]["id"]
        assert pg.request.get(f"{base}/api/materials?project=prj-001").json()["materials"] == []
        browser.close()


def _arm_chooser(pg):
    """파일 선택기 가로채기를 페이지를 만들 때 미리 켠다. expect_file_chooser를 쓰는 순간에야 켜지면, 부하가 큰 실행에서 키를 누른 뒤에 켜져
    선택기 이벤트가 오지 않는 경우가 있었다(Enter가 '자료 추가' 클릭까지 가고 열림 이벤트만 사라짐, 부하 병렬 실행 22번 중 5번 재현·미리 켠 뒤 24번 모두 통과)."""
    pg.on("filechooser", lambda chooser: None)


def test_keyboard_upload_returns_focus_so_the_next_tab_continues(u0, tmp_path):
    """키보드로 '자료 추가'를 눌러 파일 선택기로 올린 뒤 포커스가 버튼으로 돌아오고, 다음 Tab이 다음 조작으로 간다.
    자동 브라우저가 파일 선택기에 파일을 넣는다(실제 OS 파일 선택 창·실제 키보드가 아니다)."""
    base, prov = u0
    files = []
    for name in ("키보드-메모.txt", "unsupported.step"):
        f = tmp_path / name
        f.write_text("synthetic", encoding="utf-8")
        files.append(str(f))
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        for vp in ((1440, 900), (390, 844)):
            pg = browser.new_page(viewport={"width": vp[0], "height": vp[1]})
            _arm_chooser(pg)
            errors = []
            pg.on("pageerror", lambda error: errors.append(str(error)))
            pg.goto(base + "/")
            pg.wait_for_function("!document.getElementById('attach').disabled")
            pg.fill("#q", Q)
            before = prov.calls
            pg.focus("#attach")
            with pg.expect_file_chooser() as fc:
                pg.keyboard.press("Enter")                                                             # 키보드로 파일 선택기를 연다
            pg.route("**/api/material?*", lambda r: (pg.wait_for_timeout(300), r.continue_()))          # 올리는 동안 버튼이 꺼진 상태를 거친다
            fc.value.set_files(files)
            pg.wait_for_function("document.querySelectorAll('#attached li').length===1 && !document.getElementById('attach').disabled")
            assert pg.evaluate("document.activeElement.id") == "attach", vp                             # 올린 직후: 포커스가 '자료 추가'로 돌아왔다
            assert pg.inner_text("#files-status [data-k=bad]") == "unsupported.step · 지원하지 않는 형식" and pg.input_value("#q") == Q   # 오류 뒤 질문·성공 첨부 유지
            _cap(pg, "pc1440" if vp[0] == 1440 else "m390", "7-focus-after-upload")
            pg.keyboard.press("Tab")
            assert pg.evaluate("document.activeElement.id") == "send", vp                               # 다음 Tab: 'Studio에서 이어가기'
            _cap(pg, "pc1440" if vp[0] == 1440 else "m390", "8-focus-next-tab")
            # 취소: 포커스가 버튼에 남는다
            pg.focus("#attach")
            pg.evaluate("document.activeElement.blur();document.getElementById('pick-files').dispatchEvent(new Event('cancel'))")
            assert pg.evaluate("document.activeElement.id") == "attach"
            # 올리는 동안 사용자가 다른 곳(질문 입력칸)을 골랐으면 그 포커스를 유지한다
            f2 = tmp_path / f"둘째-{vp[0]}.txt"
            f2.write_text("second", encoding="utf-8")
            pg.focus("#attach")
            with pg.expect_file_chooser() as fc:
                pg.keyboard.press("Enter")
            fc.value.set_files([str(f2)])
            pg.focus("#q")
            pg.wait_for_function("document.querySelectorAll('#attached li').length===2 && !document.getElementById('attach').disabled")
            assert pg.evaluate("document.activeElement.id") == "q"
            # 끌어 놓기는 포커스를 옮기지 않는다
            pg.evaluate("""() => {const files = new DataTransfer();files.items.add(new File(['drop'], '끌어놓기-'+innerWidth+'.txt', {type:'text/plain'}));
              document.getElementById('ask').dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:files}))}""")
            pg.wait_for_function("document.querySelectorAll('#attached li').length===3 && !document.getElementById('attach').disabled")
            assert pg.evaluate("document.activeElement.id") == "q"
            assert prov.calls == before and not errors, errors                                         # 모델 호출 없음
            pg.close()
        browser.close()


@pytest.mark.parametrize("mode", ["question", "files", "both"])
def test_start_hands_question_files_or_both_to_studio_in_the_same_project_without_running(u0, tmp_path, mode):
    """질문만 / 자료만 / 질문+자료: 같은 프로젝트의 초안으로 Studio에 전달되고, 진입까지 대화·계산 요청은 0건이다."""
    base, prov = u0
    f = tmp_path / f"전달-{mode}.txt"
    f.write_text("synthetic " + mode, encoding="utf-8")
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = browser.new_page(viewport={"width": 390, "height": 844})
        _arm_chooser(pg)
        errors, calls = [], []
        pg.on("pageerror", lambda error: errors.append(str(error)))
        pg.on("request", lambda r: calls.append(r.url) if r.method == "POST" and any(k in r.url for k in ("/api/chat", "/api/generate", "/api/s8", "/api/run", "/api/target")) else None)
        pg.goto(base + "/")
        pg.wait_for_function("!document.getElementById('attach').disabled")
        pid = pg.evaluate("sessionStorage.getItem('cont.project')")
        before = prov.calls
        if mode != "files":
            pg.fill("#q", Q)
        if mode != "question":
            with pg.expect_file_chooser() as fc:
                pg.click("#attach")
            fc.value.set_files([str(f)])
            pg.wait_for_function("document.querySelectorAll('#attached li').length===1 && !document.getElementById('send').disabled")
        with pg.expect_request(lambda r: r.method == "POST" and r.url.endswith("/api/draft")) as draft:
            pg.click("#send")
        body = draft.value.post_data_json
        assert body["project"] == pid
        assert body["text"] == (Q if mode != "files" else "이 자료를 함께 살펴보고 싶어요.")
        assert len(body["refs"]) == (0 if mode == "question" else 1)
        pg.wait_for_url(f"**/studio?project={pid}&draft=*")
        pg.wait_for_function("document.getElementById('t') && document.getElementById('t').value.length>0")
        assert pg.input_value("#t") == body["text"]
        if mode != "question":
            pg.wait_for_function("(n)=>document.getElementById('dref').textContent.includes(n)", arg=f.name)
        pg.wait_for_timeout(800)
        assert prov.calls == before and calls == [] and not errors, (calls, errors)                   # 초안 진입까지 모델·대화·계산 요청 없음
        browser.close()


def test_upload_that_reaches_the_attachment_limit_moves_focus_to_the_question(u0, tmp_path):
    """연결 개수 한도에 닿아 '자료 추가'를 더 쓸 수 없게 되면 포커스를 질문 입력칸으로 옮긴다(한도는 화면이 읽는 값을 2로 낮춰 흉내 낸다)."""
    base, prov = u0
    files = []
    for i in (1, 2):
        f = tmp_path / f"한도-{i}.txt"
        f.write_text(f"synthetic {i}", encoding="utf-8")
        files.append(str(f))
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = browser.new_page(viewport={"width": 390, "height": 844})
        _arm_chooser(pg)

        def low_limit(route):
            r = route.fetch()
            body = r.text()
            assert 'data-max-refs="' in body
            route.fulfill(response=r, body=re.sub(r'data-max-refs="\d+"', 'data-max-refs="2"', body))
        pg.route(base + "/", low_limit)
        pg.goto(base + "/")
        pg.wait_for_function("!document.getElementById('attach').disabled")
        pg.focus("#attach")
        with pg.expect_file_chooser() as fc:
            pg.keyboard.press("Enter")
        fc.value.set_files(files)
        pg.wait_for_function("document.querySelectorAll('#attached li').length===2 && !document.getElementById('send').disabled")
        assert pg.is_disabled("#attach") and pg.evaluate("document.activeElement.id") == "q"
        browser.close()


def test_legacy_entry_path_still_opens_studio_at_root(legacy):
    """CONT_START_UI=legacy 구성: '/'가 Studio를 바로 연다(되돌아가는 경로). 이전 UI 비교 캡처."""
    base, prov = legacy
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        for name, w, h in (("pc", 1440, 900), ("m390", 390, 844)):
            pg = b.new_page(viewport={"width": w, "height": h})
            pg.goto(base + "/"); pg.wait_for_selector("#t", timeout=15000)
            assert pg.locator("h1").count() == 0 or "무엇을 만들거나" not in pg.inner_text("body")
            _cap(pg, name, "0-legacy-root")
        b.close()


def test_sent_draft_is_not_refilled_after_reload(u0):
    """시작 화면 질문을 Studio에서 보낸 뒤 새로고침해도 같은 질문이 입력칸에 다시 채워지지 않는다(중복 실행 방지). 시험용 응답."""
    base, prov = u0
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1280, "height": 800})
        pg.goto(base + "/"); pg.wait_for_selector("#q"); pg.fill("#q", Q); pg.click("#send")
        pg.wait_for_url("**/studio?project=*draft=*", timeout=20000)
        pg.wait_for_function("document.getElementById('t').value.length>0", timeout=20000)
        assert "이전 화면에서 가져온" in pg.inner_text("#dref") and "FAB에서" not in pg.inner_text("#dref")
        before = prov.calls
        pg.click("#b")
        pg.wait_for_function("!/draft=/.test(location.search)&&document.getElementById('t').value===''", timeout=30000)
        pg.wait_for_function("document.getElementById('log').innerText.includes(%r)" % Q[:8], timeout=30000)
        import time as _t
        t_end = _t.time() + 30
        while prov.calls <= before and _t.time() < t_end:                                       # 화면 로그는 질문을 먼저 보여 준다. 모델 호출이 끝날 때까지 호출 횟수를 직접 기다린다(고정 대기 아님)
            _t.sleep(0.1)
        after_send = prov.calls
        assert after_send > before
        pg.reload(); pg.wait_for_selector("#t"); pg.wait_for_timeout(1500)
        assert pg.input_value("#t") == "" and pg.is_hidden("#dref")                            # 보낸 질문이 다시 채워지지 않는다
        assert prov.calls == after_send                                                         # 새로고침은 모델을 부르지 않는다
        b.close()


def test_old_project_links_open_studio_not_the_start_screen(u0, legacy):
    """예전 주소 /?project=…(및 draft)는 새 시작 화면이 아니라 Studio에서 그 프로젝트를 연다. 옛 진입 모드에서는 그대로 둔다."""
    import http.client
    import urllib.parse

    def get(base, path):
        u = urllib.parse.urlsplit(base)
        c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
        c.request("GET", path)
        r = c.getresponse(); r.read(); loc = r.getheader("Location"); c.close()
        return r.status, loc
    st, loc = get(u0[0], "/?project=proj-abc&draft=drf-0123456789abcdef")
    assert st == 302 and loc == "/studio?project=proj-abc&draft=drf-0123456789abcdef"
    assert get(u0[0], "/")[0] == 200                                              # 쿼리 없는 '/'는 새 시작 화면
    assert get(legacy[0], "/?project=proj-abc")[0] == 200                         # 옛 진입에서는 '/'가 Studio라 그대로 연다


def test_start_examples_show_short_titles_fill_the_full_sentence_and_fold_while_writing(u0):
    base, prov = u0
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(base + "/"); pg.wait_for_function("!document.getElementById('attach').disabled")
        calls0 = prov.calls
        assert pg.locator(".card").all_inner_texts() == ["뜨겁지 않은 손잡이", "덜 처지는 선반", "시원한 장치 상자", "부드럽게 닫히는 뚜껑"]
        w = pg.evaluate("['ask','examples'].map(i=>Math.round(document.getElementById(i).getBoundingClientRect().width))")
        assert 720 <= w[0] <= 820 and w[0] == w[1], w                                           # 입력과 예시가 같은 폭
        q = pg.evaluate("(()=>{const e=document.getElementById('q'),r=e.getBoundingClientRect(),a=document.getElementById('attach').getBoundingClientRect(),s=document.getElementById('send').getBoundingClientRect(),k=document.getElementById('ask').getBoundingClientRect();"
                        "return {rows:r.height/parseFloat(getComputedStyle(e).lineHeight),below:a.top>=r.bottom-1&&s.top>=r.bottom-1,left:a.left-k.left<40,right:k.right-s.right<40}})()")
        assert 2 <= q["rows"] <= 4.5 and q["below"] and q["left"] and q["right"], q                # 글 2~3줄, 아래 왼쪽 자료 추가·오른쪽 이어가기
        _cap(pg, "pc", "7-first")
        pg.click(".card >> nth=1")
        assert pg.input_value("#q") == "덜 처지는 선반을 만들고 싶어요" and pg.evaluate("document.activeElement.id") == "q"   # 문장이 들어가고 바로 고칠 수 있다
        assert not pg.evaluate("document.getElementById('examples').open")                       # 쓰기 시작하면 예시가 접힌다
        assert prov.calls == calls0                                                               # 예시 선택은 모델을 부르지 않는다
        _cap(pg, "pc", "8-writing")
        pg.click("#examples summary"); assert pg.is_visible(".card")                              # 다시 펼칠 수 있고, 그 뒤에는 자동으로 접지 않는다
        pg.type("#q", " 더"); assert pg.evaluate("document.getElementById('examples').open")
        pg.focus("#examples summary"); pg.keyboard.press("Enter"); assert not pg.is_visible(".card")   # 키보드로 여닫기
        pg.fill("#q", ""); assert not pg.evaluate("document.getElementById('examples').open") and not errs, errs
        b.close()


def test_files_only_in_a_new_project_does_not_carry_the_question_already_handed_to_another_project(u0, tmp_path):
    """같은 탭에서 프로젝트 A에 질문만 넘긴 뒤 시작 화면으로 돌아와 새 프로젝트 B에서 자료만 넘긴다.
    이미 넘긴 A의 질문이 질문칸에 다시 채워지거나 B의 초안에 실려 가면 안 된다. 아직 넘기지 않은 질문은 새로고침 뒤에도 남는다."""
    base, prov = u0
    f = tmp_path / "B자료.txt"
    f.write_text("synthetic B", encoding="utf-8")
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = browser.new_page(viewport={"width": 1280, "height": 720})
        _arm_chooser(pg)
        errors = []
        pg.on("pageerror", lambda error: errors.append(str(error)))
        pg.goto(base + "/")
        pg.wait_for_function("!document.getElementById('attach').disabled")
        pid_a = pg.evaluate("sessionStorage.getItem('cont.project')")
        pg.fill("#q", "아직 넘기지 않은 질문")
        pg.reload()
        pg.wait_for_function("!document.getElementById('attach').disabled")
        assert pg.input_value("#q") == "아직 넘기지 않은 질문"                                        # 넘기기 전 입력은 그대로 복원된다
        pg.fill("#q", Q)
        before = prov.calls
        with pg.expect_request(lambda r: r.method == "POST" and r.url.endswith("/api/draft")):
            pg.click("#send")
        pg.wait_for_url(f"**/studio?project={pid_a}&draft=*")
        pg.goto(base + "/")
        pg.wait_for_function("!document.getElementById('attach').disabled")
        assert pg.input_value("#q") == ""                                                            # 넘긴 질문은 시작 화면에 다시 채우지 않는다
        pg.click("#newtask")
        pg.fill("#project-name", "자료만 B")
        pg.click("#project-form button[type=submit]")
        pg.wait_for_function("(a)=>sessionStorage.getItem('cont.project')&&sessionStorage.getItem('cont.project')!==a", arg=pid_a)
        pid_b = pg.evaluate("sessionStorage.getItem('cont.project')")
        assert pg.input_value("#q") == ""
        with pg.expect_file_chooser() as fc:
            pg.click("#attach")
        fc.value.set_files([str(f)])
        pg.wait_for_function("document.querySelectorAll('#attached li').length===1 && !document.getElementById('send').disabled")
        with pg.expect_request(lambda r: r.method == "POST" and r.url.endswith("/api/draft")) as draft:
            pg.click("#send")
        body = draft.value.post_data_json
        assert body["project"] == pid_b and body["text"] == "이 자료를 함께 살펴보고 싶어요." and len(body["refs"]) == 1, body
        pg.wait_for_url(f"**/studio?project={pid_b}&draft=*")
        pg.wait_for_function("document.getElementById('t') && document.getElementById('t').value.length>0")
        assert pg.input_value("#t") == body["text"] and Q not in pg.inner_text("body")
        pg.wait_for_function("(n)=>document.getElementById('dref').textContent.includes(n)", arg=f.name)
        assert prov.calls == before and not errors, errors
        browser.close()


def test_recent_list_keeps_the_current_and_newest_projects_when_there_are_more_than_eight(u0):
    """프로젝트가 9개를 넘어도 방금 만든(지금 쓰는) 프로젝트가 새로고침 뒤 최근 작업 맨 위에 있고, 눌러서 그 프로젝트의 Studio가 열린다.
    예전에는 만든 순서의 앞 8개만 보여 새 프로젝트가 목록에서 빠졌다."""
    base, _ = u0
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = browser.new_page(viewport={"width": 1280, "height": 720})
        pg.goto(base + "/")
        pg.wait_for_function("!document.getElementById('attach').disabled")
        ids = pg.evaluate("""async()=>{const out=[];for(let i=1;i<=9;i++){const r=await fetch('/api/project',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:'목록 시험 '+i})});out.push((await r.json()).new_project.id)}return out}""")
        pg.click("#newtask")
        pg.fill("#project-name", "가장 새 프로젝트")
        pg.click("#project-create")
        pg.wait_for_function("document.getElementById('msg').textContent.includes('만들었습니다')")
        newest = pg.evaluate("sessionStorage.getItem('cont.project')")
        pg.reload()
        pg.wait_for_selector("#recent a")
        hrefs = pg.evaluate("[...document.querySelectorAll('#recent a')].map(a=>a.getAttribute('href').split('project=')[1])")
        assert len(hrefs) == 8 and hrefs[0] == newest and hrefs[1:4] == [ids[8], ids[7], ids[6]], hrefs
        assert pg.get_attribute("#recent a >> nth=0", "aria-current") == "true"
        pg.click("#recent a >> nth=0")
        pg.wait_for_url(f"**/studio?project={newest}")
        browser.close()

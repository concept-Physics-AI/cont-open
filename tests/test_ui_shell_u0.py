"""U0: 새 공통 UI 틀과 일반 진입. 일반 시작 주소('/')가 새 시작 화면이고, 세 공간이 같은 상단 틀을 쓰며, 기존 기능(프로젝트 목록·질문 초안·Studio 열기)에
연결된다. 합성 데이터·테스트용 응답. 캡처는 CONT_EVIDENCE_DIR/captures/u0/ (있을 때만)."""
import json
import os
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

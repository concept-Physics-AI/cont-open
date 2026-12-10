"""공개 UI 기준 화면의 API 기준 주소 설정(CONT_API_BASE): 기본 동작 동일, 접두, 연결 필요 안내, 개발 정보의 화면·서버 SHA.
Chrome/Playwright가 없으면 건너뛴다. 아래 시험은 이 저장소 코드에서만 통과를 주장하며 실제 공개 배포·CORS·인증은 다루지 않는다."""
from __future__ import annotations

import json
import re
import threading

import pytest

from cont.view.phys3d import page as page_mod
from cont.view.phys3d import server as server_mod
from cont.view.phys3d.app_js import APP_JS
from cont.view.phys3d.server import make_server

FAKE_API = "http://api.example.test"


def _cfg(html: str) -> dict:
    m = re.search(r'<script type="application/json" id="cfg">(.*?)</script>', html, re.S)
    return json.loads(m.group(1))


def test_page_default_has_empty_api_base(monkeypatch):
    monkeypatch.delenv("CONT_API_BASE", raising=False)
    cfg = _cfg(page_mod.page())
    assert cfg["api_base"] == "" and isinstance(cfg["screen_sha"], str)


def test_page_reads_env_and_strips_trailing_slash(monkeypatch):
    monkeypatch.setenv("CONT_API_BASE", f"{FAKE_API}/ ")
    assert _cfg(page_mod.page())["api_base"] == FAKE_API


def test_page_cfg_cannot_break_out_of_script(monkeypatch):
    html = page_mod.page("</script><b>x", "s")
    assert html.count("</script><b>x") == 0 and _cfg(html)["api_base"] == "</script><b>x"


def test_every_api_fetch_goes_through_apiurl():
    assert "fetch('/api/" not in APP_JS and 'fetch("/api/' not in APP_JS and 'href="/api/' not in APP_JS
    assert APP_JS.count("fetch(apiUrl(") >= 12


def test_no_secret_names_in_screen_config():
    cfg = page_mod.page("x", "y").lower()
    assert "api_key" not in cfg and "secret" not in cfg


sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture()
def serve(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    started = []

    def _make(page_args=None):
        if page_args is not None:
            monkeypatch.setattr(server_mod, "page", lambda: page_mod.page(*page_args))
        srv = make_server(0, "api-base-test")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        started.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}"

    yield _make
    for s in started:
        s.shutdown()
        s.server_close()


@pytest.fixture()
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        yield b
        b.close()


def _open(browser, url):
    pg = browser.new_page(viewport={"width": 1400, "height": 900})
    pg.errs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    pg.goto(url)
    return pg


def test_default_requests_are_same_origin_paths(browser, serve, monkeypatch):
    monkeypatch.delenv("CONT_API_BASE", raising=False)
    base = serve()
    pg = _open(browser, base + "/?example=beam")
    pg.wait_for_function("document.getElementById('ri_sha').textContent !== '확인 중'")
    urls = pg.evaluate("window.__reqlog.map(r=>r.url)")
    assert urls and all(u.startswith("/api/") for u in urls), urls
    assert "/api/info" in urls
    assert pg.is_hidden("#connreq") and pg.is_enabled("#chatsend")
    assert pg.text_content("#ri_base") == "같은 출처(기본)"
    assert not pg.errs


def test_base_set_prefixes_every_request(browser, serve, monkeypatch):
    api = serve()                                         # 기준 주소 쪽 서버(실제 서버 코드)
    seen = []

    def handler(route):
        r = route.request
        path = r.url[len(FAKE_API):]
        seen.append(path)
        cors = {"access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*"}
        if r.method == "OPTIONS":
            return route.fulfill(status=204, headers=cors)
        resp = browser_ctx[0].request.fetch(api + path, method=r.method, data=r.post_data, headers={"content-type": "application/json"} if r.post_data else None)
        route.fulfill(status=resp.status, headers={**cors, "content-type": resp.headers.get("content-type", "application/json")}, body=resp.body())

    ui = serve((FAKE_API + "/", "a" * 40))
    pg = browser.new_page(viewport={"width": 1400, "height": 900})
    browser_ctx = [pg.context]
    pg.context.route(FAKE_API + "/**", handler)
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(ui + "/?example=beam")
    pg.wait_for_function("document.getElementById('ri_sha').textContent !== '확인 중'")
    urls = pg.evaluate("window.__reqlog.map(r=>r.url)")
    assert urls and all(u.startswith(FAKE_API + "/api/") for u in urls), urls
    assert "/api/info" in seen and any(p.startswith("/api/beam") for p in seen)
    assert pg.is_hidden("#connreq") and pg.is_enabled("#chatsend")
    assert pg.text_content("#ri_base") == FAKE_API
    assert not errs


def test_unreachable_base_shows_connection_required(browser, serve):
    ui = serve(("http://127.0.0.1:1", "b" * 40))
    pg = _open(browser, ui + "/?example=beam")
    pg.wait_for_selector("#connreq:not([hidden])", timeout=15000)
    assert "서버에 연결할 수 없습니다(연결 필요)" in pg.inner_text("#connreq")
    assert pg.is_disabled("#chatsend") and pg.is_disabled("#chatin")
    assert all(pg.locator("#cases button").nth(i).is_disabled() for i in range(pg.locator("#cases button").count()))
    assert "연결 필요" in pg.inner_text("#ready")
    assert pg.evaluate("window.__conn") == "lost"
    assert pg.text_content("#ri_screen") == "b" * 12


def test_dev_info_shows_screen_and_server_sha(browser, serve, monkeypatch):
    monkeypatch.delenv("CONT_API_BASE", raising=False)
    probe = serve()
    pg = _open(browser, probe + "/?example=beam")
    pg.wait_for_function("document.getElementById('ri_sha').textContent !== '확인 중'")
    server_sha = pg.evaluate("fetch('/api/info').then(r=>r.json()).then(j=>j.code_sha)")
    pg.close()
    same = serve((None, server_sha))
    pg = _open(browser, same + "/?example=beam")
    pg.wait_for_function("document.getElementById('ri_sha').textContent !== '확인 중'")
    assert pg.get_attribute("#runinfo", "open") is None                       # 일반 화면은 접힌 채 간결
    assert pg.text_content("#ri_screen") == server_sha[:12] and "같음" in pg.text_content("#ri_cmp")
    outside = pg.evaluate("[...document.querySelectorAll('header, #vp, .chat, #evid')].map(e=>e.innerText).join(' ')")
    assert "SHA" not in outside
    pg.close()
    diff = serve((None, "f" * 40))
    pg = _open(browser, diff + "/?example=beam")
    pg.wait_for_function("document.getElementById('ri_sha').textContent !== '확인 중'")
    assert "다름" in pg.text_content("#ri_cmp")

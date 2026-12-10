"""화면 상태 유지·저장 표시·저장 직렬화를 실제 브라우저로 확인한다(CAD 엔진 없이도 도는 범위).
Chrome/Playwright가 없으면 건너뛴다."""
from __future__ import annotations

import shutil
import threading

import pytest

from cont.view.phys3d.server import make_server

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    srv = make_server(0, "ux-test")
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
        except Exception as e:                                           # 브라우저가 설치되지 않은 환경
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        pg = b.new_page(viewport={"width": 1280, "height": 800})
        errs: list[str] = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(base + "/?example=beam")
        try:
            pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=15000)
        except Exception:
            pytest.skip("이 환경의 브라우저에서 3D 장면을 준비하지 못했다(WebGL 없음)")
        pg.errs = errs
        yield pg
        b.close()


def _ready(pg):
    pg.wait_for_function("window.__phys.ready === true", timeout=15000)


def test_switching_beam_and_plate_does_not_erase_plate_work(page):
    page.click("#cases button[data-kind='heat']")
    page.wait_for_function("window.__phys.S.kind === 'heat'")
    _ready(page)
    page.evaluate("window.__phys.CH.holes = [{d: 8, x: 20, y: 20}, {d: 6, x: 60, y: 30}]")
    page.click("#cases button[data-kind='beam']")
    page.wait_for_function("window.__phys.S.kind === 'beam'")
    _ready(page)
    page.click("#cases button[data-kind='heat']")
    page.wait_for_function("window.__phys.S.kind === 'heat'")
    _ready(page)
    page.wait_for_function("window.__phys.CH.holes.length === 2", timeout=5000)
    assert page.evaluate("window.__phys.CH.holes.map(h => h.d)") == [8, 6]
    assert "그대로 유지했습니다" in page.inner_text("#msgs")
    assert page.errs == []


def test_save_state_is_visible_saved_then_failed_then_recovers(page):
    page.evaluate("window.__phys.saveSession()")
    page.wait_for_function("document.getElementById('sessid').dataset.state === 'saved'", timeout=8000)
    assert "저장됨" in page.inner_text("#sessid")
    page.route("**/api/session", lambda r: r.fulfill(status=500, content_type="application/json", body='{"error": "디스크 공간 없음"}') if r.request.method == "POST" else r.continue_())
    page.evaluate("window.__phys.saveSession()")
    page.wait_for_function("document.getElementById('sessid').dataset.state === 'failed'", timeout=8000)
    assert "저장 실패" in page.inner_text("#sessid") and "디스크 공간 없음" in page.inner_text("#msgs")
    page.unroute("**/api/session")
    page.evaluate("window.__phys.saveSession()")
    page.wait_for_function("document.getElementById('sessid').dataset.state === 'saved'", timeout=8000)
    assert page.errs == []


def test_connection_error_is_shown_as_save_failure(page):
    page.route("**/api/session", lambda r: r.abort() if r.request.method == "POST" else r.continue_())
    page.evaluate("window.__phys.saveSession()")
    page.wait_for_function("document.getElementById('sessid').dataset.state === 'failed'", timeout=8000)
    assert "저장 실패" in page.inner_text("#sessid")


def test_rapid_changes_are_saved_one_at_a_time_and_coalesced(page):
    page.evaluate("window.__inflight = 0; window.__maxInflight = 0; window.__posts = 0")
    page.evaluate("""() => { const f = window.fetch; window.fetch = async (u, o) => {
        if (String(u).includes('/api/session') && o && o.method === 'POST') {
            window.__posts++; window.__inflight++; window.__maxInflight = Math.max(window.__maxInflight, window.__inflight);
            await new Promise(r => setTimeout(r, 250));
            try { return await f(u, o); } finally { window.__inflight--; }
        }
        return f(u, o); }; }""")
    page.evaluate("for (let i = 0; i < 8; i++) window.__phys.saveSession()")
    page.wait_for_function("document.getElementById('sessid').dataset.state === 'saved' && window.__inflight === 0", timeout=10000)
    page.wait_for_timeout(800)
    assert page.evaluate("window.__maxInflight") == 1
    assert 1 <= page.evaluate("window.__posts") <= 2                      # 8번 요청 → 진행 중 1번 + 묶은 변경 1번
    assert page.errs == []

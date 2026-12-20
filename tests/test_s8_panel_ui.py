"""Studio '엔진 계산' 패널 — 화면에서 입력 → 검사 → 실행 → 결과 표시 → 저장 → 서버 재시작 → 저장된 결과 열기(엔진 호출 0) → 다시 계산.
엔진 응답은 테스트용 응답 서비스(테스트 모드)다. 실제 S8 실행 증거가 아니다."""
from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")       # Playwright가 없는 환경에서는 수집 오류가 아니라 건너뜀(필수 브라우저 작업에서는 실패로 바뀐다)
from s8_fake import FakeS8
from test_s8_connection import NoGen, NoLLM, serve
from cont.dialogue import studio_chat as sc

SHOTS = os.environ.get("CONT_SHOTS")


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox"])
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        yield b
        b.close()


def _page(browser, port, w=1440, h=900):
    ctx = browser.new_context(viewport={"width": w, "height": h})
    pg = ctx.new_page()
    pg.errs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    pg.goto(f"http://127.0.0.1:{port}/")
    pg.wait_for_selector("#s8b", state="attached")
    return ctx, pg


def _shot(pg, name):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=str(Path(SHOTS) / name))


def test_panel_runs_saves_reopens_without_engine_calls_and_recalculates_explicitly(tmp_path, browser):
    fake = FakeS8()
    srv, port = serve(tmp_path, fake.url)
    try:
        ctx, pg = _page(browser, port)
        pg.evaluate("document.getElementById('mm').open=true")
        pg.click("#s8b")
        pg.wait_for_function("document.getElementById('s8c').textContent.indexOf('개발용 연결')>=0")
        assert "사용 배포본 DI-08@0.2.0" in pg.inner_text("#s8c") and "엔진 주소 설정됨" in pg.inner_text("#s8c")
        assert "두 층 + 계면 열저항" in pg.inner_text("#s8sc")
        pg.click("#s8go")                                                                  # 빈 입력은 기본값으로 채우지 않고 막는다
        assert "빈 칸" in pg.inner_text("#s8m") and fake.requests == []
        pg.click("#s8ex")
        pg.click("#s8ck")
        pg.wait_for_function("document.getElementById('s8m').textContent.indexOf('입력 검사 통과')>=0")
        assert fake.call_count("POST", "/check") == 1 and fake.run_file_count() == 0
        pg.click("#s8go")
        pg.wait_for_function("document.getElementById('s8r').textContent.indexOf('계산 완료')>=0", timeout=20000)
        pg.evaluate("()=>{const d=document.querySelector('#s8r details');if(d)d.open=true}")      # 엔진·해시는 '입력·근거' 상세 안에 있다
        txt = pg.inner_text("#s8r")
        assert "방금 실행한 결과(엔진 호출)" in txt and "DI-08@0.2.0" in txt and "실행 ID(run_id)" in txt and "s8r-001" in txt and "34" in txt
        assert pg.locator("#s8r svg polyline").count() == 1 and "온도 T (K)" in pg.inner_html("#s8r") and "위치 x (m)" in pg.inner_html("#s8r")
        assert "저장된 엔진 결과" in pg.inner_text("#s8l") or "s8r-001" in pg.inner_text("#s8l")
        _shot(pg, "s8_panel_result_1440.png")
        n_calls, n_runs = fake.call_count(), fake.run_file_count()
        ctx.close()
        srv.shutdown()
        srv.server_close()
        # ---- ConT 서버 재시작 → 프로젝트 다시 열기 → 저장된 결과 열기: 엔진 호출 0 ----
        srv, port = serve(tmp_path, fake.url)
        ctx, pg = _page(browser, port)
        pg.evaluate("document.getElementById('mm').open=true")
        pg.click("#s8b")
        pg.wait_for_selector("#s8l button[data-o]")
        pg.click("#s8l button[data-o='s8r-001']")
        pg.wait_for_function("document.getElementById('s8r').textContent.indexOf('저장된 결과(엔진을 호출하지 않고 열었음)')>=0")
        assert "계산 완료" in pg.inner_text("#s8r") and pg.locator("#s8r svg polyline").count() == 1
        assert "계면 온도차" in pg.inner_text("#s8r") and "3D 온도장이 아닙니다" in pg.inner_text("#s8r")
        assert fake.call_count() == n_calls and fake.run_file_count() == n_runs
        assert pg.input_value("#s8_flux") == "100000"                                      # 저장된 입력이 화면에 되살아난다
        # ---- 명시적 다시 계산 ----
        pg.click("#s8re")
        pg.wait_for_function("document.getElementById('s8l').textContent.indexOf('s8r-002')>=0", timeout=20000)
        pg.wait_for_function("document.getElementById('s8r').textContent.indexOf('s8r-002')>=0 && document.getElementById('s8r').textContent.indexOf('계산 완료')>=0", timeout=20000)
        assert "다시 계산 · 기준 s8r-001" in pg.inner_text("#s8r") and fake.run_file_count() == n_runs + 1
        assert pg.errs == []
        ctx.close()
    finally:
        srv.shutdown()
        fake.stop()


def test_panel_shows_unconfigured_failed_and_interrupted_states(tmp_path, browser):
    srv, port = serve(tmp_path, "")
    try:
        ctx, pg = _page(browser, port)
        pg.evaluate("document.getElementById('mm').open=true")
        pg.click("#s8b")
        pg.wait_for_function("document.getElementById('s8c').textContent.indexOf('주소가 설정되지')>=0")
        assert pg.is_disabled("#s8go") and pg.is_disabled("#s8ck") and "저장된 엔진 결과가 없습니다" in pg.inner_text("#s8l")
        ctx.close()
    finally:
        srv.shutdown()
    fake = FakeS8()
    fake.fail_reason = "timeout"
    srv, port = serve(tmp_path, fake.url)
    try:
        ctx, pg = _page(browser, port)
        pg.evaluate("document.getElementById('mm').open=true")
        pg.click("#s8b")
        pg.click("#s8ex")
        pg.click("#s8go")
        pg.wait_for_function("document.getElementById('s8r').textContent.indexOf('실패')>=0", timeout=20000)
        assert "timeout" in pg.inner_text("#s8r") and "정상 결과로 표시하지 않습니다" in pg.inner_text("#s8r") and pg.locator("#s8r svg").count() == 0
        _shot(pg, "s8_panel_failed_1440.png")
        ctx.close()
    finally:
        srv.shutdown()
        fake.stop()


def test_panel_fits_a_phone_width(tmp_path, browser):
    fake = FakeS8()
    srv, port = serve(tmp_path, fake.url)
    try:
        ctx, pg = _page(browser, port, 390, 844)
        # 열전도 계산 버튼은 입력칸 위 칩이라 왼쪽 목록(좁은 화면에서는 닫힘)을 열지 않는다
        pg.evaluate("document.getElementById('mm').open=true")
        pg.click("#s8b")
        pg.wait_for_function("document.getElementById('s8c').textContent.indexOf('개발용 연결')>=0")
        pg.click("#s8ex")
        pg.click("#s8go")
        pg.wait_for_function("document.getElementById('s8r').textContent.indexOf('계산 완료')>=0", timeout=20000)
        assert pg.evaluate("document.documentElement.scrollWidth") <= 392                  # 가로 넘침 없음
        _shot(pg, "s8_panel_result_390.png")
        ctx.close()
    finally:
        srv.shutdown()
        fake.stop()

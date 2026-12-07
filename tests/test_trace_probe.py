"""추적 연결 확인용: CONT_TRACE_PROBE=1일 때만 일부러 실패한다(평소에는 건너뜀). 실패 시 trace·JUnit이 남는지 보는 데 쓴다. 브라우저는 다른 화면 시험처럼 시험보다 오래 사는 fixture로 연다."""
import os

import pytest

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def br():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.mark.skipif(os.environ.get("CONT_TRACE_PROBE") != "1", reason="추적 확인 전용(CONT_TRACE_PROBE=1)")
def test_trace_probe_fails_on_purpose(br):
    ctx = br.new_context()
    pg = ctx.new_page()
    pg.set_content("<h1 id=x>trace probe</h1>")
    assert pg.inner_text("#x") == "일부러 다른 값"

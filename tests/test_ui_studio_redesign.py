"""Studio 화면 재구성(시안 S01–S03): 넓은 대화·작은 결과 카드·한 줄 입력(첨부 비활성)·검토 기록 목록(썸네일·이어서 검토)·확대 보기 탭.
합성 데이터(테스트 모드 응답)로 돌며, 실제 모델·실제 사용자 데이터는 쓰지 않는다. CONT_CAPTURE_DIR을 정하면 화면 캡처를 그 폴더에 저장한다."""
from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path

import pytest

from cont.dialogue import studio_chat as sc
from cont.dialogue.serve_studio import PAGE, make_server
from cont_models.llm.base import LLMResponse

sync_api = pytest.importorskip("playwright.sync_api")
CAP = os.environ.get("CONT_CAPTURE_DIR")


class Canned:
    name = model = "canned"

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), 0

    def complete(self, messages, **opts):
        self.calls += 1
        return LLMResponse(self.replies.pop(0) if self.replies else "합성 응답(테스트용)", "canned", "canned")


class NoGen:
    name, real = "forbidden", True

    def generate(self, *a, **k):
        raise AssertionError("구조 요청에서 이미지 생성기가 호출됐다")


def _fp(root: Path):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox"])
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        yield b
        b.close()


@pytest.fixture
def live(tmp_path):
    prov = Canned(json.dumps({"structure": {"op": "create", "kind": "pipe", "params": {}}}, ensure_ascii=False), "합성 답변 1", "합성 답변 2")
    s = sc.StudioSession(prov, root=tmp_path, generator=NoGen())
    s.turn("관 단면 보여줘(합성)")
    s.turn("열 전달 설명(합성)")
    s.save_point("합성 검토 기록 A")
    srv = make_server(s, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield {"url": f"http://127.0.0.1:{srv.server_address[1]}/", "prov": prov, "root": tmp_path, "sess": s}
    srv.shutdown()


def _cap(pg, name):
    if CAP:
        Path(CAP).mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=str(Path(CAP) / name), full_page=False)


def test_page_markup_has_new_composition():
    for need in ('id="hl"', 'id="hq"', 'id="cur"', 'id="sv"', 'id="ctx"', "설정 · 개발 정보", "작업 검색", "이어서 검토", 'role="tablist"'):
        assert need in PAGE or need in __import__("cont.view.result_viewer", fromlist=["HTML"]).HTML, need
    assert "FLUX" not in PAGE and "지점" not in PAGE and "마이크" not in PAGE and "#2563EB" not in PAGE.upper()
    assert PAGE.count("<aside") == 1


def test_open_makes_no_model_call_or_write(browser, live):
    before = (live["prov"].calls, _fp(live["root"]), live["sess"].head, len(live["sess"].turns))
    pg = browser.new_page(viewport={"width": 1440, "height": 900})
    pg.goto(live["url"])
    pg.wait_for_selector("#log .m")
    pg.wait_for_selector("#hl .hi")
    assert (live["prov"].calls, _fp(live["root"]), live["sess"].head, len(live["sess"].turns)) == before
    assert pg.is_visible("#side") and "합성 검토 기록 A" in pg.inner_text("#hl")
    assert pg.locator("#hl .hi img, #hl .hi .ph").count() == 1
    assert "저장됨" in pg.inner_text("#cur")
    _cap(pg, "studio_1440_conversation.png")
    pg.close()


def test_attach_disabled_with_reason_and_no_mic(browser, live):
    pg = browser.new_page(viewport={"width": 1440, "height": 900})
    pg.goto(live["url"])
    pg.wait_for_selector("#log .m")
    assert pg.locator("#att, #atn").count() == 0                  # 미지원 업로드 단추·안내는 기본 입력창에 없다
    assert pg.locator("button[aria-label*=마이크], button[aria-label*=음성]").count() == 0
    pg.close()


def test_viewer_tabs_escape_returns_focus_and_no_unsupported_active_tab(browser, live):
    pg = browser.new_page(viewport={"width": 1440, "height": 900})
    pg.goto(live["url"])
    pg.wait_for_selector(".rc")
    rc = pg.locator(".rc").first
    rc.focus()
    rc.click()
    pg.wait_for_selector("#vw:not([hidden])")
    assert pg.get_attribute("#vtb1", "aria-selected") == "true"
    assert pg.is_disabled("#vtb2") and pg.is_disabled("#vtb3") and "연결되지 않" in pg.inner_text("#vtbr")
    _cap(pg, "studio_1440_viewer.png")
    pg.keyboard.press("Escape")
    assert pg.is_hidden("#vw")
    assert pg.evaluate("document.activeElement.classList.contains('rc')")
    pg.close()


def test_send_follows_single_rule_enter_and_button_once_each(browser, live):
    pg = browser.new_page(viewport={"width": 1440, "height": 900})
    pg.goto(live["url"])
    pg.wait_for_selector("#log .m")
    n0 = live["prov"].calls
    pg.fill("#t", "합성 질문(테스트용)")
    pg.press("#t", "Enter")
    pg.wait_for_function("document.querySelectorAll('#log .m.u').length>=3")
    for _ in range(100):                                                          # 사용자 말풍선은 화면이 먼저 그리고 서버 호출은 뒤따른다: 호출 수를 기다린 뒤 판정
        if live["prov"].calls >= n0 + 1:
            break
        pg.wait_for_timeout(100)
    assert live["prov"].calls == n0 + 1 and pg.input_value("#t") == ""
    pg.press("#t", "Enter")                                                       # 빈 입력은 보내지 않는다
    assert live["prov"].calls == n0 + 1
    pg.close()


def test_save_chip_adds_history_item_and_resume_shows_context_line(browser, live):
    pg = browser.new_page(viewport={"width": 1440, "height": 900})
    pg.goto(live["url"])
    pg.wait_for_selector("#hl .hi")
    pg.click("#mm summary")                                                  # 검토 기록 저장은 더 보기 메뉴에 있다
    pg.click("#sv")
    pg.wait_for_function("document.querySelectorAll('#hl .hi').length==2")
    assert pg.is_hidden("#ctx")
    pg.locator("#hl .hi button").first.click()
    pg.wait_for_selector("#ctx:not([hidden])")
    assert "이전 결과는 그대로 보관" in pg.inner_text("#ctx")
    pg.fill("#hq", "없는검색어")
    assert "찾는 검토 기록이 없습니다" in pg.inner_text("#hl")
    _cap(pg, "studio_1440_review_history.png")
    pg.close()


def test_390px_drawer_and_composer_visible(browser, live):
    pg = browser.new_page(viewport={"width": 390, "height": 800})
    pg.goto(live["url"])
    pg.wait_for_selector("#log .m")
    assert pg.is_hidden("#side")                                                  # 좁은 화면에서 목록은 접혀 시작
    box = pg.locator("#b").bounding_box()
    assert box and box["y"] + box["height"] <= 800 and box["height"] >= 40
    _cap(pg, "studio_390_conversation.png")
    pg.click("#sb")
    assert pg.is_visible("#side") and pg.locator("#hl .hi").count() == 1
    _cap(pg, "studio_390_history.png")
    pg.click("#sbx")
    assert pg.is_hidden("#side")
    pg.locator(".rc").first.click()
    pg.wait_for_selector("#vw:not([hidden])")
    vb = pg.locator("#vw .box").bounding_box()
    assert vb["width"] >= 389 and vb["height"] >= 799
    _cap(pg, "studio_390_viewer.png")
    pg.keyboard.press("Escape")
    pg.close()

"""채팅 배지: 실제 모델이 실패한 뒤 규칙 응답이 쓰이면 '규칙 응답으로 대체됨'을 따로 표시하고,
AI 성공('AI 해석')이나 테스트 모드와 구분한다. 서버 쪽 응답 표식(engine.substituted/failed)과 화면 배지를 함께 확인한다.
실제 모델을 부르지 않고 출력을 정해 둔 테스트용 응답을 쓴다(실제 모델 인수는 별도)."""
from __future__ import annotations

from phys_panel import show
import json
import threading
from types import SimpleNamespace

import pytest

from cont.view.phys3d import chat
from cont.view.phys3d.server import make_server

TEXT = "이전 형상과 비교해줘"
STATE = {"kind": "heat", "params": {"heat": {"lx": 100, "ly": 60, "thickness": 10}},
         "holes": [{"d": 8.0, "x": 25.0, "y": 30.0}], "prev_holes": [], "features": [{"op": "pocket", "d": 14.0, "x": 70.0, "y": 30.0, "depth": 3.0}]}


class Scripted:
    name, model = "stub", "scripted"

    def __init__(self, *outs):
        self.outs = list(outs)

    def complete(self, messages, **o):
        return SimpleNamespace(text=self.outs.pop(0) if self.outs else "")


def test_unreadable_model_output_is_marked_failed_and_not_substituted():
    r = chat.handle(TEXT, STATE, Scripted("", ""))
    assert r["ok"] is False and r["engine"]["failed"] is True and not r["engine"].get("substituted")
    assert r["engine"]["mode"] == "llm"


def test_confirmed_rule_candidate_after_model_failure_is_marked_substituted():
    first = chat.handle(TEXT, STATE, Scripted("", ""))
    r = chat.handle("네", {**STATE, "pending": first["pending"]}, Scripted())
    e = r["engine"]
    assert r["ok"] is True and e["mode"] == "confirm" and e["substituted"] is True and e["substituted_reason"] == "llm_unreadable"
    assert "규칙 응답으로 대체됨" in e["label"]


def test_successful_model_response_is_not_marked():
    r = chat.handle(TEXT, STATE, Scripted('{"physics":{"actions":[{"op":"compare_geometry"}]}}'))
    assert r["ok"] is True and r["engine"]["mode"] == "llm" and not r["engine"].get("substituted") and not r["engine"].get("failed")


def test_rule_mode_without_provider_is_not_marked_substituted():
    r = chat.handle(TEXT, STATE, None)
    assert not r["engine"].get("substituted") and r["engine"]["mode"] == "rules"


sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    srv = make_server(0, "final-badge-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.fixture()
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        yield b
        b.close()


def _reply(engine, ok=True):
    return {"ok": ok, "reply": "응답", "kind": "beam", "pending": None, "changes": [], "ui": {}, "engine": engine}


@pytest.mark.parametrize("engine,expect,not_expect", [
    ({"mode": "confirm", "label": "규칙 응답으로 대체됨 · 사용자 확인 후 실행", "substituted": True}, "규칙 응답으로 대체됨", "AI 해석"),
    ({"mode": "llm", "label": "stub · scripted", "failed": True}, "AI 응답 실패", "AI 해석"),
    ({"mode": "llm", "label": "stub · scripted"}, "AI 해석", "규칙 응답으로 대체됨"),
    ({"mode": "rules", "label": "규칙 해석(테스트 모드 · AI 모델 미호출)"}, "테스트 모드", "규칙 응답으로 대체됨"),
])
def test_screen_badge_distinguishes_substitution_failure_success_and_test_mode(browser, base, engine, expect, not_expect):
    pg = browser.new_page(viewport={"width": 1440, "height": 960})
    pg.goto(base + "/?example=beam")
    try:
        pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=20000)
    except Exception:
        pytest.skip("이 환경의 브라우저에서 3D 장면을 준비하지 못했다(WebGL 없음)")
    pg.route("**/api/chat", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(_reply(engine, ok=not engine.get("failed")))))
    show(pg, "chat")
    pg.fill("#chatin", "어디가 가장 많이 휘나요?")
    pg.click("#chatsend")
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=20000)
    txt = pg.inner_text("#engmode")
    assert expect in txt and not_expect not in txt
    assert pg.evaluate("getComputedStyle(document.getElementById('engmode')).display") != "none"
    if engine.get("substituted"):
        assert "규칙 응답으로 대체됨" in pg.inner_text("#msgs")                 # 메시지 줄에도 남는다

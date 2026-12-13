"""보기 상태가 보·열 사이에서 섞이지 않고, 복원 전후에 표시 영역 크기·선택 위치가 같은지(소프트웨어 렌더러 SwiftShader에서의 자동 시험).
- 보의 변형 표시 배율은 보에만 해당한다: 열 화면에는 보이지 않고, 열 세션에 저장되지 않으며, 보→열→보 이동에서 보의 배율·선택·카메라가 서로 새지 않는다.
- 복원한 화면의 표시 영역 크기가 저장 전과 같고(결과 표시줄이 캔버스를 줄이지 않음) 같은 화면 좌표의 클릭이 같은 부위를 고른다."""
from __future__ import annotations

import threading

import pytest
from phys_panel import show

from cont.view.phys3d.server import make_server
from test_phys3d_final_restore import _heat_scenario, _open, _restored, _save, _say  # noqa: F401

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    srv = make_server(0, "view-state-test")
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


SAVED_VIEW = "async sid=>{const j=await (await fetch('/api/session?id='+sid)).json();return j.state.view}"


def test_beam_scale_does_not_leak_into_heat_and_back(browser, base):
    p = _open(browser, base + "/?example=beam")
    _say(p, "가운데에 2000N을 걸어줘")
    p.evaluate("(()=>{const q=window.__phys;q.S.auto=false;q.S.scale=30;q.S.sel=3;q.V1.selPart=3;q.S.partRef&&0})()")
    beam_cam = p.evaluate("JSON.parse(JSON.stringify(window.__phys.V1.cam))")
    p.click("#cases button[data-kind=heat]")
    p.wait_for_function("window.__phys.S.kind==='heat' && window.__phys.ready===true", timeout=30000)
    assert p.evaluate("document.getElementById('scalerow').hidden") is True                              # 열 화면에는 보의 변형 배율이 보이지 않는다
    assert p.evaluate("window.__phys.S.sel") == -1                                                       # 보에서 고른 부위가 열 화면에 남지 않는다
    heat_cam = p.evaluate("JSON.parse(JSON.stringify(window.__phys.V1.cam))")
    assert heat_cam["dist"] != beam_cam["dist"]                                                          # 카메라도 열 대상에 맞게 새로 맞춤(보의 카메라가 새지 않음)
    sid = _save(p)
    v = p.evaluate(SAVED_VIEW, sid)
    assert "value" not in (v.get("scale") or {}) and "auto" not in (v.get("scale") or {})                # 열 세션에는 보의 배율이 저장되지 않는다
    assert p.evaluate("window.__phys.contract().view").get("scale") is None                              # 공통 계약에도 열의 배율 필드는 없다
    p.click("#cases button[data-kind=beam]")
    p.wait_for_function("window.__phys.S.kind==='beam' && window.__phys.ready===true", timeout=30000)
    assert p.evaluate("window.__phys.S.scale") == 30 and p.evaluate("window.__phys.S.auto") is False    # 보의 배율은 열에 다녀와도 그대로(열이 덮지 않음)
    assert p.evaluate("window.__phys.S.sel") == -1                                                       # 선택은 대상 전환마다 새로(오래된 선택 ID 없음)
    # 열 세션 복원은 보의 배율을 만들지 않는다
    q = _open(browser, f"{base}/?session={sid}")
    _restored(q)
    assert q.evaluate("window.__phys.S.kind") == "heat" and q.evaluate("document.getElementById('scalerow').hidden") is True


@pytest.mark.parametrize("src", ["beam", "heat"])
def test_restored_canvas_size_and_pick_match_saved_screen_at_1366x768(browser, base, src):
    def open_small(url):
        pg = browser.new_page(viewport={"width": 1366, "height": 768})
        pg.errs = []
        pg.goto(url)
        pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=30000)
        return pg
    a = open_small(base + "/?example=beam")
    if src == "beam":
        _say(a, "가운데에 2000N을 걸어줘")
    else:
        _heat_scenario(a, "field", "mid")
    a.wait_for_timeout(600)
    size_a = a.evaluate("(()=>{const c=document.getElementById('cv');return [c.clientWidth,c.clientHeight]})()")
    show(a, "chat"); a.wait_for_timeout(500)                                                             # 보조 패널 열림 상태는 저장하지 않으므로 두 창을 같은 상태로 맞춘다
    size_a = a.evaluate("(()=>{const c=document.getElementById('cv');return [c.clientWidth,c.clientHeight]})()")
    sid = _save(a)
    b = open_small(f"{base}/?session={sid}")
    _restored(b)
    show(b, "chat")                                                                                      # 보조 패널 열림 상태는 저장하지 않으므로, 저장 때(대화 사용 중)와 같은 상태로 맞춘다
    b.wait_for_timeout(500)
    size_b = b.evaluate("(()=>{const c=document.getElementById('cv');return [c.clientWidth,c.clientHeight]})()")
    assert size_a == size_b, (size_a, size_b)                                                            # 복원 때문에 표시 영역이 달라지지 않는다
    # 같은 화면 좌표(캔버스 중앙)의 클릭이 같은 부위를 고른다
    for pg in (a, b):
        box = pg.evaluate("(()=>{const r=document.getElementById('cv').getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]})()")
        pg.mouse.click(box[0], box[1])
        pg.wait_for_timeout(400)
    sa, sb = (pg.evaluate("window.__phys.S.sel") for pg in (a, b))
    assert sa == sb

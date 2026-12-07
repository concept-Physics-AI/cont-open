"""FAB → Physics → FAB 왕복(U2·U3): 같은 프로젝트·블록·기준 하중·결과 참조가 유지되는지 실제 게이트웨이 한 출처에서 확인한다.
계산은 실제 Physics 서버(해석해)가 한다. 늦은 응답·삭제된 블록·바뀐 기준 개정은 적용하지 않는다."""
from __future__ import annotations

import threading
from pathlib import Path

import pytest

from cont.fab.store import render_store
from cont.runtime_gateway import make_gateway
from cont.view.phys3d.page import page as physics_page
from cont.view.phys3d.server import make_server

sync_api = pytest.importorskip("playwright.sync_api")
ARGS = ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]


@pytest.fixture()
def gw(tmp_path, monkeypatch):
    import test_fab_workspace_ui as T

    root = T._mk_root(tmp_path / "assets")
    monkeypatch.setenv("CONT_ASSETS_DIR", str(root))
    monkeypatch.setenv("CONT_CONNECTED_TOOLS", ",".join(T.CONN))
    fab = render_store(T.catalog())
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "phys"))
    phys = make_server(0, "rt-test")
    threading.Thread(target=phys.serve_forever, daemon=True).start()
    pp = phys.server_address[1]
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    pages = {"/fab": fab.encode(), "/physics": physics_page("/physics-api", "rt-test").encode()}
    pages["/physics/"] = pages["/physics"]
    srv = make_gateway(port, {"physics": pp, "fab": pp, "studio": pp}, pages, f"http://127.0.0.1:{port}")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        srv.shutdown(); srv.server_close(); phys.shutdown(); phys.server_close()


@pytest.fixture()
def br():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        yield b
        b.close()


def _fab_block(pg, base):
    pg.goto(base + "/fab?project=prj-rt-1")
    pg.wait_for_selector("#p-fx", state="attached")
    pg.click("#t-work")
    pg.wait_for_selector("#sc-src button", timeout=15000)
    pg.click("#sc-src button >> nth=0")
    pg.click("#sc-apply")
    pg.wait_for_selector("#cv .blk", timeout=5000)
    return pg.evaluate("window.__ws.state().blocks[0].id")


def test_fab_to_physics_and_back_keeps_block_base_and_result_reference(gw, br):
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    bid = _fab_block(pg, gw)
    pg.wait_for_selector("#rv-phys", timeout=5000)
    href = pg.get_attribute("#rv-phys", "href")
    assert "from=fab" in href and f"fab_block={bid}" in href and "project=prj-rt-1" in href and "fab_base=1000" in href
    pg.click("#rv-phys")
    pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=30000)
    pg.wait_for_function("window.__phys.S.prev && window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N===2000", timeout=60000)   # 시작 하중 1000 N → 변경 2000 N: 실제 계산 두 번
    assert pg.evaluate("window.__phys.S.prev.geometry.parts.find(p=>p.kind==='load').magnitude_N") == 1000
    pg.wait_for_selector("#pt_fab", timeout=10000)
    assert f"block={bid}" in pg.get_attribute("#pt_fab", "href") and "from=physics" in pg.get_attribute("#pt_fab", "href") and "base=1000" in pg.get_attribute("#pt_fab", "href")
    cs = pg.evaluate("window.__phys.S.data.results.deflection.fingerprint")
    navs = []
    pg.on("request", lambda r: navs.append(r.url) if r.is_navigation_request() else None)
    pg.click("#pt_fab")                                                              # 누르는 순간의 결과 참조(계산 입력 지문)가 함께 간다
    pg.wait_for_selector("#rv-res", timeout=30000)
    assert any("from=physics" in u and f"fp={cs}" in u for u in navs), (cs, navs)
    # FAB이 같은 블록에 변경안으로 받는다(같은 결과인지 다시 확인)
    assert "2000" in pg.inner_text("#rv-res") and pg.evaluate("window.__ws.state().blocks[0].id") == bid
    assert pg.evaluate("window.__ws.state().blocks[0].params") in (None, {}) or pg.evaluate("(window.__ws.state().blocks[0].params||{}).load_n") in (None, 1000)   # 아직 적용 전
    pg.click("#rv-apply")
    st = pg.inner_text("#rv-state")
    assert "적용함" in st and "결과 " in st and "Physics에서 가져옴" in st
    assert pg.evaluate("window.__ws.state().blocks[0].params.load_n") == 2000
    pg.click("#w-save")
    pg.reload()
    pg.wait_for_selector("#cv .blk", timeout=10000)
    assert pg.evaluate("window.__ws.state().blocks[0].params.load_n") == 2000 and pg.evaluate("window.__ws.state().blocks[0].review.state") == "applied"
    assert not errs


def test_return_is_refused_when_block_deleted_or_base_changed(gw, br):
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    bid = _fab_block(pg, gw)
    pg.click("#w-save")
    # 기준 개정이 다름: 검토를 시작할 때 777 N이었다고 주장하는 돌아오기는 적용하지 않는다
    pg.goto(f"{gw}/fab?project=prj-rt-1&block={bid}&from=physics&base=777&load=2000&fp=x")
    pg.wait_for_selector("#p-fx", state="attached"); pg.click("#t-work")
    pg.wait_for_function("document.getElementById('rv-msg') && document.getElementById('rv-msg').textContent.indexOf('기준 개정이 달라')>=0", timeout=15000)
    assert pg.evaluate("(window.__ws.state().blocks[0].params||{}).load_n") in (None, 1000) and pg.locator("#rv-res").count() == 0
    # 없는 블록: 삭제된 블록에는 적용하지 않는다
    pg.goto(f"{gw}/fab?project=prj-rt-1&block=blk-nope&from=physics&base=1000&load=2000&fp=x")
    pg.wait_for_selector("#p-fx", state="attached"); pg.click("#t-work")
    pg.wait_for_function("document.getElementById('sc-msg').textContent.indexOf('삭제됨')>=0", timeout=15000)
    assert pg.locator("#rv-res").count() == 0 and pg.evaluate("(window.__ws.state().blocks[0].params||{}).load_n") in (None, 1000)
    # 조건 지문이 다르면(다른 계산을 들고 옴) 적용하지 않는다
    pg.goto(f"{gw}/fab?project=prj-rt-1&block={bid}&from=physics&base=1000&load=2000&fp=0000")
    pg.wait_for_selector("#p-fx", state="attached"); pg.click("#t-work")
    pg.wait_for_function("document.getElementById('rv-msg') && document.getElementById('rv-msg').textContent.indexOf('계산 입력 지문이 달라')>=0", timeout=30000)
    assert pg.locator("#rv-res").count() == 0


def test_late_response_is_not_applied_when_block_deleted_or_base_changed(gw, br):
    """검토 응답을 붙잡아 두고 그 사이 블록을 지우거나 기준 하중을 바꾸면, 늦게 온 응답은 어느 블록에도 적용되지 않는다."""
    pg = br.new_page(viewport={"width": 1440, "height": 900})
    bid = _fab_block(pg, gw)
    held = []
    pg.route("**/physics-api/api/beam*", lambda r: held.append(r))
    pg.wait_for_selector("#rv-ask")
    pg.click("#rv-ask")
    pg.wait_for_function("1", timeout=1000)
    pg.evaluate("window.__ws.mutate(S=>{S.blocks=S.blocks.filter(b=>b.id!==%r)})" % bid)       # 응답을 기다리는 사이 블록 삭제
    for r in held:
        r.continue_()
    pg.wait_for_function("document.getElementById('rv-msg') === null || document.getElementById('rv-res') === null", timeout=15000)
    pg.wait_for_timeout(1500)
    assert pg.locator("#rv-res").count() == 0 and pg.evaluate("window.__ws.state().blocks.length") == 0
    # 기준 개정이 바뀐 경우
    pg.unroute("**/physics-api/api/beam*")
    bid = _fab_block(pg, gw)
    held.clear()
    pg.route("**/physics-api/api/beam*", lambda r: held.append(r))
    pg.click("#rv-ask")
    pg.wait_for_function("1", timeout=1000)
    pg.evaluate("window.__ws.mutate(S=>{S.blocks.forEach(b=>{b.params={load_n:1500}})})")
    for r in held:
        r.continue_()
    pg.wait_for_function("(document.getElementById('rv-msg')||{textContent:''}).textContent.indexOf('기준 개정이 달라져')>=0", timeout=15000)
    assert pg.locator("#rv-res").count() == 0 and pg.evaluate("window.__ws.state().blocks[0].params.load_n") == 1500

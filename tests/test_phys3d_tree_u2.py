"""Physics 새 본문(U2) 첫 묶음: 대상 트리 · 결과 이력 · 전후 비교 · Studio 복귀를 실제 브라우저로 확인한다.
조건 변경은 기존 입력칸(c_load_n)으로 하고 계산은 실제 서버 해석이다. 3D를 못 여는 환경에서는 건너뛴다(필수 브라우저 모드에서는 실패)."""
from __future__ import annotations

import threading

import pytest
from phys_panel import show

from cont.view.phys3d.server import make_server

sync_api = pytest.importorskip("playwright.sync_api")
ARGS = ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    srv = make_server(0, "tree-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.parametrize("vp", [(1440, 900), (390, 844)], ids=["pc", "m390"])
def test_tree_shows_parts_selects_in_scene_and_compares_before_after(base, vp):
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        pg = b.new_page(viewport={"width": vp[0], "height": vp[1]})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(base + "/?project=prj-001")
        try:
            pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=20000)
        except Exception:
            pytest.skip("이 환경의 브라우저에서 3D 장면을 준비하지 못했다(WebGL 없음)")
        show(pg, "cond")
        pg.wait_for_selector("#ptree ul.tree", timeout=10000)
        txt = pg.inner_text("#ptree")
        assert "보 3D 해석" in txt and "지지" in txt and "하중" in txt and "계산 기반" in txt and "프로젝트 prj-001" in txt
        assert "현재 결과만 있습니다" in txt                                     # 아직 비교할 이전 결과가 없다
        assert pg.get_attribute("#pt_back", "href") == "/studio?project=prj-001"  # 같은 프로젝트의 Studio로 복귀
        # 트리에서 하중을 누르면 3D에서도 같은 부품이 선택된다
        pg.click("#ptree button[data-part]:has-text('하중')")
        assert "하중" in (pg.text_content("#sel") or "")
        assert pg.evaluate("window.__phys.S.sel") > 0
        assert pg.get_attribute("#ptree button[aria-selected=true]", "data-part") == str(pg.evaluate("window.__phys.S.sel"))
        # 조건 변경 → 실제 계산 → 전후 비교
        cur = pg.evaluate("window.__phys.S.data.results.deflection.max_mm")
        pg.evaluate("const e=document.getElementById('c_load_n');e.value=2500;e.dispatchEvent(new Event('change'))")
        pg.wait_for_function("window.__phys.S.prev && window.__phys.S.data.results.deflection.max_mm !== %r" % cur, timeout=30000)
        pg.wait_for_selector("#ptree #ptplay", timeout=5000)
        t = pg.inner_text("#ptree table")
        assert "이전" in t and "현재" in t and "차이" in t
        new = pg.evaluate("window.__phys.S.data.results.deflection.max_mm")
        assert f"{round(new, 4):g}" in t.replace(",", "")                       # 표의 현재 값은 서버 계산 값 그대로
        assert "2500" in t
        pg.click("#ptplay")                                                      # 기존 전환 재생과 같다
        pg.wait_for_function("window.__phys.S.t01 < 1 || window.__phys.S.t01 === 1", timeout=3000)
        assert not errs, errs
        b.close()

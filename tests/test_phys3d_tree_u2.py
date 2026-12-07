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


def test_condition_change_new_revision_compare_save_reopen_zero_compute(base):
    """조건 수정 → 실제 계산(새 결과) → 이전/현재 비교 → 저장 → 다른 페이지로 다시 열기: 비교 표가 그대로 복원되고 계산 요청은 0."""
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        a = b.new_page(viewport={"width": 1440, "height": 900})
        a.goto(base + "/?project=prj-001")
        try:
            a.wait_for_function("window.__phys && window.__phys.ready === true", timeout=20000)
        except Exception:
            pytest.skip("WebGL 없음")
        for load in (3500, 8000):
            old = a.evaluate("window.__phys.S.dataAt")
            a.evaluate("p => window.__phys.commitConditions(p, 'test')", {"load_n": load})
            a.wait_for_function("old => window.__phys.S.dataAt !== old && window.__phys.RUN.state === 'done'", arg=old, timeout=30000)
        show(a, "cond")
        a.wait_for_function("() => { const t = document.querySelector('#ptree table'); return !!t && t.innerText.includes('8000') && t.innerText.includes('3500'); }", timeout=5000)
        before = a.inner_text("#ptree table")
        a.evaluate("window.__phys.saveSession()")
        a.wait_for_function("document.getElementById('sessid').dataset.state === 'saved'", timeout=15000)
        sid = a.evaluate("window.__phys.CH.sid")
        r = b.new_page(viewport={"width": 1440, "height": 900})
        reqs = []
        r.on("request", lambda q: reqs.append(q.url))
        r.goto(f"{base}/?session={sid}&project=prj-001")
        r.wait_for_function("window.__phys && window.__phys.ready === true && document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=30000)
        show(r, "cond")
        r.wait_for_function("() => { const t = document.querySelector('#ptree table'); return !!t && t.innerText.includes('8000'); }", timeout=5000)
        assert r.inner_text("#ptree table") == before                       # 복원 뒤 같은 전후 비교
        assert not [u for u in reqs if "/api/beam" in u or "/api/heat" in u]  # 계산 요청 0
        assert r.get_attribute("#pt_back", "href") == "/studio?project=prj-001"
        b.close()

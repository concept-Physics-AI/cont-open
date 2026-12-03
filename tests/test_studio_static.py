"""공개 검토 빌드의 일반 Studio 진입(tools/build_review_site.py + dialogue/studio_static.py).
index.html = serve_studio.PAGE(프로젝트·이전 대화·FLUX 지점·결과 갤러리) + 서버 연결 안내층, 체결 화면 = fastening.html(시작 템플릿).
서버가 없으면 '서버 연결 필요'만 보이고 과거 대화·프로젝트를 만들어 보이지 않는다. 정적 산출물에 사용자 프로젝트·대화 데이터가 없다.
브라우저 시험은 Chrome/Playwright가 없으면 건너뛴다. 실제 공개 서버·CORS·인증·대화 실행은 다루지 않는다."""
from __future__ import annotations

import importlib.util
import re
import threading
from pathlib import Path

import pytest

from cont.dialogue import serve_studio as ss
from cont.dialogue import studio_chat as sc
from cont.dialogue import studio_static as st

ROOT = Path(__file__).resolve().parents[1]
SHA = "0123456789abcdef0123456789abcdef01234567"


def _tool():
    spec = importlib.util.spec_from_file_location("build_review_site", ROOT / "tools" / "build_review_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def tool():
    return _tool()


@pytest.fixture(scope="module")
def site(tool, tmp_path_factory):
    out = tmp_path_factory.mktemp("sg_site")
    tool.main(["--sha", SHA, "--out", str(out)])
    return out


@pytest.fixture(scope="module")
def site_srv(tool, tmp_path_factory):
    out = tmp_path_factory.mktemp("sg_site_srv")
    tool.main(["--sha", SHA, "--out", str(out), "--studio-server", "http://studio.example.test/"])
    return out


def test_index_is_general_studio_and_fastening_is_template(site):
    idx = (site / "index.html").read_text(encoding="utf-8")
    assert 'id="pj"' in idx and "FLUX" in idx and "결과" in idx                 # serve_studio.PAGE의 프로젝트 선택·지점·결과 갤러리
    assert "fastening.html" in idx and "체결 시작 템플릿" in idx   # 링크는 시작 카드에서 생성
    fa = (site / "fastening.html").read_text(encoding="utf-8")
    assert "체결" in fa and "일반 Studio(프로젝트" in fa and 'href="index.html"' in fa
    assert (site / "fastening.html").stat().st_size > 5000


def test_nav_still_three_screens(site):
    for name in ("index.html", "physics.html", "fab.html", "fastening.html"):
        t = (site / name).read_text(encoding="utf-8")
        hrefs = re.findall(r'<span class="psr">.*?</span>', t, re.S)
        assert 'href="index.html"' in t and 'href="physics.html"' in t and 'href="fab.html"' in t, name
        assert hrefs or name == "fastening.html"


def test_static_output_has_no_user_data(site):
    """사용자 프로젝트·대화·결과 기록이 정적 산출물에 들어가지 않는다(서버 연결 때만 읽는다)."""
    for p in site.glob("*.html"):
        t = p.read_text(encoding="utf-8")
        for pat in (r'"turns_total"\s*:\s*[1-9]', r'"results_total"\s*:\s*[1-9]', r"studio_data", r"projects/prj-"):
            assert not re.search(pat, t), (p.name, pat)
    idx = (site / "index.html").read_text(encoding="utf-8")
    assert "과거 대화는 서버 연결이 필요합니다" in idx
    assert "가짜" not in idx


def test_static_index_reuses_page_without_forking_it(site):
    """serve_studio.PAGE를 복사하지 않고 주입 층만 얹는다: PAGE의 핵심 마크업이 그대로 있다."""
    idx = (site / "index.html").read_text(encoding="utf-8")
    for token in ('id="log"', 'id="np"', 'id="brn"'):
        assert token in ss.PAGE and token in idx
    assert "window.__STUDIO_STATIC__" in idx and "서버 연결 필요" in idx


def test_server_set_marks_prefix_and_dev_note(site_srv):
    idx = (site_srv / "index.html").read_text(encoding="utf-8")
    assert "http://studio.example.test" in idx and "http://studio.example.test/" not in idx.split("__STUDIO_STATIC__")[1][:200]


def test_inject_anchor_failure_is_loud():
    with pytest.raises((AssertionError, ValueError)):
        st._inject("<html></html>", {"server": "", "template": "fastening.html"})


# ---------- 브라우저 ----------
sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox"])
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        yield b
        b.close()


def test_offline_screen_needs_server_and_sends_nothing(browser, site):
    pg = browser.new_page(viewport={"width": 1280, "height": 860})
    reqs, errs = [], []
    pg.on("request", lambda r: reqs.append(r.url))
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto((site / "index.html").as_uri())
    pg.wait_for_selector("#sstate")
    assert "Studio 서버 미연결" in pg.inner_text("#sstate")
    assert pg.get_attribute("#open-template", "href") == "fastening.html"
    assert pg.is_disabled("#np") and "서버 연결 필요" in pg.inner_text("#pj")
    pg.fill("textarea", "보를 보여줘")
    pg.keyboard.press("Enter")
    assert "서버 연결 필요" in pg.inner_text("#offnote") and pg.input_value("textarea") == "보를 보여줘"
    assert not [u for u in reqs if u.startswith("http")] and not errs                      # 네트워크 요청 없음
    pg.click("#open-template")
    pg.wait_for_url("**/fastening.html")
    assert "일반 Studio(프로젝트" in pg.inner_text("body")


def test_connected_reads_projects_from_server_only(browser, site_srv_live, tmp_path):
    site_dir, api = site_srv_live
    ctx = browser.new_context(viewport={"width": 1280, "height": 860})

    def h(route):
        r = route.request
        cors = {"access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*"}
        if r.method == "OPTIONS":
            return route.fulfill(status=204, headers=cors)
        resp = route.fetch()
        route.fulfill(response=resp, headers={**resp.headers, **cors})

    ctx.route(api + "/**", h)
    pg = ctx.new_page()
    pg.goto((site_dir / "index.html").as_uri())
    pg.wait_for_function("document.getElementById('sstate') && document.getElementById('sstate').textContent.includes('연결됨')", timeout=15000)
    opts = pg.eval_on_selector_all("#pj option", "e=>e.map(x=>x.textContent)")
    assert any("서버시험" in o for o in opts)                                              # 서버에 있는 프로젝트만 보인다


@pytest.fixture
def site_srv_live(tool, tmp_path):
    ws_root = tmp_path / "root"
    ws_root.mkdir()
    srv = ss.make_server(sc.StudioSession(None, root=ws_root), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    api = f"http://127.0.0.1:{srv.server_address[1]}"
    srv.studio_app.ws.create("서버시험 프로젝트")
    out = tmp_path / "site"
    tool.main(["--sha", SHA, "--out", str(out), "--studio-server", api])
    yield out, api
    srv.shutdown()

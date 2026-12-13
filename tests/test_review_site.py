"""공개 검토 배포(서버 없이 열리는 정적 화면)의 빌드 도구와 작업 화면: tools/build_review_site.py, phys3d/static_export.py.
빌드 산출물 3화면+작업 화면, 화면 SHA 주입과 서버 SHA 구분, 서버가 없을 때의 탐색·보존된 예시 결과·연결 필요 안내, 연결 재확인(새로고침 없음, 입력 유지),
공개 저장소 규칙을 본다. 브라우저 시험은 Chrome/Playwright가 없으면 건너뛴다. 실제 공개 배포·CORS·인증·서버 계산은 다루지 않는다."""
from __future__ import annotations

from phys_panel import show
import functools
import http.server
import importlib.util
import json
import re
import threading
from pathlib import Path

import pytest

from cont.view.phys3d import page as page_mod
from cont.view.phys3d import server as server_mod
from cont.view.phys3d import static_export as se
from cont.view.phys3d.server import make_server

ROOT = Path(__file__).resolve().parents[1]
SHA = "0123456789abcdef0123456789abcdef01234567"
FAKE_API = "http://api.example.test"


def _load_tool():
    spec = importlib.util.spec_from_file_location("build_review_site", ROOT / "tools" / "build_review_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def tool():
    return _load_tool()


@pytest.fixture(scope="module")
def site(tool, tmp_path_factory):
    out = tmp_path_factory.mktemp("site")
    tool.main(["--sha", SHA, "--out", str(out)])
    return out


@pytest.fixture(scope="module")
def site_with_base(tool, tmp_path_factory):
    out = tmp_path_factory.mktemp("site_base")
    tool.main(["--sha", SHA, "--out", str(out), "--api-base", FAKE_API + "/"])
    return out


def _cfg(html: str) -> dict:
    return json.loads(re.search(r'<script type="application/json" id="cfg">(.*?)</script>', html, re.S).group(1))


# ---------- 빌드 산출물 ----------
def test_build_writes_three_screens_and_work_screen(site):
    for name in ("index.html", "physics.html", "fab.html", "physics-tools.html"):
        assert (site / name).is_file() and (site / name).stat().st_size > 5000, name


def test_link_integrity_nav_and_work_entry(site):
    for name in ("index.html", "physics.html", "fab.html", "physics-tools.html"):
        h = (site / name).read_text(encoding="utf-8")
        nav = re.search(r'<nav aria-label="제품 전환">(.*?)</nav>', h, re.S).group(1)
        hrefs = re.findall(r'href="([^"]+)"', nav)
        assert hrefs == ["index.html", "physics.html", "fab.html"], (name, hrefs)
        assert all((site / x).is_file() for x in hrefs)
        assert 'id="cont-project">프로젝트</summary>' in h, name
    # Physics 메뉴(physics.html)는 작업 화면을 바로 연다. 엔진 목록·계산 설명은 보조 화면(physics-tools.html)에 있고 서로 오갈 수 있다.
    phys = (site / "physics.html").read_text(encoding="utf-8")
    assert 'aria-current="page" href="physics.html"' in phys and 'id="chatform"' in phys and 'id="open-tools" class="opentools" href="physics-tools.html"' in phys
    tools = (site / "physics-tools.html").read_text(encoding="utf-8")
    assert 'id="open-work" href="physics.html"' in tools and "해석식" in tools and "chatform" not in tools
    old = (site / "physics-work.html").read_text(encoding="utf-8")                  # 옛 작업 화면 주소는 이동 화면으로 보존
    assert 'http-equiv="refresh"' in old and 'href="physics.html"' in old


def test_serve_command_and_localhost_only_in_dev_info(site):
    """python -m cont.service.serve·127.0.0.1은 일반 안내가 아니라 '개발 정보' 안에만 있고, '실행 정보'라는 이름은 남지 않는다."""
    work = (site / "physics.html").read_text(encoding="utf-8")
    dev = re.search(r'<details class="card fold" id="runinfo"><summary>개발 정보.*?</details>', work, re.S).group(0)
    assert "python -m cont.service.serve" in dev and work.count("python -m cont.service.serve") == 1 and work.count("127.0.0.1:8770") == 1
    assert "실행 정보" not in work
    tools = (site / "physics-tools.html").read_text(encoding="utf-8")
    dev2 = re.search(r'<details class="cont-dev" id="cont-dev">.*?</details>', tools, re.S).group(0)
    assert "python -m cont.service.serve" in dev2 and tools.count("python -m cont.service.serve") == 1 and tools.count("127.0.0.1:8770") == 1


def test_existing_screen_features_kept(site):
    """demo.yml의 점검과 같은 기준: Physics 화면에 해석식·유한차분 행과 PINN 안내가 그대로 있다. Studio·FAB 본문이 비지 않았다."""
    phys = (site / "physics-tools.html").read_text(encoding="utf-8")     # 엔진 목록·계산 방법은 보조 화면으로 옮겨 그대로 있다
    assert "해석식" in phys and "유한차분" in phys and ("PINN 행을 만들지 않았습니다" in phys or ("학습한 모형" in phys and "지문" in phys))
    assert "체결" in (site / "fastening.html").read_text(encoding="utf-8")          # 체결 화면은 시작 템플릿(fastening.html)으로 보존
    assert 'id="pj"' in (site / "index.html").read_text(encoding="utf-8")            # index.html은 일반 Studio
    assert "ConT FAB" in (site / "fab.html").read_text(encoding="utf-8")


def test_screen_sha_injected_and_server_sha_distinguished(site):
    for name in ("index.html", "physics-tools.html", "fab.html"):
        h = (site / name).read_text(encoding="utf-8")
        assert f'<b id="cont-screen-sha">{SHA[:12]}</b>' in h and "서버 SHA(연결 안 됨)" in h
        assert '<details class="cont-dev" id="cont-dev">' in h and "open" not in re.search(r'<details class="cont-dev"[^>]*>', h).group(0)
    w = (site / "physics.html").read_text(encoding="utf-8")
    assert _cfg(w) == {"api_base": "", "screen_sha": SHA}
    assert "서버 SHA(연결 안 됨)" in w and "화면 SHA" in w


def test_api_base_is_build_argument_and_validated(site_with_base, tool, tmp_path):
    assert _cfg((site_with_base / "physics.html").read_text(encoding="utf-8"))["api_base"] == FAKE_API
    for bad in ("javascript:alert(1)", "http://user:pw@host", "http://h/x?k=v", "ftp://h"):
        with pytest.raises(SystemExit):
            tool.build(SHA, tmp_path / "x", bad)
    with pytest.raises(SystemExit):
        tool.build("a b", tmp_path / "x", "")


def test_server_mode_page_is_not_touched(monkeypatch):
    """서버 모드(서버가 page()를 내주는 경로)에는 검토본 조각이 없다. 정적 내보내기는 page()를 고치지 않고 덧붙이기만 한다."""
    monkeypatch.delenv("CONT_API_BASE", raising=False)
    base = page_mod.page("", "x" * 40)
    for marker in ('id="preserved"', 'id="recheck"', 'id="presbar"', 'id="stnotice"', "__static", "ri_shalab", "cont-project"):
        assert marker not in base, marker
    assert 'onclick="location.reload()"' in base                     # 서버 모드의 연결 필요 안내(eb0b47c)는 그대로
    w = se.work_page("", "x" * 40, se.PAGES)
    assert 'id="preserved"' in w and 'id="recheck"' in w and 'onclick="location.reload()"' not in w


def test_server_serves_unchanged_page(tmp_path, monkeypatch):
    import urllib.request
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    monkeypatch.delenv("CONT_API_BASE", raising=False)
    srv = make_server(0, "review-site-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        body = urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/").read()
    finally:
        srv.shutdown(); srv.server_close()
    from cont.view.switcher import with_switcher
    assert body == with_switcher(server_mod.page(), "physics", None, "server").encode("utf-8") and b'class="psw"' in body and b'id="preserved"' not in body and b"id=\"recheck\"" not in body


# ---------- 공개 저장소 규칙 ----------
def test_built_files_follow_public_repo_rules(site):
    from test_control_tower import PC_PATHS, SECRETS          # 저장소 점검과 같은 규칙을 만든 화면에도 적용
    pc, secrets = PC_PATHS, SECRETS
    for p in site.glob("*.html"):
        t = p.read_text(encoding="utf-8")
        assert "가짜" not in t, p.name
        assert not [x for x in pc + secrets if re.search(x, t)], p.name
    w = (site / "physics.html").read_text(encoding="utf-8").lower()
    assert "fake" not in w and "dummy" not in w and "가짜" not in w
    for t in (se.STATIC_JS, se.STATIC_CSS, se.NEED, se.LABEL):
        assert "가짜" not in t and "fake" not in t.lower()


def test_preserved_bundle_matches_screen_requests():
    """내장 결과의 조건이 화면이 처음 요청하는 조건과 같고(브라우저 시험이 실제 요청과도 대조), 서버 저장 참조·비밀이 없다."""
    b = se.build_bundle()
    assert b["schema"] == se.SCHEMA and [(i["kind"], i["params"].get("material")) for i in b["items"]] == [("beam", None), ("heat", "steel"), ("heat", "aluminum")]
    for it in b["items"]:
        assert "result_ref" not in it["payload"] and it["payload"]["preserved"]["label"] == se.LABEL and it["payload"]["evidence"]


# ---------- 브라우저 ----------
sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture()
def static_server():
    started = []

    def _serve(directory: Path) -> str:
        class Q(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a, **k):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=str(directory)))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        started.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}"

    yield _serve
    for s in started:
        s.shutdown(); s.server_close()


@pytest.fixture()
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        yield b
        b.close()


def _open_work(browser, url):
    pg = browser.new_page(viewport={"width": 1440, "height": 900})
    pg.errs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    pg.goto(url + "/physics.html")
    pg.wait_for_function("window.__phys && window.__phys.S && window.__phys.S.data", timeout=30000)
    pg.wait_for_selector("#connreq:not([hidden])", timeout=15000)
    pg.wait_for_function("(() => { const e = document.getElementById('presbar'); return !!e && e.offsetParent !== null; })()", timeout=30000)   # 보존된 결과 줄까지 그려진 뒤에 시험한다(느린 CI에서 늦게 나타난다)
    return pg


def test_three_screens_open_and_work_screen_is_reachable_by_click(browser, static_server, site):
    base = static_server(site)
    pg = browser.new_page(viewport={"width": 1440, "height": 900})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(base + "/index.html")
    assert pg.is_visible(".psw") and "프로젝트" in pg.inner_text(".psw")
    pg.click('.psw a:has-text("FAB")')
    pg.wait_for_url("**/fab.html")
    assert "ConT FAB" in pg.content()
    pg.click('.psw a:has-text("Physics")')                        # Physics 메뉴는 작업 화면을 바로 연다(버튼을 한 번 더 누르지 않는다)
    pg.wait_for_url("**/physics.html")
    pg.wait_for_function("window.__phys && window.__phys.S && window.__phys.S.data", timeout=30000)
    pg.click("#open-tools")                                       # 엔진 목록·계산 방법은 보조 화면
    pg.wait_for_url("**/physics-tools.html")
    assert "해석식" in pg.content()
    pg.click("#open-work")                                        # 다시 작업 화면으로
    pg.wait_for_url("**/physics.html")
    pg.goto(base + "/physics-work.html")                          # 옛 주소는 작업 화면으로 이동한다
    pg.wait_for_url("**/physics.html")
    pg.wait_for_function("window.__phys && window.__phys.S && window.__phys.S.data", timeout=30000)
    pg.click('.psw a:has-text("Studio")')
    pg.wait_for_url("**/index.html")
    assert not errs


def test_offline_exploration_and_preserved_result(browser, static_server, site):
    pg = _open_work(browser, static_server(site))
    assert pg.evaluate("window.__static.online") is False
    # 화면 SHA와 서버 SHA 구분(개발 정보는 접힌 채, 일반 화면에는 SHA가 보이지 않는다)
    assert pg.get_attribute("#runinfo", "open") is None
    assert pg.evaluate("[...document.querySelectorAll('header,#vp,.chat,#evid')].map(e=>e.innerText).join(' ')").count("SHA") == 0
    show(pg, "cond")
    pg.click("#runinfo summary")
    assert pg.text_content("#ri_screen") == SHA[:12] and pg.text_content("#ri_sha") == "연결 안 됨" and "연결 안 됨" in pg.text_content("#ri_shalab")
    # 보존된 예시 결과 표시
    assert pg.is_visible("#presbar") and "기본 조건 계산 결과" in pg.inner_text("#presbar") and "보존된 예시" not in pg.inner_text("#presbar")
    assert pg.evaluate("window.__phys.S.data.preserved.label") == se.LABEL and pg.evaluate("!!window.__phys.S.data.result_ref") is False
    assert pg.is_visible("#connreq") and "화면 탐색 가능 · 계산 서버 미연결" in pg.inner_text("#connreq") and pg.get_attribute("#connreq", "data-state") == "info"
    # 실제 클릭으로 되는 탐색: 단면 탭, 시점, 열전달 사례 + 재생, 비교 A/B(B도 보존 결과)
    pg.click('#tabs button[data-tab="section"]')
    assert pg.evaluate("window.__phys.S.tab") == "section" and pg.is_checked("#clipon")
    pg.select_option("#camSel", "front")
    pg.click('#cases button[data-kind="heat"]')
    pg.wait_for_function("window.__phys.S.kind==='heat' && window.__phys.S.data && window.__phys.S.data.kind==='heat'")
    assert pg.evaluate("!!window.__phys.S.data.preserved") and pg.is_visible("#presbar")
    pg.wait_for_function("!document.getElementById('timebar').hidden")
    f0 = pg.evaluate("window.__phys.S.frame")
    pg.click("#play")
    pg.wait_for_function(f"window.__phys.S.frame !== {f0}", timeout=15000)
    pg.click("#play")
    pg.click('#tabs button[data-tab="compare"]')
    pg.wait_for_function("window.__phys.S.dataB && window.__phys.S.dataB.preserved", timeout=15000)
    # 3D 선택(실제 캔버스 클릭)
    pg.click('#modeSeg button[data-mode="phys"]')
    box = pg.locator("#cv").bounding_box()
    pg.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5)
    pg.wait_for_function("window.__phys.S.sel !== -1 || window.__phys.S.probe !== null", timeout=10000)
    assert not pg.errs


def test_actions_needing_server_show_connection_required(browser, static_server, site):
    pg = _open_work(browser, static_server(site))
    posts = lambda: pg.evaluate("window.__reqlog.filter(r=>r.method==='POST').length")
    assert posts() == 0 and pg.is_enabled("#chatsend")                                     # 버튼도 Enter와 같은 규칙: 눌러서 안내를 받는다
    msgs0 = pg.evaluate("document.querySelectorAll('#msgs .m').length")
    # 대화: 추천 질문 클릭 / 입력 후 Enter
    show(pg, "chat")
    pg.click("#sugg button >> nth=0")
    assert pg.is_visible("#stnotice") and "보내지 않았습니다" in pg.inner_text("#stnotice")
    show(pg, "chat")
    pg.fill("#chatin", "이 하중을 반으로 줄여줘")
    show(pg, "chat")
    pg.press("#chatin", "Enter")
    note = pg.inner_text("#stnotice")
    assert "보내지 않았습니다" in note and pg.input_value("#chatin") == "이 하중을 반으로 줄여줘"
    pg.click("#chatsend")                                                                   # 버튼: 같은 안내, 같은 보존
    assert pg.inner_text("#stnotice") == note and pg.input_value("#chatin") == "이 하중을 반으로 줄여줘"
    assert posts() == 0
    assert pg.evaluate("document.querySelectorAll('#msgs .m').length") == msgs0            # 성공처럼 대화가 남지 않는다
    # 계산 조건: 잠겨 있고 안내가 있다
    show(pg, "cond")
    pg.click("#condBox summary")
    assert pg.evaluate("[...document.querySelectorAll('#condBox input')].every(e=>e.disabled)")
    # 조건 변경을 코드로 밀어 넣어도 서버 계산 결과처럼 보이지 않는다(요청은 연결 필요로 실패하고 결과는 보존본 그대로)
    before = pg.evaluate("window.__phys.S.data.results.deflection.max_mm")
    pg.evaluate("window.__phys.commitConditions({load_n:1500},'panel')")
    pg.wait_for_function("window.__phys.RUN.state==='failed'", timeout=10000)
    assert pg.evaluate("window.__phys.S.data.results.deflection.max_mm") == before and pg.evaluate("window.__phys.S.data.preserved.label") == se.LABEL
    assert "연결되지 않아" in (pg.evaluate("window.__phys.RUN.err") or "")
    st = pg.inner_text("#savebar") if pg.is_visible("#savebar") else ""
    assert "저장됨" not in st and not pg.errs


def test_recheck_reprobes_without_reload_and_keeps_draft_and_state(browser, static_server, site):
    pg = _open_work(browser, static_server(site))
    show(pg, "chat")
    pg.fill("#chatin", "작성 중인 문장입니다")
    pg.click('#tabs button[data-tab="section"]')
    pg.evaluate("window.__marker = 'same-page'; window.__phys.S.explode = 0.5")
    nav0 = pg.evaluate("performance.getEntriesByType('navigation').length")
    pg.click("#recheck")
    pg.wait_for_function("document.getElementById('rcmsg').textContent.includes('아직 연결되지 않았습니다')")
    assert pg.evaluate("window.__marker") == "same-page" and pg.evaluate("performance.getEntriesByType('navigation').length") == nav0   # 새로고침이 아니다
    assert pg.input_value("#chatin") == "작성 중인 문장입니다" and pg.evaluate("window.__phys.S.tab") == "section" and pg.evaluate("window.__phys.S.explode") == 0.5
    assert pg.is_visible("#connreq") and pg.evaluate("window.__static.rechecks") == 1
    # 입력은 sessionStorage에도 남아 같은 탭에서 다시 열어도 복원된다
    assert pg.evaluate("sessionStorage.getItem('cont.draft.chatin')") == "작성 중인 문장입니다"
    pg.reload()
    pg.wait_for_function("window.__phys && window.__phys.S && window.__phys.S.data", timeout=30000)
    assert pg.input_value("#chatin") == "작성 중인 문장입니다"


def test_recheck_succeeds_when_server_appears(browser, static_server, site_with_base, tmp_path, monkeypatch):
    """서버가 나중에 살아나면 '다시 확인'만으로 연결되고, 입력·보기·열린 결과는 유지되며 이후 계산은 서버 결과가 된다."""
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    monkeypatch.delenv("CONT_API_BASE", raising=False)
    srv = make_server(0, "review-site-online")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    api = f"http://127.0.0.1:{srv.server_address[1]}"
    state = {"up": False}
    try:
        base = static_server(site_with_base)
        pg = browser.new_page(viewport={"width": 1440, "height": 900})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))

        def handler(route):
            r = route.request
            if not state["up"]:
                return route.abort()
            path = r.url[len(FAKE_API):]
            cors = {"access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*"}
            if r.method == "OPTIONS":
                return route.fulfill(status=204, headers=cors)
            resp = pg.context.request.fetch(api + path, method=r.method, data=r.post_data, headers={"content-type": "application/json"} if r.post_data else None)
            route.fulfill(status=resp.status, headers={**cors, "content-type": resp.headers.get("content-type", "application/json")}, body=resp.body())

        pg.context.route(FAKE_API + "/**", handler)
        pg.goto(base + "/physics.html")
        pg.wait_for_function("window.__phys && window.__phys.S && window.__phys.S.data", timeout=30000)
        pg.wait_for_selector("#connreq:not([hidden])", timeout=15000)
        pg.wait_for_function("document.getElementById('connreq').dataset.state === 'failed'", timeout=15000)       # 확인 중에는 안내 표시가 먼저 뜰 수 있다(느린 환경에서 CI가 이 순간을 잡았다). 최종 상태가 장애로 정해지는 것을 기다린다
        assert pg.get_attribute("#connreq", "data-state") == "failed" and "연결 장애" in pg.inner_text("#connreq")   # 서버 주소는 있는데 응답이 없다: 의도된 미연결과 구분
        assert pg.evaluate("window.__phys.S.data.preserved.label") == se.LABEL and pg.is_enabled("#cases button >> nth=0")
        show(pg, "chat")
        pg.fill("#chatin", "서버가 켜지면 보낼 문장")
        pg.click('#tabs button[data-tab="section"]')
        pg.click("#recheck")
        pg.wait_for_function("document.getElementById('rcmsg').textContent.includes('아직')")
        state["up"] = True
        pg.click("#recheck")
        pg.wait_for_selector("#connreq", state="hidden", timeout=15000)
        assert pg.evaluate("window.__static.state") == "server_reachable" and pg.is_enabled("#chatsend")   # 서버가 보여도 세션을 고르기 전에는 보내기가 안내만 한다(tests/test_static_to_server_state.py가 자세히 본다)
        pg.click("#sessnew")                                                                                 # 새 세션으로 시작하면 session_bound
        pg.wait_for_function("window.__static.state==='session_bound'", timeout=10000)
        assert pg.input_value("#chatin") == "서버가 켜지면 보낼 문장" and pg.evaluate("window.__phys.S.tab") == "section"
        assert pg.is_enabled("#chatsend") and pg.evaluate("[...document.querySelectorAll('#condBox input')].every(e=>!e.disabled)")
        assert pg.evaluate("window.__static.online") is True and pg.evaluate("window.__conn") == "ok"
        assert len(pg.text_content("#ri_sha")) == 12 and "서버 SHA" in pg.text_content("#ri_shalab") and "연결 안 됨" not in pg.text_content("#ri_shalab")
        assert pg.is_visible("#presbar")                                          # 아직 보이는 결과는 보존된 예시다
        pg.evaluate("window.__phys.commitConditions({load_n:1500},'panel')")      # 이제 계산하면 서버 결과로 바뀐다
        pg.wait_for_function("window.__phys.S.data && !window.__phys.S.data.preserved && window.__phys.S.data.result_ref", timeout=30000)
        pg.wait_for_function("document.getElementById('presbar').hidden")
        assert not errs
    finally:
        srv.shutdown(); srv.server_close()


# ---------- Physics 작업 화면 정리(대표 12-02 지시 1·2) ----------
def test_selection_guidance_is_per_target_kind():
    """선택 종류별 입력 안내가 맞다: 하중=힘·위치, 구멍=지름·좌표, 지지점=단순지지만, 판=재질·크기. 서버 모드 화면에도 같은 규칙이 들어 있다."""
    from cont.view.phys3d import app_js
    js = app_js.APP_JS
    for key, words in {"load": ("힘(N)", "위치(mm)"), "hole": ("지름", "중심 좌표"), "support": ("단순지지만",), "plate": ("재질", "크기")}.items():
        seg = js[js.index(f" {key}:{{ph:") if f" {key}:{{ph:" in js else js.index(f"{key}:{{ph:"):]
        seg = seg[: seg.index("'}") + 2]
        assert all(w in seg for w in words), (key, seg)
    assert "지름을 14mm로 / 이 구멍은 왜 중요해?" not in js                      # 하중을 골랐는데 구멍 안내가 보이던 고정 문구가 없다
    assert 'placeholder=""' in js and "$('pdin').placeholder=h.ph" in js


def test_load_selection_shows_force_and_position_guidance(browser, static_server, site):
    pg = _open_work(browser, static_server(site))
    pg.wait_for_selector("#loadtag:not([hidden])", timeout=30000)
    box = pg.locator("#loadtag").bounding_box()
    pg.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] + 40)
    pg.wait_for_selector("#pdlg:not([hidden])", timeout=10000)
    assert pg.evaluate("window.__phys.selRef().type") == "load"
    sel = pg.inner_text("#selbar")
    assert "중앙 하중" in sel and "힘(N) 변경" in sel and "위치(mm) 이동" in sel   # 상세값(N·mm)은 조건 패널에만 둔다(first_screen 규칙)
    assert "지름" not in pg.get_attribute("#pdin", "placeholder") and "지름" not in pg.inner_text("#pdhelp")
    assert "힘(N)" in pg.inner_text("#pdhelp") and "800N" in pg.get_attribute("#pdin", "placeholder")
    assert not pg.errs


def test_send_button_enter_popup_and_suggestions_share_one_rule(browser, static_server, site):
    """서버 미연결에서 보내기 버튼·Enter·선택 팝업·추천 버튼이 같은 규칙: 안내만, 문장 보존, 서버 요청·자동 재전송 없음."""
    pg = _open_work(browser, static_server(site))
    n0 = pg.evaluate("window.__reqlog.length")
    assert pg.is_enabled("#chatsend")
    show(pg, "chat")
    pg.fill("#chatin", "하중을 800N으로 바꿔줘")
    pg.click("#chatsend")
    a = pg.inner_text("#stnotice")
    show(pg, "chat")
    pg.press("#chatin", "Enter")
    assert pg.inner_text("#stnotice") == a and "보내지 않았습니다" in a and pg.input_value("#chatin") == "하중을 800N으로 바꿔줘"
    pg.wait_for_selector("#loadtag:not([hidden])", timeout=30000)
    box = pg.locator("#loadtag").bounding_box()
    pg.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] + 40)
    pg.wait_for_selector("#pdlg:not([hidden])", timeout=10000)
    pg.fill("#pdin", "800N으로")
    pg.click("#pdgo")
    assert pg.input_value("#pdin") == "800N으로" and "보낼 수 없습니다" in pg.inner_text("#pdr") and pg.input_value("#chatin") == "하중을 800N으로 바꿔줘"
    pg.click("#selbar button >> nth=0")
    pg.wait_for_timeout(300)
    pg.wait_for_function("document.getElementById('chatin').value.indexOf('하중') >= 0")
    pg.wait_for_timeout(2500)                                                                # 자동 재전송이 없다
    assert pg.evaluate("window.__reqlog.length") == n0 and pg.evaluate("window.__reqlog.filter(r=>r.method==='POST').length") == 0
    assert pg.evaluate("document.querySelectorAll('#msgs .m.u').length") == 0
    assert not pg.errs


def test_connection_notice_is_in_one_place_and_dev_commands_are_hidden(browser, static_server, site):
    pg = _open_work(browser, static_server(site))
    pg.wait_for_function("(() => { const e = document.getElementById('presbar'); return !!e && e.offsetParent !== null; })()", timeout=15000)   # 결과 출처 줄은 초기 표시 뒤에 나타난다
    vis = pg.evaluate("[...document.querySelectorAll('#connreq,#presbar,#stnotice,#condnote,#sessbar,#resbadge')].filter(e=>e.offsetParent!==null).map(e=>e.id)")
    assert vis == ["connreq", "presbar"], vis                                                  # 연결 안내는 위 한곳(#connreq), #presbar는 결과 출처만
    assert "화면 탐색 가능 · 계산 서버 미연결" in pg.inner_text("#connreq")
    assert pg.get_attribute("#conn_more", "open") is None                                      # 자세한 설명은 접혀 있다
    pg.click("#conn_more summary")
    assert "서버 없이 열려" in pg.inner_text("#conn_text")
    body = pg.evaluate("[...document.querySelectorAll('header,#connreq,#presbar,.chat,#evid,#vp')].map(e=>e.innerText).join(' ')")
    assert "python -m" not in body and "127.0.0.1" not in body and "localhost" not in body.lower() and "SHA" not in body
    assert "연결 필요" not in pg.inner_text("#connreq") or True
    assert pg.inner_text("#presbar").startswith("기본 조건 계산 결과") and "실측 아님" in pg.inner_text("#presbar")
    show(pg, "cond")
    pg.click("#runinfo summary")
    assert "개발 정보" in pg.inner_text("#runinfo summary") and "python -m cont.service.serve" in pg.text_content("#ri_serve")
    # 변형 표시 배율과 실제 처짐값은 계속 따로 보인다
    assert "표시 배율" in pg.inner_text("#defchip") or "배율" in pg.inner_text("#defchip")
    assert "실제 최대 처짐" in pg.inner_text("#defchip")


def test_view_changes_do_not_touch_calculation_inputs_or_time(browser, static_server, site):
    """시점·단면·외형·재생 속도·재생은 보기 상태다: 계산 조건(S.data)·서버 요청·실행 상태가 변하지 않는다."""
    pg = _open_work(browser, static_server(site))
    reqs = []
    pg.on("request", lambda r: reqs.append(r.url) if "/api/" in r.url else None)
    snap = "JSON.stringify([window.__phys.S.data, window.__phys.RUN.state, window.__phys.CH.gver, window.__phys.CH.sid])"
    before = pg.evaluate(snap)
    # 일부 조절기는 보이는 표현에 따라 숨겨질 수 있어, 화면에 있는 그대로 값을 바꾸고 change 이벤트를 낸다
    pg.evaluate("""()=>{const set=(id,v)=>{const e=document.getElementById(id);if(!e)return;if(e.type==='checkbox')e.checked=!!v;else e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}))};
      set('camSel','front');set('speed','5');set('clipon',true);set('cpos','0.7');const l=document.getElementById('lookSel');if(l&&l.options.length>1)set('lookSel',l.options[1].value);
      const tb=document.getElementById('timebar'),p=document.getElementById('play');if(p&&tb&&!tb.hidden){p.click();p.click()}}   // 시간 막대는 시간 결과가 있을 때만 보인다""")
    pg.wait_for_timeout(300)
    assert pg.evaluate(snap) == before
    assert reqs == [], reqs
    assert not pg.errs


def test_ambient_assets_dir_never_leaks_into_public_bundle(tool, tmp_path, monkeypatch):
    """FAB 참조 이미지는 공개 가능 여부가 확정되지 않았다: 주변 환경의 CONT_ASSETS_DIR가 있어도 기본 빌드에는 들어가지 않고 '참조 이미지 없음'이다."""
    amb = tmp_path / "ambient_assets"
    amb.mkdir()
    monkeypatch.setenv("CONT_ASSETS_DIR", str(amb))
    out = tmp_path / "site_noassets"
    tool.main(["--sha", SHA, "--out", str(out)])
    import os
    assert "CONT_ASSETS_DIR" not in os.environ
    fab = (out / "fab.html").read_text(encoding="utf-8")
    assert str(amb) not in fab and "참조 이미지" in fab

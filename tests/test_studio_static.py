"""공개 검토 빌드의 일반 Studio 진입(tools/build_review_site.py + dialogue/serve_studio_static.py).
index.html = serve_studio.PAGE(프로젝트·이전 대화·FLUX 지점·결과 갤러리) + 서버 연결 안내층, 체결 화면 = fastening.html(시작 템플릿).
서버가 없으면 '서버 연결 필요'만 보이고 과거 대화·프로젝트를 만들어 보이지 않는다. 정적 산출물에 사용자 프로젝트·대화 데이터가 없다.
브라우저 시험은 Chrome/Playwright가 없으면 건너뛴다. 실제 공개 서버·CORS·인증·대화 실행은 다루지 않는다."""
from __future__ import annotations

import importlib.util
import os
import re
import threading
from pathlib import Path

import pytest

from cont.dialogue import serve_studio as ss
from cont.dialogue import studio_chat as sc
from cont.dialogue import serve_studio_static as st

ROOT = Path(__file__).resolve().parents[1]
SHA = "0123456789abcdef0123456789abcdef01234567"


def _tool():
    spec = importlib.util.spec_from_file_location("build_review_site", ROOT / "tools" / "build_review_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _build(tool, out, *extra):
    """빌드 도구는 환경 변수를 바꾸므로(CONT_*_URL) 다른 시험으로 새지 않게 되돌린다."""
    saved = dict(os.environ)
    os.environ.pop("CONT_STUDIO_SERVER_URL", None)
    try:
        tool.main(["--sha", SHA, "--out", str(out), *extra])
    finally:
        os.environ.clear()
        os.environ.update(saved)


@pytest.fixture(scope="module")
def tool():
    return _tool()


@pytest.fixture(scope="module")
def site(tool, tmp_path_factory):
    out = tmp_path_factory.mktemp("sg_site")
    _build(tool, out)
    return out


@pytest.fixture(scope="module")
def site_srv(tool, tmp_path_factory):
    out = tmp_path_factory.mktemp("sg_site_srv")
    _build(tool, out, "--studio-server", "http://studio.example.test/")
    return out


def test_index_is_general_studio_and_fastening_is_template(site):
    idx = (site / "index.html").read_text(encoding="utf-8")
    assert 'id="pj"' in idx and "검토 기록" in idx and "결과" in idx                 # serve_studio.PAGE의 프로젝트 선택·지점·결과 갤러리
    assert "fastening.html" in idx and "체결 시작 템플릿" in idx   # 링크는 시작 카드에서 생성
    fa = (site / "fastening.html").read_text(encoding="utf-8")
    assert "체결" in fa and "일반 Studio(프로젝트" in fa and 'href="index.html"' in fa
    assert (site / "fastening.html").stat().st_size > 5000


def test_nav_still_three_screens(site):
    for name in ("index.html", "physics.html", "fab.html", "fastening.html"):
        t = (site / name).read_text(encoding="utf-8")
        hrefs = re.findall(r'<span class="psr"[^>]*>.*?</details></span>', t, re.S)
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
    assert pg.is_disabled("#np") and "서버 연결 필요" in pg.text_content("#pj")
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
    pg.wait_for_function("document.getElementById('sstate').dataset.s==='open'", timeout=15000)
    ctx.route(api + "/**", h)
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
    _build(tool, out, "--studio-server", api)
    yield out, api
    srv.shutdown()


# ---------- 합성 데이터: 60턴 초과 대화·다른 갈래·검토 지점 (시험용 합성 데이터이며 실제 과거 사용자 데이터 복구가 아니다) ----------
import hashlib  # noqa: E402

from cont_models.llm.base import LLMResponse  # noqa: E402

SYN = "(시험용 합성 데이터)"


class CountingProvider:
    """모델 호출 횟수를 세는 테스트용 공급자. 열기·조회에서 0이어야 하고, 보내기에서 늘어야 계측이 살아 있다."""
    name = model = "counting-test"

    def __init__(self):
        self.calls = 0

    def complete(self, messages, **opts):
        self.calls += 1
        return LLMResponse("합성 응답 " + SYN, "counting-test", "counting-test")


def _fingerprint(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def _meter(app, prov, root: Path) -> dict:
    """계측: 모델 호출·작업(계산) 등록 수·저장 파일 지문·개정(head·턴·결과 수). 범위는 이 서버 프로세스 안이다."""
    sess = app.ws.get()
    return {"model_calls": prov.calls, "jobs": len(getattr(app.jobs, "_jobs", {})), "files": _fingerprint(root),
            "head": sess.head, "turns": len(sess.turns), "results": len(sess._all_results()), "points": sess.flux.page(0, 500)["total"]}


@pytest.fixture
def syn(tool, tmp_path):
    root = tmp_path / "syn_root"
    root.mkdir()
    prov = CountingProvider()
    sess = sc.StudioSession(prov, root=root)
    srv = ss.make_server(sess, 0)
    app = srv.studio_app
    for i in range(1, 76):
        sess._append(sc.StudioTurn(f"합성 질문 {i} {SYN}", "chat", f"합성 답 {i} {SYN}"))
    sess.head = 30
    pa = sess.save_point("합성 지점 A(30턴 위치)")["id"]
    sess.head = 75
    pb = sess.save_point("합성 지점 B(75턴 위치)")["id"]
    sess.head = 30
    for i in range(1, 6):
        sess._append(sc.StudioTurn(f"합성 갈래 질문 {i} {SYN}", "chat", f"합성 갈래 답 {i} {SYN}"))
    sess.resume(pb)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    api = f"http://127.0.0.1:{srv.server_address[1]}"
    out = tmp_path / "site"
    _build(tool, out, "--studio-server", api)
    yield {"site": out, "api": api, "app": app, "sess": sess, "prov": prov, "root": root, "pa": pa, "pb": pb}
    for c in _CTXS:
        try:
            c.close()
        except Exception:
            pass
    _CTXS.clear()
    srv.shutdown()


_CTXS: list = []


def _routed_page(browser, api, log, same_origin=True):
    """same_origin=True: 서버 앞의 같은 출처 중계를 흉내 내려고 Origin 헤더를 뗀다(서버의 교차 출처 보호 때문에 정적 화면의 POST는 그대로는 거절된다)."""
    ctx = browser.new_context(viewport={"width": 1280, "height": 860})
    cors = {"access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*"}

    def h(route):
        r = route.request
        log.append((r.method, r.url))
        if r.method == "OPTIONS":
            return route.fulfill(status=204, headers=cors)
        try:
            resp = route.fetch(headers={k: v for k, v in r.headers.items() if not (same_origin and k.lower() == "origin")})
            route.fulfill(response=resp, headers={**resp.headers, **cors})
        except sync_api.Error:                                                              # 시험이 끝나 문맥이 닫히는 중의 요청
            pass

    ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(("file:", api)) else route.abort())   # 서버·파일 밖 요청은 막고 센다
    ctx.route(api + "/**", h)
    _CTXS.append(ctx)
    return ctx.new_page()


def _chain_sig(sess):
    return [(t.seq, t.prev, t.text, t.reply) for t in sess.chain()]


def test_older_turns_branch_and_readonly_open(browser, syn):
    app, sess, prov, root = syn["app"], syn["sess"], syn["prov"], syn["root"]
    assert sess.state_json()["turns_more"] and sess.state_json()["other_turns"] == 5
    base_all = [(t.seq, t.prev, t.text, t.reply) for t in sess.turns]
    base_chain = _chain_sig(sess)
    log: list = []
    pg = _routed_page(browser, syn["api"], log)
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    m0 = _meter(app, prov, root)
    pg.goto((syn["site"] / "index.html").as_uri())
    pg.wait_for_function("document.getElementById('sstate').dataset.s==='open'", timeout=15000)
    assert "프로젝트 열림" in pg.inner_text("#sstate") and "대화 75턴" in pg.inner_text("#sstate")
    # (a) 최근 60턴만 보이고, 이전 대화는 '조회'로 읽는다(UI)
    pg.wait_for_selector("#olderbtn", timeout=10000)
    assert "이전 대화 15턴" in pg.inner_text("#log") and "합성 질문 16 " in pg.inner_text("#log") and "합성 질문 15 " not in pg.inner_text("#log")
    assert pg.is_visible("#brn") and "다른 갈래 5턴" in pg.inner_text("#brn")
    pg.click("#olderbtn")
    pg.wait_for_selector("#older .m")
    older = pg.inner_text("#older")
    assert "합성 질문 1 " in older and "합성 질문 15 " in older and "합성 질문 16 " not in older and SYN in older
    assert "가장 처음 대화까지 모두 불러옴" in pg.inner_text("#olderbtn")
    # (f) 열기·조회: 모델 호출·계산·저장·개정 증가 0 (계측 범위는 아래 양성 대조로 확인)
    m1 = _meter(app, prov, root)
    assert m1 == m0, "열기·조회가 상태를 바꿨다"
    assert m1["model_calls"] == 0 and m1["jobs"] == 0
    assert all(meth in ("GET", "OPTIONS") for meth, _ in log) and log
    assert not errs
    # (c) 검토 지점 A에서 새 갈래로 이어 쓴다 → 원래 갈래·기록 유지
    pg.click("#pb")
    pg.wait_for_selector("#ptsl button")
    pg.locator("#ptsl > div", has_text="합성 지점 A").locator("button").click()
    pg.wait_for_function("document.getElementById('brn').textContent.includes('다른 갈래 50턴')", timeout=10000)
    assert [x[0] for x in _chain_sig(sess)] == list(range(1, 31))
    pg.fill("#t", "갈래에서 이어 쓰는 합성 질문 " + SYN)
    pg.click("#b")
    pg.wait_for_function("document.getElementById('log').innerText.includes('합성 응답')", timeout=15000)
    assert prov.calls == 1                                                                   # 양성 대조: 보내기에서는 계측이 올라간다
    assert any(meth == "POST" for meth, _ in log) and _meter(app, prov, root)["files"] != m1["files"]
    after_all = {(t.seq, t.prev, t.text, t.reply) for t in sess.turns}
    assert set(base_all) <= after_all and len(after_all) == len(base_all) + 1                # 기존 80턴은 그대로, 새 턴 1개만 늘었다
    new = [t for t in sess.turns if t.seq not in {b[0] for b in base_all}][0]
    assert new.prev == 30 and new.seq == 81
    # 원래 갈래(지점 B 위치)로 돌아오면 처음 흐름이 그대로다
    pg.click("#pb")
    pg.wait_for_selector("#ptsl button")
    pg.locator("#ptsl > div", has_text="합성 지점 B").locator("button").click()
    pg.wait_for_function("document.getElementById('log').innerText.includes('합성 질문 75 ')", timeout=10000)
    assert _chain_sig(sess) == base_chain
    assert not errs


def test_state_labels_unreached_noproject_open(browser, syn, tool, tmp_path):
    # 서버 미도달
    out = tmp_path / "site_dead"
    _build(tool, out, "--studio-server", "http://127.0.0.1:9")
    ctx = browser.new_context()
    ctx.route("http://127.0.0.1:9/**", lambda r: r.abort())
    pg = ctx.new_page()
    pg.goto((out / "index.html").as_uri())
    pg.wait_for_function("document.getElementById('sstate').dataset.s==='fail'", timeout=10000)
    assert "서버에 닿지 못했습니다" in pg.inner_text("#sstate")
    # 서버 도달 · 프로젝트 미선택(없는 프로젝트를 주소로 지정)
    log: list = []
    pg2 = _routed_page(browser, syn["api"], log)
    pg2.goto((syn["site"] / "index.html").as_uri() + "?project=prj-없음")
    pg2.wait_for_function("document.getElementById('sstate').dataset.s==='noproject'", timeout=10000)
    assert "프로젝트를 선택하세요" in pg2.inner_text("#sstate")
    # 프로젝트 열림
    pg3 = _routed_page(browser, syn["api"], [])
    pg3.goto((syn["site"] / "index.html").as_uri())
    pg3.wait_for_function("document.getElementById('sstate').dataset.s==='open'", timeout=10000)
    pg3.context.close()


def test_synthetic_data_not_in_static_output_and_marked(syn):
    for p in syn["site"].glob("*.html"):
        t = p.read_text(encoding="utf-8")
        assert "합성 질문" not in t and "합성 지점" not in t, p.name


def test_cross_origin_post_is_refused_by_server(syn):
    """정적 화면(다른 출처)에서 서버로 POST하면 서버의 교차 출처 보호가 거절한다. 공개 연결에는 이 정책 결정이 남아 있다(이 작업은 서버 코드를 바꾸지 않는다)."""
    import http.client
    import json as _json
    c = http.client.HTTPConnection(syn["api"].split("//")[1])
    c.request("POST", "/api/turn", _json.dumps({"text": "x"}), {"Content-Type": "application/json", "Origin": "https://example.test"})
    r = c.getresponse()
    assert r.status == 400 and syn["prov"].calls == 0


def test_display_names_renamed_but_internal_ids_kept(site, syn):
    """표시명은 검토 기록 / 이어서 검토, 내부 키·API·ID는 그대로(옛 지점·링크 호환)."""
    idx = (site / "index.html").read_text(encoding="utf-8")
    assert "FLUX" not in idx and "검토 지점" not in idx and "여기서 이어 하기" not in idx
    assert 'id="pb"' in idx and "/api/point/" in idx and "/api/points" in idx and "/physics?result=" in idx
    import http.client
    import json as _json
    host = syn["api"].split("//")[1]
    c = http.client.HTTPConnection(host)
    c.request("GET", "/api/points?offset=0&limit=50")
    pts = _json.loads(c.getresponse().read())
    ids = [p["id"] for p in pts["points"]]
    assert ids and all(re.fullmatch(r"ckp-\d{3,}", i) for i in ids)                  # 옛 형식 ID 그대로
    assert (syn["root"] / "studio_flux.json").is_file()                                   # 저장 파일 이름 그대로
    before = _chain_sig(syn["sess"])
    c = http.client.HTTPConnection(host)
    c.request("POST", "/api/point/" + syn["pa"] + "/resume", _json.dumps({}), {"Content-Type": "application/json"})   # 옛 지점 ID로 이어 하기(API)
    assert c.getresponse().status == 200 and len(_chain_sig(syn["sess"])) == 30
    c = http.client.HTTPConnection(host)
    c.request("POST", "/api/point/" + syn["pb"] + "/resume", _json.dumps({}), {"Content-Type": "application/json"})
    assert c.getresponse().status == 200 and _chain_sig(syn["sess"]) == before

"""상단 Studio · Physics · FAB 전환 틀과 Physics 화면."""
import pytest

from cont.view.physics_page import engines_ready, engines_wanted, render_physics
from cont.view.switcher import product_urls, switcher_html, with_switcher


def test_switcher_marks_current_and_links_others(monkeypatch):
    monkeypatch.setenv("CONT_FAB_URL", "http://example.test/fab")
    h = switcher_html("physics")
    assert h.count('aria-current="page"') == 1 and ">Physics</a>" in h and "http://example.test/fab" in h
    assert [h.index(n) for n in ("Studio", "Physics", "FAB")] == sorted(h.index(n) for n in ("Studio", "Physics", "FAB"))


def test_unknown_address_is_not_a_link(monkeypatch):
    monkeypatch.setenv("CONT_STUDIO_URL", "")
    monkeypatch.setattr("cont.view.switcher.product_urls", lambda: {"studio": "", "physics": "x", "fab": "y"})
    h = switcher_html("fab")
    assert 'class="tab"' in h and "Studio" in h


def test_unknown_product_and_bad_page():
    with pytest.raises(KeyError):
        switcher_html("nope")
    with pytest.raises(ValueError):
        with_switcher("<p>no style</p>", "fab")
    assert set(product_urls()) == {"studio", "physics", "fab"}


def test_all_screens_carry_the_switcher(tmp_path):
    from cont.fab.catalog import catalog
    from cont.fab.store import render_store
    from cont.view import diagnosis_app
    from cont.dialogue.serve_diagnosis import main as diag_main
    assert 'aria-current="page" href' in render_store(catalog()) and 'class="psw"' in render_physics()
    out = tmp_path / "d.html"
    diag_main(["--out", str(out)])
    assert 'class="psw"' in out.read_text(encoding="utf-8")
    from cont.dialogue.serve_fastening import main as fast_main
    out2 = tmp_path / "f.html"
    fast_main(["--out", str(out2)])
    page = out2.read_text(encoding="utf-8")
    assert 'class="psw"' in page and ">Studio</a>" in page


def test_physics_page_lists_real_engines_and_waiting_ones():
    from cont.packs import names
    ready = engines_ready()
    assert {x["key"] for x in ready if x["pack"]} == set(names())
    wanted = engines_wanted()
    assert wanted and wanted == sorted(wanted, key=lambda x: (-len(x["types"]), x["name"]))
    page = render_physics()
    assert "지금 있는 엔진" in page and "아직 없는 엔진" in page and "계산값" in page


def test_pages_workflow_builds_all_four_screens_with_relative_tab_links():
    from pathlib import Path
    y = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "demo.yml").read_text(encoding="utf-8")
    for f in ("site/index.html", "site/physics.html", "site/fab.html", "site/diagnosis.html"):
        assert f in y
    for e in ("CONT_STUDIO_URL=index.html", "CONT_PHYSICS_URL=physics.html", "CONT_FAB_URL=fab.html"):
        assert e in y


def test_env_urls_become_tab_links(monkeypatch):
    monkeypatch.setenv("CONT_PHYSICS_URL", "physics.html")
    assert 'href="physics.html"' in switcher_html("fab")


@pytest.mark.browser
@pytest.mark.parametrize("vp", [(390, 844), (360, 740), (1280, 720), (1440, 900)])
def test_narrow_logged_in_top_bar_keeps_account_and_tabs_inside_and_shows_full_project_name(vp):
    """HTTPS 로그인 상태, 긴 한글 프로젝트 이름: 계정·공간 탭·프로젝트가 화면 안에서 눌리고, 줄인 이름은 프로젝트 메뉴에서 전부 읽힌다.
    자동 브라우저(Chromium)의 화면 폭 흉내이며 실제 휴대폰 확인이 아니다."""
    import json

    sync_api = pytest.importorskip("playwright.sync_api")
    name = "ConT-외부인수-보01 아주 긴 한글 프로젝트 이름 시험용"
    page = with_switcher("<!doctype html><html><head><meta name=viewport content='width=device-width,initial-scale=1'><style>body{margin:0}</style></head><body><main style='height:1200px'>본문</main></body></html>",
                         "studio", {"home": "/", "studio": "/studio", "physics": "/physics", "fab": "/fab"}, "server")
    box = "(s)=>{const e=document.querySelector(s),b=e.getBoundingClientRect(),t=document.elementFromPoint(b.left+b.width/2,b.top+b.height/2);return {l:b.left,r:b.right,t:b.top,b:b.bottom,h:b.height,hit:!!t&&(t===e||e.contains(t))}}"
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox"])
        pg = b.new_context(viewport={"width": vp[0], "height": vp[1]}).new_page()
        pg.route("https://cont.test/**", lambda r: r.fulfill(status=200, content_type="application/json", body='{"scope":"0123456789abcdef"}') if "__scope" in r.request.url
                 else r.fulfill(status=200, content_type="text/html; charset=utf-8", body=page))
        pg.add_init_script("try{sessionStorage.setItem('cont.project','prj-long');sessionStorage.setItem('cont.project_name',%s)}catch(e){}" % json.dumps(name))
        pg.goto("https://cont.test/studio")
        pg.wait_for_selector("#cont-am:not([hidden])")
        for sel in (".psn", ".psw nav a:nth-child(1)", ".psw nav a:nth-child(2)", ".psw nav a:nth-child(3)", "#cont-project", "#cont-am-s"):
            r = pg.evaluate(box, sel)
            assert r["l"] >= 0 and r["r"] <= vp[0] and r["hit"], (vp, sel, r)                        # 화면 안, 가려지지 않음
        if vp[0] <= 760:
            assert pg.evaluate(box, "#cont-am-s")["h"] >= 44 and pg.evaluate(box, "#cont-project")["h"] >= 44   # 좁은 화면: 누를 높이
        assert pg.evaluate("document.documentElement.scrollWidth") <= vp[0]                           # 가로 스크롤 없음
        assert pg.evaluate("(()=>{const e=document.getElementById('cont-project');return e.scrollWidth>e.clientWidth})()")   # 상단의 이름은 줄여 보인다
        pg.click("#cont-project")
        m = pg.evaluate(box, "#cont-pm>div")
        assert m["l"] >= 0 and m["r"] <= vp[0] and m["b"] <= vp[1], m
        assert pg.inner_text("#cont-pfull") == "프로젝트: " + name                                    # 메뉴에서 전체 이름
        f = pg.evaluate("(()=>{const e=document.getElementById('cont-pfull');return e.scrollWidth<=e.clientWidth+1})()")
        assert f                                                                                      # 잘리지 않고 줄바꿈으로 보인다
        pg.click("#cont-project")
        pg.click("#cont-am-s")
        m = pg.evaluate(box, "#cont-am>div")
        assert m["l"] >= 0 and m["r"] <= vp[0] and m["b"] <= vp[1], m
        r = pg.evaluate(box, "#lob")
        assert r["l"] >= 0 and r["r"] <= vp[0] and r["hit"], r                                        # 로그아웃 버튼이 화면 안에서 눌린다
        b.close()

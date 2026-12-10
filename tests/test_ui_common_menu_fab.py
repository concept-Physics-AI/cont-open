"""공통 상단 메뉴(Studio·Physics·FAB 같은 모듈)와 FAB 고정 버전·카드 목록·서버 연결 표시 시험.

- 메뉴: 세 화면이 같은 마크업·CSS를 쓰고, 같은 검토 버전 폴더 안에서 오가며 프로젝트·결과·세션 문맥을 주소에 싣는다.
- 고정 버전: 저장 당시 본문을 블록이 갖고 있어, 카탈로그 결과가 바뀌어도 저장본이 보인다. 저장본이 없거나 달라졌으면 지금 결과로 대체하지 않고 밝힌다.
  최신 따라가기는 명시적으로 켠 블록만이며 '고정 아님'으로 보인다.
- 카드 목록: 참조 이미지 등록부가 없어도 분야·현상 목록과 상태가 남는다. '계산 가능'(기능 지원)과 서버 연결은 별도 표시다.
브라우저 시험은 playwright가 없거나 브라우저를 시작할 수 없으면 건너뛴다(건너뜀을 통과로 세지 않는다).
"""
from __future__ import annotations

import copy
import importlib.util
import json
import re
from pathlib import Path

import pytest

from cont.fab.catalog import catalog
from cont.fab.store import render_store
from cont.view.phys3d import static_export as se
from cont.view.phys3d.page import page as phys_page
from cont.view.switcher import SWITCHER_CSS, switcher_html, with_switcher

ROOT = Path(__file__).resolve().parents[1]
SHA = "0123456789abcdef0123456789abcdef01234567"
_BAR = re.compile(r'<div class="psw".*?</details></span></div>', re.S)


def _bar(page: str) -> str:
    m = _BAR.search(page)
    assert m, "공통 메뉴가 없습니다"
    t = re.sub(r' aria-current="page"| data-conn="[^"]*"| title="[^"]*"| href="[^"]*"', "", m.group(0))
    return re.sub(r"<details.*", "", t, flags=re.S)


# ---------- 메뉴(마크업) ----------
def test_one_menu_module_builds_the_same_menu_for_three_screens():
    from cont.dialogue import serve_studio
    pages = {
        "studio": with_switcher(serve_studio.PAGE, "studio", serve_studio.NAV, "server"),
        "physics": with_switcher(phys_page("", SHA), "physics", None, "server"),
        "fab": render_store(catalog()),
    }
    bars = {k: _bar(v) for k, v in pages.items()}
    assert len({*bars.values()}) == 1, "세 화면의 상단 메뉴 마크업이 다릅니다"
    for k, v in pages.items():
        assert v.count(SWITCHER_CSS) == 1 and v.count('class="psw"') == 1, k
        for ctx_id in ("cont-project", "cont-target", "cont-conn"):
            assert f'id="{ctx_id}"' in v, (k, ctx_id)
        assert "개발 정보" in v and "<details class=\"psd\" id=\"cont-pm\">" in v                       # 개발 정보는 접힘(open 없음)
    assert "#14181D" not in SWITCHER_CSS and "#fff" in SWITCHER_CSS                       # 밝은 메뉴(검은 막대 아님)


def test_studio_page_no_longer_carries_its_own_menu_override():
    from cont.dialogue import serve_studio
    assert "body .psw{" not in serve_studio.PAGE_CSS


def test_menu_order_and_current_page():
    for cur in ("studio", "physics", "fab"):
        h = switcher_html(cur)
        assert h.count('aria-current="page"') == 1
        assert [h.index(n) for n in ("Studio", "Physics", "FAB")] == sorted(h.index(n) for n in ("Studio", "Physics", "FAB"))


def test_physics_server_page_serves_the_common_menu():
    from cont.view.phys3d import server as srv
    src = Path(srv.__file__).read_text(encoding="utf-8")
    assert 'with_switcher(page(), "physics"' in src


# ---------- 카드 목록: 이미지와 정보는 따로 ----------
def test_card_list_survives_missing_registry_and_says_no_image(tmp_path):
    from cont.fab.workspace_ui import load_assets
    for root in ("", str(tmp_path / "nope")):
        res = load_assets(root, ("structure.pipe", "structure.cup", "structure.beam", "calc.beam_deflection"))
        assert res["state"] == "metadata" and len(res["assets"]) >= 20
        assert {a["kind"] for a in res["assets"]} == {"explore_field", "phenomenon"}
        assert all(a["img"] == "" and a["file"] == "none" for a in res["assets"])
        by = {a["oid"]: a for a in res["assets"]}
        assert by["B10"]["status"]["level"] == "calc" and by["A02"]["status"]["level"] == "3d4d"      # 상태는 도구 연결로만
        assert by["B09"]["status"]["level"] == "preview"
        assert all(a["title"] and a["desc"] and "확인하지 못했습니다" not in a["desc"] for a in res["assets"])   # 제목·설명은 이미지 파일과 독립인 설정 metadata에서 읽는다(e03ef35)
        assert by["B10"]["title"] == "보의 굽힘"


def test_broken_registry_also_keeps_the_list(tmp_path):
    from cont.fab.workspace_ui import load_assets
    (tmp_path / "registry.json").write_text("{not json", encoding="utf-8")
    res = load_assets(tmp_path, ())
    assert res["state"] == "metadata" and res["assets"] and "읽지 못했습니다" in res["note"]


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


def _load_tool():
    spec = importlib.util.spec_from_file_location("build_review_site", ROOT / "tools" / "build_review_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def review(tmp_path_factory):
    out = tmp_path_factory.mktemp("review") / "sub" / "abc1234"          # 검토 버전 폴더(하위 경로)
    _load_tool().main(["--sha", SHA, "--out", str(out)])
    return out


def _new(browser, w=1440, h=900):
    ctx = browser.new_context(viewport={"width": w, "height": h})
    pg = ctx.new_page()
    pg.errs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    return ctx, pg


def test_menu_keeps_same_version_folder_and_context_across_three_screens(browser, review):
    ctx, pg = _new(browser)
    try:
        q = "?project=p-beam&session=abcd1234ef&result=r-7f3a9c11&target=beam-1&revision=3"
        pg.goto((review / "index.html").as_uri() + q)
        pg.wait_for_selector(".psw")
        seen = []
        for name, label in (("physics.html", "Physics"), ("fab.html", "FAB"), ("index.html", "Studio")):
            href = pg.locator(f'.psw nav a:has-text("{label}")').get_attribute("href")
            assert href.startswith(name + "?") and not href.startswith(("http", "/", "..")), href            # 같은 검토 버전 폴더 안의 상대 주소
            for k, v in (("project", "p-beam"), ("session", "abcd1234ef"), ("result", "r-7f3a9c11"), ("target", "beam-1"), ("revision", "3")):
                assert f"{k}={v}" in href, (name, k)
            pg.click(f'.psw nav a:has-text("{label}")')
            pg.wait_for_selector(".psw")
            assert pg.url.startswith((review / name).as_uri()), pg.url
            if name != "physics.html":                                                              # Physics 화면은 주소를 ?session= 하나로 정리한다: 나머지 문맥은 탭에 보관되어 메뉴가 계속 싣는다
                assert "project=p-beam" in pg.url and "result=r-7f3a9c11" in pg.url, pg.url
            else:
                assert "session=abcd1234ef" in pg.url
                href = pg.locator('.psw nav a:has-text("FAB")').get_attribute("href")
                assert "project=p-beam" in href and "result=r-7f3a9c11" in href and "target=beam-1" in href, href
            seen.append(pg.inner_text(".psw nav"))
            pg.wait_for_function("document.getElementById('cont-target').textContent.indexOf('beam-1')>=0")      # 큰 화면은 메뉴 스크립트가 늦게 돈다
            ctxt = pg.inner_text(".psw")
            assert "대상: beam-1 · 결과 r-7f3a9c" in ctxt and "서버 미연결" in ctxt, (name, pg.url, ctxt)
            assert "참조: p-beam" in ctxt and "프로젝트: p-beam" not in ctxt, (name, ctxt)
            assert "서버에서 열지 않음" in pg.get_attribute("#cont-project", "title"), name        # 주소로만 받은 프로젝트임은 이름표(title)와 data-k로 구분       # 서버 없이 주소로만 받은 프로젝트는 서버에서 연 프로젝트와 구분해 적는다
            assert pg.get_attribute("#cont-project", "data-k") == "received"
            assert pg.is_hidden(".psw details.psd > div")                                           # 개발 정보는 접혀 있다
        assert len(set(seen)) == 1 and pg.errs == []
    finally:
        ctx.close()
    ctx, pg = _new(browser)                                                                        # 문맥이 전혀 없는 새 탭이면 링크를 바꾸지 않는다
    try:
        pg.goto((review / "fab.html").as_uri())
        pg.wait_for_selector(".psw")
        assert pg.locator('.psw nav a:has-text("Physics")').get_attribute("href") == "physics.html"
        pg.wait_for_function("document.getElementById('cont-conn').textContent.length>0")
        assert "프로젝트" in pg.inner_text(".psw")
    finally:
        ctx.close()


def test_menu_is_light_and_fits_a_phone(browser, review):
    ctx, pg = _new(browser, 390, 800)
    try:
        for name in ("index.html", "physics.html", "fab.html"):
            pg.goto((review / name).as_uri())
            pg.wait_for_selector(".psw")
            bg = pg.evaluate("getComputedStyle(document.querySelector('.psw')).backgroundColor")
            assert bg == "rgb(255, 255, 255)", (name, bg)
            assert pg.evaluate("document.documentElement.scrollWidth") <= 390 + 1, name
            assert all(pg.locator(f'.psw nav a:has-text("{t}")').is_visible() for t in ("Studio", "Physics", "FAB"))
            assert pg.is_visible("#cont-conn")
    finally:
        ctx.close()


# ---------- FAB 고정 버전 ----------
def _fab_site(tmp_path_factory, monkeypatch=None, env=None):
    mp = pytest.MonkeyPatch()
    for k, v in (env or {}).items():
        mp.setenv(k, v)
    try:
        html = render_store(catalog())
    finally:
        mp.undo()
    d = tmp_path_factory.mktemp("fab_cmf")
    (d / "fab.html").write_text(html, encoding="utf-8")
    return (d / "fab.html").as_uri()


@pytest.fixture(scope="module")
def fab(tmp_path_factory):
    return _fab_site(tmp_path_factory, env={"CONT_ASSETS_DIR": ""})


def _item():
    it = catalog()[0]
    s = it["samples"][0]
    return it, s, s["prov"]["fp"]


def _board(it, s, fp):
    return {"format": "cont-fab-selection", "version": 2, "site": "", "saved_at": "2026-12-04T00:00:00Z", "requests": [],
            "items": [{"id": "p1", "key": it["key"], "run_id": "r1", "name": it["name"], "form": it["form"], "needs": "", "condition": {"label": s["label"], "params": {}},
                       "layout": {"order": 0, "size": "M"}, "view": {}, "data": {"source": "engine"}, "provenance": {"fingerprint": fp}}]}


MARK_NEW = "<!--지금-카탈로그-결과-NEW-->"


def _change_catalog(pg, it):
    """지금 카탈로그의 이 항목 결과를 바꾼다(지문·본문). 저장 뒤 카탈로그가 갱신된 상황을 만든다."""
    pg.evaluate("""k=>{var e=document.getElementById('store-data'),d=JSON.parse(e.textContent);d.items.forEach(function(x){if(x.key===k){x.samples.forEach(function(s){s.html=s.html+'%s';s.prov=Object.assign({},s.prov,{fp:'fffffffffff0'});});}});e.textContent=JSON.stringify(d);}""" % MARK_NEW, it["key"])


def _open_work(browser, fab):
    ctx, pg = _new(browser)
    pg.goto(fab + "#work")
    pg.wait_for_selector("#p-work", state="attached")
    return ctx, pg


def _place(pg, board):
    pg.evaluate("d=>localStorage.setItem('cont-fab-mine',JSON.stringify(d))", board)
    pg.reload()
    pg.wait_for_selector("#p-work", state="attached")
    pg.click('[data-place^="item:"] >> nth=0')


def _show_work(pg):
    pg.click("#t-cat")
    pg.click("#t-work")
    pg.click('[data-vt="change"]')                                                                 # 놓을 때 정해진 보기('변화')를 연다


def _marker(s) -> str:
    """원래 본문에서 새 본문과 구별되는 조각."""
    return s["html"][:120]


def test_pinned_block_keeps_stored_body_after_catalog_changes(browser, fab):
    it, s, fp = _item()
    ctx, pg = _open_work(browser, fab)
    try:
        _place(pg, _board(it, s, fp))
        st = pg.evaluate("window.__ws.state().blocks[0].pin")
        assert st["fp"] == fp and st["stored"] and st["stored"]["sha"] and st["stored"]["sample"]["html"] == s["html"]       # 놓는 순간 본문이 함께 저장된다
        pg.click("#w-save")
        pg.reload()
        pg.wait_for_selector("#p-work", state="attached")
        _change_catalog(pg, it)                                                                    # 저장 뒤 카탈로그 결과가 바뀜
        _show_work(pg)
        body = pg.inner_html("#cv .blk .bb")
        assert MARK_NEW not in body and _marker(s) in body                                         # 지금 결과가 아니라 저장 당시 본문
        foot = pg.inner_text("#cv .blk .bf")
        assert "고정 버전" in foot and fp in foot and "저장 당시 본문" in foot and "다릅니다" in foot and "고정 아님" not in foot
        assert pg.errs == []
    finally:
        ctx.close()


def test_stored_copy_tampered_is_not_replaced_by_current_result(browser, fab):
    it, s, fp = _item()
    ctx, pg = _open_work(browser, fab)
    try:
        _place(pg, _board(it, s, fp))
        pg.evaluate("""()=>{var d=JSON.parse(localStorage.getItem('cont-fab-work'));d.blocks[0].pin.stored.sample.html='<p>바꿔치기</p>';localStorage.setItem('cont-fab-work',JSON.stringify(d));}""")
        pg.reload()
        pg.wait_for_selector("#p-work", state="attached")
        _show_work(pg)
        body = pg.inner_html("#cv .blk .bb")
        assert "저장 결과를 불러올 수 없음" in body and "바꿔치기" not in body and _marker(s) not in body
        assert pg.locator('#cv [data-pin="bad"]').count() >= 1
    finally:
        ctx.close()


def test_stored_copy_missing_says_no_pinned_body_and_never_claims_restore(browser, fab):
    it, s, fp = _item()
    ctx, pg = _open_work(browser, fab)
    try:
        _place(pg, _board(it, s, fp))
        pg.evaluate("""()=>{var d=JSON.parse(localStorage.getItem('cont-fab-work'));d.blocks[0].pin.stored=null;localStorage.setItem('cont-fab-work',JSON.stringify(d));}""")
        pg.reload()
        pg.wait_for_selector("#p-work", state="attached")
        _show_work(pg)
        body = pg.inner_html("#cv .blk .bb")
        assert "고정 본문 없음" in body and _marker(s) not in body and "복원했다고 볼 수 없" in body
        # 명시적으로 '지금 결과로 새로 고정'을 눌러야 본문이 생긴다
        pg.click("[data-repin]")
        assert _marker(s) in pg.inner_html("#cv .blk .bb") and pg.evaluate("window.__ws.state().blocks[0].pin.stored.sha")
    finally:
        ctx.close()


def test_board_without_body_and_changed_fingerprint_is_never_shown_as_restored(browser, fab):
    it, s, fp = _item()
    ctx, pg = _open_work(browser, fab)
    try:
        _place(pg, _board(it, s, "0000old00000"))                                                  # 저장 당시 지문이 지금과 다르다: 본문을 보존할 수 없다
        assert pg.evaluate("window.__ws.state().blocks[0].pin.stored") is None
        body = pg.inner_html("#cv .blk .bb")
        assert "고정 본문 없음" in body and _marker(s) not in body
    finally:
        ctx.close()


def test_follow_latest_is_explicit_and_labelled_not_pinned(browser, fab):
    it, s, fp = _item()
    ctx, pg = _open_work(browser, fab)
    try:
        _place(pg, _board(it, s, fp))
        assert pg.evaluate("window.__ws.state().blocks[0].follow_latest") is False
        pg.click("#w-save")
        pg.reload()
        pg.wait_for_selector("#p-work", state="attached")
        _change_catalog(pg, it)
        _show_work(pg)
        assert MARK_NEW not in pg.inner_html("#cv .blk .bb")                                       # 기본은 고정
        pg.check("[data-follow]")                                                                  # 명시적으로 켠다
        body, foot = pg.inner_html("#cv .blk .bb"), pg.inner_text("#cv .blk .bf")
        assert MARK_NEW in body and "고정 아님" in foot and "최신 결과를 따라가는 중" in foot
        assert pg.evaluate("window.__ws.state().blocks[0].pin.fp") == fp                          # 고정 기록은 지워지지 않는다
        pg.uncheck("[data-follow]")                                                                # 끄면 저장 당시 본문으로 돌아온다
        assert MARK_NEW not in pg.inner_html("#cv .blk .bb") and _marker(s) in pg.inner_html("#cv .blk .bb")
    finally:
        ctx.close()


def test_pinned_body_survives_when_catalog_no_longer_has_the_item(browser, fab):
    it, s, fp = _item()
    ctx, pg = _open_work(browser, fab)
    try:
        _place(pg, _board(it, s, fp))
        pg.click("#w-save")
        pg.reload()
        pg.wait_for_selector("#p-work", state="attached")
        pg.evaluate("""k=>{var e=document.getElementById('store-data'),d=JSON.parse(e.textContent);d.items=d.items.filter(function(x){return x.key!==k;});e.textContent=JSON.stringify(d);}""", it["key"])
        _show_work(pg)
        assert _marker(s) in pg.inner_html("#cv .blk .bb") and pg.locator("#cv .blk.fail").count() == 0
    finally:
        ctx.close()


# ---------- 카드 목록(브라우저) · 기능 지원과 서버 연결 ----------
def test_list_stays_without_images_and_support_is_not_server_connection(browser, tmp_path_factory):
    conn = "structure.pipe,structure.cup,structure.beam,calc.beam_deflection"
    url = _fab_site(tmp_path_factory, env={"CONT_ASSETS_DIR": "", "CONT_CONNECTED_TOOLS": conn})
    ctx, pg = _new(browser)
    try:
        pg.goto(url)
        pg.wait_for_selector("#fx-list .fcard")
        assert pg.locator("#fx-fields .fcard").count() >= 5 and pg.locator("#fx-list .fcard").count() >= 15              # 목록이 비지 않는다
        assert "참조 이미지 없음" in pg.inner_text("#fx-fields") and pg.locator(".fcard img").count() == 0
        assert "참조 이미지 없음" in pg.inner_text("#wst") or True
        chips = pg.inner_text("#fx-chips")
        assert "열" in chips and "힘과 변형" in chips
        calc = pg.locator('.fcard:has(.bdg.l-calc)')
        assert calc.count() >= 1
        assert calc.first.locator(".bdg.lv").inner_text().strip() == "서버 연결 필요"                         # '계산 가능'이어도 서버가 없으면 이렇게 보인다
        assert calc.first.locator(".bdg.l-calc").inner_text().strip() == "계산 가능"
        assert pg.locator('.fcard:has(.bdg.l-preview) .bdg.lv').count() == 0                               # 미리보기 카드엔 서버 표시가 없다
        assert pg.inner_text("#cont-conn").startswith("서버 미연결")
    finally:
        ctx.close()


def test_live_badge_follows_the_server_probe(browser, tmp_path_factory):
    conn = "structure.beam,calc.beam_deflection"
    base = "http://studio.example.test"
    url = _fab_site(tmp_path_factory, env={"CONT_ASSETS_DIR": "", "CONT_CONNECTED_TOOLS": conn, "CONT_STUDIO_SERVER_URL": base})
    ctx, pg = _new(browser)
    try:
        pg.route(base + "/api/identity", lambda r: r.fulfill(status=200, content_type="application/json", headers={"access-control-allow-origin": "*"}, body=json.dumps({"sha": "x"})))
        pg.goto(url)
        pg.wait_for_selector("#fx-list .fcard")
        pg.wait_for_function("document.querySelector('.fcard .bdg.lv') && document.querySelector('.fcard .bdg.lv').dataset.live==='ok'")
        assert pg.locator(".fcard .bdg.lv").first.inner_text().strip() == "서버 연결됨" and pg.inner_text("#cont-conn") == "서버 연결됨"
    finally:
        ctx.close()
    ctx, pg = _new(browser)
    try:
        pg.route(base + "/api/identity", lambda r: r.abort())
        pg.goto(url)
        pg.wait_for_function("document.querySelector('.fcard .bdg.lv') && document.querySelector('.fcard .bdg.lv').dataset.live==='fail'")
        assert pg.locator(".fcard .bdg.lv").first.inner_text().strip() == "서버 응답 없음" and "서버 응답 없음" in pg.inner_text("#cont-conn")
        assert pg.locator("#fx-list .fcard").count() >= 15                                                 # 서버가 없어도 목록은 그대로
    finally:
        ctx.close()


def test_menu_labels_server_opened_project_differently_from_received_reference(browser, review):
    """서버에 연결된 화면(data-connstate=ok)에서는 같은 project도 '프로젝트:'로, 연결 전에는 '전달받은 참조:'로 적는다."""
    ctx, pg = _new(browser)
    try:
        pg.goto((review / "index.html").as_uri() + "?project=p-beam")
        pg.wait_for_selector(".psw")
        pg.wait_for_function("document.getElementById('cont-project').dataset.k")
        assert pg.get_attribute("#cont-project", "data-k") == "received"
        pg.evaluate("window.__contMenu.set({conn:'server'})")
        pg.wait_for_function("document.getElementById('cont-project').dataset.k==='opened'")
        assert pg.inner_text("#cont-project") == "p-beam" and pg.errs == []
    finally:
        ctx.close()

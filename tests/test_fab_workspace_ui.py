"""FAB 화면 틀(기본 물리 탐색 · 내 작업 · 고급 설정) 시험.

- 카드 상태(미리보기 / 3D·4D / 계산 가능)가 연결된 도구로만 갈리고, 전부 '완료'로 보이지 않는다.
- 참조 이미지 파일이 없거나 바뀌면 다른 이미지로 대체하지 않고 상태를 밝힌다.
- 블록 놓기·옮기기·크기·저장·다시 열기, 기존 보드 저장 형식(cont-fab-selection@2) 호환, 고정 버전과 '최신 따라가기'.
- 블록 하나가 실패해도 나머지는 그대로 보인다. 연결되지 않은 것(AI 전달·공통 시간 재생·CSV 구조·단위 인식)은 연결된 것처럼 보이지 않는다.
화면 시험은 브라우저(playwright)로 실제 클릭한다. 브라우저를 시작할 수 없으면 건너뛰며, 건너뜀을 통과로 세지 않는다.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from cont.assets import Asset, AssetRegistry
from cont.fab.catalog import catalog
from cont.fab.store import render_store
from cont.fab.workspace_ui import card_status, load_assets, migrate_board_doc, resolve_pin

PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8ffff3f0005fe02fea7d6c4e60000000049454e44ae426082")
CONN = ("structure.pipe", "structure.cup", "structure.beam", "calc.beam_deflection")


def _mk_root(root: Path) -> Path:
    reg = AssetRegistry(root / "registry.json", root)
    spec = [("a01", "A01", "열전달", "explore_field", ()), ("a02", "A02", "유동·압력", "explore_field", ("structure.pipe",)),
            ("b09", "B09", "힘·변형", "phenomenon", ()), ("b10", "B10", "힘·변형", "phenomenon", ("structure.beam", "calc.beam_deflection")),
            ("c01", "C01", "프로젝트", "project", ())]
    for slug, oid, field, kind, links in spec:
        rel = f"v02/cards/{slug}.png"
        (root / "v02" / "cards").mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(PNG)
        reg.register(Asset(asset_id=f"ast-cont-{slug}-v02", field=field, target=field, title=f"{oid} 제목", source_path=rel, thumbnail_path=rel, card_path=rel,
                           card_sha256=hashlib.sha256(PNG).hexdigest(), origin="gpt_made", original_id=oid, kind=kind, description=f"{oid} 설명", tool_links=links))
    return root


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    return _mk_root(tmp_path_factory.mktemp("assets"))


def _by(res):
    return {a["oid"]: a for a in res["assets"]}


# ---- 카드 상태
def test_card_status_is_decided_only_by_connected_tools():
    assert card_status([], CONN)["level"] == "preview"
    assert card_status(["structure.pipe"], CONN)["level"] == "3d4d"
    assert card_status(["structure.beam", "calc.beam_deflection"], CONN)["level"] == "calc"
    off = card_status(["structure.pipe", "calc.beam_deflection"], [])                    # 도구가 연결되어 있지 않으면 이미지일 뿐
    assert off["level"] == "preview" and off["tools_not_connected"] == ["structure.pipe", "calc.beam_deflection"]


def test_cards_show_three_distinct_statuses_not_all_complete(root):
    res = load_assets(root, CONN)
    labels = {a["status"]["label"] for a in res["assets"]}
    assert labels == {"미리보기", "3D·4D", "계산 가능"}
    assert sum(a["status"]["level"] == "preview" for a in res["assets"]) >= 2           # 전부 완료로 보이지 않는다
    assert all(a["from_gpt"] and not a["counts_as_cont_generation"] for a in res["assets"])
    assert {a["kind"] for a in res["assets"]} == {"explore_field", "phenomenon"}        # 프로젝트·안내 카드는 탐색 화면에 섞지 않는다


def test_without_asset_folder_the_state_is_stated_not_faked(tmp_path):
    res = load_assets(tmp_path / "nope", CONN)
    assert res["state"] == "metadata" and "CONT_ASSETS_DIR" in res["note"]
    assert res["assets"] and all(a["img"] == "" and a["file"] == "none" for a in res["assets"])           # 이미지가 없어도 목록·상태는 남는다


def test_missing_or_changed_card_file_is_never_replaced(tmp_path):
    r = _mk_root(tmp_path)
    (r / "v02/cards/a01.png").unlink()
    (r / "v02/cards/b09.png").write_bytes(PNG + b"x")
    res = load_assets(r, CONN)
    a = _by(res)
    assert res["state"] == "partial" and a["A01"]["file"] == "missing" and a["B09"]["file"] == "changed"
    assert a["A01"]["img"] == "" and a["B09"]["img"] == "" and a["A02"]["img"].startswith("data:")


# ---- 저장 형식 호환·고정 버전
OLD_DOC = {"format": "cont-fab-selection", "version": 2, "site": "", "saved_at": "2026-11-30T00:00:00Z", "requests": [],
           "items": [{"id": "p2", "key": "k2", "run_id": "r2", "name": "둘째", "condition": {"label": "M10"}, "layout": {"order": 1, "size": "L"}, "provenance": {"fingerprint": "ff22"}},
                     {"id": "p1", "key": "k1", "run_id": "r1", "name": "첫째", "condition": {"label": "M8"}, "layout": {"order": 0, "size": "S"}, "provenance": {"fingerprint": "ff11"}}]}


def test_old_board_doc_without_kind_becomes_blocks_and_is_not_modified():
    before = copy.deepcopy(OLD_DOC)
    blocks = migrate_board_doc(OLD_DOC)
    assert OLD_DOC == before                                                            # 원본은 그대로
    assert [b["ref"] for b in blocks] == ["k1", "k2"] and [b["size"] for b in blocks] == ["S", "L"]
    assert all(b["kind"] == "item" and b["follow_latest"] is False and b["pin"]["fp"] for b in blocks)
    with pytest.raises(ValueError):
        migrate_board_doc({"format": "other", "items": []})


def test_version_is_pinned_by_default_and_follow_latest_is_opt_in():
    b = {"pin": {"fp": "aa"}, "follow_latest": False}
    assert resolve_pin(b, "bb") == {"fp": "aa", "stale": True, "followed": False}      # 기본: 고정, 달라졌으면 '이전 결과'
    assert resolve_pin(b, "aa")["stale"] is False
    assert resolve_pin({**b, "follow_latest": True}, "bb") == {"fp": "bb", "stale": False, "followed": True}


# ---- 화면 조립
@pytest.fixture(scope="module")
def page(root):
    mp = pytest.MonkeyPatch()
    mp.setenv("CONT_ASSETS_DIR", str(root))
    mp.setenv("CONT_CONNECTED_TOOLS", ",".join(CONN))
    html = render_store(catalog())
    mp.undo()
    return html


def test_page_keeps_catalog_and_old_board_format(page):
    for needle in ('id="shelves"', 'id="build"', 'id="bopen"', "cont-fab-mine", "cont-fab-selection", 'id="p-fx"', 'id="p-work"', 'id="p-cat"', 'id="adv"'):
        assert needle in page
    assert page.count('<details class="adv"') == 1 and "open" not in page.split('<details class="adv"')[1].split(">")[0]       # 고급 설정은 접혀 있다


def test_page_never_uses_forbidden_terms_in_new_frame(page):
    from cont.fab import workspace_ui as w
    text = w.WS_HTML + w.WS_NAV + w.WS_JS
    for bad in ("가짜", "fake", "dummy", "localhost", "127.0.0.1"):
        assert bad not in text


# ---- 화면(브라우저)
sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def site(tmp_path_factory, page):
    d = tmp_path_factory.mktemp("fab_ws")
    (d / "fab.html").write_text(page, encoding="utf-8")
    return (d / "fab.html").as_uri()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox"])
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        yield b
        b.close()


def _open(browser, site, w=1440, h=900, tab=""):
    ctx = browser.new_context(viewport={"width": w, "height": h})
    pg = ctx.new_page()
    pg.errs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    pg.goto(site + tab)
    pg.wait_for_selector("#p-fx", state="attached")
    return ctx, pg


def test_explore_cards_show_distinct_statuses_and_basic_physics_only(browser, site):
    ctx, pg = _open(browser, site)
    try:
        assert pg.is_visible("#p-fx") and not pg.is_visible("#p-cat")                       # 처음 화면은 기본 물리 탐색(산업 카탈로그 아님)
        chips = pg.inner_text("#fx-chips")
        for f in ("열", "유동", "힘과 변형", "진동", "파동"):
            assert f in chips
        assert {t.strip() for t in pg.locator(".fcard .bdg:not(.lv)").all_inner_texts()} == {"미리보기", "3D·4D", "계산 가능"}
        assert "참조 이미지" in pg.inner_text("#fx-note") and "아닙니다" in pg.inner_text("#fx-note")
        assert pg.errs == []
    finally:
        ctx.close()


def test_place_move_resize_save_and_reopen(browser, site):
    ctx, pg = _open(browser, site)
    try:
        pg.click('#fx-list .fcard:nth-child(1) [data-tray]')
        pg.click('#fx-list .fcard:nth-child(2) [data-tray]')
        assert pg.inner_text("#tray-n") == "2"
        pg.click("#tray-go")
        assert pg.locator("#cv .blk").count() == 2                                       # 담으면 작업 화면에 바로 놓인다(별도 '놓기' 단계 없음)
        titles = pg.locator("#cv .blk .bh b").all_inner_texts()
        assert len(titles) == 2
        pg.click('[data-mv^="1:"] >> nth=0')                                               # 첫 블록을 뒤로
        assert pg.locator("#cv .blk .bh b").all_inner_texts() == titles[::-1]
        pg.click('[data-sz^="L:"] >> nth=0')
        assert "s-L" in pg.locator("#cv .blk").nth(0).get_attribute("class")
        pg.click("#w-save")
        before = pg.evaluate("window.__ws.doc()")
        pg.reload()
        pg.wait_for_selector("#p-work", state="attached")
        after = pg.evaluate("window.__ws.doc()")
        assert [(b["ref"], b["size"], b["order"]) for b in after["blocks"]] == [(b["ref"], b["size"], b["order"]) for b in before["blocks"]]
        assert pg.locator("#cv .blk .bh b").all_inner_texts() == titles[::-1]
        assert after["tray"] == before["tray"] and after["format"] == "cont-fab-workspace" and after["version"] == 1
    finally:
        ctx.close()


def _item_for_doc():
    it = catalog()[0]
    s = it["samples"][0]
    return it, s, ((s.get("prov") or {}).get("fp") or "")


def _board_doc(it, s, fp):
    return {"format": "cont-fab-selection", "version": 2, "site": "", "saved_at": "2026-11-30T00:00:00Z", "requests": [],
            "items": [{"id": "p1", "key": it["key"], "run_id": "", "name": it["name"], "form": it["form"], "needs": "", "condition": {"label": s["label"], "params": {}},
                       "layout": {"order": 0, "size": "M"}, "view": {}, "data": {"source": "engine"}, "provenance": {"fingerprint": fp}}]}


def test_old_board_file_loads_pinned_and_marks_previous_result(browser, site):
    it, s, fp = _item_for_doc()
    old = _board_doc(it, s, "0000old")                                                      # 저장 당시 지문이 지금과 다르다
    ctx, pg = _open(browser, site, tab="#work")
    try:
        pg.evaluate("d=>localStorage.setItem('cont-fab-mine',JSON.stringify(d))", old)
        raw = pg.evaluate("localStorage.getItem('cont-fab-mine')")
        pg.reload()
        pg.click('[data-place^="item:"] >> nth=0')
        blk = pg.locator("#cv .blk").nth(0)
        assert "고정 본문 없음" in blk.inner_text() and "이전 결과" not in blk.inner_text()       # 기존 보드에는 저장 당시 본문이 없다: 지금 결과로 대체하지 않는다
        assert pg.evaluate("localStorage.getItem('cont-fab-mine')") == raw                  # 보드 저장본은 그대로
        if fp:
            pg.check('[data-follow]')                                                       # 최신 따라가기는 사용자가 켠다
            assert "고정 아님" in pg.locator("#cv .blk").nth(0).inner_text()
            assert pg.evaluate("window.__ws.state().blocks[0].pin.fp") == "0000old"          # 따라가기는 고정 기록을 지우지 않는다
    finally:
        ctx.close()


def test_one_failed_block_keeps_the_rest(browser, site):
    ctx, pg = _open(browser, site, tab="#work")
    try:
        pg.click('#t-fx')
        pg.click('#fx-list .fcard:nth-child(1) [data-tray]')
        pg.click('#tray-go')
        d = pg.evaluate("window.__ws.doc()")
        d["blocks"].append({"id": "b99", "kind": "x-unknown", "ref": "없는-항목", "label": "", "title": "깨진 블록", "size": "M", "order": 5, "tab": d["blocks"][0]["tab"], "pin": {"fp": "x"}, "follow_latest": False})
        pg.evaluate("d=>{window.__ws.load(d);}", d)
        pg.click('#t-cat'); pg.click('#t-work')
        assert pg.locator("#cv .blk").count() == 2 and pg.locator("#cv .blk.fail").count() == 1
        assert "표시하지 못했습니다" in pg.inner_text("#cv .blk.fail") and pg.locator("#cv .blk:not(.fail) img").count() == 1
    finally:
        ctx.close()


def test_unconnected_features_are_shown_as_unconnected(browser, site):
    ctx, pg = _open(browser, site, tab="#work")
    try:
        assert not pg.is_disabled("#ai-send") and "Studio" in pg.inner_text("#ai-send")      # Studio 입력칸으로 질문 초안을 넘긴다(모델은 여기서 호출하지 않는다)
        assert pg.is_disabled("#w-play") and "미연결" in pg.inner_text("#w-play")
        pg.click("#drw-csv summary")                                                         # CSV는 접힌 서랍에 있다: 열어서 쓴다
        pg.set_input_files("#csv-f", files=[{"name": "내신호.csv", "mimeType": "text/csv", "buffer": "시간,전류\n0,1\n1,2\n".encode()}])
        pg.wait_for_function("document.getElementById('csv-st').innerText.indexOf('완료')>=0")           # 파일 읽기는 비동기다
        st = pg.inner_text("#csv-st")
        assert "올림" in st and "완료" in st and "구조 인식" in st and "미연결" in st and "미확인" in st      # 올림 완료 ≠ 인식 완료
        assert not pg.locator("#adv").evaluate("e=>e.open")
        assert "계산에 연결되지 않았습니다" in pg.locator("#adv .fn").text_content()
    finally:
        ctx.close()


def test_narrow_screen_has_no_horizontal_overflow(browser, site):
    ctx, pg = _open(browser, site, w=390, h=844)
    try:
        for tab in ("fx", "work"):
            pg.click(f"#t-{tab}")
            assert pg.evaluate("document.documentElement.scrollWidth") <= 392
    finally:
        ctx.close()


def test_scene_pick_preview_cancel_apply_properties_save_reopen(browser, site):
    """원본 자산 고르기 → 큰 장면 미리보기 → 취소(변화 없음) → 적용 → 속성(버튼) → 저장 → 다시 열기."""
    ctx, pg = _open(browser, site + "?project=prj-fab-1", tab="")
    try:
        pg.click("#t-work")
        n_src = pg.locator("#sc-src button").count()
        assert n_src >= 1 and "원본 자산" in pg.inner_text("#fscene")
        assert pg.is_disabled("#sc-apply") and pg.is_disabled("#sc-cancel")                 # 고르기 전에는 적용·취소가 꺼져 있다
        pg.click("#sc-src button >> nth=0")
        assert pg.get_attribute("#sc-stage", "data-mode") == "preview" and pg.is_enabled("#sc-apply")
        assert pg.locator("#cv .blk").count() == 0                                           # 미리보기만으로는 놓이지 않는다
        pg.click("#sc-cancel")
        assert pg.get_attribute("#sc-stage", "data-mode") == "empty" and pg.locator("#cv .blk").count() == 0
        pg.click("#sc-src button >> nth=0")
        pg.click("#sc-apply")
        assert pg.locator("#cv .blk").count() == 1
        assert "배치된 참조 이미지" in pg.inner_text("#sc-prop") and "prj-fab-1" in pg.inner_text("#sc-prop")
        assert pg.get_attribute("#sc-studio", "href") == "/studio?project=prj-fab-1"
        pg.click("#sc-src button >> nth=0"); pg.click("#sc-apply")                          # 하나 더(같은 원본을 다시 놓을 수 있다)
        assert pg.locator("#cv .blk").count() == 2
        first = pg.locator("#cv .blk .bh b").nth(0).inner_text()
        pg.click('[data-pp="size:L"]')
        assert pg.inner_text('#sc-prop [data-k=size]') == "L"
        pg.click('[data-pp="mv:-1"]')                                                        # 버튼으로 순서 바꾸기(드래그 아님)
        assert pg.inner_text('#sc-prop [data-k=order]') == "1"
        pg.click("#w-save")
        before = pg.evaluate("window.__ws.doc().blocks.map(b=>[b.ref,b.size,b.order])")
        pg.reload()
        pg.wait_for_selector("#p-work", state="attached")
        pg.click("#t-work")
        assert pg.evaluate("window.__ws.doc().blocks.map(b=>[b.ref,b.size,b.order])") == before
        assert pg.locator("#cv .blk").count() == 2
        pg.click("#cv .blk >> nth=0")                                                        # 다시 열어도 속성이 나온다
        assert "배치된" in pg.inner_text("#sc-prop")
        pg.click('[data-pp="rm"]')
        assert pg.locator("#cv .blk").count() == 1 and pg.locator("#sc-src button").count() == n_src   # 빼도 원본 자산은 남는다
        assert pg.errs == []
    finally:
        ctx.close()


@pytest.fixture()
def served(page, tmp_path, monkeypatch):
    """FAB 화면을 http로 내보내고 /physics-api/* 는 실제 Physics 서버로 넘긴다(게이트웨이와 같은 한 출처). 계산은 Physics 서버가 한다."""
    import http.server
    import threading
    import urllib.request

    from cont.view.phys3d.server import make_server

    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "phys"))
    phys = make_server(0, "fab-review-test")
    threading.Thread(target=phys.serve_forever, daemon=True).start()
    pbase = f"http://127.0.0.1:{phys.server_address[1]}"
    calls: list[str] = []

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):  # noqa: D401
            pass

        def do_GET(self):  # noqa: N802
            if self.path.startswith("/physics-api/"):
                calls.append(self.path)
                try:
                    r = urllib.request.urlopen(pbase + self.path[len("/physics-api"):], timeout=30)
                    body, code = r.read(), 200
                except urllib.error.HTTPError as e:
                    body, code = e.read(), e.code
                self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body); return
            body = page.encode("utf-8")
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(body)

    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{web.server_address[1]}/", calls, pbase
    finally:
        web.shutdown(); web.server_close(); phys.shutdown(); phys.server_close()


def test_part_review_result_reference_partial_apply_and_reject(browser, served):
    """부품(블록) 선택 → 물리 검토 요청(실제 Physics 보 계산 2회) → 결과 참조 → 거절은 변화 없음 → 적용은 고른 블록에만 → 저장·다시 열기."""
    import json
    import urllib.request

    url, calls, pbase = served
    ctx, pg = _open(browser, url + "?project=prj-fab-1")
    try:
        pg.click("#t-work")
        for _ in range(2):                                                                    # 같은 원본으로 두 블록을 놓는다
            pg.click("#sc-src button >> nth=0"); pg.click("#sc-apply")
        assert pg.locator("#cv .blk").count() == 2
        pg.click("#cv .blk >> nth=0 >> .bb")                                                  # 첫 블록(부품)을 고른다
        assert "물리 검토" in pg.inner_text("#sc-prop") and "실제 부품을 계산하는 것이 아닙니다" in pg.inner_text("#sc-prop") and "길이 400 mm" in pg.inner_text("#sc-prop")
        pg.fill("#rv-new", "3000")
        pg.click("#rv-ask")
        pg.wait_for_selector("#rv-res", timeout=30000)
        direct = json.load(urllib.request.urlopen(pbase + "/api/beam?load_n=3000"))["results"]["deflection"]
        assert f"{round(direct['max_mm'], 4):g}" in pg.inner_text("#rv-res") and direct["fingerprint"] in pg.inner_text("#sc-prop")   # 값·지문은 Physics 계산 그대로
        assert sum("/api/beam" in c for c in calls) == 2
        pg.click("#rv-reject")                                                                # 거절: 하중이 바뀌지 않는다
        assert pg.evaluate("window.__ws.doc().blocks[0].params") is None and pg.get_attribute("#rv-state", "data-state") == "rejected"
        pg.fill("#rv-new", "3000"); pg.click("#rv-ask"); pg.wait_for_selector("#rv-res", timeout=30000)
        pg.click("#rv-apply")                                                                 # 적용: 고른 블록에만
        d = pg.evaluate("window.__ws.doc().blocks")
        assert d[0]["params"] == {"load_n": 3000} and "params" not in d[1] and d[0]["review"]["state"] == "applied"
        pg.click("#w-save")
        pg.reload(); pg.wait_for_selector("#p-work", state="attached"); pg.click("#t-work")
        d2 = pg.evaluate("window.__ws.doc().blocks")
        assert d2[0]["params"] == {"load_n": 3000} and d2[0]["review"]["state"] == "applied" and "params" not in d2[1]
        pg.click("#cv .blk >> nth=0 >> .bb")
        assert pg.get_attribute("#rv-state", "data-state") == "applied" and pg.input_value("#rv-cur") == "3000"
        assert pg.errs == []
    finally:
        ctx.close()


def test_review_failure_applies_nothing_and_says_so(browser, served):
    url, calls, pbase = served
    ctx, pg = _open(browser, url)
    try:
        pg.click("#t-work"); pg.click("#sc-src button >> nth=0"); pg.click("#sc-apply")
        pg.fill("#rv-new", "0"); pg.click("#rv-ask")                                           # 잘못된 값은 요청하지 않는다
        assert "0보다 커야" in pg.inner_text("#rv-msg") and not calls
        pg.route("**/physics-api/**", lambda r: r.abort())                                     # 연결 실패
        pg.fill("#rv-new", "3000"); pg.click("#rv-ask")
        pg.wait_for_function("document.getElementById('rv-msg').innerText.includes('검토하지 못했습니다')", timeout=10000)
        assert pg.locator("#rv-apply").count() == 0 and pg.evaluate("window.__ws.doc().blocks[0].params") is None
    finally:
        ctx.close()


# ---- 내 작업 첫 화면: 고정한 보 결과(값·단위·개정·종류)와 Physics 다시 열기
_PIN_BOARD = {"items": [{"title": "Physics 보 결과 abcd1234 (개정 4)", "pin_title": "보 처짐 결과", "pin": True, "kind": "result", "open_url": "/fab/pin/pin-x?project=prj-001",
                         "physics_url": "/physics?session=4499b5858105c9c1&project=prj-001",
                         "pin_summary": {"label": "최대 처짐", "value": 0.491898, "unit": "mm", "at_mm": 250, "revision": 4, "kind": "Physics 계산 결과"}}]}


def _serve_fab(pg, page_html):
    """file:// 에서는 fetch가 막히므로 가짜 http 출처(.test)에 화면과 보드 응답을 올린다."""
    pg.route("http://fab.test/api/fab/board*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(_PIN_BOARD)))
    pg.route("http://fab.test/fab*", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=page_html))


def test_my_work_opens_first_when_the_project_has_pins_and_shows_value_unit_revision(browser, page):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    try:
        pg = ctx.new_page()
        _serve_fab(pg, page)
        pg.goto("http://fab.test/fab?project=prj-001")
        pg.wait_for_selector("#wkp-l .rcard", timeout=10000)
        assert pg.evaluate("document.body.dataset.tab") == "work"                                  # 고정본이 있으면 내 작업이 먼저
        txt = pg.inner_text("#wkp-l .rcard")
        assert "보 처짐 결과" in txt and "0.491898" in txt and "mm" in txt and "위치 250 mm" in txt and "개정 4" in txt and "Physics 계산 결과" in txt and "고정됨" in txt, txt
        assert "abcd1234" not in txt                                                                 # 내부 id는 제목에 쓰지 않는다
        assert pg.get_attribute("#wkp-l .ropen", "href") == _PIN_BOARD["items"][0]["open_url"] and pg.locator("#wkp-l .ropen").count() == 1   # 처음 할 동작은 결과 열기 하나
        assert not pg.is_visible("#fscene")                                                          # 배치 장면은 '배치 편집'을 눌러야 열린다
        assert pg.evaluate("document.getElementById('wkp-l').getBoundingClientRect().bottom") < 720
        pg.click("#wk-edit")
        assert pg.is_visible("#fscene") and pg.get_attribute("#wk-edit", "aria-expanded") == "true"
        pg.click("#wk-edit")
        assert not pg.is_visible("#fscene")
        # 사용자가 직접 탐색 탭을 누르면 그 선택을 존중한다
        pg.click("#t-fx")
        pg.wait_for_timeout(500)
        assert pg.evaluate("document.body.dataset.tab") == "fx"
    finally:
        ctx.close()


def test_explicit_hash_keeps_the_explore_tab_even_with_pins(browser, page):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    try:
        pg = ctx.new_page()
        _serve_fab(pg, page)
        pg.goto("http://fab.test/fab?project=prj-001#fx")
        pg.wait_for_selector("#wkp-l .rcard", state="attached", timeout=10000)
        pg.wait_for_timeout(500)
        assert pg.evaluate("document.body.dataset.tab") == "fx"
    finally:
        ctx.close()


def test_reference_only_project_keeps_the_explore_tab(browser, page):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    try:
        pg = ctx.new_page()
        pg.route("http://fab.test/api/fab/board*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps({"items": [{"title": "참조 이미지", "kind": "asset", "pin": False}]})))
        pg.route("http://fab.test/fab*", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=page))
        pg.goto("http://fab.test/fab?project=prj-002")
        pg.wait_for_selector("#wkp-l .mi", state="attached", timeout=10000)
        pg.wait_for_timeout(500)
        assert pg.evaluate("document.body.dataset.tab") == "fx"                                      # 고정 결과가 없으면 자동으로 옮기지 않는다
    finally:
        ctx.close()


def test_project_without_pins_shows_a_short_empty_state_and_opens_the_scene_only_on_edit(browser, page):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    try:
        pg = ctx.new_page()
        pg.route("http://fab.test/api/fab/board*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps({"items": []})))
        pg.route("http://fab.test/fab*", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=page))
        pg.goto("http://fab.test/fab?project=prj-003#work")
        pg.wait_for_function("document.getElementById('wkp-l').textContent.includes('고정한 결과가 없습니다')", timeout=10000)
        assert not pg.is_visible("#fscene") and pg.is_visible("#wk-edit")
        pg.click("#wk-edit")
        assert pg.is_visible("#fscene") and pg.get_attribute("#wk-edit", "aria-expanded") == "true"
    finally:
        ctx.close()

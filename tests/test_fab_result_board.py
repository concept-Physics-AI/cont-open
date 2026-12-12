"""FAB 결과 배치 화면: 셈 기준(카드·계산기·조건별 결과), 결과의 출처(대상·조건·계산기·데이터 성격·개정), 담기→배치→저장→다시 열기, 이전 결과 표시.

화면 시험은 브라우저(playwright)로 실제 클릭한다. 브라우저를 시작할 수 없으면 건너뛰며, 건너뜀을 통과로 세지 않는다.
"""
from __future__ import annotations

import functools
import http.server
import json
import re
import threading

import pytest

from cont.fab.catalog import calc_counts, catalog, fingerprint, load, types_data
from cont.fab.store import render_store


@pytest.fixture(scope="module")
def items():
    return catalog()


@pytest.fixture(scope="module")
def page_html(items):
    return render_store(items)


# ---- 셈 기준
def test_counts_separate_cards_calculators_and_condition_results(items):
    cn = calc_counts(items, types_data()["types"])
    assert cn["cards"] == len(items) and cn["results"] == sum(len(i["samples"]) for i in items)
    assert 1 <= cn["calculators"] < cn["cards"]                                     # 같은 계산기의 다른 표현은 카드만 늘린다
    by: dict[str, list[str]] = {}
    for i in items:
        by.setdefault(i["calculator"], []).append(i["key"])
    stress = by["fastening_stress_field"]
    assert {"fastening_field", "field_mises", "field_radial", "field_shear", "field_displacement", "interface_pressure"} <= set(stress)
    assert len(by) == cn["calculators"] and set(by) == set(load()["calculators"])        # 쓰이지 않는 계산기를 목록에 두지 않는다
    assert cn["types_open"] == sum(1 for t in types_data()["types"] if not t["covered_by"]) > 0


def test_catalog_rejects_unknown_calculator_or_basis(tmp_path, monkeypatch):
    import pathlib

    import yaml

    import cont.fab.catalog as cat
    src = pathlib.Path(__file__).resolve().parents[1] / "config" / "fab" / "catalog.yaml"
    raw = yaml.safe_load(src.read_text(encoding="utf-8"))
    (tmp_path / "fab").mkdir()
    monkeypatch.setattr(cat, "CONFIG_DIR", tmp_path)
    try:
        for field, value, msg in (("calculator", "nope", "unknown calculator"), ("basis", "measured", "unknown basis")):
            bad = yaml.safe_load(src.read_text(encoding="utf-8"))
            bad["items"][0][field] = value
            (tmp_path / "fab" / "catalog.yaml").write_text(yaml.safe_dump(bad, allow_unicode=True), encoding="utf-8")
            cat.load.cache_clear()
            with pytest.raises(ValueError, match=msg):
                cat.load()
    finally:
        monkeypatch.undo()
        cat.load.cache_clear()
    assert raw["items"][0]["calculator"] in raw["calculators"]


def test_page_shows_three_counts_and_not_the_old_product_engine_wording(page_html, items):
    text = re.sub(r"<script.*?</script>|<style.*?</style>|<svg.*?</svg>", "", page_html, flags=re.S)
    cn = calc_counts(items, types_data()["types"])
    for n, label in ((cn["cards"], "카드"), (cn["calculators"], "계산기"), (cn["results"], "조건별 결과")):
        assert f"<b>{n}</b><span>{label}</span>" in page_html
    assert "상품 (엔진)" not in text and "같은 계산기의 다른 표현은 카드만 늘립니다" in text
    assert "가짜" not in text and "fake" not in text.lower() and "dummy" not in text.lower()


# ---- 출처
def test_every_sample_carries_target_condition_calculator_basis_and_revision(items):
    for it in items:
        for s in it["samples"]:
            pv = s["prov"]
            assert pv["target"] and pv["calculator"] == it["calculator"] and pv["basis"] == it["basis"] and re.fullmatch(r"[0-9a-f]{12}", pv["fp"])
    sized = [s for it in items for s in it["samples"] if s["params"].get("size")]
    assert sized and all(s["prov"]["target"].startswith("예제 볼트 조인트 ") for s in sized)
    synth = [s for it in items if it["basis"] == "synthetic" for s in it["samples"]]
    assert synth and all(s["prov"]["target"].startswith("합성 데이터") or s["params"].get("size") for s in synth)


def test_fingerprint_is_stable_and_changes_when_the_result_changes(items):
    again = catalog()
    assert [s["prov"]["fp"] for i in items for s in i["samples"]] == [s["prov"]["fp"] for i in again for s in i["samples"]]
    s = dict(items[0]["samples"][0])
    changed = {**s, "facts": [*s["facts"][:-1], ["x", "다른 값"]]}
    assert fingerprint(s) == s["prov"]["fp"] and fingerprint(changed) != fingerprint(s)
    other = {**s, "params": {**s["params"], "torque": 999}}
    assert fingerprint(other) != fingerprint(s)


# ---- 화면(브라우저)
sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def site(tmp_path_factory, page_html):
    d = tmp_path_factory.mktemp("fab_site")
    (d / "fab.html").write_text(page_html, encoding="utf-8")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(d))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    handler.func.log_message = lambda *a, **k: None
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/fab.html"
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        yield b
        b.close()


def _open(browser, site):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    pg = ctx.new_page()
    pg.errs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    pg.goto(site + "#cat")
    pg.wait_for_selector('body[data-ready="1"]')
    return ctx, pg


def _pick3(pg):
    pg.click('.item[data-k="fastening_hidden"] [data-add]')
    pg.click('.item[data-k="fastening_field"] [data-add]')
    pg.click('.item[data-k="signal_spectrum"] [data-add]')


def test_card_detail_says_what_the_result_is_and_where_it_came_from(browser, site):
    ctx, pg = _open(browser, site)
    pg.click('.item[data-k="fastening_hidden"] [data-open]')
    pg.wait_for_selector("#detail[open]")
    assert pg.inner_text("#d-st") == "기본 조건 계산 결과 · 검증 전"
    prov = pg.inner_text("#d-prov")
    for w in ("예제 볼트 조인트", "규격 M", "볼트 조인트 체결 해석", "화면을 만들 때 미리 계산해 넣은 결과", "계산 서버 미연결", "지문 "):
        assert w in prov
    pg.click("#d-close")
    pg.click('.item[data-k="signal_spectrum"] [data-open]')
    pg.wait_for_selector("#detail[open]")
    assert "합성 데이터 위 계산 결과 · 실측 아님" in pg.inner_text("#d-st") and "합성 데이터" in pg.inner_text("#d-prov")
    assert pg.errs == []
    ctx.close()


def test_pick_place_save_and_reopen_keeps_order_size_condition_and_revision(browser, site):
    ctx, pg = _open(browser, site)
    _pick3(pg)
    pg.click("#bopen")
    pg.wait_for_selector("#build[open]")
    assert pg.locator(".tile").count() == 3
    pg.locator(".tile").nth(1).locator('[data-sz="L"]').click()
    pg.locator(".tile").nth(2).locator('[data-mv="-1"]').click()                 # 3번째를 앞으로
    order = [t.get_attribute("data-id") for t in pg.locator(".tile").all()]
    pg.locator(".tile").nth(0).click()
    assert "이 결과의 출처" in pg.inner_text("#b-side") and "대상" in pg.inner_text("#b-side")
    pg.click("#b-save")
    saved = json.loads(pg.evaluate("localStorage.getItem('cont-fab-mine')"))
    assert [i["provenance"]["fingerprint"] for i in saved["items"]] and all(re.fullmatch(r"[0-9a-f]{12}", i["provenance"]["fingerprint"]) for i in saved["items"])
    assert saved["source_mode"] == "static" and {i["provenance"]["basis"] for i in saved["items"]} == {"engine", "synthetic"}
    pg2 = ctx.new_page()                                                           # 새 창(다시 열기)
    pg2.goto(site + "#cat")
    pg2.wait_for_selector('body[data-ready="1"]')
    pg2.click("#bopen")
    pg2.click("#b-local")
    pg2.wait_for_selector(".tile")
    assert pg2.locator(".tile").count() == 3 and pg2.locator(".tile .stale").count() == 0
    assert [s["layout"]["size"] for s in saved["items"]].count("L") == 1
    assert [t.get_attribute("class").split()[1] for t in pg2.locator(".tile").all()] == [f"s-{i['layout']['size']}" for i in sorted(saved["items"], key=lambda x: x["layout"]["order"])]
    assert order == [i["id"] for i in sorted(saved["items"], key=lambda x: x["layout"]["order"])]       # 배치 순서가 저장·복원된다
    assert not pg.errs
    ctx.close()


def test_changed_result_is_marked_as_previous_result_until_the_user_repins(browser, site):
    ctx, pg = _open(browser, site)
    _pick3(pg)
    pg.click("#bopen")
    pg.wait_for_selector("#build[open]")
    pg.click("#b-save")
    d = json.loads(pg.evaluate("localStorage.getItem('cont-fab-mine')"))
    d["items"][0]["provenance"]["fingerprint"] = "000000000000"                      # 저장 뒤 그 조건의 계산 결과가 달라진 것과 같은 상태
    pg.evaluate("d=>localStorage.setItem('cont-fab-mine',JSON.stringify(d))", d)
    pg.click("#b-local")
    pg.wait_for_selector(".tile")
    assert pg.locator(".tile .stale").count() == 1 and "이전 결과" in pg.locator(".tile .stale").inner_text()
    pg.click("#b-close")
    assert "이전 결과" in pg.inner_text("#got")                                      # 담은 띠에도 보인다
    pg.click("#bopen")
    assert pg.locator(".tile .stale").count() == 1                                   # 저장하지 않고 닫았다 열어도 사라지지 않는다
    pg.click(".tile .stale [data-repin]")
    assert pg.locator(".tile .stale").count() == 0                                   # 사용자가 바꾸기를 눌렀을 때만 사라진다
    ctx.close()


def test_old_format_file_without_revision_does_not_claim_it_changed(browser, site):
    ctx, pg = _open(browser, site)
    _pick3(pg)
    pg.click("#bopen")
    pg.click("#b-save")
    d = json.loads(pg.evaluate("localStorage.getItem('cont-fab-mine')"))
    for i in d["items"]:
        i.pop("provenance")
    pg.evaluate("d=>localStorage.setItem('cont-fab-mine',JSON.stringify(d))", d)
    pg.click("#b-local")
    pg.wait_for_selector(".tile")
    assert pg.locator(".tile .stale").count() == 0 and "개정 기록이 없는 이전 형식" in pg.inner_text("#b-canvas")
    ctx.close()


def test_board_tiles_are_not_clipped_when_a_notice_makes_them_taller(browser, site):
    ctx, pg = _open(browser, site)
    _pick3(pg)
    pg.click("#bopen")
    pg.click("#b-save")
    d = json.loads(pg.evaluate("localStorage.getItem('cont-fab-mine')"))
    d["items"][0]["provenance"]["fingerprint"] = "000000000000"
    pg.evaluate("d=>localStorage.setItem('cont-fab-mine',JSON.stringify(d))", d)
    pg.click("#b-local")
    pg.wait_for_selector(".tile .stale")
    h, sh = pg.evaluate("()=>{const t=document.querySelector('.tile');return [t.getBoundingClientRect().height,t.scrollHeight]}")
    assert h >= sh - 2                                                                # 안내가 붙어도 조건·배치 단추가 잘리지 않는다
    ctx.close()


# ---- 서버 보드(프로젝트에 담은 결과): 대상·개정·이전 결과·미리보기
def test_project_board_view_reports_target_revision_previous_result_and_preview(tmp_path):
    from cont.fab.board import Board
    from cont.fab.board_view import page, view

    recs = {
        "str-001-aaaaaaaaaaaa": {"id": "str-001-aaaaaaaaaaaa", "kind": "structure", "root": "str-001-aaaaaaaaaaaa", "version": 1, "status": "ok", "structure_kind": "plate", "stale": True},
        "img-002-bbbbbbbbbbbb": {"id": "img-002-bbbbbbbbbbbb", "kind": "image", "root": "img-002-bbbbbbbbbbbb", "version": 1, "status": "ok"},
        "str-003-cccccccccccc": {"id": "str-003-cccccccccccc", "kind": "structure", "root": "str-003-cccccccccccc", "version": 1, "status": "ok", "structure_kind": "beam"},
    }

    class Sess:
        def result(self, i):
            return recs.get(i)

        def versions(self, i):
            r = recs.get(i)
            if i == "str-001-aaaaaaaaaaaa":
                return [r, {"id": "str-004-dddddddddddd", "version": 2}]
            return [r] if r else None

    b = Board(tmp_path, "prj-1")
    rev = 0
    for ref in recs:
        rev = b.add("result", ref, 1, ref, rev)["revision"]
    v = {i["ref_id"]: i for i in view(b, Sess())["items"]}
    plate, img, beam = v["str-001-aaaaaaaaaaaa"], v["img-002-bbbbbbbbbbbb"], v["str-003-cccccccccccc"]
    assert plate["newer"]["version"] == 2 and plate["current_version"] == 1 and plate["target"] == "str-001-aaaaaaaaaaaa" and plate["stale"] is True
    assert plate["preview"].startswith("/api/structure/") and img["preview"].startswith("/api/image/") and beam["preview"] == ""       # 3D는 그림 미리보기가 없다고 밝힌다
    html = page()
    assert "이전 결과 · 새 version" in html and "대상 " in html and "그림 미리보기 없음" in html
    assert b.snapshot()["items"][0]["pinned_version"] == 1                                   # 보여 주기만 하고 보드는 바꾸지 않는다


def test_server_made_condition_is_labelled_as_specified_condition_and_server_calculated(browser):
    """서버로 띄운 화면에서 조건을 바꿔 다시 만든 결과는 '기본 조건'이 아니라 '지정 조건', 생성 방법은 '서버에서 방금 계산'이다(브라우저)."""
    from cont.fab.store import make_server
    srv = make_server(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        pg = ctx.new_page()
        pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/#cat")
        pg.wait_for_selector('body[data-ready="1"]')
        pg.click('.item[data-k="fastening_hidden"] [data-open]')
        pg.wait_for_selector("#detail[open]")
        pg.select_option("#mk-size", "M12")
        pg.fill("#mk-torque", "60")
        pg.click("#mk button[type=submit]")
        pg.wait_for_function("document.querySelector('#d-prov').innerText.includes('방금 계산')", timeout=60000)
        prov = pg.inner_text("#d-prov")
        assert "예제 볼트 조인트 M12" in prov and "조임 토크 60" in prov and "계산 서버 연결됨" in prov
        assert pg.inner_text("#d-st") == "지정 조건 계산 결과 · 검증 전"
        pg.click("#d-add")
        pg.click("#d-close")
        pg.click("#bopen")
        pg.click("#b-save")
        d = json.loads(pg.evaluate("localStorage.getItem('cont-fab-mine')"))
        assert d["source_mode"] == "server" and d["items"][0]["provenance"]["target"] == "예제 볼트 조인트 M12"
        ctx.close()
    finally:
        srv.shutdown()
        srv.server_close()

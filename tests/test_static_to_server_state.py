"""정적 화면에서 실제 서버로 연결될 때의 상태 전환(담당 T2, 2026-12-02 대표 지시 5항).

검토 배포 화면(physics-work.html)이 `static`(서버 미연결) → `server_reachable`(/api/info 성공, 세션 없음) → `session_bound`(세션을 열었거나 새로 시작)로
명시적으로 바뀌는지, 세션 연결 전에는 수정·저장·계산이 서버로 가지 않는지, 정적 화면에서 고른 선택이 서버 세션에 잘못 적용되지 않는지,
작성 중인 문장이 보존되는지, 내장 결과가 서버 결과로 승격·저장되지 않는지를 본다.

서버는 실제 make_server다(테스트 모드: AI 모델 미호출). 브라우저는 소프트웨어 렌더러이며 실제 GPU·실제 AI 모델·공개 배포 확인이 아니다.
브라우저가 없으면 건너뛰지만 서버 쪽 시험(세션 목록)은 항상 돈다."""
from __future__ import annotations

import json
import re
import threading
import urllib.request
from contextlib import contextmanager

import pytest
from phys_panel import show

from cont.view.phys3d import page as page_mod
from cont.view.phys3d import session
from cont.view.phys3d import static_export as se
from cont.view.phys3d.server import make_server
from test_review_site import FAKE_API, SHA, browser, sync_api, static_server, tool  # noqa: F401  (fixture 재사용)

BEAM_STATE = {"kind": "beam", "params": {"beam": {"load_n": 1000, "length": 400, "width": 20, "depth": 30, "load_at": 200, "e_mpa": 200000}}}


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    monkeypatch.delenv("CONT_API_BASE", raising=False)
    srv = make_server(0, "static-to-server-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.fixture()
def site(tool, tmp_path_factory):
    out = tmp_path_factory.mktemp("site_state")
    tool.main(["--sha", SHA, "--out", str(out), "--api-base", FAKE_API])
    return out


def _get(url: str):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


# ---------- 서버: 세션 목록(읽기 전용 최소 조회) ----------
def test_sessions_endpoint_lists_minimal_fields_and_keeps_session_contract(api):
    code, body = _get(api + "/api/sessions")
    assert code == 200 and body["sessions"] == []
    a = session.save(dict(BEAM_STATE, messages=[{"cls": "u", "text": "비밀 아닌 대화"}]))
    b = session.save({"kind": "heat", "params": {"heat": {"material": "steel"}}})
    code, body = _get(api + "/api/sessions")
    ids = [s["id"] for s in body["sessions"]]
    assert code == 200 and set(ids) == {a["id"], b["id"]}
    assert set(body["sessions"][0]) == {"id", "kind", "revision", "saved_at", "messages"}      # 대화 내용·결과·형상 이력은 싣지 않는다
    assert "비밀 아닌 대화" not in json.dumps(body, ensure_ascii=False)
    code, one = _get(api + "/api/session?id=" + a["id"])                                       # 기존 단건 응답 계약은 그대로
    assert code == 200 and one["id"] == a["id"] and one["revision"] == 1 and "state" in one


def test_list_sessions_skips_corrupt_and_foreign_files(api, tmp_path):
    ok = session.save(dict(BEAM_STATE))
    d = session.data_dir()
    (d / "deadbeefdeadbeef.json").write_text("{not json", encoding="utf-8")
    (d / "cafebabecafebabe.json").write_text(json.dumps({"schema": "other/1", "state": {"kind": "beam"}}), encoding="utf-8")
    (d / "notes.json").write_text("{}", encoding="utf-8")
    assert [s["id"] for s in session.list_sessions()] == [ok["id"]]
    assert len(session.list_sessions(limit=1)) == 1 and not list(d.glob("*.tmp"))


def test_server_mode_page_has_no_static_state_machine():
    h = page_mod.page("", "x" * 12)
    for marker in ("server_reachable", "session_bound", "sessbar", "resbadge", "__static"):
        assert marker not in h
    assert page_mod.page("", "x" * 12) == h                                    # 같은 입력이면 같은 문자열(서버 모드 기본값은 결정적)


def test_static_state_texts_and_bar_texts_are_defined_for_every_state():
    assert se.STATES == ("static", "server_reachable", "session_bound")
    assert set(se.STATE_TEXT) == set(se.BAR_TEXT) == set(se.STATES)
    assert "기본 조건 계산 결과 · 서버 미연결" in se.BAR_TEXT["static"] and se.LABEL in se.BAR_TEXT["static"]
    assert all("서버 결과 아님" in se.BAR_TEXT[k] or "서버 결과로 바뀐 것이 아니며" in se.BAR_TEXT[k] or "서버 결과·실측 아님" in se.BAR_TEXT[k] for k in se.STATES)
    for bad in ("가짜", "fake", "dummy"):
        assert bad not in json.dumps([se.STATE_TEXT, se.BAR_TEXT, se.NEED_SESSION], ensure_ascii=False).lower()


# ---------- 브라우저 ----------
@contextmanager
def _env(browser, static_server, site, api, up=True, query=""):
    """검토 화면(API 기준 주소 FAKE_API)을 열고, FAKE_API로 가는 요청을 실제 make_server(api)로 전달한다. state['up']으로 서버 유무를 바꾼다."""
    state = {"up": up}
    log: list[tuple[str, str]] = []
    pg = browser.new_page(viewport={"width": 1440, "height": 900})
    pg.errs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))

    def handler(route):
        r = route.request
        if not state["up"]:
            return route.abort()
        path = r.url[len(FAKE_API):]
        cors = {"access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*"}
        if r.method == "OPTIONS":
            return route.fulfill(status=204, headers=cors)
        log.append((r.method, path))
        resp = pg.context.request.fetch(api + path, method=r.method, data=r.post_data, headers={"content-type": "application/json"} if r.post_data else None)
        route.fulfill(status=resp.status, headers={**cors, "content-type": resp.headers.get("content-type", "application/json")}, body=resp.body())

    pg.context.route(FAKE_API + "/**", handler)
    pg.goto(static_server(site) + "/physics.html" + query)
    pg.wait_for_function("window.__phys && window.__phys.S && " + ("window.__static" if query else "window.__phys.S.data"), timeout=30000)   # ?session= 은 저장된 결과가 없으면 S.data가 없을 수 있다
    try:
        yield pg, state, log
    finally:
        pg.close()


def _send_gated(pg) -> bool:
    """보내기 버튼·Enter·선택 팝업은 잠긴 상태에서 한 규칙: 안내만 하고 문장은 지우지 않으며 서버로 가는 요청이 없다."""
    n0 = pg.evaluate("window.__reqlog.length")
    prev = pg.input_value("#chatin")          # 점검이 사용자가 쓰던 문장을 지우지 않도록 원래 값을 되돌린다
    show(pg, "chat")
    pg.fill("#chatin", "잠긴 상태에서 보낼 문장")
    pg.click("#chatsend")
    ok = "보내지 않았습니다" in pg.inner_text("#stnotice") and pg.input_value("#chatin") == "잠긴 상태에서 보낼 문장"
    show(pg, "chat")
    pg.press("#chatin", "Enter")
    ok = ok and pg.input_value("#chatin") == "잠긴 상태에서 보낼 문장" and pg.evaluate("window.__reqlog.length") == n0
    show(pg, "chat")
    pg.fill("#chatin", prev)
    return ok and pg.is_enabled("#chatsend")


def _locked(pg) -> bool:
    return pg.evaluate("[...document.querySelectorAll('#condBox input,#condBox select')].every(e=>e.disabled)") and _send_gated(pg)


def _unlocked(pg) -> bool:
    return pg.evaluate("[...document.querySelectorAll('#condBox input,#condBox select')].every(e=>!e.disabled)") and pg.is_enabled("#chatsend")


def _compute_or_post(log):
    return [x for x in log if x[0] == "POST" or x[1].startswith("/api/beam") or x[1].startswith("/api/heat") or x[1].startswith("/api/chat")]


@pytest.mark.browser          # 서버 쪽 시험과 달리 실제 브라우저가 필요하다(함수 단위 분류)
def test_state_transitions_are_explicit_and_reachable_alone_does_not_enable_editing(browser, static_server, site, api):
    sid = session.save(dict(BEAM_STATE))["id"]
    with _env(browser, static_server, site, api, up=False) as (pg, state, log):
        # 1) static
        pg.wait_for_selector("#connreq:not([hidden])", timeout=15000)
        assert pg.evaluate("window.__static.state") == "static" and "서버 미연결" in pg.text_content("#cstate") and _locked(pg)
        assert pg.evaluate("document.body.dataset.connstate") == "static"
        bar = pg.inner_text("#presbar")
        assert "기본 조건 계산 결과" in bar and "서버 결과·실측 아님" in bar and se.LABEL in bar and pg.evaluate("!!window.__phys.S.data.preserved")
        # 2) server_reachable: 서버가 살아났다(다시 확인). 세션은 아직 없다
        show(pg, "chat")
        pg.fill("#chatin", "서버가 켜져도 지켜질 문장")
        state["up"] = True
        pg.click("#recheck")
        pg.wait_for_function("window.__static.state==='server_reachable'", timeout=15000)
        assert "세션 미선택" in pg.text_content("#cstate") and pg.is_visible("#sessbar") and pg.is_hidden("#connreq")
        assert _locked(pg), "reachable만으로 수정·계산을 켜면 안 된다"
        pg.wait_for_selector("#sesslist button.sessitem", timeout=15000)
        assert pg.locator("#sesslist button.sessitem").first.get_attribute("data-sid") == sid
        assert "연결 안 됨" not in pg.text_content("#ri_shalab") and len(pg.text_content("#ri_sha")) == 12                # 서버 SHA는 보이되
        pg.wait_for_function("document.getElementById('presbar_t').textContent.includes('서버 결과 아님(저장되지 않음)')", timeout=5000)
        assert pg.is_hidden("#resbadge")                    # 보이는 결과는 여전히 내장 결과
        # 수정·계산·저장을 억지로 시도해도 서버 계산·저장 요청이 가지 않는다
        pg.evaluate("window.__phys.commitConditions({load_n:1500},'panel')")
        pg.wait_for_function("window.__phys.RUN.state==='failed'", timeout=10000)
        assert "세션 선택 필요" in pg.evaluate("window.__phys.RUN.err")
        pg.evaluate("window.__phys.saveSession()")
        show(pg, "chat")
        pg.click("#sugg button >> nth=0")
        assert "세션 선택 필요" in pg.inner_text("#stnotice")
        show(pg, "chat")
        pg.fill("#chatin", "서버가 켜져도 지켜질 문장")
        show(pg, "chat")
        pg.press("#chatin", "Enter")
        assert _compute_or_post(log) == [], _compute_or_post(log)
        assert pg.evaluate("!!window.__phys.S.data.preserved") and pg.input_value("#chatin") == "서버가 켜져도 지켜질 문장"
        assert _locked(pg)
        # 3) session_bound: 목록에서 세션을 연다
        pg.click("#sesslist button.sessitem")
        pg.wait_for_function("window.__static.state==='session_bound'", timeout=20000)
        pg.wait_for_function("window.__phys.CH.sid && !window.__execId", timeout=20000)
        assert _unlocked(pg) and pg.is_hidden("#sessbar") and "세션 연결됨" in pg.text_content("#cstate") and sid[:8] in pg.text_content("#cstate")
        assert pg.evaluate("window.__static.history") == ["static", "server_reachable", "session_bound"]
        assert pg.input_value("#chatin") == "서버가 켜져도 지켜질 문장"                                                  # 작성 중 문장 보존
        assert ("GET", f"/api/session?id={sid}") in log
        assert not pg.errs


@pytest.mark.browser          # 서버 쪽 시험과 달리 실제 브라우저가 필요하다(함수 단위 분류)
def test_new_session_binds_keeps_valid_selection_and_builtin_result_is_never_promoted(browser, static_server, site, api):
    with _env(browser, static_server, site, api) as (pg, state, log):
        pg.wait_for_function("window.__static.state==='server_reachable'", timeout=15000)
        pg.wait_for_selector("#sessbar:not([hidden])", timeout=15000)
        assert _locked(pg)
        # 정적 화면에서 보의 한 부품을 골랐다(같은 기본 대상)
        pg.evaluate("window.__phys.onPick({part:1,p:[0,0,0]})")
        assert pg.evaluate("window.__phys.S.sel") == 1
        pg.click("#sessnew")
        pg.wait_for_function("window.__static.state==='session_bound'", timeout=10000)
        assert _unlocked(pg) and pg.evaluate("window.__static.session") is None and pg.evaluate("window.__static.sessionNew") is True
        pg.wait_for_timeout(300)
        assert pg.evaluate("window.__phys.S.sel") == 1, "같은 대상·같은 형상의 선택은 이어 간다"
        # 내장 결과는 서버 결과로 승격되지 않는다: 문구가 '내장 결과(서버 결과 아님, 저장되지 않음)'
        assert "서버 결과 아님(계산하면 서버 결과로 바뀜)" in pg.inner_text("#presbar") and pg.is_hidden("#resbadge")
        assert pg.evaluate("!!window.__phys.S.data.preserved") and pg.evaluate("!!window.__phys.S.data.result_ref") is False
        # 이 상태에서 세션을 저장해도 내장 결과가 서버 결과 참조로 저장되지 않는다
        pg.evaluate("window.__phys.saveSession()")
        pg.wait_for_function("window.__phys.SV.state==='saved'", timeout=15000)
        sid = pg.evaluate("window.__phys.CH.sid")
        _, saved = _get(api + "/api/session?id=" + sid)
        assert "current" not in (saved["state"].get("result_refs") or {}), saved["state"].get("result_refs")
        # 사용자가 서버에서 계산하면 서버 결과로 교체되고 문구가 바뀐다
        pg.evaluate("window.__phys.commitConditions({load_n:1500},'panel')")
        pg.wait_for_function("window.__phys.S.data && !window.__phys.S.data.preserved && window.__phys.S.data.result_ref", timeout=30000)
        pg.wait_for_function("document.getElementById('presbar').hidden && !document.getElementById('resbadge').hidden", timeout=5000)
        assert "서버 결과 · 결과 ID" in pg.inner_text("#resbadge") and "서버가 계산함" in pg.inner_text("#resbadge")
        assert any(m == "GET" and p.startswith("/api/beam") for m, p in log)
        assert not pg.errs


@pytest.mark.browser          # 서버 쪽 시험과 달리 실제 브라우저가 필요하다(함수 단위 분류)
def test_stale_static_selection_is_cleared_when_session_geometry_differs_and_draft_is_kept(browser, static_server, site, api):
    sid = session.save(dict(BEAM_STATE))["id"]
    with _env(browser, static_server, site, api) as (pg, state, log):
        pg.wait_for_function("window.__static.state==='server_reachable'", timeout=15000)
        # 정적 화면에서 열 판의 변을 골랐다(다른 대상)
        pg.click('#cases button[data-kind="heat"]')
        pg.wait_for_function("window.__phys.S.kind==='heat' && window.__phys.S.data && window.__phys.S.data.kind==='heat'", timeout=20000)
        pg.evaluate("window.__phys.onPick({part:2,p:[0,0,0]})")
        assert pg.evaluate("window.__phys.S.sel") == 2
        show(pg, "chat")
        pg.fill("#chatin", "구멍 지름을 12mm로 바꿔줘")
        pg.click("#sesslist button.sessitem >> nth=0") if pg.locator("#sesslist button.sessitem").count() else pg.wait_for_selector("#sesslist button.sessitem")
        pg.wait_for_function("window.__static.state==='session_bound'", timeout=20000)
        pg.wait_for_function("window.__static.selNotice", timeout=20000)
        assert pg.evaluate("window.__phys.S.kind") == "beam" and pg.evaluate("window.__phys.S.sel") == -1
        assert "선택을 해제했습니다" in pg.inner_text("#stnotice") and "작성 중인 문장은 그대로" in pg.inner_text("#stnotice")
        assert pg.input_value("#chatin") == "구멍 지름을 12mm로 바꿔줘"
        assert pg.evaluate("window.__phys.selRef()") is None
        assert not pg.errs


@pytest.mark.browser          # 서버 쪽 시험과 달리 실제 브라우저가 필요하다(함수 단위 분류)
def test_url_session_binds_directly_and_unknown_session_stays_reachable_and_locked(browser, static_server, site, api):
    sid = session.save(dict(BEAM_STATE))["id"]
    with _env(browser, static_server, site, api, query="?session=" + sid) as (pg, state, log):
        pg.wait_for_function("window.__static.state==='session_bound'", timeout=20000)
        assert pg.evaluate("window.__static.session") == sid and _unlocked(pg) and pg.is_hidden("#sessbar")
        assert pg.evaluate("window.__static.history") == ["static", "server_reachable", "session_bound"] or pg.evaluate("window.__static.history") == ["server_reachable", "session_bound"]
    with _env(browser, static_server, site, api, query="?session=0123456789abcdef") as (pg, state, log):
        pg.wait_for_function("window.__static.state==='server_reachable'", timeout=15000)
        pg.wait_for_selector("#sessbar:not([hidden])", timeout=15000)
        pg.wait_for_timeout(800)
        assert pg.evaluate("window.__static.state") == "server_reachable" and _locked(pg)
        pg.fill("#sessid_in", "NOT_VALID")
        pg.click("#sessopen")
        assert "형식이 올바르지 않습니다" in pg.inner_text("#sessmsg")
        pg.fill("#sessid_in", "fedcba9876543210")
        pg.click("#sessopen")
        pg.wait_for_function("document.getElementById('sessmsg').textContent.includes('열지 못했습니다')", timeout=15000)
        assert pg.evaluate("window.__static.state") == "server_reachable" and _locked(pg)
        assert _compute_or_post(log) == []

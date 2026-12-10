"""복원·충돌·변경 내역 보완 시험(담당 J): 누락 결과 안내(현재 결과와 이전·비교 결과 구분), 낡은 창의 409 동기화(자동 재전송 없음·입력 보존·재조회 실패 표시),
구멍 수정 응답의 changes(서버가 확정한 전후 값·대상 ID·적용 범위), 복원 뒤 마지막 확정 실행의 범위.
화면 시험은 소프트웨어 렌더러(SwiftShader) 테스트 모드 자동 측정이며 실제 GPU·실제 AI 모델 확인이 아니다.
환경 부재(브라우저·WebGL 없음)만 skip하고 제품의 장면 준비 실패는 실패로 둔다(test_phys3d_part_ui._open)."""
from __future__ import annotations

import json
import pathlib
import threading
import urllib.error
import urllib.request

import pytest

from cont.view.phys3d import chat, data as dd, fem_store, session
from cont.view.phys3d.server import make_server
from test_phys3d_close_ui import _compute_requests, _page, _recalc, _restored, _saved, _server_exec, _server_json, browser  # noqa: F401  (fixture 재사용)
from test_phys3d_part_ui import _dlg_say, _open, _pick_hole, _plate_with_hole, _say, _shot, sync_api

EV = pathlib.Path("/tmp/ev-restore-ui")
PLATE = {"lx": 100, "ly": 60, "thickness": 10}
STATE = {"kind": "heat", "params": PLATE, "holes": [{"d": 10, "x": 50, "y": 30}], "selection": {"type": "hole", "index": 1, "label": "구멍 1 벽"}}


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    srv = make_server(0, "restore-ui-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


# ------------------------------------------------------------------ C. 변경 내역(서버 계약)


def test_hole_edit_changes_are_server_confirmed_before_after_with_target_and_scope():
    r = chat.handle("지름을 14mm로", STATE)
    assert r["ok"] and r["holes"][0]["d"] == 14.0
    ch = r["changes"]
    assert len(ch) == 1, ch                                                            # 수정 전에는 구멍 수정의 changes가 비어 있었다
    c = ch[0]
    assert (c["target_id"], c["param"], c["old"], c["new"], c["unit"], c["scope"]) == ("hole.1.wall", "hole.1.d", 10.0, 14.0, "mm", "part")
    assert r["scope_info"]["applies_to"] == "구멍 1 벽" and "변경 내역" in r["reply"] and "10" in r["reply"] and "14" in r["reply"]
    assert r["payload"] is None                                                        # 구멍 형상 변경이 새 계산 결과인 것처럼 payload를 만들지 않는다
    rec = r["change_record"]
    assert rec["applies_to"] == "구멍 1 벽" and rec["target_ids"] == ["hole.1.wall"] and rec["scope"] == "part"


def test_whole_plate_change_keeps_hole_and_reports_plate_scope():
    r = chat.handle("구멍은 그대로 두고 판 전체 길이를 120mm로 바꿔줘", STATE)
    assert r["ok"] and r["params"]["lx"] == 120.0 and r["holes"][0]["d"] == 10.0
    assert [(c["target_id"], c["param"], c["old"], c["new"], c["scope"]) for c in r["changes"]] == [("plate", "lx", 100.0, 120.0, "whole")]
    assert r["change_record"]["applies_to"] == "판 전체" and r["scope_info"]["kept"]


def test_rejected_request_has_no_changes_and_is_not_reported_as_applied(base):
    body = json.dumps({"text": "지름을 14mm로", "state": STATE, "req": {"session": "j1", "client": "c1", "seq": 1, "target": "hole.2.wall", "init": True}}).encode()
    rq = urllib.request.Request(base + "/api/chat", data=body, headers={"Content-Type": "application/json"}, method="POST")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(rq, timeout=30)
    j = json.loads(e.value.read())
    assert e.value.code == 409 and j["changes"] == [] and not j["ok"] and "변경 내역" not in j.get("reply", "")


# ------------------------------------------------------------------ A. 누락 결과 안내(서버)


def _beam_session(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "d"))
    a = session.record_result("beam", {"load_n": 3500}, dd.beam_payload({"load_n": 3500}))
    b = session.record_result("beam", {"load_n": 8000}, dd.beam_payload({"load_n": 8000}))
    s = session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": {"current": b, "prev": a}})
    return s["id"], a, b, pathlib.Path(tmp_path / "d") / "results"


def test_missing_prev_result_notice_names_prev_and_keeps_current(tmp_path, monkeypatch):
    sid, a, b, rd = _beam_session(tmp_path, monkeypatch)
    (rd / f"{a['run_id']}.json").unlink()
    rc = session.load(sid)["state"]["restore_check"]
    rs = rc["results"]
    assert rs["status"] == "ok_compare_missing" and rc["notice"] and rc["notice"] == rs["notice"]          # 수정 전: 안내 문구가 비어 있었다
    assert [(i["role"], i["status"]) for i in rs["unavailable"]] == [("prev", "missing")]
    assert "이전 결과(비교용)" in rc["notice"] and "현재 결과는 그대로 표시" in rc["notice"] and "자동으로 만들지 않았" in rc["notice"] and "계산도 하지 않았" in rc["notice"]
    assert "현재 결과 보기" in rc["notice"] and "비교 없이 계속 작업" in rc["notice"]
    assert rs["messages"][0].startswith("비교용 결과(prev)를 불러오지 못했습니다")                               # 기존 첫 안내는 그대로(기존 시험과 같은 문구)


def test_missing_current_result_is_distinguished_and_does_not_offer_current_view(tmp_path, monkeypatch):
    sid, a, b, rd = _beam_session(tmp_path, monkeypatch)
    (rd / f"{b['run_id']}.json").unlink()
    rc = session.load(sid)["state"]["restore_check"]
    rs = rc["results"]
    assert rs["state"] == "result_unavailable"
    by = {i["role"]: i for i in rs["unavailable"]}
    assert by["current"]["status"] == "missing" and by["prev"]["status"] == "not_shown"                      # 이전 결과 파일은 남아 있지만 현재 결과가 없어 표시하지 않음
    assert "현재 결과를 읽지 못해" in by["prev"]["reason"] and "현재 결과는 그대로 표시" not in rc["notice"] and "입력 조건은 복원했습니다" in rc["notice"]
    assert "현재 결과 보기" not in rc["notice"] and "재계산(새 결과로 저장)" in rc["notice"]
    assert rs["messages"][0].startswith("입력은 복원했지만 저장 결과가 없습니다")


def test_both_missing_and_healthy_and_hash_mismatch(tmp_path, monkeypatch):
    sid, a, b, rd = _beam_session(tmp_path, monkeypatch)
    ok = session.load(sid)["state"]["restore_check"]
    assert ok["notice"] == "" and ok["results"]["unavailable"] == []                                           # 정상 복원은 안내를 만들지 않는다
    (rd / f"{a['run_id']}.json").write_text("{}", encoding="utf-8")
    bad = session.load(sid)["state"]["restore_check"]
    assert bad["results"]["status"] == "ok_compare_missing" and "해시가 저장된 값과 다릅니다" in bad["notice"]
    (rd / f"{b['run_id']}.json").unlink()
    both = session.load(sid)["state"]["restore_check"]
    assert {i["role"] for i in both["results"]["unavailable"]} == {"current", "prev"} and "현재 결과 보기" not in both["notice"]


def test_load_never_computes_or_regenerates_missing_results(tmp_path, monkeypatch):
    sid, a, b, rd = _beam_session(tmp_path, monkeypatch)
    (rd / f"{a['run_id']}.json").unlink()
    (rd / f"{b['run_id']}.json").unlink()
    monkeypatch.setattr(dd, "beam_payload", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("복원 중 계산 호출")))
    session.load(sid)
    assert not (rd / f"{a['run_id']}.json").exists() and not (rd / f"{b['run_id']}.json").exists()          # 누락 결과를 만들어 채우지 않는다


# ------------------------------------------------------------------ A. 누락 결과 안내(화면, 파일을 실제로 지운 복원본)


def test_screen_shows_missing_prev_and_current_notices_with_zero_compute(browser, base):
    EV.mkdir(parents=True, exist_ok=True)
    a = _page(browser, base + "/?example=beam")
    _recalc(a, {"load_n": 3500})
    _recalc(a, {"load_n": 8000})
    sid = _saved(a)
    refs = _server_json(a, sid)["state"]["result_refs"]
    (fem_store.results_dir() / f"{refs['prev']['run_id']}.json").unlink()                                      # 이전 결과 파일을 실제로 지운다
    b = _page(browser, f"{base}/?session={sid}")
    _restored(b)
    assert "사용할 수 없는 결과: 이전 결과(비교용)" in b.text_content("#ri_restore")
    msgs = b.inner_text("#msgs")
    assert "사용할 수 없는 결과" in msgs and "현재 결과는 그대로 표시합니다" in msgs and "계속 가능한 작업" in msgs
    assert b.evaluate("window.__phys.S.fromSaved") is True and b.evaluate("!window.__phys.S.prev")           # 현재 결과만 표시, 이전 결과는 위장하지 않음
    assert _compute_requests(b) == [] and _server_exec(b, base, b.evaluate("window.__phys.S.restoreExec"))["count"] == 0
    b.screenshot(path=str(EV / "missing_prev.png"))
    # 현재 결과 파일을 지운 복원본: 현재 결과 누락을 이전 결과 누락과 구분해서 알린다
    (fem_store.results_dir() / f"{refs['current']['run_id']}.json").unlink()
    c = _page(browser, f"{base}/?session={sid}", wait_ready=False)
    c.wait_for_selector("#recalcnow", timeout=30000)
    assert "사용할 수 없는 결과: 현재 결과" in c.text_content("#ri_restore")
    cm = c.inner_text("#msgs")
    assert "입력 조건은 복원했습니다" in cm and "현재 결과는 그대로 표시합니다" not in cm and _compute_requests(c) == []
    c.screenshot(path=str(EV / "missing_current.png"))
    assert a.errs == [] and b.errs == [] and c.errs == []


# ------------------------------------------------------------------ B. 낡은 창의 409


@pytest.fixture()
def two_windows(base):
    with sync_api.sync_playwright() as p:
        b, a = _open(p, base)
        _plate_with_hole(a)
        _pick_hole(a, 1)
        a.evaluate("window.__phys.saveSession()")
        a.wait_for_function("window.__phys.SV.state==='saved'", timeout=20000)
        sid = a.evaluate("window.__phys.CH.sid")
        w = b.new_page(viewport={"width": 1440, "height": 960})
        w.errs = []
        w.on("pageerror", lambda e: w.errs.append(str(e)))
        w.goto(base + f"/?session={sid}")
        w.wait_for_function("window.__phys && window.__phys.S.sel===21 && window.__phys.CH.holes.length===1", timeout=30000)
        _dlg_say(w, "지름을 14mm로")                                    # 다른 창(최신)이 먼저 확정한 변경
        w.wait_for_function("window.__phys.CH.holes[0].d===14", timeout=30000)
        w.evaluate("window.__phys.saveSession()")
        w.wait_for_function("window.__phys.SV.state==='saved'", timeout=20000)
        yield a, w, sid, base
        b.close()


def _chat_posts(pg):
    pg.evaluate("window.__posts=0")
    pg.on("request", lambda r: pg.evaluate("window.__posts=(window.__posts||0)+1") if r.url.endswith("/api/chat") and r.method == "POST" else None)


def _server_holes(base, sid):
    with urllib.request.urlopen(f"{base}/api/session?id={sid}", timeout=30) as r:
        return [h["d"] for h in json.loads(r.read())["state"]["holes"]]


def test_stale_window_409_syncs_latest_keeps_text_and_does_not_resend(two_windows):
    a, w, sid, base = two_windows
    EV.mkdir(parents=True, exist_ok=True)
    assert a.evaluate("window.__phys.CH.holes[0].d") == 10                                                    # 이 창은 아직 낡은 값
    seen: list[str] = []
    a.on("request", lambda r: seen.append(r.url) if r.url.endswith("/api/chat") and r.method == "POST" else None)
    _dlg_say(a, "지름을 16mm로")                                                                              # 낡은 기준 → 409
    a.wait_for_function("document.getElementById('msgs').innerText.includes('[미적용]')", timeout=30000)
    a.wait_for_function("window.__phys.CH.holes[0].d===14", timeout=30000)                                      # 서버 최신 값으로 화면 동기화
    assert len(seen) == 1                                                                                      # 거절된 명령을 자동 재전송하지 않는다
    assert _server_holes(base, sid) == [14]                                                                    # 다른 창이 확정한 변경을 덮어쓰지 않음
    assert a.input_value("#chatin") == "지름을 16mm로"                                                          # 입력 문장 보존
    assert "적용 안 됨" in a.inner_text("#pds") and not a.evaluate("window.__phys.CH.stale")
    assert "다시 보내 주세요" in a.inner_text("#msgs") and "자동으로 다시 보내지 않습니다" in a.inner_text("#msgs")
    _shot(a, "conflict_synced")
    a.click("#chatsend")                                                                                       # 사용자가 확인한 뒤 직접 다시 보내면 최신 기준으로 적용된다
    a.wait_for_function("window.__phys.CH.holes[0].d===16", timeout=30000)
    assert _server_holes(base, sid) in ([16], [14]) and not w.errs and not a.errs


def test_refetch_failure_is_not_shown_as_latest_and_retry_works(two_windows):
    a, w, sid, base = two_windows
    a.route("**/api/session?id=*", lambda route: route.abort())                                                # 최신 상태 재조회 실패
    seen: list[str] = []
    a.on("request", lambda r: seen.append(r.url) if r.url.endswith("/api/chat") and r.method == "POST" else None)
    _dlg_say(a, "지름을 16mm로")
    a.wait_for_selector("#conf_retry", timeout=30000)
    assert a.evaluate("window.__phys.CH.holes[0].d") == 10                                                      # 최신인 척 값을 바꾸지 않았다
    assert a.evaluate("window.__phys.CH.stale") is True and "충돌" in a.inner_text("#sessid") + a.inner_text("#msgs")
    assert "최신이 아닐 수 있습니다" in a.inner_text("#msgs") and a.input_value("#chatin") == "지름을 16mm로" and len(seen) == 1
    assert _server_holes(base, sid) == [14]
    _shot(a, "conflict_refetch_failed")
    a.unroute("**/api/session?id=*")
    a.click("#conf_retry")                                                                                     # 재시도 수단
    a.wait_for_function("window.__phys.CH.holes[0].d===14 && window.__phys.CH.stale===false", timeout=30000)
    assert len(seen) == 1 and not w.errs and not a.errs


# ------------------------------------------------------------------ C. 복원 뒤 마지막 확정 실행의 범위


def test_restore_shows_last_confirmed_scope_or_no_record(base):
    with sync_api.sync_playwright() as p:
        b, a = _open(p, base)
        _plate_with_hole(a)
        _pick_hole(a, 1)
        _dlg_say(a, "지름을 14mm로")
        a.evaluate("window.__phys.saveSession()")
        a.wait_for_function("window.__phys.SV.state==='saved'", timeout=20000)
        sid = a.evaluate("window.__phys.CH.sid")
        r = b.new_page(viewport={"width": 1440, "height": 960})
        r.goto(base + f"/?session={sid}")
        r.wait_for_function("window.__phys && window.__phys.S.sel===21 && document.getElementById('pdlg')&&!document.getElementById('pdlg').hidden", timeout=30000)
        r.wait_for_function("!document.getElementById('pds').innerText.includes('답변 후 표시')", timeout=15000)   # 복원 완료(적용 범위 문구 갱신) 뒤에 읽는다: 선택·창 표시가 먼저 끝나는 경합 방지
        assert "답변 후 표시" not in r.inner_text("#pds") and "마지막으로 확정된 실행" in r.inner_text("#pds") and "구멍 1" in r.inner_text("#pds")
        _shot(r, "restore_scope_last")
        # 변경 기록이 없는 저장본(옛 저장본 등)은 추정하지 않고 '기록 없음'
        c = b.new_page(viewport={"width": 1440, "height": 960})
        st = _server_json(r, sid)["state"]
        for k in ("restore_check", "saved_result", "shape_record", "revision"):           # 서버가 만든 파생 값은 클라이언트가 보내지 않는다
            st.pop(k, None)
        st["history"] = []
        req = urllib.request.Request(base + "/api/session", data=json.dumps({"state": st}).encode(), headers={"Content-Type": "application/json"}, method="POST")
        try:
            nid = json.loads(urllib.request.urlopen(req, timeout=30).read())["id"]
        except urllib.error.HTTPError as e:
            pytest.fail(f"새 저장본을 만들지 못했다: {e.code} {e.read()[:200]}")
        c.goto(base + f"/?session={nid}")
        c.wait_for_function("window.__phys && window.__phys.S.sel===21 && document.getElementById('pdlg')&&!document.getElementById('pdlg').hidden", timeout=30000)
        c.wait_for_function("!document.getElementById('pds').innerText.includes('답변 후 표시')", timeout=15000)
        assert "기록 없음" in c.inner_text("#pds") and "구멍 1" in c.inner_text("#pdn")
        _shot(c, "restore_scope_none")
        b.close()

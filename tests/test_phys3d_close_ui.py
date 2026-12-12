"""복원이 계산을 부르지 않고(브라우저 요청 기록 + 서버 계산 실행 기록), 저장 결과가 없을 때 자동 계산하지 않으며, 재계산 버튼이 실제 계산을 한 번 실행하는지 확인한다.
보·열 모두 같은 저장 계약(결과 ID·산출물 해시)을 쓴다. Chrome/Playwright가 없거나 WebGL을 쓸 수 없으면 건너뛴다(건너뜀은 통과로 세지 않는다)."""
from __future__ import annotations

import json
import re
import threading

import pytest

from cont.view.phys3d import fem_store, session
from cont.view.phys3d.server import make_server

sync_api = pytest.importorskip("playwright.sync_api")
COMPUTE = re.compile(r"/api/(beam|heat)\b")


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    srv = make_server(0, "close-ui-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.fixture()
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        yield b
        b.close()


def _page(browser, url, wait_ready=True):
    pg = browser.new_page(viewport={"width": 1280, "height": 800})
    pg.errs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    pg.goto(url)
    if wait_ready:
        try:
            pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=25000)
        except Exception:
            pytest.skip("이 환경의 브라우저에서 3D 장면을 준비하지 못했다(WebGL 없음)")
    return pg


def _saved(pg):
    pg.evaluate("window.__phys.saveSession()")
    pg.wait_for_function("document.getElementById('sessid').dataset.state === 'saved'", timeout=15000)
    return pg.evaluate("window.__phys.CH.sid")


def _recalc(pg, patch):
    old = pg.evaluate("window.__phys.S.dataAt")
    pg.evaluate("p => window.__phys.commitConditions(p, 'test')", patch)
    pg.wait_for_function("old => window.__phys.S.dataAt !== old && window.__phys.RUN.state === 'done'", arg=old, timeout=30000)


def _restored(pg):
    pg.wait_for_function("window.__phys && window.__phys.ready === true && document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=30000)


def _compute_requests(pg):
    return [r for r in pg.evaluate("window.__reqlog") if COMPUTE.search(r["url"])]


def _server_exec(pg, base, exec_id):
    return pg.evaluate("(a) => fetch(a).then(r => r.json())", f"{base}/api/compute_log?exec_id={exec_id}")


def test_beam_restore_shows_saved_result_and_compare_with_zero_compute(browser, base):
    a = _page(browser, base + "/?example=beam")
    _recalc(a, {"load_n": 3500})
    _recalc(a, {"load_n": 8000})
    prev_max = a.evaluate("window.__phys.S.prev.results.deflection.max_mm")
    cur_max = a.evaluate("window.__phys.S.data.results.deflection.max_mm")
    sid = _saved(a)
    refs = _server_json(a, sid)["state"]["result_refs"]
    assert set(refs) == {"current", "prev"} and refs["current"]["result_id"] != sid
    b = _page(browser, f"{base}/?session={sid}")
    _restored(b)
    assert b.evaluate("window.__phys.S.data.results.deflection.max_mm") == cur_max and b.evaluate("window.__phys.S.prev.results.deflection.max_mm") == prev_max
    assert b.evaluate("window.__phys.S.fromSaved") is True and _compute_requests(b) == []                     # 브라우저 요청 기록: 계산 요청 0
    ex = b.evaluate("window.__phys.S.restoreExec")
    assert _server_exec(b, base, ex)["count"] == 0                                                               # 서버 계산 실행 기록: 0
    c = b.evaluate("window.__phys.contract().work")
    assert c["session"] == sid and c["result"]["result_id"] == refs["current"]["result_id"] and c["result"]["result_id"] != sid
    assert b.evaluate("window.__phys.S.dataAt") == refs["current"]["calculated_at"]                              # 원래 계산 시각 유지
    _saved(b)                                                                                                    # 복원한 결과를 다시 저장해도 같은 결과(산출물 해시·계산 시각 유지)
    again = _server_json(b, sid)["state"]["result_refs"]
    assert again["current"]["run_id"] == refs["current"]["run_id"] and again["current"]["sha256"] == refs["current"]["sha256"] and again["prev"]["run_id"] == refs["prev"]["run_id"]
    assert a.errs == [] and b.errs == []


def test_heat_restore_keeps_time_frame_and_compare_without_any_heat_solve(browser, base):
    a = _page(browser, base + "/?example=beam")
    a.evaluate("window.__phys.setKind('heat')")
    a.wait_for_function("window.__phys.S.kind === 'heat' && window.__phys.ready === true", timeout=30000)
    a.evaluate("window.__phys.S.B.material = 'aluminum'")
    a.evaluate("document.querySelector('#tabs button[data-tab=compare]').click()")
    a.wait_for_function("!!window.__phys.S.dataB", timeout=30000)
    a.evaluate("document.getElementById('seek').value = 3; document.getElementById('seek').dispatchEvent(new Event('input'))")
    frame = a.evaluate("window.__phys.S.frame")
    sid = _saved(a)
    orig = a.evaluate("JSON.stringify(window.__phys.S.data.results.temperature.frames)")
    b = _page(browser, f"{base}/?session={sid}")
    _restored(b)
    assert b.evaluate("window.__phys.S.kind") == "heat" and b.evaluate("window.__phys.S.fromSaved") is True
    assert b.evaluate("JSON.stringify(window.__phys.S.data.results.temperature.frames)") == orig and b.evaluate("!!window.__phys.S.dataB")
    assert b.evaluate("window.__phys.S.tab") == "compare" and b.evaluate("window.__phys.S.frame") == frame
    assert _compute_requests(b) == [] and _server_exec(b, base, b.evaluate("window.__phys.S.restoreExec"))["count"] == 0    # 열 해석 호출 0(A·B 모두)
    assert a.errs == [] and b.errs == []


def test_missing_current_result_restores_inputs_without_auto_compute_and_recalc_runs_once(browser, base):
    a = _page(browser, base + "/?example=beam")
    _recalc(a, {"load_n": 5000})
    sid = _saved(a)
    old = _server_json(a, sid)["state"]["result_refs"]["current"]
    (fem_store.results_dir() / f"{old['run_id']}.json").unlink()
    b = _page(browser, f"{base}/?session={sid}", wait_ready=False)
    b.wait_for_selector("#recalcnow", timeout=30000)
    assert "입력은 복원했지만 저장 결과가 없습니다" in b.inner_text("#msgs") and _compute_requests(b) == []                  # 자동 계산 0
    assert b.evaluate("window.__phys.S.noResult !== null") and b.evaluate("window.__phys.contract().work.result.state") == "none"
    b.evaluate("window.__phys.saveSession()")                                                                    # 이 상태에서 저장해도 포인터를 지우지 않는다
    b.wait_for_function("document.getElementById('sessid').dataset.state === 'saved'", timeout=15000)
    assert _server_json(b, sid)["state"]["result_refs"]["current"]["run_id"] == old["run_id"]
    b.click("#recalcnow")                                                                                         # 재계산 버튼: 접수 → 실행 → 새 결과
    b.wait_for_function("window.__phys.S.data && window.__phys.ready === true", timeout=30000)
    reqs = _compute_requests(b)
    assert len(reqs) == 1 and reqs[0]["exec"].startswith("recalc-")
    assert _server_exec(b, base, reqs[0]["exec"])["count"] == 1                                                  # 서버 기록도 한 번
    b.wait_for_function("document.getElementById('sessid').dataset.state === 'saved'", timeout=15000)
    new = _server_json(b, sid)["state"]["result_refs"]["current"]
    assert new["run_id"] != old["run_id"] and b.evaluate("window.__phys.S.noResult") is None
    assert a.errs == [] and b.errs == []


def _server_json(pg, sid):
    return pg.evaluate("(id) => fetch('/api/session?id=' + id).then(r => r.json())", sid)


def test_browser_cannot_save_result_values_or_another_conditions_result(browser, base):
    a = _page(browser, base + "/?example=beam")
    _recalc(a, {"load_n": 3500})
    r3500 = a.evaluate("window.__phys.S.data.result_ref")
    _recalc(a, {"load_n": 8000})
    r8000 = a.evaluate("window.__phys.S.data.result_ref")
    assert r3500["run_id"] != r8000["run_id"] and r8000["result_id"] != a.evaluate("window.__phys.CH.sid")
    post = "(b) => fetch('/api/session', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)}).then(async r => ({status: r.status, body: await r.json()}))"
    base_state = {"kind": "beam", "params": {"beam": {"load_n": 8000, "length": 400, "width": 20, "depth": 30, "load_at": 200, "e_mpa": 200000}}}
    forged = a.evaluate(post, {"state": dict(base_state, saved_result={"kind": "beam", "payload": a.evaluate("window.__phys.S.data")})})
    assert forged["status"] == 400 and "화면이 보내지 않습니다" in forged["body"]["error"]                    # 값을 실어 보내면 거절
    wrong = a.evaluate(post, {"state": dict(base_state, result_refs={"current": r3500})})
    assert wrong["status"] == 400 and "현재 조건의 결과가 아닙니다" in wrong["body"]["error"]               # 다른 조건의 결과 ID는 현재 결과가 아니다
    ok = a.evaluate(post, {"state": dict(base_state, result_refs={"current": r8000, "prev": r3500})})
    assert ok["status"] == 200 and ok["body"]["results"]["prev"]["run_id"] == r3500["run_id"]               # 이전 결과를 비교 대상으로 참조하는 것은 정상

"""재계산 직후 자동 저장이 비교 대상(B)·이전 결과 참조를 빠뜨리지 않는지(저장 손상 경로).
열 비교 화면에서 재계산하면 B 재계산이 끝난 뒤에 저장해야 하고, B 재계산이 실패하면 저장본이 이전 유효 B 참조를 유지하며 실패를 보여 준다.
보 재계산은 현재·이전 결과 참조를 모두 저장한다. 소프트웨어 렌더러(SwiftShader)에서의 자동 시험이다."""
from __future__ import annotations

from phys_panel import show
import threading

import pytest

from cont.view.phys3d.server import make_server
from test_phys3d_final_restore import _heat_scenario, _open, _restored, _save, _say  # noqa: F401  (같은 장면 준비 도구)

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    srv = make_server(0, "recalc-save-test")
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


SESS = "async sid=>{const j=await (await fetch('/api/session?id='+sid)).json();const r=j.state.result_refs||{};return {rev:j.revision,tab:(j.state.view||{}).tab,refs:Object.fromEntries(Object.entries(r).map(([k,v])=>[k,v.run_id]))}}"


def _recalc_and_wait_saved(pg, sid, rev0, wait_done=True):
    show(pg, "evid")
    pg.click("#recalcbtn")
    if wait_done:
        pg.wait_for_function("!window.__phys.S.fromSaved&&window.__phys.RUN.state==='done'", timeout=60000)
    for _ in range(100):
        s = pg.evaluate(SESS, sid)
        if s["rev"] > rev0:
            return s
        pg.wait_for_timeout(100)
    return pg.evaluate(SESS, sid)


def test_heat_compare_recalc_saves_current_and_compare_refs(browser, base):
    a = _open(browser, base + "/?example=beam")
    _heat_scenario(a, "compare", "mid")
    sid = _save(a)
    old = a.evaluate(SESS, sid)
    assert sorted(old["refs"]) == ["compare", "current"]
    b = _open(browser, f"{base}/?session={sid}")
    _restored(b)
    s = _recalc_and_wait_saved(b, sid, old["rev"])
    b.wait_for_function("!!(window.__phys.S.dataB&&window.__phys.S.dataB.result_ref)", timeout=30000)
    live = b.evaluate("({cur:window.__phys.S.data.result_ref.run_id,cmp:window.__phys.S.dataB.result_ref.run_id})")
    assert s["rev"] > old["rev"] and s["tab"] == "compare"
    assert sorted(s["refs"]) == ["compare", "current"], s                                           # 재계산 직후 저장본에 현재·비교 참조가 모두 있다
    assert s["refs"]["current"] == live["cur"] and s["refs"]["compare"] == live["cmp"]               # 화면의 새 결과와 같은 참조
    assert s["refs"]["current"] != old["refs"]["current"] and s["refs"]["compare"] != old["refs"]["compare"]   # 새 실행이다


def test_heat_compare_recalc_with_failed_b_keeps_previous_valid_b_ref_and_shows_failure(browser, base):
    a = _open(browser, base + "/?example=beam")
    _heat_scenario(a, "compare", "mid")
    sid = _save(a)
    old = a.evaluate(SESS, sid)
    b = _open(browser, f"{base}/?session={sid}")
    _restored(b)
    b.route("**/api/heat?*", lambda r: r.abort() if "material=aluminum" in r.request.url else r.continue_())     # B(알루미늄) 재계산만 실패시킨다
    s = _recalc_and_wait_saved(b, sid, old["rev"], wait_done=False)
    assert s["rev"] > old["rev"]
    assert s["refs"].get("compare") == old["refs"]["compare"], (s, old)                              # 이전 유효 B 참조를 유지
    assert s["refs"]["current"] != old["refs"]["current"]                                            # 현재 결과는 새 실행
    assert "비교 대상" in b.evaluate("document.body.innerText") and "실패" in b.evaluate("document.body.innerText")   # 실패를 화면에 표시


def test_beam_recalc_saves_current_and_previous_refs(browser, base):
    a = _open(browser, base + "/?example=beam")
    _say(a, "가운데에 2000N을 걸어줘")
    _say(a, "가운데에 3500N을 걸어줘")
    sid = _save(a)
    old = a.evaluate(SESS, sid)
    assert sorted(old["refs"]) == ["current", "prev"]
    b = _open(browser, f"{base}/?session={sid}")
    _restored(b)
    s = _recalc_and_wait_saved(b, sid, old["rev"])
    assert sorted(s["refs"]) == ["current", "prev"], s
    assert s["refs"]["current"] != old["refs"]["current"]

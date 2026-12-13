"""저장 신뢰성(화면): 저장 실패 보존·재시도, 두 창 충돌(차이 확인 후 다시 적용), 복원 때 저장된 FEM 결과 우선 표시(재계산 요청 없음),
결과 파일 누락 시 선택 재계산, 조건 변경 시 이전 결과 구분, 화면 전환 시 선택·비교·대화 유지. Chrome/Playwright, Gmsh가 없으면 건너뛴다."""
from __future__ import annotations

from phys_panel import show
import json
import os
import threading

import pytest

from cont.view.phys3d import cadgmsh, cadjob, chat, fem_store, femplate as fp, session
from cont.view.phys3d.server import make_server

sync_api = pytest.importorskip("playwright.sync_api")
_REQUIRED = os.environ.get("CONT_REQUIRE_GMSH") == "1"
pytestmark = [] if _REQUIRED else pytest.mark.skipif(not (fp.available() and cadgmsh.available()), reason="gmsh/scikit-fem 없음")

HOLE = {"d": 20, "x": 100, "y": 50}          # 화면(JSON)이 보내는 표기와 같게 정수
HEAT = {"kind": "heat", "params": {"lx": 200, "ly": 100, "thickness": 4, "t_init": 200, "t_edge": 20, "duration": 60, "nx": 31, "material": "steel"}, "holes": [HOLE]}


@pytest.fixture(autouse=True)
def _keep_sigpipe_ignored():
    """Gmsh 초기화가 SIGPIPE를 기본 동작으로 되돌려, 이후 브라우저·하위 프로세스 파이프가 닫히면 시험 프로세스가 조용히 죽는다(종료 코드 141). 시험마다 무시로 되돌린다."""
    import signal
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    yield
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CONT_PHYS3D_CAD_ENGINE", "gmsh")
    cadjob._DESC.clear()
    srv = make_server(0, "save-ui-test")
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


def _open(browser, url):
    pg = browser.new_page(viewport={"width": 1280, "height": 800})
    pg.errs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    pg.goto(url)
    try:
        pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=20000)
    except Exception:
        pytest.skip("이 환경의 브라우저에서 3D 장면을 준비하지 못했다(WebGL 없음)")
    return pg


def _server_state(pg):
    return pg.evaluate("fetch('/api/session?id='+window.__phys.CH.sid).then(r=>r.json())")


def test_failed_save_keeps_changes_and_retry_button_saves_them(browser, base):
    pg = _open(browser, base + "/?example=beam")
    pg.evaluate("window.__phys.saveSession()")
    pg.wait_for_function("document.getElementById('sessid').dataset.state === 'saved'", timeout=8000)
    pg.route("**/api/session", lambda r: r.abort())
    pg.evaluate("window.__phys.CH.holes = [{d: 8, x: 20, y: 20}]; window.__phys.saveSession()")
    pg.wait_for_function("document.getElementById('sessid').dataset.state === 'failed'", timeout=8000)
    assert pg.locator("#saveretry").count() == 1
    assert pg.evaluate("window.__phys.CH.holes.length") == 1                     # 저장되지 않은 변경은 이 창에 그대로
    pg.unroute("**/api/session")
    pg.click("#saveretry")
    pg.wait_for_function("document.getElementById('sessid').dataset.state === 'saved'", timeout=8000)
    assert _server_state(pg)["state"]["holes"] == [{"d": 8, "x": 20, "y": 20}]
    assert pg.errs == []


def test_two_window_conflict_shows_diff_and_needs_explicit_choice(browser, base):
    a = _open(browser, base + "/?example=beam")
    a.evaluate("window.__phys.CH.holes = [{d: 8, x: 20, y: 20}]; window.__phys.saveSession()")
    a.wait_for_function("document.getElementById('sessid').dataset.state === 'saved'", timeout=8000)
    sid = a.evaluate("window.__phys.CH.sid")
    b = _open(browser, f"{base}/?session={sid}")
    b.wait_for_function("window.__phys.CH.rev >= 1 && document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=20000)
    a.evaluate("window.__phys.CH.holes = [{d: 8, x: 20, y: 20}, {d: 5, x: 50, y: 20}]; window.__phys.saveSession()")
    a.wait_for_function("window.__phys.CH.rev === 2", timeout=8000)
    b.evaluate("window.__phys.CH.holes = [{d: 12, x: 70, y: 30}]; window.__phys.saveSession()")
    b.wait_for_function("document.getElementById('sessid').dataset.state === 'conflict'", timeout=8000)
    txt = b.inner_text("#msgs")
    assert "차이" in txt and "구멍: 이 창 1개 / 최신 2개" in txt and "자동으로 덮어쓰지 않았습니다" in txt
    assert len(_server_state(a)["state"]["holes"]) == 2                           # 충돌만으로는 서버 내용이 바뀌지 않는다
    b.click("#conf_apply")
    b.wait_for_function("document.getElementById('sessid').dataset.state === 'saved'", timeout=8000)
    assert _server_state(b)["state"]["holes"] == [{"d": 12, "x": 70, "y": 30}] and _server_state(b)["revision"] == 3
    assert a.errs == [] and b.errs == []


def test_conflict_load_latest_discards_only_after_user_choice(browser, base):
    a = _open(browser, base + "/?example=beam")
    a.evaluate("window.__phys.saveSession()")
    a.wait_for_function("document.getElementById('sessid').dataset.state === 'saved'", timeout=8000)
    sid = a.evaluate("window.__phys.CH.sid")
    b = _open(browser, f"{base}/?session={sid}")
    b.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=20000)
    a.evaluate("window.__phys.CH.holes = [{d: 8, x: 20, y: 20}]; window.__phys.saveSession()")
    a.wait_for_function("window.__phys.CH.rev === 2", timeout=8000)
    b.evaluate("window.__phys.CH.holes = [{d: 99, x: 1, y: 1}]; window.__phys.saveSession()")
    b.wait_for_function("document.getElementById('sessid').dataset.state === 'conflict'", timeout=8000)
    b.click("#conf_load")
    b.wait_for_function("window.__phys.CH.rev === 2 && window.__phys.CH.holes.length === 1 && window.__phys.CH.holes[0].d === 8", timeout=20000)


def _make_session(fs):
    return session.save({"kind": "heat", "params": {"heat": HEAT["params"]}, "holes": [HOLE], "features": [], "messages": [{"cls": "u", "text": "응력 해석해줘 8000 N 탐색"}],
                         "fem": {"saved": fs["fem_saved"], "pending": fs["fem_pending"], "results": fs["fem_results"]},
                         "analytic": {"kind": "heat", "target_id": "plate", "version": "x", "values": {"t_min_C": 1.0, "t_max_C": 200.0}, "units": {"t_min_C": "°C", "t_max_C": "°C"}}})


def test_restore_shows_saved_fem_result_first_without_recompute_request(browser, base):
    out = chat.handle("구멍 판 응력 해석해줘 8000 N 제안 조건으로 탐색 계산", HEAT)
    sv = _make_session(out["ui"]["fem_state"])
    pg = browser.new_page(viewport={"width": 1280, "height": 800})
    reqs: list[str] = []
    pg.on("request", lambda r: reqs.append(r.method + " " + r.url.split("?")[0].replace(base, "")))
    errs: list[str] = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(f"{base}/?session={sv['id']}")
    show(pg, "evid")
    pg.wait_for_selector(".femitem", timeout=20000)
    item = pg.locator(".femitem").first
    assert item.get_attribute("data-file") == "ok" and item.get_attribute("data-mode") == "exploratory" and item.get_attribute("data-produced") == "calculated"
    t = item.inner_text()
    assert "저장된 계산 결과" in t and "탐색 계산" in t and "확정 결과가 되지 않습니다" in t and "[탐색 계산]" in t and "mm" in t and "MPa" in t
    pg.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=20000)
    m = pg.inner_text("#msgs")
    assert "저장된 산출물을 그대로 표시했습니다" in m and "저장된 결과(저장 시점)" in m                                   # 열 결과가 저장돼 있지 않은 세션: 해석식 화면을 자동으로 다시 계산하지 않는다
    assert "입력은 복원했지만 저장 결과가 없습니다" in m and "저장 때와 다릅니다" not in m
    assert "POST /api/chat" not in reqs and "POST /api/fem/recompute" not in reqs
    assert errs == []


def test_missing_artifact_is_reported_and_recompute_is_a_separate_user_action(browser, base):
    out = chat.handle("구멍 판 응력 해석해줘 8000 N 제안 조건으로 탐색 계산", HEAT)
    ptr = out["ui"]["fem_state"]["fem_results"][0]
    sv = _make_session(out["ui"]["fem_state"])
    (fem_store.results_dir() / f"{ptr['run_id']}.json").unlink()
    pg = browser.new_page(viewport={"width": 1280, "height": 800})
    reqs: list[str] = []
    pg.on("request", lambda r: reqs.append(r.method + " " + r.url.split("?")[0].replace(base, "")))
    pg.goto(f"{base}/?session={sv['id']}")
    show(pg, "evid")
    pg.wait_for_selector(".femitem", timeout=20000)
    item = pg.locator(".femitem").first
    assert item.get_attribute("data-file") == "missing" and "결과 파일이 없습니다" in item.inner_text() and "저장 때 요약만 남아 있습니다" in item.inner_text()
    assert pg.locator(".femclose").count() == 1 and pg.locator(".femre").count() == 1
    assert "POST /api/fem/recompute" not in reqs                                  # 사용자가 고르기 전에는 계산하지 않는다
    pg.wait_for_function("window.__phys.ready === true || window.__phys.S.noResult !== null", timeout=20000)    # 열 결과가 없는 세션은 자동 계산 없이 입력만 복원한다
    pg.click(".femre")
    pg.wait_for_function("document.querySelectorAll('.femitem').length === 2", timeout=120000)
    items = pg.locator(".femitem")
    assert items.nth(0).get_attribute("data-produced") == "recomputed" and items.nth(0).get_attribute("data-file") == "ok" and items.nth(0).get_attribute("data-mode") == "exploratory"
    assert items.nth(1).get_attribute("data-file") == "missing" and "재계산 결과(저장 결과가 아님)" in items.nth(0).inner_text()
    assert reqs.count("POST /api/fem/recompute") == 1


def test_condition_change_in_chat_marks_previous_result_and_survives_reload(browser, base):
    pg = _open(browser, base + "/?example=beam")
    pg.click("#cases button[data-kind='heat']")
    pg.wait_for_function("window.__phys.S.kind === 'heat'")
    pg.evaluate("window.__phys.CH.holes = [{d: 20, x: 50, y: 30}]")        # 화면 기본 판(100×60) 안쪽
    for text in ("구멍 판 응력 해석해줘 8000 N 제안 조건으로 탐색 계산", "구멍 판 응력 해석해줘 4000 N 제안 조건으로 탐색 계산"):
        pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=120000)
        n = pg.locator(".femitem").count()
        show(pg, "chat")
        show(pg, "chat")
        pg.fill("#chatin", text)
        show(pg, "chat")
        pg.press("#chatin", "Enter")
        try:
            pg.wait_for_function(f"document.querySelectorAll('.femitem').length === {n + 1}", timeout=120000)
        except Exception:
            pytest.fail("FEM 결과가 나타나지 않았다: " + pg.inner_text("#msgs")[-600:] + " errs=" + str(pg.errs) + " cls=" + pg.evaluate("JSON.stringify([window.__phys.CH.femCls.length, window.__phys.CH.fem.results.length, !!document.getElementById('femres')])"))
    rels = [pg.locator(".femitem").nth(i).get_attribute("data-rel") for i in range(2)]
    assert rels == ["current", "prev_conditions"]
    assert "이전 조건의 결과입니다" in pg.locator(".femitem").nth(1).inner_text()
    pg.wait_for_function("document.getElementById('sessid').dataset.state === 'saved'", timeout=8000)
    sid = pg.evaluate("window.__phys.CH.sid")
    pg2 = _open(browser, f"{base}/?session={sid}")
    show(pg2, "evid")
    pg2.wait_for_selector(".femitem", timeout=20000)
    pg2.wait_for_function("document.querySelectorAll('.femitem').length === 2")
    assert [pg2.locator(".femitem").nth(i).get_attribute("data-rel") for i in range(2)] == ["current", "prev_conditions"]
    assert [pg2.locator(".femitem").nth(i).get_attribute("data-file") for i in range(2)] == ["ok", "ok"]


def test_view_switch_keeps_selection_compare_and_conversation(browser, base):
    pg = _open(browser, base + "/?example=beam")
    pg.click("#cases button[data-kind='heat']")
    pg.wait_for_function("window.__phys.S.kind === 'heat'")
    pg.evaluate("window.__phys.CH.holes = [{d: 8, x: 20, y: 20}]; window.__phys.CH.prev = []; window.__phys.CH.cmp = true; window.__phys.S.sel = 21; window.__phys.CH.log.push({cls: 'u', text: '전환 전 대화', small: ''})")
    pg.click("#cases button[data-kind='beam']")
    pg.wait_for_function("window.__phys.S.kind === 'beam'")
    pg.wait_for_function("window.__phys.ready === true")
    pg.click("#cases button[data-kind='heat']")
    pg.wait_for_function("window.__phys.S.kind === 'heat' && window.__phys.CH.holes.length === 1", timeout=20000)
    pg.wait_for_function("window.__phys.S.sel === 21", timeout=20000)
    assert pg.evaluate("window.__phys.CH.cmp") is True
    assert any(m["text"] == "전환 전 대화" for m in pg.evaluate("window.__phys.CH.log"))
    assert pg.errs == []

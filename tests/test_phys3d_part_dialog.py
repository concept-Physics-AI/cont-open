"""부위 선택 대화: 서버 계약(순번·기준 버전·대상 검사, 선택과 수정 범위 분리)과 화면 흐름
(구멍 선택 → 부위 대화로 지름 → 판 전체 길이 → STEP 대조 → 저장 → 선택·대화상자 복원).
화면 시험은 소프트웨어 렌더러(SwiftShader) 자동 측정이며 실제 GPU 확인이 아니다."""
from __future__ import annotations

from phys_panel import show
import json
import threading
import urllib.error
import urllib.request

import pytest

from cont.view.phys3d import chat
from cont.view.phys3d.server import make_server

PLATE = {"lx": 100, "ly": 60, "thickness": 10}
STATE = {"kind": "heat", "params": PLATE, "holes": [{"d": 10, "x": 50, "y": 30}], "selection": {"type": "hole", "index": 1, "label": "구멍 1 벽"}}


def test_whole_plate_length_with_hole_selected_changes_plate_not_hole():
    r = chat.handle("판 전체 길이를 120mm로", STATE)
    assert r["ok"] and r["params"]["lx"] == 120.0 and r["holes"][0]["d"] == 10.0 and r["scope"] == "whole"


def test_diameter_with_hole_selected_changes_hole():
    r = chat.handle("지름을 14mm로", STATE)
    assert r["holes"][0]["d"] == 14.0 and r["params"]["lx"] == 100 and r["scope"] == "part"


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    srv = make_server(0, "part-dialog-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


def _post(base, text, req, state=None):
    r = urllib.request.Request(base + "/api/chat", data=json.dumps({"text": text, "state": state or STATE, "req": req}).encode(), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _after(a, base_state=None):
    """응답이 만든 형상을 다음 요청의 입력 상태로 쓴다(화면이 응답을 반영한 상태)."""
    return {**(base_state or STATE), "params": a["params"], "holes": a["holes"], "features": a["features"]}


def _first(base, session, text="지름을 14mm로", client="c", seq=1, state=None, target="hole.1.wall"):
    return _post(base, text, {"session": session, "client": client, "seq": seq, "target": target, "init": True}, state)    # 새 작업의 명시적 초기화


def _next(base, session, a, text, seq, client="c", target="hole.1.wall", state=None, **kw):
    return _post(base, text, {"session": session, "client": client, "seq": seq, "target": target, "base_version": a["geom_version"], **kw}, state or _after(a))


def test_stale_request_is_rejected_and_changes_nothing(base):
    s1, a = _first(base, "t1", seq=2)
    assert s1 == 200 and a["holes"][0]["d"] == 14.0
    s2, b = _next(base, "t1", a, "지름을 20mm로", 1)                                       # 더 오래된 순번
    assert s2 == 409 and b["reason"] == "stale_request" and b["changes"] == [] and not b["ok"]
    s3, c = _next(base, "t1", a, "지름을 20mm로", 2)                                       # 같은 순번 재전송
    assert s3 == 409 and c["reason"] == "stale_request"


def test_base_version_mismatch_is_rejected(base):
    _, a = _first(base, "t2")
    assert a["geom_version"]
    ok, a2 = _next(base, "t2", a, "지름을 12mm로", 2)
    assert ok == 200
    bad, b = _next(base, "t2", a, "지름을 13mm로", 3)             # a의 기준·입력을 그대로 다시 냄: 그 사이 형상이 바뀜
    assert bad == 409 and b["reason"] == "base_mismatch"


def test_reconnect_with_new_client_can_edit_after_earlier_requests(base):
    s, a = _first(base, "r1", "지름을 11mm로", client="winA", seq=1)
    for n, d in enumerate((12, 13), 2):
        s, a = _next(base, "r1", a, f"지름을 {d}mm로", n, client="winA")
        assert s == 200
    s, a2 = _next(base, "r1", a, "지름을 16mm로", 1, client="winA2")   # 새로고침: 새 창 식별자, 순번 1부터. 기준은 서버가 확인한 값
    assert s == 200 and a2["holes"][0]["d"] == 16.0


def test_second_window_with_old_base_is_rejected_and_shape_unchanged(base):
    _, a = _first(base, "w1", client="A")
    s, b = _next(base, "w1", a, "지름을 15mm로", 1, client="B")          # 다른 창이 최신 기준으로 수정
    assert s == 200 and b["holes"][0]["d"] == 15.0
    s, c = _next(base, "w1", a, "지름을 17mm로", 2, client="A")          # A는 옛 기준
    assert s == 409 and c["reason"] == "base_mismatch" and c["changes"] == [] and "holes" not in c


def test_same_client_same_seq_is_stale(base):
    s, a = _first(base, "s9")
    assert s == 200
    s, b = _next(base, "s9", a, "지름을 14mm로", 1)
    assert s == 409 and b["reason"] == "stale_request"
    assert _next(base, "s9", a, "지름을 15mm로", 1, client="B")[0] == 200   # 다른 창은 별개


def test_missing_target_is_rejected(base):
    st = {**STATE, "selection": {"type": "hole", "index": 2, "label": "구멍 2 벽"}}
    s, b = _first(base, "t3", "판 전체 길이를 120mm로", state=st, target="hole.2.wall")      # 존재하지 않는 구멍 2를 선택한 채 판 전체를 바꾸려는 요청
    assert s == 409 and b["reason"] == "target_missing" and b["changes"] == []


sync_api = pytest.importorskip("playwright.sync_api")
SIZES = {"1440x960": (1440, 960), "1366x768": (1366, 768), "390x844": (390, 844)}


def _open(p, base, size=(1440, 960)):
    try:
        b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    except Exception as e:
        pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
    pg = b.new_page(viewport={"width": size[0], "height": size[1]})
    errs: list[str] = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    if not pg.evaluate("(()=>{const c=document.createElement('canvas');return !!(c.getContext('webgl2')||c.getContext('webgl'))})()"):
        b.close()
        pytest.skip("이 환경의 브라우저는 WebGL을 제공하지 않는다")      # 환경 부재만 skip
    pg.goto(base + "/?example=beam")
    try:
        pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=20000)
    except sync_api.TimeoutError:
        txt = pg.evaluate("(document.getElementById('ready')||{}).innerText||''")
        b.close()
        pytest.fail(f"장면 준비 실패(제품 초기화 오류, 환경 부재 아님): {txt[:200]} / 오류={errs[:2]}")
    pg.errs = errs
    return b, pg


def _say(pg, text):
    show(pg, "chat")
    pg.fill("#chatin", text)
    pg.click("#chatsend")
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=30000)


def _plate_with_hole(pg):
    _say(pg, "가로 100mm 세로 60mm 두께 10mm 판을 만들어줘")
    _say(pg, "판 가운데에 지름 10mm 구멍을 뚫어줘")
    pg.wait_for_function("window.__phys.CH.holes.length===1 && window.__phys.S.kind==='heat'", timeout=30000)


def _pick_hole(pg, n=1):
    pg.evaluate("(n)=>{const r=document.getElementById('vp').getBoundingClientRect();window.__phys.onPick({part:20+n,p:[0,0,0]},{clientX:r.left+r.width*0.4,clientY:r.top+r.height*0.4})}", n)


def _dlg_say(pg, text):
    pg.fill("#pdin", text)
    pg.click("#pdgo")
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=30000)


@pytest.fixture()
def shot(base):
    with sync_api.sync_playwright() as p:
        b, pg = _open(p, base)
        yield pg
        assert not pg.errs, pg.errs
        b.close()


def test_hole_dialog_flow_edit_length_step_save_restore(shot, base):
    pg = shot
    _plate_with_hole(pg)
    _pick_hole(pg)
    assert pg.is_visible("#pdlg") and "구멍" in pg.inner_text("#pdn")
    _dlg_say(pg, "지름을 14mm로")
    pg.wait_for_function("window.__phys.CH.holes[0].d===14", timeout=30000)
    assert pg.evaluate("window.__phys.S.sel") == 21 and pg.is_visible("#pdlg")          # 선택 유지
    _dlg_say(pg, "판 전체 길이를 120mm로")                                               # 구멍을 선택한 채 판 전체 수정
    pg.wait_for_function("window.__phys.S.data.geometry.size_mm.lx===120", timeout=30000)
    assert pg.evaluate("window.__phys.CH.holes[0].d") == 14
    _say(pg, "STEP으로 저장해줘")
    msgs = pg.inner_text("#msgs")
    assert "STEP 대조 통과" in msgs and "120" in msgs                                    # STEP 외곽이 화면 치수와 같다
    pg.evaluate("window.__phys.saveSession()")
    pg.wait_for_function("window.__phys.SV.state==='saved'", timeout=20000)
    sid = pg.evaluate("window.__phys.CH.sid")
    assert sid
    pg2 = pg.context.browser.new_page(viewport={"width": 1440, "height": 960})
    pg2.goto(base + "/?session=" + sid)
    pg2.wait_for_function("window.__phys && window.__phys.S.sel===21", timeout=30000)
    assert pg2.is_visible("#pdlg")                                                       # 선택과 대화상자가 복원됨
    assert pg2.evaluate("window.__phys.CH.holes[0].d") == 14
    _dlg_say(pg2, "지름을 16mm로")                                                       # 재접속 뒤 첫 수정이 거절되지 않는다
    pg2.wait_for_function("window.__phys.CH.holes[0].d===16", timeout=30000)


def test_submitted_target_is_not_changed_by_later_selection(shot):
    pg = shot
    _plate_with_hole(pg)
    _say(pg, "판 오른쪽 아래에 지름 6mm 구멍을 뚫어줘 x=20 y=10")
    pg.wait_for_function("window.__phys.CH.holes.length===2", timeout=30000)
    bodies = []
    def hold(route):
        bodies.append(json.loads(route.request.post_data))
        pg.wait_for_timeout(700)                                                       # 응답을 늦춰 그 사이 선택을 바꾼다
        route.continue_()
    pg.route("**/api/chat", hold)
    _pick_hole(pg, 1)
    pg.fill("#pdin", "지름을 15mm로")
    pg.click("#pdgo")
    _pick_hole(pg, 2)                                                                  # 이미 보낸 요청 뒤의 선택 변경
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=30000)
    assert bodies[0]["req"]["target"] == "hole.1.wall" and bodies[0]["state"]["selection"]["index"] == 1
    assert pg.evaluate("window.__phys.CH.holes.map(h=>h.d)") == [15, 6]


def test_submitted_target_is_fixed_while_a_save_is_still_pending(shot):
    """보내기 직전에 저장이 진행 중이면 요청 구성이 그 저장을 기다린다. 기다리는 동안 선택을 바꿔도 누른 순간의 대상으로 나간다."""
    pg = shot
    _plate_with_hole(pg)
    _say(pg, "판 오른쪽 아래에 지름 6mm 구멍을 뚫어줘 x=20 y=10")
    pg.wait_for_function("window.__phys.CH.holes.length===2", timeout=30000)
    bodies = []
    pg.on("request", lambda r: bodies.append(json.loads(r.post_data)) if r.method == "POST" and "/api/chat" in r.url else None)
    _pick_hole(pg, 1)
    pg.fill("#pdin", "지름을 15mm로")
    def slow_save(route):
        pg.wait_for_timeout(900)                                                       # 저장 응답을 늦춘다
        route.continue_()
    pg.route("**/api/session*", lambda route: slow_save(route) if route.request.method == "POST" else route.continue_())
    pg.wait_for_function("!window.__phys.SV.busy", timeout=15000)
    pg.evaluate("window.__phys.SV.dirty=true")                                         # 저장할 직접 편집이 남아 있다
    pg.click("#pdgo")
    pg.wait_for_function("window.__phys.SV.busy", timeout=5000)
    assert not bodies                                                                  # 대화 요청은 아직 저장을 기다린다
    _pick_hole(pg, 2)                                                                  # 기다리는 동안 선택 변경
    assert pg.evaluate("window.__phys.S.sel") == 22                                    # 선택 변경 자체는 화면에 반영된다
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=30000)
    assert bodies[0]["req"]["target"] == "hole.1.wall" and bodies[0]["state"]["selection"]["index"] == 1
    assert pg.evaluate("window.__phys.CH.holes.map(h=>h.d)") == [15, 6]


def test_esc_closes_dialog_and_keeps_draft(shot):
    pg = shot
    _plate_with_hole(pg)
    _pick_hole(pg)
    pg.fill("#pdin", "지름을 1")
    pg.keyboard.press("Escape")
    assert not pg.is_visible("#pdlg") and pg.evaluate("window.__phys.S.sel") == 21     # 상자만 닫고 선택은 유지
    _pick_hole(pg)
    assert pg.input_value("#pdin") == "지름을 1" and pg.evaluate("document.querySelectorAll('#pdlg').length") == 1


def test_stale_request_from_client_is_rejected_and_nothing_changes(shot):
    pg = shot
    _plate_with_hole(pg)
    pg.evaluate("window.__phys.CH.rseq=-5")                                             # 순번을 거꾸로 만들어 서버 거절을 확인
    _pick_hole(pg)
    _say(pg, "지름을 14mm로")
    pg.evaluate("window.__phys.CH.rseq=0")
    _say(pg, "지름을 18mm로")
    assert pg.evaluate("window.__phys.CH.holes[0].d") == 10
    assert "오래된 요청" in pg.inner_text("#msgs")


@pytest.mark.parametrize("name", list(SIZES))
def test_dialog_does_not_cover_input_or_conditions(base, name):
    with sync_api.sync_playwright() as p:
        b, pg = _open(p, base, SIZES[name])
        _plate_with_hole(pg)
        _pick_hole(pg)
        d = pg.locator("#pdlg").bounding_box()
        assert d is not None
        vp = pg.evaluate("(()=>{const r=document.getElementById('vp').getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height}})()")
        for sel in ("#chatin", "#chatsend"):
            if pg.is_visible(sel):
                pg.evaluate("s=>document.querySelector(s).scrollIntoView({block:'nearest'})", sel)   # 사용자가 입력칸까지 스크롤해 간다
            bb = pg.locator(sel).bounding_box()
            if bb and pg.is_visible(sel):
                over = not (d["x"] + d["width"] <= bb["x"] or bb["x"] + bb["width"] <= d["x"] or d["y"] + d["height"] <= bb["y"] or bb["y"] + bb["height"] <= d["y"])
                assert not over, (name, sel, d, bb)
        # 대화상자 자신의 입력·보내기에 실제로 닿는다(맨 위 요소 확인)
        for sel in ("#pdin", "#pdgo"):
            ok = pg.evaluate("(s)=>{const e=document.querySelector(s);e.scrollIntoView({block:'nearest'});const r=e.getBoundingClientRect();const t=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return e===t||e.contains(t)}", sel)
            assert ok, (name, sel)
        if name == "390x844":
            assert d["y"] + d["height"] <= 844 and d["width"] >= 370                      # 모바일은 아래쪽 패널
        assert not pg.errs, pg.errs
        b.close()

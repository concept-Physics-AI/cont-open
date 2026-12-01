"""부위 선택 대화: 서버 계약(순번·기준 버전·대상 검사, 선택과 수정 범위 분리)과 화면 흐름
(구멍 선택 → 부위 대화로 지름 → 판 전체 길이 → STEP 대조 → 저장 → 선택·대화상자 복원).
화면 시험은 소프트웨어 렌더러(SwiftShader) 자동 측정이며 실제 GPU 확인이 아니다."""
from __future__ import annotations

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


def test_stale_request_is_rejected_and_changes_nothing(base):
    s1, a = _post(base, "지름을 14mm로", {"session": "t1", "client": "c", "seq": 2, "target": "hole.1.wall"})
    assert s1 == 200 and a["holes"][0]["d"] == 14.0
    s2, b = _post(base, "지름을 20mm로", {"session": "t1", "client": "c", "seq": 1, "target": "hole.1.wall"})       # 더 오래된 순번
    assert s2 == 409 and b["reason"] == "stale_request" and b["changes"] == [] and not b["ok"]
    s3, c = _post(base, "지름을 20mm로", {"session": "t1", "client": "c", "seq": 2, "target": "hole.1.wall"})       # 같은 순번 재전송
    assert s3 == 409 and c["reason"] == "stale_request"


def test_base_version_mismatch_is_rejected(base):
    _, a = _post(base, "지름을 14mm로", {"session": "t2", "client": "c", "seq": 1, "target": "hole.1.wall"})
    assert a["geom_version"]
    ok, _ = _post(base, "지름을 12mm로", {"session": "t2", "client": "c", "seq": 2, "target": "hole.1.wall", "base_version": a["geom_version"]})
    assert ok == 200
    bad, b = _post(base, "지름을 13mm로", {"session": "t2", "client": "c", "seq": 3, "target": "hole.1.wall", "base_version": a["geom_version"]})   # 그 사이 형상이 바뀜
    assert bad == 409 and b["reason"] == "base_mismatch"


def test_reconnect_with_new_client_can_edit_after_earlier_requests(base):
    for n, d in enumerate((11, 12, 13), 1):
        s, _ = _post(base, f"지름을 {d}mm로", {"session": "r1", "client": "winA", "seq": n, "target": "hole.1.wall"})
        assert s == 200
    s, a = _post(base, "지름을 16mm로", {"session": "r1", "client": "winA2", "seq": 1, "target": "hole.1.wall"})   # 새로고침: 새 창 식별자, 순번 1부터
    assert s == 200 and a["holes"][0]["d"] == 16.0


def test_second_window_with_old_base_is_rejected_and_shape_unchanged(base):
    _, a = _post(base, "지름을 14mm로", {"session": "w1", "client": "A", "seq": 1, "target": "hole.1.wall"})
    _, b = _post(base, "지름을 15mm로", {"session": "w1", "client": "B", "seq": 1, "target": "hole.1.wall"})          # 재접속 직후(base 없음)는 통과
    assert b["holes"][0]["d"] == 15.0
    s, c = _post(base, "지름을 17mm로", {"session": "w1", "client": "A", "seq": 2, "target": "hole.1.wall", "base_version": a["geom_version"]})
    assert s == 409 and c["reason"] == "base_mismatch" and c["changes"] == [] and "holes" not in c


def test_same_client_same_seq_is_stale(base):
    assert _post(base, "지름을 14mm로", {"session": "s9", "client": "A", "seq": 1, "target": "hole.1.wall"})[0] == 200
    s, b = _post(base, "지름을 14mm로", {"session": "s9", "client": "A", "seq": 1, "target": "hole.1.wall"})
    assert s == 409 and b["reason"] == "stale_request"
    assert _post(base, "지름을 14mm로", {"session": "s9", "client": "B", "seq": 1, "target": "hole.1.wall"})[0] == 200   # 다른 창은 별개


def test_missing_target_is_rejected(base):
    s, b = _post(base, "지름을 14mm로", {"session": "t3", "client": "c", "seq": 1, "target": "hole.2.wall"})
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
    pg.goto(base + "/")
    try:
        pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=20000)
    except sync_api.TimeoutError:
        txt = pg.evaluate("(document.getElementById('ready')||{}).innerText||''")
        b.close()
        pytest.fail(f"장면 준비 실패(제품 초기화 오류, 환경 부재 아님): {txt[:200]} / 오류={errs[:2]}")
    pg.errs = errs
    return b, pg


def _say(pg, text):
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

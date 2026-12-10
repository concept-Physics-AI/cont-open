"""부위 대화 화면 시험(담당 보강): 실제 캔버스 클릭, 회전·드래그, STEP 파일 재독 수치 대조,
대화상자와 다른 화면 요소의 실제 접근성, 대상별 답변 소유·응답 지연 중 재전송·Esc.
소프트웨어 렌더러(SwiftShader)로 도는 테스트 모드 자동 측정이며 실제 GPU·실제 AI 모델 확인이 아니다.
환경 부재(브라우저·WebGL 없음)만 skip하고, 제품의 장면 준비 실패는 skip하지 않고 실패로 둔다."""
from __future__ import annotations

from phys_panel import show
import json
import re
import subprocess
import sys
import textwrap
import threading
import urllib.request
from pathlib import Path

import pytest

from cont.view.phys3d.server import make_server

sync_api = pytest.importorskip("playwright.sync_api")
SIZES = {"1440x960": (1440, 960), "1366x768": (1366, 768), "390x844": (390, 844)}
EV = Path("/tmp/ev-part-ui")

# STEP 재독 비교의 허용 오차(mm·상대). 외곽·지름·구멍 중심은 0.01 mm, 부피는 상대 1e-4.
TOL_MM = 0.01
TOL_VOL_REL = 1e-4


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    srv = make_server(0, "part-ui-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


def _open(p, base, size=(1440, 960)):
    try:
        b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    except Exception as e:                                   # 환경 부재: 브라우저를 시작할 수 없다
        pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
    pg = b.new_page(viewport={"width": size[0], "height": size[1]})
    errs: list[str] = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    if not pg.evaluate("(()=>{const c=document.createElement('canvas');return !!(c.getContext('webgl2')||c.getContext('webgl'))})()"):
        b.close()
        pytest.skip("이 환경의 브라우저는 WebGL을 제공하지 않는다")   # 환경 부재만 skip
    pg.goto(base + "/?example=beam")
    try:
        pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=20000)
    except sync_api.TimeoutError:
        txt = pg.evaluate("(document.getElementById('ready')||{}).innerText||''")
        b.close()
        pytest.fail(f"장면 준비 실패(제품 초기화 오류, 환경 부재 아님): {txt[:200]} / 오류={errs[:2]}")   # 제품 오류는 실패
    pg.errs = errs
    return b, pg


def _say(pg, text):
    show(pg, "chat")
    pg.fill("#chatin", text)
    pg.click("#chatsend")
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=30000)


def _plate_with_hole(pg, second=False):
    _say(pg, "가로 100mm 세로 60mm 두께 10mm 판을 만들어줘")
    _say(pg, "판 가운데에 지름 10mm 구멍을 뚫어줘")
    if second:
        _say(pg, "판 오른쪽 아래에 지름 6mm 구멍을 뚫어줘 x=20 y=10")
    pg.wait_for_function(f"window.__phys.CH.holes.length=={2 if second else 1} && window.__phys.S.kind==='heat'", timeout=30000)


def _find_part_px(pg, part):
    """화면에서 이 부위가 실제로 보이는 픽셀을 찾는다(장면의 광선 판정 사용). 보이는 영역의 중앙에 가장 가까운 픽셀을 돌려준다."""
    return pg.evaluate("""(part)=>{const cv=document.getElementById('cv'),r=cv.getBoundingClientRect(),V=window.__phys.V1,pts=[];
      for(let y=r.top+2;y<r.bottom;y+=3)for(let x=r.left+2;x<r.right;x+=3){const h=V.pick({clientX:x,clientY:y});if(h&&h.part===part)pts.push([x,y])}
      if(!pts.length)return null;const mx=pts.reduce((a,p)=>a+p[0],0)/pts.length,my=pts.reduce((a,p)=>a+p[1],0)/pts.length;
      pts.sort((a,b)=>((a[0]-mx)**2+(a[1]-my)**2)-((b[0]-mx)**2+(b[1]-my)**2));return {x:pts[0][0],y:pts[0][1],n:pts.length}}""", part)


def _real_click_hole(pg, n=1):
    pos = _find_part_px(pg, 20 + n)
    assert pos and pos["n"] >= 3, f"구멍 {n}이 화면에서 보이지 않는다: {pos}"
    pg.mouse.click(pos["x"], pos["y"])
    pg.wait_for_function(f"window.__phys.S.sel==={20 + n}", timeout=5000)
    return pos


def _pick_hole(pg, n=1):
    pg.evaluate("(n)=>{const r=document.getElementById('vp').getBoundingClientRect();window.__phys.onPick({part:20+n,p:[0,0,0]},{clientX:r.left+r.width*0.4,clientY:r.top+r.height*0.4})}", n)


def _dlg_say(pg, text):
    pg.fill("#pdin", text)
    pg.click("#pdgo")
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=30000)


def _shot(pg, name):
    EV.mkdir(parents=True, exist_ok=True)
    pg.screenshot(path=str(EV / f"{name}.png"))


@pytest.fixture()
def shot(base):
    with sync_api.sync_playwright() as p:
        b, pg = _open(p, base)
        yield pg
        assert not pg.errs, pg.errs
        b.close()


# ---------------------------------------------------------------- ④ 실제 클릭·드래그·STEP 재독


def test_real_canvas_click_selects_hole_and_opens_dialog_near_click(shot):
    pg = shot
    _plate_with_hole(pg)
    pos = _real_click_hole(pg)                                     # 선택 함수 직접 호출이 아니라 실제 마우스 클릭
    assert pg.is_visible("#pdlg") and "구멍" in pg.inner_text("#pdn")
    d = pg.locator("#pdlg").bounding_box()
    dx = max(d["x"] - pos["x"], 0, pos["x"] - (d["x"] + d["width"]))
    dy = max(d["y"] - pos["y"], 0, pos["y"] - (d["y"] + d["height"]))
    assert (dx * dx + dy * dy) ** 0.5 <= 60, ("대화상자가 클릭 위치에서 멀다", pos, d)
    _shot(pg, "real_click_dialog")


def test_rotate_drag_and_pan_do_not_open_dialog(shot):
    pg = shot
    _plate_with_hole(pg)
    pos = _find_part_px(pg, 21)
    assert pos
    az0 = pg.evaluate("window.__phys.V1.cam.az")
    pg.mouse.move(pos["x"], pos["y"])                              # 구멍 위에서 시작하는 회전 드래그
    pg.mouse.down()
    pg.mouse.move(pos["x"] + 60, pos["y"] + 10, steps=6)
    pg.mouse.up()
    assert pg.evaluate("window.__phys.V1.cam.az") != az0           # 실제로 회전했다
    assert not pg.is_visible("#pdlg") and pg.evaluate("window.__phys.S.sel") == -1
    pos = _find_part_px(pg, 21)
    assert pos
    pg.keyboard.down("Shift")                                      # 이동(shift) 드래그
    pg.mouse.move(pos["x"], pos["y"])
    pg.mouse.down()
    pg.mouse.move(pos["x"] - 40, pos["y"] + 20, steps=5)
    pg.mouse.up()
    pg.keyboard.up("Shift")
    assert not pg.is_visible("#pdlg") and pg.evaluate("window.__phys.S.sel") == -1
    _real_click_hole(pg)                                           # 같은 자리에서 클릭은 여전히 열린다
    assert pg.is_visible("#pdlg")


def _reread_step(step_bytes: bytes, tmp: Path) -> dict:
    """저장된 STEP 파일을 다시 읽는다(제품의 reopen_check와 별개 경로: 별도 프로세스의 gmsh로 외곽·원통·부피 측정, 텍스트에서 단위 확인)."""
    f = tmp / "reread.step"
    f.write_bytes(step_bytes)
    txt = step_bytes.decode("latin-1")
    unit_mm = bool(re.search(r"SI_UNIT\(\.MILLI\.,\.METRE\.\)", txt))
    code = textwrap.dedent("""
        import json, sys, gmsh
        gmsh.initialize(); gmsh.option.setNumber("General.Terminal", 0); gmsh.model.add("r")
        gmsh.model.occ.importShapes(sys.argv[1]); gmsh.model.occ.synchronize()
        vols = gmsh.model.getEntities(3)
        bbs = [gmsh.model.getBoundingBox(3, t) for _, t in vols]
        bb = [min(b[0] for b in bbs), min(b[1] for b in bbs), min(b[2] for b in bbs), max(b[3] for b in bbs), max(b[4] for b in bbs), max(b[5] for b in bbs)]
        vol = sum(gmsh.model.occ.getMass(3, t) for _, t in vols)
        cyl = []
        for d, t in gmsh.model.getEntities(2):
            if gmsh.model.getType(d, t) == "Cylinder":
                b = gmsh.model.getBoundingBox(2, t)
                cyl.append({"dx": b[3] - b[0], "dy": b[4] - b[1], "cx": (b[0] + b[3]) / 2, "cy": (b[1] + b[4]) / 2})
        print(json.dumps({"n_vol": len(vols), "bbox": bb, "volume": vol, "cyl": cyl}))
    """)
    out = subprocess.run([sys.executable, "-I", "-c", code, str(f)], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-400:]
    r = json.loads(out.stdout.strip().splitlines()[-1])
    r["unit_mm"] = unit_mm
    return r


def _assert_saved_step_matches_ui(pg, tmp_path, lx):
    _say(pg, "STEP으로 저장해줘")
    href = pg.evaluate("(()=>{const a=document.querySelector('#msgs a[download]');return a?a.getAttribute('href'):null})()")
    assert href, "STEP 받기 링크가 없다"
    link_text = pg.evaluate("document.querySelector('#msgs a[download]').textContent")
    ui = pg.evaluate("({holes:window.__phys.CH.holes, size:window.__phys.S.data.geometry.size_mm})")
    raw = urllib.request.urlopen(pg.url.split("?")[0].rstrip("/") + href, timeout=120).read()      # 사용자가 받는 실제 파일
    m = re.search(r"sha256 ([0-9a-f]{12})\)", link_text)
    assert m, ("링크에 해시가 없다", link_text)
    import hashlib
    assert hashlib.sha256(raw).hexdigest().startswith(m.group(1)), "화면에 표시된 해시와 받은 파일의 해시가 다르다"   # 보관된 산출물을 그대로 받는다
    r = _reread_step(raw, tmp_path)
    assert r["unit_mm"], "STEP 길이 단위가 mm가 아니다"
    assert r["n_vol"] == 1
    bb = r["bbox"]
    ext = sorted([bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2]], reverse=True)
    want = sorted([ui["size"]["lx"], ui["size"]["ly"], ui["size"]["lz"] if "lz" in ui["size"] else 10.0], reverse=True)
    assert ui["size"]["lx"] == lx
    for g, w in zip(ext, want):
        assert abs(g - w) <= TOL_MM, ("외곽 치수 불일치", ext, want)
    assert len(r["cyl"]) == 1
    c = r["cyl"][0]
    assert abs(max(c["dx"], c["dy"]) - ui["holes"][0]["d"]) <= TOL_MM, ("구멍 지름 불일치", c, ui["holes"])
    h = ui["holes"][0]
    assert abs((c["cx"] - bb[0]) - h["x"]) <= TOL_MM and abs((c["cy"] - bb[1]) - h["y"]) <= TOL_MM, ("구멍 중심 불일치", c, h, bb)
    import math
    vol = lx * 60 * 10 - math.pi * (h["d"] / 2) ** 2 * 10
    assert abs(r["volume"] - vol) / vol <= TOL_VOL_REL, ("부피 불일치", r["volume"], vol)


def test_step_file_reread_matches_ui_plate_and_hole_dimensions(shot, tmp_path):
    pg = shot
    _plate_with_hole(pg)
    _real_click_hole(pg)
    _dlg_say(pg, "지름을 14mm로")
    pg.wait_for_function("window.__phys.CH.holes[0].d===14", timeout=30000)
    _dlg_say(pg, "판 전체 길이를 120mm로")
    pg.wait_for_function("window.__phys.S.data.geometry.size_mm.lx===120", timeout=30000)
    _assert_saved_step_matches_ui(pg, tmp_path, 120)


def test_user_flow_click_edit_keep_hole_step_reread_save_reconnect_edit(shot, base, tmp_path):
    """판 열기 → 실제 캔버스 구멍 클릭 → 부위 대화로 지름 → '구멍은 그대로 두고 판 전체 길이' → STEP 재독 수치 대조 → 저장 → 재접속 → 선택 복원 → 추가 수정."""
    pg = shot
    _plate_with_hole(pg)
    _real_click_hole(pg)
    _dlg_say(pg, "지름을 14mm로")
    pg.wait_for_function("window.__phys.CH.holes[0].d===14", timeout=30000)
    _dlg_say(pg, "구멍은 그대로 두고 판 전체 길이를 120mm로")
    pg.wait_for_function("window.__phys.S.data.geometry.size_mm.lx===120", timeout=30000)
    assert pg.evaluate("window.__phys.CH.holes[0].d") == 14 and "판 전체" in pg.inner_text("#pds")
    _assert_saved_step_matches_ui(pg, tmp_path, 120)
    pg.evaluate("window.__phys.saveSession()")
    pg.wait_for_function("window.__phys.SV.state==='saved'", timeout=20000)
    sid = pg.evaluate("window.__phys.CH.sid")
    pg2 = pg.context.browser.new_page(viewport={"width": 1440, "height": 960})
    pg2.goto(base + "/?session=" + sid)
    pg2.wait_for_function("window.__phys && window.__phys.S.sel===21", timeout=30000)
    assert pg2.is_visible("#pdlg") and pg2.evaluate("window.__phys.CH.holes[0].d") == 14
    _dlg_say(pg2, "판 길이는 유지하고 이 구멍 지름만 16mm로")
    pg2.wait_for_function("window.__phys.CH.holes[0].d===16", timeout=30000)
    assert pg2.evaluate("window.__phys.S.data.geometry.size_mm.lx") == 120 and "선택 부위" in pg2.inner_text("#pds")


# ---------------------------------------------------------------- ⑤ 화면 접근성


def _reach(pg, sels):
    """각 요소를 화면 가운데로 스크롤한 뒤, 그 중심의 맨 위 요소가 자기 자신인지(대화상자에 가려지지 않는지) 확인한다."""
    return dict(pg.evaluate("""(sels)=>sels.map(s=>{const e=document.querySelector(s);if(!e)return [s,'absent'];const cs=getComputedStyle(e);
      if(e.getClientRects().length===0)return [s,'hidden'];e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();
      const t=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2),d=document.getElementById('pdlg');
      return [s,(e===t||e.contains(t))?'ok':(d&&d.contains(t)?'covered_by_dialog':'covered_other')]})""", sels))


def _assert_not_covered(pg, name, sels):
    res = _reach(pg, sels)
    bad = {k: v for k, v in res.items() if v == "covered_by_dialog"}
    assert not bad, (name, bad)
    return res


def _open_sized(p, base, name):
    b, pg = _open(p, base, SIZES[name])
    _plate_with_hole(pg)
    return b, pg


@pytest.mark.parametrize("name", list(SIZES))
def test_dialog_does_not_cover_inputs_with_conditions_open_and_long_chat(base, name):
    with sync_api.sync_playwright() as p:
        b, pg = _open_sized(p, base, name)
        for i in range(6):                                          # 긴 대화
            _say(pg, "이 판은 왜 중요해?" if i % 2 else "지금 구멍 지름이 얼마야?")
        pg.evaluate("document.getElementById('condBox').open=true")   # 조건 패널 펼침
        _pick_hole(pg)
        assert pg.is_visible("#pdlg")
        res = _assert_not_covered(pg, name, ["#chatin", "#chatsend", "#condBox > summary", "#cond input, #cond select, #cond button"])
        assert res["#chatin"] == "ok" and res["#chatsend"] == "ok", (name, res)
        _shot(pg, f"layout_cond_long_{name}")
        _real_click_hole(pg) if name != "390x844" else None
        assert not pg.errs, pg.errs
        b.close()


@pytest.mark.parametrize("name", list(SIZES))
def test_dialog_does_not_cover_save_error_or_conflict_notice(base, name):
    with sync_api.sync_playwright() as p:
        b, pg = _open_sized(p, base, name)
        _pick_hole(pg)
        pg.route("**/api/session", lambda r: r.abort() if r.request.method == "POST" else r.continue_())   # 저장 실패
        pg.evaluate("window.__phys.saveSession()")
        pg.wait_for_function("window.__phys.SV.state==='failed'", timeout=20000)
        assert pg.is_visible("#pdlg") and pg.is_visible("#savebar")
        res = _assert_not_covered(pg, name, ["#savebar", "#saveretry", "#chatin", "#chatsend"])
        assert res["#saveretry"] == "ok", (name, res)
        _shot(pg, f"layout_save_failed_{name}")
        pg.unroute("**/api/session")
        pg.route("**/api/session", lambda r: r.fulfill(status=409, content_type="application/json", body=json.dumps({"error": "다른 창에서 변경했습니다."})) if r.request.method == "POST" else r.continue_())
        pg.evaluate("window.__phys.SV.fail=0;window.__phys.saveSession()")
        pg.wait_for_function("window.__phys.SV.state==='conflict'", timeout=20000)
        pg.wait_for_selector("#conf_load", state="attached", timeout=15000)
        res = _assert_not_covered(pg, name, ["#conf_load", "#conf_apply", "#chatin", "#chatsend"])
        _shot(pg, f"layout_conflict_{name}")
        assert res["#conf_load"] == "ok", (name, res)
        assert not pg.errs, pg.errs
        b.close()


# ---------------------------------------------------------------- ⑤ 소유 대상·재전송·Esc


def _hold_chat(pg, ms, bodies):
    def hold(route):
        bodies.append(json.loads(route.request.post_data))
        pg.wait_for_timeout(ms)
        route.continue_()
    pg.route("**/api/chat", hold)


def test_answer_for_hole1_is_not_shown_as_hole2_explanation(shot):
    pg = shot
    _plate_with_hole(pg, second=True)
    bodies: list[dict] = []
    _hold_chat(pg, 900, bodies)
    _pick_hole(pg, 1)
    pg.fill("#pdin", "지름을 15mm로")
    pg.click("#pdgo")
    _pick_hole(pg, 2)                                              # 요청을 보낸 뒤 구멍 2 선택
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=30000)
    assert "구멍 2" in pg.inner_text("#pdn")
    assert pg.inner_text("#pdr").strip() == "", ("구멍 1의 답변이 구멍 2 상자에 보인다", pg.inner_text("#pdr"))
    assert "답변 후 표시" in pg.inner_text("#pds")
    last = pg.evaluate("(()=>{const a=[...document.querySelectorAll('#msgs .a, #msgs .msg.a, #msgs [class*=\"a\"]')];return document.getElementById('msgs').innerText})()")
    assert re.search(r"\[구멍 1[^\]]*\]", last), ("오른쪽 대화 기록의 답변에 대상 이름이 없다", last[-300:])
    assert pg.evaluate("window.__phys.CH.holes.map(h=>h.d)") == [15, 6]
    _pick_hole(pg, 1)                                              # 구멍 1로 돌아오면 그 답변과 범위가 다시 보인다
    assert "15" in pg.inner_text("#pdr") and "선택 부위" in pg.inner_text("#pds")
    _shot(pg, "owner_back_to_hole1")


def test_resend_during_pending_is_blocked_and_draft_kept_then_esc_keeps_state(shot):
    pg = shot
    _plate_with_hole(pg)
    bodies: list[dict] = []
    _hold_chat(pg, 1200, bodies)
    _pick_hole(pg)
    pg.fill("#pdin", "지름을 14mm로")
    pg.click("#pdgo")
    assert pg.is_disabled("#pdgo")                                 # 응답을 기다리는 동안 보내기 비활성
    pg.fill("#pdin", "지름을 18mm로")                               # 기다리는 동안 다음 초안을 적는다
    pg.press("#pdin", "Enter")                                     # Enter로 재전송 시도
    assert pg.input_value("#pdin") == "지름을 18mm로"               # 초안은 그대로, 보내지지 않았다
    pg.keyboard.press("Escape")                                    # 응답 중 Esc
    assert not pg.is_visible("#pdlg") and pg.evaluate("window.__phys.S.sel") == 21
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=30000)
    assert len(bodies) == 1, f"재전송이 서버까지 갔다: {len(bodies)}"
    assert pg.evaluate("window.__phys.CH.holes[0].d") == 14 and not pg.is_visible("#pdlg")
    _pick_hole(pg)                                                 # 다시 열면 초안과 그 대상의 답변이 섞이지 않고 보인다
    assert pg.input_value("#pdin") == "지름을 18mm로" and "14" in pg.inner_text("#pdr")
    msgs = pg.inner_text("#msgs")
    assert msgs.count("지름을 14mm로") == 1 and "지름을 18mm로" not in msgs


def test_dialog_shows_target_name_and_actual_scope(shot):
    pg = shot
    _plate_with_hole(pg)
    _real_click_hole(pg)
    assert "구멍" in pg.inner_text("#pdn") and "답변 후 표시" in pg.inner_text("#pds")
    _dlg_say(pg, "지름을 14mm로")
    assert "선택 부위" in pg.inner_text("#pds")
    _dlg_say(pg, "판 전체 길이를 120mm로")                          # 구멍을 선택한 채 판 전체를 바꾸면 상자에 '판 전체'로 보인다
    assert "판 전체" in pg.inner_text("#pds") and "구멍" in pg.inner_text("#pdn")
    assert re.search(r"\[구멍 1[^\]]*· 판 전체\]", pg.inner_text("#msgs"))

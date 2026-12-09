"""복원 단계 순서(소유권 → 저장 결과 → 장면 → 선택·색 범위·배율·재생 위치·카메라 → 안내)의 최종 통합 시험.
보: 저장 카메라가 초기 맞춤에 덮이지 않음 · 카메라 없는 과거 세션은 명시적 기본 맞춤 · 늦은 복원 응답이 사용자의 회전·확대/다른 프로젝트를 덮지 않음.
열: 비교/단일 보기 × 재생 위치(처음·중간·끝) × 색 범위·카메라가 저장 전과 같고, 복원 구간 계산 0.
소프트웨어 렌더러(SwiftShader)에서의 자동 시험이며 GPU 성능 측정이 아니다."""
from __future__ import annotations

from phys_panel import show
import json
import re
import threading

import pytest

from cont.view.phys3d.server import make_server

sync_api = pytest.importorskip("playwright.sync_api")
COMPUTE = re.compile(r"/api/(beam|heat)\b")
CAM_JS = "(()=>{const p=window.__phys,V=p.V1;return {cam:JSON.parse(JSON.stringify(V.cam)),cw:V.cv.clientWidth,ch:V.cv.clientHeight,scale:p.S.scale,auto:p.S.auto,lo:document.getElementById('lglo').textContent,hi:document.getElementById('lghi').textContent}})()"


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    srv = make_server(0, "final-restore-test")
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


# 카메라 복원 간헐 실패(CI 전용) 진단: 프레임 지연 없이 V1.fit·V1.preset 호출과 camRestore 변화를 호출 위치(스택)와 함께 기록한다. 시험 계측이며 운영 화면에는 없다.
_DIAG_JS = """()=>{const t0=performance.now(),ev=window.__diag=[],lg=(n,x)=>ev.push(Object.assign({ms:Math.round(performance.now()-t0),ev:n},x));
 const st=()=>String(new Error().stack).split('\\n').slice(3,6).map(x=>x.trim().replace(/^at /,'').slice(0,90)).join(' < ');
 const iv=setInterval(()=>{const P=window.__phys;if(!P||!P.V1||P.__dg)return;P.__dg=1;clearInterval(iv);const S=P.S,V=P.V1;let cr=S.camRestore,tk=S.fitTk;
  for(const n of ['fit','preset']){const f=V[n].bind(V);V[n]=function(a){lg('V1.'+n+'-called',{arg:n==='preset'?a:undefined,dist_before:+V.cam.dist.toFixed(2),fitTk:tk,stack:st()});const r=f(a);lg('V1.'+n+'-done',{dist_after:+V.cam.dist.toFixed(2),t:V.cam.t.map(x=>+x.toFixed(1))});return r}}
  Object.defineProperty(S,'fitTk',{get(){return tk},set(v){lg('fitTk',{from:tk,to:v});tk=v}});
  Object.defineProperty(S,'camRestore',{get(){return cr},set(v){lg('camRestore',{value:v,dist:+V.cam.dist.toFixed(2),t:V.cam.t.map(x=>+x.toFixed(1)),fitTk:tk});cr=v}})},2)}"""


def _open(browser, url, diag=False):
    pg = browser.new_page(viewport={"width": 1440, "height": 960})
    pg.errs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    if diag:
        pg.add_init_script("(" + _DIAG_JS + ")()")
    pg.goto(url)
    try:
        pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=25000)
    except Exception:
        pytest.skip("이 환경의 브라우저에서 3D 장면을 준비하지 못했다(WebGL 없음)")
    return pg


def _say(pg, text):
    show(pg, "chat")
    pg.fill("#chatin", text)
    pg.click("#chatsend")
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=20000)


def _save(pg):
    pg.evaluate("window.__phys.saveSession()")
    pg.wait_for_function("document.getElementById('sessid').dataset.state==='saved'", timeout=15000)
    return pg.evaluate("window.__phys.CH.sid")


def _restored(pg):
    pg.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=30000)
    pg.wait_for_timeout(900)                                                                         # 예약된 맞춤(fit)이 모두 지나가도록


def _set_cam(pg, cam):
    pg.evaluate("c=>{const V=window.__phys.V1;Object.assign(V.cam,c);V.dirty=true}", cam)


def _computes(pg):
    return [r for r in pg.evaluate("window.__reqlog") if COMPUTE.search(r["url"])]


def _near(a, b, tol=1e-9):
    return all(abs(x - y) <= tol * max(1, abs(x)) for x, y in zip(a, b))


SAVED_CAM = {"az": 0.9, "el": 0.3, "dist": 1234.5, "fov": 0.62, "t": [210.0, 5.0, -3.0]}


def test_saved_camera_is_not_overwritten_by_initial_fit_and_numbers_match(browser, base):
    a = _open(browser, base + "/?example=beam")
    _say(a, "가운데에 2000N을 걸어줘")
    _set_cam(a, SAVED_CAM)
    before = a.evaluate(CAM_JS)
    sid = _save(a)
    b = _open(browser, f"{base}/?session={sid}")
    _restored(b)
    after = b.evaluate(CAM_JS)
    assert after == before, (before, after)                                                            # 카메라·표시 크기·배율·색 범위 수치가 저장 전과 같다
    assert b.evaluate("window.__phys.contract().view.cam_restore") == "saved"
    assert _computes(b) == [] and a.errs == [] and b.errs == []


def test_legacy_session_without_camera_uses_explicit_default_fit(browser, base):
    a = _open(browser, base + "/?example=beam")
    _say(a, "가운데에 2000N을 걸어줘")
    sid = _save(a)
    legacy = a.evaluate("""async sid=>{const j=await (await fetch('/api/session?id='+sid)).json();const st=j.state;delete st.view.cam;
      const r=await fetch('/api/session',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({state:{kind:st.kind,params:st.params,messages:st.messages,view:st.view,result_refs:st.result_refs,sources:st.sources,history:st.history}})});return (await r.json()).id}""", sid)
    b = _open(browser, f"{base}/?session={legacy}")
    _restored(b)
    fresh = _open(browser, base + "/?example=beam")
    default_cam = fresh.evaluate("JSON.parse(JSON.stringify(window.__phys.V1.cam))")
    cam = b.evaluate("JSON.parse(JSON.stringify(window.__phys.V1.cam))")
    assert b.evaluate("window.__phys.contract().view.cam_restore") == "default-fit"
    assert _near([cam["az"], cam["el"], cam["dist"]], [default_cam["az"], default_cam["el"], default_cam["dist"]], 1e-6)   # 같은 크기 화면의 기본 맞춤과 같다
    assert "기본 시점" in b.inner_text("#msgs")                                                        # 안내가 최종 상태(기본 맞춤)와 일치한다
    assert _computes(b) == []


def test_user_rotation_while_restore_is_still_settling_is_kept(browser, base):
    a = _open(browser, base + "/?example=beam")
    _say(a, "가운데에 2000N을 걸어줘")
    _set_cam(a, SAVED_CAM)
    sid = _save(a)
    b = browser.new_page(viewport={"width": 1440, "height": 960})
    b.errs = []
    b.on("pageerror", lambda e: b.errs.append(str(e)))
    # 복원의 마지막 단계(예약된 맞춤을 기다리는 구간)를 길게 만들어, 그 사이 사용자가 돌리는 상황을 재현한다
    b.add_init_script("window.__slowRaf=true;{const r=window.requestAnimationFrame.bind(window);window.requestAnimationFrame=cb=>window.__slowRaf?setTimeout(()=>r(cb),600):r(cb)}")
    b.goto(f"{base}/?session={sid}")
    b.wait_for_function("window.__phys && window.__phys.S.data && window.__phys.S.fromSaved === true", timeout=30000, polling=30)
    box = b.locator("#cv").bounding_box()
    b.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    b.mouse.down()
    b.mouse.move(box["x"] + box["width"] / 2 + 140, box["y"] + box["height"] / 2 + 40, steps=6)
    b.mouse.up()
    b.wait_for_timeout(60)
    user_cam = b.evaluate("JSON.parse(JSON.stringify(window.__phys.V1.cam))")
    assert abs(user_cam["az"] - SAVED_CAM["az"]) > 1e-3 or abs(user_cam["el"] - SAVED_CAM["el"]) > 1e-3
    b.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=30000, polling=50)
    b.evaluate("window.__slowRaf=false")
    b.wait_for_timeout(1500)
    final = b.evaluate("JSON.parse(JSON.stringify(window.__phys.V1.cam))")
    assert b.evaluate("window.__phys.contract().view.cam_restore") == "user"
    assert _near([final["az"], final["el"], final["dist"]], [user_cam["az"], user_cam["el"], user_cam["dist"]], 1e-9)       # 저장된 카메라가 사용자의 조작을 덮지 않았다
    assert abs(final["az"] - SAVED_CAM["az"]) > 1e-3 or abs(final["el"] - SAVED_CAM["el"]) > 1e-3
    assert _computes(b) == [] and b.errs == []


def test_late_response_of_other_project_does_not_overwrite_current_one(browser, base):
    a = _open(browser, base + "/?example=beam")
    _say(a, "가운데에 2000N을 걸어줘")
    sid_a = _save(a)
    a2 = _open(browser, base + "/?example=beam")                                                                    # 다른 프로젝트: 다른 창에서 따로 만든다
    _say(a2, "가운데에 9000N을 걸어줘")
    sid_b = _save(a2)
    assert sid_a != sid_b
    p = _open(browser, base + "/?example=beam")
    held = []
    p.route(f"**/api/session?id={sid_a}", lambda r: held.append(r))                                   # A의 응답을 늦춘다
    p.evaluate("sid=>{window.__late=window.__phys.restoreSession(sid)}", sid_a)
    p.evaluate("sid=>window.__phys.restoreSession(sid)", sid_b)                                       # 그 사이 B를 연다
    p.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=30000)
    for _ in range(50):
        if held:
            break
        p.wait_for_timeout(100)
    assert held
    held[0].continue_()
    p.wait_for_timeout(1500)
    st = p.evaluate("(()=>{const q=window.__phys,l=q.S.data.geometry.parts.find(x=>x&&x.kind==='load');return {sid:q.CH.sid,load:l.magnitude_N,url:location.search}})()")
    assert st["sid"] == sid_b and st["load"] == 9000 and sid_b in st["url"]                           # 늦게 온 A 응답은 버려졌다
    assert "2000" not in p.evaluate("document.getElementById('legend') ? document.getElementById('legend').innerText : ''")
    assert p.errs == []


@pytest.mark.parametrize("src,target", [("beam", "heat"), ("beam", "beam"), ("heat", "beam")])
def test_user_kind_switch_while_restore_is_pending_is_not_overwritten(browser, base, src, target):
    """복원 응답을 붙잡아 둔 사이 사용자가 보/열 버튼을 눌렀다(보 복원 대기 중 열 전환 · 열 복원 대기 중 보 전환 · 같은 종류 다시 누름).
    늦게 온 복원 응답이 사용자의 전환(화면·세션 ID)을 덮지 않아야 하고, 이후 저장 응답 처리는 정상이다."""
    a = _open(browser, base + "/?example=beam")
    if src == "beam":
        _say(a, "가운데에 2000N을 걸어줘")
    else:
        _heat_scenario(a, "field", "mid")
    sid = _save(a)
    p = _open(browser, base + "/?example=beam")
    held = []
    p.route(f"**/api/session?id={sid}", lambda r: held.append(r))
    p.evaluate("sid=>{window.__late=window.__phys.restoreSession(sid)}", sid)
    for _ in range(50):
        if held:
            break
        p.wait_for_timeout(100)
    assert held
    p.click(f"#cases button[data-kind={target}]")                                                      # 사용자가 직접 전환
    p.wait_for_function("t=>window.__phys.S.kind===t && window.__phys.ready===true", arg=target, timeout=30000)
    sid_before = p.evaluate("window.__phys.CH.sid")
    held[0].continue_()
    p.wait_for_timeout(2000)
    st = p.evaluate("(()=>{const q=window.__phys;return {kind:q.S.kind,sid:q.CH.sid,msgs:document.getElementById('msgs').innerText}})()")
    assert st["kind"] == target and st["sid"] == sid_before                                            # 복원이 화면·세션 ID를 덮지 않았다
    assert "복원했습니다" not in st["msgs"]
    p.evaluate("window.__phys.saveSession()")                                                          # 저장 응답은 정상 처리
    p.wait_for_function("document.getElementById('sessid').dataset.state==='saved'", timeout=15000)
    assert p.errs == []


def test_save_in_flight_when_user_switches_kind_is_applied_and_current_screen_is_saved_too(browser, base):
    """저장 요청이 진행 중일 때 사용자가 열로 전환: 저장 응답(개정·세션 ID)은 정상 반영, 저장 상태가 열 화면의 것으로 잘못 표시되지 않도록
    지금 화면(열)을 한 번 더 저장한 뒤에만 '저장됨'이 된다."""
    p = _open(browser, base + "/?example=beam")
    _say(p, "가운데에 2000N을 걸어줘")
    held = []
    p.route("**/api/session", lambda r: held.append(r) if r.request.method == "POST" and not held else r.continue_())   # 첫 저장 요청만 붙잡는다
    p.evaluate("window.__phys.saveSession()")
    for _ in range(50):
        if held:
            break
        p.wait_for_timeout(100)
    assert held
    p.click("#cases button[data-kind=heat]")
    p.wait_for_function("window.__phys.S.kind==='heat' && window.__phys.ready===true", timeout=30000)
    assert p.evaluate("document.getElementById('sessid').dataset.state") == "saving"                   # 아직 저장됨으로 보이지 않는다
    held[0].continue_()
    p.wait_for_function("document.getElementById('sessid').dataset.state==='saved'", timeout=30000)
    info = p.evaluate("(async()=>{const q=window.__phys,sid=q.CH.sid;const j=await (await fetch('/api/session?id='+sid)).json();return {sid,rev:q.CH.rev,srvRev:j.revision,kind:j.state.kind,screen:q.S.kind}})()")
    assert info["screen"] == "heat" and info["kind"] == "heat"                                          # 마지막 저장본은 지금 화면
    assert info["rev"] == info["srvRev"] >= 2                                                           # 첫 저장 응답의 개정을 잃지 않고 이어서 저장
    assert p.errs == []


def _heat_scenario(pg, tab, frame):
    pg.evaluate("window.__phys.setKind('heat')")
    pg.wait_for_function("window.__phys.S.kind === 'heat' && window.__phys.ready === true", timeout=30000)
    if tab == "compare":
        pg.evaluate("window.__phys.S.B.material = 'aluminum'")
        pg.evaluate("document.querySelector('#tabs button[data-tab=compare]').click()")
        pg.wait_for_function("!!window.__phys.S.dataB", timeout=30000)
    n = pg.evaluate("window.__phys.S.data.time.times.length - 1")
    f = {"first": 0, "mid": n // 2, "last": n}[frame]
    pg.evaluate("f=>{const e=document.getElementById('seek');e.value=f;e.dispatchEvent(new Event('input'))}", f)
    pg.wait_for_function("f=>window.__phys.S.frame===f", arg=f, timeout=10000)


@pytest.mark.parametrize("tab,frame", [("compare", "mid"), ("field", "last"), ("field", "first"), ("compare", "last")])
def test_heat_restore_keeps_color_range_playback_position_and_camera(browser, base, tab, frame):
    a = _open(browser, base + "/?example=beam")
    _heat_scenario(a, tab, frame)
    _set_cam(a, {"az": -1.1, "el": 0.5, "dist": 410.0, "fov": 0.62, "t": [50.0, 10.0, 25.0]})
    before = a.evaluate(CAM_JS)
    snap = a.evaluate("(()=>{const q=window.__phys;return {frame:q.S.frame,tab:q.S.tab,seek:document.getElementById('seek').value,tread:document.getElementById('tread').textContent,note:document.getElementById('lgnote').textContent,res:q.contract().work.result}})()")
    sid = _save(a)
    b = _open(browser, f"{base}/?session={sid}", diag=True)
    _restored(b)
    after = b.evaluate(CAM_JS)
    events = b.evaluate("window.__diag||[]")
    snap2 = b.evaluate("(()=>{const q=window.__phys;return {frame:q.S.frame,tab:q.S.tab,seek:document.getElementById('seek').value,tread:document.getElementById('tread').textContent,note:document.getElementById('lgnote').textContent,res:q.contract().work.result}})()")
    assert after["lo"] == before["lo"] and after["hi"] == before["hi"], (before, after)                  # 색 범위(범례 값)
    assert after["cam"] == before["cam"] and (after["cw"], after["ch"]) == (before["cw"], before["ch"]), ("CAMDIAG", before["cam"], after["cam"], events)   # 카메라·표시 크기(실패하면 호출 순서를 함께 남긴다)
    assert snap2["frame"] == snap["frame"] and snap2["seek"] == snap["seek"] and snap2["tread"] == snap["tread"] and snap2["tab"] == snap["tab"] and snap2["note"] == snap["note"]   # 재생 위치·시각 표기·범례 설명
    assert snap2["res"]["result_id"] == snap["res"]["result_id"] and snap2["res"]["sha256"] == snap["res"]["sha256"] and snap2["res"]["state"] == "restored"
    assert _computes(b) == [] and a.errs == [] and b.errs == []


# ---- v2.3 W3: 복원 경합을 시간 대기가 아니라 이벤트 순서로 고정한다 ----
def _drag(pg, dx=140, dy=40):
    box = pg.locator("#cv").bounding_box()
    pg.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    pg.mouse.down()
    pg.mouse.move(box["x"] + box["width"] / 2 + dx, box["y"] + box["height"] / 2 + dy, steps=6)
    pg.mouse.up()


def _saved_session(browser, base):
    a = _open(browser, base + "/?example=beam")
    _say(a, "가운데에 2000N을 걸어줘")
    _set_cam(a, SAVED_CAM)
    return _save(a)


def _cam(pg):
    return pg.evaluate("JSON.parse(JSON.stringify(window.__phys.V1.cam))")


def _gated_restore(browser, base, sid):
    """복원이 카메라 단계 앞에서 멈추도록 열어 둔다(화면은 이미 그려져 있어 사용자가 돌릴 수 있다)."""
    b = browser.new_page(viewport={"width": 1440, "height": 960})
    b.errs = []
    b.on("pageerror", lambda e: b.errs.append(str(e)))
    b.add_init_script("window.__restoreGate=new Promise(r=>{window.__openRestoreGate=r})")
    b.goto(f"{base}/?session={sid}")
    b.wait_for_function("window.__phys && window.__phys.S.data && window.__phys.S.fromSaved === true", timeout=30000, polling=30)
    assert not b.evaluate("document.getElementById('msgs').innerText.includes('복원했습니다')")      # 아직 복원이 끝나지 않았다
    return b


def test_user_rotation_while_the_restore_is_held_before_the_camera_step_is_kept_when_it_resumes(browser, base):
    """복원 지연 → 사용자 회전 → 늦은 복원 도착. 저장된 카메라가 사용자의 조작을 덮지 않는다(시간 대기 없이 순서를 고정)."""
    sid = _saved_session(browser, base)
    b = _gated_restore(browser, base, sid)
    before = _cam(b)
    _drag(b)
    user_cam = _cam(b)
    assert abs(user_cam["az"] - before["az"]) > 1e-3 or abs(user_cam["el"] - before["el"]) > 1e-3
    assert not b.evaluate("document.getElementById('msgs').innerText.includes('복원했습니다')")      # 회전은 복원이 끝나기 전에 일어났다
    b.evaluate("window.__openRestoreGate()")
    b.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=30000, polling=50)
    b.wait_for_timeout(800)
    final = _cam(b)
    assert b.evaluate("window.__phys.contract().view.cam_restore") == "user"
    assert _near([final["az"], final["el"], final["dist"]], [user_cam["az"], user_cam["el"], user_cam["dist"]], 1e-9)
    assert abs(final["az"] - SAVED_CAM["az"]) > 1e-3 or abs(final["el"] - SAVED_CAM["el"]) > 1e-3
    assert _computes(b) == [] and b.errs == []


def test_without_user_input_the_held_restore_restores_the_saved_camera(browser, base):
    """같은 지연 순서에서 사용자가 아무것도 하지 않으면 저장된 카메라가 정상 복원된다."""
    sid = _saved_session(browser, base)
    b = _gated_restore(browser, base, sid)
    b.evaluate("window.__openRestoreGate()")
    b.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=30000, polling=50)
    b.wait_for_timeout(900)
    final = _cam(b)
    assert b.evaluate("window.__phys.contract().view.cam_restore") == "saved"
    assert _near([final["az"], final["el"], final["dist"]], [SAVED_CAM["az"], SAVED_CAM["el"], SAVED_CAM["dist"]], 1e-6)
    assert _computes(b) == [] and b.errs == []


def test_rotation_after_the_restore_finished_is_not_reverted_and_is_not_reported_as_a_restore_conflict(browser, base):
    """복원이 끝난 뒤의 회전은 그대로 남는다(복원 상태 표시는 saved 그대로, 사용자 회전은 되돌려지지 않는다)."""
    sid = _saved_session(browser, base)
    b = _open(browser, f"{base}/?session={sid}")
    _restored(b)
    assert b.evaluate("window.__phys.contract().view.cam_restore") == "saved"
    _drag(b)
    b.wait_for_timeout(500)
    final = _cam(b)
    assert abs(final["az"] - SAVED_CAM["az"]) > 1e-3 or abs(final["el"] - SAVED_CAM["el"]) > 1e-3
    assert _computes(b) == [] and b.errs == []


# ---- v2.9.1: 카메라 복원 간헐 실패의 가설을 결정적으로 재현한다 ----
# 가설: rsFrames는 프레임 3개를 기다리다 400ms 뒤 타임아웃으로 끝낸다. 프레임이 느리면 저장 카메라를 먼저 적용하고,
# 그 뒤에 setTab이 예약해 둔 자동 맞춤(fit)이 도착해 기본 시점으로 덮어쓴다(CI 실패 값: dist 195.05, t [50,5,30] = 기본 맞춤).
_SLOW_RAF = """()=>{window.__rafPending=0;const r=window.requestAnimationFrame.bind(window);
 window.requestAnimationFrame=cb=>{window.__rafPending++;return setTimeout(()=>{window.__rafPending--;r(cb)},%d)}}"""


@pytest.mark.parametrize("delay_ms", [450])
def test_restore_keeps_saved_camera_when_frames_are_slower_than_the_restore_wait(browser, base, delay_ms):
    a = _open(browser, base + "/?example=beam")
    _heat_scenario(a, "field", "last")
    _set_cam(a, {"az": -1.1, "el": 0.5, "dist": 410.0, "fov": 0.62, "t": [50.0, 10.0, 25.0]})
    before = a.evaluate(CAM_JS)
    sid = _save(a)
    b = browser.new_page(viewport={"width": 1440, "height": 960})
    b.errs = []
    b.on("pageerror", lambda e: b.errs.append(str(e)))
    b.add_init_script("(" + (_SLOW_RAF % delay_ms) + ")()")                                       # 모든 프레임 예약을 늦춘다
    b.goto(f"{base}/?session={sid}")
    b.wait_for_function("window.__phys && window.__phys.ready === true", timeout=30000)
    b.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=60000)
    b.evaluate("new Promise(r=>{let n=0;const f=()=>{if(++n>=4)r();else requestAnimationFrame(f)};requestAnimationFrame(f)})")   # 같은 지연의 프레임 4개가 지나면 그 전에 예약된 맞춤은 모두 실행됐다(고정 대기 아님)
    after = b.evaluate(CAM_JS)
    assert after["cam"] == before["cam"], (before["cam"], after["cam"])                          # 저장한 카메라가 늦은 자동 맞춤에 덮이지 않는다
    assert b.errs == []


def test_fit_button_pressed_after_a_slow_restore_still_fits(browser, base):
    """수정 범위 확인: 복원 전에 예약된 맞춤만 무효화되고, 복원 뒤 사용자가 누른 '맞춤'은 정상 동작한다."""
    a = _open(browser, base + "/?example=beam")
    _heat_scenario(a, "field", "last")
    _set_cam(a, {"az": -1.1, "el": 0.5, "dist": 410.0, "fov": 0.62, "t": [50.0, 10.0, 25.0]})
    sid = _save(a)
    b = browser.new_page(viewport={"width": 1440, "height": 960})
    b.add_init_script("(" + (_SLOW_RAF % 450) + ")()")
    b.goto(f"{base}/?session={sid}")
    b.wait_for_function("window.__phys && window.__phys.ready === true", timeout=30000)
    b.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=60000)
    b.evaluate("new Promise(r=>{let n=0;const f=()=>{if(++n>=4)r();else requestAnimationFrame(f)};requestAnimationFrame(f)})")
    assert b.evaluate(CAM_JS)["cam"]["dist"] == 410
    b.click("#fitbtn")
    b.wait_for_function("(()=>{const c=window.__phys.V1.cam;return Math.abs(c.dist-410)>1})()", timeout=10000)   # 맞춤이 실제로 카메라를 바꿨다
    assert abs(b.evaluate(CAM_JS)["cam"]["dist"] - 195.05) < 1


# ---- v2.9.1 추적: 자동 맞춤 예약·복원 카메라 적용·예약 작업 실행 시도의 시각 순서를 시험 계측으로 기록한다(운영 화면에는 계측 없음) ----
_TRACE_JS = """()=>{const t0=performance.now(),ev=window.__ev=[],lg=(n,x)=>ev.push({ms:Math.round(performance.now()-t0),ev:n,...x});
 const raf=window.requestAnimationFrame.bind(window);
 window.requestAnimationFrame=cb=>{const src=String(cb),isFit=src.includes('fitTk'),S=window.__phys&&window.__phys.S;
  if(isFit)lg('fit-scheduled',{fitTk:S&&S.fitTk,cause:'setTab'});
  return setTimeout(()=>{if(isFit)lg('fit-task-attempt',{scheduled_tk:'(closure)',current_tk:S&&S.fitTk});raf(cb)},%d)};
 const iv=setInterval(()=>{const P=window.__phys;if(!P||!P.V1||P.__tr)return;P.__tr=1;clearInterval(iv);
  const S=P.S,V=P.V1,f=V.fit.bind(V);let tk=S.fitTk,cr=S.camRestore;
  V.fit=function(bb){lg('V1.fit-called',{fitTk:S.fitTk,dist_before:+V.cam.dist.toFixed(2)});const r=f(bb);lg('V1.fit-done',{dist_after:+V.cam.dist.toFixed(2)});return r};
  Object.defineProperty(S,'fitTk',{get(){return tk},set(v){lg('fitTk-change',{from:tk,to:v});tk=v}});
  Object.defineProperty(S,'camRestore',{get(){return cr},set(v){lg('camRestore',{value:v,dist:+V.cam.dist.toFixed(2),t:V.cam.t.map(x=>+x.toFixed(1)),fitTk:tk});cr=v}})},5);
 window.__lg=lg}"""


def _trace_page(browser, base, sid, delay=450):
    b = browser.new_page(viewport={"width": 1440, "height": 960})
    b.add_init_script("(" + (_TRACE_JS % delay) + ")()")
    b.goto(f"{base}/?session={sid}")
    b.wait_for_function("window.__phys && window.__phys.ready === true", timeout=30000)
    b.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=60000)
    b.evaluate("new Promise(r=>{let n=0;const f=()=>{if(++n>=4)r();else requestAnimationFrame(f)};requestAnimationFrame(f)})")
    return b


def test_trace_orders_stale_fit_after_the_restore_camera_and_ignores_it(browser, base):
    a = _open(browser, base + "/?example=beam")
    _heat_scenario(a, "field", "last")
    _set_cam(a, {"az": -1.1, "el": 0.5, "dist": 410.0, "fov": 0.62, "t": [50.0, 10.0, 25.0]})
    sid = _save(a)
    b = _trace_page(browser, base, sid)
    ev = b.evaluate("window.__ev")
    print("TRACE_RESTORE", json.dumps(ev, ensure_ascii=False))
    names = [e["ev"] for e in ev]
    assert names, "계측 이벤트가 비어 있다(후크가 호출 경로에 붙지 않음)"
    assert "fit-scheduled" in names and "camRestore" in names and "fit-task-attempt" in names
    cam_i = next(i for i, e in enumerate(ev) if e["ev"] == "camRestore" and e["value"] == "saved")
    sched = [i for i, e in enumerate(ev) if e["ev"] == "fit-scheduled"]
    assert sched and min(sched) < cam_i                                                          # 맞춤은 복원 카메라 적용보다 먼저 예약됐다
    late = [e for e in ev[cam_i:] if e["ev"] == "fit-task-attempt"]
    assert late, "예약 작업이 복원 카메라 적용 뒤에 실행을 시도하지 않았다(지연 조건 미충족)"
    assert not [e for e in ev[cam_i:] if e["ev"] == "V1.fit-called"]                           # 오래된 맞춤은 실행되어도 V1.fit을 부르지 않는다
    assert b.evaluate(CAM_JS)["cam"]["dist"] == 410


def test_trace_user_fit_button_after_restore_is_applied_after_the_stale_task(browser, base):
    a = _open(browser, base + "/?example=beam")
    _heat_scenario(a, "field", "last")
    _set_cam(a, {"az": -1.1, "el": 0.5, "dist": 410.0, "fov": 0.62, "t": [50.0, 10.0, 25.0]})
    sid = _save(a)
    b = _trace_page(browser, base, sid)
    b.evaluate("window.__lg('user-fit-click',{})")
    b.click("#fitbtn")
    b.wait_for_function("window.__ev.some(e=>e.ev==='V1.fit-done')", timeout=10000)
    ev = b.evaluate("window.__ev")
    print("TRACE_FITBTN", json.dumps(ev[-4:], ensure_ascii=False))
    u = next(i for i, e in enumerate(ev) if e["ev"] == "user-fit-click")
    assert [e["ev"] for e in ev[u:]][:3] == ["user-fit-click", "V1.fit-called", "V1.fit-done"]
    assert abs(ev[u + 2]["dist_after"] - 195.05) < 1

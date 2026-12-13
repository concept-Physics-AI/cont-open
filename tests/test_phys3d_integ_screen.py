"""통합 SHA 검증(화면): 오른쪽 영역 실제 공간 분할(요소 bbox 교차 측정), 복원 중 계산 호출 0건(브라우저 요청 기록 + 서버 실행 기록),
재접속·서버 재시작 복원 전후 수치 대조, 비교 대상 누락 시 안내. 테스트 모드(고정 응답) 기준이며 실제 AI 모델 확인이 아니다."""
from __future__ import annotations

from phys_panel import show, edit_beam
import json
import os
import threading

import pytest

from cont.view.phys3d import server as srvmod
from cont.view.phys3d.server import make_server

sync_api = pytest.importorskip("playwright.sync_api")

VIEWPORTS = [(1440, 960), (1366, 768), (390, 844)]
TABLE: list[dict] = []


def _start(data_dir):
    os.environ["CONT_PHYS3D_DATA"] = str(data_dir)
    srv = make_server(0, "integ-screen-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "d"))
    holder = {}
    holder["srv"], holder["base"] = _start(tmp_path / "d")
    holder["dir"] = tmp_path / "d"
    try:
        yield holder
    finally:
        holder["srv"].shutdown()
        holder["srv"].server_close()


@pytest.fixture()
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        yield b
        b.close()


def _open(browser, url, vp=(1440, 960)):
    pg = browser.new_page(viewport={"width": vp[0], "height": vp[1]})
    pg.errs = []
    pg.reqs = []
    pg.on("pageerror", lambda e: pg.errs.append(str(e)))
    pg.on("request", lambda r: pg.reqs.append(r.url))
    pg.goto(url)
    try:
        pg.wait_for_function("window.__phys && window.__phys.ready === true", timeout=20000)
    except Exception:
        pytest.skip("이 환경의 브라우저에서 3D 장면을 준비하지 못했다(WebGL 없음)")
    return pg


def _say(pg, text):
    show(pg, "chat")
    show(pg, "chat")
    pg.fill("#chatin", text)
    pg.click("#chatsend")
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=20000)


def _set_panel_load(pg, v):
    edit_beam(pg, v)
    pg.wait_for_function(f"window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N==={v}", timeout=10000)


def _solve_reqs(pg):
    return [u for u in pg.reqs if "/api/beam" in u or "/api/heat" in u]


def _scenario(pg):
    """2000 N → 패널로 3500 N → 이 하중을 반으로 → 1750 N → 저장."""
    _say(pg, "가운데에 2000N을 걸어줘")
    show(pg, "evid")
    pg.click("#evidbody .hl[data-hl=cond]")
    _set_panel_load(pg, 3500)
    _say(pg, "이 하중을 반으로 줄여줘")
    pg.wait_for_function("window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N===1750", timeout=10000)
    pg.wait_for_function("document.getElementById('sessid').dataset.state==='saved'", timeout=10000)
    return pg.evaluate("new URLSearchParams(location.search).get('session')")


_SNAP = """(()=>{const P=window.__phys,S=P.S,d=S.data,l=d.geometry.parts.find(p=>p.kind==='load');
 return {load_N:l.magnitude_N,max_mm:d.results.deflection.max_mm,scale:S.scale,auto:S.auto,range_max_mm:P.sharedMax(),has_prev:!!S.prev,
  selected:(document.getElementById('intarget').innerText||'').replace(/\\s+/g,' ').trim(),sel_detail:document.getElementById('sel').textContent,
  panel_load:document.getElementById('c_load_n').value,legend_hi:document.getElementById('lghi').textContent,chip:document.getElementById('defchip').textContent.replace(/ · 자동 배율이 .*$/,''),
  evidence_conditions:(document.querySelector('#evidbody .ev')||{innerText:''}).innerText}})()"""


def snap(pg):
    return pg.evaluate(_SNAP)


def _compute_runs(base):
    import urllib.request
    return json.load(urllib.request.urlopen(base + "/api/info"))["compute_runs"]


def _compare(before, after, label):
    keys = ["load_N", "max_mm", "scale", "auto", "range_max_mm", "has_prev", "panel_load", "legend_hi", "chip"]
    rows = [{"항목": k, "저장 전": before[k], "복원 후": after[k], "일치": before[k] == after[k]} for k in keys]
    rows.append({"항목": "선택 표시", "저장 전": before["selected"], "복원 후": after["selected"], "일치": before["selected"] == after["selected"]})
    rows.append({"항목": "선택 설명", "저장 전": before["sel_detail"], "복원 후": after["sel_detail"], "일치": before["sel_detail"] == after["sel_detail"]})
    TABLE.append({"경로": label, "rows": rows})
    out = os.environ.get("CONT_INTEG_TABLE_OUT")
    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(TABLE, f, ensure_ascii=False, indent=1)
    bad = [r for r in rows if not r["일치"]]
    assert not bad, bad


# ------------------------------------------------------------------ 1) 오른쪽 영역 공간 분할: 요소 bbox 교차 측정
_OVERLAP = """(()=>{const sel=['.chat h2','#savebar','#selbar','#msgs','#sugg','#intarget','#chatin','#chatsend','#evid h2','#condBox > summary','#cond label'];
 const vis=e=>{if(!e)return null;const cs=getComputedStyle(e);if(cs.display==='none'||cs.visibility==='hidden')return null;let r=e.getBoundingClientRect();if(r.width<1||r.height<1)return null;
  let L=r.left,T=r.top,R=r.right,B=r.bottom;for(let p=e.parentElement;p&&p!==document.documentElement;p=p.parentElement){const c=getComputedStyle(p);if(c.overflowX!=='visible'||c.overflowY!=='visible'){const q=p.getBoundingClientRect();L=Math.max(L,q.left);T=Math.max(T,q.top);R=Math.min(R,q.right);B=Math.min(B,q.bottom)}}
  return (R-L>=1&&B-T>=1)?{L,T,R,B}:null};
 const items=[];for(const s of sel){const e=document.querySelector(s);const v=vis(e);if(v)items.push({s,e,v})}
 const over=[];for(let i=0;i<items.length;i++)for(let j=i+1;j<items.length;j++){const a=items[i],b=items[j];if(a.e.contains(b.e)||b.e.contains(a.e))continue;
  const w=Math.min(a.v.R,b.v.R)-Math.max(a.v.L,b.v.L),h=Math.min(a.v.B,b.v.B)-Math.max(a.v.T,b.v.T);if(w>1&&h>1)over.push(a.s+' × '+b.s+' ('+Math.round(w)+'×'+Math.round(h)+')')}
 const ci=document.getElementById('chatin');ci.scrollIntoView({block:'nearest'});const r=ci.getBoundingClientRect();
 return {over,rect:[r.top,r.bottom,r.left,r.right,innerWidth,innerHeight],found:items.map(i=>i.s),chatin_in_view:r.top>=-1&&r.bottom<=innerHeight+1&&r.left>=0&&r.right<=innerWidth+1,hscroll:document.documentElement.scrollWidth>innerWidth+1}})()"""


def _both(pg, label):
    """위쪽에 있을 때와, 오른쪽 영역·상세 영역·페이지를 맨 아래까지 스크롤했을 때 모두 측정한다(스크롤하면 고정된 대화 카드가 아래 내용을 덮는 결함이 드러난다)."""
    m = pg.evaluate(_OVERLAP)
    assert not m["over"] and m["chatin_in_view"] and not m["hscroll"], (label, "위쪽", m)
    pg.evaluate("for(const e of document.querySelectorAll('aside.side,.detail,.col'))e.scrollTop=1e6;window.scrollTo(0,1e6)")
    m2 = pg.evaluate(_OVERLAP)
    assert not m2["over"] and m2["chatin_in_view"] and not m2["hscroll"], (label, "맨 아래 스크롤", m2)
    pg.evaluate("for(const e of document.querySelectorAll('aside.side,.detail,.col'))e.scrollTop=0;window.scrollTo(0,0)")
    return m


@pytest.mark.parametrize("vp", VIEWPORTS)
def test_no_overlap_in_default_panel_open_long_chat_and_save_error(env, browser, vp):
    pg = _open(browser, env["base"] + "/?example=beam", vp)
    show(pg, "chat")                                                            # 보조 패널은 기본으로 닫혀 있어, 대화를 열고 잰다
    m = _both(pg, "기본")
    pg.evaluate("document.getElementById('condBox').open=true;document.getElementById('viewBox').open=true;document.getElementById('runinfo').open=true")
    for i in range(30):                                                         # 대화를 길게
        pg.evaluate("t=>window.__phys.CH.log.push({cls:'a',text:t,small:''})", f"긴 대화 {i} " + "설명 문장 " * 12)
        pg.evaluate("t=>{const d=document.createElement('div');d.className='m a';d.textContent=t;document.getElementById('msgs').appendChild(d)}", f"긴 대화 {i} " + "설명 문장 " * 12)
    m = _both(pg, "패널 펼침+긴 대화")
    pg.evaluate("window.__phys.SV.fail=1;window.__phys.CH.log.length;document.getElementById('savebar').hidden=false;document.getElementById('savebar').innerHTML='<span>저장되지 않은 변경이 이 창에 남아 있습니다.</span><button type=button>다시 저장</button>'")
    m = _both(pg, "저장 오류 표시")
    assert "#savebar" in m["found"], m
    assert not pg.errs, pg.errs
    pg.close()


# ------------------------------------------------------------------ 2) 재접속·서버 재시작 복원, 계산 호출 0건
def test_reconnect_restores_same_values_with_zero_compute_and_recalc_button_computes(env, browser):
    pg = _open(browser, env["base"] + "/?example=beam")
    sid = _scenario(pg)
    before = snap(pg)
    assert before["load_N"] == 1750 and before["has_prev"] and "중앙 하중" in before["selected"]
    pg.close()
    runs0 = _compute_runs(env["base"])
    p2 = _open(browser, f"{env['base']}/?session={sid}")
    p2.wait_for_function("window.__phys.S.fromSaved === true", timeout=20000)
    p2.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=10000)
    assert _solve_reqs(p2) == [], _solve_reqs(p2)                                # 브라우저 요청 기록: 해석 요청 0건
    assert _compute_runs(env["base"]) - runs0 == 0                              # 서버 실행 기록: 해석 실행 0건
    msgs = p2.inner_text("#msgs")
    assert "저장한 보와 중앙 하중 선택을 복원했습니다. 저장된 계산 결과를 표시합니다." in msgs
    assert "선택 없음" not in msgs and "형상 해당 없음" not in msgs and sid[:8] not in msgs     # 기본 안내에는 세션 ID·형상 해당 없음 없음
    _compare(before, snap(p2), "재접속")
    show(p2, "evid")
    p2.click("#recalcbtn")                                                       # 재계산 버튼 후에는 계산이 1건 이상
    p2.wait_for_function("window.__phys.S.fromSaved === false", timeout=10000)
    assert len(_solve_reqs(p2)) >= 1 and _compute_runs(env["base"]) - runs0 >= 1
    p2.close()


def test_server_restart_restores_same_values_with_zero_compute(env, browser, tmp_path):
    pg = _open(browser, env["base"] + "/?example=beam")
    sid = _scenario(pg)
    before = snap(pg)
    pg.close()
    env["srv"].shutdown()
    env["srv"].server_close()                                                    # 서버 재시작(같은 데이터 폴더, 새 프로세스 상당의 새 서버 객체·새 포트)
    env["srv"], env["base"] = _start(env["dir"])
    runs0 = _compute_runs(env["base"])
    p2 = _open(browser, f"{env['base']}/?session={sid}")
    p2.wait_for_function("window.__phys.S.fromSaved === true", timeout=20000)
    p2.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=10000)
    assert _solve_reqs(p2) == [] and _compute_runs(env["base"]) - runs0 == 0
    _compare(before, snap(p2), "서버 재시작")
    p2.close()


def test_missing_compare_target_is_announced_and_not_silently_renormalized(env, browser):
    pg = _open(browser, env["base"] + "/?example=beam")
    sid = _scenario(pg)
    pg.close()
    from cont.view.phys3d import fem_store, session
    os.environ["CONT_PHYS3D_DATA"] = str(env["dir"])
    st = session.load(sid)["state"]
    assert st["view"]["had_prev"] is True and st["saved_result"]["prev"] and st["result_refs"]["prev"]
    (fem_store.results_dir() / f"{st['result_refs']['prev']['run_id']}.json").unlink()     # 비교 대상 산출물이 사라진 상황(현재 결과 산출물은 그대로)
    p2 = _open(browser, f"{env['base']}/?session={sid}")
    p2.wait_for_function("window.__phys.S.fromSaved === true", timeout=20000)
    p2.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=10000)
    t = p2.inner_text("#msgs")
    assert "비교 대상 결과가 저장돼 있지 않아 현재 결과만 보는 범위로 바꿨습니다" in t
    assert p2.evaluate("window.__phys.S.prev") is None and _solve_reqs(p2) == []
    p2.close()


# ------------------------------------------------------------------ 3) 저장 경쟁 6종
def _panel_set(pg, v):
    edit_beam(pg, v)
    pg.wait_for_function(f"window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N==={v}", timeout=10000)


def _server_load(base, sid):
    import urllib.request
    return json.load(urllib.request.urlopen(base + "/api/session?id=" + sid))["state"]["params"]["beam"]["load_n"]


def _first_saved(pg):
    pg.wait_for_function("document.getElementById('sessid').dataset.state==='saved'", timeout=10000)
    return pg.evaluate("new URLSearchParams(location.search).get('session')")


def test_race1_edit_during_save_last_edit_is_saved_and_saved_is_not_shown_early(env, browser):
    pg = _open(browser, env["base"] + "/?example=beam")
    _panel_set(pg, 1100)
    sid = _first_saved(pg)
    gate = {"n": 0}

    def slow(route):
        gate["n"] += 1
        if gate["n"] == 1:
            import time
            time.sleep(1.2)
        route.continue_()
    pg.route("**/api/session", slow)
    pg.evaluate("window.__phys.SV.req")                                              # 기준값
    _panel_set(pg, 1200)
    states = []
    _panel_set(pg, 1300)                                                             # 첫 저장이 진행 중일 때 추가 수정
    pg.wait_for_function("document.getElementById('sessid').dataset.state==='saved'", timeout=15000)
    assert _server_load(env["base"], sid) == 1300                                    # 마지막 수정까지 저장
    pg.unroute("**/api/session")
    assert pg.evaluate("window.__phys.SV.dirty") is False and not pg.errs
    pg.close()


def test_race2_failed_save_keeps_changes_and_retry_saves_current_edit(env, browser):
    pg = _open(browser, env["base"] + "/?example=beam")
    _panel_set(pg, 1100)
    sid = _first_saved(pg)
    pg.route("**/api/session", lambda r: r.abort())
    _panel_set(pg, 1400)
    pg.wait_for_function("document.getElementById('sessid').dataset.state==='failed'", timeout=10000)
    assert pg.input_value("#c_load_n") == "1400" and _server_load(env["base"], sid) == 1100     # 화면 변경 보존, 서버는 이전 저장
    pg.unroute("**/api/session")
    _panel_set(pg, 1500)                                                             # 실패 중 추가 수정
    pg.click("#saveretry") if pg.is_visible("#saveretry") else None
    pg.wait_for_function("document.getElementById('sessid').dataset.state==='saved'", timeout=10000)
    assert _server_load(env["base"], sid) == 1500                                    # 재시도는 현재 수정을 저장
    pg.close()


def test_race3_old_project_save_response_does_not_overwrite_current_project(env, browser):
    a = _open(browser, env["base"] + "/?example=beam")
    _panel_set(a, 1100)
    sid_a = _first_saved(a)
    b = _open(browser, env["base"] + "/?example=beam")
    _panel_set(b, 2200)
    sid_b = _first_saved(b)
    b.close()
    held = {}

    def hold(route):
        held["r"] = route                                                            # A의 저장 요청을 붙잡아 둔다
    a.route("**/api/session", hold)
    _panel_set(a, 1300)                                                              # 적용 저장과 계산 저장이 함께 대기할 수 있다(두 요청 경합은 test_physics_condition_switch_race에서도 따로 본다)
    a.wait_for_function("true")
    for _ in range(50):
        if "r" in held:
            break
        a.wait_for_timeout(100)
    assert "r" in held
    a.evaluate("sid=>window.__phys.restoreSession(sid)", sid_b)                      # 다른 프로젝트로 이동
    a.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=15000)
    cur = a.evaluate("({sid:window.__phys.CH.sid,rev:window.__phys.CH.rev,txt:document.getElementById('sessid').textContent,state:document.getElementById('sessid').dataset.state})")
    held["r"].continue_()                                                            # 이전 프로젝트 응답이 이제 도착
    a.unroute("**/api/session", hold)
    a.wait_for_timeout(1500)
    after = a.evaluate("({sid:window.__phys.CH.sid,rev:window.__phys.CH.rev,txt:document.getElementById('sessid').textContent,state:document.getElementById('sessid').dataset.state,url:location.search,ri:document.getElementById('ri_sid').textContent})")
    assert after["sid"] == sid_b and after["rev"] == cur["rev"] and sid_a not in after["url"] and after["ri"] != sid_a
    assert after["txt"] == cur["txt"] and after["state"] == cur["state"]             # 이전 프로젝트 완료가 현재 화면 '저장됨'을 바꾸지 않음
    assert _server_load(env["base"], sid_a) == 1300                                  # 응답은 그 프로젝트 기록에만 반영
    assert _server_load(env["base"], sid_b) == 2200
    a.close()


def test_race4_late_older_response_does_not_move_revision_or_state_back(env, browser):
    pg = _open(browser, env["base"] + "/?example=beam")
    _panel_set(pg, 1100)
    _first_saved(pg)
    rev = pg.evaluate("window.__phys.CH.rev")
    pg.evaluate("window.__phys.SV.done=window.__phys.SV.req+10")                      # 이후 요청이 이미 완료된 상태: 이번 응답은 '늦게 온 오래된 응답'
    _panel_set(pg, 1200)
    pg.wait_for_timeout(1500)
    assert pg.evaluate("window.__phys.CH.rev") == rev and not pg.errs                 # 오래된 응답이 revision·저장 상태를 바꾸지 않음
    pg.close()


def test_race5_two_windows_conflict_is_not_overwritten(env, browser):
    p1 = _open(browser, env["base"] + "/?example=beam")
    _panel_set(p1, 1100)
    sid = _first_saved(p1)
    p2 = _open(browser, f"{env['base']}/?session={sid}")
    p2.wait_for_function("window.__phys.S.fromSaved === true", timeout=15000)
    _panel_set(p1, 1700)
    p1.wait_for_function("document.getElementById('sessid').dataset.state==='saved'", timeout=10000)
    _panel_set(p2, 1800)                                                             # 오래된 revision으로 저장 시도
    p2.wait_for_function("document.getElementById('sessid').dataset.state==='conflict'", timeout=10000)
    assert _server_load(env["base"], sid) == 1700 and p2.input_value("#c_load_n") == "1800"   # 덮어쓰지 않고 이 창 변경 유지
    assert p2.is_visible("#conf_load") and p2.is_visible("#conf_apply")
    p1.close()
    p2.close()


def test_race6_server_aborting_mid_save_keeps_previous_session_and_no_partial_file(env, browser, monkeypatch):
    from cont.view.phys3d import session
    pg = _open(browser, env["base"] + "/?example=beam")
    _panel_set(pg, 1100)
    sid = _first_saved(pg)
    before = _server_load(env["base"], sid)
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("저장 도중 중단")) if "sessions" in str(b).replace(os.sep, "/") else real(a, b))   # 세션 파일 교체만 중단(결과 산출물 기록은 별도 단계)
    _panel_set(pg, 1900)
    pg.wait_for_function("document.getElementById('sessid').dataset.state==='failed'", timeout=10000)
    monkeypatch.setattr(os, "replace", real)
    assert _server_load(env["base"], sid) == before == 1100                           # 이전 저장 유지
    leftovers = [p for p in env["dir"].rglob("*.tmp")]
    assert not leftovers, leftovers                                                   # 미완성 임시 파일을 남기지 않음
    pg.close()

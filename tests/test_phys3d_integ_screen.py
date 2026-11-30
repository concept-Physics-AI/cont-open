"""통합 SHA 검증(화면): 오른쪽 영역 실제 공간 분할(요소 bbox 교차 측정), 복원 중 계산 호출 0건(브라우저 요청 기록 + 서버 실행 기록),
재접속·서버 재시작 복원 전후 수치 대조, 비교 대상 누락 시 안내. 테스트 모드(고정 응답) 기준이며 실제 AI 모델 확인이 아니다."""
from __future__ import annotations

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
    pg.fill("#chatin", text)
    pg.click("#chatsend")
    pg.wait_for_function("!document.getElementById('chatsend').disabled", timeout=20000)


def _set_panel_load(pg, v):
    pg.evaluate(f"const e=document.getElementById('c_load_n');e.value={v};e.dispatchEvent(new Event('change'))")
    pg.wait_for_function(f"window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N==={v}", timeout=10000)


def _solve_reqs(pg):
    return [u for u in pg.reqs if "/api/beam" in u or "/api/heat" in u]


def _scenario(pg):
    """2000 N → 패널로 3500 N → 이 하중을 반으로 → 1750 N → 저장."""
    _say(pg, "가운데에 2000N을 걸어줘")
    pg.click("#evidbody .hl[data-hl=cond]")
    _set_panel_load(pg, 3500)
    _say(pg, "이 하중을 반으로 줄여줘")
    pg.wait_for_function("window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N===1750", timeout=10000)
    pg.wait_for_function("document.getElementById('sessid').dataset.state==='saved'", timeout=10000)
    return pg.evaluate("new URLSearchParams(location.search).get('session')")


_SNAP = """(()=>{const P=window.__phys,S=P.S,d=S.data,l=d.geometry.parts.find(p=>p.kind==='load');
 return {load_N:l.magnitude_N,max_mm:d.results.deflection.max_mm,scale:S.scale,auto:S.auto,range_max_mm:P.sharedMax(),has_prev:!!S.prev,
  selected:(document.getElementById('intarget').innerText||'').replace(/\\s+/g,' ').trim(),sel_detail:document.getElementById('sel').textContent,
  panel_load:document.getElementById('c_load_n').value,legend_hi:document.getElementById('lghi').textContent,chip:document.getElementById('defchip').textContent,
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
 return {over,rect:[r.top,r.bottom,r.left,r.right,innerWidth,innerHeight],found:items.map(i=>i.s),chatin_in_view:r.top>=0&&r.bottom<=innerHeight+1&&r.left>=0&&r.right<=innerWidth+1,hscroll:document.documentElement.scrollWidth>innerWidth+1}})()"""


@pytest.mark.parametrize("vp", VIEWPORTS)
def test_no_overlap_in_default_panel_open_long_chat_and_save_error(env, browser, vp):
    pg = _open(browser, env["base"] + "/", vp)
    m = pg.evaluate(_OVERLAP)
    assert not m["over"] and m["chatin_in_view"] and not m["hscroll"], ("기본", m)
    pg.evaluate("document.getElementById('condBox').open=true;document.getElementById('viewBox').open=true;document.getElementById('runinfo').open=true")
    for i in range(30):                                                         # 대화를 길게
        pg.evaluate("t=>window.__phys.CH.log.push({cls:'a',text:t,small:''})", f"긴 대화 {i} " + "설명 문장 " * 12)
        pg.evaluate("t=>{const d=document.createElement('div');d.className='m a';d.textContent=t;document.getElementById('msgs').appendChild(d)}", f"긴 대화 {i} " + "설명 문장 " * 12)
    m = pg.evaluate(_OVERLAP)
    assert not m["over"] and m["chatin_in_view"] and not m["hscroll"], ("패널 펼침+긴 대화", m)
    pg.evaluate("window.__phys.SV.fail=1;window.__phys.CH.log.length;document.getElementById('savebar').hidden=false;document.getElementById('savebar').innerHTML='<span>저장되지 않은 변경이 이 창에 남아 있습니다.</span><button type=button>다시 저장</button>'")
    m = pg.evaluate(_OVERLAP)
    assert "#savebar" in m["found"] and not m["over"] and m["chatin_in_view"] and not m["hscroll"], ("저장 오류 표시", m)
    assert not pg.errs, pg.errs
    pg.close()


# ------------------------------------------------------------------ 2) 재접속·서버 재시작 복원, 계산 호출 0건
def test_reconnect_restores_same_values_with_zero_compute_and_recalc_button_computes(env, browser):
    pg = _open(browser, env["base"] + "/")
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
    p2.click("#recalcbtn")                                                       # 재계산 버튼 후에는 계산이 1건 이상
    p2.wait_for_function("window.__phys.S.fromSaved === false", timeout=10000)
    assert len(_solve_reqs(p2)) >= 1 and _compute_runs(env["base"]) - runs0 >= 1
    p2.close()


def test_server_restart_restores_same_values_with_zero_compute(env, browser, tmp_path):
    pg = _open(browser, env["base"] + "/")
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
    pg = _open(browser, env["base"] + "/")
    sid = _scenario(pg)
    pg.close()
    f = next((env["dir"]).rglob(f"*{sid}*"), None)
    assert f is not None and f.suffix == ".json"
    d = json.loads(f.read_text(encoding="utf-8"))
    st = d.get("state", d)
    assert st["view"]["had_prev"] is True and st["saved_result"]["prev"]
    st["saved_result"]["prev"] = None                                            # 비교 대상 결과가 사라진 상황
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    p2 = _open(browser, f"{env['base']}/?session={sid}")
    p2.wait_for_function("window.__phys.S.fromSaved === true", timeout=20000)
    p2.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=10000)
    t = p2.inner_text("#msgs")
    assert "비교 대상 결과가 저장돼 있지 않아 현재 결과만 보는 범위로 바꿨습니다" in t
    assert p2.evaluate("window.__phys.S.prev") is None and _solve_reqs(p2) == []
    p2.close()

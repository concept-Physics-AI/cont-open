"""v2.8 보완 D01: 입력창 3000 N이 계산 요청 본문·저장 조건·실행 결과·결과 카드까지 같은 값으로 이어지는지 한 실행에서 확인한다.
3000→5000 불일치(CI 1회 관측, 원인 미확정)를 잡기 위한 연결 시험이다. 요청 보류·해제로 순서를 통제하고 고정 대기를 쓰지 않는다."""
from __future__ import annotations

import pytest

from test_physics_review_flow import _open, br, gw, plate_file  # noqa: F401  (fixtures)
from test_physics_review_language import _GATE, _gate, _release
from test_physics_ui_v28 import _aux

pytestmark = pytest.mark.browser

_CAP = """()=>{window.__calls=[];const f=window.fetch;window.fetch=async function(u,o){try{const b=o&&o.body?JSON.parse(o.body):null;
 if(b&&(b.action==='calc'||b.action==='conditions'||b.action==='material'))window.__calls.push({action:b.action,load:b.params&&b.params.load_n,rev:b.base_revision})}catch(e){}
 return f.apply(this,arguments)}}"""


def _release_and_open(pg):
    """보류한 조건 저장을 풀고, 뒤따르는 조건 저장은 더 붙잡지 않는다.
    느린 환경에서는 자동 저장이 계산 클릭보다 먼저 나가 보류되고, 클릭이 만든 두 번째 저장이 그 뒤에 나간다. 보류 장치는 풀어 줄 요청을 하나만 기억하므로
    두 번째 저장까지 붙잡으면 아무도 풀지 않아 계산 요청이 영영 나가지 않는다(로컬 b9604db 묶음과 CI 3c17a2d에서 본 180초 초과의 원인, 2.5초 지연으로 재현)."""
    pg.wait_for_function("window.__gate.held>=1", timeout=15000)
    pg.evaluate("()=>{const g=window.__gate,r=g.release;g.mode=null;r()}")


@pytest.mark.parametrize("vp,mobile", [((1440, 900), False), ((390, 844), True)])
@pytest.mark.parametrize("hold", ["none", "material_before", "material_after", "conditions_before"])
def test_typed_3000_n_reaches_request_saved_conditions_run_and_card(gw, br, plate_file, hold, vp, mobile):
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    pg.evaluate(_CAP)
    pg.evaluate(_GATE)
    refs = pg.evaluate("window.__gen.W.T.solver.refs")
    pg.evaluate(f"window.__gen.select({next(int(k) for k, v in refs.items() if v == 'edge.x1')})")
    kind = {"material_before": ("material", "before"), "material_after": ("material", "after"), "conditions_before": ("conditions", "before")}.get(hold)
    if kind:
        _gate(pg, kind[1], f"b.action==='{kind[0]}'")
    _aux(pg, "cond", mobile)
    pg.select_option("#gmat", "steel")
    pg.click("#gsetface")
    pg.fill("#gload", "3000")
    pg.wait_for_function("window.__gen.W.form.load===3000", timeout=5000)                       # 화면 입력 → 폼 상태
    if kind and kind[0] == "material":
        _release(pg)
    pg.click("#gcalc")
    if kind and kind[0] == "conditions":
        _release_and_open(pg)
    pg.wait_for_function("window.__gen.W.T.runs.filter(r=>r.state==='done').length>=1", timeout=180000)
    calls = pg.evaluate("window.__calls")
    calc = [c for c in calls if c["action"] == "calc"]
    assert calc and all(c["load"] == 3000 for c in calc), calls                                   # 계산 요청 본문의 하중
    cond_calls = [c for c in calls if c["action"] == "conditions"]
    assert not cond_calls or cond_calls[-1]["load"] == 3000, calls                                # 마지막 조건 저장 요청은 3000(처음 5000 저장은 입력 전 단계라 허용하되 마지막은 아니어야 한다)
    run = pg.evaluate("window.__gen.W.T.runs.filter(r=>r.state==='done').at(-1)")
    assert run["inputs"]["load_n"] == 3000                                                        # 서버가 계산기에 넘긴 입력(실행 기록의 입력·지문 대상)
    assert pg.evaluate("(id)=>window.__gen.W.T.runs.some(r=>r.result_id===id&&r.fingerprint===window.__gen.W.T.current_fingerprint)", run["result_id"])   # 현재 조건과 같은 입력 지문의 결과
    assert pg.evaluate("window.__gen.W.T.conditions.load_n") == 3000                              # 저장된 조건
    _aux(pg, "evid", mobile)
    pg.wait_for_selector("#gresult[data-state=current]", state="attached", timeout=20000)
    card = pg.inner_text("#gresult").replace(",", "")
    assert "3000 N" in card and "5000 N" not in card, card                                        # 결과 카드의 조건
    assert not errs, errs


@pytest.mark.parametrize("vp,mobile", [((1440, 900), False), ((390, 844), True)])
def test_early_default_save_that_lands_after_the_calc_does_not_overwrite_the_typed_3000(gw, br, plate_file, vp, mobile):
    """v2.9.1 3000→5000 조사(CI 최초 실패 자료 PR #176 browser, run 48342238523): 계산 요청 3000 뒤에 본문 5000(기본값)의 조건 저장 요청이 도착해 저장 조건을 덮을 수 있는 순서.
    입력 전에 나간 기본값 저장 요청을 보류해 두고 3000을 입력·계산한 뒤 풀어, 저장 조건·실행·카드가 모두 3000인지 확인한다(고정 대기 없음)."""
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    pg.evaluate(_CAP)
    pg.evaluate(_GATE)
    pg.evaluate("()=>{window.__resp=[];const f=window.fetch;window.fetch=async function(u,o){const r=await f.apply(this,arguments);try{const b=o&&o.body?JSON.parse(o.body):null;if(b&&b.action==='conditions'){const j=await r.clone().json();window.__resp.push({status:r.status,sent:b.params.load_n,got:j.conditions&&j.conditions.load_n,err:j.error})}}catch(e){}return r}}")
    refs = pg.evaluate("window.__gen.W.T.solver.refs")
    pg.evaluate(f"window.__gen.select({next(int(k) for k, v in refs.items() if v == 'edge.x1')})")
    _gate(pg, "before", "b.action==='conditions'")
    _aux(pg, "cond", mobile)
    pg.select_option("#gmat", "steel")
    pg.click("#gsetface")
    pg.wait_for_function("window.__gate.held>=1", timeout=15000)                                  # 입력 전(하중 기본값) 조건 저장 요청이 나가려다 멈춤
    pg.evaluate("()=>{window.__gate.match=null}")                                                 # 이후 요청은 막지 않는다(보류는 첫 요청 하나)
    pg.fill("#gload", "3000")
    pg.wait_for_function("window.__gen.W.form.load===3000", timeout=5000)
    pg.press("#gload", "Tab")                                                                     # 입력칸을 벗어나 change가 발생해야 조건 저장이 예약된다
    pg.click("#gcalc")
    pg.wait_for_function("document.getElementById('gcalc').disabled===true", timeout=5000)        # 계산 요청이 시작됨(응답 대기 중)
    pg.wait_for_function("window.__calls.some(c=>c.action==='calc')||document.getElementById('gcalcmsg').textContent.includes('저장을 마치는')", timeout=15000)
    if pg.evaluate("window.__calls.some(c=>c.action==='calc')"):                                   # 계산이 먼저 나간 구현: 계산이 끝난 뒤에야 오래된 요청이 도착하게 한다(이 순서가 5000 저장을 낳는다)
        pg.wait_for_function("window.__gen.W.T.runs.filter(r=>r.state==='done').length>=1", timeout=180000)
        pg.wait_for_function("document.getElementById('gcalc').disabled===false", timeout=30000)
    pg.evaluate("()=>window.__gate.release()")                                                    # 오래된(기본값 5000) 저장 요청을 서버로 보낸다(저장을 기다리는 구현이면 여기서 계산이 이어진다)
    pg.wait_for_function("window.__resp.length>=2", timeout=15000)                                # 그 응답까지 처리
    pg.wait_for_function("window.__gen.W.T.runs.filter(r=>r.state==='done').length>=1", timeout=180000)
    pg.wait_for_function("document.getElementById('gcalc').disabled===false", timeout=30000)
    calls = pg.evaluate("window.__calls")
    pg.evaluate("()=>window.__gen.reload()")                                                      # 서버에 저장된 값으로 다시 확인
    assert pg.evaluate("window.__gen.W.T.conditions.load_n") == 3000, calls                       # 저장 조건: 오래된 5000이 마지막이 아니다
    run = pg.evaluate("window.__gen.W.T.runs.filter(r=>r.state==='done').at(-1)")
    assert run["inputs"]["load_n"] == 3000, calls
    assert pg.evaluate("(id)=>window.__gen.W.T.runs.some(r=>r.result_id===id&&r.fingerprint===window.__gen.W.T.current_fingerprint)", run["result_id"]), calls
    _aux(pg, "evid", mobile)
    pg.wait_for_selector("#gresult[data-state=current]", state="attached", timeout=20000)
    card = pg.inner_text("#gresult").replace(",", "")
    assert "3000 N" in card and "5000 N" not in card, (card, calls)
    assert not errs, errs

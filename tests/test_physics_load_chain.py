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
        _release(pg)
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

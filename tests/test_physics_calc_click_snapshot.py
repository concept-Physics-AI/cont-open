"""LC-03: 계산을 누른 순간의 입력이 계산 요청이 된다. 조건 저장을 기다리는 동안 바꾼 입력은 계산에 섞이지 않는다.

순서: 3000 입력 → 조건 저장 요청을 보류 → 계산 클릭(저장을 마치는 중) → 보류 중에 3200으로 바꿈 → 보류 해제.
기대: 계산 요청·실행 입력은 3000, 대기 중에 바꾼 3200은 사라지지 않고 저장 조건으로 남는다(결과는 '이전 조건 결과').
실제 구멍 판 계산기를 쓴다. 정확도 판정이 아니라 요청 값의 연결 시험이다.
"""
from __future__ import annotations

import pytest

from test_physics_review_flow import _open, br, gw, plate_file  # noqa: F401  (fixtures)
from test_physics_review_language import _GATE, _gate
from test_physics_ui_v28 import _aux

pytestmark = pytest.mark.browser

_CAP = """()=>{window.__calls=[];const f=window.fetch;window.fetch=async function(u,o){try{const b=o&&o.body?JSON.parse(o.body):null;
 if(b&&(b.action==='calc'||b.action==='conditions'))window.__calls.push({action:b.action,load:b.params&&b.params.load_n,base:b.base_revision,part:b.part_id})}catch(e){}
 return f.apply(this,arguments)}}"""


def test_edit_during_save_wait_does_not_change_the_clicked_calc_input(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    pg.evaluate(_CAP)
    pg.evaluate(_GATE)
    pg.evaluate(f"window.__gen.select({by['edge.x1']})")
    _aux(pg, "cond", False)
    pg.select_option("#gmat", "steel")
    pg.click("#gsetface")
    pg.wait_for_function("window.__gen.W.T.conditions&&window.__gen.W.T.conditions.load_face==='edge.x1'", timeout=15000)
    _gate(pg, "before", "b.action==='conditions'")
    pg.fill("#gload", "3000")
    pg.press("#gload", "Tab")
    pg.wait_for_function("window.__gate.held>=1", timeout=15000)                                   # 3000 저장 요청이 서버로 나가기 전에 멈춤
    pg.evaluate("()=>{window.__gate.match=null}")                                                  # 이후 요청은 막지 않는다
    pg.click("#gcalc")
    pg.wait_for_function("document.getElementById('gcalcmsg').textContent.includes('저장을 마치는')", timeout=10000)
    pg.fill("#gload", "3200")                                                                      # 저장 대기 중 입력을 바꿈
    pg.press("#gload", "Tab")
    pg.evaluate("()=>window.__gate.release()")
    pg.wait_for_function("window.__calls.some(c=>c.action==='calc')", timeout=30000)
    pg.wait_for_function("window.__gen.W.T.runs.filter(r=>r.state==='done').length>=1", timeout=180000)
    pg.wait_for_function("document.getElementById('gcalc').disabled===false", timeout=30000)
    pg.wait_for_function("window.__calls.some(c=>c.action==='conditions'&&c.load===3200)", timeout=15000)
    calc = next(c for c in pg.evaluate("window.__calls") if c["action"] == "calc")
    assert calc["load"] == 3000, calc                                                              # 계산 요청은 클릭 때의 값
    pg.evaluate("()=>window.__gen.reload()")
    run = pg.evaluate("window.__gen.W.T.runs.filter(r=>r.state==='done').at(-1)")
    assert run["inputs"]["load_n"] == 3000, run
    assert pg.evaluate("window.__gen.W.T.conditions.load_n") == 3200                               # 대기 중 입력은 저장 조건으로 남음
    assert pg.input_value("#gload") == "3200"
    assert not errs, errs

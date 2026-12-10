"""LC-02: 전역 조건 저장이 내가 본 개정(base_revision)을 보내고, 두 브라우저에서 낡은 쪽은 409로 거절된다.

실제 브라우저 두 개(서로 다른 context)가 같은 대상을 연다. 순서: p1이 3000 저장 → p2가 같은 대상을 열어 개정을 본다 →
p1이 3100 저장(성공) → p2가 3200 저장(낡은 base → 409, 서버 조건은 3100 그대로, 내 입력 3200은 폼에 남음) → p2가 서버 값을 확인하고 '내 값으로 다시 저장'(성공).
충돌 뒤 선택·재충돌·새 편집은 test_physics_condition_conflict_keep.py가 다룬다.
AI·계산 호출은 없다. 이 시험은 화면+서버 층이며, base 없이 오는 옛 클라이언트의 처리는 서버 함수 시험에서 따로 문서화한다.
"""
from __future__ import annotations

import pytest

from test_physics_review_flow import _open, br, gw, plate_file  # noqa: F401  (fixtures)
from test_physics_ui_v28 import _aux

pytestmark = pytest.mark.browser

_CAP = """()=>{window.__cond=[];const f=window.fetch;window.fetch=async function(u,o){const r=await f.apply(this,arguments);try{const b=o&&o.body?JSON.parse(o.body):null;
 if(b&&b.action==='conditions')window.__cond.push({load:b.params&&b.params.load_n,base:b.base_revision,status:r.status})}catch(e){}
 return r}}"""


def _type_load(pg, n):
    pg.fill("#gload", str(n))
    pg.press("#gload", "Tab")                                                                      # change가 발생해야 저장이 예약된다


def _server_load(pg):
    pg.evaluate("()=>window.__gen.reload()")
    return pg.evaluate("window.__gen.W.T.conditions&&window.__gen.W.T.conditions.load_n")


def test_stale_base_condition_save_is_rejected_in_fixed_order(gw, br, plate_file):
    pg1, prov, by, errs1 = _open(gw, br, plate_file, (1440, 900))
    pg1.evaluate(_CAP)
    pg1.evaluate(f"window.__gen.select({by['edge.x1']})")
    _aux(pg1, "cond", False)
    pg1.select_option("#gmat", "steel")
    pg1.click("#gsetface")
    _type_load(pg1, 3000)
    pg1.wait_for_function("window.__cond.some(c=>c.load===3000&&c.status===200)", timeout=15000)
    tid = pg1.evaluate("window.__gen.W.T.target_id")

    ctx2 = br.new_context(viewport={"width": 1440, "height": 900})                                 # 다른 브라우저 context(저장소·세션 분리)
    try:
        pg2 = ctx2.new_page()
        errs2 = []
        pg2.on("pageerror", lambda e: errs2.append(str(e)))
        pg2.goto(gw[0] + f"/physics?target={tid}&project=prj-rv")
        pg2.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.conditions && window.__gen.W.T.conditions.load_n===3000", timeout=30000)
        pg2.evaluate(_CAP)
        _aux(pg2, "cond", False)
        seen_rev = pg2.evaluate("window.__gen.W.T.revision")

        _type_load(pg1, 3100)                                                                      # ① p1 저장: 성공
        pg1.wait_for_function("window.__cond.some(c=>c.load===3100&&c.status===200)", timeout=15000)
        sent1 = pg1.evaluate("window.__cond.filter(c=>c.load===3100)[0]")
        assert sent1["base"] is not None                                                           # 화면이 base_revision을 보낸다

        _type_load(pg2, 3200)                                                                      # ② p2 저장: 낡은 base → 409
        pg2.wait_for_function("window.__cond.some(c=>c.load===3200)", timeout=15000)
        sent2 = pg2.evaluate("window.__cond.filter(c=>c.load===3200)[0]")
        assert sent2["base"] == seen_rev and sent2["status"] == 409, sent2
        assert _server_load(pg1) == 3100                                                           # 서버 조건은 3100 그대로
        pg2.wait_for_function("window.__gen.W.T.conditions.load_n===3100", timeout=10000)          # p2는 최신을 불러왔다
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=5000)
        assert "다른 곳에서 먼저" in pg2.inner_text("#gcondconftext")                                # 거절 사실이 보인다(조용히 덮어쓰지 않음)
        assert pg2.input_value("#gload") == "3200"                                                 # C-01: 거절된 내 입력은 폼에 남는다(서버 값으로 바꾸지 않는다)

        pg2.click("#gcondkeepmine")                                                                # ③ 서버 값을 본 뒤 '내 값으로 다시 저장': 성공
        pg2.wait_for_function("window.__cond.filter(c=>c.load===3200&&c.status===200).length===1", timeout=15000)
        assert _server_load(pg1) == 3200
        assert not errs1 and not errs2, (errs1, errs2)
    finally:
        ctx2.close()

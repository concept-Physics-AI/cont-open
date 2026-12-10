"""C-01: 전역 조건 저장이 409로 거절된 뒤에도 내가 입력한 값이 남고, 서버 값과 나란히 보고 직접 고른다.

실제 브라우저 두 개(서로 다른 context)가 같은 대상을 연다. p1이 3100을 먼저 저장하고 p2의 3200은 낡은 개정이라 409로 거절된다.
확인하는 것:
- 거절된 내 값(3200)이 폼에 그대로 있고, 충돌 안내에 내 값과 서버 값(3100)·서버 개정이 함께 보인다. 자동 재전송은 없다.
- '내 값으로 다시 저장'은 화면에 보여 준 서버 개정으로 보낸다. 그 사이 서버가 또 바뀌면(3300) 다시 409이고 내 값은 그대로다.
- 거절 뒤 새로 고친 값(3250)은 거절된 값과 따로 남고, 고르기 전에는 서버로 나가지 않는다.
- '서버 값 사용'은 이 충돌만 닫는다(폼이 서버 값이 되고 안내가 사라진다).
AI·계산 호출은 없다.
"""
from __future__ import annotations

import pytest

from test_physics_condition_base_two_browsers import _CAP, _server_load, _type_load
from test_physics_review_flow import _open, br, gw, plate_file  # noqa: F401  (fixtures)
from test_physics_ui_v28 import _aux

pytestmark = pytest.mark.browser


def _two(gw, br, plate_file):
    """p1이 3000을 저장한 대상을 p2(다른 context)가 열고, p1이 3100을 저장한 뒤 p2가 3200을 입력해 409를 받은 상태."""
    pg1, prov, by, errs1 = _open(gw, br, plate_file, (1440, 900))
    pg1.evaluate(_CAP)
    pg1.evaluate(f"window.__gen.select({by['edge.x1']})")
    _aux(pg1, "cond", False)
    pg1.select_option("#gmat", "steel")
    pg1.click("#gsetface")
    _type_load(pg1, 3000)
    pg1.wait_for_function("window.__cond.some(c=>c.load===3000&&c.status===200)", timeout=15000)
    tid = pg1.evaluate("window.__gen.W.T.target_id")
    ctx2 = br.new_context(viewport={"width": 1440, "height": 900})
    pg2 = ctx2.new_page()
    errs2 = []
    pg2.on("pageerror", lambda e: errs2.append(str(e)))
    pg2.goto(gw[0] + f"/physics?target={tid}&project=prj-rv")
    pg2.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.conditions && window.__gen.W.T.conditions.load_n===3000", timeout=30000)
    pg2.evaluate(_CAP)
    _aux(pg2, "cond", False)
    _type_load(pg1, 3100)
    pg1.wait_for_function("window.__cond.some(c=>c.load===3100&&c.status===200)", timeout=15000)
    _type_load(pg2, 3200)
    pg2.wait_for_function("window.__cond.some(c=>c.load===3200&&c.status===409)", timeout=15000)
    return pg1, pg2, ctx2, errs1, errs2


def test_rejected_input_stays_and_resave_uses_the_revision_shown(gw, br, plate_file):
    pg1, pg2, ctx2, errs1, errs2 = _two(gw, br, plate_file)
    try:
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=10000)
        assert pg2.input_value("#gload") == "3200"                                                 # 거절된 내 값이 폼에 그대로 있다
        card = pg2.inner_text("#gcondconflict")
        assert "3200" in card and "3100" in card, card                                             # 내 값과 서버 값을 함께 보여 준다
        shown = pg2.evaluate("window.__gen.W.conf.rev")
        assert shown == pg1.evaluate("window.__gen.W.T.revision")                                  # 보여 준 서버 개정 = 3100을 저장한 개정
        pg2.wait_for_timeout(1500)
        assert pg2.evaluate("window.__cond.filter(c=>c.load===3200).length") == 1                  # 자동 재전송 없음
        assert _server_load(pg1) == 3100

        _type_load(pg1, 3300)                                                                      # 그 사이 서버가 또 바뀐다
        pg1.wait_for_function("window.__cond.some(c=>c.load===3300&&c.status===200)", timeout=15000)
        pg2.click("#gcondkeepmine")                                                                # 내 값으로 다시 저장: 보여 준 개정 기준 → 다시 409
        pg2.wait_for_function("window.__cond.filter(c=>c.load===3200).length===2", timeout=15000)
        again = pg2.evaluate("window.__cond.filter(c=>c.load===3200)[1]")
        assert again["base"] == shown and again["status"] == 409, again
        pg2.wait_for_function("document.getElementById('gcondconflict').innerText.includes('3300')", timeout=10000)
        assert pg2.input_value("#gload") == "3200"                                                 # 재충돌에도 내 값 유지
        assert _server_load(pg1) == 3300

        _type_load(pg2, 3250)                                                                      # 거절 뒤 새 편집: 고르기 전에는 나가지 않는다
        pg2.wait_for_timeout(1500)
        assert pg2.evaluate("window.__cond.filter(c=>c.load===3250).length") == 0
        card = pg2.inner_text("#gcondconflict")
        assert "3200" in card and "3250" in card and "3300" in card, card                          # 거절된 값·새 편집·서버 값이 따로 보인다

        pg2.click("#gcondkeepmine")                                                                # 이제 본 개정(3300) 기준으로 지금 폼 값(3250)을 저장
        pg2.wait_for_function("window.__cond.some(c=>c.load===3250&&c.status===200)", timeout=15000)
        pg2.wait_for_selector("#gcondconflict", state="hidden", timeout=10000)
        assert _server_load(pg1) == 3250
        assert not errs1 and not errs2, (errs1, errs2)
    finally:
        ctx2.close()


def test_use_server_value_closes_only_this_conflict(gw, br, plate_file):
    pg1, pg2, ctx2, errs1, errs2 = _two(gw, br, plate_file)
    try:
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=10000)
        pg2.click("#gconduseserver")
        pg2.wait_for_selector("#gcondconflict", state="hidden", timeout=10000)
        assert pg2.input_value("#gload") == "3100"                                                 # 명시적으로 고른 뒤에만 서버 값이 된다
        assert _server_load(pg1) == 3100
        assert pg2.evaluate("window.__cond.filter(c=>c.load===3200).length") == 1
        _type_load(pg2, 3400)                                                                      # 충돌을 닫은 뒤에는 평소처럼 저장된다
        pg2.wait_for_function("window.__cond.some(c=>c.load===3400&&c.status===200)", timeout=15000)
        assert _server_load(pg1) == 3400
        assert not errs1 and not errs2, (errs1, errs2)
    finally:
        ctx2.close()

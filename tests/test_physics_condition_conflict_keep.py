"""C-01: 전역 조건 저장이 409로 거절된 뒤에도 내가 입력한 값이 남고, 서버 값과 나란히 보고 직접 고른다.

실제 브라우저 두 개(서로 다른 context)가 같은 대상을 연다. p1이 3100을 먼저 저장하고 p2의 3200은 낡은 개정이라 409로 거절된다.
확인하는 것:
- 거절된 내 값(3200)이 폼에 그대로 있고, 충돌 안내에 내 값과 서버 값(3100)·서버 개정이 함께 보인다. 자동 재전송은 없다.
- '내 값으로 다시 저장'은 화면에 보여 준 서버 개정으로 보낸다. 그 사이 서버가 또 바뀌면(3300) 다시 409이고 내 값은 그대로다.
- 거절 뒤 새로 고친 값(3250)은 거절된 값과 따로 남고, 고르기 전에는 서버로 나가지 않는다.
- '서버 값 사용'은 이 충돌만 닫는다(폼이 서버 값이 되고 안내가 사라진다).
- FB-102(UI-28): 충돌 중 새로고침해도 거절된 값·새 편집·그때 본 서버 값이 이 브라우저에서 복원된다. 복원만으로 서버에 쓰지 않는다. 충돌을 닫으면 보관분도 지운다.
- FB-103(UI-09·10·29): 1280x720과 390x844에서 충돌 안내의 두 버튼이 화면 안에 있고 다른 요소에 가려지지 않는다. 충돌 중 계산 버튼은 비활성이다.
AI·계산 호출은 없다.
"""
from __future__ import annotations

import pytest

from test_physics_condition_base_two_browsers import _CAP, _server_load, _type_load
from test_physics_review_flow import _open, br, gw, plate_file  # noqa: F401  (fixtures)
from test_physics_ui_v28 import _aux

pytestmark = pytest.mark.browser


def _two(gw, br, plate_file, vp2=(1440, 900), mobile=False):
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
    ctx2 = br.new_context(viewport={"width": vp2[0], "height": vp2[1]})
    pg2 = ctx2.new_page()
    errs2 = []
    pg2.on("pageerror", lambda e: errs2.append(str(e)))
    pg2.goto(gw[0] + f"/physics?target={tid}&project=prj-rv")
    pg2.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.conditions && window.__gen.W.T.conditions.load_n===3000", timeout=30000)
    pg2.evaluate(_CAP)
    _aux(pg2, "cond", mobile)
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


def test_conflict_survives_reload_and_restoring_writes_nothing(gw, br, plate_file):
    pg1, pg2, ctx2, errs1, errs2 = _two(gw, br, plate_file)
    try:
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=10000)
        _type_load(pg2, 3250)                                                                      # 거절 뒤 새 편집
        pg2.wait_for_function("document.getElementById('gcondconflict').innerText.includes('3250')", timeout=10000)
        shown = pg2.evaluate("window.__gen.W.conf.rev")

        pg2.reload()                                                                               # 새로고침
        pg2.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.conditions", timeout=30000)
        pg2.evaluate(_CAP)
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=10000)                       # 조건 창을 다시 열지 않아도 안내가 보인다
        assert pg2.input_value("#gload") == "3250"                                                 # 지금 입력(새 편집)이 폼에 돌아온다
        card = pg2.inner_text("#gcondconflict")
        assert "3200" in card and "3250" in card and "3100" in card and "복원" in card, card
        assert pg2.evaluate("window.__gen.W.conf.rev") == shown                                    # 그때 본 서버 개정 그대로
        assert pg2.is_disabled("#gcalc")
        pg2.wait_for_timeout(1500)
        assert pg2.evaluate("window.__cond.length") == 0                                           # 복원만으로 서버에 쓰지 않는다
        assert _server_load(pg1) == 3100

        pg2.click("#gcondkeepmine")                                                                # 복원한 값으로 저장
        pg2.wait_for_function("window.__cond.some(c=>c.load===3250&&c.status===200)", timeout=15000)
        pg2.wait_for_selector("#gcondconflict", state="hidden", timeout=10000)
        assert _server_load(pg1) == 3250
        pg2.reload()                                                                               # 충돌을 닫은 뒤에는 보관분이 남지 않는다
        pg2.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.conditions", timeout=30000)
        assert pg2.evaluate("window.__gen.W.conf") is None
        assert pg2.evaluate("Object.keys(localStorage).filter(k=>k.includes('condconf')).length") == 0
        assert not errs1 and not errs2, (errs1, errs2)
    finally:
        ctx2.close()


@pytest.mark.parametrize("vp,mobile", [((1280, 720), False), ((390, 844), True)])
def test_conflict_buttons_are_inside_the_viewport_and_not_covered(gw, br, plate_file, vp, mobile):
    pg1, pg2, ctx2, errs1, errs2 = _two(gw, br, plate_file, vp, mobile)
    try:
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=10000)
        pg2.wait_for_timeout(500)
        for bid in ("gcondkeepmine", "gconduseserver"):
            st = pg2.evaluate("""(id)=>{const b=document.getElementById(id),r=b.getBoundingClientRect(),cx=r.left+r.width/2,cy=r.top+r.height/2,top=document.elementFromPoint(cx,cy);
              return {top:r.top,bottom:r.bottom,left:r.left,right:r.right,vh:innerHeight,vw:innerWidth,hit:top===b||b.contains(top),disabled:b.disabled}}""", bid)
            assert st["top"] >= 0 and st["bottom"] <= st["vh"] and st["left"] >= 0 and st["right"] <= st["vw"], (bid, st)   # 스크롤 없이 화면 안
            assert st["hit"] and not st["disabled"], (bid, st)                                       # 다른 요소에 가려지지 않고 누를 수 있다
        assert pg2.is_disabled("#gcalc")                                                           # 충돌 중 계산은 시작할 수 없게 보인다
        pg2.click("#gconduseserver")
        pg2.wait_for_selector("#gcondconflict", state="hidden", timeout=10000)
        assert pg2.input_value("#gload") == "3100" and not pg2.is_disabled("#gcalc")
        assert not errs1 and not errs2, (errs1, errs2)
    finally:
        ctx2.close()

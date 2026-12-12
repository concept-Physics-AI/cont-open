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

# 이 화면이 /api/target으로 보낸 모든 쓰기 요청(동작 이름·상태)을 기록하고, window.__hold가 있으면 조건 저장 요청을 그 약속이 풀릴 때까지 붙잡는다(늦게 도착하는 응답 재현용)
_ACTS = """()=>{window.__acts=[];const f=window.fetch;window.fetch=async function(u,o){let b=null;try{b=o&&o.body?JSON.parse(o.body):null}catch(e){}
 if(b&&b.action==='conditions'&&window.__hold)await window.__hold;const r=await f.apply(this,arguments);
 if(b&&b.action)window.__acts.push({action:b.action,status:r.status,load:b.params&&b.params.load_n,material:(b.params&&b.params.material)||b.material,base:b.base_revision});return r}}"""
_KEYS = "Object.keys(localStorage).filter(k=>k.includes('condconf'))"
_READY = "window.__gen && window.__gen.W.T && window.__gen.W.T.conditions"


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
    _two.by = by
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


def test_use_server_value_shows_a_newer_server_value_first_instead_of_applying_an_unseen_one(gw, br, plate_file):
    """UI-30: '서버 값 사용'을 누르는 사이 서버가 또 바뀌었으면, 보지 않은 값을 폼에 넣지 않고 새 값과 개정을 먼저 보여 준다. 한 번 더 골라야 적용된다. 쓰기는 없다."""
    pg1, pg2, ctx2, errs1, errs2 = _two(gw, br, plate_file)
    try:
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=10000)
        rev0 = pg2.evaluate("window.__gen.W.conf.rev")
        _type_load(pg1, 3300)                                                                      # 내가 3100을 보고 있는 사이 서버가 3300이 된다
        pg1.wait_for_function("window.__cond.some(c=>c.load===3300&&c.status===200)", timeout=15000)
        pg2.click("#gconduseserver")
        pg2.wait_for_function("r=>window.__gen.W.conf&&window.__gen.W.conf.rev!==r", arg=rev0, timeout=10000)
        assert pg2.is_visible("#gcondconflict") and pg2.input_value("#gload") == "3200"             # 보지 않은 3300을 적용하지 않았고 내 입력도 그대로
        card = pg2.inner_text("#gcondconflict")
        assert "3300" in card and "3200" in card and "3100" not in card, card                      # 새 서버 값을 보여 준다
        assert pg2.evaluate("window.__gen.W.conf.rev") == pg1.evaluate("window.__gen.W.T.revision")
        pg2.click("#gconduseserver")                                                               # 본 값(3300)을 고른다
        pg2.wait_for_selector("#gcondconflict", state="hidden", timeout=10000)
        assert pg2.input_value("#gload") == "3300"
        assert pg2.evaluate("window.__cond.length") == 1 and _server_load(pg1) == 3300             # 이 창이 보낸 조건 저장은 거절된 3200 한 번뿐
        assert pg2.evaluate(_KEYS) == []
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


def test_reload_after_server_moved_on_separates_rejected_mine_latest_and_past(gw, br, plate_file):
    """v1.6 §2-2: 3100 저장 → 3200 거절 → 3300 저장 → 재시도 409 → 새 편집 3250 → 3400 저장 → 새로고침."""
    pg1, pg2, ctx2, errs1, errs2 = _two(gw, br, plate_file)
    try:
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=10000)
        _type_load(pg1, 3300)
        pg1.wait_for_function("window.__cond.some(c=>c.load===3300&&c.status===200)", timeout=15000)
        pg2.click("#gcondkeepmine")
        pg2.wait_for_function("window.__cond.filter(c=>c.load===3200&&c.status===409).length===2", timeout=15000)
        pg2.wait_for_function("document.getElementById('gcondconflict').innerText.includes('3300')", timeout=10000)
        _type_load(pg2, 3250)
        pg2.wait_for_function("document.getElementById('gcondconflict').innerText.includes('3250')", timeout=10000)
        _type_load(pg1, 3400)
        pg1.wait_for_function("window.__cond.some(c=>c.load===3400&&c.status===200)", timeout=15000)
        latest = pg1.evaluate("window.__gen.W.T.revision")

        pg2.reload()
        pg2.wait_for_function(_READY, timeout=30000)
        pg2.evaluate(_ACTS)
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=10000)
        lines = pg2.inner_text("#gcondconftext").splitlines()
        pick = lambda word: [l for l in lines if word in l]
        assert any("3200" in l for l in pick("저장하지 못한 내 값")), lines                          # 거절된 3200
        assert any("3250" in l for l in pick("지금 입력")), lines                                  # 내 최신 3250
        assert any("3400" in l and "최신" in l for l in lines), lines                              # 서버 최신 3400
        assert any("3300" in l and "이전에 본" in l for l in lines), lines                          # 과거 비교값은 과거 값임을 밝힌다
        assert pg2.input_value("#gload") == "3250"
        assert pg2.evaluate("window.__gen.W.conf.rev") == latest                                   # 화면에 보여 준 최신 개정이 다시 저장의 기준
        pg2.wait_for_timeout(1500)
        assert pg2.evaluate("window.__acts.length") == 0                                           # 복원 중 쓰기·계산 0
        assert _server_load(pg1) == 3400
        pg2.click("#gcondkeepmine")
        pg2.wait_for_function("window.__acts.some(a=>a.action==='conditions'&&a.load===3250&&a.status===200)", timeout=15000)
        assert pg2.evaluate("window.__acts.find(a=>a.action==='conditions').base") == latest
        assert _server_load(pg1) == 3250
        assert not errs1 and not errs2, (errs1, errs2)
    finally:
        ctx2.close()


def test_edit_made_while_resave_is_in_flight_is_kept_and_saved_after(gw, br, plate_file):
    pg1, pg2, ctx2, errs1, errs2 = _two(gw, br, plate_file)
    try:
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=10000)
        pg2.evaluate(_ACTS)
        pg2.evaluate("()=>{window.__hold=new Promise(r=>window.__release=r)}")
        pg2.click("#gcondkeepmine")                                                                # 3200 다시 저장(응답을 붙잡아 둔다)
        _type_load(pg2, 3260)                                                                      # 그 사이 새 편집
        pg2.evaluate("()=>{window.__hold=null;window.__release()}")
        pg2.wait_for_function("window.__acts.some(a=>a.action==='conditions'&&a.load===3200&&a.status===200)", timeout=15000)
        pg2.wait_for_selector("#gcondconflict", state="hidden", timeout=10000)
        assert pg2.input_value("#gload") == "3260"                                                 # 성공한 3200만 정리, 그 뒤 입력은 남는다
        pg2.wait_for_function("window.__acts.some(a=>a.action==='conditions'&&a.load===3260&&a.status===200)", timeout=15000)   # 남은 입력은 평소 자동 저장으로 이어진다
        assert _server_load(pg1) == 3260
        assert not errs1 and not errs2, (errs1, errs2)
    finally:
        ctx2.close()


def test_calc_waiting_on_a_save_that_ends_in_409_does_not_start(gw, br, plate_file):
    """저장 대기 중 계산을 눌렀는데 그 저장이 늦게 409로 끝나면 계산 요청은 나가지 않는다."""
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
    try:
        pg2 = ctx2.new_page()
        errs2 = []
        pg2.on("pageerror", lambda e: errs2.append(str(e)))
        pg2.goto(gw[0] + f"/physics?target={tid}&project=prj-rv")
        pg2.wait_for_function(_READY, timeout=30000)
        pg2.evaluate(_ACTS)
        _aux(pg2, "cond", False)
        runs0 = pg2.evaluate("window.__gen.W.T.runs.length")
        _type_load(pg1, 3100)
        pg1.wait_for_function("window.__cond.some(c=>c.load===3100&&c.status===200)", timeout=15000)
        pg2.evaluate("()=>{window.__hold=new Promise(r=>window.__release=r)}")
        _type_load(pg2, 3200)                                                                      # 저장 예약(낡은 기준) → 요청을 붙잡아 둔다
        pg2.click("#gcalc")                                                                        # 저장을 기다리는 계산
        pg2.wait_for_timeout(800)
        pg2.evaluate("()=>{window.__hold=null;window.__release()}")
        pg2.wait_for_function("window.__acts.some(a=>a.action==='conditions'&&a.status===409)", timeout=15000)
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=10000)
        pg2.wait_for_timeout(2000)
        assert pg2.evaluate("window.__acts.filter(a=>a.action==='calc').length") == 0               # 계산 요청 0
        assert "충돌" in pg2.inner_text("#gcalcmsg")
        assert pg1.evaluate("fetch('/physics-api/api/target?id='+window.__gen.W.T.target_id+'&project=prj-rv').then(r=>r.json()).then(j=>j.runs.length)") == runs0
        assert _server_load(pg1) == 3100 and pg2.input_value("#gload") == "3200"
        assert not errs1 and not errs2, (errs1, errs2)
    finally:
        ctx2.close()


def test_material_change_during_conflict_sends_nothing_until_resolved(gw, br, plate_file):
    pg1, pg2, ctx2, errs1, errs2 = _two(gw, br, plate_file)
    try:
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=10000)
        pg2.evaluate(f"window.__gen.select({_two.by['edge.x1']})")                                 # 부위를 고른 상태(재료 연결 요청이 생기는 조건)
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=10000)
        pg2.evaluate(_ACTS)
        pg2.select_option("#gmat", "aluminum")
        pg2.wait_for_timeout(1500)
        assert pg2.evaluate("window.__acts.length") == 0                                           # 충돌 중 재료 연결·조건 저장 요청 0
        assert "알루미늄" in pg2.inner_text("#gcondconftext")
        pg2.click("#gcondkeepmine")
        pg2.wait_for_function("window.__acts.some(a=>a.action==='conditions'&&a.status===200)", timeout=15000)
        pg2.wait_for_function("window.__acts.some(a=>a.action==='material'&&a.status===200)", timeout=15000)   # 해결 뒤 밀린 재료 연결이 나간다
        acts = pg2.evaluate("window.__acts")
        assert [a["action"] for a in acts][0] == "conditions" and acts[0]["material"] == "aluminum", acts
        assert pg1.evaluate("(()=>window.__gen.reload().then(()=>window.__gen.W.T.conditions.material.name))()")
        assert not errs1 and not errs2, (errs1, errs2)
    finally:
        ctx2.close()


def test_conflict_is_reachable_by_keyboard_and_says_where_it_is_kept(gw, br, plate_file):
    pg1, pg2, ctx2, errs1, errs2 = _two(gw, br, plate_file)
    try:
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=10000)
        assert "이 브라우저에만" in pg2.inner_text("#gcondconftext")                                # 같은 브라우저 임시 보관임을 밝힌다
        assert pg2.evaluate("document.getElementById('gcondconflict').contains(document.activeElement)")   # 안내로 초점이 온다
        pg2.keyboard.press("Tab")
        assert pg2.evaluate("document.activeElement.id") == "gcondkeepmine"
        pg2.keyboard.press("Tab")
        assert pg2.evaluate("document.activeElement.id") == "gconduseserver"
        pg2.keyboard.press("Enter")
        pg2.wait_for_selector("#gcondconflict", state="hidden", timeout=10000)
        assert pg2.input_value("#gload") == "3100"
        assert not errs1 and not errs2, (errs1, errs2)
    finally:
        ctx2.close()


def test_keep_failure_is_said_on_screen(gw, br, plate_file):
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
    try:
        pg2 = ctx2.new_page()
        pg2.add_init_script("(()=>{const s=Storage.prototype.setItem;Storage.prototype.setItem=function(k,v){if(String(k).includes('condconf'))throw new Error('blocked');return s.apply(this,arguments)}})()")
        pg2.goto(gw[0] + f"/physics?target={tid}&project=prj-rv")
        pg2.wait_for_function(_READY, timeout=30000)
        pg2.evaluate(_CAP)
        _aux(pg2, "cond", False)
        _type_load(pg1, 3100)
        pg1.wait_for_function("window.__cond.some(c=>c.load===3100&&c.status===200)", timeout=15000)
        _type_load(pg2, 3200)
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=15000)
        assert "임시 보관하지 못했습니다" in pg2.inner_text("#gcondconftext")
        assert pg2.input_value("#gload") == "3200"
    finally:
        ctx2.close()


@pytest.mark.parametrize("field,value", [("project", "prj-other"), ("v", 0), ("scope", "0123456789abcdef"), ("target", "tgt-000000000000")])
def test_kept_conflict_is_restored_only_for_the_same_user_project_target_and_format(gw, br, plate_file, field, value):
    pg1, pg2, ctx2, errs1, errs2 = _two(gw, br, plate_file)
    try:
        pg2.wait_for_selector("#gcondconflict:not([hidden])", timeout=10000)
        key = pg2.evaluate(_KEYS)
        assert len(key) == 1
        rec = pg2.evaluate("(k)=>JSON.parse(localStorage.getItem(k))", key[0])
        assert rec["v"] >= 1 and rec["project"] == "prj-rv" and rec["target"] and rec["scope"], rec   # 보관분에 형식 버전·프로젝트·대상·사용자 범위가 있다
        pg2.evaluate("(a)=>{const r=JSON.parse(localStorage.getItem(a[0]));r[a[1]]=a[2];localStorage.setItem(a[0],JSON.stringify(r))}", [key[0], field, value])
        pg2.reload()
        pg2.wait_for_function(_READY, timeout=30000)
        pg2.evaluate(_ACTS)
        pg2.wait_for_timeout(1500)
        assert pg2.evaluate("window.__gen.W.conf") is None                                         # 범위가 다르면 복원하지 않는다
        assert pg2.evaluate("window.__gen.W.T.conditions.load_n") == 3100 and pg2.evaluate("window.__acts.length") == 0
        assert pg2.evaluate(_KEYS) == key                                                          # 남의 보관분을 지우지도 않는다
        assert not errs1 and not errs2, (errs1, errs2)
    finally:
        ctx2.close()

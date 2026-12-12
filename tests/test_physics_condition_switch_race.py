"""보 조건 '적용 저장'과 '계산 결과 저장'이 프로젝트 전환 뒤에 도착해도 A 요청은 A에만 귀속되고 B 서버 저장본·B 화면에 A 값이 없다.
대조군: 같은 B를 A의 대기 요청 없이 열었을 때의 서버 개정·하중. 합성 데이터, 개발창 자체 조작."""
import json
import urllib.request

import pytest

from phys_panel import edit_beam
from test_phys3d_integ_screen import env, browser, _open, _first_saved  # noqa: F401

sync_api = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


def _srv(base, sid):
    j = json.load(urllib.request.urlopen(base + "/api/session?id=" + sid))
    return {"rev": j.get("revision"), "load": j["state"]["params"]["beam"]["load_n"]}


def _screen(pg):
    return pg.evaluate("({sid:window.__phys.CH.sid,rev:window.__phys.CH.rev,load:window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N,field:document.getElementById('c_load_n').value})")


def _calculated_and_saved(pg, load, base):
    """조건 적용·계산이 모두 끝나고 그 결과까지 서버에 저장될 때까지 기다린다(저장 응답만 보고 '준비됨'으로 읽으면 결과 없는 저장본이 B가 된다)."""
    edit_beam(pg, load)
    pg.wait_for_function(f"window.__phys.S.data.geometry.parts.find(p=>p.kind==='load').magnitude_N==={load}", timeout=30000)
    sid = _first_saved(pg)
    last = None
    for _ in range(30):
        cur = _srv(base, sid)
        if cur == last and pg.evaluate("document.getElementById('sessid').dataset.state") == "saved":
            return sid
        last = cur
        pg.wait_for_timeout(1000)
    return sid


def _prepare(browser, base):
    a = _open(browser, base + "/?example=beam")
    sid_a = _calculated_and_saved(a, 1100, base)
    b = _open(browser, base + "/?example=beam")
    sid_b = _calculated_and_saved(b, 2200, base)
    b.close()
    return a, sid_a, sid_b


def _settle(pg):
    """복원이 끝나 화면이 더 바뀌지 않을 때까지(1초 간격 두 번 같은 값) 기다린다. 느린 CI에서 복원 진행 중의 값을 '전'으로 읽지 않게 한다."""
    pg.wait_for_timeout(1500)
    last = None
    for _ in range(20):
        cur = _screen(pg)
        if cur == last:
            return
        last = cur
        pg.wait_for_timeout(1000)


def test_control_opening_b_without_pending_requests_is_stable(env, browser):  # noqa: F811
    a, sid_a, sid_b = _prepare(browser, env["base"])
    a.evaluate("sid=>window.__phys.restoreSession(sid)", sid_b)
    a.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=15000)
    _settle(a)
    s1, v1 = _srv(env["base"], sid_b), _screen(a)
    _settle(a)
    s2, v2 = _srv(env["base"], sid_b), _screen(a)
    assert s2 == s1, ("서버 변화", s1, s2)
    assert v2 == v1, ("화면 변화", v1, v2)
    assert s1["load"] == 2200 and v1["load"] == 2200, (s1, v1)


@pytest.mark.parametrize("order", ["in_order", "reverse", "apply_only", "calc_only"])
def test_pending_a_saves_do_not_touch_b(env, browser, order):  # noqa: F811
    base = env["base"]
    a, sid_a, sid_b = _prepare(browser, base)
    held = []
    a.route("**/api/session", lambda route: held.append(route) if route.request.method == "POST" else route.continue_())
    if order == "calc_only":
        edit_beam(a, 1300, calc=False)
        for r in held: r.continue_()
        held.clear()
        a.wait_for_timeout(1000)
        a.evaluate("document.getElementById('condcalc').click()")                     # 계산 결과 저장만 붙잡는다
    elif order == "apply_only":
        edit_beam(a, 1300, calc=False)
    else:
        edit_beam(a, 1300)
    for _ in range(60):
        if held and (order in ("apply_only", "calc_only") or len(held) >= 2):
            break
        a.wait_for_timeout(100)
    n_held = len(held)
    assert n_held >= 1
    a.evaluate("sid=>window.__phys.restoreSession(sid)", sid_b)
    a.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=15000)
    _settle(a)
    before_srv, before_scr = _srv(base, sid_b), _screen(a)
    seq = held if order != "reverse" else list(reversed(held))
    for r in seq:
        try:
            r.continue_()
        except Exception:
            pass
        a.wait_for_timeout(400)
    a.unroute("**/api/session")
    _settle(a)
    after_srv, after_scr = _srv(base, sid_b), _screen(a)
    print("RACE", order, "held", n_held, "B srv", before_srv, "->", after_srv, "B screen", before_scr, "->", after_scr, "A srv", _srv(base, sid_a))
    assert after_srv == before_srv, (order, before_srv, after_srv)                      # B 서버 저장본(개정·하중) 불변
    assert after_scr["sid"] == sid_b and after_scr["load"] == 2200 and after_scr["field"] == "2200", after_scr   # B 화면에 A 값 없음
    assert after_scr["rev"] == before_scr["rev"], (before_scr, after_scr)
    assert _srv(base, sid_a)["load"] == 1300                                          # A 요청은 A에 귀속
    a.close()

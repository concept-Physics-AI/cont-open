"""C07: 먼저 요청한 결과 A의 응답이 나중에 고른 결과 B보다 늦게 도착해도 화면은 B에 머문다(실제 브라우저, 실제 계산)."""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("gmsh")
from test_physics_plate_flow import _aux, br, gw, plate_file  # noqa: F401,E402  (fixtures)


def _two_results(gw, br, plate_file, vp, mobile):
    pg = br.new_page(viewport={"width": vp[0], "height": vp[1]})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(gw + "/physics?project=prj-late")
    pg.wait_for_selector("#gentry:not([hidden])", timeout=20000)
    pg.set_input_files("#ent_file", str(plate_file))
    pg.wait_for_selector("#gws:not([hidden])", timeout=60000)
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.solver.supported === true", timeout=30000)
    refs = pg.evaluate("window.__gen.W.T.solver.refs")
    end_x1 = next(int(k) for k, v in refs.items() if v == "edge.x1")
    pg.evaluate(f"window.__gen.select({end_x1})")
    ids = []
    for load in ("5000", "10000"):
        _aux(pg, "cond", mobile)
        pg.select_option("#gmat", "steel")
        pg.fill("#gload", load)
        pg.click("#gsetface")
        pg.click("#gcalc")
        pg.wait_for_function("(n)=>window.__gen.W.T.runs.filter(r=>r.state==='done').length>=n", arg=len(ids) + 1, timeout=120000)
        ids.append(pg.evaluate("window.__gen.W.T.runs.filter(r=>r.state==='done').at(-1).result_id"))
    return pg, errs, ids


def _delay_a(pg, a):
    pg.evaluate("""(a)=>{const f=window.fetch;window.fetch=(u,o)=>{const p=f(u,o);return String(u).includes('/api/target/result')&&String(u).includes('result='+a)?p.then(r=>new Promise(res=>setTimeout(()=>res(r),1500))):p}}""", a)


@pytest.mark.parametrize("vp,mobile", [((1440, 900), False), ((390, 844), True)])
def test_late_response_for_an_earlier_pick_does_not_replace_the_current_result(gw, br, plate_file, vp, mobile):
    pg, errs, (a, b) = _two_results(gw, br, plate_file, vp, mobile)
    assert a != b
    _delay_a(pg, a)                                                                  # A의 결과 응답만 1.5초 늦춘다. A를 고른 직후 B를 고른다.
    pg.evaluate("(a)=>{window.__gen.showResult(a)}", a)
    pg.evaluate("(b)=>window.__gen.showResult(b)", b)
    pg.wait_for_function("(b)=>window.__gen.W.field&&window.__gen.W.field.rid===b", arg=b, timeout=20000)
    pg.wait_for_timeout(2500)                                                        # A의 늦은 응답이 도착한 뒤
    assert pg.evaluate("window.__gen.W.field.rid") == b and pg.evaluate("window.__gen.W.show") == b
    assert errs == []


@pytest.mark.parametrize("vp,mobile", [((1440, 900), False), ((390, 844), True)])
def test_late_good_a_does_not_look_like_success_while_b_is_unavailable(gw, br, plate_file, vp, mobile):
    from cont.view.phys3d import gen_target as gt
    pg, errs, (a, b) = _two_results(gw, br, plate_file, vp, mobile)
    with gt.project_scope("prj-late"):
        run_b = next(r for r in gt._read(pg.evaluate("window.__gen.W.T.target_id"))["runs"] if r.get("result_id") == b)
        path = gt.root() / run_b["result_file"]
    path.write_bytes(path.read_bytes() + b" ")                                       # B는 열 수 없는 결과가 된다
    _delay_a(pg, a)
    pg.evaluate("(a)=>{window.__gen.showResult(a)}", a)
    pg.evaluate("(b)=>window.__gen.showResult(b)", b)
    _aux(pg, "evid", mobile)                                                          # 390px: 결과 패널을 연다(한 번에 한 보조창)
    pg.wait_for_selector("#gresult[data-state=unavailable]", timeout=20000)
    pg.wait_for_timeout(2500)                                                        # 늦은 A(정상)가 도착한 뒤에도
    assert pg.get_attribute("#gresult", "data-state") == "unavailable" and pg.get_attribute("#gresult", "data-result") == b
    assert pg.evaluate("window.__gen.W.field") is None and pg.query_selector("#gvm") is None
    assert errs == []

"""후보 A: 결과 파일 상태가 결과 탭에 실제로 보인다(PC 1440·390px, 실제 계산). 정상=파일 확인됨, 해시 없는 예전 결과=참고 열람, 바뀜·읽기 불가=숫자와 색을 보이지 않고 안내."""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("gmsh")
from cont.view.phys3d import gen_target as gt  # noqa: E402
from test_physics_plate_flow import _aux, br, gw, plate_file  # noqa: F401,E402  (fixtures)

PROJECT = "prj-ui"


def _files():
    with gt.project_scope(PROJECT):
        return sorted(gt.root().glob("*.result.json"))


def _show(pg, rid):
    pg.evaluate("(r)=>window.__gen.showResult(r)", rid)


@pytest.mark.parametrize("vp,mobile", [((1440, 900), False), ((390, 844), True)])
def test_result_file_states_are_visible_in_the_result_tab(gw, br, plate_file, vp, mobile):
    pg = br.new_page(viewport={"width": vp[0], "height": vp[1]})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(gw + f"/physics?project={PROJECT}")
    pg.wait_for_selector("#gentry:not([hidden])", timeout=20000)
    pg.set_input_files("#ent_file", str(plate_file))
    pg.wait_for_selector("#gws:not([hidden])", timeout=60000)
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.solver.supported === true", timeout=30000)
    refs = pg.evaluate("window.__gen.W.T.solver.refs")
    end_x1 = next(int(k) for k, v in refs.items() if v == "edge.x1")
    pg.evaluate(f"window.__gen.select({end_x1})")
    _aux(pg, "cond", mobile)
    pg.select_option("#gmat", "steel")
    pg.fill("#gload", "5000")
    pg.click("#gsetface")
    pg.click("#gcalc")
    pg.wait_for_selector("#gresult[data-state=current]", state="attached", timeout=120000)
    _aux(pg, "evid", mobile)
    rid = pg.get_attribute("#gresult", "data-result")
    tid = pg.evaluate("window.__gen.W.T.target_id")

    # 1) 정상: 파일 확인됨(물리 타당성 주장 아님)과 숫자·색이 있다
    pg.wait_for_selector("#gresult .gfilechip[data-integrity=verified]", timeout=20000)
    assert "파일 확인됨" in pg.inner_text("#gresult") and pg.query_selector("#gvm")

    # 2) 파일이 바뀐 경우: 숫자도 색도 보이지 않고 이유를 알려 준다
    (path,) = _files()
    good = path.read_bytes()
    path.write_bytes(good + b" ")
    _show(pg, rid)
    pg.wait_for_selector("#gresult[data-state=unavailable]", timeout=20000)
    txt = pg.inner_text("#gresult")
    assert "결과 파일을 확인할 수 없습니다" in txt and "자동으로 다시 계산하지 않습니다" in txt
    assert pg.query_selector("#gvm") is None and pg.evaluate("window.__gen.W.field") is None and pg.evaluate("document.querySelector('#glegend').hidden") is True
    assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")      # 390px에서도 가로 스크롤이 없다
    assert path.read_bytes() == good + b" "                                                  # 화면이 파일을 고치지 않는다

    # 3) 되돌리면 다시 열린다
    path.write_bytes(good)
    _show(pg, rid)
    pg.wait_for_selector("#gresult .gfilechip[data-integrity=verified]", timeout=20000)

    # 4) 해시 기록이 없던 예전 결과: 열리되 '파일 확인됨'이 아니다
    def f(rec):
        for r in rec["runs"]:
            r.pop("result_sha256", None)
    with gt.project_scope(PROJECT):
        gt._mutate(tid, f)
    pg.evaluate("window.__gen.reload()")
    _show(pg, rid)
    pg.wait_for_selector("#gresult .gfilechip[data-integrity=unverified_legacy]", timeout=20000)
    assert "예전 결과 · 파일 확인 정보 없음" in pg.inner_text("#gresult") and "파일 확인됨" not in pg.inner_text("#gresult")

    # 5) 해석할 수 없는 파일은 '바뀜'과 다른 분류로 안내된다
    path.write_bytes(b"{not json")
    _show(pg, rid)
    pg.wait_for_selector("#gresult[data-state=unavailable][data-code=unreadable]", timeout=20000)
    assert errs == []

"""후보 A: 열 수 없는 결과가 이력·비교표에 정상 수치로 남지 않고, [계산]으로 새로 계산하면 실제로 다시 열린다(PC 1440·390px, 실제 계산)."""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
pytest.importorskip("gmsh")
from cont.view.phys3d import gen_target as gt  # noqa: E402
from test_physics_plate_flow import _aux, br, gw, plate_file  # noqa: F401,E402  (fixtures)

PROJECT = "prj-cons"


def _calc(pg, mobile, load, n_done):
    """계산을 눌러 완료 n건이 될 때까지 기다린다. 직전 계산의 화면 갱신과 겹쳐 '다른 곳에서 먼저 바뀌었습니다'(개정 충돌)로 거절되면 안내대로 다시 누른다(사용자가 하는 동작)."""
    for attempt in range(3):
        # 직전 계산의 결과 표시(showResult)와 입력칸 갱신이 끝난 뒤에 입력한다. 끝나기 전에 쓴 값은 저장된 조건으로 되돌려질 수 있다(실제로 CI에서 이 때문에 같은 입력이 재사용되어 계산이 시작되지 않았다)
        pg.wait_for_function("!document.querySelector('#gcalc').disabled && (!window.__gen.W.T.runs.some(r=>r.state==='done') || window.__gen.W.field || window.__gen.W.fileErr)", timeout=60000)
        _aux(pg, "cond", mobile)
        pg.select_option("#gmat", "steel")
        pg.fill("#gload", load)
        pg.click("#gsetface")
        if pg.input_value("#gload") != load:                                              # 입력이 되돌려졌으면 계산하지 않고 다시 입력한다
            continue
        pg.click("#gcalc")
        try:
            pg.wait_for_function("(n)=>window.__gen.W.T.runs.filter(r=>r.state==='done').length>=n || /다른 곳에서 먼저/.test(window.__gen.W.calcMsg||'')", arg=n_done, timeout=120000)
        except Exception:
            print("DIAG", pg.evaluate("JSON.stringify({runs:window.__gen.W.T.runs.map(r=>[r.run_id,r.state,r.reason,r.reused_from]),msg:window.__gen.W.calcMsg,load:document.querySelector('#gload').value,dis:document.querySelector('#gcalc').disabled})"))
            raise
        if pg.evaluate("(n)=>window.__gen.W.T.runs.filter(r=>r.state==='done').length>=n", n_done):
            return
        pg.evaluate("window.__gen.W.calcMsg=''")
    raise AssertionError("계산이 3번 시도 뒤에도 시작되지 않았다")


@pytest.mark.parametrize("vp,mobile", [((1440, 900), False), ((390, 844), True)])
def test_damaged_result_is_not_shown_as_a_normal_value_and_recalculation_really_recovers(gw, br, plate_file, vp, mobile):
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
    _calc(pg, mobile, "5000", 1)
    _calc(pg, mobile, "10000", 2)
    _aux(pg, "evid", mobile)
    runs = pg.evaluate("window.__gen.W.T.runs.filter(r=>r.state==='done').map(r=>r.result_id)")
    assert len(set(runs)) == 2
    pg.wait_for_selector("#gcmptable", timeout=20000)                                   # 정상일 때는 비교표가 있다
    assert pg.evaluate("window.__gen.W.T.runs.every(r=>r.state!=='done'||r.file_state==='ok')")

    # 첫 결과의 파일을 손상시킨다
    with gt.project_scope(PROJECT):
        path = gt.root() / f"{pg.evaluate('window.__gen.W.T.target_id')}.{runs[0].replace('res-', '')}.result.json"
        if not path.exists():
            (path,) = [p for p in gt.root().glob("*.result.json") if runs[0].replace("res-", "") in p.name]
    good = path.read_bytes()
    path.write_bytes(good + b" ")
    pg.evaluate("window.__gen.reload()")
    _aux(pg, "tree", mobile)                                                            # 실행 이력은 '대상' 패널에 있다
    pg.wait_for_selector("#gruns .gfilebad[data-filestate=changed]", timeout=20000)
    row = pg.query_selector(f"#gruns li:has(button[data-res='{runs[0]}'])")
    assert "결과 파일을 확인할 수 없습니다" in row.inner_text() and "MPa" not in row.inner_text()        # 이력 줄에 정상 수치가 없다
    other = pg.query_selector(f"#gruns li:has(button[data-res='{runs[1]}'])")
    assert "MPa" in other.inner_text() and "gfilebad" not in (other.inner_html())                      # 온전한 결과는 그대로
    _aux(pg, "evid", mobile)
    assert pg.query_selector("#gcmptable") is None                                                       # 확인 못한 수치를 비교에 쓰지 않는다
    assert "비교에서 뺐습니다" in pg.inner_text("#gcompare")
    assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")

    # 안내대로 [계산]으로 새로 계산하면 같은 결과가 실제로 다시 열린다(손상된 결과를 재사용하지 않는다)
    n_before = pg.evaluate("window.__gen.W.T.runs.length")
    _calc(pg, mobile, "5000", 3)
    assert pg.evaluate("window.__gen.W.T.runs.length") == n_before + 1
    last = pg.evaluate("(()=>{const r=window.__gen.W.T.runs.at(-1);return {state:r.state,reused:!!r.reused_from,fs:r.file_state,rid:r.result_id}})()")
    assert last["state"] == "done" and not last["reused"] and last["fs"] == "ok" and last["rid"] == runs[0], last
    pg.evaluate("window.__gen.reload()")
    pg.wait_for_function("window.__gen.W.T.runs.every(r=>r.state!=='done'||r.file_state==='ok')", timeout=20000)
    assert pg.query_selector("#gruns .gfilebad") is None
    _aux(pg, "evid", mobile)
    pg.wait_for_selector("#gcmptable", timeout=20000)                                    # 비교표가 다시 생긴다
    pg.evaluate("(r)=>window.__gen.showResult(r)", runs[0])
    pg.wait_for_selector("#gresult .gfilechip[data-integrity=verified]", timeout=20000)
    assert errs == []

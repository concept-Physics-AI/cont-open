"""재료 응답이 늦게 와도 입력 중인 하중 요소·포커스를 바꾸지 않는다.

3000→5000 CI 사례의 원인 확정 시험이 아니라 독립적으로 재현한 입력 중단 결함이다.
실제 서버·합성 STEP을 쓰고 AI·계산은 호출하지 않는다.
"""
import os

import pytest
from playwright.sync_api import sync_playwright

from test_physics_review_flow import ARGS, _open, gw, plate_file
from test_physics_review_language import _GATE, _gate, _release
from test_physics_ui_v28 import _aux

pytestmark = pytest.mark.browser


@pytest.fixture()
def br():
    with sync_playwright() as p:
        options = {"args": ARGS}
        if os.environ.get("CONT_TEST_CHROMIUM"):
            options["executable_path"] = os.environ["CONT_TEST_CHROMIUM"]
        browser = p.chromium.launch(**options)
        yield browser
        browser.close()


@pytest.mark.parametrize("vp,mobile", [((1440, 900), False), ((390, 844), True)])
def test_delayed_material_reply_preserves_load_edit_focus(gw, br, plate_file, vp, mobile):
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    refs = pg.evaluate("window.__gen.W.T.solver.refs")
    pid = next(int(k) for k, v in refs.items() if v == "edge.x1")
    pg.click(f"#gtreebody button[data-part='{pid}']")
    _aux(pg, "cond", mobile)
    pg.evaluate(_GATE)
    _gate(pg, "after", "b.action==='material'")
    pg.select_option("#gmat", "steel")
    pg.wait_for_function("window.__gate.held===1")
    pg.fill("#gload", "3000")
    pg.evaluate("window.__editingLoad=document.getElementById('gload')")
    assert pg.evaluate("document.activeElement===window.__editingLoad")
    before = pg.evaluate("window.__gen.W.T.runs.length")
    calls = len(prov.seen)
    _release(pg)
    pg.wait_for_function("(p)=>!!window.__gen.W.T.materials[String(p)]", arg=pid)
    assert pg.evaluate("window.__editingLoad===document.getElementById('gload')"), "late material reply replaced the input node"
    assert pg.evaluate("document.activeElement===window.__editingLoad"), "late material reply stole keyboard focus"
    pg.keyboard.press("End")
    pg.keyboard.type("1")
    assert pg.input_value("#gload") == "30001"
    assert pg.evaluate("window.__gen.W.form.load") == 30001
    assert pg.evaluate("window.__gen.W.T.runs.length") == before
    assert len(prov.seen) == calls
    assert not errs, errs

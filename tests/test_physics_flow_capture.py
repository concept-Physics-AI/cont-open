"""Physics 실행→결과→이력→재열기 흐름의 PC·390px 캡처와 조작 기록(합성 데이터·테스트 모드, 격리 서버). 캡처는 CONT_EVIDENCE_DIR/captures/<CONT_CAPTURE_LABEL>/ 에 쓴다.
캡처가 있다는 것이 조작 성공을 뜻하지 않는다: 아래 단언이 조작 결과를 확인한다."""
import json
import os
import pathlib

import pytest

from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401
from test_beam_roundtrip_ui import gateway  # noqa: F401
from test_reviews_ui import _open_beam, _get

sync_api = pytest.importorskip("playwright.sync_api")
ARGS = ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
OUT = os.environ.get("CONT_EVIDENCE_DIR")


@pytest.mark.skipif(not OUT, reason="CONT_EVIDENCE_DIR 없음: 캡처를 저장하지 않는 실행에서는 건너뜀(허용된 skip, 캡처 증거 없음)")
@pytest.mark.parametrize("vp", [("pc", 1440, 900), ("m390", 390, 844)])
def test_physics_run_result_history_reopen_with_captures(gateway, vp):
    name, w, h = vp
    base, rec, prov, tmp = gateway
    api = f"{base}/physics-api/api"
    d = pathlib.Path(OUT) / "captures" / os.environ.get("CONT_CAPTURE_LABEL", "unlabeled"); d.mkdir(parents=True, exist_ok=True)
    log = []

    def shot(pg, step):
        pg.screenshot(path=str(d / f"{name}-{step}.png"), full_page=False)
        log.append({"viewport": name, "step": step, "overflow_x": pg.evaluate("document.documentElement.scrollWidth>document.documentElement.clientWidth")})

    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": w, "height": h}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        sid = _open_beam(pg, base, rec)
        pg.wait_for_selector("#revbar", state="visible", timeout=15000)
        shot(pg, "1-open-uncalculated")
        pg.wait_for_selector("#recalcnow", state="visible", timeout=20000)
        pg.click("#recalcnow")
        pg.wait_for_function("!!window.__phys.S.data", timeout=90000)
        pg.wait_for_selector("#revload", state="detached", timeout=1000) if pg.locator("#revload").count() else None
        cur = _get(f"{api}/session?id={sid}")["state"]["result_refs"]["current"]
        pg.wait_for_timeout(800)
        shot(pg, "2-result")
        pg.click("#revhist")
        pg.wait_for_selector("#revhistlist li", timeout=15000)
        shot(pg, "3-history")
        pg.click("#revhistlist li button")
        pg.wait_for_selector("#revhistlist .histres", timeout=15000)
        pg.wait_for_function("document.querySelector('#revhistlist .histres').textContent.length>0")
        shot(pg, "4-history-result-open")
        assert _get(f"{api}/session?id={sid}")["state"]["result_refs"]["current"]["run_id"] == cur["run_id"]    # 이력 열기는 현재 결과를 바꾸지 않는다
        pg.reload()
        pg.wait_for_function("!!window.__phys.S.data", timeout=60000)
        pg.wait_for_timeout(800)
        shot(pg, "5-after-reload")
        ref = pg.evaluate("()=>window.__phys.S.data.result_ref.run_id")
        assert ref == cur["run_id"] and not errs
        log.append({"viewport": name, "reopened_run_id": ref, "server_current_run_id": cur["run_id"]})
        (d / f"{name}-flow.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
        b.close()


def test_mobile_more_menu_folds_secondary_actions_and_returns_focus_on_escape(gateway):
    base, rec, prov, tmp = gateway
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pc = b.new_page(viewport={"width": 1440, "height": 900})
        _open_beam(pc, base, rec); pc.wait_for_selector("#revbar", state="visible", timeout=15000)
        assert pc.is_visible("#revren") and pc.is_visible("#revcmp") and not pc.is_visible("#revmore")          # 데스크톱은 그대로
        mb = b.new_page(viewport={"width": 390, "height": 844})
        _open_beam(mb, base, rec); mb.wait_for_selector("#revbar", state="visible", timeout=15000)
        assert mb.is_visible("#revrun") and mb.is_visible("#revhist") and mb.is_visible("#revmore")
        assert not mb.is_visible("#revren") and not mb.is_visible("#revcmp") and not mb.is_visible("#shot")
        assert mb.get_attribute("#revmore", "aria-expanded") == "false"
        mb.click("#revmore")
        assert mb.is_visible("#revren") and mb.is_visible("#revcmp") and mb.get_attribute("#revmore", "aria-expanded") == "true"
        assert mb.evaluate("document.documentElement.scrollWidth<=document.documentElement.clientWidth")
        mb.keyboard.press("Escape")
        assert not mb.is_visible("#revren") and mb.evaluate("document.activeElement.id") == "revmore"
        b.close()

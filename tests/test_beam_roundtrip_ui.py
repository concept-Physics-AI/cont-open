"""보 왕복: Studio 보 → Physics(명시적 확인·계산) → FAB 고정 → Studio로 같은 보 열기. 합성 데이터·테스트용 응답이며 실제 모델 확인이 아니다.
같은 프로젝트·같은 Studio 결과 ID·같은 Physics 세션 개정·같은 결과(run_id)가 끝까지 이어지는지, 조회·이동에서 모델 호출이 늘지 않는지 본다."""
import json
import urllib.request

import pytest

from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401
from test_link_open_ui import gateway  # noqa: F401
from phys_panel import show

sync_api = pytest.importorskip("playwright.sync_api")


def _get(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        return r.status, json.loads(r.read())


def test_beam_round_trip_keeps_project_target_revision_and_result(gateway):
    base, rec, prov, tmp = gateway
    calls0 = prov.calls
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        # 1) Studio 보 → Physics: 확인한 값만 열고 새 계산은 하지 않는다
        pg.goto(f"{base}/physics/?project=prj-001&result={rec['id']}")
        pg.wait_for_selector("#lkp table", timeout=20000)
        for cb in pg.locator("#lkp input[type=checkbox]").all():
            cb.check()
        pg.locator("#lkp input[type=text][aria-label='탄성계수 E (MPa)']").fill("210000")
        pg.click("#lkp button")
        pg.wait_for_url("**session=*")
        sid = pg.url.split("session=")[1].split("&")[0]
        pg.wait_for_function("document.getElementById('ri_sid')&&document.getElementById('ri_sid').textContent.length>3", timeout=30000)
        pg.wait_for_function("window.__phys&&window.__phys.S", timeout=30000)
        j0 = _get(f"{base}/physics-api/api/session?id={sid}")[1]
        assert not (j0["state"].get("result_refs") or {}).get("current")                       # 열기만으로는 계산 결과가 없다
        # 2) 명시적 계산 → 결과 참조가 세션에 남는다
        pg.wait_for_selector("#recalcnow", state="visible", timeout=20000)
        pg.click("#recalcnow")                                                                  # 명시적 계산: 새 세션은 결과가 없는 상태에서 시작한다
        pg.wait_for_function("!window.__phys.S.fromSaved&&!!window.__phys.S.data", timeout=90000)
        for _ in range(100):
            j1 = _get(f"{base}/physics-api/api/session?id={sid}")
            if (j1[1]["state"].get("result_refs") or {}).get("current"):
                break
            pg.wait_for_timeout(200)
        st1 = j1[1]["state"]
        cur = st1["result_refs"]["current"]
        assert st1["link"]["studio_result"]["id"] == rec["id"] and st1["link"]["project_id"] == "prj-001"
        # 3) FAB에 고정(이 시점의 결과 본문 사본)
        pg.wait_for_selector("#fabpin", state="visible", timeout=10000)
        pg.click("#fabpin")
        pg.wait_for_function("/고정해 담았습니다/.test(document.getElementById('fabpinnote').textContent)", timeout=20000)
        board = _get(f"{base}/api/fab/board?project=prj-001")[1]
        pins = [i for i in board["items"] if i.get("pin")]
        assert len(pins) == 1 and pins[0]["state"] == "ok"
        assert cur, "계산 뒤 세션에 결과 참조가 남아야 한다"
        assert pins[0]["current_version"] == j1[1]["revision"]                                   # 고정한 Physics 세션 개정
        assert pins[0]["studio_url"] == f"/?result={rec['id']}&project=prj-001"                  # 같은 프로젝트·같은 Studio 결과로 돌아가는 주소
        # 4) FAB 내 작업 화면의 링크로 Studio에서 같은 보를 연다
        pg.goto(f"{base}/fab/board?project=prj-001")
        pg.wait_for_selector("a.b:has-text('Studio에서 이 보 보기')", timeout=15000)
        pg.click("a.b:has-text('Studio에서 이 보 보기')")
        pg.wait_for_url("**result=*")
        pg.wait_for_function("document.querySelector('[role=dialog]:not([hidden])')||document.querySelector('.vw:not([hidden])')||document.getElementById('viewer')", timeout=20000)
        body = pg.inner_text("body")
        assert "찾지 못했습니다" not in body
        b.close()
    assert not errs, errs
    assert prov.calls == calls0                                                               # 이동·조회·고정 어디에서도 대화 모델을 부르지 않았다

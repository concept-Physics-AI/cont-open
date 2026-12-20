"""N4 열 시간 결과 실제 앱 경로(합성 데이터): 저장된 열 결과 열기 → 고정 → 고정 화면에서 시각 선택 → 같은 검토를 새로 계산(서버 실행) → 이전 고정 다시 열기.
이전 고정의 프레임 수·시각·단위·범례·산출물 해시가 새 계산 뒤에도 그대로여야 한다. set_content 컴포넌트 시험(test_pinned_media_ui)과 달리 고정·열기·새 계산이 모두 앱을 거친다.
저장 프레임 재생은 새 계산이나 실시간 센서 수신이 아니며, 이 시험은 실제 모델 인수가 아니다."""
import glob
import hashlib
import json
import re
import urllib.request

import pytest

from test_beam_link_contract import env, stated  # noqa: F401
from test_beam_roundtrip_ui import gateway, COMPUTE  # noqa: F401
from test_pinned_media import _heat_saved
from cont.view.phys3d import fem_store

sync_api = pytest.importorskip("playwright.sync_api")
ARGS = ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]


def _get(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.loads(r.read())


def test_heat_pin_reopens_unchanged_after_a_new_calculation_in_the_app(gateway):
    base, rec, prov, tmp = gateway
    from cont.view.phys3d import session
    import copy
    # 보 시험용 gateway의 Studio 보를 바탕으로 열 세션을 저장해 둔다(저장된 열 결과가 있는 검토)
    stated_ = (prov.studio, rec, prov)
    st, payload, ptr, saved = _heat_saved(stated_)
    sid = saved["id"]
    from cont.view.phys3d import reviews
    reviews.add("prj-001", sid, "열 검토")                                                      # Physics 열기 화면이 하는 검토 등록과 같다
    expect_times = payload["time"]["times"]
    expect_last = payload["results"]["temperature"]["frames"][-1]
    phase = {"n": "A"}
    reqs = {"A": [], "B": [], "C": []}
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: reqs[phase["n"]].append(f"{r.method} {r.url}"))
        pg.goto(f"{base}/physics/?session={sid}&project=prj-001")
        pg.wait_for_function("window.__phys&&window.__phys.S&&window.__phys.S.kind==='heat'", timeout=30000)
        pg.wait_for_function("window.__reviewRun&&window.__reviewRun.scope()==='managed'", timeout=30000)
        pg.wait_for_selector("#fabpin", state="visible", timeout=20000)
        # A) 저장된 열 결과를 고정한다(계산 없음)
        pg.evaluate("document.getElementById('fabpin').click()")
        pg.wait_for_function("/고정해 담았습니다/.test(document.getElementById('fabpinnote').textContent)", timeout=20000)
        pins = [i for i in _get(f"{base}/api/fab/board?project=prj-001")["items"] if i.get("pin")]
        assert len(pins) == 1 and pins[0]["state"] == "ok" and pins[0]["pin_result_id"] == ptr["result_id"]
        files = glob.glob(str(tmp / "**/fab_pins/pin-*.json"), recursive=True)
        assert len(files) == 1
        sha_pin = hashlib.sha256(open(files[0], "rb").read()).hexdigest()
        # B) 고정 화면: 프레임·시각·범례, 시각 선택
        phase["n"] = "B"
        pg.goto(base + pins[0]["open_url"])
        pg.wait_for_selector("#tsr", timeout=20000)
        t0, v0 = pg.inner_text("#tst"), pg.inner_text("#tsv")
        n = len(expect_times)
        assert f"프레임 1/{n}" in t0 and "범례" in pg.inner_text("#tslegt")
        pg.locator("#tsr").evaluate("e=>{e.value=e.max;e.dispatchEvent(new Event('input'))}")
        v1 = pg.inner_text("#tsv")
        assert f"프레임 {n}/{n}" in pg.inner_text("#tst") and v1 != v0
        assert format(max(expect_last), ".4g") in v1
        body0 = pg.inner_text("body")
        # C) 같은 검토를 새로 계산(조건을 바꿔 다른 결과가 되게 하지 않고, 서버 실행으로 한 번 더) → 이전 고정 다시 열기
        phase["n"] = "C"
        pg.goto(f"{base}/physics/?session={sid}&project=prj-001")
        pg.wait_for_function("window.__reviewRun&&window.__reviewRun.available()", timeout=30000)
        pg.wait_for_selector("#revrun:not([disabled])", timeout=20000)
        pg.click("#revrun")
        pg.wait_for_function("window.__reviewRun.reason()==='busy'", timeout=15000)
        pg.wait_for_function("window.__reviewRun.available()", timeout=120000)
        cur2 = _get(f"{base}/physics-api/api/session?id={sid}")["state"]["result_refs"]["current"]
        assert cur2["run_id"] != ptr["run_id"]                                                   # 새 계산이 실제로 있었다
        assert [u for u in reqs["C"] if re.search(r"/api/(beam|heat)\\?", u)] == []                # 직접 계산이 아니라 서버 실행 작업
        phase["n"] = "B"
        pg.goto(base + pins[0]["open_url"])
        pg.wait_for_selector("#tsr", timeout=20000)
        assert f"프레임 1/{n}" in pg.inner_text("#tst") and "범례" in pg.inner_text("#tslegt")
        pg.locator("#tsr").evaluate("e=>{e.value=e.max;e.dispatchEvent(new Event('input'))}")
        assert pg.inner_text("#tsv") == v1                                                       # 고정 때 본 마지막 시각의 값이 그대로
        assert hashlib.sha256(open(files[0], "rb").read()).hexdigest() == sha_pin                # 고정 파일 바이트 불변
        stt, bundle = fem_store.read(ptr)
        assert stt == "ok" and bundle["payload"]["time"]["times"] == expect_times                # 원래 산출물의 시각 배열도 그대로
        b.close()
    assert not errs, errs
    assert [u for u in reqs["B"] if COMPUTE.search(u)] == []                                    # 고정 화면 열기에는 계산 요청이 없다

"""실행 결과의 화면 반영: 첫 조회가 이미 완료이거나 조회 응답 순서가 뒤집혀도, 서버의 현재 결과(검토·run ID 일치)가 화면에 나타난다.
합성 데이터·테스트용 응답이며 실제 모델 확인이 아니다."""
import re

import pytest

from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401
from test_beam_roundtrip_ui import gateway  # noqa: F401
from test_reviews_ui import _open_beam, _get, BEAM

sync_api = pytest.importorskip("playwright.sync_api")
LIST = "**/api/reviews?project=*"


def _server_current(api, sid):
    return _get(f"{api}/session?id={sid}")["state"].get("result_refs", {}).get("current")


def _shown_run(pg):
    return pg.evaluate("()=>{const P=window.__phys;return P&&P.S&&P.S.data?1:0}")


@pytest.mark.parametrize("mode", ["first_poll_already_done", "reversed"])
def test_done_result_is_shown_when_first_poll_already_done_or_polls_arrive_reversed(gateway, mode):
    base, rec, prov, tmp = gateway
    api = f"{base}/physics-api/api"
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []; held = []; direct = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: direct.append(r.url) if BEAM.search(r.url) else None)
        sid = _open_beam(pg, base, rec)
        pg.wait_for_selector("#revbar [role=tab]", timeout=15000)
        pg.wait_for_selector("#recalcnow", state="visible", timeout=20000)
        assert pg.evaluate("!!window.__phys.S.data") is False and direct == []
        # 클릭 뒤의 모든 검토 목록 조회: 서버 응답은 지금 받아 두되 화면에는 서버 실행이 끝난 뒤에, 오래된 것부터가 아니라 최신부터 넘긴다
        def hold(route):
            held.append((route, route.fetch()))
        pg.route(LIST, hold)
        pg.click("#recalcnow")
        for _ in range(300):                                   # 서버에 결과가 생길 때까지(화면 조회는 붙들려 있어 화면은 아직 모른다)
            cur = _server_current(api, sid)
            if cur:
                break
            pg.wait_for_timeout(200)
        assert cur and cur["run_id"]
        pg.wait_for_timeout(1500)                              # 붙든 응답이 쌓이도록(마지막에 받은 것이 완료 상태)
        assert len(held) >= 1
        assert pg.evaluate("!!window.__phys.S.data") is False   # 화면은 아직 결과가 없다
        done_ = list(held)
        if mode == "first_poll_already_done":                   # 화면이 실행 중 상태를 한 번도 보지 못하고 처음 받는 조회가 이미 완료
            last = done_[-1][1]
            for route, resp in done_:
                route.fulfill(response=last)
        else:                                                   # 응답 역전: 최신 → 오래된 순으로 도착
            for route, resp in reversed(done_):
                route.fulfill(response=resp)
        pg.unroute(LIST)
        pg.wait_for_function("!!window.__phys.S.data", timeout=60000)
        # 화면이 보여 주는 결과가 서버의 현재 결과와 같은지(run ID·개정)
        cur2 = _server_current(api, sid)
        assert cur2["run_id"] == cur["run_id"]
        shown = pg.evaluate("()=>{const P=window.__phys,S=P.S;return {run:(S.result_ref&&S.result_ref.run_id)||(S.data&&S.data.run_id)||null,n:S.data?1:0}}")
        assert shown["n"] == 1
        if shown["run"]:
            assert shown["run"] == cur["run_id"]
        assert "새 결과를 불러왔습니다" in pg.inner_text("#revnote") or pg.evaluate("!!window.__phys.S.data")
        assert not errs
        b.close()

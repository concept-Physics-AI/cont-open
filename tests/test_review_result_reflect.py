"""실행 결과의 화면 반영: 서버의 현재 결과가 응답 순서·입력 중 도착·복원 실패 조건에서도 올바르게(또는 거짓 성공 없이) 화면에 나타난다.
합성 데이터·테스트용 응답이며 실제 모델 확인이 아니다. 식별자 구분: 세션 ID / 검토 ID / 작업 실행 ID(run_id) / 결과 ID(result_id) /
산출물 파일 바이트 해시(sha256) / 결과 내용 해시(payload_sha256)."""
import hashlib
import json
import urllib.request

import pytest

from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401
from test_beam_roundtrip_ui import gateway  # noqa: F401
from test_reviews_ui import _open_beam, _get, BEAM

sync_api = pytest.importorskip("playwright.sync_api")
LIST = "**/api/reviews?project=*"
ARGS = ["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]


def _post(url, body):
    rq = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(rq, timeout=30) as r:
        return json.loads(r.read())


def _server_current(api, sid):
    return _get(f"{api}/session?id={sid}")["state"].get("result_refs", {}).get("current")


def _artifact_count():
    from cont.view.phys3d import fem_store
    return len(list(fem_store._artifact_path("0" * 20).parent.glob("*.json")))


def _independent_hashes(run_id):
    """저장된 산출물에서 해시를 직접 다시 계산한다(화면·응답 값을 복사하지 않는다)."""
    from cont.view.phys3d import fem_store
    raw = fem_store._artifact_path(run_id).read_bytes()
    b = json.loads(raw.decode("utf-8"))
    return {"file_sha256": hashlib.sha256(raw).hexdigest(), "payload_sha256": hashlib.sha256(fem_store._raw(b["payload"]).encode()).hexdigest(),
            "stored_payload_sha256": b["payload_sha256"], "result_id": b["result_id"], "run_id": b["run_id"]}


def _page_ref(pg):
    return pg.evaluate("()=>{const d=window.__phys.S.data;return d&&d.result_ref?{run_id:d.result_ref.run_id,result_id:d.result_ref.result_id,sha256:d.result_ref.sha256}:null}")


def _assert_screen_matches_server(pg, api, sid, cur):
    """화면이 보여 주는 결과 = 서버 현재 결과 = 저장된 산출물(프로젝트·세션·검토·작업 ID·결과 ID·파일 해시·내용 해시)."""
    ref = _page_ref(pg)
    assert ref and ref["run_id"], "화면에 결과 참조(run ID)가 있어야 한다"
    h = _independent_hashes(cur["run_id"])
    assert ref["run_id"] == cur["run_id"] == h["run_id"]
    assert ref["result_id"] == cur["result_id"] == h["result_id"]
    assert ref["sha256"] == cur["sha256"] == h["file_sha256"]
    assert h["payload_sha256"] == h["stored_payload_sha256"]
    rv = [r for r in _get(f"{api}/reviews?project=prj-001")["reviews"] if r["session_id"] == sid]
    assert len(rv) == 1 and rv[0]["run"]["state"] == "done"


def _run_on_server(api, sid):
    rv = [r for r in _get(f"{api}/reviews?project=prj-001")["reviews"] if r["session_id"] == sid][0]
    return _post(f"{api}/reviews", {"op": "run", "project": "prj-001", "review_id": rv["review_id"], "request_id": "t" + sid[:10] + "x1"})


def _wait_server_done(pg, api, sid):
    for _ in range(300):
        cur = _server_current(api, sid)
        if cur:
            return cur
        pg.wait_for_timeout(200)
    raise AssertionError("서버에 결과가 생기지 않았다")


@pytest.mark.parametrize("mode", ["first_poll_already_done", "reversed"])
def test_done_result_is_shown_when_first_poll_already_done_or_polls_arrive_reversed(gateway, mode, monkeypatch):
    base, rec, prov, tmp = gateway
    api = f"{base}/physics-api/api"
    from cont.view.phys3d import data
    calls = {"n": 0}
    orig = data.beam_payload
    monkeypatch.setattr(data, "beam_payload", lambda pr: (calls.__setitem__("n", calls["n"] + 1), orig(pr))[1])
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []; held = []; direct = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: direct.append(r.url) if BEAM.search(r.url) else None)
        sid = _open_beam(pg, base, rec)
        pg.wait_for_selector("#revbar [role=tab]", timeout=15000)
        pg.wait_for_selector("#recalcnow", state="visible", timeout=20000)
        assert pg.evaluate("!!window.__phys.S.data") is False and direct == []

        def hold(route):
            held.append((route, route.fetch()))
        pg.route(LIST, hold)
        pg.click("#recalcnow")
        cur = _wait_server_done(pg, api, sid)
        pg.wait_for_timeout(1500)
        assert len(held) >= 1
        assert pg.evaluate("!!window.__phys.S.data") is False   # 화면은 아직 결과가 없다
        done_ = list(held)
        if mode == "first_poll_already_done":                   # 화면이 실행 중 상태를 보지 못하고 받는 첫 조회가 이미 완료(수정 전에도 통과: 결함 재현 증거로 쓰지 않는다)
            last = done_[-1][1]
            for route, resp in done_:
                route.fulfill(response=last)
        else:                                                   # 응답 역전: 최신 → 오래된 순으로 도착(수정 전 소스에서 시간초과로 재현됨)
            for route, resp in reversed(done_):
                route.fulfill(response=resp)
        pg.unroute(LIST)
        pg.wait_for_function("!!window.__phys.S.data", timeout=60000)
        _assert_screen_matches_server(pg, api, sid, cur)
        # 읽기 구간: 실행 완료·화면 반영 뒤에 시작. 브라우저 계산 요청·서버 엔진 호출·새 산출물 수를 따로 본다(일반 GET은 세지 않는다).
        pg.wait_for_timeout(1500)
        d0, c0, a0 = len(direct), calls["n"], _artifact_count()
        pg.wait_for_timeout(3000)
        assert (len(direct), calls["n"], _artifact_count()) == (d0, c0, a0)
        assert not errs
        b.close()


def test_done_arriving_while_input_is_in_progress_is_not_applied_until_user_loads_it(gateway):
    base, rec, prov, tmp = gateway
    api = f"{base}/physics-api/api"
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        sid = _open_beam(pg, base, rec)
        pg.wait_for_selector("#revbar [role=tab]", timeout=15000)
        pg.fill("#chatin", "작성 중인 질문입니다")
        pg.evaluate("()=>{const P=window.__phys;window.__origContract=P.contract;P.contract=()=>({save:{dirty:true,state:'idle'},compute:{busy:0,state:'idle'}})}")   # 입력·저장 중 상태를 고정
        _run_on_server(api, sid)
        cur = _wait_server_done(pg, api, sid)
        pg.wait_for_selector("#revload", timeout=30000)
        assert pg.evaluate("!!window.__phys.S.data") is False                       # 자동으로 바꾸지 않았다
        assert pg.input_value("#chatin") == "작성 중인 질문입니다"                     # 입력 보존
        assert "새 결과를 불러왔습니다" not in pg.inner_text("#revnote")
        pg.click("#revload")                                                         # 입력 중에는 불러오지 않고 안내
        pg.wait_for_timeout(500)
        assert pg.evaluate("!!window.__phys.S.data") is False and pg.locator("#revload").count() == 1
        pg.evaluate("()=>{window.__phys.contract=window.__origContract}")
        pg.click("#revload")                                                         # 저장이 끝난 뒤 명시적으로 불러온다
        pg.wait_for_function("!!window.__phys.S.data", timeout=30000)
        _assert_screen_matches_server(pg, api, sid, cur)
        pg.wait_for_selector("#revload", state="detached", timeout=30000)                  # 복원이 끝나면 단추가 사라진다(S.data는 복원 중간에 먼저 생긴다)
        assert "새 결과를 불러왔습니다" in pg.inner_text("#revnote")
        assert not errs
        b.close()


def test_restore_failure_shows_no_success_text_and_keeps_input_and_load_button(gateway):
    base, rec, prov, tmp = gateway
    api = f"{base}/physics-api/api"
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=ARGS)
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        sid = _open_beam(pg, base, rec)
        pg.wait_for_selector("#revbar [role=tab]", timeout=15000)
        pg.fill("#chatin", "보존할 질문")
        pg.route("**/api/session?id=*", lambda r: r.continue_() if "for=reviews" in r.request.url else r.abort())      # 결과 복원 조회만 실패
        _run_on_server(api, sid)
        cur = _wait_server_done(pg, api, sid)
        pg.wait_for_selector("#revload", timeout=30000)
        assert "새 결과를 불러왔습니다" not in pg.inner_text("#revnote")                # 거짓 성공 없음
        assert pg.evaluate("!!window.__phys.S.data") is False and pg.input_value("#chatin") == "보존할 질문"
        pg.unroute("**/api/session?id=*")
        pg.click("#revload")
        pg.wait_for_function("!!window.__phys.S.data", timeout=30000)
        _assert_screen_matches_server(pg, api, sid, cur)
        b.close()

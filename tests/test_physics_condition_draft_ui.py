"""Physics 보 조건 입력: 값을 입력하고 Tab·패널 이동·Esc를 해도 조건 확정·계산은 0, 명시 '조건 적용'은 조건만 저장, 계산은 별도 버튼.
합성 데이터·테스트용 응답. 실제 모델·계산 확인이 아니다."""
import json
import re
import urllib.request

import pytest

from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401
from test_beam_roundtrip_ui import gateway, COMPUTE, _get  # noqa: F401

sync_api = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser
WRITE = re.compile(r"^(POST|PUT|PATCH|DELETE) ")
SESSION_WRITE = re.compile(r"^POST .*/api/session\b")


def _action(r):
    """POST 본문의 action을 요청 문자열 뒤에 붙인다(검토 창의 계산은 /api/reviews의 review_calc다)."""
    try:
        return " #" + str((lambda d: d.get("action") or d.get("op") or "")(json.loads(r.post_data or "{}"))) if r.method == "POST" else ""
    except Exception:
        return ""


def _is_compute(u):
    return bool(COMPUTE.search(u)) or u.endswith("#review_calc") or u.endswith("#calc") or u.endswith("#run")


def _post(url, body):
    rq = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=20) as r:
        return json.loads(r.read())


def _open(gateway, p):
    base, rec, prov, tmp = gateway
    seed = _get(f"{base}/api/result/{rec['id']}/physics_seed?project=prj-001")[1]
    sid = _post(f"{base}/physics-api/api/link/open", {"mode": "start", "project": "prj-001", "seed": seed, "set": {"e_mpa": 200000}, "confirm": ["width", "depth", "load_at", "support"]})["session"]["id"]
    try:
        b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    except Exception as e:
        pytest.skip(str(e)[:80])
    pg = b.new_page(viewport={"width": 1440, "height": 900})
    reqs = []
    pg.on("request", lambda r: reqs.append(f"{r.method} {r.url}" + _action(r)))
    pg.goto(f"{base}/physics/?session={sid}&project=prj-001")
    pg.wait_for_function("window.__phys&&window.__phys.S&&window.__panels", timeout=30000)
    return b, pg, sid, reqs


def _saved_load(sid):
    from cont.view.phys3d import session
    return session.load(sid)["state"]["params"]["beam"]["load_n"]


def _calc_if_needed(pg, reqs):
    """열자마자 결과가 없으면 한 번 계산해 둔다(결과가 있어야 '이전 조건의 결과' 표시를 볼 수 있다)."""
    if not pg.evaluate("!!window.__phys.S.data"):
        pg.click("#recalcnow")
        pg.wait_for_function("!!window.__phys.S.data", timeout=30000)
    pg.wait_for_timeout(1500)


def test_typing_then_leaving_the_field_or_the_panel_does_not_save_or_compute_until_apply(gateway):  # noqa: F811
    with sync_api.sync_playwright() as p:
        b, pg, sid, reqs = _open(gateway, p)
        _calc_if_needed(pg, reqs)
        pg.click("#auxSeg button[data-aux=cond]")
        pg.wait_for_function("document.querySelector('.main').dataset.aux==='cond'")
        pg.click("#condBox > summary")
        load0 = _saved_load(sid)
        field = pg.locator("#c_load_n")
        shown0 = pg.evaluate("window.__phys.S.data.result_ref&&window.__phys.S.data.result_ref.result_id")
        n0 = len(reqs)
        field.fill("1700")
        field.press("Tab")                                                  # 포커스 이동
        pg.click("#viewBox > summary")                                      # 패널 변경
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(500)
        assert "적용 전 1개" in (pg.text_content("#condBox > summary") or "")                # 패널을 접어도 적용 전 표시가 남는다
        if not pg.evaluate("document.getElementById('condBox').open"):
            pg.click("#condBox > summary")
        pg.wait_for_function("document.getElementById('condBox').open")
        pg.wait_for_timeout(2500)                                            # 예전에는 0.2초 뒤에 계산이 나갔다
        assert [u for u in reqs[n0:] if _is_compute(u) or SESSION_WRITE.match(u)] == [], reqs[n0:]
        assert pg.input_value("#c_load_n") == "1700" and _saved_load(sid) == load0               # 입력은 남고 적용된 조건·서버 저장본은 그대로
        assert pg.evaluate("window.__phys.S.data.result_ref&&window.__phys.S.data.result_ref.result_id") == shown0
        assert "아직 적용 전" in (pg.text_content("#condact") or "") and pg.locator("#condapply").count() == 1
        # 명시 적용: 조건만 저장(계산 0)
        n1 = len(reqs)
        pg.click("#condapply")
        pg.wait_for_function("document.getElementById('condcalc')", timeout=8000)
        pg.wait_for_timeout(1500)
        assert [u for u in reqs[n1:] if _is_compute(u)] == [], reqs[n1:]
        assert len([u for u in reqs[n1:] if SESSION_WRITE.match(u)]) >= 1
        assert _saved_load(sid) == 1700.0
        assert "이전 조건의 결과" in (pg.text_content("#condact") or "")              # 결과는 아직 이전 조건의 것
        # 계산은 별도 버튼: 한 번
        n2 = len(reqs)
        pg.click("#condcalc")
        pg.wait_for_function("document.getElementById('condact').hidden", timeout=30000)
        assert len([u for u in reqs[n2:] if _is_compute(u)]) == 1, reqs[n2:]
        b.close()


def test_invalid_value_is_explained_next_to_the_field_and_apply_writes_nothing(gateway):  # noqa: F811
    with sync_api.sync_playwright() as p:
        b, pg, sid, reqs = _open(gateway, p)
        pg.click("#auxSeg button[data-aux=cond]")
        pg.click("#condBox > summary")
        load0 = _saved_load(sid)
        pg.fill("#c_load_n", "")                                             # 값 없음
        pg.press("#c_load_n", "Tab")
        n0 = len(reqs)
        if pg.locator("#condapply").count():
            pg.click("#condapply")
        pg.wait_for_timeout(1000)
        assert "입력" in pg.inner_text("#e_load_n") or "범위" in pg.inner_text("#e_load_n"), pg.inner_text("#cond")
        assert [u for u in reqs[n0:] if _is_compute(u) or SESSION_WRITE.match(u)] == []
        assert _saved_load(sid) == load0
        pg.fill("#c_load_n", "999999")                                       # 범위 밖
        pg.press("#c_load_n", "Tab")
        pg.click("#condapply")
        pg.wait_for_timeout(800)
        assert "범위" in pg.inner_text("#e_load_n") and _saved_load(sid) == load0
        b.close()

"""확인한 보를 다시 열 때 같은 조건을 다시 묻지 않는다(대화 중심 개편 1차). 합성 데이터·테스트용 응답이며 실제 모델 확인이 아니다.
- 처음 여는 보: Studio 기록에서 온 값은 한 줄 요약, 확인 필요·빠진 값만 줄로 묻는다(필수 확인은 생략하지 않는다).
- 같은 프로젝트·대상·Studio 결과(ID·version·해시)로 확인을 끝낸 세션이 하나면 그 세션을 그대로 연다: 확인 0회, 새 세션 0, 계산 0.
- 여럿이면 고르게 한다. 다른 개정의 결과·확인이 끝나지 않은 세션은 이어 열지 않는다."""
import json
import urllib.request

import pytest

from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401
from test_beam_roundtrip_ui import gateway, COMPUTE, _get  # noqa: F401
from cont.view.phys3d import link_open, session

sync_api = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


def _post(url, body):
    rq = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=20) as r:
        return json.loads(r.read())


def _card(pg, base):
    pg.goto(f"{base}/?project=prj-001")
    pg.evaluate("document.getElementById('mm').open=true")
    pg.click("#phb")
    pg.wait_for_selector("#phl a", timeout=20000)
    pg.locator("#phl a").first.click()
    pg.wait_for_load_state()


def test_confirmed_beam_reopens_its_session_without_asking_again(gateway):  # noqa: F811
    base, rec, prov, tmp = gateway
    reqs = []
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: reqs.append((r.method, r.url, r.post_data or "")))
        opens = lambda mode: sum(1 for m, u, d in reqs if m == "POST" and "/api/link/open" in u and f'"mode":"{mode}"' in d.replace(" ", ""))
        # 1) 처음: 빠진 값·확인 필요 항목만 묻는다
        _card(pg, base)
        pg.wait_for_selector("#lkp table", timeout=20000)
        rows = pg.evaluate("[...document.querySelectorAll('#lkp table tr')].map(r=>[r.dataset.k,r.dataset.status])")
        assert rows == [["width", "needs_confirmation"], ["depth", "needs_confirmation"], ["load_at", "needs_confirmation"], ["support", "needs_confirmation"], ["e_mpa", "missing"]], rows
        known = pg.inner_text("#lkpknown")
        assert "길이 500 mm" in known and "하중 1500 N" in known and "탄성계수가 필요합니다" in pg.inner_text("#lkp")
        assert pg.input_value("#lkp input[aria-label='탄성계수 E (MPa)']") == ""                     # 기본값을 채우지 않는다
        pg.click("#lkp table ~ button")                                                           # 확인 없이는 열리지 않는다
        assert "session=" not in pg.url and opens("start") == 0
        for cb in pg.locator("#lkp input[type=checkbox]").all():
            cb.check()
        pg.locator("#lkp input[type=text][aria-label='탄성계수 E (MPa)']").fill("200000")
        pg.click("#lkp table ~ button")
        pg.wait_for_url("**session=*")
        s1 = pg.url.split("session=")[1].split("&")[0]
        pg.wait_for_function("window.__phys&&window.__phys.S", timeout=30000)
        assert (opens("preview"), opens("start")) == (1, 1)
        files1 = sorted(x.name for x in session.data_dir().rglob("*") if x.is_file() and s1 in x.name)
        assert files1
        count1 = len(_get(f"{base}/physics-api/api/reviews?project=prj-001")[1]["reviews"])
        # 2) 같은 카드를 다시: 묻지 않고 같은 세션. 새 세션·계산 없음. 뒤로 가면 Studio
        n0 = len(reqs)
        _card(pg, base)
        pg.wait_for_url(f"**session={s1}*", timeout=20000)
        pg.wait_for_function("window.__phys&&window.__phys.S", timeout=30000)
        assert pg.locator("#lkp table").count() == 0 and pg.locator("#lkp input[type=checkbox]").count() == 0
        again = reqs[n0:]
        assert sum(1 for m, u, d in again if m == "POST" and "/api/link/open" in u) == 1 and opens("start") == 1    # 미리보기 조회 1건뿐, 확정(새 세션) 0
        assert [u for m, u, d in again if COMPUTE.search(f"{m} {u}")] == []
        assert len(_get(f"{base}/physics-api/api/reviews?project=prj-001")[1]["reviews"]) == count1 == 1    # 검토(세션)가 늘지 않았다
        st = _get(f"{base}/physics-api/api/session?id={s1}")[1]
        assert st["state"]["params"]["beam"]["e_mpa"] == 200000 and st["state"]["link"]["project_id"] == "prj-001"
        pg.go_back()
        pg.wait_for_function("location.pathname==='/'", timeout=20000)                          # 건너뛴 확인 화면으로 되돌아가 다시 튕기지 않는다
        # 3) 같은 결과로 확인한 세션이 둘이면 고르게 한다(자동으로 고르지 않는다)
        seed = _get(f"{base}/api/result/{rec['id']}/physics_seed?project=prj-001")[1]
        r2 = _post(f"{base}/physics-api/api/link/open", {"mode": "start", "project": "prj-001", "seed": seed, "set": {"e_mpa": 70000}, "confirm": ["width", "depth", "load_at", "support"]})
        s2 = r2["session"]["id"]
        _card(pg, base)
        pg.wait_for_selector("#lkpresume button", timeout=20000)
        assert pg.evaluate("[...document.querySelectorAll('#lkpresume button')].map(b=>b.dataset.sid)") == [s1, s2]
        t = pg.inner_text("#lkpresume")
        assert "200000 MPa" in t and "70000 MPa" in t and pg.evaluate("document.activeElement.dataset.sid") == s1
        pg.click(f"#lkpresume button[data-sid='{s2}']")
        pg.wait_for_url(f"**session={s2}*", timeout=20000)
        # 4) new=1: 이어 열지 않고 새로 확인
        pg.goto(f"{base}/physics/?project=prj-001&result={rec['id']}&new=1")
        pg.wait_for_selector("#lkp table", timeout=20000)
        assert not errs, errs
        b.close()


def test_resume_candidates_only_match_the_same_project_result_revision_and_finished_confirmation(gateway):  # noqa: F811
    base, rec, prov, tmp = gateway
    seed = _get(f"{base}/api/result/{rec['id']}/physics_seed?project=prj-001")[1]
    pv = lambda sd: _post(f"{base}/physics-api/api/link/open", {"mode": "preview", "project": "prj-001", "seed": sd})
    assert pv(seed)["resume"] == []                                                              # 연 적이 없으면 후보 없음
    s1 = _post(f"{base}/physics-api/api/link/open", {"mode": "start", "project": "prj-001", "seed": seed, "set": {"e_mpa": 200000}, "confirm": ["width", "depth", "load_at", "support"]})["session"]["id"]
    got = pv(seed)["resume"]
    assert [g["id"] for g in got] == [s1] and got[0]["changed"] == [] and got[0]["has_result"] is False and got[0]["params"]["e_mpa"] == 200000
    # Physics에서 Studio 기록의 값을 바꾼 세션은 달라진 항목을 알린다(화면은 자동으로 열지 않고 묻는다)
    body = _get(f"{base}/physics-api/api/session?id={s1}")[1]
    st = body["state"]; st["params"]["beam"]["load_n"] = 3000
    _post(f"{base}/physics-api/api/session", {"id": s1, "state": {k: st[k] for k in ("kind", "params", "sources", "holes", "features", "messages", "link", "link_pending") if k in st}, "base_revision": body["revision"]})
    assert pv(seed)["resume"][0]["changed"] == ["load_n"]
    # 같은 보의 새 개정(다른 결과 ID·version)은 이전 개정의 세션을 이어 열지 않는다
    prov.r.append(json.dumps({"structure": {"op": "modify", "kind": "beam", "target": "target.beam.001", "changes": {"length": 600}}}))
    rec2 = prov.studio.turn("target.beam.001 길이를 600으로 바꿔 줘").data["structure"]
    assert rec2["id"] != rec["id"]
    seed2 = _get(f"{base}/api/result/{rec2['id']}/physics_seed?project=prj-001")[1]
    assert pv(seed2)["resume"] == []
    assert link_open.handle({"mode": "preview", "project": "prj-002", "seed": seed})[1].get("resume", []) == []   # 다른 프로젝트


def _save_state(base, sid, change):
    body = _get(f"{base}/physics-api/api/session?id={sid}")[1]
    st = body["state"]
    change(st)
    _post(f"{base}/physics-api/api/session", {"id": sid, "state": {k: st[k] for k in ("kind", "params", "sources", "holes", "features", "messages", "link", "link_pending") if k in st}, "base_revision": body["revision"]})


def test_a_session_whose_elastic_modulus_changed_after_confirmation_is_not_reopened_silently(gateway):  # noqa: F811
    """확인을 끝낸 세션이 하나뿐이어도 그 뒤 탄성계수 E만 바뀌었으면(Studio 기록에는 E가 없다) 자동으로 열지 않고 달라진 값·단위를 보여 준 뒤 고르게 한다.
    기준은 확인을 끝낸 순간의 값(link.confirmed)이다. 그 기록이 없는 예전 세션은 현재 조건을 보여 주고 고르게 한다."""
    base, rec, prov, tmp = gateway
    seed = _get(f"{base}/api/result/{rec['id']}/physics_seed?project=prj-001")[1]
    pv = lambda: _post(f"{base}/physics-api/api/link/open", {"mode": "preview", "project": "prj-001", "seed": seed})["resume"]
    s1 = _post(f"{base}/physics-api/api/link/open", {"mode": "start", "project": "prj-001", "seed": seed, "set": {"e_mpa": 200000}, "confirm": ["width", "depth", "load_at", "support"]})["session"]["id"]
    st = _get(f"{base}/physics-api/api/session?id={s1}")[1]["state"]
    assert st["link"]["confirmed"]["e_mpa"] == 200000 and st["link"]["confirmed"]["length"] == 500
    assert (pv()[0]["changed"], pv()[0]["unknown"]) == ([], [])
    _save_state(base, s1, lambda s: s["params"]["beam"].update(e_mpa=70000))
    got = pv()[0]
    assert got["changed"] == ["e_mpa"] and got["unknown"] == [] and got["params"]["e_mpa"] == 70000 and got["units"]["e_mpa"] == "MPa"
    assert _get(f"{base}/physics-api/api/session?id={s1}")[1]["state"]["link"]["confirmed"]["e_mpa"] == 200000      # 확인 당시 기록은 조건을 바꿔도 그대로다
    reqs = []
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: reqs.append((r.method, r.url, r.post_data or "")))
        _card(pg, base)
        pg.wait_for_selector("#lkpresume button", timeout=20000)
        assert "session=" not in pg.url
        t = pg.inner_text("#lkpresume .lkpchanged")
        assert "탄성계수 E" in t and "70000 MPa" in t, t
        assert [(m, u) for m, u, d in reqs if m == "POST" and "/api/link/open" not in u or COMPUTE.search(f"{m} {u}")] == []      # 보여 주기만: 쓰기·계산 0
        pg.click(f"#lkpresume button[data-sid='{s1}']")
        pg.wait_for_url(f"**session={s1}*", timeout=20000)
        # 확인 당시 기록이 없는 예전 세션: 견줄 기준이 없는 값을 현재 조건으로 보여 주고 고르게 한다
        _save_state(base, s1, lambda s: (s["params"]["beam"].update(e_mpa=200000), s["link"].pop("confirmed")))
        legacy = pv()[0]
        if "confirmed" not in _get(f"{base}/physics-api/api/session?id={s1}")[1]["state"]["link"]:
            assert legacy["changed"] == [] and "e_mpa" in legacy["unknown"]
            _card(pg, base)
            pg.wait_for_selector("#lkpresume .lkpunknown", timeout=20000)
            assert "200000 MPa" in pg.inner_text("#lkpresume .lkpunknown") and "session=" not in pg.url
        else:
            raise AssertionError("예전 세션 준비가 되지 않았습니다(link.confirmed가 남아 있음)")
        assert not errs, errs
        b.close()

"""상세 설정 분리(대화 중심 개편 3차, Physics): 조건 편집·화면 표현·근거는 요청했을 때 한 번에 하나만 열린다.
닫아도 입력·선택·결과는 그대로이고, 열고 닫는 것만으로는 쓰기·계산이 없다. 키보드로 열고 Esc로 닫으면 초점이 연 버튼으로 돌아온다. 합성 데이터·테스트용 응답."""
import json
import re
import urllib.request

import pytest

from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401
from test_beam_roundtrip_ui import gateway, COMPUTE, _get  # noqa: F401

sync_api = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser
WRITE = re.compile(r"^(POST|PUT|PATCH|DELETE) ")


def _post(url, body):
    rq = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=20) as r:
        return json.loads(r.read())


def _open_ids(pg):
    return pg.evaluate("window.__panels.all().filter(d=>d.open).map(d=>d.id||'evid')")


def _is(pg, ids):
    """열린 패널 목록이 ids가 될 때까지 잠깐 기다린다(details의 toggle 이벤트는 비동기로 온다)."""
    try:
        pg.wait_for_function("(w)=>JSON.stringify(window.__panels.all().filter(d=>d.open).map(d=>d.id||'evid'))===w", arg=json.dumps(ids), timeout=3000)
    except Exception:
        pass
    return _open_ids(pg)


def test_detail_panels_open_one_at_a_time_and_keep_what_was_typed(gateway):  # noqa: F811
    base, rec, prov, tmp = gateway
    seed = _get(f"{base}/api/result/{rec['id']}/physics_seed?project=prj-001")[1]
    sid = _post(f"{base}/physics-api/api/link/open", {"mode": "start", "project": "prj-001", "seed": seed, "set": {"e_mpa": 200000}, "confirm": ["width", "depth", "load_at", "support"]})["session"]["id"]
    reqs = []
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: reqs.append(f"{r.method} {r.url}"))
        pg.goto(f"{base}/physics/?session={sid}&project=prj-001")
        pg.wait_for_function("window.__phys&&window.__phys.S&&window.__panels", timeout=30000)
        assert _is(pg, []) == []                                                               # 처음에는 대화·장면·결과만(상세는 닫혀 있다)
        n0 = len(reqs)
        assert pg.evaluate("document.querySelector('.main').dataset.aux") in ("none", "tree", "rev", "cond", "chat", "evid", None)
        pg.click("#auxSeg button[data-aux=cond]")                                                # 보조 화면 고르기(기존): 조건 화면
        pg.wait_for_function("document.querySelector('.main').dataset.aux==='cond'")
        # 마우스: 하나를 열면 다른 것은 닫힌다
        pg.click("#condBox > summary")
        assert _is(pg, ["condBox"]) == ["condBox"]
        field = pg.locator("#cond input[type=number], #cond input[type=text]").first
        q0 = len(reqs)
        pg.click("#viewBox > summary")
        pg.evaluate("(()=>{const s=document.getElementById('scale');s.value=1;s.dispatchEvent(new Event('input',{bubbles:true}))})()")
        pg.wait_for_timeout(1500)
        assert [u for u in reqs[q0:] if COMPUTE.search(u) or WRITE.match(u)] == []                # 화면 표현(배율)만 바꾸면 계산·쓰기 0
        pg.click("#condBox > summary")
        field.fill("1700"); field.press("Tab")                                                   # 입력을 확정하면(기존 동작) 조건 반영 계산이 나간다
        pg.wait_for_timeout(2500)                                                                # 그 반영이 끝나기를 기다린 뒤부터 센다
        n0 = len(reqs)
        pg.click("#viewBox > summary")
        assert _is(pg, ["viewBox"]) == ["viewBox"]
        pg.evaluate("(()=>{const s=document.getElementById('scale');s.value=2;s.dispatchEvent(new Event('input',{bubbles:true}))})()")
        pg.click("#auxSeg button[data-aux=evid]")                                                # 근거 화면으로: 조건·표현 패널은 숨고, 근거를 열면 다른 패널 열림 상태는 모두 닫힌다
        pg.wait_for_function("document.querySelector('.main').dataset.aux==='evid'")
        pg.click("#evid details.more > summary")
        assert _is(pg, ["evid"]) == ["evid"]
        pg.click("#auxSeg button[data-aux=cond]")
        pg.wait_for_function("document.querySelector('.main').dataset.aux==='cond'")
        # 닫혀 있던 동안에도 입력·표현 값이 그대로다
        assert pg.evaluate("document.querySelector('#cond input[type=number], #cond input[type=text]').value") == "1700"
        assert pg.evaluate("document.getElementById('scale').value") == "2"
        # 키보드: 요약 줄에서 열고, 안에서 Esc로 닫으면 초점이 요약 줄로 돌아온다
        pg.focus("#condBox > summary"); pg.keyboard.press("Enter")
        assert _is(pg, ["condBox"]) == ["condBox"]
        pg.locator("#cond input[type=number], #cond input[type=text]").first.focus()
        pg.keyboard.press("Escape")
        assert _is(pg, []) == [] and pg.evaluate("document.activeElement.parentElement.id+'>'+document.activeElement.tagName") == "condBox>SUMMARY"
        pg.focus("#viewBox > summary"); pg.keyboard.press("Space")
        assert _is(pg, ["viewBox"]) == ["viewBox"]
        pg.focus("#lookSel"); pg.keyboard.press("Escape")                                        # 목록 상자에서의 Esc는 패널을 닫지 않는다
        assert _is(pg, ["viewBox"]) == ["viewBox"]
        pg.focus("#scale"); pg.keyboard.press("Escape")
        assert _is(pg, []) == [] and pg.evaluate("document.activeElement.parentElement.id") == "viewBox"
        pg.click("#condBox > summary")
        assert pg.evaluate("document.querySelector('#cond input[type=number], #cond input[type=text]').value") == "1700"   # 다시 열어도 입력이 남아 있다
        pg.wait_for_timeout(1500)
        # 열고 닫기만으로는 조건 저장·계산·고정이 없다(입력 초안의 임시 저장은 기존 동작이라 따로 센다)
        bad = [u for u in reqs[n0:] if WRITE.match(u) and "draft" not in u and "/api/session" not in u]
        assert bad == [] and [u for u in reqs[n0:] if COMPUTE.search(u)] == [], bad
        assert not errs, errs
        b.close()

"""새 브라우저에서 /fab/board?project=… 로 바로 들어왔을 때 헤더·보드·결과 링크가 같은 프로젝트를 가리킨다.
관측된 사례: 데이터·링크는 요청한 프로젝트인데 헤더만 이전에 연 프로젝트 이름('기본 프로젝트')이었다(브라우저에 기억해 둔 이름을 프로젝트 ID와 견주지 않았다)."""
import json
import urllib.request

import pytest

from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401
from test_beam_roundtrip_ui import gateway, _get  # noqa: F401

sync_api = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


def _post(url, body):
    rq = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=20) as r:
        return json.loads(r.read())


def test_direct_entry_shows_the_requested_project_in_header_board_and_links(gateway):  # noqa: F811
    base, rec, prov, tmp = gateway
    made = _post(f"{base}/api/project", {"name": "둘째 프로젝트"})
    p2 = made["new_project"]["id"]
    assert p2 != "prj-001"
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        writes = []
        for stale in (False, True):                                    # 새 브라우저 / 같은 탭에서 다른 프로젝트를 열었던 브라우저
            ctx = b.new_context(viewport={"width": 1440, "height": 900})
            if stale:
                ctx.add_init_script("try{if(!sessionStorage.getItem('cont.project')){sessionStorage.setItem('cont.project','prj-001');sessionStorage.setItem('cont.project_name','기본 프로젝트')}}catch(e){}")
            pg = ctx.new_page(); errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("request", lambda r: writes.append(r.url) if r.method != "GET" else None)
            got = {}
            pg.on("response", lambda r: got.update(board=r.json()) if "/api/fab/board" in r.url and r.request.method == "GET" else None)
            pg.goto(f"{base}/fab?project={p2}")
            pg.wait_for_function("document.getElementById('cont-project').textContent.indexOf('둘째 프로젝트')>=0", timeout=15000)
            head = pg.inner_text("#cont-project")
            assert "기본 프로젝트" not in head, (stale, head)
            pg.goto(f"{base}/fab/board?project={p2}"); pg.wait_for_function("document.getElementById('list')"); pg.wait_for_timeout(500)
            assert got["board"]["project"] == p2, got
            pg.go_back()
            hrefs = pg.evaluate("[...document.querySelectorAll('.psw nav a[href]')].map(a=>a.getAttribute('href'))")
            assert hrefs and all(f"project={p2}" in h for h in hrefs if "?" in h), hrefs
            assert not errs, errs
            ctx.close()
        assert writes == [], writes                                    # 읽기만
        b.close()

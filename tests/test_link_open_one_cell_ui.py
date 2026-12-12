"""표준 질문 → Physics '한 칸' 확정: 지지는 문구로 보이고(체크 0), E 한 칸을 입력해 한 번의 확정으로 둘을 함께 확정한다. 합성 응답, 모델 호출 없음."""
import json
import threading

import pytest

from test_beam_link_contract import env, studio, _create, tree  # noqa: F401
from cont.dialogue.serve_studio import make_server as studio_server
from cont.runtime_gateway import make_gateway
from cont.view.phys3d.page import page
from cont.view.phys3d.server import make_server as physics_server
from cont.view.switcher import with_switcher

sync_api = pytest.importorskip("playwright.sync_api")

Q = "양끝을 받친 길이 500 mm, 폭 20 mm, 높이 30 mm인 보에 가운데로 1,500 N이 걸리면 얼마나 휘나요?"


@pytest.fixture
def gateway(tmp_path, env):  # noqa: F811
    s, _ = studio(tmp_path, _create(length=500, width=20, depth=30))              # 공급자가 힘을 생략한 경우
    rec = s.turn(Q).data["structure"]
    st = studio_server(s, 0, "t")
    ph = physics_server(0, "t", None)
    nav = {"studio": "/", "physics": "/physics", "fab": "/fab"}
    pages = {"/physics": with_switcher(page("/physics-api", "t"), "physics", nav, "server").encode()}
    pages["/physics/"] = pages["/physics"]
    import socket
    sk = socket.socket(); sk.bind(("127.0.0.1", 0)); port = sk.getsockname()[1]; sk.close()
    gw = make_gateway(port, {"studio": st.server_port, "physics": ph.server_port, "fab": ph.server_port}, pages, f"http://127.0.0.1:{port}")
    for x in (st, ph, gw):
        threading.Thread(target=x.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{gw.server_port}", rec, tmp_path
    for x in (gw, st, ph):
        x.shutdown(); x.server_close()


def test_one_cell_confirmation_sends_e_and_support_once_and_does_not_compute(gateway):
    base, rec, tmp = gateway
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1280, "height": 900}); errs = []; posts = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: posts.append((r.method, r.url, r.post_data or "")) if r.method == "POST" else None)
        pg.goto(f"{base}/physics/?project=prj-001&result={rec['id']}")
        pg.wait_for_function("document.querySelector('#lkp table')||/못했|읽지/.test(document.getElementById('lkp').textContent)", timeout=15000)
        t = pg.inner_text("#lkp")
        # 하중·높이가 원본 기록에서 그대로 읽힌다(1,500 N → 500 N 오기록 없음)
        assert "하중 1500 N" in t and "높이 30 mm" in t and "길이 500 mm" in t and "폭 20 mm" in t, t
        assert "계산에 적용할 지지" in t and "양 끝 핀·롤러 단순 지지(왼쪽 핀·오른쪽 롤러)" in t
        assert pg.locator("#lkp input[type=text]").count() == 1 and pg.locator("#lkp input[type=checkbox]").count() == 0
        assert "표시된 지지와 입력한 탄성계수를 확정합니다. 계산은 다음 화면에서 시작할 수 있습니다." in t
        assert pg.locator("#lkp button", has_text="이 조건으로 확정하고 Physics 열기").count() == 1
        starts = lambda: [d for m, u, d in posts if u.endswith("/api/link/open") and '"start"' in d]
        pg.click("#lkp button:has-text('이 조건으로')")                          # E 없이 → 열리지 않는다
        assert "입력하세요" in pg.inner_text("#lkp") and not starts() and "session=" not in pg.url
        pg.locator("#lkp input[type=text]").fill("-5")
        pg.click("#lkp button:has-text('이 조건으로')")
        pg.wait_for_function("/열지 못했|확인|올바|범위|양수|0보다/.test(document.getElementById('lkp').textContent)", timeout=8000)
        assert "session=" not in pg.url
        n_bad = len(starts())
        pg.locator("#lkp input[type=text]").fill("200000")
        pg.click("#lkp button:has-text('이 조건으로')")
        pg.wait_for_url("**session=*")
        ok = [json.loads(d) for d in starts()][n_bad:]
        assert len(ok) == 1 and ok[0]["set"] == {"e_mpa": 200000} and ok[0]["confirm"] == ["support"], ok
        sid = pg.url.split("session=")[1].split("&")[0]
        pg.wait_for_function("document.getElementById('ri_sid')&&document.getElementById('ri_sid').textContent.length>3", timeout=15000)
        pg.wait_for_timeout(1500)
        assert not [u for m, u, d in posts if "compute" in u or '"action":"compute"' in d.replace(" ", "")], posts      # 확정까지 계산 0
        from cont.view.phys3d import session
        st = session.load(sid)["state"]
        bm = st["params"]["beam"]
        assert st["link_pending"] == [] and bm["e_mpa"] == 200000 and bm["load_n"] == 1500 and bm["depth"] == 30 and bm["load_at"] == 250
        b.close()
    assert not errs, errs

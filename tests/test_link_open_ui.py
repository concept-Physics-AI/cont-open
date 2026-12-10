"""통합 주소(게이트웨이)에서 Studio 보를 Physics로 여는 화면 흐름. 합성 데이터·테스트용 응답. 실제 모델·계산 확인이 아니다."""
import json
import threading

import pytest

from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401
from cont.dialogue.serve_studio import make_server as studio_server
from cont.runtime_gateway import make_gateway
from cont.view.phys3d.page import page
from cont.view.phys3d.server import make_server as physics_server
from cont.view.switcher import with_switcher

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def gateway(tmp_path, env):  # noqa: F811
    s, prov = studio(tmp_path, _create(length=500, load_n=1500))
    rec = s.turn("길이 500 보에 1500N").data["structure"]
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
    yield f"http://127.0.0.1:{gw.server_port}", rec, prov, tmp_path
    for x in (gw, st, ph):
        x.shutdown(); x.server_close()


def test_open_beam_in_physics_requires_confirmation_and_keeps_studio_unchanged(gateway):
    base, rec, prov, tmp = gateway
    before, calls = tree(tmp / "studio"), prov.calls
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1280, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{base}/physics/?project=prj-001&result={rec['id']}")
        try:
            pg.wait_for_selector("#lkp", timeout=8000)
        except Exception:
            raise AssertionError(pg.url + " | " + pg.content()[:400] + " | " + str(errs))
        pg.wait_for_function("document.querySelector('#lkp table')||/못했|읽지/.test(document.getElementById('lkp').textContent)", timeout=15000)
        assert pg.locator("#lkp table").count() == 1, pg.inner_text("#lkp") + str(errs)
        t = pg.inner_text("#lkp")
        assert "Studio에서 만든 보 열기" in t and "탄성계수 E (MPa)" in t and "값 없음" in t
        pg.click("#lkp button")                                          # 확인 없이 누르면 열리지 않는다
        assert "입력하세요" in pg.inner_text("#lkp") or "확인" in pg.inner_text("#lkp")
        assert "session=" not in pg.url
        for cb in pg.locator("#lkp input[type=checkbox]").all():
            cb.check()
        pg.locator("#lkp input[type=text][aria-label='탄성계수 E (MPa)']").fill("210000")
        pg.click("#lkp button")
        pg.wait_for_url("**session=*")
        sid = pg.url.split("session=")[1].split("&")[0]
        pg.wait_for_function("document.getElementById('ri_sid')&&document.getElementById('ri_sid').textContent.length>3", timeout=15000)
        from cont.view.phys3d import session
        st = session.load(sid)["state"]
        assert st["link"]["studio_result"]["id"] == rec["id"] and st["link_pending"] == [] and st["params"]["beam"]["e_mpa"] == 210000
        b.close()
    assert not errs, errs
    assert tree(tmp / "studio") == before and prov.calls == calls

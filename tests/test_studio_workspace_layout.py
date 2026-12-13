"""Studio 배치(2026-12-12 개편): 대화가 가장 넓은 중앙 열, 선택한 결과의 미리보기는 오른쪽, 작업 목록은 왼쪽.
결과를 크게 보고 돌아오는 동작은 모델 호출 0건이다. 합성 데이터·테스트용 응답."""
import pytest

from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401
from test_beam_roundtrip_ui import gateway  # noqa: F401

sync_api = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


def _w(pg, sel):
    return pg.evaluate("s=>{const e=document.querySelector(s);if(!e)return null;const b=e.getBoundingClientRect();return {x:Math.round(b.x),w:Math.round(b.width),vis:b.width>0}}", sel)


@pytest.mark.parametrize("vp", [(1440, 900), (1280, 720)])
def test_conversation_is_the_widest_column_with_preview_on_the_right(gateway, vp):  # noqa: F811
    base, rec, prov, tmp = gateway
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": vp[0], "height": vp[1]})
        pg.goto(f"{base}/?project=prj-001")
        pg.wait_for_selector("#log button.rc", timeout=20000)
        pg.wait_for_timeout(1200)
        side, main, vw = _w(pg, "#side"), _w(pg, "main"), _w(pg, "#vw")
        assert side and main and vw and side["vis"] and main["vis"] and vw["vis"], (side, main, vw)
        assert side["x"] < main["x"] < vw["x"], (side, main, vw)
        assert main["w"] > vw["w"] and main["w"] > side["w"] * 2, (side, main, vw)             # 대화 열이 가장 넓다
        assert pg.is_visible("#t") and not pg.evaluate("document.documentElement.scrollWidth>innerWidth+1")
        calls0 = prov.calls
        pg.click("#log button.rc")                                                               # 결과를 선택해 미리보기에 둔다
        pg.wait_for_timeout(600)
        assert prov.calls == calls0                                                              # 미리보기 조작은 모델 호출 0
        before = _w(pg, "main")["w"]
        pg.click("#vw .vhead button, #vw header button:has-text('닫기')")                           # 미리보기를 닫으면 빈 오른쪽 칸이 사라지고 대화가 넓어진다
        pg.wait_for_timeout(500)
        assert not pg.is_visible("#vw") and _w(pg, "main")["w"] > before, (before, _w(pg, "main"))
        assert prov.calls == calls0
        b.close()

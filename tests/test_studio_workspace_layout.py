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


def test_default_studio_screen_hides_tool_rows_and_folds_the_long_note(gateway):  # noqa: F811
    base, rec, prov, tmp = gateway
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1280, "height": 720})
        pg.goto(f"{base}/?project=prj-001")
        pg.wait_for_selector("#log button.rc", timeout=20000)
        pg.wait_for_timeout(1000)
        # 결과가 생긴 뒤 기본 화면: 기능 버튼·예시 줄·저장 안내 줄이 없다. 입력줄에 ＋·입력·보내기만 있다
        for hidden in ("#gb", "#imgb", "#phb", "#s8b", "#exq", "#cur", "#mat .matb"):
            assert not pg.is_visible(hidden), hidden
        assert pg.is_visible("#matplus") and pg.is_visible("#t") and pg.is_visible("#b")
        text = pg.inner_text("#log")
        assert "2D 구조 단면을 만들었습니다" in text and "Physics에서 재료를 확인하고" in text
        assert pg.locator("#log .det summary").count() >= 1 and not pg.is_visible("#log .det div")    # 반영 조건·가정은 접혀 있다
        calls0 = prov.calls
        pg.click("#matplus")                                                                     # ＋ 는 자료 추가를 연다(모델 호출 없음)
        assert pg.is_visible("#mat .matb") and prov.calls == calls0
        pg.click("#matplus")
        pg.click("#mm > summary")                                                                # 작업은 메뉴에서
        assert pg.is_visible("#gb") and pg.is_visible("#phb") and pg.is_visible("#exo")
        pg.click("#exo")
        assert pg.is_visible("#exq") and prov.calls == calls0                                    # 예시는 사용자가 열었을 때만
        b.close()


def test_new_work_button_creates_and_selects_a_new_project_without_a_browser_prompt(gateway):  # noqa: F811
    base, rec, prov, tmp = gateway
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 1280, "height": 720})
        dialogs = []
        pg.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))                          # 입력창이 뜨면 거절해도 동작해야 한다
        pg.goto(f"{base}/?project=prj-001")
        pg.wait_for_selector("#log button.rc", timeout=20000)
        calls0 = prov.calls
        old = pg.input_value("#pj")
        pg.click("#np")
        pg.wait_for_function("document.getElementById('pj').value!==" + repr(old), timeout=15000)
        pg.wait_for_selector("main.is-empty", timeout=10000)                                         # 새 프로젝트는 빈 대화
        assert dialogs == [] and pg.input_value("#pj") != old and prov.calls == calls0
        txt = pg.inner_text("#log")
        assert "입력칸 위 버튼" not in txt and "＋" in txt and "⋯" in txt
        b.close()

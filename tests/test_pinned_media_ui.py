"""열 고정 결과 화면: 시각 슬라이더로 프레임을 바꾸면 선택 시각의 값이 바뀌고, 범례가 있고, 네트워크 호출이 없으며, 390px에서 가로로 넘치지 않는다. 합성 입력."""
import pytest

from test_beam_link_contract import env, stated  # noqa: F401
from test_pinned_media import _heat_saved
from cont.view.phys3d import pinned_ref

sync_api = pytest.importorskip("playwright.sync_api")


def test_heat_pin_time_slider_changes_selected_values_without_network(stated):
    st, payload, ptr, saved = _heat_saved(stated)
    pin = pinned_ref.pin_result("prj-001", saved["id"])
    html = pinned_ref.render_html(pinned_ref.read_pin("prj-001", pin["pin_id"]))
    reqs = []
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox"])
        except Exception as e:
            pytest.skip(str(e)[:80])
        pg = b.new_page(viewport={"width": 390, "height": 800}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: reqs.append(r.url) if not r.url.startswith(("data:", "about:")) else None)
        pg.set_content(html)
        t0, v0 = pg.inner_text("#tst"), pg.inner_text("#tsv")
        assert "프레임 1/" in t0 and "선택 시각 최소" in v0 and "범례" in pg.inner_text("#tslegt")
        pg.locator("#tsr").evaluate("e=>{e.value=e.max;e.dispatchEvent(new Event('input'))}")
        t1, v1 = pg.inner_text("#tst"), pg.inner_text("#tsv")
        n = len(payload["time"]["times"])
        assert f"프레임 {n}/{n}" in t1 and v1 != v0                                         # 마지막 시각의 값은 처음 시각과 다르다(열이 퍼진 뒤)
        mx = max(payload["results"]["temperature"]["frames"][-1])
        assert f"최대 {mx:.4g}" in v1 or "최대 " + format(mx, ".4g") in v1                  # 표시한 값은 고정 프레임에서 읽은 값
        assert pg.evaluate("document.documentElement.scrollWidth<=window.innerWidth+1")
        assert reqs == []                                                                    # 계산·네트워크 호출 없음
        b.close()
    assert not errs, errs

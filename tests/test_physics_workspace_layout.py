"""Physics 작업 공간 배치(2026-12-12 개편): 왼쪽 모델·검토 트리 | 중앙 대상·결과(가장 넓음) | 오른쪽 대화·조건·근거(하나씩).
작업 헤더는 한 줄(대상·개정·결과 상태, 주 동작 하나, 더보기)이고, 주 동작은 기존 단추를 눌러 새 저장·계산 경로를 만들지 않는다. 합성 데이터·테스트용 응답."""
import re

import pytest

from phys_panel import open_more
from test_physics_condition_draft_ui import _open, _action, _is_compute, SESSION_WRITE, gateway  # noqa: F401
from test_beam_link_contract import env, studio, _create, tree, NoGen, Counting  # noqa: F401

sync_api = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


def _rects(pg):
    return pg.evaluate("""(()=>{const r=s=>{const e=document.querySelector(s);if(!e)return null;const b=e.getBoundingClientRect();return {x:Math.round(b.x),y:Math.round(b.y),w:Math.round(b.width),h:Math.round(b.height),vis:b.width>0&&b.height>0}};
      return {head:r('#workhead'),tree:r('#lefttree'),stage:r('#stage'),vp:r('#vp'),side:r('#aiside'),rail:r('#rail'),h:innerHeight,w:innerWidth}})()""")


@pytest.mark.parametrize("vp", [(1440, 900), (1280, 720)])
def test_three_column_workspace_with_the_scene_in_the_middle_and_a_one_row_header(gateway, vp):  # noqa: F811
    with sync_api.sync_playwright() as p:
        b, pg, sid, reqs = _open(gateway, p)
        pg.set_viewport_size({"width": vp[0], "height": vp[1]})
        pg.wait_for_timeout(800)
        r = _rects(pg)
        assert not r["tree"]["vis"] and not r["side"]["vis"] and not r["rail"]["vis"] and r["stage"]["vis"], r   # 기본: 트리와 오른쪽 패널은 닫혀 있다
        assert r["stage"]["w"] > r["w"] * 0.9, r                                              # 장면이 화면 폭 거의 전부를 쓴다
        pg.click("#aitoggle"); pg.wait_for_timeout(300)                                        # 오른쪽은 한 번에 하나만 연다
        ro = _rects(pg)
        assert ro["side"]["vis"] and not ro["rail"]["vis"] and ro["stage"]["x"] < ro["side"]["x"] and ro["stage"]["w"] > ro["side"]["w"] * 2, ro
        pg.click("#railtoggle"); pg.wait_for_timeout(300)
        assert _rects(pg)["rail"]["vis"] and not _rects(pg)["side"]["vis"]
        pg.click("#railtoggle"); pg.wait_for_timeout(300)
        r = _rects(pg)
        assert not r["rail"]["vis"] and not r["side"]["vis"]
        assert r["head"]["h"] <= 60, r                                                        # 작업 헤더는 한 줄
        assert r["vp"]["y"] < r["h"] * 0.5, r                                                 # 장면이 화면 위쪽에서 시작한다
        assert "보 3D 해석" in pg.inner_text("#wh_title")
        assert pg.locator("#lefttree #ptree").count() == 1 and not pg.is_visible("#addphysb")
        pg.click("#aitoggle"); pg.wait_for_timeout(300)
        w0 = _rects(pg)["stage"]["w"]
        pg.click("#treetoggle")                                                               # 트리를 열면 왼쪽 열로 나타나고 장면은 그만큼 줄어든다
        pg.wait_for_timeout(300)
        r2 = _rects(pg)
        assert r2["tree"]["vis"] and r2["tree"]["x"] < r2["stage"]["x"] < r2["side"]["x"] and r2["stage"]["w"] < w0, r2
        pg.click("#treetoggle")                                                               # 닫으면 되돌아온다
        pg.wait_for_timeout(300)
        assert not _rects(pg)["tree"]["vis"] and abs(_rects(pg)["stage"]["w"] - w0) < 2
        open_more(pg)
        assert pg.is_visible("#addphysb") and pg.is_visible("#shot")
        b.close()


def test_header_primary_action_follows_the_state_and_uses_the_existing_buttons(gateway):  # noqa: F811
    with sync_api.sync_playwright() as p:
        b, pg, sid, reqs = _open(gateway, p)
        # 결과가 이미 있으면 계산 단추는 없고 주 동작은 FAB 담기(또는 이미 담김이면 숨김)
        pg.wait_for_timeout(1200)
        if not pg.evaluate("!!window.__phys.S.data"):
            pg.click("#wh_primary")                                                           # '계산' = 기존 계산 단추
            pg.wait_for_function("!!window.__phys.S.data", timeout=30000)
            pg.wait_for_timeout(1500)
        pg.click("#auxSeg button[data-aux=cond]")
        pg.click("#condBox > summary")
        f = pg.locator("#c_load_n")
        f.fill("1700"); f.press("Tab")
        pg.wait_for_function("document.getElementById('wh_primary').textContent==='조건 적용'", timeout=5000)
        assert "적용 전 1개" in pg.inner_text("#wh_meta")
        n0 = len(reqs)
        pg.wait_for_timeout(1500)
        assert [u for u in reqs[n0:] if _is_compute(u) or SESSION_WRITE.match(u)] == []          # 헤더가 바뀌어도 저장·계산은 0
        n1 = len(reqs)
        pg.click("#wh_primary")                                                               # 조건 적용: 저장 1·계산 0
        pg.wait_for_function("document.getElementById('wh_primary').textContent==='적용한 조건으로 계산'", timeout=8000)
        pg.wait_for_timeout(1200)
        assert [u for u in reqs[n1:] if _is_compute(u)] == []
        assert len([u for u in reqs[n1:] if SESSION_WRITE.match(u)]) == 1, reqs[n1:]
        assert "이전 조건의 결과" in pg.inner_text("#wh_meta")
        n2 = len(reqs)
        pg.click("#wh_primary")                                                               # 계산: 1건
        pg.wait_for_function("document.getElementById('wh_primary').textContent!=='적용한 조건으로 계산'", timeout=30000)
        assert len([u for u in reqs[n2:] if _is_compute(u)]) == 1, reqs[n2:]
        assert "최신 결과" in pg.inner_text("#wh_meta")
        b.close()


def test_narrow_screen_collapses_the_tree_behind_a_button_and_keeps_the_header_actions(gateway):  # noqa: F811
    with sync_api.sync_playwright() as p:
        b, pg, sid, reqs = _open(gateway, p)
        pg.set_viewport_size({"width": 390, "height": 844})
        pg.wait_for_timeout(600)
        assert pg.is_visible("#treetoggle") and not pg.is_visible("#lefttree")
        assert not pg.evaluate("document.documentElement.scrollWidth>innerWidth+1")
        pg.click("#treetoggle")
        assert pg.is_visible("#lefttree") and pg.get_attribute("#treetoggle", "aria-expanded") == "true"
        pg.click("#treetoggle")
        assert not pg.is_visible("#lefttree")
        b.close()

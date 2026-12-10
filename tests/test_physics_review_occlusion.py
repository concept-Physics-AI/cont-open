"""기본 배치에서 검토 창이 구멍·하중 면·고정 면을 가리지 않는다(실제 브라우저·elementFromPoint 기준).

측정은 tests/occlusion_probe.py: 부위 메쉬를 현재 카메라로 투영한 영역의 각 지점을 사용자가 누르면 장면 캔버스가 받는지 본다.
면적 비율이 아니라 '주요 부위의 어느 점도 창이 받지 않는다'를 기준으로 한다.
사용자가 직접 옮긴 창과 이전에 저장된 창(moved 표식 없음)의 위치는 자동으로 바꾸지 않는다.
"""
from __future__ import annotations

import pytest

from occlusion_probe import measure
from test_physics_review import _faces, _mk, _target, env, get, post  # noqa: F401  (fixtures)
from test_physics_review_flow import _new, _open, br, gw, plate_file  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser

KEYS = ("hole", "load", "fixed", "union")


def _assert_clear(m, label):
    for k in KEYS:
        assert m[k]["n"] >= 20, (label, k, "부위가 화면에 투영되지 않아 측정이 비어 있다", m[k])
        assert m[k]["occluded"] == 0 and m[k]["offscreen"] == 0, (label, k, m[k])
    assert any(w["active"] and not w["collapsed"] for w in m["windows"]), (label, "펼친 활성 창이 있어야 측정이 의미 있다", m["windows"])


def _wait_layout(pg, n):
    pg.wait_for_function("(n)=>{const p=window.__gen.W.T.layout.panels;return Object.keys(p).length===n}", arg=n, timeout=10000)


@pytest.mark.parametrize("vp", [(1440, 900), (1280, 720)])
def test_default_layout_does_not_cover_hole_load_and_fixed_faces_pc(gw, br, plate_file, vp):
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    for k in ("hole.1", "edge.x1", "top"):
        _new(pg, by[k], False)
    pg.wait_for_timeout(800)
    _assert_clear(measure(pg), "새로 만든 직후")
    pg.click("#grevarrange")
    pg.wait_for_function("()=>!document.getElementById('grevarrange').disabled", timeout=10000)
    pg.wait_for_timeout(500)
    _assert_clear(measure(pg), "창 위치 정리 뒤")
    pg.reload()
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===3", timeout=30000)
    pg.wait_for_selector(".grw[data-active=true]", timeout=20000)
    pg.wait_for_timeout(800)
    _assert_clear(measure(pg), "다시 열었을 때")
    assert not errs, errs


def test_user_moved_window_keeps_its_position_after_reopen(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    rid = _new(pg, by["top"], False)
    pg.wait_for_selector(f".grw[data-review='{rid}'][data-active=true]", timeout=10000)
    hb = pg.locator(f".grw[data-review='{rid}'] .grwh").bounding_box()
    pg.mouse.move(hb["x"] + 40, hb["y"] + 10)
    pg.mouse.down()
    pg.mouse.move(hb["x"] - 300, hb["y"] + 150, steps=8)
    pg.mouse.up()
    pg.wait_for_function("(r)=>window.__gen.W.T.layout.panels[r].moved===true", arg=rid, timeout=10000)
    pos = pg.evaluate("(r)=>{const e=document.querySelector(\".grw[data-review='\"+r+\"']\");return [e.offsetLeft,e.offsetTop]}", rid)
    pg.reload()
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===1", timeout=30000)
    pg.wait_for_selector(f".grw[data-review='{rid}']", timeout=20000)
    pg.wait_for_timeout(500)
    after = pg.evaluate("(r)=>{const e=document.querySelector(\".grw[data-review='\"+r+\"']\");return [e.offsetLeft,e.offsetTop]}", rid)
    assert abs(after[0] - pos[0]) <= 2 and abs(after[1] - pos[1]) <= 2, (pos, after)
    assert not errs, errs


def test_saved_layout_without_moved_flag_is_not_rearranged(gw, br, plate_file):
    """moved 표식이 없는(이전에 저장된) 창은 열기만 해서는 위치가 바뀌지 않는다."""
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    rid = _new(pg, by["top"], False)
    pg.wait_for_selector(f".grw[data-review='{rid}'][data-active=true]", timeout=10000)
    pg.evaluate("(r)=>{const p=window.__gen.W.T.layout.panels[r];delete p.moved;p.x=.2;p.y=.3;window.__gen.paint()}", rid)
    pg.wait_for_timeout(400)
    got = pg.evaluate("(r)=>{const e=document.querySelector(\".grw[data-review='\"+r+\"']\"),s=document.getElementById('gscene');return [e.offsetLeft/s.clientWidth,e.offsetTop/s.clientHeight]}", rid)
    assert abs(got[0] - .2) < .01 and abs(got[1] - .3) < .01, got
    assert not errs, errs


def test_new_review_windows_are_auto_placed_until_the_user_moves_them(env):
    base, prov, f = env
    t = _target(base, f)
    tid, by = t["target_id"], _faces(t)
    a, b = _mk(base, tid, by["hole.1"], "A"), _mk(base, tid, by["top"], "B")
    panels = get(base, f"/api/target?id={tid}&project=proj-a")[1]["layout"]["panels"]
    assert panels[a["review_id"]]["moved"] is False and panels[b["review_id"]]["moved"] is False
    assert post(base, {"action": "review_layout", "id": tid, "project": "proj-a", "panels": {a["review_id"]: {"x": 0.4, "y": 0.3, "moved": True}}})[0] == 200
    panels = get(base, f"/api/target?id={tid}&project=proj-a")[1]["layout"]["panels"]
    assert panels[a["review_id"]]["moved"] is True and panels[a["review_id"]]["x"] == 0.4 and panels[b["review_id"]]["moved"] is False
    assert post(base, {"action": "review_layout", "id": tid, "project": "proj-a", "panels": {a["review_id"]: {"x": 0.01, "y": 0.15, "moved": False}}})[0] == 200
    assert get(base, f"/api/target?id={tid}&project=proj-a")[1]["layout"]["panels"][a["review_id"]]["moved"] is False

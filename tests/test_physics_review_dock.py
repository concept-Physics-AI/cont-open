"""Physics 오른쪽 고정 검토(DOCK-01~10 중 표시 구조): 기본은 활성 검토 하나가 오른쪽에서 편집되고 장면 위 창은 0개다.
창은 사용자가 '창으로 펼치기'를 눌렀을 때만 뜨며, 같은 검토의 편집 폼은 한 곳에만 있다. 실제 브라우저·실제 클릭으로 확인한다."""
from __future__ import annotations

import json

import pytest

from occlusion_probe import measure
from test_physics_review import _faces, _mk, _target, env, get, post  # noqa: F401  (fixtures)
from test_physics_review_flow import _new, _open, _tab, br, gw, plate_file  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser


def _three(pg, by):
    return [_new(pg, by[k], False, float_win=False) for k in ("hole.1", "edge.x1", "top")]


@pytest.mark.parametrize("vp", [(1440, 900), (1280, 720)])
def test_default_is_right_dock_with_no_floating_windows_and_clear_main_faces(gw, br, plate_file, vp):
    pg, prov, by, errs = _open(gw, br, plate_file, vp)
    ids = _three(pg, by)
    pg.wait_for_timeout(800)
    assert pg.locator(".grw").count() == 0                                                            # 기본 화면에 장면 위 창이 없다
    host = pg.locator("#grevdetail")
    assert host.is_visible() and host.get_attribute("data-review") == ids[-1]                         # 활성 검토가 오른쪽에서 편집된다
    assert [pg.locator(f"#grevdetail [data-act=tab][data-tab={t}]").count() for t in ("chat", "cond", "hyp", "res")] == [1, 1, 1, 1]
    assert pg.locator("#grevlines g[data-review]").count() == 3 and pg.locator("#grevlines line").count() == 0   # 마커는 창 없이 표시, 연결선은 없다
    m = measure(pg)
    for k in ("hole", "load", "fixed", "union"):
        assert m[k]["n"] >= 20 and m[k]["occluded"] == 0 and m[k]["offscreen"] == 0, (k, m[k])
    r = pg.evaluate("(()=>{const c=document.getElementById('gcolR').getBoundingClientRect(),s=document.getElementById('gscene').getBoundingClientRect();return [c.left,s.right]})()")
    assert r[1] <= r[0] + 1, r                                                                        # 오른쪽 패널과 CAD 장면이 겹치지 않는다
    assert not errs, errs


def test_tab_switch_makes_no_requests_and_chip_switch_keeps_each_review_draft(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    ids = _three(pg, by)
    posts = []
    pg.on("request", lambda q: posts.append(q.post_data) if q.method == "POST" else None)
    n0 = len(posts)
    for t in ("cond", "hyp", "res", "chat", "cond", "chat"):
        _tab(pg, "#grevdetail", t)
    assert len(posts) == n0                                                                           # 탭 전환은 API 0회
    pg.click(f".grchip[data-review='{ids[0]}']")
    pg.wait_for_function("(r)=>document.getElementById('grevdetail').dataset.review===r", arg=ids[0], timeout=10000)
    pg.fill("#grevdetail textarea.grin", "A에 쓰던 글")
    pg.click(f".grchip[data-review='{ids[1]}']")
    pg.wait_for_function("(r)=>document.getElementById('grevdetail').dataset.review===r", arg=ids[1], timeout=10000)
    assert pg.input_value("#grevdetail textarea.grin") == ""
    pg.click(f".grchip[data-review='{ids[0]}']")
    pg.wait_for_function("(r)=>document.getElementById('grevdetail').dataset.review===r", arg=ids[0], timeout=10000)
    assert pg.input_value("#grevdetail textarea.grin") == "A에 쓰던 글"                                 # 다녀와도 A의 초안이 남는다
    assert not errs, errs


def test_explicit_window_has_a_single_edit_host_and_moves_back_to_dock_with_draft(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    ids = _three(pg, by)
    rid = ids[-1]
    pg.fill("#grevdetail textarea.grin", "도킹에서 쓰는 글")
    pg.click("#grfloat")
    pg.wait_for_selector(f".grw[data-review='{rid}']", timeout=10000)
    assert pg.locator("#grevdetail textarea.grin").count() == 0                                       # 고정 쪽에는 편집란이 없다
    assert pg.locator("textarea.grin").count() == 1                                                   # 같은 검토의 편집란은 한 곳
    assert pg.input_value(f".grw[data-review='{rid}'] textarea.grin") == "도킹에서 쓰는 글"
    assert pg.locator(".grw").count() == 1                                                            # 선택한 검토만 창으로 뜬다
    pg.click(f".grw[data-review='{rid}'] [data-act=dock]")
    pg.wait_for_selector("#grevdetail textarea.grin", timeout=10000)
    assert pg.locator(".grw").count() == 0 and pg.input_value("#grevdetail textarea.grin") == "도킹에서 쓰는 글"
    assert not errs, errs


def test_floating_choice_is_saved_and_restored_but_viewing_alone_saves_nothing(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    ids = _three(pg, by)
    pg.click(f".grchip[data-review='{ids[0]}']")
    pg.wait_for_function("(r)=>document.getElementById('grevdetail').dataset.review===r", arg=ids[0], timeout=10000)
    pg.click("#grfloat")
    pg.wait_for_function("(r)=>window.__gen.W.T.layout.panels[r].floating===true", arg=ids[0], timeout=10000)
    saved = []
    pg.on("request", lambda q: saved.append(json.loads(q.post_data or "{}").get("action")) if q.method == "POST" else None)
    pg.reload()
    pg.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===3", timeout=30000)
    pg.wait_for_selector(f".grw[data-review='{ids[0]}']", timeout=20000)
    assert pg.locator(".grw").count() == 1                                                            # 선택한 표시 방식만 복원
    assert pg.evaluate("window.__gen.W.T.layout.presentation_version") == 2
    assert "review_layout" not in saved                                                               # 열람·새로고침만으로 배치를 저장하지 않는다
    assert not errs, errs


def test_layout_save_failure_is_shown_and_choice_stays_on_screen(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1440, 900))
    ids = _three(pg, by)
    pg.route("**/api/target", lambda r: r.abort() if "review_layout" in (r.request.post_data or "") else r.continue_())
    pg.click("#grfloat")
    pg.wait_for_selector("#greverror:not([hidden])", timeout=10000)
    assert "저장하지 못" in pg.inner_text("#greverror") and pg.locator(".grw").count() == 1          # 실패를 알리고 화면 선택은 유지한다
    pg.unroute("**/api/target")
    assert not [e for e in errs if "Failed" not in e], errs


def test_legacy_layout_without_floating_is_read_as_dock(env):
    base, prov, f = env
    t = _target(base, f)
    tid, by = t["target_id"], _faces(t)
    a = _mk(base, tid, by["hole.1"], "A")
    lay = get(base, f"/api/target?id={tid}&project=proj-a")[1]["layout"]
    assert lay["panels"][a["review_id"]]["docked"] is False and "floating" not in lay["panels"][a["review_id"]] and "presentation_version" not in lay
    assert post(base, {"action": "review_layout", "id": tid, "project": "proj-a", "panels": {a["review_id"]: {"floating": True}}})[0] == 200
    lay = get(base, f"/api/target?id={tid}&project=proj-a")[1]["layout"]
    assert lay["panels"][a["review_id"]]["floating"] is True and lay["presentation_version"] == 2

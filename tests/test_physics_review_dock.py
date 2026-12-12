"""Physics 오른쪽 고정 검토(DOCK-01~10 중 표시 구조): 기본은 활성 검토 하나가 오른쪽에서 편집되고 장면 위 창은 0개다.
창은 사용자가 '창으로 펼치기'를 눌렀을 때만 뜨며, 같은 검토의 편집 폼은 한 곳에만 있다. 실제 브라우저·실제 클릭으로 확인한다."""
from __future__ import annotations

import json

import pytest

from occlusion_probe import measure
from test_physics_review import _faces, _mk, _target, env, get, post  # noqa: F401  (fixtures)
from test_physics_review_flow import _new, _open, _shot, _tab, br, gw, plate_file  # noqa: F401  (fixtures)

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


def test_review_pair_resize_move_and_reopen_from_project(gw, br, plate_file):
    pg, prov, by, errs = _open(gw, br, plate_file, (1280, 720))
    a, b, c = _three(pg, by)
    target = pg.evaluate("window.__gen.W.T.target_id")
    reviews = pg.evaluate("window.__gen.W.T.reviews")
    posts = []
    pg.on("request", lambda q: posts.append(q.post_data_json["action"]) if q.method == "POST" else None)

    def layout_response(response):
        request = response.request
        return request.method == "POST" and request.post_data_json.get("action") == "review_layout"

    def window(page, rid):
        return page.locator(f".grw[data-review='{rid}']")

    def drag(control, dx, dy):
        box = control.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        pg.mouse.move(x, y)
        pg.mouse.down()
        pg.mouse.move(x + dx, y + dy, steps=5)
        pg.mouse.up()

    with pg.expect_response(layout_response) as placed:
        pg.get_by_role("button", name="A·B 나란히 배치").click()
    assert placed.value.ok
    wa, wb = window(pg, a), window(pg, b)
    assert wa.get_attribute("data-collapsed") == wb.get_attribute("data-collapsed") == "false"
    assert window(pg, c).count() == 0  # 세 번째 검토의 도킹 상태는 그대로
    original_a, original_b = wa.bounding_box(), wb.bounding_box()
    assert original_a["x"] + original_a["width"] < original_b["x"]
    assert original_a["y"] == original_b["y"]
    _shot(pg, "physics_review_ab_side_by_side_1280.png")

    corner = wa.locator(".grresize")
    with pg.expect_response(layout_response) as width_change:
        drag(corner, -42, 0)
    assert width_change.value.ok
    narrower = wa.bounding_box()
    assert narrower["width"] == pytest.approx(original_a["width"] - 42, abs=2)
    assert narrower["height"] == pytest.approx(original_a["height"], abs=1)
    with pg.expect_response(layout_response) as taller:
        drag(corner, 0, 46)
    assert taller.value.ok
    resized = wa.bounding_box()
    assert resized["width"] == pytest.approx(narrower["width"], abs=1)
    assert resized["height"] == pytest.approx(narrower["height"] + 46, abs=2)
    assert wb.bounding_box() == original_b

    with pg.expect_response(layout_response) as moved:
        drag(wa.locator(".grwh .grname"), 18, 30)
    assert moved.value.ok
    moved_a = wa.bounding_box()
    assert moved_a["x"] == pytest.approx(resized["x"] + 18, abs=2)
    assert moved_a["y"] == pytest.approx(resized["y"] + 30, abs=2)

    assert posts == ["review_layout"] * 4
    assert not prov.seen
    pg.close()
    reopened = br.new_page(viewport={"width": 1280, "height": 720})
    reopened.on("pageerror", lambda error: errs.append(str(error)))
    reopened_posts = []
    reopened.on("request", lambda q: reopened_posts.append(q.url) if q.method == "POST" else None)
    reopened.goto(gw[0] + "/physics?project=prj-rv")
    reopened.locator(f"#oldlist button[data-target='{target}']").click()
    window(reopened, a).wait_for()
    assert window(reopened, a).bounding_box() == pytest.approx(moved_a, abs=1)
    assert window(reopened, b).bounding_box() == pytest.approx(original_b, abs=1)
    assert reopened.evaluate("window.__gen.W.T.reviews") == reviews
    assert not reopened.evaluate("window.__gen.W.T.runs")
    _shot(reopened, "physics_review_ab_reopened_1280.png")

    reopened.set_viewport_size({"width": 1060, "height": 720})
    reopened.wait_for_function("""([a, b]) => {
      const bounds = id => document.querySelector('.grw[data-review="' + id + '"]').getBoundingClientRect();
      return bounds(a).right < bounds(b).left;
    }""", arg=[a, b], timeout=5000)
    reopened.set_viewport_size({"width": 390, "height": 844})
    window(reopened, a).wait_for(state="hidden")
    assert not reopened.locator("#grevside").is_visible()
    reopened.set_viewport_size({"width": 1280, "height": 720})
    window(reopened, a).wait_for()
    assert window(reopened, a).bounding_box() == pytest.approx(moved_a, abs=1)
    assert not reopened_posts and not errs, (reopened_posts, errs)

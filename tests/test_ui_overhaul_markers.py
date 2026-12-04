"""UI 개편 표식: Physics 대상 연결 구분, 좁은 화면 서랍 닫기, 정상 상태 배지 숨김."""
from cont.dialogue.serve_studio import PAGE
from cont.view import switcher
from cont.view.phys3d import app_js


def test_physics_marks_project_target_vs_default_scene():
    js = app_js.__dict__.get("JS") or "".join(v for v in vars(app_js).values() if isinstance(v, str))
    assert "linkstate" in js and "기본 장면 · 프로젝트에 연결되지 않음" in js and "에 연결된 대상" in js


def test_studio_closes_drawer_after_project_change_on_narrow_screens():
    assert PAGE.count("__closeSide()") >= 2 or PAGE.count("window.__closeSide)window.__closeSide()") >= 2


def test_common_top_hides_normal_status_badges():
    js = switcher.SWITCHER_JS
    assert "te.hidden=!t" in js and "ce.hidden=(s[1]==='ok')" in js

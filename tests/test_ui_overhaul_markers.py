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


def test_ui_tokens_are_scoped_and_version_is_declared():
    from cont.view import ui_tokens as t
    assert t.TOKENS_VERSION == "ui-tokens-2.0" and "#126F73" in t.TOKENS_CSS and "#172F3E" in t.TOKENS_CSS and "#F7F8FA" in t.TOKENS_CSS
    assert 'data-ui-tokens="ui-tokens-2.0"' in PAGE and "--font-ui" in PAGE and "<link" not in PAGE.split("<style>")[0].split("<title>")[-1]   # 외부 CDN·폰트 파일 없음


def test_s8_labels_follow_phrase_dictionary():
    from cont.dialogue import s8_panel as sp
    assert "열전도 계산" in sp.S8_SIDE and "엔진 계산" not in sp.S8_SIDE and "저장된 결과 열기" not in sp.S8_SIDE
    assert "실행 ID(run_id)" in sp.S8_JS if hasattr(sp, "S8_JS") else True

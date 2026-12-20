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


def test_studio_sidebar_is_new_work_search_recent_only():
    from cont.dialogue.serve_studio import PAGE
    side = PAGE[PAGE.index('<aside id="side"'):PAGE.index("</aside>")]
    assert "＋ 새 작업" in side and 'id="hq"' in side and "최근 작업" in side
    for gone in ("<h2>프로젝트</h2>", "<h2>Physics</h2>", "<h2>결과</h2>", "<h2>계산</h2>", 'id="s8b"', 'id="gb"', 'id="phb"', 'id="ib"', 'id="sv"'):
        assert gone not in side, gone                                           # 반복 버튼은 현재 작업(입력창 위 칩)·더 보기 메뉴로 옮겼다
    comp = PAGE[PAGE.index('<div id="comp">'):PAGE.index("</main>")]
    assert 'id="s8b"' not in comp and 'id="gb"' not in comp and 'id="phb"' not in comp and 'id="matplus"' in comp      # 칩 줄 대신 입력줄 옆 ＋, 작업은 메뉴로
    mm = PAGE[PAGE.index('id="mm"'):PAGE.index('<div id="ctx"')]
    assert all(f'id="{i}"' in mm for i in ("sv", "ib", "pj", "s8b", "gb", "phb", "imgb", "exo"))


def test_studio_start_is_input_centered_without_big_cards():
    from cont.dialogue.serve_studio import PAGE
    assert "function startCard" not in PAGE and 'class="start"' not in PAGE
    assert "main.is-empty" in PAGE and "예시 질문" in PAGE


def test_top_bar_has_project_and_account_menus_and_hides_internal_info():
    from cont.view.switcher import switcher_html, SWITCHER_JS
    h = switcher_html("studio", {"studio": "/", "physics": "/p", "fab": "/f"})
    assert 'id="cont-pm"' in h and 'id="cont-pslot"' in h and 'id="cont-am"' in h and "hidden>계정" not in h
    assert 'id="cont-target" hidden' in h and 'id="cont-conn" role="status" hidden' in h      # 대상·정상 연결 배지는 기본 숨김
    assert "<details class=\"psx\"><summary>개발 정보</summary>" in h                          # 내부·개발 정보는 상세 안
    assert "location.protocol!=='https:'" in SWITCHER_JS and "'/logout'" in SWITCHER_JS


def test_fab_my_work_single_entry_and_studio_handoff():
    from cont.fab import workspace_ui as wu
    src = wu.WS_HTML + wu.WS_JS
    assert 'id="wkp-l"' in src and 'id="imp-d"' in src                           # 한 화면에 프로젝트 저장 결과와 가져오기(접힘)
    assert "Studio 질문으로 보내기" in src and "'/api/draft'" in src and "draft='+encodeURIComponent" in src and "ask='+encodeURIComponent" not in src and "AI에게 보내기(미연결)" not in src   # 질문·자료는 서버 초안 ID로 전달(URL에 본문 없음)
    assert "작업 화면에 바로 놓는다" in src                                       # 별도 놓기 단계 없음


def test_top_bar_does_not_clip_open_menu_panels():
    from cont.view.switcher import SWITCHER_CSS
    rule = SWITCHER_CSS[SWITCHER_CSS.index(".psw .psr{"):]
    rule = rule[:rule.index("}")]
    assert "overflow:hidden" not in rule          # 열린 프로젝트·계정 메뉴 패널이 막대 안에서 잘리면 프로젝트 전환이 불가능해진다


def test_project_select_label_hides_internal_id_unless_names_collide():
    from cont.dialogue.serve_studio import PAGE
    assert 'o.textContent=s.projects.filter(q=>q.name===p.name).length>1?p.name+" ("+p.id+")":p.name;' in PAGE
    assert PAGE.count("s.projects.filter(") == 1          # 다른 목록(srp)에는 s가 없으므로 같은 식을 복사하면 ReferenceError가 난다

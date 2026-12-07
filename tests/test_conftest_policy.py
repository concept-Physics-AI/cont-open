"""필수 브라우저 모드: Playwright 부재로 건너뛴 시험은 실패로 바뀐다(T01). 선택 실행에서는 건너뜀 그대로."""
import subprocess
import sys
import textwrap


def _run(tmp_path, env_extra):
    t = tmp_path / "test_x.py"
    t.write_text(textwrap.dedent('''
        import pytest
        def test_needs_browser():
            pytest.importorskip("playwright_nonexistent_module")
        def test_plain_skip():
            pytest.skip("그냥 건너뜀")
    '''), encoding="utf-8")
    import os, shutil
    shutil.copy(os.path.join(os.path.dirname(__file__), "conftest.py"), tmp_path / "conftest.py")
    env = {**os.environ, **env_extra}
    r = subprocess.run([sys.executable, "-m", "pytest", str(t), "-q", "-p", "no:cacheprovider", "-o", "addopts=", "-rs"], cwd=tmp_path, env=env, capture_output=True, text=True)
    return r.returncode, r.stdout


def test_required_mode_turns_browser_skip_into_failure_but_not_other_skips(tmp_path):
    code, out = _run(tmp_path, {"CONT_REQUIRE_BROWSER": "1"})
    assert code == 1 and "2 failed" in out and "필수 브라우저 모드" in out          # 이 파일은 playwright가 들어 있어 브라우저 시험이다: 이유와 상관없이 건너뜀은 미실행
    assert "필수 브라우저 시험이 건너뛰어졌습니다" in out


def test_allowed_skip_marker_is_the_only_exception_in_required_mode(tmp_path):
    import os, shutil
    (tmp_path / "test_a.py").write_text('import pytest\n# playwright\ndef test_ok():\n    pytest.skip("[allowed-skip] 이 환경에는 GPU가 없음")\ndef test_bad():\n    pytest.skip("그냥")\n', encoding="utf-8")
    shutil.copy(os.path.join(os.path.dirname(__file__), "conftest.py"), tmp_path / "conftest.py")
    r = subprocess.run([sys.executable, "-m", "pytest", "test_a.py", "-q", "-p", "no:cacheprovider", "-o", "addopts=", "-rs"], cwd=tmp_path, env={**os.environ, "CONT_REQUIRE_BROWSER": "1"}, capture_output=True, text=True)
    assert "1 failed" in r.stdout and "1 skipped" in r.stdout and r.returncode == 1


def test_explicit_list_and_gateway_fixture_also_mark_browser(tmp_path):
    import os, shutil
    (tmp_path / "test_listed.py").write_text('def test_x():\n    pass\n', encoding="utf-8")
    (tmp_path / "test_fx.py").write_text('import pytest\n@pytest.fixture\ndef gateway():\n    return 1\ndef test_y(gateway):\n    pass\ndef test_z():\n    pass\n', encoding="utf-8")
    (tmp_path / "browser_required.txt").write_text("# 설명\ntest_listed.py\n", encoding="utf-8")
    shutil.copy(os.path.join(os.path.dirname(__file__), "conftest.py"), tmp_path / "conftest.py")
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-m", "browser", "-p", "no:cacheprovider", "-o", "addopts="], cwd=tmp_path, capture_output=True, text=True)
    assert "test_listed.py::test_x" in r.stdout and "test_fx.py::test_y" in r.stdout and "test_z" not in r.stdout


def test_every_test_using_gateway_fixture_is_collected_as_browser():
    import os
    here = os.path.dirname(__file__)
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-m", "browser", "-p", "no:cacheprovider", "-o", "addopts=", here], capture_output=True, text=True)
    got = {os.path.basename(ln.split("::")[0]) for ln in r.stdout.splitlines() if "::" in ln}
    users = {f for f in os.listdir(here) if f.startswith("test_") and f != "test_conftest_policy.py" and "(gateway" in open(os.path.join(here, f), encoding="utf-8").read()}
    assert users and not (users - got), sorted(users - got)


def test_optional_mode_keeps_skips_and_reports_counts(tmp_path):
    code, out = _run(tmp_path, {"CONT_REQUIRE_BROWSER": "0"})
    assert code == 0 and "2 skipped" in out and "선택 실행 모드" in out and "시험 집계: " in out


def _run_module_level(tmp_path, env_extra):
    import os, shutil
    (tmp_path / "test_m.py").write_text('import pytest\npw = pytest.importorskip("playwright_nonexistent_module")\ndef test_a():\n    pass\n', encoding="utf-8")
    shutil.copy(os.path.join(os.path.dirname(__file__), "conftest.py"), tmp_path / "conftest.py")
    r = subprocess.run([sys.executable, "-m", "pytest", "test_m.py", "-q", "-p", "no:cacheprovider", "-o", "addopts=", "-rs"], cwd=tmp_path, env={**os.environ, **env_extra}, capture_output=True, text=True)
    return r.returncode, r.stdout


def test_collection_stage_skip_also_fails_in_required_mode(tmp_path):
    code, out = _run_module_level(tmp_path, {"CONT_REQUIRE_BROWSER": "1"})
    assert code != 0 and "수집 단계에서 건너뛰어졌습니다" in out
    code, out = _run_module_level(tmp_path, {"CONT_REQUIRE_BROWSER": "0"})
    assert code in (0, 5) and "skipped" in out                                            # 모듈 전체가 건너뛰어져 실행할 시험이 없으면 종료 코드 5


def test_browser_marker_is_applied_to_every_playwright_test_file():
    import os, re
    here = os.path.dirname(__file__)
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-m", "browser", "-p", "no:cacheprovider", "-o", "addopts=", here], capture_output=True, text=True)
    files = {ln.split("::")[0] for ln in r.stdout.splitlines() if "::" in ln}
    want = {f"tests/{f}" if False else os.path.join("tests", f) for f in os.listdir(here) if f.startswith("test_") and f != "test_conftest_policy.py"
            and "playwright" in open(os.path.join(here, f), encoding="utf-8").read()}
    got = {os.path.normpath(f) for f in files}
    missing = {w for w in want if os.path.normpath(w) not in got and os.path.basename(w) not in {os.path.basename(g) for g in got}}
    assert not missing, sorted(missing)[:5]
    assert "test_studio_draft_ui.py" in {os.path.basename(g) for g in got} and "test_s8_panel_ui.py" in {os.path.basename(g) for g in got}      # 목록에서 빠졌던 시험


def test_every_test_taking_a_browser_fixture_is_collected_as_browser_and_server_tests_stay_general():
    """gw·br·browser·gateway fixture를 인자로 받는 시험 함수는 모두 -m browser로 수집돼야 한다(소스에 playwright가 없어 분류에서 빠진 사고 방지).
    같은 파일의 서버 시험(브라우저 fixture 없음)은 일반 작업에 남는다.
    범위: 최상위 시험 함수의 직접 인자(gw·br·browser·gateway)만 본다. 클래스 안의 시험, 다른 fixture를 거쳐 간접으로 브라우저를 여는 시험, 이 이름이 아닌 fixture는 보장하지 않는다(그 경우 소스에 playwright가 있거나 browser_required.txt에 파일을 적어야 한다)."""
    import ast, os
    here = os.path.dirname(__file__)
    want = set()
    for f in sorted(os.listdir(here)):
        if not f.startswith("test_") or f == "test_conftest_policy.py":
            continue
        for n in ast.parse(open(os.path.join(here, f), encoding="utf-8").read()).body:
            if isinstance(n, ast.FunctionDef) and n.name.startswith("test_") and {a.arg for a in n.args.args} & {"gw", "br", "browser", "gateway"}:
                want.add(f"{f}::{n.name}")
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-m", "browser", "-p", "no:cacheprovider", "-o", "addopts=", here], capture_output=True, text=True)
    assert r.returncode == 0, ("수집이 실패했다(일부 출력으로 정책을 통과시키지 않는다)", r.returncode, r.stdout[-400:], r.stderr[-400:])
    got = {f"{os.path.basename(ln.split('::')[0])}::{ln.split('::')[1].split('[')[0]}" for ln in r.stdout.splitlines() if "::" in ln}
    assert want and not (want - got), sorted(want - got)
    r2 = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-m", "not browser", "-p", "no:cacheprovider", "-o", "addopts=", os.path.join(here, "test_static_to_server_state.py")], capture_output=True, text=True)
    assert r2.returncode == 0, (r2.returncode, r2.stdout[-300:], r2.stderr[-300:])
    assert "test_sessions_endpoint_lists_minimal_fields" in r2.stdout and "test_state_transitions_are_explicit" not in r2.stdout

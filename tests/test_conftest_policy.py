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
    assert code == 1 and "1 failed" in out and "1 skipped" in out and "필수 브라우저 모드" in out
    assert "필수 브라우저 시험이 건너뛰어졌습니다" in out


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

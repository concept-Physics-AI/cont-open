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

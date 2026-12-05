"""시험 공통 설정: 화면 시험이 PINN을 오래 학습하지 않도록 열 비교 화면은 짧은 설정을 쓴다 (수렴을 기대하지 않는 시험용)."""
import os

os.environ.setdefault("CONT_HEAT_COMPARE_PROFILE", "smoke")
# 시험을 둘 이상 동시에 돌리면 수치 라이브러리의 스레드가 CPU를 서로 뺏어 HTTP 시험이 시간초과로 실패했다.
# numpy를 불러오기 전에 스레드 수를 1로 고정한다 (이미 환경에 정해 둔 값이 있으면 그대로 둔다).
for _k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_k, "1")


# --- 필수 브라우저 시험의 건너뜀을 성공으로 두지 않는다(T01) ---
# CONT_REQUIRE_BROWSER=1(필수 CI)이면 Playwright·Chromium이 없어서 건너뛴 시험은 실패로 바꾼다. 로컬 선택 실행(변수 없음)은 이전처럼 건너뛴다.
# 실행 끝에 수집·통과·실패·건너뜀 수와 건너뜀 이유를 한 줄씩 남겨 시험 수를 근거 없이 말하지 않게 한다.
import pytest  # noqa: E402

_BROWSER_WORDS = ("playwright", "chromium", "executable doesn't exist", "browsertype.launch")


def pytest_configure(config):
    config.addinivalue_line("markers", "browser: Playwright·Chromium이 필요한 화면 시험(소스에 playwright가 있으면 자동으로 붙는다). 필수 CI는 -m browser로 모두 돌린다")


def pytest_collection_modifyitems(config, items):
    cache: dict = {}
    for it in items:
        f = str(it.fspath)
        if f not in cache:
            try:
                cache[f] = "playwright" in open(f, encoding="utf-8").read()
            except OSError:
                cache[f] = False
        if cache[f] and os.path.basename(f) != "test_conftest_policy.py":
            it.add_marker(pytest.mark.browser)


@pytest.hookimpl(hookwrapper=True)
def pytest_make_collect_report(collector):
    """수집 단계의 건너뜀(모듈 맨 위 importorskip)도 필수 브라우저 모드에서는 실패로 본다(실행 단계 검사만으로는 이것을 놓친다)."""
    out = yield
    rep = out.get_result()
    if os.environ.get("CONT_REQUIRE_BROWSER") == "1" and rep.outcome == "skipped":
        reason = str(rep.longrepr[-1] if isinstance(rep.longrepr, tuple) else rep.longrepr).lower()
        if any(w in reason for w in _BROWSER_WORDS):
            rep.outcome = "failed"
            rep.longrepr = "필수 브라우저 시험 모듈이 수집 단계에서 건너뛰어졌습니다(성공으로 보지 않습니다): " + reason[:200]


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    out = yield
    rep = out.get_result()
    if os.environ.get("CONT_REQUIRE_BROWSER") == "1" and rep.skipped:
        reason = str(rep.longrepr[-1] if isinstance(rep.longrepr, tuple) else rep.longrepr).lower()
        if any(w in reason for w in _BROWSER_WORDS):
            rep.outcome = "failed"
            rep.longrepr = "필수 브라우저 시험이 건너뛰어졌습니다(성공으로 보지 않습니다): " + reason[:200]


def pytest_terminal_summary(terminalreporter):
    tr = terminalreporter
    c = {k: len(tr.stats.get(k, [])) for k in ("passed", "failed", "skipped", "error", "xfailed", "xpassed")}
    tr.write_line("시험 집계: " + ", ".join(f"{k} {v}" for k, v in c.items()) + (" · 필수 브라우저 모드" if os.environ.get("CONT_REQUIRE_BROWSER") == "1" else " · 선택 실행 모드"))
    for r in tr.stats.get("skipped", [])[:20]:
        tr.write_line("  건너뜀: " + str(getattr(r, "nodeid", "")) + " — " + str(r.longrepr[-1] if isinstance(r.longrepr, tuple) else r.longrepr)[:120])

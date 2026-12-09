"""시험 공통 설정: 화면 시험이 PINN을 오래 학습하지 않도록 열 비교 화면은 짧은 설정을 쓴다 (수렴을 기대하지 않는 시험용)."""
import os
import re

os.environ.setdefault("CONT_HEAT_COMPARE_PROFILE", "smoke")
# 시험을 둘 이상 동시에 돌리면 수치 라이브러리의 스레드가 CPU를 서로 뺏어 HTTP 시험이 시간초과로 실패했다.
# numpy를 불러오기 전에 스레드 수를 1로 고정한다 (이미 환경에 정해 둔 값이 있으면 그대로 둔다).
for _k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_k, "1")


try:                                      # 3층 목록이 쓰는 고정 기록 읽기 모듈을 등록한다(정책 시험이 복사한 conftest에는 src가 없을 수 있다)
    import cont.fab.s8_pin  # noqa: F401
    import cont.view.phys3d.pinned_ref  # noqa: F401
except ImportError:
    pass


# --- 필수 브라우저 시험의 건너뜀을 성공으로 두지 않는다(T01) ---
# CONT_REQUIRE_BROWSER=1(필수 CI)이면 Playwright·Chromium이 없어서 건너뛴 시험은 실패로 바꾼다. 로컬 선택 실행(변수 없음)은 이전처럼 건너뛴다.
# 실행 끝에 수집·통과·실패·건너뜀 수와 건너뜀 이유를 한 줄씩 남겨 시험 수를 근거 없이 말하지 않게 한다.
import pytest  # noqa: E402

_BROWSER_WORDS = ("playwright", "chromium", "executable doesn't exist", "browsertype.launch")


def pytest_configure(config):
    config.addinivalue_line("markers", "browser: Playwright·Chromium이 필요한 화면 시험(소스에 playwright가 있으면 자동으로 붙는다). 필수 CI는 -m browser로 모두 돌린다")


_BROWSER_FIXTURES = ("gateway",)         # 이 fixture를 쓰는 시험은 소스에 playwright라는 글자가 없어도 브라우저 시험으로 본다(공통 fixture로 옮긴 시험 누락 방지)
ALLOWED_SKIP = "[allowed-skip]"          # 필수 브라우저 시험을 건너뛸 수 있는 유일한 표시: 이유 문장에 이 표지를 적고 그 사유는 보고에 따로 적는다


def _browser_listed(f: str) -> bool:
    """명시 목록(tests/browser_required.txt)의 파일은 소스 내용과 무관하게 브라우저 시험이다."""
    try:
        names = {ln.strip() for ln in open(os.path.join(os.path.dirname(__file__), "browser_required.txt"), encoding="utf-8") if ln.strip() and not ln.startswith("#")}
    except OSError:
        return False
    return os.path.basename(f) in names


def pytest_collection_modifyitems(config, items):
    cache: dict = {}
    for it in items:
        f = str(it.fspath)
        if os.path.basename(f) != "test_conftest_policy.py" and (_browser_listed(f) or any(x in getattr(it, "fixturenames", ()) for x in _BROWSER_FIXTURES)):
            it.add_marker(pytest.mark.browser)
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


def _run_diag() -> str:
    """서버 실행 작업의 현재 상태(시간초과 원인 조사용). 계산 잠금·진행 중 실행·살아 있는 스레드 수. 모듈이 없는 환경(정책 시험이 복사한 conftest)에서는 빈 문자열이다."""
    try:
        import threading
        from cont.view.phys3d import review_runs as rr
        act = [(k, v.get("state"), v.get("review_id")) for k, v in list(rr._RUNNING.items())]
        return f"compute_locked={rr._COMPUTE.locked()} running={act} unlogged={list(rr._UNLOGGED)} threads={threading.active_count()} hooks={[n for n in ('BEFORE_COMPUTE','DURING_COMPUTE','AFTER_ADOPT_SAVE','AFTER_FINAL') if getattr(rr, n, None) is not None]}"
    except Exception:
        return ""


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    out = yield
    rep = out.get_result()
    setattr(item, "rep_" + rep.when, rep)                                                         # 추적 보존 여부를 시험 끝에서 판단하려고 단계별 결과를 붙인다
    if rep.when in ("call", "teardown"):
        d = _run_diag()
        leak = rep.when == "teardown" and (("running=[]" not in d) or ("compute_locked=True" in d) or ("hooks=[]" not in d))   # 정리(teardown)가 끝났는데도 남은 것만 누수로 본다
        if rep.failed and rep.when == "call" and os.environ.get("CONT_EVIDENCE_DIR"):
            try:
                import faulthandler
                with open(os.path.join(os.environ["CONT_EVIDENCE_DIR"], "threads-" + re.sub(r"[^A-Za-z0-9_]+", "_", item.nodeid)[-90:] + ".txt"), "w", encoding="utf-8") as f:
                    faulthandler.dump_traceback(file=f, all_threads=True)                       # 실패 시점의 모든 스레드 위치(잠금·fsync 대기 확인)
            except OSError:
                pass
        if d and rep.failed and rep.when == "call":
            rep.sections.append(("실행 상태 진단(실패 시점)", d))                                  # 시간초과 같은 실패의 원인 조사 근거(앞선 시험이 남긴 실행이 계산 잠금을 쥐고 있었는지)
        if d and leak and os.environ.get("CONT_EVIDENCE_DIR"):
            try:
                with open(os.path.join(os.environ["CONT_EVIDENCE_DIR"], "run-state-leaks.log"), "a", encoding="utf-8") as f:
                    f.write(f"{item.nodeid} {rep.outcome} {d}\n")                                   # 시험이 끝났는데 실행·잠금·훅이 남아 있으면 다음 시험을 늦출 수 있다
            except OSError:
                pass
    if os.environ.get("CONT_REQUIRE_BROWSER") == "1" and rep.skipped:
        reason = str(rep.longrepr[-1] if isinstance(rep.longrepr, tuple) else rep.longrepr).lower()
        marked = item.get_closest_marker("browser") is not None
        # 브라우저 표시가 붙은 시험의 건너뜀은 이유와 상관없이 미실행이다. 허용 표지가 있는 것만 건너뜀으로 남기고 보고에 사유를 적는다
        if (any(w in reason for w in _BROWSER_WORDS) or marked) and ALLOWED_SKIP not in reason:
            rep.outcome = "failed"
            rep.longrepr = "필수 브라우저 시험이 건너뛰어졌습니다(성공으로 보지 않습니다): " + reason[:200]


def pytest_terminal_summary(terminalreporter):
    tr = terminalreporter
    c = {k: len(tr.stats.get(k, [])) for k in ("passed", "failed", "skipped", "error", "xfailed", "xpassed")}
    tr.write_line("시험 집계: " + ", ".join(f"{k} {v}" for k, v in c.items()) + (" · 필수 브라우저 모드" if os.environ.get("CONT_REQUIRE_BROWSER") == "1" else " · 선택 실행 모드"))
    for r in tr.stats.get("skipped", [])[:20]:
        tr.write_line("  건너뜀: " + str(getattr(r, "nodeid", "")) + " — " + str(r.longrepr[-1] if isinstance(r.longrepr, tuple) else r.longrepr)[:120])

# ---- 시간초과 원인 조사용 계측(제품 동작·판정에 영향 없음): 증거 폴더가 지정된 실행에서만 켠다 ----
_PROBE = {"node": "-", "stop": False}


def _fsync_probe(path):
    """2초마다 작은 파일을 fsync해 걸린 시간을 기록한다. 서버 요청이 fsync에서 멈추는 시간초과와 시험 순서를 맞춰 보기 위한 것."""
    import tempfile
    import time as _t
    while not _PROBE["stop"]:
        try:
            fd, tmp = tempfile.mkstemp(prefix=".probe.")
            try:
                os.write(fd, b"x" * 2000)
                t0 = _t.time(); os.fsync(fd); dt = _t.time() - t0
            finally:
                os.close(fd); os.unlink(tmp)
            if dt > 0.2:                                                                       # 느린 것만 남긴다(정상은 수 ms)
                with open(path, "a", encoding="utf-8") as f:
                    f.write(f"{_t.strftime('%H:%M:%S')} fsync={dt:.2f}s node={_PROBE['node']}\n")
        except OSError:
            pass
        _t.sleep(2)


def pytest_sessionstart(session):
    ed = os.environ.get("CONT_EVIDENCE_DIR")
    if ed:
        import threading
        os.makedirs(ed, exist_ok=True)
        import builtins, time as _t
        builtins._CONT_INFLIGHT = {}                                                              # 지금 실행 중인 저장 호출(스레드→(이름, 시작 시각)). 실패 때 얼마나 오래 걸렸는지 본다
        for _name in ("fsync", "replace"):
            def _wrap(real, name):
                def f(*a, **k):
                    key = threading.get_ident(); builtins._CONT_INFLIGHT[key] = (name, _t.time())
                    try:
                        return real(*a, **k)
                    finally:
                        t0 = builtins._CONT_INFLIGHT.pop(key, (name, _t.time()))[1]
                        if _t.time() - t0 > 0.3:
                            with open(os.path.join(ed, "slow-io.log"), "a", encoding="utf-8") as lf:
                                lf.write(f"{_t.strftime('%H:%M:%S')} os.{name}={_t.time() - t0:.2f}s node={_PROBE['node']}\n")
                return f
            setattr(os, _name, _wrap(getattr(os, _name), _name))
        threading.Thread(target=_fsync_probe, args=(os.path.join(ed, "fsync-probe.log"),), daemon=True, name="fsync-probe").start()


def pytest_sessionfinish(session, exitstatus):
    _PROBE["stop"] = True


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    _PROBE["node"] = item.nodeid




# --- 브라우저 추적(trace): 실패한 화면 시험의 원인을 노트북·CI에서 다시 볼 수 있게 한다 ---
# CONT_TRACE_DIR가 있을 때만 켠다(폴더는 미리 있어야 한다). 시험이 만든 모든 Playwright 컨텍스트(br/gw 등)에 추적을 걸고, 시험이 실패하면 trace zip을 증거 폴더에 남기고 통과하면 지운다.
@pytest.fixture(autouse=True)
def _trace_browser_contexts(request):
    ev = os.environ.get("CONT_TRACE_DIR")                                                           # 증거 폴더 계측(CONT_EVIDENCE_DIR)과 따로 둔다: 그 변수는 일부 시험의 실행 조건이다
    if not ev or request.node.get_closest_marker("browser") is None:
        yield
        return
    try:
        from playwright.sync_api import Browser
    except ImportError:
        yield
        return
    import tempfile
    tmpdir = tempfile.mkdtemp(prefix="cont-trace-")
    saved, live = [], []
    orig = Browser.new_context

    def new_context(self, *a, **kw):
        ctx = orig(self, *a, **kw)
        try:
            ctx.tracing.start(screenshots=True, snapshots=True, sources=False)
        except Exception:
            return ctx
        live.append(ctx)
        oclose = ctx.close

        def close(*ca, **ckw):
            if ctx in live:
                live.remove(ctx)
                path = os.path.join(tmpdir, f"ctx{len(saved)}.zip")
                try:
                    ctx.tracing.stop(path=path)
                    saved.append(path)
                except Exception:
                    pass
            return oclose(*ca, **ckw)
        ctx.close = close
        return ctx

    Browser.new_context = new_context
    try:
        yield
    finally:
        Browser.new_context = orig
        for c in list(live):                                                                        # 시험이 닫지 않은 컨텍스트도 추적을 닫는다
            try:
                path = os.path.join(tmpdir, f"ctx{len(saved)}.zip")
                c.tracing.stop(path=path)
                saved.append(path)
            except Exception:
                pass
        rep = getattr(request.node, "rep_call", None)
        if rep is not None and rep.failed:
            import shutil
            base = re.sub(r"[^A-Za-z0-9_]+", "_", request.node.nodeid)[-80:]
            for i, pth in enumerate(saved):
                try:
                    shutil.copyfile(pth, os.path.join(ev, f"trace-{base}-{i}.zip"))
                except OSError:
                    pass
        import shutil as _sh
        _sh.rmtree(tmpdir, ignore_errors=True)

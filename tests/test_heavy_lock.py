"""무거운 작업 잠금: 실제 프로세스를 동시에 시작해 원자성·해제·낡은 잠금 처리를 확인한다(이 시험은 Windows에서도 돈다)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools/acceptance/heavy_lock.py"
spec = importlib.util.spec_from_file_location("heavy_lock", TOOL)
hl = importlib.util.module_from_spec(spec)
sys.modules["heavy_lock"] = hl
spec.loader.exec_module(hl)

WORKER = r'''
import sys, time, os
go, lock, name, log = sys.argv[1:5]
while not os.path.exists(go):
    time.sleep(0.001)
sys.path.insert(0, os.path.dirname(sys.argv[5]))
import heavy_lock
raise SystemExit(heavy_lock.main(["run", "--lock", lock, "--owner", name, "--wait", "60", "--",
                                  sys.executable, sys.argv[6], log, name]))
'''
CHILD = r'''
import sys, time
log, name = sys.argv[1:3]
with open(log, "a", encoding="utf-8") as f:
    f.write(f"enter {name} {time.time()}\n")
time.sleep(0.15)
with open(log, "a", encoding="utf-8") as f:
    f.write(f"exit {name} {time.time()}\n")
'''


def _start_many(tmp_path, n, lock):
    (tmp_path / "worker.py").write_text(WORKER, encoding="utf-8")
    (tmp_path / "child.py").write_text(CHILD, encoding="utf-8")
    go, log = tmp_path / "go", tmp_path / "log.txt"
    procs = [subprocess.Popen([sys.executable, str(tmp_path / "worker.py"), str(go), str(lock), f"W{i}", str(log), str(TOOL), str(tmp_path / "child.py")],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(n)]
    time.sleep(1.0)                                    # 모두 대기 상태에 들어가게 한 뒤
    go.write_text("go")                                 # 한꺼번에 시작시킨다
    outs = [p.communicate(timeout=120) for p in procs]
    return procs, outs, log


def _assert_serialized(log: Path, n: int):
    lines = [l.split() for l in log.read_text(encoding="utf-8").splitlines()]
    kinds = [l[0] for l in lines]
    assert kinds == ["enter", "exit"] * n, kinds                    # 들어가기·나오기가 번갈아 나온다 = 겹침 없음
    assert [l[1] for l in lines[0::2]] == [l[1] for l in lines[1::2]]
    assert len({l[1] for l in lines}) == n                         # 모두 한 번씩 실행했다


def test_eight_processes_started_together_never_overlap(tmp_path):
    lock = tmp_path / "heavy.lock"
    procs, outs, log = _start_many(tmp_path, 8, lock)
    assert [p.returncode for p in procs] == [0] * 8, outs
    _assert_serialized(log, 8)
    assert not lock.exists()                                       # 마지막에 해제됨


def test_failed_child_still_releases(tmp_path):
    lock = tmp_path / "heavy.lock"
    rc = hl.main(["run", "--lock", str(lock), "--owner", "X", "--wait", "5", "--", sys.executable, "-c", "raise SystemExit(7)"])
    assert rc == 7 and not lock.exists()


def test_exception_inside_with_releases(tmp_path):
    lock = tmp_path / "heavy.lock"
    with pytest.raises(RuntimeError):
        with hl.held(lock, "X"):
            assert lock.exists()
            raise RuntimeError("작업 중 오류")
    assert not lock.exists()


def test_second_acquire_waits_then_times_out_and_reports_holder(tmp_path):
    lock = tmp_path / "heavy.lock"
    a = hl.acquire(lock, "PC04", "프레임 측정")
    t0 = time.monotonic()
    with pytest.raises(hl.LockTimeout) as e:
        hl.acquire(lock, "PC05", "FEM", wait_s=0.5, poll_s=0.05)
    assert time.monotonic() - t0 >= 0.45
    h = e.value.holder
    assert h["owner"] == "PC04" and h["purpose"] == "프레임 측정" and h["pid"] > 0 and h["token"] == a["token"] and h["acquired_at"]
    assert hl.release(lock, a["token"]) is True


def test_release_with_wrong_token_keeps_the_lock(tmp_path):
    lock = tmp_path / "heavy.lock"
    a = hl.acquire(lock, "A")
    assert hl.release(lock, "wrong") is False and lock.exists()
    assert hl.release(lock, a["token"]) is True and not lock.exists()


def _dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def test_stale_lock_of_dead_process_is_taken_over_by_concurrent_contenders_one_at_a_time(tmp_path):
    lock = tmp_path / "heavy.lock"
    rec = {"owner": "죽은 작업", "purpose": "", "pid": _dead_pid(), "host": hl.socket.gethostname(), "token": "dead", "acquired_at": "x", "acquired_epoch": time.time(), "max_hold_s": 3600}
    lock.write_text(json.dumps(rec), encoding="utf-8")
    assert hl.is_stale(rec)
    procs, outs, log = _start_many(tmp_path, 6, lock)
    assert [p.returncode for p in procs] == [0] * 6, outs
    _assert_serialized(log, 6)
    assert not lock.exists() and not Path(str(lock) + ".steal").exists()


def test_lock_of_live_process_is_not_stolen(tmp_path):
    live = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        lock = tmp_path / "heavy.lock"
        rec = {"owner": "살아있음", "purpose": "", "pid": live.pid, "host": hl.socket.gethostname(), "token": "live", "acquired_at": "x", "acquired_epoch": time.time(), "max_hold_s": 3600}
        lock.write_text(json.dumps(rec), encoding="utf-8")
        assert not hl.is_stale(rec)
        with pytest.raises(hl.LockTimeout):
            hl.acquire(lock, "다른 작업", wait_s=0.5, poll_s=0.05)
        assert json.loads(lock.read_text(encoding="utf-8"))["token"] == "live"
    finally:
        live.kill()
        live.wait()


def test_overdue_live_holder_is_not_stale_and_is_never_taken_over(tmp_path):
    """시간 초과는 경고(overdue)일 뿐, 소유 프로세스가 살아 있으면 낡은 잠금이 아니다."""
    rec = {"pid": hl.os.getpid(), "host": hl.socket.gethostname(), "acquired_epoch": time.time() - 100, "max_hold_s": 10}
    assert hl.is_overdue(rec) and not hl.is_stale(rec)
    assert not hl.is_stale({**rec, "host": "다른-호스트"})            # 다른 호스트는 확인할 수 없으므로 치우지 않는다


def test_manager_dead_but_compute_child_alive_is_not_stale(tmp_path):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        rec = {"pid": _dead_pid(), "child_pid": child.pid, "host": hl.socket.gethostname(), "acquired_epoch": time.time(), "max_hold_s": 3600}
        assert not hl.is_stale(rec)
        child.kill(); child.wait()
        assert hl.is_stale(rec)
    finally:
        if child.poll() is None:
            child.kill()


def test_second_job_waits_past_max_hold_while_first_compute_still_runs(tmp_path):
    """실제 계산이 최대 보유 시간(1초)을 넘겨도 두 번째 작업은 첫 계산이 끝난 뒤에야 시작한다."""
    lock = tmp_path / "heavy.lock"
    log = tmp_path / "log.txt"
    script = tmp_path / "job.py"
    script.write_text(
        "import sys,time\nn=sys.argv[1]\nopen(sys.argv[2],'a').write(f'start {n} {time.time()}\\n')\n"
        "time.sleep(float(sys.argv[3]))\nopen(sys.argv[2],'a').write(f'end {n} {time.time()}\\n')\n", encoding="utf-8")
    def run(n, dur, wait):
        return subprocess.Popen([sys.executable, str(TOOL), "run", "--lock", str(lock), "--owner", n, "--wait", str(wait), "--max-hold", "1", "--", sys.executable, str(script), n, str(log), str(dur)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    a = run("A", 4, 5)
    time.sleep(1.0)
    b = run("B", 0.2, 30)
    a.wait(timeout=60); b.wait(timeout=60)
    assert a.returncode == 0 and b.returncode == 0
    ev = [l.split() for l in log.read_text().splitlines()]
    assert [e[0] + e[1] for e in ev] == ["startA", "endA", "startB", "endB"], ev
    assert float(ev[2][2]) >= float(ev[1][2])


def test_child_pid_is_recorded_in_lock_while_running(tmp_path):
    lock = tmp_path / "heavy.lock"
    p = subprocess.Popen([sys.executable, str(TOOL), "run", "--lock", str(lock), "--owner", "X", "--", sys.executable, "-c", "import time; time.sleep(3)"],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(50):
            h = hl.read_holder(lock)
            if h and h.get("child_pid"):
                break
            time.sleep(0.1)
        # Windows의 venv 실행기는 실제 인터프리터를 자식으로 띄워 Popen.pid와 기록된 pid가 다를 수 있다
        assert h and h["child_pid"] > 0 and h["child_pid"] != h["pid"] and hl.pid_alive(h["pid"]) and hl.pid_alive(h["child_pid"])
    finally:
        p.wait(timeout=30)

def test_status_cli_reports_holder(tmp_path, capsys):
    lock = tmp_path / "heavy.lock"
    a = hl.acquire(lock, "PC05", "FEM")
    assert hl.main(["status", "--lock", str(lock)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["held"] is True and out["stale"] is False and out["holder"]["owner"] == "PC05"
    hl.release(lock, a["token"])

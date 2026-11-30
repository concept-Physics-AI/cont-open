"""노트북의 무거운 작업(GPU 측정·FEM·LLM) 순서를 정하는 원자적 잠금.

- 잠금 획득은 os.open(O_CREAT|O_EXCL) 한 번이다. 둘이 동시에 시작해도 하나만 얻고 다른 쪽은 기다린다.
- 잠금 파일에 소유자(작업 이름)·PID·호스트·획득 시각·토큰·목적을 JSON으로 남긴다.
- 해제는 소유 토큰이 같을 때만 한다(남의 잠금을 지우지 않는다). with 문·run 명령은 오류가 나도 finally에서 해제한다.
- 남은 잠금(소유 프로세스가 죽었거나 최대 보유 시간을 넘김)은 '가져가기 뮤텍스'를 잡은 한쪽만, 다시 읽어 같은 낡은 잠금임을 확인한 뒤 치운다.
  같은 호스트면 PID 생존을 확인하고, 다른 호스트면 보유 시간 제한만 본다.
경로는 --lock 또는 환경 변수 CONT_HEAVY_LOCK 로 받는다(저장소에 PC 경로를 두지 않는다).

사용:
  python heavy_lock.py run --lock <파일> --owner PC04 --purpose "프레임 측정" -- <명령 ...>   # 얻고 → 명령 실행 → 항상 해제
  python heavy_lock.py status --lock <파일>
  python heavy_lock.py release --lock <파일> --token <토큰>
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Iterator

STEAL_TTL_S = 30.0          # 가져가기 뮤텍스가 이 시간보다 오래 남아 있으면 그것도 낡은 것으로 본다


class LockTimeout(TimeoutError):
    def __init__(self, path: str, holder: dict[str, Any] | None):
        super().__init__(f"잠금을 얻지 못했습니다({path}). 현재 소유: {holder}")
        self.holder = holder


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(0x1000, False, pid)            # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = wintypes.DWORD()
            ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
            return bool(ok) and code.value == 259          # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def read_holder(path: str | Path) -> dict[str, Any] | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None


def is_stale(rec: dict[str, Any] | None, now: float | None = None) -> bool:
    if rec is None:
        return False                                        # 읽지 못한 잠금(막 만들어지는 중일 수 있음)은 낡았다고 보지 않는다
    now = time.time() if now is None else now
    if now - float(rec.get("acquired_epoch", 0)) > float(rec.get("max_hold_s", 3600)):
        return True
    if rec.get("host") == socket.gethostname():
        return not pid_alive(int(rec.get("pid", 0)))
    return False


def _try_create(path: str, rec: dict[str, Any]) -> bool:
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False))
        f.flush()
        os.fsync(f.fileno())
    return True


def _steal_stale(path: str, seen: dict[str, Any]) -> None:
    """낡은 잠금 하나를 치운다. 가져가기 뮤텍스를 잡은 쪽만 하고, 지울 때 처음 본 것과 같은 토큰인지 다시 확인한다."""
    mutex = path + ".steal"
    try:
        fd = os.open(mutex, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
    except FileExistsError:
        with contextlib.suppress(OSError):
            if time.time() - os.path.getmtime(mutex) > STEAL_TTL_S:
                os.unlink(mutex)                            # 가져가던 쪽이 죽은 경우
        return
    try:
        cur = read_holder(path)
        if cur is not None and cur.get("token") == seen.get("token") and is_stale(cur):
            with contextlib.suppress(FileNotFoundError):
                os.unlink(path)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(mutex)


def acquire(path: str | Path, owner: str, purpose: str = "", wait_s: float = 0.0, poll_s: float = 0.2, max_hold_s: float = 3600.0) -> dict[str, Any]:
    """잠금을 얻고 소유 기록을 돌려준다. wait_s 안에 못 얻으면 LockTimeout."""
    path = str(path)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    rec = {"owner": owner, "purpose": purpose, "pid": os.getpid(), "host": socket.gethostname(), "token": uuid.uuid4().hex,
           "acquired_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "acquired_epoch": time.time(), "max_hold_s": max_hold_s}
    deadline = time.monotonic() + wait_s
    while True:
        rec["acquired_epoch"] = time.time()
        if _try_create(path, rec):
            return rec
        holder = read_holder(path)
        if holder is not None and is_stale(holder):
            _steal_stale(path, holder)
            continue
        if time.monotonic() >= deadline:
            raise LockTimeout(path, holder)
        time.sleep(poll_s)


def release(path: str | Path, token: str) -> bool:
    """소유 토큰이 같을 때만 지운다. 지웠으면 True."""
    cur = read_holder(path)
    if cur is None or cur.get("token") != token:
        return False
    with contextlib.suppress(FileNotFoundError):
        os.unlink(str(path))
    return True


@contextlib.contextmanager
def held(path: str | Path, owner: str, purpose: str = "", wait_s: float = 0.0, **kw: Any) -> Iterator[dict[str, Any]]:
    rec = acquire(path, owner, purpose, wait_s, **kw)
    try:
        yield rec
    finally:
        release(path, rec["token"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "status", "release"):
        sp = sub.add_parser(name)
        sp.add_argument("--lock", default=os.environ.get("CONT_HEAVY_LOCK"), help="잠금 파일 경로(또는 환경 변수 CONT_HEAVY_LOCK)")
        if name == "run":
            sp.add_argument("--owner", required=True)
            sp.add_argument("--purpose", default="")
            sp.add_argument("--wait", type=float, default=1200.0, help="기다릴 최대 초")
            sp.add_argument("--max-hold", type=float, default=3600.0)
            sp.add_argument("cmd_args", nargs=argparse.REMAINDER)
        if name == "release":
            sp.add_argument("--token", required=True)
    a = ap.parse_args(argv)
    if not a.lock:
        print("--lock 또는 CONT_HEAVY_LOCK 가 필요합니다", file=sys.stderr)
        return 2
    if a.cmd == "status":
        h = read_holder(a.lock)
        print(json.dumps({"held": h is not None, "stale": is_stale(h), "holder": h}, ensure_ascii=False))
        return 0
    if a.cmd == "release":
        return 0 if release(a.lock, a.token) else 1
    cmd = [c for c in a.cmd_args if c != "--"] if a.cmd_args[:1] == ["--"] else a.cmd_args
    if not cmd:
        print("실행할 명령이 없습니다", file=sys.stderr)
        return 2
    t0 = time.monotonic()
    try:
        with held(a.lock, a.owner, a.purpose, a.wait, max_hold_s=a.max_hold) as rec:
            waited = round(time.monotonic() - t0, 1)
            print(json.dumps({"lock": "acquired", "owner": a.owner, "waited_s": waited, "token": rec["token"]}, ensure_ascii=False), flush=True)
            return subprocess.call(cmd)
    except LockTimeout as e:
        print(str(e), file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())

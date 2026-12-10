"""Gmsh 초기화 뒤에도 SIGPIPE가 무시로 유지된다(닫힌 연결에 쓰다가 프로세스가 종료코드 141로 죽던 CI 실패의 원인 대응). Linux에서만 확인한다."""
from __future__ import annotations

import pathlib
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="/proc 기반 확인은 Linux에서만 한다")

SRC = str(pathlib.Path(__file__).resolve().parents[1] / "src")
CODE = r"""
import sys; sys.path.insert(0, %r)
import ctypes, signal, threading
from cont.view.phys3d import cadgmsh
libc = ctypes.CDLL(None)
libc.signal(int(signal.SIGPIPE), ctypes.c_void_p(0))                    # SIG_DFL로 되돌린 상태를 만든다(Gmsh가 하던 일)
def ign():
    for l in open('/proc/self/status'):
        if l.startswith('SigIgn:'):
            return bool(int(l.split()[1], 16) & (1 << (int(signal.SIGPIPE) - 1)))
assert not ign()
t = threading.Thread(target=cadgmsh._ignore_sigpipe); t.start(); t.join()   # 서버 스레드에서 불러도 된다
assert ign()
print("ok")
"""


def test_ignore_sigpipe_works_from_a_thread():
    r = subprocess.run([sys.executable, "-I", "-c", CODE.replace("%r", repr(SRC))], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr[-500:]

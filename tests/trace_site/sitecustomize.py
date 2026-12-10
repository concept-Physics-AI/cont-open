"""시험 전용: 계산기 작업자(gen_calc)가 stdin에서 실제로 읽은 JSON을 별도 증거 파일에 남긴다.
CONT_TRACE_WORKER_FILE이 있을 때만 동작한다. stdout(결과 JSON)은 건드리지 않고 작업자 입력 값도 바꾸지 않는다."""
import hashlib
import json
import os
import sys
import time

_p = os.environ.get("CONT_TRACE_WORKER_FILE")
if _p:
    _orig = sys.stdin

    class _Spy:
        def __getattr__(self, k):
            return getattr(_orig, k)

        def read(self, *a):
            t = _orig.read(*a)
            try:
                job = json.loads(t)
                rec = {"pid": os.getpid(), "at": time.time(), "read_sha256": hashlib.sha256(t.encode()).hexdigest(), "load_n": job.get("load_n"), "material": job.get("material")}
            except Exception as e:                                         # noqa: BLE001
                rec = {"pid": os.getpid(), "at": time.time(), "error": type(e).__name__}
            with open(_p, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
            return t
    sys.stdin = _Spy()

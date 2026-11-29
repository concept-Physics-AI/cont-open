"""CAD 작업 저장소: 작업 ID·진행 단계·취소·실패를 가진 백그라운드 작업. 뷰어 서버와 원격 작업자가 같이 쓴다."""
from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Callable

from cont.view.phys3d import cad
from cont.view.phys3d.cadjob import Canceled

MAX_KEEP = 64


class Job:
    def __init__(self, spec: dict[str, Any], seq: int | None = None) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.spec, self.seq = spec, seq
        self.status, self.stage, self.progress = "queued", "대기", 0.0
        self.result: dict[str, Any] | None = None
        self.error: str | None = None
        self.created = time.time()
        self.started = self.finished = None
        self.cancel = threading.Event()

    def view(self, with_result: bool = True) -> dict[str, Any]:
        d = {"id": self.id, "seq": self.seq, "status": self.status, "stage": self.stage, "progress": self.progress, "error": self.error,
             "elapsed_ms": int(((self.finished or time.time()) - (self.started or self.created)) * 1000)}
        if with_result and self.status == "done":
            d["result"] = self.result
        return d


class JobStore:
    def __init__(self, runner: Callable[..., dict[str, Any]], max_parallel: int = 2) -> None:
        self.runner, self._jobs, self._lock = runner, {}, threading.Lock()
        self._sem = threading.Semaphore(max_parallel)

    def submit(self, spec: dict[str, Any], seq: int | None = None) -> Job:
        j = Job(spec, seq)
        with self._lock:
            self._jobs[j.id] = j
            for k in [k for k in self._jobs if len(self._jobs) > MAX_KEEP and self._jobs[k].status in ("done", "failed", "canceled")][: max(0, len(self._jobs) - MAX_KEEP)]:
                self._jobs.pop(k, None)
        threading.Thread(target=self._run, args=(j,), daemon=True).start()
        return j

    def _run(self, j: Job) -> None:
        with self._sem:
            if j.cancel.is_set():
                j.status, j.stage, j.finished = "canceled", "취소됨", time.time()
                return
            j.status, j.started = "running", time.time()

            def prog(stage: str, frac: float) -> None:
                j.stage, j.progress = stage, frac
            try:
                res = self.runner(j.spec, prog, j.cancel.is_set)
                if j.cancel.is_set():
                    raise Canceled()
                j.result, j.status = res, "done"
            except Canceled:
                j.status, j.stage = "canceled", "취소됨"
            except cad.CadError as e:
                j.status, j.error, j.stage = "failed", str(e), "실패"
            except Exception as e:                                   # 예기치 못한 오류도 작업 실패로 알린다(조용히 삼키지 않는다)
                j.status, j.error, j.stage = "failed", f"{type(e).__name__}: {e}", "실패"
            j.finished = time.time()

    def get(self, jid: str) -> Job | None:
        return self._jobs.get(jid)

    def cancel(self, jid: str) -> Job | None:
        j = self._jobs.get(jid)
        if j and j.status in ("queued", "running"):
            j.cancel.set()
        return j

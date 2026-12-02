"""서버가 실제로 계산기(보 해석해·열 해석·FEM)에 들어간 기록. 복원이 계산을 부르지 않는지, 재계산 버튼이 실제 계산을 실행하는지 확인하는 근거다.

기록은 메모리(LOG)와 데이터 폴더의 runs/compute.jsonl(서버를 재시작해도 남음)에 같은 내용으로 쓴다. 각 기록에는 서버 시작 식별자(boot)와
화면이 헤더(X-Exec-Id)로 보낸 실행 ID가 붙는다(복원 실행 ID로 그 구간의 계산만 골라 센다). 결과 조회·역직렬화·화면 재구성은 기록하지 않는다.
"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Any

LOG: list[dict[str, Any]] = []
BOOT = f"{int(time.time())}-{os.getpid()}"
_LOCK = threading.Lock()
_TL = threading.local()


def set_exec(exec_id: str | None, request_id: str | None = None) -> None:
    """요청을 처리하는 동안 이 스레드의 실행 ID를 정한다(헤더가 없으면 None)."""
    clean = lambda s: (str(s)[:64] if s and str(s).replace("-", "").replace("_", "").isalnum() else None)
    _TL.exec = (clean(exec_id), clean(request_id))


def current_request_id() -> str | None:
    """이 스레드가 처리 중인 요청의 ID(헤더 X-Request-Id). 없으면 None. 대화 호출 기록을 같은 요청으로 묶을 때 쓴다."""
    return getattr(_TL, "exec", (None, None))[1]


def record(kind: str, entry: str) -> dict[str, Any]:
    ex, rq = getattr(_TL, "exec", (None, None))
    with _LOCK:
        e = {"n": len(LOG) + 1, "boot": BOOT, "kind": kind, "entry": entry, "at": time.time(), "exec_id": ex, "request_id": rq}
        LOG.append(e)
        _persist(e)
    return e


def _persist(e: dict[str, Any]) -> None:
    try:
        from cont.view.phys3d import session
        d = session.data_dir().parent / "runs"
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "compute.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    except OSError:
        pass                                    # 기록 파일을 못 써도 메모리 기록은 남는다


def view(since: int = 0, exec_id: str | None = None) -> dict[str, Any]:
    with _LOCK:
        rows = [e for e in LOG if e["n"] > since and (exec_id is None or e["exec_id"] == exec_id)]
        return {"boot": BOOT, "total": len(LOG), "count": len(rows), "entries": rows}

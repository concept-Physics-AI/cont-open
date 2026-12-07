"""공급자 호출 기록. 어느 공급자가 어떤 모델로 응답했는지(요청 ID·성공/실패·지연·토큰 수)만 남기고, 질문·답변 본문과 비밀값은 남기지 않는다.

기록은 한 줄에 한 건(JSONL). 테스트용 응답(echo)은 test_mode=true로 구분해 실제 공급자 기록과 섞이지 않게 한다.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from .base import LLMResponse, Message

_LOCK = threading.Lock()


def _request_id(raw: Any) -> str | None:
    if isinstance(raw, dict):
        return raw.get("id")
    for k in ("id", "response_id", "_request_id"):
        v = getattr(raw, k, None)
        if isinstance(v, str):
            return v
    return None


class LoggedProvider:
    def __init__(self, inner: Any, path: str | Path):
        self.inner, self.path = inner, Path(path)
        self.name, self.model = getattr(inner, "name", "?"), getattr(inner, "model", "?")
        for a in ("base_url",):
            if hasattr(inner, a):
                setattr(self, a, getattr(inner, a))

    def __getattr__(self, k: str) -> Any:
        return getattr(self.inner, k)

    def _write(self, rec: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def complete(self, messages: list[Message], **opts: Any) -> LLMResponse:
        t0 = time.time()
        rec: dict[str, Any] = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "provider": self.name, "model": opts.get("model", self.model), "test_mode": getattr(self.inner, "model", "") == "echo"}
        try:
            r = self.inner.complete(messages, **opts)
        except Exception as e:                      # 본문·키는 기록하지 않는다. 예외 종류와 HTTP 상태만.
            rec.update(ok=False, error=type(e).__name__, http_status=getattr(e, "code", None) or getattr(e, "status_code", None), ms=int((time.time() - t0) * 1000))
            self._write(rec)
            raise
        u = r.usage if isinstance(r.usage, dict) else {}
        rec.update(ok=True, request_id=_request_id(r.raw), model=r.model, ms=int((time.time() - t0) * 1000),
                   input_tokens=u.get("prompt_tokens", u.get("input_tokens")), output_tokens=u.get("completion_tokens", u.get("output_tokens")))
        self._write(rec)
        return r


def read_calls(path: str | Path, limit: int = 50) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out

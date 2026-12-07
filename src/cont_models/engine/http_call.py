"""엔진 서비스용 HTTP 호출 한 가지. 상태 코드와 원본 바이트를 돌려주고, 연결 실패는 EngineUnreachable로 알린다."""
from __future__ import annotations

import urllib.error
import urllib.request


class EngineUnreachable(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def http_call(method: str, url: str, data: bytes | None, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        raise EngineUnreachable(str(getattr(e, "reason", e))[:200])

"""원격 CAD 작업자 JSON 호출. 연결 실패와 서버 거절을 구분해 예외로 돌려주고, 메시지 구성은 호출한 쪽(cadjob)이 한다."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any


class RemoteRejected(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class RemoteUnreachable(Exception):
    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


def call(url: str, method: str, body: dict | None, headers: dict[str, str], timeout: float) -> dict[str, Any]:
    r = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as f:
            return json.loads(f.read())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", str(e))
        except Exception:
            msg = str(e)
        raise RemoteRejected(e.code, msg)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise RemoteUnreachable(type(e).__name__)

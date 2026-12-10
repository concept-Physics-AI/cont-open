"""원격 이미지 생성 서비스(`cont_models.generation.service`)를 부르는 생성기.

공개 서버의 작업 공간이 쓴다. 서비스에 연결하지 못하거나 서비스가 테스트용 응답을 주면 오류로 끝낸다(다른 그림으로 대신하지 않는다).
주소는 설정 값(url) 또는 환경 변수(url_env)에서 읽는다(코드에 박지 않는다).
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from typing import Any, Callable

from .base import GenerationCancelled, GenerationError, ImageRequest, ImageResult, ensure_supported
from .service import _http


class Remote:
    real = True
    capabilities = frozenset({"create"})
    supports_cancel = True

    def __init__(self, name: str, model: str = "remote", url: str = "", url_env: str = "CONT_GEN_REMOTE_URL", timeout: float = 900.0, poll_s: float = 1.0, **_: Any):
        self.name, self.model, self.timeout, self.poll_s = name, model, float(timeout), float(poll_s)
        self.url = (url or os.environ.get(url_env, "") or "http://127.0.0.1:18090").rstrip("/")

    def probe(self, timeout: float = 2.0) -> dict[str, Any]:
        """생성 요청 없이 서비스 상태만 읽는다."""
        try:
            st, _, data = _http(self.url + "/health", timeout=timeout)
            h = json.loads(data) if st == 200 else {}
            if not h.get("ok"):
                return {"state": "unreachable"}
            return {"state": "ready" if h.get("real") else "test_mode", "service_state": h.get("state"), "queue": h.get("queue"), "gate": h.get("gate"),
                    "last_ok": h.get("last_ok"), "last_failed": h.get("last_failed"), "weights": h.get("weights")}
        except (OSError, ValueError):
            return {"state": "unreachable"}

    def generate(self, request: ImageRequest, should_cancel: Callable[[], bool] | None = None) -> ImageResult:
        ensure_supported(self, request)
        body = {"prompt": request.prompt, "width": request.width, "height": request.height, "seed": request.seed, "steps": request.steps,
                "negative_prompt": request.negative_prompt, "request_id": "g-" + uuid.uuid4().hex[:16]}
        try:
            st, _, data = _http(self.url + "/generate", "POST", json.dumps(body).encode(), {"Content-Type": "application/json"}, timeout=20)
        except OSError as e:
            raise GenerationError("이미지 생성 서비스에 연결하지 못했습니다(이 요청은 접수되지 않았고, 다른 그림으로 대신하지 않았습니다)") from e
        r = json.loads(data or b"{}")
        if st not in (200, 202) or "job" not in r:
            raise GenerationError(f"이미지 생성 서비스가 요청을 받지 않았습니다: {r.get('error', st)}")
        jid, end, asked = r["job"], time.time() + self.timeout, False
        while True:
            if should_cancel is not None and should_cancel() and not asked:
                asked = True
                try:
                    _http(f"{self.url}/job/{jid}/cancel", "POST", b"{}", {"Content-Type": "application/json"}, timeout=10)
                except OSError:
                    pass
            try:
                st, _, data = _http(f"{self.url}/job/{jid}", timeout=15)
            except OSError as e:
                if time.time() > end:
                    raise GenerationError("이미지 생성 서비스 응답이 끊겼습니다") from e
                time.sleep(self.poll_s); continue
            j = json.loads(data or b"{}")
            s = j.get("status")
            if s == "cancelled":
                raise GenerationCancelled("cancelled")
            if s == "failed":
                raise GenerationError(f"{j.get('code', 'failed')}: {j.get('error', '')}")
            if s == "done":
                break
            if time.time() > end:
                raise GenerationError("이미지 생성 시간이 제한을 넘었습니다")
            time.sleep(self.poll_s)
        st, _, png = _http(f"{self.url}/job/{jid}/png", timeout=60)
        if st != 200 or not png.startswith(b"\x89PNG"):
            raise GenerationError("생성된 이미지를 가져오지 못했습니다")
        if hashlib.sha256(png).hexdigest() != j.get("sha256"):
            raise GenerationError("받은 이미지의 해시가 서비스 기록과 다릅니다")
        if not j.get("real"):
            raise GenerationError("이미지 생성 서비스가 실제 모델이 아닌 응답을 주어 사용하지 않았습니다")
        return ImageResult(png=png, width=int(j["width"]), height=int(j["height"]), model=self.name, weights=str(j.get("weights", self.model)), seed=int(j.get("seed", request.seed)),
                           real=True, params={**(j.get("params") or {}), "service_timings": j.get("timings", {}), "via": "remote"})

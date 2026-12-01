"""이미지 이해(관측) 공급자 계약. 관측 등록부(register.py)가 쓰는 공통 인터페이스와 테스트용 응답 공급자.

- 공급자 SDK는 이 패키지(cont_models) 안의 어댑터에서만 부른다. 이 파일은 SDK를 가져오지 않는다.
- 실제 VLM을 부르는 어댑터(DescribeObservationAdapter)는 기본 꺼짐이다. 환경 변수 이름(CONT_VLM_OBSERVE_ENABLED)만 쓰며,
  모형 ID는 공급자 응답이 알려 주는 값만 옮기고 버전·digest는 알 수 없으면 비워 둔다(추정하지 않는다).
- ScriptedObservationProvider는 결과를 지정할 수 있는 테스트용 응답 공급자다. 실제 모델 검증이 아니다.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Protocol

from .base import ImageInput, VisionProvider

ENABLE_ENV = "CONT_VLM_OBSERVE_ENABLED"
CAPABILITY = "image_observation"

# 공급자가 선언할 수 있는 상태(등록부는 이 밖의 값을 INVALID_RESPONSE로 본다)
PROVIDER_STATUSES = ("SUCCESS", "UNAVAILABLE", "UNSUPPORTED", "FAILED", "INVALID_RESPONSE")


class ProviderUnavailable(Exception):
    """공급자·환경을 쓸 수 없음(미설치·연결 불가·기본 꺼짐 등)."""


class ProviderUnsupported(Exception):
    """요청한 능력을 공급자가 지원하지 않음."""


@dataclass
class ObservationRequest:
    image: ImageInput
    source_id: str
    source_sha256: str
    revision: int
    analysis_scope: str
    capability: str = CAPABILITY


@dataclass
class ObservationResponse:
    """공급자가 돌려주는 관측 응답. observations의 각 항목은 dict 후보이며 등록부가 전체를 먼저 검증한다."""
    status: str = "SUCCESS"
    observations: Any = None            # SUCCESS일 때 list(비어 있을 수 있음). 그 밖의 형식은 잘못된 응답
    reason: str | None = None
    model_id: str | None = None         # 응답이 알려 준 값만. 모르면 None
    model_version: str | None = None
    source_id: str | None = None        # 공급자가 되돌려 주는 원본 ID·체크섬(있으면 대조한다)
    source_sha256: str | None = None
    raw: Any = None


class ObservationProvider(Protocol):
    name: str
    model: str
    version: str | None

    def observe(self, request: ObservationRequest) -> ObservationResponse: ...


@dataclass
class ScriptedObservationProvider:
    """테스트용 응답 공급자. script는 응답 객체, 예외 객체(raise됨), 또는 호출 가능 객체(request→응답)이며 호출마다 차례로 쓴다."""
    script: list[Any] = field(default_factory=list)
    name: str = "scripted-test-mode"
    model: str = "scripted-model"
    version: str | None = None
    capabilities: tuple[str, ...] = (CAPABILITY,)
    calls: list[ObservationRequest] = field(default_factory=list)

    def observe(self, request: ObservationRequest) -> ObservationResponse:
        self.calls.append(request)
        if not self.script:
            raise ProviderUnavailable("지정된 테스트용 응답이 없음")
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if callable(item):
            item = item(request)
        if isinstance(item, BaseException):
            raise item
        return item


_PROMPT = (
    "이미지에서 보이는 대상을 JSON으로만 답하라. 형식: {\"observations\":[{\"kind\":str,\"label\":str,"
    "\"region\":{\"x\":0-1,\"y\":0-1,\"w\":0-1,\"h\":0-1}|null,\"measurement\":{\"value\":number,\"unit\":str}|null,"
    "\"scale_state\":\"absolute_reference\"|\"relative_only\"|\"unknown\",\"scale_reference\":str|null,\"confidence\":0-1|null}]}. "
    "보이지 않으면 observations를 빈 목록으로 하고, 이미지에 절대 척도가 없으면 scale_state를 unknown 또는 relative_only로 하라."
)


class DescribeObservationAdapter:
    """VisionProvider.describe()를 감싸 관측 후보(JSON)로 바꾸는 어댑터. 기본 꺼짐(환경 변수 CONT_VLM_OBSERVE_ENABLED=1일 때만 호출)."""
    capabilities = (CAPABILITY,)

    def __init__(self, vision: VisionProvider, prompt: str = _PROMPT):
        self._vision = vision
        self._prompt = prompt
        self.name = getattr(vision, "name", "vision")
        self.model = getattr(vision, "model", "") or ""
        v = getattr(vision, "version", None)
        self.version = v if isinstance(v, str) and v else None

    def observe(self, request: ObservationRequest) -> ObservationResponse:
        if os.environ.get(ENABLE_ENV) != "1":
            raise ProviderUnavailable(f"기본 꺼짐: 환경 변수 {ENABLE_ENV}=1일 때만 실제 호출")
        resp = self._vision.describe([request.image], self._prompt)
        model_id = getattr(resp, "model", None) or None
        try:
            data = json.loads(resp.text)
        except (ValueError, TypeError):
            return ObservationResponse(status="INVALID_RESPONSE", reason="json_parse_failed", model_id=model_id, raw=resp.text)
        obs = data.get("observations") if isinstance(data, dict) else None
        out = []
        if isinstance(obs, list):
            for o in obs:
                if isinstance(o, dict):
                    o = dict(o)
                    reg = o.pop("region", None)
                    out.append({**o, "location": {"region": reg}} if reg is not None else o)
                else:
                    out.append(o)
            obs = out
        return ObservationResponse(status="SUCCESS", observations=obs, model_id=model_id, raw=resp.text)

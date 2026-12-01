"""시각 언어 모형(이미지를 읽는 모형) 연결 자리. 인터페이스(base.py)와 이미지 이해 관측 등록(observe.py·register.py, U1). 실제 공급자 호출은 구현하지 않는다(어댑터는 기본 꺼짐).

실제 공급자(예: 개발 PC의 qwen3-vl)는 실행 등록부(config/models)가 정리된 다음 묶음에서 연결한다.
다른 모듈은 이 인터페이스(`VisionProvider.describe`)만 쓰고 공급자 SDK를 직접 부르지 않는다.
"""
from .base import ImageInput, VisionProvider, VisionResponse
from .observe import (DescribeObservationAdapter, ObservationProvider, ObservationRequest, ObservationResponse, ProviderUnavailable,
                      ProviderUnsupported, ScriptedObservationProvider)
from .register import ObservationRegistry, Outcome, SourceRef, Ticket, validate_candidates

__all__ = ["ImageInput", "VisionProvider", "VisionResponse", "DescribeObservationAdapter", "ObservationProvider", "ObservationRequest", "ObservationResponse",
           "ProviderUnavailable", "ProviderUnsupported", "ScriptedObservationProvider", "ObservationRegistry", "Outcome", "SourceRef", "Ticket", "validate_candidates"]

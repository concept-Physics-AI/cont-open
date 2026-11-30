from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ImageInput:
    """모형에 보여 줄 이미지 한 장. 바이트와 형식을 함께 담는다(경로·URL 해석은 호출하는 쪽이 한다)."""
    data: bytes
    mime: str = "image/png"
    label: str = ""


@dataclass
class VisionResponse:
    text: str
    provider: str
    model: str
    usage: dict[str, Any] = field(default_factory=dict)
    raw: Any = None


class VisionProvider(Protocol):
    """이미지를 읽고 말로 답하는 모형 한 개. 구현은 다음 묶음에서 이 인터페이스에 맞춰 추가한다."""
    name: str
    model: str

    def describe(self, images: list[ImageInput], prompt: str, **opts: Any) -> VisionResponse: ...

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Protocol

MIN_SIDE, MAX_SIDE, STEP = 64, 2048, 8


class GenerationError(ValueError):
    """Bad request or a generator that could not produce an image."""


class GenerationCancelled(Exception):
    """The caller asked to stop (should_cancel() became true) and the generator stopped between steps. Not an error."""


MODES = ("create", "reference", "edit")   # 새로 만들기 | 참조 이미지를 바탕으로 만들기 | 원본 일부를 고치기
ROLES = ("subject", "style", "layout")    # 참조 이미지가 맡는 역할


class UnsupportedRequest(GenerationError):
    """The generator does not support what the request asks for (reference/edit/mask). Never silently ignored."""


@dataclass(frozen=True)
class ImageRef:
    """A reference image, named by content hash. `png` may be None when only the record is kept."""
    sha256: str
    role: str = "subject"
    result_id: str = ""          # 프로젝트 결과 ID(있으면)
    png: bytes | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.sha256, str) or len(self.sha256) != 64 or any(c not in "0123456789abcdef" for c in self.sha256):
            raise GenerationError("reference sha256 must be 64 lowercase hex characters")
        if self.role not in ROLES:
            raise GenerationError(f"reference role={self.role!r}: need one of {ROLES}")
        if self.png is not None and hashlib.sha256(self.png).hexdigest() != self.sha256:
            raise GenerationError("reference bytes do not match sha256")


def png_size(png: bytes) -> tuple[int, int]:
    """(width, height) from the PNG header. Raises GenerationError for anything that is not a PNG with an IHDR chunk."""
    if not isinstance(png, (bytes, bytearray)) or len(png) < 24 or not png.startswith(b"\x89PNG\r\n\x1a\n") or png[12:16] != b"IHDR":
        raise GenerationError("not a PNG (no IHDR header)")
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")


_HEX = frozenset("0123456789abcdef")


@dataclass(frozen=True)
class ImageMask:
    """Region to change. Coordinate rule (fixed here so every provider reads it the same way):

    * rect = (x0, y0, x1, y1) normalized to the ORIGINAL image: origin top-left, x to the right, y downward, each in [0, 1].
      It is relative, so a resized copy of the original keeps the same region. Pixel = round(x * width) etc.
    * a mask image (sha256 + png) must have exactly the same pixel size as the original (no resize, no rotation, no flip);
      white = change, black = keep. A different size is refused, never stretched.
    """
    sha256: str = ""
    rect: tuple[float, float, float, float] | None = None
    png: bytes | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if bool(self.sha256) == (self.rect is not None):
            raise GenerationError("mask needs exactly one of sha256 or rect")
        if self.sha256:
            if len(self.sha256) != 64 or not set(self.sha256) <= _HEX:
                raise GenerationError("mask sha256 must be 64 lowercase hex characters")
            if self.png is not None:
                if hashlib.sha256(self.png).hexdigest() != self.sha256:
                    raise GenerationError("mask bytes do not match sha256")
                png_size(self.png)
        if self.rect is not None:
            x0, y0, x1, y1 = self.rect
            if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
                raise GenerationError(f"mask rect={self.rect!r}: need 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1")


@dataclass(frozen=True)
class ImageRequest:
    prompt: str
    width: int = 1024
    height: int = 1024
    seed: int = 0
    steps: int | None = None  # None = the model's own default
    negative_prompt: str = ""
    mode: str = "create"
    references: tuple[ImageRef, ...] = ()
    mask: ImageMask | None = None
    target: str = ""         # 대상 ID@버전 (예: "obj-001@a1b2c3"): 같은 대상을 그리는 요청임을 기록한다
    style: str = ""          # 스타일 ID@버전 (예: "cont-clean@1")

    def __post_init__(self) -> None:
        if not isinstance(self.prompt, str) or not self.prompt.strip():
            raise GenerationError("prompt is empty")
        if self.mode not in MODES:
            raise GenerationError(f"mode={self.mode!r}: need one of {MODES}")
        if self.mode == "create" and (self.references or self.mask is not None):
            raise GenerationError("mode=create takes no references or mask; use mode=reference or mode=edit")
        if self.mode in ("reference", "edit") and not self.references:
            raise GenerationError(f"mode={self.mode} needs at least one reference image")
        if self.mode == "edit":    # 지금은 원본 한 장만. 원본+스타일 참조는 공급자가 그 능력을 선언할 때 확장한다(현재 공급자 없음)
            if len(self.references) != 1 or self.references[0].role != "subject":
                raise GenerationError("mode=edit needs exactly one reference with role=subject (the original to change)")
            m, ref = self.mask, self.references[0]
            if m is not None and m.png is not None and ref.png is not None and png_size(m.png) != png_size(ref.png):
                raise GenerationError(f"mask size {png_size(m.png)} differs from original {png_size(ref.png)}: no resize, no rotation")
        elif self.mask is not None:
            raise GenerationError("a mask is only allowed with mode=edit")
        for label, v in (("target", self.target), ("style", self.style)):
            if v and ("@" not in v or v.startswith("@") or v.endswith("@")):
                raise GenerationError(f"{label}={v!r}: need ID@version")
        for side, v in (("width", self.width), ("height", self.height)):
            if isinstance(v, bool) or not isinstance(v, int) or not MIN_SIDE <= v <= MAX_SIDE or v % STEP:
                raise GenerationError(f"{side}={v!r}: need an int in [{MIN_SIDE}, {MAX_SIDE}], multiple of {STEP}")
        if isinstance(self.seed, bool) or not isinstance(self.seed, int) or self.seed < 0:
            raise GenerationError(f"seed={self.seed!r}: need an int >= 0")
        if self.steps is not None and (isinstance(self.steps, bool) or not isinstance(self.steps, int)
                                       or not 1 <= self.steps <= 200):
            raise GenerationError(f"steps={self.steps!r}: need an int in [1, 200] or None")


@dataclass
class ImageResult:
    png: bytes
    width: int
    height: int
    model: str          # config name, e.g. "fake"
    weights: str        # what actually produced it (model id / file), for reproduction
    seed: int
    real: bool          # False = stand-in image (fake), never counts as real generation
    params: dict[str, Any] = field(default_factory=dict)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.png).hexdigest()

    def record(self) -> dict[str, Any]:
        """Everything needed to trace the image, without the bytes."""
        return {"model": self.model, "weights": self.weights, "seed": self.seed, "real": self.real,
                "width": self.width, "height": self.height, "sha256": self.sha256, "params": dict(self.params)}


def request_record(request: ImageRequest) -> dict[str, Any]:
    """The part of a request that is not the prompt: what to store next to the result so it can be traced and compared."""
    return {"mode": request.mode, "target": request.target, "style": request.style,
            "references": [{"sha256": r.sha256, "role": r.role, "result_id": r.result_id} for r in request.references],
            "mask": None if request.mask is None else {"sha256": request.mask.sha256, "rect": request.mask.rect}}


def ensure_supported(generator: Any, request: ImageRequest) -> None:
    """Refuse a request the generator cannot honour. Silent downgrade to text-to-image would break the user's intent."""
    caps = frozenset(getattr(generator, "capabilities", ("create",)))
    need = {request.mode} | ({"mask"} if request.mask is not None else set())
    missing = sorted(need - caps)
    if missing:
        raise UnsupportedRequest(f"{getattr(generator, 'name', '?')}: not supported by this generator: {', '.join(missing)} "
                                 f"(supports: {', '.join(sorted(caps))})")


class Generator(Protocol):
    name: str
    model: str
    real: bool
    capabilities: frozenset[str]   # subset of {"create", "reference", "edit", "mask"}

    def generate(self, request: ImageRequest) -> ImageResult: ...

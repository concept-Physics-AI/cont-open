"""Real image models through diffusers (the only module that imports it).

Config (config/models/generation/models.yaml):
  sdxl:
    type: diffusers
    model: stabilityai/stable-diffusion-xl-base-1.0   # Hugging Face id, or a local folder (models.local.yaml)
    dtype: float16
    steps: 30
    guidance: 5.0
    variant: fp16           # download only the fp16 files (about half the size)
    offload: false          # true = move parts to CPU when VRAM is short (slower)
Weights are downloaded into the Hugging Face cache (set HF_HOME to keep it outside the repository).
Nothing heavy is imported until generate() is called, so a PC without diffusers still runs everything else.
"""
from __future__ import annotations

import io
import time
from typing import Any, Callable

from .base import GenerationCancelled, GenerationError, ImageRequest, ImageResult, ensure_supported, request_record


def _default_loader(model: str, dtype: str, offload: bool, pipeline: str | None, variant: str | None = None) -> Any:
    try:
        import torch
        import diffusers
    except ImportError as e:  # pragma: no cover - depends on the PC
        raise GenerationError("diffusers/torch are not installed: pip install diffusers transformers accelerate") from e
    if not torch.cuda.is_available():
        raise GenerationError("no CUDA GPU: real image models are not run on CPU")
    td = {"float16": torch.float16, "bfloat16": torch.bfloat16, "float32": torch.float32}.get(dtype)
    if td is None:
        raise GenerationError(f"dtype '{dtype}' not one of float16, bfloat16, float32")
    cls = getattr(diffusers, pipeline) if pipeline else diffusers.AutoPipelineForText2Image
    extra = {"variant": variant, "use_safetensors": True} if variant else {}
    pipe = cls.from_pretrained(model, torch_dtype=td, **extra)
    if offload:
        pipe.enable_model_cpu_offload()
    else:
        pipe.to("cuda")
    return pipe


def _default_generator(seed: int) -> Any:
    import torch
    return torch.Generator("cuda" if torch.cuda.is_available() else "cpu").manual_seed(seed)


class Diffusers:
    real = True
    capabilities = frozenset({"create"})     # SDXL base 텍스트→이미지만 연결했다. 참조·편집 파이프라인은 아직 없다
    supports_cancel = True        # generate(request, should_cancel=...)가 단계 사이에서 멈출 수 있다

    def __init__(self, name: str, model: str, dtype: str = "float16", steps: int = 30, guidance: float = 5.0,
                 offload: bool = False, pipeline: str | None = None, variant: str | None = None,
                 loader: Callable[..., Any] | None = None,
                 generator_factory: Callable[[int], Any] | None = None, **_: Any):
        self.name, self.model, self.dtype, self.steps, self.guidance = name, model, dtype, int(steps), float(guidance)
        self.offload, self.pipeline, self._loader, self._pipe = bool(offload), pipeline, loader or _default_loader, None
        self.variant = variant
        self._gen = generator_factory or _default_generator

    def _get(self) -> Any:
        if self._pipe is None:  # loaded once, kept for the next request
            self._pipe = self._loader(self.model, self.dtype, self.offload, self.pipeline, self.variant)
        return self._pipe

    def preload(self) -> None:
        """무거운 라이브러리(torch·diffusers)를 지금(주 스레드에서) 불러온다. 서비스가 요청 스레드에서 처음 불러오다 실패하는 일을 막고,
        환경이 잘못됐으면 요청 때가 아니라 시작 때 바로 드러나게 한다. 모델 가중치는 첫 요청 때 불러온다."""
        try:
            import torch
            from diffusers import AutoPipelineForText2Image  # noqa: F401
        except Exception as e:                                                # pragma: no cover - 환경 의존
            raise GenerationError(f"diffusers/torch를 불러오지 못했습니다: {type(e).__name__}: {str(e)[:160]}") from e
        if not torch.cuda.is_available():
            raise GenerationError("CUDA GPU를 찾지 못했습니다")

    def release(self) -> None:
        """불러 둔 모델을 내리고 GPU 메모리를 돌려준다(LLM과 GPU를 번갈아 쓸 때). 다음 generate()가 다시 불러온다."""
        self._pipe = None
        try:
            import gc
            gc.collect()
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:                                                   # torch가 없는 PC(시험 등)에서는 내릴 것이 없다
            pass

    def generate(self, request: ImageRequest, should_cancel: Callable[[], bool] | None = None) -> ImageResult:
        ensure_supported(self, request)
        cold = self._pipe is None
        t0 = time.perf_counter()
        pipe = self._get()
        load_s = time.perf_counter() - t0
        t1 = time.perf_counter()
        steps = request.steps or self.steps
        gen = self._gen(request.seed)
        kw: dict[str, Any] = dict(prompt=request.prompt, width=request.width, height=request.height,
                                  num_inference_steps=steps, guidance_scale=self.guidance, generator=gen)
        if request.negative_prompt:
            kw["negative_prompt"] = request.negative_prompt
        if should_cancel is not None:
            def _stop_if_asked(_pipe: Any, _step: int, _timestep: Any, callback_kwargs: dict[str, Any]) -> dict[str, Any]:
                if should_cancel():
                    raise GenerationCancelled("cancelled between steps")
                return callback_kwargs
            kw["callback_on_step_end"] = _stop_if_asked
        out = pipe(**kw)
        images = getattr(out, "images", None)
        if not images:
            raise GenerationError(f"{self.name}: the model returned no image")
        infer_s = time.perf_counter() - t1
        t2 = time.perf_counter()
        img = images[0]
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        encode_s = time.perf_counter() - t2
        return ImageResult(png=buf.getvalue(), width=img.width, height=img.height, model=self.name,
                           weights=self.model, seed=request.seed, real=True,
                           params={"steps": steps, "guidance": self.guidance, "dtype": self.dtype,
                                   "offload": self.offload,
                                   "timing": {"cold": cold, "load_s": round(load_s, 3), "infer_s": round(infer_s, 3), "encode_s": round(encode_s, 3)},
                                   **({"request": request_record(request)} if request.target or request.style else {})})

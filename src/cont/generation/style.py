"""ConT 이미지 스타일: 스타일 ID·버전을 실제 생성 조건(프롬프트·부정 프롬프트)으로 바꾼다.

스타일은 프롬프트 문구에만 숨기지 않는다: 결과 기록에 `style`(ID@버전), 원 프롬프트, 최종 프롬프트, 스타일 규칙 지문을 남긴다.
이 모듈은 '개념 설명 이미지(concept)'만 만든다. 구조 표현과 계산 결과 표현은 전용 렌더러의 일이므로 요청하면 거절한다.
참조 이미지로 대상·외형을 유지하는 스타일(참조 기반)은 여기에 없다: 텍스트 규칙 기반 스타일이다.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import yaml

from .base import GenerationError, ImageRequest

CONFIG_DIR = Path(os.environ.get("CONT_CONFIG_DIR", Path(__file__).resolve().parents[3] / "config"))
REPRESENTATIONS = ("concept", "structure", "result")


class StyleError(GenerationError):
    """Unknown style, or a representation this module must not draw with a generative model."""


@dataclass(frozen=True)
class StyledPrompt:
    prompt: str
    negative: str
    style: str                 # ID@버전
    base_prompt: str
    base_negative: str
    representation: str
    evidence: str
    fingerprint: str           # 스타일 규칙(문구) 지문: 같은 버전의 문구가 바뀌었는지 가려낸다

    def record(self) -> dict[str, Any]:
        return {"style": self.style, "style_fingerprint": self.fingerprint, "representation": self.representation,
                "base_prompt": self.base_prompt, "final_prompt": self.prompt, "base_negative": self.base_negative,
                "final_negative": self.negative, "evidence": self.evidence}


def load_styles(config_dir: Path | None = None) -> dict[str, Any]:
    d = (config_dir or CONFIG_DIR) / "generation"
    merged: dict[str, Any] = {"default": None, "styles": {}}
    for f in (d / "styles.yaml", d / "styles.local.yaml"):
        if f.exists():
            with open(f, encoding="utf-8") as fh:
                data = yaml.safe_load(fh) or {}
            merged["default"] = data.get("default", merged["default"])
            merged["styles"].update(data.get("styles") or {})
    return merged


def _one_line(v: Any) -> str:
    return " ".join(str(v).split())


def compose_style(prompt: str, negative: str = "", style_id: str | None = None, representation: str = "concept",
                  config_dir: Path | None = None) -> StyledPrompt:
    if representation not in REPRESENTATIONS:
        raise StyleError(f"representation={representation!r}: need one of {REPRESENTATIONS}")
    if representation != "concept":
        raise StyleError(f"representation={representation}: 생성 모델의 프롬프트로 만들지 않는다. "
                         "구조는 장면·형상 명세의 렌더러가, 계산 결과는 데이터·단위·범례를 가진 그래프·장 렌더러가 만든다")
    if not isinstance(prompt, str) or not prompt.strip():
        raise StyleError("prompt is empty")
    cfg = load_styles(config_dir)
    sid = style_id or cfg["default"]
    if not sid or sid not in cfg["styles"]:
        raise StyleError(f"style '{sid}' not in config/generation/styles*.yaml (known: {sorted(cfg['styles'])})")
    s = cfg["styles"][sid]
    if representation not in (s.get("representations") or ()):
        raise StyleError(f"style {sid} does not cover representation {representation}")
    base = prompt.strip().rstrip(".")
    final = _one_line(f"{s['prefix']}{base}, {s['suffix']}")
    neg = ", ".join(x for x in (negative.strip().rstrip(","), _one_line(s["negative"])) if x)
    fp = hashlib.sha256(json.dumps({k: _one_line(s[k]) for k in ("prefix", "suffix", "negative")}, sort_keys=True,
                                   ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
    return StyledPrompt(final, neg, f"{sid}@{s['version']}", base, negative, representation, _one_line(s.get("evidence", "")), fp)


def apply_style(request: ImageRequest, style_id: str | None = None, config_dir: Path | None = None) -> tuple[ImageRequest, StyledPrompt]:
    """요청의 프롬프트·부정 프롬프트에 스타일을 입히고 request.style에 ID@버전을 넣은 새 요청을 돌려준다. 원 요청은 바뀌지 않는다."""
    sp = compose_style(request.prompt, request.negative_prompt, style_id, "concept", config_dir)
    return replace(request, prompt=sp.prompt, negative_prompt=sp.negative, style=sp.style), sp

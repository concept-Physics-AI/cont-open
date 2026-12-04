"""Built-in provider types.

openai_compatible covers OpenAI, Azure-style gateways, Ollama (/v1), vLLM, OpenRouter,
Upstage, DeepSeek, Groq, xAI ... anything that speaks POST {base_url}/chat/completions.
anthropic and gemini use their official SDKs (optional extras: pip install -e .[anthropic] / .[gemini]).
"""
from __future__ import annotations

import json
import os
import urllib.request
from typing import Any

from .base import LLMResponse, Message


def _key(env_name: str | None) -> str | None:
    if not env_name:
        return None
    val = os.environ.get(env_name)
    if not val:
        raise RuntimeError(f"API key env var '{env_name}' is not set")
    return val


def _is_channel_name(name: Any) -> bool:
    return isinstance(name, str) and (name in ("commentary", "final", "assistant") or name.startswith(("assistant<|", "commentary<|", "final<|")))


def _message_text(msg: dict[str, Any]) -> str:
    """응답 본문. 본문이 비고 gpt-oss의 채널 이름(`commentary`, `final`, `assistant`, `assistant<|channel|>final` 등)을 도구 이름으로 가진 호출이 있으면 그 인자를 본문으로 쓴다.

    gpt-oss(Ollama)는 도구를 주지 않았는데도 답을 채널 이름 붙은 가짜 도구 호출로 보내 Ollama가 content를 비우는 일이 있다
    (JSON 한 개만 답하게 한 요청에서 자주 보인다). 인자 문자열이 모델이 쓴 답 그대로이므로 그것을 돌려준다(그 밖의 이름의 도구 호출은 건드리지 않는다)."""
    text = msg.get("content") or ""
    if text.strip():
        return text
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function") or {}
        if _is_channel_name(fn.get("name")) and isinstance(fn.get("arguments"), str) and fn["arguments"].strip():
            return fn["arguments"]
    return text


class OpenAICompatible:
    def __init__(self, name: str, model: str, base_url: str, api_key_env: str | None = None,
                 timeout: float = 120, headers: dict[str, str] | None = None, **_: Any):
        self.name, self.model, self.base_url = name, model, base_url.rstrip("/")
        self.api_key_env, self.timeout, self.headers = api_key_env, timeout, headers or {}

    def probe(self, timeout: float = 3.0) -> dict[str, Any]:
        """생성 없이 확인하는 상태. service(서비스 응답)·model_present(선택 모델이 목록에 있음)·loaded(Ollama가 지금 적재 중인지, 알 수 없으면 None).
        '실행 준비 완료'가 아니라 연결·모델 존재 확인이다. 마지막 실제 실행 성공은 호출 기록에서 따로 읽는다."""
        out: dict[str, Any] = {"service": False, "model_present": None, "loaded": None}
        headers = dict(self.headers)
        key = _key(self.api_key_env)
        if key:
            headers["Authorization"] = f"Bearer {key}"
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base_url + "/models", headers=headers, method="GET"), timeout=timeout) as r:
                data = json.loads(r.read() or b"{}")
            out["service"] = True
            ids = {m.get("id") for m in (data.get("data") or []) if isinstance(m, dict)}
            out["model_present"] = (self.model in ids) if ids else None
        except Exception as e:                      # 연결 거부·시간 초과·HTTP 오류는 사유 이름으로만
            out["reason"] = type(e).__name__
            return out
        if self.base_url.endswith("/v1"):           # Ollama 전용 보조 확인: 지금 GPU에 올라가 있는지
            try:
                with urllib.request.urlopen(urllib.request.Request(self.base_url[:-3] + "/api/ps", method="GET"), timeout=timeout) as r:
                    run = json.loads(r.read() or b"{}")
                out["loaded"] = any(self.model in (m.get("name"), m.get("model")) for m in (run.get("models") or []))
            except Exception:
                out["loaded"] = None
        return out

    def ping(self, timeout: float = 3.0) -> tuple[bool, str]:
        pr = self.probe(timeout)
        if not pr["service"]:
            return False, pr.get("reason", "unreachable")
        if pr["model_present"] is False:
            return False, "model_missing"
        return True, "ok"

    def complete(self, messages: list[Message], **opts: Any) -> LLMResponse:
        body = {"model": opts.pop("model", self.model),
                "messages": [{"role": m.role, "content": m.content} for m in messages], **opts}
        req = urllib.request.Request(self.base_url + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **self.headers}, method="POST")
        key = _key(self.api_key_env)
        if key:
            req.add_header("Authorization", f"Bearer {key}")
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            data = json.loads(r.read())
        msg = data["choices"][0]["message"]
        return LLMResponse(_message_text(msg), self.name, body["model"], data.get("usage", {}), data)


class Anthropic:
    def __init__(self, name: str, model: str, api_key_env: str = "ANTHROPIC_API_KEY",
                 max_tokens: int = 4096, **_: Any):
        self.name, self.model, self.api_key_env, self.max_tokens = name, model, api_key_env, max_tokens

    def complete(self, messages: list[Message], **opts: Any) -> LLMResponse:
        import anthropic  # optional extra
        client = anthropic.Anthropic(api_key=_key(self.api_key_env))
        system = "\n".join(m.content for m in messages if m.role == "system") or None
        msgs = [{"role": m.role, "content": m.content} for m in messages if m.role != "system"]
        kw = {"model": opts.pop("model", self.model), "max_tokens": opts.pop("max_tokens", self.max_tokens),
              "messages": msgs, **opts}
        if system:
            kw["system"] = system
        r = client.messages.create(**kw)
        text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        return LLMResponse(text, self.name, kw["model"], dict(r.usage.__dict__) if r.usage else {}, r)


class Gemini:
    def __init__(self, name: str, model: str, api_key_env: str = "GEMINI_API_KEY", **_: Any):
        self.name, self.model, self.api_key_env = name, model, api_key_env

    def complete(self, messages: list[Message], **opts: Any) -> LLMResponse:
        from google import genai  # optional extra
        client = genai.Client(api_key=_key(self.api_key_env))
        system = "\n".join(m.content for m in messages if m.role == "system") or None
        contents = [{"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
                    for m in messages if m.role != "system"]
        cfg = {"system_instruction": system, **opts} if system else opts or None
        model = cfg.pop("model", self.model) if cfg else self.model
        r = client.models.generate_content(model=model, contents=contents, config=cfg)
        return LLMResponse(r.text or "", self.name, model, {}, r)


class Echo:
    """Offline stand-in for tests and demos."""

    def __init__(self, name: str = "echo", model: str = "echo", **_: Any):
        self.name, self.model = name, model

    def complete(self, messages: list[Message], **opts: Any) -> LLMResponse:
        return LLMResponse(messages[-1].content if messages else "", self.name, self.model)


BUILTIN_TYPES = {"openai_compatible": OpenAICompatible, "anthropic": Anthropic, "gemini": Gemini, "echo": Echo}


def ollama_unload_fn(provider: Any):
    """Ollama가 들고 있는 모델을 GPU에서 내리는 함수(keep_alive=0). 이미지 모델에 메모리를 내줄 때 쓴다. 주소·모델 이름을 모르면 None."""
    import re
    base, model = getattr(provider, "base_url", ""), getattr(provider, "model", "")
    if not base or not model:
        return None
    root = re.sub(r"/v1/?$", "", base.rstrip("/"))

    def unload() -> None:
        req = urllib.request.Request(root + "/api/generate", data=json.dumps({"model": model, "keep_alive": 0}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=30).read()
    return unload

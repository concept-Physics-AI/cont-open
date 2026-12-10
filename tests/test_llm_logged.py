import json
import pytest
from cont_models.llm.base import Message
from cont_models.llm.logged import LoggedProvider, read_calls
from cont_models.llm.providers import Echo


class Boom:
    name, model = "anthropic", "claude-x"
    def complete(self, messages, **o):
        raise RuntimeError("sk-ant-SECRET should never be logged")


class WithId:
    name, model = "openai", "gpt-x"
    def complete(self, messages, **o):
        from cont_models.llm.base import LLMResponse
        return LLMResponse("ok", "openai", "gpt-x", {"prompt_tokens": 7, "completion_tokens": 3}, {"id": "chatcmpl-123"})


def test_records_provider_model_request_id_without_text_or_secret(tmp_path):
    p = tmp_path / "llm_calls.jsonl"
    LoggedProvider(WithId(), p).complete([Message("user", "비밀 질문 본문")])
    with pytest.raises(RuntimeError):
        LoggedProvider(Boom(), p).complete([Message("user", "x")])
    LoggedProvider(Echo(), p).complete([Message("user", "x")])
    raw = p.read_text(encoding="utf-8")
    assert "비밀 질문 본문" not in raw and "SECRET" not in raw
    a, b, c = read_calls(p)
    assert (a["ok"], a["provider"], a["request_id"], a["input_tokens"], a["output_tokens"], a["test_mode"]) == (True, "openai", "chatcmpl-123", 7, 3, False)
    assert (b["ok"], b["error"], b["test_mode"]) == (False, "RuntimeError", False)
    assert c["test_mode"] is True and c["provider"] == "echo"

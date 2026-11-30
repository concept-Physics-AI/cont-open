"""실제 모델 성능 시험이 아니라 반복 평가 도구의 잘못된 집계를 막는 회귀 시험."""
import importlib.util
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from cont.view.phys3d import chat

spec = importlib.util.spec_from_file_location("compare_runner", Path(__file__).resolve().parents[1] / "tools/acceptance/compare_reliability.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
RAW = '{"physics":{"actions":[{"op":"compare_geometry"}]}}'


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    monkeypatch.setattr(chat, "CALL_LOG", [])


class Scripted:
    name, model = "stub", "not-a-real-model"

    def __init__(self, *outputs):
        self.outputs = iter(outputs)

    def complete(self, *args, **kwargs):
        return SimpleNamespace(text=next(self.outputs))


def test_retry_success_is_not_first_attempt_even_after_log_was_full():
    chat.CALL_LOG.extend([{"attempt": 1}] * 200)
    row = runner.run_case(chat, Scripted("", RAW), "이전 형상과 비교해줘", True)
    assert row["verdict"] == "ok" and row["attempts"] == 2
    assert [c["attempt"] for c in row["model_calls"]] == [1, 2]
    assert row["model_calls"][1]["actions"] == [{"op": "compare_geometry"}]
    stats = runner.summarize([row])
    assert stats["ok_first_attempt"] == 0 and stats["ok_after_retry"] == 1


def test_confirmation_and_provider_failure_are_not_success():
    confirm = runner.run_case(chat, Scripted("", ""), "이전 형상과 비교해줘", True)
    assert confirm["verdict"] == "asked_confirmation" and confirm["attempts"] == 2
    failed = runner.run_case(chat, Scripted(), "지름 3mm 구멍을 하나 더 뚫어줘", False)
    assert failed["verdict"] == "failed" and failed["attempts"] == 1
    assert "StopIteration" in failed["model_calls"][0]["error"]


@pytest.mark.parametrize("mode,calls,substituted", [("rules", [], False), ("llm", [], False), ("confirm", [{}], True)])
def test_rule_response_or_absent_call_evidence_is_not_model_success(mode, calls, substituted):
    out = {"ok": True, "ui": {"compare_geometry": True}, "engine": {"mode": mode, "substituted": substituted}}
    assert runner.classify(out, True, calls)["verdict"] == "not_model"


def test_compare_must_not_change_geometry():
    out = {"ok": True, "ui": {"compare_geometry": True}, "holes": [], "engine": {"mode": "llm"}}
    assert runner.classify(out, True, [{}])["verdict"] == "unexpected_change"


def test_each_trial_gets_its_own_nested_state():
    baseline = deepcopy(runner.STATE)
    def mutate(text, state, provider):
        assert state == baseline
        state["holes"][0]["d"] = 999
        state["params"]["lx"] = 999
        return {"ok": False}
    fake_chat = SimpleNamespace(CALL_LOG=[], handle=mutate)
    for _ in range(2):
        runner.run_case(fake_chat, None, "x", True)
    assert runner.STATE == baseline


def test_cli_records_trials_and_preserves_existing_output(tmp_path, monkeypatch):
    from cont_models import llm
    monkeypatch.setattr(llm, "get_provider", lambda name: Scripted(*([RAW] * 20)))
    target = tmp_path / "new-run"
    args = ["--llm", "test-provider", "--repeats", "1", "--out", str(target)]
    assert runner.main(args) == 0
    before = (target / "calls.jsonl").read_bytes()
    rows = [json.loads(r) for r in before.splitlines()]
    assert len(rows) == 11 and all(len(r["model_calls"]) == 1 for r in rows)
    assert rows[-1]["verdict"] == "wrong_compare"
    summary = json.loads((target / "summary.json").read_text())
    assert summary["sets"]["negative"]["wrong_compare"] == 1
    with pytest.raises(FileExistsError):
        runner.main(args)
    assert (target / "calls.jsonl").read_bytes() == before


def test_cli_rejects_zero_repeats_and_echo_before_creating_output(tmp_path, monkeypatch):
    from cont_models import llm
    monkeypatch.setattr(llm, "get_provider", lambda name: SimpleNamespace(name="echo"))
    target = tmp_path / "never-created"
    for provider, repeats in [("echo", "1"), ("test-provider", "0")]:
        with pytest.raises(SystemExit) as error:
            runner.main(["--llm", provider, "--repeats", repeats, "--out", str(target)])
        assert error.value.code == 2
    assert not target.exists()

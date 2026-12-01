"""이미지 이해 관측 등록(U1) 시험. 모두 테스트 모드 공급자(ScriptedObservationProvider)로 돌며 실제 모델·실제 호출은 없다.

이 시험이 보이는 것은 등록 규칙(상태 구분·전체 검증·롤백·빈 성공 정리 조건·늦은 응답 차단·중복 없음·출처 기록·척도 상태)이며
실제 VLM의 정확도나 화면 연결이 아니다.
"""
import hashlib
import os

import pytest

from cont_models.vlm import (DescribeObservationAdapter, ImageInput, ObservationRegistry, ObservationResponse, ProviderUnavailable,
                             ProviderUnsupported, ScriptedObservationProvider, SourceRef, VisionResponse)
from cont_models.vlm.observe import ENABLE_ENV

DATA = b"\x89PNG-test-image-bytes"
SHA = hashlib.sha256(DATA).hexdigest()
IMG = ImageInput(DATA)


def src(rev=0, sha=SHA, sid="art-0123456789abcdef"):
    return SourceRef(sid, sha, rev, "part.png")


def cand(label="볼트 머리", **kw):
    return {"kind": "object", "label": label, **kw}


def ok(*c, **kw):
    return ObservationResponse(observations=list(c), model_id="qwen3-vl:8b-instruct", model_version="sha-abc", **kw)


@pytest.fixture
def reg(tmp_path):
    return ObservationRegistry(tmp_path / "reg")


def files(reg, d):
    return sorted(p.name for p in (reg.root / d).glob("*.json"))


def run(reg, prov, source=None, ticket=None):
    return reg.observe(prov, IMG, source or src(), ticket)


# --- 상태 구분 ---
def test_success_with_candidates(reg):
    out = run(reg, ScriptedObservationProvider([ok(cand("a"), cand("b"))]))
    assert out.status == "SUCCESS" and out.applied and len(out.observation_ids) == 2
    assert [o["label"] for o in reg.current(src().source_id)] == ["a", "b"]


def test_success_without_candidates_is_success_with_empty_list(reg):
    out = run(reg, ScriptedObservationProvider([ok()]))
    assert out.status == "SUCCESS" and out.observation_ids == [] and out.applied and not out.cleared_previous
    assert reg.current(src().source_id) == []


@pytest.mark.parametrize("exc,status", [(ProviderUnavailable("미설치"), "UNAVAILABLE"), (ProviderUnsupported("능력 없음"), "UNSUPPORTED"),
                                         (RuntimeError("boom"), "FAILED")])
def test_exceptions_map_to_states(reg, exc, status):
    out = run(reg, ScriptedObservationProvider([exc]))
    assert out.status == status and not out.applied and out.reason
    assert reg.run(out.run_id)["status"] == ("failed" if status == "FAILED" else "rejected")


def test_capability_missing_is_unsupported_without_calling(reg):
    p = ScriptedObservationProvider([ok(cand())], capabilities=("other",))
    out = run(reg, p)
    assert out.status == "UNSUPPORTED" and p.calls == []


@pytest.mark.parametrize("resp", ["text", None, ObservationResponse(status="WEIRD"), ObservationResponse(observations=None),
                                  ObservationResponse(observations={"a": 1}), ObservationResponse(observations="x")])
def test_invalid_responses(reg, resp):
    out = run(reg, ScriptedObservationProvider([resp]))
    assert out.status == "INVALID_RESPONSE" and not out.applied


def test_provider_declared_states_pass_through(reg):
    for st in ("UNAVAILABLE", "UNSUPPORTED", "FAILED"):
        out = run(reg, ScriptedObservationProvider([ObservationResponse(status=st, reason="r")]))
        assert out.status == st and out.reason == "r"


# --- 전체 검증(all-or-nothing) ---
@pytest.mark.parametrize("bad", [
    {"kind": "", "label": "x"}, {"kind": "o", "label": ""}, {"kind": "o"}, "문자열",
    cand(location={"region": {"x": 0.5, "y": 0, "w": 0.6, "h": 0.1}}), cand(location={"region": {"x": 0, "y": 0, "w": 0, "h": 1}}),
    cand(location={"region": {"x": 0, "y": 0, "w": 1}}), cand(location={"time_s": -1}), cand(location={"time_s": float("nan")}),
    cand(measurement={"value": float("inf"), "unit": "mm"}), cand(measurement={"value": 1, "unit": ""}), cand(measurement={"value": True, "unit": "mm"}),
    cand(scale_state="exact"), cand(scale_state="absolute_reference"), cand(confidence=1.5), cand(confidence=True)])
def test_one_bad_candidate_registers_nothing(reg, bad):
    out = run(reg, ScriptedObservationProvider([ok(cand("good"), bad)]))
    assert out.status == "INVALID_RESPONSE" and not out.applied
    assert reg.current(src().source_id) == [] and files(reg, "obs") == []


@pytest.mark.parametrize("kw", [{"source_id": "art-ffffffffffffffff"}, {"source_sha256": "0" * 64}])
def test_provider_echo_mismatch_rejected(reg, kw):
    out = run(reg, ScriptedObservationProvider([ok(cand(), **kw)]))
    assert out.status == "INVALID_RESPONSE" and out.reason.endswith("mismatch") and files(reg, "obs") == []


def test_source_checksum_mismatch_rejected_before_call(reg):
    p = ScriptedObservationProvider([ok(cand())])
    out = reg.observe(p, ImageInput(b"changed"), src())
    assert out.status == "FAILED" and out.reason == "source_checksum_mismatch" and p.calls == []


def test_source_verifier_hook(tmp_path):
    def verifier(sid, data):
        raise ValueError("파일이 등록 때와 다릅니다")
    r = ObservationRegistry(tmp_path, source_verifier=verifier)
    p = ScriptedObservationProvider([ok(cand())])
    out = r.observe(p, IMG, src())
    assert out.status == "FAILED" and out.reason.startswith("source_verification_failed") and p.calls == []


# --- 롤백 ---
def test_failure_during_registration_rolls_back_only_this_calls_records(reg, monkeypatch):
    first = run(reg, ScriptedObservationProvider([ok(cand("old"))]))
    before = (files(reg, "obs"), files(reg, "runs"), reg.current(src().source_id))
    real, n = reg._write, {"n": 0}

    def flaky(path, obj):
        n["n"] += 1
        if n["n"] == 3:           # 실행 기록·첫 관측은 쓰고 둘째 관측에서 실패
            raise OSError("disk full")
        return real(path, obj)
    monkeypatch.setattr(reg, "_write", flaky)
    out = run(reg, ScriptedObservationProvider([ok(cand("n1"), cand("n2"), cand("n3"))]))
    monkeypatch.setattr(reg, "_write", real)
    assert out.status == "FAILED" and out.rolled_back and out.reason.startswith("register_failed")
    obs_after = files(reg, "obs")
    assert obs_after == before[0]                                   # 이번 호출이 쓴 관측만 사라지고 이전 것은 그대로
    assert [o["label"] for o in reg.current(src().source_id)] == ["old"]
    new_runs = set(files(reg, "runs")) - set(before[1])
    assert new_runs == {out.run_id + ".json"}                       # 남은 새 기록은 실패 기록 하나뿐
    assert reg.run(first.run_id)["status"] == "success"


# --- 이전 관측 정리 규칙 ---
def seed(reg, *labels):
    return run(reg, ScriptedObservationProvider([ok(*[cand(l) for l in labels])]))


def test_empty_success_clears_previous_when_current(reg):
    seed(reg, "a", "b")
    old = files(reg, "obs")
    out = run(reg, ScriptedObservationProvider([ok()]))
    assert out.status == "SUCCESS" and out.cleared_previous and reg.current(src().source_id) == []
    assert files(reg, "obs") == [] and len(old) == 2


@pytest.mark.parametrize("script", [[ProviderUnavailable("x")], [ProviderUnsupported("x")], [RuntimeError("x")],
                                    [ObservationResponse(observations="bad")], [ObservationResponse(status="FAILED", reason="r")]])
def test_non_success_keeps_previous(reg, script):
    seed(reg, "keep")
    out = run(reg, ScriptedObservationProvider(script))
    assert out.status != "SUCCESS" and not out.cleared_previous
    assert [o["label"] for o in reg.current(src().source_id)] == ["keep"]


def test_late_response_does_not_clear_or_replace(reg):
    seed(reg, "current")
    t_old = reg.begin_request(src(), "full")          # 오래된 요청(보낸 뒤 응답 지연)
    t_new = reg.begin_request(src(), "full")          # 더 새 요청
    late_empty = run(reg, ScriptedObservationProvider([ok()]), ticket=t_old)
    assert late_empty.status == "STALE" and not late_empty.applied
    assert [o["label"] for o in reg.current(src().source_id)] == ["current"]
    assert reg.run(late_empty.run_id)["observation"]["provider_state"] == "SUCCESS"      # 기록만 남음
    late_full = run(reg, ScriptedObservationProvider([ok(cand("late"))]), ticket=t_old)
    assert late_full.status == "STALE"
    cur = run(reg, ScriptedObservationProvider([ok(cand("fresh"))]), ticket=t_new)
    assert cur.status == "SUCCESS" and [o["label"] for o in reg.current(src().source_id)] == ["fresh"]


def test_old_revision_response_is_stale_and_older_revision_cannot_begin(reg):
    t1 = reg.begin_request(src(rev=1), "full")
    reg.begin_request(src(rev=2), "full")
    assert run(reg, ScriptedObservationProvider([ok(cand("r1"))]), source=src(rev=1), ticket=t1).status == "STALE"
    with pytest.raises(ValueError):
        reg.begin_request(src(rev=1), "full")
    assert reg.current(src().source_id) == []


def test_scopes_are_independent(reg):
    t_a = reg.begin_request(src(), "region-a")
    t_b = reg.begin_request(src(), "region-b")
    run(reg, ScriptedObservationProvider([ok(cand("A"))]), ticket=t_a)
    run(reg, ScriptedObservationProvider([ok(cand("B"))]), ticket=t_b)
    assert [o["label"] for o in reg.current(src().source_id, "region-a")] == ["A"]
    run(reg, ScriptedObservationProvider([ok()]), ticket=reg.begin_request(src(), "region-b"))
    assert [o["label"] for o in reg.current(src().source_id, "region-a")] == ["A"]
    assert reg.current(src().source_id, "region-b") == []


# --- 재실행 중복 없음 ---
def test_rerun_does_not_accumulate(reg):
    for _ in range(3):
        run(reg, ScriptedObservationProvider([ok(cand("a"), cand("b"))]))
    assert len(reg.current(src().source_id)) == 2 and len(files(reg, "obs")) == 2


# --- 출처 기록 ---
def test_observation_provenance(reg):
    out = run(reg, ScriptedObservationProvider([ok(cand(location={"region": {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.4}, "time_s": 1.5}))]))
    o = reg.current(src().source_id)[0]
    assert o["source"] == {"source_id": src().source_id, "sha256": SHA, "revision": 0, "name": "part.png"}
    assert o["location"] == {"file": "part.png", "region": {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.4}, "time_s": 1.5}
    assert o["provider"]["model_ref"] == "qwen3-vl:8b-instruct@sha-abc" and o["run_ref"] == out.run_id
    run_rec = reg.run(out.run_id)
    assert run_rec["schema"] == "cont.run/1" and run_rec["outputs"]["observation_ids"] == out.observation_ids


def test_unknown_version_is_null_with_reason_not_guessed(reg):
    prov = ScriptedObservationProvider([ObservationResponse(observations=[cand()])], model="")
    run(reg, prov)
    p = reg.current(src().source_id)[0]["provider"]
    assert p["model_id"] is None and p["version"] is None and p["model_ref"] is None and p["model_ref_reason"]
    prov2 = ScriptedObservationProvider([ObservationResponse(observations=[cand()], model_id="m1")])
    run(reg, prov2)
    p = reg.current(src().source_id)[0]["provider"]
    assert p["model_ref"] is None and p["version_state"] == "unverified" and "latest" not in str(p["model_ref"])


def test_run_record_keys_match_run_info_contract(reg):
    rec = reg.run(run(reg, ScriptedObservationProvider([ok(cand())])).run_id)
    from cont.view.phys3d import run_info
    ref = run_info._base("model_interpretation", "llm", "success", parent=None, req=None, text="", scene={}, scope=None)
    assert set(ref) <= set(rec) and rec["schema"] == run_info.SCHEMA and rec["status"] in run_info.STATUSES and rec["kind"] in run_info.KINDS
    assert set(ref["outputs"]) <= set(rec["outputs"])


# --- 척도 ---
def test_no_absolute_scale_does_not_confirm_real_dimension(reg):
    run(reg, ScriptedObservationProvider([ok(cand("a", measurement={"value": 12.5, "unit": "mm"}),
                                             cand("b", measurement={"value": 12.5, "unit": "mm"}, scale_state="relative_only"),
                                             cand("c", measurement={"value": 0.4, "unit": "ratio"}, scale_state="relative_only"),
                                             cand("d", measurement={"value": 12.5, "unit": "mm"}, scale_state="absolute_reference", scale_reference="눈금자 30mm"))]))
    o = {x["label"]: x for x in reg.current(src().source_id)}
    assert [o[k]["real_dimension_confirmed"] for k in "abcd"] == [False, False, False, True]
    assert o["a"]["scale_state"] == "unknown" and "scale_note" in o["a"] and "scale_note" in o["b"] and "scale_note" not in o["c"]


# --- 실제 호출 어댑터는 기본 꺼짐 ---
class _Vision:
    name, model = "vis", "qwen3-vl:8b-instruct"

    def __init__(self, text):
        self.text, self.called = text, 0

    def describe(self, images, prompt, **opts):
        self.called += 1
        return VisionResponse(text=self.text, provider=self.name, model=self.model)


def test_describe_adapter_off_by_default(reg, monkeypatch):
    monkeypatch.delenv(ENABLE_ENV, raising=False)
    v = _Vision('{"observations": []}')
    out = run(reg, DescribeObservationAdapter(v))
    assert out.status == "UNAVAILABLE" and v.called == 0


def test_describe_adapter_enabled_parses_json_and_reports_only_model_id(reg, monkeypatch):
    monkeypatch.setenv(ENABLE_ENV, "1")
    v = _Vision('{"observations": [{"kind": "object", "label": "구멍", "region": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}}]}')
    out = run(reg, DescribeObservationAdapter(v))
    assert out.status == "SUCCESS" and v.called == 1
    o = reg.current(src().source_id)[0]
    assert o["location"]["region"]["w"] == 0.2 and o["provider"]["model_id"] == "qwen3-vl:8b-instruct" and o["provider"]["version"] is None
    bad = run(reg, DescribeObservationAdapter(_Vision("not json")))
    assert bad.status == "INVALID_RESPONSE" and len(reg.current(src().source_id)) == 1


# --- 보강(대표 지시): 최신 요청 판정·범위별 빈 성공·취소 ---
def test_only_latest_generation_is_current_even_if_older_arrives_last(reg):
    t1, t2, t3 = (reg.begin_request(src(), "full") for _ in range(3))
    assert (t1.generation, t2.generation, t3.generation) == (1, 2, 3)
    assert run(reg, ScriptedObservationProvider([ok(cand("g3"))]), ticket=t3).status == "SUCCESS"
    for t in (t1, t2):
        assert run(reg, ScriptedObservationProvider([ok(cand("old"))]), ticket=t).status == "STALE"
    assert [o["label"] for o in reg.current(src().source_id)] == ["g3"]


def test_empty_success_in_one_scope_does_not_clear_other_scope_or_other_source(reg):
    other = src(sid="art-aaaaaaaaaaaaaaaa")
    run(reg, ScriptedObservationProvider([ok(cand("A"))]), ticket=reg.begin_request(src(), "scope-a"))
    run(reg, ScriptedObservationProvider([ok(cand("B"))]), ticket=reg.begin_request(src(), "scope-b"))
    reg.observe(ScriptedObservationProvider([ok(cand("C"))]), IMG, other, reg.begin_request(other, "scope-a"))
    out = run(reg, ScriptedObservationProvider([ok()]), ticket=reg.begin_request(src(), "scope-a"))
    assert out.cleared_previous and reg.current(src().source_id, "scope-a") == []
    assert [o["label"] for o in reg.current(src().source_id, "scope-b")] == ["B"]
    assert [o["label"] for o in reg.current(other.source_id, "scope-a")] == ["C"]


def test_cancelled_request_late_result_registers_and_clears_nothing(reg):
    seed(reg, "keep")
    t = reg.begin_request(src(), "full")
    assert reg.cancel_request(t) is True
    late_full = run(reg, ScriptedObservationProvider([ok(cand("late"))]), ticket=t)
    late_empty = run(reg, ScriptedObservationProvider([ok()]), ticket=t)
    for o in (late_full, late_empty):
        assert o.status == "STALE" and o.reason == "cancelled_request" and not o.applied and not o.cleared_previous
    assert [x["label"] for x in reg.current(src().source_id)] == ["keep"]
    assert reg.run(late_empty.run_id)["observation"]["provider_state"] == "SUCCESS"
    # 취소는 다음 요청에 영향을 주지 않는다
    assert run(reg, ScriptedObservationProvider([ok(cand("next"))])).status == "SUCCESS"
    assert [x["label"] for x in reg.current(src().source_id)] == ["next"]

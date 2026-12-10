"""GEN-1(gen1_design) 개발용 연결 — ConT 쪽 어댑터의 소비자 계약 시험. 테스트용 응답 서비스 위에서 확인하며 실제 엔진 증거가 아니다."""
from __future__ import annotations

import json

import pytest

from cont.dialogue import s8_gen1 as g
from cont.dialogue.s8_link import S8Error
from gen1_fake import FakeGen1

INP = {"spec": {"a": 1}, "goals": [], "assumptions": [], "variations": [], "k": 5, "seed": 1, "objective": None, "modify": None}


def _runner(tmp_path, srv):
    return g.Gen1Runner(g.Gen1Client(srv.url, timeout=5), g.Gen1Store(tmp_path, "prj-t"), poll_s=0.01, max_wait_s=5, identity={"cont_build": "test"})


@pytest.fixture()
def srv():
    s = FakeGen1()
    yield s
    s.close()


def test_candidate_table_keeps_raw_values_and_auto_selection_and_marks_invalid_as_diagnostic(tmp_path, srv):
    r = _runner(tmp_path, srv)
    b = r.start(INP)
    assert b["status"] == "succeeded" and b["integrity"] == "ok"
    rows = g.candidate_table({"candidates": b["candidates"], "summary": b["summary"]})
    by = {x["candidate_id"]: x for x in rows}
    assert by["cand-A"]["selected"] and not by["cand-B"]["selected"] and by["cand-B"]["violations"] == ["max_temp"]
    assert by["cand-X"]["diagnostic_only"] and not by["cand-X"]["selected"]
    assert b["summary"]["selection_candidate_id"] == "cand-A"
    assert b["connection"]["registered_release"] is False and b["connection"]["formal_acceptance"] is False   # connection 원문 보존
    assert b.get("release") is None and "code_sha256" not in b                                                   # null을 검증됨·값으로 바꾸지 않는다


def test_modify_creates_new_run_keeps_parent_unchanged_and_lineage_key_is_not_candidate_id_alone(tmp_path, srv):
    r = _runner(tmp_path, srv)
    parent = r.start(INP)
    before = (tmp_path / g.DIR / f"{parent['record_id']}.json").read_bytes()
    child = r.start({**INP, "modify": {"path": "spec.a", "value": 2.0, "unit": "m"}}, parent_record_id=parent["record_id"], base_candidate_id="cand-A")
    assert child["engine_run_id"] != parent["engine_run_id"] and child["parent_engine_run_id"] == parent["engine_run_id"]
    assert child["summary"]["modification"]["new"] == 2.0 and child["summary"]["modification"]["field_recompute"] == "full"
    assert (tmp_path / g.DIR / f"{parent['record_id']}.json").read_bytes() == before              # 부모 불변
    assert r.reopen(parent["record_id"])["state"] == "ok"
    ids = {(x["engine_run_id"], x["parent_engine_run_id"], "cand-A") for x in (parent, child)}
    assert len(ids) == 2                                                                           # 같은 candidate_id라도 계보 키는 다르다


def test_selection_mismatch_is_shown_as_400_without_creating_a_run_record(tmp_path, srv):
    r = _runner(tmp_path, srv)
    parent = r.start(INP)
    n = len(r.store.list())
    with pytest.raises(S8Error) as e:
        r.start({**INP, "modify": {"path": "spec.a", "value": 2.0, "unit": "m"}}, parent_record_id=parent["record_id"], base_candidate_id="cand-B")
    assert e.value.http == 400 and e.value.code == "gen1_selection_mismatch"
    assert len(r.store.list()) == n


def test_reopen_reads_only_saved_files_and_makes_no_engine_call(tmp_path, srv):
    r = _runner(tmp_path, srv)
    b = r.start(INP)
    calls, reqs = len(r.store.calls()), len(srv.requests)
    r2 = _runner(tmp_path, srv)                                                                    # 새 프로세스처럼 새 러너·새 클라이언트
    got = r2.reopen(b["record_id"])
    assert got["state"] == "ok" and got["body"]["engine_run_id"] == b["engine_run_id"] and got["body"]["provenance"] == b["provenance"]
    assert len(r2.store.calls()) == calls and len(srv.requests) == reqs                            # 엔진 호출 0회


def test_artifacts_are_saved_byte_exact_and_a_tampered_copy_is_not_shown_as_a_result(tmp_path, srv):
    r = _runner(tmp_path, srv)
    b = r.start(INP)
    assert {a["name"] for a in b["artifact_manifest"]} >= {"candidates.json", "field.csv", "run_record.json"}
    f = tmp_path / g.DIR / f"{b['record_id']}.artifacts" / "field.csv"
    assert g.sha256_bytes(f.read_bytes()) == next(a["sha256"] for a in b["artifact_manifest"] if a["name"] == "field.csv")
    f.write_bytes(f.read_bytes() + b"1,999\n")                                                     # 격리 사본 손상
    got = r.reopen(b["record_id"])
    assert got["state"] == "artifact_tampered" and "body" not in got


def test_record_tamper_is_detected(tmp_path, srv):
    r = _runner(tmp_path, srv)
    b = r.start(INP)
    p = tmp_path / g.DIR / f"{b['record_id']}.json"
    doc = json.loads(p.read_text(encoding="utf-8"))
    doc["body"]["summary"]["selection_candidate_id"] = "cand-B"
    p.write_text(json.dumps(doc), encoding="utf-8")
    assert r.reopen(b["record_id"])["state"] == "tampered"


def test_server_artifact_hash_mismatch_500_is_an_integrity_error_with_no_numbers(tmp_path):
    s = FakeGen1(hash_mismatch_500=True)
    try:
        b = _runner(tmp_path, s).start(INP)
        assert b["integrity"] == "error:artifact_hash_mismatch" and "summary" not in b and "candidates" not in b
    finally:
        s.close()


def test_bytes_that_differ_from_the_announced_sha_are_rejected(tmp_path):
    s = FakeGen1(corrupt_artifact="field.csv")
    try:
        b = _runner(tmp_path, s).start(INP)
        assert b["integrity"] == "artifact_mismatch" and b["artifact_problems"][0]["name"] == "field.csv" and "candidates" not in b
    finally:
        s.close()


def test_all_candidates_violating_gives_no_selection_and_no_field_artifacts(tmp_path):
    s = FakeGen1(all_violating=True)
    try:
        b = _runner(tmp_path, s).start(INP)
        names = {a["name"] for a in b["artifact_manifest"]}
        assert g.display_status(b)["kind"] == "no_selection" and not g.can_modify(b)
        assert b["summary"]["selection_candidate_id"] is None and "field.csv" not in names and "temperature.svg" not in names
        assert not any(x["selected"] for x in g.candidate_table({"candidates": b["candidates"], "summary": b["summary"]}))
    finally:
        s.close()


def test_cancel_timeout_and_failure_are_labelled_differently():
    assert g.display_status({"status": "cancelled"})["label"] == "취소됨(결과 폐기)"
    assert "멈춘 것이 아니라" in g.display_status({"status": "cancelled"})["note"]
    t = g.display_status({"status": "failed", "reason": "timeout"})
    assert t["kind"] == "timeout" and "timeout_s" in t["note"]
    assert g.display_status({"status": "failed", "reason": "execution_error: x"})["kind"] == "failed"


def test_modify_action_only_for_verified_selected_unmodified_runs(tmp_path, srv):
    r = _runner(tmp_path, srv)
    parent = r.start(INP)
    child = r.start({**INP, "modify": {"path": "spec.a", "value": 2.0, "unit": "m"}}, parent_record_id=parent["record_id"], base_candidate_id="cand-A")
    assert g.can_modify(parent) and not g.can_modify(child)                      # 연쇄 수정 없음
    assert not g.can_modify({**parent, "integrity": "artifact_mismatch"})

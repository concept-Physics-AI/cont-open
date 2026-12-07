"""엔진(S8) 개발용 연결 — ConT 쪽: 입력 검사 → 실행 → 상태 → 결과 검증 → 프로젝트 저장 → 재시작 뒤 재읽기(S8 호출 0) → 명시적 재계산.

S8 응답은 테스트용 응답 서비스(tests/s8_fake.py, 테스트 모드)다. 이 시험은 ConT 쪽 연결 동작을 확인하며, 실제 S8 엔진 실행 증거가 아니다.
"""
from __future__ import annotations

import copy
import hashlib
import http.client
import json
import os
import threading
import time
from pathlib import Path

import pytest

from cont.dialogue import s8_link as sl, studio_chat as sc
from cont.dialogue.serve_studio import make_server
from s8_fake import FakeS8
from cont_models.llm.base import LLMResponse

INP = {"area_m2": 1e-4, "flux_w_m2": 1e5, "t_bottom_k": 280.0, "r_area": 1e-5,
       "layers": [{"material_id": "Al6061-T6", "thickness_m": 5e-4, "k": 153.17}, {"material_id": "SS304", "thickness_m": 5e-4, "k": 14.91}]}


class NoLLM:
    name = model = "none"

    def complete(self, messages, **o):
        return LLMResponse("{}", "none", "none")


class NoGen:
    name = "none"
    real = False

    def generate(self, *a, **k):
        raise AssertionError("이미지 생성이 호출되면 안 됩니다")


@pytest.fixture
def fake():
    f = FakeS8()
    yield f
    f.stop()


def serve(root, url):
    srv = make_server(sc.StudioSession(NoLLM(), root=root, generator=NoGen()), 0, s8_url=url)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def call(port, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
    r = c.getresponse()
    return r.status, json.loads(r.read())


def wait_done(port, rid, want=("succeeded", "failed", "cancelled", "interrupted"), t=15):
    end = time.time() + t
    while time.time() < end:
        st, b = call(port, "GET", f"/api/s8/run/{rid}")
        if st == 200 and b["status"] in want:
            return b
        time.sleep(0.05)
    raise AssertionError("기다리는 상태가 되지 않았습니다: " + str(b if st == 200 else st))


def tree(root: Path):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def test_not_configured_is_stated_and_nothing_is_called(tmp_path):
    srv, port = serve(tmp_path, "")
    try:
        assert call(port, "GET", "/api/s8/config")[1]["configured"] is False
        st, out = call(port, "POST", "/api/s8/run", {"input": INP})
        assert st == 503 and out["code"] == "not_configured"
        assert call(port, "GET", "/api/s8/runs")[1]["runs"] == []
    finally:
        srv.shutdown()


def test_input_is_validated_without_defaults_and_never_converts_units(tmp_path, fake):
    srv, port = serve(tmp_path, fake.url)
    try:
        bad = copy.deepcopy(INP)
        bad["layers"][0].pop("k")
        st, out = call(port, "POST", "/api/s8/check", {"input": bad})
        assert out["ok"] is False and out["stage"] == "cont_input" and any("layers[0]" in r for r in out["reasons"])
        three = copy.deepcopy(INP)
        three["layers"].append(three["layers"][0])
        assert call(port, "POST", "/api/s8/check", {"input": three})[1]["ok"] is False
        for k in ("area_m2", "flux_w_m2", "t_bottom_k"):
            miss = {x: v for x, v in INP.items() if x != k}
            assert call(port, "POST", "/api/s8/check", {"input": miss})[1]["ok"] is False                # 빠진 값을 기본값으로 채우지 않는다
        assert fake.requests == []                                                                       # ConT 검사에서 걸러진 입력은 S8을 부르지 않는다
        ok = call(port, "POST", "/api/s8/check", {"input": INP})[1]
        assert ok["ok"] is True and ok["release"] == "DI-08@0.2.0" and fake.call_count("POST", "/check") == 1 and fake.run_file_count() == 0    # 검사는 실행하지 않는다
    finally:
        srv.shutdown()


def test_s8_rejection_is_shown_with_its_reason_and_creates_no_run(tmp_path, fake, monkeypatch):
    monkeypatch.setattr(sl, "RELEASE", "DI-99@9.9.9")
    srv, port = serve(tmp_path, fake.url)
    try:
        out = call(port, "POST", "/api/s8/check", {"input": INP})[1]
        assert out["ok"] is False and out["stage"] == "s8_check" and out["error"]["code"] == "unknown_release" and out["error"]["http"] == 400
        assert fake.run_file_count() == 0
    finally:
        srv.shutdown()


def test_run_save_restart_reread_with_zero_s8_calls_and_explicit_recalculation(tmp_path, fake, monkeypatch):
    monkeypatch.setenv("CONT_S8_TOKEN_ENV", "CONT_TEST_S8_TOKEN")
    monkeypatch.setenv("CONT_TEST_S8_TOKEN", "SECRET-TOKEN-VALUE-123")
    srv, port = serve(tmp_path, fake.url)
    try:
        st, out = call(port, "POST", "/api/s8/run", {"input": INP})
        assert st == 202 and out["record_id"] == "s8r-001" and out["mode"] == "new_run" and out["caller_ref"].endswith("/rev/1")
        b = wait_done(port, "s8r-001")
        assert b["status"] == "succeeded" and b["unit"] == "K" and b["coord_unit"] == "m" and len(b["coords"]) == len(b["values"]) == 34
        assert b["release"] == "DI-08@0.2.0" and b["code_sha256"].startswith("94a01c2d") and b["input_sha256"] and b["artifact"]["sha256"] and b["run_id"].startswith("r")
        assert b["validation"] == {"manufacturing_validated": False, "trained_model": False, "human_approval_required": True}
        assert b["caller_ref"] == f"project/{b['project_id']}/rev/1" and b["idempotency_key"].startswith("cont-") and b["superseded"] is False
        rq = b["request"]                                                       # S8에 실제로 보낸 요청 본문이 저장되고 해시와 맞아야 한다
        assert b["request_sha256"] == sl._digest(rq) and rq["idempotency_key"] == b["idempotency_key"] and rq["caller_ref"] == b["caller_ref"]
        sp = rq["spec"]
        assert sp["interfaces"][0]["params"]["R_area"]["unknown"] is True and [u["name"] for u in sp["unknowns"]] == ["R_area"]
        assert rq["r_area"]["value"] == INP["r_area"] and sp["observations"] == []
        assert fake.call_count("POST", "/runs") == 1 and fake.call_count("GET", "/runs/") >= 2           # 실행 1회, 상태·결과 읽기
        calls_run = call(port, "GET", "/api/s8/calls")[1]
        assert calls_run["count"] == fake.call_count() and {c["purpose"] for c in calls_run["calls"]} >= {"submit", "status", "result"}
        first_values = list(b["values"])
        before_files, before_runs, before_calls = tree(tmp_path), fake.run_file_count(), fake.call_count()
        srv.shutdown()
        srv.server_close()
        # ---- ConT 서버 재시작(새 서버·새 세션 객체) → 프로젝트 다시 열기 → 저장된 결과만 표시 ----
        srv2, port2 = serve(tmp_path, fake.url)
        try:
            runs = call(port2, "GET", "/api/s8/runs")[1]["runs"]
            assert [r["record_id"] for r in runs] == ["s8r-001"] and runs[0]["status"] == "succeeded"
            b2 = call(port2, "GET", "/api/s8/run/s8r-001")[1]
            assert b2["values"] == first_values and b2["source"] == "saved_result" and b2["run_id"] == b["run_id"]
            assert fake.call_count() == before_calls and fake.run_file_count() == before_runs                 # 재읽기에서 S8 호출 0회, 새 실행 파일 0개
            assert tree(tmp_path) == before_files                                                             # 읽기는 저장 내용을 바꾸지 않는다
            assert call(port2, "GET", "/api/s8/calls")[1]["count"] == calls_run["count"]                      # 호출 기록도 늘지 않는다
            # ---- 사용자가 '다시 계산'을 선택: 새 키·새 run_id·새 개정, 이전 결과는 그대로 ----
            old_sha = hashlib.sha256((tmp_path / "s8_runs" / "s8r-001.json").read_bytes()).hexdigest()
            st, out = call(port2, "POST", "/api/s8/run", {"input": INP, "rerun_of": "s8r-001"})
            assert st == 202 and out["record_id"] == "s8r-002" and out["mode"] == "recalculation"
            c = wait_done(port2, "s8r-002")
            assert c["status"] == "succeeded" and c["run_id"] != b["run_id"] and c["idempotency_key"] != b["idempotency_key"] and c["rerun_of"] == "s8r-001" and c["caller_ref"].endswith("/rev/2")
            assert fake.run_file_count() == before_runs + 1
            assert hashlib.sha256((tmp_path / "s8_runs" / "s8r-001.json").read_bytes()).hexdigest() == old_sha     # 이전 결과 불변
        finally:
            srv2.shutdown()
    finally:
        pass
    blob = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "s8_runs").glob("*"))
    assert "SECRET-TOKEN-VALUE-123" not in blob                                                               # 토큰 값은 어디에도 남지 않는다


def test_same_key_resend_after_429_reuses_key_and_makes_one_run(tmp_path, fake):
    fake.reject_next_429 = 1
    srv, port = serve(tmp_path, fake.url)
    try:
        call(port, "POST", "/api/s8/run", {"input": INP})
        b = wait_done(port, "s8r-001")
        assert b["status"] == "succeeded" and fake.call_count("POST", "/runs") == 2 and len(fake.keys) == 1 and len(fake.runs) == 1
    finally:
        srv.shutdown()


def test_late_result_of_older_revision_never_becomes_current(tmp_path, fake):
    fake.hold = True
    srv, port = serve(tmp_path, fake.url)
    try:
        call(port, "POST", "/api/s8/run", {"input": INP})
        deadline = time.time() + 10
        while time.time() < deadline and call(port, "GET", "/api/s8/run/s8r-001")[1].get("run_id") is None:
            time.sleep(0.05)
        inp2 = copy.deepcopy(INP)
        inp2["flux_w_m2"] = 2e5
        call(port, "POST", "/api/s8/run", {"input": inp2})
        deadline = time.time() + 10
        while time.time() < deadline and call(port, "GET", "/api/s8/run/s8r-002")[1].get("run_id") is None:
            time.sleep(0.05)
        assert call(port, "GET", "/api/s8/run/s8r-001")[1]["superseded"] is True                         # 새 개정이 시작되면 이전 실행은 현재가 되지 못한다
        fake.release()
        b1, b2 = wait_done(port, "s8r-001"), wait_done(port, "s8r-002")
        assert b1["superseded"] is True and any(h["event"] == "late_result_not_current" for h in b1["history"])
        assert b2["superseded"] is False and b2["values"] != b1["values"]
    finally:
        srv.shutdown()


def test_unfinished_run_after_restart_is_shown_as_interrupted_not_running(tmp_path, fake):
    fake.hold = True
    srv, port = serve(tmp_path, fake.url)
    try:
        call(port, "POST", "/api/s8/run", {"input": INP})
        deadline = time.time() + 10
        while time.time() < deadline and call(port, "GET", "/api/s8/run/s8r-001")[1].get("run_id") is None:
            time.sleep(0.05)
        assert call(port, "GET", "/api/s8/run/s8r-001")[1]["status"] == "running"
    finally:
        srv.shutdown()
        srv.server_close()
    srv2, port2 = serve(tmp_path, fake.url)
    try:
        n = fake.call_count()
        b = call(port2, "GET", "/api/s8/run/s8r-001")[1]
        assert b["status"] == "interrupted" and "values" not in b and fake.call_count() == n          # 재시작 뒤 읽기는 S8을 부르지 않고 끝난 것으로 위장하지 않는다
    finally:
        srv2.shutdown()


@pytest.mark.parametrize("flag,reason", [("mismatch_caller", "caller_ref_mismatch"), ("bad_hash", "result_verification_failed")])
def test_unverifiable_response_is_never_shown_as_a_normal_result(tmp_path, fake, flag, reason):
    srv, port = serve(tmp_path, fake.url)
    try:
        call(port, "POST", "/api/s8/run", {"input": INP})
        good = wait_done(port, "s8r-001")
        assert good["status"] == "succeeded"
        setattr(fake, flag, True)
        call(port, "POST", "/api/s8/run", {"input": INP, "rerun_of": "s8r-001"})
        bad = wait_done(port, "s8r-002")
        assert bad["status"] == "failed" and bad["reason"] == reason and "values" not in bad and "coords" not in bad
        assert call(port, "GET", "/api/s8/run/s8r-001")[1]["values"] == good["values"]               # 성공한 이전 결과는 그대로
    finally:
        srv.shutdown()


def test_s8_failure_and_unreachable_keep_previous_success_and_are_distinct(tmp_path, fake):
    srv, port = serve(tmp_path, fake.url)
    try:
        call(port, "POST", "/api/s8/run", {"input": INP})
        good = wait_done(port, "s8r-001")
        fake.fail_reason = "timeout"
        call(port, "POST", "/api/s8/run", {"input": INP, "rerun_of": "s8r-001"})
        f1 = wait_done(port, "s8r-002")
        assert f1["status"] == "failed" and f1["reason"] == "timeout" and "values" not in f1
        fake.stop()
        call(port, "POST", "/api/s8/run", {"input": INP, "rerun_of": "s8r-001"})
        f2 = wait_done(port, "s8r-003")
        assert f2["status"] == "failed" and f2["reason"] == "unreachable" and f2["error"]["code"] == "unreachable"
        assert call(port, "GET", "/api/s8/run/s8r-001")[1]["values"] == good["values"]
        statuses = {r["record_id"]: r["status"] for r in call(port, "GET", "/api/s8/runs")[1]["runs"]}
        assert statuses == {"s8r-001": "succeeded", "s8r-002": "failed", "s8r-003": "failed"}         # 성공한 이전 결과와 실패한 최신 실행을 따로 보존
    finally:
        srv.shutdown()


def test_tampered_saved_record_is_not_shown_as_a_result(tmp_path, fake):
    srv, port = serve(tmp_path, fake.url)
    try:
        call(port, "POST", "/api/s8/run", {"input": INP})
        wait_done(port, "s8r-001")
        p = tmp_path / "s8_runs" / "s8r-001.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        d["body"]["values"][3] += 1.0
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        st, out = call(port, "GET", "/api/s8/run/s8r-001")
        assert st == 409 and out["state"] == "tampered" and "values" not in out
        assert call(port, "GET", "/api/s8/runs")[1]["runs"][0]["state"] == "tampered"
    finally:
        srv.shutdown()


def test_cancel_marks_cancelled_and_late_result_is_not_attached(tmp_path, fake):
    fake.hold = True
    srv, port = serve(tmp_path, fake.url)
    try:
        call(port, "POST", "/api/s8/run", {"input": INP})
        deadline = time.time() + 10
        while time.time() < deadline and call(port, "GET", "/api/s8/run/s8r-001")[1].get("run_id") is None:
            time.sleep(0.05)
        assert call(port, "POST", "/api/s8/run/s8r-001/cancel", {})[0] == 200
        b = wait_done(port, "s8r-001")
        assert b["status"] == "cancelled" and "values" not in b
        assert call(port, "POST", "/api/s8/run/s8r-001/cancel", {})[0] == 409
    finally:
        srv.shutdown()


def test_unsaved_session_cannot_store_engine_results(fake):
    srv = make_server(sc.StudioSession(NoLLM(), root=None, generator=NoGen()), 0, s8_url=fake.url)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        st, out = call(srv.server_address[1], "POST", "/api/s8/run", {"input": INP})
        assert st == 400 and "저장 폴더" in out["error"] and fake.requests == []
    finally:
        srv.shutdown()

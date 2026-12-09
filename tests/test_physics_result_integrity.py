"""결과 파일 무결성(C03): 저장 때 파일 해시와 요약 묶음을 기록하고, 열람 때 어긋나면 열지 않는다. 해시가 없던 때의 결과는 열리되 검증됐다고 표시하지 않는다."""
from __future__ import annotations

import json

import pytest

from cont.view.phys3d import gen_review as gr
from cont.view.phys3d import gen_target as gt
from test_physics_review import env  # noqa: F401  (fixture)
from test_physics_review_state_race import PROJECT, _Proc, _run, _setup

OUT = {"ok": True, "grid": {"v": [1.0, 2.0]}, "summary": {"vm_max_MPa": 12.5}, "equilibrium": {"ok": True}, "mesh": {"n": 3}, "reference": {"k": 1}, "engine": {"name": "t"}}


def _done(env, monkeypatch):
    base, tid, rid, run_id, prep = _setup(env, monkeypatch)
    monkeypatch.setattr(gr.subprocess, "Popen", lambda *a, **k: _Proc({}, dict(OUT)))
    with gt.project_scope(PROJECT):
        gr._execute_inner(tid, run_id, prep)
    r = _run(tid, run_id)
    assert r["state"] == "done" and r["result_sha256"], r
    return tid, r


def _open(tid, r):
    with gt.project_scope(PROJECT):
        return gt.result(tid, r["result_id"])


def test_saved_result_is_verified_on_open(env, monkeypatch):
    tid, r = _done(env, monkeypatch)
    assert _open(tid, r)["integrity"] == "verified"


def test_tampered_result_file_is_refused(env, monkeypatch):
    tid, r = _done(env, monkeypatch)
    with gt.project_scope(PROJECT):
        p = gt.root() / r["result_file"]
    p.write_bytes(p.read_bytes().replace(b"2.0", b"9.0"))
    with pytest.raises(gt.TargetError, match="저장 당시와 다릅니다"):
        _open(tid, r)


def test_summary_ledger_that_differs_from_the_file_is_refused(env, monkeypatch):
    tid, r = _done(env, monkeypatch)

    def f(rec):
        next(x for x in rec["runs"] if x["run_id"] == r["run_id"])["summary"]["vm_max_MPa"] = 1.0
    with gt.project_scope(PROJECT):
        gt._mutate(tid, f)
    r2 = _run(tid, r["run_id"])
    with pytest.raises(gt.TargetError, match="요약과 결과 파일"):
        _open(tid, r2)


def test_legacy_result_without_hash_opens_but_is_not_marked_verified(env, monkeypatch):
    tid, r = _done(env, monkeypatch)
    def f(rec):
        next(x for x in rec["runs"] if x["run_id"] == r["run_id"]).pop("result_sha256")
    with gt.project_scope(PROJECT):
        gt._mutate(tid, f)
        p = gt.root() / r["result_file"]
    before = p.read_bytes()
    out = _open(tid, _run(tid, r["run_id"]))
    assert out["integrity"] == "unverified_legacy" and p.read_bytes() == before        # 열람이 파일을 바꾸지 않는다


def test_reused_run_keeps_the_hash_of_the_shared_file(env, monkeypatch):
    tid, r = _done(env, monkeypatch)
    with gt.project_scope(PROJECT):
        again = gr.calc_start(tid, r["review_id"], {}, "req-again-2")
    assert again["run"]["reused_from"] == r["run_id"] and again["run"]["result_sha256"] == r["result_sha256"]

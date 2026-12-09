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


def _corrupt(tid, r):
    with gt.project_scope(PROJECT):
        p = gt.root() / r["result_file"]
    p.write_bytes(p.read_bytes().replace(b"2.0", b"9.0"))


@pytest.mark.parametrize("how", ["changed", "missing"])
def test_calc_after_a_damaged_result_computes_again_instead_of_reusing_it(env, monkeypatch, how):
    """화면이 '[계산]으로 새로 계산하세요'라고 안내하는 근거: 파일이 열리지 않는 결과는 같은 입력이어도 재사용하지 않고 새로 계산해 열 수 있는 결과로 바꾼다."""
    tid, r = _done(env, monkeypatch)
    with gt.project_scope(PROJECT):
        p = gt.root() / r["result_file"]
    if how == "changed":
        _corrupt(tid, r)
    else:
        p.unlink()
    with pytest.raises(gt.ResultUnavailable):
        _open(tid, r)
    captured = {}
    monkeypatch.setattr(gr, "_execute", lambda *a, **k: captured.setdefault("args", a))
    with gt.project_scope(PROJECT):
        again = gr.calc_start(tid, r["review_id"], {}, "req-after-damage")
    assert again["started"] is True and "reused_from" not in again["run"], again["run"]      # 손상된 결과를 새 계산처럼 다시 내주지 않는다
    new_id = again["run"]["run_id"]
    monkeypatch.setattr(gr.subprocess, "Popen", lambda *a, **k: _Proc({}, dict(OUT)))
    with gt.project_scope(PROJECT):
        gr._execute_inner(tid, new_id, captured["args"][2])
    new = _run(tid, new_id)
    assert new["state"] == "done" and new["result_id"] == r["result_id"] and new["result_sha256"]
    got = _open(tid, r)                                                           # 같은 결과 ID가 이제 열린다(최신의 온전한 기록)
    assert got["integrity"] == "verified" and got["run"]["run_id"] == new_id


def test_calc_reuses_an_intact_result(env, monkeypatch):
    tid, r = _done(env, monkeypatch)
    with gt.project_scope(PROJECT):
        again = gr.calc_start(tid, r["review_id"], {}, "req-intact")
    assert again["started"] is False and again["run"]["reused_from"] == r["run_id"]

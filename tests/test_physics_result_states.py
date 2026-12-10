"""결과 열람 불가 상태의 서버 계약(후보 A): 없음·읽을 수 없음·바뀜·기록 불일치는 서로 다른 코드로, 정상 열람은 integrity와 함께 돌려준다. 복구 불가는 이유 분류와 함께 interrupted로 남는다."""
from __future__ import annotations

import pytest

from cont.view.phys3d import gen_review as gr
from cont.view.phys3d import gen_target as gt
from test_physics_result_integrity import _done, _open  # noqa: F401
from test_physics_result_recovery import _crash_after_result_file
from test_physics_review import env, get  # noqa: F401  (fixture)
from test_physics_review_state_race import PROJECT, _run

P = PROJECT


def _path(tid, r):
    with gt.project_scope(P):
        return gt.root() / r["result_file"]


def test_http_ok_returns_integrity_verified(env, monkeypatch):
    base = env[0]
    tid, r = _done(env, monkeypatch)
    st, j = get(base, f"/api/target/result?id={tid}&result={r['result_id']}&project={P}")
    assert st == 200 and j["integrity"] == "verified"


def test_http_missing_file_is_422_missing_and_not_a_404(env, monkeypatch):
    base = env[0]
    tid, r = _done(env, monkeypatch)
    _path(tid, r).unlink()
    st, j = get(base, f"/api/target/result?id={tid}&result={r['result_id']}&project={P}")
    assert st == 422 and j["result_unavailable"] is True and j["code"] == "missing" and "field" not in j


def test_http_changed_file_is_422_changed(env, monkeypatch):
    base = env[0]
    tid, r = _done(env, monkeypatch)
    p = _path(tid, r)
    p.write_bytes(p.read_bytes().replace(b"2.0", b"9.0"))
    st, j = get(base, f"/api/target/result?id={tid}&result={r['result_id']}&project={P}")
    assert st == 422 and j["code"] == "changed"


def test_http_unparsable_legacy_file_is_422_unreadable(env, monkeypatch):
    base = env[0]
    tid, r = _done(env, monkeypatch)

    def f(rec):
        next(x for x in rec["runs"] if x["run_id"] == r["run_id"]).pop("result_sha256")
    with gt.project_scope(P):
        gt._mutate(tid, f)
    _path(tid, r).write_bytes(b"{not json")
    st, j = get(base, f"/api/target/result?id={tid}&result={r['result_id']}&project={P}")
    assert st == 422 and j["code"] == "unreadable"


def test_http_legacy_file_without_hash_opens_as_unverified_legacy(env, monkeypatch):
    base = env[0]
    tid, r = _done(env, monkeypatch)

    def f(rec):
        next(x for x in rec["runs"] if x["run_id"] == r["run_id"]).pop("result_sha256")
    with gt.project_scope(P):
        gt._mutate(tid, f)
    st, j = get(base, f"/api/target/result?id={tid}&result={r['result_id']}&project={P}")
    assert st == 200 and j["integrity"] == "unverified_legacy"


def test_recovery_refusal_carries_a_classified_reason_and_never_recalculates(env, monkeypatch):
    tid, run_id = _crash_after_result_file(env, monkeypatch)
    with gt.project_scope(P):
        p = next(gt.root().glob(f"{tid}.res-*.result.json"))
    p.write_bytes(p.read_bytes().replace(b"2.0", b"9.0"))
    monkeypatch.setattr(gr.subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("솔버 호출")))
    with gt.project_scope(P):
        gr.reconcile(tid)
        r = _run(tid, run_id)
    assert r["state"] == "interrupted" and r["recover_failed"] == "file_changed" and "복구하지 못했습니다" in r["reason"] and "자동으로 다시 계산하지 않습니다" in r["reason"]


def test_recovered_run_is_marked_recovered(env, monkeypatch):
    tid, run_id = _crash_after_result_file(env, monkeypatch)
    with gt.project_scope(P):
        gr.reconcile(tid)
        r = _run(tid, run_id)
    assert r["state"] == "done" and r["recovered"] is True and r.get("recover_failed") is None

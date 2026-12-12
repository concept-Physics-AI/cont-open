"""MP-22 공유 재료(API): 만들기·변경 모두 '영향 미리보기 → 적용(또는 취소)'. A/B는 공유 재료, C는 독립. 미리보기는 저장하지 않고, 적용은 A/B만 '다시 계산 필요'로 바꾸며 계산을 시작하지 않는다."""
from __future__ import annotations

import os
import pathlib

from cont.view.phys3d import gen_review as gr
from cont.view.phys3d import gen_target as gt
from test_physics_result_integrity import OUT
from test_physics_review import _faces, _mk, _target, env, get, post  # noqa: F401  (fixtures)
from test_physics_review_state_race import _Proc

P = "proj-a"
COND = {"material": "steel", "load_n": 3000, "load_face": "edge.x1"}


def _file(tid):
    return next(pathlib.Path(os.environ["CONT_PHYS3D_DATA"]).rglob(f"{tid}.json"))


def _mkrev(env):
    base, prov, f = env
    t = _target(base, f, P)
    tid, by = t["target_id"], _faces(t)
    ids = {}
    for n in "ABC":
        ids[n] = _mk(base, tid, by["hole.1"], n)["review_id"]
        st, r = post(base, {"action": "review_conditions", "id": tid, "project": P, "review_id": ids[n], "params": COND})
        assert st == 200, r
    return base, tid, ids


def _setup(env, mat="steel"):
    base, tid, ids = _mkrev(env)
    body = {"id": tid, "project": P, "review_ids": [ids["A"], ids["B"]], "params": {"material": mat}}
    st, pv = post(base, {**body, "action": "shared_create_preview"})
    assert st == 200 and pv["writes"] == 0, pv
    st, s = post(base, {**body, "action": "shared_create", "name": "공유 재료", "plan_fp": pv["plan_fp"]})
    assert st == 200, s
    return base, tid, ids, s["shared"]


def _reviews(base, tid):
    return {r["review_id"]: r for r in get(base, f"/api/target?id={tid}&project={P}")[1]["reviews"]}


def _pv(base, tid, sh, mat):
    st, out = post(base, {"action": "shared_preview", "id": tid, "project": P, "shared_id": sh["id"], "params": {"material": mat}})
    assert st == 200, out
    return out


def _apply(base, tid, sh, mat, fp, rev=None):
    return post(base, {"action": "shared_apply", "id": tid, "project": P, "shared_id": sh["id"], "shared_rev": sh["rev"] if rev is None else rev, "params": {"material": mat}, "plan_fp": fp})


def test_creation_needs_a_preview_and_changes_nothing_before_confirm(env):
    base, tid, ids = _mkrev(env)
    before = _file(tid).read_bytes()
    body = {"id": tid, "project": P, "review_ids": [ids["A"], ids["B"]], "params": {"material": "copper"}}
    st, pv = post(base, {**body, "action": "shared_create_preview"})
    assert st == 200 and {a["review_id"] for a in pv["impact"]["affected"]} == {ids["A"], ids["B"]} and _file(tid).read_bytes() == before
    st, out = post(base, {**body, "action": "shared_create", "plan_fp": "0" * 16})              # 미리보기에서 본 영향과 다르면 만들지 않는다
    assert st == 409 and out["plan_changed"] is True and _file(tid).read_bytes() == before
    st, out = post(base, {**body, "action": "shared_create"})                                    # 미리보기 없이 만들 수 없다
    assert st == 409 and _file(tid).read_bytes() == before


def test_creation_rejects_bad_members_and_non_material_keys(env):
    base, tid, ids = _mkrev(env)
    for review_ids, why in (([ids["A"], ids["A"]], "두 번"), ([ids["A"]], "둘 이상"), ([ids["A"], "rvw-nope"], "없는 검토")):
        st, out = post(base, {"action": "shared_create_preview", "id": tid, "project": P, "review_ids": review_ids, "params": {"material": "copper"}})
        assert st == 400 and why in out["error"], (why, out)
    st, out = post(base, {"action": "shared_create_preview", "id": tid, "project": P, "review_ids": [ids["A"], ids["B"]], "params": {"material": "copper", "load_n": 9000}})
    assert st == 400 and "재료뿐" in out["error"]                                                   # 하중은 공유하지 않는다: 조용히 버리지 않고 거절
    base2, tid2, ids2, sh = _setup(env)
    st, out = post(base, {"action": "shared_create_preview", "id": tid2, "project": P, "review_ids": [ids2["A"], ids2["C"]], "params": {"material": "copper"}})
    assert st == 400 and "이미 공유" in out["error"]


def test_preview_lists_only_ab_and_writes_nothing(env):
    base, tid, ids, sh = _setup(env)
    before = _file(tid).read_bytes()
    out = _pv(base, tid, sh, "copper")
    assert out["writes"] == 0
    imp = out["impact"]
    assert {a["review_id"] for a in imp["affected"]} == {ids["A"], ids["B"]} and all(a["changes"] for a in imp["affected"])
    assert [u["review_id"] for u in imp["unaffected"]] == [ids["C"]] and "독립" in imp["unaffected"][0]["reason"]
    assert _file(tid).read_bytes() == before                                         # 미리보기·취소는 저장하지 않는다


def test_apply_marks_only_ab_and_starts_no_calculation(env):
    base, tid, ids, sh = _setup(env)
    runs_before = get(base, f"/api/target?id={tid}&project={P}")[1]["runs"]
    c_before = _reviews(base, tid)[ids["C"]]["conditions"]
    st, out = _apply(base, tid, sh, "copper", _pv(base, tid, sh, "copper")["plan_fp"])
    assert st == 200 and out["changed"] is True and out["started_calculation"] is False and out["shared"]["rev"] == sh["rev"] + 1
    rv = _reviews(base, tid)
    for n in "AB":
        assert rv[ids[n]]["conditions"]["material"]["name"] == "구리" and rv[ids[n]]["conditions"]["load_n"] == 3000      # 재료만 바뀌고 하중은 그대로
        assert "다시 계산이 필요합니다" in rv[ids[n]]["needs_recalc"]["reason"]
    assert rv[ids["C"]]["conditions"] == c_before and "needs_recalc" not in rv[ids["C"]]       # 독립 조건은 그대로
    assert get(base, f"/api/target?id={tid}&project={P}")[1]["runs"] == runs_before            # 계산·AI 호출 없음, 과거 결과 그대로


def test_applying_the_same_material_changes_nothing(env):
    base, tid, ids, sh = _setup(env)
    pv = _pv(base, tid, sh, "steel")
    assert pv["no_change"] is True
    before = _file(tid).read_bytes()
    st, out = _apply(base, tid, sh, "steel", pv["plan_fp"])
    assert st == 200 and out["changed"] is False and out["shared"]["rev"] == sh["rev"]
    assert _file(tid).read_bytes() == before                                         # 개정·다시 계산 표시 모두 없음(저장 자체가 없다)


def test_second_context_with_the_same_base_rev_is_refused(env):
    base, tid, ids, sh = _setup(env)
    fp = _pv(base, tid, sh, "copper")["plan_fp"]
    assert _apply(base, tid, sh, "copper", fp)[0] == 200
    st, out = _apply(base, tid, sh, "aluminum", _pv(base, tid, sh, "aluminum")["plan_fp"], rev=sh["rev"])
    assert st == 409 and out["shared_conflict"] is True and "최신 내용을 확인해 주세요" in out["error"]
    assert _reviews(base, tid)[ids["A"]]["conditions"]["material"]["name"] == "구리"      # 두 번째는 아무것도 바꾸지 못했다


def test_apply_after_the_impact_changed_since_preview_is_refused(env):
    base, tid, ids, sh = _setup(env)
    fp = _pv(base, tid, sh, "copper")["plan_fp"]
    st, out = post(base, {"action": "shared_scope", "id": tid, "project": P, "review_id": ids["B"], "mode": "own", "params": {"material": "aluminum"}})    # 다른 곳에서 B를 따로 지정
    assert st == 200, out
    before = _file(tid).read_bytes()
    st, out = _apply(base, tid, sh, "copper", fp)
    assert st == 409 and out["plan_changed"] is True and _file(tid).read_bytes() == before


def test_this_review_only_and_back_to_shared(env):
    base, tid, ids, sh = _setup(env)
    before = _file(tid).read_bytes()
    st, dry = post(base, {"action": "shared_scope", "id": tid, "project": P, "review_id": ids["B"], "mode": "own", "params": {"material": "aluminum"}, "dry_run": True})
    assert st == 200 and dry["writes"] == 0 and dry["impact"]["changes"] is True and _file(tid).read_bytes() == before
    st, out = post(base, {"action": "shared_scope", "id": tid, "project": P, "review_id": ids["B"], "mode": "own", "params": {"material": "aluminum"}})
    assert st == 200 and out["started_calculation"] is False
    rv = _reviews(base, tid)
    assert rv[ids["B"]]["cond_link"]["override"] is True and rv[ids["B"]]["conditions"]["material"]["name"] != "강재" and "needs_recalc" in rv[ids["B"]]
    assert rv[ids["A"]]["conditions"]["material"]["name"] == "강재" and "needs_recalc" not in rv[ids["A"]]       # 다른 검토는 그대로
    pv = _pv(base, tid, sh, "copper")                                                 # 공유를 바꿔도 따로 정한 B는 건드리지 않는다
    assert [a["review_id"] for a in pv["impact"]["affected"]] == [ids["A"]] and any(u["review_id"] == ids["B"] and "따로" in u["reason"] for u in pv["impact"]["unaffected"])
    st, out = post(base, {"action": "shared_scope", "id": tid, "project": P, "review_id": ids["B"], "mode": "shared"})
    assert st == 200 and _reviews(base, tid)[ids["B"]]["cond_link"]["override"] is False and _reviews(base, tid)[ids["B"]]["conditions"]["material"]["name"] == "강재"


def test_review_following_shared_material_cannot_change_material_silently(env):
    base, tid, ids, sh = _setup(env)
    st, out = post(base, {"action": "review_conditions", "id": tid, "project": P, "review_id": ids["A"], "params": {**COND, "material": "copper"}})
    assert st == 400 and "공유 재료를 따릅니다" in out["error"]
    st, out = post(base, {"action": "review_conditions", "id": tid, "project": P, "review_id": ids["A"], "params": {**COND, "load_n": 4500}})
    assert st == 200                                                                  # 하중은 검토마다 따로 바꿀 수 있다


def test_review_with_broken_face_reference_is_skipped_not_guessed(env):
    base, tid, ids, sh = _setup(env)

    def f(rec):
        next(r for r in rec["reviews"] if r["review_id"] == ids["B"])["selection"]["geometry_sha256"] = "0" * 64      # 원본이 바뀐 것과 같은 상태
    with gt.project_scope(P):
        gt._mutate(tid, f)
    b_before = _reviews(base, tid)[ids["B"]]["conditions"]
    st, out = _apply(base, tid, sh, "copper", _pv(base, tid, sh, "copper")["plan_fp"])
    assert st == 200 and [r["review_id"] for r in out["impact"]["relink"]] == [ids["B"]] and "재연결" in out["impact"]["relink"][0]["reason"]
    rv = _reviews(base, tid)
    assert rv[ids["B"]]["conditions"] == b_before and "needs_recalc" not in rv[ids["B"]] and "needs_recalc" in rv[ids["A"]]


def _run_to_done(tid, rid, monkeypatch, req):
    """실제 계산 진입점(calc_start→_execute_inner)을 가짜 계산기로 끝까지 돌린다."""
    cap = {}
    monkeypatch.setattr(gr, "_execute", lambda *a, **k: cap.setdefault("a", a))
    with gt.project_scope(P):
        out = gr.calc_start(tid, rid, {}, req)
    if not out["started"]:
        return out["run"], cap
    return out["run"], cap


def test_needs_recalc_is_cleared_by_a_new_current_result_and_not_by_a_late_old_one(env, monkeypatch):
    base, tid, ids, sh = _setup(env)
    # 옛 조건(강철)으로 계산을 시작해 두고(아직 끝나지 않음),
    old_run, cap_old = _run_to_done(tid, ids["A"], monkeypatch, "req-old")
    assert old_run["state"] == "running" and old_run["shared_rev_at_run"] == sh["rev"]
    # 공유 재료를 바꾼다(A는 다시 계산 필요).
    st, out = _apply(base, tid, sh, "copper", _pv(base, tid, sh, "copper")["plan_fp"])
    assert st == 200 and "needs_recalc" in _reviews(base, tid)[ids["A"]]
    # 옛 조건의 결과가 늦게 도착: 결과는 '이전 조건'이고 다시 계산 필요는 해제되지 않는다.
    monkeypatch.setattr(gr.subprocess, "Popen", lambda *a, **k: _Proc({}, dict(OUT)))
    with gt.project_scope(P):
        gr._execute_inner(tid, old_run["run_id"], cap_old["a"][2])
    r = _reviews(base, tid)[ids["A"]]
    run = next(x for x in get(base, f"/api/target?id={tid}&project={P}")[1]["runs"] if x["run_id"] == old_run["run_id"])
    assert run["state"] == "done" and run["current_when_finished"] is False and "needs_recalc" in r
    # 지금 조건(구리)으로 새로 계산하면 해제되고, 그 실행은 공유 개정을 기록한다.
    new_run, cap_new = _run_to_done(tid, ids["A"], monkeypatch, "req-new")
    assert new_run["state"] == "running" and new_run["shared_rev_at_run"] == sh["rev"] + 1
    out2 = dict(OUT, summary={"vm_max_MPa": 20.0})
    monkeypatch.setattr(gr.subprocess, "Popen", lambda *a, **k: _Proc({}, dict(out2)))
    with gt.project_scope(P):
        gr._execute_inner(tid, new_run["run_id"], cap_new["a"][2])
    assert "needs_recalc" not in _reviews(base, tid)[ids["A"]]
    assert "needs_recalc" in _reviews(base, tid)[ids["B"]]                                  # B는 아직 계산하지 않았으니 그대로 표시된다

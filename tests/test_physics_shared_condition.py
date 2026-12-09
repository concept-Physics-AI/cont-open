"""MP-22 공유 조건 변경(API): A/B는 공유 재료, C는 독립. 미리보기는 저장하지 않고, 적용은 A/B만 '다시 계산 필요'로 바꾸며 계산을 시작하지 않는다."""
from __future__ import annotations

import os
import pathlib

from test_physics_review import _faces, _mk, _target, env, get, post  # noqa: F401  (fixtures)

P = "proj-a"
COND = {"material": "steel", "load_n": 3000, "load_face": "edge.x1"}


def _file(tid):
    return next(pathlib.Path(os.environ["CONT_PHYS3D_DATA"]).rglob(f"{tid}.json"))


def _setup(env):
    base, prov, f = env
    t = _target(base, f, P)
    tid, by = t["target_id"], _faces(t)
    ids = {}
    for n in "ABC":
        ids[n] = _mk(base, tid, by["hole.1"], n)["review_id"]
        st, r = post(base, {"action": "review_conditions", "id": tid, "project": P, "review_id": ids[n], "params": COND})
        assert st == 200, r
    st, s = post(base, {"action": "shared_create", "id": tid, "project": P, "name": "공유 재료", "review_ids": [ids["A"], ids["B"]], "params": {"material": "steel"}})
    assert st == 200, s
    return base, tid, ids, s["shared"]


def _reviews(base, tid):
    return {r["review_id"]: r for r in get(base, f"/api/target?id={tid}&project={P}")[1]["reviews"]}


def test_preview_lists_only_ab_and_writes_nothing(env):
    base, tid, ids, sh = _setup(env)
    before = _file(tid).read_bytes()
    st, out = post(base, {"action": "shared_preview", "id": tid, "project": P, "shared_id": sh["id"], "params": {"material": "copper"}})
    assert st == 200 and out["writes"] == 0
    imp = out["impact"]
    assert {a["review_id"] for a in imp["affected"]} == {ids["A"], ids["B"]} and all(a["changes"] for a in imp["affected"])
    assert [u["review_id"] for u in imp["unaffected"]] == [ids["C"]] and "독립" in imp["unaffected"][0]["reason"]
    assert _file(tid).read_bytes() == before                                         # 미리보기·취소는 저장하지 않는다


def test_apply_marks_only_ab_and_starts_no_calculation(env):
    base, tid, ids, sh = _setup(env)
    runs_before = get(base, f"/api/target?id={tid}&project={P}")[1]["runs"]
    c_before = _reviews(base, tid)[ids["C"]]["conditions"]
    st, out = post(base, {"action": "shared_apply", "id": tid, "project": P, "shared_id": sh["id"], "shared_rev": sh["rev"], "params": {"material": "copper"}})
    assert st == 200 and out["started_calculation"] is False and out["shared"]["rev"] == sh["rev"] + 1
    rv = _reviews(base, tid)
    for n in "AB":
        assert rv[ids[n]]["conditions"]["material"]["name"] == "구리" and rv[ids[n]]["conditions"]["load_n"] == 3000      # 재료만 바뀌고 하중은 그대로
        assert "다시 계산이 필요합니다" in rv[ids[n]]["needs_recalc"]["reason"]
    assert rv[ids["C"]]["conditions"] == c_before and "needs_recalc" not in rv[ids["C"]]       # 독립 조건은 그대로
    assert get(base, f"/api/target?id={tid}&project={P}")[1]["runs"] == runs_before            # 계산·AI 호출 없음, 과거 결과 그대로


def test_second_context_with_the_same_base_rev_is_refused(env):
    base, tid, ids, sh = _setup(env)
    body = {"action": "shared_apply", "id": tid, "project": P, "shared_id": sh["id"], "shared_rev": sh["rev"]}
    assert post(base, {**body, "params": {"material": "copper"}})[0] == 200
    st, out = post(base, {**body, "params": {"material": "aluminum"}})
    assert st == 409 and out["shared_conflict"] is True
    assert _reviews(base, tid)[ids["A"]]["conditions"]["material"]["name"] == "구리"      # 두 번째는 아무것도 바꾸지 못했다


def test_override_review_is_listed_as_unaffected(env):
    base, tid, ids, sh = _setup(env)

    def f(rec):
        next(r for r in rec["reviews"] if r["review_id"] == ids["B"])["cond_link"]["override"] = True
    from cont.view.phys3d import gen_target as gt
    with gt.project_scope(P):
        gt._mutate(tid, f)
    st, out = post(base, {"action": "shared_preview", "id": tid, "project": P, "shared_id": sh["id"], "params": {"material": "copper"}})
    assert [a["review_id"] for a in out["impact"]["affected"]] == [ids["A"]]
    assert any(u["review_id"] == ids["B"] and "따로" in u["reason"] for u in out["impact"]["unaffected"])


def test_review_with_broken_face_reference_is_skipped_not_guessed(env):
    base, tid, ids, sh = _setup(env)

    def f(rec):
        next(r for r in rec["reviews"] if r["review_id"] == ids["B"])["selection"]["geometry_sha256"] = "0" * 64      # 원본이 바뀐 것과 같은 상태
    from cont.view.phys3d import gen_target as gt
    with gt.project_scope(P):
        gt._mutate(tid, f)
    b_before = _reviews(base, tid)[ids["B"]]["conditions"]
    st, out = post(base, {"action": "shared_apply", "id": tid, "project": P, "shared_id": sh["id"], "shared_rev": sh["rev"], "params": {"material": "copper"}})
    assert st == 200 and [r["review_id"] for r in out["impact"]["relink"]] == [ids["B"]] and "재연결" in out["impact"]["relink"][0]["reason"]
    rv = _reviews(base, tid)
    assert rv[ids["B"]]["conditions"] == b_before and "needs_recalc" not in rv[ids["B"]] and "needs_recalc" in rv[ids["A"]]

"""옛 형식으로 저장된 작업(단위가 문자열, 실행 번호가 없는 실행 기록)이 열리는지 확인한다(복구 시험 run2에서 발견: 옛 코드·새 코드 모두 502).

옛 기록은 단위 확정 근거가 없으므로 치수를 실제 길이로 쓰지 않는다(unconfirmed와 같은 취급). 사용자가 단위를 새로 정할 수 있어야 한다.
"""
from __future__ import annotations

import json

from cont.view.phys3d import gen_review as gr
from cont.view.phys3d import gen_target as gt
from test_physics_review import _target, env, get, post  # noqa: F401  (fixtures)

PROJECT = "proj-a"


def _legacy(tid):
    with gt.project_scope(PROJECT):
        p = gt.root() / f"{tid}.json"
        j = json.loads(p.read_text(encoding="utf-8"))
        j["source"]["unit"] = "mm(원본 단위가 mm라고 가정)"
        j["runs"] = [{"at": "2026-01-01T00:00:00Z", "part_id": "p1", "reason": "계산 미지원", "state": "unsupported"}] + j.get("runs", [])
        p.write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")


def test_legacy_string_unit_and_runs_without_run_id_open_without_error_and_stay_unconfirmed(env):
    base, prov, f = env
    tid = _target(base, f, PROJECT)["target_id"]
    _legacy(tid)
    st, j = get(base, f"/api/target?id={tid}&project={PROJECT}")
    assert st == 200, j
    assert any(r.get("state") == "unsupported" for r in j["runs"])                      # 옛 기록은 그대로 보인다(지우지 않는다)
    with gt.project_scope(PROJECT):
        assert gt._scale(gt._read(tid)) is None                                         # 단위 확정 근거가 없으므로 실제 길이로 쓰지 않는다


def test_reconcile_skips_legacy_runs_and_still_interrupts_a_real_orphan_running_run(env):
    base, prov, f = env
    tid = _target(base, f, PROJECT)["target_id"]
    _legacy(tid)
    with gt.project_scope(PROJECT):
        rec = gt._read(tid)
        rec["runs"].append({"run_id": "run-009", "state": "running", "at": "2026-01-01T00:00:00Z"})
        gt._write(rec)
        gr.reconcile(tid)
        runs = gt._read(tid)["runs"]
    assert runs[0].get("state") == "unsupported" and "run_id" not in runs[0]
    assert next(x for x in runs if x.get("run_id") == "run-009")["state"] == "interrupted"


def test_user_can_set_the_unit_on_a_legacy_string_unit_record(env):
    base, prov, f = env
    tid = _target(base, f, PROJECT)["target_id"]
    _legacy(tid)
    st, j = post(base, {"action": "unit", "id": tid, "project": PROJECT, "unit": "mm"})
    assert st == 200, j
    with gt.project_scope(PROJECT):
        u = gt._read(tid)["source"]["unit"]
    assert isinstance(u, dict) and u["status"] == "confirmed" and u["scale_to_mm"] == 1.0

"""실제 프로세스 종료·재시작 복구(F271-03): 별도 포트의 자식 서버를 계산·기록 경계에서 실제로 끝내고, 새 프로세스가 같은 자료 폴더로 시작해 판정한다.

솔버는 실제 계산기를 쓰고, 종료 지점만 자식 서버 스크립트(tests/_crash_child.py, 시험 전용)가 정한다. 운영 코드에는 정지점이 없다.
새 프로세스가 솔버를 다시 부르지 않았는지는 호출 기록 파일로 확인하고, 결과 파일은 해시로 비교한다.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

from test_physics_review import _faces, _mk, _plate, _target, get, post

PROJECT = "proj-kill"
HERE = pathlib.Path(__file__).parent
EVID = os.environ.get("CONT_EVIDENCE_DIR")


def _start(tmp, data, stop, tag):
    spawn, portf = tmp / f"spawn-{tag}.log", tmp / f"port-{tag}.txt"
    p = subprocess.Popen([sys.executable, str(HERE / "_crash_child.py"), str(data), stop, str(spawn), str(portf)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for _ in range(240):
        if portf.exists() and portf.read_text().strip():
            return p, f"http://127.0.0.1:{portf.read_text().strip()}", spawn
        if p.poll() is not None:
            raise AssertionError("자식 서버가 시작하지 못했다: " + (p.stderr.read().decode()[-400:] if p.stderr else ""))
        time.sleep(0.25)
    p.kill()
    raise AssertionError("자식 서버 시작 시간 초과")


def _spawns(path):
    return len(path.read_text().splitlines()) if path.exists() else 0


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _code_sha():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return ""


CASES = {
    "solver_running": {"files": (0, 0), "state": "interrupted", "spawn2": 0, "reason": "다시 시작"},
    "file_saved": {"files": (1, 0), "state": "interrupted", "spawn2": 0, "reason": "계산이 중단되었습니다"},
    "journal_saved": {"files": (1, 1), "state": "done", "spawn2": 0, "reason": None},
    "cancel_saved": {"files": (0, 0), "state": "interrupted", "spawn2": 0, "reason": "취소를 요청한 뒤"},
}


@pytest.mark.parametrize("stop", list(CASES))
def test_real_process_kill_at_each_boundary_then_restart(tmp_path, stop):
    pytest.importorskip("gmsh")
    want = CASES[stop]
    data = tmp_path / "data"
    f = _plate(tmp_path)
    p1, base1, sp1 = _start(tmp_path, data, stop, "1")
    try:
        t = _target(base1, f, PROJECT)
        tid, by = t["target_id"], _faces(t)
        a = _mk(base1, tid, by["hole.1"], "A", project=PROJECT)
        rid = a["review_id"]
        st, _ = post(base1, {"action": "review_conditions", "id": tid, "project": PROJECT, "review_id": rid, "params": {"material": "steel", "load_n": 3000, "load_face": "edge.x1"}})
        assert st == 200
        st, _ = post(base1, {"action": "review_draft", "id": tid, "project": PROJECT, "review_id": rid, "kind": "chat", "value": "계산 중 쓰던 질문", "base_draft_rev": 0})
        assert st == 200
        st, r = post(base1, {"action": "review_calc", "id": tid, "project": PROJECT, "review_id": rid, "request_id": "rc-kill-1", "params": {"material": "steel", "load_n": 3000, "load_face": "edge.x1"}})
        assert st == 200, r
        run_id = r["run"]["run_id"]
        if stop == "cancel_saved":
            time.sleep(1.5)
            try:
                post(base1, {"action": "review_cancel", "id": tid, "project": PROJECT, "run_id": run_id})
            except Exception:
                pass                                                                     # 응답을 보내기 전에 프로세스가 끝난다
        p1.wait(timeout=240)
    finally:
        if p1.poll() is None:
            p1.kill()
    assert p1.returncode == 99, p1.returncode                                            # 정지점에서 실제로 끝났다(정상 종료·강제 종료 시그널이 아니다)
    assert _spawns(sp1) == 1
    # 새 프로세스가 시작되기 전의 디스크 상태
    root = next(data.rglob(f"{tid}.json")).parent
    results = sorted(root.glob(f"{tid}.*.result.json"))
    journals = sorted(root.glob(f"{tid}.*.recovery.json"))
    assert (len(results), len(journals)) == want["files"], ([x.name for x in results], [x.name for x in journals])
    before = {x.name: _sha(x) for x in results}
    p2, base2, sp2 = _start(tmp_path, data, "-", "2")
    try:
        st, cur = get(base2, f"/api/target?id={tid}&project={PROJECT}")                  # 조회가 복구 판정을 돌린다
        assert st == 200
        run = next(x for x in cur["runs"] if x["run_id"] == run_id)
        assert run["state"] == want["state"], run
        if want["reason"]:
            assert want["reason"] in (run.get("reason") or ""), run
        assert _spawns(sp2) == 0                                                         # 새 프로세스가 솔버를 부르지 않았다
        assert len([x for x in cur["runs"] if x["review_id"] == rid]) == 1               # 같은 실행을 두 번 게시하지 않았다
        after = {x.name: _sha(x) for x in sorted(root.glob(f"{tid}.*.result.json"))}
        assert after == before                                                           # 결과 파일은 지워지거나 바뀌지 않았다
        rv = next(x for x in cur["reviews"] if x["review_id"] == rid)
        assert rv["conditions"]["load_n"] == 3000 and rv["drafts"]["chat"]["value"] == "계산 중 쓰던 질문"   # 조건과 질문이 남아 있다
        if want["state"] == "done":
            assert run.get("recovered") is True and run["result_sha256"] and run["result_file"]
            st2, cur2 = get(base2, f"/api/target?id={tid}&project={PROJECT}")
            assert next(x for x in cur2["runs"] if x["run_id"] == run_id) == run         # 두 번째 조회가 바꾸지 않는다
            assert _spawns(sp2) == 0
        else:
            assert "result_id" not in run and not run.get("recovered")
        if EVID:
            d = pathlib.Path(EVID); d.mkdir(parents=True, exist_ok=True)
            (d / f"real_kill_{stop}.json").write_text(json.dumps({"stop_point": stop, "code_sha": _code_sha(), "first_pid": p1.pid, "first_exit_code": p1.returncode, "second_pid": p2.pid,
                "first_process_spawns": _spawns(sp1), "second_process_spawns": _spawns(sp2), "run_state": run["state"], "reason": run.get("reason"), "result_files": before,
                "journals": [x.name for x in journals], "recovered": run.get("recovered")}, ensure_ascii=False, indent=1), encoding="utf-8")
    finally:
        p2.kill()

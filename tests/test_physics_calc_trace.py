"""LC-04: 입력 → 요청 → 실행 확정 입력 → 작업자에게 쓴 JSON → 작업자가 읽은 값 → 결과 파일 → 재열기를 한 실행에서 잇는다.

전역 계산(subprocess.run)과 검토 계산(Popen.communicate) 두 경로를 모두 실제 작업자로 실행한다(시험 전용 관찰만 추가, 작업자 입력·출력은 그대로).
- 작업자에게 '쓴 JSON'은 호출 감싸기로, 작업자가 '읽은 값'은 시험 전용 sitecustomize가 별도 증거 파일에 남긴다(stdout 불변).
- 실행·결과는 계산 응답이 알려 준 run_id/result_id로 고정한다(마지막 실행·시간 추정 아님).
- 같은 입력 재요청은 작업자 호출이 늘지 않고(reused) 원래 실행에 연결된다. GET은 저장 개정을 바꾸지 않는다.
- 해시 일치는 같은 파일임을 뜻할 뿐 물리 정확도나 최신 조건 보존을 뜻하지 않는다.
이 시험은 서버 API 층이다(화면 아님). 증거 CSV는 CONT_EVIDENCE_DIR가 있으면 거기에 남긴다.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import pathlib
import subprocess
import threading
import time

import pytest

from test_physics_review import _faces, _mk, _target, _plate, env, get, post  # noqa: F401  (fixtures)

SITE = str(pathlib.Path(__file__).parent / "trace_site")
COLS = ["trace_id", "path_global_or_review", "fresh_or_reused", "stage", "event_seq", "target_id", "review_id", "request_id", "run_id", "result_id", "fingerprint",
        "condition_revision", "load_value", "observer", "evidence", "verdict"]


class Rec:
    def __init__(self):
        self.rows, self.written = [], []

    def add(self, **k):
        k["event_seq"] = len(self.rows) + 1
        self.rows.append(k)


@pytest.fixture()
def trace(env, tmp_path, monkeypatch):
    wf = tmp_path / "worker_read.jsonl"
    monkeypatch.setenv("CONT_TRACE_WORKER_FILE", str(wf))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([SITE, os.environ.get("PYTHONPATH", "")]))
    r = Rec()
    r.worker_file = wf
    run0, comm0 = subprocess.run, subprocess.Popen.communicate
    inside = threading.local()                                                                    # subprocess.run은 내부에서 communicate를 부르므로 이중 기록을 막는다

    def run(argv, *a, **kw):
        if isinstance(argv, list) and "cont.view.phys3d.gen_calc" in argv:
            r.written.append(("global", json.loads(kw.get("input") or "{}")["load_n"], hashlib.sha256((kw.get("input") or "").encode()).hexdigest()))
        inside.run = getattr(inside, "run", 0) + 1
        try:
            return run0(argv, *a, **kw)
        finally:
            inside.run -= 1

    def comm(self, input=None, timeout=None):
        if input and not getattr(inside, "run", 0) and "cont.view.phys3d.gen_calc" in " ".join(map(str, self.args)):
            r.written.append(("review", json.loads(input)["load_n"], hashlib.sha256(input.encode()).hexdigest()))
        return comm0(self, input, timeout)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(subprocess.Popen, "communicate", comm)
    yield env, r
    d = os.environ.get("CONT_EVIDENCE_DIR")
    if d:
        pathlib.Path(d).mkdir(parents=True, exist_ok=True)
        with open(pathlib.Path(d) / "calc_trace.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, COLS)
            w.writeheader()
            w.writerows([{c: row.get(c, "") for c in COLS} for row in r.rows])


def _read_worker(r):
    return [json.loads(x) for x in r.worker_file.read_text().splitlines()] if r.worker_file.exists() else []


def _result_file(base_dir, run):
    from cont.view.phys3d import gen_target as gt
    raw = (gt.root() / run["result_file"]).read_bytes()
    return raw, json.loads(raw)


def _wait_done(base, tid, run_id):
    for _ in range(240):
        run = next((x for x in get(base, f"/api/target?id={tid}&project=proj-a")[1]["runs"] if x["run_id"] == run_id), None)
        if run and run["state"] in ("done", "failed"):
            return run
        time.sleep(0.5)
    raise AssertionError("계산이 끝나지 않음")


def test_global_and_review_paths_carry_3000_from_request_to_result_file(trace):
    (base, prov, f), r = trace
    t = _target(base, f)
    tid, by = t["target_id"], _faces(t)
    cond = {"material": "steel", "load_n": 3000, "load_face": "edge.x1"}

    # ── 전역 경로(fresh)
    rev0 = get(base, f"/api/target?id={tid}&project=proj-a")[1]["revision"]
    st, out = post(base, {"action": "calc", "id": tid, "part_id": by["hole.1"], "params": cond, "base_revision": rev0, "project": "proj-a"})
    assert st == 200 and out["reused"] is False
    run = out["run"]
    assert run["run_id"] and out["result_id"] and out["fingerprint"]
    raw, body = _result_file(base, run)
    worker = _read_worker(r)
    assert r.written[-1][:2] == ("global", 3000.0) and worker[-1]["load_n"] == 3000.0          # 쓴 JSON·읽은 값
    assert worker[-1]["read_sha256"] == r.written[-1][2]                                        # 쓴 JSON과 읽은 텍스트가 같은 바이트열(해시)
    assert run["inputs"]["load_n"] == 3000.0 and body["inputs"]["load_n"] == 3000.0             # 실행 확정 입력 · 결과 파일 입력
    assert hashlib.sha256(raw).hexdigest() == run["result_sha256"]                              # 같은 파일(물리 정확도 뜻 아님)
    cur = get(base, f"/api/target?id={tid}&project=proj-a")[1]
    assert cur["conditions"]["load_n"] == 3000.0 and out["conditions_committed"] is True       # 완료 뒤 현재 조건
    for st_, v in (("2_실제요청본문", 3000), ("3a_실행확정입력", run["inputs"]["load_n"]), ("4a_작업자전송JSON", r.written[-1][1]), ("4b_작업자수신값", worker[-1]["load_n"]),
                   ("5_결과파일입력", body["inputs"]["load_n"]), ("7_완료후현재조건", cur["conditions"]["load_n"])):
        r.add(trace_id="tr-global-1", path_global_or_review="global", fresh_or_reused="fresh", stage=st_, target_id=tid, run_id=run["run_id"], result_id=out["result_id"],
              fingerprint=out["fingerprint"], condition_revision=cur["conditions"].get("rev"), load_value=v, observer="시험(API)", evidence="worker_read.jsonl/응답/결과파일", verdict="일치")

    # ── 같은 입력 재요청(reused): 작업자 호출이 늘지 않고 원래 실행에 연결
    n_w, n_p = len(_read_worker(r)), len(r.written)
    st, out2 = post(base, {"action": "calc", "id": tid, "part_id": by["hole.1"], "params": cond, "project": "proj-a"})
    assert st == 200 and out2["reused"] is True and out2["run"]["run_id"] == run["run_id"] and out2["result_id"] == out["result_id"]
    assert len(_read_worker(r)) == n_w and len(r.written) == n_p
    r.add(trace_id="tr-global-2", path_global_or_review="global", fresh_or_reused="reused", stage="4b_작업자수신값", target_id=tid, run_id=run["run_id"], result_id=out2["result_id"],
          fingerprint=out2["fingerprint"], load_value="(이번 작업자 호출 0)", observer="시험(API)", evidence="worker_read.jsonl 줄 수 불변", verdict="재사용·원래 실행 연결")

    # ── 검토 경로(fresh): 다른 재료로 입력을 달리해 전역 결과를 재사용하지 않게 한다
    a = _mk(base, tid, by["hole.1"], "A")
    rc = {"material": "aluminum", "load_n": 3000, "load_face": "edge.x1"}
    assert post(base, {"action": "review_conditions", "id": tid, "review_id": a["review_id"], "project": "proj-a", "params": rc})[0] == 200
    st, started = post(base, {"action": "review_calc", "id": tid, "review_id": a["review_id"], "request_id": "rq-trace-1", "project": "proj-a"})
    assert st == 200 and started["started"]
    rrun = _wait_done(base, tid, started["run"]["run_id"] if "run" in started else started["run_id"])
    assert rrun["state"] == "done" and rrun["review_id"] == a["review_id"]
    raw2, body2 = _result_file(base, rrun)
    worker = _read_worker(r)
    assert r.written[-1][:2] == ("review", 3000.0) and worker[-1]["load_n"] == 3000.0 and worker[-1]["read_sha256"] == r.written[-1][2]
    assert rrun["inputs"]["load_n"] == 3000.0 and body2["inputs"]["load_n"] == 3000.0 and hashlib.sha256(raw2).hexdigest() == rrun["result_sha256"]
    assert rrun["inputs"]["material"] != run["inputs"]["material"] if "material" in run["inputs"] else True
    for st_, v in (("3a_실행확정입력", rrun["inputs"]["load_n"]), ("4a_작업자전송JSON", r.written[-1][1]), ("4b_작업자수신값", worker[-1]["load_n"]), ("5_결과파일입력", body2["inputs"]["load_n"])):
        r.add(trace_id="tr-review-1", path_global_or_review="review", fresh_or_reused="fresh", stage=st_, target_id=tid, review_id=a["review_id"], request_id="rq-trace-1",
              run_id=rrun["run_id"], result_id=rrun.get("result_id", ""), fingerprint=rrun["fingerprint"], load_value=v, observer="시험(API)", evidence="worker_read.jsonl/실행기록/결과파일", verdict="일치")

    # ── 재열기: GET은 데이터를 바꾸지 않고, 고정한 run_id의 값·해시가 그대로다
    g1 = get(base, f"/api/target?id={tid}&project=proj-a")[1]
    g2 = get(base, f"/api/target?id={tid}&project=proj-a")[1]
    assert g1["revision"] == g2["revision"]
    for want in (run, rrun):
        got = next(x for x in g2["runs"] if x["run_id"] == want["run_id"])
        assert got["inputs"]["load_n"] == 3000.0 and got["result_sha256"] == want["result_sha256"]
    r.add(trace_id="tr-reopen", path_global_or_review="both", fresh_or_reused="-", stage="8_재열기", target_id=tid, load_value=3000, observer="시험(API)", evidence="GET 두 번 개정 불변", verdict="일치")

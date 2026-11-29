"""대화와 작업의 분리(테스트 모드: 정해 둔 LLM 응답·AI 모델 미호출). 접수 후 입력 재사용, 새 대화·이어가기, 원래 대화 귀속,
결과 참조, 후속 작업 조건, 재시작 복구, 첫 인수 흐름을 확인한다. 실제 모델·브라우저 인수는 tools/acceptance가 한다."""
from __future__ import annotations

import http.client
import json
import threading
import time

import pytest

from cont.dialogue import studio_chat as sc
from cont.dialogue.serve_studio import make_server
from cont.llm.base import LLMResponse


def J(**kw):
    return json.dumps({"structure": kw}, ensure_ascii=False)


class Gated:
    """말에 '느린'이 있으면 gate가 열릴 때까지 기다린다. '만들어'면 보를 만들고, '하중'이면 수정하며, '실패'면 오류를 낸다."""
    name = model = "gated"

    def __init__(self):
        self.gate = threading.Event()
        self.started = threading.Event()

    def complete(self, messages, **opts):
        last = str(messages[-1])
        if "느린" in last:
            self.started.set()
            self.gate.wait(20)
        if "실패" in last:
            raise RuntimeError("boom")
        if "만들어" in last:
            return LLMResponse(J(op="create", kind="beam", params={}), "g", "g")
        if "하중" in last:
            return LLMResponse(J(op="modify", kind="beam", target="latest", changes={"load_n": 500}), "g", "g")
        return LLMResponse("네, 다른 이야기를 해 봅시다.", "g", "g")


@pytest.fixture
def env(tmp_path):
    servers = []

    def start(provider=None, root=None):
        s = sc.StudioSession(provider or Gated(), root=root or tmp_path)
        srv = make_server(s, 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return s, srv
    yield start
    for srv in servers:
        srv.shutdown()
        srv.server_close()


def call(srv, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=30)
    c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"} if body is not None else {})
    r = c.getresponse()
    raw = r.read()
    c.close()
    return r.status, json.loads(raw)


def submit(srv, text, rid, **kw):
    return call(srv, "POST", "/api/turn", {"text": text, "request_id": rid, **kw})


def wait_job(srv, jid, until=("completed", "failed", "cancelled", "interrupted", "blocked"), timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        j = call(srv, "GET", "/api/job/" + jid)[1]
        if j["status"] in until:
            return j
        time.sleep(0.05)
    raise AssertionError(f"작업이 끝나지 않았습니다: {j}")


def test_request_is_accepted_without_waiting_and_carries_its_origin(env):
    p = Gated()
    s, srv = env(p)
    code, r = submit(srv, "느린 보 만들어", "req-aaaaaaaa0001")
    assert code == 202 and r["job"]["status"] in ("queued", "running")           # 접수 즉시 돌려준다(입력창을 다시 쓸 수 있다)
    link = r["job"]["link"]
    assert link["project"] and link["thread"] is None and link["anchor"] == 0 and link["request_text"] == "느린 보 만들어"
    assert r["job"]["text"] == "느린 보 만들어"
    p.gate.set()
    j = wait_job(srv, r["job"]["job_id"])
    assert j["status"] == "completed" and j["result"]["thread"] == 1 and j["result"]["turn_seq"] == 1 and j["result"]["target_id"]


def test_result_belongs_to_original_thread_even_after_switching_to_another_story(env):
    p = Gated()
    s, srv = env(p)
    a = submit(srv, "느린 보 만들어", "req-aaaaaaaa0002")[1]["job"]
    assert p.started.wait(10)
    assert call(srv, "POST", "/api/thread/new", {})[0] == 200                      # 다른 이야기 시작(작업은 계속된다)
    b = submit(srv, "안녕", "req-aaaaaaaa0003")[1]["job"]
    p.gate.set()
    ja, jb = wait_job(srv, a["job_id"]), wait_job(srv, b["job_id"])
    assert ja["result"]["thread"] != jb["result"]["thread"] or jb["result"].get("thread") is None
    state = call(srv, "GET", "/api/state")[1]
    assert [t["kind"] for t in state["turns"]] == ["chat"]                          # 지금 대화에는 보 결과가 끼어들지 않는다
    assert state["thread"] == jb["result"]["thread"]
    origin = [t for t in s.turns if t.kind == "structure"]
    assert len(origin) == 1 and s.root_of(origin[0].seq) == ja["result"]["thread"] and origin[0].prev == 0
    th = call(srv, "GET", "/api/threads")[1]
    assert len(th["threads"]) == 2 and sum(1 for t in th["threads"] if t["current"]) == 1


def test_link_result_into_current_thread_is_idempotent_and_followup_edit_uses_it(env):
    p = Gated()
    s, srv = env(p)
    p.gate.set()
    a = submit(srv, "보 만들어", "req-aaaaaaaa0004")[1]["job"]
    ja = wait_job(srv, a["job_id"])
    tid = ja["result"]["target_id"]
    call(srv, "POST", "/api/thread/new", {})
    wait_job(srv, submit(srv, "안녕", "req-aaaaaaaa0005")[1]["job"]["job_id"])
    c1 = call(srv, "POST", "/api/thread/link", {"job_id": a["job_id"]})
    c2 = call(srv, "POST", "/api/thread/link", {"job_id": a["job_id"]})
    assert c1[0] == 200 and c2[0] == 200 and c1[1]["linked_turn"] == c2[1]["linked_turn"]          # 같은 결과는 한 번만 연결
    st = call(srv, "GET", "/api/state")[1]
    assert [t["kind"] for t in st["turns"]] == ["chat", "ref"] and st["turns"][-1]["data"]["ref"]["origin_thread"] == ja["result"]["thread"]
    j2 = wait_job(srv, submit(srv, "하중 500N으로 바꿔", "req-aaaaaaaa0006")[1]["job"]["job_id"])
    assert j2["status"] == "completed" and j2["result"]["target_id"] == tid and j2["result"]["version"] == 2
    assert [t.kind for t in s.chain()][-3:] == ["ref", "structure"][-2:] or s.chain()[-1].kind == "structure"
    assert len([t for t in s.turns if t.kind == "structure"]) == 2                  # 원래 결과(v1)는 그대로 남아 있다


def test_link_refuses_unfinished_or_failed_jobs(env):
    p = Gated()
    s, srv = env(p)
    a = submit(srv, "느린 보 만들어", "req-aaaaaaaa0007")[1]["job"]
    assert call(srv, "POST", "/api/thread/link", {"job_id": a["job_id"]})[0] == 409
    p.gate.set()
    wait_job(srv, a["job_id"])
    f = wait_job(srv, submit(srv, "실패해라", "req-aaaaaaaa0008")[1]["job"]["job_id"])
    assert f["status"] in ("completed", "failed")
    if f["status"] != "completed" or not f["result"].get("turn_seq"):
        assert call(srv, "POST", "/api/thread/link", {"job_id": f["job_id"]})[0] == 409
    assert call(srv, "POST", "/api/thread/link", {"job_id": "job-000000000000"})[0] == 404


def test_followup_runs_only_after_predecessor_succeeds(env):
    p = Gated()
    s, srv = env(p)
    a = submit(srv, "느린 보 만들어", "req-aaaaaaaa0009")[1]["job"]
    b = submit(srv, "하중 500N으로 바꿔", "req-aaaaaaaa0010", after=a["job_id"])[1]["job"]
    assert p.started.wait(10)
    mid = call(srv, "GET", "/api/job/" + b["job_id"])[1]
    assert mid["status"] == "queued" and "끝나기를 기다립니다" in mid["wait_reason"]
    p.gate.set()
    assert wait_job(srv, a["job_id"])["status"] == "completed"
    jb = wait_job(srv, b["job_id"])
    assert jb["status"] == "completed" and jb["result"]["version"] == 2 and jb["result"]["thread"] == 1       # 같은 대화에 이어 붙었다


def test_followup_is_blocked_with_reason_when_predecessor_fails_or_is_cancelled(env):
    p = Gated()
    s, srv = env(p)
    a = submit(srv, "느린 실패", "req-aaaaaaaa0011")[1]["job"]
    b = submit(srv, "하중 500N으로 바꿔", "req-aaaaaaaa0012", after=a["job_id"])[1]["job"]
    p.gate.set()
    ja = wait_job(srv, a["job_id"])
    jb = wait_job(srv, b["job_id"])
    assert ja["status"] == "failed" and jb["status"] == "blocked" and "선행 작업이 실패" in jb["error"]
    assert not [t for t in s.turns if t.kind == "structure"]                      # 막힌 작업은 실행되지 않았다
    p.gate.clear()
    p.started.clear()
    a2 = submit(srv, "느린 보 만들어", "req-aaaaaaaa0013")[1]["job"]
    assert p.started.wait(10)
    q = submit(srv, "안녕", "req-aaaaaaaa0014")[1]["job"]
    c = submit(srv, "하중 500N으로 바꿔", "req-aaaaaaaa0015", after=q["job_id"])[1]["job"]
    call(srv, "POST", f"/api/job/{q['job_id']}/cancel", {})
    jc = wait_job(srv, c["job_id"])
    assert jc["status"] == "blocked" and "취소" in jc["error"]
    p.gate.set()
    assert wait_job(srv, a2["job_id"])["status"] == "completed"
    assert call(srv, "POST", "/api/turn", {"text": "x", "request_id": "req-aaaaaaaa0016", "after": "job-ffffffffffff"})[0] == 400


def test_condition_change_blocks_followup(env):
    p = Gated()
    p.gate.set()
    s, srv = env(p)
    a = wait_job(srv, submit(srv, "보 만들어", "req-aaaaaaaa0017")[1]["job"]["job_id"])
    other = wait_job(srv, submit(srv, "보 만들어", "req-aaaaaaaa0018")[1]["job"]["job_id"])
    assert a["result"]["target_id"] != other["result"]["target_id"]
    jobs = s  # 후속 작업이 기준으로 삼은 대상(link.target_id)과 선행 결과의 대상이 다르면 막는다
    from cont.dialogue.studio_jobs import StudioJobs
    sj = StudioJobs(None, lambda j, c: ({"kind": "structure", "target_id": "tgt-X"}, {}))
    try:
        first, _ = sj.submit("a", "req-aaaaaaaa0019", None, None, {}, None)
        sj.wait(first["job_id"])
        d, _ = sj.submit("b", "req-aaaaaaaa0020", None, None, {"target_id": "tgt-Y"}, first["job_id"])
        got = sj.wait(d["job_id"], 5)
        assert got["status"] == "blocked" and "조건이 바뀌었습니다" in got["error"]
    finally:
        sj.close()


def test_jobs_survive_restart_and_duplicate_request_is_not_run_twice(env, tmp_path):
    p = Gated()
    p.gate.set()
    s, srv = env(p)
    a = submit(srv, "보 만들어", "req-aaaaaaaa0021")[1]["job"]
    wait_job(srv, a["job_id"])
    srv.shutdown()
    srv.server_close()
    p2 = Gated()
    s2, srv2 = env(p2, root=tmp_path)
    box = call(srv2, "GET", "/api/jobs")[1]["jobs"]
    mine = [j for j in box if j["job_id"] == a["job_id"]]
    assert mine and mine[0]["status"] == "completed" and mine[0]["link"]["request_text"] == "보 만들어" and mine[0]["result"]["thread"] == 1
    again = submit(srv2, "보 만들어", "req-aaaaaaaa0021")
    assert again[1]["duplicate"] is True and again[1]["job"]["job_id"] == a["job_id"]
    assert len([t for t in s2.turns if t.kind == "structure"]) == 1


def test_continue_from_selected_turn_creates_new_branch_and_keeps_original(env):
    p = Gated()
    p.gate.set()
    s, srv = env(p)
    wait_job(srv, submit(srv, "보 만들어", "req-aaaaaaaa0022")[1]["job"]["job_id"])
    wait_job(srv, submit(srv, "하중 500N으로 바꿔", "req-aaaaaaaa0023")[1]["job"]["job_id"])
    assert call(srv, "POST", "/api/thread/continue", {"turn": 1})[0] == 200
    assert call(srv, "POST", "/api/thread/continue", {"turn": 99})[0] == 400
    assert call(srv, "POST", "/api/thread/continue", {"turn": True})[0] == 400
    wait_job(srv, submit(srv, "안녕", "req-aaaaaaaa0024")[1]["job"]["job_id"])
    assert [t.seq for t in s.turns] == [1, 2, 3] and s.turns[2].prev == 1 and s.turns[1].prev == 1       # 원래 흐름(2)은 남고 3은 1 뒤의 새 갈래
    assert call(srv, "GET", "/api/state")[1]["thread"] == 1

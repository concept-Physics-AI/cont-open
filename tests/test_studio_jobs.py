"""U2: 모델 실행과 화면 상태 조회 분리, 작업 ID·대기열·취소·중복 제출·재시작·GPU 교대 실패.
여기의 공급자·생성기는 **의도적으로 멈출 수 있는 가짜**이며 실제 모델 시험이 아니다. 실제 모델 확인은 tools/acceptance/u2_screen.py와 화면 인수 기록으로 따로 한다."""
import http.client
import json
import threading
import time

import pytest

from cont.dialogue import studio_chat as sc
from cont.dialogue import studio_jobs as sj
from cont.dialogue.serve_studio import make_server
from cont.generation import GenerationCancelled, get_generator
from cont.llm.base import LLMResponse

IMG = json.dumps({"make_image": {"prompt": "a steaming cup"}})


class Gated:
    """공급자: 정해 둔 답을 주되, gate가 열릴 때까지 멈춰 있을 수 있다. 동시에 몇 개가 실행되는지도 센다."""
    name = model = "gated"

    def __init__(self, *replies, gate=None):
        self.replies, self.gate = list(replies), gate
        self.started, self.running, self.max_running, self.calls = threading.Event(), 0, 0, 0
        self._m = threading.Lock()

    def complete(self, messages, **opts):
        with self._m:
            self.calls += 1
            self.running += 1
            self.max_running = max(self.max_running, self.running)
        self.started.set()
        try:
            if self.gate is not None:
                self.gate.wait(10)
            r = self.replies.pop(0)
            if isinstance(r, Exception):
                raise r
            return LLMResponse(r, "gated", "gated")
        finally:
            with self._m:
                self.running -= 1


class GatedGen:
    """생성기: gate가 열릴 때까지 멈춘다. supports_cancel이면 멈춘 동안 should_cancel을 보다가 GenerationCancelled를 던진다."""
    name, model, real = "gated-gen", "gated-gen", False

    def __init__(self, gate, supports_cancel=False, fail=None):
        self.gate, self.supports_cancel, self.fail = gate, supports_cancel, fail
        self.inner, self.started, self.calls = get_generator("fake"), threading.Event(), 0

    def generate(self, request, should_cancel=None):
        self.calls += 1
        self.started.set()
        t0 = time.time()
        while not self.gate.is_set() and time.time() - t0 < 10:
            if should_cancel is not None and should_cancel():
                raise GenerationCancelled("stop")
            time.sleep(0.01)
        if self.fail:
            raise self.fail
        return self.inner.generate(request)


def make(tmp_path, provider, generator=None, **kw):
    s = sc.StudioSession(provider, root=tmp_path, generator=generator, **kw)
    return s, make_server(s, 0)


@pytest.fixture
def stop():
    servers = []
    yield servers.append
    for s in servers:
        s.shutdown()
        s.server_close()


def serve(tmp_path, provider, stop, generator=None, **kw):
    s, srv = make(tmp_path, provider, generator, **kw)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    stop(srv)
    return s, srv


def call(srv, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    h = {"Content-Type": "application/json", **(headers or {})} if method == "POST" else dict(headers or {})
    c.request(method, path, json.dumps(body) if body is not None else None, h)
    r = c.getresponse()
    data = r.read()
    c.close()
    try:
        return r.status, json.loads(data)
    except ValueError:
        return r.status, data


def jobs_of(srv):
    return srv.studio_app.jobs


def wait_until(pred, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.01)
    return False


def test_state_images_and_old_results_answer_while_a_model_is_running(tmp_path, stop):
    gate = threading.Event()
    gate.set()
    p = Gated(IMG, IMG, gate=gate)
    gen = GatedGen(threading.Event())
    s, srv = serve(tmp_path, p, stop, gen)
    gen.gate.set()
    st, r = call(srv, "POST", "/api/turn", {"text": "그려줘", "wait": True})
    iid = r["turn"]["data"]["image"]["id"]
    gen.gate.clear()
    gen.started.clear()
    p.gate = None
    st, r2 = call(srv, "POST", "/api/turn", {"text": "또 그려줘", "request_id": "req-slow0001"})
    assert st == 202 and gen.started.wait(5) and wait_until(lambda: jobs_of(srv).get(r2["job"]["job_id"])["phase"] == "generating")
    lat = []
    for path in ("/api/state", "/api/images", f"/api/image/{iid}", f"/api/job/{r2['job']['job_id']}"):
        t0 = time.perf_counter()
        st, body = call(srv, "GET", path)
        lat.append(time.perf_counter() - t0)
        assert st == 200, path                                                               # 생성이 멈춰 있어도 응답한다
    assert max(lat) < 1.0, lat                                                              # 시험 환경의 느슨한 한도(목표값 아님). 실측은 화면 인수 기록에 따로 남긴다
    assert body["status"] == "running" and body["phase"] == "generating"
    state = call(srv, "GET", "/api/state")[1]
    assert [j["status"] for j in state["jobs"]["active"]] == ["running"] and len(state["turns"]) == 1
    gen.gate.set()
    assert jobs_of(srv).wait(r2["job"]["job_id"], 10)["status"] == "completed"


def test_model_runs_one_at_a_time_and_in_submission_order(tmp_path, stop):
    gate = threading.Event()
    p = Gated("첫째", "둘째", "셋째", gate=gate)
    s, srv = serve(tmp_path, p, stop)
    ids = [call(srv, "POST", "/api/turn", {"text": t, "request_id": f"req-order{n:04d}"})[1]["job"]["job_id"] for n, t in enumerate(["하나", "둘", "셋"])]
    assert p.started.wait(5)
    gate.set()
    for i in ids:
        assert jobs_of(srv).wait(i, 10)["status"] == "completed"
    assert p.max_running == 1                                                               # 모델은 한 번에 하나
    assert [t.text for t in s.turns] == ["하나", "둘", "셋"] and [t.reply for t in s.turns] == ["첫째", "둘째", "셋째"]


def test_queue_has_a_clear_upper_bound(tmp_path, stop):
    gate = threading.Event()
    p = Gated(*["답"] * 10, gate=gate)
    s, srv = serve(tmp_path, p, stop)
    srv.studio_app.jobs.queue_max = 2
    codes = [call(srv, "POST", "/api/turn", {"text": f"말{n}", "request_id": f"req-full{n:04d}"})[0] for n in range(5)]
    assert p.started.wait(5)
    assert codes[:3] == [202, 202, 202] or codes.count(202) == 3                            # 실행 1건 + 대기 2건
    assert 429 in codes
    st, body = call(srv, "POST", "/api/turn", {"text": "넘침", "request_id": "req-overflow"})
    assert st == 429 and "대기열" in body["error"]
    gate.set()


def test_same_request_id_returns_the_same_job_and_applies_once(tmp_path, stop):
    gate = threading.Event()
    p = Gated("한 번만", gate=gate)
    s, srv = serve(tmp_path, p, stop)
    st1, a = call(srv, "POST", "/api/turn", {"text": "안녕", "request_id": "req-dupe0001"})
    st2, b = call(srv, "POST", "/api/turn", {"text": "안녕", "request_id": "req-dupe0001"})        # 응답을 잃어 다시 보낸 경우
    assert st1 == 202 and st2 == 200 and b["duplicate"] is True and a["job"]["job_id"] == b["job"]["job_id"]
    gate.set()
    assert jobs_of(srv).wait(a["job"]["job_id"], 10)["status"] == "completed"
    st3, c = call(srv, "POST", "/api/turn", {"text": "안녕", "request_id": "req-dupe0001"})        # 끝난 뒤에 다시 보내도 새 작업이 아니다
    assert st3 == 200 and c["duplicate"] and c["job"]["job_id"] == a["job"]["job_id"]
    assert p.calls == 1 and [t.text for t in s.turns] == ["안녕"]
    assert call(srv, "POST", "/api/turn", {"text": "다른 말", "request_id": "req-dupe0001"})[0] == 409   # 같은 ID에 다른 내용
    assert call(srv, "POST", "/api/turn", {"text": "안녕", "request_id": "bad id!"})[0] == 400


def test_intentional_regeneration_with_a_new_request_id_is_a_new_job(tmp_path, stop):
    p = Gated("하나", "둘")
    s, srv = serve(tmp_path, p, stop)
    a = call(srv, "POST", "/api/turn", {"text": "같은 말", "request_id": "req-regen001", "wait": True})[1]
    b = call(srv, "POST", "/api/turn", {"text": "같은 말", "request_id": "req-regen002", "wait": True})[1]
    assert a["job"]["job_id"] != b["job"]["job_id"] and len(s.turns) == 2 and p.calls == 2


def test_cancel_queued_job_never_runs_the_model(tmp_path, stop):
    gate = threading.Event()
    p = Gated("첫째", "셋째", gate=gate)
    s, srv = serve(tmp_path, p, stop)
    a = call(srv, "POST", "/api/turn", {"text": "하나", "request_id": "req-cq000001"})[1]["job"]
    assert p.started.wait(5)
    b = call(srv, "POST", "/api/turn", {"text": "둘", "request_id": "req-cq000002"})[1]["job"]
    c = call(srv, "POST", "/api/turn", {"text": "셋", "request_id": "req-cq000003"})[1]["job"]
    st, r = call(srv, "POST", f"/api/job/{b['job_id']}/cancel", {})
    assert st == 200 and r["job"]["status"] == "cancelled"                                  # 표시 상태
    gate.set()
    assert jobs_of(srv).wait(c["job_id"], 10)["status"] == "completed"
    assert p.calls == 2 and [t.text for t in s.turns] == ["하나", "셋"]                      # 실제로도 실행되지 않았다
    assert jobs_of(srv).get(a["job_id"])["status"] == "completed"


def test_cancel_running_without_interrupt_support_says_waiting_and_discards_the_late_result(tmp_path, stop):
    gate = threading.Event()
    p = Gated("늦게 온 답", gate=gate)
    s, srv = serve(tmp_path, p, stop)
    a = call(srv, "POST", "/api/turn", {"text": "하나", "request_id": "req-cr000001"})[1]["job"]
    assert p.started.wait(5)
    st, r = call(srv, "POST", f"/api/job/{a['job_id']}/cancel", {})
    assert r["job"]["status"] == "cancel_requested" and r["job"]["cancel_mode"] == "wait_for_current"      # '취소 요청됨·현재 계산 종료 대기'
    assert any("끝나기를 기다립니다" in n for n in r["job"]["notes"])
    gate.set()
    done = jobs_of(srv).wait(a["job_id"], 10)
    assert done["status"] == "cancelled" and s.turns == []                                  # 늦게 도착한 답은 대화에 반영되지 않는다
    assert call(srv, "GET", "/api/state")[1]["turns"] == []


def test_cancel_running_image_interrupts_a_generator_that_supports_it_and_writes_no_file(tmp_path, stop):
    gate = threading.Event()
    gen = GatedGen(gate, supports_cancel=True)
    p = Gated(IMG)
    s, srv = serve(tmp_path, p, stop, gen)
    a = call(srv, "POST", "/api/turn", {"text": "그려줘", "request_id": "req-ci000001"})[1]["job"]
    assert gen.started.wait(5) and wait_until(lambda: jobs_of(srv).get(a["job_id"])["cancel_mode"] == "interrupt")
    r = call(srv, "POST", f"/api/job/{a['job_id']}/cancel", {})[1]
    assert r["job"]["status"] == "cancel_requested" and r["job"]["cancel_mode"] == "interrupt"
    done = jobs_of(srv).wait(a["job_id"], 10)
    assert done["status"] == "cancelled" and s.turns == [] and not (tmp_path / "images").exists()
    assert not gate.is_set()                                                                # 끝까지 계산하지 않고 중간에 멈췄다


def test_cancel_after_result_is_being_committed_is_refused_not_pretended(tmp_path, stop):
    gate = threading.Event()
    gate.set()
    p = Gated("답")
    s, srv = serve(tmp_path, p, stop)
    a = call(srv, "POST", "/api/turn", {"text": "하나", "request_id": "req-cc000001", "wait": True})[1]["job"]
    r = call(srv, "POST", f"/api/job/{a['job_id']}/cancel", {})[1]["job"]
    assert r["status"] == "completed" and len(s.turns) == 1                                 # 이미 끝난 작업은 그대로
    assert call(srv, "POST", "/api/job/job-000000000000/cancel", {})[0] == 404


def test_failure_keeps_earlier_results_and_the_next_request_still_works(tmp_path, stop):
    gen_gate = threading.Event()
    gen_gate.set()
    gen = GatedGen(gen_gate, fail=RuntimeError("CUDA out of memory"))
    released = []
    p = Gated(IMG, "다음 대화", IMG)
    s, srv = serve(tmp_path, p, stop, gen, after_image=lambda: released.append(1))
    first = call(srv, "POST", "/api/turn", {"text": "그려줘", "request_id": "req-fail0001", "wait": True})[1]
    assert first["job"]["status"] == "failed" and "이미지를 만들지 못했습니다" in first["turn"]["reply"]
    assert any("GPU 메모리 부족" in n and "다시 시도하거나" in n for n in first["job"]["notes"])        # 메모리 부족은 반복 재시도하지 않는다
    assert gen.calls == 1 and released == [1]                                               # 한 번만 시도하고 모델은 해제했다
    gen.fail = None
    nxt = call(srv, "POST", "/api/turn", {"text": "그다음은?", "request_id": "req-fail0002", "wait": True})[1]
    assert nxt["job"]["status"] == "completed" and nxt["turn"]["kind"] == "chat"
    ok = call(srv, "POST", "/api/turn", {"text": "다시 그려줘", "request_id": "req-fail0003", "wait": True})[1]
    assert ok["job"]["status"] == "completed" and ok["turn"]["kind"] == "image"


def test_gpu_exchange_failures_are_written_to_the_job_record_not_swallowed(tmp_path, stop):
    gate = threading.Event()
    gate.set()

    def bad_before():
        raise RuntimeError("unload failed")

    def bad_after():
        raise RuntimeError("release failed")

    p = Gated(IMG)
    s, srv = serve(tmp_path, p, stop, GatedGen(gate), before_image=bad_before, after_image=bad_after)
    r = call(srv, "POST", "/api/turn", {"text": "그려줘", "request_id": "req-gpu00001", "wait": True})[1]
    notes = " | ".join(r["job"]["notes"])
    assert "LLM 해제 실패" in notes and "이미지 모델 해제 실패" in notes
    assert r["job"]["status"] == "completed" and r["turn"]["kind"] == "image"                # 생성은 한 번 시도했고 결과는 정상


def test_phases_are_only_the_observable_ones(tmp_path, stop):
    seen = []
    gate = threading.Event()
    gate.set()

    class Spy(GatedGen):
        def generate(self, request, should_cancel=None):
            seen.append(jobs_of(srv).snapshot()["active"][0]["phase"])
            return super().generate(request, should_cancel)

    p = Gated(IMG)
    s, srv = serve(tmp_path, p, stop, Spy(gate), before_image=lambda: seen.append(jobs_of(srv).snapshot()["active"][0]["phase"]))
    r = call(srv, "POST", "/api/turn", {"text": "그려줘", "wait": True})[1]
    assert seen == ["model_prep", "generating"] and r["job"]["phase"] is None and r["job"]["status"] == "completed"
    assert all(k not in r["job"] for k in ("progress", "percent"))                           # 임의의 진행률은 없다


def test_job_records_survive_turn_truncation_so_request_ids_still_dedupe(tmp_path, stop, monkeypatch):
    monkeypatch.setattr(sc, "MAX_TURNS_KEPT", 2)
    p = Gated("1", "2", "3", "4")
    s, srv = serve(tmp_path, p, stop)
    for n in range(4):
        call(srv, "POST", "/api/turn", {"text": f"말{n}", "request_id": f"req-trunc{n:04d}", "wait": True})
    assert len(json.loads((tmp_path / "studio_chat.json").read_text(encoding="utf-8"))["turns"]) == 2          # 대화는 잘린다
    st, again = call(srv, "POST", "/api/turn", {"text": "말0", "request_id": "req-trunc0000"})
    assert st == 200 and again["duplicate"] and p.calls == 4                                              # 작업 기록은 남아 중복 생성하지 않는다
    assert len(json.loads((tmp_path / "studio_jobs.json").read_text(encoding="utf-8"))["jobs"]) == 4


def test_restart_marks_unfinished_jobs_interrupted_and_never_reruns_them(tmp_path, stop):
    gate = threading.Event()
    p = Gated("끝내지 못한 답", gate=gate)
    s, srv = serve(tmp_path, p, stop)
    a = call(srv, "POST", "/api/turn", {"text": "하나", "request_id": "req-rest0001"})[1]["job"]
    b = call(srv, "POST", "/api/turn", {"text": "둘", "request_id": "req-rest0002"})[1]["job"]
    assert p.started.wait(5)
    # 서버가 꺼졌다가 같은 폴더로 다시 켜진다(이전 프로세스는 멈춘 채 남아 있어도 새 프로세스는 파일만 본다)
    p2 = Gated("새 답")
    s2 = sc.StudioSession(p2, root=tmp_path)
    jobs2 = sj.StudioJobs(tmp_path, lambda j, c: (_ for _ in ()).throw(AssertionError("재실행하면 안 된다")))
    snap = jobs2.snapshot()
    assert snap["active"] == [] and {j["job_id"]: j["status"] for j in snap["recent"]} == {a["job_id"]: "interrupted", b["job_id"]: "interrupted"}
    assert all("자동으로 다시 실행하지 않았습니다" in " ".join(j["notes"]) for j in snap["recent"])
    assert p2.calls == 0 and s2.turns == []
    same, created = jobs2.submit("하나", "req-rest0001")                                     # 같은 요청 ID를 다시 보내도 자동 재실행이 아니다
    assert created is False and same["status"] == "interrupted"
    jobs2.close()
    gate.set()


def test_job_file_problems_are_reported_not_hidden(tmp_path):
    (tmp_path / "studio_jobs.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(sj.JobError):
        sj.StudioJobs(tmp_path, lambda j, c: ({}, None))
    (tmp_path / "studio_jobs.json").write_text(json.dumps({"schema": 9, "jobs": []}), encoding="utf-8")
    with pytest.raises(sj.JobError):
        sj.StudioJobs(tmp_path, lambda j, c: ({}, None))


def test_diffusers_stops_between_steps_when_asked(tmp_path):
    from cont.generation.diffusers_gen import Diffusers
    from cont.generation import ImageRequest

    class Pipe:
        def __call__(self, **kw):
            cb = kw["callback_on_step_end"]
            for step in range(5):
                cb(self, step, 0, {})
            raise AssertionError("취소되지 않았다")

    d = Diffusers("t", "m", loader=lambda *a, **k: Pipe(), generator_factory=lambda seed: None)
    asked = {"n": 0}

    def should_cancel():
        asked["n"] += 1
        return asked["n"] >= 2

    with pytest.raises(GenerationCancelled):
        d.generate(ImageRequest(prompt="x"), should_cancel=should_cancel)
    assert asked["n"] == 2 and d.supports_cancel is True

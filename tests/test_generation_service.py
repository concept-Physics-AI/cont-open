"""이미지 생성 서비스 + 원격 생성기 + GPU 게이트. 실제 모델 없이: 서비스·게이트·취소·대체 금지·실패 처리를 확인한다(실제 SDXL 생성은 별도 인수)."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from cont_models.generation import GenerationCancelled, GenerationError, ImageRequest
from cont_models.generation.providers import png_bytes
from cont_models.generation.remote import Remote
from cont_models.generation.base import ImageResult
from cont_models.generation.service import Gate, GateBusy, ImageService, make_proxy, make_server


class StubGen:
    """실제 모델 대역(real=True로 보고하는 시험용 생성기). 단계 사이에서 취소를 확인한다."""
    name, model, supports_cancel, capabilities = "stub", "stub-weights", True, frozenset({"create"})

    def __init__(self, real=True, steps=5, delay=0.05, fail=None):
        self.real, self.steps, self.delay, self.fail, self.released, self.calls = real, steps, delay, fail, 0, 0

    def generate(self, request, should_cancel=None):
        self.calls += 1
        for _ in range(self.steps):
            time.sleep(self.delay)
            if should_cancel and should_cancel():
                raise GenerationCancelled("c")
        if self.fail:
            raise self.fail
        return ImageResult(png=png_bytes(64, 64, (request.seed % 255, 80, 120)), width=64, height=64, model=self.name, weights=self.model, seed=request.seed, real=self.real, params={"steps": self.steps})

    def release(self):
        self.released += 1


class FakeOllama(BaseHTTPRequestHandler):
    log = []
    hold = None

    def log_message(self, *a):
        pass

    def do_GET(self):
        FakeOllama.log.append(("GET", self.path))
        raw = json.dumps({"models": [{"name": "gpt-oss:20b"}]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); body = self.rfile.read(n)
        FakeOllama.log.append(("POST", self.path, json.loads(body or b"{}")))
        if FakeOllama.hold is not None and self.path.endswith("/chat/completions"):
            FakeOllama.hold.wait(10)
        raw = b'{"ok":1}'
        self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)


def _serve(srv):
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]


@pytest.fixture
def stack():
    FakeOllama.log, FakeOllama.hold = [], None
    up = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama); up_port = _serve(up)
    gate = Gate(wait_s=5)
    proxy = make_proxy(0, f"http://127.0.0.1:{up_port}", gate); proxy_port = _serve(proxy)
    gen = StubGen()
    svc = ImageService(gen, gate, f"http://127.0.0.1:{up_port}")
    srv = make_server(0, svc); port = _serve(srv)
    yield dict(gate=gate, gen=gen, svc=svc, url=f"http://127.0.0.1:{port}", proxy=proxy_port, up=up_port)
    for s in (srv, proxy, up):
        s.shutdown(); s.server_close()


def test_remote_generates_real_image_and_records_trace(stack):
    g = Remote("sdxl_remote", url=stack["url"], poll_s=0.05)
    assert g.probe()["state"] == "ready"
    res = g.generate(ImageRequest(prompt="a cup", width=64, height=64, seed=7))
    assert res.real and res.png.startswith(b"\x89PNG") and res.seed == 7 and res.weights == "stub-weights"
    assert res.params["via"] == "remote" and "waited_dialogue_s" in res.params["service_timings"]
    assert stack["gen"].released == 1                                           # 생성 뒤 이미지 모델을 GPU에서 내렸다
    assert ("POST", "/api/generate", {"model": "gpt-oss:20b", "keep_alive": 0}) in FakeOllama.log   # 대화 모델을 먼저 내렸다


def test_stand_in_or_failure_is_never_replaced_by_another_image(stack):
    stack["gen"].real = False
    with pytest.raises(GenerationError, match="실제 모델이 아닌"):
        Remote("r", url=stack["url"], poll_s=0.05).generate(ImageRequest(prompt="x", width=64, height=64))
    stack["gen"].real, stack["gen"].fail = True, MemoryError("CUDA out of memory")
    with pytest.raises(GenerationError, match="oom"):
        Remote("r", url=stack["url"], poll_s=0.05).generate(ImageRequest(prompt="x", width=64, height=64))
    assert stack["svc"].last_failed["code"] == "oom"
    with pytest.raises(GenerationError, match="연결하지 못했습니다"):               # 서비스가 꺼져 있으면 접수 전 실패
        Remote("r", url="http://127.0.0.1:9", poll_s=0.05).generate(ImageRequest(prompt="x", width=64, height=64))
    assert Remote("r", url="http://127.0.0.1:9").probe()["state"] == "unreachable"


def test_running_dialogue_is_not_killed_image_waits_and_new_chat_queues(stack):
    FakeOllama.hold = threading.Event()
    res = {}
    t = threading.Thread(target=lambda: res.setdefault("chat", __import__("urllib.request").request.urlopen(__import__("urllib.request").request.Request(
        f"http://127.0.0.1:{stack['proxy']}/v1/chat/completions", data=b'{"m":1}', method="POST"), timeout=20).status))
    t.start(); time.sleep(0.3)
    assert stack["gate"].snapshot()["chat_in_flight"] == 1
    g = Remote("r", url=stack["url"], poll_s=0.05); out = {}
    ti = threading.Thread(target=lambda: out.setdefault("img", g.generate(ImageRequest(prompt="x", width=64, height=64))))
    ti.start(); time.sleep(0.6)
    jid = stack["svc"].order[-1]
    assert stack["svc"].jobs[jid]["status"] == "waiting_dialogue" and stack["gen"].calls == 0       # 대화가 끝나기 전에는 시작하지 않는다
    assert not any(e[1] == "/api/generate" for e in FakeOllama.log if e[0] == "POST")             # 진행 중인 대화 중에는 모델을 내리지 않는다
    FakeOllama.hold.set(); t.join(10); ti.join(15)
    assert res["chat"] == 200 and out["img"].real                                                  # 대화는 정상 완료, 그 뒤 이미지 생성


def test_image_gives_up_when_dialogue_never_ends_without_killing_it():
    g = Gate(wait_s=0.5); g.enter_chat()
    with pytest.raises(GateBusy):
        g.begin_image()
    assert g.snapshot() == {"chat_in_flight": 1, "image_pending": False}                            # 대화는 그대로, 새 대화도 다시 열림
    g.leave_chat()


def test_cancel_queued_and_running_jobs(stack):
    g = Remote("r", url=stack["url"], poll_s=0.05); stack["gen"].steps, stack["gen"].delay = 40, 0.05
    flag = {"c": False}
    threading.Timer(0.8, lambda: flag.__setitem__("c", True)).start()
    with pytest.raises(GenerationCancelled):
        g.generate(ImageRequest(prompt="x", width=64, height=64), should_cancel=lambda: flag["c"])
    assert stack["svc"].jobs[stack["svc"].order[-1]]["status"] == "cancelled"
    assert stack["gen"].released >= 1


def test_duplicate_request_id_and_queue_limit(stack):
    stack["gen"].steps, stack["gen"].delay = 30, 0.05
    a = stack["svc"].submit({"prompt": "a", "width": 64, "height": 64, "request_id": "same-0001"})
    b = stack["svc"].submit({"prompt": "a", "width": 64, "height": 64, "request_id": "same-0001"})
    assert b["duplicate"] and b["job"] == a["job"]
    for i in range(4):
        r = stack["svc"].submit({"prompt": "q", "width": 64, "height": 64, "request_id": f"q-{i:04d}"})
    assert r["status"] == 429
    assert stack["svc"].submit({"prompt": "", "width": 64, "height": 64})["status"] == 400
    for j in list(stack["svc"].order):
        stack["svc"].cancel(j)

"""대화 AI 연결 상태: 연결이 없으면 접수하지 않고(503 ai_unavailable), 읽기 API는 그대로 동작한다.
여기의 공급자는 연결 여부를 바꿀 수 있는 **시험용 대역**이며 실제 모델 시험이 아니다. 실제 확인은 공개 주소에서 터널을 끊고 한 시험 기록으로 따로 한다."""
import http.client
import json
import threading

from cont.dialogue import studio_chat as sc
from cont.dialogue.serve_studio import make_server
from cont_models.llm.base import LLMResponse


class Flip:
    name, model = "flip", "flip-1"

    def __init__(self):
        self.up, self.calls = True, 0

    def ping(self, timeout=3.0):
        return (True, "ok") if self.up else (False, "URLError")

    def complete(self, messages, **opts):
        self.calls += 1
        return LLMResponse("네", "flip", "flip-1")


def _req(port, m, p, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request(m, p, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"{}")


def _serve(tmp_path, prov):
    srv = make_server(sc.StudioSession(prov, root=tmp_path), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_status_and_refuse_when_unreachable(tmp_path):
    prov = Flip()
    srv = _serve(tmp_path, prov)
    try:
        port = srv.server_address[1]
        s, d = _req(port, "GET", "/api/ai/status")
        assert s == 200 and d["state"] == "ready" and d["model"] == "flip-1"
        prov.up = False
        srv.studio_app._ai_cache = None                       # 5초 캐시를 비워 즉시 확인
        s, d = _req(port, "GET", "/api/ai/status")
        assert d["state"] == "unreachable" and d["reason"] == "URLError"
        s, d = _req(port, "POST", "/api/turn", {"text": "안녕"})
        assert s == 503 and d["code"] == "ai_unavailable" and prov.calls == 0
        assert _req(port, "GET", "/api/projects")[0] == 200   # 읽기는 유지
        prov.up = True
        srv.studio_app._ai_cache = None
        s, d = _req(port, "POST", "/api/turn", {"text": "안녕"})
        assert s == 202
    finally:
        srv.shutdown()


def test_echo_is_test_mode(tmp_path):
    from cont_models.llm import get_provider
    srv = _serve(tmp_path, get_provider("echo"))
    try:
        assert _req(srv.server_address[1], "GET", "/api/ai/status")[1]["state"] == "test_mode"
    finally:
        srv.shutdown()


def test_probe_distinguishes_service_model_and_loaded():
    """OpenAI 호환 서버 대역: /v1/models에 모델이 없으면 model_missing, 있으면 ready, /api/ps로 적재 여부를 구분한다(생성 요청은 보내지 않음)."""
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from cont_models.llm.providers import OpenAICompatible
    state = {"models": ["other"], "loaded": []}
    hits = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            if self.path == "/v1/models":
                body = {"data": [{"id": m} for m in state["models"]]}
            elif self.path == "/api/ps":
                body = {"models": [{"name": m} for m in state["loaded"]]}
            else:
                self.send_response(404); self.end_headers(); return
            raw = json.dumps(body).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

        def do_POST(self):
            hits.append("POST " + self.path); self.send_response(500); self.end_headers()

        def log_message(self, *_):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        p = OpenAICompatible("t", "gpt-oss:20b", f"http://127.0.0.1:{srv.server_address[1]}/v1")
        pr = p.probe()
        assert pr["service"] and pr["model_present"] is False and p.ping() == (False, "model_missing")
        state["models"], state["loaded"] = ["gpt-oss:20b"], []
        pr = p.probe()
        assert pr["model_present"] is True and pr["loaded"] is False and p.ping() == (True, "ok")
        state["loaded"] = ["gpt-oss:20b"]
        assert p.probe()["loaded"] is True
        assert not any(h.startswith("POST") for h in hits)        # 상태 확인은 생성 요청을 보내지 않는다
    finally:
        srv.shutdown()
    dead = OpenAICompatible("t", "m", "http://127.0.0.1:9/v1").probe(timeout=1.0)
    assert dead["service"] is False and dead["reason"]


def test_status_query_never_generates_or_writes(tmp_path):
    """상태 조회는 생성(complete)을 부르지 않고 사용자 데이터를 바꾸지 않는다."""
    prov = Flip()
    srv = _serve(tmp_path, prov)
    try:
        before = sorted(p.name for p in tmp_path.rglob("*") if p.is_file())
        for _ in range(3):
            srv.studio_app._ai_cache = None
            assert _req(srv.server_address[1], "GET", "/api/ai/status")[0] == 200
        assert prov.calls == 0
        assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == before
    finally:
        srv.shutdown()


def test_status_reports_image_service_state_without_generating():
    """이미지 생성기의 상태는 probe로만 읽고 생성 요청을 만들지 않는다. 생성기 없음·연결 안 됨·실제 준비됨을 구분한다."""
    from types import SimpleNamespace
    from cont.dialogue.serve_studio import StudioApp
    from cont.dialogue.studio_chat import StudioSession
    from cont_models.generation.remote import Remote
    import inspect
    src = inspect.getsource(StudioApp.ai_status)
    assert "gen.probe()" in src and ".generate(" not in src
    assert Remote("r", url="http://127.0.0.1:9").probe()["state"] == "unreachable"

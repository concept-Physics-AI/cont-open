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

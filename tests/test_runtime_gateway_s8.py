"""통합 주소(게이트웨이)를 거쳐도 엔진(S8) 패널이 같은 출처에서 동작함: 검사→실행→저장 결과 읽기. S8 응답은 테스트 모드 서비스."""
import http.client, json, threading, time
import pytest
from cont.runtime_gateway import make_gateway
from test_s8_connection import INP, NoLLM, NoGen, serve, fake  # noqa: F401
from cont.dialogue import studio_chat as sc


def test_s8_panel_api_through_gateway(tmp_path, fake):  # noqa: F811
    srv, port = serve(tmp_path, fake.url)
    gate = make_gateway(0, {"studio": port, "physics": port, "fab": port}, {}, "https://cont.test")
    threading.Thread(target=gate.serve_forever, daemon=True).start()

    def req(method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", gate.server_port)
        h = {"Host": "cont.test", "Content-Type": "application/json", "Origin": "https://cont.test"}
        c.request(method, path, json.dumps(body) if body is not None else None, h)
        r = c.getresponse(); v = (r.status, json.loads(r.read())); c.close(); return v
    try:
        assert req("GET", "/api/s8/config")[1]["configured"] is True
        st, chk = req("POST", "/api/s8/check", {"input": INP}); assert st == 200 and chk["ok"]
        st, run = req("POST", "/api/s8/run", {"input": INP}); assert st in (200, 202)
        rid = run["record_id"]
        end = time.time() + 15
        while time.time() < end:
            st, rec = req("GET", "/api/s8/run/" + rid)
            if rec["status"] == "succeeded": break
            time.sleep(0.05)
        assert rec["status"] == "succeeded" and rec["unit"] == "K"
        before = fake.call_count()
        assert req("GET", "/api/s8/run/" + rid)[1]["status"] == "succeeded"
        assert fake.call_count() == before
    finally:
        gate.shutdown(); gate.server_close(); srv.shutdown(); srv.server_close()

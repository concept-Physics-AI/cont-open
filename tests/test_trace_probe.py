"""추적 연결 확인용 전용 진단 시험. CONT_TRACE_PROBE=1일 때만 일부러 실패한다(평소·필수 CI에서는 건너뜀).
시나리오: 두 컨텍스트(직접 만든 것)를 열고, 하나는 일찍 닫은 뒤, 다른 하나에서 페이지 열기 → 입력 → 서버 요청 → 의도적 assertion 실패.
같은 요청 식별값이 trace(네트워크)와 서버 로그에 남고, JUnit에는 같은 assertion 실패가 남는지는 tools/check_trace_probe.py가 확인한다."""
from __future__ import annotations

import http.server
import os
import threading

import pytest

pytestmark = pytest.mark.browser
REQ_ID = "probe-req-7f3a"


@pytest.fixture(scope="module")
def br():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture()
def probe_server():
    log = os.path.join(os.environ.get("CONT_TRACE_DIR") or ".", "server-probe.log")

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            rid = self.headers.get("X-Request-Id", "-")
            with open(log, "a", encoding="utf-8") as f:
                f.write(f"utc={__import__('datetime').datetime.utcnow().isoformat()}Z path={self.path} request_id={rid}\n")
            body = b'{"ok": true, "value": 41}'
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        def do_POST(self):
            return self.do_GET()

        def log_message(self, *a):
            pass

    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown(); s.server_close()


@pytest.mark.skipif(os.environ.get("CONT_TRACE_PROBE") != "1", reason="[allowed-skip] 추적 확인 전용: 일부러 실패하는 시험이라 전용 진단 작업(trace-probe)에서만 CONT_TRACE_PROBE=1로 돈다")
def test_trace_probe_fails_on_purpose(br, probe_server):
    early = br.new_context()                       # 일찍 닫는 컨텍스트: 실패 판정 전에 닫아도 trace가 남아야 한다
    ep = early.new_page(); ep.goto(probe_server + "/early"); early.close()
    ctx = br.new_context()
    pg = ctx.new_page()
    pg.goto(probe_server + "/open")                    # 같은 출처에서 요청해 사전 요청(CORS) 실패가 의도한 실패를 가리지 않게 한다
    pg.evaluate("document.body.innerHTML='<input id=q><div id=out></div>'")
    pg.fill("#q", "압력 비교")
    pg.evaluate("async (u)=>{const r=await fetch(u+'/ping',{headers:{'X-Request-Id':'" + REQ_ID + "'}});document.getElementById('out').textContent=(await r.json()).value}", probe_server)
    assert pg.inner_text("#out") == "42", "의도적 실패: 서버가 준 값은 41이다"

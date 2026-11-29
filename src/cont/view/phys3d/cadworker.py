"""승인된 CAD 계산 환경에서 도는 작업자. 이 PC에서 OCP를 쓸 수 없을 때 뷰어 서버가 작업을 보낸다.

    python -m cont.view.phys3d.cadworker --port 8811 [--host 0.0.0.0 --token <비밀값>]

OCP가 있는 환경(예: 별도로 승인된 Linux/WSL/서버)에서만 실행한다. 보안 기능을 끄거나 우회하지 않는다.
loopback 밖으로 열 때는 토큰이 필수다. 토큰 값은 환경 변수 CONT_CAD_TOKEN로만 받는다(명령줄·저장소에 쓰지 않는다).
"""
from __future__ import annotations

import argparse
import json
import os
import platform
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cont.view.phys3d import cad, cadjob
from cont.view.phys3d.jobs import JobStore


def make_worker(host: str = "127.0.0.1", port: int = 8811, token: str = "") -> ThreadingHTTPServer:
    if host not in ("127.0.0.1", "localhost", "::1") and not token:
        raise SystemExit("loopback 밖으로 열려면 CONT_CAD_TOKEN이 필요합니다")
    store = JobStore(cadjob.run_spec, max_parallel=2)

    class H(BaseHTTPRequestHandler):
        def _json(self, code: int, obj: object) -> None:
            b = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            try:
                self.wfile.write(b)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _auth(self) -> bool:
            if token and self.headers.get("Authorization") != "Bearer " + token:
                self._json(401, {"error": "인증이 필요합니다"})
                return False
            return True

        def do_GET(self) -> None:  # noqa: N802
            if not self._auth():
                return
            if self.path == "/health":
                return self._json(200, {"ok": cad.available(), "kernel": "OCP(OpenCascade)" if cad.available() else None, "host": platform.node(), "python": platform.python_version(), "os": platform.system()})
            if self.path.startswith("/job/"):
                j = store.get(self.path.split("/")[2])
                return self._json(200, j.view()) if j else self._json(404, {"error": "작업을 찾을 수 없습니다"})
            self._json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if not self._auth():
                return
            if self.path == "/job":
                if not cad.available():
                    return self._json(503, {"error": "이 작업자에서 OCP를 쓸 수 없습니다"})
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > 100000:
                        return self._json(413, {"error": "요청이 너무 큽니다"})
                    spec = json.loads(self.rfile.read(n) or b"{}")["spec"]
                except (ValueError, KeyError):
                    return self._json(400, {"error": "spec이 필요합니다"})
                return self._json(200, {"id": store.submit(spec).id})
            if self.path.startswith("/job/") and self.path.endswith("/cancel"):
                j = store.cancel(self.path.split("/")[2])
                return self._json(200, j.view(False)) if j else self._json(404, {"error": "작업을 찾을 수 없습니다"})
            self._json(404, {"error": "not found"})

        def log_message(self, *_: object) -> None:
            pass

    return ThreadingHTTPServer((host, port), H)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8811)
    a = ap.parse_args(argv)
    srv = make_worker(a.host, a.port, os.environ.get("CONT_CAD_TOKEN", ""))
    print(f"CAD 작업자 http://{a.host}:{srv.server_address[1]}  OCP={'있음' if cad.available() else '없음'}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

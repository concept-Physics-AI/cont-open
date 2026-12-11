"""브라우저 임시 보관의 사용자 범위(/__scope): 3D 화면 서버를 로그인 앞단 없이 직접 띄운 실행만 'local'을 답한다. 앞단 뒤에서는 답하지 않는다(앞단이 사용자별 값을 준다)."""
import http.client
import threading

from cont.view.phys3d.server import make_server


def _get(port):
    c = http.client.HTTPConnection("127.0.0.1", port)
    c.request("GET", "/__scope")
    r = c.getresponse()
    out = (r.status, r.read())
    c.close()
    return out


def test_scope_is_local_only_without_the_login_front(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    srv = make_server(0, "scope-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.delenv("CONT_BEHIND_FRONT", raising=False)
        assert _get(srv.server_port) == (200, b'{"scope":"local"}')
        monkeypatch.setenv("CONT_BEHIND_FRONT", "1")
        assert _get(srv.server_port)[0] == 404
    finally:
        srv.shutdown()
        srv.server_close()

"""Physics 서버를 실제로 띄워 HTTP 응답을 확인한다(모듈 임포트만이 아니라 기동·응답·두 창 저장 충돌까지)."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest

from cont.view.phys3d.server import make_server

STATE = {"kind": "heat", "params": {"heat": {"lx": 100, "ly": 60, "thickness": 10}}, "messages": [{"cls": "u", "text": "안녕"}]}


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    srv = make_server(0, "test")
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


def _get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.status, r.read()


def _post(url, obj):
    req = urllib.request.Request(url, data=json.dumps(obj).encode(), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_server_boots_and_serves_page_and_identity(base):
    st, body = _get(base + "/")
    assert st == 200 and len(body) > 1000
    st, body = _get(base + "/api/info")
    ident = json.loads(body)
    assert st == 200 and ident["code_sha"] and "module_path" not in ident and "pid" not in ident


def test_two_windows_cannot_overwrite_each_other(base):
    st, a = _post(base + "/api/session", {"state": STATE})
    assert st == 200 and a["revision"] == 1
    sid = a["id"]
    st, b1 = _post(base + "/api/session", {"id": sid, "base_revision": 1, "state": {**STATE, "messages": [{"cls": "u", "text": "창1"}]}})   # 창 1
    assert st == 200 and b1["revision"] == 2
    st, c = _post(base + "/api/session", {"id": sid, "base_revision": 1, "state": {**STATE, "messages": [{"cls": "u", "text": "창2"}]}})   # 창 2는 오래된 revision
    assert st == 409 and c["current_revision"] == 2
    st, body = _get(base + "/api/session?id=" + sid)
    saved = json.loads(body)
    assert saved["revision"] == 2 and saved["state"]["messages"][0]["text"] == "창1"        # 창 2가 창 1을 덮어쓰지 않았다
    st, d = _post(base + "/api/session", {"id": sid, "base_revision": 2, "state": STATE})    # 최신을 받은 뒤에는 저장된다
    assert st == 200 and d["revision"] == 3


def test_save_without_revision_on_existing_session_is_rejected(base):
    _, a = _post(base + "/api/session", {"state": STATE})
    st, _ = _post(base + "/api/session", {"id": a["id"], "state": STATE})
    assert st == 409

"""공개 실행 앞단: 초대 로그인·세션·사용자별 작업 공간 격리·재시작 뒤 데이터 유지. 워커는 시험용 작은 서버(실제 Studio가 아님)."""
import http.client
import re
import urllib.parse
import json
import sys
import threading
from pathlib import Path

import pytest

from cont.public_front import AuthStore, Workers, cleanup_test, make_front

STUB = r'''
import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
port, root = int(sys.argv[1]), sys.argv[2]
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def go(self):
        n = int(self.headers.get("Content-Length") or 0); b = self.rfile.read(n)
        if self.path == "/healthz": out = {"ok": 1}
        elif self.path == "/api/activity": out = {"jobs_active": 1 if __import__("os").path.exists(root + "/busy.flag") else 0, "s8_active": 0}
        else:
            if self.command == "POST": open(root + "/note.txt", "wb").write(b)
            out = {"root": root, "path": self.path, "behind_front": __import__("os").environ.get("CONT_BEHIND_FRONT"), "cookie": self.headers.get("Cookie"), "note": open(root + "/note.txt", "rb").read().decode() if __import__("os").path.exists(root + "/note.txt") else None}
        raw = json.dumps(out).encode(); self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
    do_GET = do_POST = go
ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
'''


@pytest.fixture
def front(tmp_path):
    stub = tmp_path / "stub.py"
    stub.write_text(STUB, encoding="utf-8")
    store = AuthStore(tmp_path / "data")
    w = Workers(tmp_path / "data", "https://cont.test", lambda uid, port, studio, phys: [sys.executable, str(stub), str(port), str(studio)], max_workers=2)
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    srv = make_front(port, store, w, "https://cont.test", secure_cookie=True, legacy_admins={"admin@example.com"})
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield store, w, port
    srv.shutdown(); srv.server_close(); w.stop_all()


def req(port, method, path, body=None, cookie=None, host="cont.test", origin=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    h = {"Host": host}
    if cookie: h["Cookie"] = "cont_session=" + cookie
    if origin: h["Origin"] = origin
    c.request(method, path, body, h)
    r = c.getresponse(); data = r.read(); hd = dict((k.lower(), v) for k, v in r.getheaders()); c.close()
    return r.status, data, hd


def login(store, port, email):
    tok = store.invite(email)
    st, _, _ = req(port, "GET", "/join?token=" + tok)
    st, _, hd = req(port, "POST", "/join?token=" + tok, b"")
    assert st == 303
    ck = hd["set-cookie"]
    assert "HttpOnly" in ck and "Secure" in ck and "SameSite=Lax" in ck
    return ck.split(";")[0].split("=", 1)[1], tok


def test_anonymous_sees_only_public_pages(front):
    store, w, port = front
    st, body, _ = req(port, "GET", "/")
    assert st == 200 and "초기 제한 공개" in body.decode() and "내 작업 공간 열기" not in body.decode() and "/login" in body.decode()
    for p in ("/api/projects", "/api/state", "/fab", "/physics", "/api/s8/runs", "/assets"):
        assert req(port, "GET", p)[0] == 401, p
    assert req(port, "GET", "/healthz")[0] == 200 and w.live_count() == 0         # 익명 요청은 워커를 띄우지 않는다
    assert req(port, "GET", "/", host="evil.example")[0] == 421


def test_invite_is_one_time_and_secret_is_not_stored(front, tmp_path):
    store, w, port = front
    ck, tok = login(store, port, "a@example.com")
    assert tok not in (tmp_path / "data" / "auth.json").read_text(encoding="utf-8") and ck not in (tmp_path / "data" / "auth.json").read_text(encoding="utf-8")
    assert req(port, "POST", "/join?token=" + tok, b"")[0] == 403                     # 두 번째는 거절
    assert "이미 사용됐습니다" in req(port, "GET", "/join?token=" + tok)[1].decode()
    assert req(port, "POST", "/join?token=nope", b"")[0] == 403


def test_users_get_separate_workers_and_folders(front, tmp_path):
    store, w, port = front
    a, _ = login(store, port, "a@example.com")
    b, _ = login(store, port, "b@example.com")
    ra = json.loads(req(port, "GET", "/api/projects?project=prj-001", cookie=a)[1])
    rb = json.loads(req(port, "GET", "/api/projects?project=prj-001", cookie=b)[1])
    assert ra["root"] != rb["root"] and "cont_session" not in (ra["cookie"] or "")        # 세션 쿠키는 워커에 전달되지 않는다
    req(port, "POST", "/api/turn", "A의 대화".encode(), cookie=a)
    assert json.loads(req(port, "GET", "/x", cookie=a)[1])["note"] == "A의 대화"
    assert json.loads(req(port, "GET", "/x", cookie=b)[1])["note"] is None            # B는 A의 기록을 보지 못한다
    assert w.live_count() == 2


def test_data_survives_worker_restart_and_worker_limit(front):
    store, w, port = front
    a, _ = login(store, port, "a@example.com")
    req(port, "POST", "/api/turn", "저장 내용".encode(), cookie=a)
    w.stop_all()                                                                          # 서버(워커) 재시작
    assert json.loads(req(port, "GET", "/x", cookie=a)[1])["note"] == "저장 내용"
    b, _ = login(store, port, "b@example.com"); c, _ = login(store, port, "c@example.com")
    assert req(port, "GET", "/x", cookie=b)[0] == 200
    assert req(port, "GET", "/x", cookie=c)[0] == 503                                    # 동시 작업 공간 수 제한(2)


def test_expiry_revoke_logout_and_cross_origin(front):
    store, w, port = front
    a, _ = login(store, port, "a@example.com")
    assert req(port, "GET", "/x", cookie=a)[0] == 200
    assert req(port, "POST", "/api/turn", b"x", cookie=a, origin="https://attacker.invalid")[0] == 403
    assert store.revoke_user("a@example.com") == 1 and req(port, "GET", "/x", cookie=a)[0] == 401
    b, _ = login(store, port, "b@example.com")
    assert req(port, "POST", "/logout", b"", cookie=b)[0] == 303 and req(port, "GET", "/x", cookie=b)[0] == 401
    tok = store.invite("c@example.com", days=14, valid_hours=-1)
    assert req(port, "POST", "/join?token=" + tok, b"")[0] == 403                         # 만료된 초대


def test_authcheck_legacy_only_for_listed_admin(front):
    store, w, port = front
    a, _ = login(store, port, "a@example.com"); adm, _ = login(store, port, "admin@example.com")
    assert req(port, "GET", "/__authcheck?legacy=1")[0] == 401                         # 로그인 없음
    assert req(port, "GET", "/__authcheck?legacy=1", cookie=a)[0] == 403               # 일반 사용자는 과거 화면 불가
    assert req(port, "GET", "/__authcheck?legacy=1", cookie=adm)[0] == 200
    assert req(port, "GET", "/__authcheck", cookie=a)[0] == 200


def test_idle_worker_with_running_job_is_not_stopped_and_idle_one_is(front):
    store, w, port = front
    w.idle_s = 0.2
    a, _ = login(store, port, "a@example.com"); b, _ = login(store, port, "b@example.com")
    ra = json.loads(req(port, "GET", "/x", cookie=a)[1]); json.loads(req(port, "GET", "/x", cookie=b)[1])
    (Path(ra["root"]) / "busy.flag").write_text("1")                                   # A는 진행 중인 작업이 있다
    import time; time.sleep(0.5); w.reap()
    assert w.live_count() == 1                                                         # 쉬는 B만 내려가고 A는 남는다
    assert json.loads(req(port, "GET", "/x", cookie=a)[1])["root"] == ra["root"]


def test_full_pool_evicts_idle_but_not_busy_and_busy_pool_gets_wait_notice(front):
    store, w, port = front
    w.min_evict_idle_s = 0.2
    cs = [login(store, port, f"{n}@example.com")[0] for n in "abc"]
    ra = json.loads(req(port, "GET", "/x", cookie=cs[0])[1]); json.loads(req(port, "GET", "/x", cookie=cs[1])[1])
    import time; time.sleep(0.4)
    assert req(port, "GET", "/x", cookie=cs[2])[0] == 200 and w.live_count() == 2      # 가장 오래 쉰 워커를 내리고 자리를 만든다
    for uid, v in list(w._w.items()):
        (Path(w.data) / "users" / uid / "studio" / "busy.flag").write_text("1")        # 모두 진행 중
    time.sleep(0.4)
    d = login(store, port, "d@example.com")[0]
    st, body, hd = req(port, "GET", "/x", cookie=d)
    assert st == 503 and hd["retry-after"] == "15" and json.loads(body)["code"] == "workspace_busy"


def test_cleanup_test_accounts_only_touches_test_domain(front, tmp_path):
    store, w, port = front
    login(store, port, "t1@example.com"); login(store, port, "real@company.kr")
    req(port, "GET", "/x", cookie=login(store, port, "t2@example.com")[0])
    w.stop_all()
    dry = cleanup_test(tmp_path / "data", "example.com", False, None)
    assert dry["test_users"] == ["t1@example.com", "t2@example.com"] and dry["kept_users"] == ["real@company.kr"]
    assert len(store.users()) == 3
    cleanup_test(tmp_path / "data", "example.com", True, str(tmp_path / "arch"))
    assert [u["email"] for u in store.users()] == ["real@company.kr"] and any((tmp_path / "arch").iterdir())


def test_entry_flow_from_general_address(front):
    """대표 진입: 일반 주소(비로그인) → 로그인 버튼 → 초대 코드 입력 → 확인(입장) → 작업 공간. 초대 상태별 안내, 새 링크 요청, 로그아웃 후 재입장."""
    store, w, port = front
    O = "https://cont.test"
    st, data, _ = req(port, "GET", "/")                                    # 1) 첫 화면에 동작하는 로그인 진입이 있다
    page = data.decode()
    assert st == 200 and 'href="/login"' in page and "로그인 / 작업 공간 열기" in page and "작업 시작" in page
    st, data, _ = req(port, "GET", "/login")
    assert st == 200 and 'action="/login"' in data.decode() and 'action="/request-access"' in data.decode()
    tok = store.invite("ceo-test@example.com")
    link = f"{O}/join?token={tok}"
    body = ("code=" + urllib.parse.quote(link)).encode()                    # 2) 링크 전체를 붙여 넣어도, 코드만 붙여 넣어도 된다
    st, _, hd = req(port, "POST", "/login", body, origin=O)
    assert st == 303 and hd["location"] == "/join?token=" + tok
    st, data, _ = req(port, "GET", hd["location"])
    assert st == 200 and "입장" in data.decode()
    st, _, hd = req(port, "POST", "/join?token=" + tok, b"", origin=O)     # 3) 입장 → 세션 쿠키 → 작업 공간
    assert st == 303 and "cont_session=" in hd["set-cookie"]
    cookie = hd["set-cookie"].split("cont_session=")[1].split(";")[0]
    st, data, _ = req(port, "GET", "/", cookie=cookie)
    assert st == 200 and b'"root"' in data                                 # 워커(작업 공간) 응답
    assert req(port, "GET", "/login", cookie=cookie)[0] == 303             # 로그인 상태에서 /login은 작업 공간으로
    # 4) 사용 완료·잘못된 코드는 상태를 안내한다(동작하지 않는 버튼으로 끝내지 않음)
    st, data, _ = req(port, "POST", "/login", body, origin=O)
    assert st == 200 and "이미 사용됐습니다" in data.decode()
    st, data, _ = req(port, "POST", "/login", b"code=nonsense", origin=O)
    assert st == 200 and "올바르지 않습니다" in data.decode()
    st, data, _ = req(port, "GET", "/join?token=" + tok)
    assert "이미 사용됐습니다" in data.decode() and 'href="/login"' in data.decode()
    # 5) 새 링크 요청 → 담당자 목록 → 발급하면 요청이 처리됨으로 사라진다
    st, data, _ = req(port, "POST", "/request-access", b"email=ceo-test%40example.com", origin=O)
    assert st == 200 and "요청을 받았습니다" in data.decode()
    assert [r["email"] for r in store.pending_requests()] == ["ceo-test@example.com"]
    assert req(port, "POST", "/request-access", b"email=bad", origin=O)[2] is not None
    store.invite("ceo-test@example.com")
    assert store.pending_requests() == []
    # 6) 로그아웃 → 안내와 재입장 경로, 세션 만료 상태의 HTML 요청은 입장 화면으로
    st, _, hd = req(port, "POST", "/logout", b"", cookie=cookie, origin=O)
    assert st == 303 and hd["location"] == "/?out=1"
    st, data, _ = req(port, "GET", "/?out=1")
    assert "로그아웃했습니다" in data.decode() and 'href="/login"' in data.decode()
    assert req(port, "GET", "/api/projects", cookie=cookie)[0] == 401      # 끝난 세션은 API 401 (익명 공개 아님)
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.request("GET", "/physics", headers={"Host": "cont.test", "Accept": "text/html"})
    r = c.getresponse(); r.read()
    assert r.status == 303 and r.getheader("Location") == "/login?expired=1"


def test_storage_scope_is_opaque_per_user_and_never_for_anonymous(front):
    """브라우저 임시 보관의 사용자 범위: 로그인한 사용자마다 다른 불투명 값, 로그인 없이는 주지 않는다(작업 프로세스로 넘기지 않고 앞단이 답한다)."""
    store, w, port = front
    st, body, _ = req(port, "GET", "/__scope")
    assert st == 401 and b"scope" not in body
    a, _ = login(store, port, "a@example.com")
    b, _ = login(store, port, "b@example.com")
    sa = json.loads(req(port, "GET", "/__scope", cookie=a)[1])["scope"]
    sb = json.loads(req(port, "GET", "/__scope", cookie=b)[1])["scope"]
    assert re.fullmatch(r"[0-9a-f]{16}", sa) and re.fullmatch(r"[0-9a-f]{16}", sb) and sa != sb
    assert json.loads(req(port, "GET", "/__scope", cookie=a)[1])["scope"] == sa
    uids = [x["uid"] for x in store.users()]
    assert all(sa not in u and u[2:] != sa for u in uids)                                           # 사용자 ID 자체를 내보내지 않는다
    assert w.live_count() == 0                                                                      # 이 조회로 작업 프로세스를 띄우지 않는다
    assert json.loads(req(port, "GET", "/anything", cookie=a)[1])["behind_front"] == "1"            # 앞단이 띄운 작업 프로세스는 표시를 받아 스스로 'local'을 답하지 않는다

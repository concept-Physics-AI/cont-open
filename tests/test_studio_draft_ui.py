"""Studio 질문 입력 화면: 600·601·2,000자 보존, 2,001자 명시적 안내(전송 없음), 초안이 다른 프로젝트로 새지 않음. 테스트용 응답이며 실제 모델 확인이 아니다."""
import http.client
import json
import threading

import pytest

from cont.dialogue.s8_link import S8Store
from cont.dialogue.serve_studio import make_server
from cont.dialogue.studio_chat import StudioSession
from test_drafts import _rec
from test_question_delivery import Rec

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def stu(tmp_path):
    prov = Rec()
    sess = StudioSession(prov, root=tmp_path / "chat")
    srv = make_server(sess, 0, "", None, None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(m, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1])
        c.request(m, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"} if body is not None else {})
        x = c.getresponse()
        return x.status, json.loads(x.read() or b"{}")
    yield base, call, sess, prov
    srv.shutdown()


def _browser(p):
    try:
        return p.chromium.launch(args=["--no-sandbox"])
    except Exception as e:
        pytest.skip(str(e)[:80])


def test_question_lengths_in_the_real_input_box(stu):
    base, call, sess, prov = stu
    posts = []
    with sync_api.sync_playwright() as p:
        b = _browser(p)
        pg = b.new_page(viewport={"width": 1100, "height": 800}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: posts.append(r.post_data) if r.method == "POST" and r.url.endswith("/api/turn") else None)
        pg.goto(base + "/?project=prj-001")
        pg.wait_for_selector("#t")
        for n, ch in ((600, "가"), (601, "나"), (2000, "다")):
            pg.fill("#t", ch * n)
            assert len(pg.input_value("#t")) == n                                                  # 입력창이 600자에서 자르지 않는다
            pg.click("#b")
            pg.wait_for_function("document.getElementById('t').value===''", timeout=15000)       # 보낸 뒤에 비워진다
            sent = json.loads(posts[-1])["text"]
            assert sent == ch * n
        pg.fill("#t", "라" * 2001)
        pg.dispatch_event("#t", "input")
        assert "너무 깁니다(2001자 / 최대 2000자)" in pg.inner_text("#tcount")
        before = len(posts)
        pg.click("#b")
        pg.wait_for_timeout(400)
        assert len(posts) == before and len(pg.input_value("#t")) == 2001                         # 전송하지 않았고 입력 원문은 그대로
        pg.fill("#t", "😀" * 1500)                                                                  # 이모지는 한 글자로 센다(1,500자 < 2,000자)
        pg.dispatch_event("#t", "input")
        pg.click("#b")
        pg.wait_for_function("document.getElementById('t').value===''", timeout=15000)
        assert json.loads(posts[-1])["text"] == "😀" * 1500
        b.close()
    assert not errs, errs


def test_draft_does_not_leak_into_another_project_and_keeps_the_question(stu):
    base, call, sess, prov = stu
    S8Store(sess.root, sess.project_id).write(_rec("s8r-001", sess.project_id))
    code, made = call("POST", "/api/draft", {"text": "이 계산을 설명해 줘", "refs": [{"kind": "s8_run", "id": "s8r-001", "revision": 1}]})
    assert code == 201
    code, other = call("POST", "/api/project", {"name": "다른 프로젝트"})
    pid_b = other["new_project"]["id"]
    posts = []
    with sync_api.sync_playwright() as p:
        b = _browser(p)
        pg = b.new_page(viewport={"width": 1100, "height": 800}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: posts.append(r.post_data) if r.method == "POST" and r.url.endswith("/api/turn") else None)
        pg.goto(f"{base}/?project=prj-001&draft={made['draft_id']}")
        pg.wait_for_function("/연결된 자료 1건/.test(document.getElementById('dref').textContent)", timeout=15000)
        assert pg.input_value("#t") == "이 계산을 설명해 줘"
        pg.evaluate("v=>{const s=document.getElementById('pj');s.value=v;s.onchange()}", pid_b)       # 프로젝트 선택칸은 접힌 메뉴 안이라 화면에서 직접 고를 수 없어 같은 변경 동작을 호출한다
        pg.wait_for_function(f"document.getElementById('pj').value==='{pid_b}'")
        pg.click("#b")
        pg.wait_for_function("/다른 프로젝트\\(prj-001\\)의 자료가 연결되어/.test(document.getElementById('dref').textContent)", timeout=5000)
        assert posts == [] and pg.input_value("#t") == "이 계산을 설명해 줘"                           # 새 프로젝트에 보내지 않았고 질문은 그대로
        pg.click("#dref button:has-text('자료 없이')")
        pg.wait_for_function("document.getElementById('t').value===''", timeout=15000)
        body = json.loads(posts[-1])
        assert "draft_id" not in body and body["text"] == "이 계산을 설명해 줘"                         # 자료 없이, 그리고 B 프로젝트로
        assert (sess.root / "drafts").exists() and call("GET", f"/api/draft/{made['draft_id']}?project={pid_b}")[0] == 404   # B에서는 A의 초안이 보이지 않는다
        b.close()
    assert not errs, errs


def test_recheck_failure_keeps_refs_and_question_until_explicit_release(stu):
    base, call, sess, prov = stu
    S8Store(sess.root, sess.project_id).write(_rec("s8r-001", sess.project_id))
    code, made = call("POST", "/api/draft", {"text": "이 계산을 설명해 줘", "refs": [{"kind": "s8_run", "id": "s8r-001", "revision": 1}]})
    posts = []
    with sync_api.sync_playwright() as p:
        b = _browser(p)
        pg = b.new_page(viewport={"width": 1100, "height": 800}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("request", lambda r: posts.append(r.post_data) if r.method == "POST" and r.url.endswith("/api/turn") else None)
        pg.goto(f"{base}/?project=prj-001&draft={made['draft_id']}")
        pg.wait_for_function("/연결된 자료 1건/.test(document.getElementById('dref').textContent)", timeout=15000)
        pg.route("**/api/draft/**", lambda route: route.fulfill(status=500, content_type="application/json", body='{"error":"일시 오류"}'))
        pg.click("#b")
        pg.wait_for_function("/자료를 지우지 않았고/.test(document.getElementById('dref').textContent)", timeout=5000)
        pg.click("#b")                                                                           # 다시 눌러도 자료 없는 질문으로 새어 나가지 않는다
        pg.wait_for_function("/자료를 지우지 않았고/.test(document.getElementById('dref').textContent)", timeout=5000)
        assert posts == [] and pg.input_value("#t") == "이 계산을 설명해 줘" and pg.evaluate("!!DRAFT")
        pg.unroute("**/api/draft/**")
        pg.click("#dref button:has-text('자료 없이 보내기')")                                      # 명시적 해제로만 자료 없이 간다
        pg.wait_for_function("document.getElementById('t').value===''", timeout=15000)
        assert "draft_id" not in json.loads(posts[-1])
        b.close()
    assert not errs, errs

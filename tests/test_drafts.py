"""FAB→Studio 구조화 초안: 소유권·참조 재검사·만료·URL에 본문을 싣지 않음. 모델 호출 0회."""
import http.client
import json
import threading
import time

from cont.dialogue import drafts as dr
from cont.dialogue.s8_link import S8Store, _digest
from cont.dialogue.serve_studio import make_server
from cont.dialogue.studio_chat import StudioSession


def _rec(rid, project):
    c, v = [0.0, 0.01], [350.0, 300.0]
    return {"schema": "cont.s8.run/1", "record_id": rid, "project_id": project, "revision": 1, "release": "S8@0.1.2", "input": {}, "status": "succeeded", "run_id": "run-" + rid,
            "code_sha256": "c" * 64, "input_sha256": "i" * 64, "created_at": "2026-12-04T12:00:00Z", "finished_at": "2026-12-04T12:00:01Z", "coords": c, "values": v, "unit": "K",
            "coord_unit": "m", "display_sha256": _digest({"coords": c, "values": v}), "artifact": {"sha256": "a" * 64}, "history": [], "superseded": False,
            "validation": {"manufacturing_validated": False, "trained_model": False, "human_approval_required": True}}


def _serve(tmp_path):
    root = tmp_path / "chat"
    sess = StudioSession(None, root=root)
    srv = make_server(sess, 0, "", None, None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1])
        c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"} if body is not None else {})
        x = c.getresponse()
        raw = x.read()
        try:
            return x.status, json.loads(raw or b"{}")
        except ValueError:
            return x.status, {}
    return srv, call, root, sess


def test_draft_roundtrip_keeps_structured_refs_and_is_sendable(tmp_path):
    srv, call, root, sess = _serve(tmp_path)
    try:
        S8Store(root, sess.project_id).write(_rec("s8r-001", sess.project_id))
        code, j = call("POST", "/api/draft", {"text": "이 두 결과를 비교해 줘", "refs": [{"kind": "result", "id": "s8r-001", "revision": 1}]})
        assert code == 201 and j["draft_id"].startswith("drf-") and j["refs"][0]["status"] == "ok"
        code, g = call("GET", "/api/draft/" + j["draft_id"])
        assert code == 200 and g["text"] == "이 두 결과를 비교해 줘" and g["sendable"] is True and g["refs"][0]["id"] == "s8r-001" and g["refs"][0]["revision"] == 1
        assert str(tmp_path) not in json.dumps(g)
        assert not (root / "s8_runs" / "calls.jsonl").exists()                                 # 모델·엔진 호출 없음
    finally:
        srv.shutdown()


def test_unknown_or_foreign_refs_are_refused_and_deleted_ones_flag_the_draft(tmp_path):
    srv, call, root, sess = _serve(tmp_path)
    try:
        S8Store(root, sess.project_id).write(_rec("s8r-001", sess.project_id))
        code, j = call("POST", "/api/draft", {"text": "질문", "refs": [{"kind": "result", "id": "s8r-009"}]})
        assert code == 400 and "확인되지 않는" in j["error"]                                   # 이 프로젝트에 없는 자료는 초안이 되지 않는다
        assert call("POST", "/api/draft", {"text": "질문", "refs": [{"kind": "asset", "id": "ast-none"}]})[0] == 400
        code, ok = call("POST", "/api/draft", {"text": "질문", "refs": [{"kind": "result", "id": "s8r-001"}]})
        (root / "s8_runs" / "s8r-001.json").unlink()                                           # 만든 뒤 자료가 사라짐
        code, g = call("GET", "/api/draft/" + ok["draft_id"])
        assert code == 200 and g["sendable"] is False and g["refs"][0]["status"] == "missing"   # 전송 시점 재검사에서 걸린다
    finally:
        srv.shutdown()


def test_bad_inputs_unknown_ids_and_other_project_are_404_or_400(tmp_path):
    srv, call, root, sess = _serve(tmp_path)
    try:
        assert call("POST", "/api/draft", {"text": "", "refs": []})[0] == 400
        assert call("POST", "/api/draft", {"text": "x" * 2001, "refs": []})[0] == 400
        assert call("POST", "/api/draft", {"text": "q", "refs": [{"kind": "bogus", "id": "a"}]})[0] == 400
        assert call("POST", "/api/draft", {"text": "q", "refs": [], "project": "prj-999"})[0] == 404
        assert call("GET", "/api/draft/drf-" + "0" * 16)[0] == 404
        assert call("GET", "/api/draft/not-an-id")[0] in (404, 400)
        code, j = call("POST", "/api/draft", {"text": "자료 없이 질문", "refs": []})
        assert code == 201
        other = tmp_path / "other"
        assert dr.DraftStore(other).read(j["draft_id"], lambda r: "ok")[0] == 404           # 다른 사용자(다른 폴더)의 초안 ID는 찾을 수 없다
    finally:
        srv.shutdown()


def test_expired_draft_is_reported_not_silently_used(tmp_path):
    st = dr.DraftStore(tmp_path)
    made = st.create("질문", [], lambda r: "ok", now=time.time() - dr.TTL_S - 5)
    code, body = st.read(made["draft_id"], lambda r: "ok")
    assert code == 410 and body["state"] == "expired"


def test_studio_page_loads_draft_rechecks_before_send_and_does_not_prefill_from_url_text():
    from cont.dialogue.serve_studio import PAGE
    assert 'get("draft")' in PAGE and "draftRecheck" in PAGE and "draft_id" in PAGE
    assert 'get("ask")' not in PAGE                                                  # 질문 본문을 주소에서 받지 않는다


def test_turn_with_invalid_draft_is_refused_before_any_job(tmp_path):
    srv, call, root, sess = _serve(tmp_path)
    try:
        S8Store(root, sess.project_id).write(_rec("s8r-001", sess.project_id))
        code, made = call("POST", "/api/draft", {"text": "비교해 줘", "refs": [{"kind": "result", "id": "s8r-001"}]})
        (root / "s8_runs" / "s8r-001.json").unlink()                                   # 자료가 사라진 뒤 전송
        code, j = call("POST", "/api/turn", {"text": "비교해 줘", "request_id": "req-1", "draft_id": made["draft_id"]})
        assert code == 409 and j["code"] == "draft_invalid"
        code, j = call("POST", "/api/turn", {"text": "비교해 줘", "request_id": "req-2", "draft_id": "drf-" + "1" * 16})
        assert code == 409                                                             # 없는 초안 ID도 접수하지 않는다
    finally:
        srv.shutdown()

"""실행본 식별: 시작 때 한 번 고정되고, 이후 소스가 바뀌어도 바뀌지 않는다."""
import json
import threading
import urllib.request

from cont import runtime_identity
from cont.dialogue.serve_studio import make_server
from cont.dialogue.studio_chat import StudioSession


def test_capture_has_required_fields_and_config_fingerprint_changes():
    a = runtime_identity.capture({"x": 1})
    b = runtime_identity.capture({"x": 2})
    for k in ("code_sha", "sha_source", "module_path", "config_fingerprint", "started_at", "pid"):
        assert k in a
    assert a["config_fingerprint"] != b["config_fingerprint"]
    assert "cont" in a["module_path"]


def test_capture_without_git_does_not_invent_sha(monkeypatch):
    monkeypatch.setattr(runtime_identity, "_git", lambda *a, **k: None)
    r = runtime_identity.capture()
    assert r["code_sha"] == "" and "미확인" in r["sha_source"] and r["tree_dirty_at_start"] is None


def test_identity_endpoint_is_frozen_at_start(tmp_path, monkeypatch):
    srv = make_server(StudioSession(None, root=str(tmp_path)), 0, "t", identity_config={"llm": None, "root": str(tmp_path)})
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    try:
        get = lambda: json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/identity").read())
        first = get()
        monkeypatch.setattr(runtime_identity, "_git", lambda *a, **k: "deadbeef" * 5)   # 시작 뒤 디스크가 바뀐 상황
        second = get()
        assert first == second and second["code_sha"] != "deadbeef" * 5
        assert second["config"]["llm"] is None and second["config"]["build"] == "t"
        assert "module_path" not in second and "pid" not in second and "root" not in second["config"]      # 공개 API는 로컬 경로·프로세스를 내지 않는다
        assert str(tmp_path) not in json.dumps(second)
        diag = json.loads((tmp_path / "runtime_identity.json").read_text(encoding="utf-8"))               # 로컬 진단 기록에는 남는다
        assert diag["module_path"] and diag["pid"] and diag["code_sha"] == second["code_sha"]
    finally:
        srv.shutdown(); srv.server_close()

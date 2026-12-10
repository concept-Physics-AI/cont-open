"""CAD 폼 맥락: 세션이 참조한 STEP과 서버가 읽은 면 목록만 돌려주고, 없거나 손상되면 그렇게 알린다(읽기만, 계산 없음). 합성 STEP."""
import base64
import hashlib

from test_beam_link_contract import env  # noqa: F401
from test_cad_request_route import STEP
from test_reviews import P, _calc  # noqa: F401
from cont.view.phys3d import cad_form, session, step_store


def _sid():
    st = {"kind": "beam", "params": {"beam": {}}}
    return session.save(st)["id"]


def test_context_lists_server_step_faces_and_marks_current(env):
    a = step_store.put({"b64": base64.b64encode(STEP).decode(), "sha256": hashlib.sha256(STEP).hexdigest(), "version": "v1"})
    sid = _sid()
    body = session.load(sid); st = body["state"]; st.pop("restore_check", None); st.pop("saved_result", None)
    st["step_refs"] = [{"artifact_id": a["artifact_id"]}]
    session.save(st, sid, body["revision"])
    c = cad_form.context(sid)
    assert c["read_only"] and c["current"] == a["artifact_id"]
    s = c["steps"][0]
    assert s["status"] == "ok" and s["solids"] == 1 and len(s["faces"]) == 7 and s["geometry_revision"] == "step-" + a["sha256"][:20]
    assert "형상 커널 검사" in c["note"]                                                 # 목록 읽기와 커널 검사를 구분한다


def test_context_reports_missing_step_without_inventing_one(env):
    sid = _sid()
    c = cad_form.context(sid)
    assert c["steps"] == [] and c["current"] is None
    assert cad_form.context("not-a-session")["steps"] == []

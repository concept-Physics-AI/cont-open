"""조건 패널(POST /api/structure/change)과 자연어가 같은 변경 서비스·같은 저장 경로를 쓰는지 시험(가짜 LLM)."""
import json
import threading
import http.client

import pytest

from cont.dialogue.serve_studio import make_server
from cont.dialogue import studio_chat as sc
from cont.llm.base import LLMResponse


class Canned:
    name = model = "canned"

    def __init__(self, *replies):
        self.r = list(replies)

    def complete(self, messages, **opts):
        return LLMResponse(self.r.pop(0), "canned", "canned")


class NoGen:
    name, real = "forbidden", True

    def generate(self, *a, **k):
        raise AssertionError("이미지 생성기가 호출됐다")


def _call(srv, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=30)
    c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
    r = c.getresponse()
    raw = r.read()
    try:
        return r.status, json.loads(raw)
    except ValueError:
        return r.status, raw


def J(**s):
    return json.dumps({"structure": s}, ensure_ascii=False)


@pytest.fixture
def app(tmp_path):
    made = []

    def build(replies):
        sess = sc.StudioSession(Canned(*replies), root=tmp_path, generator=NoGen())
        srv = make_server(sess, port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        made.append(srv)
        return sess, srv
    yield build
    for s in made:
        s.shutdown()


def _create(sess):
    t = sess.turn("길이 400mm, 폭 20mm, 깊이 30mm인 보를 만들어줘. 중앙에 1000N 하중")
    return t.data["structure"]


def test_panel_500N_and_natural_0_5kN_give_the_same_stored_condition(tmp_path, app):
    sess, srv = app([J(op="create", kind="beam", params={"length": 400, "width": 20, "depth": 30, "load_n": 1000}), J(op="modify", kind="beam", target="latest", changes={"load_n": 500})])
    s1 = _create(sess)
    spec_v = sess.result(s1["id"])
    body = sess._structure_body(s1["id"])[1]["spec"]
    from cont.structure import from_dict
    ver = from_dict(body).version
    st, j = _call(srv, "POST", "/api/structure/change", {"target": s1["target_id"], "expected_version": ver, "changes": [{"item": "load_n", "value": 500, "unit": "N"}]})
    assert st == 201, j
    pnl = j["turn"]["data"]["structure"]
    st2, j2 = _call(srv, "POST", "/api/structure/change", {"target": s1["target_id"], "expected_version": from_dict(sess._structure_body(pnl["id"])[1]["spec"]).version, "changes": [{"item": "load_n", "value": 0.5, "unit": "kN"}]})
    assert st2 == 422 and j2["error"] == "invalid_request" and "이미 같아서" in j2["message"]      # 0.5kN = 500N, 같은 조건이라 새 version이 생기지 않는다
    assert pnl["version"] == 2 and pnl["params"]["load_n"] == 500


def test_stale_panel_change_is_a_conflict_and_changes_nothing(tmp_path, app):
    sess, srv = app([J(op="create", kind="beam", params={"length": 400, "width": 20, "depth": 30, "load_n": 1000})])
    s1 = _create(sess)
    before = (len(sess.turns), sorted(r["id"] for r in sess._all_results()))
    st, j = _call(srv, "POST", "/api/structure/change", {"target": s1["target_id"], "expected_version": "0" * 64, "changes": [{"item": "load_n", "value": 500, "unit": "N"}]})
    assert st == 409 and j["error"] == "version_conflict"
    assert (len(sess.turns), sorted(r["id"] for r in sess._all_results())) == before          # 실패 시 구조·결과·대화가 부분 변경되지 않는다


def test_unsupported_unknown_and_modulus_are_rejected_without_changes(tmp_path, app):
    sess, srv = app([J(op="create", kind="beam", params={"length": 400, "width": 20, "depth": 30, "load_n": 1000})])
    s1 = _create(sess)
    from cont.structure import from_dict
    ver = from_dict(sess._structure_body(s1["id"])[1]["spec"]).version
    n0 = len(sess.turns)
    for ch, code in (([{"item": "support", "value": 1, "unit": ""}], "unsupported_item"), ([{"item": "nope", "value": 1, "unit": "mm"}], "unknown_item"),
                     ([{"item": "load_n", "value": -5, "unit": "N"}], "invalid_value"), ([{"item": "load_n", "value": 5, "unit": "lbf"}], "invalid_unit"),
                     ([{"item": "youngs_modulus_mpa", "value": 200, "unit": "GPa"}], "unsupported_item")):
        st, j = _call(srv, "POST", "/api/structure/change", {"target": s1["target_id"], "expected_version": ver, "changes": ch})
        assert st == 422 and j["error"] == code, (ch, st, j)
    assert len(sess.turns) == n0


def test_other_project_or_target_is_not_found_or_refused(tmp_path, app):
    sess, srv = app([J(op="create", kind="beam", params={"length": 400, "width": 20, "depth": 30, "load_n": 1000})])
    s1 = _create(sess)
    st, j = _call(srv, "POST", "/api/structure/change", {"project": "prj-999", "target": s1["target_id"], "expected_version": "x", "changes": []})
    assert st == 404
    st, j = _call(srv, "POST", "/api/structure/change", {"target": "target.beam.099", "expected_version": "x", "changes": [{"item": "load_n", "value": 5, "unit": "N"}]})
    assert st == 422 and j["error"] == "invalid_request"

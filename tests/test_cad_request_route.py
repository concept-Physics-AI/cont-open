"""POST /api/cad/request/check: 서버가 보관한 STEP 산출물로만 형상을 확인하고, 계산·엔진을 부르지 않으며, 잘못된 입력에 500을 내지 않는다."""
import base64
import hashlib
import http.client
import json
import threading

import pytest

from cont.view.phys3d import step_store
from cont.view.phys3d.server import make_server
from test_cad_request import _card

STEP = b"""ISO-10303-21; DATA;
#1=MANIFOLD_SOLID_BREP('a',#2); #2=CLOSED_SHELL('',(#10,#11,#12,#13,#14,#15,#16));
#10=ADVANCED_FACE('',(#20),#30,.T.); #11=ADVANCED_FACE('',(#21),#31,.T.); #12=ADVANCED_FACE('',(#22),#32,.T.); #13=ADVANCED_FACE('',(#23),#33,.T.);
#14=ADVANCED_FACE('',(#24),#34,.T.); #15=ADVANCED_FACE('',(#25),#35,.T.); #16=ADVANCED_FACE('',(#26),#36,.T.); ENDSEC;"""


@pytest.fixture
def srv(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "p3d"))
    s = make_server(0, "cad-req-test", None)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def call(body, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", s.server_address[1])
        data = raw if raw is not None else json.dumps(body)
        c.request("POST", "/api/cad/request/check", data, {"Content-Type": "application/json"})
        x = c.getresponse()
        return x.status, json.loads(x.read() or b"{}")
    yield call
    s.shutdown()


def test_route_validates_selection_against_stored_step_not_client_claims(srv):
    a = step_store.put({"b64": base64.b64encode(STEP).decode(), "sha256": hashlib.sha256(STEP).hexdigest(), "version": "v1"})
    card = _card()
    card["geometry_revision"] = "step-" + a["sha256"][:20]
    code, j = srv({"card": card, "step_artifact_id": a["artifact_id"]})
    assert code == 200 and j["computes"] is False and j["engine"]["provided"] is False and j["runnable"] is False
    assert j["inventory"]["faces"] == 7 and j["inventory"]["solids"] == 1 and j["inventory"]["closed"] is True
    assert j["status"] == "needs_confirmation" and any("엔진의 구속 검증" in m for m in j["needs_confirmation"])     # 엔진이 없어 구속 충분성은 확인되지 않는다
    card["thermal"]["boundaries"][0]["tag"] = "#404"
    code, j = srv({"card": card, "step_artifact_id": a["artifact_id"]})
    assert code == 200 and j["status"] == "unsupported" and any("#404" in m for m in j["unsupported"])
    code, j = srv({"card": _card()})                                                                 # 보관된 산출물을 지정하지 않으면 형상 검증 불가
    assert code == 200 and any("서버가 확인한" in m for m in j["needs_confirmation"]) and j["inventory"] is None


def test_route_errors_are_4xx_with_fields_never_500(srv):
    assert srv({"card": "x"})[0] == 400
    assert srv(None, raw="{bad")[0] == 400
    assert srv({"card": _card(), "step_artifact_id": "step-" + "0" * 20})[0] == 404
    assert srv({"card": _card(), "step_artifact_id": 5})[0] == 400
    code, j = srv({"card": {"analysis": "thermal", "thermal": {"boundaries": [5, None, "x"]}}})
    assert code == 200 and j["status"] == "unsupported" and j["errors"] and j["request"] is None

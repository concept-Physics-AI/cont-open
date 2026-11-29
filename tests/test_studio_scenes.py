"""U3: Studio 대화에서 만든 3D·4D 장면 결과(설명용 템플릿)의 기록·저장·복원·공통 결과 목록·확대 보기용 경로.
공급자는 정해 둔 답을 주는 가짜이며 실제 모델 시험이 아니다. 브라우저 조작은 tools/acceptance/u3_screen.py가 한다."""
import http.client
import json
import threading

import pytest

from cont.dialogue import studio_chat as sc
from cont.dialogue.serve_studio import make_server
from cont.generation import get_generator
from cont.llm.base import LLMResponse

SCENE = json.dumps({"make_scene": {"template": "hybrid_bonding_stack"}})
IMG = json.dumps({"make_image": {"prompt": "a steaming cup"}})


class Canned:
    name = model = "canned"

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def complete(self, messages, **opts):
        self.seen.append(messages)
        return LLMResponse(self.replies.pop(0), "canned", "canned")


@pytest.fixture
def stop():
    servers = []
    yield servers.append
    for s in servers:
        s.shutdown()
        s.server_close()


def serve(tmp_path, provider, stop, generator=None):
    s = sc.StudioSession(provider, root=tmp_path, generator=generator)
    srv = make_server(s, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    stop(srv)
    return s, srv


def call(srv, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
    c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"} if body is not None else {})
    r = c.getresponse()
    data = r.read()
    ct = r.getheader("Content-Type", "")
    c.close()
    return r.status, (json.loads(data) if "json" in ct else data)


def say(srv, text, rid):
    return call(srv, "POST", "/api/turn", {"text": text, "request_id": rid, "wait": True})[1]


def test_scene_request_makes_a_scene_result_with_id_version_and_honest_labels(tmp_path, stop):
    s, srv = serve(tmp_path, Canned(SCENE), stop)
    r = say(srv, "본딩 접근·정렬·접촉 장면을 보여줘", "req-scene001")
    rec = r["turn"]["data"]["scene"]
    assert r["turn"]["kind"] == "scene" and rec["id"].startswith("scn-001-") and rec["kind"] == "scene"
    assert rec["origin"] == "template" and rec["dimension_status"] == "illustrative" and rec["editable"] is False and rec["real"] is False
    assert "설명용 템플릿" in r["turn"]["reply"] and "물리 시간이 아닙니다" in r["turn"]["reply"]
    assert rec["spec_version"] and (tmp_path / "scenes" / (rec["id"] + ".json")).is_file()
    assert {k: v for k, v in r["job"]["result"].items() if k not in ("turn_seq", "thread")} == {"kind": "scene", "scene_id": rec["id"]}     # turn_seq·thread는 원래 대화 귀속 표시


def test_scene_view_and_thumbnail_serve_the_same_result_id(tmp_path, stop):
    s, srv = serve(tmp_path, Canned(SCENE), stop)
    rec = say(srv, "장면 보여줘", "req-scene002")["turn"]["data"]["scene"]
    st, meta = call(srv, "GET", f"/api/scene/{rec['id']}")
    assert st == 200 and meta["spec_version"] == rec["spec_version"]
    st, page = call(srv, "GET", f"/api/scene/{rec['id']}/view")
    text = page.decode("utf-8")
    assert st == 200 and rec["spec_version"] in text and "<canvas" in text and "재생" in text and "물리 시간이 아닙니다" in text   # 회전·재생이 있는 실제 장면 보기
    assert "접근" in text and "정렬" in text and "접촉" in text                                                                    # 같은 부품 ID로 세 단계
    st, svg = call(srv, "GET", f"/api/scene/{rec['id']}/thumb.svg")
    assert st == 200 and svg.startswith(b"<svg") and b'xmlns="http://www.w3.org/2000/svg"' in svg[:200]      # <img>로 그리려면 이름공간이 필요하다
    assert call(srv, "GET", "/api/scene/scn-999-000000000000")[0] == 404


def test_results_list_mixes_images_and_scenes_newest_first(tmp_path, stop):
    s, srv = serve(tmp_path, Canned(IMG, SCENE, "설명입니다"), stop, get_generator("fake"))
    say(srv, "그림 그려줘", "req-mix00001")
    say(srv, "장면 보여줘", "req-mix00002")
    say(srv, "이게 뭐야?", "req-mix00003")
    st, res = call(srv, "GET", "/api/results")
    assert res["total"] == 2 and [r["kind"] for r in res["results"]] == ["scene", "image"]
    assert call(srv, "GET", "/api/state")[1]["results_total"] == 2 and call(srv, "GET", "/api/images")[1]["total"] == 1      # 이미지 목록은 그대로


def test_scene_survives_restart_and_a_changed_file_is_not_served(tmp_path, stop):
    s, srv = serve(tmp_path, Canned(SCENE), stop)
    rec = say(srv, "장면", "req-keep0001")["turn"]["data"]["scene"]
    s2 = sc.StudioSession(Canned(), root=tmp_path)
    assert s2.scene_record(rec["id"])["spec_version"] == rec["spec_version"] and s2.scene_spec(rec["id"]) is not None     # 다시 열어도 같은 결과 ID·version
    p = tmp_path / "scenes" / (rec["id"] + ".json")
    p.write_text(p.read_text(encoding="utf-8").replace("접근", "바뀜"), encoding="utf-8")
    assert s2.scene_record(rec["id"]) is None and call(srv, "GET", f"/api/scene/{rec['id']}/view")[0] == 404


def test_unknown_template_and_plain_chat_make_no_scene(tmp_path, stop):
    bad = json.dumps({"make_scene": {"template": "bolt_m10"}})
    s, srv = serve(tmp_path, Canned(bad, "본딩은 두 면을 붙이는 공정입니다."), stop)
    r = say(srv, "볼트 장면", "req-bad00001")
    assert r["turn"]["kind"] == "refused" and "만들 수 없는 장면" in r["turn"]["reply"] and not (tmp_path / "scenes").exists()
    r = say(srv, "본딩이 뭐야?", "req-bad00002")
    assert r["turn"]["kind"] == "chat" and call(srv, "GET", "/api/results")[1]["total"] == 0                                # 설명 질문은 장면을 만들지 않는다


def test_scene_numbers_are_not_reused_and_follow_up_history_names_the_scene(tmp_path, stop):
    p = Canned(SCENE, SCENE, "네, 설명용입니다.")
    s, srv = serve(tmp_path, p, stop)
    a = say(srv, "장면1", "req-num00001")["turn"]["data"]["scene"]["id"]
    b = say(srv, "장면2", "req-num00002")["turn"]["data"]["scene"]["id"]
    assert a.startswith("scn-001-") and b.startswith("scn-002-") and a[8:] == b[8:]                                        # 같은 내용은 같은 해시, 번호는 따로
    say(srv, "그 장면은 계산 결과야?", "req-num00003")
    hist = " ".join(m.content for m in p.seen[-1])
    assert "만든 장면" in hist and "설명용" in hist


def test_scene_rule_only_tells_the_model_one_template(tmp_path):
    s = sc.StudioSession(Canned("안녕"), root=tmp_path)
    s.turn("안녕")
    system = s.provider.seen[0][0].content
    assert "hybrid_bonding_stack" in system and "계산·측정 결과처럼 말하지 않는다" in system

"""Studio 시작점 연결: 시작 영역의 문구가 실제 가능한 동작과 맞고, Physics 열기 참조(link)가 U1 규약과 호환되며,
읽기·화면 전환이 저장 파일·계산·모델 호출을 바꾸지 않는지 본다. 공급자는 테스트용 응답이다(실제 LLM·브라우저 시험이 아니다)."""
import hashlib
import http.client
import json
import re
import threading
from pathlib import Path

import pytest

from cont.dialogue import studio_chat as sc
from cont.dialogue import studio_link as sl
from cont.dialogue.serve_studio import make_server
from cont.view.fastening_app import clean_studio_base, start_area
from cont_models.llm.base import LLMResponse

# phys3d 세션 state.link(v=1) 검사 규칙(feat/shared-state-u1u2 session.validate_link)과 같은 형식 — 형식만 맞춘 사본이다.
RE_PROJECT, RE_RESULT = re.compile(r"^prj-\d{3,}$"), re.compile(r"^(str|scn|img)-\d{3,}-[0-9a-f]{12}$")
RE_SHA64, RE_WORLD = re.compile(r"^[0-9a-f]{64}$"), re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$")


def u1_shape_ok(link):
    assert set(link) <= {"v", "project_id", "studio_result", "world", "geom_at_open", "selection", "target"} and link["v"] == 1
    assert RE_PROJECT.match(link["project_id"])
    r = link["studio_result"]
    assert set(r) == {"id", "version", "sha256"} and RE_RESULT.match(r["id"]) and isinstance(r["version"], int) and r["version"] >= 1 and RE_SHA64.match(r["sha256"])
    w = link["world"]
    assert set(w) <= {"id", "version", "target_id"} and RE_WORLD.match(w["id"]) and RE_SHA64.match(w["version"]) and RE_WORLD.match(w["target_id"])


class Canned:
    name = model = "canned"

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), 0

    def complete(self, messages, **opts):
        self.calls += 1
        return LLMResponse(self.replies.pop(0), "canned", "canned")


class NoGen:
    name, real = "forbidden", True

    def generate(self, *a, **k):
        raise AssertionError("이미지 생성기가 불렸다")


def J(**kw):
    return json.dumps({"structure": kw}, ensure_ascii=False)


@pytest.fixture
def served(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_URL", "http://127.0.0.1:8770")
    prov = Canned(J(op="create", kind="beam", params={"length": 500, "load_n": 2000}), J(op="create", kind="pipe", params={}))
    srv = make_server(sc.StudioSession(prov, root=tmp_path, generator=NoGen()), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]

    def req(method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
        r = c.getresponse()
        data = r.read()
        c.close()
        try:
            return r.status, json.loads(data)
        except ValueError:
            return r.status, data.decode("utf-8")

    st, a = req("POST", "/api/turn", {"text": "보", "wait": True})
    st, b = req("POST", "/api/turn", {"text": "관", "wait": True})
    try:
        yield req, a["turn"]["data"]["structure"], b["turn"]["data"]["structure"], prov, tmp_path
    finally:
        srv.shutdown()
        srv.server_close()


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(root)).encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def test_seed_for_beam_has_u1_compatible_link_without_paths_or_values(served):
    req, beam, pipe, prov, root = served
    st, seed = req("GET", f"/api/result/{beam['id']}/physics_seed")
    assert st == 200 and seed["schema"] == "cont.link.seed/1" and seed["supported"] is True and seed["kind"] == "beam"
    u1_shape_ok(seed["link"])
    assert seed["link"]["project_id"] == "prj-001" and seed["link"]["studio_result"]["id"] == beam["id"]
    assert seed["link"]["studio_result"]["sha256"] == beam["sha256"] and seed["link"]["world"]["target_id"] == beam["target_id"]
    assert seed["link"]["world"]["version"] == beam["world_version"]
    assert seed["open_url"] == f"http://127.0.0.1:8770/?project=prj-001&result={beam['id']}"
    blob = json.dumps(seed["link"])
    assert "/" not in blob.replace(beam["id"], "") and "\\" not in blob and str(root) not in blob      # 경로·주소·값 복사 없음
    assert "params" not in seed["link"] and seed["params"] and seed["params"]["length"] == req("GET", f"/api/result/{beam['id']}")[1]["params"]["length"]


def test_seed_is_deterministic_and_unsupported_kinds_say_why(served):
    req, beam, pipe, prov, root = served
    assert req("GET", f"/api/result/{beam['id']}/physics_seed")[1] == req("GET", f"/api/result/{beam['id']}/physics_seed")[1]
    st, seed = req("GET", f"/api/result/{pipe['id']}/physics_seed")
    assert st == 200 and seed["supported"] is False and seed["link"] is None and "보 대상만" in seed["reason"] and "구멍 판" in seed["reason"]
    assert "open_url" not in seed


def test_seed_404_for_unknown_or_other_project(served):
    req, beam, pipe, prov, root = served
    assert req("GET", "/api/result/str-009-aaaaaaaaaaaa/physics_seed")[0] == 404
    assert req("GET", f"/api/result/{beam['id']}/physics_seed?project=prj-099")[0] == 404          # 없는 프로젝트로 대신 열지 않는다
    assert req("GET", "/api/result/img-001-aaaaaaaaaaaa/physics_seed")[0] == 404


def test_seed_without_physics_url_gives_no_open_url_and_says_so():
    rec = {"kind": "structure", "structure_kind": "beam", "project": "prj-001", "id": "str-001-" + "a" * 12, "sha256": "b" * 64, "version": 1,
           "target_id": "target.beam.001", "world_version": "c" * 64, "params": {}}
    seed = sl.physics_seed(rec, None, "")
    assert seed["supported"] is True and seed["reason"] and "CONT_PHYS3D_URL" in seed["reason"] and seed["open_url"] is None
    u1_shape_ok(seed["link"])


@pytest.mark.parametrize("bad", ["http://u:p@h:1", "http://h/?x=1", "file:///x", "javascript:1", "http://h/#a", "ftp://h", ""])
def test_base_url_rejects_credentials_queries_and_odd_schemes(bad):
    assert sl.clean_base(bad) == "" and clean_studio_base(bad) == ""


def test_reading_seed_changes_no_file_and_calls_no_model_or_generator(served):
    req, beam, pipe, prov, root = served
    before, calls = tree_hash(root), prov.calls
    for _ in range(3):
        req("GET", f"/api/result/{beam['id']}/physics_seed")
        req("GET", f"/api/result/{pipe['id']}/physics_seed")
        req("GET", "/api/state")
        req("GET", "/api/projects")
    assert tree_hash(root) == before and prov.calls == calls            # 읽기만: 파일·모델 호출 변화 없음(NoGen은 불리면 실패)


def test_state_carries_physics_url_and_page_start_area_matches_supported_actions(served):
    req, *_ = served
    st, state = req("GET", "/api/state")
    assert state["physics_url"] == "http://127.0.0.1:8770"
    st, page = req("GET", "/")
    assert st == 200 and "이미지 만들기" in page and "열전도 계산" in page and 'class="start"' not in page      # 큰 시작 카드는 없고 작은 동작만 둔다
    assert "파일 올리기는 아직" not in page and 'id="att"' not in page          # 미지원 업로드 단추·상시 안내는 기본 화면에 두지 않는다
    assert "업로드" not in page and page.count('type="file"') == 1 and 'accept=".txt,.md,.csv,.json,.png,.jpg,.jpeg,.webp"' in page   # 지원 형식만 받는 자료 올리기 하나(2026-12-06 U1 자료 영역). 미지원 형식을 받는 단추는 없다
    assert "내가 확인한 값만 Physics가 이어 받습니다" in page and "이어 받는 기능은 아직 연결되지 않았습니다" not in page          # 보는 확인한 값만 이어 받는 현재 동작을 안내한다(오래된 미연결 문구 제거)


def test_project_chip_shows_real_project_id(served):
    req, *_ = served
    st, page = req("GET", "/")
    assert 'id="h1"' in page and "sessionStorage.setItem(\"cont.project_name\"" in page


def test_public_studio_start_area_without_server_marks_server_needed_and_has_no_dead_links():
    html_, note = start_area("")
    assert html_.count("<i>Studio 서버 연결 필요") == 2 and "<a " not in html_ and "data-startnew" in html_
    assert "M10 볼트 조인트는 Physics 작업 화면의 대상이 아닙니다" in html_
    assert "파일 올리기" in note


def test_public_studio_start_area_with_server_links_only_to_that_server():
    html_, note = start_area("http://127.0.0.1:8771")
    assert html_.count('<a href="http://127.0.0.1:8771/"') == 2 and "서버 연결 필요" not in html_
    assert "열어 봐야 알 수 있습니다" in html_                                  # 연결을 확인했다고 적지 않는다


def test_fastening_page_keeps_existing_bolt_screen_and_start_area_hidden_in_talk_mode():
    from cont.dialogue import serve_fastening
    from cont.dialogue.fastening_chat import Session
    from cont.packs.fastening.example import example
    page = serve_fastening.app_page(Session(*example()))
    assert "작업을 시작하세요" in page and "무엇을 설계할까요?" not in page
    for keep in ('id="say"', 'id="rcard"', 'data-say=', 'pane-shape', 'data-new'):
        assert keep in page
    assert ".app[data-mode=talk] .start" in page

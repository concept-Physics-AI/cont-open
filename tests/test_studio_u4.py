"""U4: 프로젝트·결과 version·FLUX 지점·영구 보관(400턴 한도 해소). 공급자와 생성기는 정해 둔 가짜이며 실제 모델 시험이 아니다.
실제 모델·브라우저 인수는 tools/acceptance/u4_screen.py가 한다."""
import hashlib
import http.client
import json
import shutil
import threading

import pytest

from cont.dialogue import studio_chat as sc
from cont.dialogue.serve_studio import make_server
from cont.dialogue.studio_workspace import Workspace
from cont_models.generation import get_generator
from cont_models.llm.base import LLMResponse

SCENE = json.dumps({"make_scene": {"template": "hybrid_bonding_stack"}})
IMG = json.dumps({"make_image": {"prompt": "a steaming cup"}})


class Script:
    """정해 둔 답을 순서대로 주고, 다 쓰면 같은 일반 답을 되풀이한다. 받은 메시지를 모두 적어 둔다."""
    name = model = "script"

    def __init__(self, *replies, fill="네."):
        self.replies, self.fill, self.seen = list(replies), fill, []

    def complete(self, messages, **opts):
        self.seen.append(messages)
        return LLMResponse(self.replies.pop(0) if self.replies else self.fill, "script", "script")


@pytest.fixture
def stop():
    servers = []
    yield servers.append
    for s in servers:
        s.shutdown()
        s.server_close()


def session(root, provider=None, **kw):
    return sc.StudioSession(provider or Script(), root=root, generator=get_generator("fake"), **kw)


def serve(root, provider, stop):
    s = session(root, provider)
    srv = make_server(s, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    stop(srv)
    return s, srv


def call(srv, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=20)
    c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"} if body is not None else {})
    r = c.getresponse()
    data = r.read()
    ct = r.getheader("Content-Type", "")
    c.close()
    return r.status, (json.loads(data) if "json" in ct else data)


def say(srv, text, rid, project=None):
    return call(srv, "POST", "/api/turn", {"text": text, "request_id": rid, "wait": True, **({"project": project} if project else {})})[1]


def ids(res):
    return [r["id"] for r in res["results"]]


# --- 영구 보관: 400턴을 넘겨도 결과를 찾고, 화면 조회·모델 문맥은 따로 제한된다 ---
def test_results_survive_far_beyond_400_turns_and_restart(tmp_path):
    s = session(tmp_path, Script(IMG, SCENE))
    s.turn("그려줘")
    s.turn("장면 보여줘")
    first = [r["id"] for r in s.results()["results"]]
    assert len(first) == 2
    for n in range(430):
        s.turn(f"말 {n}")
    body = json.loads((tmp_path / "studio_chat.json").read_text(encoding="utf-8"))
    assert body["schema"] == 2 and len(body["turns"]) == 432                                    # 한도 없이 모두 남는다
    again = session(tmp_path)                                                                       # 재시작
    res = again.results()
    assert res["total"] == 2 and set(ids(res)) == set(first) and all(r["status"] == "ok" for r in res["results"])
    assert again.image_bytes(next(i for i in first if i.startswith("img-"))) is not None
    assert again.scene_spec(next(i for i in first if i.startswith("scn-"))) is not None


def test_screen_pages_and_model_context_are_limited_separately_from_storage(tmp_path):
    p = Script()
    s = session(tmp_path, p)
    for n in range(120):
        s.turn(f"말 {n}")
    st = s.state_json()
    assert st["turns_total"] == 120 and len(st["turns"]) == 60 and st["turns_more"]                  # 화면 상태는 최근 60턴
    pg = s.turns_page(before=st["turns"][0]["seq"], limit=40)
    assert len(pg["turns"]) == 40 and pg["has_more"] and pg["turns"][-1]["seq"] == st["turns"][0]["seq"] - 1
    sent = p.seen[-1]
    assert len(sent) < 120                                                                           # 모델 문맥은 저장된 턴 수와 무관하게 제한된다
    assert len(json.loads((tmp_path / "studio_chat.json").read_text(encoding="utf-8"))["turns"]) == 120


def test_old_schema1_file_is_converted_with_original_preserved(tmp_path):
    old = {"schema": 1, "turns": [{"text": "안녕", "kind": "chat", "reply": "안녕하세요"},
                                   {"text": "그려줘", "kind": "image", "reply": "만들었습니다", "data": {"image": {"id": "img-001-" + "a" * 12, "sha256": "x" * 64, "prompt": "p", "saved": True, "model": "m", "seed": 1, "real": False}}}]}
    raw = json.dumps(old, ensure_ascii=False, indent=1)
    (tmp_path / "studio_chat.json").write_text(raw, encoding="utf-8")
    s = session(tmp_path)
    assert [t.seq for t in s.turns] == [1, 2] and [t.prev for t in s.turns] == [0, 1] and s.head == 2
    assert (tmp_path / sc.BACKUP_V1).read_text(encoding="utf-8") == raw                              # 원본 그대로 보관
    assert json.loads((tmp_path / "studio_chat.json").read_text(encoding="utf-8"))["schema"] == 2
    r = s.results()["results"][0]
    assert r["version"] == 1 and r["parent"] is None and r["root"] == r["id"] and r["status"] == "missing"     # 옛 기록은 version 1로 읽고, 없는 파일은 숨기지 않는다


def test_failed_conversion_keeps_original_and_does_not_start_empty(tmp_path):
    bad = {"schema": 1, "turns": [{"text": "안녕", "kind": "chat", "reply": "안녕"}, {"text": 3, "kind": "chat", "reply": "x"}]}
    raw = json.dumps(bad)
    (tmp_path / "studio_chat.json").write_text(raw, encoding="utf-8")
    with pytest.raises(sc.StudioChatError):
        session(tmp_path)
    assert (tmp_path / "studio_chat.json").read_text(encoding="utf-8") == raw and not (tmp_path / sc.BACKUP_V1).exists()
    (tmp_path / "studio_chat.json").write_text("{깨진 파일", encoding="utf-8")
    with pytest.raises(sc.StudioChatError):
        session(tmp_path)
    assert (tmp_path / "studio_chat.json").read_text(encoding="utf-8") == "{깨진 파일"


def test_images_missing_from_records_are_recovered_only_when_name_matches_content(tmp_path):
    s = session(tmp_path, Script(IMG))
    s.turn("그려줘")
    iid = s.results()["results"][0]["id"]
    body = json.loads((tmp_path / "studio_chat.json").read_text(encoding="utf-8"))
    body["turns"], body["head"] = [], 0                                                                 # 옛 400턴 한도로 기록만 잘린 상황(파일은 남았다)
    (tmp_path / "studio_chat.json").write_text(json.dumps(body), encoding="utf-8")
    shutil.copy(tmp_path / "images" / (iid + ".png"), tmp_path / "images" / "img-009-aaaaaaaaaaaa.png")    # 이름과 내용이 맞지 않는 파일
    again = session(tmp_path)
    res = again.results()
    assert ids(res) == [iid] and res["results"][0]["recovered"] is True and res["results"][0]["status"] == "ok"
    assert again.image_bytes(iid) is not None and again.image_bytes("img-009-aaaaaaaaaaaa") is None


# --- 파일 누락·해시 불일치는 조용히 대체하지 않는다 ---
def test_missing_or_changed_files_are_reported_never_substituted(tmp_path, stop):
    s, srv = serve(tmp_path, Script(IMG, IMG, SCENE), stop)
    say(srv, "하나", "req-u4-a001")
    say(srv, "둘", "req-u4-a002")
    say(srv, "장면", "req-u4-a003")
    res = call(srv, "GET", "/api/results")[1]["results"]
    img_a, img_b = [r["id"] for r in res if r["kind"] == "image"]
    scn = next(r["id"] for r in res if r["kind"] == "scene")
    (tmp_path / "images" / (img_a + ".png")).write_bytes(b"\x89PNG\r\n\x1a\nchanged")
    (tmp_path / "scenes" / (scn + ".json")).unlink()
    st = {r["id"]: r["status"] for r in call(srv, "GET", "/api/results")[1]["results"]}
    assert st[img_a] == "changed" and st[scn] == "missing" and st[img_b] == "ok"
    assert call(srv, "GET", f"/api/image/{img_a}")[0] == 404 and call(srv, "GET", f"/api/scene/{scn}/view")[0] == 404
    assert call(srv, "POST", f"/api/scene/{scn}/version", {"view": {"azimuth": 10, "elevation": 20, "distance": 1.0}})[0] == 400
    assert call(srv, "GET", f"/api/result/{scn}")[1]["status"] == "missing"


# --- 결과 version ---
def test_scene_version_keeps_original_parent_and_is_idempotent(tmp_path, stop):
    s, srv = serve(tmp_path, Script(SCENE), stop)
    say(srv, "장면", "req-u4-b001")
    orig = call(srv, "GET", "/api/results")[1]["results"][0]
    before = (tmp_path / "scenes" / (orig["id"] + ".json")).read_bytes()
    stage = s.scene_spec(orig["id"])[0].stages[0].id
    view = {"azimuth": 80, "elevation": 10, "distance": 1.4, "stage_speed": [[stage, 2.0]]}
    st, r = call(srv, "POST", f"/api/scene/{orig['id']}/version", {"view": view, "label": "위에서 본 모습"})
    assert st == 201 and r["created"] and r["result"]["version"] == 2 and r["result"]["parent"] == orig["id"] and r["result"]["root"] == orig["id"]
    assert r["result"]["id"] != orig["id"] and r["result"]["spec_version"] == orig["spec_version"]            # 구조는 그대로, 보기만 다르다
    assert (tmp_path / "scenes" / (orig["id"] + ".json")).read_bytes() == before                               # 원본 파일은 그대로
    st2, again = call(srv, "POST", f"/api/scene/{orig['id']}/version", {"view": view})
    assert st2 == 200 and not again["created"] and again["result"]["id"] == r["result"]["id"]                   # 같은 내용이면 새로 만들지 않는다
    vs = call(srv, "GET", f"/api/result/{r['result']['id']}/versions")[1]["versions"]
    assert [v["version"] for v in vs] == [1, 2] and vs[1]["parent"] == vs[0]["id"] and all(v["status"] == "ok" for v in vs)
    assert call(srv, "POST", f"/api/scene/{orig['id']}/version", {"view": {**view, "stage_speed": [["없는단계", 2.0]]}})[0] == 400
    assert call(srv, "POST", f"/api/scene/{orig['id']}/version", {"view": {**view, "elevation": 200}})[0] == 400
    assert call(srv, "GET", "/api/results")[1]["total"] == 2


# --- FLUX 지점: 저장·재시작 후 복원·이어 하기 ---
def make_history(root):
    s = session(root, Script("처음 답", IMG, SCENE, "마지막 답"))
    s.turn("안녕")
    s.turn("그려줘")
    s.turn("장면 보여줘")
    s.turn("정리해줘")
    return s


def test_three_points_restore_after_restart_and_resume_preserves_original_line(tmp_path):
    s = make_history(tmp_path)
    img = next(r["id"] for r in s.results()["results"] if r["kind"] == "image")
    scn = next(r["id"] for r in s.results()["results"] if r["kind"] == "scene")
    part = s.scene_spec(scn)[0].parts[1].id
    stage = s.scene_spec(scn)[0].stages[1].id
    # 지점은 대화가 진행된 위치마다 다르다: 이미지 직후·장면 직후·마지막
    s.head = s.turns[1].seq
    p1 = s.save_point("이미지 직후", {"result_id": img}, None, 0.0)
    s.head = s.turns[2].seq
    cam = {"azimuth": 70, "elevation": 15, "distance": 1.3, "stage_speed": [[stage, 1.5]]}
    p2 = s.save_point("장면 직후", {"result_id": scn, "parts": [part]}, cam, 3.5)
    s.head = s.turns[3].seq
    p3 = s.save_point("마지막", None, None, 0.0)
    assert [p1["head_seq"], p2["head_seq"], p3["head_seq"]] == [2, 3, 4] and p3["subject"] is None                 # 대상 없는 지점
    assert p2["subject"]["kind"] == "scene" and p2["conditions"]["result_id"] == scn and p1["conditions"]["result_id"] == img
    assert p2["result_heads"][scn] == scn and p2["result_heads"][img] == img

    again = session(tmp_path)                                                                                    # 재시작
    assert again.flux.page()["total"] == 3 and again.head == 4
    originals = [(t.seq, t.prev, t.text, t.reply) for t in again.turns]
    result_ids = ids(again.results())
    got = again.resume(p2["id"])
    assert got["restore"] == {"selection": {"result_id": scn, "parts": [part]}, "camera": {**cam, "stage_speed": [[stage, 1.5]]}, "playback_t": 3.5} and not got["warnings"]
    assert again.head == 3 and [t.text for t in again.chain()] == ["안녕", "그려줘", "장면 보여줘"]
    assert got["kept_point"] is None                                                                                # 원래 끝(마지막)은 이미 지점이다
    t = again.turn("다른 방법으로 해줘")
    assert t.prev == 3 and t.seq == 5 and [x.text for x in again.chain()] == ["안녕", "그려줘", "장면 보여줘", "다른 방법으로 해줘"]
    assert [(x.seq, x.prev, x.text, x.reply) for x in again.turns[:4]] == originals                              # 원래 흐름은 바뀌지 않았다
    assert set(result_ids) <= set(ids(again.results()))                                                           # 결과는 하나도 사라지지 않았다
    third = again.resume(p3["id"])                                                                              # 원래 흐름 끝으로 돌아온다
    assert again.head == 4 and [x.text for x in again.chain()][-1] == "정리해줘" and not third["warnings"]
    again2 = session(tmp_path)
    assert again2.head == 4 and len(again2.turns) == 5


def test_resume_keeps_the_current_tip_when_it_is_not_a_point_yet(tmp_path):
    s = make_history(tmp_path)
    s.head = s.turns[1].seq
    p = s.save_point("이미지 직후")
    s.head = s.turns[3].seq                                                                                         # 이 위치는 어느 지점도 아니다
    got = s.resume(p["id"])
    assert got["kept_point"] and got["kept_point"]["auto"] and got["kept_point"]["head_seq"] == 4
    s.turn("새 갈래")
    back = s.resume(got["kept_point"]["id"])
    assert s.head == 4 and "새 갈래" not in [t.text for t in s.chain()] and not back["warnings"]
    assert any(t.text == "새 갈래" for t in s.turns)                                                                 # 갈래도 지워지지 않는다


def test_resume_does_not_change_existing_results_or_point_conditions(tmp_path):
    s = make_history(tmp_path)
    scn = next(r["id"] for r in s.results()["results"] if r["kind"] == "scene")
    p = s.save_point("장면 직후", {"result_id": scn})
    before_file = (tmp_path / "scenes" / (scn + ".json")).read_bytes()
    before_point = s.flux.get(p["id"])
    new, _ = s.add_scene_version(scn, {"azimuth": 10, "elevation": 20, "distance": 1.0})
    s.resume(p["id"])
    assert (tmp_path / "scenes" / (scn + ".json")).read_bytes() == before_file and s.flux.get(p["id"]) == before_point
    assert s.flux.get(p["id"])["result_heads"][scn] == scn and new["version"] == 2                                  # 지점은 만든 때의 최신 version을 기억한다
    assert s.save_point("다음")["result_heads"][scn] == new["id"]


def test_point_validation_rejects_unknown_results_parts_and_bad_numbers(tmp_path, stop):
    s, srv = serve(tmp_path, Script(SCENE), stop)
    say(srv, "장면", "req-u4-c001")
    scn = call(srv, "GET", "/api/results")[1]["results"][0]["id"]
    ok = {"selection": {"result_id": scn, "parts": []}, "camera": {"azimuth": 5, "elevation": 5, "distance": 1}, "playback_t": 1.0, "label": "확인"}
    assert call(srv, "POST", "/api/point", ok)[0] == 201
    for bad in ({"selection": {"result_id": "scn-099-" + "0" * 12}}, {"selection": {"result_id": scn, "parts": ["없는부품"]}},
                {"camera": {"azimuth": 999, "elevation": 0, "distance": 1}}, {"playback_t": -1}, {"playback_t": float("inf")}, {"label": "가" * 200}, {"selection": "x"}):
        assert call(srv, "POST", "/api/point", bad)[0] == 400, bad
    assert call(srv, "GET", "/api/points")[1]["total"] == 1
    assert call(srv, "POST", "/api/point/ckp-099/resume", {})[0] == 400


def test_resume_is_refused_while_a_job_is_running(tmp_path, stop):
    gate = threading.Event()

    class Slow(Script):
        def complete(self, messages, **opts):
            gate.wait(10)
            return super().complete(messages, **opts)

    s, srv = serve(tmp_path, Slow("a", "b"), stop)
    gate.set()
    say(srv, "하나", "req-u4-d001")
    pid = call(srv, "POST", "/api/point", {"label": "시작"})[1]["point"]["id"]
    gate.clear()
    call(srv, "POST", "/api/turn", {"text": "느린 요청", "request_id": "req-u4-d002"})
    st, r = call(srv, "POST", f"/api/point/{pid}/resume", {})
    assert st == 409
    gate.set()


# --- 프로젝트 ---
def test_two_projects_never_mix_conversations_results_points_or_files(tmp_path, stop):
    s, srv = serve(tmp_path, Script("A의 답", IMG, "B의 답", IMG, SCENE), stop)
    first = call(srv, "GET", "/api/state")[1]["project"]
    assert first["id"] == "prj-001"                                                                                  # 대상 없이 시작해도 프로젝트 ID가 있다
    st, made = call(srv, "POST", "/api/project", {"name": "두 번째"})
    pb = made["new_project"]["id"]
    assert st == 201 and pb == "prj-002" and (tmp_path / "projects" / pb).is_dir() is True
    say(srv, "A에서 안녕", "req-u4-e001")
    say(srv, "A 그림", "req-u4-e002")
    say(srv, "B에서 안녕", "req-u4-e003", pb)
    say(srv, "B 그림", "req-u4-e004", pb)                                                                           # 가짜 생성기라 같은 번호·같은 내용이면 같은 ID가 나온다
    say(srv, "B 장면", "req-u4-e005", pb)
    a, b = call(srv, "GET", "/api/results")[1], call(srv, "GET", f"/api/results?project={pb}")[1]
    assert a["total"] == 1 and b["total"] == 2 and a["project"] == "prj-001" and b["project"] == pb
    a_img = a["results"][0]["id"]
    b_img = next(r["id"] for r in b["results"] if r["kind"] == "image")
    assert a_img == b_img                                                                                             # 같은 ID라도 프로젝트가 다르면 다른 결과다
    (tmp_path / "projects" / pb / "images" / (b_img + ".png")).write_bytes(b"\x89PNGtampered")
    assert call(srv, "GET", f"/api/image/{a_img}")[0] == 200 and call(srv, "GET", f"/api/image/{b_img}?project={pb}")[0] == 404
    assert [t["text"] for t in call(srv, "GET", "/api/state")[1]["turns"]] == ["A에서 안녕", "A 그림"]
    assert [t["text"] for t in call(srv, "GET", f"/api/state?project={pb}")[1]["turns"]] == ["B에서 안녕", "B 그림", "B 장면"]
    scn_b = next(r["id"] for r in b["results"] if r["kind"] == "scene")
    assert call(srv, "GET", f"/api/scene/{scn_b}/view")[0] == 404 and call(srv, "GET", f"/api/scene/{scn_b}/view?project={pb}")[0] == 200            # A에서는 B의 장면을 열 수 없다
    assert call(srv, "POST", "/api/point", {"selection": {"result_id": scn_b}})[0] == 400                              # A의 지점에 B의 결과를 선택할 수 없다
    assert call(srv, "POST", "/api/point", {"project": pb, "selection": {"result_id": scn_b}, "label": "B 지점"})[0] == 201
    assert call(srv, "GET", "/api/points")[1]["total"] == 0 and call(srv, "GET", f"/api/points?project={pb}")[1]["total"] == 1
    assert call(srv, "GET", "/api/results?project=prj-009")[0] == 404
    assert call(srv, "POST", "/api/turn", {"text": "안녕", "project": "prj-009"})[0] == 404


def test_projects_and_active_conversations_restore_after_restart(tmp_path):
    ws = Workspace.from_session(session(tmp_path, Script("A", "B")))
    b = ws.create("두 번째")
    ws.get().turn("A에서 말")
    ws.get(b["id"]).turn("B에서 말")
    ws2 = Workspace.from_session(session(tmp_path))
    assert [p["id"] for p in ws2.projects] == ["prj-001", "prj-002"]
    assert [t.text for t in ws2.get().turns] == ["A에서 말"] and [t.text for t in ws2.get("prj-002").turns] == ["B에서 말"]
    with pytest.raises(Exception):
        ws2.get("prj-777")
    (tmp_path / "studio_projects.json").write_text("{깨짐", encoding="utf-8")
    with pytest.raises(Exception):
        Workspace.from_session(session(tmp_path))                                                                     # 목록을 못 읽으면 빈 목록으로 시작해 덮어쓰지 않는다
    assert (tmp_path / "studio_projects.json").read_text(encoding="utf-8") == "{깨짐"


def test_same_request_id_for_another_project_is_a_conflict(tmp_path, stop):
    s, srv = serve(tmp_path, Script("a", "b"), stop)
    pb = call(srv, "POST", "/api/project", {"name": "둘"})[1]["new_project"]["id"]
    assert call(srv, "POST", "/api/turn", {"text": "안녕", "request_id": "req-u4-f001", "wait": True})[0] == 200
    assert call(srv, "POST", "/api/turn", {"text": "안녕", "request_id": "req-u4-f001", "project": pb})[0] == 409
    job = call(srv, "POST", "/api/turn", {"text": "둘째", "request_id": "req-u4-f002", "project": pb, "wait": True})[1]["job"]
    assert job["project"] == pb and job["status"] == "completed"


def test_project_name_validation(tmp_path, stop):
    s, srv = serve(tmp_path, Script(), stop)
    for bad in ({"name": ""}, {"name": "  "}, {"name": "가" * 61}, {"name": 3}, {}):
        assert call(srv, "POST", "/api/project", bad)[0] == 400, bad
    assert call(srv, "GET", "/api/projects")[1]["default"] == "prj-001"


# --- 작업 저장·두 창 충돌 ---
def test_job_is_not_accepted_when_its_record_cannot_be_saved(tmp_path, stop):
    p = Script("답")
    s, srv = serve(tmp_path, p, stop)
    (tmp_path / "studio_jobs.json.tmp").mkdir()                                            # 작업 기록 파일을 쓸 수 없게 만든다
    st, r = call(srv, "POST", "/api/turn", {"text": "안녕", "request_id": "req-u4-g001"})
    assert st == 503 and "접수하지 않았습니다" in r["error"] and p.seen == []                      # 모델에 보내지 않았고 정상 접수처럼 보이지 않는다
    assert call(srv, "GET", "/api/state")[1]["jobs"]["active"] == []
    (tmp_path / "studio_jobs.json.tmp").rmdir()                                              # 저장이 되살아나면 같은 요청 ID로 다시 보낼 수 있다
    assert call(srv, "POST", "/api/turn", {"text": "안녕", "request_id": "req-u4-g001", "wait": True})[1]["job"]["status"] == "completed"


def test_result_file_saved_but_record_not_saved_is_marked_recoverable_then_recovered(tmp_path, stop):
    s, srv = serve(tmp_path, Script(IMG), stop)
    (tmp_path / "studio_chat.json.tmp").mkdir()                                              # 대화 기록 파일을 쓸 수 없게 만든다
    r = say(srv, "그려줘", "req-u4-h001")
    assert r["job"]["status"] == "completed" and r["job"]["result"]["recoverable"] is True
    assert any("복구됨" in n for n in r["job"]["notes"])                                         # 완료로만 표시하지 않는다
    (tmp_path / "studio_chat.json.tmp").rmdir()
    again = session(tmp_path)
    res = again.results()
    assert res["total"] == 1 and res["results"][0]["recovered"] is True and again.image_bytes(res["results"][0]["id"]) is not None


def test_second_window_with_stale_latest_version_is_rejected(tmp_path, stop):
    s, srv = serve(tmp_path, Script(SCENE), stop)
    say(srv, "장면", "req-u4-i001")
    orig = call(srv, "GET", "/api/results")[1]["results"][0]
    assert orig["latest"] is True
    a = call(srv, "POST", f"/api/scene/{orig['id']}/version", {"expect_latest": orig["id"], "view": {"azimuth": 10, "elevation": 10, "distance": 1}})   # A창
    assert a[0] == 201
    b = call(srv, "POST", f"/api/scene/{orig['id']}/version", {"expect_latest": orig["id"], "view": {"azimuth": 50, "elevation": 10, "distance": 1}})   # B창: 오래된 화면
    assert b[0] == 409 and b[1]["latest"] == a[1]["result"]["id"]
    assert call(srv, "GET", "/api/results")[1]["total"] == 2                                 # B창의 저장은 반영되지 않았다
    ok = call(srv, "POST", f"/api/scene/{orig['id']}/version", {"view": {"azimuth": 50, "elevation": 10, "distance": 1}})
    assert ok[0] == 201 and ok[1]["result"]["version"] == 3 and ok[1]["result"]["parent"] == orig["id"]       # 의도해서 원본에서 갈라 만들면 허용


def test_finished_job_attaches_to_its_own_project_even_if_the_screen_moved(tmp_path, stop):
    gate = threading.Event()

    class Slow(Script):
        def complete(self, messages, **opts):
            gate.wait(10)
            return super().complete(messages, **opts)

    s, srv = serve(tmp_path, Slow(IMG), stop)
    pb = call(srv, "POST", "/api/project", {"name": "둘"})[1]["new_project"]["id"]
    job = call(srv, "POST", "/api/turn", {"text": "A에서 그려줘", "request_id": "req-u4-j001", "project": "prj-001"})[1]["job"]
    assert call(srv, "GET", f"/api/state?project={pb}")[1]["jobs"]["active"][0]["project"] == "prj-001"      # 화면이 B를 보고 있어도 작업은 A의 것
    gate.set()
    done = call(srv, "GET", f"/api/job/{job['job_id']}")[1]
    for _ in range(100):
        if done["status"] == "completed":
            break
        threading.Event().wait(0.1)
        done = call(srv, "GET", f"/api/job/{job['job_id']}")[1]
    assert call(srv, "GET", "/api/results")[1]["total"] == 1 and call(srv, "GET", f"/api/results?project={pb}")[1]["total"] == 0

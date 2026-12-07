"""한 CAD의 여러 위치마다 독립 검토 창(MP-04·MP-10~): 서버 API 수준. 브라우저가 필요 없다.

검토 A·B·C가 각자 위치 참조·대화·조건·가설·근거·실행을 가진다. 한 창을 고정한 채 다른 위치를 눌러도 A의 대화·조건이 유지되고,
늦게 온 응답은 원래 검토로 들어간다. 배치 변경·닫기는 계산을 일으키지 않고 자료를 지우지 않는다. 프로젝트 A/B는 섞이지 않는다.
"""
from __future__ import annotations

import base64
import json
import threading
import time
import urllib.request

import pytest

from cont.view.phys3d.server import make_server

gmsh = pytest.importorskip("gmsh")


class _Gate:
    """질문 문구에 따라 응답을 붙잡아 두는 테스트용 응답. 'HOLD:<키>'가 들어 있으면 그 키가 풀릴 때까지 기다린다."""
    name, model = "test-mode", "t"

    def __init__(self):
        self.gates: dict[str, threading.Event] = {}
        self.entered: dict[str, threading.Event] = {}
        self.seen: list[list[tuple[str, str]]] = []

    def gate(self, key):
        self.gates.setdefault(key, threading.Event())
        self.entered.setdefault(key, threading.Event())
        return self.gates[key], self.entered[key]

    def complete(self, messages, **opts):
        from cont_models.llm import LLMResponse
        self.seen.append([(m.role, m.content) for m in messages])
        last = messages[-1].content
        for k, g in list(self.gates.items()):
            if f"HOLD:{k}" in last:
                self.entered[k].set()
                assert g.wait(30)
        return LLMResponse(text="테스트용 응답: " + last[:30], provider="test", model="t")


def _plate(tmp_path):
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("plate")
        box = gmsh.model.occ.addBox(0, 0, 0, 120, 60, 4)
        c = gmsh.model.occ.addCylinder(40, 30, -1, 0, 0, 6, 8)
        gmsh.model.occ.cut([(3, box)], [(3, c)])
        gmsh.model.occ.synchronize()
        f = tmp_path / "plate.step"
        gmsh.write(str(f))
    finally:
        gmsh.finalize()
    return f


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "d"))
    prov = _Gate()
    s = make_server(0, "review-test", prov)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{s.server_address[1]}"
    try:
        yield base, prov, _plate(tmp_path)
    finally:
        for g in prov.gates.values():
            g.set()
        s.shutdown()
        s.server_close()


def post(base, body):
    req = urllib.request.Request(base + "/api/target", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def get(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _target(base, f, project="proj-a"):
    st, t = post(base, {"action": "import", "filename": f.name, "b64": base64.b64encode(f.read_bytes()).decode(), "project": project})
    assert st == 200, t
    return t


def _faces(t):
    refs = t["solver"]["refs"]
    by = {v: int(k) for k, v in refs.items()}
    return by


def _mk(base, tid, part, name, project="proj-a", **kw):
    st, r = post(base, {"action": "review_create", "id": tid, "part_id": part, "name": name, "project": project, **kw})
    assert st == 200, r
    return r["review"]


def _runs(base, tid, project="proj-a"):
    return get(base, f"/api/target?id={tid}&project={project}")[1]["runs"]


def test_three_reviews_keep_separate_selection_thread_conditions_and_hypotheses(env):
    base, prov, f = env
    t = _target(base, f)
    tid, by = t["target_id"], _faces(t)
    a = _mk(base, tid, by["hole.1"], "구멍 주변")
    b = _mk(base, tid, by["edge.x1"], "하중면")
    c = _mk(base, tid, by["top"], "윗면")
    assert [x["badge"] for x in (a, b, c)] == ["A", "B", "C"] and len({a["review_id"], b["review_id"], c["review_id"]}) == 3
    assert a["selection"]["part_id"] == by["hole.1"] and b["selection"]["part_id"] == by["edge.x1"]
    assert all(x["selection"]["geometry_sha256"] == t["source"]["sha256"] and x["valid"] for x in (a, b, c))
    # 각자 대화
    for x, q in ((a, "구멍 둘레 응력은?"), (b, "하중면 경계는?")):
        st, r = post(base, {"action": "review_chat", "id": tid, "review_id": x["review_id"], "text": q, "request_id": "rq-" + x["badge"], "project": "proj-a"})
        assert st == 200 and r["review_id"] == x["review_id"]
    # 각자 조건
    st, ra = post(base, {"action": "review_conditions", "id": tid, "review_id": a["review_id"], "project": "proj-a", "params": {"material": "steel", "load_n": 5000, "load_face": "edge.x1"}})
    assert st == 200
    st, rb = post(base, {"action": "review_conditions", "id": tid, "review_id": b["review_id"], "project": "proj-a", "params": {"material": "aluminum", "load_n": 800, "load_face": "edge.y1"}})
    assert st == 200
    # 각자 가설·근거
    st, h = post(base, {"action": "review_hyp", "op": "add", "id": tid, "review_id": a["review_id"], "claim": "구멍 가장자리에서 응력이 집중된다", "test": "하중 2배로 비교", "project": "proj-a"})
    assert st == 200 and h["hypotheses"][0]["status"] == "unverified"
    cur = get(base, f"/api/target?id={tid}&project=proj-a")[1]
    rv = {x["review_id"]: x for x in cur["reviews"]}
    ra_, rb_, rc_ = rv[a["review_id"]], rv[b["review_id"]], rv[c["review_id"]]
    assert [m["text"] for m in ra_["thread"] if m["role"] == "user"] == ["구멍 둘레 응력은?"]
    assert [m["text"] for m in rb_["thread"] if m["role"] == "user"] == ["하중면 경계는?"]
    assert rc_["thread"] == [] and rc_["conditions"] is None and rc_["hypotheses"] == []
    assert ra_["conditions"]["params"]["material"] == "steel" and rb_["conditions"]["params"]["material"] == "aluminum"
    assert rb_["hypotheses"] == []
    # 모델에 간 문맥: A의 질문에는 B의 대화가 없다(참조하지 않았으므로)
    sent_a = next(m for m in prov.seen if m[-1][1] == "구멍 둘레 응력은?")
    assert "하중면 경계는?" not in json.dumps(sent_a, ensure_ascii=False) and "구멍 주변" in json.dumps(sent_a, ensure_ascii=False)
    # 계산 없이 만들고 조건만 저장했으므로 실행 이력이 없다
    assert cur["runs"] == []


def test_pinned_A_keeps_chat_and_conditions_when_B_is_selected_and_late_reply_lands_in_original_review(env):
    base, prov, f = env
    t = _target(base, f)
    tid, by = t["target_id"], _faces(t)
    a = _mk(base, tid, by["hole.1"], "A")
    b = _mk(base, tid, by["edge.x0"], "B")
    post(base, {"action": "review_conditions", "id": tid, "review_id": a["review_id"], "project": "proj-a", "params": {"material": "steel", "load_n": 5000}})
    gA, eA = prov.gate("A")
    gB, eB = prov.gate("B")
    out = {}
    thA = threading.Thread(target=lambda: out.__setitem__("A", post(base, {"action": "review_chat", "id": tid, "review_id": a["review_id"], "text": "HOLD:A 먼저 물음", "request_id": "ra", "project": "proj-a"})))
    thA.start()
    assert eA.wait(30)
    # A가 대기 중일 때 활성 창을 B로 옮기고 B에도 질문한다
    assert post(base, {"action": "review_layout", "id": tid, "active": b["review_id"], "panels": {}, "project": "proj-a"})[0] == 200
    thB = threading.Thread(target=lambda: out.__setitem__("B", post(base, {"action": "review_chat", "id": tid, "review_id": b["review_id"], "text": "HOLD:B 나중에 물음", "request_id": "rb", "project": "proj-a"})))
    thB.start()
    assert eB.wait(30)
    gB.set()                                                                        # B 응답이 먼저 온다(역순)
    thB.join(30)
    # A의 조건을 다른 탭에서 바꾼다(A의 응답 대기 중)
    assert post(base, {"action": "review_conditions", "id": tid, "review_id": a["review_id"], "project": "proj-a", "params": {"material": "steel", "load_n": 9000}})[0] == 200
    gA.set()
    thA.join(30)
    assert out["A"][0] == 200 and out["B"][0] == 200
    cur = get(base, f"/api/target?id={tid}&project=proj-a")[1]
    rv = {x["review_id"]: x for x in cur["reviews"]}
    A, B = rv[a["review_id"]], rv[b["review_id"]]
    assert [m["role"] for m in A["thread"]] == ["user", "assistant"] and "먼저 물음" in A["thread"][0]["text"]
    assert [m["role"] for m in B["thread"]] == ["user", "assistant"] and "나중에 물음" in B["thread"][0]["text"]
    assert "먼저 물음" not in json.dumps(B["thread"], ensure_ascii=False)             # 늦게 온 A의 응답이 B에 들어가지 않았다
    assert A["thread"][1]["stale_input"] is True                                    # 응답이 오기 전에 조건이 바뀌었음을 표시
    assert A["conditions"]["load_n"] == 9000 and A["conditions"]["params"]["load_n"] == 9000   # 다른 탭의 조건 변경이 응답 저장으로 되돌아가지 않았다
    assert cur["layout"]["active"] == b["review_id"]
    # 같은 요청 ID 재전송은 같은 요청으로 취급(중복 저장 없음)
    st, dup = post(base, {"action": "review_chat", "id": tid, "review_id": a["review_id"], "text": "HOLD:A 먼저 물음", "request_id": "ra", "project": "proj-a"})
    assert st == 200 and dup.get("duplicate") and len(get(base, f"/api/target?id={tid}&project=proj-a")[1]["reviews"][0]["thread"]) == 2


def test_same_position_alternative_branches_without_copying_results_and_layout_never_calculates(env):
    base, prov, f = env
    t = _target(base, f)
    tid, by = t["target_id"], _faces(t)
    a = _mk(base, tid, by["hole.1"], "A")
    post(base, {"action": "review_conditions", "id": tid, "review_id": a["review_id"], "project": "proj-a", "params": {"material": "steel", "load_n": 5000, "load_face": "edge.x1"}})
    st, run = post(base, {"action": "review_calc", "id": tid, "review_id": a["review_id"], "request_id": "c1", "project": "proj-a"})
    assert st == 200 and run["started"]
    for _ in range(120):
        r = _runs(base, tid)
        if r and r[0]["state"] in ("done", "failed"):
            break
        time.sleep(0.5)
    assert _runs(base, tid)[0]["state"] == "done" and _runs(base, tid)[0]["review_id"] == a["review_id"]
    n_runs = len(_runs(base, tid))
    a2 = _mk(base, tid, by["hole.1"], "", parent_id=a["review_id"])
    assert a2["badge"] == "A2" and a2["parent_id"] == a["review_id"] and a2["selection"]["part_id"] == a["selection"]["part_id"]
    assert a2["thread"] == [] and a2["conditions"]["params"]["load_n"] == 5000          # 조건은 부모에서 복사, 대화는 비어 시작
    assert len(_runs(base, tid)) == n_runs                                              # 분기가 새 실행을 만들지 않았다
    # 배치 변경·접기·닫기: 실행 수 불변, 자료 불변
    before = get(base, f"/api/target?id={tid}&project=proj-a")[1]
    st, l = post(base, {"action": "review_layout", "id": tid, "project": "proj-a", "active": a2["review_id"],
                        "panels": {a["review_id"]: {"x": 0.5, "y": 0.2, "collapsed": True}, a2["review_id"]: {"open": False}}})
    assert st == 200
    after = get(base, f"/api/target?id={tid}&project=proj-a")[1]
    assert len(after["runs"]) == n_runs and [r["thread"] for r in after["reviews"]] == [r["thread"] for r in before["reviews"]]
    assert after["layout"]["panels"][a2["review_id"]]["open"] is False and after["layout"]["panels"][a["review_id"]]["collapsed"] is True
    assert [r["review_id"] for r in after["reviews"]] == [r["review_id"] for r in before["reviews"]]        # 닫아도 검토는 그대로 있다
    # 같은 요청 ID 재전송은 같은 실행을 돌려준다
    st, again = post(base, {"action": "review_calc", "id": tid, "review_id": a["review_id"], "request_id": "c1", "project": "proj-a"})
    assert again["duplicate"] and len(_runs(base, tid)) == n_runs
    # 같은 입력을 다른 검토에서 요청하면 다시 풀지 않고 결과를 참조로 잇는다
    st, r2 = post(base, {"action": "review_calc", "id": tid, "review_id": a2["review_id"], "request_id": "c2", "project": "proj-a"})
    assert st == 200 and r2["run"]["state"] == "done" and r2["run"]["reused_from"] == _runs(base, tid)[0]["run_id"] and r2["run"]["review_id"] == a2["review_id"]


def test_cancel_discards_late_result_and_condition_change_marks_result_as_previous(env, monkeypatch):
    base, prov, f = env
    t = _target(base, f)
    tid, by = t["target_id"], _faces(t)
    a = _mk(base, tid, by["hole.1"], "A")
    post(base, {"action": "review_conditions", "id": tid, "review_id": a["review_id"], "project": "proj-a", "params": {"material": "steel", "load_n": 4000, "load_face": "edge.x1"}})
    # 계산 도중 조건 변경 → 결과는 '이전 조건' 결과로 남는다
    st, r = post(base, {"action": "review_calc", "id": tid, "review_id": a["review_id"], "request_id": "k1", "project": "proj-a"})
    assert st == 200
    post(base, {"action": "review_conditions", "id": tid, "review_id": a["review_id"], "project": "proj-a", "params": {"material": "steel", "load_n": 7000, "load_face": "edge.x1"}})
    for _ in range(120):
        run = _runs(base, tid)[0]
        if run["state"] in ("done", "failed", "cancelled"):
            break
        time.sleep(0.5)
    assert run["state"] == "done" and run["current_when_finished"] is False
    cur = get(base, f"/api/target?id={tid}&project=proj-a")[1]["reviews"][0]
    assert cur["current_fingerprint"] != run["fingerprint"]                         # 최신 조건과 다른 입력의 결과
    # 취소: 요청과 엔진 중단을 구분하고, 늦게 끝난 결과는 쓰지 않는다
    st, r = post(base, {"action": "review_calc", "id": tid, "review_id": a["review_id"], "request_id": "k2", "project": "proj-a"})
    rid = r["run"]["run_id"]
    st, cx = post(base, {"action": "review_cancel", "id": tid, "run_id": rid, "project": "proj-a"})
    assert st == 200 and cx["cancel_requested"]
    for _ in range(60):
        run2 = next(x for x in _runs(base, tid) if x["run_id"] == rid)
        if run2["state"] == "cancelled":
            break
        time.sleep(0.5)
    assert run2["state"] == "cancelled" and "cancel_requested_at" in run2
    st, again = post(base, {"action": "review_cancel", "id": tid, "run_id": rid, "project": "proj-a"})
    assert again["cancel_requested"] is False                                        # 이미 끝난 실행은 다시 취소하지 않는다


def test_project_a_and_b_do_not_mix(env):
    base, prov, f = env
    t = _target(base, f, "proj-a")
    tid, by = t["target_id"], _faces(t)
    a = _mk(base, tid, by["hole.1"], "A")
    assert get(base, f"/api/targets?project=proj-a")[1]["targets"][0]["target_id"] == tid
    assert get(base, f"/api/targets?project=proj-b")[1]["targets"] == []
    assert get(base, f"/api/target?id={tid}&project=proj-b")[0] == 403
    assert get(base, f"/api/target/result?id={tid}&result=res-x&project=proj-b")[0] == 403
    for body in ({"action": "review_create", "part_id": by["top"]}, {"action": "review_chat", "review_id": a["review_id"], "text": "x", "request_id": "z"},
                 {"action": "review_layout", "active": a["review_id"], "panels": {}}, {"action": "note", "part_id": by["top"], "text": "침범"}):
        st, r = post(base, {"id": tid, "project": "proj-b", **body})
        assert st == 403 and r.get("project_mismatch"), (body, r)
    cur = get(base, f"/api/target?id={tid}&project=proj-a")[1]
    assert len(cur["reviews"]) == 1 and cur["notes"] == [] and cur["reviews"][0]["thread"] == []


def test_cad_revision_change_marks_reviews_for_reconnect_and_blocks_calc(env, tmp_path):
    base, prov, f = env
    st, blank = post(base, {"action": "create", "name": "빈 작업", "project": "proj-a"})
    tid = blank["target_id"]
    assert post(base, {"action": "attach", "id": tid, "filename": f.name, "b64": base64.b64encode(f.read_bytes()).decode(), "project": "proj-a"})[0] == 200
    t = get(base, f"/api/target?id={tid}&project=proj-a")[1]
    by = _faces(t)
    a = _mk(base, tid, by["hole.1"], "A")
    # 원본 지문이 달라진 상태를 만든다(저장소 직접 수정 = 다른 CAD가 연결된 경우의 모사)
    from cont.view.phys3d import gen_target as gt
    def f2(rec):
        rec["source"]["sha256"] = "0" * 64
    gt._mutate(tid, f2, "proj-a")
    cur = get(base, f"/api/target?id={tid}&project=proj-a")[1]["reviews"][0]
    assert cur["valid"] is False and "재연결" in cur["valid_note"]
    post(base, {"action": "review_conditions", "id": tid, "review_id": a["review_id"], "project": "proj-a", "params": {"material": "steel", "load_n": 1000}})
    st, r = post(base, {"action": "review_calc", "id": tid, "review_id": a["review_id"], "request_id": "x", "project": "proj-a"})
    assert st == 400 and "재연결" in r["error"] and _runs(base, tid) == []


def test_review_drafts_are_server_side_conflict_safe_scoped_and_survive_restart(env, tmp_path):
    base, prov, f = env
    t = _target(base, f, "proj-a")
    tid, by = t["target_id"], _faces(t)
    a = _mk(base, tid, by["hole.1"], "A")
    rid = a["review_id"]

    def put(kind, value, base_rev=None, project="proj-a"):
        return post(base, {"action": "review_draft", "id": tid, "review_id": rid, "kind": kind, "value": value, "base_draft_rev": base_rev, "project": project})

    st, d1 = put("chat", "작성 중인 질문", 0)
    assert st == 200 and d1["draft"]["rev"] == 1
    st, d2 = put("cond", {"mat": "steel", "load": "4321"}, 0)
    assert st == 200
    cur = get(base, f"/api/target?id={tid}&project=proj-a")[1]["reviews"][0]
    assert cur["drafts"]["chat"]["value"] == "작성 중인 질문" and cur["drafts"]["cond"]["value"]["load"] == "4321"
    assert cur["rev"] == a["rev"] and cur["thread"] == [] and cur["run_count"] == 0 and prov.seen == []     # 초안은 입력 개정·대화·계산·모델 호출에 영향 없음
    # 오래된 기준으로 덮어쓰기는 막히고 서버 초안은 그대로, 현재 초안을 돌려준다
    st, c = put("chat", "다른 창에서 쓴 글", 0)
    assert st == 409 and c.get("draft_conflict") and c["current_draft"]["value"] == "작성 중인 질문"
    assert get(base, f"/api/target?id={tid}&project=proj-a")[1]["reviews"][0]["drafts"]["chat"]["value"] == "작성 중인 질문"
    # 같은 기준 두 요청이 동시에 오면 하나만 성공한다
    res = []
    ths = [threading.Thread(target=lambda v=v: res.append(put("chat", v, 1)[0])) for v in ("동시 가", "동시 나")]
    [x.start() for x in ths]; [x.join() for x in ths]
    assert sorted(res) == [200, 409]
    # 다른 프로젝트는 읽지도 쓰지도 못한다
    assert put("chat", "침범", None, "proj-b")[0] == 403
    # 새 서버 프로세스(재시작)에서도 같은 초안이 읽힌다
    s2 = make_server(0, "review-test2", prov)
    threading.Thread(target=s2.serve_forever, daemon=True).start()
    try:
        b2 = f"http://127.0.0.1:{s2.server_address[1]}"
        got = get(b2, f"/api/target?id={tid}&project=proj-a")[1]["reviews"][0]["drafts"]
        assert got["cond"]["value"]["load"] == "4321" and got["chat"]["value"] in ("동시 가", "동시 나")
    finally:
        s2.shutdown(); s2.server_close()
    # 지우기는 개정을 올린다(늦은 쓰기가 되살리지 못한다)
    cur = get(base, f"/api/target?id={tid}&project=proj-a")[1]["reviews"][0]["drafts"]["chat"]
    st, cl = put("chat", "", cur["rev"])
    assert st == 200 and cl["draft"]["value"] is None
    assert put("chat", "늦게 도착한 옛 글", cur["rev"])[0] == 409
    assert put("bad", "x")[0] == 400


def test_context_carries_evidence_bodies_sources_condition_diffs_without_mixing_reviews(env):
    base, prov, f = env
    t = _target(base, f, "proj-a")
    tid, by = t["target_id"], _faces(t)
    a, b = _mk(base, tid, by["hole.1"], "A"), _mk(base, tid, by["top"], "B")
    ra, rb = a["review_id"], b["review_id"]

    def hyp(rid, claim):
        st, r = post(base, {"action": "review_hyp", "id": tid, "project": "proj-a", "review_id": rid, "op": "add", "claim": claim})
        assert st == 200, r
        return r["review"]["hypotheses"][-1]["id"] if "review" in r else r["hypotheses"][-1]["id"]
    ha, hb = hyp(ra, "A 가설: 구멍 가장자리 집중"), hyp(rb, "B 가설: 윗면은 영향 적음")
    for rid, hid, role, text, src in ((ra, ha, "support", "A 지지 근거: 구멍 주변 변형 관찰", "현장 사진 12"), (ra, ha, "oppose", "A 반대 근거: 하중면 쪽이 더 크게 휨", "측정 3회"),
                                      (rb, hb, "support", "B 전용 근거: 윗면 변형 거의 없음", "")):
        st, r = post(base, {"action": "review_hyp", "id": tid, "project": "proj-a", "review_id": rid, "op": "evidence", "hyp_id": hid, "role": role, "kind": "observation", "text": text, "source": src})
        assert st == 200, r
    st, r = post(base, {"action": "review_chat", "id": tid, "project": "proj-a", "review_id": ra, "text": "근거를 종합하면?", "request_id": "ctx-1"})
    assert st == 200
    sys_a = [m for m in prov.seen[-1] if m[0] == "system"][0][1]
    assert "A 지지 근거" in sys_a and "A 반대 근거" in sys_a and "현장 사진 12" in sys_a                 # 근거 본문·출처·반대 근거가 전달된다
    assert "B 전용 근거" not in sys_a and "B 가설" not in sys_a                                        # 다른 검토 내용은 참조 지정 전에는 섞이지 않는다
    msg = get(base, f"/api/target?id={tid}&project=proj-a")[1]["reviews"][0]["thread"][-1]
    assert msg["role"] == "assistant" and len(msg["used_evidence"]) == 2                             # 사용한 근거 ID가 응답에 기록된다
    assert len(sys_a) < 20000

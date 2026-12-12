"""범용 작업 공간 저장·원본·단위·구멍 판 계산 연결(서버 API 수준). 브라우저가 필요 없다.

- 저장 결함: AI 응답을 기다리는 동안(또는 다른 탭에서) 바뀐 재료·메모·이력이 응답 저장 때 사라지지 않는다. 저장 시점에 충돌을 처리한다.
- CAD 원본: 올린 바이트가 보관되고 파일 지문·대상 ID·부위·개정에 연결된다. 단위 선언 없는 파일은 확인 전까지 치수·계산에 쓰지 않는다.
- 구멍 판: STEP에서 지원 범위(판 + 관통 구멍)를 형상으로 확인하고 기존 계산기로 푼다. 범위 밖(블록 등)은 계산하지 않는다.
"""
from __future__ import annotations

import base64
import hashlib
import json
import threading
import urllib.request

import pytest

from cont.view.phys3d.server import make_server

gmsh = pytest.importorskip("gmsh")


class _Slow:
    """AI 응답을 시험이 풀어 줄 때까지 붙잡아 둔다(테스트용 응답)."""
    name, model = "test-mode", "t"

    def __init__(self):
        self.entered, self.release, self.seen = threading.Event(), threading.Event(), []

    def complete(self, messages, **opts):
        from cont_models.llm import LLMResponse
        self.seen.append([(m.role, m.content) for m in messages])
        self.entered.set()
        assert self.release.wait(30)
        return LLMResponse(text="테스트용 응답입니다.", provider="test", model="t")


def _step(tmp_path, name, build):
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add(name)
        build()
        gmsh.model.occ.synchronize()
        f = tmp_path / f"{name}.step"
        gmsh.write(str(f))
    finally:
        gmsh.finalize()
    return f


@pytest.fixture()
def plate_step(tmp_path):
    def b():
        box = gmsh.model.occ.addBox(0, 0, 0, 120, 60, 4)
        c = gmsh.model.occ.addCylinder(40, 30, -1, 0, 0, 6, 8)
        gmsh.model.occ.cut([(3, box)], [(3, c)])
    return _step(tmp_path, "plate", b)


@pytest.fixture()
def block_step(tmp_path):
    return _step(tmp_path, "block", lambda: gmsh.model.occ.addBox(0, 0, 0, 50, 30, 20))


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "d"))
    prov = _Slow()
    s = make_server(0, "store-test", prov)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{s.server_address[1]}", prov
    finally:
        prov.release.set()
        s.shutdown()
        s.server_close()


def _post(base, body):
    req = urllib.request.Request(base + "/api/target", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _get(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"_status": e.code, **json.loads(e.read())}


def _imp(base, f, name=""):
    st, t = _post(base, {"action": "import", "filename": f.name, "b64": base64.b64encode(f.read_bytes()).decode(), "name": name})
    assert st == 200, t
    return t


# ---------------------------------------------------------------- 1. 저장 결함
def test_changes_during_ai_wait_survive_in_two_tabs(srv, block_step):
    base, prov = srv
    t = _imp(base, block_step)
    tid, pid = t["target_id"], t["parts"][0]["id"]
    rev_seen_by_tab_a = _get(base, "/api/target?id=" + tid)["revision"]
    out = {}
    th = threading.Thread(target=lambda: out.update(zip(("st", "r"), _post(base, {"action": "chat", "id": tid, "part_id": pid, "text": "이 부위는?", "base_revision": rev_seen_by_tab_a}))))
    th.start()
    assert prov.entered.wait(30)                                                       # 탭 A가 AI 응답을 기다리는 중
    # 탭 B: 같은 대상에서 재료·메모를 바꾼다
    assert _post(base, {"action": "material", "id": tid, "part_id": pid, "material": "aluminum"})[0] == 200
    assert _post(base, {"action": "note", "id": tid, "part_id": pid, "text": "B 탭 메모"})[0] == 200
    assert _post(base, {"action": "calc", "id": tid, "part_id": pid})[0] == 409          # 실행 이력(미지원)도 남는다
    prov.release.set()
    th.join(30)
    assert out["st"] == 200
    final = _get(base, "/api/target?id=" + tid)
    assert final["materials"][str(pid)]["material"] == "aluminum"                      # 재료가 AI 응답 저장 때 되돌아가지 않았다
    assert [n["text"] for n in final["notes"]] == ["B 탭 메모"]
    assert [r["state"] for r in final["runs"]] == ["unsupported"]
    assert [m["role"] for m in final["chat"]] == ["user", "assistant"] and final["chat"][0]["text"] == "이 부위는?"


def test_user_message_is_saved_before_ai_answers_and_two_writers_do_not_lose_each_other(srv, block_step):
    base, prov = srv
    t = _imp(base, block_step)
    tid, pid = t["target_id"], t["parts"][0]["id"]
    th = threading.Thread(target=lambda: _post(base, {"action": "chat", "id": tid, "part_id": pid, "text": "먼저 저장되는 질문"}))
    th.start()
    assert prov.entered.wait(30)
    mid = _get(base, "/api/target?id=" + tid)
    assert [m["text"] for m in mid["chat"]] == ["먼저 저장되는 질문"]                     # 응답 전에 질문이 저장돼 있다
    errs = []
    def w(i):
        st, _ = _post(base, {"action": "note", "id": tid, "part_id": pid, "text": f"메모 {i}"})
        if st != 200:
            errs.append(st)
    ws = [threading.Thread(target=w, args=(i,)) for i in range(8)]
    [x.start() for x in ws]; [x.join(30) for x in ws]
    prov.release.set(); th.join(30)
    final = _get(base, "/api/target?id=" + tid)
    assert not errs and sorted(n["text"] for n in final["notes"]) == sorted(f"메모 {i}" for i in range(8))
    assert len(final["chat"]) == 2


def test_stale_overwrite_of_the_same_field_is_refused_at_save_time(srv, block_step):
    base, _ = srv
    t = _imp(base, block_step)
    tid, pid = t["target_id"], t["parts"][0]["id"]
    seen = _get(base, "/api/target?id=" + tid)["revision"]                              # 두 탭이 같은 개정을 본다
    assert _post(base, {"action": "material", "id": tid, "part_id": pid, "material": "steel", "base_revision": seen})[0] == 200
    st, r = _post(base, {"action": "material", "id": tid, "part_id": pid, "material": "copper", "base_revision": seen})
    assert st == 409 and r.get("conflict") and r["current_revision"] > seen             # 같은 부위 재료를 낡은 화면이 덮어쓰지 못한다
    assert _get(base, "/api/target?id=" + tid)["materials"][str(pid)]["material"] == "steel"
    assert _post(base, {"action": "note", "id": tid, "part_id": pid, "text": "낡은 개정으로도 메모는 덧붙는다", "base_revision": seen})[0] == 200


# ---------------------------------------------------------------- 2. CAD 원본·단위
def test_original_is_preserved_and_linked_with_fingerprint_target_part_and_revision(srv, block_step):
    base, _ = srv
    raw = block_step.read_bytes()
    t = _imp(base, block_step)
    o = t["source"]["original"]
    assert o["sha256"] == hashlib.sha256(raw).hexdigest() == t["source"]["sha256"] and o["bytes"] == len(raw)
    assert o["linked"]["target_id"] == t["target_id"] and o["linked"]["revision_at_import"] == t["revision"]
    assert o["linked"]["part_ids"] == [p["id"] for p in t["parts"]] and set(o["linked"]["part_keys"]) == {str(p["id"]) for p in t["parts"]}
    with urllib.request.urlopen(base + "/api/target/original?id=" + t["target_id"]) as r:
        assert r.read() == raw and r.headers["X-Original-Sha256"] == o["sha256"]       # 같은 바이트를 그대로 내준다
    from cont.view.phys3d import cad_original
    f = next(cad_original.store_dir().glob(o["artifact_id"] + ".*"))
    f.write_bytes(raw + b"x")                                                          # 보관본이 바뀌면 내주지 않는다
    assert _get(base, "/api/target/original?id=" + t["target_id"]).get("_status") == 404


def test_step_unit_is_read_and_stl_needs_user_confirmation(srv, block_step, tmp_path):
    base, _ = srv
    t = _imp(base, block_step)
    u = t["source"]["unit"]
    assert u["status"] == "declared" and u["declared"] == "mm" and t["parts"][0]["dims_confirmed"] is True
    # 미터로 선언된 STEP: 같은 숫자가 1000배 큰 mm로 읽힌다(단위 선언을 실제로 반영)
    txt = block_step.read_text(errors="replace").replace("SI_UNIT(.MILLI.,.METRE.)", "SI_UNIT($,.METRE.)")
    m = tmp_path / "meter.step"
    m.write_text(txt)
    tm = _imp(base, m)
    assert tm["source"]["unit"]["declared"] == "m" and abs((tm["bbox"][3] - tm["bbox"][0]) - 50000.0) < 1.0
    # STL: 단위 없음 → 확인 전에는 치수가 비고, 확인하면 그 단위로 환산된다
    stl = tmp_path / "t.stl"
    stl.write_text("solid t\n" + "".join(f"facet normal 0 0 1\nouter loop\nvertex {a}\nvertex {b}\nvertex {c}\nendloop\nendfacet\n" for a, b, c in
                   [("0 0 0", "10 0 0", "0 10 0"), ("10 0 0", "10 10 0", "0 10 0")]) + "endsolid t\n")
    ts = _imp(base, stl)
    assert ts["source"]["unit"]["status"] == "unconfirmed" and ts["bbox"] is None
    assert all(p["bbox"] is None and p["area_mm2"] is None and p["dims_confirmed"] is False and p["raw"]["area"] for p in ts["parts"])
    st, r = _post(base, {"action": "unit", "id": ts["target_id"], "unit": "furlong"})
    assert st == 400
    st, r = _post(base, {"action": "unit", "id": ts["target_id"], "unit": "inch"})
    assert st == 200 and r["source"]["unit"]["status"] == "confirmed" and abs(r["parts"][0]["area_mm2"] - 100.0 * 25.4 ** 2) < 1e-3
    assert _post(base, {"action": "unit", "id": t["target_id"], "unit": "inch"})[0] == 400      # 선언된 단위는 바꾸지 않는다


def test_unconfirmed_unit_is_not_given_to_ai_as_dimensions_and_blocks_calc(srv, tmp_path):
    base, prov = srv
    stl = tmp_path / "t.stl"
    stl.write_text("solid t\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 10 0 0\nvertex 0 10 0\nendloop\nendfacet\nendsolid t\n")
    t = _imp(base, stl)
    tid, pid = t["target_id"], t["parts"][0]["id"]
    prov.release.set()
    st, r = _post(base, {"action": "chat", "id": tid, "part_id": pid, "text": "크기는?"})
    sysmsg = prov.seen[-1][0][1]
    assert st == 200 and "미확정" in sysmsg and "area_mm2" not in sysmsg and "bbox_mm" not in sysmsg


# ---------------------------------------------------------------- 3. 구멍 판 계산기 연결
def test_plate_with_hole_is_recognized_computed_changed_and_compared(srv, plate_step):
    base, prov = srv
    t = _imp(base, plate_step, "구멍 판")
    sv = t["solver"]
    assert sv["supported"] is True and sv["kind"] == "plate_with_holes" and "STL" in sv["range"] and "다른 형상으로 바꿔 계산하지 않습니다" in sv["range"]
    assert sv["plate"]["lx"] == 120.0 and sv["plate"]["ly"] == 60.0 and sv["plate"]["thickness"] == 4.0 and len(sv["plate"]["holes"]) == 1
    assert abs(sv["plate"]["holes"][0]["d"] - 16.0) < 1e-3
    assert sorted(set(sv["refs"].values())) == ["bottom", "edge.x0", "edge.x1", "edge.y0", "edge.y1", "hole.1", "top"]
    tid, pid = t["target_id"], t["parts"][0]["id"]
    assert _post(base, {"action": "calc", "id": tid, "part_id": pid, "params": {"load_n": 5000}})[0] == 400          # 재료 없이는 계산하지 않는다
    assert _post(base, {"action": "calc", "id": tid, "part_id": pid, "params": {"material": "silicon", "load_n": 5000}})[0] == 400
    assert _post(base, {"action": "calc", "id": tid, "part_id": pid, "params": {"material": "steel", "load_n": 5000, "load_face": "top"}})[0] == 400
    st, a = _post(base, {"action": "calc", "id": tid, "part_id": pid, "params": {"material": "steel", "load_n": 5000, "load_face": "edge.x1"}})
    assert st == 200 and a["supported"] and a["run"]["state"] == "done" and a["result_id"].startswith("res-")
    s1 = a["run"]["summary"]
    assert s1["nominal_gross_stress_MPa"] == pytest.approx(5000 / (60 * 4)) and 1.5 < s1["vm_max_over_nominal"] < 5          # 구멍 응력 집중이 보인다
    assert a["run"]["equilibrium"]["residual_rel"] < 1e-6 and a["run"]["saved_at_revision"] > t["revision"]
    f = _get(base, f"/api/target/result?id={tid}&result={a['result_id']}")["field"]
    assert f["nx"] == 96 and any(v is None for row in f["values"] for v in row) and f["hi"] == pytest.approx(s1["vm_max_MPa"])   # 구멍 안은 값이 없다
    # 같은 입력은 다시 풀지 않는다
    st, a2 = _post(base, {"action": "calc", "id": tid, "part_id": pid, "params": {"material": "steel", "load_n": 5000, "load_face": "edge.x1"}})
    assert a2["reused"] and a2["result_id"] == a["result_id"]
    # 조건 변경: 하중 2배 → 같은 판, 새 결과. 선형이라 응력이 2배
    st, b = _post(base, {"action": "calc", "id": tid, "part_id": pid, "params": {"material": "steel", "load_n": 10000, "load_face": "edge.x1"}})
    assert st == 200 and b["result_id"] != a["result_id"] and b["run"]["summary"]["vm_max_MPa"] == pytest.approx(2 * s1["vm_max_MPa"], rel=1e-6)
    # 하중 면을 y끝면으로 바꾸면 판을 돌려 계산한다(같은 판, 형상은 그대로)
    st, c = _post(base, {"action": "calc", "id": tid, "part_id": pid, "params": {"material": "aluminum", "load_n": 5000, "load_face": "edge.y1"}})
    assert st == 200 and c["run"]["inputs"]["plate"]["lx"] == 120.0 and c["run"]["inputs"]["load_face"] == "edge.y1"
    final = _get(base, "/api/target?id=" + tid)
    assert [r["state"] for r in final["runs"]] == ["done", "done", "done"] and final["conditions"]["load_face"] == "edge.y1"
    assert all(r["fingerprint"] and r["inputs"]["source_sha256"] == t["source"]["sha256"] for r in final["runs"])
    assert "실측으로 검증된 값이 아닙니다" in final["runs"][0]["scope_note"]


def test_non_plate_step_is_refused_with_reason_and_never_converted(srv, block_step):
    base, _ = srv
    t = _imp(base, block_step)
    assert t["solver"]["supported"] is False and "계산 미지원" in t["solver"]["reason"] and "판" in t["solver"]["detail"]
    st, r = _post(base, {"action": "calc", "id": t["target_id"], "part_id": t["parts"][0]["id"], "params": {"material": "steel", "load_n": 100}})
    assert st == 409 and r["supported"] is False
    assert _get(base, "/api/target?id=" + t["target_id"])["runs"][-1]["state"] == "unsupported"


def test_undeclared_unit_blocks_plate_calc_until_user_confirms(srv, plate_step, tmp_path):
    base, _ = srv
    txt = plate_step.read_text(errors="replace")
    import re
    txt = re.sub(r"LENGTH_UNIT\(\)\s*NAMED_UNIT\(\*\)\s*SI_UNIT\([^)]*\)", "LENGTH_UNIT() NAMED_UNIT(*) UNKNOWN_UNIT()", txt)
    p = tmp_path / "nounit.step"
    p.write_text(txt)
    t = _imp(base, p)
    if t["source"]["unit"]["status"] != "unconfirmed":
        pytest.skip("이 gmsh에서 단위 선언 제거 파일을 시험할 수 없다")
    st, r = _post(base, {"action": "calc", "id": t["target_id"], "part_id": 1, "params": {"material": "steel", "load_n": 5000}})
    assert st in (400, 409) and (r.get("unit_unconfirmed") or r.get("supported") is False)
    if t["solver"]["supported"]:
        assert r.get("unit_unconfirmed") and "확정되지 않아" in r["error"]


# ---------------------------------------------------------------- 5. ID로 돌아온 결과 확인
def test_verify_same_result_and_refuse_stale_result_after_condition_change(srv, plate_step):
    base, _ = srv
    t = _imp(base, plate_step)
    tid, pid = t["target_id"], t["parts"][0]["id"]
    _, a = _post(base, {"action": "calc", "id": tid, "part_id": pid, "params": {"material": "steel", "load_n": 5000}})
    v = _get(base, f"/api/target/verify?id={tid}&result={a['result_id']}&fp={a['fingerprint']}&rev={a['run']['saved_at_revision']}")
    assert v["found"] and v["same"] and v["current"] and v["recomputed_ok"] and not v["reasons"]
    assert _post(base, {"action": "conditions", "id": tid, "part_id": pid, "params": {"material": "steel", "load_n": 9000}})[0] == 200
    v2 = _get(base, f"/api/target/verify?id={tid}&result={a['result_id']}&fp={a['fingerprint']}")
    assert v2["same"] is True and v2["current"] is False and any("오래된 결과" in r for r in v2["reasons"])       # 결과는 있지만 새 조건에 적용하지 않는다
    v3 = _get(base, f"/api/target/verify?id={tid}&result={a['result_id']}&fp=deadbeef")
    assert v3["same"] is False and v3["fingerprint_matches_handoff"] is False
    assert _get(base, f"/api/target/verify?id={tid}&result=res-nope")["found"] is False


# ---------------------------------------------------------------- 4. 빈 작업에 CAD 붙이기·대화 문맥
def test_attach_cad_to_blank_target_keeps_notes_and_chat_and_refuses_second_attach(srv, plate_step, block_step):
    base, prov = srv
    prov.release.set()
    st, b = _post(base, {"action": "create", "name": "비어 있는 작업"})
    tid = b["target_id"]
    assert st == 200 and b["kind"] == "blank" and b["solver"]["supported"] is False
    # 빈 작업의 메모는 부위가 없어 거절되지만 대화는 된다
    assert _post(base, {"action": "chat", "id": tid, "text": "아직 CAD가 없어요"})[0] == 200
    st, t = _post(base, {"action": "attach", "id": tid, "filename": plate_step.name, "b64": base64.b64encode(plate_step.read_bytes()).decode()})
    assert st == 200 and t["target_id"] == tid and t["kind"] == "cad" and t["solver"]["supported"] is True and t["name"] == "비어 있는 작업"
    assert [m["text"] for m in t["chat"] if m["role"] == "user"] == ["아직 CAD가 없어요"]
    assert t["source"]["original"]["linked"]["target_id"] == tid
    st, e = _post(base, {"action": "attach", "id": tid, "filename": block_step.name, "b64": base64.b64encode(block_step.read_bytes()).decode()})
    assert st == 400 and "이미 CAD" in e["error"]


def test_followup_question_gets_prior_chat_and_selected_conditions(srv, plate_step):
    base, prov = srv
    prov.release.set()
    t = _imp(base, plate_step)
    tid, pid = t["target_id"], t["parts"][0]["id"]
    _, a = _post(base, {"action": "calc", "id": tid, "part_id": pid, "params": {"material": "steel", "load_n": 5000}})
    _post(base, {"action": "chat", "id": tid, "part_id": pid, "text": "첫 질문입니다"})
    _post(base, {"action": "chat", "id": tid, "part_id": pid, "text": "후속 질문입니다"})
    msgs = prov.seen[-1]
    roles = [r for r, _ in msgs]
    assert roles == ["system", "user", "assistant", "user"]                              # 이전 질문과 답이 함께 간다
    assert "첫 질문입니다" in msgs[1][1] and "테스트용 응답" in msgs[2][1] and msgs[3][1] == "후속 질문입니다"
    sysmsg = msgs[0][1]
    assert "저장된 계산 조건" in sysmsg and "5000" in sysmsg and a["result_id"] in sysmsg and "현재 조건과 같은 입력" in sysmsg and "vm_max_MPa" in sysmsg
    assert "bbox_mm" in sysmsg                                                           # 단위가 선언된 STEP의 측정값

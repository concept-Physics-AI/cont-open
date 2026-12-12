"""공유 상태 연결 U1(phys3d 세션 state.link)·U2(ref_reader 읽기 전용 참조 읽기) — docs/shared_state_map.md §4 A1·A5.

계약:
- 기존 세션(link 없음)을 읽는 것은 쓰기·계산·모형 호출이 없고, 세션 ID·파일 해시는 link 도입 전후가 같다(고정 샘플의 값은 도입 전 개정에서 얻은 것).
- link는 사용자가 수정·저장해 새 revision을 만들 때만 기록되고 ID·개정·해시만 담는다. 결과·형상 식별자에 영향이 없다.
- ref_reader는 ID·개정·해시로만 읽고(경로 인자 없음), 경로 탈출·심볼릭 링크를 거절하며, 불일치·오래됨을 상태로 돌려줄 뿐 고치지 않는다.
공급자는 호출 횟수를 세는 테스트용 응답이다. 실제 모델·화면 확인이 아니다."""
from __future__ import annotations

import copy
import hashlib
import http.client
import inspect
import json
import os
import threading
from pathlib import Path
from unittest import mock

import pytest

from cont.dialogue import studio_chat as sc
from cont.dialogue.studio_workspace import Workspace
from cont.fab import board as fb
from cont.view.phys3d import chat, data, fem_store, ref_reader as rr, runlog, session
from cont.view.phys3d.server import make_server
from cont_models.llm.base import LLMResponse

BEAM = {"length": 400, "width": 20, "depth": 30, "load_n": 1000, "load_at": 200, "e_mpa": 210000}
HEAT = {"lx": 200, "ly": 100, "thickness": 4, "nx": 21}
FROZEN = "2026-01-01T00:00:00"
# 고정 샘플의 기대값: link 도입 전 개정(089acc3)의 session.save로 같은 입력·같은 시각·같은 ID를 저장해 얻었다
GOLDEN = {
    "b": {"state": {"kind": "beam", "params": {"beam": BEAM}, "holes": [], "features": [], "messages": [{"cls": "u", "text": "안녕"}]},
          "sha256": "7467c081fbb95ef476ecfd05b88ba337f48107ef9a32cda87a95291cf3e2ea6b", "geom": "0c9f4d8f59b9", "shape": None},
    "h": {"state": {"kind": "heat", "params": {"heat": HEAT}, "holes": [{"d": 10, "x": 100, "y": 50}], "features": []},
          "sha256": None, "geom": "01860a8e75e7", "shape": "97d9a013a05b"},       # 열(구멍 판): 파일 해시에 CAD 엔진 이름·버전이 들어가 환경마다 달라서 해시는 고정하지 않는다(보 샘플이 파일 해시를 고정)
}
LINK = {"v": 1, "project_id": "prj-001",
        "studio_result": {"id": "str-001-" + "a" * 12, "version": 2, "sha256": "b" * 64},
        "world": {"id": "world.beam.001", "version": "c" * 64, "target_id": "target.beam.001"},
        "geom_at_open": "0c9f4d8f59b9",
        "selection": {"region": "hole.0.wall", "geo": {"d": 10.0, "x": 100.0, "y": 50.0}},
        "target": {"kind": "cadmodel", "cad_version": "97d9a013a05b", "geom_hash": "01860a8e75e7"}}


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "p3d"))
    monkeypatch.setenv("CONT_STUDIO_ROOT", str(tmp_path / "studio"))
    monkeypatch.setenv("CONT_PHYS3D_CAD_ENGINE", "gmsh")
    (tmp_path / "studio").mkdir()
    runlog.LOG.clear()
    return tmp_path


def _tree(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def _save_frozen(state, sid, base=None):
    with mock.patch.object(session.time, "strftime", return_value=FROZEN):
        return session.save(copy.deepcopy(state), sid, base)


class Counting:
    """호출 횟수를 세는 테스트용 공급자(실제 모델이 아니다)."""
    name = model = "counting"

    def __init__(self):
        self.calls = 0

    def complete(self, messages, **opts):
        self.calls += 1
        return LLMResponse("{}", "counting", "counting")


def _serve(provider=None):
    srv = make_server(0, provider=provider)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def _http(port, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
    r = c.getresponse()
    out = (r.status, json.loads(r.read() or b"{}"))
    c.close()
    return out


# ---------------------------------------------------------------- (2) 기존 세션 ID·해시가 link 도입 전후 같다
@pytest.mark.parametrize("key", ["b", "h"])
def test_fixed_sample_session_hash_and_ids_unchanged_by_link_feature(key):
    g = GOLDEN[key]
    sid = "golden0000000000" + key
    r = _save_frozen(g["state"], sid)
    assert r["id"] == sid and r["revision"] == 1
    raw = (session.data_dir() / f"{sid}.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == r["session_sha256"]
    if g["sha256"]:
        assert r["session_sha256"] == g["sha256"]                                       # 도입 전 개정의 같은 입력 결과와 같다
    body = json.loads(raw)
    assert {k: v for k, v in body["state"].items() if k != "shape_record"} == g["state"]      # 입력 상태는 한 글자도 바뀌지 않는다
    assert body["schema"] == "cont.phys3d.session/0.1" == session.SCHEMA and "link" not in body["state"]    # link를 만들어 넣지 않는다
    assert chat.saved_version(g["state"]) == g["geom"] and (body["state"].get("shape_record") or {}).get("version") == g["shape"]
    assert rr.SESSION_SCHEMA == session.SCHEMA


# ---------------------------------------------------------------- (1)(5) 기존 세션 열기·전환 = 쓰기 없음·계산 없음·모형 호출 0
def test_opening_existing_session_changes_nothing_computes_nothing_calls_no_model(tmp_path, monkeypatch):
    for k, g in GOLDEN.items():
        _save_frozen(g["state"], "golden0000000000" + k)
    boom = lambda *a, **k: (_ for _ in ()).throw(AssertionError("읽기 중 계산이 호출됐다"))
    prov = Counting()
    srv, port = _serve(prov)
    try:
        before = _tree(tmp_path / "p3d")
        for fn in ("beam_payload", "heat_payload"):
            monkeypatch.setattr(data, fn, boom)
        monkeypatch.setattr(fem_store, "store", boom)
        monkeypatch.setattr(fem_store, "put_result", boom)
        monkeypatch.setattr(session, "record_result", boom)
        for _ in range(3):                                                           # 화면 전환 흉내: 읽기 경로를 오간다
            for k in GOLDEN:
                sid = "golden0000000000" + k
                st = _http(port, "GET", "/api/session?id=" + sid)
                assert st[0] == 200 and "link" not in st[1]["state"] and "link" not in st[1]["state"]["restore_check"]
                session.load(sid)
                assert session.read_state(sid) is not None
                got = rr.read_session(sid)
                assert got["status"] == "ok" and got["link"] is None
        assert _http(port, "GET", "/api/info")[1]["compute_runs"] == 0
        assert _http(port, "GET", "/api/compute_log")[1]["total"] == 0
        assert not [e for e in runlog.LOG] and prov.calls == 0
        assert _tree(tmp_path / "p3d") == before                                     # 파일 바이트·목록 모두 같다(읽기는 쓰지 않는다)
    finally:
        srv.shutdown()


# ---------------------------------------------------------------- (3) link가 있는 새 세션 저장·복원 왕복
def test_link_roundtrip_and_only_new_revision_records_it(tmp_path):
    sid = "golden0000000000b"
    r1 = _save_frozen(GOLDEN["b"]["state"], sid)
    old = (session.data_dir() / f"{sid}.json").read_bytes()
    session.load(sid)
    assert (session.data_dir() / f"{sid}.json").read_bytes() == old                   # 열기만으로는 link도 revision도 생기지 않는다
    st2 = {**copy.deepcopy(GOLDEN["b"]["state"]), "link": copy.deepcopy(LINK)}          # 사용자가 수정·저장
    r2 = _save_frozen(st2, sid, r1["revision"])
    assert r2["revision"] == 2 and r2["session_sha256"] != r1["session_sha256"]
    body = json.loads((session.data_dir() / f"{sid}.json").read_bytes())
    assert body["state"]["link"] == LINK and body["schema"] == session.SCHEMA and body["id"] == sid
    assert "link" not in json.loads(old)["state"]                                      # 이전 revision의 기록은 그대로 link가 없다
    lo = session.load(sid)
    assert lo["state"]["link"] == LINK
    lc = lo["state"]["restore_check"]["link"]
    assert lc["present"] and lc["valid"] and lc["project_id"] == "prj-001" and lc["geom_at_open"] == "0c9f4d8f59b9" and lc["geom_changed"] is False
    got = rr.read_session(sid, revision=2, sha256=r2["session_sha256"])
    assert got["status"] == "ok" and got["link"] == LINK
    # 화면이 link를 싣지 않은 다음 저장(옛 화면): 저장본의 link를 보존한다. 명시적 null은 연결 해제
    st3 = copy.deepcopy(GOLDEN["b"]["state"])
    _save_frozen(st3, sid, 2)
    assert session.read_state(sid)["link"] == LINK
    _save_frozen({**st3, "link": None}, sid, 3)
    assert "link" not in session.read_state(sid)


def test_link_does_not_change_result_or_shape_identifiers():
    params = dict(chat.DEFAULTS["beam"])
    ref = session.record_result("beam", params, data.beam_payload(params))
    base = {"kind": "beam", "params": {"beam": params}, "holes": [], "features": [], "result_refs": {"current": ref}}
    session.save(copy.deepcopy(base), "plainsession00001")
    session.save({**copy.deepcopy(base), "link": copy.deepcopy(LINK)}, "linksession000001")
    a, b = session.load("plainsession00001")["state"], session.load("linksession000001")["state"]
    assert a["result_refs"]["current"] == b["result_refs"]["current"]
    for k in ("run_id", "result_id", "sha256"):
        assert a["result_refs"]["current"][k] == ref[k]
    assert a["restore_check"]["results"] == b["restore_check"]["results"] and a["restore_check"]["validity"] == b["restore_check"]["validity"]
    assert chat.saved_version(a) == chat.saved_version(b) and a.get("shape_record") == b.get("shape_record")
    assert len(_tree_names(session.data_dir().parent / "results")) == 1             # link가 있어도 결과 산출물을 더 만들지 않는다


def _tree_names(p: Path):
    return [x for x in p.glob("*.json")]


def test_link_check_marks_changed_geometry_without_rebuilding():
    st = {**copy.deepcopy(GOLDEN["b"]["state"]), "link": {"v": 1, "geom_at_open": "0c9f4d8f59b9"}}
    _save_frozen(st, "geomchange0000001")
    p = session.data_dir() / "geomchange0000001.json"
    body = json.loads(p.read_text(encoding="utf-8"))
    body["state"]["params"]["beam"]["load_n"] = 1500                                  # 저장 뒤 입력이 바뀐 파일(외부 편집)
    p.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    lc = session.load("geomchange0000001")["state"]["restore_check"]["link"]
    assert lc["geom_changed"] is True and lc["geom_at_open"] != lc["geom_now"]


@pytest.mark.parametrize("bad", [
    "text", [], {"v": 2}, {"v": True}, {"v": 1, "x": 1}, {"v": 1, "project_id": "../x"}, {"v": 1, "project_id": "prj-1"},
    {"v": 1, "studio_result": {"id": "str-001-" + "a" * 12, "version": 0, "sha256": "b" * 64}},
    {"v": 1, "studio_result": {"id": "str-001-" + "a" * 12, "version": True, "sha256": "b" * 64}},
    {"v": 1, "studio_result": {"id": "../etc/passwd", "version": 1, "sha256": "b" * 64}},
    {"v": 1, "studio_result": {"id": "str-001-" + "a" * 12, "version": 1, "sha256": "short"}},
    {"v": 1, "studio_result": {"id": "str-001-" + "a" * 12, "version": 1}},
    {"v": 1, "world": {"id": "World X", "version": "c" * 64}}, {"v": 1, "world": {"id": "world.beam.001", "version": "z" * 64}},
    {"v": 1, "geom_at_open": "xyz"}, {"v": 1, "selection": {"region": "../x"}}, {"v": 1, "selection": {"region": "a", "geo": {"d": "8"}}},
    {"v": 1, "target": {"kind": "path", "cad_version": "a" * 12, "geom_hash": "b" * 12}}, {"v": 1, "target": {"kind": "cadmodel", "cad_version": "a" * 12}},
    {"v": 1, "target": {"kind": "cadmodel", "cad_version": "a" * 12, "geom_hash": "b" * 12, "path": "/tmp/x"}},
])
def test_bad_link_is_rejected_and_nothing_is_written(bad, tmp_path):
    srv, port = _serve()
    try:
        before = _tree(tmp_path / "p3d")
        code, j = _http(port, "POST", "/api/session", {"id": "badlinksession001", "state": {**copy.deepcopy(GOLDEN["b"]["state"]), "link": bad}})
        assert code == 400 and "link" in j["error"]
        assert _tree(tmp_path / "p3d") == before and not (session.data_dir() / "badlinksession001.json").exists()
    finally:
        srv.shutdown()


def test_conflict_and_revision_rules_unchanged_with_link():
    sid = "conflictsession01"
    r1 = _save_frozen({**copy.deepcopy(GOLDEN["b"]["state"]), "link": copy.deepcopy(LINK)}, sid)
    _save_frozen(GOLDEN["b"]["state"], sid, r1["revision"])
    with pytest.raises(session.SessionConflict):
        _save_frozen({**copy.deepcopy(GOLDEN["b"]["state"]), "link": copy.deepcopy(LINK)}, sid, r1["revision"])


# ---------------------------------------------------------------- (6) 구멍 판 CadModel 참조 왕복(읽기 참조, 새 구조 계약 없음)
def test_hole_plate_cadmodel_reference_roundtrip_reuses_existing_cadmodel():
    from cont.view.phys3d import cad
    st = copy.deepcopy(GOLDEN["h"]["state"])
    m = cad.build("plate", {"lx": 200.0, "ly": 100.0, "thickness": 4.0}, st["holes"], [])
    tgt = {"kind": "cadmodel", "cad_version": m.version, "geom_hash": chat.saved_version(st)}
    sel = {"region": "hole.0.wall", "geo": {"d": 10.0, "x": 100.0, "y": 50.0}}
    r = _save_frozen({**st, "link": {"v": 1, "target": tgt, "selection": sel}}, "holeplate00000001")
    got = rr.read_session("holeplate00000001", revision=r["revision"])
    assert got["status"] == "ok" and got["link"]["target"] == tgt and got["link"]["selection"] == sel
    assert tgt["cad_version"] == got["saved_geom_version"] == GOLDEN["h"]["shape"]         # 저장 형상 버전(CadModel.version)과 같다 = 같은 CadModel을 가리킨다
    lk = rr.read_link(got["link"])
    assert lk["target"]["status"] == "ok" and lk["target"]["read_only"] is True and lk["target"]["cad_version"] == m.version
    lc = session.load("holeplate00000001")["state"]["restore_check"]["link"]
    assert lc["valid"] is True and lc["target_geom_changed"] is False
    # 구멍을 지우면(번호 이동) 형상 참조가 달라진 것으로 표시되고 자동으로 다른 구멍에 이어 붙지 않는다
    p = session.data_dir() / "holeplate00000001.json"
    body = json.loads(p.read_text(encoding="utf-8"))
    body["state"]["holes"] = []
    p.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    after = session.load("holeplate00000001")["state"]
    assert after["link"]["selection"] == sel and after["restore_check"]["link"]["geom_now"] != tgt["geom_hash"] and after["restore_check"]["link"]["target_geom_changed"] is True


# ---------------------------------------------------------------- (4) ref_reader: 경로 탈출·불일치·누락
def _studio(tmp_path):
    root = tmp_path / "studio"
    s = sc.StudioSession(_Canned(J("create"), J("modify")), root=root, generator=_NoGen())
    v1 = s.turn("보 하나").data["structure"]
    v2 = s.turn("깊이를 40으로").data["structure"]
    return root, s, v1, v2


def J(op):
    body = {"op": op, "kind": "beam", "params": {}} if op == "create" else {"op": op, "kind": "beam", "target": "latest", "changes": {"depth": 40}}
    return json.dumps({"structure": body}, ensure_ascii=False)


class _Canned:
    name = model = "canned"

    def __init__(self, *r):
        self.r = list(r)

    def complete(self, messages, **opts):
        return LLMResponse(self.r.pop(0), "canned", "canned")


class _NoGen:
    name, real = "forbidden", True

    def generate(self, *a, **k):
        raise AssertionError("구조 요청에서 이미지 생성기가 호출됐다")


def test_studio_structure_read_ok_stale_mismatch_missing(tmp_path):
    root, s, v1, v2 = _studio(tmp_path)
    before = _tree(root)
    ok = rr.read_studio_structure("prj-001", v2["id"], revision=2, sha256=v2["sha256"])
    assert ok["status"] == "ok" and ok["version"] == 2 and ok["latest"]["id"] == v2["id"] and ok["world"]["id"].startswith("world.beam") and ok["target_id"] == v2["target_id"]
    old = rr.read_studio_structure("prj-001", v1["id"], revision=1, sha256=v1["sha256"])
    assert old["status"] == "stale" and old["latest"]["version"] == 2 and old["version"] == 1                    # 오래됨이지만 지정한 기록을 그대로 읽는다
    assert rr.read_studio_structure("prj-001", v2["id"], revision=1)["status"] == "hash_mismatch"             # 개정이 이 기록과 다르다
    assert rr.read_studio_structure("prj-001", v2["id"], sha256="0" * 64)["status"] == "hash_mismatch"
    assert rr.read_studio_structure("prj-001", "str-099-" + "0" * 12)["status"] == "missing"
    assert rr.read_studio_structure("prj-002", v2["id"])["status"] == "missing"                                  # 다른 프로젝트로 대신 열지 않는다
    for bad in (dict(project_id="../..", result_id=v2["id"]), dict(project_id="prj-001", result_id="../../x"), dict(project_id="prj-001", result_id="/etc/passwd"),
                dict(project_id="prj-001", result_id="str-001-../x"), dict(project_id="prj-001", result_id=v2["id"], revision=True), dict(project_id="prj-001", result_id=v2["id"], sha256="x")):
        assert rr.read_studio_structure(**bad)["status"] == "bad_ref"
    # 바뀐 파일은 다른 결과로 대신하지 않는다(자동 수정 없음)
    f = root / "structures" / (v2["id"] + ".json")
    raw = f.read_bytes()
    f.write_bytes(raw.replace(b"40", b"41", 1))
    changed = rr.read_studio_structure("prj-001", v2["id"])
    assert changed["status"] == "hash_mismatch" and f.read_bytes() != raw
    f.write_bytes(raw)
    f.write_bytes(b"{broken")
    assert rr.read_studio_structure("prj-001", v2["id"])["status"] == "hash_mismatch"
    f.write_bytes(raw)
    assert _tree(root) == before                                                                                  # 이 모듈은 아무것도 쓰지 않았다


def test_studio_read_without_chat_record_cannot_confirm_revision(tmp_path):
    root, s, v1, v2 = _studio(tmp_path)
    (root / "studio_chat.json").unlink()
    assert rr.read_studio_structure("prj-001", v2["id"])["status"] == "ok"
    assert rr.read_studio_structure("prj-001", v2["id"], revision=2)["status"] == "unverified"
    assert rr.read_studio_structure("prj-001", v2["id"], sha256=v2["sha256"])["status"] == "ok"


def test_studio_second_project_dir_and_unconfigured_root(tmp_path, monkeypatch):
    root, s, v1, v2 = _studio(tmp_path)
    ws = Workspace.from_session(s)
    info = ws.create("두 번째")
    s2 = ws.get(info["id"])
    s2.provider.r = [J("create")]
    r = s2.turn("두 번째 보").data["structure"]
    assert rr.read_studio_structure(info["id"], r["id"])["status"] == "ok"
    assert rr.read_studio_structure("prj-001", r["id"])["status"] == "missing"                                   # 프로젝트가 다르면 같은 ID라도 읽히지 않는다
    monkeypatch.delenv("CONT_STUDIO_ROOT")
    assert rr.read_studio_structure("prj-001", v2["id"])["status"] == "missing"


def test_path_escape_and_symlinks_are_rejected(tmp_path):
    root, s, v1, v2 = _studio(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / (v2["id"] + ".json")).write_bytes((root / "structures" / (v2["id"] + ".json")).read_bytes())
    # 1) structures 폴더 자체가 밖을 가리키는 링크
    (root / "structures").rename(root / "structures_real")
    os.symlink(outside, root / "structures")
    got = rr.read_studio_structure("prj-001", v2["id"])
    assert got["status"] == "rejected"
    os.unlink(root / "structures")
    (root / "structures_real").rename(root / "structures")
    # 2) 파일 하나가 밖을 가리키는 링크
    f = root / "structures" / (v1["id"] + ".json")
    f.rename(root / "v1.bak")
    os.symlink(outside / (v2["id"] + ".json"), f)
    assert rr.read_studio_structure("prj-001", v1["id"])["status"] == "rejected"
    # 3) phys3d 세션 파일이 밖을 가리키는 링크
    sid = "golden0000000000b"
    _save_frozen(GOLDEN["b"]["state"], sid)
    real = session.data_dir() / f"{sid}.json"
    (outside / "s.json").write_bytes(real.read_bytes())
    real.unlink()
    os.symlink(outside / "s.json", real)
    assert rr.read_session(sid)["status"] == "rejected"
    # 4) ID에 경로 성분이 들어간 경우는 형식 단계에서 거절
    for sid_bad in ("../p3d/golden0000000000b", "/etc/passwd", "a/../../x", "golden0000000000b.json", "..", ""):
        assert rr.read_session(sid_bad)["status"] == "bad_ref"
    assert rr.read_board_item("prj-001", "../fab_board")["status"] == "bad_ref"
    assert rr.read_board_item("../prj-001", "fb-0123456789")["status"] == "bad_ref"


def test_reader_functions_take_no_path_arguments():
    for fn in (rr.read_studio_structure, rr.read_session, rr.read_board_item, rr.read_link):
        names = set(inspect.signature(fn).parameters)
        assert not ({"path", "file", "filename", "root", "dir", "directory", "folder"} & names), (fn.__name__, names)


def test_session_statuses(tmp_path):
    sid = "golden0000000000b"
    r1 = _save_frozen(GOLDEN["b"]["state"], sid)
    assert rr.read_session(sid, revision=1, sha256=r1["session_sha256"])["status"] == "ok"
    r2 = _save_frozen({**GOLDEN["b"]["state"], "link": LINK}, sid, 1)
    old = rr.read_session(sid, revision=1, sha256=r1["session_sha256"])
    assert old["status"] == "stale" and old["revision"] == 2 and old["session_sha256"] == r2["session_sha256"]     # 그 뒤 저장됨: 오래됨 표시, 기록은 그대로
    assert rr.read_session(sid, revision=9)["status"] == "hash_mismatch"
    assert rr.read_session(sid, sha256="0" * 64)["status"] == "hash_mismatch"
    assert rr.read_session("nosuchsession0001")["status"] == "missing"
    p = session.data_dir() / "oldschema000000001.json"
    p.write_text(json.dumps({"schema": "cont.phys3d.session/9", "state": {}}), encoding="utf-8")
    assert rr.read_session("oldschema000000001")["status"] == "unsupported_schema"
    q = session.data_dir() / "broken0000000001.json"
    q.write_text("{nope", encoding="utf-8")
    assert rr.read_session("broken0000000001")["status"] == "unreadable"
    assert rr.read_session(sid)["status"] == "ok"


def test_board_item_read_matches_board_owner_and_does_not_write(tmp_path):
    root = tmp_path / "studio"
    b = fb.Board(root, "prj-001")
    body = b.add("result", "str-001-" + "a" * 12, 1, "보", 0)
    iid = body["items"][0]["item_id"]
    raw = (root / fb.FILE).read_bytes()
    doc = json.loads(raw)
    assert rr._board_digest(doc["body"]) == doc["sha256"] == fb._digest(doc["body"])                              # 소유자의 해시식과 같다
    before = _tree(root)
    ok = rr.read_board_item("prj-001", iid, revision=1, sha256=doc["sha256"])
    assert ok["status"] == "ok" and ok["item"]["ref_id"] == "str-001-" + "a" * 12 and ok["board_revision"] == 1
    b.add("result", "str-002-" + "b" * 12, None, "둘", 1)
    assert rr.read_board_item("prj-001", iid, revision=1)["status"] == "stale"
    assert rr.read_board_item("prj-001", iid, sha256="0" * 64)["status"] == "hash_mismatch"
    assert rr.read_board_item("prj-001", "fb-ffffffffff")["status"] == "missing"
    assert rr.read_board_item("prj-002", iid)["status"] == "missing"
    f = root / fb.FILE
    d2 = json.loads(f.read_text(encoding="utf-8"))
    d2["body"]["items"][0]["title"] = "바꿈"
    f.write_text(json.dumps(d2, ensure_ascii=False), encoding="utf-8")
    assert rr.read_board_item("prj-001", iid)["status"] == "hash_mismatch"                                        # 손상·외부 수정은 불일치(고치지 않는다)
    assert before != _tree(root)                                                                                    # (위 add·수정이 만든 차이일 뿐, 읽기가 만든 것이 아니다)


def test_reads_leave_all_roots_unchanged_and_never_compute(tmp_path, monkeypatch):
    """(5) 전환 불변: 세 가지 읽기를 반복해도 두 저장 루트의 파일 해시가 같고 계산·모형·결과 기록 호출이 없다."""
    root, s, v1, v2 = _studio(tmp_path)
    b = fb.Board(root, "prj-001")
    iid = b.add("result", v2["id"], 2, "보", 0)["items"][0]["item_id"]
    _save_frozen({**GOLDEN["b"]["state"], "link": LINK}, "golden0000000000b")
    boom = lambda *a, **k: (_ for _ in ()).throw(AssertionError("읽기 중 계산·기록이 호출됐다"))
    for mod, names in ((data, ("beam_payload", "heat_payload")), (fem_store, ("store", "put_result", "recompute")), (session, ("record_result", "save"))):
        for n in names:
            monkeypatch.setattr(mod, n, boom)
    monkeypatch.setattr(sc.StudioSession, "turn", boom)
    snap = (_tree(root), _tree(tmp_path / "p3d"))
    for _ in range(3):
        assert rr.read_studio_structure("prj-001", v2["id"], revision=2)["status"] == "ok"
        assert rr.read_board_item("prj-001", iid)["status"] == "ok"
        got = rr.read_session("golden0000000000b")
        assert got["status"] == "ok" and rr.read_link(got["link"])["target"]["status"] == "ok"
    assert (_tree(root), _tree(tmp_path / "p3d")) == snap and not runlog.LOG


def test_read_link_reports_studio_result_state_without_fixing(tmp_path):
    root, s, v1, v2 = _studio(tmp_path)
    lk = {"v": 1, "project_id": "prj-001", "studio_result": {"id": v1["id"], "version": 1, "sha256": v1["sha256"]}}
    got = rr.read_link(lk)
    assert got["studio_result"]["status"] == "stale" and got["studio_result"]["latest"]["id"] == v2["id"]       # 최신으로 바꾸지 않는다
    assert rr.read_link({"v": 1, "studio_result": lk["studio_result"]})["studio_result"]["status"] == "bad_ref"

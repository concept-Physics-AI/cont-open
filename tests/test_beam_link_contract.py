"""보 연결 계약(feat/beam-link-contract): 시드→Physics 입력 변환(U5), Studio의 Physics 읽기(U6), 고정 참조 기록(U4), 왕복 불변식.

모든 데이터는 테스트용 합성이다(실제 사용자 프로젝트 아님). 공급자는 호출 횟수를 세는 테스트용 응답이다. 화면·실제 모델·브라우저 확인이 아니다."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import threading
from pathlib import Path
from unittest import mock

import pytest

from cont.dialogue import studio_chat as sc
from cont.fab.board import Board
from cont.view.phys3d import beam_link as bl, data, fem_store, pinned_ref as pr, ref_reader as rr, runlog, session, studio_read
from cont.view.phys3d.server import make_server
from cont_models.llm.base import LLMResponse


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "p3d"))
    monkeypatch.setenv("CONT_STUDIO_ROOT", str(tmp_path / "studio"))
    monkeypatch.setenv("CONT_PHYS3D_CAD_ENGINE", "gmsh")
    (tmp_path / "studio").mkdir()
    runlog.LOG.clear()
    return tmp_path


class Counting:
    name = model = "counting"

    def __init__(self, *replies):
        self.calls, self.r = 0, list(replies)

    def complete(self, messages, **opts):
        self.calls += 1
        return LLMResponse(self.r.pop(0) if self.r else "{}", "counting", "counting")


class NoGen:
    name, real = "forbidden", True

    def generate(self, *a, **k):
        raise AssertionError("구조 요청에서 이미지 생성기가 호출됐다")


def _create(**p):
    return json.dumps({"structure": {"op": "create", "kind": "beam", "params": p}}, ensure_ascii=False)


def studio(tmp_path, *replies):
    prov = Counting(*replies)
    return sc.StudioSession(prov, root=tmp_path / "studio", generator=NoGen()), prov


def tree(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def stated(tmp_path):
    """길이·하중만 사용자가 말한 보(폭·깊이·하중 위치는 설명용 기본값, 재질·지지 확정 없음)."""
    s, prov = studio(tmp_path, _create(length=500, load_n=1500))
    rec = s.turn("길이 500 보에 1500N").data["structure"]
    return s, rec, prov


# ---------------------------------------------------------------- (1) 시드 → Physics 입력
def test_stated_values_become_confirmed_only_when_studio_record_says_so(stated):
    s, rec, _ = stated
    seed = s.physics_seed(rec["id"], "http://127.0.0.1:8770")
    c = bl.convert_seed(seed, project_id="prj-001")
    assert c["status"] == bl.NEEDS and c["code"] is None and c["read_only"] is True
    i = c["inputs"]
    assert (i["length"]["status"], i["load_n"]["status"]) == (bl.FROM_STUDIO, bl.FROM_STUDIO)
    assert i["length"]["value"] == 500.0 and i["load_n"]["value"] == 1500.0 and i["length"]["unit"] == "mm" and i["load_n"]["unit"] == "N"
    for k in ("width", "depth", "load_at"):
        assert i[k]["status"] == bl.UNCONFIRMED and "설명용 기본값" in i[k]["reason"]          # 사용자가 말하지 않은 치수는 확정이 아니다
    assert i["unit"]["status"] == bl.FROM_STUDIO                                              # 기록에 mm이 명시돼 있다
    assert i["support"]["status"] == bl.UNCONFIRMED and "지지" in i["support"]["reason"]       # 지지는 같은 모양이어도 확정이 아니다
    assert i["e_mpa"]["status"] == bl.MISSING and i["e_mpa"]["value"] is None                  # 재질 없음 → 기본값을 채우지 않는다
    assert c["confirmed_params"] == {"length": 500.0, "load_n": 1500.0}
    assert sorted(c["pending"]) == ["depth", "e_mpa", "load_at", "support", "width"]


def test_session_state_never_invents_defaults_and_marks_pending(stated):
    s, rec, _ = stated
    c = bl.convert_seed(s.physics_seed(rec["id"]), project_id="prj-001")
    st = c["session_state"]
    assert st["kind"] == "beam" and "e_mpa" not in st["params"]["beam"]
    assert st["params"]["beam"] == {"length": 500.0, "width": 20.0, "depth": 30.0, "load_at": 250.0, "load_n": 1500.0}
    assert st["sources"]["length"].startswith("Studio 결과에서(") and st["sources"]["width"] == "Studio 값(확인 필요)"
    assert st["link"] == c["link"] and "params" not in st["link"]                              # link에는 값 복사가 없다
    assert sorted(st["link_pending"]) == ["depth", "e_mpa", "load_at", "support", "width"]
    ok, why = bl.compute_allowed(st)
    assert ok is False and "확인 필요: e_mpa" in why
    with pytest.raises(bl.BeamLinkError):
        bl.compute_confirmed(st)                                                               # 계산을 시작하지 못한다
    assert bl.compute_allowed({"kind": "beam", "params": {"beam": {}}}) == (True, [])          # 연결과 무관한 세션은 영향 없음


def test_illustrative_beam_confirms_no_dimension(tmp_path):
    s, _ = studio(tmp_path, _create())
    rec = s.turn("보 하나").data["structure"]
    c = bl.convert_seed(s.physics_seed(rec["id"]), project_id="prj-001")
    assert c["status"] == bl.NEEDS and c["confirmed_params"] == {}
    assert c["inputs"]["load_n"]["status"] == bl.MISSING and c["inputs"]["load_n"]["value"] is None
    assert "load_n" not in c["session_state"]["params"]["beam"]


def test_without_studio_read_nothing_is_confirmed(stated):
    s, rec, _ = stated
    c = bl.convert_seed(s.physics_seed(rec["id"]), project_id="prj-001", read=None)
    assert c["status"] == bl.NEEDS and c["confirmed_params"] == {} and c["studio"]["status"] == "not_read"
    assert all(v["status"] != bl.FROM_STUDIO for v in c["inputs"].values())


# ---- 반례
def _seed(stated):
    s, rec, _ = stated
    return s, rec, s.physics_seed(rec["id"])


def test_reject_hash_mismatch_vanished_and_other_project(stated, tmp_path):
    s, rec, seed = _seed(stated)
    bad = copy.deepcopy(seed)
    bad["link"]["studio_result"]["sha256"] = "0" * 64
    r = bl.convert_seed(bad, project_id="prj-001")
    assert r["status"] == bl.REJECTED and r["code"] == "hash_mismatch" and r["session_state"] is None and r["inputs"] == {}
    f = tmp_path / "studio" / "structures" / (rec["id"] + ".json")
    f.write_text(f.read_text(encoding="utf-8").replace("500", "501", 1), encoding="utf-8")        # 파일이 바뀜
    assert bl.convert_seed(seed, project_id="prj-001")["code"] == "hash_mismatch"
    f.unlink()                                                                                   # 결과가 사라짐
    r = bl.convert_seed(seed, project_id="prj-001")
    assert r["status"] == bl.REJECTED and r["code"] == "result_gone"
    other = bl.convert_seed(seed, project_id="prj-002")
    assert other["status"] == bl.REJECTED and other["code"] == "other_project"
    moved = copy.deepcopy(seed)
    moved["link"]["project_id"] = "prj-002"
    assert bl.convert_seed(moved)["code"] == "result_gone"                                       # 다른 프로젝트로 대신 읽지 않는다


def test_reject_tampered_seed_values_unknown_keys_and_bad_numbers(stated):
    s, rec, seed = _seed(stated)
    t = copy.deepcopy(seed)
    t["params"]["length"] = 600.0
    assert bl.convert_seed(t, project_id="prj-001")["code"] == "seed_mismatch"                    # 시드 값이 저장된 기록과 다르다
    t = copy.deepcopy(seed)
    t["params"]["material"] = "steel"
    assert bl.convert_seed(t, project_id="prj-001")["code"] == "unknown_param"                    # 시드가 재질을 몰래 실어도 받지 않는다
    for bad in (True, float("nan"), float("inf"), -5.0, "500", 1e9):
        t = copy.deepcopy(seed)
        t["params"]["length"] = bad
        r = bl.convert_seed(t, project_id="prj-001", read=None)
        assert r["status"] == bl.REJECTED and r["code"] == "out_of_range", bad
    t = copy.deepcopy(seed)
    t["params"]["load_at"] = 9999.0
    assert bl.convert_seed(t, project_id="prj-001", read=None)["code"] == "out_of_range"           # 하중이 보 밖
    for junk in (None, {}, {"schema": "x"}, {**seed, "kind": "plate"}, {**seed, "supported": False}, {**seed, "holes": [{"d": 5}]}, {**seed, "link": {"v": 2}}):
        assert bl.convert_seed(junk)["status"] == bl.REJECTED


def test_reject_what_physics_cannot_receive_without_adjusting_values(stated):
    s, rec, seed = _seed(stated)

    def stub(**spec_over):
        base = {"kind": "beam", "length": 500.0, "width": 20.0, "depth": 30.0, "unit": "mm", "dimension_status": "user_input",
                "supports": [{"id": "support.left", "at": 0.0, "kind": "pin"}, {"id": "support.right", "at": 500.0, "kind": "roller"}],
                "loads": [{"id": "load.center", "at": 250.0, "magnitude": 1500.0}]}
        base.update(spec_over)
        return lambda pid, rid, **kw: {"status": "ok", "spec": base, "target_id": seed["link"]["world"]["target_id"], "world_version": None, "latest": None}
    sd = copy.deepcopy(seed)
    sd["params"] = {"length": 500.0, "width": 20.0, "depth": 30.0, "load_at": 250.0, "load_n": 1500.0}
    ok = bl.convert_seed(sd, read=stub())
    assert ok["inputs"]["length"]["status"] == bl.FROM_STUDIO and ok["inputs"]["support"]["status"] == bl.UNCONFIRMED       # user_input이어도 지지·재질은 확정이 아니다
    assert bl.convert_seed(sd, read=stub(unit="cm"))["code"] == "unit_not_supported"
    fixed = [{"id": "support.left", "at": 0.0, "kind": "fixed"}]
    assert bl.convert_seed(sd, read=stub(supports=fixed))["code"] == "support_not_supported"
    swapped = [{"id": "support.left", "at": 0.0, "kind": "roller"}, {"id": "support.right", "at": 500.0, "kind": "pin"}]
    assert bl.convert_seed(sd, read=stub(supports=swapped))["code"] == "support_not_supported"
    moved = [{"id": "support.left", "at": 50.0, "kind": "pin"}, {"id": "support.right", "at": 500.0, "kind": "roller"}]
    assert bl.convert_seed(sd, read=stub(supports=moved))["code"] == "support_not_supported"
    two = [{"id": "load.a", "at": 100.0, "magnitude": 1.0}, {"id": "load.b", "at": 200.0, "magnitude": 1.0}]
    assert bl.convert_seed(sd, read=stub(loads=two))["code"] == "unsupported_load"
    assert bl.convert_seed(sd, read=stub(loads=[]))["code"] == "unsupported_load"
    nos = bl.convert_seed(sd, read=stub(supports=[]))
    assert nos["inputs"]["support"]["status"] == bl.MISSING and nos["status"] == bl.NEEDS
    nounit = bl.convert_seed(sd, read=stub(unit=None))
    assert nounit["inputs"]["unit"]["status"] == bl.UNCONFIRMED and nounit["confirmed_params"] == {}     # 단위가 없으면 숫자도 확정하지 않는다
    tid = bl.convert_seed(sd, read=lambda *a, **k: {**stub()(*a, **k), "target_id": "target.beam.099"})
    assert tid["code"] == "target_mismatch"


def test_stale_seed_is_kept_as_is_with_notice_and_unverified_is_rejected(tmp_path):
    s, _ = studio(tmp_path, _create(length=500, load_n=1500), json.dumps({"structure": {"op": "modify", "kind": "beam", "target": "latest", "changes": {"depth": 40}}}))
    v1 = s.turn("길이 500 보에 1500N").data["structure"]
    seed1 = s.physics_seed(v1["id"])
    s.turn("깊이를 40으로")
    c = bl.convert_seed(seed1, project_id="prj-001")
    assert c["studio"]["status"] == "stale" and "더 새" in c["notice"] and c["status"] == bl.NEEDS      # 지정한 version 그대로, 자동으로 바꾸지 않는다
    (tmp_path / "studio" / "studio_chat.json").unlink()
    assert bl.convert_seed(seed1, project_id="prj-001")["code"] == "unverified"


def test_conversion_is_read_only_no_compute_no_model_no_save(stated, tmp_path):
    s, rec, prov = stated
    seed = s.physics_seed(rec["id"])
    before, calls = (tree(tmp_path / "studio"), tree(tmp_path / "p3d") if (tmp_path / "p3d").exists() else {}), prov.calls
    boom = mock.Mock(side_effect=AssertionError("변환 중 계산이 호출됐다"))
    with mock.patch.object(data, "beam_payload", boom), mock.patch.object(session, "save", boom), mock.patch.object(session, "record_result", boom), mock.patch.object(fem_store, "put_result", boom):
        for _ in range(3):
            c = bl.convert_seed(seed, project_id="prj-001")
            assert c["status"] == bl.NEEDS
            assert bl.compute_allowed(c["session_state"])[0] is False
    assert boom.call_count == 0 and prov.calls == calls
    assert (tree(tmp_path / "studio"), tree(tmp_path / "p3d") if (tmp_path / "p3d").exists() else {}) == before


def test_condition_change_is_explicit_validated_and_atomic(stated):
    s, rec, _ = stated
    st = bl.convert_seed(s.physics_seed(rec["id"]), project_id="prj-001")["session_state"]
    snap = copy.deepcopy(st)
    for bad in ({"set": {"material": 1}}, {"set": {"e_mpa": True}}, {"set": {"e_mpa": float("nan")}}, {"set": {"e_mpa": 0}}, {"set": {"load_at": 99999}},
                {"confirm": ["e_mpa"]}, {"confirm": ["nope"]}, {"unit": "cm"}, {"set": {"e_mpa": 210000}, "confirm": ["nope"]}):
        with pytest.raises(bl.BeamLinkError):
            bl.apply_condition_change(st, bad)
    assert st == snap                                                                           # 입력 상태는 바뀌지 않는다
    done = bl.apply_condition_change(st, {"set": {"e_mpa": 210000}, "confirm": ["support", "width", "depth", "load_at"]})
    assert done["link_pending"] == [] and done["params"]["beam"]["e_mpa"] == 210000.0 and done["sources"]["e_mpa"] == "사용자 확정(Physics 요청)"
    assert bl.compute_allowed(done) == (True, []) and st == snap


# ---------------------------------------------------------------- 공통: 확정 → 계산 → 저장 (사용자가 시작한 동작)
CHANGE = {"set": {"e_mpa": 210000}, "confirm": ["support", "width", "depth", "load_at"]}


def physics_saved(stated, sid="beamlink00000001"):
    s, rec, _ = stated
    st = bl.convert_seed(s.physics_seed(rec["id"]), project_id="prj-001")["session_state"]
    st = bl.apply_condition_change(st, CHANGE)
    payload, ptr = bl.compute_confirmed(st)
    st["result_refs"] = {"current": ptr}
    return st, payload, ptr, session.save(st, sid)


# ---------------------------------------------------------------- (2) U6: Studio가 Physics 세션을 읽는다
def test_studio_reads_changes_and_results_by_id_revision_hash(stated):
    st, payload, ptr, saved = physics_saved(stated)
    out = studio_read.read_for_studio("prj-001", saved["id"], revision=saved["revision"], sha256=saved["session_sha256"], result_sha256=ptr["sha256"])
    assert out["status"] == "ok" and out["read_only"] is True and out["revision"] == 1 and out["project_id"] == "prj-001"
    assert out["conditions"]["params"]["beam"]["e_mpa"] == 210000.0 and out["conditions"]["pending"] == []
    assert out["conditions"]["sources"]["e_mpa"] == "사용자 확정(Physics 요청)" and out["link"]["studio_result"]["id"] == stated[1]["id"]
    cur = out["results"]["current"]
    assert cur["status"] == "ok" and cur["result_id"] == ptr["result_id"] and cur["summary"]["max_deflection_mm"] == payload["results"]["deflection"]["max_mm"]
    assert cur["conditions"]["e_mpa"] == 210000 and "payload" not in cur
    assert studio_read.read_for_studio("prj-001", saved["id"], include_payload=True)["results"]["current"]["payload"]["results"]["deflection"]["max_mm"] == cur["summary"]["max_deflection_mm"]


def test_read_statuses_stale_mismatch_missing_and_project_access(stated, tmp_path):
    st, payload, ptr, saved = physics_saved(stated)
    sid = saved["id"]
    st2 = copy.deepcopy(session.read_state(sid))
    st2["messages"] = [{"cls": "u", "text": "다시 저장"}]
    r2 = session.save(st2, sid, saved["revision"])
    old = studio_read.read_for_studio("prj-001", sid, revision=1)
    assert old["status"] == "stale" and old["revision"] == 2 and "그 뒤 저장" in old["reason"]
    assert studio_read.read_for_studio("prj-001", sid, revision=5)["status"] == "hash_mismatch"
    assert studio_read.read_for_studio("prj-001", sid, sha256="0" * 64)["status"] == "hash_mismatch"
    assert studio_read.read_for_studio("prj-001", sid, revision=2, sha256=r2["session_sha256"], result_sha256="0" * 64)["status"] == "hash_mismatch"
    assert studio_read.read_for_studio("prj-001", "nosuchsession0001")["status"] == "missing"
    assert studio_read.read_for_studio("prj-001", "../x")["status"] == "bad_ref" and studio_read.read_for_studio("bad", sid)["status"] == "bad_ref"
    denied = studio_read.read_for_studio("prj-002", sid)                                        # 다른 프로젝트: 내용을 싣지 않고 거절
    assert denied["status"] == "rejected" and "conditions" not in denied and "results" not in denied
    plain = session.save({"kind": "beam", "params": {"beam": {"length": 400}}}, "plain000000000001")
    assert studio_read.read_for_studio("prj-001", plain["id"])["status"] == "rejected"          # link 없는 세션은 어느 프로젝트에도 읽어 주지 않는다
    art = tmp_path / "p3d" / "results" / (ptr["run_id"] + ".json")
    art.write_text(art.read_text(encoding="utf-8").replace("0.", "9.", 1), encoding="utf-8")   # 결과 산출물이 바뀜
    got = studio_read.read_for_studio("prj-001", sid)
    assert got["status"] == "ok" and got["results"]["current"]["status"] == "hash_mismatch" and "summary" not in got["results"]["current"]
    art.unlink()
    assert studio_read.read_for_studio("prj-001", sid)["results"]["current"]["status"] == "missing"


def test_get_endpoint_matches_function_and_changes_nothing(stated, tmp_path):
    import http.client
    st, payload, ptr, saved = physics_saved(stated)
    prov = Counting()
    srv = make_server(0, provider=prov)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]

    def get(path):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        c.request("GET", path)
        r = c.getresponse()
        out = (r.status, json.loads(r.read()))
        c.close()
        return out
    try:
        before = tree(tmp_path / "p3d")
        base = f"/api/link/session?project=prj-001&id={saved['id']}"
        code, body = get(base + f"&revision=1&sha256={saved['session_sha256']}&result_sha256={ptr['sha256']}")
        assert code == 200 and body == json.loads(json.dumps(studio_read.read_for_studio("prj-001", saved["id"], revision=1, sha256=saved["session_sha256"], result_sha256=ptr["sha256"])))
        assert get(f"/api/link/session?project=prj-002&id={saved['id']}")[0] == 403
        assert get(base + "&sha256=" + "0" * 64)[0] == 409 and get("/api/link/session?project=prj-001&id=nosuchsession0001")[0] == 404
        assert get(base + "&revision=x")[0] == 400 and get("/api/link/session")[0] == 400
        assert get(base + "&payload=1")[1]["results"]["current"]["payload"]
        assert tree(tmp_path / "p3d") == before and prov.calls == 0                           # 읽기는 아무것도 쓰지 않고 모형도 부르지 않는다
    finally:
        srv.shutdown()
        srv.server_close()


def test_existing_read_session_shape_unchanged_unless_state_requested(stated):
    st, payload, ptr, saved = physics_saved(stated)
    plain = rr.read_session(saved["id"])
    assert "state_view" not in plain and "spec" not in rr.read_session(saved["id"])
    assert rr.read_session(saved["id"], include_state=True)["state_view"]["link_pending"] == []


# ---------------------------------------------------------------- (3) U4: 고정 참조 기록
def pinned(stated, tmp_path, **kw):
    st, payload, ptr, saved = physics_saved(stated)
    got = pr.pin_result("prj-001", saved["id"], revision=saved["revision"], session_sha256=saved["session_sha256"], **kw)
    return st, payload, ptr, saved, got


def test_pin_record_holds_body_copy_and_fits_existing_board(stated, tmp_path):
    st, payload, ptr, saved, got = pinned(stated, tmp_path, pinned_at="2026-12-04T00:00:00")
    assert got["status"] == "ok" and got["loadable"] and got["pin_id"].startswith("pin-") and got["revision"] == 1 and got["result_id"] == ptr["result_id"]
    f = tmp_path / "studio" / "fab_pins" / (got["pin_id"] + ".json")
    doc = json.loads(f.read_text(encoding="utf-8"))
    rec = doc["body"]
    assert rec["source"]["result_id"] == ptr["result_id"] and rec["source"]["artifact_sha256"] == ptr["sha256"] and rec["source"]["session_revision"] == 1
    assert rec["source"]["payload_sha256"] and rec["body"]["payload"] == payload and rec["restorable_from"] == "embedded_body"
    assert rec["studio"]["studio_result"]["id"] == stated[1]["id"] and rec["validation"] == {"manufacturing_validated": False, "trained_model": False, "human_approval_required": True}
    b = Board(tmp_path / "studio", "prj-001")
    snap = b.add(**{k: v for k, v in got["board"].items()}, expected_revision=0)
    item = snap["items"][0]
    assert set(item) == {"item_id", "kind", "ref_id", "pinned_version", "title", "added_at"} and item["kind"] == "result" and item["ref_id"] == got["pin_id"] and item["pinned_version"] == 1
    via_board = pr.read_board_pin("prj-001", item["item_id"])
    assert via_board["status"] == "ok" and via_board["payload"] == payload and via_board["item"]["item_id"] == item["item_id"]
    assert pr.read_board_pin("prj-001", item["item_id"], revision=snap["revision"])["status"] == "ok"
    b.add("result", "str-001-aaaaaaaaaaaa", 1, "Studio 결과", 1)
    plain = [i for i in b.snapshot()["items"] if i["ref_id"].startswith("str-")][0]
    assert pr.read_board_pin("prj-001", plain["item_id"])["status"] == "not_a_pin"             # Studio 결과 항목은 이 모듈의 대상이 아니다


def test_pin_survives_original_artifact_loss_and_is_idempotent(stated, tmp_path):
    st, payload, ptr, saved, got = pinned(stated, tmp_path)
    again = pr.pin_result("prj-001", saved["id"], revision=1)
    assert again["status"] == "ok" and again["pin_id"] == got["pin_id"] and again["sha256"] == got["sha256"]
    assert len(list((tmp_path / "studio" / "fab_pins").glob("*.json"))) == 1 and not list((tmp_path / "studio" / "fab_pins").glob("*.tmp"))
    (tmp_path / "p3d" / "results" / (ptr["run_id"] + ".json")).unlink()                         # 원본 산출물이 지워져도
    (tmp_path / "p3d" / "sessions" / (saved["id"] + ".json")).unlink()
    r = pr.read_pin("prj-001", got["pin_id"], revision=1, sha256=got["sha256"])
    assert r["status"] == "ok" and r["payload"] == payload and r["source"]["session_id"] == saved["id"]    # 고정 당시 본문 사본으로 읽는다
    assert pr.pin_result("prj-001", saved["id"])["status"] == "missing"                          # 원본이 없으면 새로 고정하지 못한다(지문만으로 만들어 내지 않는다)


def test_pin_unloadable_when_missing_or_tampered(stated, tmp_path):
    st, payload, ptr, saved, got = pinned(stated, tmp_path)
    pid, f = got["pin_id"], tmp_path / "studio" / "fab_pins" / (got["pin_id"] + ".json")
    good = f.read_bytes()
    r = pr.read_pin("prj-001", "pin-" + "0" * 24)
    assert r["status"] == "missing" and r["loadable"] is False and r["label"].startswith("불러올 수 없음") and "payload" not in r
    edited = json.loads(good)
    edited["body"]["body"]["payload"]["results"]["deflection"]["max_mm"] = 0.001            # 본문 값 한 군데만 바꾸고 해시는 그대로
    f.write_text(json.dumps(edited, ensure_ascii=False), encoding="utf-8")
    t = pr.read_pin("prj-001", pid)
    assert t["status"] == "hash_mismatch" and t["loadable"] is False and "payload" not in t and "불러올 수 없음" in t["label"]
    doc = json.loads(good)                                                                       # 바깥 해시·ID까지 맞춰 다시 쓴 변조
    doc["body"]["body"]["payload"]["results"]["deflection"]["max_mm"] = 123.0
    doc["sha256"] = pr._digest(doc["body"])
    forged = "pin-" + doc["sha256"][:24]
    (f.parent / (forged + ".json")).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    fz = pr.read_pin("prj-001", forged)
    assert fz["status"] == "hash_mismatch" and "사본" in fz["reason"] and fz["loadable"] is False  # 고정 당시 산출물 해시와 맞지 않는다
    f.write_bytes(good)
    assert pr.read_pin("prj-001", pid)["status"] == "ok"
    f.write_bytes(b"{broken")
    assert pr.read_pin("prj-001", pid)["status"] == "unreadable"
    f.write_bytes(good.replace(b"cont.fab.pinned_result/1", b"cont.fab.pinned_result/9"))
    assert pr.read_pin("prj-001", pid)["status"] == "unsupported_schema"
    f.write_bytes(good)
    assert pr.read_pin("prj-001", pid, revision=2)["status"] == "hash_mismatch" and pr.read_pin("prj-001", pid, sha256="0" * 64)["status"] == "hash_mismatch"
    assert pr.read_pin("prj-002", pid)["status"] == "missing"                                    # 다른 프로젝트로 대신 읽지 않는다
    for bad in (("bad", pid), ("prj-001", "pin-xyz"), ("prj-001", "../" + pid)):
        assert pr.read_pin(*bad)["status"] == "bad_ref"
    f.unlink()
    assert pr.read_pin("prj-001", pid)["status"] == "missing"


def test_pin_refuses_wrong_project_stale_revision_and_symlinked_dir(stated, tmp_path):
    st, payload, ptr, saved = physics_saved(stated)
    assert pr.pin_result("prj-002", saved["id"])["status"] == "rejected"                          # 다른 프로젝트에 올리지 않는다
    assert pr.pin_result("prj-001", saved["id"], revision=7)["status"] == "hash_mismatch"
    assert pr.pin_result("prj-001", saved["id"], role="nope")["status"] == "bad_ref"
    assert pr.pin_result("prj-001", saved["id"], role="prev")["status"] == "missing"
    assert not (tmp_path / "studio" / "fab_pins").exists()                                        # 거절은 아무것도 만들지 않는다
    real = tmp_path / "elsewhere"
    real.mkdir()
    os.symlink(real, tmp_path / "studio" / "fab_pins")
    assert pr.pin_result("prj-001", saved["id"])["status"] == "rejected" and not list(real.iterdir())


# ---------------------------------------------------------------- (4) 왕복 불변식 (함수 수준, 서버 없음)
class Probe:
    """계산·저장·산출물 쓰기 호출 횟수를 센다(원래 함수는 그대로 실행한다)."""
    NAMES = (("data.beam", data, "beam_payload"), ("data.heat", data, "heat_payload"), ("session.save", session, "save"), ("session.record_result", session, "record_result"), ("fem_store.put_result", fem_store, "put_result"))

    def __enter__(self):
        self.mocks = {n: mock.patch.object(m, a, wraps=getattr(m, a)) for n, m, a in self.NAMES}
        self.m = {n: p.start() for n, p in self.mocks.items()}
        return self

    def __exit__(self, *exc):
        for p in self.mocks.values():
            p.stop()

    def counts(self):
        return {n: m.call_count for n, m in self.m.items()}


def _zero(probe):
    """계산(보·열)·세션 저장·결과 기록·산출물 쓰기가 모두 0회."""
    return sum(probe.counts().values()) == 0


def test_round_trip_same_target_revision_and_result_with_zero_side_effects(stated, tmp_path):
    s, rec, prov = stated
    studio_root, p3d = tmp_path / "studio", tmp_path / "p3d"
    base_calls = prov.calls

    # 1) Studio 대상 열기 + 시드 변환: 계산 0 · 저장 0 · 모형 0 · 파일 변화 0
    snap = (tree(studio_root), tree(p3d) if p3d.exists() else {})
    with Probe() as pb:
        seed = s.physics_seed(rec["id"], "http://127.0.0.1:8770")
        conv = bl.convert_seed(seed, project_id="prj-001")
    assert conv["status"] == bl.NEEDS and _zero(pb) and prov.calls == base_calls
    assert (tree(studio_root), tree(p3d) if p3d.exists() else {}) == snap
    link_of_seed = copy.deepcopy(conv["link"])
    target = (link_of_seed["studio_result"], link_of_seed["world"]["target_id"])

    # 2) 사용자가 Physics에서 명시적으로 조건을 바꾸고 확정 → 계산 1회·저장 1회
    with Probe() as pb:
        state = bl.apply_condition_change(conv["session_state"], CHANGE)
        assert _zero(pb)                                                                             # 조건 변경 자체는 계산하지 않는다
        payload, ptr = bl.compute_confirmed(state)
        state["result_refs"] = {"current": ptr}
        saved1 = session.save(state, "roundtrip0000001")
    c = pb.counts()
    assert (c["data.beam"], c["data.heat"], c["session.record_result"], c["fem_store.put_result"], c["session.save"]) == (1, 0, 1, 1, 1) and prov.calls == base_calls
    assert saved1["revision"] == 1 and saved1["results"]["current"]["result_id"] == ptr["result_id"]
    assert json.loads((p3d / "sessions" / "roundtrip0000001.json").read_text(encoding="utf-8"))["state"]["link"] == link_of_seed       # 같은 대상 참조가 저장됐다

    # 3) FAB에 고정: 세션·계산 쓰기 없음, 쓰는 것은 fab_pins 기록과 보드 항목뿐
    before_p3d = tree(p3d)
    with Probe() as pb:
        pin = pr.pin_result("prj-001", "roundtrip0000001", revision=1, session_sha256=saved1["session_sha256"], pinned_at="2026-12-04T00:00:00")
        board = Board(studio_root, "prj-001").add(**pin["board"], expected_revision=0)
    assert pin["status"] == "ok" and _zero(pb) and tree(p3d) == before_p3d and prov.calls == base_calls
    assert [i["ref_id"] for i in board["items"]] == [pin["pin_id"]] and board["items"][0]["pinned_version"] == 1
    assert sorted(set(tree(studio_root)) - set(snap[0])) == sorted(["fab_board.json", "fab_board.lock", f"fab_pins/{pin['pin_id']}.json"])

    # 4) Studio가 읽기: 같은 대상·개정·결과, 계산 0 · 쓰기 0 · 모형 0
    snap2 = (tree(studio_root), tree(p3d))
    with Probe() as pb:
        got = studio_read.read_for_studio("prj-001", "roundtrip0000001", revision=1, sha256=saved1["session_sha256"], result_sha256=ptr["sha256"])
        via_board = pr.read_board_pin("prj-001", board["items"][0]["item_id"])
        again = rr.read_studio_structure("prj-001", rec["id"], revision=rec["version"], sha256=rec["sha256"])
    assert _zero(pb) and prov.calls == base_calls and (tree(studio_root), tree(p3d)) == snap2
    assert got["status"] == "ok" and got["link"] == link_of_seed and again["status"] == "ok"
    assert got["results"]["current"]["result_id"] == via_board["source"]["result_id"] == ptr["result_id"] and via_board["payload"] == payload
    assert (got["link"]["studio_result"], got["link"]["world"]["target_id"]) == target and again["target_id"] == target[1]

    # 5) 저장(사용자 동작): link 키가 없으면 보존, 새 revision, 결과는 그대로
    edit = copy.deepcopy(session.read_state("roundtrip0000001"))
    edit.pop("link")
    edit["messages"] = [{"cls": "u", "text": "확인했습니다"}]
    with Probe() as pb:
        saved2 = session.save(edit, "roundtrip0000001", 1)
    assert pb.counts()["data.beam"] == 0 and pb.counts()["session.record_result"] == 0 and pb.counts()["session.save"] == 1 and saved2["revision"] == 2
    assert session.read_state("roundtrip0000001")["link"] == link_of_seed                           # 없음 = 보존
    assert saved2["results"]["current"]["result_id"] == ptr["result_id"] and saved2["results"]["current"]["sha256"] == ptr["sha256"]

    # 6) 다시 열기: 같은 대상·같은 결과, 고정 기록은 개정 1 그대로, 계산 0
    with Probe() as pb:
        body = session.load("roundtrip0000001")
        old_view = studio_read.read_for_studio("prj-001", "roundtrip0000001", revision=1)
        pin_again = pr.read_pin("prj-001", pin["pin_id"], revision=1, sha256=pin["sha256"])
        new_view = studio_read.read_for_studio("prj-001", "roundtrip0000001", revision=2, sha256=saved2["session_sha256"])
    assert _zero(pb) and prov.calls == base_calls
    st = body["state"]
    assert st["link"] == link_of_seed and st["restore_check"]["link"]["valid"] is True and body["revision"] == 2
    assert st["restore_check"]["results"]["roles"]["current"]["status"] == "ok"
    assert old_view["status"] == "stale" and new_view["status"] == "ok"                              # 개정 1은 오래됨으로 알리고 내용은 그대로 읽는다
    assert old_view["results"]["current"]["result_id"] == new_view["results"]["current"]["result_id"] == pin_again["source"]["result_id"] == ptr["result_id"]
    assert pin_again["status"] == "ok" and pin_again["revision"] == 1 and pin_again["payload"] == payload


def test_state_link_rule_missing_preserves_null_clears_and_junk_is_rejected(stated):
    st, payload, ptr, saved = physics_saved(stated, "linkrule000000001")
    link = session.read_state("linkrule000000001")["link"]
    keep = copy.deepcopy(session.read_state("linkrule000000001"))
    keep.pop("link")
    r2 = session.save(keep, "linkrule000000001", 1)
    assert session.read_state("linkrule000000001")["link"] == link                                  # 키 없음 = 보존
    cleared = copy.deepcopy(session.read_state("linkrule000000001"))
    cleared["link"] = None
    r3 = session.save(cleared, "linkrule000000001", r2["revision"])
    assert "link" not in session.read_state("linkrule000000001") and r3["revision"] == 3             # null = 해제
    again = copy.deepcopy(session.read_state("linkrule000000001"))
    again.pop("link", None)
    session.save(again, "linkrule000000001", 3)
    assert "link" not in session.read_state("linkrule000000001")                                    # 해제된 뒤 키가 없으면 그대로 없음
    bad = copy.deepcopy(session.read_state("linkrule000000001"))
    bad["link"] = {"v": 1, "project_id": "../x"}
    with pytest.raises(session.SessionError):
        session.save(bad, "linkrule000000001", 4)
    assert studio_read.read_for_studio("prj-001", "linkrule000000001")["status"] == "rejected"      # 해제된 세션은 프로젝트 접근을 잃는다


def test_chat_entry_gates_pending_link_session_and_leaves_plain_sessions_alone(stated, tmp_path):
    """V61-01: 확인이 끝나지 않은 연결 세션은 /api/chat에서 계산·결과 기록·모형 호출을 하지 않고, 연결과 무관한 세션은 그대로 계산한다."""
    import http.client
    s, rec, _ = stated
    st = bl.convert_seed(s.physics_seed(rec["id"]), project_id="prj-001")["session_state"]
    prov = Counting()
    srv = make_server(0, provider=prov)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]

    def post(state, text="하중을 2000N으로", seq=1):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        c.request("POST", "/api/chat", json.dumps({"text": text, "state": state, "req": {"request_id": "rq-gate-1", "session": "gate-s", "client": "c", "seq": seq}}), {"Content-Type": "application/json"})
        r = c.getresponse()
        return r.status, json.loads(r.read())

    try:
        before = tree(tmp_path / "p3d") if (tmp_path / "p3d").exists() else {}
        status, out = post(st)
        assert status == 200 and out["ok"] is False and out["gate"] == "confirm_required"
        assert out["request_id"] == "rq-gate-1" and out["payload"] is None and out["changes"] == []
        assert "확인 필요: e_mpa" in out["pending"] and "확인 필요: support" in out["pending"]
        assert prov.calls == 0                                                                  # 모형 호출 0
        assert (tree(tmp_path / "p3d") if (tmp_path / "p3d").exists() else {}) == before         # 결과 기록·저장 0
        plain = {k: v for k, v in st.items() if k not in ("link", "link_pending")}
        status, out = post(plain, text="처짐은 얼마야?", seq=2)
        assert status == 200 and out.get("gate") is None                                         # 연결과 무관한 세션은 관문의 영향이 없다
    finally:
        srv.shutdown()


def test_fab_board_shows_pin_from_stored_body_and_never_substitutes_latest(stated, tmp_path):
    """FAB 연결: 보드의 pin- 항목은 본문 사본에서 읽고, 원본이 사라지거나 기록이 바뀌어도 최신 결과로 대신하지 않는다. 읽기는 계산·모형·저장을 하지 않는다."""
    import http.client
    from cont.dialogue.serve_studio import make_server as make_studio
    s, rec, prov = stated
    st, payload, ptr, saved = physics_saved(stated)
    srv = make_studio(s, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]

    def call(method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
        r = c.getresponse()
        return r.status, json.loads(r.read())

    try:
        calls0 = prov.calls
        code, v = call("POST", "/api/fab/board", {"op": "pin_session", "session_id": saved["id"], "session_revision": saved["revision"], "session_sha256": saved["session_sha256"], "expected_revision": 0})
        assert code == 200 and len(v["items"]) == 1
        it = v["items"][0]
        assert it["pin"] is True and it["state"] == "ok" and it["newer"] is None and it["stale"] is False
        assert it["pin_result_id"] == ptr["result_id"] and it["current_version"] == saved["revision"] and it["open_url"].startswith("/fab/pin/pin-")        # 열기는 읽기 전용 화면(JSON 원문이 아니다)
        code, got = call("GET", "/api/fab/pin/" + it["ref_id"])
        assert code == 200 and got["loadable"] and got["payload"] == payload and got["validation"]["manufacturing_validated"] is False
        # 읽기 전용 화면: 고정 본문 사본의 값·단위·근거를 보여 주고 계산하지 않는다
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        c.request("GET", it["open_url"])
        r = c.getresponse()
        page = r.read().decode("utf-8")
        mx = payload["results"]["deflection"]["max_mm"]
        assert r.status == 200 and "읽기 전용" in page and "고정 당시 본문 사본" in page and f"{mx:.6g} mm" in page          # 값·단위는 고정 payload에서
        assert it["pin_sha256"] in page and ptr["run_id"] in page and "계산하지 않았" in page
        ps = it["pin_summary"]                                                                 # 목록 첫 화면용 요약: 고정 본문의 값·단위·개정·종류만
        assert ps["value"] == mx and ps["unit"] == "mm" and ps["revision"] == saved["revision"] and ps["kind"] == "Physics 계산 결과", ps
        assert prov.calls == calls0
        assert call("POST", "/api/fab/board", {"op": "pin_session", "session_id": saved["id"], "expected_revision": 1})[0] == 400      # 같은 항목 중복은 담지 않는다
        # 원본 Physics 산출물을 지워도 고정 본문 사본으로 읽힌다
        import shutil
        shutil.rmtree(Path(os.environ["CONT_PHYS3D_DATA"]), ignore_errors=True)
        code, v = call("GET", "/api/fab/board")
        assert v["items"][0]["state"] == "ok" and v["items"][0]["pin_result_id"] == ptr["result_id"]
        # 기록이 바뀌면 불러올 수 없음으로 표시하고 값을 내주지 않는다
        f = tmp_path / "studio" / "fab_pins" / (it["ref_id"] + ".json")
        d = json.loads(f.read_text(encoding="utf-8"))
        d["body"]["headline"] = "몰래 바꿈"
        f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        code, v = call("GET", "/api/fab/board")
        bad = v["items"][0]
        assert bad["state"] == "hash_mismatch" and "불러올 수 없음" in bad["pin_label"] and "pin_result_id" not in bad and "open_url" in bad and bad["open_url"] == ""
        code, got = call("GET", "/api/fab/pin/" + it["ref_id"])
        assert code == 404 and got["loadable"] is False and "payload" not in got
        assert prov.calls == calls0                                                             # 모형 호출 0
        assert call("POST", "/api/fab/board", {"op": "add", "kind": "result", "ref_id": "pin-" + "0" * 24, "expected_revision": 1})[0] == 404   # 없는 pin은 담지 않는다
    finally:
        srv.shutdown()


def test_common_results_list_includes_physics_pins_and_open_reads_only_the_callers_project_folder(stated, tmp_path):
    from cont.dialogue import results_index as ri
    st, payload, ptr, saved, got = pinned(stated, tmp_path, pinned_at="2026-12-05T00:00:00")
    before = tree(tmp_path / "studio")
    j = ri.unified(stated[0], kinds=["physics_pin"])
    assert j["counts"] == {"physics_pin": 1} and j["read_only"] is True
    it = j["results"][0]
    assert it["ref"] == {"project_id": "prj-001", "kind": "physics_pin", "id": got["pin_id"], "revision": 1} and it["status"] == "ok" and it["calculated"] is True
    assert it["source_run_id"] == ptr["run_id"] and it["sha256"] == got["sha256"] and it["open"]["api"] == "/api/fab/pin/" + got["pin_id"]
    assert tree(tmp_path / "studio") == before                                                  # 목록 조회는 아무 것도 바꾸지 않는다
    assert ri.unified(stated[0], kinds=["pin"])["total"] == 0                                           # S8 고정 목록과 섞이지 않는다
    opened = pr.read_pin_in(stated[0].root, "prj-001", got["pin_id"])
    assert opened["status"] == "ok" and opened["payload"] == payload and opened["revision"] == 1
    assert pr.read_pin_in(stated[0].root, "prj-002", got["pin_id"])["status"] == "hash_mismatch"         # 다른 프로젝트 ID로는 열리지 않는다
    assert pr.read_pin_in(tmp_path / "elsewhere", "prj-001", got["pin_id"])["status"] == "missing"   # 호출한 폴더 밖 저장소는 보지 않는다
    f = tmp_path / "studio" / "fab_pins" / (got["pin_id"] + ".json")
    doc = json.loads(f.read_text(encoding="utf-8"))
    doc["body"]["headline"] = "바뀐 값"
    f.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    bad = ri.unified(stated[0], kinds=["physics_pin"])["results"][0]
    assert bad["status"] == "hash_mismatch" and bad["open"] is None and bad["calculated"] is False   # 바뀐 고정 기록은 값을 보여 주지 않는다


def test_old_pin_opens_unchanged_after_a_new_calculation_and_refuses_tampered_or_missing(stated):
    """고정한 뒤 같은 세션에서 다시 계산해도 이전 고정은 당시 값 그대로 열린다. 변조·삭제·타 프로젝트는 값을 내주지 않는다(최신 값으로 대체하지 않음)."""
    from cont.view.phys3d import data as pdata, pinned_ref, session as psess
    s, rec, prov = stated
    st, payload, ptr, saved = physics_saved(stated)
    pin = pinned_ref.pin_result("prj-001", saved["id"])
    assert pin["loadable"], pin
    pid = pin["pin_id"]
    first = pinned_ref.read_pin("prj-001", pid)
    p2 = {**st["params"]["beam"], "e_mpa": 70000.0}
    psess.record_result("beam", dict(p2), pdata.beam_payload(dict(p2)))                              # 같은 세션의 새 계산(다른 조건)
    again = pinned_ref.read_pin("prj-001", pid)
    assert again["loadable"] and again["payload"] == first["payload"] == payload and again["sha256"] == first["sha256"]     # 이전 고정은 당시 값 그대로
    assert pinned_ref.read_pin("prj-002", pid)["loadable"] is False                                   # 다른 프로젝트로는 열리지 않는다
    import glob, json, os
    f = glob.glob(os.path.join(os.environ["CONT_STUDIO_ROOT"], "**", pid + ".json"), recursive=True)[0]
    d = json.loads(open(f, encoding="utf-8").read()); d["body"]["headline"] = "변조"; open(f, "w", encoding="utf-8").write(json.dumps(d, ensure_ascii=False))
    bad = pinned_ref.read_pin("prj-001", pid)
    assert bad["loadable"] is False and "payload" not in bad                                          # 변조는 값을 내주지 않는다
    os.unlink(f)
    assert pinned_ref.read_pin("prj-001", pid)["loadable"] is False


_CALC = json.dumps({"structure": {"op": "calculate", "kind": "beam", "target": "target.beam.001", "conditions": {"load_n": 1500, "material": "steel"}}})


def test_first_make_request_answered_as_calculate_is_asked_once_more_and_only_a_create_answer_is_used(tmp_path):
    """아직 구조가 없는 대화에서 '만들어 줘'에 모델이 계산 요청으로 답한 경우(로컬 모델 실측 8회 중 3회): 한 번만 다시 묻고, 만들기 답일 때만 만든다.
    모델이 지어낸 재질(steel)은 쓰이지 않는다. 만들어 달라는 말이 없으면 다시 묻지 않는다."""
    s, prov = studio(tmp_path / "a", _CALC, _create(length=500, load_n=1500))
    t = s.turn("길이 500 mm, 하중 1500 N인 단순 지지 보를 만들어 줘")
    rec = t.data["structure"]
    assert t.kind == "structure" and prov.calls == 2 and rec["target_id"] == "target.beam.001" and rec["version"] == 1
    assert "steel" not in json.dumps(rec, ensure_ascii=False) and "강재" not in t.reply
    s, prov = studio(tmp_path / "b", _CALC, _CALC)                                               # 다시 받은 답도 계산이면 모델 값은 쓰지 않고, 사용자가 문장에 직접 쓴 길이·하중만으로 만든다
    t = s.turn("길이 500 mm, 하중 1500 N인 단순 지지 보를 만들어 줘")
    flat = json.dumps(t.data["structure"], ensure_ascii=False)
    assert t.kind == "structure" and prov.calls == 2 and "1500" in flat and "steel" not in flat and "강재" not in t.reply
    s, prov = studio(tmp_path / "b2", _CALC, _CALC)                                              # 길이·힘 없이 만들어 달라고만 하면 지어서 만들지 않는다
    t = s.turn("보를 하나 만들어 줘")
    assert t.kind == "chat" and prov.calls == 2 and "structure" not in (t.data or {}) and "없습니다" in t.reply
    s, prov = studio(tmp_path / "c", _CALC, _create(length=500, load_n=1500))                    # 만들어 달라는 말이 없는 계산 요청은 그대로 거절(다시 묻지 않음)
    t = s.turn("하중 1500 N일 때 처짐을 계산해 줘")
    assert t.kind == "chat" and prov.calls == 1 and "없습니다" in t.reply
    s, prov = studio(tmp_path / "d", _create(length=500, load_n=1500), _CALC, _create(length=300))  # 이미 구조가 있으면 다시 묻지 않는다
    s.turn("길이 500 보에 1500N")
    n = prov.calls
    s.turn("target.beam.001 하중 1500 N으로 계산하고 하나 더 만들어 줘")
    assert prov.calls == n + 1

"""실행정보(모형 실행정보를 실제 결과와 연결해 저장) 시험 — 테스트 모드(고정 응답·규칙 해석). 실제 AI 모델 시험이 아니다.

확인: 한 요청의 해석 → CAD 수정 → 계산/내보내기 레코드가 parent_run_id로 이어지고, 세션 저장 → 서버 재시작 → 독립 복원에서 유지되며,
거절·실패가 성공과 구분되고, 규칙 FEM·규칙 해석에는 모델 사용 기록이 붙지 않고, 배포 해시는 모를 때 null + 미확인 사유이며,
예전 저장본에 소급해 채우지 않고, 저장본을 여는 동안 모델 호출·계산이 0건이다."""
from __future__ import annotations

import json
import shutil
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from cont.view.phys3d import chat, run_info, runlog, session
from cont.view.phys3d.server import make_server

PLATE = {"lx": 100, "ly": 60, "thickness": 10}
H1 = {"d": 10, "x": 50, "y": 30}


def _need_cad():
    if not chat.cad.available():
        pytest.skip("CAD 엔진(OCP) 없음 — CAD 인수로 인정하지 않음")


CALLS: list[str] = []


def _fixed(*acts, deployment=None):
    class P:
        name, model = "고정응답(테스트 모드)", "fixed-1"

        def complete(self, messages, **o):
            CALLS.append("complete")
            return SimpleNamespace(text=json.dumps({"physics": {"actions": list(acts)}}, ensure_ascii=False))
    p = P()
    if deployment is not None:
        p.deployment = deployment
    return p


def _state(sel=True):
    return {"kind": "heat", "params": dict(PLATE), "holes": [dict(H1)],
            "selection": {"type": "hole", "index": 1, "label": "구멍 1 벽"} if sel else None}


class Api:
    def __init__(self, base):
        self.base = base

    def req(self, path, body=None):
        r = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="GET" if body is None else "POST")
        try:
            with urllib.request.urlopen(r, timeout=60) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def chat(self, text, state, **req):
        return self.req("/api/chat", {"text": text, "state": state, "req": req})

    def save(self, state, run_ids=None, sid=None, rev=None, extra=None):
        k = state["kind"]
        st = {"kind": k, "params": {"beam": {}, k: state["params"]}, "holes": state.get("holes", []), "features": state.get("features", []), "messages": [], "view": {},
              "run_ids": run_ids or [], **(extra or {})}
        return self.req("/api/session", {"id": sid, "base_revision": rev, "state": st})


def _start(tmp_path, monkeypatch, provider):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    srv = make_server(0, "run-info-test", provider)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, Api(f"http://127.0.0.1:{srv.server_address[1]}")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    chat._REQ.clear()
    CALLS.clear()
    made = []

    def start(provider):
        srv, api = _start(tmp_path, monkeypatch, provider)
        made.append(srv)
        return api
    yield start
    for s in made:
        s.shutdown()
        s.server_close()


EDIT = lambda d: {"op": "edit_hole", "index": 1, "d": d}
S1 = "이 구멍 지름을 14mm로 바꿔줘."


def _chat(api, text, st, seq=1, sid="rs-sess-0001"):
    return api.chat(text, st, session=sid, client="w", seq=seq, target="hole.1.wall", init=True)


# ── 레코드 생성: 해석 → CAD 수정 → 계산/내보내기가 이어진다 ──────────────────────────────

def test_model_interpretation_and_cad_edit_are_separate_linked_records(env):
    _need_cad()
    api = env(_fixed(EDIT(14)))
    s, r = _chat(api, S1, _state())
    assert s == 200 and r["holes"][0]["d"] == 14.0
    root, *rest = r["runs"]
    assert root["kind"] == "model_interpretation" and root["subkind"] == "llm" and root["status"] == "success" and root["parent_run_id"] is None
    assert root["provider"]["name"] == "고정응답(테스트 모드)" and root["provider"]["model_id"] == "fixed-1"
    assert [x["subkind"] for x in rest if x["kind"] == "compute"] == ["cad_edit"]
    assert all(x["parent_run_id"] == root["run_id"] for x in rest)
    assert all(x["provider"] is None for x in rest)                 # CAD 수정·계산·내보내기에는 모델 사용 기록을 붙이지 않는다
    assert root["scene"]["geom_version_in"] != root["scene"]["geom_version_out"]
    assert root["scope"]["scope"] and root["scope"]["target"] == "hole.1.wall"
    assert not [x for x in rest if x["kind"] == "export"]             # STEP을 요청하지 않았으면 내보내기 기록도 없다
    assert "실행 ID " + root["run_id"] in r["run_summary"] and "모델 해석" in r["run_summary"]


def test_export_record_links_step_artifact_id_to_the_same_request(env):
    _need_cad()
    api = env(_fixed(EDIT(14), {"op": "export_step"}))
    s, r = _chat(api, S1 + " STEP으로 저장해줘.", _state())
    root = r["runs"][0]
    exp = [x for x in r["runs"] if x["kind"] == "export"]
    assert s == 200 and exp and exp[0]["parent_run_id"] == root["run_id"] and exp[0]["provider"] is None
    aid = exp[0]["outputs"]["step_artifact_ids"][0]
    assert aid.startswith("step-") and aid == r["step"]["artifact_id"] and exp[0]["status"] == "success"


def test_unknown_deployment_is_null_with_reason_not_invented(env):
    _need_cad()
    api = env(_fixed(EDIT(14)))
    _, r = _chat(api, S1, _state())
    d = r["runs"][0]["deployment"]
    assert d["provider_digest"] is None and d["provider_digest_state"] == "unverified" and d["provider_digest_reason"]
    assert d["weights_sha256"] is None and d["weights_sha256_state"] == "unverified" and d["weights_sha256_reason"]
    assert r["runs"][0]["provider"]["version"] is None and r["runs"][0]["provider"]["version_state"] == "unverified"
    assert d["registry"]["state"] == "not_registered"


def test_provider_digest_and_weights_hash_are_separate_fields(env):
    _need_cad()
    dig, wh = "sha256:" + "a" * 64, "b" * 64
    api = env(_fixed(EDIT(14), deployment={"provider_digest": dig, "weights_sha256": wh, "weights_sha256_verified": True}))
    _, r = _chat(api, S1, _state())
    d = r["runs"][0]["deployment"]
    assert d["provider_digest"] == dig and d["provider_digest_state"] == "reported"          # 제공자가 보고했을 뿐 확인한 것은 아님
    assert d["weights_sha256"] == wh and d["weights_sha256_state"] == "verified"
    assert d["provider_digest"] != d["weights_sha256"]


def test_rule_interpretation_has_no_model_record(env):
    _need_cad()
    api = env(None)
    s, r = _chat(api, "구멍 1 지름을 14mm로", _state())
    root = r["runs"][0]
    assert root["kind"] == "rule_interpretation" and root["provider"] is None and root["deployment"] is None
    assert not CALLS


def test_rule_fem_gets_no_model_record(env):
    api = env(_fixed(EDIT(14)))                                      # 모델이 있어도 규칙으로 처리한 FEM에는 모델 기록이 붙지 않아야 한다
    st = {"kind": "heat", "params": dict(PLATE), "holes": [dict(H1)], "selection": None}
    recs = run_info.build_for_request(text="FEM 실행", state=st, res={"ok": True, "kind": "heat", "engine": {"mode": "rules"}, "ui": {}, "payload": {"result_ref": {"result_id": "r1", "run_id": "x"}, "provenance": {"source": "fem", "method": "fem_rules"}}},
                                      req=None, provider=_fixed(), ver_in="a", ver_out="b")
    assert recs[0]["kind"] == "rule_interpretation" and recs[0]["provider"] is None
    c = [x for x in recs if x["subkind"] == "physics_solve"][0]
    assert c["provider"] is None and c["solver"]["method"] == "fem_rules" and c["outputs"]["result_ids"] == ["r1"]


# ── 거절·실패는 성공과 구분된다 ─────────────────────────────────────────────────────────

def test_scope_mismatch_is_rejected_not_success(env):
    _need_cad()
    api = env(_fixed({"op": "edit_hole", "index": 1, "d": 99}))     # '판 전체'를 말했는데 구멍을 바꾸는 명령
    s, r = api.chat("구멍은 그대로 두고 판 전체 길이를 120mm로 바꿔줘.", _state(), session="rs-sess-0002", client="w", seq=1, target="hole.1.wall", init=True)
    assert r["runs"][0]["status"] == "rejected" and r["runs"][0]["reason"] == "scope_mismatch" and len(r["runs"]) == 1


def test_server_check_rejection_records_a_rejected_run(env):
    _need_cad()
    api = env(_fixed(EDIT(14)))
    s, r = api.chat(S1, _state(), session="rs-sess-0003", client="w", seq=1, target="hole.1.wall")   # 기준(base_version)도 init도 없음 → 서버 검사가 거절
    assert s == 409 and r["runs"] and r["runs"][0]["status"] == "rejected" and r["runs"][0]["reason"]
    assert r["runs"][0]["scene"]["geom_version_out"] is None


def test_model_failure_is_recorded_as_failed(env):
    class Boom:
        name, model = "고장응답(테스트 모드)", "boom-1"

        def complete(self, *a, **k):
            raise TimeoutError("시간 초과(시험)")
    api = env(Boom())
    s, r = _chat(api, S1, _state())
    assert r["runs"][0]["kind"] == "model_interpretation" and r["runs"][0]["status"] == "failed" and len(r["runs"]) == 1


# ── 저장 → 서버 재시작 → 독립 복원 ─────────────────────────────────────────────────────

def test_runs_survive_save_restart_and_independent_restore(env, tmp_path, monkeypatch):
    _need_cad()
    api = env(_fixed(EDIT(14)))
    _, r = _chat(api, S1, _state())
    ids = [x["run_id"] for x in r["runs"]]
    s, saved = api.save({"kind": "heat", "params": r["params"], "holes": r["holes"], "features": r["features"]}, run_ids=ids)
    assert s == 200
    # 화면이 보낸 레코드 내용은 쓰지 않는다: 위조 runs를 함께 보내도 서버 레코드만 저장된다
    s, saved2 = api.save({"kind": "heat", "params": r["params"], "holes": r["holes"], "features": r["features"]}, run_ids=ids, sid=saved["id"], rev=saved["revision"],
                         extra={"runs": [{"run_id": "ex-" + "0" * 20, "kind": "model_interpretation", "provider": {"name": "위조"}}]})
    assert s == 200
    # 서버 재시작(새 서버·메모리 비움) + 원래 runs/ex 폴더를 지운 독립 복원: 세션 파일에 들어 있는 레코드만으로 열린다
    shutil.rmtree(session.data_dir().parent / "runs" / "ex", ignore_errors=True)
    CALLS.clear()
    n_compute = len(runlog.LOG)
    api2 = env(None)
    s, loaded = api2.req("/api/session?id=" + saved["id"])
    got = loaded["state"]["runs"]
    assert [x["run_id"] for x in got] == ids
    assert got[0]["provider"]["model_id"] == "fixed-1" and got[0]["deployment"]["weights_sha256"] is None
    assert all(x["provider"]["name"] != "위조" for x in got if x["provider"])
    assert loaded["state"]["restore_check"]["run_info"]["state"] == "recorded" and loaded["state"]["restore_check"]["run_info"]["count"] == len(ids)
    assert not CALLS and len(runlog.LOG) == n_compute              # 복원 중 모델 호출·계산 0건


def test_saved_records_are_immutable_and_unknown_ids_are_counted_not_invented(env):
    _need_cad()
    api = env(_fixed(EDIT(14)))
    _, r = _chat(api, S1, _state())
    ids = [x["run_id"] for x in r["runs"]]
    st = {"kind": "heat", "params": r["params"], "holes": r["holes"], "features": r["features"]}
    _, a = api.save(st, run_ids=ids)
    _, b = api.save(st, run_ids=ids + ["ex-" + "f" * 20], sid=a["id"], rev=a["revision"])           # 서버가 모르는 run_id
    _, loaded = api.req("/api/session?id=" + a["id"])
    assert [x["run_id"] for x in loaded["state"]["runs"]] == ids and loaded["state"]["run_info_missing"] == 1


def test_old_session_without_runs_is_not_backfilled(env):
    api = env(_fixed(EDIT(14)))
    s, saved = api.save({"kind": "heat", "params": dict(PLATE), "holes": [dict(H1)]})            # 실행정보 없이 저장(이전 버전 저장본과 같은 모양)
    _, loaded = api.req("/api/session?id=" + saved["id"])
    ri = loaded["state"]["restore_check"]["run_info"]
    assert "runs" not in loaded["state"] and ri["state"] == "none" and ri["count"] == 0 and "채우지 않았" in ri["message"]
    assert not CALLS


# ── 단위 계약 ─────────────────────────────────────────────────────────────────────────────

def test_record_contract_rejects_unknown_kind_and_status():
    with pytest.raises(run_info.RunInfoError):
        run_info._base("model_call", "x", "success", parent=None, req=None, text="", scene={}, scope=None)
    with pytest.raises(run_info.RunInfoError):
        run_info._base("compute", "x", "done", parent=None, req=None, text="", scene={}, scope=None)


def test_get_pending_rejects_path_like_ids():
    assert run_info.get_pending("../etc/passwd") is None and run_info.get_pending("ex-zz") is None

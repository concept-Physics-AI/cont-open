"""보·열·FEM 저장 계약(마감): 세션 ID와 결과 ID 분리, 산출물 해시 검증, 실패 복원, 재계산 기록.

가벼운 시험(해석해·열 유한차분)은 Gmsh 없이 돈다. FEM 끝에서 끝까지 시험만 Gmsh·scikit-fem이 있어야 한다.
"""
from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import urllib.request

import pytest
from srvstart import start_line

from cont.view.phys3d import cadgmsh, data, fem_store, femplate as fp, runlog, session
from cont.view.phys3d.server import make_server


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    runlog.LOG.clear()


def _beam(load=8000):
    return data.beam_payload({"load_n": load})


def _heat(material=None):
    return data.heat_payload({"material": material} if material else {})


def _rec(kind, params, role="current", payload=None):
    """서버가 계산해 산출물로 기록한 결과의 참조(화면이 값을 만들지 않는다)."""
    pay = payload if payload is not None else (_beam(params["load_n"]) if kind == "beam" else _heat(params.get("material")))
    return session.record_result(kind, params, pay, role=role)


def _beam_state(load=8000, prev_load=3500):
    return {"kind": "beam", "params": {"beam": {"load_n": load}}, "messages": [{"cls": "u", "text": "보"}],
            "result_refs": {"current": _rec("beam", {"load_n": load}), "prev": _rec("beam", {"load_n": prev_load}, "prev")}}


def _heat_state(view=None):
    return {"kind": "heat", "params": {"heat": {}}, "view": view or {"tab": "compare", "frame": 3, "scale": {"range": {"lo": 1.0, "hi": 2.0}, "policy": "A·B 공통"}},
            "result_refs": {"current": _rec("heat", {}), "compare": _rec("heat", {"material": "aluminum"}, "compare")}}


def _file(ptr):
    return fem_store.results_dir() / f"{ptr['run_id']}.json"


# ---------- 세션 ID와 결과 ID 분리 · 같은 계약 ----------
def test_beam_result_has_own_ids_and_restores_with_same_identity_including_compare():
    st = _beam_state()
    made = dict(st["result_refs"])
    s = session.save(st)
    L = session.load(s["id"])["state"]
    rr = L["restore_check"]["results"]
    cur, prev = L["result_refs"]["current"], L["result_refs"]["prev"]
    assert rr["state"] == "ok" and rr["status"] == "ok" and set(rr["roles"]) == {"current", "prev"}
    assert cur["result_id"] != s["id"] and cur["run_id"] != s["id"] and len(cur["sha256"]) == 64          # 세션 ID는 결과 ID 자리에 쓰이지 않는다
    assert cur["calculated_at"] == made["current"]["calculated_at"] and prev["calculated_at"] == made["prev"]["calculated_at"]
    assert L["saved_result"]["payload"] == _beam(8000) and L["saved_result"]["prev"]["payload"] == _beam(3500)
    raw = json.loads(session._path(s["id"]).read_text(encoding="utf-8"))["state"]
    assert "saved_result" not in raw and "\"payload\":" not in json.dumps(raw)                                  # 세션 파일에는 포인터만(본문은 산출물)
    assert s["session_sha256"] == L["restore_check"]["session_sha256"] != cur["sha256"]                    # 세션 파일 해시 ≠ 결과 산출물 해시


def test_resave_of_restored_result_is_idempotent_and_recompute_is_new_run():
    s = session.save(_beam_state())
    st = session.load(s["id"])["state"]
    before = st["result_refs"]
    s2 = session.save({"kind": "beam", "params": st["params"], "result_refs": before}, s["id"], s["revision"])
    assert {r: s2["results"][r]["run_id"] for r in s2["results"] if r in before} == {r: before[r]["run_id"] for r in s2["results"] if r in before}
    assert s2["results"]["current"]["sha256"] == before["current"]["sha256"] and s2["results"]["current"]["calculated_at"] == before["current"]["calculated_at"]
    again = _rec("beam", {"load_n": 8000})                                                                  # 재계산: 서버가 다시 계산해 새 산출물로 기록
    s3 = session.save({"kind": "beam", "params": st["params"], "result_refs": {"current": again}}, s["id"], s2["revision"])
    assert s3["results"]["current"]["run_id"] != before["current"]["run_id"] and s3["results"]["current"]["result_id"] == before["current"]["result_id"]
    assert _file(before["current"]).exists()                                                                # 이전 결과 산출물은 그대로


def test_integer_valued_float_normalizes_but_physical_values_are_not_rounded():
    a = fem_store.put_result("beam", {"kind": "beam", "x": 0.123456789012345}, conditions={"load": 8000}, version="v", solver={}, units={}, calculated_at="t")
    b = fem_store.put_result("beam", {"kind": "beam", "x": 0.123456789012345}, conditions={"load": 8000.0}, version="v", solver={}, units={}, calculated_at="t")
    assert a["result_id"] == b["result_id"] and a["cond_sha"] == b["cond_sha"]
    st, bundle = fem_store.read(a)
    assert st == "ok" and bundle["payload"]["x"] == 0.123456789012345
    c = fem_store.put_result("beam", {"kind": "beam", "x": 1}, conditions={"load": 8000.5}, version="v", solver={}, units={}, calculated_at="t")
    assert c["result_id"] != a["result_id"]


# ---------- 열 ----------
def test_heat_result_roundtrip_keeps_time_frames_grid_units_and_compare_without_recompute():
    st = _heat_state()
    orig = json.loads(json.dumps(_heat()))
    orig_b = json.loads(json.dumps(_heat("aluminum")))
    s = session.save(st)
    runlog.LOG.clear()
    L = session.load(s["id"])["state"]
    sr = L["saved_result"]
    assert sr["payload"] == orig and sr["compare"]["payload"] == orig_b
    t = sr["payload"]["results"]["temperature"]
    assert sr["payload"]["time"]["times"] == orig["time"]["times"] and t["frames"] == orig["results"]["temperature"]["frames"] and t["x_mm"] and t["y_mm"] and sr["payload"]["units"]["temperature"] == "°C"
    assert sr["payload"]["time"].get("interpolation") == orig["time"].get("interpolation")                  # 보간 표시도 원본 그대로
    assert L["view"]["frame"] == 3 and L["view"]["tab"] == "compare" and L["view"]["scale"]["range"] == {"lo": 1.0, "hi": 2.0}
    assert runlog.LOG == []                                                                                 # 복원(읽기)은 계산기에 들어가지 않는다
    assert L["restore_check"]["results"]["state"] == "ok"


# ---------- 실패 복원 ----------
def _save_heat():
    s = session.save(_heat_state())
    return s, session.load(s["id"])["state"]["result_refs"]


@pytest.mark.parametrize("how", ["missing", "hash", "truncated"])
def test_current_result_unavailable_restores_inputs_and_does_not_render_result(how):
    s, refs = _save_heat()
    f = _file(refs["current"])
    if how == "missing":
        f.unlink()
    elif how == "hash":
        f.write_bytes(f.read_bytes().replace(b'"frames"', b'"frameZ"', 1))
    else:
        f.write_bytes(f.read_bytes()[: len(f.read_bytes()) // 2])
    L = session.load(s["id"])["state"]
    rr = L["restore_check"]["results"]
    assert rr["state"] == "result_unavailable" and "saved_result" not in L and L["params"] == {"heat": {}}
    assert "입력은 복원했지만 저장 결과가 없습니다" in rr["messages"][0] and "자동으로 다시 계산하지 않았습니다" in rr["messages"][0]
    if how == "hash":
        before = f.read_bytes()
        s2 = session.save({"kind": "heat", "params": L["params"], "result_refs": L["result_refs"]}, s["id"], s["revision"])
        assert f.read_bytes() == before                                                                     # 손상된 파일을 덮어쓰지 않는다
    else:
        s2 = session.save({"kind": "heat", "params": L["params"], "result_refs": L["result_refs"]}, s["id"], s["revision"])
    L2 = session.load(s["id"])["state"]
    assert L2["result_refs"]["current"]["run_id"] == refs["current"]["run_id"] and L2["result_refs"]["current"]["sha256"] == refs["current"]["sha256"]   # 포인터 보존
    assert s2["revision"] == s["revision"] + 1


def test_compare_only_missing_keeps_current_and_reports_reason():
    s, refs = _save_heat()
    _file(refs["compare"]).unlink()
    rr = session.load(s["id"])["state"]["restore_check"]["results"]
    L = session.load(s["id"])["state"]
    assert rr["state"] == "ok_compare_missing" and rr["roles"]["current"]["status"] == "ok" and rr["roles"]["compare"]["status"] == "missing"
    assert L["saved_result"]["payload"] and "compare" not in L["saved_result"] and "비교용 결과(compare)" in rr["messages"][0]


def test_unsupported_schema_is_reported_and_file_is_preserved():
    s, refs = _save_heat()
    f = _file(refs["current"])
    obj = json.loads(f.read_text(encoding="utf-8"))
    obj["schema"] = "cont.phys3d.result/9.9"
    raw = json.dumps(obj, ensure_ascii=False).encode()
    f.write_bytes(raw)
    refs["current"]["sha256"] = hashlib.sha256(raw).hexdigest()
    assert fem_store.read(refs["current"])[0] == "unsupported_schema"
    sp = session._path(s["id"])
    doc = json.loads(sp.read_text(encoding="utf-8"))
    doc["state"]["result_refs"]["current"]["sha256"] = refs["current"]["sha256"]
    sp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    L = session.load(s["id"])["state"]
    assert L["restore_check"]["results"]["roles"]["current"]["status"] == "unsupported_schema" and "saved_result" not in L
    session.save({"kind": "heat", "params": L["params"], "result_refs": L["result_refs"]}, s["id"], s["revision"])
    assert f.read_bytes() == raw


def test_partial_thermal_frames_are_not_recorded_and_truncated_artifact_is_not_restorable():
    bad = _heat()
    bad["results"]["temperature"]["frames"] = bad["results"]["temperature"]["frames"][:2]                  # 시간 배열 길이와 어긋남
    with pytest.raises(session.SessionError, match="프레임이 시간 배열"):
        session.record_result("heat", {}, bad)
    s = session.save(_heat_state())
    refs = session.load(s["id"])["state"]["result_refs"]
    f = _file(refs["current"])
    obj = json.loads(f.read_text(encoding="utf-8"))
    obj["payload"]["results"]["temperature"]["frames"].pop()
    f.write_bytes(json.dumps(obj, ensure_ascii=False).encode())                                              # 저장 뒤 일부 프레임이 잘림
    assert session.load(s["id"])["state"]["restore_check"]["results"]["state"] == "result_unavailable"


def test_save_error_keeps_previous_valid_save(monkeypatch):
    s = session.save(_beam_state())
    sp = session._path(s["id"])
    before = sp.read_bytes()
    with monkeypatch.context() as m:
        m.setattr(fem_store, "_write_atomic", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(OSError):
            _rec("beam", {"load_n": 9000})                                                                  # 산출물 기록 실패 → 참조가 생기지 않는다
    bad = _beam_state(load=9500)
    with monkeypatch.context() as m:
        m.setattr(os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("replace failed")))
        with pytest.raises(OSError):
            session.save(bad, s["id"], s["revision"])
    assert sp.read_bytes() == before and session.load(s["id"])["state"]["restore_check"]["results"]["state"] == "ok"
    assert not [p for p in sp.parent.glob(f".{s['id']}.*.tmp")]                                              # 임시 파일을 남기지 않는다


def test_server_killed_during_save_leaves_previous_save_intact(tmp_path, monkeypatch):
    d = tmp_path / "killdata"
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(d))
    env = dict(os.environ, CONT_PHYS3D_DATA=str(d), PYTHONPATH=os.pathsep.join(sys.path))
    first = "import json;from cont.view.phys3d import session;import sys;print(session.save(json.loads(sys.stdin.read()))['id'])"
    st = json.dumps({"kind": "heat", "params": {"heat": {}}, "result_refs": _heat_state()["result_refs"]})
    sid = subprocess.run([sys.executable, "-c", first], input=st, env=env, capture_output=True, text=True, check=True).stdout.strip()
    sp = d / "sessions" / f"{sid}.json"
    before = sp.read_bytes()
    killer = ("import json,os,sys;from cont.view.phys3d import session;"
              "real=os.replace;os.replace=lambda a,b:(os._exit(9) if str(b).endswith('.json') and '/sessions/' in str(b).replace(os.sep,'/') else real(a,b));"
              "session.save(json.loads(sys.stdin.read()),sys.argv[1],1)")
    p = subprocess.run([sys.executable, "-c", killer, sid], input=json.dumps({"kind": "heat", "params": {"heat": {}}, "result_refs": {"current": _rec("heat", {})}}), env=env, capture_output=True, text=True)
    assert p.returncode == 9 and sp.read_bytes() == before                                                   # 세션 파일 교체 직전에 죽어도 이전 저장 그대로
    assert session.load(sid)["state"]["restore_check"]["results"]["state"] == "ok"


# ---------- 옛 세션 ----------
def test_legacy_inputs_only_and_inline_sessions_are_flagged_and_migrated_with_backup():
    sd = session.data_dir()
    for sid, state in (("legacyinputs0001", {"kind": "heat", "params": {"heat": {}}}),
                       ("legacyinline0001", {"kind": "beam", "params": {"beam": {}}, "saved_result": {"kind": "beam", "computed_at": "t", "conditions": {}, "payload": _beam()}})):
        (sd / f"{sid}.json").write_text(json.dumps({"schema": session.SCHEMA, "id": sid, "revision": 1, "state": state}, ensure_ascii=False), encoding="utf-8")
    a = session.load("legacyinputs0001")["state"]["restore_check"]["results"]
    assert a["state"] == "inputs_only" and "입력 복원 가능 · 저장 결과 없음" in a["messages"][0]
    L = session.load("legacyinline0001")["state"]
    assert L["restore_check"]["results"]["status"] == "legacy_unverified" and L["saved_result"]["payload"] == _beam()
    orig = (sd / "legacyinline0001.json").read_bytes()
    with pytest.raises(session.SessionError, match="결과 값은 화면이 보내지 않습니다"):                       # 옛 클라이언트 결과를 검증 결과로 승격하지 않는다
        session.save({"kind": "beam", "params": {"beam": {}}, "saved_result": L["saved_result"]}, "legacyinline0001", 1)
    session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": {"current": _rec("beam", {"load_n": 8000})}}, "legacyinline0001", 1)
    assert (sd / "legacy-backup" / "legacyinline0001.rev1.json").read_bytes() == orig                       # 원본 보관(비파괴)
    assert session.load("legacyinline0001")["state"]["restore_check"]["results"]["state"] == "ok"


# ---------- 계산 실행 기록 ----------
def test_runlog_counts_only_real_solver_entries():
    s = session.save(_beam_state())
    runlog.LOG.clear()
    runlog.set_exec("restore-abc")
    session.load(s["id"])
    assert runlog.view(exec_id="restore-abc")["count"] == 0
    runlog.set_exec("recalc-xyz")
    data.beam_payload({})
    data.heat_payload({})
    v = runlog.view(exec_id="recalc-xyz")
    assert v["count"] == 2 and {e["kind"] for e in v["entries"]} == {"beam", "heat"}
    assert (session.data_dir().parent / "runs" / "compute.jsonl").read_text(encoding="utf-8").count("\n") >= 2    # 서버를 다시 띄워도 남는 기록


@pytest.fixture()
def base(tmp_path, monkeypatch):
    srv = make_server(0, "test")
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


def _req(url, hdr=None, body=None):
    r = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=dict(hdr or {}, **({"Content-Type": "application/json"} if body is not None else {})), method="POST" if body is not None else "GET")
    with urllib.request.urlopen(r, timeout=30) as resp:
        return json.loads(resp.read())


def test_http_restore_executes_zero_compute_and_recalc_executes_one(base):
    sv = _req(base + "/api/session", body={"state": _heat_state()})
    assert _req(base + "/api/heat?material=steel")["result_ref"]["run_id"]                                      # 서버 계산 응답에 서버가 기록한 결과 참조
    assert sv["results"]["current"]["result_id"] != sv["id"]
    _req(base + f"/api/session?id={sv['id']}", {"X-Exec-Id": "restore-1"})
    assert _req(base + "/api/compute_log?exec_id=restore-1")["count"] == 0                                    # 복원 구간 계산 0
    _req(base + "/api/heat?material=steel", {"X-Exec-Id": "recalc-1"})
    v = _req(base + "/api/compute_log?exec_id=recalc-1")
    assert v["count"] == 1 and v["entries"][0]["kind"] == "heat"                                              # 재계산은 실제 계산기에 들어간다
    assert _req(base + "/api/compute_log?exec_id=restore-1")["count"] == 0


# ---------- FEM 끝에서 끝까지(한 가지 지원 조건: 구멍 판) ----------
_NEED = pytest.mark.skipif(not (fp.available() and cadgmsh.available()) and os.environ.get("CONT_REQUIRE_GMSH") != "1", reason="gmsh/scikit-fem 없음")


@_NEED
@pytest.mark.parametrize("kill", [signal.SIGTERM, getattr(signal, "SIGKILL", signal.SIGTERM)])
def test_fem_end_to_end_survives_server_restart_with_same_result_identity(tmp_path, monkeypatch, kill):
    from cont.view.phys3d import cadjob, chat
    monkeypatch.setenv("CONT_PHYS3D_CAD_ENGINE", "gmsh")
    cadjob._DESC.clear()
    hole = {"d": 20, "x": 100, "y": 50}
    heat = {"kind": "heat", "params": {"lx": 200, "ly": 100, "thickness": 4, "t_init": 200, "t_edge": 20, "duration": 60, "nx": 31, "material": "steel"}, "holes": [hole]}
    out = chat.handle("구멍 판 응력 해석해줘 8000 N 제안 조건으로 탐색 계산", heat)
    fs = out["ui"]["fem_state"]
    ptr0 = fs["fem_results"][0]
    env = dict(os.environ, CONT_PHYS3D_DATA=str(tmp_path / "data"), CONT_PHYS3D_CAD_ENGINE="gmsh", PYTHONPATH=os.pathsep.join(sys.path))

    def start():
        p = subprocess.Popen([sys.executable, "-m", "cont.view.phys3d.server", "--port", "0", "--cad-engine", "gmsh"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        line = start_line(p)
        assert line.startswith("http://"), line
        return p, line.split()[0]

    state = {"kind": "heat", "params": {"heat": heat["params"]}, "holes": [hole], "fem": {"saved": fs["fem_saved"], "pending": fs["fem_pending"], "results": fs["fem_results"]}, "view": {"sel_ref": "hole.1.wall", "tab": "field"}}
    p1, url = start()
    try:
        sv = _req(url + "/api/session", body={"state": state})
    finally:
        p1.send_signal(kill)
        p1.wait(timeout=20)
    p2, url2 = start()
    try:
        body = _req(f"{url2}/api/session?id={sv['id']}", {"X-Exec-Id": "restore-fem"})
        item = body["state"]["restore_check"]["fem"][0]
        assert item["file_status"] == "ok" and item["relation"] == "current" and item["calc_mode"] == "exploratory"           # 탐색은 탐색 그대로
        assert item["result_id"] == ptr0["result_id"] and item["cad_version"] == ptr0["cad_version"] and item["cond_sha"] == ptr0["cond_sha"] and item["sha256"] == ptr0["sha256"]
        assert item["card"]["result"] == out["ui"]["fem"]["result"] and item["card"]["condition_set"]
        assert body["state"]["restore_check"]["selection"] == "유효" and body["state"]["view"]["sel_ref"] == "hole.1.wall"
        assert body["state"]["holes"] == [hole] and body["state"]["restore_check"]["version"] == ptr0["cad_version"]
        assert _req(url2 + "/api/compute_log?exec_id=restore-fem")["count"] == 0                                              # 복원 구간 계산 0
    finally:
        p2.send_signal(signal.SIGTERM)
        p2.wait(timeout=20)


def test_fem_geometry_version_equals_cad_version_and_legacy_notation_is_still_current():
    from cont.view.phys3d import cad
    if not cad.available():
        pytest.skip("CAD 엔진 없음")
    P, H = {"lx": 200, "ly": 100, "thickness": 4}, [{"d": 20, "x": 100, "y": 50}]
    cadv = cad.build("plate", {k: float(v) for k, v in P.items()}, H, []).version
    assert fem_store.current_version("heat", P, H, []) == cadv                                              # 결과 카드의 형상 버전 = 화면 CAD 버전
    legacy = fem_store.legacy_version("heat", P, H, [])
    assert legacy != cadv                                                                                   # 이전 표기는 다른 해시였다
    ptr = {"cad_version": legacy, "condition_set": None, "confirmed_record": None, "run_id": "x" * 12}
    rel = fem_store.classify([ptr], cadv, None, aliases=(legacy,))[0]["relation"]
    assert rel in ("current", "prev_conditions")                                                            # 이전 표기로 저장된 결과를 '이전 형상'으로 분류하지 않는다
    assert fem_store.classify([ptr], cadv, None)[0]["relation"] == "prev_geometry"


# ---------- 서버 기준 결과: 화면이 보낸 값·다른 결과로는 서버 결과를 덮을 수 없다 ----------
def test_client_cannot_send_result_values_or_alter_server_result():
    st = {"kind": "beam", "params": {"beam": {"load_n": 8000}}, "saved_result": {"kind": "beam", "payload": _beam(8000)}}
    with pytest.raises(session.SessionError, match="결과 값은 화면이 보내지 않습니다"):
        session.save(st)
    ref = _rec("beam", {"load_n": 8000})
    forged = dict(ref, headline="처짐 0 mm", calculated_at="1999-01-01T00:00:00", units={"deflection": "m"})
    s = session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": {"current": forged}})
    stored = session.load(s["id"])["state"]["result_refs"]["current"]
    assert stored["calculated_at"] == ref["calculated_at"] and stored["headline"] == ref["headline"] and stored["units"] == ref["units"]   # 참조 필드는 산출물 값
    f = _file(ref)
    f.write_bytes(f.read_bytes().replace(b'"max_mm"', b'"max_mM"', 1))                                       # 산출물을 바꾸면 해시 불일치로 저장 거절
    with pytest.raises(session.SessionError, match="검증하지 못해"):
        session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": {"current": ref}})
    with pytest.raises(session.SessionError, match="검증하지 못해"):
        session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": {"current": dict(ref, sha256="0" * 64)}})


def test_other_condition_other_kind_or_unknown_result_id_is_rejected_but_previous_result_is_a_valid_compare():
    r3500, r8000 = _rec("beam", {"load_n": 3500}), _rec("beam", {"load_n": 8000})
    with pytest.raises(session.SessionError, match="현재 조건의 결과가 아닙니다"):
        session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": {"current": r3500}})
    s = session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": {"current": r8000, "prev": r3500}})        # 정상: 이전 결과를 비교 대상으로
    assert session.load(s["id"])["state"]["restore_check"]["results"]["state"] == "ok"
    with pytest.raises(session.SessionError, match="종류가 세션"):
        session.save({"kind": "heat", "params": {"heat": {}}, "result_refs": {"current": r8000}})
    with pytest.raises(session.SessionError, match="검증하지 못해"):
        session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": {"current": dict(r8000, run_id="a" * 20)}})
    with pytest.raises(session.SessionError, match="알 수 없는 결과 역할"):
        session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": {"other": r8000}})


def test_save_does_not_recompute_and_unreferenced_results_are_identified_not_deleted():
    ref = _rec("beam", {"load_n": 8000})
    orphan = _rec("beam", {"load_n": 1234})
    runlog.LOG.clear()
    session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": {"current": ref}})
    assert runlog.LOG == []                                                                                 # 세션 저장을 위한 계산 재실행 없음
    assert orphan["run_id"] in session.unreferenced() and ref["run_id"] not in session.unreferenced()
    assert _file(orphan).exists()                                                                           # 자동 삭제 없음

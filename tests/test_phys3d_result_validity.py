"""CAD·입력이 바뀐 뒤 저장된 계산 결과가 '지금 입력의 결과인지'를 서버가 판정하는지(결과 파일 식별자와 현재 형상·입력에 대한 유효성은 별개).

판정 근거(코드): 열(data.heat_payload)은 lx·ly·재질(alpha)·t_init·t_edge·duration·nx·steps만 푼다(두께는 표시용, 구멍·형상 연산은 입력이 아님),
보(data.beam_payload)는 length·width·depth·load_n·load_at·e_mpa만 푼다. FEM(fem_conditions.to_plate_request→femplate.tension_request)은 형상(치수·구멍)·재질·하중·지지면·격자에 의존한다.
계약: 복원은 판정만 하고 물리 재계산·모델 호출을 하지 않는다(runlog 0건). 영향 입력이 바뀌면 기존 결과는 보존한 채 '이전 조건/이전 형상 기준'으로 표시하고,
영향이 없는 입력은 근거와 적용 범위를 남기며(구멍이 반영된 것처럼 말하지 않는다), 판단할 수 없으면 유효하다고 하지 않고 '확인 필요'로 둔다."""
from __future__ import annotations

import copy
import json
import os
import threading
import urllib.request

import pytest

from cont.view.phys3d import cadgmsh, chat, data, fem_store, femplate as fp, runlog, session
from cont.view.phys3d.server import make_server

HEAT = {**chat.DEFAULTS["heat"], "lx": 200, "ly": 100, "thickness": 4, "nx": 21}
BEAM = dict(chat.DEFAULTS["beam"])
HOLE20 = {"d": 20, "x": 100, "y": 50}
HOLE14 = {"d": 14, "x": 100, "y": 50}
_NEED_FEM = pytest.mark.skipif(not (fp.available() and cadgmsh.available()) and os.environ.get("CONT_REQUIRE_GMSH") != "1", reason="gmsh/scikit-fem 없음")


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CONT_PHYS3D_CAD_ENGINE", "gmsh")
    runlog.LOG.clear()
    return tmp_path


def _rec(kind, params, role="current"):
    payload = data.heat_payload(params) if kind == "heat" else data.beam_payload(params)
    return session.record_result(kind, params, payload, role=role)


def _heat_state(params, ref, holes=(), role="current", extra=None):
    st = {"kind": "heat", "params": {"heat": params}, "holes": list(holes), "features": [], "result_refs": {role: ref}}
    st.update(extra or {})
    return st


def _val(sid):
    st = session.load(sid)["state"]
    return st, st["restore_check"]["validity"], st["restore_check"]["results"]


def _tamper_params(sid, kind, **chg):
    """저장 파일의 입력을 직접 바꾼다(저장 검증을 통과하지 못하는 낡은·손으로 고친 세션을 만든다)."""
    p = session._path(sid)
    body = json.loads(p.read_text(encoding="utf-8"))
    body["state"]["params"][kind].update(chg)
    p.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------- 열·보: 구멍은 계산 입력이 아니다(영향 없음, 근거 기록)
def test_heat_result_does_not_depend_on_holes_and_scope_is_recorded():
    a, b = data.heat_payload(HEAT), data.heat_payload(dict(HEAT))                  # 구멍은 /api/heat 입력이 아니므로 구멍 수정 전후 같은 입력
    assert a["results"]["temperature"]["fingerprint"] == b["results"]["temperature"]["fingerprint"] and a["geometry"]["cad"] is False
    ref = _rec("heat", HEAT)
    out = session.save(_heat_state(HEAT, ref, [HOLE20]))
    _, v0, _ = _val(out["id"])
    out2 = session.save(_heat_state(HEAT, ref, [HOLE14]), sid=out["id"], base_revision=out["revision"])      # 구멍 지름 20→14
    st, v, rs = _val(out2["id"])
    assert st["result_refs"]["current"]["result_id"] == ref["result_id"] and rs["state"] == "ok"
    h = v["result"]
    assert h["kind"] == "heat" and h["relation"] == "current" and h["state"] == "valid" and h["affects_result"] is False and h["recompute_needed"] is False
    assert h["not_used"]["holes"] == 1 and h["not_used"]["features"] == 0
    assert "구멍" in h["scope_note"] and "반영되지 않" in h["scope_note"]            # 구멍이 반영된 것처럼 말하지 않는다
    assert set(h["depends_on"]) >= {"lx", "ly", "material", "t_init", "t_edge", "duration"} and "thickness" in h["display_only"]
    assert v0["result"]["state"] == "valid"


def test_beam_scope_has_no_hole_dependency():
    ref = _rec("beam", BEAM)
    out = session.save({"kind": "beam", "params": {"beam": BEAM}, "result_refs": {"current": ref}})
    _, v, rs = _val(out["id"])
    b = v["result"]
    assert rs["state"] == "ok" and b["kind"] == "beam" and b["state"] == "valid" and set(b["depends_on"]) == {"length", "width", "depth", "load_n", "load_at", "e_mpa"}
    assert "구멍" in b["scope_note"] and "쓰이지 않" in b["scope_note"]


# ---------------------------------------------------------------- 영향 입력이 바뀜: 결과 보존 + 이전 조건 기준(최신처럼 표시 금지)
@pytest.mark.parametrize("kind,chg,keys", [("heat", {"lx": 120}, ["lx"]), ("heat", {"material": "aluminum"}, ["material"]), ("heat", {"t_edge": 40}, ["t_edge"]),
                                           ("beam", {"load_n": 2000}, ["load_n"]), ("beam", {"e_mpa": 70000}, ["e_mpa"])])
def test_current_result_with_changed_dependent_input_is_prior_conditions_not_latest(kind, chg, keys):
    p0 = HEAT if kind == "heat" else BEAM
    ref = _rec(kind, p0)
    st0 = _heat_state(p0, ref, [HOLE20]) if kind == "heat" else {"kind": "beam", "params": {"beam": p0}, "result_refs": {"current": ref}}
    sid = session.save(st0)["id"]
    _tamper_params(sid, kind, **chg)                                                # 저장 검증을 거치지 않은(낡은) 세션: 입력은 바뀌었는데 current 참조가 남아 있다
    st, v, rs = _val(sid)
    assert rs["state"] == "ok_prior_conditions"                                    # 수정 전: 'ok'(현재 조건의 결과로 승인)
    assert rs["roles"]["current"]["conditions_match"] is False and rs["roles"]["current"]["diff_keys"] == keys
    assert st["result_refs"]["current"]["result_id"] == ref["result_id"]              # 결과 파일·식별자는 그대로 보존
    assert st["saved_result"]["prior_conditions"]["diff_keys"] == keys
    r = v["result"]
    assert r["state"] == "stale" and r["relation"] == "prev_conditions" and r["recompute_needed"] is True and r["affects_result"] is True
    assert r["solver_inputs_changed"] == keys and any("재계산" in m for m in r["messages"]) and any("이전 조건" in m for m in r["messages"])


def test_thickness_only_change_is_display_input_with_recorded_basis():
    ref = _rec("heat", HEAT)
    sid = session.save(_heat_state(HEAT, ref, [HOLE20]))["id"]
    _tamper_params(sid, "heat", thickness=10)
    thin, thick = data.heat_payload(HEAT), data.heat_payload({**HEAT, "thickness": 10})
    assert thin["results"]["temperature"]["frames"] == thick["results"]["temperature"]["frames"]      # 근거: 온도장은 두께와 무관(2차원 해석)
    _, v, rs = _val(sid)
    r = v["result"]
    assert r["solver_inputs_changed"] == [] and r["display_inputs_changed"] == ["thickness"] and r["affects_result"] is False and r["recompute_needed"] is False
    assert r["relation"] == "prev_conditions" and any("표시용" in m for m in r["messages"])           # 입력이 달랐다는 사실은 숨기지 않는다


def test_current_prior_after_failed_recompute_is_stale_and_survives_reload_and_restart(env):
    ref = _rec("heat", HEAT)
    new = {**HEAT, "t_edge": 40}                                                   # 새 입력, 계산 실패/대기 → 마지막 유효 결과를 current_prior로 저장
    sid = session.save(_heat_state(new, ref, [HOLE20], role="current_prior"))["id"]
    s1 = _val(sid)[1]
    srv = make_server(0, "validity-restart")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}"
        runs0 = json.loads(urllib.request.urlopen(url + "/api/info").read())["compute_runs"]      # 이 시험이 결과를 만들 때 쌓인 계산 기록(복원 전 기준)
        body = json.loads(urllib.request.urlopen(f"{url}/api/session?id={sid}").read())
        info = json.loads(urllib.request.urlopen(url + "/api/info").read())
    finally:
        srv.shutdown(); srv.server_close()
    s2 = body["state"]["restore_check"]["validity"]
    assert s1["result"]["state"] == s2["result"]["state"] == "stale" and s2["result"]["solver_inputs_changed"] == ["t_edge"]
    assert s1 == s2 and info["compute_runs"] == runs0                              # 서버를 새로 띄워도 같은 판정, 복원(조회)은 계산 기록을 늘리지 않았다


# ---------------------------------------------------------------- 판단 불가: 유효하다고 단정하지 않는다
def test_unknown_when_input_sets_differ_or_no_conditions():
    p_missing = {k: v for k, v in HEAT.items() if k != "material"}                 # 재질을 지정하지 않고(기본값) 계산한 결과
    ref = _rec("heat", p_missing)
    sid = session.save(_heat_state(HEAT, ref, []))["id"]                           # 지금 입력에는 material이 있다 → 같은 입력인지 알 수 없다
    _, v, _ = _val(sid)
    r = v["result"]
    assert r["state"] == "unknown" and r["relation"] == "unknown" and r["unknown_keys"] == ["material"] and any("확인 필요" in m for m in r["messages"])


def test_no_result_and_legacy_result_are_not_valid():
    sid = session.save({"kind": "heat", "params": {"heat": HEAT}, "holes": []})["id"]
    _, v, rs = _val(sid)
    assert rs["state"] == "inputs_only" and v["result"]["state"] == "none"


# ---------------------------------------------------------------- FEM: 형상·조건 의존
def _fem_state(holes, fem_saved=None, params=None):
    cadjob = __import__("cont.view.phys3d.cadjob", fromlist=["x"])
    cadjob._DESC.clear()
    s0 = {"kind": "heat", "params": params or dict(HEAT), "holes": [HOLE20]}
    out = chat.handle("구멍 판 응력 해석해줘 8000 N 제안 조건으로 탐색 계산", s0)
    fs = out["ui"]["fem_state"]
    return {"kind": "heat", "params": {"heat": params or dict(HEAT)}, "holes": list(holes), "features": [], "fem": {"saved": fem_saved if fem_saved is not None else fs["fem_saved"], "pending": None, "results": fs["fem_results"]}}, fs


@_NEED_FEM
def test_fem_result_follows_hole_edit_as_prior_geometry_and_is_kept():
    st, fs = _fem_state([HOLE20])
    sid = session.save(st)["id"]
    f0 = _val(sid)[1]["fem"][0]
    assert f0["state"] == "valid" and f0["relation"] == "current" and f0["recompute_needed"] is False
    n_before = len(runlog.LOG)
    st2 = copy.deepcopy(st); st2["holes"] = [HOLE14]                                # 구멍 지름 20→14
    out = session.save(st2, sid=sid, base_revision=1)
    got, v, _ = _val(out["id"])
    f = v["fem"][0]
    assert f["state"] == "stale_geometry" and f["relation"] == "prev_geometry" and f["recompute_needed"] is True and f["file_status"] == "ok"
    assert any("이전 형상" in m for m in f["messages"]) and any("자동으로 다시 계산하지 않" in m for m in f["messages"])
    assert got["fem"]["results"][0]["run_id"] == st["fem"]["results"][0]["run_id"] and got["fem"]["results"][0]["sha256"] == st["fem"]["results"][0]["sha256"]   # 결과 보존
    assert {"holes", "dims", "material", "load", "support", "mesh"} <= set(f["depends_on"])
    assert len(runlog.LOG) == n_before                                              # 복원·저장은 계산하지 않았다


@_NEED_FEM
def test_fem_condition_change_and_unrelated_heat_input_change():
    st, fs = _fem_state([HOLE20])
    sid = session.save(st)["id"]
    chg = copy.deepcopy(st); chg["fem"]["saved"] = {**fs["fem_saved"], "conditions": {"load_value": 9000.0}}      # 하중 변경(확정 조건)
    out = session.save(chg, sid=sid, base_revision=1)
    assert _val(out["id"])[1]["fem"][0]["state"] == "stale_conditions"
    st_ok = copy.deepcopy(st); st_ok["params"]["heat"]["t_edge"] = 55                                          # FEM이 쓰지 않는 열 입력
    sid3 = session.save(st_ok)["id"]
    assert _val(sid3)[1]["fem"][0]["state"] == "valid"                               # 열의 경계 온도는 FEM 결과에 영향이 없다(근거: tension_request·run_conditions 입력)


@_NEED_FEM
def test_fem_unknown_when_current_geometry_cannot_be_judged():
    st, _ = _fem_state([HOLE20])
    del st["params"]["heat"]["lx"]                                                  # 현재 형상 버전을 만들 수 없다
    sid = session.save(st)["id"]
    f = _val(sid)[1]["fem"][0]
    assert f["state"] == "unknown" and f["relation"] == "unknown" and any("확인 필요" in m for m in f["messages"])

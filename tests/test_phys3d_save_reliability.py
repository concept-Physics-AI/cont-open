"""저장 신뢰성(서버 쪽): FEM 결과 저장 묶음·산출물 해시·복원 때 재계산 없이 표시·누락/변조 표시·탐색 결과 확정 승격 금지·조건/형상 변경 구분·
재계산 분리·서버 프로세스 재시작 후 복원. Gmsh와 scikit-fem이 필요하다(없으면 건너뜀. 전용 CI 작업은 CONT_REQUIRE_GMSH=1)."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from srvstart import start_line

from cont.view.phys3d import cadjob, cadgmsh, chat, fem_store, femplate as fp, session

_REQUIRED = os.environ.get("CONT_REQUIRE_GMSH") == "1"
pytestmark = [] if _REQUIRED else pytest.mark.skipif(not (fp.available() and cadgmsh.available()), reason="gmsh/scikit-fem 없음")

HOLE = {"d": 20, "x": 100, "y": 50}          # 화면(JSON)이 보내는 표기와 같게 정수
HEAT = {"kind": "heat", "params": {"lx": 200, "ly": 100, "thickness": 4, "t_init": 200, "t_edge": 20, "duration": 60, "nx": 31, "material": "steel"}, "holes": [HOLE]}
REQUIRED_FIELDS = ("cad_version", "condition_set", "calc_mode", "result_id", "solver", "units", "validation", "sha256", "confirmed_record", "run_id")


@pytest.fixture(autouse=True)
def _keep_sigpipe_ignored():
    """Gmsh 초기화가 SIGPIPE를 기본 동작으로 되돌려, 이후 브라우저·하위 프로세스 파이프가 닫히면 시험 프로세스가 조용히 죽는다(종료 코드 141). 시험마다 무시로 되돌린다."""
    import signal
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    yield
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CONT_PHYS3D_CAD_ENGINE", "gmsh")
    cadjob._DESC.clear()


def _calc(text="구멍 판 응력 해석해줘 8000 N 제안 조건으로 탐색 계산", state=None):
    out = chat.handle(text, state or HEAT)
    assert out["ui"]["fem"].get("calc_mode"), out["reply"]
    return out


def _state(fem_state, holes=None, params=None):
    return {"kind": "heat", "params": {"heat": params or HEAT["params"]}, "holes": holes if holes is not None else [HOLE], "features": [], "fem": {"saved": fem_state["fem_saved"], "pending": fem_state["fem_pending"], "results": fem_state["fem_results"]}}


@pytest.fixture()
def first():
    return _calc()


def test_bundle_has_all_required_fields_and_artifact_hash(first):
    ptr = first["ui"]["fem_state"]["fem_results"][0]
    for k in REQUIRED_FIELDS:
        assert ptr.get(k) not in (None, ""), k
    assert ptr["calc_mode"] == "exploratory" and ptr["units"]["stress"] == "MPa" and ptr["validation"]["manufacturing_validated"] is False
    assert "tools" in ptr["solver"] and ptr["solver"]["mesh"]["tets"]
    st, b = fem_store.read(ptr)
    assert st == "ok" and b["card"]["result"].startswith("[탐색 계산]")
    assert ptr["sha256"] == __import__("hashlib").sha256((fem_store.results_dir() / f"{ptr['run_id']}.json").read_bytes()).hexdigest()


def test_saved_result_is_shown_on_restore_without_recompute(first, monkeypatch):
    sv = session.save(_state(first["ui"]["fem_state"]))
    raw = (session.data_dir() / f"{sv['id']}.json").read_text(encoding="utf-8")
    assert '"card"' not in raw and "equilibrium" not in raw and "limits" not in raw                     # 결과 본문·수치는 세션 파일이 아니라 산출물 파일에 있다
    monkeypatch.setattr(fp, "solve_plate", lambda *a, **k: (_ for _ in ()).throw(AssertionError("복원이 재계산을 불렀다")))
    item = session.load(sv["id"])["state"]["restore_check"]["fem"][0]
    assert item["file_status"] == "ok" and item["restored_from_file"] and item["relation"] == "current" and item["produced"] == "calculated"
    assert item["card"]["result"] == first["ui"]["fem"]["result"]


def test_exploratory_is_never_promoted_by_save_restore_or_tampering(first):
    fs = first["ui"]["fem_state"]
    fs["fem_results"][0]["calc_mode"] = "confirmed"                            # 화면이 계산 방식을 바꿔 보내도
    fs["fem_results"][0]["calc_mode_label"] = "조건 확정 후 계산"
    sv = session.save(_state(fs))
    for _ in range(2):                                                         # 저장→복원→다시 저장을 거쳐도
        body = session.load(sv["id"])
        item = body["state"]["restore_check"]["fem"][0]
        assert item["calc_mode"] == "exploratory" and "탐색" in item["kind_label"]
        sv = session.save(body["state"], sv["id"], body["revision"])
    assert item["card"]["status"]["계산 성공"].startswith("탐색 계산 성공")


def test_missing_and_tampered_artifacts_are_reported_not_hidden(first):
    ptr = first["ui"]["fem_state"]["fem_results"][0]
    sv = session.save(_state(first["ui"]["fem_state"]))
    path = fem_store.results_dir() / f"{ptr['run_id']}.json"
    path.write_bytes(path.read_bytes() + b" ")
    item = session.load(sv["id"])["state"]["restore_check"]["fem"][0]
    assert item["file_status"] == "hash_mismatch" and "card" not in item and not item["restored_from_file"]
    path.unlink()
    item = session.load(sv["id"])["state"]["restore_check"]["fem"][0]
    assert item["file_status"] == "missing" and "card" not in item and item["can_recompute"] is True     # 재계산은 사용자가 고른다(자동으로 하지 않는다)


def test_condition_change_marks_previous_result_and_geometry_change_marks_previous_shape(first):
    second = chat.handle("구멍 판 응력 해석해줘 4000 N 제안 조건으로 탐색 계산", {**HEAT, "fem_saved": first["ui"]["fem_state"]["fem_saved"], "fem_results": first["ui"]["fem_state"]["fem_results"]})
    cls = second["ui"]["fem_results"]
    assert [c["relation"] for c in cls] == ["current", "prev_conditions"] and cls[1]["relation_label"] == "이전 조건의 결과"
    assert cls[0]["confirmed_record"]["conditions"]["load_value"] == 4000.0 and cls[1]["confirmed_record"]["conditions"]["load_value"] == 8000.0
    fs = second["ui"]["fem_state"]
    moved = chat.handle("지름 6mm 구멍을 x=30 y=30에 추가해줘", {**HEAT, "fem_saved": fs["fem_saved"], "fem_pending": None, "fem_results": fs["fem_results"]})
    assert len(moved["holes"]) == 2
    assert all(c["relation"] == "prev_geometry" and c["can_recompute"] is False for c in moved["ui"]["fem_results"])


def test_recompute_is_separate_new_run_keeps_mode_and_old_result(first):
    fs = first["ui"]["fem_state"]
    old = fs["fem_results"][0]
    old_bytes = (fem_store.results_dir() / f"{old['run_id']}.json").read_bytes()
    new = fem_store.recompute(old, "heat", HEAT["params"], [HOLE], [])
    assert new["run_id"] != old["run_id"] and new["produced"] == "recomputed" and new["recomputed_from"] == old["run_id"]
    assert new["calc_mode"] == "exploratory" and new["condition_set"] == old["condition_set"]
    assert (fem_store.results_dir() / f"{old['run_id']}.json").read_bytes() == old_bytes          # 이전 결과 파일은 그대로
    with pytest.raises(ValueError, match="형상 버전"):
        fem_store.recompute(old, "heat", HEAT["params"], [HOLE, {"d": 6, "x": 30, "y": 30}], [])
    bad = dict(old, condition_set={**old["condition_set"], "status": "ready_confirmed"})          # 조건 묶음을 바꿔 확정으로 만들 수 없다
    with pytest.raises(ValueError, match="조건 묶음"):
        fem_store.recompute(bad, "heat", HEAT["params"], [HOLE], [])


def test_pointer_list_is_capped_and_unknown_keys_dropped(first):
    ptr = first["ui"]["fem_state"]["fem_results"][0]
    junk = [dict(ptr, card={"result": "가짜 본문"}, extra="x") for _ in range(9)]
    out = fem_store.sanitize(junk)
    assert len(out) == fem_store.MAX_POINTERS and all("card" not in p and "extra" not in p for p in out)


def test_analytic_summary_gets_hash_on_save():
    sv = session.save({"kind": "beam", "params": {"beam": {}}, "analytic": {"kind": "beam", "target_id": "beam", "version": "v", "values": {"max_mm": 1.5}, "units": {"max_mm": "mm"}, "x": "버림"}})
    a = session.load(sv["id"])["state"]["analytic"]
    assert len(a["sha256"]) == 64 and "x" not in a


# ------------------------------------------------------------------ HTTP: 재계산 엔드포인트와 서버 프로세스 재시작
def _post(url, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_recompute_endpoint_and_restart_restore(first, tmp_path):
    fs = first["ui"]["fem_state"]
    env = dict(os.environ, CONT_PHYS3D_DATA=str(tmp_path / "data"), CONT_PHYS3D_CAD_ENGINE="gmsh", PYTHONPATH=os.pathsep.join(sys.path))

    def start():
        p = subprocess.Popen([sys.executable, "-m", "cont.view.phys3d.server", "--port", "0", "--cad-engine", "gmsh"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        line = start_line(p)
        assert line.startswith("http://"), line
        return p, line.split()[0]

    p1, url = start()
    try:
        code, sv = _post(url + "/api/session", {"state": _state(fs)})
        assert code == 200
        code, rec = _post(url + "/api/fem/recompute", {"run_id": fs["fem_results"][0]["run_id"], "results": fs["fem_results"], "saved": fs["fem_saved"], "state": {"kind": "heat", "params": HEAT["params"], "holes": [HOLE], "features": []}})
        assert code == 200 and rec["pointer"]["produced"] == "recomputed" and len(rec["results"]) == 2
        assert [c["relation"] for c in rec["classified"]] == ["current", "previous"] and rec["classified"][0]["card"]["result"]
        code, err = _post(url + "/api/fem/recompute", {"run_id": "nope", "results": fs["fem_results"], "state": {}})
        assert code == 404
    finally:
        p1.send_signal(signal.SIGTERM) if os.name != "nt" else p1.terminate()
        p1.wait(timeout=15)
    p2, url2 = start()                                                         # 새 서버 프로세스: 저장된 세션과 결과 산출물만으로 복원
    try:
        with urllib.request.urlopen(f"{url2}/api/session?id={sv['id']}", timeout=60) as r:
            body = json.loads(r.read())
        item = body["state"]["restore_check"]["fem"][0]
        assert item["file_status"] == "ok" and item["card"]["result"] == first["ui"]["fem"]["result"] and item["calc_mode"] == "exploratory"
    finally:
        p2.send_signal(signal.SIGTERM) if os.name != "nt" else p2.terminate()
        p2.wait(timeout=15)


@pytest.mark.skipif(os.name == "nt", reason="Windows는 SIGBREAK/Ctrl+C 경로를 별도로 확인한다")
def test_graceful_shutdown_exit_code_zero_then_restart_restore(first, tmp_path):
    """종료 신호를 받으면 소켓을 닫고 종료 코드 0으로 끝난다(비정상 종료와 구분). 재시작 후 저장본이 그대로 복원된다."""
    fs = first["ui"]["fem_state"]
    env = dict(os.environ, CONT_PHYS3D_DATA=str(tmp_path / "data"), CONT_PHYS3D_CAD_ENGINE="gmsh", PYTHONPATH=os.pathsep.join(sys.path))

    def start():
        p = subprocess.Popen([sys.executable, "-m", "cont.view.phys3d.server", "--port", "0", "--cad-engine", "gmsh"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        line = start_line(p)
        assert line.startswith("http://"), line
        return p, line.split()[0]

    p1, url = start()
    code, sv = _post(url + "/api/session", {"state": _state(fs)})
    assert code == 200
    time.sleep(0.6)                                                            # 계산 직후 0.1초 안의 종료 신호는 아직 기본 동작일 수 있다(서버가 주기적으로 처리기를 다시 건다). 저장이 끝난 뒤의 정상 종료를 확인한다.
    p1.send_signal(signal.SIGTERM)
    rc = p1.wait(timeout=15)
    assert rc == 0, (rc, p1.stdout.read()[-800:])                              # 정상 종료: 종료 코드 0
    p2, url2 = start()
    try:
        with urllib.request.urlopen(f"{url2}/api/session?id={sv['id']}", timeout=60) as r:
            body = json.loads(r.read())
        assert body["state"]["restore_check"]["fem"][0]["file_status"] == "ok"
    finally:
        time.sleep(0.6)
        p2.send_signal(signal.SIGTERM)
        assert p2.wait(timeout=15) == 0

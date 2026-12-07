"""FEM 구멍 판 결과의 격자·결과 필드(변위·응력 배열) 저장: 산출물에 해시와 함께 두고, 복원 때 무결성 검사·불러오기가 되는지,
복원 구간 계산이 0인지 끝에서 끝까지 확인한다. 3D에 입히는 코드는 없으므로 화면 표시는 '미연결'로 명시한다(새 렌더러 없음).
Gmsh·scikit-fem이 없으면 건너뛴다."""
from __future__ import annotations

import base64
import copy
import json
import os
import signal
import subprocess
import sys
import urllib.request

import pytest
from srvstart import start_line

from cont.view.phys3d import cadgmsh, fem_store, femplate as fp, runlog

np = pytest.importorskip("numpy")
_NEED = pytest.mark.skipif(not (fp.available() and cadgmsh.available()) and os.environ.get("CONT_REQUIRE_GMSH") != "1", reason="gmsh/scikit-fem 없음")
HOLE = {"d": 20, "x": 100, "y": 50}
HEAT = {"kind": "heat", "params": {"lx": 200, "ly": 100, "thickness": 4, "t_init": 200, "t_edge": 20, "duration": 60, "nx": 31, "material": "steel"}, "holes": [HOLE]}


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CONT_PHYS3D_CAD_ENGINE", "gmsh")
    runlog.LOG.clear()


def _run():
    from cont.view.phys3d import cadjob, chat
    cadjob._DESC.clear()
    out = chat.handle("구멍 판 응력 해석해줘 8000 N 제안 조건으로 탐색 계산", HEAT)
    return out, out["ui"]["fem_state"]["fem_results"][0]


@_NEED
def test_artifact_stores_mesh_and_fields_with_hash_and_loads_back():
    out, ptr = _run()
    st, b = fem_store.read(ptr)
    assert st == "ok" and b["schema"] == fem_store.SCHEMA and "mesh" in b and "fields" in b
    fs, d = fem_store.load_fields(b)
    assert fs == "ok"
    nv = d["nodes_mm"].shape[0]
    assert d["tets"].shape[1] == 4 and d["tets"].max() < nv and d["displacement_mm"].shape == (nv, 3) and d["von_mises_MPa"].shape == (nv,) and d["principal_MPa"].shape == (nv, 3)
    assert d["tets"].shape[0] == b["solver"]["mesh"]["tets"]                                  # 격자 요소 수가 계산기 정보와 같다
    assert np.isfinite(d["displacement_mm"]).all() and np.isfinite(d["von_mises_MPa"]).all()
    xs = d["nodes_mm"][:, 0]                                                                   # x 방향 인장: 고정 반대쪽 끝이 +x로 더 많이 늘어난다
    assert d["displacement_mm"][xs.argmax(), 0] > d["displacement_mm"][xs.argmin(), 0]
    assert d["von_mises_MPa"].max() > 0 and set(d["boundary_refs"]) and len(d["boundary_tris"]) == len(d["boundary_tri_ref_index"])
    rel = fem_store.classify([ptr], b["cad_version"], None, include_cards=True)[0]
    assert rel["file_status"] == "ok" and rel["fields"]["status"] == "ok" and rel["fields"]["nodes"] == nv and rel["fields"]["tets"] == int(d["tets"].shape[0])
    assert "표시하지 않습니다" in rel["fields"]["display"]                                      # 화면 표시는 연결돼 있지 않다고 그대로 알린다
    assert "nodes_mm" not in json.dumps(rel)                                                  # 분류 응답에는 배열을 싣지 않는다


@_NEED
def test_tampered_or_legacy_artifacts_are_not_used():
    out, ptr = _run()
    p = fem_store.results_dir() / f"{ptr['run_id']}.json"
    raw = p.read_bytes()
    good = json.loads(raw)
    # 1) 파일 한 글자 변경 → 파일 해시 불일치(필드를 쓰지 않는다)
    p.write_bytes(raw.replace(b'"von_mises_MPa"', b'"von_mises_MPA"', 1) if b'"von_mises_MPa"' in raw else raw + b" ")
    assert fem_store.read(ptr)[0] == "hash_mismatch"
    c = fem_store.classify([ptr], good["cad_version"], None, include_cards=True)[0]
    assert c["file_status"] == "hash_mismatch" and "fields" not in c and "card" not in c
    p.write_bytes(raw)
    assert fem_store.read(ptr)[0] == "ok"
    # 2) 파일 해시는 맞아도(포인터를 새로 만든 경우) 배열 해시가 다르면 integrity_failed
    bad = copy.deepcopy(good)
    spec = bad["fields"]["von_mises_MPa"]
    blob = bytearray(base64.b64decode(spec["b64"]))
    blob[0] ^= 0x01
    spec["b64"] = base64.b64encode(bytes(blob)).decode()
    st, info = fem_store.load_fields(bad)
    assert st == "integrity_failed" and "해시" in info["reason"]
    # 3) 모양이 절점 수와 다르면 integrity_failed
    bad2 = copy.deepcopy(good)
    bad2["fields"]["displacement_mm"] = fem_store._pack(np.zeros((3, 3)), "<f8")
    assert fem_store.load_fields(bad2)[0] == "integrity_failed"
    # 4) 격자·필드가 없는 이전 형식은 '저장 안 됨'(오류가 아님, 값을 지어내지 않는다)
    legacy = {k: v for k, v in good.items() if k not in ("mesh", "fields")}
    st, info = fem_store.load_fields(legacy)
    assert st == "not_stored" and fem_store.fields_status(legacy)["status"] == "not_stored"


@_NEED
@pytest.mark.parametrize("kill", [signal.SIGTERM, getattr(signal, "SIGKILL", signal.SIGTERM)])
def test_restore_after_server_restart_loads_same_fields_with_zero_compute(tmp_path, kill):
    out, ptr0 = _run()
    fs = out["ui"]["fem_state"]
    _, b0 = fem_store.read(ptr0)
    d0 = fem_store.load_fields(b0)[1]
    env = dict(os.environ, CONT_PHYS3D_DATA=str(tmp_path / "data"), CONT_PHYS3D_CAD_ENGINE="gmsh", PYTHONPATH=os.pathsep.join(sys.path))

    def start():
        p = subprocess.Popen([sys.executable, "-m", "cont.view.phys3d.server", "--port", "0", "--cad-engine", "gmsh"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        line = start_line(p)
        assert line.startswith("http://"), line
        return p, line.split()[0]

    def req(url, hdr=None, body=None):
        r = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=dict(hdr or {}, **({"Content-Type": "application/json"} if body is not None else {})), method="POST" if body is not None else "GET")
        with urllib.request.urlopen(r, timeout=60) as resp:
            return json.loads(resp.read())

    state = {"kind": "heat", "params": {"heat": HEAT["params"]}, "holes": [HOLE], "fem": {"saved": fs["fem_saved"], "pending": fs["fem_pending"], "results": fs["fem_results"]}, "view": {"sel_ref": "hole.1.wall", "tab": "field"}}
    p1, url = start()
    try:
        sv = req(url + "/api/session", body={"state": state})
    finally:
        p1.send_signal(kill)
        p1.wait(timeout=20)
    p2, url2 = start()
    try:
        body = req(f"{url2}/api/session?id={sv['id']}", {"X-Exec-Id": "restore-fields"})
        item = body["state"]["restore_check"]["fem"][0]
        assert item["file_status"] == "ok" and item["sha256"] == ptr0["sha256"] and item["result_id"] == ptr0["result_id"]
        assert item["fields"]["status"] == "ok" and item["fields"]["nodes"] == d0["nodes_mm"].shape[0] and item["fields"]["tets"] == d0["tets"].shape[0]
        assert "표시하지 않습니다" in item["fields"]["display"]
        assert req(url2 + "/api/compute_log?exec_id=restore-fields")["count"] == 0                                     # 복원 구간 계산 0
        _, b1 = fem_store.read(item)                                                                                   # 재시작 뒤 같은 산출물에서 다시 읽은 배열이 저장 전과 같다
        d1 = fem_store.load_fields(b1)[1]
        for k in ("nodes_mm", "tets", "displacement_mm", "von_mises_MPa", "principal_MPa"):
            assert np.array_equal(d0[k], d1[k]), k
    finally:
        p2.send_signal(signal.SIGTERM)
        p2.wait(timeout=20)

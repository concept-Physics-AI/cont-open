"""Gmsh CAD 경로: OCP 없이 판·구멍·필렛·STEP 재열기·표시 메시가 같은 솔리드에서 나온다(OCP 전용 시험의 건너뜀과 별개로 보고)."""
import hashlib
import subprocess
import sys
import threading
import time

import pytest
import os
os.environ["CONT_PHYS3D_TEST_HOOKS"] = "1"

from cont.view.phys3d import cad, cadgmsh, cadjob

_REQUIRED = os.environ.get("CONT_REQUIRE_GMSH") == "1"    # 전용 CI 작업에서는 Gmsh가 없어 건너뛰는 것을 실패로 만든다
pytestmark = [] if _REQUIRED else pytest.mark.skipif(not cadgmsh.available(), reason="Gmsh 실행 불가")


def test_gmsh_is_available_when_required():
    if _REQUIRED:
        assert cadgmsh.available(), "CONT_REQUIRE_GMSH=1 인데 Gmsh를 실행할 수 없습니다"


@pytest.fixture(autouse=True)
def gmsh_engine(monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_CAD_ENGINE", "gmsh")
    cadjob._DESC.clear()


DIMS = {"lx": 100, "ly": 60, "thickness": 10}


def test_holes_edit_fillet_step_reopen(tmp_path):
    m = cad.build("plate", DIMS)
    m = cad.add_hole(cad.add_hole(m, 10, 30, 30), 8, 70, 30)
    m2 = cad.edit_hole(m, 1, d=14)
    assert m2.version != m.version and len(m2.holes) == 2
    m3 = cad.add_feature(m2, {"op": "fillet", "edges": ["vert.x0y0", "vert.x1y0", "vert.x0y1", "vert.x1y1"], "r": 6})
    v = cad.validate(m3)
    assert v["valid_solid"] and v["volume_ok"] and v["volume_mm3"] < cad.validate(m2)["volume_mm3"]
    p = cad.export_step(m3, tmp_path / "p.step")
    r = cad.reopen_check(m3, p)
    assert r["matches_model"] and r["solids"] == 1 and r["fillet_ok"] and r["holes_ok"]
    assert sorted(round(h["d"], 3) for h in r["holes_found"] if abs(h["d"] - 12) > 0.01) == [8.0, 14.0]


def test_display_mesh_is_closed_and_names_faces_from_same_solid():
    m = cad.add_hole(cad.build("plate", DIMS), 10, 50, 30)
    mesh = cad.tessellate(m, 0.05, 0.15)
    assert abs(cad.mesh_volume(mesh) - cad.validate(m)["volume_mm3"]) / cad.validate(m)["volume_mm3"] < 1e-3
    assert {f["ref"] for f in mesh["faces"]} >= {"top", "bottom", "edge.x0", "edge.x1", "edge.y0", "edge.y1", "hole.1.wall"}
    assert mesh["version"] == m.version


def test_selection_refs_survive_regeneration_by_geometry_not_face_number():
    m = cad.add_hole(cad.add_hole(cad.build("plate", DIMS), 10, 30, 30), 8, 70, 30)
    before = {f["ref"]: f["id"] for f in cad.tessellate(m)["faces"]}
    n = cad.edit_dimension(m, "thickness", 12)
    after = {f["ref"] for f in cad.tessellate(n)["faces"]}
    assert "hole.1.wall" in after and "hole.2.wall" in after       # 이름은 위치로 다시 붙는다(번호가 달라져도 구멍 1은 구멍 1)
    assert cad.reopen_check(n, cad.export_step(n, "/tmp/_g.step"))["matches_model"]


def test_features_chamfer_pocket_step_roundtrip(tmp_path):
    base = cad.build("plate", DIMS)
    for f in ({"op": "chamfer", "edges": ["top.x0", "top.x1"], "d": 2}, {"op": "pocket", "d": 8, "x": 50, "y": 30, "depth": 4}, {"op": "step", "side": "x0", "width": 15, "height": 3}):
        m = cad.add_feature(base, f)
        assert cad.validate(m)["volume_ok"]
        assert cad.reopen_check(m, cad.export_step(m, tmp_path / "f.step"))["matches_model"], f["op"]


def test_rejections_keep_last_valid_model():
    m = cad.add_hole(cad.build("plate", DIMS), 10, 30, 30)
    for bad in (lambda: cad.add_feature(m, {"op": "fillet", "edges": ["top.x0"], "r": 40}), lambda: cad.add_hole(m, 10, 2, 2), lambda: cad.edit_hole(m, 5, d=3)):
        with pytest.raises(cad.CadError):
            bad()
    assert cad.validate(m)["volume_ok"]


def test_process_job_records_engine_and_matches_inproc():
    spec = {"kind": "plate", "dims": DIMS, "holes": [{"d": 10, "x": 30, "y": 30}], "features": [], "mesh": "standard", "step": True}
    r = cadjob.run(spec)
    assert r["computed_on"]["where"] == "local-process" and r["computed_on"]["engine"]["name"] == "gmsh" and r["computed_on"]["engine"]["version"]
    assert r["version"] == r["mesh"]["version"] == r["step"]["version"] and r["step"]["reopen"]["matches_model"]
    import base64
    assert hashlib.sha256(base64.b64decode(r["step"]["b64"])).hexdigest() == r["step"]["sha256"]
    assert r["computed_on"]["pid"] != __import__("os").getpid()


def test_process_cancel_kills_only_that_process_and_next_job_succeeds():
    spec = {"kind": "plate", "dims": DIMS, "holes": [], "features": [], "mesh": "low", "step": False, "_test_sleep_s": 60}
    bystander = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(120)"])
    try:
        t0 = time.monotonic()
        with pytest.raises(cadjob.Canceled) as ei:
            cadjob.run_process(spec, None, lambda: time.monotonic() - t0 > 1.5)
        pids = [x for x in ei.value.process["pids"] if x]
        time.sleep(0.5)
        assert all(not cadjob.pid_alive(x) for x in pids), pids               # 이 작업의 프로세스(트리)가 실제로 끝났다
        assert bystander.poll() is None                                       # 다른 Python 프로세스는 그대로
        ok = cadjob.run_process({**spec, "_test_sleep_s": 0, "step": True})   # 다음 작업이 정상 실행된다
        assert ok["step"]["reopen"]["matches_model"] and "result_received" in ok["process"]["phases"]
    finally:
        bystander.kill()


def test_process_timeout_kills_hung_job_and_keeps_last_valid_shape():
    m = cad.add_hole(cad.build("plate", DIMS), 10, 30, 30)
    v0 = m.version
    spec = {"kind": "plate", "dims": DIMS, "holes": [], "features": [], "mesh": "low", "step": False, "_test_sleep_s": 60}
    t0 = time.monotonic()
    with pytest.raises(cadjob.CadWorkerError) as ei:
        cadjob.run_process(spec, None, None, timeout_s=2.0)
    assert time.monotonic() - t0 < 15 and ei.value.process["ended"] == "timeout"
    time.sleep(0.5)
    assert all(not cadjob.pid_alive(x) for x in ei.value.process["pids"] if x)
    assert m.version == v0 and cad.validate(m)["volume_ok"]                    # 마지막 유효 형상 보존
    assert cadjob.run_process({**spec, "_test_sleep_s": 0})["process"]["phases"]["exited"] >= 0


def test_process_error_is_cad_error():
    with pytest.raises(cad.CadError):
        cadjob.run({"kind": "plate", "dims": DIMS, "holes": [{"d": 10, "x": 1, "y": 1}], "features": []})


def test_mesh_is_topologically_closed_and_detects_defects():
    m = cad.add_feature(cad.add_hole(cad.add_hole(cad.build("plate", DIMS), 10, 30, 30), 8, 70, 30), {"op": "fillet", "edges": ["vert.x0y0", "vert.x1y0", "vert.x0y1", "vert.x1y1"], "r": 6})
    for q in ("low", "standard", "high"):
        t = cad.mesh_topology(cad.tessellate(m, *cad.QUALITY[q]))
        assert t["closed"] and t["boundary_edges"] == 0 and t["nonmanifold_edges"] == 0 and t["orientation_conflicts"] == 0 and t["euler"] == -2, (q, t)   # 구멍 둘 = 종수 2
    bad = cad.tessellate(m, *cad.QUALITY["low"])
    bad["faces"][0]["idx"] = bad["faces"][0]["idx"][3:]
    assert cad.mesh_topology(bad)["boundary_edges"] > 0
    flip = cad.tessellate(m, *cad.QUALITY["low"])
    i = flip["faces"][0]["idx"]
    i[0], i[1] = i[1], i[0]
    assert cad.mesh_topology(flip)["orientation_conflicts"] > 0


def test_fillet_reopen_checks_each_edge_position_and_count(tmp_path):
    m = cad.add_feature(cad.build("plate", DIMS), {"op": "fillet", "edges": ["vert.x0y0", "vert.x1y1"], "r": 6})
    r = cad.reopen_check(m, cad.export_step(m, tmp_path / "a.step"))
    assert r["fillet_ok"] and [d["edge"] for d in r["fillet_detail"]] == ["vert.x0y0", "vert.x1y1"] and r["fillet_unexpected"] == 0
    other = cad.add_feature(cad.build("plate", DIMS), {"op": "fillet", "edges": ["vert.x1y0", "vert.x0y1"], "r": 6})       # 같은 반지름·같은 개수, 위치만 다른 STEP
    assert not cad.reopen_check(m, cad.export_step(other, tmp_path / "b.step"))["fillet_ok"]
    three = cad.add_feature(cad.build("plate", DIMS), {"op": "fillet", "edges": ["vert.x0y0", "vert.x1y1", "vert.x1y0"], "r": 6})   # 개수가 다른 STEP
    assert not cad.reopen_check(m, cad.export_step(three, tmp_path / "c.step"))["fillet_ok"]


def _wall_center_radius(mesh, ref):
    f = next(f for f in mesh["faces"] if f["ref"] == ref)
    P = f["pos"]
    pts = [(P[i], P[i + 2]) for i in range(0, len(P), 3)]                       # 화면 X=길이, Z=폭
    xs, zs = [p[0] for p in pts], [p[1] for p in pts]
    cx, cz = (min(xs) + max(xs)) / 2, (min(zs) + max(zs)) / 2                   # 원통 벽의 외접 사각형 중심(정점이 균일하지 않아도 정확)
    return cx, cz, ((max(xs) - min(xs)) + (max(zs) - min(zs))) / 4


def test_face_refs_point_at_the_same_hole_after_dimension_edit_and_fail_loud_when_gone():
    m = cad.add_hole(cad.add_hole(cad.build("plate", DIMS), 10, 30, 30), 8, 70, 30)
    for mm in (m, cad.edit_dimension(m, "lx", 120), cad.edit_dimension(cad.edit_hole(m, 2, d=12), "ly", 70)):
        mesh = cad.tessellate(mm, 0.05, 0.15)
        for i, h in enumerate(mm.holes, 1):
            cx, cz, r = _wall_center_radius(mesh, f"hole.{i}.wall")
            assert abs(cx - h["x"]) < 0.05 and abs(cz - h["y"]) < 0.05 and abs(r - h["d"] / 2) < 0.05, (i, h, (cx, cz, r))   # 이름이 아니라 실제 위치·반지름이 같은 구멍
    with pytest.raises(cad.CadError):
        cad.edit_dimension(m, "lx", 52)                                         # 구멍 2가 판 밖으로 나가면 조용히 옮기지 않고 거절
    assert cad.tessellate(m, 0.2, 0.35)["version"] == m.version                  # 기존 형상은 그대로


def test_gmsh_path_does_not_import_ocp():
    code = ("import os,sys;os.environ['CONT_PHYS3D_CAD_ENGINE']='gmsh';from cont.view.phys3d import cad,cadjob;"
            "r=cadjob.run_spec({'kind':'plate','dims':{'lx':100,'ly':60,'thickness':10},'holes':[{'d':10,'x':30,'y':30}],'features':[],'mesh':'low','step':True});"
            "print('OCP_LOADED' if any(m=='OCP' or m.startswith('OCP.') for m in sys.modules) else 'OCP_NOT_LOADED', r['step']['reopen']['matches_model'])")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert "OCP_NOT_LOADED True" in out.stdout, out.stdout + out.stderr[-300:]


def test_engine_status_distinguishes_states(monkeypatch):
    assert cad.engine_status("gmsh")["state"] == "ready"
    monkeypatch.setenv("CONT_PHYS3D_NO_OCP", "1")
    assert cad.engine_status("ocp")["state"] == "blocked"
    monkeypatch.setenv("CONT_PHYS3D_CAD_ENGINE", "bogus")
    with pytest.raises(cad.CadError):
        cad.engine()


def test_session_records_shape_version_engine_and_detects_mismatch(tmp_path, monkeypatch):
    from cont.view.phys3d import session
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    st = {"kind": "heat", "params": {"heat": {"lx": 100, "ly": 60, "thickness": 10}}, "holes": [{"d": 10, "x": 30, "y": 30}, {"d": 12, "x": 70, "y": 30}], "features": [], "history": [{"op": "edit_hole"}], "view": {"sel_ref": "hole.2.wall"}}
    sid = session.save(st)["id"]
    got = session.load(sid)["state"]
    rc = got["restore_check"]
    assert got["shape_record"]["engine"]["name"] == "gmsh" and rc["version_match"] is True and rc["selection"] == "유효" and got["history"] == [{"op": "edit_hole"}]
    got["holes"][1]["d"] = 14                                                 # 파일이 다른 형상으로 바뀌었다면 같은 버전이라고 말하지 않는다
    assert session.restore_check(got)["version_match"] is False


def _prov(actions_json):
    from types import SimpleNamespace

    class P:
        name, model = "stub", "stub-1"

        def complete(self, messages, **o):
            return SimpleNamespace(text=actions_json)
    return P()


def _plate_state(holes, feats=(), sel=None):
    return {"kind": "heat", "params": {"lx": 100, "ly": 60, "thickness": 10}, "holes": holes, "features": list(feats), "selection": sel}


def test_model_guess_never_overrides_screen_selection_and_ambiguous_target_is_asked():
    from cont.view.phys3d import chat
    holes = [{"d": 10, "x": 30, "y": 30}, {"d": 8, "x": 70, "y": 30}]
    guess2 = _prov('{"physics":{"actions":[{"op":"edit_hole","index":2,"d":12}]}}')
    r = chat.handle("이 구멍 지름을 12mm로 바꿔줘", _plate_state(holes), guess2)       # 선택 없음 + 구멍 둘 → 추측하지 않고 되묻는다
    assert "선택" in r["reply"] and r["holes"][1]["d"] == 8
    r = chat.handle("이 구멍 지름을 12mm로 바꿔줘", _plate_state(holes, sel={"type": "hole", "index": 1}), guess2)   # 선택=구멍 1이면 모델이 2를 말해도 1을 바꾼다
    assert r["holes"][0]["d"] == 12 and r["holes"][1]["d"] == 8


def test_plate_dimension_edit_rebuilds_cad_and_rejects_out_of_plate_without_changing_shape():
    from cont.view.phys3d import chat
    holes = [{"d": 10, "x": 30, "y": 30}, {"d": 8, "x": 70, "y": 30}]
    r = chat.handle("판 길이를 120mm로 늘려줘", _plate_state(holes), _prov('{"physics":{"actions":[{"op":"set","param":"lx","value":120,"unit":"mm"}]}}'))
    assert r["ok"] and r["ui"].get("geometry_changed") and "다시 만들었습니다" in r["reply"] and r["params"]["lx"] == 120
    bad = chat.handle("판 길이를 52mm로 줄여줘", _plate_state(holes), _prov('{"physics":{"actions":[{"op":"set","param":"lx","value":52,"unit":"mm"}]}}'))
    assert bad["ok"] is False and bad["kept_last_valid_shape"] and "유지" in bad["reply"]


def test_lone_fillet_edit_gets_index_one_and_oversized_radius_is_rejected_with_reason():
    from cont.view.phys3d import chat
    holes = [{"d": 10, "x": 30, "y": 30}]
    feats = [{"op": "fillet", "edges": ["vert.x0y0", "vert.x1y0", "vert.x0y1", "vert.x1y1"], "r": 6}]
    r = chat.handle("이 필렛 반지름을 3mm로", _plate_state(holes, feats), _prov('{"physics":{"actions":[{"op":"edit_feature","r":3}]}}'))
    assert r["ok"] and r["features"][0]["r"] == 3
    bad = chat.handle("이 필렛 반지름을 40mm로", _plate_state(holes, feats), _prov('{"physics":{"actions":[{"op":"edit_feature","r":40}]}}'))
    assert bad["ok"] is False and bad["kept_last_valid_shape"] and "범위" in bad["reply"]


def test_gmsh_works_in_a_non_main_thread_like_the_server_request_thread():
    """세션 저장·복원 확인은 서버 요청 스레드에서 CAD를 쓴다. 주 스레드가 아니어도 시작되어야 한다."""
    import threading
    out = {}

    def work():
        try:
            m = cad.add_hole(cad.build("plate", DIMS), 10, 30, 30)
            out["v"] = cad.validate(m)["volume_ok"]
        except Exception as e:                       # noqa: BLE001
            out["e"] = f"{type(e).__name__}: {e}"
    cadgmsh_mod = __import__("cont.view.phys3d.cadgmsh", fromlist=["x"])
    try:
        cadgmsh_mod._gmsh().finalize()               # 새로 시작하는 경로를 재현
    except Exception:
        pass
    t = threading.Thread(target=work)
    t.start()
    t.join(60)
    assert out.get("v") is True, out


def _face_points(mesh, ref):
    import numpy as np
    pts = np.array([p for f in mesh["faces"] if f["ref"] == ref for p in zip(f["pos"][0::3], f["pos"][1::3], f["pos"][2::3])])
    return pts


def test_pocket_faces_closed_mesh_and_refs_after_edits(tmp_path):
    """포켓 바닥·벽 참조가 공통 계약(pocket.N.floor/wall)대로 나오고, 불리언 연산 뒤에도 메시가 닫힌 단일 표면이며 바닥이 위(+Z 바깥)를 본다."""
    from cont.view.phys3d import cad
    m = cad.add_feature(cad.add_hole(cad.build("plate", {"lx": 100, "ly": 60, "thickness": 10}), 8, 25, 30), {"op": "pocket", "d": 12, "x": 70, "y": 30, "depth": 4})
    mesh = cad.tessellate(m)
    refs = {f["ref"] for f in mesh["faces"]}
    assert {"hole.1.wall", "pocket.1.wall", "pocket.1.floor", "top", "bottom"} <= refs
    assert sorted(f["ref"] for f in mesh["faces"]).count("bottom") == 1               # 포켓 바닥이 bottom으로 잘못 분류되지 않는다
    topo = cad.mesh_topology(mesh)
    assert topo["closed"] and topo["orientation_conflicts"] == 0 and topo["euler"] == 0
    floor = next(f for f in mesh["faces"] if f["ref"] == "pocket.1.floor")
    assert sum(floor["nrm"][1::3]) / (len(floor["nrm"]) / 3) > 0.99                    # 화면 Y(위)가 바깥 방향
    # 치수 수정 뒤에도 같은 참조가 새 위치·깊이를 가리킨다
    n = cad.edit_feature(m, 1, d=14, x=65, depth=3)
    mesh2 = cad.tessellate(n)
    assert cad.mesh_topology(mesh2)["closed"]
    wall = _face_points(mesh2, "pocket.1.wall")
    assert abs((wall[:, 0].min() + wall[:, 0].max()) / 2 - 65) < 0.2 and abs((wall[:, 2].min() + wall[:, 2].max()) / 2 - 30) < 0.2 and abs((wall[:, 0].max() - wall[:, 0].min()) / 2 - 7) < 0.2
    fl = _face_points(mesh2, "pocket.1.floor")
    assert abs(fl[:, 1].mean() - 7) < 1e-3                                              # 두께 10 - 깊이 3
    r = cad.reopen_check(n, cad.export_step(n, tmp_path / "pocket.step"))
    assert r["matches_model"] and r["solids"] == 1


def test_pocket_session_roundtrip_restores_same_version(tmp_path, monkeypatch):
    from cont.view.phys3d import cad, session
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    feats = [{"op": "pocket", "d": 12, "x": 70, "y": 30, "depth": 4}]
    st = {"kind": "heat", "params": {"heat": {"lx": 100, "ly": 60, "thickness": 10}}, "holes": [{"d": 8, "x": 25, "y": 30}], "features": feats, "history": [], "view": {"sel_ref": "pocket.1.floor"}}
    sid = session.save(st)["id"]
    got = session.load(sid)["state"]
    expect = cad.add_feature(cad.add_hole(cad.build("plate", {"lx": 100, "ly": 60, "thickness": 10}), 8, 25, 30), feats[0])
    assert got["restore_check"]["version_match"] is True and got["shape_record"]["version"] == expect.version
    assert got["restore_check"]["selection"] == "유효"

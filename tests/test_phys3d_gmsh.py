"""Gmsh CAD 경로: OCP 없이 판·구멍·필렛·STEP 재열기·표시 메시가 같은 솔리드에서 나온다(OCP 전용 시험의 건너뜀과 별개로 보고)."""
import hashlib
import subprocess
import sys
import threading
import time

import pytest

from cont.view.phys3d import cad, cadgmsh, cadjob

pytestmark = pytest.mark.skipif(not cadgmsh.available(), reason="Gmsh 실행 불가")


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


def test_process_cancel_kills_process_and_error_is_cad_error():
    t0 = time.time()
    with pytest.raises(cadjob.Canceled):
        cadjob.run_process({"kind": "plate", "dims": DIMS, "holes": [], "features": [], "mesh": "high", "step": True}, None, lambda: time.time() - t0 > 0.05)
    with pytest.raises(cad.CadError):
        cadjob.run({"kind": "plate", "dims": DIMS, "holes": [{"d": 10, "x": 1, "y": 1}], "features": []})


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

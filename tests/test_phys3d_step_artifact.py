"""STEP 산출물 일치: 확정된 CAD 버전 → STEP 산출물 생성·보관 → 해당 파일 해시 표시 → 같은 파일 다운로드.
같은 산출물 ID는 다시 받아도 같은 바이트·해시, 새로 내보내면 새 산출물, 서버를 다시 시작해도 같은 산출물 ID로 같은 바이트.
머리 시각을 해시 검사에서 빼지 않는다. 파일 해시와 형상 일치는 별도 검증(STEP을 별도 프로세스의 gmsh로 다시 읽어 판 길이·구멍 지름·단위)이다.
테스트 모드(실제 AI·GPU 없음)의 서버 계약 시험이며, 브라우저는 쓰지 않는다."""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import sys
import textwrap
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from cont.view.phys3d import chat, step_store
from cont.view.phys3d.server import make_server

PLATE = {"lx": 100, "ly": 60, "thickness": 10}
H1 = {"d": 10, "x": 50, "y": 30}
TOL_MM, TOL_VOL_REL = 0.01, 1e-4


def _start(data, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(data))
    srv = make_server(0, "step-artifact-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def _get(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=120) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def _post(base, path, body):
    rq = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(rq, timeout=120) as r:
        return r.status, json.loads(r.read())


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    chat._REQ.clear()
    s, base = _start(tmp_path / "data", monkeypatch)
    try:
        yield base
    finally:
        s.shutdown()
        s.server_close()


def _export(holes=(H1,), params=None):
    """채팅의 STEP 저장이 쓰는 입구(_step_check)로 새로 내보낸다."""
    return chat._step_check("heat", dict(params or PLATE), [dict(h) for h in holes], [])


def _reread(raw: bytes, tmp: Path) -> dict:
    f = tmp / "reread.step"
    f.write_bytes(raw)
    code = textwrap.dedent("""
        import json, sys, gmsh
        gmsh.initialize(); gmsh.option.setNumber("General.Terminal", 0); gmsh.model.add("r")
        gmsh.model.occ.importShapes(sys.argv[1]); gmsh.model.occ.synchronize()
        vols = gmsh.model.getEntities(3)
        bbs = [gmsh.model.getBoundingBox(3, t) for _, t in vols]
        bb = [min(b[0] for b in bbs), min(b[1] for b in bbs), min(b[2] for b in bbs), max(b[3] for b in bbs), max(b[4] for b in bbs), max(b[5] for b in bbs)]
        vol = sum(gmsh.model.occ.getMass(3, t) for _, t in vols)
        cyl = []
        for d, t in gmsh.model.getEntities(2):
            if gmsh.model.getType(d, t) == "Cylinder":
                b = gmsh.model.getBoundingBox(2, t)
                cyl.append({"dx": b[3] - b[0], "dy": b[4] - b[1], "cx": (b[0] + b[3]) / 2, "cy": (b[1] + b[4]) / 2})
        print(json.dumps({"n_vol": len(vols), "bbox": bb, "volume": vol, "cyl": cyl}))
    """)
    out = subprocess.run([sys.executable, "-I", "-c", code, str(f)], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-400:]
    r = json.loads(out.stdout.strip().splitlines()[-1])
    r["unit_mm"] = bool(re.search(r"SI_UNIT\(\.MILLI\.,\.METRE\.\)", raw.decode("latin-1")))
    return r


def test_displayed_hash_equals_downloaded_file_hash(srv):
    r = _export()
    assert r["artifact_id"].startswith("step-") and r["url"] == f"/api/cad/step?id={r['artifact_id']}"
    code, raw, hdr = _get(srv, r["url"])
    assert code == 200
    assert hashlib.sha256(raw).hexdigest() == r["sha256"], "화면에 표시한 해시와 받은 파일 해시가 다르다"
    assert hdr["X-Step-Sha256"] == r["sha256"] and hdr["X-Step-Artifact-Id"] == r["artifact_id"]


def test_same_artifact_id_downloads_same_bytes_every_time(srv):
    r = _export()
    got = [_get(srv, r["url"])[1] for _ in range(3)]
    assert got[0] == got[1] == got[2], "같은 산출물 ID를 받을 때마다 바이트가 달라졌다"
    assert hashlib.sha256(got[0]).hexdigest() == r["sha256"]


def test_download_does_not_regenerate_the_file(srv, monkeypatch):
    r = _export()
    from cont.view.phys3d import cadjob

    def boom(*a, **k):
        raise AssertionError("다운로드가 STEP을 다시 만들었다")
    monkeypatch.setattr(cadjob, "run", boom)
    code, raw, _ = _get(srv, r["url"])
    assert code == 200 and hashlib.sha256(raw).hexdigest() == r["sha256"]


def test_new_export_is_a_new_artifact_with_its_own_hash(srv):
    a = _export()
    b = _export()                                             # 같은 형상을 다시 내보내면 머리 시각이 달라 새 파일이다
    if a["sha256"] == b["sha256"]:                            # (같은 초 안에 만들어져 바이트가 같다면 같은 산출물이다. 그 경우에도 ID·해시는 일치해야 한다)
        assert a["artifact_id"] == b["artifact_id"]
    else:
        assert a["artifact_id"] != b["artifact_id"]
    for r in (a, b):
        _, raw, _ = _get(srv, r["url"])
        assert hashlib.sha256(raw).hexdigest() == r["sha256"]
        assert r["artifact_id"] == "step-" + r["sha256"][:20]


def test_artifact_survives_server_restart(tmp_path, monkeypatch):
    chat._REQ.clear()
    s1, b1 = _start(tmp_path / "d", monkeypatch)
    try:
        r = _export()
        _, raw1, _ = _get(b1, r["url"])
    finally:
        s1.shutdown()
        s1.server_close()
    s2, b2 = _start(tmp_path / "d", monkeypatch)                 # 같은 데이터 폴더, 새 서버
    try:
        code, raw2, _ = _get(b2, r["url"])
        assert code == 200 and raw2 == raw1 and hashlib.sha256(raw2).hexdigest() == r["sha256"]
    finally:
        s2.shutdown()
        s2.server_close()


def test_missing_and_tampered_artifacts_are_reported_not_regenerated(srv, tmp_path):
    code, body, _ = _get(srv, "/api/cad/step?id=step-" + "0" * 20)
    assert code == 404 and "없습니다" in json.loads(body)["error"]
    code, body, _ = _get(srv, "/api/cad/step?id=../../x")
    assert code == 404
    r = _export()
    f = step_store.store_dir() / f"{r['artifact_id']}.step"
    f.write_bytes(f.read_bytes() + b" ")                         # 보관 파일을 바꾼다 → 해시 불일치로 내주지 않는다
    code, body, _ = _get(srv, r["url"])
    assert code == 404 and "해시 불일치" in json.loads(body)["error"]


def test_geometry_only_request_makes_new_artifact_with_matching_header_hash(srv):
    qs = "kind=plate&lx=100&ly=60&thickness=10&holes=" + "10:50:30" + "&features=%5B%5D"
    code, raw, hdr = _get(srv, "/api/cad/step?" + qs)
    assert code == 200, raw[:120]
    assert hashlib.sha256(raw).hexdigest() == hdr["X-Step-Sha256"] and hdr["X-Step-Artifact-Id"] == "step-" + hdr["X-Step-Sha256"][:20]
    code2, raw2, _ = _get(srv, f"/api/cad/step?id={hdr['X-Step-Artifact-Id']}")
    assert code2 == 200 and raw2 == raw


def test_file_shape_matches_model_reread_length_diameter_unit(srv, tmp_path):
    r = _export()
    _, raw, _ = _get(srv, r["url"])
    x = _reread(raw, tmp_path)
    assert x["unit_mm"] and x["n_vol"] == 1
    bb = x["bbox"]
    ext = sorted([bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2]], reverse=True)
    for g, w in zip(ext, sorted([PLATE["lx"], PLATE["ly"], PLATE["thickness"]], reverse=True)):
        assert abs(g - w) <= TOL_MM, ("외곽 치수 불일치", ext)
    assert len(x["cyl"]) == 1
    c = x["cyl"][0]
    assert abs(max(c["dx"], c["dy"]) - H1["d"]) <= TOL_MM
    assert abs((c["cx"] - bb[0]) - H1["x"]) <= TOL_MM and abs((c["cy"] - bb[1]) - H1["y"]) <= TOL_MM
    vol = PLATE["lx"] * PLATE["ly"] * PLATE["thickness"] - math.pi * (H1["d"] / 2) ** 2 * PLATE["thickness"]
    assert abs(x["volume"] - vol) / vol <= TOL_VOL_REL

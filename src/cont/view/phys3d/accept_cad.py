"""Gmsh CAD 인수 확인(노트북 실행용): 결과 JSON(UTF-8)과 실행 로그를 분리하고 STEP을 결과 폴더에 보존한다.

사용: CONT_PHYS3D_CAD_ENGINE=gmsh python -m cont.view.phys3d.accept_cad --out <폴더>
엔진이 gmsh가 아니면 시작하지 않는다(OCP로 자동 전환하지 않음).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("CONT_PHYS3D_TEST_HOOKS", "1")


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _git_sha() -> str:
    try:
        root = Path(__file__).resolve().parents[4]
        return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return "unknown"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    real = os.fdopen(os.dup(1), "w", encoding="utf-8")        # 엔진 라이브러리가 1번에 쓰는 글은 로그로 보낸다
    logf = open(out / "accept_cad.log", "w", encoding="utf-8")
    os.dup2(logf.fileno(), 1)
    from cont.view.phys3d import cad, cadjob
    res: dict = {"sha": _git_sha(), "python": platform.python_version(), "host": platform.node(), "started_utc": datetime.now(timezone.utc).isoformat(), "env_engine": os.environ.get("CONT_PHYS3D_CAD_ENGINE"), "steps": []}
    if os.environ.get("CONT_PHYS3D_CAD_ENGINE") != "gmsh":
        res["error"] = "CONT_PHYS3D_CAD_ENGINE=gmsh가 아니라 시작하지 않습니다(OCP로 자동 전환하지 않음)."
        (out / "accept_cad_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        return 2
    res["engine"] = cad.engine_info()
    res["engine_status"] = cad.engine_status()
    if res["engine_status"]["state"] != "ready":
        res["error"] = "Gmsh 준비 상태가 아님: " + json.dumps(res["engine_status"], ensure_ascii=False)
        (out / "accept_cad_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        return 2
    st: dict = {}

    def step(name, fn):
        t = time.monotonic()
        try:
            r = fn() or {}
            res["steps"].append({"step": name, "ok": bool(r.pop("_ok", True)), "ms": int((time.monotonic() - t) * 1000), **r})
        except Exception as e:
            res["steps"].append({"step": name, "ok": False, "ms": int((time.monotonic() - t) * 1000), "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-500:]})

    D = {"lx": 100, "ly": 60, "thickness": 10}

    def s1():
        st["m"] = cad.build("plate", D)
        v = cad.validate(st["m"])
        return {"version": st["m"].version, "volume": v["volume_mm3"], "_ok": v["valid_solid"] and v["volume_ok"], "validity_basis": v.get("validity_basis")}

    def s2():
        st["m"] = cad.add_hole(cad.add_hole(st["m"], 10, 30, 30), 8, 70, 30)
        return {"version": st["m"].version, "holes": len(st["m"].holes), "_ok": len(st["m"].holes) == 2 and cad.validate(st["m"])["volume_ok"]}

    def s3():
        b = st["m"].version
        st["m"] = cad.edit_hole(st["m"], 2, d=12)
        return {"version_before": b, "version_after": st["m"].version, "holes": st["m"].holes, "_ok": st["m"].version != b and st["m"].holes[1]["d"] == 12 and cad.validate(st["m"])["volume_ok"]}

    def s4():
        st["m"] = cad.add_feature(st["m"], {"op": "fillet", "edges": ["vert.x0y0", "vert.x1y0", "vert.x0y1", "vert.x1y1"], "r": 6})
        v = cad.validate(st["m"])
        return {"version": st["m"].version, "_ok": v["valid_solid"] and v["volume_ok"]}

    def s5():
        p = out / "part_holes_fillet.step"
        cad.export_step(st["m"], p)
        r = cad.reopen_check(st["m"], p)
        st["step"] = p
        return {"file": p.name, "bytes": p.stat().st_size, "sha256": _sha(p), "reopen": r, "_ok": r["matches_model"] and r["fillet_ok"] and r["fillet_unexpected"] == 0}

    def s6():
        o = {}
        ok = True
        sv = cad.validate(st["m"])["volume_mm3"]
        for q, (l, ang) in cad.QUALITY.items():
            t = time.monotonic()
            mesh = cad.tessellate(st["m"], l, ang)
            tp = cad.mesh_topology(mesh)
            rel = abs(cad.mesh_volume(mesh) - sv) / sv
            o[q] = {"triangles": tp["triangles"], "ms": int((time.monotonic() - t) * 1000), "mesh_vs_solid_rel": rel, "topology": tp, "refs": sorted({f["ref"] for f in mesh["faces"]})}
            ok = ok and tp["closed"] and tp["euler"] == -2 and rel < 1e-3
        return {"qualities": o, "_ok": ok, "closed_basis": "정점 대응(1e-3 mm) 뒤 경계·비다양체·방향 충돌·퇴화 삼각형·오일러 지표(구멍 둘=종수 2)"}

    def s7():
        o = {}
        for n, f in (("chamfer", {"op": "chamfer", "edges": ["top.x0", "top.x1"], "d": 2}), ("pocket", {"op": "pocket", "d": 8, "x": 50, "y": 30, "depth": 4}), ("step", {"op": "step", "side": "x0", "width": 15, "height": 3})):
            m = cad.add_feature(cad.build("plate", D), f)
            p = out / f"feature_{n}.step"
            cad.export_step(m, p)
            r = cad.reopen_check(m, p)
            o[n + "_op"] = {"volume_ok": cad.validate(m)["volume_ok"], "reopen_matches": r["matches_model"], "sha256": _sha(p)}
        return {**o, "_ok": all(v["volume_ok"] and v["reopen_matches"] for v in o.values())}

    def s8():
        rej = {}
        for k, f in (("fillet 40mm", lambda: cad.add_feature(st["m"], {"op": "fillet", "edges": ["top.x0"], "r": 40})), ("hole near edge", lambda: cad.add_hole(st["m"], 10, 2, 2))):
            try:
                f()
                rej[k] = "거절되지 않음"
            except cad.CadError as e:
                rej[k] = str(e)[:120]
        return {"rejections": rej, "kept_version": st["m"].version, "_ok": all(not v.startswith("거절되지") for v in rej.values())}

    def s9():                                                      # 면 참조가 실제로 같은 구멍을 가리키는가(판 치수·지름 수정 뒤)
        base = cad.add_hole(cad.add_hole(cad.build("plate", D), 10, 30, 30), 8, 70, 30)
        rows = []
        for tag, mm in (("원본", base), ("길이120", cad.edit_dimension(base, "lx", 120)), ("구멍2 지름12+폭70", cad.edit_dimension(cad.edit_hole(base, 2, d=12), "ly", 70))):
            mesh = cad.tessellate(mm, 0.05, 0.15)
            for i, h in enumerate(mm.holes, 1):
                P = next(f for f in mesh["faces"] if f["ref"] == f"hole.{i}.wall")["pos"]
                xs, zs = P[0::3], P[2::3]
                cx, cz, r = (min(xs) + max(xs)) / 2, (min(zs) + max(zs)) / 2, ((max(xs) - min(xs)) + (max(zs) - min(zs))) / 4
                rows.append({"case": tag, "hole": i, "model": [h["x"], h["y"], h["d"] / 2], "wall": [round(cx, 3), round(cz, 3), round(r, 3)], "same": abs(cx - h["x"]) < 0.05 and abs(cz - h["y"]) < 0.05 and abs(r - h["d"] / 2) < 0.05})
        try:
            cad.edit_dimension(base, "lx", 52)
            lost = "거절되지 않음"
        except cad.CadError as e:
            lost = str(e)[:100]
        return {"rows": rows, "hole_out_of_plate": lost, "_ok": all(r["same"] for r in rows) and not lost.startswith("거절되지")}

    def s10():                                                     # 멈춘 작업: 제한 시간 후 그 프로세스만 끝나고, 다음 작업이 성공
        import subprocess as sp
        by = sp.Popen([sys.executable, "-c", "import time;time.sleep(120)"])
        try:
            spec = {"kind": "plate", "dims": D, "holes": [], "features": [], "mesh": "low", "step": False, "_test_sleep_s": 60}
            t = time.monotonic()
            try:
                cadjob.run_process(spec, None, None, timeout_s=3.0)
                return {"_ok": False, "error": "제한 시간에 끝나지 않음"}
            except cadjob.CadWorkerError as e:
                pr = e.process
            time.sleep(0.8)
            dead = {str(x): (not cadjob.pid_alive(x)) for x in pr["pids"] if x}
            nxt = cadjob.run_process({**spec, "_test_sleep_s": 0, "step": True})
            return {"elapsed_s": round(time.monotonic() - t, 2), "phases": pr["phases"], "pids_dead": dead, "bystander_alive": by.poll() is None, "next_job_ok": nxt["step"]["reopen"]["matches_model"], "next_job_phases": nxt["process"]["phases"],
                    "_ok": all(dead.values()) and by.poll() is None and nxt["step"]["reopen"]["matches_model"]}
        finally:
            by.kill()

    def s11():                                                     # 취소: 취소 후 프로세스 종료·다음 작업 성공
        import subprocess as sp
        by = sp.Popen([sys.executable, "-c", "import time;time.sleep(120)"])
        try:
            spec = {"kind": "plate", "dims": D, "holes": [], "features": [], "mesh": "low", "step": False, "_test_sleep_s": 60}
            t0 = time.monotonic()
            try:
                cadjob.run_process(spec, None, lambda: time.monotonic() - t0 > 1.5)
                return {"_ok": False, "error": "취소되지 않음"}
            except cadjob.Canceled as e:
                pr = e.process
            time.sleep(0.8)
            dead = {str(x): (not cadjob.pid_alive(x)) for x in pr["pids"] if x}
            nxt = cadjob.run_process({**spec, "_test_sleep_s": 0})
            return {"pids_dead": dead, "bystander_alive": by.poll() is None, "next_job_ok": bool(nxt.get("version")), "_ok": all(dead.values()) and by.poll() is None and bool(nxt.get("version"))}
        finally:
            by.kill()

    def s12():
        """포켓 생성 → 면 참조(hole.N.wall·pocket.N.wall·pocket.N.floor) → 치수 수정 → STEP 재열기 → 세션 저장·복원(같은 형상 버전)."""
        import numpy as np
        from cont.view.phys3d import session
        pts = lambda mesh, ref: np.array([q for f in mesh["faces"] if f["ref"] == ref for q in zip(f["pos"][0::3], f["pos"][1::3], f["pos"][2::3])])
        m = cad.add_feature(cad.add_hole(cad.build("plate", D), 8, 25, 30), {"op": "pocket", "d": 12, "x": 70, "y": 30, "depth": 4})
        mesh = cad.tessellate(m)
        refs = {f["ref"] for f in mesh["faces"]}
        topo = cad.mesh_topology(mesh)
        n = cad.edit_feature(m, 1, d=14, x=65, depth=3)
        mesh2 = cad.tessellate(n)
        w, fl = pts(mesh2, "pocket.1.wall"), pts(mesh2, "pocket.1.floor")
        wall_ok = abs((w[:, 0].min() + w[:, 0].max()) / 2 - 65) < 0.2 and abs((w[:, 0].max() - w[:, 0].min()) / 2 - 7) < 0.2 and abs(fl[:, 1].mean() - 7) < 1e-3
        reopen = cad.reopen_check(n, cad.export_step(n, out / "pocket_edit.step"))
        os.environ["CONT_PHYS3D_DATA"] = str(out / "pocket_session_data")
        state = {"kind": "heat", "params": {"heat": dict(D)}, "holes": n.holes, "features": n.features, "history": [], "view": {"sel_ref": "pocket.1.floor"}}
        got = session.load(session.save(state)["id"])["state"]
        rc = got["restore_check"]
        ok = {"refs": {"hole.1.wall", "pocket.1.wall", "pocket.1.floor"} <= refs and sorted(f["ref"] for f in mesh["faces"]).count("bottom") == 1, "closed": bool(topo["closed"]) and topo["orientation_conflicts"] == 0, "after_edit_refs": bool(wall_ok), "step": bool(reopen["matches_model"]), "session": rc["version_match"] is True and rc["selection"] == "유효" and got["shape_record"]["version"] == n.version}
        return {"checks": ok, "version_before": m.version, "version_after": n.version, "topology": topo, "_ok": all(ok.values())}

    for n, f in (("1 판 생성", s1), ("2 구멍 두 개", s2), ("3 구멍2 지름 12", s3), ("4 필렛 4모서리", s4), ("5 STEP 저장·재열기·필렛 개수/위치", s5), ("6 표시 메시 3단계·닫힘 검사", s6), ("7 모따기·포켓·단차", s7), ("8 거절", s8), ("9 면 참조 실제 대상", s9), ("10 멈춘 작업 제한 시간", s10), ("11 취소", s11), ("12 포켓 면 참조·수정·STEP·세션 복원", s12)):
        step(n, f)
    res["all_ok"] = all(s["ok"] for s in res["steps"])
    res["finished_utc"] = datetime.now(timezone.utc).isoformat()
    res["artifacts"] = {p.name: {"bytes": p.stat().st_size, "sha256": _sha(p)} for p in sorted(out.glob("*.step"))}
    res["validity_scope"] = "단일 솔리드·양의 부피·부피 일치(BRepCheck와 동등하지 않음), STEP 재열기 대조, 표시 메시 위상 닫힘"
    txt = json.dumps(res, ensure_ascii=False, indent=1)
    (out / "accept_cad_result.json").write_text(txt, encoding="utf-8")
    real.write(txt + "\n")
    real.flush()
    return 0 if res["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

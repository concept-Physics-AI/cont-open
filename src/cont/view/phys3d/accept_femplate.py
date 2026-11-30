"""구멍 판 FEM 인수 실행기: 같은 CAD 버전에서 평형·기준 비교·격자 수렴(기본 4단계)·면 참조 재생성·표시 메시 매핑·근거 카드를 한 번에 만들어 JSON으로 남긴다.

    python -m cont.view.phys3d.accept_femplate --out <폴더> [--levels 4]

실제 실행 환경(Gmsh·scikit-fem 버전, 계산 시간)이 결과에 기록된다. 허용 오차는 정하지 않았으므로 판정 없이 편차만 기록한다.
현실(실측) 검증은 하지 않는다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sys
import time
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--levels", type=int, default=4)
    ap.add_argument("--force", type=float, default=10000.0)
    a = ap.parse_args(argv)
    os.environ["CONT_PHYS3D_CAD_ENGINE"] = "gmsh"
    from cont.view.phys3d import cad, femplate as fp
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    t_start = time.time()
    dims = {"lx": 200.0, "ly": 100.0, "thickness": 4.0}
    hole = {"d": 20.0, "x": 100.0, "y": 50.0}
    P = a.force
    mat = fp.PlateMaterial("시험 입력 재료", 200000.0, 0.3, "시험용 입력값(사용자 확정 아님, 인증서 없음)", False)
    log: list[str] = []

    def say(s: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {s}"
        log.append(line)
        print(line, flush=True)

    env = {"python": sys.version.split()[0], "platform": platform.platform(), "tools": fp.available() and __import__("cont.view.phys3d.fem", fromlist=["x"]).tool_versions()}
    say(f"환경 {env}")
    plain = cad.build("plate", dims)
    plate = cad.build("plate", dims, [hole])
    results: dict = {"env": env, "cad_version_hole_plate": plate.version, "cad_version_plain_plate": plain.version, "force_N": P, "dims": dims, "hole": hole}

    # 1) 구멍 없는 판 균일 인장 해석해
    r0 = fp.solve_plate(fp.tension_request(plain, mat, P, 12.0, 12.0, 15.0))
    ref0 = fp.uniform_tension_reference(plain, mat, P)
    results["no_hole"] = {"end_ux_mm": fp.end_face_mean_ux(r0), "end_ux_ref_mm": ref0["end_ux_mm"], "end_ux_rel_dev": fp.end_face_mean_ux(r0) / ref0["end_ux_mm"] - 1,
                          "sigma_xx_MPa": fp.band_mean_stress(r0, (0, 0), 0.0, dims["lx"]), "sigma_xx_ref_MPa": ref0["sigma_xx_MPa"], "equilibrium": fp.result_json(r0)["equilibrium"], "tets": r0["mesh"]["tets"]}
    say(f"구멍 없는 판: 끝면 신장 편차 {results['no_hole']['end_ux_rel_dev']:.2e}")

    # 2) 격자 수렴(구멍 판)
    last: dict = {}

    def on_level(row, r):
        last['r'] = r
        say(f"격자 {row['level']}단계 구멍 {row['hole_mm']:g} mm: 사면체 {row['tets']}, 자유도 {row['dofs']}, 후프 {row.get('hoop_90_MPa'):.5g} MPa, 풀이 {row['solve_s']} s")
    conv = fp.convergence_study(plate, mat, P, 10.0, 2.0, levels=a.levels, transition_mm=15.0, band=(150.0, 200.0), on_level=on_level)
    ref = fp.hole_plate_reference(plate, P)
    results["convergence"] = conv
    results["reference"] = ref
    hoops = conv["quantities"]["hoop_90_MPa"]
    results["reference_comparison"] = {"hoop_last_MPa": hoops["values"][-1], "hoop_richardson_MPa": hoops["richardson_extrapolated"], "ref_sigma_max_MPa": ref["sigma_max_ref_MPa"],
                                       "dev_last_rel": hoops["values"][-1] / ref["sigma_max_ref_MPa"] - 1,
                                       "dev_richardson_rel": (hoops["richardson_extrapolated"] / ref["sigma_max_ref_MPa"] - 1) if hoops["richardson_extrapolated"] else None,
                                       "note": "허용 오차 미정 — 편차만 보고. 기준식은 2차 자료 인용(원문 대조 미수행), 평면응력 근사 대비 3D 얇은 판"}
    say(f"후프 응력 마지막 {hoops['values'][-1]:.5g} MPa, 기준식 {ref['sigma_max_ref_MPa']:.5g} MPa, 편차 {100 * results['reference_comparison']['dev_last_rel']:+.2f}%")

    # 3) 가장 세밀한 격자 결과의 평형·카드·표시 메시 매핑
    fine = last['r']                                     # 가장 세밀한 단계의 결과를 그대로 쓴다(다시 풀지 않음)
    results["fine_result"] = fp.result_json(fine)
    card = fp.evidence_card(fine, fp.verification_summary(conv, ref))
    results["evidence_card"] = card
    tess = cad.tessellate(plate)
    mp = fp.map_to_display(fine, tess)
    results["display_mapping"] = {"version": mp["version"], "faces": [{"id": f["id"], "ref": f["ref"], "vertices": len(f["vm"]), "vm_max": max(f["vm"]), "u_max": max(abs(c) for c in f["u"]), "dist_max": max(f["dist"])} for f in mp["faces"]],
                                  "max_nearest_node_distance_mm": mp["max_nearest_node_distance_mm"], "vm_range_MPa": mp["vm_range_MPa"], "mapping": mp["mapping"]}
    say(f"표시 메시 매핑: 면 {len(mp['faces'])}개, 형상 {mp['version']}")

    # 4) 면 참조 → CAD 재생성 → 재연결
    b = fp.bind_refs(plate, ["edge.x0", "edge.x1", "hole.1.wall"])
    m2 = cad.edit_hole(cad.edit_dimension(plate, "lx", 240.0), 1, d=24.0, x=110.0)
    rb = fp.rebind_refs(b, plate, m2)
    r2 = fp.solve_plate(fp.tension_request(m2, mat, P, 10.0, 2.0, 15.0))
    results["rebind"] = {"result": rb, "new_cad_version": m2.version, "solve_cad_version": r2["cad_version"], "equilibrium_residual_rel": r2["equilibrium"]["residual_rel"],
                         "hoop_90_MPa": fp.hole_edge_hoop_stress(r2)["value_MPa"], "reference_applicable": fp.hole_plate_reference(m2, P)["applicable"]}
    unrelated = cad.build("plate", dims, [{"d": 8.0, "x": 40.0, "y": 30.0}])
    results["rebind_lost_case"] = fp.rebind_refs(b, plate, unrelated)
    say(f"재생성 후 참조: 이어짐 {len(rb['resolved'])}, 사라짐 {len(rb['lost'])}")

    results["total_seconds"] = round(time.time() - t_start, 1)
    results["states"] = {"형상 생성": "완료(CAD 버전 연결)", "해석 지원": "구멍 판 선형 탄성 정적", "계산 성공": "성공", "정확도 검증": f"기준식·격자 {a.levels}단계 수렴 편차 기록(판정 아님)", "현실 검증": "미수행"}
    files = {}
    for name, obj in (("accept_femplate_result.json", {k: v for k, v in results.items() if k != "fine_result"}), ("fine_result.json", results["fine_result"]), ("convergence_table.json", conv), ("evidence_card.json", card)):
        pth = out / name
        pth.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
        files[name] = hashlib.sha256(pth.read_bytes()).hexdigest()
    (out / "run.log").write_text("\n".join(log), encoding="utf-8")
    files["run.log"] = hashlib.sha256((out / "run.log").read_bytes()).hexdigest()
    (out / "SHA256SUMS.json").write_text(json.dumps(files, indent=1), encoding="utf-8")
    say("완료 " + json.dumps(files)[:300])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

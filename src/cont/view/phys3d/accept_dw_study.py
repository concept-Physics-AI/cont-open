"""다른 d/W(기본 0.1, 0.3) 기준 비교 실행기. 판정 기준은 docs/femplate_hole_plate.md에 먼저 적은 것(femplate.PREREG_CRITERIA)을 그대로 쓴다.

    python -m cont.view.phys3d.accept_dw_study --out <폴더> [--dw 0.1 0.3] [--levels 4]

M6(기준식 편차)은 판정하지 않는 보조 비교값이며 원문 미대조다. 허용 오차는 정하지 않았다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--dw", type=float, nargs="+", default=[0.1, 0.3])
    ap.add_argument("--levels", type=int, default=4)
    a = ap.parse_args(argv)
    from cont.view.phys3d import femplate as fp
    from cont.view.phys3d.fem import tool_versions
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    mat = fp.PlateMaterial("시험 입력 재료", 200000.0, 0.3, "시험용 입력값(사용자 확정 아님)", False)
    t0 = time.time()

    def on_case(c):
        pr = c["prereg"]
        print(f"[{time.strftime('%H:%M:%S')}] d/W={c['d_over_w']}: 판정 통과={pr['judged_all_pass']} M1={pr['M1_equilibrium']['pass']} M2={pr['M2_end_ux_last_change']['pass']} "
              f"M3={pr['M3_hoop_convergence']['pass']} M5={pr['M5_global_identity']['pass']} 후프={c['convergence']['quantities']['hoop_90_MPa']['values']}", flush=True)
    res = fp.reference_study(a.dw, mat, levels=a.levels, on_case=on_case)
    res["tools"] = tool_versions()
    res["seconds"] = round(time.time() - t0, 1)
    p = out / "dw_study.json"
    p.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    (out / "dw_study.sha256").write_text(hashlib.sha256(p.read_bytes()).hexdigest(), encoding="ascii")
    print("done", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

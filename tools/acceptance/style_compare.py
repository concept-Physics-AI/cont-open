"""ConT 스타일 전후 비교: 같은 모델·seed·해상도·steps로 '스타일 없음'과 '스타일 적용'을 나란히 만든다.

개발 PC에서 실제 SDXL로 돌린다(--generator sdxl). 결과 폴더에 이미지·results.json·compare.html을 쓴다.
한 장의 성공으로 품질 향상을 주장하지 않도록 대상마다 seed를 여러 개 쓴다. 평가(사람 눈)는 이 스크립트가 하지 않는다.
사용: python tools/acceptance/style_compare.py --out <폴더> --generator sdxl [--seeds 1 2 3] [--steps 30] [--size 1024]
"""
from __future__ import annotations

import argparse
import html
import json
import platform
import statistics
import subprocess
import time
from pathlib import Path

from cont_models.generation import ImageRequest, apply_style, get_generator

SUBJECTS = {
    "cup": ("컵 냉각", "a ceramic cup of hot coffee cooling on a table, heat rising from the surface and spreading into the surrounding air"),
    "pipe": ("관의 흐름", "water flowing through a pipe with a narrowing section, flow lines bending around the constriction, cut-away view"),
    "beam": ("보의 굽힘", "a long rectangular beam supported at both ends, bending downward under a load at its center, bending exaggerated for explanation"),
}


def _peak_mb() -> float | None:
    try:
        import torch
        return round(torch.cuda.max_memory_allocated() / 2 ** 20, 1) if torch.cuda.is_available() else None
    except Exception:
        return None


def _reset_peak() -> None:
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
    except Exception:
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--generator", default="fake")
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--steps", type=int, default=None)
    ap.add_argument("--size", type=int, default=1024)
    ap.add_argument("--style", default="cont-clean")
    a = ap.parse_args()
    out = Path(a.out)
    (out / "img").mkdir(parents=True, exist_ok=True)
    gen = get_generator(a.generator)
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        sha = ""
    rows = []
    for key, (label, base) in SUBJECTS.items():
        for seed in a.seeds:
            plain = ImageRequest(prompt=base, seed=seed, width=a.size, height=a.size, steps=a.steps)
            styled, sp = apply_style(plain, a.style)
            for variant, req in (("plain", plain), ("styled", styled)):
                _reset_peak()
                t0 = time.perf_counter()
                res = gen.generate(req)
                wall = time.perf_counter() - t0
                name = f"{key}_s{seed}_{variant}.png"
                (out / "img" / name).write_bytes(res.png)
                rows.append({"subject": key, "label": label, "seed": seed, "variant": variant, "file": f"img/{name}",
                             "sha256": res.sha256, "model": res.model, "weights": res.weights, "real": res.real,
                             "width": res.width, "height": res.height, "steps": res.params.get("steps"), "guidance": res.params.get("guidance"),
                             "prompt": req.prompt, "negative": req.negative_prompt, "style": req.style or None,
                             "style_fingerprint": sp.fingerprint if variant == "styled" else None,
                             "timing": res.params.get("timing"), "wall_s": round(wall, 3), "peak_gpu_mb": _peak_mb()})
                print(f"{key} seed{seed} {variant}: wall {wall:.1f}s timing={res.params.get('timing')} peak={rows[-1]['peak_gpu_mb']}MB", flush=True)
                (out / "results.json").write_text(json.dumps({"rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    warm = [r for r in rows if r["timing"] and not r["timing"]["cold"]]
    summ = {}
    for v in ("plain", "styled"):
        xs = [r["timing"]["infer_s"] for r in warm if r["variant"] == v]
        if xs:
            summ[v] = {"n": len(xs), "infer_median_s": round(statistics.median(xs), 3), "min_s": min(xs), "max_s": max(xs)}
    cold = [r for r in rows if r["timing"] and r["timing"]["cold"]]
    meta = {"sha": sha, "generator": a.generator, "style": a.style, "seeds": a.seeds, "steps": a.steps, "size": a.size,
            "python": platform.python_version(), "cold_runs": [{"file": r["file"], "load_s": r["timing"]["load_s"], "infer_s": r["timing"]["infer_s"]} for r in cold],
            "warm_summary": summ}
    (out / "results.json").write_text(json.dumps({"meta": meta, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    e = html.escape
    cells = []
    for key, (label, _b) in SUBJECTS.items():
        cells.append(f"<h2>{e(label)}</h2>")
        for seed in a.seeds:
            pr = next(r for r in rows if r["subject"] == key and r["seed"] == seed and r["variant"] == "plain")
            st = next(r for r in rows if r["subject"] == key and r["seed"] == seed and r["variant"] == "styled")
            cells.append(f'<div class="pair"><figure><img src="{pr["file"]}"><figcaption>스타일 없음 · seed {seed} · {pr["sha256"][:10]}</figcaption></figure>'
                         f'<figure><img src="{st["file"]}"><figcaption>{e(st["style"] or "")} · seed {seed} · {st["sha256"][:10]}</figcaption></figure></div>')
    page = (f'<!doctype html><meta charset="utf-8"><title>ConT 스타일 전후</title><style>body{{font:14px sans-serif;background:#FAFAF7;color:#182C40;margin:20px}}'
            f'.pair{{display:flex;gap:12px;margin-bottom:14px}}figure{{margin:0;flex:1}}img{{width:100%;border:1px solid #E2E7E7}}figcaption{{font-size:12px;color:#596674}}</style>'
            f'<h1>ConT 스타일 전후 비교</h1><p>실행 SHA {e(sha)} · {e(a.generator)} · steps {a.steps} · {a.size}×{a.size} · 같은 seed 쌍. 설명용 생성 이미지이며 수치·범례는 계산 근거가 아닙니다.</p>{"".join(cells)}')
    (out / "compare.html").write_text(page, encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

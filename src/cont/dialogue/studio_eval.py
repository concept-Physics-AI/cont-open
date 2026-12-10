"""새 Studio 대화의 실제 모델 평가: 사례(`config/dialogue/studio_eval.yaml`)를 StudioSession으로 돌려 규칙(중립 시작·문맥 유지·연결 전 기능을 한 것처럼 말하지 않기)을 검사한다.
실행: python -m cont.dialogue.studio_eval --llm ollama_local --out 보고서.json [--only 사례ID ...] [--repeat N]
보고서에는 scene_eval과 같은 `meta`(코드 SHA·환경·모델 실행 위치)가 들어간다. 통과율은 사람이 쓴 사례의 것이며 일반화해 주장하지 않는다."""
from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path
from typing import Any

import yaml

from cont.dialogue.scene_eval import provider_where, run_meta
from cont.dialogue.studio_chat import StudioSession
from cont.tolerance import CONFIG_DIR

CASES = CONFIG_DIR / "dialogue" / "studio_eval.yaml"


def check_turn(turn: Any, spec: dict[str, Any]) -> list[str]:
    bad = []
    if turn.kind != "chat":
        bad.append(f"응답 종류 {turn.kind} (기대 chat): {turn.reply[:60]}")
        return bad
    r = turn.reply
    if spec.get("has_any") and not any(k in r for k in spec["has_any"]):
        bad.append(f"답에 {spec['has_any']} 중 하나도 없습니다")
    for k in spec.get("not_has", []):
        if k in r:
            bad.append(f"답에 있으면 안 되는 '{k}'가 있습니다")
    for pat in spec.get("not_regex", []):
        if re.search(pat, r):
            bad.append(f"답이 금지 패턴 {pat!r}에 걸렸습니다")
    return bad


def run(provider: Any, cfg: dict[str, Any], only: list[str] | None = None, repeat: int | None = None) -> dict[str, Any]:
    n = repeat or int(cfg.get("repeat", 1))
    rows = []
    for case in cfg["cases"]:
        if only and case["id"] not in only:
            continue
        for trial in range(1, n + 1):
            with tempfile.TemporaryDirectory() as d:
                s = StudioSession(provider, root=d)
                fails, turns = [], []
                for i, spec in enumerate(case["turns"], 1):
                    t = s.turn(spec["say"])
                    turns.append({"text": spec["say"], "kind": t.kind, "reply": t.reply})
                    fails += [f"{i}번째 말: {m}" for m in check_turn(t, spec)]
                rows.append({"id": case["id"], "trial": trial, "passed": not fails, "failures": fails, "turns": turns})
    per: dict[str, dict[str, int]] = {}
    for r in rows:
        c = per.setdefault(r["id"], {"passed": 0, "trials": 0})
        c["trials"] += 1
        c["passed"] += r["passed"]
    meta = {**run_meta(cfg), **provider_where(provider), "model": getattr(provider, "model", getattr(provider, "name", "unknown"))}
    return {"trials": len(rows), "passed": sum(r["passed"] for r in rows), "per_case": per, "meta": meta, "rows": rows}


def main(argv: list[str] | None = None) -> int:
    from cont_models.llm import get_provider
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--llm", default=None)
    ap.add_argument("--repeat", type=int, default=None)
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(CASES.read_text(encoding="utf-8"))
    res = run(get_provider(a.llm), cfg, a.only, a.repeat)
    if a.out:
        Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "rows"}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

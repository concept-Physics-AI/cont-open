"""이전 형상 비교(기존 CAD 인수 시나리오 7단계)의 실제 모델 반복 측정.

여러 표현 × 반복 횟수로 chat.handle을 실제 공급자(cont_models.llm 어댑터)로 호출하고 첫 시도 성공·재시도·확인 질문 전환·실패를 센다.
- 모든 호출을 JSONL로 남긴다(문장·호출 로그의 원문 발췌·파싱 명령·지연·실행 결과). 실패한 문장을 지우지 않는다.
- 평가 문장은 '조정 문장'(수정에 쓴 표현)과 '보류 문장'(수정에 쓰지 않은 표현)으로 나누어 따로 센다.
- 무거운 작업이므로 tools/acceptance/heavy_lock.py run 으로 감싸 실행한다. 이 도구는 서버를 띄우지 않고 응답 처리 함수를 직접 호출한다
  (HTTP 서버는 같은 함수를 부른다). 독립 프로세스에서 실행하며 호출별 메모리 로그를 비운다.
  원문은 chat.CALL_LOG의 길이 제한을 그대로 따르므로 전체 원문 보존 도구는 아니다.
  종료 코드 0은 측정 기록 완료이며 실제 모델 인수 통과를 뜻하지 않는다.

출처: PR #147, 0e5b01b. cf438ea 계약에 맞춰 상태 입력·재시도 집계·순환 로그 수집을 보정했다.

사용: python compare_reliability.py --llm ollama_local --repeats 5 --out <폴더>
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
import os
import statistics
import subprocess
import time
from pathlib import Path

STATE = {"kind": "heat", "params": {"lx": 100, "ly": 60, "thickness": 10},
         "holes": [{"d": 8.0, "x": 25.0, "y": 30.0}], "prev_holes": [{"d": 6.0, "x": 25.0, "y": 30.0}], "features": []}

TUNED = ["이전 형상과 비교해줘", "직전 형상이랑 비교해 줘", "바꾸기 전 모양과 비교해줘", "이전 것과 비교해줘"]
HELD_OUT = ["수정하기 전 모양도 보여줘", "방금 바꾸기 전으로 겹쳐 보여줘", "아까 모양이랑 지금 모양 같이 보고 싶어", "변경 전후를 겹쳐서 볼래",
            "원래 상태랑 비교", "전 단계 형상을 투명하게 올려줘"]
NEGATIVE = ["지름 3mm 구멍을 하나 더 뚫어줘"]   # 비교가 아닌 요청: 비교로 잘못 해석하면 실패


def classify(out: dict, expect_compare: bool, calls: list[dict]) -> dict:
    ui = out.get("ui") or {}
    pend = (out.get("pending") or {}).get("op")
    did = bool(ui.get("compare_geometry"))
    eng = out.get("engine") or {}
    changed_holes = "holes" in out and out["holes"] != STATE["holes"]
    changed_shape = changed_holes or ("features" in out and out["features"] != STATE["features"]) or bool(out.get("changes"))
    if expect_compare:
        verdict = "ok" if did else ("asked_confirmation" if pend == "confirm_candidate" else "failed")
    else:
        verdict = "wrong_compare" if did else "ok"
    if expect_compare and changed_shape:
        verdict = "unexpected_change"
    elif verdict == "ok" and not out.get("ok"):
        verdict = "failed"
    elif verdict == "ok" and (eng.get("mode") != "llm" or eng.get("substituted") or not calls):
        verdict = "not_model"
    return {"verdict": verdict, "mode": eng.get("mode"), "attempts": len(calls), "latency_ms": eng.get("latency_ms"),
            "holes_changed": changed_holes, "shape_changed": changed_shape, "ok_flag": out.get("ok"), "reply": (out.get("reply") or "")[:160],
            "changes": out.get("changes"), "ui": out.get("ui"), "pending": out.get("pending")}


def run_case(chat, provider, phrase: str, expect_compare: bool) -> dict:
    # 전용 CLI 프로세스에서만 사용한다. 200건 순환 버퍼의 길이를 커서로 쓰지 않는다.
    os.environ.setdefault("CONT_PHYS3D_LLM_LOG_BODY", "1")      # 이 전용 시험 도구는 모델 응답 원문(raw)을 결과표에 싣는다. 서버·화면 기본 기록에는 원문이 없다
    chat.CALL_LOG.clear()
    t0 = time.monotonic()
    try:
        out = chat.handle(phrase, deepcopy(STATE), provider)
        row = classify(out, expect_compare, chat.CALL_LOG)
    except Exception as e:
        row = {"verdict": "exception", "error": f"{type(e).__name__}: {e}", "attempts": len(chat.CALL_LOG)}
    row.update({"wall_ms": int((time.monotonic() - t0) * 1000),
                "model_calls": [{k: r.get(k) for k in ("ok", "attempt", "latency_ms", "raw", "actions", "error", "model")} for r in chat.CALL_LOG]})
    return row


def summarize(rows: list[dict]) -> dict:
    counts = {key: sum(r["verdict"] == key for r in rows) for key in
              ("ok", "asked_confirmation", "failed", "wrong_compare", "unexpected_change", "not_model", "exception")}
    lat = [r["wall_ms"] for r in rows]
    return {"n": len(rows), **counts,
            "ok_first_attempt": sum(r["verdict"] == "ok" and r.get("attempts") == 1 for r in rows),
            "ok_after_retry": sum(r["verdict"] == "ok" and r.get("attempts", 0) > 1 for r in rows),
            "holes_changed": sum(bool(r.get("holes_changed")) for r in rows),
            "wall_ms_median": int(statistics.median(lat)) if lat else None, "wall_ms_max": max(lat) if lat else None}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--llm", required=True)
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.repeats < 1:
        ap.error("--repeats는 1 이상이어야 합니다")
    from cont_models.llm import get_provider
    from cont.view.phys3d import chat
    prov = get_provider(a.llm)
    if getattr(prov, "name", "") == "echo":
        ap.error("echo는 실제 모델 반복 평가 공급자가 아닙니다")
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=False)  # 기존 실패 증거를 덮어쓰지 않는다
    rows = []
    sets = [("tuned", TUNED, True), ("held_out", HELD_OUT, True), ("negative", NEGATIVE, False)]
    t_start = time.time()
    with open(out_dir / "calls.jsonl", "w", encoding="utf-8") as f:
        for name, phrases, expect in sets:
            for ph in phrases:
                for i in range(a.repeats):
                    c = run_case(chat, prov, ph, expect)
                    c.update({"set": name, "phrase": ph, "repeat": i})
                    rows.append(c)
                    f.write(json.dumps(c, ensure_ascii=False) + "\n")
                    f.flush()
    try:
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[2], text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        sha = None
    summary = {"code_sha": sha, "provider": a.llm, "model": getattr(prov, "model", ""), "repeats": a.repeats, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(t_start)),
               "wall_s": round(time.time() - t_start, 1), "sets": {}}
    for name, _, _ in sets:
        rs = [r for r in rows if r["set"] == name]
        summary["sets"][name] = summarize(rs)
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

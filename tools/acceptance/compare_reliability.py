"""이전 형상 비교(기존 CAD 인수 시나리오 7단계)의 실제 모델 반복 측정.

여러 표현 × 반복 횟수로 chat.handle을 실제 공급자(cont.llm 어댑터)로 호출하고 첫 시도 성공·재시도·확인 질문 전환·실패를 센다.
- 모든 호출을 JSONL로 남긴다(문장·모델 원문·검증된 명령·지연). 실패한 문장을 지우지 않는다.
- 평가 문장은 '조정 문장'(수정에 쓴 표현)과 '보류 문장'(수정에 쓰지 않은 표현)으로 나누어 따로 센다.
- 무거운 작업이므로 tools/acceptance/heavy_lock.py run 으로 감싸 실행한다. 이 도구는 서버를 띄우지 않고 응답 처리 함수를 직접 호출한다
  (HTTP 서버는 같은 함수를 부른다). 데이터·화면 상태는 변경하지 않는다.

사용: python compare_reliability.py --llm ollama_local --repeats 5 --out <폴더>
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

STATE = {"kind": "heat", "params": {"heat": {"lx": 100, "ly": 60, "thickness": 10}},
         "holes": [{"d": 8.0, "x": 25.0, "y": 30.0}], "prev_holes": [{"d": 6.0, "x": 25.0, "y": 30.0}], "features": []}

TUNED = ["이전 형상과 비교해줘", "직전 형상이랑 비교해 줘", "바꾸기 전 모양과 비교해줘", "이전 것과 비교해줘"]
HELD_OUT = ["수정하기 전 모양도 보여줘", "방금 바꾸기 전으로 겹쳐 보여줘", "아까 모양이랑 지금 모양 같이 보고 싶어", "변경 전후를 겹쳐서 볼래",
            "원래 상태랑 비교", "전 단계 형상을 투명하게 올려줘"]
NEGATIVE = ["지름 3mm 구멍을 하나 더 뚫어줘"]   # 비교가 아닌 요청: 비교로 잘못 해석하면 실패


def classify(out: dict, expect_compare: bool) -> dict:
    ui = out.get("ui") or {}
    pend = (out.get("pending") or {}).get("op")
    did = bool(ui.get("compare_geometry"))
    eng = out.get("engine") or {}
    changed_holes = out.get("holes") != STATE["holes"]
    if expect_compare:
        verdict = "ok" if did else ("asked_confirmation" if pend == "confirm_candidate" else "failed")
    else:
        verdict = "ok" if not did else "wrong_compare"
    return {"verdict": verdict, "mode": eng.get("mode"), "attempts": eng.get("attempts"), "latency_ms": eng.get("latency_ms"),
            "holes_changed": changed_holes, "ok_flag": out.get("ok"), "reply": (out.get("reply") or "")[:160]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--llm", required=True)
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    from cont.llm import get_provider
    from cont.view.phys3d import chat
    prov = get_provider(a.llm)
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    sets = [("tuned", TUNED, True), ("held_out", HELD_OUT, True), ("negative", NEGATIVE, False)]
    t_start = time.time()
    with open(out_dir / "calls.jsonl", "w", encoding="utf-8") as f:
        for name, phrases, expect in sets:
            for ph in phrases:
                for i in range(a.repeats):
                    n0 = len(chat.CALL_LOG)
                    t0 = time.time()
                    try:
                        o = chat.handle(ph, dict(STATE), prov)
                        c = classify(o, expect)
                    except Exception as e:                                   # 실패를 세고 계속한다
                        c = {"verdict": "exception", "error": f"{type(e).__name__}: {e}"}
                    c.update({"set": name, "phrase": ph, "repeat": i, "wall_ms": int((time.time() - t0) * 1000),
                              "model_calls": [{k: r.get(k) for k in ("ok", "attempt", "latency_ms", "raw", "error", "model")} for r in chat.CALL_LOG[n0:]]})
                    rows.append(c)
                    f.write(json.dumps(c, ensure_ascii=False) + "\n")
                    f.flush()
    summary = {"provider": a.llm, "model": getattr(prov, "model", ""), "repeats": a.repeats, "started": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t_start)),
               "wall_s": round(time.time() - t_start, 1), "sets": {}}
    for name, _, _ in sets:
        rs = [r for r in rows if r["set"] == name]
        v = lambda k: sum(1 for r in rs if r["verdict"] == k)
        first = sum(1 for r in rs if r["verdict"] == "ok" and (r.get("attempts") in (None, 1)))
        lat = [r["wall_ms"] for r in rs]
        summary["sets"][name] = {"n": len(rs), "ok": v("ok"), "ok_first_attempt": first, "asked_confirmation": v("asked_confirmation"), "failed": v("failed"),
                                 "wrong_compare": v("wrong_compare"), "exception": v("exception"), "holes_changed": sum(1 for r in rs if r.get("holes_changed")),
                                 "wall_ms_median": int(statistics.median(lat)) if lat else None, "wall_ms_max": max(lat) if lat else None}
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

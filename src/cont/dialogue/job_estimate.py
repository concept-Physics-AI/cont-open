"""예상 시간(U2). 같은 모델·가중치·해상도·단계 수로 실제 실행한 기록이 충분할 때만 범위를 돌려준다.
- 최초 적재(cold)와 준비된 모델(warm)은 따로 센다. 모델 이름만으로 합치지 않는다.
- 기록이 MIN_RUNS건 미만이면 범위를 만들지 않는다(None). 임의의 퍼센트·'N초 이내'를 약속하지 않는다.
- 범위는 10~90 백분위. 값은 결과 기록에 남은 timing(load_s·infer_s·encode_s)과 gpu_swap_s에서만 읽는다."""
from __future__ import annotations

from typing import Any, Iterable, Mapping

MIN_RUNS = 5


def _key(rec: Mapping[str, Any]) -> tuple | None:
    p = rec.get("params") or {}
    if not rec.get("real") or not isinstance(p.get("timing"), Mapping):
        return None
    return (rec.get("model"), rec.get("weights"), rec.get("width"), rec.get("height"), p.get("steps"), p.get("dtype"))


def _total(rec: Mapping[str, Any]) -> float | None:
    t = (rec.get("params") or {}).get("timing") or {}
    tm = rec.get("timings") or {}
    try:
        return float(t["load_s"]) + float(t["infer_s"]) + float(t["encode_s"]) + float(tm.get("save_s", 0.0))
    except (KeyError, TypeError, ValueError):
        return None


def _pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    i = (len(xs) - 1) * q
    lo = int(i)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (i - lo)


def estimates(records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """{키 문자열: {"cold": {n, low_s, high_s}|None, "warm": ...}}. 기록이 모자라면 해당 칸은 None."""
    groups: dict[tuple, dict[str, list[float]]] = {}
    for r in records:
        k, tot = _key(r), _total(r)
        if k is None or tot is None:
            continue
        cold = bool(((r.get("params") or {}).get("timing") or {}).get("cold"))
        groups.setdefault(k, {"cold": [], "warm": []})["cold" if cold else "warm"].append(tot)
    out: dict[str, Any] = {}
    for k, g in groups.items():
        out["|".join(str(x) for x in k)] = {
            "model": k[0], "width": k[2], "height": k[3], "steps": k[4],
            **{kind: ({"n": len(v), "low_s": round(_pct(v, 0.1), 1), "high_s": round(_pct(v, 0.9), 1)} if len(v) >= MIN_RUNS else None) for kind, v in g.items()},
            "counts": {kind: len(v) for kind, v in g.items()},
        }
    return out

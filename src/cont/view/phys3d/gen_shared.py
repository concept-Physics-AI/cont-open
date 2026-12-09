"""공유 조건(MP-22): 같은 CAD의 여러 검토가 재료를 함께 따르고, 바꾸기 전에 영향 목록을 보고, 적용하면 따르는 검토만 '다시 계산 필요'가 된다.

설계: docs/mp22_shared_condition_design_20261209.md. 미리보기는 읽기 전용이다. 적용은 한 번의 저장이라 부분 적용이 없고,
계산·AI를 시작하지 않으며, 과거 결과는 지우지도 고치지도 않는다. 참조 면이 끊긴 검토는 건너뛰고 재연결 대상으로 알린다(가까운 면을 고르지 않는다).
"""
from __future__ import annotations

import secrets
from typing import Any

from cont.view.phys3d import gen_review as gr
from cont.view.phys3d import gen_target as gt

MAT_KEYS = ("material", "E_MPa", "nu")


class SharedConflict(gt.TargetError):
    def __init__(self, current: int) -> None:
        super().__init__("다른 곳에서 먼저 공유 조건을 바꿨습니다. 새로 고쳐 영향 목록을 다시 확인하세요")
        self.current = current


def _shared(rec: dict[str, Any], sid: Any) -> dict[str, Any]:
    s = (rec.get("shared_conditions") or {}).get(str(sid))
    if not s:
        raise gr.ReviewError("그 공유 조건이 없습니다")
    return s


def _mat_params(params: dict[str, Any]) -> dict[str, Any]:
    return {k: params[k] for k in MAT_KEYS if params.get(k) not in (None, "")}


def _plan(rec: dict[str, Any], sid: str, params: dict[str, Any]) -> dict[str, Any]:
    """저장하지 않고 영향을 계산한다: 따르는 검토별 변경 전후 입력 지문, 건너뛸 검토, 영향 없는 검토."""
    mat = _mat_params(params)
    if not mat.get("material") and not mat.get("E_MPa"):
        raise gr.ReviewError("바꿀 재료를 고르세요")
    affected, relink, unaffected = [], [], []
    for r in rec.get("reviews", []):
        link = r.get("cond_link") or {}
        base = {"review_id": r["review_id"], "badge": r.get("badge"), "name": r.get("name")}
        if link.get("shared_id") != sid:
            unaffected.append({**base, "reason": "독립 조건(공유하지 않음)"})
            continue
        if link.get("override"):
            unaffected.append({**base, "reason": "이 검토만 따로 지정한 재료"})
            continue
        c = r.get("conditions")
        if not c:
            unaffected.append({**base, "reason": "아직 조건이 없음"})
            continue
        done = sum(1 for x in rec.get("runs", []) if x.get("review_id") == r["review_id"] and x.get("state") == "done")
        if not gr._view(rec, r)["valid"]:
            relink.append({**base, "done_runs": done, "reason": "CAD 참조 면이 끊겨 있어 건너뜁니다(참조 재연결이 먼저 필요합니다)"})
            continue
        keep = dict(c.get("params") or {})
        for k in MAT_KEYS:
            keep.pop(k, None)
        keep.setdefault("load_n", c["load_n"])
        keep.setdefault("load_face", c["load_face"])
        new = gt._norm_conditions(rec, {**keep, **mat}, r["selection"]["part_id"])
        after = gt.current_fingerprint({**rec, "conditions": {**new, "rev": 0}})
        before = gt.current_fingerprint({**rec, "conditions": c})
        affected.append({**base, "done_runs": done, "fingerprint_before": before, "fingerprint_after": after, "changes": before != after, "_new": new, "_keep": {**keep, **mat}})
    return {"affected": affected, "relink": relink, "unaffected": unaffected}


def _public(plan: dict[str, Any]) -> dict[str, Any]:
    return {"affected": [{k: v for k, v in a.items() if not k.startswith("_")} for a in plan["affected"]], "relink": plan["relink"], "unaffected": plan["unaffected"]}


def create(tid: str, name: str, review_ids: list[Any], params: dict[str, Any]) -> dict[str, Any]:
    """재료를 공유하는 묶음을 만든다. 묶인 검토의 재료를 params의 재료로 맞춘다(계산하지 않음)."""
    if len(review_ids) < 2:
        raise gr.ReviewError("공유하려면 검토를 둘 이상 고르세요")
    holder: dict[str, Any] = {}

    def f(rec: dict[str, Any]) -> None:
        sid = "sc-" + secrets.token_hex(4)
        rs = [gr._find(rec, i) for i in review_ids]
        rec.setdefault("shared_conditions", {})[sid] = {"id": sid, "name": (name or "").strip()[:60] or "공유 재료", "kind": "material", "value": _mat_params(params), "rev": 1, "at": gt._now()}
        for r in rs:
            c = r.get("conditions")
            use = {**(c.get("params") if c else {}), **({"load_n": c["load_n"], "load_face": c["load_face"]} if c else {}), **params}
            n = gt._norm_conditions(rec, use, r["selection"]["part_id"])
            r["conditions"] = gr._cond(n, use, int(rec["revision"]) + 1)
            r["cond_link"] = {"shared_id": sid, "shared_rev": 1, "override": False}
        holder["sid"] = sid
    rec, _ = gt._mutate(tid, f)
    return {"shared": rec["shared_conditions"][holder["sid"]], "target_id": tid}


def preview(tid: str, shared_id: Any, params: dict[str, Any]) -> dict[str, Any]:
    """읽기 전용: 아무것도 저장하지 않는다. 취소는 아무 동작도 필요 없다."""
    rec = gt._read(tid)
    s = _shared(rec, shared_id)
    return {"shared": s, "impact": _public(_plan(rec, s["id"], params)), "writes": 0}


def apply(tid: str, shared_id: Any, params: dict[str, Any], base_rev: Any) -> dict[str, Any]:
    holder: dict[str, Any] = {}

    def f(rec: dict[str, Any]) -> None:
        s = _shared(rec, shared_id)
        if base_rev is None or int(base_rev) != int(s["rev"]):
            raise SharedConflict(int(s["rev"]))
        plan = _plan(rec, s["id"], params)
        nrev = int(s["rev"]) + 1
        s["value"], s["rev"], s["at"] = _mat_params(params), nrev, gt._now()
        for a in plan["affected"]:
            r = gr._find(rec, a["review_id"])
            r["conditions"] = gr._cond(a["_new"], a["_keep"], int(rec["revision"]) + 1)
            r["cond_link"] = {**r["cond_link"], "shared_rev": nrev}
            r["needs_recalc"] = {"shared_id": s["id"], "shared_rev": nrev, "reason": f"공유 조건 r{nrev}으로 바뀌어 다시 계산이 필요합니다", "at": gt._now()}
        holder["plan"] = plan
    rec, _ = gt._mutate(tid, f)
    return {"shared": rec["shared_conditions"][str(shared_id)], "impact": _public(holder["plan"]), "started_calculation": False}

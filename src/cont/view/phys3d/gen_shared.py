"""공유 조건(MP-22): 같은 CAD의 여러 검토가 '재료'만 함께 따르고, 바꾸기 전에 영향 목록을 보고, 적용하면 따르는 검토만 '다시 계산 필요'가 된다.

설계: docs/mp22_shared_condition_design_20261209.md. 공유하는 것은 재료(재료·E·ν)뿐이다. 하중·힘을 가할 면은 검토마다 따로 둔다.
미리보기는 읽기 전용이고, 적용·만들기는 한 번의 저장이라 부분 적용이 없다. 계산·AI를 시작하지 않고 과거 결과는 지우지도 고치지도 않는다.
참조 면이 끊긴 검토는 건너뛰고 재연결 대상으로 알린다(가까운 면을 고르지 않는다). 미리본 영향이 적용 때 달라졌으면(plan_fp 불일치) 적용하지 않고 다시 확인하게 한다.
"""
from __future__ import annotations

import hashlib
import json
import secrets
from typing import Any

from cont.view.phys3d import gen_review as gr
from cont.view.phys3d import gen_target as gt

MAT_KEYS = ("material", "E_MPa", "nu")


class SharedConflict(gt.TargetError):
    def __init__(self, current: int) -> None:
        super().__init__("다른 곳에서 조건을 바꿨습니다. 최신 내용을 확인해 주세요.")
        self.current = current


class PlanChanged(gt.TargetError):
    """미리본 뒤 영향 목록이 달라졌다(다른 곳에서 검토·조건이 바뀜). 적용하지 않고 다시 미리보게 한다."""

    def __init__(self) -> None:
        super().__init__("미리본 뒤에 영향 받는 검토가 달라졌습니다. 변경 내용을 다시 확인해 주세요.")


def _shared(rec: dict[str, Any], sid: Any) -> dict[str, Any]:
    s = (rec.get("shared_conditions") or {}).get(str(sid))
    if not s:
        raise gr.ReviewError("그 공유 조건이 없습니다")
    return s


def _mat_params(params: dict[str, Any]) -> dict[str, Any]:
    """공유할 수 있는 값은 재료뿐이다. 다른 키(하중·면 등)가 오면 조용히 버리지 않고 거절한다."""
    extra = sorted(k for k, v in (params or {}).items() if k not in MAT_KEYS and v not in (None, ""))
    if extra:
        raise gr.ReviewError("공유할 수 있는 것은 재료뿐입니다. 하중·면은 검토마다 따로 정합니다(받은 항목: " + ", ".join(extra) + ")")
    mat = {k: params[k] for k in MAT_KEYS if params.get(k) not in (None, "")}
    if not mat.get("material"):
        raise gr.ReviewError("바꿀 재료를 고르세요")
    return mat


def _fp_of(rec: dict[str, Any], new: dict[str, Any]) -> Any:
    return gt.current_fingerprint({**rec, "conditions": {**new, "rev": 0}})


def _impact(rec: dict[str, Any], r: dict[str, Any], mat: dict[str, Any]) -> dict[str, Any]:
    c = r["conditions"]
    keep = dict(c.get("params") or {})
    for k in MAT_KEYS:
        keep.pop(k, None)
    keep.setdefault("load_n", c["load_n"])
    keep.setdefault("load_face", c["load_face"])
    new = gt._norm_conditions(rec, {**keep, **mat}, r["selection"]["part_id"])
    before, after = gt.current_fingerprint({**rec, "conditions": c}), _fp_of(rec, new)
    nm = lambda m: (m or {}).get("name") if isinstance(m, dict) else m
    return {"_new": new, "_keep": {**keep, **mat}, "fingerprint_before": before, "fingerprint_after": after, "changes": before != after, "material_before": nm(c.get("material")), "material_after": nm(new.get("material"))}


def _base(rec: dict[str, Any], r: dict[str, Any]) -> dict[str, Any]:
    runs = [x for x in rec.get("runs", []) if x.get("review_id") == r["review_id"]]
    return {"review_id": r["review_id"], "badge": r.get("badge"), "name": r.get("name"), "done_runs": sum(1 for x in runs if x.get("state") == "done"),
            "running": any(x.get("state") in ("running", "cancel_requested") for x in runs)}


def _plan(rec: dict[str, Any], sid: str, mat: dict[str, Any], members: list[str] | None = None) -> dict[str, Any]:
    """저장하지 않고 영향을 계산한다. members가 있으면 그 검토들을 묶는 '만들기' 계획, 없으면 sid를 따르는 검토의 '변경' 계획."""
    affected, relink, unaffected = [], [], []
    for r in rec.get("reviews", []):
        link = r.get("cond_link") or {}
        base = _base(rec, r)
        follows = (r["review_id"] in members) if members is not None else (link.get("shared_id") == sid)
        if not follows:
            unaffected.append({**base, "reason": "공유하지 않음(독립 조건)" if not link.get("shared_id") else "다른 공유 조건을 따름"})
            continue
        if members is None and link.get("override"):
            unaffected.append({**base, "reason": "이 검토만 따로 정한 재료"})
            continue
        if not r.get("conditions"):
            unaffected.append({**base, "reason": "아직 조건이 없음"})
            continue
        if not gr._view(rec, r)["valid"]:
            relink.append({**base, "reason": "CAD 참조 면이 끊겨 있어 건너뜁니다(참조 재연결이 먼저 필요합니다)"})
            continue
        affected.append({**base, **_impact(rec, r, mat)})
    return {"affected": affected, "relink": relink, "unaffected": unaffected}


def _plan_fp(plan: dict[str, Any], mat: dict[str, Any], rev: Any) -> str:
    key = [mat, rev, [[a["review_id"], a["fingerprint_before"], a["fingerprint_after"]] for a in plan["affected"]], [x["review_id"] for x in plan["relink"]]]
    return hashlib.sha256(json.dumps(key, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _public(plan: dict[str, Any]) -> dict[str, Any]:
    return {"affected": [{k: v for k, v in a.items() if not k.startswith("_")} for a in plan["affected"]], "relink": plan["relink"], "unaffected": plan["unaffected"]}


def _check_members(rec: dict[str, Any], review_ids: list[Any]) -> list[str]:
    ids = [str(i) for i in review_ids]
    if len(ids) < 2:
        raise gr.ReviewError("공유하려면 검토를 둘 이상 고르세요")
    if len(set(ids)) != len(ids):
        raise gr.ReviewError("같은 검토를 두 번 고를 수 없습니다")
    for i in ids:
        r = next((x for x in rec.get("reviews", []) if x["review_id"] == i), None)
        if r is None:
            raise gr.ReviewError("이 대상에 없는 검토입니다: " + i)
        if (r.get("cond_link") or {}).get("shared_id"):
            raise gr.ReviewError(f"검토 {r.get('badge')}은(는) 이미 공유 조건을 따릅니다. 먼저 그 공유에서 빼거나 그 공유를 바꾸세요")
        if not r.get("conditions"):
            raise gr.ReviewError(f"검토 {r.get('badge')}에 조건이 없습니다. 하중·면을 먼저 정하세요")
        if not gr._view(rec, r)["valid"]:
            raise gr.ReviewError(f"검토 {r.get('badge')}의 CAD 참조 면이 끊겨 있습니다. 재연결한 뒤 공유하세요")
    return ids


def create_preview(tid: str, review_ids: list[Any], params: dict[str, Any]) -> dict[str, Any]:
    """읽기 전용: 이 검토들을 묶고 재료를 맞추면 무엇이 달라지는지."""
    rec = gt._read(tid)
    mat = _mat_params(params)
    ids = _check_members(rec, review_ids)
    plan = _plan(rec, "", mat, ids)
    return {"impact": _public(plan), "plan_fp": _plan_fp(plan, mat, 0), "writes": 0}


def create(tid: str, name: str, review_ids: list[Any], params: dict[str, Any], plan_fp: Any) -> dict[str, Any]:
    """재료를 공유하는 묶음을 만든다. 미리보기에서 본 영향과 같을 때만 한 번에 저장한다(계산하지 않음)."""
    holder: dict[str, Any] = {}

    def f(rec: dict[str, Any]) -> None:
        mat = _mat_params(params)
        ids = _check_members(rec, review_ids)
        plan = _plan(rec, "", mat, ids)
        if not plan_fp or plan_fp != _plan_fp(plan, mat, 0):
            raise PlanChanged()
        sid = "sc-" + secrets.token_hex(4)
        rec.setdefault("shared_conditions", {})[sid] = {"id": sid, "name": (name or "").strip()[:60] or "공유 재료", "kind": "material", "value": mat, "rev": 1, "at": gt._now()}
        for a in plan["affected"]:
            r = gr._find(rec, a["review_id"])
            r["conditions"] = gr._cond(a["_new"], a["_keep"], int(rec["revision"]) + 1)
            r["cond_link"] = {"shared_id": sid, "shared_rev": 1, "override": False}
            if a["changes"]:
                r["needs_recalc"] = {"shared_id": sid, "shared_rev": 1, "reason": "공유 재료로 맞춰져 다시 계산이 필요합니다", "at": gt._now()}
        holder["sid"], holder["plan"] = sid, plan
    rec, _ = gt._mutate(tid, f)
    return {"shared": rec["shared_conditions"][holder["sid"]], "impact": _public(holder["plan"]), "target_id": tid, "started_calculation": False}


def preview(tid: str, shared_id: Any, params: dict[str, Any]) -> dict[str, Any]:
    """읽기 전용: 아무것도 저장하지 않는다. 취소는 아무 동작도 필요 없다."""
    rec = gt._read(tid)
    s = _shared(rec, shared_id)
    mat = _mat_params(params)
    plan = _plan(rec, s["id"], mat)
    same = mat == s["value"]
    return {"shared": s, "impact": _public(plan), "plan_fp": _plan_fp(plan, mat, s["rev"]), "no_change": same or not any(a["changes"] for a in plan["affected"]), "writes": 0}


def apply(tid: str, shared_id: Any, params: dict[str, Any], base_rev: Any, plan_fp: Any) -> dict[str, Any]:
    holder: dict[str, Any] = {}
    rec0 = gt._read(tid)                                                   # 바뀌는 것이 없으면 저장하지 않는다: 저장 호출 자체가 대상 개정을 올리기 때문에 먼저 읽어서 판단한다
    s0 = _shared(rec0, shared_id)
    if base_rev is None or int(base_rev) != int(s0["rev"]):
        raise SharedConflict(int(s0["rev"]))
    mat0 = _mat_params(params)
    plan0 = _plan(rec0, s0["id"], mat0)
    if not plan_fp or plan_fp != _plan_fp(plan0, mat0, s0["rev"]):
        raise PlanChanged()
    if mat0 == s0["value"] or not any(a["changes"] for a in plan0["affected"]):
        return {"shared": s0, "impact": _public(plan0), "changed": False, "started_calculation": False}

    def f(rec: dict[str, Any]) -> None:
        s = _shared(rec, shared_id)
        if base_rev is None or int(base_rev) != int(s["rev"]):
            raise SharedConflict(int(s["rev"]))
        mat = _mat_params(params)
        plan = _plan(rec, s["id"], mat)
        if not plan_fp or plan_fp != _plan_fp(plan, mat, s["rev"]):
            raise PlanChanged()
        holder["plan"] = plan
        if mat == s["value"] or not any(a["changes"] for a in plan["affected"]):
            holder["noop"] = True                                           # 바뀌는 것이 없으면 아무것도 저장하지 않는다(개정·다시 계산 표시 없음)
            return
        nrev = int(s["rev"]) + 1
        s["value"], s["rev"], s["at"] = mat, nrev, gt._now()
        for a in plan["affected"]:
            r = gr._find(rec, a["review_id"])
            r["cond_link"] = {**r["cond_link"], "shared_rev": nrev}
            if a["changes"]:
                r["conditions"] = gr._cond(a["_new"], a["_keep"], int(rec["revision"]) + 1)
                r["needs_recalc"] = {"shared_id": s["id"], "shared_rev": nrev, "reason": f"공유 재료 r{nrev}으로 바뀌어 다시 계산이 필요합니다", "at": gt._now()}
    rec, _ = gt._mutate(tid, f)
    return {"shared": rec["shared_conditions"][str(shared_id)], "impact": _public(holder["plan"]), "changed": not holder.get("noop"), "started_calculation": False}


def set_scope(tid: str, review_id: Any, mode: str, params: dict[str, Any], dry_run: bool) -> dict[str, Any]:
    """한 검토의 적용 범위: mode='own'(이 검토만 재료를 따로 정함) / 'shared'(공유 재료로 되돌림). dry_run이면 영향만 보여 주고 저장하지 않는다."""
    holder: dict[str, Any] = {}

    def f(rec: dict[str, Any]) -> None:
        r = gr._find(rec, review_id)
        link = r.get("cond_link") or {}
        sc = (rec.get("shared_conditions") or {}).get(link.get("shared_id"))
        if not sc:
            raise gr.ReviewError("이 검토는 공유 조건을 따르지 않습니다")
        if not r.get("conditions"):
            raise gr.ReviewError("이 검토에 조건이 없습니다")
        if not gr._view(rec, r)["valid"]:
            raise gr.ReviewError("CAD 참조 면이 끊겨 있어 바꿀 수 없습니다(재연결이 먼저 필요합니다)")
        if mode == "own":
            mat = _mat_params(params)
        elif mode == "shared":
            mat = dict(sc["value"])
        else:
            raise gr.ReviewError("알 수 없는 적용 범위입니다")
        imp = _impact(rec, r, mat)
        holder["impact"] = {**_base(rec, r), **{k: v for k, v in imp.items() if not k.startswith("_")}, "mode": mode}
        if dry_run:
            return
        r["cond_link"] = {**link, "override": mode == "own"}
        if imp["changes"]:
            r["conditions"] = gr._cond(imp["_new"], imp["_keep"], int(rec["revision"]) + 1)
            r["needs_recalc"] = {"shared_id": sc["id"], "shared_rev": link.get("shared_rev"), "reason": "이 검토의 재료를 바꿔 다시 계산이 필요합니다" if mode == "own" else "공유 재료로 되돌려 다시 계산이 필요합니다", "at": gt._now()}
        holder["saved"] = True
    if dry_run:
        rec = gt._read(tid)
        f(rec)                                                              # 저장하지 않는다: 읽은 사본에서 계산만 한다
        return {"impact": holder["impact"], "writes": 0}
    rec, _ = gt._mutate(tid, f)
    return {"impact": holder["impact"], "review": gr._view(rec, gr._find(rec, review_id)), "started_calculation": False}

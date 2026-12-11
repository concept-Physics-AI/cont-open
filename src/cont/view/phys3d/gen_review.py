"""범용 대상의 독립 검토(review): 한 CAD의 여러 위치마다 대화·가설·조건·근거·실행을 따로 가진다.

기존 `reviews.py`(세션 하나 = 검토 하나)·`review_runs.py`(요청 ID 중복 방지·취소·늦은 결과 격리)와 같은 계약을 쓴다: 서버가 발급한 `rvw-<16hex>` 검토 ID,
프로젝트 범위, 요청 ID, 실행 상태(running/done/failed/cancelled/interrupted), '새 계산처럼 복사하지 않는' 분기. 다만 그 모듈들은 보·열 세션을 전제로 하므로,
범용 CAD 대상에서는 같은 대상 기록(`gen_target`) 안에 검토를 두고 같은 대상 잠금(`_mutate`)으로 저장한다(저장 경합 방지). 보·열 세션으로 변환하지 않는다.

규칙
- 검토를 만들거나 분기·이동·접기·닫기·창 배치를 바꾸는 동작은 계산·모델 호출을 하지 않는다. 닫기는 창만 닫고 자료·실행은 지운다·취소하지 않는다.
- 검토의 위치 참조(selection)는 만든 뒤 바뀌지 않는다. 클릭으로 바뀌는 '활성 선택'과 별개이며, 다른 부위로 옮기려면 새 검토를 만든다.
- 질문은 보내자마자 그 검토의 스레드에 저장하고, 답은 원래 검토 ID에만 덧붙인다(다른 창이 활성이어도·역순으로 도착해도 마찬가지).
- 계산은 명시 요청일 때만. 같은 요청 ID는 같은 실행을 돌려준다. 조건이 바뀐 뒤 도착한 결과는 '이전 조건' 결과로 남고 최신 결과로 쓰지 않는다.
- 가설의 판정은 사용자가 정한다. 시스템이 원인을 확정하지 않는다. 판정마다 그때의 조건 지문과 근거를 남기고 이전 판정은 지우지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any

from cont.view.phys3d import gen_target as gt

REVIEW_ID = re.compile(r"^rvw-[0-9a-f]{16}$")
MAX_REVIEWS = 12
HYP_STATUS = ("unverified", "reviewing", "supported", "rejected", "held")
EV_ROLES = ("support", "oppose", "insufficient", "reference")
EV_KINDS = ("observation", "ai", "calc", "measurement", "synthetic")
# 자료의 출처(만들어진 방식)와 확인 수준. 지지·반대·부족·참고(EV_ROLES)는 가설과의 관계이며 출처와 독립이다.
EV_ORIGIN = {"calc": "computed", "measurement": "user_measurement", "synthetic": "synthetic", "ai": "ai_generated", "observation": "user_input"}
EV_ORIGIN_LABEL = {"computed": "계산 결과", "user_measurement": "사용자 제공 측정(확인 전)", "synthetic": "시험용 합성 자료(실제 관측 아님)", "ai_generated": "AI가 만든 설명(자료 아님)",
                   "user_input": "사용자 입력 관찰", "unknown": "출처 확인 필요"}
EV_VERIFY_LABEL = {"engine_run": "계산기 실행 기록 있음(수치 타당성 별도)", "unverified": "확인 전", "n/a": "해당 없음"}


def ev_origin(e: dict[str, Any]) -> str:
    """근거의 출처 종류. 저장된 origin_kind를 우선하고, 없는 옛 기록은 종류(kind)로만 읽는다. 문장에 '측정'이 있다는 이유로 측정으로 올리지 않는다(종류도 없으면 unknown)."""
    o = e.get("origin_kind")
    if o in EV_ORIGIN_LABEL:
        return o
    return EV_ORIGIN.get(e.get("kind"), "unknown")


def ev_verification(e: dict[str, Any]) -> str:
    v = e.get("verification_state")
    if v in EV_VERIFY_LABEL:
        return v
    return "engine_run" if ev_origin(e) == "computed" and e.get("result_id") else "unverified"
_PROCS: dict[str, subprocess.Popen] = {}
_CALC_SLOTS = threading.Semaphore(2)
_FINAL_ERR: dict[str, str] = {}                  # 최종 상태 저장에 실패한 실행(키: 대상/실행 ID, 값: 예외 종류). 결과를 지어내지 않고 재처리 필요 근거만 남긴다
_STARTED: dict[str, float] = {}                 # 이 프로세스가 시작한 실행(서버를 다시 켜면 비어 있어 남은 running을 interrupted로 바꾼다)


class DraftConflict(gt.TargetError):
    """다른 창·탭·기기가 먼저 초안을 바꿨다. 조용히 덮어쓰지 않고 서버의 현재 초안을 돌려준다."""

    def __init__(self, current: dict[str, Any]) -> None:
        super().__init__("다른 곳에서 먼저 초안을 바꿨습니다. 어느 쪽을 쓸지 고르세요")
        self.current = current


class ReviewError(gt.TargetError):
    pass


def _rid() -> str:
    return "rvw-" + secrets.token_hex(8)


def _label(rec: dict[str, Any], parent: dict[str, Any] | None) -> str:
    """A, B, C … / 같은 위치 분기는 A2, A3 …"""
    rs = rec.setdefault("reviews", [])
    if parent:
        base = parent["badge"].rstrip("0123456789")
        n = 2 + sum(1 for r in rs if r["badge"].rstrip("0123456789") == base and r["badge"] != base)
        return f"{base}{n}"
    used = {r["badge"] for r in rs}
    for i in range(26):
        c = chr(65 + i)
        if c not in used:
            return c
    return f"R{len(rs) + 1}"


def _find(rec: dict[str, Any], review_id: Any) -> dict[str, Any]:
    if not REVIEW_ID.match(str(review_id or "")):
        raise ReviewError("검토 ID 형식이 올바르지 않습니다")
    r = next((x for x in rec.get("reviews", []) if x["review_id"] == review_id), None)
    if r is None:
        raise ReviewError("이 대상에 그 검토가 없습니다")
    return r


def _selection(rec: dict[str, Any], part_id: Any, point: Any) -> dict[str, Any]:
    p = gt._part(rec, part_id)
    kind = "point" if point else ("face" if p["kind"] == "face" else "part")
    sel = {"ref_id": "sel-" + secrets.token_hex(6), "kind": kind, "part_id": p["id"], "part_key": p.get("key", ""), "part_name": p["name"],
           "face": (rec.get("solver") or {}).get("refs", {}).get(str(p["id"]), ""), "geometry_sha256": (rec.get("source") or {}).get("sha256", ""),
           "unit_status": gt._unit_rec(rec).get("status", ""), "created_at": gt._now()}
    if point:
        try:
            pt = [float(v) for v in point][:3]
        except (TypeError, ValueError):
            raise ReviewError("점 위치를 읽지 못했습니다")
        if len(pt) != 3 or not all(abs(v) < 1e9 for v in pt):
            raise ReviewError("점 위치가 올바르지 않습니다")
        sel["anchor"] = {"cad_xyz": pt, "frame": "파일 좌표(CAD, 파일 단위)", "note": "면 위의 점입니다. 화면 픽셀이 아니라 CAD 좌표라서 회전·확대해도 같은 위치를 가리킵니다"}
    return sel


def _view(rec: dict[str, Any], r: dict[str, Any]) -> dict[str, Any]:
    v = dict(r)
    sel = r["selection"]
    cur_sha = (rec.get("source") or {}).get("sha256", "")
    v["valid"] = sel["geometry_sha256"] == cur_sha
    v["valid_note"] = "" if v["valid"] else "CAD 원본이 바뀌어 이 위치를 같은 부위라고 확인할 수 없습니다(재연결 필요). 가까운 면으로 자동 연결하지 않았습니다"
    runs = [x for x in rec.get("runs", []) if x.get("review_id") == r["review_id"]]
    v["run_count"] = len(runs)
    v["last_run_state"] = runs[-1]["state"] if runs else ""
    v["current_fingerprint"] = gt.current_fingerprint({**rec, "conditions": r.get("conditions")}) if r.get("conditions") else None
    return v


def _cond(c: dict[str, Any], params: dict[str, Any], rev: int) -> dict[str, Any]:
    keep = {k: params[k] for k in ("material", "E_MPa", "nu", "load_n", "load_face") if params.get(k) not in (None, "")}
    return {"material": c["material"], "load_n": c["load_n"], "load_face": c["load_face"], "params": keep, "rev": rev, "at": gt._now()}


def _check_field(entry: dict[str, Any] | None, base: Any, cur_rev: int) -> None:
    gt._check_field(entry, base, cur_rev)


def listing(tid: str) -> dict[str, Any]:
    rec = gt._read(tid)
    return {"target_id": tid, "reviews": [_view(rec, r) for r in rec.get("reviews", [])], "layout": rec.get("layout") or {"rev": 0, "panels": {}, "active": None}, "revision": rec["revision"]}


# ------------------------------------------------------------------ 초안(보내기·저장 전 입력)
DRAFT_KINDS = ("chat", "cond")
DRAFT_MAX = 2000


def draft_set(tid: str, review_id: Any, kind: str, value: Any, base: Any = None, base_cond_rev: Any = None) -> dict[str, Any]:
    """작성 중인 질문(chat) 또는 미저장 조건(cond)을 서버에 둔다. 검토 입력 개정(r.rev)은 올리지 않고 계산·모델 호출도 없다.
    base는 클라이언트가 마지막으로 본 초안 개정이다. 서버 초안이 그보다 새로우면 DraftConflict(덮어쓰지 않음). value가 비면 초안을 지운다.
    조건 초안에는 그 초안이 어느 저장 조건에서 시작했는지(cond_rev)를 함께 적는다. base_cond_rev는 편집을 시작한 화면이 보던 조건 개정이고,
    없으면(이전 화면) 지금 저장된 조건 개정을 쓴다. 그 개정이 지금 저장된 조건과 같을 때만 당시 조건 값(base_params)도 남긴다.
    이 두 항목이 없는 예전 초안은 그대로 읽힌다(화면은 개정 관계를 모르는 초안으로 다룬다)."""
    if kind not in DRAFT_KINDS:
        raise ReviewError("알 수 없는 초안 종류입니다")
    if kind == "chat":
        if value is not None and not isinstance(value, str):
            raise ReviewError("질문 초안은 글이어야 합니다")
        if value and len(value) > DRAFT_MAX:
            raise ReviewError("질문 초안이 너무 깁니다")
    elif value not in (None, "") and not isinstance(value, dict):          # 빈 값("")도 지우기로 받는다(화면이 조건 초안을 비울 때 보냈는데 형식 오류로 거절되던 결함)
        raise ReviewError("조건 초안 형식이 올바르지 않습니다")

    def f(rec: dict[str, Any]) -> None:
        r = _find(rec, review_id)
        ds = r.setdefault("drafts", {})
        cur = ds.get(kind) or {"rev": 0, "value": None}
        if base is not None and int(base) != int(cur["rev"]):
            raise DraftConflict(cur)
        if value in (None, "", {}):
            ds.pop(kind, None)
            ds[kind] = {"rev": int(cur["rev"]) + 1, "value": None, "at": gt._now()}      # 지워도 개정은 올라가 늦은 쓰기가 덮어쓰지 못한다
        else:
            ds[kind] = {"rev": int(cur["rev"]) + 1, "value": value, "at": gt._now()}
            if kind == "cond":
                now_rev = int((r.get("conditions") or {}).get("rev") or 0)
                try:
                    cr = now_rev if base_cond_rev is None else max(0, min(int(base_cond_rev), now_rev))
                except (TypeError, ValueError):
                    cr = now_rev
                ds[kind]["cond_rev"] = cr
                if cr == now_rev:
                    ds[kind]["base_params"] = dict((r.get("conditions") or {}).get("params") or {})
                elif cur.get("value") is not None and cur.get("cond_rev") == cr and "base_params" in cur:
                    ds[kind]["base_params"] = cur["base_params"]
    rec, _ = gt._mutate(tid, f)
    return {"review_id": review_id, "kind": kind, "draft": _find(rec, review_id)["drafts"][kind]}


# ------------------------------------------------------------------ 만들기·분기
def create(tid: str, part_id: Any, name: str = "", point: Any = None, parent_id: Any = None, purpose: str = "") -> dict[str, Any]:
    """이 위치에서 새 검토. 계산·모델 호출 없음. parent_id가 있으면 같은 위치·같은 조건에서 대안 검토를 시작한다(위치 참조와 조건을 부모에서 복사하고, 대화·가설은 비워 시작하며, 결과는 가져오지 않는다)."""
    holder: dict[str, Any] = {}

    def f(rec: dict[str, Any]) -> None:
        rs = rec.setdefault("reviews", [])
        if len(rs) >= MAX_REVIEWS:
            raise ReviewError(f"검토는 대상 하나에 {MAX_REVIEWS}개까지 둘 수 있습니다(닫아 둔 검토도 센다)")
        parent = _find(rec, parent_id) if parent_id else None
        sel = dict(parent["selection"]) if parent else _selection(rec, part_id, point)
        badge = _label(rec, parent)
        r = {"review_id": _rid(), "badge": badge, "name": (name or "").strip()[:60] or f"검토 {badge}", "parent_id": parent["review_id"] if parent else None,
             "parent_conditions_rev": (parent.get("conditions") or {}).get("rev") if parent else None, "purpose": (purpose or "").strip()[:200],
             "selection": sel, "thread": [], "conditions": json.loads(json.dumps(parent["conditions"])) if parent and parent.get("conditions") else None,
             "hypotheses": [], "rev": 1, "created_at": gt._now(), "from_runs": ([x["run_id"] for x in rec["runs"] if x.get("run_id") and x.get("review_id") == parent["review_id"] and x.get("state") == "done"] if parent else [])}
        if parent:
            r["note"] = "같은 위치에서 분기한 검토입니다. 부모의 조건을 복사해 시작했고 결과는 가져오지 않았습니다(새 계산 전에는 결과가 없습니다)"
        rs.append(r)
        lay = rec.setdefault("layout", {"rev": 0, "panels": {}, "active": None})
        n = len(lay["panels"])
        lay["panels"][r["review_id"]] = {"open": True, "docked": False, "collapsed": None, "x": 0.01 + 0.325 * (n % 3), "y": 0.15 + 0.06 * (n // 3 % 3), "w": 0.31}
        lay["active"] = r["review_id"]
        lay["rev"] = int(lay.get("rev", 0)) + 1
        holder["id"] = r["review_id"]
    rec, _ = gt._mutate(tid, f)
    return {"review": _view(rec, _find(rec, holder["id"])), "layout": rec["layout"], "revision": rec["revision"]}


# ------------------------------------------------------------------ 대화
EVIDENCE_PER_HYPOTHESIS = 6
EVIDENCE_TEXT_MAX = 160


def _evidence_for_context(rec: dict[str, Any], r: dict[str, Any], h: dict[str, Any]) -> list[dict[str, Any]]:
    """가설별 근거 요약(이 검토의 것만, 크기 제한). 반대 근거도 함께 넣고, 계산 근거는 지금 조건과 다른지 표시한다."""
    out: list[dict[str, Any]] = []
    c = r.get("conditions")
    for e in h["evidence"][-EVIDENCE_PER_HYPOTHESIS:]:
        item: dict[str, Any] = {"id": f"{h['id']}/{e['id']}", "역할": e["role"], "종류": e["kind"], "자료 출처": EV_ORIGIN_LABEL[ev_origin(e)], "확인 수준": EV_VERIFY_LABEL[ev_verification(e)], "설명": str(e.get("text", ""))[:EVIDENCE_TEXT_MAX]}
        if e.get("unit"):
            item["단위"] = str(e["unit"])[:20]
        if e.get("observed_at"):
            item["관측 시각"] = str(e["observed_at"])[:40]
        if e.get("source"):
            item["출처"] = str(e["source"])[:60]
        if e.get("result_id"):
            item["계산 결과"] = e["result_id"]
            run = next((x for x in rec.get("runs", []) if x.get("result_id") == e["result_id"]), None)
            if run and c and run.get("inputs"):
                i = run["inputs"]
                diff = [n for n, a, b in (("재료", i["material"]["name"], c["material"]["name"]), ("하중", i["load_n"], c["load_n"]), ("하중 면", i["load_face"], c["load_face"])) if a != b]
                item["현재 조건과 다른 항목"] = diff
        out.append(item)
    return out


def _context(rec: dict[str, Any], r: dict[str, Any], refs: list[dict[str, Any]]) -> str:
    sel = r["selection"]
    ctx: dict[str, Any] = {"검토": f"{r['badge']} · {r['name']}", "대상": rec["name"], "위치": {"종류": sel["kind"], "부위": sel["part_name"], "면 이름": gt.FACE_LABEL.get(sel["face"], sel["face"])}}
    try:
        ctx["위치 측정값"] = gt.facts(rec, sel["part_id"])
    except gt.TargetError:
        pass
    if r.get("purpose"):
        ctx["검토 목적"] = r["purpose"]
    c = r.get("conditions")
    if c:
        ctx["이 검토의 계산 조건"] = {"재료": c["material"]["name"], "E_MPa": c["material"]["E_MPa"], "nu": c["material"]["nu"], "하중_N": c["load_n"], "하중 면": c["load_face"]}
    last = next((x for x in reversed(rec.get("runs", [])) if x.get("review_id") == r["review_id"] and x.get("state") == "done"), None)
    if last:
        cur = gt.current_fingerprint({**rec, "conditions": c}) if c else None
        ctx["이 검토의 마지막 계산 결과(계산기 출력)"] = {"result_id": last["result_id"], "현재 조건과 같은 입력": last["fingerprint"] == cur, **last["summary"]}
    if r.get("hypotheses"):
        ctx["이 검토의 가설"] = [{"id": h["id"], "주장": h["claim"], "판정": h["status"], "지지": sum(e["role"] == "support" for e in h["evidence"]), "반대": sum(e["role"] == "oppose" for e in h["evidence"]),
                              "부족": sum(e["role"] == "insufficient" for e in h["evidence"]), "근거": _evidence_for_context(rec, r, h)} for h in r["hypotheses"]]
    sv = rec.get("solver") or {}
    ctx["계산 지원"] = {"지원": bool(sv.get("supported")), "범위": gt.SUPPORT_RANGE}
    if refs:
        ctx["명시적으로 참조한 다른 검토(요약만)"] = [{"검토": f"{x['badge']} · {x['name']}", "위치": x["selection"]["part_name"], "최근 대화 질문": [m["text"] for m in x["thread"] if m["role"] == "user"][-2:]} for x in refs]
    return json.dumps(ctx, ensure_ascii=False)


_EV_REF = re.compile(r"(?<![A-Za-z0-9_])(?:h\d+/)?e\d+(?![A-Za-z0-9_])")      # 한글 조사가 붙어도(h1/e1은) 찾도록 ASCII 경계만 쓴다
_NEG = ("아닙니다", "아니", "않", "없", "아닌", "대신", "구분")
_CLAUSE_SPLIT = re.compile(r"(?<=며)\s+|(?<=지만)\s+|(?<=는데)\s+|(?<=고)\s+|[;]\s*|\s+그리고\s+|\s+하지만\s+")        # 한 문장 안의 절 경계(앞 절의 부정이 뒤 절의 주장을 가리지 않도록)
_MEAS_CLAIM = re.compile(r"측정(?!하|해|할)")                       # '측정해 보세요' 같은 제안·방법 설명(측정하·측정해·측정할)은 사실 주장이 아니다
_MEAS_ASK = ("하면", "하세요", "해 주", "해 보", "할 수", "필요", "예정", "권장", "제안", "싶")
_NUM_UNIT = re.compile(r"\d+(?:\.\d+)?\s*(?:MPa|GPa|kPa|Pa|mm|um|μm|N|kN|K|℃|°C|%|mm2|mm²)")


def _evidence_index(ctx_json: str) -> dict[str, dict[str, Any]]:
    """모델에 실제로 보낸 근거 목록에서 전체 ID(h1/e1)와 유일한 짧은 ID(e1)를 찾는 표."""
    idx: dict[str, dict[str, Any]] = {}
    short: dict[str, list[dict[str, Any]]] = {}
    for h in json.loads(ctx_json).get("이 검토의 가설", []):
        for e in h.get("근거", []):
            idx[e["id"]] = e
            short.setdefault(e["id"].split("/")[-1], []).append(e)
    for k, v in short.items():
        if len(v) == 1:
            idx.setdefault(k, v[0])
    return idx


def validate_reply(reply: str, ctx_json: str) -> list[dict[str, str]]:
    """답변이 근거 ID와 출처 종류를 지키는지 본다(절 단위).
    ① 없는 ID 인용 ② 두 가설에 같은 짧은 ID(e1)가 있는데 전체 ID 없이 쓴 경우 ③ 계산·합성·AI·출처 미상 근거를 '측정'이라 부르는 절
    ④ 근거 ID 없이 '측정값은 10 MPa'처럼 측정 사실을 단정하는 절(사용자가 제공한 측정 근거의 숫자와 같으면 허용).
    부정(아닙니다·없으며)은 같은 절 안에 있을 때만 그 절을 면제한다. 수치의 물리적 타당성과 모든 자연어 사실의 검증은 이 검사의 범위가 아니다."""
    idx = _evidence_index(ctx_json)
    full_short = {k.split("/")[-1] for k in idx}
    counts: dict[str, int] = {}
    meas_nums: set[str] = set()
    for h in json.loads(ctx_json).get("이 검토의 가설", []):
        for e in h.get("근거", []):
            k = e["id"].split("/")[-1]
            counts[k] = counts.get(k, 0) + 1
            if e.get("자료 출처") == EV_ORIGIN_LABEL["user_measurement"]:
                meas_nums.update(re.sub(r"\s+", "", m) for m in _NUM_UNIT.findall(str(e.get("설명", ""))))
    ambiguous = {k for k, n in counts.items() if n > 1}
    issues: list[dict[str, str]] = []
    for sent in re.split(r"(?<=[.!?。])\s+|\n+", reply):
        for ref in _EV_REF.findall(sent):
            if ref not in idx and ref not in full_short:
                issues.append({"kind": "unknown_evidence_id", "id": ref})
            elif "/" not in ref and ref in ambiguous:
                issues.append({"kind": "ambiguous_evidence_id", "id": ref})
        last_refs: list[str] = []
        for clause in _CLAUSE_SPLIT.split(sent):
            refs = _EV_REF.findall(clause)
            if refs:
                last_refs = refs
            if not _MEAS_CLAIM.search(clause) or any(n in clause for n in _NEG) or any(n in clause for n in _MEAS_ASK):
                continue
            for ref in refs or last_refs:
                e = idx.get(ref)
                if e and e.get("자료 출처") != EV_ORIGIN_LABEL["user_measurement"]:
                    issues.append({"kind": "origin_mislabeled_as_measurement", "id": ref, "actual": str(e.get("자료 출처"))})
            if not refs and not last_refs:
                nums = [re.sub(r"\s+", "", m) for m in _NUM_UNIT.findall(clause)]
                if nums and not all(n in meas_nums for n in nums):
                    issues.append({"kind": "unsourced_measurement_claim", "id": nums[0]})
    seen, out = set(), []
    for i in issues:
        k = (i["kind"], i["id"])
        if k not in seen:
            seen.add(k)
            out.append(i)
    return out


def _fallback_reply(ctx_json: str, issues: list[dict[str, str]]) -> str:
    """검증을 통과하지 못한 답변 대신, 저장된 근거 정보만으로 만든 확인 가능한 요약."""
    lines = ["근거 출처 표기를 확인하지 못해 AI의 자유 답변 대신 저장된 근거 정보를 그대로 보여 드립니다(" + ", ".join(sorted({i["kind"] for i in issues})) + ")."]
    for h in json.loads(ctx_json).get("이 검토의 가설", []):
        for e in h.get("근거", []):
            lines.append(f"· {e['id']} [{e['역할']}] {e['자료 출처']} · {e['확인 수준']}: {e['설명']}")
    return "\n".join(lines)[:1200]


def chat(tid: str, review_id: Any, text: str, provider: Any, request_id: str = "", refs: Any = None) -> dict[str, Any]:
    """이 검토의 후속 질문. 이 검토의 이전 대화·조건·근거만 보낸다(다른 검토는 refs로 명시했을 때 요약만). 응답은 입력 개정과 함께 이 검토 스레드에만 기록한다."""
    text = (text or "").strip()[:500]
    if not text:
        raise ReviewError("메시지가 비었습니다")
    request_id = str(request_id or "")[:64]
    snap: dict[str, Any] = {}

    def add_user(rec: dict[str, Any]) -> None:
        r = _find(rec, review_id)
        if request_id:
            dup = next((m for m in r["thread"] if m.get("request_id") == request_id and m["role"] == "user"), None)
            if dup:
                snap["dup"] = True
                return
        others = [x for x in rec["reviews"] if x["review_id"] in (refs or []) and x["review_id"] != review_id]
        snap["history"] = [(m["role"], m["text"]) for m in r["thread"]][-12:]
        snap["ctx"] = _context(rec, r, others)
        snap["used_evidence"] = [e["id"] for h in json.loads(snap["ctx"]).get("이 검토의 가설", []) for e in h["근거"]]
        snap["input_rev"] = r["rev"]
        r["thread"].append({"role": "user", "text": text, "at": gt._now(), "request_id": request_id, "input_rev": r["rev"], "target_revision": int(rec["revision"]) + 1})
    rec, _ = gt._mutate(tid, add_user)
    if snap.get("dup"):
        r = _find(rec, review_id)
        return {"duplicate": True, "review_id": review_id, "thread": r["thread"], "revision": rec["revision"]}
    if provider is None:
        reply, mode = "AI 연결이 없어 답하지 못했습니다. 메모나 가설 근거로 남기면 저장됩니다.", "no_provider"
    else:
        from cont_models.llm import Message
        sysmsg = ("당신은 CAD 검토 보조입니다. 지금은 하나의 검토 창(독립 문맥)에 답합니다. 아래 '사실 묶음'만 사실로 쓰세요. 단위가 '미확정'이면 치수를 실제 길이로 말하지 마세요. "
                  "응력·변위 같은 물리 수치는 '마지막 계산 결과(계산기 출력)'에 있는 값만 인용하고 없으면 지어내지 말고 계산이 필요하다고 답하세요. 계산이 지원되지 않으면 '계산 미지원'이라고 답하세요. "
                  "'현재 조건과 같은 입력'이 false인 결과는 이전 조건의 결과라고 밝히세요. 근거마다 '자료 출처'가 있습니다. 출처가 '계산 결과'·'시험용 합성 자료'·'AI가 만든 설명'인 근거를 '측정'이라고 부르지 말고, '사용자 제공 측정(확인 전)'도 검증된 실측이라고 하지 마세요. 근거를 인용할 때는 사실 묶음에 있는 ID만 쓰세요. 원인을 단정하지 말고 가설의 지지 근거와 반대 근거를 함께 비교하며 가설과 구분할 관측을 제안하세요. 사실 묶음: " + snap["ctx"])
        msgs = [Message("system", sysmsg)] + [Message("assistant" if ro == "assistant" else "user", t) for ro, t in snap["history"]] + [Message("user", text)]
        try:
            resp = provider.complete(msgs)
            reply, mode = (getattr(resp, "text", None) or str(resp))[:1200], "provider"
            issues = validate_reply(reply, snap["ctx"])
            if issues:                                                              # 한 번만 고쳐 쓰게 하고, 그래도 어긋나면 저장된 근거 정보로 대체한다
                fix = Message("system", "직전 답변이 근거 규칙을 어겼습니다: " + json.dumps(issues, ensure_ascii=False) + ". 사실 묶음에 있는 근거 ID만 쓰고 근거의 '자료 출처'를 그대로 표기해 다시 답하세요.")
                resp2 = provider.complete(msgs + [Message("assistant", reply), fix])
                reply2 = (getattr(resp2, "text", None) or str(resp2))[:1200]
                issues2 = validate_reply(reply2, snap["ctx"])
                snap["validation"] = {"first": issues, "retry": issues2, "retried": True}
                if issues2:
                    reply, mode = _fallback_reply(snap["ctx"], issues2), "evidence_fallback"
                else:
                    reply, mode = reply2, "provider_retry"
            else:
                snap["validation"] = {"first": [], "retried": False}
        except Exception as e:
            reply, mode = f"AI 호출에 실패했습니다: {type(e).__name__}", "provider_error"

    def add_reply(rec: dict[str, Any]) -> None:
        r = _find(rec, review_id)                                                   # 지금 활성인 창이 아니라 원래 검토 ID에 덧붙인다
        r["thread"].append({"role": "assistant", "text": reply, "at": gt._now(), "mode": mode, "request_id": request_id, "input_rev": snap["input_rev"],
                            "answered_after_rev": r["rev"], "stale_input": r["rev"] != snap["input_rev"], "used_evidence": snap.get("used_evidence", []), "validation": snap.get("validation")})
    rec, _ = gt._mutate(tid, add_reply)
    return {"reply": reply, "mode": mode, "review_id": review_id, "input_rev": snap["input_rev"], "revision": rec["revision"]}


# ------------------------------------------------------------------ 조건·가설·배치
def set_conditions(tid: str, review_id: Any, params: dict[str, Any], base: Any = None) -> dict[str, Any]:
    """이 검토의 조건만 바꾼다(다른 검토 불변). 결과는 새 계산 전까지 이전 조건 결과가 된다. 계산하지 않는다."""
    def f(rec: dict[str, Any]) -> None:
        r = _find(rec, review_id)
        if not (rec.get("solver") or {}).get("supported"):
            raise gt.TargetError("이 대상에는 계산 조건이 없습니다(계산 미지원)")
        _check_field(r.get("conditions"), base, int(rec["revision"]))
        c = gt._norm_conditions(rec, params, r["selection"]["part_id"])
        link, sc = r.get("cond_link") or {}, (rec.get("shared_conditions") or {}).get((r.get("cond_link") or {}).get("shared_id"))
        if sc and not link.get("override"):                                    # 공유 재료를 따르는 검토는 재료를 몰래 바꾸지 못한다: [이 검토만]을 먼저 정한다
            same = gt.current_fingerprint({**rec, "conditions": {**c, "rev": 0}}) == gt.current_fingerprint({**rec, "conditions": {**gt._norm_conditions(rec, {**params, **sc["value"]}, r["selection"]["part_id"]), "rev": 0}})
            if not same:
                raise ReviewError("이 검토는 공유 재료를 따릅니다. 재료를 바꾸려면 [이 검토만 바꾸기]를 먼저 고르거나 공유 설정에서 바꾸세요")
        r["rev"] += 1
        r["conditions"] = _cond(c, params, int(rec["revision"]) + 1)          # 충돌 검사는 대상 개정 기준(gen_target과 같은 규칙)
    rec, _ = gt._mutate(tid, f)
    return _view(rec, _find(rec, review_id))


def hypothesis(tid: str, review_id: Any, op: str, body: dict[str, Any]) -> dict[str, Any]:
    """가설 관리: add(주장·전제·예상 관찰·구분할 시험) / evidence(지지·반대·부족·참고 근거 추가) / status(사용자가 판정, 그때의 조건 지문을 함께 기록)."""
    def f(rec: dict[str, Any]) -> None:
        r = _find(rec, review_id)
        hs = r.setdefault("hypotheses", [])
        if op == "add":
            claim = str(body.get("claim") or "").strip()[:300]
            if not claim:
                raise ReviewError("가설 주장이 비었습니다")
            if len(hs) >= 12:
                raise ReviewError("가설은 검토 하나에 12개까지입니다")
            hs.append({"id": "h%d" % (len(hs) + 1), "claim": claim, "premise": str(body.get("premise") or "")[:300], "expected": str(body.get("expected") or "")[:300],
                       "test": str(body.get("test") or "")[:300], "status": "unverified", "evidence": [], "history": [], "created_at": gt._now()})
            return
        h = next((x for x in hs if x["id"] == body.get("hyp_id")), None)
        if h is None:
            raise ReviewError("그 가설이 이 검토에 없습니다")
        if op == "evidence":
            role, kind = body.get("role"), body.get("kind") or "observation"
            if role not in EV_ROLES or kind not in EV_KINDS:
                raise ReviewError("근거 역할은 지지·반대·부족·참고, 종류는 관찰·AI·계산·측정·시험용 합성 중에서 고르세요")
            t = str(body.get("text") or "").strip()[:400]
            if not t:
                raise ReviewError("근거 내용이 비었습니다")
            ev = {"id": "e%d" % (len(h["evidence"]) + 1), "role": role, "kind": kind, "text": t, "at": gt._now(), "source": str(body.get("source") or "")[:120]}
            ev["origin_kind"] = EV_ORIGIN[kind]
            ev["verification_state"] = "engine_run" if kind == "calc" else "unverified"
            if body.get("unit"):
                ev["unit"] = str(body["unit"]).strip()[:20]
            if body.get("observed_at"):
                ev["observed_at"] = str(body["observed_at"]).strip()[:40]
            if kind == "calc":
                rid = str(body.get("result_id") or "")
                run = next((x for x in rec["runs"] if x.get("result_id") == rid and x.get("state") == "done"), None)
                if not run:
                    raise ReviewError("계산 근거는 이 대상에 있는 결과 ID여야 합니다")
                ev["result_id"], ev["fingerprint"] = rid, run["fingerprint"]
            h["evidence"].append(ev)
            if h["status"] == "unverified":
                h["status"] = "reviewing"
        elif op == "status":
            st = body.get("status")
            if st not in HYP_STATUS:
                raise ReviewError("판정은 미검증·검토 중·지지·기각·유보 중에서 고르세요")
            c = r.get("conditions")
            cur = gt.current_fingerprint({**rec, "conditions": c}) if c else None
            h["history"].append({"at": gt._now(), "from": h["status"], "to": st, "basis": {"conditions_fingerprint": cur, "evidence_count": len(h["evidence"]),
                                                                                         "note": str(body.get("note") or "")[:200]}})
            h["status"] = st
        else:
            raise ReviewError("알 수 없는 가설 동작입니다")
        r["rev"] += 0                                                                 # 가설 변경은 조건 개정을 올리지 않는다
    rec, _ = gt._mutate(tid, f)
    return _view(rec, _find(rec, review_id))


def layout(tid: str, panels: Any, active: Any = None, base: Any = None) -> dict[str, Any]:
    """창 배치(위치·크기·접기·열림·도킹)와 활성 창. 검토·조건·실행에는 영향을 주지 않는다."""
    if not isinstance(panels, dict):
        raise ReviewError("배치 형식이 올바르지 않습니다")

    def f(rec: dict[str, Any]) -> None:
        lay = rec.setdefault("layout", {"rev": 0, "panels": {}, "active": None})
        ids = {r["review_id"] for r in rec.get("reviews", [])}
        for k, v in panels.items():
            if k not in ids or not isinstance(v, dict):
                continue
            cur = lay["panels"].setdefault(k, {"open": True, "docked": False, "collapsed": None, "x": 0.05, "y": 0.06, "w": 0.27})
            for key in ("open", "docked", "collapsed", "floating"):
                if key in v:
                    cur[key] = bool(v[key])
            for key in ("x", "y", "w", "width", "height"):
                if key in v:
                    try:
                        value = float(v[key])
                    except (TypeError, ValueError, OverflowError):
                        pass
                    else:
                        if math.isfinite(value):
                            cur[key] = max(0.0, min(1.0, value))
        if active is not None and (active in ids or active == ""):
            lay["active"] = active or None
        if any(isinstance(v, dict) and "floating" in v for v in panels.values()):
            lay["presentation_version"] = 2      # 사용자가 표시 방식을 바꿨을 때만 기록한다(열람만으로는 저장하지 않는다)
        lay["rev"] = int(lay.get("rev", 0)) + 1
    rec, _ = gt._mutate(tid, f)
    return {"layout": rec["layout"], "revision": rec["revision"]}


# ------------------------------------------------------------------ 계산(명시 요청, 비동기, 취소 가능)
def calc_start(tid: str, review_id: Any, params: dict[str, Any], request_id: str) -> dict[str, Any]:
    request_id = str(request_id or "")[:64]
    if not request_id:
        raise ReviewError("요청 ID(request_id)가 필요합니다(같은 요청의 중복 계산을 막습니다)")
    rec = gt._read(tid)
    r = _find(rec, review_id)
    if not _view(rec, r)["valid"]:
        raise ReviewError("CAD 원본이 바뀌어 이 위치를 확인할 수 없습니다(재연결 필요). 계산하지 않았습니다")
    dup = next((x for x in rec["runs"] if x.get("review_id") == review_id and x.get("request_id") == request_id), None)
    if dup:
        return {"duplicate": True, "run": dup, "review_id": review_id}
    use = dict(params) if params else _params_of(r)
    prep = gt.prepare(rec, r["selection"]["part_id"], use)
    c = prep["c"]
    holder: dict[str, Any] = {}

    def f(rec2: dict[str, Any]) -> None:
        r2 = _find(rec2, review_id)
        again = next((x for x in rec2["runs"] if x.get("review_id") == review_id and x.get("request_id") == request_id), None)
        if again:
            holder["run"], holder["dup"] = again, True
            return
        r2["rev"] += 1
        r2["conditions"] = _cond(c, use, int(rec2["revision"]) + 1)
        base = {"run_id": gt._run_id(rec2), "review_id": review_id, "request_id": request_id, "at": gt._now(), "part_id": r2["selection"]["part_id"], "fingerprint": prep["fp"],
                "inputs": prep["inputs"], "input_rev": r2["rev"], "selection_ref": r2["selection"]["ref_id"], "target_revision_at_start": int(rec2["revision"]) + 1,
                "shared_rev_at_run": (r2.get("cond_link") or {}).get("shared_rev")}
        done = gt.reusable_run(rec2, prep["fp"])
        if done:                                                                      # 같은 입력의 결과가 이미 있고 파일이 온전하다: 다시 풀지 않고, 새 계산처럼 복사하지도 않고 참조로 잇는다
            run = {**base, "state": "done", "result_id": done["result_id"], "reused_from": done["run_id"], "summary": done["summary"], "equilibrium": done["equilibrium"], "mesh": done["mesh"],
                   "reference": done["reference"], "engine": done["engine"], "result_file": done["result_file"], "result_sha256": done.get("result_sha256"), "scope_note": done["scope_note"], "saved_at_revision": int(rec2["revision"]) + 1, "seconds": 0}
        else:
            run = {**base, "state": "running", "started_at": gt._now()}
        rec2["runs"].append(run)
        if run["state"] == "done" and r2.get("needs_recalc"):                  # 같은 입력의 온전한 결과를 그대로 다시 쓴 경우: 지금 조건의 결과가 있으므로 해제한다
            r2.pop("needs_recalc", None)
        holder["run"], holder["fresh"] = run, run["state"] == "running"
        if holder["fresh"]:
            _STARTED[f"{tid}/{run['run_id']}"] = time.time()
    rec2, _ = gt._mutate(tid, f)
    run = holder["run"]
    if holder.get("fresh"):
        threading.Thread(target=_execute, args=(tid, run["run_id"], prep, gt.current_project()), daemon=True).start()
    return {"started": bool(holder.get("fresh")), "duplicate": bool(holder.get("dup")), "run": run, "review_id": review_id, "request_id": request_id}


def _params_of(r: dict[str, Any]) -> dict[str, Any]:
    c = r.get("conditions")
    if not c or not c.get("params"):
        raise ReviewError("이 검토에 조건이 없습니다. 재료·하중·하중 면을 먼저 정하세요")
    return dict(c["params"])


def _execute(tid: str, run_id: str, prep: dict[str, Any], project: str = "") -> None:
    with gt.project_scope(project):
        _execute_inner(tid, run_id, prep)


def _execute_inner(tid: str, run_id: str, prep: dict[str, Any]) -> None:
    key = f"{tid}/{run_id}"
    out: dict[str, Any]
    t0 = time.time()
    with _CALC_SLOTS:
        try:
            cur = gt._read(tid)
            st = next((x for x in cur["runs"] if x.get("run_id") == run_id), {}).get("state")
            if st != "running":
                def g(rec: dict[str, Any]) -> None:
                    run = next((x for x in rec["runs"] if x.get("run_id") == run_id), None)
                    if run and run["state"] == "cancel_requested":
                        run.update(state="cancelled", engine_stopped=True, finished_at=gt._now())
                _finalize(tid, key, g)
                return
            with tempfile.TemporaryDirectory() as td:
                p = subprocess.Popen([sys.executable, "-m", "cont.view.phys3d.gen_calc"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=td, env=gt._env())
                _PROCS[key] = p
                try:
                    so, se = p.communicate(json.dumps(prep["job"]), timeout=240)
                    out = json.loads(so or "{}") if so else {"ok": False, "error": (se or "")[-160:] or "작업자가 결과 없이 끝났습니다"}
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.communicate()
                    out = {"ok": False, "error": "시간 초과(240초)"}
                except ValueError:
                    out = {"ok": False, "error": "결과를 해석하지 못했습니다"}
        except Exception as e:
            out = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:160]}"}
        finally:
            _PROCS.pop(key, None)                           # 실행 표시(_STARTED)는 여기서 지우지 않는다: 최종 상태를 저장하는 같은 잠금 안에서 지운다(_finalize)
    secs = round(time.time() - t0, 2)
    if out.get("ok"):
        try:
            saved_sha = gt.save_result_file(tid, prep, out)
        except Exception as e:
            out = {"ok": False, "error": "결과 파일을 저장하지 못했습니다(" + type(e).__name__ + ")"}
        else:
            if saved_sha:                                   # 실제로 파일 해시를 돌려받은 경우에만 복구 기록을 남긴다(파일이 없는데 기록만 있는 상태를 만들지 않는다)
                _write_journal(tid, run_id, prep, out, secs)

    def f(rec: dict[str, Any]) -> None:
        run = next((x for x in rec["runs"] if x.get("run_id") == run_id), None)
        if run is None:
            return
        if run["state"] in ("cancel_requested", "cancelled"):                       # 취소 뒤에 도착한 결과: 이력에 '늦은 결과'로만 남기고 결과로 쓰지 않는다
            run["state"] = "cancelled"
            run["late_result_discarded"] = bool(out.get("ok"))
            run["engine_stopped"] = not out.get("ok")
            run["finished_at"] = gt._now()
            return
        if not out.get("ok"):
            run.update(state="failed", reason=out.get("error", "알 수 없는 오류"), finished_at=gt._now())
            return
        full = gt.run_record(rec, prep, out, tid, secs)
        for k in ("summary", "equilibrium", "mesh", "reference", "engine", "seconds", "result_id", "result_file", "scope_note"):
            run[k] = full[k]
        run["result_sha256"] = full.get("result_sha256")
        run.update(state="done", saved_at_revision=int(rec["revision"]) + 1, finished_at=gt._now())
        # 조건이 그 사이 바뀌었으면 이 결과는 '이전 조건' 결과다(최신 결과로 오인하지 않도록 표시한다)
        r = next((x for x in rec["reviews"] if x["review_id"] == run["review_id"]), None)
        cur = gt.current_fingerprint({**rec, "conditions": r.get("conditions")}) if r and r.get("conditions") else None
        run["current_when_finished"] = cur == run["fingerprint"]
        if r and r.get("needs_recalc") and run["current_when_finished"]:       # 지금 조건으로 계산한 결과가 생겼을 때만 '다시 계산 필요'를 해제한다(옛 조건의 늦은 결과는 해제하지 못한다)
            r.pop("needs_recalc", None)
    _finalize(tid, key, f)


def _journal_path(tid: str, run_id: str) -> Any:
    return gt.root() / f"{tid}.{run_id}.recovery.json"


def _write_journal(tid: str, run_id: str, prep: dict[str, Any], out: dict[str, Any], secs: float) -> None:
    """결과 파일을 쓴 직후, 최종 상태를 저장하기 전에 복구 기록을 남긴다. 서버가 그 사이에 죽어도 같은 결과를 솔버 없이 게시할 수 있게 한다. 쓰지 못해도 계산은 계속된다."""
    try:
        rec = {"run_id": run_id, "fingerprint": prep["fp"], "rid": prep["rid"], "inputs": prep["inputs"], "secs": secs, "result_sha256": out.get("_result_sha256"),
               "out": {k: out.get(k) for k in gt._BOUND}}
        gt._atomic(_journal_path(tid, run_id), json.dumps(rec, ensure_ascii=False).encode())
    except Exception:
        pass


def _recover_from_journal(tid: str, rec: dict[str, Any], x: dict[str, Any]) -> str:
    """최종 상태 없이 남은 running 실행을 복구 기록으로 done에 올린다. 결과 파일의 해시·요약·입력 지문이 모두 맞을 때만. 솔버는 부르지 않는다.
    성공이면 빈 문자열, 아니면 이유 분류: no_journal · journal_unreadable · fingerprint_mismatch · file_missing · file_changed · ledger_mismatch."""
    try:
        j = json.loads(_journal_path(tid, x["run_id"]).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "no_journal"
    except (OSError, ValueError):
        return "journal_unreadable"
    try:
        if j.get("run_id") != x["run_id"] or j.get("fingerprint") != x.get("fingerprint") or gt._fp(j["inputs"]) != x["fingerprint"] or not j.get("result_sha256"):
            return "fingerprint_mismatch"
        try:
            raw = (gt.root() / f"{tid}.{j['rid']}.result.json").read_bytes()
        except OSError:
            return "file_missing"
        if hashlib.sha256(raw).hexdigest() != j["result_sha256"]:
            return "file_changed"
        body = json.loads(raw.decode("utf-8"))
        if any(body.get("bound", {}).get(k) != j["out"].get(k) for k in gt._BOUND):
            return "ledger_mismatch"
        full = gt.run_record(rec, {"rid": j["rid"], "fp": j["fingerprint"], "inputs": j["inputs"]}, {**j["out"], "_result_sha256": j["result_sha256"]}, tid, j["secs"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return "journal_unreadable"
    for k in ("summary", "equilibrium", "mesh", "reference", "engine", "seconds", "result_id", "result_file", "result_sha256", "scope_note"):
        x[k] = full[k]
    r = next((q for q in rec["reviews"] if q["review_id"] == x.get("review_id")), None)
    cur = gt.current_fingerprint({**rec, "conditions": r.get("conditions")}) if r and r.get("conditions") else None
    x.update(state="done", saved_at_revision=int(rec["revision"]) + 1, finished_at=gt._now(), recovered=True, current_when_finished=cur == x["fingerprint"])
    return ""


_RECOVER_WHY = {"journal_unreadable": "복구 기록을 읽을 수 없음", "fingerprint_mismatch": "복구 기록의 입력이 실행과 맞지 않음", "file_missing": "결과 파일이 없음",
                "file_changed": "결과 파일이 저장 당시와 다름", "ledger_mismatch": "결과 파일과 실행 기록의 요약이 다름"}


def _finalize(tid: str, key: str, fn: Any) -> None:
    """Keep execution ownership through both persistence attempts.

    The target lock is an RLock: _mutate takes the same lock recursively.
    Error evidence is recorded before releasing ownership, under that lock.
    """
    with gt._lock(tid):
        last = ""
        for _ in range(2):
            try:
                gt._mutate(tid, fn)
            except Exception as e:
                last = type(e).__name__
            else:
                _FINAL_ERR.pop(key, None)
                _STARTED.pop(key, None)
                return
        _FINAL_ERR[key] = last
        _STARTED.pop(key, None)


def cancel(tid: str, run_id: Any) -> dict[str, Any]:
    """취소 요청과 엔진 중단 확인을 구분한다: 요청은 즉시 기록하고, 작업자 프로세스를 멈춘 뒤 cancelled로 바꾼다. 이미 끝난 실행은 취소하지 않는다."""
    holder: dict[str, Any] = {}

    def f(rec: dict[str, Any]) -> None:
        run = next((x for x in rec["runs"] if x.get("run_id") == run_id), None)
        if run is None:
            raise ReviewError("그 실행이 없습니다")
        if run["state"] != "running":
            holder["already"] = run["state"]
            return
        run["state"] = "cancel_requested"
        run["cancel_requested_at"] = gt._now()
        holder["ok"] = True
    rec, _ = gt._mutate(tid, f)
    if holder.get("ok"):
        p = _PROCS.get(f"{tid}/{run_id}")
        if p and p.poll() is None:
            p.kill()
    run = next(x for x in gt._read(tid)["runs"] if x.get("run_id") == run_id)
    return {"run": run, "cancel_requested": bool(holder.get("ok")), "already": holder.get("already")}


def reconcile(tid: str) -> None:
    """서버가 다시 시작해 작업자가 사라진 running 실행을 'interrupted'로 바꾼다(결과를 지어내지 않는다)."""
    with gt._lock(tid):
        rec = gt._read(tid)
        ch = False
        for x in rec.get("runs", []):
            if not x.get("run_id"):
                continue                                    # 실행 번호가 생기기 전의 옛 기록(실패·미지원 표시뿐): 진행 중 실행이 아니므로 건드리지 않는다
            k = f"{tid}/{x['run_id']}"
            why = ""
            if x.get("state") == "running" and k not in _STARTED:
                why = _recover_from_journal(tid, rec, x)
                if not why:
                    ch = True                               # 결과 파일이 온전히 남아 있으면 같은 결과를 게시한다(취소를 요청한 실행은 제외: 취소가 먼저)
                    continue
            if x.get("state") in ("running", "cancel_requested") and k not in _STARTED:
                was_cancel = x["state"] == "cancel_requested"
                x["state"] = "interrupted"
                x["reason"] = ("최종 상태를 저장하지 못해 계산이 마무리되지 않았습니다(" + _FINAL_ERR[k] + ", 결과 없음)") if k in _FINAL_ERR else "서버가 다시 시작되어 계산이 중단되었습니다(결과 없음)"
                if why in _RECOVER_WHY:
                    x["reason"] = "완료된 결과를 복구하지 못했습니다(" + _RECOVER_WHY[why] + "). 자동으로 다시 계산하지 않습니다"
                    x["recover_failed"] = why
                if was_cancel:
                    x["reason"] += " · 취소를 요청한 뒤였습니다"
                ch = True
        if ch:
            gt._write(rec)


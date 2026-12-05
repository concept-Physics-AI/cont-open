"""이름 붙인 검토(review) 묶음: 같은 프로젝트의 같은 CAD(Studio 결과 개정)를 가리키는 여러 검토를 독립된 Physics 세션으로 보관한다.

- 검토 하나 = Physics 세션 하나(조건·선택·대화·결과·실행정보는 세션이 따로 가진다). 이 모듈은 서버가 발급한 검토 ID(rvw-…)·표시 이름·세션 ID·출처만 프로젝트 파일에 둔다.
  CAD 원본·불변 개정은 세션의 link(Studio 결과 ID·개정·해시)로 참조만 공유하고 복사하지 않는다.
- 만들기·복제·이름 바꾸기·목록·비교는 **계산·모형 호출을 하지 않는다**. 복제는 조건·선택·대화를 복사하고 결과는 가져오지 않는다(출처만 기록, 새 계산처럼 표시하지 않음).
- 오래됨 판정은 세션이 가진 서버 판정(result_validity)을 그대로 읽는다. 조건을 바꾼 검토만 오래됨이 되고 다른 검토는 그대로다. 읽기가 파일을 쓰지 않는다.
- 프로젝트 범위: 세션의 link.project_id가 요청 프로젝트와 같을 때만 담거나 읽는다. 이 계층에는 사용자 신원이 없다(로그인은 앞단 게이트웨이): 접근 통제는 프로젝트 단위이고 검토·세션 ID는 추측할 수 없는 값이다.
- 비교: 같은 프로젝트·같은 양·같은 단위·같은 Studio 형상 개정일 때만 저장된 최대값의 차이를 보여 준다. 그 밖에는 이유를 적고 차이를 계산하지 않는다(다른 메시·형상의 지점별 차이 없음).
"""
from __future__ import annotations

import copy
import json
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from cont.view.phys3d import ref_reader as rr, session, studio_read

SCHEMA = "cont.phys3d.reviews/1"
REVIEW_ID = re.compile(r"^rvw-[0-9a-f]{16}$")
MAX_REVIEWS = 12
MAX_NAME = 60
_LOCKS: dict[str, threading.Lock] = {}
_GLOCK = threading.Lock()


class ReviewError(ValueError):
    def __init__(self, msg: str, http: int = 400):
        super().__init__(msg)
        self.http = http


def _dir() -> Path:
    return session.data_dir().parent / "reviews"


def _check_project(project: Any) -> str:
    if not isinstance(project, str) or not rr._PROJECT.match(project):
        raise ReviewError("프로젝트 ID 형식이 맞지 않습니다")
    return project


def _lock(project: str) -> threading.Lock:
    with _GLOCK:
        return _LOCKS.setdefault(project, threading.Lock())


def _read(project: str) -> dict[str, Any]:
    p = _dir() / (project + ".json")
    if not p.is_file() or p.is_symlink():
        return {"schema": SCHEMA, "project_id": project, "reviews": []}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ReviewError("검토 목록 파일을 읽을 수 없습니다(원본은 그대로 두었습니다)", 422) from e
    if d.get("schema") != SCHEMA or d.get("project_id") != project or not isinstance(d.get("reviews"), list):
        raise ReviewError("알 수 없는 검토 목록 형식입니다(원본은 그대로 두었습니다)", 422)
    return d


def _write(project: str, doc: dict[str, Any]) -> None:
    d = _dir()
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".rvw.", suffix=".tmp", dir=str(d))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, d / (project + ".json"))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _name(v: Any) -> str:
    if not isinstance(v, str) or not v.strip() or len(v.strip()) > MAX_NAME:
        raise ReviewError("검토 이름은 1~%d자여야 합니다" % MAX_NAME)
    return v.strip()


def _linked_state(project: str, sid: Any) -> dict[str, Any]:
    st = session.read_state(sid if isinstance(sid, str) else "")
    if st is None:
        raise ReviewError("그 세션을 찾을 수 없습니다", 404)
    if (st.get("link") or {}).get("project_id") != project:
        raise ReviewError("이 세션은 요청한 프로젝트에 연결되어 있지 않아 검토로 담을 수 없습니다", 403)       # 내용은 싣지 않는다
    return st


def _entry(project: str, r: dict[str, Any]) -> dict[str, Any]:
    """한 검토의 요약(저장된 세션만 읽는다). 세션을 읽지 못하면 상태만 표시한다."""
    out = {"review_id": r["review_id"], "name": r["name"], "session_id": r["session_id"], "created_at": r.get("created_at"), "cloned_from": r.get("cloned_from"),
           "state": "ok", "revision": None, "geometry": None, "target_id": None, "has_result": False, "validity": None, "recompute_needed": False}
    try:
        body = session.load(r["session_id"])
    except session.SessionError as e:
        return {**out, "state": "unreadable", "reason": str(e)}
    st = body["state"]
    lk = st.get("link") or {}
    if lk.get("project_id") != project:
        return {**out, "state": "rejected", "reason": "프로젝트가 맞지 않습니다"}
    v = ((st.get("restore_check") or {}).get("validity") or {}).get("result") or {}       # 서버 판정(결과·조건 대조): state valid·stale·unknown·none
    cur = (st.get("result_refs") or {}).get("current")
    out.update({"revision": body.get("revision"), "geometry": lk.get("studio_result"), "target_id": (lk.get("world") or {}).get("target_id"),
                "has_result": bool(cur), "run_id": (cur or {}).get("run_id"), "validity": v.get("state"), "recompute_needed": bool(v.get("recompute_needed")),
                "kind": st.get("kind"), "pending": bool(st.get("link_pending"))})
    from cont.view.phys3d import review_runs
    out["run"] = review_runs.summary(project, r["review_id"])          # 이 검토의 서버 실행 상태(실행 중·완료·늦게 도착·실패)
    return out


def list_reviews(project: Any) -> dict[str, Any]:
    project = _check_project(project)
    doc = _read(project)
    return {"schema": SCHEMA, "project_id": project, "reviews": [_entry(project, r) for r in doc["reviews"]], "max_reviews": MAX_REVIEWS, "read_only": True,
            "note": "목록·비교는 계산·모형 호출을 하지 않습니다. 오래됨은 저장된 조건과 결과를 대조한 서버 판정입니다."}


def add(project: Any, session_id: Any, name: Any, cloned_from: dict[str, Any] | None = None) -> dict[str, Any]:
    project = _check_project(project)
    name = _name(name)
    _linked_state(project, session_id)
    with _lock(project):
        doc = _read(project)
        if len(doc["reviews"]) >= MAX_REVIEWS:
            raise ReviewError("검토는 프로젝트마다 %d개까지입니다. 쓰지 않는 검토를 정리한 뒤 만들어 주세요" % MAX_REVIEWS, 409)
        hit = next((r for r in doc["reviews"] if r["session_id"] == session_id), None)
        if hit is not None:                                      # 같은 세션을 다시 담아도 검토가 늘지 않는다(멱등)
            return {"review": _entry(project, hit), "created": False}
        r = {"review_id": "rvw-" + secrets.token_hex(8), "name": name, "session_id": session_id, "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "cloned_from": cloned_from}
        doc["reviews"].append(r)
        _write(project, doc)
    return {"review": _entry(project, r), "created": True}


def clone(project: Any, review_id: Any, name: Any) -> dict[str, Any]:
    """원본 검토의 조건·선택·대화를 복사한 새 세션을 만든다. 결과·실행 기록은 가져오지 않는다(계산하지 않음). 출처는 검토 ID·세션 개정으로 남긴다."""
    project = _check_project(project)
    name = _name(name)
    doc = _read(project)
    src = next((r for r in doc["reviews"] if r["review_id"] == review_id), None)
    if src is None:
        raise ReviewError("그 검토를 찾을 수 없습니다", 404)
    if len(doc["reviews"]) >= MAX_REVIEWS:
        raise ReviewError("검토는 프로젝트마다 %d개까지입니다" % MAX_REVIEWS, 409)
    body = session.load(src["session_id"])
    st = copy.deepcopy(body["state"])
    if (st.get("link") or {}).get("project_id") != project:
        raise ReviewError("프로젝트가 맞지 않습니다", 403)
    for k in ("result_refs", "saved_result", "restore_check", "run_ids", "runs", "run_info", "geom_version"):
        st.pop(k, None)
    saved = session.save(st)
    try:
        out = add(project, saved["id"], name, {"review_id": src["review_id"], "session_id": src["session_id"], "session_revision": body.get("revision")})
    except ReviewError:
        raise
    return out


def rename(project: Any, review_id: Any, name: Any) -> dict[str, Any]:
    project = _check_project(project)
    name = _name(name)
    with _lock(project):
        doc = _read(project)
        r = next((x for x in doc["reviews"] if x["review_id"] == review_id), None)
        if r is None:
            raise ReviewError("그 검토를 찾을 수 없습니다", 404)
        r["name"] = name
        _write(project, doc)
    return {"review": _entry(project, r)}


def remove(project: Any, review_id: Any) -> dict[str, Any]:
    """목록에서만 뺀다(세션·결과 파일은 지우지 않는다)."""
    project = _check_project(project)
    with _lock(project):
        doc = _read(project)
        n = len(doc["reviews"])
        doc["reviews"] = [x for x in doc["reviews"] if x["review_id"] != review_id]
        if len(doc["reviews"]) == n:
            raise ReviewError("그 검토를 찾을 수 없습니다", 404)
        _write(project, doc)
    return {"removed": review_id, "files_kept": True}


def _side(project: str, r: dict[str, Any]) -> dict[str, Any]:
    e = _entry(project, r)
    got = studio_read.read_for_studio(project, r["session_id"])
    rs = got.get("results") or {}
    res = rs.get("current") or rs.get("current_prior") or {}                  # 조건이 바뀐 검토는 '이전 조건의 마지막 유효 결과'를 보이되 오래됨으로 표시한다
    summ = res.get("summary") or {}
    return {"review_id": r["review_id"], "name": r["name"], "session_id": r["session_id"], "revision": e["revision"], "geometry": e["geometry"], "target_id": e["target_id"],
            "validity": e["validity"], "recompute_needed": e["recompute_needed"], "result_status": res.get("status"), "run_id": res.get("run_id"), "kind": res.get("kind"),
            "units": res.get("units"), "conditions": res.get("conditions"), "max_deflection_mm": summ.get("max_deflection_mm"), "max_at_x_mm": summ.get("max_at_x_mm"),
            "method": summ.get("method"), "calculated_at": res.get("calculated_at")}


def compare(project: Any, a_id: Any, b_id: Any) -> dict[str, Any]:
    """두 검토를 나란히 읽는다. 비교 가능할 때만 저장된 최대값의 차이를 낸다(저장값 뺄셈만, 계산·보간 없음)."""
    project = _check_project(project)
    if a_id == b_id:
        raise ReviewError("서로 다른 두 검토를 골라 주세요")
    doc = _read(project)
    ra = next((r for r in doc["reviews"] if r["review_id"] == a_id), None)
    rb = next((r for r in doc["reviews"] if r["review_id"] == b_id), None)
    if ra is None or rb is None:
        raise ReviewError("그 검토를 찾을 수 없습니다", 404)
    a, b = _side(project, ra), _side(project, rb)
    why: list[str] = []
    for s, lab in ((a, "A"), (b, "B")):
        if s["result_status"] != "ok":
            why.append(f"{lab}에 확인된 저장 결과가 없습니다")
        elif s["validity"] != "valid":
            why.append(f"{lab}의 결과가 현재 조건의 결과가 아닙니다({s['validity']})")
    if a["kind"] != b["kind"] or a["kind"] is None:
        why.append("계산 종류가 다릅니다")
    if a["units"] != b["units"] or not a["units"]:
        why.append("단위가 다르거나 기록되어 있지 않습니다")
    ga, gb = a["geometry"] or {}, b["geometry"] or {}
    if not a["target_id"] or a["target_id"] != b["target_id"]:                    # 같은 설계 대상(target)의 다른 개정끼리만 대응시킨다. 다른 대상은 자동 대응하지 않는다
        why.append("설계 대상이 다릅니다. 같은 대상의 다른 개정끼리만 비교합니다")
    geometry_changed = (ga.get("id"), ga.get("version"), ga.get("sha256")) != (gb.get("id"), gb.get("version"), gb.get("sha256"))
    for s, lab in ((a, "A"), (b, "B")):
        if not isinstance(s["max_deflection_mm"], (int, float)) or isinstance(s["max_deflection_mm"], bool):
            why.append(f"{lab}에 비교할 최대 처짐 값이 없습니다")
    out: dict[str, Any] = {"project_id": project, "a": a, "b": b, "comparable": not why, "why_not": sorted(set(why)), "read_only": True,
                           "level": "scalar", "geometry_changed": geometry_changed,
                           "geometry": {"a": {"id": ga.get("id"), "version": ga.get("version")}, "b": {"id": gb.get("id"), "version": gb.get("version")}},
                           "changed_conditions": _cond_diff(a.get("conditions"), b.get("conditions")),
                           "field_difference": {"available": False, "reason": "공간장의 점별 차이는 좌표·메시 대응과 시간 정렬을 확인하지 못해 제공하지 않습니다(최대값 차이만 제공)"}}
    if not why:
        out["difference"] = {"quantity": "최대 처짐", "unit": "mm", "a": a["max_deflection_mm"], "b": b["max_deflection_mm"], "b_minus_a": b["max_deflection_mm"] - a["max_deflection_mm"],
                             "basis": "두 검토가 저장한 최대값의 차이이며 새로 계산하거나 보간하지 않았습니다. 지점별 차이가 아닙니다. 질량·체적은 비교하지 않았습니다."
                                      + (" 형상 개정이 달라 최대 위치와 형상 치수가 다를 수 있습니다." if geometry_changed else "")}
    return out


def _flat(o: Any, p: str = "", out: dict[str, Any] | None = None) -> dict[str, Any]:
    out = {} if out is None else out
    if isinstance(o, dict):
        for k in sorted(o):
            _flat(o[k], f"{p}.{k}" if p else str(k), out)
    elif isinstance(o, list):
        out[p] = o
    else:
        out[p] = o
    return out


def _cond_diff(a: Any, b: Any) -> list[dict[str, Any]]:
    """두 검토의 저장 조건에서 값이 다른 항목만 {key, a, b}로 낸다(읽기만, 단위는 각 검토의 단위 기록을 따른다)."""
    fa, fb = _flat(a if isinstance(a, dict) else {}), _flat(b if isinstance(b, dict) else {})
    return [{"key": k, "a": fa.get(k), "b": fb.get(k)} for k in sorted(set(fa) | set(fb)) if fa.get(k) != fb.get(k)][:40]


def handle_get(query: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    def one(k: str) -> str | None:
        return (query.get(k) or [None])[0] or None
    try:
        if one("history") and one("hist_run"):
            from cont.view.phys3d import review_runs
            try:
                return 200, review_runs.history_result(one("project"), one("history"), one("hist_run"))
            except review_runs.RunError as e:
                return e.http, {"error": str(e)}
        if one("history"):
            from cont.view.phys3d import review_runs
            try:
                return 200, review_runs.history(one("project"), one("history"))
            except review_runs.RunError as e:
                return e.http, {"error": str(e)}
        if one("run"):
            from cont.view.phys3d import review_runs
            try:
                return 200, review_runs.get(one("project"), one("run"))
            except review_runs.RunError as e:
                return e.http, {"error": str(e)}
        if one("a") or one("b"):
            return 200, compare(one("project"), one("a"), one("b"))
        return 200, list_reviews(one("project"))
    except ReviewError as e:
        return e.http, {"error": str(e)}


def handle_post(body: Any) -> tuple[int, dict[str, Any]]:
    if not isinstance(body, dict) or body.get("op") not in ("add", "clone", "rename", "remove", "run", "cancel"):
        return 400, {"error": "op는 add·clone·rename·remove·run·cancel 중 하나여야 합니다"}
    try:
        op, project = body["op"], body.get("project")
        if op in ("run", "cancel"):
            from cont.view.phys3d import review_runs
            try:
                out = review_runs.start(project, body.get("review_id"), body.get("request_id")) if op == "run" else review_runs.cancel(project, body.get("run_id"))
            except review_runs.RunError as e:
                return e.http, {"error": str(e)}
            return (202 if out.get("created") else 200), out
        if op == "add":
            out = add(project, body.get("session_id"), body.get("name"))
        elif op == "clone":
            out = clone(project, body.get("review_id"), body.get("name"))
        elif op == "rename":
            out = rename(project, body.get("review_id"), body.get("name"))
        else:
            out = remove(project, body.get("review_id"))
        return (201 if out.get("created") else 200), out
    except ReviewError as e:
        return e.http, {"error": str(e)}
    except session.SessionError as e:
        return 400, {"error": str(e)}

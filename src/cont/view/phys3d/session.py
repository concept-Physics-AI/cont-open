"""Physics 화면 세션 저장·복원. 대화·형상 이력(구멍·형상 연산)·입력 출처·보기 상태를 JSON 파일로 남긴다.

저장 위치는 환경 변수 CONT_PHYS3D_DATA(없으면 ~/.cont/phys3d). 저장소 안에는 쓰지 않는다.
복원할 때는 저장된 형상을 CAD로 다시 만들어 유효성을 확인하고, 선택 대상이 새 형상에 아직 있는지 함께 알려 준다.
없으면 재선택을 안내한다(면 번호만으로 이어 붙이지 않는다). 계산 결과 수치는 저장하지 않고 입력 조건으로 다시 계산한다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from cont.view.phys3d import run_info

SCHEMA = "cont.phys3d.session/0.1"
MAX_BYTES = 400_000                      # 세션 파일(포인터·대화·입력)만의 상한. 무거운 계산 결과는 산출물 파일에 둔다
MAX_REQUEST_BYTES = 8_000_000            # 저장 요청 본문 상한(열 결과 프레임을 함께 받는다)
_ID = re.compile(r"^[a-z0-9-]{8,40}$")


class SessionError(ValueError):
    pass


class SessionConflict(SessionError):
    """다른 창이 먼저 저장해 revision이 달라진 경우. 덮어쓰지 않고 현재 revision을 알려 준다."""

    def __init__(self, current: int, given: int | None):
        super().__init__(f"다른 창에서 이 세션을 먼저 저장했습니다(저장된 revision {current}, 이 창 {given}). 덮어쓰지 않았습니다. 최신 세션을 다시 불러온 뒤 이어서 작업해 주세요.")
        self.current = current
        self.given = given


_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock(sid: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(sid, threading.Lock())


def _current_revision(p: Path) -> int | None:
    """저장된 파일의 revision. 파일이 없으면 None, revision 기록이 없는 이전 형식은 0."""
    if not p.exists():
        return None
    try:
        return int(json.loads(p.read_text(encoding="utf-8")).get("revision") or 0)
    except (json.JSONDecodeError, ValueError, OSError):
        raise SessionError("저장 파일이 손상되어 덮어쓰지 않습니다")


def data_dir() -> Path:
    d = Path(os.environ.get("CONT_PHYS3D_DATA") or Path.home() / ".cont" / "phys3d") / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _path(sid: str) -> Path:
    if not _ID.match(sid or ""):
        raise SessionError("세션 ID 형식이 올바르지 않습니다")
    return data_dir() / f"{sid}.json"


def new_id(seed: str = "") -> str:
    return hashlib.sha256(f"{time.time_ns()}{seed}{os.getpid()}".encode()).hexdigest()[:16]


def save(state: dict[str, Any], sid: str | None = None, base_revision: int | None = None) -> dict[str, Any]:
    """세션을 저장한다. 이미 있는 세션은 base_revision이 저장된 revision과 같을 때만 갱신한다(창마다 임시 파일을 따로 쓴다)."""
    if not isinstance(state, dict) or state.get("kind") not in ("beam", "heat"):
        raise SessionError("저장할 상태에 kind(beam|heat)가 필요합니다")
    sid = sid or new_id()
    _prepare_fem(state)
    st_rec = shape_record(state)
    if st_rec:
        state["shape_record"] = st_rec                   # 저장 시점의 형상 버전·CAD 구현·버전·부피(복원 때 같은 버전으로 다시 만들어졌는지 대조한다)
    p = _path(sid)
    with _lock(sid):                                    # 같은 프로세스 안 동시 저장: 확인과 쓰기를 한 덩어리로
        cur = _current_revision(p)
        if cur is not None and base_revision != cur:
            raise SessionConflict(cur, base_revision)
        stored = _stored_refs(p) if cur is not None else {}
        run_info.merge_for_save(state, _stored_runs(p) if cur is not None else None)       # 실행정보: 화면이 보낸 run_ids를 서버 레코드로 채운다(이미 저장된 레코드는 불변)
        _apply_link(state, _stored_link(p) if cur is not None else None)     # 연결 참조(선택): 형식만 검사해 ID·개정·해시를 그대로 담는다. 없으면 기존 저장본의 것을 보존, 어느 쪽에도 없으면 키를 만들지 않는다
        _validate_steps(state, p if cur is not None else None)       # STEP 산출물 참조(ID·해시)를 보관소와 대조해 서버 값으로 다시 쓴다
        refs = _validate_refs(state, stored)               # 산출물 검증 → (같은 잠금 안에서) revision 검사 뒤 참조 갱신
        if refs:
            state["result_refs"] = refs
        _backup_legacy(p, sid, cur)                      # 옛 형식(결과를 세션에 직접 담은 파일)은 바꾸기 전에 원본을 따로 남긴다
        rev = (cur or 0) + 1
        body = {"schema": SCHEMA, "id": sid, "revision": rev, "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "state": state}
        raw = json.dumps(body, ensure_ascii=False)
        if len(raw.encode()) > MAX_BYTES:
            raise SessionError("저장 내용이 너무 큽니다")
        fd, tmp = tempfile.mkstemp(prefix=f".{sid}.", suffix=".tmp", dir=str(p.parent))   # 저장마다 고유한 임시 파일
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, p)                          # 쓰는 도중 중단돼도 이전 저장을 깨지 않는다
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    return {"id": sid, "revision": rev, "bytes": len(raw.encode()), "sha256": hashlib.sha256(raw.encode()).hexdigest(),
            "session_sha256": hashlib.sha256(raw.encode()).hexdigest(),
            "results": {r: {k: q.get(k) for k in ("run_id", "result_id", "sha256", "calculated_at")} for r, q in (state.get("result_refs") or {}).items()}}


ROLES = ("current", "current_prior", "prev", "compare")      # 현재 결과 · 조건이 바뀐 뒤 계산이 끝나지 않은(실패·대기) 마지막 유효 결과 · 이전(보 비교) 결과 · 비교 B(열)


def _solver_of(payload: dict[str, Any]) -> dict[str, Any]:
    pv = payload.get("provenance") or {}
    return {"source": pv.get("source"), "method": pv.get("method"), "support_scope": pv.get("support_scope")}


def _check_complete(kind: str, payload: dict[str, Any], role: str) -> None:
    """결과가 온전한지 확인한다(일부 프레임만 있는 열 결과는 원래 결과로 두지 않는다. 채우거나 보간해 원본처럼 두지 않는다)."""
    if kind == "heat":
        t = ((payload.get("results") or {}).get("temperature") or {})
        times = (payload.get("time") or {}).get("times")
        fr = t.get("frames")
        if not (isinstance(times, list) and isinstance(fr, list) and times and len(fr) == len(times) and t.get("nx") and t.get("ny") and all(len(f) == t["nx"] * t["ny"] for f in fr)):
            raise SessionError(f"열 결과({role})의 프레임이 시간 배열·격자와 맞지 않습니다")
    elif not ((payload.get("results") or {}).get("deflection") and payload.get("geometry")):
        raise SessionError(f"보 결과({role})가 온전하지 않습니다")


def record_result(kind: str, params: dict[str, Any], payload: dict[str, Any], *, role: str = "current", produced: str = "calculated", recomputed_from: str | None = None) -> dict[str, Any]:
    """서버가 계산한 결과를 산출물로 기록하고 결과 참조를 돌려준다(서버 계산 → 산출물 기록·검증 → 참조 반환). 결과 본문은 서버만 만든다.
    기록은 runs/results.jsonl 색인에 남고, 어느 세션도 참조하지 않으면 unreferenced()가 찾아낸다(자동 삭제는 하지 않는다)."""
    from cont.view.phys3d import fem_store
    _check_complete(kind, payload, role)
    ptr = fem_store.put_result(kind, payload, conditions=params, version=payload.get("version"), solver=_solver_of(payload), units=payload.get("units") or {},
                               calculated_at=__import__("datetime").datetime.now().isoformat(timespec="milliseconds"), role=role, produced=produced, recomputed_from=recomputed_from,
                               headline=str((payload.get("results") or {}).get("headline") or ""))
    st, _b = fem_store.read(ptr)                                  # 쓴 파일을 다시 읽어 검증한 뒤에만 참조로 내준다
    if st != "ok":
        raise SessionError(f"결과 산출물을 쓴 뒤 다시 읽지 못했습니다({st})")
    try:
        d = data_dir().parent / "runs"
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "results.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"run_id": ptr["run_id"], "result_id": ptr["result_id"], "kind": kind, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")
    except OSError:
        pass
    return ptr


def unreferenced() -> list[str]:
    """색인에는 있지만 어느 세션도 참조하지 않는 결과 run_id(식별용. 삭제하지 않는다)."""
    used: set[str] = set()
    for f in data_dir().glob("*.json"):
        try:
            for q in ((json.loads(f.read_text(encoding="utf-8")).get("state") or {}).get("result_refs") or {}).values():
                used.add(str(q.get("run_id")))
        except (ValueError, OSError):
            continue
    idx = data_dir().parent / "runs" / "results.jsonl"
    seen = [json.loads(x)["run_id"] for x in idx.read_text(encoding="utf-8").splitlines() if x.strip()] if idx.exists() else []
    return [r for r in dict.fromkeys(seen) if r not in used]


def _same_cond(cond: dict[str, Any], params: dict[str, Any]) -> bool:
    for k, v in (cond or {}).items():
        w = params.get(k)
        try:
            if float(v) != float(w):
                return False
        except (TypeError, ValueError):
            if v != w:
                return False
    return True


def _diff_keys(cond: dict[str, Any], params: dict[str, Any], skip: tuple[str, ...] = ()) -> list[str]:
    """결과의 조건(cond)과 현재 입력(params)이 다른 키. 비교 B의 재질처럼 B만의 입력(skip)은 제외한다."""
    return [k for k, v in (cond or {}).items() if k not in skip and not _same_cond({k: v}, params)]


def _validate_refs(state: dict[str, Any], stored: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """화면이 보낸 결과 참조를 서버 산출물로 검증하고, 참조 필드는 산출물 값으로 다시 쓴다(화면이 보낸 값은 서버 결과를 덮지 못한다).
    읽을 수 없는 참조는 이미 저장돼 있던 같은 참조일 때만 그대로 보존한다(손상된 파일을 숨기지도 덮지도 않는다)."""
    from cont.view.phys3d import fem_store
    if "saved_result" in state:
        raise SessionError("결과 값은 화면이 보내지 않습니다. 서버가 계산한 결과의 참조(result_refs)만 저장합니다")
    refs_in = state.pop("result_refs", None) or {}
    if not isinstance(refs_in, dict):
        raise SessionError("result_refs 형식이 올바르지 않습니다")
    kind = state["kind"]
    params = (state.get("params") or {}).get(kind) or {}
    out: dict[str, dict[str, Any]] = {}
    for role, q in refs_in.items():
        if role not in ROLES or not isinstance(q, dict):
            raise SessionError(f"알 수 없는 결과 역할: {role!r}")
        ptr = {k: q[k] for k in fem_store.POINTER_KEYS if k in q}
        ptr["sha256"] = q.get("sha256")
        status, b = fem_store.read(ptr)
        if status != "ok":
            old = stored.get(role) or {}
            if old and old.get("run_id") == q.get("run_id") and old.get("sha256") == q.get("sha256"):
                out[role] = old                                   # 이미 저장돼 있던 참조를 그대로 보존(무결성 상태는 복원 때 다시 알린다)
                continue
            raise SessionError(f"결과 참조({role})를 검증하지 못해 저장하지 않았습니다: {status}")
        if b.get("kind") != kind or b.get("schema") != fem_store.GENERIC_SCHEMA:
            raise SessionError(f"결과({role})의 종류가 세션({kind})과 다릅니다")
        if b.get("cad_version") != (b["payload"] or {}).get("version"):
            raise SessionError(f"결과({role})의 형상 버전이 산출물과 맞지 않습니다")
        if role == "current" and not _same_cond(b.get("conditions") or {}, params):
            raise SessionError("이 결과는 현재 조건의 결과가 아닙니다(다른 조건의 결과 ID를 현재 결과로 저장할 수 없습니다). 현재 조건으로 계산한 결과를 기다려 주세요")
        out[role] = {k: b[k] for k in fem_store.POINTER_KEYS if k in b and b[k] is not None}
        out[role].update({"sha256": q["sha256"], "bytes": q.get("bytes")})
    _guard_prev_not_current(out, stored)
    return out


def _guard_prev_not_current(out: dict[str, dict[str, Any]], stored: dict[str, Any]) -> None:
    """이중 방어: 이전 결과(prev)가 현재 결과(current)와 같은 결과 ID(같은 입력 조건)이면 같은 조건 재계산이 이전 결과를 덮은 것이다.
    이미 저장된 prev가 다른 결과 ID이면 그것을 보존하고, 그런 것이 없으면 '이전 결과'가 현재와 같은 값을 가리키는 참조를 저장하지 않는다(ID를 바꾸지 않는다)."""
    cur, prv = out.get("current"), out.get("prev")
    if not cur or not prv or not cur.get("result_id") or cur.get("result_id") != prv.get("result_id"):
        return
    old = stored.get("prev") or {}
    if old.get("result_id") and old.get("result_id") != cur.get("result_id"):
        out["prev"] = old
    else:
        del out["prev"]


MAX_STEP_REFS = 50


def _validate_steps(state: dict[str, Any], p: Path | None) -> None:
    """세션이 참조하는 STEP 산출물(step_refs: 산출물 ID 목록)을 보관소의 실제 파일과 대조한다. 참조 필드는 보관소 값으로 다시 쓴다(화면이 보낸 해시는 믿지 않는다).
    읽을 수 없는 ID는 이미 저장돼 있던 같은 ID·해시일 때만 보존한다(손상된 파일을 숨기지도 덮지도 않는다). 필드가 없으면 건드리지 않는다(이전 저장 파일 호환)."""
    from cont.view.phys3d import step_store
    if "step_refs" not in state:
        return
    refs_in = state.get("step_refs")
    if refs_in is None:
        state.pop("step_refs")
        return
    if not isinstance(refs_in, list) or len(refs_in) > MAX_STEP_REFS:
        raise SessionError("step_refs 형식이 올바르지 않습니다")
    old: dict[str, Any] = {}
    if p is not None:
        try:
            for r in ((json.loads(p.read_text(encoding="utf-8")).get("state") or {}).get("step_refs") or []):
                if isinstance(r, dict) and r.get("artifact_id"):
                    old[r["artifact_id"]] = r
        except (ValueError, OSError):
            pass
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for q in refs_in:
        aid = q.get("artifact_id") if isinstance(q, dict) else q
        if not isinstance(aid, str) or aid in seen:
            if isinstance(aid, str):
                continue
            raise SessionError("step_refs 항목에 artifact_id가 필요합니다")
        seen.add(aid)
        try:
            a = step_store.get(aid)
            out.append({"artifact_id": aid, "sha256": a["sha256"], "bytes": a["bytes"], "cad_version": a.get("cad_version")})
        except step_store.StepArtifactError as e:
            o = old.get(aid)
            if o and isinstance(q, dict) and o.get("sha256") == q.get("sha256"):
                out.append(o)
                continue
            raise SessionError(f"STEP 산출물 참조({aid})를 검증하지 못해 저장하지 않았습니다: {e}") from e
    state["step_refs"] = out


def _step_check(st: dict[str, Any]) -> list[dict[str, Any]]:
    """복원 때 저장된 STEP 참조가 보관소에서 같은 ID·같은 바이트로 읽히는지 대조한다(읽기만 한다. 다시 내보내지 않는다)."""
    from cont.view.phys3d import step_store
    res = []
    for r in st.get("step_refs") or []:
        aid = r.get("artifact_id")
        item = {"artifact_id": aid, "sha256": r.get("sha256"), "bytes": r.get("bytes"), "cad_version": r.get("cad_version")}
        try:
            a = step_store.get(aid)
            item["status"] = "ok" if a["sha256"] == r.get("sha256") else "hash_mismatch"
        except step_store.StepArtifactError as e:
            item["status"] = "missing" if "없습니다" in str(e) else "hash_mismatch"
            item["reason"] = str(e)
        res.append(item)
    return res


def _stored_refs(p: Path) -> dict[str, Any]:
    try:
        return (json.loads(p.read_text(encoding="utf-8")).get("state") or {}).get("result_refs") or {}
    except (ValueError, OSError):
        return {}


# ---------------------------------------------------------------- 연결 참조 state.link(선택 필드)
# 프로젝트·Studio 결과·world·선택·형상 참조를 ID·개정·해시로만 담는다(값 복사 없음). 세션 스키마 문자열·세션 ID·결과 ID·형상 버전의 계산에는 들어가지 않는다.
# 읽기(load·read_state)는 link를 해석하지도 쓰지도 않는다. 사용자가 수정·저장해 새 revision을 만들 때만 기록된다.
LINK_V = 1
_LINK_KEYS = ("v", "project_id", "studio_result", "world", "geom_at_open", "selection", "target", "confirmed")
_CONFIRMED_KEYS = ("length", "width", "depth", "load_at", "load_n", "e_mpa")
_RE_PROJECT = re.compile(r"^prj-\d{3,}$")
_RE_RESULT = re.compile(r"^(str|scn|img)-\d{3,}-[0-9a-f]{12}$")
_RE_SHA64 = re.compile(r"^[0-9a-f]{64}$")
_RE_SHA12 = re.compile(r"^[0-9a-f]{12}$")
_RE_WORLD_ID = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$")           # cont.world.spec.ID_RE와 같은 형식
_RE_REGION = re.compile(r"^[A-Za-z0-9._-]{1,80}$")


def _only(d: Any, keys: tuple[str, ...], what: str, required: tuple[str, ...] = ()) -> dict[str, Any]:
    if not isinstance(d, dict):
        raise SessionError(f"link.{what}은 객체여야 합니다")
    extra = sorted(set(d) - set(keys))
    if extra:
        raise SessionError(f"link.{what}에 알 수 없는 키가 있습니다: {', '.join(map(str, extra))}")
    missing = [k for k in required if k not in d]
    if missing:
        raise SessionError(f"link.{what}에 필요한 키가 없습니다: {', '.join(missing)}")
    return d


def _fmt(v: Any, rx: re.Pattern[str], what: str) -> str:
    if not isinstance(v, str) or not rx.match(v):
        raise SessionError(f"link.{what} 형식이 올바르지 않습니다")
    return v


def validate_link(link: Any) -> dict[str, Any]:
    """link를 형식만 검사해 정규화한 사본을 돌려준다(Studio·CAD를 읽거나 계산하지 않는다). 위반하면 SessionError."""
    d = _only(link, _LINK_KEYS, "", ("v",))
    if d["v"] != LINK_V or isinstance(d["v"], bool):
        raise SessionError("link.v는 1이어야 합니다")
    out: dict[str, Any] = {"v": LINK_V}
    if d.get("project_id") is not None:
        out["project_id"] = _fmt(d["project_id"], _RE_PROJECT, "project_id")
    if d.get("studio_result") is not None:
        r = _only(d["studio_result"], ("id", "version", "sha256"), "studio_result", ("id", "version", "sha256"))
        if isinstance(r["version"], bool) or not isinstance(r["version"], int) or r["version"] < 1:
            raise SessionError("link.studio_result.version은 1 이상의 정수여야 합니다")
        out["studio_result"] = {"id": _fmt(r["id"], _RE_RESULT, "studio_result.id"), "version": r["version"], "sha256": _fmt(r["sha256"], _RE_SHA64, "studio_result.sha256")}
    if d.get("world") is not None:
        w = _only(d["world"], ("id", "version", "target_id"), "world", ("id", "version"))
        o = {"id": _fmt(w["id"], _RE_WORLD_ID, "world.id"), "version": _fmt(w["version"], _RE_SHA64, "world.version")}
        if w.get("target_id") is not None:
            o["target_id"] = _fmt(w["target_id"], _RE_WORLD_ID, "world.target_id")
        out["world"] = o
    if d.get("geom_at_open") is not None:
        out["geom_at_open"] = _fmt(d["geom_at_open"], _RE_SHA12, "geom_at_open")
    if d.get("selection") is not None:
        sel = _only(d["selection"], ("region", "geo"), "selection", ("region",))
        o = {"region": _fmt(sel["region"], _RE_REGION, "selection.region")}
        if sel.get("geo") is not None:
            g = _only(sel["geo"], ("d", "x", "y"), "selection.geo")
            if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) < 1e9 for v in g.values()):
                raise SessionError("link.selection.geo는 유한한 숫자여야 합니다")
            o["geo"] = {k: g[k] for k in ("d", "x", "y") if k in g}
        out["selection"] = o
    if d.get("target") is not None:
        t = _only(d["target"], ("kind", "cad_version", "geom_hash"), "target", ("kind", "cad_version", "geom_hash"))
        if t["kind"] != "cadmodel":
            raise SessionError("link.target.kind는 cadmodel만 읽기 참조로 담을 수 있습니다")
        out["target"] = {"kind": "cadmodel", "cad_version": _fmt(t["cad_version"], _RE_SHA12, "target.cad_version"), "geom_hash": _fmt(t["geom_hash"], _RE_SHA12, "target.geom_hash")}
    if d.get("confirmed") is not None:            # 열기 확인을 끝낸 순간의 조건 값(선택). 같은 보를 다시 열 때 '확인한 조건 그대로인지'의 기준이다
        c = _only(d["confirmed"], _CONFIRMED_KEYS, "confirmed")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) < 1e12 for v in c.values()):
            raise SessionError("link.confirmed는 유한한 숫자여야 합니다")
        out["confirmed"] = {k: c[k] for k in _CONFIRMED_KEYS if k in c}
    return out


def _stored_link(p: Path) -> dict[str, Any] | None:
    """이미 저장된 세션의 link(읽기만). 없거나 읽을 수 없으면 None."""
    try:
        lk = (json.loads(p.read_text(encoding="utf-8")).get("state") or {}).get("link")
    except (ValueError, OSError, AttributeError):
        return None
    return lk if isinstance(lk, dict) else None


def _apply_link(state: dict[str, Any], stored: dict[str, Any] | None) -> None:
    """저장 요청의 link를 검사해 정규화한다. 키가 없으면(옛 화면 등) 저장본의 link를 보존하고, 둘 다 없으면 키를 만들지 않는다. 명시적 null은 연결 해제."""
    if "link" in state:
        if state["link"] is None:
            del state["link"]
        else:
            state["link"] = validate_link(state["link"])
    elif stored is not None:
        state["link"] = stored


def _stored_runs(p: Path) -> list[dict[str, Any]]:
    """이미 저장된 세션의 실행 레코드(읽기만)."""
    try:
        body = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    runs = ((body.get("state") or {}).get("runs")) if isinstance(body, dict) else None
    return [r for r in runs if isinstance(r, dict)] if isinstance(runs, list) else []


def _backup_legacy(p: Path, sid: str, cur: int | None) -> None:
    if cur is None or not p.exists():
        return
    try:
        old = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return
    st = old.get("state") or {}
    if "saved_result" in st and "result_refs" not in st:
        d = p.parent / "legacy-backup"
        d.mkdir(exist_ok=True)
        dst = d / f"{sid}.rev{cur}.json"
        if not dst.exists():
            dst.write_bytes(p.read_bytes())


_ROLE_NAME = {"current": "현재 결과", "current_prior": "이전 조건의 결과", "prev": "이전 결과(비교용)", "compare": "비교 대상(B) 결과"}
_WHY = {"missing": "산출물 파일이 없습니다", "hash_mismatch": "산출물 해시가 저장된 값과 다릅니다", "unreadable": "산출물을 읽지 못했습니다", "unsupported_schema": "지원하지 않는 산출물 형식입니다", "kind_mismatch": "저장된 종류와 다른 산출물입니다"}


def _unavailable(out: dict[str, Any], st: dict[str, Any]) -> None:
    """복원에서 쓸 수 없는 결과를 역할별로 구조화해 알린다(현재 결과 누락과 이전·비교 결과 누락을 구분). 자동으로 만들거나 정상 복원으로 보이게 하지 않는다."""
    roles = out.get("roles") or {}
    items: list[dict[str, Any]] = []
    cur_ok = any(roles.get(r, {}).get("status") == "ok" for r in ("current", "current_prior"))
    for role, info in roles.items():
        stt = info.get("status")
        if stt == "ok" and (cur_ok or role in ("current", "current_prior")):
            continue
        if stt == "ok":          # 파일은 멀쩡하지만 현재 결과가 없어 표시하지 않은 이전·비교 결과
            items.append({"role": role, "name": _ROLE_NAME.get(role, role), "status": "not_shown", "reason": "현재 결과를 읽지 못해 함께 표시하지 않았습니다(파일은 남아 있습니다)", "still_possible": ["입력 조건 확인·수정", "재계산(새 결과로 저장)"]})
            continue
        why = _WHY.get(stt, str(stt))
        if role in ("current", "current_prior"):
            items.append({"role": role, "name": _ROLE_NAME[role], "status": stt, "reason": why, "still_possible": ["입력 조건 확인·수정", "재계산(새 결과로 저장)"]})
        else:
            items.append({"role": role, "name": _ROLE_NAME.get(role, role), "status": stt, "reason": why,
                          "still_possible": ["현재 결과 보기", "조건 변경·재계산", "비교 없이 계속 작업"] if cur_ok else ["입력 조건 확인·수정", "재계산(새 결과로 저장)"]})
    out["unavailable"] = items
    if items:
        names = " / ".join(f"{i['name']}: {i['reason']}" for i in items)
        keep = "현재 결과는 그대로 표시합니다" if cur_ok else "입력 조건은 복원했습니다"
        out["notice"] = f"사용할 수 없는 결과: {names}. {keep}. 누락된 결과는 자동으로 만들지 않았고 복원 중 계산도 하지 않았습니다. 계속 가능한 작업: " + " · ".join(dict.fromkeys(x for i in items for x in i["still_possible"])) + "."
        out["messages"].append(out["notice"])
    else:
        out["notice"] = ""


def _load_results(st: dict[str, Any]) -> dict[str, Any]:
    out = _load_results_core(st)
    if out.get("roles"):
        _unavailable(out, st)
    else:
        out["unavailable"] = []
        out["notice"] = ""
    cur = out["roles"].get("current" if "current" in (st.get("result_refs") or {}) else "current_prior", {}).get("status")
    out["status"] = {"ok": "ok", "ok_compare_missing": "ok_compare_missing", "ok_compare_prior_conditions": "ok_compare_prior_conditions", "ok_prior_conditions": "ok_prior_conditions", "inputs_only": "inputs_only", "legacy_inline": "legacy_unverified"}.get(out["state"]) or ("no_result" if cur == "missing" else "integrity_failed")
    return out


def _note_fem_only(st: dict[str, Any], out: dict[str, Any]) -> None:
    """열·보 계산 결과(result_refs)와 FEM 결과(fem.results)는 따로 저장된다. 계산 결과가 없을 때 FEM 결과가 있으면 그 사실을 따로 알린다
    ('저장 결과 없음'이 FEM 결과까지 없다는 뜻으로 읽히지 않게)."""
    n = len((st.get("fem") or {}).get("results") or [])
    out["fem_results"] = n
    if n:
        out["messages"].append(f"FEM 결과 {n}건은 따로 보존되어 있습니다(위의 '저장 결과 없음'은 {'열' if st.get('kind') == 'heat' else '보'} 계산 결과에 대한 말이며 FEM 결과는 FEM 목록에서 확인합니다).")


def _load_results_core(st: dict[str, Any]) -> dict[str, Any]:
    """저장된 결과 포인터를 산출물에서 읽어 검증하고(재계산 없음) 읽힌 본문만 saved_result로 되살린다. 상태를 역할별로 알린다."""
    from cont.view.phys3d import fem_store
    refs = st.get("result_refs") or {}
    legacy = st.get("saved_result") if isinstance(st.get("saved_result"), dict) else None
    out: dict[str, Any] = {"state": "none", "roles": {}, "messages": []}
    if not refs:
        if legacy:
            out["state"] = "legacy_inline"      # 서버가 만들지 않은(검증되지 않은) 옛 결과: 표시는 하되 검증 결과로 승격하지 않는다
            out["messages"].append("옛 형식으로 저장된 결과입니다(산출물 해시 없음). 이 값은 그대로 표시하지만 무결성은 확인할 수 없습니다. 다시 저장하면 산출물 파일로 옮겨집니다(원본은 따로 보관).")
        else:
            out["state"] = "inputs_only"
            out["messages"].append("입력 복원 가능 · 저장 결과 없음(결과를 저장하기 전의 세션입니다).")
        _note_fem_only(st, out)
        return out
    saved: dict[str, Any] = {}
    bad: list[str] = []
    for role in ROLES:
        q = refs.get(role)
        if not q:
            continue
        status, b = fem_store.read(q)
        out["roles"][role] = {"status": status, "run_id": q.get("run_id"), "result_id": q.get("result_id"), "sha256": q.get("sha256"), "calculated_at": q.get("calculated_at"), "kind": q.get("kind")}
        if b is not None and b.get("kind") == st.get("kind"):
            saved[role] = b
        else:
            if b is not None:
                out["roles"][role]["status"] = "kind_mismatch"
            bad.append(role)
    label = {"missing": "산출물 파일이 없습니다", "hash_mismatch": "산출물 해시가 저장된 값과 다릅니다", "unreadable": "산출물을 읽지 못했습니다", "unsupported_schema": "지원하지 않는 산출물 형식입니다", "kind_mismatch": "산출물 종류가 세션과 다릅니다"}
    cr = "current" if "current" in saved else ("current_prior" if "current_prior" in saved else None)
    if cr:
        cur = saved[cr]
        sr: dict[str, Any] = {"kind": cur["kind"], "computed_at": cur.get("calculated_at"), "conditions": cur.get("conditions"), "payload": cur["payload"],
                              "run_id": cur["run_id"], "result_id": cur["result_id"], "sha256": refs[cr].get("sha256"), "produced": cur.get("produced")}
        for role in ("prev", "compare"):
            if role in saved:
                sr[role] = {"payload": saved[role]["payload"], "conditions": saved[role].get("conditions"), "computed_at": saved[role].get("calculated_at"), "run_id": saved[role]["run_id"], "sha256": refs[role].get("sha256")}
        sr["ref"] = refs[cr]
        for role in ("prev", "compare"):
            if role in sr:
                sr[role]["ref"] = refs[role]
        st["saved_result"] = sr
        out["state"] = "ok"
        if cr in ("current", "current_prior"):
            # current_prior: 조건을 바꾼 뒤 계산이 끝나지 않은(실패·대기) 채 저장된 마지막 유효 결과. current라도 저장 뒤 입력이 달라진 세션(낡은 저장·손으로 고친 파일)은 같은 방식으로 판정한다.
            # 어느 쪽이든 현재 조건의 결과로 승인하지 않고 '이전 조건의 결과'로 따로 알린다(원래 조건·결과 ID 그대로, 복원은 계산하지 않는다).
            kd = st.get("kind")
            hp = dict(((st.get("params") or {}).get(kd)) or {})
            diff = _diff_keys(cur.get("conditions") or {}, hp)
            out["roles"][cr]["conditions_match"] = not diff
            if diff:
                out["roles"][cr]["diff_keys"] = diff
                sr["prior_conditions"] = {"diff_keys": diff, "result_conditions": cur.get("conditions"), "result_cond_sha": cur.get("cond_sha"), "current_inputs": {k: hp.get(k) for k in diff}}
                out["state"] = "ok_prior_conditions"
                out["messages"].append("저장된 결과는 이전 조건으로 계산한 결과입니다(현재 입력과 다른 값: " + ", ".join(diff) + "). 현재 입력 조건의 결과가 아니며 자동으로 다시 계산하지 않았습니다. 필요하면 [재계산]을 눌러 주세요.")
        if st.get("kind") == "heat" and "compare" in saved:
            # 비교 B는 새 입력 조건으로 계산된 결과가 아닐 수 있다(B 재계산 실패 뒤 저장). 파일·해시가 맞는 것만으로 현재 조건의 결과로 승인하지 않는다:
            # B 결과가 계산될 때의 조건(원래 조건 해시)과 세션의 현재 입력을 비교해 다르면 '이전 조건의 결과'로 따로 알린다(결과 본문·조건은 바꾸지 않는다).
            hp = dict(((st.get("params") or {}).get("heat")) or {})
            bm = (st.get("view") or {}).get("b_material")          # 사용자가 지금 B에 입력해 둔 재질(결과의 재질과 다르면 그 결과는 이전 조건의 것)
            if bm:
                hp["material"] = bm
            diff = _diff_keys(saved["compare"].get("conditions") or {}, hp, skip=() if bm else ("material",))
            rc = out["roles"]["compare"]
            rc["conditions_match"] = not diff
            if diff:
                rc["diff_keys"] = diff
                sr["compare"]["prior_conditions"] = {"diff_keys": diff, "b_conditions": saved["compare"].get("conditions"), "b_cond_sha": saved["compare"].get("cond_sha"),
                                                     "current_inputs": {k: hp.get(k) for k in diff}}
                if out["state"] == "ok":
                    out["state"] = "ok_compare_prior_conditions"
                out["messages"].append("비교 대상(B)은 이전 조건으로 계산한 결과입니다(현재 입력과 다른 값: " + ", ".join(diff) + "). 현재 입력 조건으로는 계산되지 않았고 자동으로 다시 계산하지 않았습니다. 필요하면 [재계산]을 눌러 주세요.")
        for role in bad:
            out["messages"].append(f"비교용 결과({role})를 불러오지 못했습니다: {label.get(out['roles'][role]['status'], out['roles'][role]['status'])}. 현재 결과만 표시합니다.")
            out["state"] = "ok_compare_missing"
    else:
        st.pop("saved_result", None)
        why = label.get(out["roles"].get("current", out["roles"].get("current_prior", {})).get("status"), "저장 결과 포인터가 없습니다")
        out["state"] = "result_unavailable"
        out["messages"].append(f"입력은 복원했지만 저장 결과가 없습니다({why}). 자동으로 다시 계산하지 않았습니다. 필요하면 [재계산]을 눌러 주세요.")
    _note_fem_only(st, out)
    return out


def _prepare_fem(state: dict[str, Any]) -> None:
    """FEM 결과 포인터와 해석식 요약을 저장용으로 정리한다. 수치 배열·근거 카드는 세션에 넣지 않고(산출물 파일에 해시로 연결), 계산 방식은 산출물 값으로 고정한다."""
    from cont.view.phys3d import fem_store
    fem = state.get("fem")
    if isinstance(fem, dict):
        state["fem"] = {"saved": fem.get("saved"), "pending": fem.get("pending"), "results": fem_store.sanitize(fem.get("results"))}
    an = state.get("analytic")
    if isinstance(an, dict):
        body = {k: an[k] for k in ("kind", "target_id", "version", "values", "units", "method") if k in an}
        body["sha256"] = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        state["analytic"] = body


def read_state(sid: str) -> dict[str, Any] | None:
    """저장된 세션의 입력 상태만 가볍게 읽는다(검증·복원 확인 없음). 없거나 읽을 수 없으면 None. 서버 재시작 뒤 요청 기준 계산용."""
    if not _ID.match(sid or ""):
        return None
    p = _path(sid)
    try:
        body = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    st = body.get("state") if body.get("schema") == SCHEMA else None
    return st if isinstance(st, dict) else None


def list_sessions(limit: int = 30) -> list[dict[str, Any]]:
    """저장된 세션의 최소 목록(최근 저장 순). 화면이 '어느 세션을 열지' 고를 때만 쓴다.

    각 항목은 ID·종류·개정·저장 시각·대화 줄 수만 담는다(대화 내용·결과·형상 이력은 싣지 않는다). 손상된 파일은 건너뛴다.
    세션을 열거나 바꾸지 않고 파일도 만들지 않는다(읽기 전용).
    """
    items: list[tuple[float, dict[str, Any]]] = []
    try:
        files = list(data_dir().glob("*.json"))
    except OSError:
        return []
    for p in files:
        if not _ID.match(p.stem):
            continue
        try:
            body = json.loads(p.read_text(encoding="utf-8"))
            st = body.get("state") if body.get("schema") == SCHEMA else None
            if not isinstance(st, dict):
                continue
            items.append((p.stat().st_mtime, {"id": p.stem, "kind": st.get("kind"), "revision": int(body.get("revision") or 0),
                                              "saved_at": body.get("saved_at"), "messages": len(st.get("messages") or [])}))
        except (OSError, ValueError):
            continue
    items.sort(key=lambda x: x[0], reverse=True)
    return [i for _, i in items[: max(1, min(int(limit), 100))]]


def load(sid: str) -> dict[str, Any]:
    p = _path(sid)
    if not p.exists():
        raise SessionError("저장된 세션이 없습니다")
    try:
        body = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise SessionError(f"저장 파일이 손상되었습니다: {e}") from e
    if body.get("schema") != SCHEMA:
        raise SessionError(f"알 수 없는 세션 형식입니다: {body.get('schema')!r}")
    st = body["state"]
    st["restore_check"] = restore_check(st)
    st["restore_check"]["fem"] = _fem_check(st)
    st["restore_check"]["results"] = _load_results(st)
    st["restore_check"]["steps"] = _step_check(st)
    st["restore_check"]["run_info"] = run_info.restore_view(st)       # 저장된 실행정보만 읽는다(없으면 기록 없음 · 소급해 채우지 않음)
    st["restore_check"]["validity"] = result_validity(st, st["restore_check"]["results"], st["restore_check"]["fem"], st["restore_check"].get("shape"))      # 서버 판정(저장값만 읽는다: 계산·모델 호출 없음)
    st["restore_check"]["notice"] = st["restore_check"]["results"].get("notice", "")      # 화면의 복원 안내가 한 곳에서 읽는 요약(없으면 빈 문자열)
    if "link" in st:
        st["restore_check"]["link"] = _link_check(st)                 # link가 있는 세션에만 추가한다(없는 세션의 응답은 그대로). 해석·계산 없이 형식·형상 토큰 대조만
    st["restore_check"]["session_sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
    return body


def _link_check(st: dict[str, Any]) -> dict[str, Any]:
    """저장된 link의 형식과, 열 때의 형상 토큰이 지금 저장된 입력의 토큰과 같은지(순수 해시 대조, CAD 재생성·계산 없음)."""
    try:
        lk = validate_link(st.get("link"))
    except SessionError as e:
        return {"present": True, "valid": False, "reason": str(e)}
    out: dict[str, Any] = {"present": True, "valid": True, "project_id": lk.get("project_id")}
    if lk.get("geom_at_open") or lk.get("target"):
        from cont.view.phys3d import chat
        now = chat.saved_version(st)
        out["geom_now"] = now
        if lk.get("geom_at_open"):
            out.update({"geom_at_open": lk["geom_at_open"], "geom_changed": lk["geom_at_open"] != now})
        if lk.get("target"):
            out["target_geom_changed"] = lk["target"]["geom_hash"] != now           # 참조한 CadModel 형상과 지금 저장된 형상이 같은가(다르면 자동으로 이어 붙이지 않고 표시만)
    return out


def _fem_check(st: dict[str, Any]) -> list[dict[str, Any]]:
    """저장된 FEM 결과를 산출물에서 읽어(재계산 없이) 현재 형상·조건과 대조한 목록."""
    from cont.view.phys3d import fem_store
    fem = st.get("fem") or {}
    if not fem.get("results"):
        return []
    p = st.get("params") or {}
    p = p.get(st["kind"], p) if isinstance(p.get(st["kind"]), dict) else p
    ver = fem_store.current_version(st["kind"], p, st.get("holes") or [], st.get("features") or [])
    return fem_store.classify(fem["results"], ver, fem.get("saved"), include_cards=True, aliases=(fem_store.legacy_version(st["kind"], p, st.get("holes") or [], st.get("features") or []),))


def _plate_dims(st: dict[str, Any]) -> dict[str, float]:
    p = st.get("params") or {}
    p = p.get(st["kind"], p) if isinstance(p.get(st["kind"]), dict) else p
    return {"lx": float(p["lx"]), "ly": float(p["ly"]), "thickness": float(p["thickness"])}


def shape_record(st: dict[str, Any]) -> dict[str, Any] | None:
    """저장하는 형상의 버전과 만든 CAD 구현(이름·버전). 형상이 없거나 CAD를 쓸 수 없으면 None(없는 값을 지어내지 않는다)."""
    if st.get("kind") != "heat" or not (st.get("holes") or st.get("features")):
        return None
    try:
        from cont.view.phys3d import cad
        m = cad.build("plate", _plate_dims(st), st.get("holes") or [], st.get("features") or [])
        return {"version": m.version, "engine": cad.engine_info(), "volume_mm3": cad.validate(m)["volume_mm3"], "dims": _plate_dims(st)}
    except Exception as e:
        return {"version": None, "error": f"{type(e).__name__}: {str(e)[:120]}"}


def restore_check(st: dict[str, Any]) -> dict[str, Any]:
    """저장된 형상을 다시 만들어 보고, 선택했던 면 참조가 아직 있는지 확인한다."""
    out: dict[str, Any] = {"shape": "해당 없음", "selection": "없음", "messages": []}
    if st.get("kind") != "heat" or not (st.get("holes") or st.get("features")):
        return out
    from cont.view.phys3d import cad
    p = st.get("params") or {}
    p = p.get(st["kind"], p) if isinstance(p.get(st["kind"]), dict) else p      # 화면은 {beam:{…}, heat:{…}} 형태로 저장한다
    try:
        dims = {"lx": float(p["lx"]), "ly": float(p["ly"]), "thickness": float(p["thickness"])}
        m = cad.build("plate", dims, st.get("holes") or [], st.get("features") or [])
        out["shape"] = "유효"
        out["version"] = m.version
        out["volume_mm3"] = cad.validate(m)["volume_mm3"]
        rec = st.get("shape_record") or {}
        if rec.get("version"):
            out["version_match"] = rec["version"] == m.version
            out["saved_version"] = rec["version"]
            out["saved_engine"] = rec.get("engine")
            out["engine"] = cad.engine_info()
            if not out["version_match"]:
                out["messages"].append(f"저장된 형상 버전({rec['version']})과 복원한 버전({m.version})이 다릅니다. 이전 버전의 결과는 지금 형상의 결과가 아닙니다.")
    except Exception as e:
        out["shape"] = "복원 실패"
        out["messages"].append(f"저장된 형상을 다시 만들지 못했습니다: {e}. 기본 형상으로 시작합니다.")
        return out
    ref = (st.get("view") or {}).get("sel_ref")
    if ref:
        refs = {f["ref"] for f in cad.tessellate_cached(m)["faces"]}
        out["selection"] = "유효" if ref in refs else "사라짐"
        if ref not in refs:
            out["messages"].append(f"저장 때 선택했던 대상({ref})이 현재 형상에 없습니다. 대상을 다시 선택해 주세요.")
    return out


# ---------------------------------------------------------------- 결과 유효성 판정(서버가 판정한다. 복원은 판정만 하고 다시 계산하지 않는다)
# 결과 파일의 식별자·해시가 맞는 것(무결성)과 그 결과가 '지금 입력·형상의 결과인지'(유효성)는 별개다.
# 근거(코드): 열 data.heat_payload는 lx·ly·재질(alpha)·t_init·t_edge·duration·nx·steps만 풀고 두께는 표시용, 구멍·형상 연산은 입력이 아니다(geometry.cad=False).
#            보 data.beam_payload는 length·width·depth·load_n·load_at·e_mpa만 푼다. FEM(fem_conditions.to_plate_request→femplate.tension_request)은 형상 버전(치수·구멍)·
#            재질·하중·지지면·격자에 의존하며, 이는 결과의 cad_version·condition_set 해시로 대조한다(fem_store.classify).
_SOLVER_INPUTS = {"heat": ("lx", "ly", "material", "alpha", "t_init", "t_edge", "duration", "nx", "steps"), "beam": ("length", "width", "depth", "load_n", "load_at", "e_mpa")}
_DISPLAY_ONLY = {"heat": ("thickness",), "beam": ()}
_SCOPE_NOTE = {"heat": "이 열 결과는 2차원 직사각형 판의 열전달(유한차분, 네 변 온도 고정)입니다. 판의 구멍·형상 연산은 이 계산에 반영되지 않습니다(두께는 표시용).",
               "beam": "이 보 결과는 양 끝 단순 지지보의 집중하중 해석해입니다. 판의 구멍·형상 연산은 이 계산에 쓰이지 않습니다."}
_FEM_DEPENDS = ("dims", "holes", "material", "load", "support", "mesh")
_FEM_STATE = {"current": "valid", "previous": "older_run", "prev_conditions": "stale_conditions", "prev_geometry": "stale_geometry"}


def _judge_inputs(kind: str, cond: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """결과의 계산 조건(cond)과 지금 입력(params)을 계산에 쓰는 입력 기준으로 대조한다(계산하지 않는다)."""
    used, shown = _SOLVER_INPUTS.get(kind, ()), _DISPLAY_ONLY.get(kind, ())
    diff = _diff_keys(cond, params)
    known = set(used) | set(shown)
    unknown = sorted(k for k in known if (k in (cond or {})) != (k in params))           # 한쪽에만 있는 입력은 같은 조건인지 알 수 없다
    unknown = [k for k in unknown if k not in diff]
    return {"diff": diff, "solver": [k for k in diff if k in used or k not in known], "display": [k for k in diff if k in shown], "unknown": unknown}


def _applicability(st: dict[str, Any], shape: str | None) -> dict[str, Any]:
    """'같은 입력 조건으로 계산됨'(relation)과 별개로, 이 결과를 지금의 CAD 형상에 쓸 수 있는지(저장된 구멍·형상 연산만 읽어 판정, 계산하지 않음).
    열 결과는 구멍 없는 직사각형 판의 계산이므로 구멍·필렛 등이 있는 현재 CAD에는 적용할 수 없다(재계산해도 같은 계산이라 해결되지 않는다)."""
    kind = st.get("kind")
    holes, feats = st.get("holes") or [], st.get("features") or []
    if kind == "beam":
        return {"state": "applicable", "reason": "보 해석은 판 CAD의 구멍·형상 연산과 무관한 단순 지지보 모델입니다", "recompute_resolves": False, "holes": 0, "features": 0}
    if kind != "heat":
        return {"state": "unknown", "reason": "결과 종류를 알 수 없어 현재 CAD에 적용 가능한지 확인할 수 없습니다", "recompute_resolves": False, "holes": 0, "features": 0}
    if not isinstance(holes, list) or not isinstance(feats, list):
        return {"state": "unknown", "reason": "저장된 형상을 확인하지 못해 현재 CAD에 적용 가능한지 판단할 수 없습니다(확인 필요)", "recompute_resolves": False, "holes": 0, "features": 0}
    if holes or feats:
        parts = ([f"구멍 {len(holes)}개"] if holes else []) + ([f"필렛·포켓 등 형상 연산 {len(feats)}개"] if feats else [])
        return {"state": "not_applicable_shape", "recompute_resolves": False, "holes": len(holes), "features": len(feats),
                "reason": "이 열 결과는 구멍 없는 직사각형 판의 계산입니다. 현재 CAD(" + ", ".join(parts) + ")는 이 계산에 반영되지 않아 현재 형상의 열 결과가 아닙니다. 구멍을 반영한 열 해석이 아니므로 [재계산]을 눌러도 해결되지 않습니다(같은 직사각형 판 계산이 다시 나옵니다)"}
    if shape == "복원 실패":
        return {"state": "unknown", "reason": "저장된 형상을 다시 만들지 못해 현재 CAD에 적용 가능한지 판단할 수 없습니다(확인 필요)", "recompute_resolves": False, "holes": 0, "features": 0}
    return {"state": "applicable", "reason": "현재 CAD는 구멍·형상 연산이 없는 직사각형 판이라 이 열 계산(직사각형 판)이 그대로 적용됩니다", "recompute_resolves": False, "holes": 0, "features": 0}


def _rv_core(st: dict[str, Any], rs: dict[str, Any], shape: str | None = None) -> dict[str, Any]:
    kind = st.get("kind")
    out: dict[str, Any] = {"kind": kind, "state": "none", "relation": "none", "affects_result": False, "recompute_needed": False, "messages": []}
    if kind not in _SOLVER_INPUTS:
        return out
    out["applicability"] = _applicability(st, shape)                    # 현재 CAD에 적용 가능한가(입력 일치 여부와 별개)
    out["input_basis"] = "none"                                          # same_input(같은 입력 조건으로 계산됨) | prior_conditions(이전 조건 기준) | unknown
    out.update({"depends_on": list(_SOLVER_INPUTS[kind]), "display_only": list(_DISPLAY_ONLY[kind]), "scope_note": _SCOPE_NOTE[kind],
                "solver_inputs_changed": [], "display_inputs_changed": [], "unknown_keys": []})
    if kind == "heat":
        out["not_used"] = {"holes": len(st.get("holes") or []), "features": len(st.get("features") or [])}
    sr = st.get("saved_result") if isinstance(st.get("saved_result"), dict) else None
    role = next((r for r in ("current", "current_prior") if r in (rs.get("roles") or {})), None)
    if not sr or not role or (rs.get("roles") or {}).get(role, {}).get("status") != "ok":
        out["reason"] = rs.get("state")
        if rs.get("state") == "legacy_inline":
            out.update({"state": "unknown", "relation": "unknown", "input_basis": "unknown"})
            out["messages"].append("옛 형식으로 저장된 결과라 어떤 입력으로 계산했는지 확인할 수 없습니다. 확인 필요: 현재 입력의 결과라고 단정하지 않습니다.")
        return out
    if sr.get("kind") != kind or not isinstance(sr.get("conditions"), dict) or not sr["conditions"]:
        out.update({"state": "unknown", "relation": "unknown", "input_basis": "unknown"})
        out["messages"].append("결과에 계산 조건이 기록되어 있지 않아 지금 입력의 결과인지 확인할 수 없습니다(확인 필요). 자동으로 다시 계산하지 않았습니다.")
        return out
    params = dict(((st.get("params") or {}).get(kind)) or {})
    j = _judge_inputs(kind, sr["conditions"], params)
    out.update({"role": role, "solver_inputs_changed": j["solver"], "display_inputs_changed": j["display"], "unknown_keys": j["unknown"], "result_id": sr.get("result_id"), "run_id": sr.get("run_id")})
    if j["diff"]:
        out["relation"] = "prev_conditions"
        out["input_basis"] = "prior_conditions" if j["solver"] else "same_input"
        out["affects_result"] = bool(j["solver"])
        out["recompute_needed"] = bool(j["solver"])
        out["state"] = "stale" if j["solver"] else "valid"
        if j["solver"]:
            out["messages"].append("이전 조건 기준의 결과입니다(현재 입력과 다른 값: " + ", ".join(j["solver"]) + "). 현재 입력의 결과가 아니며 자동으로 다시 계산하지 않았습니다. 결과 파일은 그대로 보존했고, 필요하면 [재계산]을 눌러 주세요.")
        if j["display"]:
            out["messages"].append("계산에 쓰이지 않는 표시용 입력(" + ", ".join(j["display"]) + ")이 결과가 기록한 값과 다릅니다. 결과 수치는 같지만 결과에 적힌 값은 이전 입력입니다.")
    elif j["unknown"]:
        out.update({"state": "unknown", "relation": "unknown", "input_basis": "unknown"})
        out["messages"].append("결과를 계산한 입력과 지금 입력의 항목이 달라(" + ", ".join(j["unknown"]) + ") 같은 조건인지 확인할 수 없습니다(확인 필요). 자동으로 다시 계산하지 않았습니다.")
    else:
        out.update({"state": "valid", "relation": "current", "input_basis": "same_input"})
    return out


def _result_validity(st: dict[str, Any], rs: dict[str, Any], shape: str | None = None) -> dict[str, Any]:
    out = _rv_core(st, rs, shape)
    if out.get("applicability"):
        _note_applicability(out)
        _note_prev_same(out, st)
    return out


def _note_applicability(out: dict[str, Any]) -> None:
    """현재 CAD에 적용할 수 없는 결과는 '재계산 필요'로만 두지 않고 이유와 재계산으로 풀리지 않음을 메시지로 남긴다."""
    a = out.get("applicability") or {}
    if a.get("state") == "not_applicable_shape":
        out["messages"].append(a["reason"] + ".")
    elif a.get("state") == "unknown":
        out["messages"].append(a["reason"] + ".")


def _note_prev_same(out: dict[str, Any], st: dict[str, Any]) -> None:
    refs = st.get("result_refs") or {}
    c, p = refs.get("current") or {}, refs.get("prev") or {}
    same = bool(c.get("result_id") and c.get("result_id") == p.get("result_id"))
    out["prev_same_as_current"] = same
    if same:
        out["messages"].append("이전 결과가 현재와 같은 조건입니다(결과 ID 동일). 서로 다른 조건의 비교가 아니므로 이전 대비 변화로 읽지 마세요.")


def _fem_validity(f: dict[str, Any], ver: str | None) -> dict[str, Any]:
    rel = f.get("relation")
    out: dict[str, Any] = {"run_id": f.get("run_id"), "result_id": f.get("result_id"), "cad_version": f.get("cad_version"), "current_version": ver, "file_status": f.get("file_status"),
                           "relation": rel, "depends_on": list(_FEM_DEPENDS), "can_recompute": f.get("can_recompute"), "recompute_needed": False, "messages": []}
    if f.get("file_status") != "ok":
        out.update({"state": "unavailable", "relation": "unknown"})
        out["messages"].append("FEM 결과 파일을 읽지 못해(" + str(f.get("file_status")) + ") 유효성을 판단할 수 없습니다. 자동으로 다시 계산하지 않았습니다.")
        return out
    if not ver or not f.get("cad_version"):
        out.update({"state": "unknown", "relation": "unknown"})
        out["messages"].append("현재 형상 버전 또는 결과의 형상 버전을 확인할 수 없어 지금 형상의 결과인지 판단할 수 없습니다(확인 필요). 자동으로 다시 계산하지 않았습니다.")
        return out
    out["state"] = _FEM_STATE.get(str(rel), "unknown")
    if rel == "prev_geometry":
        out["recompute_needed"] = True
        out["messages"].append(f"이전 형상 기준의 결과입니다(결과 형상 {f.get('cad_version')} → 현재 형상 {ver}). 현재 형상의 결과가 아니며 자동으로 다시 계산하지 않았습니다. 결과 파일은 그대로 보존했습니다.")
    elif rel == "prev_conditions":
        out["recompute_needed"] = True
        out["messages"].append("이전 조건(하중·재질 등) 기준의 결과입니다. 현재 확정 조건의 결과가 아니며 자동으로 다시 계산하지 않았습니다. 결과 파일은 그대로 보존했습니다.")
    return out


def result_validity(st: dict[str, Any], rs: dict[str, Any], fem: list[dict[str, Any]], shape: str | None = None) -> dict[str, Any]:
    """저장된 결과가 지금 입력·형상의 결과인지 판정한다(저장값만 읽는다. 물리 재계산·모델 호출·CAD 재생성은 하지 않는다)."""
    from cont.view.phys3d import fem_store
    ver = None
    if fem:
        p = st.get("params") or {}
        p = p.get(st["kind"], p) if isinstance(p.get(st["kind"]), dict) else p
        ver = fem_store.current_version(st["kind"], p, st.get("holes") or [], st.get("features") or [])
    return {"recompute_on_restore": False, "result": _result_validity(st, rs, shape), "fem": [_fem_validity(f, ver) for f in fem or []]}


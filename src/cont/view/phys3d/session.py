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
    _prepare_results(state)                              # 보·열 결과를 산출물 파일로(실패하면 세션 파일은 건드리지 않아 이전 저장이 남는다)
    st_rec = shape_record(state)
    if st_rec:
        state["shape_record"] = st_rec                   # 저장 시점의 형상 버전·CAD 구현·버전·부피(복원 때 같은 버전으로 다시 만들어졌는지 대조한다)
    p = _path(sid)
    with _lock(sid):                                    # 같은 프로세스 안 동시 저장: 확인과 쓰기를 한 덩어리로
        cur = _current_revision(p)
        if cur is not None and base_revision != cur:
            raise SessionConflict(cur, base_revision)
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


ROLES = ("current", "prev", "compare")      # 현재 결과 · 이전(보 비교) 결과 · 비교 B(열)


def _split_saved(sr: Any) -> dict[str, dict[str, Any]]:
    """화면이 보낸 saved_result를 역할별 {payload, conditions, computed_at}로 나눈다."""
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(sr, dict) or not isinstance(sr.get("payload"), dict):
        return out
    out["current"] = {"payload": sr["payload"], "conditions": sr.get("conditions") or {}, "computed_at": sr.get("computed_at")}
    for role, key in (("prev", "prev"), ("compare", "compare")):
        sub = sr.get(key)
        if isinstance(sub, dict) and isinstance(sub.get("payload"), dict):
            out[role] = {"payload": sub["payload"], "conditions": sub.get("conditions") or {}, "computed_at": sub.get("computed_at")}
    return out


def _check_complete(kind: str, payload: dict[str, Any], role: str) -> None:
    """저장하려는 결과가 온전한지 확인한다(일부 프레임만 있는 열 결과는 원래 결과로 저장하지 않는다. 채우거나 보간해 원본처럼 두지 않는다)."""
    if kind == "heat":
        t = ((payload.get("results") or {}).get("temperature") or {})
        times = (payload.get("time") or {}).get("times")
        fr = t.get("frames")
        if not (isinstance(times, list) and isinstance(fr, list) and times and len(fr) == len(times) and t.get("nx") and t.get("ny") and all(len(f) == t["nx"] * t["ny"] for f in fr)):
            raise SessionError(f"열 결과({role})의 프레임이 시간 배열·격자와 맞지 않아 저장하지 않았습니다. 이전 저장은 그대로입니다")
    elif not ((payload.get("results") or {}).get("deflection") and payload.get("geometry")):
        raise SessionError(f"보 결과({role})가 온전하지 않아 저장하지 않았습니다. 이전 저장은 그대로입니다")


def _solver_of(payload: dict[str, Any]) -> dict[str, Any]:
    pv = payload.get("provenance") or {}
    return {"source": pv.get("source"), "method": pv.get("method"), "support_scope": pv.get("support_scope")}


def _prepare_results(state: dict[str, Any]) -> None:
    """보·열 계산 결과를 FEM과 같은 계약(결과 ID·산출물 해시·계산 시각)으로 산출물 파일에 쓰고, 세션에는 포인터(result_refs)만 둔다.
    화면이 결과 본문 없이 포인터만 다시 보내면(저장 결과를 읽지 못해 입력만 복원한 상태) 포인터를 그대로 보존한다. 세션 ID는 결과 ID로 쓰지 않는다."""
    from cont.view.phys3d import fem_store
    sr = state.pop("saved_result", None)
    refs_in = state.pop("result_refs", None)
    parts = _split_saved(sr)
    refs: dict[str, dict[str, Any]] = {}
    kind = state["kind"]
    for role, part in parts.items():
        pay = part["payload"]
        if pay.get("kind") not in ("beam", "heat") or pay.get("kind") != kind:
            raise SessionError("저장할 결과의 종류가 세션의 종류와 다릅니다")
        _check_complete(kind, pay, role)
        refs[role] = fem_store.put_result(kind, pay, conditions=part["conditions"], version=pay.get("version"), solver=_solver_of(pay), units=pay.get("units") or {},
                                          calculated_at=part["computed_at"], role=role, produced=("calculated" if role != "current" else str((sr or {}).get("produced") or "calculated")),
                                          recomputed_from=(sr or {}).get("recomputed_from") if role == "current" else None,
                                          headline=str((pay.get("results") or {}).get("headline") or ""))
    if isinstance(refs_in, dict):                         # 포인터만 온 경우: 본문을 받은 역할은 덮어쓰지 않고, 나머지는 허용 키만 남겨 보존
        for role, q in refs_in.items():
            if role in ROLES and role not in refs and isinstance(q, dict):
                refs[role] = {k: q[k] for k in fem_store.POINTER_KEYS if k in q}
    if refs:
        state["result_refs"] = refs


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


def _load_results(st: dict[str, Any]) -> dict[str, Any]:
    """저장된 결과 포인터를 산출물에서 읽어 검증하고(재계산 없음) 읽힌 본문만 saved_result로 되살린다. 상태를 역할별로 알린다."""
    from cont.view.phys3d import fem_store
    refs = st.get("result_refs") or {}
    legacy = st.get("saved_result") if isinstance(st.get("saved_result"), dict) else None
    out: dict[str, Any] = {"state": "none", "roles": {}, "messages": []}
    if not refs:
        if legacy:
            out["state"] = "legacy_inline"
            out["messages"].append("옛 형식으로 저장된 결과입니다(산출물 해시 없음). 이 값은 그대로 표시하지만 무결성은 확인할 수 없습니다. 다시 저장하면 산출물 파일로 옮겨집니다(원본은 따로 보관).")
        else:
            out["state"] = "inputs_only"
            out["messages"].append("입력 복원 가능 · 저장 결과 없음(결과를 저장하기 전의 세션입니다).")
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
    if "current" in saved:
        cur = saved["current"]
        sr: dict[str, Any] = {"kind": cur["kind"], "computed_at": cur.get("calculated_at"), "conditions": cur.get("conditions"), "payload": cur["payload"],
                              "run_id": cur["run_id"], "result_id": cur["result_id"], "sha256": refs["current"].get("sha256"), "produced": cur.get("produced")}
        for role in ("prev", "compare"):
            if role in saved:
                sr[role] = {"payload": saved[role]["payload"], "conditions": saved[role].get("conditions"), "computed_at": saved[role].get("calculated_at"), "run_id": saved[role]["run_id"], "sha256": refs[role].get("sha256")}
        st["saved_result"] = sr
        out["state"] = "ok"
        for role in bad:
            out["messages"].append(f"비교용 결과({role})를 불러오지 못했습니다: {label.get(out['roles'][role]['status'], out['roles'][role]['status'])}. 현재 결과만 표시합니다.")
            out["state"] = "ok_compare_missing"
    else:
        st.pop("saved_result", None)
        why = label.get(out["roles"].get("current", {}).get("status"), "저장 결과 포인터가 없습니다")
        out["state"] = "result_unavailable"
        out["messages"].append(f"입력은 복원했지만 저장 결과가 없습니다({why}). 자동으로 다시 계산하지 않았습니다. 필요하면 [재계산]을 눌러 주세요.")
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
    st["restore_check"]["session_sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
    return body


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

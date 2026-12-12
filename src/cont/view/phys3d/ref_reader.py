"""소유자의 기존 기록을 ID·개정·해시로 읽는 읽기 전용 모듈 (세 화면 공유 상태의 읽기 어댑터 U2, docs/shared_state_map.md §4).

읽는 것: Studio 구조 기록(`structures/str-NNN-<해시12>.json`과 `studio_chat.json`의 결과 기록), phys3d 세션 파일, FAB 보드 항목.
이 모듈은 쓰지 않는다. 계산·CAD 재생성·모형 호출·대상 복제를 하지 않고, 새 상태 파일을 만들지 않으며, 소유자의 쓰기 경로를 부르지 않는다.

경로 규칙: 함수 인자에는 파일 경로가 없다. 참조는 ID(프로젝트·결과·세션·보드 항목)와 선택적 개정·해시뿐이다.
저장 루트는 환경 설정으로만 정한다(`CONT_STUDIO_ROOT` = Studio 서버의 --root, `CONT_PHYS3D_DATA` = phys3d 데이터 폴더. 후자는 session과 같은 기본값).
ID는 형식 정규식을 통과해야 하고, 해석한 파일이 루트 밖이거나 경로 중간에 심볼릭 링크가 있으면 거절한다('..'·절대 경로는 정규식에서 이미 걸린다).

결과는 항상 dict이고 `status`로 상태를 알린다. 어떤 실패도 다른 기록으로 대체하거나 고치지 않는다.
  ok            요청한 개정·해시와 일치하고 지금 기록이다
  stale         오래됨: 요청한 개정이 그 기록의 최신이 아니다(세션은 그 뒤 저장됨, Studio 결과는 같은 계통에 더 새 version이 있음). 지정한 기록 자체는 그대로 읽어 준다
  hash_mismatch 불일치: 요청한 해시·개정이 실제 기록과 다르거나, 기록이 자기 해시와 맞지 않는다
  unverified    읽을 수는 있지만 요청한 개정을 확인할 기록(대화 기록 등)이 없다
  missing       그 기록이 없다(저장 루트 미설정 포함)
  unreadable    파일을 읽을 수 없거나 형식이 깨졌다
  unsupported_schema  알 수 없는 스키마
  bad_ref       ID·개정·해시 형식이 맞지 않는다
  rejected      해석한 경로가 루트 밖이거나 심볼릭 링크를 지난다
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

ENV_STUDIO_ROOT = "CONT_STUDIO_ROOT"
ENV_PHYS3D_DATA = "CONT_PHYS3D_DATA"
SESSION_SCHEMA = "cont.phys3d.session/0.1"          # session.SCHEMA와 같아야 한다(시험이 대조한다)

OK, STALE, HASH_MISMATCH, UNVERIFIED = "ok", "stale", "hash_mismatch", "unverified"
MISSING, UNREADABLE, UNSUPPORTED, BAD_REF, REJECTED = "missing", "unreadable", "unsupported_schema", "bad_ref", "rejected"

_PROJECT = re.compile(r"^prj-\d{3,}$")
_STRUCT = re.compile(r"^str-\d{3,}-[0-9a-f]{12}$")
_SESSION = re.compile(r"^[a-z0-9-]{8,40}$")
_ITEM = re.compile(r"^fb-[0-9a-f]{4,32}$")
_SHA64 = re.compile(r"^[0-9a-f]{64}$")
_DIR = re.compile(r"^(\.|projects/prj-\d{3,})$")
MAX_READ = 20_000_000                                # 한 파일 읽기 상한(바이트)


def _out(status: str, **kw: Any) -> dict[str, Any]:
    return {"status": status, **kw}


def _bad_rev(v: Any) -> bool:
    return v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 0)


def _bad_sha(v: Any) -> bool:
    return v is not None and (not isinstance(v, str) or not _SHA64.match(v))


def _studio_root() -> Path | None:
    v = os.environ.get(ENV_STUDIO_ROOT)
    return Path(v) if v else None


def _phys3d_sessions() -> Path:
    return Path(os.environ.get(ENV_PHYS3D_DATA) or Path.home() / ".cont" / "phys3d") / "sessions"


def _resolve(root: Path, *parts: str) -> tuple[Path | None, str]:
    """root 아래의 파일 경로. 성분은 이미 형식 검사를 통과한 이름만 온다. 루트 밖이거나 링크를 지나면 (None, 이유)."""
    if not root.is_dir():
        return None, "missing"
    real_root = Path(os.path.realpath(root))
    cur = root
    for part in parts:
        if part in ("", ".", "..") or "/" in part or "\\" in part or os.path.isabs(part):
            return None, "rejected"
        cur = cur / part
        if os.path.islink(cur):
            return None, "rejected"
    real = Path(os.path.realpath(cur))
    if real != real_root and real_root not in real.parents:
        return None, "rejected"
    return cur, ""


def _read_bytes(p: Path) -> bytes | None:
    try:
        if not p.is_file() or p.stat().st_size > MAX_READ:
            return None
        return p.read_bytes()
    except OSError:
        return None


def _project_dir(project_id: str) -> tuple[tuple[Path, ...] | None, dict[str, Any] | None]:
    """프로젝트 폴더의 경로 성분(루트 아래). 없는 프로젝트는 오류로 돌려준다(다른 프로젝트로 대신 열지 않는다)."""
    root = _studio_root()
    if root is None or not root.is_dir():
        return None, _out(MISSING, reason="Studio 저장 루트가 설정되지 않았거나 없습니다")
    reg, _ = _resolve(root, "studio_projects.json")
    if reg is None:
        return None, _out(REJECTED, reason="프로젝트 목록 경로를 열 수 없습니다")
    raw = _read_bytes(reg)
    if raw is None:
        if reg.exists():
            return None, _out(UNREADABLE, reason="프로젝트 목록 파일을 읽을 수 없습니다")
        projects = [{"id": "prj-001", "dir": "."}]            # 목록 파일이 아직 없는 서버의 기본 프로젝트(Workspace와 같은 규칙)
    else:
        try:
            projects = json.loads(raw.decode("utf-8")).get("projects")
            if not isinstance(projects, list):
                raise ValueError
        except (ValueError, AttributeError):
            return None, _out(UNREADABLE, reason="프로젝트 목록 파일의 형식이 맞지 않습니다")
    info = next((p for p in projects if isinstance(p, dict) and p.get("id") == project_id), None)
    if info is None:
        return None, _out(MISSING, reason="그 프로젝트가 없습니다")
    d = info.get("dir")
    if not isinstance(d, str) or not _DIR.match(d):
        return None, _out(UNREADABLE, reason="프로젝트 폴더 항목의 모양이 맞지 않습니다")
    return (() if d == "." else tuple(d.split("/"))), None


# ---------------------------------------------------------------- Studio 구조 기록
def _chat_records(proj: tuple[str, ...]) -> list[dict[str, Any]] | None:
    """studio_chat.json의 구조 결과 기록들(읽기만). 파일이 없거나 읽을 수 없으면 None."""
    root = _studio_root()
    p, _ = _resolve(root, *proj, "studio_chat.json")
    raw = _read_bytes(p) if p is not None else None
    if raw is None:
        return None
    try:
        turns = json.loads(raw.decode("utf-8")).get("turns")
    except (ValueError, AttributeError):
        return None
    out = []
    for t in turns if isinstance(turns, list) else []:
        d = t.get("data") if isinstance(t, dict) else None
        r = d.get("structure") if isinstance(d, dict) else None
        if isinstance(r, dict) and isinstance(r.get("id"), str):
            out.append(r)
    return out


def read_studio_structure(project_id: str, result_id: str, *, revision: int | None = None, sha256: str | None = None) -> dict[str, Any]:
    """Studio 구조 결과를 (프로젝트 ID, 결과 ID)로 읽는다. 개정 = 결과 version(정수), 해시 = 결과 파일의 sha256."""
    if not isinstance(project_id, str) or not _PROJECT.match(project_id) or not isinstance(result_id, str) or not _STRUCT.match(result_id) or _bad_rev(revision) or _bad_sha(sha256):
        return _out(BAD_REF, reason="프로젝트 ID·결과 ID·개정·해시의 형식이 맞지 않습니다")
    proj, err = _project_dir(project_id)
    if err is not None:
        return err
    p, why = _resolve(_studio_root(), *proj, "structures", result_id + ".json")
    if p is None:
        return _out(REJECTED if why == "rejected" else MISSING, reason="결과 경로를 열 수 없습니다")
    raw = _read_bytes(p)
    if raw is None:
        return _out(MISSING if not p.exists() else UNREADABLE, reason="그 결과 파일이 없거나 읽을 수 없습니다")
    actual = hashlib.sha256(raw).hexdigest()
    base = {"kind": "studio_structure", "project_id": project_id, "id": result_id, "sha256": actual}
    if actual[:12] != result_id[-12:]:
        return _out(HASH_MISMATCH, reason="결과 파일 내용이 ID의 해시와 맞지 않습니다(바뀐 파일)", **base)
    if sha256 is not None and sha256 != actual:
        return _out(HASH_MISMATCH, reason="요청한 해시가 결과 파일의 해시와 다릅니다", expected_sha256=sha256, **base)
    try:
        body = json.loads(raw.decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError
    except ValueError:
        return _out(UNREADABLE, reason="결과 파일의 형식이 깨졌습니다", **base)
    recs = _chat_records(proj)
    rec = next((r for r in recs or [] if r["id"] == result_id), None)
    if rec is not None and rec.get("sha256") != actual:
        return _out(HASH_MISMATCH, reason="대화 기록에 적힌 해시와 결과 파일의 해시가 다릅니다", **base)
    version = rec.get("version") if rec else None
    latest = None
    if rec is not None:
        same = [r for r in recs if r.get("root") == rec.get("root") and isinstance(r.get("version"), int)]
        top = max(same, key=lambda r: r["version"], default=None)
        latest = {"id": top["id"], "version": top["version"]} if top else None
    base.update({"version": version, "latest": latest, "world": body.get("world"), "target_id": body.get("target_id"), "calc": body.get("calc"),
                 "spec": body.get("spec") if isinstance(body.get("spec"), dict) else None,
                 "world_version": rec.get("world_version") if rec else None})        # spec: 저장된 구조 정의(읽기 사본. beam_link가 시드 값을 대조할 때 쓴다)
    if revision is not None:
        if version is None:
            return _out(UNVERIFIED, reason="개정(version)을 확인할 대화 기록이 없습니다", **base)
        if version != revision:
            return _out(HASH_MISMATCH, reason=f"요청한 개정 {revision}이 이 결과의 version {version}과 다릅니다", **base)
    if latest and version is not None and latest["version"] > version:
        return _out(STALE, reason=f"같은 계통에 더 새 version {latest['version']}이 있습니다(지정한 결과는 그대로 읽었습니다)", **base)
    return _out(OK, **base)


# ---------------------------------------------------------------- phys3d 세션
def read_session(session_id: str, *, revision: int | None = None, sha256: str | None = None, include_state: bool = False) -> dict[str, Any]:
    """phys3d 세션을 ID로 읽는다. 개정 = 세션 revision, 해시 = 세션 파일 바이트의 sha256(session_sha256). 복원 검사·CAD 재생성·계산은 하지 않는다.
    include_state=True이면 입력 조건·출처·보류 항목·대화(최근 50줄)의 읽기 사본 `state_view`를 덧붙인다(기본은 꺼 둔다: 기존 응답 모양 그대로)."""
    if not isinstance(session_id, str) or not _SESSION.match(session_id) or _bad_rev(revision) or _bad_sha(sha256):
        return _out(BAD_REF, reason="세션 ID·개정·해시의 형식이 맞지 않습니다")
    p, why = _resolve(_phys3d_sessions(), session_id + ".json")
    if p is None:
        return _out(REJECTED if why == "rejected" else MISSING, reason="세션 경로를 열 수 없습니다")
    raw = _read_bytes(p)
    if raw is None:
        return _out(MISSING if not p.exists() else UNREADABLE, reason="그 세션 파일이 없거나 읽을 수 없습니다")
    try:
        body = json.loads(raw.decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError
    except ValueError:
        return _out(UNREADABLE, reason="세션 파일이 손상되었습니다")
    if body.get("schema") != SESSION_SCHEMA:
        return _out(UNSUPPORTED, reason=f"알 수 없는 세션 형식입니다: {body.get('schema')!r}")
    actual = hashlib.sha256(raw).hexdigest()
    st = body.get("state") if isinstance(body.get("state"), dict) else {}
    cur = body.get("revision") if isinstance(body.get("revision"), int) else 0
    refs = st.get("result_refs") if isinstance(st.get("result_refs"), dict) else {}
    info = {"kind": "phys3d_session", "id": session_id, "revision": cur, "session_sha256": actual, "saved_at": body.get("saved_at"), "state_kind": st.get("kind"),
            "link": st.get("link") if isinstance(st.get("link"), dict) else None,
            "saved_geom_version": (st.get("shape_record") or {}).get("version") if isinstance(st.get("shape_record"), dict) else None,
            "result_refs": {r: {k: q.get(k) for k in ("run_id", "result_id", "sha256")} for r, q in refs.items() if isinstance(q, dict)}}
    if include_state:
        info["state_view"] = {"params": st.get("params"), "sources": st.get("sources"), "link_pending": st.get("link_pending"), "holes": st.get("holes"),
                              "features": st.get("features"), "messages": (st.get("messages") or [])[-50:] if isinstance(st.get("messages"), list) else []}
    if revision is not None and revision != cur:
        if revision < cur:
            return _out(STALE, reason=f"세션이 그 뒤 저장되었습니다(요청 개정 {revision}, 현재 {cur})", **info)
        return _out(HASH_MISMATCH, reason=f"요청한 개정 {revision}이 저장된 개정 {cur}보다 큽니다", **info)
    if sha256 is not None and sha256 != actual:
        return _out(HASH_MISMATCH, reason="요청한 해시가 세션 파일의 해시와 다릅니다", expected_sha256=sha256, **info)
    return _out(OK, **info)


# ---------------------------------------------------------------- FAB 보드 항목
def _board_digest(body: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()   # fab.board._digest와 같은 식(시험이 대조한다)


def read_board_item(project_id: str, item_id: str, *, revision: int | None = None, sha256: str | None = None) -> dict[str, Any]:
    """FAB 보드 항목을 (프로젝트 ID, 항목 ID)로 읽는다. 개정 = 보드 revision, 해시 = 보드 본문 sha256(항목에는 해시가 없다). 보드 잠금·파일을 건드리지 않는다."""
    if not isinstance(project_id, str) or not _PROJECT.match(project_id) or not isinstance(item_id, str) or not _ITEM.match(item_id) or _bad_rev(revision) or _bad_sha(sha256):
        return _out(BAD_REF, reason="프로젝트 ID·항목 ID·개정·해시의 형식이 맞지 않습니다")
    proj, err = _project_dir(project_id)
    if err is not None:
        return err
    p, why = _resolve(_studio_root(), *proj, "fab_board.json")
    if p is None:
        return _out(REJECTED if why == "rejected" else MISSING, reason="보드 경로를 열 수 없습니다")
    raw = _read_bytes(p)
    if raw is None:
        return _out(MISSING if not p.exists() else UNREADABLE, reason="그 프로젝트의 보드 파일이 없거나 읽을 수 없습니다")
    try:
        doc = json.loads(raw.decode("utf-8"))
        body, rec_sha = doc["body"], doc["sha256"]
        if not isinstance(body, dict) or body.get("schema") != 1 or not isinstance(body.get("items"), list) or not isinstance(body.get("revision"), int):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return _out(UNREADABLE, reason="보드 파일의 형식이 깨졌습니다")
    base = {"kind": "fab_board_item", "project_id": project_id, "id": item_id, "board_revision": body["revision"], "board_sha256": rec_sha}
    if _board_digest(body) != rec_sha:
        return _out(HASH_MISMATCH, reason="보드 파일이 자기 해시와 맞지 않습니다(손상 또는 외부 수정)", **base)
    item = next((i for i in body["items"] if isinstance(i, dict) and i.get("item_id") == item_id), None)
    if item is None:
        return _out(MISSING, reason="그 항목이 보드에 없습니다", **base)
    base["item"] = dict(item)
    if revision is not None and revision != body["revision"]:
        if revision < body["revision"]:
            return _out(STALE, reason=f"보드가 그 뒤 바뀌었습니다(요청 개정 {revision}, 현재 {body['revision']})", **base)
        return _out(HASH_MISMATCH, reason=f"요청한 개정 {revision}이 보드 개정 {body['revision']}보다 큽니다", **base)
    if sha256 is not None and sha256 != rec_sha:
        return _out(HASH_MISMATCH, reason="요청한 해시가 보드 해시와 다릅니다", expected_sha256=sha256, **base)
    return _out(OK, **base)


# ---------------------------------------------------------------- link 읽기(참조 → 소유자 기록)
def read_link(link: dict[str, Any]) -> dict[str, Any]:
    """phys3d 세션의 `state.link`가 가리키는 기록들의 읽기 상태를 한꺼번에 돌려준다. 읽기만 하며 아무것도 고치지 않는다.
    `target`(cadmodel)은 소유 기록이 파일이 아니라 형상 정의이므로 여기서 CAD를 만들지 않고 참조 값을 그대로 돌려준다(대조는 호출한 쪽이 세션의 저장 형상과 한다)."""
    out: dict[str, Any] = {}
    sr, pid = link.get("studio_result"), link.get("project_id")
    if isinstance(sr, dict) and pid:
        out["studio_result"] = read_studio_structure(pid, sr.get("id"), revision=sr.get("version"), sha256=sr.get("sha256"))     # type: ignore[arg-type]
    elif isinstance(sr, dict):
        out["studio_result"] = _out(BAD_REF, reason="project_id 없이 Studio 결과를 읽을 수 없습니다")
    if isinstance(link.get("target"), dict):
        out["target"] = _out(OK if link["target"].get("kind") == "cadmodel" else BAD_REF, **{k: link["target"].get(k) for k in ("kind", "cad_version", "geom_hash")}, read_only=True)
    return out

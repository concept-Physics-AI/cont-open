"""Studio 결과 → Physics 작업 화면으로 넘길 참조(읽기 전용, 순수 변환).

- 만들어 내는 `link`는 phys3d 세션 `state.link`(v=1)와 같은 모양이다: 프로젝트 ID, Studio 결과 ID·version·sha256, world ID·version·대상 ID만 담는다.
  값 복사·파일 경로·주소는 담지 않는다(`cont.link.seed/1`의 `params`는 화면이 입력칸을 채우는 용도의 읽기 사본이고 link에는 들어가지 않는다).
- 이 모듈은 파일을 쓰지 않고 계산·모델을 부르지 않는다. 보 구조만 지원한다(관·컵은 Physics 작업 화면의 대상이 아니다).
- 구멍 판은 Studio 대상이 아니다(D1): 이 변환이 지원하지 않는 종류로 응답한다.
"""
from __future__ import annotations

import re
from typing import Any, Mapping
from urllib.parse import urlencode

SEED_SCHEMA = "cont.link.seed/1"
LINK_V = 1
_BASE = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~/-]*)?$")
_PROJECT = re.compile(r"^prj-\d{3,}$")
_RESULT = re.compile(r"^str-\d{3,}-[0-9a-f]{12}$")
_SHA64 = re.compile(r"^[0-9a-f]{64}$")
_WORLD_ID = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$")


def clean_base(v: str | None) -> str:
    """Physics 작업 화면 서버의 기준 주소. 형식이 맞지 않으면(계정·질의·조각 포함) 빈 값 = 지정 안 함."""
    v = (v or "").strip().rstrip("/")
    return v if _BASE.match(v) else ""


def open_url(base: str, project: str, result_id: str) -> str | None:
    """Physics 작업 화면을 같은 결과 ID로 여는 주소. 질의에는 프로젝트·결과 ID만 담는다."""
    base = clean_base(base)
    if not base or not _PROJECT.match(project or "") or not _RESULT.match(result_id or ""):
        return None
    return f"{base}/?" + urlencode({"project": project, "result": result_id})


def _unsupported(kind: str, reason: str) -> dict[str, Any]:
    return {"schema": SEED_SCHEMA, "supported": False, "reason": reason, "kind": kind, "params": None, "holes": None, "features": None, "link": None}


def physics_seed(rec: Mapping[str, Any], world: Mapping[str, Any] | None, base: str = "") -> dict[str, Any]:
    """구조 결과 기록(+저장된 world)에서 Physics에 넘길 시드를 만든다. 같은 기록이면 같은 결과(결정적)."""
    kind = str(rec.get("structure_kind") or rec.get("kind") or "")
    if rec.get("kind") != "structure":
        return _unsupported(kind, "구조 결과만 Physics 작업 화면의 대상이 됩니다(이미지·장면은 대상이 아닙니다)")
    if kind != "beam":
        return _unsupported(kind, "Physics 작업 화면은 보 대상만 이어 받습니다(관·컵·구멍 판은 아직 연결되지 않았습니다)")
    pid, rid, sha = str(rec.get("project") or ""), str(rec.get("id") or ""), str(rec.get("sha256") or "")
    ver = rec.get("version")
    wv = str((world or {}).get("version") or rec.get("world_version") or "")
    tid = rec.get("target_id")
    wid = (world or {}).get("id")
    if not (_PROJECT.match(pid) and _RESULT.match(rid) and _SHA64.match(sha) and isinstance(ver, int) and not isinstance(ver, bool) and ver >= 1 and _SHA64.match(wv)):
        return _unsupported(kind, "결과 기록의 ID·version·해시가 온전하지 않아 참조를 만들지 않았습니다")
    link: dict[str, Any] = {"v": LINK_V, "project_id": pid, "studio_result": {"id": rid, "version": ver, "sha256": sha}}
    world_ref: dict[str, Any] = {"version": wv}
    if isinstance(wid, str) and _WORLD_ID.match(wid):
        world_ref["id"] = wid
    elif isinstance(tid, str) and _WORLD_ID.match(tid):
        world_ref["id"] = "world." + tid.split("target.", 1)[-1]
    if "id" in world_ref:
        if isinstance(tid, str) and _WORLD_ID.match(tid):
            world_ref["target_id"] = tid
        link["world"] = {k: world_ref[k] for k in ("id", "version", "target_id") if k in world_ref}
    url = open_url(base, pid, rid)
    return {"schema": SEED_SCHEMA, "supported": True, "reason": None if url else "Physics 작업 화면 서버 주소(CONT_PHYS3D_URL)가 정해지지 않았습니다",
            "kind": "beam", "params": dict(rec.get("params") or {}), "holes": [], "features": [], "link": link, "open_url": url}

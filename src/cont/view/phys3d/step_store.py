"""STEP 산출물 보관: 한 번 내보낸 STEP 파일을 그대로 보관하고, 같은 산출물 ID로 같은 바이트를 다시 내준다.

흐름: 확정된 CAD 버전 → STEP 생성(1회) → 보관(put) → 보관된 파일의 sha256 표시 → 같은 파일 다운로드(get).
· 산출물 ID는 보관한 파일 바이트의 sha256에서 만든다(step-<해시 앞 20자>). 다시 내보내면 머리 시각이 달라 새 바이트가 되고, 그러면 새 산출물이 된다.
· 다운로드는 파일을 다시 만들지 않는다. 읽을 때마다 보관된 바이트의 sha256을 확인하고, 다르면 내주지 않고 오류로 알린다(머리 시각을 해시에서 빼지 않는다).
· 보관 위치는 세션 저장소 옆(`CONT_PHYS3D_DATA/artifacts/step`). 세션 결과 참조(ROLES)에는 넣지 않는 파생 산출물이다.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

_ID = re.compile(r"^step-[0-9a-f]{20}$")
_META_KEYS = ("artifact_id", "sha256", "bytes", "cad_version", "created_at")


class StepArtifactError(Exception):
    pass


def store_dir() -> Path:
    from cont.view.phys3d import session
    d = session.data_dir().parent / "artifacts" / "step"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _atomic(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def put(step: dict[str, Any]) -> dict[str, Any]:
    """cadjob 결과의 step(b64·sha256·version)을 그대로 보관하고 산출물 기록을 돌려준다. 보관 뒤 다시 읽어 해시를 확인한다."""
    raw = base64.b64decode(step["b64"])
    sha = hashlib.sha256(raw).hexdigest()
    if sha != step.get("sha256"):
        raise StepArtifactError("STEP 바이트와 보고된 sha256이 다릅니다(보관하지 않음)")
    aid = "step-" + sha[:20]
    d = store_dir()
    f = d / f"{aid}.step"
    if not f.exists() or hashlib.sha256(f.read_bytes()).hexdigest() != sha:
        _atomic(f, raw)
    meta = {"artifact_id": aid, "sha256": sha, "bytes": len(raw), "cad_version": step.get("version"), "created_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    m = d / f"{aid}.json"
    if not m.exists():
        _atomic(m, json.dumps(meta, ensure_ascii=False).encode("utf-8"))
    else:
        meta = json.loads(m.read_text(encoding="utf-8"))
    back = get(aid)                                           # 쓴 파일을 다시 읽어 검증한 뒤에만 내준다
    if back["sha256"] != sha:
        raise StepArtifactError("보관한 STEP을 다시 읽었을 때 해시가 다릅니다")
    return {k: meta.get(k) for k in _META_KEYS}


def get(aid: str) -> dict[str, Any]:
    """보관된 바이트와 기록. 없으면 없다고, 해시가 다르면 다르다고 오류로 알린다(재생성하지 않는다)."""
    if not _ID.match(aid or ""):
        raise StepArtifactError("산출물 ID 형식이 올바르지 않습니다")
    d = store_dir()
    f = d / f"{aid}.step"
    if not f.exists():
        raise StepArtifactError(f"산출물 {aid}이(가) 없습니다(다시 내보내면 새 산출물이 만들어집니다)")
    raw = f.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if "step-" + sha[:20] != aid:
        raise StepArtifactError(f"산출물 {aid}의 파일이 보관 당시와 다릅니다(해시 불일치, 내주지 않음)")
    try:
        meta = json.loads((d / f"{aid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    return {"artifact_id": aid, "sha256": sha, "bytes": len(raw), "cad_version": meta.get("cad_version"), "created_at": meta.get("created_at"), "raw": raw}

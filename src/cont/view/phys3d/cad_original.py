"""가져온 CAD 원본 보관: 올린 STEP·STL 바이트를 그대로 보관하고, 읽을 때마다 sha256을 다시 확인한다.

이미지 자산 등록부(`cont.assets`)는 이미지 확장자만 받는 형식이라 CAD 원본을 넣지 않는다. 대신 같은 자산 폴더 규칙(저장소 밖, 해시 확인, 덮어쓰지 않음)을
따르는 보관 위치를 세션 저장소 옆(`CONT_PHYS3D_DATA/../artifacts/cad_original`)에 둔다(`step_store`와 같은 방식). 같은 바이트는 한 번만 저장한다.
연결 정보(대상 ID·부위·개정)는 대상 기록(`gen_target`)에 있고, 여기에는 바이트와 해시만 있다.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

_ID = re.compile(r"^orig-[0-9a-f]{20}$")
FORMATS = ("step", "stl")


class OriginalError(Exception):
    pass


def store_dir() -> Path:
    from cont.view.phys3d import session
    d = session.data_dir().parent / "artifacts" / "cad_original"
    d.mkdir(parents=True, exist_ok=True)
    return d


def put(raw: bytes, fmt: str) -> dict:
    if fmt not in FORMATS:
        raise OriginalError("보관할 수 없는 형식입니다")
    sha = hashlib.sha256(raw).hexdigest()
    aid = "orig-" + sha[:20]
    f = store_dir() / f"{aid}.{fmt}"
    if not f.exists() or hashlib.sha256(f.read_bytes()).hexdigest() != sha:
        fd, tmp = tempfile.mkstemp(dir=str(f.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as w:
                w.write(raw)
                w.flush()
                os.fsync(w.fileno())
            os.replace(tmp, f)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    back = hashlib.sha256(f.read_bytes()).hexdigest()
    if back != sha:
        raise OriginalError("보관 뒤 다시 읽은 해시가 다릅니다")
    return {"artifact_id": aid, "sha256": sha, "bytes": len(raw), "format": fmt}


def get(aid: str, sha256: str | None = None) -> dict:
    """보관된 원본 바이트. 해시가 기록과 다르면 내주지 않는다."""
    if not _ID.match(aid or ""):
        raise OriginalError("원본 ID 형식이 올바르지 않습니다")
    for fmt in FORMATS:
        f = store_dir() / f"{aid}.{fmt}"
        if f.is_file():
            raw = f.read_bytes()
            sha = hashlib.sha256(raw).hexdigest()
            if not sha.startswith(aid[5:]) or (sha256 and sha != sha256):
                raise OriginalError("보관된 원본의 해시가 기록과 다릅니다(내주지 않음)")
            return {"artifact_id": aid, "sha256": sha, "bytes": raw, "format": fmt, "size": len(raw)}
    raise OriginalError("보관된 원본이 없습니다")

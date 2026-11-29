"""실행본 식별: 서버 프로세스가 시작할 때 읽은 코드 SHA·모듈 경로·설정 지문·시작 시각을 한 번 고정한다.

소스 폴더의 현재 HEAD는 실행 증거가 아니다(시작 뒤에 폴더가 바뀔 수 있다). 이 기록은 시작 때 한 번만 만들고 바꾸지 않는다.
git을 읽지 못하면 sha는 빈 문자열이고 sha_source에 이유가 남는다(없는 값을 지어내지 않는다).
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _git(root: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def capture(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """시작 시점의 신원 기록. config는 설정 지문의 입력(키 값이 아니라 이름·공급자 같은 선택값만 넣을 것)."""
    import cont
    mod = Path(cont.__file__).resolve().parent
    repo = _git(mod, "rev-parse", "--show-toplevel")
    sha = _git(mod, "rev-parse", "HEAD") if repo else None
    dirty = bool(_git(mod, "status", "--porcelain", "--", str(mod))) if sha else None
    cfg = json.dumps(config or {}, sort_keys=True, ensure_ascii=False, default=str)
    return {
        "code_sha": sha or "",
        "sha_source": "git rev-parse HEAD (시작 시점)" if sha else "git 저장소를 읽지 못함(sha 미확인)",
        "tree_dirty_at_start": dirty,
        "module_path": str(mod),
        "config_fingerprint": hashlib.sha256(cfg.encode("utf-8")).hexdigest()[:16],
        "config": json.loads(cfg),
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pid": os.getpid(),
        "python": sys.version.split()[0],
    }

"""FAB 내 작업(보드): 프로젝트별로 결과(또는 자산)의 특정 version을 고정해 담는 목록. 원본을 복사하지 않고 참조만 저장한다.

- 항목 = 결과/자산 참조 + 고정한 version + 제목 + 순서. 새 version이 생겨도 자동으로 바뀌지 않는다(사용자가 새 version으로 바꾼다).
- 삭제는 보드 항목만 지운다. 원본 결과는 건드리지 않는다.
- 두 창이 같은 보드를 고치면 expected_revision이 다를 때 Conflict(409)로 거절한다. 조용히 덮어쓰지 않는다.
- 저장은 임시 파일에 쓰고 해시를 확인한 뒤 교체한다. 읽을 때 형식·해시가 맞지 않으면 빈 보드로 초기화하지 않고 BoardError를 낸다.
- 보드 파일은 프로젝트 root의 fab_board.json 하나다(프로젝트 간 참조는 허용하지 않는다).

동시성 경계
- 같은 파일(정규화한 절대 경로)을 다루는 모든 Board 객체는 하나의 프로세스 내 잠금을 공유한다. 요청마다 Board를 새로 만들어도 같은 잠금을 쓴다.
- 읽기 → expected_revision 검사 → 변경 → 직렬화·저장 전체가 그 잠금 안에서 일어난다. os.replace는 부분 파일만 막고 읽기·수정 경쟁은 이 잠금이 막는다.
- 여기에 같은 폴더의 fab_board.lock에 OS 파일 잠금(POSIX flock / Windows msvcrt)을 함께 건다. POSIX에서 별도 프로세스 시험으로 확인했다.
  Windows 경로는 코드만 있고 이 저장소 시험에서는 실행하지 않았다(미검증).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

FILE = "fab_board.json"
LOCK_FILE = "fab_board.lock"
KINDS = ("result", "asset")
REF_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
MAX_ITEMS = 200
MAX_TITLE = 120


class BoardError(Exception):
    pass


class Conflict(BoardError):
    def __init__(self, current: int):
        super().__init__(f"다른 창에서 보드가 먼저 바뀌었습니다(현재 revision {current}). 새로 불러온 뒤 다시 시도하세요")
        self.current = current


def _digest(body: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _shared_lock(path: Path) -> threading.RLock:
    """정규화한 파일 경로마다 하나뿐인 잠금. 상대 경로·심볼릭 링크·다른 Board 객체가 같은 파일을 가리키면 같은 잠금이 된다."""
    key = os.path.normcase(os.path.realpath(path))
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


@contextmanager
def _os_lock(path: Path):
    """다른 프로세스와의 쓰기 경쟁을 막는 OS 파일 잠금(기다린다). 잠금 파일은 데이터가 아니라 잠금 용도다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path.with_name(LOCK_FILE), "a+b")
    try:
        if os.name == "nt":                                                    # pragma: no cover - Windows 경로는 이 환경에서 실행하지 않았다
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == "nt":                                                # pragma: no cover
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            f.close()                                                          # POSIX는 닫으면 잠금이 풀린다


class Board:
    def __init__(self, root: Path | str, project_id: str = "default"):
        self.path = Path(root) / FILE
        self.project_id = project_id
        self._lock = _shared_lock(self.path)                                   # 객체마다가 아니라 파일마다 하나

    # ---- 읽기·쓰기
    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"schema": 1, "project": self.project_id, "revision": 0, "items": []}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            body, sha = raw["body"], raw["sha256"]
        except (OSError, ValueError, KeyError, TypeError):
            raise BoardError("보드 파일을 읽지 못했습니다(손상). 빈 보드로 덮어쓰지 않았습니다") from None
        if _digest(body) != sha or body.get("schema") != 1 or not isinstance(body.get("items"), list) or not isinstance(body.get("revision"), int):
            raise BoardError("보드 파일의 해시나 형식이 맞지 않습니다(손상 또는 외부 수정). 빈 보드로 덮어쓰지 않았습니다")
        return body

    def _write(self, body: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(FILE + ".tmp")
        tmp.write_text(json.dumps({"body": body, "sha256": _digest(body)}, ensure_ascii=False), encoding="utf-8")
        check = json.loads(tmp.read_text(encoding="utf-8"))
        if _digest(check["body"]) != check["sha256"]:
            raise BoardError("보드 임시 파일 검증에 실패해 교체하지 않았습니다")
        os.replace(tmp, self.path)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._read()

    def item(self, item_id: str) -> dict[str, Any] | None:
        return next((i for i in self.snapshot()["items"] if i["item_id"] == item_id), None)

    # ---- 변경: 모두 expected_revision을 확인한다
    def _mutate(self, expected: Any, fn) -> dict[str, Any]:                       # type: ignore[no-untyped-def]
        if isinstance(expected, bool) or not isinstance(expected, int):
            raise BoardError("expected_revision(정수)이 필요합니다")
        with self._lock, _os_lock(self.path):
            body = self._read()
            if body["revision"] != expected:
                raise Conflict(body["revision"])
            fn(body["items"])
            body["revision"] += 1
            self._write(body)
            return body

    def add(self, kind: str, ref_id: str, version: int | None, title: str, expected_revision: int) -> dict[str, Any]:
        if kind not in KINDS or not isinstance(ref_id, str) or not REF_RE.match(ref_id):
            raise BoardError("kind(result·asset)와 ref_id 형식이 맞지 않습니다")
        if version is not None and (isinstance(version, bool) or not isinstance(version, int) or version < 1):
            raise BoardError("version은 1 이상의 정수여야 합니다")
        title = str(title or ref_id).strip()[:MAX_TITLE] or ref_id

        def fn(items: list[dict[str, Any]]) -> None:
            if len(items) >= MAX_ITEMS:
                raise BoardError(f"보드에는 {MAX_ITEMS}개까지 담을 수 있습니다")
            if any(i["kind"] == kind and i["ref_id"] == ref_id for i in items):
                raise BoardError("이미 담긴 항목입니다(같은 결과 version은 한 번만)")
            items.append({"item_id": "fb-" + secrets.token_hex(5), "kind": kind, "ref_id": ref_id, "pinned_version": version, "title": title,
                          "added_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        return self._mutate(expected_revision, fn)

    def remove(self, item_id: str, expected_revision: int) -> dict[str, Any]:
        def fn(items: list[dict[str, Any]]) -> None:
            n = len(items)
            items[:] = [i for i in items if i["item_id"] != item_id]
            if len(items) == n:
                raise BoardError("그 항목이 보드에 없습니다")
        return self._mutate(expected_revision, fn)

    def move(self, item_id: str, to_index: int, expected_revision: int) -> dict[str, Any]:
        if isinstance(to_index, bool) or not isinstance(to_index, int):
            raise BoardError("to_index(정수)가 필요합니다")

        def fn(items: list[dict[str, Any]]) -> None:
            cur = next((k for k, i in enumerate(items) if i["item_id"] == item_id), None)
            if cur is None:
                raise BoardError("그 항목이 보드에 없습니다")
            if not 0 <= to_index < len(items):
                raise BoardError("이동할 위치가 보드 범위 밖입니다")
            items.insert(to_index, items.pop(cur))
        return self._mutate(expected_revision, fn)

    def repin(self, item_id: str, ref_id: str, version: int, expected_revision: int, lineage: Any = None) -> dict[str, Any]:
        """새 version으로 바꾼다(사용자가 명시적으로 고른 경우만). 이전 고정은 이 보드에서 사라지지만 원본 결과는 그대로다.
        lineage(item, ref_id, version)가 주어지면 잠금 안에서 호출해 같은 계보인지 확인한다(아니면 BoardError)."""
        if not isinstance(ref_id, str) or not REF_RE.match(ref_id) or isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise BoardError("ref_id·version 형식이 맞지 않습니다")

        def fn(items: list[dict[str, Any]]) -> None:
            it = next((i for i in items if i["item_id"] == item_id), None)
            if it is None:
                raise BoardError("그 항목이 보드에 없습니다")
            if it["kind"] != "result":
                raise BoardError("자산 항목은 새 version으로 바꿀 수 없습니다")
            if lineage is not None:
                lineage(it, ref_id, version)
            if any(o is not it and o["kind"] == "result" and o["ref_id"] == ref_id for o in items):
                raise BoardError("이미 보드에 담긴 결과입니다")
            it["ref_id"], it["pinned_version"] = ref_id, version
        return self._mutate(expected_revision, fn)

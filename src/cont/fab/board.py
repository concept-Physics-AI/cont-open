"""FAB 내 작업(보드): 프로젝트별로 결과(또는 자산)의 특정 version을 고정해 담는 목록. 원본을 복사하지 않고 참조만 저장한다.

- 항목 = 결과/자산 참조 + 고정한 version + 제목 + 순서. 새 version이 생겨도 자동으로 바뀌지 않는다(사용자가 새 version으로 바꾼다).
- 삭제는 보드 항목만 지운다. 원본 결과는 건드리지 않는다.
- 두 창이 같은 보드를 고치면 expected_revision이 다를 때 Conflict(409)로 거절한다. 조용히 덮어쓰지 않는다.
- 저장은 임시 파일에 쓰고 해시를 확인한 뒤 교체한다. 읽을 때 형식·해시가 맞지 않으면 빈 보드로 초기화하지 않고 BoardError를 낸다.
- 보드 파일은 프로젝트 root의 fab_board.json 하나다(프로젝트 간 참조는 허용하지 않는다).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

FILE = "fab_board.json"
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


class Board:
    def __init__(self, root: Path | str, project_id: str = "default"):
        self.path = Path(root) / FILE
        self.project_id = project_id
        self._lock = threading.RLock()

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

    # ---- 변경: 모두 expected_revision을 확인한다
    def _mutate(self, expected: Any, fn) -> dict[str, Any]:                       # type: ignore[no-untyped-def]
        if isinstance(expected, bool) or not isinstance(expected, int):
            raise BoardError("expected_revision(정수)이 필요합니다")
        with self._lock:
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

    def repin(self, item_id: str, ref_id: str, version: int, expected_revision: int) -> dict[str, Any]:
        """새 version으로 바꾼다(사용자가 명시적으로 고른 경우만). 이전 고정은 이 보드에서 사라지지만 원본 결과는 그대로다."""
        if not isinstance(ref_id, str) or not REF_RE.match(ref_id) or isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise BoardError("ref_id·version 형식이 맞지 않습니다")

        def fn(items: list[dict[str, Any]]) -> None:
            it = next((i for i in items if i["item_id"] == item_id), None)
            if it is None:
                raise BoardError("그 항목이 보드에 없습니다")
            it["ref_id"], it["pinned_version"] = ref_id, version
        return self._mutate(expected_revision, fn)

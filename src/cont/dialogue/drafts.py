"""FAB → Studio 질문 초안(구조화 전달).

질문 본문과 긴 참조를 URL에 넣지 않는다. 서버가 이 프로젝트 폴더에 초안(drf-…)을 저장하고, 화면은 초안 ID만 주소에 담는다.
- 자료는 `{kind, id, revision}`(kind는 asset·옛 result·공통 결과 종류) 참조로 담고, 저장할 때와 **읽을 때마다** 존재·소속을 다시 검사한다(삭제·변경된 자료는 상태로 알린다).
- 초안 읽기·저장은 모델을 부르지 않는다. 사용자가 Studio에서 보내기를 눌러야 대화가 시작된다.
- 소유권: 초안은 호출한 사용자의 프로젝트 폴더에만 저장된다. 다른 사용자·다른 프로젝트의 초안 ID는 찾을 수 없다(404).
- 만료: 7일이 지나면 expired로 읽힌다(파일은 지우지 않는다).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

DIR = "drafts"
DRAFT_ID = re.compile(r"^drf-[0-9a-f]{16}$")
TTL_S = 7 * 24 * 3600
MAX_TEXT, MAX_REFS = 2000, 20
KINDS = ("asset", "material", "result", "image", "scene", "structure", "s8_run", "pin", "physics_pin")   # asset=자산 레지스트리, result=옛 FAB 참조(종류 없음), 그 밖은 공통 결과 목록(results_index.KINDS)과 같은 이름


class DraftError(ValueError):
    pass


def _clean_refs(refs: Any) -> list[dict[str, Any]]:
    if not isinstance(refs, list) or len(refs) > MAX_REFS:
        raise DraftError("자료 목록은 %d개 이하여야 합니다" % MAX_REFS)
    out = []
    for r in refs:
        if not isinstance(r, dict) or r.get("kind") not in KINDS or not isinstance(r.get("id"), str) or not r["id"] or len(r["id"]) > 80:
            raise DraftError("자료 참조 형식이 맞지 않습니다(kind=asset|material|result|image|scene|structure|s8_run|pin|physics_pin, id)")
        rev = r.get("revision")
        if rev is not None and (isinstance(rev, bool) or not isinstance(rev, int)):
            raise DraftError("개정은 정수여야 합니다")
        out.append({"kind": r["kind"], "id": r["id"], "revision": rev})
    return out


def check_refs(refs: list[dict[str, Any]], exists: Callable[[dict[str, Any]], str]) -> list[dict[str, Any]]:
    """각 참조의 현재 상태(ok · missing · changed …)를 붙인다. exists는 서버가 소유권을 확인해 주는 함수."""
    return [{**r, "status": exists(r)} for r in refs]


class DraftStore:
    def __init__(self, root: Path | str | None):
        self.root = Path(root) if root is not None else None

    def create(self, text: Any, refs: Any, exists: Callable[[dict[str, Any]], str], now: float | None = None) -> dict[str, Any]:
        if self.root is None:
            raise DraftError("저장 폴더가 없는 임시 세션에서는 초안을 만들 수 없습니다")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            raise DraftError("질문은 1~%d자여야 합니다" % MAX_TEXT)
        clean = _clean_refs(refs)
        checked = check_refs(clean, exists)
        bad = [r for r in checked if r["status"] != "ok"]
        if bad:
            raise DraftError("프로젝트에서 확인되지 않는 자료가 있어 초안을 만들지 않았습니다: " + ", ".join(r["id"] for r in bad[:5]))
        did = "drf-" + secrets.token_hex(8)
        doc = {"schema": "cont.draft/1", "draft_id": did, "text": text, "refs": clean, "created_at": now if now is not None else time.time()}
        d = self.root / DIR
        d.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".drf.", suffix=".tmp", dir=str(d))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, d / (did + ".json"))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return {"draft_id": did, "refs": checked}

    def read(self, did: str, exists: Callable[[dict[str, Any]], str], now: float | None = None) -> tuple[int, dict[str, Any]]:
        """(HTTP 상태, 본문). 읽을 때마다 참조를 다시 검사한다."""
        if self.root is None or not isinstance(did, str) or not DRAFT_ID.match(did):
            return 404, {"error": "그 초안이 없습니다"}
        p = self.root / DIR / (did + ".json")
        if not p.is_file() or p.is_symlink():
            return 404, {"error": "그 초안이 없습니다"}
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            if doc.get("schema") != "cont.draft/1" or doc.get("draft_id") != did:
                raise ValueError
            refs = _clean_refs(doc["refs"])
        except (OSError, ValueError, KeyError, DraftError):
            return 422, {"error": "초안 파일을 읽을 수 없습니다"}
        t = now if now is not None else time.time()
        if t - float(doc.get("created_at", 0)) > TTL_S:
            return 410, {"error": "초안이 만료되었습니다. FAB에서 다시 보내 주세요", "state": "expired"}
        checked = check_refs(refs, exists)
        return 200, {"draft_id": did, "text": doc["text"], "refs": checked, "sendable": all(r["status"] == "ok" for r in checked)}

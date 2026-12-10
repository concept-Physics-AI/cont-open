"""브라우저에만 저장된 FAB 작업 배치(`/fab#work`)를 프로젝트의 내 작업(`/fab/board`)으로 가져온다(UI-04).

규칙(UI v2 명세 §7): 미리보기 → 사용자 확인 → 서버 저장 → 동일성 확인. 원본(브라우저 localStorage)은 건드리지 않는다.
- 가져온 배치 전체는 `fab_imports/imp-<sha24>.json`에 내용 주소로 보존한다(같은 내용을 다시 가져오면 같은 ID, 중복 항목을 만들지 않는다).
- 참조 이미지(asset) 블록은 보드 항목(kind=asset)으로 옮긴다. 산업 카탈로그 블록(item)은 보드 항목이 될 수 없어 보존 기록에만 남기고 그렇게 알린다.
- 저장 뒤 읽어 해시와 보드 항목 존재를 확인하고, 하나라도 맞지 않으면 '완료'로 답하지 않는다(보드에 이미 들어간 항목은 그대로이며 제거는 사용자가 한다).
- 계산·모형 호출·결과 생성은 없다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from .board import REF_RE

IMPORT_DIR = "fab_imports"
MAX_BLOCKS = 200
_ID = re.compile(r"^imp-[0-9a-f]{24}$")


def _digest(o: Any) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def normalize(layout: Any) -> tuple[dict[str, Any] | None, str]:
    """브라우저 배치(tray·blocks)를 검증해 보존용 형태로 줄인다. 알 수 없는 필드와 긴 문자열은 버린다."""
    if not isinstance(layout, dict):
        return None, "배치 형식이 맞지 않습니다"
    tray = layout.get("tray") or []
    blocks = layout.get("blocks") or []
    if not isinstance(tray, list) or not isinstance(blocks, list) or len(blocks) > MAX_BLOCKS or len(tray) > MAX_BLOCKS:
        return None, f"배치는 {MAX_BLOCKS}개까지 가져올 수 있습니다"
    t = [str(x) for x in tray if isinstance(x, (str, int)) and REF_RE.match(str(x))]
    b = []
    for x in blocks:
        if not isinstance(x, dict) or x.get("kind") not in ("asset", "item"):
            continue
        ref = str(x.get("ref") or "")
        if x["kind"] == "asset" and not REF_RE.match(ref):
            continue
        b.append({"kind": x["kind"], "ref": ref[:120], "title": str(x.get("title") or ref)[:120], "label": str(x.get("label") or "")[:60], "size": str(x.get("size") or "M")[:3]})
    return {"tray": t, "blocks": b}, ""


def preview(layout: Any) -> dict[str, Any]:
    doc, why = normalize(layout)
    if doc is None:
        return {"ok": False, "error": why}
    assets = sorted({x["ref"] for x in doc["blocks"] if x["kind"] == "asset"} | set(doc["tray"]))
    items = [x for x in doc["blocks"] if x["kind"] == "item"]
    return {"ok": True, "assets": len(assets), "catalog_items": len(items), "blocks": len(doc["blocks"]), "tray": len(doc["tray"]), "sha256": _digest(doc)}


def import_layout(root: Path | str | None, board: Any, layout: Any, expected_revision: int, titles: dict[str, str] | None = None) -> dict[str, Any]:
    if root is None:
        return {"ok": False, "error": "저장 폴더가 없는 임시 세션에서는 가져올 수 없습니다"}
    doc, why = normalize(layout)
    if doc is None:
        return {"ok": False, "error": why}
    sha = _digest(doc)
    iid = "imp-" + sha[:24]
    d = Path(root) / IMPORT_DIR
    d.mkdir(parents=True, exist_ok=True)
    path = d / (iid + ".json")
    rec = {"schema": "cont.fab.local_import/1", "layout": doc, "sha256": sha}
    created = not path.exists()
    if created:
        fd, tmp = tempfile.mkstemp(prefix=".imp.", suffix=".tmp", dir=str(d))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(rec, f, ensure_ascii=False); f.flush(); os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try: os.unlink(tmp)
            except OSError: pass
            raise
    assets = sorted({x["ref"] for x in doc["blocks"] if x["kind"] == "asset"} | set(doc["tray"]))
    have = {i["ref_id"] for i in board.snapshot()["items"] if i["kind"] == "asset"}
    rev, added, skipped = expected_revision, [], []
    for a in assets:
        if a in have:
            skipped.append(a); continue
        rev = board.add("asset", a, None, (titles or {}).get(a) or a, rev)["revision"]
        added.append(a)
    # 동일성 확인: 보존 파일을 다시 읽어 해시가 맞고, 모든 자산이 보드에 있어야 완료
    back = json.loads(path.read_text(encoding="utf-8"))
    now = {i["ref_id"] for i in board.snapshot()["items"] if i["kind"] == "asset"}
    ok = back.get("sha256") == sha and _digest(back.get("layout")) == sha and set(assets) <= now
    return {"ok": ok, "import_id": iid, "sha256": sha, "created": created, "added": len(added), "already_on_board": len(skipped), "catalog_items_kept_only_in_record": sum(1 for x in doc["blocks"] if x["kind"] == "item"),
            "revision": rev, **({} if ok else {"error": "가져온 내용이 확인되지 않아 완료로 표시하지 않습니다"})}

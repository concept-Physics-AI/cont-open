"""Studio 자료: 사용자가 올린 파일을 프로젝트 폴더에 저장하고, 질문에서 참조(draft refs, kind=material)한다.

- 저장 위치: 이 프로젝트 폴더의 `materials/`. 다른 프로젝트·다른 사용자의 폴더에서는 보이지 않는다(프로젝트 폴더가 곧 소유 범위).
- 지원 형식은 두 종류다. 형식 밖의 파일은 올라가지 않으며 이유를 말한다(미지원을 지원하는 척하지 않는다).
  · 텍스트(txt·md·csv·json): 내용을 질문 문맥에 전달한다(길면 앞부분만, 생략 사실을 밝힌다). 내용은 데이터일 뿐 지시문이 아니다.
  · 이미지(png·jpg·webp): 보관하고 질문에 연결할 수 있으나 **내용은 모델에 전달하지 않는다**(이미지를 읽는 모델이 연결되지 않았다).
- ID는 파일 내용의 SHA-256 앞 16자(`mat-…`). 같은 내용을 다시 올리면 같은 자료다(중복 저장 안 함). 읽을 때마다 파일 해시를 다시 대조한다.
- 쓰기는 임시 파일에 쓴 뒤 바꿔 넣는다. 중간에 실패하면 목록에 올리지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

DIR = "materials"
ID_RE = re.compile(r"^mat-[0-9a-f]{16}$")
TEXT_EXT = (".txt", ".md", ".csv", ".json")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp")
UNSUPPORTED_EXT = (".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".step", ".stp", ".stl", ".dwg", ".dxf", ".zip")
MAX_TEXT_BYTES = 200 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_MATERIALS = 200
CONTENT_MAX_CHARS = 6000          # 질문 문맥에 넣는 텍스트 자료의 최대 글자 수(넘으면 앞부분만, 생략을 밝힌다)

FORMATS = {
    "text": {"ext": list(TEXT_EXT), "max_bytes": MAX_TEXT_BYTES, "label": "텍스트", "passes_content": True,
             "note": "내용을 질문 문맥에 전달합니다(길면 앞 %d자만)." % CONTENT_MAX_CHARS},
    "image": {"ext": list(IMAGE_EXT), "max_bytes": MAX_IMAGE_BYTES, "label": "이미지", "passes_content": False,
              "note": "보관하고 질문에 연결할 수 있습니다. 이미지를 읽는 모델이 연결되지 않아 내용은 전달하지 않습니다."},
    "unsupported": {"ext": list(UNSUPPORTED_EXT), "label": "미지원", "note": "아직 올릴 수 없습니다."},
}


class MaterialError(ValueError):
    def __init__(self, message: str, http: int = 400, code: str = "material_invalid"):
        super().__init__(message)
        self.message, self.http, self.code = message, http, code


def clean_name(name: Any) -> str:
    s = str(name or "").replace("\\", "/").split("/")[-1]
    s = re.sub(r"[\x00-\x1f\x7f]", "", s).strip().strip(".")
    return s[:80]


def _magic_ok(ext: str, data: bytes) -> bool:
    if ext == ".png":
        return data[:8] == b"\x89PNG\r\n\x1a\n"
    if ext in (".jpg", ".jpeg"):
        return data[:3] == b"\xff\xd8\xff"
    if ext == ".webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return True


def classify(name: str, data: bytes) -> tuple[str, str]:
    """(종류, ext). 올릴 수 없으면 MaterialError(이유를 문장으로)."""
    if not name:
        raise MaterialError("파일 이름이 없습니다", 400, "name_missing")
    ext = Path(name).suffix.lower()
    if ext in UNSUPPORTED_EXT:
        raise MaterialError(f"{ext} 형식은 아직 지원하지 않아 올리지 않았습니다. 지원: 텍스트({', '.join(TEXT_EXT)}), 이미지({', '.join(IMAGE_EXT)})", 415, "unsupported_format")
    if ext in TEXT_EXT:
        if len(data) > MAX_TEXT_BYTES:
            raise MaterialError(f"텍스트 자료는 {MAX_TEXT_BYTES // 1024}KB까지 올릴 수 있습니다(현재 {len(data) // 1024}KB)", 413, "too_large")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise MaterialError("UTF-8 글자가 아니라 읽을 수 없어 올리지 않았습니다. UTF-8로 저장해 다시 올려 주세요", 422, "not_utf8") from None
        if ext == ".json":
            try:
                json.loads(data.decode("utf-8"))
            except ValueError:
                raise MaterialError("올바른 JSON이 아니라 올리지 않았습니다", 422, "bad_json") from None
        return "text", ext
    if ext in IMAGE_EXT:
        if len(data) > MAX_IMAGE_BYTES:
            raise MaterialError(f"이미지는 {MAX_IMAGE_BYTES // (1024 * 1024)}MB까지 올릴 수 있습니다", 413, "too_large")
        if not _magic_ok(ext, data):
            raise MaterialError("파일 내용이 확장자와 맞지 않는 이미지라 올리지 않았습니다", 422, "bad_image")
        return "image", ext
    raise MaterialError(f"{ext or '확장자 없는'} 형식은 지원하지 않아 올리지 않았습니다. 지원: 텍스트({', '.join(TEXT_EXT)}), 이미지({', '.join(IMAGE_EXT)})", 415, "unsupported_format")


class MaterialStore:
    def __init__(self, root: Path | str | None):
        self.root = Path(root) if root is not None else None

    # --- 읽기 ---
    def _dir(self) -> Path:
        assert self.root is not None
        return self.root / DIR

    def _index(self) -> list[dict[str, Any]]:
        if self.root is None:
            return []
        p = self._dir() / "index.json"
        if not p.is_file() or p.is_symlink():
            return []
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            return [m for m in d.get("materials", []) if isinstance(m, dict) and ID_RE.match(str(m.get("id", "")))]
        except (OSError, ValueError):
            return []

    def list(self) -> list[dict[str, Any]]:
        return [self._public(m) for m in self._index()]

    @staticmethod
    def _public(m: dict[str, Any]) -> dict[str, Any]:
        kind = m.get("kind")
        return {"id": m["id"], "name": m.get("name"), "kind": kind, "ext": m.get("ext"), "size": m.get("size"), "sha256": m.get("sha256"),
                "added_at": m.get("added_at"), "passes_content": kind == "text",
                "state": "내용을 질문에 전달" if kind == "text" else "보관·참조만(내용 미전달)"}

    def _find(self, mid: str) -> dict[str, Any] | None:
        if not isinstance(mid, str) or not ID_RE.match(mid):
            return None
        return next((m for m in self._index() if m["id"] == mid), None)

    def path(self, mid: str) -> Path | None:
        m = self._find(mid)
        if m is None or self.root is None:
            return None
        p = self._dir() / (m["id"] + str(m.get("ext", "")))
        return p if p.is_file() and not p.is_symlink() else None

    def identity(self, mid: str) -> dict[str, Any]:
        """{id, kind:'material', status:ok|missing|changed, digest, title}. 파일 해시를 읽을 때마다 다시 대조한다."""
        out: dict[str, Any] = {"kind": "material", "id": mid, "revision": None, "status": "missing", "digest": None}
        m, p = self._find(mid), self.path(mid)
        if m is None or p is None:
            return out
        try:
            h = hashlib.sha256(p.read_bytes()).hexdigest()
        except OSError:
            return out
        out.update(title=m.get("name"), digest=h, status="ok" if h == m.get("sha256") else "changed", material_kind=m.get("kind"))
        return out

    def content(self, mid: str) -> dict[str, Any]:
        """질문 문맥용 내용. 텍스트만 읽는다. {read, text, total_chars, truncated, reason}."""
        m, p = self._find(mid), self.path(mid)
        if m is None or p is None:
            return {"read": False, "reason": "자료 파일을 찾을 수 없습니다"}
        if m.get("kind") != "text":
            return {"read": False, "reason": "이미지는 보관·참조만 하고 내용을 전달하지 않습니다"}
        raw = p.read_bytes()
        if hashlib.sha256(raw).hexdigest() != m.get("sha256"):
            return {"read": False, "reason": "파일이 저장 때와 달라졌습니다"}
        t = raw.decode("utf-8", "replace")
        return {"read": True, "text": t[:CONTENT_MAX_CHARS], "total_chars": len(t), "truncated": len(t) > CONTENT_MAX_CHARS, "sha256": m["sha256"]}

    # --- 쓰기 ---
    def add(self, name: Any, data: bytes, now: float | None = None) -> tuple[dict[str, Any], bool]:
        """저장하고 (자료, 새로 저장했는가). 같은 내용이 이미 있으면 (기존 자료, False). 실패하면 목록에 올리지 않고 MaterialError."""
        if self.root is None:
            raise MaterialError("저장 폴더가 없는 임시 세션에서는 자료를 올릴 수 없습니다", 409, "no_storage")
        nm = clean_name(name)
        kind, ext = classify(nm, data)
        h = hashlib.sha256(data).hexdigest()
        mid = "mat-" + h[:16]
        cur = self._index()
        hit = next((m for m in cur if m["id"] == mid), None)
        if hit is not None and self.identity(mid)["status"] == "ok":
            return self._public(hit), False
        if len(cur) >= MAX_MATERIALS:
            raise MaterialError(f"자료는 프로젝트마다 {MAX_MATERIALS}개까지 올릴 수 있습니다", 409, "too_many")
        d = self._dir()
        try:
            d.mkdir(parents=True, exist_ok=True)
            self._atomic(d / (mid + ext), data)
            rec = {"id": mid, "name": nm, "kind": kind, "ext": ext, "size": len(data), "sha256": h, "added_at": now if now is not None else time.time()}
            self._atomic(d / "index.json", json.dumps({"schema": "cont.materials/1", "materials": [m for m in cur if m["id"] != mid] + [rec]}, ensure_ascii=False).encode("utf-8"))
        except OSError as e:
            raise MaterialError("서버에 저장하지 못했습니다(" + type(e).__name__ + "). 목록에 올리지 않았습니다. 같은 파일을 다시 올려 주세요", 500, "save_failed") from None
        return self._public(rec), True

    @staticmethod
    def _atomic(dst: Path, data: bytes) -> None:
        fd, tmp = tempfile.mkstemp(prefix=".mat.", suffix=".tmp", dir=str(dst.parent))
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, dst)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

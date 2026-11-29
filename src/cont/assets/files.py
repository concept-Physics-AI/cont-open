"""등록된 이미지 파일 제공: 자산 폴더 안의 실제 경로만, 기록된 해시와 맞을 때만 내준다."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from .importer import inside
from .registry import Asset, AssetError, AssetRegistry

VARIANTS = {"card": ("card_path", "card_sha256"), "thumb": ("thumbnail_path", "thumbnail_sha256"), "original": ("source_path", "sha256"), "raw": ("raw_original_path", "raw_original_sha256")}
TYPES = {".png": "image/png", ".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
_OK: dict[tuple[str, float, int], bool] = {}                     # (경로, 수정시각, 크기) → 해시 일치 여부. 같은 파일을 요청마다 다시 해시하지 않는다


def asset_file(reg: AssetRegistry, asset_id: str, variant: str) -> tuple[Path, str]:
    """(실제 경로, Content-Type). 없는 자산·변형·파일 없음·경로 이탈·해시 불일치는 AssetError(파일 상태: missing/changed)."""
    a: Asset | None = reg.assets.get(asset_id)
    if a is None:
        raise AssetError("등록되지 않은 자산입니다")
    if variant not in VARIANTS or reg.root is None:
        raise AssetError("알 수 없는 변형입니다")
    pk, hk = VARIANTS[variant]
    rel, want = getattr(a, pk), getattr(a, hk)
    if not rel:
        raise AssetError("이 자산에는 그 파일이 없습니다")
    p = inside(reg.root, rel, "파일")
    if not p.is_file():
        raise AssetError("missing: 파일이 없습니다")
    st = p.stat()
    key = (str(p), st.st_mtime, st.st_size)
    if key not in _OK:
        _OK[key] = hashlib.sha256(p.read_bytes()).hexdigest() == want
    if want and not _OK[key]:
        raise AssetError("changed: 파일이 등록 때와 다릅니다(다른 이미지로 대체하지 않았습니다)")
    return p, TYPES.get(p.suffix.lower(), "application/octet-stream")


def asset_card(a: Asset, connected: "set[str]") -> dict[str, Any]:
    """화면에 내려 줄 항목(경로 대신 요청 주소만)."""
    d = a.to_dict()
    for k in ("source_path", "thumbnail_path", "card_path", "raw_original_path", "sha256", "card_sha256", "thumbnail_sha256", "raw_original_sha256"):
        d.pop(k, None)
    d["urls"] = {"thumb": f"/api/asset/{a.asset_id}/thumb", "card": f"/api/asset/{a.asset_id}/card", "original": f"/api/asset/{a.asset_id}/original"}
    d["has_raw"] = bool(a.raw_original_path)
    d["actions"] = a.available_actions(connected)
    return d

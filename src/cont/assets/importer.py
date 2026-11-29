"""이미지 패키지(manifest.json) 가져오기: 42종을 손으로 다시 적지 않고 manifest에서 읽어 등록부에 넣는다.

- 원래 ID(A01 등)는 그대로 보존하고 등록 ID는 `ast-cont-a01-v02`로 따로 둔다.
- 원본·카드·썸네일 경로와 해시를 따로 기록한다. 같은 패키지를 다시 가져와도 중복 등록하지 않는다(같으면 '변화 없음').
- 파일은 임시 파일에 쓴 뒤 바꿔 넣는다. 없는 파일·해시가 다른 파일·잘못된 경로는 숨기지 않고 문제 목록에 적는다. 문제가 있는 항목은 등록하지 않는다.
- 패키지 버전(v02)은 이미지 묶음의 버전이다. 스타일 버전(cont-vivid@1 등)과 같은 것으로 적지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .registry import Asset, AssetError, AssetRegistry, safe_relative

CONFIG = Path(os.environ.get("CONT_CONFIG_DIR", Path(__file__).resolve().parents[3] / "config")) / "assets" / "ui42_v02.yaml"
ORIG_ID = re.compile(r"^[A-D]\d{2}$")


@dataclass
class ImportReport:
    added: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    problems: list[dict[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def to_dict(self) -> dict[str, Any]:
        return {"added": len(self.added), "unchanged": len(self.unchanged), "problems": self.problems, "ok": self.ok}


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def inside(base: Path, rel: str, what: str) -> Path:
    """base 안의 실제 경로. 링크·'..'로 base 밖을 가리키면 거부한다."""
    safe_relative(rel, what)
    p = (base / rel).resolve()
    try:
        p.relative_to(base.resolve())
    except ValueError:
        raise AssetError(f"{what} 경로가 폴더 밖을 가리킵니다") from None
    return p


def _copy_atomic(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".tmp")
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)


def load_config(path: Path | None = None) -> dict[str, Any]:
    return yaml.safe_load((path or CONFIG).read_text(encoding="utf-8"))


def import_package(package_dir: Path, registry: AssetRegistry, cfg: dict[str, Any] | None = None) -> ImportReport:
    cfg = cfg or load_config()
    rep = ImportReport()
    if registry.root is None:
        raise AssetError("자산 폴더(CONT_ASSETS_DIR)가 지정되지 않았습니다")
    try:
        man = json.loads((package_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise AssetError(f"manifest.json을 읽지 못했습니다: {type(e).__name__}") from None
    items = man.get("assets")
    if not isinstance(items, list) or man.get("asset_count") != len(items):
        raise AssetError("manifest의 asset_count와 항목 수가 맞지 않습니다")
    field_of = {i: f for f, ids in cfg["fields"].items() for i in ids}
    dest_root = cfg["dest"]
    todo: list[tuple[Asset, list[tuple[Path, Path]]]] = []
    seen: set[str] = set()
    for it in items:
        oid = str(it.get("id", ""))
        bad = lambda msg: rep.problems.append({"id": oid, "problem": msg})
        if not ORIG_ID.match(oid) or oid in seen:
            bad("ID가 형식에 맞지 않거나 중복입니다")
            continue
        seen.add(oid)
        try:
            paths = {k: it.get(k) for k in ("png", "card", "thumbnail", "raw_original")}
            srcs = {k: inside(package_dir, v, k) for k, v in paths.items() if v}
            missing = [k for k, p in srcs.items() if not p.is_file()]
            if missing:
                bad(f"파일 없음: {', '.join(missing)}")
                continue
            sha = _sha(srcs["png"])
            if sha != it.get("sha256"):
                bad("원본 PNG의 해시가 manifest와 다릅니다")
                continue
            rel = {k: f"{dest_root}/{v}" for k, v in paths.items() if v}
            a = Asset(
                asset_id=f"ast-cont-{oid.lower()}-{cfg['package_version']}", field=field_of.get(oid, "일반"), target=str(it.get("title_ko") or oid), title=str(it.get("title_ko") or oid),
                source_path=rel["png"], thumbnail_path=rel["thumbnail"], origin=cfg["origin"], features=("view", "compare_by_hand", "link_to_target"),
                sha256=sha, note=cfg["note"], original_id=oid, package=cfg["package"], package_version=cfg["package_version"], kind=cfg["kinds"][oid[0]],
                description=str(it.get("description_ko", "")), usage=str(it.get("usage_ko", "")), card_path=rel["card"], card_sha256=_sha(srcs["card"]),
                thumbnail_sha256=_sha(srcs["thumbnail"]), raw_original_path=rel.get("raw_original", ""), raw_original_sha256=_sha(srcs["raw_original"]) if "raw_original" in srcs else "",
                width=int(it.get("width") or 0), height=int(it.get("height") or 0), transparent=bool(it.get("transparent")), tool_links=tuple(cfg.get("tool_links", {}).get(oid, ())))
        except (AssetError, OSError, ValueError, KeyError) as e:
            bad(str(e)[:160])
            continue
        todo.append((a, [(srcs[k], registry.root / rel[k]) for k in srcs]))
    for a, files in todo:
        cur = registry.assets.get(a.asset_id)
        if cur is not None and cur.to_dict() == a.to_dict() and all(d.is_file() and _sha(d) == _sha(s) for s, d in files):
            rep.unchanged.append(a.asset_id)
            continue
        if cur is not None and cur.sha256 != a.sha256:
            rep.problems.append({"id": a.original_id, "problem": "이미 등록된 같은 ID의 원본 해시가 다릅니다. 덮어쓰지 않았습니다"})
            continue
        for s, d in files:
            if not d.is_file() or _sha(d) != _sha(s):
                _copy_atomic(s, d)
        registry.assets[a.asset_id] = a
        rep.added.append(a.asset_id)
    if rep.added:
        registry.save()
    return rep


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="이미지 패키지(manifest.json)를 자산 폴더에 가져온다")
    ap.add_argument("package", type=Path, help="압축을 푼 패키지 폴더")
    ap.add_argument("--assets", type=Path, default=Path(os.environ.get("CONT_ASSETS_DIR", "")) if os.environ.get("CONT_ASSETS_DIR") else None, help="자산 폴더(기본: CONT_ASSETS_DIR)")
    a = ap.parse_args(argv)
    if a.assets is None:
        ap.error("자산 폴더를 --assets 또는 CONT_ASSETS_DIR로 지정하세요")
    reg = AssetRegistry(a.assets / "registry.json", a.assets).load()
    r = import_package(a.package, reg)
    print(json.dumps(r.to_dict(), ensure_ascii=False))
    return 0 if r.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

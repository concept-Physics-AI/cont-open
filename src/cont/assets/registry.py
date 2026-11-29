"""이미지 자산 등록부: 사람이 만들었거나 다른 AI(GPT 등)가 만든 이미지를 ConT 화면에 걸어 둘 때의 기록 형식.

이 등록부는 이미지가 어디서 왔고 무엇에 연결해도 되는지만 적는다. 규칙:
- 경로는 저장소 밖 자산 폴더(환경 변수 CONT_ASSETS_DIR) 기준 상대 경로만 받는다. 절대 경로·드라이브 문자·'..'은 거부한다(공개 저장소에 PC 경로를 남기지 않는다).
- origin이 gpt_made·human_made·external이면 3D·계산·구조 명세 연결을 켤 수 없다. 이미지일 뿐 구조 명세나 계산 결과가 아니기 때문이다.
- ConT가 생성한 결과의 증거로 세는 것은 origin이 cont_generated이고 생성 기록(result_id)이 있는 것뿐이다(counts_as_cont_generation).
- 파일이 있으면 sha256을 기록하고, 열 때 다시 대조한다. 다르면 다른 이미지로 대체하지 않고 '파일이 바뀜'으로 돌려준다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

SCHEMA = "asset@2"
SCHEMAS_READ = ("asset@1", "asset@2")
ORIGINS = ("gpt_made", "human_made", "external", "cont_generated")
FEATURES = ("view", "compare_by_hand", "link_to_target", "structure_spec", "calc", "scene3d")        # 이 이미지로 할 수 있다고 주장하는 기능
IMAGE_ONLY = ("view", "compare_by_hand", "link_to_target")                                         # 이미지 출신이 어디든 허용되는 기능
# 이미지와 따로 있는 도구와의 연결. 이미지가 스스로 회전·계산하는 것이 아니라, 연결된 도구가 실제로 있을 때만 그 도구로 보낸다(available_actions).
TOOL_LINKS = ("structure.pipe", "structure.cup", "structure.beam", "calc.beam_deflection")
KINDS = ("explore_field", "phenomenon", "project", "guide")
ID_RE = re.compile(r"^ast-[a-z0-9][a-z0-9-]{1,40}$")
STYLE_RE = re.compile(r"^[a-z][a-z0-9-]*@\d+$")
SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


class AssetError(ValueError):
    pass


def safe_relative(p: str, what: str) -> str:
    """저장소 밖 자산 폴더 기준 상대 경로만 허용한다."""
    if not isinstance(p, str) or not p.strip():
        raise AssetError(f"{what} 경로가 비어 있습니다")
    s = p.strip().replace("\\", "/")
    if s.startswith("/") or re.match(r"^[A-Za-z]:", s) or s.startswith("~"):
        raise AssetError(f"{what} 경로는 자산 폴더 기준 상대 경로여야 합니다(절대 경로·드라이브 문자·홈 경로 불가)")
    parts = s.split("/")
    if any(x in ("", ".", "..") for x in parts):
        raise AssetError(f"{what} 경로에 빈 구간·'.'·'..'을 쓸 수 없습니다")
    if not s.lower().endswith(SUFFIXES):
        raise AssetError(f"{what} 파일은 {', '.join(SUFFIXES)} 중 하나여야 합니다")
    return s


@dataclass(frozen=True)
class Asset:
    asset_id: str
    field: str                       # 분야(예: 체결·본딩·관절·일반). 자유 문자열이지만 비어 있으면 안 된다
    target: str                      # 연결 대상 이름(예: 관, 컵, 보, 볼트 체결부). 구조 대상 ID가 아니다
    title: str
    source_path: str                 # 자산 폴더 기준 상대 경로
    thumbnail_path: str
    origin: str
    style_version: str = ""          # 'cont-clean@2' 같은 형식. 모르면 빈 문자열
    features: tuple[str, ...] = ("view",)
    result_id: str = ""              # origin이 cont_generated일 때 ConT 생성 기록의 결과 ID
    sha256: str = ""
    note: str = ""
    # --- 패키지 이미지(v02 등)용 선택 항목. 없으면 예전 모양 그대로다 ---
    original_id: str = ""            # 패키지 안의 원래 ID(A01 등). 등록 ID(ast-cont-a01-v02)와 따로 보존한다
    package: str = ""                # 'ConT_UI_42'
    package_version: str = ""        # 'v02'. 스타일 버전(cont-vivid@1 등)과 다른 것이다
    kind: str = ""                   # explore_field·phenomenon·project·guide
    description: str = ""
    usage: str = ""
    card_path: str = ""
    card_sha256: str = ""
    thumbnail_sha256: str = ""
    raw_original_path: str = ""
    raw_original_sha256: str = ""
    width: int = 0
    height: int = 0
    transparent: bool = False
    tool_links: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not ID_RE.match(self.asset_id):
            raise AssetError("asset_id는 'ast-'로 시작하는 소문자·숫자·하이픈이어야 합니다")
        for k in ("field", "target", "title"):
            if not str(getattr(self, k)).strip():
                raise AssetError(f"{k}가 비어 있습니다")
        object.__setattr__(self, "source_path", safe_relative(self.source_path, "원본"))
        object.__setattr__(self, "thumbnail_path", safe_relative(self.thumbnail_path, "썸네일"))
        if self.origin not in ORIGINS:
            raise AssetError(f"origin은 {', '.join(ORIGINS)} 중 하나여야 합니다")
        if self.style_version and not STYLE_RE.match(self.style_version):
            raise AssetError("style_version은 'cont-clean@2' 같은 형식이어야 합니다")
        bad = [f for f in self.features if f not in FEATURES]
        if bad:
            raise AssetError(f"알 수 없는 기능 {bad}")
        if self.origin != "cont_generated":
            over = [f for f in self.features if f not in IMAGE_ONLY]
            if over:
                raise AssetError(f"{self.origin} 이미지는 {over} 기능을 켤 수 없습니다. 이미지일 뿐 구조 명세·계산 결과·3D 장면이 아닙니다")
            if self.result_id:
                raise AssetError(f"{self.origin} 이미지에는 ConT 결과 ID를 붙일 수 없습니다")
        elif not self.result_id:
            raise AssetError("cont_generated 이미지에는 생성 기록의 result_id가 필요합니다")
        object.__setattr__(self, "features", tuple(dict.fromkeys(self.features)))
        if self.kind and self.kind not in KINDS:
            raise AssetError(f"kind는 {', '.join(KINDS)} 중 하나여야 합니다")
        for k, what in (("card_path", "카드"), ("raw_original_path", "투명 원본")):
            if getattr(self, k):
                object.__setattr__(self, k, safe_relative(getattr(self, k), what))
        badt = [t for t in self.tool_links if t not in TOOL_LINKS]
        if badt:
            raise AssetError(f"알 수 없는 도구 연결 {badt}(있는 것: {', '.join(TOOL_LINKS)})")
        object.__setattr__(self, "tool_links", tuple(dict.fromkeys(self.tool_links)))

    def available_actions(self, connected: "set[str] | frozenset[str]") -> dict[str, Any]:
        """지금 실제로 할 수 있는 것. 이미지 보기·확대·내 작업에 담기는 늘 가능하고, 도구 연결은 그 도구가 연결되어 있을 때만 켠다.
        이미지가 스스로 회전·계산하지는 않는다(3D·계산은 연결된 도구가 만든 별도 결과)."""
        live = [t for t in self.tool_links if t in connected]
        return {"view": True, "zoom": True, "add_to_my_work": True, "tools": live, "tools_not_connected": [t for t in self.tool_links if t not in connected]}

    @property
    def counts_as_cont_generation(self) -> bool:
        """ConT가 직접 생성했다는 증거로 세어도 되는가. GPT·사람·외부 이미지는 항상 False."""
        return self.origin == "cont_generated" and bool(self.result_id)

    def to_dict(self) -> dict[str, Any]:
        return {"schema": SCHEMA, "asset_id": self.asset_id, "field": self.field, "target": self.target, "title": self.title,
                "source_path": self.source_path, "thumbnail_path": self.thumbnail_path, "origin": self.origin,
                "style_version": self.style_version, "features": list(self.features), "result_id": self.result_id,
                "sha256": self.sha256, "note": self.note, "counts_as_cont_generation": self.counts_as_cont_generation,
                "is_3d_or_calc": False if self.origin != "cont_generated" else ("scene3d" in self.features or "calc" in self.features),
                "original_id": self.original_id, "package": self.package, "package_version": self.package_version, "kind": self.kind,
                "description": self.description, "usage": self.usage, "card_path": self.card_path, "card_sha256": self.card_sha256,
                "thumbnail_sha256": self.thumbnail_sha256, "raw_original_path": self.raw_original_path, "raw_original_sha256": self.raw_original_sha256,
                "width": self.width, "height": self.height, "transparent": self.transparent, "tool_links": list(self.tool_links)}


def from_dict(d: Mapping[str, Any]) -> Asset:
    if d.get("schema", SCHEMA) not in SCHEMAS_READ:
        raise AssetError("지원하지 않는 자산 형식입니다")
    try:
        return Asset(asset_id=d["asset_id"], field=d["field"], target=d["target"], title=d["title"], source_path=d["source_path"],
                     thumbnail_path=d["thumbnail_path"], origin=d["origin"], style_version=d.get("style_version", ""),
                     features=tuple(d.get("features", ("view",))), result_id=d.get("result_id", ""), sha256=d.get("sha256", ""), note=d.get("note", ""),
                     original_id=d.get("original_id", ""), package=d.get("package", ""), package_version=d.get("package_version", ""), kind=d.get("kind", ""),
                     description=d.get("description", ""), usage=d.get("usage", ""), card_path=d.get("card_path", ""), card_sha256=d.get("card_sha256", ""),
                     thumbnail_sha256=d.get("thumbnail_sha256", ""), raw_original_path=d.get("raw_original_path", ""), raw_original_sha256=d.get("raw_original_sha256", ""),
                     width=int(d.get("width") or 0), height=int(d.get("height") or 0), transparent=bool(d.get("transparent", False)), tool_links=tuple(d.get("tool_links", ())))
    except KeyError as e:
        raise AssetError(f"필수 항목 {e.args[0]}이(가) 없습니다") from None


@dataclass
class AssetRegistry:
    """등록부 파일(JSON) 하나와 자산 폴더 하나. 같은 asset_id를 두 번 등록할 수 없다."""
    manifest: Path
    root: Path | None = None
    assets: dict[str, Asset] = field(default_factory=dict)

    def load(self) -> "AssetRegistry":
        self.assets = {}
        if self.manifest.is_file():
            data = json.loads(self.manifest.read_text(encoding="utf-8"))
            for d in data.get("assets", []):
                a = from_dict(d)
                if a.asset_id in self.assets:
                    raise AssetError(f"asset_id {a.asset_id}가 두 번 있습니다")
                self.assets[a.asset_id] = a
        return self

    def register(self, a: Asset, *, hash_file: bool = True) -> Asset:
        if a.asset_id in self.assets:
            raise AssetError(f"asset_id {a.asset_id}는 이미 등록되어 있습니다")
        if hash_file and self.root is not None and (self.root / a.source_path).is_file():
            a = Asset(**{**a.__dict__, "sha256": hashlib.sha256((self.root / a.source_path).read_bytes()).hexdigest()})
        self.assets[a.asset_id] = a
        self._save()
        return a

    def save(self) -> None:
        self._save()

    def _save(self) -> None:
        self.manifest.parent.mkdir(parents=True, exist_ok=True)
        body = {"schema": "asset_registry@2", "assets": [x.to_dict() for x in sorted(self.assets.values(), key=lambda x: x.asset_id)]}
        tmp = self.manifest.with_name(self.manifest.name + ".tmp")
        tmp.write_text(json.dumps(body, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, self.manifest)                                  # 쓰다가 끊겨도 기존 등록부가 깨지지 않는다

    def status(self, asset_id: str) -> dict[str, Any]:
        """파일 상태: ok, missing(파일 없음), changed(해시 다름), unchecked(자산 폴더 미지정 또는 해시 미기록)."""
        a = self.assets.get(asset_id)
        if a is None:
            raise AssetError("등록되지 않은 자산입니다")
        if self.root is None:
            return {"asset_id": asset_id, "file": "unchecked", "reason": "자산 폴더가 지정되지 않았습니다"}
        p = self.root / a.source_path
        if not p.is_file():
            return {"asset_id": asset_id, "file": "missing"}
        if not a.sha256:
            return {"asset_id": asset_id, "file": "unchecked", "reason": "등록 때 해시를 기록하지 않았습니다"}
        same = hashlib.sha256(p.read_bytes()).hexdigest() == a.sha256
        return {"asset_id": asset_id, "file": "ok" if same else "changed"}

    def summary(self) -> dict[str, Any]:
        by: dict[str, int] = {}
        for a in self.assets.values():
            by[a.origin] = by.get(a.origin, 0) + 1
        return {"total": len(self.assets), "by_origin": by, "cont_generation_evidence": sum(1 for a in self.assets.values() if a.counts_as_cont_generation)}

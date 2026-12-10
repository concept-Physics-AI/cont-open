from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

import yaml

from .providers import BUILTIN_TYPES

_TYPES: dict[str, Callable[..., Any]] = dict(BUILTIN_TYPES)
CONFIG_DIR = Path(os.environ.get("CONT_CONFIG_DIR", Path(__file__).resolve().parents[3] / "config"))


def register_type(type_name: str, factory: Callable[..., Any]) -> None:
    """Add a generator type (e.g. a diffusers model) without touching callers."""
    _TYPES[type_name] = factory


def _check_legacy_local(base: Path) -> None:
    """옮기기 전 위치(config/generation/models.local.yaml)에 개인 설정이 남아 있고 새 위치에 없으면, 조용히 무시하지 않고 멈춘다.
    무시하면 기본 공급자·모델로 바뀐 채 실행되기 때문이다. 파일은 읽거나 옮기지 않는다(내용에 비밀값 이름이 있을 수 있다)."""
    old = base / "generation" / "models.local.yaml"
    new = base / "models" / "generation" / "models.local.yaml"
    if old.exists() and not new.exists():
        raise RuntimeError(
            f"옛 위치의 개인 설정 파일이 있습니다: {old}. config/models/generation/models.local.yaml(새 위치)로 옮긴 뒤 다시 실행하세요. "
            "옮기기 전에는 기본 설정으로 바뀌어 다른 모형이 선택될 수 있어 실행하지 않습니다.")


def _load(config_dir: Path | None = None) -> dict[str, Any]:
    _check_legacy_local(config_dir or CONFIG_DIR)
    d = (config_dir or CONFIG_DIR) / "models" / "generation"
    merged: dict[str, Any] = {"default": None, "purposes": {}, "models": {}}
    for f in (d / "models.yaml", d / "models.local.yaml"):
        if f.exists():
            with open(f, encoding="utf-8") as fh:
                data = yaml.safe_load(fh) or {}
            merged["default"] = data.get("default", merged["default"])
            merged["purposes"].update(data.get("purposes") or {})
            merged["models"].update(data.get("models") or {})
    return merged


def list_models(config_dir: Path | None = None) -> dict[str, Any]:
    return _load(config_dir)["models"]


def list_purposes(config_dir: Path | None = None) -> dict[str, str]:
    return _load(config_dir)["purposes"]


def get_generator(name: str | None = None, purpose: str | None = None, config_dir: Path | None = None):
    """Pick by name, else CONT_GEN_MODEL, else the model mapped to `purpose`, else the default."""
    cfg = _load(config_dir)
    if purpose is not None and purpose not in cfg["purposes"]:
        raise KeyError(f"purpose '{purpose}' not in config/models/generation/models*.yaml (known: {sorted(cfg['purposes'])})")
    name = name or os.environ.get("CONT_GEN_MODEL") or (cfg["purposes"][purpose] if purpose else None) or cfg["default"]
    if not name or name not in cfg["models"]:
        raise KeyError(f"generation model '{name}' not in config/models/generation/models*.yaml")
    spec = dict(cfg["models"][name])
    t = spec.pop("type")
    if t not in _TYPES:
        raise KeyError(f"generator type '{t}' not registered")
    return _TYPES[t](name=name, **spec)

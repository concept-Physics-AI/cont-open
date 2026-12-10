"""설정 폴더를 config/models/로 옮긴 뒤에도 개인 설정이 조용히 무시되거나 테스트 모드로 바뀌지 않는다.

- 옛 위치(config/llm, config/generation)에 *.local.yaml이 남아 있고 새 위치에 없으면 멈춘다(내용은 읽지 않는다).
- 공급자·모델 이름을 찾지 못하면 KeyError로 알린다(테스트 모드 echo로 대체하지 않는다).
"""
from __future__ import annotations

import pytest
import yaml

from cont_models.generation import registry as gen_registry
from cont_models.llm import registry as llm_registry

LLM = {"default": "mine", "providers": {"mine": {"type": "echo"}}}
GEN = {"default": "mine", "purposes": {"general": "mine"}, "models": {"mine": {"type": "fake"}}}


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data), encoding="utf-8")


def _base(tmp_path):
    cfg = tmp_path / "config"
    _write(cfg / "models" / "llm" / "providers.yaml", {"default": "tracked", "providers": {"tracked": {"type": "echo"}}})
    _write(cfg / "models" / "generation" / "models.yaml", {"default": "tracked", "purposes": {"general": "tracked"}, "models": {"tracked": {"type": "fake"}}})
    return cfg


@pytest.mark.parametrize("registry,lister,rel", [
    (llm_registry, "list_providers", "llm/providers.local.yaml"),
    (gen_registry, "list_models", "generation/models.local.yaml"),
])
def test_legacy_local_file_stops_instead_of_being_ignored(tmp_path, registry, lister, rel):
    cfg = _base(tmp_path)
    _write(cfg / rel, {"default": "mine"})                       # 옛 위치의 개인 설정
    with pytest.raises(RuntimeError, match="옛 위치"):
        getattr(registry, lister)(cfg)


@pytest.mark.parametrize("registry,lister,old,new", [
    (llm_registry, "list_providers", "llm/providers.local.yaml", "models/llm/providers.local.yaml"),
    (gen_registry, "list_models", "generation/models.local.yaml", "models/generation/models.local.yaml"),
])
def test_moved_local_file_is_used(tmp_path, registry, lister, old, new):
    cfg = _base(tmp_path)
    _write(cfg / new, LLM if "llm" in new else GEN)
    assert "mine" in getattr(registry, lister)(cfg)               # 새 위치의 개인 설정이 합쳐진다
    _write(cfg / old, {"default": "stale"})                       # 새 위치가 있으면 옛 파일이 남아 있어도 새 위치를 쓴다
    assert "mine" in getattr(registry, lister)(cfg)


def test_no_local_file_is_fine(tmp_path):
    cfg = _base(tmp_path)
    assert "tracked" in llm_registry.list_providers(cfg)
    assert "tracked" in gen_registry.list_models(cfg)


def test_unknown_provider_is_an_error_not_a_silent_test_mode(tmp_path):
    cfg = _base(tmp_path)
    with pytest.raises(KeyError):
        llm_registry.get_provider("not-configured", cfg)
    with pytest.raises(KeyError):
        gen_registry.get_generator("not-configured", config_dir=cfg)

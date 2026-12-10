"""모형 연결 층(src/cont_models, ARCHITECTURE.md 1층)의 경계 점검.

- cont_models는 cont(엔진·작업 조율·화면)를 가져오지 않는다.
- torch·diffusers·transformers와 공급자 SDK는 cont_models(torch는 기존 규칙대로 cont.learn도) 안에서만 가져온다.
위반하면 파일과 줄 번호의 목록을 보여 주며 실패한다. 점검기 자체도 위반 사례로 시험한다.
"""
import ast
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
AUTH = yaml.safe_load((ROOT / "config" / "authority.yaml").read_text(encoding="utf-8"))

# 모형 연결 층 밖에서 가져오면 안 되는 것. 값은 허용되는 폴더(src 기준).
LIBS = {
    "torch": ("cont_models", "cont/learn"),
    "diffusers": ("cont_models",),
    "transformers": ("cont_models",),
    "anthropic": ("cont_models",),
    "openai": ("cont_models",),
    "ollama": ("cont_models",),
    "google": ("cont_models",),     # google-genai (gemini)
}


def _imports(tree):
    """(줄, 모듈) 목록. 함수 안의 늦은 가져오기도 포함한다. 점 하나 이상의 상대 가져오기는 패키지 안 이동이라 제외한다."""
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out += [(n.lineno, a.name) for a in n.names]
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            out.append((n.lineno, n.module))
            if n.module == "cont":                       # from cont import view  → cont.view
                out += [(n.lineno, "cont." + a.name) for a in n.names]
    return out


def _py(base: Path):
    return [p for p in sorted(base.rglob("*.py")) if "__pycache__" not in p.parts]


def _is(mod, root):
    return mod == root or mod.startswith(root + ".")


def cont_models_importing_cont(src: Path):
    bad = []
    d = src / "cont_models"
    for p in _py(d) if d.is_dir() else []:
        for line, mod in _imports(ast.parse(p.read_text(encoding="utf-8"))):
            if _is(mod, "cont"):
                bad.append(f"{p.relative_to(src).as_posix()}:{line} → {mod}")
    return bad


def libs_outside_model_layer(src: Path, libs=LIBS):
    bad = []
    for p in _py(src):
        rel = p.relative_to(src).as_posix()
        for line, mod in _imports(ast.parse(p.read_text(encoding="utf-8"))):
            for lib, allowed in libs.items():
                if _is(mod, lib) and not any(rel.startswith(a + "/") for a in allowed):
                    bad.append(f"{rel}:{line} → {mod} (허용: {', '.join('src/' + a for a in allowed)})")
    return bad


def test_cont_models_does_not_import_cont():
    bad = cont_models_importing_cont(SRC)
    assert not bad, "cont_models가 cont를 가져옵니다(의존은 위에서 아래로만):\n" + "\n".join(bad)


def test_ml_and_provider_sdks_only_inside_model_layer():
    bad = libs_outside_model_layer(SRC)
    assert not bad, "모형 연결 층 밖에서 SDK·학습 도구를 가져옵니다:\n" + "\n".join(bad)


def test_authority_table_points_at_the_model_layer():
    by = {b["key"]: b for b in AUTH["sdk_boundaries"]}
    allowed = lambda k: [by[k]["allowed_in"]] if isinstance(by[k]["allowed_in"], str) else list(by[k]["allowed_in"])
    assert "src/cont_models" in allowed("llm_provider")
    assert sorted(allowed("learning_framework")) == ["src/cont/learn", "src/cont_models"]
    assert allowed("image_generation") == ["src/cont_models"]
    assert "google" in by["llm_provider"]["modules"]


def test_old_locations_are_gone_and_new_ones_exist():
    for old in ("src/cont/llm", "src/cont/generation", "config/llm", "config/generation"):
        assert not (ROOT / old).exists(), f"{old}가 남아 있습니다(호환용으로 남기지 않는다)"
    for new in ("src/cont_models/llm/registry.py", "src/cont_models/generation/registry.py", "src/cont_models/vlm/base.py",
                "config/models/llm/providers.yaml", "config/models/generation/models.yaml", "config/models/generation/styles.yaml"):
        assert (ROOT / new).is_file(), f"{new}가 없습니다"


def test_vlm_is_an_interface_only():
    from cont_models.vlm import ImageInput, VisionProvider, VisionResponse
    assert callable(getattr(VisionProvider, "describe", None))
    assert ImageInput(b"x").mime == "image/png" and VisionResponse("t", "p", "m").text == "t"
    assert not [p for p in _py(SRC / "cont_models" / "vlm") if "get_provider" in p.read_text(encoding="utf-8")]


# ---- 점검기 자체 시험: 위반 사례를 실제로 잡는다 ----
def _write(root: Path, rel: str, text: str):
    f = root / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")


def test_checker_catches_cont_import_in_model_layer(tmp_path):
    _write(tmp_path, "cont_models/llm/a.py", "from cont.tolerance import CONFIG_DIR\n")
    _write(tmp_path, "cont_models/llm/b.py", "def f():\n    import cont.dialogue.serve\n")
    _write(tmp_path, "cont_models/llm/c.py", "from cont import view\n")
    _write(tmp_path, "cont_models/llm/ok.py", "from .base import Message\nimport yaml\nimport cont_models.llm\n")
    bad = cont_models_importing_cont(tmp_path)
    joined = "\n".join(bad)
    assert len(bad) == 4 and "a.py:1" in joined and "b.py:2" in joined and "c.py:1 → cont" in joined and "ok.py" not in joined


def test_checker_catches_sdk_outside_model_layer(tmp_path):
    _write(tmp_path, "cont/dialogue/x.py", "import torch\n")
    _write(tmp_path, "cont/view/y.py", "def g():\n    from diffusers import StableDiffusionPipeline\n")
    _write(tmp_path, "cont/service/z.py", "from google import genai\nimport anthropic\n")
    _write(tmp_path, "cont/learn/ok.py", "import torch\n")
    _write(tmp_path, "cont_models/generation/ok.py", "import torch\nimport diffusers\nfrom transformers import AutoModel\nimport openai\n")
    bad = libs_outside_model_layer(tmp_path)
    joined = "\n".join(bad)
    assert len(bad) == 4
    for needle in ("cont/dialogue/x.py:1", "cont/view/y.py:2", "cont/service/z.py:1", "cont/service/z.py:2"):
        assert needle in joined
    assert "ok.py" not in joined
    _write(tmp_path, "cont/learn/bad.py", "import diffusers\n")      # learn은 torch만 허용된다
    assert any("cont/learn/bad.py:1" in b for b in libs_outside_model_layer(tmp_path))

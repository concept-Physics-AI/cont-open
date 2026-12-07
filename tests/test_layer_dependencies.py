"""층 사이 의존 방향 점검 (ARCHITECTURE.md '층 구조와 의존 방향').

- 2층(물리 엔진)은 3층(작업 조율)·4층(제품 화면)을 가져오지 않는다.
- 3층(작업 조율)은 4층(제품 화면)을 가져오지 않는다.
4층은 view, fab 화면, serve*.py 진입점(dialogue/serve*.py, service/serve.py)이다. 예외 목록은 두지 않는다.
위반하면 파일·줄·가져온 모듈의 목록을 보여 주며 실패한다.
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

ENGINE_PACKAGES = {"packs", "fem", "shape", "objspec", "world", "learn", "signal", "structure"}
ENGINE_MODULES = {"answer", "tolerance"}


def layer_of(mod: str):
    """cont.* 모듈 이름의 층(2·3·4). 층 구조에 속하지 않는 공통 모듈(buildinfo 등)은 None."""
    p = mod.split(".")
    if p[0] != "cont" or len(p) < 2:
        return None
    top = p[1]
    if top in ENGINE_PACKAGES or top in ENGINE_MODULES:
        return 2
    if top in ("view", "fab"):
        return 4
    if top in ("dialogue", "service"):
        return 4 if len(p) > 2 and p[2].startswith("serve") else 3
    return None


def _module_name(src: Path, f: Path) -> tuple[str, bool]:
    parts = list(f.relative_to(src).with_suffix("").parts)
    is_pkg = parts[-1] == "__init__"
    return ".".join(parts[:-1] if is_pkg else parts), is_pkg


def _absolute_imports(tree, me: str, is_pkg: bool):
    pkg = me if is_pkg else me.rpartition(".")[0]
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                yield n.lineno, a.name
        elif isinstance(n, ast.ImportFrom):
            if n.level:
                base = pkg.split(".")
                base = base[: len(base) - (n.level - 1)]
                mod = ".".join(base + ([n.module] if n.module else []))
            else:
                mod = n.module or ""
            if not mod:
                continue
            yield n.lineno, mod
            if mod == "cont" or n.level:                  # from cont import view → cont.view
                for a in n.names:
                    yield n.lineno, mod + "." + a.name


def layer_violations(src: Path):
    bad = []
    for f in sorted(src.joinpath("cont").rglob("*.py")):
        if "__pycache__" in f.parts:
            continue
        me, is_pkg = _module_name(src, f)
        mine = layer_of(me)
        if mine not in (2, 3):
            continue
        for line, mod in _absolute_imports(ast.parse(f.read_text(encoding="utf-8")), me, is_pkg):
            theirs = layer_of(mod)
            if theirs and ((mine == 2 and theirs in (3, 4)) or (mine == 3 and theirs == 4)):
                bad.append(f"{f.relative_to(src).as_posix()}:{line}  {mine}층 → {theirs}층  ({mod})")
    return sorted(set(bad))


def test_engine_and_orchestration_layers_do_not_import_upward():
    bad = layer_violations(SRC)
    assert not bad, "아래 층이 위 층을 가져옵니다(의존은 위에서 아래로만):\n" + "\n".join(bad)


def test_layer_assignment_matches_the_architecture_table():
    assert layer_of("cont.packs.heat.pack") == 2 and layer_of("cont.answer") == 2 and layer_of("cont.structure.calc") == 2
    assert layer_of("cont.dialogue.studio_chat") == 3 and layer_of("cont.service.project") == 3
    assert layer_of("cont.dialogue.serve_studio") == 4 and layer_of("cont.dialogue.serve") == 4 and layer_of("cont.service.serve") == 4
    assert layer_of("cont.view.phys3d.chat") == 4 and layer_of("cont.fab.board_view") == 4
    assert layer_of("cont.buildinfo") is None and layer_of("cont_models.llm") is None


def _w(root: Path, rel: str, text: str):
    f = root / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")


def test_checker_catches_upward_imports(tmp_path):
    _w(tmp_path, "cont/packs/x/demo.py", "from cont.view import Section\ndef f():\n    from cont.dialogue.serve import example_answers\n")
    _w(tmp_path, "cont/packs/x/export.py", "def g():\n    from cont.dialogue.serve_fastening import example\n")
    _w(tmp_path, "cont/structure/v.py", "def h():\n    from cont.fab.board_view import add_script\n")
    _w(tmp_path, "cont/dialogue/plan.py", "from cont.view.physics_page import render_physics\nfrom cont import fab\n")
    _w(tmp_path, "cont/service/api.py", "from ..view import switcher\nfrom ..dialogue import serve\n")
    _w(tmp_path, "cont/packs/x/ok.py", "from cont.answer import PhysicsAnswer\nfrom cont.tolerance import CONFIG_DIR\nfrom .pack import p\n")
    _w(tmp_path, "cont/dialogue/ok.py", "from cont.packs.x.ok import f\nfrom cont.service.project import ProjectState\nfrom cont_models.llm import get_provider\n")
    _w(tmp_path, "cont/view/ok.py", "from cont.dialogue.studio_chat import StudioSession\nfrom cont.packs.x.ok import f\n")
    _w(tmp_path, "cont/dialogue/serve_ok.py", "from cont.view.physics_page import render_physics\n")
    bad = "\n".join(layer_violations(tmp_path))
    for needle in ("packs/x/demo.py:1", "packs/x/demo.py:3", "packs/x/export.py:2", "structure/v.py:2", "dialogue/plan.py:1", "dialogue/plan.py:2",
                   "service/api.py:1", "service/api.py:2"):
        assert needle in bad, needle
    assert "ok.py" not in bad

"""Physics 서버가 기동 때 가져오는 모듈이 모두 존재하는지 확인한다(기동 직후 ImportError 방지)."""
import importlib

from cont.runtime_identity import public_view


def test_phys3d_server_module_imports():
    importlib.import_module("cont.view.phys3d.server")


def test_public_view_hides_local_paths():
    rec = {"code_sha": "a" * 40, "module_path": "/x/y", "pid": 1, "config": {"llm": None, "root": "/x"}}
    v = public_view(rec)
    assert "module_path" not in v and "pid" not in v and "root" not in v["config"]
    assert v["code_sha"] == "a" * 40 and v["config"]["llm"] is None

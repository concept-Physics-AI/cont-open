"""WorldSpec 최소 계약: 참조 검증, 결과가 version을 바꾸지 않는 일방향 연결, 시간 종류·계산 결과 규칙, 생성 이미지 결합 구분."""
import hashlib

import pytest

from cont.structure import BeamSpec, CupSpec, PipeSpec
from cont.world import Condition, ResultRef, WorldSpec, WorldSpecError, world_from_structure

H = lambda s: hashlib.sha256(s.encode()).hexdigest()


def test_minimal_world_from_each_first_case():
    for s, ph, region in ((CupSpec(), "heat_transfer", "cup.water"), (PipeSpec(), "fluid_flow", "pipe.fluid"), (BeamSpec(), "bending", "beam.body")):
        w = world_from_structure(f"world.{s.kind}", s, ph)
        assert w.targets[0].structure.version == s.version and region in w.phenomena[0].regions
        assert WorldSpec.from_dict(w.to_dict()).version == w.version


def test_results_do_not_change_world_version_and_stale_is_detected():
    w = world_from_structure("world.pipe", PipeSpec(), "fluid_flow")
    v = w.version
    r = ResultRef("art.001", H("a"), "structure_render", "target.pipe", "phenomenon.fluid_flow", "id_checked", "structure.render@1", v)
    w2 = w.with_result(r)
    assert w2.version == v and w2.stale_results() == ()
    changed = world_from_structure("world.pipe", PipeSpec(radius=25.0), "fluid_flow")
    assert changed.version != v
    import dataclasses
    old = dataclasses.replace(changed, results=w2.results)
    assert old.stale_results() == ("art.001",)                       # 구조가 바뀌면 옛 결과가 드러난다
    with pytest.raises(WorldSpecError, match="다른 세계"):
        changed.with_result(r)


def test_generated_image_claims_target_but_shape_is_not_checked():
    w = world_from_structure("world.cup", CupSpec(), "heat_transfer")
    ok = ResultRef("img.1", H("i"), "generated_image", "target.cup", "phenomenon.heat_transfer", "declared", "sdxl", w.version)
    assert w.with_result(ok).results[0].binding == "declared"
    with pytest.raises(WorldSpecError, match="형상 일치"):
        ResultRef("img.2", H("j"), "generated_image", "target.cup", binding="shape_checked")
    with pytest.raises(WorldSpecError, match="declared"):
        ResultRef("r.1", H("k"), "structure_render", "target.cup", binding="declared")


def test_bad_references_are_rejected():
    s = BeamSpec()
    w = world_from_structure("world.beam", s, "bending")
    d = w.to_dict()
    d["phenomena"][0]["regions"] = ["beam.missing"]
    with pytest.raises(WorldSpecError, match="없는 영역"):
        WorldSpec.from_dict(d)
    d = w.to_dict(); d["phenomena"][0]["target"] = "target.x"
    with pytest.raises(WorldSpecError, match="없는 대상"):
        WorldSpec.from_dict(d)
    d = w.to_dict(); d["phenomena"][0]["conditions"] = ["cond.none"]
    with pytest.raises(WorldSpecError, match="없는 조건"):
        WorldSpec.from_dict(d)
    d = w.to_dict(); d["schema"] = "worldspec@9"
    with pytest.raises(WorldSpecError, match="schema"):
        WorldSpec.from_dict(d)
    with pytest.raises(WorldSpecError):
        world_from_structure("world.cup", CupSpec(), "bending")        # 컵에는 보 영역이 없다


def test_time_kinds_keep_explanatory_and_physical_apart():
    cond = (Condition("cond.load", 1000.0, "N", "user_input"),)
    with pytest.raises(WorldSpecError, match="물리 시간"):
        world_from_structure("world.beam", BeamSpec(), "bending", cond, "physical")
    w = world_from_structure("world.cup", CupSpec(), "heat_transfer", (), "explanatory_playback")
    with pytest.raises(WorldSpecError, match="시간 종류"):
        w.with_result(ResultRef("c.1", H("c"), "computed", "target.cup", "phenomenon.heat_transfer", "id_checked", "analytic", w.version))
    with pytest.raises(WorldSpecError):
        Condition("cond.x", 1, status="guess")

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
    r = ResultRef("art.001", H("a"), "structure_render", "target.pipe.001", "phenomenon.fluid_flow", "id_checked", "structure.render@1", v)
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
    ok = ResultRef("img.1", H("i"), "generated_image", "target.cup.001", "phenomenon.heat_transfer", "declared", "sdxl", w.version)
    assert w.with_result(ok).results[0].binding == "declared"
    with pytest.raises(WorldSpecError, match="형상 일치"):
        ResultRef("img.2", H("j"), "generated_image", "target.cup.001", binding="shape_checked")
    with pytest.raises(WorldSpecError, match="declared"):
        ResultRef("r.1", H("k"), "structure_render", "target.cup.001", binding="declared")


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
    with pytest.raises(WorldSpecError, match="시간축"):                    # 물리 시간은 계산 전에도 선언할 수 있지만 시간축 없이는 안 된다
        world_from_structure("world.beam", BeamSpec(), "bending", cond, "physical")
    w = world_from_structure("world.cup", CupSpec(), "heat_transfer", (), "explanatory_playback")
    with pytest.raises(WorldSpecError, match="시간 종류"):
        w.with_result(ResultRef("c.1", H("c"), "computed", "target.cup.001", "phenomenon.heat_transfer", "id_checked", "analytic", w.version))
    with pytest.raises(WorldSpecError):
        Condition("cond.x", 1, status="guess")


def test_target_ids_distinguish_two_pipes_in_one_project():
    from cont.world import next_target_id
    a = next_target_id("pipe")
    b = next_target_id("pipe", [a])
    assert a == "target.pipe.001" and b == "target.pipe.002" and next_target_id("cup", [a, b]) == "target.cup.001"
    w1 = world_from_structure("world.p1", PipeSpec(), "fluid_flow", target_id=a)
    w2 = world_from_structure("world.p2", PipeSpec(radius=25.0), "fluid_flow", target_id=b)
    assert w1.targets[0].id != w2.targets[0].id


def test_parent_version_survives_serialization_but_not_the_hash():
    w = world_from_structure("world.pipe", PipeSpec(), "fluid_flow")
    w2 = w.revise(name="수정한 관")
    assert w2.parent_version == w.version and w2.to_dict()["parent_version"] == w.version
    again = WorldSpec.from_dict(w2.to_dict())
    assert again.parent_version == w.version and again.version == w2.version
    assert "parent_version" not in w.to_dict()


def test_physical_time_axis_is_declared_before_any_calculation_and_states_are_separate():
    cond = (Condition("cond.t0", 90.0, "degC", "user_input"), Condition("cond.air", 20.0, "degC", "user_input"))
    axis = (("unit", "s"), ("start", 0.0), ("end", 600.0))
    w = world_from_structure("world.cup", CupSpec(), "heat_transfer", cond, "physical", time_axis=axis)
    ph = w.phenomena[0]
    assert dict(ph.time_axis)["end"] == 600.0 and w.calc_state(ph.id) == "not_run" and w.observation_state(ph.id) == "none"
    obs = ResultRef("obs.1", H("o"), "observation", "target.cup.001", ph.id, "id_checked", "sensor", w.version)
    w3 = w.with_result(obs)
    assert w3.observation_state(ph.id) == "available" and w3.calc_state(ph.id) == "not_run"      # 관측이 있어도 계산 완료가 아니다
    done = ResultRef("c.1", H("c"), "computed", "target.cup.001", ph.id, "id_checked", "solver", w.version)
    assert w3.with_result(done).calc_state(ph.id) == "completed"
    with pytest.raises(WorldSpecError, match="시간축"):
        world_from_structure("world.cup", CupSpec(), "heat_transfer", (), "physical", time_axis=(("unit", "s"), ("start", 5.0), ("end", 1.0)))


def test_static_beam_needs_no_time_axis_and_explanatory_playback_cannot_hold_one():
    w = world_from_structure("world.beam", BeamSpec(), "bending")
    assert w.phenomena[0].time_kind == "none" and w.phenomena[0].time_axis == ()
    with pytest.raises(WorldSpecError, match="physical"):
        world_from_structure("world.cup", CupSpec(), "heat_transfer", (), "explanatory_playback", time_axis=(("unit", "s"), ("start", 0), ("end", 1)))

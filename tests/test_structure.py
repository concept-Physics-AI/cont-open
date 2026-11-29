"""공통 구조 표현(컵·관·보): 명세 검증, 장면 렌더러(생성 모델 없음), 지원 계산기, 출처 기록."""
import re

import pytest

from cont.structure import (BeamSpec, CupSpec, Load, PipeSpec, StructureError, Support, beam_deflection, from_dict, render_scene)


def test_pipe_has_throat_and_fluid_stays_inside_wall():
    p = PipeSpec()
    assert p.inner_radius_at(p.length * 0.5) == p.throat_radius < p.inner_radius_at(0)
    sc = render_scene(p)
    assert sc.checks == {"fluid_inside_wall": True, "has_throat": True}
    assert 'data-region="pipe.fluid"' in sc.svg and 'data-explanatory="flow_direction"' in sc.svg


@pytest.mark.parametrize("kw,msg", [({"throat_radius": 25.0}, "수축부 반지름"), ({"throat_center": 0.05}, "길이 안"),
                                     ({"length": -1}, "0보다"), ({"throat_center": 1.2}, "0과 1")])
def test_pipe_rejects_bad_geometry(kw, msg):
    with pytest.raises(StructureError, match=msg):
        PipeSpec(**kw)


def test_pipe_position_outside_is_rejected():
    with pytest.raises(StructureError):
        PipeSpec().inner_radius_at(500.0)


def test_cup_regions_and_validation():
    c = CupSpec()
    assert [r.id for r in c.regions()] == ["cup.wall", "cup.base", "cup.water", "ambient.air"]
    sc = render_scene(c)
    assert 'data-explanatory="heat_path"' in sc.svg and not re.search(r"\d\s*(K|°C|W)\b", sc.svg)
    for kw in ({"wall": 50.0}, {"fill": 1.5}, {"height": 3.0, "base": 5.0}):
        with pytest.raises(StructureError):
            CupSpec(**kw)


def test_beam_needs_supports_loads_and_positions_inside():
    for kw in ({"supports": ()}, {"loads": ()}, {"loads": (Load("load.a", 500.0),)},
               {"supports": (Support("s.a", 0.0, "pin"), Support("s.b", 0.0, "roller"))},
               {"supports": (Support("s.a", 0.0, "weird"), Support("s.b", 400.0, "roller"))}):
        with pytest.raises(StructureError):
            BeamSpec(**kw)
    sc = render_scene(BeamSpec())
    assert 'data-support="support.left"' in sc.svg and 'data-load="load.center"' in sc.svg
    assert sc.checks["deflection"] == "explanatory" and sc.provenance["computed"] is False


def test_version_changes_with_dimensions_and_roundtrips():
    a = BeamSpec()
    b = BeamSpec(depth=40.0)
    assert a.version != b.version and a.version == BeamSpec().version
    for s in (CupSpec(), PipeSpec(), a):
        assert from_dict(s.to_dict()) == s and from_dict(s.to_dict()).version == s.version
    with pytest.raises(StructureError):
        from_dict({"kind": "gear"})
    with pytest.raises(StructureError):
        from_dict({"kind": "cup", "bogus": 1})


def test_explanatory_deflection_is_not_a_computed_displacement():
    b = BeamSpec(loads=(Load("load.center", 200.0, 1000.0),))
    expl = render_scene(b)
    assert expl.provenance["computed"] is False and expl.provenance["calc_source"] is None
    r = beam_deflection(b, 200000.0)
    calc = render_scene(b, r)
    assert calc.provenance["computed"] is True and calc.provenance["calc_source"].startswith("analytic:")
    assert 'data-computed="deflection"' in calc.svg and 'data-explanatory="deflection"' not in calc.svg


def test_beam_deflection_matches_closed_form_and_refuses_unsupported():
    b = BeamSpec(loads=(Load("load.center", 200.0, 1000.0),))
    I = 20 * 30 ** 3 / 12
    assert beam_deflection(b, 200000.0)["max_deflection_mm"] == pytest.approx(1000 * 400 ** 3 / (48 * 200000 * I), rel=1e-6)
    off = BeamSpec(loads=(Load("load.off", 100.0, 1000.0),))
    r = beam_deflection(off, 200000.0)
    I2 = I; a, bb, L = 100.0, 300.0, 400.0
    assert r["deflection_at_load_mm"] == pytest.approx(1000 * a * a * bb * bb / (3 * 200000 * I2 * L), rel=1e-6)
    assert r["max_deflection_mm"] >= r["deflection_at_load_mm"] * 0.99
    for beam, E, why in ((BeamSpec(), 200000.0, "크기"), (b, None, "탄성계수"),
                         (BeamSpec(supports=(Support("s.a", 0.0, "fixed"), Support("s.b", 400.0, "roller")), loads=b.loads), 2e5, "고정단"),
                         (BeamSpec(loads=(Load("load.a", 100.0, 5.0), Load("load.b", 200.0, 5.0))), 2e5, "하나")):
        res = beam_deflection(beam, E)
        assert res["supported"] is False and why in res["reason"] and "max_deflection_mm" not in res


def test_renderer_uses_no_generation_model():
    sc = render_scene(PipeSpec())
    assert sc.provenance["generator"] == "none" and sc.provenance["representation"] == "structure"
    assert sc.provenance["structure_version"] == PipeSpec().version

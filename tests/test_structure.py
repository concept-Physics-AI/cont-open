"""공통 구조 표현(컵·관·보): 명세 검증, 장면 렌더러(생성 모델 없음), 지원 계산기, 출처 기록."""
import re

import pytest

from cont.structure import (BeamSpec, CupSpec, Load, PipeSpec, RenderError, StructureError, Support, beam_deflection, from_dict, render_scene)


def test_pipe_has_throat_and_fluid_stays_inside_wall():
    p = PipeSpec()
    assert p.inner_radius_at(p.length * 0.5) == p.throat_radius < p.inner_radius_at(0)
    sc = render_scene(p)
    assert sc.checks == {"fluid_inside_wall": True, "arrows_inside_wall": True, "within_canvas": True, "has_throat": True}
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


def _numeric_max_deflection(L, a, P, E, I, n=4000):
    """해석식과 다른 방법: 휨모멘트 M(x)를 EI y'' = -M으로 두 번 수치 적분하고 양 끝 y=0 조건을 맞춘다(사다리꼴 적분)."""
    import numpy as np
    x = np.linspace(0, L, n + 1)
    b = L - a
    M = np.where(x <= a, P * b * x / L, P * a * (L - x) / L)
    k = M / (E * I)                                              # y'' = -k (아래 처짐을 +로 보면 y'' = k 부호만 다름)
    slope = np.concatenate([[0], np.cumsum((k[1:] + k[:-1]) / 2 * np.diff(x))])
    y = np.concatenate([[0], np.cumsum((slope[1:] + slope[:-1]) / 2 * np.diff(x))])
    y = y - y[-1] * x / L                                        # y(L)=0이 되게 강체 회전 보정
    return float(np.max(np.abs(y))), float(x[np.argmax(np.abs(y))])


@pytest.mark.parametrize("a", [200.0, 100.0, 30.0, 390.0])
def test_analytic_max_deflection_agrees_with_independent_numerical_integration(a):
    b = BeamSpec(loads=(Load("load.p", a, 1000.0),))
    r = beam_deflection(b, 200000.0)
    I = 20 * 30 ** 3 / 12
    ymax, xmax = _numeric_max_deflection(400.0, a, 1000.0, 200000.0, I)
    assert r["max_deflection_mm"] == pytest.approx(ymax, rel=2e-3)
    assert r["max_at_x_mm"] == pytest.approx(xmax, abs=0.5)
    assert r["sampled_max_mm"] <= r["max_deflection_mm"] + 1e-12            # 표본 최댓값은 연속 최댓값을 넘을 수 없다
    if a != 200.0:
        assert r["sampled_max_mm"] < r["max_deflection_mm"]                 # 비중앙 하중: 표본은 극값을 놓친다 → 두 값을 구분해 둔 이유


def test_unsupported_and_invalid_inputs_are_refused_without_numbers():
    b = BeamSpec(loads=(Load("load.center", 200.0, 1000.0),))
    for beam, E, why in ((BeamSpec(), 200000.0, "크기"), (b, None, "탄성계수"), (b, float("nan"), "탄성계수"), (b, float("inf"), "탄성계수"),
                         (b, -5.0, "탄성계수"), (b, True, "탄성계수"),
                         (BeamSpec(supports=(Support("s.a", 0.0, "fixed"), Support("s.b", 400.0, "roller")), loads=b.loads), 2e5, "지원 범위"),
                         (BeamSpec(supports=(Support("s.a", 50.0, "pin"), Support("s.b", 350.0, "roller")), loads=b.loads), 2e5, "지원 범위"),
                         (BeamSpec(loads=(Load("load.a", 100.0, 5.0), Load("load.b", 200.0, 5.0))), 2e5, "하나")):
        res = beam_deflection(beam, E)
        assert res["supported"] is False and why in res["reason"] and "max_deflection_mm" not in res


@pytest.mark.parametrize("kw", [{"length": float("inf")}, {"width": float("nan")}, {"depth": -1.0}])
def test_non_finite_dimensions_are_rejected(kw):
    with pytest.raises(StructureError):
        BeamSpec(**kw)
    with pytest.raises(StructureError):
        BeamSpec(loads=(Load("load.a", 100.0, float("inf")),))


def test_explanatory_deflection_follows_load_position_and_is_not_drawn_when_unsupported():
    import re as _re
    def peak_x(beam):
        pts = _re.search(r'data-explanatory="deflection" points="([^"]+)"', render_scene(beam).svg).group(1).split()
        xy = [tuple(map(float, q.split(","))) for q in pts]
        return max(xy, key=lambda t: t[1])[0]
    center = peak_x(BeamSpec(loads=(Load("load.c", 200.0),)))
    left = peak_x(BeamSpec(loads=(Load("load.l", 80.0),)))
    right = peak_x(BeamSpec(loads=(Load("load.r", 320.0),)))
    assert left < center - 20 and right > center + 20                      # 하중을 따라 비대칭
    fixed = BeamSpec(supports=(Support("s.a", 0.0, "fixed"), Support("s.b", 400.0, "roller")))
    sc = render_scene(fixed)
    assert sc.checks["deflection"] == "not_drawn" and "deflection" not in sc.svg


def test_calc_is_not_mutated_and_scale_lives_in_view():
    from cont.structure import View
    b = BeamSpec(loads=(Load("load.center", 200.0, 1000.0),))
    c = beam_deflection(b, 200000.0)
    import copy
    before = copy.deepcopy(c)
    auto = render_scene(b, c)
    big = render_scene(b, c, view=View(deform_scale=100.0))
    assert c == before and "display_scale" not in c
    assert auto.provenance["view"]["deform_scale_auto"] is True and big.provenance["view"]["deform_scale_used"] == 100.0
    assert "변형 ×100 확대" in big.svg and big.provenance["view"]["deform_scale_auto"] is False
    for bad in (0, -1, float("nan"), True):
        with pytest.raises(Exception):
            View(deform_scale=bad)


def test_calc_from_another_or_older_structure_is_refused():
    a = BeamSpec(loads=(Load("load.center", 200.0, 1000.0),))
    c = beam_deflection(a, 200000.0)
    for other in (BeamSpec(depth=40.0, loads=a.loads), BeamSpec(loads=(Load("load.center", 200.0, 2000.0),))):
        with pytest.raises(RenderError, match="구조 버전"):
            render_scene(other, c)
    with pytest.raises(RenderError):
        render_scene(PipeSpec(), c)


@pytest.mark.parametrize("kw", [{"length": 60.0, "throat_length": 6.0, "taper_length": 8.0, "radius": 8.0, "throat_radius": 2.0},
                                {"length": 400.0, "radius": 60.0, "throat_radius": 3.0, "throat_length": 20.0, "taper_length": 40.0, "wall": 1.0},
                                {"length": 120.0, "radius": 15.0, "throat_radius": 14.5, "throat_length": 10.0, "taper_length": 10.0}])
def test_short_or_small_throat_pipes_keep_fluid_and_arrows_inside_the_wall(kw):
    sc = render_scene(PipeSpec(**kw))
    assert sc.checks["fluid_inside_wall"] and sc.checks["arrows_inside_wall"] and sc.checks["within_canvas"]


def test_user_names_cannot_inject_markup():
    evil = '"><script>alert(1)</script><svg onload="x'
    for spec in (CupSpec(name=evil), PipeSpec(name=evil), BeamSpec(name=evil)):
        svg = render_scene(spec).svg
        assert "<script" not in svg and 'onload="x' not in svg and "&lt;script&gt;" in svg
    with pytest.raises(StructureError):
        CupSpec(name="a\x00b")
    with pytest.raises(StructureError):
        BeamSpec(supports=(Support('s"><x', 0.0, "pin"), Support("s.b", 400.0, "roller")))


def test_from_dict_checks_unit():
    d = CupSpec().to_dict()
    d["unit"] = "m"
    with pytest.raises(StructureError, match="단위"):
        from_dict(d)


def test_renderer_uses_no_generation_model():
    sc = render_scene(PipeSpec())
    assert sc.provenance["generator"] == "none" and sc.provenance["representation"] == "structure"
    assert sc.provenance["structure_version"] == PipeSpec().version

"""자연어와 패널이 공유하는 변경 서비스(순수 함수) 시험. 파일·LLM·서버 없이 돈다."""
import math

import pytest

from cont.dialogue import change_service as cs
from cont.dialogue import studio_structure as sst
from cont.structure import PipeSpec


def beam(**kw):
    return sst.build_spec("beam", {"length": 400, "load_n": 1000, **kw})


def panel(spec, *rows, tid="target.beam.001", **kw):
    return cs.prepare_change(spec, spec.version, list(rows), "panel", target_id=tid, **kw)


def nl(spec, changes, text, tid="target.beam.001", **kw):
    return cs.prepare_change(spec, spec.version, changes, "natural_language", target_id=tid, text=text, **kw)


def err(fn, code):
    with pytest.raises(cs.ChangeError) as e:
        fn()
    assert e.value.code == code
    return e.value


def test_unit_conversion_keeps_original_and_normalized():
    b = beam()
    p = panel(b, {"item": "load_n", "value": 0.5, "unit": "kN"}, {"item": "length", "value": 0.6, "unit": "m"}, {"item": "width", "value": 3, "unit": "cm"})
    by = {i["item"]: i for i in p.items}
    assert by["load_n"]["value"] == 500 and by["load_n"]["original_value"] == 0.5 and by["load_n"]["original_unit"] == "kN" and by["load_n"]["unit"] == "N"
    assert by["length"]["value"] == 600 and by["width"]["value"] == 30
    assert p.new_spec.loads[0].magnitude == 500 and p.new_spec.length == 600
    e = panel(b, {"item": "youngs_modulus_mpa", "value": 200, "unit": "GPa"})
    assert e.conditions["youngs_modulus_mpa"]["value"] == 200000
    assert panel(b, {"item": "youngs_modulus_mpa", "value": 2.0e11, "unit": "Pa"}).conditions["youngs_modulus_mpa"]["value"] == 200000


@pytest.mark.parametrize("v", [-5, 0, float("nan"), float("inf"), True, "5"])
@pytest.mark.parametrize("item", ["length", "width", "depth", "load_n", "youngs_modulus_mpa"])
def test_rejects_negative_zero_and_non_finite(item, v):
    unit = {"load_n": "N", "youngs_modulus_mpa": "MPa"}.get(item, "mm")
    err(lambda: panel(beam(), {"item": item, "value": v, "unit": unit}), "invalid_value")


def test_load_position_zero_allowed_but_not_negative_or_beyond_length():
    b = beam()
    assert panel(b, {"item": "load_at", "value": 0, "unit": "mm"}).new_spec.loads[0].at == 0
    err(lambda: panel(b, {"item": "load_at", "value": -1, "unit": "mm"}), "invalid_value")
    err(lambda: panel(b, {"item": "load_at", "value": 401, "unit": "mm"}), "invalid_value")
    err(lambda: panel(b, {"item": "length", "value": 100, "unit": "mm"}), "invalid_value")        # 기존 하중 위치(200)가 보 밖이 된다


def test_bad_units_rejected():
    b = beam()
    err(lambda: panel(b, {"item": "load_n", "value": 5, "unit": "mm"}), "invalid_unit")
    err(lambda: panel(b, {"item": "length", "value": 5, "unit": None}), "invalid_unit")
    err(lambda: panel(b, {"item": "length", "value": 5, "unit": "kN"}), "invalid_unit")


def test_stale_version_is_conflict_and_nothing_is_applied():
    b = beam()
    old = b.version
    b2 = sst.apply_changes(b, {"width": 25}, {})
    e = err(lambda: cs.prepare_change(b2, old, [{"item": "depth", "value": 40, "unit": "mm"}], "panel", target_id="target.beam.001"), "version_conflict")
    assert e.detail["current"] == b2.version
    err(lambda: cs.prepare_change(b2, None, [{"item": "depth", "value": 40, "unit": "mm"}], "panel", target_id="target.beam.001"), "version_conflict")
    err(lambda: cs.prepare_change(b2, old, {"load_n": 500}, "natural_language", target_id="t", text="하중 0.5kN"), "version_conflict")


def test_panel_and_natural_language_give_same_diff_and_fingerprint():
    b = beam()
    a = panel(b, {"item": "load_n", "value": 500, "unit": "N"})
    c = nl(b, {"load_n": 500}, "하중을 0.5kN으로 바꿔줘")
    assert a.diff == c.diff and a.diff[0]["after"] == 500
    assert a.fingerprint == c.fingerprint and a.new_spec.version == c.new_spec.version
    assert [i["value"] for i in a.items] == [i["value"] for i in c.items] == [500]
    assert c.items[0]["original_value"] == 0.5 and c.items[0]["original_unit"] == "kN"
    assert a.source == "panel" and c.source == "natural_language"
    # 다른 값이면 지문이 다르다
    assert panel(b, {"item": "load_n", "value": 600, "unit": "N"}).fingerprint != a.fingerprint
    # 다른 대상이면 지문이 다르다
    assert panel(b, {"item": "load_n", "value": 500, "unit": "N"}, tid="target.beam.002").fingerprint != a.fingerprint


def test_natural_language_requires_grounding_in_the_sentence():
    b = beam()
    e = err(lambda: nl(b, {"load_n": 777}, "하중을 0.5kN으로 바꿔줘"), "ungrounded")
    assert e.detail["items"] == ["load_n"]
    err(lambda: nl(b, {"load_n": 500}, ""), "invalid_request")
    err(lambda: nl(b, {"width": 500}, "하중을 0.5kN으로"), "ungrounded")


def test_modulus_user_stated_vs_assumed_default():
    b = beam()
    u = panel(b, {"item": "youngs_modulus_mpa", "value": 70, "unit": "GPa"}, material="steel")
    assert u.conditions["youngs_modulus_mpa"]["origin"] == "user_stated" and u.conditions["youngs_modulus_mpa"]["value"] == 70000     # 직접 입력이 재질 가정보다 우선
    a = panel(b, {"item": "width", "value": 25, "unit": "mm"}, material="steel")
    c = a.conditions["youngs_modulus_mpa"]
    assert c["origin"] == "assumed_default" and c["value"] == sst.material_modulus("steel")[0] and c["material"] == "steel"
    assert [i["origin"] for i in a.items] == ["user_stated", "assumed_default"]
    assert a.fingerprint != panel(b, {"item": "width", "value": 25, "unit": "mm"}, {"item": "youngs_modulus_mpa", "value": 200, "unit": "GPa"}).fingerprint
    s = nl(b, {"youngs_modulus_mpa": 200000}, "탄성계수 200GPa로")
    assert s.conditions["youngs_modulus_mpa"]["origin"] == "user_stated"
    err(lambda: panel(b, {"item": "width", "value": 25, "unit": "mm"}, material="unobtainium"), "invalid_value")


def test_calculated_origin_is_separate():
    d = cs.derived_values(beam())[0]
    assert d["origin"] == "calculated" and math.isclose(d["value"], 20 * 30 ** 3 / 12)
    assert cs.derived_values(PipeSpec()) == []


def test_stored_input_from_another_target_is_rejected():
    b = beam()
    ent = cs.stored_inputs_for(b, "target.beam.001")
    assert set(ent) == {"load_n"}                       # 말하지 않은 하중 위치는 저장 입력이 아니다
    cs.require_same_target(ent, "target.beam.001", b)
    err(lambda: cs.require_same_target(ent, "target.beam.002", b), "target_mismatch")
    err(lambda: cs.require_same_target(ent, "target.beam.001", sst.apply_changes(b, {"width": 25}, {})), "version_conflict")
    # 입력이 만들어진 대상이 다르면 변경 계획 자체를 거절한다
    err(lambda: panel(b, {"item": "load_n", "value": 500, "unit": "N"}, expected_target_id="target.beam.002"), "target_mismatch")
    # 사용자가 말하지 않은 기본 하중은 저장 입력이 아니다
    assert cs.stored_inputs_for(sst.build_spec("beam", {}), "target.beam.001") == {}


def test_unsupported_and_unknown_items_rejected_and_not_exposed():
    b = beam()
    for it in ("support", "supports", "cantilever", "fixed"):
        err(lambda it=it: panel(b, {"item": it, "value": 1, "unit": "mm"}), "unsupported_item")
    err(lambda: nl(b, {"support": 1}, "지지 1"), "unsupported_item")
    err(lambda: panel(b, {"item": "throat_radius", "value": 5, "unit": "mm"}), "unknown_item")
    err(lambda: panel(b, {"item": "wall", "value": 5, "unit": "mm"}), "unknown_item")
    names = [x["item"] for x in cs.exposed_items("beam")]
    assert names == ["length", "width", "depth", "load_n", "load_at", "youngs_modulus_mpa"]
    assert not any("support" in n for n in names)
    assert next(x for x in cs.exposed_items("beam") if x["item"] == "load_n")["units"] == ["N", "kN"]


def test_no_change_and_duplicate_rows_rejected():
    b = beam()
    err(lambda: panel(b, {"item": "length", "value": 400, "unit": "mm"}), "invalid_request")
    err(lambda: panel(b, {"item": "length", "value": 500, "unit": "mm"}, {"item": "length", "value": 600, "unit": "mm"}), "invalid_request")
    err(lambda: panel(b), "invalid_request")


def test_pipe_ratio_and_geometry_constraints_via_same_service():
    p = PipeSpec()
    r = cs.prepare_change(p, p.version, [{"item": "throat_radius", "value": 15, "unit": "mm"}], "panel", target_id="target.pipe.001")
    assert r.new_spec.throat_radius == 15
    err(lambda: cs.prepare_change(p, p.version, [{"item": "throat_radius", "value": 25, "unit": "mm"}], "panel", target_id="target.pipe.001"), "invalid_value")   # 수축부가 몸체보다 크다
    err(lambda: cs.prepare_change(p, p.version, [{"item": "throat_center", "value": 100, "unit": "%"}], "panel", target_id="target.pipe.001"), "invalid_value")
    err(lambda: cs.prepare_change(p, p.version, [{"item": "youngs_modulus_mpa", "value": 1, "unit": "MPa"}], "panel", target_id="target.pipe.001"), "unknown_item")


def test_plan_is_json_serializable_and_spec_untouched():
    import json
    b = beam()
    v = b.version
    plan = panel(b, {"item": "load_n", "value": 2, "unit": "kN"})
    json.dumps(plan.to_dict(), ensure_ascii=False)
    assert b.version == v and b.loads[0].magnitude == 1000

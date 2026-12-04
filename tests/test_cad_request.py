"""CAD 해석 요청 계약(ConT 쪽): 단위 변환·지원 범위·미확인 물성 구분. 계산은 하지 않는다."""
import copy

import pytest

from cont.service import cad_request as c


def _prop(v, unit, src="공급사 시험성적서 R3", by="user"):
    return {"value": v, "unit": unit, "source": src, "confirmed_by": by}


def _card():
    return {"project_id": "prj-001", "caller_ref": "prj-001/cad-1", "geometry_revision": "g1", "problem_revision": "q1", "idempotency_key": "idem-1",
            "mode": "steady", "coupling": "one_way", "solids": 1, "closed": True, "interface": {"type": "perfect_contact"},
            "thermal": {"material": {"k": _prop(200, "W/(m·K)")},
                        "boundaries": [{"tag": "bottom", "kind": "temperature", "value": 20, "unit": "degC"},
                                       {"tag": "top", "kind": "convection", "h": 1000, "h_unit": "W/(m^2·K)", "ambient": 47, "ambient_unit": "degC"}],
                        "all_faces": ["bottom", "top", "side"]},
            "structural": {"material": {"E": _prop(70, "GPa"), "nu": {"value": 0.33, "source": "공급사", "confirmed_by": "user"}, "alpha": _prop(23, "1e-6/K")},
                           "reference_temperature": {"value": 20, "unit": "degC"},
                           "constraints": [{"tag": "x0", "component": 0}, {"tag": "y0", "component": 1}, {"tag": "z0", "component": 2}],
                           "loads": []}}


def test_complete_card_is_ready_and_converted_to_si_without_computing():
    r = c.build_request(_card())
    assert r["status"] == "ready" and r["computes"] is False and r["scope"] == "single_solid_steady_one_way"
    q = r["request"]
    assert q["thermal"]["conductivity"]["value_si"] == 200.0
    assert q["thermal"]["boundaries"][0]["value_K"] == pytest.approx(293.15) and q["thermal"]["boundaries"][1]["ambient_K"] == pytest.approx(320.15)
    assert q["structural"]["E"]["value_si"] == pytest.approx(70e9) and q["structural"]["alpha"]["value_si"] == pytest.approx(23e-6) and q["structural"]["reference_K"] == pytest.approx(293.15)
    assert q["thermal"]["default_for_unspecified_faces"] == "adiabatic" and q["thermal"]["unspecified_faces"] == ["side"]   # 지정 안 한 면은 단열임을 요약에 표시


def test_unconfirmed_or_sourceless_properties_block_the_run_even_if_values_are_present():
    card = _card()
    card["thermal"]["material"]["k"] = _prop(200, "W/mK", by="ai")                      # AI 추천값
    r = c.build_request(card)
    assert r["status"] == "needs_confirmation" and r["request"] is None and any("확정" in m for m in r["needs_confirmation"])
    card = _card()
    card["structural"]["material"]["E"] = _prop(70, "GPa", src="")
    r = c.build_request(card)
    assert r["status"] == "needs_confirmation" and any("출처" in m for m in r["needs_confirmation"])
    card = _card()
    del card["structural"]["reference_temperature"]
    assert any("기준온도" in m for m in c.build_request(card)["needs_confirmation"])


@pytest.mark.parametrize("mut,frag", [
    (lambda k: k.update(solids=2), "단일 폐쇄 솔리드"),
    (lambda k: k.update(closed=False), "단일 폐쇄 솔리드"),
    (lambda k: k.update(mode="transient"), "정상 열"),
    (lambda k: k.update(coupling="two_way"), "단방향"),
    (lambda k: k.update(interface={"type": "finite_resistance", "r_area": 1e-5}), "계면"),
    (lambda k: k["thermal"].update(boundaries=[{"tag": "top", "kind": "inward_flux", "value": 1000, "unit": "W/m2"}]), "Neumann"),
    (lambda k: k["structural"].update(constraints=[{"tag": "x0", "component": 0}]), "구속"),
    (lambda k: k["structural"]["material"]["nu"].update(value=0.495), "푸아송비"),
    (lambda k: k["structural"].update(loads=[{"kind": "pressure", "tag": "top", "value": 1e6}]), "traction"),
])
def test_out_of_scope_inputs_are_rejected_with_reason_not_approximated(mut, frag):
    card = _card()
    mut(card)
    r = c.build_request(card)
    assert r["status"] == "unsupported" and r["request"] is None and any(frag in m for m in r["unsupported"])


def test_duplicate_boundary_on_same_face_is_unsupported():
    card = _card()
    card["thermal"]["boundaries"].append({"tag": "top", "kind": "temperature", "value": 30, "unit": "degC"})
    assert any("중복" in m for m in c.build_request(card)["unsupported"])


def test_identity_fields_are_required():
    for k in ("project_id", "caller_ref", "geometry_revision", "problem_revision", "idempotency_key"):
        card = _card()
        card.pop(k)
        assert c.build_request(card)["status"] == "unsupported"


def test_unit_conversion_rules():
    assert c.to_si("length", 80, "mm") == pytest.approx(0.08)
    assert c.to_si("temperature", 20, "degC") == pytest.approx(293.15)
    assert c.to_si("temperature_difference", 20, "delta_degC") == 20.0                 # 온도차는 오프셋을 더하지 않는다
    assert c.to_si("stress", 5, "MPa") == 5e6 and c.to_si("htc", 1000, "W/(m^2·K)") == 1000.0
    for bad in (True, float("nan"), float("inf"), "3"):
        with pytest.raises(c.UnitError):
            c.to_si("length", bad, "m")
    with pytest.raises(c.UnitError):
        c.to_si("length", 1, "inch")
    with pytest.raises(c.UnitError):
        c.to_si("temperature", -300, "degC")
    with pytest.raises(c.UnitError):
        c.to_si("temperature", 20, "delta_degC")                                       # 절대온도 자리에 온도차 단위를 쓸 수 없다


def test_preview_does_not_mutate_card():
    card = _card()
    snap = copy.deepcopy(card)
    c.build_request(card)
    assert card == snap

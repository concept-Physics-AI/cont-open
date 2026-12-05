"""CAD 해석 요청 계약(ConT 쪽): 단위 변환·지원 범위·미확인 물성 구분·서버 확인 면 목록·열 전용/열탄성 분리·필드별 오류. 계산은 하지 않는다."""
import copy

import pytest

from cont.service import cad_request as c


def _prop(v, unit, src="공급사 시험성적서 R3", by="user"):
    return {"value": v, "unit": unit, "source": src, "confirmed_by": by}


FACES = ["#10", "#11", "#12", "#13", "#14", "#15", "#16"]


def _inv(**kw):
    d = {"source": "server_step_artifact", "geometry_revision": "g1", "solids": 1, "closed": True, "faces": FACES}
    d.update(kw)
    return d


def _ready(card, **kw):
    kw.setdefault("inventory", _inv())
    kw.setdefault("constraints_verified", True)
    return c.build_request(card, **kw)


def _card():
    return {"analysis": "thermoelastic", "acknowledged_defaults": ["adiabatic_unspecified"], "project_id": "prj-001", "caller_ref": "prj-001/cad-1", "geometry_revision": "g1", "problem_revision": "q1", "idempotency_key": "idem-1",
            "mode": "steady", "coupling": "one_way", "interface": {"type": "perfect_contact"},
            "thermal": {"material": {"k": _prop(200, "W/(m·K)")},
                        "boundaries": [{"tag": "#10", "kind": "temperature", "value": 20, "unit": "degC"},
                                       {"tag": "#11", "kind": "convection", "h": 1000, "h_unit": "W/(m^2·K)", "ambient": 47, "ambient_unit": "degC"}]},
            "structural": {"material": {"E": _prop(70, "GPa"), "nu": {"value": 0.33, "source": "공급사", "confirmed_by": "user"}, "alpha": _prop(23, "1e-6/K")},
                           "reference_temperature": {"value": 20, "unit": "degC"},
                           "constraints": [{"tag": "#12", "component": 0}, {"tag": "#13", "component": 1}, {"tag": "#14", "component": 2}],
                           "loads": []}}


def test_complete_card_is_ready_and_converted_to_si_without_computing():
    r = _ready(_card())
    assert r["status"] == "ready" and r["computes"] is False and r["scope"] == "single_solid_steady"
    assert r["runnable"] is False and r["engine"]["provided"] is False                          # 요청 형식 정상 ≠ 엔진 제공
    assert _ready(_card(), engine="approved-engine")["runnable"] is True
    q = r["request"]
    assert q["thermal"]["conductivity"]["value_si"] == 200.0
    assert q["thermal"]["boundaries"][0]["value_K"] == pytest.approx(293.15) and q["thermal"]["boundaries"][1]["ambient_K"] == pytest.approx(320.15)
    assert q["structural"]["E"]["value_si"] == pytest.approx(70e9) and q["structural"]["alpha"]["value_si"] == pytest.approx(23e-6) and q["structural"]["reference_K"] == pytest.approx(293.15)
    assert q["thermal"]["default_for_unspecified_faces"] == "adiabatic" and q["thermal"]["unspecified_faces"] == ["#12", "#13", "#14", "#15", "#16"]   # 지정 안 한 면(서버 목록 기준)은 단열임을 요약에 표시


def test_unconfirmed_or_sourceless_properties_block_the_run_even_if_values_are_present():
    card = _card()
    card["thermal"]["material"]["k"] = _prop(200, "W/mK", by="ai")                      # AI 추천값
    r = _ready(card)
    assert r["status"] == "needs_confirmation" and r["request"] is None and any("확정" in m for m in r["needs_confirmation"])
    card = _card()
    card["structural"]["material"]["E"] = _prop(70, "GPa", src="")
    r = _ready(card)
    assert r["status"] == "needs_confirmation" and any("출처" in m for m in r["needs_confirmation"])
    card = _card()
    del card["structural"]["reference_temperature"]
    assert any("기준온도" in m for m in _ready(card)["needs_confirmation"])


@pytest.mark.parametrize("mut,frag", [
    (lambda k: k.update(mode="transient"), "정상 열"),
    (lambda k: k.update(coupling="two_way"), "단방향"),
    (lambda k: k.update(interface={"type": "finite_resistance", "r_area": 1e-5}), "계면"),
    (lambda k: k["thermal"].update(boundaries=[{"tag": "#11", "kind": "inward_flux", "value": 1000, "unit": "W/m2"}]), "Neumann"),
    (lambda k: k["structural"].update(constraints=[{"tag": "#12", "component": 0}]), "세 방향"),
    (lambda k: k["structural"]["material"]["nu"].update(value=0.495), "푸아송비"),
    (lambda k: k["structural"].update(loads=[{"kind": "pressure", "tag": "#11", "value": 1e6}]), "traction"),
])
def test_out_of_scope_inputs_are_rejected_with_reason_not_approximated(mut, frag):
    card = _card()
    mut(card)
    r = _ready(card)
    assert r["status"] == "unsupported" and r["request"] is None and any(frag in m for m in r["unsupported"])


def test_duplicate_boundary_on_same_face_is_unsupported():
    card = _card()
    card["thermal"]["boundaries"].append({"tag": "#11", "kind": "temperature", "value": 30, "unit": "degC"})
    assert any("중복" in m for m in _ready(card)["unsupported"])


def test_identity_fields_are_required():
    for k in ("project_id", "caller_ref", "geometry_revision", "problem_revision", "idempotency_key"):
        card = _card()
        card.pop(k)
        assert _ready(card)["status"] == "unsupported"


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
    _ready(card)
    assert card == snap


# ---------------------------------------------------------------- 보강: 서버 확인 형상·열 전용 분리·구속·입력 안전
def test_client_claims_about_geometry_are_not_evidence_and_inventory_decides():
    card = _card()
    card.update(solids=1, closed=True)
    card["thermal"]["all_faces"] = FACES
    r = c.build_request(card)                                                              # 서버가 확인한 목록이 없으면 준비 완료가 될 수 없다
    assert r["status"] == "needs_confirmation" and any("서버가 확인한" in m for m in r["needs_confirmation"]) and "solids" in r["checks"]["ignored_client_claims"]
    r = _ready(card, inventory=_inv(solids=2))                                              # 서버 확인이 조립체면 카드가 1개라고 해도 거절
    assert r["status"] == "unsupported" and any("서버 확인: 솔리드 2개" in m for m in r["unsupported"])
    assert any("닫힘 False" in m for m in _ready(card, inventory=_inv(closed=False))["unsupported"])
    assert any("개정이 서버가 보관한 개정과 다릅니다" in m for m in _ready(card, inventory=_inv(geometry_revision="g0"))["unsupported"])


def test_selected_faces_must_exist_in_the_server_face_list():
    card = _card()
    card["thermal"]["boundaries"][0]["tag"] = "#999"
    r = _ready(card)
    assert r["status"] == "unsupported" and any("#999" in m and "면 목록에 없습니다" in m for m in r["unsupported"]) and any(e["code"] == "unknown_face" for e in r["errors"])
    card = _card()
    card["structural"]["constraints"][0]["tag"] = "top"
    assert any("top" in m for m in _ready(card)["unsupported"])


def test_step_inventory_reads_solid_count_closed_shell_and_faces_from_bytes():
    raw = b"""ISO-10303-21; DATA;
#1=MANIFOLD_SOLID_BREP('a',#2); #2=CLOSED_SHELL('',(#10,#11));
#10=ADVANCED_FACE('',(#20),#30,.T.); #11 = ADVANCED_FACE('',(#21),#31,.F.); ENDSEC;"""
    inv = c.inventory_from_step(raw, "ab" * 32)
    assert inv["solids"] == 1 and inv["closed"] is True and inv["faces"] == ["#10", "#11"] and inv["geometry_revision"] == "step-" + "ab" * 10
    two = raw + b"#3=MANIFOLD_SOLID_BREP('b',#2);"
    assert c.inventory_from_step(two, "cd" * 32)["solids"] == 2
    assert c.inventory_from_step(raw + b"#4=OPEN_SHELL('',());", "ef" * 32)["closed"] is False


def test_thermal_only_does_not_require_structural_inputs():
    card = _card()
    card["analysis"] = "thermal"
    card.pop("coupling")
    card.pop("structural")
    r = c.build_request(card, _inv())
    assert r["status"] == "ready" and "structural" not in r["request"]                      # E·ν·α·구속을 강제하지 않는다
    card["structural"] = {"material": {"E": _prop(-5, "GPa")}}
    assert c.build_request(card, _inv())["status"] == "ready"                                # 열 전용에서는 구조 입력이 있어도 쓰지 않고 판정에도 영향 없다
    te = _card()
    te["structural"] = {}
    r = _ready(te)
    assert r["status"] != "ready" and any("E" in m for m in r["needs_confirmation"])          # 열탄성은 구조 입력이 필요


def test_three_constraints_are_not_proof_of_stability():
    r = _ready(_card(), constraints_verified=False)
    assert r["status"] == "needs_confirmation" and any("엔진의 구속 검증" in m for m in r["needs_confirmation"]) and r["checks"]["rigid_body_verified"] is False
    card = _card()
    card["structural"]["constraints"] = [{"tag": "#12", "component": 0}, {"tag": "#13", "component": 0}, {"tag": "#14", "component": 0}]   # 서로 다른 3개지만 한 방향뿐
    r = _ready(card)
    assert r["status"] == "unsupported" and any("세 방향" in m for m in r["unsupported"])
    card = _card()
    card["structural"]["constraints"].append({"tag": "#12", "component": 0, "value": 1e-3, "unit": "m"})
    assert any("충돌" in m or "서로 다른 구속값" in m for m in _ready(card)["unsupported"])


def test_convection_zero_and_unspecified_faces_need_explicit_handling():
    card = _card()
    card["thermal"]["boundaries"][1]["h"] = 0
    r = _ready(card)
    assert r["status"] == "unsupported" and any("대류계수는 0보다 커야" in m for m in r["unsupported"])
    card = _card()
    card.pop("acknowledged_defaults")
    r = _ready(card)
    assert r["status"] == "needs_confirmation" and any("단열로 계산됨을 확인" in m for m in r["needs_confirmation"]) and any("단열" in m for m in r["summary"])


@pytest.mark.parametrize("mut", [
    lambda k: k["thermal"]["material"].update(k=_prop(-1, "W/mK")),
    lambda k: k["thermal"]["material"].update(k=_prop(float("nan"), "W/mK")),
    lambda k: k["structural"]["material"].update(E=_prop(0, "GPa")),
    lambda k: k["structural"]["material"].update(E=_prop(True, "GPa")),
    lambda k: k["structural"]["loads"].append({"kind": "traction", "tag": "#11", "vector": [1, 2]}),
    lambda k: k["structural"]["loads"].append({"kind": "traction", "tag": "#11", "vector": [1, float("inf"), 3]}),
    lambda k: k["structural"]["loads"].append({"kind": "traction", "tag": "#11", "vector": "abc"}),
    lambda k: k["structural"]["constraints"].append({"tag": "#12", "component": 7}),
    lambda k: k["structural"]["constraints"].append("x"),
    lambda k: k["thermal"]["boundaries"].append(5),
    lambda k: k["thermal"].update(boundaries="top"),
    lambda k: k.update(thermal=[1, 2]),
    lambda k: k.update(structural="x"),
    lambda k: k["structural"].update(loads={"kind": "traction"}),
])
def test_bad_nested_inputs_return_structured_errors_never_raise(mut):
    card = _card()
    mut(card)
    r = _ready(card)                                                                         # 예외 없이 판정과 필드별 오류
    assert r["status"] in ("unsupported", "needs_confirmation") and r["request"] is None and r["runnable"] is False
    assert r["errors"] or r["unsupported"] or r["needs_confirmation"]


def test_non_mapping_card_is_rejected_without_exception():
    for bad in (None, [], "x", 3):
        r = c.build_request(bad)
        assert r["status"] == "unsupported" and r["errors"][0]["code"] == "bad_input" and r["request"] is None


def test_analysis_must_be_declared():
    card = _card()
    card.pop("analysis")
    r = _ready(card)
    assert r["status"] == "unsupported" and any(e["field"] == "analysis" for e in r["errors"])


def test_unit_boundaries_huge_ints_and_overflow_after_conversion_give_field_errors_not_exceptions():
    from cont.service.cad_request import to_si, UnitError
    for bad in (10 ** 400, -10 ** 400, float("inf"), float("nan"), True, "1", None):
        with pytest.raises(UnitError):
            to_si("length", bad, "mm")                                                   # OverflowError 등 다른 예외로 새지 않는다
    with pytest.raises(UnitError):
        to_si("pressure", 1e308, "GPa")                                                  # 변환 뒤 무한대
    assert to_si("pressure", 210, "GPa") == 210e9
    card = _card()
    card["thermoelastic"] = card.get("thermoelastic") or {}
    out = c.build_request({**card, "analysis": "thermoelastic", "material": {"youngs_modulus": {"value": 10 ** 400, "unit": "Pa", "source": "s", "confirmed_by": "user"}}}, None)
    assert out["status"] in ("unsupported", "needs_confirmation") and out["request"] is None or out["status"] != "ready"

"""구멍 판 FEM(PC05): CAD 버전 연결·면 참조 경계 조건·평형·기준 비교·격자 수렴·표시 메시 매핑·근거 카드·범위 거절.
Gmsh와 scikit-fem이 필요하다. 전용 CI 작업(CONT_REQUIRE_GMSH=1)에서는 없으면 건너뛰지 않고 실패한다(건너뛴 실행은 인수 증거가 아니다).
허용 오차는 정하지 않았다: 아래 비교 폭은 '시험이 잡는 회귀 범위'이며 제품 합격 기준이 아니다."""
from __future__ import annotations

import math
import os

import numpy as np
import pytest

from cont.view.phys3d import cad, cadgmsh, cadjob, femplate as fp

_REQUIRED = os.environ.get("CONT_REQUIRE_GMSH") == "1"
pytestmark = [] if _REQUIRED else pytest.mark.skipif(not (fp.available() and cadgmsh.available()), reason="gmsh/scikit-fem 없음 — FEM 인수 불가")

DIMS = {"lx": 200.0, "ly": 100.0, "thickness": 4.0}
HOLE = {"d": 20.0, "x": 100.0, "y": 50.0}
P = 10000.0


def test_tools_available_when_required():
    if _REQUIRED:
        assert fp.available() and cadgmsh.available(), "CONT_REQUIRE_GMSH=1 인데 Gmsh 또는 scikit-fem을 쓸 수 없습니다"


@pytest.fixture(autouse=True)
def gmsh_engine(monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_CAD_ENGINE", "gmsh")
    cadjob._DESC.clear()


@pytest.fixture(scope="module")
def hole_plate():
    os.environ["CONT_PHYS3D_CAD_ENGINE"] = "gmsh"
    return cad.build("plate", DIMS, [HOLE])


@pytest.fixture(scope="module")
def solved(hole_plate):
    os.environ["CONT_PHYS3D_CAD_ENGINE"] = "gmsh"
    return fp.solve_plate(fp.tension_request(hole_plate, fp.default_candidate_material(), P, 10.0, 1.0, 15.0))


# ------------------------------------------------------------------ 평형·CAD 버전 연결·재료 표시
def test_equilibrium_and_cad_version_link(hole_plate, solved):
    r = solved
    eq = r["equilibrium"]
    assert r["cad_version"] == hole_plate.version and r["model"]["holes"] == [HOLE]
    assert eq["applied_N"][0] == pytest.approx(P, rel=1e-12)
    assert eq["reaction_N"][0] == pytest.approx(-P, rel=1e-9)
    assert eq["residual_rel"] < 1e-9 and eq["moment_residual_rel"] < 1e-9 and eq["free_dof_residual_rel"] < 1e-9
    assert eq["pin_reaction_max_rel"] < 1e-6                                   # 대칭이므로 강체 방지 점의 반력은 사실상 0
    assert r["mesh"]["inverted"] == 0 and r["mesh"]["volume_rel_diff"] < 1e-3   # 격자 부피가 CAD 부피와 같은 형상
    assert r["mesh"]["boundary_facets_by_ref"]["hole.1.wall"] > 0
    assert r["material"]["confirmed_by_user"] is False and "기본 후보" in r["material"]["source"]


def test_hole_changes_result_and_geometry_version(hole_plate, solved):
    plain = cad.build("plate", DIMS)
    assert plain.version != hole_plate.version
    r0 = fp.solve_plate(fp.tension_request(plain, fp.default_candidate_material(), P, 10.0, 10.0, 15.0))
    assert r0["cad_version"] == plain.version != solved["cad_version"]
    assert fp.end_face_mean_ux(solved) > fp.end_face_mean_ux(r0)               # 구멍이 있으면 같은 하중에서 더 늘어난다(강성 감소)


# ------------------------------------------------------------------ 기준 문제
def test_uniform_tension_no_hole_matches_analytic():
    plain = cad.build("plate", DIMS)
    mat = fp.PlateMaterial("시험 입력", 200000.0, 0.3, "사용자 확정(시험용)", True)
    r = fp.solve_plate(fp.tension_request(plain, mat, P, 12.0, 12.0, 15.0))
    ref = fp.uniform_tension_reference(plain, mat, P)
    assert fp.end_face_mean_ux(r) == pytest.approx(ref["end_ux_mm"], rel=1e-8)     # 선형 변위장은 2차 요소가 정확히 재현
    assert fp.band_mean_stress(r, (0, 0), 0.0, DIMS["lx"]) == pytest.approx(ref["sigma_xx_MPa"], rel=1e-8)
    assert fp.band_mean_stress(r, (1, 1), 0.0, DIMS["lx"]) == pytest.approx(0.0, abs=1e-6)
    assert r["equilibrium"]["residual_rel"] < 1e-9 and r["equilibrium"]["pin_reaction_max_rel"] < 1e-9
    assert r["material"]["confirmed_by_user"] is True


def test_no_hole_reference_not_used_for_hole_plate(hole_plate):
    with pytest.raises(fp.FemError, match="구멍이 있는 판"):
        fp.uniform_tension_reference(hole_plate, fp.default_candidate_material(), P)


def test_kt_reference_applicability_and_formula(hole_plate):
    ref = fp.hole_plate_reference(hole_plate, P)
    assert ref["applicable"] and ref["d_over_w"] == pytest.approx(0.2)
    assert ref["Kt_net"] == pytest.approx(3.0 - 3.14 * 0.2 + 3.667 * 0.04 - 1.527 * 0.008)
    assert ref["sigma_net_MPa"] == pytest.approx(P / ((100 - 20) * 4))
    off = cad.build("plate", DIMS, [{"d": 20.0, "x": 60.0, "y": 50.0}])           # 구멍이 중앙이 아님 → 기준식 조건 불일치
    assert fp.hole_plate_reference(off, P)["applicable"] is False
    short = cad.build("plate", {"lx": 120.0, "ly": 100.0, "thickness": 4.0}, [HOLE])
    assert "판 길이" in " ".join(fp.hole_plate_reference(short, P)["reasons"])
    two = cad.build("plate", DIMS, [HOLE, {"d": 6.0, "x": 40.0, "y": 20.0}])
    assert fp.hole_plate_reference(two, P)["applicable"] is False
    assert fp.kt_net_pilkey(0.0) == 3.0
    with pytest.raises(fp.FemError):
        fp.kt_net_pilkey(1.0)


def test_mesh_convergence_three_levels_and_reference_comparison(hole_plate):
    mat = fp.default_candidate_material()
    conv = fp.convergence_study(hole_plate, mat, P, 10.0, 2.0, levels=3, transition_mm=15.0, band=(150.0, 200.0))
    assert conv["cad_version"] == hole_plate.version and len(conv["rows"]) == 3
    tets = [r["tets"] for r in conv["rows"]]
    assert tets[0] < tets[1] < tets[2]
    for r in conv["rows"]:
        assert r["force_residual_rel"] < 1e-9 and r["moment_residual_rel"] < 1e-9
    q = conv["quantities"]
    # 수렴하는 양: 끝면 신장(단조, 변화 감소), 먼 영역 σxx(공칭 균일 인장), 구멍 벽 후프 응력(회귀, 단조 증가하며 변화량 감소)
    u = q["end_ux_mm"]["values"]
    assert abs(u[2] - u[1]) < abs(u[1] - u[0]) and q["end_ux_mm"]["last_change_rel"] < 1e-3
    for v in q["far_sigma_xx_MPa"]["values"]:
        assert v == pytest.approx(P / (100.0 * 4.0), rel=1e-3)
    gm = q["global_sigma_xx_MPa"]["values"]
    exact = P * DIMS["lx"] / hole_plate.expected_volume                               # 평형 항등식: ∫σxx dV = P·L (격자 체적 기준 오차는 세분화로 줄어든다)
    assert abs(gm[2] - exact) < abs(gm[0] - exact) and gm[2] == pytest.approx(exact, rel=1e-3)
    h = q["hoop_90_MPa"]
    v = h["values"]
    assert h["monotone"] and v[0] < v[1] < v[2] and abs(v[2] - v[1]) < abs(v[1] - v[0])
    assert 1.0 < h["observed_order"] < 3.0
    ref = fp.hole_plate_reference(hole_plate, P)
    # 시험이 잡는 범위(합격 기준 아님): 마지막 단계는 기준식에서 3% 이내, 단계가 갈수록 기준식에 가까워진다
    assert abs(v[2] - ref["sigma_max_ref_MPa"]) / ref["sigma_max_ref_MPa"] < 0.03
    assert abs(v[2] - ref["sigma_max_ref_MPa"]) < abs(v[0] - ref["sigma_max_ref_MPa"])
    summ = fp.verification_summary(conv, ref)
    assert summ["levels"] == 3 and "허용" not in summ["summary"] and "Kt" in summ["summary"]


def test_convergence_requires_three_levels(hole_plate):
    with pytest.raises(fp.FemError, match="3단계"):
        fp.convergence_study(hole_plate, fp.default_candidate_material(), P, 10.0, 2.0, levels=2)


# ------------------------------------------------------------------ 면 참조·재생성
def test_bind_unknown_ref_rejected(hole_plate):
    with pytest.raises(fp.FemRefError, match="hole.3.wall"):
        fp.bind_refs(hole_plate, ["edge.x0", "hole.3.wall"])
    assert set(fp.face_refs(hole_plate)) == {"top", "bottom", "edge.x0", "edge.x1", "edge.y0", "edge.y1", "hole.1.wall"}


def test_refs_follow_cad_regeneration(hole_plate):
    refs = ["edge.x0", "edge.x1", "hole.1.wall"]
    b = fp.bind_refs(hole_plate, refs)
    m2 = cad.edit_dimension(hole_plate, "lx", 240.0)                                   # 치수 수정 → 이력 재생
    m3 = cad.edit_hole(m2, 1, d=24.0, x=110.0)
    rb = fp.rebind_refs(b, hole_plate, m3)
    assert rb["chained"] and not rb["lost"] and m3.version != hole_plate.version
    assert {x["new"] for x in rb["resolved"]} == set(refs)
    note = next(x["note"] for x in rb["resolved"] if x["old"] == "hole.1.wall")
    assert "20→24" in note and "(100,50)→(110,50)" in note                              # 같은 구멍으로 '무엇이 바뀌었는지'까지 안내
    # 새 형상에서 같은 참조로 다시 계산: 결과는 새 CAD 버전에 연결되고 하중·구속이 새 면에 걸린다
    req = fp.tension_request(m3, fp.default_candidate_material(), P, 12.0, 2.0, 15.0)
    r = fp.solve_plate(req)
    assert r["cad_version"] == m3.version and r["model"]["holes"][0]["d"] == 24.0 and r["model"]["dims"]["lx"] == 240.0
    assert r["mesh"]["boundary_facets_by_ref"]["edge.x1"] > 0 and r["equilibrium"]["residual_rel"] < 1e-9


def test_lost_refs_are_reported_not_silently_reattached(hole_plate):
    b = fp.bind_refs(hole_plate, ["hole.1.wall", "edge.x0"])
    unrelated = cad.build("plate", DIMS, [{"d": 8.0, "x": 40.0, "y": 30.0}])         # 같은 번호의 구멍이 있지만 이력이 이어지지 않는 다른 형상
    rb = fp.rebind_refs(b, hole_plate, unrelated)
    assert not rb["chained"] and [x["ref"] for x in rb["lost"]] == ["hole.1.wall"]
    assert "다시 선택" in rb["lost"][0]["reason"] and [x["old"] for x in rb["resolved"]] == ["edge.x0"]
    # 번호가 같아도 풀이에 쓰면 거절하지 않지만, 없는 번호는 풀이가 거절한다
    req = fp.tension_request(hole_plate, fp.default_candidate_material(), P, 12.0, 3.0, 15.0)
    req.loads[0]["ref"] = "hole.2.wall"
    with pytest.raises(fp.FemRefError, match="hole.2.wall"):
        fp.solve_plate(req)


def test_hole_wall_load_and_supports_on_face_refs(hole_plate):
    """구멍 벽 면 참조에 하중(-x 방향 합력)을 걸고 x0 끝면을 고정: 평형과 반력이 맞는다."""
    mat = fp.default_candidate_material()
    req = fp.tension_request(hole_plate, mat, P, 12.0, 2.0, 15.0)
    req.loads = [{"name": "구멍 벽 당김", "ref": "hole.1.wall", "force_n": (-2000.0, 0.0, 0.0)}]
    r = fp.solve_plate(req)
    assert r["equilibrium"]["applied_N"][0] == pytest.approx(-2000.0, rel=1e-12)
    assert r["equilibrium"]["reaction_N"][0] == pytest.approx(2000.0, rel=1e-8)
    assert r["equilibrium"]["moment_residual_rel"] < 1e-9


# ------------------------------------------------------------------ 표시 메시 매핑
def test_display_mapping_same_version(hole_plate, solved):
    tess = cad.tessellate(hole_plate)
    mp = fp.map_to_display(solved, tess)
    assert mp["version"] == tess["version"] == solved["cad_version"]
    assert [f["id"] for f in mp["faces"]] == [f["id"] for f in tess["faces"]]
    for f, tf in zip(mp["faces"], tess["faces"]):
        n = len(tf["pos"]) // 3
        assert len(f["u"]) == 3 * n and len(f["vm"]) == n and len(f["p1"]) == n and f["ref"] == tf["ref"]
    assert mp["max_nearest_node_distance_mm"] < 8.0                                    # 가장 거친 면(먼 곳)의 격자 크기 안
    wall = next(f for f in mp["faces"] if f["ref"] == "hole.1.wall")
    assert max(wall["dist"]) < 1.5 and max(wall["vm"]) > 2.0 * P / (100.0 * 4.0)         # 구멍 벽에서 공칭의 2배 넘는 응력(집중)이 표시 메시에 실린다
    end = next(f for f in mp["faces"] if f["ref"] == "edge.x1")
    ux_view = np.array(end["u"]).reshape(-1, 3)[:, 0]                                  # 화면 X=CAD x
    assert ux_view.mean() == pytest.approx(fp.end_face_mean_ux(solved), rel=5e-3)     # 정점 단순 평균(면적 가중 아님)이라 같은 정의는 아님


def test_display_mapping_rejects_other_version(hole_plate, solved):
    other = cad.edit_hole(hole_plate, 1, d=14.0)
    with pytest.raises(fp.FemError, match="형상 버전"):
        fp.map_to_display(solved, cad.tessellate(other))


# ------------------------------------------------------------------ 근거 카드·상태
def test_evidence_card_structure_and_states(hole_plate, solved):
    card = fp.evidence_card(solved)
    assert set(card) >= {"result", "conditions", "method", "check", "detail", "status"}
    st = card["status"]
    assert list(st) == ["형상 생성", "해석 지원", "계산 성공", "정확도 검증", "현실 검증"]
    assert st["정확도 검증"].startswith("미검증") and st["현실 검증"].startswith("미수행")
    assert "기본 후보(확인 안 됨)" in card["conditions"] and "확인되지 않았습니다" in card["check"]
    assert card["detail"]["cad_version"] == hole_plate.version and any("비선형" in x or "선형 탄성" in x for x in card["detail"]["limits"])
    txt = repr(card)
    assert "가짜" not in txt and "fake" not in txt.lower() and "dummy" not in txt.lower()
    conv = {"cad_version": hole_plate.version, "rows": [1, 2, 3], "quantities": {"hoop_90_MPa": {"values": [1.0, 2.0, 3.0]}, "end_ux_mm": {"last_change_rel": 1e-5}}}
    ref = fp.hole_plate_reference(hole_plate, P)
    card2 = fp.evidence_card(solved, fp.verification_summary(conv, ref))
    assert "3단계" in card2["status"]["정확도 검증"] and "합격 판정이 아님" in card2["status"]["정확도 검증"]
    assert card2["status"]["현실 검증"].startswith("미수행")
    confirmed = fp.PlateMaterial("시험", 200000.0, 0.3, "사용자 확정(시험용)", True)
    r2 = fp.solve_plate(fp.tension_request(hole_plate, confirmed, P, 12.0, 3.0, 15.0))
    c3 = fp.evidence_card(r2)
    assert "사용자 확정" in c3["conditions"] and "확인되지 않았습니다" not in c3["check"]


# ------------------------------------------------------------------ 거절
@pytest.mark.parametrize("opt,word", [({"nonlinear": True}, "비선형"), ({"large_deformation": True}, "큰 변형"), ({"anisotropic": True}, "이방성"),
                                      ({"contact": True}, "접촉"), ({"dynamic": True}, "동적"), ({"analysis": "buckling"}, "buckling")])
def test_out_of_scope_rejected_with_reason(hole_plate, opt, word):
    req = fp.tension_request(hole_plate, fp.default_candidate_material(), P)
    req.options = opt
    with pytest.raises(fp.FemScopeError, match=word) as ei:
        fp.solve_plate(req)
    assert ei.value.reasons


def test_features_and_beam_rejected(hole_plate):
    fillet = cad.add_feature(hole_plate, {"op": "fillet", "edges": ["vert.x0y0"], "r": 4})
    with pytest.raises(fp.FemScopeError, match="필렛"):
        fp.solve_plate(fp.tension_request(fillet, fp.default_candidate_material(), P))
    beam = cad.build("beam", {"length": 100.0, "width": 10.0, "depth": 10.0})
    with pytest.raises(fp.FemScopeError, match="beam"):
        fp.check_scope(beam)


def test_invalid_inputs_rejected(hole_plate):
    mat = fp.default_candidate_material()
    for e, nu, msg in ((0.0, 0.3, "탄성계수"), (float("nan"), 0.3, "탄성계수"), (200000.0, 0.5, "푸아송")):
        req = fp.tension_request(hole_plate, fp.PlateMaterial("범위 밖", e, nu, "시험"), P)
        with pytest.raises(fp.FemError, match=msg):
            fp.solve_plate(req)
    req = fp.tension_request(hole_plate, mat, 0.0)
    with pytest.raises(fp.FemError, match="하중"):
        fp.solve_plate(req)
    req = fp.tension_request(hole_plate, mat, P)
    req.pins = []
    req.supports = []
    with pytest.raises(fp.FemError, match="지지"):
        fp.solve_plate(req)
    with pytest.raises(fp.FemError, match="격자 크기"):
        fp.mesh_plate(hole_plate, [], -1.0, 1.0, 10.0)


def test_under_constrained_rejected(hole_plate):
    req = fp.tension_request(hole_plate, fp.default_candidate_material(), P, 12.0, 3.0, 15.0)
    req.pins = []                                                                       # 끝면 ux만 고정: 회전·횡이동이 남는다
    with pytest.raises(fp.FemError, match="구속이 부족"):
        fp.solve_plate(req)


def test_pin_outside_geometry_rejected(hole_plate):
    req = fp.tension_request(hole_plate, fp.default_candidate_material(), P, 12.0, 3.0, 15.0)
    req.pins[0]["at"] = (500.0, 500.0, 500.0)                                           # 형상 밖 점은 격자 절점이 되지 못한다
    with pytest.raises(fp.FemError, match="절점"):
        fp.solve_plate(req)


# ------------------------------------------------------------------ 대화 명령 연결(조건 묶음 서비스 경유)
_HEAT = {"kind": "heat", "params": {"lx": 200, "ly": 100, "thickness": 4, "t_init": 200, "t_edge": 20, "duration": 60, "nx": 31, "material": "steel"}, "holes": [HOLE]}


def _chat_version():
    # 대화 경로의 형상 버전은 화면 JSON 표기(정수값 실수 → 정수)로 정규화한 값이다(fem_store.canon). 실수 표기로 만든 fixture 버전과 해시가 다르다.
    from cont.view.phys3d import fem_store
    return fem_store.plate_model(_HEAT["params"], [HOLE], []).version


def _no_solve(monkeypatch):
    called = []
    monkeypatch.setattr(fp, "solve_plate", lambda *a, **k: called.append(1))
    return called


def test_chat_unsupported_features_rejected_and_lifetime_questions_unchanged(hole_plate):
    from cont.view.phys3d import chat
    state = {**_HEAT, "features": [{"op": "fillet", "edges": ["vert.x0y0"], "r": 4}]}
    out = chat.handle("응력 해석해줘", state)
    assert out["ok"] and "하지 않았습니다" in out["reply"] and out["ui"]["fem"]["ok"] is False and "필렛" in out["ui"]["fem"]["reason"]
    out2 = chat.handle("피로 수명과 응력은?", {**state, "features": []})
    assert "fem" not in out2["ui"]                                                   # 수명·피로는 여전히 미지원 안내


def test_chat_without_load_asks_and_never_computes(monkeypatch):
    from cont.view.phys3d import chat
    called = _no_solve(monkeypatch)
    for text in ("구멍 판 응력 해석해줘", "구멍 판 응력 해석해줘 제안 조건으로 탐색 계산"):          # 탐색 계산을 골라도 하중은 기본값으로 대신하지 않는다
        out = chat.handle(text, _HEAT)
        card = out["ui"]["fem"]
        assert card["ok"] is False and "하중" in card["reason"] and card["proposed_conditions"]["confirmed_by_user"] is False
        assert "1000" not in out["reply"] and "하중 값을 알려" in out["reply"] and "edge.x1" in out["reply"]
    assert not called


def test_chat_zero_negative_nonfinite_load_refused(monkeypatch):
    from cont.view.phys3d import chat
    called = _no_solve(monkeypatch)
    for text in ("구멍 판 응력 해석해줘 0 N 탐색 계산", "구멍 판 응력 해석해줘 0kN", "구멍 판 응력 해석해줘 -500 N 탐색 계산"):
        out = chat.handle(text, _HEAT)
        assert out["ui"]["fem"]["ok"] is False and "1000" not in out["reply"]
    assert "0 N" in chat.handle("구멍 판 응력 해석해줘 0 N", _HEAT)["reply"]
    for f in (float("nan"), float("inf")):
        r = chat._fem_hole_plate(_HEAT["params"], {}, [dict(HOLE)], [], {"force_n": f}, "구멍 판 응력", {})
        assert r["card"]["ok"] is False
    assert not called


def test_chat_rules_keep_none_zero_and_modes():
    from cont.view.phys3d import chat
    assert chat.rules_parse("구멍 판 응력 해석해줘", _HEAT)[0]["force_n"] is None
    assert chat.rules_parse("구멍 판 응력 해석해줘 0 N", _HEAT)[0]["force_n"] == 0.0
    assert chat.rules_parse("구멍 판 응력 해석해줘 2.5kN", _HEAT)[0]["force_n"] == 2500.0
    assert chat.rules_parse("구멍 판 응력 2kN 제안 조건으로 탐색 계산", _HEAT)[0]["mode"] == "exploratory"
    assert chat.rules_parse("구멍 판 응력 2kN 조건 확정 후 계산", _HEAT)[0]["mode"] == "confirmed"
    assert "mode" not in chat.rules_parse("구멍 판 응력 해석해줘 5kN", _HEAT)[0]


def test_chat_load_given_but_no_mode_asks_to_choose_without_computing(monkeypatch):
    from cont.view.phys3d import chat
    called = _no_solve(monkeypatch)
    out = chat.handle("구멍 판 응력을 계산해줘 5kN", _HEAT)
    assert not called and out["ui"]["fem"]["reason"] == "계산 방식 미선택"
    assert "조건 확정 후 계산" in out["reply"] and "탐색 계산" in out["reply"]
    assert out["ui"]["fem_state"]["fem_pending"]["cad_version"]                          # 제시한 제안은 형상 버전과 함께 보관


def test_chat_exploratory_run_keeps_assumptions_and_state(hole_plate):
    import json
    from cont.view.phys3d import chat, session
    out = chat.handle("구멍 판 응력을 계산해줘 5kN 제안 조건으로 탐색 계산", _HEAT)
    json.dumps(out, ensure_ascii=False)
    card = out["ui"]["fem"]
    assert card["calc_mode"] == "exploratory" and card["result"].startswith("[탐색 계산]") and "탐색 계산 성공" in card["status"]["계산 성공"]
    keys = {a["key"] for a in card["assumptions"]}
    assert {"load_direction", "load_face", "support_face", "material", "mesh"} <= keys and "load_value" not in keys
    assert card["detail"]["cad_version"] == _chat_version() and card["detail"]["input_basis"]["confirmed_by_user"] is False
    assert card["detail"]["loads"][0]["force_n"][0] == 5000.0 and "탐색 계산" in out["reply"] and "확정 조건 계산이 아닙니다" in out["reply"]
    # 세션 저장 데이터에 계산 방식과 가정이 남는다(복원해도 '탐색 계산' 유지)
    rec = card["session_record"]
    sid = session.save({"kind": "heat", "params": _HEAT["params"], "holes": [HOLE], "fem_record": rec})["id"]
    back = session.load(sid)["state"]["fem_record"]
    assert back["calc_mode"] == "exploratory" and back["assumptions"] and back["cad_version"] == _chat_version()
    # 탐색 계산에서 확정된 것은 하중뿐이라 저장된 확정 입력에도 나머지는 없다(탐색 결과가 확정으로 승격되지 않는다)
    assert set(out["ui"]["fem_state"]["fem_saved"]["conditions"]) == {"load_value"}


def test_chat_confirm_then_compute_then_reuse_and_halve(hole_plate):
    from cont.view.phys3d import chat
    t1 = chat.handle("구멍 판 응력 해석 6kN 조건 확정 후 계산", _HEAT)
    assert t1["ui"]["fem"]["ok"] is False and t1["ui"]["fem"]["reason"] == "확정되지 않은 조건"
    st = {**_HEAT, **t1["ui"]["fem_state"]}
    t2 = chat.handle("이대로 확정", st)
    card = t2["ui"]["fem"]
    assert card["calc_mode"] == "confirmed" and card["assumptions"] == [] and "탐색" not in card["status"]["계산 성공"].split("성공")[0]
    assert card["detail"]["loads"][0]["force_n"][0] == 6000.0
    saved = t2["ui"]["fem_state"]["fem_saved"]
    assert saved["cad_version"] == _chat_version() and saved["conditions"]["load_value"] == 6000.0
    st2 = {**_HEAT, **t2["ui"]["fem_state"]}
    t3 = chat.handle("구멍 판 응력 계산해줘", st2)                                       # 같은 대상·버전의 저장 조건 사용, 묻지 않음
    assert t3["ui"]["fem"]["calc_mode"] == "confirmed" and t3["ui"]["fem"]["detail"]["loads"][0]["force_n"][0] == 6000.0
    t4 = chat.handle("구멍 판 응력 하중을 반으로 줄여줘", st2)                           # 선택 대상의 확정 하중 기준
    assert t4["ui"]["fem"]["detail"]["loads"][0]["force_n"][0] == 3000.0
    assert t4["ui"]["fem_state"]["fem_saved"]["conditions"]["load_value"] == 3000.0
    changed = {**st2, "holes": [{**HOLE, "d": 24.0}]}                                  # 형상이 바뀌면 이전 확정은 적용하지 않고 하중을 다시 묻는다
    t5 = chat.handle("구멍 판 응력 계산해줘", changed)
    assert t5["ui"]["fem"]["ok"] is False and "하중" in t5["ui"]["fem"]["reason"] and "자동 적용하지 않았습니다" in t5["reply"]

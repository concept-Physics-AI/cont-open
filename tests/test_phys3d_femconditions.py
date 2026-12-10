"""구멍 판 FEM 조건 묶음 서비스(fem_conditions): 출처 구분·LLM 숫자 근거·두 계산 경로·입력 규칙·형상 변경 후 확정 무효화.
계산(Gmsh·scikit-fem)은 하지 않는 검증 시험이라 도구 없이도 돈다."""
from __future__ import annotations

import math
import os

import pytest

from cont.view.phys3d import cad, fem_conditions as fc, femplate as fp

REFS = ["top", "bottom", "edge.x0", "edge.x1", "edge.y0", "edge.y1", "hole.1.wall"]
T1 = {"shape_id": "plate", "cad_version": "v1aaaaaaaaaa", "refs": REFS}
T2 = {"shape_id": "plate", "cad_version": "v2bbbbbbbbbb", "refs": REFS}
MAT = {"name": "steel 자료값", "E_MPa": 200000.0, "nu": 0.3, "source": "자료"}


def r(**kw):
    return fc.resolve_conditions(target=kw.pop("target", T1), **kw)


def test_text_load_units_and_evidence():
    assert fc.parse_loads_from_text("5kN 걸어줘") == [5000.0]
    assert fc.parse_loads_from_text("하중 2,500 N") == [2500.0]
    assert fc.parse_loads_from_text("0 N") == [0.0] and fc.parse_loads_from_text("하중 없음") == []
    x = r(user_text="응력 해석 5 kN", mode="exploratory", material_data=MAT)
    c = x["conditions"]["load_value"]
    assert c["value"] == 5000.0 and c["source"] == "user_now" and "원문" in c["evidence"] and x["status"] == "ready_exploratory"
    x = r(user_input={"load": {"value": 3, "unit": "kN"}}, mode="exploratory")
    assert x["conditions"]["load_value"]["value"] == 3000.0 and x["conditions"]["load_value"]["source"] == "user_now"
    bad = r(user_input={"load": {"value": 3, "unit": "lbf"}}, mode="exploratory")
    assert bad["status"] == "rejected" and "단위" in bad["rejections"][0]


def test_missing_load_asks_and_never_defaults():
    for mode in (None, "confirmed", "exploratory"):
        x = r(mode=mode, user_text="응력 해석해줘")
        assert x["status"] == "needs_input" and "load_value" not in x["conditions"] and "하중 값" in x["questions"][0]


@pytest.mark.parametrize("val", [0.0, -5.0, float("nan"), float("inf"), -float("inf")])
def test_invalid_loads_rejected(val):
    x = r(user_input={"load": {"value": val, "unit": "N"}}, mode="exploratory")
    assert x["status"] == "rejected" and "load_value" not in x["conditions"]


def test_zero_in_text_rejected_not_skipped():
    x = r(user_text="응력 해석 0 N", mode="exploratory")
    assert x["status"] == "rejected" and "0 N" in x["rejections"][0]
    x = r(user_text="응력 해석 3 N 그리고 5 N", mode="exploratory")
    assert x["status"] == "rejected" and "여러 개" in x["rejections"][0]


def test_llm_numbers_need_user_text_or_saved_confirmed():
    llm = {"load": {"value": 7000.0, "unit": "N"}}
    x = r(user_text="응력 해석해줘", llm_input=llm, mode="exploratory")
    assert x["status"] == "needs_input" and x["conditions"]["load_value_llm_rejected"]["source"] == "unconfirmed" and "사용하지 않았습니다" in x["notes"][0]
    x = r(user_text="응력 해석 7 kN", llm_input=llm, mode="exploratory")
    assert x["conditions"]["load_value"]["value"] == 7000.0 and x["conditions"]["load_value"]["source"] == "user_now"
    x = r(user_text="응력 해석", llm_input=llm, mode="exploratory", saved={"shape_id": "plate", "cad_version": "v1aaaaaaaaaa", "conditions": {"load_value": 7000.0}})
    assert x["conditions"]["load_value"]["source"] == "saved_confirmed"
    x = r(user_text="응력 해석", llm_input={"load": {"value": 9000.0, "unit": "N"}}, mode="exploratory", saved={"shape_id": "plate", "cad_version": "v1aaaaaaaaaa", "conditions": {"load_value": 7000.0}})
    assert x["conditions"]["load_value"]["source"] == "saved_confirmed" and x["conditions"]["load_value"]["value"] == 7000.0   # 근거 없는 LLM 숫자가 확정값을 덮지 못한다
    assert x["conditions"]["load_value_llm_rejected"]["value"] == 9000.0


def test_two_paths_and_mode_choice():
    base = dict(user_text="응력 해석 5 kN", material_data=MAT)
    x = r(**base)
    assert x["status"] == "needs_mode_choice" and "조건 확정 후 계산" in x["questions"][0] and "탐색 계산" in x["questions"][0]
    assert {a["key"] for a in x["assumptions"]} >= {"load_direction", "load_face", "support_face", "material", "mesh"}
    e = r(mode="exploratory", **base)
    assert e["status"] == "ready_exploratory" and e["assumptions"] and all(a["source"] in ("system_proposal", "material_data") for a in e["assumptions"])
    c = r(mode="confirmed", **base)
    assert c["status"] == "needs_input" and "확정되지 않은 조건" in c["questions"][0]
    # 제시된 제안을 같은 버전에서 확정하면 확정 경로가 열린다
    ok = r(mode="confirmed", confirm=True, pending=c["proposal"], **base)
    assert ok["status"] == "ready_confirmed" and ok["conditions"]["material"]["source"] == "user_now"
    only = r(mode="confirmed", confirm=["load_face"], pending=c["proposal"], **base)
    assert only["status"] == "needs_input" and only["conditions"]["load_face"]["confirmed"] is True and only["conditions"]["support_face"]["confirmed"] is False
    assert r(mode="bogus", **base)["status"] == "rejected"


def test_everything_confirmed_by_user_needs_no_mode():
    x = r(user_input={"load": {"value": 5, "unit": "kN"}, "direction": "+x", "load_face": "edge.x1", "support_face": "edge.x0", "material": {"name": "S45C", "E_MPa": 205000, "nu": 0.29, "source": "사용자 입력"},
                      "mesh": {"far_size_mm": 10.0, "hole_size_mm": 1.0, "transition_mm": 20.0}, "objective": "후프 응력"})
    assert x["status"] == "needs_mode_choice"                                      # 분포·강체 방지·구속 자유도·목적 외 제안은 아직 사용자 확정이 아니다
    assert {a["key"] for a in x["assumptions"]} == {"load_distribution", "rigid_body", "support_fix"}
    x = r(user_input={"load": {"value": 5, "unit": "kN"}, "direction": "+x", "load_face": "edge.x1", "support_face": "edge.x0", "material": {"name": "S45C", "E_MPa": 205000, "nu": 0.29, "source": "사용자 입력"}, "mesh": {"far_size_mm": 10.0, "hole_size_mm": 1.0, "transition_mm": 20.0},
                      "objective": "후프 응력"}, pending=x["proposal"], confirm=True, mode="confirmed")
    assert x["status"] == "ready_confirmed" and x["mode"] == "confirmed"
    assert x["conditions"]["material"]["confirmed"] and x["conditions"]["mesh"]["value"]["hole_size_mm"] == 1.0


def test_unsupported_direction_face_material_mesh_rejected():
    for key, val in (("direction", "-x"), ("load_face", "edge.y1"), ("support_face", "top")):
        x = r(user_input={"load": {"value": 1, "unit": "kN"}, key: val}, mode="exploratory")
        assert x["status"] == "rejected" and "지원하지 않습니다" in x["rejections"][0], key
    x = r(user_input={"load": {"value": 1, "unit": "kN"}, "material": {"name": "x", "E_MPa": -1, "nu": 0.3}}, mode="exploratory")
    assert x["status"] == "rejected" and "탄성계수" in x["rejections"][0]
    x = r(user_input={"load": {"value": 1, "unit": "kN"}, "material": {"name": "x", "E_MPa": 2e5, "nu": 0.5}}, mode="exploratory")
    assert x["status"] == "rejected" and "푸아송" in x["rejections"][0]
    x = r(user_input={"load": {"value": 1, "unit": "kN"}, "mesh": {"hole_size_mm": 0.0}}, mode="exploratory")
    assert x["status"] == "rejected" and "격자" in x["rejections"][0]


def test_halve_uses_selected_targets_confirmed_load_only():
    saved = {"shape_id": "plate", "cad_version": "v1aaaaaaaaaa", "conditions": {"load_value": 8000.0}}
    x = r(user_text="하중을 반으로 줄여줘", scale={"factor": 0.5}, saved=saved, mode="exploratory")
    c = x["conditions"]["load_value"]
    assert c["value"] == 4000.0 and c["source"] == "user_now" and "8000" in c["evidence"]
    x = r(user_text="하중을 반으로 줄여줘", scale={"factor": 0.5}, mode="exploratory")                    # 확정 하중이 없으면 추정하지 않고 묻는다
    assert x["status"] == "needs_input" and "확정 하중이 선택한 대상에 없습니다" in x["questions"][0]
    other = {"shape_id": "plate", "cad_version": "v9other", "conditions": {"load_value": 8000.0}}          # 다른 버전의 확정 하중은 기준이 될 수 없다
    x = r(user_text="하중을 반으로 줄여줘", scale={"factor": 0.5}, saved=other, mode="exploratory")
    assert x["status"] == "needs_input" and "load_value" not in x["conditions"]


def test_compute_again_uses_saved_and_asks_only_missing():
    saved = {"shape_id": "plate", "cad_version": "v1aaaaaaaaaa", "conditions": {"load_value": 5000.0, "load_direction": "+x", "load_face": "edge.x1", "support_face": "edge.x0",
                                                                               "material": {"name": "S45C", "E_MPa": 205000.0, "nu": 0.29, "unit": "", "origin": "사용자"}, "objective": "후프 응력"}}
    x = r(user_text="계산해줘", saved=saved)
    assert x["conditions"]["load_value"]["source"] == "saved_confirmed" and x["conditions"]["material"]["source"] == "saved_confirmed"
    assert x["status"] == "needs_mode_choice" and {a["key"] for a in x["assumptions"]} <= {"load_distribution", "rigid_body", "support_fix", "mesh"}     # 모자란 것(제안 항목)만 남는다
    x = r(user_text="계산해줘", saved={**saved, "conditions": {k: v for k, v in saved["conditions"].items() if k != "load_value"}})
    assert x["status"] == "needs_input"                                                                          # 하중이 저장돼 있지 않으면 묻는다


def test_geometry_change_invalidates_saved_and_pending():
    saved = {"shape_id": "plate", "cad_version": "v1aaaaaaaaaa", "conditions": {"load_value": 5000.0, "load_face": "edge.x1"}}
    x = r(target=T2, user_text="계산해줘", saved=saved, mode="exploratory")
    assert x["status"] == "needs_input" and "load_value" not in x["conditions"] and "자동 적용하지 않았습니다" in x["notes"][0] and x["stale_saved"]["cad_version"] == "v1aaaaaaaaaa"
    prop = r(user_text="응력 5 kN", material_data=MAT)["proposal"]
    x = r(target=T2, user_text="이대로 확정 5 kN", confirm=True, pending=prop, mode="confirmed", material_data=MAT)
    assert x["status"] == "needs_input" and "형상이 바뀌었습니다" in " ".join(x["notes"])             # 제시 뒤 형상이 바뀌면 이전 확정은 적용하지 않는다
    assert all(not c["confirmed"] for k, c in x["conditions"].items() if k in ("load_face", "support_face", "material"))
    x = r(user_text="이대로 확정", confirm=True, mode="confirmed")
    assert "확정할 제안 조건이 없습니다" in " ".join(x["notes"])


def test_vanished_face_asks_reselect_not_nearest_face():
    gone = {**T2, "refs": [r_ for r_ in REFS if r_ != "edge.x1"]}
    saved = {"shape_id": "plate", "cad_version": "v1aaaaaaaaaa", "conditions": {"load_value": 5000.0, "load_face": "edge.x1"}}
    x = r(target=gone, user_text="계산해줘 5 kN", saved=saved, mode="exploratory")
    assert x["status"] == "reselect" and x["reselect"][0]["ref"] == "edge.x1" and "가까운 면으로 옮기지 않았으니" in x["reselect"][0]["reason"]
    x = r(target=gone, user_input={"load": {"value": 1, "unit": "kN"}, "load_face": "edge.x1"}, mode="exploratory")      # 지금 지정한 면이 사라졌을 때도 같다
    assert x["status"] == "reselect" and "load_face" in x["reselect"][0]["key"]


def test_plate_request_requires_same_cad_version_and_carries_sources(monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_CAD_ENGINE", "gmsh")
    dims = {"lx": 200.0, "ly": 100.0, "thickness": 4.0}
    model = cad.CadModel("plate", dims, [{"d": 20.0, "x": 100.0, "y": 50.0}], [], None, [])
    t = {"shape_id": "plate", "cad_version": model.version, "refs": fp.face_refs(model)}
    x = fc.resolve_conditions(target=t, user_text="응력 5 kN", mode="exploratory", material_data=MAT)
    req = fc.to_plate_request(x, model)
    assert req.loads[0]["force_n"][0] == 5000.0 and req.material.confirmed is False and any("load_value=현재 사용자 입력" in n for n in req.notes)
    other = cad.CadModel("plate", dims, [{"d": 24.0, "x": 100.0, "y": 50.0}], [], None, [])
    with pytest.raises(fp.FemError, match="형상 버전"):
        fc.to_plate_request(x, other)
    nr = fc.resolve_conditions(target=t, user_text="응력", mode="exploratory")
    with pytest.raises(fp.FemError, match="계산 가능 상태가 아닙니다"):
        fc.to_plate_request(nr, model)
    assert "[현재 사용자 입력]" in fc.describe(x) and "※확정 필요" in fc.describe(x)


# ------------------------------------------------------------------ 사전 기재 판정 기준(다른 d/W 비교) — 합성 입력으로 판정 로직만 검증한다
def _conv(hoops, ux=(1.0, 1.0000001, 1.0000002), res=1e-14, gm_factor=1.0):
    model = cad.CadModel("plate", {"lx": 200.0, "ly": 100.0, "thickness": 4.0}, [{"d": 10.0, "x": 100.0, "y": 50.0}], [], None, [])
    P = 10000.0
    V = model.expected_volume
    d1, d2 = hoops[-2] - hoops[-3], hoops[-1] - hoops[-2]
    mono = d1 * d2 > 0 and abs(d2) < abs(d1)
    order = math.log(abs(d1) / abs(d2)) / math.log(2) if mono else None
    rows = [{"force_residual_rel": res, "moment_residual_rel": res, "volume_rel_diff": 0.0} for _ in hoops]
    gm = P * 200.0 / V * gm_factor
    conv = {"rows": rows, "quantities": {"end_ux_mm": {"last_change_rel": abs(ux[-1] - ux[-2]) / ux[-1], "values": list(ux)},
                                         "hoop_90_MPa": {"values": list(hoops), "monotone": bool(mono), "observed_order": order, "last_change_rel": abs(hoops[-1] - hoops[-2]) / hoops[-1]},
                                         "global_sigma_xx_MPa": {"values": [gm, gm, gm]}}}
    return conv, model, P


def test_prereg_criteria_are_fixed_constants():
    c = fp.PREREG_CRITERIA
    assert c["M1_equilibrium_max"] == 1e-9 and c["M2_end_ux_last_change_max"] == 1e-3 and c["M3_hoop_last_change_max"] == 2e-2
    assert tuple(c["M3_order_range"]) == (0.8, 3.0) and c["M5_global_identity_max"] == 1e-3 and c["M6_reference_investigate_above"] == 5e-2


def test_prereg_evaluation_pass_and_each_failure_mode():
    conv, model, P = _conv([70.0, 76.0, 78.0, 78.6])
    ref = fp.hole_plate_reference(model, P)
    ok = fp.evaluate_prereg(conv, ref, model, P)
    assert ok["judged_all_pass"] and ok["M6_reference"]["judged"] is False and ok["M6_reference"]["label"] == "보조 비교값·원문 미대조"
    assert ok["M6_reference"]["dev_net_rel"] == pytest.approx(78.6 / ref["sigma_max_ref_MPa"] - 1)
    assert ok["M6_reference"]["ref_if_gross_definition_MPa"] == pytest.approx(ref["Kt_net"] * ref["sigma_gross_MPa"])
    bad, _, _ = _conv([70.0, 76.0, 78.0, 78.6], res=1e-6)
    assert not fp.evaluate_prereg(bad, ref, model, P)["M1_equilibrium"]["pass"]
    bad, _, _ = _conv([70.0, 76.0, 78.0, 78.6], ux=(1.0, 1.01, 1.02))
    assert not fp.evaluate_prereg(bad, ref, model, P)["M2_end_ux_last_change"]["pass"]
    bad, _, _ = _conv([70.0, 76.0, 78.0, 80.5])                                    # 변화 3% 초과, 단조지만 수렴 부족
    r_ = fp.evaluate_prereg(bad, ref, model, P)
    assert not r_["M3_hoop_convergence"]["pass"] and not r_["judged_all_pass"]
    bad, _, _ = _conv([70.0, 76.0, 75.0, 78.0])                                    # 단조 아님
    assert not fp.evaluate_prereg(bad, ref, model, P)["M3_hoop_convergence"]["pass"]
    bad, _, _ = _conv([70.0, 76.0, 78.0, 78.6], gm_factor=1.01)
    assert not fp.evaluate_prereg(bad, ref, model, P)["M5_global_identity"]["pass"]


def test_prereg_reference_deviation_is_reported_not_judged():
    conv, model, P = _conv([70.0, 80.0, 84.0, 85.5])                               # 기준식 대비 +9%: 조사 대상 표시, 판정 항목은 통과 가능
    ref = fp.hole_plate_reference(model, P)
    ev = fp.evaluate_prereg(conv, ref, model, P)
    assert ev["M6_reference"]["investigate"] is True and ev["M6_reference"]["judged"] is False
    assert "M6_reference" not in [k for k in ev if k.startswith("M") and "pass" in ev[k]]
    na = fp.evaluate_prereg(conv, {"applicable": False, "reasons": ["구멍 하나"]}, model, P)
    assert na["M6_reference"]["applicable"] is False


def test_full_test_runner_preserves_failure_by_name():
    import json
    import subprocess
    import sys
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as td:                                            # tmp_path 대신: 일부 PC의 pytest 임시 폴더 권한 문제와 무관하게 돈다
        tmp = Path(td)
        (tmp / "test_x.py").write_text("def test_ok():\n    pass\n\ndef test_bad():\n    assert 1 == 2\n", encoding="utf-8")
        out = tmp / "out"
        script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "run_full_tests.py")
        p = subprocess.run([sys.executable, "-I", script, "--out", str(out), "--", str(tmp / "test_x.py"), "-p", "no:cacheprovider", f"--basetemp={tmp / 'bt'}"], capture_output=True, text=True, cwd=str(tmp))
        s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
        assert p.returncode == 1 and s["exit_code"] == 1 and any(n.endswith("test_bad") for n in s["failed"]) and s["tests"] == 2
        assert (out / "junit.xml").exists() and (out / "pytest_stdout.txt").exists() and len(s["files_sha256"]) == 3


def test_hole_straddling_edge_is_rejected_before_calculation_and_keeps_previous_result(monkeypatch):
    """구멍이 가장자리에 걸치면 계산 전에 이유와 함께 거절하고(예외로 서버를 멈추지 않고), 이전에 저장한 확정 입력·결과 포인터는 그대로 둔다."""
    from cont.view.phys3d import chat, femplate
    called = []
    monkeypatch.setattr(femplate, "solve_plate", lambda *a, **k: called.append(1))
    prev = {"fem_saved": {"cad_version": "old", "conditions": {"load_value": 3000}}, "fem_results": [{"run_id": "abcdef1234567890"}]}
    st = {"kind": "heat", "params": {"lx": 200, "ly": 100, "thickness": 4, "t_init": 200, "t_edge": 20, "duration": 60, "nx": 31, "material": "steel"},
          "holes": [{"d": 20, "x": 5, "y": 50}], **prev}
    out = chat.handle("구멍 판 응력 해석해줘 5kN 제안 조건으로 탐색 계산", st)
    assert out["ok"] and not called and out["ui"]["fem"]["ok"] is False and "가장자리" in out["ui"]["fem"]["reason"]
    assert out["ui"]["fem_state"]["fem_results"] == prev["fem_results"] and out["ui"]["fem_state"]["fem_saved"] == prev["fem_saved"]

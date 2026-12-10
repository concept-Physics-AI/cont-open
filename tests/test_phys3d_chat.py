"""Physics 대화 명령 계층(테스트 모드: 규칙 해석·테스트용 응답, AI 모델 미호출).
숫자·조건은 계산 결과에서 읽는지, 모자란 값은 되묻는지, 지원 밖 요청은 막는지 확인한다."""
from __future__ import annotations

from types import SimpleNamespace

from cont.view.phys3d import chat, data

BEAM = {"kind": "beam", "params": {}}
HEAT = {"kind": "heat", "params": {}}


def test_create_beam_uses_material_table_and_marks_sources():
    r = chat.handle("길이 400mm인 강재 보를 만들어줘.", BEAM)
    assert r["ok"] and r["sources"]["length"] == "사용자 확정"
    assert r["sources"]["e_mpa"].startswith("재료 자료값")
    assert r["sources"]["width"] == "기본 제안값"          # 말하지 않은 치수는 사용자 확정으로 올리지 않는다


def test_selected_load_halved_and_numbers_from_calculation():
    r = chat.handle("이 하중을 반으로 줄여줘", {**BEAM, "selection": {"type": "load"}})
    assert r["params"]["load_n"] == 500
    assert r["payload"]["results"]["deflection"]["max_mm"] == data.beam_payload({"load_n": 500})["results"]["deflection"]["max_mm"]
    assert f"{r['payload']['results']['deflection']['max_mm']:.6g}" in r["reply"]


def test_ambiguous_scale_asks_instead_of_guessing():
    r = chat.handle("반으로 줄여줘", BEAM)
    assert "어느 조건" in r["reply"] and r["changes"] == []


def test_increase_without_amount_asks_then_pending_completes():
    r = chat.handle("높이를 늘리면 얼마나 좋아지나요?", BEAM)
    assert r["pending"] and r["changes"] == []
    r2 = chat.handle("20%", {**BEAM, "pending": r["pending"]})
    assert r2["params"]["depth"] == 36 and "이전의" in r2["reply"] and "이전 대비" not in r2["reply"]


def test_cold_edge_requires_value_and_pending_sets_edge_not_initial():
    r = chat.handle("가장자리를 차갑게 유지해줘", HEAT)
    assert r["pending"] and r["changes"] == []
    r2 = chat.handle("30도", {**HEAT, "pending": r["pending"]})
    assert r2["params"]["t_edge"] == 30 and r2["params"]["t_init"] == 200


def test_unsupported_requests_are_not_silently_replaced():
    assert "지원하지 않습니다" in chat.handle("주변 공기로 식혀줘", HEAT)["reply"]
    r = chat.handle("응력은 안전한가요?", BEAM)
    assert "계산하지 않아" in r["reply"] and r["changes"] == []


def test_units_converted_and_range_checked():
    r = chat.handle("하중을 2kN으로", BEAM)
    assert r["params"]["load_n"] == 2000
    huge = chat.handle("하중을 999999N으로", BEAM)
    assert huge["ok"] and "작은 변형 가정" in huge["reply"] and "임시 경고 기준" in huge["evidence"]["check"]
    bad = chat.handle("하중을 -5N으로", BEAM)
    assert bad["ok"] is False and "범위" in bad["reply"]
    bad = chat.handle("길이를 10m로", BEAM)
    assert bad["ok"] is False and "범위" in bad["reply"]
    r = chat.handle("길이를 100mm로", {"kind": "beam", "params": {"load_at": 200}})
    assert r["ok"] is False and "하중 위치" in r["reply"]


def test_why_slow_explanation_uses_frame_numbers():
    r = chat.handle("왜 가운데가 늦게 식나요?", HEAT)
    p = data.heat_payload({})
    s = chat._center_stats(p)
    assert f"{s['center_t']:.6g} s" in r["reply"]


def test_llm_path_is_validated_like_rules():
    class P:
        name, model = "stub", "stub-1"

        def complete(self, messages, **o):
            return SimpleNamespace(text='{"physics":{"actions":[{"op":"set","param":"load_n","value":3,"unit":"kN"}]}}')
    r = chat.handle("아무 말", BEAM, P())
    assert r["engine"]["mode"] == "llm" and r["params"]["load_n"] == 3000

    class Bad(P):
        def complete(self, messages, **o):
            return SimpleNamespace(text='{"physics":{"actions":[{"op":"set","param":"zzz","value":1}]}}')
    r = chat.handle("하중을 100N으로", BEAM, Bad())
    assert r["ok"] is False                                  # 모르는 조건은 LLM이 만들어도 거절


def test_llm_garbage_falls_back_to_rules():
    class G:
        name, model = "stub", "x"

        def complete(self, messages, **o):
            return SimpleNamespace(text="네 알겠습니다")
    r = chat.handle("하중을 100N으로", BEAM, G())
    assert r["ok"] is False and r["engine"]["failed"] and "대체하지 않았" in r["reply"]


def _need_cad():
    if not chat.cad.available():
        __import__("pytest").skip("CAD 엔진(OCP) 없음 — CAD 인수로 인정하지 않음")


def test_hole_is_cad_and_not_marked_analyzable():
    pytest = __import__("pytest")
    if not chat.cad.available():
        pytest.skip("CAD 엔진(OCP) 없음")
    r = chat.handle("판 가운데에 지름 10mm 구멍을 뚫어줘", HEAT)
    assert r["ok"] and r["holes"] == [{"d": 10.0, "x": 50.0, "y": 30.0}] and r["ui"]["geometry_changed"]
    st = r["evidence"]["status"]
    assert st["해석 지원"].startswith("미지원") and st["계산 성공"].startswith("해당 없음") and "CAD 솔리드 유효" in st["형상 생성"]
    assert "이전 형상" in r["evidence"]["check"]


def test_hole_needs_diameter_and_bad_position_rejected():
    _need_cad()
    r = chat.handle("판에 구멍을 뚫어줘", HEAT)
    assert r["pending"]["op"] == "hole" and r["changes"] == []
    r2 = chat.handle("12", {**HEAT, "pending": r["pending"]})
    assert r2["holes"][0]["d"] == 12
    bad = chat.handle("판에 지름 80mm 구멍", HEAT)
    assert bad["ok"] is False


def test_second_hole_asks_position_then_edit_selected_hole_without_reasking():
    pytest = __import__("pytest")
    if not chat.cad.available():
        pytest.skip("CAD 엔진(OCP) 없음")
    r1 = chat.handle("지름 10mm 구멍 하나 뚫어줘 x 30 y 30", HEAT)
    assert r1["holes"] == [{"d": 10.0, "x": 30.0, "y": 30.0}]
    st = {**HEAT, "holes": r1["holes"]}
    r2 = chat.handle("구멍 하나 더 지름 8mm", st)
    assert r2["pending"]["need"] == "pos" and r2["pending"]["d"] == 8        # 지름은 다시 묻지 않는다
    r3 = chat.handle("x 70 y 30", {**st, "pending": r2["pending"]})
    assert len(r3["holes"]) == 2
    r4 = chat.handle("1번 구멍 지름을 14mm로", {**HEAT, "holes": r3["holes"]})
    assert r4["holes"][0]["d"] == 14 and r4["holes"][1]["d"] == 8
    r5 = chat.handle("지름을 6mm로 바꿔줘", {**HEAT, "holes": r3["holes"]})          # 구멍 2개·선택 없음 → 어느 구멍인지만 묻는다
    assert r5["pending"]["op"] == "edit_hole" and r5["holes"] == r3["holes"]


def test_step_request_returns_matching_reopen_check():
    pytest = __import__("pytest")
    if not chat.cad.available():
        pytest.skip("CAD 엔진(OCP) 없음")
    r = chat.handle("STEP 파일로 저장해줘", {**HEAT, "holes": [{"d": 10.0, "x": 30.0, "y": 30.0}]})
    assert r["step"]["ok"] and r["step"]["reopen"]["holes_ok"] and len(r["step"]["sha256"]) == 64


def test_real_provider_failure_is_not_replaced_by_rules():
    class Boom:
        name, model = "real", "m"

        def complete(self, messages, **o):
            raise TimeoutError("시간 초과")
    r = chat.handle("하중을 100N으로", BEAM, Boom())
    assert r["ok"] is False and r["engine"]["failed"] and "대체하지 않았" in r["reply"] and "params" not in r
    assert chat.CALL_LOG[-1]["ok"] is False


def test_status_separates_shape_support_calc_accuracy_reality():
    r = chat.handle("어디가 가장 많이 휘나요?", BEAM)
    st = r["evidence"]["status"]
    assert set(st) == {"형상 생성", "해석 지원", "계산 성공", "정확도 검증", "현실 검증"}
    assert st["현실 검증"].startswith("미수행")


def test_fillet_chamfer_pocket_step_by_conversation_are_real_cad_ops():
    _need_cad()
    r = chat.handle("이 판 네 모서리에 5mm 필렛을 넣어줘", HEAT)
    assert r["ok"] and r["features"][0]["op"] == "fillet" and len(r["features"][0]["edges"]) == 4 and r["ui"]["geometry_changed"]
    assert "실제 CAD 연산" in r["reply"] and "이전 형상의 결과" in r["reply"]
    st = {**HEAT, "features": r["features"]}
    r2 = chat.handle("지름 12 깊이 4 가운데 포켓", st)
    assert [f["op"] for f in r2["features"]] == ["fillet", "pocket"]
    r3 = chat.handle("왼쪽 끝에 폭 20 높이 3 단차", {**HEAT, "features": r2["features"]})
    assert [f["op"] for f in r3["features"]] == ["fillet", "pocket", "step"]
    assert r3["evidence"]["status"]["해석 지원"].startswith("미지원") and "형상 연산" in r3["evidence"]["status"]["해석 지원"]


def test_fillet_asks_only_missing_values_then_uses_selection():
    _need_cad()
    r = chat.handle("모서리에 필렛을 넣어줘", HEAT)
    assert r["pending"]["op"] == "fillet" and r["changes"] == [] and not r.get("features")
    r2 = chat.handle("네 모서리", {**HEAT, "pending": r["pending"]})
    assert r2["pending"]["op"] == "fillet" and "반지름" in r2["reply"]
    r3 = chat.handle("3mm", {**HEAT, "pending": r2["pending"]})
    assert r3["features"][0]["r"] == 3 and len(r3["features"][0]["edges"]) == 4


def test_fillet_radius_edit_by_selected_face_and_failure_keeps_shape():
    _need_cad()
    r = chat.handle("네 모서리에 5mm 필렛", HEAT)
    sel = {"type": "feature", "op": "fillet", "index": 1, "ref": "fillet.1.vert.x0y0"}
    r2 = chat.handle("이 필렛 반지름을 8mm로", {**HEAT, "features": r["features"], "selection": sel})
    assert r2["ok"] and r2["features"][0]["r"] == 8
    bad = chat.handle("이 필렛 반지름을 40mm로", {**HEAT, "features": r["features"], "selection": sel})
    assert bad["ok"] is False and bad["kept_last_valid_shape"] and "마지막 유효 형상" in bad["reply"] and "features" not in bad


def test_unknown_edge_phrase_asks_instead_of_guessing():
    _need_cad()
    r = chat.handle("모따기 2mm 해줘", HEAT)
    assert r["pending"]["op"] == "chamfer" and "어느 모서리" in r["reply"]


def test_change_explanation_uses_recorded_numbers():
    r1 = chat.handle("하중을 반으로 줄여줘", {"kind": "beam"}, None)
    rec = r1["change_record"]
    assert rec and rec["before_max_mm"] and abs(rec["after_max_mm"] / rec["before_max_mm"] - 0.5) < 1e-9
    r2 = chat.handle("하중이 바뀐 이유와 결과 변화를 설명해줘", {"kind": "beam", "params": r1["params"], "history": [rec]}, None)
    assert "하중 1000→500 N" in r2["reply"] and "50%" in r2["reply"] and "비례" in r2["reply"]
    r3 = chat.handle("결과 변화를 설명해줘", {"kind": "beam"}, None)
    assert "아직 설명할 조건 변경이 없습니다" in r3["reply"]


def test_prompt_lists_standard_units_and_examples():
    assert "load_n=하중(N)" in chat.SYSTEM_PROMPT and "ask change" in chat.SYSTEM_PROMPT and "scale" in chat.SYSTEM_PROMPT.split("예시:")[1]


def test_look_commands_are_display_only_and_ordered():
    r = chat.handle("도장 금속으로 보여줘", {"kind": "beam"}, None)
    assert r["ok"] and r["ui"]["look"] == {"look": "painted_metal"} and r["payload"] is None and not r["changes"]
    i = [r["reply"].index(k) for k in ("바뀐 것", "화면 반영", "다시 계산", "근거")]
    assert i == sorted(i) and "필요 없습니다" in r["reply"]
    r2 = chat.handle("실물 보기로 바꿔줘", {"kind": "beam"}, None)
    assert r2["ui"]["look"] == {"dmode": "real"}
    r3 = chat.handle("작업장 조명으로", {"kind": "beam"}, None)
    assert r3["ui"]["look"] == {"light": "workshop"}
    assert chat.handle("고무로 보여줘", {"kind": "beam"}, None)["ui"]["look"] == {"look": "rubber"}
    assert chat.handle("하중 500N", {"kind": "beam"}, None).get("ui", {}).get("look") is None


def test_look_rejects_unknown_value_from_model():
    class P:
        name, model = "x", "m"
        def complete(self, msgs):
            from types import SimpleNamespace
            return SimpleNamespace(text='{"physics":{"actions":[{"op":"look","appearance":"gold_plated"}]}}')
    r = chat.handle("금도금으로", {"kind": "beam"}, P())
    assert r["ok"] is False and "고를 수 있습니다" in r["reply"]


def test_plate_creation_with_beam_names_is_read_as_plate_dimensions():
    """실제 모델이 판을 만들면서 보 이름(length·width·depth)을 쓴 경우를 판 치수로 읽고, 그 사실을 숨기지 않는다(테스트용 응답)."""
    class P:
        name, model = "stub", "stub-1"

        def complete(self, messages, **o):
            return SimpleNamespace(text='{"physics":{"actions":[{"op":"switch","kind":"heat"},{"op":"set","param":"length","value":100,"unit":"mm"},{"op":"set","param":"width","value":60,"unit":"mm"},{"op":"set","param":"depth","value":10,"unit":"mm"}]}}')
    r = chat.handle("가로 100mm 세로 60mm 두께 10mm 판을 만들어줘", BEAM, P())
    assert r["ok"] and r["kind"] == "heat" and (r["params"]["lx"], r["params"]["ly"], r["params"]["thickness"]) == (100, 60, 10)
    assert "lx" in chat.SYSTEM_PROMPT and "switch heat 뒤" in chat.SYSTEM_PROMPT

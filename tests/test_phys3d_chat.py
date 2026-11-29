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
    assert r2["params"]["depth"] == 36 and "이전 대비" in r2["reply"]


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
    assert huge["ok"] and "작은 변형 가정" in huge["reply"] and "신뢰할 수 없습니다" in huge["evidence"]["check"]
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
    assert r["engine"]["mode"] == "rules" and r["params"]["load_n"] == 100 and "fallback" in r["engine"]


def test_hole_is_cad_only_and_not_marked_analyzable():
    pytest = __import__("pytest")
    if not chat.cad.available():
        pytest.skip("CAD 엔진(OCP) 없음")
    r = chat.handle("판 가운데에 지름 10mm 구멍을 뚫어줘", HEAT)
    assert r["ok"] and r["hole"]["d"] == 10 and "해석 가능으로 표시하지 않습니다" in r["reply"]
    st = r["evidence"]["status"]
    assert st["해석 지원"].startswith("미지원") and st["계산 성공"].startswith("해당 없음") and "CAD 솔리드 유효" in st["형상 생성"]
    assert "구멍 없는 판 기준" in r["evidence"]["check"]


def test_hole_needs_diameter_and_bad_position_rejected():
    r = chat.handle("판에 구멍을 뚫어줘", HEAT)
    assert r["pending"] == {"op": "hole"} and r["changes"] == []
    r2 = chat.handle("12", {**HEAT, "pending": r["pending"]})
    assert r2["hole"]["d"] == 12
    bad = chat.handle("판에 지름 80mm 구멍", HEAT)
    assert bad["ok"] is False


def test_status_separates_shape_support_calc_accuracy_reality():
    r = chat.handle("어디가 가장 많이 휘나요?", BEAM)
    st = r["evidence"]["status"]
    assert set(st) == {"형상 생성", "해석 지원", "계산 성공", "정확도 검증", "현실 검증"}
    assert st["현실 검증"].startswith("미수행")

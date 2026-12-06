"""새 Studio 실제 흐름 보강: (1) '가운데에 2000N'이 하중 위치 0.5L로 저장·표시되는지, (2) 힘/토크 단위 혼동 답변을 걸러내는지.
시험용 응답(모델 호출 없음). 수치는 입력값의 보존만 확인하며 물리 계산 결과가 아니다."""
import json

from test_beam_link_contract import env, studio, _create, Counting  # noqa: F401
from cont.dialogue import studio_structure as sst
from cont.dialogue.unit_guard import unit_issues, SAFE_REPLY

Q = "길이 600mm 보를 양단 지지하고 가운데에 2000N 하중을 줄 때의 구조 단면을 만들어 주세요."


def test_center_word_is_kept_as_half_length_load_position(tmp_path, env):  # noqa: F811
    s, _ = studio(tmp_path, _create(length=600, load_n=2000, load_at=300))       # LLM이 load_at을 mm로 낸 경우(원 결함: 근거 없는 값으로 버려졌다)
    t = s.turn(Q)
    rec = t.data["structure"]
    assert "말씀하지 않은 값" not in t.reply and "중앙(0.5L)" in t.reply and "2000 N" in t.reply and "600 mm" in t.reply
    spec = rec["spec"] if "spec" in rec else rec
    flat = json.dumps(rec, ensure_ascii=False)
    assert '"load_at"' in flat or "load.main" in flat
    assert any(e.get("link") == "center_word" for e in rec.get("evidence", []))


def test_center_word_without_llm_load_at_and_without_center_word_not_invented(tmp_path, env):  # noqa: F811
    k, d, ev = sst.ground_items({"length": 600, "load_n": 2000}, Q)
    k, d, ev = sst.ground_center("beam", {}, k, d, ev, Q)
    assert k["load_at"] == 300.0
    k, d, ev = sst.ground_items({"length": 600, "load_n": 2000}, "길이 600mm 보에 2000N 하중")
    k, d, ev = sst.ground_center("beam", {}, k, d, ev, "길이 600mm 보에 2000N 하중")
    assert "load_at" not in k                                                     # 말하지 않은 위치는 지어내지 않는다


def test_unit_guard_flags_force_torque_confusion_and_ungrounded_conversion():
    bad = "M8 볼트의 경우 일반적으로 1Nm 토크가 약 50-60Nm의 클램프력을 생성한다고 평가됩니다."
    assert unit_issues(bad)
    assert unit_issues("조임 토크는 25 N으로 설정합니다.")[0]["code"] == "torque_in_force_unit"
    assert unit_issues("클램프력은 약 30 N·m 입니다.")[0]["code"] == "force_in_torque_unit"
    assert not unit_issues("볼트를 25 N·m 토크로 조이면 축력이 생깁니다. 축력은 약 30 kN이며 마찰 조건에 따라 다릅니다.")
    assert not unit_issues("하중 2000N이 걸리는 길이 600mm 보입니다.")


def test_chat_replaces_unit_confused_answer_after_one_retry(tmp_path, env):  # noqa: F811
    bad = "1Nm 토크가 약 50-60Nm의 클램프력을 만듭니다."
    s, prov = studio(tmp_path, bad, bad)
    t = s.turn("토크와 클램프력 관계를 알려 주세요")
    assert prov.calls == 2 and t.reply.startswith(SAFE_REPLY[:20]) and t.data["unit_guard"]["replaced"] is True
    assert "50-60" not in t.reply


def test_chat_accepts_corrected_retry(tmp_path, env):  # noqa: F811
    good = "토크는 N·m, 클램프력(축력)은 N입니다. 둘의 관계는 마찰과 나사 조건에 따라 달라 조건 없이 숫자로 바꾸지 않습니다."
    s, prov = studio(tmp_path, "1Nm 토크가 약 50-60Nm의 클램프력을 만듭니다.", good)
    t = s.turn("토크와 클램프력 관계를 알려 주세요")
    assert prov.calls == 2 and "N·m" in t.reply and t.data["unit_guard"]["retried"] and "replaced" not in t.data["unit_guard"]


def test_beam_diagram_labels_only_user_stated_values():
    import dataclasses
    from cont.dialogue import studio_structure as sst
    from cont.structure import render_scene
    k = {"length": 600, "load_n": 2000, "load_at": 300.0}
    spec = sst.build_spec("beam", k)
    stated = dataclasses.replace(spec, input_sources={x: "user_stated" for x in k})
    svg = render_scene(stated).svg
    assert "L = 600 mm" in svg and "F = 2000 N (중앙, 0.5L)" in svg
    hidden = render_scene(dataclasses.replace(spec, input_sources={})).svg
    assert "L = 600" not in hidden and "F = 2000" not in hidden

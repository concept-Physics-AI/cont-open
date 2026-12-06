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
    assert not unit_issues("볼트를 25 N·m 토크로 조이면 축력이 생깁니다. 축력의 크기는 마찰 조건에 따라 달라집니다.")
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


OK_ANSWERS = [
    "토크는 25 N·m이고 클램프력은 30 kN입니다. 마찰 조건에 따라 다릅니다.",       # 조사가 붙은 정상 단위(원 결함: 25 N으로 잘못 읽음)
    "조임 토크는 25 N·m입니다. 클램프력은 N 단위의 힘입니다.",
    "파장 500 nm 빛은 하중과 무관합니다.",                                          # 나노미터는 토크가 아니다
    "스프링 상수 50 N/mm입니다. 하중 100 N이 걸립니다.",
    "체결 토크 30 N·mm로 조입니다.",
    "토크 25 N·m, 클램프력 12 kN이면 마찰 계수가 맞는지 확인해야 합니다.",
]
BAD_ANSWERS = [
    ("클램프력은 50~60 Nm입니다", "force_in_torque_unit"), ("클램프력은 50 N·m이고", "force_in_torque_unit"),
    ("클램프력 50 kN·m 입니다", "force_in_torque_unit"), ("체결력은 50 뉴턴미터입니다", "force_in_torque_unit"),
    ("클램프력은 50 N*m 정도", "force_in_torque_unit"), ("체결 토크는 25 N 입니다", "torque_in_force_unit"),
    ("조임 토크 25 뉴턴이면 충분", "torque_in_force_unit"),
    ("토크 25 N·m이면 클램프력은 약 12 kN입니다. 마찰 조건에 따라 다릅니다.", "ungrounded_conversion"),
    ("토크 25 N·m → 축력 10 kN", "ungrounded_conversion"),
]


def test_unit_guard_does_not_block_correct_answers_with_korean_particles_and_variants():
    for t in OK_ANSWERS:
        assert unit_issues(t) == [], t


def test_unit_guard_catches_unit_variants_and_numeric_conversions():
    for t, code in BAD_ANSWERS:
        assert [i["code"] for i in unit_issues(t)] == [code], t
    assert unit_issues("토크 25 N·m이면 축력 약 12 kN", "토크 25 N·m, 축력 12 kN") == []        # 사용자가 준 숫자를 되풀이한 것은 환산 단정이 아니다


CENTER_CASES = [
    ("길이 600mm 보의 가운데에 2000N 하중", "explicit"), ("길이 600mm 보 정중앙에 2000N을 걸어", "explicit"), ("길이 600mm 보 한가운데에 2000N 걸어줘", "explicit"),
    ("길이 600mm 보의 가운데가 아니라 오른쪽에 2000N 하중", "negated"), ("중앙이 아닌 끝에 2000N", "negated"), ("중앙에서 벗어난 곳에 2000N 힘", "negated"),
    ("길이 600mm 보의 중앙 부근에 2000N 하중", "approx"), ("보 중앙쯤에 2000N을 걸어", "approx"), ("대략 가운데에 2000N 하중", "approx"),
    ("600mm 보에 2000N 하중", "none"),
]


def test_center_mode_separates_explicit_negated_approx_and_unspecified():
    for t, want in CENTER_CASES:
        assert sst.center_mode(t) == want, t


def test_only_explicit_center_becomes_user_stated_half_length():
    for t, want in CENTER_CASES:
        k, d, ev = sst.ground_items({"length": 600, "load_n": 2000}, t)
        k, d, ev = sst.ground_center("beam", {}, k, d, ev, t)
        assert ("load_at" in k and k["load_at"] == 300.0) == (want == "explicit"), t


def test_default_load_position_is_not_drawn_or_reported_as_stated_center():
    import dataclasses
    from cont.structure import render_scene
    k = {"length": 600, "load_n": 2000}
    spec = dataclasses.replace(sst.build_spec("beam", k), input_sources={x: "user_stated" for x in k})     # 위치는 말하지 않음(기본값이 중앙이어도)
    svg = render_scene(spec).svg
    assert "F = 2000 N (위치: 기본 가정)" in svg and "중앙, 0.5L" not in svg
    assert "중앙(0.5L)" not in sst.stated_summary(spec) and "기본 가정" in sst.stated_summary(spec)


def _two_beams(tmp_path):
    s, prov = studio(tmp_path, _create(length=500, load_n=1500), _create(length=700, load_n=2500),
                     json.dumps({"structure": {"op": "modify", "kind": "beam", "changes": {"load_n": 3000}}}, ensure_ascii=False))
    a = s.turn("길이 500mm 보에 1500N 하중 구조를 만들어 주세요").data["structure"]
    b = s.turn("길이 700mm 보에 2500N 하중 다른 보를 만들어 주세요").data["structure"]
    return s, prov, a, b


def test_selected_result_is_the_target_of_follow_up_change_by_code(tmp_path, env):  # noqa: F811
    s, prov, a, b = _two_beams(tmp_path)
    assert a["target_id"] != b["target_id"]
    t = s.turn("방금 만든 것의 하중을 3000N으로 바꿔 주세요", {"selected": a["id"]})      # 먼저 만든 보를 골라 둔 상태
    r = t.data["structure"]
    assert r["target_id"] == a["target_id"] and r["parent"] == a["id"], t.reply                # 고른 보가 바뀌었다
    assert s._chain_structure_heads()[b["target_id"]]["id"] == b["id"]                       # 다른 보는 그대로


def test_without_selection_two_beams_are_asked_not_guessed_and_named_target_wins(tmp_path, env):  # noqa: F811
    s, prov, a, b = _two_beams(tmp_path)
    t = s.turn("하중을 3000N으로 바꿔 주세요")
    assert "structure" not in t.data                                                          # 고른 것도 지목한 것도 없으면 되묻는다
    s2, p2, a2, b2 = _two_beams(tmp_path / "x")
    t2 = s2.turn(f"{b2['target_id']}의 하중을 3000N으로 바꿔 주세요", {"selected": a2["id"]})   # 말로 지목한 대상이 고른 것보다 우선
    assert t2.data["structure"]["target_id"] == b2["target_id"]

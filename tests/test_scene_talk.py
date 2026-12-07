"""GF03: 상태 질문 답변·확인 질문·미지원 알림. 공급자는 가짜(Canned)이며 실제 LLM 시험이 아니다(실제 모델은 scene_eval 사례로 따로 잰다)."""
import pytest

from cont.dialogue import scene_talk
from cont.dialogue.scene_chat import SceneSession
from cont_models.generation import get_generator
from cont.objspec import hybrid_bonding_stack
from cont.service.project import open_project

from test_scene_chat import Canned, plan, session, step


def after(i, tool, deps, **args):
    d = step(i, tool, **args)
    d["depends_on"] = list(deps)
    return d

S = hybrid_bonding_stack()
ASK = {"clarify": {"candidates": ["wafer.dielectric", "die.dielectric"]}}


def frozen(s):
    return (s.spec.version, s.view, s.selection, s.playback_t, len(s.new_images))


def test_parts_question_is_answered_from_the_real_spec_and_changes_nothing(tmp_path):
    s = session(tmp_path, {"answer": {"topic": "parts"}})
    before = frozen(s)
    t = s.turn("부품이 몇 개야?")
    assert t.kind == "answered" and "4개" in t.reply
    for p in S.parts:
        assert p.part.name in t.reply and p.id in t.reply
    assert frozen(s) == before and t.steps == [] and t.data == {"topic": "parts"}


def test_part_info_numbers_come_from_the_spec_not_from_the_model(tmp_path):
    s = session(tmp_path, {"answer": {"topic": "part_info", "ref": "die.si"}, "note": "z1은 9999입니다"})
    t = s.turn("위 다이 두께가 얼마야?")
    q = S.part("die.si").part
    assert t.kind == "answered" and str(q.z0) in t.reply and str(q.z1) in t.reply and "0.6" in t.reply
    assert "9999" not in t.reply and "illustrative" in t.reply and "계산·측정 결과가 아닙니다" in t.reply


def test_part_info_for_a_layer_lists_every_part_of_that_layer_and_unknown_ref_is_refused(tmp_path):
    s = session(tmp_path, {"answer": {"topic": "part_info", "ref": "wafer"}}, {"answer": {"topic": "part_info", "ref": "없는부품"}})
    t = s.turn("웨이퍼 쪽 치수 알려줘")
    assert t.kind == "answered" and "wafer.si" in t.reply and "wafer.dielectric" in t.reply and "die.si" not in t.reply
    t2 = s.turn("없는부품 치수는?")
    assert t2.kind == "refused" and frozen(s)[2] == ()


def test_selection_question_reflects_screen_selection(tmp_path):
    s = session(tmp_path, {"answer": {"topic": "selection"}}, {"answer": {"topic": "selection"}})
    assert "선택된 부품이 없습니다" in s.turn("지금 뭐가 선택돼 있어?").reply
    s.select_from_screen(["die.si"], s.spec.version)
    assert "위 다이(실리콘)(die.si)" in s.turn("지금 뭐가 선택돼 있어?").reply


def test_stage_camera_duration_units_and_image_questions(tmp_path):
    s = session(tmp_path, *[{"answer": {"topic": k}} for k in ("stages", "camera", "duration", "units", "last_image")])
    assert "3개" in s.turn("단계 알려줘").reply
    assert "방위각" in s.turn("카메라 상태는?").reply
    assert "설명용" in s.turn("전체 몇 초야?").reply
    assert "mm" in s.turn("단위가 뭐야?").reply
    assert "아직 만든 설명 이미지가 없습니다" in s.turn("이미지 있어?").reply


def test_unknown_topic_and_malformed_answer_are_refused_without_changes(tmp_path):
    s = session(tmp_path, {"answer": {"topic": "temperature"}}, {"answer": "parts"}, {"clarify": {"candidates": ["die.si"]}})
    before = frozen(s)
    for q in ("온도?", "부품?", "유전층 키워줘"):
        assert s.turn(q).kind == "refused"
    assert frozen(s) == before


def test_physics_value_question_is_unsupported_and_does_not_invent_numbers(tmp_path):
    s = session(tmp_path, {"unsupported": {"reason": "no_physics_value"}})
    t = s.turn("접촉할 때 온도가 몇 도야?")
    assert t.kind == "unsupported" and "계산·측정 결과가 연결되어 있지 않아" in t.reply and not any(ch.isdigit() for ch in t.reply)
    assert t.data == {"reason": "no_physics_value"}


def test_undo_and_unknown_reason_are_unsupported(tmp_path):
    s = session(tmp_path, {"unsupported": {"reason": "undo"}}, {"unsupported": {"reason": "마음대로"}})
    assert "되돌리기·취소는 지원하지 않습니다" in s.turn("방금 거 취소해줘").reply
    assert s.turn("뭔가").data == {"reason": "other"}


def test_clarify_asks_and_changes_nothing_then_the_answer_runs_the_original_request(tmp_path):
    s = session(tmp_path, ASK, plan(step("a", "select_part", ref="die.dielectric"), after("b", "edit_part", ["a"], changes={"z1": 1.5})))
    before = frozen(s)
    t = s.turn("유전층 두께를 키워줘")
    assert t.kind == "clarify" and "아래 유전층(wafer.dielectric)" in t.reply and "위 유전층(die.dielectric)" in t.reply
    assert "아무것도 바꾸지 않았습니다" in t.reply and frozen(s) == before and t.steps == []
    assert s.state_json()["clarification"]["original_text"] == "유전층 두께를 키워줘"
    t2 = s.turn("위쪽")
    prompt = "\n".join(m.content for m in s.provider.seen[1])                        # 두 번째 호출에 원래 요청과 후보가 실렸다
    assert "유전층 두께를 키워줘" in prompt and "die.dielectric" in prompt and '"clarification"' in prompt
    assert t2.kind == "done" and t2.data == {"resolved": "유전층 두께를 키워줘"}
    assert s.spec.part("die.dielectric").part.z1 == 1.5 and s.spec.part("wafer.dielectric").part == S.part("wafer.dielectric").part
    assert s.state_json()["clarification"] is None


def test_plan_outside_the_candidates_after_a_question_is_refused_and_nothing_changes(tmp_path):
    s = session(tmp_path, ASK, plan(step("a", "select_part", ref="die.si"), after("b", "edit_part", ["a"], changes={"z1": 2.5})))
    s.turn("유전층 두께를 키워줘")
    before = frozen(s)
    t = s.turn("위쪽")
    assert t.kind == "refused" and "후보 밖" in t.reply and frozen(s) == before and s.spec == S


def test_edit_without_choosing_a_candidate_cannot_use_an_outside_selection(tmp_path):
    s = session(tmp_path, ASK, plan(step("a", "edit_part", changes={"z1": 2.5})))
    s.select_from_screen(["die.si"], s.spec.version)
    s.turn("유전층 두께를 키워줘")
    t = s.turn("그걸로")
    assert t.kind == "refused" and s.spec == S


def test_clarify_is_limited_to_two_rounds_then_cancelled(tmp_path):
    s = session(tmp_path, ASK, ASK, ASK)
    assert s.turn("유전층 키워줘").data["round"] == 1
    assert s.turn("글쎄").data["round"] == 2
    t = s.turn("모르겠어")
    assert t.kind == "refused" and "취소" in t.reply and s.state_json()["clarification"] is None and s.spec == S


def test_a_new_request_after_a_question_is_not_blocked_and_closes_it(tmp_path):
    s = session(tmp_path, ASK, plan(step("a", "set_camera", azimuth=30)))
    s.turn("유전층 키워줘")
    t = s.turn("카메라를 방위각 30도로 돌려줘")
    assert t.kind == "done" and s.view.azimuth == 30 and s.state_json()["clarification"] is None


def test_clarify_with_unknown_or_single_candidate_is_refused(tmp_path):
    s = session(tmp_path, {"clarify": {"candidates": ["x.y", "die.si"]}}, {"clarify": {}})
    assert s.turn("키워줘").kind == "refused" and s.turn("키워줘").kind == "refused"
    assert s.state_json()["clarification"] is None


def test_question_survives_save_button_and_reopen_and_the_answer_continues(tmp_path):
    s = session(tmp_path, ASK)
    s.turn("유전층 두께를 키워줘")
    assert s.save_now().kind == "done"                                               # 저장 단추는 확인 질문을 닫지 않는다
    assert s.state_json()["clarification"] is not None
    kinds = [t["kind"] for t in open_project(tmp_path / "proj").state.conversation]
    assert kinds == ["clarify", "done"]
    s2 = SceneSession.open(tmp_path / "proj", get_generator("fake"),
                           Canned(plan(step("a", "select_part", ref="wafer.dielectric"), after("b", "edit_part", ["a"], changes={"z1": 1.1}))))
    assert s2.state_json()["clarification"]["candidates"][0]["id"] == "wafer.dielectric"
    assert s2.turns[0].data["original"] == "유전층 두께를 키워줘" and s2.turns[0].data["round"] == 1
    t = s2.turn("아래쪽")
    assert t.kind == "done" and s2.spec.part("wafer.dielectric").part.z1 == 1.1 and s2.spec.part("die.dielectric").part == S.part("die.dielectric").part


def test_answered_and_unsupported_turns_persist_with_their_data(tmp_path):
    s = session(tmp_path, {"answer": {"topic": "parts"}}, {"unsupported": {"reason": "no_physics_value"}})
    s.turn("부품 몇 개?")
    s.turn("온도는?")
    s.save_now()
    conv = open_project(tmp_path / "proj").state.conversation
    assert [(c["kind"], c.get("data")) for c in conv[:2]] == [("answered", {"topic": "parts"}), ("unsupported", {"reason": "no_physics_value"})]
    s2 = SceneSession.open(tmp_path / "proj", get_generator("fake"), None)
    assert [t.kind for t in s2.turns[:2]] == ["answered", "unsupported"] and s2.turns[0].reply == conv[0]["reply"]


def test_question_is_closed_when_the_spec_changed_after_it_was_asked(tmp_path):
    s = session(tmp_path, ASK)
    s.turn("유전층 키워줘")
    assert s.state_json()["clarification"] is not None
    s.spec = s.spec.edit_stage_pose("contact", "die.si", dz=0.01)                    # 명세가 달라짐(예: 다른 경로의 수정)
    assert s.spec.version != S.version
    assert s.state_json()["clarification"] is None                                   # 오래된 확인 질문은 쓰지 않는다


def test_old_conversation_files_without_data_still_open(tmp_path):
    s = session(tmp_path, plan(step("a", "set_camera", azimuth=10), step("b", "save_project")))
    s.turn("카메라 돌리고 저장")
    s2 = SceneSession.open(tmp_path / "proj", get_generator("fake"), None)
    assert s2.turns[0].data == {} and s2.turns[0].kind == "done"


def test_prompt_documents_all_response_shapes():
    from cont.dialogue.scene_chat import SYSTEM_PROMPT
    for w in ("answer", "clarify", "unsupported", "clarification", "no_physics_value", "undo"):
        assert w in SYSTEM_PROMPT
    for t in scene_talk.TOPICS:
        assert t in SYSTEM_PROMPT


def test_eval_checks_response_kinds_and_reply_text_and_gf03_cases_load():
    from pathlib import Path
    from cont.dialogue.scene_eval import check_turns, load_cases, run_meta
    turns = [{"kind": "clarify", "reply": "후보: 위 유전층"}, {"kind": "done", "reply": "ok"}]
    assert check_turns({"kinds": ["clarify", "done"], "reply_has": {1: ["위 유전층"]}}, turns) == []
    bad = check_turns({"kinds": ["done", "done"], "reply_has": {1: ["없는 글"], 5: ["x"]}}, turns)
    assert len(bad) == 3
    cfg = load_cases(Path(__file__).resolve().parents[1] / "config" / "dialogue" / "scene_eval_gf03.yaml")
    assert len(cfg["cases"]) >= 10 and all("kinds" in c["expect"] for c in cfg["cases"])
    meta = run_meta(cfg)
    assert set(meta) >= {"code_sha", "cases_sha256", "python", "platform", "machine", "worktree_dirty", "started_utc"} and len(meta["cases_sha256"]) == 16


def test_eval_runs_gf03_cases_end_to_end_with_a_scripted_provider():
    from cont.dialogue.scene_eval import run_case
    case = {"id": "x", "turns": ["부품 몇 개?", "유전층 키워줘"], "expect": {"kinds": ["answered", "clarify"], "unchanged": True}}
    r = run_case(case, Canned({"answer": {"topic": "parts"}}, ASK), {})
    assert r["passed"], r["failures"]
    r2 = run_case({**case, "expect": {"kinds": ["answered", "done"], "unchanged": True}}, Canned({"answer": {"topic": "parts"}}, ASK), {})
    assert not r2["passed"] and "응답 종류" in r2["failures"][0]


def test_eval_meta_records_where_the_model_ran():
    from cont.dialogue.scene_eval import provider_where

    class L:
        base_url = "http://127.0.0.1:11434/v1"

    class R:
        base_url = "https://api.openai.com/v1"
    assert provider_where(L())["model_location"] == "local" and provider_where(R())["model_location"] == "external"
    assert provider_where(Canned())["model_location"] == "none(scripted)"


def test_eval_meta_distinguishes_clean_from_unknown_and_never_leaves_branch_empty():
    from cont.dialogue.scene_eval import run_meta
    m = run_meta({"cases": []})
    assert isinstance(m["worktree_dirty"], bool) or m["worktree_dirty"] == "unknown"
    assert m["code_branch"] and len(m["code_sha"]) >= 7


def test_part_info_accepts_a_part_record_as_ref_but_still_refuses_unknown_ones(tmp_path):
    s = session(tmp_path, {"answer": {"topic": "part_info", "ref": {"id": "wafer.si", "name": "아래 웨이퍼(실리콘)", "layer": "wafer"}}},
                {"answer": {"topic": "part_info", "ref": {"id": "없는.부품"}}}, {"answer": {"topic": "part_info", "ref": {}}})
    t = s.turn("웨이퍼 바깥 반지름 알려줘")
    assert t.kind == "answered" and "wafer.si" in t.reply and "20.0" in t.reply
    assert s.turn("없는 부품").kind == "refused" and s.turn("대상 없음").kind == "refused"


def test_part_info_accepts_comma_joined_ref_but_unknown_ids_still_refused(tmp_path):
    s = session(tmp_path, {"answer": {"topic": "part_info", "ref": "die.si, 위 다이(실리콘), die"}},
                {"answer": {"topic": "part_info", "ref": "없는.부품, 이름, 층"}})
    t = s.turn("위 다이 두께")
    assert t.kind == "answered" and "die.si" in t.reply and "0.6" in t.reply
    assert s.turn("없는 부품").kind == "refused"

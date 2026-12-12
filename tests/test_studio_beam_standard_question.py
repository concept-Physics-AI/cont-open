"""표준 질문(쉼표 포함)의 하중·높이가 보 입력으로 정확히 전달되는지(v29Q 첫 차단)."""
import pytest

from cont.dialogue import studio_structure as sst

Q = "양끝을 받친 길이 500 mm, 폭 20 mm, 높이 30 mm인 보에 가운데로 1,500 N이 걸리면 얼마나 휘나요?"
Q_PLAIN = Q.replace("1,500", "1500")


def _ground(text, provider):
    params = sst.fill_unique_load("beam", dict(provider), text)
    kept, dropped, ev = sst.ground_items(params, text, kind="beam")
    kept, dropped, ev = sst.ground_center("beam", params, kept, dropped, ev, text)
    return kept, dropped


@pytest.mark.parametrize("text", [Q, Q_PLAIN])
@pytest.mark.parametrize("provider_load", [None, 1500.0])
def test_standard_question_keeps_1500_n_and_section_height(text, provider_load):
    prov = {"length": 500.0, "width": 20.0, "depth": 30.0}
    if provider_load is not None:
        prov["load_n"] = provider_load
    kept, dropped = _ground(text, prov)
    assert kept["load_n"] == 1500.0 and kept["depth"] == 30.0 and kept["length"] == 500.0 and kept["width"] == 20.0
    assert kept["load_at"] == 250.0 and not dropped


@pytest.mark.parametrize("text", [Q, Q_PLAIN])
def test_a_provider_load_that_differs_from_the_sentence_is_not_stored(text):
    kept, dropped = _ground(text, {"length": 500.0, "width": 20.0, "depth": 30.0, "load_n": 500.0})
    assert "load_n" not in kept and dropped.get("load_n") == 500.0


def test_comma_inside_a_number_is_not_a_clause_separator_but_a_clause_comma_still_is():
    qs = sst.quantities(Q)
    assert [(q["value"], q["unit"], q["item"]) for q in qs] == [
        (500.0, "mm", "length"), (20.0, "mm", "width"), (30.0, "mm", "height"), (1500.0, "N", None)]   # 힘 단위가 항목을 정한다(하중 말이 없어도 N은 힘)


@pytest.mark.parametrize("bad", ["1,50 N", "1,5000 N", "12,34 N", "1,,500 N"])
def test_malformed_grouping_is_not_read_as_a_partial_number(bad):
    text = f"길이 500 mm, 폭 20 mm, 높이 30 mm인 보에 가운데로 {bad}이 걸리면?"
    kept, dropped = _ground(text, {"length": 500.0, "width": 20.0, "depth": 30.0, "load_n": 50.0})
    assert "load_n" not in kept
    assert not any(q["quantity"] == "force" for q in sst.quantities(text))


def test_height_means_depth_only_for_a_beam():
    kept, _, _ = sst.ground_items({"depth": 30.0}, "높이 30 mm", kind="beam")
    assert kept == {"depth": 30.0}
    kept, dropped, _ = sst.ground_items({"depth": 30.0}, "높이 30 mm", kind="cup")
    assert "depth" not in kept
    k2, _, _ = sst.ground_items({"height": 30.0}, "높이 30 mm", kind="cup")
    assert k2 == {"height": 30.0}


def test_explicit_cross_section_height_and_depth_words_still_work_for_a_beam():
    kept, _, _ = sst.ground_items({"depth": 30.0, "width": 20.0}, "폭 20 mm, 단면 높이 30 mm", kind="beam")
    assert kept == {"depth": 30.0, "width": 20.0}


# --- Studio 대화 전체(합성 공급자, 모델 호출 없음): 원본 보 기록의 하중·단면 높이·입력 출처 ---
from test_beam_link_contract import env, studio, _create as _provider_reply  # noqa: E402,F401


@pytest.mark.parametrize("label,kw", [("힘 생략", dict(length=500, width=20, depth=30)),
                                      ("1500 명시", dict(length=500, width=20, depth=30, load_n=1500)),
                                      ("500 오기", dict(length=500, width=20, depth=30, load_n=500))])
@pytest.mark.parametrize("text", [Q, Q_PLAIN])
def test_studio_record_keeps_1500_n_and_30_mm_height_or_asks_instead_of_storing_500(tmp_path, env, label, kw, text):  # noqa: F811
    s, _ = studio(tmp_path, _provider_reply(**kw))
    t = s.turn(text)
    rec = t.data["structure"]
    spec = rec.get("spec") or rec
    flat = str(rec)
    if label == "500 오기":
        assert "'magnitude': 500" not in flat and "500.0 N" not in t.reply.replace("1500", "")
        return
    assert "1500" in flat and "'depth': 30" in flat.replace("30.0", "30")
    assert rec.get("input_sources", {}).get("load_n") == "user_stated" or "user_stated" in flat


_CALC = '{"structure": {"op": "calculate", "kind": "beam", "target": "target.beam.001", "conditions": {"load_n": 1500}}}'


def test_standard_question_without_make_word_is_created_after_one_retry_when_the_model_answers_calculate(tmp_path, env):  # noqa: F811
    """실제 모델은 표준 질문('…얼마나 휘나요?')을 계산으로 답해 '만든 보가 없습니다'로 끝났다. 보를 직접 설명한 질문이면 한 번만 다시 묻고 만들기일 때만 만든다."""
    s, prov = studio(tmp_path / "a", _CALC, _provider_reply(length=500, width=20, depth=30))
    t = s.turn(Q)
    rec = t.data["structure"]
    assert t.kind == "structure" and prov.calls == 2 and rec["version"] == 1 and "1500" in str(rec) and "'depth': 30" in str(rec).replace("30.0", "30")
    s, prov = studio(tmp_path / "b", _CALC, _CALC)                         # 다시 받은 답도 계산이면 모델 값은 쓰지 않고 사용자 문장의 값만으로 만든다
    t = s.turn(Q)
    flat = str(t.data["structure"]).replace("30.0", "30").replace("20.0", "20")
    assert t.kind == "structure" and prov.calls == 2 and "1500" in flat and "'width': 20" in flat and "'depth': 30" in flat
    s, prov = studio(tmp_path / "c", _CALC, _provider_reply(length=500))   # 보를 설명하지 않은 계산 요청은 다시 묻지 않는다
    t = s.turn("하중 1500 N일 때 처짐을 계산해 줘")
    assert t.kind == "chat" and prov.calls == 1


def test_describes_new_beam_only_for_a_beam_with_length_and_force():
    assert sst.describes_new_beam(Q) and sst.describes_new_beam(Q_PLAIN)
    assert not sst.describes_new_beam("하중 1500 N일 때 처짐을 계산해 줘")
    assert not sst.describes_new_beam("길이 500 mm 컵에 물을 채우면 얼마나 담기나요?")
    assert not sst.describes_new_beam("결과를 보여줘. 길이 500 mm, 1500 N")


def test_dimensions_the_model_left_out_are_filled_only_from_the_users_own_item_phrases():
    """실제 모델은 재질·치수를 일부만 돌려줬다(길이·하중만 반영, 폭 20·높이 30은 설명용 기본값). 사용자가 항목 말 옆에 길이 단위로 말한 값만 채운다."""
    got = sst.fill_stated_dimensions("beam", {"length": 500.0, "load_n": 1500.0}, Q)
    assert got == {"length": 500.0, "load_n": 1500.0, "width": 20.0, "depth": 30.0}
    kept, dropped, _ = sst.ground_items(got, Q, kind="beam")
    assert kept["width"] == 20.0 and kept["depth"] == 30.0 and not dropped
    assert sst.fill_stated_dimensions("beam", {}, "길이 500 mm 또는 길이 600 mm인 보") == {}          # 같은 항목에 숫자가 둘이면 채우지 않는다
    assert sst.fill_stated_dimensions("beam", {}, "폭 20 N인 보") == {}                              # 길이 단위가 아니면 채우지 않는다
    assert sst.fill_stated_dimensions("cup", {}, "높이 30 mm 컵") == {}                              # 보가 아니면 건드리지 않는다
    assert sst.fill_stated_dimensions("beam", {"depth": 25.0}, Q)["depth"] == 25.0                  # 모델이 준 값은 덮어쓰지 않는다(근거 검증이 따로 거른다)


def test_studio_record_carries_width_and_height_even_if_the_model_returns_only_length_and_load(tmp_path, env):  # noqa: F811
    s, _ = studio(tmp_path, _provider_reply(length=500, load_n=1500))
    rec = s.turn(Q).data["structure"]
    flat = str(rec).replace("30.0", "30").replace("20.0", "20")
    assert "'width': 20" in flat and "'depth': 30" in flat and "1500" in flat


def test_a_model_that_names_the_beam_section_height_height_is_read_as_depth_for_beams_only():
    r = sst.parse_structure_request('{"structure": {"op": "create", "kind": "beam", "params": {"length": 500, "height": 30, "load_n": 1500}}}')
    assert r["params"] == {"length": 500, "depth": 30, "load_n": 1500}
    r = sst.parse_structure_request('{"structure": {"op": "create", "kind": "beam", "params": {"depth": 25, "height": 30}}}')
    assert r["params"] == {"depth": 25}                              # 둘 다 있으면 depth를 우선한다
    r = sst.parse_structure_request('{"structure": {"op": "create", "kind": "cup", "params": {"height": 30}}}')
    assert r["params"] == {"height": 30}                             # 컵의 높이는 그대로


def test_studio_record_keeps_30_mm_when_the_model_returns_height(tmp_path, env):  # noqa: F811
    s, _ = studio(tmp_path, _provider_reply(length=500, width=20, height=30, load_n=1500))
    rec = s.turn(Q).data["structure"]
    assert "'depth': 30" in str(rec).replace("30.0", "30") and "1500" in str(rec)


_PROSE = "죄송하지만 현재 저장된 보가 없으므로 처짐 계산을 바로 수행할 수 없습니다. 보를 먼저 만들어 주세요."


def test_prose_only_answer_without_a_structure_request_is_asked_once_more_and_created(tmp_path, env):  # noqa: F811
    """실제 모델(gpt-oss)은 같은 표준 질문에 구조 요청 없이 '저장된 보가 없어 계산할 수 없다'는 문장만 답하기도 했다(2026-12-12 8895). 보를 직접 설명한 질문이면 한 번만 다시 묻는다."""
    s, prov = studio(tmp_path / "a", _PROSE, _provider_reply(length=500, width=20, depth=30))
    t = s.turn(Q)
    assert t.kind == "structure" and prov.calls == 2 and "1500" in str(t.data["structure"])
    s, prov = studio(tmp_path / "b", _PROSE, _PROSE)                        # 다시 받은 답도 문장이면 사용자 문장의 값만으로 만든다
    t = s.turn(Q)
    assert t.kind == "structure" and prov.calls == 2 and "1500" in str(t.data["structure"])
    s, prov = studio(tmp_path / "d", _PROSE, _PROSE)                        # 보를 설명하지 않은 질문은 지어서 만들지 않는다
    t = s.turn("보 처짐은 어떻게 계산하나요?")
    assert t.kind == "chat" and "structure" not in (t.data or {})
    s, prov = studio(tmp_path / "c", "열 전달은 전도·대류·복사로 나뉩니다.", _provider_reply(length=500))
    t = s.turn("뜨거운 컵이 식는 이유를 쉽게 설명해줘")                     # 보 설명이 아닌 일반 질문은 다시 묻지 않는다
    assert t.kind == "chat" and prov.calls == 1

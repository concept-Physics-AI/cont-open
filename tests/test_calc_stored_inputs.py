"""'계산해줘'는 이 대상·이 version에 저장된, 사용자가 말한 입력을 쓴다. 다른 대상·기본 가정·LLM이 채운 숫자는 쓰지 않는다. (가짜 LLM 공급자)"""
import json

from cont.dialogue import studio_chat as sc
from cont_models.llm.base import LLMResponse


class Canned:
    name = model = "canned"

    def __init__(self, *replies):
        self.r = list(replies)

    def complete(self, messages, **opts):
        return LLMResponse(self.r.pop(0), "canned", "canned")


class NoGen:
    name, real = "forbidden", True

    def generate(self, *a, **k):
        raise AssertionError("이미지 생성기가 호출됐다")


def J(**kw):
    return json.dumps({"structure": kw}, ensure_ascii=False)


def sess(tmp_path, *replies):
    return sc.StudioSession(Canned(*replies), root=tmp_path, generator=NoGen())


def test_calculate_alone_uses_stored_load_and_does_not_ask_again(tmp_path):
    s = sess(tmp_path, J(op="create", kind="beam", params={"length": 400, "load_n": 1000}),
             J(op="calculate", kind="beam", target="latest", conditions={"load_n": 1000}, material="steel"))
    s.turn("길이 400mm 보에 중앙 하중 1000N")
    t = s.turn("강재로 계산해줘")                                               # 이 문장에는 하중 숫자가 없다
    st = t.data["structure"]
    assert t.kind == "structure" and st["calc"]["max_deflection_mm"] > 0
    assert "저장된 입력" in t.reply and "하중(N) 1000" in t.reply
    assert any(e["item"] == "load_n" and e["link"] == "stored_input" for e in st["evidence"])


def test_llm_filled_number_that_differs_from_stored_is_ignored(tmp_path):
    s = sess(tmp_path, J(op="create", kind="beam", params={"load_n": 1000}),
             J(op="calculate", kind="beam", target="latest", conditions={"load_n": 777}, material="steel"))
    s.turn("보 하중 1000N")
    t = s.turn("강재로 계산해줘")
    assert t.kind == "structure" and t.data["structure"]["calc"]["inputs"]["P"] == 1000        # 777은 문장에 없으니 쓰지 않는다


def test_default_or_other_target_load_is_never_borrowed(tmp_path):
    s = sess(tmp_path, J(op="create", kind="beam", params={"load_n": 1000}), J(op="create", kind="beam", params={}),
             J(op="calculate", kind="beam", target="target.beam.002", conditions={"load_n": 1000}, material="steel"))
    s.turn("보 하나 하중 1000N")
    s.turn("보 하나 더 만들어줘")                                                # 두 번째 보는 하중을 말한 적이 없다
    t = s.turn("보 2를 강재로 계산해줘")
    assert t.kind == "chat" and "하중" in t.reply                                # 첫 번째 보의 1000N을 가져오지 않고 묻는다


def test_young_modulus_is_not_taken_from_stored_inputs_only_load(tmp_path):
    s = sess(tmp_path, J(op="create", kind="beam", params={"load_n": 1000}), J(op="calculate", kind="beam", target="latest", conditions={"load_n": 1000}))
    s.turn("보 하중 1000N")
    t = s.turn("계산해줘")                                                      # 재질도 탄성계수도 없다: 임의 값을 정하지 않고 묻는다
    assert t.kind == "chat" and "탄성계수" in t.reply


def test_create_fills_load_the_llm_omitted_only_when_one_force_number_is_in_the_sentence(tmp_path):
    s = sess(tmp_path, J(op="create", kind="beam", params={"length": 400, "width": 20, "depth": 30}),
             J(op="create", kind="beam", params={"length": 400}), J(op="create", kind="beam", params={"length": 400, "load_n": 5000}))
    a = s.turn("길이 400mm, 폭 20mm, 깊이 30mm인 보를 만들어줘. 중앙에 1000N 하중이 걸려.").data["structure"]
    assert a["params"]["load_n"] == 1000 and any(e["item"] == "load_n" for e in a["evidence"])         # LLM이 빠뜨린 하중을 문장에서 채움
    b = s.turn("길이 400mm 보를 만들어줘, 하중은 1000N과 2000N 중 아직 못 정했어").data["structure"]
    assert b["params"]["load_n"] is None                                                               # 힘 숫자가 둘이면 고르지 않는다
    c = s.turn("길이 400mm 보를 5kN으로 만들어줘").data["structure"]
    assert c["params"]["load_n"] == 5000                                                               # kN은 N으로 환산(이미 있는 근거 규칙)


def test_llm_output_with_two_json_lines_uses_only_the_first_request(tmp_path):
    """실제 gpt-oss가 생성 JSON 뒤에 요청하지 않은 계산 JSON을 한 줄 더 낸 경우(노트북 8791 관찰). 원문 JSON을 대화창에 보이지 않고 첫 요청만 실행한다."""
    two = J(op="create", kind="beam", params={"length": 400}) + "\n" + J(op="calculate", kind="beam", target="latest", conditions={"load_n": 1000})
    s = sess(tmp_path, two)
    t = s.turn("길이 400mm 보를 만들어줘")
    assert t.kind == "structure" and t.data["structure"]["params"]["length"] == 400 and not t.data["structure"].get("calc")
    assert t.data["ignored_requests"] == ["calculate"] and "추가 요청 1건" in t.reply and "실행하지 않았습니다" in t.reply    # 버린 사실을 알린다
    from cont.dialogue import studio_structure as sst
    assert sst.parse_structure_request('{"structure":{"op":"create","kind":"beam"}} 만들었어요') is None        # 뒤에 일반 문장이 붙으면 요청이 아니다

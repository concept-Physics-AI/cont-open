"""Studio 구조 흐름(컵·관·보): LLM이 만든 구조 요청 JSON을 코드가 검증해 만들기·수정·계산·저장·복원한다.
공급자는 가짜(Canned)다 — 실제 LLM·브라우저 시험이 아니다. 구조 렌더링에 생성기가 불리면 시험이 실패한다."""
import http.client
import json
import threading

import pytest

from cont.dialogue import studio_chat as sc
from cont.dialogue.serve_studio import make_server
from cont_models.llm.base import LLMResponse


class Canned:
    name = model = "canned"

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def complete(self, messages, **opts):
        self.seen.append(messages)
        return LLMResponse(self.replies.pop(0), "canned", "canned")


class NoGen:
    """구조 렌더링에는 이미지 생성기를 쓰면 안 된다."""
    name, real = "forbidden", True

    def generate(self, *a, **k):
        raise AssertionError("구조 요청에서 이미지 생성기가 호출됐다")


def J(**kw):
    return json.dumps({"structure": kw}, ensure_ascii=False)


def sess(tmp_path, *replies):
    return sc.StudioSession(Canned(*replies), root=tmp_path, generator=NoGen())


def test_create_pipe_card_without_any_image_generation(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={}))
    t = s.turn("가운데가 좁은 관을 단면으로 보여줘")
    assert t.kind == "structure" and "생성 모델이 그린 이미지가 아닙니다" in t.reply
    r = t.data["structure"]
    assert r["target_id"] == "target.pipe.001" and r["version"] == 1 and r["generator"] == "none" and r["saved"] is True
    assert (tmp_path / "structures" / (r["id"] + ".json")).is_file()
    svg, prov = s.structure_svg(r["id"])
    assert 'data-region="pipe.fluid"' in svg and prov["generator"] == "none" and prov["structure_version"] == r["structure_version"]
    assert "structure_s" in r["timings"] and "generate_total_s" not in r["timings"]


def test_modify_creates_new_version_keeps_old_and_marks_it_stale(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={}), J(op="modify", kind="pipe", target="latest", changes={"throat_radius": 8}))
    v1 = s.turn("관 단면").data["structure"]
    t = s.turn("가운데 반지름을 8mm로 바꿔줘")
    v2 = t.data["structure"]
    assert v2["version"] == 2 and v2["parent"] == v1["id"] and v2["root"] == v1["root"] and v2["target_id"] == v1["target_id"]
    assert v2["params"]["throat_radius"] == 8.0 and v1["params"]["throat_radius"] == 10.0 and v2["structure_version"] != v1["structure_version"]
    assert "가운데(수축부) 반지름 10→8" in v2["change_note"] and "이전 version 1은 그대로" in t.reply
    res = {r["id"]: r for r in s.results()["results"]}
    assert res[v1["id"]]["stale"] is True and res[v2["id"]]["stale"] is False and s.structure_svg(v1["id"]) is not None
    cmp = s.structure_compare(v2["id"])
    assert cmp["a"]["id"] == v1["id"] and cmp["changes"] == [{"name": "throat_radius", "label": "가운데(수축부) 반지름", "before": 10.0, "after": 8.0}]
    assert s.structure_compare(v1["id"]) is None                       # 원본은 비교할 이전 version이 없다


def test_world_parent_version_survives_reopen_and_structure_ref_resolves(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={}), J(op="modify", target="latest", kind="pipe", scale={"throat_radius": 0.5}))
    v1 = s.turn("관").data["structure"]
    v2 = s.turn("절반으로 좁혀줘").data["structure"]
    s2 = sc.StudioSession(Canned(), root=tmp_path, generator=NoGen())                    # 재시작
    from cont.world import WorldSpec
    w1 = WorldSpec.from_dict(s2._structure_body(v1["id"])[1]["world"])
    w2 = WorldSpec.from_dict(s2._structure_body(v2["id"])[1]["world"])
    assert w2.parent_version == w1.version and w2.version != w1.version and w2.version == v2["world_version"]
    assert w2.targets[0].structure.version == v2["structure_version"] and w1.targets[0].id == w2.targets[0].id
    assert s2.structure_svg(v2["id"]) is not None and s2.results()["total"] == 2 and s2.result(v1["id"])["stale"] is True


def test_two_pipes_are_distinct_targets_and_ambiguity_is_asked(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={}), J(op="create", kind="pipe", params={"radius": 25}),
             J(op="modify", kind="pipe", changes={"throat_radius": 5}),
             J(op="modify", kind="pipe", target="target.pipe.001", changes={"throat_radius": 5}))
    a = s.turn("관").data["structure"]
    b = s.turn("반지름 25mm인 관 하나 더").data["structure"]
    assert a["target_id"] != b["target_id"] and {a["target_id"], b["target_id"]} == {"target.pipe.001", "target.pipe.002"} and a["name"] != b["name"]
    amb = s.turn("관의 가운데를 5mm로 좁혀줘")
    assert amb.kind == "chat" and "중 어느 것" in amb.reply and "target." not in amb.reply
    assert s.results()["total"] == 2                                           # 되묻기는 결과를 만들지 않는다
    ok = s.turn("첫 번째 관의 가운데를 5mm로").data["structure"]
    assert ok["target_id"] == "target.pipe.001" and ok["parent"] == a["id"]
    latest = {r["target_id"]: r for r in s._chain_structure_heads().values()}
    assert latest["target.pipe.002"]["version"] == 1 and latest["target.pipe.001"]["version"] == 2    # 선택하지 않은 관은 그대로


def test_context_lists_current_targets_for_the_llm(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={}), "네")
    s.turn("관")
    s.turn("그 관 설명해줘")
    sys_text = " ".join(m.content for m in s.provider.seen[1])
    assert "현재 구조 대상" in sys_text and "target.pipe.001" in sys_text and "throat_radius=10" in sys_text


def test_beam_calculation_asks_for_missing_conditions_then_computes_and_goes_stale_on_change(tmp_path):
    s = sess(tmp_path, J(op="create", kind="beam", params={}), J(op="calculate", kind="beam", target="latest"),
             J(op="calculate", kind="beam", target="latest", conditions={"load_n": 1000}, material="steel"),
             J(op="modify", kind="beam", target="latest", changes={"depth": 40}))
    b0 = s.turn("보 단면").data["structure"]
    ask = s.turn("이 보가 얼마나 처지는지 계산해줘")
    assert ask.kind == "chat" and "하중(N)" in ask.reply and "탄성계수" in ask.reply and s.results()["total"] == 1      # 임의 값을 정하지 않는다
    t = s.turn("강재 보에 1000N이면?")
    c = t.data["structure"]
    assert c["calc"]["state"] == "computed" and c["calc"]["source"].startswith("analytic:") and c["version"] == 2
    assert c["calc"]["max_deflection_mm"] == pytest.approx(1000 * 400 ** 3 / (48 * 200000 * (20 * 30 ** 3 / 12)), rel=1e-6)
    assert "기본 가정" in t.reply and "강재" in t.reply and "단순 지지" in t.reply
    svg, prov = s.structure_svg(c["id"])
    assert prov["computed"] is True and "변형 ×" in svg
    mod = s.turn("깊이를 40으로").data["structure"]
    assert mod["calc"] is None and s.result(c["id"])["stale"] is True                       # 구조가 바뀌면 옛 계산은 현재 구조에 붙지 않는다
    assert s.structure_svg(mod["id"])[1]["computed"] is False
    body = s._structure_body(c["id"])[1]
    assert {x["id"]: x["status"] for x in body["world"]["conditions"]} == {"cond.load": "user_input", "cond.youngs_modulus": "illustrative"}


def test_unsupported_calculations_are_explained_not_computed(tmp_path):
    s = sess(tmp_path, J(op="create", kind="cup", params={}), J(op="calculate", kind="cup", target="latest", conditions={"load_n": 5}),
             J(op="create", kind="pipe", params={}), J(op="calculate", kind="pipe", target="latest"))
    s.turn("컵 단면")
    t = s.turn("컵이 5분 만에 식어?")
    assert t.kind == "chat" and "지원하지 않습니다" in t.reply and "보 처짐" in t.reply and not any(ch.isdigit() for ch in t.reply.split("보 처짐")[0][-5:])
    s.turn("관")
    t2 = s.turn("관의 압력도 계산해줘")
    assert t2.kind == "chat" and "관" in t2.reply and "지원하지 않습니다" in t2.reply
    assert s.results()["total"] == 2


@pytest.mark.parametrize("req,msg", [(dict(op="create", kind="pipe", params={"color": 1}), "color"),
                                      (dict(op="create", kind="pipe", params={"radius": 0}), "0보다"),
                                      (dict(op="create", kind="pipe", params={"throat_radius": 30}), "수축부 반지름"),
                                      (dict(op="create", kind="beam", params={"load_at": 900}), "보 밖"),
                                      (dict(op="create", kind="cup", params={"fill": 2}), "fill")])
def test_invalid_structure_requests_are_refused_and_nothing_is_saved(tmp_path, req, msg):
    s = sess(tmp_path, J(**req))
    t = s.turn("반지름 -3, 가운데 30, 하중 위치 900, 물 높이 2, 색 1, 반지름 0 으로 만들어줘")
    assert t.kind == "refused" and msg in t.reply and s.results()["total"] == 0
    assert not (tmp_path / "structures").exists() or not list((tmp_path / "structures").iterdir())


def test_malformed_request_json_is_refused(tmp_path):
    for raw in ('{"structure": 3}', J(op="explode", kind="pipe"), J(op="create"), J(op="create", kind="gear")):
        s = sess(tmp_path / str(abs(hash(raw))), raw)
        assert s.turn("x").kind == "refused"


def test_unchanged_modify_does_not_create_a_version(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={}), J(op="modify", kind="pipe", target="latest", changes={"throat_radius": 10}))
    s.turn("관")
    t = s.turn("가운데 반지름 10")
    assert t.kind == "chat" and "이미 같아서" in t.reply and s.results()["total"] == 1


def test_flux_point_saves_structure_selection_and_restores_after_restart(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={}), J(op="modify", kind="pipe", target="latest", changes={"throat_radius": 8}))
    v1 = s.turn("관").data["structure"]
    v2 = s.turn("가운데 반지름 8").data["structure"]
    p = s.save_point("수정 뒤", {"result_id": v2["id"], "parts": ["pipe.fluid"]})
    assert p["subject"]["kind"] == "structure" and p["subject"]["target_id"] == v2["target_id"] and p["conditions"]["result_version"] == 2
    assert p["conditions"]["world_version"] == v2["world_version"] and p["selection"]["parts"] == ["pipe.fluid"]
    with pytest.raises(sc.StudioChatError, match="영역"):
        s.save_point("x", {"result_id": v2["id"], "parts": ["pipe.nothing"]})
    s.turn  # noqa: B018
    s2 = sc.StudioSession(Canned(), root=tmp_path, generator=NoGen())
    pts = s2.flux.page(0, 10)["points"]
    assert pts and pts[0]["selection"]["result_id"] == v2["id"] and pts[0]["conditions"]["params"]["throat_radius"] == 8.0
    r = s2.resume(pts[0]["id"])
    assert r["restore"]["selection"]["parts"] == ["pipe.fluid"] and not r["warnings"]
    assert s2.structure_svg(r["restore"]["selection"]["result_id"]) is not None
    assert s2.result(v1["id"])["stale"] is True                        # 이전 version은 보존


def test_changed_or_missing_file_is_not_served_as_the_same_result(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={}))
    r = s.turn("관").data["structure"]
    f = tmp_path / "structures" / (r["id"] + ".json")
    f.write_text(f.read_text(encoding="utf-8").replace('"radius":20', '"radius":21'), encoding="utf-8")
    assert s.structure_svg(r["id"]) is None and s.result(r["id"])["status"] == "changed"
    f.unlink()
    assert s.structure_svg(r["id"]) is None and s.result(r["id"])["status"] == "missing"


def test_results_are_recovered_from_files_when_conversation_record_is_lost(tmp_path):
    s = sess(tmp_path, J(op="create", kind="beam", params={}))
    r = s.turn("보").data["structure"]
    (tmp_path / "studio_chat.json").unlink()
    s2 = sc.StudioSession(Canned(), root=tmp_path, generator=NoGen())
    got = s2.results()["results"]
    assert len(got) == 1 and got[0]["id"] == r["id"] and got[0]["recovered"] is True and got[0]["target_id"] == r["target_id"]
    assert s2.structure_svg(r["id"]) is not None


def test_user_supplied_name_cannot_inject_markup(tmp_path):
    s = sess(tmp_path, J(op="create", kind="cup", params={}, name='"><script>alert(1)</script>'))
    r = s.turn("컵").data["structure"]
    svg, _ = s.structure_svg(r["id"])
    assert "<script" not in svg


def serve(tmp_path, *replies):
    srv = make_server(sess(tmp_path, *replies), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def get(port, path):
    c = http.client.HTTPConnection("127.0.0.1", port)
    c.request("GET", path)
    r = c.getresponse()
    return r.status, r.getheader("Content-Type"), r.read()


def test_server_serves_structure_svg_compare_and_results_over_http(tmp_path):
    srv, port = serve(tmp_path, J(op="create", kind="pipe", params={}), J(op="modify", kind="pipe", target="latest", changes={"throat_radius": 8}))
    try:
        c = http.client.HTTPConnection("127.0.0.1", port)
        out = []
        for text in ("관 단면", "가운데 8mm"):
            c.request("POST", "/api/turn", json.dumps({"text": text, "wait": True}), {"Content-Type": "application/json"})
            out.append(json.loads(c.getresponse().read()))
        v1, v2 = (o["turn"]["data"]["structure"] for o in out)
        st, ct, body = get(port, f"/api/structure/{v2['id']}/view.svg")
        assert st == 200 and ct == "image/svg+xml" and b'data-region="pipe.fluid"' in body
        assert get(port, f"/api/structure/{v2['id']}/thumb.svg")[0] == 200
        st, _, body = get(port, f"/api/structure/{v2['id']}/compare")
        assert st == 200 and json.loads(body)["changes"][0]["after"] == 8.0
        assert get(port, f"/api/structure/{v1['id']}/compare")[0] == 404
        st, _, body = get(port, f"/api/result/{v1['id']}/versions")
        assert st == 200 and [x["version"] for x in json.loads(body)["versions"]] == [1, 2]
        st, _, body = get(port, f"/api/structure/{v2['id']}/view.svg?scale=abc")
        assert st == 400
        st, _, body = get(port, "/api/results")
        assert {r["kind"] for r in json.loads(body)["results"]} == {"structure"}
        assert get(port, "/api/structure/str-999-aaaaaaaaaaaa/view.svg")[0] == 404
        assert get(port, "/physics")[0] == 200
    finally:
        srv.shutdown()
        srv.server_close()


def test_values_the_user_did_not_say_are_not_used_for_create(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={"length": 100, "wall": 2, "radius": 25}))
    t = s.turn("가운데가 좁은 관을 단면으로 보여줘, 반지름은 25mm")
    r = t.data["structure"]
    assert r["params"]["radius"] == 25.0 and r["params"]["length"] == 200.0 and r["params"]["wall"] == 3.0       # LLM이 지어낸 길이·벽은 버리고 기본값
    assert "말씀하지 않은 값" in t.reply and "길이" in t.reply and "벽 두께" in t.reply and r["dimension_status"] == "partial_user_input" and r["input_sources"] == {"radius": "user_stated"}
    s2 = sess(tmp_path / "b", J(op="create", kind="pipe", params={"length": 100}))
    r2 = s2.turn("관 단면").data["structure"]
    assert r2["dimension_status"] == "illustrative" and r2["params"]["length"] == 200.0


def test_modify_with_a_value_not_in_the_sentence_asks_instead_of_guessing(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={}), J(op="modify", kind="pipe", target="latest", changes={"throat_radius": 6}))
    s.turn("관")
    t = s.turn("가운데를 더 좁혀줘")
    assert t.kind == "chat" and "어떤 값으로" in t.reply and s.results()["total"] == 1


def test_unit_conversion_in_the_sentence_is_accepted(tmp_path):
    s = sess(tmp_path, J(op="create", kind="beam", params={"length": 500, "load_n": 2000}))
    r = s.turn("길이 0.5 m 보에 2 kN 하중").data["structure"]
    assert r["params"]["length"] == 500.0 and r["params"]["load_n"] == 2000.0


def test_calculation_conditions_not_in_the_sentence_are_not_used(tmp_path):
    s = sess(tmp_path, J(op="create", kind="beam", params={}), J(op="calculate", kind="beam", target="latest", conditions={"load_n": 999, "youngs_modulus_mpa": 200000}))
    s.turn("보 단면")
    t = s.turn("처짐 계산해줘")
    assert t.kind == "chat" and "확인하지 못해 계산하지 않았습니다" in t.reply and s.results()["total"] == 1


def test_capability_table_does_not_contradict_beam_deflection_support():
    from cont.dialogue.studio_chat import CAPABILITIES
    rows = {r[0]: r for r in CAPABILITIES}
    assert "보 처짐" in rows["구조 단면(컵·관·보)"][2]
    assert "예외" in rows["물리 계산·그래프"][2] and "보 처짐" in rows["물리 계산·그래프"][2]    # 실제 LLM이 이 모순 때문에 보 처짐 계산을 거절했다


def test_modulus_number_invented_by_llm_is_ignored_and_material_name_is_used(tmp_path):
    s = sess(tmp_path, J(op="create", kind="beam", params={}),
             J(op="calculate", kind="beam", target="latest", conditions={"load_n": 1000, "youngs_modulus_mpa": 123456}, material="steel"))
    s.turn("강재 보 단면")
    t = s.turn("보 가운데에 1000N 하중이 걸리면 처짐을 계산해줘")
    r = t.data["structure"]
    assert r["calc"]["inputs"]["E"] == 200000.0 and "기본 가정값" in t.reply       # 지어낸 123456이 아니라 재질 표의 값


def test_modulus_invented_without_material_asks_for_material_or_value(tmp_path):
    s = sess(tmp_path, J(op="create", kind="beam", params={}),
             J(op="calculate", kind="beam", target="latest", conditions={"load_n": 1000, "youngs_modulus_mpa": 123456}))
    s.turn("보 단면")
    t = s.turn("보에 1000N 하중이 걸리면 처짐을 계산해줘")
    assert t.kind == "chat" and "탄성계수" in t.reply and s.results()["total"] == 1


def test_material_name_inside_conditions_is_treated_as_material(tmp_path):
    s = sess(tmp_path, J(op="create", kind="beam", params={}),
             J(op="calculate", kind="beam", target="latest", conditions={"load_n": 1000, "material": "steel"}))
    s.turn("강재 보 단면")
    t = s.turn("보 가운데에 1000N 하중이 걸리면 처짐을 계산해줘")
    assert t.data["structure"]["calc"]["inputs"]["E"] == 200000.0 and "기본 가정값" in t.reply


def test_viewer_has_visible_calc_strip_that_states_assumptions():
    from cont.view.result_viewer import HTML, JS
    assert 'id="vwcalc"' in HTML and "calcStrip" in JS and "시험값이 아닙니다" in JS and "calc:r.calc||null" in JS
    assert " MPa" not in JS and "탄성계수(MPa)" in JS           # 단위 문구가 모의 화면 검사에 걸리지 않게 라벨로 쓴다


def test_prompt_states_term_mapping_that_real_llm_got_wrong():
    from cont.dialogue.studio_structure import STRUCT_RULE
    assert "throat_radius" in STRUCT_RULE and "가운데·좁은 곳·수축부 반지름" in STRUCT_RULE and "하나 더" in STRUCT_RULE


def test_default_studio_screen_offers_example_chips_that_only_fill_the_input():
    from cont.dialogue.serve_studio import PAGE
    assert "function emptyState" in PAGE and "무엇을 함께 살펴볼까요?" in PAGE and "컵·관·보의 2D 단면과 보 처짐 계산만" not in PAGE and "보내기를 눌러야 실행" in PAGE
    assert "i.value=t;i.focus()" in PAGE and ".click()" not in PAGE[PAGE.index("function emptyState"):PAGE.index("function card(")]   # 예시를 눌러도 자동 전송하지 않는다
    assert "3D 회전·재생은 이 결과에 연결되어 있지 않습니다" not in PAGE[PAGE.index("function emptyState"):PAGE.index("function card(")]     # 첫 화면에는 기능 제한 문구를 두지 않는다


def test_followup_after_a_question_keeps_the_value_the_user_said_before(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={}), J(op="create", kind="pipe", params={}),
             J(op="modify", kind="pipe", target=None, changes={"throat_radius": 5}),
             J(op="modify", kind="pipe", target="target.pipe.001", changes={"throat_radius": 5}))
    s.turn("관 단면")
    s.turn("관 하나 더")
    ask = s.turn("관 가운데 반지름을 5mm로 바꿔줘")
    assert ask.kind == "chat" and "중 어느 것" in ask.reply
    t = s.turn("관 1이야")                                                  # 이 문장에는 숫자가 없지만 앞서 사용자가 5mm라고 말했다
    r = t.data["structure"]
    assert r["target_id"] == "target.pipe.001" and r["version"] == 2 and r["params"]["throat_radius"] == 5.0


def test_pending_request_keeps_only_values_from_the_original_sentence(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={}), J(op="create", kind="pipe", params={}),
             J(op="modify", kind="pipe", target=None, changes={"throat_radius": 7}))                # LLM이 말하지 않은 7을 냈다
    s.turn("관 단면")
    s.turn("관 하나 더")
    s.turn("관 가운데 반지름을 5mm로 바꿔줘")
    t = s.turn("관 1이야")
    assert t.kind == "chat" and "어떤 값으로" in t.reply and s.results()["total"] == 2


def test_pending_choice_buttons_name_the_targets_without_internal_ids(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={}), J(op="create", kind="pipe", params={}), J(op="modify", kind="pipe", target=None, changes={"throat_radius": 5}))
    s.turn("관 단면")
    s.turn("관 하나 더")
    ask = s.turn("가운데 반지름을 5mm로")
    assert [c["label"] for c in ask.data["choices"]] == ["관 1", "관 2"] and "target." not in ask.reply


def test_target_numbers_and_other_items_do_not_leak_into_dimensions():
    from cont.dialogue import studio_structure as sst
    kept, dropped, ev = sst.ground_items({"wall": 5, "load_n": 1000, "radius": 5, "height": 1}, "관 1, 벽 두께 5mm, 하중 1000N")
    assert kept == {"wall": 5, "load_n": 1000} and set(dropped) == {"radius", "height"}
    assert [e["item"] for e in ev] == ["wall", "load_n"] and ev[0]["phrase"].startswith("벽 두께")


def test_unit_kind_must_match_the_item():
    from cont.dialogue import studio_structure as sst
    assert sst.ground_items({"wall": 5}, "벽 두께 5N")[0] == {}
    assert sst.ground_items({"radius": 20}, "관 1 반지름 2cm")[0] == {"radius": 20}
    assert sst.ground_items({"load_n": 2000}, "하중 2kN")[0] == {"load_n": 2000}


def test_vague_relative_change_is_not_recorded_as_user_input_but_proposed(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={}), J(op="modify", kind="pipe", target="latest", scale={"throat_radius": 0.8}),
             J(op="modify", kind="pipe", target="latest", changes={"throat_radius": 8}))
    s.turn("관")
    t = s.turn("조금 좁혀줘")
    assert t.kind == "chat" and s.results()["total"] == 1 and "8mm" in t.reply
    assert t.data["choices"][0]["text"].endswith("8mm로 바꿔줘")
    t2 = s.turn(t.data["choices"][0]["text"])                  # 선택 문장은 숫자를 직접 말한 것이다
    assert t2.data["structure"]["params"]["throat_radius"] == 8.0


def test_partial_input_marks_only_stated_items(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={"radius": 25}), J(op="modify", kind="pipe", target="latest", changes={"wall": 4}))
    r1 = s.turn("반지름 25mm 관").data["structure"]
    assert r1["dimension_status"] == "partial_user_input" and r1["input_sources"] == {"radius": "user_stated"}
    r2 = s.turn("벽 두께 4mm로").data["structure"]
    assert r2["input_sources"] == {"radius": "user_stated", "wall": "user_stated"} and r2["evidence"][0]["item"] == "wall"


def _two_pipes(tmp_path, *modify):
    s = sess(tmp_path, J(op="create", kind="pipe", params={}), J(op="create", kind="pipe", params={}), *modify)
    s.turn("관 단면")
    s.turn("관 하나 더")
    return s


def test_target_picked_by_the_llm_but_not_named_by_the_user_is_asked_not_applied(tmp_path):
    s = _two_pipes(tmp_path, J(op="modify", kind="pipe", target="target.pipe.001", changes={"throat_radius": 5}))
    t = s.turn("관 가운데 반지름을 5mm로 바꿔줘")                     # 실제 LLM이 사용자가 말하지 않은 관 1을 스스로 고른 경우
    assert t.kind == "chat" and "중 어느 것" in t.reply and s.results()["total"] == 2


def test_latest_without_a_recency_word_is_asked_when_two_same_kind_exist(tmp_path):
    s = _two_pipes(tmp_path, J(op="modify", kind="pipe", target="latest", changes={"throat_radius": 5}))
    t = s.turn("관 가운데 반지름을 5mm로 바꿔줘")
    assert t.kind == "chat" and "중 어느 것" in t.reply and s.results()["total"] == 2


def test_recency_word_or_name_or_ordinal_resolves_the_target(tmp_path):
    s = _two_pipes(tmp_path, J(op="modify", kind="pipe", target="latest", changes={"throat_radius": 5}),
                   J(op="modify", kind="pipe", target="target.pipe.001", changes={"throat_radius": 6}),
                   J(op="modify", kind="pipe", target="target.pipe.001", changes={"throat_radius": 7}))
    assert s.turn("방금 만든 관 가운데 반지름을 5mm로").data["structure"]["target_id"] == "target.pipe.002"
    assert s.turn("관 1 가운데 반지름을 6mm로").data["structure"]["target_id"] == "target.pipe.001"
    assert s.turn("첫 번째 관 가운데 반지름을 7mm로").data["structure"]["target_id"] == "target.pipe.001"


class ByText:
    """마지막 사용자 말의 숫자로 수정 요청을 만든다(동시에 들어온 두 요청의 호출 순서와 무관하게 맞게 답한다)."""
    name = model = "bytext"

    def complete(self, messages, **opts):
        last = [m for m in messages if m.role == "user"][-1].content
        if "단면" in last:
            return LLMResponse(J(op="create", kind="pipe", params={}), "bytext", "bytext")
        n = int(next(w for w in last.replace("mm", " ").split() if w.isdigit()))
        return LLMResponse(J(op="modify", kind="pipe", target="latest", changes={"throat_radius": n}), "bytext", "bytext")


def test_two_windows_editing_the_same_pipe_at_once_never_lose_or_duplicate_a_version(tmp_path):
    srv = make_server(sc.StudioSession(ByText(), root=tmp_path, generator=NoGen()), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    try:
        def post(text, out):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
            c.request("POST", "/api/turn", json.dumps({"text": text, "wait": True}), {"Content-Type": "application/json"})
            out.append(json.loads(c.getresponse().read()))
        first = []
        post("관 단면", first)
        outs: list = [[], []]
        ts = [threading.Thread(target=post, args=(t, o)) for t, o in (("가운데 8mm", outs[0]), ("가운데 6mm", outs[1]))]
        [t.start() for t in ts]
        [t.join() for t in ts]
        st, _, body = get(port, "/api/results?limit=50")
        res = json.loads(body)["results"]
        assert sorted(r["version"] for r in res) == [1, 2, 3]                       # 둘 다 저장됐고 version이 겹치지 않는다
        assert sum(1 for r in res if r["latest"]) == 1 and next(r for r in res if r["latest"])["version"] == 3
        by_v = {r["version"]: r for r in res}
        assert by_v[2]["parent"] == by_v[1]["id"] and by_v[3]["parent"] == by_v[2]["id"]
        assert {by_v[2]["params"]["throat_radius"], by_v[3]["params"]["throat_radius"]} == {8.0, 6.0}
    finally:
        srv.shutdown()


def test_result_card_shows_version_state_from_the_cards_in_the_same_conversation():
    from cont.dialogue.serve_studio import PAGE
    assert "function verState" in PAGE and "이전 버전 · 더 새 version이 있음" in PAGE and "최신 version" in PAGE
    assert "x.target_id===r.target_id&&x.version>r.version" in PAGE


def _stale_session(tmp_path):
    return sess(tmp_path, J(op="create", kind="pipe", params={}),
                J(op="modify", kind="pipe", target="latest", changes={"throat_radius": 8}),          # 창 A의 수정
                J(op="modify", kind="pipe", target="latest", changes={"wall": 4}))                    # 창 B의 낡은 화면에서 낸 수정


def test_edit_from_a_stale_view_is_not_applied_silently_and_offers_latest_or_branch(tmp_path):
    s = _stale_session(tmp_path)
    v1 = s.turn("관").data["structure"]
    v2 = s.turn("가운데 반지름 8mm로", {"seen": {v1["target_id"]: 1}}).data["structure"]          # 창 A
    assert v2["version"] == 2
    t = s.turn("벽 두께를 4mm로", {"seen": {v1["target_id"]: 1}})                                 # 창 B는 아직 version 1을 보고 있다
    assert t.kind == "chat" and s.results()["total"] == 2 and "version 1" in t.reply and "version 2" in t.reply and "가운데(수축부) 반지름" in t.reply
    assert [c["resolve"]["mode"] for c in t.data["choices"]] == ["latest", "branch"] and t.data["conflict"]["current_version"] == 2


def test_stale_choice_latest_applies_to_current_version(tmp_path):
    s = _stale_session(tmp_path)
    v1 = s.turn("관").data["structure"]
    s.turn("가운데 반지름 8mm로", {"seen": {v1["target_id"]: 1}})
    c = s.turn("벽 두께를 4mm로", {"seen": {v1["target_id"]: 1}}).data["choices"][0]
    r = s.turn(c["text"], {"resolve": c["resolve"]}).data["structure"]
    assert r["version"] == 3 and r["params"]["throat_radius"] == 8.0 and r["params"]["wall"] == 4.0 and r["parent"].startswith("str-002")


def test_stale_choice_branch_applies_to_the_viewed_version_and_keeps_latest(tmp_path):
    s = _stale_session(tmp_path)
    v1 = s.turn("관").data["structure"]
    v2 = s.turn("가운데 반지름 8mm로", {"seen": {v1["target_id"]: 1}}).data["structure"]
    c = s.turn("벽 두께를 4mm로", {"seen": {v1["target_id"]: 1}}).data["choices"][1]
    r = s.turn(c["text"], {"resolve": c["resolve"]}).data["structure"]
    assert r["parent"] == v1["id"] and r["params"]["throat_radius"] == v1["params"]["throat_radius"] and r["params"]["wall"] == 4.0
    assert r["branch_from"]["version"] == 1 and s.results()["total"] == 3 and any(x["id"] == v2["id"] for x in s._all_results())     # 최신 version은 지워지지 않는다


def test_matching_seen_version_applies_normally_and_missing_seen_is_not_checked(tmp_path):
    s = _stale_session(tmp_path)
    v1 = s.turn("관").data["structure"]
    assert s.turn("가운데 반지름 8mm로", {"seen": {v1["target_id"]: 1}}).data["structure"]["version"] == 2
    assert s.turn("벽 두께를 4mm로", {"seen": {v1["target_id"]: 2}}).data["structure"]["version"] == 3


def test_http_stale_window_gets_choices_and_branch_choice_keeps_both_versions(tmp_path):
    srv = make_server(sc.StudioSession(ByText(), root=tmp_path, generator=NoGen()), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    try:
        def post(body):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
            c.request("POST", "/api/turn", json.dumps({**body, "wait": True}), {"Content-Type": "application/json"})
            r = c.getresponse()
            return r.status, json.loads(r.read())
        _, a = post({"text": "관 단면"})
        tid = a["turn"]["data"]["structure"]["target_id"]
        assert post({"text": "가운데 8mm", "seen": {tid: 1}})[1]["turn"]["data"]["structure"]["version"] == 2       # 창 A
        _, b = post({"text": "가운데 6mm", "seen": {tid: 1}})                                                         # 창 B(낡은 화면)
        ch = b["turn"]["data"]["choices"]
        assert b["turn"]["kind"] == "chat" and b["turn"]["data"]["conflict"]["current_version"] == 2
        _, r = post({"text": ch[1]["text"], "resolve": ch[1]["resolve"], "seen": {tid: 1}})
        s = r["turn"]["data"]["structure"]
        assert s["branch_from"]["version"] == 1 and s["params"]["throat_radius"] == 6.0
        st, _, body = get(port, "/api/results?limit=50")
        assert sorted(x["version"] for x in json.loads(body)["results"]) == [1, 2, 3]
        assert post({"text": "x", "seen": {tid: "2"}})[0] == 400 and post({"text": "x", "resolve": {"id": "a", "mode": "zzz"}})[0] == 400
    finally:
        srv.shutdown()


def test_unit_kind_grounds_force_without_item_word_but_never_other_quantities():
    from cont.dialogue import studio_structure as sst
    kept, dropped, ev = sst.ground_items({"load_n": 1000}, "중앙에 1000N을 걸어줘")
    assert kept == {"load_n": 1000} and ev[0]["link"] == "unit_kind" and ev[0]["unit"] == "N"
    assert sst.ground_items({"load_n": 1000}, "중앙에 5kN을 걸어줘")[0] == {}                  # 값이 다르면 쓰지 않는다
    assert sst.ground_items({"wall": 5}, "5N")[0] == {}                                        # 힘 단위는 벽 두께가 될 수 없다
    assert sst.ground_items({"load_n": 1000, "youngs_modulus_mpa": 1000}, "1000N")[0] == {"load_n": 1000}   # 같은 숫자라도 단위 종류가 맞는 항목에만


def test_modify_from_unset_value_does_not_crash_and_says_unset(tmp_path):
    s = sess(tmp_path, J(op="create", kind="beam", params={}), J(op="modify", kind="beam", target="latest", changes={"load_n": 500}))
    s.turn("보 만들어줘")
    t = s.turn("하중을 500N으로 바꿔줘")
    assert t.kind == "structure" and "하중(N) 없음→500" in t.reply or "하중(N) 200→500" in t.reply


def test_reviewer_counterexamples_are_rejected_and_units_convert_by_physical_quantity():
    from cont.dialogue import studio_structure as sst
    assert sst.ground_items({"radius": 5, "load_n": 1000}, "관 1의 반지름을 5mm로 바꿔줘.")[:2] == ({"radius": 5}, {"load_n": 1000})     # 대상 번호·다른 항목의 숫자가 새지 않는다
    assert sst.ground_items({"load_n": 5000, "length": 5}, "하중을 5kN으로 바꿔줘.")[:2] == ({"load_n": 5000}, {"length": 5})
    assert sst.ground_items({"length": 5}, "길이를 -5mm로 바꿔줘.")[0] == {}                                                          # 음수 부호를 양수로 읽지 않는다
    assert sst.ground_items({"length": 2000, "width": 15}, "길이 2m, 폭 1.5cm")[0] == {"length": 2000, "width": 15}
    assert "안쪽 반지름" in sst.STRUCT_RULE and "바깥쪽 몸체" not in sst.STRUCT_RULE and sst.LABELS["radius"] == "안쪽 반지름"


def test_negative_value_from_llm_is_refused_not_saved(tmp_path):
    s = sess(tmp_path, J(op="create", kind="pipe", params={"length": -5}))
    t = s.turn("길이 -5mm 관을 만들어줘")
    assert t.kind == "refused" and s.results()["total"] == 0

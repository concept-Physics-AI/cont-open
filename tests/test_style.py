"""ConT 스타일 최소판: ID·버전을 실제 생성 조건으로 바꾸고 기록한다. 구조·계산 결과 표현은 생성 모델로 만들지 않는다."""
import pytest

from cont_models.generation import ImageRequest, StyleError, apply_style, compose_style, get_generator


def test_style_turns_into_prompt_and_negative_and_is_recorded():
    sp = compose_style("a cooling coffee cup with rising heat", "blurry")
    assert sp.style == "cont-clean@2" and sp.base_prompt == "a cooling coffee cup with rising heat"
    assert sp.prompt.startswith("refined three-dimensional technical product render of a cooling coffee cup")
    assert "white studio background" in sp.prompt and "matte" in sp.prompt and "no numbers" in sp.prompt
    assert "flat vector" not in sp.prompt and "cross-section" not in sp.prompt     # 단면은 요청할 때만
    assert "flat vector" in sp.negative and "grey background" in sp.negative
    assert sp.negative.startswith("blurry, ") and "color bar" in sp.negative and "legend" in sp.negative
    rec = sp.record()
    assert rec["final_prompt"] == sp.prompt and rec["base_prompt"] == sp.base_prompt and len(rec["style_fingerprint"]) == 12
    assert "계산 근거가 아니다" in rec["evidence"]


def test_apply_style_keeps_everything_else_and_does_not_mutate():
    req = ImageRequest(prompt="a pipe with flowing water", seed=7, steps=12, width=512, height=512)
    new, sp = apply_style(req)
    assert (new.seed, new.steps, new.width, new.height) == (7, 12, 512, 512)
    assert new.style == "cont-clean@2" and new.prompt == sp.prompt and req.prompt == "a pipe with flowing water" and req.style == ""
    res = get_generator("fake").generate(new)
    assert res.params["request"]["style"] == "cont-clean@2"


@pytest.mark.parametrize("rep", ["structure", "result"])
def test_structure_and_result_are_not_drawn_by_the_generator(rep):
    with pytest.raises(StyleError, match="렌더러"):
        compose_style("beam bending", representation=rep)


def test_unknown_style_representation_and_empty_prompt():
    with pytest.raises(StyleError):
        compose_style("x", style_id="nope")
    with pytest.raises(StyleError):
        compose_style("x", representation="other")
    with pytest.raises(StyleError):
        compose_style("  ")


def test_fingerprint_changes_when_the_style_text_changes(tmp_path):
    import shutil, yaml
    shutil.copytree("config", tmp_path / "config")
    a = compose_style("x", config_dir=tmp_path / "config").fingerprint
    f = tmp_path / "config" / "models" / "generation" / "styles.yaml"
    d = yaml.safe_load(f.read_text(encoding="utf-8"))
    d["styles"]["cont-clean"]["versions"][2]["suffix"] += ", extra"
    f.write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
    assert compose_style("x", config_dir=tmp_path / "config").fingerprint != a


def test_studio_applies_style_only_when_asked_and_records_timings(tmp_path):
    from cont.dialogue.studio_chat import StudioSession

    class LLM:
        name, model = "echo", "echo"

        def complete(self, messages, **kw):
            from cont_models.llm.base import LLMResponse
            return LLMResponse(text='{"make_image": {"prompt": "a cooling cup of coffee"}}', provider="echo", model="echo")

    plain = StudioSession(LLM(), root=tmp_path / "a", generator=get_generator("fake"))
    styled = StudioSession(LLM(), root=tmp_path / "b", generator=get_generator("fake"), image_style="cont-clean")
    for s in (plain, styled):
        t = s.turn("커피잔이 식는 그림")
        assert t.kind == "image", t.reply
    rp, rs = plain.turns[-1].data["image"], styled.turns[-1].data["image"]
    assert "style" not in rp and rp["timings"]["llm_s"] >= 0 and "gpu_swap_s" in rp["timings"] and "save_s" in rp["timings"]
    assert rs["style"]["style"] == "cont-clean@2" and rs["style"]["base_prompt"] == "a cooling cup of coffee"
    assert rs["style"]["final_prompt"].startswith("refined three-dimensional") and rs["params"]["request"]["style"] == "cont-clean@2"
    assert rs["sha256"] != rp["sha256"]


def test_cutaway_only_when_requested_and_unknown_option_rejected():
    plain = compose_style("a pipe")
    cut = compose_style("a pipe", options=("cutaway",))
    assert "cross-section" not in plain.prompt and "cut-away cross-section" in cut.prompt
    assert plain.fingerprint == cut.fingerprint                       # 규칙 지문은 같고, 선택은 최종 프롬프트에 남는다
    with pytest.raises(StyleError, match="option"):
        compose_style("a pipe", options=("x-ray",))


def test_old_version_is_kept_and_reproducible():
    v1 = compose_style("a cup", version=1)
    assert v1.style == "cont-clean@1" and "flat vector look" in v1.prompt and "readable cut-away cross-section" in v1.prompt
    assert v1.fingerprint == "23db312ebf46"          # 옛 버전 지문이 그대로다
    assert compose_style("a cup").style == "cont-clean@2"
    with pytest.raises(StyleError, match="version 9"):
        compose_style("a cup", version=9)


def test_diagram_style_is_separate_and_flat():
    d = compose_style("a pipe cross-section", style_id="cont-diagram")
    assert d.style == "cont-diagram@1" and "flat vector look" in d.prompt and "three-dimensional render" in d.negative


def test_vivid_style_is_a_separate_style_and_does_not_change_clean_v2():
    v = compose_style("a cup", style_id="cont-vivid")
    assert v.style == "cont-vivid@1" and "cyan and blue" in v.prompt and "orange accent" in v.prompt and "dark background" in v.negative
    assert compose_style("a cup").style == "cont-clean@2"                              # 기본 스타일은 그대로 cont-clean@2다
    assert compose_style("a cup", version=2).fingerprint == "e7c96280d683"              # cont-clean@2 문구가 바뀌지 않았다
    assert compose_style("a cup", version=1).fingerprint == "23db312ebf46"
    assert "cut-away" in compose_style("a cup", style_id="cont-vivid", options=("cutaway",)).prompt
    assert compose_style("a cup", style_id="cont-vivid").fingerprint != compose_style("a cup").fingerprint


@pytest.mark.parametrize("rep", ["structure", "result"])
def test_vivid_style_also_refuses_structure_and_result(rep):
    with pytest.raises(StyleError):
        compose_style("a pipe", style_id="cont-vivid", representation=rep)

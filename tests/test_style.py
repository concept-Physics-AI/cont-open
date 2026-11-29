"""ConT 스타일 최소판: ID·버전을 실제 생성 조건으로 바꾸고 기록한다. 구조·계산 결과 표현은 생성 모델로 만들지 않는다."""
import pytest

from cont.generation import ImageRequest, StyleError, apply_style, compose_style, get_generator


def test_style_turns_into_prompt_and_negative_and_is_recorded():
    sp = compose_style("a cooling coffee cup with rising heat", "blurry")
    assert sp.style == "cont-clean@1" and sp.base_prompt == "a cooling coffee cup with rising heat"
    assert sp.prompt.startswith("clean technical explanatory illustration of a cooling coffee cup")
    assert "white background" in sp.prompt and "no numbers" in sp.prompt
    assert sp.negative.startswith("blurry, ") and "color bar" in sp.negative and "legend" in sp.negative
    rec = sp.record()
    assert rec["final_prompt"] == sp.prompt and rec["base_prompt"] == sp.base_prompt and len(rec["style_fingerprint"]) == 12
    assert "계산 근거가 아니다" in rec["evidence"]


def test_apply_style_keeps_everything_else_and_does_not_mutate():
    req = ImageRequest(prompt="a pipe with flowing water", seed=7, steps=12, width=512, height=512)
    new, sp = apply_style(req)
    assert (new.seed, new.steps, new.width, new.height) == (7, 12, 512, 512)
    assert new.style == "cont-clean@1" and new.prompt == sp.prompt and req.prompt == "a pipe with flowing water" and req.style == ""
    res = get_generator("fake").generate(new)
    assert res.params["request"]["style"] == "cont-clean@1"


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
    f = tmp_path / "config" / "generation" / "styles.yaml"
    d = yaml.safe_load(f.read_text(encoding="utf-8"))
    d["styles"]["cont-clean"]["suffix"] += ", extra"
    f.write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
    assert compose_style("x", config_dir=tmp_path / "config").fingerprint != a


def test_studio_applies_style_only_when_asked_and_records_timings(tmp_path):
    from cont.dialogue.studio_chat import StudioSession

    class LLM:
        name, model = "echo", "echo"

        def complete(self, messages, **kw):
            from cont.llm.base import LLMResponse
            return LLMResponse(text='{"make_image": {"prompt": "a cooling cup of coffee"}}', provider="echo", model="echo")

    plain = StudioSession(LLM(), root=tmp_path / "a", generator=get_generator("fake"))
    styled = StudioSession(LLM(), root=tmp_path / "b", generator=get_generator("fake"), image_style="cont-clean")
    for s in (plain, styled):
        t = s.turn("커피잔이 식는 그림")
        assert t.kind == "image", t.reply
    rp, rs = plain.turns[-1].data["image"], styled.turns[-1].data["image"]
    assert "style" not in rp and rp["timings"]["llm_s"] >= 0 and "gpu_swap_s" in rp["timings"] and "save_s" in rp["timings"]
    assert rs["style"]["style"] == "cont-clean@1" and rs["style"]["base_prompt"] == "a cooling cup of coffee"
    assert rs["style"]["final_prompt"].startswith("clean technical") and rs["params"]["request"]["style"] == "cont-clean@1"
    assert rs["sha256"] != rp["sha256"]

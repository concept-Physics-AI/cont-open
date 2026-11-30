"""이미지 요청 계약: 참조·마스크·대상 버전·스타일 버전. 지원하지 않는 공급자는 조용히 텍스트 생성으로 낮추지 않고 거절한다."""
import hashlib

import pytest

from cont_models.generation import (GenerationError, ImageMask, ImageRef, ImageRequest, UnsupportedRequest, get_generator)
from cont_models.generation.base import request_record

import struct, zlib


def make_png(w, h):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00" * (h * (w + 1)))) + chunk(b"IEND", b"")


PNG = make_png(64, 32)
H = hashlib.sha256(PNG).hexdigest()


def ref(role="subject"):
    return ImageRef(sha256=H, role=role, png=PNG)


def test_default_request_is_unchanged():
    r = ImageRequest(prompt="냉각판")
    assert r.mode == "create" and r.references == () and r.mask is None and r.target == "" and r.style == ""
    res = get_generator("fake").generate(r)
    assert "request" not in res.params


def test_target_and_style_are_recorded_with_the_result():
    res = get_generator("fake").generate(ImageRequest(prompt="냉각판", target="obj-001@a1b2", style="cont-clean@1"))
    rec = res.record()["params"]["request"]
    assert rec["target"] == "obj-001@a1b2" and rec["style"] == "cont-clean@1" and rec["mode"] == "create"


@pytest.mark.parametrize("mode", ["reference", "edit"])
def test_fake_and_sdxl_refuse_reference_and_edit(mode):
    req = ImageRequest(prompt="유로를 넓힌다", mode=mode, references=(ref(),))
    for name in ("fake", "sdxl"):
        gen = get_generator(name)
        with pytest.raises(UnsupportedRequest) as e:
            gen.generate(req)                   # sdxl은 모델을 불러오기 전에 거절한다(불러오면 오래 걸리고 실패한다)
        assert mode in str(e.value) and gen.name in str(e.value)


def test_mask_is_refused_even_when_edit_is_declared():
    class EditOnly:
        name, capabilities = "edit_only", frozenset({"create", "reference", "edit"})
    from cont_models.generation import ensure_supported
    req = ImageRequest(prompt="x", mode="edit", references=(ref(),), mask=ImageMask(rect=(0.1, 0.1, 0.5, 0.5)))
    with pytest.raises(UnsupportedRequest, match="mask"):
        ensure_supported(EditOnly(), req)
    ensure_supported(EditOnly(), ImageRequest(prompt="x", mode="edit", references=(ref(),)))


@pytest.mark.parametrize("kw", [
    dict(mode="bogus"), dict(mode="create", references=(ref(),)), dict(mode="reference"), dict(mode="edit"),
    dict(mode="edit", references=(ref("style"),)), dict(mode="edit", references=(ref(), ref())),
    dict(mode="reference", references=(ref(),), mask=ImageMask(rect=(0, 0, 1, 1))),
    dict(target="obj-001"), dict(style="@1"), dict(target="obj-001@"),
])
def test_bad_combinations_are_rejected(kw):
    with pytest.raises(GenerationError):
        ImageRequest(prompt="x", **kw)


@pytest.mark.parametrize("make", [
    lambda: ImageRef(sha256="abc"), lambda: ImageRef(sha256=H, role="bogus"), lambda: ImageRef(sha256="0" * 64, png=PNG),
    lambda: ImageMask(), lambda: ImageMask(sha256=H, rect=(0, 0, 1, 1)), lambda: ImageMask(rect=(0.5, 0.1, 0.4, 0.9)),
    lambda: ImageMask(rect=(0, 0, 1.2, 1)),
])
def test_bad_refs_and_masks_are_rejected(make):
    with pytest.raises(GenerationError):
        make()


def test_request_record_names_references_by_hash_without_bytes():
    rec = request_record(ImageRequest(prompt="x", mode="edit", references=(ref(),), mask=ImageMask(rect=(0, 0, .5, .5)), style="s@1"))
    assert rec["references"] == [{"sha256": H, "role": "subject", "result_id": ""}] and rec["mask"]["rect"] == (0, 0, .5, .5)
    assert PNG.decode("latin1") not in repr(rec)


def test_mask_image_hash_and_bytes_are_checked():
    mpng = make_png(64, 32)
    mh = hashlib.sha256(mpng).hexdigest()
    assert ImageMask(sha256=mh, png=mpng).sha256 == mh
    with pytest.raises(GenerationError, match="do not match"):
        ImageMask(sha256="0" * 64, png=mpng)
    with pytest.raises(GenerationError, match="64 lowercase"):
        ImageMask(sha256="ABC")
    notpng = b"hello" * 8
    with pytest.raises(GenerationError, match="PNG"):
        ImageMask(sha256=hashlib.sha256(notpng).hexdigest(), png=notpng)


def test_mask_must_have_the_originals_size_no_resize():
    ok = make_png(64, 32)
    ImageRequest(prompt="x", mode="edit", references=(ref(),), mask=ImageMask(sha256=hashlib.sha256(ok).hexdigest(), png=ok))
    for w, h in ((32, 64), (128, 64), (64, 33)):                 # 회전·확대·1픽셀 차이 모두 거절
        bad = make_png(w, h)
        with pytest.raises(GenerationError, match="differs"):
            ImageRequest(prompt="x", mode="edit", references=(ref(),), mask=ImageMask(sha256=hashlib.sha256(bad).hexdigest(), png=bad))

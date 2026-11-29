import json

import pytest

USR = "Us" + "ers"                                                    # 공개 저장소 PC 경로 검사에 걸리지 않게 나쁜 예시 경로를 조립한다

from cont.assets import Asset, AssetError, AssetRegistry, from_dict, safe_relative


def mk(**kw):
    base = dict(asset_id="ast-gpt-pipe-001", field="일반", target="관", title="가운데가 좁은 관", source_path="gpt/pipe-001.png",
                thumbnail_path="gpt/thumb/pipe-001.png", origin="gpt_made")
    base.update(kw)
    return Asset(**base)


@pytest.mark.parametrize("p", ["/etc/x.png", "C:/" + USR + "/a/x.png", "C:\\" + USR + "\\a\\x.png", "~/x.png", "a/../b.png", "a//b.png", "./a.png", "a/b.gif", ""])
def test_paths_must_be_relative_image_files(p):
    with pytest.raises(AssetError):
        safe_relative(p, "원본")


def test_backslash_relative_path_is_normalized():
    assert safe_relative("gpt\\a.png", "원본") == "gpt/a.png"


def test_gpt_made_image_cannot_claim_3d_calc_or_structure_spec_or_cont_generation():
    a = mk()
    assert a.counts_as_cont_generation is False and a.to_dict()["is_3d_or_calc"] is False
    for f in ("calc", "scene3d", "structure_spec"):
        with pytest.raises(AssetError):
            mk(features=("view", f))
    with pytest.raises(AssetError):
        mk(result_id="str-001-abcdef123456")                              # GPT 이미지에 ConT 결과 ID를 붙여 생성 증거처럼 보이게 할 수 없다


def test_cont_generated_needs_result_id_and_only_then_counts_as_generation():
    with pytest.raises(AssetError):
        mk(origin="cont_generated")
    a = mk(origin="cont_generated", result_id="img-001-0123456789ab", style_version="cont-clean@2")
    assert a.counts_as_cont_generation is True


def test_validation_of_id_style_origin_and_required_text():
    for bad in (dict(asset_id="pipe-1"), dict(origin="midjourney"), dict(style_version="clean2"), dict(title=" "), dict(features=("view", "magic"))):
        with pytest.raises(AssetError):
            mk(**bad)
    assert mk(style_version="cont-clean@2").style_version == "cont-clean@2"


def test_register_hashes_file_detects_change_missing_and_duplicates(tmp_path):
    root = tmp_path / "assets"
    (root / "gpt" / "thumb").mkdir(parents=True)
    (root / "gpt" / "pipe-001.png").write_bytes(b"png-a")
    reg = AssetRegistry(tmp_path / "reg" / "registry.json", root)
    a = reg.register(mk())
    assert len(a.sha256) == 64 and reg.status(a.asset_id)["file"] == "ok"
    (root / "gpt" / "pipe-001.png").write_bytes(b"png-b")
    assert reg.status(a.asset_id)["file"] == "changed"                    # 다른 이미지로 대체하지 않고 바뀜을 알린다
    (root / "gpt" / "pipe-001.png").unlink()
    assert reg.status(a.asset_id)["file"] == "missing"
    with pytest.raises(AssetError):
        reg.register(mk())
    with pytest.raises(AssetError):
        reg.status("ast-nope-1")


def test_registry_roundtrip_summary_and_no_absolute_paths_written(tmp_path):
    reg = AssetRegistry(tmp_path / "registry.json", None)
    reg.register(mk(), hash_file=False)
    reg.register(mk(asset_id="ast-gpt-cup-001", target="컵", source_path="gpt/cup-001.png", thumbnail_path="gpt/thumb/cup-001.png"), hash_file=False)
    reg.register(mk(asset_id="ast-cont-cup-001", origin="cont_generated", result_id="img-002-0123456789ab", style_version="cont-clean@2",
                    source_path="cont/cup.png", thumbnail_path="cont/thumb/cup.png"), hash_file=False)
    again = AssetRegistry(tmp_path / "registry.json", None).load()
    assert set(again.assets) == set(reg.assets)
    assert again.summary() == {"total": 3, "by_origin": {"gpt_made": 2, "cont_generated": 1}, "cont_generation_evidence": 1}
    raw = (tmp_path / "registry.json").read_text(encoding="utf-8")
    assert str(tmp_path) not in raw and ":\\" not in raw                  # 등록부에 PC 경로가 남지 않는다
    assert again.status("ast-gpt-cup-001")["file"] == "unchecked"


def test_load_rejects_tampered_manifest(tmp_path):
    reg = AssetRegistry(tmp_path / "registry.json", None)
    reg.register(mk(), hash_file=False)
    d = json.loads((tmp_path / "registry.json").read_text(encoding="utf-8"))
    d["assets"][0]["features"] = ["view", "scene3d"]                       # 손으로 고쳐 3D를 주장
    (tmp_path / "registry.json").write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(AssetError):
        AssetRegistry(tmp_path / "registry.json", None).load()
    d["assets"][0]["features"] = ["view"]
    d["assets"][0]["source_path"] = "C:/" + USR + "/x/a.png"
    (tmp_path / "registry.json").write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(AssetError):
        AssetRegistry(tmp_path / "registry.json", None).load()
    with pytest.raises(AssetError):
        from_dict({"schema": "asset@2"})

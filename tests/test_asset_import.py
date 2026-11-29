import hashlib
import json
from pathlib import Path

import pytest
import yaml

from cont.assets import AssetError, AssetRegistry
from cont.assets.files import asset_card, asset_file
from cont.assets.importer import import_package, load_config

CFG = load_config()


def png(n: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + bytes([n]) * 40


def make_pkg(tmp: Path, ids=("A01", "A03", "B10", "D01")) -> Path:
    pkg = tmp / "pkg"
    items = []
    for i, oid in enumerate(ids):
        names = {"png": f"png/{oid.lower()}.png", "card": f"webp/cards/{oid.lower()}.webp", "thumbnail": f"webp/thumbnails/{oid.lower()}.webp"}
        for k, rel in names.items():
            (pkg / rel).parent.mkdir(parents=True, exist_ok=True)
            (pkg / rel).write_bytes(png(i) + k.encode())
        raw = None
        if oid.startswith("D"):
            raw = f"raw_originals/{oid.lower()}.png"
            (pkg / raw).parent.mkdir(parents=True, exist_ok=True)
            (pkg / raw).write_bytes(png(99))
        items.append({"id": oid, "title_ko": f"제목 {oid}", "description_ko": "설명", "usage_ko": "용도", **names, "width": 10, "height": 8, "transparent": oid.startswith("D"),
                      "raw_original": raw, "sha256": hashlib.sha256((pkg / names["png"]).read_bytes()).hexdigest()})
    (pkg / "manifest.json").write_text(json.dumps({"version": "v02", "asset_count": len(items), "assets": items}), encoding="utf-8")
    return pkg


def reg(tmp: Path) -> AssetRegistry:
    return AssetRegistry(tmp / "assets" / "registry.json", tmp / "assets").load()


def test_import_keeps_original_ids_maps_registry_ids_and_records_hashes_separately(tmp_path):
    r = reg(tmp_path)
    rep = import_package(make_pkg(tmp_path), r)
    assert rep.ok and len(rep.added) == 4
    a = r.assets["ast-cont-a01-v02"]
    assert a.original_id == "A01" and a.kind == "explore_field" and a.field == "열전달" and a.package_version == "v02" and a.style_version == ""
    assert a.sha256 and a.card_sha256 and a.thumbnail_sha256 and len({a.sha256, a.card_sha256, a.thumbnail_sha256}) == 3
    d = r.assets["ast-cont-d01-v02"]
    assert d.transparent and d.raw_original_path.endswith("d01.png") and d.raw_original_sha256
    assert not a.counts_as_cont_generation and a.origin == "gpt_made"


def test_reimport_does_not_duplicate_and_reload_keeps_everything(tmp_path):
    r = reg(tmp_path)
    pkg = make_pkg(tmp_path)
    import_package(pkg, r)
    again = import_package(pkg, reg(tmp_path))
    assert again.ok and len(again.unchanged) == 4 and not again.added
    assert len(reg(tmp_path).assets) == 4 and not list((tmp_path / "assets").rglob("*.tmp"))


def test_missing_file_and_hash_mismatch_and_bad_path_are_reported_not_hidden(tmp_path):
    pkg = make_pkg(tmp_path)
    (pkg / "webp/cards/a03.webp").unlink()
    (pkg / "png/b10.png").write_bytes(b"changed")
    m = json.loads((pkg / "manifest.json").read_text(encoding="utf-8"))
    m["assets"][3]["png"] = "../outside.png"
    (pkg / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    r = reg(tmp_path)
    rep = import_package(pkg, r)
    probs = {p["id"]: p["problem"] for p in rep.problems}
    assert "카드" in probs["A03"] or "card" in probs["A03"]
    assert "해시" in probs["B10"] and "D01" in probs and not rep.ok
    assert set(r.assets) == {"ast-cont-a01-v02"}                    # 문제 있는 것은 등록하지 않는다


def test_different_hash_for_same_id_is_not_overwritten(tmp_path):
    r = reg(tmp_path)
    pkg = make_pkg(tmp_path)
    import_package(pkg, r)
    (pkg / "png/a01.png").write_bytes(b"new image")
    m = json.loads((pkg / "manifest.json").read_text(encoding="utf-8"))
    m["assets"][0]["sha256"] = hashlib.sha256(b"new image").hexdigest()
    (pkg / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    rep = import_package(pkg, r)
    assert any(p["id"] == "A01" and "덮어쓰지" in p["problem"] for p in rep.problems)


def test_asset_count_mismatch_is_an_error(tmp_path):
    pkg = make_pkg(tmp_path)
    m = json.loads((pkg / "manifest.json").read_text(encoding="utf-8"))
    m["asset_count"] = 42
    (pkg / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(AssetError):
        import_package(pkg, reg(tmp_path))


def test_serving_checks_root_containment_and_hash(tmp_path):
    r = reg(tmp_path)
    import_package(make_pkg(tmp_path), r)
    p, ct = asset_file(r, "ast-cont-a01-v02", "card")
    assert p.is_file() and ct == "image/webp"
    assert asset_file(r, "ast-cont-d01-v02", "raw")[1] == "image/png"
    with pytest.raises(AssetError):
        asset_file(r, "ast-cont-a01-v02", "raw")                       # A01에는 투명 원본이 없다
    with pytest.raises(AssetError):
        asset_file(r, "ast-none", "card")
    p.write_bytes(b"tampered")
    with pytest.raises(AssetError, match="changed"):
        asset_file(r, "ast-cont-a01-v02", "card")                      # 바뀐 파일을 같은 이미지로 내주지 않는다
    p.unlink()
    with pytest.raises(AssetError, match="missing"):
        asset_file(r, "ast-cont-a01-v02", "card")


def test_symlink_escaping_the_asset_root_is_refused(tmp_path):
    r = reg(tmp_path)
    import_package(make_pkg(tmp_path), r)
    secret = tmp_path / "secret.png"
    secret.write_bytes(b"secret")
    target = r.root / "ConT_UI_42/v02/webp/cards/a01.webp"
    target.unlink()
    try:
        target.symlink_to(secret)
    except OSError:
        pytest.skip("symlink 불가")
    with pytest.raises(AssetError):
        asset_file(r, "ast-cont-a01-v02", "card")


def test_actions_follow_connected_tools_not_the_image(tmp_path):
    r = reg(tmp_path)
    import_package(make_pkg(tmp_path), r)
    b10, a03 = r.assets["ast-cont-b10-v02"], r.assets["ast-cont-a03-v02"]
    assert b10.available_actions({"structure.beam"})["tools"] == ["structure.beam"]
    assert b10.available_actions(set())["tools_not_connected"] == ["structure.beam", "calc.beam_deflection"]
    assert a03.tool_links == () and a03.available_actions({"structure.beam", "calc.beam_deflection"})["tools"] == []     # 외팔보는 지원 계산기와 연결하지 않는다
    d = asset_card(b10, {"calc.beam_deflection"})
    assert "source_path" not in d and d["urls"]["card"].endswith("/card") and d["is_3d_or_calc"] is False


def test_config_does_not_claim_cont_vivid_and_covers_all_42_ids():
    ids = {i for v in CFG["fields"].values() for i in v}
    assert len(ids) == 42 and CFG["origin"] == "gpt_made" and "style_version" not in CFG


def _serve(tmp_path, with_assets=True):
    import http.client, threading
    from cont.dialogue.serve_studio import make_server
    from cont.dialogue.studio_chat import StudioSession
    r = reg(tmp_path)
    if with_assets:
        import_package(make_pkg(tmp_path), r)
    srv = make_server(StudioSession(None, root=tmp_path / "chat"), 0, "", None, r if with_assets else None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def get(path):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1])
        c.request("GET", path)
        x = c.getresponse()
        return x.status, x.getheader("Content-Type"), x.read()
    return srv, get


def test_http_lists_assets_without_paths_and_serves_card_and_original(tmp_path):
    srv, get = _serve(tmp_path)
    try:
        st, _, body = get("/api/assets")
        j = json.loads(body)
        assert st == 200 and len(j["assets"]) == 4 and all(a["file"] == "ok" for a in j["assets"])
        assert str(tmp_path) not in body.decode("utf-8") and "source_path" not in body.decode("utf-8")
        b10 = next(a for a in j["assets"] if a["original_id"] == "B10")
        assert b10["actions"]["tools"] == ["structure.beam", "calc.beam_deflection"]
        st, ct, img = get(b10["urls"]["card"])
        assert st == 200 and ct == "image/webp" and img.startswith(b"\x89PNG")
        assert get("/api/asset/ast-cont-b10-v02/original")[0] == 200 and get("/api/asset/ast-cont-b10-v02/raw")[0] == 404
        assert get("/api/asset/ast-none/card")[0] == 404 and get("/api/asset/ast-cont-b10-v02/..%2F..%2Fx")[0] == 404
        r = tmp_path / "assets" / "ConT_UI_42/v02/webp/cards/b10.webp"
        r.write_bytes(b"x")
        assert get("/api/asset/ast-cont-b10-v02/card")[0] == 409                     # 바뀐 파일은 내주지 않는다
        assert next(a for a in json.loads(get("/api/assets")[2])["assets"] if a["original_id"] == "B10")["file"] == "changed"
    finally:
        srv.shutdown()


def test_fab_page_is_the_explore_screen_and_works_without_assets(tmp_path):
    srv, get = _serve(tmp_path, with_assets=False)
    try:
        st, _, page = get("/fab")
        page = page.decode("utf-8")
        assert st == 200 and "물리 둘러보기" in page and 'loading="lazy"' in page and "object-fit:contain" in page and "원본 내려받기" in page
        assert json.loads(get("/api/assets")[2])["assets"] == [] and "화면 시안입니다" not in page
        assert get("/api/asset/x/card")[0] == 404
    finally:
        srv.shutdown()

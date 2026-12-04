"""S8 열전도 결과를 FAB에 고정(본문 사본)하고 보드·화면에서 다시 여는 규칙. 엔진 호출 없이 저장된 본문만 쓴다."""
import json
from types import SimpleNamespace

import pytest

from cont.dialogue.s8_link import S8Store, _digest
from cont.fab import board as fb, board_view as fv, s8_pin as sp


def _rec(rid="s8r-001", rev=1, status="succeeded", scale=1.0):
    c = [0.0, 0.01, 0.01, 0.02]
    v = [350.0 * scale, 340.0 * scale, 320.0 * scale, 300.0 * scale]
    return {"schema": "cont.s8.run/1", "record_id": rid, "project_id": "prj-001", "revision": rev, "release": "S8@0.1.2", "input": {"area_m2": 0.0001, "flux_w_m2": 5000.0, "r_interface": 0.0002},
            "status": status, "run_id": "run-abc", "code_sha256": "c" * 64, "input_sha256": "i" * 64, "created_at": "2026-12-04T12:00:00Z", "finished_at": "2026-12-04T12:00:01Z",
            "coords": c, "values": v, "unit": "K", "coord_unit": "m", "display_sha256": _digest({"coords": c, "values": v}), "artifact": {"sha256": "a" * 64},
            "history": [], "superseded": False, "validation": {"manufacturing_validated": False, "trained_model": False, "human_approval_required": True}}


@pytest.fixture
def env(tmp_path):
    st = S8Store(tmp_path, "prj-001")
    st.write(_rec())
    return tmp_path, st


def test_pin_copies_body_and_survives_original_change(env):
    root, st = env
    p = sp.pin_s8(root, "prj-001", "s8r-001", st)
    assert p["loadable"] and p["created"] and p["pin_id"].startswith("pin-") and p["board"]["ref_id"] == p["pin_id"] and p["board"]["version"] == 1
    again = sp.pin_s8(root, "prj-001", "s8r-001", st)
    assert again["pin_id"] == p["pin_id"] and again["created"] is False                       # 같은 내용은 같은 ID, 다시 쓰지 않음
    st.write(_rec(scale=2.0))                                                                 # 원본이 바뀌어도(새 계산 결과로 덮여도)
    got = sp.read_s8_pin(root, "prj-001", p["pin_id"])
    assert got["loadable"] and got["record"]["values"][0] == 350.0 and got["restorable_from"] == "embedded_body"   # 고정 당시 값 그대로
    assert sp.is_s8_pin(root, p["pin_id"]) and not sp.is_s8_pin(root, "pin-" + "0" * 24)


def test_tampered_other_project_and_not_succeeded_are_refused(env):
    root, st = env
    p = sp.pin_s8(root, "prj-001", "s8r-001", st)
    f = root / "fab_pins" / (p["pin_id"] + ".json")
    d = json.loads(f.read_text(encoding="utf-8")); d["body"]["record"]["values"][0] = 999.0
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    bad = sp.read_s8_pin(root, "prj-001", p["pin_id"])
    assert not bad["loadable"] and bad["status"] == "hash_mismatch" and "record" not in bad    # 변조: 값을 돌려주지 않고 최신으로 대신하지 않음
    assert "불러올 수 없음" in sp.render_html(bad) and "999" not in sp.render_html(bad)
    d["body"]["record"]["values"][0] = 350.0; f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    assert sp.read_s8_pin(root, "prj-002", p["pin_id"])["status"] in ("hash_mismatch", "rejected")
    st.write(_rec(rid="s8r-002", rev=2, status="failed"))
    assert not sp.pin_s8(root, "prj-001", "s8r-002", st)["loadable"]
    assert not sp.pin_s8(root, "prj-001", "s8r-404", st)["loadable"]
    assert sp.read_s8_pin(root, "prj-001", "pin-../x")["status"] == "bad_ref"


def test_board_shows_s8_pin_with_open_url_and_view_has_graph_conditions_basis(env):
    root, st = env
    p = sp.pin_s8(root, "prj-001", "s8r-001", st)
    bd = fb.Board(root, "prj-001")
    be = p["board"]; bd.add(be["kind"], be["ref_id"], be["version"], be["title"], bd.snapshot()["revision"])
    sess = SimpleNamespace(root=root, project_id="prj-001", result=lambda r: None, versions=lambda r: None)
    items = fv.view(bd, sess)["items"]
    it = items[0]
    assert it["state"] == "ok" and it["pin_kind"] == "s8" and it["open_url"].startswith("/fab/pin/" + p["pin_id"]) and "고정 당시 본문 사본" in it["pin_text"] and it["newer"] is None
    page = sp.render_html(sp.read_s8_pin(root, "prj-001", p["pin_id"]), "/fab/board?project=prj-001")
    assert "<polyline" in page and "r_interface" in page and "0.0002" in page and "S8@0.1.2" in page and "code_sha256" in page and "계면 온도차" in page
    assert "엔진을 다시 호출하지 않았고" in page and "3D 온도장이 아닙니다" in page and "제조 현장 검증 아님" in page
    # 보드에서 빼도 고정 파일은 지워지지 않는다
    bd.remove(it["item_id"], bd.snapshot()["revision"])
    assert sp.read_s8_pin(root, "prj-001", p["pin_id"])["loadable"]


def test_two_my_work_places_are_labelled_and_linked():
    from cont.fab import workspace_ui as wu
    assert "wk-board" in wu.WS_NAV or any("wk-board" in str(v) for v in vars(wu).values() if isinstance(v, str))
    assert "이 브라우저에만" in str(vars(wu)) and "/fab/board" in str(vars(wu))
    assert "/fab#work" in fv.page() and "프로젝트에 저장된 항목" in fv.page()


def test_pin_page_wraps_long_hashes_for_narrow_screens(env):
    root, st = env
    p = sp.pin_s8(root, "prj-001", "s8r-001", st)
    page = sp.render_html(sp.read_s8_pin(root, "prj-001", p["pin_id"]))
    assert "overflow-wrap:anywhere" in page and "table-layout:fixed" in page and "max-width:100%" in page

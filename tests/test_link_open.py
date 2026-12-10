"""Studio 보 → Physics 열기(서버): 미리보기는 쓰지 않고, 확정한 값만 새 세션이 되며, Studio 저장본은 바뀌지 않는다. 합성 데이터·테스트용 응답."""
import hashlib
import http.client
import json
import threading

import pytest

from test_beam_link_contract import env, stated, studio, _create, tree, Counting, NoGen  # noqa: F401
from cont.view.phys3d import beam_link as bl, link_open, session
from cont.view.phys3d.server import make_server


def _seed(s, rec):
    return s.physics_seed(rec["id"], "http://127.0.0.1:8770")


def test_preview_writes_nothing_and_lists_what_is_missing(stated, tmp_path):
    s, rec, prov = stated
    before, sess_before = tree(tmp_path / "studio"), sorted((tmp_path / "p3d").rglob("*")) if (tmp_path / "p3d").exists() else []
    code, out = link_open.handle({"mode": "preview", "project": "prj-001", "seed": _seed(s, rec)})
    assert code == 200 and out["opened"] is False and out["compute_allowed"] is False
    assert out["conversion"]["inputs"]["e_mpa"]["status"] == bl.MISSING and "e_mpa" in out["conversion"]["pending"]
    assert tree(tmp_path / "studio") == before and prov.calls == 1                  # 시드 만들기 대화 1회뿐, 미리보기는 모형을 부르지 않는다
    assert not list((tmp_path / "p3d" / "sessions").glob("*.json")) if (tmp_path / "p3d" / "sessions").exists() else True


def test_start_requires_explicit_confirmation_then_creates_one_session(stated, tmp_path):
    s, rec, prov = stated
    seed, calls = _seed(s, rec), prov.calls
    code, out = link_open.handle({"mode": "start", "project": "prj-001", "seed": seed})
    assert out["opened"] is False and "확인이 끝나지 않아" in out["change_error"]
    before = tree(tmp_path / "studio")
    pend = out["conversion"]["pending"]
    code, out = link_open.handle({"mode": "start", "project": "prj-001", "seed": seed, "set": {"e_mpa": 210000}, "confirm": [k for k in pend if k != "e_mpa"]})
    assert out["opened"] is True and out["compute_allowed"] is True
    sid = out["session"]["id"]
    st = session.load(sid)["state"]
    assert st["link"]["studio_result"]["id"] == rec["id"] and st["link"]["project_id"] == "prj-001" and st["link_pending"] == []
    assert st["params"]["beam"]["e_mpa"] == 210000 and st["params"]["beam"]["length"] == 500.0 and st["sources"]["e_mpa"].startswith("사용자 확정")
    assert tree(tmp_path / "studio") == before and prov.calls == calls                 # Studio 저장본 불변, 모형 호출 없음


def test_other_project_or_bad_value_never_opens(stated):
    s, rec, _ = stated
    seed = _seed(s, rec)
    _, out = link_open.handle({"mode": "start", "project": "prj-009", "seed": seed, "set": {"e_mpa": 210000}})
    assert out["opened"] is False and out["conversion"]["code"] == "other_project"
    _, out = link_open.handle({"mode": "start", "project": "prj-001", "seed": seed, "set": {"e_mpa": -5}})
    assert out["opened"] is False and out.get("change_error")
    assert link_open.handle({"mode": "x", "project": "p"})[0] == 400


def test_http_route(stated):
    s, rec, _ = stated
    srv = make_server(0, "t", None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1])
        c.request("POST", "/api/link/open", json.dumps({"mode": "preview", "project": "prj-001", "seed": _seed(s, rec)}), {"Content-Type": "application/json"})
        r = c.getresponse(); b = json.loads(r.read())
        assert r.status == 200 and b["conversion"]["status"] == bl.NEEDS and b["opened"] is False
    finally:
        srv.shutdown(); srv.server_close()

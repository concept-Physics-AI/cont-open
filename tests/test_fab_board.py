"""FAB 내 작업 보드: 고정 version 참조·순서·삭제·충돌·저장 복원·손상 처리."""
import json

import pytest

from cont.fab.board import Board, BoardError, Conflict


def test_add_move_remove_and_restore_after_reopen(tmp_path):
    b = Board(tmp_path)
    assert b.snapshot()["revision"] == 0
    r1 = b.add("result", "str-001-aaaaaaaaaaaa", 2, "보 1 (하중 500N)", 0)
    b.add("result", "img-002-bbbbbbbbbbbb", 1, "컵 이미지", 1)
    b.add("asset", "ast-cont-a02-v02", None, "관 단면 자산", 2)
    ids = [i["item_id"] for i in b.snapshot()["items"]]
    b.move(ids[2], 0, 3)
    again = Board(tmp_path).snapshot()                                         # 서버 재시작과 같다: 새 객체로 다시 읽기
    assert [i["ref_id"] for i in again["items"]] == ["ast-cont-a02-v02", "str-001-aaaaaaaaaaaa", "img-002-bbbbbbbbbbbb"] and again["revision"] == 4
    assert again["items"][1]["pinned_version"] == 2 and again["items"][1]["title"] == "보 1 (하중 500N)"
    Board(tmp_path).remove(ids[1], 4)
    assert len(Board(tmp_path).snapshot()["items"]) == 2 and r1["revision"] == 1


def test_stale_revision_is_rejected_not_overwritten(tmp_path):
    a, b = Board(tmp_path), Board(tmp_path)                                    # 두 창
    a.add("result", "str-001-aaaaaaaaaaaa", 1, "x", 0)
    with pytest.raises(Conflict) as e:
        b.add("result", "str-002-bbbbbbbbbbbb", 1, "y", 0)
    assert e.value.current == 1 and [i["ref_id"] for i in a.snapshot()["items"]] == ["str-001-aaaaaaaaaaaa"]


def test_duplicate_invalid_and_limits(tmp_path):
    b = Board(tmp_path)
    b.add("result", "str-001-aaaaaaaaaaaa", 1, "x", 0)
    for bad in (("result", "str-001-aaaaaaaaaaaa", 1), ("bogus", "a", 1), ("result", "../etc/passwd", 1), ("result", "ok", 0), ("result", "ok", True)):
        with pytest.raises(BoardError):
            b.add(*bad, "t", b.snapshot()["revision"])
    with pytest.raises(BoardError):
        b.add("result", "ok", 1, "t", "1")                                      # revision은 정수
    assert b.snapshot()["revision"] == 1                                        # 실패는 revision을 올리지 않는다


def test_repin_changes_only_the_reference(tmp_path):
    b = Board(tmp_path)
    b.add("result", "str-001-aaaaaaaaaaaa", 1, "보", 0)
    it = b.snapshot()["items"][0]
    b.repin(it["item_id"], "str-004-cccccccccccc", 4, 1)
    now = b.snapshot()["items"][0]
    assert now["item_id"] == it["item_id"] and now["ref_id"] == "str-004-cccccccccccc" and now["pinned_version"] == 4 and now["title"] == "보"


def test_corrupt_or_edited_file_is_reported_never_reset(tmp_path):
    b = Board(tmp_path)
    b.add("result", "str-001-aaaaaaaaaaaa", 1, "x", 0)
    p = tmp_path / "fab_board.json"
    raw = json.loads(p.read_text(encoding="utf-8"))
    raw["body"]["items"][0]["title"] = "몰래 바꿈"                              # 해시 불일치
    p.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(BoardError, match="해시"):
        Board(tmp_path).snapshot()
    p.write_text("{not json", encoding="utf-8")
    with pytest.raises(BoardError, match="손상"):
        Board(tmp_path).add("result", "ok", 1, "t", 0)
    assert p.read_text(encoding="utf-8") == "{not json"                         # 덮어쓰지 않았다


# ---- HTTP: 보 결과를 담고, 서버를 다시 시작해도 같은 version으로 복원된다 (가짜 LLM 공급자)
import http.client
import threading

from cont.dialogue import studio_chat as sc
from cont.dialogue.serve_studio import make_server
from cont.llm.base import LLMResponse


class Canned:
    name = model = "canned"

    def __init__(self, *r):
        self.r = list(r)

    def complete(self, messages, **o):
        return LLMResponse(self.r.pop(0), "canned", "canned")


class NoGen:
    name, real = "forbidden", True

    def generate(self, *a, **k):
        raise AssertionError("이미지 생성기가 호출됐다")


def J(**kw):
    return json.dumps({"structure": kw}, ensure_ascii=False)


def _srv(root, *replies):
    srv = make_server(sc.StudioSession(Canned(*replies), root=root, generator=NoGen()), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def _call(port, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    c.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
    r = c.getresponse()
    raw = r.read()
    return r.status, (json.loads(raw) if r.getheader("Content-Type", "").startswith("application/json") else raw)


def test_http_pin_survives_restart_shows_newer_version_and_repin_is_explicit(tmp_path):
    srv, port = _srv(tmp_path, J(op="create", kind="beam", params={"load_n": 1000}), J(op="modify", kind="beam", target="latest", changes={"load_n": 500}))
    try:
        v1 = _call(port, "POST", "/api/turn", {"text": "길이 400mm 보 하중 1000N", "wait": True})[1]["turn"]["data"]["structure"]
        st, b0 = _call(port, "GET", "/api/fab/board")
        assert st == 200 and b0["revision"] == 0 and b0["items"] == []
        st, b1 = _call(port, "POST", "/api/fab/board", {"op": "add", "kind": "result", "ref_id": v1["id"], "title": "보 1", "expected_revision": 0})
        assert st == 200 and b1["items"][0]["pinned_version"] == 1 and b1["items"][0]["state"] == "ok" and b1["items"][0]["newer"] is None
        assert b1["items"][0]["open_url"].endswith("/view3d")
        assert _call(port, "POST", "/api/fab/board", {"op": "add", "kind": "result", "ref_id": "str-999-aaaaaaaaaaaa", "expected_revision": 1})[0] == 404
        assert _call(port, "POST", "/api/fab/board", {"op": "add", "kind": "result", "ref_id": v1["id"], "expected_revision": 0})[0] == 409      # 낡은 창
        v2 = _call(port, "POST", "/api/turn", {"text": "하중을 500N으로 바꿔줘", "wait": True})[1]["turn"]["data"]["structure"]
        st, b2 = _call(port, "GET", "/api/fab/board")
        it = b2["items"][0]
        assert it["pinned_version"] == 1 and it["ref_id"] == v1["id"] and it["newer"]["id"] == v2["id"]        # 자동으로 바뀌지 않는다
    finally:
        srv.shutdown()
    srv2, port2 = _srv(tmp_path)                                                                                # 서버 재시작
    try:
        st, b3 = _call(port2, "GET", "/api/fab/board")
        assert st == 200 and b3["revision"] == 1 and b3["items"][0]["ref_id"] == v1["id"] and b3["items"][0]["newer"]["id"] == v2["id"]
        it = b3["items"][0]
        st, b4 = _call(port2, "POST", "/api/fab/board", {"op": "repin", "item_id": it["item_id"], "ref_id": v2["id"], "expected_revision": 1})
        assert st == 200 and b4["items"][0]["pinned_version"] == 2 and b4["items"][0]["newer"] is None
        st, html = _call(port2, "GET", "/fab/board")
        assert st == 200 and b"FAB" in html
        (tmp_path / "fab_board.json").write_text("{broken", encoding="utf-8")
        st, err = _call(port2, "GET", "/api/fab/board")
        assert st == 500 and "손상" in err["error"] and (tmp_path / "fab_board.json").read_text() == "{broken"
    finally:
        srv2.shutdown()


def test_flux_point_restores_beam_branch_after_restart(tmp_path):
    """기존 FLUX 저장 지점: 하중 1000N 계산 지점에서 저장 → 500N으로 수정 → 서버 재시작 → 지점 복원 → 다음 수정은 저장한 version에서 이어지고 500N 결과는 보존된다."""
    R = [J(op="create", kind="beam", params={"length": 400, "width": 20, "depth": 30, "load_n": 1000}),
         J(op="calculate", kind="beam", target="latest", conditions={"load_n": 1000, "youngs_modulus_mpa": 200000}),
         J(op="modify", kind="beam", target="latest", changes={"load_n": 500}), J(op="modify", kind="beam", target="latest", changes={"load_n": 800})]
    s = sc.StudioSession(Canned(*R), root=tmp_path, generator=NoGen())
    s.turn("길이 400mm 폭 20mm 깊이 30mm 보, 중앙에 1000N")
    v2 = s.turn("하중 1000N, 탄성계수 200000MPa로 계산해줘").data["structure"]
    pt = s.save_point("하중 1000N 계산 지점", None, None, 0.0)
    v3 = s.turn("하중을 500N으로 바꿔줘").data["structure"]
    s2 = sc.StudioSession(Canned(*R[3:]), root=tmp_path, generator=NoGen())           # 서버 재시작
    s2.resume(pt["id"])
    v4 = s2.turn("하중을 800N으로 바꿔줘").data["structure"]
    assert v4["parent"] == v2["id"] and v4["params"]["load_n"] == 800.0
    assert s2.result(v3["id"])["params"]["load_n"] == 500.0                            # 이전 결과 보존

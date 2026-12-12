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
from cont_models.llm.base import LLMResponse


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
        assert b1["items"][0]["open_url"].endswith("/view3d?project=prj-001")      # 기본 프로젝트도 프로젝트를 명시한다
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


# ================= #137 저장 신뢰성 보완: 겹치는 요청·프로젝트 격리·계보·충돌 안내 =================
import subprocess
import sys

from cont.fab import board_view as bv


def test_overlapping_requests_one_wins_one_conflicts_and_retry_keeps_both(tmp_path):
    """서로 다른 Board 객체(=서로 다른 요청)가 같은 revision을 읽은 채 동시에 저장을 시도한다. barrier로 겹침을 강제한다."""
    import cont.fab.board as bmod
    gate, results = threading.Barrier(2, timeout=10), {}
    real_read = bmod.Board._read

    def read_then_meet(self):                              # 읽기 직후 두 요청이 같은 지점에서 만난다(잠금이 없다면 둘 다 revision 0을 읽는다)
        body = real_read(self)
        if self._wait_here:
            try:
                gate.wait(timeout=1.5)                     # 잠금이 있으면 상대가 들어오지 못하므로 시간 초과가 정상이다
            except threading.BrokenBarrierError:
                pass
        return body

    bmod.Board._read, bmod.Board._wait_here = read_then_meet, True
    try:
        def go(name):
            try:
                Board(tmp_path).add("result", f"str-00{name}-aaaaaaaaaaaa", 1, name, 0)
                results[name] = "ok"
            except Conflict:
                results[name] = "conflict"
        ts = [threading.Thread(target=go, args=(n,)) for n in "12"]
        [t.start() for t in ts]
        [t.join(30) for t in ts]
    finally:
        bmod.Board._read = real_read
        del bmod.Board._wait_here
    assert sorted(results.values()) == ["conflict", "ok"], results
    snap = Board(tmp_path).snapshot()
    assert snap["revision"] == 1 and len(snap["items"]) == 1                    # 성공한 변경은 남고 revision은 한 번 올랐다
    loser = "1" if results["1"] == "conflict" else "2"
    Board(tmp_path).add("result", f"str-00{loser}-aaaaaaaaaaaa", 1, loser, snap["revision"])    # 새 revision을 읽고 재시도
    again = Board(tmp_path).snapshot()
    assert again["revision"] == 2 and {i["title"] for i in again["items"]} == {"1", "2"}


def test_same_file_through_path_aliases_shares_one_lock(tmp_path):
    (tmp_path / "p").mkdir()
    a, b = Board(tmp_path / "p"), Board(tmp_path / "p" / ".." / "p")
    assert a._lock is b._lock
    assert Board(tmp_path / "p")._lock is not Board(tmp_path)._lock             # 다른 프로젝트 파일은 다른 잠금


def test_separate_processes_cannot_both_win_the_same_revision(tmp_path):
    code = ("import sys,time;from cont.fab.board import Board,Conflict\n"
            "_r=Board._read\n"
            "def slow(self):\n b=_r(self);time.sleep(0.4);return b\n"                 # 읽은 뒤 지연시켜 잠금이 없으면 모두 revision 0에서 성공하게 만든다
            "Board._read=slow\n"
            "try:\n Board(sys.argv[1]).add('result','str-00'+sys.argv[2]+'-aaaaaaaaaaaa',1,'t',0);print('ok')\n"
            "except Conflict:\n print('conflict')\n")
    outs = []
    for _ in range(4):                                                          # 같은 revision 0에서 여러 프로세스가 동시에 시작
        d = tmp_path / f"r{_}"
        ps = [subprocess.Popen([sys.executable, "-c", code, str(d), str(n)], stdout=subprocess.PIPE, text=True) for n in range(1, 5)]
        outs.append(sorted(p.communicate(timeout=60)[0].strip() for p in ps))
        assert Board(d).snapshot()["revision"] == 1 and len(Board(d).snapshot()["items"]) == 1
    assert all(o.count("ok") == 1 and o.count("conflict") == 3 for o in outs), outs


def test_failed_write_keeps_previous_valid_file(tmp_path, monkeypatch):
    b = Board(tmp_path)
    b.add("result", "str-001-aaaaaaaaaaaa", 1, "x", 0)
    before = (tmp_path / "fab_board.json").read_bytes()
    import cont.fab.board as bmod
    monkeypatch.setattr(bmod.os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(OSError):
        b.add("result", "str-002-bbbbbbbbbbbb", 1, "y", 1)
    assert (tmp_path / "fab_board.json").read_bytes() == before


def test_open_urls_carry_project_and_encode_it():
    assert bv.open_url("str-001-aaaaaaaaaaaa", {"structure_kind": "beam"}, "prj-002").endswith("/view3d?project=prj-002")
    assert bv.open_url("img-001-aaaaaaaaaaaa", {}, "a b&c") == "/api/image/img-001-aaaaaaaaaaaa?project=a%20b%26c"
    assert bv.open_url("scn-001-aaaaaaaaaaaa", {}, "prj-002") == "/api/scene/scn-001-aaaaaaaaaaaa/view?project=prj-002"


def _extra_project(port):
    st, j = _call(port, "POST", "/api/project", {"name": "추가"})
    assert st == 201
    return j["new_project"]["id"]


def test_extra_project_board_links_isolation_restart_and_lineage(tmp_path):
    srv, port = _srv(tmp_path, J(op="create", kind="beam", params={"load_n": 700}), J(op="create", kind="beam", params={"load_n": 1000}),
                     J(op="modify", kind="beam", target="latest", changes={"load_n": 500}), J(op="create", kind="beam", params={"load_n": 100}))
    try:
        pid = _extra_project(port)

        def turn(txt, project=None):
            body = {"text": txt, "wait": True, **({"project": project} if project else {})}
            return _call(port, "POST", "/api/turn", body)[1]["turn"]["data"]["structure"]
        d_beam = turn("길이 400mm 보 하중 700N")                                  # 기본 프로젝트의 보
        x_beam = turn("길이 400mm 보 하중 1000N", pid)                            # 추가 프로젝트의 보
        add = {"project": pid, "op": "add", "kind": "result", "ref_id": x_beam["id"], "title": "추가 보", "expected_revision": 0}
        st, b = _call(port, "POST", "/api/fab/board", add)
        assert st == 200 and b["project"] == pid and b["items"][0]["open_url"].endswith(f"/view3d?project={pid}")
        assert _call(port, "GET", b["items"][0]["open_url"])[0] == 200            # 열기 주소가 추가 프로젝트의 결과를 연다
        # 프로젝트 없는 주소는 기본 프로젝트로 해석된다. 같은 ID가 거기 없으면 추가 프로젝트 결과로 대체되지 않고 404
        if d_beam["id"] != x_beam["id"]:
            assert _call(port, "GET", f"/api/structure/{x_beam['id']}/view3d")[0] == 404
        assert _call(port, "POST", "/api/fab/board", {**add, "project": "prj-999"})[0] == 404          # 없는 프로젝트
        assert _call(port, "GET", "/api/fab/board")[1]["items"] == []             # 기본 프로젝트 보드는 섞이지 않는다
        # 계보: 같은 대상의 새 version으로는 바꿀 수 있고, 다른 대상의 결과로는 바꿀 수 없다
        x2 = turn("하중을 500N으로 바꿔줘", pid)
        other = turn("길이 300mm 보 하중 100N", pid)
        item = b["items"][0]
        rp = {"project": pid, "op": "repin", "item_id": item["item_id"], "expected_revision": 1}
        st, err = _call(port, "POST", "/api/fab/board", {**rp, "ref_id": other["id"]})
        assert st == 400 and "계보" in err["error"]
        assert _call(port, "POST", "/api/fab/board", {**rp, "ref_id": "str-999-aaaaaaaaaaaa"})[0] == 404
        assert _call(port, "GET", f"/api/fab/board?project={pid}")[1]["revision"] == 1               # 거절은 revision을 올리지 않는다
        st, ok = _call(port, "POST", "/api/fab/board", {**rp, "ref_id": x2["id"]})
        assert st == 200 and ok["items"][0]["pinned_version"] == 2 and ok["items"][0]["ref_id"] == x2["id"]
        # 빼기는 보드 참조만 지운다: 원본 결과는 그대로 열린다
        st, rm = _call(port, "POST", "/api/fab/board", {"project": pid, "op": "remove", "item_id": item["item_id"], "expected_revision": 2})
        assert st == 200 and rm["items"] == []
        assert _call(port, "GET", f"/api/structure/{x_beam['id']}/view3d?project={pid}")[0] == 200
        assert _call(port, "GET", f"/api/structure/{x2['id']}/view3d?project={pid}")[0] == 200
    finally:
        srv.shutdown()
    srv2, port2 = _srv(tmp_path)                                                  # 서버 재시작: 추가 프로젝트의 보드가 같은 프로젝트로 복원
    try:
        st, again = _call(port2, "GET", f"/api/fab/board?project={pid}")
        assert st == 200 and again["project"] == pid and again["revision"] == 3 and again["items"] == []
    finally:
        srv2.shutdown()


def test_board_page_keeps_conflict_notice_after_reload():
    """409 뒤 목록을 다시 불러와도 안내가 지워지지 않는다(load가 keep 인자로 메시지를 보존)."""
    assert "async function load(keep)" in bv.JS and "if(!keep)" in bv.JS and "await load(true)" in bv.JS
    assert bv.JS.index("await load(true)") < bv.JS.index("바뀐 내용을 확인한 뒤 다시 시도하세요")


def test_view3d_fab_add_button_keeps_extra_project_and_adds_to_that_board(tmp_path):
    """결과 화면 안의 'FAB 내 작업에 추가'가 보고 있는 프로젝트·결과·version을 그대로 담는다(HTTP, 가짜 LLM). 브라우저 클릭 시험은 아님."""
    srv, port = _srv(tmp_path, J(op="create", kind="beam", params={"load_n": 1000}))
    try:
        pid = _extra_project(port)
        beam = _call(port, "POST", "/api/turn", {"text": "길이 400mm 보 하중 1000N", "wait": True, "project": pid})[1]["turn"]["data"]["structure"]
        st, page = _call(port, "GET", f"/api/structure/{beam['id']}/view3d?project={pid}")
        assert st == 200
        html = page.decode("utf-8")
        assert 'id="fabadd"' in html and f'"project": "{pid}"' in html and f'"ref_id": "{beam["id"]}"' in html     # 화면에 박힌 담기 정보
        assert "FAB.project" in html and "project:FAB.project" in html                                              # 읽기·쓰기 요청 모두 그 프로젝트로 보낸다
        # 화면 스크립트가 보내는 것과 같은 요청: 프로젝트를 명시해 담으면 추가 프로젝트의 보드에만 들어간다
        st, b = _call(port, "POST", "/api/fab/board", {"project": pid, "op": "add", "kind": "result", "ref_id": beam["id"], "version": 1, "title": "t", "expected_revision": 0})
        assert st == 200 and _call(port, "GET", "/api/fab/board")[1]["items"] == [] and len(_call(port, "GET", f"/api/fab/board?project={pid}")[1]["items"]) == 1
    finally:
        srv.shutdown()

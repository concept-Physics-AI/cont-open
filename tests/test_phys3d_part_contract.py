"""부위 대화 요청 계약(서버): 기준 버전은 서버가 확인한 값에서 받는다(재접속·새 창·서버 재시작 포함),
요청 대상과 선택·서버의 현재 형상이 맞아야 변경하고, 판 전체/선택 부위 범위는 '그대로·유지·말고' 표현까지 분리해 해석한다.
브라우저를 쓰지 않는 서버 계약 시험이다(화면 시험은 test_phys3d_part_dialog.py)."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest

from cont.view.phys3d import chat
from cont.view.phys3d.server import make_server

PLATE = {"lx": 100, "ly": 60, "thickness": 10}
H1 = {"d": 10, "x": 50, "y": 30}
H2 = {"d": 8, "x": 20, "y": 15}


def _sel(i):
    return {"type": "hole", "index": i, "label": f"구멍 {i} 벽"}


def _state(holes, sel=1, params=None):
    return {"kind": "heat", "params": dict(params or PLATE), "holes": [dict(h) for h in holes], "selection": _sel(sel) if sel else None}


class Srv:
    def __init__(self, base):
        self.base = base

    def req(self, path, body=None):
        r = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="GET" if body is None else "POST")
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def chat(self, text, state, **req):
        return self.req("/api/chat", {"text": text, "state": state, "req": req})

    def save(self, state, sid=None, rev=None):
        """화면이 저장하는 형식(params는 {beam, heat} 묶음)으로 저장한다."""
        k = state["kind"]
        st = {"kind": k, "params": {"beam": {}, k: state["params"]}, "holes": state.get("holes", []), "features": state.get("features", []), "messages": [], "view": {}}
        return self.req("/api/session", {"id": sid, "base_revision": rev, "state": st})


def _start(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path))
    srv = make_server(0, "part-contract-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, Srv(f"http://127.0.0.1:{srv.server_address[1]}")


@pytest.fixture()
def api(tmp_path, monkeypatch):
    chat._REQ.clear()
    srv, s = _start(tmp_path, monkeypatch)
    try:
        yield s
    finally:
        srv.shutdown()
        srv.server_close()


def _after(res, sel=1):
    return {"kind": res["kind"], "params": res["params"], "holes": res["holes"], "features": res["features"], "selection": _sel(sel) if sel else None}


# ── ① 기준 버전: 서버가 확인한 값에서 받는다 ─────────────────────────────────────────────

def test_saved_session_gives_server_confirmed_base_and_first_edit_uses_it(api):
    st = _state([H1])
    s, saved = api.save(st)
    assert s == 200 and saved["geom_version"]
    s, loaded = api.req("/api/session?id=" + saved["id"])
    assert s == 200 and loaded["geom_version"] == saved["geom_version"]
    s, r = api.chat("지름을 14mm로", st, session=saved["id"], client="w", seq=1, target="hole.1.wall", base_version=loaded["geom_version"])
    assert s == 200 and r["holes"][0]["d"] == 14.0


def test_change_without_base_is_rejected_for_existing_session_and_init_is_only_for_new_work(api):
    st = _state([H1])
    _, saved = api.save(st)
    s, r = api.chat("지름을 14mm로", st, session=saved["id"], client="w", seq=1, target="hole.1.wall")            # 기준 없음
    assert s == 409 and r["reason"] == "base_missing" and r["changes"] == [] and "holes" not in r
    s, r = api.chat("지름을 14mm로", st, session=saved["id"], client="w", seq=2, target="hole.1.wall", init=True)    # 저장된 세션에 init은 통하지 않는다
    assert s == 409 and r["reason"] == "base_missing"
    s, r = api.chat("지름을 14mm로", st, session="newwork-page-1", client="w", seq=1, target="hole.1.wall", init=True)   # 새 작업
    assert s == 200 and r["holes"][0]["d"] == 14.0


def test_after_server_restart_base_comes_from_saved_state(tmp_path, monkeypatch):
    chat._REQ.clear()
    srv, api = _start(tmp_path, monkeypatch)
    st = _state([H1])
    _, saved = api.save(st)
    srv.shutdown(); srv.server_close()
    chat._REQ.clear()                                                         # 서버 재시작: 프로세스 메모리의 순번·버전이 사라진다
    srv2, api2 = _start(tmp_path, monkeypatch)
    try:
        s, loaded = api2.req("/api/session?id=" + saved["id"])
        assert s == 200 and loaded["geom_version"] == saved["geom_version"]
        s, r = api2.chat("지름을 14mm로", st, session=saved["id"], client="w", seq=1, target="hole.1.wall", base_version=loaded["geom_version"])
        assert s == 200 and r["holes"][0]["d"] == 14.0
        chat._REQ.clear()                                                     # 다시 한 번 재시작: 이번엔 14mm가 저장되지 않았다 → 옛 저장 기준이 기준
        s, bad = api2.chat("지름을 15mm로", _after(r), session=saved["id"], client="w", seq=1, target="hole.1.wall", base_version=r["geom_version"])
        assert s == 409 and bad["reason"] == "base_mismatch" and bad["changes"] == []
    finally:
        srv2.shutdown(); srv2.server_close()


def test_unsaved_work_after_restart_is_not_trusted(api):
    st = _state([H1])
    _, a = api.chat("지름을 14mm로", st, session="page-unsaved", client="w", seq=1, target="hole.1.wall", init=True)[0:2]
    chat._REQ.clear()
    s, r = api.chat("지름을 15mm로", _after(a), session="page-unsaved", client="w", seq=2, target="hole.1.wall", base_version=a["geom_version"])
    assert s == 409 and r["reason"] == "base_unknown" and r["changes"] == []


def test_latest_token_with_old_input_state_is_rejected(api):
    _, a = api.chat("지름을 14mm로", _state([H1]), session="page-tok", client="w", seq=1, target="hole.1.wall", init=True)
    s, r = api.chat("지름을 15mm로", _state([H1]), session="page-tok", client="w", seq=2, target="hole.1.wall", base_version=a["geom_version"])   # 최신 토큰 + 옛(10mm) 입력
    assert s == 409 and r["reason"] == "base_state_mismatch" and r["changes"] == []


def test_question_is_not_blocked_by_stale_base_but_change_is(api):
    _, a = api.chat("지름을 14mm로", _state([H1]), session="page-q", client="A", seq=1, target="hole.1.wall", init=True)
    api.chat("지름을 15mm로", _after(a), session="page-q", client="B", seq=1, target="hole.1.wall", base_version=a["geom_version"])
    s, q = api.chat("바뀐 이유가 뭐야", _after(a), session="page-q", client="A", seq=2, target="hole.1.wall", base_version=a["geom_version"])    # 옛 기준이지만 질문
    assert s == 200 and q.get("changes") == []
    s, c = api.chat("지름을 17mm로", _after(a), session="page-q", client="A", seq=3, target="hole.1.wall", base_version=a["geom_version"])
    assert s == 409 and c["reason"] == "base_mismatch"


def test_rejected_request_does_not_consume_seq_and_does_not_change_known_base(api):
    _, a = api.chat("지름을 14mm로", _state([H1]), session="page-seq", client="w", seq=1, target="hole.1.wall", init=True)
    s, bad = api.chat("지름을 20mm로", _state([H1]), session="page-seq", client="w", seq=2, target="hole.1.wall", base_version="deadbeef0000")
    assert s == 409 and bad["reason"] == "base_state_mismatch"
    s, ok = api.chat("지름을 15mm로", _after(a), session="page-seq", client="w", seq=2, target="hole.1.wall", base_version=a["geom_version"])   # 같은 순번을 다시 쓸 수 있다
    assert s == 200 and ok["holes"][0]["d"] == 15.0


def test_save_token_equals_chat_token_for_same_content(api):
    _, a = api.chat("지름을 14mm로", _state([H1]), session="page-eq", client="w", seq=1, target="hole.1.wall", init=True)
    _, saved = api.save(_after(a))
    assert saved["geom_version"] == a["geom_version"]


def test_two_windows_save_then_chat_uses_saved_base(api):
    st = _state([H1])
    _, saved = api.save(st)
    st2 = _state([H1], params={**PLATE, "lx": 120})                                  # 다른 창이 슬라이더로 판 길이를 바꿔 저장
    _, saved2 = api.save(st2, saved["id"], saved["revision"])
    s, r = api.chat("지름을 14mm로", st, session=saved["id"], client="A", seq=1, target="hole.1.wall", base_version=saved["geom_version"])
    assert s == 409 and r["reason"] == "base_mismatch"
    s, r = api.chat("지름을 14mm로", st2, session=saved["id"], client="B", seq=1, target="hole.1.wall", base_version=saved2["geom_version"])
    assert s == 200 and r["params"]["lx"] == 120


# ── ② 대상·선택·서버의 현재 형상 ────────────────────────────────────────────────────────

def test_target_and_selection_must_match(api):
    st = _state([H1, H2], sel=2)
    s, r = api.chat("지름을 14mm로", st, session="page-ts", client="w", seq=1, target="hole.1.wall", init=True)     # 대상은 구멍 1, 선택은 구멍 2
    assert s == 409 and r["reason"] == "target_selection_mismatch" and r["changes"] == [] and "holes" not in r
    s, r = api.chat("지름을 14mm로", st, session="page-ts", client="w", seq=2, target=None, init=True)                # 선택은 있는데 대상 없음
    assert s == 409 and r["reason"] == "target_selection_mismatch"
    s, r = api.chat("지름을 14mm로", st, session="page-ts", client="w", seq=3, target="hole.2.wall", init=True)
    assert s == 200 and [h["d"] for h in r["holes"]] == [10.0, 14.0]               # 구멍 2만 바뀐다


def test_forged_client_state_cannot_invent_a_target(api):
    _, saved = api.save(_state([H1]))
    fake = _state([H1, H2], sel=2)                                                    # 서버에는 구멍 1개뿐인데 화면이 구멍 2개라고 말한다
    s, r = api.chat("판 전체 길이를 120mm로", fake, session=saved["id"], client="w", seq=1, target="hole.2.wall", base_version=chat.geom_version(fake))
    assert s == 409 and r["reason"] == "base_mismatch" and r["changes"] == []


def test_target_missing_is_judged_by_server_geometry_not_client_count(api):
    _, saved = api.save(_state([H1]))
    st = _state([H1], sel=2)                                                          # 화면의 구멍은 서버와 같지만 선택·대상이 없는 구멍 2
    s, r = api.chat("판 전체 길이를 120mm로", st, session=saved["id"], client="w", seq=1, target="hole.2.wall", base_version=chat.geom_version(st))
    assert s == 409 and r["reason"] == "target_missing" and r["changes"] == []


def test_reordered_holes_do_not_redirect_an_old_target(api):
    """구멍 순서가 바뀌면(다른 창의 저장) 옛 'hole.2.wall'은 다른 구멍을 가리킨다 → 기준 불일치로, 기준을 새로 받아도 대상 지오메트리 불일치로 거절."""
    _, saved = api.save(_state([H1, H2], sel=2))
    old = _state([H1, H2], sel=2)
    tg = {"d": H2["d"], "x": H2["x"], "y": H2["y"]}                                   # 사용자가 본 구멍 2(지름 8)
    reordered = _state([H2, H1], sel=2)
    _, saved2 = api.save(reordered, saved["id"], saved["revision"])
    s, r = api.chat("지름을 14mm로", old, session=saved["id"], client="A", seq=1, target="hole.2.wall", target_geo=tg, base_version=saved["geom_version"])
    assert s == 409 and r["reason"] == "base_mismatch"
    s, r = api.chat("지름을 14mm로", reordered, session=saved["id"], client="A", seq=2, target="hole.2.wall", target_geo=tg, base_version=saved2["geom_version"])   # 기준만 새로 받은 낡은 대상
    assert s == 409 and r["reason"] == "target_changed" and r["changes"] == []
    s, r = api.chat("지름을 14mm로", reordered, session=saved["id"], client="A", seq=3, target="hole.2.wall", target_geo={"d": 10, "x": 50, "y": 30}, base_version=saved2["geom_version"])
    assert s == 200 and [h["d"] for h in r["holes"]] == [8.0, 14.0]


# ── ③ 범위 표현 ─────────────────────────────────────────────────────────────────────────

S1 = _state([H1])


@pytest.mark.parametrize("text,scope,lx,d", [
    ("판 전체 길이를 120mm로", "whole", 120.0, 10.0),
    ("구멍은 그대로 두고 판 전체 길이를 120mm로", "whole", 120.0, 10.0),
    ("구멍 말고 판 전체 길이를 120mm로", "whole", 120.0, 10.0),
    ("구멍 지름은 바꾸지 말고 판 전체 길이를 120mm로", "whole", 120.0, 10.0),
    ("판 길이는 유지하고 이 구멍 지름만 14mm로", "part", 100.0, 14.0),
    ("판 전체 길이는 건드리지 말고 구멍을 14mm로", "part", 100.0, 14.0),
    ("지름을 14mm로", "part", 100.0, 14.0),
    ("판 전체 길이를 120mm로, 구멍 지름은 14mm로", "mixed", 120.0, 14.0),
])
def test_scope_phrases_separate_changed_and_kept(text, scope, lx, d):
    r = chat.handle(text, S1)
    assert r["ok"] and r["scope"] == scope and r["scope_info"]["scope"] == scope, r["reply"]
    assert r["params"]["lx"] == lx and r["holes"][0]["d"] == d


def test_scope_info_names_target_and_scope_and_kept():
    r = chat.handle("구멍은 그대로 두고 판 전체 길이를 120mm로", S1)
    assert r["scope_info"]["applies_to"] == "판 전체" and r["scope_info"]["target_label"] == "구멍 1 벽" and r["scope_info"]["kept"] == ["구멍은 그대로 두고"]
    r = chat.handle("지름을 14mm로", S1)
    assert r["scope_info"]["applies_to"] == "구멍 1 벽" and r["scope_info"]["kept"] == []


def test_only_keep_clauses_change_nothing():
    r = chat.handle("구멍은 그대로 두고, 판 길이도 유지하세요", S1)
    assert r["ok"] and r["changes"] == [] and "holes" not in r or r.get("holes") in (None, [])
    assert "아무것도 바꾸지 않았습니다" in r["reply"]


def test_single_clause_with_keep_word_is_not_stripped():
    r = chat.handle("형상 그대로 단면을 보여줘", S1)
    assert r["ok"] and r["scope_info"]["kept"] == []

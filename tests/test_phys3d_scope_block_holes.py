"""범위 차단·거절·질문·오류 응답이 화면 상태·구멍 목록을 지우지 않는지 보는 시험(담당 M2).

배경: 범위 차단(scope_mismatch) 응답에는 holes 필드가 없었고, 화면(applyChat)이 없는 필드를 빈 목록으로 읽어 구멍 목록과 저장 세션이 비었다.
또 모델이 낸 다른 구멍 번호를 선택 구멍으로 바꾸면서, 그 다른 구멍용 지름·위치 값이 선택 구멍에 그대로 남았다.
서버 시험의 공급자는 미리 정한 명령을 돌려주는 테스트용 응답이다(실제 AI 모델 시험이 아니다).
화면 시험은 소프트웨어 렌더러(SwiftShader) 테스트 모드 자동 측정이며 실제 GPU·실제 AI 확인이 아니다."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from cont.view.phys3d import chat
from cont.view.phys3d.server import make_server
from test_phys3d_part_ui import _pick_hole, _plate_with_hole, _say, sync_api
from test_phys3d_part_ui import _open as _open_screen

PLATE = {"lx": 100, "ly": 60, "thickness": 10}
H1, H2 = {"d": 10, "x": 50, "y": 30}, {"d": 6, "x": 20, "y": 10}
BLOCK = "구멍은 그대로 두고 구멍 지름을 14mm로 바꿔줘."      # 유지하라는 구멍을 바꾸라는 모순 문장: 범위 차단


def _need_cad():
    if not chat.cad.available():
        pytest.skip("CAD 엔진(OCP) 없음 — CAD 인수로 인정하지 않음")


def _fixed(*acts):
    class P:
        name, model = "고정응답(테스트 모드)", "fixed-1"

        def complete(self, messages, **o):
            return SimpleNamespace(text=json.dumps({"physics": {"actions": list(acts)}}, ensure_ascii=False))
    return P()


def _state(holes=(H1,), sel=1, **extra):
    return {"kind": "heat", "params": dict(PLATE), "holes": [dict(h) for h in holes], "features": [], "prev_holes": [dict(H1)] if extra.pop("prev", False) else None,
            "selection": {"type": "hole", "index": sel, "label": f"구멍 {sel} 벽"} if sel else None, **extra}


# ---------------------------------------------------------------- 서버: 차단·거절·질문 응답은 형상 필드를 싣지 않는다(기존 계약). 화면은 없는 필드를 빈 목록으로 읽지 않아야 한다
# 서버 계약 시험(test_phys3d_model_scope·part_contract)이 "차단 응답에 holes·params 없음"을 요구하므로 서버에 형상을 되돌려 싣지 않고 화면 쪽에서 고쳤다.

def test_scope_block_response_has_no_holes_field_and_no_changes():
    st = _state((H1, H2))
    r = chat.handle(BLOCK, st)
    assert r["engine"]["blocked"] == "scope_mismatch" and r["changes"] == []
    assert "holes" not in r and r["changes"] == []                                    # 화면은 이 응답에서 구멍 목록을 읽으면 안 된다


def test_model_scope_block_also_has_no_holes_field():
    st = _state((H1, H2))
    r = chat.handle(BLOCK, st, _fixed({"op": "edit_hole", "index": 1, "d": 14}))
    assert r["engine"].get("blocked") == "scope_mismatch" and r["changes"] == [] and "holes" not in r


@pytest.mark.parametrize("text,provider", [
    ("구멍 지름은 그대로 두고", None),                                          # 유지만 있는 문장
    ("이 구멍 지름을 바꿔줘", None),                                           # 값 없는 질문(되묻기)
    ("구멍은 몇 개야?", None),                                                  # 조회
])
def test_non_mutating_responses_keep_state(text, provider):
    st = _state((H1, H2))
    r = chat.handle(text, st, provider)
    assert r["changes"] == [] and r.get("holes") in (None, st["holes"])


def test_llm_failure_response_carries_state():
    class Boom:
        name, model = "고장(테스트 모드)", "boom"

        def complete(self, messages, **o):
            raise RuntimeError("테스트용 오류")
    st = _state((H1, H2))
    r = chat.handle("지름을 14mm로", st, Boom())
    assert r["ok"] is False and r["changes"] == [] and "holes" not in r


# ---------------------------------------------------------------- 서버: 선택 구멍이 있고 모델이 다른 구멍 번호를 낸 경우

def test_model_other_hole_values_do_not_leak_to_selected_hole():
    _need_cad()
    st = _state((H1, H2), sel=1)
    r = chat.handle("지름을 14mm로 바꿔줘", st, _fixed({"op": "edit_hole", "index": 2, "d": 14, "x": 25, "y": 15}))
    assert r["ok"] and r["holes"][0]["d"] == 14 and (r["holes"][0]["x"], r["holes"][0]["y"]) == (50, 30)    # 위치는 사용자가 말하지 않아 그대로
    assert r["holes"][1] == H2                                                                               # 다른 구멍은 건드리지 않는다
    assert [c["param"] for c in r["changes"]] == ["hole.1.d"]


def test_model_other_hole_values_only_is_asked_not_applied():
    _need_cad()
    st = _state((H1, H2), sel=1)
    r = chat.handle("이 구멍을 바꿔줘", st, _fixed({"op": "edit_hole", "index": 2, "x": 25, "y": 15}))
    assert r["changes"] == [] and r.get("holes") in (None, st["holes"]) and r.get("pending", {}).get("index") == 1


def test_user_stated_position_is_kept_for_selected_hole():
    _need_cad()
    st = _state((H1, H2), sel=1)
    r = chat.handle("이 구멍을 x=40 y=20으로 옮겨줘", st, _fixed({"op": "edit_hole", "index": 2, "x": 40, "y": 20}))
    assert r["ok"] and (r["holes"][0]["x"], r["holes"][0]["y"]) == (40, 20) and r["holes"][1] == H2


def test_same_index_values_are_untouched():
    _need_cad()
    st = _state((H1, H2), sel=1)
    r = chat.handle("지름을 14mm로", st, _fixed({"op": "edit_hole", "index": 1, "d": 14}))
    assert r["holes"][0]["d"] == 14 and r["holes"][1] == H2


# ---------------------------------------------------------------- 서버(HTTP): 409 거절도 상태를 바꾸지 않는다(필드 없음 = 화면이 건드리지 않음)

@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    srv = make_server(0, "scope-block-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


def _post(base, text, req, state):
    r = urllib.request.Request(base + "/api/chat", data=json.dumps({"text": text, "state": state, "req": req}).encode(), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_http_block_and_409_carry_no_holes(base):
    st = _state((H1, H2))
    s, r = _post(base, BLOCK, {"session": "sb1", "client": "c", "seq": 1, "target": "hole.1.wall", "init": True}, st)
    assert s == 200 and r["engine"]["blocked"] == "scope_mismatch" and "holes" not in r
    s2, r2 = _post(base, BLOCK, {"session": "sb1", "client": "c", "seq": 1, "target": "hole.1.wall"}, st)       # 같은 순번 재전송
    assert s2 == 409 and r2["changes"] == [] and "holes" not in r2                                                # 거절 응답은 형상 필드를 싣지 않고, 화면은 그 경우 아무것도 바꾸지 않는다


# ---------------------------------------------------------------- 화면: 실제 클릭으로 구멍 선택 → 범위 틀린 문장 → 차단 뒤에도 목록·저장 세션 유지

@pytest.fixture()
def screen(base):
    with sync_api.sync_playwright() as p:
        b, pg = _open_screen(p, base)
        yield pg, base, b
        b.close()


def _server_holes(base, sid):
    with urllib.request.urlopen(f"{base}/api/session?id={sid}", timeout=30) as r:
        return [(h["d"], h["x"], h["y"]) for h in json.loads(r.read())["state"]["holes"]]


def test_screen_scope_block_keeps_holes_selection_and_saved_session(screen):
    pg, base, b = screen
    _plate_with_hole(pg, second=True)
    _pick_hole(pg, 2)
    before = pg.evaluate("JSON.stringify({h:window.__phys.CH.holes,f:window.__phys.CH.features,p:window.__phys.CH.prev,sel:window.__phys.S.sel,gv:window.__phys.CH.gver})")
    for text in (BLOCK, BLOCK, "구멍 지름은 그대로 두고", "구멍은 몇 개야?"):               # 차단·반복 차단·유지만 있는 문장·조회: 모두 형상 필드 없는 응답
        _say(pg, text)
        after = pg.evaluate("JSON.stringify({h:window.__phys.CH.holes,f:window.__phys.CH.features,p:window.__phys.CH.prev,sel:window.__phys.S.sel,gv:window.__phys.CH.gver})")
        assert after == before and json.loads(after)["h"] and len(json.loads(after)["h"]) == 2
    pg.evaluate("window.__phys.saveSession()")
    pg.wait_for_function("window.__phys.SV.state==='saved'", timeout=20000)
    sid = pg.evaluate("window.__phys.CH.sid")
    saved = _server_holes(base, sid)
    assert saved == [(h["d"], h["x"], h["y"]) for h in json.loads(before)["h"]] and len(saved) == 2
    pg2 = b.new_page(viewport={"width": 1440, "height": 960})                                                          # 저장 후 복원해도 유지
    pg2.errs = []
    pg2.on("pageerror", lambda e: pg2.errs.append(str(e)))
    pg2.goto(base + f"/?session={sid}")
    pg2.wait_for_function("window.__phys && window.__phys.CH.holes.length===2 && window.__phys.S.sel===22", timeout=30000)
    assert pg2.evaluate("JSON.stringify(window.__phys.CH.holes)") == json.dumps(json.loads(before)["h"], separators=(",", ":"))
    assert pg.errs == [] and pg2.errs == []


# ================================================================ 추가 범위(대표 지시): 대상 바꾼 뒤 재검증 · 지름만 바꾸는 명령 · 거절 뒤 보존 · FEM 복원 표시

def test_diameter_only_ignores_model_xy_even_when_not_overlapping():
    """모델이 낸 x,y가 엉뚱한 위치지만 다른 구멍과 겹치지 않는 경우: 지름만 바꾸라고 했으므로 위치는 그대로(겹침 검사로는 못 잡는 경우)."""
    _need_cad()
    st = _state((H1, H2), sel=1)
    for idx in (1, 2):                                                                  # 번호가 선택과 같든 다르든
        r = chat.handle("지름을 14mm로 바꿔줘", st, _fixed({"op": "edit_hole", "index": idx, "d": 14, "x": 75, "y": 45}))
        assert r["ok"] and r["holes"][0] == {"d": 14, "x": 50, "y": 30} and r["holes"][1] == H2, idx
        assert [c["param"] for c in r["changes"]] == ["hole.1.d"]


def test_selection_grounding_revalidates_whole_command_overlap_and_range():
    _need_cad()
    st = _state((H1, H2), sel=1)
    ov = chat.handle("이 구멍을 x=22 y=12로 옮겨줘", st, _fixed({"op": "edit_hole", "index": 2, "x": 22, "y": 12}))    # 선택 구멍 1을 구멍 2 자리로 옮기려는 명령: 겹침
    assert ov["changes"] == [] and ov["engine"].get("blocked") == "grounded_invalid" and "겹치" in ov["reply"]
    big = chat.handle("이 구멍 지름을 200mm로", st, _fixed({"op": "edit_hole", "index": 1, "d": 200}))               # 판보다 큰 지름
    assert big["changes"] == [] and big["engine"].get("blocked") == "grounded_invalid"
    far = chat.handle("이 구멍을 x=500 y=30으로 옮겨줘", st, _fixed({"op": "edit_hole", "index": 1, "x": 500, "y": 30}))  # 판 밖
    assert far["changes"] == [] and far["engine"].get("blocked") == "grounded_invalid"
    bad_idx = chat.handle("3번 구멍 지름을 8mm로", _state((H1, H2), sel=None), _fixed({"op": "edit_hole", "index": 3, "d": 8}))
    assert bad_idx["changes"] == [] and bad_idx["engine"].get("blocked") == "grounded_invalid"


def test_fem_results_do_not_read_as_no_heat_result():
    from cont.view.phys3d import session
    st = {"kind": "heat", "params": {"heat": dict(PLATE)}, "holes": [dict(H1)], "fem": {"results": [{"run_id": "r1"}, {"run_id": "r2"}]}}
    out = session._load_results_core(st)
    assert out["state"] == "inputs_only" and out["fem_results"] == 2
    assert out["messages"][0].startswith("입력 복원 가능 · 저장 결과 없음")
    assert any("FEM 결과 2건은 따로 보존" in m and "열 계산 결과" in m for m in out["messages"])
    none = session._load_results_core({"kind": "heat", "params": {"heat": dict(PLATE)}})
    assert none["fem_results"] == 0 and not any("FEM" in m for m in none["messages"])


def _state_json(base, sid):
    with urllib.request.urlopen(f"{base}/api/session?id={sid}", timeout=30) as r:
        return json.loads(r.read())["state"]


def _ref_ids(st):
    return {role: (q.get("run_id"), q.get("result_id"), q.get("sha256")) for role, q in (st.get("result_refs") or {}).items()}


def test_rejection_autosave_and_server_restart_keep_shape_and_refs(tmp_path, monkeypatch):
    """차단·거절(409) 뒤 저장해도, 서버를 다시 시작해도 구멍·이전 형상(prev_holes)·STEP 참조·결과 참조·ready 상태가 그대로다."""
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))

    def start():
        srv = make_server(0, "scope-block-restart")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv, f"http://127.0.0.1:{srv.server_address[1]}"
    srv, base = start()
    with sync_api.sync_playwright() as p:
        b, pg = _open_screen(p, base)
        try:
            _plate_with_hole(pg, second=True)
            old = pg.evaluate("window.__phys.S.dataAt")
            pg.evaluate("p => window.__phys.commitConditions(p, 'test')", {"t_init": 250})              # 두 번째 결과: 이전(prev)이 생긴다
            pg.wait_for_function("old => window.__phys.S.dataAt !== old && window.__phys.RUN.state === 'done'", arg=old, timeout=60000)
            _say(pg, "STEP 파일로 내보내줘")
            pg.evaluate("window.__phys.saveSession()")
            pg.wait_for_function("window.__phys.SV.state==='saved'", timeout=20000)
            sid = pg.evaluate("window.__phys.CH.sid")
            ref = _state_json(base, sid)
            assert ref["step_refs"] and "current" in ref["result_refs"] and ref["prev_holes"] and len(ref["holes"]) == 2      # 결과 prev는 보 전용 기능이라 열 화면에서는 형상 prev(prev_holes)로 확인
            _pick_hole(pg, 2)
            _say(pg, BLOCK)                                                                               # 범위 차단
            seq = pg.evaluate("window.__phys.CH.rseq")
            req = {"session": sid, "client": pg.evaluate("window.__phys.PD.sid"), "seq": seq, "target": None}
            status = pg.evaluate("""async (a) => { const r = await fetch('/api/chat', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(a)}); return r.status }""",
                                 {"text": BLOCK, "state": {"kind": "heat", "params": ref["params"]["heat"] if "heat" in ref["params"] else ref["params"], "holes": ref["holes"]}, "req": req})
            assert status == 409                                                                          # 낡은 순번 거절
            pg.evaluate("window.__phys.saveSession()")                                                    # 거절 뒤 저장
            pg.wait_for_function("window.__phys.SV.state==='saved'", timeout=20000)
            after = _state_json(base, sid)
            for k in ("holes", "features", "step_refs", "prev_holes"):
                assert after.get(k) == ref.get(k), k
            assert _ref_ids(after) == _ref_ids(ref)
            srv.shutdown(); srv.server_close()                                                            # 서버 재시작(같은 데이터 폴더)
            srv, base = start()
            pg2 = b.new_page(viewport={"width": 1440, "height": 960})
            pg2.errs = []
            pg2.on("pageerror", lambda e: pg2.errs.append(str(e)))
            pg2.goto(base + f"/?session={sid}")
            pg2.wait_for_function("window.__phys && window.__phys.ready === true && window.__phys.CH.holes.length===2", timeout=40000)
            assert pg2.evaluate("[window.__phys.sceneReady, window.__phys.resultState]") == [True, "shown"]
            again = _state_json(base, sid)
            assert again["holes"] == ref["holes"] and again["step_refs"] == ref["step_refs"] and _ref_ids(again) == _ref_ids(ref)
            assert pg2.evaluate("JSON.stringify(window.__phys.CH.holes)") == json.dumps(ref["holes"], separators=(",", ":"))
            assert pg.errs == [] and pg2.errs == []
        finally:
            b.close()
            srv.shutdown()
            srv.server_close()


def test_ready_means_result_shown_and_no_result_session_waits_by_design(screen):
    """window.__phys.ready는 '결과가 표시된 상태'다. 결과 없는 정상 세션은 ready=false로 남되 sceneReady=true·resultState='none'이고 재계산 버튼이 보인다."""
    pg, base, b = screen
    assert pg.evaluate("[window.__phys.sceneReady, window.__phys.resultState, window.__phys.ready]") == [True, "shown", True]
    _say(pg, "가로 100mm 세로 60mm 두께 10mm 판을 만들어줘")
    pg.evaluate("window.__phys.saveSession()")
    pg.wait_for_function("window.__phys.SV.state==='saved'", timeout=20000)
    sid = pg.evaluate("window.__phys.CH.sid")
    path = [f for f in (__import__("pathlib").Path(__import__("os").environ["CONT_PHYS3D_DATA"]).rglob(f"{sid}*.json"))]
    assert path, "저장 파일을 찾지 못함"
    body = json.loads(path[0].read_text(encoding="utf-8"))
    body["state"].pop("result_refs", None)                                                                  # 결과를 저장하기 전의 세션(입력만)
    body["state"]["fem"] = {"saved": None, "pending": None, "results": []}
    path[0].write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    pg2 = b.new_page(viewport={"width": 1440, "height": 960})
    pg2.goto(base + f"/?session={sid}")
    pg2.wait_for_selector("#recalcnow", timeout=30000)
    assert pg2.evaluate("[window.__phys.sceneReady, window.__phys.resultState, window.__phys.ready]") == [True, "none", False]
    assert "열 해석 저장 결과가 없습니다" in pg2.inner_text("#ready")

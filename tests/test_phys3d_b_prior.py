"""B(비교 대상) 재계산이 실패했을 때 새 입력 조건과 마지막 성공 B 결과가 섞이지 않는지.

계약: 새 입력 조건은 세션 입력(params·view.b_material)에 그대로 남고, 마지막 성공 B 결과는 원래 조건(cond_sha·conditions)·원래 결과 ID로 유지되며
복원 판정이 '이전 조건의 결과'(ok_compare_prior_conditions)로 구분된다. 파일·해시가 맞는 것만으로 현재 조건의 결과로 승인하지 않는다.
화면(소프트웨어 렌더러 SwiftShader)에서는 실패 주입(B 계산 요청 중단)으로 표시·저장·재접속·재시작 뒤 구분을 확인한다."""
from __future__ import annotations

from phys_panel import show
import json
import re
import threading

import pytest

from cont.view.phys3d import chat, data, session
from cont.view.phys3d.server import make_server

sync_api = pytest.importorskip("playwright.sync_api")
HEAT = dict(chat.DEFAULTS["heat"])


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    return tmp_path


def _rec(params, role):
    return session.record_result("heat", params, data.heat_payload(params), role=role)


def _state(params, refs, b_material="aluminum"):
    return {"kind": "heat", "params": {"heat": params}, "result_refs": refs, "view": {"tab": "compare", "b_material": b_material}}


def test_prior_b_is_distinguished_in_session_and_restore(env):
    a_old, b_old = dict(HEAT), {**HEAT, "material": "aluminum"}
    new = {**HEAT, "t_edge": 40}                                              # 사용자가 새로 입력한 조건
    ref_b_old = _rec(b_old, "compare")
    ref_a_new = _rec(new, "current")
    out = session.save(_state(new, {"current": ref_a_new, "compare": ref_b_old}))
    got = session.load(out["id"])["state"]
    rs = got["restore_check"]["results"]
    assert rs["state"] == "ok_compare_prior_conditions" and rs["status"] == "ok_compare_prior_conditions"
    c = rs["roles"]["compare"]
    assert c["status"] == "ok" and c["conditions_match"] is False and c["diff_keys"] == ["t_edge"]
    assert rs["roles"]["current"]["status"] == "ok" and rs["roles"]["current"]["result_id"] == ref_a_new["result_id"]
    sc = got["saved_result"]["compare"]
    assert sc["conditions"] == {k: v for k, v in b_old.items()} and sc["run_id"] == ref_b_old["run_id"]   # B의 원래 조건·결과 ID 그대로(새 조건이 덮지 않음)
    assert sc["prior_conditions"]["diff_keys"] == ["t_edge"] and sc["prior_conditions"]["b_cond_sha"] == ref_b_old["cond_sha"]
    assert sc["prior_conditions"]["current_inputs"] == {"t_edge": 40}
    assert got["params"]["heat"]["t_edge"] == 40                               # 새 입력 조건은 세션에 그대로
    assert got["result_refs"]["compare"]["cond_sha"] == ref_b_old["cond_sha"] != ref_a_new["cond_sha"]   # 조건 해시가 따로 남는다
    assert any("이전 조건" in m for m in rs["messages"])
    # 같은 조건이면 일반 ok
    ok_b = _rec({**new, "material": "aluminum"}, "compare")
    out2 = session.save(_state(new, {"current": ref_a_new, "compare": ok_b}), sid=out["id"], base_revision=out["revision"])
    rs2 = session.load(out2["id"])["state"]["restore_check"]["results"]
    assert rs2["state"] == "ok" and rs2["roles"]["compare"]["conditions_match"] is True


def test_b_material_input_differing_from_result_is_prior(env):
    cur = dict(HEAT)
    ref_b = _rec({**cur, "material": "aluminum"}, "compare")
    ref_a = _rec(cur, "current")
    out = session.save(_state(cur, {"current": ref_a, "compare": ref_b}, b_material="copper"))   # 사용자가 B 재질을 구리로 바꿨지만 결과는 알루미늄
    rs = session.load(out["id"])["state"]["restore_check"]["results"]
    assert rs["state"] == "ok_compare_prior_conditions" and rs["roles"]["compare"]["diff_keys"] == ["material"]


def test_server_does_not_accept_wrong_current_or_kind_or_tampered_refs(env):
    cur, new = dict(HEAT), {**HEAT, "t_edge": 40}
    old_a = _rec(cur, "current")
    with pytest.raises(session.SessionError):                                   # 이전 조건 결과를 현재 결과로는 저장할 수 없다
        session.save(_state(new, {"current": old_a}))
    beam_ref = session.record_result("beam", {"load_n": 1000}, data.beam_payload({"load_n": 1000}), role="compare")
    with pytest.raises(session.SessionError):                                   # 다른 종류의 결과를 B로 저장할 수 없다
        session.save(_state(cur, {"current": old_a, "compare": beam_ref}))
    forged = dict(old_a, sha256="0" * 64)
    with pytest.raises(session.SessionError):                                   # 해시가 틀린 참조
        session.save(_state(cur, {"current": forged}))


def test_prior_state_survives_resave_without_changing_b(env):
    new = {**HEAT, "t_edge": 40}
    b_old = _rec({**HEAT, "material": "aluminum"}, "compare")
    a_new = _rec(new, "current")
    o1 = session.save(_state(new, {"current": a_new, "compare": b_old}))
    o2 = session.save(_state(new, {"current": a_new, "compare": b_old}), sid=o1["id"], base_revision=o1["revision"])   # 같은 상태로 다시 저장
    st = session.load(o2["id"])["state"]
    assert st["result_refs"]["compare"]["run_id"] == b_old["run_id"] and st["restore_check"]["results"]["state"] == "ok_compare_prior_conditions"


# ---------------- 화면: 실패 주입 ----------------
@pytest.fixture()
def base(env):
    srv = make_server(0, "b-prior-test")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.fixture()
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox", "--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        except Exception as e:
            pytest.skip(f"브라우저를 시작할 수 없다: {str(e)[:80]}")
        yield b
        b.close()


from test_phys3d_final_restore import _heat_scenario, _open, _restored, _save  # noqa: E402

SESS = "async sid=>{const j=await (await fetch('/api/session?id='+sid)).json();const s=j.state,r=s.result_refs||{};return {rev:j.revision,t_edge:((s.params||{}).heat||{}).t_edge,bmat:(s.view||{}).b_material,refs:Object.fromEntries(Object.entries(r).map(([k,v])=>[k,{run:v.run_id,rid:v.result_id,cond:v.cond_sha}])),rs:s.restore_check.results.state,diff:(s.restore_check.results.roles.compare||{}).diff_keys||null,savedB:s.saved_result&&s.saved_result.compare?s.saved_result.compare.conditions:null}}"


def _wait_saved(pg, sid, rev0):
    for _ in range(150):
        s = pg.evaluate(SESS, sid)
        if s["rev"] > rev0:
            return s
        pg.wait_for_timeout(100)
    return pg.evaluate(SESS, sid)


def test_failed_b_after_condition_change_is_marked_prior_saved_restored_and_retry_switches(browser, base):
    a = _open(browser, base + "/?example=beam")
    _heat_scenario(a, "compare", "mid")
    sid = _save(a)
    old = a.evaluate(SESS, sid)
    b_old_run = old["refs"]["compare"]["run"]
    a_old_run = old["refs"]["current"]["run"]
    assert old["rs"] == "ok"
    b = _open(browser, f"{base}/?session={sid}")
    _restored(b)
    fail = {"on": True}
    b.route("**/api/heat?*", lambda r: r.abort() if (fail["on"] and "material=aluminum" in r.request.url) else r.continue_())   # B 계산만 실패
    b.evaluate("window.__phys.commitConditions({t_edge:40},'panel')")                                # 패널 입력 → 자동 재계산(A 성공, B 실패)
    b.wait_for_function("!document.getElementById('bprior').hidden", timeout=60000)
    txt = b.evaluate("document.getElementById('bprior').innerText")
    assert "이전 조건" in txt and "t_edge" in txt
    c = b.evaluate("window.__phys.contract().work.compare_b")
    assert c["shown"] is True and c["prior_conditions"] == ["t_edge"]
    s = _wait_saved(b, sid, old["rev"])
    assert s["t_edge"] == 40 and s["refs"]["compare"]["run"] == b_old_run                           # 새 입력 조건 + B는 원래 결과 ID
    assert s["refs"]["current"]["run"] != a_old_run                                                   # A는 새 결과(실패 중에도 유지)
    assert s["rs"] == "ok_compare_prior_conditions" and s["diff"] == ["t_edge"]
    assert s["savedB"]["t_edge"] == 20                                                                # B의 조건은 새 값으로 덮이지 않았다(원래 20)
    # 재접속: 구분 유지, 계산 0
    c2 = _open(browser, f"{base}/?session={sid}")
    _restored(c2)
    assert not c2.evaluate("document.getElementById('bprior').hidden") and "이전 조건" in c2.evaluate("document.getElementById('bprior').innerText")
    assert c2.evaluate("window.__phys.S.dataB&&window.__phys.S.dataB.result_ref.run_id") == b_old_run
    assert "이전 조건" in c2.evaluate("document.getElementById('msgs').innerText")
    comp = [r for r in c2.evaluate("window.__reqlog") if re.search(r"/api/(beam|heat)\b", r["url"])]
    assert comp == []                                                                                 # 복원 중 계산 0
    # 재시도 성공 → 새 결과 ID로 전환, 표시 사라짐
    fail["on"] = False
    b.evaluate("window.__phys.commitConditions({t_edge:41},'panel')")                                # 다시 입력해 재계산(이번엔 B도 성공)
    b.wait_for_function("document.getElementById('bprior').hidden", timeout=60000)
    s2 = _wait_saved(b, sid, s["rev"])
    assert s2["refs"]["compare"]["run"] != b_old_run and s2["refs"]["compare"]["cond"] != old["refs"]["compare"]["cond"]
    assert s2["rs"] == "ok" and s2["diff"] is None


def test_prior_b_survives_server_restart(browser, tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data2"))
    def up():
        srv = make_server(0, "b-prior-restart")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv, f"http://127.0.0.1:{srv.server_address[1]}"
    srv, base = up()
    try:
        a = _open(browser, base + "/?example=beam")
        _heat_scenario(a, "compare", "mid")
        sid = _save(a)
        old = a.evaluate(SESS, sid)
        a.route("**/api/heat?*", lambda r: r.abort() if "material=aluminum" in r.request.url else r.continue_())
        a.evaluate("window.__phys.commitConditions({t_edge:40},'panel')")
        a.wait_for_function("!document.getElementById('bprior').hidden", timeout=60000)
        s = _wait_saved(a, sid, old["rev"])
        assert s["rs"] == "ok_compare_prior_conditions"
    finally:
        srv.shutdown()
        srv.server_close()
    srv2, base2 = up()                                                                                # 서버를 새로 시작
    try:
        c = _open(browser, f"{base2}/?session={sid}")
        _restored(c)
        assert not c.evaluate("document.getElementById('bprior').hidden")
        assert c.evaluate("window.__phys.S.dataB.result_ref.run_id") == s["refs"]["compare"]["run"]
        assert [r for r in c.evaluate("window.__reqlog") if re.search(r"/api/(beam|heat)\b", r["url"])] == []
    finally:
        srv2.shutdown()
        srv2.server_close()


SESS2 = "async sid=>{const j=await (await fetch('/api/session?id='+sid)).json();const s=j.state,r=s.result_refs||{};return {rev:j.revision,kind:s.kind,params:(s.params||{})[s.kind],refs:Object.fromEntries(Object.entries(r).map(([k,v])=>[k,v.run_id])),rs:s.restore_check.results.state,diff:((s.restore_check.results.roles||{}).current_prior||{}).diff_keys||null,prior:(s.saved_result||{}).prior_conditions||null,cond:(s.saved_result||{}).conditions||null}}"


def _fail_all(pg, kind):
    pg.route(f"**/api/{kind}?*", lambda r: r.abort())


def test_contract_current_prior_is_distinct_from_current(env):
    cur = dict(HEAT)
    new = {**HEAT, "t_edge": 40}
    old = _rec(cur, "current")
    out = session.save({"kind": "heat", "params": {"heat": new}, "result_refs": {"current_prior": old}, "view": {}})
    st = session.load(out["id"])["state"]
    rs = st["restore_check"]["results"]
    assert rs["state"] == "ok_prior_conditions" and rs["status"] == "ok_prior_conditions" and rs["roles"]["current_prior"]["diff_keys"] == ["t_edge"]
    assert st["saved_result"]["run_id"] == old["run_id"] and st["saved_result"]["conditions"] == cur and st["saved_result"]["prior_conditions"]["current_inputs"] == {"t_edge": 40}
    assert st["params"]["heat"]["t_edge"] == 40 and "current" not in st["result_refs"]           # 현재 조건의 결과로 승인하지 않았다
    # 같은 조건이면(경쟁으로 current_prior가 왔어도) 일반 결과로 표시
    out2 = session.save({"kind": "heat", "params": {"heat": cur}, "result_refs": {"current_prior": old}, "view": {}}, sid=out["id"], base_revision=out["revision"])
    assert session.load(out2["id"])["state"]["restore_check"]["results"]["state"] == "ok"
    # 파일이 사라지면 prior 결과도 숨기지 않고 '결과 없음'으로
    from cont.view.phys3d import fem_store
    fem_store._artifact_path(old["run_id"]).unlink()
    assert session.load(out2["id"])["state"]["restore_check"]["results"]["status"] == "no_result"


@pytest.mark.parametrize("kind", ["heat", "beam"])
def test_condition_change_then_failed_recalc_keeps_last_valid_result_as_prior_and_restores_without_compute(browser, base, kind):
    a = _open(browser, base + "/?example=beam")
    if kind == "heat":
        _heat_scenario(a, "field", "mid")
    else:
        from test_phys3d_final_restore import _say
        _say(a, "가운데에 2000N을 걸어줘")
    sid = _save(a)
    old = a.evaluate(SESS2, sid)
    assert old["rs"] == "ok" and "current" in old["refs"]
    _fail_all(a, kind)                                                                                  # 서버 계산 실패 주입
    patch = "{t_edge:40}" if kind == "heat" else "{load_n:3500}"
    a.evaluate(f"window.__phys.commitConditions({patch},'panel')")
    a.wait_for_function("window.__phys.RUN.state==='failed'", timeout=30000)
    for _ in range(100):
        s = a.evaluate(SESS2, sid)
        if s["rev"] > old["rev"]:
            break
        a.wait_for_timeout(100)
    assert s["rev"] > old["rev"]
    assert "current" not in s["refs"] and s["refs"]["current_prior"] == old["refs"]["current"]            # 마지막 유효 결과가 사라지지 않고 '이전 조건의 결과'로 남음
    assert s["rs"] == "ok_prior_conditions" and s["diff"] == (["t_edge"] if kind == "heat" else ["load_n"])
    assert s["cond"] == old["cond"]                                                                       # 결과의 원래 조건 그대로(새 입력이 덮지 않음)
    assert "저장됨" in a.evaluate("document.getElementById('sessid').textContent") and a.evaluate("document.getElementById('sessid').dataset.state") == "saved"
    # 재접속: 이전 조건의 결과 표시 + 계산 0
    c = _open(browser, f"{base}/?session={sid}")
    _restored(c)
    assert "이전 조건의 결과" in c.evaluate("document.getElementById('resbar').innerText + document.getElementById('msgs').innerText")
    assert c.evaluate("window.__phys.S.data.result_ref.run_id") == old["refs"]["current"]
    import re as _re
    assert [r for r in c.evaluate("window.__reqlog") if _re.search(r"/api/(beam|heat)\b", r["url"])] == []
    # 같은 상태로 다시 저장해도 유지
    c.evaluate("window.__phys.saveSession()")
    c.wait_for_function("document.getElementById('sessid').dataset.state==='saved'", timeout=15000)
    s2 = c.evaluate(SESS2, sid)
    assert s2["refs"].get("current_prior") == old["refs"]["current"] and "current" not in s2["refs"]
    # 재시도 성공 → 새 current, prior 사라짐
    c2 = _open(browser, f"{base}/?session={sid}")
    _restored(c2)
    show(c2, "evid")
    c2.click("#recalcbtn")
    c2.wait_for_function("!window.__phys.S.fromSaved&&window.__phys.RUN.state==='done'", timeout=60000)
    for _ in range(100):
        s3 = c2.evaluate(SESS2, sid)
        if s3["rev"] > s2["rev"]:
            break
        c2.wait_for_timeout(100)
    assert "current" in s3["refs"] and "current_prior" not in s3["refs"] and s3["refs"]["current"] != old["refs"]["current"] and s3["rs"] == "ok"


@pytest.mark.parametrize("kind", ["heat", "beam"])
def test_prior_a_survives_server_restart(browser, tmp_path, monkeypatch, kind):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data3"))
    def up():
        srv = make_server(0, "a-prior-restart")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv, f"http://127.0.0.1:{srv.server_address[1]}"
    srv, base = up()
    try:
        a = _open(browser, base + "/?example=beam")
        if kind == "heat":
            _heat_scenario(a, "field", "mid")
        else:
            from test_phys3d_final_restore import _say
            _say(a, "가운데에 2000N을 걸어줘")
        sid = _save(a)
        old = a.evaluate(SESS2, sid)
        _fail_all(a, kind)
        a.evaluate("window.__phys.commitConditions(" + ("{t_edge:40}" if kind == "heat" else "{load_n:3500}") + ",'panel')")
        a.wait_for_function("window.__phys.RUN.state==='failed'", timeout=30000)
        for _ in range(100):
            s = a.evaluate(SESS2, sid)
            if s["rev"] > old["rev"]:
                break
            a.wait_for_timeout(100)
        assert s["rs"] == "ok_prior_conditions"
    finally:
        srv.shutdown()
        srv.server_close()
    srv2, base2 = up()                                                                                # 서버를 새로 시작
    try:
        c = _open(browser, f"{base2}/?session={sid}")
        _restored(c)
        assert "이전 조건의 결과" in c.evaluate("document.getElementById('resbar').innerText")
        assert c.evaluate("window.__phys.S.data.result_ref.run_id") == old["refs"]["current"]
        assert [r for r in c.evaluate("window.__reqlog") if re.search(r"/api/(beam|heat)\b", r["url"])] == []
    finally:
        srv2.shutdown()
        srv2.server_close()

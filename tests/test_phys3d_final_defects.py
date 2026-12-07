"""최종 인수 전 남은 결함 묶음(담당 M): ① 유효성 메시지의 화면 연결 ② 선택 정보 줄 ③ 누락 결과 안내 ④ STEP 산출물의 세션 참조·보존 ⑤ 구멍 없는 판의 열 결과와 현재 CAD의 적용 관계
⑥ 같은 조건 재계산이 이전 결과(prev)를 덮는 결함.
화면 시험은 소프트웨어 렌더러(SwiftShader) 테스트 모드 자동 측정이며 실제 GPU·실제 AI 모델 확인이 아니다. STEP 바이트는 보관·해시 계약을 보는 합성 데이터다(실제 CAD 형상 검증은 test_phys3d_step_artifact)."""
from __future__ import annotations

from phys_panel import show
import base64
import hashlib
import importlib.util
import json
import shutil
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

from cont.view.phys3d import chat, data, fem_store, runlog, session, step_store
from cont.view.phys3d.server import make_server

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
_spec = importlib.util.spec_from_file_location("verify_bundle", Path(__file__).resolve().parents[1] / "tools/acceptance/verify_bundle.py")
vb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vb)

HEAT = {**chat.DEFAULTS["heat"], "lx": 200, "ly": 100, "thickness": 4, "nx": 21}
HOLE = {"d": 20, "x": 100, "y": 50}


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CONT_PHYS3D_CAD_ENGINE", "gmsh")
    runlog.LOG.clear()
    return tmp_path


def _heat_session(holes=(), features=(), params=HEAT):
    ref = session.record_result("heat", params, data.heat_payload(params))
    return session.save({"kind": "heat", "params": {"heat": params}, "holes": list(holes), "features": list(features), "result_refs": {"current": ref}})["id"], ref


def _val(sid):
    st = session.load(sid)["state"]
    return st, st["restore_check"]["validity"]["result"]


# ------------------------------------------------------------ ⑤ 구멍 없는 판의 열 결과 ↔ 현재 CAD
def test_heat_result_with_hole_is_not_applicable_to_current_cad_and_recompute_does_not_fix_it():
    sid, _ = _heat_session([HOLE])
    _, r = _val(sid)
    a = r["applicability"]
    assert r["input_basis"] == "same_input" and r["relation"] == "current"                       # 같은 입력 조건으로 계산됨(입력 기준)과
    assert a["state"] == "not_applicable_shape" and a["holes"] == 1 and a["recompute_resolves"] is False   # 현재 CAD 적용 가능 여부는 따로 판정
    assert any("구멍을 반영한 열 해석이 아니" in m and "재계산" in m and "해결되지 않" in m for m in r["messages"])
    assert r["recompute_needed"] is False                                                           # 단순 '재계산 필요'로 표시하지 않는다


def test_heat_result_with_fillet_feature_is_not_applicable_and_plain_plate_is_applicable():
    sid, _ = _heat_session([], [{"op": "pocket", "d": 14.0, "x": 70.0, "y": 30.0, "depth": 3.0}])
    assert _val(sid)[1]["applicability"]["state"] == "not_applicable_shape"
    sid2, _ = _heat_session()
    _, r2 = _val(sid2)
    assert r2["applicability"]["state"] == "applicable" and r2["input_basis"] == "same_input" and not any("반영한 열 해석이 아니" in m for m in r2["messages"])


def test_prior_conditions_and_shape_applicability_are_reported_separately():
    sid, _ = _heat_session([HOLE])
    p = session._path(sid)
    body = json.loads(p.read_text(encoding="utf-8"))
    body["state"]["params"]["heat"]["t_edge"] = 40
    p.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    _, r = _val(sid)
    assert r["input_basis"] == "prior_conditions" and r["recompute_needed"] is True                  # 이전 조건 기준: 재계산하면 풀리는 문제
    assert r["applicability"]["state"] == "not_applicable_shape" and r["applicability"]["recompute_resolves"] is False   # 형상 문제는 재계산으로 풀리지 않는다


def test_applicability_unknown_when_shape_cannot_be_checked_and_beam_is_independent():
    st = {"kind": "heat", "params": {"heat": HEAT}, "holes": [], "features": []}
    assert session._applicability(st, "복원 실패")["state"] == "unknown"
    ref = session.record_result("beam", dict(chat.DEFAULTS["beam"]), data.beam_payload(dict(chat.DEFAULTS["beam"])))
    sid = session.save({"kind": "beam", "params": {"beam": dict(chat.DEFAULTS["beam"])}, "result_refs": {"current": ref}})["id"]
    assert _val(sid)[1]["applicability"]["state"] == "applicable"


def test_old_saved_file_without_new_fields_still_loads_and_gets_applicability():
    sid, _ = _heat_session([HOLE])
    p = session._path(sid)
    body = json.loads(p.read_text(encoding="utf-8"))
    assert "step_refs" not in body["state"] and "applicability" not in json.dumps(body)               # 저장 형식은 바뀌지 않았다(판정은 읽을 때 계산)
    st, r = _val(sid)
    assert r["applicability"]["state"] == "not_applicable_shape" and st["restore_check"]["steps"] == []


# ------------------------------------------------------------ ⑥ prev 덮어쓰기
def test_same_conditions_recompute_has_same_result_id_but_new_run():
    a = session.record_result("beam", {"load_n": 1750}, data.beam_payload({"load_n": 1750}))
    b = session.record_result("beam", {"load_n": 1750}, data.beam_payload({"load_n": 1750}))
    assert a["result_id"] == b["result_id"] and a["run_id"] != b["run_id"]


def _beam_rec(n):
    return session.record_result("beam", {"load_n": n}, data.beam_payload({"load_n": n}))


def test_server_keeps_stored_prev_when_request_prev_equals_current():
    r3500, r1750 = _beam_rec(3500), _beam_rec(1750)
    s1 = session.save({"kind": "beam", "params": {"beam": {"load_n": 1750}}, "result_refs": {"current": r1750, "prev": r3500}})
    again = _beam_rec(1750)                                                                         # 같은 조건 '다시 계산'(새 실행, 같은 결과 ID)
    s2 = session.save({"kind": "beam", "params": {"beam": {"load_n": 1750}}, "result_refs": {"current": again, "prev": dict(again)}}, s1["id"], base_revision=s1["revision"])   # 낡은 화면이 prev를 덮어 보낸다
    refs = session.load(s2["id"])["state"]["result_refs"]
    assert refs["prev"]["result_id"] == r3500["result_id"] and refs["current"]["result_id"] == r1750["result_id"]
    assert refs["current"]["run_id"] == again["run_id"] and refs["prev"]["run_id"] == r3500["run_id"] != refs["current"]["run_id"]


def test_server_drops_prev_identical_to_current_when_nothing_to_preserve():
    r = _beam_rec(1750)
    s = session.save({"kind": "beam", "params": {"beam": {"load_n": 1750}}, "result_refs": {"current": r, "prev": dict(r)}})
    assert "prev" not in session.load(s["id"])["state"]["result_refs"]


def test_old_saved_file_with_prev_equal_current_is_reported_on_restore():
    r3500, r1750 = _beam_rec(3500), _beam_rec(1750)
    s = session.save({"kind": "beam", "params": {"beam": {"load_n": 1750}}, "result_refs": {"current": r1750, "prev": r3500}})
    p = session._path(s["id"])
    body = json.loads(p.read_text(encoding="utf-8"))
    body["state"]["result_refs"]["prev"] = dict(body["state"]["result_refs"]["current"])             # 이미 덮인 과거 저장본을 만든다(서버가 쓰는 경로가 아님)
    p.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    r = session.load(s["id"])["state"]["restore_check"]["validity"]["result"]
    assert r["prev_same_as_current"] is True and any("이전 결과가 현재와 같은 조건" in m for m in r["messages"])


# ------------------------------------------------------------ ④ STEP 산출물의 세션 참조·보존·복원
def _put_step(payload: bytes):
    return step_store.put({"b64": base64.b64encode(payload).decode(), "sha256": hashlib.sha256(payload).hexdigest(), "version": "v-test"})


def _session_with_step(raw=b"ISO-10303-21; test-mode synthetic step bytes;\nEND-ISO-10303-21;\n"):
    rec = _put_step(raw)
    ref = _beam_rec(1750)
    s = session.save({"kind": "beam", "params": {"beam": {"load_n": 1750}}, "result_refs": {"current": ref}, "step_refs": [{"artifact_id": rec["artifact_id"], "sha256": "화면이 보낸 값은 믿지 않는다"}]})
    return s, rec, raw


def test_session_rewrites_step_refs_from_store_and_rejects_unknown_ids():
    s, rec, raw = _session_with_step()
    st = session.load(s["id"])["state"]
    assert st["step_refs"] == [{"artifact_id": rec["artifact_id"], "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw), "cad_version": "v-test"}]
    assert [x["status"] for x in st["restore_check"]["steps"]] == ["ok"]
    with pytest.raises(session.SessionError):
        session.save({"kind": "beam", "params": {"beam": {}}, "step_refs": [{"artifact_id": "step-" + "0" * 20}]})


def test_manifest_records_step_files_and_refs_with_hash_check(tmp_path):
    import preserve_manifest as pm
    s, rec, raw = _session_with_step()
    m = pm.build(tmp_path / "data", s["id"])
    kinds = sorted(f["kind"] for f in m["files"])
    assert kinds == ["result", "session", "step", "step_meta"] and not m["missing"]
    f = next(x for x in m["files"] if x["kind"] == "step")
    assert f["path"] == f"artifacts/step/{rec['artifact_id']}.step" and f["sha256"] == hashlib.sha256(raw).hexdigest() and f["bytes"] == len(raw)
    assert m["step_refs"] == [{"artifact_id": rec["artifact_id"], "sha256": f["sha256"], "bytes": len(raw), "cad_version": "v-test", "file_sha256": f["sha256"], "ok": True}]


def test_step_bundle_restores_same_id_same_bytes_in_new_location_and_verifier_checks_step(tmp_path, monkeypatch):
    import preserve_manifest as pm
    s, rec, raw = _session_with_step()
    out = tmp_path / "bundle"
    monkeypatch.setattr(sys, "argv", ["x", "--data", str(tmp_path / "data"), "--session", s["id"], "--bundle-out", str(out), "--expect-revision", "1"])
    assert pm.main() == 0
    man = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    (out / vb.SUMS).write_text("".join(f"{x['sha256']}  {x['path']}\n" for x in man["files"]) + f"{vb.sha256_file(str(out / 'manifest.json'))}  manifest.json\n", encoding="utf-8")
    assert vb.verify_dir(str(out))["ok"] and vb.verify_dir(str(out))["step"] == {"checked": 1, "bad": []}
    restore = tmp_path / "restore"
    shutil.copytree(out, restore)
    shutil.rmtree(tmp_path / "data")                                                                # 작업 폴더에 기대지 않는다
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(restore))
    back = step_store.get(rec["artifact_id"])                                                      # 복원 위치에서 같은 ID로 같은 바이트
    assert back["raw"] == raw and back["sha256"] == hashlib.sha256(raw).hexdigest()
    st = session.load(s["id"])["state"]
    assert [x["status"] for x in st["restore_check"]["steps"]] == ["ok"] and st["step_refs"][0]["artifact_id"] == rec["artifact_id"]
    srv = make_server(0, "final-defects")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/cad/step?id={rec['artifact_id']}", timeout=20) as r:
            assert r.read() == raw
    finally:
        srv.shutdown()
        srv.server_close()
    (restore / "artifacts" / "step" / f"{rec['artifact_id']}.step").write_bytes(raw + b"x")           # 바이트가 바뀌면 검증기와 복원이 모두 잡는다
    assert vb.verify_dir(str(restore))["ok"] is False and vb.verify_dir(str(restore))["step"]["bad"]
    assert session.load(s["id"])["state"]["restore_check"]["steps"][0]["status"] == "hash_mismatch"


def test_manifest_flags_missing_step_file(tmp_path, monkeypatch):
    import preserve_manifest as pm
    s, rec, _ = _session_with_step()
    (step_store.store_dir() / f"{rec['artifact_id']}.step").unlink()
    m = pm.build(tmp_path / "data", s["id"])
    assert [x["ref"] for x in m["missing"]] == [rec["artifact_id"]]
    monkeypatch.setattr(sys, "argv", ["x", "--data", str(tmp_path / "data"), "--session", s["id"]])
    assert pm.main() == 2


# ------------------------------------------------------------ 화면(테스트 모드 렌더러)
pytest.importorskip("playwright.sync_api")
from test_phys3d_close_ui import _page, _recalc, _restored, _saved, _server_json, browser  # noqa: E402,F401
from test_phys3d_part_ui import _dlg_say, _open, _pick_hole, _plate_with_hole, sync_api  # noqa: E402


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "data"))
    srv = make_server(0, "final-defects-ui")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


def test_selection_info_line_follows_pick_immediately_and_after_edit(base):
    with sync_api.sync_playwright() as p:
        b, pg = _open(p, base)
        _plate_with_hole(pg, second=True)
        line = "()=>({sel:document.getElementById('sel').textContent,bar:document.getElementById('selbar').textContent,pdn:document.getElementById('pdn').textContent})"
        for n, want in ((1, "구멍 1 벽"), (2, "구멍 2 벽"), (1, "구멍 1 벽")):            # 선택 직후 같은 틱에서 방금 고른 구멍을 보인다(직전 선택이 아니라)
            _pick_hole(pg, n)
            v = pg.evaluate(line)
            assert v["sel"] == want and want in v["bar"] and v["pdn"] == want, v
        assert "지름 10 mm" in pg.evaluate(line)["bar"]
        _dlg_say(pg, "지름을 14mm로")                                                              # 수정 전: 편집 뒤에도 선택 정보 줄이 이전 지름(10)을 보였다
        pg.wait_for_function("window.__phys.CH.holes[0].d===14", timeout=20000)
        bar = pg.evaluate(line)["bar"]
        assert "지름 14 mm" in bar and "지름 10 mm" not in bar, bar
        assert not pg.errs, pg.errs
        b.close()


def test_same_conditions_recalc_keeps_prev_and_screen_flags_equal_ids(browser, base):
    a = _page(browser, base + "/?example=beam")
    for n in (1000, 2000, 3500, 1750):
        _recalc(a, {"load_n": n})
    sid = _saved(a)
    before = _server_json(a, sid)["state"]["result_refs"]
    assert before["current"]["result_id"] != before["prev"]["result_id"]
    b = _page(browser, f"{base}/?session={sid}")
    _restored(b)
    old = b.evaluate("window.__phys.S.dataAt")
    show(b, "evid")
    b.click("#recalcbtn")                                                                           # 같은 1750 N 조건을 실제 '재계산' 단추로 다시 계산
    b.wait_for_function("old => window.__phys.S.dataAt !== old && window.__phys.RUN.state === 'done'", arg=old, timeout=30000)
    _saved(b)
    after = _server_json(b, sid)["state"]["result_refs"]
    assert after["current"]["result_id"] == before["current"]["result_id"] and after["current"]["run_id"] != before["current"]["run_id"]   # 현재: 1750 N, 새 실행
    assert after["prev"]["result_id"] == before["prev"]["result_id"] != after["current"]["result_id"]                                    # 이전: 3500 N 그대로
    assert after["prev"]["run_id"] == before["prev"]["run_id"] != after["current"]["run_id"]
    assert b.evaluate("window.__phys.S.prev.results.deflection.max_mm") != b.evaluate("window.__phys.S.data.results.deflection.max_mm")
    assert a.errs == [] and b.errs == []


def test_restore_screen_shows_equal_prev_notice_validity_and_unavailable(browser, base):
    r3500, r1750 = _beam_rec(3500), _beam_rec(1750)
    s = session.save({"kind": "beam", "params": {"beam": {"load_n": 1750}}, "result_refs": {"current": r1750, "prev": r3500}})
    p = session._path(s["id"])
    body = json.loads(p.read_text(encoding="utf-8"))
    body["state"]["result_refs"]["prev"] = dict(body["state"]["result_refs"]["current"])
    p.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    pg = _page(browser, f"{base}/?session={s['id']}")
    _restored(pg)
    txt = pg.inner_text("#resbar") + pg.inner_text("#msgs")
    assert "이전 결과가 현재와 같은 조건" in pg.inner_text("#resbar") and "같은 입력 조건으로 계산됨" in pg.inner_text("#resbar") and txt


def test_restore_screen_shows_cad_applicability_and_missing_result_follow_ups(browser, base):
    sid, ref = _heat_session([HOLE])
    pg = _page(browser, f"{base}/?session={sid}", wait_ready=False)
    pg.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=90000)
    bar = pg.inner_text("#resbar")
    assert "같은 입력 조건으로 계산됨" in bar and "현재 CAD에 적용 불가" in bar and "재계산으로 해결되지 않음" in bar and "구멍을 반영한 열 해석이 아니" in bar, bar
    assert "[결과 유효성]" in pg.inner_text("#msgs")
    fem_store._artifact_path(ref["run_id"]).unlink()                                                 # 현재 결과 산출물을 지운 복본
    pg2 = _page(browser, f"{base}/?session={sid}", wait_ready=False)
    pg2.wait_for_function("document.getElementById('msgs').innerText.includes('복원했습니다')", timeout=90000)
    bar2 = pg2.inner_text("#resbar")
    assert "사용할 수 없는 결과" in bar2 and "가능한 후속 작업" in bar2 and "입력 조건 확인" in bar2, bar2
    assert pg.errs == [] and pg2.errs == []

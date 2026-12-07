"""저장 도중 프로세스 중단(⑦): 격리 서버가 저장 처리 중임을 신호 파일로 확인한 뒤 SIGKILL 등가로 끝내고, 재시작 때
이전 유효본 또는 완전히 확정된 새 저장본만 열리는지 본다. 부분 파일·미완성 결과 참조가 정상 저장으로 표시되면 실패.
이 시험은 테스트 모드(실제 AI·GPU 없음)의 저장·복원 로직 검증이다. 한계: 프로세스 강제 종료이며, 전원 차단·운영체제 장애(fsync가 지켜야 하는 경우)는 재현하지 않는다."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from srvstart import start_line

LAUNCH = r'''
import os, pathlib, time
_orig = os.replace
which, when = os.environ["CONT_TEST_HOLD"].split(":")
sig = pathlib.Path(os.environ["CONT_TEST_SIGNAL"])
def rp(src, dst, *a, **k):
    d = pathlib.Path(dst)
    if d.suffix == ".json" and d.parent.name == which:
        if when == "before":
            sig.write_text("saving:" + d.name + "|tmp_exists=" + str(pathlib.Path(src).exists()))
            time.sleep(3600)
        r = _orig(src, dst, *a, **k)
        sig.write_text("saved:" + d.name)
        time.sleep(3600)
        return r
    return _orig(src, dst, *a, **k)
os.replace = rp
from cont.view.phys3d import server
server.main(["--port", "0"])
'''


def _env(data: Path, **extra):
    return dict(os.environ, CONT_PHYS3D_DATA=str(data), PYTHONPATH=os.pathsep.join(sys.path), **extra)


def _start(data: Path, hold: str | None = None, sig: Path | None = None):
    cmd = [sys.executable, "-c", LAUNCH] if hold else [sys.executable, "-m", "cont.view.phys3d.server", "--port", "0"]
    env = _env(data, **({"CONT_TEST_HOLD": hold, "CONT_TEST_SIGNAL": str(sig)} if hold else {}))
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    line = start_line(p)
    assert line.startswith("http://"), line
    return p, line.split()[0]


def _get(url: str):
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def _post_async(url: str, body: dict):
    out: dict = {}
    def run():
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                out["code"] = r.status
        except Exception as e:                                              # 서버가 죽으면 연결 오류로 끝난다(이것이 정상)
            out["err"] = type(e).__name__
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t, out


def _wait_signal(sig: Path, prefix: str, timeout=30.0) -> str:
    end = time.time() + timeout
    while time.time() < end:
        if sig.exists() and sig.read_text().startswith(prefix):
            return sig.read_text()
        time.sleep(0.05)
    raise AssertionError(f"저장 처리 중 신호를 받지 못했습니다({prefix}): 서버가 그 지점에 도달하지 않았다면 이 시험은 성립하지 않습니다")


@pytest.fixture()
def seed(tmp_path, monkeypatch):
    """rev1(하중 8000 N 결과 참조)을 서버 밖에서 저장해 둔다. 새 저장(rev2)용 결과 산출물은 디스크에 있되 아직 어느 세션도 참조하지 않는다."""
    data = tmp_path / "data"
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(data))
    from cont.view.phys3d import data as d, session
    r1 = session.record_result("beam", {"load_n": 8000}, d.beam_payload({"load_n": 8000}))
    s1 = session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": {"current": r1}})
    r2 = session.record_result("beam", {"load_n": 9000}, d.beam_payload({"load_n": 9000}))
    state2 = {"kind": "beam", "params": {"beam": {"load_n": 9000}}, "result_refs": {"current": r2}}
    return {"data": data, "sid": s1["id"], "r1": r1, "r2": r2, "state2": state2, "tmp": tmp_path}


def _kill(p):
    p.kill()                                                                # Windows는 TerminateProcess, 그 밖에는 SIGKILL: 종료 처리기를 거치지 않는다
    p.wait(timeout=15)


def _opened(url: str, sid: str):
    code, body = _get(f"{url}/api/session?id={sid}")
    return code, body


def test_kill_while_saving_update_keeps_previous_valid_version_and_save_can_continue(seed):
    sig = seed["tmp"] / "sig1"
    p, url = _start(seed["data"], "sessions:before", sig)
    t, out = _post_async(url + "/api/session", {"id": seed["sid"], "base_revision": 1, "state": seed["state2"]})
    msg = _wait_signal(sig, "saving:")
    assert "tmp_exists=True" in msg                                         # 새 내용은 임시 파일에 다 쓴 상태, 아직 교체 전
    _kill(p)
    t.join(timeout=20)
    assert "code" not in out                                                # 클라이언트는 저장 성공 응답을 받지 못했다
    leftovers = [f.name for f in (seed["data"] / "sessions").iterdir()]
    assert any(n.endswith(".tmp") for n in leftovers)                       # 중단 흔적(임시 파일)은 남아 있다: 사실로 기록
    p2, url2 = _start(seed["data"])
    try:
        code, body = _opened(url2, seed["sid"])
        assert code == 200 and body["revision"] == 1                        # 이전 유효본만 열린다
        assert body["state"]["params"]["beam"]["load_n"] == 8000
        assert body["state"]["result_refs"]["current"]["run_id"] == seed["r1"]["run_id"]
        assert body["state"]["restore_check"]["results"]["status"] == "ok"
        assert json.dumps(seed["r2"]["run_id"]) not in json.dumps(body["state"]["result_refs"])   # 끝나지 않은 저장의 결과 참조가 정상 저장에 섞이지 않았다
        req = urllib.request.Request(url2 + "/api/session", data=json.dumps({"id": seed["sid"], "base_revision": 1, "state": seed["state2"]}).encode(), headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=30) as r:
            sv = json.loads(r.read())
        assert sv["revision"] == 2                                          # 같은 기준 리비전으로 다시 저장하면 막히지 않고 완결된다
        code, body2 = _opened(url2, seed["sid"])
        assert body2["revision"] == 2 and body2["state"]["result_refs"]["current"]["run_id"] == seed["r2"]["run_id"] and body2["state"]["restore_check"]["results"]["status"] == "ok"
    finally:
        _kill(p2)


def test_kill_while_saving_first_version_leaves_no_session(seed):
    sig = seed["tmp"] / "sig2"
    sid = "feedfacefeedface"
    p, url = _start(seed["data"], "sessions:before", sig)
    t, out = _post_async(url + "/api/session", {"id": sid, "state": seed["state2"]})
    _wait_signal(sig, "saving:")
    _kill(p)
    t.join(timeout=20)
    assert not (seed["data"] / "sessions" / f"{sid}.json").exists()         # 반쪽 파일이 세션으로 남지 않는다
    p2, url2 = _start(seed["data"])
    try:
        code, body = _opened(url2, sid)
        assert code == 404 and "저장된 세션이 없습니다" in body["error"]
        code, body = _opened(url2, seed["sid"])
        assert code == 200 and body["revision"] == 1                         # 다른 세션은 영향 없음
    finally:
        _kill(p2)


def test_kill_right_after_replace_opens_only_the_fully_committed_new_version(seed):
    sig = seed["tmp"] / "sig3"
    p, url = _start(seed["data"], "sessions:after", sig)
    t, out = _post_async(url + "/api/session", {"id": seed["sid"], "base_revision": 1, "state": seed["state2"]})
    _wait_signal(sig, "saved:")
    _kill(p)
    t.join(timeout=20)
    assert "code" not in out                                                # 디스크에는 새 저장이 확정됐지만 클라이언트는 응답을 못 받았다(재전송은 base_revision 충돌로 알린다)
    p2, url2 = _start(seed["data"])
    try:
        code, body = _opened(url2, seed["sid"])
        assert code == 200 and body["revision"] == 2 and body["state"]["restore_check"]["results"]["status"] == "ok"
        assert body["state"]["result_refs"]["current"]["run_id"] == seed["r2"]["run_id"]
        req = urllib.request.Request(url2 + "/api/session", data=json.dumps({"id": seed["sid"], "base_revision": 1, "state": seed["state2"]}).encode(), headers={"Content-Type": "application/json"}, method="POST")
        with pytest.raises(urllib.error.HTTPError) as ei:
            urllib.request.urlopen(req, timeout=30)
        assert ei.value.code == 409                                         # 응답을 못 받은 창이 같은 기준으로 다시 보내면 덮어쓰지 않고 충돌로 알린다
    finally:
        _kill(p2)


def test_kill_while_writing_result_artifact_leaves_no_partial_result_and_session_unchanged(seed):
    sig = seed["tmp"] / "sig4"
    p, url = _start(seed["data"], "results:before", sig)
    before = {f.name for f in (seed["data"] / "results").glob("*.json")}
    t2 = threading.Thread(target=lambda: _safe_get(url + "/api/beam?load_n=1234"), daemon=True)
    t2.start()
    _wait_signal(sig, "saving:")
    _kill(p)
    t2.join(timeout=20)
    after = {f.name for f in (seed["data"] / "results").glob("*.json")}
    assert after == before                                                  # 결과 산출물 정식 파일이 하나도 생기지 않았다(반쪽 파일 없음)
    p2, url2 = _start(seed["data"])
    try:
        code, body = _opened(url2, seed["sid"])
        assert code == 200 and body["revision"] == 1 and body["state"]["restore_check"]["results"]["status"] == "ok"
    finally:
        _kill(p2)


def _safe_get(url):
    try:
        urllib.request.urlopen(url, timeout=30).read()
    except Exception:
        pass


def test_truncated_session_file_is_reported_corrupt_and_never_overwritten(seed):
    """원인과 무관하게 손상된 세션 파일은 정상 저장으로 열리지 않고, 새 저장이 덮어쓰지도 않는다."""
    from cont.view.phys3d import session
    sp = session._path(seed["sid"])
    good = sp.read_bytes()
    sp.write_bytes(good[: len(good) // 2])
    with pytest.raises(session.SessionError, match="손상"):
        session.load(seed["sid"])
    with pytest.raises(session.SessionError, match="덮어쓰지"):
        session.save(seed["state2"], seed["sid"], base_revision=1)
    assert sp.read_bytes() == good[: len(good) // 2]                        # 손상본을 그대로 두어 사람이 판단할 수 있게 한다

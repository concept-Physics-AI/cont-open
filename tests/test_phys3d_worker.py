"""원격 CAD 작업자: 같은 형상 버전으로 메시·STEP이 돌아오고, 취소·연결 실패가 마지막 유효 형상을 해치지 않는다."""
import base64
import threading
import time

import pytest

from cont.view.phys3d import cad, cadjob, cadworker, chat
from cont.view.phys3d.jobs import JobStore

pytestmark = pytest.mark.skipif(not cad.available(), reason="CAD 엔진(OCP) 없음 — 작업자 시험은 인수로 세지 않음")


@pytest.fixture()
def worker():
    srv = cadworker.make_worker("127.0.0.1", 0, "tok")
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    old = dict(cadjob._CFG)
    cadjob.configure(url, "tok")
    cadjob._DESC.clear()
    yield url
    cadjob._CFG.update(old)
    srv.shutdown()


SPEC = {"kind": "plate", "dims": {"lx": 100, "ly": 60, "thickness": 10}, "holes": [{"d": 10, "x": 30, "y": 30}], "features": [], "mesh": "standard", "step": True}


def test_remote_result_has_one_version_for_shape_mesh_step(worker):
    r = cadjob.run(SPEC)
    assert r["computed_on"]["where"] == "remote"
    assert r["version"] == r["mesh"]["version"] == r["step"]["version"]
    assert r["step"]["reopen"]["matches_model"] is True
    import hashlib
    assert hashlib.sha256(base64.b64decode(r["step"]["b64"])).hexdigest() == r["step"]["sha256"]


def test_remote_equals_local(worker):
    remote = cadjob.run(SPEC)
    cadjob._CFG["url"] = ""
    local = cadjob.run_spec(SPEC)
    assert remote["version"] == local["version"] and abs(remote["validate"]["volume_mm3"] - local["validate"]["volume_mm3"]) < 1e-9 and remote["step"]["reopen"]["volume_mm3"] == pytest.approx(local["step"]["reopen"]["volume_mm3"])  # STEP 파일은 쓴 시각이 들어가 해시가 매번 다르다


def test_chat_hole_edit_runs_remote_and_reports_location(worker):
    r = chat.handle("판 만들어줘", {}, None)
    r = chat.handle("지름 10mm 구멍을 중심에 뚫어줘", {"kind": "heat", "params": r.get("params"), "holes": [], "features": []}, None)
    assert r["ok"] and "원격 CAD 계산 환경" in r["reply"] and len(r["holes"]) == 1


def test_wrong_token_and_dead_worker_fail_cleanly(worker):
    cadjob._CFG["token"] = "bad"
    with pytest.raises(cadjob.CadWorkerError):
        cadjob.run(SPEC)
    cadjob.configure("http://127.0.0.1:9", "tok")
    r = chat.handle("지름 10mm 구멍을 x 60 y 30에 뚫어줘", {"kind": "heat", "params": {"lx": 100, "ly": 60, "thickness": 10}, "holes": [{"d": 8, "x": 20, "y": 20}], "features": []}, None)
    assert r["ok"] is False and r["kept_last_valid_shape"] is True and "연결하지 못했습니다" in r["reply"]


def test_cancel_running_job_drops_result(worker):
    slow = lambda spec, prog, canc: (time.sleep(0.4), prog("형상 생성", 0.1), canc() and (_ for _ in ()).throw(cadjob.Canceled()), {"ok": True})[-1]
    st = JobStore(slow)
    j = st.submit({})
    time.sleep(0.1)
    st.cancel(j.id)
    time.sleep(0.6)
    assert j.status == "canceled" and j.result is None

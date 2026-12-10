"""실제 ConT Physics 서버로 추적 연결을 확인하는 전용 진단 시험(v2.5 N25-03). CONT_TRACE_PROBE=1일 때만 일부러 실패한다.
격리된 시험 데이터 폴더에서: 화면 열기 → 화면이 보내는 실행 ID 헤더(X-Exec-Id)로 서버 요청 → 의도적 assertion 실패.
같은 실행 ID가 trace(네트워크)와 서버의 접근 기록(runs/access.jsonl)에 남는지는 tools/check_trace_probe.py가 확인한다. 사용자 문장·토큰은 보내지 않는다."""
from __future__ import annotations

import os
import shutil
import threading

import pytest


pytestmark = pytest.mark.browser
EXEC_ID = "trace-real-7f3a"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """gmsh 없이도 도는 실제 Physics 서버(격리된 임시 데이터 폴더). 이 진단은 CAD 계산이 아니라 요청 연결만 본다."""
    from cont.view.phys3d.server import make_server
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(tmp_path / "d"))
    monkeypatch.setenv("CONT_ACCESS_LOG", "1")                              # 접근 기록은 기본 꺼짐: 이 진단에서만 켠다
    s = make_server(0, "trace-real", None)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{s.server_address[1]}", None, None
    finally:
        s.shutdown()
        s.server_close()


@pytest.fixture(scope="module")
def br():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.mark.skipif(os.environ.get("CONT_TRACE_PROBE") != "1", reason="[allowed-skip] 추적 확인 전용: 일부러 실패하는 시험이라 전용 진단 작업(trace-probe)에서만 CONT_TRACE_PROBE=1로 돈다")
def test_real_server_trace_fails_on_purpose(br, env, tmp_path):
    base, prov, f = env
    ctx = br.new_context()
    pg = ctx.new_page()
    pg.goto(base + "/")
    pg.evaluate("window.__execId='" + EXEC_ID + "'")                      # 화면이 복원 때 쓰는 실행 ID와 같은 경로
    st = pg.evaluate("async ()=>{const r=await fetch('/api/info');return r.status}")
    log = os.path.join(os.environ["CONT_PHYS3D_DATA"], "runs", "access.jsonl")
    out = os.environ.get("CONT_TRACE_DIR")
    if out and os.path.exists(log):
        shutil.copyfile(log, os.path.join(out, "server-real-access.jsonl"))   # 서버 쪽 기록을 증거 폴더에 함께 남긴다
    assert st == 201, "의도적 실패: 서버가 준 상태는 200이다"

"""실제 프로세스 종료 시험용 자식 서버(시험 전용: 운영 코드 경로에 정지점을 넣지 않는다).

인자: 데이터 폴더, 정지점 이름(없으면 '-'), 호출 기록 파일, 포트 기록 파일.
정지점에 닿으면 os._exit(99)로 프로세스를 즉시 끝낸다(정상 종료 처리·finally가 돌지 않는다). 솔버 작업자를 띄운 횟수는 호출 기록 파일에 한 줄씩 남긴다.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

data, stop, spawn_log, port_file = sys.argv[1:5]
os.environ["CONT_PHYS3D_DATA"] = data
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from cont.view.phys3d import gen_review as gr  # noqa: E402
from cont.view.phys3d import gen_target as gt  # noqa: E402
from cont.view.phys3d.server import make_server  # noqa: E402


def die():
    os._exit(99)


class _P:
    """실제 작업자 프로세스를 감싼다. cancel_saved에서는 취소를 걸 틈이 생기도록 계산 시작 전에 잠시 기다린다."""

    def __init__(self, p):
        self._p = p

    def __getattr__(self, k):
        return getattr(self._p, k)

    def communicate(self, *a, **k):
        if stop == "cancel_saved":
            time.sleep(6)
        return self._p.communicate(*a, **k)


_Popen = subprocess.Popen


def popen(cmd, *a, **k):
    p = _Popen(cmd, *a, **k)
    if any("gen_calc" in str(c) for c in (cmd if isinstance(cmd, (list, tuple)) else [cmd])):
        with open(spawn_log, "a", encoding="utf-8") as f:
            f.write(f"spawn pid={p.pid}\n")
        if stop == "solver_running":
            time.sleep(1.0)                                  # 작업자가 실제로 일을 시작한 뒤
            die()
        return _P(p)
    return p


subprocess.Popen = popen                                    # gr.subprocess도 같은 모듈이다
if stop == "file_saved":
    _save = gt.save_result_file

    def save(*a, **k):
        r = _save(*a, **k)
        die()
    gt.save_result_file = save
if stop == "journal_saved":
    _wj = gr._write_journal

    def wj(*a, **k):
        _wj(*a, **k)
        die()
    gr._write_journal = wj
if stop == "cancel_saved":
    _mut = gt._mutate

    def mut(tid, f):
        rec, x = _mut(tid, f)
        if any(r.get("state") == "cancel_requested" for r in rec.get("runs", [])):
            die()
        return rec, x
    gt._mutate = mut


class Prov:
    name, model = "test-mode", "t"

    def complete(self, messages, **opts):
        from cont_models.llm import LLMResponse
        return LLMResponse(text="테스트용 응답", provider="test", model="t")


srv = make_server(0, "crash-child", Prov())
with open(port_file, "w", encoding="utf-8") as f:
    f.write(str(srv.server_address[1]))
threading.Thread(target=srv.serve_forever, daemon=True).start()
while True:
    time.sleep(0.5)

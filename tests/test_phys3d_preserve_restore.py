"""보존 → 독립 복원(⑥): '비교 전'과 '재계산 후' 상태를 각각 같은 스냅샷에서 보존해(번들), 각각 별도 포트의 격리 서버가 번들의 필수 참조 파일만으로 열어 보게 한다.
이전 결과 파일을 실제로 뺀 복본도 연다. 복원은 계산하지 않는다(서버 compute_runs 0, 이 시험이 보낸 요청은 조회 GET뿐).
테스트 모드(실제 AI·GPU 없음)에서 보존·복원 로직을 검증하며, 실제 모델 흐름의 검증이 아니다."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest
from srvstart import start_line

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))


def _start(data: Path):
    p = subprocess.Popen([sys.executable, "-m", "cont.view.phys3d.server", "--port", "0"], env=dict(os.environ, CONT_PHYS3D_DATA=str(data), PYTHONPATH=os.pathsep.join(sys.path)),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    line = start_line(p)
    assert line.startswith("http://"), line
    return p, line.split()[0]


REQUESTS: list[str] = []


def _get(url: str):
    REQUESTS.append("GET " + url.split("//", 1)[1].split("/", 1)[1].split("?")[0])
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.loads(r.read())


def _preserve(pm, data: Path, sid: str, out: Path, rev: int, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["x", "--data", str(data), "--session", sid, "--bundle-out", str(out), "--expect-revision", str(rev)])
    assert pm.main() == 0
    return json.loads((out / "manifest.json").read_text(encoding="utf-8"))


def test_before_and_after_recompute_bundles_restore_independently_without_computing(tmp_path, monkeypatch):
    data = tmp_path / "work"
    monkeypatch.setenv("CONT_PHYS3D_DATA", str(data))
    from cont.view.phys3d import data as d, session
    import preserve_manifest as pm
    r3500 = session.record_result("beam", {"load_n": 3500}, d.beam_payload({"load_n": 3500}))
    s1 = session.save({"kind": "beam", "params": {"beam": {"load_n": 3500}}, "result_refs": {"current": r3500}})
    sid = s1["id"]
    m1 = _preserve(pm, data, sid, tmp_path / "bundle_before", 1, monkeypatch)                                   # 비교 전
    r8000 = session.record_result("beam", {"load_n": 8000}, d.beam_payload({"load_n": 8000}))
    r_prev = dict(r3500)
    session.save({"kind": "beam", "params": {"beam": {"load_n": 8000}}, "result_refs": {"current": r8000, "prev": r_prev}}, sid, base_revision=1)
    m2 = _preserve(pm, data, sid, tmp_path / "bundle_after", 2, monkeypatch)                                    # 재계산 후(이전 결과를 비교 대상으로 가짐)
    assert m1["session_revision"] == 1 and m2["session_revision"] == 2
    assert {f["kind"] for f in m1["files"]} == {"session", "result"} and sum(f["kind"] == "result" for f in m2["files"]) == 2

    # 작업 폴더와 무관한 복원 위치: 번들 파일만(필수 참조만) 복사한 세 개의 데이터 폴더
    dirs = {}
    for name, b, man in (("before", "bundle_before", m1), ("after", "bundle_after", m2), ("after_prev_removed", "bundle_after", m2)):
        dst = tmp_path / f"restore_{name}"
        shutil.copytree(tmp_path / b, dst)
        dirs[name] = dst
        listed = {f["path"] for f in man["files"]} | {"manifest.json"}
        present = {x.relative_to(dst).as_posix() for x in dst.rglob("*") if x.is_file()}
        assert present == listed                                                                                  # 필요한 참조만 있고 그 밖의 파일은 없다
    (dirs["after_prev_removed"] / "results" / f"{r_prev['run_id']}.json").unlink()                               # 이전 결과 파일을 실제로 뺀다
    shutil.rmtree(tmp_path / "work")                                                                              # 작업 폴더도 치워서 복원이 거기에 기대지 않음을 보인다

    procs = {n: _start(p) for n, p in dirs.items()}                                                              # 별도 포트 3개
    try:
        assert len({u for _, u in procs.values()}) == 3
        got = {n: _get(f"{u}/api/session?id={sid}") for n, (_, u) in procs.items()}
        for n, (_, u) in procs.items():
            assert _get(u + "/api/info")["compute_runs"] == 0 and _get(u + "/api/compute_log")["total"] == 0
        b, a, r = got["before"], got["after"], got["after_prev_removed"]
        assert b["revision"] == 1 and b["state"]["restore_check"]["results"]["status"] == "ok" and "prev" not in b["state"]["result_refs"]
        assert a["revision"] == 2 and a["state"]["restore_check"]["results"]["status"] == "ok" and set(a["state"]["result_refs"]) == {"current", "prev"}
        assert a["state"]["saved_result"]["payload"] != b["state"]["saved_result"]["payload"] and a["state"]["saved_result"]["prev"]["run_id"] == r_prev["run_id"]
        assert r["state"]["restore_check"]["results"]["status"] == "ok_compare_missing"                          # 이전 결과가 없으면 알리고 현재 결과만 보여 준다
        assert "prev" not in r["state"]["saved_result"] and any("비교용 결과(prev)" in x and "없습니다" in x for x in r["state"]["restore_check"]["results"]["messages"])
        assert r["state"]["saved_result"]["run_id"] == r8000["run_id"]                                           # 현재 결과는 그대로
        for n, (_, u) in procs.items():                                                                         # 복원 뒤에도 계산 0건
            assert _get(u + "/api/info")["compute_runs"] == 0
    finally:
        for p, _ in procs.values():
            p.kill()
            p.wait(timeout=15)
    assert set(REQUESTS) <= {"GET api/session", "GET api/info", "GET api/compute_log"}                           # 이 시험이 복원 서버에 보낸 요청은 조회뿐(계산·저장 요청 없음)

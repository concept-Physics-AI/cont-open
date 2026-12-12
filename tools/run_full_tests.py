"""전체 시험을 실행하면서 결과를 항상 파일로 보존한다(실패한 시험을 나중에 식별할 수 있게).

    PYTHONPATH=src python tools/run_full_tests.py --out <폴더> [-- <pytest 추가 인자>]

남기는 것: junit.xml(시험별 결과), pytest_stdout.txt, pytest_stderr.txt, summary.json(명령·종료 코드·시작/끝 시각·실패 시험 목록·파일 sha256).
실패해도 파일은 남고 종료 코드는 pytest의 것을 그대로 돌려준다. 실패 시험은 summary.json의 failed 목록에 이름으로 기록된다.
재실행에 성공했다고 앞선 실패의 원인이 해결된 것으로 쓰지 않는다(기록이 없는 실패는 '식별 불가'로 남긴다).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("pytest_args", nargs="*")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "pytest", "-q", "-rfEs", f"--junitxml={out / 'junit.xml'}", *a.pytest_args]
    t0 = time.time()
    with open(out / "pytest_stdout.txt", "wb") as so, open(out / "pytest_stderr.txt", "wb") as se:
        rc = subprocess.run(cmd, stdout=so, stderr=se).returncode
    failed, skipped, total = [], [], 0
    try:
        for tc in ET.parse(out / "junit.xml").getroot().iter("testcase"):
            total += 1
            name = f"{tc.get('classname')}::{tc.get('name')}"
            if tc.find("failure") is not None or tc.find("error") is not None:
                failed.append(name)
            elif tc.find("skipped") is not None:
                skipped.append(name)
    except (ET.ParseError, FileNotFoundError):
        failed.append("(junit.xml을 읽지 못함 — pytest가 비정상 종료했을 수 있음)")
    files = {n: hashlib.sha256((out / n).read_bytes()).hexdigest() for n in ("junit.xml", "pytest_stdout.txt", "pytest_stderr.txt") if (out / n).exists()}
    summary = {"command": " ".join(cmd), "exit_code": rc, "seconds": round(time.time() - t0, 1), "tests": total, "failed": failed, "skipped": skipped, "files_sha256": files}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("exit_code", "tests", "failed", "seconds")}, ensure_ascii=False))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())

"""CAD 작업 프로세스(같은 PC의 별도 프로세스). Gmsh의 프로세스 전역 상태를 웹 요청과 분리하고, 취소·시간 초과 때 프로세스를 끝낼 수 있게 한다.

표준 입력으로 spec(JSON)을 받아 표준 출력에 한 줄씩 JSON을 쓴다: {"progress":[단계,비율]} … 마지막에 {"result":…} 또는 {"error":…}.
엔진 라이브러리가 파일 기술자 1번에 쓰는 글은 표준 오류로 돌려 프로토콜을 해치지 않게 한다. 네트워크를 열지 않는다.
"""
from __future__ import annotations

import json
import os
import sys


def main() -> int:
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    def emit(o: dict) -> None:
        out.write(json.dumps(o, ensure_ascii=False) + "\n")
        out.flush()
    emit({"hello": {"pid": os.getpid()}})
    try:
        spec = json.loads(sys.stdin.read())
        if os.environ.get("CONT_PHYS3D_TEST_HOOKS") == "1" and spec.get("_test_sleep_s"):      # 멈춘 작업을 흉내 내는 시험용 지연(설정된 때만)
            import time
            time.sleep(float(spec["_test_sleep_s"]))
        from cont.view.phys3d import cad, cadjob
        try:
            res = cadjob.run_spec(spec, lambda s, f: emit({"progress": [s, f]}))
        except cad.CadError as e:
            emit({"error": str(e), "kind": "cad"})
            return 0
        emit({"result": res})
        return 0
    except Exception as e:                      # 예기치 못한 오류도 이유와 함께 알린다
        emit({"error": f"{type(e).__name__}: {e}", "kind": "crash"})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

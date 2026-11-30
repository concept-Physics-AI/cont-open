"""세션 보존 목록(매니페스트) 만들기. 세션 파일과 그 세션이 참조하는 결과·격자·프레임·비교 대상 산출물의 상대 경로와 해시를 적는다.
읽기 전용이다(파일을 옮기거나 지우지 않는다). 보존(복사)과 독립 복원은 별도 보존 스크립트가 이 목록을 입력으로 쓴다.
사용: python tools/preserve_manifest.py --data <CONT_PHYS3D_DATA 폴더> --session <id> [--out manifest.json]
매니페스트는 원래 작업 경로를 적지 않는다(상대 경로만): 별도 복원 위치에서 같은 구조로 열 수 있어야 하기 때문이다."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build(data: Path, sid: str) -> dict:
    os.environ["CONT_PHYS3D_DATA"] = str(data)
    from cont.view.phys3d import fem_store, session
    sp = session._path(sid)
    if not sp.exists():
        raise SystemExit(f"세션 파일이 없습니다: {sid}")
    doc = json.loads(sp.read_text(encoding="utf-8"))
    st = doc.get("state", doc)
    files, missing = [], []

    def add(kind: str, p: Path, ref: str = "") -> None:
        rel = p.relative_to(data).as_posix() if p.is_relative_to(data) else p.name
        if p.exists():
            files.append({"kind": kind, "path": rel, "sha256": _sha(p), "bytes": p.stat().st_size, "ref": ref})
        else:
            missing.append({"kind": kind, "path": rel, "ref": ref})

    add("session", sp, sid)
    for ptr in (st.get("fem") or {}).get("results", []) or []:
        rid = str(ptr.get("run_id", ""))
        if rid:
            add("fem_result", fem_store._artifact_path(rid), rid)          # 결과 필드·격자·조건·계산기 정보가 든 산출물 한 개
    sr = st.get("saved_result") or {}
    inline = {"beam_result": bool(sr.get("payload")), "beam_compare_target": bool(sr.get("prev")), "view_scale": bool((st.get("view") or {}).get("scale")),
              "heat_analytic": bool(st.get("analytic"))}
    return {"session_id": sid, "session_revision": doc.get("revision"), "files": files, "missing": missing, "inline_in_session": inline,
            "result_pointers": [{"run_id": p.get("run_id"), "cad_version": p.get("cad_version"), "calc_mode": p.get("calc_mode"), "artifact_sha256": p.get("artifact_sha256") or p.get("sha256")}
                                for p in (st.get("fem") or {}).get("results", []) or []],
            "expected_list_sha256": hashlib.sha256(json.dumps(sorted((f["path"], f["sha256"]) for f in files)).encode()).hexdigest()}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--session", required=True)
    ap.add_argument("--out")
    a = ap.parse_args()
    m = build(Path(a.data), a.session)
    txt = json.dumps(m, ensure_ascii=False, indent=1)
    if a.out:
        Path(a.out).write_text(txt, encoding="utf-8")
    print(txt)
    return 0 if not m["missing"] else 2


if __name__ == "__main__":
    sys.exit(main())

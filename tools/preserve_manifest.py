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
    refs = st.get("result_refs") or {}
    for role, ptr in refs.items():                                              # 보·열 결과(현재·이전·비교 B)도 FEM과 같은 산출물 계약
        rid = str(ptr.get("run_id", ""))
        if rid:
            add("result", fem_store._artifact_path(rid), f"{role}:{rid}")
    sr = st.get("saved_result") or {}               # 옛 형식(결과를 세션에 직접 담음)만 남아 있을 때의 표시
    inline = {"beam_result": bool(sr.get("payload")), "beam_compare_target": bool(sr.get("prev")) or "prev" in refs, "view_scale": bool((st.get("view") or {}).get("scale")),
              "heat_analytic": bool(st.get("analytic")), "legacy_inline_result": bool(sr.get("payload")) and not refs}
    out = {"session_id": sid, "session_revision": doc.get("revision"), "files": files, "missing": missing, "inline_in_session": inline,
            "result_pointers": [{"run_id": p.get("run_id"), "cad_version": p.get("cad_version"), "calc_mode": p.get("calc_mode"), "artifact_sha256": p.get("artifact_sha256") or p.get("sha256")}
                                for p in (st.get("fem") or {}).get("results", []) or []],
            "result_refs": {r: {k: q.get(k) for k in ("run_id", "result_id", "sha256", "calculated_at", "kind")} for r, q in refs.items()},
            "session_file_sha256": _sha(sp),
            "expected_list_sha256": hashlib.sha256(json.dumps(sorted((f["path"], f["sha256"]) for f in files)).encode()).hexdigest()}
    out["manifest_sha256"] = hashlib.sha256(json.dumps(out, sort_keys=True, ensure_ascii=False).encode()).hexdigest()   # 세션 파일·결과 본문·산출물 파일 해시와 따로 둔 목록 자체의 해시
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--session", required=True)
    ap.add_argument("--out")
    ap.add_argument("--expect-revision", type=int, help="보존하려는 화면 상태의 세션 리비전. 다르면 목록을 쓰지 않고 3으로 끝낸다(다른 시점의 상태를 보존하는 실수 방지)")
    a = ap.parse_args()
    m = build(Path(a.data), a.session)
    if a.expect_revision is not None and m.get("session_revision") != a.expect_revision:
        print(f"세션 리비전이 다릅니다: 기대 {a.expect_revision}, 실제 {m.get('session_revision')}. 비교·보존 대상 시점을 확인하세요.", file=sys.stderr)
        return 3
    txt = json.dumps(m, ensure_ascii=False, indent=1)
    if a.out:
        Path(a.out).write_text(txt, encoding="utf-8")
    print(txt)
    return 0 if not m["missing"] else 2


if __name__ == "__main__":
    sys.exit(main())

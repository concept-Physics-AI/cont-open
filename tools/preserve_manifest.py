"""세션 보존 목록(매니페스트) 만들기. 세션 파일과 그 세션이 참조하는 결과·격자·프레임·비교 대상 산출물의 상대 경로와 해시를 적는다.
읽기 전용이다(파일을 옮기거나 지우지 않는다). 보존(복사)과 독립 복원은 별도 보존 스크립트가 이 목록을 입력으로 쓴다.
사용: python tools/preserve_manifest.py --data <CONT_PHYS3D_DATA 폴더> --session <id> [--out manifest.json]
종료 코드: 0 성공 / 2 참조 산출물(STEP 포함) 누락 / 3 리비전 불일치 / 4 보존 도중 변경 감지(성공으로 쓰지 않음) / 5 STEP 참조 해시·ID 불일치.
매니페스트는 원래 작업 경로를 적지 않는다(상대 경로만): 별도 복원 위치에서 같은 구조로 열 수 있어야 하기 때문이다."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path


class SnapshotChanged(RuntimeError):
    """보존하는 도중 세션 파일이나 참조 산출물이 바뀌었다(자동 저장 등). 섞인 상태를 성공으로 보고하지 않기 위해 중단한다."""


def _sha_b(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def snapshot(data: Path, sid: str) -> tuple[dict, dict[str, bytes]]:
    """하나의 고정 스냅샷에서 목록을 만든다. 세션 파일과 각 산출물은 한 번만 읽고, 리비전·참조 목록·해시·크기·(복사용) 바이트가 모두 그 바이트에서 나온다.
    다 만든 뒤 같은 파일을 다시 읽어 바이트가 같은지 확인하고, 다르면 SnapshotChanged로 중단한다. 반환: (목록, {상대경로: 바이트})."""
    os.environ["CONT_PHYS3D_DATA"] = str(data)
    from cont.view.phys3d import fem_store, session
    sp = session._path(sid)
    if not sp.exists():
        raise SystemExit(f"세션 파일이 없습니다: {sid}")
    sess_bytes = sp.read_bytes()                                   # 세션 파일은 여기서 단 한 번 읽는다
    doc = json.loads(sess_bytes.decode("utf-8"))
    st = doc.get("state", doc)
    files, missing, blobs, paths, miss_paths = [], [], {}, {}, []

    def add(kind: str, p: Path, ref: str = "", raw: bytes | None = None) -> None:
        rel = p.relative_to(data).as_posix() if p.is_relative_to(data) else p.name
        if raw is None and p.exists():
            raw = p.read_bytes()
        if raw is not None:
            files.append({"kind": kind, "path": rel, "sha256": _sha_b(raw), "bytes": len(raw), "ref": ref})
            blobs[rel] = raw
            paths[rel] = p
        else:
            missing.append({"kind": kind, "path": rel, "ref": ref})
            miss_paths.append(p)

    add("session", sp, sid, raw=sess_bytes)
    for ptr in (st.get("fem") or {}).get("results", []) or []:
        rid = str(ptr.get("run_id", ""))
        if rid:
            add("fem_result", fem_store._artifact_path(rid), rid)          # 결과 필드·격자·조건·계산기 정보가 든 산출물 한 개
    refs = st.get("result_refs") or {}
    for role, ptr in refs.items():                                              # 보·열 결과(현재·이전·비교 B)도 FEM과 같은 산출물 계약
        rid = str(ptr.get("run_id", ""))
        if rid:
            add("result", fem_store._artifact_path(rid), f"{role}:{rid}")
    from cont.view.phys3d import step_store
    step_refs = []
    for sref in st.get("step_refs") or []:                                      # 세션이 참조하는 STEP 산출물(artifacts/step): 파일과 보관 기록을 같은 방식으로 한 번 읽는다
        aid = str(sref.get("artifact_id", "")) if isinstance(sref, dict) else ""
        if not aid:
            continue
        add("step", step_store.store_dir() / f"{aid}.step", aid)
        mp = step_store.store_dir() / f"{aid}.json"
        if mp.exists():
            add("step_meta", mp, aid)
        step_refs.append({"artifact_id": aid, "sha256": sref.get("sha256"), "bytes": sref.get("bytes"), "cad_version": sref.get("cad_version")})
    sr = st.get("saved_result") or {}               # 옛 형식(결과를 세션에 직접 담음)만 남아 있을 때의 표시
    inline = {"beam_result": bool(sr.get("payload")), "beam_compare_target": bool(sr.get("prev")) or "prev" in refs, "view_scale": bool((st.get("view") or {}).get("scale")),
              "heat_analytic": bool(st.get("analytic")), "legacy_inline_result": bool(sr.get("payload")) and not refs}
    for rel, raw in blobs.items():                                 # 끝 확인: 같은 파일을 다시 읽어 시작 때의 바이트와 같은지 본다
        now = paths[rel].read_bytes() if paths[rel].exists() else None
        if now != raw:
            raise SnapshotChanged(f"보존 도중 {rel} 가 바뀌었습니다(시작 해시 {_sha_b(raw)[:12]}, 끝 {(_sha_b(now)[:12] if now is not None else '없음')}). 성공으로 처리하지 않았습니다. 저장이 멈춘 뒤 다시 실행하세요.")
    for m, mp in zip(missing, miss_paths):                         # 시작 때 없던 산출물이 끝에 생겼다면 그것도 변경이다
        if mp.exists():
            raise SnapshotChanged(f"보존 도중 {m['path']} 가 새로 생겼습니다. 성공으로 처리하지 않았습니다.")
    for r in step_refs:                                                          # 참조의 해시·ID가 실제 파일 바이트와 맞는지(이 스냅샷의 바이트로) 대조
        raw = blobs.get(f"artifacts/step/{r['artifact_id']}.step")
        r["file_sha256"] = _sha_b(raw) if raw is not None else None
        r["ok"] = raw is not None and r["file_sha256"] == r["sha256"] and r["artifact_id"] == "step-" + r["file_sha256"][:20]
    out = {"session_id": sid, "session_revision": doc.get("revision"), "files": files, "missing": missing, "inline_in_session": inline,
            "result_pointers": [{"run_id": p.get("run_id"), "cad_version": p.get("cad_version"), "calc_mode": p.get("calc_mode"), "artifact_sha256": p.get("artifact_sha256") or p.get("sha256")}
                                for p in (st.get("fem") or {}).get("results", []) or []],
            "result_refs": {r: {k: q.get(k) for k in ("run_id", "result_id", "sha256", "calculated_at", "kind")} for r, q in refs.items()},
            "step_refs": step_refs,
            "session_file_sha256": _sha_b(sess_bytes),
            "snapshot": {"session_revision": doc.get("revision"), "session_sha256": _sha_b(sess_bytes), "verified_unchanged_at_end": True},
            "expected_list_sha256": hashlib.sha256(json.dumps(sorted((f["path"], f["sha256"]) for f in files)).encode()).hexdigest()}
    out["manifest_sha256"] = hashlib.sha256(json.dumps(out, sort_keys=True, ensure_ascii=False).encode()).hexdigest()   # 세션 파일·결과 본문·산출물 파일 해시와 따로 둔 목록 자체의 해시
    return out, blobs


def build(data: Path, sid: str) -> dict:
    return snapshot(data, sid)[0]


def write_bundle(out_dir: Path, manifest: dict, blobs: dict[str, bytes]) -> None:
    """스냅샷에서 읽어 둔 바이트를 그대로 쓴다(원본을 다시 읽지 않는다). 목록 파일은 자기 자신을 목록에 넣지 않는다."""
    out_dir.mkdir(parents=True, exist_ok=False)
    for rel, raw in blobs.items():
        dst = out_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(raw)
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--session", required=True)
    ap.add_argument("--out")
    ap.add_argument("--bundle-out", help="스냅샷 바이트를 이 새 폴더에 복사한다(이미 있으면 실패). 목록과 같은 스냅샷에서만 만든다")
    ap.add_argument("--expect-revision", type=int, help="보존하려는 화면 상태의 세션 리비전. 다르면 목록을 쓰지 않고 3으로 끝낸다(다른 시점의 상태를 보존하는 실수 방지)")
    a = ap.parse_args()
    try:
        m, blobs = snapshot(Path(a.data), a.session)
    except SnapshotChanged as e:
        print(f"보존 실패: {e}", file=sys.stderr)
        return 4
    if a.expect_revision is not None and m.get("session_revision") != a.expect_revision:
        print(f"세션 리비전이 다릅니다: 기대 {a.expect_revision}, 실제 {m.get('session_revision')}. 비교·보존 대상 시점을 확인하세요.", file=sys.stderr)
        return 3
    if a.bundle_out:
        write_bundle(Path(a.bundle_out), m, blobs)
    txt = json.dumps(m, ensure_ascii=False, indent=1)
    if a.out:
        Path(a.out).write_text(txt, encoding="utf-8")
    print(txt)
    if any(not r["ok"] for r in m["step_refs"] if r["artifact_id"] not in {x["ref"] for x in m["missing"]}):
        print("STEP 참조의 해시·ID가 파일과 맞지 않습니다.", file=sys.stderr)
        return 5
    return 0 if not m["missing"] else 2


if __name__ == "__main__":
    sys.exit(main())

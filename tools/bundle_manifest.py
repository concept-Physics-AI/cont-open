"""배포 후보 묶음(디렉터리)의 파일 목록·바이트·sha256 기록을 만들고 대조한다.

    python tools/bundle_manifest.py make   <묶음 디렉터리> --out <manifest.json> --source-kind <종류> [--source-sha ..] [--run-id ..] [--artifact-name ..] [--note ..]
    python tools/bundle_manifest.py verify <묶음 디렉터리> <manifest.json>
    python tools/bundle_manifest.py link   <manifest.json> <확인 기록.yaml>

- 묶음 해시(bundle_sha256) = 파일을 경로순으로 "sha256␣␣경로\\n"로 이은 문자열의 sha256. 파일 하나라도 바이트가 다르면 달라진다.
- 같은 소스 SHA의 재빌드는 묶음 해시가 다를 수 있다. 그래서 화면 확인 기록은 소스 SHA가 아니라 묶음 해시에 건다(docs/review_artifact_record.md).
- 읽기만 한다(묶음을 고치지 않는다). 심볼릭 링크와 경로 탈출은 거절한다. 네트워크·비밀값을 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

SCHEMA = "cont.review.bundle/0.1"
SOURCE_KINDS = ("github_artifact", "pages_artifact", "local_rebuild", "public_site_copy")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def scan(root: str | Path) -> list[dict]:
    """묶음 안의 일반 파일을 경로순으로 나열한다. 링크는 거절."""
    base = Path(root)
    if not base.is_dir() or base.is_symlink():
        raise ValueError(f"묶음 디렉터리가 아닙니다: {root}")
    rows = []
    for p in sorted(base.rglob("*")):
        if p.is_symlink():
            raise ValueError(f"심볼릭 링크는 묶음에 둘 수 없습니다: {p.relative_to(base).as_posix()}")
        if p.is_file():
            rel = p.relative_to(base).as_posix()
            rows.append({"path": rel, "bytes": p.stat().st_size, "sha256": _sha256_file(p)})
    rows.sort(key=lambda r: r["path"])
    return rows


def bundle_hash(files: list[dict]) -> str:
    text = "".join(f"{r['sha256']}  {r['path']}\n" for r in sorted(files, key=lambda r: r["path"]))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def make_manifest(root, source_kind: str, source_sha: str = "", run_id: str = "", artifact_name: str = "", note: str = "") -> dict:
    if source_kind not in SOURCE_KINDS:
        raise ValueError(f"source_kind는 {SOURCE_KINDS} 중 하나여야 합니다: {source_kind!r}")
    files = scan(root)
    if not files:
        raise ValueError("빈 묶음입니다")
    return {
        "schema": SCHEMA,
        "source_kind": source_kind,
        "source_sha": source_sha,
        "run_id": run_id,
        "artifact_name": artifact_name,
        "note": note,
        "file_count": len(files),
        "total_bytes": sum(r["bytes"] for r in files),
        "bundle_sha256": bundle_hash(files),
        "files": files,
    }


def validate_manifest(m: dict) -> list[str]:
    errs = []
    if m.get("schema") != SCHEMA:
        errs.append("schema 불일치")
    files = m.get("files")
    if not isinstance(files, list) or not files:
        return errs + ["files 없음"]
    for r in files:
        p = str(r.get("path", ""))
        if not p or p.startswith("/") or ".." in p.split("/") or "\\" in p:
            errs.append(f"경로 형식 오류: {p!r}")
        if not _HEX64.match(str(r.get("sha256", ""))):
            errs.append(f"sha256 형식 오류: {p}")
        if not isinstance(r.get("bytes"), int):
            errs.append(f"bytes 형식 오류: {p}")
    if not errs and bundle_hash(files) != m.get("bundle_sha256"):
        errs.append("bundle_sha256이 files 목록과 맞지 않음")
    return errs


def verify(root, manifest: dict) -> dict:
    """묶음 디렉터리와 manifest를 대조한다. ok이려면 파일 집합·바이트·해시가 모두 같아야 한다."""
    errs = validate_manifest(manifest)
    want = {r["path"]: r for r in manifest.get("files", [])} if not errs else {}
    have = {r["path"]: r for r in scan(root)}
    missing = sorted(set(want) - set(have))
    extra = sorted(set(have) - set(want))
    changed = sorted(p for p in set(want) & set(have) if want[p]["sha256"] != have[p]["sha256"] or want[p]["bytes"] != have[p]["bytes"])
    return {"ok": not (errs or missing or extra or changed), "manifest_errors": errs, "missing": missing, "extra": extra, "changed": changed,
            "bundle_sha256_have": bundle_hash(list(have.values()))}


def check_record(manifest: dict, record: dict) -> list[str]:
    """화면 확인 기록이 이 묶음 해시에 걸려 있는지, 재빌드 증거를 섞지 않았는지 본다."""
    errs = []
    if record.get("bundle_sha256") != manifest.get("bundle_sha256"):
        errs.append("기록의 bundle_sha256이 manifest와 다름: 이 묶음의 확인 기록이 아님")
    for c in record.get("checks", []) or []:
        ev = c.get("evidence_bundle_sha256")
        if ev and ev != manifest.get("bundle_sha256"):
            errs.append(f"확인 항목 {c.get('id')!r}의 증거 묶음이 다름(같은 소스 SHA의 재빌드는 이 묶음의 증거가 아님)")
        if not ev and c.get("result") == "pass":
            errs.append(f"확인 항목 {c.get('id')!r}: 통과인데 증거 묶음 해시가 없음")
    return errs


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("dir"); m.add_argument("--out", required=True)
    m.add_argument("--source-kind", required=True, choices=SOURCE_KINDS)
    m.add_argument("--source-sha", default=""); m.add_argument("--run-id", default="")
    m.add_argument("--artifact-name", default=""); m.add_argument("--note", default="")
    v = sub.add_parser("verify"); v.add_argument("dir"); v.add_argument("manifest")
    k = sub.add_parser("link"); k.add_argument("manifest"); k.add_argument("record")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "make":
            man = make_manifest(a.dir, a.source_kind, a.source_sha, a.run_id, a.artifact_name, a.note)
            Path(a.out).write_text(json.dumps(man, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"{man['file_count']}개 · {man['total_bytes']}바이트 · bundle_sha256={man['bundle_sha256']}")
            return 0
        if a.cmd == "verify":
            r = verify(a.dir, json.loads(Path(a.manifest).read_text(encoding="utf-8")))
            print(json.dumps(r, ensure_ascii=False, indent=2))
            return 0 if r["ok"] else 1
        import yaml
        errs = check_record(json.loads(Path(a.manifest).read_text(encoding="utf-8")), yaml.safe_load(Path(a.record).read_text(encoding="utf-8")))
        for e in errs:
            print("오류:", e)
        print("연결 확인" if not errs else "연결 불일치")
        return 0 if not errs else 1
    except (ValueError, OSError) as e:
        print("오류:", e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(_main())

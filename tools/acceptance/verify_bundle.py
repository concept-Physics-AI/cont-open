"""보존 번들 검증기(표준 라이브러리만 사용).

규칙
- SHA256SUMS.txt는 자기 자신을 제외한 산출물의 `해시  상대경로` 목록이다. 목록 파일 자체의 해시는 별도 상위 기록(--record)에 보관한다.
- 파일을 세 가지로 구분한다: 누락(목록에 있으나 없음) / 변조(해시 불일치) / 예상 밖(목록에 없음).
  목록 뒤에 붙는 기록 파일(bundle_result*.json, reverify_*.json)과 목록 파일 자신은 '허용된 사후 기록'으로 따로 센다. 그 밖의 파일은 예상 밖이다.
- 결과는 새 JSON 파일로 쓴다(기존 기록을 고치지 않는다). 종료 코드 0=모두 일치, 1=문제 있음.
사용: python verify_bundle.py DIR [DIR...] --out RESULT.json [--sha 코드SHA] [--sums-hash 기대값] [--record 상위기록.json]
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

SUMS = "SHA256SUMS.txt"
POST_RECORDS = ("bundle_result*.json", "reverify_*.json")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_sums(path: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for ln in open(path, encoding="utf-8").read().splitlines():
        if ln.strip():
            digest, rel = ln.split("  ", 1)
            out[rel] = digest
    return out


def verify_steps(root: str) -> dict:
    """보존 목록(manifest.json)의 STEP 항목 검증: 참조한 STEP 파일이 있고, 바이트의 sha256이 기록과 같으며, 산출물 ID가 그 해시(step-<앞 20자>)와 맞는지 확인한다.
    manifest.json이 없거나 STEP 참조가 없으면 검사할 항목이 없다(checked=0)."""
    mp = os.path.join(root, "manifest.json")
    if not os.path.exists(mp):
        return {"checked": 0, "bad": []}
    try:
        refs = json.load(open(mp, encoding="utf-8")).get("step_refs") or []
    except (OSError, ValueError):
        return {"checked": 0, "bad": [{"artifact_id": None, "problem": "manifest.json을 읽지 못함"}]}
    bad = []
    for r in refs:
        aid = r.get("artifact_id")
        f = os.path.join(root, "artifacts", "step", f"{aid}.step")
        if not os.path.exists(f):
            bad.append({"artifact_id": aid, "problem": "STEP 파일 누락"})
            continue
        h = sha256_file(f)
        if h != r.get("sha256"):
            bad.append({"artifact_id": aid, "problem": "해시 불일치(참조 해시와 파일이 다름)"})
        elif aid != "step-" + h[:20]:
            bad.append({"artifact_id": aid, "problem": "산출물 ID가 파일 해시와 맞지 않음"})
    return {"checked": len(refs), "bad": bad}


def verify_dir(root: str, sums_hash: str | None = None) -> dict:
    sums_path = os.path.join(root, SUMS)
    if not os.path.exists(sums_path):
        return {"root": root, "ok": False, "error": f"{SUMS} 없음"}
    listed = parse_sums(sums_path)
    own_hash = sha256_file(sums_path)
    missing, tampered = [], []
    for rel, digest in listed.items():
        f = os.path.join(root, rel.replace("/", os.sep))
        if not os.path.exists(f):
            missing.append(rel)
        elif sha256_file(f) != digest:
            tampered.append(rel)
    present = {os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/") for d, _, fs in os.walk(root) for n in fs}
    others = sorted(present - set(listed) - {SUMS})
    allowed = [p for p in others if any(fnmatch.fnmatch(os.path.basename(p), pat) for pat in POST_RECORDS)]
    unexpected = [p for p in others if p not in allowed]
    sums_ok = sums_hash is None or sums_hash == own_hash
    step = verify_steps(root)
    return {"root": root, "listed": len(listed), "sums_file_sha256": own_hash, "sums_file_matches_record": sums_ok if sums_hash else None,
            "missing": missing, "tampered": tampered, "unexpected": unexpected, "post_records_allowed": allowed, "step": step,
            "ok": not missing and not tampered and not unexpected and sums_ok and not step["bad"]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--sha", default="")
    ap.add_argument("--sums-hash", default="", help="상위 기록에 보관된 SHA256SUMS.txt의 기대 해시")
    ap.add_argument("--record", default="", help="목록 파일 해시를 쓸 상위 기록 JSON(없으면 만들기만 하고 덮어쓰지 않음)")
    a = ap.parse_args(argv)
    results = [verify_dir(d, a.sums_hash or None) for d in a.dirs]
    doc = {"verified_utc": datetime.now(timezone.utc).isoformat(), "verifier_sha256": sha256_file(os.path.abspath(__file__)), "code_sha": a.sha,
           "rule": "SHA256SUMS.txt는 자기 자신을 제외, 목록 파일 해시는 상위 기록에 별도 보관", "results": results, "all_ok": all(r["ok"] for r in results)}
    if os.path.exists(a.out):
        print("결과 파일이 이미 있어 덮어쓰지 않습니다:", a.out, file=sys.stderr)
        return 2
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    if a.record and not os.path.exists(a.record):
        with open(a.record, "w", encoding="utf-8") as f:
            json.dump({"sums_file_sha256": {r["root"]: r.get("sums_file_sha256") for r in results}, "code_sha": a.sha, "verified_utc": doc["verified_utc"]}, f, ensure_ascii=False, indent=1)
    print("ALL_OK", doc["all_ok"])
    return 0 if doc["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

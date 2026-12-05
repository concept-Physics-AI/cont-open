"""문서 정합·변경 동반 검사. 서버 접속, 모델/계산 호출, 프로젝트 쓰기를 하지 않는다."""
from __future__ import annotations
import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path
import yaml

class UniqueLoader(yaml.SafeLoader):
    pass

def unique_mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in result:
            raise ValueError(f"중복 YAML 키: {key}")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result

UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping)

def load(root, path):
    return yaml.load((root / path).read_text(encoding="utf-8"), Loader=UniqueLoader)

def required_records(changed):
    product = [p for p in changed if p.startswith(("src/", "config/")) and p != "config/status.yaml"]
    if not product:
        return set()
    required = {"docs/execution_ledger.yaml", "config/status.yaml"}
    if any(p.startswith(("src/cont_models/", "src/cont/generation/", "config/models/")) for p in product):
        required.add("docs/model_readiness.yaml")
    if any(p.startswith(("src/cont/view/", "src/cont/fab/")) or "serve_studio" in p for p in product):
        required.add("docs/ui_overhaul_20261204.md")
    if any(p.startswith("config/") or any(x in p for x in ("runtime", "public_front", "generation", "cont_models")) for p in product):
        required.add("docs/release_record.yaml")
    return required

def validate(root: Path, changed=(), base_sha=None):
    errors = []
    release = load(root, "docs/release_record.yaml")
    ledger = load(root, "docs/execution_ledger.yaml")
    status = load(root, "config/status.yaml")
    readiness = load(root, "docs/model_readiness.yaml")
    plan = load(root, "docs/integration_jobs.yaml")
    current = release["current"]
    records = release["releases"]
    selected = [r for r in records if r["release_id"] == current]
    if len(selected) != 1 or len({r["release_id"] for r in records}) != len(records):
        return ["릴리스 ID 중복 또는 current 누락"]
    r = selected[0]
    for label, pointer in [("원장", ledger["runtime_release"]["current"]),
                           ("현황", status["evidence_context"]["release_id"]),
                           ("모형", readiness["documentation_review"]["release_id"])]:
        if pointer != current:
            errors.append(f"{label} 릴리스 포인터 불일치")
    for label, sha, length in [("코드", r["code"]["sha"], 40),
                               ("산출물", r["code"]["build_artifact"]["sha256"], 64)]:
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{" + str(length) + "}", sha):
            errors.append(f"{label} 전체 해시 필요")
    evidence = r.get("evidence", [])
    evidence_ids = [e.get("id") for e in evidence]
    if any(not x for x in evidence_ids) or len(set(evidence_ids)) != len(evidence_ids):
        errors.append("현재 릴리스 증거 ID 누락/중복")
    for e in evidence:
        if not e.get("sha"):
            errors.append("증거 SHA 귀속 누락")
    capabilities = r.get("capability_records", [])
    cap_ids = [c["id"] for c in capabilities]
    if len(cap_ids) != len(set(cap_ids)):
        errors.append("기능 ID 중복")
    jobs = {j["id"] for j in plan["jobs"]}
    for c in capabilities:
        if not set(c["jobs"]) <= jobs or not set(c["evidence_ids"]) <= set(evidence_ids):
            errors.append(f"기능 {c['id']}: 없는 작업/증거 참조")
        if c["state"] == "public_verified_reported" and not c["evidence_ids"]:
            errors.append(f"기능 {c['id']}: 공개 실행 근거 없음")
    for row in ledger["entries"]:
        review = row.get("evidence_review", {})
        if review.get("release_id") and review["release_id"] != current:
            errors.append(f"작업 {row['job_id']}: 현재 검토 포인터 불일치")
    index = (root / "docs/INDEX.md").read_text(encoding="utf-8")
    for path in root.rglob("*.md"):
        relative = path.relative_to(root)
        if any(part.startswith(".") for part in relative.parts) and relative.parts[0] != ".github":
            continue
        if any(part in ("node_modules", "venv", "__pycache__") for part in relative.parts):
            continue
        if relative.as_posix() not in index:
            errors.append(f"문서 색인 누락: {relative}")
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp)
        (target / "docs").mkdir()
        (target / "docs/model_readiness.yaml").write_text(
            (root / "docs/model_readiness.yaml").read_text(encoding="utf-8"), encoding="utf-8")
        subprocess.run([sys.executable, str((root / "tools/gen_model_map.py").resolve())], cwd=target, check=True)
        if (target / "docs/model_function_map.md").read_bytes() != (root / "docs/model_function_map.md").read_bytes():
            errors.append("모형 생성표가 YAML과 다름: python tools/gen_model_map.py 필요")
    required = required_records(changed)
    change_review = ledger.get("documentation_change_review", {})
    exemptions = change_review.get("unchanged", {}) if base_sha and change_review.get("base_sha") == base_sha else {}
    for path in sorted(required - set(changed)):
        reason = exemptions.get(path)
        if not isinstance(reason, str) or len(reason.strip()) < 20:
            errors.append(f"변경 영향 기록 누락: {path} (수정 또는 기준 SHA에 귀속된 변경 불필요 사유 필요)")
    return errors

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--base", help="PR 기준 SHA. 생략하면 현재 문서 간 정합만 검사")
    args = parser.parse_args()
    root = args.root.resolve()
    changed = []
    if args.base:
        if not re.fullmatch(r"[0-9a-f]{40}", args.base):
            parser.error("--base에는 전체 SHA가 필요합니다")
        changed = subprocess.check_output(["git", "diff", "--name-only", args.base, "HEAD"], cwd=root, text=True).splitlines()
    try:
        errors = validate(root, changed, args.base)
    except (ValueError, KeyError, TypeError, OSError, yaml.YAMLError) as exc:
        errors = [f"문서 읽기/구조 오류: {exc}"]
    for error in errors:
        print(error)
    print(f"문서 정합 오류 {len(errors)}개; 실제 서버·증거 진위·대표 인수는 검사하지 않음")
    return bool(errors)

if __name__ == "__main__":
    raise SystemExit(main())

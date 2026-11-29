"""개발 계획의 정적 정합성 검사. 작업 배정·실행·학습·인수는 하지 않는다."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import yaml


def validate(plan: Any, readiness: Any, root: Path) -> list[str]:
    """계획/모형 명세의 구조·참조·경로를 검사하고 오류 목록을 반환한다."""
    errors: list[str] = []
    root = root.resolve()

    def fail(label: str, reason: str) -> None:
        errors.append(f"{label}: {reason}")

    def strings(value: Any, label: str, *, empty: bool = False) -> list[str]:
        if not isinstance(value, list) or (not empty and not value):
            fail(label, "문자열 목록이 필요합니다")
            return []
        if any(not isinstance(v, str) or not v.strip() for v in value):
            fail(label, "비어 있지 않은 문자열만 허용합니다")
            return []
        if len(value) != len(set(value)):
            fail(label, "중복 항목")
        return value

    def path_check(value: Any, label: str) -> None:
        if not isinstance(value, str) or not value.strip():
            fail(label, "저장소 상대 경로가 필요합니다")
            return
        path = root / value
        if Path(value).is_absolute() or not path.resolve().is_relative_to(root):
            fail(label, "저장소 밖 경로")
        elif not path.exists():
            fail(label, f"경로 없음: {value}")

    def records(doc: Any, field: str, kind: str, version: int) -> dict[str, dict]:
        if not isinstance(doc, dict):
            fail(field, "문서 객체가 필요합니다")
            return {}
        if doc.get("kind") != kind or doc.get("schema_version") != version:
            fail(field, "kind/schema_version 불일치")
        rows = doc.get(field)
        if not isinstance(rows, list) or not rows:
            fail(field, "비어 있지 않은 항목 목록이 필요합니다")
            return {}
        result = {}
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].strip():
                fail(field, "항목에 문자열 id가 필요합니다")
                continue
            rid = row["id"]
            if rid in result:
                fail(rid, "중복 ID")
            result[rid] = row
        return result

    jobs = records(plan, "jobs", "development_plan_not_runtime_state", 2)
    models = records(readiness, "models", "model_readiness_plan_not_runtime_registry", 1)
    if not isinstance(plan, dict) or not isinstance(readiness, dict):
        return errors
    objectives = plan.get("core_objectives")
    if not isinstance(objectives, dict) or set(objectives) != {f"C{i}" for i in range(1, 7)}:
        fail("core_objectives", "C1~C6 정의가 필요합니다")
        objectives = {}
    for doc, fields in ((plan, ("definition_authority", "process_authority", "model_contracts")),
                        (readiness, ("process_authority",))):
        for field in fields:
            path_check(doc.get(field), field)
    edges: dict[str, list[str]] = {}
    job_models: dict[str, list[str]] = {}
    model_jobs: dict[str, list[str]] = {}
    for jid, job in jobs.items():
        for field in ("title", "owner_role", "rollback"):
            if not isinstance(job.get(field), str) or not job[field].strip():
                fail(jid, f"{field} 누락")
        if job.get("track") not in {"control", "generative", "physics", "acceptance"}:
            fail(jid, "잘못된 track")
        state = job.get("planning_state")
        if state not in {"planned", "ready", "in_progress", "implemented", "checked", "accepted", "blocked", "cancelled"}:
            fail(jid, "잘못된 planning_state")
        if state not in {"planned", "blocked", "cancelled"} and not job.get("owner"):
            fail(jid, "진행 상태에는 실제 owner가 필요합니다")
        if job.get("new_training_required") is not False:
            fail(jid, "현재 새 학습 불필요 계약 위반")
        for field in ("deliverables", "acceptance", "negative_tests", "evidence_required", "entry_requirements", "handoff_required"):
            strings(job.get(field), f"{jid}.{field}")
        for path in strings(job.get("reuse_paths"), f"{jid}.reuse_paths"):
            path_check(path, jid)
        goals = strings(job.get("core_objectives"), f"{jid}.core_objectives")
        for goal in goals:
            if goal not in objectives:
                fail(jid, f"없는 핵심 목표: {goal}")
        edges[jid] = strings(job.get("depends_on"), f"{jid}.depends_on", empty=True)
        for dep in edges[jid]:
            if dep not in jobs:
                fail(jid, f"없는 의존 작업: {dep}")
        job_models[jid] = strings(job.get("model_refs"), f"{jid}.model_refs", empty=True)
        for mid in job_models[jid]:
            if mid not in models:
                fail(jid, f"없는 모형 참조: {mid}")
        steps = job.get("implementation_steps")
        if not isinstance(steps, list) or not steps:
            fail(jid, "implementation_steps 누락")
            continue
        for i, step in enumerate(steps, 1):
            if not isinstance(step, dict) or step.get("id") != f"{jid}.{i:02d}":
                fail(jid, "세부 단계 ID/순서 불일치")
                continue
            for field in ("action", "output", "check"):
                if not isinstance(step.get(field), str) or not step[field].strip():
                    fail(step["id"], f"{field} 누락")

    for mid, model in models.items():
        for field in ("area", "kind", "role", "inputs", "outputs", "acceptance", "implementation_note", "failure_policy"):
            if not isinstance(model.get(field), str) or not model[field].strip():
                fail(mid, f"{field} 누락")
        if model.get("new_training_required") is not False:
            fail(mid, "현재 새 학습 불필요 계약 위반")
        if model.get("runtime_acceptance") != "pending":
            fail(mid, "이 준비 명세는 pending만 기록; 실제 인수는 별도 증거 기록")
        strings(model.get("evidence_required"), f"{mid}.evidence_required")
        for path in strings(model.get("reuse_paths"), f"{mid}.reuse_paths"):
            path_check(path, mid)
        if model.get("config_ref") is not None:
            path_check(model["config_ref"], mid)
        model_jobs[mid] = strings(model.get("job_refs"), f"{mid}.job_refs")
        for jid in model_jobs[mid]:
            if jid not in jobs:
                fail(mid, f"없는 작업 참조: {jid}")
            elif mid not in job_models[jid]:
                fail(mid, f"양방향 참조 불일치: {jid}")
    for jid, refs in job_models.items():
        for mid in refs:
            if mid in models and jid not in model_jobs[mid]:
                fail(jid, f"양방향 참조 불일치: {mid}")

    # Kahn's algorithm also rejects self-dependencies, without recursion depth limits.
    remaining = {jid: set(deps) & jobs.keys() for jid, deps in edges.items()}
    while remaining:
        roots = {jid for jid, deps in remaining.items() if not deps}
        if not roots:
            fail("depends_on", "의존 순환: " + ", ".join(sorted(remaining)))
            break
        remaining = {jid: deps - roots for jid, deps in remaining.items() if jid not in roots}
    return errors


LEVELS = ("code", "unit_test", "real_model", "browser", "external_deploy", "user_acceptance")
LEVEL_STATES = ("none", "partial", "done")
_REPO_PREFIXES = ("docs/", "src/", "tests/", "config/", ".github/")


def validate_ledger(ledger: Any, plan: Any, root: Path) -> list[str]:
    """실행 원장의 형식과 규칙을 검사한다. 원장은 작업 정의(integration_jobs.yaml)를 바꾸지 않고 실행·증거 상태만 적는다.

    규칙: 작업 ID는 정의에 있어야 하고 작업마다 한 항목이다. 진행 단계 6개는 none/partial/done이며 none이 아니면 증거가 있어야 한다.
    단계 사이의 순서(구현 없이 시험 없음, 사용자 인수는 앞 단계가 모두 done일 때만)를 지킨다. 저장소 경로 증거는 실제로 있어야 한다.
    """
    errors: list[str] = []
    root = root.resolve()

    def fail(label: str, reason: str) -> None:
        errors.append(f"원장 {label}: {reason}")

    if not isinstance(ledger, dict) or ledger.get("kind") != "execution_ledger" or ledger.get("schema_version") != 1:
        return ["원장: kind(execution_ledger)/schema_version(1) 불일치"]
    job_ids = {j["id"] for j in plan.get("jobs", []) if isinstance(j, dict) and "id" in j} if isinstance(plan, dict) else set()
    as_of = ledger.get("as_of_sha")
    if not isinstance(as_of, str) or not 7 <= len(as_of) <= 40 or any(c not in "0123456789abcdef" for c in as_of):
        fail("as_of_sha", "7~40자리 소문자 16진수 커밋이 필요합니다")
    entries = ledger.get("entries")
    if not isinstance(entries, list) or not entries:
        return errors + ["원장 entries: 비어 있지 않은 목록이 필요합니다"]
    seen: set[str] = set()
    for row in entries:
        jid = row.get("job_id") if isinstance(row, dict) else None
        if not isinstance(jid, str) or jid not in job_ids:
            fail(str(jid), "작업 정의(integration_jobs.yaml)에 없는 작업 ID")
            continue
        if jid in seen:
            fail(jid, "작업 항목 중복")
        seen.add(jid)
        owner = row.get("owner")
        if owner is not None and (not isinstance(owner, str) or not owner.strip()):
            fail(jid, "owner는 문자열 또는 null")
        for field in ("next_action", "blocker"):
            if not isinstance(row.get(field), str):
                fail(jid, f"{field} 문자열이 필요합니다(없으면 빈 문자열)")
        if not (row.get("next_action") or "").strip():
            fail(jid, "next_action이 비어 있습니다")
        for field in ("prs", "changed_paths", "branches"):
            v = row.get(field, [])
            if not isinstance(v, list) or any(not isinstance(x, (str, int)) or isinstance(x, bool) for x in v):
                fail(jid, f"{field}는 목록이어야 합니다")
        for path in row.get("changed_paths", []) if isinstance(row.get("changed_paths"), list) else []:
            if not isinstance(path, str) or Path(path).is_absolute() or not (root / path).resolve().is_relative_to(root) or not (root / path).exists():
                fail(jid, f"changed_paths 경로 없음: {path}")
        levels = row.get("levels")
        if not isinstance(levels, dict) or set(levels) != set(LEVELS):
            fail(jid, "levels에는 " + ", ".join(LEVELS) + " 여섯 개가 모두 필요합니다")
            continue
        state: dict[str, str] = {}
        for name in LEVELS:
            cell = levels[name]
            st = cell.get("state") if isinstance(cell, dict) else None
            ev = cell.get("evidence", []) if isinstance(cell, dict) else None
            if st not in LEVEL_STATES:
                fail(f"{jid}.{name}", "state는 none/partial/done")
                continue
            state[name] = st
            if not isinstance(ev, list) or any(not isinstance(e, str) or not e.strip() for e in ev):
                fail(f"{jid}.{name}", "evidence는 비어 있지 않은 문자열 목록")
                continue
            if st != "none" and not ev:
                fail(f"{jid}.{name}", f"{st}인데 증거가 없습니다")
            if st == "none" and ev:
                fail(f"{jid}.{name}", "none인데 증거가 적혀 있습니다")
            for e in ev:
                ref = e.split("#", 1)[0].strip()
                if ref.startswith(_REPO_PREFIXES) and not (root / ref).exists():
                    fail(f"{jid}.{name}", f"증거 경로 없음: {ref}")
        if len(state) == len(LEVELS):
            if state["code"] == "none":
                for later in LEVELS[1:]:
                    if state[later] != "none":
                        fail(jid, f"code가 none인데 {later}가 {state[later]}입니다")
            if state["user_acceptance"] == "done":
                lacking = [n for n in LEVELS[:4] if state[n] != "done"]
                if lacking:
                    fail(jid, "user_acceptance가 done이려면 앞 단계가 모두 done이어야 합니다: " + ", ".join(lacking))
                if not (isinstance(row.get("accepted_by"), str) and row["accepted_by"].strip() and isinstance(row.get("accepted_on"), str)):
                    fail(jid, "user_acceptance done에는 accepted_by와 accepted_on이 필요합니다")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="저장소 루트")
    args = parser.parse_args(argv)
    try:
        plan = yaml.safe_load((args.root / "docs/integration_jobs.yaml").read_text(encoding="utf-8"))
        readiness = yaml.safe_load((args.root / "docs/model_readiness.yaml").read_text(encoding="utf-8"))
        errors = validate(plan, readiness, args.root)
        ledger_path = args.root / "docs/execution_ledger.yaml"
        ledger = yaml.safe_load(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else None
        if ledger is not None:
            errors += validate_ledger(ledger, plan, args.root)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        print(f"계획 읽기 실패: {exc}")
        return 2
    if errors:
        for error in errors:
            print(f"ERROR {error}")
        return 1
    jobs = plan["jobs"]
    print(f"정적 계획 검사 통과: 작업 {len(jobs)}, 세부 단계 {sum(len(j['implementation_steps']) for j in jobs)}, 모형/연산자 {len(readiness['models'])}")
    print("계획상 시작 후보(배정/실행 지시 아님): " + ", ".join(j["id"] for j in jobs if not j["depends_on"]))
    if ledger is not None:
        print(f"실행 원장 검사 통과: 항목 {len(ledger['entries'])}개 (형식·단계 순서·증거 경로만 검사, 증거 내용의 진위는 검사하지 않음)")
    print("실제 모델·브라우저·물리 정확도·담당 배정·증거 인수는 검사하지 않았습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

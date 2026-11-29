"""정적 계획 검사: 잘못된 의존·참조·학습 요구가 통과하지 않게 한다."""
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from cont.devplan import main, validate

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def docs():
    return (yaml.safe_load((ROOT / "docs/integration_jobs.yaml").read_text(encoding="utf-8")),
            yaml.safe_load((ROOT / "docs/model_readiness.yaml").read_text(encoding="utf-8")))


def test_repository_plan_and_cli(docs, capsys):
    assert validate(*docs, ROOT) == []
    assert main(["--root", str(ROOT)]) == 0
    output = capsys.readouterr().out
    assert "배정/실행 지시 아님" in output
    assert "검사하지 않았습니다" in output


@pytest.mark.parametrize("mutation, message", [
    (lambda p,m: p['jobs'].append(deepcopy(p['jobs'][0])), '중복 ID'),
    (lambda p,m: p['jobs'][0].update(depends_on=['UNKNOWN']), '없는 의존 작업'),
    (lambda p,m: p['jobs'][0].update(depends_on=['CT02']), '의존 순환'),
    (lambda p,m: p['jobs'][0].update(depends_on=['CT01']), '의존 순환'),
    (lambda p,m: p['jobs'][0].update(depends_on='CT02'), '문자열 목록'),
    (lambda p,m: p['jobs'][0].update(reuse_paths=['does-not-exist']), '경로 없음'),
    (lambda p,m: p['jobs'][0].update(reuse_paths=['../outside']), '저장소 밖 경로'),
    (lambda p,m: p['jobs'][0].update(implementation_steps=[]), 'implementation_steps'),
    (lambda p,m: p['jobs'][0]['implementation_steps'][0].update(id='CT01.02'), 'ID/순서'),
    (lambda p,m: p['jobs'][0]['implementation_steps'][0].update(check=''), 'check 누락'),
    (lambda p,m: p['jobs'][0].update(core_objectives=['C7']), '없는 핵심 목표'),
    (lambda p,m: p['jobs'][0].update(model_refs=['UNDEFINED']), '없는 모형 참조'),
    (lambda p,m: p['jobs'][0].update(model_refs=['LLM_CHAT']), '양방향 참조'),
    (lambda p,m: m['models'][0].update(job_refs=['UNKNOWN']), '없는 작업 참조'),
    (lambda p,m: m['models'].append(deepcopy(m['models'][0])), '중복 ID'),
    (lambda p,m: p['jobs'][20].update(new_training_required=True), '새 학습 불필요'),
    (lambda p,m: m['models'][7].update(new_training_required=True), '새 학습 불필요'),
    (lambda p,m: m['models'][7].update(runtime_acceptance='accepted'), '별도 증거'),
    (lambda p,m: p['jobs'][0].update(planning_state='ready', owner=None), 'owner'),
    (lambda p,m: p.update(schema_version=999), 'schema_version'),
])
def test_rejects_invalid_contract(docs, mutation, message):
    plan, models = docs
    mutation(plan, models)
    assert any(message in e for e in validate(plan, models, ROOT))


@pytest.mark.parametrize("plan, models", [(None, None), ([], {}), ({'jobs':[None]}, {'models':[1]})])
def test_malformed_documents_return_errors(plan, models):
    assert validate(plan, models, ROOT)


def test_read_failure_does_not_succeed(tmp_path, capsys):
    assert main(['--root', str(tmp_path)]) == 2
    assert '읽기 실패' in capsys.readouterr().out


def test_invalid_yaml_and_failed_validation(tmp_path, docs, capsys):
    folder = tmp_path / 'docs'
    folder.mkdir()
    (folder / 'integration_jobs.yaml').write_text('jobs: [', encoding='utf-8')
    assert main(['--root', str(tmp_path)]) == 2
    plan, models = docs
    (folder / 'integration_jobs.yaml').write_text(yaml.safe_dump(plan), encoding='utf-8')
    (folder / 'model_readiness.yaml').write_text(yaml.safe_dump(models), encoding='utf-8')
    assert main(['--root', str(tmp_path)]) == 1
    assert 'ERROR' in capsys.readouterr().out


# ---- 실행 원장 ----------------------------------------------------------------------------------------------------
from cont.devplan import LEVELS, validate_ledger


@pytest.fixture
def ledger():
    return yaml.safe_load((ROOT / "docs/execution_ledger.yaml").read_text(encoding="utf-8"))


def _entry(ledger, job):
    return next(e for e in ledger["entries"] if e["job_id"] == job)


def test_repository_ledger_is_valid_and_matches_the_plan(docs, ledger):
    assert validate_ledger(ledger, docs[0], ROOT) == []
    assert {e["job_id"] for e in ledger["entries"]} <= {j["id"] for j in docs[0]["jobs"]}
    for e in ledger["entries"]:                                       # 아직 인수된 작업은 없다: 이 원장이 거짓 완료를 말하지 않는다
        assert e["levels"]["user_acceptance"]["state"] == "none" and e["levels"]["external_deploy"]["state"] == "none"


@pytest.mark.parametrize("mutation, message", [
    (lambda l: l["entries"].append(deepcopy(l["entries"][0])), "작업 항목 중복"),
    (lambda l: l["entries"][0].update(job_id="ZZ99"), "정의(integration_jobs.yaml)에 없는 작업 ID"),
    (lambda l: l.update(as_of_sha="main"), "as_of_sha"),
    (lambda l: l.update(kind="other"), "kind"),
    (lambda l: _entry(l, "GF03")["levels"].pop("browser"), "여섯 개가 모두 필요"),
    (lambda l: _entry(l, "GF14")["levels"]["code"].update(state="partial"), "증거가 없습니다"),
    (lambda l: _entry(l, "GF14")["levels"]["code"].update(evidence=["tests/test_devplan.py"]), "none인데 증거가"),
    (lambda l: _entry(l, "GF03")["levels"]["code"].update(state="bogus"), "none/partial/done"),
    (lambda l: _entry(l, "GF03")["levels"]["unit_test"]["evidence"].append("tests/없는시험.py"), "증거 경로 없음"),
    (lambda l: _entry(l, "GF03").update(changed_paths=["src/없는파일.py"]), "changed_paths 경로 없음"),
    (lambda l: _entry(l, "GF03").update(next_action=" "), "next_action이 비어"),
    (lambda l: _entry(l, "GF03").update(owner=""), "owner는 문자열 또는 null"),
    (lambda l: (_entry(l, "GF14")["levels"]["unit_test"].update(state="partial", evidence=["tests/test_devplan.py"])), "code가 none인데 unit_test"),
    (lambda l: _entry(l, "GF03")["levels"]["user_acceptance"].update(state="done", evidence=["docs/objspec.md"]), "앞 단계가 모두 done"),
])
def test_ledger_rejects_invalid_entries(docs, ledger, mutation, message):
    mutation(ledger)
    errors = validate_ledger(ledger, docs[0], ROOT)
    assert any(message in e for e in errors), errors


def test_acceptance_done_needs_every_earlier_level_and_an_accepter(docs, ledger):
    e = _entry(ledger, "GF03")
    for name in LEVELS:
        e["levels"][name].update(state="done", evidence=["docs/objspec.md"])
    assert any("accepted_by" in x for x in validate_ledger(ledger, docs[0], ROOT))
    e.update(accepted_by="대표", accepted_on="2026-11-30")
    assert validate_ledger(ledger, docs[0], ROOT) == []


def test_cli_checks_the_ledger_and_fails_when_it_is_broken(tmp_path, capsys):
    import shutil
    copy = tmp_path / "repo"
    shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", "*.pyc", ".pytest_cache"))
    assert main(["--root", str(copy)]) == 0
    assert "실행 원장 검사 통과" in capsys.readouterr().out
    path = copy / "docs/execution_ledger.yaml"
    bad = yaml.safe_load(path.read_text(encoding="utf-8"))
    bad["entries"][0]["job_id"] = "ZZ99"
    path.write_text(yaml.safe_dump(bad, allow_unicode=True), encoding="utf-8")
    assert main(["--root", str(copy)]) == 1
    assert "ZZ99" in capsys.readouterr().out

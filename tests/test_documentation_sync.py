"""문서가 틀린데 검사만 통과하는 회귀를 방지한다. 제품/모델 실행 없음."""
import importlib.util
import shutil
from pathlib import Path
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("documentation_sync", ROOT / "tools/check_documentation_sync.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

@pytest.fixture
def copy(tmp_path):
    for folder in ("docs", "config", "tools"):
        shutil.copytree(ROOT / folder, tmp_path / folder)
    return tmp_path

def change(root, path, mutate):
    file = root / path
    data = yaml.safe_load(file.read_text())
    mutate(data)
    file.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))

def test_current_documents_are_consistent():
    assert guard.validate(ROOT) == []

def test_old_runtime_pointer_is_rejected(copy):
    change(copy, "config/status.yaml", lambda d: d["evidence_context"].update(release_id="old"))
    assert any("포인터 불일치" in e for e in guard.validate(copy))

def test_missing_evidence_is_rejected(copy):
    change(copy, "docs/release_record.yaml", lambda d: d["releases"][0]["evidence"].pop(0))
    assert any("없는 작업/증거" in e for e in guard.validate(copy))

def test_stale_generated_table_is_rejected(copy):
    file = copy / "docs/model_function_map.md"
    file.write_text(file.read_text() + "stale\n")
    assert any("생성표" in e for e in guard.validate(copy))

def test_code_change_requires_records_or_scoped_reason(copy):
    files = ["src/cont/public_front.py", "docs/execution_ledger.yaml"]
    assert any("변경 영향 기록 누락" in e for e in guard.validate(copy, files, "a" * 40))
    change(copy, "docs/execution_ledger.yaml", lambda d: d.update(documentation_change_review={
        "base_sha": "a" * 40,
        "unchanged": {"config/status.yaml": "오류 메시지 오탈자 수정으로 제품 기능의 제공 범위는 바뀌지 않음",
                      "docs/release_record.yaml": "미배포 개발 코드의 오류 메시지만 수정하여 실행 구성과 근거는 그대로 유지"}}))
    assert guard.validate(copy, files, "a" * 40) == []
    assert any("변경 영향 기록 누락" in e for e in guard.validate(copy, files, "b" * 40))

def test_duplicate_yaml_key_is_rejected(copy):
    file = copy / "config/status.yaml"
    file.write_text(file.read_text() + "updated: duplicate\n")
    with pytest.raises(ValueError, match="중복 YAML"):
        guard.validate(copy)

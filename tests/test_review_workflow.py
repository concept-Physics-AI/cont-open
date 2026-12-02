"""검토 화면 워크플로(review-site.yml) 구조 점검: 구문, 기준 화면 보존 장치, 배포 기본값."""
from pathlib import Path

import yaml

WF = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "review-site.yml"


def _load():
    return yaml.safe_load(WF.read_text(encoding="utf-8"))


def test_yaml_parses_and_is_dispatch_only():
    d = _load()
    assert list(d[True].keys()) == ["workflow_dispatch"]  # PyYAML은 on 키를 True로 읽는다


def test_deploy_defaults_off_and_baseline_pinned():
    inputs = _load()[True]["workflow_dispatch"]["inputs"]
    assert inputs["deploy"]["default"] is False
    assert inputs["baseline_ref"]["default"].startswith("b30c92c")


def test_deploy_job_gated_and_review_subpath():
    d = _load()
    assert "inputs.deploy" in d["jobs"]["deploy"]["if"]
    text = WF.read_text(encoding="utf-8")
    assert "site/review/$SHORT" in text
    assert "tools/build_review_site.py" in text


def test_no_forbidden_wording():
    text = WF.read_text(encoding="utf-8").lower()
    for w in ("fake", "dummy", "가짜"):
        assert w not in text

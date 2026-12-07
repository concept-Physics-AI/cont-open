"""검토 화면 워크플로(review-site.yml) 구조 점검: 구문, 기준 화면 보존 장치, 배포 기본값."""
from pathlib import Path

import yaml

WF = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "review-site.yml"


def _load():
    return yaml.safe_load(WF.read_text(encoding="utf-8"))


def test_yaml_parses_and_triggers():
    d = _load()
    on = d[True]  # PyYAML은 on 키를 True로 읽는다
    assert set(on.keys()) == {"push", "workflow_dispatch"}
    assert on["push"]["branches"] == ["review/public-ui-build-**", "review/public-ui-deploy-**"]
    assert "main" not in on["push"]["branches"]


def test_deploy_defaults_off_and_baseline_pinned():
    inputs = _load()[True]["workflow_dispatch"]["inputs"]
    assert inputs["deploy"]["default"] is False
    assert inputs["baseline_ref"]["default"].startswith("b30c92c")


def test_deploy_job_gated_and_review_subpath():
    d = _load()
    cond = d["jobs"]["deploy"]["if"]
    assert "inputs.deploy" in cond
    assert "workflow_dispatch" in cond
    assert "refs/heads/review/public-ui-deploy-" in cond
    assert "public-ui-build" not in cond  # build-** 푸시는 배포하지 않는다
    text = WF.read_text(encoding="utf-8")
    assert d["jobs"]["deploy"]["concurrency"]["cancel-in-progress"] is False
    assert "site/review/$SHORT" in text
    assert "tools/build_review_site.py" in text


def test_no_forbidden_wording():
    text = WF.read_text(encoding="utf-8").lower()
    for w in ("fake", "dummy", "가짜"):
        assert w not in text


def test_baseline_build_and_direct_review_build():
    text = WF.read_text(encoding="utf-8")
    full = "b30c92cf7db27dd47c6ad6764a2783ae9bf9edf7"
    assert text.count(full) >= 2  # 입력 기본값 + push 시 대체값
    for mod in ("serve_fastening", "physics_page", "fab.store", "serve_diagnosis"):
        assert mod in text  # demo.yml과 같은 기준 화면 빌드 단계
    assert 'python tools/build_review_site.py --sha "$REVIEW_SHA"' in text
    assert "임시 호출" not in text and "else" not in text.split("검토 화면 빌드")[1].split("upload-pages")[0]
    for f in ("index.html", "physics.html", "fab.html", "physics-work.html"):
        assert f in text
    assert "GITHUB_STEP_SUMMARY" in text


def test_permissions_minimal():
    d = _load()
    assert d["permissions"] == {"contents": "read"}
    assert d["jobs"]["build"].get("permissions") is None
    assert d["jobs"]["deploy"]["permissions"] == {"pages": "write", "id-token": "write"}

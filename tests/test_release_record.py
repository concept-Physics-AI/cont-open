"""릴리스 기록(docs/release_record.yaml)이 실제 종료 조건으로 작동하는 최소 검사.
- 현재 릴리스가 코드(전체 SHA·산출물 해시)·설정·모델·자산·저장·실행 위치·인수 근거·복귀를 갖췄는가
- 선언한 활성 공급자·생성기가 저장소 설정과 맞는가, 제공한다고 한 기능과 제공하지 않는다고 한 기능이 겹치지 않는가
- 비밀값·초대 토큰이 기록에 들어가지 않았는가
- 근거는 시험한 SHA를 적었는가, 실패·미실행이 숨지 않았는가
운영 서버의 실제 값 대조는 배포 때 사람이 하는 일이며 이 시험은 기록의 형식과 내부 일관성만 본다."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
REC = yaml.safe_load((ROOT / "docs" / "release_record.yaml").read_text(encoding="utf-8"))


def _current():
    return next(r for r in REC["releases"] if r["release_id"] == REC["current"])


def test_current_release_has_required_sections():
    r = _current()
    for k in ("public_address", "always_on_scope", "code", "config", "model_engine", "assets", "storage", "runtime_locations", "evidence", "rollback"):
        assert r.get(k), f"릴리스 기록에 {k} 없음"
    assert re.fullmatch(r"[0-9a-f]{40}", r["code"]["sha"]), "코드는 전체 SHA로 적는다"
    assert re.fullmatch(r"[0-9a-f]{64}", r["code"]["build_artifact"]["sha256"])
    assert r["release_id"].split("-")[2] == r["code"]["sha"][:7], "릴리스 ID의 SHA와 코드 SHA가 같아야 한다"
    assert r["rollback"]["user_data"] and r["rollback"]["previous_release"]


def test_declared_provider_and_generator_match_repo_config():
    r = _current()
    prov = yaml.safe_load((ROOT / "config" / "models" / "llm" / "providers.yaml").read_text(encoding="utf-8"))
    assert r["config"]["active_provider"] in prov["providers"], "활성 공급자가 설정에 없다"
    gen = r["config"]["active_generator"]
    if gen != "없음":
        g = yaml.safe_load((ROOT / "config" / "models" / "generation" / "models.yaml").read_text(encoding="utf-8"))
        assert gen in g["models"] and g["models"][gen]["type"] != "fake", "선언한 생성기는 설정에 있는 실제 생성기여야 한다"
    else:
        assert "이미지 생성" in r["config"]["not_provided"] and "이미지 생성" not in r["config"]["active_features"]
    assert not set(r["config"]["active_features"]) & set(r["config"]["not_provided"])


def test_no_secrets_or_tokens_in_record():
    text = (ROOT / "docs" / "release_record.yaml").read_text(encoding="utf-8")
    for pat in (r"token=\S{10,}", r"sk-[A-Za-z0-9]{16,}", r"(?i)api[_-]?key\s*[:=]\s*[A-Za-z0-9_\-]{12,}", r"Bearer\s+[A-Za-z0-9._\-]{16,}", r"-----BEGIN"):
        assert not re.search(pat, text), f"비밀값 의심 패턴: {pat}"


def test_evidence_is_bound_to_sha_and_failures_are_visible():
    r = _current()
    for e in r["evidence"]:
        assert e.get("sha") or e.get("env"), f"근거에 시험한 SHA 또는 환경이 없다: {e['item']}"
    assert r.get("known_failures") is not None and r.get("not_run"), "실패·미실행은 비워 두지 않는다"
    for f in r["known_failures"]:
        assert f["status"], "실패 항목은 상태를 적는다"

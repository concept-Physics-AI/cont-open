"""현재 후보의 SHA가 로드맵 요약·config/status.yaml·릴리스 기록에서 같은 값을 가리키는지 확인한다(v2.5 N25-01).
과거 이력의 SHA는 그대로 둔다: '현재' 자리만 비교한다. 다른 문서의 날짜·SHA를 일괄 치환하지 않는다."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SHA = re.compile(r"\b[0-9a-f]{40}\b")


def _roadmap_current() -> str:
    for line in (ROOT / "docs/roadmap.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("| 코드 후보 |"):
            m = SHA.search(line)
            assert m, "로드맵 현재 요약의 코드 후보 행에 전체 SHA가 없다"
            return m.group(0)
    raise AssertionError("로드맵에 '코드 후보' 현재 요약 행이 없다")


def _release_current() -> list[dict]:
    rec = yaml.safe_load((ROOT / "docs/release_record.yaml").read_text(encoding="utf-8"))
    items = rec if isinstance(rec, list) else next(v for v in rec.values() if isinstance(v, list))
    return [x for x in items if str(x.get("release_id", "")).startswith("cand-") and str(x.get("status", "")).startswith("후보(")]


def test_current_candidate_sha_is_the_same_in_roadmap_status_and_release_record():
    status = yaml.safe_load((ROOT / "config/status.yaml").read_text(encoding="utf-8"))["candidate_observation"]["code_sha"]
    cur = _release_current()
    assert len(cur) == 1, f"현재('후보(…') 상태의 릴리스 기록은 하나여야 한다: {[x['release_id'] for x in cur]}"
    assert _roadmap_current() == status == cur[0]["code_sha"].split()[0] == cur[0]["runtime_sha"]


def test_superseded_candidates_are_marked_history_and_not_current():
    rec = yaml.safe_load((ROOT / "docs/release_record.yaml").read_text(encoding="utf-8"))
    items = rec if isinstance(rec, list) else next(v for v in rec.values() if isinstance(v, list))
    old = [x for x in items if str(x.get("release_id", "")).startswith("cand-") and not str(x.get("status", "")).startswith("후보(")]
    assert old and all(str(x["status"]).startswith("이력") for x in old)


def test_resolved_unknowns_are_not_left_in_the_current_ci_rows():
    """2881b53 CI 근거 행에 '개별 JUnit 미열람'이 현재 값으로 남아 있지 않아야 한다(이력 표시가 붙은 과거 문장은 허용)."""
    text = (ROOT / "docs/mp_acceptance_20261207.csv").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith(("MP-13,", "MP-16,", "MP-23,", "MP-32,")):
            cur = line.split("[이력]")[0]
            assert "미열람" not in cur and "읽지 못" not in cur, line[:80]

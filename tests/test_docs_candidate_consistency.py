"""현재 후보의 SHA가 로드맵 요약·config/status.yaml·릴리스 기록에서 같은 값을 가리키는지 확인한다(v2.5 N25-01).
과거 이력의 SHA는 그대로 둔다: '현재' 자리만 비교한다. 다른 문서의 날짜·SHA를 일괄 치환하지 않는다."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SHA = re.compile(r"\b[0-9a-f]{40}\b")


def _roadmap_current_unused() -> str:
    for line in (ROOT / "docs/roadmap.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("| 코드 후보 |"):
            m = SHA.search(line)
            assert m, "로드맵 현재 요약의 코드 후보 행에 전체 SHA가 없다"
            return m.group(0)
    raise AssertionError("로드맵에 '코드 후보' 현재 요약 행이 없다")


def _load():
    rec = yaml.safe_load((ROOT / "docs/release_record.yaml").read_text(encoding="utf-8"))
    items = rec if isinstance(rec, list) else next(v for v in rec.values() if isinstance(v, list))
    status = yaml.safe_load((ROOT / "config/status.yaml").read_text(encoding="utf-8"))["candidate_observation"]
    ledger = yaml.safe_load((ROOT / "docs/execution_ledger.yaml").read_text(encoding="utf-8"))
    road = next((l for l in (ROOT / "docs/roadmap.md").read_text(encoding="utf-8").splitlines() if l.startswith("| 코드 후보 |")), "")
    return rec, items, status, ledger, road


def _problems(pointer, items, status, ledger, road) -> list[str]:
    """'현재 실행 후보'를 뜻하는 필드끼리만 비교한다. 개발 head·공개 current는 다른 필드이므로 같을 필요가 없다. 과거 이력의 SHA는 허용한다."""
    out: list[str] = []
    cur = [x for x in items if str(x.get("release_id", "")).startswith("cand-") and str(x.get("status", "")).startswith("후보(")]
    if not pointer:
        out.append("candidate_current 포인터가 없다")
    if len(cur) != 1:
        out.append(f"현재('후보(…') 릴리스 기록은 하나여야 한다: {[x.get('release_id') for x in cur]}")
        return out
    c = cur[0]
    sha = str(c.get("code_sha", "")).split()[0]
    if pointer and c["release_id"] != pointer:
        out.append(f"포인터({pointer})와 현재 릴리스 기록({c['release_id']})이 다르다")
    if sha != c.get("runtime_sha"):
        out.append("릴리스 기록의 code_sha와 runtime_sha가 다르다")
    if status.get("release_id") != c["release_id"] or status.get("code_sha") != sha:
        out.append("status의 현재 후보가 릴리스 기록과 다르다")
    m = SHA.search(road)
    if not m or m.group(0) != sha:
        out.append("로드맵 코드 후보 행의 첫 SHA가 현재 후보와 다르다")
    lp = (ledger or {}).get("candidate_current_pointer") or {}
    if lp.get("release_id") != c["release_id"] or lp.get("runtime_sha") != sha:
        out.append("원장의 현재 후보 포인터가 릴리스 기록과 다르다")
    elif lp.get("running_ledger_key") not in (ledger or {}):
        out.append("원장의 현재 실행 항목이 없다")
    return out


def test_current_candidate_is_the_same_in_roadmap_status_release_record_and_ledger():
    rec, items, status, ledger, road = _load()
    assert _problems(rec.get("candidate_current") if isinstance(rec, dict) else None, items, status, ledger, road) == []


def test_development_head_may_differ_from_the_running_candidate_and_old_shas_may_stay_in_history():
    rec, items, status, ledger, road = _load()
    assert status.get("development_head") and "(?:" not in road
    assert "2881b53" in road                                                 # 이력 SHA가 행에 남는 것은 허용


def test_inconsistent_pointers_are_caught():
    rec, items, status, ledger, road = _load()
    ptr = rec["candidate_current"]
    a = next(x for x in items if str(x.get("release_id", "")).startswith("cand-") and "-a-" in x["release_id"])
    asha = a["code_sha"].split()[0]
    import copy
    # 1) status만 옛 후보(A)로 되돌림
    st = {**status, "release_id": a["release_id"], "code_sha": asha}
    assert _problems(ptr, items, st, ledger, road)
    # 2) 로드맵 앞에 옛 SHA를 추가
    assert _problems(ptr, items, status, ledger, road.replace("| 코드 후보 |", f"| 코드 후보 | 옛 {asha} ", 1))
    # 3) B를 원장에만 적고 포인터를 비움 / 원장 SHA 불일치
    assert _problems(ptr, items, status, {k: v for k, v in ledger.items() if k != "candidate_current_pointer"}, road)
    lg = copy.deepcopy(ledger); lg["candidate_current_pointer"]["runtime_sha"] = asha
    assert _problems(ptr, items, status, lg, road)
    # 4) 포인터 누락·중복 current·포인터와 기록 불일치
    assert _problems(None, items, status, ledger, road)
    dup = copy.deepcopy(items); next(x for x in dup if "-a-" in x["release_id"])["status"] = "후보(중복)"
    assert _problems(ptr, dup, status, ledger, road)
    assert _problems(a["release_id"], items, status, ledger, road)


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


def test_mp32_current_markers_name_the_running_candidate_not_an_older_sha():
    """MP-32 행의 '[현재…]' 구간이 실행 후보 SHA 앞 7자리를 포함하고, 이전 후보 SHA를 '현재'로 적지 않는다(과거 증거는 '[이력…]'으로 보존)."""
    import csv
    rec, items, status, ledger, road = _load()
    short = status["code_sha"][:7]
    row = next(r for r in csv.reader((ROOT / "docs/mp_acceptance_20261207.csv").read_text(encoding="utf-8").splitlines()) if r and r[0] == "MP-32")
    cur_parts = [m.group(1) for f in row for m in re.finditer(r"\[현재[^\]]*\](.*?)(?=\s\|\s|\[이력|$)", f)]
    assert cur_parts, "MP-32 행에 현재 구간이 없다"
    for cur in cur_parts:
        assert short in cur, ("현재 구간에 실행 후보 SHA가 없다", short, cur[:120])
        assert "2881b53" not in cur, ("옛 SHA가 현재 구간에 남아 있다", cur[:120])


def test_ledger_status_and_not_done_do_not_contradict_each_other():
    """원장의 한 항목이 '후보 반영·실제 HTTPS 시험 통과'를 status에 적으면서 not_done에 전체 CI·후보 전환·HTTPS 확인을 남기면 안 된다."""
    _, _, _, ledger, _ = _load()
    bad = []
    for key, v in (ledger or {}).items():
        if not isinstance(v, dict):
            continue
        st = str(v.get("status", ""))
        nd = " ".join(str(x) for x in (v.get("not_done") or []))
        if ("후보 D" in st or "후보 반영" in st or "HTTPS 시험 통과" in st) and any(w in nd for w in ("전체 CI", "후보 서버 전환", "HTTPS 확인")):
            bad.append(key)
    assert not bad, bad


def test_contradiction_check_catches_a_planted_conflict():
    ledger = {"x": {"status": "후보 반영·실제 HTTPS 시험 통과", "not_done": ["전체 CI", "대표 인수"]}}
    v = ledger["x"]
    st, nd = str(v["status"]), " ".join(v["not_done"])
    assert ("후보 반영" in st) and any(w in nd for w in ("전체 CI", "후보 서버 전환", "HTTPS 확인"))

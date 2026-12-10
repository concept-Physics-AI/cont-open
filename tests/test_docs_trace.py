"""문서 연결 검사: 요구 → 작업 → 화면 → 인수표 → 후보 실행 기록이 끊기거나 서로 다른 현재 상태를 말하지 않는지.

상태 라벨 검사(test_docs_status.py)와 제품 동작 시험은 별개다. 이 검사는 행 수나 '완료'를 세지 않고 연결의 누락만 본다.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def _csv(name):
    return list(csv.DictReader(open(DOCS / name, encoding="utf-8-sig")))


def test_worklist_keeps_original_ids_and_has_six_subtasks_once():
    ids = [r["ID"] for r in _csv("worklist_20261206.csv")]
    assert len(ids) == len(set(ids)), "작업 ID 중복"
    assert len([i for i in ids if not i.startswith("SUB-")]) == 84, "기존 84개 ID가 보존되어야 한다"
    assert sorted(i for i in ids if i.startswith("SUB-")) == sorted(["SUB-F07", "SUB-F08", "SUB-DRAG", "SUB-LAYOUT-REV", "SUB-REQID", "SUB-SNAPSHOT"])


def _test_names():
    names = set()
    for f in (ROOT / "tests").glob("test_*.py"):
        for m in re.finditer(r"^def (test_\w+)", f.read_text(encoding="utf-8"), re.M):
            names.add((f.name, m.group(1)))
    return names


def test_mp_acceptance_rows_link_to_existing_work_ids_tests_and_separate_implementation_from_acceptance():
    work = {r["ID"] for r in _csv("worklist_20261206.csv")}
    rows = _csv("mp_acceptance_20261207.csv")
    names = _test_names()
    assert [r["검토ID"] for r in rows] == ["MP-%02d" % i for i in range(1, 33)]
    for r in rows:
        for t in filter(None, r["담당 작업"].split(";")):
            assert t in work, (r["검토ID"], t)
        assert r["구현"] in ("구현", "부분", "미구현", "진행 중"), r["검토ID"]
        # 구현 상태: 코드가 어느 SHA에 있는지. 인수 상태(대표 인수)는 따로 본다
        if r["구현"] in ("구현", "부분"):
            assert re.fullmatch(r"[0-9a-f]{40}", r["실행SHA"]), (r["검토ID"], "구현 행은 코드 SHA 필요")
            assert r["증거 경로"], (r["검토ID"], "증거 경로 없음")
        if r["구현"] == "미구현":
            assert not r["실행SHA"], (r["검토ID"], "미구현 행에 실행 SHA")
        # 시험 상충: '시험 없음'과 '통과'를 한 칸에 같이 쓰지 않는다
        t = r["관련 시험"]
        assert not ("시험 없음" in t and "통과" in t.replace("통과 증거 없음", "")), (r["검토ID"], "시험 없음과 통과 상충")
        # 시험 이름이 실제로 존재해야 한다
        for m in re.finditer(r"(test_\w+\.py)(?:::(test_\w+))?", t):
            f, n = m.group(1), m.group(2)
            assert (ROOT / "tests" / f).exists(), (r["검토ID"], f)
            if n:
                assert (f, n) in names, (r["검토ID"], f, n)
        assert r["대표 인수"] == "미인수" or r["증거 경로"], r["검토ID"]


def test_candidate_release_row_names_a_runtime_sha_and_keeps_public_current_separate():
    rr = yaml.safe_load(open(DOCS / "release_record.yaml", encoding="utf-8"))
    rels = rr.get("releases") or rr.get("history") or []
    cands = [r for r in rels if str(r.get("release_id", "")).startswith("cand-")]
    assert cands, "후보 실행 행이 없다"
    for c in cands[-1:]:
        assert re.fullmatch(r"[0-9a-f]{40}", str(c.get("runtime_sha", ""))), "후보 실행 SHA(전체)가 비어 있다"
        assert c.get("started_at"), "후보 기동 시각이 없다"
    assert str(rr.get("current", "")).startswith("rel-") and "cand-" not in str(rr.get("current")), "공개 current와 후보 행을 섞지 않는다"


def test_requirement_and_screen_tables_are_present_and_roadmap_names_the_next_acceptance_goal():
    assert len(_csv("requirements_crosswalk_20261206.csv")) >= 321 and len(_csv("screen_correspondence_20261206.csv")) >= 59
    road = (DOCS / "roadmap.md").read_text(encoding="utf-8")
    assert "같은 CAD의 A·B·C 세 지점에 독립 검토 창" in road and "mp_acceptance_20261207.csv" in road
    ledger = yaml.safe_load(open(DOCS / "execution_ledger.yaml", encoding="utf-8"))
    assert "integ_r_bundle8_multi_review" in ledger


def test_ui_copy_deck_and_language_acceptance_link_to_existing_mp_and_have_no_overclaim():
    mp = {r["검토ID"] for r in _csv("mp_acceptance_20261207.csv")}
    deck = _csv("ui_copy_deck_20261207.csv")
    ids = [r["문구ID"] for r in deck]
    assert len(deck) == 90 and len(ids) == len(set(ids)) and ids[0] == "UXW-001" and ids[-1] == "UXW-090"
    for r in deck:
        for m in filter(None, [x.strip() for x in r["연결 MP"].split(";")]):
            assert m in mp, (r["문구ID"], m)
        # 적용 상태가 '적용'이면 시험 SHA 증거가 있어야 한다(제안·미반영은 시험 SHA 없음 허용)
        if r["적용 상태"].startswith("적용"):
            assert re.search(r"[0-9a-f]{7,40}", r["시험 SHA·증거"]), (r["문구ID"], "적용 행에 시험 SHA 없음")
    ux = _csv("ui_language_acceptance_20261207.csv")
    assert len(ux) == 20
    for r in ux:
        joined = " ".join(r.values())
        for m in re.findall(r"MP-\d\d", joined):
            assert m in mp, (r, m)

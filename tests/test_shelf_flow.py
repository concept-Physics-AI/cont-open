"""일반 사례(선반=양 끝 지지 보) 완주: Studio에서 만들기 → 선택 수정(더 가볍게, 새 version) → 두 안을 검토로 열기 → 각각 서버 실행 → 비교 → 고정 → 새 계산 뒤에도 고정 재열기.
합성 데이터·테스트용 응답(모델은 정해진 JSON을 돌려준다). 보 해석해는 실제 코드이며 열·3D CAD 열탄성은 이 시험 범위 밖이다."""
import json
import time

import pytest

from test_beam_link_contract import env, studio, _create, Counting, NoGen  # noqa: F401
from test_reviews import P, _open, calls  # noqa: F401
from cont.view.phys3d import data, pinned_ref, review_runs, reviews, session


def _modify(target, **changes):
    return json.dumps({"structure": {"op": "modify", "kind": "beam", "target": target, "changes": changes}}, ensure_ascii=False)


def _wait_done(rid):
    end = time.time() + 20
    while time.time() < end:
        r = review_runs.get(P, rid)["run"]
        if r["state"] not in review_runs.ACTIVE:
            return r
        time.sleep(0.05)
    raise AssertionError("실행이 끝나지 않음")


def test_shelf_create_edit_review_run_compare_pin_reopen(tmp_path, env, calls):
    s, prov = studio(tmp_path, _create(length=600, load_n=800, depth=20, width=100))
    v1 = s.turn("길이 600mm 깊이 20mm 폭 100mm 선반에 800N을 올려줘").data["structure"]
    s.provider.r.append(_modify(v1["target_id"], depth=14))                                          # 더 가볍게(얇게)
    t2 = s.turn("선반 깊이를 14mm로 바꿔줘")
    v2 = t2.data["structure"]
    assert v2["target_id"] == v1["target_id"] and v2["version"] == v1["version"] + 1 and v2["id"] != v1["id"]   # 새 version, 원본 v1은 그대로
    assert s.result(v1["id"])["version"] == v1["version"]
    # 두 안을 각각 Physics 검토로 연다(열기는 계산하지 않는다)
    a, b = _open(s, v1), _open(s, v2)
    assert a["review"]["review_id"] != b["review"]["review_id"] and calls["beam"] == 0
    assert a["review"]["geometry"]["version"] == v1["version"] and b["review"]["geometry"]["version"] == v2["version"]
    # 각 검토를 서버에서 실행(둘 다 같은 시간에 돌려도 서로 섞이지 않는다)
    ra = review_runs.start(P, a["review"]["review_id"], "req-shelf-a-001")["run"]
    rb = review_runs.start(P, b["review"]["review_id"], "req-shelf-b-001")["run"]
    da, db = _wait_done(ra["run_id"]), _wait_done(rb["run_id"])
    assert da["state"] == db["state"] == "done" and da["result_ref"]["run_id"] != db["result_ref"]["run_id"]
    # 비교: 얇아진 안이 더 많이 처진다(해석해 방향 확인). 값은 저장된 결과에서 읽는다
    c = reviews.compare(P, a["review"]["review_id"], b["review"]["review_id"])
    assert c["comparable"] is True, c["why_not"]
    assert c["level"] == "scalar" and c["geometry_changed"] is True      # 다른 형상 개정(v1→v2)도 같은 대상이면 스칼라 비교가 허용된다
    assert c["geometry"]["a"]["version"] == v1["version"] and c["geometry"]["b"]["version"] == v2["version"]
    assert c["difference"]["unit"] == "mm" and c["difference"]["b_minus_a"] > 0 and "질량·체적은 비교하지 않았습니다" in c["difference"]["basis"]
    assert any(x["key"].endswith("depth") and x["a"] == 20 and x["b"] == 14 for x in c["changed_conditions"]), c["changed_conditions"]   # 바뀐 치수가 함께 나온다
    assert c["field_difference"]["available"] is False                                                # 공간장 점별 차이는 제공하지 않는다
    assert c["a"]["max_deflection_mm"] is not None and c["b"]["max_deflection_mm"] is not None
    assert c["b"]["max_deflection_mm"] > c["a"]["max_deflection_mm"]
    # 고정: 두 번째 안의 결과를 고정하고, 이후 새 계산이 있어도 고정은 그대로 열린다
    pin = pinned_ref.pin_result(P, b["session"]["id"])
    assert pin["loadable"], pin
    first = pinned_ref.read_pin(P, pin["pin_id"])
    body = session.load(b["session"]["id"])["state"]
    session.record_result("beam", {**body["params"]["beam"], "load_n": 1.0}, data.beam_payload({**body["params"]["beam"], "load_n": 1.0}))
    again = pinned_ref.read_pin(P, pin["pin_id"])
    assert again["loadable"] and again["payload"] == first["payload"] and again["studio"]["studio_result"]["id"] == v2["id"]
    # 저장·재열기: 두 검토가 목록에 남고 서버 판정이 유효하다
    lst = {x["review_id"]: x for x in reviews.list_reviews(P)["reviews"]}
    assert lst[a["review"]["review_id"]]["validity"] == "valid" and lst[b["review"]["review_id"]]["validity"] == "valid"


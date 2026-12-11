"""UI-31: 검토별 조건 저장이 409로 거절될 때(전역 조건과 별도 경로).

두 브라우저가 같은 대상의 같은 검토를 연다. 한쪽이 3100을 먼저 저장하면 다른 쪽의 3200은 낡은 개정이라 거절된다.
확인하는 것:
- 거절된 쪽의 입력(3200)이 입력칸에 남고, 거절 사실을 알린다. 서버의 그 검토 조건은 3100 그대로다(덮어쓰지 않음). 자동 재전송·계산은 없다.
- 다른 검토의 대화 초안과 조건은 그대로다.
이 시험이 다루지 않는 것(현재 화면에 없음): 거절 값·서버 최신 값·개정을 나란히 보여 주는 안내와 고르는 버튼. 전역 조건의 충돌 안내(C-01)와 같은 수준이 아니다.
AI·계산 호출은 없다.
"""
from __future__ import annotations

import json

import pytest

from test_physics_review_flow import _new, _open, _tab, br, gw, plate_file  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser
OTHER = "다른 검토에 쓰던 합성 초안"


def _save(pg, w, load):
    _tab(pg, w, "cond")
    pg.fill(f"{w} [data-k=load]", str(load))
    with pg.expect_response(lambda r: r.request.method == "POST" and "/api/target" in r.url and '"review_conditions"' in (r.request.post_data or "")) as info:
        pg.click(f"{w} [data-act=savecond]")
    return info.value.status


def test_rejected_review_condition_keeps_my_input_and_other_reviews(gw, br, plate_file):
    pg1, prov, by, errs1 = _open(gw, br, plate_file, (1440, 900))
    r1 = _new(pg1, by["hole.1"], False)
    r2 = _new(pg1, by["top"], False)
    w1, w2 = f".grw[data-review='{r1}']", f".grw[data-review='{r2}']"
    _tab(pg1, w1, "cond")
    pg1.select_option(f"{w1} [data-k=mat]", "steel")
    assert _save(pg1, w1, 3000) == 200
    _tab(pg1, w2, "chat")
    with pg1.expect_response(lambda r: r.request.method == "POST" and "/api/target" in r.url and '"review_draft"' in (r.request.post_data or ""), timeout=15000) as dr:
        pg1.fill(f"{w2} textarea.grin", OTHER)
    assert dr.value.status == 200                                                              # 다른 검토의 초안이 서버에 임시 저장됐다
    tid = pg1.evaluate("window.__gen.W.T.target_id")
    ctx2 = br.new_context(viewport={"width": 1440, "height": 900})
    try:
        pg2 = ctx2.new_page()
        errs2 = []
        pg2.on("pageerror", lambda e: errs2.append(str(e)))
        posts = []
        pg2.on("request", lambda r: posts.append(json.loads(r.post_data).get("action")) if r.method == "POST" and "/api/target" in r.url and r.post_data else None)
        pg2.goto(gw[0] + f"/physics?target={tid}&project=prj-rv")
        pg2.wait_for_function("window.__gen && window.__gen.W.T && window.__gen.W.T.reviews.length===2", timeout=30000)
        pg2.wait_for_selector(w1, timeout=20000)
        assert _save(pg1, w1, 3100) == 200                                                         # 다른 창이 먼저 저장
        assert _save(pg2, w1, 3200) == 409                                                         # 내 3200은 낡은 개정 → 거절
        pg2.wait_for_function("(s)=>document.querySelector(s).innerText.includes('다른 곳에서 먼저')", arg=w1, timeout=10000)
        pg2.wait_for_timeout(1500)
        _tab(pg2, w1, "cond")
        assert pg2.input_value(f"{w1} [data-k=load]") == "3200"                                    # 거절된 내 입력이 남아 있다
        srv = pg2.evaluate("(r)=>window.__gen.W.T.reviews.find(x=>x.review_id===r).conditions.load_n", r1)
        assert srv == 3100                                                                         # 서버 값은 덮이지 않았다
        assert posts.count("review_conditions") == 1 and "review_calc" not in posts                # 자동 재전송·계산 없음
        _tab(pg2, w2, "chat")
        assert pg2.input_value(f"{w2} textarea.grin") == OTHER                                     # 다른 검토의 초안은 그대로
        assert pg2.evaluate("(r)=>window.__gen.W.T.reviews.find(x=>x.review_id===r).drafts.chat.value", r2) == OTHER
        assert pg2.evaluate("window.__gen.W.T.runs.length") == 0
        assert not errs1 and not errs2, (errs1, errs2)
    finally:
        ctx2.close()
